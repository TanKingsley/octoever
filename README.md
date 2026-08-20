# OctoEver (NL2SQL)

自然语言 → SQL 查询系统。输入"查一下昨天的订单总数"，输出 `SELECT COUNT(*) FROM orders WHERE date = ...` 并返回结果。

## 快速开始

```bash
git clone <repo> && cd octoever

# 安装
pip install -e ".[dev]"

# 配置
cp .env.example .env   # 编辑填入 OPENAI_API_KEY、META_DATABASE_URL 和 DATABASE_URL

# 启动
python -m octoever.main
# → http://localhost:8000 (工作台)  http://localhost:8000/docs (API)

# 测试
pytest tests/ -v
```

## 功能一览

### 核心引擎
- **NL → SQL**: 自然语言 → Schema检索 → Few-shot → LLM生成 → 校验修复 → 执行
- **多方言**: SQLite / PostgreSQL / MySQL / Oracle / MSSQL
- **双模式**: Direct (单次生成) / Agent (工具调用)
- **LLM 后端**: OpenAI / Anthropic / 兼容代理

### 三层缓存
| 层 | 机制 | 省 Token |
|----|------|----------|
| L1 | 问题完全相同 → 直接返回 | 100% |
| L2 | 仅变量不同 → 正则替换 | 100% |
| L3 | 结构相同变量变更 → LLM 填值 | ~80% |

### 多轮对话
- 自动管理对话会话，LLM 感知上下文
- 支持代词指代："再筛选北京的" 理解前文的表名和条件
- 对话历史面板，一键切换/新建/删除

### Prompt 模板
- 可视化编辑器，支持 `{schema_prompt} {question} {dialect}` 等变量
- 多模板管理，一键切换默认
- 点击变量自动插入

### 监控 & 标注
- **监控大盘** (`/dashboard`): 查询量/缓存命中率/错误率/方言分布/热门表
- **标注平台**: 审核 SQL 结果，修正并导出微调数据集
- **Prometheus**: `/metrics` 端点暴露请求延迟/错误率/并发数

### 安全
- **AST 级校验**: sqlglot 解析语法树，拒绝任何非只读语句
- **API Key 鉴权**: Bearer Token（可选启用）
- **IP 限流**: 滑动窗口，每 IP 独立计数（可选启用）
- **启动校验**: 自动检测 10+ 配置问题

### 运维
- **Docker**: 多阶段构建 + Compose（含 ChromaDB 独立服务）
- **Alembic**: 数据库迁移版本管理
- **健康检查**: `/api/v1/health` 检测 DB/LLM/ChromaDB/Embedding
- **SSE 流式**: 实时推送查询进度

## 项目结构

```
octoever-project/
├── src/octoever/
│   ├── main.py                  # FastAPI 入口 + CLI + lifespan 管理
│   ├── config.py                # pydantic-settings 配置管理
│   ├── config_validator.py      # 启动配置校验
│   ├── chroma.py                # ChromaDB PersistentClient 单例
│   ├── db/
│   │   ├── connector.py         # 数据库连接 + Schema 自省
│   │   └── executor.py          # AST 级安全 SQL 执行器
│   ├── llm/
│   │   ├── base.py              # LLM 抽象接口
│   │   └── langchain_agent.py   # LangChain SQL Agent (Direct/Agent)
│   ├── embedding/               # Embedding 抽象 + 本地/远程实现
│   ├── cache/
│   │   ├── semantic_cache.py    # 三层语义缓存 (L1/L2/L3)
│   │   └── variable_masker.py   # 变量掩码 + 参数化替换
│   ├── schema/retriever.py      # 表结构向量索引 + ChromaDB 检索
│   ├── fewshot/                 # Few-shot 示例管理 + 向量检索
│   ├── semantic/
│   │   ├── store.py             # 语义层 CRUD (术语/指标/关联)
│   │   ├── resolver.py          # 问题语义匹配 (精确/Token/模糊)
│   │   └── presets.py           # 6 大行业预设 (公安/金融/电商等)
│   ├── validator/sql_validator.py # sqlglot SQL 校验 + 自动修复
│   ├── interpreter/
│   │   ├── insight_analyzer.py  # LLM 结果洞察分析
│   │   └── followup_generator.py # LLM 追问推荐生成
│   ├── history/store.py         # 查询历史 (MySQL 元库, 500 条)
│   ├── conversation/store.py    # 多轮对话管理
│   ├── annotation/              # 标注数据收集 (微调数据)
│   ├── prompt/store.py          # 提示词模板 (4 套内置预设)
│   ├── stats/aggregator.py      # 监控大盘统计
│   ├── auth/
│   │   ├── jwt_handler.py       # JWT 签发与验证 (HS256)
│   │   └── user_store.py        # 用户存储 (MySQL 元库, bcrypt)
│   ├── admin/routes.py          # 管理后台 API (用户/配置/备份)
│   ├── middleware/
│   │   ├── tenant.py            # JWT 多租户中间件
│   │   ├── auth.py              # API Key 鉴权 (Legacy)
│   │   └── rate_limit.py        # 滑动窗口 IP 限流
│   ├── utils/                   # 工具集 (原子写/权限/脱敏/邮件/审计等)
│   ├── api/
│   │   ├── routes.py            # REST API (60+ 端点)
│   │   └── schemas.py           # Pydantic 请求/响应模型
│   └── static/                  # Vue 3 SPA (无构建步骤)
├── data/                        # 运行时数据 (SQLite 库 + ChromaDB + 模型缓存)
├── alembic/                     # 数据库迁移
├── tests/                       # 测试套件
├── docs/                        # 文档
│   ├── architecture.md          # 架构文档
│   ├── pipeline.md              # 管线文档
│   └── api.md                   # API 参考
├── Dockerfile                   # 多阶段构建
├── docker-compose.yml           # App + ChromaDB
└── .github/workflows/ci.yml     # CI Pipeline
```

> 完整架构说明见 [docs/architecture.md](docs/architecture.md)

## API 端点

### 核心
| Method | Path | 说明 |
|--------|------|------|
| POST | `/api/v1/query` | NL → SQL（核心） |
| POST | `/api/v1/query/stream` | SSE 流式查询 |
| POST | `/api/v1/execute` | 直接执行 SQL |
| POST | `/api/v1/export` | 导出 XLSX/CSV |
| GET | `/api/v1/schema` | 数据库 Schema |
| GET | `/api/v1/health` | 健康检查 |

### 会话 & 历史
| Method | Path | 说明 |
|--------|------|------|
| POST | `/api/v1/conversations` | 新建对话 |
| GET | `/api/v1/conversations` | 列出对话 |
| GET | `/api/v1/conversations/{id}` | 对话详情 |
| DELETE | `/api/v1/conversations/{id}` | 删除对话 |
| GET | `/api/v1/history` | 查询历史 |
| POST | `/api/v1/history/{id}/favorite` | 收藏/取消 |

### Prompt & 标注
| Method | Path | 说明 |
|--------|------|------|
| GET/POST/PUT/DELETE | `/api/v1/prompts` | Prompt 模板 CRUD |
| POST | `/api/v1/prompts/{id}/default` | 设为默认 |
| GET/POST/PUT/DELETE | `/api/v1/annotations` | 标注 CRUD |
| GET | `/api/v1/annotations/export` | 导出训练数据 |

### 监控 & 缓存
| Method | Path | 说明 |
|--------|------|------|
| GET | `/api/v1/stats/dashboard` | 完整仪表盘 |
| GET | `/api/v1/stats/overview` | 核心指标 |
| GET | `/api/v1/stats/daily` | 每日趋势 |
| GET | `/api/v1/cache/stats` | 缓存统计 |
| DELETE | `/api/v1/cache` | 清空缓存 |
| GET | `/metrics` | Prometheus 指标 |

## 配置

```bash
# .env
# ---- LLM ----
LLM_PROVIDER=openai              # openai | anthropic
OPENAI_API_KEY=sk-xxx
SQL_GEN_MODEL=gpt-4o
SQL_GEN_MODE=direct              # direct | agent

# ---- 数据库 ----
META_DATABASE_URL=sqlite:///./data/octoever_meta.db   # 元数据库（必填，生产用 MySQL）
DATABASE_URL=sqlite:///./data/dev.db                  # 业务数据库

# ---- Embedding ----
EMBEDDING_PROVIDER=local         # local | openai
EMBEDDING_MODEL=BAAI/bge-small-zh-v1.5 # 中文检索推荐；或 all-MiniLM-L6-v2 / text-embedding-3-small

# ---- 缓存 ----
CACHE_ENABLED=true
CACHE_SIMILARITY_THRESHOLD=0.08  # 余弦距离，越小越严格

# ---- 安全 ----
SQL_TIMEOUT=30
MAX_RESULT_ROWS=1000
API_KEY=                         # 留空=不启用鉴权
RATE_LIMIT_PER_MINUTE=0          # 0=不限流
```

## Docker 部署

```bash
docker compose up -d
# → App: http://localhost:8000
# → ChromaDB: 仅内部访问（无对外端口）
# → Prometheus metrics: http://localhost:8000/metrics

# 含 PostgreSQL 的部署
# 取消 docker-compose.yml 中 postgres 服务的注释
# DATABASE_URL=postgresql://user:pass@postgres:5432/demo
```

## Pipeline

```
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

## 技术栈

| 层 | 技术 |
|----|------|
| LLM | LangChain + OpenAI/Anthropic |
| SQL 校验 | sqlglot (AST 级别) |
| 数据库 | SQLAlchemy 2.0 + Alembic |
| 向量库 | ChromaDB + sentence-transformers |
| Web | FastAPI + Pydantic v2 + SSE |
| 缓存 | ChromaDB 余弦相似度 + 变量掩码 |
| 监控 | Prometheus + 内置仪表盘 |
| 部署 | Docker + Compose + CI (GitHub Actions) |
