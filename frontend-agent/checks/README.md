# `frontend-agent/checks/` —— 结构检查（这半个前端**唯一**的真检查）

> 2026-09-28 从 `/tmp` 搬进仓库。权威设计稿：`docs/verification-harness-design.md`（§9 = 收编那批）。

## 为什么需要它

`frontend-agent` **没有** eslint / vitest（`ci.yml` 的注释明写：写了就是
`command not found` 直接红）。⇒ 这**八个**脚本合计 **275 条断言**，是这个工程仅有的
结构性证据。

> ⚠️ 这个总数**以 `run_all.js` 为准**（只有它逐项自洽：51+33+26+32+23+51+16+43）。
> 本文件此前手抄的「五个 / 165 条」与 `ci.yml` 的「110 条」互不相同 —— 2026-09-29 一并对齐。
> **加检查时三处都要改**（`run_all.js`、本文件、`ci.yml:97`）。

⚠️ **它们不是渲染测试**：断的是「这一段在不在、选择器对不对、线上那份产物里是不是
真的带了这段」。「构建通过」**证明不了**选择器能匹配 —— 一个 `class` 挂错一层，
子选择器 `>` 就**静默不匹配**，界面照常能用，只是折叠标记/缩进悄悄没了，而 build 全绿。

## 八个检查各钉什么

| 文件 | 钉的是 | 条数 |
|---|---|---|
| `step2b_struct_check.js` | 左栏**分组 2b「外部能力包」**：组的数量与次序、整组的门是 `app.extCatalog`（`null`/`[]`/非空三态）、勾选态读 `disabledSkills` 而不是目录快照、失败码表 10 条、`skill_key` 没有第二个实现、store 的播种/累积合并/`\|\| []` 陷阱 | 51 |
| `step5_struct_check.js` | **步 5**（A2 搬家 + 导入导出 + 试跑）：平台级 PUT 载荷**不含** `skills`（🔴 误发 `skills: []` = 静默删光全部能力包且 200 绿）、`.cap-sec` 是 `.tools-view` 的后代、`index.html` 指向的 hash 真的存在 | 33 |
| `trace_struct_check.js` | 右栏 **Trace 的 DOM 层次**：`.tp-round > summary` 能匹配（`summary` 必须是 `.tp-round` 的**直接子元素**，否则浏览器不认它是折叠标题）、`open` 与 `:class` 在、**产物里颜色绑定的取模数与源码一致** | 26 |
| `task_trace_struct_check.js` | 任务卡的**轨迹折叠区**（`GET /agent/tasks/{id}/trace`）：快照段是轮次循环的**兄弟**（⛔ 不许混排成一条时间线）、`ok === false` 才判失败（⛔ `!r.ok` 会把「缺席」算成失败）、耗时走 `secs()`（⛔ 别就地 `toFixed`）、`showTrace` 默认 `false`、`toggle` 判 `e.target.open`、数据源是 `/trace` 不是 `/conversation`、产物侧复核 | 32 |
| `taskcard_replayable_check.js` | `TaskCard.vue` 的**两档文案读面**：`canReplay` 严格 `=== true`（fail-closed，⛔ 不是 truthy）、`approveTitle()` 是唯一实现（⛔ 写死那句已删）、说明段**必须分两支**且「不可撤销」只活在非幂等那一支（🔴 写无条件 = 假描述） | 23 |
| `task_end_truthfulness_check.js` | 任务到头时界面对用户说的那几句**必须与事实一致**：「跳过等待，继续」的代价必须**常显**（原先只在 `title` 里 = 悬停才看得见）、`status === 'completed'` **不许单独作数**（它只说明"模型把话说完了"，模型如实答「我没等到」时照样为真）。服务端同判据在 `tests/test_agent_task_notice.py` | 51 |
| `taskcard_await_progress_check.js` | 等待采集的进度条**三档不同形**：缺键 / `total:0` / 真百分比。🔴 合并任意两档不报错、只让界面**多说一句它不知道的话**（最贵的是把「本地拿不到实况」渲染成 0%）；百分比必须 `Math.floor` | 16 |
| `chatview_fold_check.js` | 中栏「过程卡 / 模型思考」的**三态折叠**（跑完且全绿 ⇒ 收起）。三条最值钱的不变式：宽松的 `!= null`（写成 `!== null` ⇒ 每张卡永远收起而界面看着正常）、⛔ 不用 `@toggle`（挂载时的程序性写入也派发 toggle ⇒ 三态被钉死）、`@click` 挂 `<summary>` ⛔ 不挂 `<details>`（否则点正文选文字就把卡收起来） | 43 |

⚠️ `trace_*` 与 `task_trace_*` 是「按**会话**看逐轮」与「按**任务**看逐轮」，⛔ 别合并成一个文件 ——
它们钉的是两个不同的读面，共用一份断言会让「哪一半红了」读不出来。

## 怎么跑

```bash
cd frontend-agent
node checks/run_all.js          # 八个依次跑（各自独立进程），任一红即退 1
node checks/step2b_struct_check.js   # 单个跑
node checks/mutate.js checks/step2b_struct_check.js   # 跑该文件自带的 MUTATIONS（人工装置）
```

`run_all.js` 对每个检查**另起一个进程**：一个崩了不该让另外两个静默不跑 ——
「没跑到」与「跑过了」在 CI 界面上长得一样。

⚠️ **变异不跑在 `run_all.js` 里**（每条变异 = 一次完整检查进程 + 改真文件），CI 也不跑。
它是**人工**装置，与 py 侧 `scripts/mutate.py` 同口径。

依赖 `@vue/compiler-sfc`（真编 SFC 模板）与 `@babel/parser`（读 `<script>` 的 AST），
两者已提为 `devDependencies`（此前是**骑传递依赖**：`vue` → `@vue/compiler-sfc` →
`@babel/parser`；一次提升就可能让 275 条断言**静默失效** —— `require` 抛错，
而不是断言红）。

⚠️ 改 `package.json` 的依赖后必须 `npm install` 一次并**同批提交 `package-lock.json`**
（CI 用 `npm ci`，锁文件不一致会直接红）。

## 挂在哪：CI 的 `frontend-agent` job，⛔ 不走 pytest

`ci.yml` 的 `test` job **只装 Python** ⇒ 既有的 `tests/test_portal_templates_compile.py`
在 CI 里走 `pytest.skip`。把本目录塞进 `tests/` 会得到一个**永远 skip 的假闸门**，
所以挂在 `frontend-agent` job（那里已经有 `npm ci`）里。

## 红了怎么办（判据）

**先判「是不是合法权益变更」，再决定改哪里。**
先例：2026-09-26 删掉整个「环境变量」组 ⇒ 组数 6→5，那是**合法**的，不是回归；
检查里的期望值跟着改了（`step2b_struct_check.js` 那条断言旁有注释说明）。

- **合法权益变更** ⇒ 改期望值，并在断言旁写明**为什么**（改了哪个组、哪天的决定）。
- 🔴 **改期望值之后必须重跑对应的变异**（见下）—— ⛔ 否则就是「我改了一个我自己没测过的数字」。
- **不是合法权益变更** ⇒ 那是真回归，改代码，⛔ 别改期望。

## 🔴 写断言时踩过的三个坑（都是「绿得没有意义」那一类）

1. **`v-if` / `v-for` 不在元素的 `props` 里。** `compileTemplate` 会把编译期指令
   （类型 7）**从 `props` 上摘掉**，所以 `dirExp(el, 'if')` 恒回 `null` —— 断言
   「这一块有 `v-if="snapshot"`」会**永远红**（或写成 `!dirExp(...)` 就永远绿）。
   判据来自另一个方向：`annotate(ast)` 一次性把**条件链与循环链**带下整棵树
   （`ctx.get(node).conds` / `.fors`），断言查那个。⚠️ 递归时⛔ 别对 FOR 节点自身再
   `rec` 一次 —— 真踩过一次 `Maximum call stack size exceeded`。
2. **拿源码正则断「代码里有没有 X」= 盲的：你自己的注释就在引那段代码。**
   本批的 M8 曾**假绿**：删掉 `e.target.open` 判断后断言照样通过，因为断言旁边那行
   注释里**写着** `e.target.open`。⇒ 断言前**必须先剥注释**（`scriptOf()` 剥 `<script setup>`
   的 `//` 与 `/* */`，`tplOf()` 剥模板的 `<!-- -->`）。
   这与 `tests/test_agent_css_scale.py::_strip_comments` 是同一条教训。
3. **`secs(` 的调用点在模板里，不在 `<script>` 里。** 拿 `scriptOf()` 的产物去
   `/secs\(/` 是一条**恒假**断言（脚本里只有 `import { secs } from …`）——
   断言写错方向会被读成「代码没接 `secs`」。**调用点判模板（`tplOf`）、`import` 判脚本**。

## 变异：怎么证明这些断言不是空的

本仓铁律：**没红的用例是空用例**。**2026-09-28 起七份变异全部进了仓**（`trace_struct_check.js`
是**唯一没有**的那份）：各检查文件顶部
自带一份 `const MUTATIONS = [...]`，由本目录的 **`mutate.js`**（对照 `scripts/mutate.py` 写）
跑 —— `node checks/mutate.js checks/<检查>.js`。

手法一律是：读真文件 → 改一处 → 跑检查 → 期望红 → **立刻**还原 → 收尾逐字节校验。
⛔ **绝不 `git checkout`**、⛔ **绝不用 `/tmp` 副本**（见 §0 的代价：`bulkhead.py` 曾因
一次还原失败把**变异后的文本**永久留在工作区，长得像「有人改过这行」）。

### `mutate.js` 的四条设计（⛔ 别"简化"掉）

1. **数据用 `@babel/parser` 抠字面量切片，⛔ 不 `require`** —— 检查是顶层脚本，
   `require` 会把断言跑一遍并 `process.exit`（对齐 py 侧「不 import 判据文件」的纪律）。
2. **三种标记都认**（`❌` / `🔴` / `✗`）。⚠️ 三种**都**要留着：2026-09-28 之前的检查
   打过 `❌` 与 `✗`，2026-09-29 起新写的一律 `🔴`。⛔ 只认其中几个 = 把其余几个的
   「红了」记成「空用例」——而**空用例与真缺陷在这份报告里长得一样**。
3. **两道防空操作闸**：① 编辑必须**真落地**（改后 ≠ 改前）；② 退出码非 0 **且**输出里
   至少一条不符行 —— 否则记「检查自己崩了」，⛔ **不是**「红了」（见下一节）。
4. **`red` 字段真判**（照 py 侧）：红了之后要求**点名的**那句在输出里；否则报
   **「红了，但红的不是这条」**。🔴 这一条第一次跑就抓出一条**声明过头**的老变异（见下）。

🔴 **`red` 抓到的第一条**（原来是 `/tmp` 的 `mut_portal_notify.py` 的 m9）：它叫
「铃铛挪到租户切换器之后」，实际改的却是模块门 `v-if` ⇒ 它声明的两条 red 里
**顺序那条永远红不了**（顺序判据看下标，与门无关）。旧驱动用
`any(expect in n for n in names)` 判，「随便哪条红了就算过」⇒ **看不见**。
⇒ m9 只留门控那条，**新补 m9b** 真挪位置（字节级字面量）。

### 🔴 两条「red 够不着」的形态（写 `red` 时先想清楚）

- **被守卫包住的断言**：`taskcard_replayable` 的 M3/M4 想打「⛔ 不可撤销不许出现在幂等
  那一支里」，但那条断言坐在 `if (branches.length === 2)` 里，而这两条变异各自都把支数
  打到 1 ⇒ **先红的是「说明段有两个 `<template>` 支」**。⛔ 别把 red 改成「更贴切」的那句
  —— 那会落进「红了但红的不是这条」。要够到内层断言必须**保住守卫前提**（于是新补了 M6）。
- **删掉整个 `if` 让变量恒为 `null`**：`step2b` 的 M15 原 red 写「没有裸赋值」，而它只找
  `IfStatement` ⇒ 删掉整个 `if` 后它**找不到东西**、恒真 ⇒ 够不着。先红的其实是
  「写入在 `!== undefined` 守卫内」。

### 🔴🔴 变异装置**自己**的空用例（2026-09-28 真踩）

`task_trace_struct_check.js` 的 M2 第一版在 python 里用 `rest[k-6]` **猜**轮次 div 的收尾
距离（实际跨 23 行）⇒ `StopIteration` ⇒ **副本文件压根没写出来** ⇒ 检查「读不到文件」
照样非 0 退出 ⇒ 被驱动记成「✅ 红了」。**崩溃与「变异被抓住」在退出码上长得一样。**
⇒ 驱动里两条硬闸：① 副本必须**存在且与基线不同**（比的是 **card+store 那一对**，
⛔ 不是单比 card —— 只改 store 的变异按设计 card 就是基线）；
② 输出里**至少有一条 `🔴` 不符**，否则算「检查自己崩了」。
🆕 顺带一条：**用 `next(...)` 猜距离的地方一律改成数深度**（`<div` 与 `</div>` 计数归零）。

### `step2b` 的 M2 / M3（2026-09-28 重验，期望值 6→5 之后）

被改文件：`src/components/AgentConfigPanel.vue`（下面 `i` = `      <!-- ══ 分组 2b · 外部能力包`
在文件里的下标，块以 `      </details>\n\n` 收尾）。

| 变异 | 手法 | 结果 |
|---|---|---|
| **M2 删掉整个新组** | 删 `[i, 首个 </details>\n\n]` | ✅ 红 4 条：组数(=4) · 有「外部能力包」组 · 紧跟「技能」之后 · 提取器取到了那个 details |
| **M3-旧 前插占位组** | 在 `i` 前插一个 `<details class="cfg-grp">占位组</details>` | ⚠️ 红 2 条：**组数(=6) + 顺序** —— 见下方纠正 |
| **M3-新 交换两组先后** | 把「技能」组整块与「分组 2b」整块（含注释）**对调** | ✅ **恰好红 1 条**：`它紧跟「技能」之后（技能 #2、外部 #1）` |

🔴 **一条纠正**（设计稿 `verification-harness-design.md` §5 的原文在这儿是错的）：
§5 写「M3 的注释那句『只破顺序，不破组数』在 5 组下依然成立（插入占位组仍是 6 ⇒ 破的是顺序）」。
**实测不成立** —— 期望值是 5 时，插占位组得 6 ⇒ **组数那条断言也红**，于是它**不再隔离**
顺序断言（这正是它当初被写成「插占位」的**相反**理由：那时期望是 6，插占位恰好保住 6）。
⇒ 能**单独**证明「顺序断言非空」的变异是**交换两组**（组数恒为 5，只翻次序）。
顺序断言的判定力**由 M3-新单独背书**，别再退回插占位那种形态。

**还原后复跑**：51 条全绿 · 被改文件逐字节还原 ✅。

## 登记为债务（⛔ 别当「已经做完了」）

- ✅ **2026-09-28 收编完成**：js 侧 `MUTATIONS` 共 **89 条**已内联
  （`step2b` 20 · `step5` 9 · `task_trace` 9 · `taskcard_replayable` 6 ·
  `task_end_truthfulness` 20 · `taskcard_await_progress` 5 · `chatview_fold` 20），
  由 `mutate.js` 跑，**每条都命中自己点名的 red**。py 侧那 9 个历史驱动
  （含 `bh_mutate` / `mut_snapshot` / `mut_await` / `mut_notice` / 两个 alembic）
  也一并内联进各自判据文件了（共 122 条）⇒ 见 `docs/verification-harness-design.md` §9。
- ⛔ **只剩一处**：py 侧的 `/tmp/write_tools_mutate.py`（18 条）**还没内联**
  —— 但 2026-09-28 现查它**仍在**（8457 字节，形状恰好就是通用器要的 5 元组）
  ⇒ 那是一次**纯搬运**，⛔ 别当成「要从设计稿表格反推」。
- ⚠️ **改检查的断言 ⇒ 必须重跑它的 `MUTATIONS`**：这条尤其针对
  **锚点（原文串）**—— 检查里的原文串同时是变异数据的锚点，改一处会**同时**动两边。
  `mutate.js` 会报「一次都没出现」（⛔ 不是静默 no-op，这是它存在的理由之一）。
- ⚠️ **锚点别写死构建产物名**：`agent-dist/index.html` 的 `js/index.<hash>.js`
  每次 build 都换名 ⇒ 锚点要**插一段**（`'/agent-dist/js/index.' → '/agent-dist/js/index.NOPE-'`）
  而不是整体替换，否则 build 一次就烂。
- ⚠️ **锚点必须跨行照抄真文件**：`step2b` 的 M13 原写成一行，而真文件里那行是**折行**的
  ⇒ 命中 0 次。从编辑器里"看起来是一行"不等于文件里是一行。
- ⚠️ **写变异串的人注意**：把一段原文改成另一段时，必须确认原文在目标文件里**恰好出现一次**。
  这是本仓 `false-green-test-traps` 第 21 条（*改到别处的同一段文本 ⇒ 红了却读成本条有效*）。
  `scripts/mutate.py` 用 `count(old) == 1` 机械地守住了它；**`mutate.js` 同口径**。
- ⚠️ `taskcard_replayable_check.js` **没有 argv 覆盖开关**（判据写死读真文件）：
  它是从 `/tmp` 搬进来时**去硬化**的结果（原版写死本机绝对路径，在 CI / 别人机器上必炸）。
  `task_trace_struct_check.js` 仍保留 `<card副本> <store副本>` 那个开关，但 `mutate.js`
  **按设计不用它**（装置不该靠被改对象自带的旁路）。
