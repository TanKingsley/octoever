> **本文是常用接口的**手写中文速查，为对接方准备，可能滞后于实现。
> 完整的、由代码自动生成的权威清单见 [Swagger UI](/api/docs) 与 [ReDoc](/redoc)。
> 两者不一致时，**以 Swagger 为准**。

## 一、通用约定

**Base URL**：所有接口都在 `/api/v1` 之下。

**认证**：两种方式，二选一。

```http
Authorization: Bearer <token>
```

或者复用登录时种下的 httpOnly 会话 Cookie（浏览器场景自动带上，无需手动处理）。

**登录拿 token**：

```bash
curl -X POST http://<host>/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"alice","password":"******"}'
```

返回：

```json
{
  "token": "eyJhbGciOi...",
  "user": { "username": "alice", "role": "analyst", "tenant_id": "t1" }
}
```

**错误响应**：统一是 FastAPI 的形状，看 `detail`：

```json
{ "detail": "用户名或密码错误" }
```

| 状态码 | 含义 |
|---|---|
| 400 | 参数不合法（缺必填、超长、不允许的文件类型等） |
| 401 | 未登录或 token 过期 |
| 403 | 已登录但**角色不够**，或**当前空间未开通该模块**（两种都在 `detail` 里说明原因） |
| 404 | 资源不存在，或**不属于你所在的租户** |
| 413 | 上传内容超过大小限制 |

**租户**：所有数据都按登录身份所属租户自动隔离，
**请求里传任何租户/用户字段都会被忽略**，不要试图用它切换身份。

**角色门**：文档里标注的「需 analyst」等，指的是 `viewer(20) < editor(40) < analyst(60) < admin(100) < super_admin(200)`
这一套级别，高一级自动包含低一级。

---

## 二、认证

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/auth/login` | 用户名密码登录，返回 token 并种下会话 Cookie |
| GET | `/auth/me` | 当前用户信息（角色、级别、能力表、租户列表）——**前端初始化必调** |
| POST | `/auth/refresh` | 续期 token |
| POST | `/auth/logout` | 登出，清除会话 |
| PUT | `/auth/password` | 修改自己的密码 |
| GET | `/auth/sessions` | 自己的登录会话列表 |
| DELETE | `/auth/sessions` | 踢下线指定会话 |

**`GET /auth/me`** 的返回是前端权限判断的唯一依据：

```json
{
  "username": "alice",
  "role": "analyst",
  "level": 60,
  "tenant_id": "t1",
  "tenant_ids": ["t1", "t2"],
  "permissions": { "query": 20, "semantic": 60, "system_config": 100 }
}
```

> 前端各处「按钮显不显示」都由 `level >= permissions[能力名]` 算出来。

**API Key（给外部程序用）**

在「用户中心 → API 密钥」签发，表头同样是 `Authorization: Bearer <key>`，
平台在校验登录 token 之前先认它 —— 两者对调用方是无感的替换。

- Key **绑定一个真实用户 + 单一空间**：它继承那个用户的角色与数据权限，
  给一把 viewer 用户的 Key 就是纯只读。
- 明文**只在签发时显示一次**，之后只能作废重签。
- `GET /auth/me` 对 Key 请求同样有效，可用来自检这把钥匙到底是谁。

---

## 三、查询与问答（核心）

> **整块需要当前空间已开通「数据问答」**，否则一律返回 **403**（`detail` 为「模块未开通：数据问答」）。
> 唯一不受影响的是 `/system` 与 `/health` —— 它们是排障入口，模块关掉时更要能用，
> 尤其是 `/health`（编排层靠它判容器存活）。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/schema` | 当前目标库的表结构（前端左侧面板的数据源） |
| POST | `/schema/index` | 重建 Schema 索引 |
| GET | `/schema/preview/{table_name}` | 预览某张表的数据 |
| POST | `/query` | **核心**：自然语言 → SQL（可选执行），一次性返回 |
| POST | `/query/stream` | 同上，但用 SSE 流式推送每个阶段的进度 |
| POST | `/execute` | 直接执行一段 SQL |
| POST | `/execute-curated` | 执行「已发布问题」里的预设问题（只接来源 id） |
| POST | `/export` | 把结果集导出为 XLSX / CSV |
| POST | `/format-sql` | SQL 格式化 |

### `POST /query`

请求体（`NLQueryRequest`）：

| 字段 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `question` | string | **必填** | 自然语言问题，1–2000 字 |
| `qa_mode` | string | `"sql"` | `sql` 走 NL2SQL 管线；`rag` 直接基于知识库回答 |
| `execute` | bool | `false` | **是否真的执行 SQL**。只想要 SQL 就传 false |
| `dialect` | string | `"SQL"` | 目标方言：`MySQL` / `PostgreSQL` / `SQLite` / `Oracle` |
| `include_explanation` | bool | `false` | 是否返回 SQL 的文字解释 |
| `include_insight` | bool | `true` | 是否生成数据洞察与推荐追问 |
| `enable_masking` | bool | `false` | 启用脱敏 |
| `kb_id` | string | null | RAG 模式的知识库 id；为空用租户默认库 |
| `folder_id` | string | null | RAG 按文件夹检索（跨其下全部库）。**与 `kb_id` 同时传时 `folder_id` 优先** |
| `datasource_id` | string | null | 数据源 id；为空用空间默认库 |
| `db_name` | string | null | 实例级数据源下的库名 |
| `db_names` | string[] | null | 实例级 MySQL **多库**；≥2 个触发跨库模式，与 `db_name` 互斥 |
| `top_k_schema` | int | 8 | Schema 检索的表数，1–50 |
| `top_k_fewshot` | int | 5 | Few-shot 示例数，0–20 |
| `max_rows` | int | null | 本次返回行数上限，1–5000 |
| `conversation_id` | string | null | 多轮对话 id，为空即单次查询 |
| `as_of` | string | null | **时间回溯**：crawl 版本 id 或 ISO 时间串 |

最小示例：

```bash
curl -X POST http://<host>/api/v1/query \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"question":"上个月华东区的销售额是多少","dialect":"MySQL","execute":true}'
```

响应（`SQLResult`）：

```json
{
  "question": "上个月华东区的销售额是多少",
  "sql": "SELECT region, SUM(amount) ... ",
  "explanation": "按区域汇总上个月订单金额",
  "executed": true,
  "columns": ["region", "total"],
  "rows": [["华东", 1234567.0]],
  "row_count": 1,
  "truncated": false,
  "retry_count": 0,
  "from_cache": false,
  "validation_errors": [],
  "execution_error": null
}
```

关键字段怎么读：

- `executed=false` → 只是生成了 SQL，没跑。
- `truncated=true` → 结果被行数上限截断了，需要加更严的筛选条件。
- `retry_count>0` → SQL 报错后被自动修正了几轮。
- `execution_error` / `validation_errors` 非空 → 本次没成功，看错误内容。

### `POST /query/stream`

请求体与 `/query` **完全相同**，响应是 SSE：

```
data: {"stage":"schema","...":...}

data: {"stage":"llm","...":...}
```

阶段顺序固定为：`schema → fewshot → cache → llm → validation → execution → done`。
前端就是靠它画出「实时处理窗口」的。

### `POST /export`

```json
{
  "format": "xlsx",
  "columns": ["region", "total"],
  "rows": [["华东", 1234567.0]]
}
```

`format` 取 `xlsx` 或 `csv`，返回文件流（带 BOM，Excel 直接打开不乱码）。

---

## 四、知识库与文档

### 知识库 `/kb`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/kb/list` | 全量知识库平铺列表（含所属文件夹名） |
| GET | `/kb/tree` | 按文件夹分组的树形结构 |
| POST | `/kb` | 新建知识库 `{"name":"...","folder_id":null}` |
| PUT | `/kb/{kb_id}` | 改名等 |
| PUT | `/kb/{kb_id}/config` | 改检索配置（切分、检索方式、重排等） |
| DELETE | `/kb/{kb_id}` | 删除知识库 |
| GET | `/kb/{kb_id}/docs` | 该库下的文档列表 |
| POST | `/kb/{kb_id}/upload` | 上传文档到该库 |
| POST | `/kb/{kb_id}/retrieve` | **按库检索**（正式接口，MCP 工具 `octoever_kb_search` 走这条） |
| POST | `/kb/{kb_id}/test-retrieve` | **检索测试**：看看能不能召回期望的段落（界面上「试检索」调试面板用的） |
| GET | `/kb/embed-models` | 可用的向量化模型 |
| GET | `/kb/rerank/models` | 可用的重排模型 |
| POST/PUT/DELETE | `/kb/folder`、`/kb/folder/{id}` | 文件夹增删改 |

检索测试请求：

```json
{ "question": "报销时限是怎么规定的", "top_k": 5, "search_method": "hybrid" }
```

> `/kb/{kb_id}/retrieve` 与 `/kb/{kb_id}/test-retrieve` **行为完全一样**，区别只在
> **语义承诺**：带 `test-` 的那个是界面上「试检索」调试面板用的，**不承诺返回结构稳定**；
> 不带 `test-` 的那个是对外接口（MCP 工具走它），**改动按兼容处理**。
> 对接请一律用 `/retrieve`。

### 文档 `/docs`

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/docs/upload` | 批量上传（multipart，单次最多 200 个、单个 ≤20MB） |
| GET | `/docs` | 文档列表 |
| GET | `/docs/{doc_id}` | 文档详情 |
| GET | `/docs/{doc_id}/content` | 解析后的正文 |
| GET | `/docs/{doc_id}/chunks` | 切分后的分块列表 |
| PUT | `/docs/{doc_id}/chunks/{chunk_index}` | 手动修正某个分块 |
| POST | `/docs/{doc_id}/process` | 触发解析处理 |
| POST | `/docs/{doc_id}/reprocess` | 重新解析 |
| DELETE | `/docs/{doc_id}` | 删除 |
| POST | `/docs/batch-delete` | 批量删除 |
| POST | `/docs/test-retrieve` | 跨库检索测试 |

上传用 multipart，字段名是 `files`（可重复）：

```bash
curl -X POST http://<host>/api/v1/docs/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F 'files=@合同A.pdf' -F 'files=@合同B.pdf'
```

> 上传只是**入库**，不会同步解析。解析由提取任务引擎或后台处理驱动。

---

## 五、智能提取 `/extraction`

**整块需要 analyst 及以上。** 每个接口都要在路径上加前缀 `/api/v1/extraction`。

> **整块还要当前空间已开通「智能提取」**，否则一律返回 **403**（`detail` 为「模块未开通：智能提取」）。
> 三个例外：`POST /extraction/tasks/{id}/retry`、`POST /extraction/tasks/{id}/resume`
> 与 `GET /extraction/tasks/{id}/progress` **不受闸门影响** —— 它们续跑的是**已经进入系统**的任务，
> 不是新工作。所以关掉模块之后，原先排队的任务仍然跑得完、进度仍然看得到。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET/POST | `/tasks` | 任务列表 / 新建抽取任务 |
| GET | `/tasks/{task_id}` | 任务详情 |
| POST | `/tasks/{task_id}/pause` | 暂停 |
| POST | `/tasks/{task_id}/resume` | 继续 |
| POST | `/tasks/{task_id}/cancel` | 取消 |
| POST | `/tasks/{task_id}/retry` | **重试失败项**（只重跑失败的那部分） |
| POST | `/tasks/{task_id}/schedule/toggle` | 开关定时调度 |
| POST | `/tasks/_validate_dir` | 校验服务器目录路径是否可用 |

以及配置面：`/extraction/configs`、`/extraction/models`（模型池）、`/extraction/chains`（任务链）、
`/extraction/results`（结果）、`/extraction/review`（审校）。

---

## 六、爬虫采集 `/crawl`

> **整块需要当前空间已开通「爬虫采集」**，否则一律返回 **403**（`detail` 为「模块未开通：爬虫采集」）。
> 该闸门**只拦新工作**：手动触发、定时到点都拦，但**已经排队的失败重试照常执行**（它续的是既有任务）。
> 定时触发被拦时接口侧表现为 409（与「配额耗尽」同一个码），不会建失败 run、也不会发告警。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/crawl/config` | 运行配置（快照 TTL、SSRF 开关、域名黑名单、审批流有效值） |
| GET | `/crawl/quota` | 租户每日抓取配额用量 |
| GET | `/crawl/sources` | 采集源列表（含运行状态） |
| GET | `/crawl/usage` | 资源大盘聚合（近 14 天趋势 + 按源排行 + 存储占用） |
| GET | `/crawl/templates` | 解析模板目录（内置 + 本租户用户模板） |
| POST | `/crawl/templates` | 新建用户模板（**需 admin**） |
| GET | `/crawl/cron/describe` | cron 表达式翻译成人话 + 未来 3 次执行时间 |
| GET | `/crawl/sources/pending` | 超管审批队列 |

配额返回示例：

```json
{ "daily_pages": 10000, "used_today": 234, "remaining": 9766 }
```

> `remaining` 为 `null` 表示每日不限量。

---

## 七、成本 `/cost`

| 方法 | 路径 | 需要角色 | 说明 |
|---|---|---|---|
| GET | `/cost/models` | analyst | 成本模型列表（计费方式、单价、预算） |
| GET | `/cost/models/available` | analyst | 可用于「选择模型」的候选项 |
| POST | `/cost/models` | analyst | 新建成本模型 |
| PUT | `/cost/models/{identifier}` | analyst | 修改 |
| DELETE | `/cost/models/{identifier}` | **admin** | 删除 |
| POST | `/cost/models/{identifier}/check` | analyst | 估算指定模型的 QPS 与花费 |
| GET | `/cost/stats` | analyst | 租户级汇总 |
| GET | `/cost/models/{identifier}/records` | analyst | 某模型的调用明细 |
| GET | `/cost/my-usage` | **无门** | **当前用户本人**的消耗 |

**`/cost/my-usage`** 是唯一不设角色门的成本接口——
每个用户都该看得到自己的花销。它**只按登录身份统计**
（用户名从服务端注入的身份里取，请求里塞 `?username=xxx` **不会**生效）：

```bash
curl "http://<host>/api/v1/cost/my-usage?days=30&limit=100" \
  -H "Authorization: Bearer $TOKEN"
```

> ⚠️ `GET /cost/models` 返回的是 `{"models": [...]}`，**不是裸数组**。

---

## 八、告警 `/alerts`

| 方法 | 路径 | 层级 | 说明 |
|---|---|---|---|
| GET/POST | `/alerts/rules` | 租户级 | 规则列表 / 新建（需 analyst） |
| PUT/DELETE | `/alerts/rules/{rule_id}` | 租户级 | 改 / 删规则 |
| POST | `/alerts/rules/reorder` | 租户级 | 调整规则顺序 |
| GET/PUT | `/alerts/channels/{channel_type}` | 租户级 | 读 / 改某个类型的渠道 |
| POST | `/alerts/channels/{channel_type}/test` | 租户级 | 测试该渠道能否送达 |
| GET/POST | `/alerts/my-rules` | 个人级 | 我自己的告警规则（需 editor） |
| PUT/DELETE | `/alerts/my-rules/{rule_id}` | 个人级 | 改 / 删我自己的规则 |
| GET/PUT | `/alerts/my-channels/{channel_type}` | 个人级 | 我自己的通知渠道 |
| POST | `/alerts/my-channels/{channel_type}/test` | 个人级 | 测试我自己的渠道 |
| GET | `/alerts/my-history` | 个人级 | 我收到的告警投递历史 |
| GET/POST | `/alerts/rule-templates` | — | 规则模板库 |

> 注意渠道是**按类型键控**的（`{channel_type}` 如 `email`、`webhook`），不是按 id。
> 租户级与个人级是**两套独立路径**（`/channels` vs `/my-channels`），不共用。

**告警分两层，配置前先想清楚配的是哪一层：**

- **租户级**：在门户「系统配置 → 告警渠道」里配，向整个租户的相关人发通知。需 analyst 及以上。
- **个人级**：在「用户中心 → 通知渠道」里配，**只投给配置者本人**。需 editor 及以上。
  个人渠道**没配就是跳过，不会回退到租户级渠道**。

> 测试渠道接口在渠道未启用时返回的是 **HTTP 200 且 `{"ok": false}`**，不是 4xx——
> 调用方要读 `ok` 字段，不能只看状态码。

---

## 九、分享与看板

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/shares` | 为一次查询结果生成分享链接 |
| GET | `/shares/list` | 我创建的分享列表 |
| GET | `/shares/{sid}` | **匿名可读**的分享内容（分享页靠它渲染） |
| DELETE | `/shares/{sid}` | 撤销分享 |
| GET/POST | `/boards` | 业务看板列表 / 新建（新建需 editor） |
| POST | `/boards/{bid}/cards` | 往看板里固定一个结果 |
| GET | `/boards/{bid}/results` | 看板内各卡片的取数结果 |

---

## 十、智能调度、报告与全局大屏

> **前置**：`/agent` 与 `/reports` 整族都过**智能调度模块闸**（空间没开通 ⇒ 403），
> `/reports` 的路径前缀虽是资源族，闸门仍归智能调度。

### 智能调度 `/agent`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/agent/tools` | 本空间**实际可用**的工具清单 |
| GET/PUT | `/agent/config` | 运行参数（轮数上下文、预算、工具启停、能力包等） |
| POST | `/agent/run` | **开始一次提问**，返回 `text/event-stream`（SSE） |
| GET | `/agent/conversations` | 我的历史对话（只列有轮次的、最近 30 天、最多 100 条） |
| GET/PATCH/DELETE | `/agent/conversations/{conv_id}` | 读 / 改名 / 删 |
| POST | `/agent/attachments` | 上传会话附件 |
| GET | `/agent/attachments` | 我的全部附件（「文件」屏的数据源） |
| GET | `/agent/attachments/{conv_id}/{aid}` | 下载原件；`?inline=1` 供页内预览 |
| GET | `/agent/attachments/{conv_id}/{aid}/text` | 文本预览（服务端解析过的前若干字） |
| GET/POST/DELETE | `/agent/attachments/{conv_id}/{aid}/share` | 读 / 建 / 撤**匿名分享**（`expire_hours`，0 = 永久） |
| PUT | `/agent/attachments/{conv_id}/{aid}/content` | 编辑文本类附件 |
| PUT | `/agent/attachments/{conv_id}/{aid}/cell` | 改网格里的一个单元格 |
| GET | `/agent/tasks` | 未走完的任务（暂停 / 等审批 / 等补充信息） |
| GET | `/agent/tasks/{task_id}/trace` | 某次运行的逐轮轨迹 |
| POST | `/agent/tasks/{task_id}/pause` · `/resume` · `/stop` | 生命周期控制（202，异步生效） |
| POST | `/agent/tasks/{task_id}/decisions/{did}/approve` · `/reject` | 人工审批 |

> **SSE 终止语义**：一次流**恰好**一个终止事件。漏发等于调用方永远在等 —— 这是契约，不是实现细节。
>
> **附件接口是 `/agent` 下的，但它服务的是「文件」屏** —— 业务数据，不是平台配置。

### 报告 `/reports`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET/POST | `/reports/templates` | 模板列表 / 新建（可存个人模板） |
| PUT/DELETE | `/reports/templates/{template_id}` | 改 / 删 |
| GET/POST | `/reports/plans` | 定期报告计划列表 / 新建 |
| PUT/DELETE | `/reports/plans/{plan_id}` | 改 / 删 |
| POST | `/reports/plans/{plan_id}/run` | 立即跑一次 |
| POST | `/reports/bindings/check` | **试绑**：返回这份绑定能取到哪些数、哪些空槽 |
| POST | `/reports/preview` | 预览（**不落文件**） |
| POST | `/reports/generate` | 生成并落文件 |
| GET | `/reports/runs` · `/reports/runs/{run_id}` | 运行记录 |
| GET | `/reports/runs/{run_id}/file` | 下载这次生成的文件 |
| POST | `/reports/free` | 一次性自由报告（不绑计划） |
| GET | `/reports/mail-status` | 邮件送达配置是否可用 |

### 全局大屏

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/stats/bigscreen` | 运行大屏数据（`?fresh=1` 绕过缓存） |
| GET | `/stats/bigscreen/geo` | 地图下钻（按城市码） |

> 大屏按 `(空间, 是否管理员)` 做缓存；**成本 / 审计 / 通知**三块对非管理员返回 `denied`，
> 调用方要把 `denied` / `error` / `disabled` 与真实的 `0` 分开渲染。

---

## 十一、MCP 服务端（给外部 AI 客户端）

除了上面这些 REST 接口，平台还把一组能力以 **MCP（Model Context Protocol）工具**的形式暴露出去，
供 Claude Desktop、MCP Inspector 这类**外部 AI 客户端**直接调用。

| | |
|---|---|
| **端点** | `/mcp`（streamable HTTP，无状态，不依赖会话粘性） |
| **鉴权** | `Authorization: Bearer <API Key>` —— **与本文其余接口共用同一把 Key**，在「用户中心 → API 密钥」签发 |
| **服务名** | `octoever` |

> **要不要给外部 AI 写权限，是你在签发 Key 时选的。**
> 给一把**绑定 `viewer` 用户**的 Key，它就只能调下面那批只读工具 —— 这就是只读集成，
> 不需要任何额外配置。只有想放开写操作，才需要换一把绑定 `editor` 及以上用户的 Key。

### 可用工具（13 个）

**只读（11 个）**——一把 `viewer` 的 Key 即可调用：

| 工具 | 作用 |
|---|---|
| `octoever_query` | 自然语言查数据（等价 `POST /query`） |
| `octoever_schema_describe` | 当前目标库的表结构 |
| `octoever_schema_preview` | 预览某张表的数据 |
| `octoever_kb_list` | 知识库列表 |
| `octoever_kb_search` | 知识库检索 |
| `octoever_sources_list` | 采集源列表 |
| `octoever_crawl_status` | 某次采集的进度（按 `run_id`） |
| `octoever_crawl_quota` | 当日采集配额用量 |
| `octoever_extraction_configs_list` | 提取配置列表 |
| `octoever_extraction_status` | 提取任务状态（按 `task_id`） |
| `octoever_describe_capabilities` | **能力发现**：当前空间开通了哪些模块、装了哪些语义包 |

**写（2 个）**——需要 `editor` 及以上：

| 工具 | 作用 | 到什么程度 |
|---|---|---|
| `octoever_crawl_run` | **立即对某个采集源跑一轮采集** | 🔴 真实打第三方站点 + **烧掉当日抓取配额**，不可撤销 |
| `octoever_schema_reindex` | 重建 Schema 索引 | 🟡 只是重算派生索引，可从数据源再算出来 |

> 工具的 `description` 里，写操作一律以「**【写操作】**」开头 —— 接入方据此决定要不要先问用户。

### 写工具的三个行为，接入方必须知道

1. **`octoever_crawl_run` 不是幂等的。** 隔一会儿用同样的参数再调一次，
   **会真的起第二轮采集、再烧一次配额**。
2. **同一轮进行中重发 → `409`**。这时**不要重试** —— 改用 `octoever_crawl_status`
   查那次进行中的采集（响应体里带 `run_id`）。配额用尽则是 `429`，**重试无用**。
3. **`octoever_schema_reindex` 是幂等的**，重复调只是白重建一次索引。

> 上述 409 / 429 返回的都是**给模型读的中文说明**，不是裸状态码 —— 里面直接写了下一步该做什么
> （例如「不要重试，改用 octoever_crawl_status」）。接入方把它原样交给模型即可。

### 接入前要确认的三件事

> ⚠️ **工具清单对所有调用方是同一份。** 这是 MCP 规范的要求（列表不得因连接而异），
> 于是**模块被关掉的空间，外部 AI 仍然看得见对应工具**，只是调用时才返回 `403`。
> 接入方应当先调 `octoever_describe_capabilities`，或按 403 的 `detail` 提示处理。

> ⚠️ **没有的工具**：
> 不暴露 `/execute`（直接跑任意 SQL）；
> 也没有任何「创建 / 删除提取任务」的工具 —— 提取任务缺少幂等保证，
> 重复提交会重复消耗模型额度，所以在补齐之前不开放。

> ⚠️ **部署方注意**：服务端有 `MCP_ALLOWED_HOSTS` 白名单，**默认只含 localhost**。
> 生产环境必须显式配上真实域名，否则 MCP 请求一律返回 **421**。
> 白名单**不支持 `*` 通配**，只能写精确主机名，端口可用 `host:*` 通配。

---

## 十二、对接建议

1. **先调 `GET /auth/me`** 拿到角色与能力表，再决定界面上给用户显示哪些入口——
   不要自己在前端硬编码角色判断。
2. **长问题用 `/query/stream`**，用户能实时看到进度；一次性接口在复杂问题上可能等几十秒。
3. **只想要 SQL 就传 `execute: false`**，避免在生产库上跑出意料之外的查询。
4. **注意 `from_cache`**：命中缓存的返回可能不含最新的库内数据。
5. **分页**：列表类接口普遍接受 `page` / `page_size`（`/crawl/usage`、`/cost/my-usage` 的 `limit` 等），
   以 Swagger 上的签名为准。
6. **接的是外部 AI 客户端**（Claude Desktop 之类）而不是自己的代码，走**第十一节**的 MCP 端点，
   不用逐个对接 REST；两者**共用同一把 API Key**，权限也同样由 Key 绑定的用户决定。

---

> 再次提醒：本文**手写**，可能滞后。完整参数与最新变更请查 [Swagger UI](/api/docs) 或 [ReDoc](/redoc)。
