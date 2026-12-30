# SPDX-License-Identifier: GPL-2.0-only
"""Kiln's repository side: Meldra's signed package repository, and transactions that install, upgrade and remove
packages from it with their dependencies.

How it is trusted:
  * The repository publishes index.json and index.json.sig, an Ed25519 signature made with Meldra's update key.
    The public key is /usr/share/meldra/update-key.pub; an index that does not verify is refused, and the copy
    kept in /var/lib/kiln/sync is verified again each time it is read.
  * The index carries a serial number that only grows. An index older than the newest one this system has seen
    is refused, so a mirror cannot hold a system back on old packages.
  * Each package's SHA-256 and size are in the signed index; a download that does not match is refused, and
    every package is downloaded and verified before the first one is installed.
  * A package counts as changed when its version, or its archive digest, differs from what Kiln recorded.

After a transaction the caches built from installed files are refreshed (GSettings schemas, MIME types, image
loaders, icons, fonts, the linker cache), and a new kernel or early-boot image is copied to the EFI system
partition. The repository address is `url` in /etc/meldra/update.conf.
"""

from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

from . import states, tui
from .cli import DB_PATH, PackageError, _digest, install, remove

CONFIG = Path("etc/meldra/update.conf")
PUBLIC_KEY = Path("usr/share/meldra/update-key.pub")
SYNC = Path("var/lib/kiln/sync")
CACHE = Path("var/cache/kiln")
# meldra-update kept the serial of the last index it applied here; it still counts against going back.
OLD_STATE = Path("var/lib/meldra-update/state.json")
LOCK = Path("run/kiln.lock")
BOOT_CONFIG = Path("etc/meldra/boot.conf")
# Packages that change what the computer boots.
BOOT_PACKAGES = frozenset({"linux", "meldra-crypt-initramfs", "meldra-boot", "microcode", "meldra-uki"})
# Removing any of these leaves a system that cannot start, log in or repair itself.
ESSENTIAL = frozenset({
    "bash", "busybox", "coreutils", "dbus", "elogind", "eudev", "glibc", "greetd", "hearth", "kiln", "linux",
    "linux-firmware", "linux-modules", "linux-pam", "meldra-boot", "meldra-crypt-initramfs", "meldra-session",
    "meldra-update", "microcode", "openssl", "python", "util-linux",
})


class SyncError(Exception):
    pass


def command_line() -> str:
    """The command that started this transaction, as it is shown in `kiln states`."""
    return "kiln " + " ".join(sys.argv[1:]) if sys.argv[1:] else "kiln"


def say(text: str) -> None:
    tui.heading(text)


# --- configuration and the signed index ---

def repository_url(root: Path) -> str:
    values = {}
    config = root / CONFIG
    if config.is_file():
        for line in config.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    if not values.get("url"):
        raise SyncError(f"no repository: set url in /{CONFIG}")
    return values["url"].rstrip("/") + "/"


def fetch(url: str, destination: Path, expected_size: int | None = None, label: str | None = None,
          label_width: int = 0) -> None:
    """Download url to destination; with a label, show a progress bar."""
    request = urllib.request.Request(url, headers={"User-Agent": "kiln/1"})
    temporary = destination.with_name(destination.name + ".part")
    progress = None
    try:
        with urllib.request.urlopen(request, timeout=60) as response, temporary.open("wb") as output:
            if label:
                total = expected_size or int(response.headers.get("Content-Length") or 0)
                progress = tui.Progress(label, total, show_bytes=True, label_width=label_width)
            copied = 0
            while block := response.read(1 << 16):
                copied += len(block)
                if expected_size is not None and copied > expected_size:
                    raise SyncError(f"{url}: larger than the index says")
                output.write(block)
                if progress:
                    progress.update(copied)
        if progress:
            progress.finish()
    except OSError as error:
        if progress and tui.INTERACTIVE:
            print()
        temporary.unlink(missing_ok=True)
        raise SyncError(f"could not download {url}: {error}") from error
    temporary.replace(destination)


def verify(root: Path, index: Path, signature: Path) -> dict:
    key = root / PUBLIC_KEY
    if not key.is_file():
        raise SyncError(f"the repository key /{PUBLIC_KEY} is missing")
    result = subprocess.run(["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(key), "-rawin",
                             "-in", str(index), "-sigfile", str(signature)], capture_output=True, text=True)
    if result.returncode != 0:
        raise SyncError("the repository index is not signed by Meldra's update key; nothing was changed")
    data = json.loads(index.read_text(encoding="utf-8"))
    if data.get("format") != 1 or not isinstance(data.get("packages"), dict) or not isinstance(data.get("serial"), int):
        raise SyncError("the repository index has an unknown format")
    return data


def newest_serial(root: Path) -> int:
    serials = [0]
    for path in (root / OLD_STATE, root / SYNC / "index.json"):
        try:
            serials.append(int(json.loads(path.read_text(encoding="utf-8"))["serial"]))
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return max(serials)


def refresh(root: Path) -> dict:
    """Download the index and its signature, verify them, and keep them as the local copy (-Sy)."""
    url = repository_url(root)
    sync = root / SYNC
    sync.mkdir(parents=True, exist_ok=True)
    say("Synchronizing package databases...")
    with tempfile.TemporaryDirectory(prefix="kiln-sync-", dir=sync) as temporary:
        index, signature = Path(temporary) / "index.json", Path(temporary) / "index.json.sig"
        fetch(url + "index.json", index, label="meldra")
        fetch(url + "index.json.sig", signature)
        data = verify(root, index, signature)
        last = newest_serial(root)
        if data["serial"] < last:
            raise SyncError(f"the repository offers index {data['serial']}, older than index {last} this system "
                            "already has; refusing to go back")
        os.replace(signature, sync / "index.json.sig")
        os.replace(index, sync / "index.json")
    tui.note(f"meldra is at index {data['serial']} ({len(data['packages'])} packages, signature verified)")
    return data


def local_index(root: Path) -> dict:
    """The index from the last -Sy, verified again."""
    sync = root / SYNC
    if not (sync / "index.json").is_file():
        if root == Path("/") and os.geteuid() != 0:
            raise SyncError("no copy of the repository yet: run sudo kiln -Sy first")
        return refresh(root)   # the first time, fetch it rather than make people ask
    return verify(root, sync / "index.json", sync / "index.json.sig")


# --- what is installed ---

def installed(root: Path) -> dict[str, dict]:
    records = {}
    for path in (root / DB_PATH).glob("*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        records[record["name"]] = record
    return records


def changed(entry: dict, record: dict) -> bool:
    return entry["version"] != record.get("version") or bool(
        record.get("package_sha256") and entry["sha256"] != record["package_sha256"])


def set_reason(root: Path, name: str, reason: str) -> None:
    path = root / DB_PATH / f"{name}.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    if record.get("reason") == reason:
        return
    record["reason"] = reason
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


# --- planning ---

def resolve(index: dict, have: dict[str, dict], targets: list[str], upgrade: bool, needed: bool = False) -> list[str]:
    """Packages to download and install, dependencies first: the targets (unless --needed and already current),
    every installed package that changed when upgrading, and anything those need that is not installed."""
    packages = index["packages"]
    wanted = set()
    for name in targets:
        if name not in packages:
            raise SyncError(f"target not found: {name}")
        if needed and name in have and not changed(packages[name], have[name]):
            tui.warning(f"{name}-{have[name]['version']} is up to date -- skipping")
            continue
        wanted.add(name)
    if upgrade:
        wanted |= {name for name, record in have.items() if name in packages and changed(packages[name], record)}
    pending = list(wanted)
    while pending:
        for dependency in packages[pending.pop()].get("dependencies", []):
            if dependency not in packages:
                raise SyncError(f"the repository lacks {dependency}, which is needed")
            if dependency not in wanted and (dependency not in have or changed(packages[dependency], have[dependency])):
                wanted.add(dependency)
                pending.append(dependency)
    ordered, visiting = [], set()

    def visit(name: str) -> None:
        if name in ordered or name in visiting:
            return
        visiting.add(name)
        for dependency in packages[name].get("dependencies", []):
            if dependency in wanted:
                visit(dependency)
        ordered.append(name)

    for name in sorted(wanted):
        visit(name)
    return ordered


def removal_order(have: dict[str, dict], targets: list[str], recursive: bool) -> list[str]:
    """Targets and, with -s, the dependencies they pulled in that nothing else needs, dependents first."""
    for name in targets:
        if name not in have:
            raise SyncError(f"target not found: {name}")
        if name in ESSENTIAL:
            raise SyncError(f"{name} is part of the base system; removing it would leave Meldra unable to start")
    leaving = set(targets)
    if recursive:
        grew = True
        while grew:
            grew = False
            staying = [record for name, record in have.items() if name not in leaving]
            needed = {dependency for record in staying for dependency in record.get("dependencies", [])}
            for name in list(leaving):
                for dependency in have[name].get("dependencies", []):
                    if (dependency not in leaving and dependency not in needed and dependency not in ESSENTIAL
                            and have.get(dependency, {}).get("reason") == "dependency"):
                        leaving.add(dependency)
                        grew = True
    users = {name for name, record in have.items() if name not in leaving
             and leaving & set(record.get("dependencies", []))}
    if users:
        needs = sorted(f"{user} (needs {', '.join(sorted(leaving & set(have[user]['dependencies'])))})"
                       for user in users)
        raise SyncError("removing these would break: " + "; ".join(needs))
    ordered, visiting = [], set()

    def visit(name: str) -> None:
        if name in ordered or name in visiting:
            return
        visiting.add(name)
        for user, record in have.items():
            if user in leaving and name in record.get("dependencies", []):
                visit(user)
        ordered.append(name)

    for name in sorted(leaving):
        visit(name)
    return ordered


# --- transactions ---

def confirm(question: str, noconfirm: bool) -> bool:
    if noconfirm:
        return True
    if not sys.stdin.isatty():
        raise SyncError("not a terminal: add --noconfirm to go ahead without asking")
    return tui.ask(question)


def show_plan(root: Path, index: dict, names: list[str], have: dict[str, dict]) -> None:
    rows = []
    for name in names:
        entry = index["packages"][name]
        old = have.get(name, {}).get("version", "")
        new = entry["version"] if old != entry["version"] else f"{entry['version']} (rebuilt)"
        rows.append((name, old, new))
    cache = root / CACHE
    download = sum(index["packages"][name]["size"] for name in names
                   if not (cache / index["packages"][name]["file"]).is_file())
    tui.package_table("Packages", rows, [("Total Download Size", tui.size(download)),
                                         ("New Packages", str(sum(1 for _, old, _ in rows if not old))),
                                         ("Upgraded or Rebuilt", str(sum(1 for _, old, _ in rows if old)))])


def lock(root: Path):
    path = root / LOCK
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as error:
        handle.close()
        raise SyncError("another kiln is changing packages; wait for it to finish") from error
    # No other kiln runs now, so a transaction still marked as running was cut off: undo it before going on.
    try:
        states.recover_interrupted(root)
    except BaseException:
        handle.close()
        raise
    return handle


def install_from_repository(root: Path, index: dict, names: list[str], explicit: set[str], noconfirm: bool) -> bool:
    have = installed(root)
    if not names:
        say("there is nothing to do")
        return True
    show_plan(root, index, names, have)
    if not confirm("Proceed with installation?", noconfirm):
        say("nothing was changed")
        return False
    url = repository_url(root)
    cache = root / CACHE
    cache.mkdir(parents=True, exist_ok=True)
    downloads = []
    say("Retrieving packages...")
    column = max(len(f"{name}-{index['packages'][name]['version']}") for name in names)
    for number, name in enumerate(names, 1):
        entry = index["packages"][name]
        path = cache / entry["file"]
        if not (path.is_file() and _digest(path) == entry["sha256"]):
            fetch(url + entry["file"], path, entry["size"], label=f"{name}-{entry['version']}", label_width=column)
        downloads.append(path)
    # Everything is downloaded and verified before the first package is touched.
    say("Checking package integrity...")
    progress = tui.Progress("checking signed checksums", len(names))
    for name, path in zip(names, downloads):
        entry = index["packages"][name]
        if path.stat().st_size != entry["size"] or _digest(path) != entry["sha256"]:
            path.unlink(missing_ok=True)
            if tui.INTERACTIVE:
                print()
            raise SyncError(f"{entry['file']} does not match the signed index; nothing was installed")
        progress.advance(1)
    progress.finish()
    # Save the state first, so `kiln rollback` can undo this transaction.
    state = states.save(root, [name for name in names if name in have], command_line(),
                        f"{len([n for n in names if n in have])} upgraded, "
                        f"{len([n for n in names if n not in have])} installed")
    say("Processing package changes...")
    notes = []
    labels = [f"({number}/{len(names)}) {'upgrading' if name in have else 'installing'} {name}"
              for number, name in enumerate(names, 1)]
    column = max(len(label) for label in labels)
    # If a package fails, or the upgrade is interrupted, every package is put back as it was (kiln/states.py).
    with states.guarded(root, state):
        for label, name, path in zip(labels, names, downloads):
            progress = tui.Progress(label, 1, label_width=column)
            try:
                notes += [line.strip() for line in install(path, root, upgrade=True).splitlines()[1:]]
            except PackageError as error:
                raise SyncError(f"{name}: {error}") from error
            progress.finish()
            if name in explicit:
                set_reason(root, name, "explicit")
            elif name not in have:
                set_reason(root, name, "dependency")
    for line in notes:
        tui.warning(line)
    for path in downloads:
        path.unlink(missing_ok=True)
    after_transaction(root, boot_changed=bool(BOOT_PACKAGES & set(names)))
    return True


def remove_packages(root: Path, targets: list[str], recursive: bool, noconfirm: bool) -> bool:
    have = installed(root)
    names = removal_order(have, targets, recursive)
    files = sum(len(have[name].get("files", [])) for name in names)
    tui.package_table("Packages", [(name, have[name]["version"], "") for name in names],
                      [("Files to Remove", str(files))])
    if not confirm("Do you want to remove these packages?", noconfirm):
        say("nothing was changed")
        return False
    state = states.save(root, names, command_line(), f"{len(names)} removed")
    say("Processing package changes...")
    column = max(len(f"({len(names)}/{len(names)}) removing {name}") for name in names)
    with states.guarded(root, state):
        for number, name in enumerate(names, 1):
            progress = tui.Progress(f"({number}/{len(names)}) removing {name}", 1, label_width=column)
            try:
                remove(name, root)
            except PackageError as error:
                raise SyncError(f"{name}: {error}") from error
            progress.finish()
    after_transaction(root, boot_changed=False)
    return True


# --- after a transaction ---

def after_transaction(root: Path, boot_changed: bool) -> None:
    if root != Path("/"):
        return
    say("Running post-transaction hooks...")
    refresh_caches()
    if boot_changed:
        update_boot_files()
        # A new kernel deserves a try even if the last one fell back to the previous kernel (mantle/boot.py).
        if Path("/usr/bin/mantle").is_file():
            subprocess.run(["/usr/bin/mantle", "boot-reset"], check=False)
            # The menu chainloads the signed unified kernel images once they are there (mantle/boot.py).
            subprocess.run(["/usr/bin/mantle", "apply", "--only", "boot", "--yes"], check=False)
        tui.warning("a new kernel is in place: restart to use it")


def refresh_caches() -> None:
    steps = [
        (["/usr/bin/glib-compile-schemas", "/usr/share/glib-2.0/schemas"], "/usr/share/glib-2.0/schemas"),
        (["/usr/bin/update-mime-database", "/usr/share/mime"], "/usr/share/mime"),
        (["/usr/bin/gdk-pixbuf-query-loaders", "--update-cache"], "/usr/lib/gdk-pixbuf-2.0"),
        (["/usr/bin/update-desktop-database", "-q", "/usr/share/applications"], "/usr/share/applications"),
        (["/usr/bin/fc-cache", "-s"], "/usr/share/fonts"),
        (["/sbin/ldconfig"], "/etc/ld.so.conf"),
    ]
    for command, needs in steps:
        if Path(command[0]).is_file() and Path(needs).exists():
            subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for theme in Path("/usr/share/icons").glob("*/index.theme"):
        if Path("/usr/bin/gtk-update-icon-cache").is_file():
            subprocess.run(["/usr/bin/gtk-update-icon-cache", "-q", "-f", str(theme.parent)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def replace_file(source: Path, target: Path) -> None:
    """Copy so that a power cut leaves either the old file or the new one, never half of one."""
    shutil.copy2(source, target.with_name(target.name + ".new"))
    os.replace(target.with_name(target.name + ".new"), target)


def copy_boot_files(esp: Path, fallback_loader: bool) -> None:
    meldra = esp / "EFI/Meldra"
    meldra.mkdir(parents=True, exist_ok=True)
    kernel = Path("/boot/vmlinuz")
    if not (meldra / "grubx64.efi").is_file():
        # Systems installed before the Secure Boot chain: firmware starts the kernel itself.
        replace_file(kernel, meldra / "meldra.efi")
        replace_file(Path("/usr/lib/meldra/crypt-root-initramfs.img"), meldra / "initrd.img")
        if fallback_loader and (esp / "EFI/BOOT").is_dir():
            replace_file(kernel, esp / "EFI/BOOT/BOOTX64.EFI")
        return
    # The kernel that started this system stays as GRUB's "previous kernel" entry until the next kernel update.
    current = meldra / "vmlinuz"
    if current.is_file() and current.read_bytes() != kernel.read_bytes():
        replace_file(current, meldra / "vmlinuz.old")
    replace_file(kernel, current)
    for source, name in ((Path("/usr/lib/meldra/crypt-root-initramfs.img"), "initrd.img"),
                         (Path("/boot/ucode.img"), "ucode.img")):
        if source.is_file():
            replace_file(source, meldra / name)
    # Signed unified kernel images (meldra-uki): the one that started this system becomes the previous one too.
    images = Path("/usr/lib/meldra/uki")
    if (images / "meldra-uki.efi").is_file():
        current_image = meldra / "meldra-uki.efi"
        if current_image.is_file() and current_image.read_bytes() != (images / "meldra-uki.efi").read_bytes():
            replace_file(current_image, meldra / "meldra-uki.efi.old")
        for name in ("meldra-uki.efi", "meldra-uki-recovery.efi"):
            if (images / name).is_file():
                replace_file(images / name, meldra / name)
    boot = Path("/usr/lib/meldra/boot")
    for source, name in (("BOOTX64.EFI", "shimx64.efi"), ("mmx64.efi", "mmx64.efi"), ("grubx64.efi", "grubx64.efi")):
        if (boot / source).is_file():
            replace_file(boot / source, meldra / name)
            if fallback_loader and (esp / "EFI/BOOT").is_dir():
                replace_file(boot / source, esp / "EFI/BOOT" / source)


def update_boot_files() -> None:
    """Copy the kernel, early-boot images and boot chain to the EFI system partition the installer recorded."""
    config = Path("/") / BOOT_CONFIG
    if not config.is_file():
        say(f"a new kernel is installed, but /{BOOT_CONFIG} does not say where the EFI system partition is; "
            "copy /boot/vmlinuz to it yourself")
        return
    settings = dict(line.split("=", 1) for line in config.read_text(encoding="utf-8").split() if "=" in line)
    device = Path("/dev/disk/by-partuuid") / settings.get("esp_partuuid", "")
    if not settings.get("esp_partuuid") or not device.exists():
        result = subprocess.run(["blkid", "-t", f"PARTUUID={settings.get('esp_partuuid', '')}", "-o", "device"],
                                capture_output=True, text=True)
        device = Path(result.stdout.strip()) if result.returncode == 0 and result.stdout.strip() else None
    if device is None:
        raise SyncError("the EFI system partition was not found; the new kernel is not in place yet")
    with tempfile.TemporaryDirectory(prefix="kiln-esp-") as mountpoint:
        subprocess.run(["mount", "-t", "vfat", str(device), mountpoint], check=True)
        try:
            copy_boot_files(Path(mountpoint), settings.get("fallback_loader") == "yes")
        finally:
            subprocess.run(["umount", mountpoint], check=False)


# --- queries ---

def search(index: dict, have: dict[str, dict], patterns: list[str]) -> list[str]:
    expressions = [re.compile(pattern, re.IGNORECASE) for pattern in patterns]
    lines = []
    for name in sorted(index["packages"]):
        if all(expression.search(name) for expression in expressions):
            entry = index["packages"][name]
            mark = ""
            if name in have:
                mark = " " + tui.paint("[installed]" if have[name]["version"] == entry["version"] else
                                       f"[installed: {have[name]['version']}]", tui.BOLD, tui.CYAN)
            lines.append(f"{tui.paint('meldra/', tui.BOLD, tui.BLUE)}{tui.paint(name, tui.BOLD)} "
                         f"{tui.paint(entry['version'], tui.BOLD, tui.GREEN)}{mark}")
    return lines


def info(name: str, entry: dict | None, record: dict | None) -> str:
    source = entry or record
    if source is None:
        raise SyncError(f"package '{name}' was not found")
    fields = [("Name", name), ("Version", source["version"])]
    dependencies = source.get("dependencies", [])
    fields.append(("Depends On", "  ".join(dependencies) if dependencies else "None"))
    if entry:
        fields.append(("Download Size", f"{entry['size'] / 1e6:.2f} MB"))
        fields.append(("Status", "installed" if record else "not installed"))
    if record:
        fields.append(("Install Reason", "Installed as a dependency for another package"
                       if record.get("reason") == "dependency" else "Explicitly installed"))
        fields.append(("Files", str(len(record.get("files", [])))))
    width = max(len(key) for key, _ in fields)
    return "\n".join(f"{tui.paint(f'{key:<{width}}', tui.BOLD)} : {value}" for key, value in fields)


def owner(root: Path, have: dict[str, dict], path: str) -> str:
    target = Path(os.path.normpath(os.path.abspath(path)))
    if root != Path("/") and target.is_relative_to(root.resolve()):
        target = target.relative_to(root.resolve())
    target = str(target).lstrip("/")
    for name, record in sorted(have.items()):
        if any(item["path"] == target for item in record.get("files", [])):
            return f"/{target} is owned by {name} {record['version']}"
    raise SyncError(f"no package owns /{target}")


def orphans(have: dict[str, dict]) -> list[str]:
    needed = {dependency for record in have.values() for dependency in record.get("dependencies", [])}
    return sorted(name for name, record in have.items()
                  if record.get("reason") == "dependency" and name not in needed)


def touch_state(root: Path, serial: int) -> None:
    """Keep meldra-update's record of the last index applied current (for `meldra-update status`)."""
    path = root / OLD_STATE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"serial": serial, "applied": int(time.time())}, indent=2) + "\n", encoding="utf-8")
