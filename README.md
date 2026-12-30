<img src="docs/brand/meldra-logo.svg" width="112" align="left" alt="The Meldra OS logo">

# Meldra OS

**Linux compatibility. BSD discipline. One carefully engineered system.**

![Status](https://img.shields.io/badge/status-developer_preview-F0A27A)
![Kernel](https://img.shields.io/badge/kernel-Linux_6.18.62-5FC9C3)
![Secure Boot](https://img.shields.io/badge/Secure_Boot-signed_chain-A99FD6)
![Desktops](https://img.shields.io/badge/desktops-GNOME_·_Budgie_·_COSMIC-5FC9C3)

<br clear="left">

Meldra OS is an independent operating system. Linux runs its hardware and apps; on top sits its own userspace:
**Hearth**, its init system, and **Kiln**, its package manager. Every package is built from pinned, checksummed
sources. The long-term goal is to bring in selected BSD designs one reviewed subsystem at a time, without
breaking Linux compatibility.

> [!NOTE]
> **Developer preview.** Meldra installs, runs three desktops, starts with Secure Boot on and updates itself from a
> signed repository, but it has only been tested in virtual machines so far.
> [Hardware reports](docs/hardware-testing.md) are very welcome.

<img src="docs/screenshots/gnome-fastfetch.png" alt="Meldra OS running GNOME: Console shows fastfetch with the Meldra block logo, kernel 6.18.62-meldra on Mutter (Wayland)">

<table>
  <tr>
    <td width="33%"><img src="docs/screenshots/cosmic-desktop.png" alt="The COSMIC desktop on Meldra with the Glass Chip wallpaper and the dock"></td>
    <td width="33%"><img src="docs/screenshots/budgie-menu.png" alt="Budgie on Meldra with its app menu open over a mountain lake photo"></td>
    <td width="33%"><img src="docs/screenshots/installer-disk.png" alt="The Install Meldra window at the Disk step: erase, install alongside, or encrypt"></td>
  </tr>
  <tr>
    <td align="center">COSMIC</td>
    <td align="center">Budgie</td>
    <td align="center">Install Meldra</td>
  </tr>
</table>

## What's inside

- **Three desktops**, one ISO each: GNOME 50, Budgie 10.10 and COSMIC, with Firefox, Files, a terminal and
  Settings.
- **The everyday apps**: Image Viewer, Videos, Music, Document Viewer, Archive Manager, Calculator, Calendar, Disks,
  Disk Usage, System Monitor and Camera, and **Software** with Flathub ready for anything else
  ([what comes ready](docs/everyday.md)).
- **Media that plays**: H.264, H.265, VP9, AV1, AAC, MP3 and more through GStreamer and FFmpeg, decoded by the
  graphics card where it can (VA-API: Mesa for AMD and NVIDIA, Intel's media driver).
- **Phones, cameras and network shares** in Files (MTP, SMB, NFS, SFTP), printers found on their own (CUPS,
  driverless printing, Gutenprint), network time, and every language in UTF-8.
- **A firewall on by default** (nftables), SSH (the server a switch away), WireGuard and OpenVPN, power profiles,
  cron and log rotation; git, GnuPG, Perl, make and `man` for developers, gcc one command away.
- **Intel, AMD and NVIDIA graphics** through Mesa 26 (iris/ANV, radeonsi/RADV, nouveau/NVK), plus CPU microcode,
  laptop drivers, SOF audio, Wi-Fi and Bluetooth firmware.
- **Secure Boot:** Microsoft-signed shim → signed GRUB → a signed unified kernel image (kernel, early-boot image
  and command line in one signed file) → signed modules. You enroll Meldra's key once ([how](docs/secure-boot.md)).
- **A seven-step installer** with encryption, install alongside other systems, and a swap file.
- **Software Updates**: the system checks for updates every six hours and the desktop shows a notification; one
  window lists them and installs them ([details](docs/updates.md#software-updates-and-the-automatic-check)).
- **Games**: Steam and Bottles (for Windows programs) from Flathub, with controller access set up
  ([how](docs/everyday.md#games-steam-and-wine)).
- **Kiln, a pacman-style package manager**: `sudo kiln -S gnome-text-editor`, `sudo kiln -Syu`, with signed packages, dependencies and progress bars; updates keep the previous kernel bootable, `sudo kiln rollback` undoes any install, upgrade or removal, and an update that stops partway (even from a power cut) undoes itself ([details](docs/updates.md#undoing-a-transaction-states-and-rollback)).
- **Mantle, one file for the whole system setup**: `/etc/meldra/system.toml` holds the hostname, time zone, keyboard, boot menu, services and update source; `sudo mantle` edits it in a full-screen menu and `sudo mantle apply` makes it so. Like Nix, but without packages ([details](docs/mantle.md)).
- **Kbuild, the package build system**: short commented TOML recipes (`recipes/htop/recipe.toml`) become Kiln packages, built against Meldra's own libraries and checked before they are packed; `kbuild import tmux` writes one from Arch Linux's packaging, `kbuild new URL` from any release, and a full-screen browser builds them. Meldra's own programs are Kbuild recipes too ([details](docs/kbuild.md)).
- **Recovery mode and boot fallback**: a password-protected repair menu in the boot menu, and the previous kernel starts by itself if a new one fails three times.
- **Fingerprint login**: fprintd with libfprint's drivers; enroll with `fprintd-enroll`, then unlock GNOME's lock screen with a finger.
- **Fonts** for Chinese, Japanese and Korean, colour emoji, and each desktop's own interface fonts.
- **sudo and nano** preinstalled: the first user administers the system with `sudo`, and nano (with syntax highlighting) is the default editor.
- **Orca** screen reader, NetworkManager, PipeWire and BlueZ on every desktop.

## Try it

```sh
make cosmic-iso      # or gnome-iso, budgie-iso (full steps: docs/building.md)
python3 tools/meldra_vm.py start --iso build/meldra-cosmic.iso --uefi --memory 2048
```

The ISO also works on a USB stick (`dd`, or Rufus in DD mode), on UEFI or BIOS, with Secure Boot on or off. On a
real computer, run `meldra-hwreport` and attach its report to a
[hardware report issue](https://github.com/XenoTechWorks/Meldra-OS/issues/new?template=hardware-report.md).

## Learn more

[Building](docs/building.md) · [More screenshots](docs/screenshots/) · [Roadmap](docs/roadmap.md) · [Packages & Kiln](docs/updates.md) · [Mantle](docs/mantle.md) · [Kbuild](docs/kbuild.md) · [Architecture](docs/architecture.md) ·
[Secure Boot](docs/secure-boot.md) · [Hardware testing](docs/hardware-testing.md) ·
[Security](docs/security.md) · [Licensing](docs/licensing.md)

<sub>Hearth and Meldra's own tools are GPL-2.0; every other component keeps its upstream licence. Every screenshot
comes from the real Meldra ISOs.</sub>

<p align="center">Love from the Abora Team 💜</p>
