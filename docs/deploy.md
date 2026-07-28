# OctoEver 部署指南

> 版本：v0.14.1 | 最后更新：2026-07-28

---

## 快速启动（开发环境）

```bash
# 1. 安装依赖
pip install -e ".[dev]"

# 2. 配置
cp .env.example .env
# 编辑 .env，至少填入 LLM API Key、数据库连接、JWT_SECRET

# 3. 启动
./run.sh

# → 工作台: http://localhost:8000
# → 智能提取: http://localhost:8000/extraction
# → 用户中心: http://localhost:8000/user
# → API 文档: http://localhost:8000/docs
# → 监控大盘: http://localhost:8000/dashboard
# → 业务看板: http://localhost:8000/board
```

---

## Docker 生产部署

> 目标：`https://你的域名` → Nginx(SSL) → OctoEver:8000 + ChromaDB

---

### 前置准备

| 准备项 | 说明 |
|--------|------|
| 云服务器 | Ubuntu 22.04，2 核 4G 起步 |
| 域名 | 指向服务器 IP |
| LLM API Key | DeepSeek / OpenAI 等 |
| 数据库 | MySQL/PostgreSQL |

---

### 第 1 步：登录服务器 + 安装 Docker

```bash
ssh root@你的服务器IP

# 安装 Docker
curl -fsSL https://get.docker.com | bash
sudo usermod -aG docker $USER
exit  # 重新登录使权限生效
```

---

### 第 2 步：拉代码

```bash
cd /opt
git clone https://github.com/TanKingsley/octoever.git
cd octoever
```

---

### 第 3 步：配置 .env

```bash
# 生成 JWT 密钥
python3 -c "import secrets; print(secrets.token_hex(32))"

# 创建 .env
nano .env
```

```ini
# ===== 必填 ====
DATABASE_URL=mysql+pymysql://用户名:密码@数据库IP:3306/库名
OPENAI_API_KEY=sk-你的APIKey
JWT_SECRET=上一步生成的随机字符串

# ===== 域名 ====
CORS_ORIGINS=http://你的服务器IP:8000

# ===== LLM ====
LLM_PROVIDER=openai
LIGHT_MODEL=deepseek-v4-flash
OPENAI_BASE_URL=https://api.deepseek.com/v1

# ===== 安全 ====
RATE_LIMIT_PER_MINUTE=120

# ===== 其他 ====
ALLOW_EXECUTION=true
EMBEDDING_PROVIDER=local
```

---

### 第 4 步：构建 + 启动

```bash
# 首次构建（3-5 分钟）
docker compose build

# 启动
docker compose up -d

# 查看状态
docker compose ps
docker compose logs octoever --tail 50
```

---

### 第 5 步：配置 Nginx + HTTPS

参考部署指南 8-9 步，或使用你已有的 Nginx 配置。关键配置：

```nginx
server {
    listen 80;
    server_name 你的域名;
    client_max_body_size 50m;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_buffering off;          # SSE 必须
        proxy_read_timeout 120s;      # 长查询
    }
}
```

HTTPS 证书：
```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d 你的域名
```

---

### 日常更新代码

**重要：docker-compose.yml 已配置 `./src:/app/src:ro` 源码挂载，改代码无需重建镜像。**

```bash
cd /opt/octoever
git pull
docker compose restart octoever    # 5 秒完成
```

如果有新依赖或 Dockerfile 有变化才需要重建：
```bash
git pull
docker compose build --no-cache
docker compose up -d
```

---

### 备份数据

```bash
tar czf backup-$(date +%Y%m%d).tar.gz data/
```

---

### Docker Compose 服务

| 服务 | 端口 | 说明 |
|------|------|------|
| octoever | 8000 | FastAPI 应用 + 内嵌前端页面，512M 内存 / 2 CPU |
| reranker | 8002 | Cross-Encoder 精排服务，2G 内存 / 2 CPU |
| chromadb | 内部 | ChromaDB 向量数据库，仅内部访问 |

---

## 所有页面

| 路径 | 说明 |
|------|------|
| `/` | 工作台（NL→SQL 查询） |
| `/extraction` | 智能提取（文件/DB → LLM → 结构化） |
| `/user` | 用户中心（账户/成员/审计） |
| `/dashboard` | 监控大盘 |
| `/board` | 业务看板 |
| `/login` | 登录页 |
| `/share/{sid}` | 分享页 |
| `/docs` | Swagger API 文档 |

---

## 故障排查

| 问题 | 解决 |
|------|------|
| 端口占用 | `lsof -ti:8000 \| xargs kill -9` |
| ChromaDB 报错 | `rm -rf data/chroma_server` 重建 |
| LLM 401 | 检查 API Key + Base URL |
| 静态文件没更新 | `git pull` + `docker compose restart`（源码已挂载） |
| 容器起不来 | `docker compose up -d`（不是 restart，yml 有改动时） |
| 备案号不显示 | 确认已 `git pull` 到最新代码 |
| Reranker 不生效 | 检查 `docker compose ps reranker` 是否 healthy，查看日志 `docker compose logs reranker` |
| Reranker 模型未下载 | reranker 容器首次启动自动下载 ~1.1GB，需 5-10 分钟（取决于网络），观察日志等待 `模型加载成功` |
