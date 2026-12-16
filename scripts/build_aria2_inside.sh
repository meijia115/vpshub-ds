#!/usr/bin/env bash
# Runs INSIDE a Debian 12 (bookworm) container, as root. Builds a fully static aria2c.
# usage: build_aria2_inside.sh <version> <source-tar.gz path inside container> <out path inside container>
set -euo pipefail

VERSION="$1"
SRC="$2"
OUT="$3"

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  build-essential pkg-config ca-certificates \
  libssl-dev libc-ares-dev zlib1g-dev

rm -rf /tmp/aria2-build
mkdir -p /tmp/aria2-build
tar -xzf "$SRC" -C /tmp/aria2-build
cd "/tmp/aria2-build/aria2-${VERSION}"

# ARIA2_STATIC=yes makes configure use pkg-config --static and adds -all-static.
# Optional features that would pull in more static libraries are left disabled.
export ARIA2_STATIC=yes
./configure \
  --prefix=/usr/local \
  --disable-nls \
  --with-openssl \
  --with-libcares \
  --with-libz \
  --without-sqlite3 \
  --without-libxml2 \
  --without-libexpat \
  --without-libssh2 \
  --without-libuv \
  --without-appletls \
  --without-wintls \
  --without-gnutls \
  --without-libnettle \
  --without-libgmp \
  --without-libgcrypt
make -j"$(nproc)"
strip src/aria2c || true

mkdir -p "$(dirname "$OUT")"
cp src/aria2c "$OUT"
chmod 0755 "$OUT"
file "$OUT" || true
ldd "$OUT" 2>&1 || true
echo "[aria2] built $OUT ($(stat -c%s "$OUT") bytes)"
