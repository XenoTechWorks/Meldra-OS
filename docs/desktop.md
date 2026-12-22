# Desktop platform

Meldra OS targets Wayland first. Each desktop is its own image (`assemble_gnome_rootfs.py --desktop NAME`,
`build_iso.py --desktop NAME`); the base system, drivers and services are shared.

Wallpapers come from the desktops' own projects; Meldra ships no artwork of its own. GNOME starts on
Adwaita (light and dark), COSMIC on GNOME's Glass Chip, and Budgie on its Lake Sherburne photo. Each desktop's
wallpaper chooser also offers the rest of its set, plus GNOME's classic Curves, Aqua Foot and Sunset.

## GNOME (default)

GNOME is the integrated desktop: GNOME Shell and Mutter, meldra-greeter/greetd,
settings, NetworkManager, BlueZ, PipeWire/WirePlumber, AT-SPI, portals, polkit,
power management, and AccountsService. Login, audio, networking, portals, and
software rendering work in a VM; suspend/resume now has a QEMU smoke path.
The screen locks and unlocks without GDM: GNOME Shell's lock screen runs
`/usr/libexec/meldra/meldra-reauth`, which checks the logged-in user's password
through PAM (`/etc/pam.d/meldra-unlock`), then asks elogind to unlock the
session. Screen sharing, Bluetooth hardware, and accessibility workflows
still need broader acceptance coverage.

GNOME currently assumes several service APIs often supplied by systemd projects.
Meldra will initially package the required standalone daemons and compatibility
interfaces rather than patching GNOME. Hearth supervises them. Any later
replacement must preserve the relevant D-Bus and logind behavior.

## Budgie

Budgie 10.10 runs on labwc: the GTK3 panel, Raven, budgie-desktop-view and Budgie Control Center, started by
budgie-session in its builtin (no systemd) mode. labwc-bridge (Python, with dbus-python) applies Budgie's settings
to labwc. It boots in QEMU with a working menu, popovers and apps; GNOME's apps and services are shared. The
default wallpaper is Lake Sherburne from Budgie's own set (a JPEG: swaybg cannot read JPEG XL here).

## COSMIC

COSMIC epoch 1.12.0 from System76: cosmic-comp (a Smithay compositor) with its panel, applets, launcher, settings,
settings daemon, portal and apps (Files, Terminal, Text Editor). Each component is cross-built with cargo against
Meldra's sysroot and installed by its own upstream recipe. cosmic-session runs with logind (elogind) and without
systemd; `start-cosmic` gives it a session bus and the audio services. It boots in QEMU with its panel, dock,
wallpaper, Terminal and Settings working. The default wallpaper is GNOME's Glass Chip (dark and light); COSMIC's
space photos stay in Settings, and AVIF wallpapers decode through dav1d. Firefox is in the dock; COSMIC Store is
not shipped.

Every desktop has Firefox: Mozilla's signed official build (`firefox` package), with its own updater off.

Each desktop has a smoke test (`make gnome-smoke`, `make budgie-smoke`, `make cosmic-smoke`): it boots the
image, waits for the shell, and checks the network, a mouse click and a key press.

Build it with `build_gnome_platform.py --keep NAME` (or the whole set by name): `--keep` keeps the work directory
fixed, so the cargo output kept in `build/cargo-target/` is reused instead of rebuilt.

## Live ISOs

`make gnome-iso`, `make budgie-iso` and `make cosmic-iso` pack the assembled root as a compressed squashfs
(`live/root.sfs`). A small initramfs (`init/live-init.sh`) finds the medium, mounts the squashfs read-only and puts a
RAM overlay over it, so the live system reads files as it needs them and only what the session writes uses RAM. The
medium stays mounted at `/mnt/meldra-live/medium`. The second boot entry, *copy to RAM* (`meldra.toram`), copies the
squashfs into memory first so the medium can be removed. mksquashfs is built from the pinned source on first use.

## Labwc (alternative)

Labwc provides a smaller stacking Wayland session with greetd, Waybar, Foot,
Fuzzel, and the wlroots portal. It is both a user choice and a recovery desktop
when GNOME or GPU acceleration is unavailable.

## Port order

1. Mesa, libdrm, libinput, Wayland, and Xwayland.
2. D-Bus, seat/session management, polkit, PipeWire, and portals.
3. Labwc smoke session to validate the platform beneath GNOME.
4. Mutter and GNOME Shell under software rendering.
5. Graphical login (meldra-greeter), complete GNOME session, and hardware acceleration.
6. Accessibility, input methods, Bluetooth, color management, screen sharing, and suspend.

`repository.toml` is the dependency intent and recipe-status catalog. Run
`make labwc-plan` or `make gnome-plan` to inspect dependency order. A plan is
not considered buildable until every entry has a pinned target recipe; host
libraries must never be copied into Meldra to satisfy a missing recipe.
