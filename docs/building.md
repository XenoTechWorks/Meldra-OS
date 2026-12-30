# Building Meldra OS

You need a Linux machine with Python 3.11+, a C/C++ toolchain, Meson, Ninja, cpio, xorriso, mtools, GRUB's
i386-pc files and QEMU. Every download is pinned by checksum in `sources.lock.toml`.

```sh
make check                                    # policy checks, Hearth, and the test suite
make kernel packages                          # kernel, BusyBox, Hearth and Kiln
make graphics-packages desktop-libs fonts xkeyboard-config labwc
python3 tools/build_host_tools.py             # build-machine tools: vala, gperf, nasm, itstool, tsc, pyelftools...
python3 tools/build_gnome_platform.py --all   # every desktop package, from pinned sources (meldra-uki fails
                                              # until the next line has built meldra-crypt-initramfs)
kbuild/kbuild build -k -j 6 $(ls recipes)     # the Kbuild recipes: Meldra's own packages, codecs, printing, gcc...
python3 tools/build_gnome_platform.py meldra-uki   # the signed unified kernel images

# Put together a desktop and build its ISO (gnome, budgie or cosmic)
python3 tools/assemble_gnome_rootfs.py --desktop cosmic --root build/rootfs-cosmic --packages build/packages
make cosmic-iso

# Start it in QEMU (--secure-boot uses firmware with Microsoft's keys enrolled)
python3 tools/meldra_vm.py start --iso build/meldra-cosmic.iso --uefi --memory 2048
```

Signing the kernel and GRUB needs the Secure Boot key, which stays on the build machine
(`tools/secureboot.py new-key` makes one for your own builds). Without it the build warns and leaves them
unsigned; those start only with Secure Boot off. See [secure-boot.md](secure-boot.md).

Packages never name who built them: `kiln build` stores files as owned by root and swaps the builder's home
directory for a neutral path of the same length, and image assembly stops if a trace is left.
`tools/repack_packages.py` runs packages built before that through the same clean-up.

## Tests

```sh
make gnome-smoke budgie-smoke cosmic-smoke    # boot each desktop and check it
make boot-smoke                               # serial-only boot
make orca-smoke gnome-power-smoke             # screen reader; suspend, power off, reboot
make installer-smoke                          # storage matrix and the graphical installer
python3 tools/install_storage_smoke.py --case encrypted-alongside
```

The graphical installer test still clicks the previous installer's positions and needs recalibrating for the
seven-step window. Test disks are removed after each run (pass `--keep-disks` to keep them); reports go to
`build/reports/` and screenshots to `build/screenshots/`.
