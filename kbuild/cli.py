# SPDX-License-Identifier: GPL-2.0-only
"""kbuild: Kiln Build, Meldra's package build system.

    kbuild                      the recipe browser (a full-screen view on a terminal)
    kbuild list                 every recipe, its version and whether its package is built
    kbuild info NAME            one recipe in detail
    kbuild new URL              write a commented recipe from a release archive (detects the build system)
    kbuild bump NAME VERSION    move a recipe to a new release, fetching its new checksum
    kbuild check [NAME...]      check recipes without building
    kbuild build NAME...        build packages (recipes that depend on each other are built in order)
    kbuild import NAME...       write recipes from Arch Linux's packaging (--with-dependencies: and what they need)
    kbuild outdated             recipes for which Arch Linux has a newer release

Options for build: --output DIR (default build/packages), --repository (take dependencies from Meldra's signed
repository even when build/packages exists), --jobs N, --keep (keep the work directory for a look inside).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import sys
import tempfile

from kiln import tui
from kiln.cli import PackageError as KilnPackageError, _digest
from kiln.sync import SyncError, fetch
from kbuild import build as builder
from kbuild.packages import Layered, Local, PackageError, REPOSITORY, Repository
from kbuild.recipe import (Recipe, RecipeError, detect_system, find, find_all, guess_name_version, load,
                           template)


class Paths:
    """Where things are: inside a Meldra checkout everything lives under it, elsewhere under the current folder."""

    def __init__(self, recipes: Path | None = None, output: Path | None = None):
        top = Path.cwd()
        for candidate in (top, *top.parents):
            if (candidate / "recipes").is_dir() and (candidate / "kiln").is_dir():
                top = candidate
                break
        self.top = top
        self.recipes = recipes or Path(os.environ.get("KBUILD_RECIPES", top / "recipes"))
        self.build = top / "build"
        self.output = output or self.build / "packages"
        self.work = self.build / "kbuild/work"
        self.sources = self.build / "kbuild/sources"
        self.logs = self.build / "kbuild/logs"
        cache_home = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        self.repository_cache = cache_home / "kbuild/repository"
        key = top / "keys/meldra-update.pub"
        self.key = key if key.is_file() else Path("/usr/share/meldra/update-key.pub")

    def package_source(self, repository: bool = False):
        local = self.build / "packages"
        if not repository and any(local.glob("*.kiln")):
            base = Local(local)
        else:
            base = Repository(os.environ.get("KBUILD_REPOSITORY", REPOSITORY), self.key, self.repository_cache)
        if self.output.resolve() != local.resolve() and any(self.output.glob("*.kiln")):
            return Layered(Local(self.output), base)
        return base


def load_all(paths: Paths) -> tuple[list[Recipe], list[str]]:
    recipes, problems = [], []
    for path in find_all(paths.recipes):
        try:
            recipes.append(load(path))
        except RecipeError as error:
            problems.append(str(error))
    return recipes, problems


def built_state(recipe: Recipe, paths: Paths) -> str:
    if (paths.output / recipe.archive_name).is_file():
        return "built"
    older = [p for p in paths.output.glob(f"{recipe.name}-*.kiln")
             if re.fullmatch(re.escape(recipe.name) + r"-\d.*\.kiln", p.name)]
    return "older build" if older else "not built"


def build_order(selected: list[Recipe], everything: dict[str, Recipe]) -> list[Recipe]:
    """selected, plus nothing else, ordered so that recipes come after the recipes they depend on."""
    order: list[Recipe] = []
    names = {recipe.name for recipe in selected}

    def visit(recipe: Recipe, path: tuple[str, ...]) -> None:
        if recipe in order:
            return
        if recipe.name in path:
            raise RecipeError(f"recipes depend on each other in a circle: {' -> '.join((*path, recipe.name))}")
        for dependency in (*recipe.dependencies, *recipe.build_dependencies):
            if dependency in names:
                visit(everything[dependency], (*path, recipe.name))
        order.append(recipe)

    for recipe in selected:
        visit(recipe, ())
    return order


# --- commands ---

def command_list(paths: Paths, _: argparse.Namespace) -> int:
    recipes, problems = load_all(paths)
    if not recipes and not problems:
        tui.note(f"no recipes in {paths.recipes}/ yet: `kbuild new URL` makes one")
        return 0
    rows = [(r.name, r.version, r.system, built_state(r, paths), r.summary) for r in recipes]
    widths = [max([len(h)] + [len(row[i]) for row in rows]) for i, h in enumerate(("Recipe", "Version", "System", "State"))]
    header = "  ".join(f"{h:<{w}}" for h, w in zip(("Recipe", "Version", "System", "State"), widths)) + "  Summary"
    print(tui.paint(header, tui.BOLD))
    for row in rows:
        colour = tui.GREEN if row[3] == "built" else tui.YELLOW
        cells = [tui.paint(f"{row[0]:<{widths[0]}}", tui.BOLD), f"{row[1]:<{widths[1]}}", f"{row[2]:<{widths[2]}}",
                 tui.paint(f"{row[3]:<{widths[3]}}", colour)]
        print("  ".join(cells) + "  " + row[4])
    for problem in problems:
        tui.error(problem)
    return 1 if problems else 0


def describe(recipe: Recipe, paths: Paths) -> str:
    fields = [("Name", recipe.name), ("Version", recipe.version), ("Summary", recipe.summary or "-"),
              ("License", recipe.license or "-"), ("Homepage", recipe.homepage or "-"),
              ("Source", recipe.url or "(the build script)"), ("Build System", recipe.system),
              ("Options", " ".join(recipe.options) or "None"),
              ("Depends On", "  ".join(recipe.dependencies) or "None"),
              ("Build Depends", "  ".join(recipe.build_dependencies) or "None"),
              ("Patches", "  ".join(p.name for p in recipe.patches) or "None"),
              ("Package", f"{recipe.archive_name} ({built_state(recipe, paths)})"),
              ("Recipe", str(recipe.path))]
    width = max(len(key) for key, _ in fields)
    return "\n".join(f"{tui.paint(f'{key:<{width}}', tui.BOLD)} : {value}" for key, value in fields)


def command_info(paths: Paths, args: argparse.Namespace) -> int:
    print(describe(load(find(paths.recipes, args.name)), paths))
    return 0


def command_check(paths: Paths, args: argparse.Namespace) -> int:
    if args.names:
        recipes, problems = [], []
        for name in args.names:
            try:
                recipes.append(load(find(paths.recipes, name)))
            except RecipeError as error:
                problems.append(str(error))
    else:
        recipes, problems = load_all(paths)
    source = None
    if recipes and not args.offline:
        try:
            source = paths.package_source()
        except PackageError as error:
            tui.warning(f"dependencies were not checked: {error}")
    local_names = {r.name for r in recipes} | {p.parent.name for p in find_all(paths.recipes)}
    for recipe in recipes:
        missing = [d for d in (*recipe.dependencies, *recipe.build_dependencies)
                   if source is not None and d not in local_names and source.version(d) is None]
        if missing:
            problems.append(f"{recipe.path}: no package or recipe named {', '.join(missing)}")
        elif "glibc" not in recipe.dependencies and recipe.system != "script":
            tui.warning(f"{recipe.name}: dependencies does not list glibc (programs built for Meldra need it)")
    for problem in problems:
        tui.error(problem)
    if not problems:
        tui.heading(f"{len(recipes)} recipe{'s' if len(recipes) != 1 else ''} checked: no problems")
    return 1 if problems else 0


def download(url: str, paths: Paths, name: str, version: str) -> Path:
    paths.sources.mkdir(parents=True, exist_ok=True)
    archive = paths.sources / f"{name}-{version}--{url.rsplit('/', 1)[-1]}"
    if not archive.is_file():
        fetch(url, archive, label=f"{name}-{version} source")
    return archive


def command_new(paths: Paths, args: argparse.Namespace) -> int:
    name, version = guess_name_version(args.url)
    name, version = args.name or name, args.version or version
    target = paths.recipes / name / "recipe.toml"
    if target.exists() and not args.force:
        tui.error(f"{target} already exists (--force replaces it, or `kbuild bump {name} VERSION`)")
        return 1
    tui.heading(f"Making a recipe for {name} {version}")
    archive = download(args.url, paths, name, version)
    checksum = _digest(archive)
    with tempfile.TemporaryDirectory() as temporary:
        source = builder.unpack(archive, Path(temporary) / "source")
        system = detect_system(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(template(name, version, args.url, checksum, system), encoding="utf-8")
    tui.note(f"source: {archive.name.split('--', 1)[-1]}  sha256 {checksum[:16]}...")
    tui.note(f"build system: {system}")
    tui.note("the checksum was taken from this download: compare it with upstream's published one or signature")
    print(f"\nwrote {target}\nnext: fill in summary, license and dependencies, then `kbuild build {name}`")
    return 0


def command_bump(paths: Paths, args: argparse.Namespace) -> int:
    path = find(paths.recipes, args.name)
    recipe = load(path)
    text = path.read_text(encoding="utf-8")
    raw_url = re.search(r'(?m)^url\s*=\s*"([^"]*)"', text)
    if raw_url is None or "{version}" not in raw_url.group(1):
        tui.error("source.url does not use {version}; change the version and url by hand")
        return 1
    url = raw_url.group(1).replace("{version}", args.version)
    tui.heading(f"Moving {recipe.name} from {recipe.version} to {args.version}")
    archive = download(url, paths, recipe.name, args.version)
    checksum = _digest(archive)
    text = re.sub(r'(?m)^(version\s*=\s*)"[^"]*"', lambda m: f'{m.group(1)}"{args.version}"', text, count=1)
    text = re.sub(r'(?m)^(sha256\s*=\s*)"[^"]*"', lambda m: f'{m.group(1)}"{checksum}"', text, count=1)
    path.write_text(text, encoding="utf-8")
    load(path)
    tui.note(f"sha256 {checksum} (from this download: compare it with upstream's)")
    if recipe.patches:
        tui.warning(f"the recipe has patches; check they still apply: kbuild build {recipe.name}")
    return 0


def command_import(paths: Paths, args: argparse.Namespace) -> int:
    from kbuild import arch
    try:
        source = paths.package_source()
    except PackageError as error:
        tui.error(str(error))
        return 1

    def available(name: str) -> bool:
        return source.version(name) is not None or (paths.recipes / name / "recipe.toml").is_file()

    def fetch_to(url: str, path: Path, label: str) -> None:
        paths.sources.mkdir(parents=True, exist_ok=True)
        fetch(url, path, label=label)

    queue = list(args.names)
    named = set(args.names)
    done: set[str] = set()
    written, failed = [], []
    while queue:
        name = queue.pop(0)
        if name in done:
            continue
        done.add(name)
        target = paths.recipes / name / "recipe.toml"
        if target.exists() and not args.force:
            tui.note(f"{name}: a recipe exists already ({target}); --force replaces it")
            continue
        tui.heading(f"Importing {name} from Arch Linux")
        try:
            found = arch.plan(name, available, paths.sources, fetch_to)
            system = found.system or arch.unpack_and_detect(found.archive)
            if not found.system and system == "make":
                # A hand-written Makefile: Arch's own steps know its install command (some ignore DESTDIR).
                system = "script"
            if name not in named:
                # Build dependencies are followed only for the packages asked for: further down they are mostly
                # documentation and test tools (pandoc, TeX), which would pull in whole language ecosystems.
                found.missing_build = []
            if args.with_dependencies and (found.missing or found.missing_build):
                # They are imported below, so the recipe can list them.
                found.dependencies += found.missing
                found.build_dependencies += found.missing_build
                found.missing, found.missing_build = [], []
                queue_missing = True
            else:
                queue_missing = False
        except (arch.ImportError_, SyncError, OSError) as error:
            tui.error(str(error))
            failed.append(name)
            continue
        directory = target.parent
        if directory.exists() and args.force:
            for old in (directory / "patches", directory / "files"):
                if old.is_dir():
                    for item in old.iterdir():
                        item.unlink()
        directory.mkdir(parents=True, exist_ok=True)
        if system == "script":
            # Arch's own steps apply its patches, so they go with the other files, and the PKGBUILD beside them.
            found.extra_files = [*found.patches, *found.extra_files]
            found.patches = []
            (directory / "PKGBUILD").write_text(found.package.pkgbuild, encoding="utf-8")
        for number, (filename, data) in enumerate(found.patches, 1):
            (directory / "patches").mkdir(exist_ok=True)
            (directory / "patches" / f"{number:02d}-{filename}").write_bytes(data)
        for filename, data in found.extra_files:
            (directory / "files").mkdir(exist_ok=True)
            (directory / "files" / filename).write_bytes(data)
        target.write_text(arch.recipe_text(found, system), encoding="utf-8")
        try:
            load(target)
        except RecipeError as error:
            tui.error(str(error))
            failed.append(name)
            continue
        written.append(name)
        tui.note(f"version {found.package.version}, {system}, {len(found.patches)} patch(es); checksum {found.trust}")
        if found.dependencies[1:]:
            tui.note(f"depends on {', '.join(found.dependencies[1:])}")
        if found.dropped:
            tui.note(f"left out (no Meldra equivalent): {', '.join(found.dropped)}")
        if queue_missing:
            fresh = [d for d in (*found.dependencies, *found.build_dependencies)
                     if d not in done and not available(d)]
            if fresh:
                tui.note(f"also importing: {', '.join(fresh)}")
                queue.extend(fresh)
        if found.missing or found.missing_build:
            tui.warning(f"{name} needs {', '.join(found.missing + found.missing_build)}, which Meldra does not have: "
                        f"`kbuild import --with-dependencies {name}` imports them too")
        print(f" wrote {target}")
    if written:
        tui.heading(f"Wrote {len(written)} recipe{'s' if len(written) != 1 else ''}: kbuild build {' '.join(written)}")
    return 1 if failed else 0


def command_outdated(paths: Paths, _: argparse.Namespace) -> int:
    from kbuild import arch
    from kbuild.packages import version_key
    recipes, problems = load_all(paths)
    newer = 0
    for recipe in recipes:
        latest = arch.newest_version(recipe.name)
        if latest and version_key(latest.replace("_", ".")) > version_key(recipe.version.replace("_", ".")):
            newer += 1
            print(f"{tui.paint(recipe.name, tui.BOLD)} {recipe.version} -> {tui.paint(latest, tui.GREEN)}"
                  f"   kbuild bump {recipe.name} {latest}")
    if not newer:
        tui.heading(f"{len(recipes)} recipes are as new as Arch Linux's packages")
    for problem in problems:
        tui.error(problem)
    return 0


def command_build(paths: Paths, args: argparse.Namespace) -> int:
    recipes, problems = load_all(paths)
    everything = {recipe.name: recipe for recipe in recipes}
    selected = []
    for name in args.names:
        path = find(paths.recipes, name)
        selected.append(everything.get(load(path).name) or load(path))
    tui.heading("Finding dependencies...")
    try:
        source = paths.package_source(args.repository)
    except PackageError as error:
        tui.error(str(error))
        return 1
    tui.note(source.describe())
    # Dependencies that are recipes but not packages yet are built first.
    pending = list(selected)
    while pending:
        recipe = pending.pop()
        for dependency in (*recipe.dependencies, *recipe.build_dependencies):
            extra = everything.get(dependency)
            if extra and extra not in selected and source.version(dependency) is None:
                tui.note(f"{recipe.name} needs {dependency}, which is not built yet: building it first")
                selected.append(extra)
                pending.append(extra)
    order = build_order(selected, everything)
    failed: list[str] = []
    skipped: list[str] = []
    built_names: set[str] = set()
    for number, recipe in enumerate(order, 1):
        blocked = [d for d in (*recipe.dependencies, *recipe.build_dependencies) if d in failed or d in skipped]
        if blocked:
            tui.warning(f"skipping {recipe.name}: it needs {', '.join(blocked)}, which did not build")
            skipped.append(recipe.name)
            continue
        tui.heading(f"({number}/{len(order)}) Building {recipe.name} {recipe.version}")
        settings = builder.Settings(work=paths.work, sources=paths.sources, logs=paths.logs, output=paths.output,
                                    packages=source, jobs=args.jobs or builder.default_jobs(), keep=args.keep)
        try:
            output = builder.build(recipe, settings)
        except (builder.BuildError, KilnPackageError, SyncError) as error:
            tui.error(f"{recipe.name}: {error}")
            log = getattr(error, "log", None)
            if log and "failed (exit" in str(error):
                for line in builder.last_lines(log):
                    print(tui.paint(f"    {line}", tui.GREY))
            if log:
                tui.note(f"full log: {log}")
            failed.append(recipe.name)
            if not args.keep_going:
                break      # later recipes may need this one
            continue
        built_names.add(recipe.name)
        size = output.stat().st_size
        tui.note(f"{tui.paint('built', tui.BOLD, tui.GREEN)} {output}  ({tui.size(size)})")
        # The next recipes see this package (they may depend on it).
        if isinstance(source, Local) and source.directory.resolve() == paths.output.resolve():
            source = Local(paths.output)
        elif isinstance(source, Layered):
            source = Layered(Local(paths.output), source.rest)
        else:
            source = Layered(Local(paths.output), source)
    built = sum(1 for recipe in order if recipe.name in built_names)
    if failed:
        tui.heading(f"Built {built} of {len(order)}; failed: {', '.join(failed)}"
                    + (f"; skipped: {', '.join(skipped)}" if skipped else ""))
        return 1
    tui.heading(f"Built {len(order)} package{'s' if len(order) != 1 else ''} into {paths.output}")
    return 0


def main(argv: list[str] | None = None) -> int:
    if os.geteuid() == 0:
        # Some upstream Makefiles ignore DESTDIR and install straight into /usr; as an ordinary user that fails
        # harmlessly, as root it would overwrite the build machine's own system.
        tui.error("do not run kbuild as root: builds install into a package folder and need no privileges")
        return 1
    parser = argparse.ArgumentParser(prog="kbuild", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--recipes", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--output", type=Path, help="where built packages go (default build/packages)")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("list", help="every recipe and its state").set_defaults(run=command_list)
    info = commands.add_parser("info", help="one recipe in detail")
    info.add_argument("name")
    info.set_defaults(run=command_info)
    new = commands.add_parser("new", help="write a recipe from a release archive")
    new.add_argument("url")
    new.add_argument("--name")
    new.add_argument("--version")
    new.add_argument("--force", action="store_true")
    new.set_defaults(run=command_new)
    bump = commands.add_parser("bump", help="move a recipe to a new release")
    bump.add_argument("name")
    bump.add_argument("version")
    bump.set_defaults(run=command_bump)
    check = commands.add_parser("check", help="check recipes without building")
    check.add_argument("names", nargs="*")
    check.add_argument("--offline", action="store_true", help="do not look up dependencies")
    check.set_defaults(run=command_check)
    build = commands.add_parser("build", help="build packages")
    build.add_argument("names", nargs="+")
    build.add_argument("--repository", action="store_true",
                       help="take dependencies from Meldra's signed repository, not build/packages")
    build.add_argument("--jobs", "-j", type=int, default=None,
                       help="parallel compile jobs (default: half the threads, at most one per 2 GiB free)")
    build.add_argument("--keep", action="store_true", help="keep the work directory")
    build.add_argument("--keep-going", "-k", action="store_true",
                       help="after a failure, go on with the recipes that do not need it")
    build.set_defaults(run=command_build)
    importer = commands.add_parser("import", help="write recipes from Arch Linux's packaging")
    importer.add_argument("names", nargs="+")
    importer.add_argument("--with-dependencies", action="store_true",
                          help="also import dependencies Meldra does not have")
    importer.add_argument("--force", action="store_true", help="replace existing recipes")
    importer.set_defaults(run=command_import)
    commands.add_parser("outdated", help="recipes Arch Linux has newer releases of").set_defaults(run=command_outdated)
    args = parser.parse_args(argv)
    paths = Paths(args.recipes, args.output)
    if args.command is None:
        if tui.INTERACTIVE and sys.stdin.isatty():
            from kbuild import tui as browser
            return browser.run(paths)
        return command_list(paths, args)
    try:
        return args.run(paths, args)
    except (RecipeError, PackageError, SyncError) as error:
        tui.error(str(error))
        return 1
    except KeyboardInterrupt:
        print()
        tui.error("interrupted")
        return 130
