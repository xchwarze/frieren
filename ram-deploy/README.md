# RAM Deploy — Frieren on low-flash devices

Run the full Frieren stack **entirely from RAM** on OpenWrt devices that don't
have enough flash storage for the official installer — tiny routers (8 MB flash,
~2 MB writable overlay) **without a USB port** for extroot.

This directory adds deployment tooling for flash-poor hardware. The Frieren
panel itself is untouched — this is a purely additive component.

## Why

The official installer pulls `php8-fpm`, `nginx`, `ttyd` and friends (~4–6 MB
installed) into the flash overlay. On an 8 MB router that's impossible:

| resource | Archer C20 v5 (reference device) | needed |
|---|---|---|
| writable overlay (flash) | **1.8 MB free** | ~5 MB |
| USB port for extroot | **none** | — |
| RAM | 58 MB total, ~25 MB practically usable | stack runs in ~10 MB |

The trick: run everything from `/tmp` (tmpfs/RAM). The stack needs RAM, not
flash — a reboot just means running `frieren start` again.

Second problem: running `opkg` **on** such a router OOMs it (parsing full
package indexes exceeds the free RAM — this literally rebooted the reference
router mid-install during development). So the bundle is resolved, downloaded
and extracted **on a build machine** and shipped as one tar.gz the router
only streams and untars — no opkg, no per-package downloads on-device.

## Quick start

Router requirements: OpenWrt 23/24.x, root SSH, ~25 MB free in `/tmp`,
internet (or a pre-copied bundle — see offline mode below).

```sh
# from this directory, on your computer:
./install.sh 192.168.1.1 root

# or manually on the router:
wget -qO /usr/bin/frieren https://raw.githubusercontent.com/0xn1k5/frieren/master/ram-deploy/frieren
chmod +x /usr/bin/frieren

# then:
frieren start     # ~40-60 s cold; deploys to RAM and starts everything
frieren status    # services + memory summary
frieren stop      # tear down: kill services, wipe /tmp/frieren, remove symlinks
frieren restart
frieren help
```

Panel: `http://<router-ip>:5000/` — login with the router's `root` password
(same as SSH/LuCI). Web terminal (ttyd): port `5001`, spawned on demand by the
panel's Terminal module.

## How it works

```
frieren start
  ├─ stream bundle (wget -qO- | tar -xzf -)  →  /tmp/frieren/   (≈17 MB tmpfs)
  │    sources in order (3 fallbacks):
  │      1. raw.githubusercontent.com/0xn1k5/frieren-ram-bundle
  │      2. cdn.jsdelivr.net/gh/0xn1k5/frieren-ram-bundle
  │      3. github.com/0xn1k5/frieren-ram-bundle (release asset)
  │    offline mode: /tmp/frieren-stage.tar.gz is used instead if present
  ├─ symlink farm on the flash overlay (~5 KB):
  │    /usr/share/frieren, /usr/bin/ttyd, /usr/lib/php8, /etc/php.ini,
  │    /etc/php8, /usr/share/zoneinfo → into the RAM prefix
  │    /etc/config/frieren = real file (uci writes persist on flash)
  ├─ start php8-fpm (unix socket /var/run/php8-fpm.sock, 1 worker, 8 MB limit)
  ├─ start nginx (:5000, generated minimal conf, temp paths under /tmp)
  └─ self-test the JSON API, print panel URL
```

- **Auth** unchanged: PHP verifies `/etc/shadow` (fpm runs as root).
- **State**: uci config persists on flash; everything else (app, binaries,
  libs, sessions, captures, installed modules) is RAM-only and gone after
  reboot **by design**.
- **Streaming, not store-then-extract**: keeping the 6.7 MB tarball on tmpfs
  *and* extracting 17 MB peaks at ~24 MB of RAM — enough to thrash a 58 MB
  router into a watchdog reset (happened during development; see
  [Pitfalls](#pitfalls--lessons-learned)). Piping wget into tar halves the peak.

## The bundle

`frieren-stage.tar.gz` (~6.7 MB compressed, ~17 MB extracted) is a
rootfs-shaped tree holding the complete runtime:

- `frieren` 1.5.0 (from [frieren-release](https://github.com/xchwarze/frieren-release))
- `nginx-ssl` 1.26.x (provides the virtual `nginx` dependency; smaller than nginx-full)
- `php8-fpm` + `php8` + `php8-mod-{session,sqlite3,opcache}` 8.3.x
- `ttyd` 1.7.x + `libuv1`, `libwebsockets-full`, `libcap`
- libs: `libopenssl3`, `libpcre2-8-0`, `libxml2-16`, `libsqlite3-0`, `libstdcpp6`,
  `zlib`, `libatomic1`, `librt`, `usbutils`+`usbids`, `coreutils-nohup`, `zoneinfo-core`
- pre-tweaked configs: reduced php-fpm pool (1–2 children, 8 MB limit),
  opcache disabled, absolute-path nginx conf with `/tmp` temp paths,
  `LD_LIBRARY_PATH` pointing into the prefix

Prebuilt copies are hosted at
[0xn1k5/frieren-ram-bundle](https://github.com/0xn1k5/frieren-ram-bundle)
(repo file + release asset `v1.0.0`).

### Rebuilding for another device or OpenWrt version

```sh
ssh root@<router> 'opkg list-installed' | cut -d' ' -f1 > installed.txt
python3 build-bundle.py \
    --version 24.10.8 --arch mipsel_24kc --target ramips/mt76x8 \
    --installed installed.txt
```

- `--installed` must list what's already on the target (the resolver skips those).
- `--arch` / `--target` switch package feeds; add `--kmods-url` only if a seed
  pulls in a kernel module (the reference device needs none).
- `--enable-opcache` only makes sense where ≥32 MB is comfortably free.
- Pool sizing flags: `--max-children`, `--start-servers`.
- Output `bundle-build/frieren-stage.tar.gz`: host it anywhere raw-downloadable
  and point `BUNDLE_URL*` in the `frieren` script at it — or scp it to the
  router's `/tmp/frieren-stage.tar.gz` for offline mode.

## Pitfalls & lessons learned

Everything below was hit for real on the reference hardware:

1. **opcache's 128 MB default allocation.** Frieren's bundled `php.ini` has
   `zend_extension=opcache.so` *before* `opcache.memory_consumption=4`. PHP
   allocates opcache's shared-memory segment at zend_extension load — using
   the 128 MB default, because the ini line hasn't been parsed yet — and
   php-fpm fatals instantly on a 58 MB router. The bundle disables opcache
   (`;zend_extension=...` + `20_opcache.ini` renamed `.off`). Cost: slower
   PHP, irrelevant at panel scale.
2. **opkg OOM-reboots tiny routers.** `opkg update` on ~13 MB free RAM pulls
   multi-MB package lists and blows up (watchdog reset mid-command during
   development). Hence: zero opkg on-device — the bundle is resolved offline.
3. **tmpfs double-footprint watchdog reset.** Download-then-extract holds
   tarball + extraction in RAM simultaneously (~24 MB peak) → thrash →
   hardware watchdog reboot. Fix: stream `wget -qO- URL | tar -xzf -` (~17 MB peak).
4. **busybox wget quirks.** No `-t` retries flag (silently prints usage);
   hangs forever on unreachable hosts unless you pass `-T <sec>`. The script
   uses `-qO- -T 30` per source with three fallbacks.
5. **github.com itself is often unreachable from routers** behind flaky ISP
   links; `raw.githubusercontent.com` and `cdn.jsdelivr.net` usually are.
   Hence the source chain ordering.
6. **BSD vs GNU tooling.** Build scripts run on the build machine (macOS/Linux),
   router scripts must be POSIX ash (no bashisms, no `PIPESTATUS`, careful with
   `sed` block buffering when piping).

## Resource footprint (reference device, panel idle)

| metric | value |
|---|---|
| tmpfs (`/tmp/frieren`) | 17.2 MB of 28.4 MB |
| php8-fpm + nginx RSS | ~4 MB (plus shared mmaps) |
| flash overlay used | ~10 KB (script + symlinks + uci copy) |
| RAM "available" after start | low, but 20+ MB of cache is reclaimable |

The panel is fine with LuCI running simultaneously; heavy module use (captures,
large downloads) can press against the margin — stop what you're not using.

## Teardown & reboot behavior

- `frieren stop` kills php-fpm/nginx, removes the whole prefix, symlinks and
  runtime files → the router is back to stock, RAM fully reclaimed.
- Reboot: everything in `/tmp` is gone; `/usr/bin/frieren` (the only
  flash-resident piece, ~8 KB) survives → `frieren start` restores the panel.
- The panel's own "uninstall" (uci-driven) only removes module files; use
  `frieren stop` for the full teardown.

## Troubleshooting

| symptom | cause / fix |
|---|---|
| `start` fails at download | router internet down → scp bundle to `/tmp/frieren-stage.tar.gz` (offline mode), retry |
| `start` OOM-warns then succeeds | warning is informational; extraction reclaims cache |
| router reboots during `start` | not enough free RAM — close LuCI sessions/other services, retry |
| panel 502 | php-fpm died (memory pressure?) → `frieren restart` |
| login fails | uses `/etc/shadow` — try the SSH/root password |
| terminal module blank | ttyd binary missing from prefix → `frieren stop && frieren start` |

## License

The Frieren panel and framework remain under the upstream
[PolyForm Noncommercial 1.0.0](../LICENSE.md). The RAM-deploy tooling in this
directory is contributed under the same license.