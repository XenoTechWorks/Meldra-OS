# SPDX-License-Identifier: GPL-2.0-only
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import posixpath
import shutil
import tarfile
import tempfile
import tomllib

DB_PATH = Path("var/lib/kiln/installed")


class PackageError(Exception):
    pass


def _safe_members(archive: tarfile.TarFile):
    for member in archive.getmembers():
        path = Path(member.name)
        if path.is_absolute() or ".." in path.parts or member.islnk():
            raise PackageError(f"unsafe archive member: {member.name}")
        if member.issym():
            target = Path(member.linkname)
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(member.name), member.linkname))
            if target.is_absolute() or resolved == ".." or resolved.startswith("../"):
                raise PackageError(f"unsafe archive symlink: {member.name} -> {member.linkname}")
        yield member


def _digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


# Packages are built in someone's home directory, and compilers bake source paths into binaries (__FILE__,
# assertion messages, debug paths). Kiln replaces that directory with a neutral one of exactly the same length, so
# offsets and string lengths in binaries stay valid and no package names the person who built it.
NEUTRAL_PREFIXES = (b"/usr/src/build/", b"/usr/src/meldra/", b"/build/meldra/", b"/usr/src/", b"/build/")
SIGNED_SUFFIXES = (".ko", ".efi", ".EFI")


def neutral_prefix(home: bytes) -> bytes:
    """A path of the same length as home (which ends in "/"), naming no one."""
    for prefix in NEUTRAL_PREFIXES:
        if len(prefix) == len(home):
            return prefix
    if len(home) < len(b"/build/"):
        raise PackageError(f"home directory {home!r} is too short to replace")
    return b"/build" + b"/" * (len(home) - len(b"/build"))


def builder_home() -> bytes | None:
    home = os.environ.get("KILN_BUILDER_HOME") or os.path.expanduser("~")
    if not home or home == "/":
        return None
    return home.rstrip("/").encode() + b"/"


def build(source: Path, output: Path | None = None) -> str:
    """Build a .kiln archive from KILN.toml and a root/ payload. Files are recorded as owned by root, and the
    builder's home directory is replaced in file contents (see neutral_prefix)."""
    manifest_path = source / "KILN.toml"
    payload = source / "root"
    if not manifest_path.is_file() or not payload.is_dir():
        raise PackageError("source needs KILN.toml and a root directory")
    manifest = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    package = manifest.get("package", {})
    name, version = package.get("name"), package.get("version")
    if not name or not version:
        raise PackageError("manifest needs package.name and package.version")
    output = output or Path(f"{name}-{version}.kiln")
    output.parent.mkdir(parents=True, exist_ok=True)
    def preserve_audited_privilege(info: tarfile.TarInfo) -> tarfile.TarInfo:
        # Some staging/install tools normalize modes to 0755.  The package name
        # and exact path must still match the same narrow allowlist enforced at
        # install time before Kiln records a privileged helper in the archive.
        if (name, info.name) in SETUID_ALLOWLIST:
            info.mode |= 0o4000
        info.uid = info.gid = 0           # system files belong to root, not to whoever built them
        info.uname = info.gname = "root"
        return info
    home = builder_home()
    with tarfile.open(output, "w:gz", format=tarfile.PAX_FORMAT) as archive:
        archive.add(manifest_path, arcname="KILN.toml", recursive=False, filter=preserve_audited_privilege)
        for path in sorted(payload.rglob("*")):
            # Installs refuse hard links, so never write any: forgetting the inodes seen so far makes tarfile
            # store every hard-linked file as a full copy (build systems such as e2fsprogs' create them).
            archive.inodes = {}
            arcname = str(Path("root") / path.relative_to(payload))
            if home and path.is_file() and not path.is_symlink():
                data = path.read_bytes()
                if home in data:
                    if path.name.endswith(SIGNED_SUFFIXES):
                        raise PackageError(f"{arcname} is signed but contains the build directory {home.decode()}")
                    info = preserve_audited_privilege(archive.gettarinfo(path, arcname))
                    archive.addfile(info, io.BytesIO(data.replace(home, neutral_prefix(home))))
                    continue
            archive.add(path, arcname=arcname, recursive=False, filter=preserve_audited_privilege)
    return f"built {output} ({_digest(output)})"


# The only files a package may install setuid or setgid, keyed by package name. Each is a small audited helper
# that must run privileged; any other privileged file makes the install fail instead of silently gaining root.
SETUID_ALLOWLIST = frozenset({
    ("polkit", "root/usr/lib/polkit-1/polkit-agent-helper-1"),   # authenticates the user for polkit agents
    ("dbus", "root/usr/libexec/dbus-daemon-launch-helper"),       # starts system bus services on demand
    ("polkit", "root/usr/bin/pkexec"),                            # runs one program as root once polkit agrees
    ("fuse3", "root/usr/bin/fusermount3"),                       # mounts document-portal FUSE filesystems
    ("sudo", "root/usr/bin/sudo"),                               # runs commands as root for the wheel group
    ("linux-pam", "root/usr/sbin/unix_chkpwd"),                  # checks only the caller's own password, for
                                                                 # PAM run as that user (the lock screen)
})


def install(package: Path, root: Path, upgrade: bool = False) -> str:
    """Install a package. With upgrade, an installed version of the same package is replaced: its files may be
    overwritten (each atomically), files the new version no longer has are removed, and a configuration file in
    /etc that was changed locally is kept, the new version going next to it as NAME.kiln-new."""
    with tempfile.TemporaryDirectory(prefix="kiln-") as temporary:
        stage = Path(temporary)
        with tarfile.open(package, "r:*") as archive:
            members = list(_safe_members(archive))
            archive.extractall(stage, members=members, filter="data")
            # Python's data filter clears setuid/setgid bits; they are restored below only for allowlisted files.
            privileged = [m for m in members if m.isfile() and m.mode & 0o6000]
        manifest_path = stage / "KILN.toml"
        if not manifest_path.is_file():
            raise PackageError("package has no KILN.toml")
        manifest = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
        name = manifest.get("package", {}).get("name")
        version = manifest.get("package", {}).get("version")
        if not name or not version or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-+._" for c in name):
            raise PackageError("invalid package name or version")
        payload = stage / "root"
        if not payload.is_dir():
            raise PackageError("package has no root payload")
        for member in privileged:
            if (name, member.name) not in SETUID_ALLOWLIST:
                raise PackageError(f"{name}: setuid/setgid file is not allowlisted: {member.name}")
            (stage / member.name).chmod(member.mode & 0o7777)
        database = root / DB_PATH
        database.mkdir(parents=True, exist_ok=True)
        dependencies = manifest.get("package", {}).get("dependencies", [])
        if not isinstance(dependencies, list) or not all(
            isinstance(item, str) and item for item in dependencies
        ):
            raise PackageError("package.dependencies must be an array of package names")
        missing = [item for item in dependencies if not (database / f"{item}.json").is_file()]
        if missing:
            raise PackageError(f"missing dependencies for {name}: {', '.join(missing)}")
        record_path = database / f"{name}.json"
        old_files: dict[str, dict] = {}
        old_version = None
        old_reason = None
        if record_path.exists():
            if not upgrade:
                raise PackageError(f"{name} is already installed")
            old_record = json.loads(record_path.read_text(encoding="utf-8"))
            old_version = old_record.get("version")
            old_reason = old_record.get("reason")
            old_files = {item["path"]: item for item in old_record.get("files", [])}
        files = []
        kept_config = []
        # Every conflict is found before anything is written, so a refused package changes nothing.
        for source in sorted(p for p in payload.rglob("*") if p.is_file() or p.is_symlink()):
            relative = source.relative_to(payload)
            destination = root / relative
            if (destination.exists() or destination.is_symlink()) and str(relative) not in old_files:
                raise PackageError(f"file conflict: /{relative}")
            if destination.is_dir() and not destination.is_symlink():
                raise PackageError(f"file conflict: /{relative} is a directory")
        # A journal of the paths this install creates that no package owns yet. If the install dies partway,
        # Kiln's recovery (kiln/states.py) removes them, so they do not linger as unowned files.
        partial_path = database / f"{name}.partial"
        created = [str(p.relative_to(payload)) for p in payload.rglob("*")
                   if (p.is_file() or p.is_symlink()) and str(p.relative_to(payload)) not in old_files]
        partial_path.write_text(json.dumps(created) + "\n", encoding="utf-8")
        for source in sorted(p for p in payload.rglob("*") if p.is_file() or p.is_symlink()):
            relative = source.relative_to(payload)
            destination = root / relative
            owned = old_files.get(str(relative))
            if (destination.exists() or destination.is_symlink()) and owned is None:
                raise PackageError(f"file conflict: /{relative}")
            if destination.is_dir() and not destination.is_symlink():
                raise PackageError(f"file conflict: /{relative} is a directory")
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary_destination = destination.with_name(destination.name + ".kiln-tmp")
            if temporary_destination.exists() or temporary_destination.is_symlink():
                temporary_destination.unlink()
            if source.is_symlink():
                target = os.readlink(source)
                temporary_destination.symlink_to(target)
                temporary_destination.replace(destination)
                files.append({"path": str(relative), "type": "symlink", "target": target})
                continue
            if (owned and relative.parts[0] == "etc" and owned.get("type") == "file" and destination.is_file()
                    and not destination.is_symlink() and _digest(destination) != owned.get("sha256")
                    and _digest(destination) != _digest(source)):
                # Changed locally: keep it; the packaged version waits beside it.
                shutil.copy2(source, destination.with_name(destination.name + ".kiln-new"))
                kept_config.append(f"/{relative}")
                files.append({"path": str(relative), "type": "file", "sha256": owned["sha256"]})
                continue
            shutil.copy2(source, temporary_destination)
            temporary_destination.replace(destination)
            files.append({"path": str(relative), "type": "file", "sha256": _digest(destination)})
        # Files the old version had and the new one does not.
        new_paths = {item["path"] for item in files}
        removed = 0
        for path_name, item in old_files.items():
            if path_name in new_paths:
                continue
            path = root / path_name
            if item.get("type") == "symlink":
                if path.is_symlink():
                    path.unlink()
                    removed += 1
            elif path.is_file() and not path.is_symlink():
                if Path(path_name).parts[0] == "etc" and _digest(path) != item.get("sha256"):
                    continue   # a changed configuration file stays
                path.unlink()
                removed += 1
        record = {
            "name": name,
            "version": str(version),
            # The archive's own digest: meldra-update compares it with its index, so a rebuilt package with an
            # unchanged version number is still recognized as new.
            "package_sha256": _digest(package),
            "dependencies": dependencies,
            "files": files,
        }
        if old_reason:
            record["reason"] = old_reason   # explicit, or a dependency (kiln -Rs and -Qdt use it)
        temporary_record = record_path.with_name(record_path.name + ".tmp")
        temporary_record.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        temporary_record.replace(record_path)
        partial_path.unlink(missing_ok=True)
        notes = "".join(f"\n  kept your changed {path}; the new version is {path}.kiln-new" for path in kept_config)
        if old_version is not None:
            return f"upgraded {name} {old_version} -> {version} ({len(files)} files, {removed} removed){notes}"
        return f"installed {name} {version} ({len(files)} files)"


def list_packages(root: Path) -> list[str]:
    database = root / DB_PATH
    if not database.exists():
        return []
    result = []
    for record_path in sorted(database.glob("*.json")):
        record = json.loads(record_path.read_text(encoding="utf-8"))
        result.append(f"{record['name']} {record['version']}")
    return result


def remove(name: str, root: Path) -> str:
    record_path = root / DB_PATH / f"{name}.json"
    if not record_path.exists():
        raise PackageError(f"{name} is not installed")
    users = []
    for candidate in (root / DB_PATH).glob("*.json"):
        candidate_record = json.loads(candidate.read_text(encoding="utf-8"))
        if name in candidate_record.get("dependencies", []):
            users.append(candidate_record["name"])
    if users:
        raise PackageError(f"cannot remove {name}; required by: {', '.join(sorted(users))}")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    # While files are being removed, the record no longer matches them: the journal says so (kiln/states.py).
    partial_path = record_path.with_name(f"{name}.partial")
    partial_path.write_text("[]\n", encoding="utf-8")
    for item in record["files"]:
        path = root / item["path"]
        if item.get("type") == "symlink":
            if path.is_symlink() and os.readlink(path) == item["target"]:
                path.unlink()
        elif path.is_file() and _digest(path) == item["sha256"]:
            path.unlink()
    record_path.unlink()
    partial_path.unlink()
    return f"removed {name}"


def main(argv: list[str] | None = None) -> int:
    import sys
    arguments = sys.argv[1:] if argv is None else argv
    # The word commands below are what the build tools use; everything else is pacman-style (kiln -Syu,
    # kiln -S NAME, kiln -R NAME, kiln -Q...): see kiln/pacman.py.
    words = [argument for number, argument in enumerate(arguments)
             if not argument.startswith("-") and (number == 0 or arguments[number - 1] != "--root")]
    if not words or words[0] not in ("install", "upgrade", "build", "list", "remove"):
        from . import pacman
        return pacman.main(arguments or ["-h"])
    parser = argparse.ArgumentParser(prog="kiln", description="Kiln package manager for Meldra OS")
    parser.add_argument("--root", type=Path, default=Path("/"), help="alternate system root")
    commands = parser.add_subparsers(dest="command", required=True)
    install_parser = commands.add_parser("install")
    install_parser.add_argument("package", type=Path)
    upgrade_parser = commands.add_parser("upgrade", help="install, replacing an installed version")
    upgrade_parser.add_argument("package", type=Path)
    build_parser = commands.add_parser("build")
    build_parser.add_argument("source", type=Path)
    build_parser.add_argument("--output", type=Path)
    commands.add_parser("list")
    remove_parser = commands.add_parser("remove")
    remove_parser.add_argument("name")
    args = parser.parse_args(argv)
    try:
        if args.command == "install": print(install(args.package, args.root))
        elif args.command == "upgrade": print(install(args.package, args.root, upgrade=True))
        elif args.command == "build": print(build(args.source, args.output))
        elif args.command == "list": print("\n".join(list_packages(args.root)))
        elif args.command == "remove": print(remove(args.name, args.root))
    except (PackageError, OSError, tarfile.TarError, tomllib.TOMLDecodeError) as exc:
        parser.error(str(exc))
    return 0
