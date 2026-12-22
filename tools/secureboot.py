#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Meldra's Secure Boot key: make it, sign EFI programs with it, check them.

    secureboot.py new-key           once: the private key (this machine only) and keys/meldra-secureboot.{crt,cer}
    secureboot.py sign FILE...      sign EFI programs (the kernel, GRUB) in place
    secureboot.py verify FILE...    check they carry a valid Meldra signature

PCs trust Microsoft's keys, not Meldra's. Meldra boots through Debian's shim (signed by Microsoft), which trusts
keys the computer's owner enrolls once in its MokManager screen ("Enroll key from disk", ENROLL_THIS_KEY_IN_MOKMANAGER.cer
on the boot medium). Shim then starts Meldra's GRUB, and GRUB the kernel, only when they carry this signature.

The private key never goes in the repository (*.pem is ignored); keep a backup. Losing it means new kernels can
no longer be signed for machines that enrolled this key; a leaked key must be replaced and re-enrolled.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
KEY = Path.home() / ".config/meldra/secureboot-key.pem"
CERT = ROOT / "keys/meldra-secureboot.crt"
CERT_DER = ROOT / "keys/meldra-secureboot.cer"


def need(tool: str) -> str:
    found = shutil.which(tool)
    if not found:
        raise SystemExit(f"secureboot: {tool} is required (sbsigntools)")
    return found


def sign(path: Path) -> None:
    """Replace any earlier signature: a re-signed file carries exactly one, Meldra's."""
    sbsign, sbattach = need("sbsign"), need("sbattach")
    subprocess.run([sbattach, "--remove", str(path)], capture_output=True)   # fails harmlessly when unsigned
    subprocess.run([sbsign, "--key", str(KEY), "--cert", str(CERT), "--output", str(path), str(path)],
                   check=True, capture_output=True)
    verify(path)
    print(f"signed {path}", flush=True)


def verify(path: Path) -> None:
    result = subprocess.run([need("sbverify"), "--cert", str(CERT), str(path)], capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"secureboot: {path} is not signed with Meldra's key: {result.stderr.strip()}")


def new_key() -> None:
    if KEY.exists():
        raise SystemExit(f"secureboot: {KEY} already exists; refusing to replace it")
    KEY.parent.mkdir(parents=True, exist_ok=True)
    old = os.umask(0o077)
    try:
        subprocess.run(["openssl", "req", "-new", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256", "-days", "7300",
                        "-subj", "/CN=Meldra OS Secure Boot/", "-addext", "extendedKeyUsage=codeSigning",
                        "-keyout", str(KEY), "-out", str(CERT)], check=True)
    finally:
        os.umask(old)
    CERT.chmod(0o644)
    subprocess.run(["openssl", "x509", "-in", str(CERT), "-outform", "der", "-out", str(CERT_DER)], check=True)
    CERT_DER.chmod(0o644)
    print(f"private key: {KEY} (back it up; never commit it)\ncertificate: {CERT} and {CERT_DER} (commit these)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("new-key")
    for name in ("sign", "verify"):
        command = commands.add_parser(name)
        command.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args()
    if args.command == "new-key":
        new_key()
    elif args.command == "sign":
        if not KEY.is_file():
            raise SystemExit(f"secureboot: {KEY} is missing (secureboot.py new-key)")
        for path in args.files:
            sign(path)
    else:
        for path in args.files:
            verify(path)
            print(f"{path}: signed by Meldra")
    return 0


if __name__ == "__main__":
    sys.exit(main())
