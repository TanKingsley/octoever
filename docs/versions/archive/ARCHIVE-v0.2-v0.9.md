# 版本存档 · v0.2 – v0.9

> 2026-10-24 由 8 份逐版本发布记录合并（按版本号顺排，正文逐字保留，标题降一级）。
> 阶段性的叙述版见上级目录 `docs/versions/0X-*.md`。


---

<!-- ⬇️ 原 docs/versions/archive/v0.2.0.md -->

## v0.2.0 — 2026-06-25

首个稳定版本，从零构建的生产级 NL2SQL 系统。

### 核心引擎

| 功能 | 说明 |
|------|------|
| NL2SQL 流水线 | Schema检索 → FewShot → 3层缓存 → LLM生成 → AST校验 → 执行 |
| 三层语义缓存 | L1 直接命中 / L2 变量替换 / L3 LLM填值 |
| AST 安全校验 | sqlglot 语法树白名单，拒绝非只读语句 |
| 多数据库 | SQLite / PostgreSQL / MySQL / Oracle / MSSQL |
| SSE 流式查询 | 6 阶段实时进度推送 |
| 意图分类 | 闲聊直接 LLM 回复 / SQL 走完整流水线 |
| 变量掩码 | 正则替换 + 范围追踪，支持数值/日期/字符串 |

### 多租户系统

| 功能 | 说明 |
|------|------|
| JWT 登录 | Bearer Token 鉴权，24h 过期 |
| 用户管理 | bcrypt 密码，JSON 存储，默认 admin/admin123 |
| 数据隔离 | 4 个 JSON Store 按 tenant_id 分目录 |
| ChromaDB 隔离 | Collection 名带租户前缀 |
| 租户中间件 | JWT 验证 → 注入 request.scope |

### 前端 (Vue 3 SPA)

| 组件 | 说明 |
|------|------|
| 工作台 | 三栏布局：Schema + 聊天 + 历史 |
| 暗色模式 | Ctrl+K 切换，CSS 变量联动 |
| 快捷键 | Ctrl+Enter/B/H/K，? 帮助弹窗 |
| CodeMirror | SQL 编辑器（行号+语法高亮+暗色主题） |
| ECharts | 柱/线/饼图，自选轴 |
| 结果表格 | 排序/分页/列筛选/CSV/Excel/MD/JSON导出 |
| Schema 面板 | 树形结构，搜索过滤，展开折叠 |
| 对话管理 | 多轮对话，历史查看，导出 |
| 监控大盘 | 5 指标卡片 + 4 图表，60s 自动刷新 |
| 登录页 | 独立页面，记住用户名 |
| 配置面板 | 4 标签页 (LLM/数据库/高级/用户) |
| 个人信息 | 修改密码弹窗 |

### 管理端点

| 端点 | 说明 |
|------|------|
| GET/PUT /admin/config | 系统配置读写 |
| POST /admin/test-db | 数据库连接测试 |
| POST /admin/test-llm | LLM 连通性测试 |
| GET/POST/DELETE /admin/users | 用户 CRUD |

### 运维

| 功能 | 说明 |
|------|------|
| Docker | 多阶段构建 + Compose (含 ChromaDB 服务) |
| CI | GitHub Actions (test + lint + docker) |
| Makefile | dev/test/clean/db-init/reset/docker/shell |
| CLI | nl2sql / init / --version / --help |
| 配置校验 | 启动时 10+ 项自动检测 |
| 原子写入 | mkstemp + fsync + os.rename |
| Prometheus | /metrics 端点 |
| Alembic | 数据库迁移基线 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.3.0.md -->

## v0.3.0 — 2026-06-25

### 新增功能

| 功能 | 说明 |
|------|------|
| @表名.列名补全 | 选中表后输入 `.` 弹出列名+类型，彩虹色标签 |
| 对话重命名 | 双击左侧对话标题即可编辑 |
| 导出对话 | 📝 Markdown / 📥 JSON 双格式 |
| 历史搜索 | 右侧历史面板顶部搜索框，实时过滤 |
| 历史清空 | 历史标签页清空按钮（保留收藏） |
| @菜单键盘导航 | ↑↓ 选表/列，Enter 确认 |
| Schema 刷新按钮 | Schema 标题旁 🔄 手动刷新表结构 |
| 暗色滚动条 | Webkit 滚动条适配暗色模式 |
| 面板拖拽 | 侧栏边缘 4px 手柄，拖拽调整宽度 (180-500px) |
| 加载骨架屏 | Vue 挂载前显示加载动画 |

### 修复

| 问题 | 修复 |
|------|------|
| 死锁 | `Lock()` → `RLock()` 解决 factory 嵌套调用 |
| 模型阻塞 | 懒加载 + 共享 provider + `HF_HUB_OFFLINE=1` |
| .env 打码覆盖 | PUT 端点跳过 `***` 值 |
| base_url 缺 `/v1` | `.env` + `config.py` 同时修正 |
| 方言映射 | postgresql→postgres, mssql→tsql |
| UNION 误拦 | AST 白名单加 Union |
| `.` 空弹窗 | 选完列后再按 `.` 不弹"无匹配" |
| `.` URL 误触发 | URL 中的点不再触发列补全 |
| 嵌入模型"需重启" | 改为"改后重启"且高亮 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.4.0.md -->

## v0.4.0 — 2026-06-26

### 新增功能

| 功能 | 说明 |
|------|------|
| 左侧导航栏 | 新增 32px 宽可拖拽左侧图标栏（范围 32-200px），垂直排列底部图标 |
| 控制栏上边界拖拽 | 聊天区与控制栏之间新增水平拖拽手柄，可调整聊天区高度 |
| 控制栏下边界拖拽 | 控制栏与输入区之间水平拖拽手柄（已有功能，本次优化视觉） |

### 优化

| 项 | 说明 |
|------|------|
| 水平分隔线减窄 | `.h-divider` 高度从 3px → 0.6px，视觉更轻量 |
| 状态栏精简 | ⚙️ 系统配置、? 快捷键、👤 个人资料从顶部状态栏移至左侧导航栏底部 |
| 拖拽手柄统一 | `startResize` 支持 leftnav/sidebar/rightbar 三种面板，最小宽度各自独立 |
| 侧边分隔线独立 | `.side-divider` 与 `.h-divider` 拆分为独立规则，互不影响 |

### 布局变更

```
v0.3.0:                        v0.4.0:
┌─ status-bar ────────────┐    ┌─ status-bar ────────────┐
│ 🧠 DB LLM Cache 📊 ☀️ 👤 🚪 ☰ 📋 ⚙️ ? │  │ 🧠 DB LLM Cache 📊 ☀️ 🚪 ☰ 📋 │
├─────────────────────────┤    ├─────────────────────────┤
│ sidebar │ main │ rbar   │    │ leftnav │ sidebar │ main │ rbar │
│         │      │        │    │   ⚙️    │         │      │      │
│         │      │        │    │   ?     │         │      │      │
│         │      │        │    │   👤    │         │      │      │
└─────────────────────────┘    └─────────────────────────┘
```

### 文件变更

| 文件 | 变更 |
|------|------|
| `src/nl2sql/static/index.html` | `#app-body` 新增 `<left-nav-bar>` + 拖拽手柄；控制栏上方新增 `.h-divider` |
| `src/nl2sql/static/css/app.css` | 新增 `--leftnav-w: 32px`、`#leftnav` 样式；`.h-divider` 拆分且减至 0.6px |
| `src/nl2sql/static/js/app.js` | 新增 `left-nav-bar` 组件；`status-bar` 移除 ⚙️ ? 👤 |
| `src/nl2sql/static/js/stores/query-store.js` | 新增 `startResizeY0`；`startResize` 支持 `leftnav` |

### 版本号更新

| 文件 | 旧 | 新 |
|------|-----|------|
| `pyproject.toml` | 0.2.0 | 0.4.0 |
| `src/nl2sql/__init__.py` | 0.1.0 | 0.4.0 |
| `src/nl2sql/main.py` (FastAPI) | 0.1.0 | 0.4.0 |
| `src/nl2sql/main.py` (CLI) | 0.2.0 | 0.4.0 |
| `src/nl2sql/api/routes.py` | 0.2.0 | 0.4.0 |
| `Makefile` | 0.2.0 | 0.4.0 |
| `src/nl2sql/static/js/app.js` | v0.3.0 | v0.4.0 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.5.0.md -->

## v0.5.0 — 2026-06-26

### 核心升级：NL → SQL → Data → NL Insight（商业问数系统）

从「自然语言转 SQL 工具」升级为「商业问数系统」。在 Pipeline 末尾新增**结果解读**和**推荐追问**两个阶段，形成完整的 `NL → SQL → 数据 → 自然语言洞察` 闭环。

### 新增功能

| 功能 | 说明 |
|------|------|
| 🧠 结果洞察 | SQL 执行后，自动调用轻量 LLM 将数据转化为自然语言业务解读（结论先行 + 关键发现 + 数据亮点） |
| 💭 推荐追问 | 基于当前问题+结果，自动生成 3-5 个自然语言跟进问题，点击即触发新查询 |
| 📊 洞察卡片 | 前端新增「💡 洞察」tab，默认优先展示洞察（含追问芯片按钮） |
| 🗣️ 多轮对话增强 | 对话存储记录执行结果摘要，LLM 上下文包含历史数据列名和洞察，支持"这个品类按周拆分"等指代理解 |

### Pipeline 变更

```
v0.4.0: Schema → Few-shot → Cache → 上下文 → Prompt模板 → LLM生成 → 校验修复 → (解释) → 执行 → 记录
v0.5.0: Schema → Few-shot → Cache → 上下文 → Prompt模板 → LLM生成 → 校验修复 → (解释) → 执行 → ⭐ 结果解读 → ⭐ 推荐追问 → 记录(增强)
```

### 优化

| 项 | 说明 |
|------|------|
| `light_model` 启用 | 配置中已预留的 `light_model` 正式用于解读/追问，与 SQL 生成主模型分离，节省成本 |
| SSE done 事件补全 | 修复 `explanation` 字段遗漏的 bug，新增 `insight`/`followup_questions`/`analysis_type` |
| 对话 Turn 增强 | `ConversationTurn` 新增 `row_count`/`columns_summary`/`key_insight` 字段，兼容旧数据 |
| 零行结果处理 | 无数据时跳过 LLM 调用，直接返回提示文案 |
| LLM 失败降级 | InsightAnalyzer/FollowupGenerator 均有 fallback 逻辑，确保洞察 tab 始终有内容 |

### 文件变更

| 文件 | 变更类型 | 说明 |
|------|---------|------|
| `src/nl2sql/interpreter/__init__.py` | NEW | 解释器包入口 |
| `src/nl2sql/interpreter/prompts.py` | NEW | 解读+追问 Prompt 模板 |
| `src/nl2sql/interpreter/insight_analyzer.py` | NEW | 结果洞察分析器（轻量模型） |
| `src/nl2sql/interpreter/followup_generator.py` | NEW | 推荐追问生成器（轻量模型） |
| `src/nl2sql/llm/base.py` | MODIFY | 新增 `interpret_results()` 抽象方法 |
| `src/nl2sql/llm/langchain_agent.py` | MODIFY | 实现 `interpret_results()`，委托给 InsightAnalyzer |
| `src/nl2sql/api/schemas.py` | MODIFY | `NLQueryRequest` 加 `include_insight`；`SQLResult` 加 `insight`/`followup_questions`/`analysis_type` |
| `src/nl2sql/api/routes.py` | MODIFY | Pipeline 插入 Step 6.5；补全 SSE done 字段；增强对话记录 |
| `src/nl2sql/conversation/store.py` | MODIFY | `ConversationTurn` 增强；`build_context_prompt` 追加结果摘要 |
| `src/nl2sql/static/js/stores/query-store.js` | MODIFY | 新增 `followUp()`/`toggleInsight()`；SSE 加入 `insight` 阶段 |
| `src/nl2sql/static/js/app.js` | MODIFY | 新增 `insight-card` 组件；`result-card` 加洞察 tab + 默认逻辑 |
| `src/nl2sql/static/css/app.css` | MODIFY | 新增 `.insight-card`/`.followup-section`/`.followup-chip` 样式 |

### 不修改的文件

- `cache/` — 缓存层不变（洞察不缓存）
- `schema/retriever.py` — Schema 检索不变
- `fewshot/` — Few-shot 检索不变
- `validator/` — SQL 校验不变
- `db/executor.py` — 执行器不变
- `middleware/` — 鉴权限流不变
- `embedding/` — 嵌入层不变
- `admin/` — 管理端点不变

### 版本号更新

| 文件 | 旧 | 新 |
|------|-----|------|
| `pyproject.toml` | 0.4.0 | 0.5.0 |
| `src/nl2sql/__init__.py` | 0.4.0 | 0.5.0 |
| `src/nl2sql/main.py` (FastAPI + CLI) | 0.4.0 | 0.5.0 |
| `src/nl2sql/api/routes.py` | 0.4.0 | 0.5.0 |
| `Makefile` | 0.4.0 | 0.5.0 |
| `src/nl2sql/static/js/app.js` | v0.4.0 | v0.5.0 |

### 设计决策

| 决策 | 选择 | 原因 |
|------|------|------|
| 解读模型 | `light_model` 独立实例 | 节省成本，SQL 用主模型，解读用轻量模型 |
| 结果截断 | 前 20 行，max 2000 字符 | 控制 token 预算 |
| 洞察缓存 | 不缓存 | 数据变化会导致过期解读 |
| 默认 tab | 有洞察时首选洞察 | 体现新功能，可一键切回表格 |
| 追问交互 | 点击即填入+自动查询 | 加速探索流 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.6.0.md -->

## v0.6.0 — 2026-06-27

### 概述

稳定性 + 可观测性增强版本。修复 v0.5.0 引入的多个 bug，补全 Pipeline 日志和前端耗时展示，优化中文输出体验。

### Bug 修复

| # | 问题 | 根因 | 修复 |
|---|------|------|------|
| 1 | 消息编辑覆盖失效 | `msg-question` 未收到数组索引，`findIndex` 全局搜第一个 result | `v-for` 传 `:index="i"`，`_replaceIdx = index+1` 精确定位，增加合法性校验 |
| 2 | 系统配置 LLM 测试持续失败 | macOS 失效代理 `127.0.0.1:29290`，httpx 默认 `trust_env=True` 走代理导致 SSL 超时 | `_build_llm` 和 `test_llm` 的 ChatOpenAI 统一加 `http_client=httpx.Client(trust_env=False)` |
| 3 | API Key 被覆盖为打码值 | 前端展示打码 key `sk-6***2161`，保存配置时直接回写 `.env` | `PUT /config` 检测 `***` 跳过写入，保留 `.env` 现有值 |
| 4 | SSE done 事件缺少 `explanation` | 手动构造 JSON payload 时遗漏字段 | 补全 `explanation`、`conversation_id` 字段 |

### 新增功能

| 功能 | 说明 |
|------|------|
| Pipeline 分步日志 | 8 步每步带耗时 `(X.XXs)`，含 Step 6.5 SQL 解释 |
| 前端耗时展示 | result-card meta 行新增 `⏱️ X.XXs` badge，精度 2 位小数 |
| 中文洞察输出 | 解读和追问 prompt 全部改为中文，降级文案也中文化 |

### 优化

| 项 | 说明 |
|------|------|
| `light_model` 模型 | `deepseek-chat` → `deepseek-v4-flash`，更快更便宜 |
| `total_elapsed_ms` | 新增到 `SQLResult` schema 和 pipeline return dict，前后端统一 |
| 前端 JS 版本号 | `?v=121` → `?v=122`，强制刷新浏览器缓存 |
| Pipeline 日志 | 每步统一格式 `Step N/8 — xxx完成 (X.XXs)` |

### 文件变更

| 文件 | 变更类型 | 说明 |
|------|---------|------|
| `src/nl2sql/admin/routes.py` | MODIFY | LLM 测试 trust_env=False；保存时跳过打码值 |
| `src/nl2sql/llm/langchain_agent.py` | MODIFY | `_build_llm` 全局 trust_env=False |
| `src/nl2sql/api/routes.py` | MODIFY | Pipeline 分步日志 + total_elapsed_ms |
| `src/nl2sql/api/schemas.py` | MODIFY | SQLResult 加 total_elapsed_ms |
| `src/nl2sql/interpreter/prompts.py` | MODIFY | 解读/追问 prompt 全部改为中文 |
| `src/nl2sql/interpreter/insight_analyzer.py` | MODIFY | 0 行降级文案优化 |
| `src/nl2sql/static/js/app.js` | MODIFY | result-card 加耗时 badge；msg-question 修复 |
| `src/nl2sql/static/js/stores/query-store.js` | MODIFY | doQuery replaceMode 校验；followUp 方法 |
| `src/nl2sql/static/index.html` | MODIFY | v-for 传 index；JS 版本号更新 |
| `src/nl2sql/static/css/app.css` | MODIFY | .badge.time 样式 |
| `.env` | MODIFY | LIGHT_MODEL 改为 deepseek-v4-flash |
| `docs/archive/pipeline.md` | NEW | Pipeline 架构文档 |
| `docs/postmortems.md` | NEW | 复盘报告 |
| `docs/versions/v0.6.0.md` | NEW | 本文件 |

### 版本号更新

| 文件 | 旧 | 新 |
|------|-----|------|
| `pyproject.toml` | 0.5.0 | 0.6.0 |
| `src/nl2sql/__init__.py` | 0.5.0 | 0.6.0 |
| `src/nl2sql/main.py` (FastAPI + CLI) | 0.5.0 | 0.6.0 |
| `src/nl2sql/api/routes.py` | 0.5.0 | 0.6.0 |
| `Makefile` | 0.5.0 | 0.6.0 |
| `src/nl2sql/static/js/app.js` | v0.5.0 | v0.6.0 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.7.0.md -->

## v0.7.0 — 2026-06-27

### 概述

大规模体验 + 性能 + 稳定性增强版本。覆盖 14 项优化，新增收藏夹、洞察模板、洞察反馈、配置热更新等完整功能。

### 性能优化

| # | 优化项 | 说明 | 效果 |
|---|--------|------|------|
| 1 | 解读+追问并行 | `asyncio.gather` 同时执行 | 解读+追问 ~1.5s → ~0.9s |
| 2 | LLM 实例复用 | `interpreter/__init__` 单例懒加载 | 消除每次 new ChatOpenAI + httpx 开销 |
| 3 | embedding 预热重试 | 最多 3 次指数退避 (2s/4s/8s) | 首次查询不因 warmup 失败卡顿 |
| 4 | SSE 真流式 | `asyncio.Queue` 实时推送替代收集后回放 | 用户早 1-2s 看到进度 |

### 新增功能

| 功能 | 说明 |
|------|------|
| 🧠 洞察模板 | 4 套内置模板（通用/财务/运营/简洁）+ 自定义 CRUD，控制栏选择 |
| ⭐ 收藏夹 | 完整收藏系统：保存/搜索/分组/改名/一键执行，三条链路统一 |
| 👍👎 洞察反馈 | 洞察卡片右下角评价，数据持久化可复盘 |
| 🔧 配置热更新 | LLM 相关配置实时生效，无需重启 |
| 💡 SQL 编辑高亮 | ✏️ 编辑 SQL 从 textarea → CodeMirror 编辑模式 |

### 体验优化

| 项 | 说明 |
|------|------|
| 错误提示中文化 | 30+ 种常见 MySQL/PG/SQLite/LLM 错误翻译为中文 |
| 解读失败前端可见 | 降级文案替代空白 tab |
| 移动端适配 | 480px / 768px / 1024px 三级响应式断点 |
| 收藏 tab UI | 卡片式布局，搜索/分组/改名/右键操作 |
| 前端耗时展示 | `⏱️ X.XXs` badge |

### 稳定性

| 项 | 说明 |
|------|------|
| ChromaDB 降级 | Schema/Few-shot/缓存失败 → 全量 DDL 兜底，不中断 |
| macOS 代理修复 | httpx `trust_env=False` 全局绕过失效系统代理 |
| API Key 打码保护 | `PUT /config` 检测 `***` 跳过写入 |

### Bug 修复

| # | 问题 | 修复 |
|---|------|------|
| 1 | 消息编辑覆盖失效 | index 传递 + replaceIdx 校验 |
| 2 | LLM 测试连接失败 | macOS 代理 + max_tokens + async invoke |
| 3 | API Key 被覆盖 | PUT /config 跳过打码值 |
| 4 | 模板弹窗打开空白 | watch → mounted，确保 async load 完成 |
| 5 | `startsWith('builtin_')` 语法错误 | 改用 `indexOf` 避免转义 |
| 6 | 收藏三条链路不同步 | 统一到 toggleFav 唯一出口 |
| 7 | 分组不持久化 | 分组独立存储到 favorites.json |
| 8 | 侧栏收起遮盖 leftnav | width:0 替代 margin-left |
| 9 | Pipeline 日志缺步骤耗时 | Step 1/8 ~ 8/8 统一格式 |
| 10 | `total_elapsed_ms` 非 SSE 路径缺失 | 加回 pipeline return dict |

### 文件变更

| 文件 | 类型 | 说明 |
|------|------|------|
| `src/nl2sql/interpreter/__init__.py` | MODIFY | 单例 LLM + reset |
| `src/nl2sql/interpreter/prompts.py` | NEW | 洞察+追问 Prompt 模板 |
| `src/nl2sql/interpreter/insight_analyzer.py` | NEW | 结果洞察分析器 |
| `src/nl2sql/interpreter/followup_generator.py` | NEW | 推荐追问生成器 |
| `src/nl2sql/interpreter/template_store.py` | NEW | 洞察模板存储 |
| `src/nl2sql/utils/error_i18n.py` | NEW | 错误中文化 |
| `src/nl2sql/utils/insight_feedback.py` | NEW | 洞察反馈存储 |
| `src/nl2sql/utils/favorites_store.py` | NEW | 收藏夹存储 |
| `src/nl2sql/llm/base.py` | MODIFY | `interpret_results` 抽象方法 |
| `src/nl2sql/llm/langchain_agent.py` | MODIFY | 实现 interpret_results + trust_env |
| `src/nl2sql/api/routes.py` | MODIFY | Pipeline 日志/降级/热更新/反馈/收藏 API |
| `src/nl2sql/api/schemas.py` | MODIFY | 新增多个字段 |
| `src/nl2sql/admin/routes.py` | MODIFY | LLM 测试修复 + 热更新 |
| `src/nl2sql/conversation/store.py` | MODIFY | Turn 增强 |
| `src/nl2sql/prompt/store.py` | MODIFY | 4 套内置 Prompt 模板 |
| `src/nl2sql/main.py` | MODIFY | embedding warmup 重试 |
| `src/nl2sql/static/js/app.js` | MODIFY | 大量 UI 增强 |
| `src/nl2sql/static/js/stores/query-store.js` | MODIFY | 收藏/反馈/搜索状态 |
| `src/nl2sql/static/js/stores/app-store.js` | MODIFY | insightTplOpen |
| `src/nl2sql/static/css/app.css` | MODIFY | 收藏卡片/移动端/分组标签样式 |
| `src/nl2sql/static/index.html` | MODIFY | 组件挂载/版本号 |

### 版本号更新

| 文件 | 旧 | 新 |
|------|-----|------|
| `pyproject.toml` | 0.6.0 | 0.7.0 |
| `src/nl2sql/__init__.py` | 0.6.0 | 0.7.0 |
| `src/nl2sql/main.py` | 0.6.0 | 0.7.0 |
| `src/nl2sql/api/routes.py` | 0.6.0 | 0.7.0 |
| `Makefile` | 0.6.0 | 0.7.0 |
| `src/nl2sql/static/js/app.js` | v0.6.0 | v0.7.0 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.8.0.md -->

## v0.8.0 — 2026-06-27

### 概述

语义层大版本。新增业务术语、业务指标、表关联的完整管理体系，LLM 生成 SQL 前自动注入语义上下文，准确率大幅提升。

### 新增功能

| 功能 | 说明 |
|------|------|
| 🏷️ 语义层配置 | 独立管理面板，状态栏 🏷️ 按钮打开 |
| 📝 业务术语 | 定义"高价值客户""大促期间"等业务黑话，SQL 片段自动注入 Prompt |
| 📊 业务指标 | 定义"毛利率""销售额"等指标，精确表达式 + 默认表/过滤 |
| 🔗 表关联 | 定义表间 JOIN 关系，支持自动发现外键 |
| 📁 分组管理 | 术语/指标按文件夹归类，新建/删除分组，顺序固定不跳动 |
| 🔍 自动发现 | 一键读取数据库外键自动填充关联 |
| 🪄 AI 润色 | 定义/SQL 字段内置 AI 优化按钮，静默调用轻量模型润色 |
| Step 0 语义解析 | Pipeline 前置语义检索，匹配术语/指标/关联注入 LLM Prompt |

### Pipeline 变更

```
v0.7.0: Schema → Few-shot → Cache → ... → LLM 生成 → ...
v0.8.0: ⭐ 语义解析 → Schema → Few-shot → Cache → ... → LLM 生成 → ...
              │
              └─ 匹配术语/指标 → 注入 Prompt："高价值客户 = user_id IN
                 (SELECT user_id FROM orders GROUP BY user_id HAVING SUM(amount) > 10000)"
```

### 问题记录

| # | 问题 | 根因 | 解决方案 |
|---|------|------|----------|
| 1 | 保存术语/指标后不显示 | `data` 是 Vue 保留字，与 `this.$data` 冲突 | 改名 `sdata` |
| 2 | 再次打开面板数据丢失 | `v-if` 组件创建时 `watch` 不触发（prop 已是 `true`） | 加 `mounted() { this.load() }` |
| 3 | 新增按钮不显示表单 | `v-if` 条件 `!folderItems.length` 当分组已有条目时隐藏 | 改为 `showForm` 状态显式控制 |
| 4 | 新建分组位置跳动 | `folders` computed 按字母排序 | 保持存储顺序 + 前端追加 |
| 5 | 空分组不持久化 | 分组从条目推导，无条目则消失 | 独立存储 `term_folders` / `metric_folders` |
| 6 | 保存时 500 错误 | 前端把全部字段（术语+指标+关联）一起 POST | API 加白名单过滤 |
| 7 | `🪄` 按钮报 `_aiBusy not defined` | 下划线前缀变量在 Vue 模板中有限制 | 改名 `aiBusy` |
| 8 | `startsWith('builtin_')` 模板语法错误 | 单引号未转义打断外层 JS 字符串 | 改用 `indexOf` 或 `\'` 转义 |
| 9 | 分组按钮滚动不可见 | 按钮在列表底部，多分组时被挤出视口 | 移到列表上方固定位置 |
| 10 | 表关联使用不直观 | 需手动填写 | 加自动发现外键 + 说明文案 |

### 文件变更

| 文件 | 类型 | 说明 |
|------|------|------|
| `src/nl2sql/semantic/__init__.py` | NEW | 语义层包入口 |
| `src/nl2sql/semantic/store.py` | NEW | 术语/指标/关联/分组存储 |
| `src/nl2sql/semantic/resolver.py` | NEW | 语义解析器 |
| `src/nl2sql/api/routes.py` | MODIFY | Step 0 + 语义 CRUD + 自动发现 + 文本润色 |
| `src/nl2sql/static/js/app.js` | MODIFY | semantic-modal 组件 |
| `src/nl2sql/static/js/stores/app-store.js` | MODIFY | semanticOpen 状态 |

### 版本号更新

| 文件 | 旧 | 新 |
|------|-----|------|
| `pyproject.toml` | 0.7.0 | 0.8.0 |
| `src/nl2sql/__init__.py` | 0.7.0 | 0.8.0 |
| `src/nl2sql/main.py` | 0.7.0 | 0.8.0 |
| `src/nl2sql/api/routes.py` | 0.7.0 | 0.8.0 |
| `Makefile` | 0.7.0 | 0.8.0 |
| `src/nl2sql/static/js/app.js` | v0.7.0 | v0.8.0 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.9.0.md -->

## v0.9.0 — 2026-06-28

### 概述

业务看板大版本。新增 KPI 看板系统，支持将查询结果图表固定到看板、拖拽排序、实时刷新。

### 新增功能

| 功能 | 说明 |
|------|------|
| 📈 业务看板 | 独立页面 `/board`，卡片式 ECharts 图表布局，支持多看板切换 |
| 📌 固定到看板 | 工作台结果页 SQL 按钮栏新增 📌，一键将图表卡片固定到看板 |
| ↕️ 拖拽排序 | 卡片拖放排序，位置自动持久化 |
| 🔄 刷新 | 单卡片刷新 + 全部刷新，重新执行 SQL 获取最新数据 |
| 🏷️ 看板管理 | 创建/删除/重命名看板，下拉切换 |
| 📂 分组索引 | 业务术语/指标分组独立持久化，文件夹顺序固定 |

### 问题记录

| # | 问题 | 根因 | 解决方案 |
|---|------|------|----------|
| 1 | 📌 固定卡片后看板为空 | `board_store.add_card` 持有 `threading.Lock` 后又调用 `get_board`（同锁），不可重入锁导致死锁 | `add_card`/`delete_card`/`reorder_cards` 三方法内联查找逻辑，消除嵌套加锁 |
| 2 | SSE 查询无响应 | v0.7.0 真流式 `asyncio.Queue` + `get_nowait()` 空队列抛 `QueueEmpty` 未捕获 | 回退为收集后回放模式 |
| 3 | 服务频繁崩溃 | `reload=True` 代码变动时重启产生幽灵进程，旧进程未释放端口导致新进程 `bind error` | `reload=False` + 启动前 `lsof -ti` 自动杀旧进程 |
| 4 | Embedding 模型加载卡死 | `sentence-transformers` 启动时联网校验 HuggingFace，macOS 失效代理 `127.0.0.1:29290` 导致 SSL 超时重试 5 次 | `embedding/local.py` 加 `os.environ.setdefault("HF_HUB_OFFLINE", "1")` 强制离线 |
| 5 | 系统配置页加载不出 | 同上，服务被 embedding 加载卡住 | 同上 |
| 6 | Makefile `db-init` 语法错误 | 多行 Python 命令缩进用了空格非 TAB | 改为单行分号分隔 |
| 7 | 服务频繁双进程占端口 | uvicorn worker 管理模式下旧进程未被 kill | `main.py` 启动前自动检测并清理端口占用 |
| 8 | 看板图表只占中间小块 | CSS 网格 `minmax(440px,1fr)` 过小 + 卡片无固定高度 | 卡片固定 460px 高，最小 480px 宽，图表容器撑满 |

### Pipeline 变更

```
v0.8.0: ⭐ 语义解析 → Schema → Few-shot → Cache → LLM → 校验 → 执行 → 解读 → 追问 → 记录
v0.9.0: 同上（无变化）
```

v0.9.0 未改动 Pipeline 逻辑，新增功能均为独立模块。

### 文件变更

| 文件 | 类型 | 说明 |
|------|------|------|
| `src/nl2sql/utils/board_store.py` | NEW | 看板存储（Board/BoardCard CRUD） |
| `src/nl2sql/static/board.html` | NEW | 业务看板页面 |
| `src/nl2sql/main.py` | MODIFY | `/board` 路由 + 启动前清端口 + `reload=False` |
| `src/nl2sql/embedding/local.py` | MODIFY | `HF_HUB_OFFLINE=1` 防止联网卡死 |
| `src/nl2sql/api/routes.py` | MODIFY | 看板 CRUD API + 文本润色 API + SSE 回退 |
| `src/nl2sql/static/js/app.js` | MODIFY | result-card 加 📌 + status-bar 加 📈 |
| `src/nl2sql/static/js/stores/query-store.js` | MODIFY | `pinToBoard` 方法 |
| `src/nl2sql/static/js/stores/app-store.js` | MODIFY | `semanticOpen` 状态 |
| `src/nl2sql/semantic/store.py` | MODIFY | 文件夹独立存储 + 死锁修复 |
| `Makefile` | MODIFY | db-init 语法修复 |

### 版本号更新

| 文件 | 旧 | 新 |
|------|-----|------|
| `pyproject.toml` | 0.8.0 | 0.9.0 |
| `src/nl2sql/__init__.py` | 0.8.0 | 0.9.0 |
| `src/nl2sql/main.py` | 0.8.0 | 0.9.0 |
| `src/nl2sql/api/routes.py` | 0.8.0 | 0.9.0 |
| `Makefile` | 0.8.0 | 0.9.0 |
| `src/nl2sql/static/js/app.js` | v0.8.0 | v0.9.0 |
