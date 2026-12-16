#!/usr/bin/env python3
"""Resolve versions, download upstream artifacts and build a plan for the vpshub-ds registry.

This script does NOT build aria2 (the workflow does that separately) and does NOT sign anything.
It writes assets into --out and a machine-readable plan to --plan.
Only Python's standard library is used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

API = "https://api.github.com"
USER_AGENT = "vpshub-ds-registry/1.0 (+https://github.com/meijia115/vpshub-ds)"
SNAPSHOT_TAG = "registry-v1"
PHP_MINOR = "8.3"
PHP_API = (
    "https://staticphp.sh/fetch.php?combination=common&version="
    + PHP_MINOR
    + "&os=linux&arch={arch}&sapi=fpm&format=json"
)

# Same exclusion / selection rules as the panel's original sync workflow
# (.github/workflows/sync-deps.yml). Keep the two in sync when changing them.
EXCLUDE_RE = re.compile(
    r"(?i)(android|musl|freebsd|darwin|windows|openbsd|netbsd|mips|riscv|s390x|ppc64|386|armv5|armv6|armv7|"
    r"\.pem$|\.sig$|\.sbom|\.json$|\.jsonl$|\.asc$|\.txt$|\.sha256$|\.sha256sum$|\.sha512$|\.md5$|\.dgst$|"
    r"\.deb$|\.rpm$|\.apk$|\.pkg\.tar\.zst$|\.minisig$|avx|v3|lite|desktop)"
)
ARCH_RES = {
    "amd64": re.compile(r"(?i)linux[-_.]?(amd64|x86_64|64)(\.|$)"),
    "arm64": re.compile(r"(?i)linux[-_.]?(arm64|aarch64)([-_.]v8a)?(\.|$)"),
}
CADDY_RE = {
    "amd64": re.compile(r"(?i)_linux_amd64\.tar\.gz$"),
    "arm64": re.compile(r"(?i)_linux_arm64\.tar\.gz$"),
}

# Order matters only for the generated manifest (same order as the panel catalog, aria2 last).
GITHUB_PACKAGES = [
    # slug, display name, repo, pinned tag or None (= latest), upgrade allowed
    dict(slug="xray", display_name="Xray-core", repo="XTLS/Xray-core", pinned=None, upgrade=True),
    dict(slug="caddy", display_name="Caddy Web Server", repo="caddyserver/caddy", pinned=None, upgrade=False),
    dict(slug="acme", display_name="acme.sh", repo="acmesh-official/acme.sh", pinned=None, upgrade=True),
    dict(slug="hysteria", display_name="Hysteria 2", repo="HyNetworks/hysteria", pinned=None, upgrade=True),
    dict(slug="dae", display_name="dae", repo="daeuniverse/dae", pinned="v1.1.0", upgrade=False),
    dict(slug="teldrive", display_name="Teldrive 2.0", repo="tgdrive/teldrive", pinned="2.0.17", upgrade=False),
    dict(slug="rclone", display_name="Rclone (Teldrive fork)", repo="tgdrive/rclone", pinned="v1.76.1", upgrade=False),
    dict(slug="openlist", display_name="OpenList", repo="OpenListTeam/OpenList", pinned=None, upgrade=False),
]


def log(msg: str) -> None:
    print(f"[collect] {msg}", flush=True)


def http_open(req: urllib.request.Request, timeout: int = 180, retries: int = 3):
    last = None
    for attempt in range(1, retries + 1):
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last = exc
            if isinstance(exc, urllib.error.HTTPError) and exc.code < 500 and exc.code != 429:
                raise
            log(f"request failed (attempt {attempt}/{retries}): {exc}")
            if attempt < retries:
                time.sleep(2 * attempt)
    raise last


def api_get(path: str, token: str | None, allow_404: bool = False):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(API + path, headers=headers)
    try:
        with http_open(req, timeout=60) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        if allow_404 and exc.code == 404:
            return None
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        raise RuntimeError(f"GitHub API {path} -> HTTP {exc.code} {body}") from exc


def get_release(repo: str, tag: str | None, token: str | None):
    """Fetch a release by pinned tag (trying v-prefix variants) or the latest release."""
    if not tag:
        rel = api_get(f"/repos/{repo}/releases/latest", token)
        # HyNetworks/hysteria tags app releases as app/vX.Y.Z; old/other releases are ignored.
        if repo == "HyNetworks/hysteria" and not str(rel.get("tag_name", "")).startswith("app/"):
            rels = api_get(f"/repos/{repo}/releases?per_page=20", token)
            for item in rels or []:
                if not item.get("prerelease") and str(item.get("tag_name", "")).startswith("app/"):
                    return item
        return rel
    candidates = [tag]
    if tag.startswith("v"):
        candidates.append(tag[1:])
    else:
        candidates.append("v" + tag)
    last = None
    for cand in candidates:
        try:
            return api_get(
                f"/repos/{repo}/releases/tags/{urllib.parse.quote(cand, safe='')}", token
            )
        except RuntimeError as exc:
            last = exc
    raise last


def choose_asset(slug: str, assets: list[dict], arch: str) -> dict:
    pat = CADDY_RE[arch] if slug == "caddy" else ARCH_RES[arch]
    matches = [
        a for a in assets
        if a.get("name")
        and not EXCLUDE_RE.search(a["name"])
        and pat.search(a["name"])
    ]
    if not matches:
        raise RuntimeError(f"no linux/{arch} asset found for {slug}")
    matches.sort(key=lambda a: len(a["name"]))
    return matches[0]


def archive_ext(name: str) -> str:
    lower = name.lower()
    for ext in (".tar.gz", ".tgz", ".tar.xz", ".tar.bz2", ".zip"):
        if lower.endswith(ext):
            return name[-len(ext):]
    return ""


def version_for_filename(tag: str) -> str:
    # hysteria tag is app/v2.14.1; use v2.14.1 in file names.
    return tag.split("/")[-1]


def out_name(slug: str, tag: str, arch: str, upstream_name: str) -> str:
    v = version_for_filename(tag)
    if slug == "xray":
        return f"xray-{v}-linux-{arch}.zip"
    if slug == "caddy":
        return f"caddy-{v}-linux-{arch}.tar.gz"
    if slug == "hysteria":
        return f"hysteria-{v}-linux-{arch}"
    if slug == "openlist":
        return f"openlist-{v}-linux-{arch}.tar.gz"
    if slug == "dae":
        return f"dae-{v}-linux-{arch}.zip"
    if slug == "teldrive":
        return f"teldrive-{v}-linux-{arch}.tar.gz"
    if slug == "rclone":
        return f"rclone-{v}-linux-{arch}.zip"
    raise ValueError(f"no output naming rule for {slug}")


def download(url: str, dest: str, token: str | None = None) -> tuple[str, int]:
    """Download url to dest (via .part then rename); return (sha256 hex, size)."""
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    headers = {"User-Agent": USER_AGENT}
    # Do not send the GitHub API token to non-GitHub hosts.
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
        headers["Accept"] = "application/octet-stream"
    part = dest + ".part"
    if os.path.exists(part):
        os.remove(part)
    req = urllib.request.Request(url, headers=headers)
    h = hashlib.sha256()
    size = 0
    with http_open(req, timeout=300) as resp, open(part, "wb") as f:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            size += len(chunk)
    os.replace(part, dest)
    return h.hexdigest(), size


def collect_github(pkg: dict, arch_list, token: str | None, out_dir: str) -> dict:
    slug, repo, pinned = pkg["slug"], pkg["repo"], pkg["pinned"]
    rel = get_release(repo, pinned, token)
    tag = rel["tag_name"]
    log(f"{slug}: {repo} -> {tag}")

    assets_summary: dict = {}
    if slug == "acme":
        filename = f"acme.sh-{tag}.tar.gz"
        url = f"https://github.com/{repo}/archive/refs/tags/{urllib.parse.quote(tag)}.tar.gz"
        sha, size = download(url, os.path.join(out_dir, filename))
        log(f"  acme.sh source tarball {filename} ({size} bytes) sha256={sha[:12]}...")
        assets_summary["noarch"] = {"filename": filename, "sha256": sha, "size": size}
    else:
        for arch in arch_list:
            asset = choose_asset(slug, rel.get("assets") or [], arch)
            filename = out_name(slug, tag, arch, asset["name"])
            dest = os.path.join(out_dir, filename)
            sha, size = download(asset["browser_download_url"], dest, token)
            digest = asset.get("digest") or ""
            if digest.startswith("sha256:"):
                expected = digest.split(":", 1)[1].lower()
                if expected != sha:
                    raise RuntimeError(f"{slug} {arch}: upstream digest mismatch (expected {expected}, got {sha})")
            log(f"  {arch}: {asset['name']} -> {filename} ({size} bytes) sha256={sha[:12]}...")
            assets_summary[arch] = {"filename": filename, "sha256": sha, "size": size}

    return {
        "slug": slug,
        "display_name": pkg["display_name"],
        "repo": repo,
        "version": tag,
        "policy": "pinned" if pinned else "latest",
        "upgrade": bool(pkg["upgrade"]),
        "assets": assets_summary,
    }


def collect_php(arch_list, out_dir: str) -> dict:
    infos = {}
    for arch in arch_list:
        api_arch = "x86_64" if arch == "amd64" else "aarch64"
        url = PHP_API.format(arch=api_arch)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        with http_open(req, timeout=120) as resp:
            info = json.load(resp)
        for key in ("version", "file", "url", "sha256"):
            if not info.get(key):
                raise RuntimeError(f"php83 {arch}: staticphp.sh response missing {key}: {info}")
        infos[arch] = info
    versions = {infos[a]["version"] for a in arch_list}
    if len(versions) != 1:
        raise RuntimeError(f"php83: different versions returned for arches: {versions}")
    version = next(iter(versions))
    assets_summary = {}
    for arch in arch_list:
        info = infos[arch]
        filename = info["file"]
        if not re.fullmatch(r"[A-Za-z0-9._+-]+", filename):
            raise RuntimeError(f"php83: unsafe filename from staticphp.sh: {filename!r}")
        sha, size = download(info["url"], os.path.join(out_dir, filename))
        expected = str(info["sha256"]).lower().strip()
        if sha != expected:
            raise RuntimeError(f"php83 {arch}: sha256 mismatch (expected {expected}, got {sha})")
        log(f"  php83 {arch}: {filename} ({size} bytes) sha256={sha[:12]}...")
        assets_summary[arch] = {"filename": filename, "sha256": sha, "size": size}
    log(f"php83: staticphp.sh common/fpm -> {version}")
    return {
        "slug": "php83",
        "display_name": "PHP 8.3 FPM",
        "repo": "staticphp.sh",
        "version": version,
        "policy": "latest",
        "upgrade": False,
        "assets": assets_summary,
    }


def collect_aria2_plan(token: str | None) -> tuple[dict, dict]:
    rel = api_get("/repos/aria2/aria2/releases/latest", token)
    tag = rel["tag_name"]
    version = tag[len("release-"):] if tag.startswith("release-") else tag.lstrip("v")
    filename_tpl = "aria2-{version}-linux-{arch}-static"
    assets = {
        arch: {"filename": filename_tpl.format(version=version, arch=arch)}
        for arch in ("amd64", "arm64")
    }
    pkg = {
        "slug": "aria2",
        "display_name": "Aria2",
        "repo": "aria2/aria2",
        "version": version,
        "policy": "latest",
        "upgrade": False,
        "assets": assets,
    }
    src = {
        "version": version,
        "tag": tag,
        "archive_url": f"https://github.com/aria2/aria2/releases/download/{tag}/aria2-{version}.tar.gz",
        "archive_name": f"aria2-{version}.tar.gz",
    }
    return pkg, src


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="dist")
    ap.add_argument("--plan", default="dist/plan.json")
    ap.add_argument("--arches", default="amd64,arm64")
    args = ap.parse_args()
    out_dir = os.path.abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)
    arches = [a.strip() for a in args.arches.split(",") if a.strip()]
    if set(arches) != {"amd64", "arm64"}:
        raise SystemExit("this registry currently requires both amd64 and arm64")
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    packages = []
    for pkg in GITHUB_PACKAGES:
        packages.append(collect_github(pkg, arches, token, out_dir))
    packages.append(collect_php(arches, out_dir))
    aria2_pkg, aria2_src = collect_aria2_plan(token)
    packages.append(aria2_pkg)

    plan = {
        "snapshot_tag": SNAPSHOT_TAG,
        "generated_at": now,
        "packages": packages,
        "aria2_source": aria2_src,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.plan)), exist_ok=True)
    with open(args.plan, "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=2)
        f.write("\n")
    log(f"plan written: {args.plan}")
    log("collected " + ", ".join(p["slug"] for p in packages))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - CLI should print a clear failure
        print(f"[collect] ERROR: {exc}", file=sys.stderr)
        raise
