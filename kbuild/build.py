# SPDX-License-Identifier: GPL-2.0-only
"""Build one recipe into a .kiln package.

The steps: fetch and verify the source, unpack it, apply the recipe's patches, make a sysroot of the Meldra
packages it needs, run the build system against that sysroot, install into a staging directory, check the
result (sealed checks), and pack it with Kiln. Each build gets a log; only the steps are shown on screen.

Sealed checks, so a package that would break on Meldra is never written:
- every program and library uses Meldra's loader and finds each library it needs in the package itself or
  in the sysroot (never on the build machine);
- each of those libraries comes from a package the recipe lists in `dependencies` (or one they pull in), so
  installing the package installs everything it needs;
- the files named in `expect` exist, and nothing is installed under usr/local or outside the usual places.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import time

from kiln import tui
from kiln.cli import _digest, build as pack
from kiln.sync import SyncError, fetch
from kbuild.packages import Local, PackageError, Repository, closure, library_owners, make_sysroot
from kbuild.recipe import Recipe

LOADER = "/lib64/ld-linux-x86-64.so.2"
TOP_LEVEL = {"usr", "etc", "var", "opt", "lib", "lib64", "bin", "sbin"}
TOOLS = {"meson": ("meson", "ninja"), "cmake": ("cmake", "ninja"), "autotools": ("make",), "make": ("make",),
         "script": ("sh",)}


class BuildError(Exception):
    def __init__(self, message: str, log: Path | None = None):
        super().__init__(message)
        self.log = log


@dataclass
class Settings:
    work: Path              # build/kbuild/work: sources, sysroots and staging (removed after a good build)
    sources: Path           # build/kbuild/sources: downloaded archives
    logs: Path              # build/kbuild/logs
    output: Path            # where the .kiln goes
    packages: Local | Repository
    jobs: int = os.cpu_count() or 2
    keep: bool = False      # keep the work directory after a successful build


class Log:
    """Command output goes to the log file; on a terminal the latest line is shown under the current step."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.stream = path.open("w", encoding="utf-8")
        self.tail: deque[str] = deque(maxlen=25)

    def write(self, text: str) -> None:
        self.stream.write(text)
        self.stream.flush()

    def run(self, command: list[str], cwd: Path, env: dict[str, str]) -> None:
        self.write(f"\n$ {shlex.join(command)}\n")
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, text=True, errors="replace")
        assert process.stdout is not None
        last = 0.0
        for line in process.stdout:
            self.stream.write(line)
            self.tail.append(line.rstrip("\n"))
            if tui.INTERACTIVE and time.monotonic() - last > 0.1:
                last = time.monotonic()
                text = line.strip().replace("\t", " ")[: tui.width() - 6]
                print(f"\r\033[K    {tui.paint(text, tui.GREY)}", end="", flush=True)
        status = process.wait()
        self.stream.flush()
        if tui.INTERACTIVE:
            print("\r\033[K", end="", flush=True)
        if status != 0:
            raise BuildError(f"{command[0]} failed (exit {status})", self.path)

    def close(self) -> None:
        self.stream.close()


def step(text: str) -> None:
    print(f"  {tui.paint('->', tui.BOLD, tui.CYAN)} {text}", flush=True)


def missing_tools(recipe: Recipe) -> list[str]:
    needed = list(TOOLS[recipe.system]) + ["gcc", "readelf", "patch", "strip"]
    return [tool for tool in needed if shutil.which(tool) is None]


# --- source ---

def fetch_source(recipe: Recipe, settings: Settings) -> Path:
    settings.sources.mkdir(parents=True, exist_ok=True)
    archive = settings.sources / f"{recipe.name}-{recipe.version}--{recipe.url.rsplit('/', 1)[-1]}"
    if archive.is_file() and _digest(archive) == recipe.sha256:
        return archive
    try:
        fetch(recipe.url, archive, label=f"{recipe.name}-{recipe.version} source")
    except SyncError as error:
        raise BuildError(str(error)) from error
    actual = _digest(archive)
    if actual != recipe.sha256:
        archive.unlink()
        raise BuildError(f"the source does not match source.sha256 in the recipe:\n"
                         f"  expected {recipe.sha256}\n  got      {actual}\n"
                         "  If upstream really published a new archive, check it, then update the recipe.")
    return archive


def unpack(archive: Path, destination: Path) -> Path:
    destination.mkdir(parents=True)
    with tarfile.open(archive, "r:*") as bundle:
        # Absolute symlinks point at the maintainer's machine and nothing here; the data filter refuses the rest.
        members = [m for m in bundle.getmembers() if not (m.issym() and m.linkname.startswith("/"))]
        bundle.extractall(destination, members=members, filter="data")
    entries = list(destination.iterdir())
    return entries[0] if len(entries) == 1 and entries[0].is_dir() else destination


# --- the build environment ---

def sysroot_flags(sysroot: Path) -> list[str]:
    """Compiler arguments that keep a build inside the sysroot. --sysroot alone is not enough with a compiler
    built without sysroot support (most distributions' gcc): its own library folder, which is the build
    machine's /usr/lib, is searched before the sysroot's, and its start files (crt1.o, crti.o) come from the
    build machine too. -B and -L put the sysroot's first."""
    root = sysroot.resolve()
    return [f"--sysroot={root}", f"-B{root}/usr/lib64/", f"-L{root}/usr/lib", f"-L{root}/usr/lib64",
            f"-L{root}/lib64"]


def environment(recipe: Recipe, sysroot: Path, jobs: int) -> dict[str, str]:
    root = str(sysroot.resolve())
    link = f"-Wl,-rpath-link,{root}/usr/lib -Wl,-rpath-link,{root}/usr/lib64 -Wl,-rpath-link,{root}/lib64"
    flags = " ".join(sysroot_flags(sysroot))
    env = {
        **{key: value for key, value in os.environ.items() if not key.startswith(("PKG_CONFIG", "LD_"))},
        "CC": f"gcc {flags}", "CXX": f"g++ {flags}",
        "CFLAGS": "-O2 -pipe", "CXXFLAGS": "-O2 -pipe", "LDFLAGS": link,
        "PKG_CONFIG_SYSROOT_DIR": root,
        "PKG_CONFIG_LIBDIR": f"{root}/usr/lib/pkgconfig:{root}/usr/lib64/pkgconfig:{root}/usr/share/pkgconfig",
        "GETTEXTDATADIRS": f"{root}/usr/share/gettext",
        "SYSROOT": root, "JOBS": str(jobs), "MAKEFLAGS": f"-j{jobs}",
        "LC_ALL": "C", "SOURCE_DATE_EPOCH": "1700000000",
    }
    env.update({key: value.replace("{sysroot}", root) for key, value in recipe.environment.items()})
    return env


def target_runner(work: Path, sysroot: Path) -> Path:
    """Runs a program built for Meldra through the sysroot's own loader (configure checks, code generators)."""
    root = sysroot.resolve()
    runner = work / "run-target"
    runner.write_text(f'#!/bin/sh\nexec "{root}{LOADER}" --library-path '
                      f'"{root}/lib64:{root}/usr/lib64:{root}/usr/lib" "$@"\n', encoding="utf-8")
    runner.chmod(0o755)
    return runner


def meson_cross(work: Path, sysroot: Path, runner: Path) -> Path:
    root = sysroot.resolve()
    flags = ", ".join(f"'{flag}'" for flag in sysroot_flags(sysroot))
    links = f"'-Wl,-rpath-link,{root}/usr/lib', '-Wl,-rpath-link,{root}/usr/lib64', '-Wl,-rpath-link,{root}/lib64'"
    path = work / "cross.ini"
    path.write_text(
        "[binaries]\n"
        f"c = ['gcc', {flags}]\ncpp = ['g++', {flags}]\n"
        "ar = 'ar'\nstrip = 'strip'\npkg-config = 'pkg-config'\n"
        f"exe_wrapper = ['{runner}']\n"
        "[host_machine]\nsystem = 'linux'\ncpu_family = 'x86_64'\ncpu = 'x86_64'\nendian = 'little'\n"
        f"[built-in options]\nc_link_args = [{links}]\ncpp_link_args = [{links}]\n"
        # Same architecture, different glibc: programs built for Meldra must run through its loader.
        "[properties]\nneeds_exe_wrapper = true\n"
        f"sys_root = '{root}'\n"
        f"pkg_config_libdir = ['{root}/usr/lib/pkgconfig', '{root}/usr/lib64/pkgconfig', '{root}/usr/share/pkgconfig']\n",
        encoding="utf-8")
    return path


def run_build_system(recipe: Recipe, source: Path, work: Path, stage: Path, sysroot: Path, env: dict[str, str],
                     jobs: int, log: Log) -> None:
    build_dir = work / "build"
    build_dir.mkdir()
    runner = target_runner(work, sysroot)
    root = str(sysroot.resolve())
    # Options and install arguments may name the package directory as {destdir} and the sysroot as {sysroot}.
    def fill(values: list[str]) -> list[str]:
        return [value.replace("{destdir}", str(stage)).replace("{sysroot}", root) for value in values]
    options, install_arguments = fill(recipe.options), fill(recipe.install_arguments)
    if recipe.system == "meson":
        cross = meson_cross(work, sysroot, runner)
        step("configuring (meson)")
        log.run(["meson", "setup", "--wrap-mode=nodownload", "--prefix=/usr", "--libdir=lib", "--buildtype=release",
                 "--cross-file", str(cross), *options, str(build_dir), str(source)], work, env)
        step("compiling")
        log.run(["meson", "compile", "-C", str(build_dir), "-j", str(jobs)], work, env)
        step("installing")
        log.run(["meson", "install", "-C", str(build_dir), "--destdir", str(stage)], work, env)
    elif recipe.system == "cmake":
        compile_flags = " ".join(sysroot_flags(sysroot))
        flags = f"{compile_flags} {env['LDFLAGS']}"
        step("configuring (cmake)")
        log.run(["cmake", "-S", str(source), "-B", str(build_dir), "-G", "Ninja",
                 "-DCMAKE_SYSTEM_NAME=Linux", "-DCMAKE_SYSTEM_PROCESSOR=x86_64",
                 "-DCMAKE_C_COMPILER=gcc", "-DCMAKE_CXX_COMPILER=g++",
                 f"-DCMAKE_C_FLAGS={compile_flags} -O2", f"-DCMAKE_CXX_FLAGS={compile_flags} -O2",
                 f"-DCMAKE_EXE_LINKER_FLAGS={flags}", f"-DCMAKE_SHARED_LINKER_FLAGS={flags}",
                 f"-DCMAKE_MODULE_LINKER_FLAGS={flags}", f"-DCMAKE_SYSROOT={root}", f"-DCMAKE_FIND_ROOT_PATH={root}",
                 f"-DCMAKE_CROSSCOMPILING_EMULATOR={runner}",
                 "-DCMAKE_FIND_ROOT_PATH_MODE_PROGRAM=NEVER", "-DCMAKE_FIND_ROOT_PATH_MODE_LIBRARY=ONLY",
                 "-DCMAKE_FIND_ROOT_PATH_MODE_INCLUDE=ONLY", "-DCMAKE_FIND_ROOT_PATH_MODE_PACKAGE=ONLY",
                 "-DCMAKE_INSTALL_PREFIX=/usr", "-DCMAKE_INSTALL_LIBDIR=lib", "-DCMAKE_BUILD_TYPE=Release",
                 *options], work, env)
        step("compiling")
        log.run(["cmake", "--build", str(build_dir), "-j", str(jobs)], work, env)
        step("installing")
        log.run(["cmake", "--install", str(build_dir)], work, {**env, "DESTDIR": str(stage)})
    elif recipe.system == "autotools":
        if not (source / "configure").is_file():
            step("generating configure (autoreconf)")
            log.run(["autoreconf", "-fi"], source, env)
        step("configuring")
        log.run([str(source / "configure"), "--build=x86_64-pc-linux-gnu", "--host=x86_64-unknown-linux-gnu",
                 "--prefix=/usr", "--sysconfdir=/etc", "--localstatedir=/var", "--libdir=/usr/lib",
                 *options], build_dir, env)
        step("compiling")
        log.run(["make", f"-j{jobs}"], build_dir, env)
        step("installing")
        log.run(["make", "install", f"DESTDIR={stage}", *install_arguments], build_dir, env)
    elif recipe.system == "make":
        variables = [f"CC={env['CC']}", f"CFLAGS={env['CFLAGS']}", f"LDFLAGS={env['LDFLAGS']}", "PREFIX=/usr",
                     *options]
        step("compiling (make)")
        log.run(["make", f"-j{jobs}", *variables], source, env)
        step("installing")
        log.run(["make", "install", f"DESTDIR={stage}", *variables, *install_arguments], source, env)
    else:
        step("running the build script")
        script = work / "build.sh"
        script.write_text("set -eu\n" + recipe.script, encoding="utf-8")
        log.run(["sh", str(script)], build_dir,
                {**env, "SRC": str(source), "BUILD": str(build_dir), "DESTDIR": str(stage)})
    if recipe.post_install.strip():
        step("running post-install")
        script = work / "post-install.sh"
        script.write_text("set -eu\n" + recipe.post_install, encoding="utf-8")
        log.run(["sh", str(script)], stage, {**env, "SRC": str(source), "DESTDIR": str(stage)})


# --- sealed checks ---

def is_elf(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    with path.open("rb") as stream:
        return stream.read(4) == b"\x7fELF"


def elf_facts(path: Path) -> tuple[str | None, list[str], bool]:
    """(interpreter, needed libraries, is a shared object) from readelf."""
    headers = subprocess.run(["readelf", "-lhd", "-W", str(path)], capture_output=True, text=True).stdout
    interpreter = None
    needed = []
    for line in headers.splitlines():
        if "Requesting program interpreter:" in line:
            interpreter = line.split(":", 1)[1].strip(" ]")
        elif "(NEEDED)" in line:
            needed.append(line.split("[", 1)[1].rstrip("]"))
    return interpreter, needed, "DYN (" in headers and interpreter is None


def version_needs(path: Path) -> dict[str, set[str]]:
    """library -> the symbol versions path requires from it (readelf's version needs section)."""
    text = subprocess.run(["readelf", "-V", "-W", str(path)], capture_output=True, text=True).stdout
    needs: dict[str, set[str]] = {}
    current = None
    in_needs = False
    for line in text.splitlines():
        if line.startswith("Version needs section"):
            in_needs = True
        elif line.startswith("Version") and "section" in line:
            in_needs = False
        elif in_needs and "File:" in line:
            current = line.split("File:", 1)[1].split()[0]
            needs.setdefault(current, set())
        elif in_needs and current and "Name:" in line:
            needs[current].add(line.split("Name:", 1)[1].split()[0])
    return needs


def version_definitions(path: Path) -> set[str]:
    text = subprocess.run(["readelf", "-V", "-W", str(path)], capture_output=True, text=True).stdout
    defined, in_definitions = set(), False
    for line in text.splitlines():
        if line.startswith("Version definition section"):
            in_definitions = True
        elif line.startswith("Version") and "section" in line:
            in_definitions = False
        elif in_definitions and "Name:" in line:
            defined.add(line.split("Name:", 1)[1].split()[0])
    return defined


def foreign_versions(path: Path, roots: list[Path], cache: dict[Path, set[str]] | None = None) -> list[str]:
    """Symbol versions path needs that the copies of its libraries under roots do not define: the sign of a
    program linked against the build machine's library instead of Meldra's."""
    cache = {} if cache is None else cache
    found = []
    for library, versions in version_needs(path).items():
        candidates = [d / library for root in roots for d in library_dirs(root) if (d / library).exists()]
        if not candidates:
            continue
        target = candidates[0].resolve()
        if target not in cache:
            cache[target] = version_definitions(target)
        missing = sorted(versions - cache[target])
        if missing:
            found.append(f"{library} ({', '.join(missing)})")
    return found


def library_dirs(root: Path) -> list[Path]:
    return [root / "usr/lib", root / "usr/lib64", root / "lib64", root / "lib"]


def seal(recipe: Recipe, stage: Path, sysroot: Path, packages: Local | Repository) -> list[str]:
    """Check the staged package; return warnings, raise BuildError on anything that would break it."""
    problems, warnings = [], []
    if not any(stage.iterdir()):
        raise BuildError("the build installed nothing")
    for item in recipe.expect:
        if not (stage / item).exists() and not (stage / item).is_symlink():
            problems.append(f"expected file is missing: {item}")
    for entry in stage.iterdir():
        if entry.name not in TOP_LEVEL:
            problems.append(f"installed outside the usual places: /{entry.name}")
    if (stage / "usr/local").exists():
        problems.append("installed into /usr/local (Meldra packages use /usr; check the prefix options)")
    owners = library_owners(sysroot)
    own_libraries = {path.name for path in stage.rglob("*.so*")}
    allowed = set(closure(packages, recipe.dependencies)) | {"glibc", recipe.name}
    missing_dependencies: dict[str, set[str]] = {}
    version_cache: dict[Path, set[str]] = {}
    for path in sorted(stage.rglob("*")):
        if not is_elf(path):
            continue
        relative = path.relative_to(stage)
        interpreter, needed, _ = elf_facts(path)
        if interpreter and interpreter != LOADER:
            problems.append(f"{relative} uses the loader {interpreter}, not Meldra's {LOADER}")
        for library in needed:
            if library in own_libraries:
                continue
            if not any((directory / library).exists() for directory in library_dirs(sysroot)):
                problems.append(f"{relative} needs {library}, which no Meldra package in the sysroot provides")
                continue
            owner = owners.get(library, "glibc")
            if owner not in allowed:
                missing_dependencies.setdefault(owner, set()).add(library)
        foreign = foreign_versions(path, [stage, sysroot], version_cache)
        if foreign:
            problems.append(f"{relative} was linked against the build machine's copy of {'; '.join(foreign)}, "
                            "not Meldra's (Meldra's lacks those symbol versions)")
    for owner, libraries in sorted(missing_dependencies.items()):
        problems.append(f"the programs need {', '.join(sorted(libraries))} from {owner}: "
                        f'add "{owner}" to build.dependencies')
    for archive in stage.rglob("*.la"):
        archive.unlink()          # libtool archives name build paths and are useless on an installed system
    if problems:
        raise BuildError("the package failed its checks:\n  " + "\n  ".join(problems))
    return warnings


def strip_debug(stage: Path, log: Log) -> None:
    for path in sorted(stage.rglob("*")):
        if is_elf(path) and not path.name.endswith((".ko", ".efi", ".o")):
            mode = path.stat().st_mode
            path.chmod(mode | 0o200)
            log.run(["strip", "--strip-debug", str(path)], stage, dict(os.environ))
            path.chmod(mode)


def write_manifest(recipe: Recipe, package: Path) -> None:
    def quoted(text: str) -> str:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    dependencies = ", ".join(quoted(item) for item in recipe.dependencies)
    lines = ["[package]", f"name = {quoted(recipe.name)}", f"version = {quoted(recipe.version)}",
             'architecture = "x86_64"', f"dependencies = [{dependencies}]"]
    for key in ("summary", "license", "homepage"):
        if getattr(recipe, key):
            lines.append(f"{key} = {quoted(getattr(recipe, key))}")
    lines.append('built-by = "kbuild"')
    (package / "KILN.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")


# --- the whole build ---

def build(recipe: Recipe, settings: Settings) -> Path:
    missing = missing_tools(recipe)
    if missing:
        raise BuildError(f"this build needs {', '.join(missing)} on the build machine")
    work = settings.work / recipe.name
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    log = Log(settings.logs / f"{recipe.name}-{recipe.version}.log")
    started = time.monotonic()
    try:
        source = work / "source"
        if recipe.url:
            step("fetching the source")
            archive = fetch_source(recipe, settings)
            step(f"unpacking {archive.name.split('--', 1)[-1]}")
            source = unpack(archive, work / "source")
        else:
            source.mkdir()
        for patch in recipe.patches:
            step(f"applying {patch.name}")
            log.run(["patch", "-p1", "--forward", "--batch", "-i", str(patch.resolve())], source, dict(os.environ))
        if recipe.subdirectory:
            source = source / recipe.subdirectory
            if not source.is_dir():
                raise BuildError(f"build.subdirectory {recipe.subdirectory!r} is not in the source")
        step("making the sysroot")
        try:
            installed = make_sysroot(settings.packages, ["glibc", *recipe.dependencies, *recipe.build_dependencies],
                                     work / "sysroot")
        except PackageError as error:
            raise BuildError(str(error)) from error
        log.write(f"sysroot: {' '.join(installed)}\n")
        stage = work / "package/root"
        stage.mkdir(parents=True)
        env = environment(recipe, work / "sysroot", settings.jobs)
        run_build_system(recipe, source, work, stage, work / "sysroot", env, settings.jobs, log)
        step("checking the package")
        for warning in seal(recipe, stage, work / "sysroot", settings.packages):
            tui.warning(warning)
        strip_debug(stage, log)
        write_manifest(recipe, stage.parent)
        settings.output.mkdir(parents=True, exist_ok=True)
        output = settings.output / recipe.archive_name
        step(f"packing {output.name}")
        pack(stage.parent, output)
        log.write(f"\nbuilt {output} in {time.monotonic() - started:.0f} s\n")
    except BuildError as error:
        error.log = error.log or log.path
        log.write(f"\nFAILED: {error}\n")
        raise
    finally:
        log.close()
    if not settings.keep:
        shutil.rmtree(work, ignore_errors=True)
    return output


def last_lines(log: Path, count: int = 12) -> list[str]:
    """What to show when a build fails: the error lines (a parallel build may print them well before the end),
    then the last lines of the log."""
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    errors = [line for line in lines if re.search(r"\berror\b[:\]]|Error \d|ERROR:|fatal", line)][:6]
    tail = lines[-count:]
    return [*errors, "...", *tail] if errors and errors[-1] not in tail else tail


if __name__ == "__main__":
    sys.exit("run kbuild through `python3 -m kbuild`")
