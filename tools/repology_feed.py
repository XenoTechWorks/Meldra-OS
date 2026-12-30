#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Write Meldra's package list in the form Repology (https://repology.org) reads.

    repology_feed.py [--index build/updates/index.json] [--output build/updates/repology.json]

One entry per package in the update index, with the upstream name and version, summary, licence, homepage, source
download and a link to the recipe that builds it, at the commit being published. Kbuild recipes give their own
summary, licence and homepage; package-metadata.toml covers the rest and records where Meldra's name or version
differs from upstream's. `publish_updates.py build` writes it and `upload` publishes it beside the index, at
https://github.com/XenoTechWorks/Meldra-OS/releases/download/updates/repology.json.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import tomllib

ROOT = Path(__file__).resolve().parent.parent
REPOSITORY = "https://github.com/XenoTechWorks/Meldra-OS"
MAINTAINER = "Meldra OS"
# Lock keys whose name differs from the package's (split packages and renamed builds).
LOCK_KEYS = {"libltdl": "libtool", "libglycin": "glycin", "linux-modules": "linux", "gi-typelibs": "gobject_introspection"}


def revision() -> str:
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "main"


def lock_entry(lock: dict, name: str) -> dict | None:
    key = LOCK_KEYS.get(name, name).replace("-", "_")
    if key == "linux":
        return lock.get("linux")
    for section in ("gnome", "cosmic", "desktop", "runtime"):
        if key in lock.get(section, {}):
            return lock[section][key]
    return None


def recipe_link(name: str, commit: str, scripts: dict[str, str], source: str) -> str:
    recipe = ROOT / "recipes" / source / "recipe.toml"
    if recipe.is_file():
        return f"{REPOSITORY}/blob/{commit}/recipes/{source}/recipe.toml"
    for script, text in scripts.items():
        # A Package("name", ...) recipe, else the first place a build script names the package.
        for pattern in (rf'Package\(\s*"{re.escape(name)}"', rf'"{re.escape(name)}"', rf'\\"{re.escape(name)}\\"'):
            match = re.search(pattern, text)
            if match:
                line = text.count("\n", 0, match.start()) + 1
                return f"{REPOSITORY}/blob/{commit}/tools/{script}#L{line}"
    return f"{REPOSITORY}/tree/{commit}/tools"


def feed(index: dict) -> list[dict]:
    lock = tomllib.loads((ROOT / "sources.lock.toml").read_text(encoding="utf-8"))
    metadata = tomllib.loads((ROOT / "package-metadata.toml").read_text(encoding="utf-8"))
    commit = revision()
    order = ["build_gnome_platform.py", "build_graphics_packages.py", "build_desktop_libraries.py",
             "build_core_packages.py", "build_glibc.py", "build_kernel.py", "build_fonts.py",
             "build_gnome_backgrounds.py", "build_gnome_classics.py", "build_labwc.py", "build_llvm.py",
             "build_mozjs.py", "build_xkeyboard_config.py"]
    scripts = {name: (ROOT / "tools" / name).read_text(encoding="utf-8") for name in order
               if (ROOT / "tools" / name).is_file()}
    entries = []
    for name, package in sorted(index["packages"].items()):
        facts = dict(metadata.get(name, {}))
        source_url = None
        for candidate in dict.fromkeys((name, facts.get("source", name))):   # a split package: its source's recipe
            recipe = ROOT / "recipes" / candidate / "recipe.toml"
            if recipe.is_file():
                parsed = tomllib.loads(recipe.read_text(encoding="utf-8"))
                if candidate == name:
                    for key in ("summary", "license", "homepage"):
                        if parsed.get("package", {}).get(key):
                            facts.setdefault(key, parsed["package"][key])
                url = parsed.get("source", {}).get("url")
                source_url = url.replace("{version}", str(parsed["package"]["version"])) if url else None
                break
            pinned = lock_entry(lock, candidate)
            if pinned and not facts.get("meldra"):
                source_url = pinned.get("url") or next((item["url"] for item in pinned.get("downloads", ())), None)
                break
        entry = {
            "name": facts.get("repology-name", name),
            "binname": name,
            "srcname": facts.get("source", name),
            "version": facts.get("upstream-version", package["version"]),
            "summary": facts.get("summary"),
            "licenses": [facts["license"]] if facts.get("license") else [],
            "homepage": facts.get("homepage"),
            "srcurl": source_url,
            "recipe": recipe_link(name, commit, scripts, facts.get("source", name)),
            "maintainer": MAINTAINER,
        }
        entries.append({key: value for key, value in entry.items() if value})
    return entries


def write(index_path: Path, output: Path) -> list[dict]:
    index = json.loads(index_path.read_text(encoding="utf-8"))
    entries = feed(index)
    document = {"repository": "meldra", "serial": index["serial"], "generated": index["generated"],
                "packages": entries}
    output.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return entries


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--index", type=Path, default=Path("build/updates/index.json"))
    parser.add_argument("--output", type=Path, default=Path("build/updates/repology.json"))
    args = parser.parse_args()
    entries = write(args.index, args.output)
    lacking = [entry["binname"] for entry in entries if not all(entry.get(key) for key in ("summary", "homepage"))]
    print(f"{len(entries)} packages -> {args.output}" + (f"; without summary or homepage: {', '.join(lacking)}"
                                                         if lacking else ""))
    return 1 if lacking else 0


if __name__ == "__main__":
    raise SystemExit(main())
