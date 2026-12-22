.PHONY: all check test audit sources kernel-config kernel glibc init packages graphics-packages desktop-libs fonts xkeyboard-config labwc gnome-backgrounds gnome-classics rootfs desktop-rootfs desktop-initramfs desktop-preview gnome-iso budgie-iso cosmic-iso updates gnome-smoke budgie-smoke cosmic-smoke gnome-power-smoke orca-smoke install-smoke install-storage-smoke install-gui-smoke installer-smoke initramfs boot-smoke labwc-plan gnome-plan status clean

BUSYBOX ?= build/host-src/busybox-1.36.1/busybox

all: init

sources:
	python3 tools/fetch_sources.py

kernel-config: sources
	python3 tools/build_kernel.py --configure-only

kernel: sources
	python3 tools/build_kernel.py

glibc:
	python3 tools/build_glibc.py

check: audit init test

audit:
	python3 tools/component_audit.py components.toml

test:
	python3 -m unittest discover -s tests -v

init: build/hearth

initramfs: build/hearth
	python3 tools/build_initramfs.py --hearth build/hearth-static --busybox $(BUSYBOX) --output build/meldra-initramfs.cpio.gz

boot-smoke: initramfs
	./scripts/boot-smoke.sh

labwc-plan:
	python3 tools/resolve_profile.py meldra-labwc

gnome-plan:
	python3 tools/resolve_profile.py meldra-gnome

packages: build/hearth
	python3 tools/build_core_packages.py --hearth build/hearth --busybox $(BUSYBOX) --output build/packages

graphics-packages: glibc
	python3 tools/build_graphics_packages.py --output build/packages

desktop-libs: graphics-packages
	python3 tools/build_desktop_libraries.py

fonts:
	python3 tools/build_fonts.py

xkeyboard-config:
	python3 tools/build_xkeyboard_config.py

labwc: desktop-libs fonts xkeyboard-config
	python3 tools/build_labwc.py

gnome-backgrounds:
	python3 tools/build_gnome_backgrounds.py

gnome-classics: gnome-backgrounds
	python3 tools/build_gnome_classics.py

rootfs: packages
	python3 tools/assemble_rootfs.py --root build/rootfs --packages build/packages

desktop-rootfs: labwc packages
	python3 tools/assemble_rootfs.py --root build/rootfs-desktop --packages build/packages

desktop-initramfs: desktop-rootfs
	python3 tools/pack_rootfs.py --root build/rootfs-desktop --output build/meldra-desktop-initramfs.cpio.gz

desktop-preview: desktop-initramfs
	./scripts/run-desktop-preview.sh

gnome-iso: build/bzImage
	python3 tools/build_iso.py --desktop gnome --rootfs build/rootfs-gnome --output build/meldra-gnome.iso

budgie-iso: build/bzImage
	python3 tools/build_iso.py --desktop budgie --rootfs build/rootfs-budgie --output build/meldra-budgie.iso

cosmic-iso: build/bzImage
	python3 tools/build_iso.py --desktop cosmic --rootfs build/rootfs-cosmic --output build/meldra-cosmic.iso

gnome-smoke:
	python3 tools/gnome_smoke.py --desktop gnome

budgie-smoke:
	python3 tools/gnome_smoke.py --desktop budgie

cosmic-smoke:
	python3 tools/gnome_smoke.py --desktop cosmic

gnome-power-smoke:
	python3 tools/power_smoke.py

orca-smoke:
	python3 tools/orca_smoke.py

install-smoke:
	python3 tools/install_smoke.py

install-storage-smoke:
	python3 tools/install_storage_smoke.py

install-gui-smoke:
	python3 tools/install_gui_smoke.py

installer-smoke:
	$(MAKE) install-storage-smoke
	$(MAKE) install-gui-smoke

updates:
	python3 tools/publish_updates.py build

status:
	python3 tools/readiness.py

build/hearth: init/hearth.c
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) -std=c11 -O2 -Wall -Wextra -Werror -pedantic -o $@ $< $(LDFLAGS)

clean:
	rm -f build/hearth
	rm -f build/meldra-initramfs.cpio.gz

