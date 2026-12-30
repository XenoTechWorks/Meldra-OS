#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Runs inside the session's D-Bus (started by start-budgie): the per-user audio services, then Budgie.
# startbudgielabwc starts labwc, which runs budgie-desktop, which runs budgie-session in its builtin
# (no systemd) mode: the panel, Raven, the desktop view and the settings daemons.
/usr/bin/pipewire &
/usr/bin/wireplumber &
/usr/bin/pipewire-pulse &

# Software Updates says when the automatic check finds updates (meldra-update; installed systems only).
[ -x /usr/libexec/meldra/update-notifier ] && /usr/libexec/meldra/update-notifier &

exec /usr/bin/startbudgielabwc
