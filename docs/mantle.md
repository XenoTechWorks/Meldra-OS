# Mantle: system configuration

Mantle keeps how a Meldra system is set up in one commented file, `/etc/meldra/system.toml`, and makes the system
match it in one step. Like NixOS's configuration it describes the system rather than listing steps to change it;
unlike NixOS it holds no packages (Kiln manages those): only the computer's name, time zone and keyboard, its boot
menu, the background services it runs and where updates come from.

The installer writes the file from the choices made while installing. On systems installed before Mantle, run
`sudo mantle init` once to write it from the system's current settings.

## Using it

```sh
sudo mantle                  # full-screen editor: arrows move, Enter changes, d shows changes, a applies
mantle show                  # every setting, and whether it is Meldra's default
mantle diff                  # what applying the file would change
sudo mantle apply            # make the system match the file (asks first; --yes does not)
sudo mantle set boot.timeout 5
mantle get system.hostname
mantle check                 # is the file valid?
```

Or edit the file with any editor (`sudo nano /etc/meldra/system.toml`) and run `sudo mantle apply`. Every setting
is explained in the file itself. `mantle set` and the editor change only the line that holds a setting, so your
own comments stay. Mistakes (a misspelt setting, a time zone that does not exist, a number out of range) are
reported and nothing is changed.

## What it manages

| Section | Settings | Applied to |
|---|---|---|
| `[system]` | `hostname`, `timezone`, `keyboard` | `/etc/hostname` and `/etc/hosts`; `/etc/localtime`; the console keymap, the login screen's and the session's layout, and GNOME's input sources |
| `[boot]` | `timeout`, `show-menu`, `kernel-options`, `previous-kernel`, `recovery`, `fallback`, `other-systems`, `firmware-settings` | `\EFI\Meldra\grub.cfg` on the EFI system partition (and the removable-media copy) |
| `[services]` | `networkmanager`, `bluetooth`, `time-sync`, `firewall`, `local-discovery`, `printing`, `cron`, `ssh-server` (off by default) | Hearth's `/etc/meldra/services` (a service turned off waits in `services.off`); turning `ssh-server` off also closes port 22 |
| `[updates]` | `repository` | `/etc/meldra/update.conf`, which Kiln reads |
| `[updates]` | `automatic-check` | `automatic-check` in `/etc/meldra/update.conf`: the cron check for updates (`docs/updates.md`) |

The settings, their types, defaults and explanations are one table in `mantle/model.py`; the file, the checks and
the editor all come from it.

## The boot menu

GRUB's menu is written only by Mantle. It holds Meldra; the kernel from before the last update; recovery mode;
Windows and other systems whose boot loaders are on the same EFI system partition (each started with GRUB's
`chainloader`, so Secure Boot still checks them); and the firmware settings. The menu is hidden unless
`show-menu` is on: press Esc while GRUB waits (`timeout` seconds) to see it.

**Fallback.** GRUB counts starts in its environment block (`\EFI\Meldra\grubenv`), and once Meldra is up the
`96-mantle-boot-ok` service clears the count. After three starts in a row that never got that far, GRUB starts the
previous kernel, and keeps it the default until a new kernel is installed (Kiln then runs `mantle boot-reset`) or
you run `sudo mantle boot-reset`.

## Recovery mode

The boot menu's "recovery mode" entry starts Meldra with `meldra.recovery` on the kernel command line. Hearth then
starts only the services in `/etc/meldra/recovery` (devices, hostname, `/tmp`, swap) and a repair menu on the
first screen (`mantle/recovery.py`). Root's password is locked on installed systems, so the menu asks for an
administrator (a member of the `wheel` group) and checks their password with PAM, the same check as the lock
screen. It offers:

- a root shell;
- a new password for an account (for someone locked out);
- rewriting the boot menu from `system.toml`;
- starting the previous kernel from now on;
- connecting to the network and updating with `kiln -Syu`;
- restarting or powering off.
