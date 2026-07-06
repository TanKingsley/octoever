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

## Docker 部署

```bash
docker compose up -d

# → App: http://localhost:8000 (healthcheck 30s interval, 1G memory / 2 CPU limit)

# → ChromaDB Server: http://localhost:8001 (独立向量数据库, 持久化到 data/chroma_server/)
```

Docker Compose 包含：

| 服务 | 说明 |
|------|------|
| nl2sql | FastAPI 应用，`restart: unless-stopped`，healthcheck |
| chromadb | ChromaDB Server 独立容器，`IS_PERSISTENT=TRUE` |

可选的 PostgreSQL 服务（`docker-compose.yml` 中取消注释即可）。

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
