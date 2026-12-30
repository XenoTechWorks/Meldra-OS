#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Drive the graphical installer through its seven steps, then boot the installed disk and log in.

    install_gui_smoke.py [--iso build/meldra-gnome.iso] [--secure-boot] [--keep-disk]

The installer runs in the live GNOME session as the live user, so polkit sees it as part of the active local
session. Its widgets are found through the accessibility bus by role and name (tools/atspi_driver.py, copied into
the VM), the way a screen reader finds them: Welcome, Keyboard (German), Time zone (New York), Disk (erase the
only disk), Account (a mismatched password must be refused before any disk is touched), Summary (Install stays
disabled until the erase is acknowledged), Installing. The installed disk then boots through UEFI, with
--secure-boot under Secure Boot (Microsoft's keys, and Meldra's in shim's MOK list) through Meldra's signed
unified kernel image, and the new account logs in.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import shlex
from pathlib import Path
import subprocess
import sys
import time
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parent))
import meldra_vm  # noqa: E402
from gnome_smoke import distinct_colours  # noqa: E402

VM = [sys.executable, "tools/meldra_vm.py"]
DISK = Path("build/vm/install-gui-smoke.img")
# Letters (no y or z) and digits only: the installed system uses the German layout the test chooses, and QEMU sends
# US key positions, so a "-" would arrive as "ß".
PASSWORD = "Meldra4Gui7test"
REPORTS = Path("build/reports")


def vm(*arguments: str, check: bool = True) -> str:
    result = subprocess.run([*VM, *arguments], capture_output=True, text=True)
    if check and result.returncode:
        raise RuntimeError(result.stderr.strip() or f"meldra_vm {' '.join(arguments)} failed")
    return result.stdout.strip()


def wait_for_live(timeout: float = 180) -> None:
    # Say nothing on the serial port until GRUB's menu (3 s) has booted Linux: the firmware feeds serial input to
    # GRUB, and a probe typed into it would edit the boot entry.
    time.sleep(20)
    deadline = time.time() + timeout
    shell_ready = False
    while time.time() < deadline:
        if not shell_ready:
            probe = vm(
                "serial",
                "test -b /dev/vda && "
                "grep -q 'GNOME Shell started at' /home/meldra/.local/state/meldra/session.log 2>/dev/null && "
                "echo LIVE-\"\"READY",
                "--timeout", "3", check=False,
            )
            shell_ready = "LIVE-READY" in probe
        if shell_ready:
            frame = screenshot("install-gui-live-ready")
            # Shell writes its start marker before the first complete desktop
            # frame on slow TCG runners. Wait for the real wallpaper, not the
            # nearly-black initialization Overview.
            if frame.stat().st_size > 100_000 and distinct_colours(frame) > 100:
                return
        time.sleep(3)
    raise RuntimeError("live GNOME session did not become ready")


def screenshot(name: str) -> Path:
    return Path(vm("screenshot", name))


def changed_fraction(first: Path, second: Path) -> float:
    """How much of the screen differs between two screenshots (sampled every 8 pixels): a clock tick is ~0."""
    (width, height, a), (_, _, b) = png_pixels(first), png_pixels(second)
    stride = width * 3 + 1
    changed = samples = 0
    for y in range(0, height, 8):
        for x in range(0, width, 8):
            offset = y * stride + 1 + x * 3
            samples += 1
            changed += sum(abs(p - q) for p, q in zip(a[offset:offset + 3], b[offset:offset + 3])) > 48
    return changed / samples if samples else 0.0


def png_pixels(png: Path) -> tuple[int, int, bytes]:
    """The width, height and filtered RGB rows of a screenshot from meldra_vm (8-bit RGB, filter 0 rows)."""
    data = png.read_bytes()
    position, idat, width, height = 8, b"", 0, 0
    while position < len(data):
        length = int.from_bytes(data[position:position + 4], "big")
        kind = data[position + 4:position + 8]
        body = data[position + 8:position + 8 + length]
        if kind == b"IHDR":
            width = int.from_bytes(body[:4], "big")
            height = int.from_bytes(body[4:8], "big")
        elif kind == b"IDAT":
            idat += body
        position += 12 + length
    return width, height, zlib.decompress(idat)


def installer_window_drawn(png: Path) -> bool:
    """Recognize the large neutral GTK window, not merely the colourful desktop."""
    data = png.read_bytes()
    position, idat, width, height = 8, b"", 0, 0
    while position < len(data):
        length = int.from_bytes(data[position:position + 4], "big")
        kind = data[position + 4:position + 8]
        body = data[position + 8:position + 8 + length]
        if kind == b"IHDR":
            width = int.from_bytes(body[:4], "big")
            height = int.from_bytes(body[4:8], "big")
        elif kind == b"IDAT":
            idat += body
        position += 12 + length
    raw = zlib.decompress(idat)
    stride = width * 3 + 1
    neutral = samples = 0
    for y in range(max(80, height // 8), min(height - 60, height * 7 // 8), 16):
        for x in range(width // 4, width * 3 // 4, 16):
            offset = y * stride + 1 + x * 3
            red, green, blue = raw[offset:offset + 3]
            samples += 1
            neutral += min(red, green, blue) > 200 and max(red, green, blue) - min(red, green, blue) < 14
    return samples > 0 and neutral / samples > 0.35


DRIVER = "/tmp/atspi_driver.py"
# Run a command as the live user inside the GNOME session's environment (its Wayland display, D-Bus and
# accessibility bus), the way tools/orca_smoke.py does: the image has no setpriv.
from orca_smoke import AS_USER as _AS_USER  # noqa: E402


def as_user(command: str) -> str:
    return _AS_USER + "as_user " + shlex.quote(command)


def prepare_shell() -> None:
    """The live serial shell starts with no PATH and wraps at 80 columns; a wrapped echo of the command would let
    its own text match the result markers, so the markers are also written split by quotes."""
    vm("serial", "export PATH=/usr/bin:/usr/sbin:/bin; stty cols 1000")


def copy_driver() -> None:
    """Put tools/atspi_driver.py in the guest in short base64 lines (long serial lines get mangled)."""
    data = base64.b64encode(Path("tools/atspi_driver.py").read_bytes()).decode()
    vm("serial", f": > {DRIVER}.b64")
    for index in range(0, len(data), 200):
        vm("serial", f"printf %s {data[index:index + 200]} >> {DRIVER}.b64")
    vm("serial", f"base64 -d {DRIVER}.b64 > {DRIVER} && chmod 644 {DRIVER} && echo DRIVER-\"\"READY", "--timeout", "5")


def ui(*arguments: str) -> str:
    """tools/atspi_driver.py in the guest, against the installer window."""
    command = " ".join(shlex.quote(argument) for argument in ("python3", DRIVER, "meldra-installer-gui", *arguments))
    return vm("serial", as_user(command), "--timeout", "15", check=False)


def step(evidence: list[str], what: str, *arguments: str, pause: float = 1.5) -> bool:
    result = ui(*arguments)
    time.sleep(pause)
    ok = "OK" in result.split()
    if not ok:
        evidence.append(f"{what}: failed ({result.strip()[-200:]})")
    return ok


def on_page(heading: str) -> bool:
    return heading in ui("text")


def no_partitions() -> bool:
    return "NO-PARTITIONS" in vm("serial", "test ! -b /dev/vda1 && echo NO-\"\"PARTITIONS", "--timeout", "5", check=False)


def launch_from_gnome() -> None:
    screenshot("install-gui-desktop-ready")
    meldra_vm.monitor("sendkey esc")
    time.sleep(1)
    # Start it the way a person does, from the Activities overview's search, so GNOME Shell launches it inside the
    # logged-in session: polkit only lets the active local session's installer run (a program started from the
    # serial shell, even as the live user, is outside it and is refused).
    meldra_vm.monitor("sendkey meta_l")
    time.sleep(3)
    meldra_vm.type_text("install meldra")
    time.sleep(3)
    meldra_vm.monitor("sendkey ret")
    time.sleep(2)
    deadline = time.time() + 30
    while time.time() < deadline:
        if "GUI-RUNNING" in vm(
            "serial", "pidof meldra-installer-gui >/dev/null && echo GUI-\"\"RUNNING", check=False
        ):
            # Give GTK and Mutter time to map the first window on slower TCG runners.
            time.sleep(8)
            # GNOME can leave keyboard-launched applications behind the Overview
            # until it finishes the transition. Escape exposes the application.
            meldra_vm.monitor("sendkey esc")
            time.sleep(3)
            # GitHub's nested VM has no KVM; under TCG, GTK's first software-
            # rendered frame can take well over a minute after the process is up.
            window_deadline = time.time() + 240
            while time.time() < window_deadline:
                running = "GUI-RUNNING" in vm(
                    "serial", "pidof meldra-installer-gui >/dev/null && echo GUI-\"\"RUNNING", check=False
                )
                frame = screenshot("install-gui-window-ready")
                if running and installer_window_drawn(frame):
                    return
                if not running:
                    raise RuntimeError("Install Meldra exited before its window appeared")
                meldra_vm.monitor("sendkey esc")
                time.sleep(3)
            diagnostics = vm(
                "serial",
                "pid=$(pidof meldra-installer-gui | awk '{print $1}'); "
                "test -n \"$pid\" && sed -n '1,25p' /proc/$pid/status; "
                "cat /tmp/meldra-installer-gui.log 2>/dev/null; "
                "tail -n 80 /home/meldra/.local/state/meldra/session.log 2>/dev/null",
                "--timeout", "10", check=False,
            )
            raise RuntimeError("Install Meldra process started but its window did not appear:\n" + diagnostics)
        time.sleep(2)
    raise RuntimeError("Install Meldra did not launch in the GNOME session")


def drive_installer(evidence: list[str]) -> bool:
    prepare_shell()
    copy_driver()
    launch_from_gnome()
    welcome = screenshot("install-gui-welcome")
    evidence.append(f"installer launched in the GNOME session: True ({welcome})")
    if not step(evidence, "Welcome: Continue", "click", "Continue"):
        return False
    # Keyboard: German, then Time zone: New York.
    if not (step(evidence, "Keyboard: German", "pick", "German") and on_page("Layout: German")):
        return False
    screenshot("install-gui-keyboard")
    if not (step(evidence, "Keyboard: Continue", "click", "Continue") and
            step(evidence, "Time zone: New York", "pick", "New York")):
        return False
    screenshot("install-gui-timezone")
    if not (step(evidence, "Time zone: Continue", "click", "Continue") and
            step(evidence, "Disk: Continue", "click", "Continue", pause=2)):
        return False
    # Account, with mismatched passwords first: they must be refused before any disk is touched.
    for name, value in (("Full name", "Gui Tester"), ("User name", "tester"), ("Password", PASSWORD),
                        ("Password again", "not-the-same"), ("Computer name", "guibox")):
        if not step(evidence, f"Account: {name}", "set", name, value, pause=0.5):
            return False
    step(evidence, "Account: Continue (mismatch)", "click", "Continue", pause=2)
    validation = screenshot("install-gui-password-validation")
    mismatch_rejected = on_page("The passwords do not match.") and no_partitions()
    evidence.append(f"mismatched passwords refused before disk changes: {mismatch_rejected} ({validation})")
    if not (mismatch_rejected and step(evidence, "Account: matching password", "set", "Password again", PASSWORD)
            and step(evidence, "Account: Continue", "click", "Continue", pause=2)):
        return False
    # Summary: installing stays impossible until the erase is acknowledged.
    confirmation = screenshot("install-gui-summary")
    summary = ui("text")
    choices = all(text in summary for text in ("guibox", "tester", "New_York"))
    evidence.append(f"summary lists the choices (guibox, tester, America/New_York): {choices} ({confirmation})")
    gated = ui("state", "Erase disk and install").startswith("INSENSITIVE")
    ui("click", "Erase disk and install")   # refused: the button is disabled
    time.sleep(2)
    erase_guard = gated and no_partitions()
    evidence.append(f"erase acknowledgement gates installation: {erase_guard}")
    # GTK 4 gives check buttons no accessibility action, so tick it as a keyboard user would: Alt+I.
    meldra_vm.monitor("sendkey alt-i")
    time.sleep(1.5)
    acknowledged = "CHECKED" in ui("state", "I understand that everything on this disk will be erased").split()
    evidence.append(f"Alt+I ticks the erase acknowledgement: {acknowledged}")
    if not (choices and erase_guard and acknowledged and
            step(evidence, "Summary: Erase disk and install", "click", "Erase disk and install")):
        return False
    progress = screenshot("install-gui-progress")

    deadline = time.time() + 900
    installed = False
    while time.time() < deadline:
        probe = vm(
            "serial",
            "if [ -b /dev/vda2 ] && ! pgrep -f '^/usr/sbin/meldra-install ' >/dev/null; then "
            "mkdir -p /tmp/gui-installed; mount -o ro /dev/vda2 /tmp/gui-installed 2>/dev/null || true; "
            "test \"$(cat /tmp/gui-installed/etc/hostname 2>/dev/null)\" = guibox && "
            "grep -q '^tester:' /tmp/gui-installed/etc/passwd && "
            "test \"$(cat /tmp/gui-installed/etc/timezone 2>/dev/null)\" = America/New_York && "
            "grep -qx 'KEYMAP=de' /tmp/gui-installed/etc/vconsole.conf && "
            "grep -qx 'XKB_DEFAULT_LAYOUT DEFAULT=de' /tmp/gui-installed/etc/meldra/session-env.conf && "
            "echo GUI-\"\"INSTALLED; "
            "umount /tmp/gui-installed 2>/dev/null || true; fi",
            "--timeout", "10", check=False,
        )
        if "GUI-INSTALLED" in probe:
            installed = True
            break
        time.sleep(5)
    time.sleep(2)
    done = screenshot("install-gui-done")
    evidence.append("the installer wrote the chosen account, computer name, keyboard and time zone: "
                    f"{installed}")
    images = vm("serial", "mkdir -p /tmp/gui-esp; mount -o ro /dev/vda1 /tmp/gui-esp && "
                "ls /tmp/gui-esp/EFI/Meldra/; grep -c chainloader /tmp/gui-esp/EFI/Meldra/grub.cfg; "
                "umount /tmp/gui-esp", "--timeout", "10", check=False)
    unified = "meldra-uki.efi" in images and "meldra-uki-recovery.efi" in images
    evidence.append(f"signed unified kernel images on the EFI partition, chainloaded by the menu: {unified}")
    evidence.append(f"installer progress and completion frames: {progress}, {done}")
    return installed and unified and progress.read_bytes() != done.read_bytes()


def verify_installed_boot(evidence: list[str], secure_boot: bool) -> bool:
    vm("stop", check=False)
    (meldra_vm.STATE / "uefi-vars.fd").unlink(missing_ok=True)
    vm("start", "--disk", str(DISK), "--boot-disk",
       *(["--secure-boot", "--trust-meldra"] if secure_boot else ["--uefi"]))
    time.sleep(90)
    greeter = screenshot("install-gui-greeter")
    greeter_drawn = distinct_colours(greeter) > 8
    meldra_vm.type_text("wrong-password\n")
    time.sleep(8)
    rejected = screenshot("install-gui-login-rejected")
    meldra_vm.type_text(PASSWORD + "\n")
    time.sleep(50)
    desktop = screenshot("install-gui-desktop")
    # The desktop replaces the login screen: most of the screen changes (the clock ticking alone does not count).
    logged_in = changed_fraction(rejected, desktop) > 0.3 and distinct_colours(desktop) > 8
    how = "under Secure Boot" if secure_boot else "through UEFI"
    evidence.append(f"installed disk booted {how} to the login screen: {greeter_drawn} ({greeter})")
    evidence.append(f"a wrong password stayed at the login screen: {rejected}")
    evidence.append(f"GUI-created account logged into GNOME: {logged_in} ({desktop})")
    return greeter_drawn and logged_in


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iso", default="build/meldra-gnome.iso", help="the GNOME live ISO (make gnome-iso)")
    parser.add_argument("--keep-disk", action="store_true", help="keep the installed disk image for debugging")
    parser.add_argument("--secure-boot", action="store_true",
                        help="boot the installed disk with Secure Boot enforcing (Meldra's key in the MOK list)")
    args = parser.parse_args()
    REPORTS.mkdir(parents=True, exist_ok=True)
    for stale in ("install-gui-smoke.ok", "install-gui-smoke.failed"):
        (REPORTS / stale).unlink(missing_ok=True)
    evidence = [f"date: {datetime.datetime.now().isoformat(timespec='seconds')}", f"iso: {args.iso}"]
    passed = False
    try:
        DISK.unlink(missing_ok=True)
        (meldra_vm.STATE / "uefi-vars.fd").unlink(missing_ok=True)
        vm("start", "--uefi", "--iso", args.iso, "--disk", str(DISK), "--disk-size", "16")
        wait_for_live()
        passed = drive_installer(evidence)
        if passed:
            passed = verify_installed_boot(evidence, args.secure_boot)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        evidence.append(f"error: {error}")
        passed = False
    finally:
        vm("stop", check=False)
        if not args.keep_disk:
            DISK.unlink(missing_ok=True)
    report = REPORTS / ("install-gui-smoke.ok" if passed else "install-gui-smoke.failed")
    report.write_text("\n".join(evidence) + "\n", encoding="utf-8")
    print("\n".join(evidence))
    print(f"{'PASS' if passed else 'FAIL'}: {report}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
