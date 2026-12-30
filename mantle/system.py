# SPDX-License-Identifier: GPL-2.0-only
"""Applying [system], [services] and [updates]: each setting is compared with the system as it is, and only what
differs becomes a Change. `mantle diff` lists the changes; `mantle apply` makes them."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Callable

from .model import SERVICE_FILES, Configuration


@dataclass
class Change:
    name: str                      # the setting, such as "system.hostname"
    old: str                       # what the system has now, for people to read
    new: str                       # what it will have
    apply: Callable[[], None]
    note: str = ""                 # when it takes effect, if not at once


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".mantle-new")
    temporary.write_text(text, encoding="utf-8")
    os.chmod(temporary, mode)
    os.replace(temporary, path)


def running(root: Path) -> bool:
    """Whether root is the system Mantle is running on (so commands may act on it directly)."""
    return root.resolve() == Path("/")


# --- [system] ---

def hostname_changes(root: Path, configuration: Configuration) -> list[Change]:
    wanted = configuration["system.hostname"]
    current = read(root / "etc/hostname")
    if current == wanted:
        return []

    def apply() -> None:
        write(root / "etc/hostname", wanted + "\n")
        write(root / "etc/hosts", f"127.0.0.1 localhost\n127.0.1.1 {wanted}\n::1 localhost\n")
        if running(root):
            subprocess.run(["hostname", wanted], check=False)

    return [Change("system.hostname", current or "(none)", wanted, apply)]


def current_timezone(root: Path) -> str:
    link = root / "etc/localtime"
    if link.is_symlink():
        target = os.readlink(link)
        if "zoneinfo/" in target:
            return target.split("zoneinfo/", 1)[1]
    return read(root / "etc/timezone") or "UTC"


def timezone_changes(root: Path, configuration: Configuration) -> list[Change]:
    wanted = configuration["system.timezone"]
    current = current_timezone(root)
    if current == wanted and read(root / "etc/timezone") == wanted:
        return []
    if not (root / "usr/share/zoneinfo" / wanted).is_file():
        raise ValueError(f'system.timezone: "{wanted}" is not a time zone this system knows '
                         "(they are the files under /usr/share/zoneinfo)")

    def apply() -> None:
        link = root / "etc/localtime"
        temporary = link.with_name("localtime.mantle-new")
        temporary.unlink(missing_ok=True)
        temporary.symlink_to(f"../usr/share/zoneinfo/{wanted}")
        os.replace(temporary, link)
        write(root / "etc/timezone", wanted + "\n")

    return [Change("system.timezone", current, wanted, apply, note="programs already running keep the old one")]


def current_keyboard(root: Path) -> str:
    match = re.search(r"^KEYMAP=(\S+)", read(root / "etc/vconsole.conf"), re.MULTILINE)
    return match.group(1) if match else "us"


def keyboard_changes(root: Path, configuration: Configuration) -> list[Change]:
    wanted = configuration["system.keyboard"]
    current = current_keyboard(root)
    if current == wanted:
        return []
    layout, _, variant = wanted.partition("(")
    variant = variant.rstrip(")")
    if not (root / "usr/share/X11/xkb/symbols" / layout).is_file():
        raise ValueError(f'system.keyboard: "{layout}" is not a keyboard layout this system knows')

    def apply() -> None:
        # The same three places the installer sets: text consoles, the login screen's and the session's
        # environment, and GNOME's (dconf) input sources.
        write(root / "etc/vconsole.conf", f"KEYMAP={wanted}\n")
        environment = root / "etc/meldra/session-env.conf"
        lines = [line for line in read(environment).splitlines() if not line.startswith(("XKB_DEFAULT_LAYOUT",
                                                                                        "XKB_DEFAULT_VARIANT"))]
        lines.append(f"XKB_DEFAULT_LAYOUT DEFAULT={layout}")
        if variant:
            lines.append(f"XKB_DEFAULT_VARIANT DEFAULT={variant}")
        write(environment, "\n".join(lines) + "\n")
        source = f"{layout}+{variant}" if variant else layout
        write(root / "etc/dconf/profile/user", "user-db:user\nsystem-db:local\n")
        write(root / "etc/dconf/db/local.d/00-meldra-input",
              f"[org/gnome/desktop/input-sources]\nsources=[('xkb', '{source}')]\n")
        dconf = root / "usr/bin/dconf"
        if dconf.is_file():
            command = ["dconf", "update"] if running(root) else ["chroot", str(root), "/usr/bin/dconf", "update"]
            subprocess.run(command, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    return [Change("system.keyboard", current, wanted, apply, note="the desktop uses it from the next login")]


# --- [services] ---

def service_changes(root: Path, configuration: Configuration) -> list[Change]:
    # Hearth starts every *.service in /etc/meldra/services; a service turned off waits in services.off.
    enabled_directory = root / "etc/meldra/services"
    disabled_directory = root / "etc/meldra/services.off"
    changes = []
    for key, file in SERVICE_FILES.items():
        wanted = configuration[f"services.{key}"]
        on, off = enabled_directory / file, disabled_directory / file
        if not on.exists() and not off.exists():
            continue   # its package is not installed
        current = on.exists()
        if current == wanted:
            continue

        def apply(on: Path = on, off: Path = off, wanted: bool = wanted, file: str = file) -> None:
            source, target = (off, on) if wanted else (on, off)
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                target.unlink()
            shutil.move(source, target)
            if file == SERVICE_FILES["ssh-server"] and not wanted:
                # The SSH server opened port 22 while it ran (init/gnome-services/70-sshd.service): close it.
                (root / "etc/nftables.d/sshd.nft").unlink(missing_ok=True)

        changes.append(Change(f"services.{key}", "on" if current else "off", "on" if wanted else "off", apply,
                              note="from the next start"))
    return changes


# --- [updates] ---

def updates_changes(root: Path, configuration: Configuration) -> list[Change]:
    wanted = configuration["updates.repository"].rstrip("/") + "/"
    file = root / "etc/meldra/update.conf"
    text = read(file)
    match = re.search(r"^\s*url\s*=\s*(\S+)", text, re.MULTILINE)
    current = match.group(1).rstrip("/") + "/" if match else ""
    if current == wanted:
        return []

    def apply() -> None:
        lines = [line for line in text.splitlines() if not re.match(r"^\s*url\s*=", line)]
        if not lines:
            lines = ["# Where Kiln finds Meldra's signed package repository. Set by Mantle from "
                     "/etc/meldra/system.toml ([updates] repository)."]
        write(file, "\n".join(lines + [f"url = {wanted}"]) + "\n")

    return [Change("updates.repository", current or "(none)", wanted, apply)]


def automatic_check(text: str) -> bool:
    match = re.search(r"^\s*automatic-check\s*=\s*(\S+)", text, re.MULTILINE)
    return not match or match.group(1).lower() not in ("no", "false", "off", "0")


def automatic_check_changes(root: Path, configuration: Configuration) -> list[Change]:
    # cron runs `meldra-update check --automatic` (/etc/cron.d/meldra-update), which reads this from update.conf.
    wanted = configuration["updates.automatic-check"]
    file = root / "etc/meldra/update.conf"
    current = automatic_check(read(file))
    if current == wanted:
        return []

    def apply() -> None:
        lines = [line for line in read(file).splitlines() if not re.match(r"^\s*automatic-check\s*=", line)]
        write(file, "\n".join(lines + [f"automatic-check = {'yes' if wanted else 'no'}"]) + "\n")

    return [Change("updates.automatic-check", "on" if current else "off", "on" if wanted else "off", apply)]


def changes(root: Path, configuration: Configuration) -> list[Change]:
    found = []
    for finder in (hostname_changes, timezone_changes, keyboard_changes, service_changes, updates_changes,
                   automatic_check_changes):
        found += finder(root, configuration)
    return found


def current_values(root: Path) -> dict[str, object]:
    """This system's settings as they are, for `mantle init`."""
    values: dict[str, object] = {}
    if read(root / "etc/hostname"):
        values["system.hostname"] = read(root / "etc/hostname")
    values["system.timezone"] = current_timezone(root)
    values["system.keyboard"] = current_keyboard(root)
    for key, file in SERVICE_FILES.items():
        if (root / "etc/meldra/services" / file).exists() or (root / "etc/meldra/services.off" / file).exists():
            values[f"services.{key}"] = (root / "etc/meldra/services" / file).exists()
    match = re.search(r"^\s*url\s*=\s*(\S+)", read(root / "etc/meldra/update.conf"), re.MULTILINE)
    if match:
        values["updates.repository"] = match.group(1).rstrip("/") + "/"
    if (root / "etc/meldra/update.conf").is_file():
        values["updates.automatic-check"] = automatic_check(read(root / "etc/meldra/update.conf"))
    return values
