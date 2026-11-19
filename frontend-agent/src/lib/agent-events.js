/* SSE 事件的**前端一侧契约**：stage 词表 + 契约版本 + 「这一帧我认得吗」。
 *
 * ## 为什么单抠一个模块（而不是写在 `ChatView.vue` 里）
 *
 * 抠出来才有**执行判据**。留在 `ChatView.vue` 的 `<script setup>` 里，检查脚本只能读
 * 源码文本 —— 答不出「服务端多了一帧会怎样」，而那正是本模块唯一要回答的问题。
 * 现在 `checks/agentevent_struct_check.js` 能真的求值 `frameIssue()` 并按帧问它。
 *
 * ## 三条不变式（与后端 `src/octoever/agent/events.py` 逐字对应）
 *
 * 1. `STAGES` **必须与后端那份相等**（检查脚本会去 parse 那个 `.py` 文件来比）。
 *    后端加了 stage 而这里没跟 ⇒ 那一帧被**静默丢掉**：界面照常转，只是少一块内容，
 *    而且**没有任何东西会报错**。轮级事件（路线图批 2/3）撞的就是这一条。
 * 2. 每个 stage **只有两种去处**：有人处理（`HANDLED`），或者**明确登记为不消费**
 *    （`IGNORED`）。⛔ 没有第三种 —— 「忘了写」与「有意不管」在行为上都是"什么都不做"，
 *    所以必须在这里被区分开，否则下一次加 stage 的人无从知道自己漏了。
 * 3. `CONTRACT_VERSION` 与后端同步；对不上**如实说出来**，不假装能解。
 *
 * ⚠️ 本模块 **不引用 `import.meta`**（也不 `import` 任何东西）：检查脚本用
 * `new Function(源码)` 求值它，`import.meta` 在那里是不存在的语法上下文。
 */
/* ⚠️ **版本史**：1 = 批 4 定稿；2 = 批 10（`tool_result` 多了 `attempts`）；
   3 = 批 9（`round_start` 多了 `omitted`）；
   🆕 **4 = 批 ⑦**（`round_start` / `round_end` **各**多了 `step` / `steps` —— 轮级**流程步号**）。
   🆕 **5 = S10b-B2**（`done` 多了 `charts` = 服务端建好的 ECharts option 列表）。
   前端**照收不解析**（只把 `m.charts` 交给 `v-chart`），`<5` 的服务端不发这个键
   ⇒ 围栏按源码显示（旧服务端，不是错误）。
   🔴 加键也算改形状（后端 `events.py` 那条不变式 2 逐字写着）—— 因为前端要能**按版本**
   决定怎么解，而不是靠"能不能读到某个键"去猜。
   ⚠️ 本屏目前**还没消费** `attempts`（= 这次调用实际尝试了几次）；
   `attempts > 1` 才是"重试过"，而**老帧里没有这个键 ⇒ 那是"未知"，不是"没重试"**。
   接它的时候（`ChatView.tool_result`）⛔ 别用 `evt.attempts || 1` 兜底：
   那会把"未知"画成"确实只试了一次"（与 trace 里"缺键 = 未知"同一条纪律）。
   ⚠️ 本屏同样**还没消费** `omitted`（= 到这一轮为止本 run 累计省略了几条工具结果）
   —— 与 `attempts` 同一个处境：值在帧里，屏幕先用不上（那是上下文预算那一批的事）。
   ✅ **`step` / `steps`（批 ⑦）已经消费了** —— 它们是 `round_start` / `round_end`
   唯一被读的键，处置见下面 `HANDLED` 那两条与 `ChatView` 的 `round_start`。
   🆕 **6 = 子智能体进度**（新增 stage `subagent_progress`）。子运行期间父流原本一片
   沉默（最长 ~90s），界面上就是一行工具调用卡着，看起来像死掉 ⇒ 现在服务端只转发
   三档（第几轮 / 正在调什么 / 调完没成），前端把它挂在**父层那一行**的 `idx` 上。
   `<6` 的服务端不发这一帧 ⇒ 只是没有进度行，不是错误。
   🆕 **7 = 并行派发**（`subagent_progress` 多了**可选**键 `sub` = 第几个子运行，1 起）。
   ⚠️ 单发那条路径**不发** `sub`（帧与 6 逐字节相同）⇒ 拿到 `undefined` 就按单路处理，
   ⛔ 别 `|| 1` 兜底成「第一个」：那会把「这个服务端/这个工具只有一路」说成「这是第 1 路」
   （与 `attempts` 那条"缺键 = 未知"同一条纪律）。
   🆕 **8 = 研判图谱**（新增 stage `entity_graph`，P2-①）。三档 `phase`：`start` / `step` /
   `done`；**只有 `done` 帧里有 `graph`**，且 `legend` 也只在那一帧（后端从 `query_started`
   攒下来的）—— 图例缺了 ⇒ 点全画成中性灰、关系名退回 kind 原文，而图仍然画得出来。
   ⚠️ 这一档走的是**子智能体那条通道**（`_SUBAGENT_EVENT_SINK`），帧里只多一个 `idx`。 */
export const CONTRACT_VERSION = 8

/* ⚠️ 顺序与后端 `events.py::STAGES` 保持一致（内容相等才是判据，顺序只是让人眼好对）。 */
export const STAGES = [
  'task',
  'llm_delta',
  'think',
  'round_start',
  'round_end',
  'tool_call',
  'tool_result',
  'subagent_progress',
  'entity_graph',
  'done',
  'paused',
  'error',
]

/* 本屏**有处理体**的 stage（名单是 `ChatView.vue` 里 `HANDLERS` 那个对象字面量的键，
   检查脚本两边都比）。⛔ 往这里加名字而 `ChatView` 没加处理体 = 帧照旧被丢。 */
export const HANDLED = [
  'task',
  'llm_delta',
  'think',
  'tool_call',
  'tool_result',
  'done',
  'paused',
  'error',
  /* 🆕 批 ⑦：轮级两帧从 `IGNORED` **搬到了这里**。
     🔴 **只读 `step` / `steps`**（这一轮挂在流程的哪一步 / 共几步），
     其余轮级数字（耗时 / 用量 / 金额）**仍然只走 `done.rounds`** ——
     那是与刷新之后走 REST 的**同一份**，从帧里再攒一遍就是"同一屏两种口径"。
     ⚠️ 搬家的理由：那一对键**只有这两帧有**。`done.rounds` 要等流结束才到，
     在它到之前步号没有任何别的来源 ⇒ 想"跑着的时候就看见第几步"就只能接这两帧。
     旧注释里那句「本屏不按帧攒轮次」针对的是**数字**，那条红线没变，变的是
     它不该把**只此一处**的步号一起挡在门外。

     ⚠️ **摆在末尾而不是插回 `STAGES` 那个位置**是有意的：一旦两个数组逐字同序，
     `checks/agentevent_struct_check.js` 里那几条**改源码文本**的变异（T1 / T3）
     就找不到唯一锚点了（实测：预检报「出现了 2 次」与「一次都没出现」）。
     🔴 这条相等只是**集合**相等（检查里比的是 `.sort()` 之后），顺序不参与判据
     ⇒ 摆哪儿都不影响正确性，但**摆末尾能让锚点继续唯一**。⛔ 别为了"看着整齐"
     把它挪回 `round_end` 后面 —— 那会当场弄坏两条变异。 */
  'round_start',
  'round_end',
  /* 🆕 6：子智能体进度 —— 与 `round_start` / `round_end` 同理**必须处理**，
     不能登记成"有意不消费"：不接它的话，子运行那 90 秒里界面又是一行卡着，
     而这正是本批要修的那件事（`ChatView` 把它挂到父层那一行的 `subagent` 文案上）。 */
  'subagent_progress',
  /* 🆕 8：研判图谱。不接它 ⇒ 工具跑完只在工具卡上写"已完成"，**图哪里都不出现**
     （而流是绿的、后端也确实把整张图发出来了）。同 `subagent_progress` 的道理：
     它必须进 `HANDLED`，⛔ 登记成"有意不消费"。 */
  'entity_graph',
]

/* **有意不消费**的 stage，值写明理由 —— 这张小表是本模块存在的意义：
   它把"我们想过了，决定不管"与"我们根本不知道有这一帧"分开。
   🆕 **批 ⑦ 起它是空的**：`round_start` / `round_end` 是最后两个登记项，
   它们搬进 `HANDLED` 了（理由见上）。🔴 **这不是把这个机制删掉** ——
   表还在、`frameIssue` 里那条早退还在、检查里那几条判据还在
   （「每个 stage 都有去处」现在是靠 `HANDLED` 覆盖满来成立的），
   ⇒ 下次有人加一帧又决定不消费时，落点仍然是这里、仍然要写理由。
   ⛔ **别顺手把表删成"没有 IGNORED 这个概念"**：那样「忘了写」与「有意不管」
   又会变回同一种东西（本模块开篇不变式 2）。 */
export const IGNORED = {}

/* 一次会话里每条提示只报一次 —— 不认识的帧可能是**每次流都来一遍**的
   （服务端加了新 stage 就是这样），逐帧 console 会把控制台刷满，
   而刷满的后果是**没人再看它**。 */
const _said = {}

function _warn(msg) {
  if (_said[msg]) return
  _said[msg] = true
  /* ⚠️ 这里刻意用 `console.warn` 而不是"静默"：本仓这一半前端没有 dev/prod 开关
     （全仓 `import.meta` 零命中），而"静默丢掉一帧"正是本批要消灭的那件事。 */
  if (typeof console !== 'undefined' && console.warn) {
    console.warn('[agent 事件契约] ' + msg)
  }
}

/**
 * 这一帧有没有问题？没问题返回 `null`，有问题返回**给人看的一句话**。
 *
 * 调用方（`ChatView.handleEvent`）负责把它送去 `console.warn`；本函数只做判断，
 * 这样它才是可求值的纯函数。
 *
 * 三种返回：
 * - 不认识的 stage ⇒ 一句话（**这是本模块的主要用途**）
 * - 登记在 `IGNORED` 里的 stage ⇒ `null`（有意不消费，不是异常）
 * - 认识的 stage 但版本对不上 ⇒ 一句话
 */
export function frameIssue(evt) {
  const stage = evt && evt.stage
  if (!stage || STAGES.indexOf(stage) < 0) {
    return '收到不认识的 stage「' + String(stage) + '」—— 这一屏比服务端旧（或服务端刚加了新帧），'
      + '它会被丢掉且没有任何提示'
  }
  /* ⚠️ 自批 ⑦ 起 `IGNORED` 是空的 ⇒ 这一行**今天永远不会命中**。
     🔴 **但它不能删**：删了以后「不消费的帧不报版本」这条口径就没有落点了，
     而下次真有人登记一帧时，他会照着周围写 —— 周围没写，他就大概率漏掉。
     （同一条纪律的先例：本仓「缺键 = 未知」那几处保留的 `if`。） */
  if (IGNORED[stage]) return null
  const v = evt.v
  if (v !== CONTRACT_VERSION) {
    return 'stage「' + stage + '」' + (v === undefined || v === null
      ? '**没有**契约版本字段（服务端比这一屏旧？）'
      : '的契约版本是 ' + String(v) + '，本屏认的是 ' + CONTRACT_VERSION)
      + ' —— 帧仍按本屏的口径解，字段可能对不上'
  }
  return null
}

/** 把一句话报到控制台（同一条只报一次）。`ChatView` 拿到 `frameIssue` 的结果后调它。 */
export function reportFrameIssue(msg) {
  if (msg) _warn(msg)
}
