
# OctoEver 部署指南

## 快速启动（开发环境）

```bash
# 1. 安装 Python 依赖
pip install -e ".[dev]"

# 2. 配置
cp .env.example .env
# 编辑 .env，填入 OPENAI_API_KEY 和 DATABASE_URL

# 3. 构建前端 (首次)
make frontend
# Vite 打包 → src/nl2sql/static/dist/

# 4. 启动
./run.sh
# → http://localhost:8000
```

> **注意**：不构建前端也能启动，系统会自动使用旧版 CDN 模式的 index.html。
> 推荐构建以获得更好的性能（133KB vs CDN Vue ~200KB）。

## Docker 部署

```bash
docker compose up -d
# → App: http://localhost:8000
# → ChromaDB: http://localhost:8001
```

## 生产环境检查清单

| 检查项 | 说明 |
|--------|------|
| `.env` | `jwt_secret` 改为 32 字节以上随机字符串（生产必须） |
| `.env` | `api_key` 留空，认证以 JWT 多租户模式运行 |
| 数据库 | 确认 `DATABASE_URL` 指向生产库 |
| 模型 | `EMBEDDING_PROVIDER=local` 首次需下载 ~100MB |
| 端口 | 默认 8000，可通过 `--port` 修改 |
| 日志 | `run.sh` 启动时输出到终端，可重定向到文件 |

## 初始化

```bash
# 创建测试数据
make db-init

# 交互式配置向导
nl2sql init
```

## 日常运维

```bash
make frontend      # 构建前端（首次 + 改前端代码后）
make frontend-dev  # 启动前端开发服务器 (localhost:5173, 热更新)
make dev           # 启动 Python 后端
make test          # 运行测试 (385 tests)
make clean         # 清除数据重来
make logs          # 查看日志（需配置日志文件）
make docker        # 构建并启动 Docker
```

## 故障排查

| 问题 | 解决 |
|------|------|
| 端口占用 | `k8`（或 `lsof -ti:8000 \| xargs kill -9`） |
| 模型下载慢 | 设置 `HF_HUB_OFFLINE=1` 使用本地缓存 |
| ChromaDB 报错 | `rm -rf data/chroma` 重建 |
| 首次查询慢 | 嵌入模型需首次加载（~5s），后续秒回 |
| LLM 401 | 检查 API Key + Base URL（DeepSeek 需 `/v1` 后缀） |
