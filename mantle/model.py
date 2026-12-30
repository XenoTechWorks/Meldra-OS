# SPDX-License-Identifier: GPL-2.0-only
"""Mantle's settings: every key /etc/meldra/system.toml may hold, with its type, default and explanation.

This table is the single description of the file: it validates it, writes the commented file `mantle init`
creates, and fills the TUI. Adding a setting means adding it here and teaching system.py or boot.py to apply it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re

CONFIG = "etc/meldra/system.toml"

HOSTNAME = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
KEYBOARD = re.compile(r"^[a-z]{2,3}(\([a-z0-9_-]+\))?$")
TIMEZONE = re.compile(r"^[A-Za-z_]+(/[A-Za-z0-9_+-]+)*$")
KERNEL_OPTION = re.compile(r"^[A-Za-z0-9_.,:=/+-]+$")


@dataclass(frozen=True)
class Setting:
    section: str
    key: str
    kind: type                     # bool, int, str or list (of str)
    default: object
    help: str                      # one or two sentences: shown in the file and the TUI
    minimum: int | None = None
    maximum: int | None = None
    choices: tuple[str, ...] = ()
    pattern: re.Pattern | None = None
    example: str = ""

    @property
    def name(self) -> str:
        return f"{self.section}.{self.key}"

    def check(self, value: object) -> str | None:
        """None when value is acceptable, otherwise what is wrong with it."""
        if self.kind is bool and not isinstance(value, bool):
            return "must be true or false"
        if self.kind is int and (isinstance(value, bool) or not isinstance(value, int)):
            return "must be a whole number"
        if self.kind is str and not isinstance(value, str):
            return 'must be text in quotes, like "this"'
        if self.kind is list and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
            return 'must be a list of text, like ["one", "two"]'
        if self.kind is int:
            if self.minimum is not None and value < self.minimum:
                return f"must be at least {self.minimum}"
            if self.maximum is not None and value > self.maximum:
                return f"must be at most {self.maximum}"
        if self.choices and value not in self.choices:
            return "must be one of: " + ", ".join(self.choices)
        if self.pattern:
            for item in (value if isinstance(value, list) else [value]):
                if not self.pattern.match(item):
                    return f"{item!r} is not valid here" + (f" (example: {self.example})" if self.example else "")
        return None


SECTIONS = {
    "system": "Who this computer is, where it is, and how its keyboard is laid out.",
    "boot": "The boot menu GRUB shows, and how Meldra starts. `mantle apply` rewrites the menu on the EFI system "
            "partition from these settings.",
    "services": "Background services Hearth starts at boot. true starts the service, false leaves it off. "
                "Services the system cannot run without are not listed and cannot be turned off.",
    "updates": "Where Kiln gets packages and updates.",
}

SETTINGS: tuple[Setting, ...] = (
    Setting("system", "hostname", str, "meldra",
            "The computer's name on the network: lowercase letters, digits and hyphens.",
            pattern=HOSTNAME, example='"my-laptop"'),
    Setting("system", "timezone", str, "UTC",
            "Time zone, as Area/City from /usr/share/zoneinfo.", pattern=TIMEZONE, example='"Europe/Berlin"'),
    Setting("system", "keyboard", str, "us",
            "Keyboard layout for the login screen, the desktop and text consoles (an XKB layout, optionally with "
            "a variant in brackets).", pattern=KEYBOARD, example='"de" or "us(dvorak)"'),

    Setting("boot", "timeout", int, 1,
            "Seconds GRUB waits before starting Meldra. While it waits, Esc shows the boot menu (for recovery mode "
            "or another system). 0 starts Meldra at once, leaving no time to ask for the menu.",
            minimum=0, maximum=60),
    Setting("boot", "show-menu", bool, False,
            "Always show the boot menu, instead of only when asked for."),
    Setting("boot", "kernel-options", list, ["quiet"],
            "Extra options for the Linux kernel, added after the ones Meldra needs to find its disk.",
            pattern=KERNEL_OPTION, example='["quiet", "mitigations=auto"]'),
    Setting("boot", "previous-kernel", bool, True,
            "Offer the kernel from before the last update, in case a new one does not work on this computer."),
    Setting("boot", "recovery", bool, True,
            "Offer recovery mode: a repair menu that asks for an administrator's password, instead of the desktop."),
    Setting("boot", "fallback", bool, True,
            "If Meldra fails to start three times in a row, start the previous kernel on the fourth try."),
    Setting("boot", "other-systems", bool, True,
            "Add Windows, and other systems found on the EFI system partition, to the boot menu."),
    Setting("boot", "firmware-settings", bool, True,
            "Add an entry that restarts into the computer's firmware (UEFI/BIOS) settings."),

    Setting("services", "networkmanager", bool, True, "Wired, Wi-Fi and mobile networking (NetworkManager)."),
    Setting("services", "bluetooth", bool, True, "Bluetooth devices (BlueZ)."),
    Setting("services", "time-sync", bool, True, "Keep the clock right over the network (chrony)."),
    Setting("services", "firewall", bool, True,
            "Refuse incoming connections this computer did not ask for (nftables, rules in /etc/nftables.conf)."),
    Setting("services", "local-discovery", bool, True,
            "Find printers, shares and computers on the local network, and NAME.local addresses (Avahi)."),
    Setting("services", "printing", bool, True, "Printing, with network printers found by themselves (CUPS)."),
    Setting("services", "cron", bool, True, "Scheduled jobs, including the daily log rotation (cronie)."),
    Setting("services", "ssh-server", bool, False,
            "Let other computers log in over SSH (sshd); it opens port 22 in the firewall while it runs."),

    Setting("updates", "repository", str, "https://github.com/XenoTechWorks/Meldra-OS/releases/download/updates/",
            "Address of Meldra's signed package repository. Kiln refuses anything not signed with Meldra's key, "
            "wherever it comes from.", pattern=re.compile(r"^(https://|http://|file:///)\S+$"),
            example='"https://mirror.example/meldra/"'),
    Setting("updates", "automatic-check", bool, True,
            "Look for updates by itself (10 minutes after starting, then every 6 hours) and say when there are some. "
            "Nothing is installed without asking."),
)

BY_NAME = {setting.name: setting for setting in SETTINGS}

# [services] keys to the Hearth service files they control (in /etc/meldra/services).
SERVICE_FILES = {"networkmanager": "45-networkmanager.service", "bluetooth": "50-bluetooth.service",
                 "time-sync": "40-chronyd.service", "firewall": "15-firewall.service",
                 "local-discovery": "46-avahi.service", "printing": "47-cups.service", "cron": "60-crond.service",
                 "ssh-server": "70-sshd.service"}


@dataclass
class Problem:
    name: str
    message: str

    def __str__(self) -> str:
        return f"{self.name}: {self.message}"


@dataclass
class Configuration:
    values: dict[str, object] = field(default_factory=dict)   # "section.key" -> value, defaults filled in

    def __getitem__(self, name: str) -> object:
        return self.values[name]


def validate(data: dict) -> tuple[Configuration, list[Problem]]:
    """Check parsed TOML against SETTINGS; unknown sections and keys are problems too (they are usually typos)."""
    problems = []
    values = {setting.name: setting.default for setting in SETTINGS}
    for section, table in data.items():
        if section not in SECTIONS:
            problems.append(Problem(section, f"unknown section [{section}]"))
            continue
        if not isinstance(table, dict):
            problems.append(Problem(section, "must be a section, written [" + section + "]"))
            continue
        for key, value in table.items():
            setting = BY_NAME.get(f"{section}.{key}")
            if setting is None:
                problems.append(Problem(f"{section}.{key}", "unknown setting"))
                continue
            error = setting.check(value)
            if error:
                problems.append(Problem(setting.name, error))
            else:
                values[setting.name] = value
    return Configuration(values), problems


def render(value: object) -> str:
    """A value as TOML."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(render(item) for item in value) + "]"
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'
