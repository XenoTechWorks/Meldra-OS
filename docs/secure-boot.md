# Secure Boot

Meldra starts with Secure Boot on. PCs trust Microsoft's keys, not Meldra's, so Meldra boots the way many
independent distributions do:

```text
firmware ──(trusts Microsoft)──▶ shim ──(trusts keys you enroll)──▶ Meldra's GRUB ──▶ Meldra's kernel ──▶ signed modules
```

| Piece | Signed by | Where it comes from |
| --- | --- | --- |
| shim (`BOOTX64.EFI`, `shimx64.efi`) | Microsoft UEFI CA 2011 **and** 2023 | Debian 13's `shim-signed`, pinned; the build checks both signatures |
| MokManager (`mmx64.efi`) | Debian's key, which shim trusts | Debian 13's `shim-helpers-amd64-signed`, pinned |
| GRUB (`grubx64.efi`) | Meldra's Secure Boot key | GRUB 2.14 built from source (signature-verified tarball), SBAT `grub,5` + `grub.meldra,1` |
| Kernel (`vmlinuz`) | Meldra's Secure Boot key | `tools/build_kernel.py`; carries an SBAT section (`kernel/sbat.csv`) |
| Kernel modules | a key made for each kernel build | `CONFIG_MODULE_SIG_FORCE`: unsigned modules are refused |

The `meldra-boot` package holds shim, MokManager, the signed GRUB and Meldra's certificate. The ISO builder and the
installer both take them from there.

## The first start with Secure Boot on: enroll Meldra's key once

1. Start the computer from the Meldra USB stick or DVD. Shim starts, but it does not know Meldra's key yet. It
   shows **Verification failed: (0x1A) Security Violation**. Press **Enter** (OK).
2. **Shim UEFI key management** (MokManager) opens with "Press any key to perform MOK management". Press a
   key **within 10 seconds**: otherwise it carries on and fails again (start over from step 1). Choose
   **Enroll key from disk**.
3. Choose the volume labelled **MELDRA_EFI** (on an installed system, the EFI partition), then
   **ENROLL_THIS_KEY_IN_MOKMANAGER.cer**.
4. **View key 0** shows the key: it must be *Meldra OS Secure Boot 2026* with the SHA-1 fingerprint
   `BE D5 B9 DF 59 4E 43 08 68 6A 8E 26 71 F3 A3 E5 D1 1C 88 CD`. Go back, choose **Continue**, then **Yes**.
5. Choose **Reboot**. Meldra now starts, and so will Meldra systems you install on this computer.

The key is kept in the computer's firmware (as a "MOK"). It applies only to software signed with Meldra's key.
To remove it later, run `mokutil --delete` from Linux, or reset the Secure Boot keys in the firmware settings.

If you would rather not enroll a key, turn Secure Boot off in the firmware settings. Meldra starts either way.

## What is checked, and what is not

- Firmware checks shim against Microsoft's keys. Shim checks GRUB against Meldra's enrolled key and GRUB's SBAT
  generation against its revocation list. GRUB asks shim to check the kernel, and the kernel checks every
  module.
- The initramfs, GRUB's configuration file and the kernel command line are **not** signed. Someone with physical
  access could change them. They could not change the kernel or its modules. Encrypting the disk protects your
  data. Signed unified kernel images, which close this gap, are planned.
- Under Secure Boot, GRUB loads only the modules built into it. The ISO and the installed system need nothing
  else.

## Keys

| Key | Where |
| --- | --- |
| Meldra's Secure Boot certificate | `keys/meldra-secureboot.crt` (PEM) and `.cer` (DER, for MokManager); committed |
| Its private key | `~/.config/meldra/secureboot-key.pem` on the build machine only; never committed; **back it up** |

`tools/secureboot.py new-key` makes the pair, and `sign` / `verify` work on EFI programs. `build_kernel.py` and the
`meldra-boot` package sign automatically when the private key is present. Without it the kernel is unsigned and
`meldra-boot` refuses to build.

If the private key leaks, anyone can sign programs that computers with Meldra's key enrolled will start. Make a
new key, ship it, ask users to enroll the new one and delete the old one with `mokutil --delete`, and publish an
advisory.

## Checked

In QEMU, with edk2's Secure Boot firmware and Microsoft's keys enrolled as on a PC sold with Windows
(`tools/meldra_vm.py start --secure-boot`):
- The firmware started shim from the COSMIC ISO.
- Shim refused the not yet trusted GRUB and opened MokManager. Meldra's key was enrolled from the MELDRA_EFI
  volume.
- After the restart the live system started with Secure Boot enforcing and was installed to disk. The installed
  disk started the same way, through its "Meldra OS" firmware entry (shim, then GRUB, then the kernel).
- With an unsigned kernel put in its place, GRUB refused it ("bad shim loader signature").
