# Everyday features

What comes ready on every Meldra desktop besides the desktop itself, and how to change it. The services are
Hearth services, each one a switch in `/etc/meldra/system.toml` (see [Mantle](mantle.md)):

```toml
[services]
time-sync = true        # chrony
firewall = true         # nftables
local-discovery = true  # Avahi: NAME.local, network printers, shared folders
printing = true         # CUPS and cups-browsed
cron = true             # cronie (scheduled jobs; runs logrotate daily)
ssh-server = false      # OpenSSH's sshd
```

`sudo mantle apply` makes a change take effect at the next boot.

## Apps

Image Viewer (Loupe), Videos (Showtime), Music (Decibels), Document Viewer (Papers), Archive Manager (File Roller),
Calculator, Calendar, Disks, Disk Usage Analyzer, System Monitor and Camera (Snapshot), on GNOME, Budgie and
COSMIC.

**Software** (GNOME Software) installs apps from [Flathub](https://flathub.org), which is set up already. From a
terminal: `flatpak install flathub org.gimp.GIMP`. Installed Flatpak apps appear in the app grid at the next login.
Meldra's own packages still come from Kiln (`sudo kiln -S name`).

## Media

GStreamer plays what people expect: H.264, H.265/HEVC, VP8, VP9, AV1, MPEG-2, AAC, MP3, FLAC, Opus, Vorbis and
more, through GStreamer's good, bad and ugly plugin sets and gst-libav on FFmpeg. `ffmpeg` and `ffprobe` are
installed too.

Video is decoded on the graphics card where it can be, through VA-API: Mesa's drivers for AMD (radeonsi) and
NVIDIA (nouveau), and Intel's media driver (iHD, Broadwell and newer; i965 for older Intel graphics). GStreamer's
`va` elements, FFmpeg (`-hwaccel vaapi`) and Firefox use it; `vainfo` lists what the card can decode and
encode. Vulkan Video is on for RADV, ANV and NVK too.

## Updates

**Software Updates** shows what is new in Meldra's signed repository and installs it (it asks for your password).
Meldra looks by itself 10 minutes after starting and then every 6 hours, and a notification says when there are
updates; nothing is installed without asking. To stop the automatic check, set `automatic-check = false` under
`[updates]` in `/etc/meldra/system.toml` and run `sudo mantle apply`. From a terminal: `meldra-update status`,
`sudo meldra-update check`, `sudo meldra-update apply` (the same as `sudo kiln -Syu`).

## Games: Steam and Wine

Steam and Wine are 32-bit programs underneath (Steam's client, and Windows programs from before 64-bit), and Meldra
has no 32-bit libraries of its own. Install them from Flathub, which brings every 32-bit library they need, Mesa's
32-bit drivers included:

```sh
flatpak install flathub com.valvesoftware.Steam    # Steam (Proton runs Windows games inside it)
flatpak install flathub com.usebottles.bottles     # Bottles: Wine for other Windows programs
```

Steam controllers, other controllers Steam supports and VR headsets work through Valve's udev rules
(`steam-devices`), which give the person at the computer access to them.

## Files: phones, cameras and network shares

Files reaches phones (MTP), cameras (PTP), Windows and NAS shares (`smb://server/share`), NFS (`nfs://`), SFTP
(`sftp://`) and the trash on every disk through gvfs. Other Meldra and Linux machines on the network appear by
name (`NAME.local`), through Avahi.

## Printing

CUPS with cups-filters and Ghostscript. Network printers that support driverless printing (IPP Everywhere, AirPrint;
most printers since about 2015) are found and added by cups-browsed with no setup. Gutenprint covers many older
printers. The first user can manage printers in Settings (they are in the `lpadmin` group); the CUPS web page is
at http://localhost:631.

## Languages

Every language glibc describes is installed in UTF-8. A user's language and formats (Settings, Region & Language)
apply at the next login; without a choice, `/etc/locale.conf` decides (`LANG=en_US.UTF-8` by default), and `C.UTF-8`
if that names a language that is not installed. `locale -a` lists them.

## Network time

chrony keeps the clock right from `pool.ntp.org` (`/etc/chrony.conf`), stepping it at boot if it is far off and
saving it to the hardware clock. `chronyc tracking` shows how it is doing.

## Firewall

On by default, with nftables: incoming connections are refused except replies to your own, loopback, ping, mDNS
(local discovery) and DHCPv6. Outgoing traffic is not limited. The rules are in `/etc/nftables.conf`; files in
`/etc/nftables.d/*.nft` are read into the incoming-connections chain, so each holds plain rules; for example, to
open a port:

```
# /etc/nftables.d/web.nft
tcp dport 8080 accept
```

`sudo nft list ruleset` shows the rules in force; `sudo nft -f /etc/nftables.conf` reloads them. iptables is
installed too (on top of nftables) for programs that expect it.

## SSH

`ssh`, `scp` and `sftp` work out of the box. The SSH server is off: set `ssh-server = true` in Mantle to turn it on.
It creates the machine's host keys on its first start and opens port 22 in the firewall (turning it off again
closes the port).

## VPNs

WireGuard and OpenVPN connections are set up in Settings, Network, VPN (the "+" button; OpenVPN can import a
`.ovpn` file). `wg` and `wg-quick` are installed for WireGuard from a terminal.

## Power

Power profiles (Power Saver, Balanced, Performance) in the top bar's menu and in Settings, Power, through
power-profiles-daemon; on laptops with AMD or Intel P-state support they change the CPU's behaviour.

## For developers

git, GnuPG (with a graphical passphrase prompt), `make`, Perl and manual pages (`man`, `apropos`) are installed.
The C and C++ compilers are one command away: `sudo kiln -S gcc` (binutils comes with it); glibc's headers are
already there. Headers of other libraries are not installed.

## Scheduled jobs and logs

cronie runs `crontab -e` jobs and the scripts in `/etc/cron.daily`, `/etc/cron.hourly` and so on. logrotate runs
daily and keeps `/var/log` from growing without bound (`/etc/logrotate.conf`).
