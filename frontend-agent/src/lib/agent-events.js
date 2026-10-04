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
   3 = 批 9（`round_start` 多了 `omitted`）。
   🔴 加键也算改形状（后端 `events.py` 那条不变式 2 逐字写着）—— 因为前端要能**按版本**
   决定怎么解，而不是靠"能不能读到某个键"去猜。
   ⚠️ 本屏目前**还没消费** `attempts`（= 这次调用实际尝试了几次）；
   `attempts > 1` 才是"重试过"，而**老帧里没有这个键 ⇒ 那是"未知"，不是"没重试"**。
   接它的时候（`ChatView.tool_result`）⛔ 别用 `evt.attempts || 1` 兜底：
   那会把"未知"画成"确实只试了一次"（与 trace 里"缺键 = 未知"同一条纪律）。
   ⚠️ 本屏同样**还没消费** `omitted`（= 到这一轮为止本 run 累计省略了几条工具结果），
   理由见下面 `IGNORED.round_start` —— 与 `attempts` 同一个处境：值在帧里，屏幕先用不上。 */
export const CONTRACT_VERSION = 3

/* ⚠️ 顺序与后端 `events.py::STAGES` 保持一致（内容相等才是判据，顺序只是让人眼好对）。 */
export const STAGES = [
  'task',
  'llm_delta',
  'think',
  'round_start',
  'round_end',
  'tool_call',
  'tool_result',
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
]

/* **有意不消费**的 stage，值写明理由 —— 这张小表是本模块存在的意义：
   它把"我们想过了，决定不管"与"我们根本不知道有这一帧"分开。 */
export const IGNORED = {
  round_start: '轮级起点：本屏不按帧攒轮次 —— 每轮的耗时/用量统一取自 `done.rounds`（与刷新后走 REST 的那一份同形，免得同一屏两种口径）',
  round_end: '轮级终点：本屏同样不消费；轮级的数字走 `done.rounds`，不从这一对帧里攒',
}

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
