# OctoEver 项目架构总览

> 生成日期：2026-07-28 | 当前版本：v0.14.2

让新成员快速理解项目全貌的速查文档。涵盖整体架构、核心管线、源码模块、技术栈、数据存储和安全体系。

---

## 一、一句话定位

**自然语言 → SQL 的智能查询系统**。用户输入"上月订单总数"，系统通过 8 步管线生成 SQL、安全执行、返回结果并提供数据洞察。

---

## 二、整体架构（三层）

```
┌─────────────────────────────────────┐
│  前端 (Vue 3 SPA)                    │
│  static/index.html + 14 SFC 组件    │
│  CDN 模式（无构建步骤直接生效）       │
└──────────────┬──────────────────────┘
               │ REST + SSE (JWT 认证)
┌──────────────▼──────────────────────┐
│  后端 (FastAPI)                      │
│  ┌─────────────────────────────────┐│
│  │ 中间件: JWT多租户 → 权限 → 限流  ││
│  ├─────────────────────────────────┤│
│  │ 核心管线 (8 步):                  ││
│  │  语义 → Schema检索 → FewShot     ││
│  │  → 缓存 → LLM生成 → 校验修复     ││
│  │  → 安全执行 → 洞察+追问          ││
│  ├─────────────────────────────────┤│
│  │ 功能模块:                        ││
│  │  会话 / 历史 / 收藏 / 标注       ││
│  │  模板 / 洞察 / 脱敏 / 语义层     ││
│  │  告警 / 审批 / 调度 / 文档抽取   ││
│  └─────────────────────────────────┘│
└──────────────┬──────────────────────┘
               │
┌──────────────▼──────────────────────┐
│  数据层                              │
│  用户 DB  →  SQLAlchemy 只读查询     │
│  应用数据 →  JSON 文件，按租户隔离   │
│  向量索引 →  ChromaDB 持久化         │
└─────────────────────────────────────┘
```

---

## 三、核心 8 步管线

```
用户自然语言问题
  │
  ├─ Step 0  语义解析          业务术语/指标/关联匹配           0 次 LLM
  ├─ Step 1  Schema 检索       ChromaDB 向量检索 Top-K 表      0 次 LLM
  ├─ Step 2  Few-shot 检索     相似问答示例对检索               0 次 LLM
  ├─ Step 3  语义缓存查找       L1 精确/L2 变量替换/L3 填值     0 次 LLM
  ├─ Step 4  上下文化           对话历史 + Prompt 模板           0 次 LLM
  │          以上全部是检索/匹配，不调用 LLM
  ├─ Step 5  🤖 LLM 生成 SQL   Direct 或 Agent 模式            1 次 LLM (主模型)
  ├─ Step 6  AST 校验 + 修复    sqlglot 解析，失败重试最多 2 次  0~2 次 LLM
  ├─ Step 7  执行 + 洞察        安全查询 + 结果解读 + 追问推荐   1~2 次 LLM (轻量)
  ├─ Step 8  记录历史 + 对话     JSON 持久化                    0 次 LLM
  │
  ▼
SSE 流式响应 → 前端渲染
  { sql, columns, rows, insight, followup_questions, history_id, ... }
```

### LLM 调用统计

| 场景 | 主模型 | 轻量模型 | 合计 |
|------|:---:|:---:|:---:|
| 正常查询 | 1 | 2 | **3** |
| 缓存命中 | 0 | 2 | **2** |
| 校验失败 (1 次修复) | 2 | 2 | **4** |
| 关闭执行 (execute=false) | 1 | 0 | **1** |
| 关闭洞察 | 1 | 0 | **1** |

---

## 四、源码模块地图 (`src/octoever/`)

### 入口 & 配置

| 模块 | 文件 | 职责 |
|------|------|------|
| 入口 | `main.py` | FastAPI app 定义、lifespan 生命周期（启动校验、模型预热、邮件调度）、CLI |
| 配置 | `config.py` | pydantic-settings 全局单例，读取 `.env` |
| 配置校验 | `config_validator.py` | 启动时校验 10+ 配置项（DB 连接、LLM Key、Embedding、ChromaDB 目录可写性） |
| ChromaDB | `chroma.py` | PersistentClient 线程安全单例 |

### API 层

| 模块 | 职责 |
|------|------|
| `api/routes.py` | 主路由入口（router 注册） |
| `api/routes_query.py` | NL → SQL 查询 + SSE 流式 + 直接执行 SQL |
| `api/routes_auth.py` | 登录认证 |
| `api/routes_crud.py` | 对话/历史/收藏/标注等 CRUD |
| `api/routes_semantic.py` | 语义层管理 |
| `api/routes_alerts.py` | 告警规则 + 通知渠道管理 |
| `api/routes_approval.py` | 审批流程 |
| `api/routes_cost.py` | 成本追踪 |
| `api/routes_docs.py` | 文档管理（上传/解析/检索） |
| `api/routes_extraction.py` | 智能提取（模型配置/任务管理） |
| `api/routes_masking.py` | 数据脱敏规则 |
| `api/routes_schedule.py` | 定时任务调度 |
| `api/routes_review.py` | 人工审核 |
| `api/schemas.py` | Pydantic 请求/响应模型 |
| `admin/routes.py` | 管理后台（用户/配置/备份） |

### LLM 层

| 模块 | 文件 | 职责 |
|------|------|------|
| 抽象接口 | `llm/base.py` | LLMProvider 抽象基类 + GenerationResult |
| LangChain Agent | `llm/langchain_agent.py` | SQL 生成引擎：Direct 模式（单次 prompt → SQL）/ Agent 模式（LangChain SQL Agent 工具调用） |

### 检索 & Embedding

| 模块 | 职责 |
|------|------|
| `embedding/` | Embedding 抽象 + SentenceTransformer 本地 + OpenAI 远程 + 工厂函数 |
| `schema/retriever.py` | 表结构向量化 → ChromaDB 索引 → Top-K 检索 |
| `fewshot/` | Few-shot 示例向量存储 + 检索 |

### 缓存 & 校验

| 模块 | 职责 |
|------|------|
| `cache/` | 三层语义缓存：L1 精确匹配 / L2 变量替换 / L3 LLM 填值 |
| `validator/sql_validator.py` | sqlglot AST 解析：语法校验 + 表名/字段名存在性 + 自动修复 |

### 语义层

| 模块 | 职责 |
|------|------|
| `semantic/store.py` | 业务术语/指标/表关联 JSON 持久化 |
| `semantic/resolver.py` | 问题匹配：精确 → Token 重叠 → 模糊匹配（>60% 阈值） |
| `semantic/presets.py` | 6 大行业预设：公安/金融/电商/医疗/制造/法律 |

### 数据管理

| 模块 | 职责 |
|------|------|
| `conversation/store.py` | 多轮对话（每对话 100 轮，LLM 感知最近 5 轮） |
| `history/store.py` | 查询历史（500 条，搜索/收藏） |
| `prompt/store.py` | Prompt 模板 CRUD，4 套内置预设 |
| `annotation/` | 标注数据 + 导出训练数据（JSONL） |
| `interpreter/` | LLM 结果洞察 + 追问推荐 |

### 认证 & 中间件

| 模块 | 职责 |
|------|------|
| `auth/jwt_handler.py` | JWT HS256 签发/验证，24h 过期，载荷含 username/tenant_id/role |
| `auth/user_store.py` | JSON 用户存储，bcrypt 密码哈希 |
| `middleware/tenant.py` | JWT 多租户上下文注入 |
| `middleware/rate_limit.py` | 滑动窗口 IP 限流 |

### 新增企业模块

| 模块 | 职责 |
|------|------|
| `extraction/` | 文档智能抽取引擎（文件上传/异步分块/多格式解析） |
| `alerts/` | 告警系统（规则管理/触发判断/多渠道通知） |
| `schedule/` | 定时任务调度引擎 |
| `review/` | 审批流程 |
| `cost/` | LLM 调用成本追踪 |
| `confidence/` | 查询置信度评分 |

### 工具集 (`utils/`)

| 模块 | 职责 |
|------|------|
| `atomic_write.py` | 原子写（temp → fsync → os.replace） |
| `permissions.py` | 4 级角色：admin(100) > analyst(60) > editor(40) > viewer(20) |
| `data_masking.py` | 手机/身份证/邮箱/银行卡自动检测打码 |
| `audit_log.py` | 审计日志（500 条环形覆盖） |
| `email_scheduler.py` | 定时邮件报告 |
| `doc_store.py` | 文档向量存储 |
| 其他 | 日志格式化、收藏夹、看板、分享、时间解析等 |

---

## 五、前端架构

### 页面入口（5 个）

| 页面 | 路径 | 说明 |
|------|------|------|
| 工作台 | `index.html` | 主 SPA：聊天区 + Schema 面板 + 结果展示 + 右侧面板 |
| 登录 | `login.html` | JWT 登录认证 |
| 仪表盘 | `dashboard.html` | 监控大盘（ECharts：查询量/缓存命中率/错误率/趋势图） |
| 业务看板 | `board.html` | 卡片拖拽 + ECharts 图表 |
| 分享查看 | `share.html` | 无需登录查看分享结果 |

### 运行模式

- **默认 CDN 模式**：Vue 3 通过 CDN 加载，组件在 `app.js` 中内联定义，修改 JS/CSS 即时生效，无需构建
- **Vite 构建模式**（生产优化）：`frontend/src/` 下 14 个 Vue SFC 组件，`vite build` → `static/dist/`

### 状态管理

4 个 Vue 3 `reactive()` store 挂 `window` 全局：

| Store | 行数 | 职责 |
|------|:---:|------|
| `app-store.js` | 85 | 全局状态：认证/主题/健康灯/UI 开关/权限 |
| `query-store.js` | 1028 | 查询核心：问题/对话/Schema/历史/收藏/模板/执行 |
| `query-history.js` | 104 | 历史列表状态 |
| `query-schema.js` | 35 | Schema 面板状态 |

### 键盘快捷键

| 快捷键 | 功能 |
|------|------|
| `Ctrl+Enter` | 执行查询 |
| `Ctrl+K` | 切换暗/亮主题 |
| `Ctrl+B` | 切换左侧 Schema 面板 |
| `Ctrl+H` | 切换右侧面板 |
| `Esc` | 关闭弹窗 |

---

## 六、技术栈

| 层 | 选型 | 备注 |
|------|------|------|
| Web 框架 | FastAPI + Uvicorn + Pydantic v2 | async/await，自动 OpenAPI |
| LLM 接入 | LangChain | OpenAI 兼容 API + Anthropic Claude 双通道 |
| 默认模型 | deepseek-chat | 主模型和轻量模型可分别配置 |
| SQL 解析 | sqlglot | AST 级语法校验 + 格式化 |
| 数据库连接 | SQLAlchemy 2.0 | SQLite / PostgreSQL / MySQL / Oracle / MSSQL |
| 数据库迁移 | Alembic | 版本管理（基线已建立） |
| 向量库 | ChromaDB | HNSW 索引 + 余弦相似度 |
| Embedding | sentence-transformers | 默认 all-MiniLM-L6-v2 (384 维) |
| 配置管理 | pydantic-settings | `.env` 文件驱动 + API 热更新 |
| 认证 | JWT HS256 | 24h 过期，多租户 payload |
| 密码 | bcrypt | JSON 文件存储 |
| 前端 | Vue 3 + ECharts + CodeMirror | CDN 模式，无构建步骤 |
| 样式 | CSS Variables | Dodger Blue (#1E90FF) 主题 + 亮/暗切换 |
| 容器化 | Docker 多阶段 + Compose | app + ChromaDB 双服务 |
| 监控 | Prometheus | `/metrics` 端点 |
| 测试 | pytest + 内存 SQLite | 38 个测试文件，覆盖率底线 55% |
| CI | GitHub Actions | ruff + mypy + pytest + Docker build |

---

## 七、数据存储设计

### 核心原则

**所有应用数据用 JSON 文件存储**，不依赖关系型数据库。用户的业务数据库仅通过 SQLAlchemy 做表结构自省和只读查询。

### 文件布局

```
data/{tenant_id}/
├── users.json           ← 用户（bcrypt 密码）
├── history.json         ← 查询历史（最近 500 条）
├── conversations.json   ← 多轮对话（每对话 100 轮）
├── semantic.json        ← 语义层（术语/指标/关联）
├── fewshots.json        ← Few-shot 示例
├── prompts.json         ← Prompt 模板
├── annotations.json     ← 标注数据（微调用）
├── favorites.json       ← 收藏夹 + 分组
├── boards.json          ← 业务看板
├── masking.json         ← 数据脱敏规则
├── insights.json        ← 洞察模板
├── email_schedule.json  ← 邮件调度
├── audit.json           ← 审计日志
└── ...

data/chroma/             ← ChromaDB 向量索引（Schema + Few-shot + 缓存）
```

### 线程安全 & 原子写

- 所有 Store 使用 `threading.Lock()` + 双重检查锁定（DCL）单例
- 文件写入：`temp → fsync → os.replace`（防写入中断损坏）

---

## 八、安全体系（四层）

```
HTTP 请求
  │
  ├─ ① JWT 多租户中间件   HS256 签名，24h 过期，载荷含 username/tenant_id/role
  │     公开路径白名单：/api/v1/auth/login, /health, /docs, 静态文件, HTML 页面
  │
  ├─ ② 角色权限检查       admin(100) > analyst(60) > editor(40) > viewer(20)
  │     每个 API 端点声明 require_role
  │
  ├─ ③ IP 滑动窗口限流     超过 rate_limit_per_minute 返回 429（可选开启）
  │
  └─ ④ SQL AST 只读校验   sqlglot 解析语法树，仅允许 SELECT/CTE/EXPLAIN/DESCRIBE/SHOW
       拒绝 INSERT/UPDATE/DELETE/DROP/ALTER/TRUNCATE（AST 级别，编码混淆无法绕过）
       执行沙箱：sql_timeout 超时 + max_result_rows 行数截断
```

---

## 九、部署架构

```
docker-compose.yml
├── octoever (端口 8000)
│   ├── restart: unless-stopped
│   ├── volumes: ./data:/app/data
│   ├── healthcheck: curl /api/v1/health (30s interval)
│   ├── resources: 1G memory / 2 CPU
│   └── depends_on: chromadb (healthy)
│
└── chromadb (端口 8001)
    ├── image: chromadb/chroma:0.5.23
    ├── restart: unless-stopped
    ├── volumes: ./data/chroma_server:/chroma/chroma
    └── healthcheck: /api/v1/heartbeat (10s interval)
```

Dockerfile 为多阶段构建：builder 编译依赖 + 预下载 Embedding 模型，runtime 最小化镜像 + 非 root 用户运行。

---

## 十、开发命令速查

```bash
make install      # 安装依赖
make dev          # 启动后端 (localhost:8000)
make test         # 运行测试套件
make lint         # ruff 代码检查
make frontend     # 构建 Vue SFC → static/dist/
make frontend-dev # Vite 开发服务器 (localhost:5173)
make clean        # 清理运行时数据
make reset        # 完全重置 + 初始化测试数据
make docker       # Docker 构建 + 启动
```

---

## 十一、项目规模

| 维度 | 数量 |
|------|:---:|
| 后端 Python 源文件 | 90+ |
| Vue SFC 组件 | 14 |
| 独立 HTML 页面 | 5 |
| 测试文件 | 38 |
| 技术文档 | 16 篇 |
| 版本 Changelog | 49 个 (v0.2.0 ~ v0.14.2) |
| REST API 端点 | 60+ |
| 当前版本 | v0.14.2 |
