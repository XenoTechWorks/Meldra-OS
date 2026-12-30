# SPDX-License-Identifier: GPL-2.0-only
"""Kiln states and rollback, on a scratch root."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

from kiln import cli, pacman, states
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


class FailedTransactionTests(RollbackTests.__base__):
    """A transaction that fails partway puts the system back by itself."""

    setUp = RollbackTests.setUp
    tearDown = RollbackTests.tearDown
    read = RollbackTests.read

    def records(self) -> dict:
        return {path.name: path.read_text() for path in (self.root / "var/lib/kiln/installed").glob("*.json")}

    def test_a_failed_package_file_install_undoes_the_ones_before_it(self):
        before = self.records()
        upgrade = package(self.work, "app", "2.0", {"usr/bin/app": "app two", "usr/bin/app-new": "new"}, ("base",))
        (self.root / "usr/bin/clash").write_text("not packaged")
        clash = package(self.work, "clash", "1", {"usr/bin/clash": "clash"})
        self.assertEqual(pacman.main(["-U", str(upgrade), str(clash), "--root", str(self.root)]), 1)
        self.assertEqual(self.read("usr/bin/app"), "app one")
        self.assertEqual(self.read("usr/share/app/old.txt"), "old")
        self.assertFalse((self.root / "usr/bin/app-new").exists())
        self.assertEqual(self.records(), before)
        self.assertEqual(states.interrupted(self.root), [])
        self.assertEqual(list((self.root / "var/lib/kiln/installed").glob("*.partial")), [])
        self.assertEqual(states.describe(self.root)[-1][3], "stopped partway; Kiln undid it")

    def test_ctrl_c_partway_undoes_the_transaction(self):
        before = self.records()
        number = states.save(self.root, ["app"], "kiln -Syu")
        with self.assertRaises(KeyboardInterrupt):
            with states.guarded(self.root, number):
                install(package(self.work, "app", "2.0", {"usr/bin/app": "app two"}, ("base",)), self.root,
                        upgrade=True)
                install(package(self.work, "extra", "1", {"usr/bin/extra": "extra"}), self.root)
                raise KeyboardInterrupt
        self.assertEqual(self.read("usr/bin/app"), "app one")
        self.assertFalse((self.root / "usr/bin/extra").exists())
        self.assertEqual(self.records(), before)
        self.assertEqual(states.interrupted(self.root), [])

    def crash_during_install(self, archive: Path, after_files: int) -> None:
        """Kiln dies (power loss) after copying after_files files of archive: the marker stays."""
        number = states.save(self.root, ["app"], "kiln -Syu")
        states.begin(self.root, number)
        real = cli.shutil.copy2
        calls = []

        def copy(*arguments, **keywords):
            if len(calls) >= after_files:
                raise SystemExit("power loss")
            calls.append(1)
            return real(*arguments, **keywords)

        with mock.patch.object(cli.shutil, "copy2", copy), self.assertRaises(SystemExit):
            install(archive, self.root, upgrade=True)

    def test_an_upgrade_cut_off_halfway_is_undone_on_the_next_run(self):
        before = self.records()
        self.crash_during_install(package(self.work, "app", "2.0", {"usr/bin/app": "app two",
                                                                    "usr/bin/zz-new": "new",
                                                                    "usr/bin/zzz-last": "last"}, ("base",)), 2)
        self.assertEqual(self.read("usr/bin/zz-new"), "new")             # written before the crash
        self.assertEqual(states.interrupted(self.root), [1])
        self.assertEqual(pacman.main(["recover", "--root", str(self.root)]), 0)
        self.assertEqual(self.read("usr/bin/app"), "app one")
        self.assertFalse((self.root / "usr/bin/zz-new").exists())        # the journal named it
        self.assertEqual(self.records(), before)
        self.assertEqual(states.interrupted(self.root), [])

    def test_a_new_package_cut_off_halfway_leaves_no_files(self):
        self.crash_during_install(package(self.work, "fresh", "1", {"usr/bin/fa": "a", "usr/bin/fb": "b"}), 1)
        self.assertTrue((self.root / "usr/bin/fa").exists())
        self.assertTrue(states.recover_interrupted(self.root))
        self.assertFalse((self.root / "usr/bin/fa").exists())
        # The package can be installed again without file conflicts.
        install(package(self.work, "fresh", "1", {"usr/bin/fa": "a", "usr/bin/fb": "b"}), self.root)

    def test_a_removal_cut_off_halfway_is_undone(self):
        before = self.records()
        number = states.save(self.root, ["app"], "kiln -R app")
        states.begin(self.root, number)
        real = Path.unlink
        calls = []

        def unlink(path, *arguments, **keywords):
            if calls:                     # the second file: the power goes
                raise SystemExit("power loss")
            calls.append(path)
            return real(path, *arguments, **keywords)

        with mock.patch.object(Path, "unlink", unlink), self.assertRaises(SystemExit):
            remove("app", self.root)
        self.assertEqual(len(calls), 1)
        self.assertEqual(pacman.main(["recover", "--root", str(self.root)]), 0)
        self.assertEqual(self.read("usr/bin/app"), "app one")
        self.assertEqual(self.read("usr/share/app/old.txt"), "old")
        self.assertEqual(self.records(), before)

    def test_a_failure_before_any_change_leaves_no_state(self):
        number = states.save(self.root, ["app"], "kiln -S app")
        with self.assertRaises(RuntimeError):
            with states.guarded(self.root, number):
                raise RuntimeError("download failed")
        self.assertEqual(states.numbers(self.root), [])

    def test_recover_with_nothing_to_do(self):
        self.assertEqual(pacman.main(["recover", "--boot", "--root", str(self.root)]), 0)

    def test_a_cut_off_transaction_is_undone_before_the_next_one(self):
        self.crash_during_install(package(self.work, "app", "2.0", {"usr/bin/app": "app two"}, ("base",)), 0)
        from kiln import sync
        sync.lock(self.root).close()                                     # every changing command takes it
        self.assertEqual(self.read("usr/bin/app"), "app one")
        self.assertEqual(states.interrupted(self.root), [])


if __name__ == "__main__":
    unittest.main()
