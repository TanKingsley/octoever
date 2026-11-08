> 这一页写给**要改它的人**：每一块能力由哪几个模块拼出来、数据从哪进哪出、关键闸门插在哪。
> 每条结论都对着代码，路径按 `src/octoever/` 起算；实现细节以代码为准，本文随结构变化维护。

## 一、总体形态

**一个 FastAPI 单体进程 + 六个 sidecar**，四套前端。

```
浏览器（门户 · 采集台 · 提取台 · 调度台）
   │ HTTP / SSE
   ▼
octoever 主服务（单进程 FastAPI）
   ├ 中间件    安全头 → GZip → CORS → 限流 → 鉴权+租户
   ├ 路由      api/routes.py 一个聚合 router，前缀 /api/v1
   ├ pipeline.py    数据问答 8 步管线
   ├ semantic/      语义层与指标
   ├ crawl/         采集引擎
   ├ extraction/    抽取引擎 + DAG
   ├ kb/ + chroma   知识库
   ├ agent/         智能调度运行时
   ├ report/        报告模板 / 计划 / 导出
   ├ cost/ alerts/ schedule/    平台服务
   └ utils/         横切件（ACL / RLS / 脱敏 / 成本闸 / 审计 / 导出 …）
   │
   ├─► MySQL      元数据库（ORM + Alembic 迁移）
   ├─► Redis      缓存 / 快照 / 任务队列
   ├─► ChromaDB   向量检索
   ├─► reranker   精排模型
   ├─► asr        语音转写
   └─► sandbox    代码执行（unix socket）
```

**两个数据库，职责完全不重叠**：

| | 元数据库（`META_DATABASE_URL`） | 业务数据库（`DATABASE_URL` 及各数据源） |
|---|---|---|
| 存什么 | 用户/空间/会话/任务/成本/模板…… 百余张表 | 用户真正要问的数据 |
| 怎么访问 | SQLAlchemy ORM + Alembic 迁移 | 连接器 + **只读** AST 执行器（`db/executor.py`） |
| 谁写 | 平台自己 | 采集/抽取会**建表写回**，问答只读 |

> 采集与抽取把数据写进业务库之后，会触发一次 Schema 索引刷新（`api/deps.py::ensure_schema_indexed`）
> —— 这是四条链之间**唯一**的接线点：新表立刻可被问答。

---

## 二、请求进入时的公共链路

`main.py` 里中间件**后注册的在外层**，实际执行顺序是：

```
安全头 → GZip → CORS → 限流(IP) → 鉴权+租户 → 限流(API Key) → 路由
```

`middleware/tenant.py` 是鉴权的单一入口，三种身份走同一条出口：

| 来源 | 判定 | 注入 `request.scope` |
|---|---|---|
| API Key | `Authorization: Bearer <key>`，先校验（sha256 比对、吊销、过期、绑定用户仍在） | `tenant_id`（**取自 key 行**）、`username`、`role`（活值）、`api_key_id`、`api_key_scopes` |
| JWT | Cookie / Bearer，校验签名与 `token_version` | `tenant_id`、`username`、`role` |
| 匿名 | 公开路径（登录页、分享页、静态资源、`/agent` 壳等） | 无 |

模块闸门是**每个路由自己挂的依赖**（`utils/module_gate.py::require_module`），未开通直接 403。
能力开关在 `utils/tenant_features.py`，按空间分别生效。

> 🔴 **三种"缺键"的默认方向刻意相反**，改代码时别当成不一致：
> 模块能力 `缺键 = 开`（升级不能把存量空间关掉）、
> 空间 opt-in（代码执行 / 并行子智能体）`缺键 = 关`（执行面要有人明确同意）、
> 工具停用表 `缺键 = 全开`（空间自动跟随平台新增）。
> 判据见 `agent/tools.py::build_tools` 抬头那段。

---

## 三、数据问答（NL2SQL）

核心是 `api/pipeline.py::run_pipeline`，一条**编号 0~8 的流水线**（含 4.5 / 7b 两个补充步）：

```
问题
 ├ 0   语义解析      semantic/resolver：匹配术语与指标
 ├ 1   Schema 检索   schema/retriever → Chroma（表描述向量召回）
 ├ 1.5 业务文档      知识库作为"业务背景"注入（选了才做）
 ├ 2   Few-shot      fewshot/retriever：相似问题示例
 ├ 3   语义缓存      cache/semantic_cache：问题掩码→向量→命中则复用 SQL
 ├ 4   上下文组装    模型池 + 提示词（前缀稳定，利于前缀缓存）
 ├ 4.5 时间解析      utils/time_resolver：把"上个月"算成具体区间
 ├ 5   生成 SQL      指标优先（命中定义直接落 SQL）
 │                   否则模型生成，可多温度并行取最优
 ├ 6   校验与修复    validator：语法 / 表列存在性 /
 │                   列角色与聚合闸门；失败进自修复
 ├ 7   执行          db/executor（只读 AST）＋ 成本防护 ＋ 行级权限注入
 ├ 7b  洞察          结果解读与追问建议
 └ 8   记录历史与成本
```

**闸门插在哪（顺序是契约）**：

| 闸门 | 位置 | 失败时 |
|---|---|---|
| 只读 AST 校验 | SQL 进执行器之前（`db/executor.py`） | 拒绝执行 |
| 查询成本防护 | 执行前估算扫描量/代价（`utils/query_cost_guard.py`） | 拦截并给原因 |
| 行级权限（RLS） | **SQL 选定之后、执行之前**注入过滤条件（`utils/rls_policy.py`） | 该行不可见 |
| 列级权限（ACL） | 裁在**提示词之前**：共享 `TableInfo` 必须先复制再裁（`utils/column_acl.py`） | 该列不存在 |
| 脱敏 | 结果值遮罩（`utils/data_masking.py`），列与行都在 | 值变成掩码 |
| 结果缓存 | `utils/metric_result_cache.py`，键含策略指纹 | 指纹失败即关缓存，不猜 |

> 三者效果完全不同：脱敏是**遮值**、列 ACL 是**少一列**、RLS 是**少几行**。
> 成本防护与 RLS 的相互作用有个坑：`guard_sql` 必须是**注入前**的原文，EXPLAIN 跑**注入后**的版本
> —— 两份不能合并，只改一边会静默失效或误杀。

---

## 四、语义层与指标

`semantic/` 是"业务说法 ↔ 物理表列"的翻译层，也是指标定义的存放地。

| 模块 | 职责 |
|---|---|
| `store.py` | 术语 / 指标 / 同义词 / SQL 型指标的持久化（**懒加载**：用前必须 `ensure_loaded()`，否则静默空） |
| `resolver.py` | 问题 → 命中的术语与指标（注入提示词、参与 metric-first 判定） |
| `metric_first.py` | 命中指标时按定义直接产出 SQL，不调模型 |
| `sql_metric.py` | `source_kind=sql` 的指标：试跑与取数共用同一份只读执行路径 |
| `revisions.py` / `conflicts.py` / `dangling.py` | 修订审核、冲突拦截、悬挂引用检查 |
| `import_plan.py` | 导入**先试跑**：预览与真导入共用同一份计划 |
| `repairs.py` | 出厂指标的存量修复（改口径对老数据不自动生效） |

指标的另一半在**报告**：报告绑定落的是 `Metric.id`，取数时再解析口径。

---

## 五、知识库（RAG）

```
上传文档 → doc_parser（按类型解析） → doc_chunker（切分）
        → embedding（本地/远程） → Chroma collection（每空间独立）
        → 检索（语义 + 关键词） → 注入提示词
```

- 向量库客户端在 `chroma.py`：有 `CHROMA_SERVER_HOST` 走 HttpClient，否则本地 PersistentClient（测试/单机）。
- 每个 collection 在元数据里**钉住 embed_model**；换模型会重置该空间的向量库并重灌（`kb/migrate.py`），
  不会让新旧向量混在一个空间里。
- 解析状态（`doc_store`）决定文档是否可检索：`ready` 才算可用。
- RAG 问答与"SQL 问答的业务背景"共用同一套检索，区别只在**结果怎么用**。

---

## 六、智能提取

```
文件 / 库表 / 采集产物
   → 抽取任务（extraction_task）→ 抽取引擎（engine_extract，调模型池）
   → 字段校验与预算控制（engine_budget）→ 落库（engine_persist）
   → 人工审校（engine_review）→ 导出
```

- **DAG 编排**：`extraction/dag_engine.py` 把多个任务按依赖串起来（任务链屏的数据面）。
- **模型池**：`llm/model_pool.py`，一个失败自动切下一个；与数据问答共用配置、链路独立。
- **落库即刷新索引**：抽取结果写业务库后调 `ensure_schema_indexed()`，新表马上能问。
- **预算**：`engine_budget` 按**模型**设上限 —— 到告警线先限流，到限额阻断，配了备用模型就切过去；
  都是降级，不起新任务。

---

## 七、爬虫采集

```
站点档案 → 采集源（唯一执行单元）→ 调度（cron）
   → 抓取 fetcher（静态请求 / 需要渲染时上 chromium）
   → 解析 parser（选择器规则 / URL 规则）
   → 落库 persist（业务表）+ 快照（版本留存）
   → 台账（任务历史 / 配额 / 成功率）
```

| 关注点 | 落点 |
|---|---|
| 反爬与合规 | `robots.py`（robots.txt）、`compliance.py`、`anticrawl.py`（频控与节流）、`ua.py` |
| 配额 | `quota.py` + `usage.py`：按空间每日计数，超限直接拒跑 |
| 去重 | `seen_store.py`：同一条链接不重复入库 |
| 增量与版本 | `versioning.py` + `artifacts.py`：正文快照与变更检测（`drift.py`） |
| 选择器质量 | `selector_lint.py` / `pagination_lint.py` / `link_url_lint.py`：静态规则检查，抓前就能报问题 |
| 试抓预览 | `preview_cache.py`（Redis）+ `preview_limits.py`：预览是独立通道，不落正式数据 |

> 落库之后它就是普通业务表 —— 问答与抽取都直接消费，两边不需要知道它是爬来的。

---

## 八、智能调度（Agent）

一句话：**手写循环 + 工具注册表 + 持久化任务**。没有第三方 agent 框架挡在中间（除了消息格式适配）。

### 8.1 一次运行

```
POST /agent/run（SSE）
   → runner.start_task：建 task 行（running）+ 领租约 + 起执行体
   → loop.run_agent：
       每轮：装配工具 → 组消息 → 调模型（流式）
             有 tool_calls ⇒ 逐个执行（永不抛，失败降级成工具结果）
                             → 下一轮
             没有 ⇒ 出答案，落库 agent_turns
   → runner 收尾：终止事件 **恰好一个**
```

- **循环上限**：轮数（默认 8）与总超时两道预算；每轮 token/耗时都记进轨迹。
- **工具装配**：`agent/tools.py::build_tools` 按「已开通模块 ∧ 停用表 ∧ 空间 opt-in」筛，
  再并上外部工具（`mcp_ext/`）。装了什么模型就只看到什么，**清单即事实**。
- **工具注册表**：`agent/registry.py::ToolSpec` 是唯一接缝（入参 schema、只读标记、审批要求）。
- **事件**：`agent/events.py` 定义阶段；前端只消费这些阶段名。

### 8.2 任务生命周期（这层比"裸循环"厚很多）

| 关注点 | 实现 |
|---|---|
| 状态机 | `task_store.py`：running / waiting_human / waiting_event / paused / completed / failed（后两个是终态） |
| 并发安全 | 三把 **CAS**（pause / resume / 人工决定各一把）+ 跨进程租约 + 心跳对账 |
| 人工审批 | 需要审批的工具**每次都先暂停**；恢复时**重建上下文快照**（它读到的 ToolCtx 字段必须进快照，否则导出类工具会缺图） |
| 挂起唤醒 | `awaiter.py`：等外部事件（第六态 `waiting_event`），到点唤醒继续跑 |
| 子智能体 | 单个默认可用；**并行派发是空间 opt-in**。后台子智能体跑完回投递结果 |
| 长期记忆 | 写侧抽取（源数据 30 天 TTL）、召回注入；用量单独计费一项 |

### 8.3 代码执行沙箱

```
主服务 agent/sandbox.py
   ── unix socket（命名卷）──► sandbox 容器 sandbox_server.py
        ├ network_mode: none
        ├ 根只读，只有 /tmp + /work 可写
        └ 每个执行体降到 uid 10001
```

- 客户端用 `flock` 串行化（单并发），服务端以 root 起只为能在命名卷里建 socket。
- 空间没开通「代码执行」时，工具**根本不进装配**（不是灰掉）。
- 每次执行都要人工批准，另设每日配额。

### 8.4 外部工具（MCP 客户端）

`mcp_ext/` 把第三方 MCP 服务接进来：stdio 与 HTTP 两种传输、逐工具启用、参数收窄（`guard.py`）、
出口脱敏与后处理（`postproc.py`）、熔断（`breaker.py`）与并发隔舱（`bulkhead.py`）、用量与配额。
装配期整体失败**不会**拖垮内置工具，但会留下一句原因（`empty_toolset_reason` / `external_tools_note`）。

---

## 九、报告

```
模板（章节 + 图位）  ← spec.py 内置注册表 / template_store 个人模板
   ＋ 本空间绑定（metric.id、周期、参数）  bindings.py
   → 计划（plan_store）→ 调度（scheduler）→ 取数（直接调指标/NL2SQL）
   → 叙述（narrative：红线 + 文风两层；可做有界知识库检索 enrich）
   → 组装（builder）→ 导出（doc_export）→ 交付（delivery：落文件/邮件）
```

| 关注点 | 落点 |
|---|---|
| 模板 vs 绑定 | 模板只决定骨架，**绑定才决定取哪些数**；同一模板在不同空间绑不同的数 |
| 空槽位 | 如实标「缺数据」，⛔ 不写 0 冒充 |
| 叙述 | 红线由服务端下发；叙述阶段**只能**检索知识库，⛔ 不重新取数 |
| 导出 | `utils/doc_export.py`：docx / xlsx / pdf / pptx / html / md / txt / csv / png |
| PDF | 有 chromium 时走浏览器渲染；封面与封底统一由 `_stamp_pdf` 出完之后再盖 |
| 预览 | pptx 先转 PDF 再复用 PDF 阅读器（`utils/office_render.py`，转换件有缓存） |
| 邮件 | `delivery.py` + `email_scheduler`；SMTP 与门户「系统配置」共用配置 |

---

## 十、看板、大屏、分享

| 面 | 数据面 | 说明 |
|---|---|---|
| 业务看板 | `utils/board_store.py` | 卡片 = 固定下来的查询结果；**看板是草稿件，调度发的是正式件** |
| 全局大屏 | `api/routes_crud_stats.py` + `stats/aggregator.py` | 两种视图（运行 / 资产）；缓存键 =（空间, 是否管理员）；成本/通知/审计三块按角色 `denied` |
| 大屏布局 | `utils/bigscreen_layout_store.py` | 组件目录是服务端唯一真值；写面仅管理员 |
| 结果分享 | `utils/share_store.py` | 查询结果的匿名链接 |
| 文件分享 | `utils/file_share_store.py` | 附件的匿名链接，sid 即凭证；可设有效期、可撤销；公开面只回这一份 |

---

## 十一、平台与治理

| 能力 | 落点 | 关键约定 |
|---|---|---|
| 空间与租户 | `utils/tenant_store.py` + `admin/tenant_routes.py` | `Tenant.config` 是 JSON 列，**更新走读-改-写**，整块替换会抹掉别的子键 |
| 模块能力门控 | `utils/tenant_features.py` + `utils/module_gate.py` | 缺键 = 开；未开通 403 |
| 平台配置注册表 | `utils/settings_store.py` | 独立根键、自带 `desc`、敏感值 `enc:` 加密 |
| 提示词与灰度 | `prompt/` + `utils/prompt_gray.py` + `admin/prompt_gray_routes.py` | 只灰度得动内置默认；租户覆盖另存 |
| 语义修订 | `semantic/revisions.py` | 追加式修订表，可回滚 |
| API Key | `auth/api_key_store.py` + `admin/api_key_routes.py` | 绑真实用户 + 单一空间；作用域可按路径收窄 |
| MCP 服务端 | `mcp/server.py` | 端点 `/mcp`，13 个工具（11 读 + 2 写），与 REST 共用同一把 Key |
| 技能包 | `skill_packs/`（manifest / catalog / installer） | 装上来只是"平台有了"，还要在空间启用 |
| 成本 | `cost/store.py` | 五类**计费口径**（问答/提取/采集/调度/长期记忆）；**能力口径只有四个**，两者别合并 |
| 告警与通知 | `alerts/` + `agent/notifier.py` | 租户级与个人级两套独立路径，个人级不回退租户级 |
| 审计 | `utils/audit_log.py` | 写操作与 API Key 调用都留痕 |
| 备份 | `background.py::run_backup` + `admin` 端点 | 仅超管，先挡掉中途会抛错的形状 |

---

## 十二、前端与部署

**四套前端**：

| 前端 | 形态 | 产物 |
|---|---|---|
| 门户 | 手写 Vue，CDN 引入，**无构建** | `static/*.html` + `static/js/*` |
| 采集台 / 提取台 / 调度台 | Vue3 + Vite 工程 | `static/crawl-dist/` `extraction-dist/` `agent-dist/` |

> 门户改完直接生效（`{{CACHE_VER}}` 按文件 mtime 换版本）；三个 Vite 工程改完**必须重新 build**
> 并提交产物，否则线上还是旧的。

**部署形态**：7 个容器 —— `octoever` / `reranker` / `asr` / `sandbox` / `chromadb` / `mysql` / `redis`。
`asr` 与 `sandbox` 是可选能力；`sandbox` 属默认服务但没有 healthcheck（空闲即正常）。
`src/` 以只读方式挂进主容器 ⇒ **改 `.py` 只要重启**；compose 里新增挂载卷必须 `up -d`（`restart` 不会重建容器）。

---

## 十三、扩展点（要加东西时先看这里）

| 想加 | 改哪 | 连带面 |
|---|---|---|
| 一个内置工具 | `agent/tools.py` 注册 + `build_tools` 分支 + `tests/test_agent_tools.py::MODULE_BUILTINS` + `build_tools` 抬头那张表 | 三处镜像必须同改；内置工具**绝不**碰 `enabled` 键 |
| 一种导出格式 | `utils/doc_export.py::EXPORT_FORMATS` + `_missing()` + 前端可预览后缀 | 附件预览与分享页各有一份口径 |
| 一个业务模块 | `module_gate.MODULE_LABELS` + `tenant_features` + 路由挂闸 + 前端 tab + 成本口径（可选） | 计费口径 ≠ 能力口径，加哪个先想清楚 |
| 一种指标 | 语义层指标定义（表型 / SQL 型） | 报告绑定落 `Metric.id`；改出厂口径对存量不生效 |
| 一个新大屏组件 | `utils/bigscreen_layout_store.py::WIDGETS`（唯一真值） | 前端按服务端目录渲染，别自己列一份 |
