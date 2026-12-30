#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Put together a unified kernel image: systemd-stub with the kernel, initramfs and command line inside it.

    uki.py --stub linuxx64.efi.stub --kernel vmlinuz --initrd ucode.img --initrd initrd.img \\
           --cmdline "root=... quiet" --os-release os-release --output meldra.efi

The sections follow the stub's own, each at the next multiple of its section alignment, in the order systemd's
ukify uses (.osrel, .cmdline, .uname, .initrd, .linux last). Several --initrd files are joined in order, as a boot
loader joins its initrd list (microcode first). Signing is separate (tools/secureboot.py sign): once signed, the
stub refuses a command line from the boot loader while Secure Boot is on, so the one inside is what runs.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import tempfile


def alignment(stub: Path) -> int:
    headers = subprocess.run(["objdump", "-p", str(stub)], capture_output=True, text=True, check=True).stdout
    match = re.search(r"^SectionAlignment\s+([0-9a-fA-F]+)", headers, re.MULTILINE)
    if not match:
        raise RuntimeError(f"{stub}: no SectionAlignment in its PE header")
    return int(match.group(1), 16)


def end_of_sections(stub: Path) -> int:
    """The first address after the stub's last section (VMA + size, image base included, as objcopy wants)."""
    table = subprocess.run(["objdump", "-h", str(stub)], capture_output=True, text=True, check=True).stdout
    end = 0
    for line in table.splitlines():
        fields = line.split()
        if len(fields) == 7 and fields[0].isdigit():
            end = max(end, int(fields[3], 16) + int(fields[2], 16))
    if not end:
        raise RuntimeError(f"{stub}: no sections found")
    return end


def assemble(stub: Path, kernel: Path, initrds: list[Path], cmdline: str, os_release: Path | None, uname: str | None,
             output: Path) -> None:
    align = alignment(stub)
    address = end_of_sections(stub)
    with tempfile.TemporaryDirectory(prefix="uki-") as folder:
        work = Path(folder)
        sections: list[tuple[str, Path]] = []
        if os_release is not None:
            sections.append((".osrel", os_release))
        (work / "cmdline").write_text(cmdline.strip() + "\0", encoding="utf-8")
        sections.append((".cmdline", work / "cmdline"))
        if uname:
            (work / "uname").write_text(uname, encoding="utf-8")
            sections.append((".uname", work / "uname"))
        joined = work / "initrd"
        with joined.open("wb") as stream:
            for initrd in initrds:
                stream.write(initrd.read_bytes())
        sections.append((".initrd", joined))
        sections.append((".linux", kernel))
        arguments = ["objcopy"]
        for name, path in sections:
            address = (address + align - 1) // align * align
            arguments += ["--add-section", f"{name}={path}", "--change-section-vma", f"{name}={address:#x}"]
            flags = "code,readonly" if name == ".linux" else "data,readonly"
            arguments += ["--set-section-flags", f"{name}={flags}"]
            address += path.stat().st_size
        output.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(arguments + [str(stub), str(output)], check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stub", type=Path, required=True)
    parser.add_argument("--kernel", type=Path, required=True)
    parser.add_argument("--initrd", type=Path, action="append", default=[], required=True)
    parser.add_argument("--cmdline", required=True)
    parser.add_argument("--os-release", type=Path)
    parser.add_argument("--uname")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    assemble(args.stub, args.kernel, args.initrd, args.cmdline, args.os_release, args.uname, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
