#!/usr/bin/env python3
"""Finalize the registry manifest: add sha256/size for every planned asset (including aria2),
write dist/deps-manifest.json. Signing is done afterwards by sign_manifest.mjs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")


def sha256_file(path: str) -> tuple[str, int]:
    h = hashlib.sha256()
    size = 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="dist")
    ap.add_argument("--plan", default=".work/plan.json")
    ap.add_argument("--sequence", type=int, default=0)
    args = ap.parse_args()
    out_dir = os.path.abspath(args.out)
    with open(args.plan, "r", encoding="utf-8") as f:
        plan = json.load(f)

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sequence = args.sequence or int(os.environ.get("REGISTRY_SEQUENCE", "0") or 0) or int(time.time())
    seen_files: set[str] = set()
    packages = []
    for p in plan["packages"]:
        assets = {}
        for arch, asset in p["assets"].items():
            filename = asset["filename"]
            if not SAFE_NAME.match(filename):
                raise SystemExit(f"unsafe asset filename: {filename!r} for {p['slug']} {arch}")
            if filename in seen_files:
                raise SystemExit(f"duplicate asset filename: {filename}")
            seen_files.add(filename)
            path = os.path.join(out_dir, filename)
            if not os.path.isfile(path) or os.path.getsize(path) == 0:
                raise SystemExit(f"missing or empty asset: {path} (slug={p['slug']} arch={arch})")
            sha, size = sha256_file(path)
            # If the collector recorded a sha, it must still match the file (nothing changed after verification).
            recorded = asset.get("sha256")
            if recorded and recorded.lower() != sha:
                raise SystemExit(f"asset changed after collection: {filename}")
            assets[arch] = {"filename": filename, "sha256": sha, "size": size}
        packages.append({
            "slug": p["slug"],
            "display_name": p.get("display_name", p["slug"]),
            "repo": p.get("repo", ""),
            "version": p["version"],
            "policy": p.get("policy", "latest"),
            "upgrade": bool(p.get("upgrade", False)),
            "synced_at": plan.get("generated_at") or now,
            "assets": assets,
        })

    manifest = {
        "schema_version": 1,
        "snapshot_tag": plan.get("snapshot_tag", "registry-v1"),
        "sequence": int(sequence),
        "issued_at": now,
        "synced_at": plan.get("generated_at") or now,
        "packages": packages,
    }
    manifest_path = os.path.join(out_dir, "deps-manifest.json")
    with open(manifest_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
        f.write("\n")
    total = sum(a["size"] for p in packages for a in p["assets"].values())
    print(f"[finalize] {len(packages)} packages, {len(seen_files)} assets, {total} bytes ({total / 1048576:.1f} MiB)")
    print(f"[finalize] sequence={sequence} -> {manifest_path}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"[finalize] ERROR: {exc}", file=sys.stderr)
        raise
