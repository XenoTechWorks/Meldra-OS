# SPDX-License-Identifier: GPL-2.0-only
"""Kiln states and rollback, on a scratch root."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from kiln import pacman, states
from kiln.cli import build, install, remove


def package(work: Path, name: str, version: str, files: dict[str, str], dependencies=()) -> Path:
    unit = work / f"{name}-{version}"
    for relative, text in files.items():
        target = unit / "root" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    deps = ", ".join(f'"{d}"' for d in dependencies)
    (unit / "KILN.toml").write_text(f'[package]\nname = "{name}"\nversion = "{version}"\n'
                                    f'architecture = "x86_64"\ndependencies = [{deps}]\n')
    output = work / f"{name}-{version}.kiln"
    build(unit, output)
    return output


class RollbackTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp())
        self.root = self.directory / "root"
        self.root.mkdir()
        self.work = self.directory / "work"
        self.work.mkdir()
        # A fake root user is not needed: run_states only insists on root for "/".
        install(package(self.work, "base", "1", {"usr/lib/libbase.so.1": "base"}), self.root)
        install(package(self.work, "app", "1.0", {"usr/bin/app": "app one", "usr/share/app/old.txt": "old"},
                        ("base",)), self.root)

    def tearDown(self):
        shutil.rmtree(self.directory)

    def read(self, relative: str) -> str:
        return (self.root / relative).read_text()

    def transaction(self):
        """Like kiln -S app extra: a state, then app upgraded and a new package installed."""
        number = states.save(self.root, ["app"], "kiln -S app extra")
        install(package(self.work, "app", "2.0", {"usr/bin/app": "app two"}, ("base",)), self.root, upgrade=True)
        install(package(self.work, "extra", "1", {"usr/bin/extra": "extra"}), self.root)
        return number

    def rollback(self, *words: str) -> int:
        return pacman.main(["rollback", *words, "--noconfirm", "--root", str(self.root)])

    def test_rollback_restores_files_versions_and_records(self):
        record_before = json.loads((self.root / "var/lib/kiln/installed/app.json").read_text())
        self.transaction()
        self.assertEqual(self.read("usr/bin/app"), "app two")
        self.assertFalse((self.root / "usr/share/app/old.txt").exists())
        self.assertEqual(self.rollback(), 0)
        self.assertEqual(self.read("usr/bin/app"), "app one")
        self.assertEqual(self.read("usr/share/app/old.txt"), "old")          # a file the upgrade removed
        self.assertFalse((self.root / "usr/bin/extra").exists())             # installed since: removed
        self.assertFalse((self.root / "var/lib/kiln/installed/extra.json").exists())
        record_after = json.loads((self.root / "var/lib/kiln/installed/app.json").read_text())
        self.assertEqual(record_after, record_before)                        # the exact record, checksum included

    def test_a_rollback_can_be_undone(self):
        self.transaction()
        self.assertEqual(self.rollback(), 0)
        self.assertEqual(self.rollback(), 0)       # the rollback saved a state of its own: undo it
        self.assertEqual(self.read("usr/bin/app"), "app two")
        self.assertEqual(self.read("usr/bin/extra"), "extra")

    def test_saved_files_are_hard_links_and_cost_no_copy(self):
        number = states.save(self.root, ["app"], "kiln -Syu")
        saved = self.root / states.STATES / str(number) / "packages/app/root/usr/bin/app"
        self.assertEqual(os.stat(saved).st_ino, os.stat(self.root / "usr/bin/app").st_ino)

    def test_rolling_back_further_and_listing(self):
        first = self.transaction()
        states.save(self.root, ["base"], "kiln -S base")
        install(package(self.work, "base", "2", {"usr/lib/libbase.so.2": "base two"}), self.root, upgrade=True)
        rows = states.describe(self.root)
        self.assertEqual([row[2] for row in rows], ["kiln -S app extra", "kiln -S base"])
        self.assertIn("1 changed (app)", rows[0][3])
        self.assertEqual(self.rollback(str(first)), 0)                     # undoes both transactions
        self.assertEqual(self.read("usr/bin/app"), "app one")
        self.assertEqual(self.read("usr/lib/libbase.so.1"), "base")
        self.assertFalse((self.root / "usr/lib/libbase.so.2").exists())

    def test_old_states_are_pruned(self):
        for count in range(states.KEEP + 3):
            states.save(self.root, ["app"], f"kiln -S app #{count}")
        self.assertEqual(len(states.numbers(self.root)), states.KEEP)

    def stale_checksums(self, name: str) -> None:
        """What images built before the strip fix have: records whose checksums are not the files'."""
        path = self.root / "var/lib/kiln/installed" / f"{name}.json"
        record = json.loads(path.read_text())
        for item in record["files"]:
            item["sha256"] = "0" * 64
        path.write_text(json.dumps(record))

    def test_files_left_by_an_old_removal_do_not_block_the_rollback(self):
        self.stale_checksums("app")
        states.save(self.root, ["app"], "kiln -R app")
        remove("app", self.root)
        self.assertTrue((self.root / "usr/bin/app").exists())            # left behind: checksum did not match
        self.assertEqual(self.rollback(), 0)
        record = json.loads((self.root / "var/lib/kiln/installed/app.json").read_text())
        self.assertNotIn("0" * 64, {item.get("sha256") for item in record["files"]})   # true checksums now
        rows = states.describe(self.root)
        self.assertEqual([row[3] for row in rows], ["1 removed (app)", "1 added (app)"])

    def test_a_real_conflict_stops_the_rollback_and_leaves_no_state(self):
        states.save(self.root, ["app"], "kiln -R app")
        remove("app", self.root)
        (self.root / "usr/bin/app").write_text("someone else's file")
        self.assertEqual(self.rollback(), 1)
        self.assertEqual(self.read("usr/bin/app"), "someone else's file")
        self.assertEqual(states.numbers(self.root), [1])

    def test_unknown_state_is_refused(self):
        self.transaction()
        self.assertEqual(self.rollback("99"), 1)
        self.assertEqual(self.read("usr/bin/app"), "app two")              # nothing changed


if __name__ == "__main__":
    unittest.main()
