#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# meldra-install: install the running Meldra live system onto a disk.
#
#     meldra-install [--yes] [--user NAME] [--full-name "NAME"] [--password-file FILE] [--hostname NAME]
#                    [--keyboard-layout LAYOUT] [--timezone AREA/CITY] [--autologin] [--swap GIB]
#                    [--encrypt [--encryption-password-file FILE]]
#                    [--alongside --esp PARTITION --root-partition PARTITION] DISK
#
# DISK is a whole disk such as /dev/nvme0n1, /dev/sda or /dev/vda. In the default mode everything on it is erased
# and the disk gets a GPT label with two partitions:
#
#   1  512 MiB  EFI system partition (FAT32, label MELDRA-ESP)  the boot chain and the kernel, in \EFI\Meldra
#   2  rest     Meldra root (ext4, partition name meldra-root)  the installed system
#
# With --alongside, the caller instead supplies existing ESP and root partitions; only the selected root is
# formatted. Firmware starts shim (signed by Microsoft), shim starts Meldra's signed GRUB, and GRUB the signed
# kernel, so Secure Boot may be on once Meldra's key is enrolled (as it is when the live system started with
# Secure Boot on). A "Meldra OS" firmware entry points at \EFI\Meldra\shimx64.efi; erase installs also get the
# removable-media fallback \EFI\BOOT\BOOTX64.EFI.
#
# Without --yes the disk name must be typed back to confirm. The password is read from --password-file (one
# line) or asked for on the terminal; without either, the account has no password until one is set. The disk
# encryption password is the account password unless --encryption-password-file gives another one.
#
# --autologin starts the desktop for the account without the login screen. --swap GIB makes a swap file of that
# size (0, the default, makes none). The computer must have started in UEFI mode.
#
# Progress lines start with "meldra-install: ": "step N/6: what", "progress N" (percent of the current step,
# while copying), and the last line is "meldra-install: done" on success, so a graphical front end can follow
# along. The installed system keeps the output in /var/log/meldra-install.log.

set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH

say() { echo "meldra-install: $*"; }
die() { echo "meldra-install: error: $*" >&2; exit 1; }

assume_yes=no
mode=erase
encrypt=no
esp_arg=""
root_arg=""
user=meldra
full_name=""
password_file=""
encryption_password_file=""
autologin=no
swap=0
hostname=meldra
keyboard_layout=us
timezone=UTC
disk=""
while [ $# -gt 0 ]; do
    case "$1" in
        --yes) assume_yes=yes ;;
        --user) user=${2:?--user needs a name}; shift ;;
        --full-name) full_name=${2-}; shift ;;
        --encryption-password-file) encryption_password_file=${2:?--encryption-password-file needs a path}; shift ;;
        --autologin) autologin=yes ;;
        --swap) swap=${2:?--swap needs a size in GiB}; shift ;;
        --password-file) password_file=${2:?--password-file needs a path}; shift ;;
        --hostname) hostname=${2:?--hostname needs a name}; shift ;;
        --keyboard-layout) keyboard_layout=${2:?--keyboard-layout needs a layout}; shift ;;
        --timezone) timezone=${2:?--timezone needs a zone}; shift ;;
        --encrypt) encrypt=yes ;;
        --alongside) mode=alongside ;;
        --esp) esp_arg=${2:?--esp needs a partition}; shift ;;
        --root-partition) root_arg=${2:?--root-partition needs a partition}; shift ;;
        -h|--help) sed -n '3,30p' "$0"; exit 0 ;;
        -*) die "unknown option: $1" ;;
        *) [ -z "$disk" ] || die "only one disk may be given"; disk=$1 ;;
    esac
    shift
done

[ "$(id -u)" = 0 ] || die "must be run as root"
[ -n "$disk" ] || die "no disk given (see --help)"
[ -b "$disk" ] || die "$disk is not a block device"
case "$user" in
    root|"") die "the account may not be root" ;;
    *[!a-z0-9_-]*|[!a-z_]*) die "user names use lower-case letters, digits, - and _, starting with a letter" ;;
esac
case "$hostname" in *[!A-Za-z0-9-]*|"") die "host names use letters, digits and -" ;; esac
case "$full_name" in *:*|*"
"*|*\\*) die "the full name may not contain :, \\ or line breaks" ;; esac
[ "${#full_name}" -le 100 ] || die "the full name is too long"
case "$swap" in ""|*[!0-9]*) die "--swap takes a whole number of GiB" ;; esac
[ "$swap" -le 64 ] || die "--swap is at most 64 GiB"
[ -z "$encryption_password_file" ] || [ "$encrypt" = yes ] || die "--encryption-password-file needs --encrypt"
[ -d /sys/firmware/efi ] || die "this computer started the live system in legacy BIOS mode; Meldra installs need UEFI mode (change it in the firmware settings)"
case "$keyboard_layout" in *[!A-Za-z0-9_-]*|"") die "invalid keyboard layout" ;; esac
[ -f "/usr/share/xkeyboard-config-2/symbols/$keyboard_layout" ] || die "unknown keyboard layout: $keyboard_layout"
case "$timezone" in /*|*..*|*[!A-Za-z0-9_+./-]*|"") die "invalid time zone" ;; esac
[ -f "/usr/share/zoneinfo/$timezone" ] || die "unknown time zone: $timezone"

name=${disk##*/}
[ -e "/sys/block/$name" ] || die "$disk is not a whole disk (give the disk, not a partition)"
[ "$(cat "/sys/block/$name/ro")" = 0 ] || die "$disk is read-only"
if grep -q "^/dev/$name" /proc/mounts; then
    die "$disk (or one of its partitions) is mounted; unmount it first"
fi
for source in /source /run/meldra/live /mnt/meldra-live/medium; do
    if [ -e "$source" ] && grep -q "^/dev/$name.* $source " /proc/mounts; then
        die "$disk holds the live system"
    fi
done
[ -f /boot/vmlinuz ] || die "no kernel at /boot/vmlinuz (the linux package is missing)"
[ "$encrypt" != yes ] || [ -x /usr/sbin/cryptsetup ] || die "encryption support is not installed"
[ "$encrypt" != yes ] || [ -f /usr/lib/meldra/crypt-root-initramfs.img ] || die "encrypted-root initramfs is missing"

size=$(( $(cat "/sys/block/$name/size") * 512 / 1024 / 1024 / 1024 ))
[ "$size" -ge 8 ] || die "$disk is ${size} GiB; Meldra needs at least 8 GiB"

# The live ISO keeps the pristine system as a squashfs under its RAM overlay: copy that, so nothing changed in the
# live session ends up on the installed system. An initramfs-only live system is copied from /.
source_root=/
[ -d /mnt/meldra-live/lower/usr ] && source_root=/mnt/meldra-live/lower

say "target: $disk (${size} GiB, $mode mode)"
if [ "$assume_yes" != yes ]; then
    if [ "$mode" = erase ]; then
        echo "ALL DATA ON $disk WILL BE ERASED. Type the disk name ($name) to continue:"
    else
        echo "The selected Meldra root partition will be erased. Type the disk name ($name) to continue:"
    fi
    read -r answer
    [ "$answer" = "$name" ] || die "not confirmed; nothing was changed"
fi

password=""
if [ -n "$password_file" ]; then
    IFS= read -r password < "$password_file" || true
elif [ -t 0 ] && [ "$assume_yes" != yes ]; then
    printf "Password for %s (leave empty for none): " "$user"
    stty -echo 2>/dev/null || true
    IFS= read -r password || true
    stty echo 2>/dev/null || true
    echo
fi
# The disk's key is exactly the password, as it will be typed at the unlock prompt. cryptsetup uses a key file
# byte for byte, so the files given here (one line each) are never handed to it directly: their newline would
# become part of the key, and the typed password would never unlock the disk.
disk_password=$password
if [ -n "$encryption_password_file" ]; then
    IFS= read -r disk_password < "$encryption_password_file" || true
    [ -n "$disk_password" ] || die "the disk encryption password is empty"
else
    [ "$encrypt" != yes ] || [ -n "$password" ] || die "disk encryption needs a non-empty password"
fi
install_key=""
if [ "$encrypt" = yes ]; then
    mkdir -p -m 0700 /run/meldra-install
    install_key=/run/meldra-install/disk-key
    (umask 077; printf '%s' "$disk_password" > "$install_key")
fi
disk_password=""

if [ "$swap" -gt 0 ] && [ "$mode" = erase ] && [ $(( size - 4 )) -lt "$swap" ]; then
    die "a ${swap} GiB swap file does not fit on a ${size} GiB disk"
fi

if [ "$mode" = erase ]; then
    case "$name" in *[0-9]) part=${disk}p ;; *) part=$disk ;; esac
    esp=${part}1
    root=${part}2
else
    [ -n "$esp_arg" ] && [ -n "$root_arg" ] || die "--alongside needs --esp and --root-partition"
    esp=$esp_arg
    root=$root_arg
    [ -b "$esp" ] || die "$esp is not a block-device partition"
    [ -b "$root" ] || die "$root is not a block-device partition"
    [ "$esp" != "$root" ] || die "the EFI and root partitions must be different"
    [ "$(lsblk -no PKNAME "$esp")" = "$name" ] || die "$esp is not on $disk"
    [ "$(lsblk -no PKNAME "$root")" = "$name" ] || die "$root is not on $disk"
    grep -q "^$esp " /proc/mounts && die "$esp is mounted; unmount it first"
    grep -q "^$root " /proc/mounts && die "$root is mounted; unmount it first"
    root_partno=$(cat "/sys/class/block/${root##*/}/partition")
fi
target=/run/meldra-install/target
mapped_root=""

cleanup() {
    umount "$target/boot/efi" 2>/dev/null || true
    umount "$target" 2>/dev/null || true
    [ -z "$mapped_root" ] || DM_DISABLE_UDEV=1 cryptsetup close "$mapped_root" 2>/dev/null || true
    [ "$install_key" = /run/meldra-install/disk-key ] && rm -f "$install_key" || true
}
trap cleanup EXIT

say "step 1/6: partitioning"
if [ "$mode" = erase ]; then
    wipefs --all --quiet "$disk"
    sfdisk --quiet --wipe always "$disk" <<EOF
label: gpt
size=512MiB, type=uefi, name="meldra-esp"
type=linux, name="meldra-root"
EOF
    [ -x /usr/bin/udevadm ] && udevadm settle --timeout=10 || sleep 2
    [ -b "$esp" ] && [ -b "$root" ] || die "partitions $esp and $root did not appear"
else
    # Give only the selected root partition Meldra's discovery label. No existing partition is deleted or moved.
    sfdisk --part-label "$disk" "$root_partno" meldra-root
fi

say "step 2/6: creating file systems"
if [ "$mode" = erase ]; then
    mkfs.vfat -F 32 -n MELDRA-ESP "$esp" >/dev/null
else
    [ "$(blkid -s TYPE -o value "$esp")" = vfat ] || die "$esp is not a FAT EFI system partition"
fi
filesystem_root=$root
if [ "$encrypt" = yes ]; then
    # Keep production installs memory-hard. Pure-emulation smoke tests may opt into a deliberately weak PBKDF
    # so they can exercise the LUKS format/unlock path without spending many minutes deriving each test key.
    pbkdf_args="--pbkdf argon2id --pbkdf-memory 65536 --pbkdf-parallel 4 --pbkdf-force-iterations 4"
    if [ "${MELDRA_INSTALL_TEST_PBKDF:-0}" = 1 ]; then
        pbkdf_args="--pbkdf pbkdf2 --pbkdf-force-iterations 1000"
    fi
    # shellcheck disable=SC2086  # fixed argument strings selected above, intentionally split for cryptsetup
    cryptsetup luksFormat --batch-mode --type luks2 $pbkdf_args --key-file "$install_key" "$root"
    DM_DISABLE_UDEV=1 cryptsetup open --key-file "$install_key" "$root" meldra-root
    mapped_root=meldra-root
    filesystem_root=/dev/mapper/meldra-root
fi
mkfs.ext4 -q -F -L meldra-root "$filesystem_root"

say "step 3/6: copying the system"
mkdir -p "$target"
mount -t ext4 "$filesystem_root" "$target"
# Copy in the background and report how much of the system has arrived (the file system's used space, against
# the source's size measured first).
total_kib=$(du -skx "$source_root/usr" "$source_root/etc" "$source_root/opt" "$source_root/var" 2>/dev/null |
            awk '{s += $1} END {print s + 0}')
start_kib=$(df -k "$target" | awk 'NR == 2 {print $3}')
(
    cd "$source_root"
    for entry in *; do
        case "$entry" in
            proc|sys|dev|run|tmp|mnt|media|home|init|newroot|lost+found) ;;
            *) cp -a "$entry" "$target/" ;;
        esac
    done
) &
copier=$!
while kill -0 "$copier" 2>/dev/null; do
    used=$(( $(df -k "$target" | awk 'NR == 2 {print $3}') - start_kib ))
    [ "$total_kib" -gt 0 ] && percent=$(( used * 100 / total_kib )) || percent=0
    [ "$percent" -le 99 ] || percent=99
    say "progress $percent"
    sleep 2
done
wait "$copier" || die "copying the system failed (is the disk large enough?)"
say "progress 100"
for directory in proc sys dev run mnt media home; do mkdir -p "$target/$directory"; done
mkdir -p -m 1777 "$target/tmp"

say "step 4/6: configuring the installed system"
services=$target/etc/meldra/services
# The live image keeps /home on a tmpfs and offers an unauthenticated root shell on the serial port; an
# installed system does neither.
rm -f "$services/02-home.service" "$services/80-serial-shell.service"
printf 'command=/bin/mount -t tmpfs -o mode=1777,nosuid,nodev tmpfs /tmp\nrespawn=no\n' > "$services/02-tmp.service"
tr -d '-' < /proc/sys/kernel/random/uuid > "$target/etc/machine-id"
echo "$hostname" > "$target/etc/hostname"
printf '127.0.0.1 localhost\n127.0.1.1 %s\n::1 localhost\n' "$hostname" > "$target/etc/hosts"
ln -snf "../usr/share/zoneinfo/$timezone" "$target/etc/localtime"
echo "$timezone" > "$target/etc/timezone"
printf 'KEYMAP=%s\n' "$keyboard_layout" > "$target/etc/vconsole.conf"
sed -i '/^XKB_DEFAULT_LAYOUT[[:space:]]/d' "$target/etc/meldra/session-env.conf"
printf 'XKB_DEFAULT_LAYOUT DEFAULT=%s\n' "$keyboard_layout" >> "$target/etc/meldra/session-env.conf"

# Mutter stores the desktop layout in dconf; the environment setting above also covers ReGreet/Cage and is the
# fallback before the user's settings database exists.
mkdir -p "$target/etc/dconf/profile" "$target/etc/dconf/db/local.d"
printf 'user-db:user\nsystem-db:local\n' > "$target/etc/dconf/profile/user"
printf "[org/gnome/desktop/input-sources]\nsources=[('xkb', '%s')]\n" "$keyboard_layout" \
    > "$target/etc/dconf/db/local.d/00-meldra-input"
/usr/bin/chroot "$target" /usr/bin/dconf update

# The live account is "meldra" (uid 1000); rename it if another name was asked for, and give it the full name.
if [ "$user" != meldra ]; then
    sed -i "s/^meldra:/$user:/; s|/home/meldra:|/home/$user:|" "$target/etc/passwd"
    sed -i "s/^meldra:/$user:/; s/\([:,]\)meldra\(,\|$\)/\1$user\2/g" "$target/etc/group"
fi
awk -F: -v OFS=: -v name="$full_name" '$3 == 1000 { $5 = name } { print }' "$target/etc/passwd" \
    > "$target/etc/passwd.new" && mv "$target/etc/passwd.new" "$target/etc/passwd"
chmod 644 "$target/etc/passwd"
# Installed systems start at the login screen unless automatic login was asked for: the live image's automatic
# login section runs from its marker comment to the end of the file.
if [ "$autologin" = yes ]; then
    sed -i '/^# meldra-live-autologin/,$ { s/^# meldra-live-autologin.*/# Automatic login (chosen in the installer)/; s/^user = .*/user = "'"$user"'"/ }' \
        "$target/etc/greetd/config.toml"
else
    sed -i '/^# meldra-live-autologin/,$d' "$target/etc/greetd/config.toml"
fi
# The live image's installer permission and its "Install Meldra" launcher have no place on an installed system.
rm -f "$target/etc/polkit-1/rules.d/50-meldra-live-installer.rules" "$target/etc/sudoers.d/10-meldra-live" \
      "$target/usr/share/applications/org.meldra.Installer.desktop"
mkdir -p "$target/home/$user"
chown 1000:1000 "$target/home/$user"
chmod 700 "$target/home/$user"

# Passwords live in /etc/shadow (root only). Root is locked: administration goes through the user's account.
if [ -n "$password" ]; then
    hash=$(printf '%s\n' "$password" | cryptpw -m sha512 -P 0)
else
    hash=""
fi
days=$(( $(date +%s) / 86400 ))
{
    echo "root:!:$days:0:99999:7:::"
    while IFS=: read -r login _ uid _; do
        [ "$login" = root ] && continue
        if [ "$uid" = 1000 ]; then echo "$login:$hash:$days:0:99999:7:::"; else echo "$login:!:$days::::::"; fi
    done < "$target/etc/passwd"
} > "$target/etc/shadow"
chmod 600 "$target/etc/shadow"
password=""

if [ "$swap" -gt 0 ]; then
    say "making a ${swap} GiB swap file"
    dd if=/dev/zero of="$target/swapfile" bs=1M count=$(( swap * 1024 )) status=none 2>/dev/null ||
        dd if=/dev/zero of="$target/swapfile" bs=1M count=$(( swap * 1024 )) 2>/dev/null ||
        die "could not make the swap file"
    chmod 600 "$target/swapfile"
    /bin/busybox mkswap "$target/swapfile" >/dev/null
    printf 'command=/bin/busybox swapon /swapfile\nrespawn=no\n' > "$services/03-swap.service"
fi

say "step 5/6: installing the boot loader and kernel to the EFI system partition"
mkdir -p "$target/boot/efi"
mount -t vfat "$esp" "$target/boot/efi"
boot=/usr/lib/meldra/boot
for file in "$boot/BOOTX64.EFI" "$boot/mmx64.efi" "$boot/grubx64.efi" /boot/vmlinuz /boot/ucode.img \
        /usr/lib/meldra/crypt-root-initramfs.img; do
    [ -f "$file" ] || die "$file is missing from the live system"
done
efi="$target/boot/efi/EFI/Meldra"
mkdir -p "$efi"
cp "$boot/BOOTX64.EFI" "$efi/shimx64.efi"
cp "$boot/mmx64.efi" "$boot/grubx64.efi" "$boot/ENROLL_THIS_KEY_IN_MOKMANAGER.cer" "$efi/"
cp /boot/vmlinuz "$efi/vmlinuz"
cp /boot/ucode.img "$efi/ucode.img"
cp /usr/lib/meldra/crypt-root-initramfs.img "$efi/initrd.img"
rm -f "$efi/meldra.efi"
# Meldra's signed unified kernel images (meldra-uki): the boot menu chainloads them, so with Secure Boot on the
# initramfs and kernel command line are covered by Meldra's signature too.
for image in meldra-uki.efi meldra-uki-recovery.efi; do
    [ -f "/usr/lib/meldra/uki/$image" ] && cp "/usr/lib/meldra/uki/$image" "$efi/$image"
done
# The installed system's configuration (/etc/meldra/system.toml, from the choices above) and its boot menu
# (\EFI\Meldra\grub.cfg): Mantle writes both, and `sudo mantle` changes them later.
/usr/bin/mantle --root "$target" init --force >/dev/null || die "could not write the system configuration"
/usr/bin/mantle --root "$target" --esp "$target/boot/efi" apply --only boot --yes >/dev/null ||
    die "could not write the boot menu"
# A fresh disk stays bootable through the standard removable-media path even on firmware that forgets or refuses
# boot entries. Alongside installs never overwrite another system's fallback loader.
fallback_loader=no
if [ "$mode" = erase ]; then
    fallback_loader=yes
    mkdir -p "$target/boot/efi/EFI/BOOT"
    cp "$boot/BOOTX64.EFI" "$boot/mmx64.efi" "$boot/grubx64.efi" "$efi/grub.cfg" "$target/boot/efi/EFI/BOOT/"
fi

if ! grep -q ' /sys/firmware/efi/efivars ' /proc/mounts; then
    mount -t efivarfs efivarfs /sys/firmware/efi/efivars
fi
esp_partno=$(cat "/sys/class/block/${esp##*/}/partition")
# Replace an entry an earlier Meldra install left, rather than piling them up.
efibootmgr 2>/dev/null | sed -n 's/^Boot\([0-9A-Fa-f]\{4\}\)\*\{0,1\} Meldra OS.*/\1/p' | while read -r number; do
    efibootmgr --bootnum "$number" --delete-bootnum >/dev/null 2>&1 || true
done
efibootmgr --create --disk "$disk" --part "$esp_partno" --label "Meldra OS" \
    --loader '\EFI\Meldra\shimx64.efi' >/dev/null || \
    [ "$fallback_loader" = yes ] || die "could not register the Meldra boot entry, and an alongside install has no fallback"

# Where meldra-update puts a new kernel: the EFI system partition, by its partition UUID.
esp_partuuid=$(blkid -s PARTUUID -o value "$esp" 2>/dev/null || true)
printf 'esp_partuuid=%s\nfallback_loader=%s\n' "$esp_partuuid" "$fallback_loader" > "$target/etc/meldra/boot.conf"

say "step 6/6: writing everything to disk"
mkdir -p "$target/var/log"
{
    echo "Meldra installed $(date -u '+%Y-%m-%d %H:%M UTC') from $source_root"
    echo "disk $disk ($mode mode), encryption $encrypt, swap ${swap} GiB, autologin $autologin"
    echo "account $user, computer $hostname, keyboard $keyboard_layout, time zone $timezone"
} > "$target/var/log/meldra-install.log"
sync
cleanup
trap - EXIT
say "done"
