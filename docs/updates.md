# Packages and updates

Kiln is Meldra's package manager. It installs, upgrades and removes packages from Meldra's signed package
repository, with pacman's commands (`kiln/pacman.py`; the repository side is `kiln/sync.py`).

## Using Kiln

```sh
kiln -Ss editor              # search the repository
kiln -Si gnome-text-editor   # details: version, dependencies, download size
sudo kiln -S gnome-text-editor   # install, with everything it needs
sudo kiln -Syu               # refresh the repository index and upgrade everything
sudo kiln -R NAME            # remove a package (-Rs: also the dependencies nothing else needs)
kiln -Q                      # installed packages (-Qi NAME details, -Ql NAME files, -Qo PATH owner)
kiln -Qu                     # upgrades waiting (after kiln -Sy)
kiln -Qdt                    # dependencies nothing needs any more
sudo kiln -U file.kiln       # install a package file
sudo kiln -Sc                # empty the download cache
```

`--noconfirm` skips the question, and `--needed` skips packages that are already current. On a terminal Kiln shows
colour and progress bars (`NO_COLOR` turns colour off); piped, it prints plain lines. The first `-S` on a new
system fetches the repository index by itself.

Kiln records why each package is installed (you asked for it, or something needed it), which is what `-Rs` and
`-Qdt` go by. It refuses to remove packages the system cannot start without (`ESSENTIAL` in `kiln/sync.py`), and
anything another installed package still needs.

## Software Updates and the automatic check

**Software Updates** (`meldra-updater`, `update/meldra-updater.c`) lists what `kiln -Syu` would install, with
versions and download size, and installs it with one button. It runs `meldra-update` through polkit
(`org.meldra.update`: an administrator's password, remembered for a few minutes), so only that program runs as
root. Kiln's progress lines drive its progress bar, and the full output is under Details. When an update
changes the kernel, the boot chain, glibc, Mesa, D-Bus or Hearth, it offers to restart.

cron checks by itself (`/etc/cron.d/meldra-update`): 10 minutes after starting, then every 6 hours. It runs
`meldra-update check --automatic --quiet`, which refreshes the signed index and records what is waiting in
`/var/lib/meldra-update/available.json`. Nothing is installed without asking. Each desktop's session starts
Software Updates in the background (`update/update-notifier.sh`, once the compositor is up, and not on the
live system); it watches that file and shows a notification once for each new set of updates. Its View Updates
button opens the window. `automatic-check = false` under `[updates]` in `/etc/meldra/system.toml` turns the
check off (Mantle writes `automatic-check = no` into `/etc/meldra/update.conf`).

From a terminal, `meldra-update` does the same: `sudo meldra-update check` lists the updates (exit status 10 when
there are some), `sudo meldra-update apply` runs `kiln -Syu`, and `meldra-update status` shows the repository, the
last check and the last upgrade.

The repository address is `url` in `/etc/meldra/update.conf`. On the live system Kiln works too, with a warning:
what it installs lasts until shutdown and uses memory.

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

### Repology

`build` also writes `repology.json` (`tools/repology_feed.py`), which `upload` publishes beside the index, at
<https://github.com/XenoTechWorks/Meldra-OS/releases/download/updates/repology.json>. It lists every package with
its upstream name and version, summary, licence, homepage, source download and a link to its recipe at the
published commit, the fields [Repology](https://repology.org/docs/requirements) asks for. Kbuild recipes give their
own summary, licence and homepage; `package-metadata.toml` covers the packages the Python build scripts make, and
records where Meldra differs from upstream:

- `upstream-version`: Kbuild imports versions from Arch, whose `3.8_a` is tmux's `3.8a`.
- `repology-name`: Kiln, Hearth and Mantle are `meldra-kiln`, `meldra-hearth` and `meldra-mantle`, so Repology
  does not merge them with unrelated projects of the same name.
- `source`: the package a split package comes from (`linux-modules` from `linux`, `gcc-runtime` from `gcc`).

A new package from a Python build script needs an entry there: `repology_feed.py` exits non-zero when one lacks a
summary or homepage. To be listed, open an issue at <https://github.com/repology/repology-updater> asking for the
feed to be added.

Losing the private key means installed systems can no longer be updated until they get a new public key by other
means (a new image). Never commit it: `*.pem` is in `.gitignore`.

## Checked

In QEMU, on a system installed from the COSMIC ISO and pointed at a local repository: an up-to-date check; two
rebuilt packages detected and installed (a changed `/etc/meldra/update.conf` was kept, with `.kiln-new` beside it);
a tampered index refused; an older signed index refused after a newer one was applied; and the kernel copied to
the EFI system partition.

## Undoing a transaction: states and rollback

Before every install, upgrade, removal or rollback, Kiln saves a **state**: the list of installed packages, plus
the files and database records of each package the transaction is about to change or remove. The files are kept as
hard links, so saving costs no copying and almost no space. Kiln replaces a file by writing a new one and renaming
it over the old, so the old file lives on through its link. Only files a later transaction replaced take space, and
only while a state keeps them. This also covers the packages that came preinstalled, which have no package file to
reinstall from.

```
kiln states              # the saved states, newest last: when, which command, what it changed
sudo kiln rollback       # undo the last transaction
sudo kiln rollback 4     # back to how things were before transaction 4 (undoing it and everything since)
```

A rollback puts back the versions the state recorded, with their exact database records (so `meldra-update` still
compares them correctly), removes packages installed since, and runs the usual hooks; if the kernel changed, the
boot files are updated too. A rollback saves a state of its own, so `kiln rollback` straight after one undoes it.
The newest 10 states are kept (`/var/lib/kiln/states`).

### When a transaction stops partway

A transaction that stops partway undoes itself, so the system is never left half-updated:

- **A package fails** (a file conflict, a full disk) **or you press Ctrl+C**: Kiln puts back every package it had
  already replaced, removes the ones it had added, and then reports the error. `kiln states` lists the transaction
  as "stopped partway; Kiln undid it".
- **Kiln itself is cut off** (power loss, a crash, `kill -9`): while a transaction runs, its state carries an
  `incomplete` marker, and each package being installed or removed keeps a journal
  (`/var/lib/kiln/installed/NAME.partial`) of the files it creates. The next boot undoes the transaction before
  the login screen appears (`kiln recover --boot`), and so does the next `kiln` command. The journal lets Kiln
  remove files a half-installed package left behind and put back a package caught halfway, even though its
  database record still names the old version.

`sudo kiln recover` does the same by hand. Tested in QEMU with a `kill -9` in the middle of an upgrade.

## Not yet

- The repository is public: https://github.com/XenoTechWorks/Meldra-OS/releases/tag/updates
- No graphical updater or automatic checks; `meldra-update` is a command.
