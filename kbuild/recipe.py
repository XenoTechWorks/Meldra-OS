# SPDX-License-Identifier: GPL-2.0-only
"""Kbuild recipes: recipes/<name>/recipe.toml describes how one Meldra package is built from its source.

A recipe names the source (an archive and its SHA-256), the build system, its options and the packages it
needs. Patches in recipes/<name>/patches/*.patch are applied in name order. See template() for every field,
with comments; `kbuild new URL` writes one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
import tomllib

SYSTEMS = ("meson", "cmake", "autotools", "make", "script")
NAME = re.compile(r"^[a-z0-9][a-z0-9+._-]*$")
VERSION = re.compile(r"^[0-9][A-Za-z0-9.+_~-]*$")


class RecipeError(Exception):
    pass


@dataclass
class Recipe:
    path: Path                       # recipes/<name>/recipe.toml
    name: str
    version: str
    summary: str = ""
    license: str = ""
    homepage: str = ""
    url: str = ""                    # with {version} already filled in
    paths: list[str] = field(default_factory=list)   # Meldra's own packages: folders of this repository
    sha256: str = ""
    system: str = "autotools"
    options: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)          # needed to run and to build
    build_dependencies: list[str] = field(default_factory=list)    # needed only to build
    environment: dict[str, str] = field(default_factory=dict)
    install_arguments: list[str] = field(default_factory=list)
    subdirectory: str = ""           # where the build system's files are, inside the source
    script: str = ""                 # system = "script": the whole build, as shell
    post_install: str = ""           # shell run after installing into $DESTDIR
    expect: list[str] = field(default_factory=list)                # files the package must contain

    @property
    def directory(self) -> Path:
        return self.path.parent

    @property
    def patches(self) -> list[Path]:
        return sorted((self.directory / "patches").glob("*.patch"))

    @property
    def archive_name(self) -> str:
        return f"{self.name}-{self.version}.kiln"


def _strings(table: dict, key: str, where: str, problems: list[str]) -> list[str]:
    value = table.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        problems.append(f"{where}.{key} must be a list of strings")
        return []
    return value


def _text(table: dict, key: str, where: str, problems: list[str]) -> str:
    value = table.get(key, "")
    if not isinstance(value, str):
        problems.append(f"{where}.{key} must be a string")
        return ""
    return value


KNOWN = {
    "package": {"name", "version", "summary", "license", "homepage"},
    "source": {"url", "sha256", "path"},
    "build": {"system", "options", "dependencies", "build-dependencies", "environment", "install-arguments",
              "subdirectory", "script", "post-install", "expect"},
}


def load(path: Path) -> Recipe:
    """Read and check a recipe; every problem is reported at once."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise RecipeError(f"{path}: {error}") from error
    problems: list[str] = []
    for section, table in data.items():
        if section not in KNOWN:
            problems.append(f"unknown section [{section}]")
        elif isinstance(table, dict):
            problems += [f"unknown setting {section}.{key}" for key in table if key not in KNOWN[section]]
    package, source, build = (data.get(key, {}) for key in ("package", "source", "build"))
    name = _text(package, "name", "package", problems)
    version = _text(package, "version", "package", problems)
    if not NAME.match(name):
        problems.append("package.name must be lower case letters, digits and + . _ -")
    elif path.parent.name != name and path.parent.name != "recipes":
        problems.append(f"package.name is {name!r} but the recipe is in {path.parent.name}/")
    if not VERSION.match(version):
        problems.append("package.version must start with a digit")
    system = _text(build, "system", "build", problems) or "autotools"
    if system not in SYSTEMS:
        problems.append(f"build.system must be one of {', '.join(SYSTEMS)}")
    url = _text(source, "url", "source", problems).replace("{version}", version)
    sha256 = _text(source, "sha256", "source", problems).lower()
    if url and not url.startswith(("https://", "file://")):
        problems.append("source.url must use https:// (or file:// for local tests)")
    if url and not re.fullmatch(r"[0-9a-f]{64}", sha256):
        problems.append("source.sha256 must be the archive's 64-digit SHA-256 (`kbuild new` fills it in)")
    # Meldra's own packages build from folders of this repository instead of a download: path = "update" or a list.
    raw_paths = source.get("path", [])
    paths = [raw_paths] if isinstance(raw_paths, str) else raw_paths
    if not isinstance(paths, list) or not all(isinstance(item, str) for item in paths):
        problems.append("source.path must be a folder of this repository, or a list of them")
        paths = []
    for item in paths:
        if not item or Path(item).is_absolute() or ".." in Path(item).parts:
            problems.append(f"source.path: {item!r} must be a folder inside this repository, like update")
        elif not (path.resolve().parents[2] / item).is_dir():
            problems.append(f"source.path: {item}/ is not a folder of this repository")
    if paths and url:
        problems.append("source.path and source.url cannot both be set")
    script = _text(build, "script", "build", problems)
    if system == "script" and not script.strip():
        problems.append('build.system = "script" needs build.script')
    if system != "script" and not url and not paths:
        problems.append("source.url (or source.path) is needed unless the build is a script")
    environment = build.get("environment", {})
    if not isinstance(environment, dict) or not all(isinstance(v, str) for v in environment.values()):
        problems.append("build.environment must be a table of strings")
        environment = {}
    recipe = Recipe(
        path=path, name=name, version=version,
        summary=_text(package, "summary", "package", problems),
        license=_text(package, "license", "package", problems),
        homepage=_text(package, "homepage", "package", problems),
        url=url, sha256=sha256, system=system, paths=list(paths),
        options=_strings(build, "options", "build", problems),
        dependencies=_strings(build, "dependencies", "build", problems),
        build_dependencies=_strings(build, "build-dependencies", "build", problems),
        environment=dict(environment),
        install_arguments=_strings(build, "install-arguments", "build", problems),
        subdirectory=_text(build, "subdirectory", "build", problems),
        script=script,
        post_install=_text(build, "post-install", "build", problems),
        expect=_strings(build, "expect", "build", problems),
    )
    if recipe.subdirectory and (Path(recipe.subdirectory).is_absolute() or ".." in Path(recipe.subdirectory).parts):
        problems.append("build.subdirectory must be a path inside the source")
    for item in recipe.expect:
        if Path(item).is_absolute() or ".." in Path(item).parts:
            problems.append(f"build.expect: {item!r} must be relative, like usr/bin/{name}")
    if name in recipe.dependencies or name in recipe.build_dependencies:
        problems.append("a package cannot depend on itself")
    if problems:
        raise RecipeError(f"{path}:\n  " + "\n  ".join(problems))
    return recipe


def find_all(recipes: Path) -> list[Path]:
    return sorted(recipes.glob("*/recipe.toml"))


def find(recipes: Path, name: str) -> Path:
    candidate = Path(name)
    if candidate.is_file():
        return candidate
    if (candidate / "recipe.toml").is_file():
        return candidate / "recipe.toml"
    path = recipes / name / "recipe.toml"
    if not path.is_file():
        raise RecipeError(f"no recipe named {name!r} in {recipes}/ (`kbuild new URL` makes one)")
    return path


# --- making new recipes ---

ARCHIVE = re.compile(r"\.(tar\.(gz|xz|bz2|zst)|tgz|tbz2|txz)$")


def guess_name_version(url: str) -> tuple[str, str]:
    """htop-3.4.1.tar.xz -> ("htop", "3.4.1"); GitHub tag archives (v1.2.tar.gz) take the name from the path."""
    base = ARCHIVE.sub("", url.rstrip("/").rsplit("/", 1)[-1])
    match = re.match(r"^(.*?)[-_]v?(\d[\w.+~]*)$", base)
    if match:
        return match.group(1).lower(), match.group(2)
    version = base.removeprefix("v")
    parts = url.split("/")
    name = parts[4].lower() if "github.com" in url and len(parts) > 4 else "unnamed"
    return name, version if re.match(r"^\d", version) else "0"


def detect_system(source: Path) -> str:
    """The build system a source tree uses, preferring the one upstream treats as primary."""
    if (source / "meson.build").is_file():
        return "meson"
    if (source / "configure").is_file() or (source / "configure.ac").is_file():
        return "autotools"
    if (source / "CMakeLists.txt").is_file():
        return "cmake"
    if any((source / name).is_file() for name in ("Makefile", "makefile", "GNUmakefile")):
        return "make"
    return "script"


def template(name: str, version: str, url: str, sha256: str, system: str, summary: str = "",
             homepage: str = "") -> str:
    url = url.replace(version, "{version}") if version != "0" else url
    script = ""
    if system == "script":
        script = ('script = """\n'
                  "# Build in $BUILD from the source in $SRC, then install into $DESTDIR (prefix /usr).\n"
                  "# $CC, $CFLAGS, $LDFLAGS and $PKG_CONFIG_LIBDIR already point at Meldra's sysroot; it runs in bash,\n"
                  "# and $RECIPE is the recipe's folder.\n"
                  'make -C "$SRC" -j"$JOBS"\n'
                  'make -C "$SRC" install DESTDIR="$DESTDIR" PREFIX=/usr\n'
                  '"""\n')
    return f'''# Kbuild recipe for {name}. `kbuild build {name}` turns it into {name}-{version}.kiln.
# Every setting is explained beside it; settings you do not need can stay as they are or be deleted.

[package]
name = "{name}"
version = "{version}"
# One line about what it is.
summary = "{summary}"
# The licence as an SPDX expression, such as "GPL-2.0-or-later".
license = ""
homepage = "{homepage}"

[source]
# The release archive. {{version}} is replaced by package.version, so a new release usually only needs the
# version and the checksum changed (`kbuild bump {name} NEW-VERSION` does both).
url = "{url}"
sha256 = "{sha256}"

[build]
# meson, cmake, autotools, make or script. Every system builds against a sysroot made only of Meldra's own
# packages, never the build machine's libraries, and installs into the package with prefix /usr.
system = "{system}"

# Extra arguments for the build system: meson -D options, cmake -D options, configure --flags, or make variables.
# {{destdir}} stands for the package directory being filled and {{sysroot}} for the build sysroot.
options = []

# Extra arguments for the install step only (make variables such as MANDIR={{destdir}}/usr/share/man).
install-arguments = []

# Packages needed to run {name}; they are also put in the build sysroot. glibc is always there.
dependencies = ["glibc"]

# Packages needed only while building (headers, code generators' libraries).
build-dependencies = []

# Extra environment variables for the build. {{sysroot}} is replaced by the sysroot's path.
environment = {{}}

# Files that must be in the finished package; the build fails if one is missing.
expect = []

# Shell commands run after installing, in the package directory $DESTDIR (to add a config file, say).
post-install = ""
{script}'''
