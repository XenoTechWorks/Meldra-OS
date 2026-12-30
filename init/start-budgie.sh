#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# greetd runs this for a Budgie login (as the user, after PAM). Like start-gnome: a UTF-8 locale, a log of the
# session, and a session D-Bus; budgie-session-inner then starts audio and hands over to Budgie's labwc launcher.
# The language chosen in Settings, and Flatpak apps in the app grid: see session-common.sh.
. /usr/libexec/meldra/session-common
export XDG_SESSION_TYPE=wayland
export XDG_CURRENT_DESKTOP=Budgie:GNOME
# GIO picks gvfs (phones, network shares, trash on every disk) and its volume monitors by itself.

log_dir="$HOME/.local/state/meldra"
if mkdir -p "$log_dir" 2>/dev/null; then
    [ -f "$log_dir/session.log" ] && mv -f "$log_dir/session.log" "$log_dir/session.log.old"
    exec >"$log_dir/session.log" 2>&1
fi

exec /usr/bin/dbus-run-session -- /usr/libexec/meldra/budgie-session-inner
