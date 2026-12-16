#!/usr/bin/env bash
# Build a fully static aria2c natively inside a Debian 12 (bookworm) container.
# Run this on a runner whose CPU matches the requested architecture (x64 runner for amd64,
# arm64 runner for arm64) - no QEMU emulation is used.
# usage: build_aria2.sh <version> <archive-url> <dist dir> <amd64|arm64>
set -euo pipefail

VERSION="$1"
URL="$2"
DIST="$3"
ARCH="$4"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
mkdir -p "$DIST"
DIST_ABS="$(cd "$DIST" && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

HOST_ARCH="$(uname -m)"
case "$HOST_ARCH" in
  x86_64|amd64) HOST_ARCH_NORM="amd64" ;;
  aarch64|arm64) HOST_ARCH_NORM="arm64" ;;
  *) HOST_ARCH_NORM="$HOST_ARCH" ;;
esac
if [ "$HOST_ARCH_NORM" != "$ARCH" ]; then
  echo "[aria2] runner architecture $HOST_ARCH does not match requested $ARCH" >&2
  exit 1
fi

echo "[aria2] downloading aria2 $VERSION source"
curl -fsSL --retry 4 --retry-delay 3 "$URL" -o "$TMP/aria2-src.tar.gz"
ls -lh "$TMP/aria2-src.tar.gz"

OUT_NAME="aria2-${VERSION}-linux-${ARCH}-static"
echo "[aria2] building $OUT_NAME natively on $HOST_ARCH in debian:bookworm"
docker run --rm \
  -v "$ROOT:/work:ro" \
  -v "$TMP:/src:ro" \
  -v "$DIST_ABS:/out" \
  -w /work \
  debian:bookworm \
  bash /work/scripts/build_aria2_inside.sh "$VERSION" /src/aria2-src.tar.gz "/out/$OUT_NAME"
test -s "$DIST_ABS/$OUT_NAME"
echo "[aria2] output: $(stat -c%s "$DIST_ABS/$OUT_NAME") bytes"
