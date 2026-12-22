#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Early userspace for the live ISO. The system is a compressed squashfs on the medium, read as it is used; only what
# the live session writes is kept in RAM (an overlay on a tmpfs). So the live system needs RAM for the desktop, not
# for a copy of the whole image.
#
# Kernel options: meldra.toram copies the squashfs into RAM first, so the medium can be removed afterwards (this
# needs RAM for the whole image again).

PATH=/bin
export PATH

mount -t devtmpfs devtmpfs /dev
mount -t proc proc /proc
mount -t sysfs sysfs /sys

fail() {
    echo "Meldra live: $1" >/dev/console
    echo "Dropping to a shell." >/dev/console
    exec sh </dev/console >/dev/console 2>&1
}

image_id=$(cat /live-image-id)
mkdir -p /medium /lower /rw /newroot

# The medium is whichever disk carries this image's ID: a CD/DVD drive, or a USB stick the ISO was written to
# (whole disk or a partition). Devices can take a few seconds to appear.
found=""
tries=0
while [ -z "$found" ] && [ "$tries" -lt 150 ]; do
    for device in /dev/sr* /dev/sd* /dev/vd* /dev/nvme*n* /dev/mmcblk*; do
        [ -b "$device" ] || continue
        if mount -t iso9660 -o ro "$device" /medium 2>/dev/null; then
            if [ "$(cat /medium/live/meldra-live.id 2>/dev/null)" = "$image_id" ]; then
                found=$device
                break
            fi
            umount /medium
        fi
    done
    [ -n "$found" ] || sleep 0.1
    tries=$((tries + 1))
done
[ -n "$found" ] || fail "the live medium was not found"
echo "Meldra live: system found on $found" >/dev/console

mount -t tmpfs -o mode=0755 tmpfs /rw
squashfs=/medium/live/root.sfs
if grep -qw meldra.toram /proc/cmdline; then
    echo "Meldra live: copying the system into RAM" >/dev/console
    cp /medium/live/root.sfs /rw/root.sfs || fail "copying the system into RAM failed (not enough memory?)"
    squashfs=/rw/root.sfs
fi
mount -t squashfs -o ro,loop "$squashfs" /lower || fail "could not mount $squashfs"
mkdir -p /rw/upper /rw/work
mount -t overlay overlay -o lowerdir=/lower,upperdir=/rw/upper,workdir=/rw/work /newroot \
    || fail "could not mount the live root"

# Keep the medium and the layers reachable in the live system (the installer checks the medium so it is not chosen
# as a target). /run is not used: Hearth mounts a fresh tmpfs there.
live=/newroot/mnt/meldra-live
mkdir -p "$live/medium" "$live/lower" "$live/rw"
if grep -qw meldra.toram /proc/cmdline; then
    umount /medium
else
    mount --move /medium "$live/medium"
fi
mount --move /lower "$live/lower"
mount --move /rw "$live/rw"

umount /proc /sys
mount --move /dev /newroot/dev
exec switch_root /newroot /sbin/hearth
