#!/usr/bin/env bash
# Host orchestrator (runs on an ubuntu-latest GitHub runner, needs Docker).
# Builds aria2 1.37.0 fully static for amd64 and arm64 inside Debian 12 containers.
# usage: build_aria2.sh <version> <archive-url> <dist dir>
set -euo pipefail

VERSION="$1"
URL="$2"
DIST="$3"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
mkdir -p "$DIST"
DIST_ABS="$(cd "$DIST" && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

curl -fsSL --retry 4 --retry-delay 3 "$URL" -o "$TMP/aria2-src.tar.gz"
ls -lh "$TMP/aria2-src.tar.gz"

for pair in "amd64 linux/amd64" "arm64 linux/arm64"; do
  set -- $pair
  ARCH="$1"; PLATFORM="$2"
  OUT_NAME="aria2-${VERSION}-linux-${ARCH}-static"
  echo "[aria2] building ${ARCH} (${PLATFORM}) in debian:bookworm via Docker"
  docker run --rm --platform "$PLATFORM" \
    -v "$ROOT:/work:ro" \
    -v "$TMP:/src:ro" \
    -v "$DIST_ABS:/out" \
    -w /work \
    debian:bookworm \
    bash /work/scripts/build_aria2_inside.sh "$VERSION" /src/aria2-src.tar.gz "/out/$OUT_NAME"
  test -s "$DIST_ABS/$OUT_NAME"
  echo "[aria2] ${ARCH} output: $(stat -c%s "$DIST_ABS/$OUT_NAME") bytes"
done

echo "[aria2] done"
ls -lh "$DIST_ABS"/aria2-*-static
