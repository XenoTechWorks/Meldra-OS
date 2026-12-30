#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build the build-machine tools Meldra's package builds need, from the pins in sources.lock.toml.

    tools/build_host_tools.py              # build every tool that is missing
    tools/build_host_tools.py vala nasm    # (re)build these

Each tool goes to build/host-tools/<name>, whose bin folder Kbuild puts first on PATH (kbuild/build.py). They run
on the build machine only and are never part of a Meldra package: nasm (x264, x265, FFmpeg, libvpx, LAME, dav1d),
vala (Vala programs such as GNOME Calculator), gperf and itstool (GNOME app builds), and tsc from npm
(Decibels).
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.build_graphics_packages import source  # noqa: E402

TOOLS = {        # name: (a file the finished tool has, extra configure arguments)
    "nasm": ("bin/nasm", ()),
    "gperf": ("bin/gperf", ()),
    "vala": ("bin/valac", ("--disable-valadoc",)),
    "itstool": ("bin/itstool", ()),
}
HOST_TOOLS = Path("build/host-tools")


def build_tool(name: str, lock: dict, cache: Path) -> None:
    prefix = (HOST_TOOLS / name).resolve()
    shutil.rmtree(prefix, ignore_errors=True)
    with tempfile.TemporaryDirectory(prefix=f"host-{name}-", dir="build") as work:
        tree = source(lock, cache, Path(work))
        top = next(tree.iterdir()) if not (tree / "configure").is_file() else tree
        jobs = str(min(6, os.cpu_count() or 2))
        subprocess.run([str(top / "configure"), f"--prefix={prefix}", *TOOLS[name][1]], cwd=top, check=True)
        subprocess.run(["make", f"-j{jobs}"], cwd=top, check=True)
        subprocess.run(["make", "install"], cwd=top, check=True)
    if not (prefix / TOOLS[name][0]).exists():
        raise SystemExit(f"{name}: {TOOLS[name][0]} is missing after the build")
    print(f"built {name} {lock['version']} into {prefix}")


def build_typescript(lock: dict) -> None:
    """tsc from npm (Decibels): npm checks the package against the registry's integrity hash."""
    prefix = HOST_TOOLS / "typescript"
    subprocess.run(["npm", "install", "--prefix", str(prefix), "--no-audit", "--no-fund", "--ignore-scripts",
                    f"typescript@{lock['version']}"], check=True)
    (prefix / "bin").mkdir(exist_ok=True)
    link = prefix / "bin/tsc"
    link.unlink(missing_ok=True)
    link.symlink_to("../node_modules/.bin/tsc")
    print(f"built typescript {lock['version']} into {prefix.resolve()}")


PYTHON_MODULES = ("pyparsing", "pyelftools")   # pure-Python wheels build scripts import; Kbuild puts the folder on PYTHONPATH


def install_python_module(name: str, lock: dict) -> None:
    import hashlib
    import urllib.request
    import zipfile
    target = HOST_TOOLS / "python-modules"
    target.mkdir(parents=True, exist_ok=True)
    wheel = Path("build/downloads") / Path(lock["url"]).name
    if not wheel.is_file():
        wheel.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(lock["url"], timeout=60) as response:
            wheel.write_bytes(response.read())
    if hashlib.sha256(wheel.read_bytes()).hexdigest() != lock["sha256"]:
        raise SystemExit(f"checksum mismatch: {wheel}")
    with zipfile.ZipFile(wheel) as archive:
        archive.extractall(target)
    print(f"installed {name} {lock['version']} into {target.resolve()}")


PERL_MODULES = {"parse_yapp": "Parse-Yapp"}   # pure-Perl modules; Kbuild puts the folder on PERL5LIB
PERL_SCRIPTS = {"parse_yapp": ("yapp",)}


def install_perl_module(name: str, lock: dict) -> None:
    import hashlib
    import tarfile
    import urllib.request
    target = HOST_TOOLS / "perl-modules"
    archive = Path("build/downloads") / Path(lock["url"]).name
    if not archive.is_file():
        archive.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(lock["url"], timeout=60) as response:
            archive.write_bytes(response.read())
    if hashlib.sha256(archive.read_bytes()).hexdigest() != lock["sha256"]:
        raise SystemExit(f"checksum mismatch: {archive}")
    top = f"{PERL_MODULES[name]}-{lock['version']}/"
    prefix = top + "lib/"
    with tarfile.open(archive) as bundle:
        for member in bundle.getmembers():
            if member.isfile() and member.name.startswith(prefix) and member.name.endswith(".pm"):
                destination = target / member.name[len(prefix):]
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(bundle.extractfile(member).read())
            elif member.isfile() and member.name in (top + script for script in PERL_SCRIPTS.get(name, ())):
                # Its command (yapp), on Kbuild's PATH through build/host-tools/perl-modules/bin.
                destination = target / "bin" / Path(member.name).name
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(bundle.extractfile(member).read())
                destination.chmod(0o755)
    print(f"installed {PERL_MODULES[name]} {lock['version']} into {target.resolve()}")


def main(argv: list[str]) -> int:
    locks = tomllib.loads(Path("sources.lock.toml").read_text(encoding="utf-8"))["host_tools"]
    names = argv or [name for name, (marker, _) in TOOLS.items() if not (HOST_TOOLS / name / marker).exists()]
    if not argv and not (HOST_TOOLS / "typescript/bin/tsc").exists():
        names.append("typescript")
    if not argv:
        names += [name for name in PYTHON_MODULES
                  if not (HOST_TOOLS / "python-modules" / {"pyelftools": "elftools"}.get(name, name)).exists()]
        if not (HOST_TOOLS / "perl-modules").exists():
            names += list(PERL_MODULES)
    for name in names:
        if name in PERL_MODULES:
            install_perl_module(name, locks[name])
            continue
        if name in PYTHON_MODULES:
            install_python_module(name, locks[name])
            continue
        if name == "typescript":
            build_typescript(locks["typescript"])
            continue
        if name not in TOOLS:
            raise SystemExit(f"unknown tool {name}; known: {', '.join(TOOLS)}")
        build_tool(name, locks[name], Path("build/downloads"))
    if not names:
        print("every host tool is built")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
