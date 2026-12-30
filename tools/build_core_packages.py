#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Package BusyBox, built separately (the BUSYBOX binary the Makefile names). Meldra's own packages, Hearth and
Kiln among them, are Kbuild recipes now: `kbuild/kbuild build hearth kiln ...` (recipes/, source.path)."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kiln.cli import build


def write_manifest(
    path: Path, name: str, version: str, description: str, dependencies: tuple[str, ...] = ()
) -> None:
    dependency_list = ", ".join(f'"{dependency}"' for dependency in dependencies)
    path.write_text(
        "[package]\n"
        f'name = "{name}"\n'
        f'version = "{version}"\n'
        f'description = "{description}"\n'
        'architecture = "x86_64"\n'
        f'dependencies = [{dependency_list}]\n',
        encoding="utf-8",
    )


def build_busybox(binary: Path, work: Path, output: Path) -> None:
    source = work / "busybox"
    applets = (
        "sh", "ash", "mount", "umount", "agetty", "login", "getty",
        "poweroff", "reboot", "echo", "cat", "sleep", "uname", "ls", "dmesg",
        "ip", "udhcpc", "ping", "mkdir", "chmod", "chown", "cp", "mv", "rm",
        "ps", "kill", "tar", "gzip", "sha256sum", "switch_root",
        # Everyday user tools, so a terminal session is usable. No daemons and nothing that needs setuid.
        "awk", "basename", "clear", "cut", "date", "df", "diff", "dirname", "du", "env", "expr", "false",
        "find", "free", "grep", "gunzip", "head", "hostname", "id", "less", "ln", "more", "nslookup", "printf",
        "pwd", "readlink", "realpath", "rmdir", "sed", "seq", "sort", "stat", "tail", "tee", "test", "[",
        "top", "touch", "tr", "true", "uniq", "uptime", "vi", "wc", "wget", "which", "whoami", "xargs",
        "zcat", "cryptpw", "stty", "sync", "killall", "pgrep", "pkill", "nc", "traceroute", "tree", "watch", "yes", "unzip", "xz",
    )
    binary_target = source / "root/bin/busybox"
    binary_target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(binary, binary_target)
    for applet in applets:
        # One binary, many names: symlinks rather than ~1 MB copies per applet.
        (source / "root/bin" / applet).symlink_to("busybox")
    write_manifest(
        source / "KILN.toml", "busybox", "1.36.1", "Meldra bootstrap command-line runtime"
    )
    build(source, output / "busybox-1.36.1.kiln")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--busybox", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="meldra-packages-") as directory:
        work = Path(directory)
        if not args.busybox.is_file():
            parser.error(f"BusyBox not found: {args.busybox}")
        build_busybox(args.busybox, work, args.output)
    print(f"built busybox in {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
