# SPDX-License-Identifier: GPL-2.0-only
"""`mantle` on a terminal: a full-screen editor for /etc/meldra/system.toml.

Arrow keys move, Enter or Space changes the highlighted setting (switches flip, numbers and text are typed),
d shows what applying would change, a saves and applies, s only saves, q leaves. Run without root it is
read-only. Every edit is checked against Mantle's settings table before it is accepted, and saving changes only
the edited lines of the file, so hand-written comments survive.
"""

from __future__ import annotations

import curses
import os
from pathlib import Path
import textwrap

from . import config
from .model import SECTIONS, SETTINGS, Configuration, Setting, render


class Editor:
    def __init__(self, root: Path, esp: Path | None, diff, apply) -> None:
        self.root = root
        self.esp = esp
        self.diff = diff              # (configuration) -> list of Change
        self.apply = apply            # (configuration) -> list of str (what happened)
        self.configuration, problems, self.text = config.load(root)
        self.edited: dict[str, object] = {}
        self.writable = os.geteuid() == 0 or root.resolve() != Path("/")
        self.status = ("Read-only: run `sudo mantle` to change settings." if not self.writable else
                       "; ".join(str(p) for p in problems) if problems else "")
        self.rows: list[Setting | str] = []
        for section in SECTIONS:
            self.rows.append(section)
            self.rows += [s for s in SETTINGS if s.section == section]
        self.selected = 1
        self.top = 0

    # --- values ---

    def value(self, setting: Setting) -> object:
        return self.edited.get(setting.name, self.configuration[setting.name])

    def current(self) -> Configuration:
        return Configuration({**self.configuration.values, **self.edited})

    def set(self, setting: Setting, value: object) -> None:
        error = setting.check(value)
        if error:
            self.status = f"{setting.name} {error}"
            curses.beep()
            return
        if value == self.configuration[setting.name]:
            self.edited.pop(setting.name, None)
        else:
            self.edited[setting.name] = value
        self.status = f"{setting.name} = {render(value)} (not saved yet: s saves, a saves and applies)"

    def save(self) -> bool:
        if not self.edited:
            return True
        text = self.text
        for name, value in self.edited.items():
            text = config.set_value(text, next(s for s in SETTINGS if s.name == name), value)
        config.save(self.root, text)
        self.text = text
        self.configuration = self.current()
        self.edited = {}
        return True

    # --- drawing ---

    def draw(self, screen) -> None:
        screen.erase()
        height, width = screen.getmaxyx()
        title = " Mantle: Meldra system configuration "
        screen.addnstr(0, 0, title.ljust(width), width, curses.color_pair(1) | curses.A_BOLD)
        visible = height - 7
        if self.selected < self.top:
            self.top = self.selected
        if self.selected >= self.top + visible:
            self.top = self.selected - visible + 1
        for line, row in enumerate(self.rows[self.top:self.top + visible], start=1):
            index = self.top + line - 1
            if isinstance(row, str):
                screen.addnstr(line, 1, f"[{row}]", width - 2, curses.color_pair(2) | curses.A_BOLD)
                continue
            value = self.value(row)
            shown = ("on" if value else "off") if row.kind is bool else render(value)
            changed = row.name in self.edited
            attribute = curses.A_REVERSE if index == self.selected else 0
            screen.addnstr(line, 3, f"{row.key:<20}", width - 4, attribute | curses.A_BOLD)
            colour = curses.color_pair(3 if changed else (4 if row.kind is bool and value else 0))
            screen.addnstr(line, 24, (shown + (" *" if changed else ""))[:width - 26], width - 26, attribute | colour)
        setting = self.rows[self.selected]
        help_lines = textwrap.wrap(setting.help if isinstance(setting, Setting) else "", width - 4)[:3]
        for number, help_line in enumerate(help_lines):
            screen.addnstr(height - 5 + number, 2, help_line, width - 4, curses.color_pair(5))
        screen.addnstr(height - 2, 1, self.status[:width - 2], width - 2, curses.color_pair(3))
        keys = ("↑↓ move  Enter change  d diff  a apply  s save  q quit" if self.writable else "↑↓ move  d diff  q quit")
        screen.addnstr(height - 1, 0, (" " + keys).ljust(width), width - 1, curses.color_pair(1))
        screen.refresh()

    def ask(self, screen, prompt: str, initial: str) -> str | None:
        height, width = screen.getmaxyx()
        curses.curs_set(1)
        text = initial
        while True:
            screen.addnstr(height - 2, 0, " " * (width - 1), width - 1)
            screen.addnstr(height - 2, 1, f"{prompt}: {text}", width - 2, curses.A_BOLD)
            screen.refresh()
            key = screen.get_wch()
            if key in ("\n", "\r", curses.KEY_ENTER):
                curses.curs_set(0)
                return text
            if key == "\x1b":
                curses.curs_set(0)
                return None
            if key in (curses.KEY_BACKSPACE, "\x7f", "\b"):
                text = text[:-1]
            elif isinstance(key, str) and key.isprintable():
                text += key

    def edit(self, screen, setting: Setting) -> None:
        value = self.value(setting)
        if setting.kind is bool:
            self.set(setting, not value)
            return
        if setting.kind is list:
            answer = self.ask(screen, f"{setting.key} (separate with spaces)", " ".join(value))
            if answer is not None:
                self.set(setting, answer.split())
            return
        answer = self.ask(screen, setting.key, str(value))
        if answer is None:
            return
        if setting.kind is int:
            try:
                self.set(setting, int(answer))
            except ValueError:
                self.status = f"{setting.name} must be a whole number"
        else:
            self.set(setting, answer)

    def page(self, screen, title: str, lines: list[str], question: str | None = None) -> bool:
        """A full-screen list; with a question, returns whether the answer was y."""
        top = 0
        while True:
            screen.erase()
            height, width = screen.getmaxyx()
            screen.addnstr(0, 0, f" {title} ".ljust(width), width, curses.color_pair(1) | curses.A_BOLD)
            for number, line in enumerate(lines[top:top + height - 3], start=2):
                screen.addnstr(number, 2, line, width - 4)
            footer = f" {question} [y/N] " if question else " q back  ↑↓ scroll "
            screen.addnstr(height - 1, 0, footer.ljust(width), width - 1, curses.color_pair(1))
            screen.refresh()
            key = screen.get_wch()
            if key == curses.KEY_DOWN and top + height - 3 < len(lines):
                top += 1
            elif key == curses.KEY_UP and top:
                top -= 1
            elif question:
                return key in ("y", "Y")
            elif key in ("q", "\x1b", "\n"):
                return False

    def run(self, screen) -> None:
        curses.curs_set(0)
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(2, curses.COLOR_CYAN, -1)
        curses.init_pair(3, curses.COLOR_YELLOW, -1)
        curses.init_pair(4, curses.COLOR_GREEN, -1)
        curses.init_pair(5, -1, -1)
        while True:
            self.draw(screen)
            key = screen.get_wch()
            if key == curses.KEY_UP:
                self.selected = next((i for i in range(self.selected - 1, -1, -1)
                                      if isinstance(self.rows[i], Setting)), self.selected)
            elif key == curses.KEY_DOWN:
                self.selected = next((i for i in range(self.selected + 1, len(self.rows))
                                      if isinstance(self.rows[i], Setting)), self.selected)
            elif key in ("\n", "\r", " ", curses.KEY_ENTER) and self.writable:
                self.edit(screen, self.rows[self.selected])
            elif key == "d":
                self.show_diff(screen)
            elif key == "s" and self.writable:
                count = len(self.edited)
                self.save()
                self.status = f"Saved {count} change(s) to /etc/meldra/system.toml." if count else "Nothing to save."
            elif key == "a" and self.writable:
                self.apply_now(screen)
            elif key in ("q", "\x1b"):
                if self.edited and self.writable and not self.page(
                        screen, "Unsaved changes", [f"{n} = {render(v)}" for n, v in self.edited.items()],
                        "Leave without saving these?"):
                    continue
                return

    def show_diff(self, screen) -> None:
        try:
            found = self.diff(self.current())
        except Exception as error:   # a setting the system cannot use (an unknown time zone, say)
            self.status = str(error)
            return
        lines = [f"{c.name:<26} {c.old}  →  {c.new}" + (f"   ({c.note})" if c.note else "") for c in found]
        self.page(screen, "What applying would change", lines or ["Nothing: the system already matches."])

    def apply_now(self, screen) -> None:
        try:
            found = self.diff(self.current())
        except Exception as error:
            self.status = str(error)
            return
        if not found:
            self.save()
            self.status = "Saved. The system already matches the configuration."
            return
        lines = [f"{c.name:<26} {c.old}  →  {c.new}" for c in found]
        if not self.page(screen, "Apply these changes?", lines, "Apply now?"):
            self.status = "Nothing was applied."
            return
        self.save()
        try:
            done = self.apply(self.configuration)
        except Exception as error:
            self.status = f"Applying stopped: {error}"
            return
        self.page(screen, "Applied", done)
        self.status = "Applied."


def run(root: Path, esp: Path | None, diff, apply) -> int:
    try:
        editor = Editor(root, esp, diff, apply)
    except config.ConfigError as error:
        print(f"mantle: {error}")
        return 1
    os.environ.setdefault("ESCDELAY", "25")
    curses.wrapper(editor.run)
    return 0
