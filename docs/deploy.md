# OctoEver 部署指南（从零开始）

> 最后更新：2026-10-07 | 适用版本：**git tag `v0.172.0`**
>
> 📌 已经在服务器上跑过一版、现在要**升级**（新代码 / 新依赖 / 数据库迁移，含「要不要重新打镜像」判定、
> `1050 already exists` 处理）→ 直接看 [server-upgrade-runbook.md](server-upgrade-runbook.md)。
> 本文档第 3 节末尾有一小块「升级才看」，那部分**从零部署时整段跳过**。

这份文档从**一台空机器**开始，手把手教你把这个系统跑起来。**不需要你会写代码**，只需要会复制粘贴命令、会编辑一个配置文件即可。

- 只想在本地电脑上先体验 → [第 1 部分](#1-本地快速体验无-docker)
- 要部署到服务器给别人用 → 直接跳到 [第 2 部分](#2-docker-生产部署逐步教程)

---

## 0. 开工前先搞懂三件事

### 0.1 两个数据库

OctoEver 其实会用到**两个数据库**，这是新手最容易搞混的地方，先花 1 分钟搞清楚：

| 名称 | 环境变量 | 用途 | 用什么数据库 |
|------|----------|------|--------------|
| **元数据库** | `META_DATABASE_URL` | 存 OctoEver **自己的**数据：用户账号、租户、审计日志、成本记录等 | **MySQL（生产推荐）**，本地开发可用 SQLite |
| **业务数据库** | `DATABASE_URL` | 存你**要查询的业务数据**（订单、用户、报表等），系统对它执行查询 | 任意：MySQL / PostgreSQL / SQLite / Oracle 等 |

打个比方：

- **元数据库** = 公司的「员工花名册」，记录谁是谁、有什么权限；
- **业务数据库** = 公司真正的「业务台账」，是你想用自然语言提问的数据。

两者完全独立，**不能填成同一个值**（即使地址相同，也应该用不同的库名区分开，避免表结构互相污染）。

> ⚠️ 最关键的一步就是 `META_DATABASE_URL`。它不填的话，登录会直接报错（因为用户数据没地方存）。很多「部署失败/登录不了」都是漏了这一项。
>
> ⚠️ **业务库不是严格只读**。NL2SQL 问数那一路确实是只读查询、不建表；但**爬虫采集**和**智能提取**会按你的配置往业务库里**建表、写结果表**（见 [architecture.md](architecture.md)）。给业务库账号授权时按这个前提来。

### 0.2 版本号怎么认（30 秒，但很坑）

这个仓库里**同时存在三套版本号**，而且**只有一套是活的**：

| 你在哪看到它 | 值 | 状态 |
|---|---|---|
| **git tag**（`git tag --sort=-v:refname \| head -1`） | `v0.172.0` | ✅ **唯一权威**，每发布一版打一个 tag，共 270 个 |
| `python -m octoever.main --version` / `./run.sh` 启动横幅 | `0.42.0` / `v1.0.0` | ❌ **冻结的旧常量**，最后一次跟随发布在 v0.42 前后 |
| [docs/versions/](versions/) 发布说明目录 | 停在 `v0.41.1` | ❌ 同一时期起就没再写过 |

**实际影响**：⛔ 别用 `--version` 或 `./run.sh` 的横幅判断你装的是哪一版。要确认服务器上跑的是哪一版，用：

```bash
git -C /opt/octoever describe --tags        # 例：v0.172.0
```

本文档以下所有「自 vX.Y 起」的说法，指的都是 **git tag** 这套编号。

### 0.3 七个容器各是干什么的

Docker 部署会起 **7 个容器**（compose 里还会看到一个被注释掉的 `postgres`，那是可选的，默认不用）：

| 容器 | 对外端口 | 干什么 | 缺了它行不行 |
|---|---|---|---|
| `octoever` | **8000** | 主应用（FastAPI + 全部前端页面） | ❌ 不行，它就是本体 |
| `reranker` | **8002** | Cross-Encoder 精排（RAG 检索质量） | ❌ 不行，RAG 没它不成立 |
| `asr` | **不发**（见下） | 语音输入转写（sherpa-onnx 侧车） | ✅ **可以** —— 是可选功能 |
| `sandbox` | **不发**（unix socket） | 代码沙箱：`run_python` 的执行体（network none + 只读根） | ✅ **可以** —— 不启用代码执行时它只是个空闲容器 |
| `chromadb` | 内部 | 向量数据库 | ❌ 不行，知识库/文档检索靠它 |
| `mysql` | 内部 | 元数据库 + 业务数据库**宿主** | ❌ 不行（除非你改用外部 MySQL） |
| `redis` | 内部 | 试抓预览快照缓存（纯 TTL，重启即清） | ✅ 可以，连不上自动降级 |

> 🔴 `asr` 有**两处刻意的例外**，别在调试时「顺手对齐」成 reranker 的样子：
> ① **不对外发端口** —— 它**没有任何鉴权**，唯一的调用方是同一个 compose 网络里的主进程；
>    开放到宿主等于给任何能碰到这台机器的人一个免费烧 CPU 的入口。
> ② **不在 `octoever` 的 `depends_on` 里** —— 它按设计**模型缺失也照常启动**（`/health` 回 503 + 原因）。
>    一旦写进 `condition: service_healthy`，权重没下载就会**让整个平台起不来** —— 语音输入没有资格阻塞启动。

---

## 1. 本地快速体验（无 Docker）

适合：只是想在自己电脑上看看效果、没接触过服务器。

**前置条件**：电脑装了 **Python 3.11+**（`pyproject.toml` 要求 `>=3.11`；`run.sh` 会去找 `python3.11` 这个可执行文件）和 Git。

```bash
# 1. 拉代码
git clone https://github.com/TanKingsley/octoever.git
cd octoever

# 2. 建虚拟环境（隔离依赖，避免污染系统环境）
python3 -m venv .venv
source .venv/bin/activate          # Windows 用: .venv\Scripts\activate

# 3. 安装依赖
pip install -e ".[docs]"

# 4. 复制配置模板
cp .env.example .env
```

> 💡 `.[docs]` 这个 extras 装的是 **PDF/Word/PPT 解析 + 扫描件 OCR**（`pymupdf` / `python-docx` / `rapidocr-onnxruntime` / `python-pptx`）。只想跑问数可以只装 `pip install -e .`，但知识库上传 PDF、智能提取读扫描件都会失败。
>
> 也可以交互式生成配置：`python -m octoever.main init`（会问你 LLM / 数据库几项，直接写出 `.env`，适合第一次接触）。

打开 `.env`，**至少改 4 项**（用任意文本编辑器）：

```ini
# 1) 元数据库 —— 本地体验先用 SQLite 文件即可，不用装 MySQL
META_DATABASE_URL=sqlite:///./data/octoever_meta.db

# 2) 业务数据库 —— 也先用 SQLite（系统自带的空库）
DATABASE_URL=sqlite:///./data/dev.db

# 3) LLM 的 API Key（去 DeepSeek/OpenAI 官网申请）
OPENAI_API_KEY=sk-你的Key
OPENAI_BASE_URL=https://api.deepseek.com/v1
LLM_PROVIDER=openai
SQL_GEN_MODEL=deepseek-chat
LIGHT_MODEL=deepseek-chat

# 4) JWT 密钥 —— 用下面命令生成，不填的话程序会拒绝启动
JWT_SECRET=粘贴生成的随机字符串
```

生成 JWT 密钥的命令：

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

> 🔴 **非 Docker 本地跑，有一行 `.env` 必须处理**：`.env.example` 里的
> `MCP_EXT_STDIO_ENV` 把 `HOME` 钉在 **`/app/data/mcp-home`** —— 那是**容器里的路径，本地根本不存在**。
> 接外部工具（stdio MCP）时子进程会拿不到可写的 HOME。
> 两种改法任选：把 `HOME` 换成本机一个**可写目录**，或者**整行删掉**
> （删掉/留空 = 回落到系统临时目录，功能不受影响，只是下载的包重启后要重下）。

然后启动：

```bash
./run.sh
# 等价于: PYTHONPATH=src python -m octoever.main
```

`run.sh` 除了主应用，还会**自动拉起两个侧车**（并在这条命令退出时一起关掉）：

- **Reranker（8002）** —— 首次会从 HF 镜像下载 ~1.1GB 的 `bge-reranker-base`，最多等 120 秒；
- **ASR（8003）** —— 见下。⚠️ 它的就绪判据读的是 `/health` 里的 `ready` 字段，**不只看进程还活着**（本服务「模型载入失败也照常启动」，光看进程会误判）。

看到日志后，浏览器打开 **http://localhost:8000**，用下面账号登录（首次登录会强制改密码）：

- 管理员：`admin` / `@staticpw110`
- 访客：`test` / `Aa123456`

> 💡 首次启动会自动创建元数据库表（`init_meta_db` → `create_all`），也会自动创建上面两个默认账号。业务数据库 `dev.db` 如果不存在，需要你自己往里面导入业务数据。
>
> 💡 **Redis 可选**（试抓预览快照缓存等）：本地体验**不用装**——`REDIS_URL` 连不上或留空只会关闭该缓存，其余功能不受影响。想体验缓存时：`brew install redis && redis-server`，`.env` 里 `REDIS_URL` 保持默认 `redis://127.0.0.1:6379/0` 即可。
>
> 💡 **语音输入（ASR）默认不可用**，且这是**预期**的：模型权重不在仓库里（见 [第 2 部分第 8 步](#第-8-步可选启用语音输入asr)），本地启动时 `run.sh` 会明确告警一句「ASR 未就绪 —— 语音输入不可用」，**其余功能完全不受影响**。

**停止**：终端里 `Ctrl+C`。

---

## 2. Docker 生产部署（逐步教程）

> 目标：`https://你的域名` → Nginx(HTTPS) → OctoEver + ChromaDB + Reranker（+ 可选 ASR）

下面每一步都给你命令，照着敲就行。整个流程约 30~60 分钟（大部分时间在下载依赖）。

### 前置准备清单

| 准备项 | 说明 | 是否必需 |
|--------|------|----------|
| 云服务器 | Ubuntu 22.04 / 24.04，**建议 4 核 8G 起步**（见下方预算说明） | ✅ 必需 |
| 域名 | 指向服务器 IP（备案按需，中国大陆服务器通常需要） | 建议 |
| LLM API Key | DeepSeek / OpenAI 等，需要一个能访问的模型接口 | ✅ 必需 |
| MySQL | compose 已内置 MySQL 容器（`mysql:8.0`），**无需单独安装** | ✅ 一键部署 |
| 业务数据库 | 你要查询的那份数据（MySQL/PG/...），需自行导入到容器里的 MySQL | ✅ 必需 |
| ASR 模型权重 | **只有想用语音输入才需要**，~74MB，不在仓库里，要手动放进去 | 可选 |

> ⚠️ **内存为什么从「2 核 4G」抬到「4 核 8G」**：七个容器的内存上限加起来是
> **1.5 + 1.5 + 0.75 + 0.5 + 1 + 0.5 + 0.125 ≈ 5.9 GB**，再加上宿主系统本身，4G 的机器会持续吃 swap。
> 这些是 compose 里写死的 `deploy.resources.limits`（**想省内存得改 compose，不是改 `.env`**）：
> 主应用 1.5G（embedding + torch 常驻 ~520M，OCR 处理扫描件时峰值会冲破 512M 被 OOM kill）、
> reranker 1.5G（常驻 ~757M + 首次加载 1.1GB 模型）、chromadb 1G（HNSW 索引常驻约向量体积 2~3 倍）、
> mysql 512M、asr 768M、redis 128M、sandbox 512M（空闲 ~35MB，跑一次 pandas 150–250MB）。

---

### 第 1 步：登录服务器 + 安装 Docker

```bash
ssh root@你的服务器IP

# 一键安装 Docker + Docker Compose
curl -fsSL https://get.docker.com | bash
sudo usermod -aG docker $USER

# 退出重新登录，让 docker 权限生效
exit
ssh root@你的服务器IP

# 验证安装成功
docker --version
docker compose version
```

---

### 第 2 步：拉取代码

```bash
cd /opt
git clone https://github.com/TanKingsley/octoever.git
cd octoever

# 确认拿到的是哪一版（别用 --version，那是个冻结的旧常量，见 0.2）
git describe --tags
```

---

### 第 3 步：准备 MySQL（一键部署，无需单独安装）

MySQL 已经**内置在 `docker-compose.yml` 里**了，`docker compose up -d` 时会自动拉取 `mysql:8.0` 镜像并启动，**不需要你手动装 MySQL**。

它负责两件事：

1. **元数据库** `octoever_meta` —— 首次启动自动创建（`MYSQL_DATABASE` 已配好），表结构由 OctoEver 启动时自动 `CREATE TABLE`（幂等）。
2. **业务数据库** —— 容器只是「承载」，**你的业务表和数据要自己导入一次**。仅做 NL2SQL 问数时是**只读查询、不建表**；但若使用了**爬虫采集 / 智能提取并落库**，OctoEver 会按采集/提取配置自动往业务库建表、写结果表（见 [architecture.md](architecture.md)），业务库不是严格只读。

业务库数据迁移有**两种方式**，任选其一：

**方式一：迁移脚本（推荐，省得手敲）**

项目自带 [scripts/migrate_business_db.sh](../scripts/migrate_business_db.sh)，封装了 `mysqldump` 导出 + `docker compose` 导入。在你的**本地电脑**（有业务库数据的那台）执行：

```bash
# 一键：本地导出 → scp 上传 → 服务器端导入（需要能 SSH 到服务器）
export SRC_MYSQL_PASSWORD='本地MySQL密码'
export DST_MYSQL_PASSWORD='服务端MySQL容器root密码'
export SSH_HOST='服务器IP'
./scripts/migrate_business_db.sh push anti_fraud_case anti_fraud_case
```

如果不想一键（本地和服务器传文件要经过你），拆成两步更稳：

```bash
# ① 本地导出
export SRC_MYSQL_PASSWORD='本地MySQL密码'
./scripts/migrate_business_db.sh dump anti_fraud_case   # 生成 anti_fraud_case_xxx.sql

# ② 传到服务器
scp anti_fraud_case_*.sql root@服务器IP:/opt/octoever/

# ③ 在服务器上导入
cd /opt/octoever
export DST_MYSQL_PASSWORD='服务端MySQL容器root密码'
./scripts/migrate_business_db.sh load anti_fraud_case anti_fraud_case_*.sql
```

**方式二：手动两条命令**（等价，脚本内部就是干这个）

```bash
# ① 在 MySQL 容器里创建你的业务库（库名自定）
docker compose exec -T mysql mysql -uroot -p'你的密码' \
  -e "CREATE DATABASE IF NOT EXISTS anti_fraud_case CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"

# ② 把数据导入进去（从宿主机文件）
docker compose exec -T mysql mysql -uroot -p'你的密码' anti_fraud_case < dump.sql
```

> 💡 如果你**只想先跑起来看效果**，可以先跳过业务库导入——元数据库 + 默认账号能正常登录，只是查询业务数据时会提示「表不存在」。

---

### 第 4 步：配置 .env（核心步骤）

```bash
# 生成两个随机密钥（一个是 JWT，另外两个是加密密钥，用途见下）
python3 -c "import secrets; print(secrets.token_hex(32))"

# 复制模板并编辑
cp .env.example .env
nano .env
```

下面是**生产环境最小可用配置**，直接照着改（`#` 开头的行是注释，可删）：

```ini
# ============ 必填：MySQL root 密码（compose 内置 MySQL 容器用） ============
# 设成你自己的强密码，与下面两个数据库 URL 里的密码保持一致
MYSQL_ROOT_PASSWORD=你的强密码

# ============ 必填：元数据库 ============
# OctoEver 自己的数据（用户/租户/审计）。主机名固定用服务名 `mysql`。
META_DATABASE_URL=mysql+pymysql://root:你的强密码@mysql:3306/octoever_meta

# ============ 必填：业务数据库（你要查询的数据） ============
# 同样落在 compose 的 MySQL 容器里；库名就是你在第 3 步 CREATE DATABASE 的名字。
DATABASE_URL=mysql+pymysql://root:你的强密码@mysql:3306/你的业务库名

# ============ 必填：LLM ============
LLM_PROVIDER=openai
OPENAI_API_KEY=sk-你的APIKey
OPENAI_BASE_URL=https://api.deepseek.com/v1
SQL_GEN_MODEL=deepseek-chat
SQL_GEN_MODE=direct
LIGHT_MODEL=deepseek-chat

# ============ 必填：安全 ============
# 上面生成的随机字符串，32 字符以上。不填/用默认值都会拒绝启动
JWT_SECRET=粘贴生成的随机字符串

# ============ 必填：域名 / 访问来源 ============
# 改成你的域名（用 IP 就写 http://你的IP）
CORS_ORIGINS=https://你的域名

# ============ 必填：放在 Nginx 后面时（🔴 漏了会有具体故障，见下） ============
# ① 反代 IP —— 不填的话后端**不信任** X-Forwarded-Proto，邀请链接会生成成
#    http://0.0.0.0:8000 而不是 https://你的域名
FORWARDED_ALLOW_IPS=172.17.0.1
# ② 限流用的可信代理 IP（同上，不填则所有客户端塌缩成代理 IP 共用一个配额）
RATE_LIMIT_TRUSTED_PROXIES=172.17.0.1
# ③ 🔴 MCP 允许的 Host —— 必须**逐个列举**你的对外域名。SDK **不支持通配符**，
#    写 "*" 一个都匹配不上 ⇒ 所有外部工具调用一律 421。
#    标准 443 端口只写裸域名；用非标准端口访问才要再加一条 `你的域名:端口`。
MCP_ALLOWED_HOSTS=127.0.0.1,localhost,127.0.0.1:8000,localhost:8000,你的域名

# ============ 可选但推荐 ============
EMBEDDING_PROVIDER=local
EMBEDDING_MODEL=BAAI/bge-small-zh-v1.5
RERANKER_SERVICE_URL=http://reranker:8002
ALLOW_EXECUTION=true

# 与 JWT_SECRET 解耦的独立加密密钥（留空会回退到「用 JWT 密钥带盐派生」，
# 那样泄漏 JWT 密钥就**连带**泄出下面这两样东西；生产建议各设一个 ≥32 字符随机串）
# EMAIL_ENCRYPTION_KEY=          # 设置页里 SMTP 密码的加密
# CRAWL_CONTENT_ENCRYPTION_KEY=  # 采集源「正文压缩加密落库」的密钥
#                                # ⚠️ 这个要**长期锁定**：换钥 = 旧正文永远解不开
```

关键点说明：

- **`MYSQL_ROOT_PASSWORD`**：compose 里 MySQL 容器的 root 密码，**只对首次启动生效**（数据落盘在 `data/mysql`，改密码要重建数据卷或进容器改）。必须与 `META_DATABASE_URL` / `DATABASE_URL` 里的密码一致。
- **`META_DATABASE_URL`**：主机名用服务名 `mysql`（compose 内网 DNS 自动解析，不能用 `127.0.0.1`，那是容器自己）。元库 `octoever_meta` 由 MySQL 容器首次启动自动创建。
- **`DATABASE_URL`**：库名填你在第 3 步 `CREATE DATABASE` 建的那个业务库名。
- **`JWT_SECRET`**：不填的话程序启动时会打印 `❌ JWT_SECRET 仍为默认开发密钥...` 然后退出，这是**故意**的安全保护，不是 bug。
- **`FORWARDED_ALLOW_IPS`**：🔴 **这条现在是「不填就关」**（`main.py:800` 的 `proxy_headers=bool(settings.forwarded_allow_ips)`）。老文档说「v0.25.x 起默认开启」，**那个说法已经作废了** —— 现在默认**不信任**任何 `X-Forwarded-*`，这是刻意的：`forwarded_allow_ips="*"` 会让任意客户端伪造 XFF 绕过每 IP 限流。经 Nginx 部署时填**代理的 IP**（容器网络下通常是 `172.17.0.1`，可用 `docker network inspect` 确认）。
- **`MCP_ALLOWED_HOSTS`**：🔴 只要你要用**外部工具 / MCP 网关**，就必须把对外域名（以及**带端口的形式**，如 `你的域名:443`）加进去。漏了不是报错而是**静默全 421**，界面上表现为「工具怎么都连不上」。
- **这三条会自检**（P0-6）：服务启动时从 `CORS_ORIGINS` 推出"对外来源"，若它是域名而
  `FORWARDED_ALLOW_IPS` 为空、或该域名不在 `MCP_ALLOWED_HOSTS` 里，日志里会打 **critical**；
  `TEST_AUTH_BYPASS=1` 同样报 critical。⚠️ 它**只报不拦**（拦会误伤本地开发），
  所以**启动日志不是唯一出口**：超管「生产就绪度」横幅会常驻这一项（扫码不会滚走）。
- **`RERANKER_SERVICE_URL`**：Docker 部署下固定写 `http://reranker:8002`（容器间用服务名互通）。
- **`REDIS_URL`**：**通常不用配**——compose 已内置 `redis` 容器并自动注入 `redis://redis:6379/0`。仅当改用外部 Redis 实例时才在这里覆盖。
- **`MCP_EXT_STDIO_ENV`**：⚠️ **Docker 部署下保持出厂值不动**（它把 `HOME` 钉到数据卷、把 npm/uv 下载源钉到国内镜像）。只有**非 Docker 部署**才需要改它（见 [第 1 部分](#1-本地快速体验无-docker)）。
- 其他所有可选配置项的含义，参考 [.env.example](../.env.example) 里的注释（每一段都写了「不填会怎样」）。

---

### 第 5 步：构建 + 启动

```bash
# 首次构建镜像（约 5~10 分钟，要下载 PyTorch + 模型）
# ⚠️ 这一条会**连 `sandbox` 一起构建**（它没有 profiles，属于默认服务）。沙箱镜像要装
#    pandas/numpy ⇒ compose 已默认走清华源（`SANDBOX_PIP_INDEX_URL`，见 yml 注释）；
#    要改用别的源：SANDBOX_PIP_INDEX_URL=https://pypi.org/simple docker compose build
docker compose build

# 关键：放开 data 目录写权限（容器以非 root 用户 octoever 运行，否则会 Permission denied）
mkdir -p data
chmod -R 777 data

# 启动所有服务（后台运行）
docker compose up -d

# 看是否都起来了
docker compose ps

# 看主服务日志（确认没有报错、JWT 校验通过）
docker compose logs octoever --tail 50
```

**`docker compose ps` 应该看到 7 行**。逐个确认：

| 容器 | 期望状态 | 不是这个怎么办 |
|---|---|---|
| `octoever` | healthy | 看 `docker compose logs octoever` |
| `reranker` | healthy | 首次要下载 ~1.1GB 模型，**给到 10 分钟**（健康检查已放宽到 `start_period: 300s`） |
| `chromadb` / `mysql` / `redis` | healthy | 看各自日志 |
| `asr` | **`unhealthy` 是正常的** | 见下 |
| `sandbox` | **`running`（没有 healthcheck，这是正常的）** | 看 `docker compose logs sandbox`；跑 §第 10 步的 `ping()` |

> 🔴 **`asr` 显示 `unhealthy` 不是故障**，只要它的 `/health` 回的是 503 而非超时，就说明「进程活着、模型没放」。
> 这是**设计**（见 0.3 那两处例外）：语音输入是可选功能，没有资格阻塞启动。
> 想让它 healthy → 走 [第 8 步](#第-8-步可选启用语音输入asr)。
>
> ⚠️ 这条 `healthcheck` 的作用是**给人看**（`docker compose ps` 一眼看出语音能不能用），
> **不是给编排用的** —— 它刻意不在任何 `depends_on` 里。

> Reranker 容器首次启动会自动下载约 1.1GB 的模型，需要几分钟。日志里看到 `模型加载成功` 才算就绪。

---

### 第 6 步：首次登录 + 修改密码

在服务器上先验证服务正常：

```bash
curl http://127.0.0.1:8000/api/v1/health
# 返回 {"status":"ok",...} 就对了
```

然后用浏览器打开 `http://你的服务器IP:8000`，登录：

- 账号：`admin`，密码：`@staticpw110`

**首次登录会强制要求改密码**（这是安全设计）。改完密码后，建议顺手把 `test` 访客账号也登录一次改掉密码，或在管理后台禁用它。

---

### 第 7 步：配置 Nginx + HTTPS（对外访问）

OctoEver 用到了 **SSE 流式响应**（查询结果实时推送），Nginx 配置必须关掉缓冲，否则前端会「一直转圈没结果」。

```bash
sudo apt install -y nginx
sudo nano /etc/nginx/sites-available/octoever
```

粘贴以下配置（把 `你的域名` 换成真实域名）——**完整 HTTPS 版**，含 80→443 强制跳转：

```nginx
# ══════════ HTTP(80) —— 强制跳转到 HTTPS ══════════
server {
    listen 80;
    server_name 你的域名;
    # 放行 ACME 证书验证请求，其余一律 301 到 https
    location /.well-known/acme-challenge/ {
        root /var/www/certbot;
    }
    location / {
        return 301 https://$host$request_uri;
    }
}

# ══════════ HTTPS(443) —— 主入口 ══════════
server {
    # http2 直接并入 listen（兼容旧版 Nginx 1.18/1.24；新版 1.25+ 也可用）
    listen 443 ssl http2;
    server_name 你的域名;

    # SSL 证书（certbot 签发后自动生成这个路径）
    ssl_certificate     /etc/letsencrypt/live/你的域名/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/你的域名/privkey.pem;

    # 上传文档/图片限制 50M（OCR、附件上传用）
    client_max_body_size 50m;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;   # ← HTTPS 关键，后端靠它认协议

        proxy_buffering off;           # ← SSE 必须关掉缓冲，否则前端一直转圈
        proxy_cache off;
        proxy_read_timeout 3600s;      # ← 长查询/流式不超时
        proxy_http_version 1.1;
        proxy_set_header Connection "";
    }
}
```

启用并重载：

```bash
sudo ln -sf /etc/nginx/sites-available/octoever /etc/nginx/sites-enabled/
sudo nginx -t          # 测试配置语法
sudo systemctl reload nginx
```

签发 HTTPS 证书（免费，自动续期）：

```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d 你的域名
```

完成后浏览器访问 `https://你的域名` 即可。

> ⚠️ **HTTPS 部署必须配套做好的 4 件事**（否则链接/邀请/外部工具会出错）：
> 1. **`.env` 里配 `FORWARDED_ALLOW_IPS=代理IP`** —— 后端只有在这一项非空时才 `proxy_headers=True` 去信任 `X-Forwarded-Proto`，这样生成邀请链接才会用 `https://你的域名` 而不是 `http://0.0.0.0:8000`。**不填就是错的**（旧版本曾默认开启，现在已改成默认关闭，见第 4 步说明）。
> 2. **`.env` 的 `CORS_ORIGINS` 改成你的 https 域名**，例如 `CORS_ORIGINS=https://你的域名`。不要留 `*`（后端启动会告警）。
> 3. **`.env` 的 `MCP_ALLOWED_HOSTS` 加上你的域名**，否则外部工具/MCP 网关的请求一律 **421**。
> 4. **重新构建并重启**：改了 `.env` 和依赖后 `docker compose restart octoever`（源码改动会自动挂载生效）。

---

### 第 8 步（可选）：启用语音输入（ASR）

**不做这一步，前面 7 步跑出来的系统完全可用**，只是「语音输入」那个麦克风按钮会提示未就绪。想做就照下面来。

模型权重**不在仓库里**（`data/models/` 被 `.gitignore` 忽略），要手动放一次：

```bash
cd /opt/octoever

# 1. 下载模型包（~74MB）
REL=https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models
curl -fL -o m.tar.bz2 $REL/sherpa-onnx-paraformer-zh-small-2024-03-09.tar.bz2
tar xjf m.tar.bz2

# 2. 改名成 .env 里 ASR_LOCAL_DIR 期望的那个目录名（目录名 = release asset 名）
mkdir -p data/models
mv sherpa-onnx-paraformer-zh-small-2024-03-09 data/models/paraformer-zh-small
rm m.tar.bz2

# 3. 重启侧车让它载入
docker compose restart asr
docker compose ps asr          # 这次应该是 healthy
```

验证一下真的就绪了（**未就绪时 `/health` 回 503，所以 `-sf` 会失败**，这正是我们要的判据）：

```bash
docker compose exec asr curl -s http://localhost:8003/health
# 期望：ready=true
# 若是 503 + 一个 error 字段，就是模型没放对位置
```

要换模型就改 `.env` 的 `ASR_MODEL_KIND`（`paraformer` 默认无标点 / `sense_voice` 自带标点但多 ~307MB / `zipformer_ctc`），
同时把对应目录放到 `data/models/` 下。⚠️ 模型是**载入期**加载的 —— 改配置必须 **重启进程**，不能热切。

> ⚠️ **两条边界**（别按「这个功能能用了」理解成「可以上线了」）：
> - **真实语音零验证**：选型时的全部数据来自 TTS 合成音，干净得不真实。本仓的记录已注明「足以支持内存选型，**不足以支持上线**」。
> - **模型缺失不阻塞启动**是刻意的 —— 所以 `asr` 一直 `unhealthy` 也不会有任何东西来提醒你（除了 `docker compose ps` 那一行）。

### 第 9 步（可选）：启用报告出图（Mermaid）

**不做这一步，系统完全可用** —— 导出 Word / PDF / PPT 时，正文里的 Mermaid 代码块会
**按源码原样保留**成代码块：不报错、不丢内容，只是没有图。想要图就照下面来。

出图和爬虫的 JS 渲染**共用同一个开关** `ENABLE_PLAYWRIGHT`（复用同一份 chromium，
⛔ 不额外装 mermaid-cli —— 那会再拉一份重复的浏览器）：

```bash
cd /opt/octoever
ENABLE_PLAYWRIGHT=1 docker compose build octoever reranker asr
docker compose up -d
```

验证（期望 `True`）：

```bash
docker compose exec octoever python -c \
  "from octoever.utils.mermaid_render import available; print(available())"
```

⚠️ **内存**：chromium 常驻约 150–300MB。2 核 4G 的机器**先加 2G swap**。
失败怎么判、怎么回退，见 [server-upgrade-runbook.md](server-upgrade-runbook.md) §2.9。

### 第 10 步（可选）：启用代码执行沙箱（`run_python`）

**这一步只讲"开通"，容器本身第 5 步已经起来了** —— `sandbox` 没有 `profiles`，
是默认服务之一（第 5 步的 `docker compose build` / `up -d` 都已经带上它）。

**不给任何空间开通，系统完全可用** —— 智能调度里没有「执行代码」这个工具。开通了也**仍然默认关**：
沙箱跑起来只是"有能力"，还要超管在 `/user` → 「空间管理」tab 里**逐个空间勾「代码执行」**
才真正开通（缺键 = 关，只有字面 `True` 才算）。两件事别混。

```bash
cd /opt/octoever

# 1. 如果第 5 步没建过（或改了 sandbox/Dockerfile）才需要构建：
#    compose 默认走清华源；直连 pypi.org 会在 numpy 那一步报
#    `Could not find a version ... (from versions: none)`（是拉不到，不是冲突）
docker compose build sandbox
docker compose up -d sandbox

# 2. 🔴 如果这次同时升级了主服务（compose 新增了 sandbox_run 命名卷），
#    主容器必须**重建**才挂得上那个卷 —— restart 不行，会一直回「沙箱没有启动」
docker compose up -d octoever
```

四条边界逐条验证（前一条是连通性，后三条是**安全边界**，每条都应当"失败"）：

```bash
# ① 主服务能不能连上（期望 {'ok': True, 'pong': True, 'v': 1, 'pid': ...}）
docker compose exec octoever python -c \
  "import asyncio; from octoever.agent.sandbox import ping; print(asyncio.run(ping()))"

# ② 断网：应非 0 退出（network_mode: none，容器里根本没网卡）
docker compose exec sandbox python -c \
  "import socket; socket.create_connection(('1.1.1.1', 80), timeout=2)"

# ③ 只读根：应非 0 退出（Errno 30 Read-only file system）
docker compose exec sandbox python -c "open('/.probe','w').write('x')"

# ④ 内存：1GiB > 512M 上限 ⇒ MemoryError 或进程被 OOM 杀，应非 0 退出
docker compose exec sandbox python -c "x = bytearray(1024**3)"

# ⑤ ④ 之后**再跑一次 ①**：确认沙箱主进程还活着（OOM killer 理论上可能误杀它；
#    容器是 restart: unless-stopped，真被杀了会自愈，但值得看一眼）
```

开通给某个空间（不需要重启）：`/user` → 「空间管理」→ 某空间「编辑」→ 勾「代码执行」→ 保存，
徽章变「已开通」。模型**下一次运行**才会看到这个工具（在途任务不受影响）。

> 🔴 **四条边界别顺手放开**（理由写在 `docker-compose.yml` 的沙箱段）：
> `network_mode: none`（连不出去）、`read_only: true` + 仅 `/work` `/tmp` 两个 tmpfs、
> 512M / 1 CPU / pids 64、**单并发**（客户端用跨进程 `flock` 排队，最多等 20s）。
> ⛔ 别把 pandas/numpy 装进主镜像；⛔ 别改 `privileged`；⛔ 别为"跑快点"加并发。
>
> **代价**：空闲 ~35MB；跑一次 pandas 150–250MB。2 核 4G 的机器它和其余 6 个容器抢内存，
> 所以上限刻意压在 512M。
>
> **降级**：沙箱没起 / 忙 / 超时 ⇒ 工具回一句原因（「沙箱没有启动」等），
> **不会**让整个对话崩掉，模型会换路。

升级注意：
- 改 `src/octoever/agent/sandbox_server.py` ⇒ `docker compose restart sandbox`（源码只读挂载）；
- 改 `sandbox/Dockerfile` 或 compose 里的沙箱服务 ⇒ `docker compose build sandbox && docker compose up -d sandbox`；
- `sandbox_run` 命名卷只放 unix socket，不存业务数据；`docker compose down`（不带 `-v`）会保留它。

---

## 3. 日常运维

### 更新代码

```bash
cd /opt/octoever
git pull
docker compose up -d        # 重新应用配置（源码已挂载，秒级生效）
```

> `docker-compose.yml` 里配了 `./src:/app/src:ro` 源码只读挂载，**改代码不用重建镜像**。只有以下情况才需要重建：
> - `pyproject.toml` / `requirements.txt` 新增了依赖；
> - `Dockerfile` 有改动；
> ```bash
> docker compose build --no-cache && docker compose up -d
> ```
>
> 🔴 **`docker compose up -d` 不能换成 `restart`**：compose 文件新增/改动**挂载卷**时
> （例如 `v0.206.0` 给主服务加了 `sandbox_run:/run/sandbox`），`restart` 只是重启旧容器、
> **新卷挂不进去**，主服务会一直回「沙箱没有启动」。只有 `up -d` 才会按新配置重建容器。

### 查看日志

```bash
docker compose logs -f octoever      # 主服务，Ctrl+C 退出
docker compose logs -f reranker      # 精排服务
docker compose logs -f asr           # 语音输入侧车
docker compose logs -f chromadb      # 向量库
```

### 备份数据

项目自带一键备份脚本 [scripts/backup_data.sh](../scripts/backup_data.sh)，同时备份：
- **`data/` 目录**（历史、标注、对话、任务链、租户数据、ChromaDB 向量索引、模型缓存）
- **MySQL 元数据库 `octoever_meta`**（用户账号、权限、审计、成本记录）

```bash
# 一次性备份（默认输出到 ./backup/）
./scripts/backup_data.sh

# 备份到指定目录，并带上 MySQL 密码以同时导出元数据库
MYSQL_PASSWORD='你的密码' ./scripts/backup_data.sh /opt/octoever-backup
```

**建议配置 cron 每日自动备份**（每天凌晨 3 点，保留最近 14 份，自动清理）：

```bash
crontab -e
# 加入这一行（注意把 /opt/octoever 换成你的实际项目路径）
0 3 * * * cd /opt/octoever && MYSQL_PASSWORD='你的密码' ./scripts/backup_data.sh /opt/octoever-backup >> /opt/octoever-backup/backup.log 2>&1
```

> 备份恢复：解包 `octoever-data-*.tar.gz` 到项目目录（`tar xzf ... -C /opt/octoever`），SQL 用 `docker compose exec -T mysql mysql octoever_meta < 你的.sql` 导回。恢复前请先停掉 octoever 服务。

### 停止 / 重启

```bash
docker compose restart octoever      # 重启单个服务
docker compose restart asr           # 重启侧车（改了 ASR_* 配置后要这样）
docker compose restart sandbox       # 重启沙箱（改了 sandbox_server.py 后要这样）
docker compose down                  # 停止全部（数据保留）
docker compose up -d                 # 再次启动
```

---

### ⬆️ 升级才看：数据库表有新增时怎么处理（从零部署**整段跳过**）

> 下面这一块是给**已经在跑的部署**看的：新版本往元数据库加了表/列，你该怎么收敛。
> 第一次装机器的人按第 2 节走完就行 —— **`init_meta_db()` 的 `create_all` 会把表一次建全，全新部署完全不需要 alembic**。
> 完整的升级流程（含「要不要重新打镜像」判定、`stamp head` 误操作的救法）见
> [server-upgrade-runbook.md](server-upgrade-runbook.md)。

**先判断你的元数据库是哪种管理模式：**

```bash
# 有返回结果（存在 alembic_version 表）= 方式 B；无返回 = 方式 A
docker compose exec mysql mysql -uroot -p"$(grep '^MYSQL_ROOT_PASSWORD=' .env | cut -d= -f2)" octoever_meta -e "SHOW TABLES LIKE 'alembic_version';"
```

**方式 A：无 `alembic_version` 表（create_all 自动建表模式）**

无需 alembic，重启即自动补建新表（`init_meta_db()` 的 create_all 只建缺失表，不动已有数据）：

```bash
cd /opt/octoever
git pull
docker compose restart octoever
```

> ⚠️ 这种模式下**不要**跑 `alembic upgrade head`：它会把全部迁移从头重放，撞上已存在的表直接报 `(1050, Table 'xxx' already exists)`。
> 如果不小心跑失败过，会留下一个**空**的 `alembic_version` 表，导致 create_all 被跳过、新表建不出来。需先删掉它再重启：
> ```bash
> docker compose exec mysql mysql -uroot -p"$(grep '^MYSQL_ROOT_PASSWORD=' .env | cut -d= -f2)" octoever_meta -e "DROP TABLE IF EXISTS alembic_version;"
> ```

> 🆕 **2026-11-06 起，两种方式都适用**：`data_assets` / `data_lineage_edges` / `api_key_usage` /
> `semantic_revisions` 四张表也挂进了 `init_meta_db()` 的幂等兜底 —— 缺表会在**启动时自动补建**，
> 不用再手写 SQL。但这是**逐表挂的**：以后新增的表仍然要么同批加一条 `ensure_*`，要么走方式 B 的迁移。
> `alembic_version` 存在的库 `create_all` 永远被跳过，这条缝不会自己合上。

**方式 B：有 `alembic_version` 表（alembic 管理 schema）**

> 🔴 **先看版本号是不是真等于 head，别只看「表在不在」**：`alembic current` 落后于
> `alembic heads` 时，直接 `upgrade head` 会撞 `1050` / `1060`（迁移文件里没有存在性守卫）。
> 生产服务器 2026-11-06 就是这种「版本表在、但落后 3 个月」的形态，处理见
> [server-upgrade-runbook.md](server-upgrade-runbook.md) §4.6 末节。

迁移文件在项目根 `alembic/`（不在挂载的 `src/` 里），需先重建镜像把它打进容器，再升级：

```bash
cd /opt/octoever
git pull
docker compose build                       # 把新迁移文件 COPY 进镜像（依赖层已缓存，只需几秒）
docker compose run --rm octoever alembic upgrade head   # 建新表
docker compose up -d
```

跑完再访问看板。漏跑不报错，但新功能（看板缓存）会静默失效回退为每次直查。

> ⚠️ 迁移的链尾现在是 **`a4d1b7c2e9f3`**（2026-11-06，共 84 条；用
> `docker compose run --rm octoever alembic heads` 确认，**每次升级都以它为准**；
> **别按文件名排序猜** —— 迁移是一条图上的链，字典序最大的 `f6a7b8c9d0e1` 并不是链尾），中间包含
> 智能调度（agent）的一批表：`agent_turns` / `agent_tasks` / `agent_attachments` /
> `agent_eval_sets` / `agent_eval_cases` / `agent_eval_runs` / `agent_eval_items` 等。
> `create_all` 能补建**缺失的表**，但**永远不改主键 / 列类型 / 索引** —— 所以下面这类改动必须走 alembic。

#### 历史上几个「`create_all` 复现不了」的版本（老部署对照用）

<details>
<summary><b>点开看 v0.87.1 / v0.89.0 / v0.91.0 / v0.97 / v0.98 那几笔</b>（新装机器不需要）</summary>

**⚠️ v0.87.1 的迁移属于「`create_all` 复现不了」的那一类 —— 上面两种方式都不能照抄：**

`alert_channels` 由 `PRIMARY KEY (type)` 改为 `PRIMARY KEY (id)`（迁移 `b1c2d3e4f5a6`）。
原因：旧结构下**全库每种渠道只能存在一行**，第二个租户打开「告警通知」必然报错。

`create_all` **只建缺失的表**，永远不改主键/列类型/索引。所以：

- **方式 A（重启自动补表）对你的库无效** —— 重启不会动 `alert_channels` 的主键，
  而新代码要读 `id` / `owner_user_id` 两列 → 告警模块直接报错。
- **方式 B（`alembic upgrade head`）方向是对的**，但前提是库里的迁移版本号与实际结构一致。
  若版本号停在旧位置、而库结构早已被 create_all 补齐（本仓库常见形态），
  直接 upgrade 会撞 `1050 already exists` / `1060 Duplicate column`。

正确顺序（含验证命令与「已经误跑过 `stamp head` 怎么救」）见
[server-upgrade-runbook.md](server-upgrade-runbook.md) §4.6。

**⚠️ v0.89.0 的迁移 `c2d3e4f5a6b7`（告警受众 P2）虽是「含删列」的一类，但守卫齐全，照上面任一方式收敛都不会缺列：**

| 这一笔做的事 | 漏跑会怎样 |
|---|---|
| 建 `alert_subscriptions`（订阅表） | 启动时 `create_all` 会补建 ✅ |
| `alert_rules` / `cost_models` 各加 `audience` | 有运行期 `ensure_*_audience_column` 兜底（启动即 ALTER），迁移那步也带自省守卫 ✅ |
| `alert_rules` 删 `recipients`（空壳字段） | **跳过无害** —— 模型已不引用该列，留着不报错 ✅ |

所以这笔**先重启还是先 upgrade 都行**（两侧都幂等）。唯一的遗留是：只重启不 upgrade 时
`recipients` 残留列会留在库里，以及 `alembic_version` 会停在 `b1c2d3e4f5a6`；
想彻底对齐就在**重建镜像之后**补跑一次方式 B。详见
[server-upgrade-runbook.md](server-upgrade-runbook.md) §4.6。

**⚠️ v0.91.0 无迁移，但有一处「升级后某天突然存不下」的行为变更 —— 自托管内网部署请看：**

告警渠道的**保存**路径新增了 SSRF 闸门（`webhook` / `wecom` / `feishu` 的地址不再允许指向
内网/环回/保留网段，也必须带 `http(s)://`），判据与开关**复用采集源那一套**：

| 你要做的事 | 结果 |
|---|---|
| 渠道地址是正常公网 https | 无感，照旧 |
| 渠道地址指向内网（企微私有化、`10.x` 自建接收端）且 `CRAWL_ALLOW_INTERNAL_TARGETS=false` | **保存时 400**「渠道地址指向内网/私有网段（SSRF 防护已启用）」 |
| `.env` 里 `CRAWL_ALLOW_INTERNAL_TARGETS=true` 后重启 | 放行（**不想被拦就加这一行**，它同时管采集源） |
| `email` 渠道的 `smtp_host` 写内网中继（`smtp.corp.local`） | 不被拦 —— 这是**刻意**的，内网邮件中继是合法配置 |

两个要点：

- 闸门在**写侧**。升级**前**已存的内网 webhook **仍会照常投递**，不会被升级动作静默掐断；
  只是下次在页面上点保存时才会被拦下。
- 同一版本 `/alerts`（告警通知 / 成本管理）的读侧统一收到 **analyst+**，租户级写仍是 **admin**。
  viewer 打开 `/alerts` 会看到明确的「无权访问」占位而非空白页；这是有意的收口，不是故障。
  ⚠️ **这条口径已被 v0.98 修正**（个人自服务那半边降回 viewer+，见下）。

**v0.97 变更 —— `/alerts` 的下半部分改名了：**

告警通知已并回爬虫 / 提取各自的模块子页，`/alerts` 的余下部分（成本管理）
**正名为 `/cost`**，租户级读侧（`/cost/models`、`/cost/stats`、`/cost/models/{id}/records`）
同样收到 **analyst+**；老地址 `/alerts` 保留 **307 跳转**，历史书签不受影响。
个人的花销在**用户中心 → 我的消耗**（`/user?tab=cost`），走 `GET /cost/my-usage` ——
该接口**无角色门**（低权限用户本就该看得到自己的消耗），归属只认服务端身份。

**成本管理页已并入用户中心：**

`/cost` 那个独立 SPA（`frontend-alerts/` 与 `static/cost-dist/`）**已删除**，页面重写为
「我的消耗」正下方的并列 tab **`/user?tab=cost-models`**（analyst+ 可见）。
**API 一律未动** —— `GET /cost/models`、`/cost/stats`、`/cost/models/{identifier}`
（⚠️ 键是 `identifier` 不是 `id`）、`/cost/models/available`、`/cost/my-usage` 全部照旧，
角色门也不变（读 + PUT = analyst+，DELETE = admin）。门户左栏那个钱包图标入口已摘除。
⚠️ **两代老地址都保留 307 跳转**（`/alerts` 与 `/cost` 均指向 `/user?tab=cost-models`）
—— `/cost` 的页面路由虽已删除，那条跳转却是它**唯一的出口**，看着像多余的兼容层，
其实不能顺手删。

**v0.98 权限口径修正 —— 按「作用域」分，不再按「读还是写」分：**

租户级配置面（`/alerts/channels`、`/alerts/rules`、`/alerts/history`、全租户订阅名单、`/cost/*`）
仍是 **analyst+ 读 / admin 写**；**个人自服务**（用户中心 → 通知渠道那一屏：`/alerts/my-channels`
全组、个人订阅的增删查、`/alerts/targets`）开放到 **viewer+**。
v0.91 把这些个人接口一并抬到 analyst+，代价是 **viewer / editor 连自己的通知偏好都配不了**
（用户中心「通知渠道」整屏 403）。SSRF 的风险改由上面那道**写侧地址闸门**承担，角色门不该充当
它的替代品 —— 故同一版本补齐了闸门对**非标准 IPv4 写法**（`http://2130706433/`、`http://127.1/`、
`http://0x7f000001/`、`http://0177.0.0.1/`）的识别；**先修闸门、再放开角色门**，两步绑在一起，
也是这次升级为什么没有单独的「只放开角色门」选项。

</details>

---

## 4. Docker Compose 服务一览

| 服务 | 端口 | 说明 | 内存上限 |
|------|------|------|------|
| `octoever` | 8000 | FastAPI 主应用 + 内嵌前端页面 | 1.5G |
| `reranker` | 8002 | Cross-Encoder 精排服务（独立的 BGE 模型服务） | 1.5G |
| `asr` | **不发** | 语音输入转写（sherpa-onnx，`data/models/` 里的权重） | 768M |
| `sandbox` | **不发** | 代码执行沙箱（`run_python` 的执行体；network none + 只读根 + 非 root 执行） | 512M |
| `chromadb` | 内部 | ChromaDB 向量数据库（`chromadb/chroma:1.5.9`），仅内部访问 | 1G |
| `mysql` | 内部 | MySQL 8.0（元数据库 + 业务数据库宿主），仅内部访问 | 512M |
| `redis` | 内部 | Redis 7（试抓预览快照缓存等；纯 TTL、重启清空不落盘），仅内部访问 | 128M |

> 🔴 **ChromaDB 镜像版本必须与 `requirements.txt` 里客户端版本一致（现在是 `1.5.9`）**，
> 否则客户端/服务端 API 不兼容，会**静默降级为空桩**导致向量检索失效 —— 不报错，只是搜不到东西。
>
> `asr` 的内存上限按「载入 82MB int8 权重时的那一次峰值」留了 ~2.8 倍余量（实测常驻 266~268MB）；
> **按稳态给 limit 会在启动瞬间被 OOM**。
>
> `postgres` 在 compose 里默认是**注释掉的**（可选），MySQL 已默认启用。
> `redis` 连不上时功能自动降级为 no-op（缓存关闭、主功能不受影响），不会拖垮主应用。

### 已知限制 · 任务控制（🆕 **只限爬虫任务**）

> ⚠️ 2026-09-24 收窄：下面这条原本写的是「请勿给 `octoever` 扩多副本」，**没有区分模块**。
> 智能调度（agent）任务在阶段 2 已经改用**跨进程**的控制信道（`agent_tasks.control_req`
> 列 + 执行体边界轮询，见 `agent/control.py` 与 `agent/task_store.py` 的文件头），
> 因此 **agent 任务的多副本是支持的**；仍受限于单实例的只剩爬虫任务。

**爬虫任务（仍为单实例）**：手动终止信号（`runner._cancel_by_run_id`）是**进程内**内存字典，
优雅停机的 `drain_inflight_runs` 也**只排干本进程**的在跑任务。

- 按本文档部署（compose 单个 `octoever` 容器、`run.sh` 单进程）时，「终止任务」完整可用。
- 若给 `octoever` 加 `--workers` 或多副本：**爬虫**任务的终止请求落到非执行实例时会返回 409
  「该任务正由其它服务实例执行」，终止不生效（任务会自行跑完到终局）。
  届时需把终止信号改成**跨进程**通道（DB 标志位 + 执行侧轮询，或 Redis 广播 + DB 兜底）
  才支持多实例；停机排干同理需按实例各自处理。

**agent 任务（已支持多副本）**：`POST /api/v1/agent` 下的暂停 / 终止 / 恢复在任何副本上
都能生效 —— 请求只写 DB 那一列，执行它的那个副本在四个边界（K0–K3）轮询到就停；
恢复靠 `agent_tasks.status` 上的 CAS + 每任务租约单飞，并发只有一次能赢（其余 409）。
⚠️ 多副本下**仍未解决**的两项，别按「已经支持多副本」理解成「一切都有保证」：

1. **进程内状态各副本各说各话**：MCP 熔断计数（`mcp_ext/loader.py` 的 `breaker`）、
   外部工具装配缓存（`loader._CACHE`）、`tenant_mcp_ext` 的 45s 缓存（且 fail-open）。
   恢复请求落到**另一个**副本时，装配出的工具集与熔断状态可能与挂起时**不同**
   —— 而且**熔断状态无法对账**（它压根没落库）。设计上只能做到「不假设它们相同」。
2. **每个在跑的任务多占一条 MySQL 连接**（租约用的是 `crawl/locks.py` 那个独立
   `NullPool` 引擎 —— 刻意如此：`pool_recycle`/`pool_pre_ping` 会在持锁期间静默回收
   连接而丢锁）。并发上去要按实例数算这笔账，别只看 `pool_size`。

---

## 5. 所有页面

> 以 [src/octoever/main.py](../src/octoever/main.py) `_PAGES` 为准（2026-10-07 核对）。

| 路径 | 说明 |
|------|------|
| `/` | 工作台（NL→SQL 自然语言查询） |
| `/login` | 登录页 |
| `/dashboard` | 监控大盘 |
| `/board` | 业务看板（viewer 落地页） |
| `/crawl` | 爬虫采集台（`crawl-dist`） |
| `/extraction` | 智能提取（文件/DB → LLM → 结构化） |
| `/agent` | 智能调度工作台（`agent-dist`） |
| `/docs` | 知识库/业务文档管理页 |
| `/spaces` | ⚠️ 旧地址，**307 跳转**到 `/user?tab=spaces`（`spaces.html` 已删） |
| `/user` | 用户中心（账户/成员/审计/我的消耗） |
| `/share/{sid}` | 分享页 |
| `/alerts` `/cost` | ⚠️ 两代老地址，**307 跳转**到 `/user?tab=cost-models` |

> ⚠️ `/docs` 被知识库页占用，**Swagger API 文档在 `/api/docs`**（`/openapi.json` 同源）。
>
> 💡 `/crawl` `/extraction` `/agent` 都是**匿名可达的页面壳**（空态在 SPA 内渲染），
> 真正的能力由各自的模块开关控制。

---

## 6. 默认账号

| 用户名 | 初始密码 | 角色 | 说明 |
|--------|----------|------|------|
| `admin` | `@staticpw110` | super_admin（超级管理员） | 首次登录强制改密 |
| `test` | `Aa123456` | viewer（访客，只读） | 首次登录强制改密 |

> ⚠️ **上线前务必修改这两个默认密码**，尤其是 `admin`。系统已强制首登改密，但请确保真的改了，并考虑直接禁用 `test` 账号。

---

## 7. 故障排查

| 现象 | 原因 & 解决 |
|------|-------------|
| 启动即退出，日志报 `JWT_SECRET 仍为默认开发密钥` | `.env` 里 `JWT_SECRET` 没填或填了默认值。用 `python3 -c "import secrets; print(secrets.token_hex(32))"` 生成填入 |
| 登录报错 / 页面提示服务器错误 | 99% 是 `META_DATABASE_URL` 没配或连不上。检查该值，确认 MySQL 可访问、库名正确 |
| MySQL 容器起不来 / 一直 starting | `docker compose logs mysql` 看报错。常见：`MYSQL_ROOT_PASSWORD` 与 `META_DATABASE_URL` 里密码不一致；或 `data/mysql` 残留旧数据卷，密码已改但卷还是旧的 → `docker compose down -v` 清卷后重启（会删数据，谨慎） |
| 查询一直转圈，不出结果 | Nginx 没配 `proxy_buffering off`（SSE 被缓冲）。按第 7 步检查 |
| **邀请链接打开是 `http://0.0.0.0:8000`** | 🆕 `.env` 没配 `FORWARDED_ALLOW_IPS`。该值非空才会让 uvicorn 信任 `X-Forwarded-Proto`（第 4 步） |
| **外部工具 / MCP 全部连不上，或返回 421** | 🆕 `MCP_ALLOWED_HOSTS` 里没有你的对外域名。🔴 它**不支持通配符**，写 `*` 一个都匹配不上 —— 必须逐个列举。标准 443 端口**只写裸域名**即可（`你的域名`）；只有用非标准端口访问时，才要**再单独加一条** `你的域名:端口` |
| **`docker compose ps` 里 `asr` 一直 unhealthy** | **正常**（模型没放）。要修就走第 8 步。它的 `/health` 回 503 是设计，不是崩溃 |
| 语音输入点了没反应 | `asr` 未就绪。`docker compose exec asr curl -s http://localhost:8003/health` 看 `error` 字段（多半是 `data/models/paraformer-zh-small` 不存在或目录名不对） |
| 端口被占用 | `lsof -ti:8000 \| xargs kill -9`（本地）或 `docker compose restart octoever` |
| ChromaDB 报错 | 删除 `data/chroma_server`（或 `data/chroma`）后重启重建索引 |
| **向量检索不报错但搜不到东西** | ChromaDB 镜像版本与客户端版本不一致（静默降级为空桩）。确认 `docker-compose.yml` 里是 `chromadb/chroma:1.5.9`，与 `requirements.txt` 对齐 |
| LLM 报 401 | 检查 `OPENAI_API_KEY` 和 `OPENAI_BASE_URL`（DeepSeek 要带 `/v1`） |
| Reranker 不生效 | `docker compose ps reranker` 看是否 healthy；`docker compose logs reranker` 看是否 `模型加载成功` |
| Reranker 模型下载慢/失败 | 首次启动要下载 ~1.1GB 模型，耐心等待；网络受限可配置镜像 `HF_ENDPOINT=https://hf-mirror.com` |
| Reranker 报 `Permission denied: /app/data/huggingface/...` | 容器以非 root 用户 `octoever` 运行，宿主机 `data/` 目录不可写。执行 `chmod -R 777 data` 后 `docker compose up -d` |
| 日志出现 `Redis 不可用...缓存自动降级` | 试抓预览快照缓存连不上 Redis。检查 `REDIS_URL` 是否正确、容器是否 healthy（`docker compose ps redis`）。该降级是**预期行为**，缓存关闭不影响主功能；本地无 Redis 时可忽略此 WARN |
| 终止任务报 409「该任务正由其它服务实例执行」 | 该任务不在当前实例执行：给 `octoever` 加了 `--workers` / 多副本，或上次异常退出留下 running 残留行。**单实例**部署见第 4 节「已知限制 · 任务控制」——残留行由下一个调度 tick 接管处置，多实例则该缺口需先补跨进程终止 |
| 容器起不来 | 用 `docker compose up -d`（不是 restart）；改了 yml 或 env 后要先 down 再 up |
| **构建 `sandbox` 时报 `Could not find a version that satisfies the requirement numpy==1.26.4 (from versions: none)`** | 🆕 **不是版本冲突，是拉不到索引**（直连 `pypi.org` 时那条请求超时，pip 就报成"没有候选版本"）。compose 已默认走清华源；若被覆盖歪了，显式指定再建：`SANDBOX_PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple docker compose build sandbox`。换阿里/腾讯源同理 |
| 静态页面没更新 | 源码已挂载，`git pull` 后 `docker compose restart octoever` |

---

## 8. 更多资料

- **新手上手总纲**：[onboarding.md](onboarding.md)（权威现状，含文档可信度地图）
- **升级既有部署**：[server-upgrade-runbook.md](server-upgrade-runbook.md)（要不要重建镜像 / 迁移收敛 / 踩坑）
- **零停机发布**：[zero-downtime-deploy.md](zero-downtime-deploy.md)
- **备份与恢复**：[backup-recovery.md](backup-recovery.md)
- 架构说明：[architecture.md](architecture.md)（已标过期，核心概念可读）
- 爬虫采集模块现状：[crawler-module-description.md](archive/crawler-module-description.md)（在维护）
- 历史踩坑记录：[deploy-troubleshoot.md](legacy-notes.md)（已过时，仅作参考）
- 资源需求：[resource-requirements.md](legacy-notes.md)（已过时，仅作参考 —— 内存口径以本文档第 2 节为准）
- 配置项完整说明：[../.env.example](../.env.example)（每一项都注明了「不填会怎样」）
- 版本演进：[versions/](versions/) ⚠️ **只写到 v0.41.1 就停了**，之后的版本看 `git tag` 与提交记录（见本文档 0.2 节）

---

<!-- ⬇️ 合并自 `docs/log-collection-runbook.md`（2026-10-24 文档梳理；正文逐字保留，标题降一级） -->

## 日志采集接入 Runbook（B6 可观测性）

> 范围：本文件只管**日志**的收集/接入。指标（Prometheus `/metrics`）与告警（Alertmanager）见
> `deploy/monitoring/README.md`；本仓库不内置日志采集服务，本文说明如何把 `octoever` 产生的
> 结构化日志接进外部 Loki / ELK 等系统。

### 1. 背景与目标

应用在 `LOG_FORMAT=json` 下输出**单行 JSON** 结构化日志，且关键作用域已带 `trace_id`
（一次采集运行 / 一次问数请求 = 一个 trace）。采集端拿到的是现成 JSON 行：

- 逐行 `json.dumps`，无多行散块 → promtail/filebeat 按行解析即可，**不需要 multiline 规则**；
- `trace_id` 字段让「一次运行 / 一次问数」的日志可按一个键聚合，排障从「grep 时间窗」升级为
  「按 trace 拉全链路」；
- 应用侧**零改造**——把 `LOG_FORMAT=json` 打开即可，剩下的都是采集端配置。

### 2. 产出形态

`src/octoever/main.py` 启动时调用 `utils/log_setup.setup_logging(settings.log_format, "{project_root}/data/logs")`：

| 通道 | handler | LOG_FORMAT=json 时 |
|---|---|---|
| console（容器 stdout / `docker logs`） | StreamHandler | 单行 JSON |
| 文件 `data/logs/octoever.log`（按天轮转） | TimedRotatingFileHandler | 单行 JSON（B6：文件与 console 同受 LOG_FORMAT 控制） |

`LOG_FORMAT` 配置项在 `config.py` 中已收紧为 `Literal["text", "json"]`（设错启动即抛，尽早暴露）；
`.env.example:102`：`LOG_FORMAT=text  # text=纯文本 | json=结构化 JSON`。**text 时文件仍是经典文本**，
与采集配置保持一致即可。

#### 2.1 每行字段

| 字段 | 说明 |
|---|---|
| `ts` | 本地时间 `%Y-%m-%dT%H:%M:%S`（**无时区后缀**，建议运行容器设 `TZ=UTC` 统一） |
| `lvl` | 日志级别 |
| `logger` | logger 名（多为 `octoever.*`） |
| `msg` | 消息正文 |
| `trace_id` | **仅当处于 trace 作用域**才出现（否则整行无该键） |
| `exc` | **仅异常时出现**（`exc_info` 堆栈文本） |

trace_id 前缀约定：

| 作用域 | trace_id 形如 | 覆盖 |
|---|---|---|
| 智能提取任务 | `task-{task_id}` | extraction/engine 单任务全流程 |
| 问数 / NL2SQL 请求 | `q-{request_id}` | routes_query 单请求（RAG/闲聊/meta/管线全分支） |
| 爬虫运行 | `run-{run_id}` | crawl/runner 单次采集（P1 既有） |

### 3. 轮转与保留

`TimedRotatingFileHandler` 按天轮转（`when="midnight"`）、`backupCount=30`（保留约 30 天）：

```
data/logs/octoever.log            # 当天
data/logs/octoever.log.2026-09-07 # 历史
```

文件被 `.gitignore:15`（`data/logs/`）与 `.dockerignore:35` 忽略；docker compose 挂载 `./data:/app/data`
→ 容器内路径 `/app/data/logs/octoever.log`，宿主机同目录可见。采集器挂同一目录**只读**即可。

### 4. 为什么是 JSON

采集端逐行按 `json` 解析即得结构化字段，无需 grok/正则猜字段边界；`ts/lvl/logger/trace_id`
可整键作为 Loki label 或 ES 字段用于过滤与聚合。

### 5. Loki / promtail 最小接入

在已有监控栈（`deploy/monitoring/`）之外，或用独立 compose：

```yaml
# docker-compose.log.yml（示意）
services:
  loki:
    image: grafana/loki:3.0.0
    command: -config.file=/etc/loki/local-config.yaml
    ports: ["3100:3100"]

  promtail:
    image: grafana/promtail:3.0.0
    command: -config.file=/etc/promtail/config.yml
    volumes:
      - ./data/logs:/var/log/octoever:ro   # 只读挂载同一日志目录
      - ./deploy/promtail.yml:/etc/promtail/config.yml:ro
```

promtail 配置要点（`pipeline_stages` 用 `json` 拆字段、挑少量字段做 label，避免高基数）：

```yaml
scrape_configs:
  - job_name: octoever
    static_configs:
      - targets: [localhost]
        labels:
          job: octoever
          __path__: /var/log/octoever/*.log   # 覆盖轮转产物 *.log.YYYY-MM-DD
    pipeline_stages:
      - json:
          expressions:
            lvl: lvl
            logger: logger
            trace_id: trace_id
      - labels:
          lvl:
          logger:
          trace_id:                            # 想按 trace 聚合则提为 label；量大可只留 msg 搜索
```

Loki 查询示例：`{job="octoever"} |= "trace_id"` 或
`{job="octoever", trace_id="q-3f8a2c1d"}` 拉一次问数全链路。

### 6. ELK / Filebeat 最小接入

Filebeat 的 `json` 解析把顶层字段上提为 ES 字段：

```yaml
filebeat.inputs:
  - type: log
    enabled: true
    paths:
      - /app/data/logs/octoever*.log        # 采集器容器内挂载路径
    json.keys_under_root: true              # JSON 顶层字段直接进根
    json.overwrite_keys: true               # ts/lvl/msg/trace_id 覆盖 filebeat 自带同名键
    json.add_error_key: true                # 解析失败标记 json_error，便于发现非 JSON 行

output.elasticsearch:
  hosts: ["https://es:9200"]
  # index: "octoever-%{+yyyy.MM.dd}"
```

之后在 Kibana 用 `trace_id` 建字段过滤视图即可按一次任务/问数聚合日志。

### 7. 让日志文件出容器（docker compose 部署）

`docker-compose.yml` 主服务段已有（或需确认存在）：

```yaml
services:
  octoever:
    volumes:
      - ./data:/app/data        # log_dir = {project_root}/data/logs → 容器 /app/data/logs
```

- 应用写 `/app/data/logs/octoever.log` → 宿主机 `./data/logs/octoever.log`；
- promtail/filebeat 以同一 `./data/logs`（只读）为目标即可；
- 若不需要文件（只从 stdout 收），保持 `LOG_FORMAT=json`，用 docker logging driver 把
  stdout JSON 送到远端亦可——console handler 本就是 JSON。

### 8. 排障

| 现象 | 原因 / 处理 |
|---|---|
| 采集端解析失败、出现 `json_error` | `LOG_FORMAT` 与采集配置不一致（text 时文件是文本）。确认两端同为 `json`；若已改需重启服务（`setup_logging` 启动期一次性配置）。 |
| `ts` 无时区、跨主机对不上 | 字段是本地时间。运行容器统一 `TZ=UTC`（compose `environment`），或采集端把 `ts` 当字符串、用 `@timestamp`（采集时间）排序。 |
| 日志行没有 `trace_id` | 该行不在 trace 作用域内（如后台巡检、启动日志），或 `LOG_FORMAT=text`。业务请求/任务日志均应有；确需排障可先看 `msg` 内的 `[request_id]` 前缀。 |
| 多副本共写同一文件 | 多实例默认各写同一 `data/logs/octoever.log`，轮转会竞态。多副本建议每副本独立目录或直接走 stdout 采集，不用文件共享。 |
| `trace_id` 提为 label 后高基数 | 只把低频值提 label（`logger/lvl`），`trace_id`/`msg` 留给全文检索或按需再提，控制 Loki/ES 基数。 |

### 9. 相关文件

- 格式化器 / handler：`src/octoever/utils/log_setup.py`（`JSONFormatter` + console/文件两 handler）
- trace 原语：`src/octoever/utils/tracing.py`（`trace_context`/`get_trace_id`）
- 配置：`src/octoever/config.py`（`log_format: Literal["text","json"]`）、`.env.example:102`
- 既有监控（指标/告警，不含日志）：`deploy/monitoring/`

---

<!-- ⬇️ 合并自 `docs/sso-config.md`（2026-10-24 文档梳理；正文逐字保留，标题降一级） -->

## SSO / OIDC 单点登录配置指南

> 最后更新：2026-08-30 | 适用版本：双受众路线第 4 项（commit `223476f`）

业务（viewer）用户不用单独建号，走公司身份认证登录。支持两种身份源：

| 模式 | `SSO_PROVIDER` | 说明 |
|------|----------------|------|
| **飞书 / Lark** | `feishu` / `lark` | 飞书式 OAuth2：授权码 → userinfo 拉身份，无标准 discovery/JWKS |
| **标准 OIDC** | `generic` | Azure AD / Keycloak / Okta 等：discovery + id_token（JWKS）验签 |

登录页流程：点「企业 SSO 登录」→ 跳转 IdP 授权 → 回跳本系统签发**一次性 ticket** →
前端换正式 JWT（**JWT 不进 URL**，防浏览器历史/代理日志/Referer 泄漏）。

---

### 一、两种配置方式

#### 方式 A：`.env` 文件（重启生效）

推荐。改动后需**重启服务**。

#### 方式 B：超管配置接口（热生效）

SSO 字段已接入管理后台白名单，超管可在线修改，立即生效、重启不丢：

```bash
curl -X PUT http://<host>:8000/api/v1/admin/config \
  -H "Authorization: Bearer <超管token>" \
  -H "Content-Type: application/json" \
  -d '{"sso_enabled": true, "sso_provider": "feishu",
       "sso_client_id": "<App ID>", "sso_client_secret": "<App Secret>"}'
```

注意：`sso_client_secret` 返回时打码、仅超管可改；`sso_oidc_issuer`/`sso_client_id` 同样仅超管可改。

---

### 二、通用必填项

```bash
# ---- SSO/OIDC 单点登录 ----
SSO_ENABLED=true
SSO_PROVIDER=feishu            # feishu | lark | generic
SSO_CLIENT_ID=<App ID / client_id>
SSO_CLIENT_SECRET=<App Secret / client_secret>
#SSO_REDIRECT_URI=https://bi.company.com/api/v1/auth/sso/callback  # 建议显式填
```

#### 回调地址（关键）

**回调地址必须在 IdP 侧登记**，且两跳完全一致：

```
https://<你的域名>/api/v1/auth/sso/callback
```

- `SSO_REDIRECT_URI` **留空**时按当前访问地址自动推导（反代/多域名部署下可能推导不准 → 建议显式填写）。
- 回调地址包含 `state` 参数防 CSRF，全流程是 302 跳转，**没有 JWT 进 URL**。

#### 可选增强项

```bash
SSO_AUTO_CREATE_USER=true       # 首登且账号不存在时自动建号（默认开）
SSO_DEFAULT_ROLE=viewer         # 自动建号默认角色
SSO_DEFAULT_TENANT=default      # 自动建号默认租户
#SSO_EMAIL_DOMAIN=@company.com   # 可选白名单：邮箱不匹配该域 → 拒绝自动建号
#SSO_LABEL=企业 SSO              # 登录页按钮文案
```

---

### 三、飞书 / Lark 分步配置

无需 `SSO_OIDC_ISSUER`（飞书没有标准 discovery/JWKS，走显式端点 + userinfo 信封）。

1. **飞书开放平台** → 创建「企业自建应用」。
2. 应用凭证页获取 **App ID**、**App Secret** → 填 `SSO_CLIENT_ID` / `SSO_CLIENT_SECRET`。
3. **安全设置 → 重定向 URL**：填 `https://<你的域名>/api/v1/auth/sso/callback`。
4. **权限管理**：开通用户身份权限（`authen:userinfo`，或 `contact:user.base:readonly` 等），
   然后**发布版本**（未发布的权限不生效）。
5. 保存 `.env` → 重启 → 登录页出现「企业 SSO 登录」按钮。

身份映射：`open_id` → 本地 `external_id`；`name` → 昵称；`email` 非空时按邮箱关联本地账号。

> Lark 国际版把域名换成 `larksuite.com`，`SSO_PROVIDER=lark` 即可。

---

### 四、标准 OIDC 分步配置（Azure AD / Keycloak / Okta）

```bash
SSO_PROVIDER=generic
SSO_OIDC_ISSUER=https://login.microsoftonline.com/<tenant-id>/v2.0
SSO_CLIENT_ID=<client_id>
SSO_CLIENT_SECRET=<client_secret>
SSO_SCOPE=openid profile email
```

| IdP | issuer 示例 |
|-----|-------------|
| Azure AD | `https://login.microsoftonline.com/<tenant-id>/v2.0` |
| Keycloak | `https://auth.example.com/realms/<realm-name>` |
| Okta | `https://<org>.okta.com` |

IdP 侧把 `https://<你的域名>/api/v1/auth/sso/callback` 登记为授权回调 URI，
并确认能通过 discovery 拉到 `authorization_endpoint` / `token_endpoint` / `jwks_uri`。

验签安全约束（已内置）：只接受 `RS/ES/PS*` 非对称签名，拒绝 `alg=none`/`HS*`/`kty=oct`；
校验 `aud`、`iss`、`exp`、`nbf`、`iat`、`nonce`；多 audience 时校验 `azp`。

---

### 五、账号供给规则（canonical）

SSO 登录成功后的账号解析顺序：

1. **(provider, sub) 权威命中** → 直接用现有账号。
2. **按邮箱关联**：邮箱已存在且 `email_verified != false` 的本地账号
   → 绑定身份（**保留其角色/租户/密码**）；若该邮箱已被**别的** sub 占用 → 拒绝（identity_conflict）。
3. **自动建号**（`SSO_AUTO_CREATE_USER=true`，默认）：
   - 用户名取 `preferred_username`，否则邮箱前缀，冲突时加 `_` + sub 哈希 4 位后缀（确定性）；
   - 角色 = `SSO_DEFAULT_ROLE`，租户 = `SSO_DEFAULT_TENANT`（不存在则落 default）；
   - SSO 用户密码为随机不可用 hash → 密码登录返回「密码错误」而非崩溃；天然跳过锁定/TOTP。
4. **否则拒绝**（`not_provisioned`）：未开通账号，联系管理员。

安全：`SSO_EMAIL_DOMAIN` 不匹配 → 拒绝自动建号；邮箱被别 sub 占用 → 拒绝（防账号劫持）。

---

### 六、验证与排查

| 症状 | 检查点 |
|------|--------|
| 登录页没有 SSO 按钮 | `GET /api/v1/auth/sso/status` 返回 `{"enabled": false}` → 检查 `SSO_ENABLED`、`SSO_CLIENT_ID`、issuer 是否齐全（缺任一即视为未启用） |
| 点击按钮 404 | `SSO_ENABLED=false` 或配置不完整（start 端点返回 404） |
| IdP 报 redirect_uri 不匹配 | 回调地址与 IdP 登记值不一致；`SSO_REDIRECT_URI` 建议显式填 |
| 回跳后提示「登录已过期」 | 一次性 state/ticket 已被使用或超过 600s 有效期，重新发起即可 |
| 自动建号失败 / 账号未开通 | `SSO_AUTO_CREATE_USER=false`；或邮箱不在 `SSO_EMAIL_DOMAIN` 白名单 |
| 验签失败 | 确认 IdP 的 JWKS 可访问、client_id/issuer 正确 |

服务端日志会打 `SSO 流程启动 / SSO 登录成功 / SSO callback 失败(code=...)` 辅助定位；
`code` 会原样带进前端 `?sso_error=`，前端已有中文提示映射。

**联调提醒**：本地 localhost 通常无法完成 IdP 回调（IdP 要求回调地址公网可达），
真实联调需部署到有域名的环境。协议逻辑（验签拒绝分支 / ticket 单次兑换 / 飞书信封解析 /
供给规则）已由 `tests/test_sso_oidc.py` 33 个用例覆盖。

---

### 附：全部 SSO 配置项

| 环境变量 | 默认 | 说明 |
|----------|------|------|
| `SSO_ENABLED` | `false` | 总开关 |
| `SSO_PROVIDER` | `generic` | `generic` / `feishu` / `lark` |
| `SSO_OIDC_ISSUER` | `""` | generic 模式必填；feishu/lark 忽略 |
| `SSO_CLIENT_ID` | `""` | 必填 |
| `SSO_CLIENT_SECRET` | `""` | 必填（敏感字段，打码/超管专属） |
| `SSO_REDIRECT_URI` | `""` | 空 = 按访问地址自动推导 |
| `SSO_SCOPE` | `openid profile email` | generic 模式的授权 scope |
| `SSO_AUTO_CREATE_USER` | `true` | 首登自动建号 |
| `SSO_DEFAULT_ROLE` | `viewer` | 自动建号角色 |
| `SSO_DEFAULT_TENANT` | `default` | 自动建号租户 |
| `SSO_EMAIL_DOMAIN` | `""` | 邮箱域白名单（可选） |
| `SSO_LABEL` | `企业 SSO` | 登录页按钮文案 |
