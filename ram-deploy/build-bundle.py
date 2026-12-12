#!/usr/bin/env python3
"""
build-bundle.py - build the Frieren RAM-deploy bundle (frieren-stage.tar.gz)

Resolves the full dependency closure of Frieren against the official OpenWrt
package feeds, downloads the .ipk files, extracts them (in dependency order,
frieren last so its config files win) into a staging tree, applies the
path/resource tweaks needed to run from a RAM prefix, and packs the result
into a single tar.gz that `frieren start` streams onto the router.

Run this on a build machine (Linux/macOS with python3) - NOT on the router.
The router-side install needs no opkg at all, which matters on tiny-RAM
devices where opkg parsing the full feeds OOMs the kernel.

Typical usage (rebuild for the reference device):
    python3 build-bundle.py \
        --version 24.10.8 --arch mipsel_24kc --target ramips/mt76x8 \
        --installed installed.txt

Get installed.txt from the target router first:
    ssh root@192.168.1.1 'opkg list-installed' | cut -d' ' -f1 > installed.txt

Then upload the bundle (or just reuse the prebuilt one hosted at
https://github.com/0xn1k5/frieren-ram-bundle).
"""

import argparse
import gzip
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request

DEFAULT_SEEDS = [
    "nginx-ssl",            # provides virtual "nginx" (frieren dependency)
    "php8-fpm",
    "php8-mod-session",
    "php8-mod-sqlite3",
    "php8-mod-opcache",
    "coreutils-nohup",
    "usbutils",
    "ttyd",
]

FRIEREN_IPK_FALLBACK = (
    "https://raw.githubusercontent.com/xchwarze/frieren-release/master/"
    "packages/openwrt/latest/frieren_1.5.0-r1_all.ipk"
)


def fetch(url, timeout=90):
    req = urllib.request.Request(url, headers={"User-Agent": "frieren-ram-bundle-builder"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def parse_packages(text):
    pkgs = {}
    for stanza in re.split(r"\n\s*\n", text):
        fields, key = {}, None
        for line in stanza.splitlines():
            m = re.match(r"^([A-Za-z0-9]+):\s?(.*)$", line)
            if m:
                key = m.group(1)
                fields[key] = m.group(2)
            elif key and line.startswith((" ", "\t")):
                fields[key] += " " + line.strip()
        name = fields.get("Package")
        if name and name not in pkgs:
            pkgs[name] = fields
    return pkgs


def strip_ver(d):
    return re.sub(r"\s*\(.*?\)", "", d).strip()


def feed_bases(args):
    rel = "releases/{v}/packages/{a}".format(v=args.version, a=args.arch)
    tgt = "releases/{v}/targets/{t}".format(v=args.version, t=args.target)
    base = "https://downloads.openwrt.org"
    feeds = {
        "base": f"{base}/{rel}/base",
        "packages": f"{base}/{rel}/packages",
        "luci": f"{base}/{rel}/luci",
        "routing": f"{base}/{rel}/routing",
        "telephony": f"{base}/{rel}/telephony",
        "core": f"{base}/{tgt}/packages",
    }
    if args.kmods_url:
        feeds["kmods"] = args.kmods_url
    return feeds


def latest_frieren_ipk():
    api = ("https://api.github.com/repos/xchwarze/frieren-release/contents/"
           "packages/openwrt/latest")
    try:
        import json
        entries = json.loads(fetch(api, timeout=30))
        names = [e["name"] for e in entries if e["name"].startswith("frieren_")
                 and e["name"].endswith("_all.ipk")]
        if names:
            names.sort()
            return ("https://raw.githubusercontent.com/xchwarze/frieren-release/"
                    f"master/packages/openwrt/latest/{names[-1]}")
    except Exception as e:
        print(f"note: could not query latest frieren ipk ({e}); using fallback")
    return FRIEREN_IPK_FALLBACK


def extract_ipk(path):
    with open(path, "rb") as f:
        data = f.read()
    members = {}
    if data[:8] == b"!<arch>\n":
        off = 8
        while off + 60 <= len(data):
            hdr = data[off:off + 60]
            if len(hdr) < 60:
                break
            name = hdr[0:16].decode().strip()
            size = int(hdr[48:58].decode().strip())
            members[name] = data[off + 60:off + 60 + size]
            off += 60 + size + (size % 2)
    elif data[:2] == b"\x1f\x8b":
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            for m in t.getmembers():
                members[os.path.basename(m.name)] = t.extractfile(m).read()
    else:
        raise RuntimeError(f"unknown ipk format: {path}")
    dataname = next((k for k in members if k.startswith("data.tar")), None)
    if dataname is None:
        raise RuntimeError(f"no data.tar in {path}: {list(members)}")
    body = members[dataname]
    if dataname.endswith(".gz"):
        return tarfile.open(fileobj=io.BytesIO(body), mode="r:gz")
    if dataname.endswith(".xz"):
        import lzma
        return tarfile.open(fileobj=io.BytesIO(lzma.decompress(body)), mode="r:")
    raise RuntimeError(f"unknown data compression: {dataname}")


def extract_into(tf, stage):
    try:
        tf.extractall(stage, filter="data")
    except TypeError:
        tf.extractall(stage)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", default="24.10.8", help="OpenWrt release version")
    ap.add_argument("--arch", default="mipsel_24kc", help="package architecture")
    ap.add_argument("--target", default="ramips/mt76x8", help="target (e.g. ramips/mt76x8)")
    ap.add_argument("--kmods-url", default=None,
                    help="kmods Packages.gz feed URL (optional; needed only if a "
                         "seed pulls in a kernel module)")
    ap.add_argument("--installed", required=True,
                    help="file with one already-installed package name per line "
                         "(from: opkg list-installed | cut -d' ' -f1)")
    ap.add_argument("--seeds", nargs="+", default=DEFAULT_SEEDS,
                    help="frieren dependency seed packages")
    ap.add_argument("--prefix", default="/tmp/frieren",
                    help="RAM prefix path on the router")
    ap.add_argument("--workdir", default="./bundle-build", help="build directory")
    ap.add_argument("--output", default=None, help="output tarball path")
    ap.add_argument("--frieren-ipk", default=None,
                    help="local path or URL of frieren_*.ipk (default: query latest)")
    ap.add_argument("--max-children", type=int, default=2)
    ap.add_argument("--start-servers", type=int, default=1)
    ap.add_argument("--enable-opcache", action="store_true",
                    help="keep opcache enabled (default: DISABLED - its 128MB "
                         "default shm allocation happens before the ini's "
                         "memory_consumption line is parsed and fatals on "
                         "small-RAM devices)")
    args = ap.parse_args()

    work = os.path.abspath(args.workdir)
    stage = os.path.join(work, "stage")
    ipks = os.path.join(work, "ipks")
    for d in (stage, ipks):
        os.makedirs(d, exist_ok=True)
    out = args.output or os.path.join(work, "frieren-stage.tar.gz")
    prefix = args.prefix.rstrip("/")

    installed = set()
    with open(args.installed) as f:
        for line in f:
            n = line.strip()
            if n and re.match(r"^[A-Za-z0-9][A-Za-z0-9+._-]*$", n):
                installed.add(n)
    print(f"installed packages on target: {len(installed)}")

    allpkgs, provides = {}, {}
    for fname, base in feed_bases(args).items():
        try:
            text = gzip.decompress(fetch(base + "/Packages.gz")).decode("utf-8", "replace")
        except Exception as e:
            print(f"warn: feed {fname} unavailable: {e}")
            continue
        for name, fields in parse_packages(text).items():
            fields["_feedbase"] = base
            if name in allpkgs:
                continue
            allpkgs[name] = fields
            for p in fields.get("Provides", "").split(","):
                p = strip_ver(p)
                if p:
                    provides.setdefault(p, name)
        print(f"feed {fname}: ok")

    def resolve(name):
        return name if name in allpkgs else provides.get(name)

    order, seen = [], set()

    def visit(name, stack):
        real = resolve(name)
        if real is None:
            print(f"  !! unresolvable dep: {name}")
            return
        if real in seen or real in installed or real in stack:
            return
        stack2 = stack | {real}
        for d in allpkgs[real].get("Depends", "").split(","):
            d = strip_ver(d)
            if d:
                visit(d.split("|")[0].strip(), stack2)
        seen.add(real)
        order.append(real)

    for s in args.seeds:
        visit(s, frozenset())

    todo, total = [], 0
    print(f"\nresolution ({len(order)} packages):")
    for name in order:
        f = allpkgs[name]
        fn = f.get("Filename", "").lstrip("./")
        sz = int(f.get("Size", 0))
        total += sz
        print(f"  {name} {f.get('Version', '?')} {sz / 1e6:.2f}MB")
        todo.append((name, f["_feedbase"] + "/" + fn, fn))

    frieren_src = args.frieren_ipk or latest_frieren_ipk()
    frieren_local = os.path.join(ipks, "frieren_local.ipk")
    if args.frieren_ipk and args.frieren_ipk.startswith(("http://", "https://")):
        frieren_src = args.frieren_ipk
        print(f"\ndownloading frieren ipk: {frieren_src}")
        with open(frieren_local, "wb") as f:
            f.write(fetch(frieren_src))
    elif args.frieren_ipk:
        shutil.copy(args.frieren_ipk, frieren_local)
    else:
        print(f"\ndownloading frieren ipk: {frieren_src}")
        with open(frieren_local, "wb") as f:
            f.write(fetch(frieren_src))

    print(f"approx installed size: {total / 1e6:.2f} MB (+frieren)")

    for name, url, fn in todo:
        dest = os.path.join(ipks, fn)
        if not os.path.exists(dest):
            print("downloading", fn)
            with open(dest, "wb") as f:
                f.write(fetch(url))

    print("\nextracting (deps first, frieren last)...")
    for name, url, fn in todo:
        with extract_ipk(os.path.join(ipks, fn)) as tf:
            extract_into(tf, stage)
        print(f"  extracted {name}")
    with extract_ipk(frieren_local) as tf:
        extract_into(tf, stage)
    print("  extracted frieren (wins config conflicts)")

    print("\napplying tweaks...")

    def rw(rel, fn):
        p = os.path.join(stage, rel)
        if not os.path.exists(p):
            print(f"  missing {rel} - skipped")
            return
        with open(p) as f:
            c = f.read()
        c2 = fn(c)
        if c2 != c:
            with open(p, "w") as f:
                f.write(c2)
            print(f"  tweaked {rel}")

    rw("etc/php8-fpm.conf", lambda c: c.replace("/etc/php8-fpm.d", prefix + "/etc/php8-fpm.d"))
    rw("etc/php.ini", lambda c: c.replace(
        'extension_dir = "/usr/lib/php8"', f'extension_dir = "{prefix}/usr/lib/php8"'))
    if not args.enable_opcache:
        rw("etc/php.ini", lambda c: c.replace(
            "\nzend_extension=opcache.so", "\n;zend_extension=opcache.so (disabled: 128MB default shm)")
           .replace("\nzend_extension = opcache.so", "\n;zend_extension = opcache.so (disabled: 128MB default shm)"))
        off = os.path.join(stage, "etc/php8/20_opcache.ini")
        if os.path.exists(off):
            os.rename(off, off + ".off")
            print("  disabled etc/php8/20_opcache.ini")

    def pool(c):
        c = re.sub(r"pm\.max_children\s*=\s*\d+", f"pm.max_children = {args.max_children}", c)
        c = re.sub(r"pm\.start_servers\s*=\s*\d+", f"pm.start_servers = {args.start_servers}", c)
        c = re.sub(r"pm\.min_spare_servers\s*=\s*\d+", "pm.min_spare_servers = 1", c)
        c = re.sub(r"pm\.max_spare_servers\s*=\s*\d+", "pm.max_spare_servers = 1", c)
        return c.replace("env[LD_LIBRARY_PATH] = /lib:/usr/lib",
                         f"env[LD_LIBRARY_PATH] = {prefix}/usr/lib:{prefix}/lib:/lib:/usr/lib")
    rw("etc/php8-fpm.d/www.conf", pool)
    rw("etc/nginx/conf.d/frieren.conf",
       lambda c: c.replace("include fastcgi_params;", f"include {prefix}/etc/nginx/fastcgi_params;"))

    nginx_etc = os.path.join(stage, "etc/nginx")
    if os.path.isdir(nginx_etc) and not os.path.exists(os.path.join(nginx_etc, "fastcgi_params")):
        with open(os.path.join(nginx_etc, "fastcgi_params"), "w") as f:
            f.write(
                "fastcgi_param QUERY_STRING $query_string;\n"
                "fastcgi_param REQUEST_METHOD $request_method;\n"
                "fastcgi_param CONTENT_TYPE $content_type;\n"
                "fastcgi_param CONTENT_LENGTH $content_length;\n"
                "fastcgi_param SCRIPT_NAME $fastcgi_script_name;\n"
                "fastcgi_param REQUEST_URI $request_uri;\n"
                "fastcgi_param DOCUMENT_URI $document_uri;\n"
                "fastcgi_param DOCUMENT_ROOT $document_root;\n"
                "fastcgi_param SERVER_PROTOCOL $server_protocol;\n"
                "fastcgi_param GATEWAY_INTERFACE CGI/1.1;\n"
                "fastcgi_param SERVER_SOFTWARE nginx;\n"
                "fastcgi_param REMOTE_ADDR $remote_addr;\n"
                "fastcgi_param REMOTE_PORT $remote_port;\n"
                "fastcgi_param SERVER_ADDR $server_addr;\n"
                "fastcgi_param SERVER_PORT $server_port;\n"
                "fastcgi_param SERVER_NAME $server_name;\n"
                "fastcgi_param REDIRECT_STATUS 200;\n")
        print("  wrote minimal fastcgi_params")

    with open(os.path.join(nginx_etc, "nginx.conf"), "w") as f:
        f.write(f"""worker_processes 1;
user root;
error_log /tmp/nginx-error.log crit;
pid /var/run/nginx.pid;
events {{ worker_connections 256; }}
http {{
    include {prefix}/etc/nginx/mime.types;
    default_type application/octet-stream;
    access_log off;
    sendfile on;
    keepalive_timeout 65;
    client_max_body_size 2M;
    client_body_temp_path /tmp/nginx-tmp/client_body;
    fastcgi_temp_path /tmp/nginx-tmp/fastcgi;
    proxy_temp_path /tmp/nginx-tmp/proxy;
    uwsgi_temp_path /tmp/nginx-tmp/uwsgi;
    scgi_temp_path /tmp/nginx-tmp/scgi;
    include {prefix}/etc/nginx/conf.d/*.conf;
}}
""")
    print("  wrote nginx.conf")

    subprocess.run(["tar", "-czf", out, "-C", stage, "."], check=True)
    print(f"\nbundle written: {out} ({os.path.getsize(out)} bytes)")
    print("deploy: scp it to the router as /tmp/frieren-stage.tar.gz (offline mode),")
    print("        or host it and point BUNDLE_URL* in the frieren script at it.")


if __name__ == "__main__":
    main()