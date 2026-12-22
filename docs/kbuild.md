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
```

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

## How a build stays clean

Each build gets a fresh sysroot holding only the Meldra packages the recipe names (and what they need), and is
compiled against it, never against the build machine's libraries. Most distributions' gcc is built without sysroot
support, which makes `--sysroot` alone leaky: the build machine's `/usr/lib` and its start files would still be
used first. Kbuild also passes `-B` and `-L` for the sysroot, so they come first.

Before packing, every build is checked, and a package that fails is never written:

- every program and library uses Meldra's loader, and every library it needs is in the package or the sysroot;
- each of those libraries comes from a listed dependency (Kbuild names the one to add, for example
  `add "libcap" to build.dependencies`);
- no program needs symbol versions that Meldra's copy of a library does not define, the sign of having been
  linked against the build machine's copy;
- the `expect` files exist, and nothing went to `/usr/local` or outside the usual folders.

Debug information is stripped, libtool `.la` files are removed, files are recorded as owned by root, and Kiln
replaces the builder's home folder in any file that mentions it. Logs are kept in `build/kbuild/logs`; when a build
fails, its error lines and the end of the log are shown.

## Recipes so far

htop, jq, pkgconf and tree. Meldra's own packages are still built by the Python recipes in
`tools/build_gnome_platform.py`; moving them to Kbuild recipes is on the [roadmap](roadmap.md).
