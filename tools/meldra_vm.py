#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Drive one Meldra QEMU virtual machine: start, screenshot, serial, log, stop.

    meldra_vm.py start [--initrd build/meldra-gnome-initramfs.cpio.gz] [--memory 4096]
    meldra_vm.py screenshot NAME            # build/screenshots/<date>/NN-NAME.png
    meldra_vm.py serial "ps; ls /run"       # run a command in the root shell on ttyS0
    meldra_vm.py log [LINES]                # the console (serial) log so far
    meldra_vm.py status | stop

Only one VM runs at a time: `start` refuses while any qemu-system process exists. The VM is headless
(`-display none`); screenshots come from QEMU's `screendump`, so they show exactly what the guest draws.
QEMU runs on the host (the editor may be sandboxed), so it is launched through flatpak-spawn when present.
"""

from __future__ import annotations

import argparse
import datetime
import os
from pathlib import Path
import shlex
import shutil
import socket
import struct
import subprocess
import sys
import time
import zlib

STATE = Path("build/vm")
MONITOR = STATE / "monitor.sock"
QMP = STATE / "qmp.sock"
SERIAL = STATE / "serial.sock"
LOG = STATE / "serial.log"
QEMU_LOG = STATE / "qemu.log"
PIDFILE = STATE / "qemu.pid"
# UEFI firmware on the host, where QEMU runs: (code, variable-store template). QEMU's own copies first, then the
# edk2-ovmf package's 4 MiB pair (Arch). The two files of a pair must match in size.
UEFI_FIRMWARE = (
    ("/usr/share/qemu/edk2-x86_64-code.fd", "/usr/share/qemu/edk2-i386-vars.fd"),
    ("/usr/share/edk2/x64/OVMF_CODE.4m.fd", "/usr/share/edk2/x64/OVMF_VARS.4m.fd"),
)
UEFI_VARS = STATE / "uefi-vars.fd"
# Secure Boot: edk2 built with SMM and Secure Boot, and a variable store with Microsoft's keys enrolled (as on a
# PC sold with Windows), made once with virt-firmware (pip install virt-firmware into build/host-tools).
SECURE_CODE = ("/usr/share/qemu/edk2-x86_64-secure-code.fd", "/usr/share/edk2/x64/OVMF_CODE.secboot.4m.fd")
VIRT_FW_VARS = Path("build/host-tools/virt-firmware/bin/virt-fw-vars")


def on_host(command: str, check: bool = False) -> subprocess.CompletedProcess:
    argv = ["flatpak-spawn", "--host", "sh", "-c", command] if shutil.which("flatpak-spawn") else ["sh", "-c", command]
    return subprocess.run(argv, capture_output=True, text=True, check=check)


def uefi_firmware() -> tuple[str, str]:
    for code, variables in UEFI_FIRMWARE:
        if on_host(f"test -f {shlex.quote(code)} && test -f {shlex.quote(variables)}").returncode == 0:
            return code, variables
    raise RuntimeError("no UEFI firmware found (install QEMU's edk2 firmware or edk2-ovmf)")


def qemu_running() -> bool:
    return on_host("pgrep -f '^qemu-system-x86_64' >/dev/null 2>&1").returncode == 0


def monitor(command: str, wait: float = 0.5) -> str:
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(5)
        sock.connect(str(MONITOR))
        time.sleep(0.2)
        sock.recv(65536)  # greeting
        sock.sendall(command.encode() + b"\n")
        time.sleep(wait)
        sock.settimeout(1)
        try:
            return sock.recv(65536).decode(errors="replace")
        except socket.timeout:
            return ""


def qmp(command: str, **arguments) -> dict:
    """Send one QMP command (e.g. input-send-event, which reaches virtio input devices that HMP's mouse_* cannot)."""
    import json
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(5)
        sock.connect(str(QMP))
        reader = sock.makefile("rw")
        reader.readline()  # greeting
        for message in ({"execute": "qmp_capabilities"}, {"execute": command, "arguments": arguments}):
            reader.write(json.dumps(message) + "\n")
            reader.flush()
            reply = json.loads(reader.readline())
        return reply


def click(x: int, y: int, width: int = 1280, height: int = 800) -> None:
    """Move the absolute pointer to pixel (x, y) and left-click."""
    def axis(name: str, value: int) -> dict:
        return {"type": "abs", "data": {"axis": name, "value": value * 32767 // (width if name == "x" else height)}}
    qmp("input-send-event", events=[axis("x", x), axis("y", y)])
    time.sleep(0.5)
    for down in (True, False):
        qmp("input-send-event", events=[{"type": "btn", "data": {"button": "left", "down": down}}])
        time.sleep(0.2)


# QEMU key names for characters that are not plain lower-case letters or digits (US layout).
KEYS = {" ": "spc", "-": "minus", "_": "shift-minus", "=": "equal", "+": "shift-equal", "/": "slash",
        "?": "shift-slash", ".": "dot", ">": "shift-dot", ",": "comma", "<": "shift-comma", ";": "semicolon",
        ":": "shift-semicolon", "'": "apostrophe", '"': "shift-apostrophe", "\\": "backslash",
        "|": "shift-backslash", "~": "shift-grave_accent", "`": "grave_accent", "!": "shift-1", "@": "shift-2",
        "#": "shift-3", "$": "shift-4", "%": "shift-5", "^": "shift-6", "&": "shift-7", "*": "shift-8",
        "(": "shift-9", ")": "shift-0", "[": "bracket_left", "]": "bracket_right", "{": "shift-bracket_left",
        "}": "shift-bracket_right", "\n": "ret"}


def type_text(text: str, delay: float = 0.1) -> None:
    """Type text into the guest through the monitor ("\n" presses Enter)."""
    for character in text:
        key = KEYS.get(character) or (f"shift-{character.lower()}" if character.isupper() else character)
        monitor(f"sendkey {key}", wait=delay)


def start(args: argparse.Namespace) -> int:
    if own_pid():
        print("a Meldra VM may already be running (build/vm/qemu.pid); stop it first", file=sys.stderr)
        return 1
    if qemu_running():
        if not args.alongside:
            print("a qemu-system process is already running; stop it first (one VM at a time), or pass "
                  "--alongside to start beside it when memory allows", file=sys.stderr)
            return 1
        # Another project's VM is running: start only if this one still leaves 6 GiB for the rest of the PC
        # (its only swap is zram, so running out of memory freezes it instead of slowing it down).
        available = next(int(line.split()[1]) // 1024 for line in open("/proc/meminfo")
                         if line.startswith("MemAvailable:"))
        if available - args.memory < 6144:
            print(f"not enough memory beside the other VM: {available} MB available, {args.memory} MB wanted, "
                  "6144 MB to keep free", file=sys.stderr)
            return 1
    if args.boot_disk:
        args.uefi = True
        if not args.disk:
            print("--boot-disk needs --disk", file=sys.stderr)
            return 1
    if args.disk and not Path(args.disk).exists():
        disk = Path(args.disk)
        disk.parent.mkdir(parents=True, exist_ok=True)
        with disk.open("wb") as image:
            image.truncate(args.disk_size * 1024 ** 3)   # sparse: only written blocks use space
        print(f"created {args.disk} ({args.disk_size} GiB, sparse)")
    if args.secure_boot:
        args.uefi = True
    if args.uefi:
        STATE.mkdir(parents=True, exist_ok=True)
        uefi_code, uefi_vars_template = uefi_firmware()
        if args.secure_boot:
            uefi_code = next((c for c in SECURE_CODE if on_host(f"test -f {shlex.quote(c)}").returncode == 0), "")
            if not uefi_code or not VIRT_FW_VARS.is_file():
                print("--secure-boot needs edk2's Secure Boot firmware and virt-firmware in "
                      "build/host-tools/virt-firmware", file=sys.stderr)
                return 1
        if not UEFI_VARS.exists():
            if args.secure_boot:
                # Microsoft's KEK and db (Windows and third-party UEFI CAs, 2011 and 2023), Secure Boot enforcing.
                # --trust-meldra: Meldra's key already in shim's MOK list, as after enrolling it in MokManager.
                trust = (["--add-mok", "8a3b5a1e-6c2d-4c8f-9a51-6d656c647261", "keys/meldra-secureboot.crt"]
                         if args.trust_meldra else [])
                subprocess.run([str(VIRT_FW_VARS), "--input", uefi_vars_template, "--output", str(UEFI_VARS),
                                "--enroll-microsoft", "--microsoft-db", "all", "--microsoft-kek", "all",
                                "--secure-boot", *trust], check=True, capture_output=True)
            else:
                # A fresh copy of the variable-store template (QEMU's i386 one serves x86_64 too).
                on_host(f"cp {shlex.quote(uefi_vars_template)} {shlex.quote(str(UEFI_VARS.resolve()))}", check=True)
    needed_files = ((Path(args.iso),) if args.iso else () if args.boot_disk else
                    (Path(args.kernel),) if args.no_initrd else (Path(args.kernel), Path(args.initrd)))
    for needed in needed_files:
        if not needed.is_file():
            print(f"missing {needed}", file=sys.stderr)
            return 1
    STATE.mkdir(parents=True, exist_ok=True)
    for stale in (MONITOR, QMP, SERIAL, PIDFILE):
        stale.unlink(missing_ok=True)
    LOG.write_text("")
    QEMU_LOG.write_text("")
    cwd = Path.cwd()
    qemu = [
        "qemu-system-x86_64", "-machine", "q35,accel=kvm:tcg" + (",smm=on" if args.secure_boot else ""),
        *(["-global", "driver=cfi.pflash01,property=secure,value=on"] if args.secure_boot else []),
        "-cpu", "max",
        "-m", str(args.memory), "-smp", str(args.cpus),
        *(["-cdrom", args.iso, "-boot", "d"] if args.iso else
          [] if args.boot_disk else
          ["-kernel", args.kernel, *([] if args.no_initrd else ["-initrd", args.initrd]), "-append", args.append]),
        *(["-drive", f"file={args.disk},format=raw,if=virtio,cache=unsafe"] if args.disk else []),
        *(["-drive", f"if=pflash,format=raw,readonly=on,file={uefi_code}",
           "-drive", f"if=pflash,format=raw,file={UEFI_VARS}"] if args.uefi else []),
        "-nic", "user,model=virtio-net-pci", "-device", "virtio-vga-gl" if args.gl else args.vga, "-device", "virtio-keyboard-pci", "-device", "virtio-tablet-pci",
        # virgl needs a GL-capable display: egl-headless when no window is wanted, or gtk with gl=on.
        "-display", (("egl-headless" if args.display == "none" else f"{args.display},gl=on") if args.gl
                     else args.display),
        *(["-audiodev", f"wav,id=snd0,path={args.audio_wav}", "-device", "intel-hda",
           "-device", "hda-duplex,audiodev=snd0"] if args.audio_wav else []),
        "-monitor", f"unix:{MONITOR},server=on,wait=off",
        "-qmp", f"unix:{QMP},server=on,wait=off",
        "-chardev", f"socket,id=serial0,path={SERIAL},server=on,wait=off,logfile={LOG}",
        "-serial", "chardev:serial0",
        # Keep device/guest errors after a daemonized run; this is especially
        # useful for diagnosing virtio-gpu/virgl failures after the first frame.
        "-d", "guest_errors", "-D", str(QEMU_LOG.resolve()),
        "-no-reboot", "-pidfile", str(PIDFILE),
    ]
    command = f"cd {shlex.quote(str(cwd))} && nice -n 10 " + " ".join(shlex.quote(a) for a in qemu)
    if args.display == "none":
        result = on_host(command + " -daemonize")
    else:
        # A windowed QEMU cannot daemonize (the GUI toolkit starts after the fork); background it instead.
        result = on_host(f"setsid nohup sh -c {shlex.quote(command)} >/dev/null 2>&1 &")
    if result.returncode:
        print(result.stderr.strip() or "qemu failed to start", file=sys.stderr)
        return 1
    for _ in range(50):
        if MONITOR.exists():
            break
        time.sleep(0.1)
    booted = args.iso or (args.disk if args.boot_disk else args.initrd)
    print(f"started: {args.memory} MB, {args.cpus} CPUs, booting {booted}")
    return 0


def png_from_ppm(ppm: bytes) -> bytes:
    if ppm[:2] != b"P6":
        raise RuntimeError("screendump did not produce a P6 PPM")
    fields, position = [], 2
    while len(fields) < 3:
        while ppm[position:position + 1].isspace():
            position += 1
        end = position
        while not ppm[end:end + 1].isspace():
            end += 1
        fields.append(int(ppm[position:end]))
        position = end
    width, height, _ = fields
    pixels = ppm[position + 1:]
    stride = width * 3
    raw = b"".join(b"\0" + pixels[row * stride:(row + 1) * stride] for row in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def screenshot(args: argparse.Namespace) -> int:
    if not MONITOR.exists():
        print("no VM is running", file=sys.stderr)
        return 1
    ppm_path = STATE / "shot.ppm"
    ppm_path.unlink(missing_ok=True)
    monitor(f"screendump {ppm_path.resolve()}", wait=1.0)
    for _ in range(40):
        if ppm_path.exists() and ppm_path.stat().st_size > 100:
            time.sleep(0.2)
            break
        time.sleep(0.1)
    folder = Path("build/screenshots") / datetime.date.today().isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    number = len(list(folder.glob("*.png"))) + 1
    target = folder / f"{number:02d}-{args.name}.png"
    target.write_bytes(png_from_ppm(ppm_path.read_bytes()))
    print(target)
    return 0


def serial(args: argparse.Namespace) -> int:
    if not SERIAL.exists():
        print("no VM is running", file=sys.stderr)
        return 1
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(2)
        sock.connect(str(SERIAL))
        sock.sendall(b"\n")
        time.sleep(0.3)
        try:
            sock.recv(65536)
        except socket.timeout:
            pass
        marker = f"__done_{int(time.time())}__"
        sock.sendall((args.command + f"; echo {marker}\n").encode())
        output, deadline = b"", time.time() + args.timeout
        while time.time() < deadline and marker.encode() not in output.split(b"echo " + marker.encode())[-1]:
            try:
                data = sock.recv(65536)
            except socket.timeout:
                continue
            if not data:
                break
            output += data
    text = output.decode(errors="replace")
    print(text.split(f"echo {marker}")[-1].replace(marker, "").strip() if f"echo {marker}" in text else text.strip())
    return 0


def log(args: argparse.Namespace) -> int:
    lines = LOG.read_text(errors="replace").splitlines() if LOG.exists() else []
    print("\n".join(lines[-args.lines:]))
    return 0


def own_pid() -> str:
    """This tool's VM, by its pid file and only while that process is still QEMU: other projects may run VMs
    of their own at the same time, and a pid can be reused once its process has ended."""
    pid = PIDFILE.read_text().strip() if PIDFILE.exists() else ""
    if not pid.isdigit():
        return ""
    try:
        command = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")[0]
    except OSError:
        return ""
    return pid if command.endswith(b"qemu-system-x86_64") else ""


def stop(_: argparse.Namespace) -> int:
    if MONITOR.exists():
        try:
            monitor("quit", wait=0.3)
        except OSError:
            pass
    for _ in range(30):
        if not own_pid():
            break
        time.sleep(0.2)
    pid = own_pid()
    if pid:
        on_host(f"kill {pid}")
        time.sleep(1)
    if own_pid():
        print("still running", file=sys.stderr)
        return 1
    PIDFILE.unlink(missing_ok=True)
    print("stopped")
    return 0


def status(_: argparse.Namespace) -> int:
    print("running" if own_pid() else "not running")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("start")
    s.add_argument("--kernel", default="build/bzImage")
    s.add_argument("--initrd", default="build/meldra-gnome-initramfs.cpio.gz")
    s.add_argument("--memory", type=int, default=4096)
    s.add_argument("--alongside", action="store_true",
                   help="start even though another qemu-system runs, if 6 GiB stay free")
    s.add_argument("--cpus", type=int, default=2)
    s.add_argument("--gl", action="store_true", help="3D-accelerated virtio GPU (virgl) for testing Mesa")
    s.add_argument("--vga", default="virtio-vga",
                   help="display device: virtio-vga, qxl-vga (virt-manager's default), VGA (bochs) or cirrus-vga")
    s.add_argument("--audio-wav", help="add an Intel HDA sound card whose output QEMU records to this WAV file")
    s.add_argument("--disk", help="attach this raw disk image as a virtio drive (created, sparse, if missing)")
    s.add_argument("--disk-size", type=int, default=16, help="size in GiB when --disk is created")
    s.add_argument("--uefi", action="store_true", help="boot with UEFI firmware (edk2) instead of BIOS")
    s.add_argument("--secure-boot", action="store_true",
                   help="UEFI with Secure Boot enforcing and Microsoft's keys, like a PC sold with Windows "
                        "(delete build/vm/uefi-vars.fd when switching to or from it)")
    s.add_argument("--trust-meldra", action="store_true",
                   help="with --secure-boot: start with Meldra's key enrolled in shim's MOK list (as after MokManager)")
    s.add_argument("--boot-disk", action="store_true", help="boot the --disk itself through UEFI (no -kernel)")
    s.add_argument("--no-initrd", action="store_true", help="boot -kernel without an initramfs (root from --disk)")
    s.add_argument("--iso", help="boot this ISO from a virtual CD (through its bootloader) instead of -kernel/-initrd")
    s.add_argument("--display", default="none", help="QEMU display backend; 'gtk' opens a window you can use")
    s.add_argument("--append", default="console=ttyS0 rdinit=/init panic=1 loglevel=6")
    s.set_defaults(run=start)
    s = sub.add_parser("screenshot")
    s.add_argument("name")
    s.set_defaults(run=screenshot)
    s = sub.add_parser("serial")
    s.add_argument("command")
    s.add_argument("--timeout", type=float, default=15)
    s.set_defaults(run=serial)
    s = sub.add_parser("log")
    s.add_argument("lines", nargs="?", type=int, default=60)
    s.set_defaults(run=log)
    sub.add_parser("stop").set_defaults(run=stop)
    sub.add_parser("status").set_defaults(run=status)
    args = parser.parse_args()
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
