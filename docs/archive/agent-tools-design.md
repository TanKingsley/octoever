# 智能调度的工具目录：能力扩容 + 逐项启停（设计稿）

> ✅ **状态：P0 已实现并已提交**（`0de35d2` / **v0.117.0**，2026-09-24）。
> ⚠️ 原文写的是「已实现（P0，**未提交**）」—— 那是**写作时点**的实况，已过期：
> 本文件与 `agent/tools.py` / `agent/loopback.py` 等**在同一次提交里入库**（见 §14 表尾）。
> 🔴 **P0 已提交 ≠ 全稿已落地**：**P1 与 P2 都已施工**（2026-09-25，**均未提交、未部署**）
> —— 见 §13 表尾「另立批次」指向的
> [`docs/archive/agent-write-tools-design.md`](agent-write-tools-design.md)（施工记录 §14）与
> [`docs/archive/agent-crawl-run-tool-design.md`](agent-crawl-run-tool-design.md)（施工记录 §14）。
> 用户 2026-09-24 批准了正文 + §13 三条建议
> （窄令牌：批 · 新工具默认开：批 · `crawl_run`：缓），实现补记见 §9.3 / §9.4 / §12.6 与 §14。
> 前置：阶段 2 后端地基（`docs/archive/agent-cockpit-stage2-design.md`）—— 本稿的**写**工具**依赖它的 HITL 闸门**
> 用户已定口径（2026-09-24）：**「可以不去用但是需要有，用户可以自行勾选是否启用，哪怕是内置工具」**

---

## §0 三个最常被问的

### Q1：为什么不让智能调度去复用 `/mcp` 那 13 个工具？

**因为身份。** `/mcp` 的 13 个工具是给**平台外**的 MCP 客户端用的，它们把调用者**入站请求头里的 Bearer**
原样转发给 REST 端点（`mcp/client.py:55-75` `caller_token(ctx)` **只读 `ctx.headers`、绝不读工具入参**；
`:108-118` 转发 `Authorization: Bearer {caller_token}`）。

智能调度**没有入站请求**可借：`mcp_ext/loader.py:128` 的出站头是**静态**的
`headers=dict(server.get("headers") or {})`。所以走回环只有两条路：

1. **全体用一把固定 key** ⇒ 所有空间的 agent 流量都以**那把 key 的租户与角色**行事（跨租户串味）；
2. **让 agent 进程自己签 token**（`auth/jwt_handler.py:43` 是全仓唯一的签发原语）⇒ 把 agent 变成伪造身份的机器。

**结论：Q1 的答案从 2026-09-24 起更硬了** —— 不是「不该做」，是**「回环到 `/mcp` 这一条比回环到自己的 REST 更贵、更绕」**（见 §5）。
本稿**不**复用 `/mcp`，但**采纳它的机制**：回环到平台自己的 REST 端点。

### Q2：不做行不行？——不可替代性

**逐工具答不可替代性这条路，本稿不走。** 用户口径已经把准入门挪了位置：

> 「可以不去用但是需要有，用户可以自行勾选是否启用」

⇒ **「目录齐全 + 逐项可勾选」本身就是那个功能**。所以本稿要答的不是「每个工具非做不可的理由」，
而是**三个替代问题**（§2 的 D1/D6/D7）：

| 新问题 | 为什么它取代了「不可替代性」 |
|---|---|
| **默认方向**是什么？ | 抄错方向 = 第二次「升级悬崖」（⑥ 的实证，§7.1） |
| **勾选面**在哪、键名怎么拼？ | 拼错 = 「永远停用不掉、且不报错」（`loader.py:531-536` 的原话） |
| 工具**变多之后模型选不准**怎么办？ | 这是唯一**没有自动化判据**的代价（§10.4） |

### Q3：最大的风险是什么？

**不是安全，是「同一件事两份实现」。**

十个能力里有七个的内部函数住在 `crawl.*` / `extraction.*`，而 `agent/` 有一条 **AST 静态红线**禁入这两个包
（`tests/test_agent_tools.py:500-509`）。直调它们必须把**路由里的闸门栈**在 agent 侧重写一遍：
模块闸门、角色、**脱敏**、审计。实测其中三项**漏了不报错**，其中一项是**真实凭据进模型上下文**（§5.3）。

⇒ 本稿的核心决策是**把闸门栈留在一份实现里**（§5 的 D3），代价是引入一个**内部窄令牌**（§6）——
**那是全案最危险的一块**，也是 §13 唯一需要用户拍板的地方。

---

## §1 目标与非目标

### 1.1 目标

1. 把平台**已有的**能力搬进对话，且**搬的过程不产生第二份闸门实现**。
2. 每个工具——**包括现有的三个内置工具**——都能被空间管理员**单独停用**（用户口径的原话）。
3. 新增的开关**不制造升级悬崖**。
4. 新增的工具**真的会被模型用**（不是「发了 schema 但模型不知道它存在」）。

### 1.2 非目标

- ⛔ **不复用 `/mcp` 那 13 个工具**（Q1）。
- ⛔ **不给 agent 加外部 MCP 客户端的任何新能力**（⑤ 已交付，与本期正交）。
  ⚠️ **2026-09-30**：⑤ 的客户端新增了 **STDIO 传输**（本地子进程），见 [⑤](mcp-client-design.md)
  **§6.1-rev** —— 那是 **⑤ 的配置面/传输层**，**不改 agent 侧任何代码**：仍只在 `ToolSpec`
  接缝上多出一批工具（Trace / 不可信包裹 / 脱敏 / 审批 / 配额 / 熔断自动继承）。本期的非目标
  一个字不变。
- ⛔ **不做「按租户过滤 `tools/list`」**（MCP 红线，`docs/archive/mcp-server-design.md`）。
- ⛔ **不扩 `crawl` / `extraction` 的写面**：本期新增的写操作**只有一个** `schema_reindex`，且它幂等（§4）。
- ⛔ **不改 `_AGENT_SYS` 种子提示词**（§8）。
- ⛔ **不改 `test_no_write_capable_imports` 白名单**（§5，这是本稿立场性最强的一条）。

---

## §2 决策记录

### D1 — 扩容**分三期**，写操作最后上

| 期 | 内容 | 前置 |
|---|---|---|
| **P0** | 6 个只读：`schema_describe` / `schema_preview` / `sources_list` / `crawl_quota` / `extraction_configs_list` / `describe_capabilities` | 无（不依赖阶段 2） |
| **P1** | `schema_reindex`（**写，但幂等、可从数据源重算**） | 阶段 2 的 `needs_approval` 落地 |
| **P2** | `crawl_run`（**写、非幂等、不可撤销烧当日配额**） | P1 之后 + 配额口径与审计补偿单独拍板 |

**理由**：用户要「有」，本稿给「有」，但按**不可逆程度**排序。`crawl_run` 的三条代价是实测的（§4.7），
它不该和只读工具挤在同一批里上线。

### D2 — 🔴 **不放** `crawl_status` / `extraction_status`（结构性不可用）

这两个工具要 `run_id`（`crawl/runs_store.py:871` 的 int 主键）/ `task_id`（`extraction/store.py:631`），
而**两个任务列表端点都没有被暴露成工具** —— MCP 的 13 个里也没有
（`GET /api/v1/crawl/tasks` 与 `GET /api/v1/extraction/tasks` 均不在 `mcp/server.py`）。

⇒ 模型**没有任何合法入口**拿到这两个参数，放进目录只会让它**编造 id**。
**要先补列表工具才谈这两个**，那是一件独立的小事，不是本期。

### D3 — 机制：**薄闸门直调 / 厚闸门回环**，判据是「要复刻的闸门栈有多厚」

见 §5。一句话：`schema_*` 与 `describe_capabilities` 直调（白名单**本来就放行**、零复刻风险）；
其余回环到平台自己的 REST（闸门栈**唯一实现**、AST 红线**一字不动**）。

### D4 — 🔴 回环的身份 = **内部窄令牌**（**待拍板**，§6）

不是提权：令牌的 `{sub, tenant_id, role}` 与**提问者当时完全相同**，是**延续用户自己的权限**。
但它仍然让进程里出现了一个**能签发身份的东西** ⇒ 单独一节写风险，单独拍板。

### D5 — 逐项启停用**停用表**语义，键 `mcp_ext.disabled_tools`（零迁移）

🔴 **缺键 = 全开**，理由见 §7.1（⑥ 的升级悬崖是实证）。
🔴 **内置工具的读函数绝不碰 `mcp_ext.enabled`** —— 否则一个从没开通外部工具的空间会**连 `sql_query` 一起丢**。

### D6 — 新增工具的**默认方向 = 开**

依据有两条，方向一致：`features`（`utils/tenant_features.py:23-41`，缺键 → True）与
`disabled_skills`（⑥ 的停用表，缺键 → 全开）。**代价如实记在 §8.2**（模型提示词会变）。

### D7 — 键名：内置工具用**裸名**，外部工具用 `<server_id>/<skill_id>`，**不混**

内置工具名受 `registry.py:55-56` 的约束（「内置工具用裸名」），且
`tests/test_mcp_ext_timeout.py:63-69` 已钉死 `TOOL_REGISTRY` 里没有任何名字以 `mcp__` 开头。
⇒ 停用表里两种键**天然不撞**，不需要前缀。

### D8 — 模型可见性走 `_tool_catalog`，**绝不改种子提示词**

`loop.py:298-313` 的 docstring 已经把结论写死了：「种子文本是**客户的资产**，我们不去动它」，
所以清单在**运行时**拼。这个机制**已经存在**，只是 filter 收在外部工具前缀上（§8）。

### D9 — 超时名单**搬去与 `ToolSpec` 同处**，并加一条「漏一个就红」的用例

`loop.py:227-238` 的 docstring 自己警告过：「写成『名单』的话，将来加一个内置工具就得记得来这里补一条，
而漏了的表现是**静默用错超时**」。⇒ 名单搬进 `tools.py`，`loop.py` 导入它（§9.2）。

### D10 — ⛔ **不做**「把闸门栈抽成共享函数放进 `utils/`」

这是最诱人的一条错路，单独列成决策是为了**禁止**它：`utils` 在白名单里，抽过去之后
`agent/tools.py` 可以**通过一次合法 import** 触达 `crawl.runner.launch_run`。
**红线会变绿，而它守的东西已经没了** —— 绿灯给出的是**假保证**。宁可改红线（本稿也不改），也不做这个。

### D11 — 能力负载的**成本上限**：外部工具的 `description` 必须夹住（已落地）

**问题不是"工具变多了"，是外部工具的说明完全没有上限，且每个字付两次。**
同一段说明同时进 `bind_tools` 的 schema 与运行时目录（D8），而 **每一轮都重发**
（写这节时 `agent_max_iters=4`；🆕 **2026-09-28 起默认 8** ⇒ 下面这张表整列
**要乘 2**，但结论方向不变：上限照旧要做）。实测（`cl100k` 代理）：

| 场景 | 每轮 token | ×4 轮 |
|---|---|---|
| **现状**：9 个内置（schema 1407 + 目录 749 + 种子 444） | **2,599** | ~10.4k |
| 10 个外部工具 × 1500 字说明 | 60,760 | 24 万 |
| 30 个外部工具 × 4000 字说明 | 481,920 | 193 万 |

⇒ 结论分两半，**方向相反、都有实测支撑**：

1. 🟢 **内置那一层现在不是问题，别动它**。2599 tok/轮 里能力只占一小半，对照
   「一次 `sql_query` 返回的一页表格往往就几千 token」。**触发条件写成数字**：
   内置 > 25 个（≈6.5k/轮）时才考虑 D8 的目录改成分组 + 按需展开；
   ⛔ 明确**不做**「按相关性问题挑子集」—— 挑漏了 = 工具静默不可用且**零红灯**。
2. 🔴 **外部那一层必须夹**：`loader.py::_describe()` 起身兼两个来源
   （远端 `tools/list` 给的、能力包写的），**两个都没有天然上限** ——
   后者尤其危险：它等于把每轮成本交给后台的一个输入框。
   ⇒ 新增 `settings.mcp_ext_description_max`（默认 600），`_cap_desc()` 只截 body、
   **永不截 head**（head 回显 `server_id / 远端名`，⑥ 起那是排障唯一能对上远端日志的线索）。
   ⚠️ 这条**刻意不用「0 = 不限」**（本仓别处如配额的惯例）—— 上限存在的意义就是堵一个
   **没有红灯**的成本口子，用 0 关掉等于把口子还回去 ⇒ `_cap_desc` 里夹了下限 80。

#### D11 补记 — 🔴 前缀缓存**实测**结果，以及一条更正

2026-09-24 对**同一个端点**（`settings.openai_base_url`，即 agent 真实走的那个）发了 4 次请求，
形状与 `agent/loop.py::_build_agent_llm` 逐字一致（system = `_AGENT_SYS` + `_tool_catalog()`，
tools = 9 个内置 schema）：

| 次 | 请求 | `prompt_tokens` | 命中缓存 |
|---|---|---|---|
| ① | 前缀 P（首轮） | 2064 | **0** |
| ② | 前缀 P（同前缀，隔 4s） | 2064 | **1920（93%）** |
| ③ | 前缀 P′（**开头**改一个字符） | 2066 | **0** |
| ④ | 前缀 P（**流式**，agent 最终答案轮的真实路径） | 2064 | **1920** |

⇒ 🔴 **更正本稿早先的说法**：我写的是「每轮都付」——**不对**。provider **自动开着前缀缓存**，
②③④ 证明它按**最长公共前缀**命中，且**流式路径同样命中** ⇒ 第 2–4 轮只付 ~144 tok，不是 2064。

**上限（`mcp_ext_description_max`）仍然要做**，但理由从"省钱"挪到"**收住尾部的确定性**"，四条：
① 首轮恒全额（③ 显示：开头一个字符变了就整体归零）；② 缓存是 **best-effort**
（TTL/淘汰/最小前缀门槛）⇒ **未命中的那一次就是全额**；③ 病态上界（30×4000 字 ≈ 48 万 tok/轮）
**一次未命中**就已很贵；④ 命中**单价低但仍按 token 计费** ⇒ 量的膨胀照样按比例放大账单。

✓ **顺带确认了一条设计性质**：稳定内容在**前缀的最前面**（种子 444 tok 在最前、目录在其后）
⇒ 目录变动只作废它之后的那一段，最稳的部分缓存最长。这是 D8「只尾追、不重写种子」的**附带收益**。

#### 🆕 补记 2（2026-09-28）— 内置 9 → 17：**绝对数已过期，比值仍成立**

Tier 0 + Tier 1 扩容（13 → 17 个内置）时按**与上表同口径**重测：cl100k · 线上形态
（`ToolSpec.to_llm_tool()` 的 `{"type":"function","function":{…}}`）· system = `_AGENT_SYS` + `_tool_catalog()`。

| 场景 | schema | 目录 | 种子 | **合计 tok/轮** |
|---|---|---|---|---|
| 13 个内置（扩容前） | 4,344 | 2,372 | 444 | **7,160** |
| **17 个内置（扩容后）** | 5,038 | 2,898 | 444 | **8,380** |

⇒ 本批 4 个工具的**边际成本 = +1,220 tok/轮**（**+305 tok/工具/轮**）。

🔴 **两条必须一起说，否则会得出相反的结论：**

1. **D11 表里那个 `2,599 tok/轮`（9 个内置）已经不能再用。** 它当时的隐含单价是
   ~156 tok/工具（schema）+ 83 tok/条目（目录）；今天是 **296** + **207**。
   两处都涨了：**工具数 9 → 17**，且**单个工具的重了**（`crawl_run` 那档 534–636 字的
   描述、本批四个回环工具各自的截断/自报说明）。⇒ **绝对值过期，比值（每工具数百 tok）成立。**
2. 🔴 **触发线「> 25 个（≈6.5k/轮）」的绝对值今天就已经越过**（17 个 = 8,380 tok/轮）。
   那条线写下时的隐含单价与今天不符 ⇒ **⛔ 别再用「还差 8 个才到线」自我安慰**。
   **但要分清它管的是什么**：25 这个数当初是为「目录改分组」定的，而分组省的是**可读性**
   不是钱（D8）。**动作不变**：⛔ 不做目录分组、⛔ 更不做「按相关性问题挑子集」（挑漏 =
   工具静默不可用且零红灯）——**线要重画，不等于线一过就得行动**。

⇒ 本批因此**照常做完**，理由是**缓存**而非「还便宜」：上面这张表的 8,380 **只在首轮全额付一次**，
D11 补记已实测**第 2–4 轮命中 93%**（≈144 tok）⇒ 一次四轮提问的增量在 **~1.2k tok** 量级，
相对「一次 `sql_query` 返回的一页表格几千 token」不构成决策依据。

⚠️ **留给下一个加工具的人**：这条线的**计数**（25）与**含义**（6.5k tok/轮）现在互相矛盾，
本稿**没有**替它们重新标定 —— 下次动内置工具时**先按上表同口径重测一次**再引用 D11。

⚠️ **同一批还量出一件与本稿无关、但更该管的事**：真实前缀是 **2064 tok**（DeepSeek 分词器），
而不是我用 `cl100k` 代理估的 2599 —— 代理值偏高约 25%，本文表里的绝对数按这个换算。

🔴 **为什么之前没发现**：这个口子的失效形态**不报错、不打日志、不改变任何行为**，
只表现为"这个空间最近又慢又贵" ⇒ 排查方向会被引到模型能力或数据库上。
它是 D9 那条纪律（「能推导的就不要手抄」）的反面：**能被第三方任意放大的量，必须夹住**。

#### 🆕 补记 3（2026-10-05）— 🔴 600 → **1500**，以及一条被误引了两处的订正

**改了什么**：`settings.mcp_ext_description_max` 默认 **600 → 1500**（`config.py:426`）。
下限 80 与「0 ≠ 关闭」两条**原样不动**。

**为什么**：600 是在 D11 正文那个「每一轮都付」的成本模型下拍的，而**那个模型已被本节 D11 补记否掉**
（前缀缓存实测命中 93%，流式路径同样命中）。理由收窄成「**收住尾部的确定性**」之后，
600 这个数**失去了它的主要依据** —— 剩下那四条只支持「要有上限」，**不支持「恰好 600」**。

**抬到 1500 不是新拍的**：上面那张表里本来就有「10 个外部工具 × 1500 字说明 = 60,760 tok/轮」这一档，
是**已经算过的锚点**。而 600 字 ≈ 100~150 英文词，对官方 reference server / GitHub / 数据库
这类**真** MCP 服务会**切掉真东西**（用法、参数语义、示例）。截断的失败模式虽然不静默
（留可见尾巴「……（说明过长，平台已截断）」），但「让模型长期只看到半条说明」是这个闸门的代价，
⛔ 不该由**一个已经作废的成本模型**来付。

🔴 **顺带订正一处被误引的事实**：D11 正文那句「**每一轮都付**」在本节补记里已被否掉，
可它当时**还活在两处下游** —— `config.py` 的注释（且自称「实测」）、
以及 `agent-context-budget-design.md` §2.5 的动机段（引 `config.py:399` 当论据）。
**两处已随本次一并订正。** 教训与 D9 同族：**结论改了，引用它的地方不会自己跟着改。**

---

## §3 现状事实（均已实测，行号对当前工作区）

### 3.1 三张工具面（现场核对，别混）

| # | 面 | 数量 | 准入面 | 谁在用 |
|---|---|---|---|---|
| ① | MCP 服务端 `/mcp` | **13** 个 `octoever_*`（11 只读 + `crawl_run` + `schema_reindex`） | 空间 API Key（②） | **平台外**的 MCP 客户端 |
| ② | 智能调度内置 | **3** 个（`sql_query` / `kb_search` / `kb_list`） | `feats["nl2sql"]` + `readonly` 过滤 | 对话 |
| ③ | 外部工具（⑤） | 今天 **0** 个 | 六道闸门（`loader.py:511-570`） | 对话 |

三者只有 ① 有 UI 之外的成文清单（`src/octoever/static/help/api.md:391-408`）；
① 与 ② 有 **3 个同名同义的重复**（`octoever_query`/`octoever_kb_search`/`octoever_kb_list`），
且**不能靠过滤消掉**（MCP 的 `tools/list` 不许按租户变）。本稿**不试图统一它们**。

### 3.2 装配链（`tools.py:336-361`）

```python
# tools.py:357-361
if feats.get("nl2sql", True):
    # P1 待接：if feats.get("crawl", True): specs += [SOURCES_LIST, CRAWL_RUN]
    #         if feats.get("extraction", True): specs += [EXTRACTION_RUN]
    specs += [SQL_QUERY, KB_SEARCH, KB_LIST]
return [s for s in specs if s.readonly] + _external_specs(tenant_id, ctx)
```

🟢 **`tools.py:358-359` 那两行 TODO 就是本稿的钩子** —— 模块闸门（crawl/extraction）与
工具开关（`disabled_tools`）是**两件事，都要**，且**都缺键 = 开**。

### 3.3 `ToolSpec` 加字段是安全的（承前批结论）

`registry.py:131-141` 十一个字段**尾部全部有默认值**；四个构造点
（`loader.py:579`、`tools.py:253/286/314`）**全用关键字实参**。

### 3.4 🔴 AST 红线的**意图与粒度不匹配**（本稿的关键事实）

`tests/test_agent_tools.py:439-450`：

```python
#: 这里禁的是**能不可撤销烧配额的写操作包**（crawl / extraction）。
_ALLOWED_OCTOEVER = {"config", "utils", "models", "cost", "llm", "db", "metrics_business"}
_ALLOWED_API = {"pipeline", "schemas", "deps"}
```

**intent 是「写操作包」，机制是「模块粒度」** ⇒ 连 `crawl/quota.py::used_today`（纯只读、
`used_today(tenant_id)` 带租户过滤）也在禁止之列。**十个能力里七个踩线。**

### 3.5 十个能力的租户作用域**全部成立**（安全不是瓶颈）

逐条核过：`get_connector`（`api/deps.py:127`）、`get_schema_retriever`（`api/deps.py:203`）、
`get_run`（`crawl/runs_store.py:871`，`filter(CrawlRun.tenant_id==…)`）、
`get_extraction_store(tenant_id)`（`extraction/store.py:986` → `_load()` 里 `EC.tenant_id == …`）、
`is_enabled(tenant_id, module)`（`utils/tenant_features.py:71`）—— **全部显式带租户**。

两个瑕疵（**不是**跨租户，是两个口径问题）：

- `crawl/quota.py:21 daily_pages()` 读的是**全局** `settings.crawl_quota_daily_pages`，
  而 MCP 的 description 写「**当前空间的**配额用量」⇒ **描述比实现宽**，本稿照实写。
- `crawl/runner.py:84 get_run_state(source_id)` 无 `tenant_id`（进程内 dict），
  靠 `source_id` 是 `cs_<uuid4[:12]>` 全局唯一兜底。

---

## §4 目录清单（P0 六个只读）

每个都标：**内部函数** / **直调还是回环** / **触发场景**。

### 4.1 `schema_describe` — 看业务库有哪些表、字段

- 内部：`api/deps.py:127 get_connector(tenant_id, datasource_id, db_name, db_names)` → `connector.get_all_tables_info()`；
  表白名单过滤走 `utils/datasource_store.py get_table_scope(...)`。逻辑**内联在 `routes_query.py:181-232`**。
- 机制：**直调**（`api.deps` + `db` 本来就在白名单里）。
- 场景：模型不知道库长什么样时先看一眼，避免 `sql_query` 瞎猜字段名。

### 4.2 `schema_preview` — 看某张表前几行

- 内部：同上 + `db/connector.py:378 get_table_sample(name, limit=…)`（5 分钟 TTL 缓存）。
- 机制：**直调**。
- 场景：字段语义不明时看样本值（「案由」到底存的是代码还是中文）。

### 4.3 `sources_list` — 本空间有哪些采集源

- 内部：`crawl/source_store.py:1217 get_crawl_source_store()` → `:933 list(tenant_id)`。
- 机制：**回环**（理由见 §5.3 —— 直调会**泄凭据**）。
- 场景：用户说「把某某网站的最新公告拉进来」时先确认源存不存在。

### 4.4 `crawl_quota` — 今天还能抓多少页

- 内部：`crawl/quota.py:26 used_today(tenant_id)` + `:21 daily_pages()`（**全局**）。
- 机制：**回环**（`crawl.*` 禁入）。
- 场景：「今天还抓得动吗」/ 判断要不要现在触发采集。**描述必须写成「
  本空间今日已用 N 页（上限为平台全局配置 M 页）」**，不许照抄 MCP 那句「当前空间的配额」。

### 4.5 `extraction_configs_list` — 本空间有哪些提取配置

- 内部：`extraction/store.py:986 get_extraction_store(tenant_id)` → `:315 list_configs()`。
- 机制：**回环**（`extraction.*` 禁入；且 router 上有 `require_module("extraction")`，回环**自动**带上）。
- 场景：「按哪个配置提取」的对话式澄清。

### 4.6 `describe_capabilities` — 本空间开了哪些模块、装了哪些语义包

- 内部：`utils/tenant_features.py:71 is_enabled(tenant_id, module)`（**与 `require_module` 同一判据**）
  —— 这一段**直调**；语义包那半段 `skill_packs/catalog.py:128 list_packs(tenant_id)`（**不在白名单**）走回环或降级。
- 机制：**混合**，这一个是本组唯一「两半走两条路」的。
- 场景：用户问「你能干什么 / 为什么查不了」——**这句话现在会让模型瞎猜**。
- 🔴 沿用 MCP 的纪律（`mcp/server.py:503-545`）：**失败 = 状态未知，绝不谎报「未开通」**。

### 4.7 P1 / P2 的两个写操作（本期不施工，先把代价写下来）

| | `schema_reindex`（P1） | `crawl_run`（P2） |
|---|---|---|
| 内部 | 回环 `POST /api/v1/schema/index`（`routes_query.py:260`）—— `clear_index()` + `index_tables()` + `_prune_stale_cache`(:237) **都已在那一个端点里**。⚠️ 只有在改走 R1 直调时才需要先把 `_prune_stale_cache` 搬出 `api.routes_query`（agent 的 AST 白名单只放行 `api.pipeline/schemas/deps`；先例 = `_get_aux_prompt` 已由 `routes_query` 搬到 `api/deps.py`） | `crawl/runner.py:142 launch_run(source, tenant_id, *, trigger, …)` |
| 幂等 | ✅ 幂等、可从数据源重算 | 🔴 **非幂等**（MCP 的 E22 已钉死 `idempotentHint=False`） |
| 配额 | 不烧 | 🔴 **不可撤销地烧当日配额** |
| 审计 | 无 | 🔴 路由的 `_log(request, ...)` **需要 `Request`** ⇒ 直调会丢 |
| 闸门 | `readonly=False` ⇒ 被 `tools.py:361` 拦下，**必须有 `needs_approval` 才装配** | 同上 |

⇒ 两个都**必须走回环**（审计、模块闸门、配额 429/409 语义全靠它），且**必须 `needs_approval=True`**。

> 🆕 **勘误（2026-09-24）**：本表原先在 `schema_reindex` 那格写「`_prune_stale_cache` **必须先从
> `api.routes_query` 搬走**」，那是 **R1 直调**下的前提，与本节自己的结论（两个都走 R2 回环）
> **互相矛盾** —— R2 不带任何 import ⇒ **这条搬迁不需要做**。活证据 = MCP 的
> `octoever_schema_reindex`（`mcp/server.py:445`）今天就是这么干的，零 import、已在跑。

#### 4.7.1 P1（`schema_reindex`）的动手清单

| # | 改哪 | 改什么 |
|---|---|---|
| 1 | `agent/tools.py` | 加 `ToolSpec(readonly=False, replayable=True, needs_approval=True)` + handler = 一次 `fetch_json(ctx, "POST", "/api/v1/schema/index", …)`（**空串整个字段不发**，照 `mcp/server.py:437` 的纪律）；进 `TOOL_REGISTRY` + **`build_tools` 里 `if feats.get("nl2sql", True)` 那条分支**（`tools.py:1033-1035`）+ `TOOL_TIMEOUT_SETTING`（漏了**静默落 30s KB 档**，见 D9）。⚠️ **`MODULE_BUILTINS` 不在 `src/` 里**（见 §14 勘误）—— 那个常量在**测试侧** `tests/test_agent_tools.py:72`，加工具时**两处都要动** |
| 2 | 🔴 `space_toggleable()` | **唯一真正的行为改动**：`bool(spec.readonly)` 会把写工具**两道筛都滤掉**，判据要变成「`readonly or needs_approval`」 |
| 3 | 三条反写工具的用例 | `test_agent_tools.py::test_registry_has_no_write_tools`（逐名 ban 了 `schema_reindex`）· `test_build_tools_filters_non_readonly`（第二道闸）· `test_agent_control.py::test_builtin_tools_are_replayable`（断言每项 `readonly is True`）⇒ 属**语义变了**，重写成「写工具进注册表的唯一通行证 = `needs_approval=True`」，⛔ 不能只是删断言 |
| 4 | 前端 / 迁移 | 都不用动。工具名与门户 chip 全由注册表推导；🟢 中文标签会缺（`TOOL_LABELS` 缺键回落裸名） |

🔴 **第 2 条的副作用待拍板**：`builtin_tool_catalog()` 与 `build_tools` 用的是**同一个函数**
（那是有意的），判据一放宽，**门户那组 chip 会第一次出现一个写工具**。倾向：**允许停用**
（停用是收紧，方向安全），但勾选框**绝不能**替代 HITL —— 「启用」不等于「已授权这一次调用」。
⇒ 这条与第 2 条一起拍，不要默认放行。

🔴 **顺序是硬的**：`needs_approval` 的消费点（`loop.py::_needs_approval` / `_stop_for_approval` K1′、
`agent/runner.py`）目前**未提交**，在阶段 2 的工作区里 ⇒ **阶段 2 落地前做不了 P1**。

⚠️ **超时档**：内层回环读超时 30s（`config.py::agent_tool_loopback_timeout`）与今天 MCP 那个工具
**同档**；重建大库索引可能真的顶穿，那时模型拿到的是「超时」而不是「重建完了」。
做 P1 时这一档值得单配（外层 40s 必须仍严格大于它）。

---

## §5 机制：薄闸门直调 / 厚闸门回环

### 5.1 三条路的对比

| | **R1 直调内部函数** | **R2 回环到自己的 REST** ✅ 本稿推荐 | **R3 回环到自己的 `/mcp`**（用户 2026-09-24 选的那条） |
|---|---|---|---|
| AST 红线 | 🔴 要为 7/10 改（§3.4） | ✅ **一字不动** | ✅ 一字不动 |
| 闸门栈 | 🔴 要在 agent 侧重写 | ✅ **唯一实现**（走的就是真端点） | ✅ 唯一实现 |
| 脱敏 | 🔴 **漏了 = 凭据进模型上下文**（§5.3） | ✅ 自动 | ✅ 自动 |
| 审计 | 🔴 `_log` 需要 `Request` ⇒ 丢 | ✅ 自动 | ✅ 自动 |
| 模块闸门 | 🔴 `extraction` 的挂在 router 上 ⇒ 绕 | ✅ 自动 | ✅ 自动 |
| 网络 | 零 | 一次 TCP 回环 | TCP + **一层 JSON-RPC** |
| 身份 | 不需要 | 🔴 **需要窄令牌**（§6） | 🔴 同 |
| MCP 层包袱 | 无 | 无 | 🔴 工具集不能按租户过滤 · 描述是给外部客户端写的 · 自调时 `data_egress` 语义为空 |
| 重复的工具定义 | — | 无 | 🔴 与 `/mcp` 那 13 个**两处维护** |

**R3 相对 R2 只多不少**（多一层 JSON-RPC + 三个包袱），用户选它的动机（「复用那 13 个」）
在 R2 里以**更低的成本**达成了：R2 复用的是**同一批 REST 端点**，而且 agent 侧的工具名/描述
是为对话写的（`kb_search` 而不是 `octoever_kb_search`）。**建议按 R2 施工**。

### 5.2 为什么「直调」在薄闸门那一档反而是对的

判据不是「读还是写」，是**「要复刻的闸门栈有多厚」**：

| 工具组 | 要复刻的东西 | 结论 |
|---|---|---|
| `schema_describe` / `schema_preview` / `describe_capabilities` 的模块半段 | **零**（无脱敏、无审计、无独立模块闸门；`api.deps`/`utils` 已在白名单） | **直调** —— 复刻风险为零，且省掉一次回环 |
| 其余全部 | 模块闸门 + 角色 + 脱敏 + 审计（**四项都实测存在**） | **回环** |

### 5.3 🔴 直调的三个「漏了不报错」（R1 的实测代价）

1. **`sources_list` 直调会泄凭据。** 脱敏的唯一实现在 **路由里**
   （`crawl/redact.py:29 redact_source_for_api`，调用点在 `crawl/routes.py`），
   `source_store.list()` 返回的 dict 里带 `cookies` / `login` / `proxy` / `output.conn.pass`。
   ⇒ 直接喂给模型 = **真实凭据进模型上下文**，而且它同时是一条**提示词注入**的放大路径。
   （这不是跨租户问题 —— 租户作用域是好的，`store.list(tenant_id)`。）
2. **`extraction` 的模块闸门挂在 router 上**（`routes_extraction_config.py:15-16`）⇒ 直调**绕过**它。
3. **`crawl_run` 的审计需要一个 `Request`** ⇒ 直调**丢掉这条审计**。

### 5.4 ⛔ 明确禁止的第四条路（D10）

把闸门栈抽成共享函数放进 `utils/`（白名单内）⇒ `agent/` 一次合法 import 就触达了写操作。
**红灯会变绿，守的东西没了。** 这条路比改红线更坏，因为它**给的是假保证**。

### 5.5 回环的技术形状（实测约束）

- `httpx` **已在第三依赖白名单里**（`tests/test_agent_tools.py:481-483`）⇒ 零新依赖、零边界改动。
- 目标地址：`http://127.0.0.1:{settings.port}`（**不是** `localhost` —— 少一次 DNS）。
- **必须走流式读**（`docs/archive/mcp-server-design.md` 的 E20：httpx 的读超时是**每次读**）
  ⇒ 非流式端点在小负载下没事，但 `sources_list` 这类可能大，**沿用 MCP 侧那条 `LOOPBACK_STREAM_READ_TIMEOUT` 教训**。
- 回环请求**不对外暴露**为 MCP 工具，也不进 `tools/list`。

#### 🆕 实现补记：**两层的超时必须同向**（设计稿没写，实现时才发现的坑）

回环工具的超时是**两层**的，而两者的相对大小是**契约**：

| 层 | 在哪 | 值 |
|---|---|---|
| 外层 | `loop.py::_tool_timeout` → `asyncio.wait_for` | `settings.agent_tool_loopback_outer_timeout` = **40s** |
| 内层 | `loopback.py::fetch_json` 的 httpx 读超时 | `settings.agent_tool_loopback_timeout` = **30s** |

🔴 **外层必须严格大于内层**。反过来时症状是**静默的**：内层到期给的是准话
（「平台内部接口调用失败（网络或超时）」），外层先到期则 `wait_for` 把它换成一个笼统的
「工具超时」—— **更准的那句话永远没有机会出现**，排障方向被引到"模型太慢"上去。

用的是**两个**设置（而不是一个常量加偏移）：这个仓的配置面本就在 `config.py`，
而两个值**都要能单独调**（第三方网关慢的时候调内层、模型整体慢的时候调外层）。
`tests/test_agent_loopback.py::test_outer_timeout_strictly_exceeds_the_inner_one`
逐工具核**实际生效的**超时（走 `_tool_timeout`，不是核配置值）。

⚠️ 设计稿 §5.5 那条「必须走流式读」**本批没有采纳**：`sources_list` 的返回里
只留了名字/状态/入口数（`tools.py::_source_line` 只取必要字段），几十条也不到 1KB；
而当次调用是**独立的一次 httpx 请求**（不是 MCP 那种复用长连接）。
若哪天它要回大对象，这里要回来重新评估 —— **判据是响应体量，不是"照抄 MCP"**。

---

## §6 🔴 回环的身份（全案最危险的一块，**待拍板**）

### 6.1 为什么必须签

阶段 2 让任务**脱离请求**存活（暂停 / 恢复 / 多副本），所以「转发提问者的 Bearer」只在
`POST /agent/run` 的第一段可用，**恢复路径上没有任何入站令牌**。
一个机制不能只在一条路径上成立 ⇒ **只能签**。

### 6.2 签什么（**不是提权**）

```python
# 形状示意，不是最终代码
claims = {"sub": row["username"],          # ← 从 agent_tasks 行读，⛔ 绝不从工具入参读
          "tenant_id": row["tenant_id"],   # ← 同上
          "role": <该用户当时的角色>,        # ← 与提问时完全相同，不升不降
          "exp": now + 60}                 # ← ≤ 60s
token = jwt.encode(claims, settings.jwt_secret, algorithm=ALGORITHM)   # auth/jwt_handler.py:43 同一原语
```

- **权限与提问者当时完全相同** —— 它延续的是**用户自己的权限**，不产生新的可及范围。
- 🔴 **只从 task 行读身份**，与 `mcp/client.py:55-75`「`caller_token` 只读 `headers`、绝不读工具入参」
  **同一纪律**。这条必须有独立用例（§12.6③）。
- 令牌**不落库、不写日志、不出现在任何返回值里**，用完即弃（局部变量）。

### 6.3 必须有的用例（先红后绿）—— ✅ 全部落地于 `tests/test_agent_loopback.py`

| # | 用例 | 变异验证的落点 |
|---|---|---|
| ① | `test_minted_token_is_rejected_by_a_super_admin_endpoint` | `admin/routes.py::_require_super_admin` 的角色判断去掉 ⇒ 红 |
| ② | `test_expired_internal_token_becomes_a_sentence_not_an_exception` | `loopback._explain` 的 401 分支去掉 ⇒ 红 |
| ③ | `test_forged_identity_arguments_never_reach_the_wire` | handler 把 `args` 透传成 `params=` ⇒ 红 |

三处**实现时偏离设计稿**的地方（都是"照着写就不成立"）：

- **①的端点换成 `GET /api/v1/admin/mcp-ext`**（设计稿举例是 `PUT /api/v1/admin/tenants/{id}`）：
  只在 `GET` 上测**不改任何状态** —— 打 `PUT` 会把一个"我期待 403"的用例变成
  "万一没 403 就真的改了租户"的用例（一条安全用例不该有副作用）。
- **②是"两半接起来"测的**：上半用 `TestClient` 拿**真端点**给的 401 响应体，
  下半把那个**真的**响应体喂给 `fetch_json` 看它翻成什么。任何一半单独测都测不到
  「失败被转成一句话」这个属性（假传输自己不会拒绝令牌）。
  🔴 顺带钉住措辞**不是** MCP 侧那句「API 密钥无效，去用户中心检查」——
  照抄它会把用户引向一把**根本不存在**的密钥。
- **③额外加了一条结构断言**：`fetch_json` 的签名里**没有任何**身份/凭据参数
  （`{ctx, method, path, tool, params, json_body}`），与 `caller_token`「签名里只有 ctx」同形。
  行为断言（伪造入参不改声明）会被"某天有人加了一个 `identity=` 可选参数"绕过，
  结构断言不会。

**配对断言**（否则上面三条都是空用例）：同一枚令牌在 `GET /api/v1/crawl/quota` 上
**200** —— 证明 403 来自**角色闸门**，不是令牌签坏了。另外"用户不属于该空间 ⇒ 拒签"
那条要求措辞是「身份已失效」而**不是**「无权访问」：两者对应的动作完全相反。

### 6.2 补记：实现把 `role` / `tv` 做成了**查库现取**

设计稿写的是「`role` = 该用户当时的角色，与提问时完全相同」。实现
（`auth/jwt_handler.py::create_task_token`）改成**每次签之前查一次库**，于是
「用户被降权 / 改密码后，后续每一次回环调用立刻反映」—— 这是**更小**的权限，方向保守。
代价：每次回环多一次 `UserStore().get()`（在回环这条本就要打一次 HTTP 的路径上可忽略）。
🔴 同处还核了**空间成员资格**（主空间或 `tenant_ids` 任一，与 SSO 门户同一判据）——
任务行里的 `tenant_id` 万一过时（用户被移出该空间），签出来的就是一枚指向他并不属于的
空间的令牌，而症状只是"工具全不可用"。

### 6.4 本设计**没有**消除的（如实）

- 进程里从此有一个**能签发任意身份**的东西。缓解是靠**单点**（只在一个 helper 里签发）+ 纪律，
  **不是靠结构**。若哪天有人从别处调它并传入自己的 `username`，就等于越权 —— 用例只能覆盖已知形状。
- `settings.jwt_secret` 的**泄漏面扩大**：以前泄漏 = 能伪造用户；现在泄漏 = 同前 + 多一处使用点。
- **如果用户不批这条**，退路是：P0 里**砍掉全部回环工具**（只剩 §4.1/4.2/4.6 的模块半段），
  或回到 R1（改红线 + 接受 §5.3 的三项复刻风险）。**两条退路都比 R2 差**，但都不需要这个原语。

---

## §7 逐项启停面（用户的核心诉求）

### 7.1 为什么必须是「停用表」（缺键 = 全开）

**有实证，不是风格问题。** ⑥ 的能力包闸门 v0.116.0 用的是**白名单 + 缺键 = 关**，结果是
上线后**每个已开通外部工具的空间能力包数都是 0**（`19f5ffd` / `v0.116.1` 才翻回来）。
原因：库里**零行**有那个键 ⇒ 归一函数返回空集 ⇒ `not in` 恒真 ⇒ 一个工具都挂不上。

而它的表现（不挂 + 空列表）与「没开通」「发现失败」**完全同形**，界面上分不出来。

⇒ 内置工具若用「缺键 = 关」，就是**把同一个悬崖再挖一遍**，而且这次坑的是 `sql_query`：
**整个模块退化成普通聊天**，且没有任何红灯。

### 7.2 存储位：`mcp_ext` 列加第三个子键 `disabled_tools`（零迁移）

| 子键 | 归一 | 缺键 | 语义 | 谁读它 |
|---|---|---|---|---|
| `enabled` | `mcp_ext_on` | **关** | **授权**：允不允许把数据发给平台外第三方 | `loader.py:517`（装配第一道门） |
| `disabled_skills` | `skills_off` | **全开** | **运营裁剪**：外部能力包 | `loader.py:536/565` |
| 🆕 `disabled_tools` | `tools_off` | **全开** | **运营裁剪**：**内置**工具（裸名） | 🆕 `agent/tools.py::build_tools` |

🔴🔴 **内置工具的读函数绝不碰 `enabled`。** 这两件事毫无关系：
一个是「不把数据发给第三方」，一个是「本空间想不想要平台自带的能力」。
若图省事让 `build_tools` 顺带看 `mcp_ext_enabled()`，则**所有没开通外部工具的空间会连 `sql_query` 一起丢**。

技术上是零迁移的（实测）：`api/schemas.py:550/567` 的 `mcp_ext` 是**无类型 `dict`**，
多一个子键不触发任何 schema 校验；读侧 `tenant_mcp_ext._cached()` 本来就是**一次查库出多元组**。

### 7.3 🔴 成本**几乎全在写侧**（照 ⑥ 的六处清单）

读侧 3 行，写侧六处，**漏任何一处都是静默失效**：

| # | 位置 | 漏了的症状 |
|---|---|---|
| 1 | `tenant_mcp_ext.py`：`tools_off` + `_cached()` 加一元 + `_FAIL_CLOSED` 变三元 | 读不到 |
| 2 | `admin/tenant_routes.py:167` 未知键白名单加 `disabled_tools` | 🔴 **老门户页一提交就 400** |
| 3 | `admin/tenant_routes.py:42-51 _mcp_ext_out` 回显加键 | 🔴 **前端保存一次把停用记录全丢掉**（`:43` 的原话） |
| 4 | `admin/tenant_routes.py:174-187`「只在客户端带了才下发」（整块替换） | 同上，且「删掉一项 = 恢复启用」失效 |
| 5 | `admin/tenant_routes.py:209-224` `invalidate_mcp_ext` + `audit(...)` | 45s 内不生效；**审计漏记** |
| 6 | `api/schemas.py:552-567` `TenantOut` **list/create/update 三处手写** | 查看态画错 |

🔴 **合并是「顶层按键」的**（`utils/tenant_store.py:195-207`）：传了 `disabled_tools` 就是**整块替换**，
而「从数组里删掉一项」正是**取消停用的唯一手段** ⇒ **绝不嵌套合并**。

### 7.4 45s TTL 的 fail-open 窗口（如实写）

`tenant_mcp_ext._TTL = 45.0`，读侧是进程内缓存。⇒ **「本空间停用 `sql_query`」最长有 45 秒滞后期，
且方向是 fail-open**（停用不生效，而不是误停用）。⑥ 那次翻转已经接受了同一件事并把它记为
「唯一一处陈旧副本从保守变宽松的地方」（`docs/archive/agent-cockpit-stage2-risks.md:41`）。
**本稿不假装这次没有代价**，只声明它**不是安全边界**：真正的数据隔离在执行层，不在这个开关。

### 7.5 门户 UI

- **编辑态**：现有「能力包（默认全部启用；点一下 = 停用）」那块**下面再加一组**
  「内置工具（默认全部启用；点一下 = 停用）」，chip 形状沿用（淡色 + 删除线 = 停用）。
- **查看态**：把「外部工具 · 已停用 N 个能力包 ┅ 能力包全开」扩成也报内置工具的停用数。
- 列头 `user.html:1600` 现为「已开通能力 / 已停用能力包」⇒ 改成「已开通能力 / 已停用工具与能力包」。
- 🔴 前端 `spEditForm.mcp_ext` 的**三个子键必须恒在**（哪怕是空数组），
  `spToggleExt` / `startEditSpace` 的**两层浅拷贝**都要带上第三个（`user.html:1999-2003` / `:3238-3250` / `:3264-3268`）。

### 7.6 与「模块闸门」的关系（**两件事都要**）

```
装不装这个工具 = feats["crawl"]  ∧  name ∉ disabled_tools
                 （模块闸门，缺键=开）  （空间裁剪，缺键=全开）
```

`tools.py:358-359` 的 TODO 就是前半句。**两者都 fail-open，但理由不同**，注释里要写清。

---

## §8 模型可见性：新工具怎么「真的被用起来」

### 8.1 机制已存在，只要放宽 filter

`loop.py:296-313 _tool_catalog(specs)` 已经在**运行时**拼「本轮额外可用的工具」清单，然后拼进**同一条 System message**。
它的 docstring 把为什么这么做写死了：

> `_AGENT_SYS` 是可编辑、惰性种子化的提示词（`api/deps.py::get_aux_prompt`），存量部署的库里
> 已经有那段旧文本，而它**逐条硬编码了三个内置工具的用法**。⇒ 管理员一改提示词，
> 外部工具就在模型的"世界观"里彻底不存在了 —— 哪怕 schema 已经发过去了。
> …**不改种子文本**：种子文本是客户的资产，我们不去动它。

**同样的道理对新内置工具**：`_AGENT_SYS:72-74` 只硬编码了三个 ⇒ 新工具不加进目录 = 模型基本不会用。

改动 = 把 filter 从「前缀」放宽成「前缀 ∪ 新内置名单」（名单 = **不在 `_AGENT_SYS` 里**的那些内置工具名）：

```python
# loop.py:306-309 现状
ext = [s for s in specs if s.name.startswith(_EXTERNAL_PREFIX)]
# 改为
_ cataloged = [s for s in specs if s.name.startswith(_EXTERNAL_PREFIX) or s.name in _CATALOG_BUILTINS]
```

### 8.2 🔴 代价：承重墙 #3 的哨兵必须重写，且降级

`tests/test_agent_mcp_catalog.py` 有一条哨兵钉死「**没有外部工具时不拼任何字符** ⇒ 请求体与加这个功能之前**逐字节一致**」。

在 D6（默认开）下，这条**对存量空间不再成立**（它们会多出内置工具清单）⇒ 哨兵必须改成
「**停用掉全部新内置工具且无外部工具时，逐字节一致**」——**它仍然是回归护栏，但保证变弱了**。
这是「默认开」的**真实代价**，记在这里而不是留在评审时被发现。

另外：`_AGENT_SYS` 第 2 条要求「拿到足够证据就**停止调工具**」，
工具变多会**加剧过度调用**倾向（§10.4，无自动化判据）。

---

## §9 必改点（照惯例逐处列全）

### 9.1 每个新工具的四处 + 两处「不报错的」

| # | 位置 | 说明 |
|---|---|---|
| 1 | `agent/tools.py` | `async def _xxx(args, ctx) -> str`（**永不抛**，失败返回一句中文） |
| 2 | `agent/tools.py` | `ToolSpec(...)` 常量 |
| 3 | `agent/tools.py:331-333` | `TOOL_REGISTRY` 加进去（**`build_tools` 不读它，测试读**） |
| 4 | `agent/tools.py:357-360` | 装配列表（**带模块闸门**） |
| 5 | 🔴 `loop.py:227-238 _tool_timeout` | **不加就静默落进 KB 超时档（30s）** —— D9 要把名单搬来 `tools.py` 并加「漏一个就红」的用例 |
| 6 | 🔴 `loop.py:69-87 _AGENT_SYS` | ⛔ **不改文本**，但 `_tool_catalog` 的 filter 要放宽（§8.1） |

⚠️ **勘误（2026-09-28）**：上表的**行号**是 v0.117 当时的，此后 `tools.py` 长了两千余行
⇒ 照抄会指到无关代码上。**按符号找，别按行号找**（本条与 §9.2 同在）：

| 表里的旧行号 | 现在 |
|---|---|
| `tools.py:331-333`（`TOOL_REGISTRY`） | `tools.py:2221` |
| `tools.py:357-360`（装配列表） | `tools.py:2510`（`build_tools`） |
| `loop.py:227-238`（`_tool_timeout`） | `loop.py:330` |
| `loop.py:69-87`（`_AGENT_SYS`） | `loop.py:79` |
| §9.2 `tools.py:386-459`（`empty_toolset_reason`） | `tools.py:2657` |

✅ 本批（13 → 17）**又核了一遍这四处**：`TOOL_REGISTRY` / `build_tools` / `TOOL_TIMEOUT_SETTING` /
`_AGENT_SYS` 都**照旧是必改点**（`_AGENT_SYS` 仍然一字未动），§9.1 这份清单本身没过期，
**只是行号会漂**。

### 9.2 其他生产代码

- `agent/tools.py:386-459 empty_toolset_reason`：新增分支（🔴 **出口顺序是契约**，`tools.py:405-408`）。
- `agent/tools.py:8-11` 模块 docstring 的对照表。
- `agent/registry.py`：本次**只填** `needs_approval` / `untrusted_output` / `replayable`，**不加新字段**。
  · `schema_*`/`sources_list`/`crawl_*`/`extraction_*` 的返回 = 平台自己的数据 ⇒ `untrusted_output=False`
    （与 `kb_search` 自己包 `<untrusted_document>` 同理，**包一次就够**）。
  · `replayable`：只读 ⇒ `True`；`schema_reindex` ⇒ `True`（幂等）；`crawl_run` ⇒ 🔴 **`False`**（非幂等）。
- 新 helper 模块（回环 + 令牌）：放 `agent/` 内（`agent/` 自己的白名单只约束 import 目标，不约束新文件）。

### 9.3 前端

- `frontend-agent/src/views/ChatView.vue:202-207` `TOOL_LABELS` 补新名字（缺键会**回落成裸名**）。
- 🔴 改完必须**重新构建并点名提交** `src/octoever/static/agent-dist/`（**CI 硬闸**）。
- `ToolsView.vue` / `stores/app.js` / `routes_agent.py:164-191` **数据驱动，不用改**。

#### 🆕 实现补记：门户那组 chip 的**清单从哪来**（§7.5 只说"chip 形状沿用"，没说来源）

§7.5 定了形状，但没定**平台内置工具名清单**的出处。手写在 `static/user.html` 里的
失效形态是**静默的**：平台加一个内置工具 ⇒ 门户上**没有它的 chip** ⇒ 空间管理员
**无从停用**它，而他不会知道自己少了什么。⇒ 走 **`GET /api/v1/admin/mcp-ext`
顶层新增 `builtin_tools`**（`[{name, description}]`，由 `agent/tools.py::builtin_tool_catalog`
**从 `TOOL_REGISTRY` 推导**）：

- **零新端点**：门户⑥起就在读这个端点（fail-soft）。命名不精确（"mcp-ext" 实际已是
  「平台级工具面配置读口」）是已知代价。
- **只出不进**：`save_config` 只写自己的白名单 ⇒ GET→PUT 回环安全（有用例钉死）。
- **不过模块闸门**：停用表是运营裁剪，超管应能在模块开通**之前**先把工具停掉（§7.6）。
- 🔴 **chip 上写裸工具名**（`schema_describe`），不是中文标签：这一屏是配置面，
  工具名要与日志 / `agent_turns.steps` / 错误文案对得上；中文标签是**纯装饰**且
  只活在 SPA 侧（缺键回落裸名），再抄一份就是第三个副本。说明走 `title`（= 后端的 `description`）。
- 🔴 **判据与 `build_tools` 共用 `space_toggleable()`**：两边各写一份 `spec.readonly`
  的失效形态是"门户上有个**点了没用的** chip"。
- 🔴 **门户那组 chip 必须在 `v-if="spEditForm.mcp_ext.enabled"` 之外**：内置工具与
  外部工具总开关**毫无关系**，放进去的话没开通外部工具的空间（= 绝大多数）
  **永远改不了内置工具**，且这一组根本不出现、没有任何报错。
- 🔴 **查看态的内置工具停用数也无条件渲染**（不挂在 `spExtOn` 上）：理由同上 ——
  挂上去会让"被裁过工具"这件事在绝大多数行上整片消失。

### 9.4 会被打破的用例（**15 处**硬编码「三个内置工具」——v0.117 建的那份清单）

> ⚠️ **15 是 v0.117 的清单，本批没有重数成别的数字。**
> 现查（2026-09-28）：真正**手抄了完整内置名单**的地方只有 **3 处** ——
> `tests/test_agent_tools.py:73`（推导源）· `tests/test_agent_api.py:121`（纯镜像）·
> `tests/test_mcp_ext_degrade.py:39`（不变式的右边）。其余是**计数断言**或**遍历注册表**
> （自动跟上）。⇒ **别把 15 当成"待清零的债"**，它是一次性验收清单；本批实际红的逐处见补记 2。
> ⛔ **别再往这个标题里塞新数字**（补记 1 已经因为"把两处写成一个名字"出过一次勘误）。

`test_agent_tools.py:56/196/198-199/224` · `test_agent_api.py:99/100/101/130` ·
`test_agent_control.py:484-487` · `test_mcp_ext_degrade.py:65/75/154` ·
`test_mcp_ext_timeout.py:58-69` · `test_agent_mcp_catalog.py:166-172`

⇒ **这些是「加工具」的验收清单本身**，不是要绕开的障碍。改它们时必须逐条判断：
是「数量变了」还是「语义变了」。

#### 🆕 实现补记：这 15 处实际落在哪、各自是哪一种

落地时真正变红的只有 **14 条**（清单里 `test_mcp_ext_timeout.py` / `test_agent_mcp_catalog.py`
两处**没有**变红 —— 它们的形式本来就是"遍历注册表"，加工具自动跟上）。

| 判定 | 处 | 改法 |
|---|---|---|
| **数量变了**（10 条） | `test_agent_tools.py` 的 6 条 + `test_agent_api.py::test_tools_endpoint_lists_available` + `test_mcp_ext_degrade.py` 的 3 条 | 扩成**九个名字**。⚠️ **不是都改成了"推导"** —— 见下方勘误 ② |
| 🔴 **语义变了**（4 条） | `test_agent_tools.py::test_tools_follow_enabled_modules` · `test_agent_api.py::test_tools_endpoint_says_why_when_empty` · `test_agent_tools.py` 的两条停用表用例 · `test_agent_control.py::test_builtin_tools_are_replayable` | 见下 |

**语义变了的那四条，一句话概括**：

1. 🔴 **「`nl2sql` 关 ⇒ 工具集为空」不再成立。** 工具现在**按能力归属各自的模块**
   （`build_tools` 的装配表 = `tools.py:1033-1039` **三条并排的 `if feats.get(...)` 分支**），
   关掉一个模块**不再动别的模块的工具**。
   ⇒ 那条用例重写成**逐模块参数化**：每个模块关掉时，断言"它的工具一个都不在，
   **且只有它们不在**"。⚠️ 顺手把 `empty_toolset_reason` 的空工具集构造也改成
   **三个模块全关** —— 只关 `nl2sql` 时工具集非空，用例会**空转成绿**
   （这正是"数量/语义"这条纪律要拦的东西）。
2. **「把全部内置工具停用」那一支的判据是 `set(TOOL_REGISTRY) <= off`** ——
   注册表变长后，测试里那份 `set(NL2SQL_BUILTINS)` 只停了六分之一，
   那一支**根本不成立** ⇒ 用例静默变空。改成注册表全集。
3. **回环档三个工具与外部工具毫无关系** ⇒ `test_mcp_ext_degrade.py` 那条不变式
   （「外部工具怎么坏都不连累内置工具」）对它们**照样成立**，直接进 `_BUILTIN`。
4. **`test_agent_control.py::test_builtin_tools_are_replayable` 里的手抄名单删掉了**：
   注册表的**成员**已由 `test_agent_tools.py::test_registry_has_no_write_tools` 精确钉死，
   而那条用例守的是**对每个成员都成立的不变式**（新加工具而漏标 `replayable`，
   循环自己就红）⇒ 第二份手抄名单是纯维护噪音（两份迟早分叉）。
   留一句非空断言，否则注册表被清空时循环会空转成绿。

⚠️ 顺带别误改同名噪音：`tests/test_api.py:701`（pipeline 的 folder→kb，与工具无关）、
`src/octoever/api/routes_kb.py:145`（HTTP 端点函数名）、
`tests/test_mcp_*.py` 里的 `octoever_kb_*`（**MCP 服务端的另一套工具**）。

#### 🆕 补记 2（2026-09-28）— 13 → 17 这一次**实际红在哪**，以及一条**存量红**

🔴 **先修了一处与本批无关、但今天就在红的**：`tests/test_mcp_ext_degrade.py` 的 `_BUILTIN`
（手抄名单）**少了 `crawl_run_snapshot`** —— v0.135.0（`75e7329`）加的，那次没同步，
而该文件三条 `assert names == _BUILTIN` 是**严格相等** ⇒ **现查确证 3 failed / 9 passed**。
补进 `crawl_run` 之后（**按 `build_tools` 的顺序，⛔ 不是字典序**）转 12 passed。
与批 ① 的 §0 同一形状：**上一批留下的、没人发现的静默红**。

| 判定 | 处 | 结果 |
|---|---|---|
| **数量变了** | `test_mcp_ext_degrade.py::_BUILTIN`（3 条严格相等共用）· `test_agent_api.py` 逐字名单 + `count` · `test_agent_config_api.py` 的 `12/11/13 → 16/15/17` · `test_agent_tools.py::MODULE_BUILTINS` | 逐条扩名 |
| 🔴 **语义变了** | `test_agent_api.py::test_tools_endpoint_says_why_when_empty` | 见下 |
| ✅ **形式本就自动** | `test_agent_loopback.py` 的源码扫描那半 · `test_agent_mcp_catalog.py` · `test_mcp_ext_admin_api.py` · `test_mcp_ext_timeout.py` | 无需改（**下界手抄集合补了 4 个**，理由见下） |

**语义变了的那一条**：`notifications_list` 归**新的第 4 桶 `agent`**（≡ `build_tools` 的
`if feats.get("agent", True)`）⇒ 在 `{"agent": True, …}` 的默认装配下**工具集不再可能为空**，
那条「空工具集 ⇒ `note` 必须说明原因」的用例**静默空转**。
⇒ 改用**停用工具**（`disabled_tools=["notifications_list"]`）构造空集，**源码一字未动**
（`loop.py` 的 `empty_toolset_reason` / `routes_agent.py` 都没碰）。

⚠️ **`test_mcp_ext_degrade.py::_BUILTIN` 与 `test_agent_api.py` 的逐字名单这次都照旧手抄**，
**不是"该改成推导却忘了"** —— 性质不同，见下方勘误表（一个是不变式的右边、一个是纯镜像）。
本批**新增**的手抄点是 `test_agent_loopback.py` 那条**下界**集合（它是 `>=`，**本不会红**，
但文件自己的 docstring 就是「新回环工具要补进来」⇒ 照办）。

#### 🔴 勘误（2026-09-24 复核，本节此前两处不实）

**① `MODULE_BUILTINS` 不在 `src/` 里。** 它在 `tests/test_agent_tools.py:72` —— 是**测试侧**的
镜像常量。`src/` 那边的装配表是 `tools.py:1033-1039` 的**三条并排 `if feats.get(...)` 分支**
（每条 `specs += [...]`），**没有**一个叫 `MODULE_BUILTINS` 的常量可指。
⇒ 本文件里四处引用（§4.7.1 的 P1 清单、§9.4 补记 1、§14 表）此前把两个位置写成了一个名字；
**加工具时两处都要动**，§4.7.1 那条清单的序号「1」实际含两个落点。

**② §9.4 补记那张表说的「改成按模块推导」只在一处成立。** 实际状态：

| 文件 | 现状 | 该不该改成推导 |
|---|---|---|
| `tests/test_agent_tools.py` | ✅ **已推导** —— `MODULE_BUILTINS:72` 是唯一手写源，`ALL_BUILTINS:83` 由它展开 | 保持（这正是"只改这里"的落点） |
| `tests/test_agent_api.py:104-109` | ❌ **仍是手抄九个名字**（`== ["sql_query", …]` 的逐字断言） | ⚠️ **可选**。它是**纯镜像**、不含独立判据 ⇒ 改不改都行；但既然要动就得连 `count == 9` 一起改 |
| `tests/test_mcp_ext_degrade.py:39-42` | ❌ **仍是手抄**（`_BUILTIN`） | 🔴 **绝不能改** —— 它是**不变式的右边**（「外部工具怎么坏，左边必须恒等于它」）。改成从注册表推导 = **变成恒真式**，判据当场失效 |

⇒ 补记里那句「把"六个名字"的常量扩成按模块推导的全集」**只对第一行成立**，
写成了一般性结论。三处的**性质不同**（一个推导源 / 一个纯镜像 / 一条不变式右边），
后两处**不是"还没改完"**，是**按各自的性质本就该长这样** —— 别照那句话去批量"收尾"。

---

## §10 本设计**没有**消除的风险（如实写进评审）

1. **回环的自我依赖**：后台任务调自己的 REST。单副本 + 线程池被打满时（`sql_query` 走
   `run_in_executor`，`db/executor.py:375`）存在**自我阻塞**的理论路径。缓解 = 回环工具**不复用**
   `sql_query` 的超时档（§9.1 #5）。**没有实测这条路**。
2. **45s TTL 的 fail-open 窗口**（§7.4）。
3. **`crawl_run` 的三条代价**（§4.7）—— 配额、非幂等、审计。P2 之前不碰。
4. 🔴 **工具变多之后模型选不准**：没有任何自动化判据。可能的形态是「该查库时去列采集源」。
   只能靠人工冒烟（§12.4）发现。**这是本稿唯一没有工程护栏的代价。**
5. **两个结构性不可用的工具**（D2）需要**另补列表工具**才谈得上。
6. **熔断 / 缓存 / TTL 在多副本下各说各话**（阶段 2 已登记，本稿不新增也不掩盖）。
7. **不承诺**「回环与直调两组的返回形状一致」—— 一组是内部函数的返回值，一组是 REST 的 JSON。
   格式差异由每个 handler 自己格式化，**这是两处**（不是一处）。

---

## §11 施工顺序（每步可回退）—— ✅ 0–6 全部落地，7 即本节

| # | 动作 | 之后 pytest | 状态 |
|---|---|---|---|
| 0 | 基线：`test_agent_*` / `test_mcp_ext_*` / `test_module_routes_coverage` | 全绿 | ✅ |
| 1 | 停用表读侧（`tools_off` + 缓存加一元）+ 单测 | 全绿 + 新用例（**此时无人读它**） | ✅ |
| 2 | 门户写侧六处 + `TenantOut` 三处 + 前端 chip | 全绿 + 新用例 | ✅ |
| 3 | **直调档**：`schema_describe` / `schema_preview` / `describe_capabilities`（模块半段） | 15 处硬编码用例逐条改 | ✅（实际红 14 条，见 §9.4 补记） |
| 4 | `_tool_catalog` filter 放宽 + 哨兵重写（§8.2） | 全绿 | ✅（`_CATALOG_BUILTINS` **由注册表推导**，新工具自动进目录） |
| 5 | 回环 helper + **窄令牌**（§6，**需用户先批**） | 🔴 三条安全用例先红后绿 | ✅（用户已批） |
| 6 | **回环档**：`sources_list` / `crawl_quota` / `extraction_configs_list` | 全绿 | ✅ |
| 7 | 设计文档收口 + `docs/` 同步 | — | ✅（本节 + §14） |

**P1 / P2 另立批次** ⇒ 🔴 **那个批次已经立了**：
**[`docs/archive/agent-write-tools-design.md`](agent-write-tools-design.md)**（写工具 + 闸门放宽）。

- **P1 `schema_reindex`**：✅ **已施工**（2026-09-25），施工记录见该文件 **§14**。
  实际改了 **5 处**既有断言（不是设计稿里数的 3 条），改动清单在 §14.2。
  ⚠️ 该批**必须重启 :8000 才生效**（有 `.py` 改动，无 `--reload`）。
- **P2 `crawl_run`**：✅ **已施工**（2026-09-25）。
  用户 2026-09-25 拍板「**那么就按照你的建议来改一版呗**」⇒ 五条全采纳（4 除外），
  并**另立设计稿** [`docs/archive/agent-crawl-run-tool-design.md`](agent-crawl-run-tool-design.md)
  （本文件 §12 第 4 条那个「待拍板」的答案**展开在那边**，⛔ 不在本文件补写）。
  施工记录见该文件 **§14**：15/15 后端变异 + 5/5 前端变异、
  **6 处既有断言按新语义重写**（其中一个夹具里的 `crawl_run` 原本是个**假名字**，见 §14.3）、
  以及 `replayable` 定为**读时解析不落库**（§14.2，理由是不能塞进 `args`：`add_decision` 会
  `str(v)` 把 `False` 变成真值串 `"False"`）。
  ⚠️ 原文那句「P1 需阶段 2 已部署」在**今天的代码上已经不成立**：
  阶段 2 的迁移 `bb22cc33dd44` **至今没跑过** ⇒ HITL 的待决表不存在，
  `loop.py:1082` 的 `controllable` 拿不到任务行 ⇒ **批准路径整条是死的**。
  P1/P2 的**施工与验证都不依赖它**（用例纯内存断言）所以没卡住，但**人工冒烟一定卡** ⇒
  部署时先跑 `alembic upgrade head`（**哈希现查**），否则 `crawl_run` 会卡在 `waiting_human`
  **且没有任何出口**。

✅ **本批改动已提交**（`0de35d2` / **v0.117.0**）：`frontend-agent/` 源码与 **dist 产物**同批入库
（CI 硬闸要求点名提交 `src/octoever/static/agent-dist/`）。
⚠️ 部署时该提交**带迁移**（`bb22cc33dd44`，来自阶段 2、**不是本批**）⇒ `alembic upgrade head`（**哈希现查**）；
`agent/tools.py` 等 `.py` 改动**需重启 :8000**（无 `--reload`，**绝不自己杀进程**）。

---

## §14 本批落地清单（文件 → 改了什么）

| 文件 | 改动 |
|---|---|
| `agent/tools.py` | 装配表改**逐模块**（`tools.py:1033-1039` **三条并排的 `if feats.get(...)` 分支**，见下方勘误）· `space_toggleable` / `builtin_tool_catalog` · 三个回环工具 + 三个 handler + `_source_line` / `_pack_line` / `_installed_packs` · `TOOL_TIMEOUT_SETTING` 三处 · `empty_toolset_reason` 新增全停用那一支 |
| `agent/loopback.py` | **新文件**（本批唯一的原语）：`fetch_json` / `_mint` / `_explain` / `rows_of` |
| `auth/jwt_handler.py` | `create_task_token` + `_INTERNAL_TOKEN_TTL_MAX = 300` |
| `config.py` | `agent_tool_loopback_outer_timeout`（**外层 > 内层**是契约，见 §5.5 补记） |
| `admin/mcp_ext_routes.py` | `GET` 多一个只读键 `builtin_tools`（门户 chip 的数据源） |
| `static/user.html` | 空间编辑面那组「内置工具」chip + 视图态计数 |
| `frontend-agent/src/views/ChatView.vue` | `TOOL_LABELS` 补三个新名字（**并重新构建 dist**） |
| `tests/test_agent_loopback.py` | **新文件**：§12.6 三条 + 四个出口的措辞契约 + `rows_of` + 超时顺序 |
| 既有用例 | 14 处按「数量变了 / 语义变了」逐条改（§9.4 补记） |

**变异验证**（本仓铁律）：本批新增的 30 条用例里，**12 条关键断言逐条做了变异**
（身份不再来自 `ctx` · `args` 透传成 `params` · 401 照抄 MCP 文案 · 不兜住签发失败 ·
外层超时压到内层以下 · 超管闸门失效 · `rows_of` 回落成 `[]` · 形状认不出时说成"0 条" ·
整份源 dict 进上下文 · 每日不限说成"配额 0" · 「没探到」说成「没装」·
**在别的模块里多签一次令牌**），**12/12 变红、还原后全绿**
（`/tmp` 备份 + 逐文件 `diff` 核对，未用 `git checkout`）。

🔴 **一处变异差点放过**：第一次给「签发面」那条用例做变异时我只加了
`from … import create_task_token as _extra` —— **用例仍绿**，因为我查的是 AST 里的
`Call` 节点，光 import 不调用不算签发点。改成真的调一次才红。
记在这里是因为它是本仓那条纪律的又一例：**变异只要没红，先怀疑变异本身**。

---

## §12 验证

`PYTHONPATH=src .venv/bin/python -m pytest <file> -q --no-cov`（**`--no-cov` 必须**）

### 12.1 先红后绿（本仓铁律：**没红的用例是空用例**）

### 12.2 停用表（最重要的一组）

1. 变异 `tools_off` 的判定从 `in` 改成 `not in` ⇒ **用例必须红**（⑥ 的「静默全关」原样复发）。
2. **缺键 = 全开**：三种形状 `{}` / `{"enabled": True}` / `{"disabled_tools": []}` 都断言 `sql_query` **在**。
3. 🔴 **`enabled` 缺键的空间，内置工具必须照常装配**（断言 `build_tools` 含 `sql_query`）——
   变异 = 读函数顺带看 `mcp_ext_enabled()` ⇒ 红。**这条就是 §7.2 那个致命耦合的判据。**
4. `disabled_tools` 里塞一个**不存在的工具名** ⇒ 不报错、不影响其他工具（前向兼容）。

### 12.3 装配

5. `feats["crawl"]=False` ⇒ `crawl_quota` 不在；但 `disabled_tools` **不动** `feats`（两个开关互不影响）。
6. `describe_capabilities` 的**失败 = 状态未知**（不是「未开通」）。

### 12.4 人工冒烟（用户重启 :8000 后）

① 对话里问「今天还能抓多少页」⇒ 模型调用 `crawl_quota` 并给出**带「上限为平台全局配置」口径**的答案；
② 空间设置里停用 `schema_preview` ⇒ 新对话里「可用能力」不含它，且模型**不再调用**（这条同时验 §8）；
③ 停用 `sql_query` ⇒ 工具集只剩其余工具 + `empty_toolset_reason` **不**误报「nl2sql 未开通」；
④ 连问三轮不同模块的问题，观察**有没有选错工具**（§10.4 的唯一判据）。

🆕 **回环档专属的两条**（这两条**只能**人工验，自动化测不到）：

⑤ 问「我这个空间有哪些采集源」⇒ 应列出**名字/状态/入口数**，而**不是**整份配置
（判据：回答里不出现 `cookies` / `proxy` / `output.conn` 这类字样）；
⑥ 问「按 XX 规则把材料里的字段抽出来」⇒ 模型应先调 `extraction_configs_list` 做澄清。
🔴 **顺手看一眼服务端日志**：回环失败时只会有一行 `[agent] 回环调用失败（工具 …, GET …）`，
模型侧看到的是那句中文。**日志里不该出现令牌**（`create_task_token` 不打 INFO 行）。

### 12.5 定向回归

`test_agent_*`（全部）· `test_mcp_ext_*`（全部）· `test_module_routes_coverage.py` ·
`test_mcp_import_boundary.py` · `test_cost_*`。
⚠️ **既有红（非本批）**：`test_model_pool.py` 与 `test_extraction_hardening` **同跑必红**。

### 12.6 三条安全用例（§6.3，**缺任何一条则本批次不得上线**）—— ✅ 见 §6.3 的落地表

① 签出的令牌打超管端点 ⇒ 403；② `exp` 到点 ⇒ 失败被转成给模型的一句话（不是 500）；
③ 入参塞 `tenant_id`/`username` ⇒ 声明不变。

**实现时额外加的四组**（都不在原清单里，但每一条都对应一个"漏了不报错"的形态）：

5. **超时同向**（§5.5 补记）：外层 > 内层，且逐工具核**实际生效的**超时（走 `_tool_timeout`）。
6. **`rows_of` 的三形状 + 「认不出必须是 `None`」**：`[]` 会被 handler 说成一个具体而错误的事实。
7. **三个 handler 的出口措辞**：形状认不出 ⇒ 说"读不到"（不是"0 条"）· 配额无上限 ⇒
   说"没有设置"（**不是"配额 0"**，那是把方向说反）· 「这次没探到」⇒ 说"状态未知"
   （**不是"尚未安装"**）。
8. **凭据不进上下文**：给一份带全套敏感字段的源，逐字断言那些值一个字都没出现
   （这条守的是 agent 侧那一半 —— 脱敏本身在真端点里）。

### 12.7 不做

⛔ 不跑全量 pytest · ⛔ 不跑像素级验证（用户既定默认）· ⛔ 不用符号链接叠加层做 HEAD 基线（用 `git worktree add`）。

---

## §13 待用户拍板（三条）—— ✅ 用户 2026-09-24 全部照建议批准

| # | 事项 | 我的建议 | 用户 | 不批的后果 |
|---|---|---|---|---|
| 1 | **是否引入内部窄令牌**（§6） | **引入**（P0 回环档的前提） | ✅ 引入 | 砍掉全部回环工具，只剩三个直调档；或回到 R1（改红线 + 三项复刻风险） |
| 2 | **新增工具默认开还是默认关**（D6） | **默认开** | ✅ 默认开 | 默认关 = 走近 ⑥ 那个悬崖的形状；但「默认开」要接受 §8.2 的哨兵降级 |
| 3 | **`crawl_run`（P2）要不要做** | **先不做**，等 HITL 上线后单独拍 | 🔁 **已重开并施工**（2026-09-25）：HITL 上线后用户重新拍板「做」⇒ 见 [`agent-crawl-run-tool-design.md`](agent-crawl-run-tool-design.md) | ~~少了「一句话触发采集」~~ 现已可做；代价改由「强制人工批准 + `replayable=False`」承担 |

⚠️ 拍板 1 的**持续义务**：`create_task_token` 的调用点**只有一处**
（`agent/loopback.py::_mint`）。§6.4 那条"进程里从此有一个能签发身份的东西"的缓解
**完全落在这条纪律上**，不靠结构 ⇒ 加调用点等于扩面，**需要重新拍一次**。

---

## 附：与既有文档的关系

- `docs/archive/agent-design.md` §Q2/Q3 —— **本稿不推翻，只补一条**：Q3 的「先补人工确认闸门」已由阶段 2 落地，
  但**写工具仍然按 §4.7 排序**，因为 `crawl_run` 的代价不止「没人确认」。
- `docs/archive/mcp-server-design.md` —— ① 面（13 个工具）**不动**；本稿不试图统一 ① 与 ②。
- `docs/archive/mcp-client-design.md` / `docs/archive/mcp-skill-design.md` —— ③ 面（外部工具）**不动**；
  本稿的「停用表」语义**照抄** ⑥（`19f5ffd`）而不重新发明。
- `docs/archive/agent-cockpit-stage2-design.md` —— 本稿 P1/P2 依赖它的 `needs_approval` 与 `replayable`。

---

## §15 后续扩容批次：Tier 0 + Tier 1（v0.137，2026-09-28）— 13 → 17 个内置

> ⚠️ **本节是本文件的后续批次记录，不改动上面任何历史结论**（D11 的绝对值已在
> 「D11 补记 2」里更正，§9.4 的清单见「补记 2」）。本批的**成本**结论在 D11 补记 2，
> **用例**结论在 §9.4 补记 2，本节只记**加了什么、为什么**。

### 15.1 加了四条，动机是「平台最贵的人工资产，模型一点都看不到」

`schema_describe` 只给字段名与类型，**给不出口径**；`sql_query` 不知道「立案数」怎么算。
三块人工资产（指标字典 / 问题库 / 语料）此前**一个工具都没覆盖**。

| 新工具 | 回环端点 | 桶 | 角色门 |
|---|---|---|---|
| `metrics_dictionary` | `GET /api/v1/semantic/dictionary` | `nl2sql` | 无门 |
| `questions_library` | `GET /api/v1/favorites/library` | `nl2sql` | 无门 |
| `corpus_examples_list` | `GET /api/v1/examples` | `nl2sql` | **60（analyst+）** |
| `notifications_list` | `GET /api/v1/notifications` | **`agent`（新建的第 4 桶）** | viewer+ |

＋ `kb_search` 补两个参数：`search_method`（`enum`，**非法值报错不回退**）与
`force_rerank`（🔴 **名字必须是 `force_rerank`** —— 真语义 `rerank or cfg.rerank_enabled`
**只能开不能关**，叫 `rerank` 就是假描述）。

🔴 **`build_tools` 的 `agent` 桶放最后** ⇒ 所有逐字名单的改动都变成
「**老前缀一字不动 + 尾部追加**」，评审可机械核对。

### 15.2 四条非显然的规矩（都写进了代码注释，这里给索引）

1. **截断教条**：**投影**（只砍字段、不丢行）**不自报**；**截断**（丢内容）**必须自报**。
   条数上限与字节上限**都要有且都要真咬合** —— 否则真上限是 `loop.py` 那个**静默尾截 12000**，
   模型看到的是一堆突然断掉的文档、**完全无法察觉**。
   ⛔ 自报的「下一步」**指向页面，绝不编 offset**（这三个接口都没有分页参数）。
2. **「读失败 ≠ 无数据」逐端点结论不同**，四个里两个要特判：
   `favorites/library` 与 `examples` 的零值**可信**；`semantic/dictionary` **模糊**
   （0 分不清「没发布」与「角色看不见」）；🔴 `notifications` **不可信**
   （`alerts/inbox.py` 的 `except Exception` ⇒ `{"items": [], "total": 0}` ⇒ **DB 故障与
   「没有通知」在 HTTP 200 上同形**）。
3. 🔴 **注入面**：`questions_library` / `corpus_examples_list` 的**行载荷**包
   `<untrusted_document>`（头/尾自报在块**外**）⇒ 故 `untrusted_output=False`（工具自己包了）。
   判据是「**名 vs 文**」：`sources_list` / `extraction_configs_list` / `kb_list` 回的是配置
   **标签**，这两个回的是**成篇散文**。
   ⚠️ 包的理由是「**用户写的**」，⛔ **不是**「任何 viewer 都能投毒」—— 计划稿里那句
   （`POST /favorites` 无权限门 ⇒ viewer 能喂散文）**过度**：它写的是**未发布**收藏，
   不在 `GET /favorites/library`（只回 `published=True`）的集合里。
4. **403 只在 `corpus_examples_list` 覆盖**：`loopback._explain` **不动**
   （差异本就该在工具那一层），其余三条都在 `NON_MODULE_ROUTES` ⇒ 那句「该空间未开通对应模块」
   对它们**全是假话**。覆盖句末半句给**替代路径**（改用「问题库」）—— 四个里唯一
   「还能做点什么」的失败。

### 15.3 验收

| 检查 | 结果 |
|---|---|
| 存量红（本批无关，先修） | `test_mcp_ext_degrade.py` 3 failed → 12 passed（§9.4 补记 2） |
| 新用例 | `tests/test_agent_asset_tools.py` 25 条 |
| 受影响判据 | 5 份 210 passed |
| 变异 | **13/13 全部命中各自点名的 red**，逐条还原 + 收尾逐字节复校 |
| 装配冒烟 | 17 个工具，序完全如设计 |
| 全量 pytest | —— |
| 端到端冒烟 | —— **唯一能证明"准确度没降"的检查，见 §10 第 4 条** |

⚠️ **本批含 `.py`** ⇒ 部署时**需重启 :8000**（无 `--reload`）。
⚠️ **债（未做）**：`tool-labels.js` 中文标签（会连带 dist 重建）· `loopback.py::_explain` ·
`mcp/server.py`（各含一处与 HTTP 路由的默认值不对称）· `_AGENT_SYS`（红线，⛔ 永不动）·
Tier 2（`kb_doc_list` / `schema_profile` / `crawl_run_detail` / `datasource_list`）·
Tier 3 写面 · 成本 / 告警 / 调度三个读面。
🔴 **`§10` 第 4 条（工具变多之后模型选不准，无自动化判据）是本批唯一的开放式风险** ——
本批加了 4 个语义相邻的只读工具（三个「列表」类），**端到端冒烟没做** ⇒ 这条风险
**本批没有降低，可能略有上升**。
