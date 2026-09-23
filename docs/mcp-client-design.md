# MCP 客户端（接入外部 MCP 服务）设计方案 · **第二稿**

> **状态**：设计稿，**未实现**。姊妹篇之五（系列收尾）。
> 系列：① [租户能力门控](tenant-capability-design.md) → ② [API Key 凭据](api-key-design.md) → ③ [MCP 服务端](mcp-server-design.md) → ④ [技能包](skill-pack-design.md) → **⑤ 本篇**
>
> **方向**：③ 是「把我们暴露出去」，本篇是「把别人接进来」——**方向相反，风险面相反**。③ 的风险是"别人乱调我们"，⑤ 的风险是"我们去调别人"。
>
> 🔴 **第二稿的重大结论**：**第一稿把落点选错了，本稿推翻。** 第一稿把接入点定在
> `create_sql_agent(extra_tools=...)`，并因此背上了「必须先开 `sql_gen_mode=agent`」的前置。
> 那个前置**已经不存在**——平台现在有**专用的、按租户门控的、独立的工具循环**（智能调度），
> 且它的 `ToolSpec` **当初就是照「外部接入」留的接缝**。更换落点后：
> **不动 `sql_gen_mode`、不改变任何租户的 SQL 行为、不需要 `langchain-mcp-adapters`、
> 也不再有 `_engine` 缓存坑。**
>
> 第一稿有哪些事实已过期，见 **§3.3**；本稿相对第一稿改了什么，见 **§17**。
>
> 🆕 **第二稿修订（2026-09-23）**：折入「预期稿」（Skill 架构版）的对照与裁定 ——
> **§18**。其中四处是**预期稿点对了、第二稿缺的**（入参 URL 的 SSRF 面、结果后处理、硬配额、熔断），
> 已补进正文：§5.1 面 2 / §4.6 / §8.3 / §7.6。工时因此 5 → **5.5** 人天。

---

## §0 三个最常被问的问题

### Q1 接进来，挂在哪儿？

**挂在「智能调度」的工具注册表上** —— 这是**唯一**正确落点。

```python
# agent/loop.py:123 —— 智能调度自己的工具循环，与 sql_gen_mode 无关
bound = raw.bind_tools([s.to_llm_tool() for s in specs]) if specs else raw
```

`specs` 来自 `build_tools(tenant_id, ctx)`（`agent/tools.py:321`）—— **唯一装配入口**。
外部 MCP server 的工具只需被**适配成同一个 `ToolSpec`**（`agent/registry.py:47`），
循环、三层超时、输出截断、成本记账、不可信块包装**全部自动复用**。

> 🔴 **这是本篇最重要的一句话**：`registry.py:1-10` 的 docstring 当初就写明了
> 「外部 MCP server 的工具将来只需适配成同一个 `ToolSpec`……`loop.py` **一行都不用改**」。
> 那个「将来」就是本篇。**接缝是提前留好的，不是本稿新造的。**

**为什么不是 `create_sql_agent`（第一稿的 D4）**——⛔ 不是「次优」，是**会把注入面放大**：

| | 智能调度（✅ 选它） | `create_sql_agent`（⛔ 第一稿） |
|---|---|---|
| 开关 | 按租户的 `require_module("agent")` | **全局** `sql_gen_mode="agent"`（默认关） |
| 改动面 | 零（新增一个适配器） | 改变**所有租户**的 SQL 生成行为 |
| 工具集 | **三个只读工具**，`build_tools` 里有 `readonly` 闸门 | toolkit 含 `sql_db_query` —— **直接对库执行**，且**不过** `validator/sql_validator.py` |
| 不可信输入进来之后的后果 | 注入成功也只能再调只读工具 | 注入成功可诱导**直接执行 SQL** |

⇒ 同一个第三方工具，落在 `create_sql_agent` 上，**注入的后果重一个量级**。

### Q2 哪些载体能接？

| 模块 / 路线 | 有工具循环吗 | 能接吗 |
|---|---|---|
| **数据问答 → 智能调度** | ✅ **有**（`agent/loop.py:123`） | ✅ **本篇落点** |
| 数据问答 → SQL 直答（`sql_gen_mode="direct"`） | ❌ 单次生成 | ❌ 没有「让模型决定调什么」的位置 |
| 数据问答 → SQL agent 模式 | 🟡 有（但默认关） | ⛔ **本稿明确不接**（Q1 的表） |
| 数据问答 → 知识问答（RAG） | ❌ 检索一次 → 生成一次 | 🟡 要新写循环；**第二落点，见 §10** |
| 智能提取 | ❌ `ainvoke(messages)` 单次固定调用 | ❌ 见 §9 |
| 爬虫采集 | ❌ **完全不调 LLM** | ❌ 不适用 |

### Q3 最大的风险是什么？

按**后果**排序，不是按概率：

1. 🔴 **出站 SSRF** —— 接一个 MCP 服务 = **服务器向一个由管理员提供的 URL 发出站请求**。
   与爬虫抓任意 URL、告警渠道填任意 SMTP 主机**同类**，本仓已有一道闸（§5.1）。
2. 🔴 **提示词注入** —— 第三方工具的返回值是不可信输入，且**系统提示词要求模型摘抄原文**
   （`agent/loop.py:74`）⇒ 注入内容会被搬进答案。③ 没有这条，⑤ 独有。
3. 🔴 **数据外泄** —— 模型自己决定往工具参数里塞什么。**这条最不可控**，见 §5.5。
4. 🟠 **注解不可信** —— 工具的危险性由**第三方自述**，见 §5.3。
5. 🟠 **第三方可用性拖垮我们** —— SDK 默认读超时 **300s** > `agent_total_timeout=240s`，见 §7.1。

---

## §1 目标与非目标

**目标**
- 管理员（超管）能注册外部 MCP 服务，其工具被适配成 `ToolSpec` 挂进智能调度。
- 🔴 **统一抽象**：换来源（外部 MCP / 普通 HTTP）只换适配器，**上层代码一行不改**。
- 出站请求受既有 SSRF 闸门管辖（**两个面**：我们要连的地址 + 工具参数里的 URL）；凭据加密存储、API 边界脱敏。
- 一个第三方 server 挂掉、变慢、返回垃圾，**都不能让本平台的一次问答失败或雪崩**。
- 换落点之后**不引入任何新依赖**（不加 `langchain-mcp-adapters`，见 §3.4）。

### 🔴 一条必须写进产品口径的边界：「代码无感知」≠「模型无感知」

「统一抽象、上层不感知来源」**在代码层成立**（换一个适配器实现即可）。但**模型层必然有感知**，三条硬理由：

1. **工具名进模型上下文** —— `mcp__wechat__search` 与 `external_search` 对模型是两种不同的东西。
2. 🔴 **`description` 是唯一的发现面**（`registry.py:54` 的注释原话：模型**完全**据此决定用不用、用哪个）。
3. **系统提示词里要列工具用法** —— `_AGENT_SYS`（`loop.py:64-82`）目前**硬编码**三个工具，外部工具要进来必须程序化注入（§4.4）。

⇒ **换来源 = 改配置 + 重调 `description` + 重看模型行为**，**不是零成本切换**。
A 厂商爬虫的 schema/描述与 B 厂商不同 ⇒ 模型的选择行为会变。

⚠️ 这条**必须写进设计稿与产品口径**，不能只在风险表里当工程风险：宣传成"随时切换、Agent 不用改"，
会在真换厂商那天变成事故（预期"效果不变"、实际"行为漂移"）。属于 §14 的 **R16**。

**非目标**
- ❌ 不支持 **stdio** transport（§6.1，红线）。
- ❌ 不做租户级 MCP 配置（首期平台级，§5.7）；租户侧只有一个**总开关**。
- ❌ 不改造提取引擎（§9）、不给 SQL 直答/agent 模式加工具循环（Q1）。
- ❌ 不改 RAG 的工具循环（§10 是**候选评估**，另立方案）。
- ❌ **不新增 `record_type`**、不把 MCP 调用塞进 `cost_records`（§8.3）。
- ❌ 不实现"出站 DLP"式的合规脱敏（§5.5 —— 做不到，只做审计信号）。
- ❌ **不做独立「Skill / 技能管理层」**（D16）；**不做 1:N 包装**（D17）；**不做平台侧工具编排**（D18）。
- ❌ **P0 不做路径 B（普通 HTTP API 适配器）**；且其响应解析**绝不是自由脚本**（D19）。

---

## §2 决策记录

| # | 决策 | 级别 | 理由 |
|---|---|---|---|
| **D1** | 落点 = **智能调度**的 `ToolSpec` 接缝，**不碰 `create_sql_agent`** | 🔴 架构强制 | §0 Q1 的表。换落点后 `sql_gen_mode` **完全不 gate 本方案** |
| **D2** | 🆕 **不引入 `langchain-mcp-adapters`** | 🔴 架构 | `ToolSpec.to_llm_tool()` 直接产出 OpenAI function dict，**不需要 `BaseTool`**。少一个第三方包 = 少一类版本漂移（第一稿 R7）与「工具在列表里但永不调用」坑（R4） |
| **D3** | **只接 Streamable HTTP，绝不支持 stdio** | 🔴 架构强制 | stdio = **在服务器上 spawn 子进程** = RCE 面，且**完全绕过** SSRF 闸门（§6.1） |
| **D4** | 外部 MCP 服务是**平台级**配置（超管），不是租户级 | 🔴 | 它是**出站连接 + 凭据**；租户能配 = 租户能让服务器去连任意地址（SSRF 的直接放大器） |
| **D5** | 🆕 **租户总开关必须「缺键 = 关」**，**不得**放进 `features` 的"缺键=开"语义里 | 🔴 安全 | 见 §5.7。放错 = **所有存量空间被静默开通一个第三方工具面** |
| **D6** | 🔴 复用 `crawl/security.py::is_internal_host`，**不另写 SSRF 判据** | 🔴 架构强制 | 已有跨模块复用先例；第二份实现必然漂移（§5.1） |
| **D7** | 🆕 **不向第三方传租户/用户身份** | 🟠 | §5.4。首期是平台级单套配置，server 侧没有"按租户"的语义；传了 = 泄露客户清单 + 要求一个**我们无法验证**的隔离承诺 |
| **D8** | 🆕 **不声明 `sampling` / `elicitation` / `roots` 能力** | 🔴 安全 | 不传回调 ⇒ 不声明 ⇒ **服务端框架自己会硬拒绝**（`MISSING_REQUIRED_CLIENT_CAPABILITY`）。**"反向请求的凭证问题"因此不存在**，见 §5.4 |
| **D9** | 🆕 **注解只用于「加严」，永不放行** | 🔴 安全 | MCP 规范**自己**写明「Clients should never make tool use decisions based on ToolAnnotations」（§5.3） |
| **D10** | 🆕 **连接生命周期钉在「单次工具调用」**，绝不跨请求缓存 | 🔴 安全 | 一次性满足「不要每次重握手」的意图**之外**，还**结构性地**消灭了跨租户会话复用（§6.4） |
| **D11** | 🆕 工具结果统一在**循环层**包不可信块，不依赖每个适配器自觉 | 🟠 | `tools.py:204` 目前是 KB 工具**自己**包的；外部工具多起来靠自觉必漏（§5.2） |
| **D12** | 结果截断 + 出站**字节上限**（传输层） | 🟠 | 截断只在拿到之后生效；没有字节上限就会先把大响应读进内存（§6.6） |
| **D13** | 🆕 **框架层不自动重试工具调用** | 🟠 | 既有机制更好：错误**回喂给模型**，由模型决定换问法（`loop.py:261-264`）。§7.3 |
| **D14** | 🆕 并发隔离用 **bulkhead（信号量）**，**不用异步队列** | 🟠 | agent 循环**同步等待**工具结果才能继续；丢队列 = 循环无法继续。§7.2 |
| **D15** | 🆕 新代码放 `src/octoever/mcp_ext/`，**不放 `src/octoever/mcp/`** | 🟠 | ① `mcp/` 有 import 边界断言（禁止 import 除 `config` 外的 `octoever.*`），而适配器**必须** import `agent.registry`；② 与既有的 `mcp/client.py`（回环 REST）同名会长期混淆。§16 |
| **D16** | 🆕 🔴 **不复活「Skill / 技能」这个词；统一叫「外部工具」** | 🟠 命名 | 本仓这个词已用过两次、死过一次（`65738c2`/v0.108.0 上线 → `b88f875`/v0.111.0 **整包撤下**，理由正是「与语义层职责重叠、抬高理解成本」；④「技能包」UI 名已改「语义包」）。**第三次的含义会与两次历史打架**，而仓里已有 `ToolSpec`/`build_tools`/「工具」这套词（③ 用的也是「工具」）。详见 §18.3 |
| **D17** | 🆕 **不做「独立 Skill 管理层」**，也**不做 1:N 包装** | 🟠 | 可配置项里只有「入参校验 / 结果后处理」是**行为**，其余都是**配置** ⇒ 在 `ToolSpec` 上加两个可选字段即可，**不必新增一层 + 一张表 + 一套 CRUD**（§4.6）。1:N 的代价见 §18.4 |
| **D18** | 🆕 **不做平台侧工具编排**（多工具串联） | 🟠 | **agent 循环本来就在做这件事**（`agent_max_iters=4`）；平台侧再叠一层 = **两套调度器打架**（§11） |
| **D19** | 🆕 **P0 不做路径 B（普通 HTTP 适配器）**；将来做也只允许**受限映射** | 🟠 | 「响应解析**脚本**」= 在服务器上跑用户提供的代码，与 stdio 同级红线。照爬虫 `data_path` 的形状（§18.5 / §12.13） |
| **D20** | 🆕 🔴 **入参里的 URL 也必须过 SSRF 闸门** | 🔴 安全 | 这是第二稿的**真缺口**（§5.1）：外部爬取类工具的参数就是 URL，而**去请求它的是远端**。远端若在同一内网 ⇒ 模型生成 `http://127.0.0.1:8000/...` = **经第三方绕回打我们自己的 API** |
| **D21** | 🆕 🔴 **本批 = P0 + P0b（4 人天），P1 全部延后** | 🔴 范围 | 用户 2026-09-23 拍板。**P0 与 P0b 必须同一批**：只上 P0 而没有租户总开关（D5）= 给所有已启用「智能调度」的存量空间静默开一个第三方工具面。P1（熔断 / 硬配额 / 指标告警 / 分类文案补齐）延后见 §13<br>⚠️ **同日后半天被 D26 推翻**（P1 也做进了同一个未提交的工作区）—— 留此条是为了记住当时的理由（P0b 不可拆），不是为了"P1 别做" |
| **D22** | 🆕 🟠 **允许内网 MCP，但走显式 host 白名单**（`internal_host_allowlist`） | 🟠 安全 | 用户同日拍板。🔴 **绝不放宽 `is_internal_host`** —— 白名单**只对已被判为内网的 host 生效**，绝不扩宽公网侧。形状与「不支持 CIDR」的取舍见 §5.1。⚠️ 设计稿原建议的「与采集源合并成一套白名单」**本批不做**（那要动采集源那侧，得单独拍板） |
| **D23** | 🆕 🟠 **发现缓存由「两处」填，且「启动预热」有意不做** | 🟠 | §4.3 原写"三处"（含 `main.py` 启动预热）。实现时**去掉**了启动预热：那要求应用启动时**无条件**向配置里的第三方拨号，而本仓**没有任何测试期检测惯例**（grep 过 `PYTEST_CURRENT_TEST` 一类写法，一处都没有）⇒ 每一次 `TestClient(app)` 进 lifespan 都会真的外呼一次。代价是**重启后的第一问**少挂外部工具（后台刷新在那一问同时被排程，第二问就有）。**改回去要连"测试期怎么隔离"一起解决** |
| **D24** | 🆕 🔴 **`readonly` 从「装配闸门」降级成「界面标签」** | 🔴 范围/安全 | 用户 2026-09-23 拍板（原话：「我既然想要使用外部的工具，数据肯定是要出去的，这一块数据不担心是否会涉及读写的」）。**装配条件由六条收敛到五条**：平台 `enabled` + server `enabled` + 空间开关 + 工具 `enabled` + 工具 `data_egress` 已表态。论证与两个闸门的位置见 §5.3；探针三态（`read`/`write`/`unknown`）见 §7.5。🆕 三态落进 `ToolSpec.side_effect` 供能力清单展示，见 §4.6 |
| **D25** | 🆕 🟠 ~~配置面留在「系统配置」，不搬进智能调度~~ ⇒ 🔴 **已修订：搬**（同日） | 🟠 架构 | 用户 2026-09-23 提出「从系统配置挪到智能调度是否可行」，我答**不搬**；同日用户第三次追问后**自己复核，发现原结论错了**，改为**搬**。❗**原四条理由全部是关于「数据/权限放在哪」的，却被用来回答「界面长在哪」——那是一个不同的命题。** 两道前置条件（`App.vue` 的 `moduleOn` 门 · `can_configure_external_tools` 挂在模块闸门后的端点）见 §5.7。🔴 **同日追加复核（见 §5.7 末）：搬家的理由「配置面必须在该模块关掉时仍可达」本身不成立**（那个场景没有用户）⇒ **不为此加任何门户入口**，搬迁留下的理由降级为**内聚**。 ⚠️ 本条**只涉及 UI 落点**；`/api/v1/admin/mcp-ext` **一行不改** |
| **D26** | 🆕 **P1 也进本批**（并入 ⑤ 的未提交工作区） | 🟠 范围 | 用户 2026-09-23 后半日拍板（推翻 D21 的「P1 全部延后」）。理由：⑤ 尚未提交 ⇒ **零沉没成本**，分成两批反而要多一次「部署 + 迁移 + 重启 + 冒烟」的往返。🔴 落地形状与本稿计划的**五处偏离**见 §13 表下方的偏离表 |
| **D27** | 🆕 🔴 **硬配额读库失败 ⇒ fail-open（当作没超）** | 🔴 姿态 | 用户同日拍板。论证见 §8.3：配额是**成本**控制，不是**安全**控制 —— 安全那道是 §5.1 的 SSRF 闸门，不受影响。反方向（库一抖就把所有空间的外部工具静默关掉）正是 §7.5 要避免的「什么都没发生，只能翻日志」。⚠️ 实现上**不能复用 `remaining()`**（它吞异常返回 0，会把"读失败"判成"额度用尽"） |

---

## §3 现状事实（均已实测）

### 3.1 工具循环的分布

| 位置 | 有工具循环 |
|---|---|
| **`agent/loop.py`（智能调度）** | ✅ **本稿落点** |
| `llm/langchain_agent.py` agent 模式 | 🟡 有，但默认关（`sql_gen_mode="direct"`）且**本稿不接** |
| `llm/langchain_agent.py` direct 模式 | ❌ 单次 |
| `api/routes_query.py` RAG | ❌ 检索一次 → 生成一次（§10） |
| `extraction/*` | ❌ 单次 `ainvoke` |
| `crawl/*` | ❌ 完全不调 LLM |

### 3.2 接缝是现成的（而且比第一稿说的更完整）

- **`ToolSpec`**（`agent/registry.py:47-80`）：`name / description / input_schema: dict / readonly: bool / handler`。
  `to_llm_tool()`（`:67`）产出 OpenAI function 形态的 dict —— **所以不需要 `BaseTool`、不需要适配器包**。
- 🔴 **命名空间前缀是硬要求**（`registry.py:52-53`）：外部工具必须是 **`mcp__<server>__<tool>`**。
  理由：与内置工具撞名时**白名单会失效**（`_run_one_tool` 按 `s.name == name` 找 spec）。
- **`readonly` 闸门已实装**（`agent/tools.py`）：`return [s for s in specs if s.readonly]`
  —— 🔴 **只作用于内置工具**（D24；外部工具从筛子外面过）。
- **`build_tools` 是唯一装配入口**，全仓仅两处调用：`agent/loop.py:329`、`api/routes_agent.py:122`。
- **不可信包装的位置**：`agent/tools.py:204-208`，KB 工具把每段包进
  `<untrusted_document source="...">`，且 `:204` 的注释**点名了「未来的外部 MCP 工具返回按同一口径包」**
  —— 所以那是**约定**，但仍需提到循环层（D11）。
- 🟢 **成本记账自动覆盖**：外部工具的 handler 内部若调 LLM，走的仍是既有代理；
  **工具调用本身不消耗我们的 token** ⇒ 不进 `cost_records`（§8.3）。

### 3.3 🔴 第一稿已过期的三条事实（本稿推翻）

| 第一稿写着 | 现状 | 证据 |
|---|---|---|
| §0 Q1「平台里**唯一**的 LLM 工具循环只有 NL2SQL agent 模式」 | ❌ **过期**。智能调度是**第二个、且是独立的**循环 | `agent/loop.py:123` |
| §0 Q2 / 附录「全仓 `grep extra_tools\|bind_tools` → **零命中**」 | ❌ **过期**，`bind_tools` 有一处 | `agent/loop.py:123` |
| §3.5 / §7.4「会撞 `deps.py:174` 的 `_engine` 缓存 ⇒ 改 MCP 配置不生效」 | ❌ **不成立**。`_engine` 只在 NL2SQL 路径；智能调度走 `_build_llm` **每请求新建**，`langchain_agent.py` 零模块级缓存 | `deps.py:168-176`；`agent/loop.py:115` |
| §3.3「`mcp` 与 `langchain-mcp-adapters` 均未安装」 | 🟡 **只对一半**：`mcp==2.2.0` **已装并 pin**（③ 落地时加的，带一段长注释） | `requirements.txt:46` |
| §3.4「`get_tools()` 的工具在列表里但永不调用」 | 🟢 **风险消失**：不用适配器包（D2） | — |

### 3.4 依赖：零新增

```
mcp==2.2.0          ✅ 已装已 pin（requirements.txt:46，③ 带进来的）
langchain-mcp-adapters  ❌ 未装 —— 本稿**不加**（D2）
```

⚠️ **`mcp` 带进来的是 `httpx2`（2.13.0），与本仓业务用的 `httpx`（0.28.1）是两个独立发行包。**
MCP 传输 `import httpx2`。⇒ **§7.1 的超时/§5.6 的凭据头都必须通过自建的 `httpx2.AsyncClient` 注入**，
**不能**复用业务那边的 httpx 客户端。

### 3.5 🔴 装配点的同步/异步错配（本次的主要工作量）

| | 形状 |
|---|---|
| `build_tools(tenant_id, ctx) -> list[ToolSpec]` | **同步**、按租户、**每请求调用**（`loop.py:329` / `routes_agent.py:122`） |
| MCP 工具发现 `list_tools()` | **异步网络 I/O**，且是**平台级**配置（无租户维度） |

⇒ **不能在 `build_tools` 里 `await`**。正解：发现结果进**进程内缓存**（TTL + 配置写入时主动失效），
`build_tools` **只读缓存**，缺失时**返回不含外部工具的集合**（降级，不是报错）。见 §4.3。

⚠️ 附带一处：`agent/tools.py:344 empty_toolset_reason()` 现在只会说「未开通数据问答」；
外部工具单独存在时的文案要补（否则「配了 MCP 但没开 nl2sql」会显示成「没有可用的工具」）。

### 3.6 SDK 事实速查（`mcp==2.2.0`，全部实测）

| 事实 | 值 / 位置 |
|---|---|
| HTTP 传输工厂 | **`streamable_http_client`**（**带下划线**，`mcp/client/streamable_http.py:681`）。⛔ `streamablehttp_client` **不存在** |
| 导入路径 | `from mcp.client.streamable_http import streamable_http_client` —— ⚠️ **不在** `mcp.client` 顶层 `__all__` 里 |
| 签名 | `(url: str, *, http_client: httpx2.AsyncClient \| None = None, terminate_on_close: bool = True)` —— 🔴 **没有 `headers` 形参**，凭据头只能经 `http_client` 传入 |
| 会话 | `ClientSession`（`mcp/client/session.py`）；`read_stream`/`write_stream` 现在**有默认值 None** |
| 协议版本常量 | 在 **`mcp_types.version`**（不是 `mcp.types`）：`KNOWN = 2024-11-05 / 2025-03-26 / 2025-06-18 / 2025-11-25 / 2026-07-28` |
| 握手 vs 现代 | `HANDSHAKE_PROTOCOL_VERSIONS` = 前四个；`MODERN_PROTOCOL_VERSIONS = ("2026-07-28",)`，其 docstring：**"revisions that use the stateless per-request envelope"** |
| `initialize()` | 返回 `InitializeResult{protocolVersion(必填), capabilities(必填), serverInfo(必填), instructions, _meta}`；校验返回版本必须落在 `HANDSHAKE_PROTOCOL_VERSIONS` 内，否则 `RuntimeError` |
| 现代协商 | `ClientSession.discover()`（`session.py:757`）→ `adopt()`；**每个请求的 `params._meta` 自带** protocolVersion + clientInfo + clientCapabilities（`_make_modern_stamp`，`session.py:153`） |
| `ToolAnnotations` | 字段 `read_only_hint / destructive_hint / idempotent_hint / open_world_hint`；Python 默认全 `None`，**语义默认**：readOnly=**false**、destructive=**true**、idempotent=**false**、openWorld=**true** |
| 注解可信度 | 🔴 SDK 自己的 docstring：**"all properties in ToolAnnotations are hints… Clients should never make tool use decisions based on ToolAnnotations received from untrusted servers."** |
| `CallToolResult` | `content`(必填) / `structured_content` / **`is_error`（默认 `False`）** / `_meta` / `resultType`；⛔ **没有** `ttlMs`/`cacheScope`/`nextCursor` |
| `ListToolsResult` | `tools`(必填) / **`ttl_ms`（默认 0）** / **`cache_scope`（默认 `'private'`）** / `next_cursor` |
| 内容块 | `TextContent / ImageContent / AudioContent / ResourceLink / EmbeddedResource` —— **后四种含二进制** |
| 能力声明 | 由**传没传回调**决定（`session.py:614-649`）；不传 `sampling_callback` ⇒ `sampling=None` = 不声明 |
| 不声明的后果 | **服务端框架硬拒绝**：`_require_capability`（`mcp/server/mcpserver/resolve.py:677`）抛 `MISSING_REQUIRED_CLIENT_CAPABILITY` |
| SDK 默认超时 | `MCP_DEFAULT_TIMEOUT = 30.0`、`MCP_DEFAULT_SSE_READ_TIMEOUT = 300.0`（`mcp/shared/_httpx_utils.py:13-14`） |
| 出站大小上限 | ⛔ **SDK 没有**。只有服务端侧的**入站** `max_request_body_size = 4 MiB` |

🟡 **`Client`（`mcp/client/client.py:157`）** 是 v2 新增的高层类，可直接吃 URL 字符串
（`mode: ConnectMode = 'auto'`，默认走 `server/discover` 而**不调用 `initialize()`**）。
本稿**首选低层** `streamable_http_client` + `ClientSession`，因为**自建 `http_client` 是必须的**
（§7.1 超时 + §5.6 凭据头）。`Client` 是否可替代，留到实现时对比。

---

## §4 落点与装配

### 4.1 装配路径

```
配置（平台级）                    PlatformSetting["mcp_ext"]
        ↓  (超管写入，写侧失效缓存 + 记录审计)
发现（异步，带 TTL 缓存）          list_tools() × N servers  →  适配成 ToolSpec
        ↓
装配（同步，只读缓存）             build_tools(tenant_id, ctx)  →  specs = 内置 + 外部
        ↓
循环（一字不改）                   agent/loop.py:123  raw.bind_tools([s.to_llm_tool() ...])
```

**降级原则（每个箭头都要有）**：配置读不出来 → 不挂；发现失败 → 不挂 + WARNING；
**任何情况下 `build_tools` 都必须返回一个可用的列表**，绝不因为外部 server 而抛。

### 4.2 命名与白名单

- 名字一律 **`mcp__<server_id>__<tool_name>`**（D3/`registry.py:52`）。`server_id` 由管理员在配置时定，
  **不由远端决定**（远端返回的名字是不可信输入，不能直接用来组 key）。
- 长度与字符集要**本地校验**：`[a-z0-9_]`、总长上限（模型 tool 名有长度限制）。远端名超长/含怪字符 ⇒ 跳过该工具并记 WARNING。
- `input_schema` 来自远端 ⇒ **必须校验**：是 `dict`、有 `type`、**限大小**、拒绝含外部 `$ref` 的 schema。
  畸形 schema 直接**跳过该工具**（不是让 `bind_tools` 去炸）。

### 4.3 工具发现的缓存（回应「缓存工具列表 + 定时刷新」）

| 项 | 做法 |
|---|---|
| TTL | **优先用服务端给的 `ListToolsResult.ttl_ms`**（`0` = 立即过期，SDK 默认）；未给或为 0 ⇒ 用本地 TTL（默认 300s） |
| `cache_scope` | 🟡 SDK 默认 `'private'`。**只认 `'private'`**；收到 `'public'` 也不共享给别的租户（我们的缓存本就是平台级，但别把它当可共享承诺） |
| 主动失效 | 🔴 **配置写入时必须失效**（不能只靠 TTL）—— 与 `tenant_features.invalidate_features` 同款做法 |
| 发现失败 | **保留上一次成功的缓存**（陈旧工具名比没有工具好？⛔ **不** —— 见下） |
| 🔴 发现失败/缓存过期的姿态 | **不装配外部工具**。理由：工具名/schema 变了之后照旧装配 = 调用必然失败（且失败原因看起来像"工具出错"），不如不挂 + 一条能看懂的 WARNING |

⚠️ **不要**把发现做进请求路径的临界区：`build_tools` 是**同步**的，任何 `await` 都得挪到
缓存刷新的后台任务或写配置的那次调用里（§3.5）。

#### 缓存由**两处**填（原写"三处"，实现时去掉启动预热 ⇒ D23）

| # | 时机 | 性质 |
|---|---|---|
| ① | **管理面写入配置时**（`put_mcp_ext`，紧跟 `save_config` 的失效之后） | **有界 `await`**（`_WARM_TIMEOUT = 20s`） |
| ② | **请求路径发现缓存冷/过期时**（`_kick_refresh`） | **后台任务，绝不 await** |
| ~~③~~ | ~~`main.py` 启动预热~~ | ⛔ **有意不做**，见 D23 |

① 之所以是"有界 await"而不是"顺手起个后台任务"：`save_config` **刚把缓存清空**，
接下来缓存是冷的 —— 而**冷缓存 = 下一次问答一个外部工具都不挂**。
管理员刚点完"保存"就去提问，看到的是"还是没反应"，而唯一的解释入口是翻日志。
这一步把"保存"变成"保存并连一次"，返回体里的 `status_detail.discovered / last_error`
就是**他当场能看到的证据**。

🔴 但**保存的结果不能取决于第三方连不连得上**：超时/失败只是把 `last_error` 写进返回体，
HTTP 照常 200、配置照常落库。写反了 = "第三方挂了"看起来像"保存失败"，
管理员会去反复重试保存而不是去查那个地址。

② 的形态不变，**这一次问答不加延迟**，下一次就能用上。

⚠️ ③ 去掉的代价与理由：**重启后的第一问**会少挂外部工具（② 在那一问同时被排程，
第二问就有）。换到的是"任何情况下启动都不外呼"。改回去要连"测试期怎么隔离"一起解决 ——
本仓**没有任何测试期检测惯例**（grep 过 `PYTEST_CURRENT_TEST` 一类写法，一处都没有），
而配置是全局的、跨测试残留的 ⇒ 每个 `TestClient(app)` 进 lifespan 都会真的外呼一次。

### 4.4 🔴 系统提示词里的工具菜单要动态化

`_AGENT_SYS`（`agent/loop.py:64-82`）**硬编码了三个工具的用法**：

```
- 需要具体数值/统计/排名/明细 → 调 `sql_query`
- 需要规章制度/条款/背景说明 → 调 `kb_search`
- 不确定本空间有没有可检索的资料 → 先调 `kb_list`
```

而且它是**可编辑、惰性种子化**的（管理员能在后台改，`agent/loop.py:135` 起）——
⇒ **存量部署的提示词里不会自动出现外部工具**，即使我们把它们装上了。

🔴 两条必须做：

1. 外部工具的**发现面只能靠它自己的 `description`**（`registry.py:54`：「模型完全据此决定用不用」）
   ⇒ `description` 要写「什么时候该用我」，且**不能含租户内容**（与 ③ §6.6 同一条）。
2. 工具目录要**程序化注入**（在可编辑提示词**之后**追加一段**不可编辑**的「本轮可用工具」清单），
   而不是改那段种子文本。否则：存量部署看不到新工具、管理员一改提示词就把清单改没了。

### 4.5 超时的接入点

🔴 **唯一改点**：`agent/loop.py:222-226`

```python
def _tool_timeout(name: str) -> float:
    if name == "sql_query": return settings.agent_tool_sql_timeout
    return settings.agent_tool_kb_timeout          # ← 外部工具会静默落进这一支
```

外部工具**必须有独立旋钮**（新增 `agent_tool_mcp_timeout`，默认建议 30s，与 `agent_tool_kb_timeout` 同阶），
判据按**前缀**（`name.startswith("mcp__")`）而不是逐个名字。**不要**让第三方 server 继承 KB 的旋钮——
将来调 KB 超时会连带改变第三方调用的行为。

### 4.6 🆕 包装层：`ToolSpec` 加两个可选字段，**不新增一层**（D17）

需求侧说的可配置项有 7 项，但**只有 2 项是行为**，其余 5 项都是配置：

| 需求侧的可配置项 | 落在哪 |
|---|---|
| 名称 / 描述（图标） | `ToolSpec.name` / `.description`（`description` 是**发现面**，用法提示就写在这里） |
| **「什么时候该调这个 Skill」的业务提示词** | 同上 —— **`description` 就是它**，外加系统提示词里那段程序化注入的工具目录（§4.4） |
| 权限：租户开关 | D5 的租户总开关 + 逐工具勾选/`data_egress` 表态（§5.5）；**不做**工具级角色权限（§11）。⚠️ `readonly` **不是**权限（D24） |
| 权限：用量配额 | 🆕 **硬配额**，§8.3 |
| 权限：审计开关 | 审计是**问答级一条**（§8.1），不做"逐工具开关"——关掉一条审计没有正当用途 |
| **入参前置校验** | 🆕 **`pre_check`**（本节的 `ToolSpec` 扩展） |
| **结果后处理** | 🆕 **`post_process`**（本节的 `ToolSpec` 扩展） |

```python
# 形状示意：三个**可选**字段，前两个由适配器构造时用闭包注入
@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict
    readonly: bool
    handler: Callable[[dict, ToolCtx], Awaitable[str]]
    pre_check:    Callable[[dict], str | None] | None = None   # 返回 None=放行；返回文本=拒绝并回喂模型
    post_process: Callable[[str], str] | None = None
    side_effect:  str = ""      # 🆕 三态纯回显（D24）："" / "read" / "write" / "unknown"
    untrusted_output: bool = False   # 🆕 交给循环层包不可信块（KB 自己包 ⇒ 留 False）
```

🔴 **`side_effect` 是一条"只许读、不许判断"的字段**（D24）：它存在的唯一理由是
**能力清单要如实标注** —— `GET /api/v1/agent/tools` 把 `readonly` 与 `side_effect` 一起回给
`/agent` 的「可用能力」屏，那里用三态 chip 区分「只读 / 对方标为可写 / 未声明只读性」。
一个布尔区分不出后两者（**对方逆着自己利益说的话** vs **零信息量**），
而这两件事的管理含义正好相反 ⇒ 塌成两态就把唯一值得看的信号抹掉了。
判定只有一个实现：`mcp_ext/loader.py::_side_effect_of`（读远端对象）
→ `_side_effect`（读适配后的 dict）→ 装配时写进 spec。**任何地方都不许再算一次。**

🔴 **两条实现约定，都是为了让 `loop.py` 继续"一行不用改"**：

1. **`pre_check` 不抛异常，返回一段文本** —— `_run_one_tool` 的契约是"永不抛"（`loop.py:234`），
   失败文本走**与工具错误完全相同的路径**回喂给模型（模型能看到"这个地址不允许"，据此换做法）。
   若它抛，就得改 `loop.py`，等于放弃接缝。
2. 🔴 **分工线：工具特有的处理在适配器内，通用的在循环层** ——
   - 适配器内：`pre_check`（§5.1 的 URL 校验 + 域名白名单）、`post_process`（清洗 / 格式统一）
   - 循环层：**截断**（`_truncate`）+ **不可信块包装**（D11）—— 这两条**必须**统一，不能靠每个适配器自觉

⇒ 顺序：`pre_check` → 调远端 → `post_process` → （循环层）截断 → 包不可信块 → 回喂模型。

🟡 什么时候才需要**独立的一层 + 一张表**（即需求侧说的"Skill 管理"）？
**当同一个远端工具要被 N 个租户按不同规则包装时**（§18.4）。P0 是**平台级单套配置 + 租户总开关** ⇒ 没有这个需求 ⇒ 现在引入它就是**提前抽象**。

---

## §5 安全

### 5.1 出站 SSRF：**两个面**，都要查（D6 + 🆕 D20）

```python
# crawl/security.py:82 —— 全仓唯一实现
def is_internal_host(host: str | None) -> bool: ...
```

**已有跨模块复用先例**：`api/routes_alerts.py:74`（`extract_host` + `is_internal_host`）。

#### 面 1：我们要连的地址（= MCP server 的 URL）

🔴 **三条必须遵守**：
1. **别在 MCP 模块里重写判定函数** —— 两份实现必然漂移，而这份代码的历史就是**修过 SSRF 绕过漏洞的**
   （判据从正则改为 **`socket.inet_aton`**，因为四种非标准 IPv4 写法全绕过）。
2. ⚠️ **只调 `is_internal_host`，不要动 `extract_host`** —— 那次修复明确只改了前者。
3. **校验时机**：**写配置时**校验一次（给管理员即时反馈）**且**在**发起连接前**再校验一次
   （DNS 可以变、配置可能被绕过 API 直接改库）。

#### 🔴 面 2：**工具参数里的 URL**（D20 —— 第二稿补上的真缺口）

**问题**：外部爬取类工具的入参就是 URL，而**去请求它的是远端，不是我们**。
一开始很容易得出"所以查了也没用"——**这个推理是错的**。

**真实攻击链**：政企场景下那个 MCP server **往往部署在同一内网**（甚至同一个集群）。
于是模型生成 `http://127.0.0.1:8000/api/v1/...` 或 `http://10.x.x.x/...` ⇒
**远端以它的身份（内网互信 / 无认证）去请求我们的 API** = **经第三方绕回打自己**。
即使远端在公网（此时打到的是**它的**云元数据，不是我们的），**入参校验也是合规底线**。

⇒ **入参校验不是"帮远端挡枪"，是保护我们自己**。落在 `pre_check`（§4.6）：

| 做什么 | 怎么做 |
|---|---|
| 哪些参数是 URL | **管理员配置时写死**（JSON Schema 的 `format: uri`，或显式字段名列表）。🔴 **绝不能靠模型自觉**，也不能靠"值长得像 URL 就查" |
| 逐个过闸门 | 复用**同一份** `is_internal_host`（面 1 那条红线同样适用） |
| 域名白名单 | 可选。如"只准爬 `.gov.cn`" —— 这既是安全**也是成本控制**（别拿第三方配额乱爬） |
| 拒绝时怎么回 | 返回一段可读文本（`pre_check` 不抛，§4.6），模型据此换做法；**不调用远端** |

⚠️ 不要把它做成"正则扫参数里所有像 URL 的串"—— 那既漏（编码/拼接就绕过）又误（正文里的链接被拦），
且给出的是**虚假的覆盖感**（§5.5 同一个教训）。

#### ✅ 已拍板（D22，2026-09-23）：允许内网 MCP，走**显式 host 白名单**

很多企业内部 MCP 就在内网。**结论：允许，但只对显式列出的 host 放行**。

配置形状（`PlatformSetting["mcp_ext"]` 的一级键，**不是**每 server 一份）：

```json
{ "internal_host_allowlist": ["corp.local", "10.1.2.3"] }
```

判据（`mcp_ext/guard.py::host_allowed`，**唯一实现**）：

```python
if not is_internal_host(host):
    return True                       # 公网侧：白名单**一个字都不影响**
return host_in_allowed(host, allowlist)   # 复用 crawl/security.py:221，别自己写匹配
```

🔴 白名单**只对已被判为内网的 host 生效** —— 它是一张"例外放行表"，**不是**一张准入表。
写反（不查 `is_internal_host` 就先看白名单）会让白名单变成**绕过公网判定**的口子。

- 条目 = **精确 host**（`10.1.2.3`）或**域后缀**（`corp.local` ⇒ `*.corp.local` 放行）。
- 🆕 **条目写入时经 `_host_key` 归一成裸主机名**，放行线是「**归一之后语义会不会变**」：
  - `http://127.0.0.1:8000/mcp` / `127.0.0.1:8000` ⇒ **收下，存成 `127.0.0.1`**。
    `_host_key` 本来就干这件事（去 scheme/userinfo/端口/尾点），而端口**从不参与匹配**
    ⇒ 归一不丢信息。管理员手边就是那条完整地址（地址格里就是它），拒掉只会让人
    以为自己填错了；存成裸名还有个好处：**界面上直接看得见"端口被去掉了"**。
  - `*.corp.local` ⇒ **显式拒绝**。条目**本身就是含子域语义**，而 `*` **不是通配语法**：
    `_host_key` 原样保留它，拿 `*.corp.local` 比 `news.corp.local` **恒为假** ⇒
    收下 = 一个**永不命中**的条目（与 CIDR 同一条理由：虚假的覆盖感）。
  - `10.0.0.0/8`、`10.0.0.0 - 10.0.0.255` ⇒ 拒绝，理由同上。
  - ⚠️ 判据**不能是「含 `:` 就拒」** —— `::1`（IPv6 环回）是这条白名单的真实成员。
- ⚠️ **不支持 CIDR**（`10.0.0.0/8`）：那要新写一段网段匹配 = **又一份判定实现**，
  正是 §5.1 红线要避免的东西。本批**显式拒绝**这种写法并给出人话提示
  （`config_store.py` 校验时只要条目里含 `/` 就报错并说明"请逐主机登记"），
  **不静默当字面串匹配** —— 后者会让管理员以为 `10.0.0.0/8` 生效了，而实际一个都没放行。
- ⚠️ **本批不合并采集源的白名单**（设计稿原建议）。合并要动 `crawl/` 那侧、
  还要定"谁的白名单优先"，属独立拍板；两套并存是**已知的重复**，不是遗漏。
- 与既有 `mcp_allowed_hosts`（`config.py:87`）**无关**：那是 ③ **入站**的 Host 头白名单，**方向相反**。

### 5.2 工具返回值是不可信输入（D11 + 一条既存缺陷）

**缓解五条，逐条都便宜**：

1. **截断**：`_truncate` 已存在（`loop.py:276-280`，上限 `agent_tool_output_max=12000`）。
2. 🔴 **统一在循环层包不可信块**（D11）：`_run_one_tool` 拿到 `out` 之后包一层，
   **而不是**要求每个适配器自己包。现状是 `tools.py:204-208` 由 KB 工具包 ⇒ 外部工具一多必漏。
3. **限次**：`agent_max_iters=4` + `agent_total_timeout=240s` 已是天然兜底，不新建机制。
4. 🆕 **`post_process`（在适配器内）**：清洗 + **格式统一** —— 把远端的 `structuredContent` 规范化成
   给模型看的文本、剥掉无意义包装（§4.6）。⚠️ **这是"可读性"处理，不是安全处理**，两者不能混为一谈。
5. **归因键绝不来自工具输出** —— `ToolCtx` 的字段全部由外层 HTTP 请求派生（`registry.py:22-29` 的红线）。

#### ⚠️ 「结果后处理」里**没有「脱敏」**（§5.5 同一个理由）

需求清单里的"结果后处理：脱敏、清洗、格式统一、截断"——**清洗/格式统一/截断**都能做（上面 1/4 条），
**「脱敏」做不到**：`DataMasker.apply(columns, rows)`（`utils/data_masking.py:90`）要求
**二维表 + 列名命中**，而外部工具返回的是**自由文本**，接不了。

结果侧要脱敏只有两条路，都要在**准入**时决定，而不是在**返回**时补救：

- **不接这个工具**；
- **只挑不需要我们给数据的工具**（查外部法规、查公开标准），从源头上没有敏感数据可漏。

🔴 **不要**在 `post_process` 里塞一个"通用脱敏正则" —— 那正是 §5.5 否决过的东西
（既漏又误，且给出**虚假的覆盖感**）。

#### 🔴 既存缺陷：agent 前端的答案渲染**没有 XSS 消毒**（⑤ 放大它）

| 位置 | 现状 |
|---|---|
| `frontend-agent/src/views/ChatView.vue:63` 工具结果 `{{ p.summary }}` | **纯插值，转义** ✅ |
| `ChatView.vue:62` 工具入参 `{{ p.args }}` | 转义 ✅ |
| **`ChatView.vue:67` 答案正文** `v-html="render(m.answer)"` | 🔴 **`marked` 渲染、无 DOMPurify** |
| 其它 `v-html` | 全是硬编码 `Icons.*` 常量，按构造安全 |

- `frontend-agent/package.json` 只依赖 `marked`，**没有 `dompurify`**；
  主 app 是配齐的（`static/js/app.js:75` 有 `DOMPurify.sanitize`）。

**攻击链**：第三方工具返回恶意 HTML → 模型**按系统提示词第 3 条的要求摘抄原文**（`loop.py:74`）
→ `marked` → 未消毒的 `innerHTML`。`<script>` 不执行，但 `<img onerror=…>` 会。

⚠️ 这条**今天已经存在**（KB 文档就是不可信输入），但 ⑤ 把不可信来源从「租户自己上传的文档」
扩到「**第三方控制的服务**」。修法很便宜：照 `app.js:75` 给 agent 前端加 DOMPurify。
**建议作为本方案的 P0 附带项**（不做的话，⑤ 等于把一个既存缺陷的输入面放大）。

### 5.3 🔴 注解只用于加严，永不放行（D9）

**MCP 规范自己这么说** —— `ToolAnnotations` 的 docstring（`mcp_types/_types.py:1366-1373`）原文：

> NOTE: all properties in ToolAnnotations are **hints**. They are not guaranteed to provide a
> faithful description of tool behavior… **Clients should never make tool use decisions based on
> ToolAnnotations received from untrusted servers.**

而且**语义默认值本身就是 fail-closed 的**：

| 字段 | 未提供时的语义默认 | 方向 |
|---|---|---|
| `readOnlyHint` | `false` | ✅ 保守（未声明只读 ⇒ 不当只读） |
| `destructiveHint` | **`true`** | ✅ 保守 |
| `idempotentHint` | `false` | ✅ 保守 |
| `openWorldHint` | `true` | ✅ 保守 |

（本仓 ③ 的 `mcp/server.py:53-59` 正是据此显式写 `destructive_hint=False` 的。）

⇒ 上一稿由此推出「闸门只能是本地白名单，`readonly` 由管理员逐工具显式确认」。
🔴 **这句话两头都不对，已被 D24 取代**：

- `readonly` 从来不是"管理员确认"的值 —— 它就是**远端注解的翻译**（`_side_effect_of`）。
  写着"本地确认"、实际取远端值，是最糟的一种：以为有闸门，其实没有。
- 用它当**装配闸门**是取错了信号。见 D24。

D9 本身**继续成立**，且是 D24 的前提：注解是**提示**，方向**单向**，绝不据此放行。
标了 `destructiveHint=true` ⇒ 只当作**给管理员的警告**（§7.5 探针的 `note`）；**没标 ≠ 安全**。
真正的准入判据是 **§5.5：这个工具会不会把租户数据发出去** —— 那是管理员逐工具显式表态的，
且是本方案**唯一**值得当闸门用的那一类信号。

#### 🔴 D24：`readOnlyHint` 当闸门是**取错了信号**（2026-09-23 拍板）

**结论**：`readonly` 不再是装配条件，降级成**如实回显的界面标签**。

理由三条，第一条是决定性的：

1. **`true` 零信息量。** 它是**对方自己填的**，而我们挂的正是"想被我们调用"的服务 ——
   想被调用的一方永远会写 `readOnlyHint=true`。⇒ 拿它当准入**挡不住任何恶意方**，
   挡住的只有"忘了写注解"的正经服务。🔴 **实测**：Arcade 官方 demo 的 `annotations`
   整个是 `None` ⇒ 一个工具都装不上，功能等于不存在（这正是用户踩到的那个"配好了却一个工具都没有"）。
2. **`false` 才是唯一值得信的那半句。** 说自己是写操作是**逆着对方利益**的
   （承认有副作用只会降低被调用的概率）⇒ 那句话有信息量，但它的信息量是
   **"该提醒管理员"**，不是"该拒绝装配"—— 拒绝一个对方**主动坦白**的工具，
   激励方向正好反了（逼着第三方把注解写成 `true`）。⇒ 落地成 §7.5 的 `note`（只在 `write` 时给句子）。
3. **真正的风险面不是"读写"，是"数据出境"。** 用户的原话："我既然想要使用外部的工具，
   数据肯定是要出去的。这一块数据不担心是否会涉及读写的。" 用写操作拒绝装配，
   防的是一个**已经决定接受**的风险（远端拿我们的数据做任何事，本来就不可控），
   却对**唯一可管的那件事**（这个工具会不会收到业务数据）毫无贡献。

**代价（诚实记下）**：管理员现在可以把一个**真会写**的工具勾上并装配。缓解是**三件可验证的事**，
没有一件依赖远端自述：① 工具级勾选 + `data_egress` 表态（§5.5，缺一不装）；
② 探针里对方自报 `write` 时给一句提醒（`note`）；③ 管理面把三态**如实标注**
（`只读` / `对方标为可写` / `未声明只读性`）—— 标签只是**标签**，不是依据。

**🔴 实现上最容易错的一点：闸门有两处，必须同时摘掉。**
一处是 `mcp_ext/loader.py::external_specs` 里的跳过，另一处是 `agent/tools.py` 末尾的
`[s for s in specs if s.readonly]`。只摘一处的话**测试照样绿**，而线上表现是
"管理员全勾了、工具一个都不挂"。⇒ `build_tools` 的返回值改成
`[s for s in specs if s.readonly] + _external_specs(tenant_id, ctx)`：
那道筛**只作用于内置工具**（`ToolSpec.readonly` 对内置工具仍是闸门，§3.4 不动）。

🟡 关于 `openWorldHint`：它的贡献**很小** —— 我们挂的**每一个**外部工具本来都是"访问公网"。
真正决定准入的判据是 **§5.5：这个工具会不会把租户数据发出去**，而不是它是否联网。

### 5.4 身份与租户隔离（D7 + D8）

#### ✅ 不向第三方传租户/用户身份（D7）

第一版草稿倾向于"传租户 ID + 用户标识，但不传内部 token"。**本稿不传**，三条理由：

1. **传了就是泄露** —— 租户 ID 是客户清单与内部命名，第三方不需要知道谁在问。
2. **首期用不上** —— 配置是**平台级单套**（D4），server 侧没有"按租户"的语义。
3. 🔴 **传了就等于要求一个我们无法验证的承诺** —— 一旦传了身份，隔离责任就落到第三方身上
   （"你要按这个 ID 隔离缓存/结果"），而我们**没有任何手段验证它做到了**。

🟡 若将来确有需要（例如第三方按租户计费），传**per-(tenant, server) 的不可逆假名**（HMAC 后的短串），
**不传真 `tenant_id`**。

#### ✅ 平台内部凭据绝不外发（红线）

发给第三方的只有**管理员为该 server 配的**凭据。**绝不**复用平台自己的 API Key / JWT / `jwt_secret`。
实现上：`ToolCtx` 的所有字段（`tenant_id`/`username`/`role`/…）**一律不进**出站请求头。

#### 🔴 反向请求：不声明能力 ⇒ 问题不存在（D8）

草稿里"外部 MCP 回调平台时要带独立凭证、不能信任它传的租户 ID"——**本稿的答案更简单**：

MCP 的 server→client 反向请求（`sampling` / `elicitation` / `roots`）**要求客户端先声明能力**。
SDK 里能力**由"传没传回调"决定**（`session.py:614-649`）：不传 `sampling_callback` ⇒ `sampling=None` ⇒ **不声明**。

而且这不靠对方自觉 —— **服务端框架会硬拒绝**：
`_require_capability`（`mcp/server/mcpserver/resolve.py:677`）在发起前断言，
不满足就抛 `MCPError(code=MISSING_REQUIRED_CLIENT_CAPABILITY)`。
客户端侧另有兜底（默认回调返回 `INVALID_REQUEST: "Sampling not supported"`）。

⇒ **我们不传这三个回调**。于是：
- 第三方**无法**让我们的模型去执行它的提示词（`sampling` 关掉 = 断掉最危险的那条）；
- 第三方**无法**弹窗问我们的用户（`elicitation` 关掉）；
- **"回调凭证"这套东西根本不需要设计**。

🟡 附注：2026-07-28 起 `roots` 已废弃（`session.py:1332` 有 `@deprecated`），
且该版本**移除了 client→server 通知**、elicitation 改走 `InputRequiredResult` 多轮往返。

#### 租户隔离：由**连接生命周期**结构性保证（D10）

见 §6.4 —— **不跨请求复用连接** ⇒ 不存在"两个租户共用一个会话"的形态。
这比"按租户分会话"更强：后者要靠一个我们写对的映射表，前者是**没有那个对象**。

### 5.5 出站数据（最不可控的一条）

**问题**：在 agent 循环里，**模型自己决定**往工具参数里塞什么。
"这个工具会不会收到业务数据"这件事，我们**无法在运行时判定**。

#### ⛔ 先否掉一个做不到的方案

在第一版草稿的清单里，"对传给外部 MCP 的参数做脱敏（手机号/证件号掩码）"——**本稿明确不做**，并写清理由：

1. **`DataMasker` 用不了**。`utils/data_masking.py::apply(columns, rows)` 的签名要求
   **二维表 + 列名命中**（`MASK_RULES` 靠列名关键词 + 值正则），作用对象是 NL2SQL 的结果行集。
   对"模型生成的工具参数 JSON"或"一段自由文本"**不能直接复用** —— 要复用得先造一层"伪列"提取，
   而那层的准确率不会比正则好。
2. **正则必然既漏且误**。编号写成中文、拆行、base64、加空格就漏；工号像手机号就误。
3. 🔴 **最要紧的是别把它写成"已有脱敏"** —— 一个漏报的合规控制比没有控制更危险，
   因为它会让评审与用户都以为这件事被管住了。

#### ✅ 改成三件**可验证**的事

| # | 做法 | 可验证性 |
|---|---|---|
| 1 | **默认不接** —— 没配 server = 没有外部工具（`PlatformSetting` 未覆盖天然满足） | 一条用例 |
| 2 | **逐工具显式勾选**「允许接收业务数据」，默认**不勾**。不勾 ⇒ **不装配**。🔴 **这是唯一一道工具级准入闸门**（D24 之后） | 一条用例 |
| 3 | **准入排序**：优先接**不需要我们给数据**的工具（查外部法规、查公开标准），要拿库结果的靠后 | 评审项 |

#### 🟡 DLP 降级为"审计信号"，不是控制

出站参数的**关键词命中**（`身份证`/`案件`/`企业统一社会信用代码` 等）**只记一条审计**，
**不阻断**。它的作用是**事后能查**，以及**给管理员一个"这个工具确实在收数据"的提示**。

同时：**结果侧**可以复用既有脱敏吗？—— 🟡 **只对外部工具返回的、要展示给人的结构化字段**考虑，
且必须**另立判定**（`DataMasker` 的形状不匹配，见上）。
**首期不做**，写进 §11 范围外。

### 5.6 凭据

| 项 | 做法 |
|---|---|
| 存储 | 平台级 KV：`PlatformSetting`（`models/core.py:116`），经 `utils/settings_store.py` 的 `set_override/get_override` |
| 🔴 加密 | 走**既有先例**，不自造。**首选 `crawl/content_crypt.py` 的 AES-256-GCM**（`oc1:` 前缀 + **域盐分离** `_PURPOSE_SALT`，密钥 = `sha256(salt + jwt_secret)`，裸字节不 base64）——它本来就是为「落库加密」写的；`utils/email_scheduler.py:28-56` 的 Fernet 是另一套（SMTP 专用，密钥多一层 base64）。**别混用两套前綴**。 |
| 解密失败 | **fail-closed**（照 `_decrypt_secret` 的 `except (InvalidToken, ValueError): return ""`）：解不开 ⇒ **不装配该 server**，不是当空值继续 |
| 本仓没有 KMS | ⚠️ 自托管单实例部署，无外部密钥管理服务。**局限要写明**：`jwt_secret` 泄露 = 全部凭据可解。比"我们用了 KMS"诚实 |
| API 边界脱敏 | 照 `crawl/redact.py::redact_source_for_api`（**全仓唯一实现**）：`GET` 回 `********` + 一个 `xxx_set: bool` |
| 写侧空值保留 | 照 `crawl/source_store.py:71,140` 的 `_CREDENTIAL_KEYS` + `_empty_credential(vv)` 跳过覆盖闭环 |
| ⚠️ 整体替换的字段 | 自定义 headers 这类**对象**必须**整体置空**才算清空（采集源 proxy 那个坑） |
| 🔴 绝不进前端/镜像/代码 | 前端只见掩码；`config.py` 里**不设**这个配置项（避免有人用 env 写死） |
| 🔴 `httpx2` 客户端 | 凭据头经**自建 `httpx2.AsyncClient(headers=…)`** 注入 —— `streamable_http_client` **没有 `headers` 形参**（§3.6） |
| 换行/注入 | 头值要**校验**（拒绝 `\r\n`），配置项做长度与字符集限制 |

### 5.7 权限：配置面与使用面**不对称**，要补一道

| 面 | 现状 | 需要的 |
|---|---|---|
| **配置面**（谁定义 server / 凭据 / 白名单） | 平台级。本仓"超管专属"的**先例是局部 helper**（`admin/routes.py:36-59`：`_get_auth(request)` 读 `request.scope["role"]`，再 `if role != "super_admin"`）。⚠️ 全仓**没有**共享的 `require_role`/`superadmin` 依赖（`utils/module_gate.py` 只有 `require_module`） | 新管理面挂超管门。**决策点**：照抄局部 helper，还是**把超管判定提成公共依赖**（后者动共享代码，需单独拍板） |
| **使用面**（租户能不能用外部工具） | 🔴 `api/routes_agent.py` 的四个端点**只挂了 `require_module("agent")`**（`:63`），**没有任何 `require_permission`** | 见 D5 的租户总开关 |

#### 🔴 D5：租户总开关必须「缺键 = **关**」

`utils/tenant_features.py` 的既有不变式是 **缺键 = 开**：
`DEFAULT_FEATURES = {k: True for k in RECORD_TYPES}`（`:25`），读取是 `feats.get(module, True)`（`:71-73`）。

🚨 若把 MCP 开关写成 `feats.get("mcp", True)` ⇒ **所有存量空间被静默开通一个第三方工具面**——
没有任何人点过同意。**这是本方案唯一一个"写错就变成安全事故"的地方。**

正解：**沿用 `skill_packs` 那套"同形反义"** —— 存在**另一列**且 **缺键 = 未安装**：
`tenants.skill_packs`（`models/core.py:55`）+ `utils/tenant_packs.py::packs_of` 的
`return dict(raw) if isinstance(raw, dict) else {}`（`:30-40`，**故意不做填充**）。
`tenant_packs.py:5-19` 有一张现成的对照表可引，`models/core.py:45-55` 的注释明确写了**绝不能合并**。

⇒ **租户开关存 `tenants.<新列>`，读法缺键=关**；**不要**塞进 `features` 那个 dict。

⚠️ 顺带两条既有约束：
- `Tenant.config` 的写路径必须走 `tenant_config_store` 的 `@_config_locked` + `with_for_update()`
  （否则与爬虫源并发写会**整包覆盖丢 key**）。
- 🔴 **绝不能把"每请求更新"的字段放进 `Tenant.config`** —— `models/core.py:90-91` 明确记着
  `last_used_at` 的教训（每写一次整行 FOR UPDATE ⇒ 该租户全部 config 写串行化）。
  "上次调用时间"这类字段要放别处。

#### 🆕 D25：配置面**搬不搬进**智能调度（2026-09-23，**当日修订：结论从「不搬」翻成「搬」**）

用户提过一个自然的问题：「外部工具装载为啥放在系统配置里面，不放到智能调度里？」
**初版答「不搬」。那个答案是错的** —— 用户第三次追问（「还是那个问题，我现在就想这一整块
放在智能调度里面，有啥影响」）之后我回源码复核，发现**初版的四条理由全都不成立**。
下面保留错在哪，因为这比结论本身有用。

##### ❌ 初版的四条理由，逐条为什么不成立

| # | 初版理由 | 在「**搬 UI、不搬 API**」下为什么不成立 |
|---|---|---|
| 1 | `/api/v1/agent/*` 是**整个可关的前缀** ⇒ 搬过去 = 某空间关模块则全平台配置面消失 | **推不出结论。** 这条只在「**API 也搬**」时成立。API 留在 `/api/v1/admin/mcp-ext`（不在 `/agent` 前缀下），前提就没了 |
| 2 | 凭据是平台身份 ⇒ 空间管理员会拿平台凭据连任意地址 | **混淆了两件事。** 凭据由**存储 + 端点校验**把关，不由**表单长在哪个页面**把关。API 仍挂超管门，谁能改从没变过 |
| 3 | 白名单必须同侧，下放 = SSRF 形同虚设 | 同 2。`internal_host_allowlist` 是平台级存储 + 平台级 API，**换一个渲染位置不改变谁能写它** |
| 4 | `loader._CACHE` 是进程内一份，按空间存要 N 份缓存 | **跑题。** 纯数据面的事，与 UI 位置完全无关 |

🔴 **四条全是关于「数据 / 权限放在哪」，我用它们回答了一个「界面长在哪」的问题。**
**论证是充分的，论证的是另一道题** —— 这是本条最该记住的一点：结论错，不是因为某一步推理错，
而是因为**从头到尾没在同一层上说话**。

##### ✅ 真正相关的两条（初版**完全没看**，其中第二条是同一个错误的重演）

**① `App.vue` 的 `moduleOn` 门会在模块关掉时吞掉整屏。**
`frontend-agent/src/App.vue` 是 `v-if="!app.moduleOn"` ⇒ **整壳**换成「智能调度未开通」空态。
配置屏搬进去会跟着消失。我在初版里引用了它（理由 1），却把它当成"不可搬"的根据；
它其实是"**搬要连门一起改**"的根据 —— 🔴 **但它证明的只是改动清单，不是需求本身**。
⚠️ 我这里一度写「所以『配置面必须在该模块关掉时仍可达』这条要求**是真的**」——
**那句话同日被推翻**，见本节末「🔴 追加复核」。

**② 🔴 `can_configure_external_tools` 挂在模块闸门后面 —— 和 ① 一模一样的错误。**
这个旗标（初版第 3 条补的「指路」用的就是它）挂在 `GET /agent/tools`
（`routes_agent.py:134`），而那个端点挂着 `require_module("agent")`（`:63`）；
`frontend-agent/src/stores/app.js` 的 `bootstrap()` 还有一句 `if (!moduleOn.value) return`。
⇒ 在**最需要它的场景**里取不到：

| 场景 | 结果 |
|---|---|
| 超管 + 空间**已**开通模块 | ✅ 拿得到（今天唯一走通的路径） |
| 超管 + 空间**未**开通模块 | ❌ `bootstrap()` 早退，请求根本不发；即便发了也 **403** |

🔴 **这就是 ① 的同一个错误**：我把「决定 UI 显不显示的旗标」放在了一道**比它要保护的那块界面
更靠前**的闸门后面 —— 这是**形状**上的错（门装错了位置），与「那条要求成不成立」无关。
⇒ 结论：**能搬**，但**有两件事必须一起做**（不是取舍）——

1. `App.vue` 的 `moduleOn` **收窄到业务两屏**（对话 / 可用能力），`activeTab` 初值取第一个存在的 tab
2. `can_configure_external_tools` **从 `/agent/tools` 搬到 `/api/v1/auth/me`**
   —— 平台级旗标挂平台级端点（那个端点没挂模块闸，且**已经**在下发
   `role`/`level`/`permissions`）；`/agent/tools` 删掉这个键，单一来源

🔴 **API 一行不改** —— `/api/v1/admin/mcp-ext` 仍是平台级、仍挂超管门。
**换的是渲染位置，不是谁能改。** 这一句是本次搬迁与「下放配置权」之间的分界线。

##### 初版那三条「补发现性」，现在怎么处理

| # | 初版补的 | 修订后 |
|---|---|---|
| 1 | 三态 chip（`只读` / `对方标为可写` / `未声明只读性`） | ✅ **保留**（与搬迁无关，D24 的界面投影） |
| 2 | 说明段说准来源：外部工具来自**平台配置** | ✅ **保留** |
| 3 | 指路深链 `/?open=external-tools` + 服务端下发 `can_configure_external_tools` | 🔴 **改形**：深链变成 **SPA 内的 tab 切换**（不再跨页），旗标**搬家**（见上）。⚠️ 深链本身、门户那一屏、以及 `/tmp/deeplink_check.js` 里那条用例**都要删干净** —— 见 `mcp-skill-design.md` §5.2 |

⚠️ 初版第 3 条里那条「要补那一屏自己的懒加载」（`extCfg` 还是 `data()` 初值 ⇒
「平台开关=关、零个服务」和"还没读"长得一样）**随那一屏一起消失** ——
它教训仍然成立，只是换了宿主：**新屏同样要用「加载中 / 空 / 失败」三态，别让"没读到"渲染成"没有"。**

##### 🔴 追加复核（2026-09-23，用户追问「有必要吗、目的是啥」）：这条**要求本身不成立**

①② 回答的都是「搬要顺带改什么」，**没有一条回答「为什么非要在模块关掉时可达」** ——
用户问必要性之后我复核，发现**这条要求我从未论证过，而且它站不住**。

原话是「平台级配置必须在该模块关掉时仍可达」。漏的那一步：
🔴 **「内容是平台级的」≠「入口必须是平台级的」。** 把超管在这个场景想干的事拆开：

| 他想干的 | 家在哪 | 受不受模块闸门影响 |
|---|---|---|
| 配外部服务（地址 / 凭据 / 白名单 / 工具启用） | `/agent` 的「外部工具」屏（`platform_settings['mcp_ext']`，**全平台一份**） | ❌ 去**任何一个开着智能调度的空间**都行 —— 而 `/agent` 默认对存量空间开通，所以总有 |
| 给**这个**空间开 / 关外部工具能力 | 门户超管租户页 → `PUT /api/v1/admin/tenants/{id}` | ❌ **完全不挂模块闸门**（只有 `_require_super_admin`） |

🔴 **两件事各自的家都可达 ⇒ 没有缺口。** 第二行还说明：真正需要「在未开通的空间里」
做的那个动作（开能力），**本来就不在 `/agent`**，它在家永远可达的平台页上。

唯一剩下的情形是**全平台所有空间都关掉了智能调度** —— 那时外部工具**没有消费者**，
配置面跟着消失是**对的**（留一个配了也没人用的屏才是坏设计）。
⇒ 这条「要求」保护的是一个**没有用户的场景**。

**同日定稿**（本次修订只动本文档与记忆，**代码一行不改**）：

- ❌ **不为此加任何门户入口。** 曾考虑过两条（顶栏图标补 `|| canConfigureExternal` ·
  挂进「系统配置」弹窗底部工具栏），**均不做**。
- ✅ **门户顶栏那个 `v-if="App.featureOn('agent')"` 图标不动** —— 需求作废后它**本来就是对的**。
  ⚠️ 我一度把它算成「同一个错误的第三个实例」，那个判断**以这条要求成立为前提**，一并作废。
- ✅ **搬迁留着** —— 但真收益不是可达性，是**内聚**：配置屏与「可用能力」屏同侧栏，配完立刻能看效果。
- ✅ **两条修复留着**（`moduleOn` 收窄 + 旗标搬 `/auth/me`）。后者顺带修掉一个**真 bug**
  （超管进未开通空间会落进**空主区、不报错**）。⚠️ 诚实说：它们现在守卫的是**不存在的场景**，
  形状正确、无消费者 —— **别为它们再加东西**。
- 📝 **验收口径更正**：冒烟只需验「**已开通**的空间里侧栏三项 + 工具行 chip 三态」；
  原先那条「进一个未开通的空间，仍应看到『外部工具』」**作废**。

🔴 **本条的元教训**：我给出「配置面必须在该模块关掉时仍可达」时，**没人拍板过它** ——
它是初版四条理由塌掉之后我自己补上去的，然后立刻被当成前提用了两轮。
**补一个未经确认的前提，比留着一条错理由更危险**：错理由会被审，补的前提不会。

---

## §6 协议与传输

### 6.1 🔴 绝不支持 stdio transport（红线，**比"别用错"更强的版本**）

第一版草稿说的是「stdio 只能用于本地子进程，别拿它接远端（会握手失败）」。
**本稿的立场更硬**：**stdio 一律不实现**，理由不是"用错地方"，而是：

1. **RCE 面** —— `command` + `args` 的配置项 = **在服务器上 spawn 任意子进程**。
   管理员配错/配置被篡改 = 直接命令执行。
2. 🔴 **完全绕过 SSRF 闸门** —— stdio **不出站**，§5.1 那道闸门连触发的机会都没有。

⇒ 若确有本地 MCP 需求，**让它自己跑成 HTTP 服务再注册**。写进 §12 红线。

### 6.2 传输：只有 Streamable HTTP

- ✅ **`streamable_http_client`**（§3.6：带下划线，不是 `streamablehttp_client`）。
- 🟡 老端点可能只有 HTTP+SSE（`mcp.client.sse.sse_client`）。
  **本稿 P0 不做 SSE 回退** —— 它会引入第二条会话/重连逻辑；写进 §11 范围外，
  需要时再评估（且要先确认目标 server 不能升级）。
- ⛔ WebSocket **不是** MCP 标准传输，不在考虑范围。

### 6.3 版本协商与降级

握手阶段协商 MCP 版本（`initialize()` 或现代的 `server/discover`）。**降级不该由我们手写**：

| 场景 | 怎么做 |
|---|---|
| 老版本 server | SDK 的 `Client(mode="auto")` / 我们自己的探测：先试现代，失败回落 `initialize()` |
| 字段缺失（`annotations`、`cacheScope`…） | 🟢 **SDK 已经处理**：现代侧的 `DiscoverResult` **没有 `serverInfo`**，SDK 把它挪进 `_meta` 的 stamp 且**缺失/畸形都读作 None 而不失败**（`session.py:131` 的 docstring：`display-only per the spec, so absent and malformed both read as None rather than failing the connection`） |
| 🔴 **我们自己的**决策性降级 | 必须 **fail-closed**：注解缺失 ⇒ 按 §5.3 的语义默认（destructive=**true**）处理；`ReadOnly` 决定权在本地白名单，**不看远端** |
| 🔴 空值/0 的语义 | `ListToolsResult.ttl_ms` 默认 **`0` = 立即过期**（SDK 有意如此，避免误开共享缓存）；负值会被 SDK 钳到 0。我们**不要把 0 当成"永久"** |

⚠️ `initialize()` 会**校验**返回的版本号必须落在 `HANDSHAKE_PROTOCOL_VERSIONS` 内，否则 `RuntimeError`。
⇒ 对方回一个我们不认识的版本 = **连接失败**。这是 SDK 的行为，我们只能**捕获并降级为"不挂这个 server"**。

### 6.4 🔴 会话生命周期：钉在「单次工具调用」（D10）

**先修正草稿里的一个前提**：MCP **不再一律是有状态的**。
2026-07-28（`MODERN_PROTOCOL_VERSIONS`）的 docstring 原文是
**"revisions that use the stateless per-request envelope"** —— 每个请求的 `_meta` 自带
协议版本 + `clientInfo` + `clientCapabilities`（`session.py:153` 的 `_make_modern_stamp`），
**没有可复用的会话状态**；该版本还移除了 client→server 通知。
老版本（`HANDSHAKE_PROTOCOL_VERSIONS`）才走 `initialize()` + 传输层会话。

草稿的顾虑「不要每次 callTool 都重新 initialize」**是对的**，但解法**不是**长驻会话池：

| 方案 | 判断 |
|---|---|
| 每次 `callTool` 新建连接 | ✅ **P0 选它**。一次问答 ≤ `agent_max_iters=4` 次工具调用 ⇒ ≤4 次握手；而预算有 `agent_total_timeout=240s`。且现代版本**根本没有 `initialize`**（只有一次 `server/discover` 探测） |
| **进程级长驻连接池** | ⛔ **绝不**。① 跨租户复用（草稿自己点出的越权面）；② 对一个第三方长期持有连接与凭据；③ 断线/半死连接的状态管理会变成新的故障源 |
| 一回合一条连接（回合内复用） | 🟡 **P1 优化**。前提：把连接提到循环层（`ToolSpec.handler` 只有 `(args, ctx)`，装不下会话）⇒ 要动 `loop.py`。**先测，别提前优化** |

⇒ 收益：**"不同租户不能共用同一个 MCP 会话"这条约束不需要实现**，因为**没有那个对象**。

### 6.5 结果形态

| 事实 | 我们的处理 |
|---|---|
| `is_error` 默认 **`False`** | 🔴 **必须显式读 `is_error`**，不能"有 content 就算成功" |
| `structuredContent`（`Any`） | 优先用它的 `json.dumps`；但它**不可信**，仍要截断 + 包不可信块 |
| `content` 是 **5 种块**的联合 | **只有 `TextContent` 进模型上下文**。`Image/Audio/EmbeddedResource/ResourceLink` 含**二进制** ⇒ **只回一句"该工具返回了一份<类型>内容，未纳入上下文"**，绝不把 base64 塞进 prompt（既爆上下文又是注入面） |
| ⛔ SDK 无出站大小上限 | 只有服务端侧的**入站** `max_request_body_size = 4 MiB`。⇒ **出站必须自己限**（§6.6/D12） |
| `nextCursor` | 工具列表分页。**P0 只取第一页**并记 WARNING（工具数异常多本身就是信号） |

### 6.6 大结果与流式

1. 🔴 **传输层字节上限（D12）**：`_truncate` 是在**拿到之后**截断，
   而一个 500 MB 的响应在那之前已经进内存了。⇒ 自建 `httpx2.AsyncClient` 时**同时**做：
   建连/读超时（§7.1）+ **按累计字节数中断**（`client.stream()` 逐块累计，超限即停止读取并标记截断）。
   精神与 ③ 的 `mcp/client.py` 一致（那里也是"逐行读 + 遇到终点就停"，而不是等全部读完）。
2. **二进制块**：见 §6.5 —— 不落上下文。
3. 🟡 **流式结果（MCP 侧的 streaming）**：`CallToolResult` 是**一次性**返回，
   **没有**流式变体（`progress_callback` 是进度通知，不是内容流）。
   ⇒ **P0 明确"不支持流式工具结果"**，写进 §11，**不要假装支持**。

---

## §7 稳定性

### 7.1 独立超时（🔴 有一个必然踩的坑）

🔴 **SDK 自带的默认读超时是 `MCP_DEFAULT_SSE_READ_TIMEOUT = 300.0`**
（`mcp/shared/_httpx_utils.py:13-14`），**大于 `agent_total_timeout = 240s`**。
⇒ 如果不自建 `http_client`，**一个挂死的第三方 server 会把整轮 agent 的预算吃光**，
表现为「用户等了 4 分钟，最后得到一个什么都没查到的答案」。

**做法**：
- 自建 `httpx2.AsyncClient(timeout=...)`，**显式**给 connect / read / write / pool 四个值；
- 新增 `agent_tool_mcp_timeout`（§4.5）作为**单工具**上限，接在 `_tool_timeout` 上；
- **读超时的语义是「每次读」**（不是总耗时）—— 这一点在 ③ 的 `mcp/client.py:44-48` 有完整推导，
  `LOOPBACK_STREAM_READ_TIMEOUT=120` 就是这么定的。MCP 侧**照同一思路**给，别照抄数值（量级不同）。
- 三层兜底已是现成的：单工具超时 → `agent_total_timeout` → 前端 300s abort。

### 7.2 并发隔离：bulkhead，不是队列（D14）

草稿建议「MCP 调用丢到独立异步任务队列，不占 Web 主请求线程」。**这条在本题材上不成立**：

agent 循环**同步等待**工具结果，拿到才能回喂模型、继续下一轮（`loop.py:255` 的 `await`）。
丢进队列 = 循环拿不到结果 = **无法继续**。

**正解（意图不变，手段换掉）**：

| 机制 | 做法 |
|---|---|
| **bulkhead** | `asyncio.Semaphore`：全局上限 + **按租户**上限（防单个租户占满） |
| 已有的隔离 | 循环本身是 async 的，**不阻塞事件循环**（这就是草稿担心的"占主线程"的正解：本来就没占） |
| 单工具超时 | §7.1 |
| 整轮超时 | `agent_total_timeout=240s` 已存在（`loop.py:354-358`） |
| 限流滑窗 | 🟡 可复用形状：`middleware/rate_limit.py` 的 `_SlidingWindow`（`:73-138`）。业务级先例是 `crawl/preview_limits.py::allow_preview`（per-租户+用户） |
| ⛔ 不要复用 | `FailoverLLM` / `ModelPool` 的 `mark_failure`+`fail_until`（`llm/model_pool.py:95,333`）—— 它是 **LLM 专用**（绑模型条目 + token 记账 + `cost_label`），**挪不动**。只可复用「`fail_until` + `time.monotonic()`」这个**形状** |

### 7.3 重试：框架层**不自动重试**（D13）

草稿的区分是对的（网络/5xx 可重试，业务错误禁止重试）。**本稿做得更狠**：

- 🔴 **框架层一律不自动重试工具调用**。
- 理由：本仓**已经有更好的机制** —— `_run_one_tool` 把错误**回喂给模型**
  （`loop.py:258-264` 把超时/异常转成一段可读文本），由**模型**决定要不要换个问法重试。
  这比框架静默重试好得多：**模型看得见失败**，且不会在用户不知情时重复副作用。
- `agent_max_iters=4` 是这件事的天然上限。
- 🟡 将来的**写工具**若要做重试，前提是**幂等**（MCP 的 `idempotentHint` 默认 `false`，且是**不可信注解** ⇒ 只能本地标注）。

### 7.4 错误标准化（照 ③ 的形状，但**面向模型**）

🔴 **先定消费者是谁**：外部工具错误的**第一读者是模型**（它要据此决定下一步），**不是前端**。
③ 的 `mcp/errors.py` 是「按 `(工具, 状态码)` 给出**下一步动作**」——**本稿镜像这个形状**，但文本写给模型看：

| 情形 | 回给模型的文本（示例形状） |
|---|---|
| 连接/超时 | 「外部工具服务暂时不可用（超时）。你可以基于已有信息作答，或换个不需要该工具的路径。」 |
| 远端协议/版本错误 | 「该外部工具与当前平台不兼容，本次无法使用。」 |
| 远端业务错误 | 原样转达（截断后），并标注这是**对方服务的报错**，不是本平台的结论 |
| 被 SSRF/白名单拒绝 | ⛔ **不装配即不出现**（不走到这一步） |

前端只看到 `tool_result` 的 `ok: false` + 摘要（`loop.py:270-272`），**不显示堆栈**（§7.5）。

### 7.5 降级与总开关

- **降级（逐层，都不能抛）**：配置读不出 → 不挂；发现失败 → 不挂；连接失败 → 该工具这一轮失败、
  其余工具照跑（`_run_one_tool` 的"永不抛"契约，`loop.py:234`）；
  **整轮**不允许因为外部 server 而失败。
- 🔴 **总开关**：一个平台级 `enabled` 布尔，**关掉即全部不装配**。
  且要**不改 DB 也能关** —— 配置读失败/未覆盖都等于关（`get_override` 返回 `None` 天然满足）。
- 🔴 **"配了但用不了"必须给出人话原因**：`empty_toolset_reason`（`agent/tools.py:344`）要能区分
  「没开数据问答」「没配外部服务」「外部服务发现失败」🆕「**正在跳闸**」「**已超配额**」——
  否则管理员看到的永远是"没有可用的工具"。

#### 🆕 探针：`reason` 与 `note` 是**两件事**（`POST /api/v1/admin/mcp-ext/probe`）

探针是"配了但用不了"的**唯一自助排障入口**。每个远端工具回四个字段，其中两个最容易混：

| 字段 | 内容 | 会不会拦住装配 |
|---|---|---|
| `eligible` | 布尔 | —— |
| `reason` | **不装配的理由**：没勾启用 / 没表态 `data_egress`（`_tool_eligible`） | ✅ 是 |
| `side_effect` | **远端自述**的三态：`read` / `write` / `unknown`（`_side_effect_of`，D24） | ⛔ **不是**（标签） |
| `note` | 给管理员的一句提醒，**空串 = 无需提醒** | ⛔ **不是** |

🔴 **只有 `side_effect == "write"` 才给 `note`**（"对方自己把这个工具标为非只读/破坏性"）。
`unknown` 刻意**返回空串**：标签栏已经如实写了「未声明只读性」，再对**每一条**工具都刷一句
警告，只会把上面那句真警告淹掉。变异验证：让 `unknown` 也返回句子 ⇒ 三态分离那条用例变红。

### 7.6 🆕 熔断（需求侧提了，第二稿补上）

第二稿只写了"可复用 `fail_until` 的形状"却没落地 ⇒ **缺口**。**应该做，成本很低**：

| 项 | 做法 |
|---|---|
| 状态 | **纯内存** per-server：`_fail_until: dict[str, float]` + `time.monotonic()`。**不落库**（重启即清零，符合"第三方暂时性故障"的语义） |
| 形状 | 照 `llm/model_pool.py:95,333` 的 `fail_until` / `mark_failure`。⚠️ **只复用形状** —— `ModelPool` 是 **LLM 专用**（绑模型条目 + token 记账 + `cost_label`），**挪不动**（R14） |
| 🔴 **什么算失败** | **只有**连接失败 / 超时 / 协议错 / 5xx。🔴 **业务错误不计入** —— 远端正常返回 `isError: true`（比如"你给的城市不存在"）**不是** server 挂了；把它算进去 ⇒ **一次参数写错就跳闸**，且跳闸后模型再也看不到工具，无法自我纠正 |
| 跳闸期间 | **不装配该 server 的工具**（与 §4.3 的"发现失败 ⇒ 不装配"同一口径），并在 `empty_toolset_reason` 里说明原因 |
| 恢复 | cooldown 到期**自动半开**：下次调用试一次，成功即清零 |

🟡 为什么"不装配"而不是"装上了再拒绝"：装了再去连 = **每轮问答都要白等一个超时**；
而且模型看不到不可用工具时，会自然地走别的路径（外部工具只是**增强**，不是唯一路径）。

#### ✅ P1 实现期补的三条（2026-09-23，都在 `mcp_ext/breaker.py` + `loader._handler`）

1. 🔴 **只挂调用路径，不挂 `refresh()`。** `refresh()` 的失败已由 `status()` 的
   `servers_ready` / `last_error` 完整暴露，且它是**后台任务**（`_kick_refresh`）⇒ 不占用户
   等待时间、不构成本节要解决的那个痛点；混进来还会产生"一次宕机被数两次"的双计。
2. 🔴 **超时到达时的异常是 `CancelledError`（`BaseException`），不是 `TimeoutError`。**
   `agent/loop.py` 用 `asyncio.wait_for(…, agent_tool_mcp_timeout)` 包着外部调用 ⇒ 30s 一到，
   **被调方（`_handler`）内部收到的是 `CancelledError`**，`TimeoutError` 只抛给 `wait_for` 的调用方。
   ⇒ 记账的 `except` 必须是 `except BaseException`，且 `CancelledError` **原样重抛**
   （不能翻成 `RuntimeError`，那会把"整轮被取消"变成"工具报错"）。
   写成 `except Exception` 的实现**在超时这一最主要的故障形态上永远不跳闸**，而**配额照记**
   （外层 `finally` 在取消传播时仍执行）—— 两条路径漏的不是同一件事，用例分开断言
   （`tests/test_mcp_ext_breaker.py::test_handler_records_failure_and_quota_on_timeout`，已变异验证）。
3. 🔴 **半开试探失败 ⇒ 立刻回到跳闸**，不是重新攒满 N 次。否则每次冷却到期，用户都要再白等
   N × 30s（`agent_tool_mcp_timeout`）才再次跳闸。
4. 🟠 **`ModelPool` 照抄不够**：它是"**一次失败即冷却**"（`model_pool.py:333-348`，
   直接 `fail_until = max(fail_until, now + cooldown)`），**没有连败计数器**。
   本节要的"连续 5 次"那个计数器是 P1 自己加的。

---

## §8 可观测与计费

### 8.1 审计

- **既有形态**：`api/routes_agent.py:188-197` —— 一次问答**恰好一条**审计，
  action=`智能调度`，detail 里拼 `工具名(成功/失败,ms)` 的轨迹。**本项目沿用这个形状**，
  外部工具的名字（`mcp__server__tool`）落进同一条轨迹。
- 🔴 **新增 action 必须同时进 `utils/audit_log.py` 的 `CATEGORY_MAP` + `CATEGORY_ORDER`**（`:92-132`），
  否则前端分类里看不见。
- 🔴 **参数脱敏按配置的键名白名单**，**不用正则**（§5.5 同理）；**只存摘要，不存大结果**。
- 🔴 **MCP 层不写审计**（③ 的 E11 同理）：审计由 HTTP 请求那一层写，避免两处口径。
- 🔴 `detail` 里**绝不出现凭据**。

### 8.2 链路追踪：本仓有**两套**，别混

| | `request_id` | `trace_id` |
|---|---|---|
| 形状 | **局部变量**，函数入参传递 | **ContextVar**（`utils/tracing.py:23-40`） |
| 生成 | `uuid4().hex[:8]`（`api/routes_agent.py:168` 等） | `with trace_context(f"agent-{request_id}")`（`routes_agent.py:243`） |
| 出现处 | 日志前缀 `[{request_id}]`（仓内统一约定） | **只在 `LOG_FORMAT=json` 时**进日志（`utils/log_setup.py:17-29`） |
| agent 自己的轨迹 | — | `AgentTurn.trace` JSON 列（`models/agent.py:99`），随 SSE 的 `done` 帧下发 |

⇒ 外部 MCP 的调用要**同时**带这两个：`request_id` 进日志前缀，`trace_id` 随 contextvar 自动传播。
🟡 建议**另存一个 per-server 的调用记录**（工具名、耗时、错误类别）以便排查第三方问题 ——
落点是 §8.3 的指标 + §8.1 的审计。
🔴 **本稿原写"不新建表"，P1 翻了**（理由见 §8.3 的「硬配额」）：配额要有**跨重启、跨进程**的
计数载体，而 Prometheus 计数器与 `audit_log` 都不承担那个角色。表是 `mcp_ext_calls`
（迁移 `a1b2c3d4e5f7`），§8.2 这条建议的"per-server 调用记录"顺带在它身上落了地。

### 8.3 用量与计费（🔴 不新增 `record_type`）

- **工具调用本身不消耗我们的 LLM token** ⇒ **不进 `cost_records`**。
  它耗费的是**第三方的配额**，跟我们的成本账不是一个口径。
  （工具 handler 内部若调 LLM，那些调用**已被既有代理自动记账**，不需要在这里做任何事。）
- **调用计数**：走独立模块 `mcp_ext/metrics.py`，**形状照 `crawl/metrics.py`**
  （模块级 `_metric()` 工厂 + prometheus 缺失降级成 `None` + 调用点先判 `is not None`），
  🔴 **不是**照 `metrics_business.py`（那是 NL2SQL 专用文件，只有命名风格可借）。
  四个指标：`mcp_ext_calls_total{tenant_id,server_id,outcome}`、
  `mcp_ext_tool_duration_seconds`（Histogram）、`mcp_ext_breaker_open_total{server_id}`、
  `mcp_ext_quota_denied_total{tenant_id}`。开关 `mcp_ext_metrics_enabled`（与 `crawl_metrics_enabled` 同族），
  **不是** `BUSINESS_METRICS_ENABLED`。
  ⚠️ 仓内**没有**通用的「非成本调用计数」DB 表；`cost_records` 的 `calls` 是 `get_stats` **聚合出来的派生量**，
  不是可写的独立字段 —— 这正是下面要新建表的原因。
- 🔴 **不新增 `RECORD_TYPES` 取值**（`cost/store.py:268-270` 四个：extraction / nl2sql / crawl / agent）。
  新增会牵动 `tenant_features.DEFAULT_FEATURES`、`admin/tenant_routes.py` 的校验、成本页分类 ——
  而本方案的调用**本来就不该进成本页**。

#### 🆕 硬配额（需求侧提的"用量配额"，第二稿只做了软预警 ⇒ 补上）

| 项 | 做法 |
|---|---|
| 形状 | 照 `crawl/quota.py`：`used_today(tenant_id)` + 配置 `mcp_ext_quota_daily_calls=0`（**0 = 无限，默认行为零变化**） |
| 维度 | **per-租户合计**（主）+ 可选 **per-server 上限**（防一个坏 server 吃掉全部额度）。两个配置项，0 = 无限 |
| 超限姿态 | **不装配** + `empty_toolset_reason` 给出"已超配额"（与 §7.6 跳闸、§4.3 发现失败**同一口径**：三条出口一个形状） |
| ⚠️ 计数落点 | **落库**（新表 `mcp_ext_calls`）。与熔断不同：熔断可丢（重启清零无害），**配额丢了就是漏闸** |

##### ✅ 落地（P1，2026-09-23）—— 🔴 **新建了表 `mcp_ext_calls`**（`models/mcp_ext.py`，迁移 `a1b2c3d4e5f7`）

本稿原写"不新建表"（§8.2 亦然），**翻了**。翻转的理由只有一条，但它是硬的：

> crawl 之所以能**不建表**，是因为它**已经有一张运行历史表**（`crawl_runs`）可以聚合。
> MCP **一张调用记录表都没有**（已全仓核实）。而配额必须**跨重启、跨进程** ——
> Prometheus 计数器重启即丢（且是进程内的），`audit_log` 只有"一次问答一条"的轨迹、
> 没有租户×服务的可聚合形状。⇒ 不建表就只能做**进程内**配额，那不是"硬配额"。

| 列 | 说明 |
|---|---|
| `id` / `tenant_id` / `server_id` / `tool` | 排查用；`tenant_id` 是配额聚合键 |
| `ok` / `elapsed_ms` | 🔴 **只做排查，绝不进配额口径** —— 配额是"**调用量**"，不是"成功率"（拿 `ok` 过滤 = "失败的调用不花钱"的错觉） |
| `started_at` | 🔴 **本地自然日**口径（与 `crawl/runs_store._sum_fetched_today` 一致）—— 别一个 UTC 一个本地 |

- 两条复合索引：`(tenant_id, started_at, id)` + `(tenant_id, server_id, started_at, id)`，
  对应 `used_today` / `used_today_by_server` 两个查询形状。**迁移与模型的索引集合有集合比较用例**
  （`tests/test_alembic_mcp_ext_calls_migration.py`）—— 只写一边的话，"重启了新代码但没跑迁移"
  的库会缺索引，而配额查询正好走它 ⇒ 全表扫且不报错。
- 🔴 **迁移不回填任何行**（同文件有用例钉）：回填一个假历史会让配额在升级当天**直接超限**。
- 🔴 **被 `guard` 拦下的调用不记**（压根没拨号；记了就成"安全闸门在吃配额"），
  **被 `pre_check` 拒的也不记**。计数点 = `_handler` 的 `finally`、且在 guard 之后。

##### 🔴 读库失败 ⇒ **fail-open**（拍板 S5，2026-09-23）

`within()` / `server_within()` 的异常一律**放行**（当作没超）。理由是**这个闸门的性质**：
配额是**成本**控制，不是**安全**控制 —— 安全那道是 §5.1 的 SSRF 闸门（`guard.py` / `_handler`），
离这条路径很远、不受影响。反方向（库一抖就把所有空间的外部工具静默关掉）正是 §7.5 要避免的
"什么都没发生，只能翻日志"。

⚠️ 实现上有个坑：**不能复用 `remaining()`** —— 它自己吞异常返回 0，而 `0 > 0` 为假
⇒ 恰好把"读库失败"判成"额度用尽"，方向正好反。`within()` 直接调**会抛**的 `_count()`。

##### 🔴 告警：挂**后台用量巡检**，不接 `alerts/`（拍板 S4）

`alerts/` 是**任务级**的（`trigger.py::check_and_trigger(rule, task)`，每个 `_get_metric_value`
都吃 `task`），而 MCP 调用**没有 task** ⇒ 接进去要改触发源入口，是另一块设计。
改在 `background.py::_usage_patrol_once` 加第三段（与"没有 task"的现状天然契合，有现成范本）：
逐租户比对 `mcp_ext_quota_warn_pct`（默认 80）+ 按日去重键 `ledger_key("mcp_quota", tenant_id, today)`，
`rule_id = mcp_ext_quota_warn`。渠道**复用 `crawl_patrol_channels`**（它实质上就是"平台运维告警渠道"，
只是名字带 `crawl_`）—— 那是**有意**的复用，改名要动部署配置、不在本批。

⚠️ `_send_patrol_alert` 的 `rule_id` 原本是**二元**表达式（`quota` 否则磁盘）。加第三档时
必须改成**显式映射**，否则新 kind 会**静默**归到磁盘那一支（告警照发、历史分类错）。

#### 🟡 两个概念要分清，别混着承诺

- **我方的额度**（我们配的每日上限）：**能做硬闸**，也能预警。
- **第三方自己的配额**（对方账户的额度）：**我们看不见** ⇒ 🔴 **不要承诺"第三方配额预警"**。
  能做的是**我方的调用量趋势告警**，且必须在文案里说清这只是**代理指标**（proxy），
  不代表对方还剩多少。把它说成"配额预警"是**虚假的覆盖感**（§5.5 同一个教训）。

---

## §9 为什么提取侧不接（明确写下来，避免以后被当成漏做）

提取的调用形状是 **`ainvoke(messages)` 单次固定调用**（`extraction/engine_providers.py`）——
一个提示词模板、一批字段、一次返回。**没有"让模型决定调什么工具"的位置。**

要接必须先把提取引擎重做成工具循环，那是**另一个量级的工作**，且与抽取任务的
批处理/重试/预算模型（`engine_budget.py`）耦合。**不在本方案范围。**

🟡 **正确顺序**：先让提取支持工具调用（独立方案），再挂 MCP。
**不要**为了接 MCP 去改提取引擎。

---

## §10 知识问答（RAG）—— 第二落点

> 🔴 **本节是补充评估，不是施工项**，未进 §13 的分期，也未进 §15 的验收标准。

### 10.1 现状

`api/routes_query.py` 的 `_build_rag_answer` 是 **检索一次 → 生成一次**（其后还有一次自检调用），
**全程未 bind 任何工具** ⇒ 与 SQL 直答一样，没有"让模型决定调什么工具"的位置。

### 10.2 🟢 它仍是比 SQL 侧好得多的落点

第一稿 §9.2 的论证**依然成立**（且不依赖 `sql_gen_mode` 这条，那条现在已经普遍不成立）：

| 反对在 SQL 侧挂工具循环的理由 | 对 SQL 问答 | 对 RAG 问答 |
|---|---|---|
| 工具循环产出的是**文本**，不是能继续 join 的表 | 成立 | ❌ **不成立** —— RAG 的产物本来就是散文 + 来源 |
| **不可复现**（同问题两次结果不同、无法复核） | 成立 | ❌ **不成立** —— RAG 今天就不承诺可复现 |
| **归因断链**（答案对不上哪张表/哪次查询） | 成立 | ❌ **不成立** —— `sources` / `snippets` 已是一等公民 |

三个具体场景（法规时效性 / KB 未命中的兜底 / 内外源交叉印证）见第一稿，**结论不变**。

### 10.3 🔴 必须先定的契约：外部来源不能混进 `snippets`

`_rag_reliability` 是拿 **KB 召回的 top-1 分**算硬信号、**与模型回答解耦**；`had_hits` 直接决定
要不要强制加免责声明。⇒ 外部 MCP 的命中**若直接塞进 `snippets`**：

- `_rag_reliability` 会**算错**（外部结果没有与 KB 可比的相关性分）；
- `had_hits` 的语义会变糊 ——「内部检索到」与「外部检索到」是**两件事**，
  而**「内部没查到」恰恰是今天免责声明的触发条件**。

⇒ 外部来源必须在结构上**与内部召回分开**、各带各的可靠度与来源标记。
**这是接 RAG 时最先要定的契约，不是实现细节。**

### 10.4 沿用不变

§5（安全）**逐条照搬** —— 它们描述的是「我们去调别人」，与挂在哪条链上无关。
且「返回值不可信」在 RAG 上**只会更危险**：RAG 的产物是**给人读的散文**，
注入成功的危害（诱导一个错误说法 + 附一条看起来权威的"来源"）**不低于** SQL 侧。

---

## §11 范围外（首期）

- ❌ **stdio transport**（§6.1，红线，永不）。
- ❌ **SSE 传输回退**（§6.2）—— 需要时另评。
- ❌ **多 server 并发编排 / 工具间路由**：允许多个 server 注册，但**不做**工具级编排策略。
- ❌ 🆕 🔴 **平台侧"工具串联编排"**（D18）—— 需求侧提的"多个 Skill 串联完成复杂任务"**不做**：
  **agent 循环本来就在做这件事**（`agent_max_iters=4`，模型自己决定串/并行调用）。
  平台侧再叠一层编排 = **两套调度器打架**：谁决定顺序？超时怎么算？失败重试归谁？
  正确做法是**把工具描述写清楚**，让循环去编排。
- ❌ 🆕 **独立的「Skill / 技能管理层」**（D16 / D17）—— `ToolSpec` 加两个可选字段就够（§4.6）。
- ❌ 🆕 **1:N 包装**（同一个远端工具封装成多个可调用项，D17）—— 代价见 §18.4，P0 不做。
- ❌ 🆕 **路径 B（普通 HTTP API 适配器）**（D19）—— P0 不做（见 §18.5）；
  且将来做时**响应解析绝不是自由脚本**（§12.13）。
- ❌ **租户级 MCP 配置**（D4）；租户侧只有总开关（D5）。
- ❌ **MCP resources / prompts / sampling / elicitation / roots**（D8；与 ③ §16 对称）。
- ❌ **流式工具结果**（§6.5：协议是一次性返回，SDK 无流式变体）。
- ❌ **工具级角色权限**（"某工具只给某角色"）—— 首期只有「装配 / 不装配」。
- ❌ **按租户分会话 / 会话池**（D10 直接不用会话）。
- ❌ **出站 DLP 式脱敏**（§5.5）—— 只做审计信号，**不写成合规控制**。
- ❌ **结果侧对外部返回做结构化脱敏**（§5.5 末尾）—— 形状不匹配，另立方案。
- ❌ **工具列表分页翻页**（§6.5：P0 只取第一页 + WARNING）。
- ❌ **改造提取引擎**（§9）、**改造 RAG 循环**（§10）。

---

## §12 🔴 红线汇总

1. **出站 SSRF —— 两个面都要查**（§5.1）：
   ① **我们要连的地址**：只调 `crawl/security.py::is_internal_host`，**别重写判定函数**
   （这份代码修过绕过漏洞）；⚠️ **别动 `extract_host`**；写配置时**与连接前**各校验一次；
   内网需求走**显式白名单**。
   🔴 ② 🆕 **工具参数里的 URL**（D20）：由**远端**去请求，但远端常在同一内网 ⇒
   模型生成 `http://127.0.0.1:8000/...` 就是**经第三方绕回打我们自己**。
   要查的参数**由管理员配置时写死**，**绝不能靠模型自觉**，也**不能**做成"正则扫所有像 URL 的串"。
2. **绝不支持 stdio**（§6.1）：spawn 子进程 = RCE，且**完全绕过** SSRF。
3. **绝不把平台内部凭据/身份发给第三方**（§5.4）：只用管理员为该 server 配的凭据；
   `ToolCtx` 的字段一律不出现在出站请求里。
4. **不声明 `sampling`/`elicitation`/`roots`**（§5.4）：不传回调。这是**断掉反向注入**的唯一开关。
5. **注解只加严、不放行**（§5.3）：MCP 规范自己说 "never make tool use decisions based on ToolAnnotations"。
   ⇒ 🔴 **也绝不拿它当准入**（D24）：注解只做界面提示。
   真正逐工具确认的本地决定是 **§5.5 的勾选 + `data_egress` 表态**。
6. **不可信块统一在循环层包**（D11），不依赖每个适配器自觉。
7. **租户总开关缺键 = 关**（D5）：**不得**放进 `features` 的"缺键=开"语义。
8. **不新增 `record_type`、不把 MCP 调用塞进 `cost_records`**（§8.3）。
9. **连接不跨请求复用**（D10）。
10. 🔴 **工具级准入只有一条**：勾了启用 **且** 表态了 `data_egress`（§5.5）。
    默认**不勾** ⇒ 不装配。⚠️ **不要**再拿 `readonly` 当第二条闸门（D24：它是远端自述，不是决定）。
11. 🔴 **新代码放 `mcp_ext/`，不放 `mcp/`**（D15）：
    `tests/test_mcp_import_boundary.py:24-28` 禁止 `src/octoever/mcp/` import 除 `config` 外的任何
    `octoever.*`，而适配器**必须** import `agent.registry.ToolSpec` ⇒ 放进去会**直接违反**那条断言。
    也与既有 `mcp/client.py`（③ 的回环 REST 客户端）区分开 —— 两者**没有**共同点：
    回环是「REST 内网直连」，本篇是「跨信任域的 MCP 协议互操作」。
12. 🆕 🔴 **不复活「Skill / 技能」这个词**（D16）：叫**「外部工具」**。理由见 §18.3 ——
    这个词在本仓用过两次、死过一次，第三次的含义会和两次历史打架。
13. 🆕 🔴 **响应解析绝不是自由脚本**（D19）：路径 B 若做，"解析"只能是**受限映射**
    （照爬虫的 `data_path` 形状）。**在服务器上跑用户提供的代码**与 stdio 同级红线（§18.5）。
14. 🆕 **`pre_check` 不抛异常、返回文本**（§4.6）：`_run_one_tool` 的契约是"永不抛"（`loop.py:234`）；
    抛了就得上改 `loop.py`，等于放弃接缝。
15. 🆕 🔴 **熔断的失败计数不含业务错误**（§7.6）：远端正常返回 `isError: true` **不是** server 挂了；
    算进去 ⇒ 一次参数写错就跳闸，且跳闸后模型看不到工具、无法自我纠正。

---

## §13 分期与工时

| 阶段 | 内容 | 人天 |
|---|---|---|
| **P0** | `mcp_ext` 骨架（凭据读取 + `streamable_http_client` + 自建 `httpx2` client 含超时与字节上限）；`list_tools` → `ToolSpec` 适配器（命名前缀 + schema 校验 + 只读判定）；发现缓存（TTL + 主动失效）；`build_tools` 挂载 + 降级；**面 1** SSRF 闸门；🆕 **`pre_check`**（**面 2**：入参 URL 过 SSRF + 域名白名单）；🆕 **`post_process`**（清洗 / 格式统一）；超时旋钮挂 `_tool_timeout`；bulkhead；错误文本面向模型 | **2.5** |
| **P0b** | 不可信块提到循环层（D11）；工具目录程序化注入（§4.4）；前端 DOMPurify（§5.2 既存缺陷）；租户总开关（D5，另列 + 缺键=关）；超管管理面 API + 前端（含 API 边界脱敏、空值保留） | **1.5** |
| **P1** | 🆕 **熔断**（§7.6，纯内存 per-server）；🆕 **硬配额**（§8.3，照 `crawl/quota.py`）；凭据 AES-GCM 加密（§5.6）+ fail-closed；租户/全局限流；指标 + 告警；`empty_toolset_reason` 分类文案（含跳闸 / 超配额）；`mcp__*` 审计进 `CATEGORY_MAP`；一回合一条连接的优化（若实测需要） | **1.5** |
| | | **合计 ≈ 5.5** |

**相比第二稿的增量（+0.5 天）**：入参 `pre_check`（P0，安全闸门不能等）、`post_process`（P0，机械活）、
熔断 + 硬配额（P1）。都是需求侧点出来的缺口（§18.1）。

**前置（本稿已大幅简化）**：~~`sql_gen_mode=agent` 必须开启~~ —— 🟢 **不再需要**（D1）。
现在的前置只有：`mcp==2.2.0`（**已装已 pin**）+ 管理员配了至少一个 server + 租户总开关打开。

### ✅ 落地状态（2026-09-23，D21 拍板：本批 = P0 + P0b）

| 阶段 | 状态 | 实际落地 |
|---|---|---|
| **P0** | ✅ **已实现**（工作区，未提交） | `mcp_ext/{config_store,loader,guard,errors}.py` + `agent/registry.py` 三个可选字段 + `loop.py` 的 `pre_check`/`post_process`/`untrusted_output` 顺序与 `mcp__` 前缀超时 + `tools.py::build_tools` 合并 + 目录程序化注入（同一条 system message） |
| **P0b** | ✅ **已实现**（同上） | 租户列 `mcp_ext`（缺键=关）+ 迁移 `f6a7b8c9d0e1` + 管理面 `admin/mcp_ext_routes.py`（GET/PUT/probe）+ 门户 SPA「外部工具」tab + `user.html` 空间开关 + `ChatView.vue` 上 DOMPurify<br>⚠️ 🆕 **「缺键=关」只对 `mcp_ext.enabled`（授权）成立** —— ⑥（`docs/mcp-skill-design.md`）在同一列里加了第二个子键 `disabled_skills`（**停用表，缺键 = 全开**，2026-09-23 由白名单翻案而来）。**两个键方向相反是有依据的**（授权 vs 运营裁剪），别当成笔误去"统一" |
| **P1** | ✅ **已实现**（工作区，未提交） | `mcp_ext/{breaker,usage,metrics}.py` + `models/mcp_ext.py` + 迁移 `a1b2c3d4e5f7`；`loader._handler` 三处记账（熔断 / 指标 / 配额）+ `external_specs` 两道闸门；`agent/tools.py::empty_toolset_reason` 补跳闸·超配额两支（**必须排在 `servers_ready` 之前**）；`background.py` 用量巡检第三段 + `mcp_ext_quota_warn`；`status()` 扩 5 个键；`ExtView.vue` 运行态行 + `agent.css` 一枚 `.ext-badge.warn` |

**P1 行里**已经做掉的**（写于 P0 之前，别重复劳动）**：

| P1 行里的项 | 现状 |
|---|---|
| 凭据 AES-GCM 加密 + fail-closed | ✅ **P0 已做** |
| `mcp__*` 审计进 `CATEGORY_MAP` | ✅ **P0b 已做**（`audit_log.py:128-131` 三条 action 全在）。🔴 且 §12.9 红线是「**MCP 层自身不写审计**」⇒ 这条本就不该有增量 |
| 租户/全局限流 | ⛔ **有意不做**：每问 ≤ `agent_max_iters=4` 次调用；HTTP 层已 120/min/IP+key —— 第三层是同一件事做三遍 |
| 一回合一条连接的优化 | ⛔ §13 原文标「**若实测需要**」⇒ 无实测证据 |

**P1 实现期偏离本稿的地方**：

1. 🔴 **新建了表 `mcp_ext_calls`**（本稿 §8.2/§8.3 原写"不新建表"）—— 理由见 §8.3。
2. 🔴 **指标模块换源**：`crawl/metrics.py` 的形状 + `mcp_ext_metrics_enabled`，
   **不是**本稿写的 `metrics_business.py` + `BUSINESS_METRICS_ENABLED`。
3. 🔴 **告警不接 `alerts/`**（本稿没写清落点）—— 挂 `background.py` 的用量巡检，理由见 §8.3。
4. 🟠 **配额读失败 = fail-open**（本稿未表态）—— 理由见 §8.3。
5. 🟠 管理面**不显示逐空间配额用量**（本稿没提 GUI）：那一屏是平台级的，
   摆某个空间的**用量**是苹果比橘子 ⇒ 只报平台合计 `calls_today` + 配置上限 `quota_limit`。
   某个空间超额时，用户那边由 `empty_toolset_reason` 给出"已达上限"的说明。

**实现期偏离计划稿的地方**（都在 §2/§4.3/§5.1 有对应条目）：

1. 🔴 **启动预热不做**（D23 / §4.3）—— 换成"管理面保存后有界预热 + 请求路径后台刷新"。
2. 🟠 **内网白名单与采集源的那套不合并**（D22 / §5.1）—— 合并要动 `crawl/` 那侧，属独立拍板。
3. 🟢 租户总开关在门户里的形态是**虚线框 chip**（与「已开通能力」的实心模块 chip 在视觉上区分），
   因为「外部工具」是**横切准入开关**，不是第 5 个业务模块（`RECORD_TYPES` 里**没有**它）。
   ⚠️ 🆕 **⑥ 在同一张表格里加了第二组 chip（能力包，实心、可点灰）** ——
   **两者的默认方向相反**：这个虚线框 chip **缺键 = 关**（授权），能力包 chip **缺键 = 全开**（运营裁剪）。
   别在界面上把两者做成同一个视觉范式（`docs/mcp-skill-design.md` 勘误 13）。
4. 🔴 `mcp__brand_new__whatever` 这类**陌生** `mcp__` 前缀名也走 MCP 超时那一档 ——
   前缀判据是**按前缀**（不是按已装配的名字），否则将来加一档超时会漏。
5. 🟢 出站字节上限用 `_CappedTransport`（自定义 `AsyncHTTPTransport`）**在读的过程中**中断
   —— 计划稿里标的"技术风险最高的一处"实测可行，**没有**降级成"四元超时 + `_truncate`"。

---

## §14 风险清单

| # | 风险 | 级别 | 说明与对策 |
|---|---|---|---|
| **R1** | 🔴 **SSRF：重写了一份判定函数** | 🔴 | §5.1。本仓这份代码**修过绕过漏洞**，二份实现必然漂移。对策：import 图断言 / review 检查项 |
| **R2** | 🔴 **提示词注入** | 🔴 | §5.2。⑤ 独有。对策：循环层统一包不可信块 + 截断 + 不声明反向能力 |
| **R3** | 🆕 🔴 **前端 XSS（既存缺陷被放大）** | 🔴 | §5.2。agent 前端 `marked` **无 DOMPurify**。对策：P0b 修它 |
| **R4** | 🆕 🔴 **租户总开关默认值写反** | 🔴 | §5.7。`features` 缺键=开 ⇒ 静默给所有空间开第三方工具面。对策：另一列 + 缺键=关 + 一条用例 |
| **R5** | 🆕 🔴 **SDK 默认读超时 300s > 整轮 240s** | 🔴 | §7.1。不自建 `http_client` 就必然踩。对策：显式四元超时 + 单工具旋钮 |
| **R6** | 🆕 **数据外泄** | 🟠 | §5.5。运行时不可控。对策：默认不接 + 逐工具显式勾选 + 审计信号（**不声称已脱敏**） |
| **R7** | 🆕 **装配点同步/异步错配** | 🟠 | §3.5。`build_tools` 同步、发现异步。对策：缓存 + 写配置时失效 |
| **R8** | 🆕 **一处放错包就违反 import 边界断言** | 🟠 | §12.11。对策：`mcp_ext/` 包 + 断言守住 |
| **R9** | `initialize()` 校验版本 ⇒ 不认识的版本直接 `RuntimeError` | 🟠 | §6.3。对策：捕获 ⇒ 降级为"不挂这个 server" + 可辨识 WARNING |
| **R10** | 为接 MCP 而改了提取引擎 | 🟠 | §9。对策：明确写在范围外 |
| **R11** | 有人开了 stdio 当"小功能" | 🟠 | §6.1。对策：**永不实现**，写进红线 |
| **R12** | 内网 MCP 需求把 `is_internal_host` 放宽 | 🟠 | §5.1。对策：显式白名单，绝不改判定函数 |
| **R13** | 把 §10 的 RAG 路线当成"顺手也能做" | 🟠 | §10。它**没有现成接入点**，且外部来源混进 `snippets` 会算错 `_rag_reliability` |
| **R14** | 🆕 复用 `FailoverLLM` 的熔断做 MCP 熔断 | 🟡 | §7.2。它是 LLM 专用（绑模型条目 + 记账），挪不动。只复用形状 |
| **R15** | 🆕 用 `DataMasker` 给"要外传的文本"脱敏 | 🟡 | §5.5。签名要求二维表 + 列名命中，用不了；硬凑会得到一个漏报的控制 |
| **R16** | 🆕 🔴 **把"上层不感知来源"宣传成"Agent 无感知"** | 🟠 **产品** | §1 边界。代码层成立、**模型层不成立**（工具名 + `description` 是唯一发现面）。宣传出去 ⇒ 换厂商那天预期"效果不变"、实际"行为漂移"。**这是产品侧风险，不是工程风险** |
| **R17** | 🆕 入参里的 URL 漏检（**经第三方绕回打内网**） | 🔴 安全 | §5.1 面 2 / D20。远端若在同一内网，模型生成 `http://127.0.0.1:8000/...` 就是打我们自己。对策：`pre_check` + 管理员写死要查的字段（**切忌正则扫所有像 URL 的串**） |
| **R18** | 🆕 业务错误被计入熔断 | 🟠 | §7.6 / §12.15。远端正常返回 `isError: true` ≠ server 挂了。算进去 ⇒ 一次参数写错就跳闸，且模型再也看不到工具 |
| **R19** | 🆕 1:N 包装（同一远端工具多个可调项） | 🟠 | §18.4。**模型面对 N 个相似描述会选错**，而选错表现是**静默走了不同约束**，不是报错；记账/配额粒度也会变糊 |
| **R20** | 🆕 路径 B 的"响应解析脚本" | 🔴 安全 | §18.5 / §12.13。自由脚本 = 在服务器上跑用户提供的代码，与 stdio 同级 |
| **R21** | 🆕 把"我方调用量告警"说成"第三方配额预警" | 🟡 | §8.3。第三方的额度我们看不见 ⇒ 虚假的覆盖感 |

---

## §15 验收标准

⚠️ **本节是计划稿的验收清单**（含 P1 项）。**实际落地到哪一步看 §13「落地状态」**。

🆕 **P1 已于同日（2026-09-23）补做**（工作区，未提交）⇒ 下列标 🆕 的第 14/16 条
（熔断跳闸 / 超日配额）与 §16 里的 `breaker.py` **现在都是现状**了。
⚠️ 但落地形状与本节的计划稿有**五处偏离**（新建表 / 指标模块换源 / 告警不接 `alerts/` /
fail-open / 管理面不显示逐空间用量）—— **验收请照 §13「落地状态」下面那张偏离表**，
别照本节的文字验收。

**可脚本验证（P0）**

1. 配**内网地址**的 server → **拒绝**（SSRF 闸门），错误信息可读；改库直连也要在**连接前**被拦。
2. 配**不可达**的 server → 问答**仍然成功**（不挂外部工具），日志有 WARNING。
3. 🔴 外部 server **挂死** → 问答在 `agent_total_timeout` 内返回，**不是** 4 分钟后才回来（R5）。
4. 🔴 外部工具返回 `isError: true` → 模型收到一段可读的失败说明，**不是**被当成正常结果。
5. 🔴 远端返回 `ImageContent`（二进制）→ **不进模型上下文**，前端显示"未纳入上下文"。
6. 🔴 远端工具名与内置**撞名** → 被前缀隔离，白名单不失效。
7. 🔴 远端注解全部省略 → **照样装配**（D24：注解不是闸门），但管理面标签显示
   **「未声明只读性」**，且**不给** `note`（未表态不是警告，逐条刷会把真警告淹掉）。
8. 🔴 租户总开关**缺键** → **不开通**（D5 的反向默认）。
9. 未配置任何 server → 行为与未上线本方案**完全一致**（`build_tools` 只返回内置三工具）。
10. 凭据在 `GET` 响应里**已脱敏**；`PUT` 传空 → **保留原值**。
11. 配置写入 → **下一次问答即生效**（缓存主动失效，不靠 TTL）。
12. 🔴 `tests/test_mcp_import_boundary.py` **仍绿**（`mcp_ext/` 不进 `mcp/`）。
13. 🆕 🔴 **入参 URL 命中内网 ⇒ 远端一次都没被调用**（D20 的判别力就在这里：断言"没拨出去"，
    **不是**断言"返回了拒绝文本" —— 后者在"先拨号再拒绝"的实现下也绿）。`http://127.0.0.1:8000/`、
    `http://169.254.169.254/`、非标准 IPv4 写法各一条。
14. 🆕 🔴 **远端返回 `isError: true` ⇒ 熔断计数不变**（§7.6）；连续 5 次**连接失败** ⇒ 跳闸（用例分离，别混）。
15. 🆕 `pre_check` 拒绝时**不抛异常**，走 `_run_one_tool` 的正常回喂路径（§4.6 / §12.14）。
16. 🆕 超日配额 ⇒ **不装配** + `empty_toolset_reason` 说"已超配额"（与跳闸、发现失败三条出口同形）。

**变异验证**（本仓铁律：没红的用例是空用例）——每条断言都要有一个能让它变红的变异，
例：把 `_tool_timeout` 的前缀分支去掉 ⇒ 用例 3 变红；把租户开关默认值改成 `True` ⇒ 用例 8 变红；
🔴 **把 `pre_check` 的 URL 校验摘掉 ⇒ 用例 13 必须变红**（这条最容易写成空用例）；
把 `isError` 也计进熔断 ⇒ 用例 14 变红。

**人工冒烟**
配一个公开 MCP server → 问一个需要它的问题 → 看到 `tool_call` / `tool_result` 事件
→ 结果进入答案。**不跑**：全量 pytest；像素级验证。

---

## §16 改动文件清单

**新增**（D15：**不放 `src/octoever/mcp/`**）

- `src/octoever/mcp_ext/__init__.py`
- `src/octoever/mcp_ext/config_store.py` —— `PlatformSetting` 读写 + AES-GCM 加解密 + 脱敏/空值保留
- `src/octoever/mcp_ext/loader.py` —— `streamable_http_client` + 自建 `httpx2` client（超时/字节上限/凭据头）
  → `ToolSpec` 适配（前缀、schema 校验、只读判定）；发现缓存
- 🆕 `src/octoever/mcp_ext/guard.py` —— **`pre_check` 的实现**：入参里的 URL 逐个过 `is_internal_host`
  （复用 `crawl/security.py`）+ 域名白名单；要查的字段由配置写死（§5.1 面 2 / D20）
- 🆕 `src/octoever/mcp_ext/breaker.py` —— 纯内存 per-server 熔断（§7.6）；**业务错误不计入**
- `src/octoever/mcp_ext/errors.py` —— 远端错误 → **面向模型**的可读文本（镜像 ③ `mcp/errors.py` 的 `(工具, 码) → 下一步` 形状）
- `src/octoever/admin/mcp_ext_routes.py` + 超管前端页
- `tests/test_mcp_ext_ssrf.py`（**含入参 URL 那一条**）、`test_mcp_ext_degrade.py`、
  `test_mcp_ext_adapter.py`、`test_mcp_ext_tenant_switch.py`、🆕 `test_mcp_ext_breaker_quota.py`

**修改**

- `src/octoever/agent/tools.py` —— `build_tools` 并入外部 specs；`empty_toolset_reason` 补分类文案（含跳闸 / 超配额）
- `src/octoever/agent/loop.py` —— `_tool_timeout` 加 `mcp__` 前缀分支；
  `_run_one_tool` 统一包不可信块（D11）；工具目录程序化注入（§4.4）
- 🆕 `src/octoever/agent/registry.py` —— 🔴 **加 `pre_check` / `post_process` 两个可选字段**（§4.6）
  ＋ 注释把「将来」改成"见 `mcp_ext/`"（契约已兑现）。
  ⚠️ 两个字段**都有默认值 `None`** ⇒ 内置三个工具与既有调用点**零改动**
- `src/octoever/models/core.py` —— `tenants` 加**一列**租户总开关（缺键=关，D5）
- `src/octoever/utils/tenant_packs.py` 或同级 —— 反向默认的读取函数（照 `packs_of`）
- `src/octoever/utils/tenant_store.py` —— 该列的按键写路径
- `src/octoever/utils/audit_log.py` —— `CATEGORY_MAP` + `CATEGORY_ORDER` 加新 action
- `src/octoever/admin/__init__.py`、`main.py` —— 注册新路由
- `src/octoever/config.py` —— `agent_tool_mcp_timeout`、MCP 出站字节上限、
  🆕 `mcp_quota_daily_calls`（**0 = 无限**，照 `crawl_quota_daily_pages` 的零变化默认）、
  🆕 熔断 cooldown 等**旋钮**（⚠️ **不放凭据**）
- `frontend-agent/src/views/ChatView.vue` + `package.json` —— **加 DOMPurify**（R3）
- `src/octoever/static/agent-dist/` —— 前端重新构建的产物

**不动**：`extraction/*`（§9）、`crawl/*`（只 import 它的 `is_internal_host`，不改它）、
`validator/`、`api/routes_query.py` 的 `_build_rag_answer`（§10 非施工项）、
**`src/octoever/mcp/*`（③ 一个字节都不动）**。

### 实际落地清单（2026-09-23，与上面那份计划稿的差异以本节为准）

**新增**

| 文件 | 说明 |
|---|---|
| `src/octoever/mcp_ext/__init__.py` | `PREFIX = "mcp__"` 等常量 |
| `src/octoever/mcp_ext/config_store.py` | `PlatformSetting["mcp_ext"]` 读写；凭据加解密（复用 `crawl/content_crypt.py`）；`merge_headers` 的**三种意图**；CIDR 显式拒绝 |
| `src/octoever/mcp_ext/loader.py` | 自建 `httpx2.AsyncClient`（四元超时 + `_CappedTransport`）→ `streamable_http_client` → `ClientSession`；`_adapt_tool`；发现缓存（**两处**填，§4.3）；`external_specs`；`probe` |
| `src/octoever/mcp_ext/guard.py` | 面 1 `check_url` / 面 2 `make_pre_check`；`host_allowed` 是唯一判据 |
| `src/octoever/mcp_ext/errors.py` | 远端错误 → **面向模型**的可读文本（**永不抛**） |
| `src/octoever/admin/mcp_ext_routes.py` | `GET` / `PUT` / `POST /probe`（仅超管）；保存后**有界预热** |
| `src/octoever/utils/tenant_mcp_ext.py` | `mcp_ext_enabled`（**缺键 = 关**）+ `invalidate_mcp_ext` |
| `alembic/versions/f6a7b8c9d0e1_add_tenant_mcp_ext.py` | `tenants.mcp_ext`（JSON，可空） |
| `tests/test_mcp_ext_{ssrf,adapter,degrade,tenant_switch,config_store,timeout,admin_api}.py` + `tests/test_agent_mcp_catalog.py` | 见 §15 |

🆕 **P1 已补上**（同日，工作区未提交）—— 上面这份 P0/P0b 清单之外**另有**：

| 新增 | 说明 |
|---|---|
| `src/octoever/mcp_ext/breaker.py` | 纯内存 per-server 熔断（连败计数 + 惰性半开） |
| `src/octoever/mcp_ext/usage.py` | 每日配额 + 调用记录（`record` 绝不抛） |
| `src/octoever/mcp_ext/metrics.py` | 四个 Prometheus 指标（照 `crawl/metrics.py` 形状） |
| `src/octoever/models/mcp_ext.py` + `alembic/versions/a1b2c3d4e5f7_add_mcp_ext_calls.py` | 表 `mcp_ext_calls`（🔴 §8.2/§8.3 原写"不新建表"，已翻） |
| `tests/test_mcp_ext_{quota,patrol,status_keys}.py` + `tests/test_mcp_ext_breaker.py`（扩） + `tests/test_alembic_mcp_ext_calls_migration.py` | 见 §15 |

⚠️ 配置项名是 `mcp_ext_quota_daily_calls` / `mcp_ext_quota_per_server_calls` / `mcp_ext_quota_warn_pct`
/ `mcp_ext_breaker_failures` / `mcp_ext_breaker_cooldown` / `mcp_ext_metrics_enabled`
（计划稿写的 `mcp_quota_daily_calls` 这个名字**从未存在**，别去找它）。

**修改**（与计划稿的差异：租户读取函数落在 `utils/tenant_mcp_ext.py`，**不是** `tenant_packs.py` 同级；
`main.py` **没有**改动 —— 无启动预热，D23）

`agent/registry.py`（三个可选字段）· `agent/loop.py`（`pre_check`→远端→`post_process`→`_truncate`→包块；
`mcp__` 前缀超时；目录注入）· `agent/tools.py`（`build_tools` 合并 + `empty_toolset_reason` 三支文案）·
`models/core.py` + `models/utilities.py:229` · `utils/tenant_store.py` · `api/schemas.py` ·
`admin/{__init__,tenant_routes}.py` · `utils/audit_log.py`（`CATEGORY_MAP` 三条）· `config.py`（超时/字节上限/TTL）·
`static/js/app.js`（门户「外部工具」tab）· `static/user.html`（空间开关 chip）·
`frontend-agent/src/views/ChatView.vue` + `package.json`（DOMPurify）+ `static/agent-dist/`（构建产物，⚠️ **入库**）

---

## §17 本稿相对第一稿改了什么

| 第一稿 | 第二稿 |
|---|---|
| D4 落点 = `create_sql_agent(extra_tools=…)` | **推翻** ⇒ 智能调度 `ToolSpec`（D1） |
| D5「是否接受与 `sql_gen_mode` 绑定」待拍板 | **问题消失** —— 新落点不受它约束 |
| §3.5 / §7.4 `_engine` 缓存坑 | **不成立**（智能调度不碰 `_engine`） |
| §3.3「`mcp` 未安装」 | **已装已 pin**；只有 adapters 没装，且**本稿不装**（D2） |
| §3.4 `get_tools()` 生态坑 / R7 第三方包漂移 | **风险消失**（不用适配器包） |
| §0 Q2「全仓 `bind_tools` 零命中」 | **过期** —— `agent/loop.py:123` |
| §4.4 缓解 = 截断 + 标注 | 加：**循环层统一包**（D11）、**前端 XSS 既存缺陷**（R3）、**注解不可信**（D9） |
| §4.5「不新建熔断器」 | 加：**bulkhead**（D14）、**框架不自动重试**（D13）、**SDK 默认 300s 超时坑**（R5） |
| 无 | 🆕 **协议与传输**整节（§6）：版本协商、无状态信封、会话生命周期、结果形态、大结果 |
| 无 | 🆕 **租户总开关缺键=关**（D5 / R4） |
| 无 | 🆕 **凭据/身份/反向请求**三条独立决策（D7 / D8 / §5.4） |
| 无 | 🆕 **可观测与计费**整节（§8）：两套 trace、不新增 record_type |
| 无 | 🆕 **出站数据**（§5.5）与**权限不对称**（§5.7） |
| 「工时 ≈ 4 人天」 | **≈ 5 人天**（新增协议层、bulkhead、前端 XSS、租户开关、指标） |
| 「前置：`sql_gen_mode=agent` 必须开启」 | **前置取消** |

---

## §18 与「预期稿」的差异（Skill 架构版，2026-09-23）

用户提出的架构是：**外部能力 → MCP Server / 普通 HTTP API → 平台 MCP Client → 包装成 Skill → Agent 调度 Skill**，
核心原则「Agent 永远只调用平台内 Skill，底层来源可随时切换、Agent 层不用改代码」。

### 18.1 骨架一致（收敛的部分，不用讨论）

| 预期稿 | 本稿对应 |
|---|---|
| Agent 只绑平台内统一抽象，来源可换、上层不改代码 | **就是** `agent/registry.py:1-10` 的承诺（🟢 代码层成立，见 §1 的边界） |
| 路径 A（原生 MCP）优先 | 同意，理由更硬：MCP schema **结构化** ⇒ 可程序化校验；手填配置没有可校验结构 |
| 出站白名单 / 独立超时 / 链路追踪 | 一致（⚠️ `mcp_allowed_hosts` 是 ③ 的**入站**白名单，方向相反） |
| Agent 最大轮次上限 | **已有**：`agent_max_iters=4` + `agent_total_timeout=240s` |
| 审计（租户/用户/工具/脱敏入参/耗时/错误） | 一致，位置现成（`routes_agent.py:188`） |
| 缓存工具列表 + 定时刷新 | 一致（优先用服务端 `ttl_ms` + 配置写入主动失效） |
| 权限判断留在平台，不交给远端 | 一致，**且是结构性的**（白名单与逐工具勾选全在本地）。⚠️ **`readonly` 不算**（D24）—— 它是远端自述，拿它当依据正是"把判断交给远端" |

### 18.2 🆕 预期稿点对了、第二稿缺的四处（已补进本稿）

| # | 缺口 | 补在哪 |
|---|---|---|
| 1 | 🔴 **入参前置校验** —— 第二稿只想到"我们要连的地址"要过 SSRF，**漏了"工具参数里的 URL"** | §5.1 **面 2** / D20 / §4.6 `pre_check`。这是**真缺口**（不是遗漏措辞）：远端常在同一内网 ⇒ `127.0.0.1:8000` 就是打我们自己 |
| 2 | **结果后处理**（清洗 / 格式统一） | §4.6 `post_process` + §5.2 第 4 条。⚠️ 但其中的**「脱敏」仍然做不到**（§5.2 末尾） |
| 3 | **硬配额** —— 第二稿只有 Prometheus 计数 + 软预警 | §8.3，形状照 `crawl/quota.py` |
| 4 | **熔断** —— 第二稿只写了"可复用 `fail_until` 的形状"，**没落地** | §7.6，纯内存 per-server，~20 行 |

### 18.3 🔴 命名：不复活「Skill / 技能」（D16）

**概念没问题**（完全可以做），**词不能用**。这个词在本仓已经用过两次：

| 时间 | 含义 | 结局 |
|---|---|---|
| `65738c2` / v0.108.0 | 「技能」= **触发式提示词片段** | **上线当天整包撤下**（`b88f875`/v0.111.0），理由正是**「与语义层职责重叠、抬高理解成本」**。代码全删；只有迁移 `e0f1a2b3c4d5` 与库里那一列**刻意留着**（删了整库 alembic 版本链全炸），ORM 已不映射 |
| `d8daca0` / v0.107.0 | 「技能包」④ | 已实现，但 **UI 名已改叫「语义包」** —— 它是术语/指标/关系预设，**是数据不是工具** |
| 预期稿 | 「Skill」= 包装后的**可调用外部工具** | 第三次 |

⇒ **统一叫「外部工具」**。三条理由：① 仓里已有 `ToolSpec`/`build_tools`/「工具」这套词，
**③ 用的也是「工具」**（13 个 MCP 工具）；② `features` / `skill_packs` 两列都长在"技能"这个词上，
再叠一层很难讲清；③ 第六个含义迟早会和前五个打架。

### 18.4 🆕 1:N 包装：P0 不做（D17）

预期稿："同一个远端 MCP Tool，可以封装多个不同规则的 Skill"。

**机制上完全可行**（N 个 `ToolSpec` 指向同一个远端工具），但**代价明确，不是白拿的灵活性**：

- 🔴 **模型面对 N 个描述相似的工具 ⇒ 会选错**。而选错的表现是**静默走了不同约束**
  （"只准爬政务" vs "只准爬招投标"），**不是报错** —— 这是最难发现的一类缺陷。
- **记账 / 配额 / 审计的粒度必须先定**：按 Skill 还是按远端工具？两者都没有明显更优，但不预定就一定会糊。
- 真需要 1:N 的场合（同一工具在不同业务语境下用法不同），**更好的做法是让 `description` 自己说清适用范围**。

⇒ P0 是**平台级单套配置 + 租户总开关**，**没有 1:N 的需求**。什么时候真有 N 个租户要各配一套规则，
再上"独立一层 + 一张表"（§4.6 末尾）。

### 18.5 🆕 路径 B：P0 不做，将来也只做「受限映射」（D19）

预期稿把"通用 HTTP API 适配器"放在阶段 3，方向合理（政企第三方大多没有 MCP）。但有一条红线：

- 🔴 **「响应解析脚本」绝不能是自由脚本** —— 那等于**在服务器上跑用户提供的代码**，
  与 stdio 同级（§6.1）。只能照**爬虫的 `data_path`**（`looks_like_json` 那套受限映射）的形状。
- **骨架可以复用 A**：同一个 `ToolSpec` 装配 + 同一套 SSRF（**两个面**）/凭据/审计/熔断/配额。
- ⚠️ **一条要确认的用例**：预期稿的 Demo 例子之一是"外部网页采集"。
  **我们自己的爬虫模块就是通用 HTTP 采集引擎**（SSRF / 凭据加密 / 脱敏 / POST body / JSONPath /
  限流配额 / 合规检查全做完了）。若那个 Skill 指的是"抓网页"这件事本身 ⇒
  包成外部工具再绕回来 = 加一跳网络 + 一个第三方依赖 + 一份数据外泄面，**换零功能增量**。
  若指的是**第三方采集 SaaS**（别人的 IP 池、别人的反爬）⇒ 那是另一个论题，但**要说清买的是什么**。

### 18.6 🆕 不做的三处，以及为什么

| 预期稿 | 判断 | 理由 |
|---|---|---|
| `destructiveHint` 危险操作拦截 | ❌ | 注解是**远端自述**。SDK docstring：*"Clients should never make tool use decisions based on ToolAnnotations received from untrusted servers."* 且语义默认值本身 fail-closed（未标 `destructiveHint` = **true**） |
| MCP 调用走**独立异步队列** | ❌ → **bulkhead** | agent 循环**同步等**结果才能回喂模型（`loop.py:255` 的 `await`）⇒ 丢队列 = **卡死**。另：循环本身 async，**不阻塞事件循环**，"占住 Web 请求线程"本就不成立 |
| 「Skill 组合编排」（多工具串联） | ❌ | **agent 循环本来就在做这件事**（`agent_max_iters=4`）。平台侧再叠一层 = **两套调度器打架**（谁定顺序？超时归谁？重试归谁？）。正解是**把工具描述写清楚**，让循环去编排 |
| 远端回调"必须单独校验凭证" | ✅ 但**用更省的办法** | 不传 `sampling`/`elicitation`/`roots` 回调 ⇒ 不声明能力 ⇒ **服务端框架自己硬拒绝** ⇒ 这个场景**根本不存在**，无需设计回调凭证（D8） |

### 18.7 分期对照

| 预期稿 | 本稿 | 差别 |
|---|---|---|
| 阶段 1：Client / 包装层 / 租户开关 / 审计 / 接 Agent | P0 + P0b | 基本一致（租户开关可并进 P0） |
| 阶段 2：白名单 / `destructiveHint` / 外泄开关 / 输出安全 | P0 / ❌ / P0b / P0b | `destructiveHint` 不做 |
| 阶段 2：独立队列 / 限流 / 熔断 / 配额预警 / 降级 | ❌→bulkhead / P1 / **🆕 补** / **🆕 补** / P0 | 队列改 bulkhead；熔断与硬配额本稿补上 |
| 阶段 2：后台页面 / 缓存工具列表 | P0b / P0 | 一致 |
| 阶段 3：多 MCP 服务 / HTTP 适配器 / 组合编排 | 多服务 **P0 就支持** / P1 / **❌ 不做** | 编排见 §18.6 |

---

## 附：一页速查

```
方向：③ 是把我们暴露出去；⑤ 是把别人接进来。风险面相反。

🟢 好消息一：落点现成，而且是**当初就为这个留的**
       agent/registry.py:1-10 「外部 MCP server 的工具将来只需适配成同一个 ToolSpec，
       loop.py 一行都不用改」—— 那个「将来」就是现在。

🟢 好消息二：那个「必须先开 sql_gen_mode=agent」的前置**不存在了**
       智能调度有自己的循环（agent/loop.py:123），sql_gen_mode 只喂 deps.py:175 一处。
       连带 _engine 缓存坑也一并消失。

🟢 好消息三：不需要 langchain-mcp-adapters
       ToolSpec.to_llm_tool() 直接产 OpenAI function dict，不需要 BaseTool。
       少一个第三方包 = 少一类版本漂移 + 少一个「工具在列表里但永不调用」的坑。

🟢 好消息四：mcp==2.2.0 已装已 pin（requirements.txt:46）。

🔴 五条最容易踩的（都实测过）：
   1. streamablehttp_client **不存在** → 是 streamable_http_client（带下划线），
      且不在 mcp.client 顶层导出；签名里**没有 headers** ⇒ 凭据头走自建 httpx2.AsyncClient。
   2. SDK 默认读超时 300s > agent_total_timeout 240s ⇒ 不自建 client 必然踩。
   3. ToolAnnotations 的 Python 默认是 None，但**语义默认 destructive=true / openWorld=true**；
      且 SDK 明写「Clients should never make tool use decisions based on ToolAnnotations」。
      ⇒ 白名单只能本地定，注解只能加严。
   4. CallToolResult 上**没有** ttlMs/cacheScope/nextCursor（那些在 ListToolsResult）；
      is_error 默认 False ⇒ 必须显式读。
   5. SDK **没有**出站大小上限（4 MiB 是服务端**入站**）⇒ 自己限字节。

🔴 红线：**SSRF 两个面**（我们要连的地址 + **工具参数里的 URL**）都复用 is_internal_host
        （别重写判定函数、别动 extract_host）· 绝不 stdio ·
        平台凭据/身份绝不外发 · 不声明 sampling/elicitation/roots ·
        租户开关缺键=关 · 不新增 record_type · 连接不跨请求复用 ·
        新代码放 mcp_ext/（放 mcp/ 会违反 import 边界断言）·
        🆕 不复活「Skill / 技能」这个词（叫**外部工具**）·
        🆕 响应解析**绝不是自由脚本**

🔴 最容易漏的一条：**入参里的 URL 也要过 SSRF**（D20）—— 远端常在同一内网，
   模型生成 127.0.0.1:8000 就是**经第三方绕回打我们自己**（§5.1 面 2）。

🔴 唯一的"写错就变安全事故"的地方：租户总开关的默认方向（§5.7）。
🔴 唯一"照 docstring 抄会踩"的地方：不可信块包装在 KB 工具手里，不在循环里（D11）。
🔴 唯一"产品口径会失真"的地方：「上层不感知来源」是**代码层**成立，
   **模型层必然有感知**（工具名 + description 是唯一发现面）—— 别宣传成"切换零成本"（§1 / R16）。
```
