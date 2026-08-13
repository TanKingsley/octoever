# OctoEver 资源要求

> ⚠️ **本文档已过时，仅作历史参考。** 内容基于 v0.10.4（2026-06-28），其中包名 `nl2sql` 已改为 `octoever`、默认账号已变更、架构已引入 MySQL 元数据库与独立 Reranker 服务。最新部署与资源信息请参考：[deploy.md](deploy.md) 与 [architecture.md](architecture.md)。

> 版本：v0.10.4 | 最后更新：2026-06-28

本文档详尽说明 OctoEver 项目的运行环境要求、资源占用和优化建议。

---

## 1. 硬件要求

### 最低配置

| 资源 | 要求 | 说明 |
|---|---|---|
| CPU | 2 核 | 1 核可勉强运行，Embedding 编码会明显变慢 |
| 内存 | 1 GB | Python 进程约 200-400MB，需留余量给 OS |
| 磁盘 | 5 GB | 含 Python 依赖（~700MB）+ Embedding 模型（~80MB）+ 运行数据 |
| 网络 | 出站 HTTPS | 调用 LLM API（DeepSeek / OpenAI / Anthropic） |

### 推荐配置

| 资源 | 要求 | 说明 |
|---|---|---|
| CPU | 4 核 | Embedding 编码可并行，查询响应更快 |
| 内存 | 2 GB | 为 ChromaDB 缓存和并发请求留余量 |
| 磁盘 | 10 GB | 含 HuggingFace 缓存和 ChromaDB 数据增长 |
| 网络 | 低延迟 | LLM 调用延迟直接影响用户体验 |

---

## 2. 磁盘占用明细

### 2.1 源代码（~3 MB）

```
src/nl2sql/        2.8 MB    Python 源码 + 静态文件
  static/          1.6 MB    JS/CSS/HTML
  api/             0.2 MB    REST API
  其余模块         1.0 MB    DB/LLM/Semantic/Utils...
```

### 2.2 Python 依赖（~700 MB）

```
torch              441 MB    PyTorch（SentenceTransformer 的运行时）
transformers       104 MB    HuggingFace Transformers
numpy               36 MB    数值计算
sqlalchemy          19 MB    数据库连接
sqlglot              7 MB    SQL 解析器
chromadb             7 MB    向量数据库
sentence-transformers 5 MB  Embedding 封装
pydantic             4 MB    数据校验
fastapi              2 MB    Web 框架
langchain            1 MB    LLM 编排
bcrypt               1 MB    密码哈希
uvicorn            724 KB    ASGI 服务器
httpx              732 KB    HTTP 客户端
其他                ~70 MB   (onnxruntime, tokenizers, scipy, huggingface-hub...)
```

> **说明**：torch 和 transformers 是 SentenceTransformer 的运行时依赖。如果使用 OpenAI Embedding（`embedding_provider=openai`），可以移除这两个包，节省约 550MB。

### 2.3 Embedding 模型（~80 MB）

```
~/.cache/huggingface/hub/
  models--sentence-transformers--all-MiniLM-L6-v2/
    model.safetensors      ~45 MB    模型权重
    tokenizer.json          ~1 MB    分词器
    其他文件                ~34 MB    配置/词表/onnx
```

首次启动时自动从 HuggingFace 下载。设置 `HF_HUB_OFFLINE=1` 可使用本地缓存，避免重复下载。

### 2.4 运行时数据（初始 ~5 MB，持续增长）

```
data/
  chroma/            4.8 MB    ChromaDB 向量索引（SQLite + 段文件）
  default/           208 KB    JSON 配置（语义层、用户、历史等）
```

增长预期：

| 数据 | 增长速度 | 说明 |
|---|---|---|
| chroma/ | 每表 ~50KB | 表结构向量索引，表数量越多越大 |
| default/history.json | 每 1000 条 ~300KB | 最多 500 条 |
| default/annotations.json | 按标注量 | 手动标注的数据积累 |
| default/semantic.json | 每术语 ~1KB | 业务语义层配置 |

### 2.5 前端构建（可选，~80 MB）

```
frontend/
  node_modules/      78 MB     Vite + Vue 3 + 工具链
  src/               20 KB     14 个 SFC 组件源码
```

仅开发需要。运行时不需要 Node.js。

---

## 3. 运行时内存占用

### 3.1 Python 进程（~200-400 MB）

```
组件                      内存        说明
──────────────────────────────────────────
SentenceTransformer     ~100-200MB   加载 all-MiniLM-L6-v2 到内存
  - 模型权重              ~45MB       FP32 原始大小
  - PyTorch 运行时         ~50MB      计算图 + 梯度缓存
  - Tokenizer 缓存         ~10MB      词表 + 特殊 token
──────────────────────────────────────────
ChromaDB               ~50-100MB    嵌入式 SQLite 模式
  - 向量索引缓存           ~30MB      HNSW 图结构
  - SQLite 缓存            ~10MB      WAL 日志 + 页面缓存
  - 段缓存                 ~20MB      集合段文件
──────────────────────────────────────────
FastAPI + Uvicorn       ~30-50MB     ASGI 服务器
SQLAlchemy              ~5-10MB      DB 连接池
LangChain               ~10-20MB     LLM Agent 实例
Python 基础             ~20-30MB     解释器 + 标准库
──────────────────────────────────────────
总计                    ~200-400MB
```

### 3.2 峰值内存场景

| 场景 | 额外内存 | 说明 |
|---|---|---|
| Schema 索引初始化 | +50MB | 批量向量化表结构 |
| 大结果集返回 | +10-50MB | 取决于 `max_result_rows` |
| 并发请求 | +30MB/请求 | 主要来自 ChromaDB 并发读 |
| LLM 流式响应 | +5MB | SSE 缓冲区 |

**最坏情况**：冷启动 + Schema 索引 + 1 个并发查询 ≈ 500MB。

### 3.3 浏览器端（< 2 MB）

```
Vue 3 CDN          ~70KB   gzip
CodeMirror          ~50KB   SQL 编辑器
ECharts             ~800KB  图表（按需加载，看板/监控页）
app.js (旧版)       ~40KB   主应用
query-store.js      ~30KB   查询状态
app.css             ~10KB   样式
──────────────────────────
总计 (gzip)         ~1 MB
```

---

## 4. 网络要求

### 4.1 出站请求

| 目标 | 频率 | 大小 |
|---|---|---|
| LLM API (DeepSeek/OpenAI/Anthropic) | 每查询 1-3 次 | 请求 ~2KB，响应 ~1KB |
| HuggingFace Hub (首次) | 一次性 | 下载 ~80MB Embedding 模型 |
| OpenAI Embedding API (可选) | 每索引/检索 | 请求 ~5KB，响应 ~2KB |

### 4.2 入站请求

| 来源 | 端口 | 说明 |
|---|---|---|
| 浏览器 | 8000 | 工作台 + API 调用 |
| Prometheus (可选) | 8000 | `/metrics` 端点 |

---

## 5. 优化建议

### 5.1 降低内存

| 方案 | 节省 | 代价 |
|---|---|---|
| 使用 OpenAI Embedding | ~200MB | 需联网，每次检索调用 API（约 $0.0001/次） |
| ChromaDB 独立部署 | ~50MB | 需 Docker 或独立进程 |
| 减小 Embedding 维度 | ~20-50MB | 检索精度下降 |
| 限制历史/对话条数 | ~10-20MB | 多轮对话上下文减少 |

**推荐**：开发环境用本地 Embedding，生产环境可切换到 OpenAI Embedding 以降低内存压力。

### 5.2 降低磁盘

| 方案 | 节省 | 代价 |
|---|---|---|
| `pip install --no-cache-dir` | ~500MB | 每次重装需重新下载 |
| 移除 torch + transformers | ~550MB | 必须用 OpenAI Embedding |
| 定期清理 ChromaDB | ~5-50MB | 需重建索引 |

### 5.3 加速启动

| 方案 | 效果 | 代价 |
|---|---|---|
| `HF_HUB_OFFLINE=1` | 跳过网络检查 | 模型需已下载 |
| 预加载 Embedding 模型 | 首次查询快 3-5s | 启动慢 2-3s（默认已启用） |
| Docker 预构建镜像 | 秒级启动 | 需维护镜像 |

### 5.4 Docker 资源

```
docker-compose.yml:
  nl2sql:     ~500MB (Python + torch + 模型)
  chromadb:   ~200MB (独立 ChromaDB 服务)
  ────────────────────────────
  总计:       ~700MB
```

Docker 模式下 ChromaDB 独立运行，Python 进程内存降低约 50-100MB。

---

## 6. 环境兼容性

### 6.1 已验证环境

| OS | Python | Node.js | 状态 |
|---|---|---|---|
| macOS 14 (Apple Silicon) | 3.11 | 18 | ✅ 开发主力 |
| Linux (Docker) | 3.11-slim | — | ✅ 生产 |
| Windows | — | — | ⚠️ 未测试 |

### 6.2 Python 版本

| 版本 | 状态 |
|---|---|
| 3.11 | ✅ 推荐 |
| 3.12 | ✅ 可用 |
| 3.10 | ⚠️ 部分类型注解不兼容 |
| <3.10 | ❌ 不支持 |

### 6.3 数据库兼容

| 数据库 | 连接方式 | 状态 |
|---|---|---|
| SQLite | 本地文件 | ✅ 开发默认 |
| MySQL 5.7+ | pymysql | ✅ |
| PostgreSQL 13+ | psycopg2 | ✅ |
| Oracle 19c+ | oracledb | ⚠️ 需额外驱动 |
| MSSQL 2019+ | pyodbc | ⚠️ 需 ODBC 驱动 |

---

## 7. 性能基准

测试环境：macOS 14, Apple M2, 16GB RAM, Python 3.11

| 操作 | 耗时 | 说明 |
|---|---|---|
| 冷启动 | 8-15s | 含 Embedding 模型加载 |
| 热重启 | 2-3s | 模型已缓存 |
| 简单查询 (缓存命中) | 0.5-1s | 跳过 LLM 调用 |
| 简单查询 (LLM SQL 生成) | 2-5s | 含 API 往返 + 校验 |
| 复杂多表查询 | 5-10s | 含 DB 执行 |
| Schema 索引 (10 表) | 1-3s | 向量化 |
| Schema 检索 | 50-200ms | ChromaDB 查询 |
| 健康检查 | 10-50ms | `/api/v1/health` |
