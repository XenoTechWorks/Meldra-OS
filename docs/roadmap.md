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
  - [ ] A graphical updater, and automatic checks.
- [x] A full step-by-step installer (keyboard, time zone, erase or alongside, encryption, swap, account, summary).
  - [ ] Update `tools/install_gui_smoke.py` for the new installer window.
- [x] Fonts: Noto Sans CJK (Chinese, Japanese, Korean), Noto Color Emoji, and each desktop's own interface
  fonts (Adwaita Sans/Mono, Open Sans, Noto Sans Mono), with the font cache built into the image.
- [x] Secure Boot: shim (Microsoft-signed) → signed GRUB 2.14 → signed kernel → signed modules, on the ISO and on
  installed systems (`docs/secure-boot.md`). Checked in QEMU with Microsoft's keys.
  - [ ] Signed unified kernel images, so the initramfs and kernel command line are covered too.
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
  - [ ] Leave the GNOME services COSMIC does not use out of its image.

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
- [ ] Build git and Perl (imported, not built yet).
- [ ] Move Meldra's own packages from the Python recipes in `tools/build_gnome_platform.py` to Kbuild recipes.
- [ ] A compiler package, so Kbuild can run on Meldra itself.
- [x] Kiln system states and rollback: `kiln states`, `kiln rollback [N]` (`docs/updates.md`), tested in QEMU.
  - [x] Roll back by itself when an update fails partway: a failed or interrupted transaction undoes itself, and one
    cut off by power loss is undone at the next boot (`kiln recover`), tested in QEMU with `kill -9`.

## Known issues

- Nothing has been tested on a physical computer yet.
