#!/usr/bin/env python3
"""Build the two small dynamic lists used by the VPS Hub panel.

Sources (all public, no credentials):
  * ngosang/trackerslist best + XIU2/TrackersListCollection best -> merged trackers
  * Cloudflare official ips-v4/ips-v6 + Fastly official public-ip-list -> CDN CIDRs

The output is human-readable Markdown with one exact fenced machine block.
Only files whose data actually changed are rewritten (the timestamp is ignored
when comparing), so the daily workflow does not commit a new timestamp when
nothing changed.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

TRACKER_FILE = "aria2-trackers.md"
CDN_FILE = "dae-cdn-ips.md"
TRACKER_FENCE = "vpshub-trackers"
CDN_FENCE = "vpshub-cdn-cidrs"

TRACKER_SOURCES = (
    ("ngosang/trackerslist（best）", "https://raw.githubusercontent.com/ngosang/trackerslist/master/trackers_best.txt"),
    ("XIU2/TrackersListCollection（best）", "https://raw.githubusercontent.com/XIU2/TrackersListCollection/master/best.txt"),
)
CLOUDFLARE_V4_URL = "https://www.cloudflare.com/ips-v4"
CLOUDFLARE_V6_URL = "https://www.cloudflare.com/ips-v6"
FASTLY_URL = "https://api.fastly.com/public-ip-list"

ALLOWED_TRACKER_SCHEMES = {"udp", "http", "https", "ws", "wss"}
ALLOWED_CDN_PROVIDERS = {"cloudflare", "fastly"}
MAX_TRACKER_COUNT = 500
MAX_CDN_COUNT = 2000
MAX_TRACKER_URI_LEN = 2048
MAX_DOCUMENT_BYTES = 512 << 10

# Must stay in sync with nonPublicPrefixes in internal/dynlists/dynlists.go.
# Python's is_global already rejects most of these; the explicit list also
# covers deprecated site-local / 6to4 relay space that Python still calls global.
EXTRA_BLOCKED_NETWORKS = tuple(
    ipaddress.ip_network(cidr)
    for cidr in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.0.2.0/24",
        "192.88.99.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "198.51.100.0/24",
        "203.0.113.0/24",
        "224.0.0.0/4",
        "240.0.0.0/4",
        "::/128",
        "::1/128",
        "::ffff:0:0/96",
        "100::/64",
        "2001:2::/48",
        "2001:10::/28",
        "2001:db8::/32",
        "3fff::/20",
        "fc00::/7",
        "fe80::/10",
        "fec0::/10",
        "ff00::/8",
    )
)

TIMESTAMP_LINE_RE = re.compile(r"^> 更新时间：.*$", re.MULTILINE)


def http_get(url: str, timeout: float = 30.0, attempts: int = 3) -> bytes:
    """GET a public URL with a size limit and a short retry loop."""
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "VPS-Hub-lists/1.0", "Cache-Control": "no-cache"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"HTTP {resp.status}")
                data = resp.read(MAX_DOCUMENT_BYTES + 1)
                if len(data) > MAX_DOCUMENT_BYTES:
                    raise RuntimeError(f"response exceeds {MAX_DOCUMENT_BYTES} bytes")
                return data
        except Exception as exc:  # noqa: BLE001 - retried then reported with context
            last_error = exc
            if attempt < attempts:
                time.sleep(attempt * 2)
    raise RuntimeError(f"GET {url} failed after {attempts} attempts: {last_error}")


def normalize_tracker(raw: str) -> str:
    """Validate one tracker URI; return the trimmed URI."""
    uri = raw.strip()
    if not uri:
        raise ValueError("empty tracker URI")
    if len(uri) > MAX_TRACKER_URI_LEN:
        raise ValueError(f"tracker URI longer than {MAX_TRACKER_URI_LEN} bytes")
    for ch in uri:
        if ord(ch) < 0x20 or ord(ch) == 0x7F or ch in ", \t":
            raise ValueError("tracker URI contains whitespace, comma or a control character")
    try:
        parsed = urllib.parse.urlsplit(uri)
    except ValueError as exc:
        raise ValueError(f"cannot parse tracker URI: {exc}") from exc
    if parsed.scheme.lower() not in ALLOWED_TRACKER_SCHEMES:
        raise ValueError(f"unsupported tracker scheme {parsed.scheme!r}")
    if not parsed.netloc or not parsed.hostname:
        raise ValueError("tracker URI has no host")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("tracker URI must not contain user info")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f"invalid tracker port: {exc}") from exc
    if port is not None and not 1 <= port <= 65535:
        raise ValueError(f"invalid tracker port: {port}")
    return uri


def normalize_cdn(provider: str, cidr: str) -> tuple[str, str]:
    """Validate and canonicalize one provider/CIDR pair."""
    p = provider.strip().lower()
    if p not in ALLOWED_CDN_PROVIDERS:
        raise ValueError(f"unsupported CDN provider {provider!r}")
    try:
        net = ipaddress.ip_network(cidr.strip(), strict=False)
    except ValueError as exc:
        raise ValueError(f"invalid CIDR {cidr!r}: {exc}") from exc
    min_prefix = 8 if net.version == 4 else 16
    if net.prefixlen < min_prefix:
        raise ValueError(f"CIDR prefix is too broad: {cidr}")
    if (
        not net.is_global
        or net.is_private
        or net.is_multicast
        or net.is_reserved
        or net.is_loopback
        or net.is_link_local
        or net.is_unspecified
    ):
        raise ValueError(f"CIDR is not a public unicast network: {cidr}")
    for blocked in EXTRA_BLOCKED_NETWORKS:
        if blocked.version == net.version and net.overlaps(blocked):
            raise ValueError(f"CIDR overlaps a private/reserved range: {cidr}")
    return p, str(net)


def _tracker_source_lines(text: str) -> list[str]:
    out: list[str] = []
    for line_no, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        try:
            out.append(normalize_tracker(raw))
        except ValueError as exc:
            raise ValueError(f"line {line_no}: {exc}") from exc
    return out


def merge_trackers(texts: list[str]) -> list[str]:
    """Merge tracker source texts, validate every line and dedupe/sort."""
    merged: set[str] = set()
    for text in texts:
        merged.update(_tracker_source_lines(text))
    result = sorted(merged, key=lambda s: (s.lower(), s))
    if not result:
        raise ValueError("no valid tracker entries")
    if len(result) > MAX_TRACKER_COUNT:
        raise ValueError(f"more than {MAX_TRACKER_COUNT} tracker entries")
    return result


def _cdn_sort_key(entry: tuple[str, str]):
    provider, cidr = entry
    net = ipaddress.ip_network(cidr)
    return provider, net.version, int(net.network_address), net.prefixlen


def merge_cdn(entries: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Validate, dedupe and sort CDN entries; both providers must be present."""
    normalized = {normalize_cdn(provider, cidr) for provider, cidr in entries}
    counts = {provider: 0 for provider in ALLOWED_CDN_PROVIDERS}
    for provider, _ in normalized:
        counts[provider] += 1
    for provider, count in counts.items():
        if count == 0:
            raise ValueError(f"no valid CIDRs for required provider {provider}")
    if len(normalized) > MAX_CDN_COUNT:
        raise ValueError(f"more than {MAX_CDN_COUNT} CDN entries")
    return sorted(normalized, key=_cdn_sort_key)


def fetch_trackers() -> list[str]:
    texts: list[str] = []
    for label, url in TRACKER_SOURCES:
        try:
            data = http_get(url)
            text = data.decode("utf-8-sig")
            texts.append(text)
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"tracker source failed ({label}): {exc}") from exc
    return merge_trackers(texts)


def fetch_cdn() -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    cloudflare_parts = (
        ("Cloudflare IPv4", CLOUDFLARE_V4_URL),
        ("Cloudflare IPv6", CLOUDFLARE_V6_URL),
    )
    for label, url in cloudflare_parts:
        try:
            text = http_get(url).decode("utf-8-sig")
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"CDN source failed ({label}): {exc}") from exc
        for line_no, raw in enumerate(text.splitlines(), 1):
            if not raw.strip():
                continue
            try:
                entries.append(normalize_cdn("cloudflare", raw))
            except ValueError as exc:
                raise ValueError(f"{label} line {line_no}: {exc}") from exc

    try:
        raw_json = http_get(FASTLY_URL).decode("utf-8-sig")
        payload = json.loads(raw_json)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"CDN source failed (Fastly public-ip-list): {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("Fastly public-ip-list: expected a JSON object")
    addresses = payload.get("addresses")
    ipv6_addresses = payload.get("ipv6_addresses")
    if not isinstance(addresses, list) or not isinstance(ipv6_addresses, list):
        raise ValueError("Fastly public-ip-list: missing addresses / ipv6_addresses arrays")
    for value in [*addresses, *ipv6_addresses]:
        if not isinstance(value, str):
            raise ValueError("Fastly public-ip-list: CIDR values must be strings")
        entries.append(normalize_cdn("fastly", value))
    return merge_cdn(entries)


def _utc_stamp(now: datetime | None = None) -> str:
    current = now or datetime.now(timezone.utc)
    return current.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def render_trackers(trackers: list[str], updated_at: str) -> str:
    body = "\n".join(trackers)
    return (
        "# aria2 BitTorrent Tracker 列表\n"
        "\n"
        "> 本文件由 GitHub Actions 自动生成，请勿手动修改。\n"
        "> 来源：ngosang/trackerslist（best）与 XIU2/TrackersListCollection（best），合并后去重。\n"
        f"> 更新时间：{updated_at}\n"
        f"> 条目数：{len(trackers)}\n"
        "\n"
        "下面的代码块每行是一个 tracker URI。aria2 本身不读取 Markdown；面板下载本文件后，\n"
        "会把条目写入 `aria2.conf` 的 `bt-tracker=` 选项并重启 aria2。\n"
        "\n"
        f"```{TRACKER_FENCE}\n"
        f"{body}\n"
        "```\n"
    )


def render_cdn(entries: list[tuple[str, str]], updated_at: str) -> str:
    counts = {"cloudflare": 0, "fastly": 0}
    for provider, _ in entries:
        counts[provider] = counts.get(provider, 0) + 1
    body = "\n".join(f"{provider} {cidr}" for provider, cidr in entries)
    return (
        "# dae CDN IP 段列表\n"
        "\n"
        "> 本文件由 GitHub Actions 自动生成，请勿手动修改。\n"
        "> 来源：Cloudflare 官方 ips-v4 / ips-v6、Fastly 官方 public-ip-list。\n"
        f"> 更新时间：{updated_at}\n"
        f"> 条目数：{len(entries)}（Cloudflare {counts['cloudflare']} 条，Fastly {counts['fastly']} 条）\n"
        "> Akamai 保留在面板的内置种子中，不在本文件内。\n"
        "\n"
        "下面的代码块每行是 `<provider> <CIDR>`。面板只替换 Cloudflare、Fastly 的自动条目，\n"
        "保留 Akamai 内置条目和用户手动添加的网段，然后重新编译 dae 使用的 geoip.dat。\n"
        "\n"
        f"```{CDN_FENCE}\n"
        f"{body}\n"
        "```\n"
    )


def without_timestamp(text: str) -> str:
    return TIMESTAMP_LINE_RE.sub("> 更新时间：<unchanged>", text)


def write_if_changed(path: Path, rendered: str) -> bool:
    """Write UTF-8/LF only when data changed; ignore timestamp-only differences."""
    if path.exists():
        old = path.read_text(encoding="utf-8")
        if without_timestamp(old) == without_timestamp(rendered):
            return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(rendered.encode("utf-8"))
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default="lists", help="output directory (default: lists)")
    args = parser.parse_args()
    out_dir = Path(args.out_dir)

    try:
        trackers = fetch_trackers()
        cdn = fetch_cdn()
    except Exception as exc:  # noqa: BLE001
        print(f"[lists] fetch/validation failed: {exc}", file=sys.stderr)
        return 1

    stamp = _utc_stamp()
    tracker_path = out_dir / TRACKER_FILE
    cdn_path = out_dir / CDN_FILE
    changed_trackers = write_if_changed(tracker_path, render_trackers(trackers, stamp))
    changed_cdn = write_if_changed(cdn_path, render_cdn(cdn, stamp))
    print(
        f"[lists] trackers: {len(trackers)} entries ({'updated' if changed_trackers else 'unchanged'}), "
        f"cdn: {len(cdn)} entries ({'updated' if changed_cdn else 'unchanged'})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
