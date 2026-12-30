#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build a bootable Meldra live ISO with GRUB.

The ISO boots on BIOS and on UEFI with or without Secure Boot, from a DVD or written to a USB stick as it is:

  UEFI   an EFI system partition image (also El Torito's UEFI entry) holding Debian's Microsoft-signed shim as
         EFI/BOOT/BOOTX64.EFI, MokManager, Meldra's signed GRUB, and Meldra's certificate to enroll
         (all from the meldra-boot package in the root); GRUB starts the signed kernel
  BIOS   a GRUB core image made from the build machine's i386-pc modules (needs no signature)

Both GRUBs find the medium by /boot/grub/meldra-medium and read /boot/grub/grub.cfg. CPU microcode
(/boot/ucode.img from the microcode package) is loaded in front of the initramfs.

Needs xorriso, mtools (mformat, mcopy) and GRUB's i386-pc modules on the build machine.

Two layouts:
  --rootfs DIR      (live layout, the default for releases) the root is packed as a zstd squashfs at
                    /live/root.sfs, and a small initramfs (init/live-init.sh and the root's static busybox) mounts it
                    under a RAM overlay. The live system reads the image as it goes, so it needs far less RAM.
  --initramfs FILE  the whole root as one initramfs that is unpacked into RAM (QEMU tests boot this form directly).

mksquashfs is built from the pinned host_tools.squashfs_tools source on first use (build/host-tools/squashfs)."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib


GRUB_CFG = """set timeout=5
set default=0

menuentry 'Meldra OS {title}' {{
    linux /boot/bzImage console=tty0 console=ttyS0 rdinit=/init panic=1
    initrd {initrds}
}}
"""
LIVE_EXTRA_ENTRY = """
menuentry 'Meldra OS {title} (copy to RAM: the medium can be removed)' {{
    linux /boot/bzImage console=tty0 console=ttyS0 rdinit=/init panic=1 meldra.toram
    initrd {initrds}
}}
"""
FIRMWARE_ENTRY = """
if [ "$grub_platform" = "efi" ]; then
    menuentry 'Firmware settings' {
        fwsetup
    }
fi
"""
BIOS_MODULES = ("biosdisk", "iso9660", "part_gpt", "part_msdos", "fat", "normal", "linux", "search",
                "search_fs_file", "configfile", "echo", "test", "gzio", "minicmd", "all_video", "serial", "terminal")
BIOS_EARLY = """search --no-floppy --set=root --file /boot/grub/meldra-medium
set prefix=($root)/boot/grub
configfile ($root)/boot/grub/grub.cfg
"""
HOST_SQUASHFS = Path("build/host-tools/squashfs")
LIVE_APPLETS = ("sh", "mount", "umount", "mkdir", "sleep", "cat", "cp", "grep", "echo", "switch_root", "losetup")
TITLES = {"gnome": "GNOME", "budgie": "Budgie", "cosmic": "COSMIC"}


def efi_image(boot: Path, path: Path) -> None:
    """A FAT image with the Secure Boot chain: firmware starts EFI/BOOT/BOOTX64.EFI (shim), which starts
    grubx64.efi beside it, or MokManager when GRUB's signature is not trusted yet."""
    files = ("BOOTX64.EFI", "mmx64.efi", "grubx64.efi", "ENROLL_THIS_KEY_IN_MOKMANAGER.cer")
    for name in files:
        if not (boot / name).is_file():
            raise RuntimeError(f"{boot / name} is missing: the root needs the meldra-boot package")
    size_kib = sum((boot / name).stat().st_size for name in files) // 1024 + 1024
    subprocess.run(["truncate", "-s", f"{size_kib}K", str(path)], check=True)
    subprocess.run(["mformat", "-i", str(path), "-v", "MELDRA_EFI", "::"], check=True)
    subprocess.run(["mmd", "-i", str(path), "::/EFI", "::/EFI/BOOT"], check=True)
    for name in files[:3]:
        subprocess.run(["mcopy", "-i", str(path), str(boot / name), f"::/EFI/BOOT/{name}"], check=True)
    subprocess.run(["mcopy", "-i", str(path), str(boot / files[3]), f"::/{files[3]}"], check=True)


def bios_core(tree: Path) -> None:
    modules = Path("/usr/lib/grub/i386-pc")
    if not (modules / "cdboot.img").is_file():
        raise RuntimeError("GRUB's i386-pc modules are missing (/usr/lib/grub/i386-pc): install grub")
    target = tree / "boot/grub/i386-pc"
    target.mkdir(parents=True)
    with tempfile.NamedTemporaryFile("w", suffix=".cfg") as early:
        early.write(BIOS_EARLY)
        early.flush()
        subprocess.run(["grub-mkimage", "-O", "i386-pc-eltorito", "-d", str(modules), "-p", "/boot/grub",
                        "-c", early.name, "-o", str(target / "eltorito.img"), *BIOS_MODULES], check=True)


def make_iso(tree: Path, efi: Path, output: Path, label: str) -> None:
    subprocess.run([
        "xorriso", "-as", "mkisofs", "-iso-level", "3", "-full-iso9660-filenames", "-joliet", "-rational-rock",
        "-volid", label, "-partition_offset", "16",
        "--grub2-mbr", "/usr/lib/grub/i386-pc/boot_hybrid.img", "--mbr-force-bootable",
        "-append_partition", "2", "C12A7328-F81F-11D2-BA4B-00A0C93EC93B", str(efi), "-appended_part_as_gpt",
        "-eltorito-boot", "boot/grub/i386-pc/eltorito.img", "-no-emul-boot", "-boot-load-size", "4",
        "-boot-info-table", "--grub2-boot-info",
        "-eltorito-alt-boot", "-e", "--interval:appended_partition_2:all::", "-no-emul-boot",
        "-output", str(output), str(tree)], check=True, stderr=subprocess.DEVNULL)


def ensure_mksquashfs() -> Path:
    """Build mksquashfs (gzip/xz/zstd) from the pinned source, once."""
    binary = HOST_SQUASHFS.resolve() / "bin/mksquashfs"
    if binary.is_file():
        return binary
    lock = tomllib.loads(Path("sources.lock.toml").read_text(encoding="utf-8"))["host_tools"]["squashfs_tools"]
    archive = Path("build/downloads") / Path(lock["url"]).name
    if not archive.is_file():
        raise RuntimeError(f"missing {archive} (run tools/pin_source.py or fetch the pinned sources)")
    if hashlib.sha256(archive.read_bytes()).hexdigest() != lock["sha256"]:
        raise RuntimeError(f"{archive} does not match its pinned checksum")
    with tempfile.TemporaryDirectory(prefix="meldra-squashfs-") as temporary:
        with tarfile.open(archive) as bundle:
            bundle.extractall(temporary, filter="data")
        tree = next(Path(temporary).iterdir()) / "squashfs-tools"
        subprocess.run(["make", f"-j{os.cpu_count() or 2}", "GZIP_SUPPORT=1", "XZ_SUPPORT=1", "ZSTD_SUPPORT=1",
                        "LZO_SUPPORT=0", "LZ4_SUPPORT=0", "XATTR_SUPPORT=1"], cwd=tree, check=True,
                       stdout=subprocess.DEVNULL)
        binary.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(tree / "mksquashfs", binary)
    return binary


def live_initramfs(rootfs: Path, image_id: str, output: Path) -> None:
    """The live ISO's early userspace: the root's own static busybox and init/live-init.sh."""
    busybox = rootfs / "bin/busybox"
    if not busybox.is_file() or b"statically linked" not in subprocess.run(
            ["file", "-L", str(busybox)], capture_output=True, check=True).stdout:
        raise RuntimeError(f"{busybox} is missing or not static")
    with tempfile.TemporaryDirectory(prefix="meldra-live-initramfs-") as temporary:
        root = Path(temporary)
        for directory in ("bin", "dev", "proc", "sys"):
            (root / directory).mkdir()
        shutil.copy2(busybox, root / "bin/busybox")
        for applet in LIVE_APPLETS:
            (root / "bin" / applet).symlink_to("busybox")
        shutil.copy2("init/live-init.sh", root / "init")
        (root / "init").chmod(0o755)
        (root / "live-image-id").write_text(image_id + "\n", encoding="utf-8")
        subprocess.run([sys.executable, "tools/pack_rootfs.py", "--root", str(root), "--output", str(output)],
                       check=True, stdout=subprocess.DEVNULL)


def live_tree(rootfs: Path, tree: Path) -> str:
    """Pack the root as /live/root.sfs and return the image ID that ties the initramfs to this medium."""
    live = tree / "live"
    live.mkdir()
    squashfs = live / "root.sfs"
    subprocess.run([str(ensure_mksquashfs()), str(rootfs), str(squashfs), "-comp", "zstd",
                    "-Xcompression-level", "15", "-b", "1M", "-all-root", "-no-progress", "-quiet",
                    "-mkfs-time", "0", "-all-time", "0", "-e", "init",
                    # mksquashfs uses every CPU thread otherwise; builds keep to MELDRA_JOBS (heat and memory).
                    "-processors", os.environ.get("MELDRA_JOBS", "3")], check=True)
    image_id = hashlib.sha256(squashfs.read_bytes()).hexdigest()[:32]
    (live / "meldra-live.id").write_text(image_id + "\n", encoding="utf-8")
    return image_id


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel", type=Path, default=Path("build/bzImage"))
    layout = parser.add_mutually_exclusive_group()
    layout.add_argument("--rootfs", type=Path, help="assembled root to pack as a squashfs (live layout)")
    layout.add_argument("--initramfs", type=Path, help="whole-root initramfs (unpacked into RAM)")
    parser.add_argument("--output", type=Path, default=Path("build/meldra-gnome.iso"))
    parser.add_argument("--desktop", choices=sorted(TITLES), default="gnome")
    args = parser.parse_args()
    if not args.rootfs and not args.initramfs:
        args.initramfs = Path(f"build/meldra-{args.desktop}-initramfs.cpio.gz")
    if args.rootfs and not (args.rootfs / "bin/busybox").is_file():
        parser.error(f"not an assembled root: {args.rootfs}")
    for artifact in (args.kernel, *([args.initramfs] if args.initramfs else [])):
        if not artifact.is_file():
            parser.error(f"missing artifact: {artifact}")
    for tool in ("xorriso", "mformat", "mcopy", "grub-mkimage"):
        if not shutil.which(tool):
            parser.error(f"{tool} is required")
    boot_root = args.rootfs if args.rootfs else Path(f"build/rootfs-{args.desktop}")
    boot = boot_root / "usr/lib/meldra/boot"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="meldra-iso-") as temporary:
        tree = Path(temporary)
        (tree / "boot/grub").mkdir(parents=True)
        shutil.copy2(args.kernel, tree / "boot/bzImage")
        title = TITLES[args.desktop]
        initrds = []
        if (boot_root / "boot/ucode.img").is_file():
            shutil.copy2(boot_root / "boot/ucode.img", tree / "boot/ucode.img")
            initrds.append("/boot/ucode.img")
        if args.rootfs:
            initrd = "meldra-live-initramfs.cpio.gz"
            image_id = live_tree(args.rootfs, tree)
            live_initramfs(args.rootfs, image_id, tree / "boot" / initrd)
            initrds.append(f"/boot/{initrd}")
            grub_cfg = GRUB_CFG.format(title=title, initrds=" ".join(initrds)) + \
                LIVE_EXTRA_ENTRY.format(title=title, initrds=" ".join(initrds))
        else:
            initrd = f"meldra-{args.desktop}-initramfs.cpio.gz"
            shutil.copy2(args.initramfs, tree / "boot" / initrd)
            initrds.append(f"/boot/{initrd}")
            grub_cfg = GRUB_CFG.format(title=title, initrds=" ".join(initrds))
        (tree / "boot/grub/grub.cfg").write_text(grub_cfg + FIRMWARE_ENTRY, encoding="utf-8")
        (tree / "boot/grub/meldra-medium").write_text("Meldra OS boot medium\n", encoding="utf-8")
        # On the ISO itself too, for people who enroll the key from Linux (mokutil --import) or read the docs.
        shutil.copy2(boot / "ENROLL_THIS_KEY_IN_MOKMANAGER.cer", tree / "ENROLL_THIS_KEY_IN_MOKMANAGER.cer")
        bios_core(tree)
        efi = Path(temporary + "-efi.img")
        try:
            efi_image(boot, efi)
            make_iso(tree, efi, args.output.resolve(), f"MELDRA_{TITLES[args.desktop].upper()}")
        finally:
            efi.unlink(missing_ok=True)
    print(f"built bootable ISO: {args.output} ({args.output.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
