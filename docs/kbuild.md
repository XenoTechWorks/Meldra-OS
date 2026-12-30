# Kbuild: building packages

Kbuild ("Kiln Build") turns a recipe, a short commented TOML file, into a Kiln package. Recipes live in
`recipes/<name>/recipe.toml`, with any patches beside them in `recipes/<name>/patches/*.patch` (applied in name
order). Packages go to `build/packages`, the same pool the images and the update repository are made from.

Kbuild runs on a Linux PC with a compiler (gcc, make, and meson or cmake when a recipe uses them). Meldra images do
not ship a compiler yet, so it does not run on Meldra itself.

## Using it

```sh
kbuild/kbuild                      # the recipe browser: b builds, e edits, l shows the log, n makes a recipe
kbuild/kbuild new https://github.com/htop-dev/htop/releases/download/3.4.1/htop-3.4.1.tar.xz
kbuild/kbuild build htop           # build one or more packages (recipes that depend on each other go in order)
kbuild/kbuild list                 # every recipe and whether its package is built
kbuild/kbuild info htop
kbuild/kbuild bump htop 3.4.2      # a new release: changes the version and fetches the new checksum
kbuild/kbuild check                # check every recipe without building
kbuild/kbuild import tmux          # write a recipe from Arch Linux's packaging (see below)
kbuild/kbuild outdated             # recipes for which Arch Linux has a newer release
```

Kbuild runs as an ordinary user and refuses to run as root: some upstream Makefiles ignore `DESTDIR` and install
straight into `/usr`, which fails harmlessly for a user. It sizes its parallel jobs by free memory (half the
processor threads, and at most one job per 2 GiB available), and it stops a build if available memory falls below
1.5 GiB, so a large build cannot freeze the machine. `-j N` sets the jobs; `-k` goes on after a failure with the
recipes that do not need the failed one. Recipes for dependencies that are not packages yet are built first.

### On Meldra itself

Kbuild runs on an installed Meldra too. Install the compiler and the build tools, get this repository, and take
dependencies from the signed repository:

```sh
sudo kiln -S gcc binutils make pkgconf patch meson ninja cmake
git clone https://github.com/XenoTechWorks/Meldra-OS && cd Meldra-OS
kbuild/kbuild build --repository htop
sudo kiln -U build/packages/htop-*.kiln
```

Tried on the GNOME live ISO in QEMU on 2026-12-30: `tree` (make), `htop` (autotools), `opus` (meson) and `btop`
(cmake, with link-time optimisation) built there.

## Importing from Arch Linux

Arch's binary packages do not run on Meldra as they are. Of ten popular ones tested, one did: the rest need other
library versions (OpenSSL 4 rather than 3), ncurses built with symbol versions, or libraries Meldra does not ship.
Arch's packaging does describe everything a recipe needs, so `kbuild import NAME` turns it into a Meldra recipe and
Kbuild builds it from source against Meldra's libraries.

- Release archives and Arch's patches (from its own repository or elsewhere) are checked against Arch's checksums.
- When Arch builds from a git tag, Kbuild uses the project's release tarball (GNU, Savannah, GitHub releases) if
  there is one, otherwise the code host's archive of that tag. Arch's checksum is of the git tree then, so the
  recipe records the download's checksum and says so.
- Options are read from the PKGBUILD's `build()`; test suites are switched off, and options for features whose
  library Meldra lacks (Arch's `--enable-systemd`) are dropped.
- Dependencies are renamed where Meldra differs (`gcc-libs` is `gcc-runtime`, `util-linux-libs` is `util-linux`);
  ones Meldra has no equivalent for (systemd) are left out and noted. `--with-dependencies` imports the ones
  Meldra lacks too: runtime dependencies all the way down, build-time ones only for the packages named (further
  down they are mostly documentation and test tools, which would pull in Haskell and TeX).
- A package with a hand-written Makefile keeps Arch's PKGBUILD beside its recipe, and the recipe runs Arch's own
  `prepare`, `build` and `package` steps with Meldra's compiler settings.

The sealed checks still decide: an import that links against the wrong library, misses a dependency, or installs a
setuid file outside Kiln's audited allowlist is not packed.

`kbuild new` downloads the archive, records its SHA-256, detects the build system (meson, autotools, cmake or a
plain Makefile) and writes a recipe with every setting explained. It takes the checksum from that download, so
compare it with the one upstream publishes, or check upstream's signature, and note in the recipe which you did.

`kbuild build --repository` takes dependencies from Meldra's signed online repository instead of
`build/packages`, so a PC without a Meldra build tree can build packages too. The index signature is checked
against `keys/meldra-update.pub`, and every package against the index, exactly as Kiln does when installing.

## A recipe

```toml
[package]
name = "htop"
version = "3.4.1"
summary = "Interactive process viewer"
license = "GPL-2.0-or-later"
homepage = "https://htop.dev"

[source]
url = "https://github.com/htop-dev/htop/releases/download/{version}/htop-{version}.tar.xz"
sha256 = "904f7d4580fc11cffc7e0f06895a4789e0c1c054435752c151e812fead9f6220"

[build]
system = "autotools"
options = ["--enable-unicode", "--disable-sensors", "--disable-hwloc", "--disable-unwind"]
dependencies = ["glibc", "ncurses", "libcap"]
expect = ["usr/bin/htop"]
```

| Setting | Meaning |
| --- | --- |
| `build.system` | `meson`, `cmake`, `autotools`, `make`, or `script` (the whole build in `build.script`, as shell) |
| `build.options` | arguments for the build system: meson or cmake `-D` options, configure flags, make variables |
| `build.install-arguments` | arguments for the install step only |
| `build.dependencies` | packages needed to run it (also put in the build sysroot) |
| `build.build-dependencies` | packages needed only while building |
| `build.environment` | extra environment variables |
| `build.subdirectory` | where the build files are, when not at the top of the source |
| `build.post-install` | shell run after installing, in the package directory `$DESTDIR` |
| `build.expect` | files the finished package must contain |

`{version}` in the URL is the package version; `{destdir}` (the package directory) and `{sysroot}` can be used in
options, install arguments and environment values.

Meldra's own packages build from this repository instead of a download: `source.path` names the folders they use,
each copied into `$SRC` under its own name, so the build reads only what the recipe declares:

```toml
[source]
path = ["update", "keys"]      # $SRC/update and $SRC/keys

[build]
system = "script"
script = """
$CC $CFLAGS -o meldra-updater "$SRC/update/meldra-updater.c" $(pkg-config --cflags --libs gtk4 json-glib-1.0)
install -Dm755 meldra-updater "$DESTDIR/usr/bin/meldra-updater"
"""
```

## How a build stays clean

Each build gets a fresh sysroot holding only the Meldra packages the recipe names (and what they need), and is
compiled against it, never against the build machine's libraries. Most distributions' gcc is built without sysroot
support, which makes `--sysroot` alone leaky: the build machine's `/usr/lib` and its start files would still be
used first. Kbuild also passes `-B` and `-L` for the sysroot, so they come first. Folders that libraries publish
through pkg-config (polkit's actions, D-Bus's interfaces) come back prefixed with the sysroot; files a build
installs there are moved to their real place in the package.

Before packing, every build is checked, and a package that fails is never written:

- every program and library uses Meldra's loader, and every library it needs is in the package or the sysroot;
- each of those libraries comes from a listed dependency (Kbuild names the one to add, for example
  `add "libcap" to build.dependencies`);
- no program needs symbol versions that Meldra's copy of a library does not define, the sign of having been
  linked against the build machine's copy;
- the `expect` files exist, and nothing went to `/usr/local` or outside the usual folders;
- no file is setuid or setgid unless Kiln's audited allowlist names it.

Debug information is stripped, libtool `.la` files are removed, files are recorded as owned by root, and Kiln
replaces the builder's home folder in any file that mentions it. Logs are kept in `build/kbuild/logs`; when a build
fails, its error lines and the end of the log are shown.

## Recipes so far

- **Tools:** acl, attr, bc, btop, bzip2, file, htop, jq, lsof, nnn, pkgconf, rsync, strace, tmux, tree, unzip, wget,
  which, xxhash, zip, zstd; git, make, Perl, man-db and groff; GnuPG (with libassuan, libksba, npth, pinentry);
  binutils and gcc (`sudo kiln -S gcc`, not on the images); the build tools patch, meson, ninja and cmake, so Kbuild
  runs on Meldra itself.
- **System services:** OpenSSH, chrony, cronie and logrotate, nftables and iptables (with libmnl, libnftnl and the
  netfilter libraries), Avahi and nss-mdns, power-profiles-daemon, fprintd and libfprint.
- **VPNs:** wireguard-tools, OpenVPN and NetworkManager-openvpn.
- **Media:** FFmpeg, x264, x265, libvpx, opus, LAME, FLAC, libtheora, libva, mpg123; GStreamer's good, bad and ugly
  plugins, gst-libav, and the GTK 4 video sink from gst-plugins-rs.
- **Apps' libraries:** Flatpak (with OSTree, GPGME, xdg-dbus-proxy), Poppler, OpenJPEG, Exempi, libdvdread, the
  C++ bindings (libsigc++, glibmm, cairomm, pangomm, gtkmm) for System Monitor, libmtp, libnfs, libgphoto2 and a
  client-only Samba for gvfs.
- **Printing:** qpdf, libcupsfilters, libppd, cups-filters, cups-browsed, Ghostscript, Gutenprint.

- **Meldra's own packages** (`source.path`): Hearth, Kiln, Mantle, meldra-session, meldra-greeter, meldra-reauth,
  meldra-installer, meldra-update (with Software Updates), meldra-desktop-apps, meldra-backgrounds,
  meldra-hwreport and meldra-crypt-initramfs.
- **Hardware video and games:** intel-gmmlib, intel-media-driver and libva-intel-driver (Intel's VA-API drivers),
  libva-utils (`vainfo`), steam-devices (Valve's udev rules).

The GNOME stack is still built by the Python recipes in `tools/build_gnome_platform.py`, which can depend on Kbuild
packages (a recipe's version pins it). Two of Meldra's own packages stay there, because they combine several pinned
downloads and are signed with Meldra's Secure Boot key: `meldra-boot` (shim, MokManager, GRUB) and `meldra-uki`
(systemd-stub with the kernel, microcode and initramfs).

Build-machine tools some recipes need (valac, gperf, nasm, itstool, TypeScript's tsc, pyparsing, pyelftools and Parse::Yapp) are
pinned in `sources.lock.toml` and built into `build/host-tools` by `tools/build_host_tools.py`; Kbuild puts them on
`PATH`, `PYTHONPATH` and `PERL5LIB`.

C++ programs carry their own copy of the C++ runtime (`-static-libstdc++`), because the build machine's g++ can be
newer than Meldra's gcc-runtime. Upstream builds that ask git for a version cannot see the Meldra checkout the
build folder sits in.
