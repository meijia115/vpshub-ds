# vpshub-ds — VPS Hub software registry

This repository builds the signed software registry used by VPS Hub's app store.

- Primary download source (no third-party CDN): <https://guitu.alwaysdata.net/>
- Fallback source: GitHub Releases of this repository, tag `registry-v1`.
- Every release contains `deps-manifest.json`, its detached Ed25519 signature
  `deps-manifest.sig`, `SHA256SUMS`, and all install artifacts for amd64 + arm64.

## Files

| File | Purpose |
| --- | --- |
| `.github/workflows/registry.yml` | Manual/push-triggered workflow: collect, build aria2, sign, publish |
| `scripts/collect.py` | Resolve versions and download GitHub/staticphp.sh artifacts |
| `scripts/build_aria2.sh` | Builds aria2 from official source for amd64 + arm64 in Debian 12 containers (static) |
| `scripts/build_aria2_inside.sh` | The part that runs inside the Debian 12 container |
| `scripts/finalize.py` | Hashes assets and writes `deps-manifest.json` |
| `scripts/sign_manifest.mjs` | Ed25519-signs the exact manifest bytes |
| `scripts/verify_manifest.mjs` | Verifies the signature with the committed public key |
| `scripts/upload_alwaysdata.sh` | Uploads assets then manifest/signature to alwaysdata via FTPS |
| `keys/registry_ed25519_public.pem` | Public verification key embedded in the panel later (not a secret) |

## Versions (DEC-001, 2026-12-16)

- Pinned: dae `v1.1.0`, Teldrive `2.0.17`, rclone (tgdrive fork) `v1.76.1`.
- Latest at publish time: Xray, Hysteria 2 (app/ tag), acme.sh, Caddy, OpenList, aria2.
- PHP 8.3: latest 8.3 patch from staticphp.sh `common` / `fpm`.
- Upgrade allowed in panel: Xray, Hysteria 2, acme.sh only (`upgrade: true`).
- Chromium + fonts are NOT in this registry: they are installed via system APT.
- Supported matrix: Debian 12/13, Ubuntu 24.04/26.04 × amd64/arm64.

## Repository configuration (Settings → Secrets and variables → Actions)

### Secrets (required)

| Secret | Value |
| --- | --- |
| `REGISTRY_SIGNING_KEY` | base64 of the Ed25519 PKCS#8 private key PEM (one line) |
| `ALWAYSDATA_FTP_USER` | alwaysdata FTP user allowed to write the site directory |
| `ALWAYSDATA_FTP_PASSWORD` | that FTP user's password |

The private key is NOT in this repository. If a secret is missing the run stops before publishing.

### Variables (optional)

| Variable | Default | Meaning |
| --- | --- | --- |
| `ALWAYSDATA_FTP_HOST` | `ftp-guitu.alwaysdata.net` | alwaysdata FTP host |
| `ALWAYSDATA_FTP_PORT` | `21` | explicit FTPS (STARTTLS); alwaysdata also offers port 990 |
| `ALWAYSDATA_REMOTE_DIR` | `www` | FTP path (relative to the FTP user's root) that maps to the site root (/home/guitu/www) |
| `PUBLIC_BASE_URL` | `https://guitu.alwaysdata.net` | URL used to verify the uploaded manifest |

If `ALWAYSDATA_FTP_USER` is empty the upload step is skipped (the GitHub Release fallback is still published).

## Manifest format

Top level: `schema_version`, `snapshot_tag`, `sequence` (increasing), `issued_at`, `synced_at`, `packages`.

Each package: `slug`, `display_name`, `repo`, `version`, `policy`, `upgrade`, `synced_at`, `assets`.
`assets` keys are `amd64`, `arm64` (and `noarch` for acme.sh); each has `filename`, `sha256`, `size`.

The signature is raw Ed25519 over the exact bytes of `deps-manifest.json`, stored as one base64 line in `deps-manifest.sig`.
