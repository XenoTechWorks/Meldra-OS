# SPDX-License-Identifier: GPL-2.0-only
"""Import recipes from Arch Linux's packaging.

Arch's binary packages do not run on Meldra as they are (other library versions, ncurses built with symbol
versions, libraries Meldra does not ship), but Arch publishes, for every package, what a recipe needs: the
version, the source and its checksums, its patches, its dependencies and its build flags. `kbuild import` turns
that into a Meldra recipe, and Kbuild then builds it from source against Meldra's own libraries.

What is taken from Arch, and how far it is trusted:
- release archives are checked against Arch's checksums (BLAKE2b, SHA-512 or SHA-256), and the recipe records
  their SHA-256;
- Arch's patches are downloaded from its packaging repository and checked against Arch's checksums too;
- a source Arch takes from a git tag is fetched as the code host's archive of that tag (Arch's checksum is of the
  git tree, so it cannot be compared): the recipe says so;
- configure, meson and cmake options are read from the PKGBUILD's build() and marked for review;
- dependencies Meldra has are kept, ones it does not are reported (or imported too, with --with-dependencies).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import re
import shlex
import tempfile
import urllib.parse
import urllib.request

from kiln.cli import _digest

ARCH = "https://archlinux.org/packages/search/json/?"
PACKAGING = "https://gitlab.archlinux.org/archlinux/packaging/packages/{base}/-/raw/main/{file}"
ARCHIVE = re.compile(r"\.(tar\.(gz|xz|bz2|zst|lz)|tgz|tbz2|txz|zip)$")

# Arch packages that are build tools on the build machine, never libraries in the sysroot.
HOST_TOOLS = {"git", "cmake", "ninja", "meson", "python", "perl", "doxygen", "xmlto", "asciidoc", "asciidoctor",
              "gawk", "groff", "rust", "cargo", "go", "nasm", "yasm", "gperf", "help2man", "texinfo", "intltool",
              "vala", "gettext", "autoconf", "automake", "libtool", "pkgconf", "bison", "flex", "scdoc", "sassc",
              "python-sphinx", "gtk-doc", "docbook-xsl", "itstool", "ruby", "tcl", "rustup", "clang", "llvm",
              "gobject-introspection", "gi-docgen", "pandoc", "pandoc-cli", "graphviz", "pam_wrapper",
              "umockdev", "valgrind", "libxslt", "docbook-xml", "xmlto", "swig", "glib2-docs"}
# Arch names that are another package on Meldra (None: Meldra has no equivalent, and it is left out).
RENAMES = {"systemd-libs": None, "systemd": None, "libsystemd.so": None, "zlib-ng": "zlib",
           "zlib-ng-compat": "zlib", "pam": "linux-pam", "libelogind": "elogind", "shadow": None,
           "filesystem": None, "sh": None, "coreutils": None, "grep": None,
           "gcc-libs": "gcc-runtime", "util-linux-libs": "util-linux", "libutil-linux": "util-linux",
           "glib2": "glib", "glib2-devel": "glib", "gtk4": "gtk", "libgirepository": "glib", "libxml2-legacy": "libxml2", "readline": "readline", "libgcc": "gcc-runtime", "libstdc++": "gcc-runtime"}
# Options a recipe never needs: Kbuild already sets them, or they name Arch's machine.
SKIP_OPTIONS = re.compile(r"^(--(prefix|sysconfdir|localstatedir|libdir|libexecdir|sbindir|bindir|mandir|"
                          r"infodir|datadir|host|build|target)\b|-DCMAKE_(INSTALL_PREFIX|BUILD_TYPE|INSTALL_LIBDIR|"
                          r"INSTALL_LIBEXECDIR|INSTALL_SBINDIR|SKIP_INSTALL_RPATH)\b|--buildtype|-B$|-S$|-G$|build$)")


class ImportError_(Exception):
    pass


def get(url: str, timeout: int = 60) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "kbuild/1"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except OSError as error:
        raise ImportError_(f"could not fetch {url}: {error}") from error


@dataclass
class ArchPackage:
    name: str
    base: str
    version: str           # pkgver
    release: str           # pkgrel
    summary: str
    homepage: str
    licenses: list[str]
    depends: list[str]
    makedepends: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    checksums: dict[str, list[str]] = field(default_factory=dict)    # sha256sums/b2sums/sha512sums -> values
    pkgbuild: str = ""
    binaries: list[str] = field(default_factory=list)                # usr/bin files in Arch's package


def parse_srcinfo(text: str, name: str) -> dict[str, list[str]]:
    """The pkgbase section of a .SRCINFO, with the pkgname section of name laid over it."""
    base: dict[str, list[str]] = {}
    own: dict[str, list[str]] = {}
    section = base
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or " = " not in line:
            continue
        key, value = line.split(" = ", 1)
        if key == "pkgname":
            section = own if value == name else {}
            continue
        section.setdefault(key, []).append(value)
    return {**base, **own}


def lookup(name: str) -> ArchPackage:
    found = json.loads(get(ARCH + urllib.parse.urlencode({"name": name, "arch": "x86_64"})))["results"]
    if not found:
        found = json.loads(get(ARCH + urllib.parse.urlencode({"name": name, "arch": "any"})))["results"]
    if not found:
        raise ImportError_(f"Arch Linux has no package named {name!r}")
    entry = found[0]
    base = entry["pkgbase"]
    info = parse_srcinfo(get(PACKAGING.format(base=urllib.parse.quote(base), file=".SRCINFO")).decode(), name)
    pkgbuild = get(PACKAGING.format(base=urllib.parse.quote(base), file="PKGBUILD")).decode(errors="replace")
    files_url = f"https://archlinux.org/packages/{entry['repo']}/{entry['arch']}/{name}/files/json/"
    try:
        files = json.loads(get(files_url))["files"]
    except (ImportError_, ValueError, KeyError):
        files = []
    binaries = [f for f in files if re.fullmatch(r"usr/bin/[^/]+", f)]
    return ArchPackage(
        name=name, base=base, version=entry["pkgver"], release=entry["pkgrel"], summary=entry["pkgdesc"],
        homepage=entry["url"] or "", licenses=entry["licenses"], depends=info.get("depends", entry["depends"]),
        makedepends=info.get("makedepends", []), sources=info.get("source", []),
        checksums={k: v for k, v in info.items() if k in ("b2sums", "sha512sums", "sha256sums")},
        pkgbuild=pkgbuild, binaries=binaries[:6])


def strongest_checksum(package: ArchPackage, index: int) -> tuple[str, str] | None:
    for kind, algorithm in (("b2sums", "blake2b"), ("sha512sums", "sha512"), ("sha256sums", "sha256")):
        values = package.checksums.get(kind, [])
        if index < len(values) and values[index] != "SKIP":
            return algorithm, values[index]
    return None


def file_hash(path: Path, algorithm: str) -> str:
    result = hashlib.new(algorithm)
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            result.update(block)
    return result.hexdigest()


def git_archive(url: str) -> str | None:
    """git+https://github.com/o/r.git?signed#tag=v1 -> the code host's archive of that tag (or commit)."""
    match = re.match(r"^git\+(https://[^#?]+?)(?:\.git)?/?(?:\?[^#]*)?#(tag|commit)=(.+)$", url)
    if not match:
        return None
    repository, _, reference = match.groups()
    host = urllib.parse.urlparse(repository).netloc
    project = repository.rstrip("/").rsplit("/", 1)[-1]
    if host == "github.com":
        return f"{repository}/archive/{reference}.tar.gz"
    if host == "codeberg.org":
        return f"{repository}/archive/{reference}.tar.gz"
    if host.startswith("gitlab") or host in ("salsa.debian.org", "invent.kde.org", "source.puri.sm"):
        return f"{repository}/-/archive/{reference}/{project}-{reference}.tar.gz"
    return None


def exists(url: str) -> bool:
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "kbuild/1"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status == 200
    except OSError:
        return False


def release_archive(name: str, version: str, git_url: str) -> str | None:
    """A release tarball for a project Arch builds from a git tag. Release tarballs carry generated files
    (configure, gnulib) that a tag's archive lacks, so they are preferred when they can be found."""
    match = re.match(r"^git\+(https://[^#?]+?)(?:\.git)?/?(?:\?[^#]*)?#tag=(.+)$", git_url)
    tag = match.group(2) if match else None
    repository = match.group(1) if match else ""
    project = repository.rstrip("/").rsplit("/", 1)[-1] if repository else name
    candidates = []
    for base in (f"https://ftp.gnu.org/gnu/{project}", f"https://download.savannah.nongnu.org/releases/{project}",
                 f"https://download.savannah.gnu.org/releases/{project}"):
        candidates += [f"{base}/{project}-{version}.tar.{ext}" for ext in ("xz", "gz")]
    if repository.startswith("https://github.com/") and tag:
        candidates += [f"{repository}/releases/download/{tag}/{project}-{version}.tar.{ext}" for ext in ("xz", "gz")]
    for candidate in candidates:
        if exists(candidate):
            return candidate
    return None


def options_from_pkgbuild(pkgbuild: str) -> tuple[str | None, list[str]]:
    """The build system build() calls, and the options it passes (only literal ones, without $variables)."""
    match = re.search(r"(?ms)^build\(\)\s*\{(.*?)^\}", pkgbuild)
    if not match:
        return None, []
    body = re.sub(r"\\\n", " ", match.group(1))
    for line in body.splitlines():
        line = line.strip()
        system = None
        if re.match(r"^(arch-meson|meson setup|meson)\b", line):
            system = "meson"
        elif re.match(r"^cmake\b", line) and " --build" not in line:
            system = "cmake"
        elif re.match(r"^(\./configure|\.\./configure|\.\./\S+/configure|\S*/configure)\b", line):
            system = "autotools"
        if not system:
            continue
        try:
            words = shlex.split(line, comments=True)
        except ValueError:
            continue
        options = []
        for word in words[1:]:
            if "$" in word or "`" in word or not word.startswith("-") or SKIP_OPTIONS.match(word):
                continue
            if system == "meson" and not word.startswith("-D"):
                continue
            # Kbuild does not run upstream test suites, and building them can need things Arch builds apart
            # (zstd's need a static library), so test switches are turned off.
            word = re.sub(r"^(-D\w*TESTS?\w*)=(ON|on|true|1)$", r"\1=OFF", word)
            word = re.sub(r"^(-D\w*BUILD_TESTING)=(ON|on|true|1)$", r"\1=OFF", word)
            word = re.sub(r"^(-D(tests|test)\w*)=(enabled|true)$", r"\1=disabled" if "enabled" in word else r"\1=false", word)
            options.append(word)
        return system, options
    return None, []


def meldra_name(arch_name: str) -> str | None:
    bare = re.split(r"[<>=]", arch_name, 1)[0]
    if bare in RENAMES:
        return RENAMES[bare]
    if ".so" in bare:            # Arch's soname provides (libfoo.so) duplicate a package dependency
        return None
    return bare


@dataclass
class Plan:
    """What an import found, before anything is written."""
    package: ArchPackage
    url: str
    sha256: str
    trust: str                                   # how the checksum was established
    archive: Path
    patches: list[tuple[str, bytes]]
    extra_files: list[tuple[str, bytes]]
    system: str | None
    options: list[str]
    dependencies: list[str]
    build_dependencies: list[str]
    missing: list[str]                           # Arch dependencies Meldra has no package or recipe for
    dropped: list[str]                           # Arch dependencies with no Meldra equivalent, left out
    missing_build: list[str] = field(default_factory=list)   # the same, for Arch's makedepends
    other_archives: list[str] = field(default_factory=list)  # further source archives (docs...), not fetched


def plan(name: str, available, sources_dir: Path, download) -> Plan:
    """available(name) -> bool: Meldra has a package or recipe called name. download(url, path, label)."""
    package = lookup(name)
    main_url = sha256 = trust = None
    archive = None
    patches: list[tuple[str, bytes]] = []
    other_archives: list[str] = []
    extra: list[tuple[str, bytes]] = []
    for index, entry in enumerate(package.sources):
        filename, _, url = entry.rpartition("::") if "::" in entry else ("", "", entry)
        if url.endswith((".asc", ".sig", ".sign", ".pub")) or "keys/pgp" in url:
            continue              # signatures: Kbuild checks checksums instead
        checksum = strongest_checksum(package, index)
        is_archive = bool(ARCHIVE.search(url) or ARCHIVE.search(filename))
        if is_archive and main_url is not None and "://" in url and not url.startswith("git+"):
            # A second source archive (Arch's GStreamer packages fetch the 27 MB documentation, say): named in
            # the recipe, not copied into it.
            other_archives.append(filename or Path(urllib.parse.urlparse(url).path).name)
            continue
        if "://" not in url or (not url.startswith("git+") and not (is_archive and main_url is None)):
            # A patch or file: kept in Arch's packaging repository, or fetched from elsewhere (another
            # distribution's patches, say). Either way it is checked against Arch's checksum.
            if "://" not in url:
                data = get(PACKAGING.format(base=urllib.parse.quote(package.base), file=urllib.parse.quote(url)))
            else:
                data = get(url)
            if checksum:
                algorithm, expected = checksum
                if hashlib.new(algorithm, data).hexdigest() != expected:
                    raise ImportError_(f"{url} does not match Arch's {algorithm} checksum")
            local_name = filename or Path(urllib.parse.urlparse(url).path).name
            (patches if local_name.endswith((".patch", ".diff")) else extra).append((local_name, data))
            continue
        if main_url:
            continue              # a second git source: only the first becomes the recipe's source
        if url.startswith("git+"):
            release = release_archive(name, package.version, url)
            reference = url.split("#", 1)[1].split("=", 1)[-1] if "#" in url else "?"
            if release:
                main_url = release
                trust = (f"taken from this download of the release archive (Arch builds from the git tag "
                         f"{reference}, so its checksum cannot be compared)")
            else:
                main_url = git_archive(url)
                if main_url is None:
                    raise ImportError_(f"{name}: Arch builds it from {url}, a git source Kbuild cannot turn into "
                                       "an archive; write the recipe with `kbuild new` instead")
                trust = f"taken from this download of the {reference} tag archive (Arch checks the git tree instead)"
            checksum = None
        else:
            main_url = url.replace("http://", "https://", 1)
        archive = sources_dir / f"{name}-{package.version}--{main_url.rsplit('/', 1)[-1]}"
        if not archive.is_file():
            download(main_url, archive, f"{name}-{package.version} source")
        if checksum:
            algorithm, expected = checksum
            if file_hash(archive, algorithm) != expected:
                archive.unlink()
                raise ImportError_(f"{main_url} does not match Arch's {algorithm} checksum")
            trust = f"matches the {algorithm.upper()} checksum in Arch's PKGBUILD"
        elif trust is None:
            trust = "taken from this download (Arch's PKGBUILD has no checksum for it)"
        sha256 = _digest(archive)
    if not main_url or archive is None:
        raise ImportError_(f"{name}: found no source archive in Arch's PKGBUILD")
    system, options = options_from_pkgbuild(package.pkgbuild)
    dependencies, missing, dropped = ["glibc"], [], []
    for item in package.depends:
        mapped = meldra_name(item)
        if mapped is None:
            if ".so" not in item:
                dropped.append(item)
            continue
        if mapped in dependencies:
            continue
        (dependencies if available(mapped) else missing).append(mapped)
    # Options that switch on a feature whose library was left out (Arch's --enable-systemd, say) go too.
    gone = {re.sub(r"(-libs|\.so.*)$", "", item) for item in dropped} | {"systemd", "utempter"} & \
        {re.sub(r"(-libs|\.so.*)$", "", item).removeprefix("lib") for item in package.depends}
    options = [option for option in options
               if not any(re.search(rf"(enable|with|use)[-_]?{re.escape(word)}\b|^-D{re.escape(word)}\b", option, re.I)
                          for word in gone)]
    build_dependencies, missing_build = [], []
    for item in package.makedepends:
        mapped = meldra_name(item)
        if not mapped or mapped in HOST_TOOLS or mapped in dependencies or mapped in missing \
                or mapped.startswith(("python-", "perl-", "ruby-", "lua-")):
            continue
        (build_dependencies if available(mapped) else missing_build).append(mapped)
    return Plan(package=package, url=main_url, sha256=sha256, trust=trust, archive=archive, patches=patches,
                extra_files=extra, system=system, options=options, dependencies=dependencies,
                build_dependencies=build_dependencies, missing=missing, dropped=dropped,
                other_archives=other_archives,
                missing_build=missing_build)


def quoted(values: list[str]) -> str:
    return "[" + ", ".join(json.dumps(value) for value in values) + "]"


PKGBUILD_SCRIPT = """# Runs the steps of Arch's PKGBUILD (kept beside this recipe), with Meldra's compiler settings
# ($CC and the flags point at Meldra's sysroot). Edit the PKGBUILD to change how it builds.
srcdir=$(dirname "$SRC"); pkgdir=$DESTDIR; startdir=$RECIPE; CARCH=x86_64
for extra in "$RECIPE"/files/*; do [ -e "$extra" ] && cp -n "$extra" "$srcdir"/; done
set +u
source "$RECIPE/PKGBUILD"
[ -e "$srcdir/$pkgname" ] || ln -s "$(basename "$SRC")" "$srcdir/$pkgname"
for step in prepare build check_skipped package "package_$pkgname"; do
    if declare -F "$step" >/dev/null; then (cd "$srcdir" && "$step"); fi
done
"""


def recipe_text(found: Plan, system: str) -> str:
    package = found.package
    version = package.version
    url = found.url.replace(version, "{version}") if version in found.url else found.url
    license_text = " AND ".join(package.licenses)
    notes = []
    if found.dropped:
        notes.append(f"# Left out (Meldra has no equivalent): {', '.join(found.dropped)}.")
    if found.missing:
        notes.append(f"# Not on Meldra yet, so not listed: {', '.join(found.missing)} "
                     f"(`kbuild import --with-dependencies {package.name}` imports them too).")
    if found.other_archives:
        notes.append("# Arch also downloads " + ", ".join(found.other_archives) + " (not copied; add a source for it "
                     "if the build needs it).")
    if found.extra_files:
        notes.append("# Arch also ships " + ", ".join(n for n, _ in found.extra_files) +
                     " (copied to files/; install them in post-install if wanted).")
    note_text = ("\n" + "\n".join(notes)) if notes else ""
    options_comment = ("# Options from Arch's PKGBUILD: check they suit Meldra (a feature whose library Meldra lacks\n"
                       "# needs disabling).") if found.options else "# Extra options for the build system."
    return f'''# Kbuild recipe for {package.name}, imported from Arch Linux's {package.name} {version}-{package.release}
# (https://gitlab.archlinux.org/archlinux/packaging/packages/{package.base}). `kbuild build {package.name}` builds it
# from source against Meldra's libraries; `kbuild outdated` reports when Arch has a newer release.

[package]
name = "{package.name}"
version = "{version}"
summary = {json.dumps(package.summary)}
license = {json.dumps(license_text)}
homepage = {json.dumps(package.homepage)}

[source]
url = "{url}"
sha256 = "{found.sha256}"
# The checksum {found.trust}.

[build]
# meson, cmake, autotools, make or script.
system = "{system}"

{options_comment}
options = {quoted(found.options)}

# Packages needed to run it (Arch's depends that Meldra has).{note_text}
dependencies = {quoted(found.dependencies)}

# Packages needed only while building (Arch's makedepends that are Meldra libraries).
build-dependencies = {quoted(found.build_dependencies)}

# Programs Arch's package contains; the build fails if one is missing.
expect = {quoted(package.binaries)}

# Shell run after installing, in the package directory $DESTDIR.
post-install = ""
''' + (f'\nscript = """\n{PKGBUILD_SCRIPT}"""\n' if system == "script" else "")


def newest_version(name: str) -> str | None:
    try:
        found = json.loads(get(ARCH + urllib.parse.urlencode({"name": name})))["results"]
    except (ImportError_, ValueError):
        return None
    return found[0]["pkgver"] if found else None


def unpack_and_detect(archive: Path) -> str:
    from kbuild.build import unpack
    from kbuild.recipe import detect_system
    with tempfile.TemporaryDirectory() as temporary:
        return detect_system(unpack(archive, Path(temporary) / "source"))
