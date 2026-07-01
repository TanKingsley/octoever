# OctoEver (NL2SQL) 项目架构文档

> 最后更新：2026-07-02 | 当前版本：v0.11.4

本文档梳理项目整体架构，管线细节见 [pipeline.md](pipeline.md)，API 参考见 [api.md](api.md)。

---

## 1. 顶层项目结构

```
nl2sql-project/
├── src/nl2sql/              ← 主应用 Python 包
├── frontend/                ← Vue 3 + Vite 前端项目 (14 SFC 组件)
├── tests/                   ← 30 个测试文件
├── data/                    ← 运行时数据
│   ├── default/             ←   默认租户 JSON 文件存储
│   ├── chroma/              ←   ChromaDB 向量数据库（持久化）
│   ├── chroma_server/       ←   Docker ChromaDB Server 持久化目录
│   ├── examples/            ←   示例数据
│   └── dev.db               ←   SQLite 开发数据库（空模板）
├── alembic/                 ← 数据库迁移目录（1 条基线，未激活使用）
├── docs/                    ← 文档
├── .env                     ← 运行时配置（pydantic-settings 读取）
├── .env.example             ← 配置模板
├── Dockerfile               ← 多阶段 Docker 构建
├── docker-compose.yml       ← Docker Compose 编排（app + ChromaDB）
├── run.sh                   ← 一键启动脚本
├── Makefile                 ← 开发任务入口
├── pyproject.toml           ← 项目元数据、依赖、工具配置
├── alembic.ini              ← Alembic 配置
└── README.md
```

---

## 2. 源码模块地图

### 2.1 入口 & 配置

| 模块 | 文件 | 职责 |
|------|------|------|
| **入口** | `main.py` | FastAPI `app` 定义、`lifespan` 生命周期管理（启动校验、模型预热、邮件调度器）、CLI 入口 `main()`、uvicorn 启动 |
| **配置** | `config.py` | pydantic-settings `Settings` 类，读取 `.env`，全局单例 `settings` |
| **配置校验** | `config_validator.py` | 启动时校验所有配置项（DB 连接串格式、LLM API Key、Embedding 可用性、ChromaDB 目录可写性等） |
| **ChromaDB** | `chroma.py` | `PersistentClient` 单例工厂，线程安全 |

### 2.2 API 层

| 模块 | 文件 | 职责 |
|------|------|------|
| **公开 API** | `api/routes.py` | 所有 REST 端点，prefix `/api/v1`，包含 8 步管线、Schema、缓存、历史、对话、语义层、看板、导出等 |
| **请求/响应模型** | `api/schemas.py` | Pydantic `BaseModel` 定义所有 API 的输入输出结构 |
| **管理 API** | `admin/routes.py` | 管理后台端点，prefix `/api/v1/admin`，需 admin 角色（用户管理、配置读写、备份恢复） |

### 2.3 认证 & 中间件

| 模块 | 文件 | 职责 |
|------|------|------|
| **JWT** | `auth/jwt_handler.py` | Token 签发与验证（HS256，24h 过期），载荷：`username` + `tenant_id` + `role` |
| **用户存储** | `auth/user_store.py` | JSON 文件用户 CRUD，bcrypt 密码哈希，默认账号 `admin / admin123` |
| **租户中间件** | `middleware/tenant.py` | JWT 校验 + 多租户上下文注入（当前激活），白名单放过公开路径 |
| **API Key（Legacy）** | `middleware/auth.py` | 简单 Bearer Token 校验（当前未激活，保留兼容） |
| **速率限制** | `middleware/rate_limit.py` | 滑动窗口 IP 限流，超过阈值返回 429 |

### 2.4 数据库层

| 模块 | 文件 | 职责 |
|------|------|------|
| **连接器** | `db/connector.py` | SQLAlchemy 引擎管理、`inspect()` 表结构自省、`TableInfo` 结构化表描述、DDL 生成 |
| **执行器** | `db/executor.py` | AST 级安全 SQL 执行：sqlglot 解析 → 仅允许 SELECT/CTE/EXPLAIN 等只读语句 → 拒绝 INSERT/UPDATE/DELETE/DROP。支持 PostgreSQL（readonly）、MySQL（max_execution_time）、Oracle（call_timeout）、SQLite（timeout） |

### 2.5 LLM 层

| 模块 | 文件 | 职责 |
|------|------|------|
| **抽象接口** | `llm/base.py` | `LLMProvider` 抽象基类、`GenerationResult` 数据类 |
| **LangChain Agent** | `llm/langchain_agent.py` | SQL 生成引擎：`Direct` 模式（单次 prompt → SQL）和 `Agent` 模式（LangChain SQL Agent 工具调用）。支持 OpenAI 兼容 API 和 Anthropic Claude |

### 2.6 向量检索 & Embedding

| 模块 | 文件 | 职责 |
|------|------|------|
| **Embedding** | `embedding/` | 抽象 `EmbeddingProvider` 接口 + `SentenceTransformerProvider`（本地）+ `OpenAIEmbeddingProvider`（远程）+ 工厂函数 |
| **Schema 检索** | `schema/retriever.py` | 表结构向量化 → ChromaDB 索引 → 按问题检索 Top-K 相关表 |
| **Few-Shot 检索** | `fewshot/` | Few-shot 示例的向量存储 + 检索（`FewShotStore` JSON 存储，`FewShotRetriever` ChromaDB 检索） |

### 2.7 语义层

| 模块 | 文件 | 职责 |
|------|------|------|
| **语义存储** | `semantic/store.py` | 业务术语（Term）、指标（Metric）、表关联（Relation）的 JSON 持久化 |
| **语义解析** | `semantic/resolver.py` | 从用户问题中匹配语义层配置：精确匹配 → Token 重叠 → 模糊匹配（>60% 阈值），注入 LLM 上下文 |
| **行业预设** | `semantic/presets.py` | 6 大行业开箱即用预设：公安（36 术语/6 指标）、金融、电商、医疗、制造、法律 |

### 2.8 缓存

| 模块 | 文件 | 职责 |
|------|------|------|
| **三层缓存** | `cache/` | L1 完全匹配（0 token）、L2 变量替换（0 token，正则替换值）、L3 轻量 LLM 填值（~200 tokens） |
| **变量掩码** | `cache/` | `VariableMasker`：提取/替换/兼容性判断 |

### 2.9 校验

| 模块 | 文件 | 职责 |
|------|------|------|
| **SQL 校验** | `validator/sql_validator.py` | sqlglot AST 解析：语法校验 + 表名/字段名存在性校验 + 自动修复（失败 → LLM 重试，最多 2 次） |

### 2.10 数据存储

| 模块 | 文件 | 职责 |
|------|------|------|
| **查询历史** | `history/store.py` | JSON 持久化，最多 500 条，支持搜索、收藏 |
| **多轮对话** | `conversation/store.py` | JSON 持久化，每对话最多 100 轮（可配置 `conversation_max_turns`），LLM 上下文最近 5 轮 |
| **提示词模板** | `prompt/store.py` | 可定制 System/User Prompt 模板，4 套内置预设 |
| **标注数据** | `annotation/` | 标注存储 + 导出训练数据（JSONL），用于模型微调 |
| **收藏** | `utils/` | 收藏夹 + 分组管理 |
| **看板** | `utils/` | 业务看板 CRUD |

### 2.11 洞察 & 统计

| 模块 | 文件 | 职责 |
|------|------|------|
| **结果解读** | `interpreter/` | LLM 驱动的结果洞察分析（排名/趋势/异常）+ 追问推荐 |
| **监控统计** | `stats/aggregator.py` | 大盘数据聚合：查询量、缓存命中率、错误率、日趋势、Top 表 |

### 2.12 工具函数

| 模块 | 说明 |
|------|------|
| `utils/permissions.py` | 4 级角色权限：admin(100) > analyst(60) > editor(40) > viewer(20) |
| `utils/` | 原子写 JSON、日志格式化、数据脱敏、审计日志等 |

### 2.13 前端

| 模块 | 文件 | 职责 |
|------|------|------|
| **主工作台** | `static/index.html` | Vue 3 SPA 主页面 |
| **登录** | `static/login.html` | 登录页面 |
| **监控大盘** | `static/dashboard.html` | 仪表盘页面 |
| **业务看板** | `static/board.html` | 看板页面 |
| **分享** | `static/share.html` | 分享结果查看页 |
| **主应用 (CDN)** | `static/js/app.js` | 主 Vue 3 应用 (~1419 行)，15 个组件内联定义 |
| **图标库** | `static/js/icons.js` | 40+ SVG 图标 (~49 行) |
| **状态管理** | `static/js/stores/` | 4 个 ES module：app-store.js (85行) + query-store.js (1028行) + query-history.js (104行) + query-schema.js (35行) |
| **主应用 (Vite)** | `frontend/src/` | 14 个 Vue 3 SFC 组件 + scoped CSS，Vite 5 构建到 `static/dist/` |
| **独页 (CDN)** | `static/login.html` 等 4 页 | 独立 HTML 页面，保留 CDN 模式 |
| **第三方库** | `static/js/lib/` | CodeMirror（SQL 编辑器）+ ECharts（图表）+ Vue 3（CDN 加载） |
| **样式** | `static/css/app.css` | 设计系统基础（~574 行），CSS 变量 + 亮/暗主题，组件样式收归 scoped CSS |
| **品牌资源** | `static/img/` | OctoEver Logo (octopus.png) + 欢迎视频 |

---

## 3. 核心管线：NL → SQL 8 步流程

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
│ Step 8  记录历史 + 对话  JSON 持久化                    │  0 LLM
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

## 4. 数据存储设计

### 4.1 核心原则

**应用元数据全部用 JSON 文件存储**，不依赖关系数据库。用户的数据库（被查询对象）仅通过 SQLAlchemy 做表结构自省和只读查询。

### 4.2 文件清单

```
data/{tenant_id}/
├── users.json           ← 用户信息（bcrypt 密码）
├── history.json         ← 查询历史（最近 500 条）
├── conversations.json   ← 多轮对话（每对话 100 轮上限，可配置）
├── semantic.json        ← 语义层配置（术语/指标/关系）
├── fewshots.json        ← Few-shot 示例
├── prompts.json         ← 提示词模板
├── annotations.json     ← 标注数据（用于微调）
├── favorites.json       ← 收藏夹 + 分组
├── boards.json          ← 业务看板
├── masking.json         ← 数据脱敏规则
├── insights.json        ← 洞察模板
├── email_schedule.json  ← 邮件调度配置
├── audit.json           ← 审计日志
└── ...

data/chroma/             ← ChromaDB 向量索引（Schema + Few-shot + 缓存）
data/chroma_server/      ← Docker ChromaDB Server 持久化目录
```

### 4.3 线程安全

所有 Store 使用 `threading.Lock()` + 双重检查锁定（DCL）模式：

```python
class SomeStore:
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
        return cls._instance
```

文件写入使用原子写：`temp → fsync → os.replace`，防止写入中断导致文件损坏。

---

## 5. 安全体系

```
HTTP 请求
    │
    ▼
┌──────────────────┐
│ JWT 租户中间件    │ ← 校验 Bearer Token，提取 username/tenant_id/role
│ (除公开路径外)    │    测试绕过：jwt_secret="test-bypass" 时注入测试上下文
├──────────────────┤
│ 角色权限检查      │ ← admin(100) / analyst(60) / editor(40) / viewer(20)
│                  │    每个 API 端点声明 require_role
├──────────────────┤
│ IP 速率限制      │ ← 滑动窗口，超过 rate_limit_per_minute 返回 429
│ (可选开启)       │
├──────────────────┤
│ SQL AST 校验     │ ← sqlglot 解析为 AST，仅允许 SELECT/CTE/EXPLAIN/DESCRIBE/SHOW
│                  │    拒绝 INSERT/UPDATE/DELETE/DROP/ALTER/TRUNCATE
│                  │    AST 级校验，编码/混淆无法绕过
├──────────────────┤
│ SQL 执行沙箱     │ ← sql_timeout 超时 + max_result_rows 行数截断
│                  │    + 方言特定只读约束（PG readonly / MySQL max_execution_time）
└──────────────────┘
```

**公开路径**（无需认证）：`/api/v1/auth/login`、`/api/v1/health`、`/docs`、`/openapi.json`、静态文件、HTML 页面。

---

## 6. 多租户设计

每个租户拥有独立的 JSON 文件目录 `data/{tenant_id}/`，租户 ID 来自 JWT Token 载荷。

```python
# middleware/tenant.py
# JWT payload: { username, tenant_id, role, exp }
# 请求上下文注入 request.state.tenant_id
# 所有 Store 操作基于 tenant_id 路由到对应目录
```

`.env` 中 `tenants` 字段可配置多租户数据库连接：

```json
{
  "default": "mysql+pymysql://root:pass@localhost:3306/db1",
  "tenant_a": "mysql+pymysql://root:pass@localhost:3306/db2"
}
```

---

## 7. 前端架构

```
static/
├── index.html          ← 主工作台（聊天区 + Schema 面板 + 结果展示 + 右侧面板）
├── login.html          ← 登录页
├── dashboard.html      ← 监控大盘（ECharts 图表）
├── board.html          ← 业务看板
├── share.html          ← 分享结果查看
│
├── img/                ← 品牌资源（OctoEver Logo + 欢迎视频）
│
├── js/
│   ├── app.js          ← 主 Vue 3 应用 (~1419 行)
│   │   ├── 组件：left-nav-bar, status-bar, schema-panel,
│   │   │        welcome-view, result-card, query-controls,
│   │   │        history-panel, 多个 modal
│   │   ├── 键盘快捷键：
│   │   │   Ctrl+Enter 执行查询
│   │   │   Ctrl+K      切换主题
│   │   │   Ctrl+B      侧栏
│   │   │   Ctrl+H      右侧面板
│   │   └── 功能弹窗：设置、语义层编辑器、Prompt 模板编辑器、
│   │                洞察模板、数据脱敏、邮件调度、用户管理、审计日志
│   ├── icons.js        ← SVG 图标库 (~49 行, 40+ 自定义图标)
│   ├── stores/
│   │   ├── app-store.js      ← Vue reactive() 全局状态 (~85 行)
│   │   ├── query-store.js    ← 查询相关响应式状态 (~1028 行)
│   │   ├── query-history.js  ← 历史列表状态 (~104 行)
│   │   └── query-schema.js   ← Schema 面板状态 (~35 行)
│   └── lib/                  ← Vue 3 + ECharts + CodeMirror（CDN 加载）
│
├── css/
│   ├── app.css               ← 完整设计系统 (~574 行)
│   └── lib/codemirror/       ← CodeMirror 样式
```

**技术选型理由**：Vue 3 CDN 加载 + 组件内联，**无需构建步骤**，修改 JS/CSS 即可直接生效。另有 Vite 构建模式（`frontend/` 源码 → `static/dist/`）用于生产优化。

**交互流程**：
1. 用户在聊天区输入自然语言问题
2. 前端发送 `POST /api/v1/query`（或 SSE `POST /api/v1/query/stream`）
3. 后端执行 8 步管线，返回 SQL + 执行结果 + 洞察 + 追问
4. 前端渲染结果卡片（表格视图 / ECharts 图表视图 / 洞察视图）
5. 用户可在 Schema 面板浏览表结构，在右侧面板管理对话/历史/收藏

---

## 8. 启动流程

```
./run.sh 或 python -m nl2sql.main
    │
    ├── 1. 解析 CLI 参数 (--host, --port)
    ├── 2. lsof 检查端口占用 → SIGKILL 清理旧进程
    │
    └── 3. uvicorn.run("nl2sql.main:app")
            │
            └── lifespan 启动阶段：
                    ├── 日志输出 (LLM provider, model, DB URL, Chroma dir)
                    ├── validate_config()      ← 校验所有配置
                    ├── 模型预热 (后台任务)     ← 预加载 SentenceTransformer
                    └── 邮件调度器 (后台任务)    ← 每 60s 检查是否有待发送邮件
            
            lifespan 关闭阶段：
                    ├── 关闭 Embedding Provider
                    ├── 关闭 DB 连接池
                    └── 关闭 ChromaDB 客户端
```

---

## 9. Docker 部署

```
docker-compose.yml
├── nl2sql (端口 8000)
│   ├── restart: unless-stopped     ← 终端关闭后自动保持运行
│   ├── env_file: .env
│   ├── volumes: ./data:/app/data
│   ├── healthcheck: curl /api/v1/health (30s interval)
│   ├── resources: 1G memory / 2 CPU limit
│   └── depends_on: chromadb (healthy)
│
└── chromadb (端口 8001)
    ├── image: chromadb/chroma:latest
    ├── restart: unless-stopped
    ├── volumes: ./data/chroma_server:/chroma/chroma
    ├── environment: IS_PERSISTENT=TRUE, ANONYMIZED_TELEMETRY=FALSE
    └── healthcheck: /api/v1/heartbeat (10s interval)
```

**Dockerfile** 为多阶段构建：builder 阶段编译安装依赖 + 预下载 Embedding 模型，runtime 阶段最小化镜像 + 非 root 用户 `nl2sql` 运行。

---

## 10. 测试体系

```
tests/
├── conftest.py              ← Mock LLM + 内存 SQLite fixture（3 张表 + 示例数据）
├── test_api.py              ← 完整 API 集成测试
├── test_integration.py      ← 端到端管线测试
├── test_admin_routes.py     ← 管理后台 API 测试
├── test_validator.py        ← SQL 校验（语法/表名/字段名）
├── test_executor.py         ← SQL 执行器（AST 只读安全）
├── test_connector.py        ← DB 连接器（表结构自省）
├── test_langchain_agent.py  ← LLM Agent SQL 生成/提取
├── test_cache.py            ← 三层语义缓存
├── test_variable_masker.py  ← 变量掩码
├── test_schema_retriever.py ← Schema 向量检索
├── test_fewshot_retriever.py← Few-shot 检索
├── test_embedding.py        ← Embedding Provider (本地)
├── test_openai_embedding.py ← Embedding Provider (OpenAI)
├── test_semantic_store.py   ← 语义层存储 CRUD
├── test_semantic_resolver.py← 语义解析匹配
├── test_history.py          ← 查询历史 CRUD
├── test_conversation.py     ← 对话 CRUD
├── test_annotation.py       ← 标注 CRUD
├── test_prompt.py           ← Prompt 模板 CRUD
├── test_insight_template_store.py ← 洞察模板存储
├── test_stats.py            ← 统计聚合
├── test_middleware.py       ← 中间件（限流/认证）
├── test_config_validator.py ← 配置校验
├── test_data_masking.py     ← 数据脱敏
├── test_board_store.py      ← 业务看板
├── test_permissions.py      ← 角色权限
├── test_utils.py            ← 工具函数
└── benchmark.py             ← 性能基准测试
```

运行：`make test` 或 `PYTHONPATH=src python -m pytest tests/ -v`
覆盖率阈值：60%（`--cov-fail-under=60`），当前 30 个测试文件

---

## 11. 技术栈总览

| 层面 | 技术 | 备注 |
|------|------|------|
| **Web 框架** | FastAPI + Uvicorn | async/await，自动 OpenAPI |
| **LLM 接入** | LangChain | OpenAI 兼容 API + Anthropic Claude 双通道 |
| **LLM 模型** | deepseek-chat（主/轻量通用） | 可配置 `sql_gen_model` / `light_model` |
| **向量数据库** | ChromaDB | Schema 索引 + Few-shot 检索 + 语义缓存 |
| **Embedding** | SentenceTransformer（本地）/ OpenAI（远程） | 默认 `all-MiniLM-L6-v2` |
| **SQL 解析** | sqlglot | AST 校验 + 格式化 |
| **DB 连接** | SQLAlchemy 2.0 | MySQL / PostgreSQL / SQLite / Oracle |
| **DB 迁移** | Alembic | 版本管理（基线已建立） |
| **配置** | pydantic-settings | `.env` 文件驱动 + API 热更新 |
| **认证** | JWT (HS256) | 24h 过期，多租户 payload |
| **密码** | bcrypt | JSON 文件存储 |
| **前端** | Vue 3 CDN + ECharts + CodeMirror | 无构建步骤，另有 Vite 构建模式 |
| **样式** | CSS Variables | Dodger Blue (#1E90FF) 主题 + 亮/暗切换 |
| **容器化** | Docker 多阶段构建 + docker-compose | restart: unless-stopped，资源限制 1G/2CPU |
| **CI** | GitHub Actions | ruff lint + mypy + pytest + Docker build |
| **测试** | pytest + 内存 SQLite | 30 测试文件，60% 覆盖率底线 |
| **监控** | Prometheus | `/metrics` 端点 (prometheus-fastapi-instrumentator) |
