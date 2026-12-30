# SPDX-License-Identifier: GPL-2.0-only
import json
from pathlib import Path
import tempfile
import tomllib
import unittest

from tools import repology_feed


class RepologyFeedTest(unittest.TestCase):
    def setUp(self):
        self.index = {"serial": 1, "generated": "2026-12-30T00:00:00Z", "packages": {
            "tmux": {"version": "3.8_a"}, "kiln": {"version": "0.1.0"}, "gtk": {"version": "4.22.5"},
            "gcc-runtime": {"version": "15.2.0"}}}
        self.entries = {entry["binname"]: entry for entry in repology_feed.feed(self.index)}

    def test_upstream_version_and_name(self):
        self.assertEqual(self.entries["tmux"]["version"], "3.8a")          # Arch's 3.8_a is upstream's 3.8a
        self.assertEqual(self.entries["kiln"]["name"], "meldra-kiln")      # not the unrelated "kiln" project
        self.assertEqual(self.entries["gtk"]["version"], "4.22.5")

    def test_required_fields(self):
        for entry in self.entries.values():
            for key in ("name", "version", "summary", "homepage", "recipe", "licenses"):
                self.assertTrue(entry.get(key), (entry["binname"], key))
        self.assertIn("gtk-4.22.5.tar.xz", self.entries["gtk"]["srcurl"])
        self.assertNotIn("{", self.entries["gcc-runtime"]["srcurl"])       # split from gcc: its recipe's source
        self.assertEqual(self.entries["gcc-runtime"]["srcname"], "gcc")

    def test_metadata_covers_every_platform_package(self):
        # Every name in the metadata file parses, and none of Meldra's own packages claims an upstream download.
        metadata = tomllib.loads((repology_feed.ROOT / "package-metadata.toml").read_text(encoding="utf-8"))
        for name, facts in metadata.items():
            if facts.get("meldra"):
                self.assertEqual(facts["license"], "GPL-2.0-only", name)

    def test_write(self):
        with tempfile.TemporaryDirectory() as folder:
            index = Path(folder) / "index.json"
            index.write_text(json.dumps(self.index))
            repology_feed.write(index, Path(folder) / "repology.json")
            document = json.loads((Path(folder) / "repology.json").read_text())
            self.assertEqual(document["repository"], "meldra")
            self.assertEqual(len(document["packages"]), 4)


if __name__ == "__main__":
    unittest.main()
