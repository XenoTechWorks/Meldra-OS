// SPDX-License-Identifier: GPL-2.0-only
//
// Software Updates: the graphical front end of meldra-update, for every desktop.
//
//   The window   what /var/lib/meldra-update/available.json lists (written by `meldra-update check`, which cron
//                runs after boot and every six hours), when that was checked, and two buttons: Check Now
//                (`pkexec meldra-update check`) and Install Updates (`pkexec meldra-update apply --yes`), whose
//                output is followed in a progress bar, with the full text under Details.
//   --background started by each desktop's session: once a new set of updates is listed (a new index serial), a
//                notification says how many, and its button opens the window. The file is watched, so a check
//                that cron runs later is noticed too.
//
// Only meldra-update runs as root, through polkit (org.meldra.update); this program never does.

#include <gio/gio.h>
#include <glib/gstdio.h>
#include <gtk/gtk.h>
#include <json-glib/json-glib.h>
#include <string.h>

#define UPDATER "/usr/bin/meldra-update"
#define AVAILABLE "/var/lib/meldra-update/available.json"
#define APP_ID "org.meldra.Updater"
#define FIRST_LOOK_SECONDS 90   // after login: let the desktop's notification service start first

typedef struct {
    GtkApplication *gtk;
    GtkWidget *window, *status, *detail, *list, *scroller, *check, *install, *progress, *log, *expander, *restart;
    GFileMonitor *monitor;
    gboolean background, busy;
    gint64 serial;
    guint count;
    gboolean needs_restart;
} App;

static const char *restart_packages[] = {"linux", "linux-modules", "glibc", "meldra-boot", "meldra-crypt-initramfs",
                                         "microcode", "hearth", "dbus", "mesa", NULL};

static char *notified_path(void) {
    return g_build_filename(g_get_user_state_dir(), "meldra", "update-notified", NULL);
}

static gint64 notified_serial(void) {
    g_autofree char *path = notified_path(), *text = NULL;
    return g_file_get_contents(path, &text, NULL, NULL) ? g_ascii_strtoll(text, NULL, 10) : 0;
}

static void remember_notified(gint64 serial) {
    g_autofree char *path = notified_path(), *folder = g_path_get_dirname(path);
    g_autofree char *text = g_strdup_printf("%" G_GINT64_FORMAT "\n", serial);
    g_mkdir_with_parents(folder, 0700);
    g_file_set_contents(path, text, -1, NULL);
}

static char *checked_text(gint64 checked) {
    gint64 ago = g_get_real_time() / G_USEC_PER_SEC - checked;
    if (checked <= 0)
        return g_strdup("Not checked yet");
    if (ago < 120)
        return g_strdup("Checked just now");
    if (ago < 7200)
        return g_strdup_printf("Checked %" G_GINT64_FORMAT " minutes ago", ago / 60);
    if (ago < 172800)
        return g_strdup_printf("Checked %" G_GINT64_FORMAT " hours ago", ago / 3600);
    g_autoptr(GDateTime) when = g_date_time_new_from_unix_local(checked);
    g_autofree char *date = g_date_time_format(when, "%e %B %Y");
    return g_strdup_printf("Checked on %s", g_strstrip(date));
}

static GtkWidget *update_row(const char *name, const char *installed, const char *version, gint64 size) {
    GtkWidget *row = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 12);
    gtk_widget_set_margin_start(row, 12);
    gtk_widget_set_margin_end(row, 12);
    gtk_widget_set_margin_top(row, 8);
    gtk_widget_set_margin_bottom(row, 8);
    GtkWidget *text = gtk_box_new(GTK_ORIENTATION_VERTICAL, 2);
    gtk_widget_set_hexpand(text, TRUE);
    GtkWidget *title = gtk_label_new(name);
    gtk_label_set_xalign(GTK_LABEL(title), 0);
    gtk_widget_add_css_class(title, "heading");
    // Same version, different package: Meldra rebuilt it (a fix, or a library it uses changed).
    g_autofree char *change = !installed ? g_strdup_printf("New: %s (needed by an update)", version)
                              : g_strcmp0(installed, version) == 0 ? g_strdup_printf("%s, rebuilt", version)
                                                                   : g_strdup_printf("%s \u2192 %s", installed, version);
    GtkWidget *subtitle = gtk_label_new(change);
    gtk_label_set_xalign(GTK_LABEL(subtitle), 0);
    gtk_label_set_ellipsize(GTK_LABEL(subtitle), PANGO_ELLIPSIZE_END);
    gtk_widget_add_css_class(subtitle, "dim-label");
    gtk_box_append(GTK_BOX(text), title);
    gtk_box_append(GTK_BOX(text), subtitle);
    g_autofree char *bytes = g_format_size((guint64)size);
    GtkWidget *weight = gtk_label_new(bytes);
    gtk_widget_add_css_class(weight, "dim-label");
    gtk_box_append(GTK_BOX(row), text);
    gtk_box_append(GTK_BOX(row), weight);
    return row;
}

static void notify_if_new(App *app) {
    if (app->count == 0 || app->serial <= 0 || app->serial <= notified_serial())
        return;
    g_autoptr(GNotification) note = g_notification_new("Software updates are available");
    g_autofree char *body = g_strdup_printf(app->count == 1 ? "%u update is ready to install."
                                                            : "%u updates are ready to install.", app->count);
    g_notification_set_body(note, body);
    g_autoptr(GIcon) icon = g_themed_icon_new("software-update-available-symbolic");
    g_notification_set_icon(note, icon);
    g_notification_set_default_action(note, "app.open");
    g_notification_add_button(note, "View Updates", "app.open");
    g_application_send_notification(G_APPLICATION(app->gtk), "updates", note);
    remember_notified(app->serial);
}

// Read available.json again, and show it in the window if there is one.
static void reload(App *app) {
    g_autoptr(JsonParser) parser = json_parser_new();
    g_autoptr(GError) error = NULL;
    gint64 checked = 0;
    const char *failure = NULL;
    JsonArray *updates = NULL;
    app->count = 0;
    app->serial = 0;
    app->needs_restart = FALSE;
    if (json_parser_load_from_file(parser, AVAILABLE, &error) && JSON_NODE_HOLDS_OBJECT(json_parser_get_root(parser))) {
        JsonObject *record = json_node_get_object(json_parser_get_root(parser));
        checked = json_object_get_int_member_with_default(record, "checked", 0);
        if (json_object_has_member(record, "serial") && !json_object_get_null_member(record, "serial"))
            app->serial = json_object_get_int_member(record, "serial");
        if (json_object_has_member(record, "error") && !json_object_get_null_member(record, "error"))
            failure = json_object_get_string_member(record, "error");
        if (json_object_has_member(record, "updates"))
            updates = json_object_get_array_member(record, "updates");
        app->count = updates ? json_array_get_length(updates) : 0;
    }
    if (app->background && !app->window) {
        notify_if_new(app);
        return;
    }
    if (!app->window)
        return;
    GtkWidget *child;
    while ((child = gtk_widget_get_first_child(app->list)))
        gtk_list_box_remove(GTK_LIST_BOX(app->list), child);
    gint64 total = 0;
    for (guint i = 0; i < app->count; i++) {
        JsonObject *update = json_array_get_object_element(updates, i);
        const char *name = json_object_get_string_member(update, "name");
        const char *installed = json_object_has_member(update, "installed") &&
                                !json_object_get_null_member(update, "installed")
                                    ? json_object_get_string_member(update, "installed") : NULL;
        gint64 size = json_object_get_int_member_with_default(update, "size", 0);
        total += size;
        for (const char **restart = restart_packages; *restart; restart++)
            if (g_strcmp0(name, *restart) == 0)
                app->needs_restart = TRUE;
        gtk_list_box_append(GTK_LIST_BOX(app->list),
                            update_row(name, installed, json_object_get_string_member(update, "version"), size));
    }
    g_autofree char *when = checked_text(checked);
    g_autofree char *bytes = g_format_size((guint64)total);
    g_autofree char *headline = NULL, *detail = NULL;
    if (error && !g_error_matches(error, G_FILE_ERROR, G_FILE_ERROR_NOENT)) {
        headline = g_strdup("Could not read the list of updates");
        detail = g_strdup(error->message);
    } else if (failure) {
        headline = g_strdup("The last check for updates failed");
        detail = g_strdup_printf("%s. %s", when, failure);
    } else if (checked == 0) {
        headline = g_strdup("Meldra has not checked for updates yet");
        detail = g_strdup("Check Now asks Meldra's signed repository what is new.");
    } else if (app->count == 0) {
        headline = g_strdup("Meldra is up to date");
        detail = g_strdup(when);
    } else {
        headline = g_strdup_printf(app->count == 1 ? "%u update available" : "%u updates available", app->count);
        detail = g_strdup_printf("%s. %s to download%s.", when, bytes,
                                 app->needs_restart ? "; restart afterwards to finish" : "");
    }
    gtk_label_set_text(GTK_LABEL(app->status), headline);
    gtk_label_set_text(GTK_LABEL(app->detail), detail);
    gtk_widget_set_visible(app->scroller, app->count > 0);
    gtk_widget_set_sensitive(app->install, app->count > 0 && !app->busy);
    gtk_widget_set_sensitive(app->check, !app->busy);
    if (app->count > 0 && app->serial > notified_serial())
        remember_notified(app->serial);   // the window shows them: no notification for this set later
}

static void file_changed(GFileMonitor *monitor, GFile *file, GFile *other, GFileMonitorEvent event, gpointer data) {
    (void)monitor, (void)file, (void)other;
    if (event == G_FILE_MONITOR_EVENT_CHANGES_DONE_HINT || event == G_FILE_MONITOR_EVENT_CREATED ||
        event == G_FILE_MONITOR_EVENT_RENAMED || event == G_FILE_MONITOR_EVENT_MOVED_IN)
        reload(data);
}

static gboolean first_look(gpointer data) {
    reload(data);
    return G_SOURCE_REMOVE;
}

// --- running meldra-update through pkexec ---

static void append_log(App *app, const char *line) {
    GtkTextBuffer *buffer = gtk_text_view_get_buffer(GTK_TEXT_VIEW(app->log));
    GtkTextIter end;
    gtk_text_buffer_get_end_iter(buffer, &end);
    gtk_text_buffer_insert(buffer, &end, line, -1);
    gtk_text_buffer_insert(buffer, &end, "\n", 1);
    gtk_text_buffer_get_end_iter(buffer, &end);
    gtk_text_view_scroll_to_iter(GTK_TEXT_VIEW(app->log), &end, 0, FALSE, 0, 0);
    // Kiln numbers each package it installs: "(3/12) upgrading gtk".
    unsigned done = 0, total = 0;
    const char *open = strchr(line, '(');
    if (open && sscanf(open, "(%u/%u)", &done, &total) == 2 && total > 0) {
        gtk_progress_bar_set_fraction(GTK_PROGRESS_BAR(app->progress), (double)done / total);
        gtk_progress_bar_set_text(GTK_PROGRESS_BAR(app->progress), open);
    } else if (g_str_has_prefix(line, ":: ")) {
        gtk_progress_bar_set_text(GTK_PROGRESS_BAR(app->progress), line + 3);
        gtk_progress_bar_pulse(GTK_PROGRESS_BAR(app->progress));
    }
}

typedef struct {
    App *app;
    GDataInputStream *stream;
} Reader;

static void read_line(GObject *source, GAsyncResult *result, gpointer data) {
    Reader *reader = data;
    g_autofree char *line = g_data_input_stream_read_line_finish_utf8(G_DATA_INPUT_STREAM(source), result, NULL, NULL);
    if (!line) {
        g_object_unref(reader->stream);
        g_free(reader);
        return;
    }
    append_log(reader->app, line);
    g_data_input_stream_read_line_async(reader->stream, G_PRIORITY_DEFAULT, NULL, read_line, reader);
}

static void follow(App *app, GInputStream *pipe) {
    Reader *reader = g_new0(Reader, 1);
    reader->app = app;
    reader->stream = g_data_input_stream_new(pipe);
    g_data_input_stream_read_line_async(reader->stream, G_PRIORITY_DEFAULT, NULL, read_line, reader);
}

static void finished(GObject *source, GAsyncResult *result, gpointer data) {
    App *app = data;
    g_autoptr(GError) error = NULL;
    g_subprocess_wait_finish(G_SUBPROCESS(source), result, &error);
    int status = g_subprocess_get_if_exited(G_SUBPROCESS(source)) ? g_subprocess_get_exit_status(G_SUBPROCESS(source))
                                                                     : -1;
    gboolean installing = GPOINTER_TO_INT(g_object_get_data(source, "installing"));
    gboolean restart = app->needs_restart;
    app->busy = FALSE;
    gtk_progress_bar_set_fraction(GTK_PROGRESS_BAR(app->progress), status == 0 || status == 10 ? 1.0 : 0.0);
    // pkexec: 126 when the password dialog was dismissed, 127 when permission was refused.
    if (status == 126 || status == 127) {
        gtk_widget_set_visible(app->progress, FALSE);
        reload(app);
        return;
    }
    reload(app);
    if (status != 0 && status != 10) {
        gtk_label_set_text(GTK_LABEL(app->status), installing ? "The updates could not be installed"
                                                              : "Meldra could not check for updates");
        gtk_label_set_text(GTK_LABEL(app->detail), installing ? "Nothing was changed: Kiln puts back every package "
                                                                "of an update that stops partway. See Details."
                                                              : "See Details for what went wrong.");
        gtk_expander_set_expanded(GTK_EXPANDER(app->expander), TRUE);
    } else if (installing) {
        gtk_progress_bar_set_text(GTK_PROGRESS_BAR(app->progress), "Updates installed");
        gtk_widget_set_visible(app->restart, restart);
        if (restart)
            gtk_label_set_text(GTK_LABEL(app->detail), "Restart the computer to finish updating.");
    } else {
        gtk_widget_set_visible(app->progress, FALSE);
    }
}

static void run_updater(App *app, gboolean installing) {
    const char *check[] = {"/usr/bin/pkexec", UPDATER, "check", NULL};
    const char *apply[] = {"/usr/bin/pkexec", UPDATER, "apply", "--yes", NULL};
    g_autoptr(GError) error = NULL;
    GSubprocess *process = g_subprocess_newv(installing ? apply : check,
                                             G_SUBPROCESS_FLAGS_STDOUT_PIPE | G_SUBPROCESS_FLAGS_STDERR_MERGE, &error);
    if (!process) {
        gtk_label_set_text(GTK_LABEL(app->detail), error->message);
        return;
    }
    app->busy = TRUE;
    gtk_widget_set_sensitive(app->check, FALSE);
    gtk_widget_set_sensitive(app->install, FALSE);
    gtk_widget_set_visible(app->restart, FALSE);
    gtk_text_buffer_set_text(gtk_text_view_get_buffer(GTK_TEXT_VIEW(app->log)), "", 0);
    gtk_widget_set_visible(app->progress, TRUE);
    gtk_progress_bar_set_fraction(GTK_PROGRESS_BAR(app->progress), 0);
    gtk_progress_bar_set_text(GTK_PROGRESS_BAR(app->progress), installing ? "Installing updates" : "Checking");
    gtk_label_set_text(GTK_LABEL(app->status), installing ? "Installing updates\u2026" : "Checking for updates\u2026");
    g_object_set_data(G_OBJECT(process), "installing", GINT_TO_POINTER(installing));
    follow(app, g_subprocess_get_stdout_pipe(process));
    g_subprocess_wait_async(process, NULL, finished, app);
    g_object_unref(process);
}

static void check_clicked(GtkButton *button, gpointer data) {
    (void)button;
    run_updater(data, FALSE);
}

static void install_clicked(GtkButton *button, gpointer data) {
    (void)button;
    run_updater(data, TRUE);
}

static void restart_clicked(GtkButton *button, gpointer data) {
    (void)button, (void)data;
    // elogind's logind interface, as every desktop's power menu uses.
    g_autoptr(GDBusConnection) bus = g_bus_get_sync(G_BUS_TYPE_SYSTEM, NULL, NULL);
    if (bus)
        g_dbus_connection_call(bus, "org.freedesktop.login1", "/org/freedesktop/login1",
                               "org.freedesktop.login1.Manager", "Reboot", g_variant_new("(b)", TRUE), NULL,
                               G_DBUS_CALL_FLAGS_NONE, -1, NULL, NULL, NULL);
}

static void window_gone(GtkWidget *window, gpointer data) {
    (void)window;
    ((App *)data)->window = NULL;
}

static void show_window(App *app) {
    if (app->window) {
        gtk_window_present(GTK_WINDOW(app->window));
        return;
    }
    app->window = gtk_application_window_new(app->gtk);
    gtk_window_set_title(GTK_WINDOW(app->window), "Software Updates");
    gtk_window_set_default_size(GTK_WINDOW(app->window), 560, 600);
    gtk_window_set_icon_name(GTK_WINDOW(app->window), APP_ID);   // org.meldra.Updater.svg
    g_signal_connect(app->window, "destroy", G_CALLBACK(window_gone), app);
    GtkWidget *header = gtk_header_bar_new();
    app->check = gtk_button_new_with_mnemonic("_Check Now");
    g_signal_connect(app->check, "clicked", G_CALLBACK(check_clicked), app);
    gtk_header_bar_pack_start(GTK_HEADER_BAR(header), app->check);
    gtk_window_set_titlebar(GTK_WINDOW(app->window), header);

    GtkWidget *page = gtk_box_new(GTK_ORIENTATION_VERTICAL, 12);
    gtk_widget_set_margin_start(page, 24);
    gtk_widget_set_margin_end(page, 24);
    gtk_widget_set_margin_top(page, 24);
    gtk_widget_set_margin_bottom(page, 24);
    GtkWidget *icon = gtk_image_new_from_icon_name("software-update-available-symbolic");
    gtk_image_set_pixel_size(GTK_IMAGE(icon), 64);
    gtk_widget_add_css_class(icon, "dim-label");
    app->status = gtk_label_new("");
    gtk_widget_add_css_class(app->status, "title-2");
    gtk_label_set_wrap(GTK_LABEL(app->status), TRUE);
    app->detail = gtk_label_new("");
    gtk_label_set_wrap(GTK_LABEL(app->detail), TRUE);
    gtk_label_set_justify(GTK_LABEL(app->detail), GTK_JUSTIFY_CENTER);
    gtk_widget_add_css_class(app->detail, "dim-label");

    app->list = gtk_list_box_new();
    gtk_list_box_set_selection_mode(GTK_LIST_BOX(app->list), GTK_SELECTION_NONE);
    gtk_widget_add_css_class(app->list, "boxed-list");
    app->scroller = gtk_scrolled_window_new();
    gtk_scrolled_window_set_child(GTK_SCROLLED_WINDOW(app->scroller), app->list);
    gtk_scrolled_window_set_policy(GTK_SCROLLED_WINDOW(app->scroller), GTK_POLICY_NEVER, GTK_POLICY_AUTOMATIC);
    gtk_widget_set_vexpand(app->scroller, TRUE);

    app->progress = gtk_progress_bar_new();
    gtk_progress_bar_set_show_text(GTK_PROGRESS_BAR(app->progress), TRUE);
    gtk_progress_bar_set_pulse_step(GTK_PROGRESS_BAR(app->progress), 0.1);
    gtk_widget_set_visible(app->progress, FALSE);

    app->log = gtk_text_view_new();
    gtk_text_view_set_editable(GTK_TEXT_VIEW(app->log), FALSE);
    gtk_text_view_set_monospace(GTK_TEXT_VIEW(app->log), TRUE);
    gtk_text_view_set_wrap_mode(GTK_TEXT_VIEW(app->log), GTK_WRAP_WORD_CHAR);
    GtkWidget *log_scroller = gtk_scrolled_window_new();
    gtk_scrolled_window_set_child(GTK_SCROLLED_WINDOW(log_scroller), app->log);
    gtk_widget_set_size_request(log_scroller, -1, 160);
    app->expander = gtk_expander_new_with_mnemonic("_Details");
    gtk_expander_set_child(GTK_EXPANDER(app->expander), log_scroller);

    GtkWidget *buttons = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 12);
    gtk_widget_set_halign(buttons, GTK_ALIGN_END);
    app->restart = gtk_button_new_with_mnemonic("_Restart");
    gtk_widget_set_visible(app->restart, FALSE);
    g_signal_connect(app->restart, "clicked", G_CALLBACK(restart_clicked), app);
    app->install = gtk_button_new_with_mnemonic("_Install Updates");
    gtk_widget_add_css_class(app->install, "suggested-action");
    g_signal_connect(app->install, "clicked", G_CALLBACK(install_clicked), app);
    gtk_box_append(GTK_BOX(buttons), app->restart);
    gtk_box_append(GTK_BOX(buttons), app->install);

    gtk_box_append(GTK_BOX(page), icon);
    gtk_box_append(GTK_BOX(page), app->status);
    gtk_box_append(GTK_BOX(page), app->detail);
    gtk_box_append(GTK_BOX(page), app->scroller);
    gtk_box_append(GTK_BOX(page), app->progress);
    gtk_box_append(GTK_BOX(page), app->expander);
    gtk_box_append(GTK_BOX(page), buttons);
    gtk_window_set_child(GTK_WINDOW(app->window), page);
    reload(app);
    gtk_window_present(GTK_WINDOW(app->window));
}

static void open_action(GSimpleAction *action, GVariant *parameter, gpointer data) {
    (void)action, (void)parameter;
    show_window(data);
}

static void startup(GApplication *gtk, gpointer data) {
    App *app = data;
    GSimpleAction *open = g_simple_action_new("open", NULL);
    g_signal_connect(open, "activate", G_CALLBACK(open_action), app);
    g_action_map_add_action(G_ACTION_MAP(gtk), G_ACTION(open));
    g_object_unref(open);
    g_autoptr(GFile) file = g_file_new_for_path(AVAILABLE);
    app->monitor = g_file_monitor_file(file, G_FILE_MONITOR_WATCH_MOVES, NULL, NULL);
    if (app->monitor)
        g_signal_connect(app->monitor, "changed", G_CALLBACK(file_changed), app);
}

static int command_line(GApplication *gtk, GApplicationCommandLine *line, gpointer data) {
    App *app = data;
    int argc;
    g_auto(GStrv) argv = g_application_command_line_get_arguments(line, &argc);
    if (argc > 1 && g_strcmp0(argv[1], "--background") == 0) {
        if (!app->background) {
            app->background = TRUE;
            g_application_hold(gtk);   // stay running for the notification, with no window
            g_timeout_add_seconds(FIRST_LOOK_SECONDS, first_look, app);
        }
        return 0;
    }
    show_window(app);
    return 0;
}

static void activate(GApplication *gtk, gpointer data) {
    (void)gtk;
    show_window(data);
}

int main(int argc, char **argv) {
    App app = {0};
    app.gtk = gtk_application_new(APP_ID, G_APPLICATION_HANDLES_COMMAND_LINE);
    g_signal_connect(app.gtk, "startup", G_CALLBACK(startup), &app);
    g_signal_connect(app.gtk, "command-line", G_CALLBACK(command_line), &app);
    g_signal_connect(app.gtk, "activate", G_CALLBACK(activate), &app);
    int status = g_application_run(G_APPLICATION(app.gtk), argc, argv);
    g_clear_object(&app.monitor);
    g_object_unref(app.gtk);
    return status;
}
