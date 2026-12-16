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
| `.github/workflows/lists.yml` | 每天定时（也可手动）刷新 aria2 tracker 与 dae CDN IP 两份动态清单 |
| `scripts/update_lists.py` | 抓取公开上游、校验并生成 `lists/` 下的 Markdown |
| `scripts/test_update_lists.py` | 动态清单生成脚本的离线单元测试 |
| `scripts/upload_lists.sh` | 把两份动态清单上传到 alwaysdata 的 `lists/` 并回读校验 |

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

## 动态清单（aria2 tracker / dae CDN IP）

两份 Markdown 放在仓库的 `lists/` 目录，并上传到 alwaysdata：

- 主源：`https://guitu.alwaysdata.net/lists/aria2-trackers.md`、`https://guitu.alwaysdata.net/lists/dae-cdn-ips.md`
- 兜底：`https://raw.githubusercontent.com/meijia115/vpshub-ds/main/lists/` 下的同名文件（直接走 GitHub raw，不使用 GitHub Release 加速前缀）

工作流 `Refresh dynamic lists` 每天 UTC 03:23 运行，也可以手动触发。它不会重建软件包，只有在清单数据实际变化时才提交一个新的 commit（仅时间戳变化不算变化）。

- `aria2-trackers.md`：合并 `ngosang/trackerslist` 的 best 与 `XIU2/TrackersListCollection` 的 best，校验后去重、排序。代码块标记是 `vpshub-trackers`，每行一个 tracker URI，仅允许 `udp`/`http`/`https`/`ws`/`wss`。
- `dae-cdn-ips.md`：Cloudflare 官方 `ips-v4` / `ips-v6` 与 Fastly 官方 `public-ip-list`。代码块标记是 `vpshub-cdn-cidrs`，每行是 `<provider> <CIDR>`，只允许 `cloudflare`、`fastly`；两份提供商都必须有有效条目。拒绝私网、回环、链路本地、组播、文档/保留网段和过宽前缀。Akamai 仍由面板内置种子提供，不在本文件内。

动态清单当前不签名（使用 HTTPS + 严格校验）。面板行为：

- aria2：下载并校验 Markdown 后，把 URI 用逗号连接成单行 `bt-tracker=...` 写入 `aria2.conf` 并重启 aria2。保存 RPC 密钥/下载目录不会丢失已保存的 tracker；拉取、校验或重启失败时保留旧列表。
- dae：只替换由仓库维护的 Cloudflare/Fastly 自动条目，保留 Akamai 内置条目与用户手动添加的条目；重新生成 `geoip.dat`，dae 正在运行时重载它。失败时回滚旧列表与旧 geoip.dat。

需要登录面板后用软件商店（aria2）或节点管理（dae）页面的「立即更新」按钮触发；面板不会每天主动拉取这两份清单。
