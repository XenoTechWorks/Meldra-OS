#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Configure and build Meldra's pinned Linux baseline.

Produces build/bzImage and two Kiln packages in --packages:
  linux          the kernel image as /boot/vmlinuz (the installer copies it to the EFI system partition)
  linux-modules  /usr/lib/modules/<release> with modules.dep etc., for Wi-Fi, GPU and audio drivers that
                 load firmware from the root filesystem

With Meldra's Secure Boot key present (~/.config/meldra/secureboot-key.pem, see tools/secureboot.py), the kernel
image is signed with it; without it the kernel still boots, with Secure Boot off.

--jobs defaults to MELDRA_JOBS or 2: the maintainer's machine has no CPU fan. CI passes $(nproc).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib


def run(command: list[str], *, cwd: Path | None = None) -> None:
    print("+", " ".join(command), flush=True)
    subprocess.run(command, cwd=cwd, check=True)


def packaged_depmod(packages: Path, stage: Path, release: str) -> bool:
    """Run Meldra's pinned kmod when the build host does not provide depmod."""
    candidates = {name: sorted(packages.glob(f"{name}-*.kiln"), key=lambda path: path.stat().st_mtime)
                  for name in ("glibc", "kmod")}
    if not all(candidates.values()):
        return False
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from kiln.cli import install
    with tempfile.TemporaryDirectory(prefix="meldra-depmod-") as temporary:
        root = Path(temporary)
        install(candidates["glibc"][-1], root)
        install(candidates["kmod"][-1], root)
        loader = root / "lib64/ld-linux-x86-64.so.2"
        depmod = root / "usr/sbin/depmod"
        if not loader.is_file() or not depmod.exists():
            return False
        libraries = ":".join(str(root / path) for path in ("lib64", "usr/lib64", "usr/lib"))
        run([str(loader), "--library-path", libraries, str(depmod), "-b", str(stage / "usr"), release])
    return True


def package_kernel(source: Path, output: Path, packages: Path, version: str) -> None:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from kiln.cli import build
    release = subprocess.run(["make", "-s", f"O={output}", "kernelrelease"], cwd=source, capture_output=True,
                             text=True, check=True).stdout.strip()
    work = output / "meldra-packages"
    shutil.rmtree(work, ignore_errors=True)
    packages.mkdir(parents=True, exist_ok=True)

    kernel = work / "linux"
    (kernel / "root/boot").mkdir(parents=True)
    shutil.copy2(output / "arch/x86/boot/bzImage", kernel / "root/boot/vmlinuz")
    (kernel / "root/boot/meldra-kernel-release").write_text(release + "\n", encoding="utf-8")
    write_manifest(kernel / "KILN.toml", "linux", version, ("linux-modules",))
    print(build(kernel, packages / f"linux-{version}.kiln"))

    modules = work / "linux-modules"
    stage = modules / "root"
    stage.mkdir(parents=True)
    run(["make", f"O={output}", f"INSTALL_MOD_PATH={stage / 'usr'}", "INSTALL_MOD_STRIP=1", "DEPMOD=true",
         "modules_install"], cwd=source)
    tree = stage / "usr/lib/modules" / release
    for link in ("build", "source"):
        (tree / link).unlink(missing_ok=True)
    # Prefer the host tool, but keep kernel packaging reproducible on minimal hosts by falling back to Meldra's
    # already-pinned kmod package through its own loader. Module metadata is architecture data, not host ABI.
    if shutil.which("depmod") or Path("/sbin/depmod").exists():
        # The modules live in usr/lib/modules (Meldra's /lib is a link to usr/lib), so usr is depmod's base.
        run([shutil.which("depmod") or "/sbin/depmod", "-b", str(stage / "usr"), release])
    elif not packaged_depmod(packages, stage, release):
        raise RuntimeError("depmod is required: install host kmod or build the glibc and kmod Kiln packages")
    if not (tree / "modules.dep").is_file():
        raise RuntimeError("modules.dep was not written")
    write_manifest(modules / "KILN.toml", "linux-modules", version, ())
    print(build(modules, packages / f"linux-modules-{version}.kiln"))


def dropped_options(fragment: Path, config: Path) -> list[str]:
    """Options the fragment sets that olddefconfig did not keep (misspelt, or a dependency is missing)."""
    final = {}
    for line in config.read_text(encoding="utf-8").splitlines():
        if line.startswith("CONFIG_") and "=" in line:
            key, _, value = line.partition("=")
            final[key] = value
        elif line.startswith("# CONFIG_") and line.endswith(" is not set"):
            final[line[2:-11]] = "n"
    dropped = []
    for line in fragment.read_text(encoding="utf-8").splitlines():
        if line.startswith("CONFIG_") and "=" in line:
            key, _, value = line.partition("=")
            if final.get(key, "n") != value and not (value == "n" and key not in final):
                dropped.append(f"{key}={value} (now {final.get(key, 'unset')})")
    return dropped


def sign_kernel(image: Path) -> bool:
    """Sign the kernel's EFI stub with Meldra's Secure Boot key, if this machine has it."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from tools.secureboot import KEY, CERT, sign
    if not KEY.is_file():
        print(f"warning: {KEY} is missing: the kernel is unsigned and boots only with Secure Boot off", flush=True)
        return False
    sign(image)
    return True


def write_manifest(path: Path, name: str, version: str, dependencies: tuple[str, ...]) -> None:
    listed = ", ".join(f'"{item}"' for item in dependencies)
    path.write_text(f'[package]\nname = "{name}"\nversion = "{version}"\n'
                    f'description = "Linux kernel for Meldra"\ndependencies = [{listed}]\n', encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lock", type=Path, default=Path("sources.lock.toml"))
    parser.add_argument("--output", type=Path, default=Path("build/linux"))
    parser.add_argument("--jobs", type=int, default=int(os.environ.get("MELDRA_JOBS", "2")))
    parser.add_argument("--packages", type=Path, default=Path("build/packages"))
    parser.add_argument("--configure-only", action="store_true")
    args = parser.parse_args()
    linux = tomllib.loads(args.lock.read_text(encoding="utf-8"))["linux"]
    source = (Path("upstream") / f"linux-{linux['version']}").resolve()
    if not (source / ".meldra-source").is_file():
        parser.error("verified kernel source missing; run tools/fetch_sources.py")
    if shutil.which("make") is None:
        parser.error("make is required")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    host_tools = Path("build/host-tools/bin").resolve()
    environment = os.environ.copy()
    if host_tools.is_dir():
        environment["PATH"] = f"{host_tools}:{environment['PATH']}"
    os.environ.update({"PATH": environment["PATH"]})
    # The kernel records who built it, and where (`uname -v`, /proc/version, the boot log). Say Meldra instead of
    # the builder's user and computer names, and keep source paths out of its strings.
    os.environ.update({"KBUILD_BUILD_USER": "meldra", "KBUILD_BUILD_HOST": "meldra-build"})
    os.environ["KCFLAGS"] = f"{os.environ.get('KCFLAGS', '')} -ffile-prefix-map={source.resolve()}=linux".strip()
    run(["make", f"O={output}", "x86_64_defconfig"], cwd=source)
    merge = source / "scripts/kconfig/merge_config.sh"
    # The SBAT section shim checks needs an absolute path, so it goes in a fragment made here.
    sbat = output / "meldra-sbat.fragment"
    sbat.write_text(f'CONFIG_EFI_SBAT_FILE="{Path("kernel/sbat.csv").resolve()}"\n', encoding="utf-8")
    fragment = Path("kernel/config/x86_64.fragment").resolve()
    run([str(merge), "-m", "-O", str(output), str(output / ".config"), str(fragment), str(sbat)], cwd=source)
    run(["make", f"O={output}", "olddefconfig"], cwd=source)
    for line in dropped_options(fragment, output / ".config"):
        print(f"warning: not in the final config: {line}", flush=True)
    if not args.configure_only:
        run(["make", f"O={output}", f"-j{args.jobs}", "bzImage", "modules"], cwd=source)
        sign_kernel(output / "arch/x86/boot/bzImage")
        destination = Path("build/bzImage")
        shutil.copy2(output / "arch/x86/boot/bzImage", destination)
        print(f"built {destination}")
        package_kernel(source, output, args.packages, linux["version"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

