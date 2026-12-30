// SPDX-License-Identifier: GPL-2.0-only
//
// Install Meldra: the graphical front end of meldra-install. A step-by-step window (a sidebar shows the steps):
//
//   Welcome     what the computer has against what Meldra needs (UEFI mode is required)
//   Keyboard    every layout xkeyboard-config knows, searchable
//   Time zone   every zone in tzdata's zone1970.tab, searchable, with the time there
//   Disk        the disks, what is on them now, and how to install: erase the disk, or alongside other systems on
//               an existing partition; disk encryption (its own password, or the account's) and a swap file
//   Account     full name, user name, password (with a strength hint), computer name, automatic login
//   Summary     everything chosen, and an explicit acknowledgement before anything is changed
//   Installing  `pkexec /usr/sbin/meldra-install --yes ...`, following its step and progress lines, with the full
//               output under Details
//   Finished    restart, or what went wrong with the log, which can be saved
//
// Passwords are handed over in private files (mode 0600 in $XDG_RUNTIME_DIR), never on a command line, and are
// deleted as soon as the installer finishes.

#include <fcntl.h>
#include <gio/gio.h>
#include <glib/gstdio.h>
#include <gtk/gtk.h>
#include <json-glib/json-glib.h>
#include <string.h>
#include <unistd.h>

#define INSTALLER "/usr/sbin/meldra-install"
#define MIN_BYTES (8ULL * 1024 * 1024 * 1024)
#define ESP_TYPE "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
#define XKB_LIST "/usr/share/xkeyboard-config-2/rules/evdev.lst"
#define ZONE_TABLE "/usr/share/zoneinfo/zone1970.tab"

enum { STEP_WELCOME, STEP_KEYBOARD, STEP_TIMEZONE, STEP_DISK, STEP_ACCOUNT, STEP_SUMMARY, STEP_INSTALL, STEPS };
static const char *step_names[STEPS] = {"Welcome", "Keyboard", "Time zone", "Disk", "Account", "Summary",
                                        "Install"};

typedef struct {
    GtkWidget *window, *stack, *step_labels[STEPS];
    // Welcome
    GtkWidget *welcome_next, *checks;
    // Keyboard
    GtkWidget *layouts, *layout_search, *layout_chosen;
    // Time zone
    GtkWidget *zones, *zone_search, *zone_time, *zone_chosen;
    // Disk
    GtkWidget *disks, *disk_note, *erase_mode, *alongside_mode, *partitions, *alongside_note;
    GtkWidget *encrypt, *encrypt_box, *same_password, *disk_password, *disk_again, *swap;
    // Account
    GtkWidget *full_name, *user, *password, *again, *strength, *hostname, *autologin, *account_note;
    gboolean user_edited, host_edited, filling;
    // Summary
    GtkWidget *summary, *ack, *install_button;
    // Progress and finish
    GtkWidget *progress, *progress_label, *log_view, *done_title, *done_text, *restart, *try_again, *save_log;
    GtkWidget *done_log;
    GtkTextBuffer *log;
    int step;
    double step_fraction;
    char *password_file, *disk_password_file;
    GString *errors;
    guint clock;
} Installer;

/* ------------------------------------------------------------------------------------------------ helpers */

static void go(Installer *app, int step, const char *page_name) {
    gtk_stack_set_visible_child_name(GTK_STACK(app->stack), page_name);
    for (int i = 0; i < STEPS; i++) {
        GtkWidget *label = app->step_labels[i];
        gtk_widget_remove_css_class(label, "current-step");
        gtk_widget_remove_css_class(label, "dim-label");
        if (i == step) gtk_widget_add_css_class(label, "current-step");
        else if (i > step) gtk_widget_add_css_class(label, "dim-label");
    }
}

static void set_heading(GtkWidget *label, const char *text) {
    char *markup = g_markup_printf_escaped("<span size='x-large' weight='bold'>%s</span>", text);
    gtk_label_set_markup(GTK_LABEL(label), markup);
    g_free(markup);
}

static GtkWidget *wrapped(const char *text, gboolean dim) {
    GtkWidget *label = gtk_label_new(text);
    gtk_label_set_wrap(GTK_LABEL(label), TRUE);
    gtk_label_set_xalign(GTK_LABEL(label), 0);
    if (dim) gtk_widget_add_css_class(label, "dim-label");
    return label;
}

static GtkWidget *page(const char *title, const char *subtitle) {
    GtkWidget *box = gtk_box_new(GTK_ORIENTATION_VERTICAL, 12);
    gtk_widget_set_margin_top(box, 28);
    gtk_widget_set_margin_bottom(box, 24);
    gtk_widget_set_margin_start(box, 36);
    gtk_widget_set_margin_end(box, 36);
    GtkWidget *heading = gtk_label_new(NULL);
    set_heading(heading, title);
    gtk_label_set_xalign(GTK_LABEL(heading), 0);
    gtk_box_append(GTK_BOX(box), heading);
    if (subtitle) gtk_box_append(GTK_BOX(box), wrapped(subtitle, TRUE));
    return box;
}

static GtkWidget *field_label(const char *text) {
    GtkWidget *label = gtk_label_new(text);
    gtk_label_set_xalign(GTK_LABEL(label), 0);
    gtk_widget_add_css_class(label, "heading");
    return label;
}

static GtkWidget *entry(const char *placeholder, gboolean secret) {
    GtkWidget *widget = secret ? gtk_password_entry_new() : gtk_entry_new();
    if (secret) {
        g_object_set(widget, "placeholder-text", placeholder, NULL);
        gtk_password_entry_set_show_peek_icon(GTK_PASSWORD_ENTRY(widget), TRUE);
    } else {
        gtk_entry_set_placeholder_text(GTK_ENTRY(widget), placeholder);
    }
    return widget;
}

static GtkWidget *button(const char *label, gboolean primary, GCallback callback, Installer *app) {
    GtkWidget *widget = gtk_button_new_with_label(label);
    if (primary) gtk_widget_add_css_class(widget, "suggested-action");
    g_signal_connect(widget, "clicked", callback, app);
    return widget;
}

static GtkWidget *buttons(GtkWidget *back, GtkWidget *next) {
    GtkWidget *row = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 8);
    gtk_widget_set_valign(row, GTK_ALIGN_END);
    gtk_widget_set_vexpand(row, TRUE);
    GtkWidget *spacer = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 0);
    gtk_widget_set_hexpand(spacer, TRUE);
    if (back) gtk_box_append(GTK_BOX(row), back);
    gtk_box_append(GTK_BOX(row), spacer);
    if (next) gtk_box_append(GTK_BOX(row), next);
    return row;
}

static GtkWidget *scrolled(GtkWidget *child, int min_height) {
    GtkWidget *scroll = gtk_scrolled_window_new();
    gtk_scrolled_window_set_child(GTK_SCROLLED_WINDOW(scroll), child);
    gtk_scrolled_window_set_policy(GTK_SCROLLED_WINDOW(scroll), GTK_POLICY_NEVER, GTK_POLICY_AUTOMATIC);
    gtk_widget_set_vexpand(scroll, TRUE);
    if (min_height) gtk_widget_set_size_request(scroll, -1, min_height);
    gtk_widget_add_css_class(scroll, "frame");
    return scroll;
}

// A list row with a title and a dimmed second line; "value" is kept on the row.
static GtkWidget *list_row(const char *title, const char *detail, const char *value) {
    GtkWidget *box = gtk_box_new(GTK_ORIENTATION_VERTICAL, 2);
    gtk_widget_set_margin_top(box, 6);
    gtk_widget_set_margin_bottom(box, 6);
    gtk_widget_set_margin_start(box, 10);
    gtk_widget_set_margin_end(box, 10);
    GtkWidget *first = gtk_label_new(title);
    gtk_label_set_xalign(GTK_LABEL(first), 0);
    gtk_label_set_ellipsize(GTK_LABEL(first), PANGO_ELLIPSIZE_END);
    gtk_box_append(GTK_BOX(box), first);
    if (detail && *detail) {
        GtkWidget *second = wrapped(detail, TRUE);
        gtk_box_append(GTK_BOX(box), second);
    }
    GtkWidget *row = gtk_list_box_row_new();
    gtk_list_box_row_set_child(GTK_LIST_BOX_ROW(row), box);
    // GTK does not name a row after the labels in it: a screen reader would read every row as "row".
    gtk_accessible_update_property(GTK_ACCESSIBLE(row), GTK_ACCESSIBLE_PROPERTY_LABEL, title,
                                   GTK_ACCESSIBLE_PROPERTY_DESCRIPTION, detail ? detail : "", -1);
    g_object_set_data_full(G_OBJECT(row), "value", g_strdup(value), g_free);
    g_object_set_data_full(G_OBJECT(row), "title", g_strdup(title), g_free);
    g_object_set_data_full(G_OBJECT(row), "search", g_utf8_casefold(title, -1), g_free);
    return row;
}

static const char *selected_value(GtkWidget *list, const char *key) {
    GtkListBoxRow *row = gtk_list_box_get_selected_row(GTK_LIST_BOX(list));
    return row ? g_object_get_data(G_OBJECT(row), key) : NULL;
}

static void clear_list(GtkWidget *list) {
    GtkWidget *child;
    while ((child = gtk_widget_get_first_child(list))) gtk_list_box_remove(GTK_LIST_BOX(list), child);
}

static gboolean search_filter(GtkListBoxRow *row, gpointer data) {
    const char *query = gtk_editable_get_text(GTK_EDITABLE(data));
    if (!*query) return TRUE;
    char *needle = g_utf8_casefold(query, -1);
    const char *haystack = g_object_get_data(G_OBJECT(row), "search");
    gboolean match = haystack && strstr(haystack, needle);
    g_free(needle);
    return match;
}

static void search_changed(GtkSearchEntry *search, gpointer list) {
    (void)search;
    gtk_list_box_invalidate_filter(GTK_LIST_BOX(list));
}

static void select_value(GtkWidget *list, const char *value) {
    for (GtkWidget *row = gtk_widget_get_first_child(list); row; row = gtk_widget_get_next_sibling(row)) {
        const char *row_value = g_object_get_data(G_OBJECT(row), "value");
        if (row_value && g_str_equal(row_value, value)) {
            gtk_list_box_select_row(GTK_LIST_BOX(list), GTK_LIST_BOX_ROW(row));
            return;
        }
    }
}

// Show the chosen row's title under a list, and keep it in view.
static void show_choice(GtkWidget *list, GtkWidget *label, const char *prefix) {
    GtkListBoxRow *row = gtk_list_box_get_selected_row(GTK_LIST_BOX(list));
    char *text = g_markup_printf_escaped("%s <b>%s</b>", prefix,
                                         row ? (const char *)g_object_get_data(G_OBJECT(row), "title") : "none");
    gtk_label_set_markup(GTK_LABEL(label), text);
    g_free(text);
}

static void scroll_to_choice(GtkWidget *list) {
    GtkListBoxRow *row = gtk_list_box_get_selected_row(GTK_LIST_BOX(list));
    if (row && gtk_widget_get_mapped(GTK_WIDGET(row))) gtk_widget_grab_focus(GTK_WIDGET(row));
}

static void layout_selected(GtkListBox *list, GtkListBoxRow *row, gpointer data) {
    (void)row;
    show_choice(GTK_WIDGET(list), ((Installer *)data)->layout_chosen, "Layout:");
}

static char *human_size(guint64 bytes) { return g_format_size_full(bytes, G_FORMAT_SIZE_DEFAULT); }

static void append_log(Installer *app, const char *line) {
    GtkTextIter end;
    gtk_text_buffer_get_end_iter(app->log, &end);
    gtk_text_buffer_insert(app->log, &end, line, -1);
    gtk_text_buffer_get_end_iter(app->log, &end);
    gtk_text_buffer_insert(app->log, &end, "\n", 1);
}

/* ------------------------------------------------------------------------------------------------ welcome */

static GtkWidget *check_row(const char *text, gboolean ok, gboolean required) {
    GtkWidget *row = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 10);
    // Drawn as text, so they look the same under every desktop's icon theme.
    GtkWidget *icon = gtk_label_new(ok ? "✔" : required ? "✖" : "!");
    gtk_widget_set_size_request(icon, 18, -1);
    gtk_widget_add_css_class(icon, ok ? "success" : required ? "error" : "warning");
    gtk_widget_add_css_class(icon, "heading");
    gtk_box_append(GTK_BOX(row), icon);
    gtk_box_append(GTK_BOX(row), wrapped(text, FALSE));
    return row;
}

static guint64 memory_bytes(void) {
    char *text = NULL;
    guint64 kib = 0;
    if (g_file_get_contents("/proc/meminfo", &text, NULL, NULL)) {
        const char *at = strstr(text, "MemTotal:");
        if (at) kib = g_ascii_strtoull(at + 9, NULL, 10);
    }
    g_free(text);
    return kib * 1024;
}

// FALSE when the computer runs on battery (it has one, and no power supply is online).
static gboolean on_power(void) {
    GDir *dir = g_dir_open("/sys/class/power_supply", 0, NULL);
    if (!dir) return TRUE;
    gboolean battery = FALSE, online = FALSE;
    const char *name;
    while ((name = g_dir_read_name(dir))) {
        char *type_path = g_build_filename("/sys/class/power_supply", name, "type", NULL);
        char *online_path = g_build_filename("/sys/class/power_supply", name, "online", NULL);
        char *type = NULL, *value = NULL;
        if (g_file_get_contents(type_path, &type, NULL, NULL)) {
            g_strstrip(type);
            if (g_str_equal(type, "Battery")) battery = TRUE;
            else if (g_file_get_contents(online_path, &value, NULL, NULL) && g_strstrip(value)[0] == '1')
                online = TRUE;
        }
        g_free(type);
        g_free(value);
        g_free(type_path);
        g_free(online_path);
    }
    g_dir_close(dir);
    return !battery || online;
}

static gboolean any_disk(void);

// The firmware's SecureBoot variable: four attribute bytes, then 1 when Secure Boot is enforcing.
static gboolean secure_boot_on(void) {
    char *data = NULL;
    gsize length = 0;
    gboolean on = g_file_get_contents(
        "/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c", &data, &length, NULL) &&
        length >= 5 && data[4] == 1;
    g_free(data);
    return on;
}

static void fill_checks(Installer *app) {
    GtkWidget *child;
    while ((child = gtk_widget_get_first_child(app->checks))) gtk_box_remove(GTK_BOX(app->checks), child);
    gboolean uefi = g_file_test("/sys/firmware/efi", G_FILE_TEST_IS_DIR);
    gboolean disk = any_disk();
    guint64 memory = memory_bytes();
    char *memory_text = human_size(memory);
    char *memory_line = g_strdup_printf("%s of memory (2 GB or more recommended)", memory_text);
    gtk_box_append(GTK_BOX(app->checks), check_row(
        uefi ? "The computer started in UEFI mode"
             : "The computer started in legacy BIOS mode. Meldra needs UEFI mode: restart, open the firmware "
               "settings, turn UEFI on, and start the live system again.", uefi, TRUE));
    gtk_box_append(GTK_BOX(app->checks), check_row(
        disk ? "There is a disk of at least 8 GB" : "No disk of at least 8 GB was found", disk, TRUE));
    gtk_box_append(GTK_BOX(app->checks), check_row(memory_line, memory >= 1900ULL * 1024 * 1024, FALSE));
    gtk_box_append(GTK_BOX(app->checks), check_row(
        on_power() ? "The computer is plugged in or has no battery"
                   : "The computer is running on battery: plug it in so it does not stop halfway", on_power(),
        FALSE));
    gtk_box_append(GTK_BOX(app->checks), check_row(
        secure_boot_on() ? "Secure Boot is on, and Meldra's key is enrolled: the installed system starts with it"
                         : "Secure Boot is off (Meldra also starts with it on, once its key is enrolled)",
        TRUE, FALSE));
    gtk_widget_set_sensitive(app->welcome_next, uefi && disk);
    g_free(memory_text);
    g_free(memory_line);
}

/* ------------------------------------------------------------------------------------------------ keyboard */

// "! layout" section of evdev.lst: "  us              English (US)".
static void load_layouts(Installer *app) {
    char *text = NULL;
    if (!g_file_get_contents(XKB_LIST, &text, NULL, NULL)) {
        gtk_list_box_append(GTK_LIST_BOX(app->layouts), list_row("English (US)", "us", "us"));
        return;
    }
    char **lines = g_strsplit(text, "\n", -1);
    gboolean in_layouts = FALSE;
    for (char **line = lines; *line; line++) {
        if ((*line)[0] == '!') {
            in_layouts = g_str_has_prefix(*line, "! layout");
            continue;
        }
        if (!in_layouts) continue;
        char *trimmed = g_strstrip(g_strdup(*line));
        char *space = strpbrk(trimmed, " \t");
        if (space && !g_str_has_prefix(trimmed, "custom")) {
            *space = '\0';
            char *description = g_strstrip(space + 1);
            GtkWidget *row = list_row(description, trimmed, trimmed);
            char *search = g_utf8_casefold(*line, -1);
            g_object_set_data_full(G_OBJECT(row), "search", search, g_free);
            gtk_list_box_append(GTK_LIST_BOX(app->layouts), row);
        }
        g_free(trimmed);
    }
    g_strfreev(lines);
    g_free(text);
}

static gint sort_by_title(GtkListBoxRow *a, GtkListBoxRow *b, gpointer data) {
    (void)data;
    return g_utf8_collate(g_object_get_data(G_OBJECT(a), "title"), g_object_get_data(G_OBJECT(b), "title"));
}

/* ------------------------------------------------------------------------------------------------ time zone */

// Country codes to names, from tzdata's iso3166.tab ("DE\tGermany").
static GHashTable *load_countries(void) {
    GHashTable *countries = g_hash_table_new_full(g_str_hash, g_str_equal, g_free, g_free);
    char *text = NULL;
    if (g_file_get_contents("/usr/share/zoneinfo/iso3166.tab", &text, NULL, NULL)) {
        char **lines = g_strsplit(text, "\n", -1);
        for (char **line = lines; *line; line++) {
            char *tab = strchr(*line, '\t');
            if (**line == '#' || !tab) continue;
            g_hash_table_insert(countries, g_strndup(*line, tab - *line), g_strdup(tab + 1));
        }
        g_strfreev(lines);
    }
    g_free(text);
    return countries;
}

static void load_zones(Installer *app) {
    gtk_list_box_append(GTK_LIST_BOX(app->zones), list_row("UTC", "Coordinated Universal Time", "UTC"));
    char *text = NULL;
    if (!g_file_get_contents(ZONE_TABLE, &text, NULL, NULL)) return;
    GHashTable *countries = load_countries();
    char **lines = g_strsplit(text, "\n", -1);
    for (char **line = lines; *line; line++) {
        if (!**line || **line == '#') continue;
        char **fields = g_strsplit(*line, "\t", -1);
        if (g_strv_length(fields) >= 3) {
            const char *zone = fields[2];
            const char *city = strrchr(zone, '/') ? strrchr(zone, '/') + 1 : zone;
            char *title = g_strdelimit(g_strdup(city), "_", ' ');
            const char *comment = g_strv_length(fields) >= 4 ? fields[3] : "";
            char **codes = g_strsplit(fields[0], ",", -1);
            const char *country = g_hash_table_lookup(countries, codes[0]);
            char *detail = g_strdup_printf("%s%s%s  ·  %s", country ? country : codes[0], *comment ? ", " : "",
                                           comment, zone);
            GString *names = g_string_new(NULL);
            for (char **code = codes; *code; code++) {
                const char *name = g_hash_table_lookup(countries, *code);
                g_string_append_printf(names, " %s", name ? name : *code);
            }
            g_strfreev(codes);
            GtkWidget *row = list_row(title, detail, zone);
            char *joined = g_strdup_printf("%s %s %s%s", title, zone, comment, names->str);
            g_string_free(names, TRUE);
            g_object_set_data_full(G_OBJECT(row), "search", g_utf8_casefold(joined, -1), g_free);
            g_free(joined);
            gtk_list_box_append(GTK_LIST_BOX(app->zones), row);
            g_free(title);
            g_free(detail);
        }
        g_strfreev(fields);
    }
    g_strfreev(lines);
    g_free(text);
    g_hash_table_unref(countries);
}

static gint sort_zones(GtkListBoxRow *a, GtkListBoxRow *b, gpointer data) {
    const char *first = g_object_get_data(G_OBJECT(a), "value"), *second = g_object_get_data(G_OBJECT(b), "value");
    if (g_str_equal(first, "UTC")) return -1;
    if (g_str_equal(second, "UTC")) return 1;
    return sort_by_title(a, b, data);
}

static void update_zone_time(Installer *app) {
    const char *zone = selected_value(app->zones, "value");
    if (!zone) {
        gtk_label_set_text(GTK_LABEL(app->zone_time), "");
        return;
    }
    GTimeZone *tz = g_time_zone_new_identifier(zone);
    if (!tz) tz = g_time_zone_new_utc();
    GDateTime *now = g_date_time_new_now(tz);
    char *when = g_date_time_format(now, "%A %H:%M (UTC%:z)");
    char *text = g_strdup_printf("Time there now: %s", when);
    gtk_label_set_text(GTK_LABEL(app->zone_time), text);
    g_free(text);
    g_free(when);
    g_date_time_unref(now);
    g_time_zone_unref(tz);
}

static void zone_selected(GtkListBox *list, GtkListBoxRow *row, gpointer data) {
    (void)row;
    Installer *app = data;
    update_zone_time(app);
    const char *zone = selected_value(GTK_WIDGET(list), "value");
    char *text = g_markup_printf_escaped("Time zone: <b>%s</b>", zone ? zone : "none");
    gtk_label_set_markup(GTK_LABEL(app->zone_chosen), text);
    g_free(text);
}

static gboolean tick(gpointer data) {
    update_zone_time(data);
    return G_SOURCE_CONTINUE;
}

/* ------------------------------------------------------------------------------------------------ disks */

static JsonArray *block_devices(JsonParser *parser) {
    char *out = NULL;
    const char *argv[] = {"lsblk", "-J", "-b", "-o",
                          "NAME,PATH,SIZE,MODEL,TYPE,RO,TRAN,FSTYPE,LABEL,PARTTYPE,PARTLABEL,MOUNTPOINTS", NULL};
    if (!g_spawn_sync(NULL, (char **)argv, NULL, G_SPAWN_SEARCH_PATH | G_SPAWN_STDERR_TO_DEV_NULL, NULL, NULL, &out,
                      NULL, NULL, NULL))
        return NULL;
    gboolean ok = json_parser_load_from_data(parser, out, -1, NULL);
    g_free(out);
    if (!ok) return NULL;
    JsonObject *root = json_node_get_object(json_parser_get_root(parser));
    return json_object_get_array_member(root, "blockdevices");
}

static const char *member(JsonObject *object, const char *name) {
    if (!json_object_has_member(object, name) || json_object_get_null_member(object, name)) return NULL;
    return json_object_get_string_member(object, name);
}

// TRUE when the device or one of its partitions is mounted at path (or anywhere, for path NULL).
static gboolean mounted_at(JsonObject *device, const char *path) {
    if (json_object_has_member(device, "mountpoints")) {
        JsonArray *points = json_object_get_array_member(device, "mountpoints");
        for (guint i = 0; points && i < json_array_get_length(points); i++) {
            JsonNode *node = json_array_get_element(points, i);
            if (JSON_NODE_HOLDS_VALUE(node) && (!path || g_str_has_prefix(json_node_get_string(node), path)))
                return TRUE;
        }
    }
    JsonArray *children = json_object_has_member(device, "children")
                              ? json_object_get_array_member(device, "children") : NULL;
    for (guint i = 0; children && i < json_array_get_length(children); i++)
        if (mounted_at(json_array_get_object_element(children, i), path)) return TRUE;
    return FALSE;
}

// Whole, writable disks of at least 8 GB that do not hold the running live system.
static gboolean usable_disk(JsonObject *device) {
    if (mounted_at(device, "/mnt/meldra-live/medium")) return FALSE;
    const char *type = member(device, "type"), *name = member(device, "name");
    return type && g_str_equal(type, "disk") && !json_object_get_boolean_member_with_default(device, "ro", FALSE) &&
           (guint64)json_object_get_int_member_with_default(device, "size", 0) >= MIN_BYTES && name &&
           !g_str_has_prefix(name, "zram") && !g_str_has_prefix(name, "loop");
}

static gboolean any_disk(void) {
    JsonParser *parser = json_parser_new();
    JsonArray *devices = block_devices(parser);
    gboolean found = FALSE;
    for (guint i = 0; devices && i < json_array_get_length(devices); i++)
        found |= usable_disk(json_array_get_object_element(devices, i));
    g_object_unref(parser);
    return found;
}

// A friendly name for what a partition holds now.
static char *describe_partition(JsonObject *part) {
    const char *fstype = member(part, "fstype"), *label = member(part, "label"),
               *parttype = member(part, "parttype"), *partlabel = member(part, "partlabel");
    char *size = human_size((guint64)json_object_get_int_member_with_default(part, "size", 0));
    const char *what = "Unformatted";
    if (parttype && g_ascii_strcasecmp(parttype, ESP_TYPE) == 0) what = "EFI system partition";
    else if (partlabel && g_str_equal(partlabel, "meldra-root")) what = "Meldra";
    else if (fstype && g_str_equal(fstype, "ntfs")) what = "Windows (NTFS)";
    else if (fstype && g_str_equal(fstype, "crypto_LUKS")) what = "Encrypted (LUKS)";
    else if (fstype && g_str_equal(fstype, "swap")) what = "Swap";
    else if (fstype) what = fstype;
    char *text = g_strdup_printf("%s, %s%s%s%s", what, size, label ? " (" : "", label ? label : "", label ? ")" : "");
    g_free(size);
    return text;
}

static void disk_changed(Installer *app);

static void load_disks(Installer *app) {
    clear_list(app->disks);
    JsonParser *parser = json_parser_new();
    JsonArray *devices = block_devices(parser);
    int found = 0;
    for (guint i = 0; devices && i < json_array_get_length(devices); i++) {
        JsonObject *device = json_array_get_object_element(devices, i);
        if (!usable_disk(device)) continue;
        const char *model = member(device, "model"), *transport = member(device, "tran"),
                   *path = member(device, "path");
        char *size = human_size((guint64)json_object_get_int_member_with_default(device, "size", 0));
        char *model_text = model && *model ? g_strstrip(g_strdup(model)) : g_strdup("Disk");
        char *title = g_strdup_printf("%s — %s%s%s  (%s)", model_text, size, transport ? " · " : "",
                                      transport ? transport : "", path);
        GString *contents = g_string_new(NULL);
        JsonArray *children = json_object_has_member(device, "children")
                                  ? json_object_get_array_member(device, "children") : NULL;
        for (guint c = 0; children && c < json_array_get_length(children); c++) {
            char *part = describe_partition(json_array_get_object_element(children, c));
            g_string_append_printf(contents, "%s%s", contents->len ? "; " : "Now: ", part);
            g_free(part);
        }
        if (!contents->len) g_string_append(contents, "Now: empty, or no partitions");
        GtkWidget *row = list_row(title, contents->str, path);
        g_object_set_data_full(G_OBJECT(row), "label", g_strdup(title), g_free);
        gtk_list_box_append(GTK_LIST_BOX(app->disks), row);
        if (!found) gtk_list_box_select_row(GTK_LIST_BOX(app->disks), GTK_LIST_BOX_ROW(row));
        found++;
        g_string_free(contents, TRUE);
        g_free(title);
        g_free(model_text);
        g_free(size);
    }
    g_object_unref(parser);
    gtk_label_set_text(GTK_LABEL(app->disk_note),
                       found ? "" : "No suitable disk was found. Meldra needs a disk of at least 8 GB.");
    disk_changed(app);
}

// Partitions of the chosen disk that could hold Meldra (alongside mode), and the disk's EFI system partition.
static void load_partitions(Installer *app) {
    GtkStringList *model = gtk_string_list_new(NULL);
    GPtrArray *paths = g_ptr_array_new_with_free_func(g_free);
    char *esp = NULL;
    const char *disk = selected_value(app->disks, "value");
    JsonParser *parser = json_parser_new();
    JsonArray *devices = disk ? block_devices(parser) : NULL;
    for (guint i = 0; devices && i < json_array_get_length(devices); i++) {
        JsonObject *device = json_array_get_object_element(devices, i);
        const char *path = member(device, "path");
        if (!path || !g_str_equal(path, disk) || !json_object_has_member(device, "children")) continue;
        JsonArray *children = json_object_get_array_member(device, "children");
        for (guint c = 0; c < json_array_get_length(children); c++) {
            JsonObject *part = json_array_get_object_element(children, c);
            const char *parttype = member(part, "parttype"), *part_path = member(part, "path");
            if (!part_path) continue;
            if (parttype && g_ascii_strcasecmp(parttype, ESP_TYPE) == 0) {
                if (!esp) esp = g_strdup(part_path);
                continue;
            }
            if ((guint64)json_object_get_int_member_with_default(part, "size", 0) < MIN_BYTES) continue;
            char *what = describe_partition(part);
            char *text = g_strdup_printf("%s — %s", part_path, what);
            gtk_string_list_append(model, text);
            g_ptr_array_add(paths, g_strdup(part_path));
            g_free(text);
            g_free(what);
        }
    }
    g_object_unref(parser);
    gtk_drop_down_set_model(GTK_DROP_DOWN(app->partitions), G_LIST_MODEL(model));
    g_object_unref(model);
    g_object_set_data_full(G_OBJECT(app->partitions), "paths", paths, (GDestroyNotify)g_ptr_array_unref);
    g_object_set_data_full(G_OBJECT(app->partitions), "esp", esp, g_free);
    gboolean possible = esp && paths->len;
    gtk_widget_set_sensitive(app->alongside_mode, possible);
    if (!possible && gtk_check_button_get_active(GTK_CHECK_BUTTON(app->alongside_mode)))
        gtk_check_button_set_active(GTK_CHECK_BUTTON(app->erase_mode), TRUE);
    gtk_label_set_text(GTK_LABEL(app->alongside_note),
                       !disk ? "" :
                       !esp ? "Installing alongside needs an EFI system partition on this disk; there is none." :
                       !paths->len ? "Installing alongside needs a free partition of at least 8 GB on this disk. "
                                     "Make one first (for example by shrinking Windows in its Disk Management)." :
                       "Only the chosen partition is erased; other partitions and systems stay as they are.");
}

static const char *chosen_partition(Installer *app) {
    GPtrArray *paths = g_object_get_data(G_OBJECT(app->partitions), "paths");
    guint index = gtk_drop_down_get_selected(GTK_DROP_DOWN(app->partitions));
    return paths && index < paths->len ? g_ptr_array_index(paths, index) : NULL;
}

static gboolean alongside(Installer *app) {
    return gtk_check_button_get_active(GTK_CHECK_BUTTON(app->alongside_mode));
}

static void update_mode(Installer *app) {
    gtk_widget_set_visible(app->partitions, alongside(app));
}

static void disk_changed(Installer *app) {
    load_partitions(app);
    update_mode(app);
}

static void disk_selected(GtkListBox *list, GtkListBoxRow *row, gpointer data) {
    (void)list;
    (void)row;
    disk_changed(data);
}

static void mode_toggled(GtkCheckButton *check, gpointer data) {
    (void)check;
    update_mode(data);
}

static void encrypt_toggled(Installer *app) {
    gboolean on = gtk_check_button_get_active(GTK_CHECK_BUTTON(app->encrypt));
    gtk_widget_set_visible(app->encrypt_box, on);
    gboolean own = on && !gtk_check_button_get_active(GTK_CHECK_BUTTON(app->same_password));
    gtk_widget_set_visible(app->disk_password, own);
    gtk_widget_set_visible(app->disk_again, own);
}

static void encrypt_changed(GtkCheckButton *check, gpointer data) {
    (void)check;
    encrypt_toggled(data);
}

static guint swap_gib(Installer *app) {
    static const guint sizes[] = {0, 2, 4, 8, 16};
    guint index = gtk_drop_down_get_selected(GTK_DROP_DOWN(app->swap));
    return index < G_N_ELEMENTS(sizes) ? sizes[index] : 0;
}

/* ------------------------------------------------------------------------------------------------ account */

// "Alex Doe" -> "alex"; letters and digits only, starting with a letter.
static char *user_from_name(const char *name) {
    GString *user = g_string_new(NULL);
    char *ascii = g_str_to_ascii(name, NULL);
    for (const char *c = ascii; *c && *c != ' ' && user->len < 31; c++) {
        char lower = g_ascii_tolower(*c);
        if (g_ascii_islower(lower) || (user->len && (g_ascii_isdigit(lower) || lower == '-' || lower == '_')))
            g_string_append_c(user, lower);
    }
    g_free(ascii);
    return g_string_free(user, FALSE);
}

static void full_name_changed(GtkEditable *editable, gpointer data) {
    Installer *app = data;
    if (app->user_edited) return;
    char *user = user_from_name(gtk_editable_get_text(editable));
    app->filling = TRUE;
    gtk_editable_set_text(GTK_EDITABLE(app->user), user);
    if (!app->host_edited) {
        char *host = *user ? g_strdup_printf("%s-meldra", user) : g_strdup("meldra");
        gtk_editable_set_text(GTK_EDITABLE(app->hostname), host);
        g_free(host);
    }
    app->filling = FALSE;
    g_free(user);
}

static void user_changed(GtkEditable *editable, gpointer data) {
    (void)editable;
    Installer *app = data;
    if (!app->filling) app->user_edited = TRUE;
}

static void host_changed(GtkEditable *editable, gpointer data) {
    (void)editable;
    Installer *app = data;
    if (!app->filling) app->host_edited = TRUE;
}

// A rough strength hint: length and the kinds of characters used.
static void password_changed(GtkEditable *editable, gpointer data) {
    Installer *app = data;
    const char *text = gtk_editable_get_text(editable);
    gboolean lower = FALSE, upper = FALSE, digit = FALSE, other = FALSE;
    for (const char *c = text; *c; c++) {
        if (g_ascii_islower(*c)) lower = TRUE;
        else if (g_ascii_isupper(*c)) upper = TRUE;
        else if (g_ascii_isdigit(*c)) digit = TRUE;
        else other = TRUE;
    }
    glong length = g_utf8_strlen(text, -1);
    int kinds = lower + upper + digit + other;
    const char *verdict = !length ? "" : length < 6 ? "Strength: too short" :
                          length < 10 && kinds < 3 ? "Strength: weak" :
                          length < 14 && kinds < 3 ? "Strength: fair" : "Strength: strong";
    gtk_label_set_text(GTK_LABEL(app->strength), verdict);
}

static gboolean valid_name(const char *text, gboolean user) {
    if (!*text || strlen(text) > (user ? 31 : 63)) return FALSE;
    if (user && !g_ascii_islower(text[0]) && text[0] != '_') return FALSE;
    if (!user && text[0] == '-') return FALSE;
    for (const char *c = text; *c; c++) {
        gboolean ok = user ? (g_ascii_islower(*c) || g_ascii_isdigit(*c) || *c == '-' || *c == '_')
                           : (g_ascii_isalnum(*c) || *c == '-');
        if (!ok) return FALSE;
    }
    static const char *reserved[] = {"root", "greeter", "messagebus", "polkitd", "nobody", "daemon", "bin", "sys",
                                     "adm", "audio", "video", "input", "wheel", "users", NULL};
    for (int i = 0; user && reserved[i]; i++)
        if (g_str_equal(text, reserved[i])) return FALSE;
    return TRUE;
}

/* ------------------------------------------------------------------------------------------------ navigation */

static void to_welcome(GtkButton *b, gpointer data) { (void)b; go(data, STEP_WELCOME, "welcome"); }
static void to_keyboard(GtkButton *b, gpointer data) {
    (void)b;
    Installer *app = data;
    go(app, STEP_KEYBOARD, "keyboard");
    scroll_to_choice(app->layouts);
}

static void to_timezone(GtkButton *b, gpointer data) {
    (void)b;
    Installer *app = data;
    if (!selected_value(app->layouts, "value")) return;
    go(app, STEP_TIMEZONE, "timezone");
    scroll_to_choice(app->zones);
}

static void to_disk(GtkButton *b, gpointer data) {
    (void)b;
    Installer *app = data;
    if (!selected_value(app->zones, "value")) return;
    load_disks(app);
    go(app, STEP_DISK, "disk");
}

static void to_account(GtkButton *b, gpointer data) {
    (void)b;
    Installer *app = data;
    const char *problem = NULL;
    gboolean encrypt = gtk_check_button_get_active(GTK_CHECK_BUTTON(app->encrypt));
    gboolean own = encrypt && !gtk_check_button_get_active(GTK_CHECK_BUTTON(app->same_password));
    const char *disk_password = gtk_editable_get_text(GTK_EDITABLE(app->disk_password));
    if (!selected_value(app->disks, "value")) problem = "Choose a disk first.";
    else if (alongside(app) && !chosen_partition(app)) problem = "Choose the partition for Meldra.";
    else if (own && g_utf8_strlen(disk_password, -1) < 8)
        problem = "The disk encryption password needs at least 8 characters.";
    else if (own && !g_str_equal(disk_password, gtk_editable_get_text(GTK_EDITABLE(app->disk_again))))
        problem = "The disk encryption passwords do not match.";
    gtk_label_set_text(GTK_LABEL(app->disk_note), problem ? problem : "");
    if (problem) return;
    go(app, STEP_ACCOUNT, "account");
}

static void to_summary(GtkButton *b, gpointer data) {
    (void)b;
    Installer *app = data;
    const char *full_name = gtk_editable_get_text(GTK_EDITABLE(app->full_name));
    const char *user = gtk_editable_get_text(GTK_EDITABLE(app->user));
    const char *host = gtk_editable_get_text(GTK_EDITABLE(app->hostname));
    const char *password = gtk_editable_get_text(GTK_EDITABLE(app->password));
    gboolean encrypt = gtk_check_button_get_active(GTK_CHECK_BUTTON(app->encrypt));
    gboolean same = gtk_check_button_get_active(GTK_CHECK_BUTTON(app->same_password));
    const char *problem = NULL;
    if (strpbrk(full_name, ":\\\n")) problem = "The full name may not contain : or \\.";
    else if (!valid_name(user, TRUE))
        problem = "User names use lower-case letters, digits, - and _, start with a letter, and are not a "
                  "system name such as root.";
    else if (!valid_name(host, FALSE)) problem = "Computer names use letters, digits and - (not first).";
    else if (!*password) problem = "Choose a password.";
    else if (!g_str_equal(password, gtk_editable_get_text(GTK_EDITABLE(app->again))))
        problem = "The passwords do not match.";
    else if (encrypt && same && g_utf8_strlen(password, -1) < 8)
        problem = "It also unlocks the encrypted disk, so the password needs at least 8 characters.";
    gtk_label_set_text(GTK_LABEL(app->account_note), problem ? problem : "");
    if (problem) return;

    const char *disk_label = selected_value(app->disks, "label");
    char *where = alongside(app)
        ? g_strdup_printf("Alongside other systems, on %s (only this partition is erased)", chosen_partition(app))
        : g_strdup_printf("The whole disk: %s", disk_label);
    guint swap = swap_gib(app);
    char *swap_text = swap ? g_strdup_printf("%u GB swap file", swap) : g_strdup("None");
    char *account = *full_name ? g_strdup_printf("%s (%s)", full_name, user) : g_strdup(user);
    const char *rows[][2] = {
        {"Install on", where},
        {"Encryption", !encrypt ? "Off" : same ? "On, unlocked with the account password"
                                               : "On, with its own password"},
        {"Swap", swap_text},
        {"Keyboard", selected_value(app->layouts, "title")},
        {"Time zone", selected_value(app->zones, "value")},
        {"Account", account},
        {"Computer name", host},
        {"Log in", gtk_check_button_get_active(GTK_CHECK_BUTTON(app->autologin))
                       ? "Automatically, without the password" : "At the login screen, with the password"},
    };
    GtkWidget *child;
    while ((child = gtk_widget_get_first_child(app->summary))) gtk_grid_remove(GTK_GRID(app->summary), child);
    for (guint i = 0; i < G_N_ELEMENTS(rows); i++) {
        GtkWidget *name = gtk_label_new(rows[i][0]);
        gtk_label_set_xalign(GTK_LABEL(name), 1);
        gtk_label_set_yalign(GTK_LABEL(name), 0);
        gtk_widget_add_css_class(name, "dim-label");
        // One line each, ellipsized: wrapped labels in a grid make GTK ask for a much taller window.
        GtkWidget *value = gtk_label_new(rows[i][1]);
        gtk_label_set_xalign(GTK_LABEL(value), 0);
        gtk_label_set_ellipsize(GTK_LABEL(value), PANGO_ELLIPSIZE_END);
        gtk_widget_set_tooltip_text(value, rows[i][1]);
        gtk_widget_set_hexpand(value, TRUE);
        gtk_grid_attach(GTK_GRID(app->summary), name, 0, (int)i, 1, 1);
        gtk_grid_attach(GTK_GRID(app->summary), value, 1, (int)i, 1, 1);
    }
    g_free(account);
    gtk_check_button_set_label(GTK_CHECK_BUTTON(app->ack),
                               alongside(app) ? "_I understand that everything on the chosen partition will be erased"
                                              : "_I understand that everything on this disk will be erased");
    gtk_button_set_label(GTK_BUTTON(app->install_button), alongside(app) ? "Install" : "Erase disk and install");
    gtk_check_button_set_active(GTK_CHECK_BUTTON(app->ack), FALSE);
    g_free(where);
    g_free(swap_text);
    go(app, STEP_SUMMARY, "summary");
}

static void to_disk_back(GtkButton *b, gpointer data) { (void)b; go(data, STEP_DISK, "disk"); }
static void to_timezone_back(GtkButton *b, gpointer data) { (void)b; go(data, STEP_TIMEZONE, "timezone"); }
static void to_account_back(GtkButton *b, gpointer data) { (void)b; go(data, STEP_ACCOUNT, "account"); }

static void ack_toggled(GtkCheckButton *check, gpointer data) {
    gtk_widget_set_sensitive(((Installer *)data)->install_button, gtk_check_button_get_active(check));
}

/* ------------------------------------------------------------------------------------------------ install */

static void forget_passwords(Installer *app) {
    if (app->password_file) {
        g_unlink(app->password_file);
        g_clear_pointer(&app->password_file, g_free);
    }
    if (app->disk_password_file) {
        g_unlink(app->disk_password_file);
        g_clear_pointer(&app->disk_password_file, g_free);
    }
}

static char *secret_file(const char *secret) {
    char *path = g_build_filename(g_get_user_runtime_dir(), "meldra-install-XXXXXX", NULL);
    int fd = g_mkstemp_full(path, O_WRONLY, 0600);
    if (fd < 0) {
        g_free(path);
        return NULL;
    }
    gboolean written = write(fd, secret, strlen(secret)) == (ssize_t)strlen(secret) && write(fd, "\n", 1) == 1;
    close(fd);
    if (!written) {
        g_unlink(path);
        g_free(path);
        return NULL;
    }
    return path;
}

static void finished(Installer *app, gboolean ok, const char *why) {
    forget_passwords(app);
    gtk_widget_set_visible(app->try_again, !ok);
    gtk_widget_set_visible(app->save_log, !ok);
    gtk_widget_set_visible(app->done_log, !ok);
    gtk_widget_set_visible(app->restart, ok);
    if (ok) {
        set_heading(app->done_title, "Meldra is installed");
        gtk_label_set_text(GTK_LABEL(app->done_text),
                           "Restart the computer and remove the installation media when it turns off. If Meldra "
                           "does not start, choose \"Meldra OS\" in the firmware's boot menu.");
    } else {
        set_heading(app->done_title, "Installation failed");
        char *text = g_strdup_printf("%s\n\nThe details are below. Nothing outside the chosen %s was changed.",
                                     why && *why ? why : "The installer stopped with an error.",
                                     alongside(app) ? "partition" : "disk");
        gtk_label_set_text(GTK_LABEL(app->done_text), text);
        g_free(text);
    }
    go(app, STEP_INSTALL, "done");
}

static void read_line(GObject *source, GAsyncResult *result, gpointer data);

static void wait_done(GObject *source, GAsyncResult *result, gpointer data) {
    Installer *app = data;
    GError *error = NULL;
    gboolean ok = g_subprocess_wait_check_finish(G_SUBPROCESS(source), result, &error);
    if (!ok && error && (g_error_matches(error, G_SPAWN_EXIT_ERROR, 126) ||
                         g_error_matches(error, G_SPAWN_EXIT_ERROR, 127)))
        finished(app, FALSE, "Permission to install was not granted.");
    else
        finished(app, ok, app->errors->str);
    g_clear_error(&error);
}

// Overall progress: copying the system (step 3) is most of the time.
static const double step_start[] = {0, 0.00, 0.03, 0.08, 0.90, 0.95, 0.98, 1.0};

static void show_progress(Installer *app, int step, double within) {
    if (step < 1 || step > 6) return;
    double fraction = step_start[step] + (step_start[step + 1] - step_start[step]) * within;
    gtk_progress_bar_set_fraction(GTK_PROGRESS_BAR(app->progress), fraction);
    char *percent = g_strdup_printf("%d%%", (int)(fraction * 100));
    gtk_progress_bar_set_text(GTK_PROGRESS_BAR(app->progress), percent);
    g_free(percent);
}

static void read_line(GObject *source, GAsyncResult *result, gpointer data) {
    Installer *app = data;
    char *line = g_data_input_stream_read_line_finish(G_DATA_INPUT_STREAM(source), result, NULL, NULL);
    if (!line) return;
    int step = 0, total = 0, percent = 0;
    const char *at = strstr(line, "step ");
    if (g_str_has_prefix(line, "meldra-install: progress ") && sscanf(line + 25, "%d", &percent) == 1) {
        show_progress(app, app->step, percent / 100.0);
    } else {
        append_log(app, line);
        if (at && sscanf(at, "step %d/%d", &step, &total) == 2 && total > 0) {
            app->step = step;
            show_progress(app, step, 0);
            const char *colon = strchr(at, ':');
            char *what = g_strdup(colon ? colon + 2 : line);
            what[0] = g_ascii_toupper(what[0]);
            gtk_label_set_text(GTK_LABEL(app->progress_label), what);
            g_free(what);
        } else if (strstr(line, "meldra-install: done")) {
            gtk_progress_bar_set_fraction(GTK_PROGRESS_BAR(app->progress), 1.0);
        }
    }
    g_free(line);
    g_data_input_stream_read_line_async(G_DATA_INPUT_STREAM(source), G_PRIORITY_DEFAULT, NULL, read_line, app);
}

static void read_errors(GObject *source, GAsyncResult *result, gpointer data) {
    Installer *app = data;
    char *line = g_data_input_stream_read_line_finish(G_DATA_INPUT_STREAM(source), result, NULL, NULL);
    if (!line) return;
    append_log(app, line);
    if (g_str_has_prefix(line, "meldra-install: error: ")) {
        if (app->errors->len) g_string_append_c(app->errors, '\n');
        char *message = g_strdup(line + 23);
        message[0] = g_ascii_toupper(message[0]);
        g_string_append(app->errors, message);
        g_free(message);
    }
    g_free(line);
    g_data_input_stream_read_line_async(G_DATA_INPUT_STREAM(source), G_PRIORITY_DEFAULT, NULL, read_errors, app);
}

static void install(GtkButton *b, gpointer data) {
    (void)b;
    Installer *app = data;
    GError *error = NULL;
    gboolean encrypt = gtk_check_button_get_active(GTK_CHECK_BUTTON(app->encrypt));
    gboolean own = encrypt && !gtk_check_button_get_active(GTK_CHECK_BUTTON(app->same_password));
    app->password_file = secret_file(gtk_editable_get_text(GTK_EDITABLE(app->password)));
    if (own) app->disk_password_file = secret_file(gtk_editable_get_text(GTK_EDITABLE(app->disk_password)));
    for (GtkWidget **secret = (GtkWidget *[]){app->password, app->again, app->disk_password, app->disk_again, NULL};
         *secret; secret++)
        gtk_editable_set_text(GTK_EDITABLE(*secret), "");
    if (!app->password_file || (own && !app->disk_password_file)) {
        finished(app, FALSE, "Could not prepare the installation.");
        return;
    }
    g_string_truncate(app->errors, 0);
    gtk_text_buffer_set_text(app->log, "", 0);
    app->step = 0;
    gtk_progress_bar_set_fraction(GTK_PROGRESS_BAR(app->progress), 0);
    gtk_progress_bar_set_text(GTK_PROGRESS_BAR(app->progress), "0%");
    gtk_label_set_text(GTK_LABEL(app->progress_label), "Waiting for permission");
    go(app, STEP_INSTALL, "progress");

    GPtrArray *arguments = g_ptr_array_new_with_free_func(g_free);
    const char *fixed[] = {"/usr/bin/pkexec", INSTALLER, "--yes",
                           "--user", gtk_editable_get_text(GTK_EDITABLE(app->user)),
                           "--full-name", gtk_editable_get_text(GTK_EDITABLE(app->full_name)),
                           "--hostname", gtk_editable_get_text(GTK_EDITABLE(app->hostname)),
                           "--keyboard-layout", selected_value(app->layouts, "value"),
                           "--timezone", selected_value(app->zones, "value"),
                           "--password-file", app->password_file, NULL};
    for (int i = 0; fixed[i]; i++) g_ptr_array_add(arguments, g_strdup(fixed[i]));
    g_ptr_array_add(arguments, g_strdup("--swap"));
    g_ptr_array_add(arguments, g_strdup_printf("%u", swap_gib(app)));
    if (gtk_check_button_get_active(GTK_CHECK_BUTTON(app->autologin)))
        g_ptr_array_add(arguments, g_strdup("--autologin"));
    if (encrypt) g_ptr_array_add(arguments, g_strdup("--encrypt"));
    if (own) {
        g_ptr_array_add(arguments, g_strdup("--encryption-password-file"));
        g_ptr_array_add(arguments, g_strdup(app->disk_password_file));
    }
    if (alongside(app)) {
        g_ptr_array_add(arguments, g_strdup("--alongside"));
        g_ptr_array_add(arguments, g_strdup("--esp"));
        g_ptr_array_add(arguments, g_strdup(g_object_get_data(G_OBJECT(app->partitions), "esp")));
        g_ptr_array_add(arguments, g_strdup("--root-partition"));
        g_ptr_array_add(arguments, g_strdup(chosen_partition(app)));
    }
    g_ptr_array_add(arguments, g_strdup(selected_value(app->disks, "value")));
    g_ptr_array_add(arguments, NULL);
    GSubprocess *process = g_subprocess_newv((const gchar *const *)arguments->pdata,
                                             G_SUBPROCESS_FLAGS_STDOUT_PIPE | G_SUBPROCESS_FLAGS_STDERR_PIPE, &error);
    g_ptr_array_free(arguments, TRUE);
    if (!process) {
        finished(app, FALSE, error->message);
        g_clear_error(&error);
        return;
    }
    GDataInputStream *out = g_data_input_stream_new(g_subprocess_get_stdout_pipe(process));
    GDataInputStream *err = g_data_input_stream_new(g_subprocess_get_stderr_pipe(process));
    g_data_input_stream_read_line_async(out, G_PRIORITY_DEFAULT, NULL, read_line, app);
    g_data_input_stream_read_line_async(err, G_PRIORITY_DEFAULT, NULL, read_errors, app);
    g_subprocess_wait_check_async(process, NULL, wait_done, app);
}

static void try_again(GtkButton *b, gpointer data) {
    (void)b;
    Installer *app = data;
    // The passwords were cleared when the install started; the disk list may have changed.
    load_disks(app);
    go(app, STEP_DISK, "disk");
}

static void save_log(GtkButton *b, gpointer data) {
    Installer *app = data;
    GtkTextIter start, end;
    gtk_text_buffer_get_bounds(app->log, &start, &end);
    char *text = gtk_text_buffer_get_text(app->log, &start, &end, FALSE);
    char *path = g_build_filename(g_get_home_dir(), "meldra-install.log", NULL);
    gboolean ok = g_file_set_contents(path, text, -1, NULL);
    char *label = ok ? g_strdup_printf("Saved to %s", path) : g_strdup("Could not save the log");
    gtk_button_set_label(b, label);
    g_free(label);
    g_free(path);
    g_free(text);
}

static void restart(GtkButton *b, gpointer data) {
    (void)b;
    (void)data;
    const char *argv[] = {"/usr/bin/loginctl", "reboot", NULL};
    g_spawn_async(NULL, (char **)argv, NULL, G_SPAWN_DEFAULT, NULL, NULL, NULL, NULL);
}

static void quit(GtkButton *b, gpointer data) {
    (void)b;
    gtk_window_destroy(GTK_WINDOW(((Installer *)data)->window));
}

/* ------------------------------------------------------------------------------------------------ window */

static GtkWidget *sidebar(Installer *app) {
    GtkWidget *box = gtk_box_new(GTK_ORIENTATION_VERTICAL, 10);
    gtk_widget_add_css_class(box, "installer-sidebar");
    gtk_widget_set_size_request(box, 170, -1);
    GtkWidget *brand = gtk_label_new(NULL);
    gtk_label_set_markup(GTK_LABEL(brand), "<span size='large' weight='bold'>Meldra OS</span>");
    gtk_label_set_xalign(GTK_LABEL(brand), 0);
    gtk_widget_set_margin_bottom(brand, 14);
    gtk_box_append(GTK_BOX(box), brand);
    for (int i = 0; i < STEPS; i++) {
        char *text = g_strdup_printf("%d   %s", i + 1, step_names[i]);
        app->step_labels[i] = gtk_label_new(text);
        gtk_label_set_xalign(GTK_LABEL(app->step_labels[i]), 0);
        gtk_box_append(GTK_BOX(box), app->step_labels[i]);
        g_free(text);
    }
    return box;
}

static GtkWidget *log_view(Installer *app) {
    GtkWidget *view = gtk_text_view_new_with_buffer(app->log);
    gtk_text_view_set_editable(GTK_TEXT_VIEW(view), FALSE);
    gtk_text_view_set_monospace(GTK_TEXT_VIEW(view), TRUE);
    gtk_text_view_set_wrap_mode(GTK_TEXT_VIEW(view), GTK_WRAP_WORD_CHAR);
    gtk_text_view_set_left_margin(GTK_TEXT_VIEW(view), 6);
    return scrolled(view, 140);
}

static void activate(GtkApplication *gtk_app, gpointer data) {
    Installer *app = data;
    GtkCssProvider *css = gtk_css_provider_new();
    gtk_css_provider_load_from_string(css,
        ".installer-sidebar { padding: 28px 22px; background: alpha(currentColor, 0.06); }"
        ".current-step { font-weight: bold; color: @accent_color; }"
        ".success { color: #26a269; } .warning { color: #c88800; } .error { color: #c01c28; }"
        ".note { color: #c01c28; }");
    gtk_style_context_add_provider_for_display(gdk_display_get_default(), GTK_STYLE_PROVIDER(css),
                                               GTK_STYLE_PROVIDER_PRIORITY_APPLICATION);
    g_object_unref(css);
    app->log = gtk_text_buffer_new(NULL);

    app->window = gtk_application_window_new(gtk_app);
    gtk_window_set_title(GTK_WINDOW(app->window), "Install Meldra");
    gtk_window_set_default_size(GTK_WINDOW(app->window), 960, 660);
    app->stack = gtk_stack_new();
    gtk_stack_set_transition_type(GTK_STACK(app->stack), GTK_STACK_TRANSITION_TYPE_CROSSFADE);
    gtk_widget_set_hexpand(app->stack, TRUE);

    /* Welcome */
    GtkWidget *welcome = page("Welcome to Meldra",
                              "This installs Meldra on a disk of this computer, so it starts without the installation "
                              "media and keeps your files. It takes a few minutes. Nothing is changed until the "
                              "last step, where everything chosen is shown again.");
    app->checks = gtk_box_new(GTK_ORIENTATION_VERTICAL, 10);
    gtk_widget_set_margin_top(app->checks, 8);
    gtk_box_append(GTK_BOX(welcome), field_label("This computer"));
    gtk_box_append(GTK_BOX(welcome), app->checks);
    app->welcome_next = button("Continue", TRUE, G_CALLBACK(to_keyboard), app);
    gtk_box_append(GTK_BOX(welcome), buttons(button("Quit", FALSE, G_CALLBACK(quit), app), app->welcome_next));
    gtk_stack_add_named(GTK_STACK(app->stack), welcome, "welcome");

    /* Keyboard */
    GtkWidget *keyboard = page("Keyboard layout", "Used at the login screen, on the desktop and on text consoles.");
    app->layout_search = gtk_search_entry_new();
    g_object_set(app->layout_search, "placeholder-text", "Search layouts (for example: German, fr, Dvorak)", NULL);
    gtk_accessible_update_property(GTK_ACCESSIBLE(app->layout_search), GTK_ACCESSIBLE_PROPERTY_LABEL,
                                   "Search layouts", -1);
    app->layouts = gtk_list_box_new();
    gtk_list_box_set_sort_func(GTK_LIST_BOX(app->layouts), sort_by_title, NULL, NULL);
    gtk_list_box_set_filter_func(GTK_LIST_BOX(app->layouts), search_filter, app->layout_search, NULL);
    g_signal_connect(app->layout_search, "search-changed", G_CALLBACK(search_changed), app->layouts);
    load_layouts(app);
    select_value(app->layouts, "us");
    app->layout_chosen = gtk_label_new("");
    gtk_label_set_xalign(GTK_LABEL(app->layout_chosen), 0);
    g_signal_connect(app->layouts, "row-selected", G_CALLBACK(layout_selected), app);
    show_choice(app->layouts, app->layout_chosen, "Layout:");
    gtk_box_append(GTK_BOX(keyboard), app->layout_search);
    gtk_box_append(GTK_BOX(keyboard), scrolled(app->layouts, 200));
    gtk_box_append(GTK_BOX(keyboard), app->layout_chosen);
    gtk_search_entry_set_key_capture_widget(GTK_SEARCH_ENTRY(app->layout_search), keyboard);
    gtk_box_append(GTK_BOX(keyboard), buttons(button("Back", FALSE, G_CALLBACK(to_welcome), app),
                                              button("Continue", TRUE, G_CALLBACK(to_timezone), app)));
    gtk_stack_add_named(GTK_STACK(app->stack), keyboard, "keyboard");

    /* Time zone */
    GtkWidget *timezone = page("Time zone", "Search for a city near you, or a country.");
    app->zone_search = gtk_search_entry_new();
    g_object_set(app->zone_search, "placeholder-text", "Search (for example: Berlin, Chicago, Japan)", NULL);
    gtk_accessible_update_property(GTK_ACCESSIBLE(app->zone_search), GTK_ACCESSIBLE_PROPERTY_LABEL,
                                   "Search time zones", -1);
    app->zones = gtk_list_box_new();
    gtk_list_box_set_sort_func(GTK_LIST_BOX(app->zones), sort_zones, NULL, NULL);
    gtk_list_box_set_filter_func(GTK_LIST_BOX(app->zones), search_filter, app->zone_search, NULL);
    g_signal_connect(app->zone_search, "search-changed", G_CALLBACK(search_changed), app->zones);
    g_signal_connect(app->zones, "row-selected", G_CALLBACK(zone_selected), app);
    app->zone_time = gtk_label_new("");
    gtk_label_set_xalign(GTK_LABEL(app->zone_time), 0);
    gtk_widget_add_css_class(app->zone_time, "dim-label");
    app->zone_chosen = gtk_label_new("");
    gtk_label_set_xalign(GTK_LABEL(app->zone_chosen), 0);
    load_zones(app);
    select_value(app->zones, "UTC");
    gtk_box_append(GTK_BOX(timezone), app->zone_search);
    gtk_box_append(GTK_BOX(timezone), scrolled(app->zones, 200));
    gtk_box_append(GTK_BOX(timezone), app->zone_chosen);
    gtk_box_append(GTK_BOX(timezone), app->zone_time);
    gtk_search_entry_set_key_capture_widget(GTK_SEARCH_ENTRY(app->zone_search), timezone);
    gtk_box_append(GTK_BOX(timezone), buttons(button("Back", FALSE, G_CALLBACK(to_keyboard), app),
                                              button("Continue", TRUE, G_CALLBACK(to_disk), app)));
    gtk_stack_add_named(GTK_STACK(app->stack), timezone, "timezone");
    app->clock = g_timeout_add_seconds(20, tick, app);

    /* Disk */
    GtkWidget *disk = page("Where to install", NULL);
    app->disks = gtk_list_box_new();
    g_signal_connect(app->disks, "row-selected", G_CALLBACK(disk_selected), app);
    gtk_box_append(GTK_BOX(disk), scrolled(app->disks, 110));
    app->erase_mode = gtk_check_button_new_with_label("Erase the disk and install Meldra");
    app->alongside_mode = gtk_check_button_new_with_label("Install alongside other systems, on an existing partition");
    gtk_check_button_set_group(GTK_CHECK_BUTTON(app->alongside_mode), GTK_CHECK_BUTTON(app->erase_mode));
    gtk_check_button_set_active(GTK_CHECK_BUTTON(app->erase_mode), TRUE);
    g_signal_connect(app->erase_mode, "toggled", G_CALLBACK(mode_toggled), app);
    app->partitions = gtk_drop_down_new(NULL, NULL);
    app->alongside_note = wrapped("", TRUE);
    gtk_box_append(GTK_BOX(disk), app->erase_mode);
    gtk_box_append(GTK_BOX(disk), app->alongside_mode);
    gtk_box_append(GTK_BOX(disk), app->partitions);
    gtk_box_append(GTK_BOX(disk), app->alongside_note);

    GtkWidget *options = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 12);
    app->encrypt = gtk_check_button_new_with_label("Encrypt the system (a password is asked at every start)");
    gtk_widget_set_hexpand(app->encrypt, TRUE);
    const char *swaps[] = {"No swap file", "2 GB swap file", "4 GB swap file", "8 GB swap file", "16 GB swap file",
                           NULL};
    app->swap = gtk_drop_down_new_from_strings(swaps);
    gtk_drop_down_set_selected(GTK_DROP_DOWN(app->swap), memory_bytes() > 15ULL * 1024 * 1024 * 1024 ? 0 : 2);
    gtk_box_append(GTK_BOX(options), app->encrypt);
    gtk_box_append(GTK_BOX(options), app->swap);
    gtk_box_append(GTK_BOX(disk), options);
    app->encrypt_box = gtk_box_new(GTK_ORIENTATION_VERTICAL, 8);
    gtk_widget_set_margin_start(app->encrypt_box, 28);
    GtkWidget *disk_passwords = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 8);
    app->same_password = gtk_check_button_new_with_label("Unlock it with the account password");
    gtk_check_button_set_active(GTK_CHECK_BUTTON(app->same_password), TRUE);
    app->disk_password = entry("Encryption password (at least 8 characters)", TRUE);
    app->disk_again = entry("Encryption password again", TRUE);
    gtk_widget_set_hexpand(app->disk_password, TRUE);
    gtk_widget_set_hexpand(app->disk_again, TRUE);
    gtk_box_append(GTK_BOX(app->encrypt_box), app->same_password);
    gtk_box_append(GTK_BOX(disk_passwords), app->disk_password);
    gtk_box_append(GTK_BOX(disk_passwords), app->disk_again);
    gtk_box_append(GTK_BOX(app->encrypt_box), disk_passwords);
    gtk_box_append(GTK_BOX(disk), app->encrypt_box);
    g_signal_connect(app->encrypt, "toggled", G_CALLBACK(encrypt_changed), app);
    g_signal_connect(app->same_password, "toggled", G_CALLBACK(encrypt_changed), app);
    encrypt_toggled(app);
    app->disk_note = wrapped("", FALSE);
    gtk_widget_add_css_class(app->disk_note, "note");
    gtk_box_append(GTK_BOX(disk), app->disk_note);
    gtk_box_append(GTK_BOX(disk), buttons(button("Back", FALSE, G_CALLBACK(to_timezone_back), app),
                                          button("Continue", TRUE, G_CALLBACK(to_account), app)));
    gtk_stack_add_named(GTK_STACK(app->stack), disk, "disk");

    /* Account */
    GtkWidget *account = page("Your account", "This account can administer the computer.");
    GtkWidget *grid = gtk_grid_new();
    gtk_grid_set_row_spacing(GTK_GRID(grid), 8);
    gtk_grid_set_column_spacing(GTK_GRID(grid), 14);
    app->full_name = entry("for example: Alex Doe", FALSE);
    app->user = entry("for example: alex", FALSE);
    app->password = entry("Password", TRUE);
    app->again = entry("Password again", TRUE);
    app->hostname = entry("for example: alex-laptop", FALSE);
    gtk_editable_set_text(GTK_EDITABLE(app->hostname), "meldra");
    app->strength = gtk_label_new("");
    gtk_label_set_xalign(GTK_LABEL(app->strength), 0);
    gtk_widget_add_css_class(app->strength, "dim-label");
    g_signal_connect(app->full_name, "changed", G_CALLBACK(full_name_changed), app);
    g_signal_connect(app->user, "changed", G_CALLBACK(user_changed), app);
    g_signal_connect(app->hostname, "changed", G_CALLBACK(host_changed), app);
    g_signal_connect(app->password, "changed", G_CALLBACK(password_changed), app);
    const char *labels[] = {"Full name", "User name", "Password", "", "", "Computer name"};
    GtkWidget *fields[] = {app->full_name, app->user, app->password, app->again, app->strength, app->hostname};
    for (int i = 0; i < 6; i++) {
        GtkWidget *label = gtk_label_new(labels[i]);
        gtk_label_set_xalign(GTK_LABEL(label), 1);
        gtk_widget_add_css_class(label, "dim-label");
        gtk_widget_set_hexpand(fields[i], TRUE);
        gtk_grid_attach(GTK_GRID(grid), label, 0, i, 1, 1);
        gtk_grid_attach(GTK_GRID(grid), fields[i], 1, i, 1, 1);
        // Screen readers (and the installer's AT-SPI smoke test) name each field by the label beside it.
        if (labels[i][0])
            gtk_accessible_update_relation(GTK_ACCESSIBLE(fields[i]), GTK_ACCESSIBLE_RELATION_LABELLED_BY, label,
                                           NULL, -1);
    }
    gtk_accessible_update_property(GTK_ACCESSIBLE(app->again), GTK_ACCESSIBLE_PROPERTY_LABEL, "Password again", -1);
    app->autologin = gtk_check_button_new_with_label("Log in automatically, without asking for the password");
    app->account_note = wrapped("", FALSE);
    gtk_widget_add_css_class(app->account_note, "note");
    gtk_box_append(GTK_BOX(account), grid);
    gtk_box_append(GTK_BOX(account), wrapped("The computer name is how this computer appears on the network.", TRUE));
    gtk_box_append(GTK_BOX(account), app->autologin);
    gtk_box_append(GTK_BOX(account), app->account_note);
    gtk_box_append(GTK_BOX(account), buttons(button("Back", FALSE, G_CALLBACK(to_disk_back), app),
                                             button("Continue", TRUE, G_CALLBACK(to_summary), app)));
    gtk_stack_add_named(GTK_STACK(app->stack), account, "account");

    /* Summary */
    GtkWidget *summary = page("Ready to install", "Check everything below. Nothing has been changed yet.");
    app->summary = gtk_grid_new();
    gtk_grid_set_row_spacing(GTK_GRID(app->summary), 6);
    gtk_grid_set_column_spacing(GTK_GRID(app->summary), 18);
    gtk_widget_set_margin_top(app->summary, 6);
    gtk_widget_set_margin_bottom(app->summary, 6);
    app->ack = gtk_check_button_new_with_label("");
    gtk_check_button_set_use_underline(GTK_CHECK_BUTTON(app->ack), TRUE);   // Alt+I ticks it from the keyboard
    app->install_button = button("Install", TRUE, G_CALLBACK(install), app);
    gtk_widget_remove_css_class(app->install_button, "suggested-action");
    gtk_widget_add_css_class(app->install_button, "destructive-action");
    gtk_widget_set_sensitive(app->install_button, FALSE);
    g_signal_connect(app->ack, "toggled", G_CALLBACK(ack_toggled), app);
    gtk_box_append(GTK_BOX(summary), app->summary);
    gtk_box_append(GTK_BOX(summary), app->ack);
    gtk_box_append(GTK_BOX(summary), buttons(button("Back", FALSE, G_CALLBACK(to_account_back), app),
                                             app->install_button));
    gtk_stack_add_named(GTK_STACK(app->stack), summary, "summary");

    /* Progress */
    GtkWidget *progress = page("Installing Meldra", "Do not turn the computer off or remove the installation media.");
    app->progress = gtk_progress_bar_new();
    gtk_progress_bar_set_show_text(GTK_PROGRESS_BAR(app->progress), TRUE);
    app->progress_label = gtk_label_new("");
    gtk_label_set_xalign(GTK_LABEL(app->progress_label), 0);
    GtkWidget *details = gtk_expander_new("Details");
    gtk_expander_set_child(GTK_EXPANDER(details), log_view(app));
    gtk_box_append(GTK_BOX(progress), app->progress_label);
    gtk_box_append(GTK_BOX(progress), app->progress);
    gtk_box_append(GTK_BOX(progress), details);
    gtk_stack_add_named(GTK_STACK(app->stack), progress, "progress");

    /* Finished */
    GtkWidget *done = page("", NULL);
    app->done_title = gtk_widget_get_first_child(done);
    app->done_text = wrapped("", FALSE);
    app->done_log = log_view(app);
    app->restart = button("Restart now", TRUE, G_CALLBACK(restart), app);
    app->try_again = button("Back", FALSE, G_CALLBACK(try_again), app);
    app->save_log = button("Save the log", FALSE, G_CALLBACK(save_log), app);
    gtk_box_append(GTK_BOX(done), app->done_text);
    gtk_box_append(GTK_BOX(done), app->done_log);
    GtkWidget *done_buttons = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 8);
    gtk_box_append(GTK_BOX(done_buttons), app->save_log);
    gtk_box_append(GTK_BOX(done_buttons), app->try_again);
    gtk_box_append(GTK_BOX(done_buttons), app->restart);
    gtk_box_append(GTK_BOX(done), buttons(button("Close", FALSE, G_CALLBACK(quit), app), done_buttons));
    gtk_stack_add_named(GTK_STACK(app->stack), done, "done");

    GtkWidget *layout = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 0);
    gtk_box_append(GTK_BOX(layout), sidebar(app));
    gtk_box_append(GTK_BOX(layout), app->stack);
    gtk_window_set_child(GTK_WINDOW(app->window), layout);
    fill_checks(app);
    go(app, STEP_WELCOME, "welcome");
    gtk_window_present(GTK_WINDOW(app->window));
}

static void shutdown_app(GApplication *gtk_app, gpointer data) {
    (void)gtk_app;
    Installer *app = data;
    forget_passwords(app);
    if (app->clock) g_source_remove(app->clock);
}

int main(int argc, char **argv) {
    Installer app = {.errors = g_string_new(NULL)};
    GtkApplication *gtk_app = gtk_application_new("org.meldra.Installer", G_APPLICATION_DEFAULT_FLAGS);
    g_signal_connect(gtk_app, "activate", G_CALLBACK(activate), &app);
    g_signal_connect(gtk_app, "shutdown", G_CALLBACK(shutdown_app), &app);
    int status = g_application_run(G_APPLICATION(gtk_app), argc, argv);
    g_object_unref(gtk_app);
    g_string_free(app.errors, TRUE);
    return status;
}
