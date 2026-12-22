# Meldra OS website: v0 prompt

Paste everything below the line into v0 as one prompt, and upload these files with it so v0 uses the real logo and
the real system instead of inventing them:

- `docs/brand/meldra-logo.svg` (the logo; v0 must use it as is)
- `docs/screenshots/gnome-fastfetch.png`, `cosmic-desktop.png`, `cosmic-terminal.png`, `gnome-overview.png`,
  `gnome-settings.png`, `budgie-desktop.png`, `budgie-menu.png`, `installer-welcome.png`, `installer-disk.png`,
  `secure-boot-enroll.png`, `login.png`, `firefox-cosmic.png`

Before each regeneration, check the facts under "Content" against README.md; they change as work lands. There is
no public release yet, so the download page must not link to an ISO until there is one.

---

Build a complete, production-quality website for **Meldra OS**, an independent open-source operating system in
developer preview. Use Next.js (App Router), TypeScript, Tailwind CSS and shadcn/ui. Every page must:
- work from 360 px wide up to large desktops;
- offer light and dark themes, with dark as the default;
- meet WCAG 2.2 AA contrast, work fully by keyboard, and respect `prefers-reduced-motion`.

## Brand

- **Name:** "Meldra OS" on first mention, "Meldra" after.
- **Tagline:** "Linux compatibility. BSD discipline. One carefully engineered system."
- **Logo:** use the uploaded `meldra-logo.svg` exactly as it is. Never redraw, recolour, round or smooth it.
  - It is pixel art: a square of chunky blocks. A teal panel sits on the left and a peach panel on the right,
    split by a dark vertical stem that comes down from the top and forks into two diagonal arms toward the lower
    corners. A lavender stepped triangle fills the space between the arms.
  - The visible pixel steps are intentional, because the same logo is drawn in the terminal by fastfetch (see
    the screenshots). Render it with `image-rendering: pixelated`, only at whole-number multiples of its grid.
  - Wordmark: "Meldra" set in the body font beside the logo, not drawn into it.
- **Colours** (taken from the logo):
  - Teal `#86DCD6` → `#489CA0` (primary accent).
  - Peach `#F8BA8A` → `#E28660` (secondary accent).
  - Lavender `#B0ACE0` → `#8480BE` (borders, focus rings, highlights).
  - Night indigo `#151633` (dark background) and deep navy `#0E1026` (darkest surfaces).
  - Mist `#F4F2FB` (light background).
- **Type:** Inter for UI and body; JetBrains Mono for code, terminal output and version numbers.
- **Mood:** calm, precise, trustworthy, slightly warm, with generous spacing.
  - A light, optional nod to the pixel logo is welcome: for example, a 4 px stepped edge on section dividers, or
    a block-grid pattern faint in the hero background.
  - No neon, no stock photos of people, no "cyber" imagery, no AI-generated wallpaper-style art.
  - No fake testimonials, download counts, star counts or user numbers.

## Images

- **Screenshots:** use the uploaded screenshots exactly as they are. Never redraw, mock up or "improve" the OS
  interface.
  - Show them in a thin window frame with rounded corners and a soft lavender shadow.
  - Write descriptive alt text from what each one shows.
- **Open Graph image (1200×630):** generate one. Put the logo, scaled with crisp pixels, on night indigo, with
  "Meldra OS" and the tagline in Inter beside it.
- **Other art:** don't generate any. Where a section needs a visual, use a screenshot, the logo, a terminal-styled
  block, or a simple diagram drawn as accessible SVG with lines and labels.

## Site map

- **Pages:** `/` Home · `/features` · `/screenshots` · `/download` · `/secure-boot` · `/roadmap` · `/docs` ·
  `/about` · a 404 page.
- **Header:** the logo and wordmark, the main navigation, a theme toggle, and a "GitHub" button linking to
  `https://github.com/XenoTechWorks/Meldra-OS`.
- **Footer:**
  - Columns of links.
  - "Hearth and Meldra's own tools are GPL-2.0; every other component keeps its upstream licence."
  - "Meldra OS is a developer preview."

## Home page

1. **Hero:**
   - A small pill above the heading: "Developer preview · tested in virtual machines".
   - The tagline as the H1.
   - Sub-line: "An independent operating system on Linux 6.18, with its own init system, package manager,
     installer and signed updates, and three desktops to choose from."
   - Buttons: "Get Meldra" → `/download`; "See it running" → `/screenshots`.
   - On the right, `gnome-fastfetch.png` in a window frame, with a soft glow.
2. **Status strip:** compact stats in mono: `Linux 6.18.62` · `glibc 2.44` · `Mesa 26.2` · `Hearth PID 1` ·
   `Secure Boot ✓`.
3. **Pick your desktop:** three cards with the real screenshots.
   - **GNOME 50** (`gnome-overview.png`)
   - **Budgie 10.10** (`budgie-desktop.png`)
   - **COSMIC** (`cosmic-desktop.png`)
   - Each card has one line about the desktop and the note "its own live ISO".
4. **Works with your hardware:** three columns, each with a short list:
   - **Intel:** iris, ANV, SOF audio, VMD, microcode.
   - **AMD:** radeonsi, RADV, ACP audio, microcode.
   - **NVIDIA:** nouveau, NVK Vulkan, GSP firmware.
   - Below them, an honest note with a link to the testing guide: "Built and included, but not yet tested on
     physical machines. Help by sending a hardware report."
5. **Starts with Secure Boot on:**
   - The chain drawn as an SVG diagram: firmware → shim (signed by Microsoft) → GRUB (signed by Meldra) → Linux
     (signed by Meldra) → modules (signed at build).
   - The `secure-boot-enroll.png` screenshot, captioned "Enroll Meldra's key once; after that it just starts."
   - A link to `/secure-boot`.
6. **Meldra's own pieces:** four cards.
   - **Hearth (init):** use the Hearth text under Content.
   - **Kiln (packages):** use the Kiln text under Content.
   - **Install Meldra:** seven steps, with encryption and install-alongside.
   - **meldra-update:** a signed index, rollback protection, and the previous kernel kept.
   - Add a terminal-styled block of Hearth's boot lines, with `OK` in green as on a real console:
     ```
     [  OK  ] Mounted early filesystems
     [  OK  ] Started D-Bus System Message Bus
     [  OK  ] Started Login and seat manager (elogind)
     [  OK  ] Started Network Manager
     [  OK  ] Started Bluetooth service
     [  OK  ] Started Login screen (greetd)
     ```
7. **Install in minutes:** three steps: start the live USB, open "Install Meldra", choose a disk, an account and
   optional encryption. Show `installer-welcome.png` and `installer-disk.png`.
8. **What's next:** a short roadmap teaser linking to `/roadmap`.
9. **Call to action:** "Try Meldra in a VM today", with buttons to the download page and GitHub.

## Other pages

- **/features:** one section per area, each with an honest status chip. Use green for "Working", teal for
  "Working in a VM", amber for "Ready to test" and grey for "Planned".
  - **Desktops:** GNOME Shell 50.6, Budgie 10.10.4 on labwc, COSMIC epoch 1.12.
  - **Apps:** Firefox 162 (Mozilla's signed build), Files, Text Editor, Console / COSMIC Terminal, Settings.
  - **Graphics:** Mesa 26.2, with Intel, AMD and NVIDIA open drivers, zink and virgl.
  - **Hardware support:** microcode, laptop touchpads, battery, backlight, vendor keys, SOF audio, USB-C,
    Thunderbolt, webcams, Wi-Fi and Bluetooth firmware.
  - **Network:** NetworkManager with WPA2/WPA3.
  - **Audio:** PipeWire with WirePlumber.
  - **Bluetooth:** BlueZ 5.88.
  - **Accessibility:** the Orca screen reader on every desktop.
  - **Security:** Secure Boot, signed modules only, LUKS2 encryption, signed updates.
  - **Install and login:** a UEFI installer with ext4, optional encryption, install alongside and a swap file,
    plus Meldra's own login screen.
- **/screenshots:** every uploaded screenshot in a responsive grid, grouped by Desktops, Apps, Installer and
  Secure Boot. Include a lightbox that works with the keyboard and with swipes. Captions state which desktop each
  is and that it is "captured from the real ISO in QEMU".
- **/download:**
  - A prominent notice: "No public release yet. Meldra is built from source today; the first release will be
    listed here."
  - Three ISO cards (GNOME, Budgie, COSMIC). Each shows "Coming with the first release" and disabled placeholder
    fields for size and SHA-256, with a copy button.
  - System requirements: a 64-bit x86 PC, 2 GB of memory, 8 GB of disk, UEFI for installing (the live system also
    starts on BIOS), and Secure Boot on or off.
  - A "Build it yourself" code block:
    `make check`, `make kernel packages`, `python3 tools/build_gnome_platform.py --all`, `make cosmic-iso`.
  - A "Try it in QEMU" code block:
    `python3 tools/meldra_vm.py start --iso build/meldra-cosmic.iso --uefi --memory 2048`.
  - "Write it to a USB stick": `dd`, or Rufus in DD mode, or balenaEtcher.
  - A clear warning box: "Developer preview. Erasing a disk in the installer deletes everything on it."
- **/secure-boot:** a plain-language guide.
  - What Secure Boot is.
  - The chain diagram.
  - Enrolling the key in five numbered steps, using `secure-boot-enroll.png`. Warn that shim waits only 10
    seconds before continuing.
  - The certificate's name, "Meldra OS Secure Boot 2026", with a placeholder field for its SHA-256 fingerprint.
  - What is covered: the bootloader, the kernel, the modules.
  - What is not covered yet: the initramfs and the kernel command line.
  - How to turn Secure Boot off instead.
- **/roadmap:** a vertical timeline.
  - **Done:** three desktops; the installer; signed updates; Secure Boot; Intel, AMD and NVIDIA drivers; the
    hardware report tool.
  - **Next:** real-hardware reports; the first public release with the update repository online; clean
    reproducible builds and signed unified kernel images; Hyprland, then KDE Plasma; fonts for Chinese, Japanese
    and Korean; a recovery mode; the first isolated BSD-subsystem experiments.
  - Label it: "Order of work, not calendar promises."
- **/docs:** cards linking to the repository's documents: Architecture, Boot, Secure Boot, Hardware testing,
  Desktop, Updates, Security, Licensing, Roadmap. Link to
  `https://github.com/XenoTechWorks/Meldra-OS/blob/main/docs/<name>.md`, with the names `architecture`, `boot`,
  `secure-boot`, `hardware-testing`, `desktop`, `updates`, `security`, `licensing` and `roadmap`.
- **/about:**
  - The project rules: "Keep the system bootable after every integration step." "Port one subsystem at a time
    behind an explicit boundary." "Preserve upstream copyright and licence notices." "Require repeatable builds,
    tests and a rollback path." "Report limitations honestly."
  - The architecture as an accessible SVG:
    - Three boxes in a row: Linux 6.18 LTS (drivers + ABI), Meldra userspace (Hearth + Kiln), and Desktop
      profiles (GNOME, Budgie, COSMIC).
    - All three feed down into "reviewed subsystem adapters", which feeds "selected BSD designs".
  - A "Report a security issue" section pointing to the repository's security policy.

## Content (use verbatim where possible)

- "Meldra OS is an independent operating system. Linux runs its hardware and apps; on top sits its own
  userspace: Hearth, its init system, and Kiln, its package manager. Every package is built from pinned,
  checksummed sources."
- "Its longer-term goal is to bring in selected BSD designs one reviewed subsystem at a time, without breaking
  Linux compatibility. Every import needs clear provenance, compatible licensing, measurable benefit, tests and a
  rollback path."
- **Linux is the compatibility spine:** "Drivers, the syscall ABI and ordinary Linux apps keep working."
- **BSD work is admitted, not assumed:** "`components.toml` records where each piece came from, its licence, its
  boundary and how mature it is."
- **Upstream updates are the security unit:** "No growing pile of permanent one-off patches."
- **Hearth:** "Meldra's PID 1. It mounts the early filesystems, starts declarative services, restarts those that
  stop, prints a status line for each one at boot, and shuts down in order."
- **Kiln:** "Meldra's package format and manager: explicit dependencies, archives unpacked without path tricks or
  silent overwrites, and small enough to audit."
- **Honesty line** (show on Home, Download and Features): "Meldra is a developer preview. It installs and runs
  three desktops, starts with Secure Boot on and updates itself from a signed repository, but so far it has only
  been tested in virtual machines."

## Quality bar

- **Markup and images:**
  - Semantic HTML, with one H1 per page.
  - Descriptive alt text on every screenshot.
  - Visible lavender focus rings.
  - `next/image` for every screenshot; the logo is a plain `<img>` with pixelated rendering.
- **Metadata:** per-page title, description and Open Graph tags.
- **Performance:** no layout shift; Lighthouse scores of 95 or more in every category.
- **Motion:** subtle only. Cards lift slightly on hover, and screenshots fade in. Nothing moves when reduced
  motion is requested.
