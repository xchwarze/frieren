# Frieren: The micro-framework for security gadgets

![Panel](assets/panel.png)

## Description

Frieren is a framework for running security tools on OpenWrt routers and Single Board Computers (SBCs). It provides a web panel with WiFi management, installable modules, an integrated terminal, and a package manager. The stack is a PHP backend API with a React frontend, designed to be lightweight enough for embedded devices while remaining extensible through third-party modules.

## Features

- **WiFi Management** — Create, edit, and remove wireless interfaces. Scan for networks, configure radios, edit raw UCI config.
- **Network** — Manage network interfaces, view DHCP leases, and run connectivity diagnostics.
- **Module System** — Install, remove, and pin third-party modules from a remote repository. Modules load dynamically as UMD bundles.
- **Package Manager** — Install and remove opkg packages directly from the web panel.
- **Integrated Terminal** — Web-based terminal (ttyd) accessible from the panel.
- **System Tools** — Dashboard with system stats, USB device listing, filesystem usage, syslog viewer, diagnostics, and init.d service control.
- **Settings** — Configure hostname, timezone, user password, and panel theme.
- **Extensible** — Scaffold new modules with `frieren-module-template`. PHP controller + React frontend per module.

## Components

- **[frieren-back](frieren-back/)** — PHP micro-framework. JSON POST API with session auth, CSRF, UCI config integration, and a mini ORM.
- **[frieren-front](frieren-front/)** — React SPA (Vite, Wouter, Jotai, React Query). Supports dynamic UMD module loading.
- **[frieren-module-template](frieren-module-template/)** — Scaffolding tool for developing third-party modules with shared dependencies via window globals.
- **[frieren-terminal](frieren-terminal/)** — `@frieren/terminal-core`, a TypeScript/xterm.js library bundled into the frontend. Provides the live ttyd terminal client, a read-only log viewer, and the shared terminal themes.
- **[tools](tools/)** — Development helpers: device deploy script, API test client, SSH command helper, and a PHP minifier.

## Related Repositories

- **[Frieren Modules](https://github.com/xchwarze/frieren-modules)**: Contains community-developed modules based on the `frieren-module-template`. This repository is a resource for users looking to extend the functionality of their Frieren installation with additional features.
- **[Frieren Release](https://github.com/xchwarze/frieren-release)**: Hosts the installers for deploying precompiled versions of Frieren. This repository is ideal for users who wish to install Frieren quickly and easily without going through the build process.
- **[Frieren Modules Release](https://github.com/xchwarze/frieren-modules-release)**: Build pipeline for the module catalog — generates the `modules.json` index and the per-module release tarballs that the panel installs from.
- **[Frieren RAM Bundle](https://github.com/0xn1k5/frieren-ram-bundle)**: Prebuilt RAM-deploy bundle — nginx, php8-fpm, ttyd, frieren and all dependencies as a single tar.gz served via GitHub raw/jsDelivr for `frieren start`.

## Installation

Frieren runs on OpenWrt (official builds, not forks). It can be installed via an automated script or compiled manually.

### Quick Installation

For a quick and easy installation, execute the following command in your terminal. This script will handle all necessary configurations and setup steps:

```bash
wget -qO- https://raw.githubusercontent.com/xchwarze/frieren-release/master/install/install-openwrt.sh | sh
```

> **New to this? Start here.** If you're not sure what OpenWrt is, how to flash it, or
> how to open the panel afterwards, follow the step-by-step, beginner-friendly
> **[Installation FAQ](FAQ.md)** — it walks you through everything from a clean device to
> logging in.

### RAM Installation (low-flash devices, no USB port)

For devices where the official installer doesn't fit — tiny flash (e.g. 8 MB
routers with ~2 MB free overlay and **no USB port** for extroot) — the
[ram-deploy/](ram-deploy/) toolchain runs the entire stack from RAM (tmpfs)
instead:

```bash
# on the router (OpenWrt 23/24.x), as root:
wget -qO /usr/bin/frieren https://raw.githubusercontent.com/xchwarze/frieren/master/ram-deploy/frieren
chmod +x /usr/bin/frieren

frieren start     # streams the full bundle into /tmp (~17 MB RAM) and starts it
frieren status    # panel: http://<router-ip>:5000/  (login = router root password)
frieren stop      # tear it all down — router returns to stock, RAM reclaimed
```

Everything runs from tmpfs and is wiped by a reboot **by design** — `frieren start`
brings the panel back in under a minute. Nothing is installed into flash beyond
the management script and a handful of symlinks. On-device opkg is never used
(it OOMs tiny routers), so the bundle is pre-resolved and hosted on
[GitHub](https://github.com/0xn1k5/frieren-ram-bundle), with an offline mode
(scp the tarball to `/tmp/frieren-stage.tar.gz`) and a
[bundle rebuilder](ram-deploy/build-bundle.py) for other devices/architectures.
Hardware requirements, the full architecture, known pitfalls (opcache's 128 MB
shm default, tmpfs peaks, busybox wget quirks) and troubleshooting are
documented in [ram-deploy/README.md](ram-deploy/README.md).

Verified on a TP-Link Archer C20 v5 (MediaTek MT7628AN, 58 MB RAM, 8 MB
flash) running OpenWrt 24.10.8 — panel, login (`/etc/shadow` auth), module
catalog and captures all working.

### Manual Compilation

Each component within the Frieren project (`frieren-back`, `frieren-front` and `frieren-module-template`) has its own detailed `README.md` file with specific build and installation instructions. Please refer to these files in their respective directories for more detailed guidance.

### Module Development

Use `frieren-module-template` to scaffold new modules. Run `yarn wizard` to set up a new module, develop your feature, then `yarn build` to compile a UMD bundle. See the [module template README](frieren-module-template/README.md) for details.

## License

This project is licensed under the PolyForm Noncommercial License 1.0.0.

Non-commercial use is permitted. Commercial use is not permitted under this license.
Commercial use requires a separate commercial license from the author.

For commercial licensing, contact: xchwarze@gmail.com

## Contributing

Contributions welcome — new features, bug fixes, or modules. See each component's README for build instructions.

## Authors

- **Lead Developer**: DSR! - xchwarze@gmail.com

## Support the Development

If you find Frieren useful, consider supporting development. Donations fund testing hardware and ongoing work. Send via Binance or join [Patreon](https://www.patreon.com/xchwarze) for exclusive updates and builds.

[![patreon](assets/patreon.png)](https://www.patreon.com/xchwarze)
![binance-qr](assets/binance-qr.png)
