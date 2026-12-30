# SPDX-License-Identifier: GPL-2.0-only
"""Mantle against a scratch system root and a scratch EFI system partition."""

from __future__ import annotations

import contextlib
import io
from pathlib import Path
import tempfile
import tomllib
import unittest

from mantle import boot, config, system
from mantle.cli import main
from mantle.model import BY_NAME, SETTINGS, validate


def mantle(*arguments: str) -> tuple[int, str]:
    output = io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
        status = main(list(arguments))
    return status, output.getvalue()


class MantleTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / "root"
        self.esp = Path(self.temporary.name) / "esp"
        for directory in ("etc/meldra/services", "usr/share/zoneinfo/Europe", "usr/share/X11/xkb/symbols"):
            (self.root / directory).mkdir(parents=True)
        for file in ("usr/share/zoneinfo/UTC", "usr/share/zoneinfo/Europe/Berlin", "usr/share/X11/xkb/symbols/us",
                     "usr/share/X11/xkb/symbols/de"):
            (self.root / file).touch()
        (self.root / "etc/hostname").write_text("meldra\n")
        (self.root / "etc/meldra/services/50-bluetooth.service").write_text("command=bluetoothd\n")
        (self.root / "etc/meldra/update.conf").write_text("url = https://example.org/repo/\n")
        (self.esp / "EFI/Meldra").mkdir(parents=True)
        (self.esp / "EFI/Meldra/grubx64.efi").touch()
        self.base = ["--root", str(self.root), "--esp", str(self.esp)]
        self.assertEqual(mantle(*self.base, "init")[0], 0)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_init_records_the_system_and_explains_every_setting(self) -> None:
        text = config.path(self.root).read_text()
        data = tomllib.loads(text)
        self.assertEqual(data["updates"]["repository"], "https://example.org/repo/")
        self.assertTrue(data["services"]["bluetooth"])
        self.assertNotIn("networkmanager", text.split("[services]")[1].split("[updates]")[0].split("bluetooth")[1])
        for setting in SETTINGS:
            self.assertIn(setting.help.split()[0], text)

    def test_set_keeps_comments_and_layout(self) -> None:
        path = config.path(self.root)
        path.write_text(path.read_text().replace("[boot]", "[boot]\n# my own note"))
        self.assertEqual(mantle(*self.base, "set", "boot.timeout", "5")[0], 0)
        text = path.read_text()
        self.assertIn("# my own note", text)
        self.assertIn("timeout = 5", text)
        self.assertEqual(text.count("timeout ="), 1)

    def test_set_refuses_bad_values(self) -> None:
        for name, value in (("boot.timeout", "99"), ("system.hostname", "Not_Valid"), ("boot.recovery", "maybe"),
                            ("nope.nothing", "1")):
            status, output = mantle(*self.base, "set", name, value)
            self.assertEqual(status, 1, (name, output))

    def test_validate_reports_typos(self) -> None:
        _, problems = validate({"boot": {"timeuot": 3}, "sytem": {}})
        self.assertEqual({p.name for p in problems}, {"boot.timeuot", "sytem"})

    def test_apply_system_services_and_updates(self) -> None:
        mantle(*self.base, "set", "system.hostname", "studio")
        mantle(*self.base, "set", "system.timezone", "Europe/Berlin")
        mantle(*self.base, "set", "system.keyboard", "de")
        mantle(*self.base, "set", "services.bluetooth", "false")
        mantle(*self.base, "set", "updates.repository", "https://mirror.example/meldra")
        status, output = mantle(*self.base, "apply", "--yes")
        self.assertEqual(status, 0, output)
        self.assertEqual((self.root / "etc/hostname").read_text(), "studio\n")
        self.assertIn("127.0.1.1 studio", (self.root / "etc/hosts").read_text())
        self.assertEqual(system.current_timezone(self.root), "Europe/Berlin")
        self.assertIn("KEYMAP=de", (self.root / "etc/vconsole.conf").read_text())
        self.assertIn("XKB_DEFAULT_LAYOUT DEFAULT=de", (self.root / "etc/meldra/session-env.conf").read_text())
        self.assertTrue((self.root / "etc/meldra/services.off/50-bluetooth.service").exists())
        self.assertIn("url = https://mirror.example/meldra/", (self.root / "etc/meldra/update.conf").read_text())
        self.assertIn("already matches", mantle(*self.base, "diff")[1])
        mantle(*self.base, "set", "services.bluetooth", "true")
        mantle(*self.base, "apply", "--yes")
        self.assertTrue((self.root / "etc/meldra/services/50-bluetooth.service").exists())
        mantle(*self.base, "set", "updates.automatic-check", "false")
        mantle(*self.base, "apply", "--yes")
        text = (self.root / "etc/meldra/update.conf").read_text()
        self.assertIn("automatic-check = no", text)
        self.assertIn("url = https://mirror.example/meldra/", text)
        self.assertFalse(system.automatic_check(text))
        mantle(*self.base, "set", "updates.automatic-check", "true")
        mantle(*self.base, "apply", "--yes")
        self.assertTrue(system.automatic_check((self.root / "etc/meldra/update.conf").read_text()))

    def test_menu_chainloads_signed_kernel_images(self) -> None:
        from mantle import boot, model
        configuration = {setting.name: setting.default for setting in model.SETTINGS}
        text = boot.menu(configuration, [], uki=True)
        self.assertIn("chainloader /EFI/Meldra/meldra-uki.efi ", text)
        self.assertIn("chainloader /EFI/Meldra/meldra-uki-recovery.efi ", text)
        self.assertIn("-f /EFI/Meldra/meldra-uki.efi.old", text)
        self.assertNotIn("linux /EFI/Meldra/vmlinuz", text)
        self.assertIn("linux /EFI/Meldra/vmlinuz ", boot.menu(configuration, []))

    def test_unknown_time_zone_changes_nothing(self) -> None:
        mantle(*self.base, "set", "system.timezone", "Mars/Olympus")
        status, output = mantle(*self.base, "apply", "--yes")
        self.assertEqual(status, 1)
        self.assertIn("not a time zone", output)

    def test_boot_menu(self) -> None:
        (self.esp / "EFI/Microsoft/Boot").mkdir(parents=True)
        (self.esp / "EFI/Microsoft/Boot/bootmgfw.efi").touch()
        (self.esp / "EFI/fedora").mkdir()
        (self.esp / "EFI/fedora/shimx64.efi").touch()
        self.assertEqual(mantle(*self.base, "apply", "--yes", "--only", "boot")[0], 0)
        menu = (self.esp / "EFI/Meldra/grub.cfg").read_text()
        self.assertIn("root=PARTLABEL=meldra-root", menu)
        self.assertIn("quiet", menu)
        self.assertIn("meldra.recovery", menu)
        self.assertIn("chainloader /EFI/Microsoft/Boot/bootmgfw.efi", menu)
        self.assertIn("menuentry 'Fedora'", menu)
        self.assertIn("save_env meldra_tries", menu)
        self.assertEqual(len((self.esp / "EFI/Meldra/grubenv").read_bytes()), 1024)
        mantle(*self.base, "set", "boot.recovery", "false")
        mantle(*self.base, "set", "boot.fallback", "false")
        mantle(*self.base, "set", "boot.other-systems", "false")
        mantle(*self.base, "apply", "--yes", "--only", "boot")
        menu = (self.esp / "EFI/Meldra/grub.cfg").read_text()
        self.assertNotIn("meldra.recovery", menu)
        self.assertNotIn("save_env", menu)
        self.assertNotIn("Windows", menu)

    def test_grubenv_round_trip(self) -> None:
        path = self.esp / "grubenv"
        boot.write_grubenv(path, {"meldra_tries": "xx", "meldra_prefer": "previous", "empty": ""})
        data = path.read_bytes()
        self.assertEqual(len(data), 1024)
        self.assertTrue(data.startswith(b"# GRUB Environment Block\n"))
        self.assertEqual(boot.read_grubenv(path), {"meldra_tries": "xx", "meldra_prefer": "previous"})

    def test_get_and_check(self) -> None:
        self.assertEqual(mantle(*self.base, "get", "boot.timeout")[1].strip(), "1")
        self.assertEqual(mantle(*self.base, "check")[0], 0)
        config.path(self.root).write_text("[boot]\ntimeout = 'soon'\n")
        self.assertEqual(mantle(*self.base, "check")[0], 1)

    def test_every_setting_default_is_valid(self) -> None:
        for setting in SETTINGS:
            self.assertIsNone(setting.check(setting.default), setting.name)
        self.assertIn("boot.timeout", BY_NAME)


if __name__ == "__main__":
    unittest.main()
