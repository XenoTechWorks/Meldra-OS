<div align="center">

<img src="docs/brand/meldra-logo.svg" width="128" alt="The Meldra OS logo: a teal block and a peach block side by side, split by a stem that forks into a lavender triangle">

# Meldra OS

**Linux compatibility. BSD discipline. One carefully engineered system.**

![Status](https://img.shields.io/badge/status-developer_preview-F0A27A)
![Kernel](https://img.shields.io/badge/kernel-Linux_6.18.62-5FC9C3)
![Secure Boot](https://img.shields.io/badge/Secure_Boot-signed_chain-A99FD6)
![Desktops](https://img.shields.io/badge/desktops-GNOME_·_Budgie_·_COSMIC-5FC9C3)
![Graphics](https://img.shields.io/badge/GPUs-Intel_·_AMD_·_NVIDIA-F0A27A)

[Screenshots](#screenshots) · [Try it](#try-it) · [What's inside](#whats-inside) · [Secure Boot](#secure-boot) ·
[Status](#status) · [Build it](#build-it) · [Roadmap](#roadmap)

<img src="docs/screenshots/gnome-fastfetch.png" width="820" alt="Meldra OS running GNOME: Console shows fastfetch with the Meldra block logo, OS Meldra OS Developer Preview, kernel 6.18.62-meldra, window manager Mutter on Wayland">

</div>

Meldra OS is an independent operating system. Linux runs its hardware and apps; on top sits its own userspace:
**Hearth**, its init system, and **Kiln**, its package manager. Every package is built from pinned, checksummed
sources. Its longer-term goal is to bring in selected BSD designs, one reviewed subsystem at a time, without
breaking Linux compatibility.

> [!NOTE]
> Meldra is a **developer preview**. It installs and runs three desktops, starts with Secure Boot on, and
> updates itself from a signed repository, but it has only been tested in virtual machines so far. Please don't
> install it on a computer you rely on yet. If you have one to spare, a
> [hardware report](docs/hardware-testing.md) helps a lot.

## Screenshots

Every image here is from the real Meldra ISOs, captured in QEMU. None are mockups.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/cosmic-desktop.png" alt="The COSMIC desktop on Meldra with the Glass Chip wallpaper, the top panel and a dock with Firefox, Files and Terminal"></td>
    <td width="50%"><img src="docs/screenshots/cosmic-terminal.png" alt="COSMIC Terminal, translucent, running fastfetch with the Meldra logo; window manager cosmic-comp"></td>
  </tr>
  <tr>
    <td align="center"><b>COSMIC</b>: System76's Rust desktop</td>
    <td align="center">COSMIC Terminal</td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/gnome-overview.png" alt="GNOME Shell's Activities overview on Meldra with the blue Adwaita wallpaper and the dash"></td>
    <td><img src="docs/screenshots/gnome-settings.png" alt="GNOME Settings on Meldra, open at Network, with a connected wired connection"></td>
  </tr>
  <tr>
    <td align="center"><b>GNOME</b> 50: the Activities overview</td>
    <td align="center">GNOME Settings</td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/budgie-desktop.png" alt="The Budgie desktop on Meldra with a photo of Lake Sherburne and snowy mountains, and the bottom panel"></td>
    <td><img src="docs/screenshots/budgie-menu.png" alt="Budgie's app menu open on Meldra, listing Budgie Control Center, Console, Files, Firefox, Install Meldra and Text Editor"></td>
  </tr>
  <tr>
    <td align="center"><b>Budgie</b> 10.10 on labwc</td>
    <td align="center">Budgie's app menu</td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/installer-welcome.png" alt="The Install Meldra window, Welcome step: green checks for UEFI mode, an 8 GB disk, memory, power and Secure Boot"></td>
    <td><img src="docs/screenshots/installer-disk.png" alt="The Install Meldra window, Disk step: a 21.5 GB disk selected, erase or install alongside, an encryption checkbox and a swap file size"></td>
  </tr>
  <tr>
    <td align="center"><b>Install Meldra</b>: checks the computer first</td>
    <td align="center">Erase, install alongside, or encrypt</td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/secure-boot-enroll.png" alt="Shim's MokManager on a blue screen, selecting the file ENROLL_THIS_KEY_IN_MOKMANAGER.cer to enroll Meldra's key"></td>
    <td><img src="docs/screenshots/login.png" alt="Meldra's login screen on an installed system, showing the user tester and a password field"></td>
  </tr>
  <tr>
    <td align="center"><b>Secure Boot</b>: enrolling Meldra's key, once</td>
    <td align="center">The login screen on an installed system</td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/screenshots/firefox-cosmic.png" alt="Firefox on Meldra's COSMIC desktop"></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><b>Firefox</b>: Mozilla's own signed build, on every desktop</td>
  </tr>
</table>

## Try it

Build an ISO (see [Build it](#build-it)), then start it in QEMU:

```sh
make cosmic-iso                     # or gnome-iso, budgie-iso
python3 tools/meldra_vm.py start --iso build/meldra-cosmic.iso --uefi --memory 2048
```

The same ISO works written to a USB stick (`dd`, or Rufus in DD mode). It starts on UEFI, with or without
Secure Boot, and on older BIOS computers. The live system logs in by itself and needs about 2 GB of memory.
**Install Meldra**, in the app menu or the dock, puts it on a disk (UEFI computers only).

To try Meldra on a real computer and tell us what works, follow
[docs/hardware-testing.md](docs/hardware-testing.md). In short, run `meldra-hwreport` and attach the text file it
writes to a [hardware report](https://github.com/XenoTechWorks/Meldra-OS/issues/new?template=hardware-report.md).

## What's inside

| | |
| --- | --- |
| **Desktops** | GNOME Shell 50.6 · Budgie 10.10.4 on labwc 0.9 · COSMIC epoch 1.12 (one ISO each) |
| **Apps** | Firefox 162, Files, Text Editor, Console or COSMIC Terminal, Settings, fastfetch |
| **Graphics** | Mesa 26.2: Intel (iris, ANV), AMD (radeonsi, RADV), NVIDIA (nouveau, NVK, with GSP firmware), zink, virgl |
| **Hardware** | Intel and AMD microcode at every start; laptop touchpads, batteries, backlight and vendor keys (ThinkPad, ASUS, Dell, HP, Lenovo…); Intel SOF audio; NVMe behind Intel VMD; USB-C and Thunderbolt; webcams; Wi-Fi and Bluetooth firmware |
| **Network and sound** | NetworkManager with WPA2/WPA3 · PipeWire 1.6 with WirePlumber · BlueZ 5.88 |
| **Accessibility** | Orca 50 screen reader (Super+Alt+S) on every desktop |
| **Security** | Secure Boot chain, signed kernel modules only, optional LUKS2 disk encryption, signed updates |
| **Base** | Linux 6.18.62 · glibc 2.44 · Hearth (init) · Kiln (packages) · GRUB 2.14 |

Wallpapers come from the desktops' own projects. Meldra ships no artwork of its own besides its logo.

### Install Meldra

A seven-step installer: **Welcome** (checks for UEFI mode and a disk of at least 8 GB, and points out memory,
power and Secure Boot), **Keyboard**, **Time zone**, **Disk** (erase, or install alongside other systems;
optional encryption and a swap file), **Account**, **Summary** (nothing changes before you confirm), and
**Install**, with real progress and the full log. `meldra-install --help` does the same from a shell.

Installed systems start at Meldra's own login screen. Encrypted ones ask for the disk password first.

### Updates

```sh
meldra-update check          # what would change
sudo meldra-update apply     # download, verify and install
```

The update index is signed with Meldra's Ed25519 key. Systems trust only its public half
(`keys/meldra-update.pub`), refuse an index older than the last one applied, and check every package's SHA-256.
`kiln upgrade` keeps your changed configuration files. The previous kernel stays bootable from GRUB's menu.
See [docs/updates.md](docs/updates.md).

## Secure Boot

Meldra starts on a PC with Secure Boot on, with no need to turn it off:

```text
firmware ──▶ shim 16.1 ──▶ GRUB 2.14 ──▶ Linux 6.18 ──▶ kernel modules
             signed by       signed by     signed by      signed at build,
             Microsoft       Meldra        Meldra         unsigned ones refused
```

The first time, shim shows a blue **MokManager** screen. Choose *Enroll key from disk* and pick
`ENROLL_THIS_KEY_IN_MOKMANAGER.cer`; you only do this once per computer. Step-by-step instructions, the key's
fingerprint, and what is and isn't covered are in [docs/secure-boot.md](docs/secure-boot.md).

This was checked in QEMU with Secure Boot enforcing and Microsoft's keys, as on a PC sold with Windows: the live
ISO, an install, and the installed system all started; signed modules loaded; an unsigned kernel was refused.

## Status

| Area | State | Notes |
| --- | --- | --- |
| Kernel and init | ✅ Running | Linux 6.18.62-meldra, Hearth as PID 1 with `[  OK  ]` boot lines |
| Packages | ✅ Tested | Kiln: install, upgrade, remove; dependency and path-safety checks |
| Desktops | ✅ Usable preview | GNOME, Budgie, COSMIC, each from its own live ISO |
| Installer | ✅ Working in QEMU | Plain, encrypted, alongside, encrypted-alongside |
| Secure Boot | ✅ Working in QEMU | Live and installed systems, Microsoft keys enforcing |
| Updates | ✅ Working in QEMU | Signed index, rollback protection; no public repository yet |
| Graphics | ✅ Accelerated in QEMU | virgl tested; Intel, AMD and NVIDIA drivers built in, untested on hardware |
| Real hardware | 🧪 Ready to test | `meldra-hwreport` and a testing guide; no physical machine reports yet |
| Recovery | ⏳ Not started | No repair mode yet |

**Known issues:** GNOME's screen lock is off (it needs GNOME's own login manager). Console prints a GnuTLS
warning when it opens. Chinese, Japanese and Korean text shows as boxes. Some packages still contain
build-machine paths.

## Build it

You need a Linux machine with Python 3.11+, a C/C++ toolchain, Meson, Ninja, cpio, xorriso, mtools, GRUB's
i386-pc files and QEMU. Every download is pinned by checksum in `sources.lock.toml`.

```sh
make check                                    # policy checks, Hearth, and the test suite
make kernel packages                          # kernel and base userspace
make graphics-packages desktop-libs fonts xkeyboard-config labwc
python3 tools/build_gnome_platform.py --all   # every desktop package, from pinned sources

# Put together a desktop and build its ISO (gnome, budgie or cosmic)
python3 tools/assemble_gnome_rootfs.py --desktop cosmic --root build/rootfs-cosmic --packages build/packages
make cosmic-iso

make gnome-smoke budgie-smoke cosmic-smoke    # boot each desktop and check it
make installer-smoke orca-smoke boot-smoke    # installer, screen reader, serial boot
```

Signing the kernel and GRUB needs the Secure Boot key, which stays on the build machine
(`tools/secureboot.py new-key` makes one for your own builds). Without it, the build warns and leaves them
unsigned; those start with Secure Boot off.

## How it fits together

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

- **Linux is the compatibility spine.** Drivers, the syscall ABI and ordinary Linux apps keep working.
- **BSD work is admitted, not assumed.** `components.toml` records where each piece came from, its licence, its
  boundary and how mature it is.
- **glibc is the desktop ABI.** musl is only for static recovery and early-boot tools.
- **Upstream updates are the security unit.** No growing pile of permanent one-off patches.

**Hearth** is Meldra's PID 1. It mounts the early filesystems, starts declarative services, restarts those that
stop, prints a status line for each one at boot, and shuts down in order. **Kiln** is the package format and
manager: explicit dependencies, archives unpacked without path tricks or silent overwrites, and small enough to
audit.

<details>
<summary><b>Repository map</b></summary>

```text
components.toml      BSD component admission and provenance
sources.lock.toml    pinned upstream versions and checksums
repository.toml      package dependency and readiness catalog
kernel/              kernel configuration fragments and SBAT data
init/                Hearth and service definitions
kiln/                Kiln package manager
installer/           Install Meldra and meldra-install
update/              meldra-update, the update client
hwreport/            meldra-hwreport, for testing on real computers
keys/                public update key and Secure Boot certificate
desktop/             login screen, apps and session configuration
profiles/            installation profiles
docs/                architecture, boot, Secure Boot, desktop, security, roadmap; brand/ has the logo
tools/               build, assembly, signing and QEMU test tools
tests/               policy, resolver and package-manager tests
```

</details>

## Roadmap

1. **Real hardware:** reports from Intel and AMD laptops and NVIDIA desktops, covering Wi-Fi, Bluetooth and
   suspend.
2. **First public release:** the signed update repository online, and the graphical installer test brought up to
   date.
3. **Clean builds:** no build-machine paths in any package; unified kernel images so the initramfs is signed too.
4. **More desktops:** Hyprland, then KDE Plasma; fonts for Chinese, Japanese and Korean.
5. **Recovery:** a way to repair a system that does not start.
6. **BSD subsystems:** the first isolated experiments behind stable Linux interfaces.

Details are in [docs/roadmap.md](docs/roadmap.md). [docs/architecture.md](docs/architecture.md) explains the
kernel-integration model and [docs/security.md](docs/security.md) covers reporting vulnerabilities.

## Project rules

1. Keep the system bootable after every integration step.
2. Port one subsystem at a time, behind an explicit boundary.
3. Preserve upstream copyright and licence notices ([docs/licensing.md](docs/licensing.md)).
4. Require repeatable builds, tests and a rollback path.
5. Report limitations honestly: screenshots and status come from the real Meldra image, never a mockup.

<div align="center">
<br>
<img src="docs/brand/meldra-logo.svg" width="40" alt="">
<br>
<sub>Hearth and Meldra's own tools are GPL-2.0; every other component keeps its upstream licence.</sub>
</div>
