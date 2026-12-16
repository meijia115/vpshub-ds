# vpshub-ds — VPS Hub 软件仓库

本仓库负责构建 VPS Hub 面板软件商店使用的「带签名软件清单」。

- 主下载源（不经过第三方 CDN）：<https://guitu.alwaysdata.net/>
- 兜底下载源：本仓库的 GitHub Releases，标签 `registry-v1`。
- 每次发布包含 `deps-manifest.json`、其分离式 Ed25519 签名 `deps-manifest.sig`、`SHA256SUMS`，以及 amd64 和 arm64 的安装文件。

## 文件说明

| 文件 | 用途 |
| --- | --- |
| `.github/workflows/registry.yml` | 手动或推送触发的工作流：采集、构建 aria2、签名、发布 |
| `scripts/collect.py` | 解析版本号并下载 GitHub 来源及 staticphp.sh 的文件 |
| `scripts/build_aria2.sh` | 在 Debian 12 容器中从官方源码为 amd64、arm64 构建 aria2（静态链接） |
| `scripts/build_aria2_inside.sh` | 在 Debian 12 容器内执行的部分 |
| `scripts/finalize.py` | 计算文件哈希并生成 `deps-manifest.json` |
| `scripts/sign_manifest.mjs` | 对清单原始字节做 Ed25519 签名 |
| `scripts/verify_manifest.mjs` | 用仓库内的公钥验证签名 |
| `scripts/upload_alwaysdata.sh` | 通过 FTPS 上传文件，再上传清单和签名到 alwaysdata |
| `keys/registry_ed25519_public.pem` | 面板内置的验签公钥（不是机密） |

## 版本（DEC-001，2026-12-16）

- 固定版本：dae `v1.1.0`、Teldrive `2.0.17`、rclone（tgdrive 分支）`v1.76.1`。
- 发布时取最新版：Xray、Hysteria 2（`app/` 标签）、acme.sh、Caddy、OpenList、aria2。
- PHP 8.3：从 staticphp.sh 的 `common` / `fpm` 取最新的 8.3 补丁版本。
- aria2：从官方 1.37.0 源码构建为静态二进制。
- 面板允许升级的只有 Xray、Hysteria 2、acme.sh（`upgrade: true`）。
- Chromium 和字体不进入本仓库，由系统 APT 安装。
- 支持的组合：Debian 12/13、Ubuntu 24.04/26.04 × amd64/arm64。

## 仓库配置（Settings → Secrets and variables → Actions）

### Secrets（必需）

| Secret | 值 |
| --- | --- |
| `REGISTRY_SIGNING_KEY` | Ed25519 PKCS#8 私钥 PEM 的 base64（一行） |
| `ALWAYSDATA_FTP_USER` | 有权写入站点的 alwaysdata FTP 用户名 |
| `ALWAYSDATA_FTP_PASSWORD` | 该 FTP 用户的密码 |

私钥不在本仓库中。缺少 Secret 时，工作流会在发布前停止。

### Variables（可选）

| Variable | 默认值 | 含义 |
| --- | --- | --- |
| `ALWAYSDATA_FTP_HOST` | `ftp-guitu.alwaysdata.net` | alwaysdata FTP 主机 |
| `ALWAYSDATA_FTP_PORT` | `21` | 显式 FTPS（STARTTLS）；alwaysdata 也提供 990 端口 |
| `ALWAYSDATA_REMOTE_DIR` | `www` | FTP 用户根目录下的相对路径，对应站点根目录（`/home/guitu/www`） |
| `PUBLIC_BASE_URL` | `https://guitu.alwaysdata.net` | 验证上传后清单所用的 URL |

如果没有设置 `ALWAYSDATA_FTP_USER`，上传步骤会跳过（GitHub Release 兜底仍然会发布）。

## 清单格式

顶层字段：`schema_version`、`snapshot_tag`、`sequence`（递增）、`issued_at`、`synced_at`、`packages`。

每个包的字段：`slug`、`display_name`、`repo`、`version`、`policy`、`upgrade`、`synced_at`、`assets`。
`assets` 的键是 `amd64`、`arm64`（acme.sh 还有 `noarch`），每个值包含 `filename`、`sha256`、`size`。

签名是对 `deps-manifest.json` 原始字节做的 Ed25519 签名，以 base64 的一行保存在 `deps-manifest.sig` 中。
