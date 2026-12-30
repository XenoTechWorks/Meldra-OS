#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Started in the background by each desktop's session (init/*-session-inner.sh): once the compositor's Wayland
# socket exists, run Software Updates in its background mode, which says when the automatic check (cron) has
# found updates. Not on the live system, which is not updated.
[ -x /usr/bin/meldra-updater ] || exit 0
[ -d /mnt/meldra-live/lower ] && exit 0
attempt=0
while [ "$attempt" -lt 120 ]; do
    for socket in "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"/wayland-*; do
        case "$socket" in *.lock) continue ;; esac
        if [ -S "$socket" ]; then
            WAYLAND_DISPLAY="${socket##*/}" exec /usr/bin/meldra-updater --background
        fi
    done
    attempt=$((attempt + 1))
    sleep 2
done
