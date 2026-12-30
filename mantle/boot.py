# SPDX-License-Identifier: GPL-2.0-only
"""[boot]: the boot menu on the EFI system partition, and Meldra's boot-failure fallback.

An installed Meldra boots firmware -> shim -> GRUB (\\EFI\\Meldra\\grubx64.efi) -> the kernel. GRUB reads
\\EFI\\Meldra\\grub.cfg, which Mantle writes from [boot]; nothing else edits it.

Fallback: GRUB's environment block (\\EFI\\Meldra\\grubenv) counts starts. Each start GRUB adds an x to
meldra_tries and saves it; once Meldra is up, `mantle boot-ok` (a Hearth service) clears it. If it reaches xxx,
three starts in a row never got that far, so GRUB starts the previous kernel and records meldra_prefer=previous,
which keeps the previous kernel the default until a new kernel is installed or `mantle boot-reset` is run.
"""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import tempfile

from .model import Configuration
from .system import Change, read, write

# What every Meldra entry needs to find and start the installed system; [boot] kernel-options come after these.
# The installer used to write these itself; it now has Mantle write the menu.
# The last console= is /dev/console, where the disk unlock prompt appears, so the screen (tty0) must come last;
# messages still go to the serial port too.
BASE_OPTIONS = ("rdinit=/init root=PARTLABEL=meldra-root rootfstype=ext4 rootwait rw init=/sbin/hearth "
                "console=ttyS0,115200 console=tty0")
BOOT_CONFIG = "etc/meldra/boot.conf"
GRUBENV_SIZE = 1024
GRUBENV_HEADER = "# GRUB Environment Block\n"
# Boot loaders other systems put on the EFI system partition, best first.
LOADERS = ("shimx64.efi", "grubx64.efi", "systemd-bootx64.efi", "BOOTX64.EFI")
NAMES = {"ubuntu": "Ubuntu", "fedora": "Fedora", "debian": "Debian", "opensuse": "openSUSE", "arch": "Arch Linux",
         "manjaro": "Manjaro", "pop": "Pop!_OS", "linuxmint": "Linux Mint", "systemd": "systemd-boot",
         "centos": "CentOS", "rocky": "Rocky Linux", "almalinux": "AlmaLinux", "nixos": "NixOS"}


class BootError(Exception):
    pass


def boot_settings(root: Path) -> dict[str, str]:
    text = read(root / BOOT_CONFIG)
    return dict(line.split("=", 1) for line in text.split() if "=" in line)


def installed(root: Path) -> bool:
    """Whether root is an installed system (the installer records its EFI system partition); live systems are not."""
    return (root / BOOT_CONFIG).is_file()


@contextmanager
def mounted_esp(root: Path, esp: Path | None):
    """The EFI system partition's mount point: esp if given (the installer's), otherwise the partition recorded in
    /etc/meldra/boot.conf, mounted for as long as it is needed."""
    if esp is not None:
        yield esp
        return
    settings = boot_settings(root)
    partuuid = settings.get("esp_partuuid", "")
    if not partuuid:
        raise BootError(f"/{BOOT_CONFIG} does not say which partition is the EFI system partition")
    device = Path("/dev/disk/by-partuuid") / partuuid
    if not device.exists():
        result = subprocess.run(["blkid", "-t", f"PARTUUID={partuuid}", "-o", "device"], capture_output=True, text=True)
        if result.returncode != 0 or not result.stdout.strip():
            raise BootError("the EFI system partition was not found")
        device = Path(result.stdout.strip().splitlines()[0])
    with tempfile.TemporaryDirectory(prefix="mantle-esp-") as mountpoint:
        if subprocess.run(["mount", "-t", "vfat", str(device), mountpoint]).returncode != 0:
            raise BootError(f"could not mount the EFI system partition ({device})")
        try:
            yield Path(mountpoint)
        finally:
            subprocess.run(["umount", mountpoint], check=False)


# --- other systems ---

def other_systems(esp: Path) -> list[tuple[str, str]]:
    """(menu title, loader path on the partition) for each other system on this EFI system partition."""
    found = []
    windows = esp / "EFI/Microsoft/Boot/bootmgfw.efi"
    if windows.is_file():
        found.append(("Windows", "/EFI/Microsoft/Boot/bootmgfw.efi"))
    efi = esp / "EFI"
    if efi.is_dir():
        for directory in sorted(efi.iterdir(), key=lambda p: p.name.lower()):
            if not directory.is_dir() or directory.name.lower() in ("meldra", "boot", "microsoft"):
                continue
            for loader in LOADERS:
                match = next((p for p in directory.iterdir() if p.name.lower() == loader.lower()), None)
                if match:
                    title = NAMES.get(directory.name.lower(), directory.name)
                    found.append((title, f"/EFI/{directory.name}/{match.name}"))
                    break
    return found


# --- grub.cfg ---

def quote(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


def menu(configuration: Configuration, others: list[tuple[str, str]], uki: bool = False) -> str:
    """\\EFI\\Meldra\\grub.cfg for these settings. uki: the EFI system partition holds Meldra's signed unified
    kernel images (meldra-uki), which GRUB chainloads; with Secure Boot on they use the command line signed into
    them, and the options given here apply only with Secure Boot off."""
    options = " ".join([BASE_OPTIONS, *configuration["boot.kernel-options"]])
    recovery_options = " ".join([BASE_OPTIONS, "meldra.recovery"])
    previous = "/EFI/Meldra/meldra-uki.efi.old" if uki else "/EFI/Meldra/vmlinuz.old"

    def start(image: str, kernel: str, arguments: str, indent: str = "    ") -> list[str]:
        if uki:
            return [f"{indent}chainloader /EFI/Meldra/{image} {arguments}"]
        return [f"{indent}linux /EFI/Meldra/{kernel} {arguments}",
                f"{indent}initrd /EFI/Meldra/ucode.img /EFI/Meldra/initrd.img"]
    timeout = configuration["boot.timeout"]
    lines = [
        "# Written by Mantle from /etc/meldra/system.toml ([boot]). Change that file, then run",
        "# `sudo mantle apply`: edits made here are replaced the next time it runs.",
        "",
        "set default=meldra",
        f"set timeout={timeout}",
        "set timeout_style=menu" if configuration["boot.show-menu"] else "set timeout_style=hidden",
    ]
    if configuration["boot.fallback"]:
        lines += [
            "",
            "# Fallback: count starts until Meldra reports it is up (mantle boot-ok); after three that never got",
            "# there, start the previous kernel, and keep it the default until a new kernel is installed.",
            "if [ -f ${prefix}/grubenv ]; then",
            "    load_env meldra_tries meldra_prefer",
            f"    if [ \"${{meldra_tries}}\" = \"xxx\" -a -f {previous} ]; then",
            "        set meldra_prefer=previous",
            "        set meldra_tries=",
            "    elif [ \"${meldra_tries}\" = \"xx\" ]; then",
            "        set meldra_tries=xxx",
            "    elif [ \"${meldra_tries}\" = \"x\" ]; then",
            "        set meldra_tries=xx",
            "    else",
            "        set meldra_tries=x",
            "    fi",
            "    save_env meldra_tries meldra_prefer",
            f"    if [ \"${{meldra_prefer}}\" = \"previous\" -a -f {previous} ]; then",
            "        set default=meldra-previous",
            "    fi",
            "fi",
        ]
    lines += [
        "",
        "menuentry 'Meldra OS' --id meldra {",
        *start("meldra-uki.efi", "vmlinuz", options),
        "}",
    ]
    if configuration["boot.previous-kernel"] or configuration["boot.fallback"]:
        lines += [
            f"if [ -f {previous} ]; then",
            "    menuentry 'Meldra OS (previous kernel)' --id meldra-previous {",
            *start("meldra-uki.efi.old", "vmlinuz.old", options, "        "),
            "    }",
            "fi",
        ]
    if configuration["boot.recovery"]:
        lines += [
            "menuentry 'Meldra OS (recovery mode)' --id meldra-recovery {",
            *start("meldra-uki-recovery.efi", "vmlinuz", recovery_options),
            "}",
        ]
    if configuration["boot.other-systems"]:
        for title, loader in others:
            identifier = "other-" + "".join(c if c.isalnum() else "-" for c in title.lower())
            lines += [
                f"menuentry {quote(title)} --id {identifier} {{",
                f"    chainloader {loader}",
                "}",
            ]
    if configuration["boot.firmware-settings"]:
        lines += [
            "menuentry 'Firmware settings' --id firmware {",
            "    fwsetup",
            "}",
        ]
    return "\n".join(lines) + "\n"


def summary(text: str) -> tuple[str, list[str]]:
    """How a grub.cfg behaves ("menu hidden, 1 s"), and its entries."""
    timeout = next((line.split("=", 1)[1] for line in text.splitlines() if line.startswith("set timeout=")), "?")
    shown = "set timeout_style=menu" in text
    entries = [line.split("'")[1] for line in text.splitlines() if line.strip().startswith("menuentry '")]
    fallback = ", fallback on" if "save_env" in text else ", fallback off"
    return f"menu {'shown' if shown else 'hidden'}, {timeout} s{fallback}", entries


def describe_change(old: str, new: str) -> tuple[str, str]:
    """Both menus in words, naming entries only where they differ."""
    if not old.strip():
        return "(no menu)", summary(new)[0] + "; " + ", ".join(summary(new)[1])
    (old_behaviour, old_entries), (new_behaviour, new_entries) = summary(old), summary(new)
    if old_entries != new_entries:
        old_behaviour += "; " + (", ".join(old_entries) or "no entries")
        new_behaviour += "; " + (", ".join(new_entries) or "no entries")
    if old_behaviour == new_behaviour:   # same behaviour and entries, different text (edited by hand)
        old_behaviour, new_behaviour = "edited by hand", "as system.toml says"
    return old_behaviour, new_behaviour


# --- the environment block ---

def read_grubenv(path: Path) -> dict[str, str]:
    values = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key] = value
    return values


def write_grubenv(path: Path, values: dict[str, str]) -> None:
    """GRUB's environment block: exactly 1024 bytes, padded with #, so GRUB can rewrite it in place."""
    body = GRUBENV_HEADER + "".join(f"{key}={value}\n" for key, value in values.items() if value != "")
    if len(body) > GRUBENV_SIZE:
        raise BootError("the GRUB environment block is full")
    data = (body + "#" * (GRUBENV_SIZE - len(body))).encode()
    path.write_bytes(data)


def boot_changes(root: Path, configuration: Configuration, esp: Path | None) -> list[Change]:
    if esp is None and not installed(root):
        return []   # the live system boots from its medium, whose menu is fixed
    if esp is None and root.resolve() == Path("/") and os.geteuid() != 0:
        # Reading the menu means mounting the EFI system partition, which only root may do.
        return [Change("boot", "not checked", "run with sudo to compare the boot menu", lambda: None)]

    changes = []
    with mounted_esp(root, esp) as mountpoint:
        meldra = mountpoint / "EFI/Meldra"
        if not (meldra / "grubx64.efi").is_file():
            raise BootError("this system boots without GRUB (installed before Meldra's Secure Boot chain); "
                            "its boot menu cannot be managed yet")
        wanted = menu(configuration, other_systems(mountpoint), uki=(meldra / "meldra-uki.efi").is_file())
        current = read(meldra / "grub.cfg") + "\n"
        fallback_copy = boot_settings(root).get("fallback_loader") == "yes" and (mountpoint / "EFI/BOOT").is_dir()
        if current != wanted or (fallback_copy and read(mountpoint / "EFI/BOOT/grub.cfg") + "\n" != wanted):
            def apply(wanted: str = wanted) -> None:
                with mounted_esp(root, esp) as target:
                    write(target / "EFI/Meldra/grub.cfg", wanted)
                    if boot_settings(root).get("fallback_loader") == "yes" and (target / "EFI/BOOT").is_dir():
                        write(target / "EFI/BOOT/grub.cfg", wanted)
                    if not (target / "EFI/Meldra/grubenv").is_file():
                        write_grubenv(target / "EFI/Meldra/grubenv", {})

            old, new = describe_change(current, wanted)
            changes.append(Change("boot", old, new, apply, note="from the next start"))
        elif not (meldra / "grubenv").is_file():
            changes.append(Change("boot.fallback", "no start counter", "start counter",
                                  lambda: _create_grubenv(root, esp)))
    return changes


def _create_grubenv(root: Path, esp: Path | None) -> None:
    with mounted_esp(root, esp) as target:
        write_grubenv(target / "EFI/Meldra/grubenv", {})


def boot_ok(root: Path) -> str:
    """Meldra is up: clear the start counter. Returns what happened, for the log."""
    if not installed(root):
        return "not an installed system"
    with mounted_esp(root, None) as mountpoint:
        path = mountpoint / "EFI/Meldra/grubenv"
        values = read_grubenv(path)
        if not path.is_file():
            return "no start counter"
        prefer = values.get("meldra_prefer", "")
        if values.get("meldra_tries"):
            values["meldra_tries"] = ""
            write_grubenv(path, values)
        if prefer == "previous":
            return ("the new kernel failed to start three times, so this start used the previous one; "
                    "`sudo mantle boot-reset` tries the new kernel again")
        return "start counter cleared"


def boot_reset(root: Path) -> None:
    """Forget a fallback: the next start uses the current kernel again (also run after a new kernel is installed)."""
    if not installed(root):
        return
    with mounted_esp(root, None) as mountpoint:
        path = mountpoint / "EFI/Meldra/grubenv"
        if path.is_file():
            write_grubenv(path, {})
