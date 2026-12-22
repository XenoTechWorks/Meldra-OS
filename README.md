<div align="center">

# Meldra OS

### Linux compatibility. BSD discipline. One carefully engineered system.

![Developer Preview](https://img.shields.io/badge/status-developer_preview-f4a261)
![Kernel](https://img.shields.io/badge/kernel-6.18.62--meldra-5c7cfa)
![libc](https://img.shields.io/badge/userspace-glibc_2.44-7b61ff)
![Desktops](https://img.shields.io/badge/desktops-GNOME_%C2%B7_Budgie_%C2%B7_COSMIC-38b000)

</div>

Meldra OS is an experimental operating system that keeps Linux's hardware and
application compatibility while introducing selected BSD designs through
reviewed, testable subsystem boundaries.

This is not a textual splice of two kernel trees. Meldra starts from a pinned
Linux LTS baseline, then evaluates BSD-derived components one subsystem at a
time. Every import needs clear provenance, compatible licensing, measurable
benefit, tests, and a rollback path.

## Try it

Build a live ISO (see [Build and test](#build-and-test)), then boot it in QEMU or write it to a USB stick:

```sh
make cosmic-iso                     # or gnome-iso, budgie-iso
python3 tools/meldra_vm.py start --iso build/meldra-cosmic.iso --uefi --memory 2048
```

The live system logs in automatically. **Install Meldra** (in the app menu or launcher) puts it on a disk; the
computer must start in UEFI mode. About 2 GB of memory is enough for any desktop.

The ISO also works written to a USB stick, on UEFI (with or without Secure Boot) and on legacy BIOS. To try
Meldra on a real computer and report what works, see [docs/hardware-testing.md](docs/hardware-testing.md).

## Three desktops, one system

Meldra boots its own kernel and userspace, starts **Hearth** as PID 1 and installs everything as **Kiln** packages
built from pinned sources. Each desktop is its own live ISO on the same base system:

| Desktop | Version | What runs |
| --- | --- | --- |
| **GNOME** | Shell 50.6 | Settings, Console, Files, Text Editor, GNOME's portal |
| **Budgie** | 10.10 on labwc | Panel, Raven, Budgie Control Center, the GNOME apps |
| **COSMIC** | epoch 1.12.0 | cosmic-comp, panel, dock, launcher, Settings, Files, Terminal, Text Editor |

Every desktop has **Firefox** (Mozilla's signed official build), NetworkManager, PipeWire audio, Bluetooth, the
Orca screen reader, and Meldra's own login screen and installer.

<p align="center">
  <img src="docs/screenshots/cosmic-desktop.png" width="720" alt="Meldra OS running COSMIC with the Glass Chip wallpaper, the top panel and the dock with Firefox">
</p>

<p align="center"><em>COSMIC on Meldra, from the live ISO in QEMU.</em></p>

<p align="center">
  <img src="docs/screenshots/budgie-desktop.png" width="720" alt="Meldra OS running Budgie with the Lake Sherburne mountain wallpaper and the bottom panel">
</p>

<p align="center"><em>Budgie on Meldra.</em></p>

<p align="center">
  <img src="docs/screenshots/gnome-overview.png" width="720" alt="Meldra OS running GNOME Shell: the Activities Overview">
</p>

<p align="center"><em>GNOME Shell's Activities Overview on Meldra.</em></p>

<p align="center">
  <img src="docs/screenshots/firefox-cosmic.png" width="720" alt="Firefox on Meldra showing example.com">
</p>

<p align="center"><em>Firefox, from COSMIC's dock.</em></p>

Working, checked in QEMU:

- **Apps:** GNOME Settings, Console (bash with GNU coreutils, grep, sed, findutils, gawk, less, procps, and
  fastfetch with the Meldra logo), Files and Text Editor on GNOME and Budgie; COSMIC's own apps on COSMIC; Firefox
  everywhere.
- **GPU acceleration:** Mesa 26:
  - Intel: iris and crocus (OpenGL), ANV and hasvk (Vulkan).
  - AMD: radeonsi and RADV (ACO).
  - NVIDIA: nouveau (OpenGL) and NVK (Vulkan), with the GSP firmware GTX 16 and RTX cards need.
  - Also zink, plus virgl in QEMU.
- **Real-hardware support:**
  - CPU microcode (Intel and AMD) loaded at every start.
  - Laptop touchpads on I2C, batteries, backlight, and vendor extras (ThinkPad, ASUS, Dell, HP, Lenovo and
    more).
  - Intel SOF audio and Cirrus amplifiers; NVMe behind Intel VMD.
  - USB-C, Thunderbolt, webcams, and Bluetooth and Wi-Fi firmware for the common chips.
  - All of this is built and installed, but not yet tested on physical machines (see
    [docs/hardware-testing.md](docs/hardware-testing.md)).
- **Networking:** NetworkManager with wpa_supplicant (WPA2/WPA3), and a system certificate store (Mozilla's root
  certificates) for HTTPS. Wi-Fi was tested with simulated radios; real Wi-Fi cards are untested.
- **Audio:** PipeWire, WirePlumber and pipewire-pulse.
- **Bluetooth:** BlueZ 5.88; pairing on physical adapters still needs hardware coverage.
- **Accessibility and power:** AT-SPI, and the Orca screen reader (Super+Alt+S); `make orca-smoke` checks that it
  speaks. Power off, reboot and an ACPI suspend/resume cycle are covered by the power smoke test.
- **Wallpapers:** AVIF and JPEG XL as well as JPEG and PNG.

## Live ISOs

`make gnome-iso`, `make budgie-iso` and `make cosmic-iso` build ISOs that boot on UEFI and BIOS. The system is a
compressed squashfs read from the medium as it is used, with a RAM overlay for changes, so COSMIC runs live in
2 GB of memory. A *copy to RAM* boot entry lets the medium be removed.

## Install to disk

The live system's **Install Meldra** app is a seven-step installer:

1. **Welcome:** checks the computer: UEFI mode and a disk of at least 8 GB are required; memory, mains power and
   Secure Boot are pointed out.
2. **Keyboard:** every layout xkeyboard-config knows, searchable.
3. **Time zone:** every tzdata zone, with country names and the time there.
4. **Disk:** shows what each disk holds now; erase it, or install alongside other systems on an existing partition.
   Optional LUKS2 encryption (with the account password or its own) and a swap file.
5. **Account:** full name, user name, password strength, computer name, automatic login.
6. **Summary:** every choice, and an explicit acknowledgement before anything is changed.
7. **Install:** real progress, the full log under Details; a failure shows the log and can save it.

<p align="center">
  <img src="docs/screenshots/installer-welcome.png" width="720" alt="The Install Meldra window: the Welcome step with its checklist">
</p>

<p align="center">
  <img src="docs/screenshots/installer-timezone.png" width="720" alt="The Install Meldra window: the Time zone step, searching for Berlin">
</p>

Installed systems start at Meldra's login screen (`desktop/meldra-greeter.c`, GTK 4, run by greetd in the cage
kiosk compositor). Encrypted systems ask for their disk password at startup. The
`meldra-install` command does the same from a shell (`meldra-install --help`).

Checked in QEMU: the graphical installer from COSMIC's launcher onto a blank disk (German layout, Europe/Berlin,
a 4 GB swap file), then booting the disk and logging in with the password typed in the German layout.
`tools/install_smoke.py` and `tools/install_storage_smoke.py` cover plain, encrypted, alongside and
encrypted-alongside installs.

## Secure Boot

Meldra starts with Secure Boot on. The firmware starts Debian's shim, which Microsoft signed; the build checks
both of Microsoft's UEFI CAs, 2011 and 2023. Shim starts Meldra's GRUB, built from source with an SBAT section and
signed with Meldra's key. GRUB starts the signed kernel, and the kernel loads only signed modules. On first use
you enroll Meldra's key once in MokManager, a blue screen that shim shows, choosing "Enroll key from disk". The
ISO and installed systems use the same chain. See [docs/secure-boot.md](docs/secure-boot.md).

Checked in QEMU with Secure Boot enforcing and Microsoft's keys, as on a PC sold with Windows:
- The live ISO started after the key was enrolled.
- The installed system started through its "Meldra OS" firmware entry.
- An unsigned kernel was refused.

## Updates

Installed systems update from Meldra's **signed package repository** with `meldra-update`:

```sh
meldra-update check          # what would change
sudo meldra-update apply     # download, verify and install
```

The repository's index is signed with Meldra's Ed25519 update key; images trust only its public half
(`keys/meldra-update.pub`). An index that does not verify, or one older than the last one applied, is refused,
and every package must match the SHA-256 in the signed index. Packages are installed with `kiln upgrade`, which
keeps locally changed configuration files (the new version goes beside them as `.kiln-new`). A new kernel is
copied to the EFI system partition. See [docs/updates.md](docs/updates.md) for publishing.

## What works today

| Area | State | Implementation |
| --- | --- | --- |
| Kernel | Boots | Linux 6.18.62-meldra with a reproducible config fragment |
| Early userspace | Boots | musl-static recovery/initramfs path; squashfs live boot |
| Main userspace ABI | Built | glibc 2.44 |
| Init system | Running | Hearth service supervisor as PID 1 |
| Package manager | Tested | Kiln: install, upgrade and remove, with dependency and path-safety checks |
| Updates | Working in QEMU | `meldra-update`: signed index, rollback protection, kernel to the ESP |
| Graphics | Accelerated | Mesa 26: Intel (iris, ANV), AMD (radeonsi, RADV), NVIDIA (nouveau, NVK), zink, virgl |
| Secure Boot | Working in QEMU | shim (Microsoft-signed) → signed GRUB 2.14 → signed kernel → signed modules |
| Real hardware | Ready to test | Microcode, laptop drivers, SOF audio, NVIDIA GSP firmware; `meldra-hwreport` |
| Desktops | Usable preview | GNOME 50, Budgie 10.10, COSMIC epoch 1.12.0 |
| Web | Working | Firefox 162, system CA certificates |
| Install and login | Working in QEMU | Step-by-step installer (UEFI, ext4, optional LUKS2, alongside, swap), login screen |

Meldra is an installable developer preview, not yet a daily-driver OS. Real-hardware testing, recovery, and
security and release engineering remain before that claim would be responsible.

## Architecture

```text
                         Meldra OS
                            │
          ┌─────────────────┼─────────────────┐
          │                 │                 │
   Linux 6.18 LTS      Meldra userspace   Desktop profiles
   drivers + ABI       Hearth + Kiln      GNOME, Budgie, COSMIC
          │                 │                 │
          └──────── reviewed subsystem adapters ────────┘
                            │
                  selected BSD designs
```

- **Linux remains the compatibility spine.** Drivers, the syscall ABI, and
  mainstream Linux applications keep working throughout development.
- **BSD work is admitted, not assumed.** `components.toml` records provenance,
  ownership, licensing, integration boundaries, and maturity.
- **glibc is the desktop ABI.** musl remains intentionally scoped to static
  recovery and early-boot tools.
- **Upstream updates are the security unit.** Meldra avoids an unauditable pile
  of permanent one-off patches.

## Build and test

The build expects a Linux host with Python 3.11+, a C/C++ toolchain, Meson,
Ninja, CPIO, and QEMU. Downloaded sources are checksum-pinned in
`sources.lock.toml`.

```sh
# Validate component policy, build Hearth, and run the test suite
make check

# Build the kernel and base userspace
make kernel
make packages

# Build the Wayland and desktop dependency stacks
make graphics-packages
make desktop-libs
make fonts
make xkeyboard-config
make labwc

# Build every desktop package (one at a time, from pinned sources)
python3 tools/build_gnome_platform.py --all

# Assemble a desktop and build its live ISO (gnome, budgie or cosmic)
python3 tools/assemble_gnome_rootfs.py --desktop cosmic --root build/rootfs-cosmic --packages build/packages
make cosmic-iso

# Boot it in QEMU
python3 tools/meldra_vm.py start --iso build/meldra-cosmic.iso --uefi --memory 2048

# Smoke-test each desktop
make gnome-smoke budgie-smoke cosmic-smoke
```

For the smaller serial-only smoke test:

```sh
make boot-smoke
```

Installer checks: the storage matrix boots the GNOME initramfs and drives `meldra-install`; the graphical test boots
the GNOME ISO (`make gnome-iso`) and drives Install Meldra. The graphical test still clicks the previous installer
window's positions and needs recalibrating for the new seven-step window (the new installer was checked by hand in
QEMU, see above):

```sh
make installer-smoke

# Focused runs
make install-storage-smoke
make install-gui-smoke
python3 tools/install_storage_smoke.py --case encrypted-alongside
```

Generated test disks are removed after each run. Pass `--keep-disks` directly to either Python smoke runner when
the installed image is needed for debugging; reports remain in `build/reports/` and screenshots in
`build/screenshots/`.

## Meldra-owned components

### Hearth

Hearth is Meldra's compact PID 1 and service supervisor. It mounts the early
filesystems, launches declarative services, reaps child processes, respawns
long-running services, prints `[  OK  ]` / `[ WARN ]` / `[FAILED]` status lines
for each one on every console during boot, and performs orderly shutdown.

### Kiln

Kiln is Meldra's package format and package manager. Packages carry explicit
dependencies and are installed through traversal-safe, conflict-aware archive
handling. `kiln upgrade` replaces an installed version file by file, checks every
conflict before writing anything, and keeps locally changed files in `/etc`. The
implementation is intentionally small enough to audit.

## Repository map

```text
components.toml                 BSD component admission and provenance
sources.lock.toml               pinned upstream versions and checksums
repository.toml                 package dependency and readiness catalog
kernel/config/                  Meldra kernel configuration fragments
init/                           Hearth and service definitions
kiln/                           Kiln package manager
update/                         meldra-update, the update client
hwreport/                       meldra-hwreport, the hardware report for testing on real computers
installer/                      Install Meldra and meldra-install
keys/                           the public update key and the Secure Boot certificate
desktop/                        login screen, apps, and Labwc session configuration
profiles/                       base, Labwc, and GNOME installation profiles
docs/                           architecture, boot, desktop, security, roadmap
scripts/                        QEMU smoke and graphical preview launchers
tools/                          reproducible build and assembly pipelines
tests/                          policy, resolver, and package-manager tests
```

## Roadmap

1. Real-hardware testing with `meldra-hwreport` ([docs/hardware-testing.md](docs/hardware-testing.md)): Intel
   and AMD laptops, NVIDIA desktops, Wi-Fi cards, Bluetooth pairing, suspend/resume.
2. Recalibrate the graphical installer smoke test for the new installer, and publish the first signed update
   index (`tools/publish_updates.py upload`).
3. Keep build-machine paths out of every package (76 files still carry them), and sign the initramfs with
   unified kernel images.
4. Hyprland, then KDE Plasma; fonts for Chinese, Japanese and Korean text.
5. Recovery: a way to repair a system that does not start.
6. Begin isolated BSD-subsystem experiments behind stable Linux interfaces.

The detailed delivery gates live in [docs/roadmap.md](docs/roadmap.md), while
[docs/architecture.md](docs/architecture.md) explains the kernel-integration
model and [docs/security.md](docs/security.md) defines vulnerability handling.

## Project rules

1. Keep the system bootable after every integration step.
2. Port one subsystem at a time behind an explicit boundary.
3. Preserve upstream copyright and license notices.
4. Require repeatable builds, tests, and a rollback path.
5. Report limitations honestly—screenshots and status must come from the real
   Meldra image, not a host-side mockup.

---

<div align="center">
  <strong>Meldra OS is under active construction.</strong><br>
  Three desktops, an installer and signed updates run today; real hardware comes next.
</div>
