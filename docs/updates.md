# Updates

Installed Meldra systems update from a signed package repository with `meldra-update` (`update/meldra-update`,
shipped in the `meldra-update` package).

## On an installed system

```sh
meldra-update check          # lists what would change; exit status 10 when updates are available
sudo meldra-update apply     # downloads, verifies and installs (asks first; --yes does not)
meldra-update status         # the repository and the last index applied
```

The repository address is `url` in `/etc/meldra/update.conf`. The live system refuses to update (its changes are
lost at shutdown).

## What is trusted, and how

- **The index is signed.** `index.json` lists every package's version, file, SHA-256, size and dependencies;
  `index.json.sig` is its Ed25519 signature. Systems verify it with `openssl pkeyutl -verify` against
  `/usr/share/meldra/update-key.pub` (from `keys/meldra-update.pub`). An index that does not verify is refused
  and nothing changes.
- **No going back.** The index has a serial number that only grows. An index older than the last one applied is
  refused, so a mirror cannot hold a system on old, vulnerable packages.
- **Downloads must match.** Every package is downloaded and checked against the signed size and SHA-256 before
  the first one is installed.
- **What counts as changed.** A package whose version differs from what Kiln recorded, or whose archive digest
  does (Kiln records `package_sha256` at install), so a rebuilt package with the same version is still updated.
  Packages an update newly depends on are installed too, dependencies first.

## How packages are replaced

`kiln upgrade` checks every file conflict before writing anything, replaces files one at a time (each with an
atomic rename), and removes files the new version no longer has. A configuration file under `/etc` that was
changed locally is kept; the packaged version is written beside it as `NAME.kiln-new`.

Afterwards `meldra-update` refreshes the caches built from installed files (GSettings schemas, MIME types,
gdk-pixbuf loaders, icon caches, fonts). When `linux` or `meldra-crypt-initramfs` changed, it copies the kernel and
the early-boot image to the EFI system partition the installer recorded in `/etc/meldra/boot.conf`; the new kernel
runs after a restart.

## Publishing

The signing key lives only on the publishing machine:

```sh
python3 tools/publish_updates.py new-key   # once: ~/.config/meldra/update-signing-key.pem (back it up!)
                                           #       and keys/meldra-update.pub (commit it)
python3 tools/publish_updates.py build     # build/updates: index.json, index.json.sig and the packages
python3 tools/publish_updates.py upload    # to this project's GitHub release "updates" (needs gh)
```

`build` takes the highest version of each package in `build/packages` (the same choice image assembly makes) and
gives the index the next serial. `upload` sends packages that are missing or whose SHA-256 differs from the
signed index, then the index and signature.

Losing the private key means installed systems can no longer be updated until they get a new public key by other
means (a new image). Never commit it: `*.pem` is in `.gitignore`.

## Checked

In QEMU, on a system installed from the COSMIC ISO and pointed at a local repository: an up-to-date check; two
rebuilt packages detected and installed (a changed `/etc/meldra/update.conf` was kept, with `.kiln-new` beside it);
a tampered index refused; an older signed index refused after a newer one was applied; and the kernel copied to
the EFI system partition.

## Not yet

- The repository is public: https://github.com/XenoTechWorks/Meldra-OS/releases/tag/updates
- No graphical updater or automatic checks; `meldra-update` is a command.
- No A/B or snapshot rollback: a failed update partway through leaves the packages it already replaced.
