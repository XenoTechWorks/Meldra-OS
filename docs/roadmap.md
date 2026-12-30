# Meldra OS delivery roadmap

Percentages are approximate engineering readiness, not calendar promises.

## Command-line OS — about 15% complete

1. **Foundation (in progress):** architecture, provenance, Hearth, Kiln, image tooling.
2. **Kernel baseline:** pin a supported LTS, configure, build, boot, and continuously rebase.
3. **Base toolchain:** libc, dynamic loader, compiler runtime, shell, core utilities, device manager.
4. **Bootable storage:** GPT install with EFI-stub boot, persistent ext4/LUKS2 root, wired networking, users and the login screen work in QEMU; the new encrypted and alongside paths plus real hardware still need full coverage.
5. **Distribution:** signed package repository, dependency solver, updates, recovery, installer.

The first genuinely usable console developer preview is reached after gate 4.

## Desktop OS — about 5% complete

6. **Graphics platform:** DRM/KMS, Mesa, libinput, Wayland, Xwayland, fonts.
7. **Desktop services:** D-Bus, elogind, polkit, GeoClue, RealtimeKit, portals, PipeWire, NetworkManager and QEMU Wi-Fi work; broader hardware testing remains.
8. **Labwc session:** lightweight graphical smoke target and recovery desktop.
9. **GNOME session:** Mutter, Shell, Settings and core applications run with software rendering; login is meldra-greeter on greetd (GDM needs systemd).
10. **Hardware and polish:** GPU acceleration and audio work in QEMU. Suspend/resume, BlueZ, AT-SPI accessibility, localization, LUKS2, and alongside installation are integrated; hardware and end-to-end coverage remain.

A VM desktop preview is reached after gate 9. A dependable daily-driver release requires gate 10,
security maintenance, upgrades, broad hardware testing, and release engineering.

## Next work

- [x] Add **ReGreet** to the `greetd` login screen.
- [ ] Exercise Bluetooth pairing and suspend/resume on representative laptops.
- [x] Add graphical, encrypted, alongside, and encrypted-alongside cases to the UEFI installer smoke matrix.
- [x] Add Orca and screen-reader acceptance tests on top of the active AT-SPI bridge.

## Milestones

- [x] A web browser: Firefox 162 (Mozilla's signed official build) on every desktop, and the system CA certificates.
- [x] Updates: `meldra-update` with a signed index, rollback protection and `kiln upgrade` (`docs/updates.md`).
  - [x] Publish the first index: public since 2026-12-22 at the GitHub release `updates` (index 5, 308
    packages), checked from an installed system.
  - [x] A graphical updater, and automatic checks: Software Updates (`meldra-updater`, GTK 4) lists what is
    waiting and installs it through polkit; cron runs `meldra-update check` ten minutes after boot and every six
    hours, and the desktop shows a notification once per new index (`automatic-check` in Mantle). The window
    and the check were tried on the GNOME live ISO in QEMU.
- [x] A full step-by-step installer (keyboard, time zone, erase or alongside, encryption, swap, account, summary).
  - [x] Update `tools/install_gui_smoke.py` for the new installer window: it goes through all seven steps by
    widget name over the accessibility bus (`tools/atspi_driver.py`), checks that mismatched passwords and an
    unacknowledged erase are refused before the disk is touched, then boots the installed disk (with
    `--secure-boot`: Secure Boot enforcing) and logs in. Passed on 2026-12-30.
- [x] Fonts: Noto Sans CJK (Chinese, Japanese, Korean), Noto Color Emoji, and each desktop's own interface
  fonts (Adwaita Sans/Mono, Open Sans, Noto Sans Mono), with the font cache built into the image.
- [x] Secure Boot: shim (Microsoft-signed) → signed GRUB 2.14 → signed kernel → signed modules, on the ISO and on
  installed systems (`docs/secure-boot.md`). Checked in QEMU with Microsoft's keys.
  - [x] Signed unified kernel images, so the initramfs and kernel command line are covered too (`meldra-uki`:
    systemd-stub 263 with the kernel, microcode, initramfs and command line; GRUB chainloads it). An installed disk
    booted through it with Secure Boot enforcing in QEMU. The GRUB menu file itself is still unsigned.
- [x] Real-hardware readiness: microcode, laptop drivers (I2C touchpads, battery, backlight, vendor extras), Intel
  SOF audio, Intel VMD, NVIDIA GSP firmware and NVK, `meldra-hwreport` and `docs/hardware-testing.md`.
  - [ ] Test on physical machines: Intel and AMD laptops, an NVIDIA desktop.
  - [x] Fingerprint readers: fprintd and libfprint (all drivers) on every image; enrolling, verifying and the
    lock screen's PAM check tested in QEMU with libfprint's virtual reader (`tools/fingerprint_smoke.py`).
    Not yet tried with a physical reader.
  - [ ] Intel IPU6/IPU7 cameras.
- [x] No package names the person or computer that built it: `kiln build` records files as owned by root and
  replaces the builder's home directory with a neutral path of the same length; the kernel says
  `meldra@meldra-build`; image assembly fails if a trace remains.

### Day-one basics

What people reach for in the first hour, on every desktop. Checked on the GNOME live ISO in QEMU on 2026-12-30.

- [x] Everyday apps: Image Viewer (Loupe), Videos (Showtime), Music (Decibels), Document Viewer (Papers), Archive
  Manager (File Roller), Calculator, Calendar, Disks, Disk Usage Analyzer, System Monitor, Camera (Snapshot).
- [x] Flatpak with Flathub (the catalogue loads: 3,607 apps), and GNOME Software to browse and install apps.
  Installing an app was not tried in the VM.
- [x] Media codecs: GStreamer's good, bad and ugly plugins and gst-libav on FFmpeg (H.264, H.265, VP8/9, AAC,
  MP3...), dav1d for AV1, and the GTK 4 video sink.
  - [x] Hardware video decoding: Mesa's VA-API drivers (radeonsi, nouveau, virtio), Intel's media driver (iHD,
    Broadwell and newer) and the older i965 driver, and `vainfo`. Checked in QEMU with virgl; no real GPU yet.
- [x] Phones (MTP), cameras, Windows and NAS shares (SMB), NFS, SFTP and the trash in Files, through gvfs (its
  backends are installed and gvfsd runs; no phone or share tried yet).
- [x] Network time (chrony, synchronised in the VM), local network discovery (Avahi: `meldra.local` resolves),
  printing (CUPS's full server, cups-filters, cups-browsed, cups-pk-helper for Settings, Ghostscript, Gutenprint),
  cron and logrotate, as Hearth services, each a switch in Mantle. No real printer tried yet.
- [x] Every UTF-8 language compiled into the image (325); the session follows the language and formats chosen in
  Settings, else `/etc/locale.conf`.
- [x] A firewall on by default (nftables: incoming connections refused except replies, ping, mDNS and DHCPv6);
  iptables on top of nftables for programs that expect it; `/etc/services` and `/etc/protocols`.
- [x] SSH client and server (the server off until `ssh-server = true` in Mantle; it makes its host keys and
  opens port 22), git, GnuPG with pinentry, manual pages (`man`), make, Perl.
- [x] WireGuard tools, OpenVPN with its NetworkManager plugin (and its GNOME Settings page), power profiles
  (power-profiles-daemon, `balanced` by default). No VPN connection tried yet.
- [x] A C compiler: gcc 15.2.0 (C and C++) and binutils 2.47 as packages, not on the images; glibc's headers stay
  on them. Installed into the GNOME image's root, it compiled and ran C (with libm) and threaded C++, and make ran.
  - [x] Published with the other new packages in the update repository (index 9, 432 packages, 2026-12-30).
- [x] A package list for Repology (`repology.json` beside the update index; `docs/updates.md`): upstream names and
  versions, summary, licence, homepage, source and recipe for all 432 packages.
  - [ ] Ask Repology to add it (an issue at repology/repology-updater; the project's owner should send it).
- [x] Steam and Wine: through Flathub (Steam, Bottles), which carries its own 32-bit libraries; the kernel runs
  32-bit programs, and controllers work (Valve's udev rules in `steam-devices`, uinput, seat access through
  elogind's ACLs: the logged-in user can open `/dev/uinput`, others cannot). See `docs/everyday.md`.
  - [ ] Native 32-bit packages (an i686 glibc, Mesa and their dependencies) for running Steam outside Flatpak.

### M1 — Accessibility, website, login, boot output

- [x] Orca and screen-reader acceptance tests on top of the active AT-SPI bridge (`make orca-smoke`).
- [x] Website prompt for v0 to generate the full website, including images (`docs/website/v0-prompt.md`).
- [x] Remake the login screen: ReGreet is replaced by a redesigned meldra-greeter (GNOME-style: top bar with clock and
  power menu, avatar, rounded password field).
- [x] Show `[ OK ]`, `[ WARNING ]`, `[ FAILED ]` status lines at boot (kernel and OS logs).

### M2 — Hyprland

- [ ] Get Hyprland working on the system.
- [ ] Hyprland ISO(s) and related image profiles.

### M3 — COSMIC

- [x] Get COSMIC DE (System76) working. Epoch 1.12.0 (22 components, `[cosmic]` in `sources.lock.toml`) builds with
  `kind="cosmic"` recipes and boots in QEMU from `assemble_gnome_rootfs.py --desktop cosmic`: cosmic-comp, the panel
  and its applets, dock, wallpaper, Terminal and Settings work.
  - [x] AVIF wallpapers: dav1d 1.5.5 (with its x86 assembly, through a nasm built for the build machine).
  - [x] Smoke tests for every desktop: `make gnome-smoke`, `make budgie-smoke`, `make cosmic-smoke`.
  - [x] Live ISOs no longer unpack into RAM: the root is a zstd squashfs read from the medium under a RAM overlay
    (`build_iso.py --rootfs`), so COSMIC boots in 2 GB (about 600 MB in use at the desktop) instead of 6 GB.
  - [x] Leave the GNOME services COSMIC does not use out of its image (gnome-settings-daemon and gnome-desktop;
    the COSMIC ISO boots to its desktop without them, about 780 MB in use).

### M4 — KDE Plasma

- [ ] Get KDE Plasma working, targeting the latest release (believed to be 6.8; verify the current version first).

### M5 — Budgie

- [x] Get Budgie Desktop working alongside GNOME (it reuses much of the GNOME stack). Budgie 10.10 on labwc boots
  in QEMU to its panel; the menu, popovers and apps work, and labwc-bridge runs (with dbus-python).

### Images

Meldra ships **five separate ISOs**, one per desktop: GNOME, KDE Plasma, COSMIC, Budgie and Hyprland. They share
the base system (Hearth, Kiln, glibc, kernel, drivers); each adds its desktop's packages and profile.

Run `make status` to see repository-backed gates rather than subjective percentages.

- [x] GNOME screen lock without GDM: `meldra-reauth` (desktop/meldra-reauth.c) checks the user's password
  through PAM, and GNOME Shell's lock screen talks to it through desktop/gnome-shell/meldraReauth.js.
- [x] Virtual machines with QXL, standard VGA, Cirrus, VirtualBox or Hyper-V graphics reach the desktop with
  legacy BIOS boot too (their display drivers are in the kernel).

- [x] Kiln is a pacman-style package manager (`kiln -S`, `-Syu`, `-R`, `-Q`...) with a TUI; sudo and nano are
  preinstalled.
- [x] Mantle: `/etc/meldra/system.toml` for the system's setup (hostname, time zone, keyboard, boot menu,
  services, update source), with a full-screen editor; recovery mode; boot fallback to the previous kernel.
- [x] Encrypted installs unlock at boot: the installer no longer puts the password file's newline into the disk
  key, the early-boot image finds cryptsetup's libraries, and the unlock prompt is on the screen.
- [x] Text consoles reach the screen (fbcon), for recovery mode and boot messages.
- [x] Kbuild: build packages from TOML recipes (`kbuild`, `recipes/`, [docs](kbuild.md)), with sealed checks and
  a recipe browser, and `kbuild import` from Arch Linux's packaging. 25 packages built (htop, tmux, btop, rsync,
  wget, strace, zstd...).
- [x] Build git and Perl (git 2.56.1 and Perl 5.44.0, on the images).
- [x] Move Meldra's own packages from the Python recipes in `tools/build_gnome_platform.py` to Kbuild recipes
  (Hearth, Kiln, Mantle, the session, greeter, installer, updater, initramfs...: `source.path` in `docs/kbuild.md`).
  The boot files (`meldra-boot`, `meldra-uki`) stay in Python: they sign with the Secure Boot key.
- [x] Kbuild running on Meldra itself: gcc, binutils and the build tools (patch, meson, ninja, cmake) as packages;
  make, autotools, meson and cmake recipes built on the GNOME live ISO in QEMU (`docs/kbuild.md`).
- [x] Kiln system states and rollback: `kiln states`, `kiln rollback [N]` (`docs/updates.md`), tested in QEMU.
  - [x] Roll back by itself when an update fails partway: a failed or interrupted transaction undoes itself, and one
    cut off by power loss is undone at the next boot (`kiln recover`), tested in QEMU with `kill -9`.

## Known issues

- Nothing has been tested on a physical computer yet.
