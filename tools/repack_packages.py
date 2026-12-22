#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run existing .kiln packages back through `kiln build`, so they get its current clean-ups: files owned by root,
and the builder's home directory replaced in file contents. Packages are rewritten in place only when needed.

    repack_packages.py [--packages build/packages] [--jobs 8] [--builder-home /home/someone]
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import os
from pathlib import Path
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kiln.cli import build, builder_home  # noqa: E402


def needs_repack(package: Path, home: bytes) -> bool:
    with tarfile.open(package) as archive:
        for member in archive:
            if member.uid or member.gid or member.uname not in ("", "root") or member.gname not in ("", "root"):
                return True
            if member.isfile() and home in archive.extractfile(member).read():
                return True
    return False


def repack(package: Path) -> str:
    home = builder_home()
    if not needs_repack(package, home):
        return f"clean   {package.name}"
    with tempfile.TemporaryDirectory(prefix="kiln-repack-", dir=package.parent) as temporary:
        stage = Path(temporary)
        with tarfile.open(package) as archive:
            # Our own packages: keep modes (setuid helpers are re-checked by kiln build) and symlinks as they are.
            archive.extractall(stage, filter="fully_trusted")
        output = stage / package.name
        build(stage, output)
        if needs_repack(output, home):
            raise RuntimeError(f"{package.name}: still names the builder after repacking")
        os.replace(output, package)
    return f"repacked {package.name}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--packages", type=Path, default=Path("build/packages"))
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    parser.add_argument("--builder-home", help="the home directory to remove (default: yours)")
    args = parser.parse_args()
    if args.builder_home:
        os.environ["KILN_BUILDER_HOME"] = args.builder_home
    packages = sorted(args.packages.glob("*.kiln"))
    with ProcessPoolExecutor(args.jobs) as pool:
        results = list(pool.map(repack, packages))
    for line in results:
        print(line)
    print(f"{sum(r.startswith('repacked') for r in results)} of {len(packages)} packages repacked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
