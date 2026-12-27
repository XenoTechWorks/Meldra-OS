# SPDX-License-Identifier: GPL-2.0-only
"""System states: every Kiln transaction can be undone.

Before a transaction changes or removes packages, Kiln saves a state: the list of every installed package (name,
version, checksum, why it was installed) and, for each package the transaction is about to change or remove, its
files and its database record. The files are saved as hard links, which costs no copying and almost no space:
Kiln replaces a file by writing a new one and renaming it over the old, so the old file lives on through its link
in the state. Space is used only by files a later transaction actually replaced, and only while a state keeps them.

    kiln states              the saved states, newest last
    kiln rollback            undo the last transaction
    kiln rollback N          put the system back as it was before transaction N (undoing N and everything since)

A rollback is a transaction too, with its own state, so it can be undone in turn. The newest KEEP states are kept.

Layout: var/lib/kiln/states/<N>/state.json, and var/lib/kiln/states/<N>/packages/<name>/{record.json,root/...}.
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import shutil
import tarfile
import tempfile
import time

from kiln import tui

STATES = Path("var/lib/kiln/states")
DB_PATH = Path("var/lib/kiln/installed")
KEEP = 10


class StateError(Exception):
    pass


def installed(root: Path) -> dict[str, dict]:
    records = {}
    for path in (root / DB_PATH).glob("*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        records[record["name"]] = record
    return records


def numbers(root: Path) -> list[int]:
    directory = root / STATES
    if not directory.is_dir():
        return []
    return sorted(int(p.name) for p in directory.iterdir() if p.name.isdigit() and (p / "state.json").is_file())


def load(root: Path, number: int) -> dict:
    path = root / STATES / str(number) / "state.json"
    if not path.is_file():
        raise StateError(f"there is no state {number} (`kiln states` lists them)")
    return json.loads(path.read_text(encoding="utf-8"))


def _link_or_copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, target)
    except OSError:          # another file system, or links not allowed: keep a copy instead
        shutil.copy2(source, target)


def save_package(root: Path, record: dict, directory: Path) -> None:
    """Keep a package's files (as hard links) and its database record."""
    store = directory / record["name"]
    if store.exists():
        return
    payload = store / "root"
    payload.mkdir(parents=True)
    for item in record.get("files", []):
        path = root / item["path"]
        target = payload / item["path"]
        if item.get("type") == "symlink":
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(item["target"])
        elif path.is_file() and not path.is_symlink():
            _link_or_copy(path, target)
    (store / "record.json").write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")


def save(root: Path, changing: list[str], command: str, summary: str = "") -> int:
    """Save the state before a transaction that changes or removes the packages named in changing."""
    have = installed(root)
    existing = numbers(root)
    number = (existing[-1] + 1) if existing else 1
    directory = root / STATES / str(number)
    temporary = root / STATES / f".{number}.new"
    if temporary.exists():
        shutil.rmtree(temporary)
    temporary.mkdir(parents=True)
    for name in changing:
        if name in have:
            save_package(root, have[name], temporary / "packages")
    state = {
        "number": number,
        "time": time.strftime("%Y-%m-%d %H:%M", time.localtime()),
        "command": command,
        "summary": summary,
        "packages": {name: {"version": record["version"], "package_sha256": record.get("package_sha256", ""),
                            "reason": record.get("reason", "")} for name, record in sorted(have.items())},
    }
    (temporary / "state.json").write_text(json.dumps(state, indent=1) + "\n", encoding="utf-8")
    temporary.replace(directory)
    prune(root)
    return number


def prune(root: Path, keep: int = KEEP) -> None:
    for number in numbers(root)[:-keep]:
        shutil.rmtree(root / STATES / str(number), ignore_errors=True)


def saved_copy(root: Path, name: str, since: int, entry: dict) -> Path | None:
    """The saved files of name as they were in state since: the first state at or after it that saved name (the
    package was not changed between them) and whose record matches."""
    for number in numbers(root):
        if number < since:
            continue
        store = root / STATES / str(number) / "packages" / name
        if (store / "record.json").is_file():
            record = json.loads((store / "record.json").read_text(encoding="utf-8"))
            if record.get("version") == entry["version"] and \
                    record.get("package_sha256", "") == entry.get("package_sha256", ""):
                return store
            return None
    return None


def plan(root: Path, number: int) -> tuple[list[str], list[str], dict]:
    """(packages to put back, packages to remove, the target state) for a rollback to before transaction number."""
    target = load(root, number)
    have = installed(root)
    wanted = target["packages"]
    restore = [name for name, entry in wanted.items()
               if name not in have or have[name]["version"] != entry["version"]
               or have[name].get("package_sha256", "") != entry.get("package_sha256", "")]
    remove = sorted(name for name in have if name not in wanted)
    missing = [name for name in restore if saved_copy(root, name, number, wanted[name]) is None]
    if missing:
        raise StateError(f"state {number} cannot be restored: no saved copy of {', '.join(sorted(missing))}")
    return restore, remove, target


def _archive(store: Path, record: dict, output: Path) -> None:
    """A package archive of saved files, for Kiln's normal install (which checks and records everything)."""
    manifest = ('[package]\n'
                f'name = {json.dumps(record["name"])}\nversion = {json.dumps(record["version"])}\n'
                f'architecture = "x86_64"\ndependencies = {json.dumps(record.get("dependencies", []))}\n')
    with tarfile.open(output, "w") as archive:
        data = manifest.encode()
        info = tarfile.TarInfo("KILN.toml")
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
        payload = store / "root"
        for path in sorted(payload.rglob("*")):
            archive.inodes = {}       # never store hard links: installs refuse them
            arcname = str(Path("root") / path.relative_to(payload))
            archive.add(path, arcname=arcname, recursive=False)


def clear_identical_leftovers(root: Path, store: Path) -> None:
    """Remove files that no package owns and that are identical to the saved files about to be put back (left
    behind by an older removal), so they do not stop the rollback as file conflicts. Anything else stays."""
    owned = {item["path"] for record in installed(root).values() for item in record.get("files", [])}
    payload = store / "root"
    for saved in payload.rglob("*"):
        if saved.is_symlink() or not saved.is_file():
            continue
        relative = str(saved.relative_to(payload))
        path = root / relative
        if relative in owned or path.is_symlink() or not path.is_file():
            continue
        same = os.path.samefile(path, saved) or path.read_bytes() == saved.read_bytes()
        if same:
            path.unlink()


def order_for_install(names: list[str], dependencies: dict[str, list[str]]) -> list[str]:
    ordered: list[str] = []

    def visit(name: str, path: tuple[str, ...]) -> None:
        if name in ordered or name in path:
            return
        for dependency in dependencies.get(name, []):
            if dependency in names:
                visit(dependency, (*path, name))
        ordered.append(name)

    for name in sorted(names):
        visit(name, ())
    return ordered


def rollback(root: Path, number: int, noconfirm: bool, install, remove, confirm, after) -> bool:
    """install(archive, root, upgrade) and remove(name, root) are Kiln's; after(boot_changed) runs the hooks."""
    restore, removing, target = plan(root, number)
    if not restore and not removing:
        tui.heading(f"The system already matches state {number}")
        return True
    have = installed(root)
    rows = []
    # Old Version is what is installed now, New Version what the rollback puts back.
    for name in sorted(restore):
        rows.append((name, have.get(name, {}).get("version", "(removed since)"), target["packages"][name]["version"]))
    for name in removing:
        rows.append((name, have[name]["version"], "(removed)"))
    tui.heading(f"Rolling back to state {number}: before `{target['command']}` on {target['time']}")
    tui.package_table("Packages", rows, [("Put back", str(len(restore))), ("Remove", str(len(removing)))])
    if not confirm("Proceed with the rollback?", noconfirm):
        tui.note("nothing was changed")
        return False
    # The rollback is a transaction like any other: save the state first, so it can be undone.
    own_state = save(root, [*restore, *removing], f"kiln rollback {number}", f"back to state {number}")
    changed = False
    try:
        stores = {name: saved_copy(root, name, number, target["packages"][name]) for name in restore}
        records = {name: json.loads((store / "record.json").read_text(encoding="utf-8"))
                   for name, store in stores.items() if store}
        order = order_for_install(restore, {name: record.get("dependencies", []) for name, record in records.items()})
        with tempfile.TemporaryDirectory(prefix="kiln-rollback-") as temporary:
            for count, name in enumerate(order, 1):
                store, record = stores[name], records[name]
                clear_identical_leftovers(root, store)
                archive = Path(temporary) / f"{name}.kiln"
                _archive(store, record, archive)
                progress = tui.Progress(f"({count}/{len(order)}) putting back {name} {record['version']}", 1)
                install(archive, root, upgrade=True)
                changed = True
                # The saved record, with the checksums of the files just put back: its package checksum names the
                # original package, so meldra-update compares it correctly.
                written = json.loads((root / DB_PATH / f"{name}.json").read_text(encoding="utf-8"))
                record = {**record, "files": written["files"]}
                (root / DB_PATH / f"{name}.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
                progress.finish()
    except BaseException:
        if not changed:      # nothing was touched: the state saved for this rollback would only be noise
            shutil.rmtree(root / STATES / str(own_state), ignore_errors=True)
        raise
    # Packages installed since the state, those nothing else needs first.
    remaining = set(removing)
    while remaining:
        current = installed(root)
        ready = sorted(name for name in remaining
                       if not any(name in current[other].get("dependencies", []) for other in remaining - {name}))
        if not ready:
            raise StateError(f"could not remove {', '.join(sorted(remaining))}: they depend on each other")
        for name in ready:
            progress = tui.Progress(f"removing {name}", 1)
            remove(name, root)
            progress.finish()
            remaining.discard(name)
    from kiln.sync import BOOT_PACKAGES
    after(bool(BOOT_PACKAGES & (set(restore) | set(removing))))
    tui.heading(f"The system is back to state {number}" + ("" if root != Path("/") else
                "; `kiln rollback` undoes this rollback"))
    return True


def describe(root: Path) -> list[tuple[str, str, str, str]]:
    """(number, time, command, what changed) for each saved state; what changed compares with the next state."""
    rows = []
    numbers_ = numbers(root)
    for index, number in enumerate(numbers_):
        state = load(root, number)
        after = (load(root, numbers_[index + 1])["packages"] if index + 1 < len(numbers_)
                 else {name: {"version": r["version"], "package_sha256": r.get("package_sha256", "")}
              for name, r in installed(root).items()})
        before = state["packages"]
        added = [n for n in after if n not in before]
        gone = [n for n in before if n not in after]
        changed = [n for n in after if n in before and after[n]["version"] != before[n]["version"]]
        parts = []
        if changed:
            parts.append(f"{len(changed)} changed ({', '.join(changed[:3])}{'...' if len(changed) > 3 else ''})")
        if added:
            parts.append(f"{len(added)} added ({', '.join(added[:3])}{'...' if len(added) > 3 else ''})")
        if gone:
            parts.append(f"{len(gone)} removed ({', '.join(gone[:3])}{'...' if len(gone) > 3 else ''})")
        rebuilt = [n for n in after if n in before and n not in changed
                   and after[n].get("package_sha256", "") != before[n].get("package_sha256", "")]
        if rebuilt:
            parts.append(f"{len(rebuilt)} rebuilt ({', '.join(rebuilt[:3])}{'...' if len(rebuilt) > 3 else ''})")
        rows.append((str(number), state["time"], state["command"], "; ".join(parts) or "no change"))
    return rows
