#!/usr/bin/env python3
"""Resolve the latest aria2 release and print GITHUB_OUTPUT lines (version, archive_url)."""
import json
import os
import urllib.request

token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
headers = {"User-Agent": "vpshub-ds-registry/1.0", "Accept": "application/vnd.github+json"}
if token:
    headers["Authorization"] = f"Bearer {token}"
req = urllib.request.Request("https://api.github.com/repos/aria2/aria2/releases/latest", headers=headers)
with urllib.request.urlopen(req, timeout=60) as resp:
    rel = json.load(resp)
tag = rel["tag_name"]
version = tag[len("release-"):] if tag.startswith("release-") else tag.lstrip("v")
print(f"version={version}")
print(f"tag={tag}")
print(f"archive_url=https://github.com/aria2/aria2/releases/download/{tag}/aria2-{version}.tar.gz")
