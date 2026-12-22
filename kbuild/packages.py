# SPDX-License-Identifier: GPL-2.0-only
"""Where Kbuild gets the Meldra packages a recipe builds against, and the sysroot made from them.

Packages come from a local directory of .kiln files (build/packages in a Meldra checkout) or, without one,
from Meldra's signed repository: the index's signature is checked against keys/meldra-update.pub and every
package against the index's SHA-256, exactly as Kiln does on an installed system.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import tarfile
import tomllib

from kiln.cli import PackageError as KilnError, _digest, install
from kiln.sync import SyncError, fetch

REPOSITORY = "https://github.com/XenoTechWorks/Meldra-OS/releases/download/updates/"


class PackageError(Exception):
    pass


def version_key(version: str) -> list:
    return [(0, int(part)) if part.isdigit() else (-1, part) for part in re.split(r"[.+~_-]", version)]


def read_manifest(archive: Path) -> dict:
    with tarfile.open(archive, "r:*") as bundle:
        member = bundle.extractfile("KILN.toml")
        if member is None:
            raise PackageError(f"{archive}: no KILN.toml")
        return tomllib.loads(member.read().decode("utf-8"))["package"]


class Local:
    """A directory of .kiln files; the newest version of each package wins."""

    def __init__(self, directory: Path):
        self.directory = directory
        self.packages: dict[str, tuple[Path, dict]] = {}
        for archive in sorted(directory.glob("*.kiln")):
            meta = read_manifest(archive)
            old = self.packages.get(meta["name"])
            if old is None or version_key(str(meta["version"])) > version_key(str(old[1]["version"])):
                self.packages[meta["name"]] = (archive, meta)

    def describe(self) -> str:
        return f"{len(self.packages)} packages in {self.directory}"

    def version(self, name: str) -> str | None:
        found = self.packages.get(name)
        return str(found[1]["version"]) if found else None

    def dependencies(self, name: str) -> list[str]:
        return list(self.packages[name][1].get("dependencies", []))

    def get(self, name: str) -> Path:
        if name not in self.packages:
            raise PackageError(f"package {name!r} is not in {self.directory}")
        return self.packages[name][0]


class Repository:
    """Meldra's signed online repository, with downloads kept in a cache directory."""

    def __init__(self, url: str, key: Path, cache: Path):
        self.url = url.rstrip("/") + "/"
        self.cache = cache
        cache.mkdir(parents=True, exist_ok=True)
        index, signature = cache / "index.json", cache / "index.json.sig"
        try:
            fetch(self.url + "index.json", index)
            fetch(self.url + "index.json.sig", signature)
        except SyncError as error:
            raise PackageError(str(error)) from error
        result = subprocess.run(["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(key), "-rawin",
                                 "-in", str(index), "-sigfile", str(signature)], capture_output=True, text=True)
        if result.returncode != 0:
            raise PackageError(f"the repository index at {self.url} is not signed by {key}")
        self.index = json.loads(index.read_text(encoding="utf-8"))

    def describe(self) -> str:
        return f"{len(self.index['packages'])} packages in the signed repository (index {self.index['serial']})"

    def version(self, name: str) -> str | None:
        entry = self.index["packages"].get(name)
        return entry["version"] if entry else None

    def dependencies(self, name: str) -> list[str]:
        return list(self.index["packages"][name].get("dependencies", []))

    def get(self, name: str) -> Path:
        entry = self.index["packages"].get(name)
        if entry is None:
            raise PackageError(f"package {name!r} is not in the repository")
        path = self.cache / entry["file"]
        if not (path.is_file() and _digest(path) == entry["sha256"]):
            try:
                fetch(self.url + entry["file"], path, entry["size"], label=f"{name}-{entry['version']}")
            except SyncError as error:
                raise PackageError(str(error)) from error
            if _digest(path) != entry["sha256"]:
                path.unlink()
                raise PackageError(f"{entry['file']} does not match the signed index")
        return path


class Layered:
    """Freshly built packages first, then the usual source: recipes can build on each other's packages."""

    def __init__(self, first: Local, rest: Local | Repository):
        self.first, self.rest = first, rest

    def _pick(self, name: str) -> Local | Repository:
        return self.first if self.first.version(name) is not None else self.rest

    def describe(self) -> str:
        return f"{self.first.describe()}, then {self.rest.describe()}"

    def version(self, name: str) -> str | None:
        return self._pick(name).version(name)

    def dependencies(self, name: str) -> list[str]:
        return self._pick(name).dependencies(name)

    def get(self, name: str) -> Path:
        return self._pick(name).get(name)


def closure(source: Local | Repository | Layered, names: list[str]) -> list[str]:
    """names and everything they depend on, dependencies first."""
    order: list[str] = []
    visiting: set[str] = set()

    def visit(name: str) -> None:
        if name in order or name in visiting:
            return
        if source.version(name) is None:
            raise PackageError(f"package {name!r} is not available ({source.describe()})")
        visiting.add(name)
        for dependency in source.dependencies(name):
            visit(dependency)
        order.append(name)

    for name in names:
        visit(name)
    return order


def make_sysroot(source: Local | Repository, names: list[str], root: Path) -> list[str]:
    """Install names and their dependencies into root; return what was installed."""
    root.mkdir(parents=True)
    order = closure(source, names)
    for name in order:
        try:
            install(source.get(name), root)
        except KilnError as error:
            raise PackageError(f"could not put {name} in the sysroot: {error}") from error
    return order


def library_owners(root: Path) -> dict[str, str]:
    """soname -> the package in root that installed it, from Kiln's records."""
    owners: dict[str, str] = {}
    for record_path in (root / "var/lib/kiln/installed").glob("*.json"):
        record = json.loads(record_path.read_text(encoding="utf-8"))
        for item in record.get("files", []):
            path = item if isinstance(item, str) else item.get("path", "")
            base = Path(path).name
            if ".so" in base:
                owners.setdefault(base, record["name"])
    return owners
