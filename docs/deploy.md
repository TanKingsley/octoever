# OctoEver 部署指南（面向小白）

> 最后更新：2026-09-07 | 适用版本：v0.41.x（正文已随 compose 5 服务更新；头部版本此前未同步）
>
> 📌 已在服务器部署过、现在要**升级**（新代码 / 新依赖 / 数据库迁移，含「要不要重新打镜像」判定、
> `1050 already exists` 处理）→ 直接看 [server-upgrade-runbook.md](server-upgrade-runbook.md)。

这份文档从零开始，手把手教你把这个系统跑起来。**不需要你会写代码**，只需要会复制粘贴命令、会编辑一个配置文件即可。

如果你只想在本地电脑上先体验一下，看 [第 1 部分](#1-本地快速体验无-docker)；如果要部署到服务器给别人用，直接跳到 [第 2 部分](#2-docker-生产部署逐步教程)。

---

## 先搞懂一件事：两个数据库

OctoEver 其实会用到**两个数据库**，这是新手最容易搞混的地方，先花 1 分钟搞清楚：

| 名称 | 环境变量 | 用途 | 用什么数据库 |
|------|----------|------|--------------|
| **元数据库** | `META_DATABASE_URL` | 存 OctoEver **自己的**数据：用户账号、租户、审计日志、成本记录等 | **MySQL（生产推荐）**，本地开发可用 SQLite |
| **业务数据库** | `DATABASE_URL` | 存你**要查询的业务数据**（订单、用户、报表等），系统对这个库执行只读查询 | 任意：MySQL / PostgreSQL / SQLite / Oracle 等 |

打个比方：

- **元数据库** = 公司的「员工花名册」，记录谁是谁、有什么权限；
- **业务数据库** = 公司真正的「业务台账」，是你想用自然语言提问的数据。

两者完全独立，**不能填成同一个值**（即使地址相同，也应该用不同的库名区分开，避免表结构互相污染）。

> ⚠️ 最关键的一步就是 `META_DATABASE_URL`。它不填的话，登录会直接报错（因为用户数据没地方存）。很多「部署失败/登录不了」都是漏了这一项。

---

## 1. 本地快速体验（无 Docker）

适合：只是想在自己电脑上看看效果、没接触过服务器。

**前置条件**：电脑装了 Python 3.10+ 和 Git。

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

然后启动：

```bash
./run.sh
# 等价于: PYTHONPATH=src python -m octoever.main
```

看到日志后，浏览器打开 **http://localhost:8000**，用下面账号登录（首次登录会强制改密码）：

- 管理员：`admin` / `@staticpw110`
- 访客：`test` / `Aa123456`

> 💡 首次启动会自动创建元数据库表（`init_meta_db`），也会自动创建上面两个默认账号。业务数据库 `dev.db` 如果不存在，需要你自己往里面导入业务数据，系统只是「只读查询」它。
>
> 💡 **Redis 可选**（试抓预览快照缓存等）：本地体验**不用装**——`REDIS_URL` 连不上或留空只会关闭该缓存，其余功能不受影响。想体验缓存时：`brew install redis && redis-server`，`.env` 里 `REDIS_URL` 保持默认 `redis://127.0.0.1:6379/0` 即可。

**停止**：终端里 `Ctrl+C`。

---

## 2. Docker 生产部署（逐步教程）

> 目标：`https://你的域名` → Nginx(HTTPS) → OctoEver + ChromaDB + Reranker

下面每一步都给你命令，照着敲就行。整个流程约 30~60 分钟（大部分时间在下载依赖）。

### 前置准备清单

| 准备项 | 说明 | 是否必需 |
|--------|------|----------|
| 云服务器 | Ubuntu 22.04 / 24.04，建议 **2 核 4G** 起步（Reranker 容器需要 2G 内存） | ✅ 必需 |
| 域名 | 指向服务器 IP（备案按需，中国大陆服务器通常需要） | 建议 |
| LLM API Key | DeepSeek / OpenAI 等，需要一个能访问的模型接口 | ✅ 必需 |
| MySQL | compose 已内置 MySQL 容器（`mysql:8.0`），**无需单独安装** | ✅ 一键部署 |
| 业务数据库 | 你要查询的那份数据（MySQL/PG/...），需自行导入到容器里的 MySQL | ✅ 必需 |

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
```

---

### 第 3 步：准备 MySQL（一键部署，无需单独安装）

现在 MySQL 已经**内置在 `docker-compose.yml` 里**了，`docker compose up -d` 时会自动拉取 `mysql:8.0` 镜像并启动，**不需要你手动装 MySQL**。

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
# 生成两个随机密钥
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

# ============ 可选但推荐 ============
EMBEDDING_PROVIDER=local
EMBEDDING_MODEL=BAAI/bge-small-zh-v1.5
CHROMA_PERSIST_DIR=./data/chroma
RERANKER_SERVICE_URL=http://reranker:8002
ALLOW_EXECUTION=true
```

关键点说明：

- **`MYSQL_ROOT_PASSWORD`**：compose 里 MySQL 容器的 root 密码，**只对首次启动生效**（数据落盘在 `data/mysql`，改密码要重建数据卷或进容器改）。必须与 `META_DATABASE_URL` / `DATABASE_URL` 里的密码一致。
- **`META_DATABASE_URL`**：主机名用服务名 `mysql`（compose 内网 DNS 自动解析，不能用 `127.0.0.1`，那是容器自己）。元库 `octoever_meta` 由 MySQL 容器首次启动自动创建。
- **`DATABASE_URL`**：库名填你在第 3 步 `CREATE DATABASE` 建的那个业务库名。
- **`JWT_SECRET`**：不填的话程序启动时会打印 `❌ JWT_SECRET 仍为默认开发密钥...` 然后退出，这是**故意**的安全保护，不是 bug。
- **`RERANKER_SERVICE_URL`**：Docker 部署下固定写 `http://reranker:8002`（容器间用服务名互通）。
- **`REDIS_URL`**：**通常不用配**——compose 已内置 `redis` 容器并自动注入 `redis://redis:6379/0`。仅当改用外部 Redis 实例时才在这里覆盖。
- 其他所有可选配置项的含义，参考 [.env.example](../.env.example) 里的注释。

---

### 第 5 步：构建 + 启动

```bash
# 首次构建镜像（约 5~10 分钟，要下载 PyTorch + 模型）
docker compose build

# 关键：放开 data 目录写权限（容器以非 root 用户 octoever 运行，否则会 Permission denied）
mkdir -p data
chmod -R 777 data

# 启动所有服务（后台运行）
docker compose up -d

# 看是否都起来了（5 个服务都应该 healthy / running：octoever / reranker / chromadb / mysql / redis）
docker compose ps

# 看主服务日志（确认没有报错、JWT 校验通过）
docker compose logs octoever --tail 50
```

> Reranker 容器首次启动会自动下载约 1.1GB 的模型，需要几分钟。日志里看到 `模型加载成功` 才算就绪。健康检查已放宽到约 10 分钟，下载慢也不会被误判 unhealthy。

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

> ⚠️ **HTTPS 部署必须配套的 3 件事**（否则链接/邀请会出错）：
> 1. **后端已开启 `proxy_headers`**（v0.25.x 起默认开启）——它信任 Nginx 转发的 `X-Forwarded-Proto`，这样后端生成链接（如邀请链接）才能自动用 `https://你的域名`，而不是 `http://0.0.0.0:8000`。如果你用的是旧版本，需手动在启动命令加 `--proxy-headers`。
> 2. **`.env` 的 `CORS_ORIGINS` 改成你的 https 域名**，例如 `CORS_ORIGINS=https://你的域名`。不要留 `*`（后端启动会告警）。
> 3. **重新构建并重启**：改了 `.env` 和依赖后 `docker compose restart octoever`（源码改动会自动挂载生效）。

---

## 3. 日常运维

### 更新代码

```bash
cd /opt/octoever
git pull
docker compose up -d        # 重新应用配置（源码已挂载，秒级生效）
```

> `docker-compose.yml` 里配了 `./src:/app/src:ro` 源码只读挂载，**改代码不用重建镜像**。只有以下情况才需要重建：
> - `pyproject.toml` 新增了依赖；
> - `Dockerfile` 有改动；
> ```bash
> docker compose build --no-cache && docker compose up -d
> ```

**⚠️ 数据库表有新增时（如看板结果缓存表 `board_card_results`）：**

先判断元数据库是哪种管理方式，再按对应方式操作：

```bash
# 判断方法：有返回结果（存在 alembic_version 表）= 方式 B；无返回 = 方式 A
docker compose exec mysql mysql -uroot -p"$(grep '^MYSQL_ROOT_PASSWORD=' .env | cut -d= -f2)" octoever_meta -e "SHOW TABLES LIKE 'alembic_version';"
```

**方式 A：无 `alembic_version` 表（create_all 自动建表模式，单机部署默认如此）**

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

**方式 B：有 `alembic_version` 表（alembic 管理 schema）**

迁移文件在项目根 `alembic/`（不在挂载的 `src/` 里），需先重建镜像把它打进容器，再升级：

```bash
cd /opt/octoever
git pull
docker compose build                       # 把新迁移文件 COPY 进镜像（依赖层已缓存，只需几秒）
docker compose run --rm octoever alembic upgrade head   # 建新表
docker compose up -d
```

跑完再访问看板。漏跑不报错，但新功能（看板缓存）会静默失效回退为每次直查。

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
- **v0.97 变更**：告警通知已并回爬虫 / 提取各自的模块子页，`/alerts` 的余下部分（成本管理）
  **正名为 `/cost`**，租户级读侧（`/cost/models`、`/cost/stats`、`/cost/models/{id}/records`）
  同样收到 **analyst+**；老地址 `/alerts` 保留 **307 跳转**，历史书签不受影响。
  个人的花销在**用户中心 → 我的消耗**（`/user?tab=cost`），走 `GET /cost/my-usage` ——
  该接口**无角色门**（低权限用户本就该看得到自己的消耗），归属只认服务端身份。
- **成本管理页已并入用户中心**（本轮）：`/cost` 那个独立 SPA（`frontend-alerts/` 与
  `static/cost-dist/`）**已删除**，页面重写为「我的消耗」正下方的并列 tab
  **`/user?tab=cost-models`**（analyst+ 可见）。**API 一律未动** —— `GET /cost/models`、
  `/cost/stats`、`/cost/models/{identifier}`
  （⚠️ 键是 `identifier` 不是 `id`）、`/cost/models/available`、`/cost/my-usage` 全部照旧，
  角色门也不变（读 + PUT = analyst+，DELETE = admin）。
  门户左栏那个钱包图标入口已摘除。
  ⚠️ **两代老地址都保留 307 跳转**（`/alerts` → 与 `/cost` → 均指向 `/user?tab=cost-models`）
  —— `/cost` 的页面路由虽已删除，那条跳转却是它**唯一的出口**，看着像多余的兼容层，
  其实不能顺手删。
- **v0.98 权限口径修正 —— 按「作用域」分，不再按「读还是写」分**：
  租户级配置面（`/alerts/channels`、`/alerts/rules`、`/alerts/history`、全租户订阅名单、`/cost/*`）
  仍是 **analyst+ 读 / admin 写**；**个人自服务**（用户中心 → 通知渠道那一屏：`/alerts/my-channels`
  全组、个人订阅的增删查、`/alerts/targets`）开放到 **viewer+**。
  v0.91 把这些个人接口一并抬到 analyst+，代价是 **viewer / editor 连自己的通知偏好都配不了**
  （用户中心「通知渠道」整屏 403）。SSRF 的风险改由上面那道**写侧地址闸门**承担，角色门不该充当
  它的替代品 —— 故同一版本补齐了闸门对**非标准 IPv4 写法**（`http://2130706433/`、`http://127.1/`、
  `http://0x7f000001/`、`http://0177.0.0.1/`）的识别；**先修闸门、再放开角色门**，两步绑在一起，
  也是这次升级为什么没有单独的「只放开角色门」选项。

### 查看日志

```bash
docker compose logs -f octoever      # 主服务，Ctrl+C 退出
docker compose logs -f reranker      # 精排服务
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
docker compose down                  # 停止全部（数据保留）
docker compose up -d                 # 再次启动
```

---

## 4. Docker Compose 服务一览

| 服务 | 端口 | 说明 | 内存 |
|------|------|------|------|
| `octoever` | 8000 | FastAPI 主应用 + 内嵌前端页面 | 1.5G 限制 |
| `reranker` | 8002 | Cross-Encoder 精排服务（独立的 BGE 模型服务） | 1.5G 限制 |
| `chromadb` | 内部 | ChromaDB 向量数据库（`chromadb/chroma:1.5.9`），仅内部访问 | - |
| `mysql` | 内部 | MySQL 8.0（元数据库 + 业务数据库宿主），仅内部访问 | 512M 限制 |
| `redis` | 内部 | Redis 7（试抓预览快照缓存等；纯 TTL 缓存、重启清空不落盘），仅内部访问 | 128M 限制 |

> `postgres` 服务在 compose 里默认仍是**注释掉的**（可选），MySQL 已默认启用。
> `redis` 是纯 TTL 缓存（试抓预览快照缓存等），连不上时功能自动降级为 no-op（缓存关闭、主功能不受影响），不会拖垮主应用。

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

> 以 [src/octoever/main.py](../src/octoever/main.py) `_PAGES` 为准（2026-09-07 核对）。

| 路径 | 说明 |
|------|------|
| `/` | 工作台（NL→SQL 自然语言查询） |
| `/login` | 登录页 |
| `/dashboard` | 监控大盘 |
| `/board` | 业务看板（viewer 落地页） |
| `/crawl` | 爬虫采集台（`crawl-dist`） |
| `/extraction` | 智能提取（文件/DB → LLM → 结构化） |
| `/docs` | 知识库/业务文档管理页 |
| `/spaces` | 空间 |
| `/user` | 用户中心（账户/成员/审计） |
| `/share/{sid}` | 分享页 |

> ⚠️ `/docs` 被知识库页占用，**Swagger API 文档在 `/api/docs`**（`/openapi.json` 同源）。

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
| 端口被占用 | `lsof -ti:8000 \| xargs kill -9`（本地）或 `docker compose restart octoever` |
| ChromaDB 报错 | 删除 `data/chroma_server`（或 `data/chroma`）后重启重建索引 |
| LLM 报 401 | 检查 `OPENAI_API_KEY` 和 `OPENAI_BASE_URL`（DeepSeek 要带 `/v1`） |
| Reranker 不生效 | `docker compose ps reranker` 看是否 healthy；`docker compose logs reranker` 看是否 `模型加载成功` |
| Reranker 模型下载慢/失败 | 首次启动要下载 ~1.1GB 模型，耐心等待；网络受限可配置镜像 `HF_ENDPOINT=https://hf-mirror.com` |
| Reranker 报 `Permission denied: /app/data/huggingface/...` | 容器以非 root 用户 `octoever` 运行，宿主机 `data/` 目录不可写。执行 `chmod -R 777 data` 后 `docker compose up -d` |
| 日志出现 `Redis 不可用...缓存自动降级` | 试抓预览快照缓存连不上 Redis。检查 `REDIS_URL` 是否正确、容器是否 healthy（`docker compose ps redis`）。该降级是**预期行为**，缓存关闭不影响主功能；本地无 Redis 时可忽略此 WARN |
| 终止任务报 409「该任务正由其它服务实例执行」 | 该任务不在当前实例执行：给 `octoever` 加了 `--workers` / 多副本，或上次异常退出留下 running 残留行。**单实例**部署见第 4 节「已知限制 · 任务终止」——残留行由下一个调度 tick 接管处置，多实例则该缺口需先补跨进程终止 |
| 容器起不来 | 用 `docker compose up -d`（不是 restart）；改了 yml 或 env 后要先 down 再 up |
| 静态页面没更新 | 源码已挂载，`git pull` 后 `docker compose restart octoever` |

---

## 8. 更多资料

- **新手上手总纲**：[onboarding.md](onboarding.md)（权威现状，含文档可信度地图）
- 架构说明：[architecture.md](architecture.md)（已标过期，核心概念可读）
- 爬虫采集模块现状：[crawler-module-description.md](crawler-module-description.md)（在维护）
- 历史踩坑记录：[deploy-troubleshoot.md](deploy-troubleshoot.md)（已过时，仅作参考）
- 资源需求：[resource-requirements.md](resource-requirements.md)（已过时，仅作参考）
- 配置项完整说明：[../.env.example](../.env.example)
- 版本演进：[versions/](versions/)
