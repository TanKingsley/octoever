# OctoEver 项目架构文档

> ⚠️ **时效性说明（2026-09-07 代码核实，当前主线 v0.41.x）**：本文基于 **v0.25.x（2026-08-13）** 编写，结构已滞后，**作历史参考 + 核心概念导览**，勿当完整现状清单。
>
> 仍准确的部分：§1 两库分离、§4 NL→SQL 管线图、§6 多租户、§10 安全体系、§5 存储分层（已修订于 [data-storage-landscape.md](archive/data-storage-landscape.md)）。
>
> 已滞后需以 [onboarding.md](onboarding.md)（权威现状总纲）为准的部分：系统已是 **四大引擎**（NL2SQL + 爬虫采集 `crawl/` + 智能提取 `extraction/` + 语义层/看板/KB）；前端**三套并存**（CDN 主工作台 + `frontend-crawl/`→`crawl-dist/` + `frontend-extraction/`→`extraction-dist/`）；docker-compose 已 **3→6 服务**（新增 mysql + redis + asr 语音转写侧车）。权威地图见 [crawler-code-map.md](archive/crawler-code-map.md)、`src/octoever/api/routes.py`、[models/](../src/octoever/models/)。

**原版本标记：** 最后更新 2026-08-13 | 适用版本 v0.25.x（已滞后，见上）

本文档梳理项目整体架构。部署步骤见 [deploy.md](deploy.md)，管线细节见 [pipeline.md](archive/pipeline.md)（若存在），API 参考见 [api.md](api.md)（若存在）。新手上手请以 [onboarding.md](onboarding.md) 为入口。

---

## 0. 一句话概览

OctoEver 是一个**多租户 NL2SQL 商业问数平台**：用户用自然语言提问，系统检索相关表结构 → 生成 SQL → 用 sqlglot 做 AST 只读校验 → 执行并返回结果 + 洞察 + 推荐追问。同时内置**智能提取**（文件/DB → LLM → 结构化数据）、任务链编排（DAG）、审校、成本统计、告警等企业功能。

核心技术栈：**FastAPI + SQLAlchemy 2.0 + sqlglot + LangChain + ChromaDB + Vue 3**。

---

## 1. 两个数据库（核心概念）

OctoEver 使用**两个独立的数据库**，这是理解整个系统的关键：

| 名称 | 环境变量 | 用途 | 典型配置 |
|------|----------|------|----------|
| **元数据库** | `META_DATABASE_URL` | OctoEver **自身**的数据：用户、租户、查询历史、对话、审计、成本、提取任务等 | MySQL（生产）/ SQLite（开发） |
| **业务数据库** | `DATABASE_URL` | 用户**要查询/抽取**的业务数据，系统只对其做只读查询 | 任意 SQLAlchemy 支持的库 |

- 元数据库的表由 SQLAlchemy ORM 定义（见 `models/`），启动时 `init_meta_db()` 幂等 `create_all` 建表；生产升级用 Alembic 迁移（`alembic/env.py` 目标即元数据库）。
- 业务数据库**从不建表**，只做表结构自省（`inspect`）和只读查询。
- 多租户下，每个租户还可以有自己独立的业务库（见 [第 6 节](#6-多租户设计)）。

> 历史说明：v0.25.9 之前元数据用 JSON 文件存储，现已**全部迁移到 MySQL 元数据库**。JSON 存储后端已删除。

---

## 2. 顶层项目结构

```
octoever/
├── src/octoever/              ← 主应用 Python 包（所有后端代码）
│   ├── main.py                ← FastAPI app 定义 + lifespan + CLI 入口
│   ├── config.py              ← pydantic-settings 配置（读 .env）
│   ├── api/                   ← 全部 REST 路由（prefix /api/v1）
│   ├── admin/                 ← 管理后台路由
│   ├── auth/                  ← JWT + 用户存储（bcrypt）
│   ├── middleware/            ← 租户中间件 + 限流等
│   ├── models/                ← SQLAlchemy ORM 模型（元数据库）
│   ├── db/                    ← 业务库连接器/执行器/租户连接
│   ├── llm/                   ← LLM 抽象 + LangChain SQL Agent
│   ├── embedding/             ← Embedding Provider（本地/远程）
│   ├── schema/                ← 表结构向量检索
│   ├── fewshot/               ← Few-shot 示例检索
│   ├── semantic/              ← 语义层（术语/指标/表关联）
│   ├── cache/                 ← 三层语义缓存
│   ├── validator/             ← sqlglot AST SQL 校验
│   ├── interpreter/           ← 结果解读 + 追问推荐
│   ├── stats/                 ← 监控统计聚合
│   ├── extraction/            ← 智能提取引擎（文件/DB → 结构化）
│   ├── chain/                 ← 任务链 DAG 编排
│   ├── review/                ← 审校
│   ├── alerts/                ← 告警
│   ├── cost/                  ← 成本统计
│   ├── schedule/              ← 调度
│   ├── confidence/            ← 置信度
│   ├── conversation/ history/ annotation/ prompt/ utils/ ...
│   ├── reranker_service.py    ← 独立精排服务（端口 8002）
│   ├── chroma.py              ← ChromaDB 客户端工厂
│   └── static/                ← 前端静态资源（CDN 主工作台 + extraction-dist 构建产物）
├── frontend-extraction/       ← 智能提取前端（Vue 3 + Vite，构建到 static/extraction-dist/）
├── frontend/                  ← （历史遗留）早期 Vite 前端，vite 配置仍指向旧 nl2sql 路径，未启用
├── sdk/                       ← SDK
├── octoever_client.py         ← Python 客户端
├── scripts/                   ← 辅助脚本
├── tests/                     ← pytest 测试
├── data/                      ← 运行时数据（SQLite 库、ChromaDB、模型缓存）
├── alembic/                   ← 数据库迁移（元数据库）
├── docker-compose.yml         ← 6 服务编排（octoever + reranker + asr + chromadb + mysql + redis）
├── Dockerfile
├── run.sh                     ← 本地一键启动
├── .env.example               ← 配置模板
└── pyproject.toml
```

> 包名是 **`octoever`**，入口是 `python -m octoever.main`（或 CLI `octoever`）。早期的 `nl2sql` 命名已废弃。

---

## 3. 后端模块地图

### 3.1 入口 & 配置

| 模块 | 文件 | 职责 |
|------|------|------|
| **入口** | `main.py` | FastAPI `app` 定义、`lifespan`（启动校验、`init_meta_db()` 建元数据表、模型预热、邮件/成本调度器）、CLI `main()` |
| **配置** | `config.py` | `Settings` 类，读 `.env`，全局单例 `settings`。含 `meta_database_url` / `database_url` / `jwt_secret` / `tenants` 等 |
| **配置校验** | `config_validator.py` | 启动时校验配置（DB 连接串、LLM Key、JWT 密钥强度等） |
| **ChromaDB** | `chroma.py` | ChromaDB 客户端工厂 |

### 3.2 API 层

`api/` 目录按领域拆分为多个 `routes_*.py`（v0.22.2 大文件拆分后的结构），统一由 `api/routes.py` 聚合：

- `routes_query.py` — NL→SQL 查询主流程
- `routes_extraction*.py` — 智能提取（配置/模型/任务/结果）
- `routes_chains.py` — 任务链 / DAG 编排
- `routes_review.py` / `routes_approval.py` — 审校与审批
- `routes_crud_*.py` — 缓存/对话/洞察/Prompt/训练/用户数据/统计等 CRUD
- `routes_auth.py` / `routes_semantic.py` / `routes_masking.py` / `routes_schedule.py` / `routes_alerts.py` / `routes_cost.py` / `routes_docs.py`
- `admin/` — 管理后台端点（用户管理、配置读写、备份恢复）

### 3.3 认证 & 中间件

| 模块 | 文件 | 职责 |
|------|------|------|
| **JWT** | `auth/jwt_handler.py` | Token 签发/验证（HS256，24h 过期），载荷 `username` + `tenant_id` + `role` |
| **用户存储** | `auth/user_store.py` | 元数据库用户 CRUD，bcrypt 密码哈希，`_ensure_default_users()` 幂等创建默认账号 `admin / @staticpw110`（super_admin）与 `test / Aa123456`（viewer），均强制首登改密 |
| **租户中间件** | `middleware/tenant.py` | JWT 校验 + 多租户上下文注入，白名单放过公开路径 |
| **速率限制** | `middleware/rate_limit.py` | 滑动窗口 IP 限流（`rate_limit_per_minute`，默认 120） |

### 3.4 数据库层

| 模块 | 文件 | 职责 |
|------|------|------|
| **连接器** | `db/connector.py` | 业务库 SQLAlchemy 引擎、`inspect()` 表自省、`TableInfo`、DDL 生成 |
| **执行器** | `db/executor.py` | AST 级只读 SQL 执行（sqlglot 解析 → 仅 SELECT/CTE/EXPLAIN 等），方言特化只读约束 |
| **租户连接** | `db/tenant_connector.py` | 每租户业务库连接单例，URL 解析优先级 `settings.tenants` → `Tenant.database_url` → `settings.database_url` |

### 3.5 LLM 层

| 模块 | 文件 | 职责 |
|------|------|------|
| **抽象接口** | `llm/base.py` | `LLMProvider` 抽象基类 |
| **SQL 生成** | `llm/langchain_agent.py` | `Direct`（单次 prompt → SQL）与 `Agent`（工具调用）模式，OpenAI 兼容 + Anthropic |

### 3.6 向量检索 & Embedding

| 模块 | 文件 | 职责 |
|------|------|------|
| **Embedding** | `embedding/` | 本地 `SentenceTransformerProvider`（默认 `BAAI/bge-small-zh-v1.5`）/ 远程 OpenAI |
| **Schema 检索** | `schema/retriever.py` | 表结构向量化 → ChromaDB → Top-K 相关表 |
| **Few-shot** | `fewshot/` | 相似问题-SQL 示例检索 |

### 3.7 语义层 / 缓存 / 校验

| 模块 | 职责 |
|------|------|
| `semantic/` | 业务术语/指标/表关联的存储与解析，注入 LLM 上下文 |
| `cache/` | 三层语义缓存（L1 完全命中 / L2 变量替换 / L3 LLM 填值）+ 变量掩码 |
| `validator/` | sqlglot AST 校验：语法 + 表/字段存在性 + 自动修复（最多 2 次重试） |

### 3.8 元数据模型（`models/`）

| 文件 | 表 |
|------|-----|
| `core.py` | `users`（用户）、`tenants`（租户，含 `database_url` 列） |
| `nl2sql.py` | `conversations` / `conversation_turns` / `query_history` / `fewshot_examples` / `prompt_templates` / `insight_templates` / `insight_feedback` |
| `extraction.py` | `extraction_configs` / `extraction_models` / `extraction_tasks` / `extraction_results` |
| `cost.py` / `alerts.py` / `review.py` / `schedule.py` / `semantic.py` / `chain.py` / `utilities.py` | 成本 / 告警 / 审校 / 调度 / 语义层 / 任务链 / 工具 |

`models/base.py` 提供 `get_meta_engine()` / `get_meta_session()` / `init_meta_db()`。所有模型 `__table_args__` 带 `mysql_engine=InnoDB, mysql_charset=utf8mb4`（面向 MySQL，SQLite 亦兼容用于开发）。

### 3.9 智能提取 / 任务链

| 模块 | 职责 |
|------|------|
| `extraction/` | 提取引擎（`engine.py` 核心 + `engine_providers` / `engine_review` / `engine_budget` / `engine_sources` / `engine_persist` 等），支持文件（PDF/DOCX/XLSX/CSV/图片 OCR）、DB、server_dir 等数据源 |
| `chain/` | 任务链 DAG 执行引擎（拓扑排序 + start/task/retry/condition/vote/merge/end 节点） |
| `review/` | 审校面板（人工复核提取结果） |

### 3.10 洞察 & 统计

| 模块 | 职责 |
|------|------|
| `interpreter/` | LLM 结果洞察（排名/趋势/异常）+ 推荐追问 |
| `stats/aggregator.py` | 大盘聚合：查询量、缓存命中率、错误率、Top 表 |

---

## 4. 核心管线：NL → SQL 流程

```
用户自然语言问题
      │
      ▼
┌──────────────────────────────────────────────────────┐
│ Step 0  语义解析        SemanticResolver              │  0 LLM
│         匹配业务术语/指标/关系，注入 LLM 上下文          │
├──────────────────────────────────────────────────────┤
│ Step 1  Schema 检索     SchemaRetriever               │  0 LLM
│         向量化问题 → ChromaDB 检索 Top-K 相关表         │
├──────────────────────────────────────────────────────┤
│ Step 2  Few-Shot 检索   FewShotRetriever              │  0 LLM
│         相似问题-SQL 示例对检索                        │
├──────────────────────────────────────────────────────┤
│ Step 3  语义缓存查找     SemanticCache                  │  0 LLM
│         L1 完全命中 → 直接返回 / L2 变量替换 / L3 LLM  │
├──────────────────────────────────────────────────────┤
│ Step 4  构建上下文       对话历史 + Prompt 模板          │  0 LLM
├──────────────────────────────────────────────────────┤
│ Step 5  🤖 LLM 生成 SQL  LangChainSQLAgent            │  +1 LLM
│         Direct 模式 or Agent 模式                      │
├──────────────────────────────────────────────────────┤
│ Step 6  校验 + 自动修复  sqlglot AST 解析               │  0 LLM
│         失败 → fix_sql 重试 (最多 2 次)                │  +0~2 LLM
├──────────────────────────────────────────────────────┤
│ Step 7  执行 + 洞察      SQLExecutor                   │  0 LLM
│         InsightAnalyzer + FollowupGenerator (并行)     │  +1~2 LLM
├──────────────────────────────────────────────────────┤
│ Step 8  记录历史 + 对话  写入元数据库                    │  0 LLM
└──────────────────────────────────────────────────────┘
      │
      ▼
SSE 流式响应 → { sql, columns, rows, insight, followup_questions, ... }
```

**LLM 调用统计（正常查询）：**

| 场景 | 主模型 (sql_gen_model) | 轻量模型 (light_model) | 合计 |
|------|:---:|:---:|:---:|
| 正常查询 | 1 | 2 | **3** |
| 缓存命中 | 0 | 2 | **2** |
| 校验失败 (1 次修复) | 2 | 2 | **4** |
| 关闭执行 (execute=false) | 1 | 0 | **1** |

---

## 5. 数据存储设计

### 5.1 核心原则

- **应用元数据全部存 MySQL 元数据库**（`META_DATABASE_URL`），通过 SQLAlchemy ORM 访问。
- **业务数据**（被查询对象）不落库，仅通过 SQLAlchemy 做表自省 + 只读查询。
- **向量数据**（Schema 索引、Few-shot、语义缓存）存 ChromaDB，持久化到 `data/chroma/`（或 Docker 的 `data/chroma_server/`）。

### 5.2 存储分层

```
META_DATABASE_URL (MySQL)      ← 用户/租户/历史/对话/审计/成本/提取任务
DATABASE_URL    (业务库)        ← 只读查询，表自省
ChromaDB        (向量库)        ← Schema/Few-shot/缓存 向量索引
文件系统         (data/)         ← SQLite 库、ChromaDB 持久化、本地模型缓存
```

### 5.3 线程安全

各连接/存储单例使用 `threading.Lock()` + 双重检查锁定（DCL）模式；连接池参数 `pool_pre_ping=True`（自动检测失效连接）。

---

## 6. 多租户设计

- 租户身份来自 JWT 载荷的 `tenant_id`，由 `middleware/tenant.py` 注入请求上下文。
- **元数据**按 `tenant_id` 列隔离（用户、历史、提取任务等都带租户归属）。
- **业务库**可按租户隔离，URL 解析优先级：

  1. `settings.tenants`（`.env` 中 `TENANTS` JSON，env 覆盖）；
  2. `Tenant.database_url`（管理后台为某租户配置的独立库）；
  3. `settings.database_url`（回退，未配置的租户共享默认库）。

`.env` 中 `TENANTS` 配置示例：

```json
{
  "tenant_a": {"database_url": "postgresql://user:pass@host:5432/db_a"},
  "tenant_b": {"database_url": "mysql+pymysql://user:pass@host:3306/db_b"}
}
```

> 已知局限：运行时修改某租户 `database_url` 不会热刷新已缓存连接（需重启）；邮件日报暂用 default 库。

---

## 7. 前端架构

### 7.1 主工作台（CDN 模式，无需构建）

```
static/
├── index.html          ← 主工作台（聊天区 + Schema 面板 + 结果 + 右侧面板）
├── login.html          ← 登录页
├── dashboard.html      ← 监控大盘
├── board.html          ← 业务看板
├── user.html           ← 用户中心
├── share.html          ← 分享页
├── docs.html           ← 知识库页（⚠️ 空间管理已并入 user.html?tab=spaces；`/spaces` 只剩 307）
├── js/
│   ├── app.js          ← 主 Vue 3 应用（组件内联）
│   ├── icons.js        ← SVG 图标库
│   ├── stores/         ← 响应式状态（app / query / history / schema）
│   └── lib/            ← Vue 3 + ECharts + CodeMirror（CDN 加载）
├── css/                ← 设计系统
└── extraction-dist/    ← 智能提取前端构建产物（由 frontend-extraction 构建）
```

主工作台走 **CDN 加载 + 组件内联**，改 JS/CSS 直接生效，**无需 Node.js 构建**。

### 7.2 智能提取前端（Vue 3 + Vite）

```
frontend-extraction/
├── src/App.vue
├── src/views/          ← DagView / SettingsView 等
├── src/components/     ← 审校、成本、章鱼动画等组件
├── src/stores/         ← Pinia 状态
└── vite.config.js      ← 构建到 ../src/octoever/static/extraction-dist/，base=/extraction-dist/
```

构建命令（需 Node.js，仅前端开发者需要）：

```bash
cd frontend-extraction && npm install && npm run build
```

产物提交到 `static/extraction-dist/`，后端部署时**直接使用已构建产物，无需构建**。

> `frontend/` 目录是早期遗留的 Vite 工程，其 `vite.config.js` 仍指向旧的 `src/nl2sql/static/dist` 路径，当前未启用。

### 7.3 交互流程

1. 用户在聊天区输入自然语言问题；
2. 前端 `POST /api/v1/query`（或 SSE `/api/v1/query/stream`）；
3. 后端执行管线，流式返回 SQL + 结果 + 洞察 + 追问；
4. 前端渲染结果卡片（表格 / ECharts 图表 / 洞察视图）。

---

## 8. 启动流程

```
./run.sh 或 python -m octoever.main
    │
    ├── 1. 解析 CLI 参数 (--host, --port)
    ├── 2. lsof 检查端口占用 → 清理旧进程
    │
    └── 3. uvicorn.run("octoever.main:app")
            │
            └── lifespan 启动阶段：
                    ├── 校验 JWT_SECRET（默认开发密钥则拒绝启动）
                    ├── validate_config()
                    ├── init_meta_db()          ← 幂等建元数据表
                    ├── 模型预热（后台）          ← 预加载 SentenceTransformer
                    └── 邮件/成本调度器（后台）
```

> `./run.sh` 会额外自动拉起 reranker 服务（端口 8002），并用 `HF_HUB_OFFLINE=1` 强制离线加载模型。

---

## 9. Docker 部署

```
docker-compose.yml
├── octoever (端口 8000)
│   ├── env_file: .env，CHROMA_SERVER_HOST=chromadb，RERANKER_SERVICE_URL=http://reranker:8002
│   ├── volumes: ./data:/app/data + ./src:/app/src:ro（源码只读挂载，改码无需重建）
│   ├── healthcheck: curl /api/v1/health
│   └── resources: 512M memory / 2 CPU
├── reranker (端口 8002)
│   ├── 同镜像，运行 uvicorn octoever.reranker_service:app
│   └── resources: 2G memory（Cross-Encoder 模型）
└── chromadb (内部端口)
    ├── image: chromadb/chroma:1.5.9（固定版本）
    ├── volumes: ./data/chroma_server:/chroma/chroma
    └── healthcheck: /dev/tcp
```

> ⚠️ 上文为 v0.25 时的 3 服务编排（octoever/reranker/chromadb）。当前 compose 已含 **6 服务**（另加 `mysql` 元库/业务库容器、`redis` 缓存、`asr` 语音转写侧车），详情以 [docker-compose.yml](../docker-compose.yml) 与 [deploy.md](deploy.md) 为准。

详细逐步部署见 [deploy.md](deploy.md)。

---

## 10. 安全体系

```
HTTP 请求
    │
    ▼
┌──────────────────┐
│ JWT 租户中间件    │ ← 校验 Bearer Token，提取 username/tenant_id/role
│ (除公开路径外)    │    测试绕过：test_auth_bypass="1" 且 jwt_secret="test-bypass" 时才生效
├──────────────────┤
│ 角色权限检查      │ ← super_admin(200) > admin(100) > analyst(60) > editor(40) > viewer(20)
│                  │    每个 API 端点声明 require_permission
├──────────────────┤
│ IP 速率限制      │ ← 滑动窗口，超过 rate_limit_per_minute 返回 429
│ (可选开启)       │
├──────────────────┤
│ SQL AST 校验     │ ← sqlglot 解析为 AST，仅允许 SELECT/CTE/EXPLAIN/DESCRIBE/SHOW
│                  │    拒绝 INSERT/UPDATE/DELETE/DROP/ALTER/TRUNCATE
│                  │    AST 级校验，编码/混淆无法绕过
├──────────────────┤
│ SQL 执行沙箱     │ ← sql_timeout 超时 + max_result_rows 行数截断
│                  │    + 方言特化只读约束（PG readonly / MySQL max_execution_time）
└──────────────────┘
```

**公开路径**（无需认证）：`/api/v1/auth/login`、`/api/v1/health`、`/docs`（知识库页 HTML）、`/api/docs`（Swagger）、`/openapi.json`、静态文件、HTML 页面。

---

## 11. 测试体系

```
tests/
├── conftest.py              ← Mock LLM + 内存 SQLite fixture
├── test_api.py / test_integration.py / test_routes.py  ← API 与端到端管线
├── test_validator.py / test_executor*.py               ← SQL 校验 / 只读执行
├── test_connector.py / test_schema_retriever.py / test_fewshot*.py
├── test_cache.py / test_semantic_*.py / test_history.py / test_conversation.py
├── test_extraction.py / test_doc_store.py / test_approval.py / test_confidence.py
├── test_alerts_data.py / test_permissions.py / test_user_center.py
└── benchmark.py             ← 性能基准
```

运行：`make test` 或 `PYTHONPATH=src python -m pytest tests/ -v`（覆盖率底线 60%）。

---

## 12. 技术栈总览

| 层面 | 技术 | 备注 |
|------|------|------|
| **Web 框架** | FastAPI + Uvicorn | async/await，自动 OpenAPI |
| **LLM 接入** | LangChain | OpenAI 兼容 API + Anthropic |
| **LLM 模型** | deepseek-chat / deepseek-v4-flash | 可配置 `sql_gen_model` / `light_model` |
| **ORM** | SQLAlchemy 2.0 | 元数据库（MySQL 为主，SQLite 兼容） |
| **向量数据库** | ChromaDB | Schema 索引 + Few-shot + 语义缓存 |
| **Embedding** | SentenceTransformer（本地）/ OpenAI（远程） | 默认 `BAAI/bge-small-zh-v1.5` |
| **Reranker** | BGE Cross-Encoder | 独立服务 `reranker_service.py`（端口 8002） |
| **SQL 解析** | sqlglot | AST 校验 + 格式化 |
| **DB 迁移** | Alembic | 元数据库版本管理 |
| **配置** | pydantic-settings | `.env` 驱动 |
| **认证** | JWT (HS256) + bcrypt | 多租户 payload，24h 过期 |
| **前端** | Vue 3（CDN + Vite 双模式） | 主工作台 CDN 无构建，提取前端 Vite |
| **图表/编辑器** | ECharts + CodeMirror | 可视化 + SQL 编辑 |
| **容器化** | Docker 多阶段构建 + docker-compose | 6 服务（octoever/reranker/asr/chromadb/mysql/redis） |
| **CI** | GitHub Actions | lint + mypy + pytest + Docker build |
| **测试** | pytest | 60% 覆盖率底线 |
