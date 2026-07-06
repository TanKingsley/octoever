# OctoEver 部署指南

> 版本：v0.11.12 | 最后更新：2026-07-06

## 快速启动（开发环境）

```bash
# 1. 安装 Python 依赖（含 pyotp 二次验证） pip install -e ".[dev]"

# 2. 配置 cp .env.example .env

# 编辑 .env，至少填入 LLM API Key、数据库连接、JWT_SECRET

# 3. 构建前端 (首次，可选 — 不构建也能用 CDN 模式) make frontend

# Vite 打包 14 个 SFC 组件 → src/nl2sql/static/dist/

# 4. 启动 ./run.sh

# → 工作台: http://localhost:8000

# → 用户中心: http://localhost:8000/user

# → API 文档: http://localhost:8000/docs

# → 监控大盘: http://localhost:8000/dashboard

# → 业务看板: http://localhost:8000/board

> **注意**：不构建前端也能启动，系统会自动使用 CDN 模式的 index.html。推荐构建以获得更好的性能。首次启动会自动执行用户数据迁移（补齐新字段），幂等安全。

**生成 JWT 密钥**（生产环境必做）：
```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
# 把输出填入 .env 的 JWT_SECRET
```

---

## Docker 生产部署（手把手完整版）

> 本文假设你有一台全新的云服务器，什么都没有装过。每一步都有详细解释。
> 目标：`https://你的域名` → Nginx(SSL) → OctoEver:8000 + ChromaDB

---

### 前置准备

你需要准备好以下东西：

| 准备项 | 说明 | 去哪搞 |
|--------|------|--------|
| 一台云服务器 | Ubuntu 22.04，2 核 4G 起步 | 阿里云/腾讯云/AWS 买一台 |
| 一个域名 | 例如 `nl2sql.yourcompany.com` | 域名注册商（阿里云/腾讯云/Cloudflare） |
| DNS 解析 | 把域名指向服务器 IP | 域名控制台 → 添加 A 记录 → 填服务器 IP |
| LLM API Key | DeepSeek / OpenAI 的 Key | 对应平台申请 |
| 数据库 | MySQL/PostgreSQL，OctoEver 需要连的库 | 你已有的数据库 |

---

### 第 1 步：登录服务器

打开你电脑的终端（Mac：启动台搜"终端"，Windows：Win+R 输入 `cmd`）：

```bash
# 替换成你的服务器 IP
ssh root@你的服务器IP

# 第一次登录会问 "Are you sure"，输入 yes 回车
# 输入服务器密码（不会显示星号，正常）
```

登录成功后你会看到类似 `root@servername:~#` 的提示符，说明进去了。

---

### 第 2 步：安装 Docker

```bash
# 一键安装 Docker（官方脚本）
curl -fsSL https://get.docker.com | bash

# 安装完你会看到 "Docker installed successfully" 之类的提示

# 把当前用户加入 docker 组，这样不用每次 sudo
sudo usermod -aG docker $USER

# 退出 SSH，重新登录使权限生效
exit
ssh root@你的服务器IP

# 验证 Docker 是否装好
docker --version
# 应该输出类似 "Docker version 27.x.x"
```

---

### 第 3 步：把代码传到服务器

有两种方式，选一种：

**方式 A：Git 克隆（推荐，你有 GitHub/Gitee 仓库的话）**

```bash
# 在服务器上执行
cd /opt
git clone https://github.com/你的用户名/你的仓库.git octoever
cd octoever
```

**方式 B：直接上传（没有 Git 仓库的话）**

在你本地电脑的终端（不是服务器）：

```bash
# 先把整个项目打包
cd /Users/changc_cq/nl2sql-project
tar czf octoever.tar.gz --exclude='data' --exclude='__pycache__' --exclude='.git' --exclude='node_modules' .

# 上传到服务器
scp octoever.tar.gz root@你的服务器IP:/opt/
```

回到服务器：

```bash
cd /opt
tar xzf octoever.tar.gz -C octoever
cd octoever
```

---

### 第 4 步：生成 JWT 密钥

```bash
# 生成一个随机密钥，用于 JWT 签名
python3 -c "import secrets; print(secrets.token_hex(32))"

# 终端会输出一串 64 字符的随机字符串，例如：
# e08ea32648310506587c1fcf495d8b23ec7a2656c385f9d926376ff1b6a8aacf
#
# ⚠️ 复制这串字符，下一步要用！
```

---

### 第 5 步：配置 .env 文件

```bash
# 创建配置文件
nano .env
```

复制以下内容粘贴进去（终端里 `Ctrl+Shift+V` 粘贴）：

```ini
# ===== 必填项，不填服务起不来 =====
DATABASE_URL=mysql+pymysql://用户名:密码@数据库IP:3306/库名
OPENAI_API_KEY=sk-你的APIKey
JWT_SECRET=第4步生成的随机字符串

# ===== 域名（先填服务器IP，等配置完 HTTPS 再改） =====
CORS_ORIGINS=http://你的服务器IP:8000

# ===== LLM 模型 =====
LLM_PROVIDER=openai
SQL_GEN_MODEL=deepseek-chat
LIGHT_MODEL=deepseek-v4-flash
OPENAI_BASE_URL=https://api.deepseek.com/v1

# ===== 安全 =====
RATE_LIMIT_PER_MINUTE=120

# ===== 其他（用默认值就行） =====
ALLOW_EXECUTION=true
SQL_TIMEOUT=30
MAX_RESULT_ROWS=1000
LOG_FORMAT=text
EMBEDDING_PROVIDER=local
EMBEDDING_MODEL=all-MiniLM-L6-v2
CACHE_ENABLED=true
```

替换说明：
- `用户名:密码@数据库IP:3306/库名` → 改成你真实的数据库连接信息
- `sk-你的APIKey` → 改成你 LLM 平台的 Key
- `你的服务器IP` → 改成服务器的公网 IP
- `JWT_SECRET=` 后面粘贴第 4 步生成的随机串

编辑完按 `Ctrl+O` 回车保存，`Ctrl+X` 退出。

---

### 第 6 步：构建 Docker 镜像 + 启动

```bash
# 构建镜像（首次需要 3-5 分钟，会下载 Python 依赖 + 嵌入模型）
docker compose build

# 启动所有服务（OctoEver + ChromaDB）
docker compose up -d

# 查看服务状态（等 octoever 变成 healthy）
docker compose ps

# 如果看到 octoever 状态是 "healthy"，说明启动成功
# 如果是 "starting" 或 "unhealthy"，等 30 秒再看
```

查看日志确认没有报错：

```bash
docker compose logs octoever --tail 50

# 应该看到类似：
# 🚀 NL2SQL 服务启动
# ✅ 配置校验通过
# ✅ 嵌入模型预热完成
```

此时 `http://你的服务器IP:8000` 在浏览器里应该能打开了。

**常见错误**：

| 日志提示 | 解决 |
|---------|------|
| `JWT_SECRET 仍为默认开发密钥` | 第 5 步 JWT_SECRET 填了默认值，改成随机串 |
| `DATABASE_URL 未配置` | 检查 .env 里 DATABASE_URL |
| `LLM provider=openai 但 OPENAI_API_KEY 未设置` | 检查 API Key |
| `ChromaDB 持久化目录不可写` | `mkdir -p data/chroma_server` |

---

### 第 7 步：配置 DNS（域名解析）

去你的域名注册商（阿里云/腾讯云/Cloudflare）的 DNS 管理页面：

1. 添加一条 **A 记录**
   - 主机记录：`nl2sql`（或你想要的子域名）
   - 记录类型：`A`
   - 记录值：`你的服务器公网IP`
   - TTL：默认 600

2. 等 2-5 分钟生效，验证：
```bash
# 在服务器上执行
ping 你的域名

# 应该解析到你的服务器 IP
```

---

### 第 8 步：安装 Nginx 反向代理

```bash
# 安装 Nginx
sudo apt update
sudo apt install -y nginx
```

创建 Nginx 配置文件：

```bash
sudo nano /etc/nginx/sites-available/octoever
```

粘贴以下内容（**把 `你的域名` 全部替换成你的真实域名**）：

```nginx
server {
    listen 80;
    server_name 你的域名;

    # 上传文件大小限制
    client_max_body_size 50m;

    location / {
        # 转发给本机的 OctoEver 容器（端口 8000）
        proxy_pass http://127.0.0.1:8000;

        # 把客户端的真实 IP 和域名传给后端
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        # SSE 流式查询必须关缓冲
        proxy_buffering off;
        proxy_read_timeout 120s;
    }
}
```

保存退出（`Ctrl+O` → `Ctrl+X`），然后启用：

```bash
# 启用这个站点
sudo ln -sf /etc/nginx/sites-available/octoever /etc/nginx/sites-enabled/

# 删掉默认站点
sudo rm -f /etc/nginx/sites-enabled/default

# 检查配置有没有语法错误
sudo nginx -t
# 应该输出 "syntax is ok" 和 "test is successful"

# 重载 Nginx
sudo systemctl reload nginx
```

现在浏览器访问 `http://你的域名` 应该能看到 OctoEver 了。

---

### 第 9 步：配置 HTTPS（SSL 证书）

```bash
# 安装 Certbot（Let's Encrypt 官方工具）
sudo apt install -y certbot python3-certbot-nginx

# 签发 SSL 证书
sudo certbot --nginx -d 你的域名

# 执行过程中会问你：
# 1. 输入邮箱（用于证书到期提醒）→ 输入你的邮箱回车
# 2. 同意服务条款 → 输入 Y 回车
# 3. 是否接收推广邮件 → 输入 N 回车
# 完成后会显示 "Congratulations!"
```

验证证书和自动续期：

```bash
# 检查浏览器访问 https://你的域名 → 地址栏应显示 🔒

# 确认证书自动续期（Certbot 已自动添加定时任务）
sudo certbot renew --dry-run
# 输出 "Congratulations, all renewals succeeded" 说明续期配置正确
```

---

### 第 10 步：更新 CORS + 重启应用

```bash
# 更新 .env 中的域名（从 IP 改成 https 域名）
nano .env
# 找到 CORS_ORIGINS 那行，改成：
# CORS_ORIGINS=https://你的域名
# Ctrl+O 保存，Ctrl+X 退出

# 重启应用使配置生效
docker compose up -d --force-recreate octoever
```

---

### 第 11 步：配置防火墙

```bash
# 安装 ufw
sudo apt install -y ufw

# 放行必要端口
sudo ufw allow 22/tcp        # SSH，别把自己锁外面
sudo ufw allow 80/tcp        # HTTP
sudo ufw allow 443/tcp       # HTTPS

# 开启防火墙
sudo ufw enable
# 提示 "Command may disrupt existing ssh connections" 输入 y 回车

# 确认规则
sudo ufw status verbose
# 应该看到 22/80/443 ALLOW，其余 DENY
```

---

### 第 12 步：验证全部正常

在浏览器里逐一检查：

| 验证项 | 操作 | 预期 |
|--------|------|------|
| HTTPS | 打开 `https://你的域名` | 🔒 锁标志，登录页 |
| 登录 | `admin` / `admin123` | 进入工作台 |
| 查询 | 输入"统计本月数据" | 返回结果表格 |
| API 文档 | `https://你的域名/docs` | Swagger 页面 |
| 用户中心 | `https://你的域名/user` | 个人资料页 |
| 操作审计 | 用户中心→审计 Tab | 有登录记录 |

---

### 第 13 步：修改默认密码

```bash
# 登录后的第一件事：改密码！
# 工作台 → 左下角用户图标 → 修改密码
# 或：用户中心(/user) → 修改密码
```

---

### 日常维护命令

```bash
# 查看日志
docker compose logs -f octoever --tail 100

# 重启服务（改了 .env 之后）
docker compose up -d --force-recreate octoever

# 更新代码 + 重启
git pull
docker compose build octoever
docker compose up -d --force-recreate octoever

# 查看资源占用
docker stats

# 备份数据（重要！定期做）
tar czf backup-$(date +%Y%m%d).tar.gz data/

# 查看磁盘
df -h
```

---

### Docker Compose 服务说明

| 服务 | 说明 |
|------|------|
| octoever | FastAPI 应用，`restart: unless-stopped`，1G 内存 / 2 CPU |
| chromadb | ChromaDB 向量数据库，仅内部访问，`IS_PERSISTENT=TRUE` |

如果需要 PostgreSQL 本地实例，在 `docker-compose.yml` 中取消 `postgres` 服务的注释即可。

---

## 生产环境检查清单

| 检查项 | 说明 |
|--------|------|
| `.env` `JWT_SECRET` | **必须改为 32 字节以上随机字符串**（v0.11.12+ 默认密钥拒绝启动） |
| `.env` `OPENAI_API_KEY` | 填入 LLM API Key |
| `.env` `DATABASE_URL` | 确认指向生产库（支持 MySQL/PG/SQLite/Oracle） |
| `.env` `CORS_ORIGINS` | **公网部署必改**：设为 `https://你的域名`（v0.11.12+） |
| `.env` `RATE_LIMIT_PER_MINUTE` | 建议 120-300，默认 120（v0.11.12+ 默认开启） |
| `.env` `EMBEDDING_PROVIDER` | `local` 首次需下载模型 ~100MB，建议提前下载 |
| `.env` `MAX_USERS_PER_TENANT` | 成员数上限，默认 50 |
| `.env` `LOG_FORMAT` | 生产建议 `json`（结构化日志） |
| 前端构建 | 生产环境执行 `make frontend` 构建优化版 |
| 静态资源 | 确保 `static/js/lib/echarts/` 下包含 `echarts-gl.min.js` 和 `echarts-wordcloud.min.js` |
| 端口 | 默认 8000，可通过 `--port` 或 `.env` 中 `API_PORT` 修改 |
| 默认账号 | `admin / admin123`，首次登录后立即修改密码 |
| HTTPS | 建议前置 Nginx/Caddy 做 SSL 终止，JWT 不应明文传输 |

---

## 依赖清单

```bash
# 核心依赖 (pyproject.toml)
fastapi>=0.115.0          # Web 框架
uvicorn[standard]>=0.30   # ASGI 服务器
langchain>=0.3.0          # LLM 框架
sqlalchemy>=2.0.0         # 数据库 ORM
chromadb>=0.5.0           # 向量数据库
sentence-transformers>=3.0 # 本地 Embedding
sqlglot>=25.0.0           # SQL AST 解析
pyotp>=2.9.0              # TOTP 二次验证
PyJWT>=2.8.0              # JWT 认证
bcrypt>=4.1.0             # 密码哈希
openpyxl>=3.1.0           # Excel 导出
prometheus-fastapi-instrumentator>=7.0  # Prometheus 监控

# 前端 (自动加载，无需手动安装)
Vue 3 (CDN)               # 前端框架
ECharts 5                 # 图表渲染
echarts-gl 2              # 3D 图表 (static/js/lib/echarts/)
echarts-wordcloud 2       # 词云 (static/js/lib/echarts/)
CodeMirror                # SQL 编辑器
```

---

## 初始化

```bash
# 创建测试数据（users + orders 两张示例表）
make db-init

# 清除所有数据重新开始
make clean
make reset      # clean + db-init
```

---

## 日常运维

```bash
make frontend      # 构建前端（首次 + 改前端代码后）
make frontend-dev  # 启动前端开发服务器 (localhost:5173, 热更新)
make dev           # 启动 Python 后端 (PYTHONPATH=src)
make test          # 运行测试 (30 个测试文件, 60% 覆盖率要求)
make test-cov      # 运行测试 + 覆盖率报告
make lint          # ruff 代码检查
make docker        # 构建镜像 + 启动 Docker Compose
make logs          # 查看日志（需配置日志文件）
make shell         # Python shell (nl2sql 已导入)
make bench         # 性能基准测试
```

---

## 新增页面

| 路径 | 说明 | 权限 |
|------|------|------|
| `/` | 工作台（NL→SQL 查询） | 登录用户 |
| `/user` | 用户中心（账户概览/成员管理/操作审计） | 登录用户 |
| `/dashboard` | 监控大盘 | 登录用户 |
| `/board` | 业务看板 | 登录用户 |
| `/login` | 登录页 | 公开 |

---

## 故障排查

| 问题 | 解决 |
|------|------|
| 端口占用 | `lsof -ti:8000 \| xargs kill -9` |
| 模型下载慢 | 设置 `HF_HUB_OFFLINE=1` 使用本地缓存 |
| ChromaDB 报错 | `rm -rf data/chroma` 重建索引 |
| 首次查询慢 | Embedding 模型需首次加载（~5s），后续秒回 |
| LLM 401 | 检查 API Key + Base URL（DeepSeek 默认已含 `/v1`） |
| 新用户无法登录 | 确认服务已重启（数据迁移在启动时执行） |
| 看板 3D/词云图表空白 | 确认 `static/js/lib/echarts/` 下有 `echarts-gl.min.js` 和 `echarts-wordcloud.min.js` |
| 用户中心页面空白 | 确认已加载 `app-store.js`（JWT 拦截器） |
