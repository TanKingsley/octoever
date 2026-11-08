# OctoEver

> **一个「数据供给 → 治理 → 问数」的数据平台。** 单 FastAPI 进程 + 四大引擎 + 一套 CDN 主工作台 + 三套 Vite 单页应用。

```text
公网数据 ──爬虫──→ 落库成表 ──抽取──→ 结构化结果 ──NL2SQL──→ 自然语言问答
          采集(crawl)     治理(extraction)    消费(nl2sql) + 语义层 / 看板 / 知识库
```

四个引擎**相对独立、可各自 import 运行**，共享一套叶子基建：LLM 客户端 · 成本记账 · 业务库连接 · 调度器 · 告警 · 向量库。

每条链路都自带观测与闸门，而不是靠"约定"：sqlglot **AST 只读校验** · 工具装配**准入闸门** · 人工审批与确认 · 审计留痕 · 成本按模块归属 · 失败分桶。

## 四个引擎

| 引擎 | 干什么 | 代码入口 | 页面 |
|---|---|---|---|
| **NL2SQL 问数** | 自然语言 → Schema 检索 → LLM 生成 SQL → AST 只读校验 → 执行 → 洞察 / 追问推荐 | `api/pipeline.py::run_pipeline()` → `db/executor.py` | `/`（CDN 主工作台） |
| **爬虫采集** | 公网页面 / 列表接口 → 抓取解析 → 落库成表 + 版本快照，供问数与抽取消费 | `crawl/routes.py` → `runner.py` → `engine.py` → `fetcher` / `parser` → `persist.py` | `/crawl` |
| **智能提取** | 文件 / 数据库 / 爬虫产物 → LLM → 结构化字段，写回业务库并刷新 Schema 索引 | `extraction/engine.py` + `extraction/dag_engine.py` | `/extraction` |
| **智能调度** | 一句话 → 模型自选工具（查库 / 翻文档 / 调外部 MCP 服务）→ 多步 → 合成答案 | `agent/loop.py` → `agent/tools.py` | `/agent` |

另有一层横切能力：**语义层**（术语 / 指标 / 关联注入问数）· **策展看板** · **知识库 RAG**（`semantic/` · `kb/` · `utils/board_store.py`），嵌在主工作台与 `/board`。

**引擎之间唯一的"接线点"**：采集 / 抽取把结果写进业务库后，调 `api/deps.py::ensure_schema_indexed()` 刷新问数的 Chroma Schema 索引 —— **新表立刻可被问**。

## 快速开始

### 本地（SQLite，3 步）

```bash
git clone <repo> && cd octoever
pip install -e ".[dev]"
cp .env.example .env      # 至少填 OPENAI_API_KEY；其余见下方「配置」
make db-init              # 造 dev 业务库示例表（users / orders）
make dev                  # → http://localhost:8000
```

`make dev` 展开就是 `PYTHONPATH=src python -m octoever.main`。

> ⚠️ 交互式 API 文档在 **`/api/docs`** —— `/docs` 这个路径被知识库页面占用了。

### Docker（7 个容器）

```bash
docker compose up -d      # → http://localhost:8000
```

| 容器 | 作用 | 端口 |
|---|---|---|
| `octoever` | 主应用（四大引擎 + 静态前端） | `8000:8000` |
| `reranker` | 重排侧车 | `8002:8002` |
| `asr` | 语音转写侧车（可选；刻意**不对外发端口**，浏览器够不着它，由主进程代理） | — |
| `sandbox` | 代码执行沙箱（可选；`run_python` 的执行体，network none + 只读根，走共享 unix socket） | — |
| `chromadb` | 向量库（仅容器内部访问） | — |
| `mysql` | 元数据库 | — |
| `redis` | 缓存 / 快照（连不上时**自动降级 no-op**，不阻塞主流程） | — |

> 部署细节 → [docs/deploy.md](docs/deploy.md)（活跃维护）；**升级已有部署** → [docs/server-upgrade-runbook.md](docs/server-upgrade-runbook.md)。
> ⚠️ 三个服务共用 `octoever:latest` 这一个镜像 ⇒ 改了 `Dockerfile` 或构建参数要**三个一起重建**。

## 页面清单

以 `main.py::_PAGES` 为准（运行时真实存在）：

| 路径 | 说明 |
|---|---|
| `/` | NL2SQL 主工作台（CDN，无构建步骤） |
| `/login` · `/user` | 登录 · 用户中心（含「我的消耗」） |
| `/dashboard` | 监控大盘 |
| `/board` | 业务看板（viewer 落地页） |
| `/crawl` | 爬虫采集台 |
| `/extraction` | 智能提取台 |
| `/agent` | 智能调度台 |
| `/spaces` | 空间管理（已并入 `/user?tab=spaces`；此处 **307 跳转**，别删） |
| `/docs` | 知识库 / 业务文档管理（KB 前台） |
| `/share/{sid}` | 分享页 |
| `/api/docs` | Swagger 交互式 API 文档 |

## 仓库结构

```text
octoever/
├── src/octoever/           后端主包（FastAPI 单体）
│   ├── main.py             app 定义 + lifespan（建表 / 一次性迁移 / 后台守护）+ 页面路由 + CLI
│   ├── config.py           pydantic-settings，读 .env
│   ├── models/             SQLAlchemy ORM（元数据库）
│   ├── api/                全部 REST 路由（routes.py 聚合）+ NL2SQL 管线
│   ├── auth/ admin/ middleware/      认证 · 平台管理 · 租户与限流中间件
│   ├── db/                 业务库连接器 · AST 只读执行器
│   ├── llm/ embedding/ schema/ fewshot/ validator/ cache/ conversation/   NL2SQL 引擎
│   ├── extraction/ chain/  智能提取引擎 + DAG 编排
│   ├── crawl/              爬虫采集引擎
│   ├── agent/              智能调度引擎：工具注册表 + 手写 agent 循环
│   ├── mcp/ mcp_ext/       MCP 服务端（对外暴露工具）/ 客户端（接入外部工具）
│   ├── skill_packs/        能力包（工具准入 + 策略外壳）
│   ├── semantic/ kb/ review/ stats/ cost/ alerts/ schedule/ interpreter/ confidence/
│   ├── background.py       常驻后台循环（邮件 / 清理 / 成本巡检 / 备份）
│   └── static/             前端产物 + CDN 主工作台页面
├── frontend/               ⚠️ 历史遗留 Vue 源码，**不参与运行时**
├── frontend-crawl/         爬虫前台（Vue 3 + Vite + Pinia）→ static/crawl-dist/
├── frontend-extraction/    提取前台 → static/extraction-dist/
├── frontend-agent/         智能调度前台 → static/agent-dist/（自带结构检查 + 变异装置）
├── tests/                  后端 pytest 测试套件
├── alembic/                元数据库迁移（单链）
├── scripts/  deploy/       运维脚本
├── data/                   运行时数据（Chroma / 模型缓存 / 爬虫产物 / 日志）
└── docs/                   文档目录（⚠️ 大量文档已随版本过期，见「文档导航」）
```

## API 速览

全部 REST 收敛到**一个聚合 router**：`api/routes.py`，prefix `/api/v1`，其下 19 个子路由（`routes_*.py` + `crawl/` + `admin/`）。想摸全后端边界，顺着这棵树走比看任何文档都快。

| 前缀 | 域 |
|---|---|
| `/api/v1/query` · `/execute` · `/export` | 问数核心 |
| `/api/v1/conversations` · `/history` | 会话与历史 |
| `/api/v1/prompts` · `/annotations` | 提示词模板 · 标注数据集 |
| `/api/v1/semantic` · `/kb` · `/docs` | 语义层 · 知识库 · 文档 |
| `/api/v1/extraction` | 智能提取 |
| `/api/v1/crawl` | 爬虫采集（含站点档案 / 采集源管理） |
| `/api/v1/agent` | 智能调度 |
| `/api/v1/skill-packs` · `/chains` | 能力包 · 任务链 |
| `/api/v1/alerts` · `/notifications` · `/cost` · `/review` · `/schedule` | 告警 · 通知 · 成本 · 审校 · 调度 |
| `/api/v1/admin` | 平台管理（用户 / 租户 / 备份恢复 / API Key / MCP 外部服务） |
| `/api/v1/health` · `/metrics` | 健康检查 · Prometheus 指标 |

## 配置

复制 `.env.example` 为 `.env`。最少要填三样：

```bash
OPENAI_API_KEY=sk-xxx                              # 或走 Anthropic / 兼容代理
META_DATABASE_URL=sqlite:///./data/octoever_meta.db # 元数据库（生产用 MySQL）
DATABASE_URL=sqlite:///./data/dev.db                # 业务数据库（被只读查询）
```

其余按模块分组（LLM / Embedding / 缓存 / 安全 / 邮件 / 爬虫 / MCP / ASR / 成本…），**完整清单看 [.env.example](.env.example) —— 每一项都带注释**，字段定义在 [src/octoever/config.py](src/octoever/config.py)。启动时会做一轮配置校验，把有问题的项一并报出来。

> 🔴 少数加密类键（如 `EMAIL_*` / `CRAWL_CONTENT_ENCRYPTION_KEY`）**一旦投入使用就不要事后补**——回退派生与独立键是两把不同的钥匙，补上之后旧密文解不开（症状是 SMTP 密码静默变空、正文显示成 `oc1:...`）。

## NL2SQL 管线

四大引擎之一，单独展开：

```text
用户问题
  │
  ├─ 1. Schema Retriever (ChromaDB 向量检索 Top-K 相关表)
  ├─ 2. Few-shot Retriever (向量检索相似问答示例)
  ├─ 2.5. Semantic Cache (三层缓存查找)
  ├─ 2.75. Conversation Context (多轮对话历史)
  ├─ 2.8. Prompt Template (可配置模板)
  │
  ▼
  ├─ 3. LLM 生成 SQL (Direct / Agent 模式)
  ├─ 4. sqlglot AST 校验 + 自动修复 (最多 2 次重试)
  ├─ 5. (可选) SQL 解释
  ├─ 6. 安全执行 (只读 + 超时 + 行数限制)
  │
  ▼
返回 {sql, explanation, rows, from_cache, retry_count, ...}
```

管线细节 → [docs/pipeline.md](docs/archive/pipeline.md)（概念仍准，代码定位以 `api/pipeline.py` 为准）。

## 技术栈

| 层 | 技术 |
|---|---|
| LLM / Agent | LangChain + OpenAI / Anthropic（可换 Ollama 等兼容后端） |
| SQL 校验 | sqlglot（AST 级别，拒绝非只读语句） |
| 数据库 | SQLAlchemy 2.0 + Alembic（元库 MySQL / SQLite；业务库 SQLite / PostgreSQL / MySQL / Oracle / MSSQL） |
| 向量库 | ChromaDB + sentence-transformers |
| Web | FastAPI + Pydantic v2 + SSE 流式 |
| 缓存 | 三层语义缓存 + Redis（快照 / 预览） |
| 外部工具 | MCP（服务端 FastMCP + stdio / HTTP 客户端） |
| 语音 | sherpa-onnx（**刻意不用 torch**，见 `pyproject.toml` 注释） |
| 监控 | Prometheus + 内置仪表盘 |
| 前端 | Vue 3 + Vite + Pinia（爬虫 / 提取 / 调度）· 主工作台为无构建 CDN 页面 |
| 部署 | Docker Compose（6 容器）+ GitHub Actions CI |

## 测试与质量闸

```bash
make test           # 后端 pytest（全量较慢，日常改动按受影响文件挑着跑）
make lint           # ruff
cd frontend-crawl && npm run test        # 爬虫前端单测
cd frontend-agent && npm run test        # 智能调度：结构检查 + 变异装置
```

- **前端改动要先 build 并提交产物**（crawl / extraction / agent 三套都是硬闸，CI 会校验产物与源码同步）；主工作台是 CDN 无构建，改 js/css 直接生效。
- **改了 `.py` 要重启后端**（没有 `--reload`）；改前端不用。

## 文档导航

> `docs/` 顶层只留 14 份可读文档；设计稿原文全部在 [`docs/archive/`](docs/archive/)，**别当现状**。

| 文档 | 状态 |
|---|---|
| [docs/README.md](docs/README.md) | ✅ **文档总索引** —— 找任何文档从这里进 |
| [docs/onboarding.md](docs/onboarding.md) | ✅ **权威现状总纲** —— 新同学从这里进 |
| [docs/product.md](docs/product.md) · [docs/agent.md](docs/agent.md) · [docs/crawl.md](docs/crawl.md) | ✅ 三大块压缩稿（产品 / 智能调度 / 爬虫），含红线清单 |
| [docs/deploy.md](docs/deploy.md) · [docs/server-upgrade-runbook.md](docs/server-upgrade-runbook.md) · [docs/zero-downtime-deploy.md](docs/zero-downtime-deploy.md) · [docs/backup-recovery.md](docs/backup-recovery.md) | 🟡 **部署四份，故意保持详细** |
| [docs/pending-worklist.md](docs/pending-worklist.md) | ✅ **唯一待办账本**（判断"还要干什么"只认这份） |
| [docs/archive/](docs/archive/) · [docs/versions/](docs/versions/) | 📦 设计稿原文 · 版本演进史 |
| [docs/postmortems.md](docs/postmortems.md) · [docs/legacy-notes.md](docs/legacy-notes.md) | 📦 复盘 / 事故 · 已过时文档归档（仅供考古） |

## 版本

以 **git tag** 为准：

```bash
git describe --tags          # 当前版本
git tag --sort=-v:refname | head -20
```

`pyproject.toml` 里的 `version` 与 `docs/versions/` 是历史遗留，不代表当前发布版本。
