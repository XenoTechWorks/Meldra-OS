# SPDX-License-Identifier: GPL-2.0-only
"""Reading and writing /etc/meldra/system.toml.

The file is meant to be edited by hand, so Mantle never rewrites it wholesale: `mantle set` and the TUI change the
one line that holds a setting and leave comments, order and blank lines alone. Only `mantle init` writes a whole
file, with every setting explained.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import tomllib

from .model import CONFIG, SECTIONS, SETTINGS, Configuration, Problem, Setting, render, validate


class ConfigError(Exception):
    pass


def path(root: Path) -> Path:
    return root / CONFIG


def load(root: Path) -> tuple[Configuration, list[Problem], str]:
    """The configuration (defaults filled in), its problems, and the file's text."""
    file = path(root)
    if not file.is_file():
        raise ConfigError(f"/{CONFIG} does not exist yet: `sudo mantle init` writes one from this system's settings")
    text = file.read_text(encoding="utf-8")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"/{CONFIG} is not valid TOML: {error}") from error
    configuration, problems = validate(data)
    return configuration, problems, text


def wrap(text: str, prefix: str = "# ", width: int = 100) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        if line and len(prefix) + len(line) + 1 + len(word) > width:
            lines.append(prefix + line)
            line = word
        else:
            line = f"{line} {word}" if line else word
    if line:
        lines.append(prefix + line)
    return lines


def template(values: dict[str, object]) -> str:
    """A complete, commented file holding values (anything missing gets its default)."""
    lines = [
        "# Meldra OS system configuration, applied by Mantle.",
        "#",
        "# This file describes how this computer is set up: its name, time zone and keyboard, its boot menu, the",
        "# background services it runs and where it gets updates. It does not list packages; Kiln manages those.",
        "#",
        "#   mantle diff           what would change if this file were applied",
        "#   sudo mantle apply     make the system match this file",
        "#   sudo mantle           edit it in a menu instead (or use any text editor, such as nano)",
        "#",
        "# Lines starting with # are comments. Text goes in quotes, true/false and numbers do not.",
    ]
    for section, description in SECTIONS.items():
        lines += ["", f"[{section}]"]
        lines += wrap(description)
        for setting in (s for s in SETTINGS if s.section == section):
            lines.append("")
            lines += wrap(setting.help)
            if setting.example:
                lines.append(f"# Example: {setting.example}")
            if setting.kind is not bool and setting.default != values.get(setting.name, setting.default):
                lines.append(f"# Meldra's default: {render(setting.default)}")
            lines.append(f"{setting.key} = {render(values.get(setting.name, setting.default))}")
    return "\n".join(lines) + "\n"


def set_value(text: str, setting: Setting, value: object) -> str:
    """text with setting's line changed to value (added if missing); everything else stays as it was."""
    assignment = f"{setting.key} = {render(value)}"
    lines = text.splitlines()
    header = re.compile(r"^\s*\[\s*([A-Za-z0-9_-]+)\s*\]\s*(#.*)?$")
    key_line = re.compile(rf"^\s*{re.escape(setting.key)}\s*=")
    section, start, last_key = None, None, None
    for number, line in enumerate(lines):
        match = header.match(line)
        if match:
            if section == setting.section:
                break
            section = match.group(1)
            if section == setting.section:
                start = last_key = number
            continue
        if section == setting.section:
            if key_line.match(line):
                lines[number] = assignment
                return "\n".join(lines) + "\n"
            if line.strip() and not line.lstrip().startswith("#"):
                last_key = number
    if start is None:
        lines += ["", f"[{setting.section}]", assignment]
    else:
        lines.insert(last_key + 1, assignment)
    return "\n".join(lines) + "\n"


def save(root: Path, text: str) -> None:
    """Write the file so a power cut leaves the old one or the new one, never half of one."""
    file = path(root)
    file.parent.mkdir(parents=True, exist_ok=True)
    temporary = file.with_name(file.name + ".new")
    temporary.write_text(text, encoding="utf-8")
    os.chmod(temporary, 0o644)
    os.replace(temporary, file)
