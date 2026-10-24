# MCP 服务端设计（平台能力对外暴露）

> **状态：✅ P0 只读打通已实现（2026-09-22，11 个只读工具）**
> —— ⚠️ **这句不是终态**：本行下方 9 行处另有「**共 13 个工具**」的状态更新（P0b 写工具 + P1）。
> 只读这一行会读到过期的工具数，**往后读两行**。实测复核出的偏差见下方「实现勘误」。
> 三姊妹篇的第三篇。
> [① 租户能力开关](tenant-capability-design.md) 决定「**哪个租户能用哪个模块**」；
> [② 对外集成凭据](api-key-design.md) 决定「**谁在以哪个租户的身份调用**」；
> ③（本篇）决定「**这些能力以什么形状交给外部 agent**」。
>
> **依赖关系是硬的**：③ 必须在 ② 之后——没有 ②，③ 没有任何可用的鉴权输入（见 ② §0 Q3）。
> 本篇沿用 ①② 的标记：**🟢 已定** = 架构/规范强制；**🟡 建议** = 待拍板。
>
> ✅ **状态更新（2026-09-22）：P0 只读 + P0b 写工具 + P1 已实现，线上共 13 个工具**
> （11 只读 + 2 写）。设计稿规划的是 14 个（3 个写）——`octoever_extraction_run`
> 实测无幂等**不发**（R5/E21），`stdio 薄桥` 有意不做（§11 P1）。下面这份勘误是实现期
> **在真 uvicorn + 真 TCP 上实测**得到的，**按团队惯例显式列出、不静默改写正文**。

---

## 🔴 实现勘误（2026-09-22，实测复核）

本篇 §4「形态：挂载」那一段**照字面写会得到三个全都不可用的结果**，而且三个都**不报错**——
只是 404 / 每次 RuntimeError / 每次 421。这是本篇最需要先读的一节。

### 🔴 会直接写出 bug 的

| # | 正文说 | 实际 | 后果 |
|---|---|---|---|
| **E1** | §4 `app.mount("/mcp", mcp.streamable_http_app())` | `streamable_http_app()` **内部已经把端点挂在 `/mcp`**（默认 `streamable_http_path="/mcp"`） | 真实端点变成 `/mcp/mcp` ⇒ **404**。必须传 `streamable_http_path="/"` |
| **E2** | §4/§14.2 只字未提 lifespan | **子应用的 lifespan 永远不会跑** —— `Mount` 只匹配 http/websocket 两种 scope，`Router` 在 lifespan scope 上直接 `return`，不遍历子路由 | `session_manager.run()` 没进 ⇒ **每次调用 `RuntimeError: Task group is not initialized`**。必须在 `main.py` 自己的 lifespan 里进 |
| **E3** | §4「四个接入检查项」无 host/origin | SDK **默认开 DNS-rebinding 保护且只允许 localhost** | nginx 后面带真实 `Host` 的请求**一律 421**，且发生在任何 MCP 逻辑之前（日志里都看不出是我们的代码）。必须显式配 `TransportSecuritySettings` |
| **E20** | §6.1 工具表：`octoever_query` → `POST /query`（**非** SSE），还特意加粗强调 | 🔴 **这条是错的，而且是本篇里唯一一条"上线后真炸了"的**（2026-09-22，MCP Inspector 实测 `httpx.ReadTimeout`）。理由不是"流式更快"——总耗时一模一样——而是 **httpx 的读超时是「每次读」的超时**：非流式 `/query` **整条流水线跑完才吐第一个字节**（时间解析 LLM → 取 schema → Prompt → SQL 生成 LLM → 执行 `sql_timeout=30` → 修复重试 `sql_fix_timeout=45`×2 → 解读 LLM，分钟级），而超时值是 30 秒 ⇒ **必炸**。改走 `POST /query/stream`：阶段事件把连接焐热（SQL 生成阶段还逐 token 推 `llm_delta`），超时只需覆盖**两个事件之间的最大间隔**——一个有上界、看得见摸得着的数 | 工具打回非流式端点就复发。<br>配套：读超时另立 `LOOPBACK_STREAM_READ_TIMEOUT`（120s，覆盖最慢的静默操作 `sql_timeout=30`）而**不是**把全局超时调大——后者是"猜一个够大的数"，随模型与数据规模无上限地涨。<br>另注：流式端点把行数按 `sse_rows_cap`（500）截断，非流式的 `max_result_rows` 是 1000 |

### 🔴 E21 —— §6.1 的写组是**三个**，实际只发了**两个**（R5 实测后砍掉一个）

| | |
|---|---|
| **正文说** | §6.1 写组三个：`octoever_crawl_run` / `octoever_extraction_run` / `octoever_schema_reindex`；§7.3 表格把提取那格标成「⚠️ 待确认」 |
| **实测结论** | **确认会重复触发**，而且比 §7.3 猜的更彻底。三条证据：<br>① `POST /extraction/tasks`（[routes_extraction_task.py:101](../../src/octoever/api/routes_extraction_task.py#L101)）**完全没有幂等**——每次调用都 `create_task()` 造**一个新 id 的行**，随即 `asyncio.create_task(engine.run_task(t.id))`；<br>② 提取那套 DB 乐观锁锁的是**「同一个任务行的执行权」**（[store.py:709](../../src/octoever/extraction/store.py#L709) 的 `claim_task`，条件是 `ET.id == task_id`），拦的是「同一任务被多 worker 重复执行」，**不是**「同一请求重复提交」——新行 = 新 id = 这层锁天然放行；<br>③ [engine.py:193](../../src/octoever/extraction/engine.py#L193) 那句「任务已在运行中」也是按 `task_id` 查的，对 create 路径无效 |
| **后果** | 规范移除 SSE 续传后，「客户端断线换个 request id 重发」是**规范假定会发生的事**。N 次重发 = N 个任务行 = **N 倍 LLM token**（§6.1 自己标的副作用就是「烧 LLM token + 可能写业务库」） |
| **本批处置** | **不发 `octoever_extraction_run`**。写组只上两个：`octoever_crawl_run`（同源并发守卫是**现成的**，但那道守卫的覆盖范围**比 §3.3 说的窄**，见 **E22**）与 `octoever_schema_reindex`（重复调只是白重建一次索引）。<br>修法（Idempotency-Key / 同 config 单飞 / 只在 MCP 层挡）**待定**，修好之前不发。<br>🔴 守卫：[tests/test_mcp_annotations.py](../../tests/test_mcp_annotations.py) 的 `test_write_group_is_exactly_the_expected_two` —— 谁照着 §6.1 的表把第三个补上，当场红 |

> 📌 **§7.3 的错误映射已落地**：`errors._NEXT_STEP` 给 `(octoever_crawl_run, 409/429)`
> 追加可操作提示（「**不要重试**，改用 `octoever_crawl_status`」），**按工具区分**——
> 通用的 429 兜底是「请稍后重试」，而那句话对写工具恰恰是**错的指令**。

### 🔴 E22 —— §3.3/§7.3 说「爬虫的幂等性已经存在」，**只对了一半**

| | |
|---|---|
| **正文说** | §3.3 标题「爬虫的**幂等性已经存在**」、§7.3 表格给 `octoever_crawl_run` 打 ✅「已有」，处置写「重发得到 409 **或命中在跑的那次**」 |
| **实测结论** | 那道守卫的覆盖范围比正文说的小，而且是**拒绝**语义而不是复用语义：<br>① 进程内快检（[runner.py:205-207](../../src/octoever/crawl/runner.py#L205-L207)）与 `_RunLease` 租约（[runner.py:213-216](../../src/octoever/crawl/runner.py#L213-L216)）都只在**那一轮真的还在跑**时抛 `RuntimeError` → 409。**没有**任何「返回同一个 run_id」的分支；<br>② `find_active_run` 的命中不算复用 —— 持锁成功本身就意味着「无活持有者」，所以那条 running 残留行被当成**崩溃残留直接接管**（[runner.py:222-229](../../src/octoever/crawl/runner.py#L222-L229)），不是「命中在跑的那次」 |
| **后果** | **连发两次（第一次已跑完）会真的起第二轮采集**，再烧一次配额。规范对 `idempotentHint` 的定义是「重复调用不会产生额外效果」⇒ **不成立** |
| **本批处置** | `_WRITE_CRAWL` 的 `idempotent_hint` 定为 **`False`**（`server.py:76-92`，注释里写明别改回 True）。<br>对客户端影响很小 —— `destructive_hint=True` 已经保证每次调用先问用户；但**注解写错会让「断线重发」被客户端当成安全操作**，而那正是 §7.3 要防的事。<br>🔴 守卫：`test_annotations_match_expectations` 的期望值是 `(False, True, False, True)`，改回 `True` 当场红（变异 ⑬） |
| **仍未做** | 真正的幂等（Idempotency-Key / 同源单飞改成**复用**在跑的 run 而不是 409）没有实现。这是 §7.3 那条「规范移除续传 ⇒ 客户端会重发」的**未结项**，与 E21 的提取侧修补是同一类问题 |

> 📌 这条的教训与 E20 同型：**设计稿把「有个守卫」当成了「幂等」**。
> 判据要用规范的定义（重复调用有没有额外效果），不能用「有没有并发锁」代替。

### 🔴 关于「钉住 SDK v2」：v2 的真实形状与预期不同

| # | 正文说 | 实测（`mcp==2.2.0`） |
|---|---|---|
| **E14** | §6.2 写 `annotations={"readOnlyHint": True, ...}`（dict） | 装饰器收的是 **`ToolAnnotations` 对象不是 dict**，且字段是 **snake_case**（`read_only_hint` 等），序列化到线上**才是** camelCase。用 `ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)` |
| **E15** | §12 风险表写 `allowed_hosts=["*", "*:*"]` | `_validate_host` **没有通配**：只认精确串，或 `host:*` 端口通配。写 `"*"` **一个 host 都匹配不上** ⇒ 全 421（「想省事写星号」的直觉在这里是反的） |
| **E16** | §4 `app.mount("/mcp", ...)` | `Mount` 的正则是 `^/mcp/(?P<path>.*)$` —— **裸 `/mcp` 不匹配** ⇒ Starlette 回 **307**；而 httpx 默认 `follow_redirects=False` ⇒ 客户端直接失败。本实现改用 **ASGI shim + 两条 `Route`**，`/mcp` 与 `/mcp/` 都是 200 |
| **E17** | §13.1 验收「POST 一个规范形状的 tools/call」 | 2026-07-28 **无状态**协议要求 `params._meta` 带两个保留键（`io.modelcontextprotocol/protocolVersion` / `io.modelcontextprotocol/clientCapabilities`），且 HTTP 头 `MCP-Protocol-Version` / `Mcp-Method` 要与 body 自洽 ⇒ 否则 **400**。写测试夹具时必须带上 |

### 🟠 会让人写错地方的

| # | 正文说 | 实际 |
|---|---|---|
| **E8** | ①②③ 三篇都称 `_PAGES` 在 `middleware/tenant.py` | 在 [main.py](../../src/octoever/main.py)（**当前 `:448`**），且在 `if static_dir.exists():` **里面** |
| **E11** | §14.2「登记 CATEGORY_MAP 的 MCP 工具调用 action」 | **建议不登记**（本实现即如此）：回环调用**已经在真端点上审计过**（带绑定用户名 + ② 的 key 名），MCP 层再 import `utils.audit_log` 会**为了一条无新信息量的记录破坏 §8.2 的 import 红线**。工具名改由 `X-Octoever-MCP-Tool` 请求头流到内层端点 |
| **E12** | §6.6 用 `if role in ("analyst", ...)` 裁剪能力 | 改成 **能力探针**（拿真实端点的 200/403 判定）。按角色裁剪等于把角色表**镜像到第二处**，那份表一定会跟 `require_permission` 走散 |
| **E13** | §6.2 未提 `openWorldHint` | 11 个只读工具读的是**本平台自己的数据**，应显式 `open_world_hint=False` |
| **E19** | §14 改动文件清单**没提依赖清单** | 必须把 `mcp` 加进 [pyproject.toml](../../pyproject.toml) 与 [requirements.txt](../../requirements.txt)。🔴 因为 `main.py` 在**模块级** import 它 —— 漏了不是「MCP 不可用」，而是**整个应用起不来**（连登录页都没有）。这是本次新增的一条 |


> 🔴 **E13 的孪生兄弟（正文没写，但同样会让客户端行为出错）**：`destructiveHint`
> 在规范里**默认是 `true`**。省略它 = 每一次无害查询都弹一个「此操作可能造成破坏」的确认框。
> 已用测试钉死「必须是显式 `False`」。

> **三条红线（正文 §8）在实现里各自有测试**：import 红线 →
> [tests/test_mcp_import_boundary.py](../../tests/test_mcp_import_boundary.py)（含**变异用例**：
> 注入一行业务 import 必须变红）；回环必须真 TCP → `tests/test_mcp_client.py` 断言
> `ASGITransport` 不出现在 AST 里；`/mcp` 必须被 `TenantMiddleware` 盖住 →
> [tests/test_mcp_mount.py](../../tests/test_mcp_mount.py)（含**正向对照**：陌生 Host 必须 421）。

---

## §0 三个最常被问的

### Q1：MCP 规范刚大改，现在做会不会踩空？

**不会，而且这次大改的受益方正是我们。**

当前规范 revision 是 **`2026-07-28`**（被多方称为 MCP 发布以来最大的一次修订，核心是**无状态化**）。它移除了 `initialize`/`initialized` 握手和 `Mcp-Session-Id`，SSE 续传（`Last-Event-ID`）也一并移除——**服务端不再需要为连接保存任何状态**。

> 👉 对我们这种**多租户、要水平扩**的服务：无状态化意味着**不需要粘性会话、不需要 Redis 会话存储**，可以直接跑在 round-robin LB 后面。这是本次修订对我们最有利的一点。

代价有一条，而且正好落在 ③ 的设计上：

> 🔴 **跨调用的状态必须由我们自己 mint 一个显式 handle 当普通工具参数传**（如 `run_id` / `task_id`），不能再靠连接会话。

**好消息**：我们的平台**本来就是这么设计的**——爬虫跑批和提取任务都是「立即返回 id + 轮询」（§3.2）。所以这条代价我们**不用付**。

**兼容性**：官方 Python SDK v2 用同一个 `MCPServer` **同时服务 2025 时代和 2026 时代的客户端**，零配置。规范承诺 2025-11-25 至少再支持 12 个月。

### Q2：要不要单独部署一个 MCP 服务？

**不。挂进现有 FastAPI app，不新增容器。**

理由有三条，其中一条是**红线**：

1. 复用同一个鉴权中间件——② 的 API key 校验**自动生效**，不用写第二份。
2. **docker-compose 现在 5 个服务**（octoever / reranker / chromadb / mysql / redis），新增一个容器要付的是持续运维成本，不是一次性成本。
3. 🔴 **同进程才能让「HTTP 回环」这条红线变得可验证**（§8）——见下。

### Q3：要不要做 stdio？

**不做为主形态，可选加一个极薄的兼容壳。**

当前生态：Claude Code / Cursor / VS Code / Codex / Zed **都原生支持远程 Streamable HTTP**。真正只剩 stdio 的是 **Claude Desktop 的本地配置文件那条路径**（它的远程能力走 Anthropic 云端的 Connector，不是本地直连）。

而 HTTP+SSE（老式双端点）在 2026-07-28 里**已正式标为 Deprecated**。所以：

| 形态 | 结论 |
|---|---|
| **Streamable HTTP** | ✅ **唯一正式实现**（唯一真实代码路径） |
| stdio | ⚪ 可选薄桥，指向**同一个端点、同一套凭据**。不做主形态 |

> 🔴 **反过来（让 stdio 代理成为主形态）会在每次规范演进、每次鉴权升级、每次加客户端时都多维护一条链路，收益为负。**
>
> ⚠️ **2026-09-30 交叉引用**：⑤ 的 MCP **客户端**侧新增了 stdio 传输
> （[mcp-client-design.md §6.1-rev](mcp-client-design.md)）—— 那是**反方向**
> （我们作为客户端去连别人的 stdio server）。⛔ 本节结论（**我们自己的服务端不做
> stdio 主形态**）**一个字不变**，只加这句免得被读成同一件事。

---

## §1 目标与非目标

### 1.1 目标

1. 外部 agent（Claude Code / Cursor / 自建 agent）能**发现并调用**平台的采集、提取、查询、知识库、schema 能力。
2. 鉴权**复用 ② 的 API key**——不引入第二套凭据。
3. **租户隔离与能力门控自动生效**（v 不重复实现）。
4. **读/写风险分级**——只读是默认，写操作需要更高角色 + 明确授权。
5. **不新增容器、不新增凭据、不改前端**。

### 1.2 非目标

- **不做 OAuth 2.1 / RFC 9728**（见 §2 D3）。
- **不用 MCP Tasks 扩展**（见 §2 D5）。
- **不做 MCP client**（⑤，另一篇）。
- **不自动从 OpenAPI 生成工具**（见 §6.5）。
- **不暴露全部 200+ 端点**（见 §6.4）。

---

## §2 决策记录

### D1 🟢 已定｜传输：Streamable HTTP，单端点、POST-only

规范的硬性要求（2026-07-28 起）：

- **单端点**（惯例 `/mcp`），**POST-only**；**GET 返回 405**。
- **没有 `initialize` 握手，没有 `Mcp-Session-Id`**。协议版本、客户端能力随**每个请求**通过 `_meta` 携带。
- 必需 header：**`MCP-Protocol-Version`**、**`Mcp-Method`**、**`Mcp-Name`**（`tools/call` 等需要）。缺或与 body 不符 → `HeaderMismatch`(-32020) + HTTP 400。**网关/LB/WAF 不解析 body 就能路由和限流**——这正是它们存在的理由。
- 客户端开头可调 **`server/discover`**，**服务端 MUST 实现**（SDK 会处理）。
- 响应可以是单个 `application/json`，也可以是**请求作用域的 SSE 流**。

> ✅ 这些都由 SDK 负责。**我们只需把 `streamable_http_app()` 挂到 `/mcp`。**

### D2 🟢 已定｜位置：挂进现有 FastAPI app（`app.mount`），**不新增容器**

🔴 **关键确认**：`app.add_middleware` 注册的中间件**包裹整个 app，包括 `mount` 进来的子应用**。所以 `/mcp` 请求**会走完整的 `TenantMiddleware`**——② 的 API key 校验和 ① 的门控**自动生效**。

> ⚠️ 如果哪天有人为了「性能」把 MCP 拆成独立进程，**这两道闸门就都没了**——那是一次静默的安全降级。所以拆分的代价要写在这里。

**不要**把 `/mcp` 加进 `_PUBLIC_PREFIXES` / `_PUBLIC_EXACT`（[tenant.py:33-54](../../src/octoever/middleware/tenant.py#L33-L54)）。它不在里面，**默认就是受保护的**——这正是我们要的。

### D3 🟡 建议｜鉴权：复用 ② 的 API key，**不做 OAuth**

**规范侧**：MCP 规范说 HTTP transport **SHOULD** 遵循其授权规范（= OAuth 2.1 + PKCE + RFC 9728）。但 authorization 本身是 **OPTIONAL**——不实现它，等于声明「我用自己的访问控制」，**不违规，只是不受规范的授权保护**。

**生态现实**：有调查称生产环境的远程 MCP server 里**约 53% 用 static API key，仅约 8.5% 用 OAuth**（单一来源，谨慎引用）。

**我们的判断**：**先 static API key**（= ② 的那把 key），理由：

| 理由 | 说明 |
|---|---|
| ② 已经建好了 | 可吊销、绑租户、绑用户、有审计。OAuth 要另建一套 |
| 代码客户端零摩擦 | Claude Code `claude mcp add --transport http ... --header "Authorization: Bearer oct_..."` 直接可用 |
| 落后者是图形客户端 | Claude.ai / Desktop 的 Custom Connectors UI **没有自定义 header 输入框**——但它的连接由 Anthropic 云端发起，**要求公网可达**，这本身就排除了内网部署，是另一类客户 |

🟡 **如果将来要接 Claude 图形客户端**：再补 OAuth 2.1 + `/.well-known/oauth-protected-resource`。**但有一条规范细节必须遵守**：

> 🔴 **只支持 static token 时，就绝对不要发 `WWW-Authenticate` header。** 发了会把客户端误导进 OAuth 发现流程，然后卡死。

### D4 🟢 已定｜工具粒度：一个动作一个工具，**读/写必须拆成不同工具**

两个理由，第二个是硬的：

1. **往返成本**：每个 model↔server 往返都有成本，「一个动作一个工具」把编排决策留给模型，但比巨型 action 工具更可控。
2. 🔴 **`annotations` 是工具级的**——如果把 SELECT 和 DELETE 塞进同一个工具，**整个工具会被标成破坏性**，无害查询也会触发客户端的确认弹窗。

**命名**：域-动-名词，带平台前缀（避免与其它 MCP server 冲突）。用例见 §6.1。

### D5 🟡 建议｜长任务：**复用仓库已有的 job 模型，不用 MCP Tasks 扩展**

MCP 有 Tasks 扩展（SEP-2663，状态 Final），服务端可返回 `CreateTaskResult`，客户端用 `tasks/get` 轮询。

**但我们不用它**，三条理由：

1. **客户端支持很薄**：兼容表里 Claude Desktop 标「考虑中」、Claude Code CLI 标「计划中」（单一来源待复核）。
2. 🔴 **官方 Python SDK v2.0.0 明确不含 tasks 扩展**（v2 的 release notes 把 experimental Tasks API 列为**移除项**）。
3. 🔴 **我们的平台已经有更好的东西**——爬虫和提取**本来就是**「立即返回 id + 轮询」（§3.2）。把它包装成两个工具（`run` + `status`）**对所有客户端都成立**，且不需要任何扩展。

> 👉 这是本篇最省事的一条决策：**我们不用为 MCP 造异步模型，因为平台已经有，而且形状完全吻合。**

### D6 🟢 已定｜🔴 **「MCP 默认只读」用 `role` 表达，不加新机制**

这是整篇最省力的发现，单独成节讲——见 §6.3。

### D7 🟡 建议｜钉住 SDK v2

```python
# v2 —— 注意 FastMCP 这个名字在 v2 里没了
from mcp.server.mcpserver import MCPServer, Context
```

🔴 **v1 的 `from mcp.server.fastmcp import FastMCP` 在 v2 里会 `ModuleNotFoundError`。** 官方在旧路径放了「墓碑模块」——不 alias、不 re-export，只是抛一个带迁移指引的错误。若要留在 v1：`pip install "mcp>=1.28,<2"`（v1 已进入维护模式，只收安全修复）。

---

## §3 现状事实

### 3.1 协议侧（2026-07-28 变更中**与我们相关**的部分）

| 变更 | 对我们的影响 |
|---|---|
| 移除 `initialize` 握手 + `Mcp-Session-Id` | ✅ **有利**——多租户水平扩不需要粘性会话 |
| 移除 SSE 续传（`Last-Event-ID`） | 🔴 流断 = 该请求丢失，客户端会**换新 request id 重发** ⇒ **写工具必须幂等**（§7.3） |
| 新增必需 header `Mcp-Method` / `Mcp-Name` | ✅ 我们的 CORS 是 `allow_headers=["*"]`（[main.py:285](../../src/octoever/main.py#L285)），**天然覆盖**，不用改 |
| `server/discover` MUST 实现 | ✅ SDK 处理 |
| DCR 弃用 → CIMD | ⚪ 不适用（我们不做 OAuth） |
| 服务端不得反向调用客户端（MRTR 取代 elicitation/sampling） | ⚪ 我们不需要反向调用 |

### 3.2 🔴 仓库侧：**两个异步模型都已经是「立即返回 id + 轮询」**

这是 ③ 最重要的现状事实——它让 D5 几乎零成本。

| | 触发端点 | 返回 | 轮询端点 | 角色 |
|---|---|---|---|---|
| **爬虫** | `POST /api/v1/crawl/sources/{source_id}/run` | `{status:"started", run_id}` | `GET /api/v1/crawl/tasks/{run_id}` | `editor` |
| **提取** | `POST /api/v1/extraction/tasks` | `{status:"ok", id}` | `GET /api/v1/extraction/tasks/{task_id}` | `analyst` |

- 爬虫：`run_source_now` → `launch_run` 里 `asyncio.create_task(_execute_run)` 后**立即返回**（[crawl/runner.py:239,252](../../src/octoever/crawl/runner.py#L239)）。
- 提取：默认 `call_mode="async"` 走 `asyncio.create_task`，仅 `sync` 时同步等待（[routes_extraction_task.py:122-127](../../src/octoever/api/routes_extraction_task.py#L122-L127)）。

> 👉 **平台的 job 模型天生就是 MCP 想要的形状。** 我们不需要造任何东西。

### 3.3 🔴 仓库侧：爬虫有**同源并发守卫**（⚠️ 但它不是幂等，见 E22）

规范移除续传 ⇒ 客户端重发是常态 ⇒ 写工具必须幂等。爬虫有一道**并发**守卫：

- `launch_run` 用分布式锁 `crawl:run:{tenant}:{sid}`（timeout=5）+ `find_active_run` **DB 单飞**。
- 重复触发 → 同源并发 `RuntimeError` → **HTTP 409**（[crawl/routes.py:913-916](../../src/octoever/crawl/routes.py#L913-L916)）。
- 配额超限 → **HTTP 429**（[crawl/routes.py:909-912](../../src/octoever/crawl/routes.py#L909-L912)）。

🔴 **但本节的初判「爬虫的幂等性已经存在」是错的**（E22 实测更正）：上面那道守卫
只在**那一轮还在跑**时生效，而且是**拒绝**（409）而不是「返回同一个 run」。
隔一会儿再发第二次，**会真的起第二轮、再烧一次配额**。⇒ `idempotentHint` 必须是 `False`。

**提取侧则连这道守卫都没有**：有 DB 锁（防并发），但**重复请求造新任务行**——
见 E21。⚠️ 本条最初列为 R5，已实测确认。

### 3.4 仓库侧：角色的读写界线**已经存在**

实测各端点的角色门槛（[crawl/routes.py:899](../../src/octoever/crawl/routes.py#L899)、[routes_extraction_task.py:94](../../src/octoever/api/routes_extraction_task.py#L94) 等）：

| 端点 | 角色门槛 |
|---|---|
| `POST /crawl/sources/{sid}/run` | **`editor`** |
| `POST /extraction/tasks` | **`analyst`** |
| `POST /execute`（直接跑 SQL） | **`analyst`** |
| `POST /query`、`/query/stream` | 无端点级校验 → 登录即 `viewer+` |
| `POST /kb/{kb_id}/retrieve`（P1 新增）、`/kb/{kb_id}/test-retrieve`、`/docs/test-retrieve` | `viewer+` |
| `GET /schema`、`/schema/profile`、`/schema/preview/{t}` | `viewer+` |
| 各 `list` 端点（sources / configs / kb / templates） | `viewer` 或登录即可 |

> 👉 **读/写的分界线，仓库已经用角色表达好了。** 这直接导出 D6。

---

## §4 形态：挂载

```python
# main.py —— 在现有 app 上挂，不新建 app、不新建进程
from mcp.server.mcpserver import MCPServer
from .mcp.server import build_mcp_server

mcp = build_mcp_server()
app.mount("/mcp", mcp.streamable_http_app())
```

四个接入检查项：

| # | 检查 | 结论 |
|---|---|---|
| 1 | `/mcp` 会被 `TenantMiddleware` 拦吗？ | ✅ 会（中间件包裹 mounted 子应用）——**这是 ② 门控生效的前提** |
| 2 | `/mcp` 是公开路径吗？ | ❌ 不是（不在 `_PUBLIC_*`）——**默认受保护，正确** |
| 3 | 扩展名豁免分支（[tenant.py:100-103](../../src/octoever/middleware/tenant.py#L100-L103)）会误放行吗？ | ❌ 不会（`/mcp` 不以那些扩展名结尾） |
| 4 | CORS 覆盖新 header 吗？ | ✅ 会（`allow_headers=["*"]`） |

> ⚠️ **接入项 1 必须写进测试**——它一旦不成立，整个 ③ 的鉴权与门控**同时失效**，而且**不报错**。

---

## §5 鉴权

### 5.1 流程

```
外部 agent ──Authorization: Bearer oct_xxx──▶ /mcp   ← ② 的 API key 校验在这里
                                                 │
                                                 │  MCP 工具实现
                                                 ▼
                              HTTP 回环 ──同一把 oct_xxx──▶ /api/v1/...   ← ① 的门控 + 角色在这里
```

**两道关卡，两次校验**——这是有意的（defense in depth），不是冗余：

- 打 `/mcp` 那道，确认「你是某租户的某个用户」；
- 打 `/api/v1/...` 那道，**再确认一次**角色够不够、该模块有没有开通。

> 👉 **好处**：MCP 层**不需要自己实现任何权限判断**。它只管转发。**这消除了「MCP 层和 HTTP 层权限不一致」这一整类 bug。**

### 5.2 🔴 「Token passthrough」辨析（规范里有一条容易误读的禁令）

MCP 授权规范明确**禁止 token passthrough**——即「不能拿客户端给的 token 去调上游服务」。

**我们的做法看起来像，但不是。** 区别在三点：

| | 被禁止的 passthrough | 我们的做法 |
|---|---|---|
| token 是谁签的 | 第三方 AS，**给 MCP server 的** | **我们自己签的**（② 的 API key） |
| 被调的是谁 | **另一个**资源服务器 | **我们自己**（同一个信任域、同一个资源） |
| 意图 | 借用客户端凭据越权访问别处 | 把「已确认的身份」带到内层，**做第二道校验** |

> 规范禁止的是**跨信任域借用凭据**。我们没有跨域——**从头到尾都是自己**。
> ⚠️ 但这条要写进代码注释，否则未来的审计者会以为踩了线。

### 5.3 🟡 只支持 static token ⇒ **不发 `WWW-Authenticate`**

见 D3。这条列进 §13 验收——它是**极易漏、且漏了会让客户端卡死**的一条。

---

## §6 工具设计

### 6.1 工具清单（14 个）

命名 `octoever_<域>_<动作>`。

**只读组**（`readOnlyHint: true`）：

| 工具 | 底层端点 | 角色 |
|---|---|---|
| `octoever_sources_list` | `GET /crawl/sources` | `viewer` |
| `octoever_crawl_status` | `GET /crawl/tasks/{run_id}` | `viewer` |
| `octoever_crawl_quota` | `GET /crawl/quota` | `viewer` |
| `octoever_extraction_configs_list` | `GET /extraction/configs` | 登录 |
| `octoever_extraction_status` | `GET /extraction/tasks/{task_id}` | 登录 |
| `octoever_kb_list` | `GET /kb/list` | 登录 |
| `octoever_kb_search` | `POST /kb/{kb_id}/retrieve`（P1 改指正式端点，见 §6.5） | `viewer` |
| `octoever_schema_describe` | `GET /schema` | `viewer` |
| `octoever_schema_preview` | `GET /schema/preview/{table}` | `viewer` |
| `octoever_query` | ~~`POST /query`（**非** SSE）~~ → **`POST /query/stream`（SSE）**，见勘误 **E20** | `viewer` |
| `octoever_describe_capabilities` | 聚合多个只读端点（**§6.6**） | `viewer`，**内容按角色裁剪** |

**写组**（`readOnlyHint: false`）：

| 工具 | 底层端点 | 角色 | 副作用 | 状态 |
|---|---|---|---|---|
| `octoever_crawl_run` | `POST /crawl/sources/{sid}/run` | **`editor`** | 🔴 真实打第三方站点 + 烧每日抓取配额 | ✅ 已发（`destructiveHint=True`，**`idempotentHint=False`** 见 **E22**） |
| `octoever_extraction_run` | `POST /extraction/tasks` | **`analyst`** | 🔴 烧 LLM token + 可能写业务库 | ⛔ **不发** —— 该端点无幂等，重发即 N 倍成本，见 **E21** |
| `octoever_schema_reindex` | `POST /schema/index` | `viewer` | 🟡 重建向量索引 | ✅ 已发（`destructiveHint=False`，幂等） |

14 个落在「5–15 个工具 / server」的社区共识区间内。
（`describe_capabilities` 是 §6.6 定的**必需项**，不是可选项——④ 的已装技能包要靠它暴露。）

> ⚠️ **实际发出的是 13 个，不是 14** —— `octoever_extraction_run` 被砍掉了，见 **E21**。

### 6.2 🔴 `annotations` 要如实写，但**安全边界不能建在它上面**

| 字段 | 默认值 | 说明 |
|---|---|---|
| `readOnlyHint` | `false` | true = 不修改环境 |
| `destructiveHint` | 🔴 **`true`** | ⚠️ **不写就等于自我声明为危险工具**。只读/增量工具必须**显式**写 `false` |
| `idempotentHint` | `false` | 同参数重复调用无额外副作用 |
| `openWorldHint` | `true` | 是否与开放世界交互 |

**但客户端是否消费它，证据是冲突的**：一边有 issue 说 Claude Code 的权限引擎**不读**标准 annotations（只认自己的 `_meta`）；另一边有 changelog 声称多个客户端会据此跳过只读确认。**我未能定论。**

> 🔴 **工程结论**：如实写（成本极低，支持的客户端会受益），**但真正鉴权必须在服务端做**。
> 幸好——**我们的服务端鉴权本来就是现成的**（§5.1 第二道关卡）。**annotations 只是锦上添花。**

✅ **已用于 `octoever_crawl_run`（2026-09-22）**——让 Claude Code **每次调用都强制确认**，
防止 agent 自主循环触发爬虫：

```python
@mcp.tool(annotations=_WRITE_CRAWL,
          meta={"anthropic/requiresUserInteraction": True})   # 需 Claude Code v2.1.199+
```

🔴 **为什么它不能靠标准注解表达**：`ToolAnnotations` 四个位里**没有**「必须人工确认」
这一维 —— `destructiveHint` 只说「会不会造成破坏」，客户端**可以**据此直接跳过确认。
爬虫要的是**无条件的人类在场**。所以走 `_meta`（`MCPServer.tool(meta=...)`，
线上序列化成 `_meta`；已实测过线，见 `test_mcp_annotations.py`）。

⚠️ **只挂这一个**。挂给 `schema_reindex`（非破坏 + 幂等）只会把用户训练成闭眼点确认，
于是真该看的那一次也被忽略。守卫：`test_only_crawl_run_carries_requires_user_interaction`
（**两个方向都断言**：少了它 = agent 能烧光配额；多挂了它 = 确认框通胀）。

### 6.3 🔴 D6 详解：「默认只读」**不需要新机制**

看 §3.4 那张表——**读/写的分界线，仓库早就用 `role` 表达好了**：

| key 绑定的用户角色 | 10 个只读工具 | `extraction_run`（`analyst`） | `crawl_run`（`editor`） |
|---|---|---|---|
| `viewer` | ✅ 全部可用 | ❌ 403 | ❌ 403 |
| `analyst` | ✅ | ✅ | ❌ 403 |
| `editor` | ✅ | ✅ | ✅ |

> 👉 **「给客户一个只读的 MCP 集成」= 发一把绑 `viewer` 用户的 API key。** 零新机制、零新代码、零新配置项。

这同时印证了 ② 的 D3（只带 role 不带 scope）是对的——**scope 在这里是多余的，因为角色已经够用**。

### 6.4 为什么不自动从 OpenAPI 生成

两个硬障碍：

1. **200+ 端点**——远超「5–15 个工具」的合理区间，全塞进去会淹掉模型的工具选择。
2. 🔴 **OpenAPI 里根本没有 securityScheme**（鉴权走自定义中间件，不走 FastAPI `Depends`/`Security`，实测 `HTTPBearer|OAuth2|APIKeyHeader` 全仓零命中）。**自动生成出来的工具描述不含任何鉴权信息。**

> 👉 **手工维护这十几个工具**（每个 ~20 行）**比调教自动生成更省、更可控**。

### 6.5 一个已知的坏味道　　✅ **已修（P1，2026-09-22）**

`octoever_kb_search` 底层原先是 **`POST /kb/{kb_id}/test-retrieve`**——**名字里带 `test-`**。它是为「试检索」调试面板做的端点，现在要作为产品能力对外。

⚠️ **不是不能这么做**，但要记录在案：**「test」端点的语义稳定性没有承诺**。🟡 建议 P1 补一个正式的 `POST /kb/{kb_id}/retrieve`，MCP 工具改指向它。

**已按建议落地**：新增 `POST /api/v1/kb/{kb_id}/retrieve`（`api/routes_kb.py`），
MCP 工具改指过去。🔴 **两者是「同实现、两承诺」，不是重复代码 —— 别去重**：
`test-retrieve` 有**三处**既有调用方（按库 / 按文件夹 / `routes_docs` 的全局那个），
删或改任一处 = 替「试检索」调试面板改契约。
守卫在 `tests/test_mcp_kb_retrieve.py`（源码级钉回环目标 + 路由表钉三处旧端点仍在 +
同输入下两端点响应逐字节相同）。

### 6.6 🔴 变化传播：什么会跟着变，什么不会

> **一句话：内容会跟着变，形状不会。**

这是「手工维护工具定义」（§6.4）的必然结果，必须让使用方有预期。

**✅ 会自动跟着变（零改动）**——因为**提示词与语义层都属于「内容」，而 MCP 层对它们完全无感**：

| 变化 | 为什么自动生效 |
|---|---|
| 提示词改了一句 | `octoever_query` 只是转发 `POST /api/v1/query`；提示词选哪张、怎么拼，全在那一层里面发生 |
| 语义层加指标 / 术语 | 同上——语义解析在 `/api/v1/query` 内部 |
| **新增一张提示词模板** | 下面那条纪律保证了它仍然可用 |
| 数据表结构变化 | `GET /schema` 本来就是动态的 |

**「新增模板仍可用」有硬证据**——参数是**裸字符串，不是枚举**：

```python
# api/schemas.py:14  NLQueryRequest
prompt_template_id: str | None = Field(default=None, description="Prompt 模板 ID，为空则使用默认模板")
insight_template_id: str | None = Field(default=None, description="洞察模板 ID，为空则使用默认模板")
qa_mode: str = Field(default="sql", description="sql | rag：...")   # ⚠️ 是 str，不是 Literal
```

**❌ 不会跟着变（要改代码 + 重新部署）**：工具的名字 / 参数 / 描述、错误映射文案、新增工具。

#### 🔴 纪律一：会变的集合**不许写成 `enum`**

如果 `prompt_template_id` 被定义成 `enum: ["builtin_default", "builtin_zh"]`，那么租户**新增一个模板之后**——schema 没变，但**语义已经错了**，客户端还可能直接拒绝传新值。

**适用范围**：`prompt_template_id` / `insight_template_id` / `qa_mode` / `kb_id` / `datasource_id` / `source_id`——**全部必须是自由字符串**。

> 现在这几个参数恰好都是 `str`，我们**天然免疫**。但这是纪律，不是运气——后来者一次「顺手加个 enum 更严谨」就会打破它。

#### 🔴 纪律二：`description` 是**发现面**，不是文档

`description` 是给 LLM 读的，**用来判断「什么时候该调这个工具」**。如果语义层扩了、平台加了新能力（比如多了一种 `qa_mode`），而描述没改，**agent 就永远不知道新能力存在**——它是靠描述发现工具的，**不是靠调用失败**。

> ⚠️ 这是手工维护这十几个工具**唯一真实的运维负担**。
> 而 §6.4 否决的「从 OpenAPI 自动生成」**同样解决不了它**——提示词与语义层是**数据**，不是端点，自动生成一样看不见。

#### 🟡 建议：加一个「发现」工具，把会变的东西从 schema 挪到**返回值**

> 🔴 **会变的东西要作为「工具的返回值」暴露，不能作为「工具的定义」固化。**

新增 `octoever_describe_capabilities`，聚合：

| 数据源 | 端点 | 门槛 |
|---|---|---|
| 已发布指标 / 术语 | `GET /semantic/dictionary`（[routes_semantic.py:68](../../src/octoever/api/routes_semantic.py#L68)） | ✅ **viewer 前门**（注释明写「仅已发布、仅字典字段」） |
| 可选的提示词模板 | `GET /prompts`（[routes_crud_prompts.py:20](../../src/octoever/api/routes_crud_prompts.py#L20)） | 🔴 **analyst+** |
| 知识库 / 采集源 | `GET /kb/list`、`GET /crawl/sources` | ✅ viewer |
| 可用 `qa_mode` | 静态 | — |

**效果**：语义层一变，agent 下一次调这个工具就看到了新指标——**零代码改动**。

#### ✅ 决策：**一个工具，返回值按调用者角色裁剪**（不是"拆两档"）

`GET /prompts` 是 **analyst+**，而只读 key 绑的往往是 `viewer`——这构成一个真实的分歧点。
**本稿初版建议"拆成两个工具"，已推翻。**

🔴 **为什么不能拆两个工具**：规范强制「列表结果不得因连接而异」（§10.2）⇒ **不按租户过滤 `tools/list` 同样不按角色过滤**。
拆两档的后果是 **viewer 会永远看到一个调不动的工具**——比内容裁剪更糟：它把 §10.2 那条
"模块关掉的租户仍会看到调不动的工具（403）"的已知代价，**从"模块级"放大到"角色级"**。

✅ **正解**：`octoever_describe_capabilities` 是**一个工具**，**内容按调用者的 role 裁剪**：

```python
# 伪代码：工具体内部按 scope["role"] 决定返回哪些段
caps = {"qa_modes": [...], "kb": [...], "sources": [...]}          # viewer 可见
if role in ("analyst", "admin", "superadmin"):
    caps["prompt_templates"] = [...]                                # analyst+ 才给
```

**三个好处**：① 工具清单对所有人一致，不违反规范；② 不会出现"看得见调不动"的工具；
③ 与 §6.3 的 D6 完全同构——**权限判定复用既有的角色门槛，零新机制**。

#### 🔴 纪律三：`description` **不能含租户相关内容**

提示词模板与语义层**都是租户级的**（`prompt_templates.tenant_id`；语义层四张表全按 `tenant_id` 过滤）。

所以：**同一个工具，不同租户行为不同。** 描述里写「支持公安类指标查询」，对另一个租户就是**错的描述**——而错描述会让 agent **错误地调用、或错误地不调用**。

> **描述只能描述「能力的形状」，不能描述「内容」。内容一律走发现工具（上一条）。**

---

## §7 长任务的包装

### 7.1 两个工具的手感

```
agent ──octoever_crawl_run(source_id)──▶ {run_id: 1234, status: "started"}
       ──octoever_crawl_status(1234)───▶ {status: "running", fetched: 120, produced: 45}
       ──octoever_crawl_status(1234)───▶ {status: "success", produced: 320}
```

**`run` 工具必须秒回**（< 1s）。这是关键——远程 MCP server 在 Claude Code 侧**每请求默认 60s 超时**，长任务必须靠「秒回 + 轮询」而不是「挂起等待」。

### 7.2 为什么不发 progress 心跳

规范有 `notifications/progress` 机制，可以拖着不让客户端超时。**但我们不用**：

- 它要求客户端 opt-in，且**空闲超时**的窗口在各客户端不一致。
- **轮询模型对所有客户端都成立**，没有版本兼容问题。

### 7.3 🔴 幂等（规范移除续传的直接后果）

> 规范移除 SSE 续传 ⇒ 断线后客户端**换新 request id 重发**——**同一个工具会在服务端被执行两次**。

| 工具 | 幂等性 | 处置 |
|---|---|---|
| `octoever_crawl_run` | ~~✅ 已有~~ → 🔴 **其实没有**（E22） | 分布式锁 + `find_active_run` 只在**那一轮还在跑**时给 409，且是拒绝而非复用 ⇒ 隔一会儿重发**会起第二轮**。故 `idempotentHint=False` |
| `octoever_extraction_run` | ⛔ **确认无幂等**（E21） | 重发造新任务行 = N 倍 LLM token ⇒ **该工具不发** |
| 只读工具 | ✅ 天然 | 无副作用 |

🔴 **错误映射**：409 / 429 必须映射成**模型能读懂的中文说明**，不能原样抛裸状态码——否则 agent 会反复重试而不是换策略。例：

- `429` → 「今日采集配额已用尽（used/total），请明日再试或联系管理员提高配额」
- `409` → 「该采集源已有任务在跑（run_id=1234），可用 octoever_crawl_status 查看进度」

---

## §8 🔴 红线：MCP 工具实现**必须走 HTTP 回环**

### 8.1 这条红线是 ①-R10 和 ②-R9 的第三次出现

```
✅ 正确：MCP 工具实现 ──httpx──▶ http://localhost:8000/api/v1/...
                                  （走完整 ASGI 栈）

❌ 错误：MCP 工具实现 ──import──▶ crawl.runner.launch_run(...)
                                  （中间件不执行）
```

**走内部函数 import 的后果**：

| 失效的东西 | 后果 |
|---|---|
| ② 的 API key 校验 | 绕过（虽然外层 `/mcp` 查过一次，但**内层不再复核角色/租户**） |
| ① 的租户能力门控 | 🔴 **绕过**——被关闭模块的租户仍能通过 MCP 调用它 |
| `require_permission` / `_require_role` | 🔴 **绕过**——viewer 的 key 能触发 `editor` 才允许的爬虫跑批 |
| 审计 | 绕过——`audit_action` 依赖 `request.scope`，而这里是函数调用 |

> 🔴 **同一条坑，这已经是第三次出现**：
> ① 的 R10（`_ensure_crawl_landing_queryable` 拦不住）、② 的 R9（MCP 若走内部函数则两套鉴权一起失效）、
> ③ 的 §8（落地方式）。**根因完全相同：本平台的全部授权逻辑都挂在 HTTP 中间件层，任何绕过 HTTP 的调用路径都不受管辖。**

### 8.2 🔴 如何让这条红线**可验证**（而不是靠自觉）

**用一个 import 图断言测试把它钉死：**

```python
def test_mcp_does_not_import_business_modules():
    """MCP 层只允许 import: 标准库 + httpx + mcp SDK + octoever.config。
    任何对 crawl/ extraction/ api.pipeline/ llm/ 的 import = 红线违规。"""
```

**理由**：如果 MCP 层**根本没有**那些模块的 import，它就**物理上无法**绕过 HTTP。这比 code review 可靠，也比「写文档提醒」可靠。

> 👉 这是本篇唯一一条**必须写测试**的红线。其余红线可以靠文档。

### 8.3 为什么要用真 HTTP 而不是 ASGI 直连

🔴 **不要**用 `httpx.ASGITransport` 直连 app 来「省一次 TCP」。理由**不是性能**，而是：

- **`ASGITransport` 会伪装成「HTTP 回环」的样子，但它让「同进程」和「跨进程」的差别消失**——将来有人把 MCP 拆成独立容器时，代码**照常工作**，但语义已经变了（进程边界成了唯一的权限边界）。
- 真 HTTP（`httpx.AsyncClient(base_url="http://localhost:8000")`）**在拆分时会立刻失败**，逼人看见代价。

**牺牲几毫秒，换一条会响的警报线。**

---

## §9 限流、配额与审计

| 机制 | 现状 | 缺口 |
|---|---|---|
| **租户每日抓取配额** | ✅ 已有（`crawl/quota.py`，超限 429） | 无 |
| **同源并发单飞** | ✅ 已有（409） | 无 |
| **IP 限流** | ✅ 已有（`rate_limit_per_minute`，默认 120/min） | 🔴 **MCP 网关会把多个外部客户聚合成一个源 IP** |
| **按 key 限流** | ❌ 没有 | 🔴 见 ② §8.2——**需先调中间件顺序** |
| **审计** | ✅ `audit()` 已有 | 🟡 MCP 工具调用应记「哪个 key 调了哪个工具」 |

🔴 **最需要新增的一条**：**agent 会循环**。人类点一下「跑批」只跑一次，agent 可能连调 20 次 `octoever_crawl_run`。现有防护是「同源单飞 + 每日配额」，能挡住重复，但**挡不住 agent 依次跑遍所有源**。

✅ **两条都已落地**（2026-09-22）：**按 key 的调用配额**已随 ② P1（`v0.106.0`）上线；
`octoever_crawl_run` 已加 `anthropic/requiresUserInteraction`（§6.2）。

⚠️ **但仍要清楚这道闸挡不住什么**：它只在**支持这个厂商扩展的客户端**上生效
（需 Claude Code v2.1.199+），且**用户点了「本次会话都允许」之后就失效**。
「agent 依次跑遍所有源」这个风险**依然存在** —— 真正的兜底是**按 key 配额**与
**服务端的 `require_permission`**，不是确认框。

---

## §10 与 ①② 的交互

### 10.1 完整链路

```
1. 客户在用户中心建一把 API key（②），绑 viewer 用户 + 租户 acme
2. 客户把 key 填进 MCP 客户端配置
3. agent 调 octoever_query(question)
4. ├─ /mcp 收到请求 → TenantMiddleware → ② 校验 key → scope 有 (acme, mcp-bot, viewer)
5. └─ MCP 工具转发 → POST /api/v1/query/stream（同一把 key；走 SSE，见勘误 E20）
6.     └─ TenantMiddleware 再校验一次 → ① 检查 acme 有没有开 nl2sql
7.         └─ require_permission("query") → viewer 通过
8.             └─ 返回结果 + 审计
```

### 10.2 关掉一个模块会怎样

租户 `acme` 被关掉 `crawl`（① 的 `features["crawl"]=false`）后：

- `octoever_sources_list` / `octoever_crawl_status` / `octoever_crawl_run` → **全部 403**
- 但 `tools/list` **仍然返回全部 13 个工具**——因为规范要求「列表端点**不得因连接不同而不同**」（D1）。

🔴 **这意味着 agent 会看到它调不动的工具。** 这是**规范的硬性约束**，不是我们的实现缺陷。

🟡 **缓解**：工具的 `description` 里写明「若返回 403，说明当前租户未开通该模块」——让模型能**理解**而不是反复重试。

⚠️ **不要**试图按租户过滤 `tools/list`——**规范明确禁止**（列表结果必须连接无关，且带 `cacheScope` 以便缓存）。违反它会破坏客户端的缓存假设。

---

## §11 工时与分期

### P0（≈3.5 人天）——只读打通

| 工作项 | 人天 |
|---|---|
| SDK v2 接入 + `streamable_http_app()` 挂载到 `/mcp` + `server/discover` | 0.5 |
| 鉴权打通（② 的 key 透传到内层 HTTP 调用）+ **import 红线断言测试** | 0.5 |
| 10 个只读工具 + JSON Schema 定义 + annotations | 1.0 |
| 错误映射（403/404/429 中文说明） | 0.25 |
| 审计接入 | 0.25 |
| 测试（接入项 1 的中间件覆盖、无 `WWW-Authenticate`、幂等、租户隔离） | 1.0 |

### P0b（≈1 人天）——写工具　　✅ 已发两个（2026-09-22）

| 工作项 | 人天 | 状态 |
|---|---|---|
| 3 个写工具 + `destructiveHint` 显式标注 | 0.5 | ✅ **发了 2 个**：`crawl_run`（`destructiveHint=True`）+ `schema_reindex`（`False`）。`extraction_run` **不发**，见 E21 |
| 409/429 语义化 | 0.25 | ✅ `errors._NEXT_STEP`，**按工具区分** |
| 提取侧幂等实测与修补 | 0.25 | ✅ **实测完成**（结论见 E21：确认无幂等）；⛔ **修补未做**，那是发 `extraction_run` 的前置 |

> 测试：[tests/test_mcp_write_tools.py](../../tests/test_mcp_write_tools.py)（14 条，含
> 「0 不许发成 `fetch_limit`」「409 提示不许串到别的工具」这类反向断言）；
> 注解表在 [tests/test_mcp_annotations.py](../../tests/test_mcp_annotations.py) 里由
> 「全只读」改成了**逐工具期望表**。变异验证 12/12 全红。

### P1（≈1.5 人天）

| 工作项 | 人天 | 状态 |
|---|---|---|
| 按 key 限流（**与 ② 的 P1 共用，不重复计**） | — | ✅ 已随 ② P1 `v0.106.0` 落地 |
| 正式 `POST /kb/{kb_id}/retrieve` 替代 `test-retrieve` | 0.25 | ✅ **已做**（2026-09-22）。**新增不是替换** —— 旧三处一处没动（§6.5） |
| `octoever_crawl_run` 加 `anthropic/requiresUserInteraction` | 0.25 | ✅ **已做**（2026-09-22）。走 `MCPServer.tool(meta=...)` ⇒ 线上 `_meta` |
| stdio 薄桥（可选兼容壳） | 0.5 | ⛔ **有意不做** —— 见下 |

🔴 **stdio 薄桥为什么不做的**：它是「给只支持 stdio 的客户端」的兼容壳，但
**没有真实客户端提出过这个需求**。~~而 stdio 一旦存在，就等于把「在服务器上
spawn 子进程」这条路径重新放进代码里 —— ⑤ 的 §7.3 把 stdio 定为**红线**
（RCE 面 + 完全绕过 SSRF 闸门）。**为假想需求引入一条被自己禁止过的路径，不划算。**~~
若将来真有客户端只能 stdio，正确做法是**让它在本地把 stdio 转成 HTTP**，
而不是我们替他 spawn。要恢复本项，**先拿到那个客户端的具体需求**。

> ⚠️ **2026-09-30 交叉引用（结论不变，理由换了一条）**：上面划掉的那句**不再成立** ——
> ⑤ 的 stdio 红线已于 2026-09-30 **反转**（[mcp-client-design.md §6.1-rev](mcp-client-design.md)，
> 方向是**我们作为客户端去连别人的 stdio server**）。⛔ 别把两件事读成同一件：
> 本篇问的是**我们自己的 MCP 服务端要不要多提供一种 stdio 形态**，
> 那**仍然是有意不做**，且现在的理由只剩第一条、也是唯一原本就成立的那条：
> **没有真实客户端提出过这个需求**。若理由是"平台禁止 spawn 子进程"，那条禁令已经不存在了，
> 请用第一条来论证，别再引用已作废的禁令。

**合计 P0+P0b ≈ 4.5 人天**；含 P1 ≈ **6 人天**。P1 除 stdio 薄桥（有意不做）外已全清。

---

## §12 风险清单

| # | 风险 | 级别 | 说明与对策 |
|---|---|---|---|
| **R1** | 🔴 **MCP 工具走内部函数 → 鉴权与门控一起失效** | 🔴 | §8。**同 ①-R10 / ②-R9**。对策：**import 图断言测试**（§8.2），不靠自觉 |
| **R2** | 🔴 **中间件没盖到 `/mcp`** | 🔴 | 若 `mount` 的中间件覆盖假设不成立，② 的校验与 ① 的门控**同时静默失效**。**必须写测试**（§4 接入项 1） |
| **R3** | **SDK v2 的 `FastMCP` 改名** | 🟠 | `from mcp.server.fastmcp import FastMCP` → `ModuleNotFoundError`。这是 v1 写法里最常撞的一条（§2 D7） |
| **R4** | **规范仍在演进** | 🟠 | 2026-07-28 才落地（约两个月前），生态报告称 52% 的远程 MCP 端点已废弃或报错。对策：**钉 SDK 版本 + 只做扎实的部分，不追 tasks 这类薄支持特性** |
| **R5** | ~~**提取侧幂等未确认**~~ → ✅ **已实测：确认无幂等** | 🟠 | §7.3 / **E21**。`POST /extraction/tasks` 每次调用造新任务行，重复提交 = N 倍 LLM token。**处置：该写工具不发**；补幂等键是将来发它的前置 |
| **R6** | **agent 自主循环触发写操作** | 🟠 | §9。对策：按 key 配额 + `requiresUserInteraction` + 只读 key 默认 |
| **R7** | **`tools/list` 无法按租户过滤** | 🟡 | §10.2。规范强制。对策：description 里写明 403 含义 |
| **R8** | **`test-retrieve` 语义稳定性** | 🟡 | §6.5。✅ **已消**（2026-09-22）：MCP 工具改指正式的 `/{kb_id}/retrieve`。⚠️ 旧三处仍在服务调试面板，**它们的语义仍无承诺** —— 但已不影响对外契约 |
| **R9** | **按 key 限流依赖 ② 的中间件顺序调整** | 🟠 | ② §8.2。跨两篇文档的依赖，容易漏 |
| **R10** | **有人为「性能」把 MCP 拆成独立进程** | 🟠 | §2 D2。拆了则 R1/R2 两道闸门同时消失。**拆分前必须重做鉴权设计** |
| **R11** | **工具 `description` 悄悄过期 / 把会变的集合写成 `enum`** | 🟡 | §6.6。不会报错，**只会让 agent 少用一个能力或用一个错的能力**。对策：三条纪律 + `describe_capabilities` 发现工具；**review 里把「改了提示词/语义层要顺手看一眼描述」写进 checklist** |

---

## §13 验收标准

### 13.1 可脚本验证（P0 必须全过）

1. **中间件覆盖**：无 token 调 `/mcp` → 401；有效 key → 通（证明 TenantMiddleware 确实盖住了 mounted 子应用）。
2. 🔴 **import 红线**：MCP 层 import 图不含 `crawl` / `extraction` / `api.pipeline` / `llm`（§8.2）。
3. **只读 key 的能力边界**：绑 `viewer` 的 key 调 `octoever_crawl_run` → 403；调 `octoever_query` → 200（§6.3）。
4. **门控联动**：关掉租户的 `crawl` 后，`octoever_sources_list` → 403（① 生效）。
5. 🔴 **不发 `WWW-Authenticate`**：401 响应**不含**该 header（§5.3）。
6. **无状态**：同一个 key 连续两次请求**不带任何 session header** 均成功（证明不依赖会话）。
7. **秒回**：`octoever_crawl_run` 响应时间 < 1s（返回 `run_id` 而非等待完成）。
8. ~~**幂等**：连续两次 `octoever_crawl_run(same_source)` → 第二次得 409 或同一 `run_id`，**不产生第二个 run**。~~
   🔴 **这条断言本身是错的**（E22）：要验的是「**同一轮进行中**重发 → 409」，**不是**「不产生第二个 run」
   —— 隔一会儿再发会真的起第二轮。**别按原句验**，否则会把正确行为当成 bug。
9. **错误可读**：配额用尽时返回**中文说明**，不是裸 `429`。
10. **租户隔离**：租户 A 的 key 看不到租户 B 的采集源。

### 13.2 人工冒烟

- Claude Code：`claude mcp add --transport http octoever https://<host>/mcp --header "Authorization: Bearer oct_..."`
- `/mcp` 列表可见 **13** 个工具（11 只读 + 2 写；设计时写的 14 是估数，`extraction_run` 见 R5 未发）；
  跑一次 `octoever_kb_search` + `octoever_query` 有结果。

### 13.3 不跑

不跑全量 pytest、不跑 playwright（沿用既有默认）。

---

## §14 改动文件清单

### 14.1 新增

| 文件 | 内容 |
|---|---|
| `src/octoever/mcp/__init__.py` | 包 |
| `src/octoever/mcp/server.py` | `build_mcp_server()`：**13** 个工具注册（11 只读 + 2 写）+ annotations |
| `src/octoever/mcp/client.py` | 🔴 **唯一**的 HTTP 回环客户端（`httpx.AsyncClient`，只允许 import httpx） |
| `src/octoever/mcp/errors.py` | 状态码 → 中文说明映射（§7.3） |
| `docs/archive/mcp-server-design.md` | 本文档 |
| `tests/test_mcp_import_boundary.py` | 🔴 import 红线断言（§8.2） |
| `tests/test_mcp_kb_retrieve.py` | P1：钉死 `octoever_kb_search` 的回环目标（源码级）+ 三处旧 `test-retrieve` 仍在（路由表）+ 同输入下两端点响应逐字节相同 |

### 14.2 修改

| 文件 | 改动 |
|---|---|
| [main.py](../../src/octoever/main.py) | `app.mount("/mcp", ...)` —— **`/mcp` 不进 `_PUBLIC_*`** |
| [api/routes_kb.py](../../src/octoever/api/routes_kb.py) | P1：**新增** `POST /{kb_id}/retrieve`（§6.5）。⚠️ 三处旧 `test-retrieve` **一处没动** |
| `requirements.txt` / `pyproject.toml` | 钉 `mcp>=2,<3` |
| [utils/audit_log.py](../../src/octoever/utils/audit_log.py) | `CATEGORY_MAP` 登记 MCP 工具调用 action |

**不动**：前端三套壳、`middleware/tenant.py`（② 已改）、任何业务模块、`docker-compose.yml`（不新增容器）。

---

## §15 发布与回滚

### 15.1 发布

1. 部署新代码（纯新增挂载点）。
2. **无数据迁移、无存量影响**。
3. **默认不可用**：不建 API key 就没有任何客户端能调用——**② 的 API key 就是 ③ 的开关**。
4. 若客户侧需要，MCP 端点走**同一套 HTTPS**（② §9 要求）。

### 15.2 回滚

- 摘掉 `app.mount("/mcp", ...)` 一行即可，**无残留状态**（规范本身无状态）。
- 已签发的 API key 不受影响（它们仍可用于直接调 API）。

---

## §16 范围外

- **不做 OAuth 2.1 / RFC 9728**（D3；将来接 Claude 图形客户端时再议）。
- **不做 MCP Tasks 扩展**（D5）。
- **不做 MCP client / 接外部 MCP 服务**（⑤）——**已另立方案**见 [mcp-client-design.md](mcp-client-design.md)。
  ⚠️ 唯一重叠的是 `mcp` 依赖：**建议本篇落地时一并加进 `requirements.txt`**（⑤ 是支线，不该为它单独发一次依赖变更）。
- **不做技能包 / 内容装包**（④）——**已另立方案**见 [skill-pack-design.md](skill-pack-design.md)。
  🔴 **有一处必须对接**：④ 定死了「已装技能包必须进 `octoever_describe_capabilities` 的返回值」——
  它把 §6.6 的发现工具从"建议"变成了"必需"。
- **不做从 OpenAPI 自动生成工具**（§6.4）。
- **不做 stdio 主形态**（Q3；P1 可选薄桥）。
- **不按租户过滤 `tools/list`**（规范禁止，§10.2）。
- **不暴露 `/execute`（裸 SQL 执行）**——它比 `octoever_query` 危险得多（直接跑任意只读 SQL），
  🟡 建议**永不暴露**，或单独作为一个默认关闭的工具另行评审。
- **不做 MCP resources / prompts**（只做 tools；前者是只读数据面，后者是提示词模板，都不在本轮价值点上）。

---

## 附：一页速查

```
形态：Streamable HTTP 单端点 /mcp，挂进现有 FastAPI（mount），不加容器。
      SDK v2：from mcp.server.mcpserver import MCPServer（FastMCP 这个名字没了）

鉴权：复用 ② 的 API key，透明转发到内层 HTTP 调用 —— MCP 层零权限逻辑。
      🔴 不发 WWW-Authenticate（发了会把客户端卡进 OAuth 发现流程）

工具：14 个（11 读 + 3 写），一动作一工具（annotations 是工具级的）。
      会变的东西走 describe_capabilities 的**返回值**，不写进 schema——🔴 enum 纪律
      🔴 「默认只读」= 发一把绑 viewer 用户的 key —— 零新机制（§6.3）

长任务：不用 MCP Tasks 扩展。平台本来就是「秒回 id + 轮询」，形状天生吻合。
        🔴 规范移除续传 ⇒ 客户端会重发 ⇒ 写工具必须幂等（🔴 实为**两侧都没有**：爬虫只有并发守卫，见 E22；提取连守卫都没有，见 E21 ⇒ `idempotentHint=False`）

三条红线：
  🔴 MCP 工具必须走 HTTP 回环，不得 import 业务模块 —— 用 import 图断言钉死
  🔴 /mcp 必须被 TenantMiddleware 盖住 —— 否则 ② 和 ① 同时静默失效
  🔴 按租户过滤 tools/list 是规范禁止的 —— 用 description 说明 403 含义代替

工时：P0 3.5 + P0b 1.0 = 4.5 人天；含 P1 ≈ 6 人天
依赖：② 必须先做（没有 key 就没有鉴权输入）
```
