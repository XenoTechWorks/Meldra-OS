#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Runs inside the session's D-Bus (started by start-cosmic): the per-user audio services, then COSMIC.
# Upstream's start-cosmic sets COSMIC's environment and, finding no systemctl and a session bus already
# running, execs cosmic-session, which starts cosmic-comp and, through it, the panel, launcher and daemons.
/usr/bin/pipewire &
/usr/bin/wireplumber &
/usr/bin/pipewire-pulse &

exec /usr/bin/start-cosmic
