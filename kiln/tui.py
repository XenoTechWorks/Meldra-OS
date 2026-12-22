# SPDX-License-Identifier: GPL-2.0-only
"""Kiln's terminal output: colour, progress bars and package tables, in the style of pacman.

Colour and redrawn progress bars appear only on a terminal, and never when NO_COLOR is set; piped output stays
plain text, one line per event, so scripts and logs can read it.
"""

from __future__ import annotations

import os
import shutil
import sys
import time

INTERACTIVE = sys.stdout.isatty() and os.environ.get("TERM") != "dumb"
COLOUR = INTERACTIVE and "NO_COLOR" not in os.environ

RESET, BOLD = "\033[0m", "\033[1m"
BLUE, GREEN, YELLOW, RED, CYAN, GREY = "\033[34m", "\033[32m", "\033[33m", "\033[31m", "\033[36m", "\033[90m"


def paint(text: str, *styles: str) -> str:
    return f"{''.join(styles)}{text}{RESET}" if COLOUR and styles else text


def width() -> int:
    return max(60, min(shutil.get_terminal_size((80, 24)).columns, 120))


def heading(text: str) -> None:
    """A step of a transaction: ':: Synchronizing package databases...'"""
    print(f"{paint('::', BOLD, BLUE)} {paint(text, BOLD)}", flush=True)


def note(text: str) -> None:
    print(f" {text}", flush=True)


def warning(text: str) -> None:
    print(f"{paint('warning:', BOLD, YELLOW)} {text}", file=sys.stderr, flush=True)


def error(text: str) -> None:
    print(f"{paint('error:', BOLD, RED)} {text}", file=sys.stderr, flush=True)


def size(count: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if abs(count) < 1024 or unit == "GiB":
            return f"{count:.1f} {unit}" if unit != "B" else f"{int(count)} B"
        count /= 1024
    return f"{count:.1f} GiB"


def ask(question: str, default_yes: bool = True) -> bool:
    choices = "[Y/n]" if default_yes else "[y/N]"
    answer = input(f"{paint('::', BOLD, BLUE)} {paint(question, BOLD)} {choices} ").strip().lower()
    return answer in ("y", "yes") or (default_yes and answer == "")


def package_table(title: str, rows: list[tuple[str, str, str]], footer: list[tuple[str, str]]) -> None:
    """rows: (name, old version or '', new version). Shown as a table, like pacman's verbose package list."""
    name_width = max([len("Package")] + [len(name) for name, _, _ in rows])
    old_width = max([len("Old Version")] + [len(old) for _, old, _ in rows])
    print()
    print(paint(f"{title} ({len(rows)})", BOLD))
    print(paint(f"  {'Package':<{name_width}}  {'Old Version':<{old_width}}  New Version", GREY))
    for name, old, new in rows:
        print(f"  {paint(f'{name:<{name_width}}', BOLD)}  {paint(f'{old:<{old_width}}', GREY)}  "
              f"{paint(new, GREEN) if new else ''}")
    print()
    label_width = max(len(label) for label, _ in footer)
    for label, value in footer:
        print(f"{paint(f'{label + chr(58):<{label_width + 1}}', BOLD)}  {value}")
    print()


class Progress:
    """One line with a label, a bar and a percentage, redrawn in place on a terminal. Off a terminal it prints
    the label once when it starts."""

    def __init__(self, label: str, total: float, show_bytes: bool = False, label_width: int = 0) -> None:
        self.label = label
        self.label_width = max(label_width, len(label))  # line up the bars of a group
        self.total = max(total, 1)
        self.done = 0.0
        self.show_bytes = show_bytes
        self.started = time.monotonic()
        self.drawn = 0.0
        if not INTERACTIVE:
            print(f" {label}", flush=True)
        else:
            self.draw()

    def advance(self, amount: float) -> None:
        self.update(self.done + amount)

    def update(self, done: float) -> None:
        self.done = min(done, self.total)
        now = time.monotonic()
        if INTERACTIVE and (now - self.drawn > 0.1 or self.done >= self.total):
            self.draw()
            self.drawn = now

    def draw(self) -> None:
        fraction = self.done / self.total
        details = ""
        if self.show_bytes:
            elapsed = max(time.monotonic() - self.started, 0.001)
            details = f"{size(self.done):>10} {size(self.done / elapsed) + '/s':>12} "
        columns = width()
        label_width = min(self.label_width, columns // 3)
        bar_width = max(10, columns - label_width - len(details) - 12)
        filled = int(bar_width * fraction)
        bar = paint("#" * filled, CYAN) + paint("-" * (bar_width - filled), GREY)
        print(f"\r {self.label[:label_width]:<{label_width}} {details}[{bar}] {int(fraction * 100):3d}%",
              end="", flush=True)

    def finish(self) -> None:
        self.update(self.total)
        if INTERACTIVE:
            print(flush=True)
