# SPDX-License-Identifier: GPL-2.0-only
"""Kiln's pacman-style commands.

    kiln -S NAME...        install packages from the repository, with what they need
    kiln -Sy               refresh the copy of the repository index
    kiln -Syu              refresh, then upgrade everything (what meldra-update apply does)
    kiln -Ss [REGEX...]    search the repository           kiln -Si NAME      a repository package's details
    kiln -Sc               empty the download cache
    kiln -R NAME...        remove packages                 kiln -Rs NAME...   also what only they needed
    kiln -Q                list installed packages         kiln -Qi NAME      an installed package's details
    kiln -Qs REGEX         search installed packages       kiln -Ql NAME      the files a package installed
    kiln -Qo PATH          which package owns a file       kiln -Qu           packages with updates waiting
    kiln -Qdt              dependencies nothing needs any more
    kiln -U FILE.kiln...   install package files
    kiln states            the saved system states         kiln rollback [N]  undo the last transaction (or back to N)
    kiln recover           finish undoing a transaction that was cut off (Kiln does this by itself too)

Options: --needed (-S: skip packages that are already current), --noconfirm (do not ask), --root DIR.
"""

from __future__ import annotations

from pathlib import Path
import os
import re
import shutil
import sys
import tarfile
import tomllib

from . import states, sync, tui
from .cli import PackageError, install, remove

OPERATIONS = {"S": "sync", "R": "remove", "Q": "query", "U": "upgrade"}
LONG = {
    "--sync": "S", "--remove": "R", "--query": "Q", "--upgrade": "U",
    "--refresh": "y", "--sysupgrade": "u", "--search": "s", "--info": "i", "--clean": "c", "--list": "l",
    "--owns": "o", "--upgrades": "u", "--deps": "d", "--unrequired": "t", "--recursive": "s", "--nosave": "n",
    "--explicit": "e",
}
MODIFIERS = {"S": set("yuscin"), "R": set("sn"), "Q": set("islouedtn"), "U": set()}


def usage() -> str:
    return (__doc__ or "").strip()


def parse(argv: list[str]) -> tuple[str, list[str], list[str], dict]:
    operation = None
    modifiers: list[str] = []
    targets: list[str] = []
    options = {"noconfirm": False, "needed": False, "root": Path("/")}
    arguments = iter(argv)
    for argument in arguments:
        if argument == "--noconfirm":
            options["noconfirm"] = True
        elif argument == "--needed":
            options["needed"] = True
        elif argument == "--root":
            options["root"] = Path(next(arguments, "/"))
        elif argument.startswith("--root="):
            options["root"] = Path(argument.split("=", 1)[1])
        elif argument in LONG:
            letter = LONG[argument]
            if letter in OPERATIONS:
                operation = operation or letter
            else:
                modifiers.append(letter)
        elif argument.startswith("-") and not argument.startswith("--") and len(argument) > 1:
            for letter in argument[1:]:
                if letter in OPERATIONS:
                    if operation and operation != letter:
                        raise sync.SyncError("only one operation may be used at a time")
                    operation = letter
                else:
                    modifiers.append(letter)
        elif argument.startswith("--"):
            raise sync.SyncError(f"unknown option {argument}")
        else:
            targets.append(argument)
    if operation is None:
        raise sync.SyncError("no operation given (use -S, -R, -Q or -U; kiln -h for help)")
    unknown = set(modifiers) - MODIFIERS[operation]
    if unknown:
        raise sync.SyncError(f"invalid option for -{operation}: -{''.join(sorted(unknown))}")
    return operation, modifiers, targets, options


def need_root(root: Path) -> None:
    if root == Path("/") and os.geteuid() != 0:
        raise sync.SyncError("you cannot perform this operation unless you are root (use sudo)")


def warn_if_live(root: Path) -> None:
    if root == Path("/") and Path("/mnt/meldra-live/lower").is_dir():
        tui.warning("this is the live system: what you install lasts until it shuts down, and uses memory")


def run_sync(modifiers: list[str], targets: list[str], options: dict) -> int:
    root = options["root"]
    have = sync.installed(root)
    if "s" in modifiers or "i" in modifiers:
        index = sync.refresh(root) if "y" in modifiers else sync.local_index(root)
        if "s" in modifiers:
            lines = sync.search(index, have, targets)
            print("\n".join(lines))
            return 0 if lines else 1
        for number, name in enumerate(targets):
            if number:
                print()
            print(sync.info(name, index["packages"].get(name), None if name not in index["packages"]
                            else have.get(name)))
        return 0
    if "c" in modifiers:
        need_root(root)
        cache = root / sync.CACHE
        removed = sum(1 for path in cache.glob("*") if path.is_file())
        shutil.rmtree(cache, ignore_errors=True)
        sync.say("Cleaning the package cache...")
        tui.note(f"removed {removed} downloaded package(s)")
        return 0
    need_root(root)
    if not ("y" in modifiers or "u" in modifiers or targets):
        raise sync.SyncError("no targets specified (kiln -S NAME, kiln -Syu to upgrade)")
    with sync.lock(root):
        index = sync.refresh(root) if "y" in modifiers else sync.local_index(root)
        if not ("u" in modifiers or targets):
            return 0
        warn_if_live(root)
        if "u" in modifiers:
            sync.say("Starting full system upgrade...")
        names = sync.resolve(index, have, targets, upgrade="u" in modifiers, needed=options["needed"])
        done = sync.install_from_repository(root, index, names, set(targets), options["noconfirm"])
        if done and "u" in modifiers:
            sync.touch_state(root, index["serial"])
        return 0 if done else 1


def run_remove(modifiers: list[str], targets: list[str], options: dict) -> int:
    root = options["root"]
    if not targets:
        raise sync.SyncError("no targets specified")
    need_root(root)
    with sync.lock(root):
        return 0 if sync.remove_packages(root, targets, "s" in modifiers, options["noconfirm"]) else 1


def run_query(modifiers: list[str], targets: list[str], options: dict) -> int:
    root = options["root"]
    have = sync.installed(root)
    if "o" in modifiers:
        for target in targets:
            print(sync.owner(root, have, target))
        return 0
    if "u" in modifiers:
        index = sync.local_index(root)
        lines = [f"{name} {record['version']} -> {index['packages'][name]['version']}"
                 for name, record in sorted(have.items())
                 if name in index["packages"] and sync.changed(index["packages"][name], record)]
        print("\n".join(lines))
        return 0 if lines else 1
    if "d" in modifiers and "t" in modifiers:
        lines = sync.orphans(have)
        print("\n".join(f"{name} {have[name]['version']}" for name in lines))
        return 0 if lines else 1
    selected = sorted(have)
    if "e" in modifiers:
        selected = [name for name in selected if have[name].get("reason") != "dependency"]
    elif "d" in modifiers:
        selected = [name for name in selected if have[name].get("reason") == "dependency"]
    if "s" in modifiers:
        expressions = [re.compile(pattern, re.IGNORECASE) for pattern in targets]
        selected = [name for name in selected if all(expression.search(name) for expression in expressions)]
        print("\n".join(f"{tui.paint('local/', tui.BOLD, tui.BLUE)}{tui.paint(name, tui.BOLD)} "
                        f"{tui.paint(have[name]['version'], tui.BOLD, tui.GREEN)}" for name in selected))
        return 0 if selected else 1
    if targets:
        missing = [name for name in targets if name not in have]
        if missing:
            raise sync.SyncError(f"package '{missing[0]}' was not found")
        selected = targets
    if "i" in modifiers:
        print("\n\n".join(sync.info(name, None, have[name]) for name in selected))
    elif "l" in modifiers:
        for name in selected:
            for item in have[name].get("files", []):
                print(f"{name} /{item['path']}")
    else:
        print("\n".join(f"{tui.paint(name, tui.BOLD)} {tui.paint(have[name]['version'], tui.GREEN)}"
                        for name in selected))
    return 0


def run_upgrade(targets: list[str], options: dict) -> int:
    root = options["root"]
    if not targets:
        raise sync.SyncError("no package files specified")
    need_root(root)
    warn_if_live(root)
    boot_changed = False
    with sync.lock(root):
        names = []
        for target in targets:
            with tarfile.open(target, "r:*") as archive:
                names.append(tomllib.load(archive.extractfile("KILN.toml"))["package"]["name"])
        have = sync.installed(root)
        state = states.save(root, [name for name in names if name in have], sync.command_line(),
                            f"{len(names)} package file(s) installed")
        with states.guarded(root, state):
            for target, name in zip(targets, names):
                print(install(Path(target), root, upgrade=True))
                sync.set_reason(root, name, "explicit")
                boot_changed |= name in sync.BOOT_PACKAGES
        sync.after_transaction(root, boot_changed)
    return 0


def run_states(argv: list[str]) -> int:
    """kiln states, and kiln rollback [N] [--noconfirm] [--root DIR]."""
    root, noconfirm, words = Path("/"), False, []
    arguments = iter(argv)
    for argument in arguments:
        if argument == "--root":
            root = Path(next(arguments, "/"))
        elif argument == "--noconfirm":
            noconfirm = True
        elif argument == "--boot":
            pass
        else:
            words.append(argument)
    if words[0] == "recover":
        # Run at boot as well (`kiln recover --boot`, quiet when there is nothing to do).
        if not states.interrupted(root):
            if "--boot" not in argv:
                tui.note("no transaction was cut off: there is nothing to recover")
            return 0
        need_root(root)
        handle = sync.lock(root)        # taking the lock recovers (kiln/sync.py)
        handle.close()
        return 0
    if words[0] == "states":
        rows = states.describe(root)
        if not rows:
            tui.note("no states saved yet: Kiln saves one before every install, upgrade, removal and rollback")
            return 0
        width = max(len(row[2]) for row in rows)
        print(tui.paint(f"{'State':>5}  {'When':<16}  {'Command':<{width}}  Changed by it", tui.BOLD))
        for number, when, command, changed in rows:
            print(f"{number:>5}  {when:<16}  {command:<{width}}  {changed}")
        tui.note("`sudo kiln rollback` undoes the last one; `sudo kiln rollback N` returns to before state N")
        return 0
    numbers = states.numbers(root)
    if not numbers:
        raise sync.SyncError("there is nothing to roll back: no states are saved yet")
    number = int(words[1]) if len(words) > 1 else numbers[-1]
    need_root(root)
    with sync.lock(root):
        done = states.rollback(root, number, noconfirm, install, remove, sync.confirm,
                               lambda boot: sync.after_transaction(root, boot))
    return 0 if done else 1


def main(argv: list[str]) -> int:
    if argv and argv[0] in ("states", "rollback", "recover"):
        try:
            return run_states(argv)
        except (sync.SyncError, states.StateError, PackageError, OSError, ValueError) as error:
            tui.error(str(error))
            return 1
    if any(argument in ("-h", "--help") for argument in argv):
        print(usage())
        return 0
    try:
        operation, modifiers, targets, options = parse(argv)
        if operation == "S":
            return run_sync(modifiers, targets, options)
        if operation == "R":
            return run_remove(modifiers, targets, options)
        if operation == "Q":
            return run_query(modifiers, targets, options)
        return run_upgrade(targets, options)
    except (sync.SyncError, PackageError, OSError, tarfile.TarError, tomllib.TOMLDecodeError, re.error) as error:
        tui.error(str(error))
        return 1
    except KeyboardInterrupt:
        print("\ninterrupted; nothing more was changed", file=sys.stderr)
        return 130
