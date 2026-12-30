#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Make Meldra's signed update repository from built packages (meldra-update reads it on installed systems).

    publish_updates.py new-key
        Make the Ed25519 update signing key: the private key goes to ~/.config/meldra/update-signing-key.pem
        (mode 0600; never commit it, and keep a backup: installed systems accept only updates it signed), the
        public key to keys/meldra-update.pub, which images ship as /usr/share/meldra/update-key.pub.

    publish_updates.py build [--packages build/packages] [--output build/updates] [--channel stable]
        Write OUTPUT/index.json (the newest .kiln of each package, with its version, SHA-256, size and
        dependencies, and a serial one above the previous index in OUTPUT), sign it as OUTPUT/index.json.sig, and
        copy the packages beside it, with repology.json (tools/repology_feed.py). Upload the whole directory to the address in /etc/meldra/update.conf.

    publish_updates.py upload [--output build/updates] [--release updates]
        Upload OUTPUT to a GitHub release of this repository with gh (packages already there are skipped; the
        index and signature are replaced last, so clients never see an index whose packages are missing).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import time
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.assemble_gnome_rootfs import newest_packages  # noqa: E402
from tools import repology_feed  # noqa: E402

KEY = Path.home() / ".config/meldra/update-signing-key.pem"
PUBLIC = Path("keys/meldra-update.pub")


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            result.update(block)
    return result.hexdigest()


def manifest(path: Path) -> dict:
    with tarfile.open(path, "r:*") as archive:
        data = archive.extractfile("KILN.toml")
        if data is None:
            raise RuntimeError(f"{path}: no KILN.toml")
        return tomllib.loads(data.read().decode())["package"]


def new_key(_: argparse.Namespace) -> int:
    if KEY.exists():
        print(f"{KEY} already exists; not replacing it (installed systems trust its public key)", file=sys.stderr)
        return 1
    KEY.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(KEY.parent, 0o700)
    old_umask = os.umask(0o077)
    try:
        subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", str(KEY)], check=True)
    finally:
        os.umask(old_umask)
    PUBLIC.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["openssl", "pkey", "-in", str(KEY), "-pubout", "-out", str(PUBLIC)], check=True)
    print(f"private key: {KEY} (back it up somewhere safe; do not commit it)")
    print(f"public key:  {PUBLIC} (commit this; images trust it)")
    return 0


def build_repository(args: argparse.Namespace) -> int:
    if not KEY.is_file():
        print(f"no signing key at {KEY}: run `{sys.argv[0]} new-key` first", file=sys.stderr)
        return 1
    # The same choice images are assembled from: the highest version of each package.
    newest = newest_packages(args.packages)
    args.output.mkdir(parents=True, exist_ok=True)
    previous = args.output / "index.json"
    serial = json.loads(previous.read_text(encoding="utf-8"))["serial"] + 1 if previous.is_file() else 1
    packages = {}
    for name, (path, package) in sorted(newest.items()):
        target = args.output / path.name
        if not target.is_file() or digest(target) != digest(path):
            shutil.copy2(path, target)
        packages[name] = {"version": str(package["version"]), "file": path.name, "sha256": digest(path),
                          "size": path.stat().st_size, "dependencies": package.get("dependencies", [])}
    for name, entry in packages.items():
        missing = [dependency for dependency in entry["dependencies"] if dependency not in packages]
        if missing:
            print(f"{name} depends on packages that are not built: {', '.join(missing)}", file=sys.stderr)
            return 1
    index = {"format": 1, "channel": args.channel, "serial": serial,
             "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "packages": packages}
    staged = args.output / "index.json.new"
    staged.write_text(json.dumps(index, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    signature = args.output / "index.json.sig.new"
    subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(KEY), "-rawin", "-in", str(staged),
                    "-out", str(signature)], check=True)
    subprocess.run(["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(PUBLIC), "-rawin", "-in", str(staged),
                    "-sigfile", str(signature)], check=True, stdout=subprocess.DEVNULL)
    staged.replace(args.output / "index.json")
    signature.replace(args.output / "index.json.sig")
    wanted = {entry["file"] for entry in packages.values()} | {"index.json", "index.json.sig", "repology.json"}
    for stale in args.output.glob("*.kiln"):
        if stale.name not in wanted:
            stale.unlink()
    # The same list for Repology (repology.org), which compares versions across distributions.
    repology_feed.write(args.output / "index.json", args.output / "repology.json")
    total = sum(entry["size"] for entry in packages.values())
    print(f"index {serial}: {len(packages)} packages, {total / 1e9:.2f} GB, signed -> {args.output}")
    return 0


def upload(args: argparse.Namespace) -> int:
    index = json.loads((args.output / "index.json").read_text(encoding="utf-8"))
    exists = subprocess.run(["gh", "release", "view", args.release], capture_output=True, text=True)
    if exists.returncode != 0:
        subprocess.run(["gh", "release", "create", args.release, "--title", "Meldra updates",
                        "--notes", "Signed package repository read by meldra-update. Not an installable release.",
                        "--prerelease"], check=True)
    # name -> sha256 of what the release holds now; a package rebuilt under the same version is replaced.
    release_id = subprocess.run(["gh", "api", f"repos/{{owner}}/{{repo}}/releases/tags/{args.release}", "--jq", ".id"],
                                capture_output=True, text=True, check=True).stdout.strip()
    listing = subprocess.run(["gh", "api", "--paginate", f"repos/{{owner}}/{{repo}}/releases/{release_id}/assets?per_page=100",
                              "--jq", '.[] | .name + " " + (.digest // "")'],
                             capture_output=True, text=True, check=True)
    present = {}
    for line in listing.stdout.splitlines():
        name, _, digest_value = line.partition(" ")
        present[name] = digest_value.removeprefix("sha256:")
    for entry in index["packages"].values():
        if present.get(entry["file"]) != entry["sha256"]:
            subprocess.run(["gh", "release", "upload", args.release, "--clobber", str(args.output / entry["file"])],
                           check=True)
    subprocess.run(["gh", "release", "upload", args.release, "--clobber", str(args.output / "index.json.sig"),
                    str(args.output / "index.json")], check=True)
    if (args.output / "repology.json").is_file():
        subprocess.run(["gh", "release", "upload", args.release, "--clobber", str(args.output / "repology.json")],
                       check=True)
    print(f"uploaded index {index['serial']} to release {args.release}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("new-key").set_defaults(run=new_key)
    build_parser = commands.add_parser("build")
    build_parser.add_argument("--packages", type=Path, default=Path("build/packages"))
    build_parser.add_argument("--output", type=Path, default=Path("build/updates"))
    build_parser.add_argument("--channel", default="stable")
    build_parser.set_defaults(run=build_repository)
    upload_parser = commands.add_parser("upload")
    upload_parser.add_argument("--output", type=Path, default=Path("build/updates"))
    upload_parser.add_argument("--release", default="updates")
    upload_parser.set_defaults(run=upload)
    args = parser.parse_args()
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
