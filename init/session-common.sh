# SPDX-License-Identifier: GPL-2.0-only
# Sourced by each desktop's start script: the session's language and formats, and where apps are found.

# --- Language and formats ---
#   1. the language chosen in Settings > System > Region & Language (AccountsService keeps it per user),
#   2. otherwise the system default in /etc/locale.conf (LANG=...),
#   3. otherwise C.UTF-8.
# A locale is used only if it is installed (`locale -a` lists them), so a typo cannot leave programs without one.
meldra_locale_installed() {
    [ -n "$1" ] || return 1
    want=$(printf %s "$1" | sed 's/\.UTF-8$/.utf8/; s/\.utf-8$/.utf8/')
    /usr/bin/locale -a 2>/dev/null | grep -qx "$want"
}
meldra_language=""
meldra_formats=""
accounts="/var/lib/AccountsService/users/${USER:-$(id -un)}"
if [ -r "$accounts" ]; then
    meldra_language=$(sed -n 's/^Language=//p' "$accounts" | head -n1)
    meldra_formats=$(sed -n 's/^FormatsLocale=//p' "$accounts" | head -n1)
fi
# AccountsService may store a bare language ("de_DE"): use its UTF-8 form.
case "$meldra_language" in ""|*.*) ;; *) meldra_language="$meldra_language.UTF-8" ;; esac
if ! meldra_locale_installed "$meldra_language" && [ -r /etc/locale.conf ]; then
    meldra_language=$(sed -n 's/^LANG=//p' /etc/locale.conf | tr -d '"' | head -n1)
fi
meldra_locale_installed "$meldra_language" || meldra_language=C.UTF-8
export LANG="$meldra_language"
unset LC_ALL
if meldra_locale_installed "$meldra_formats"; then
    export LC_NUMERIC="$meldra_formats" LC_TIME="$meldra_formats" LC_MONETARY="$meldra_formats" \
           LC_PAPER="$meldra_formats" LC_MEASUREMENT="$meldra_formats"
fi
unset meldra_language meldra_formats accounts want

# --- Apps installed with Flatpak (GNOME Software, `flatpak install`) appear in the app grid ---
XDG_DATA_DIRS="${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
for flatpak_exports in /var/lib/flatpak/exports/share "${XDG_DATA_HOME:-$HOME/.local/share}/flatpak/exports/share"; do
    case ":$XDG_DATA_DIRS:" in *":$flatpak_exports:"*) ;; *) XDG_DATA_DIRS="$flatpak_exports:$XDG_DATA_DIRS" ;; esac
done
export XDG_DATA_DIRS
unset flatpak_exports
