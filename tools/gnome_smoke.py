#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Boot a desktop image once and check that its shell starts, draws, and reacts to the mouse and the keyboard.

    gnome_smoke.py [--desktop gnome|budgie|cosmic] [--initrd build/meldra-<desktop>-initramfs.cpio.gz] [--timeout 240]

Steps: start one VM, wait until the desktop's shell is up (GNOME: "GNOME Shell started" in the session log; Budgie:
budgie-panel and labwc-bridge running; COSMIC: cosmic-panel and cosmic-bg running), screenshot, click something that
opens (GNOME: the app grid; Budgie: the app menu; COSMIC: the dock's App Library), screenshot, press a key (GNOME:
Super, leaving the Overview; the others: Escape, closing what the click opened), screenshot, stop the VM. Passes only
if the shell started, the network is up, the first frame is not a single flat colour, and each step changed the frame.
Writes build/reports/<desktop>-smoke.ok (or .failed) with the evidence. Screenshots land in build/screenshots/<date>/.
"""

from __future__ import annotations

import argparse
import datetime
from pathlib import Path
import subprocess
import sys
import time
import zlib

VM = [sys.executable, "tools/meldra_vm.py"]
REPORTS = Path("build/reports")

# Per desktop: a shell command that prints a positive number once the shell is up, clicks (x, y on the 1280x800
# screen) that open something, and the key that changes the frame afterwards.
DESKTOPS = {
    "gnome": {
        "ready": "cat /home/*/.local/state/meldra/session.log 2>/dev/null | grep -c 'GNOME Shell started at'",
        # The app-grid button at the bottom of the Overview.
        "clicks": ((640, 738),),
        "key": "meta_l",
    },
    "budgie": {
        "ready": "pgrep -x budgie-panel >/dev/null && pgrep -f labwc-bridge >/dev/null && echo 1",
        # The first click after login only focuses the desktop; the second opens the app menu.
        "clicks": ((640, 300), (17, 782)),
        "key": "esc",
    },
    "cosmic": {
        "ready": "pgrep -x cosmic-panel >/dev/null && pgrep -x cosmic-bg >/dev/null && echo 1",
        # The dock's App Library button.
        "clicks": ((575, 764),),
        "key": "esc",
        # The live system unpacks into RAM: COSMIC's 2.1 GB image does not fit whole in 4 GB (files at the end of
        # the archive, bash among them, are dropped and the session cannot start).
        "memory": 6144,
    },
}


def vm(*arguments: str, check: bool = True) -> str:
    result = subprocess.run([*VM, *arguments], capture_output=True, text=True)
    if check and result.returncode:
        raise RuntimeError(result.stderr.strip() or f"meldra_vm {' '.join(arguments)} failed")
    return result.stdout.strip()


def monitor_call(command: str) -> None:
    subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0,'tools'); import meldra_vm; "
                    f"meldra_vm.monitor({command!r}, wait=0.5)"], check=True)


def distinct_colours(png: Path) -> int:
    """Count distinct RGB values in a PNG written by meldra_vm (8-bit RGB, filter byte 0 on every row)."""
    data = png.read_bytes()
    position, idat, width = 8, b"", 0
    while position < len(data):
        length = int.from_bytes(data[position:position + 4], "big")
        kind = data[position + 4:position + 8]
        body = data[position + 8:position + 8 + length]
        if kind == b"IHDR":
            width = int.from_bytes(body[:4], "big")
        elif kind == b"IDAT":
            idat += body
        position += 12 + length
    raw = zlib.decompress(idat)
    stride = width * 3 + 1
    colours = set()
    for row in range(0, len(raw), stride * 8):          # every 8th row is plenty for this check
        line = raw[row + 1:row + stride]
        for x in range(0, len(line) - 2, 3 * 8):
            colours.add(line[x:x + 3])
    return len(colours)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--desktop", choices=sorted(DESKTOPS), default="gnome")
    parser.add_argument("--initrd", help="default: build/meldra-<desktop>-initramfs.cpio.gz")
    parser.add_argument("--timeout", type=float, default=240)
    args = parser.parse_args()
    desktop = DESKTOPS[args.desktop]
    args.initrd = args.initrd or f"build/meldra-{args.desktop}-initramfs.cpio.gz"
    REPORTS.mkdir(parents=True, exist_ok=True)
    for stale in (f"{args.desktop}-smoke.ok", f"{args.desktop}-smoke.failed"):
        (REPORTS / stale).unlink(missing_ok=True)
    evidence: list[str] = [f"date: {datetime.datetime.now().isoformat(timespec='seconds')}",
                           f"desktop: {args.desktop}", f"initrd: {args.initrd}"]
    passed = False
    try:
        evidence.append(vm("start", "--initrd", args.initrd, "--memory", str(desktop.get("memory", 4096))))
        deadline = time.time() + args.timeout
        started = False
        while time.time() < deadline:
            # The session writes its messages to ~/.local/state/meldra/session.log; read it over the serial shell.
            probe = vm("serial", desktop["ready"], check=False)
            if any(line.strip().isdigit() and int(line.strip()) > 0 for line in probe.splitlines()):
                started = True
                break
            time.sleep(3)
        evidence.append(f"shell started: {started}")
        if started:
            time.sleep(12)  # let the first frames settle (software rendering is slow)
            first = Path(vm("screenshot", "smoke-started"))
            colours = distinct_colours(first)
            vm("serial", "true")
            # Network: the DHCP service must have configured an address and a default route (offline-safe: QEMU's
            # user network answers DHCP itself, no internet needed).
            routes = vm("serial", "ip -4 route show default; ip -4 -o addr show scope global")
            networked = "default via" in routes and "inet " in routes
            # Mouse: the tablet is absolute (0..32767 on each axis).
            for x, y in desktop["clicks"]:
                subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0,'tools'); import meldra_vm; "
                                f"meldra_vm.click({x}, {y})"], check=True)
                time.sleep(2)
            time.sleep(6)
            clicked = Path(vm("screenshot", "smoke-after-click"))
            mouse_worked = first.read_bytes() != clicked.read_bytes()
            monitor_call(f"sendkey {desktop['key']}")
            time.sleep(4)
            second = Path(vm("screenshot", "smoke-after-super"))
            changed = clicked.read_bytes() != second.read_bytes()
            evidence.append(f"network (DHCP address and default route): {networked}")
            evidence += [f"first frame: {first} ({colours} distinct colours sampled)",
                         f"after mouse click: {clicked} (frame changed: {mouse_worked})",
                         f"after {desktop['key']}: {second} (frame changed: {changed})"]
            passed = colours > 8 and changed and mouse_worked and networked
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        evidence.append(f"error: {error}")
    finally:
        log_tail = vm("log", "60", check=False)
        vm("stop", check=False)
    report = REPORTS / (f"{args.desktop}-smoke.ok" if passed else f"{args.desktop}-smoke.failed")
    report.write_text("\n".join(evidence) + "\n\n--- console (last lines) ---\n" + log_tail + "\n")
    print("\n".join(evidence))
    print(f"{'PASS' if passed else 'FAIL'}: {report}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
