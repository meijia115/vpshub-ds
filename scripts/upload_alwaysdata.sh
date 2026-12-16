#!/usr/bin/env bash
# Upload the registry to alwaysdata (the primary runtime source) over explicit FTP + TLS.
# Credentials come from environment variables (GitHub Actions Secrets); never hardcode them.
# Required: ALWAYSDATA_FTP_USER, ALWAYSDATA_FTP_PASSWORD
# Optional: ALWAYSDATA_FTP_HOST (ftp-guitu.alwaysdata.net), ALWAYSDATA_FTP_PORT (21),
#           ALWAYSDATA_REMOTE_DIR (www = /home/guitu/www, the site document root), PUBLIC_BASE_URL (https://guitu.alwaysdata.net)
# usage: upload_alwaysdata.sh <dist dir>
set -euo pipefail

DIST="${1:?dist dir required}"
: "${ALWAYSDATA_FTP_USER:?ALWAYSDATA_FTP_USER secret is not configured}"
: "${ALWAYSDATA_FTP_PASSWORD:?ALWAYSDATA_FTP_PASSWORD secret is not configured}"
FTP_HOST="${ALWAYSDATA_FTP_HOST:-ftp-guitu.alwaysdata.net}"
FTP_PORT="${ALWAYSDATA_FTP_PORT:-21}"
REMOTE_DIR="${ALWAYSDATA_REMOTE_DIR:-www}"
PUBLIC_BASE_URL="${PUBLIC_BASE_URL:-https://guitu.alwaysdata.net}"

cd "$DIST"
if [ ! -f deps-manifest.json ] || [ ! -f deps-manifest.sig ]; then
  echo "[upload] deps-manifest.json / deps-manifest.sig missing in $DIST" >&2
  exit 1
fi

# put assets first, then the manifest and its signature last. A client that sees the new
# manifest can therefore be sure that the files it references are already present.
ASSET_FILES=()
for f in *; do
  case "$f" in
    deps-manifest.json|deps-manifest.sig|SHA256SUMS|plan.json) continue ;;
    *.part) continue ;;
    *) ASSET_FILES+=("$f") ;;
  esac
done

CMD="$(mktemp)"
trap 'rm -f "$CMD"' EXIT
{
  echo "set ssl:verify-certificate yes"
  echo "set ssl:check-hostname yes"
  echo "set ftp:ssl-force true"
  echo "set ftp:ssl-protect-data true"
  echo "set ftp:ssl-protect-list true"
  echo "set ftp:passive-mode true"
  echo "set net:max-retries 3"
  echo "set net:timeout 30"
  echo "set net:reconnect-interval-base 2"
  echo "open -u '${ALWAYSDATA_FTP_USER}' --env-password -p ${FTP_PORT} ftp://${FTP_HOST}"
  echo "cd '${REMOTE_DIR}'"
  for f in "${ASSET_FILES[@]}"; do
    echo "put -O . '${f}'"
  done
  echo "put -O . 'deps-manifest.json'"
  echo "put -O . 'deps-manifest.sig'"
  [ -f SHA256SUMS ] && echo "put -O . 'SHA256SUMS'"
  echo "bye"
} > "$CMD"

echo "[upload] uploading ${#ASSET_FILES[@]} assets + manifest to ${FTP_HOST}:${FTP_PORT} dir '${REMOTE_DIR}' via FTPS (STARTTLS)"
LFTP_PASSWORD="$ALWAYSDATA_FTP_PASSWORD" lftp -f "$CMD"

echo "[upload] verifying primary URL ${PUBLIC_BASE_URL}/deps-manifest.json"
for attempt in 1 2 3 4 5; do
  if curl -fsS --max-time 45 -H 'Cache-Control: no-cache' "${PUBLIC_BASE_URL}/deps-manifest.json?verify=$(date +%s)" -o /tmp/remote-deps-manifest.json; then
    break
  fi
  echo "[upload] manifest not reachable yet (attempt $attempt); retrying..."
  sleep 4
done
cmp deps-manifest.json /tmp/remote-deps-manifest.json
echo "[upload] primary manifest matches local file"
