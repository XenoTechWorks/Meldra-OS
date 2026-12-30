# SPDX-License-Identifier: GPL-2.0-only
"""Meldra's recovery mode: the menu the boot menu's "recovery mode" entry starts instead of the desktop.

Hearth runs this on the first text console (from /etc/meldra/recovery) as root. Root's own password is locked on
installed systems, so it asks for an administrator, a member of the wheel group, and checks their password with
meldra-reauth (PAM, the same check as the lock screen). Then it offers repairs: a root shell, a new password for
someone locked out, rewriting the boot menu, starting the previous kernel, and updating the system.
"""

from __future__ import annotations

import fcntl
import getpass
import os
from pathlib import Path
import subprocess
import sys
import termios
import time

REAUTH = "/usr/libexec/meldra/meldra-reauth"
BOLD, CYAN, GREEN, RED, YELLOW, RESET = "\033[1m", "\033[36m", "\033[32m", "\033[31m", "\033[33m", "\033[0m"


def take_console(device: str) -> None:
    """Make device this process's controlling terminal, so the shell it starts can use Ctrl+C and job control."""
    os.setsid()
    descriptor = os.open(device, os.O_RDWR)
    fcntl.ioctl(descriptor, termios.TIOCSCTTY, 1)
    for target in (0, 1, 2):
        os.dup2(descriptor, target)
    if descriptor > 2:
        os.close(descriptor)
    sys.stdin = open(0, "r", closefd=False)
    sys.stdout = open(1, "w", closefd=False, buffering=1)
    sys.stderr = open(2, "w", closefd=False, buffering=1)
    os.environ.update({"TERM": "linux", "HOME": "/root", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
                       "EDITOR": "nano", "LANG": "C.UTF-8"})
    # Keep kernel messages off this screen (they still reach the kernel log and the serial port), and start clean.
    try:
        Path("/proc/sys/kernel/printk").write_text("1\n", encoding="utf-8")
    except OSError:
        pass
    print("\033[2J\033[H", end="")
    termios.tcflush(0, termios.TCIFLUSH)   # forget keys typed before the menu (at the disk unlock prompt, say)


def heading(text: str) -> None:
    print(f"\n{BOLD}{CYAN}::{RESET} {BOLD}{text}{RESET}")


def administrators() -> list[str]:
    """Members of wheel, in the order /etc/group lists them."""
    for line in Path("/etc/group").read_text(encoding="utf-8").splitlines():
        fields = line.split(":")
        if len(fields) == 4 and fields[0] == "wheel":
            return [name for name in fields[3].split(",") if name]
    return []


def verify(user: str) -> bool:
    """Ask for user's password and check it through meldra-reauth, showing PAM's messages."""
    helper = subprocess.Popen([REAUTH, "password", user], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert helper.stdin and helper.stdout
    for line in helper.stdout:
        kind, _, text = line.rstrip("\n").partition(" ")
        if kind in ("SECRET", "ASK"):
            answer = getpass.getpass(f"{text.strip() or 'Password:'} ") if kind == "SECRET" else input(f"{text} ")
            helper.stdin.write(answer + "\n")
            helper.stdin.flush()
        elif kind == "INFO":
            print(text)
        elif kind == "PROBLEM":
            print(f"{RED}{text}{RESET}")
        elif kind in ("OK", "FAIL"):
            break
    helper.wait()
    return helper.returncode == 0


def sign_in() -> str:
    admins = administrators()
    print(f"\n{BOLD}Meldra OS recovery mode{RESET}\n")
    print("This menu repairs Meldra when it does not start normally. An administrator (a member of the wheel")
    print("group, such as the account made when Meldra was installed) must sign in first.\n")
    if not admins:
        print(f"{YELLOW}No administrator accounts were found in /etc/group; opening a root shell.{RESET}")
        return "root"
    for attempt in range(3):
        name = input(f"Administrator [{admins[0]}]: ").strip() or admins[0]
        if name not in admins:
            print(f"{RED}{name} is not an administrator (not in the wheel group).{RESET}")
            continue
        if verify(name):
            return name
        if attempt < 2:
            print()
    print(f"\n{RED}Three tries failed. Waiting 30 seconds before trying again.{RESET}")
    time.sleep(30)
    raise SystemExit(1)   # Hearth starts the menu again


def run(command: list[str], **options) -> int:
    print(f"{CYAN}$ {' '.join(command)}{RESET}")
    try:
        return subprocess.run(command, **options).returncode
    except FileNotFoundError:
        print(f"{RED}{command[0]} is missing on this system.{RESET}")
        return 127


def root_shell() -> None:
    heading("Root shell")
    print("You are root. The system's disk is mounted at / and can be changed. Type exit to return to the menu.")
    run(["/bin/bash", "--login"] if Path("/bin/bash").exists() else ["/bin/sh", "-l"],
        env={**os.environ, "PS1": r"(recovery) \w # "})


def reset_password() -> None:
    heading("Set a new password")
    users = [line.split(":")[0] for line in Path("/etc/passwd").read_text(encoding="utf-8").splitlines()
             if len(line.split(":")) > 2 and line.split(":")[2].isdigit() and 1000 <= int(line.split(":")[2]) < 60000]
    print("Accounts: " + ", ".join(users))
    name = input("Whose password? ").strip()
    if name not in users:
        print(f"{RED}No account named {name!r}.{RESET}")
        return
    first = getpass.getpass("New password: ")
    if first != getpass.getpass("New password again: "):
        print(f"{RED}The two passwords are different; nothing was changed.{RESET}")
        return
    result = subprocess.run(["chpasswd"], input=f"{name}:{first}\n", text=True)
    print(f"{GREEN}Password changed for {name}.{RESET}" if result.returncode == 0 else
          f"{RED}chpasswd failed; nothing was changed.{RESET}")
    if Path("/etc/meldra/boot.conf").is_file():
        print(f"{YELLOW}If the disk is encrypted, its unlock password is unchanged (it is set separately).{RESET}")


def rewrite_boot_menu() -> None:
    heading("Rewrite the boot menu from /etc/meldra/system.toml")
    run(["/usr/bin/mantle", "apply", "--only", "boot", "--yes"])


def previous_kernel() -> None:
    heading("Start the previous kernel from now on")
    print("The next starts use the kernel from before the last update, until a new kernel is installed or")
    print("`sudo mantle boot-reset` is run.")
    if input("Go ahead? [y/N] ").strip().lower() not in ("y", "yes"):
        return
    code = (
        "import sys; sys.path.insert(0, '/usr/lib/meldra'); from pathlib import Path; from mantle import boot\n"
        "with boot.mounted_esp(Path('/'), None) as esp:\n"
        "    if not any((esp / 'EFI/Meldra' / name).is_file() for name in ('meldra-uki.efi.old', 'vmlinuz.old')):\n"
        "        raise SystemExit('there is no previous kernel')\n"
        "    path = esp / 'EFI/Meldra/grubenv'; values = boot.read_grubenv(path)\n"
        "    values.update(meldra_prefer='previous', meldra_tries=''); boot.write_grubenv(path, values)\n"
        "    print('done: restart to use it')\n")
    run(["/usr/bin/python3", "-c", code])


def start_networking() -> bool:
    if subprocess.run(["ip", "route", "show", "default"], capture_output=True, text=True).stdout.strip():
        return True
    heading("Starting the network")
    Path("/run/dbus").mkdir(parents=True, exist_ok=True)
    subprocess.run(["/usr/bin/dbus-daemon", "--system", "--fork"], stderr=subprocess.DEVNULL)
    subprocess.Popen(["/usr/sbin/NetworkManager", "--no-daemon"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(30):
        time.sleep(1)
        if subprocess.run(["ip", "route", "show", "default"], capture_output=True, text=True).stdout.strip():
            print(f"{GREEN}Connected (wired). For Wi-Fi, use nmcli from the root shell.{RESET}")
            return True
    print(f"{YELLOW}No network yet. Plug in a cable, or connect to Wi-Fi from the root shell:{RESET}")
    print("  nmcli device wifi connect NAME password PASSWORD")
    return False


def update_system() -> None:
    if start_networking():
        heading("Updating the system")
        run(["/usr/bin/kiln", "-Syu"])


CHOICES = (
    ("Open a root shell", root_shell),
    ("Set a new password for an account", reset_password),
    ("Rewrite the boot menu", rewrite_boot_menu),
    ("Start the previous kernel from now on", previous_kernel),
    ("Connect to the network and update the system", update_system),
)


def menu(user: str) -> None:
    while True:
        print(f"\n{BOLD}Meldra OS recovery mode{RESET}  (signed in as {user})\n")
        for number, (label, _) in enumerate(CHOICES, 1):
            print(f"  {BOLD}{number}{RESET}  {label}")
        print(f"  {BOLD}r{RESET}  Restart normally")
        print(f"  {BOLD}p{RESET}  Power off")
        answer = input("\nChoose: ").strip().lower()
        if answer == "r":
            subprocess.run(["sync"])
            subprocess.run(["reboot"])
            time.sleep(60)
        elif answer == "p":
            subprocess.run(["sync"])
            subprocess.run(["poweroff"])
            time.sleep(60)
        elif answer.isdigit() and 1 <= int(answer) <= len(CHOICES):
            try:
                CHOICES[int(answer) - 1][1]()
            except KeyboardInterrupt:
                print()
            except Exception as error:   # keep the menu alive whatever one repair does
                print(f"{RED}That did not work: {error}{RESET}")


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--console":
        take_console(sys.argv[2])
    if os.geteuid() != 0:
        print("meldra-recovery: run by Hearth in recovery mode (as root)", file=sys.stderr)
        return 1
    try:
        user = sign_in()
        menu(user)
    except (EOFError, KeyboardInterrupt):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
