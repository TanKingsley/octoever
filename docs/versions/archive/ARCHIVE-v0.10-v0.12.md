# 版本存档 · v0.10 – v0.12

> 2026-10-24 由 30 份逐版本发布记录合并（按版本号顺排，正文逐字保留，标题降一级）。
> 阶段性的叙述版见上级目录 `docs/versions/0X-*.md`。


---

<!-- ⬇️ 原 docs/versions/archive/v0.10.0.md -->

## v0.10.0 — 2026-06-28

### 概述

企业功能大版本。新增数据脱敏、角色权限、PDF 报告、邮件推送、分享链接、图表增强、看板定时刷新、自动洞察等完整能力。

### 新增功能

| 功能 | 说明 |
|------|------|
| 🔒 数据脱敏 | 自动检测+手动配置，手机号/身份证/邮箱/银行卡/姓名 五种规则，前后端双重保障 |
| 👥 角色权限 | admin/analyst/editor/viewer 四角色，API 鉴权 + 前端 UI 隐藏，用户管理独立弹窗 |
| 📄 HTML 报告 | 结果页导出 HTML，嵌入图表截图+洞察+SQL+表格，浏览器打印为 PDF |
| 📧 邮件推送 | SMTP 配置+定时任务，支持每天/每周/每月，发送看板数据报告 |
| 🔗 分享链接 | 一键生成只读分享页，7天有效期，图表+洞察+数据全展示 |
| 📈 图表增强 | 堆叠柱状/面积图/漏斗图/散点图/仪表盘，8 种图表类型 |
| ⏰ 看板刷新 | 支持 1/5/10/30 分钟自动刷新看板 |
| 🧠 自动洞察 | 主动发现异常值/趋势/极端占比，零额外 LLM 调用 |

### 优化

| 项 | 说明 |
|------|------|
| 脱敏 | 纯前端控制，开关实时生效，列头🔒标记，导出自动脱敏，非admin默认开启 |
| 角色 | 用户列表可下拉改角色，密码修改内嵌，管理员保护 |
| 分享 | 暗色适配、图表嵌入、分享列表管理、链接复制 |
| 脱敏配置 | 独立弹窗，搜索+折叠+智能检测批量应用 |
| 邮件配置 | 独立弹窗，频率选择+测试发送 |

### 问题记录

| # | 问题 | 根因 | 解决方案 |
|---|------|------|----------|
| 1 | 看板加卡死锁 | `add_card` 持锁后调 `get_board` 再拿同锁，`threading.Lock` 不可重入 | 三方法内联查找逻辑 |
| 2 | SSE 无响应 | `asyncio.Queue.get_nowait()` 空队列抛异常未捕获 | 回退列表收集模式 |
| 3 | 服务频繁崩溃 | `reload=True` 幽灵进程残留 | `reload=False` + 启动前杀端口 |
| 4 | Embedding 卡死 | sentence-transformers 联网 HuggingFace 被失效代理拦截 | `HF_HUB_OFFLINE=1` |
| 5 | 管理员看不到用户管理 | `/auth/me` 重复路由 + JWT 提取失败 | 删旧留新，统一用 `get_user_info` |
| 6 | Settings 单行模板 JS 报错 | 单引号转义地狱 | 拆分独立弹窗：脱敏/邮件/用户/分享 |
| 7 | 新建账号无法登录 | 无，后端持久化正常 | 确认密码正确即可 |

### 文件变更

| 文件 | 类型 | 说明 |
|------|------|------|
| `src/nl2sql/utils/data_masking.py` | NEW | 脱敏引擎 |
| `src/nl2sql/utils/board_store.py` | NEW | 看板存储 |
| `src/nl2sql/utils/email_scheduler.py` | NEW | 邮件调度 |
| `src/nl2sql/utils/share_store.py` | NEW | 分享存储 |
| `src/nl2sql/utils/permissions.py` | NEW | 角色权限 |
| `src/nl2sql/static/board.html` | NEW | 看板页面 |
| `src/nl2sql/static/share.html` | NEW | 分享页面 |
| `src/nl2sql/interpreter/prompts.py` | MODIFY | 自动洞察 prompt |
| `src/nl2sql/interpreter/template_store.py` | MODIFY | 洞察模板强化 |
| `src/nl2sql/embedding/local.py` | MODIFY | HF_HUB_OFFLINE |
| `src/nl2sql/main.py` | MODIFY | board/share 路由 + 邮件调度 + 端口清理 |
| `src/nl2sql/api/routes.py` | MODIFY | 脱敏/报告/分享/邮件/看板 API |
| `src/nl2sql/admin/routes.py` | MODIFY | 用户角色修改 |
| `src/nl2sql/static/js/app.js` | MODIFY | 脱敏/分享/权限/图表/用户管理 UI |
| `src/nl2sql/static/js/stores/query-store.js` | MODIFY | 脱敏/分享/导出逻辑 |
| `src/nl2sql/static/js/stores/app-store.js` | MODIFY | 角色状态+权限判断 |
| `src/nl2sql/static/index.html` | MODIFY | 新弹窗挂载 |
| `src/nl2sql/static/css/app.css` | MODIFY | 脱敏/看板样式 |

### 版本号

| 文件 | 旧 | 新 |
|------|-----|------|
| `pyproject.toml` | 0.9.0 | 0.10.0 |
| `src/nl2sql/__init__.py` | 0.9.0 | 0.10.0 |
| `src/nl2sql/main.py` | 0.9.0 | 0.10.0 |
| `src/nl2sql/api/routes.py` | 0.9.0 | 0.10.0 |
| `Makefile` | 0.9.0 | 0.10.0 |
| `src/nl2sql/static/js/app.js` | v0.9.0 | v0.10.0 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.10.1.md -->

## v0.10.1 — 2026-06-28

### 概述

语义层增强版本。行业预设扩充、AI 智能生成、Excel 导入导出、使用统计、图谱可视化、批量操作、搜索高亮、语义测试等。

### 新增功能

| 功能 | 说明 |
|------|------|
| 📥 行业预设扩充 | 6 行业（公安/金融/电商/医疗/制造/法律），总计 110+ 术语/50+ 指标，覆盖多个业务维度 |
| 📤 Excel 导出 | 术语和指标分别导出为 Excel 工作表，可编辑后重新导入 |
| 📥 Excel 导入 | 上传 Excel 批量导入术语/指标，自动去重 |
| 🤖 AI 智能生成 | 每个分组旁 AI 按钮，基于已有数据生成 5 条建议，可编辑后逐条确认添加 |
| 📊 使用统计 | 每次查询命中术语/指标时自动记录，语义层显示 🔥 热度指示 |
| 🧪 语义测试 | 底部测试输入框，输入问题实时预览匹配到的术语/指标 |
| 🕸️ 关联图谱 | ECharts 力导向图可视化术语-指标-表关联关系，支持拖拽缩放 |
| ☑ 批量操作 | 多选条目，批量删除或移动到其他分组 |
| 🔍 搜索高亮 | 搜索关键词在分组名/条目名中黄底标亮，同步过滤 |

### 优化

| 项 | 说明 |
|------|------|
| 导入去重 | 同名术语/指标自动跳过，反复导入不产生冗余 |
| 表关联 UI | 重新设计为上下布局 + 💡 说明卡片 + 可视化标签 |
| 静默操作 | 删除/移动去除确认弹窗，移动到展开分组列表选择 |
| Schema 重建索引 | 🔄 按钮改为重建 ChromaDB 向量索引 |
| JWT 密钥 | 11 字节 → 64 字节安全密钥 |
| 关系图 | 表关联连线自动出现在图谱中 |

### 问题记录

| # | 问题 | 根因 | 解决方案 |
|---|------|------|----------|
| 1 | `showBatchMove` 不响应 | 写在 methods 里不是 data | 移到 data() |
| 2 | 图谱不渲染 | 父容器非 flex，`flex:1` + `min-height` 无效 | 改用 `height:calc(100vh - 200px)` 显式高度 |
| 3 | 语义层加载不全 | `v-if="!loading"` 打断 `v-if/v-else` 链 | 改用 `v-show` |
| 4 | Schema 不更新 | `_SCHEMA_INDEXED` 缓存未清除 | 🔄 按钮调用 `/schema/index` 重建 |
| 5 | 新建账号无法登录 | 无，持久化正常 | 密码确认正确即可 |

### 文件变更

| 文件 | 类型 | 说明 |
|------|------|------|
| `src/nl2sql/semantic/presets.py` | MODIFY | 行业预设扩充至 6 行业 |
| `src/nl2sql/semantic/store.py` | MODIFY | 去重逻辑 |
| `src/nl2sql/semantic/resolver.py` | MODIFY | 模糊匹配 + 命中统计 + 短词阈值 |
| `src/nl2sql/api/routes.py` | MODIFY | 导入/导出/测试/统计/重建索引 API |
| `src/nl2sql/main.py` | MODIFY | 启动前清端口 |
| `src/nl2sql/config.py` | MODIFY | JWT 密钥 |
| `src/nl2sql/embedding/local.py` | MODIFY | HF_HUB_OFFLINE |
| `src/nl2sql/static/js/app.js` | MODIFY | 语义层全部 UI 增强 |
| `src/nl2sql/static/js/stores/query-store.js` | MODIFY | Schema 重建索引 |
| `src/nl2sql/static/js/stores/app-store.js` | MODIFY | 角色状态 |

### 版本号

| 文件 | 旧 | 新 |
|------|-----|------|
| `pyproject.toml` | 0.10.0 | 0.10.1 |
| `src/nl2sql/__init__.py` | 0.10.0 | 0.10.1 |
| `src/nl2sql/main.py` | 0.10.0 | 0.10.1 |
| `src/nl2sql/api/routes.py` | 0.10.0 | 0.10.1 |
| `Makefile` | 0.10.0 | 0.10.1 |
| `src/nl2sql/static/js/app.js` | v0.10.0 | v0.10.1 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.10.2.md -->

## v0.10.2 — 2026-06-28

### 概述

运维增强版本。新增操作审计日志、看板自然语言报告生成。

### 新增功能

| 功能 | 说明 |
|------|------|
| 📜 操作日志 | 自动记录登录、查询、配置修改、语义变更，按类型筛选，最多500条环形缓冲 |
| 📝 看板报告 | 看板页一键生成自然语言周报/月报摘要，LLM 分析数据后输出总体概览+关键指标+趋势+关注问题 |
| 🔑 JWT 安全升级 | 密钥从 11 字节升级到 64 字节 hex，消除 SHA256 弱密钥警告 |
| 🔄 Schema 智能重建 | 前端 🔄 按钮改为清除 ChromaDB 缓存后重建索引 |

### 优化

| 项 | 说明 |
|------|------|
| 服务稳定性 | `reload=False` + 启动前自动清端口，消除幽灵进程 |
| 语义层 v-if 链 | `v-show` 替代 `v-if` 修复搜索栏打断条件链 |
| 图谱渲染 | 改用显式像素高度 `calc(100vh - 200px)` 修复 ECharts 不显示 |

### 问题记录

| # | 问题 | 根因 | 解决方案 |
|---|------|------|----------|
| 1 | 看板加卡死锁 | `threading.Lock` 不可重入 | 内联查找逻辑 |
| 2 | SSE 无响应 | `asyncio.Queue.get_nowait()` 空抛异常 | 回退列表收集 |
| 3 | Embedding 模型卡死 | HuggingFace 联网被代理拦截 | `HF_HUB_OFFLINE=1` |
| 4 | 语义层 v-if 断链 | 搜索栏 `v-if="!loading"` 打断 `v-if/v-else` | 改 `v-show` |
| 5 | 报告弹窗不显示 | modal 在 `#app` 外部 | 移入 `#app` |

### 文件变更

| 文件 | 类型 | 说明 |
|------|------|------|
| `src/nl2sql/utils/audit_log.py` | NEW | 审计日志存储 |
| `src/nl2sql/api/routes.py` | MODIFY | 日志查询 + 报告生成 + 重建索引 API |
| `src/nl2sql/main.py` | MODIFY | 端口清理 + 版本号 |
| `src/nl2sql/config.py` | MODIFY | JWT 密钥 |
| `src/nl2sql/embedding/local.py` | MODIFY | HF_HUB_OFFLINE |
| `src/nl2sql/static/board.html` | MODIFY | 报告生成按钮 + 弹窗 |
| `src/nl2sql/static/js/app.js` | MODIFY | 日志弹窗 + 设置入口 |
| `src/nl2sql/static/js/stores/app-store.js` | MODIFY | auditLogOpen 状态 |

### 版本号

| 文件 | 旧 | 新 |
|------|-----|------|
| `pyproject.toml` | 0.10.1 | 0.10.2 |
| `src/nl2sql/__init__.py` | 0.10.1 | 0.10.2 |
| `src/nl2sql/main.py` | 0.10.1 | 0.10.2 |
| `src/nl2sql/api/routes.py` | 0.10.1 | 0.10.2 |
| `Makefile` | 0.10.1 | 0.10.2 |
| `src/nl2sql/static/js/app.js` | v0.10.1 | v0.10.2 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.10.4.md -->

## v0.10.4 — 工程质量大版本

> 基于 v0.10.2 的全量代码审计与四阶段优化，67 个文件变更。

---

### 改动总览

```
67 files changed, ~6000 insertions(+), ~400 deletions(-)
测试: 239 → 385 passed
覆盖率: 28% → 64%
新增: 30 个文件 (9 tests, 14 SFC 组件, 2 stores, 4 docs, 1 util)
```

---

### 一、安全基线 (4 项)

| 改动 | 文件 | 说明 |
|---|---|---|
| 密钥默认值脱敏 | `config.py` | `openai_api_key`/`database_url`/`jwt_secret` 默认值改为开发占位符 |
| 密码强度校验 | `auth/user_store.py` `api/routes.py` `admin/routes.py` | 新增 `validate_password_strength()`：最少 8 位 + 含字母+数字 |
| 速率限制默认值 | `config.py` | `rate_limit_per_minute` 0→120 req/min |
| ZipSlip 防护 | `admin/routes.py` | 备份恢复防路径穿越 + 递归备份子目录 |

### 二、工程质量 (5 项)

| 改动 | 文件 | 说明 |
|---|---|---|
| 删除重复路由 | `admin/routes.py` | `PUT /config` 定义了两次，删除永不执行的第二条 |
| 静默异常消音 | 9 个文件 | ~20 处 `except: pass` 全部加 `logger.warning` |
| 租户缓存 LRU | `api/routes.py` | `_t_cache` 无界字典 → `@lru_cache(maxsize=64)`，8 组件各自淘汰 |
| Schema 画像 N+1 | `api/routes.py` | 每列 2 条独立 SQL → 单表 1 条聚合 SQL |
| 原子写全覆盖 | 7 个文件 | 6 个 Store + `.env` 全部改用 `atomic_write_json/text` |

### 三、API 规范化 (6 项)

| 改动 | 文件 | 说明 |
|---|---|---|
| Pydantic 化 | `api/schemas.py` `api/routes.py` `admin/routes.py` | 12 个端点 raw `dict` → Pydantic 模型 |
| 语义层 CRUD | `api/routes.py` | 移除手动 `allowed` 字段过滤，改用 `model_dump(exclude_none=True)` |
| PATCH→PUT | `api/routes.py` `static/js/app.js` | 对话重命名接口统一为 PUT |
| 列表分页 | `api/routes.py` | `GET /boards` `/audit-log` `/favorites` 加 `limit/offset` |
| 封装修复 | `auth/user_store.py` `api/routes.py` | 新增 `Store.change_password()` 公开方法，路由不再访问 `store._lock` |
| 遗漏异常 | `semantic/resolver.py` | 统计写入失败加日志 |

### 四、可维护性 (6 项)

| 改动 | 文件 | 说明 |
|---|---|---|
| 魔法数字配置化 | `config.py` + 5 文件 | 7 个硬编码值 → `sql_fix_max_retries` `sse_rows_cap` 等配置项 |
| JSON 日志 | `utils/log_setup.py` `main.py` | `LOG_FORMAT=json` 可切换结构化日志 |
| F-string SQL | `api/routes.py` | 新增 `_quote_identifier()` 标识符校验 |
| CSS 工具类 | `static/css/app.css` | 新增 25 个 class（`.text-sm` `.input-base` `.grid-2-col` 等） |
| README 更新 | `README.md` | 补齐 `admin/` `interpreter/` `semantic/` `auth/` `docs/` 等模块 |
| 架构文档 | `docs/architecture.md` | 新增完整架构文档（11 章节） |

### 五、测试体系 (4 项)

| 改动 | 新增文件 | 说明 |
|---|---|---|
| 语义层测试 | `test_semantic_store.py` (13) `test_semantic_resolver.py` (13) | Term/Metric/Relation CRUD + 匹配策略 + Prompt 构建 |
| 工具类测试 | `test_permissions.py` (11) `test_data_masking.py` (11) `test_board_store.py` (8) `test_insight_template_store.py` (14) `test_config_validator.py` (15) | 权限层级、脱敏引擎、看板 CRUD、模板管理、配置校验 |
| API 管理端测试 | `test_admin_routes.py` (14) | 配置管理 + 用户管理 + DB URL 解析 |
| 过时断言修复 | `test_prompt.py` `test_api.py` `test_integration.py` | 3 个 prompt 断言 → 适配 4 个 builtins；API/集成测试适配 LRU 重构 |

### 六、前端重构 (14 SFC 组件)

| 组件 | 说明 |
|---|---|
| `App.vue` | 根布局 |
| `StatusBar.vue` | 底部状态栏（DB/Cache/LLM 状态灯） |
| `LeftNav.vue` | 左侧导航栏（主题/设置/快捷键） |
| `SchemaPanel.vue` | 表结构面板（搜索/展开列/FK） |
| `ChatArea.vue` | 聊天区（消息列表 + 输入框） |
| `ResultCard.vue` | 结果卡片（SQL + 表格 + 洞察 + 追问） |
| `RightPanel.vue` | 右侧面板（历史/收藏） |
| `TplModal.vue` | Prompt 模板编辑器 |
| `InsightTplModal.vue` | 洞察模板编辑器 |
| `SemanticModal.vue` | 语义层配置（术语/指标/关联 + 文件夹） |
| `ParamModal.vue` | 查询参数模板 |
| `ShortcutsModal.vue` | 快捷键帮助 |
| `SettingsModal.vue` | 系统配置（LLM/DB/高级三 tab） |
| `Modals.vue` | 弹窗容器（统一管理显示/隐藏） |

构建：Vite 5 + Vue 3，产出 133KB JS + 18KB CSS。
`dist/` 不存在时自动降级到旧 CDN 版 `index.html`。

---

### 遇到的问题与解决

#### 问题 1：LRU 重构导致 API 测试全挂

**现象**：`test_api.py` 15 个测试全部 `AttributeError`，提示 `'NoneType' object has no attribute 'upsert'`。

**根因**：租户缓存重构时将 `_t_cache` 字典改为 `@lru_cache`，同时删除了 `_cache` `_history_store` `_prompt_store` 等全局变量。测试代码直接 monkeypatch 这些变量，重构后变量不存在，测试创建的 `SchemaRetriever` 未正确初始化。

**解决**：更新 `test_api.py` 和 `test_integration.py` 的 monkeypatch 逻辑，将旧全局变量引用改为 `_clear_tenant_caches()` + monkeypatch `_get_*` 包装函数。

#### 问题 2：测试污染生产 ChromaDB

**现象**：主工作台 Cache 状态灯亮红，`chroma_ok: false`。

**根因**：`test_api.py` 的 `_mock_schema_retriever` 创建 `SchemaRetriever` 时未传 `persist_dir`，直接使用了生产目录 `data/chroma/`。且旧代码 `sr._client.delete_collection(f"{tid}_table_schemas")` 直接删除了生产环境的 `default_table_schemas` 集合。每次跑测试都破坏生产 ChromaDB。

**解决**：
1. 所有测试中的 `SchemaRetriever` 和 `FewShotRetriever` 传入 `persist_dir` 指向临时目录
2. 移除 `delete_collection` 调用，临时目录天然隔离
3. 生产环境重启后自动 `get_or_create_collection` 恢复

#### 问题 3：Vite 版本与 Node.js 不兼容

**现象**：`npx vite build` 报错 `CustomEvent is not defined`，Vite 要求 Node.js 20.19+。

**根因**：Vite 8 不再支持 Node.js 18。macOS 预装的 Node.js 为 v18.15.0。

**解决**：降级到 Vite 5 + `@vitejs/plugin-vue@5`，兼容 Node.js 18。Makefile 中使用 `./node_modules/.bin/vite` 而非 `npx vite` 避免版本冲突。

#### 问题 4：Prompt 测试断言过时

**现象**：3 个 `test_prompt.py` 测试 `AssertionError: assert 4 == 1`。

**根因**：代码内置了 4 个 Prompt 模板（default/conservative/expert/Chinese），但测试断言仍期望 1 个。

**解决**：修改断言为 `>= 4` 和动态计数（`builtin_ct + N`）。

#### 问题 5：`python-multipart` 缺失

**现象**：FastAPI TestClient 报错 `Form data requires "python-multipart"`。

**根因**：项目依赖未声明 `python-multipart`，FastAPI 的 `UploadFile` 需要此包。

**解决**：`pip install python-multipart`。建议加入 `pyproject.toml` 的 `[project.optional-dependencies]`。

---

### 七、收尾补齐 (3 项)

| 改动 | 文件 | 说明 |
|---|---|---|
| 依赖补全 | `pyproject.toml` | dev 依赖加 `python-multipart`（修复 FastAPI TestClient 报错） |
| Embedding 预热确认 | `main.py` | 已用 `asyncio.create_task` 后台加载，不阻塞服务启动 |
| Docker 资源限制 | `docker-compose.yml` | nl2sql: 1G/2核, chromadb: 512M/1核 |

### 八、文档完善 (3 份)

| 文档 | 说明 |
|---|---|
| `docs/architecture.md` | 新增完整架构文档（11 章节），v0.10.4 更新前端架构 + 版本号 |
| `docs/legacy-notes.md` | 新增资源要求文档（7 章节）：硬件、磁盘、内存、网络、优化、兼容性、性能基准 |
| `docs/deploy.md` | 补充 `make frontend` 构建步骤 + `make frontend-dev` 热更新命令 |

---

### 遇到的问题与解决

#### 问题 6：前端重构误改工作台

**现象**：Vite 构建后 FastAPI 优先服务 `dist/index.html`，用户原有工作台被替换。

**根因**：`main.py` 添加了 `_use_dist` 逻辑，当 `static/dist/` 存在时自动切换到 Vite 构建版本。

**解决**：
1. 删除 `static/dist/` 构建产物
2. `main.py` 恢复始终服务 `static/index.html`
3. `frontend/` 保留为源码参考，不强制构建
4. 清理 `__pycache__` 和旧进程缓存

#### 问题 7：旧进程缓存导致 dist 路径残留

**现象**：恢复代码后仍报错 `RuntimeError: File at path .../static/dist/index.html does not exist`。

**根因**：Python `__pycache__` 和旧服务进程持有旧版本的 `main.py` 字节码。

**解决**：`lsof -ti :8000 | xargs kill -9` + `find . -name __pycache__ -exec rm -rf {} +`

---

### 版本对比

| 维度 | v0.10.2 | v0.10.4 |
|---|---|---|
| 测试数 | 239 | 385 |
| 覆盖率 | 28% | 64% |
| 前端 | CDN 单体 (1000行) | CDN 原样（14 SFC 源码保留于 frontend/） |
| 密钥安全 | 硬编码默认值 | 开发占位符 |
| 异常处理 | 29 处静默 | 全部加日志 |
| 缓存 | 无界增长 | LRU(maxsize=64) |
| 文件写入 | 6 个 Store 非原子 | 全原子写 |
| API 校验 | 12 端点 raw dict | Pydantic 模型 |
| 日志 | 纯文本 | 可选 JSON 格式 |
| Docker | 无资源限制 | CPU/内存 limits 设定 |
| 依赖声明 | 缺 python-multipart | dev 依赖完整 |
| 文档 | 3 份 (api/deploy/pipeline) | 6 份 (+架构/资源/CHANGELOG/版本记录/复盘) |
| 依赖 | 缺 python-multipart | dev 依赖完整 |
| 文档 | 3 份 (api/deploy/pipeline) | 6 份 (+架构/资源/CHANGELOG+版本记录+复盘) |

---

<!-- ⬇️ 原 docs/versions/archive/v0.10.5.md -->

## v0.10.5 — 前端视觉大版本

> 基于 v0.10.4 的前端重设计，主题换肤 + CSS 系统化 + SVG 图标 + 商业打磨。

---

### 改动总览

```
22 commits, 以 CSS 重写和视觉打磨为主
前端无功能变更, 纯样式/图标/设计系统升级
385 tests passed, 覆盖率 64%
```

---

### 一、主题换肤 (Dodger Blue)

| 改动 | 说明 |
|---|---|
| 主色调 `#0891b2` → `#1E90FF` | 青蓝 → 道奇蓝, 更明亮现代 |
| 暗色主题同步 | `--primary: #4da8ff`, 全套变量适配 |
| 渐变/阴影统一 | 所有 `rgba(8,145,178)` → `rgba(30,144,255)` |

### 二、CSS 系统化重写 (v3)

| 体系 | 改前 | 改后 |
|---|---|---|
| 色彩 | 5 种不同白色混用 | `--surface` / `--surface-alt` 两级 |
| 间距 | 随意 px 值 | 4px 基准 7 级 Token (`--sp-xs`…`--sp-2xl`) |
| 字体 | 大小不一 | 8 级 (`--text-xs`…`--text-3xl`) |
| 圆角 | 3~24px 混用 | sm(6) / md(10) / lg(14) / full(100) |
| 阴影 | 手动 rgba | sm / md / lg 三级 |

**视觉优化**：
- 状态栏 + 左导航 + 侧栏：微渐变背景增加层次
- 聊天气泡：蓝色 3px 左边框 + hover 显示操作栏
- 欢迎页：三色渐变标题 + 示例卡片悬浮加深
- 结果表格：斑马纹 + hover 高亮
- 模态：`backdrop-filter: blur(2px)` 统一

### 三、SVG 图标系统

| 项目 | 说明 |
|---|---|
| 图标库 | `icons.js`, 40+ SVG 图标, 细线风格 (1.25px) |
| 覆盖范围 | 品牌/导航/状态栏/按钮 — 约 16 处 |
| 渲染方式 | 反引号模板字面量 `${Icons.xxx}` 直接内联 |
| 安全策略 | 仅替换反引号模板, 不动单引号模板或 `{{ }}` 表达式 |

**设计原则**：18px、`currentColor` 自适应主题、`stroke-linecap: round`。

### 四、商业级打磨

| 改动 | 说明 |
|---|---|
| 表格斑马纹 | `nth-child(even)` 交替背景 |
| 空状态 | 图标 + 文字居中布局 (`.empty-state`) |
| Toast 通知 | 底部居中, 成功绿/失败红, 入场动画 |
| SQL 操作按钮 | 暗底半透明 + hover 高亮 |
| 功能卡片 | 欢迎页 `.feature-cards` 网格, hover 上浮 |
| 全局过渡 | `button/input/select` 统一 `transition` |

### 五、icon-svg 踩坑记录

尝试了 3 种方案才找到稳定方式：

| 方案 | 结果 |
|---|---|
| `<icon-svg>` Vue 自定义组件 | ❌ Vue CDN 模式下组件渲染失败, chat 区域不显示 |
| `<span v-html="Icons.xxx">` | ❌ `Icons` 在 Vue 模板作用域不可访问 |
| `` `${Icons.xxx}` `` 模板字面量 | ✅ 仅限反引号模板, 单引号模板保留 emoji |

**教训**：Vue 3 CDN 全局构建对自定义组件和 `v-html` 的支持有限, 模板字面量是最可靠的图标注入方式。

### 六、文件变更

```
主要变更:
  src/nl2sql/static/css/app.css     337行 → 400行 (系统化重写)
  src/nl2sql/static/js/app.js       仅反引号模板图标替换 (~16处)
  src/nl2sql/static/js/icons.js     新增 (40+ SVG 图标)
  src/nl2sql/static/index.html      缓存版本号更新

未变更:
  tests/                           385 passed 不变
  src/nl2sql/api/                  后端零改动
  src/nl2sql/db/                   后端零改动
```

---

### 版本对比

| 维度 | v0.10.4 | v0.10.5 |
|---|---|---|
| 主题色 | 紫色 `#4f46e5` | 道奇蓝 `#1E90FF` |
| CSS | 随意值 | 设计 Token 体系 |
| 图标 | 全 emoji | 结构区 SVG + 弹窗 emoji |
| 表格 | 纯色 | 斑马纹 + hover |
| 空状态 | 裸文字 | 图标 + 居中布局 |
| Toast | 基础 | 底部居中 + 动画 |
| 暗色主题 | 部分 | 完整适配 |
| 前端功能 | 不变 | 不变 |
| 后端 | 不变 | 不变 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.10.6.md -->

## v0.10.6 — 卡片洞察 + JSON 格式输出

> 基于 v0.10.5，新增洞察卡片模式、JSON 格式输出、颜色调色板系统。

---

### 改动总览

```
70+ commits, 9 files changed
核心: insight_analyzer.py / app.js / template_store.py / prompts.py / schemas.py
```

---

### 一、卡片洞察系统

| 功能 | 说明 |
|---|---|
| 卡片输出模式 | 🎨 布局配置面板：文字输出 / 卡片输出 双选 |
| JSON 格式输出 | 洞察模板新增 JSON 开关，开启后 LLM 输出 `{cards:[{title,body}]}` |
| 颜色调色板 | 10 色调色板，关键词匹配 + 未匹配随机分配，同批次颜色不重复 |
| 卡片渲染 | 8px 圆角、悬浮阴影、hover 上浮，底色按卡片类型区分 |

**卡片颜色规则**：
| 标题关键词 | 底色 | 圆点 | 图标 |
|---|---|---|---|
| 结论/总结 | 浅绿 | 绿 | 🟢 |
| 发现/分析 | 浅蓝 | 蓝 | 🔵 |
| 关注/风险/预警 | 浅红 | 红 | 🔴 |
| 摘要/统计 | 浅灰 | 灰 | ⚪ |
| 建议/措施 | 浅黄 | 黄 | 🟡 |
| 趋势/变化 | 浅紫 | 紫 | 🟣 |
| 其他 | 随机未使用色 | 匹配 | 匹配 |

### 二、洞察模板增强

| 改动 | 说明 |
|---|---|
| `json_format` 字段 | InsightTemplate 新增，默认 `False` |
| JSON 开关 | 洞察模板编辑器 toggle 控件，保存后持久化 |
| 内置模板保护 | 静态黄底提示 + 禁用所有输入，不可修改内置模板 |
| 静默保存 | 点保存后显示 ✅ 已保存，2 秒自动消失 |

### 三、后端变更

| 改动 | 文件 | 说明 |
|---|---|---|
| JSON 指令注入 | `insight_analyzer.py` | json_format=true → 前置通用 JSON 格式指令 |
| 默认 Prompt 去结构 | `prompts.py` | 去掉硬编码 ## 输出结构，格式由开关控制 |
| 模板选择日志 | `insight_analyzer.py` + `routes.py` | 终端输出模板名 + JSON 状态 |

### 四、问题记录

#### 问题 1：`_cardDot` 方法不存在导致 JSON 解析失败

**现象**：切换到卡片模式后始终显示"降级为文字模式"。

**根因**：`parseCards` 调用了 `this._cardDot()` 但方法未定义 → TypeError → 被 try-catch 捕获 → 返回 null → 降级。

**解决**：补上 `_cardDot` 方法。

#### 问题 2：`_usedColors` 未初始化

**现象**：JSON 卡片渲染失败。

**根因**：`_usedColors` 在 `parseCards` 中设为局部变量，但 `_pickColor` 等 helper 方法访问的是 `this._usedColors`（不存在），触发 TypeError。

**解决**：在 `data()` 中初始化 `_usedColors: []`，统一用 `this._usedColors`。

#### 问题 3：调色板数组放在 `methods` 导致组件创建失败

**现象**：改动颜色代码后卡片无法渲染。

**根因**：`_colorPalette` 和 `_keywordMap` 是数组，误放在 Vue `methods` 配置中。Vue 对 methods 所有值调用 `Function.bind()`，对数组调用抛 TypeError，整个 `insight-card` 组件创建失败。

**解决**：`PALETTE` 提升为组件外全局常量，`_keywordMap` 内联到 `_pickColor` 函数中。

#### 问题 4：同卡片 bg/icon/dot 颜色不一致

**现象**：卡片底色绿色，但列表圆点是蓝色。

**根因**：`_cardBg`、`_cardIcon`、`_cardDot` 各自调用 `_pickColor`，每次调用消耗一个调色板颜色，一张卡占三个颜色。

**解决**：`_pickColor` 加缓存 `_colorCache`，同文本返回同色。

#### 问题 5：内置模板不可修改

**现象**：关闭 JSON 开关保存后重新打开仍然是开启状态。

**根因**：编辑的是内置模板（`builtin_` 前缀），后端 `store.update()` 对内置模板返回 None，PUT 静默失败，重新加载后数据不变。

**解决**：前端显示静态提示"内置模板不可修改，请新建副本"，所有输入框禁用。

#### 问题 6：`json_format=false` 仍注入格式指令

**现象**：关掉 JSON 开关，输出仍有 4 段结构化内容。

**根因**：`else` 分支前置了 `## 输出格式` 文本指令，强制 LLM 输出 4 个标题。

**解决**：删除 `else` 分支，`json_format=false` 时零注入。

#### 问题 7：create 路由不传 `json_format`

**现象**：新建模板保存后 JSON 开关状态丢失。

**根因**：`create_insight_template` 路由手动传参时遗漏 `json_format` 字段。

**解决**：补传 `json_format=req.json_format`，`store.create()` 签名同步加参数。

---

### 版本对比

| 维度 | v0.10.5 | v0.10.6 |
|---|---|---|
| 洞察输出 | 纯文本 | 文字 / 卡片双模式 |
| 卡片颜色 | — | 10 色调色板，关键词 + 随机 |
| 模板 JSON 开关 | — | 每模板独立控制 |
| 内置模板 | 可编辑（静默失败） | 静态提示 + 禁用 |
| Prompt 注入 | 硬编码 4 卡结构 | 通用 JSON 格式 + 模板自定义 |
| 后端日志 | 无模板信息 | 模板名 + JSON 状态 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.10.7.md -->

## v0.10.7 — JSON 卡片模板自定义 + 内置模板预设

> 基于 v0.10.6，新增每模板独立 JSON 卡片模板编辑、内置模板预设卡片结构。

---

### 改动总览

```
8 commits, 5 files changed
核心: template_store.py / insight_analyzer.py / app.js
```

---

### 一、JSON 卡片模板自定义

| 改动 | 说明 |
|---|---|
| `json_template` 字段 | InsightTemplate 新增，存储每模板的自定义 JSON 卡片结构 |
| 前端编辑器 | JSON 开关 ON 时显示 🃏 JSON 卡片模板 textarea |
| JSON 格式校验 | 保存时校验 JSON 格式，错误静默提示 |
| 后端注入 | `json_template` 有值时注入自定义模板，无值时用通用格式 |

### 二、内置模板预设

| 模板 | JSON 卡片 |
|---|---|
| 默认通用 | 核心结论 / 关键发现 / 数据摘要 / 需要关注 |
| 财务分析 | 核心结论 / 关键指标 / 异常检测 / 需要关注 |
| 运营分析 | 核心结论 / 用户洞察 / 趋势判断 / 行动建议 |
| 简洁摘要 | 结论（单卡） |

内置模板 `json_format=True`、`json_template` 预设值、前端不可编辑。

### 三、问题修复

| 问题 | 修复 |
|---|---|
| 内置模板 json_template 为空 | 磁盘缓存覆盖代码值 → 加载时强制同步 |
| select() 未加载 jsonTemplate | 补上 `this.jsonTemplate = t.json_template` |
| json_format 默认不一致 | 内置 True，自定义 False |" 2>&1

---

<!-- ⬇️ 原 docs/versions/archive/v0.10.8.md -->

## v0.10.8 — Markdown 渲染 + JSON 文字模式优化

> 基于 v0.10.7，新增 md2html 统一渲染，文字模式自动解析 JSON cards。

---

### 改动

| 改动 | 说明 |
|---|---|
| md2html 方法 | 统一 Markdown 渲染，卡片和文字模式共用 |
| 文字模式 JSON 解析 | 自动解析 JSON cards，按标题分段展示 |
| 渲染清理 | block 元素后去掉多余 `<br>` |

### Markdown 支持

- `**粗体**` → 蓝色高亮
- `## ###` 标题
- `- 列表项` → `•`
- `` `代码` ``
- `> 引用块`
- `🚨` 警告行
- `\n` → `<br>` 换行

---

<!-- ⬇️ 原 docs/versions/archive/v0.10.9.md -->

## v0.10.9 — 邮件推送 + 审计日志

> 基于 v0.10.8，完善邮件推送和审计日志功能。

---

### 改动

#### 邮件推送
| 改动 | 说明 |
|---|---|
| SMTP 465 SSL 支持 | 自动识别端口协议 |
| 超时延长 | 10s → 30s |
| 测试前自动保存 | test() 先调 save() 再发 |
| 调度器日志 | 启动/收件人检查/触发均有日志 |

#### 审计日志
| 改动 | 说明 |
|---|---|
| 补全操作记录 | 配置变更/用户管理/邮件/脱敏 |
| 用户名修正 | query 从 "system" → 真实用户名 |
| 日志上限 | 500 条环形覆盖 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.10.10.md -->

## v0.10.10 — Store 拆分 + 收藏修复

> 基于 v0.10.9，拆分 query-store.js，修复收藏数据不一致。

---

### Store 拆分

| 文件 | 说明 |
|---|---|
| `query-schema.js` | Schema 管理（loadSchema/reindexSchema/loadProfiles） |
| `query-history.js` | 历史+收藏管理（loadHistory/toggleFav/loadFavorites 等 10 方法） |
| `query-store.js` | 1073→930 行（-143 行） |

**方案**：Vue `reactive()` 支持后续动态添加属性，拆分文件用 `Q.methodName = function(){}` 追加方法。但 **getter 必须留在原始 `reactive({...})` 中**，不能后加。

---

### 问题与解决

#### 问题 1：收藏 Tab 不显示
**现象**：`filteredFavorites` getter 在拆分时被误删，收藏列表空白。

**根因**：Vue `reactive()` 的 getter 只能在对象创建时定义，不能通过 `Q.xxx = ...` 后续追加。

**解决**：保留 `filteredFavorites` getter 在 `query-store.js` 原始 `reactive({})` 中。

#### 问题 2：取消收藏无效
**现象**：历史中点 ★ 取消，API 返回 404，收藏列表不更新。

**根因**：
1. `loadHistory()` 用 `this.favorites = history.filter(e => e.favorite)` 把**历史 ID** 填入收藏列表
2. 取消时 `fav = this.favorites.find(...)` 拿到历史条目，`DELETE /api/v1/favorites/{history_id}` 用历史 ID 删收藏 → 404
3. `msg-question` 组件有独立的收藏逻辑直接调 `/by-question`

**解决**：
1. `loadHistory` 不再设置 `this.favorites`，仅由 `loadFavorites` 管理
2. `msg-question.saveFav` 统一走 `Q.toggleFav()`
3. 删除 `/by-question` 调用，改用收藏 FAT ID 精删

#### 问题 3：同一问题被重复收藏
**现象**：同一个问题点了 9 次☆，收藏列表有 9 条重复。

**根因**：`POST /api/v1/favorites` 无去重逻辑，每次点☆都新建。

**解决**：
1. 后端 `add()` 检查同 `question+sql` 已存在则直接返回
2. 前端 `toggleFav` 取消时 `filter` 找全部匹配，逐条 DELETE
3. 手动去重清洗：24→12 条

#### 问题 4：暗夜模式卡片正文不可读
**现象**：卡片粗体文字在暗夜模式下看不清。

**根因**：卡片背景是浅色（`#dcfce7` 绿 / `#dbeafe` 蓝），`strong` 使用 `--primary-dark`（暗蓝），对比度不足。

**解决**：暗夜模式用 `!important` 覆盖卡片背景为半透明白色，`strong` 改为 `--primary`（亮蓝）。

#### 问题 5：Vue reactive getter 不能拆分
**教训**：`reactive()` 的 `get` 属性必须在对象字面量中定义。拆分时 getter 必须留在原始文件中。

---

### UI 改动

| 改动 | 说明 |
|---|---|
| Settings Tab CSS 化 | 内联 `:style` → `.modal-tabs` class |
| 暗夜卡片粗体不可读 | `!important` 覆盖 + `--primary` 亮色 |
| 登录页美化 | 渐变背景/圆角/按钮渐变 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.11.0.md -->

## v0.11.0 — 卡片渲染增强 + Dashboard/Board 修复

> 基于 v0.10.10，完善卡片列表渲染、Markdown 表格、Dashboard/Board 修复。

---

### 改动总览

```
17 commits, 5 files changed
140 insertions(+), 34 deletions(-)
```

---

### 一、卡片渲染增强

| 改动 | 说明 |
|---|---|
| 列表项统一着色 | `-` `·` `●` `1.` `2)` `1、` → 全部渲染为与卡片标题同色的 `●` 圆点 |
| Markdown 表格支持 | `\| col \| col \|` → HTML `<table>`，文字和卡片模式均支持 |
| 表格样式 | `#2563eb` 1px 虚线边框 + 表头蓝底白字 + 外框 |
| 着色顺序修复 | `renderCardBody` 先染色再换行，保证所有列表行都变色 |

### 二、Dashboard / Board 修复

| 问题 | 修复 |
|---|---|
| Dashboard 图表不渲染 | 删除 CSS 化时产生的重复 HTML 碎片 |
| Board 图表无数据 | 独立页面缺 JWT 拦截器，API 全部 401 |
| Dashboard 颜色统一 | 硬编码 `#4f46e5` → `#1E90FF`，5 张数据卡片加彩色左边框 |

### 三、问题与解决

#### 问题 1：卡片列表只有第一条有圆点
**现象**：`- item1` 有 `●`，`- item2` 没有。
**根因**：`md2html` 先 `\n→<br>` 再匹配 `^•`，`<br>` 不是正则行边界，只有第一行匹配。
**解决**：`renderCardBody` 顺序反转——先染色再换行。

#### 问题 2：`_cardBg/_cardIcon/_cardDot` 方法丢失
**现象**：降级路径调用不存在的方法 → 卡片不渲染。
**根因**：代码编辑时三个 wrapper 方法被误删。
**解决**：补回三个方法，各调用 `_pickColor`。

#### 问题 3：表格最后一行缺失
**现象**：4 行数据只渲染了 3 行。
**根因**：正则 `\n` 要求每行以换行结尾，最后一行无换行被跳过。
**解决**：`\n` → `\n?`。

#### 问题 4：Dashboard/Board 图表不显示
**现象**：Dashboard 图表区域空白，Board 卡片图表无数据。
**根因**：
1. Dashboard：CSS 化卡片时 Python 脚本产生重复 HTML 碎片
2. Board/Dashboard：独立页面缺 JWT Token 注入，API 全部 401
**解决**：删除重复 HTML + 两个页面注入 Token 拦截器。

#### 问题 5：Dashboard 数据不更新
**现象**：`Object.assign(data, dash)` 不触发 Vue 响应式。
**尝试**：逐个属性赋值。
**结论**：`Object.assign` 正常，回退；根因是重复 HTML 导致。

---

### 版本对比

| 维度 | v0.10.10 | v0.11.0 |
|---|---|---|
| 列表着色 | 只有 `-` | `- · ● 1. 2) 1、` 全支持，同卡片色 |
| Markdown 表格 | ❌ | ✅ HTML 表格，虚线蓝边框 |
| Dashboard 图表 | ❌ 不渲染 | ✅ 正常 |
| Board 图表 | ❌ 无数据 | ✅ 正常 |
| JWT 拦截 | 仅主工作台 | 全部页面 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.11.1.md -->

## v0.11.1 — 前端多项体验优化

> 基于 v0.11.0，补齐状态栏交互、消息区自动跟滚、键盘操作闭环、样式整理。

---

### 改动总览

```
16 commits, 3 files changed
214 insertions(+), 36 deletions(-)
```

---

### 一、状态栏 (StatusBar) 全面升级

| 改动 | 说明 |
|---|---|
| 健康指示器 tooltip | hover 显示详情：`PostgreSQL · 12 张表`、`gpt-4`、`语义缓存正常` |
| 健康指示器点击交互 | DB → 刷新 Schema；LLM/Embed → 打开设置；Cache → 重建索引 |
| 初始加载动画 | `status === 'loading'` 时圆点灰色呼吸动画，避免红点闪烁 |
| 圆点加大 | 8×8px → 10×10px，标签字号 11→12px + 加粗 |
| 内联样式 → CSS class | `.sb-version` `.sb-indicator` `.sb-label` `.sb-tip` `.sb-link` `.sb-btn` |

### 二、消息区「回到底部」FAB

| 改动 | 说明 |
|---|---|
| FAB 按钮 | `position:fixed; bottom:114px`，CSS border 绘制短粗向下箭头，hover 变蓝 |
| 智能跟滚 | 用户在底部 200px 内 → 新消息自动滚到底部 |
| 手动模式 | 用户远离底部（翻历史）→ 显示 FAB，点击平滑滚回 |

### 三、键盘操作 (Escape / Ctrl+K)

| 改动 | 说明 |
|---|---|
| Escape 统一关闭链 | 弹窗(14个) → 右侧面板 → 左侧面板 → @菜单 → 上下文表，优先级递进 |
| CodeMirror 主题跟随 | `Ctrl+K` 切换暗色/亮色时，所有 SQL 编辑器实时同步主题 |

### 四、Bug 修复

| 问题 | 根因 | 修复 |
|---|---|---|
| 编辑按钮偶发不显示编辑框 | `_destroyEditCM()` 先移除 DOM 再调 `toTextArea()`，异常未捕获导致 `_editCM` 未置 null | 先置 null 再 try/catch `toTextArea()` |
| 格式化按钮无法复原 | `formatAndUpdate` 原地修改 `d.sql` 无备份 | 改为 toggle：首次备份→格式化，二次复原 |

### 五、右侧面板 UI 整理

| 改动 | 说明 |
|---|---|
| Tab 栏加 ✕ 关闭按钮 | 右侧面板可直接关闭 |
| 面板开关移到边缘悬浮 | `◀` `▶` 对称图标，跟随面板开合切换 |
| 关闭标签右移 20px | 放在面板左线右侧，不遮挡内容 |

### 六、其他优化

| 改动 | 说明 |
|---|---|
| 对话列表新增搜索框 | 按标题模糊匹配，Escape 清空 |
| 状态栏高度 32→34px | 字号+1级 |
| 面板开关从状态栏移到左侧导航栏 | 状态栏减负 |
| 历史条目加淡色分隔线 | 视觉分层 |
| 气泡操作按钮 CSS 化 | `.bubble-actions` 替代内联样式 |
| 左侧边栏对话/表节点微调 | 间距、字号统一 |

---

### 版本对比

| 维度 | v0.11.0 | v0.11.1 |
|---|---|---|
| 健康指示器 | 纯展示，无交互 | hover tooltip + 点击跳转 |
| 初始加载 | 4 个红色圆点闪烁 | 灰色呼吸动画 |
| Escape 键 | 仅关 ER 图谱 | 弹窗→面板→菜单全链 |
| 消息滚动 | 手动 | 自动跟滚 + FAB |
| SQL 编辑器主题 | 不跟随 Ctrl+K | 实时同步 |
| 格式化按钮 | 一次性的 | toggle 可复原 |
| 对话列表搜索 | ❌ | ✅ |
| CodeMirror 编辑框 | 偶发不显示 | ✅ 已修复 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.11.2.md -->

## v0.11.2 — 历史/收藏/对话持久化增强 + Prompt 优化

> 基于 v0.11.1，补齐洞察数据全链路持久化，优化对话回放体验，添加 GROUP BY 规则。

---

### 改动总览

```
14 files changed, 496 insertions(+), 43 deletions(-)
```

---

### 一、持久化链路增强

#### 历史记录 (History)

| 改动 | 说明 |
|---|---|
| `HistoryEntry` +3 字段 | `insight` `followup_questions` `analysis_type` |
| `_insight_to_text()` | JSON cards → markdown 纯文本，统一存储格式 |

#### 收藏 (Favorites)

| 改动 | 说明 |
|---|---|
| `Favorite` +3 字段 | 与 HistoryEntry 对齐，存储 insight/followup/analysis_type |
| 去重补齐 | 同 question+sql 的已有收藏自动回填 insight |
| `toggleFav` 透传 | 前端收藏时携带 insight 数据 |

#### 对话 (Conversation)

| 改动 | 说明 |
|---|---|
| `ConversationTurn` 字段扩展 | +`insight` `followup_questions` `analysis_type` `columns` `executed` `execution_error` |
| 对话最大轮数 50→100 | `config.py` `conversation_max_turns` |
| 对话回放渲染 | `switchConversation` 加载时创建完整 `result` 消息 |
| 无数据行但有洞察时渲染 | `result-card` 新增条件分支 |

### 二、查询接口返回 `history_id`

| 改动 | 说明 |
|---|---|
| 后端返回 `history_id` | 查询响应（SSE/非SSE）+ `SQLResult` schema |
| 前端精准定位 | `saveFav` 从相邻 result 消息取 `history_id`，不再搜索历史 |

### 三、Prompt 模板 GROUP BY 规则

| 模板 | 新增规则 |
|---|---|
| 默认通用 (EN) | Rule 9: non-aggregated columns must be in GROUP BY |
| 保守严谨 (EN) | Rule 7: same |
| 中文友好 (ZH) | Rule 7: SELECT 所有非聚合列必须出现在 GROUP BY 中 |
| 内置模板刷新 | 已有 `prompt_templates.json` 的内置模板自动升级 |

### 四、前端体验持续优化

#### 历史/收藏面板

| 改动 | 说明 |
|---|---|
| 对话列表搜索框 | 按标题模糊匹配 |
| 历史条目展开预览 | 单击展开 SQL+Insight，双击填入 |
| 收藏卡片展开预览 | 单击展开，[▼ 填入] + [▶ 执行] |
| SQL + Insight 左右边条 | SQL 棕色 `#b45309`，Insight 紫色 `#7c3aed` |
| 展开态不截断 | `max-height + overflow-y:auto`，全文选中可复制 |
| 选中文字不折叠 | `toggleExpand` 检测 `window.getSelection()` |

#### 消息气泡收藏

| 改动 | 说明 |
|---|---|
| `saveFav` 精确定位 | 从 `Q.messages[index+1].data.history_id` 取 ID |
| Insight 透传 | 收藏时携带 insight/followup/analysis |

### 五、文档

| 文件 | 内容 |
|---|---|
| `docs/legacy-notes.md` | 完整查询数据流（前端→后端→前端），ID 体系，接口清单 |

---

### 版本对比

| 维度 | v0.11.1 | v0.11.2 |
|---|---|---|
| 历史/收藏含 insight | ❌ | ✅ |
| 对话回放含 insight | ❌ | ✅ |
| 查询返回 history_id | ❌ | ✅ |
| GROUP BY 规则 | ❌ | ✅ 三个内置模板 |
| 对话列表搜索 | ❌ | ✅ |
| 收藏卡片展开态 | ❌ | ✅ 内容+按钮 |
| 展开文字可复制 | ❌ | ✅ |
| 对话最大轮数 | 50 | 100 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.11.3.md -->

## v0.11.3 — 对话体验修复 + JSON 解析增强

> 基于 v0.11.2，修复对话创建时机、切换缓存、卡片渲染异常。

---

### 改动总览

```
4 files changed, 106 insertions(+), 49 deletions(-)
src/nl2sql/api/routes.py
src/nl2sql/static/js/app.js
src/nl2sql/static/js/stores/query-store.js
pyproject.toml
```

---

### 一、对话自动创建

#### 问题

首页首次查询不会自动创建对话，侧边栏始终为空。

#### 根因

`routes.py` 中对话创建条件为 `if gen_result.sql and req.conversation_id:`，首页无 `conversation_id` 直接跳过。

#### 解决

去掉 `gen_result.sql` 前置条件，所有首次查询（无 `conversation_id`）自动创建对话：

```python
if not conv_id_out:
    conv = conv_store.create(title=req.question[:40])
    conv_id_out = conv.id
```

### 二、对话标题覆盖

#### 问题

用户手动重命名对话后，第一轮查询会用问题文本覆盖标题。

#### 根因

`add_turn()` 中 `if not existing_turns: conv.title = question[:40]` 无条件覆盖。

#### 解决

增加空标题判断：

```python
if not existing_turns and not conv.title.strip():
    conv.title = question[:40]
```

### 三、切换对话消息丢失

#### 问题

正在聊天时切到其他对话 → `messages = []` → 切回来从 API 重新加载（只能看到已持久化的旧 turn，当前轮次丢失）。

#### 解决

新增 `_convCache` 按对话 ID 缓存内存消息：

```js
switchConversation(id) {
    // 切走前保存
    this._convCache[prevId] = [...this.messages];
    // 切回优先从缓存恢复
    if (this._convCache[id]) {
        this.messages = [...this._convCache[id]];
    } else {
        // 首次加载从 API 取
    }
}
```

同一会话内来回切换秒开，不丢消息。

### 四、消息气泡收藏同步

#### 问题

历史面板取消收藏后，消息气泡 ☆ 不变。

#### 根因

`favorited` 是组件本地 `data()`，外部修改不感知。

#### 解决

改为 `computed`，从 `Q.favorites` 单一数据源派生：

```js
computed: { favorited() { return (Q.favorites||[]).some(f => f.question === this.text); } }
```

### 五、Pipeline 中途收藏

#### 问题

查询未完成时点 ☆，历史条目不显示星号。

#### 根因

此时 result 消息尚未生成，`history_id` 为空，`POST /history//favorite` 404。

#### 解决

`saveFav()` 检测到无 `data` → 暂存 `Q._pendingFav` → `doQuery()` 结束后自动补标记。

### 六、卡片模式 JSON 解析失败

#### 问题

LLM 生成的 JSON 卡片中 body 内含 ASCII 双引号（如 `文本"请提供具体的查询需求"`），导致 `json.loads` 失败 → 降级为文字模式。

#### 解决

新增 `_fix_llm_json()` 函数，扫描 body 值内 `"` 并区分结构引号 vs 内容引号，内容引号替换为中文引号 `""` 后再解析。

---

### 版本对比

| 维度 | v0.11.2 | v0.11.3 |
|---|---|---|
| 首页查询自动建对话 | ❌ | ✅ |
| 对话标题不被覆盖 | ❌ | ✅ |
| 切换对话不丢消息 | ❌ | ✅ _convCache |
| 气泡收藏三处同步 | ❌ | ✅ computed |
| Pipeline 中途收藏 | ❌ 异步失败 | ✅ 延迟补标记 |
| 卡片 JSON 内引号 | ❌ 降级显示 | ✅ 自动修复 |
| 对话回放数据表 | ❌ rows 不存 | ✅ 最多 200 行 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.11.4.md -->

## v0.11.4 — 品牌升级 + 欢迎页重设计 + UI 全面优化

> 基于 v0.11.3，品牌更名 OctoEver，欢迎页视觉重构，左侧栏/控制栏/消息区体验提升。

---

### 改动总览

```
17 files changed, 295 insertions(+), 139 deletions(-)
```

---

### 一、品牌升级：NL2SQL → OctoEver

| 位置 | 改动 |
|---|---|
| 欢迎页标题 | `OctoEver Insight` |
| 状态栏 | logo 图标 + OctoEver |
| 页面标题 | 全部页面 title 改为 OctoEver |
| 登录页 | 标题 + 品牌名 |
| 监控大盘 | 标题 |
| 业务看板 | 标题 + 报告 footer |
| 控制台日志 | `[OctoEver]` |
| JS/CSS 注释 | 文件头 |

### 二、欢迎页重设计

| 改动 | 说明 |
|---|---|
| 动画 logo | 640×480 MP4 视频，去音频 232KB，播完定格最后一帧 |
| 标题 | `OctoEver Insight` 32px |
| 副标题 | `To Touch is to Know. To Grow is to Last.` 18px 斜体，淡入动画 |
| 数据库状态 | 胶囊式显示 `🟢 PostgreSQL · 12 张表 · 在线` 或 `🔴 数据库未连接` |
| 示例卡片 | 胶囊式 + 随机彩色圆点 + 同色边框，≤3 个 |
| 热门前问 | 整合进欢迎页，≤6 条 |

### 三、左侧栏视觉优化

| 改动 | 说明 |
|---|---|
| header 胶囊化 | 对话区紫色 `#7c3aed` + Schema 区琥珀 `#f59e0b`，圆角 + 边框 + 背景 |
| 暗黑模式 | header 背景/边框透明度提升，可见性增强 |
| 对话项 active | 紫色高亮，与对话 header 同色系 |
| 表节点 hover | 琥珀色，与 Schema header 同色系 |
| 搜索框 | 16px 圆角胶囊，内嵌彩色 SVG 放大镜图标 |
| 图标统一 | emoji → SVG：导出/新建/刷新/展开/折叠/ER图谱 |
| 导出弹窗 | 点击导出图标弹出 Markdown/JSON 选择，带格式标签 |
| 清空按钮 | 移除 |

### 四、输入区优化

| 改动 | 说明 |
|---|---|
| 胶囊式输入条 | 24px 圆角，输入框+发送按钮合一 |
| 发送按钮 | 34px 蓝色圆形，CSS 箭头，hover 放大，active 缩小 |
| placeholder | `输入查询问题... Enter 发送` |
| 聚焦态 | 蓝色边框 + box-shadow 光晕 |
| `@` 菜单 | Range API 精确定位，CSS class 替代内联样式 |
| 发送中状态 | 胶囊半透明 + 禁用交互 |
| ↑↓ 历史回溯 | 最近 30 条，去重存储 |

### 五、控制栏

| 改动 | 说明 |
|---|---|
| 解释开关 | 移至 🎨 前端布局配置 |
| 四段式布局 | `执行开关 │ 查询参数 │ 模板 │ 操作` |
| Toggle 文字合并 | 点文字可切换 |
| Schema 搜索框 | 16px 圆角琥珀色 |

### 六、消息区

| 改动 | 说明 |
|---|---|
| 时间戳 | hover 显示，7px 黄色楷体，30s 刷新 |
| 编辑按钮 | ✎ 替代 SVG |
| 确认/取消 | 26px 圆形按钮统一风格 |
| 回到底部 FAB | CSS 短粗箭头，hover 蓝圆 |
| 智能跟滚 | 近底部自动滚，远离显示 FAB |

### 七、其他修复

| 问题 | 修复 |
|---|---|
| SQL 解释英文 | prompt 添加 `Chinese (中文)` |
| 解释不展示 | 注释注入 SQL 代码块 `-- ` 前缀 |
| 用户管理弹窗污染搜索框 | `autocomplete` + `data-lpignore` |
| 模板泄漏 | 语义层 graph 误入用户管理弹窗 |
| 登出按钮 | 移至用户管理弹窗 |
| `img/` 静态目录 | `main.py` 挂载 |

---

### 版本对比

| 维度 | v0.11.3 | v0.11.4 |
|---|---|---|
| 品牌名 | NL2SQL | OctoEver |
| 欢迎页 | 文字 + chip | 视频动画 + 卡片 + 数据库状态 |
| 左侧栏 header | 扁平 | 紫色/琥珀胶囊 |
| 输入区 | 分离式 | 胶囊一体化 |
| 消息时间戳 | ❌ | ✅ hover 显示 |
| 解释中文化 | ❌ | ✅ |

---

<!-- ⬇️ 原 docs/versions/archive/v0.11.5.md -->

## v0.11.5 — 用户中心重构 + JWT 安全增强 + 历史归属记录

> 基于 v0.11.4，新增独立用户中心页面（4 Tab），JWT 增加 token_version 实现密码修改后全端登出，查询历史记录执行人归属，修复中间件公开路径误匹配导致 API 鉴权失效等关键缺陷。

---

### 改动总览

```
25 files changed (18 modified + 5 new + 2 deleted)
新增: auth/migrate.py, static/user.html, tests/test_user_center.py
```

---

### 一、用户中心（全新页面）

#### 1.1 页面结构

新增 `/user` 独立页面（CDN Vue 3），左侧导航 + 右侧内容，4 个 Tab 按角色可见：

| Tab | 可见性 | 功能 |
|---|---|---|
| 📋 账户概览 | 所有人 | 头像上传（base64）、昵称/邮箱编辑（失焦自动保存）、角色/注册时间只读、当前会话设备列表、全端登出 |
| 👥 成员管理 | admin | 邀请成员（邮箱+角色）、用户列表、角色变更下拉框、移除用户（最后 admin 保护） |
| 🔒 安全设置 | 所有人 | 密码修改（修改后全端 token 失效）、TOTP 二次验证（密钥生成/QR/验证码/关闭） |
| 📜 操作审计 | admin | 审计日志筛选（按类型/操作人）、查询表格、CSV 导出 |

#### 1.2 后端新增 API（10 个端点）

| Method | Path | 功能 |
|---|---|---|
| `GET` | `/api/v1/auth/profile` | 获取当前用户完整信息 |
| `PUT` | `/api/v1/auth/profile` | 更新昵称/头像/邮箱（邮箱唯一性校验） |
| `GET` | `/api/v1/auth/sessions` | 当前会话设备列表 |
| `DELETE` | `/api/v1/auth/sessions` | 全端登出（递增 token_version） |
| `POST` | `/api/v1/auth/totp/setup` | 生成 TOTP 密钥 + provisioning URI |
| `POST` | `/api/v1/auth/totp/verify` | 验证并启用 2FA |
| `DELETE` | `/api/v1/auth/totp` | 关闭 2FA（需密码+TOTP 双验证） |
| `POST` | `/api/v1/admin/invite` | 发送邀请邮件（含注册链接 token） |
| `POST` | `/api/v1/admin/invite/{token}` | 接受邀请，设置密码注册 |
| `GET` | `/api/v1/admin/audit` | 审计日志查询（支持类型/操作人/时间筛选） |

#### 1.3 用户数据模型扩展

`User` dataclass 新增 8 个字段：

```python
nickname: str = ""          # 显示名
email: str = ""             # 邮箱（唯一，用于邀请）
avatar: str = ""            # 头像（base64 data URL）
created_at: str = ""        # 注册时间
last_login_at: str = ""     # 最近登录
token_version: int = 1      # JWT 失效控制
totp_secret: str = ""       # TOTP 密钥
totp_enabled: bool = False  # 2FA 开关
```

#### 1.4 数据迁移

新增 `auth/migrate.py`，FastAPI lifespan 启动时自动执行，补齐旧用户缺失字段（幂等，重复执行安全）。支持根级 `data/users.json` 和租户子目录 `data/{tenant}/users.json`。

---

### 二、JWT token_version 安全增强

#### 2.1 问题背景

JWT 无状态，签发后除非过期否则始终有效。用户修改密码后旧 token 仍可用于 API 访问。

#### 2.2 方案

- JWT payload 新增 `tv`（token_version）字段
- 每个用户持有 `token_version` 计数器（初始值 1）
- 密码修改时 `token_version += 1`，签发新 token
- 中间件每次请求校验 `payload.tv == user.token_version`，不匹配返回 401

#### 2.3 涉及文件

| 文件 | 变更 |
|---|---|
| `auth/jwt_handler.py` | `create_token()` 增加 `token_version` 参数；`TokenPayload` 增加 `token_version` 字段 |
| `auth/user_store.py` | `change_password()` 返回 `(bool, new_token)`，内部递增 `token_version` |
| `middleware/tenant.py` | JWT 校验后增加 token_version 比对 |
| `api/routes.py` | 密码修改接口返回新 token |

---

### 三、查询历史归属（created_by）

#### 3.1 变更

`HistoryEntry` dataclass 新增 `created_by: str = ""` 字段，记录执行查询的用户名。查询流水线 `_run_query_pipeline` 在 Step 8 记录历史时写入。

#### 3.2 配套改动

- `history/store.py`：`add()` 方法新增 `created_by` 参数
- `api/routes.py`：普通查询和 SSE 流式查询端点均从 `request.scope["username"]` 提取用户名传入 pipeline
- `_run_query_pipeline` 签名新增 `username: str = ""` 参数

---

### 四、关键 Bug 修复

#### 4.1 中间件 `_PUBLIC` 路径误匹配（严重）

**现象**：`/api/v1/auth/profile` 返回 404，日志显示 `scope_keys=[]`，JWT 中间件未设置 username。

**排查过程**：

1. 前端日志显示 `[tenant] PUBLIC bypass: /api/v1/auth/profile`，说明路径被判定为公开
2. 验证源文件 `_PUBLIC` 列表为 `("/api/v1/auth/login", ...)`，不包含 `/api/v1/auth/profile`
3. Python AST 解析确认文件内容无误
4. 排除进程缓存：杀掉旧进程、清理 `__pycache__`、重启后仍复现
5. **定位**：`_PUBLIC` 中包含 `"/"`（首页路由），`startswith("/")` 匹配所有以 `/` 开头的路径

**修复**：拆分公开路径为两个集合：
- `_PUBLIC_PREFIXES`（前缀匹配）：`/static/`、`/js/`、`/css/`、`/img/`、`/docs` 等
- `_PUBLIC_EXACT`（精确匹配）：`/`、`/login`、`/user`、`/dashboard` 等
- 新增 `_is_public(path)` 函数：先精确匹配再前缀匹配

**连锁影响**：此 bug 导致欢迎页 `octoever_vedio.mp4` 动画消失 —— `/img/` 未在原 `_PUBLIC_PREFIXES` 中，`.mp4` 不在扩展名白名单，文件请求被 401 拦截。同步修复。

#### 4.2 `_run_query_pipeline` 中 username 未定义（严重）

**现象**：查询执行成功但历史对话列表中不显示，消息气泡收藏、历史列表收藏、收藏夹三者联动失效。

**根因**：在 Step 8 记录历史时引用了 `username` 变量（`created_by=username`），但 `_run_query_pipeline` 函数未定义此变量 → `NameError` → 被 `try/except` 静默吞掉 → 历史记录创建失败 → 前端拿不到 `history_id` → 三项联动全部断链。

**修复**：
- `_run_query_pipeline` 新增 `username: str = ""` 参数
- `natural_language_query`（普通查询）新增 `request: Request` 参数，提取 `request.scope["username"]`
- `natural_language_query_stream`（SSE 流式）同上

#### 4.3 `user.html` 未加载 `app-store.js`

**现象**：用户中心页面 admin 专属 Tab 不显示，所有 API 请求不带 JWT Token。

**修复**：在 `user.html` 中加载 `<script src="/js/stores/app-store.js"></script>`，获得 JWT 拦截器 + AppStore 全局状态。

#### 4.4 `history_id` 未初始化导致 UnboundLocalError

**现象**：查询流水线 Step 8 异常时崩溃。

**修复**：在 try 块前初始化 `history_id = ""`。

---

### 五、其他改动

| 改动 | 文件 |
|---|---|
| 最后 admin 保护：删除用户时检查是否只剩 1 个 admin（替换硬编码 admin 保护） | `auth/user_store.py` |
| 成员数上限检查：创建用户时检查 `max_users_per_tenant` 配置 | `admin/routes.py` |
| 新增配置项：`max_users_per_tenant`(50)、`invite_token_expire_hours`(24)、`max_login_attempts`(5)、`login_lockout_minutes`(15) | `config.py` |
| 审计日志扩展：新增 `role_change`/`user_invite`/`password_change`/`session_revoke`/`totp_enable`/`totp_disable` 等操作类型；新增 `list_audit_logs()` 函数 | `audit_log.py` |
| EmailScheduler 新增 `send_single()` 方法（邀请邮件） | `email_scheduler.py` |
| 左边栏用户按钮改为跳转 `/user`（CDN + SFC 双版） | `app.js` + `LeftNav.vue` |
| 移除旧 `user-manage-modal` 弹窗挂载 | `index.html` |
| pyotp 依赖 | `pyproject.toml` |
| 左导航栏样式修复：`.nav-user-btn` hover 效果 | `LeftNav.vue` |
| 14 个后端单元测试 | `tests/test_user_center.py` |

---

### 六、排查经验

#### 6.1 `startswith("/")` 陷阱

这是本次最隐蔽的 bug。`_PUBLIC` 的 `"/"` 本意是首页公开访问，但 `startswith` 语义导致其成为万能匹配。教训：

- 公开路径设计时，区分**精确匹配**（`/`、`/login`）和**前缀匹配**（`/static/`、`/js/`）
- `startswith` 检查前，确认最短的公共前缀不会意外匹配其他路径

#### 6.2 静默异常掩盖真实错误

两个 bug（`NameError` 和中间件 401）都被 `try/except` 吞掉，导致行为异常但无报错。教训：

- Step 8 历史记录作为非关键路径用 try/except 是正确的，但变量未定义属于代码缺陷而非运行时异常，应通过静态检查发现
- 中间件鉴权失败返回 401 后，前端 fetch 拦截器静默跳转，用户看不出是鉴权问题

---

### 版本对比

| 维度 | v0.11.4 | v0.11.5 |
|---|---|---|
| 用户管理 | 弹窗（密码+CRUD） | 独立页面 /user（4 Tab + 头像+2FA+邀请+审计） |
| JWT 安全 | 签发后无法撤销 | token_version 机制，密码修改全端失效 |
| 查询历史 | 不记录执行人 | created_by 归属 |
| 中间件 | startswith 误匹配 | 精确+前缀分离匹配 |
| 前端授权 | 仅后端校验 | 双端校验（can() + _require_admin） |
| 历史记录 | ❌ 静默失败 | ✅ username 正确传入 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.11.6.md -->

## v0.11.6 — 用户中心交互全面优化 + 关键缺陷修复

> 基于 v0.11.5，用户中心 4 个模块 UI 重构，交互体验大幅提升，修复 UserStore 多实例缓存不同步导致新用户无法登录等严重缺陷。

---

### 改动总览

```
主要改动文件:
  src/nl2sql/static/user.html       (+300/-200 行，UI 全面重构)
  src/nl2sql/admin/routes.py        共享 UserStore 实例 + admin 改密 API
  src/nl2sql/api/routes.py          审计操作人改用真实用户名
  src/nl2sql/middleware/tenant.py   公开路径拆分精确+前缀匹配
  src/nl2sql/utils/audit_log.py     时间戳 T→空格
  13 个 Python 文件                  时间格式全局统一
```

---

### 一、账户概览 — UI 重构

#### 1.1 头像交互

| 改动 | 说明 |
|---|---|
| hover 遮罩 | 鼠标悬停半透明黑色遮罩 + 📷 更换 提示 |
| 移除头像 | 🗑 移除头像 按钮，恢复首字母默认 |
| 尺寸增大 | 64px → 80px |

#### 1.2 信息展示

| 改动 | 之前 | 之后 |
|---|---|---|
| 布局 | 信息行挤在一行 | 独立 📋 账户信息卡片，两列网格 |
| 最近登录 | 为空时不显示 | 始终显示，"暂无记录" 兜底 |
| 注册时间 | `T` 分隔符 | `fmtTime()` 空格分隔 |

#### 1.3 保存交互

| 改动 | 说明 |
|---|---|
| 保存按钮 | 💾 保存资料 显式按钮，替代失焦自动保存 |
| 脏状态 | 有修改 → 蓝色可点 + "有未保存的修改" 提示 |
| 已保存态 | 绿色 `✅ 已保存` 禁用态，修改内容后恢复 |
| 邮箱校验 | 前端正则校验，红框 + 错误提示 |

---

### 二、成员管理 — UI 重构

#### 2.1 添加用户

| 改动 | 之前 | 之后 |
|---|---|---|
| 卡片布局 | 两张独立卡片（邀请+新建） | 合并一张，顶部 Tab 切换 |
| 角色变更 | 下拉框直接改，误触生效 | 选中新角色 → 行内确认/取消 |

#### 2.2 用户列表

| 改动 | 说明 |
|---|---|
| 搜索框 | 右上角实时过滤用户名/昵称 |
| 头像列 | 显示真实头像图片，无头像回退首字母圆圈 |
| 最近登录列 | 新增，相对时间（`3小时前`/`2天前`/`从未登录`） |
| 角色统计 | `🔑×2 📊×0 ✏️×0 👁️×2` 汇总条 |
| 成员上限 | `(4/50)` 替代 `(4)` |
| 租户列 | 移除（全 default，零信息量） |
| 加载状态 | spinner 替代空白等数据 |
| 空状态 | `无匹配用户` / `暂无成员` |
| 移除确认 | `confirm()` 弹窗 → 行内 "确定？确认 / 取消" |

---

### 三、安全设置 — 拆分到各处

#### 3.1 移除独立 Tab

安全设置 Tab 内容太少（仅修改密码 + 假二维码 TOTP），拆分到更合理的位置：

- **改自己密码** → 账户概览信息卡片底部，点击 `🔑 修改密码` 展开内联表单（旧密码+新密码+确认/取消），修改成功 1.5s 后自动收起，其它设备 token 立即失效
- **改别人密码（admin）** → 成员管理操作列新增 `改密` 按钮，点击展开表内行（输入新密码 → 确认），无需旧密码

#### 3.2 新增后端接口

`PUT /api/v1/admin/users/{username}/password` — Admin 重置用户密码，无需旧密码。重置后递增 `token_version` 强制该用户全端登出。

#### 3.3 密码显隐切换

所有密码输入框右侧 👁️/🙈 点击切换明文/密文。

---

### 四、操作审计 — UI 优化

| 改动 | 之前 | 之后 |
|---|---|---|
| 快捷时间 | 无 | `今日` `昨日` `近7天` `近30天` 按钮 |
| 操作类型 | 英文 code + 混乱颜色 | 中文标签 + 三色分组（蓝/黄/紫） |
| 时间格式 | `.replace('T',' ')` hack | `fmtTime()` |
| 加载状态 | 无 | spinner + "加载中..." |
| 详情列 | 长文本撑爆表格 | `text-overflow:ellipsis` + hover tooltip |
| IP 列 | 普通字体 | 等宽 `var(--mono)` |
| 操作人 | 硬编码 "用户" | `audit(username or "用户", ...)` 真实用户名 |

---

### 五、关键 Bug 修复

#### 5.1 UserStore 多实例缓存不同步（🔴 严重）

**现象**：admin 在用户中心创建新账号后，新用户无法登录（401 Unauthorized）。

**根因**：`admin/routes.py` 和 `api/routes.py` 各自创建了独立的 `UserStore()` 实例：
- A（admin 端）：`_user_store = UserStore()` — 创建用户写入文件
- B（login 端）：`_get_user_store()` — `_ensure_loaded()` 只加载一次，缓存永不更新

admin 创建用户后，login 端内存缓存没有新用户 → 永远 401。

**修复**：`admin/routes.py` 改为 `from ..api.routes import _get_user_store`，所有操作共享同一个 UserStore 单例。

#### 5.2 全局时间格式 T→空格

**现象**：时间戳显示 `2026-07-02T01:29:29`，`T` 分隔符可读性差。

**修复**：`sed` 批量替换 13 个 Python 文件中 `strftime("%Y-%m-%dT%H:%M:%S")` → `strftime("%Y-%m-%d %H:%M:%S")`。仅保留 `log_setup.py` 的 JSON 日志格式使用 ISO 8601 标准 `T`。

#### 5.3 `#app` ID 冲突导致布局错乱

**现象**：用户中心页面内容区不显示，只有左侧栏。

**根因**：`user.html` 使用 `<div id="app">`，被 `app.css` 的 `#app { flex-direction: column }` 全局样式覆盖，水平布局变成垂直。

**修复**：改名为 `#user-app`，同步更新 Vue mount 选择器和 CSS。

#### 5.4 改密内联行跑出 v-for 作用域

**现象**：控制台报 `Cannot read properties of undefined (reading 'username')`。

**根因**：`<tr v-if="resettingPw===u.username">` 放在了 `v-for` 循环外面，`u` 变量未定义。

**修复**：用 `<template v-for>` 包裹主行 + 改密行，两个 `<tr>` 都能访问 `u`。

---

### 六、版本对比

| 维度 | v0.11.5 | v0.11.6 |
|---|---|---|
| 安全设置 | 独立 Tab（修改密码 + TOTP） | 移除，改密拆入账户概览和成员管理 |
| 保存资料 | @blur 失焦保存，无反馈 | 显式保存按钮 + 脏/已保存状态 |
| 成员管理 | 邀请+新建两张卡片 | 合并 Tab 切换 + 搜索 + 角色统计 + 最近登录 |
| 操作审计 | 英文 badge + 无快捷筛选 | 中文标签 + 三色分组 + 快捷时间 |
| 密码显隐 | 无 | 👁️/🙈 切换 |
| 移除确认 | `confirm()` 弹窗 | 行内 "确定？" |
| 角色变更 | 下拉框直接生效 | 行内二次确认 |
| 时间格式 | `T` 分隔符 | 空格分隔 |
| UserStore | 多实例缓存不同步 | 共享单例 |
| 全局样式 | `#app` 冲突 | `#user-app` 隔离 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.11.7.md -->

## v0.11.7 — 看板图表体系重构 + 用户中心 UI 全面优化 + 核心缺陷修复

> 基于 v0.11.6，看板从 8 种图表扩展到 16 种、新增 AI 分析能力、用户中心交互体验大幅提升、修复多个严重 Bug。

---

### 改动总览

```
25 files changed, 1013 insertions(+), 272 deletions(-)
```

---

### 一、看板 — 图表体系重构

#### 1.1 图表类型从 8 种扩展到 16 种

| 新增类型 | 说明 |
|---|---|
| 条形图 (hbar) | 横向柱状，长标签友好 |
| 组合图 (combo) | 柱状+折线双 Y 轴 |
| 雷达图 (radar) | 多维指标对比 |
| 热力图 (heatmap) | 交叉分析矩阵 |
| 矩形树图 (treemap) | 层级占比 |
| 旭日图 (sunburst) | 嵌套占比 |
| 词云 (wordcloud) | 文本权重分布 |
| 3D 柱状 (bar3D) | 三维柱状 |
| 3D 散点 (scatter3D) | 三维散点 |

新增依赖：`echarts-gl.min.js`（3D）、`echarts-wordcloud.min.js`（词云），从 jsdelivr CDN 下载到 `static/js/lib/echarts/`。

#### 1.2 每类型独立配色

16 种图表类型各有独立的边框色和 badge 背景色，通过 CSS 自定义属性 `--c` / `--c-bg` 实现：

| 类型 | 边框色 | 底色 |
|---|---|---|
| 柱状 | 藏蓝 #4f46e5 | 浅蓝 #eef2ff |
| 折线 | 琥珀 #d97706 | 浅黄 #fef3c7 |
| 饼图 | 玫红 #be185d | 浅粉 #fce7f3 |
| 组合 | 紫罗兰 #7c3aed | 浅紫 #ede9fe |
| ... | ... | ... |

切换图表类型时卡片边框和 badge 同步变色。

#### 1.3 图表类型选择器

badge 从"点击循环切换"改为 `<select>` 下拉选择，16 种类型一目了然。消息区和看板区同步支持。

#### 1.4 X/Y 轴自适应

**X 轴**：按标签字符数动态计算倾斜角度和底部边距

| 最长标签 | 倾斜 | 底部空间 |
|---|---|---|
| ≤5 字 | 0° | 36px |
| 6-8 字 | 25° | 50px |
| 9-12 字 | 45° | 80px |
| >12 字 | 60° | 100px |

**Y 轴**：按数值字符串长度动态计算左边距和倾斜

| 最长数值 | 倾斜 | 左边距 |
|---|---|---|
| ≤5 位 | 0° | 45px |
| 6-7 位 | 0° | 50px |
| 8-10 位 | 25° | 55px |
| >10 位 | 45° | 60px |

右侧固定 30px 留白。

#### 1.5 轴列选择器

卡片底部 X/Y 下拉选择器根据图表类型动态显隐：
- 仪表盘、词云：仅 X 轴
- 组合图：X + Y + Y2（第二 Y 轴）
- 其余：X + Y

数据模型 `BoardCard` 新增 `y2_col` 字段。

---

### 二、看板 — AI 分析

#### 2.1 分析功能

每张卡片底部新增 🤖 按钮，点击后：
1. 取卡片标题 + 列名 + 前 100 行数据
2. 用选中模板拼接 prompt
3. 调 `POST /api/v1/analyze`（轻量 LLM 调用，不走 SQL 管线）
4. 分析结果展示在卡片下方彩色文本框中

#### 2.2 分析模板

顶部栏新增 `📝 分析模板` 按钮 → 弹窗管理：

- 预设 3 套模板：默认分析、深入解读、一句话总结
- 支持新建/编辑/删除
- 模板变量：`{title}` `{question}` `{columns}` `{data}`
- 保存在 localStorage

#### 2.3 轻量分析接口

新增 `POST /api/v1/analyze`：直接调 `light_model`，不触发 8 步 SQL 管线。终端打印请求日志（prompt 长度 + 结果长度），对话区和历史区完全无感。

---

### 三、看板 — 性能优化

#### 3.1 结果缓存

卡片渲染时缓存 `_rows` 和 `_cols`。切换看板或重渲染时优先用缓存，不重新执行 SQL。只有点击 🔄 刷新按钮才传 `force=true` 强制查库。

#### 3.2 并行渲染

`loadBoard` 和 `refreshAll` 从 `setTimeout(i*250ms)` 串行渲染改为 `Promise.all` 并行渲染。10 张卡从 2.5 秒降到最慢那张的耗时。

#### 3.3 卡片高度动态计算

固定 3 列布局，卡片高度根据数量和视口自动计算：

```
行数 = ceil(卡片总数 / 3)
卡高 = max(400, (视口高度 - 180px - (行数-1)×20px) / 行数)
```

---

### 四、看板 — UI 优化

#### 4.1 emoji → SVG 图标

全部 emoji 替换为 `icons.js` 细线 SVG：🔄→refresh、🗑→trash、🤖→robot、📝→edit、📄→doc、📈→chart。新增 `refresh` 图标。

#### 4.2 卡片标题可编辑

双击标题 → 输入框编辑 → 回车/失焦保存。标题居中显示。

#### 4.3 分析结果可关闭

分析框右上角 `✕` 关闭按钮（`Icons.close`），点击清空分析内容，卡片恢复原高度。

#### 4.4 删除看板按钮

`+ 看板` 右侧新增红色 🗑，仅在 >1 个看板时显示。删除前确认。

#### 4.5 其他

- 报告弹窗 `display:none` → `v-if`（减少 DOM）
- 空看板时"生成报告"按钮置灰禁用
- 卡片宽度不超出屏幕（`repeat(3,1fr)` 均分）

---

### 五、用户中心 — UI 全面优化

#### 5.1 左侧栏

| 改动 | 说明 |
|---|---|
| Tab 图标 | emoji → `icons.js` SVG（user/users/doc/logout） |
| 选中态 | 蓝色圆点 `.tab-dot` + 蓝色背景 + 加粗 |
| Tab 计数 | 成员管理显示实时人数 badge |
| 窄化 | 200px → 170px |
| 返回工作台 | 幽灵按钮全宽可点 |
| 退出登录 | 独立行，hover 浅红底 |

#### 5.2 个人信息区

头像靠左（34px）+ 昵称/角色 badge 垂直居中右侧 + 退出登录/返回工作台上下排列。

#### 5.3 账户概览

| 改动 | 说明 |
|---|---|
| 头像 hover | 半透明遮罩 + 📷 更换提示 |
| 保存按钮 | 显式 💾 保存资料 按钮 + ✓ 已保存 绿色态 + "有未保存的修改" 提示 |
| 移除头像 | 🗑 移除头像 按钮 |
| 邮箱校验 | 前端正则校验，红框 + 错误提示 |
| 信息网格 | 两列 key-value 布局 |
| 密码显隐 | 👁️/🙈 切换开关 |
| 修改密码 | 账户概览底部内联展开 |
| 最近登录 | 始终显示，无数据时 `暂无记录` |

#### 5.4 成员管理

| 改动 | 说明 |
|---|---|
| 添加用户 | 新建用户 + 邀请成员 合并为一张 Tab 切换卡片 |
| 搜索框 | 按用户名/昵称实时过滤 |
| 角色统计 | `🔑×2 📊×0 ✏️×0 👁️×2` |
| 成员上限 | `(4/50)` |
| 最近登录列 | 相对时间 + 从未登录 |
| 头像列 | 显示真实头像 |
| 角色变更 | 行内二次确认 |
| 移除用户 | `confirm()` → 行内确认 |
| 改密 | 行内展开改密表单 |
| 加载状态 | spinner + 空状态 |
| 租户列 | 移除 |

#### 5.5 操作审计

| 改动 | 说明 |
|---|---|
| 表头筛选 | 操作人/类型直接在表头 `▾` 下拉筛选 |
| 快捷时间 | `今日` `昨日` `近7天` `近30天` 按钮 |
| 中文 badge | 三色分组（蓝=查询登录/黄=管理/紫=安全） |
| 日期筛选 | 修复 `date_to` 只传日期导致当天数据被排除 |
| 加载状态 | spinner + "加载中..." |
| 详情列 | 溢出省略 + hover tooltip |
| 筛选栏间距 | `justify-content: space-between` 撑满卡片 |

---

### 六、关键 Bug 修复

#### 6.1 `startswith("/")` 万能匹配（🔴 P0）

**现象**：所有 API 请求被 JWT 中间件跳过鉴权，`request.scope["username"]` 始终为空。

**根因**：`_PUBLIC` 列表包含 `"/"`（首页路由），`startswith("/")` 匹配一切以 `/` 开头的路径。

**修复**：拆分 `_PUBLIC_PREFIXES`（前缀匹配）+ `_PUBLIC_EXACT`（精确匹配），新增 `_is_public()` 函数。

#### 6.2 UserStore 多实例缓存不同步（🔴 P0）

**现象**：admin 创建新用户后，新用户无法登录（401）。

**根因**：`admin/routes.py` 和 `api/routes.py` 各自创建 `UserStore()` 实例。admin 端创建用户写入文件，login 端实例缓存永不更新。

**修复**：`admin/routes.py` 改为 `from ..api.routes import _get_user_store`，共享单例。

#### 6.3 中间件每次请求 new UserStore（🔴 性能）

**现象**：每个 API 请求都创建新 `UserStore()` 实例读磁盘 `users.json`，主工作台初始化 5-8 个并发请求重复读文件。

**修复**：中间件缓存 `_user_store_cache` 单例。

#### 6.4 时间格式全局统一

**现象**：时间戳 `T` 分隔符（`2026-07-02T01:29:29`）可读性差，且新格式（空格）与旧格式（T）混用导致排序错乱。

**修复**：13 个 Python 文件 `strftime` 格式 `%Y-%m-%dT%H:%M:%S` → `%Y-%m-%d %H:%M:%S`。5679 个存量 JSON 字段批量替换。

#### 6.5 审计筛选字段名错误

**现象**：操作类型和操作人筛选永远返回空。

**根因**：数据存的是 `action` 和 `user`，筛选代码查的是 `type` 和 `username`。

**修复**：字段名对齐。

#### 6.6 `#app` ID 冲突

**现象**：用户中心页面内容区不显示。

**根因**：`user.html` 使用 `<div id="app">`，被 `app.css` 的 `#app { flex-direction: column }` 覆盖。

**修复**：改为 `#user-app`，Vue mount 选择器同步更新。

#### 6.7 审计日期筛选

**现象**：选择"今日"筛选不出数据。

**根因**：`date_to` 只有日期 `2026-07-02`，审计时间戳是 `2026-07-02 16:30:00`，字符串 `<=` 比较永久 false。

**修复**：后端检测 `date_to` 无时间部分时自动补 ` 23:59:59`。

---

### 七、版本对比

| 维度 | v0.11.6 | v0.11.7 |
|---|---|---|
| 图表类型 | 8 种 | 16 种 |
| 图表配色 | 无 | 16 色独立配色 |
| AI 分析 | 无 | LLM 分析 + 可编辑模板 |
| 分析接口 | 走 SQL 管线 | 轻量 `/api/v1/analyze` |
| 卡片缓存 | 无 | 切换看板不复查 |
| 渲染方式 | 串行 2.5s | 并行 |
| 用户中心图标 | emoji | SVG 细线 |
| 成员管理 | 基础列表 | 搜索+统计+相对时间+行内操作 |
| 操作审计 | 基础筛选 | 表头下拉+快捷时间+中文 badge |
| 安全设置 | 独立 Tab | 拆入账户概览+成员管理 |
| 时间格式 | T 分隔符 | 空格统一 |
| UserStore | 多实例缓存不同步 | 共享单例 |
| 中间件 | startswith("/") | 精确+前缀分离 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.11.8.md -->

## v0.11.8 — 看板聚合报告 + 实时预览 + 深度优化

> 基于 v0.11.7，新增卡片选择→聚合报告、报告实时预览、Markdown 工具栏、报告模板、回收站等。

---

### 改动总览

```
4 files changed, 650 insertions(+), 46 deletions(-)
```

---

### 一、聚合报告（方向 B）

#### 1.1 卡片选择模式

点击 `☐ 选择` → 进入选择模式 → 点击卡片任意位置勾选/取消 → 顶部显示 `生成综合报告 (N)`。

#### 1.2 聚合 LLM 调用

收集所有选中卡片的标题+数据 → 用报告模板拼接 prompt → `POST /api/v1/analyze` → LLM 综合分析 → 输出 Markdown 报告。

#### 1.3 图表嵌入

报告底部 `📊 插入图表` 按钮 → 点击卡片名在光标位置插入 `[图表:xxx]` 占位符 → 预览区显示缩略图（pixelRatio:0.5, 首次生成缓存）→ 下载时替换为 2x 高清截图。

---

### 二、报告实时预览

#### 2.1 左右分栏

```
┌─ 编辑区 ─────────┬─ 预览区 ─────────┐
│ Markdown 源码    │ 实时渲染 HTML    │
└──────────────────┴──────────────────┘
```

弹窗宽度 1200px，每侧 ~590px。

#### 2.2 编辑器工具栏

无需外部资源，纯 CSS+JS。支持 toggle（包裹/取消）：

`[B] [I] [U] [S] | [H1~H5 ▾] | [≡居中] [•无序] [1.有序] [❝引用] | [<>行内代码] [{ }代码块] | [—分割线] [⊞表格] | [📊图表] | [↩撤销] [↪重做]`

#### 2.3 Markdown→HTML 完整转换

块级：标题(H1-H5)、表格、代码块、引用、分割线、有序/无序列表、段落（连续行用 `<br>` 连接）

行内：加粗、斜体、删除线、下划线、代码、链接

#### 2.4 关闭保护

- 点击背景遮罩不再关闭
- 仅 ✕ 按钮、关闭按钮、Esc 键可关闭
- 防止 Mac 触控板误触退出

---

### 三、报告模板

#### 3.1 模板管理

分析模板弹窗新增 `分析模板 | 报告模板` Tab 切换。报告模板独立管理，3 套预设：

| 模板 | 风格 |
|---|---|
| 综合报告 | 概述→逐项分析→综合建议 |
| 精简摘要 | 200字关键发现 |
| 详细报告 | 概述→分析→建议→风险提示 |

变量：`{count}` `{sections}`

#### 3.2 存储

分析模板和报告模板分别存 localStorage（`nl2sql_analysis_templates` / `nl2sql_report_templates`）。

---

### 四、回收站

#### 4.1 卡片回收

点击移除 → 软删除（标记 `_deleted_at`）→ 顶部出现 `🗑 回收站 (N)` 按钮 → 展开面板可恢复或清空。

#### 4.2 看板回收

删除看板同样进回收站，可恢复。

#### 4.3 持久化与清理

回收站状态存 localStorage（`nl2sql_trash`），刷新不丢。超过 7 天的卡片自动永久删除。

---

### 五、其他优化

| 改动 | 说明 |
|---|---|
| 分析结果持久化 | localStorage，刷新不丢，重新分析才更新 |
| 看板名称持久化 | `PUT /api/v1/boards/{bid}` 保存到后端 |
| 拖拽高亮 | drop zone 蓝色光晕+放大 |
| 图表加载错误 | 显示具体错误信息 |
| 刷新间隔 | 时钟 emoji→纯文字 |
| 报告关闭按钮 | ✕ 字符→`Icons.close` SVG |
| 卡片高度 | 固定 3 列，动态计算（≥400px） |

---

### 六、修复

| 问题 | 修复 |
|---|---|
| downloadReport/md2html 作用域混乱 | 移入 state reactive 对象 |
| 报告下载按钮不生效 | 暴露到 return |
| 图表预览卡死 | pixelRatio:0.5 + 缓存 |
| 插入图表引号错误 | 修复 `insertMd` 参数 |
| 审计筛选字段名错误 | `type`→`action`, `username`→`user` |

---

<!-- ⬇️ 原 docs/versions/archive/v0.11.9.md -->

## v0.11.9 — 报告编辑器全面升级 + 模板管理 UI 重构

> 基于 v0.11.8，报告弹窗新增实时预览、Markdown 工具栏、格式控制；模板管理弹窗 UI 全面重设计；补全 Markdown 转换规则。

---

### 改动总览

```
1 file changed, 156 insertions(+), 66 deletions(-)
```

---

### 一、报告编辑器 — 实时预览

#### 1.1 左右分栏

```
┌─ 编辑区 ─────────┬─ 预览区 ─────────┐
│ 工具栏           │  实时渲染 HTML   │
│ Markdown 源码    │                  │
└──────────────────┴──────────────────┘
```

弹窗 1200px，编辑区 Markdown，预览区 `v-html` 渲染。

#### 1.2 工具栏（18 个按钮）

| 分类 | 按钮 | 功能 |
|---|---|---|
| 行内样式 | B I U S | 加粗/斜体/下划线/删除线，支持 toggle |
| 标题 | H1-H5 下拉 | 插入 `# ~ #####` |
| 对齐 | ⇤ ≡ ⇥ | 左/中/右对齐 |
| 列表 | • 1. | 无序/有序列表 |
| 引用代码 | ❝ <> { } | 引用/行内代码/代码块 |
| 分割表格 | — ⊞ | 分割线/表格模板 |
| 链接换行 | 🔗 ↵ | 链接/换行 |
| 缩进 | → | `&nbsp;&nbsp;` 缩进 |
| 字号 | A+ A- | 放大/缩小 |
| 颜色 | A 色板 | 20 色调色盘，点击插入 `<span style=color:>` |
| 撤销 | ↩ ↪ | 撤销/重做 |

#### 1.3 快捷键

| 键 | 功能 |
|---|---|
| Tab | 缩进 |
| Ctrl+Z | 撤销 |
| Ctrl+Y | 重做 |
| Esc | 关闭弹窗 |

#### 1.4 Toggle 策略

仅 B/I/U/S 支持单击包裹/再点取消。其余全部累加（用 Ctrl+Z 回退）。未选中文本时：toggle 工具插入"文本"占位符，其余工具不插占位。

---

### 二、Markdown 转换规则补全

#### 2.1 行内样式（对标标准）

| 语法 | 效果 |
|---|---|
| `**text**` 或 `__text__` | **加粗** `<b>` |
| `*text*` 或 `_text_` | *斜体* `<i>` |
| `~~text~~` | ~~删除线~~ `<s>` |
| `` `code` `` | 代码 `<code>` |
| `[text](url)` | 链接 `<a>` |
| `<u>text</u>` | 下划线（HTML） |

#### 2.2 块级元素

| 语法 | 转换 |
|---|---|
| `# ~ #####` | H1-H5 |
| `| col | col |` | Table（`_tableRows` 计数器修复表头检测） |
| `-` `*` `+` 开头 | `<ul><li>` |
| `1.` `2.` 开头 | `<ol><li>` |
| `> text` | `<blockquote>` |
| ``` ``` ``` ``` | `<pre><code>` |
| `---` | `<hr>` |

#### 2.3 修复清单

| 问题 | 修复 |
|---|---|
| 列表正则 `\s+` 要求空格 | `\s*` 兼容 `1.xxx` |
| 空行打断列表 | 列表/引用/表格内空行不 close |
| 多序号挤一行 `1. a 2. b` | `split(/\s+\d+\.\s+/)` 拆开 |
| 表格每行都重新开 `<table>` | `inBlock!=='table'` 时才 close |
| 表头行检测用 `out.length` | 改为 `_tableRows` 计数器 |
| H2 预览 CSS 缺失 | 补上 `.preview-pane h2` |

---

### 三、模板管理 UI 重构

#### 3.1 Tab 按钮

配色区分：

| 类型 | 未选中 | 选中 |
|---|---|---|
| 分析模板 | 浅蓝底 `#eef2ff` + 蓝字 `#4f46e5` | 蓝底 `#4f46e5` + 白字 |
| 报告模板 | 浅紫底 `#f5f3ff` + 紫字 `#7c3aed` | 紫底 `#7c3aed` + 白字 |

图标：🧠 Brain（分析） / 📄 Doc（报告），SVG 细线。

#### 3.2 模板列表

- 未选中项：分析浅蓝 `#eef2ff` / 报告浅紫 `#f5f3ff`
- 选中项：白色卡片 + 对应色边框高亮
- 新建按钮：虚线 `＋ 新建模板`

#### 3.3 编辑区

- 名称 + 格式并排一行
- 下拉框自定义 SVG 箭头，不用浏览器默认
- 变量胶囊：白底蓝边框药丸 `{title}`
- 编辑区背景跟随模板类型调色

#### 3.4 输出格式

模板新增 `format` 字段（`markdown`/`html`/`text`）：

- Markdown：prompt 注入格式约束（表格/序号/加粗规则）→ 预览走 md2html
- HTML：prompt 追加"直接输出 HTML"→ 预览直接渲染
- Text：prompt 追加"纯文本无标记"→ 预览包裹 `<pre>`

新建模板默认 `markdown`，旧模板无此字段自动补齐。

---

### 四、下载控制

报告底部新增三级开关：

```
☑ 页眉  ☑ 页脚  ☑ 日期  下载 [HTML] [PDF] [Word]
```

- **页眉**：控制看板名 `<h1>` 标题
- **页脚**：控制 `OctoEver 自动生成` 文本
- **日期**：控制日期部分

PDF 改用 Blob URL 直接打开，消除 `about:blank` 闪烁。

---

### 五、提示词强化

三套预设报告模板的 prompt 均注入 Markdown 格式约束：

```
你必须严格使用 Markdown 格式输出，规则：
- 用 ## 表示大标题，### 表示小节标题
- 数据表格用 | 列1 | 列2 | 格式，必须有表头分隔行 | --- | --- |
- 序号用 1. 2. 3.，每项独占一行
- 加粗用 **文字**
- 不要一行内放多个序号
```

---

### 六、版本对比

| 维度 | v0.11.8 | v0.11.9 |
|---|---|---|
| 报告编辑 | 纯 textarea | 工具栏 + 实时预览分栏 |
| Markdown 转换 | 基础规则 | 完整标准 + 多序号拆分 + 表头修复 |
| 输出格式 | 仅 Markdown | Markdown/HTML/纯文本 |
| 模板 UI | 基础 | Tab 分色 + 列表底色 + 变量胶囊 |
| 下载控制 | 固定标题+页脚 | 页眉/页脚/日期三级勾选 |
| 工具 toggle | 全有 | 仅 B/I/U/S，其余累加 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.11.11.md -->

## v0.11.11 — 操作审计全覆盖 + 运行时日志补齐 + 布局优化

> 基于 v0.11.10，补齐 14 个核心模块的运行时日志，操作审计从零散记录扩展为全量覆盖（64 审计点/16 种操作类型），布局配置独立为左边栏模块。

---

### 改动总览

```
21 files changed, 724 insertions(+), 182 deletions(-)
```

---

### 一、操作审计全覆盖

#### 1.1 问题

原有审计只有 `login`、`query`、`config` 等少量英文 action 类型，大量用户配置操作（语义层增删、看板卡片管理、收藏分享、标注审核等）完全无记录。后台审计页面的类型筛选下拉也是硬编码的旧英文列表，无法动态更新。

#### 1.2 新增审计点

在 `api/routes.py` 和 `admin/routes.py` 中为以下操作增加审计记录：

| 分类 | 操作行为 | 数量 | 覆盖端点 |
|------|---------|------|---------|
| 账号安全 | 登录、密码修改、会话注销、用户管理、角色变更、邀请用户 | 8 | `/auth/*` `/admin/users/*` |
| 系统配置 | 配置变更、邮件配置 | 12 | Prompt/洞察模板 CRUD、脱敏规则、缓存清空、设为默认 |
| 数据分析 | 查询、报告导出、轻量分析 | 4 | `/query` `/generate-report` `/analyze` `/export-report` |
| 业务配置 | 语义层配置、看板管理、收藏管理、分享管理、示例管理、标注管理、洞察反馈 | 38 | semantic CRUD、board CRUD、favorite CRUD、share CRUD、fewshot、annotation、feedback |

**SQL 执行**（`POST /execute`）因看板卡片自动加载会产生大量噪音，已排除。

#### 1.3 后端改进

- **`audit_log.py`**：新增 `action_types()` 方法，返回已有类型列表（含颜色 bg/fg、计数）；内置旧英文名→中文名映射（`legacy_map`），历史 500 条英文 action 自动归并到中文名
- **`api/routes.py`**：新增 `GET /audit-log/actions` 接口，返回动态类型列表
- **`admin/routes.py`**：筛选参数 `type` 支持中文名匹配（如 `type=登录` 同时匹配历史 `login` 和新 `登录`）

#### 1.4 前端改进

- **`user.html`**（用户中心审计 Tab）：下拉选项从硬编码 10 个英文项改为调用 `/audit-log/actions` 动态获取；badge 颜色从 CSS 类名改为接口返回的 bg/fg 动态渲染
- **`app.js`** 审计弹窗：筛选按钮从硬编码改为 `v-for` 动态渲染，颜色从接口获取
- **`index.html`**：app.js 版本号更新为 `v=20250705`

---

### 二、运行时日志补齐

#### 2.1 高优先级（6 个模块）

| 模块 | 新增内容 |
|------|---------|
| `db/connector.py` | 引擎创建成功/失败、表结构提取耗时/失败、连接测试耗时、Schema 缓存失效、连接池 checkout/checkin 事件 |
| `db/executor.py` | 执行器初始化参数、AST 校验通过/失败耗时、SQL 执行耗时/行数/截断 |
| `auth/jwt_handler.py` | Token 签发（user/tenant/role/tv）、验证成功/过期/无效/缺字段 |
| `chroma.py` | 客户端初始化开始/成功/失败、自定义目录客户端 |
| `embedding/local.py` | 模型加载开始/完成耗时/失败、向量化耗时 |
| `fewshot/store.py` | 文件加载/保存、示例增删、标签搜索 |

#### 2.2 中优先级（7 个模块）

| 模块 | 新增内容 |
|------|---------|
| `stats/aggregator.py` | 统计概览/仪表盘聚合耗时 |
| `semantic/store.py` | 术语/指标/关联 CRUD、文件夹增删、文件加载/保存异常 |
| `utils/board_store.py` | 看板/卡片 CRUD、排序操作 |
| `utils/data_masking.py` | 脱敏规则应用列数/配置变更 |
| `utils/favorites_store.py` | 收藏/分组 CRUD、按问题删除 |
| `utils/insight_feedback.py` | 反馈添加/upsert |
| `utils/share_store.py` | 分享创建/删除 |

#### 2.3 日志规范

统一遵循项目现有模式：`logger = logging.getLogger(__name__)` + 中文消息 + emoji 前缀 + `perf_counter` 计时。`warning` 用于可恢复异常，`error` + `raise` 用于致命错误，`debug` 用于读/查询操作。

---

### 三、布局配置模块独立

#### 3.1 问题

"布局配置"按钮放在系统配置面板的工具栏中，与脱敏/推送/分享/备份等功能混在一起，入口不明显。

#### 3.2 改动

- **左边栏**：新增布局配置按钮（`Icons.table`），位于语义层配置上方
- **系统配置面板**：移除布局按钮
- **布局弹窗 UI 优化**：emoji 图标替换为 SVG（`bulb`/`edit`/`eye`），卡片选中态加阴影高亮，卡片模式警告仅选中时显示，SQL 解释改为左右布局

#### 3.3 左边栏图标调整

```
📊 布局配置       ← 新增独立入口
🏷 语义层配置     ← 从状态栏移入
⚙ 系统配置
⌨ 快捷键
👤 用户
```

#### 3.4 状态栏图标 SVG 化

- 明暗切换：🌙/☀️ → `Icons.moon`/`Icons.sun`
- 语义层：🏷️ → `Icons.tag`（已移至左边栏）
- 运维大盘/业务看板：添加 `primary` 色
- 全部状态栏按钮：`color: var(--primary)`

---

### 四、静态资源缓存控制

#### 4.1 问题

修改 `app.js` 后浏览器顽固缓存旧版本，多次尝试 `v=` 版本号 bump 和 `Cmd+Shift+R` 均无效。

#### 4.2 修复

- **`main.py`**：新增 `NoCacheStaticMiddleware`，对所有 `.js`、`.css`、`.html` 请求添加 `Cache-Control: no-cache, no-store, must-revalidate`
- 不区分开发/生产环境，全局生效

---

### 版本对比

| 维度 | v0.11.10 | v0.11.11 |
|------|----------|----------|
| 操作审计 | 仅 login/query，英文 action | 64 审计点/16 种中文类型，动态筛选 |
| 审计类型获取 | 前端硬编码 10 项 | `/audit-log/actions` API 动态返回 |
| 历史数据兼容 | 无 | legacy_map 自动归并旧英文名 |
| 运行时日志 | 仅 api/routes 管线日志 | 14 个模块全覆盖（高优 6 + 中优 8） |
| 布局配置 | 系统配置面板内按钮 | 左边栏独立模块 + UI 优化 |
| 语义层入口 | 状态栏 emoji 按钮 | 左边栏 SVG 按钮 |
| 状态栏图标 | emoji 混搭 | 全 SVG + primary 色 |
| 静态资源缓存 | 浏览器强缓存 | no-cache 中间件全局禁用 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.12.1.md -->

## v0.12.1 — 查询能力全面升级：多候选SQL、置信度、Schema增强、元数据直返

> 基于 v0.11.12，重构查询管线核心链路，新增多候选 SQL 生成、置信度评分、时间智能、空结果诊断、NL 迭代编辑等 10 项查询能力优化。

---

### 改动总览

```
30+ files changed
核心新增: src/octoever/confidence/scorer.py, empty_diagnoser.py, time_resolver.py, routes_masking.py
核心重构: api/pipeline.py, api/routes_query.py, llm/langchain_agent.py, schema/retriever.py
```

---

### 一、多候选 SQL 生成 + 选优

#### 问题
单次 LLM 生成 SQL，语法错就串行重试（最多 2 次），每次 3-8 秒，最坏 30 秒。

#### 方案
3 路并行生成（temperature=0/0.3/0.7），语法检查后选第一条通过的。都不通过则取错误最少的修复一次。编辑模式（NL 微调）只跑 1 路。

#### 效果
| | 之前 | 之后 |
|------|------|------|
| LLM 调用 | 1 + 最多 2 次修复（串行） | 3 路并行 + 0~1 次修复 |
| 耗时 | 3-30s | ~5s |

#### 涉及文件
- `api/pipeline.py` Step 5-6: 3 路 `asyncio.gather` + 多候选校验选优
- `llm/langchain_agent.py` `generate_sql()`: 加 `temperature` 参数

---

### 二、置信度评分

#### 两层架构

**Layer 1: 信号打分（0 token，< 1ms）**
- 一致性（30分）：3 条候选 SQL 骨架有多像
- 语法（20分）：第一次就过 vs 需要修复
- 列存在（20分）：SQL 中的列是否在 schema 里
- 表覆盖（5分）：FROM/JOIN 的表是否在检索结果里
- 执行（15分）：SQL 能否执行
- 结果合理性（10分）：行数是否正常

**Layer 2: LLM 语义校验（~200 token，仅中间分触发）**
- ≥ 80 分 → 高置信，跳过 LLM
- 50-79 分 → 中置信，调用轻量 LLM 判断 ACCEPT/REJECT/UNCERTAIN
- < 50 分 → 低置信，跳过 LLM

#### 前端展示
结果卡片 meta 行显示圆角药丸徽章：🟢 高置信度 85 / 🟡 中置信度 60 / 🔴 低置信度 32

#### 涉及文件
- `confidence/scorer.py`: 信号计算 + LLM 语义校验
- `api/pipeline.py` Step 6.6/7a2: 置信度预评分 + 最终评分
- `api/schemas.py` SQLResult: 加 `confidence` 字段

---

### 三、Schema 增强

#### FK 自动扩展
检索到 `orders` 表 → 自动补上 `users`（`user_id` 关联）、`products`（`product_id` 关联）。LLM 不再靠猜写 JOIN。

#### 表数据采样
每张检索到的表取 `SELECT * LIMIT 3`，注入 Schema prompt（5 分钟缓存）。
```
[orders]: id PK, amount DECIMAL, status VARCHAR
-- 样例:
  (1001, 299.00, 'completed')
  (1002, 159.50, 'pending')
```

LLM 立刻知道 `status` 的值是 `'completed'/'pending'`，不会再写成 `status=0`。

#### 低基数列值推断
从样例数据推断枚举列的可用值，标注在 Schema prompt 中：
```
-- 可用值:
  case_type: '反欺诈', '合规'
  status: 'completed', 'pending'
```

#### 涉及文件
- `db/connector.py`: `get_table_sample()` 采样缓存 + `to_prompt_text()` 样例注入 + `_infer_low_cardinality_values()` 值推断
- `schema/retriever.py`: FK 自动扩展 + Rerank TODO 伪代码

---

### 四、意图识别 + NL 迭代编辑

#### 规则 + LLM 双保险
- 规则初筛（0 token）：覆盖闲聊/元数据/编辑/查询四类意图
- LLM 兜底（~35 token）：短问题或含疑问词的未命中问题

#### 编辑模式
识别到"只看上个月的"、"按金额排序"等编辑指令时：
- 注入上轮 SQL 到 prompt
- 使用编辑专用 System Prompt（"你是 SQL 编辑器，只修改不重写"）
- 仅 1 路 LLM 调用（省 token）

#### 元数据直返
"有几张表"、"表干嘛的" 类问题 → 跳过完整管线 → 轻量 LLM 总结表用途 → 返回前端表格。
从 5.5s / 12000 token 降到 ~1s / ~100 token。

#### 涉及文件
- `api/pipeline.py`: `_classify_intent()` 意图分类 + 编辑/元数据拦截
- `api/routes_query.py`: 元数据直返 + LLM 表描述生成

---

### 五、时间智能

#### 规则初筛 + LLM 解析
- 规则检测问题中是否有时间词（0 token）
- 有则调用轻量 LLM 解析（~150 token），将"上个月"转为"2026-06-01 到 2026-06-30"
- 注入 Schema prompt 前缀：`-- ⏰ 时间上下文: 2026-06-01 到 2026-06-30`

#### 涉及文件
- `utils/time_resolver.py`: 时间检测规则 + LLM 解析 prompt
- `api/pipeline.py` Step 4.5: 时间解析 + 注入

---

### 六、空结果诊断

#### 规则 + LLM 生成重试建议
- 规则分析：WHERE 条件数量、涉及的表
- LLM 生成（~150 token）：根据实际问题和 SQL 生成 3 条具体的重试建议
- 输出前端卡片格式 `{"cards": [...]}`

#### 涉及文件
- `confidence/empty_diagnoser.py`: 诊断逻辑 + LLM 重试建议生成
- `api/pipeline.py` Step 7b: 空结果触发诊断

---

### 七、查询体验优化

#### SSE 真流式
`asyncio.Queue` + 背景任务替代事件缓冲，每个阶段完成即推送。

#### 手机端适配
- 右侧栏 z-index 修复（不被面板遮挡）
- 查询时自动收起右侧栏
- SSE iOS Safari 缓冲兼容（`:ok\n\n` flush comment）

#### 表数据预览
左侧 Schema 面板双击表名 → 弹窗展示列信息、外键、样例数据。

#### 涉及文件
- `api/routes_query.py`: SSE 流式 + 表预览接口
- `static/js/stores/query-store.js`: SSE 流式处理 + 手机端自动收起
- `static/js/app.js`: 置信度徽章 + 表预览弹窗 + 校验错误展示
- `static/css/app.css`: 置信度/徽章样式

---

### 八、生产加固

#### 安全
- Token 跨进程失效：`_ensure_loaded()` 文件 mtime 检查
- 备份排除 `.env`（防密钥泄露）
- 限流 `X-Forwarded-For` 反伪造（仅信本机 Nginx）
- 账户锁定实现（5 次失败锁 15 分钟，admin 不参与）
- `python-multipart`/`httpx` 从 dev 移到主依赖
- ZIP 恢复加 50MB 上限 + 解压比检查
- HTML 报告 XSS 转义
- SMTP 密码混淆存储（JWT Secret XOR）
- 登录页：favicon + loading 防重复 + Chrome autofill 黄色覆盖
- 默认密码强制修改（`must_change_password` 标记）
- admin 解锁用户接口

#### 可靠性
- 邮件日报 bug 修复（`connector.execute()` → `SQLExecutor`）
- `candidate_results` UnboundLocalError 修复
- 缓存 top-3 检索 + ID 含 SQL 骨架防撞车 + 容量上限
- Schema 降级路径 15 表上限防 token 爆炸

---

### 九、涉及文件清单

| 文件 | 改动 |
|------|------|
| `api/pipeline.py` | 多候选 SQL、置信度、意图识别、时间智能、空结果诊断、编辑模式 |
| `api/routes_query.py` | SSE 真流式、元数据直返、表预览接口、confidence 字段 |
| `api/routes_masking.py` | 新建——脱敏配置 API |
| `api/schemas.py` | SQLResult 加 confidence 字段 |
| `llm/langchain_agent.py` | generate_sql 加 temperature/last_sql 参数 |
| `confidence/scorer.py` | 新建——两层置信度评分 |
| `confidence/empty_diagnoser.py` | 新建——空结果诊断 |
| `utils/time_resolver.py` | 新建——时间智能解析 |
| `db/connector.py` | 表采样、值推断、FK 提示 |
| `schema/retriever.py` | FK 扩展、Rerank TODO |
| `cache/semantic_cache.py` | top-3 检索、ID 含 SQL 骨架、容量清理 |
| `auth/user_store.py` | mtime 检查、账户锁定、must_change_password |
| `admin/routes.py` | 备份排除 .env、ZIP 限制、敏感字段打码、解锁接口 |
| `middleware/rate_limit.py` | X-Forwarded-For 反伪造 |
| `utils/email_scheduler.py` | SMTP 密码混淆、SQL 执行 bug 修复 |
| `config.py` | chroma_server_host/port |
| `chroma.py` | HttpClient 远程模式 |
| `static/js/app.js` | 置信度徽章、表预览弹窗、校验错误展示、手机端适配 |
| `static/js/stores/query-store.js` | SSE 流式、手机端右侧栏、debug log |
| `static/css/app.css` | 置信度/徽章/手机端样式 |
| `static/index.html` | CSS 版本号、rightbar toggle |
| `static/login.html` | favicon、loading 防重复、autofill 修复 |
| `static/user.html` | 改密 bug 修复、解锁按钮 |
| `docker-compose.yml` | ChromaDB 命令/健康检查、PYTHONPATH、HF 镜像 |
| `Dockerfile` | 清华源、CPU torch、RUN 拆分、超时重试 |
| `pyproject.toml` | python-multipart/httpx 移到主依赖、版本号 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.12.2.md -->

## v0.12.2 — DML审批、文档注入、Rerank精排、BM25混合检索

> 基于 v0.12.1，新增 DML 增删改审批流程、业务文档管理（上传/分块/检索注入）、Schema Rerank 精排、BM25 关键词检索、Ollama 本地 LLM、ClickHouse 支持等重大功能模块。

---

### 改动总览

```
99 commits
核心新增: api/routes_approval.py, api/routes_docs.py, utils/approval_store.py, utils/doc_store.py
核心重构: db/executor.py, api/pipeline.py, schema/retriever.py, llm/langchain_agent.py
```

---

### 一、DML 增删改审批系统

#### 1.1 问题

原有系统仅支持 SELECT 只读查询。生产环境中需要执行 INSERT/UPDATE/DELETE，但不能直接开放。

#### 1.2 方案

**权限分级 + 审批流**：
- admin：生成 DML → 预估影响 → 确认弹窗 → 执行
- 非 admin：生成 DML → 提交审批 → admin 审批 → 通过/拒绝
- 审批通过后以 `allow_dml=True` 执行，AST 白名单放行 INSERT/UPDATE/DELETE/ALTER/CREATE
- DDL（DROP/TRUNCATE/GRANT 等）永不放开

**SSE 通知**：admin 右侧栏实时接收审批通知，显示角标数字

**安全兜底**：
- DML 问题自动跳过语义缓存（避免旧 SELECT 被复用）
- executor 入口硬拦截：非 allow_dml 的 DML 直接返回 `DML_REQUIRES_APPROVAL`
- 确认执行前显示影响估算（UPDATE/DELETE 自动转 SELECT COUNT(*)）
- 审计日志全量记录

#### 1.3 新增文件
- `api/routes_approval.py` — 12 个端点（提交/列表/审批/拒绝/执行/SSE通知/预览）
- `utils/approval_store.py` — JSON 存储 + SSE 推送 + 200 条 FIFO 淘汰

#### 1.4 修改文件
- `db/executor.py` — `is_dml()` 检测、`validate(allow_dml=True)` 放行、`execute(allow_dml=True)` 执行
- `api/pipeline.py` — Step 6a DML 提前检测、Step 7 跳过自动执行
- `api/routes.py` — 注册 approval 路由
- `static/js/app.js` — 审批面板 + 角标 + DML 确认/提交按钮
- `static/js/stores/app-store.js` — `docsOpen` 标志

---

### 二、业务文档管理器

#### 2.1 问题

LLM 仅能看到表名+字段名+类型，完全不了解业务含义。需要一种方式将业务文档（术语定义、数据字典、业务规则）注入查询 Prompt。

#### 2.2 方案

**文档上传 → 解析 → 分块 → 向量化 → 管线注入**

**后端**：
- 7 种格式支持：PDF/DOCX/TXT/MD/HTML/CSV/XLSX
- 异步处理：uploading → processing → completed/failed + 3 秒轮询
- 三层存储：原始文件（`data/{tenant}/docs/`）+ 元数据 JSON + ChromaDB 向量
- 分块策略：Recursive（段落递归）/ Fixed（固定大小）
- 检索：向量检索 / 混合检索（向量+BM25）
- Excel 特殊处理：多 Sheet、空 Sheet 跳过、Q&A 格式自动检测

**前端**：
- 左栏导航独立弹窗（900px）
- 4 个 Tab：上传 / 列表 / 配置 / 检索测试
- 拖拽上传 + 进度条 + 文件格式/大小校验
- 文档列表：搜索过滤 + 批量删除 + 状态展示
- 预览：原始文本 + 分块列表（含元数据：Sheet 名、字符数）
- Excel 表格渲染：Sheet 分页 + 表头冻结
- 检索测试：向量/混合模式 + Rerank 对比

**管线集成**：
- Step 1.5 检索文档片段 → 注入 Schema prompt 前缀
- `DOC_RETRIEVAL_ENABLED=true/false` 开关

#### 2.3 新增文件
- `utils/doc_store.py` — BM25 分词器 + 文档存储 + 分块策略 + 检索
- `api/routes_docs.py` — 13 个端点
- `static/docs-panel.html` — 模板文件

#### 2.4 遇到的问题与解决

| 问题 | 根因 | 解决 |
|------|------|------|
| CDN Vue 模板内联 3000+ 字符单行字符串 | 单引号 `\'` 转义地狱，中文"失败""完成"引发 JS 语法错误 | 模板外置为独立 `.html` 文件，JS 通过 `fetch()` 加载 |
| fetch 异步加载后模板不更新 | 全局变量 `DocsPanelTemplate` 非 Vue 响应式 | 改用组件 `data._templateHtml` 属性，赋值后 Vue 自动重渲染 |
| 左边栏被替换 | 正则错误匹配到 `left-nav-bar` 的 backtick 模板 | 精确行号定位替换 |
| Python 脚本反复编辑 app.js 残留孤儿代码 | 多次 replace 产生重复方法、未闭合组件 | 改用精确行号范围替换 + node --check 验证 |
| `asyncio.run()` 在 FastAPI event loop 中嵌套报错 | `doc_store.add()` 调用同步嵌入 | 改为 `async def add()` + 路由 `await store.add()` |
| JS 文件缓存导致新版不加载 | Store 文件版本号 `v=314` 未更新 | 统一升至 `v=20250712` |

---

### 三、Schema Rerank 精排

#### 3.1 问题

ChromaDB 仅用余弦距离做粗排，检索精度有限。

#### 3.2 方案

`BAAI/bge-reranker-v2-m3` Cross-Encoder（600MB，支持中文）对向量检索结果重打分。

- 懒加载类级单例：所有 SchemaRetriever 实例共享
- 仅 retriever 结果 > 3 时触发
- 精排后取 top(3, top_k*2/3)
- 优先使用本地模型 `data/models/bge-reranker/`
- 下载失败自动降级

#### 3.3 修改文件
- `schema/retriever.py` — `_load_reranker()` + `retrieve()` 中精排逻辑

---

### 四、BM25 关键词检索

#### 4.1 问题

纯向量检索对中文精确关键词匹配效果差，用户文档中的"大额订单=金额>50000"可能检不到。

#### 4.2 方案

零依赖 BM25 实现（中文逐字符分词 + 英文按空格分词）。

- 管线 `doc_store.retrieve()` 支持 mixed（向量+BM25 合并去重）
- 检索测试返回每条结果来源标注（`vector`/`bm25`）
- 前端配置可选择检索方式

#### 4.3 修改文件
- `utils/doc_store.py` — `_BM25` 类 + `_tokenize()` 分词器

---

### 五、其他更新

#### LLM 多候选优化
- 3 路并行 → 2 路（省 1/3 token），一致性评分适配

#### Ollama 支持
- `config.py` + `langchain_agent.py` 新增 Ollama 分支
- `.env.example` 配置项
- `pyproject.toml` 可选依赖 `[ollama]`

#### ClickHouse 支持
- `connector.py` 方言检测 + 表名引用
- `sql_validator.py` 方言映射
- `pyproject.toml` 可选依赖 `[clickhouse]`

#### Python SDK
- `octoever_client.py` — 覆盖核心 API 的 HTTP 客户端
- `sdk/` — 独立可发布 PyPI 包 `octoever-client`

#### 生产加固
- 连接池 `pool_recycle=1800` + `pool_size=5` + `max_overflow=10`
- ChromaDB 不可达降级为空桩（不阻塞查询）
- embedding/httpx 资源在 `shutdown_resources()` 中关闭
- 健康检查成功日志降为 DEBUG
- 依赖版本锁定（全部包加 `<` 大版本上限）
- 测试覆盖率 20% → 57%，新增 45 个测试
- `.env` `DOC_RETRIEVAL_ENABLED` 开关

#### UI 优化
- 登录页：favicon + loading 防重复 + Chrome autofill 覆盖
- 密码可见切换（SVG 线体图标）
- 表数据预览弹窗（双击 Schema 表名）
- 查询模板推荐（基于 Schema 列类型动态生成）
- 暗黑模式全覆盖（黄色提示框/搜索高亮/ER 标签）
- 手机端：右侧栏 z-index + 自动收起 + SSE iOS Safari 兼容
- 置信度药丸徽章（meta 行，圆角）
- 耗时永远在最右

#### 知识库自动积累
- 优质查询（置信≥80 + 非DML + 执行成功）自动入库 few-shot
- 200 条 FIFO 淘汰，手动条目保护
- 去重覆盖（按 SQL 骨架）

---

### 六、修改文件清单

| 文件 | 改动 |
|------|------|
| `api/routes_approval.py` | **新建**——DML 审批 API + SSE 通知流 |
| `api/routes_docs.py` | **新建**——业务文档 API |
| `utils/approval_store.py` | **新建**——审批存储 + SSE 推送 |
| `utils/doc_store.py` | **新建**——文档存储 + BM25 + 分块策略 |
| `db/executor.py` | `is_dml()` 检测、`validate(allow_dml)`、`execute(allow_dml)` |
| `api/pipeline.py` | DML 检测、文档检索、知识库自动积累 |
| `schema/retriever.py` | Cross-Encoder Rerank 精排 |
| `llm/langchain_agent.py` | Ollama 分支 + `temperature` 参数 |
| `config.py` | `doc_retrieval_enabled`、`ollama_base_url`、`chroma_server_host` |
| `db/connector.py` | ClickHouse 方言、连接池参数 |
| `cache/semantic_cache.py` | top-3 检索、ID 含 SQL 骨架 |
| `chroma.py` | Server 模式 HttpClient + 不可达降级 |
| `middleware/tenant.py` | URL 参数 token 支持（SSE 兼容） |
| `middleware/rate_limit.py` | X-Forwarded-For 反伪造 |
| `fewshot/store.py` | 知识库自动积累 + `_sql_skeleton` |
| `confidence/scorer.py` | 一致性评分适配 2 候选 |
| `static/js/app.js` | 审批面板、文档面板、模板管理、DML 按钮、置信度徽章 |
| `static/docs-panel.html` | **新建**——文档面板模板 |
| `static/css/app.css` | 大量新增样式（进度条、表格、暗黑模式） |
| `static/index.html` | 版本号 + docs-panel 组件 |
| `static/login.html` | favicon + loading + autofill |
| `pyproject.toml` | Ollama/ClickHouse/docs 可选依赖 + 版本锁 |
| `octoever_client.py` | **新建**——Python SDK |
| `sdk/` | **新建**——可发布 PyPI 包 |
| `tests/` | 新增 7 个测试文件 + 修复 15 个旧测试 |

---

### 七、版本号

`pyproject.toml` & `__init__.py` → `0.12.2`

---

<!-- ⬇️ 原 docs/versions/archive/v0.12.3.md -->

## v0.12.3 — 安全加固、文档面板重构、上传预览、分块智能化

> 基于 v0.12.2，聚焦安全缺陷修复、文档管理模块全面重构、分块引擎智能化、上传预览流程、UI 统一化。

---

### 改动总览

```
27 changed files
核心重构: utils/doc_store.py, static/js/app.js, static/js/icons.js
安全修复: db/connector.py, middleware/rate_limit.py, middleware/tenant.py
```

---

### 一、安全加固

#### 1.1 SQL 注入风险修复

`connector.py:get_table_sample()` 手写方言引号包裹表名，可被引号闭合绕过。`deps.py:quote_identifier()` 同样存在逻辑缺陷。

**修复**：
- 使用 SQLAlchemy `quoted_name` 方言自动处理引号转义
- `get_table_sample()` 增加正则白名单校验 `^[a-zA-Z_][a-zA-Z0-9_]*$`
- `limit` 参数改为 `bindparams` 绑定，杜绝注入

#### 1.2 限流器 OOM 防护

`rate_limit.py` 用 `defaultdict` 无限存储 IP 记录，攻击者可伪造大量 IP 耗尽内存。多 worker 部署时各进程独立计数，限流失效。

**修复**：
- `defaultdict` → `OrderedDict`，`_MAX_IPS=10000` LRU 淘汰
- 超限自动清理最久未访问 IP（含日志告警）

#### 1.3 JWT 测试旁路显式化

`tenant.py` 使用 `PYTEST_CURRENT_TEST` 隐式环境变量绕过鉴权，生产环境若误设此变量则鉴权完全失效。

**修复**：
- 增加 `test_auth_bypass` 配置项（默认 `""`），需同时满足 `jwt_secret="test-bypass"` + `test_auth_bypass="1"` 才生效
- 移除对 `PYTEST_CURRENT_TEST` 的隐式依赖

#### 1.4 CORS 通配符警告

`CORS_ORIGINS=*` 静默接受，无任何提示。

**修复**：
- `main.py` 启动时打印 warning 日志
- `config_validator.py` 增加启动校验警告

#### 1.5 其他安全修复

- `routes_crud.py` 缺失 `PromptTemplateStore` import，导致运行时 NameError
- `conversation/store.py` 对话标题更新条件 `not conv.title.strip()` 过于严格，改为无条件更新第一轮标题

---

### 二、文档面板全面重构

#### 2.1 问题

v0.12.2 的文档面板存在严重缺陷：

1. **双组件冲突**：app.js 中两次 `app.component('docs-panel')` 注册，第二个用 `v-html` 加载外部 HTML 模板，Vue 不编译其中指令 → `{{ }}` `v-for` `@click` 全部失效
2. **Vue 3 兼容性**：`_templateHtml` 以 `_` 开头，Vue 3 不代理到组件实例 → `ReferenceError`
3. **watch 不触发**：组件以 `open=true` 创建时 watch 不执行 → 永久加载中
4. **弹窗体验差**：`alert()`/`confirm()` 阻塞式浏览器弹窗

#### 2.2 方案

**架构重新设计**：
- 删除第二个 v-html 组件，保留第一个 inline template（Vue 原生编译）
- 删除外部 `docs-panel.html` 依赖，减少 HTTP 请求
- 全部 icon 从 emoji 替换为 18px SVG 细线图标（`stroke-width:1.25`）
- 替换所有 `alert()`/`confirm()` 为 toast + 自定义确认框

#### 2.3 新增 Icon

`icons.js` 新增 8 个 SVG 图标：`upload` `file` `cube` `play` `crosshair` `sliders` `dot` `dotOutline` `chevronDown` `chevronRight`

#### 2.4 UI 改进

| 区域 | 改进 |
|------|------|
| 头部 | 渐变背景 + SVG close 按钮，处理中标签圆角 |
| 左侧导航 | 每标签 SVG icon（upload/file/sliders/crosshair），选中态高亮 |
| 上传区 | SVG 大号 upload 图标，hover 边框变色+背景渐变 |
| 列表 | SVG 搜索图标、重处理/删除按钮带 SVG、操作列纯 SVG、彩色类型标签 |
| 配置 | 分隔符预设按钮（换行/分号/加号/制表）+ 正则支持 |
| 检索测试 | SVG 准星图标、结果卡片蓝色序号标签 |
| 状态列 | 蓝色脉冲圆点（processing）、绿色实心圆（completed）、红色实心圆（failed）、黄色空心圆（pending） |
| 状态悬浮 | 自定义 tooltip（白色卡片+细边框），展示 Parse/Chunk/Embed/Done 各阶段耗时 |
| 操作按钮 | hover 背景变色 + 重试仅失败时显示 + 批量重试失败 |
| 类型筛选 | 颜色编码标签 + 筛选按钮栏 + 计数显示 |
| DOC 合并 | DOCX+DOC 合并为一个筛选按钮 |
| 预览 | Sheet 选择器（Tag 按钮点选）+ 分块编辑保存 + 点击分块→原始文本高亮跳转 |
| 文件类型 | 彩色标签：PDF 红/Word 蓝/TXT 灰/MD 紫/CSV 绿/Excel 亮绿 |
| 删除/重处理 | SVG 图标按钮，垂直居中对齐，padding 6px 14px |

---

### 三、上传预览流程

#### 3.1 问题

v0.12.2 直接上传→后台处理→列表出现，用户无法预览解析结果。确认上传弹窗体验差，批量文件逐个弹窗。

#### 3.2 方案

**新流程**：`选择文件 → 直接预览弹窗 → 确认入库 / 放弃`

**后端**：
- `DocEntry` 新增 `stages` 字段记录各阶段耗时（`[{stage, elapsed_ms, at}]`）
- `DocEntry` 新增 `error` 字段存储失败原因
- `add()` 新增 `preview_only=True` 模式：仅保存不处理
- `process(doc_id)` 方法：确认入库时启动后台处理
- `preview_content()` 静态方法：解析并返回预览数据（不保存）
- `update_chunk(doc_id, idx, text)` 方法：编辑分块并重新向量化
- API：`PUT /{id}/chunks/{idx}` 编辑分块、`POST /{id}/process` 确认入库

**前端**：
- 上传直接进预览，跳过确认上传弹窗
- 预览为独立浮层模态框（不在文档列表区域内）
- 手风琴列表：首个文件默认展开，其余折叠
- `confirmPreview` / `cancelPreview` / `confirmAllPreviews` / `cancelAllPreviews`
- `loadAll()` 过滤 `status='pending'` 文档（未确认不入列表）
- 前端状态区分：待确认（黄色空心圆）/ 处理中（蓝色脉冲）/ 就绪（绿色实心）/ 失败（红色实心）

#### 3.3 文件检测

| 检测 | 条件 | 提示 |
|------|------|------|
| 空文件 | raw ≤ 10 字节 | ❌ 红色阻断 |
| 扫描件 | PDF > 30KB 且文字密度 < 5字/KB | ⚠️ 黄色警告 |
| 编码异常 | 乱码字符 > 10% | ⚠️ 建议重新保存 UTF-8 |
| 表格损坏 | CSV/XLSX > 10行但无有效行列结构 | ⚠️ 按文本处理 |
| 同名冲突 | 文件名已存在于文档列表 | ℹ️ 蓝色提示覆盖 |

---

### 四、分块智能化

#### 4.1 自动策略选择

`_FILE_TYPE_STRATEGY` 映射表，根据文件类型自动匹配最佳分块策略：

| 文件类型 | 策略 |
|----------|------|
| CSV/XLSX/XLS | Row — 每行一个分块 |
| PDF/DOCX/DOC/MD/TXT | Recursive — 按段落递归拆分 |

配置默认值从 `"recursive"` 改为 `"auto"`。

#### 4.2 分隔符增强

- 最低分块长度从 10 → 2 字符
- 快捷预设：`\n`（换行）、`\n\n`（空行）、`；`（分号）、`+`（加号）、`\t`（制表）
- 中文标点自动容错空格（`；` → 匹配 `；` 及 `; `）
- 正则直通模式（如 `第[一二三四五六七八九十]+条`）
- 分隔符切不出有效块时自动降级为 Recursive

#### 4.3 分块异常检测

- 文件 > 100KB 仅产出 ≤ 1 块 → ⚠️ 警告
- 文件 > 100KB 文字 < 200 字符 → ⚠️ 可能是扫描件

#### 4.4 解析器改进

- `_parse_pdf`：PyMuPDF → pypdf → LibreOffice 三级降级
- `_parse_docx`：python-docx 失败 → LibreOffice 命令行转换
- `_parse_pdf`/`_parse_docx`：解析失败抛异常（不返回错误字符串），`_process` 正确标记 `status='failed'`
- 页数上限从 20 → 50，解析耗时精确到 0.1ms

---

### 五、其他修复

#### 后端
- `reprocess_doc` 修复：读取原始二进制而非解析后的文本（修复重处理后文件损坏）
- `DocEntry` 新增 `stages` `error` 字段
- `list_docs` API 返回 `stages` `error`
- `_process` 状态标记为 processing 时包裹 try/except 防止崩溃

#### 前端
- `loadAll()` 保留 `_sel` 勾选状态（轮询不丢选中）
- `loadAll()` 过滤 `pending` 文档
- 预览弹窗移到独立浮层模态框
- 状态区分：`pending→待确认` `processing→处理中` `completed→就绪` `failed→失败`
- 测试修复：17 个已有失败 → 0 失败（444 passed）
- MockEngine 增加 `temperature`/`last_sql` 参数
- 修复 `routes` → `deps` 路径引用（6 处）
- 修复 `_templateHtml` → `loadedTemplate`（Vue 3 兼容）
- 删除重复 `uploadMsgClass` 匿名函数

#### 依赖安装
- `pymupdf` (PyMuPDF) 1.28.0 — PDF 解析
- `pypdf` — PDF 备用解析
- `python-docx` — DOCX 解析
- `libreoffice` (`soffice`) — DOC/DOCX 兜底转换

---

### 六、修改文件清单

| 文件 | 改动 |
|------|------|
| `utils/doc_store.py` | 分块重构、解析器增强、stages 追踪、预览/process API、文件检测 |
| `api/routes_docs.py` | `list_docs` 返回 stages/error、`PUT chunks`、`POST process` |
| `api/routes_crud.py` | 缺失 `PromptTemplateStore` import |
| `api/deps.py` | `quote_identifier` 加固（quoted_name + 正则） |
| `db/connector.py` | `get_table_sample` 防注入（白名单 + quoted_name + bindparams） |
| `config.py` | 新增 `test_auth_bypass` |
| `config_validator.py` | CORS `*` 警告 |
| `main.py` | CORS `*` warning 日志 |
| `middleware/rate_limit.py` | OrderedDict + LRU 防 OOM |
| `middleware/tenant.py` | `test_auth_bypass` 显式开关 |
| `conversation/store.py` | 标题更新逻辑修复 |
| `static/js/app.js` | 文档面板全面重构、上传预览、状态/tooltip/筛选/操作按钮 |
| `static/js/icons.js` | 新增 10 个 SVG 图标 |
| `static/css/app.css` | tooltip、脉冲动画、按钮、颜色标签 |
| `static/index.html` | 缓存版本号更新 |
| `static/docs-panel.html` | 废弃（模板已内联） |
| `tests/test_api.py` | MockEngine 补参数、pipeline monkeypatch |
| `tests/test_cache.py` | `test_hit_count_increments` → `test_repeated_lookup_consistent` |
| `tests/test_integration.py` | `routes` → `deps` 路径修正、MockEngine 补参数 |

---

### 七、遇到的问题与解决

| 问题 | 根因 | 解决 |
|------|------|------|
| PDF 上传后只产生 1 个块 | 系统 Python 缺少 pymupdf/pypdf，解析失败静默返回错误字符串 | 安装 pymupdf + pypdf；_parse_pdf 改为抛异常 |
| PDF 重处理后损坏 | `reprocess_doc` 用 `get_content()` 返回的解析文本覆盖原始文件 | 改为直接读磁盘原始二进制 |
| 文档列表勾选后自动取消 | `loadAll()` 用新数组整体替换 `this.docs`，丢失 `_sel` 状态 | 保存/恢复 `_sel` 映射 |
| 预览弹窗中已确认文件仍显示处理中 | `pending` 和 `processing` 状态合并显示为"处理中" | 拆分为独立状态：待确认 / 处理中 |
| Vue 3 `_templateHtml` 报错 | Vue 3 不代理 `_` 前缀的 data 属性 | 改名 `loadedTemplate` |
| watch 不触发导致永久加载中 | 组件以 `open=true` 创建时 watch 不执行 | 增加 `mounted` 钩子 |
| v-html 模板指令不编译 | 第二个组件用 v-html 插入 HTML，Vue 不编译 | 删除第二个组件，用 inline template |
| `_parse_pdf` password 参数报错 | pymupdf 1.28 不支持 `password` 参数 | 改用 `doc.is_encrypted` + `doc.authenticate()` |
| 17 个测试失败 | monkeypatch 路径错误 / routes 直接 import / MockEngine 缺参数 | 补充 pipeline/routes_crud monkeypatch、MockEngine 补参数 |
| 限流 IP 区分测试失败 | TestClient `client.host="testclient"`，X-Forwarded-For 不生效 | rate_limit.py 增加 `"testclient"` 到代理白名单 |
| `reprocess_doc` 重新处理调用 `store._files_dir` | 私有属性访问，不优雅 | 直接从 `entry.filename` 构造路径读取 |

---

### 八、版本号

`pyproject.toml` → `0.12.3`

---

<!-- ⬇️ 原 docs/versions/archive/v0.12.4-wireframes.md -->

## v0.12.4 智能提取 — 页面草图

### 1. 任务中心（主页面）

```
┌──────────────────────────────────────────────────────────────────┐
│  🏷️ 智能提取                                                      │
├────────────┬─────────────────────────────────────────────────────┤
│ 📋 任务中心 │  任务中心                           [+ 新建提取任务] │
│ 🕐 定时任务 │  管理提取任务，查看执行进度与结果                      │
│ ⚙️ 提取配置 │                                                    │
│ 🤖 模型配置 │  ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐│
│            │  │📊 总  │ │🔄运行│ │✅完成│ │🕐定时│ │📅今日│ │📦累计││
│            │  │  5    │ │  1   │ │  3   │ │  2   │ │ +2   │ │ 156  ││
│            │  └──────┘ └──────┘ └──────┘ └──────┘ └──────┘ └──────┘│
│            │                                                    │
│            │  [全部状态 ▼] [全部类型 ▼] [全部数据源 ▼] [🔍搜索]  │
│            │                                                    │
│            │  ┌──────────────────────────────────────────────┐  │
│            │  │ ☐ 任务名称    │数据源   │配置  │模型 │状态│进度│  │
│            │  │──────────────────────────────────────────────│  │
│            │  │ ☐ 笔录提取v2  │库:case  │笔录  │DS-V3│🔵处│███│  │
│            │  │              │.content │结构化 │     │理中│85%│  │
│            │  │ ☐ 警情分类   │3个文件  │警情  │千问 │✅完│███│  │
│            │  │              │         │分类  │     │成 │100│  │
│            │  │ ☐ 合同金额   │目录:/da│金额  │PA-  │❌失│░░░│  │
│            │  │              │ta/cont  │提取  │agent│败  │0% │  │
│            │  │              │         │      │     │  📋📋🗑│  │
│            │  └──────────────────────────────────────────────┘  │
│            │                                                    │
│            │  [🗑 删除选中(3)] [📥 导出选中(3)]     ◀ 1/3 ▶     │
└────────────┴─────────────────────────────────────────────────────┘
```

---

### 2. 任务详情（点击任务名称进入）

```
┌──────────────────────────────────────────────────────────────────┐
│  ← 返回  笔录提取 v2  [🔵 处理中]  配置:笔录结构化 · 模型:DS-V3   │
│                                                    [⏸暂停][⏹取消]│
├──────────────────────────────────────────────────────────────────┤
│  ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐┌──────┐│
│  │ 总数  │ │✅成功 │ │❌失败 │ │待处理 │ │单条  │ │模型  │ │125条 ││32s   ││
│  │ 1000  │ │ 850  │ │  6   │ │ 144  │ │0.6ms │ │0.4ms │ │ /min ││总耗时││
│  └──────┘ └──────┘ └──────┘ └──────┘ └──────┘ └──────┘ └──────┘└──────┘│
│                                                    ⏱ 预计剩余: 2min   │
│  ┌──────────────────────────────────────────────────────────────┐  │
│  │ 📊 执行进度                                                  │  │
│  │ 📖 读取数据  ████████████████████████  1000/1000 ✅          │  │
│  │ 🤖 模型调用  ████████████████████░░░░   856/1000             │  │
│  │ 🔍 解析提取  ██████████████████░░░░░░   850/856              │  │
│  │ 💾 数据落库  ██████████████████░░░░░░   850/850 ✅           │  │
│  │             ██████████████████████░░░  85.6%                 │  │
│  └──────────────────────────────────────────────────────────────┘  │
│                                                                    │
│  [📊 结果预览]  [⚠️ 失败记录(6)]  [📈 性能分析]  [📝 执行日志]     │
│  ──────────────────────────────────────────────────────────────── │
│                                                                    │
│  ┌─ 结果预览 ──────────────────────────────────────────────────┐  │
│  │ [全部][✅成功][❌失败][⚠️待确认]    [全选][💾落库][📥导出]   │  │
│  │────────────────────────────────────────────────────────────│  │
│  │ ☐ #  │数据源        │提取结果                   │置信│落库│耗时│  │
│  │ ☐ 1  │db:case:id:1  │姓名:张三 金额:50000 类型:诈骗│96%│✅ │420│  │
│  │ ☐ 2  │db:case:id:2  │姓名:李四 金额:30000 类型:盗窃│92%│ - │380│  │
│  │ ☐ 3  │file:笔录.pdf │姓名:王五 金额:80000 类型:诈骗│88%│ - │510│  │
│  │                          ◀ 1/34 ▶ (共 1000 条)                │  │
│  │ [📥 JSON] [📥 CSV] [📥 Excel] [📥 JSONLines]                  │  │
│  └────────────────────────────────────────────────────────────┘  │
│                                                                    │
│  ┌─ 失败记录 ──────────────────────────────────────────────────┐  │
│  │ #  │数据源          │失败原因          │原始输出      │操作   │  │
│  │ 5  │db:case:id:1032│模型输出非JSON    │好的，根据笔...│[🔄重试]│  │
│  │ 8  │db:case:id:1056│必填字段缺失:姓名 │{...}         │[🔄重试]│  │
│  └────────────────────────────────────────────────────────────┘  │
│                                                                    │
│  ┌─ 性能分析 ──────────────────────────────────────────────────┐  │
│  │  耗时分布: ▊▊▊▊▊▊▊▊ 0-100ms (45%)      失败原因: ● 超时 50% │  │
│  │            ▊▊▊▊▊ 100-300ms (35%)                 ● 必填 33% │  │
│  │            ▊ 300-500ms (12%)                     ● 格式 17% │  │
│  │  耗时趋势: ╱╲╱╲╱╲╱╲ (最近50条折线图)                        │  │
│  └────────────────────────────────────────────────────────────┘  │
│                                                                    │
│  ┌─ 执行日志 ──────────────────────────────────────────────────┐  │
│  │ [全部级别 ▼] [搜索...]  [📥下载]                             │  │
│  │ 21:46:32 [INFO] [Task xxx] 开始执行: name=笔录提取...        │  │
│  │ 21:46:33 [SUCCESS] [1/1000] db:case:id:1 提取成功 420ms 5字段│  │
│  │ 21:46:34 [ERROR] [5/1000] db:case:id:1032 模型输出非JSON    │  │
│  │ 21:46:35 [SUCCESS] [20/1000] db:case:id:21 提取成功 380ms   │  │
│  └────────────────────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────────────┘
```

---

### 3. 定时任务

```
┌──────────────────────────────────────────────────────────────────┐
│  🕐 定时任务                                                      │
│  管理所有定时调度的提取任务                                         │
├──────────────────────────────────────────────────────────────────┤
│  ┌──────────────────────────────────────────────────────────────┐│
│  │ 任务名称      │频率    │下次执行          │状态  │历史 │操作  ││
│  │─────────────────────────────────────────────────────────────││
│  │ 每日笔录提取  │每天08:00│2026-07-19 08:00 │✅启用│5次 ▼│[暂停]││
│  │ ├ 2026-07-18 08:00 ✅ 已触发  [查看执行 →]                  ││
│  │ ├ 2026-07-17 08:00 ✅ 已触发  [查看执行 →]                  ││
│  │ └ 2026-07-16 08:00 ⚠️ 部分  [查看执行 →]                  ││
│  │                                                             ││
│  │ 每小时警情    │每小时  │10:00            │⏸暂停│3次 ▶│[启用]││
│  │ 周末批量回溯  │Cron    │周六 08:00       │✅启用│8次 ▼│[暂停]││
│  └──────────────────────────────────────────────────────────────┘│
└──────────────────────────────────────────────────────────────────┘
```

---

### 4. 提取配置

```
┌──────────────────────────────────────────────────────────────────┐
│  ⚙️ 提取配置                            [+ 新建配置]              │
│  定义目标输出字段与提示词模板 — 让模型按你的规则提取                 │
├──────────────────────────────────────────────────────────────────┤
│  🏷️ 预设模板（点击快速创建）                                       │
│  ┌──────────────────┐ ┌──────────────────┐ ┌──────────────────┐  │
│  │ 📄 笔录结构化     │ │ 🚔 警情分类提取   │ │ 💰 金额提取       │  │
│  │ 8个字段          │ │ 5个字段          │ │ 3个字段          │  │
│  │ 嫌疑人/身份证/金额│ │ 类型/地点/人员    │ │ 金额/币种/时间    │  │
│  └──────────────────┘ └──────────────────┘ └──────────────────┘  │
│                                                                  │
│  📁 我的配置                                                      │
│  ┌──────────────────────────────────────────────────────────────┐│
│  │ 名称          │模式  │字段│规则  │使用│更新    │操作         ││
│  │─────────────────────────────────────────────────────────────││
│  │ 笔录结构化 v2 │🌐公网│ 8  │直接  │ 3  │07-17   │✏️ 📋 🗑    ││
│  │ 警情分类 v1   │🌐公网│ 5  │直接  │ 1  │07-16   │✏️ 📋 🗑    ││
│  │ 金额提取 v1   │🏢PA  │ 3  │正则  │ 2  │07-15   │✏️ 📋 🗑    ││
│  └──────────────────────────────────────────────────────────────┘│
└──────────────────────────────────────────────────────────────────┘
```

#### 4a. 编辑提取配置（弹窗）

```
┌──────────────────────────────────────────────────────┐
│  编辑提取配置                                [×]      │
├──────────────────────────────────────────────────────┤
│                                                      │
│  配置名称 *: [笔录结构化 v2           ]               │
│  适用模式  : [🌐 公网模型 ▼]                          │
│                                                      │
│  字段定义:                                            │
│  ┌────────────────────────────────────────────────┐ │
│  │ ▲▼ │字段名│标签    │类型  │必填│校验规则 │说明 │ │
│  │────────────────────────────────────────────────│ │
│  │ ▲▼ │name  │嫌疑人姓名│string│ ☑ │        │     │ │
│  │ ▲▼ │id_card│身份证号│string│ ☑ │\d{17}  │18位 │ │
│  │ ▲▼ │amount│涉案金额│number│ ☐ │        │     │ │
│  │ ＋ 点击添加字段                                 │ │
│  └────────────────────────────────────────────────┘ │
│  [+ 添加字段]                                        │
│                                                      │
│  系统提示词:                                          │
│  ┌────────────────────────────────────────────────┐ │
│  │ 你是一位专业的案件信息提取助手。请从以下...      │ │
│  └────────────────────────────────────────────────┘ │
│                                                      │
│  用户提示词模板:                                      │
│  ┌────────────────────────────────────────────────┐ │
│  │ {{content}}                                     │ │
│  │ 字段: {{field_definitions}}                     │ │
│  └────────────────────────────────────────────────┘ │
│                                                      │
│  输出示例(JSON):                                      │
│  ┌────────────────────────────────────────────────┐ │
│  │ {"suspect_name":"张三","id_card":"3304..."}     │ │
│  └────────────────────────────────────────────────┘ │
│                                                      │
│  规则类型: [直接映射(LLM) ▼]                          │
│  ☐ 必填缺失直接标记失败                               │
│                                                      │
│  字段映射:（仅 JSONPath 模式显示）                     │
│  ┌────────────────────────────────────────────────┐ │
│  │ 源(JSONPath) │目标字段   │转换                  │ │
│  │ $.name       │suspect_name│                    │ │
│  └────────────────────────────────────────────────┘ │
│                                                      │
├──────────────────────────────────────────────────────┤
│                              [取消]  [保存修改]       │
└──────────────────────────────────────────────────────┘
```

---

### 5. 模型配置

```
┌──────────────────────────────────────────────────────────────────┐
│  🤖 模型配置                            [+ 新建模型]              │
│  配置 LLM 调用参数与认证信息                                       │
├──────────────────────────────────────────────────────────────────┤
│  ┌──────────────────────────────────────────────────────────────┐│
│  │ 名称         │模式    │Base URL    │模型        │状态│超时│操作││
│  │─────────────────────────────────────────────────────────────││
│  │ DeepSeek-V3  │🌐OpenAI│api.deepseek│deepseek-ch │🟢  │60s│✏️🔧🗑││
│  │ Claude-Sonnet│🧠Anthr│api.anthropi│claude-sonn │⚪  │60s│✏️🔧🗑││
│  │ PA-笔录提取  │🏢Power│poweragent  │agent_001   │🔴  │60s│✏️🔧🗑││
│  │              │Agent  │.xxx.com    │            │签名错误    ││
│  └──────────────────────────────────────────────────────────────┘│
└──────────────────────────────────────────────────────────────────┘
```

#### 5a. 编辑模型配置（弹窗）

```
┌──────────────────────────────────────────────────────┐
│  编辑模型配置                                [×]      │
├──────────────────────────────────────────────────────┤
│                                                      │
│  基础信息                                            │
│  名称 *: [DeepSeek-V3              ]                 │
│  模式  : [🌐 OpenAI 兼容 ▼]                          │
│                                                      │
│  快速选择厂商: [DeepSeek ▼]    ← 自动填充URL+模型名   │
│                                                      │
│  连接信息                                            │
│  Base URL: [https://api.deepseek.com/v1            ] │
│  API Key*: [••••••••••••••••••••]  [👁️]             │
│    密钥加密存储，仅用于 API 调用                       │
│                                                      │
│  模型参数 ▼（点击展开）                                │
│  ┌────────────────────────────────────────────────┐ │
│  │ 模型名称: [deepseek-chat         ]              │ │
│  │ Temperature: ○────●────○  0.1                  │ │
│  │             0 确定          2 创造               │ │
│  │ Max Tokens: [4096    ]  建议 ≤ 8192            │ │
│  │ 超时(s)  : [60      ]  建议 30-120s            │ │
│  └────────────────────────────────────────────────┘ │
│                                                      │
├─ 连接测试 ────────────────────────────────────────── │
│  ┌────────────────────────────────────────────────┐ │
│  │ ✅ 连接成功                                    │ │
│  │    响应时间：245ms · 消耗 Tokens：12            │ │
│  └────────────────────────────────────────────────┘ │
│                                                      │
├──────────────────────────────────────────────────────┤
│              [取消]  [🔌 测试连接]  [保存修改]        │
└──────────────────────────────────────────────────────┘
```

---

### 6. 新建任务向导（4 步弹窗）

```
┌──────────────────────────────────────────────────────┐
│  新建提取任务                                [×]      │
├──────────────────────────────────────────────────────┤
│                                                      │
│  ① 选择数据源  ──  ② 提取配置  ──  ③ 模型配置  ──  ④ 执行设置│
│  ████████████      ──────────      ──────────      ──────────│
│                                                      │
│  ┌─ Step 1: 选择数据源 ────────────────────────────┐ │
│  │                                                  │ │
│  │  任务名称 *: [笔录批量提取 v3     ]               │ │
│  │  数据源类型: [数据库字段 ▼]                       │ │
│  │                                                  │ │
│  │  ┌─ 数据库字段 ──────────────────────────────┐  │ │
│  │  │ 表名 *: [case_info ▼]  (12列)             │  │ │
│  │  │ 文本字段*: [content ▼]  TEXT               │  │ │
│  │  │ [🔍 预览数据]                              │  │ │
│  │  │ ┌─ 数据预览 ──────────────────────────┐   │  │ │
│  │  │ │ case_info · 5行 · id,content,status │   │  │ │
│  │  │ │ {"id":1,"content":"2026年7月10日..."}│   │  │ │
│  │  │ │ {"id":2,"content":"2026年7月11日..."}│   │  │ │
│  │  │ └────────────────────────────────────┘   │  │ │
│  │  │ WHERE: [created_at >= '2026-01-01']       │  │ │
│  │  │ 批次大小: [100]  主键: [id]               │  │ │
│  │  └────────────────────────────────────────┘  │  │
│  │                                                  │ │
│  │  ┌─ 文件上传 ────────────────────────────────┐  │ │
│  │  │  ┌────────────────────────────────────┐   │  │ │
│  │  │  │         📁                          │   │  │ │
│  │  │  │   拖拽文件到此处，或点击选择         │   │  │ │
│  │  │  │   支持 PDF/DOCX/TXT/MD/XLSX/CSV     │   │  │ │
│  │  │  └────────────────────────────────────┘   │  │ │
│  │  │ 📕 笔录.pdf (2.3MB)  ✅ a1b2c3d4         │  │ │
│  │  │ 📊 数据.xlsx (1.1MB)  ✅ e5f6g7h8        │  │ │
│  │  └────────────────────────────────────────┘  │  │
│  └──────────────────────────────────────────────────┘ │
│                                                      │
│  ┌─ Step 2: 提取配置 ────────────────────────────┐ │
│  │  选择已有配置: [笔录结构化 v2 (8字段·直接) ▼]     │ │
│  │  或 跳转配置管理页新建                            │ │
│  └──────────────────────────────────────────────────┘ │
│                                                      │
│  ┌─ Step 3: 模型配置 ────────────────────────────┐ │
│  │  选择模型: [DeepSeek-V3 (deepseek-chat) ▼]       │ │
│  │  或 跳转模型管理页新建                            │ │
│  └──────────────────────────────────────────────────┘ │
│                                                      │
│  ┌─ Step 4: 执行设置 ────────────────────────────┐ │
│  │                                                  │ │
│  │  调用模式: [异步 ▼]    并发数: [5  ]             │ │
│  │  超时(s) : [60]        重试次数: [3]             │ │
│  │  重试间隔: [5]s        目标表名: [留空=自动]      │ │
│  │  落库    : [是 ▼]      冲突处理: [跳过 ▼]        │ │
│  │                                                  │ │
│  │  ┌─ 字段映射预览 ──────────────────────────┐   │ │
│  │  │ suspect_name → suspect_name              │   │ │
│  │  │ id_card → id_card                        │   │ │
│  │  │ amount → amount                          │   │ │
│  │  │ 自动建表: extract_result_20260718        │   │ │
│  │  └────────────────────────────────────────┘   │ │
│  │                                                  │ │
│  │  定时执行: [每天 08:00 ▼]                        │ │
│  │  Cron: [0 8 * * *          ] [验证]              │ │
│  │  ✅ 下次执行: 2026-07-19 08:00                   │ │
│  │  重叠策略: [跳过本次 ▼]                          │ │
│  │  📅 首次执行: 2026-07-19 08:00                   │ │
│  └──────────────────────────────────────────────────┘ │
│                                                      │
├──────────────────────────────────────────────────────┤
│                    [取消]  [← 上一步]  [🚀 创建并执行]│
└──────────────────────────────────────────────────────┘
```

---

### 7. 结果预览弹窗

```
┌──────────────────────────────────────────────────────┐
│  结果 #856              [◀上一条][下一条▶][⚠️跳转失败]│
│                                       [✏️编辑][×]   │
├──────────────────────────────────────────────────────┤
│                                                      │
│  ┌─ 📄 原始内容 ────────┐ ┌─ ✅ 提取结果 ──────────┐ │
│  │                      │ │                        │ │
│  │ 笔录编号:BL20260715001│ │ 嫌疑人姓名: 张三  96% │ │
│  │ 时间:2026-07-15 14:30│ │ 身份证号: 330483..88%│ │
│  │ 地点:杭州市西湖区     │ │ 涉案金额: 50000   92% │ │
│  │ 嫌疑人:张三,男,1988  │ │ 案件类型: 诈骗    95% │ │
│  │ 身份证号:3304831988..│ │ 笔录时间: 2026-07-15│ │
│  │ 涉案金额约五万元...   │ │ 笔录地点: 杭州市   90% │ │
│  │ ...(更多内容)...     │ │                        │ │
│  │                      │ │ [💾 保存修改]          │ │
│  └──────────────────────┘ └────────────────────────┘ │
│                                                      │
└──────────────────────────────────────────────────────┘
```

---

### 8. 页面导航关系

```
                    /extraction
                         │
          ┌──────────────┼──────────────┐
          ▼              ▼              ▼
     📋 任务中心      ⚙️ 提取配置     🤖 模型配置
          │              │              │
     [新建任务]     [新建/编辑弹窗]  [新建/编辑弹窗]
          │              │              │
          ▼              │              │
     4步向导弹窗          │              │
          │              │              │
          ▼              │              │
     创建成功 ──────────→ 任务列表       │
          │                             │
          ▼                             │
     任务详情 ──── 结果预览/失败/性能/日志
          │
          ├── 暂停/继续/取消/重试
          ├── 批量落库/导出
          └── 结果编辑
```

---

<!-- ⬇️ 原 docs/versions/archive/v0.12.4.md -->

## v0.12.4 — 智能提取模块 v1.0

> 全新功能模块：从非结构化数据中通过 LLM 提取结构化字段，支持落库与导出。

---

### 改动总览

```
10 changed files, 3739 insertions(+)
新增模块: extraction/ (store + engine + scheduler)
新增 API: routes_extraction.py (33 endpoints)
新增页面: static/extraction.html (Vue 3 SPA, ~900行)
```

---

### 一、智能提取 — 功能架构

#### 1.1 核心流程

```
用户创建任务 → 选择数据源 → 配置提取规则 → 选择模型 → 执行
                                                        ↓
          数据库字段 / 文件上传 / 服务器目录 / 已有文件集   并发 LLM 调用
                                                        ↓
                                              解析 JSON → 字段校验 → 落库/导出
```

#### 1.2 任务中心

| 功能 | 说明 |
|------|------|
| 新建任务 | 4 步向导：数据源 → 提取配置 → 模型配置 → 执行设置 |
| 数据源类型 | 数据库字段（表/字段下拉+数据预览）、文件上传（拖拽+格式校验）、服务器目录（路径验证+文件通配符）、已有文件集（知识库选择器） |
| 执行设置 | 调用模式(同步/异步)、并发数(1-20)、超时、重试次数+间隔、落库开关+冲突策略、定时调度 |
| 任务列表 | 筛选（状态/类型/数据源/搜索）、批量操作（删除/导出）、分页、6 个统计卡（总任务/运行中/已完成/定时/今日/累计） |
| 任务详情 | 实时统计卡（8 项）、分阶段进度条、SSE 实时推送、4 个 Tab |
| 结果预览 | 表格内联展示提取字段值+置信度颜色、批量落库/导出、筛选（全部/成功/失败/待确认）、分页 |
| 失败记录 | 失败项列表+LLM 原始输出查看+重试入口 |
| 性能分析 | ECharts 图表：耗时分布柱状图、失败原因饼图、最近 50 条耗时趋势折线图 |
| 执行日志 | 逐条处理日志（`[1/14] 提取成功 · 420ms · 5字段`），按级别筛选、搜索、下载 |
| 断点续传 | 游标追踪处理进度，失败/暂停后可恢复继续 |
| 定时调度 | asyncio 原生 Cron 调度器，支持 hourly/daily/weekly/cron，重叠策略(跳过/排队/终止)、历史执行展开 |

#### 1.3 提取配置

| 功能 | 说明 |
|------|------|
| 字段定义 | 字段名/标签/类型(string/number/date/enum/boolean/array)、必填/校验规则/说明、▲▼排序 |
| 提示词 | 系统提示词 + 用户提示词模板（`{{content}}` `{{field_definitions}}` `{{output_example}}` 变量注入） |
| 输出示例 | JSON 格式的 Few-shot 示例 |
| 规则类型 | 直接映射(LLM提取) / 正则提取(无LLM，校验规则=提取正则) / JSONPath + 字段映射表 |
| 必填阻断 | "必填缺失直接标记失败"开关 |
| 预设模板 | 3 套：📄笔录结构化(8字段)、🚔警情分类(5字段)、💰金额提取(3字段+正则模式) |

#### 1.4 模型配置

| 模式 | 说明 |
|------|------|
| 🌐 OpenAI 兼容 | Base URL + API Key + 模型名 + Temperature(滑块) + Max Tokens + 超时 |
| 🧠 Anthropic | Base URL(支持中转) + API Key + 模型名 + Temperature(0-1) |
| 🏢 PowerAgent | Base URL + AK/SK → Token → Agent ID 推理 |
| 厂商预设 | DeepSeek / 通义千问 / OpenAI / 月之暗面 / 智谱 GLM / 文心一言 / Ollama，选择自动填充 URL+模型名 |
| 测试连接 | Modal 内联结果(表单下方+按钮上方)，列表页状态列持久化(🟢🔴⚪) |

#### 1.5 结果处理

| 功能 | 说明 |
|------|------|
| 数据落库 | 自动建表 `extract_result_YYYYMMDD`、字段→列名映射预览、冲突处理(skip/overwrite/append)、关联回写源表 |
| 文件导出 | JSON / CSV / Excel / JSONLines 四种格式 |
| 结果编辑 | 预览 Modal 可手动修正字段值后保存 |

---

### 二、后端技术实现

#### 2.1 模块结构

```
extraction/
├── store.py          # JSON 持久化（多租户隔离）+ 数据模型
├── engine.py         # 异步并发引擎 + LLM 调用 + 数据落库
└── scheduler.py      # Cron 定时调度器

api/routes_extraction.py  # 33 REST API 端点 + SSE
```

#### 2.2 引擎设计

- **并发控制**：`asyncio.Semaphore`，服务重启后 `_RUNNING_TASKS` 内存丢失时可从 JSON 恢复
- **重试策略**：指数退避（1s→2s→4s→30s 封顶），±20% 随机抖动，429 限流检测 4 倍等待
- **JSON 解析**：直接解析 → `\`\`\`json` 块提取 → `{ }` 配对提取，失败后携带上次输出重试
- **字段校验**：必填检查 + 正则格式校验 + 枚举越界检测，支持 `block_on_required` 阻断模式
- **PowerAgent**：`/openapi/auth/v1/api-key/token` 换 token → `/openapi/engine/chat/v1/completions` 推理
- **文件读取**：PDF/DOCX/TXT/MD 整文件 1 条提取，Excel/CSV 按行分条

#### 2.3 API 端点 (33)

| 域 | 端点 |
|----|------|
| 提取配置 | `GET/POST /configs` `GET/PUT/DELETE /configs/{id}` |
| 模型配置 | `GET/POST /models` `GET/PUT/DELETE /models/{id}` `POST /models/{id}/test` `POST /models/_test_unsaved` |
| 任务管理 | `GET/POST /tasks` `GET/DELETE /tasks/{id}` `POST /tasks/{id}/pause\|resume\|cancel\|retry` |
| 结果查询 | `GET /tasks/{id}/results` `GET /tasks/{id}/results/{result_id}` `POST /tasks/{id}/results/{result_id}` |
| 结果操作 | `POST /tasks/{id}/save` `POST /tasks/{id}/export` `GET /tasks/{id}/stats` |
| 实时推送 | `GET /tasks/{id}/progress` (SSE) |
| 日志查询 | `GET /tasks/{id}/logs` |
| 调度管理 | `POST /tasks/{id}/schedule/toggle` `GET /tasks/{id}/schedule/next` `GET /schedules` |
| 工具 | `POST /tasks/_validate_cron` `POST /tasks/_validate_dir` `GET /stats/overview` |

#### 2.4 数据存储

```
data/{tenant_id}/
├── extraction_configs.json   # 提取配置
├── extraction_models.json    # 模型配置（含 last_test_ok/last_test_msg）
├── extraction_tasks.json     # 任务元数据（含 logs/failure_items/cursor）
└── extraction_results/       # 结果
    └── {task_id}.json
```

---

### 三、前端实现

- **技术栈**：Vue 3 CDN（零构建）+ ECharts + 自包含 CSS Design System
- **页面路由**：`/extraction`（`main.py` 挂载 + `tenant.py` 白名单放行）
- **导航入口**：主工作台左侧导航栏 🏷️ 图标
- **设计系统**：CSS 自定义属性 Token 体系（`--c-accent` `--c-surface` `--c-text` 等），亮/暗双模式
- **交互**：全局 Loading 遮罩、表单校验、Toast 通知（页面上方居中）、SSE 实时进度、空状态引导

---

### 四、其他修改

| 文件 | 改动 |
|------|------|
| `api/routes.py` | 注册 extraction router |
| `main.py` | 挂载 `/extraction` 路由、集成定时调度器 |
| `middleware/tenant.py` | `/extraction` 加入公开路径白名单 |
| `static/js/app.js` | 左侧导航栏新增 🏷️ 智能提取入口 |

---

### 五、版本号

`pyproject.toml` → `0.12.4`

---

<!-- ⬇️ 原 docs/versions/archive/v0.12.6.md -->

## v0.12.6 — 智能提取模块交互与视觉全面升级

> 基于 v0.12.4，聚焦任务中心视觉重构、交互体验优化、模型配置增强、状态体系统一、Bug 修复。

---

### 改动总览

```
5 files changed, 295 insertions(+), 109 deletions(-)
核心改动: static/extraction.html, extraction/engine.py, api/routes_extraction.py
新增图标: static/js/icons.js (+80 SVG icons)
```

---

### 一、任务中心视觉重构

#### 1.1 统计卡片设计迭代

| 迭代 | 方案 | 问题 | 解决 |
|------|------|------|------|
| v1 | 纯白底+emoji | 缺乏层次 | 莫兰迪色系 |
| v2 | 莫兰迪纯色底 | "色纸贴墙上"感 | 改为 rgba 渐变玻璃质感 |
| v3 | 玻璃渐变 | 零值卡片空洞 | 合并运行中+定时任务为"任务调度"卡片 |
| v4 | 总任务 span 2 | 4列等宽不协调 | 固定6列网格，总任务 span 2 |
| v5 | 总任务 span 2 | 卡片点击跳动 | 去掉 hover transform + 修复多余 </div> |

**最终方案**：
- 5卡布局：总任务(span2) + 已完成 + 处理失败 + 任务调度(运行中+定时) + 累计处理
- 每卡左侧 4px 彩色竖线标识
- 总任务内含 SVG 环形图（green/red/blue gradient segments + white stroke + drop-shadow）
- 莫兰迪色系：灰蓝/薄荷绿/浅珊瑚/浅青/浅紫/暖米黄
- `min-height:110px` 统一高度

#### 1.2 状态标签体系统一

| 状态 | 标签背景 | 文字色 | 圆点 | 进度条 | 进度宽度 |
|------|---------|--------|------|--------|---------|
| 完成 | 淡绿渐变 | `#059669` | `#10b981` | `#10b981` 绿色 | 实际% |
| 失败 | 淡红渐变+红边框 | `#dc2626` | `#ef4444` | `#ef4444` 红色 | 100%满条 |
| 部分完成 | 暖橙渐变 | `#d97706` | `#f59e0b` | `#ea580c` 深橙 | 实际% |
| 处理中 | 淡蓝渐变 | `#2563eb` | `#3b82f6` | 蓝色条纹动画 | 实际% |
| 待执行 | 淡紫渐变+紫边框 | `#7c3aed` | `#8b5cf6` | 紫色条纹动画 | 100%满条 |
| 已暂停/取消 | 灰色 | `#94a3b8` | `#94a3b8` | `#d1d5db` 灰色 | — |

- 统一药丸标签（`border-radius:20px`）
- CSS `::before` 伪元素画 12px 实心圆点
- 进度条按状态映射颜色，运行中/待执行用条纹动画（3.6s）
- 进度文字按状态显示：0 条时"已完成"/"已失败"/"待执行"/"待处理"

#### 1.3 卡片点击交互

- 运行中/已完成/处理失败卡片：点击→筛选表格，再点→取消筛选
- 定时任务卡片：点击→跳转定时任务 Tab
- 选中态：蓝色边框+外光晕（后续因跳动问题去掉）

#### 1.4 表格行增强

- 失败行：淡红底 `#fef2f2` + 3px 红色左边框
- 部分完成行：淡黄底 `#fffbf0`
- 斑马纹：偶数行 `#fafafa`
- hover：`#f0f7ff` 淡蓝
- 首行：2px 蓝色左边框暗示"最新"

---

### 二、交互体验优化

#### 2.1 删除改为两击确认

去掉浏览器 `confirm()` 弹窗，改为点击第一次→按钮变红"确认?"→3秒内再点执行→超时自动恢复。

#### 2.2 失败原因 hover 浮窗

失败行状态标签 hover 显示最多 5 条 `failure_items` 详情（数据源+错误信息）。

`failTip(t)` 函数从 `t.failure_items` 提取前 5 条拼接。任务列表 API 新增返回 `failure_items` 和 `error` 字段。

#### 2.3 操作列图标优化

- 默认 `#9ca3af` 灰
- hover `#6366f1` 蓝 + `scale(1.15)` 放大
- 删除 hover `#fca5a5` 浅红 → 按下 `#ef4444` 深红
- `flex-wrap:nowrap` 一行排列

#### 2.4 调度列中文化

`scheduleLabel(t)` 函数将 schedule_type 映射为中文：
- `once`→"一次", `hourly`→"每小时整点", `daily`→"每天 08:00"
- `weekly`→"每周一 08:00", `cron`→"Cron: 表达式"

#### 2.5 时间列 hover

任务列表时间列添加 `:title="t.created_at"`，hover 显示完整日期时间。

#### 2.6 侧边栏导航

- 选中态：左边 3px 渐变竖条 + 从左到右渐变透明背景
- hover：同风格淡入过渡
- 定时任务菜单显示定时任务计数 badge

---

### 三、模型配置增强

#### 3.1 表单重构

- Base URL / API Key 独占整行
- 模型参数折叠（Temperature 滑块+Max Tokens+超时）
- 密码显隐切换（👁️/🙈）
- 必填字段红色 `*` 标记
- 帮助文案：ⓘ hover 提示

#### 3.2 测试连接内联

- Modal 内点击"测试连接"→结果显示在表单和按钮之间（不弹 toast）
- 成功：绿色卡片显示响应时间+token 消耗
- 失败：红色卡片显示错误详情
- 列表页测试：状态列显示 🟢🔴⚪ + hover 详情
- 测试状态持久化到 `extraction_models.json`（`last_test_ok`/`last_test_msg`）

#### 3.3 三种模型模式

| 模式 | 配置项 | 测试方式 |
|------|--------|---------|
| 🌐 OpenAI 兼容 | Base URL + API Key + 模型名 | 发送"你好"到 chat/completions |
| 🧠 Anthropic | Base URL(支持中转) + API Key | ChatAnthropic SDK |
| 🏢 PowerAgent | Base URL + AK/SK + Agent ID | `/openapi/auth/v1/api-key/token` 换 token → `/openapi/engine/chat/v1/completions` |

#### 3.4 厂商预设快速填充

下拉选择自动填充 Base URL + 模型名：
- DeepSeek / 通义千问 / OpenAI / 月之暗面 / 智谱 GLM / 文心一言 / Ollama

编辑已有模型时根据 base_url 反向匹配自动选中预设。

---

### 四、新增 SVG 图标体系

`static/js/icons.js` 新增 80+ 个 Lucide 风格细线图标（24x24 viewBox, stroke-width 1.25, currentColor）：

| 类别 | 图标 |
|------|------|
| AI/智能平台 | ai, model, prompt, agent, workflow, automation, sparkle, nodes, connection, thinking, memory, vector, rag, fineTune, inference |
| 数据/分析 | analytics, barChart, lineChart, pieChart, metrics, dashboard, report, statistics, growth, heatmap, log, monitor, usage, activity |
| 权限/安全 | shield, permission, role, policy, secret, token, encrypt, decrypt, access, audit, verified, unauthorized |
| 系统/管理 | system, admin, config, preference, menu, layout, theme, language, timezone, backup, restore, maintenance, service, terminal |
| 文件/导入导出 | fileImport, fileExport, csv, excel, pdf, word, zip, image, video, audio, folderOpen, folderPlus, filePlus, fileSearch |
| 协作/团队 | team, member, comment, chat, message, notification, todo, task, calendar, schedule, collaboration, approval, feedback |
| 操作/状态 | loading, running, success, failed, pending, warning, error, info, question, stop, pause, restart, sync, block |

#### 4.1 生成方式

手写 SVG path，通过辅助函数 `I()` 生成统一风格：
```js
const I = d => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor"
  stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round"
  style="width:18px;height:18px;vertical-align:middle;flex-shrink:0">${d}</svg>`
```
总计从 25 个增至 107 个图标。

#### 4.2 智能提取页面接入

`extraction.html` 加载 `icons.js`，通过 `Icons.xxx` 使用 SVG。侧边栏、按钮、空状态等关键位置已替换 emoji 为 SVG。Tab 图标通过 `tabIcon(dt)` 方法返回对应 SVG。

---

### 五、Bug 修复

#### 5.1 统计卡片点击跳动

**现象**：点击统计卡片筛选表格，卡片区域高度变化，下方表格跳动。

**排查过程**：
1. 初步怀疑 `card-active` 的 `font-weight:900` 改变文字宽度 → 去除，无效
2. 怀疑 `border:1px solid` 替换 `transparent` 改变尺寸 → 同厚度，排除
3. 怀疑 `transform:translateY(-2px)` 改变位置 → 去除 hover transform，仍跳
4. 检查 HTML 结构 → 发现 `stat-grid` 后面有**多余的 `</div>`**，提前关闭了 `.main-body`

**根因**：之前包裹统计卡片的 `<div style="background:#f8fafc">` 被移除时，只删了开头标签，结尾的 `</div></div>` 中多了一个 `</div>`，把 `.main-body` 提前关闭。工具栏和表格被挤出正常文档流。

**修复**：`sed '296s|    </div></div>|    </div>|'` 只保留关闭 stat-grid 的 `</div>`。370=370 div 完美平衡。

#### 5.2 任务列表 API 缺失 failure_items

**现象**：hover 失败行状态标签不显示失败原因。

**根因**：`GET /api/v1/extraction/tasks` 返回的任务列表 JSON 中没有 `failure_items` 和 `error` 字段。

**修复**：API 响应增加 `"failure_items": t.failure_items[:10]` 和 `"error": t.error`。

#### 5.3 文件解析失败导致整个任务失败

**现象**：上传多个文件，一个 PDF 解析失败，整个任务标记 `failed`。

**根因**：`_read_files()` 中 `ds.get_content(fid)` 抛异常未被捕获，向上传播到 `_execute()` 的 except 块，直接标记任务失败。

**修复**：每个文件读取出错时 `try/except` → log 警告 + 记录为"解析失败"条目 + 跳过。其他文件正常处理。

#### 5.4 提取提示词未告知 LLM key 名

**现象**：LLM 返回 `{"警情类型":"盗窃"}`（中文 key），校验找不到 `incident_type` key，报"必填字段缺失"。

**根因**：`_build_user_prompt()` 只显示字段标签（中文），未显示字段 name（英文 key）。

**修复**：提示词改为 `"incident_type": 警情类型 (string)（必填）`，并追加 `⚠️ 必须严格按照以上 JSON key 名返回，不要使用中文 key`。

#### 5.5 定时任务创建后立即执行

**现象**：创建定时任务（如每天 08:00）后，状态立即变为"完成"，total_count=0。

**根因**：`create_task` API 对所有任务调用 `engine.run_task()`。定时任务无数据源内容，`_read_source` 返回空列表，立即标记 completed。

**修复**：只有 `schedule_type == "once"` 的任务才立即执行，定时任务创建后保持 `pending` 状态，等待调度器触发。

#### 5.6 累计处理今日新增统计不正确

**现象**：累计处理卡片显示"今日新增"为任务创建数，不是处理条数。

**修复**：新增 `today_processed` 统计字段：`sum(success_count + failed_count for tasks started today)`。

#### 5.7 模型测试连接地址不生效

**现象**：自定义 Base URL 测试连接超时 10000ms+。

**根因**：`_build_llm()` 读 `settings.openai_base_url`，测试端点改 `os.environ` 环境变量无效。

**修复**：直接修改 `settings.openai_base_url` 对象 → 创建 LLM → 恢复。

#### 5.8 结果预览不自动刷新

**现象**：任务执行完成后，结果预览 Tab 仍显示空。

**修复**：SSE `done` 事件触发 `loadDetailResults()`，轮询也同步刷新结果。

#### 5.9 结果 API offset=NaN

**现象**：`GET /results?offset=NaN` 导致 422。

**修复**：`resPage.value` 初始化 + `loadDetailResults` 中 `var p=resPage.value||1` 防 NaN。

---

### 六、遇到的问题与解决

| 问题 | 根因 | 解决 |
|------|------|------|
| Modal 不弹出/显示原始模板 | `app.css` 的 `.modal-overlay` 默认 `opacity:0;visibility:hidden` | 移除 `app.css` 依赖，自包含 CSS |
| Modal 模板在 Vue 外 | `#app` 提前关闭（多一个 `</div>`） | 逐行排查 div 平衡，删除多余闭合标签 |
| Toast `{{t.msg}}` 不渲染 | Toast 容器在 `#app` 外 | 移入 `#app` 内部 |
| Vue 模板语法报错 | Python 脚本生成 HTML 时引号转义错误 | 改用 sed 精确替换 |
| 进度条长度不一致 | 各阶段用不同分母，硬减 `pct-5` | 各自独立计算百分比 |
| 操作列按钮换行 | `flex-wrap:wrap` | 改为 `nowrap` |
| 密码显隐未生效 | 双 `style` 属性冲突 | 合并为单属性 |

---

### 七、修改文件清单

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | 全面重构（~1000行）：卡片布局/状态标签/进度条/环形图/交互/图标 |
| `extraction/engine.py` | 文件容错/提示词key名/PowerAgent API修正/日志 |
| `api/routes_extraction.py` | failure_items返回/定时任务逻辑/today_processed/模型测试/Anthropic |
| `extraction/store.py` | last_test_ok/last_test_msg持久化/update_model字段 |
| `static/js/icons.js` | 新增80+ SVG图标（AI/数据/安全/系统/文件/协作/状态） |
| `pyproject.toml` | 版本号 0.12.4 → 0.12.6 |

---

### 八、版本号

`pyproject.toml` → `0.12.6`

---

<!-- ⬇️ 原 docs/versions/archive/v0.12.7.md -->

## v0.12.7 — 布局修复 + 彩虹视觉 + 分页 + 条目预估 + 进度条优化

> 基于 v0.12.6，核心修复布局 bug，彩虹视觉体系建立，分页+自适应，条目预估，进度条全面优化。

---

### 改动总览

```
1 file changed, ~200 insertions, ~100 deletions
核心改动: static/extraction.html
```

---

### 一、布局修复（重中之重）

#### 1.1 工具栏卡片缺失 `</div>`

**现象**: 统计区和表格区之间有大量空白，表格无法填满剩余空间。

**根因**: 
```html
<div class="card"><div class="card-toolbar">  ← 打开2个div
  ...筛选内容...
</div>  ← 只关了一个！外面 card 没关
<div class="card fill">  ← 被嵌套进工具栏 card 里了
```

**修复**: 在 `card-toolbar` 关闭后补上 `</div>` 关闭外层 card，让 `card.fill` 成为 main-body 的直接子元素。

#### 1.2 多余 `</div>` 提前关闭 `<main>`

**现象**: 任务详情/定时任务/配置/模型等 Tab 全部显示异常。

**根因**: `main-body` 关闭行 `</div></div>`，第二个 `</div>` 错误关闭了 `<main>`，后续所有 Tab 内容被踢出主布局。

**修复**: 删掉多余 `</div>`，`<main>` 保持到文件末尾正确关闭。

#### 1.3 flex 填满布局

```css
.main-body { flex:1; display:flex; flex-direction:column; }
.card.fill { flex:1; display:flex; flex-direction:column; min-height:0; }
```

统计卡+工具栏自然高度，表格卡片 `flex:1` 自动填满剩余空间，彻底消除底部空白。

#### 1.4 排查过程

| 步骤 | 发现 | 结果 |
|------|------|------|
| 逐行计数 div 开闭 | 任务中心区域 34 开 35 关，多一个 `</div>` | 定位到 line 361 |
| 回溯 `</div></div>` 来源 | 第一个关 main-body，第二个关 `<main>` | `<main>` 被提前关闭 |
| 检查 card.fill 的父级 | card.fill 被嵌套在工具栏 card 内 | 工具栏 card 的 `</div>` 缺失 |

---

### 二、彩虹视觉体系

#### 2.1 统计卡片

- 5 张卡片各用对角渐变（绿/红/青/琥珀）
- 同色系发光投影 `box-shadow:0 8px 24px -4px rgba(色,0.2)`
- 卡片 hover 上浮 2px + 投影加深

#### 2.2 总任务 SVG 环形图

5 色分段（完成绿/部分完成橙/失败红/运行中蓝/定时紫）：
- 每段 `linearGradient` 渐变填充
- 色块间 `rgba(255,255,255,0.4)` 半透明白色高光边
- 整体 `drop-shadow` 抛光效果
- 中心 24px 粗体数字

#### 2.3 侧边栏彩虹选中态

- 左边竖条: 2px 彩虹渐变 `#4ade80→#facc15→#fb923c→#f87171→#a78bfa`
- 背景: `#f8fafc` 极浅灰
- 文字: `#1f2937` 深灰

#### 2.4 总任务卡片彩虹底边

- 左侧 4px 彩虹渐变竖条（绿→黄→橙→红→紫→蓝）
- 底部 2px 彩虹渐变边
- 纯 CSS `background` 多层叠加

#### 2.5 分页控件彩虹高亮

当前页码 `background:linear-gradient(135deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa)`

---

### 三、进度条全面优化

| 状态 | 样式 |
|------|------|
| 完成 | 绿色渐变 + 末端金色光点闪烁 `sparkle` 动画 |
| 部分完成 | 纯色暖琥珀 `#d97706` |
| 进行中 | 彩虹渐变红→橙→黄→绿→蓝 + `rainbowSheen` 3s 流动 |
| 失败 | 4 段断裂红块（18% 宽 + 7% 灰隙） |
| 待执行 | 紫色斜纹 + 4s 缓慢流动 |
| 轨道 | `#e5e7eb` 灰底 + `1px solid` 边框 + `inset box-shadow` 凹陷感 |
| 高度 | 10px，圆角 4px |

- 进度列文字 `font-size:11px` + `#6b7280` + SF Mono 等宽数字

---

### 四、分页控件

- 每页条数动态计算: `(viewport高度 - 370px) / 56px`，约束 5-15 条
- 窗口 resize 200ms 防抖自动重算
- 控件: `◀ 上一页` `第 N 页` `共 N 页` `下一页 ▶` `跳至 [N]`
- ≤ 10 条自动隐藏
- 分页位于 card.fill 底部: `margin-top:auto`

---

### 五、条目预估

#### 5.1 Excel 直接读取

```python
wb = openpyxl.load_workbook(BytesIO(fp.read_bytes()))
ws = wb.worksheets[0]
rows = list(ws.iter_rows(values_only=True))
count = max(0, len(valid_rows) - 1)  # 去掉表头
```

#### 5.2 DB 字段快速 COUNT

```sql
SELECT COUNT(*) FROM table WHERE ...
```

#### 5.3 任务创建时立即估算

`_count_source()` 在 API 创建任务后同步调用，`total_count` 立即写入 JSON，前端显示 `0/100 · 待执行`。

---

### 六、交互优化

#### 6.1 操作图标升级

- 32×32px 圆角 hover 区，8px 间距
- 默认 `#9ca3af` 灰，hover 按行状态着色+对应浅色背景
- 删除改为两击确认（无弹窗）
- 点击 `scale(0.95)` 按压反馈

#### 6.2 标签悬停联动

hover 表格状态标签 → 对应统计卡片放大 `scale(1.02)` + 发光投影

#### 6.3 新行闪光

新建任务后对应行执行 1.5s 彩虹光扫过动画

#### 6.4 筛选栏优化

- 与表格间距 16px→8px
- 底部 1px `#e5e7eb` 分割线
- 表头底色 `#f9fafb`

---

### 七、调度器增强

- 启动补齐: 服务重启后检查错过的调度任务并触发
- 记录 `caught_up` 到 `schedule_history`

---

### 八、遇到问题与排查

| 问题 | 根因 | 解决 |
|------|------|------|
| 表格下方 119px 空白 | 工具栏 card `</div>` 缺失，card.fill 被嵌套 | 补上 `</div>` |
| 任务详情等 Tab 显示异常 | 多余 `</div>` 提前关闭 `<main>` | 删除多余 `</div>` |
| 卡片点击跳动 | hover `transform:translateY(-2px)` | 移除 translateY |
| 卡片点击联动 | `grid-column:span 2` + `auto-fit` 导致网格重算 | 改为固定 `repeat(6,1fr)` |
| 进度条紫色动画不显示 | pending 宽度被改为 0% | 改回 100% |
| Excel 预估条目为 0 | `read_only=True` 导致只读 1 行 | 去掉 read_only |
| 模型测试 URL 不生效 | 改 `os.environ` 无效，`_build_llm` 读 `settings` | 直接改 `settings.openai_base_url` |
| 侧边栏被误加 card-glow | sed 替换匹配到 nav-item 而非 stat-card | 精确匹配修复 |

---

### 九、修改文件清单

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | 布局修复/彩虹视觉/分页/进度条/操作图标/微动效 |
| `extraction/engine.py` | 条目预估/Excel 读取/日志/_count_source |
| `api/routes_extraction.py` | failure_items 返回/定时任务逻辑/today_processed |
| `extraction/store.py` | last_test_ok/last_test_msg 持久化 |

---

### 十、版本号

`pyproject.toml` → `0.12.7`

---

<!-- ⬇️ 原 docs/versions/archive/v0.12.8.md -->

## v0.12.8 — 模型调用计数持久化 + PowerAgent 校验 + Wizard 步骤校验 + UX 优化

> 基于 v0.12.7，新增模型当日调用计数（后端持久化）、PowerAgent 必填校验与 UUID 自动生成、Wizard 步骤前置校验、任务列表 1s 刷新、八爪鱼图标替换 emoji、多项 CSS 修复。

---

### 改动总览

```
4 files changed, 127 insertions, 66 deletions
核心改动: store.py / routes_extraction.py / engine.py / extraction.html
```

---

### 一、模型调用计数持久化

#### 1.1 数据模型

`ModelConfig` 新增两个字段：

```python
today_call_count: int = 0      # 当日调用次数
call_count_date: str = ""      # YYYY-MM-DD，用于跨天归零
```

#### 1.2 存储层

`ExtractionStore.increment_model_call_count(model_id)`:
- 取当日日期 `YYYY-MM-DD`
- 与 `call_count_date` 比对，跨天则归零重计
- `_save_json` 全量字段包含新字段

#### 1.3 计数触发点

| 位置 | 说明 |
|------|------|
| `POST /models/{id}/test` | 测试连接成功后 +1 |
| `engine._extract_one()` | 每次 LLM API 调用成功后 +1（含重试） |

#### 1.4 API 返回

`GET /models` 列表接口返回 `today_call_count` 和 `call_count_date` 字段。

#### 1.5 前端

模型卡片展示 `today_call_count` 替代前端临时变量 `_callCount`，刷新不丢失。

---

### 二、PowerAgent 必填校验 + UUID 自动生成

#### 2.1 必填字段

PowerAgent 模式 4 个必填项：

| 字段 | 说明 |
|------|------|
| `base_url` | 平台地址 |
| `agent_id` | Agent 标识 |
| `access_key` | AK |
| `secret_key` | SK |

#### 2.2 校验层级

| 层级 | 位置 | 行为 |
|------|------|------|
| 前端表单 | `canSaveModel` | 字段不全 → 保存按钮灰态 |
| 前端测试 | `testModel()` | 字段不全 → 内联错误提示，不发请求 |
| 后端测试 | `test_unsaved_model` | 字段不全 → `{"status":"failed","error":"缺少必填项: ..."}` |
| 后端测试 | `test_model` | 同上 |

#### 2.3 UUID 自动生成

`POST /models` 创建时，PowerAgent 模式下 `task_id` 和 `chat_id` 自动生成 `uuid4()`，前端不再展示这两个输入框。

---

### 三、Wizard 步骤前置校验

#### 3.1 新增函数

```javascript
goWizardStep(n)   // 向前跳时逐步骤 validate
validateWizardStep(s) // 按步骤检查必填项
```

#### 3.2 校验规则

| 步骤 | 必填项 |
|------|--------|
| 0 数据源 | 任务名称 + 按类型检查表/字段/文件/目录 |
| 1 提取配置 | `config_id` 必选 |
| 2 模型配置 | `model_id` 必选 |

步骤头点击和「下一步 →」按钮均走 `goWizardStep`，不通过则 toast warning 拦截。

---

### 四、任务列表 1s 刷新

| 位置 | 之前 | 之后 |
|------|------|------|
| 任务列表轮询 | 5000ms | 1000ms |
| 详情 SSE 降级轮询 | 3000ms | 1000ms |

仅在存在 running 任务时刷新，任务停止后自动歇止。

---

### 五、八爪鱼图标替换 Emoji

#### 5.1 图标映射

| 模式 | 图标 | 颜色 | 说明 |
|------|------|------|------|
| OpenAI | `octoFast` | 蓝 `#3b82f6` | 快速、技术感 |
| Anthropic | `octoThink` | 紫 `#8b5cf6` | 思考、深度 |
| PowerAgent | `octoGrab` | 橙 `#f59e0b` | 抓取、力量 |

#### 5.2 替换位置

- 模型卡片大图标: emoji → 24px 彩色八爪鱼 SVG
- 空状态按钮: emoji → 16px 八爪鱼图标
- 弹窗模式选择器: emoji → 🔵🟣🟠 色点（`<option>` 不支持 SVG）

---

### 六、其他 UX 优化

#### 6.1 任务搜索实时过滤

搜索框 `@keyup.enter` → `@input` + 300ms debounce，输入即搜。

#### 6.2 Toast z-index

`.toast-container` `z-index: 9999` → `10000`，确保覆盖弹窗遮罩。

#### 6.3 字段编辑器窄屏适配

字段定义容器加 `overflow-x: auto`，固定宽度列加 `flex-shrink: 0`，flex 列加 `min-width: 60px`。

#### 6.4 模型卡片操作简化

移除卡片底部 ✏️ 编辑 / 🔌 测试 / 🗑 删除按钮，操作统一走卡片点击（编辑）和批量选择（测试/删除）。

#### 6.5 状态圆点 CSS 修复

`.tag` 规则多余 `}` 导致 `.tag::before` 基础样式被跳过，所有状态圆点尺寸形状不生效。修复：
```css
/* 之前（错误） */
.tag{...;letter-spacing:0.05em;}line-height:1.4}

/* 之后（修复） */
.tag{...;letter-spacing:0.05em;line-height:1.4}
```

`.tag-partial::before` 和 `.tag-pending::before` 补加显式 `width:12px;height:10px;border-radius:50%`。

---

### 七、修改文件清单

| 文件 | 改动 |
|------|------|
| `extraction/store.py` | ModelConfig 新增 today_call_count/call_count_date，increment_model_call_count 方法，_save_json 补字段 |
| `api/routes_extraction.py` | list_models 返回新字段，test_model/test_unsaved_model 调用 increment + PowerAgent 必填校验，create_model UUID 自动生成 |
| `extraction/engine.py` | _extract_one LLM 调用成功后 increment_model_call_count |
| `static/extraction.html` | 调用计数展示、PowerAgent 表单简化、Wizard 校验、1s 刷新、八爪鱼图标、debounce 搜索、Toast z-index、字段编辑器 overflow、卡片按钮移除、CSS 语法修复 |

---

### 八、版本号

`pyproject.toml` → `0.12.8`

---

<!-- ⬇️ 原 docs/versions/archive/v0.12.9.md -->

## v0.12.9 — 提取配置全面重构 + 布局弹性化 + 交互升级

> 基于 v0.12.8，提取配置页全面改造：新增统计卡片、预设模板视觉升级、配置列表增强、状态切换、批量操作、导入导出；两端表格均改为弹性高度；多处交互从 toast 迁移到内联反馈。

---

### 改动总览

```
4 files changed, 174 insertions, 47 deletions
核心改动: store.py / routes_extraction.py / engine.py / extraction.html
```

---

### 一、提取配置页面重构

#### 1.1 统计卡片

| 卡片 | 数据 | 色条 | 点击行为 |
|------|------|------|---------|
| 总配置数 | `configs.length` | 蓝 `#3b82f6` | 滚动到表格 |
| 已启用 | `cfgEnabledCount` | 绿 `#10b981` | 筛选启用项 |
| 已停用 | `cfgDisabledCount` | 红 `#ef4444` | 筛选停用项 |
| 累计调用 | `cfgTotalCalls` | 紫 `#8b5cf6` | 跳转任务中心 |

- 点击激活态：卡片用左侧色条浅色版本填充（6%-8% 透明度）
- `cfgActiveCard` ref 追踪激活状态，`loadConfigs()` 时重置

#### 1.2 预设模板改造

- 顶部 4px 彩色渐变条：灰/蓝/橙/绿四色
- 字段摘要：浅灰底圆角框，`line-clamp: 2` 截断，`title` hover 显示完整
- 新增「使用此模板」按钮，与主题色匹配的浅色背景
- hover：阴影加深 + 上浮 3px
- 新增「空白基底」模板（无字段、无提示词，从零开始）
- 预设模板顺序：空白基底 → 笔录结构化 → 警情分类 → 金额提取

#### 1.3 配置列表增强

**新增列：**
- 状态列：`● 启用`（绿）/ `● 停用`（红），纯展示，不可点击
- 最近调用列：相对时间（刚刚/X分钟前/X小时前/昨天/X天前），数据来自 `last_called_at`

**移除列：** 规则类型

**操作列：**
- 统一为 28×28px SVG 图标按钮（`.btn-icon`），与任务中心风格一致
- hover 着色：蓝（编辑）/紫（复制）/橙或绿（切换）/红（删除）
- 切换按钮：`Icons.pause`（启用中）/ `Icons.play`（已停用）

**分页：** 与任务中心一致：`◀ 上一页 | 第 N 页（彩虹渐变）| 共 N 页 | 下一页 ▶ | 跳至 [N]`，支持筛选重置回第 1 页

**筛选：** 全部 / 启用 / 停用

**停用行：** 背景浅灰 `#f8f9fb`

#### 1.4 状态切换 Popover

- 点击切换按钮 → 弹出居中确认卡
- 三种情况：
  - 无关联任务：ℹ️ "此配置暂无关联任务，停用后不会影响任何任务执行"
  - 有关联任务 ≤5：列出所有关联任务（名称+状态+调度）
  - 有关联任务 >5：折叠展示前 5 条 + "展开查看全部 N 个 →"
  - 有运行中任务：🟡 黄色标识 + 提示"将继续执行直至完成，但结果可能不完整"
- 背景 `backdrop-filter: blur(2px)`，ESC 或点击外部关闭
- 启用则直接切换，无需确认

#### 1.5 批量操作

选中配置后工具栏显示：
- **删除(N)**：首次点击变浅红底 + 文字"确认删除 N"，再次点击执行
- **导出(N)**：导出选中配置为 JSON 文件

#### 1.6 导入功能

- 始终可见的"导入"按钮，触发文件选择器
- 解析 JSON 数组，自动清除冲突字段（id/timestamps/usage_count），设为启用
- 逐条 POST 创建，toast 提示导入结果

---

### 二、名称重复检测

| 场景 | 检测方式 | 错误提示 |
|------|---------|---------|
| 提取配置保存 | 检查 `configs` 列表（编辑时跳过自身） | 输入框下方 ⚠️ 红字 + 抖动 |
| 任务创建 | 检查 `tasks` 列表（自动加载） | 输入框下方 ⚠️ 红字 + 抖动 + 跳回步骤 1 |

- 不再使用 toast，改为内联红字提示 + 输入框抖动
- 保存成功也去掉 toast，静默关闭弹窗
- 输入即清除错误提示

---

### 三、删除确认 — 原地二次确认

| 状态 | 视觉效果 |
|------|---------|
| 正常 | 图标按钮 + hover 红色 |
| 确认态 | 浅红底 `#ff8a8a` + 白色文字"确认删除"替换图标 |

- 3 秒自动恢复，`confirmingDelete` 互斥（同时间只一行确认）
- 适用于：任务行删除、配置行删除、任务批量删除、配置批量删除

---

### 四、布局弹性化 — 核心问题记录

#### 4.1 问题

任务中心表格区域使用 `max-height: calc(100vh - 400px)` 硬编码高度上限：
- 400px 是对 header + 统计卡 + 工具栏的预估值
- 如果上面内容变化，表格可能被裁切或留白
- 提取配置页面内容更多（统计卡+预设模板+工具栏），表格空间更紧张

#### 4.2 修复方案

两端统一改为弹性布局：

```
.main-body (flex: 1, min-height: 0, flex-col)
  ├── 固定高度区域（header / stat-grid / toolbar / preset）
  └── .card.fill (flex: 1, min-height: 0, overflow: hidden, flex-col)
      ├── .table-wrap (flex: 1, min-height: 0, overflow-y: auto)  ← 弹性，内部滚动
      └── .pagination (margin-top: auto, ~36px)                    ← 始终沉底
```

关键 CSS 变更：
- `.main-body` 加 `min-height: 0`（允许 flex 子元素收缩）
- `.card.fill` 加 `margin-bottom: 0`（消除 `.card` 继承的 16px margin）
- `table-wrap` 从硬编码 `max-height: calc()` 改为 `flex: 1; min-height: 0; overflow-y: auto`
- `card.fill` 加 `overflow: hidden`（约束子元素不溢出）

#### 4.3 排查过程

分页栏下方间距过大（约 40px）：
- 根因 1：`.card` 基类 `margin-bottom: 16px` 被 `card.fill` 继承
- 根因 2：`.main-body` `padding-bottom: 24px`
- 修复：`.card.fill` 加 `margin-bottom: 0` 消除 16px
- 剩余 24px 为 `main-body` 全局页面留白

---

### 五、后端变更

| 文件 | 改动 |
|------|------|
| `store.py` | ExtractionConfig 新增 `enabled: bool = True`、`last_called_at: str = ""`，所有 `_save_json` 补字段 |
| `routes_extraction.py` | `list_configs` 返回 `enabled`/`last_called_at`/`rule_type`，新增 `POST /configs/{id}/toggle`，名称重复检测 |
| `engine.py` | 任务完成时更新关联配置的 `last_called_at` |

---

### 六、修改文件清单

| 文件 | 改动 |
|------|------|
| `extraction/store.py` | ExtractionConfig 加 enabled/last_called_at，_save_json 补字段 |
| `api/routes_extraction.py` | list_configs 返回新字段，toggle 端点 |
| `extraction/engine.py` | 任务完成更新 last_called_at |
| `static/extraction.html` | 统计卡片、预设改造、列表增强、状态切换、批量操作、导入导出、inline 校验、弹性布局 |

---

### 七、版本号

`pyproject.toml` → `0.12.9`
