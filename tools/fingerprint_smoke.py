#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Fingerprint unlock in a running Meldra VM, with libfprint's virtual reader instead of real hardware.

    python3 tools/meldra_vm.py start --iso build/meldra-gnome.iso     # and wait for the desktop
    python3 tools/fingerprint_smoke.py [USER]                          # default user: meldra

In the VM, as root over the serial console: fprintd is started with FP_VIRTUAL_DEVICE (a socket that takes
"SCAN finger-id" commands), a finger is enrolled for USER with five scans, and then:
  * fprintd-verify must accept the same finger and refuse another one;
  * meldra-reauth fingerprint USER, the helper GNOME Shell's lock screen uses through PAM (pam_fprintd), must
    print OK for the right finger and FAIL for the wrong one.
"""

from __future__ import annotations

import argparse
import base64
import subprocess
import sys

GUEST = r'''
S=/run/fp-virtual.sock U="$1"
pkill -f /usr/libexec/fprintd; sleep 1
FP_VIRTUAL_DEVICE=$S /usr/libexec/fprintd >/run/fprintd-smoke.log 2>&1 &
sleep 3
send() { python3 -c 'import socket,sys; s=socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.sendall(sys.argv[2].encode()); s.close()' $S "$1"; }
scan_later() { ( sleep 2; for i in $(seq "$2"); do send "SCAN $1"; sleep 1; done ) & }
fprintd-delete "$U" >/dev/null 2>&1
scan_later finger-1 5; fprintd-enroll -f right-index-finger "$U" >/run/fp-enroll.log 2>&1; echo "RESULT enroll=$?"
fprintd-list "$U" | grep -q right-index-finger; echo "RESULT listed=$?"
scan_later finger-1 1; fprintd-verify "$U" >/run/fp-verify.log 2>&1; echo "RESULT verify-right=$?"
scan_later finger-2 1; fprintd-verify "$U" >>/run/fp-verify.log 2>&1; echo "RESULT verify-wrong=$?"
scan_later finger-1 1; echo "RESULT reauth-right=$(/usr/libexec/meldra/meldra-reauth fingerprint "$U" </dev/null | tail -1)"
scan_later finger-2 1; echo "RESULT reauth-wrong=$(/usr/libexec/meldra/meldra-reauth fingerprint "$U" </dev/null | tail -1)"
pkill -f /usr/libexec/fprintd
'''

EXPECTED = {"enroll": "0", "listed": "0", "verify-right": "0", "reauth-right": "OK", "reauth-wrong": "FAIL"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("user", nargs="?", default="meldra")
    args = parser.parse_args()
    # The serial console takes lines of a few hundred bytes reliably, not the whole script: send it in pieces.
    encoded = base64.b64encode(GUEST.encode()).decode()
    pieces = [encoded[i:i + 300] for i in range(0, len(encoded), 300)]
    for number, piece in enumerate(pieces):
        redirect = ">" if number == 0 else ">>"
        subprocess.run([sys.executable, "tools/meldra_vm.py", "serial", f"echo {piece} {redirect} /run/fp-smoke.b64"],
                       capture_output=True, check=True)
    command = f"export PATH=/usr/bin:/usr/sbin:/bin; base64 -d /run/fp-smoke.b64 > /run/fp-smoke.sh && sh /run/fp-smoke.sh {args.user} 2>&1"
    output = subprocess.run([sys.executable, "tools/meldra_vm.py", "serial", "--timeout", "120", command],
                            capture_output=True, text=True).stdout
    results = dict(line.split(" ", 1)[1].split("=", 1) for line in output.splitlines()
                   if line.startswith("RESULT ") and "=" in line)
    failed = False
    for name, value in results.items():
        expected = EXPECTED.get(name)
        good = value != "0" if name == "verify-wrong" else value == expected
        failed |= not good
        print(f"{'ok  ' if good else 'FAIL'} {name} = {value}")
    if len(results) < 6:
        print(output)
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
