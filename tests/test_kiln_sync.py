# SPDX-License-Identifier: GPL-2.0-only
"""Kiln's pacman-style commands against a small signed repository on disk."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from kiln import pacman
from kiln.cli import build, main as kiln_main


def run(*arguments: str) -> tuple[int, str]:
    output = io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
        status = pacman.main(list(arguments))
    return status, output.getvalue()


class Repository:
    """A repository directory with an Ed25519 key, and a system root that trusts it."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.repo = base / "repo"
        self.root = base / "root"
        self.repo.mkdir()
        (self.root / "etc/meldra").mkdir(parents=True)
        (self.root / "usr/share/meldra").mkdir(parents=True)
        self.key = base / "key.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", str(self.key)], check=True,
                       capture_output=True)
        subprocess.run(["openssl", "pkey", "-in", str(self.key), "-pubout", "-out",
                        str(self.root / "usr/share/meldra/update-key.pub")], check=True, capture_output=True)
        (self.root / "etc/meldra/update.conf").write_text(f"url = {self.repo.as_uri()}/\n")
        self.packages: dict[str, dict] = {}
        self.serial = 0

    def add(self, name: str, version: str, dependencies: tuple[str, ...] = (), content: str = "") -> None:
        source = self.base / f"src-{name}-{version}"
        (source / "root/usr/share" / name).mkdir(parents=True)
        (source / "root/usr/share" / name / "data").write_text(content or f"{name} {version}\n")
        listed = ", ".join(f'"{item}"' for item in dependencies)
        (source / "KILN.toml").write_text(
            f'[package]\nname = "{name}"\nversion = "{version}"\ndependencies = [{listed}]\n')
        file = f"{name}-{version}.kiln"
        build(source, self.repo / file)
        data = (self.repo / file).read_bytes()
        self.packages[name] = {"version": version, "file": file, "sha256": hashlib.sha256(data).hexdigest(),
                               "size": len(data), "dependencies": list(dependencies)}

    def publish(self, serial: int | None = None) -> None:
        self.serial = serial if serial is not None else self.serial + 1
        index = self.repo / "index.json"
        index.write_text(json.dumps({"format": 1, "serial": self.serial, "packages": self.packages}))
        subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(self.key), "-rawin", "-in", str(index),
                        "-out", str(self.repo / "index.json.sig")], check=True)

    def record(self, name: str) -> dict:
        return json.loads((self.root / "var/lib/kiln/installed" / f"{name}.json").read_text())


class KilnSyncTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.r = Repository(Path(self.temporary.name))
        self.r.add("libfoo", "1.0")
        self.r.add("foo-player", "2.0", ("libfoo",))
        self.r.add("bar", "1.0")
        self.r.publish()
        self.root = str(self.r.root)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def kiln(self, *arguments: str) -> tuple[int, str]:
        return run(*arguments, "--root", self.root, "--noconfirm")

    def test_install_by_name_pulls_in_dependencies(self) -> None:
        status, output = self.kiln("-Sy", "foo-player")
        self.assertEqual(status, 0, output)
        self.assertTrue((self.r.root / "usr/share/libfoo/data").is_file())
        self.assertEqual(self.r.record("foo-player")["reason"], "explicit")
        self.assertEqual(self.r.record("libfoo")["reason"], "dependency")
        self.assertLess(output.index("(1/2) installing libfoo"), output.index("(2/2) installing foo-player"))

    def test_search_info_and_queries(self) -> None:
        self.kiln("-Sy", "bar")
        status, output = self.kiln("-Ss", "foo")
        self.assertEqual(status, 0)
        self.assertIn("meldra/foo-player 2.0", output)
        self.assertIn("meldra/libfoo 1.0", output)
        self.assertNotIn("bar", output)
        self.assertIn("[installed]", self.kiln("-Ss", "bar")[1])
        self.assertIn("Depends On", self.kiln("-Si", "foo-player")[1])
        self.assertEqual(self.kiln("-Q")[1].strip(), "bar 1.0")
        self.assertIn("/usr/share/bar/data", self.kiln("-Ql", "bar")[1])
        self.assertIn("is owned by bar 1.0", self.kiln("-Qo", str(self.r.root / "usr/share/bar/data"))[1]
                      .replace(self.root, ""))

    def test_remove_recursive_takes_unneeded_dependencies(self) -> None:
        self.kiln("-Sy", "foo-player")
        status, output = self.kiln("-R", "libfoo")
        self.assertEqual(status, 1)
        self.assertIn("would break", output)
        self.assertEqual(self.kiln("-Rs", "foo-player")[0], 0)
        self.assertFalse((self.r.root / "usr/share/libfoo/data").exists())
        self.assertEqual(self.kiln("-Q")[1].strip(), "")

    def test_base_system_is_protected(self) -> None:
        self.r.add("glibc", "2.44")
        self.r.publish()
        self.kiln("-Sy", "glibc")
        status, output = self.kiln("-R", "glibc")
        self.assertEqual(status, 1)
        self.assertIn("base system", output)

    def test_system_upgrade(self) -> None:
        self.kiln("-Sy", "foo-player", "bar")
        self.r.add("libfoo", "1.1")
        self.r.publish()
        self.assertEqual(self.kiln("-Sy")[0], 0)
        self.assertIn("libfoo 1.0 -> 1.1", self.kiln("-Qu")[1])
        status, output = self.kiln("-Su")
        self.assertEqual(status, 0, output)
        self.assertEqual(self.r.record("libfoo")["version"], "1.1")
        self.assertEqual(self.r.record("libfoo")["reason"], "dependency")
        self.assertIn("there is nothing to do", self.kiln("-Syu")[1])

    def test_needed_skips_current_packages(self) -> None:
        self.kiln("-Sy", "bar")
        self.assertIn("up to date -- skipping", self.kiln("-S", "--needed", "bar")[1])

    def test_unknown_package(self) -> None:
        status, output = self.kiln("-Sy", "nonexistent")
        self.assertEqual(status, 1)
        self.assertIn("target not found: nonexistent", output)

    def test_refuses_tampered_or_older_index(self) -> None:
        self.assertEqual(self.kiln("-Sy")[0], 0)
        index = self.r.repo / "index.json"
        index.write_text(index.read_text().replace('"2.0"', '"9.9"'))
        status, output = self.kiln("-Sy")
        self.assertEqual(status, 1)
        self.assertIn("not signed", output)
        self.r.publish(serial=0)
        status, output = self.kiln("-Sy")
        self.assertEqual(status, 1)
        self.assertIn("refusing to go back", output)

    def test_refuses_package_that_does_not_match_the_index(self) -> None:
        self.kiln("-Sy")
        with (self.r.repo / self.r.packages["bar"]["file"]).open("ab") as archive:
            archive.write(b"x")
        status, output = self.kiln("-S", "bar")
        self.assertEqual(status, 1)
        self.assertFalse((self.r.root / "var/lib/kiln/installed/bar.json").exists())

    def test_local_package_file(self) -> None:
        status, output = self.kiln("-U", str(self.r.repo / self.r.packages["bar"]["file"]))
        self.assertEqual(status, 0, output)
        self.assertEqual(self.r.record("bar")["reason"], "explicit")

    def test_word_commands_still_work(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            kiln_main(["--root", self.root, "install", str(self.r.repo / self.r.packages["bar"]["file"])])
            kiln_main(["--root", self.root, "list"])
        self.assertIn("bar 1.0", output.getvalue())

    def test_bad_options(self) -> None:
        self.assertIn("only one operation", run("-SR", "x")[1])
        self.assertIn("invalid option for -R", run("-Ry", "x")[1])


if __name__ == "__main__":
    unittest.main()
