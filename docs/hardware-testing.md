# Testing Meldra on real hardware

Meldra has been tested in virtual machines. This guide is for running it on real computers and reporting
what works. A test needs no installation: the live system runs from a USB stick and changes nothing on the
computer.

## 1. Make a USB stick

Use any of the three ISOs (`make gnome-iso`, `budgie-iso` or `cosmic-iso`). Each one works as a DVD and, written
as it is, as a USB stick that boots on both UEFI and legacy BIOS. Everything on the stick is erased.

- **Linux:** `sudo dd if=build/meldra-cosmic.iso of=/dev/sdX bs=4M conv=fsync status=progress`. Replace `sdX`
  with the stick. Check with `lsblk` first: writing to the wrong disk destroys it.
- **Windows:** Rufus, in **DD image** mode (not ISO mode); or balenaEtcher.
- **Any system:** balenaEtcher or GNOME Disks ("Restore Disk Image").

Ventoy has not been tested.

## 2. Start from it

1. Plug the stick in and open the computer's boot menu while it starts (usually F12, F11, F8 or Esc; on Macs,
   hold Option).
2. Choose the USB stick: the UEFI entry when there is one.
3. With **Secure Boot on**, the first start shows "Verification failed". Enroll Meldra's key once as
   [docs/secure-boot.md](secure-boot.md) describes. Press a key within 10 seconds of the MokManager prompt, or it
   carries on and fails again.
   - The key is *Meldra OS Secure Boot 2026*.
   - Its SHA-1 fingerprint is `BE:D5:B9:DF:59:4E:43:08:68:6A:8E:26:71:F3:A3:E5:D1:1C:88:CD`.
4. GRUB shows the Meldra menu. The first entry starts the live desktop, which logs in by itself.

If the screen stays black after GRUB, start again. Press `e` on the first entry, add `nomodeset` at the end of
the `linux` line, and press F10. Report that it was needed.

## 3. Make the report

Open a terminal (Console, COSMIC Terminal or Foot) and run:

```sh
meldra-hwreport                   # asks for the administrator password, for the kernel log
meldra-hwreport --suspend-test    # also suspends for 20 seconds and wakes up by itself (laptops)
```

It writes `meldra-hardware-report-<model>-<date>.txt` in the home folder. The file lists:
- The problems it found by itself: devices with no driver, firmware that failed to load, no accelerated
  graphics, a Wi-Fi card without an interface, no sound card, a laptop without a touchpad or battery.
- Everything it looked at.

It sends nothing anywhere. Copy the file to another USB stick, or attach it from Firefox.

The live system forgets everything when it shuts down, so save the report first.

## 4. Check what only a person can check

Fill this in and add it to the report:

| What | How to check | Result |
| --- | --- | --- |
| Display | Right resolution? Brightness keys change it? | |
| External screen | HDMI/DisplayPort/USB-C screen shows a picture? | |
| Graphics speed | Windows move smoothly? (Firefox: about:support → "Compositing") | |
| Keyboard | All keys, including volume and brightness? | |
| Touchpad | Moves, clicks, two-finger scroll? | |
| Touchscreen | If there is one | |
| Wi-Fi | Connects to a network? Firefox opens a website? | |
| Wired network | If there is a port | |
| Bluetooth | Finds and pairs a phone or headphones? | |
| Speakers | Settings → Sound → test plays? | |
| Headphone jack | Sound switches to it? | |
| Microphone | Level moves when you speak (Settings → Sound)? | |
| Webcam | Detected (in the report under "Cameras")? | |
| USB | A stick plugged in shows up in Files? | |
| Battery | Percentage shown and changing? | |
| Suspend | `--suspend-test` came back; lid close and open works? | |
| Power off / restart | Both finish? | |
| Install (optional) | Installed to a spare disk and starts from it? | |

## 5. Send it

Open an issue with the **Hardware report** template:
<https://github.com/XenoTechWorks/Meldra-OS/issues/new?template=hardware-report.md>. Attach the report file and
the table.

## Machines worth testing first

- Intel laptops from 2018 on (8th–14th generation Core, Core Ultra): graphics (i915/xe), audio (SOF), touchpads
  (I2C), and Wi-Fi (iwlwifi).
- AMD Ryzen laptops from 2020 on: graphics (amdgpu), sleep (s2idle, amd_pmc), and audio (ACP).
- Desktops with NVIDIA cards:
  - GTX 16 and RTX cards run nouveau with GSP firmware and NVK (Vulkan).
  - Older cards run nouveau without reclocking, so they are slow.
- Wi-Fi from MediaTek (mt7921/mt7925), Realtek (rtw88/rtw89) and Qualcomm (ath11k/ath12k).

## What Meldra includes for real hardware

- **Graphics:** Mesa 26.2 with Intel (iris, crocus, ANV, hasvk), AMD (radeonsi, RADV), NVIDIA (nouveau, NVK) and
  zink. Firmware for i915, xe, amdgpu, radeon and NVIDIA GSP.
- **CPU:** Intel and AMD microcode, loaded at the very start of every boot (`/boot/ucode.img`).
- **Audio:**
  - HDA codecs (Realtek, Conexant, Cirrus, Analog, VIA, SigmaTel, CA0132) and Cirrus CS35L41 amplifiers.
  - Intel SOF, through Panther Lake, with SoundWire and digital microphones; AMD ACP.
  - USB audio.
- **Laptops:**
  - I2C touchpads (Intel LPSS and pin controllers, AMD), batteries, backlight, and lid and buttons.
  - Intel VBTN/HID events, plus ThinkPad, IdeaPad, ASUS, Dell, HP, Acer, Huawei and MSI extras.
  - Sensor hubs, and AMD PMC/PMF.
- **Storage:** NVMe, including behind Intel VMD ("RST" mode), SATA, USB (UAS) and SD card readers (Realtek).
- **Network:** Intel, Realtek, MediaTek, Qualcomm and Broadcom Wi-Fi; Intel, Realtek, Aquantia, Broadcom and
  USB Ethernet; Bluetooth for Intel, Realtek, MediaTek, Qualcomm and Broadcom.
- **Other:** USB-C (UCSI), Thunderbolt/USB4, webcams (UVC), game controllers (Xbox, PlayStation, Nintendo), and
  TPM.

- **Fingerprint readers:** every reader libfprint supports (Goodix, Synaptics, Elan, Validity/VFS, AuthenTec,
  FocalTech, UPEK and more). Enroll with `fprintd-enroll`, check with `fprintd-verify`, and the lock screen
  accepts the finger. With a reader, please report: `fprintd-list $USER` after enrolling, and whether unlocking works.

Not yet: Intel IPU6/IPU7 cameras (many recent thin laptops), and NVIDIA's proprietary driver.
