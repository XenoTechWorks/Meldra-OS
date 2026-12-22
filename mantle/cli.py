# SPDX-License-Identifier: GPL-2.0-only
"""mantle: Meldra's system configuration, kept in /etc/meldra/system.toml and applied in one step.

    mantle                    a full-screen editor on a terminal (read-only without sudo)
    mantle show               every setting, its value, and whether it is Meldra's default
    mantle diff               what `mantle apply` would change
    sudo mantle apply         make the system match the file (asks first; --yes does not)
    mantle get NAME           one setting, such as boot.timeout
    sudo mantle set NAME VAL  change one setting in the file (then apply), keeping its comments
    sudo mantle init          write the file from this system's current settings, every option explained
    mantle check              is the file valid?

Internal, run by Hearth and Kiln: `mantle boot-ok` (Meldra started: clear the boot-failure counter) and
`mantle boot-reset` (a new kernel is installed: forget an earlier fallback).

--root DIR works on another system's root (the installer uses it), and --esp DIR names that system's mounted EFI
system partition.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import tomllib

sys.path.insert(0, "/usr/lib/meldra")
from kiln import tui  # noqa: E402  (Kiln's terminal output: colour, headings, prompts)

from . import boot, config, system  # noqa: E402
from .model import BY_NAME, SECTIONS, SETTINGS, Configuration, render  # noqa: E402


class MantleError(Exception):
    pass


def changes(root: Path, configuration: Configuration, esp: Path | None, only: str | None = None) -> list:
    try:
        found = system.changes(root, configuration)
        found += boot.boot_changes(root, configuration, esp)
    except (ValueError, boot.BootError) as error:
        raise MantleError(str(error)) from error
    if only:
        found = [change for change in found if change.name.split(".")[0] == only]
    return found


def apply_changes(found: list) -> list[str]:
    done = []
    for change in found:
        change.apply()
        done.append(f"{change.name}: {change.old} → {change.new}" + (f" ({change.note})" if change.note else ""))
    return done


def load(root: Path) -> Configuration:
    configuration, problems, _ = config.load(root)
    if problems:
        raise MantleError(f"/{config.CONFIG} has problems; nothing was changed:\n  "
                          + "\n  ".join(str(p) for p in problems))
    return configuration


def need_root(root: Path) -> None:
    if root.resolve() == Path("/") and os.geteuid() != 0:
        raise MantleError("this changes the system: run it with sudo")


def parse_value(text: str, setting) -> object:
    """A value typed on the command line: TOML if it parses (true, 3, ["a", "b"]), otherwise plain text."""
    try:
        value = tomllib.loads(f"value = {text}")["value"]
    except tomllib.TOMLDecodeError:
        value = text
    if setting.kind is list and isinstance(value, str):
        value = value.split()
    if setting.kind is str and not isinstance(value, str):
        value = text
    return value


def print_changes(found: list) -> None:
    for change in found:
        note = tui.paint(f"  ({change.note})", tui.GREY) if change.note else ""
        print(f"  {tui.paint(change.name, tui.BOLD)}: {tui.paint(change.old, tui.RED)} → "
              f"{tui.paint(change.new, tui.GREEN)}{note}")


def command_show(root: Path) -> int:
    configuration, problems, _ = config.load(root)
    for section in SECTIONS:
        print(tui.paint(f"[{section}]", tui.BOLD, tui.CYAN))
        for setting in (s for s in SETTINGS if s.section == section):
            value = configuration[setting.name]
            default = tui.paint("  (default)", tui.GREY) if value == setting.default else ""
            print(f"  {setting.key:<18} {tui.paint(render(value), tui.GREEN)}{default}")
    for problem in problems:
        tui.warning(str(problem))
    return 1 if problems else 0


def command_apply(root: Path, esp: Path | None, yes: bool, only: str | None) -> int:
    need_root(root)
    configuration = load(root)
    found = changes(root, configuration, esp, only)
    if not found:
        tui.heading("The system already matches /etc/meldra/system.toml")
        return 0
    tui.heading("Changes to apply:")
    print_changes(found)
    print()
    if not yes:
        if not sys.stdin.isatty():
            raise MantleError("not a terminal: add --yes to apply without asking")
        if not tui.ask("Apply these changes?"):
            tui.note("nothing was changed")
            return 1
    for change in found:
        tui.heading(f"Applying {change.name}...")
        change.apply()
    tui.heading("Done")
    return 0


def command_set(root: Path, name: str, text: str) -> int:
    need_root(root)
    setting = BY_NAME.get(name)
    if setting is None:
        raise MantleError(f"unknown setting {name} (see `mantle show`)")
    value = parse_value(text, setting)
    error = setting.check(value)
    if error:
        raise MantleError(f"{name} {error}")
    _, _, current_text = config.load(root)
    config.save(root, config.set_value(current_text, setting, value))
    tui.note(f"{name} = {render(value)} (saved; `sudo mantle apply` puts it into effect)")
    return 0


def command_init(root: Path, force: bool, values: list[str]) -> int:
    need_root(root)
    target = config.path(root)
    if target.exists() and not force:
        raise MantleError(f"/{config.CONFIG} already exists (--force replaces it)")
    current = system.current_values(root)
    for item in values:
        name, _, text = item.partition("=")
        setting = BY_NAME.get(name)
        if setting is None:
            raise MantleError(f"unknown setting {name}")
        value = parse_value(text, setting)
        error = setting.check(value)
        if error:
            raise MantleError(f"{name} {error}")
        current[name] = value
    for name, value in list(current.items()):
        if BY_NAME[name].check(value):
            del current[name]   # something odd on this system: leave Meldra's default instead
    config.save(root, config.template(current))
    tui.note(f"wrote /{config.CONFIG}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mantle", description=__doc__.split("\n\n")[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter,
                                     epilog="\n".join(__doc__.split("\n")[2:]))
    parser.add_argument("--root", type=Path, default=Path("/"), help=argparse.SUPPRESS)
    parser.add_argument("--esp", type=Path, help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("show")
    diff_parser = commands.add_parser("diff")
    diff_parser.add_argument("--only", choices=list(SECTIONS))
    apply_parser = commands.add_parser("apply")
    apply_parser.add_argument("--yes", action="store_true")
    apply_parser.add_argument("--only", choices=list(SECTIONS))
    get_parser = commands.add_parser("get")
    get_parser.add_argument("name")
    set_parser = commands.add_parser("set")
    set_parser.add_argument("name")
    set_parser.add_argument("value")
    init_parser = commands.add_parser("init")
    init_parser.add_argument("--force", action="store_true")
    init_parser.add_argument("--value", action="append", default=[], metavar="NAME=VALUE",
                             help="use this instead of the system's current setting")
    commands.add_parser("check")
    commands.add_parser("boot-ok")
    commands.add_parser("boot-reset")
    args = parser.parse_args(argv)
    root, esp = args.root, args.esp
    try:
        if args.command is None:
            if sys.stdin.isatty() and sys.stdout.isatty():
                from . import tui as screen
                return screen.run(root, esp, lambda c: changes(root, c, esp),
                                  lambda c: apply_changes(changes(root, c, esp)))
            return command_show(root)
        if args.command == "show":
            return command_show(root)
        if args.command == "check":
            load(root)
            tui.note(f"/{config.CONFIG} is valid")
            return 0
        if args.command == "get":
            setting = BY_NAME.get(args.name)
            if setting is None:
                raise MantleError(f"unknown setting {args.name} (see `mantle show`)")
            print(render(config.load(root)[0][args.name]))
            return 0
        if args.command == "diff":
            found = changes(root, load(root), esp, args.only)
            if found:
                print_changes(found)
            else:
                tui.note("nothing: the system already matches /etc/meldra/system.toml")
            return 0
        if args.command == "apply":
            return command_apply(root, esp, args.yes, args.only)
        if args.command == "set":
            return command_set(root, args.name, args.value)
        if args.command == "init":
            return command_init(root, args.force, args.value)
        if args.command == "boot-ok":
            print(f"mantle: {boot.boot_ok(root)}")
            return 0
        if args.command == "boot-reset":
            need_root(root)
            boot.boot_reset(root)
            return 0
    except (MantleError, config.ConfigError, boot.BootError, OSError) as error:
        tui.error(str(error))
        return 1
    except KeyboardInterrupt:
        print()
        return 130
    return 0
