#!/usr/bin/env bash
# Upload the generated dynamic lists to alwaysdata (the primary runtime source).
# Credentials come from GitHub Actions Secrets; never hardcode them.
# Required: ALWAYSDATA_FTP_USER, ALWAYSDATA_FTP_PASSWORD
# Optional: ALWAYSDATA_FTP_HOST, ALWAYSDATA_FTP_PORT, ALWAYSDATA_REMOTE_DIR,
#           PUBLIC_BASE_URL (same meanings/defaults as upload_alwaysdata.sh)
# usage: upload_lists.sh <lists dir>
set -euo pipefail

LISTS_DIR="${1:?lists dir required}"
: "${ALWAYSDATA_FTP_USER:?ALWAYSDATA_FTP_USER secret is not configured}"
: "${ALWAYSDATA_FTP_PASSWORD:?ALWAYSDATA_FTP_PASSWORD secret is not configured}"
FTP_HOST="${ALWAYSDATA_FTP_HOST:-ftp-guitu.alwaysdata.net}"
FTP_PORT="${ALWAYSDATA_FTP_PORT:-21}"
REMOTE_DIR="${ALWAYSDATA_REMOTE_DIR:-www}"
PUBLIC_BASE_URL="${PUBLIC_BASE_URL:-https://guitu.alwaysdata.net}"

cd "$LISTS_DIR"
for f in aria2-trackers.md dae-cdn-ips.md; do
  if [ ! -s "$f" ]; then
    echo "[upload-lists] $f missing or empty in $LISTS_DIR" >&2
    exit 1
  fi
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
  echo "set cmd:fail-exit yes"
  echo "open -u '${ALWAYSDATA_FTP_USER}' --env-password -p ${FTP_PORT} ftp://${FTP_HOST}"
  echo "cd '${REMOTE_DIR}'"
  echo "mkdir -p lists"
  echo "cd lists"
  echo "put -O . 'aria2-trackers.md'"
  echo "put -O . 'dae-cdn-ips.md'"
  echo "bye"
} > "$CMD"

echo "[upload-lists] uploading two Markdown files to ${FTP_HOST}:${FTP_PORT} dir '${REMOTE_DIR}/lists' via FTPS (STARTTLS)"
LFTP_PASSWORD="$ALWAYSDATA_FTP_PASSWORD" lftp -f "$CMD"

for f in aria2-trackers.md dae-cdn-ips.md; do
  echo "[upload-lists] verifying primary URL ${PUBLIC_BASE_URL}/lists/${f}"
  rm -f "/tmp/vpshub-list-${f}"
  fetched=0
  for attempt in 1 2 3 4 5; do
    if curl -fsS --max-time 45 -H 'Cache-Control: no-cache' \
      "${PUBLIC_BASE_URL}/lists/${f}?verify=$(date +%s)" -o "/tmp/vpshub-list-${f}"; then
      fetched=1
      break
    fi
    echo "[upload-lists] $f not reachable yet (attempt $attempt); retrying..."
    sleep 4
  done
  if [ "$fetched" != "1" ]; then
    echo "[upload-lists] failed to download $f from primary URL after retries" >&2
    exit 1
  fi
  cmp "$f" "/tmp/vpshub-list-${f}"
  echo "[upload-lists] primary $f matches local file"
done
