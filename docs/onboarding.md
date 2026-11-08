# OctoEver 上手指南（Onboarding）

> 最后核实：2026-09-07（三个探索 agent 对全仓代码通读）| 适用版本：v0.41.x（主线）
>
> **本文是当前仓库的权威现状总纲**。仓库里大量 `docs/*.md` 已随版本过期（可信度地图见文末**附 A**），新同学**只信本文 + 标为「在维护」的少数文档**，其余一律当历史参考，以代码为准。

---

## 0. 一句话定位

**OctoEver = 一个「数据供给 → 治理 → 问数」的数据平台（单 FastAPI 进程，四大引擎、三套前端）。**

```
公网数据 ──爬虫──→ 落库成表 ──抽取──→ 结构化结果 ──NL2SQL──→ 自然语言问答
           采集(crawl)   治理(extraction)    消费(nl2sql) + 语义层/看板/KB
```

四个引擎**相对独立、可各自 import 运行**，共享一套叶子基建（LLM / 成本 / 业务库连接 / 调度 / 告警 / 向量库）。

---

## 1. 先建三个心智模型（15 分钟）

### 模型一：两个数据库，职责天差地别

| | 元数据库（meta） | 业务数据库（target） |
|---|---|---|
| 环境变量 | `META_DATABASE_URL` | `DATABASE_URL` |
| 是谁 | **OctoEver 自己的状态** | **用户要被查询/写入的数据** |
| 内容 | 用户/租户/会话/历史/采集源配置/抽取任务/成本/告警…… 47 张表 | 业务表（被只读查询，也被爬虫/抽取**建表写回**） |
| 访问 | SQLAlchemy ORM，[models/](../src/octoever/models/) 定义，Alembic 迁移 | SQLAlchemy 引擎自省 + 只读 SQL（`db/executor.py`） |

> 历史说明：早期元数据存 JSON 文件（`data/*.json`），已全部迁 MySQL 元库，JSON 只剩迁移遗留备份。
> 注意 crawl 的**采集源/站点台账/NL2SQL 落库连接**三类配置不建表，塞在 `tenants.config` 一个 JSON 列里（零迁移）。

### 模型二：路由是一棵树

- 全部 API 收敛到 **一个聚合 router**：[api/routes.py](../src/octoever/api/routes.py)，prefix `/api/v1`，把 auth / query / semantic / extraction / crawl / chains / alerts / cost / review / schedule / admin 等子路由 `include_router` 进来。
- `main.py` 再挂静态前端与页面路由。
- 想摸全后端边界：顺着这棵树走，比看任何文档都快。

### 模型三：权限是一条线

`JWT(username + tenant_id + role)` → [middleware/tenant.py](../src/octoever/middleware/tenant.py) 注入 → 各端点声明 `require_permission`。角色等级：

`super_admin(200) > admin(100) > analyst(60) > editor(40) > viewer(20)`

默认账号（首次登录强制改密）：`admin` / `@staticpw110`、`test` / `Aa123456`（见 [auth/user_store.py](../src/octoever/auth/user_store.py)）。

---

## 2. 仓库总览（5 分钟）

```
octoever/  (= 仓库根)
├── src/octoever/          ← 后端主包（FastAPI 单体）
│   ├── main.py            ← app 定义 + lifespan（启动建表/一次性迁移/后台守护）+ CLI
│   ├── config.py          ← pydantic-settings，读 .env（~300 字段）
│   ├── api/               ← 全部 REST 路由（routes.py 聚合） + pipeline.py（NL2SQL 8 步管线）
│   ├── models/            ← SQLAlchemy ORM（元库 47 张表，models/__init__ 汇总 metadata）
│   ├── auth/ admin/ middleware/        ← 认证 / 平台管理 / 中间件
│   ├── db/                ← 业务库连接器 / AST 只读执行器 / 租户连接
│   ├── llm/ embedding/ schema/ fewshot/ validator/ cache/ conversation/  ← NL2SQL 引擎
│   ├── extraction/ chain/              ← 智能提取引擎 + DAG 编排（/extraction）
│   ├── crawl/             ← 爬虫采集引擎（~40 模块，/crawl）
│   ├── agent/             ← 智能调度引擎：工具注册表 + 只读工具 + 手写 agent 循环（/agent）
│   ├── semantic/ kb/ review/ stats/ cost/ alerts/ schedule/ interpreter/ confidence/
│   ├── background.py      ← 常驻后台循环（邮件/清理/成本巡检/备份…）
│   ├── tenant.py          ← 租户懒激活：首次访问起 per-tenant 调度器
│   └── static/            ← 前端产物 + CDN 页面
├── frontend/              ← ⚠️ 历史遗留 Vue 源码，不参与运行时
├── frontend-crawl/        ← 爬虫前台（Vue3+Vite+Pinia）→ static/crawl-dist/
├── frontend-extraction/   ← 提取前台（Vue3+Vite+Pinia）→ static/extraction-dist/
├── frontend-agent/        ← 智能调度前台（Vue3+Vite+Pinia）→ static/agent-dist/
├── sdk/ octoever_client.py            ← 客户端
├── scripts/  deploy/                ← 运维脚本
├── tests/                  ← pytest（~114 测试目录，不默认跑，仅要求时跑）
├── alembic/                ← 元库迁移（单一线性链，head f4a5b6c7d8e9）
├── data/                   ← 运行时数据（chroma/模型缓存/爬虫产物/日志）
├── docs/                   ← 本文档目录（注意大量过期，见附 A）
├── Makefile  run.sh  docker-compose.yml  Dockerfile  pyproject.toml
└── .env.example            ← 配置模板（复制成 .env 填值）
```

---

## 3. 四大引擎，各自看什么

| 引擎 | 干什么 | 核心代码（按阅读顺序） | 前端/页面 |
|---|---|---|---|
| **NL2SQL 问数** | 自然语言 → 检索表结构 → LLM 生成 SQL → AST 只读校验 → 执行 → 洞察/追问 | [api/pipeline.py](../src/octoever/api/pipeline.py) `run_pipeline()` → [db/executor.py](../src/octoever/db/executor.py) | CDN 主工作台 `static/index.html`，页 `/` |
| **爬虫采集** | 公网页面/API → 抓取解析 → 落库成表 + 版本快照，供 NL2SQL/抽取消费 | `crawl/routes.py` → `runner.py` → `engine.py` → `fetcher/parser` → `persist.py` | `frontend-crawl/` → `/crawl` |
| **智能提取** | 文件/DB/爬虫产物 → LLM → 结构化字段，落业务库 + 刷新 schema 索引 | [extraction/engine.py](../src/octoever/extraction/engine.py) + [extraction/dag_engine.py](../src/octoever/extraction/dag_engine.py) | `frontend-extraction/` → `/extraction` |
| **智能调度** | 一句话 → 模型自选工具（查库 / 翻文档）→ 多步 → 合成答案 | [agent/loop.py](../src/octoever/agent/loop.py) → [agent/tools.py](../src/octoever/agent/tools.py) → `api/pipeline.py run_pipeline(record=False)` | `frontend-agent/` → `/agent` |
| **语义层/看板/KB** | 语义字典注入问数 / 策展看板 / 知识库 RAG | [semantic/](../src/octoever/semantic/)、`utils/board_store.py`、[kb/](../src/octoever/kb/)、`api/routes_kb.py` | 嵌主工作台 + `/board` |

**引擎间唯一的"接线点"**：抽取/爬虫把结果写进业务库后，调 [api/deps.py](../src/octoever/api/deps.py) `ensure_schema_indexed()` 刷新 NL2SQL 的 Chroma schema 索引 → 新表立刻可被问。

---

## 4. 页面清单（运行时真实存在，以 `main.py:_PAGES` 为准）

| 路径 | 文件 | 说明 |
|---|---|---|
| `/` | `index.html` | NL2SQL 主工作台 |
| `/login` | `login.html` | 登录 |
| `/dashboard` | `dashboard.html` | 监控大盘 |
| `/board` | `board.html` | 业务看板（viewer 落地页） |
| `/crawl` | `crawl-dist/index.html` | 爬虫采集台 |
| `/extraction` | `extraction-dist/index.html` | 智能提取台 |
| `/agent` | `agent-dist/index.html` | 智能调度台（第 4 个模块，见 [agent-design.md](archive/agent-design.md)） |
| `/spaces` | —（**307** → `/user?tab=spaces`） | 空间（已并入用户中心；`spaces.html` 已删） |
| `/docs` | `docs.html` | 知识库/业务文档管理页（KB 前台） |
| `/user` | `user.html` | 用户中心 |
| `/share/{sid}` | `share.html` | 分享页 |

> ⚠️ `/docs` 被知识库页占用，Swagger 交互文档实际在 **`/api/docs`**（`openapi.json` 同挂在 `/openapi.json`），见 `main.py:214-215`。

---

## 5. 怎么跑起来（30 分钟）

```bash
cd octoever
cp .env.example .env          # 填 OPENAI_API_KEY、META_DATABASE_URL、DATABASE_URL 等
make db-init                  # 造 dev 库示例表（users/orders）
make dev                      # PYTHONPATH=src python -m octoever.main → http://localhost:8000
```

常用命令（[Makefile](../Makefile)）：

| 目标 | 作用 |
|---|---|
| `make dev` | 起后端（8000） |
| `make test` / `make test-cov` | pytest 全量 / 覆盖率 |
| `make lint` | ruff check |
| `make db-init` | 初始化业务库示例数据 |
| `make frontend-crawl-build` / `frontend-crawl-lint` / `frontend-crawl-test` | 爬虫前端构建 / lint / vitest |
| `make frontend` | 构建 extraction 前端 → `static/extraction-dist/` |
| `make docker` | Docker 构建 + compose up |

> 本地无 Docker 时用 `.env.example` 默认 SQLite 即可；Docker 部署（**7 个容器**：octoever/reranker/asr/sandbox/chromadb/mysql/redis，其中 `asr` 语音转写、`sandbox` 代码执行沙箱均可选、非默认必开）见 [deploy.md](deploy.md)（在维护）+ [server-upgrade-runbook.md](server-upgrade-runbook.md)（升级专用）。

**前端改动须知**：crawl/extraction 是 Vite 工程，改完**要重新 build** 并提交产物 hash；主工作台是 CDN 无构建、改 js/css 直接生效（`{{CACHE_VER}}` 自动按文件 mtime 换版本，前端改动无需重启后端；**Python 改动需重启**）。

---

## 6. 建议的上手路径（按主攻方向）

### 通用：1 天建立全貌
1. 读本文档 §1-§4（30 分钟）
2. `make db-init && make dev`，把 `/`、`/crawl`、`/extraction`、`/board` 各点一遍（30 分钟）
3. 跟一条完整请求链路读代码：
   - NL2SQL：从 `/api/v1/query` 进 [routes_query.py](../src/octoever/api/routes_query.py) → [pipeline.py](../src/octoever/api/pipeline.py)（8 步）→ `db/executor.py`
   - 爬虫：从 `crawl/routes.py` 一个 `/run` 端点 → `runner` → `engine` → `persist`
   - 抽取：`extraction/engine.py` 一个任务执行入口 → `engine_extract._extract_one`（LLM 调用）

### 主攻爬虫采集 → 读 [crawler-module-description.md](archive/crawler-module-description.md)
唯一推荐给新手的深文档（2026-08-31 全量代码核实，现状基线），含模块分组、7 类存储、生命周期状态机、权限不对称设计。

### 主攻 NL2SQL 管线 → 读 [architecture.md](architecture.md) §4 + pipeline.md
（两篇都已标过期，但**核心管线概念仍准**；实际代码定位以 §3 表格为准。）

---

## 7. 测试与验证

- 后端 `pytest tests/`（~114 目录；**按用户约定，小改动不默认跑全量，仅明确要求时跑**）。
- 爬虫前端质量闸：`make frontend-crawl-lint` / `frontend-crawl-test`（vitest）/ `frontend-crawl-build`（CI 硬闸，保证产物与源码同步）。
- 本地常驻的 smoke 脚本在 `scripts/`（如 `smoke_ds.py`、`smoke_p0.py`），用 `.venv/bin/python` 跑。

---

## 8. 代码改动前的约定（少踩坑）

- **爬虫页面样式只改 [frontend-crawl/src/crawl.css](../frontend-crawl/src/crawl.css)**，勿动 extraction.css / app.css，勿碰 /extraction 后端。（仓库红线，见 memory）
- **概览文档会过期**：改完功能顺手在对应 `docs/versions/*.md` 追加版本记录（tag 与版本号同步习惯）。
- 迁移：元库 schema 变更走 `alembic`（单链线性，先看 `alembic/versions/` head 再 `upgrade head`）；**不要**为已存在的表乱写重复迁移。

---

## 附 A：文档地图与可信度（2026-09-07 核实）

| 文档 | 状态 | 说明 |
|---|---|---|
| [onboarding.md](onboarding.md) | ✅ 在维护 | 本文件，权威现状总纲 |
| [crawler-module-description.md](archive/crawler-module-description.md) | ✅ 在维护 | 爬虫现状全景（2026-08-31） |
| [deploy.md](deploy.md) | 🟡 活跃维护 | 部署指南 + 升级指向 runbook |
| [server-upgrade-runbook.md](server-upgrade-runbook.md) | 🟡 活跃维护 | 升级 runbook（新） |
| [architecture.md](architecture.md) | 🔴 已标过期 | 概念可读（两库/管线/多租户/安全），结构滞后，顶部已加横幅 |
| [frontend-architecture.md](legacy-notes.md) | 🔴 已标过期 | 只覆盖 CDN 主工作台，缺 crawl/extraction 前端 |
| [data-storage-landscape.md](archive/data-storage-landscape.md) | 🔴 已标过期 | JSON 双后端机制已删、表数/只读表述已过时 |
| [features.md](legacy-notes.md) | 🔴 已标过期 | 只覆盖 NL2SQL 工作台，缺采集/提取前台 |
| [api.md](api.md) | 🔴 已标过期 | 默认账号/端点子集过时；权威看 /api/docs |
| [pipeline.md](archive/pipeline.md) / [query-flow.md](legacy-notes.md) | 🔴 已标过期 | NL2SQL 单视角概念可读，代码定位已漂移 |
| `crawler-*.md`（code-map/design/capability/gaps…） | 🔴 基线/草案 | 给爬虫专项的导航/审计/计划，非现状 |
| `versions/*.md` | ✅ 演进史 | 版本记录（v0.10→v0.41），查"某功能为何长这样"用 |
| `REVIEW_*` / `postmortem-*` / `incident-*` / `module-assessment` / `prd-*` / `crawl-*-review` / `crawl-*-plan` | 🔴 历史存档 | 定格在当时的评审/复盘/设计，不改 |

> 规则：**读 docs 前先看该文件头部的「时效性」横幅**。没有横幅的旧文档，一律对照代码（`src/`、`models/`、`alembic/`）再信。
