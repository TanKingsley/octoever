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

### 第 8 步：安装 Nginx 反向代理（详细版）

> **前置知识**：
> - **Nginx 是什么**：一个轻量级 Web 服务器，在这里充当"前台接待"——外面来的请求先到 Nginx，Nginx 再转发给后面的 OctoEver。
> - **为什么要装**：有了 Nginx 才能配 HTTPS（🔒），而且可以隐藏 OctoEver 的 8000 端口，用户只需访问标准 80 端口。
> - **不影响现有访问**：装完 Nginx 后，`http://IP:8000` 照样能直接访问 OctoEver。Nginx 只是多开了一条路：`http://IP` 也能访问。
> - **执行位置**：以下所有命令都在**服务器终端**执行（SSH 进去）。

#### 8.1 安装 Nginx

```bash
# ===== 在服务器上执行 =====

# 更新软件包列表（养成习惯，装任何东西前先 update）
sudo apt update

# 安装 Nginx
sudo apt install -y nginx
#        ↑     ↑  ↑
#        |     |  表示"对后续所有确认问题自动回答 yes"，不用手动确认
#        |     要安装的软件包名
#        安装命令（apt = Advanced Package Tool，Ubuntu 的软件商店）
```

**验证安装成功**：

```bash
# 查看 Nginx 是否在运行（应该显示绿色的 "active (running)"）
sudo systemctl status nginx

# 按 q 退出状态页面
```

> **如果没起来**，手动启动：`sudo systemctl start nginx`

#### 8.2 创建 Nginx 配置文件

Nginx 的配置放在 `/etc/nginx/sites-available/`，然后在 `/etc/nginx/sites-enabled/` 里创建一个快捷方式（软链接）来启用。

```bash
# ===== 在服务器上执行 =====

# 用 nano 编辑器创建一个新配置文件
sudo nano /etc/nginx/sites-available/octoever
#        ↑          ↑                  ↑
#        |          所有站点配置文件     你的站点配置文件名（随便取）
#        Ubuntu 自带的文本编辑器
```

nano 打开后是空白的，**粘贴**以下内容（终端里用 `Ctrl+Shift+V` 粘贴，或鼠标右键粘贴）：

```nginx
# ===== OctoEver 反向代理配置 =====
# 这段配置的意思是：Nginx 监听 80 端口，把收到的请求都转发给本机 8000 端口的 OctoEver

server {
    # 监听 80 端口（HTTP 标准端口）
    listen 80;

    # 用 "_" 表示"匹配所有域名和 IP"，等你有了域名再改成域名
    server_name _;

    # 允许上传最大 50MB 的文件
    client_max_body_size 50m;

    # "/" 表示"所有 URL 路径"都走这个规则
    location / {
        # 把请求转发给本机（127.0.0.1）的 8000 端口，也就是 OctoEver
        proxy_pass http://127.0.0.1:8000;

        # ---- 下面四行：把客户端的真实信息传给 OctoEver ----
        # 不然 OctoEver 看到的来源全是 127.0.0.1
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        # ---- SSE 流式查询专用配置 ----
        # 必须关闭缓冲，否则 SSE 的实时推送会被 Nginx 攒起来延迟发送
        proxy_buffering off;

        # 查询超时设为 120 秒（长查询不能断）
        proxy_read_timeout 120s;
    }
}
```

**保存退出**：

```
按 Ctrl+O  →  回车确认  →  Ctrl+X 退出
   ↑               ↑              ↑
  "WriteOut"    确认文件名     退出 nano
 （写入文件）
```

> **nano 使用小贴士**：底部 `^O` 表示 `Ctrl+O`，`^X` 表示 `Ctrl+X`。"^" 就是 Ctrl 键。

#### 8.3 启用配置

```bash
# ===== 在服务器上执行 =====

# 1. 创建软链接（相当于 Windows 的"创建快捷方式"）
#    sites-available/ = 放配置文件的地方
#    sites-enabled/   = 放启用的快捷方式
sudo ln -sf /etc/nginx/sites-available/octoever /etc/nginx/sites-enabled/
#    ↑  ↑   ↑                            ↑
#    |  |   源文件                        快捷方式位置
#    |  强制覆盖（如果已存在同名的）
#    创建链接(link)

# 2. 删除 Nginx 自带的默认站点（不删会干扰我们的配置）
sudo rm -f /etc/nginx/sites-enabled/default

# 3. 检查配置语法有没有错误（非常重要！）
sudo nginx -t
# 应该输出两行：
#   nginx: the configuration file ... syntax is ok
#   nginx: configuration file ... test is successful
# 如果不是，说明你粘贴的内容有问题，回到 8.2 检查

# 4. 重载 Nginx（加载新配置，不中断现有连接）
sudo systemctl reload nginx
```

**验证**：浏览器访问 `http://你的服务器IP`（不带 `:8000`），应该也能看到 OctoEver 登录页了。

> **两种访问方式同时可用**：
> - `http://服务器IP` → Nginx 转发 → OctoEver ✅（新方式）
> - `http://服务器IP:8000` → 直连 OctoEver ✅（老方式，不受影响）

---

### 第 9 步：配置 HTTPS（SSL 证书）— 等域名生效后再做

> **SSL 证书是什么**：网站的数字身份证。有了它浏览器地址栏会显示 🔒，数据全程加密传输。
>
> **什么时候做这一步**：等你的域名 DNS 解析生效后（`ping 你的域名` 返回服务器 IP 就行）。

#### 9.1 准备工作：确认域名解析生效

```bash
# ===== 在服务器上执行 =====

# 如果能 ping 通并显示你的服务器 IP，说明 DNS 已生效，可以继续
ping -c 2 你的域名
#     ↑ 只发2个包，够判断了
```

#### 9.2 更新 Nginx 配置中的 server_name

```bash
# ===== 在服务器上执行 =====

sudo nano /etc/nginx/sites-available/octoever

# 找到 server_name _; 这一行，把 _ 改成你的域名，例如：
#   server_name nl2sql.yourcompany.com;
#
# 保存退出：Ctrl+O → 回车 → Ctrl+X

# 检查语法 + 重载
sudo nginx -t && sudo systemctl reload nginx
```

#### 9.3 安装 Certbot + 签发免费 SSL 证书

```bash
# ===== 在服务器上执行 =====

# 1. 安装 Certbot（Let's Encrypt 官方工具，免费签发 SSL 证书）
sudo apt install -y certbot python3-certbot-nginx

# 2. 签发证书（一条命令搞定！）
sudo certbot --nginx -d 你的域名
```

执行 `certbot --nginx` 过程中会问你三个问题：

| 提示 | 你输入 | 说明 |
|------|--------|------|
| `Enter email address` | 你的邮箱 | 用于证书到期前 30 天邮件提醒你 |
| `(A)gree/(C)ancel` | `Y` | 同意 Let's Encrypt 服务条款 |
| `(Y)es/(N)o` → 是否接收推广邮件 | `N` | 建议不接收 |

完成后会显示 **"Congratulations!"**——证书安装成功。Nginx 配置会自动更新，Certbot 会替你改好。

#### 9.4 验证自动续期

```bash
# ===== 在服务器上执行 =====

# Let's Encrypt 证书有效期 90 天，Certbot 安装时已自动加了续期定时任务
# 模拟续期确认一切正常：
sudo certbot renew --dry-run

# 输出 "Congratulations, all renewal attempts succeeded" 就说明 OK
```

#### 9.5 更新应用配置

```bash
# ===== 在服务器上执行 =====

# 1. 更新 .env 中的 CORS 允许来源（从 httpIP 改成 https域名）
sudo nano /opt/octoever/.env

# 找到 CORS_ORIGINS 那一行，改成：
#   CORS_ORIGINS=https://你的域名
# （如果已经有其他值，用英文逗号分隔）

# 2. 重启应用
cd /opt/octoever
docker compose restart octoever
```

**验证**：浏览器访问 `https://你的域名`，地址栏应显示 🔒。

---

### 第 10 步：配置防火墙（只放必要的端口）

```bash
# ===== 在服务器上执行 =====

# 1. 安装 ufw（Uncomplicated FireWall，Ubuntu 自带的简易防火墙）
sudo apt install -y ufw

# 2. 放行必要端口
sudo ufw allow 22/tcp         # SSH 远程登录（必须放行！不然下次连不上了）
sudo ufw allow 80/tcp         # HTTP
sudo ufw allow 443/tcp        # HTTPS

# 3. 启用防火墙
sudo ufw enable
# 提示 "Command may disrupt existing ssh connections" 时输入 y 回车
# （不用担心，我们已经放了 22 端口，SSH 不会断）

# 4. 查看当前规则，确认没问题
sudo ufw status verbose
# 应该看到：
#   22/tcp   ALLOW IN  Anywhere
#   80/tcp   ALLOW IN  Anywhere
#   443/tcp  ALLOW IN  Anywhere
```

> **可选的**：确认 Nginx HTTPS 正常工作后，可以关闭 OctoEver 的 8000 端口直接暴露：
> ```bash
> # 编辑 docker-compose.yml，把 ports 的 "8000:8000" 改成 "127.0.0.1:8000:8000"
> # 这样 8000 端口只监听本机，外面访问不了，更安全
> ```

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
