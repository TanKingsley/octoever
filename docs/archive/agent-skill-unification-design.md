# 技能（Skill）收敛设计稿 —— 一个实体 · 两种驱动模式 · zip 载体

> 2026-10-02。**本稿只产文档，⛔ 不动任何代码。**
> 起因：讨论社区两套 Skill 范式（MD-Zip / Py+MD）时发现，本仓的「方案」与「流程」
> **不是两个产品概念，是同一个技能层的两种驱动模式** —— 而当初把它们落成了两个实体。
> 定调：**真要上 zip 范式**，先把收敛讲清楚，再动代码。

---

## §0 一句话结论

1. 本仓今天的 **「方案」+「流程」= 一个 skill 实体的两种驱动模式**（`prompt` / `staged`），
   前端应收成**一块**（今天视觉上已并组，**数据面仍是两套**）。
2. 本仓的 A 层只有**半层**：名片（`description`）有，**按需展开（body）完全没有** ——
   这才是与 MD-Zip Skill 的真正形态差异，**不是文件格式**。
3. ⛔ **「方案」不能"直接改成" skill**：方案的三条不变式里，有两条与 zip 上传**方向相反**
   （§2.2）。正确路径是**新建实体 + 把方案注册表降级为内置来源**。

---

## §1 背景：两套范式 vs 本仓现状

### 1.1 社区两套（本次讨论的输入）

| | MD-Zip Skill（prompt 级） | Py+MD Skill（执行型） |
|---|---|---|
| 载体 | zip：`SKILL.md`（必需）+ `references/` / `scripts/` / `assets/` | `.md` + `.yaml` + `logic.py` |
| ⚠️ | `SKILL.md` 的位置：**包根**，或**整包只套一层文件夹**时就在那一层（`zipguard.strip_single_root`，2026-10-05） | — |
| `SKILL.md` | frontmatter = **名片**（id/name/description/trigger）；body = 目标/步骤/规则/输出格式/示例 | md 只讲"怎么调" |
| 执行主体 | **模型自己**按 body 走步骤、自己调 MCP | **后端 py** |
| 优势 | 复用极简（zip 导入，不改后端代码） | 稳定可控（校验/重试/权限） |
| 劣势 | 全靠模型自律，无后端层校验/重试/权限 | 要改后端代码、处理依赖 |

社区那句总结值得逐字记下：
**「Loop 编排负责控制什么时候加载这整套 prompt 到对话里」** —— 这句话描述的是
**L2 装载器**，而本仓的「流程」做的**正是这件事**，「方案」不做（§3.5/§3.6）。

### 1.2 本仓的实际映射（已核，2026-10-02）

| 层 | 本仓对应物 | 载体 | 谁读 |
|---|---|---|---|
| **B 引擎执行** | 内置：`agent/tools.py` 的 `TOOL_REGISTRY`（[tools.py:2222](../../src/octoever/agent/tools.py#L2222)）| 内置是 `.py`，**全挤在一个 registry 里**（⛔ 不是一 skill 一文件） | 只有引擎 |
| | 外部：远端 MCP 服务 | **不在本仓** | 只有引擎 |
| **A LLM 视角** | ① `ToolSpec.description` + `input_schema`（[registry.py:230](../../src/octoever/agent/registry.py#L230) `to_llm_tool`）② `_tool_catalog` 复述目录（[loop.py:476](../../src/octoever/agent/loop.py#L476)）③ 「方案」instruction ④ 「流程」逐步下发 | **没有 `.md`**；全是代码串 / DB 行 | 只有模型 |

**B 层不在本仓** —— 外部工具的执行甩给了 MCP 服务端，而外面还包着一整套**比 `logic.py` 重得多**的东西：
9 个阻断码、参数收窄（`guard.py:182-183`，**运行时改入参、⛔ 不改 schema** ⇒ 模型看到的 schema 是全的）、
出口脱敏、HITL、熔断。**新层不该重做它，应当引用它。**

### 1.3 渐进披露三级 —— 差的是第 2 级

| 级 | MD-Zip Skill | 本仓 |
|---|---|---|
| **L1 名片常驻** | frontmatter `description` | ✅ **有**：`ToolSpec.description` + `_tool_catalog` |
| **L2 按需展开 body** | 模型触发后才读 `SKILL.md` 正文 | ⛔ **完全没有** |
| **L3 按需读附件** | `references/` / `assets/` | ⛔ 没有（但路已通，§3.4） |

🔴 **"按需"两边含义不同**：

| | 触发者 | 时机 | 后果 |
|---|---|---|---|
| 本仓 | **管理员勾选** | **装配期** | 勾上之后**每轮无条件进 system** |
| MD-Zip Skill | **模型自己** | **运行期** | 只有名片常驻 |

⇒ 本仓注入的每一段文本（`description` / 方案 instruction / 流程 steps / `_tool_catalog`）
**都是无条件常驻**。这是"A 层只有半层"的准确含义。

---

## §2 🔴 「方案」能否直接改成 skill

### 2.1 改名字：能，但**是错的**

[scenarios.py:26-33](../../src/octoever/agent/scenarios.py#L26-L33) 已写明理由：
全仓 `skill` / `skills` 承载**三个含义、两个名字** —— 能力包（`server["skills"]`）、
语义包（`skill_packs/`）、撤下的技能（`tenants.skills` 遗迹列）。再挂第四个 ⇒
「这个 `skills` 是指哪层」**永远没有答案**。

⚠️ 而且「技能」是**上线当天整包撤下**的那一个（`skills-prompt-fragments.md`）——
代码全删、**列与迁移刻意保留**。改名 = 撞上一具刻意留着的尸体。

### 2.2 改形态：不能"直接"，因为**两条前提方向相反**

| zip-skill 需要 | 「方案」现状（锚点） |
|---|---|
| 管理员上传、随时可变 | **代码里声明**（`SCENARIOS` 常量），`_validate_registry` **import 时跑**；原话「⛔ 不从库里读、不从远端拉、**不执行任何字符串**」「加一条方案 = 一次发版；这是**故意**的摩擦」（[scenarios.py:35-41](../../src/octoever/agent/scenarios.py#L35-L41)） |
| body：步骤 / 规则 / 输出格式 / 示例 | 单段 `instruction` ≤ **1200 字符**（[scenarios.py:100](../../src/octoever/agent/scenarios.py#L100)），**无分段结构、无附件** |
| L2 按需展开 | **没有**（§1.3） |
| 上传 / 校验 / install | 有 `version` 字段，**无机制** |

🔴 **本仓从来没有「管理员上传的东西进系统提示词」这条路径。**
已核：全仓三条 `UploadFile` 端点 —— [routes_docs.py:47](../../src/octoever/api/routes_docs.py#L47)、
[routes_kb.py:483](../../src/octoever/api/routes_kb.py#L483)、
[routes_semantic.py:193](../../src/octoever/api/routes_semantic.py#L193) ——
进的全是**知识库 / 内容**，⛔ **没有一条进 system**。

⇒ 那不是"改造方案"，是**推翻方案最核心的那条不变式**：方案防的正是
"管理员写的文本直接变成模型行为"。**这是本稿最大的一个成本项，必须记在案。**

### 2.3 但方案是 skill 的**真子集** ⇒ 收编而非改造

| `ScenarioSpec`（[scenarios.py:115-146](../../src/octoever/agent/scenarios.py#L115-L146)） | → `SKILL.md` |
|---|---|
| `id` / `name` / `description` / `version` | frontmatter **逐字对得上** |
| `instruction` | **body**（但需分段化：目标/步骤/规则/输出格式） |
| `params`（≤300 字符，**提示非声明**） | body 里的一节，或保留为独立字段 |
| `tools`（引用**已存在**的名字） | body 里的「可用工具」段 |
| `requires_modules`（取值域 `RECORD_TYPES`） | frontmatter 扩展键 |
| `FlowSpec.steps`（[flows.py:168](../../src/octoever/agent/flows.py#L168)） | → **`drive_mode: staged`** 的正文 |

⇒ **正确路径 = 新建 `skills` 实体 + 把现有两个注册表降级成它的一个内置来源**
（`source: platform`），而不是把方案改造成 zip。

---

## §3 形态设计

### 3.1 实体

```
SkillSpec:
  id            # ^[a-z][a-z0-9_]{0,47}$  （沿用 scenarios._ID_RE / flows 同形）
  name          # 显示名
  description   # 🔴 名片 —— 唯一常驻的那一行（L1）
  version       # ^\d+\.\d+\.\d+$（沿用 scenarios._VERSION_RE）· ⚠️ 上传的可不写 ⇒ None
  drive_mode    # "prompt" | "staged"      🆕
  source        # "platform" | "uploaded"  🆕
  body          # 正文（L2，按需展开）      🆕
  files         # 附件清单（L3）            🆕
  tools         # 引用已存在的工具名（⛔ 不新声明）
  requires_modules
  # —— staged 模式下另有 steps（结构照 FlowSpec，含 on_fail / next_if）
```

#### 🆕 3.1.1 上传面的两处放宽（2026-10-05 实做时定的）

生态里流通的技能包（Anthropic Agent Skills 那套规范）与**本平台的 schema 不是一套**：
它们普遍只有 `name` + `description`，且 macOS 右键「压缩 文件夹」出来的包**必然**多套一层。
两者都按原口径拒掉 ⇒ 把一个真包卡住两轮。放宽的是**入口**，⛔ 不是校验强度：

| 项 | 原口径 | 现口径 | 仍然严在哪 |
|---|---|---|---|
| `SKILL.md` 位置 | 必须在包根（`e.name == "SKILL.md"`） | 包根 **或** 整包只套一层文件夹时在那一层 | **无歧义才剥**：两个顶层目录 / 根上混着条目 / 那一层下没有 `SKILL.md` ⇒ 照旧拒。⛔ 只认**一层**（`a/b/SKILL.md` 不收） |
| `id` | 必填 | 可省 ⇒ 派生 `包名 → name` | 派生结果必须过 `_ID_RE`；两个源都推不出 ⇒ **报错让人自己写**，⛔ 不替用户发明 id |
| `version` | 必填 | 可省 ⇒ `None`（「未版本化」） | ⚠️ **它正是 V2 闸的钥匙**：写了版本号，"同一版内容必须一字不变"照旧生效；不写 ⇒ 那道闸**对它不响**（两边都是 `None` ⛔ **不能**被判成"同一版"，否则第二次上传反而被拒 —— 方向完全反了） |

🔴 **剥层必须一路剥到底**：`extract` 按名字写盘、`content_digest(entries)` 又要与盘上的
`dir_digest(dest)` 比 —— 三者看的是**同一套名字**，否则一次一字未改的重装会被判成"内容不一样"（V2 闸误杀）。
⇒ `install` 最前面调一次 `strip_single_root`，此后**一路用剥后的条目**。

🔴 **展示侧只有一个读口**：`spec.version_label()`。`None` 一旦漏出去，名片那一行
（**常驻系统提示词**）就会印成「### 某某（vNone）」，模型每轮都读得到。

### 3.2 两个来源，**权限性质不同**

| `source` | 谁写 | 生效方式 | 风险 |
|---|---|---|---|
| `platform` | 发版的人 | 代码声明 + 空间显式勾选 | 与今天一致 |
| `uploaded` | **任何有上传权限的管理员** | zip 导入 | 🔴 **等于把"谁能改系统提示词"扩大** |

⚠️ 这不是一句提醒，是一条**权限口径决策**（§8 待拍板）。

### 3.3 存储与载体

- **元数据落 DB**（id/name/description/version/drive_mode/source/enabled），照
  `agent_config_store` 的三态纪律（`scenario_ids` 白名单 / `flow_id` 空串＝关）。
- **正文与附件**：`uploaded` 的落库或磁盘目录；`platform` 的照旧在代码里。
- ⚠️ **载体格式要拍**：仓库两个先例各一种 —— 上传是**多文件 multipart**
  （`routes_docs.py:47`），zip 只出现在**下载**侧（[admin/routes.py:515](../../src/octoever/admin/routes.py#L515)）。
  ⇒ zip 是**新面**，不是复用。（另一条口径参考：mcp_ext 的服务级导出导入走的是 **JSON**
  —— `mcp_ext_routes.py:386/463`。）
- 🔴 **`platform` 与 `uploaded` 的共存纪律**：`platform` 那份的"加一条 = 一次发版"
  这条摩擦**必须保留** —— 它是 §2.2 那条不变式的载体，⛔ 不能因为"现在能上传了"就顺手把注册表也搬进库。

### 3.4 渐进披露三级落地

**L1 — 名片拼进 system。**
落点就是现成的那一串（[loop.py:1969](../../src/octoever/agent/loop.py#L1969)）：
`_agent_sys_prompt + _tool_catalog + scenario_text + flow_text + _ROUND_NARRATION`。
⛔ **不新增第二条 system**（多 system 在各家 OpenAI 兼容网关上的接受度不一 —— 该注释逐字保留）。
🔴 **必须有配额**：先例 `mcp_ext_description_max = 1500`
（[config.py:370](../../src/octoever/config.py#L370)，注释原话"不夹住等于把每轮成本交给一个输入框"）。
⚠️ **上传的包是新的、更长的文本源** ⇒ 每条上限都要**重新面对**，不能只沿用 §3.7 那批。

**L2 — 内置工具 `load_skill(name)`。**
模型先看到名片目录，判定要用时**调这个工具**拿正文。
- **零新机制**：`TOOL_REGISTRY`（[tools.py:2222](../../src/octoever/agent/tools.py#L2222)）加一条。
- **逐字同构的先例**：`_crawl_run_snapshot`（[tools.py:847](../../src/octoever/agent/tools.py#L847)）——
  内置工具、回环读平台数据（`fetch_json(ctx, ...)`）、返回给模型的文本。
- ✅ 这条同时解决了社区范式里"模型怎么拿到 body"的问题，而**不引入任何运行期新钩子**。

**L3 — `read_skill_file(skill_id, path)`。**
同一条路（回环读）。🔴 路径必须**白名单校验**（zip-slip，§4 R-2）。
⚠️ 附件里若回填的是远端/文档数据 ⇒ 走**不可信块**包装，与 `crawl_run_snapshot` 同口径。

### 3.5 `drive_mode: prompt`（≈ 今天的「方案」）

复用 `scenarios.mount_block`（[scenarios.py:323](../../src/octoever/agent/scenarios.py#L323)）。
🔴 行为不变：**建立时一次性拼进 `messages[0]`，此后每轮都在**（常驻、不随轮次推进）。
`MAX_SCENARIO_IDS = 3`、可叠加、无状态 —— **多选语义保留**。

### 3.6 `drive_mode: staged`（≈ 今天的「流程」）

复用 `_drive_flow`（[loop.py:641](../../src/octoever/agent/loop.py#L641)）。
🔴 行为不变：**互斥单选 + 有进度**，`_flow_mount` 先注入第 0 步，此后每轮往
`messages[0]` 追加**目标那一步**（⛔ 不是区间），按工具**真实结果**推 `verdict`，
谓词优先于 `on_fail`。

🔴 **两种模式的形状差异是真的**（多选可叠加无状态 vs 互斥单选有状态）。
合并后由 `drive_mode` **表达**，⛔ **不是统一成一种** —— 统一会让
"两条 staged 抢同一轮"这类问题重新出现且**无红灯**。

### 3.7 现有的成本闸门（全部是"常驻成本闸门"，一条都不能丢）

| 常量 | 值 | 锚点 |
|---|---|---|
| `MAX_SCENARIO_IDS` | 3 | scenarios.py:95 |
| `MAX_INSTRUCTION_CHARS` | 1200 | scenarios.py:100 |
| `MAX_PARAMS_CHARS` | 300 | scenarios.py:104 |
| `MAX_FLOW_STEPS` | 5 | flows.py:89 |
| `MAX_STEP_CHARS` | 400 | flows.py:94 |
| `MAX_FLOW_CHARS` | 2000 | flows.py:97 |
| `mcp_ext_description_max` | 1500 | config.py:426 |

✅ `MAX_FLOW_STEPS` 与租户 `agent_max_iters` 的**耦合闸门已落地**（2026-10-02）：
装配期 `staged._resolve` 拿租户本次的 `max_iters` 与 `len(spec.steps)` 比一次，
**步数 > 预算 ⇒ 整条不挂载** + 管理员侧 `blocked_by: budget_too_small`。
⚠️ 上面那三行的锚 `flows.py:*` **已随 S1 搬家**到 `agent/skills/staged.py`，
⛔ 别照旧行号去找（详见 §9 那条的订正）。

---

## §4 🔴 红线

| # | 红线 | 理由 |
|---|---|---|
| **R-1** | **`scripts/` 绝不执行** —— 只作**引用**（指向已注册的工具名），⛔ 不"携带可执行体" | 一次执行就**绕过全部闸门**：9 个阻断码、参数收窄、出口脱敏、HITL、熔断。本仓自 D24 起的立场是"外部能力的执行必须走 MCP + 能力包闸门" |
| **R-2** | **zip 解压安全**：zip-slip（路径穿越）· 条目数上限 · 解压后总大小上限 · 类型白名单 · 拒绝符号链接 · 拒绝嵌套 zip | 上传面一经开放就是攻击面 |

#### 🆕 R-2 的容量口径订正（2026-10-05，**实测驱动**）

社区流通的「技能包」普遍是**整个仓库的 zipball**（GitHub `-main.zip`）。桌面三个真包实测：

| 包 | zip | `infolist()` | 其中目录条目 | 白名单后缀那部分 |
|---|---|---|---|---|
| `dbskill-main` | 7.18MB | 290 | 99 | **3.45MB**（91 篇 md 占 3.06MB） |
| `html-anything-main` | 15.58MB | 514 | 137 | **0.39MB** |

⇒ 三处改动，**判据一条没松**：

1. `MAX_UPLOAD_BYTES` **2MB → 20MB**、`MAX_TOTAL_UNCOMPRESSED` **8MB → 48MB**（配套抬；
   20MB × 实测解压比 2.4~2.9 ≈ 48MB，不配套会出现"包收下了、解压却超"）。
   ⚠️ 代价：单次上传内存峰值 ≈68MB（原 2+8=10MB），上传面只有超管 ⇒ 接受。
2. **「一次报全」**：`read_pack` 里**逐条目**那一批问题从"首错即抛"改成"收集完一起抛"
   （`_raise_problems`）。真实包里不收的东西是**成批**的 —— 实测 377 个条目里有
   **245 个 `.ts`**，首错即抛 = 改一个传一次、**245 轮**。
   整包级那四道（空 / 过大 / 不是 zip / 条目过多）仍是当场抛：那时没有可枚举的清单。
3. **`MAX_ENTRIES` 的分母订正**：判的是**要处理的条目**（`_skipped()` 之后剩下的），
   ⛔ **不是 `len(infolist())`** —— 目录条目不再算数。原先按 `len(infolist())` 判，
   `dbskill-main` 那 191 个真文件被读成"**290 条**"而拒，而报错说的是「条目过多」：
   用户数自己的文件**怎么数都数不到 200**，只能得出"平台在乱报"。
   ⚠️ 判据与循环**共用同一个 `_skipped()`** —— 两处各写一份，改了跳过规则就会让
   "数出来的条数"与"真正处理的条数"静默分叉，而两边各自看都自洽。

🔴 **要记住的反面**：抬这三道**不会**让上面那两个包装得进来。`dbskill-main` 现在过得了
条目数（191 ≤ 200），但它真正是文本的只有 **1.25MB** —— 其余那 245 个 `.ts` 会被白名单拒；
`html-anything-main` 连条目数都过不了（377 > 200）。抬闸门只是让用户走到
"哪些文件不收"那条**有用**的报错前。`.pdf`/图片要真支持，走
[[uploaded-skill-capacity-backlog]]（解析 / 分块 / 检索），**不是**改数字。

| **R-3** | **上传的 body 进 system ⇒ 权限面扩大**，口径必须先拍（§8） | 见 §2.2 |
| **R-4** | **工具集不收窄**（挂上技能不让别的工具消失） | scenarios.py 不变式 2；收窄 = 模型**静默**失去能力 |
| **R-5** | **缺键 = 关**（白名单）· 空串 = 明确关掉 · 有值 = 开 —— **上传的包同样** | scenarios.py 不变式 3；自动生效 = **静默改变模型行为**。⛔ 不用停用表 |
| **R-6** | 附件/正文里回填的**远端或文档数据** ⇒ 走**不可信块** | 与 `crawl_run_snapshot` 同口径（`untrusted_output`） |
| **R-7** | ⛔ **不做自然语言条件** | flows.py:117-121：不可判定 + **失效静默** |

⚠️ **R-1 与 R-3 是同一件事的两面**：`scripts/` 是"可执行"，body 是"可注入"。
本仓今天**两者都不存在**，不是因为没想到，是因为 `scenarios.py:35-41` 那条 D1 主动挡掉了。

---

## §5 命名

| 词 | 本仓现状 | 本稿建议 |
|---|---|---|
| 「技能包」`skill_packs` | **内容行/语料**，UI 名「语义包」 | 不动（与技能无关） |
| 「能力包」 | **单工具**准入闸门 + 策略外壳 | 不动 |
| 「技能」 | 提示词片段，**已整包撤下**（列与迁移留着） | 🆕 **可以要回来** —— 它现在真的空着 |
| 「方案」`scenario` | A 层提示片段，多选、无状态 | 降级为 `drive_mode: prompt` 的**内置来源** |
| 「流程」`flow` | A 层分步状态机，单选、有状态 | 降级为 `drive_mode: staged` 的**内置来源** |

🔴 **代码标识符 ⛔ 不要用裸 `skills`**（被能力包 `server["skills"]` 占着）。
建议 `agent_skills` 或 `skill_defs`；显示名走 **「技能」**。

---

## §6 迁移与兼容

> 🔴 **本节 2026-10-02 按已落地的事实重写过一遍。** 原文写的是一条**双读兼容期**计划
> （新旧键并存、`skill_ids` 缺键回落旧两键）—— **那条计划没有实施，也不该实施**，
> 见下面第 1 条。⛔ 别照原文去补一个"双读层"。

1. **协议面：一步换掉，⛔ 没有双读兼容期**（S3′ 实落）。理由三条，缺一不可：
   - **唯一调用方同批发版**：`skill_ids` 的写入方只有 `AgentConfigPanel.vue`，
     它随静态产物一起发 ⇒ 不存在"旧客户端还在打新服务端"的窗口；
   - **回落会造出第二个真值**：`skill_ids` 缺键就去看旧两键，等于**两条线同时活**，
     而"这次没提到它"与"这次要清空"本来就是三态纪律里最险的一对（见 §3.3）；
   - 🔴 **pydantic 默认 `extra="ignore"`**：旧键发过来是**既不报错也不生效**（静默丢弃），
     ⛔ 不是"回落到旧键解释"。这个区别很重要 —— 前者是一片安静，后者是错误行为。
     **判据**：`tests/test_agent_config_api.py::test_请求面只有一条技能线`
     钉住请求模型的字段集合（变异 C12：把 `scenario_ids` 重新声明成字段 ⇒ 红）。
2. **`drive_mode` 的兼容：问题在结构上消失了**。旧的"旧 `scenario_ids` ⇒ prompt、
   旧 `flow_id` ⇒ staged"是一张**映射表**；S3′ 之后 `drive_mode` 是 `SkillSpec` 上的
   **无注解类属性**，随条目一起从统一注册表取 ⇒ 「用 id 在哪个注册表里当判据」
   这件事**不再有落点**（只有一张表了）。
3. **落库层：三个子键刻意保留，⛔ 不是漏改**（S3′ / S5′b 实落）。
   `agent_config` 里仍是 `scenario_ids`（列表）/ `flow_id`（**单值**）/ `uploaded_skill_ids`（列表）。
   `flow_id` 单值的理由见 §7 S3′ 形态那行（让"两条 staged 抢同一轮"**结构上不可能**）；
   线是一条 `skill_ids`，由 `skills.catalog.validate_and_split` 按 `drive_mode` 拆开落库。
4. **快照三态纪律不变**：`_snapshot_payload` 的 `flow` 键注释（⛔ 别 `or {}` / `or []`）
   **逐字适用**于新的 `skills` 键。
5. **前端**：今天是一条 `app.agentCfg.skills` 目录、一个 `skillIds` 字段、**三个小节**
   （方案=多选勾选框 / 流程=`.cfg-flowsec` 互斥单选 / 上传=多选勾选框），
   ⛔ 未新开第八组 ⇒ 合并的**视觉改动小**，主要是**数据面**（两个 store 字段 → 一个）
   与**阻断码**（两套 → 一套，见 `AgentConfigPanel.vue:959-971` 那两张码表）。

---

## §7 拆批（**10-02 第二次重排**：统一实体提到最前）

| 批 | 内容 | **对外契约** | 判据 |
|---|---|---|---|
| ✅ **S1** | 包搬迁：`prompt.py` ← `scenarios.py`、`staged.py` ← `flows.py`（`git mv` 保历史）；⛔ 无转出层；**只加不并** | ⛔ 不动 | **diff 只剩 import 行**（19/19）+ 两测试绿 · **已落** |
| ✅ **S2** | **技能层公共面** `spec.py`：`DRIVE_*` / `SOURCE_*` / 公共正则 / `drive_mode_of()`；两个 dataclass 各加**无注解**类属性 `drive_mode` / `source` | ⛔ **不动** —— `catalog()` / `mount_block()` 形状与语义**一个字不改** | **行为逐字节不变** · **已落**（5200 passed = S1 的 5194 + 新增 6） |
| ✅ **S3′** | **统一实体（原 S6 提前）**：一张 `SKILLS` + 一个 `SkillSpec` + 一个目录形状 + 一块 UI | 🔴 **改了** | 前后端同批 · 存量勾选不丢 · 两条注入路径用例全绿 · **已落** |
| ✅ **S4′** | **L2 `load_skill` 内置工具**（回环 + `untrusted_output=False` 显式关） | 纯新增一个工具 | 工具可调用用例 + 变异 · **已落** |
| ✅ **S5′** | **上传**：端点 + zip 校验（R-2 全套）+ install/uninstall + 空间显式勾选 + **L1 名片 + 配额** | 新增 | **解压安全用例**（zip-slip / 超限 / 符号链接）· **已落**（实做拆成 5′a / 5′b＝`source` 三分 / 5′c1 / 5′c2 四步） |
| ✅ **S6′** | L3 `read_skill_file` + 路径白名单 | 新增 | 路径白名单变异（K9~K17）· **已落** |
| ✅ **S7′** | 旧键（`scenario_ids` / `flow_id`）下线 | 🔴 **只下协议面这一层** | 见下「S7′ 实测」· **已落** |

### 🔴 重排理由（10-02 第二次，用户拍板）

1. **上传的条目天然就是这个实体的第一个"非内置来源"成员**（`source=uploaded`）。
   先做上传、后合并 ⇒ 上传那一整批建在**两套注册表**上，合并时要**重写一遍**。
2. **`get_skill()` 就是统一注册表本身** —— S4′ 的 L2 工具要按 id 找到**任意**一条，
   这正是 S2 刻意不加 `SKILLS` 的原因（消费者在 S4′，提前加 = 死代码）。
3. **L1 名片仍跟在 S5′（上传）** —— 理由不变：今天两种模式的正文都是**整段注入**的，
   名片此时没有独立意义；只有 `uploaded` 才真正需要"只给名字、正文按需展开"。
4. **上传仍跟在 L2 之后** —— 上传的正文**只能靠 L2 展开**（R-3 那个口子也是）。
5. 🔴 **旧的"catalog 契约统一跟前端同批"这条被 S3′ 吸收** —— 它本来就是同一件事的另一半。

### 🔴 S3′ 形态（原 S6，现在要先做）

| 层 | 收成什么 | ⚠️ 不许动的 |
|---|---|---|
| **实体** | 一个 `SkillSpec`：`id/name/description/version/tools/requires_modules` + **`body`** + **`steps: tuple[StepSpec, ...] = ()`**；`drive_mode` 仍是**无注解类属性** | `Predicate` 的字段顺序（全仓唯一按位置构造） |
| **注册表** | 一张 `SKILLS`；`source=platform` 的条目由**今天那两张表合成**（`steps=()` ⇒ `prompt`；非空 ⇒ `staged`） | ⛔ 两张内置表**不删**，降为 `SKILLS` 的数据来源 |
| **目录** | 一个 `catalog()` 形状（item 字段两表已 ~85% 同形，**逐字相同的那批不动**） | 🔴 `unknown_id` → `unknown_ids`（**单个→列表**）：**后端先改前端就看不见** ⇒ 必须同批 |
| **线** | 一个 `skill_ids`（列表）；写面**当场校验 `drive_mode=="staged"` 至多一条** | ⚠️ 校验是**新增**的（见下） |
| **存储** | 🔴 **仍保持两个键**：`scenario_ids`（列表）/ `flow_id`（单值）；写面按 `drive_mode` 拆开落 | 🔴 **这是刻意的**：`staged.py` 头注释写着「⛔ 别为了将来"支持多条"就把它存成列表：那等于把互斥性**藏进代码里**」—— 单值键让"两条 staged 抢同一轮"**结构上不可能** |
| **UI** | 一块列表（今天前端**已视觉并组**，流程是方案组里的小节；现在连数据面一起合） | ⛔ 不碰 `loop.py` 的两条注入路径 |

🔴 **`unknown_id` 那个坑要按"列表"设计而不是"单值"**：今天流程注册表只有一条示例，
单个 id 与列表**看不出差别**；一旦上传进来，`unknown_id` 装不下"好几条都不认识"，
而表现是**静默少列一条**。

### 🔴 S3′ 实测：两个 `catalog()` 到底差在哪（10-02 核代码）

```
prompt.catalog ⇒ {"scenario_ids":[...], "unknown_ids":[...], "max_ids":3, "items":[...]}
staged.catalog ⇒ {"flow_id":str|None, "unknown_id":str|None, "max_steps":5,
                  "enabled_spec_blocked_by":[...], "items":[...]}
```

**item 的八个字段逐字相同**（可直接沿用）：
`id` · `name` · `description` · `version` · `enabled` · `usable` · `blocked_by` · `requires_modules`

| 差异 | 归谁 | 合并时的处理 |
|---|---|---|
| `params` + `tools` | prompt 独有 | 留在 item 上（`steps` 为空时才有意义） |
| `steps[]`（内含 `tools` / `next_if` / `on_fail`） | staged 独有 | 留在 item 上（`steps=()` ⇒ 不出现这个键） |
| **`unknown_id`（单值）vs `unknown_ids`（列表）** | ⚠️ **两边都有，形状不同** | 🔴 **统一成列表** —— 这是**唯一**一处对外键改名 |
| `enabled_spec_blocked_by`（**选中的那条**被挡的原因） | staged 独有 | 🔴 **不能静默丢**：前端在读它。可保留，或由 `items[].blocked_by` 推（**选一处，别两处都留**） |
| `max_ids` / `max_steps` | 各自独有 | 都留着（两个**不同的**上限，⛔ 不能合成一个数） |

**🔴 必须同批改的消费者**（这才是 S3′ 真正的工作量，⛔ 不是加一个 dataclass）：

- 后端：[`agent_config_store.py`](../../src/octoever/utils/agent_config_store.py)（两个键的读写口）、
  [`routes_agent.py:481/521`](../../src/octoever/api/routes_agent.py#L481)（两条目录路由）
- 前端：[`stores/app.js:409-443`](../../frontend-agent/src/stores/app.js#L409)（蛇形→驼峰的映射，两处）、
  [`AgentConfigPanel.vue:929/967`](../../frontend-agent/src/components/AgentConfigPanel.vue#L929)（码表两张）
- **装置**：`step2b_struct_check.js`（🔴 它**逐字钉住了** `unknownIds: d.scenarios.unknown_ids`）
  与 `agentconfig_render_smoke_check.js`（烟测载荷里写死 `unknown_ids: ['retired_one']`）
  ⇒ **两个 check 的断言与变异都要跟着改，⛔ 不能只删断言**

### 🔴 S7′ 实测：旧名字**只在协议面下线**，另两层是有意保留（10-02 核代码）

S7′ 原文写的是「旧键 `scenario_ids` / `flow_id` 下线」。**这句话只能对一层成立**，
另两层照做是**错的**。三层分开记，⛔ 别当成"还没干完"：

| 层 | 旧名字 | 判据 |
|---|---|---|
| **协议面**（请求体字段） | ⛔ **已下线**，只剩 `skill_ids` | `AgentConfigRequest` 的字段集合；`tests/test_agent_config_api.py::test_请求面只有一条技能线`（变异 C12） |
| **落库**（`agent_config` 子键） | ✅ **仍是两个**，有意保留 | §7 S3′ 形态那行：`flow_id` 单值让"两条 staged 抢同一轮"**结构上不可能** |
| **运行期** | ✅ 还在，但是**局部变量** | `routes_agent.py:625-626` 是 `validate_and_split` 的返回值，⛔ 不是请求字段 |

🔴 **为什么必须给协议面补一条判据**：`AgentConfigRequest` 没有 `model_config`
（= pydantic 默认 `extra="ignore"`），所以旧客户端发 `{"scenario_ids": [...]}`
今天**既不报错也不生效** —— 全链路一片安静。真正危险的形态不是"多发了一个键"，
而是**有人把旧名字重新声明成字段**：接住它的那一刻，读面就会回吐它、前端就会长出
一根能依赖的旧线，而落库仍是另一套键 ⇒「我保存了，但重启后它按另一种方式生效」。
这一步**没有任何别的用例会红**（S5′b 那次已经吃过同款：pin 是字面量列表，
按符号引用机械扫出来的影响面**扫不到它**）。

### 🔴 三条契约一个字都不能丢（S2 已守，S3′ / S4′ 继续守）

| 契约 | 出处 | 丢了会怎样 |
|---|---|---|
| **归因三态**：`_scenario_mount` 回 `None` = **未知**（读配置炸了），⛔ 不退化成 `[]` | loop.py:532-537 | 把"不知道"记成"这一轮没装" ⇒ 归因列说谎 |
| **方案回 id、流程回 `spec`**（⛔ 别抹平成一种） | loop.py:588-592 | 回 id 会让运行态以 `injected=[0]` 起手而 system 里**没有第 0 步** ⇒ 整条流程**静默少一步** |
| **文本与归因必须同源**（共用**同一个** `_resolve`） | loop.py:528-530 / 584-586 | "段落里写了 A 却没记 A"在结构上变成可能 |

⚠️ **S3′ 的判据不再是"行为逐字节不变"**（它**故意**改契约），换成三条硬判据：
① **存量空间的勾选不丢**（`scenario_ids` / `flow_id` 兼容读）；
② **两条注入路径的既有用例全绿**（它们不经过新目录，只经过旧的 `_resolve`）；
③ 前端结构检查 13/13 + 同名新增断言配变异。
⇒ 这也是为什么 S3′ **⛔ 不碰 `loop.py`**：把"契约变了"与"循环改了"分开，
否则出问题时分不清是哪一边。

### 🔴 S1 / S2 的教训（写在这里，S3′ 开工前读）

**先搬家、后加能力、再改契约** —— 三刀分开，否则"搬错了"与"新写错了"互相遮罩
（本仓吃过两次：`agent-scenario-design` 的两层白名单互相掩盖、批 8b 的多判据遮罩）。

⚠️ S2 顺手抓到三个**全量 pytest 看不见**的问题，S3′ 要重犯同样的错：

- **变异目标指着已删除的文件**（S1 留下的）—— `MUTATIONS` 只是数据，**只在 `mutate.py` 读它时才炸**；
- **`re.compile` 缓存让 `is` 判等恒真**（"同一份正则"判据必须落在**源码**上）；
- **判据匹配到"邻居"**：`"_ID_RE = re.compile" not in src` 会被 `_STEP_ID_RE = re.compile` 子串命中。
⇒ 改任何**符号名 / 路径**时，必须 `grep` 出全部引用者，把它们的**测试文件**一并纳入定向清单。

---

## §8 已拍板（2026-10-02）

| # | 岔路口 | 拍定的 | 依据 |
|---|---|---|---|
| 1 | **载体** | **zip** | 动机是"社区生态丰富、上手成本低" ⇒ multipart 拿不到这个好处。⚠️ zip 在本仓只有**下载**侧先例（[admin/routes.py:515](../../src/octoever/admin/routes.py#L515)），上传是**新面**（§3.3） |
| 2 | **显示名** | **「技能」**（要回来） | 撤下的那个**代码全删**、只留列与迁移 ⇒ 这个词现在真的空着 |
| 3 | **谁能上传** | **超管**（第一版） | R-3 的正面：先不把"改系统提示词"发给空间管理员 |
| 4 | **`platform` 注册表** | **先并存**（S1 只搬家、不改来源） | S1 判据是"**行为逐字节不变**"，先搬后加 |

⚠️ **拍板 3 不是永久的**：放开上传权限 = 放开"谁能改模型行为"。
要放开时必须**同时**给出审计口径（谁传的、什么时候生效、生效范围）。
⚠️ **拍板 2 的连带面**：显示名要回来之后，UI 上「技能」= 本层，
**「能力包」与「语义包」两个词必须继续各守其位**（§5），否则前端出现三个"技能"。

### §8.1 定完四个之后**新暴露的四个点**（🆕 核代码时发现）

前三个**卡住 S1** —— 它们决定 `SkillSpec` 的字段与存储键，⛔ 不拍就没法写代码；
第四个卡住 S4（L2 工具）。

| # | 未定点 | 我的推荐 | 为什么不能"看着办" |
|---|---|---|---|
| **5** | **`drive_mode` 从哪来** | `SKILL.md` frontmatter **显式声明**；缺键 = `prompt` | ⛔ 不能靠"body 里有没有 `## 执行步骤`"推断 —— 那是**不可判定 + 静默**，同一份 md 换个标题就换模式 |
| **6** | **uploaded 的 zip 支不支持 `staged`** | **第一版只支持 `prompt`** | `staged` 要结构化 `steps` + **窄取值域谓词**（flows.py:117-121：⛔ 不许自然语言条件）。塞进 markdown = 给 frontmatter 设计一套结构化语法 —— 那是**另一个设计稿**，别混进 S1~S5 |
| **7** | **上传后是平台级还是空间级可用** | **空间显式勾选**（照 R-5：缺键 = 关） | 若"传上去全平台生效"，等于一次上传**改了所有空间**的模型行为，且**照 R-5 同一条理由**（静默改行为）⇒ 必须显式 |
| **8** | **可变 body 与在途任务** | 展开时按 skill 的 `version` 读，且**展开文本落进快照** | 🔴 今天 `flow` 的 `spec` **不进快照**、方案整份 system 来自快照（所以改开关不影响在途任务）。但 L2 是**运行期读当前内容** ⇒ 暂停中的任务在上传/改版后恢复会读到**与挂载时不同版本**的 body —— 这是今天**不存在**的失效形态 |

📌 另有一条**不用拍**（有先例，沿用即可）：zip 里点名的工具平台上不存在时 ——
对模型 **fail-quiet**（点名说不可用）、对管理员 **fail-loud**（灰字原因），
与 `scenarios._resolve` 的 `here` / `gone` 同口径（scenarios.py:307-314）。

---

## §9 本批不做 / 遗留

🔴 **本节 2026-10-02 订正过一轮。** 原文第一行写的是「本批**不动任何代码**」——
那句只对**写这份设计稿的那一批**成立；**S1 → S7′ 十批已全部落地**
（判据见 §7 那张表，逐批都有用例与变异）。⛔ 别再把本文件读成"还没开工"。

- ✅ 已落地：S1 · S2 · S3′ · S4′ · S5′a · S5′b · S5′c1 · S5′c2 · S6′ · S7′。
- ✅ **`MAX_FLOW_STEPS` 与租户 `agent_max_iters` 的装配期闸门已做**（2026-10-02，
  ⛔ 这条**不再是待办** —— 它此前在本文里挂了三批，落地时回头把它划掉）——
  ⚠️ 原锚 `flows.py:82-88` 已随 S1 搬家 ⇒ 现在是
  `src/octoever/agent/skills/staged.py::_resolve` 的第 4 个入参 `max_iters`
  （= `loop._effective_budget` 的第一个返回值，与主循环 `range(...)` 同一个数）。
  ⛔ 别在这里写成"装配期只比常量 5" —— 那句话现在**是错的**。
  设计依据与三条边角见 `docs/archive/agent-flows-design.md` §7。
- 📌 `on_fail=skip` 在出厂注册表**没有消费者**（只用例走），⛔ 别当成生产上验过。
- 📌 成本归属：skill 里 `scripts/` 一旦执行，**成本/审计归属走哪条路是空的** ——
  R-1 挡掉执行后此问题消失；若将来放开，必须同时设计归属。
- 📌 **上传技能的 `scan()` 缓存是进程内的**（S5′b 加的指纹缓存）：多副本部署时
  A 副本刚传的技能，B 副本要等**它自己的指纹变**才看得见 —— 而盘是同一个。
  ⚠️ 今天单副本，没暴露；多副本前必须处理。
- 📌 `zipguard._check_name` 里那道 `\x00` 判据**今天够不到**（CPython 的 `zipfile`
  先在 NUL 处截断）⇒ 它是**纵深防御**、不是活闸门，也因此**没有变异**（见
  `tests/test_agent_skill_upload.py` 抬头那条"覆盖边界"）。⛔ 别因为"它从来不红"
  就当它验过了，也⛔ 别顺手删掉。

---

相关：`docs/archive/agent-flows-design.md` · `docs/archive/agent-scenario-design.md` ·
`docs/archive/mcp-skill-design.md` · `docs/archive/skill-pack-design.md` · `docs/archive/agent-platformization-roadmap.md`
