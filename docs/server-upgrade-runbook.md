# OctoEver 服务器重新部署 Runbook（升级既有部署）

> 适用：已用 docker-compose 部署过一版（`octoever`/`reranker`/`mysql`/`chromadb`/`redis` sidecar），
> 现在要**升级到新代码 / 新依赖 / 跑过数据库迁移**的完整流程。
> 面向小白可读：命令可直接复制，路径按服务器实际仓库目录调整。
>
> 基线：2026-09-06 由「爬虫板块上服务器」触发撰写 —— 覆盖两个真实踩坑：
> ① 镜像停在 2026-08-17，而 `requirements.txt`/`Dockerfile` 已到 2026-09-06，容器缺 4 个新依赖；
> ② 服务器库是 app「启动自动建表（create_all）」一路建出来的（无 `alembic_version`），
> `alembic upgrade head` 直接撞 `1050 Table 'xxx' already exists`。
>
> 🔴 **2026-11-06 订正 ②**：那台服务器**现在有** `alembic_version` 表，停在 `a1b2c3d4e5f6`
> （2026-08-25），比真实结构落后约 3 个月 —— 某次 `alembic upgrade` 中途失败留下的。
> 此后 `create_all` 一直被跳过，而 `ensure_*` 照常补列 ⇒ **列是新的、表是旧的**：
> 升级后第一次开数据地图就是 `1146 Table 'octoever_meta.data_assets' doesn't exist`。
> ⇒ **判形态不能只看「有没有版本表」**，要看版本号与真实结构是否一致（§4.1 与 §4.6 末节）。
>
> 关联：首次安装见 [deploy.md](deploy.md)；滚动/零停机发布见 [zero-downtime-deploy.md](zero-downtime-deploy.md)；
> 备份与恢复见 [backup-recovery.md](backup-recovery.md)；爬虫上线清单见 [crawl-production-cutover-checklist.md](archive/crawl-production-cutover-checklist.md)。

---

## 0. 先回答一句话：这版要不要「重新打镜像」？

OctoEver 的 docker-compose 把 **`./src:/app/src:ro` 只读挂载**进容器 —— **纯 Python 代码改动不用重建镜像**，
git pull 后 restart 即生效（后端无 `--reload`）。但 **pip 依赖、Dockerfile 层**是构建时烤进镜像的，不在挂载里，
改了就得重建。

判断只需两条命令对比时间：

```bash
docker inspect octoever --format '{{.Created}}'          # ① 镜像构建时间
git log -1 --format='%ci' -- requirements.txt Dockerfile  # ② 依赖/镜像定义最后改动
```

| 判断 | 动作 |
|---|---|
| ② **晚于** ①（requirements.txt 或 Dockerfile 改过） | **必须重建镜像**（见 §2） |
| 只改了 `src/` 下的代码 | `git pull` + `docker compose restart`（见 §1） |
| 改过 **`scripts/`**（或 `alembic/`、`docs/` 等） | **必须重建镜像** —— 只有 `./src` 是挂载的，其它目录由 `Dockerfile` 的 `COPY . .` 烤进镜像（见 §2 末尾） |
| 本次带了数据库结构改动 | **额外**做 §4 的迁移（独立一步，restart 不会自动迁移） |
| **想让导出件里出图**（Mermaid → 图片） | **必须重建**，且带 `ENABLE_PLAYWRIGHT=1`（见 §2.9）—— `restart` 不会装 chromium |
| **`.env` 里可能有新增键**（旧部署升级几乎必然） | **额外**做 §2.5 的对照补齐（独立一步，缺键**不报错、只静默降级**） |
| **compose 改了挂载卷/新增服务**（v0.206.0 的沙箱就是） | **必须 `up -d` 重建容器**，`restart` 挂不上新卷（见 §2.10） |

> 本次实例：镜像 `2026-08-17`、依赖 `2026-09-06` → 缺 `cryptography / prometheus-client / cssselect / redis`
> 四个运行时依赖（分别服务 SMTP/正文加密、爬虫观测指标、合规检查 CSS 选择器、试抓预览快照缓存）→ 必须重建。

---

## 1. 只改代码：git pull + restart（最快路径）

仅当 **`requirements.txt` 与 `Dockerfile` 自上次构建后未变** 时用这条：

```bash
cd <服务器仓库目录>
git pull
docker compose restart octoever reranker
```

- `./src` 挂载只读，容器进程重启后读到的就是新代码。
- 若 compose 文件（`docker-compose.yml`）也改了 → 用 `docker compose up -d` 重建容器配置，不是 `restart`。
- 验证见 §5。

---

## 2. 重建镜像（依赖 / Dockerfile 已变的完整路径）

依赖与 Dockerfile 落后时，重建 `octoever`、`reranker`、`asr` —— **三个服务共用 `octoever:latest`
同一个镜像名，必须一起 build**，否则只 build 一个会把另外两个也悄悄换到新镜像（`asr` 是语音输入服务，
2026-09 之后才加的，老 runbook 只写了前两个）。

```bash
cd <服务器仓库目录>
git pull

# 默认：不带 JS 渲染（镜像精简）
docker compose build octoever reranker asr
docker compose up -d
```

要启用**可选浏览器能力**时，构建前置该变量。🔴 这一个开关管**两件事**（详见 §2.9）：

- 爬虫 JS 渲染（`fetch.render="playwright"`）
- 报告出图（Mermaid 代码块 → 图片，用于 Word / PDF / PPT 导出）

```bash
ENABLE_PLAYWRIGHT=1 docker compose build octoever reranker asr && docker compose up -d
# 首次构建会多下 chromium ~150MB + 系统库；之后同一镜像不开也不需反复建
```

重建很慢是正常的：要重拉 CPU 版 torch + 全量依赖（国内源已写进 Dockerfile）。等待期间可先做 §2.5 的
配置对照与 §4 的准备判断。

---

## 2.5 对照 `.env.example` 补齐新增键（升级必做 —— 缺键不报错，只静默降级）

**为什么单独立一节**：`.env` 不进 `git pull` 的 diff（它在 `.gitignore` 里），所以「代码升级了、配置没跟上」
是**整条升级路径上唯一不会自己报错的一步**。每一种缺键都表现为「某个功能悄悄不工作」，而报错位置离根因很远。

> 真实实例（2026-10-07 现网）：老 `.env` 缺 `MCP_EXT_STDIO_ENV` ⇒ stdio 外部工具点「检测」**永远转圈**，
> 后台 60 秒后才出一条 `Request 'initialize' timed out` —— 看着像第三方服务挂了，实际是子进程走官方
> npm 源卡在 TCP 上。

**第一步：一条命令列出差异**（打印「模板里有、你的 `.env` 里没有」的键）

```bash
cd <服务器仓库目录>
comm -23 \
  <(grep -o '^[A-Z][A-Z0-9_]*' .env.example | sort -u) \
  <(grep -o '^[A-Z][A-Z0-9_]*' .env       | sort -u)
```

⚠️ 出来的清单**不能无脑全抄** —— 下面分三档。

> 🔴 **`comm` 只比键名，不比取值**。模板里**改了默认值**的旧键（键两边都有）**永远不会出现在这份清单里**
> ⇒ 你服务器上那份老值会继续生效，而升级说明里写的"已改成 X"完全不成立。每版若有"改了默认值"的键，
> 会在下面「本版特有」里单列（例：§2.8 的 `CRAWL_SNAPSHOT_TTL_DAYS`）。没单列时，对拿不准的几个键
> 直接 `grep -E '^KEY=' .env` 与 `.env.example` 手动比。

### 第一档：必须逐字对上（缺 = 静默降级）

| 键 | 代码默认值 | 缺了会怎样 |
|---|---|---|
| `MCP_ALLOWED_HOSTS` | `127.0.0.1,localhost,127.0.0.1:8000,localhost:8000` | 代码默认只认 localhost ⇒ **经域名 / nginx 访问时所有 MCP 请求 421**。🔴 SDK **不支持通配符**（写 `*` 一个都匹配不上），必须把对外域名**逐个列举**，带端口的写法另列一条 |
| `MCP_EXT_STDIO_ENV` | 两条国内下载源（2026-10-07 起进代码默认） | 缺 ⇒ 子进程走官方源 ⇒ `npx` 卡在 TCP ⇒ `initialize` 超时（`mcp_ext_read_timeout` 默认 60s）。⚠️ 该项是**整体替换不是逐键合并** ⇒ 自定义要把三样写全；非 Docker 部署把 `HOME` 改成本机可写目录或整项删掉 |
| `FORWARDED_ALLOW_IPS` | `""`（运行时回落 `127.0.0.1`） | 不信任 `X-Forwarded-*` ⇒ 反代后拿不到真实协议 ⇒ **邀请链接会生成 `http://` 而不是 `https://`**（备案域名走 HTTPS 时踩），限流也按代理 IP 算 |
| `RATE_LIMIT_TRUSTED_PROXIES` | `""` | 不采信 `X-Forwarded-For` ⇒ 所有客户端**塌缩成同一个代理 IP** ⇒ 全站共享一份「每 IP」配额（不报错，是某天突然全员 429）。建议与上一项保持一致（如 `172.17.0.1`） |

### 第二档：🔴 一旦用了就别事后补（补 = 旧数据解不开）

| 键 | 代码默认值 | 留空时 |
|---|---|---|
| `EMAIL_ENCRYPTION_KEY` | `""` ⇒ 回退 `sha256("octoever:email:v1:" + JWT_SECRET)` | **开箱可用**，只是与 JWT 密钥耦合 |
| `CRAWL_CONTENT_ENCRYPTION_KEY` | `""` ⇒ 回退 `sha256(盐 + JWT_SECRET)` | 同上 |
| `PLATFORM_SECRET_KEY` | `""` ⇒ **无回退**（⛔ 刻意不派生自 `JWT_SECRET`） | **"平台配置 › 密钥类字段"不可写**（写入回 400 + 页内红字），其余配置照常；已落库的密钥行 **fail-closed**（不应用、行保留）。**模型池也随之回落 `.env`**（配了则加密进元库）。不配不影响登录/采集/SMTP |

🔴🔴 **这两个密钥有一条不对称的坑**：回退派生与独立密钥产出的**是两把不同的钥匙**。

- 一开始就设 → 无感。
- 跑了一阵才补上 → **旧密文全部解不开**，而且表现不是崩溃、是**静默丢东西**：
  - SMTP 密码：`_decrypt_secret` fail-closed **返回空串**（设置页那格变空、发信静默失败）；
  - 采集正文：`decrypt_text` 解不开时**返回原密文串**（用户看到一串 `oc1:...`）。

⇒ 要么**第一次部署时**就设好并长期锁定（**换钥同样 = 旧正文解不开**），要么就别动它。

🔴 **`PLATFORM_SECRET_KEY` 与前两个不同**：它**没有回退派生** ⇒ 不会出现"跑了一阵才补 ⇒ 旧密文全丢"
（没配时密钥类字段**根本写不进去**，界面上直接说缺根钥）。
🔴 **模型池两条路**：配了根钥 ⇒ 池（含逐条 `api_key`）加密存 `platform_settings`、**不再写 `.env`**；
没配 ⇒ 维持写 `.env`。⇒ **加钥后不会自动迁移**：需在模型池页保存一次（或点一次测试回写）。
迁移后 `.env` 里的 `LLM_MODELS` **不再被读取**（除非删掉库里那行覆盖值）。
⚠️ **删之前先导出一次池配置**：删掉后若根钥丢失/换钥失败，回落目标是**空池**而不是旧池。
（保留这行也是合理选择——它就是「恢复默认」的基线。）
⚠️ **删掉/换错根钥** ⇒ 已加密的池行 fail-closed（不应用、行保留），进程会**回落到 `.env`
里的旧池**（若已删 `.env` 那行 = 空池）。界面红字会说明原因；恢复根钥即恢复。
⛔ **不能只改 `.env` 就换钥**（旧密文会全部解不开、fail-closed 不应用、界面红字）；
必须走下面的重加密流程。建议首部署就设；要换时按流程走，不必长期锁死。

#### 换钥流程（V4c，`scripts/rekey_platform_secrets.py`）

顺序**不能错**：

```bash
# 1) .env 里仍是【旧】PLATFORM_SECRET_KEY；先盘点（不改任何值）
python scripts/rekey_platform_secrets.py

# 2) 用旧钥解密、新钥加密（先写一份 backup/platform-secrets-*.json 密文快照）
PLATFORM_SECRET_KEY_NEW='新钥' python scripts/rekey_platform_secrets.py --apply

# 3) 把 .env 的 PLATFORM_SECRET_KEY 换成新钥，重建容器（up -d）
# 4) 重启完成前不要在前端保存任何密钥（运行中的进程仍用旧钥加密）
```

- 若旧钥已不在 `.env`，用 `PLATFORM_SECRET_KEY_OLD='旧钥'` 传入；
- **全有或全无**：存在明文行 / 第三把钥匙加密的行 ⇒ 一行都不写，先按提示处理；
- **幂等**：已是新钥的行自动跳过，中途失败可原样重跑；
- 备份文件**只有密文**，可安全外带；没有旧钥时它解不开（这是预期）。

### 第三档：留空无害（按需）

- 不用邮件功能 ⇒ `SMTP_*` 一组全空；
- `ENABLE_PLAYWRIGHT` 只是 build-arg，不必进 `.env`；
- `TENANTS` / 策展类开关等留空即出厂行为。

### 改完 `.env` 必须**重建容器**（`restart` 不重读 `env_file`）

```bash
docker compose up -d octoever        # ⚠️ 是 up -d，不是 restart
# restart 只重启进程，.env 的改动不会进容器
```

核对已生效：

```bash
docker compose exec octoever printenv | grep -E 'MCP_ALLOWED_HOSTS|FORWARDED_ALLOW_IPS|MCP_EXT_STDIO_ENV'
```

---

### 2.6 本版特有（v0.176.0 → v0.178.0）：备份链路与部署自检

> 一次性步骤。以后升级若这两块没再动过，跳过本节。

🔴 这版**必须重建镜像**，两条理由（少任一条都会"看着升级了、其实没变"）：

- `Dockerfile` 新增了 `default-mysql-client`（备份要 `mysqldump`、恢复演练要 `mysql`）；
- `scripts/backup.py` 修了退出码（缺库/缺客户端不再报成功）—— 而 **`scripts/` 是烤进镜像的**，
  只 `git pull + restart` 的话容器里跑的还是旧脚本，现象正是「退出码恒 0」。

#### ① 宿主机先建备份目录并放权限

```bash
mkdir -p <仓库目录>/backup && chmod 777 <仓库目录>/backup
```

容器以非 root 的 `octoever` 运行；Docker 自动创建的目录属 root ⇒ 备份写不进去（Permission denied）。
`data/` 当年也是这么处理的。

#### ② 要开自动备份就在 `.env` 里加

⛔ **不要填 `BACKUP_DIR`** —— compose 已钉成 `/app/backup`。

```bash
BACKUP_ENABLED=true
BACKUP_KEEP_DAYS=14
BACKUP_HOUR=3
```

#### ③ 重建 + 起容器

`docker compose build octoever reranker asr && docker compose up -d`（见 §2）

#### ④ 四个验收（一条都别省）

| # | 命令 | 期望 |
| --- | --- | --- |
| 1 | `docker compose exec octoever mysqldump --version` | 有版本输出（客户端真的进镜像了） |
| 2 | `docker compose exec octoever python scripts/backup.py` 然后 `ls -lh backup/` | **三件产物**：`meta_*.sql` + `business_*.sql` + `octoever-data_*.tar.gz` |
| 3 | `docker compose exec octoever python scripts/restore_drill.py --force` | 演练通过（临时库自动 DROP） |
| 4 | `docker compose logs octoever \| grep 部署配置不自洽`；再看超管「生产就绪度」 | 无输出；`backup_dump_client` / `backup_drill` / `deploy_consistency` 三项都不在 |

第 2 步同时是 **mariadb-client 导 MySQL 8 的兼容性验证**：真不兼容时退出码是 1（不再静默），
日志里会写 `❌ 备份不完整（缺 meta/business）`。

#### ⑤ 数据库不用手工迁移

这版唯一的结构改动（效果评估的逐条评分三列）由启动时的 `ensure_agent_eval_tables()` 幂等补列
（列已在就不动）。**⛔ 别直接跑 `alembic upgrade head`** —— 那台服务器（2026-11-06 实测）是
「有 `alembic_version` 但落后 3 个月」的形态，直接 upgrade 撞 `1050` / `1060`；先按 §4.1 判形态。

---

### 2.7 stdio 外部工具：子进程出站**没有平台闸门**（P1-11，长期有效）

> 这一节不是"本版特有"，只要 `MCP_EXT_STDIO_ENABLED=true` 且配了 stdio 服务就适用。

**平台做了什么**：

- 子进程只看得到 6 个基础环境变量 + 平台默认 + 管理员声明的那些（`DATABASE_URL` / `JWT_SECRET`
  这些**进不去**）；
- 解释器白名单（`MCP_EXT_STDIO_COMMANDS`）与参数控制字符校验 —— ⚠️ **只防手滑，不是安全边界**；
- 工具入参里的 URL 仍走 `url_fields` pre_check（管"模型给的参数指向哪里"）；
- 并发上限与输出截断。

**平台没做什么**：子进程（以及它 `npx`/`uvx` 下来的依赖）**自己发起的网络连接没有闸门**。
平台的 SSRF 内网白名单只看平台侧 HTTP 客户端，看不到子进程的 socket ⇒ 它可以直连内网或云元数据
地址（`169.254.169.254`）。这是评测基线 R8 登记、有意接受的缺口。

**超管「生产就绪度」会报**：存在**已启用**的 stdio 服务时，横幅出现
`stdio_egress_gap`（warn）。总闸开着但没配 stdio 服务时**不报**（避免狼来了）。

#### 处置一（推荐）：不用就关掉

```bash
# .env
MCP_EXT_STDIO_ENABLED=false
docker compose up -d octoever      # ⚠️ up -d，不是 restart
```

关掉后：管理面**保存** stdio 条目会 400；库里已有的 stdio 条目在读取时被丢弃（按不存在处理）。

#### 处置二：要用 ⇒ 在宿主侧限制容器出站

先拿到容器网段：

```bash
docker network inspect octoever_default -f '{{range .IPAM.Config}}{{.Subnet}} {{end}}'
# 例：172.18.0.0/16
```

**A. 有白名单代理（最稳）**：把应用容器改成只经代理出站（宿主侧或旁路代理按域名放行）——
按 IP 维护白名单很快会烂掉（模型 API 是 CDN）。若选择用环境变量代理，只能写进
`MCP_EXT_STDIO_ENV`，而且**要清楚它只是辅助**：Node 的 `fetch`/undici 默认**不读**
`HTTP_PROXY`，npm 会读；⇒ 代理 env 不能当保证。

**B. 没有代理：用 `DOCKER-USER` 做**deny-list**（挡掉最危险的那几段）

```bash
SUBNET=172.18.0.0/16          # 换成上一步查到的网段
# ① 先放行 compose 内部互通（mysql / redis / chromadb 都在这段里）
iptables -C DOCKER-USER -s $SUBNET -d $SUBNET -j RETURN 2>/dev/null || \
  iptables -I DOCKER-USER -s $SUBNET -d $SUBNET -j RETURN
# ② 再挡元数据地址与常见内网段（-I 插到最前 ⇒ 顺序由上到下为 ② 在前？见下面的核对）
for d in 169.254.169.254 10.0.0.0/8 192.168.0.0/16; do
  iptables -C DOCKER-USER -s $SUBNET -d $d -j REJECT 2>/dev/null || \
    iptables -I DOCKER-USER -s $SUBNET -d $d -j REJECT
done
```

⚠️ **`-I` 是插到链首**：上面 ② 的规则会排在 ① **前面** ⇒ `-d $SUBNET` 若落在 `10/8` 或
`192.168/16`（自定义 docker 网段常见），容器连数据库会被一起挡掉。核对顺序：

```bash
iptables -L DOCKER-USER -n --line-numbers
```

顺序必须是「放行 compose 网段」在上、「REJECT 内网段」在下。`172.16.0.0/12` **不要**整段拒绝
（compose 默认网段就在里面）—— 要拒就逐段列，并确认不含 `$SUBNET`。

⚠️ 局限（写清楚，别当成"加固完成"）：deny-list 只挡列出的地址；子进程仍然可以访问公网任意主机，
也可以把数据发到外面。它降低的是"直达内网/云元数据"这一类，不改变"能跑任意代码"的前提。
真正隔离要把这类服务放到单独的网络/主机。

#### 核对

```bash
docker compose exec octoever python - <<'PY'
from octoever.mcp_ext import config_store as cs
print([s["id"] for s in cs.load_config(decrypt=False)["servers"]
       if s.get("transport") == "stdio" and s.get("enabled")])
PY
# 有输出 ⇒ 超管「生产就绪度」应出现 stdio_egress_gap
```

### 2.8 本版特有：爬虫 → 提取联动（D1~D3）

> 一次性步骤。以后升级若 `crawl_handoff_*` 与快照 TTL 没再动过，跳过本节。

#### ① 新增 4 个键（`comm` 那一节能扫出来，但扫出来也别无脑抄——这 4 个有可用默认值）

```env
CRAWL_HANDOFF_TTL_DAYS=30            # 联动回执保留天数，0=永久。只存回执（~200B/行），不存正文
CRAWL_HANDOFF_MIN_BATCH=20           # 合批：攒够 N 条就触发
CRAWL_HANDOFF_MIN_WAIT_SECONDS=300   # 合批：或最老一条等满 M 秒（低频源靠这个兜底）
CRAWL_HANDOFF_CLAIM_TTL_MINUTES=60   # 认领租约，超期当崩溃残留收回 pending（attempts 不清零）
```

**缺这 4 个键不会报错，会按上面的默认值跑** —— 若默认值就是你要的，不补也行。
但要知道：`CRAWL_HANDOFF_MIN_BATCH` / `MIN_WAIT_SECONDS` 只是**平台默认**，
空间管理员还能在「采集源详情 → 下游联动 → 合批窗口」按空间覆盖（空间级优先）。

#### ② 一个**改了默认值的旧键** —— `comm` 扫不出来，必须手动对

```env
CRAWL_SNAPSHOT_TTL_DAYS=2
```

它从 **30 改成了 2**（2026-10-22 用户拍板：快照是每趟 run 一份**完整行集副本**，高频源按 30 天留能到 GB 级）。

🔴 **这是比新增键更隐蔽的一类漂移**：`comm -23` 只比键名，`CRAWL_SNAPSHOT_TTL_DAYS` 两边都有 ⇒
**不会出现在差异清单里**，你服务器上那份 `.env` 里写着的 `30` 会继续生效，磁盘占用一点都不会降。
代价也要知道：可回溯 / 可重放窗口从 30 天缩到 2~3 天（清理是每日一次）。

核对（有输出且不是 2 ⇒ 你还在用旧值）：

```bash
grep -E '^CRAWL_(SNAPSHOT_TTL_DAYS|HANDOFF_[A-Z_]+)=' .env
```

需要长回溯（版本对比 / restore / as-of）的部署，显式写回 30 即可。

#### ③ 改完照例 `up -d`，不是 `restart`

```bash
docker compose up -d octoever   # restart 不重读 env_file
docker compose exec octoever printenv | grep -E 'CRAWL_(HANDOFF|SNAPSHOT)'
```

#### ④ 功能自检（改完跑一次，确认联动真的通了）

前提：某采集源 `output.mode = db` 且至少有一个 `consume_mode = landing` 的提取任务。
跑一趟采集后：

```bash
docker compose exec octoever python - <<'PY'
from octoever.models.base import get_meta_session
from octoever.models.crawl import CrawlHandoff
s = get_meta_session()
try:
    for r in s.query(CrawlHandoff).order_by(CrawlHandoff.id.desc()).limit(5):
        print(r.id, r.status, r.rows_new, r.run_id, r.extraction_task_id)
finally:
    s.close()
PY
```

- **空表**：先确认那趟 run 真有 `inserted > 0`（纯更新 / 空增量**不投递**，这是设计），
  以及源里有 landing 消费方；再看采集源详情页的「下游联动」卡是否列出消费方。
- **有 `pending` 一直不动**：消费侧调度器没跑或模块被关；看 `crawl_handoff_min_wait_seconds`
  —— 低频源本来就要等满这个窗口。

---

### 2.9 本版特有：报告出图（Mermaid → 图片）

**一句话**：导出 Word / PDF / PPT 时，正文里的 Mermaid 代码块会被渲染成图片嵌进去。
渲染后端**就是 §2 那个 `ENABLE_PLAYWRIGHT` 开关**（复用爬虫的 playwright + chromium），
⛔ 不另外装 mermaid-cli —— 那会再拉一份 chromium，和爬虫那份完全重复。

#### 开不开的差别

| | 不开（默认 `0`） | 开（`ENABLE_PLAYWRIGHT=1`） |
|---|---|---|
| 爬虫 JS 渲染 | 降级 httpx | ✅ |
| 报告里的流程图 / 时序图 / 甘特图 | **按源码原样保留成代码块**，导出结果里明确提示「未渲染成图」 | ✅ 渲染成 PNG 嵌入 |
| 代码块（非 Mermaid） | ✅ 等宽排版 | ✅ 等宽排版 |

⚠️ **不开也不会坏**：图不丢、不报错、导出照常成功，只是变成源码文本。
但**投标 / 演示场合会露馅** —— 客户看到的是 `flowchart LR` 而不是流程图。

#### 操作

```bash
cd <服务器仓库目录>
git pull

# 🔴 三个服务共用 octoever:latest，必须一起 build（§2 那条规则同样适用）
ENABLE_PLAYWRIGHT=1 docker compose build octoever reranker asr
docker compose up -d
```

首次构建会多下 chromium ~150MB + 系统库；之后同一镜像不开也不需反复建。

#### 验证

```bash
# ① 渲染器自检（期望 True）
docker compose exec octoever python -c \
  "from octoever.utils.mermaid_render import available; print(available())"

# ② chromium 真的在镜像里（应列出 chromium-* 目录）
docker compose exec octoever ls /opt/ms-playwright

# ③ 端到端：在智能调度里让它「把一张流程图导出成 Word」，
#    到「文件」屏下载，打开看是图还是 ``` 源码
```

#### 🔴 内存账（2 核 4G 必读）

chromium 常驻约 **150–300MB**。本机 7 个容器 limit 合计约 5.9G、常驻约 2G ⇒
**开之前先加 2G swap**：

```bash
free -h
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile \
  && sudo mkswap /swapfile && sudo swapon /swapfile
```

内存已经很紧时，先关掉可选模块 asr（语音输入）：

```bash
docker compose stop asr
```

#### 失败时怎么判

| 现象 | 原因 | 处置 |
|---|---|---|
| `available()` 返回 `False` | 镜像没带 playwright / chromium | 确认 build 时带了 `ENABLE_PLAYWRIGHT=1`，且**三个服务一起 build** |
| 导出的图是一堆 `flowchart LR` 文字 | 同上（走的是降级路径） | 同上 |
| 日志 `mermaid 渲染后端不可用` | chromium 启动失败（缺系统库 / 内存不足） | 加 swap；仍失败则 `docker compose exec octoever python -m playwright install-deps chromium` |
| 日志 `mermaid 未产出 svg` | **Mermaid 语法错误**，不是部署问题 | 让模型改写法；`flowchart` / `sequenceDiagram` / `gantt` 最稳 |
| 导出很慢 / 工具超时 | 单次导出图太多（渲染总预算 20s） | 拆成几份导出 |

#### 回退

**不需要改代码**：去掉 `ENABLE_PLAYWRIGHT` 重新 build 即可，图自动降级成代码块。

### 2.10 本版特有（v0.206.0）：代码沙箱 sidecar 与 compose 卷改动

v0.206.0 的 compose 有两处结构变化（不是纯代码）：

1. 主服务新增挂载 `sandbox_run:/run/sandbox`（与沙箱共享的 unix socket 命名卷）；
2. 新增 `sandbox` 服务（`network_mode: none` + `read_only: true` + 512M/1CPU/pids 64）。

🔴 **`docker compose restart` 不会重建容器 ⇒ 新卷挂不进去**，主服务会一直回
「沙箱没有启动」。升级这一步必须用 `up -d`：

```bash
cd /opt/octoever
git pull
docker compose up -d                 # 重建应用了新配置的容器（含新增的 sandbox_run 卷）

# 这一步其实上面那条 `up -d` 已经带上了（sandbox 没有 profiles，是默认服务）
# —— 只有想单独重建沙箱镜像时才需要：
docker compose build sandbox         # 装 pandas/numpy；compose 默认走清华源
docker compose up -d sandbox
```

本次**没有数据库结构改动**（`models/` 只有注释变化）⇒ §4 的迁移整段可跳过。

验证与四条安全边界见 [deploy.md](deploy.md) 「第 10 步（可选）：启用代码执行沙箱」。
关键判据：`docker compose exec octoever python -c "..."` 里的 `ping()` 回
`{'ok': True, 'pong': True, ...}`；②③④ 三条**必须失败**。

升级后代码执行仍**默认关**：要超管在 `/user` → 「空间管理」tab 里按空间勾选。

---

## 3.（推荐）升级前备份元数据库

迁移动的是 `octoever_meta`，先落一份快照（业务库如需可另行全量备份）：

```bash
cd <服务器仓库目录>
docker compose exec -T mysql sh -c \
  'mysqldump -uroot -p"$MYSQL_ROOT_PASSWORD" --single-transaction --databases octoever_meta' \
  > backup_octoever_meta_$(date +%F_%H%M).sql
ls -lh backup_octoever_meta_*.sql
```

> `-T` 关掉 TTY 让 stdout 重定向干净；密码取自 mysql 容器内环境变量，不需手填。
> 完整备份/恢复流程见 [backup-recovery.md](backup-recovery.md)。

---

## 4. 数据库迁移（最容易踩坑，重点）

**先记住一个事实**：OctoEver **不会自动跑 alembic**。启动时 `init_meta_db` 只做两件事 ——
若库里**没有** `alembic_version` 表 → 用 `create_all` 把缺的表**补建**（只 ADD、绝不动已有表）；
若**有** `alembic_version` → 跳过 create_all，schema 交给 Alembic。生产必须**手动**跑迁移。

### 4.1 先判断你的库是哪一种形态

```bash
docker compose exec -T octoever python - <<'PY'
from sqlalchemy import inspect, text
from octoever.models import get_meta_engine
e = get_meta_engine()
names = inspect(e).get_table_names()
print('alembic_version 表存在:', 'alembic_version' in names)
if 'alembic_version' in names:
    # SQLAlchemy 2.0：Engine 不再有 .execute，须走 connect()
    with e.connect() as conn:
        rows = conn.execute(text('SELECT version_num FROM alembic_version')).fetchall()
    print('当前迁移版本:', [r[0] for r in rows])
PY
```

> 版本号更直观的读法（与上面等价）：`docker compose exec octoever sh -c 'cd /app && alembic current'`。
> 若某次 `upgrade` 中途失败，`alembic_version` 表会存在且停在失败前版本 —— 输出 `True` 不代表库已正常托管。

- 输出 **`False`** → 库是 `create_all` 一路建的 → **直接跑 `alembic upgrade head` 必撞 1050**，
  走 §4.3 的「认账」流程。
- 输出 **`True` 且版本号 == `alembic heads`** → 真托管 → 走 §4.2 正常增量。
- 输出 **`True` 但版本号落后**（🔴 2026-11-06 事故就是这个形态）→ **`True` 不代表托管正常**。
  落后期间 `create_all` 一直被跳过、`ensure_*` 却在补列 ⇒ 列新表旧；直接 upgrade 会撞
  `1050` / `1060`，走 §4.6 末节「版本号落后于实际结构」。
  ⇒ **判据永远是自省（查目标表/列在不在），不是 `alembic_version` 的值。**

### 4.2 形态一：Alembic 已托管 → 正常增量升级

```bash
docker compose exec octoever sh -c 'cd /app && alembic upgrade head'
docker compose exec octoever sh -c 'cd /app && alembic current'   # 应显示 head 版本号
```

### 4.3 形态二：create_all 自建库（1050 修复，本 runbook 核心）

**1050 根因**：库里所有表是 app 启动时 `create_all` 建好的（已存在），但没有任何逐条迁移历史。
`alembic upgrade head` 从空开始，第一条建表（如 `alert_channels`）就撞上已存在的表 → `1050 already exists`。

**修复 = 先补全缺失表、再让 Alembic 认账（stamp head），全程不删任何数据。**
**顺序不能反**：`stamp head` 会写入 `alembic_version`，之后 app 启动就不再 create_all ——
所以必须先显式 create_all 把「当前代码新增但库里还没有的表」落库，再 stamp。

```bash
# ① 材料化「当前代码」缺的所有表（幂等：只 ADD 缺失表，绝不动已有表/数据）。
#    导入 octoever.models 会注册全部模型（core/crawl/alerts/... 与 alembic env.py 同一集合）。
docker compose exec -T octoever python - <<'PY'
from octoever.models import Base, get_meta_engine
Base.metadata.create_all(bind=get_meta_engine())
print('create_all done: 缺失表已补齐（已有表/数据未动）')
PY

# ② Alembic 认账：物理表结构 = 当前代码 create_all 产物 = 迁移链 head → 直接标记到 head，
#    不再逐条 CREATE（1050 的根源就在这）。stamp 只写 alembic_version，不动业务数据。
docker compose exec octoever sh -c 'cd /app && alembic stamp head'

# ③ 确认已就位（应打印 head 版本串，不再是报错/空）
docker compose exec octoever sh -c 'cd /app && alembic current'
```

> **为什么不能 `alembic upgrade head` 硬上 / 不能 `DROP` 表**：库若先由 create_all 建、后由 alembic 增量管，
> 是仓库历来的开发形态；硬上会反复 1050，DROP 会丢数据。stamp 是唯一安全的收敛点。

### 4.4 存量老表的已知缺口（create_all 不改已有表列，需定向补）

`create_all` 只**建新表**，从不为已有表加列/改列宽（已有表的新列靠 app 启动的 `ensure_*_columns` 幂等补，
但**列类型加宽不在其列**）。若你的 `alert_history` 表是早期建的、`rule_id` 还是 `VARCHAR(12)`，
爬虫长 rule_id（如 `crawl_anticrawl_pause`，22 字符）在 MySQL 严格模式会写库报错。检查：

```bash
docker compose exec -T octoever python - <<'PY'
from sqlalchemy import text
from octoever.models import get_meta_engine
e = get_meta_engine()
with e.connect() as conn:   # SQLAlchemy 2.0：Engine 不再有 .execute
    row = conn.execute(text(
        "SELECT COLUMN_TYPE FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='alert_history' AND COLUMN_NAME='rule_id'"
    )).first()
print('alert_history.rule_id 列宽:', row[0] if row else '表/列不存在')
PY
```

显示 `varchar(12)` → 加宽（幂等，只改列宽不碰数据）：

```bash
docker compose exec -T octoever python - <<'PY'
from sqlalchemy import text
from octoever.models import get_meta_engine
e = get_meta_engine()
with e.begin() as conn:   # DDL 需 begin() 提交；SQLAlchemy 2.0 无 Engine.execute
    conn.execute(text("ALTER TABLE alert_history MODIFY rule_id VARCHAR(64) NOT NULL"))
print('rule_id 已加宽到 64')
PY
```

### 4.5 从此以后的发布：库已是 Alembic 托管

§4.3 收敛后，**以后每次 pull 带新迁移**都走正常增量，不会再撞 1050：

```bash
cd <服务器仓库目录>
git pull
docker compose exec octoever sh -c 'cd /app && alembic upgrade head'   # 只 ALTER 缺的列 / 建新表
docker compose restart octoever reranker
```

> ⚠️ 上面这条只对「`create_all` 能复现」的迁移成立。若新迁移里有**改主键 / 改列类型 / 删列 / 改索引**，
> 先读 §4.6 —— 那类迁移在 `stamp head` 的库上会被**静默跳过**。

> 注意：若某次迁移半路失败（MySQL DDL 非事务），`alembic_version` 可能停在中间版本 ——
> 不要重复整跑，先 `alembic current` 看停在哪，再判断是接着 upgrade 还是按 §4.3 收敛。

### 4.6 ⚠️ `create_all` 复现不了的迁移：`stamp head` 会把它**静默跳过**

§4.3 的 `stamp head` 有一个**隐含前提**：

> 物理表结构 == 当前代码 create_all 的产物 == 迁移链 head

对**纯新增**（建表、加列）成立；对下面这些**不成立**，因为 `create_all` 永远不会做它们：

| 变更类型 | `create_all` 会做吗 |
|---|---|
| 建缺失的表 | ✅ |
| 加列（配合 `ensure_*_columns` 幂等补） | ✅ |
| **改主键 / 唯一约束** | ❌ |
| **改列类型 / 宽度** | ❌ |
| **删列** | ❌ |
| **加 / 改索引** | ❌ |

一旦 head 里含有 ❌ 类变更，`stamp head` 会让它**永远不执行**；而 alembic 认为已到 head，
之后 `upgrade head` 也不会补 → 新代码读新列直接报错。

#### 本次（v0.87.1）正是第一笔这样的迁移

`alert_channels` 主键 `type` → `id`（迁移 `b1c2d3e4f5a6`）。旧结构下**全库每种渠道只能存在一行**，
第二个租户打开「告警通知」必然报错。

**正确做法 = 分段 stamp：先认账到「最后一笔 `create_all` 能复现的迁移」，再 `upgrade` 让剩下的真跑。**

```bash
# ① 先 create_all 补齐缺失的表（同 §4.3 第①步，幂等，不动已有表/数据）
docker compose exec -T octoever python - <<'PY'
from octoever.models import Base, get_meta_engine
Base.metadata.create_all(bind=get_meta_engine())
print('create_all done')
PY

# ② 认账到 f4a5b6c7d8e9（它及之前的迁移都是纯新增，create_all 已复现）
docker compose exec octoever sh -c 'cd /app && alembic stamp f4a5b6c7d8e9'

# ③ 让剩下的真跑 —— 本次 = alert_channels 换主键
docker compose exec octoever sh -c 'cd /app && alembic upgrade head'

# ④ 应打印 b1c2d3e4f5a6
docker compose exec octoever sh -c 'cd /app && alembic current'
```

**主键是否真的换了，必须单独验** —— 这是「`stamp` 有没有把迁移吞掉」的唯一判据，别省：

```bash
docker compose exec mysql mysql -uroot -p"$(grep '^MYSQL_ROOT_PASSWORD=' .env | cut -d= -f2)" octoever_meta \
  -e "SHOW CREATE TABLE alert_channels\G" | grep -E 'PRIMARY KEY|UNIQUE KEY'
# 期望：PRIMARY KEY (`id`)
#       UNIQUE KEY `uq_alert_channels_scope` (`tenant_id`,`owner_user_id`,`type`)
```

> **已经照老 §4.3 跑过 `stamp head` 了？** 不丢数据，把版本号**倒回去**再 upgrade 即可：
>
> ```bash
> docker compose exec octoever sh -c 'cd /app && alembic stamp f4a5b6c7d8e9'
> docker compose exec octoever sh -c 'cd /app && alembic upgrade head'
> ```
>
> `stamp` 只写版本号、不碰业务数据，倒回去是安全的。

#### 另一种常见形态：版本号落后于实际结构

§4.1 只区分了「有没有 `alembic_version` 表」，但还有第三种情况 ——
**表存在、版本号却停在旧位置**，而更靠后的迁移效果早已被运行期 `create_all` 落库
（本仓库开发库实测：`alembic_version` 停在 `f3a4b5c6d7e8`，但下一笔 `f4a5b6c7d8e9` 的
`crawl_runs.continuous/rounds` 两列、`crawl_run_rounds` 表及 3 个索引**全都已存在**）。

此时直接 `upgrade head` 会撞 **`1060 Duplicate column`**（或建表的 `1050`），
因为那一笔迁移没有存在性守卫。处理同上：**先 `stamp` 到已生效的那一笔，再 `upgrade`**。

> **判断依据永远是自省，不是 `alembic_version`。** 拿不准就先逐项查目标表/列/索引是否存在。

#### 以后该 stamp 到哪：按规则判，别背版本号

打开 `alembic/versions/` 看「head 到目标之间有没有 ❌ 类变更」：

```bash
docker compose exec octoever sh -c 'cd /app && alembic history -r f4a5b6c7d8e9:head'
```

- 有 ❌ → 用「stamp 到它之前 + `upgrade head`」；
- 全是 ✅ → §4.3 的 `stamp head` 依然适用。

#### ⚠️ 但 ❌ 内部还要再分一次：看**被跳过的后果**，不是看符号

上面那张表按「`create_all` 会不会做」分类，够用但有例外 ——
**同样是 ❌，跳过之后的后果可能天差地别**：

| ❌ 的种类 | 迁移被 `stamp head` 吞掉后 |
|---|---|
| 改主键 / 唯一约束 | 🔴 **新代码读新列直接报错**（`b1c2d3e4f5a6` 就是这类，见上） |
| 改列类型 / 宽度 | 🔴 同上（旧宽度装不下新值，静默截断或报错） |
| **删列** | ✅ **无害** —— 新模型已不引用它，多留一列不会报错 |
| 加索引 | 🟡 只影响性能，功能不受影响 |

**实例：v0.89.0 的 `c2d3e4f5a6b7`（告警受众 P2）属于「❌ 但可以 `stamp head`」**：

- 建 `alert_subscriptions` → `create_all` 会补 ✅
- `alert_rules` / `cost_models` 加 `audience` → 运行期 `ensure_*_audience_column` 启动即补，
  迁移那步也**带自省守卫**（`"audience" in _columns(table)` 才 ADD）→ **先重启还是先 upgrade 都幂等** ✅
- `alert_rules` 删 `recipients` → 空壳字段（库里全 `{}`、代码零引用）→ 跳过无害 ✅

判据一句话：**打开迁移文件看它 `drop_*` 的是「列/表」还是「约束/主键」** ——
前者被吞掉只是留个残壳，后者被吞掉是新代码当场读错列。

---

## 5. 验证（重建 + 迁移都做完后）

```bash
# 容器与健康
docker compose ps
curl -s localhost:8000/healthz                              # {"status":"ok"}（进程活）
curl -s -o /dev/null -w '%{http_code}\n' localhost:8000/api/v1/health   # 200（依赖全就绪）

# 依赖是否齐了（重建镜像后应有，缺则说明镜像仍旧）
docker compose exec octoever python -c \
  "import cryptography, prometheus_client, cssselect, redis; print('deps ok')"

# 迁移状态应等于本地 head（两者一致才对）
docker compose exec octoever sh -c 'cd /app && alembic current'
git -C <服务器仓库目录> log -1 --format='%h %s' -- alembic/versions

# 报告出图（开了 ENABLE_PLAYWRIGHT 才是 True，见 §2.9）
docker compose exec octoever python -c \
  "from octoever.utils.mermaid_render import available; print(available())"

# 爬虫侧冒烟：登录后开「采集源」页；新建/试抓一条即见任务行
curl -s localhost:8000/metrics | head -5                     # prometheus 文本（crawl_* 需 CRAWL_METRICS_ENABLED=true）
```

---

## 6. 回滚

- **代码回滚（最快）**：`./src` 挂载 → 切回旧提交后 restart：
  ```bash
  git checkout <旧tag或commit> && docker compose restart octoever reranker
  ```
- **镜像回滚**：重建前先记下旧镜像 ID，出问题 tag 回去：
  ```bash
  docker images octoever:latest --format '{{.ID}}'   # 重建前执行，记下 OLD_ID
  docker tag <OLD_ID> octoever:latest && docker compose up -d
  ```
- **迁移回滚**：§4 的 create_all / stamp 只加表、写版本号，**不删不改已有数据**，一般无需回滚；
  若 §4.4 的 ALTER 后想还原列宽，先确认无超长数据再 `MODIFY ... VARCHAR(12) NOT NULL`。
  数据层面的恢复一律走 [backup-recovery.md](backup-recovery.md)。

---

## 7. 常见坑速查

| 坑 | 现象 | 处置 |
|---|---|---|
| 依赖落后重建 | crawl 指标/合规/预览缓存报 ImportError 或静默降级 | 按 §0 判断后 §2 重建 |
| create_all 库直接 alembic | `1050 Table 'xxx' already exists` | §4.3：先 create_all 补表 → `stamp head` |
| stamp 顺序反了 | 新表（crawl_* 等）永远建不出来 | 必须先显式 create_all 再 stamp（§4.3 顺序） |
| **版本号落后于实际结构** | `1060 Duplicate column` / `1050`（迁移无存在性守卫） | **§4.6**：`stamp` 到**已生效**的那一笔 → `upgrade head`（别信 `alembic_version`，以自省为准） |
| **`stamp head` 吞掉改主键类迁移** | 版本号显示 head，但表结构是旧的 → 新代码读新列报错 | **§4.6**：`stamp` 到该迁移**之前** → `upgrade head`；`stamp` 只写版本号，倒回去安全 |
| 老表列宽未加宽 | 写超长 rule_id 等 MySQL 严格模式报错 | §4.4 定向 `MODIFY` |
| 迁移半路失败 | `alembic current` 停在中间版本 | 先看停点，别整跑；必要时 §4.3 收敛 |
| reranker / asr 单独 build | 服务镜像互相覆盖（三个共用 `octoever:latest`） | 永远 `docker compose build octoever reranker asr` 一起 |
| **旧 `.env` 缺新增键** | 功能**静默降级**、报错位置离根因很远（如 stdio 检测卡住 → 60s 后 `initialize timed out`） | **§2.5**：`comm` 列差异 → 按三档补齐 → `docker compose up -d`（**不是 `restart`**） |
| 改了 `.env` 只 `restart` | 新键**没进容器**，改了跟没改一样 | `docker compose up -d octoever`（`restart` 不重读 `env_file`） |
| 事后补 `EMAIL/CRAWL_CONTENT_ENCRYPTION_KEY` | 旧密文解不开 ⇒ SMTP 密码变空、采集正文显示 `oc1:...` | **§2.5 第二档**：要么首部署就设、要么别动（回退派生与独立键是两把钥匙） |
| 给 `octoever` 扩副本/加 `--workers` | 「终止任务」报 409「该任务正由其它服务实例执行」，任务停不下来 | 当前是**单进程**设计（终止信号是进程内字典、停机排干只覆盖本进程）——**保持 1 副本**；要横向扩须先补跨进程终止，见 [deploy.md](deploy.md) §4「已知限制 · 任务终止」 |
| **stdio 外部工具触达内网** | 超管就绪度横幅出现 `stdio_egress_gap`；平台侧**没有任何报错** | **§2.7**：不用就 `MCP_EXT_STDIO_ENABLED=false`；要用就在宿主侧限制容器出站（deny-list / 白名单代理），⚠️ 别整段拒 `172.16.0.0/12`（compose 默认网段在里面，会挡掉数据库） |
| **导出件里的图变成 `flowchart LR` 文字** | 部署没开 `ENABLE_PLAYWRIGHT` —— **不报错**，导出照常成功，只是图降级成源码 | **§2.9**：带 `ENABLE_PLAYWRIGHT=1` 重建三个服务；内存紧先加 swap |

---

## 8. 日常运维体检（`scripts/ops_check.py`）

六个检查项，每项独立判定，**有 ❌ 才退出码 1**（可直接接 cron / systemd）：

| 项 | 判据 | 阈值 |
|---|---|---|
| 证书 | 到期时间距今**剩余天数**（不是「握得上」） | `--cert-warn-days` 默认 15 |
| HTTPS | 真证书校验访问 `https://<host>/healthz` | 2xx/3xx = ✅ |
| 本机存活 | `--base-url`（默认 `http://127.0.0.1:8000`）`/healthz` | 无响应 ❌ / 5xx ⚠️ |
| 磁盘 | 项目根所在分区使用率 | `--disk-max-pct` 默认 85 |
| 备份新鲜度 | `backup_dir` 里最新 `meta_*` / `business_*` / `octoever-data_*` 的 mtime | `--backup-max-age-hours` 默认 36 |
| `.env` 键漂移 | `.env.example` 有、`.env` 没有的键（**只比键名，值一个字符都不读**） | 有缺失 = ⚠️ |

```bash
cd /opt/octoever
python3 scripts/ops_check.py --host huggingbe.cn
python3 scripts/ops_check.py --host huggingbe.cn --json   # 给告警系统

# cron：每天 8:00，只在失败时发信
0 8 * * * cd /opt/octoever && python3 scripts/ops_check.py --host huggingbe.cn >/tmp/ops_check.log 2>&1 || mail -s "OctoEver 体检失败" ops@example.com </tmp/ops_check.log
```

🔴 **在宿主机跑，⛔ 不要进容器跑**。脚本**纯标准库**（`import octoever` 一条都没有，
有用例钉着），宿主机不需要 venv。进容器会坏两项：

| 项 | 宿主机（推荐） | `docker compose exec` 进容器 |
|---|---|---|
| `.env` 键漂移 | 真比（文件在这儿） | ⏭️ **静默跳过** —— compose 用 `env_file` 注入环境变量，容器里**没有 `.env` 文件** |
| 备份新鲜度 | 看 `./backup` 卷 | 看 `/app/backup`（同一个卷，等价） |
| 磁盘 | 宿主机分区（真实） | 容器根文件系统 |

⚠️ `BACKUP_DIR` 在 compose 里钉成 `/app/backup`。宿主机上那个路径**不存在** ⇒ 脚本会
**自动回落到 `<仓库根>/backup`**（那正是卷的宿主机落点）；真要指别处用 `--backup-dir`。

🔴 **`urllib` 会读 macOS 的「系统代理」**（而 `curl` 不读），把 `127.0.0.1:8000` 也代理出去
⇒ 代理对回环地址返 **502** ⇒ 体检报「进程在但不健康」。脚本**默认直连**（`ProxyHandler({})`），
真在必须走代理的网络里才加 `--use-proxy`。⚠️ 遇到「curl 200 但体检 502」先怀疑这条。

📌 「本机存活」探的是 `/healthz`（**存活**），不是 `/api/v1/health`（深度健康，含 DB/chroma，
抖动多不适合当闹钟）。

---

## 9. 页面「刷新特别慢」怎么定位（`Server-Timing`）

服务端每个 HTTP 响应都带一条头（`middleware/timing.py`，纯 ASGI，不影响 SSE）：

```
Server-Timing: app;dur=1832.4
```

① **先分「慢在服务端还是慢在传」** —— 浏览器 DevTools → Network → 点开某个请求 →
**Timing** 面板底部直接显示 `app` 段。浏览器里也能读：

```js
performance.getEntriesByType('resource')
  .filter(e => e.name.includes('/api/'))
  .map(e => [e.name.split('/api/')[1], Math.round(e.serverTiming?.[0]?.duration)])
  .sort((a, b) => b[1] - a[1]).slice(0, 10)   // 本次会话最慢的 10 个接口
```

② **看服务端日志里有没有它自己承认慢**：

```bash
docker compose logs --since 10m octoever | grep 慢请求
# 慢请求 GET /api/v1/stats/bigscreen 1832ms → 200
```

阈值 `SLOW_REQUEST_MS = 1000`（`middleware/timing.py` 模块常量，**不是配置项**）。
只记 `/api/` —— 静态资源与 `/healthz` 不刷屏。

⚠️ 量的是 **TTFB**（到响应开始的时间），**不是流的总时长**：SSE 活几分钟是正常，
按总时长记会把每条流都算成慢请求。

🔴 若「服务端耗时很小、但页面还是很慢」⇒ 瓶颈在前端或请求数（例如启动时串行的
`/auth/me` → 文件未读 → 工具清单三轮，或大屏一次并发 12 个块），不在后端接口本身。

### 9.1 大屏的「是哪一块慢」

`/api/v1/stats/bigscreen` 的每个**真跑过**的块带一个 `ms` 字段（`denied` / 没开通的块
没有 —— 没取数就不该显示成 0ms）。浏览器 Network 里点开这条请求就能看到。

服务端日志另有一条汇总 + 单块超 1s 的告警：

```bash
docker compose logs --since 10m octoever | grep -E "全局大屏取数|大屏块慢"
# 全局大屏取数 tenant=default 块=9 块耗时合计=1420ms 最慢=nl2sql:902ms、crawl:174ms、extraction:49ms
# 大屏块慢 tenant=default 块=nl2sql 902ms
```

⚠️ `块耗时合计` 是**各块之和**，不是墙钟 —— 块是并发跑的（并发上界
`_BLOCK_CONCURRENCY = 6`），两者差得很远。判「这一屏为什么慢」看**最慢**那几块。

另两条已落地的取舍（2026-11-12）：

- **服务端缓存 60s**（`_BIGSCREEN_TTL`），**必须 ≥ 页面轮询 30s**（`bigscreen.html`
  的 `REFRESH_SECONDS`）—— 15s 时每一次自动刷新都打穿缓存，等于没有缓存。
  代价：屏上的数字最多迟 60s；「手动刷新」走 `fresh=true`，仍然实时。
- **概览与日趋势改走一条聚合 SQL**（`QueryHistoryStore.aggregate_overview` /
  `aggregate_daily`），分母统一为**全表**。默认 `HISTORY_MAX_ENTRIES=500` 时数字与
  之前**完全一致**；把它调到 1000/2000 以上时，以前会出现「命中率按最近 1000 条样本算、
  总问答数按全表算」两个分母、日趋势还会把记录多的那天补成 0（假 0），现在不会了。
  ⚠️ 对照口径：`top_tables` / `dialect_distribution` 仍是采样，未改。
- **`nl2sql` 块不再构建 `SemanticCache`**：它只调 `overview()`/`daily_trend()`，
  而建缓存要开 chroma 集合（进程内首次 ~600ms）。`StatsAggregator` 现在收的是
  **工厂**，只有 `/stats/dashboard` 的缓存统计才会真去建。排查时如果看到
  `nl2sql` 块仍然慢，那是历史表/元库的问题，不是缓存初始化。

---

## 附：速查命令

```bash
# 判断是否要重建
docker inspect octoever --format '{{.Created}}'
git log -1 --format='%ci' -- requirements.txt Dockerfile

# 对照 .env.example 看缺了哪些新增键（§2.5）
comm -23 <(grep -o '^[A-Z][A-Z0-9_]*' .env.example | sort -u) \
         <(grep -o '^[A-Z][A-Z0-9_]*' .env       | sort -u)

# 重建 + 升级 + 迁移（create_all 库形态，推荐顺序）
git pull
docker compose build octoever reranker asr && docker compose up -d
docker compose exec -T octoever python - <<'PY'
from octoever.models import Base, get_meta_engine
Base.metadata.create_all(bind=get_meta_engine())
print('ok')
PY
docker compose exec octoever sh -c 'cd /app && alembic stamp head'
curl -s localhost:8000/healthz
```
