#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build a bootable Meldra live ISO with GRUB.

With grub-mkrescue and xorriso the ISO boots on BIOS and UEFI. Without xorriso it falls back to grub-mkimage and
mkisofs, which produces a BIOS-only ISO (said so when it happens).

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


GRUB_CFG = """set timeout=3
set default=0

menuentry 'Meldra OS {title} preview' {{
    linux /boot/bzImage console=tty0 console=ttyS0 rdinit=/init panic=1
    initrd /boot/{initrd}
}}
"""
LIVE_EXTRA_ENTRY = """
menuentry 'Meldra OS {title} preview (copy to RAM: the medium can be removed)' {{
    linux /boot/bzImage console=tty0 console=ttyS0 rdinit=/init panic=1 meldra.toram
    initrd /boot/{initrd}
}}
"""
HOST_SQUASHFS = Path("build/host-tools/squashfs")
LIVE_APPLETS = ("sh", "mount", "umount", "mkdir", "sleep", "cat", "cp", "grep", "echo", "switch_root", "losetup")
TITLES = {"gnome": "GNOME", "budgie": "Budgie", "cosmic": "COSMIC"}


def build_bios_iso(tree: Path, output: Path, label: str) -> None:
    """Fallback for hosts with mkisofs but no xorriso."""
    mkimage, mkisofs = shutil.which("grub-mkimage"), shutil.which("mkisofs")
    modules = Path("/usr/lib/grub/i386-pc")
    if not mkimage or not mkisofs or not modules.is_dir():
        raise RuntimeError("need xorriso, or grub-mkimage + mkisofs + GRUB i386-pc modules")
    boot = tree / "boot/grub/i386-pc"
    boot.mkdir(parents=True)
    core = boot / "core.img"
    subprocess.run([mkimage, "-O", "i386-pc", "-p", "/boot/grub", "-o", str(core),
                    "biosdisk", "iso9660", "normal", "linux", "configfile", "search", "search_fs_file"], check=True)
    eltorito = boot / "eltorito.img"
    eltorito.write_bytes((modules / "cdboot.img").read_bytes() + core.read_bytes())
    subprocess.run([mkisofs, "-R", "-V", label, "-o", str(output),
                    "-b", "boot/grub/i386-pc/eltorito.img", "-no-emul-boot",
                    "-boot-load-size", "4", "-boot-info-table", str(tree)], check=True)
    hybrid = modules / "boot_hybrid.img"
    if hybrid.is_file():
        with output.open("r+b") as image:
            image.write(hybrid.read_bytes())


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
                    "-mkfs-time", "0", "-all-time", "0", "-e", "init"], check=True)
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
    grub = shutil.which("grub-mkrescue")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="meldra-iso-") as temporary:
        tree = Path(temporary)
        (tree / "boot/grub").mkdir(parents=True)
        shutil.copy2(args.kernel, tree / "boot/bzImage")
        title = TITLES[args.desktop]
        if args.rootfs:
            initrd = "meldra-live-initramfs.cpio.gz"
            image_id = live_tree(args.rootfs, tree)
            live_initramfs(args.rootfs, image_id, tree / "boot" / initrd)
            grub_cfg = GRUB_CFG.format(title=title, initrd=initrd) + LIVE_EXTRA_ENTRY.format(title=title, initrd=initrd)
        else:
            initrd = f"meldra-{args.desktop}-initramfs.cpio.gz"
            shutil.copy2(args.initramfs, tree / "boot" / initrd)
            grub_cfg = GRUB_CFG.format(title=title, initrd=initrd)
        (tree / "boot/grub/grub.cfg").write_text(grub_cfg, encoding="utf-8")
        output = args.output.resolve()
        if grub and shutil.which("xorriso"):
            subprocess.run([grub, "-o", str(output), str(tree)], check=True)
        else:
            build_bios_iso(tree, output, f"MELDRA_{TITLES[args.desktop].upper()}")
            print("note: xorriso not found; this ISO boots on BIOS only, not UEFI")
    print(f"built bootable ISO: {args.output} ({args.output.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
