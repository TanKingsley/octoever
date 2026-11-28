<template>
  <div class="chat-wrap" :class="{ 'with-trace': showTrace }">
    <div class="chat-col">
      <!-- 🔴 右上角原来贴着一串「本空间可用能力：<code>…</code>」（`app.tools` 逐个渲成
           `labelOf` 的名字），**2026-09-26 由用户点掉，⛔ 别再加回来**：
           十来枚工具名挤在窄栏里既读不出重点，也不是给人照单核对的清单 ——
           要核「这个空间到底开了什么」，权威面是「可用能力」屏（`ToolsView`），
           那里每项还带启停开关与说明；左栏配置面（admin+）另有同一份。
           ⚠️ 这里**不能**贴一份静态的清单副本：它会随平台加工具**静默腐烂**。
           ⇒ 判据：**这一屏只留名字**（`h2`），工具面留给工具屏。那名字底下原本还有
           一句副标题（「一句话说清你要什么…」），**2026-10-05 由用户点掉，⛔ 别再加回来**。
           ⚠️ 它撤得干净，是因为它**有两个消费者**：CSS（`.chat-head p`，`agent.css`）
           与跨屏那条判据里「对话」那一项（`agentstats_struct_check.js` 的 `INTRO_P`）——
           两处**同批撤了**。只删模板会留下两处没有消费者的、会腐烂的描述。
           ⚠️ 下方的「没有可用能力」告警条（`.chat-banner.warn`）**不在此列、必须留** ——
           那是**反常**态（工具集为空 ⇒ 会退化成普通对话），与"清单太长"是两回事。 -->
      <div class="chat-head">
        <div>
          <h2>智能调度</h2>
        </div>
      </div>

      <!-- ── 告警条（就地，**不弹 toast**）────────────────────────────────
           爬虫/提取的既定口径：判据是「用户是否需据此改变行为」—— 这两条都需要，
           所以它们常驻在对话上方，而不是 3 秒后自己消失。 -->
      <!-- 🔴 **「没读到」与「确实没有」必须分成两条**（`stores/app.js` 的 `toolsFailed`
           那段有完整交代）：合成一条的话，一次网络抖动会被渲染成"该空间未开通模块"
           —— 那是个**假结论**，而它的处置（去空间管理里翻开关）与真因（重试）
           **方向正好相反**。 -->
      <div v-if="app.toolsFailed" class="chat-banner warn">
        <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
        <div>
          <b>工具清单没读到</b> —— 这不代表本空间没有可用能力。<br>
          <span style="opacity:.85">刷新页面重试；一直读不到就检查网络或稍后再试。</span>
        </div>
      </div>
      <div v-else-if="noTools" class="chat-banner warn">
        <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
        <div>
          <b>当前空间没有可作为工具的能力</b>，智能调度会退化成普通对话 ——
          它<strong>查不到你的数据</strong>，只能凭已有知识回答。<br>
          <!-- ⚠️ 这一支只在**读成功且确实为空**时才渲染，而服务端的 `note` 由
               `agent/tools.py::empty_toolset_reason` 生成、**五个出口全带话** ⇒
               这句兜底实际上到不了。留着只为"后端某天忘了给 note"时不出现空白。 -->
          <span style="opacity:.85">{{ app.toolsNote || '服务端没有给出原因。' }}</span>
        </div>
      </div>

      <!-- 🔴 消息列外面这层 `.msg-area` **只为给「回到最新」那颗按钮当定位上下文**
           （`position:relative`）。⛔ 别把按钮直接放进 `.msg-list`：那是**滚动容器**，
           一个 `position:absolute` 的孩子会跟着内容一起滚走；挂到 `.chat-col` 上又得
           按 composer 的高度算偏移，而 composer 会随 textarea 长高（`autoGrow`）
           ⇒ 那个偏移是**活的**。
           ⚠️ 内层缩进**刻意不动**（挪一遍是 167 行纯空白的 diff，而结构检查读的是
           `loc.source`，改缩进有可能动到跨行文本节点）—— 这一层不参与任何样式。
           ⚠️ 滚动监听走模板上的 `@scroll.passive`，⛔ 不手写 add/removeEventListener：
           少一个卸载分支就多一处"卸载后还在跑"的静默泄漏（本文件已在 `stopPresence`
           那里为同类问题踩过一次）。 -->
      <div class="msg-area">
      <!-- ══ 🆕 悬停问句条（2026-10-07）════════════════════════════════════════
           用户报的原话：「有时候回答内容一旦很长，用户问题我得往上不停去找」
           ⇒ 一条长回答往上滚到**自己那一问已经看不见**时，把那一问钉在消息区上沿；
           继续往上滚过上一问 ⇒ 条上换成上一问。
           🔴🆕 反过来也成立（当天第二句）：**问题还看得见时，一条都不钉** ——
           判据（两件都要）全在 `syncPinnedQ`：那一问自己滚出去了 **且** 视口里
           没有别的问句露着头。
           🔴 挂 `.msg-area` 这一层（`position:relative`），与「回到最新」同一层：
           ⛔ 放进 `.msg-list`（滚动容器）会**跟着内容一起滚走** —— 那颗按钮踩过这个坑。
           ⛔ 显隐走 `v-show` 而**不是** `v-if`：滚动中它会反复出现/消失，`v-if` 每次
           挂载都要插一节 DOM ⇒ 上沿那条的高度在**挂卸之间跳**，而用户正在读的字会跟着抖。
           🔴 整条**可点**：点一下回到那一问（走既有 `locateTurn` —— 居中 + 闪一下）。
           ⛔ 不为它新增 `Icons` 键（那套有"逐字同形 + 一键一义"的契约，为这一枚不划算）。 -->
      <button v-show="pinnedQ" class="pinned-q" @click="jumpToQuestion"
              :title="pinnedQ + '（点一下回到这一问）'">
        <span class="pq-mark">问</span>
        <span class="pq-text">{{ pinnedQ }}</span>
      </button>
      <div class="msg-list" ref="listEl" @scroll.passive="onListScroll">
        <!-- 空态：给三条**多跳 / 跨源**的示例 —— 这正是本模块相对数据问答的不可替代性，
             单跳问题不该往这里引（R1：与数据问答重叠是最大的产品风险）。 -->
        <div v-if="!messages.length" class="empty-fill">
          <div class="empty-ico" v-html="Icons.sparkle"></div>
          <div class="eh">丢一句话，我来拆解</div>
          <div class="es">我会自己判断该查业务库、该翻文档，还是两边都要；需要多步就自己串起来，最后给你一个合成的答案。</div>
          <div class="samples">
            <div v-for="(s, i) in SAMPLES" :key="i" class="sample" @click="fill(s.q)">
              <b>{{ s.t }}</b>{{ s.q }}
            </div>
          </div>
          <!-- 🆕 2026-11-27（客户侧可用性批）：新空间第一眼只有一句"丢一句话"和三个示例，
               客户不知道接下来会**发生什么**（右栏是什么？结果去哪拿？）。三步写在这
               用客户的话说一遍，⛔ 不出现 trace / 工具 / SQL 这类词。 -->
          <div class="hero-steps">
            <div class="hs">
              <span class="hs-n">1</span>
              <span class="hs-k">问一句</span>
              <span class="hs-d">像跟同事说话那样问，不用管表名和字段。</span>
            </div>
            <div class="hs">
              <span class="hs-n">2</span>
              <span class="hs-k">边做边看</span>
              <!-- 🔴 ⛔ 别写「右栏」：≤1080px 右栏默认收起（是整屏浮层），窄屏上那句话
                   指的东西根本不在屏上。写成"点开就能看"，两种版式都成立。 -->
              <span class="hs-d">它查了什么、结论从哪来，都留了痕迹，点开就能看。</span>
            </div>
            <div class="hs">
              <span class="hs-n">3</span>
              <span class="hs-k">结果落地</span>
              <span class="hs-d">要表格就让它导出，成品在「文件」屏下载。</span>
            </div>
          </div>
        </div>

        <!-- `data-mi` = 这一条在 `messages` 里的下标，**只给右栏的「定位」用**
             （见 `locateTurn`）。用它而不是轮次 id：实时那一轮没有 id。 -->
        <!-- 🆕 `.xref` = 右栏悬停的那一轮（或这里正悬停的这一条）。底色走 accent-light，
             ⛔ 不描边：描边会改变盒子尺寸，长会话滚动时会看到一行在抖。 -->
        <div v-for="(m, i) in messages" :key="i" class="msg"
             :class="[m.role, { xref: hoverMi === i }]" :data-mi="i"
             @mouseenter="hoverMi = i" @mouseleave="hoverMi = -1">
          <!-- 两侧头像：**人是人、机器是机器**。⚠️ 用户侧这里曾用过 `Icons.doc` ——
               `doc` 在本产品里是「知识库」的意思（门户顶栏 `/docs` 那个入口），
               2026-09-29 换成 `user`。原因与取舍写在 `components/icons.js` 那两颗键上。 -->
          <div class="msg-avatar" v-if="m.role === 'user'"><span v-html="Icons.user"></span></div>
          <div class="msg-avatar" v-else><span v-html="Icons.robot"></span></div>

          <div class="msg-body" v-if="m.role === 'user'">{{ m.text }}</div>

          <div class="msg-body" v-else>
            <!-- 平台说明（`think` 事件 / `done.note`）。🔴 与下面的「模型思考」**必须分开**：
                 这里装的是**平台的话**（"当前空间没有可用的工具""任务已暂停"），
                 那边是**模型的话**。合成一个框就等于把平台的话冒充成模型的思考。
                 ⚠️ 2026-09-24 之前两者共用 `m.thinking` —— 当时 `llm_delta.reasoning`
                 恒空，这个字段事实上只装平台说明，所以问题不存在；现在它真的有内容了，
                 不拆就会混流。 -->
            <div v-if="m.notes" class="chat-banner warn" style="margin:0 0 10px;">
              <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
              <div>{{ m.notes }}</div>
            </div>

            <!-- 模型思考 = deepseek 的 `reasoning_content`，经 `llm_delta.reasoning` 实时推来。
                 🆕 2026-09-29 起是**三态**（与下面过程卡共用 `busy()`，见 `thinkOpen`）：
                 正在跑 ⇒ 展开（「边跑边看」那条理由**只对跑的时候成立**，所以这不是翻案）；
                 跑完且全绿 ⇒ 收起成一行、信号是**字数**；有失败 / 未得出结论 / 报错 ⇒
                 保持展开；**用户手动点过之后永久听他的**。 -->
            <details v-if="m.thinking" class="think-box" :open="thinkOpen(m)">
              <summary @click="m.thinkOpen = !thinkOpen(m)">
                <!-- 🔴 2026-10-06 用户报「机器人的 icon 和文字没有水平/垂直居中」——
                     与 `.new-conv`（2026-10-06 修过）**同一个病**：`I()` 生成的 svg 自带
                     **行内** `width:18px;height:18px`，行内样式打得过任何不带 `!important`
                     的选择器 ⇒ 那个写在 span 上的 13px 是**假的**，svg 照样 18px、
                     从 13px 的盒底溢出去 5px（flex 行里盒子居中、里面的画偏下）。
                     ⇒ 尺寸挪进 CSS（`.think-ico svg`，带 `!important`），span 只留
                     「hug 住 svg」这一件事。⛔ 别把行内宽高写回来（同 `conversationlist_struct_check.js` 的 Ⓨ6）。 -->
                <span v-html="Icons.robot" class="think-ico"></span>
                模型思考
                <!-- ⚠️ 这个字数**只在收起态**出现：它的用途就是补上「折叠着 = 没人展开」
                     时缺的那个量。生成中常显会跟着涨字，那是噪音。
                     ⚠️ 它**不**带 `margin-left:auto` —— 那个位置留给下面 `.think-live`
                     的「生成中…」（两个 `auto` 会平分空白）。 -->
                <span v-if="!thinkOpen(m)" class="think-n">约 {{ m.thinking.length }} 字</span>
                <span v-if="m.streaming" class="think-live">生成中…</span>
              </summary>
              <div class="think-body">{{ m.thinking }}</div>
            </details>

            <!-- 🔴 历史轮次的思考**看不到**，这是**已知缺口的显式说明**，不是占位符。
                 思考只走 SSE（`trace` / `done` 都不带它、服务端不落库）⇒ 刷新后 `restore()`
                 拿不到。⛔ 别为了"界面干净"删掉这一行：删了之后"这一轮模型没思考"与
                 "思考没留存"在界面上长得一模一样，而前者不是事实 —— 那是在编造。 -->
            <div v-else-if="m.restored" class="think-gap">
              这一轮的模型思考看不到 —— 它只在实时生成时推送，服务端不落库（刷新即失）。
            </div>

            <!-- 过程卡：工具调用轨迹。`tool_call` 只有入参摘要、`tool_result` 只有一句结论
                 —— 后端**不推全文**（防淹没），所以这里也没有正文区。

                 🆕 2026-09-29：**每张卡自己是一个 `<details>`**（用户从两版预览里选定的形状）。
                 折叠的标题行**就是**原来那行 head ⇒ 收起后仍是**一行一个工具、按时序平铺**，
                 「这一轮用了哪几个工具」不丢；省掉的是每条调用的 `args` + `summary`（那才是
                 体积大头）。空 `procs` 时 `v-for` 零次迭代 ⇒ 什么也不渲染，不需要额外 `v-if`。
                 ⛔ **别把 N 张卡合进一个 `<details>` 收成「过程 · N 次调用 · 3.2s」一行**：那是
                 用户明确否掉的另一版（点开前看不见用了哪几个工具）。也别按轮分组 ——
                 `docs/prototype/agent-cockpit.html` 有一条「过程卡按时序平铺」的红线。

                 ⚠️ `class="proc"` 必须挂在这个 `<details>` **自己**身上：`.proc>summary` 是
                 **子**选择器，中间套一层 wrapper 会让它**静默不匹配**（行尾三角与缩进一起
                 消失）而构建全绿。
                 🔴 `@click` 挂 `<summary>`、⛔ **不挂 `<details>`**：挂 details 会连**正文区**
                 冒泡上来的点击一起收（用户在展开的卡里点 `args` 选文字 ⇒ 卡自己收起来）。
                 浏览器的开合激活行为本来只在 summary 上，监听器必须与它同层。
                 处理函数**取反、⛔ 不读 DOM** —— 理由见 `procOpen` 上方那段。 -->
            <details v-for="p in m.procs" :key="p.idx" class="proc" :open="procOpen(m, p)">
              <summary class="proc-head" @click="p.open = !procOpen(m, p)">
                <!-- 🆕 2026-10-06：状态那两颗换成**圈 + 勾 / 圈 + 叉**（`checkCircle` /
                     `closeCircle`）—— 这里的勾是**只读状态**（"这一步跑完了"），
                     ⛔ 与四颗按钮上那颗裸勾（「点我确认」）不是一件事，见 icons.js 那段。
                     🔴 失败那一侧**必须一起换**：同一行里成功带圈、失败裸着，像没改完。 -->
                <span v-if="p.status === 'running'" class="spin"></span>
                <span v-else-if="p.status === 'ok'" class="tick" v-html="Icons.checkCircle"></span>
                <span v-else class="cross" v-html="Icons.closeCircle"></span>
                <span class="nm">{{ labelOf(p.tool) }}</span>
                <span>{{ p.status === 'running' ? '调用中…' : p.status === 'ok' ? '已完成' : '失败' }}</span>
                <!-- 🆕 子智能体进度：子运行期间那一行最长会停 ~90s，没有这句就像卡死。
                     文案由 `subagent_progress` 处理体维护，`tool_result` 到达时清空。 -->
                <span v-if="p.subagent" class="sub">{{ p.subagent }}</span>
                <!-- 🆕 批 10：平台**自动重试过**才显示，且要说清"最后一次成没成"。
                     🔴 判据是 `p.attempts > 1`，⛔ **不是** `p.attempts` 有值就显示
                     （attempts=1 是常态，每次都显示等于把噪声当信息）。
                     ⚠️ 缺键 = **未知**（本行上线前的历史记录里没有这个键）⇒ 一个字都不显示，
                     ⛔ 别 `|| 1` 兜底成"没重试"：那是把不知道说成知道。 -->
                <span class="rt" v-if="p.attempts > 1">重试 {{ p.attempts - 1 }} 次</span>
                <span class="ms" v-if="p.ms">{{ secs(p.ms) }}</span>
              </summary>
              <div v-if="p.args" class="proc-args">{{ p.args }}</div>
              <div v-if="p.summary" class="proc-sum" :class="{ fail: p.status === 'fail' }">{{ p.summary }}</div>
            </details>

            <!-- 🆕 P2-①（2026-11-15）：研判图谱**在对话里直接画**。
                 用户点「研判图谱」的意图是"看关系"，另开一屏会把答案和证据拆成两处
                 （用户明确否掉了"只给一个跳转链接"那一版）。
                 🔴 画法只有一份：`components/EntityGraphInline.vue` ⇒ 规格在
                 `lib/entity-graph-option.js`（与研判图谱页共用）。⛔ 在这里内联 option。
                 ✅ 图会**落库**（`agent_turns.graphs`）：本轮流由 SSE `entity_graph`
                 帧填 `m.eg`，刷新后由 `restore()` 从那一列重建 **同一个** `m.eg`
                 （两处共用 `egFromGraphRecord()`）⇒ ⛔ 别只接一处。 -->
            <EntityGraphInline v-if="m.eg" :graph="m.eg.graph" :legend="m.eg.legend"
                               :stats="m.eg.stats" :steps="m.eg.steps" :done="m.eg.done"
                               :termination="m.eg.termination" :question="m.eg.question || ''"
                               :payload="m.eg.payload || null"
                               :brief="m.eg.brief || ''" />

            <div v-if="m.answer || m.streaming" class="answer" :class="{ pending: !m.answer }">
              <!-- 🆕 `v-mermaid`（2026-10-23）：把正文里的 ```mermaid 围栏就地画成图，
                   并给每张图 PNG / SVG 下载。⛔ 它必须挂在**这一层**（`v-html` 的载体）：
                   指令扫的是这个元素的子节点，挂到外面那层 `.answer` 上就看不到刚被
                   `v-html` 换进来的代码块。实现与三条红线见 `lib/mermaid.js`。 -->
              <!-- 🆕 `v-chart`（2026-10-23）：把 ```chart 围栏就地画成图 + PNG 下载。
                   🔴 `m.charts` 是**服务端建好的 option**（`[{"src","option"}]`），
                   ⛔ 前端不重算（与导出侧同一份实现，见 `lib/chart.js` 模块头）。
                   流式期间它是空的 ⇒ 围栏先按源码显示，`done` 之后才变成图。 -->
              <div v-if="m.answer" class="md" v-html="render(m.answer)"
                   v-mermaid v-chart="m.charts"></div>
              <span v-else>正在思考…</span>
              <span v-if="m.streaming" class="caret"></span>
            </div>

            <!-- 🆕 「复制答案」（2026-09-27）。这一屏的产物（结论 / SQL）就是要被拿走
                 用的，此前**唯一**的拿法是用鼠标框选。复制的是**原始 markdown**
                 （`m.answer`），⛔ 不是渲染后的 DOM 文本 —— 后者会把代码块里的换行
                 与缩进吃掉，而 SQL 恰恰靠这两样。
                 ⚠️ 只在**流结束后**出现：流式期间正文还在长，那时复制到的是半截。
                 ⚠️ 反馈用按钮自己变绿（`m.copiedAt`），**不弹 toast** —— 判据是
                 「用户据此改变行为才弹」（`crawl-no-toast-policy` 那条既有口径），
                 而"复制成功"不需要任何人改行为。**失败**才弹（见 `copyAnswer`）。 -->
            <div v-if="m.answer && !m.streaming" class="tk-actions" style="margin-top:8px">
              <button class="tk-btn" @click="copyAnswer(m)"
                      :style="m.copiedAt ? 'color:var(--c-success);border-color:var(--c-success)' : ''">
                <span v-if="!m.copiedAt" v-html="Icons.copy"></span>{{ m.copiedAt ? '已复制' : '复制答案' }}
              </button>
            </div>

            <!-- ── 阶段 2：这一轮任务的**控制面** ────────────────────────────
                 ① 还在跑（`m.streaming`）⇒ 给「暂停 / 终止」两个按钮；
                 ② 已经停下来等人（`paused` / `waiting_human`）⇒ 交给 `TaskCard`
                   （恢复 / 批准 / 拒绝 / 终止的唯一实现，任务屏里也是它）。
                 🔴 按钮只在拿到 `task_id` 之后才出现 —— 那个 id 来自流**第一帧**
                 （`stage: "task"`）；没有它就只有「按问题原文去列表里猜是哪一条」
                 那种会认错行的写法，而认错行的代价是暂停掉别人的任务。 -->
            <div v-if="m.streaming && m.taskId && !m.controlPending" class="tk-actions" style="margin-top:10px">
              <!-- 🔴 与 `TaskCard.vue` **同一口径**：暂停 = `pause`（⏸），终止 = 方块/X。
                   两边各写一份，改一处必须跟着改另一处。 -->
              <button class="tk-btn" @click="pauseRun(m)"
                      title="请求暂停：执行体走到下一个检查点才停（工具在途时要等它返回）">
                <span v-html="Icons.pause"></span> 暂停
              </button>
              <button class="tk-btn danger" @click="stopRun(m)"
                      title="终止：立刻结束这一轮，不保留断点（与暂停不同，之后无法恢复）">
                <span v-html="Icons.close"></span> 终止
              </button>
            </div>
            <div v-if="m.controlPending" class="tk-note">
              {{ m.controlPending === 'pause' ? '已请求暂停' : '已请求终止' }}：执行体走到下一个检查点
              才会停 —— <strong>工具正在调用中时要等它自己返回</strong>
              （不可重放的工具没法假装没发生）。
            </div>

            <TaskCard v-if="m.task" :task="m.task" dense :show-question="false"
                      @changed="onTaskChanged" />

            <div v-if="m.unfinished" class="answer-foot">
              <span v-html="Icons.alert" style="width:13px;height:13px;flex-shrink:0;margin-top:2px;"></span>
              <span>{{ m.unfinished }}</span>
            </div>

            <div v-if="m.err" class="chat-banner err" style="margin:0;">
              <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
              <div>{{ m.err }}</div>
            </div>

            <div v-if="m.meta" class="answer-meta">
              <span>{{ m.meta.iters }} 轮</span>
              <span>{{ secs(m.meta.total_elapsed_ms) }}</span>
              <span v-if="m.meta.trace && m.meta.trace.length">工具 {{ m.meta.trace.length }} 次</span>
              <span v-else>未调用工具</span>
            </div>
          </div>
        </div>
      </div>
        <!-- ══ 「回到最新」════════════════════════════════════════════════════
             🔴 **只在"用户翻上去了"时出现**（`v-show="showJump"`），判据是**距底部**
             `scrollHeight - scrollTop - clientHeight` 有没有越过 `JUMP_NEAR`。
             到底时它**不占地方也不出声** —— 一颗永远挂在那儿的按钮，等于在替用户
             怀疑他自己看不看得见最新消息。
             ⚠️ 形状学 NL2SQL 首页那颗 `<scroll-bottom-fab>`（`static/js/app.js:910`）：
             圆钮 + 靠 `::after` 两条边框转 45° 画箭头，⛔ **不新增 `Icons` 键** ——
             图标那套有"逐字同形 + 一键一义"的契约，为这个添一枚不划算。
             ⛔ 定位**不是** `fixed`：这一屏有 `.with-trace` 分栏，`fixed + left:50%`
             （NL2SQL 那边就是那么写的）会把按钮画在整个窗口的中线，分栏时正落在
             过程面板边上，而不是消息列里。 -->
        <button v-show="showJump" class="jump-latest" @click="jumpToLatest" title="回到最新">
          <span class="jl-circle"></span>
        </button>
      </div>

      <!-- ── 任务区（阶段 2）────────────────────────────────────────────────
           🔴 为什么必须**钉在对话下方**而不是塞进消息流：那几条任务**在消息流里
           没有对应的一行** —— 被暂停/终止的那一轮不落 `agent_turns`
           （`runner._execute` 里刻意跳过：计划的冒烟判据是「暂停再恢复 ⇒ 只有一行」）。
           刷新之后消息流里空着，而任务还活着、还在等一个人点「批准」或者「恢复」。
           列表只装**消息流里没有**的那些（`pinnedTasks` 按 id 去重）—— 同一条任务
           在气泡里已经有一张卡了，再钉一份就成了两个写着不同状态的按钮。

           🔴 **标题只写「任务」，⛔ 不许写成「未完成的任务」**（2026-09-28 用户报障）：
           这个区域**装了两样东西** —— 还等你操作的卡（`pinnedTasks`）**和**
           刚结束的那几条小结（`taskNotes`，文案里明写着「已完成」）。
           标题写死「未完成」时，只要出现一条小结，标题就与内容自我否认。
           闸门：`tests/test_agent_chat_task_notes.py`。 -->
      <div v-if="pinnedTasks.length || taskNotes.length" class="chat-tasks">
        <div class="chat-tasks-head">
          <span v-html="Icons.list" style="width:13px;height:13px;"></span>
          任务
        </div>
        <!-- 本次会话里**亲眼看着结束**的任务。服务端的列表只回非终态的行
             ⇒ 一条在这里结束的任务下一跳就会从列表里消失，不留一句小结的话，
             用户看到的是「我刚才点的那条自己没了」。仅本会话可见，刷新即清。 -->
        <div v-for="(n, i) in taskNotes" :key="i" class="tk-note">{{ n }}</div>
        <TaskCard v-for="t in pinnedTasks" :key="t.id" :task="t" @changed="refreshTasks" />
      </div>

      <!-- 🆕 2026-10-06 会话附件条（设计稿 §10）。
           🔴 **作用域是"这次对话"**（`conversationId`），⛔ 不是"我的全部文件"——
           后者是侧栏那个「文件」屏（可见性作用域，§4 D3 的两个量）。
           挂在这一条上的文件，**每一轮提问都会自动被注入**（`loop.py::_attachments_block`），
           ⛔ 不需要用户在问句里写"请看附件"。
           ⚠️ 拖放只认**文件**（见 `onDragOver` 里那个 `types` 判断）：不判的话，
           在输入框里拖一段选中的文字经过这里也会亮起"松手即可上传"。 -->
      <div class="composer" :class="{ 'att-drag': dragOn }"
           @dragover.prevent="onDragOver" @dragleave="onDragLeave" @drop.prevent="onDrop">
        <!-- 已挂上的文件。⚠️ `failed` 的也列出来（服务端刻意不筛 status）——
             不显示就等于把"解析失败"变成"用户没传"，而模型下一轮会一口咬定
             「你并没有上传文件」（两边都没错，谁都查不出来）。 -->
        <!-- 🔴🆕 2026-10-07：附件条改成**横向单行滚动 + 一颗「清空」**（用户拍板）。
             原来 `flex-wrap:wrap` 且**不设上限**，而导出工具每跑一次就落一份新行
             （服务端每次 `uuid4()`，⛔ 不去重）⇒ 文件越多条越高；`.composer` 又是
             `flex-shrink:0`、挂在 `.msg-area{flex:1}` 下面 ⇒ **堆高多少，消息区就矮多少**
             （`.chat-wrap` 还是 `overflow-y:hidden`，连滚都不滚）。
             ⇒ 两层：`.att-strip`（定位层，**不滚**）+ `.att-chips`（**滚动层**）。
             🆕 2026-10-07：这一层**今天没有常驻元素**了（原来那颗「清空 / 全部收起」
             已撤下）—— 它留着是因为"行容器 + 可滚动子项"本来就是这一条的正常形状。
             ⚠️ 将来要往这一排加任何"不跟着滚"的东西，仍然放这一层（⛔ 别放进
             `.att-chips`：那里横向一滚就找不着了）。 -->
        <div v-if="atts.length" class="att-strip">
          <div class="att-chips">
            <span v-for="a in atts" :key="a.id" class="att-chip"
                  :class="{ bad: a.status !== 'ready', new: attNew.includes(a.id) }"
                  :title="a.status === 'ready'
                    ? `${a.filename} · 解析出 ${a.text_chars} 字 · 提问时会自动读取`
                    : `${a.filename} · ${a.error || '没有解析成功'}（内容这轮用不了，文件本身还在）`">
              <span class="att-chip-i" v-html="attIcon(a.ext)"></span>
              <span class="att-chip-t">{{ a.filename }}</span>
              <!-- 文件大小**接在名字后面**（用户 2026-10-07 拍板）。名字那一截继续吃
                   省略号，这一格是 `flex-shrink:0` ⇒ ⛔ 不会被名字挤掉。
                   `v-if` 判的是真值：`size_bytes` 是整数，`0` = 服务端**不知道**大小
                   （见 `lib/format.js` 那条）—— 那时整格连分隔号一起不出现，
                   ⛔ 别渲染成「0 B」。 -->
              <span v-if="a.size_bytes" class="att-chip-s">{{ sizeIfKnown(a.size_bytes) }}</span>
              <!-- 🔴🆕 2026-10-07：**下载键**。
                   此前全仓唯一能下载的入口是「文件」那一屏，而工具返回给模型的文案写的是
                   「可以在**对话的**「文件」处下载」—— 界面上**没有这个对应物**。
                   模型照着说、用户回对话里找，找到的是一颗**点了没反应**的 chip
                   （而它上面唯一的按钮是 `×`）。⇒ 这句文案要么改掉、要么让它成真，
                   这里选的是**让它成真**。
                   🔴 用 `app.conversationId` 而**不是** `a.conversation_id`：会话级那条
                   读路径的行里**没有** `conversation_id`（`_row_dict` 不含它，只有
                   「文件」屏那条用户级端点才补上）⇒ 写成 `a.conversation_id` 会拼出
                   `/attachments/undefined/{id}`，**404**。而这里用当前线程是**对的**：
                   `refreshAtts` 已经把"迟到的响应"挡在外面了（那一段的 id 比对）。
                   ⚠️ 加裸 `download`（同「文件」屏那一行）：文件名由服务端的
                   `Content-Disposition` 给，两处**同一个口径**。 -->
              <a class="att-chip-d" :href="app.attachmentUrl(app.conversationId, a.id)" download
                 v-html="Icons.download" title="下载这份文件（拿回和传上去时一样的原字节）"></a>
              <!-- 🔴🆕 2026-10-07（第三版）：**这颗 `×` 是这一排唯一的移除入口**，
                   它干的是「不再在这次对话里展示」—— 行 / 文件 / 解析产物**一个都不动**。
                   这条改过两次：第一版钉"二次确认的真删"，第二版钉"一次点掉的**真删**"
                   —— 用户当天报的现场正是第二版的结果：点它文件**真的没了**，
                   而这一排上写着的是"收起来"。错的是**语义**，不是确认次数。
                   第三版把上一版加的「全部收起 / 挂回」那套也撤了（用户拍板：这一排
                   只需要"点 `×` 就不再展示"这一件事）⇒ 连锁地：不需要武装态、
                   也不需要"已收起 N 份 · 挂回"那一行。
                   ⛔ 别把这颗接回 `app.deleteAttachment`：真删只在「文件」那一屏
                   （逐份 + 二次确认）。⚠️ `×` 紧挨着下载键那件事仍然成立（见上）。 -->
              <button class="att-chip-x" @click="detachAtt(a)"
                      title="不再在这次对话里展示（文件不删、解析产物也不删，可在「文件」里下载）">×</button>
            </span>
          </div>
        </div>
        <!-- 🔴 只装**没落库**的那两种结果（`rejected` / `error`）：它们服务端**没有行**
             ⇒ 不在这里说出来，用户看到的就是"拖进去了，什么都没发生"。
             （`failed` 有行，归上面的 chips 显示红标记。）
             ⚠️ 不自动消失：下一批上传时清掉 —— 一条会自己走掉的失败提示，
             正好会在用户切走再切回来时消失。 -->
        <div v-if="upRows.length" class="att-rows">
          <div v-for="(r, i) in upRows" :key="i" class="att-row">
            <span v-html="Icons.alert" class="att-row-i"></span>
            <!-- 大小放在括号里（用户 2026-10-07 要看大小）—— 最有用的一支是
                 「超过 20MB 限制」那条：只说超限，用户不知道自己超了多少。
                 ⚠️ `rejected` 里的「不支持的文件类型」那一支**刻意没有大小**
                 （服务端在 `read()` 之前就拒了）⇒ 括号整块不出现，⛔ 不是「0 B」。 -->
            <span>{{ r.filename }}<template v-if="r.size_bytes">（{{ sizeIfKnown(r.size_bytes) }}）</template>：{{ upText(r) }}</span>
          </div>
        </div>
        <!-- 🔴 语音失败就地说，**不弹 toast**（本模块既定口径：只留失败类提示，
             且失败提示归调用点 —— `api()` 自己一字不弹）。
             ⚠️ 一行文字**不是**要凑成"录音面板"：录音这件事没有中间态要展示，
             唯一需要说出来的就是**为什么没成功**（没权限 / 没听清 / 侧车没起）。
             与 `.att-rows` 同形（`v-if` 的直接子元素 ⇒ 不占常驻高度，见 `checks/
             filesview_struct_check.js` 的 Ⓥ23）。
             ⚠️ 下一次开录时清掉（`startRec` 里），⛔ 不自动消失 —— 会自己走掉的
             失败提示正好会在用户切走再切回来时消失。 -->
        <div v-if="recError" class="rec-err">
          <span v-html="Icons.alert"></span><span>{{ recError }}</span>
        </div>
        <div class="composer-box">
          <!-- 🔴 回车走 `onEnter` 而**不是**直接 `send`：拼音**组词中**那一下回车是
               「选中候选字」，直接发出去就把半截问句送走了。守卫与门槛（为什么不能写成
               `.prevent="send"`）在 script 里 `onEnter` 上方那段，两处一起看。 -->
          <textarea ref="taEl" v-model="input" rows="1" :placeholder="sending ? '正在处理…' : '例如：本月案件同比上升多少？按现行规程该怎么处置？'"
                    @keydown.enter.exact="onEnter" @input="autoGrow" :disabled="sending"></textarea>
          <button v-if="sending" class="composer-send stop" @click="cancel" title="停止">
            <span v-html="Icons.stop"></span>
          </button>
          <!-- 🔴🆕 2026-10-07（用户拍板）：**空输入时这颗不是发送键，是麦克风**。
               「输入框右侧目前是一个发送的按钮，先默认展示一个录音机的按钮。如果用户
               文字输入则改为原有的发送按钮，相当于用户现在文字输入，如果是点击了
               录音机按钮，则开始进行语音输入。」
               ⇒ 判据是**输入框里有没有字**（`input.trim()`），⛔ 不是"有没有录过音"、
               也⛔ 不是某个开关：三态的顺序是 停止 > 发送（有字）> 麦克风（空），
               而 `sending` 那条必须排在最前（流式期间那格是「停止」，与输入框内容无关）。
               ⚠️ 有字时**麦克风就消失了** —— 这正是用户要的（见上句），⛔ 别为了
               "随时能补一段语音"把它做成两颗并排：那会挤掉输入框的宽度。
               ⚠️ 录音中（`recording`）仍走这一支，只是换了外观与 title（见 script
               `recState`）：**判据还是 `input.trim()`**，录音态是它的一个子态，
               ⛔ 别再抄一份 `v-else-if` 出来，两份判据迟早会漂。 -->
          <button v-else-if="input.trim()" class="composer-send" @click="send" title="发送">
            <span v-html="Icons.send"></span>
          </button>
          <button v-else class="composer-send mic" :class="{ rec: recording }"
                  :disabled="transcribing" @click="toggleRec" :title="recTitle">
            <span v-html="Icons.mic"></span>
          </button>
        </div>
        <div class="composer-foot">
          <!-- 🔴🆕 2026-10-07：「+ 文件」**从输入框上方搬到了这一排**（用户拍板）。
               它原来独占一行（`.att-bar`），挂在 `.composer-box` **上面**，而 `.composer`
               是 `flex-shrink:0`、挂在 `.msg-area{flex:1}` 下面（`.chat-wrap` 还是
               `overflow-y:hidden`）⇒ 那一行**永远**占着高度，哪怕一份文件都没传。
               搬进这一排之后：**没挂附件时，输入框上方一行都不占**（`.att-strip` 带
               `v-if="atts.length"`），而这一排本来就在（右边三颗按钮）。
               ⛔ 别把它再拆回单独一行 —— 那样"没文件时更矮"这件事当场失效。
               🔴 同一批**删掉了这一排左边原先那句**「Enter 发送 · Shift+Enter 换行 ·
               单轮最长 X 分钟」：那格空出来正好给这颗按钮。撤掉的是**提示**不是**行为**
               —— 单轮预算本身照旧（`abortMs` 还在读 `budgetSec`，见 script 那段），
               只是屏上不再常驻一行说明；回车键的用法在 placeholder 那儿有例子可循。
               ⛔ 那行常驻说明（含「拖放」提示）**刻意不再加回来**：它正是这次要拿掉的高度。 -->
          <button class="att-add" :disabled="uploading" @click="pickFiles"
                  :title="'把文件挂到这次对话上（提问时会自动读取）'">
            <span v-html="Icons.plus"></span>{{ uploading ? '上传中…' : '文件' }}
          </button>
          <!-- 原生 file 选择器**藏在这里**（`pickFiles` 点它）：它必须与按钮在**同一个
               `ref` 生命周期**里，搬到这一排只是换了父节点，逻辑一字未动。 -->
          <input ref="fileEl" type="file" multiple hidden @change="onPicked">
          <div class="foot-right">
            <!-- 🔴 「新对话」是**服务端动作**（`POST /agent/conversation`，见 stores/app.js）：
                 只在前端清空、等下次提问再懒建的话，用户点完不提问直接刷新会被
                 `GET /agent/conversation` 按 `updated_at` 拉回**旧线程**，「新对话」静默失效。
                 ⚠️ 旧线程**不删**（服务端只是轮转）；本批没有任何 UI 能再走到它。 -->
            <!-- 🔴🆕 2026-10-07：图标从 `Icons.plus` 换成 `Icons.edit`（用户拍板）——
                 这一排左边刚搬下来的「+ 文件」用的就是 `plus`，两颗 `+` 挨着同屏，
                 一眼分不出"加文件"与"开新对话"。
                 ⚠️ `edit` 是 `icons.js` 里**已有的**字形（`ConversationList` 的改名键、
                 `AgentConfigPanel` 的「编辑…」都在用），⛔ 不是新画的 —— 那份文件的
                 契约是"逐字与主仓同形"，自己描一个就破了约。 -->
            <!-- ⚠️ 这一颗**刻意不上药丸/不上色**（2026-10-07 当天先是加了又撤）：
                 用户要的那颗药丸指的是**左边那颗「文件」**，不是这一颗。⇒ 药丸落在
                 `.att-add` 上，见 `agent.css` 那条；这里保持 `.new-conv` 的原样
                 （无边框、无底色，`hover` 才变蓝）。⛔ 别看到旁边有药丸就顺手补一颗。 -->
            <button class="new-conv" :disabled="sending" @click="startNew"
                    title="开一条新的会话线程（当前这条仍保留在服务端）">
              <span v-html="Icons.edit"></span>新对话
            </button>
            <!-- 🆕 历史对话浮层（2026-10-05）。🔴 **为什么放在这一排**：它**所有人可见**；
                 左边那根栏是 `level>=100` 才渲染的（`App.vue` 的 `canConfigAgent`），
                 而「找回我刚才的对话」是**全员**需求。
                 🔴🔴 `@click.stop` **必须在**：浮层靠 document 上的监听实现"点外面关掉"
                 ⇒ 少了这个 `.stop`，这一下会冒泡到 document，**浮层开了立刻又被关掉**
                 （看着像"点了没反应"），而 build 与全部结构检查**全绿**。
                 ⚠️ 与「新对话」不同，这颗**不禁用**：`sending` 时仍然要看历史、
                 仍然可以改名与删别的线程 —— 只是浮层内部把"切换"与"删当前"禁掉了
                 （见 `ConversationList.vue` 的 `pick` / `delDisabled`）。 -->
            <button class="new-conv" @click.stop="toggleHistory"
                    :title="'查看历史对话（最多 100 条 · 仅最近 30 天）'">
              <span v-html="Icons.history"></span>历史
            </button>
            <!-- 脱敏口径是**服务端上下文**（模型改不了，见 routes_agent._build_ctx），
                 但要不要开由用户定 —— 不暴露这个开关，agent 就永远查的明文。 -->
            <label class="mask-toggle">
              <input type="checkbox" v-model="masking" :disabled="sending">
              数据脱敏
            </label>
          </div>
        </div>
      </div>
    </div>

    <!-- 右栏 = Trace 观测（工作台的第三栏）。与中栏**共用同一份 messages 状态**：
         实时那一轮与刷新恢复那一轮因此长得一模一样，面板不需要自己的取数逻辑，
         也就不会与主界面漂移 —— 这是它**没有**被拎到 App.vue 当独立一列的**唯一**理由
         （拎走就得把 `messages` / `labelOf` 提到 store，那是重写不是搬家）。
         宽度可拖：把手在它**左边缘**（`dir:-1`），所以拖左变宽。 -->
    <!-- 🆕 2026-10-05：观测开关**从 Header 搬到这条边线上**（用户拍板；对齐主页面
         `.rightbar-toggle` 那颗「贴右栏左边缘、竖向居中」的把手）。三条定死的决定，
         ⛔ 别照旧文档把它"还原"回 Header：
         ① **收起态也留这颗**（所以**没有** `v-if`）—— 收起后右栏整栏消失，要是它也
            跟着消失，入口就又跑回 Header 去了，「就近」这条等于没兑现。
         ② 它是 TracePanel 的**兄弟节点、不是子节点**：面板自己 `overflow-y:auto`，
            放进面板里会**跟着轨迹滚走**（`top:50%` 相对的是滚动内容盒）。定位上下文
            取 `.chat-wrap`（给它加了 `position:relative`），所以这里只绑 `right`。
         ③ 竖向中间那 56px 会盖住 `.col-handle` 的拖拽条（本按钮 z-index 更高）。
            这是**有意**的：整条边线其余高度都还能拖，中间那一段让给按钮。
            ⛔ 别为了"不挡拖拽"把它挪离竖向居中 —— 居中就是要的那个形状。 -->
    <!-- 🆕 历史对话浮层（2026-10-05）。
         🔴 **挂 `.chat-wrap` 的定位上下文，⛔ 不放进 `.msg-area`**：后者是**滚动容器**，
         一个 `position:absolute` 的孩子会**跟着内容滚走**（「回到最新」那颗按钮踩过
         同一个坑，上面 `.msg-area` 那段注释记着完整理由）。
         ⚠️ `.chat-wrap` 是 `overflow-y:hidden` ⇒ 浮层**超出 wrap 上边界会被裁掉**，
         而"裁掉多少"取决于窗口高度（活的）⇒ 浮层自带 `max-height` + 内部滚动（见 `agent.css`）。
         ⚠️ 它**向上开**（往消息区方向），因为触发按钮在浮层下方的 composer 里。 -->
    <ConversationList :open="showHistory" :current-id="app.conversationId"
                      :sending="sending"
                      @close="showHistory = false" @pick="onPickConversation" />

    <button class="trace-toggle" :class="{ collapsed: !showTrace }"
            :style="{ right: (showTrace ? traceW - 11 : 0) + 'px' }"
            :aria-expanded="showTrace"
            :title="showTrace ? '收起 Trace 观测栏' : '展开 Trace 观测栏'"
            @click="emit('trace-obs')">
      <span class="trace-toggle-ico" v-html="Icons.chevronRight"></span>
    </button>
    <div v-if="showTrace" class="col-handle" @mousedown="startTraceResize"></div>
    <TracePanel v-if="showTrace" :style="{ width: traceW + 'px' }" :messages="messages"
                :label-of="labelOf" :active-mi="hoverMi"
                @locate="locateTurn" @hover="hoverMi = $event" />
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useAppStore, isTerminal } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import TracePanel from '../components/TracePanel.vue'
import EntityGraphInline from '../components/EntityGraphInline.vue'
import TaskCard from '../components/TaskCard.vue'
import ConversationList from '../components/ConversationList.vue'
import { labelOf } from '../lib/tool-labels.js'
import { sizeIfKnown } from '../lib/format.js'
import { attIcon } from '../lib/filetype.js'
import { secs } from '../lib/duration.js'
import { copyText } from '../lib/clipboard.js'
import { useColumnResize } from '../lib/useColumnResize.js'
import { frameIssue, reportFrameIssue } from '../lib/agent-events.js'

/* 🔴 `showTrace` 由 App.vue 从**「对话」那一屏**传进来（见那里的 tab 定义 + 权限降解表）。
   默认值**不在这里**：它是「用户存过的选择 > 宽度默认值（窗口 ≥1032px 才默认开）」，
   求值在 App.vue 的 `readTraceOpen()` 一处 —— ⛔ 别在这边再算一遍。
   🆕 2026-10-05（用户拍板）：**开关按钮搬进了这一屏**（右栏左边缘那颗 `.trace-toggle`），
   壳只留状态 ⇒ 所以这里多一个 `toggle-trace` 事件，App.vue 收到就翻转。
   旧写法是「开关归壳上，因为它是 Header 的一部分」—— 那条理由已作废：
   控件该贴着它控制的那一栏（原来眼睛要横穿整屏），而且收起态下屏幕右缘得留入口。
   ⛔ 别把按钮搬回 Header（App.vue 模板注释里另有一段同义说明，两处一起看）。

   🔴 事件名**刻意不叫 `toggle-*`**：`chatview_fold_check.js` 那条守卫要求本文件的
   **非注释代码里不出现 `toggle` 这个词**（它防的是给 `<details>` 挂 `@toggle` ——
   程序性改 `open` 也会派发，见下面折叠那段的长注释）。那条守卫是**刻意粗糙**的，
   ⛔ 不要去放宽它，改名避让就够。 */
defineProps({
  showTrace: { type: Boolean, default: false },
})
const emit = defineEmits(['trace-obs'])

/* 右栏的宽度。下限 240 是 `TracePanel` 里 `code`（工具名）与 `tp-args`（单行 JSON）
   不折成两截定的；上限 700 之后交给窗口宽的一半再收一道（见 `useColumnResize`）。
   🔴 **这个默认值与 `agent.css` 里 `.trace-panel` 的 `width` 是同一个数**：
   平时是**这里**的内联 style 说了算（它盖住那条 CSS），但那条 CSS 仍是
   「没挂内联样式」时的兜底，也是设计稿里那些宽度算术（`.chat-wrap` 的 `min-width:0`、
   「窄屏不默认展开」的下限）引用的口径 ⇒ **改一处必须改另一处**（AST 脚本钉两者相等）。
   2026-09-26 用户要求 340 → 360 → 380（同一晚连提两次，第二次是「380px 吧」）。 */
const { width: traceW, start: startTraceResize } = useColumnResize(380, { min: 240, max: 700, dir: -1 })

/* 🆕 2026-11-08：左右两栏的悬停联动。存的是 `messages` 下标（与「定位」同一口径）。
   🔴 只有**一个**方向的数据源，两个组件都读写它 —— 各自存一份必然漂移
   （左边闪了右边没亮，而两边都"看起来正常"）。 */
const hoverMi = ref(-1)

const app = useAppStore()

/* ── 整轮预算：页脚那句提示 + 客户端中止定时器，**同一个来源** ─────────────────────
   来源是 `GET /agent/config` 的 `total_timeout_s`（← `settings.agent_total_timeout`），
   ⛔ 不在这里写死。🔴 这里**踩过**：页脚原本写死「最多 5 分钟」，而服务端是 240s
   ⇒ 那句承诺**从来就不是真的**（4 分钟就降级了），用户看着它以为"整个流程有五分钟"，
   而且他无从判断该信哪个。⇒ 界面上任何**对用户的承诺**，来源只能是真正执行它的那处配置。
   同类先例：`kbMax` / `contextTurnsMin/Max`（同端点下发，见 stores/app.js 那条注释）。

   `0` = **还没读到**（不是"0 秒预算"，见 app.js 里 `totalTimeoutS` 初值那段）： */
const budgetSec = computed(() => {
  const s = app.agentCfg.totalTimeoutS
  return typeof s === 'number' && s > 0 ? s : 0
})

/* 客户端中止 = 预算 + 60s 缓冲，方向是**让服务端先到点**：
   先到的那一方如果是客户端，用户看到的是「已取消」，而后端其实还在算 —— 那是白花钱。
   宁可让服务端先超时并给出「未完成」的体面降级（它有自己的 asyncio.timeout）。
   ⚠️ 预算未知时回落 `FALLBACK_ABORT_MS`（= 这条腿**修之前那个值**，后来跟着服务端的
   预算一起动过：240+60 → 300+60 → 750+60 → 600+60 → **750+60**）——
   这个兜底**从不显示给用户**，所以它偏宽是安全的（唯一后果是"该由服务端降级的那一轮
   多等一会儿"）；偏窄才是错的，那会把一轮正在正常跑的对话切掉。
   ⚠️ 它**不跟着 `budgetSec` 走**（读不到配置时才用它），所以服务端调预算时
   这一行要**手改**，否则它会变成"比真实预算更紧"的那一侧 —— 那正是上面说的错的偏法。
   🔴 10-02 那次抬档差点踩的就是这一脚：`agent_total_timeout` 300 → 750 时，这一行
   若留在 360s，**读不到配置的那一屏**就会在服务端还在算的时候先掐断，而且**静默**
   （用户看到「已取消」，账单照走）。⇒ 平台默认变一次，这一行跟一次。
   ⛔ **它永远 = 平台默认 + `ABORT_SLACK_MS`**：810_000 → 660_000 只活了几个小时，
   同日第四次把平台默认收回 750 之后又回到 810_000。别只改一处。 */
const ABORT_SLACK_MS = 60_000
const FALLBACK_ABORT_MS = 810_000
const abortMs = computed(() => (budgetSec.value
  ? budgetSec.value * 1000 + ABORT_SLACK_MS
  : FALLBACK_ABORT_MS))

/* 🆕 2026-10-07：原来这里还有一个 `durHint`（页脚那句「· 单轮最长 X 分钟」）。
   用户拍板删掉页脚左侧整句（理由与落点见模板 `.composer-foot` 那条注释）⇒
   `durHint` 一起删了，⛔ 别留着"没人读的提示"。
   ⚠️ `budgetSec` **不许跟着删**：它上面那两行（`abortMs` 与中止预算）还在用它 ——
   那个是**行为**（客户端什么时候掐断），不是文案；`durHint` 只是它的一个显示面。 */

/* 工具名 → 人话的那张表**搬去了 `lib/tool-labels.js`**（2026-09-24）：
   工作台左栏「内部能力包」也要它，两份必然漏一处。加工具时改那一个文件。 */

const SAMPLES = [
  { t: '跨源多跳', q: '本月 XX 类案件同比上升多少？按现行规程该怎么处置？' },
  { t: '先查后核', q: '上季度涉案金额最高的三类案件是什么？相关认定标准在文档里是怎么规定的？' },
  { t: '单点取数', q: '最近 30 天各辖区的受理量排名' },
]

const messages = ref([])
const input = ref('')
const sending = ref(false)
/* ── 🆕 语音输入（2026-10-07）────────────────────────────────────────────
   三颗按钮的顺序是 **停止 > 发送（有字）> 麦克风（空）**，见模板里那段。
   这里只存**录音机自己**的状态：

   · `recording` —— 正在录。⚠️ 它与"正在转写"是**两件事**（一个是麦克风还开着，
     一个是音频已经送去识别了），⛔ 别合并成一个 `busy`：合并之后"停止录音"
     与"等一下"在界面上长得一样，而用户对这两件事该做的事完全不同。
   · `transcribing` —— 已录完、正在转写（这颗键此时置灰，⛔ 不能再点一次开始录，
     否则第二次按住说话会把第一段的结果覆盖掉）。
   · `recError` —— 就地显示的那一句话（没权限 / 没听清 / 侧车没起）。
     形态与 `.att-rows` 一样是**常驻到下一次动作**，⛔ 不自动消失。 */
const recording = ref(false)
const transcribing = ref(false)
const recError = ref('')
const masking = ref(false)
const listEl = ref(null)
const taEl = ref(null)
/* ── 🆕 会话附件（2026-10-06）──────────────────────────────────────────
   作用域是**这次对话**（`app.conversationId`）。四条纪律：

   🔴 **不在本组件里存"我全部文件"** —— 那是侧栏「文件」屏的事（可见性作用域）。
      两个作用域是两个量（§4 D3），在这里合并就是把一份文件喂进另一次对话。
   🔴 **`conversationId` 一变就重拉**（下面的 `watch`）：切线程、删掉当前那条、
     以及"第一次上传时服务端懒建出一条线程"三件事都会改它，而它们各自的路径
     **一个都不在同一个函数里** ⇒ 挂在 watcher 上是唯一能覆盖全的形状。
   🔴 **迟到的响应必须丢掉**（`refreshAtts` 里那道 id 比对）：切线程那一瞬间上一次
      请求可能还在飞，落进来就是「B 的对话里显示着 A 的文件」—— 而且它看起来很正常。
   ⚠️ 附件读失败**不弹错、不拦对话**：它是锦上添花，对话本身还能用。
      ⛔ 但也**不能**因此把失败当成"没有附件"—— `listAttachments` 失败时这里抛，
      走 catch 保持原样（不把 `atts` 清空），下次 watcher 触发或重传时自然对齐。 */
const atts = ref([])
/* 🔴🆕 2026-10-07：**刚生成的那几份**（导出工具刚落地的）在条上高亮，直到用户发出
   下一个问题（用户拍板：「让用户清楚知道在哪」）。
   ⚠️ 上传件**不标**：上传是用户自己的动作、文件当场出现在眼前；而导出是**后台跑完
   才冒出来**的那一份 —— 本轮之前它连条上都不出现（见 `trackExportGate` 那段），
   用户没有任何理由知道该去哪儿找它。
   存的是**附件 id**（⛔ 不是下标、也不是文件名）：每次刷新按 id 与新列表比，
   而文件名/大小是会变的。
   ⚠️ 三处清空缺一不可：发下一问（`send`）、切线程（下面那个 watcher）、
   以及**以响应为准**地重算（`refreshAtts(true)` ⇒ ⛔ 不是就地 `push` 一个 id ——
   服务端没落库时（格式不认识 / 写盘失败）就地 push 会高亮一份不存在的文件，
   同 `noteExported()` 那条"重算而不是 +1"的纪律）。 */
const attNew = ref([])
const upRows = ref([])
const uploading = ref(false)
/* 🔴🆕 2026-10-07：**这一屏上既没有武装态、也没有批量动作**。
   这条线上原来有三样东西，用户当天连着否了两次：
   ① 「清空」（二次确认的**真删**）→ ② 「全部收起」（卸下全部）→ ③ 连它一起撤，
   只留 chip 上那颗 `×`。他原话：「我主要是**不要在输入框上方展示**而已」。
   ⇒ 现在这一排只有一个动作：`×` = 把这一份从这次对话**移除展示**
   （行 / 文件 / 解析产物**一个都不动**，见 `detachAtt`）。
   ⛔ 别把「清空 / 全部收起」加回来（要么在删东西、要么在说一件它不做的事），
   ⛔ 也别加武装态：可逆动作不值得确认，而**真删的武装态在「文件」那一屏**
   （`FilesView` 的 `armed`，逐份，那里删的是行 + 文件本体）。 */
const dragOn = ref(false)
const fileEl = ref(null)

/* 🆕 2026-10-07：原来这里还有一个 `attHint`（「可以把文件拖到这一条上」/
   「N 份文件已就绪 —— 每轮提问都会自动读它们」），挂在 `.att-bar` 那行右边。
   用户拍板连那行一起撤掉 ⇒ 这个 computed 一起删了。
   它的两截信息今天的落点：①「已就绪」由 chips 自己说（名字 + 大小 + 解析失败的红样式
   + `:title`）；②「拖放」靠拖上去时 `.composer.att-drag` 的整块高亮来发现
   （见 `agent.css` 那条）—— ⛔ 别再在屏上加回一行常驻说明，那正是这次要拿掉的高度。 */

/* 🔴🆕 2026-10-07：`ATT_ICONS` / `attIcon` **搬去了 `../lib/filetype.js`** ——
   「文件」屏左边那一列现在也按后缀挑字形，两处各写一份迟早只改一处
   （同 `lib/format.js::sizeText` 那条理由）。⛔ 别把一份映射搬回这里。
   ⚠️ 映射本身（四族 + 兜底 `file` + `csv` 合表）与理由**全部随注释一起搬走了**，
   这里只留这根指针；要看那几条判断去 `lib/filetype.js`。 */

async function refreshAtts(markNew) {
  const cid = app.conversationId
  if (!cid) { atts.value = []; attNew.value = []; return }
  try {
    const d = await app.listAttachments(cid)
    if (app.conversationId !== cid) return   /* 🔴 迟到的响应，见上面第三条 */
    /* 🆕 标"刚生成"：拿**上一份列表**做差集 —— ⛔ 别用"最后一项"（服务端按
       `created_at asc` 排，但在途的两份先后不定），也⛔ 别把整张列表都标上
       （那样每一次导出都会把屏上所有 chip 点亮）。 */
    if (markNew) {
      const before = new Set(atts.value.map(a => a.id))
      attNew.value = (d.attachments || []).filter(a => !before.has(a.id)).map(a => a.id)
    }
    atts.value = d.attachments || []
  } catch (e) { /* 见上面「不弹错、不清空」 */ }
}

/* `immediate: true` 让首屏（`onMounted` 里 `loadConversation()` 设好指针之后）
   与后续每一次切换**走同一条路**，⛔ 别在 `onMounted` 里再补一句 —— 两份实现
   迟早只改一份，而漏掉的那条的表现是"某一条入口进来附件条是空的"。 */
watch(() => app.conversationId, () => {
  /* 🔴 上一线程的"刚生成"标记一律作废：ids 是全局唯一的 ⇒ 不清的话，切走再切回来
     那几颗 chip 会**重新亮起**（标记一直在数组里），而用户在这中间可能已经问过好几轮了
     —— 表现是"明明早就生成完了，它又亮了"。 */
  attNew.value = []
  refreshAtts()
}, { immediate: true })

function pickFiles() { if (fileEl.value) fileEl.value.click() }

/** 选完必须把 `value` 清空：不清的话**再选同一个文件不会触发 `change`**
 *  （浏览器认为值没变）—— 表现是"我把刚才那份删了，想再传一遍，点了没反应"。 */
function onPicked(e) {
  const files = Array.from((e.target && e.target.files) || [])
  if (e.target) e.target.value = ''
  doUpload(files)
}

function onDragOver(e) {
  const types = (e.dataTransfer && e.dataTransfer.types) || []
  if (!Array.from(types).includes('Files')) return
  dragOn.value = true
}
function onDragLeave() { dragOn.value = false }
function onDrop(e) {
  dragOn.value = false
  doUpload(Array.from((e.dataTransfer && e.dataTransfer.files) || []))
}

async function doUpload(files) {
  if (!files.length || uploading.value) return
  uploading.value = true
  upRows.value = []
  try {
    /* ⚠️ `app.uploadAttachments` **自己会采纳懒建出来的 `conversation_id`**
       （见 store 里那段）：不采纳的话，用户"先拖文件、再提问"时那个问题会
       另建一条线程，刚传的文件不在里面。 */
    const d = await app.uploadAttachments(files, app.conversationId)
    const rs = d.results || []
    upRows.value = rs.filter(r => r.status !== 'ready' && r.status !== 'failed')
    const bad = rs.filter(r => r.status === 'failed').length
    if (bad) app.t(`${bad} 份文件解析失败（文件名旁的标记能看到原因）`, 'error')
    await refreshAtts()
  } catch (e) {
    app.t('上传失败：' + ((e && e.message) || e), 'error')
  } finally { uploading.value = false }
}

/** `rejected` / `error` 的服务端原话（`error` 那一栏就是它给的一句话）。 */
function upText(r) {
  if (r.error) return r.error
  if (r.status === 'rejected') return '不支持的文件类型'
  if (r.status === 'error') return '保存失败（服务端没能写下来）'
  return r.status
}

/** 把这一份从这次对话**收起**（🆕 2026-10-07：**不是删除**）。
 *  🔴 行 / 文件 / 解析产物 / 向量**一个都不动**：它只是这条对话不再读它了，
 *  「文件」那一屏照样列着、照样能下载，也能一键挂回。
 *  ⚠️ 它和 `app.deleteAttachment`（真删）**是两个动作**，⛔ 别再把这一颗接回去
 *  —— 那正是用户 2026-10-07 报的现场（点完它，文件真的没了）。
 *  🆕 这一屏**不再有武装态**：可逆的动作不值得二次确认（真删的武装态在「文件」那一屏，逐份）。
 *  🔴 卸完**重拉**而不是本地 `filter` 掉：本地抹掉的话，"服务端其实没卸成"
 *  在这一屏上永远看不出来 —— 刷新一下它又回来了。
 *  ⛔ 成功不弹 toast：这一排**当场少一个 chip** 就是回执（同 `detachAllAtts`）。 */
async function detachAtt(a) {
  try {
    await app.detachAttachments(app.conversationId, [a.id])
    await refreshAtts()
  } catch (e) {
    app.t('移除失败：' + ((e && e.message) || e), 'error')
  }
}

let abortCtl = null
/** 右栏「定位」的闪光计时器（见 `locateTurn`）—— 卸载时要清掉。 */
let flashTimer = null
/** 「复制答案」的回落计时器（把按钮从「已复制」变回去）—— 卸载时要清掉。 */
let copyTimer = null
/* 🔴 卸载后**不许再登记任何轮询**。理由见 `watchTask` 里那段：`stopAllPolls()` 是同步
   跑的，而它之后还有异步续段会来登记 —— 只靠"卸载时清一次"挡不住。 */
let disposed = false

const noTools = computed(() => app.toolsLoaded && app.tools.length === 0 && app.moduleOn)

/* ── 阶段 2：未完成的任务 ────────────────────────────────────────────────
   `pinnedAll` = 服务端那几条**非终态**的任务（刷新后据此找回"还活着的那个"）。
   🔴 过滤掉消息流里已经有的：气泡里那张卡是**同一个组件**渲染的，同一条任务
   铺两张卡 = 两处都能点，而它们的状态可能差一个轮询周期（用户会看到
   "上面写着暂停中、下面写着进行中"）。 */
const pinnedAll = ref([])
const taskNotes = ref([])
const pinnedTasks = computed(() => {
  const inStream = new Set(messages.value.filter(m => m.taskId).map(m => m.taskId))
  return pinnedAll.value.filter(t => !inStream.has(t.id))
})
/** `taskId -> 停止函数`。**卸载时必须逐个停掉**（见 `pollTask` 的注释）。 */
const polls = new Map()

/* 🆕 2026-10-07：「**点了批准之后才落地的那份导出**」—— 这条链路上有个坑，
   而它正是 `file_export` 在真实链路上**唯一**的到达方式。
 *
 * 🔴 `file_export` 的 `needs_approval=True`（`agent/tools.py` 的 `FILE_EXPORT`）⇒
 * 模型调它时，循环在 **K1′** 停下（`loop.py::_stop_for_approval` 第 3 步抛 `_Paused`），
 * **这一轮的 SSE 流当场就断了**。用户点「批准」之后，`begin_after_decision` 在
 * **服务端**把执行体接回去（同一个 `task_id`），工具跑完那一帧 `tool_result`
 * —— **没有任何人在读它**（原流的 reader 早退出了）。
 * ⇒ 只在 `HANDLERS.tool_result` 里按工具名判「这一帧是不是导出」的话，
 * 这条路径上「角标」与「附件条」**两个信号一个都不会来**；
 * 而"刷新一下就好了"正是它骗过自查的方式：`onMounted` 那条路一直有 `refreshAtts()`。
 *
 * ⇒ 这里改成**问服务端**：等这一行的 `pending_decisions` 里出现过 `file_export`、
 * 且它已经走到终态，就重算一次。⛔ 不是 `+1`、也不是本地插一条 —— 拒绝时服务端
 * 本来就没有新行，重算出来自然是 0（与 `stores/app.js::noteExported` 同一条纪律）。 */
const exportPending = new Set()

/* 🆕 2026-11-06：**会产出文件的工具是一张表** —— 判据只认这张表，⛔ 不再逐处写字面量。
   🔴 为什么 `report_generate` 也在里面：`agent/tools.py::_report_generate` 最后就是把
   成品交给 `_file_export(...)`，落的是**同一个**附件存储（报告屏那条 `report/runner.py`
   也一样）⇒ 对「文件」屏来说它与 `file_export` 是同一件事。
   只判 `file_export` 的话，一轮里**只**调 `report_generate` 时角标要等刷新才动
   —— `filesUnread` 只有 `syncFilesUnread()` 一个写点，而它在对话屏的唯一入口就是下面
   这两处判据。
   🔴 两处调用点（`trackExportGate` 的待决行、`tool_result` 的兜底）**必须是同一个
   函数**：各写一份判据的结果是只改一处，另一处**静默不跟**、也不报错。 */
const FILE_TOOLS = ['file_export', 'report_generate']
function isFileTool(name) { return FILE_TOOLS.indexOf(String(name || '')) >= 0 }

/** 见上面 `exportPending` 那段。`row` 可能是 `null`（轮询断了），那时什么也不做。 */
function trackExportGate(row) {
  if (!row || !row.id) return
  const pend = (row.pending_decisions || []).some(d => d && isFileTool(d.tool))
  if (pend && row.status === 'waiting_human') { exportPending.add(row.id); return }
  /* 🔴 判**终态**而不是"离开 `waiting_human` 的那一刻"：批准之后那一跳是
     `waiting_human → running`，而工具**还没跑**（接回去才刚开始）⇒ 在那一跳上重算，
     重算到的是 0。终态才保证它已经落过库了。 */
  if (exportPending.has(row.id) && isTerminal(row.status)) {
    exportPending.delete(row.id)
    app.noteExported()
    /* ⚠️ 附件条也要一起刷、并**标成"刚生成"**：导出的那份要立刻出现在输入框上方
       那一条里、且一眼看得见是哪一份，⛔ 不是等下次切线程/刷新页面才冒出来。
       ⚠️ 这条路径才是 `file_export` 在真实链路上**唯一**的到达方式（见函数头那段）。 */
    refreshAtts(true)
  }
}

async function refreshTasks() {
  try {
    const rows = await app.listTasks()
    /* 只给 `waiting_human` 的行补详情 —— 待决行与那个状态是同一件事
       （行在进入该状态**之前**落下，决定之后立刻翻成 approved/rejected），
       逐行取详情会在 100 条上限上打出 100 个请求，其中 99 个恒定为空。 */
    const need = rows.filter(t => t.status === 'waiting_human')
    const details = await Promise.all(need.map(t => app.getTask(t.id).catch(() => null)))
    const byId = {}
    details.forEach(d => { if (d) byId[d.id] = d })
    pinnedAll.value = rows.map(t => byId[t.id] || t)

    // 每条都在被轮询（已经轮着的不重复起）：它们的终态要在这里被看到，
    // 否则界面会一直停在"进行中"——服务端跑完了，卡片还在。
    pinnedAll.value.forEach(t => watchTask(t.id))
  } catch (e) {
    /* 拉不到**不等于没有**：不动 `pinnedAll`（保持上一次的），不编原因。
       这一屏的主职责是问答，任务区不该因为一次抖动把用户的问题连带炸掉。 */
  }
}

/** 轮询一条任务，直到它进入终态（或挂了太多次）。已经轮着的不重复起。 */
function watchTask(id) {
  /* 🔴 **`disposed` 是这道登记唯一的守门人**，卸载时那记 `stopAllPolls()` 挡不住
     「卸载之后才来的登记」：
       `onBeforeUnmount` 先同步跑 `abortCtl.abort()` → `stopAllPolls()`（清空 polls），
       而被这记 abort 唤醒的 `send()` 的 `finally` 是**微任务**，之后才执行
       `if (m.taskId && !m.ended) watchTask(m.taskId)` ⇒ 停止函数被塞进一张
       **已经没人再持有的 Map**（局部变量，组件已卸载）。
     后果：一路轮询按 1.5s 打到终态 / 5 连败 / **20 分钟**上限，回调去写已卸载组件的
     响应式对象（不报错、界面上看不见）；而且**切走再切回会再叠一路**（重挂后 `polls`
     是新的空 Map，`refreshTasks()` 又给同一条任务登记一次）。
     ⚠️ 判据必须在这里、而不是在 `finally` 里加 `if` —— `watchTask` 有三个调用点
     （`finally` / `refreshTasks` / `onTaskChanged`），卸载后它们都只剩这一条路进来。 */
  if (disposed || !id || polls.has(id)) return
  const stop = app.pollTask(id, {
    onTick: (row) => applyRow(row),
    onEnd: (row, err) => {
      polls.delete(id)
      onTaskEnd(id, row, err)
    },
  })
  polls.set(id, stop)
  // 这条任务现在被这一屏盯着了 ⇒ 让心跳把它算进「在场」。
  // ⚠️ 顺序：**先 `polls.set` 再 `ensurePresence`** —— `ensurePresence` 会立刻
  // 打一次，而它扫的是 `polls.keys()`；反过来写的话第一次心跳扫到的是空的。
  ensurePresence()
}

/** 把回读到的**权威行**贴回它该在的地方（气泡里 / 钉住的列表里）。 */
function applyRow(row) {
  if (!row || !row.id) return
  trackExportGate(row)
  const m = messages.value.find(x => x.taskId === row.id)
  if (m) { m.task = row; return }
  const i = pinnedAll.value.findIndex(t => t.id === row.id)
  if (i >= 0) pinnedAll.value.splice(i, 1, row)
}

function onTaskEnd(id, row, err) {
  /* ⚠️ 终态那一跳有时**只落在 `onEnd` 这一条路上**（`pollTask` 是在
     `isTerminal` 那一下同时 `onTick` + `onEnd` 的，但 404 / 超时 / 网络断
     那几条只有 `onEnd`）⇒ 这里再调一次。它是幂等的：`exportPending` 里那条
     已经在 `applyRow` 里删掉了，这里就是一个 no-op。 */
  trackExportGate(row)
  const m = messages.value.find(x => x.taskId === id)
  /* 🔴 「轮询停了」有三种，**只有一种是「它不在了」**（`stores/app.js` 里那段有全表）：
     · 404 ⇒ 真不在我的作用域里了（换账号 / 被清）；
     · 终态 ⇒ 服务端的列表下次回读就不会再有它（那列只回**非终态**）。
   这两种才从钉住的列表里摘掉。⚠️ 超时/网络断**不摘** —— 一条 `waiting_human`
   的任务天生会等人等到超时，摘掉它等于把那张**带「批准」按钮的卡**扔了，
   而服务端那条待决调用还挂着。 */
  const gone = !row && err && err.status === 404
  if (row || gone) pinnedAll.value = pinnedAll.value.filter(t => t.id !== id)

  if (!row) {
    const why = err ? '（' + (err.message || err) + '）' : ''
    if (gone) {
      if (m) { m.task = null; m.unfinished = '这条任务不见了，刷新页面看看最新状态。' + why }
      else taskNotes.value.push('有一条任务不见了' + why)
      return
    }
    /* 🔴 **没读到 ≠ 它不存在**：只说明这一路轮询停了。断言的措辞必须留在
       「自动刷新停了」这个范围内 —— 说「查不到了」是编造一个结论，
       而用户会据此以为那条待决项没了（它没有，它在等人点头）。 */
    taskNotes.value.push(
      '有一条任务的自动刷新停了' + why + ' —— 它还在，点卡片上的按钮或刷新页面继续看。')
    if (taskNotes.value.length > 5) taskNotes.value.shift()
    return
  }

  /* 小结那一行**只在用户不会看到结果的时候**留：跑完并且就在这条线程里的话，
     下面那句重画会把最终答案摆上来 —— 再补一句「任务已完成」是纯噪音。 */
  const note = (extra) => {
    /* 🔴 **引号里那句话的归属必须写明**（2026-09-28 用户报障：界面上出现
       「任务「是的」已完成」，用户只回了一句「是的」⇒ 读起来像那条任务**就叫**
       这个名字）。`row.question` 是**用户那一轮的原话**，不是任务名 ——
       加一个「你问…的那条任务」的定语，误解当场消解。
       ⚠️ **原话为空时不许拼出「你问「」的」**（服务端没回这一列 / 降级路径都可能
       为空）⇒ 退回不点名的那种说法。

       🔴 **`completed` 不许单独作数**（2026-09-28 用户报障的原句就是这里拼出来的：
       「你问「cs_3c92b6b5fc5d」的那条任务已完成」）。`status === 'completed'` 的
       唯一含义是**模型把话说完了** —— 它如实回答「我没等到那件事，状态未知」时
       照样为真 ⇒ 只看 `status` 会把那种轮次说成「已完成」，而**紧跟着拼上去的
       `row.unfinished` 原文正说着"没有结果"**，一句话自相矛盾。
       ⇒ 判据 = `completed` **且** 没有 `unfinished`；有 `unfinished` 时降级成
       「已结束」+ 原因（服务端 `alerts/task_notice.py` 的站内/站外两份同款，
       **三处必须一起改**）。 */
    const q = row.question || ''
    const who = q
      ? `你问「${q.slice(0, 20)}${q.length > 20 ? '…' : ''}」的那条任务`
      : '有一条任务'
    const done = row.status === 'completed' && !row.unfinished
    taskNotes.value.push(
      who + (done ? '已完成' : '已结束')
      + (row.unfinished ? '：' + row.unfinished : '') + (extra || ''))
    if (taskNotes.value.length > 5) taskNotes.value.shift()
  }

  /* 🔴 **不在消息流里 ≠ 没有结果可看**（2026-10-05 用户报障：采集跑完，屏幕上只多了
     一句「你问「…」的那条任务已完成」，模型的答案要**刷新页面**才出来）。
     真身＝**刷新过 / 切走再回来**之后那条待决任务 —— `restore()` 只回放**轮次**、
     ⛔ 不回放任务句柄（回放出来的消息上没有 `taskId`），所以它只活在 `pinnedAll` 里，
     到这里必然找不到 `m`。而唤醒那条链**没有第二条把答案送上屏的路**：
     `awaiter.sweep_awaited` 传的是 `emit=lambda _e: None`（那边注释写着"前端靠
     任务翻终态 ⇒ 重新拉一次"）⇒ 这一支若只推一句说明就返回，答案**永远不上屏**。
     ⇒ 重画的判据必须**提到这里之前**，两支走同一个 `showable`。 */
  const sameThread = !row.conversation_id || row.conversation_id === app.conversationId
  const showable = row.status === 'completed' && sameThread && !sending.value

  if (!m) {
    /* ⚠️ 重读**自己也会失败**（网络 / 服务端）⇒ 那一档仍要留下那句话：
       否则用户既拿不到答案、也没有任何说明 —— 而"静默"正是这一支原本的病。 */
    if (showable) { reloadFromServer().then(applied => { if (!applied) note() }); return }
    note(); return
  }

  /* 🔴 **只有 `completed` 才重画整条消息流**，而且只在没在发新一轮的时候：
     服务端的轮次行是"跑完才落"的 ⇒ 被终止的任务**根本没有那一行**，
     照着服务端重画会把这个用户的问题连同半截答案一起从屏幕上抹掉
     （看起来像"我的提问丢了"）。所以：
       · completed ⇒ 从服务端重画（拿回最终答案 + 轨迹，与刷新后长得一样）；
       · 其它终态 ⇒ 保留屏幕上的东西，把卡片换成一行说明。 */
  if (showable) {
    reloadFromServer()
    return
  }
  m.task = null
  /* 🔴 `completed` 同样不许单独作数（理由逐字同上 `note()`）—— 这一支只在
     「别的会话线程跑完的」时候走到，而那一轮完全可能是**残缺**的
     （模型答了，但答的是"我没等到，状态未知"）⇒ 只有真的答完才说「已完成」。 */
  m.unfinished = (row.status === 'completed' && !row.unfinished)
    ? '任务已完成，但它属于另一条会话线程 —— 切回那条线程就能看到结果。'
    : (row.unfinished || '任务已结束。')
}

/** 从服务端重画整条消息流（与刷新页面走的是同一条路）。失败**不抛**：
    屏幕上已经有半截答案了，不该因为一次重读失败把它变成一片空白。

    🆕 返回值 = **这一趟有没有真的换上**（读到轮次并重画了）。调用方有一支
    （`onTaskEnd` 里 `!m` 那条：刷新/切屏回来的待决任务）屏幕上**本来是空的**
    ⇒ 那里失败就得退回一句说明，不能跟着一起静默（见那边的注释）。 */
async function reloadFromServer() {
  try {
    const turns = await app.loadConversation()
    if (turns.length) { messages.value = restore(turns); resetScrollAnchor(); return true }
    return false
  } catch (e) { return false }   /* 保持现状 */
}

function stopAllPolls() {
  for (const stop of polls.values()) stop()
  polls.clear()
}

/* ── 🆕「在场」心跳（挂起唤醒批）─────────────────────────────────────────
   服务端靠 `agent_tasks.last_viewed_at` 判「终局那一刻用户还在不在看」，
   不在看才推完成提醒。**服务端自己造不出这个事实**：uvicorn 的 `send()` 遇到断连
   是静默丢弃、也**不取消**任务 ⇒ SSE 生成器永远不知道自己已被抛下
   （`docs/archive/agent-cockpit-stage2-design.md` §1.1）。所以只能由这里主动打。

   🔴 **判据是「被 `watchTask` 盯着的任务」，不是「这一屏开着」**：
   `polls` 里的每一条，语义恰好就是「对话屏正在看着它」。⛔ 别改成"页面一挂载就打"
   —— 那会把在场的定义放宽成「打开过这个页面」，而它唯一的用途是决定**要不要打扰
   一个已经离开的人**；放宽的代价是通知**静默不发**。

   🔴 **间隔必须显著小于服务端的判定窗口**（这里 15s vs `agent_presence_window_s`
   默认 60s，4 倍余量）。两个数字是一对不变式：调大这里（或调小服务端那个）
   会让「人还在看着」被误判成「已经走了」⇒ 对着屏幕的人也被推一条。

   🔴🔴 **「页还开着」≠「有人在看」**（2026-09-28 用户报障：人不在那块屏前，
   服务端仍报「发起人还在场（last_viewed_at=01:19:34）⇒ 不推送」，**非要关掉页面
   才判离场**）。原实现只认「组件还挂载着」，而那件事离「人在看」很远：
     · 页在**另一块显示器**上开着、或窗口被别的窗口盖住 ⇒ 浏览器**根本不降频**
       （它仍是 active tab，`visibilityState === 'visible'`）⇒ 心跳每 15s 照打；
     · 连**切到后台标签**也只是把定时器降到 ~1 次/分，而 1 分**恰好压在**服务端
       那个 60s 窗口上（`>= 60` 才算过期）⇒ 算不算在场全凭抖动。
   ⇒ 判据补两条代理量（网页**物理上**测不到眼球，只能取代理量）：
     ① 页在后台（`visibilityState === 'hidden'`，= 最小化 / 切走了）；
     ② 这台机器上 `IDLE_MS` 内没有任何鼠标/键盘/滚轮/滚动输入。
   ⚠️ **两条都朝「判你离场」偏，也就是更容易推**那条提醒 —— 与设计稿 §6.1
   「失败方向朝推、不朝静默」同向。⛔ 别把方向反过来：把在场放宽 = 通知静默不发，
   而那正是这一列存在的理由。🪤 **代价如实登记**：盯着长答案读、手不动，
   也会被判离场而多推一条。
   ⛔ **刻意不用「窗口有没有焦点」（`document.hasFocus()`）**：两块屏正常使用时
   焦点常在另一个窗口，那会把**真正在看的人**判成离场。 */
const PRESENCE_MS = 15 * 1000

/** 多久没有任何输入就认为「人不在这台机器前」。⚠️ 与 `PRESENCE_MS` 是一对：
    它必须**显著大于** 15s（否则正常读屏时会反复在在场/离场之间抖动），
    又该在服务端 60s 窗口的量级上（它是"人还在"的代理量，不是另一个心跳）。 */
const IDLE_MS = 60 * 1000

/*: 算「人在动」的输入事件。⚠️ 全部以 `passive` 挂（它们只记一个时间戳，
   ⛔ 绝不 `preventDefault`）；`scroll` 用 **capture** —— 滚的是消息流那个 div，
   不 capture 的话窗口上收不到（气泡里的滚动同理）。 */
const ACTIVITY_EVENTS = ['mousemove', 'mousedown', 'wheel', 'keydown', 'touchstart', 'scroll']

let presenceTimer = null
/** 最近一次「人在操作这台机器」的证据（只有 `noteActivity` 写）。 */
let lastActiveAt = 0
/** 上一次心跳**真的发出去了**吗。只为一件事：判「从离场回到在场」⇒ 立刻补一跳。 */
let presenceOn = false

/** 这一跳该不该发 —— 🔴 **两条代理量的唯一判据入口**（⛔ 别散到各调用点去判）。 */
function presenceAllowed() {
  if (disposed) return false
  if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return false
  return Date.now() - lastActiveAt < IDLE_MS
}

function pingPresence() {
  /* 不该发 ⇒ **只是不发**：不抛错、不弹提示 —— 这是一条**旁路事实**，
     「他没在看」本身不是异常（`stores/app.js::markViewed` 同口径）。 */
  if (!presenceAllowed()) { presenceOn = false; return }
  presenceOn = true
  for (const id of polls.keys()) app.markViewed(id)
}

/** 有人动了（鼠标/键盘/滚轮/滚动/窗口重新获得焦点/从后台切回来）。 */
function noteActivity() {
  lastActiveAt = Date.now()
  /* 🔴 从「判成离场」回到「在场」时**立刻补一跳**，不等下一个 15s：
     否则「人刚回到屏幕、任务恰好在这 15s 里跑完」会被判成不在场而多推一条
     —— 恰好是这套判据最不该出错的那一瞬间。
     ⚠️ 已经 `presenceOn` 时这里**只更新时间戳、不发 POST**：`mousemove` 每秒
     都在跑，每次都发就是一个 POST 风暴（而且那会把「在场」变回"靠鼠标刷出来的"）。 */
  if (!presenceOn) pingPresence()
}

function onVisibilityChange() {
  /* 切走（`hidden`）**不补时间戳** —— 那正是要判的那件事；
     切回来走 `noteActivity()`（它会补一跳）。⚠️ `focus` 在切标签时**不一定**
     补发，所以这条监听不能省。 */
  if (document.visibilityState === 'hidden') return
  noteActivity()
}

function startActivityWatch() {
  for (const ev of ACTIVITY_EVENTS) {
    window.addEventListener(ev, noteActivity, { passive: true, capture: true })
  }
  // ⚠️ **刻意不听 `blur`**：焦点去别的窗口 ≠ 人走了（两块屏是常态，
  //    「窗口没焦点」正是上面那段里**不用**的那个判据）。
  window.addEventListener('focus', noteActivity)
  document.addEventListener('visibilitychange', onVisibilityChange)
}

function stopActivityWatch() {
  for (const ev of ACTIVITY_EVENTS) {
    // ⚠️ 移除必须带上 `capture: true`（`passive` 不参与匹配）—— 漏了它监听**静默留着**，
    //    这一屏卸载后每次 mousemove 还在跑一遍 `noteActivity`。
    window.removeEventListener(ev, noteActivity, { capture: true })
  }
  window.removeEventListener('focus', noteActivity)
  document.removeEventListener('visibilitychange', onVisibilityChange)
}

/** 起心跳（幂等）。⚠️ 一登记任务就**立刻**打一次，不等第一个 15s：
    服务端把「从没看过」（`NULL`）判成**不在场**，等那一跳的话，任何一个
    短于 15s 就跑完的任务都必然被判成「用户不在」而多推一条。
    🔴 所以 `lastActiveAt` 必须在这里补初值（他刚发完/刚进这一屏，人在）：
    留着 `0` 的话 `presenceAllowed()` 恒假 ⇒ 那个「立刻打一次」**静默变成不发**，
    而现场表现与"压根没接线"一模一样。
    （页在后台时那一跳仍会被 `presenceAllowed()` 拦下 —— 这是对的：登记也可能
      发生在用户切走之后的后台回读里。） */
function ensurePresence() {
  if (disposed || presenceTimer) return
  lastActiveAt = Date.now()
  startActivityWatch()
  pingPresence()
  presenceTimer = setInterval(pingPresence, PRESENCE_MS)
}

function stopPresence() {
  if (presenceTimer) { clearInterval(presenceTimer); presenceTimer = null }
  stopActivityWatch()
  presenceOn = false
}

/* 气泡里那两个按钮（只在**流还没结束**时出现）。
   ⚠️ 点下去只置一个**本地**的"正在请求"提示，不本地改任务状态：真正的状态由
   服务端回读（`control_req` 那一列），而这一刻任务确实还在跑 —— 本地改成
   "已暂停"就是界面领先于事实（那正是设计稿要求有第三态的原因）。 */
async function pauseRun(m) {
  m.controlPending = 'pause'
  try { await app.controlTask(m.taskId, 'pause') } catch (e) {
    m.controlPending = ''
    m.err = '暂停请求失败：' + ((e && e.message) || e)
  }
}
async function stopRun(m) {
  m.controlPending = 'stop'
  try { await app.controlTask(m.taskId, 'stop') } catch (e) {
    m.controlPending = ''
    m.err = '终止请求失败：' + ((e && e.message) || e)
  }
}
/** 卡片里的动作（批准/拒绝/恢复/终止）已经自己处理了失败提示 —— 这里只负责
    立刻回读一次任务列表，别等下一个轮询周期（用户刚点了按钮，界面要马上有反应）。
    🔴 **绝不在这里重画消息流**：这些动作回的是 202（已受理），此刻任务多半
    还在跑 —— 照着服务端重画会把带着那张卡的消息行整个换掉（用户看到"我刚点的
    那个框没了"），而任务其实正在按他的意思继续。重画只发生在 `onTaskEnd`。 */
function onTaskChanged() {
  refreshTasks()
  messages.value.forEach(m => { if (m.taskId) watchTask(m.taskId) })
}

/* ── markdown 渲染 ──────────────────────────────────────────────────────
   🔴 2026-10-07：实现**搬到了 `lib/md.js`**（`renderMarkdown`）—— 「文件」屏的预览
   也要渲染同一批不可信文本，两处各写一份的话，将来某一道防线只在一边加固、另一边
   **静默少一道**（而它看起来完全正常）。两道防线（转义 `<` + DOMPurify）与
   那句 fail-closed 的推理都在那个文件里，改渲染请去那儿改。 */
import { renderMarkdown as render } from '../lib/md.js'

/* ── Mermaid 内联渲染（2026-10-23）─────────────────────────────────────────
   `<script setup>` 里导入的 `vMermaid` 自动注册成 `v-mermaid` 指令。
   它只做「代码块 → 图 + 下载按钮」，⛔ 不碰 markdown 渲染本身（那是 `lib/md.js` 的事）。 */
import { vMermaid } from '../lib/mermaid.js'

/* ── 数据图表内联渲染（2026-10-23，S10b-B2）─────────────────────────────────
   `v-chart` 把 ```chart 围栏画成 ECharts 图。**option 是服务端给的**
   （`done` 帧的 `charts` / REST `restore()` 的 `charts`），前端只负责画 ——
   见 `lib/chart.js` 模块头那条「⛔ 别在这边建 option」。 */
import { vChart } from '../lib/chart.js'

/* ── 贴底滚动 + 「回到最新」（2026-10-05）───────────────────────────────────
   🔴🔴 **`scrollToEnd()` 自本日起是"有条件的"**。以前它**无条件**把用户拽到底 ——
   于是"往上翻着看历史"这件事根本做不成（下一个 token 一到就被拽回去），
   那颗"回到最新"的按钮也就没有存在的余地。现在的规则与 NL2SQL 首页那颗
   `<scroll-bottom-fab>`（`static/js/app.js:910`）一致：
   **近底部 ⇒ 跟着走；离底部远 ⇒ 一个字都不动，只把按钮亮出来。**

   ⚠️ 判据读的是 `lastDist`（**上一次 scroll 事件**测到的距底距离），⛔ 不是**当场**
   量一次：本函数绝大多数调用发生在**内容刚变多之后**，当场量到的已经是"变高之后"
   的距离 —— 恒≈0，等于永远贴底，正是要修掉的那个行为。`lastDist` 由 `onListScroll` 维护。
   ⚠️ `lastDist == null`（首屏 / 刚换过线程）按"贴底"处理：那两处本来就该在底部。 */
const JUMP_NEAR = 120           // 距底这么多像素以内 ⇒ 认为"用户在跟最新"
let lastDist = null             // 上一次 scroll 事件测到的距底距离（px）
const showJump = ref(false)

function onListScroll() {
  const el = listEl.value
  if (!el) return
  const d = el.scrollHeight - el.scrollTop - el.clientHeight
  lastDist = d
  showJump.value = d > JUMP_NEAR
  syncPinnedQ(el)
}

/* ── 🆕 悬停问句条（2026-10-07）───────────────────────────────────────────
   用户报的原话：「有时候回答内容一旦很长，用户问题我得往上不停去找。……
   不停往上滑时，用户问题也会不停变化；如果当前回复内容所对应的用户问题在同一页面，
   则不需要。」

   🔴 判据 = **最后一条已经完全滚出上沿的用户气泡**（它的底边在容器顶之上）。
   ⛔ 不是"最靠上那条可见的"、⛔ 不是"离中间最近那条" —— 用户正读一段长回答时，
   下一条问句往往刚露个头（内容一个字还没读），按那两条口径会把沿上的字换成
   **你还没读到的那一问**，看着像是"条上的字提前跳了"。
   ⛔ 也别加"距底多近就藏起来"：用户要的是"这一问自己看不见了才补一条"，
   与到底不到底无关 —— 最后一问的长回答读到末尾时，它照样该在。

   🔴🆕 2026-10-07 二次（用户第二句：「如果当前页面问题和回答都在同一页面下，都能看得到，
   其实就不需要展示对应问题了啊。我主要是回答内容过长时，当前页面只能看到回答内容
   看不到问题时才需要展示」）—— 这一句其实是把用户**第一句里那半句**又指了一遍：
   「**如果当前回复内容所对应的用户问题在同一页面，则不需要**」。第一版只做了前半段
   （"这一问滚出去了就补一条"），**漏了后半段**。
   ⚠️ 表现（多轮对话、坐在底部）：视口里 `Q3 + A3` 明明都在，条上却钉着**更早的 Q2**
   —— 它确实是"最后一条越过上沿的"，但用户正在读的那一段对应的是 Q3，而 Q3 看得见。
   用户看到的是一句**与自己眼前内容无关**的问句，只会当成"这条怎么老是在"。
   ⇒ 所以循环里那句 `break` 之前要多判一次：**那条露头的问句自己是不是还看得见**
   （`r.top < 视口底`）。看得见 ⇒ `mi = -1`（一条都不钉）。
   ⚠️ 判"看得见"只能用 `bottom` 之外再加一个 `top`：只判 `bottom > top` 的话，
   一条**在视口下方还没滚到**的问句也算进来 ⇒ 读 A2 中段时（Q2 在上、Q3 在下）
   条会**整个不出现** —— 而那正是用户要它出现的时候。
   ⚠️ 也⛔ 不是"距底多近就藏"：坐在最底部、而最新那一问也滚出去了（超长回答）时，
   它照样该在（同上面那条）。

   ⚠️ 只在 `onListScroll` 里算（与 `showJump` 同一趟，读的是**当下**的滚动位置）。
   ⛔ 别挪进 `scrollToEnd` 的 `nextTick`：那里读不到座位 —— 往 `scrollTop` 赋值是
   **异步生效**的，当场量到的是赋值**之前**的位置（`lastDist` 那条注释里的同一笔账）。
   📌 自动贴底滚动（`el.scrollTop = …`）与 `jumpToLatest` 的平滑滚动**都会**触发
   scroll 事件 ⇒ 那两条路不用另外调一次。
   ⚠️ 换线程 / 重载必须清零（`resetScrollAnchor`）—— 与 `showJump` 同因：不清的话，
   新线程没滚动过 ⇒ 沿上留着一句**上一个会话的问句**，而它的下标在本线程里
   指向另一条消息（点一下会跳到不相干的地方）。 */
const pinnedQ = ref('')    // 要钉在沿上的那句话（空串 = 不显示）
const pinnedMi = ref(-1)   // 它是 `messages` 里的第几条（点了就回到它）

function syncPinnedQ(el) {
  const box = el.getBoundingClientRect()
  let mi = -1
  /* 文档序 ⇒ 碰到第一条**没有**完全越过上沿的就该停：它后面的只会更低。 */
  for (const n of el.querySelectorAll('.msg.user')) {
    const r = n.getBoundingClientRect()
    if (r.bottom > box.top + 1) {
      /* 🔴🆕 2026-10-07：这一条**还看得见**（顶边在视口底之上）⇒ 一条都不钉。
         见函数头那句「当前回复内容所对应的用户问题在同一页面，则不需要」。 */
      if (r.top < box.bottom) mi = -1
      break
    }
    mi = Number(n.dataset.mi)
  }
  pinnedMi.value = mi
  const m = mi >= 0 ? messages.value[mi] : null
  pinnedQ.value = m ? m.text : ''
}

function scrollToEnd(force) {
  const stick = force || lastDist == null || lastDist <= JUMP_NEAR
  nextTick(() => {
    const el = listEl.value
    if (!el) return
    if (stick) { el.scrollTop = el.scrollHeight; lastDist = 0; showJump.value = false }
    else showJump.value = true
  })
}

/* 用户自己点的那一下 —— **点完重新贴底**（`lastDist = 0`），所以模型接着吐字会照旧
   跟着滚，⛔ 不会出现"点回去了、又被留在半路"。 */
function jumpToLatest() {
  const el = listEl.value
  if (!el) return
  lastDist = 0
  showJump.value = false
  el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
}

/* 🆕 悬停问句条上点一下 —— 回到那一问。
   走既有的 `locateTurn`（`block:'center'` + 闪一下），⛔ 不另写一套跳转：
   它本来就是"从过程面板定位到某条消息"的那只手，而这里要的是同一件事。
   ⛔ 不用手动把沿上的条收起来：那一问跳进来就可见了，滚动事件自己会重算
   （见 `syncPinnedQ` 的判据）—— 手动清反而会在"平滑滚动还没走完"时闪一下。 */
function jumpToQuestion() {
  if (pinnedMi.value >= 0) locateTurn(pinnedMi.value)
}

/* 消息流被**整块换掉**（重新载入 / 新建对话 / **切换线程** / 删掉当前线程）时把锚点清零
   —— 否则上一个线程里"用户翻到半路"的那个距离会留到新线程上，表现是
   **新线程的第一个气泡不跟着滚到底**（看着像"发出去没反应"）。
   🔴 调用点**三个**：`reloadFromServer`(:656) / `onPickConversation`(:944) / `startNew`(:1146)
   —— 「删掉当前那条」走的是**同一个** `onPickConversation('')`，⛔ 不是第四处。
   ⚠️ 上面那三处**只有两处**紧跟一句 `scrollToEnd()`（`onMounted` 那条独立的路上也有一句）。
   📌 2026-10-06 补的是 `onPickConversation`：它此前只清锚点、**不滚**
   ⇒ "从浮层切过去"停在最上面一条（用户报的），而**刷新页面反而正常** —— 差别就在这句。
   ⚠️ 这个数字被 `checks/chatjump_struct_check.js` 按"带括号的出现次数"数着
   （定义 1 + 调用 3 = **4**）⇒ 加调用点时**那条检查要一起改**，
   不然 CI 先红在检查上，而不是红在功能上。
   ✅ **实测（2026-10-05，当场跑过）**：那个计数是**带注释剔除**的
   （`blankRanges(script, jsAst.comments)`）—— 往注释里塞一句带括号的写法，
   不剥 5 / 剥了 4 ⇒ 注释**不进计数**。
   🔴 **订正**：此处原先写着"注释剔除挡不住注释里这一处、写进去就从 4 变 5"——
   **那是错的**。当时 `4→5` 的真因是我在 `onPickConversation` 里写了**两处**调用
   （`id === ''` 与成功各一支），合并成尾部一处之后就好了。
   ⛔ 别再按那个错的因果去改这里的措辞。 */
function resetScrollAnchor() {
  lastDist = null
  showJump.value = false
  /* 🆕 悬停问句条与 `showJump` 同因、**必须一起清**：换线程后没滚动过 ⇒ 没有任何
     scroll 事件 ⇒ 沿上会留着**上一个会话的问句**（而下标已经指向新线程的另一条消息，
     点一下会跳到不相干的地方）。理由详见 `syncPinnedQ` 上方那段。 */
  pinnedQ.value = ''
  pinnedMi.value = -1
}

/* ── 🆕 历史对话（2026-10-05）───────────────────────────────────────────── */
const showHistory = ref(false)

function toggleHistory() { showHistory.value = !showHistory.value }

/** 浮层点了一行（或删掉了当前那条 ⇒ 传 `''`）。
 *
 *  🔴🔴 **指针与 `messages` 必须一起换，而且只在这一处换。**
 *  `conversationId` 在 store、`messages` 在这里（`ChatView` 的局部 `ref`）——
 *  `stores/app.js` 那三个动作只能保证"**要么抛错、要么指针已经换好**"，
 *  **"一起换"这件事只能由这个函数安排**：
 *  · 先 `await` 取轮次（失败 ⇒ store 抛错、指针没动 ⇒ 这里什么都不改，屏幕上还是原来那条）；
 *  · 取到了才动 `messages` + 清锚点 —— 与 store 里那次赋值处在**同一个 tick**，
 *    Vue 批处理 ⇒ 中间态**不会被渲染出来**。
 *  ⛔ 别把 `messages` 的赋值散到别处（先换 id 再取失败 ⇒ **屏幕上还是 A 的内容、
 *  下次提问却写进 B**，比"没切换成功"糟得多，而且**不报错**）。
 *
 *  ⚠️ `''`（删掉当前那条）**不走网络**：store 已经清好指针了，这里只需把屏幕清空。 */
async function onPickConversation(id) {
  showHistory.value = false
  if (id && id === app.conversationId) return    /* 点的是当前那条 ⇒ 无事发生 */

  let turns = []
  if (id) {
    try {
      ;({ turns } = await app.switchConversation(id))
    } catch (e) {
      /* 🔴 失败**绝不**碰 `conversationId` / `messages`（两样都还是原来那条）。
         说出来是必须的 —— 静默的话用户会以为"点了没反应"。 */
      app.t('打开这条对话失败：' + ((e && e.message) || e), 'error')
      return
    }
  }
  /* 🔴 **唯一**一处同时换"屏幕内容 + 滚动锚点"的地方 —— 两条分支（切到某条 / 删掉当前
     那条 ⇒ `id === ''`）合流到这里，⛔ 别各自写一份：两份实现迟早只改一份。
     ⚠️ `id === ''` 时**不发网络请求**：store 已经把指针清好了（`removeConversation`），
     这里只需把屏幕清空 —— 服务端的空串态本来就是合法的（不是 404）。 */
  messages.value = id ? restore(turns) : []
  resetScrollAnchor()
  /* 🆕 2026-10-06（用户：「切到历史对话，直接展示最新消息吧，目前是最上面的消息」）
     —— **换完线程要贴底**。
     🔴 这一句**不是**可选的收尾：`messages` 被整块换掉之后，滚动容器里那批 DOM 节点
     也跟着换了一批，`scrollTop` **不会**自己跑到新内容的底部（实测表现 = 停在顶部，
     也就是用户报的"显示最上面的消息"）。`onMounted` 那条路(:1423)一直有这一句，
     所以**只有"从浮层切过去"这一条路**是漏的 —— 首屏刷新反而正常，这正是它难被发现的原因。
     ⚠️ 顺序**不能反**：`resetScrollAnchor()` 先把 `lastDist` 清成 `null`，
     `scrollToEnd()` 才按"刚换过线程 ⇒ 贴底"走（那条判据见函数上方注释）；
     倒过来写的话它读到的还是**上一条线程**的距底距离 —— 用户在上一条里翻到半路，
     新线程就正好不贴底。
     ⚠️ `id === ''`（删掉当前那条）**也走这一句**：那时 `messages` 是空的，`scrollToEnd`
     无害。合并在这里是为了让"两条分支只有一个出口"这条纪律继续成立（见上面那段）。 */
  scrollToEnd()
  input.value = ''
}

/* ── 中栏两块过程信息的折叠（2026-09-29 立，2026-09-30 **规则翻转**）──────────
   🔴 **现在的规则 = 「这一轮还需要你动作吗」**：**还需要**（正在跑 / 暂停 / 等人工确认 /
   等采集）⇒ 展开；**已经终结**（成功 / 失败 / 被终止 / 超时 / 触顶）⇒ **收起**；
   **用户手动点过之后永久听他的** —— 三态 `null`（未表态）/ `true` / `false`。

   🔴🔴 **2026-09-30 翻案记录（⛔ 别按旧口径改回去）**：9-29 那版是「跑完且**全绿**才收；
   有失败 / 未得出结论 ⇒ 保持展开」，于是**超时与触顶**（`loop.py` 的 `unfinished` 那两档）
   一律展开。用户当天报障「我看到处理超时，并没有折叠思考过程」并明确：**终局即收（含失败）**。
   ⇒ 判据从 `status !== 'completed'` 换成 `!isTerminal(status)`，而 store 的
   `TASK_TERMINAL = ['completed','failed']` **正是**「不需要你再做任何事」那两个。
   ⚠️ 这条**翻转**了当初那句注释（"用 isTerminal 会把失败算成全绿、正好说反"）——
   那句话在旧规则下是对的，新规则下它的**前提**没了：现在就是要让 failed 也收。
   为什么敢收：**原因不在折叠块里** —— 超时/触顶/终止的说明落在 `.answer-foot`
   （模板里 `m.unfinished` 那一行，在 `<details>` **外面**），失败另有 `m.err` 横幅，
   任务卡与收件箱也都还说了一遍 ⇒ 收起的是**证据**，不是**结论**。

   ⛔ **别改回 `@toggle` 记用户意图**：`toggle` 在**程序性**改 `open` 时一样派发
      （HTML 规范：设置 `open` 会 queue 一个 details toggle event task），而**挂载**时
      Vue 会对每个 prop 无条件写一次（`shouldSetAsProp` 的 `key in el` ⇒ `patchDOMProp`
      的 `el.open = …`）⇒ 那记合成 toggle 一进来就把三态钉成「用户开过」⇒
      **跑完永不收起**，而界面上看着完全正常。用 `@click`：它只在**人**那一侧派发
      （鼠标点 / `<summary>` 聚焦后 Enter·Space 的合成 click）。
   ⛔ **取反的是「当前绑定的那个值」，⛔ 不是 `details.open`**：click 的默认动作
      （真正切换 `open`）在事件派发**之后**才跑 ⇒ 监听器里 DOM 还是**旧**值。取反现值
      与那个时序无关；读 DOM 只在猜对时序时才对。 */
function busy(m) {
  /* 这一轮「还需要你动作 / 还没结束」吗 —— 过程卡与模型思考共用。
     🔴 `m.task` **不能省**：`paused` 那一帧把 `m.streaming` 置 false，却**不设**
     `m.unfinished`（那句话进了 `m.task.unfinished`）⇒ 少了它就会把「正在等你批准 /
     恢复」的那一轮当成终局收起来 —— 而那恰恰是最该看见的一轮
     （那张卡上带着「批准 / 恢复」按钮，收起的是按钮的上下文）。

     🔴🔴 有卡的时候看的是**卡的终态**（`!isTerminal`），⛔ 不是「有没有卡」：`m.task`
     一旦被写就**不会自己消失**（`paused` 那一帧写一张 stub，轮询的 `applyRow` 又把
     权威行贴上去），而清掉它的只有 `onTaskEnd` 那两条支路之一 —— `reloadFromServer()`
     **失败时 `catch` 是静默的**，那两条都可能不落地。⇒ 只判存在的话，**任何走过一次
     暂停的轮次都会永远展开**，看起来就像"折叠没生效"。
     实测（2026-09-29 用户报障「跑完还是展开状态」）：那一轮日志是
     `第 3 轮被平台中断（approval）` → `（await）` → `完成 iters=6 … unfinished=False`
     ⇒ 四项里 `streaming` / `err` / `unfinished` 全为假，唯一为真的就是那张残留的任务卡。

     🔴 `m.unfinished` 只在**没有卡**的那一支上生效，⛔ 不再无条件拦折叠（2026-09-30 翻转）：
     有卡时它已经被"卡是不是终局"这个更准的事实覆盖，而它恰恰是**超时 / 触顶**两档
     唯一的佐证（那两档的服务端状态是 `completed`）⇒ 无条件拦就等于"超时永不折叠"，
     也就是用户当天报的那个现场。没卡时它仍然要拦：那一支（`onTaskEnd` 的降级路径）
     除了这句话**没有任何别的信号**，而它既可能是「任务已暂停」（要动作）、也可能是
     「这条任务不见了」⇒ 拿不准时展开是安全的那一侧。

     ⚠️ 现状是**终局即收（含失败）** —— 翻转的理由与代价写在上面那段注释里，⛔ 别改回去。 */
  return m.streaming || m.err
    || (m.task ? !isTerminal(m.task.status) : !!m.unfinished)
}

/** 单张过程卡：`p.open` 缺键 / `null` = 没碰过 ⇒ 跟随默认。 */
function procOpen(m, p) {
  /* 🔴 必须是**宽松的** `!= null`：`p.open` 只在用户点过之后才被创建（`send()` 与
     `restore()` 的 map 都**不**写这个键）⇒ 写成 `!== null` 会把 `undefined` 读成
     「用户明确选了关」⇒ **每一张卡永远收起**，而界面看起来只是「没展开」、不报错、
     像是默认值生效。
     `status !== 'ok'` 那条同时盖住「调用中」与「失败」，也盖住**永远停在 `running`**
     的那一种（SSE 流被掐断而没有终帧时）：那一次调用**从没回来**，不该被算成全绿。 */
  if (p.open != null) return p.open
  if (p.status !== 'ok') return true
  return busy(m)
}

/** 模型思考：跑完就收 —— 它原来的立论「思考的价值就在于边跑边看」只对跑的时候成立。 */
function thinkOpen(m) {
  if (m.thinkOpen != null) return m.thinkOpen
  return busy(m)
}

/** 右栏 Trace 面板点「定位」时把那一轮滚出来并闪一下。
 *
 * 🔴 **靠下标（`data-mi`），不靠轮次 id** —— 面板与中栏用的是**同一个 `messages`
 * 数组**（同一份状态、同一个 tick 渲染），所以下标精确。轮次 id 只有回放出来的
 * 那一轮有（`done` 帧不带行 id，见 `runner.py::_emit_terminal` 的载荷）
 * ⇒ 用 id 定位会让**实时**那一轮点了没反应，而那正是最需要定位的一轮。
 *
 * ⚠️ 找不到就静默返回：定位失败只该是"没滚过去"，不该弹一条错。
 */
function locateTurn(mi) {
  const el = listEl.value && listEl.value.querySelector(`[data-mi="${mi}"]`)
  if (!el) return
  el.scrollIntoView({ block: 'center', behavior: 'smooth' })
  // 重排一次再挂 class：连点两下时，第二次的 remove+add 在同一个 tick 里
  // 浏览器只看得到"还是那个 class"，动画不会重播（表现为"第二次点了没反应"）。
  el.classList.remove('flash')
  void el.offsetWidth
  el.classList.add('flash')
  if (flashTimer) clearTimeout(flashTimer)
  flashTimer = setTimeout(() => el.classList.remove('flash'), 1600)
}

/* 「复制答案」。复制的是 `m.answer`（**原始 markdown**，见模板里那段理由）。
   🔴 **失败必须说话**：剪贴板权限被拒 / 非安全上下文 / 浏览器不支持，
   三种都表现为"点了没反应"，而用户会以为"复制好了"、粘出来是空的。
   这是判据「用户据此改变行为才弹」的正例（他得改成手动选中）⇒ 用 toast。
   ⚠️ `copiedAt` 用 `Date.now()` 而不是 `true`：连点两次时时间戳会变，
   按钮的 `:style` 因此重新求值（只要布尔值的话，第二次点击界面上什么都不会发生）。 */
async function copyAnswer(m) {
  const ok = await copyText(m.answer)
  if (!ok) { app.t('复制失败：请手动选中答案文本。', 'error'); return }
  /* 同时只留一个「已复制」：换一条答案再复制时，把上一条的标记清掉
     —— 否则一串答案会**同时**亮着绿字，那时它就不再是"刚刚发生了什么"的反馈了。 */
  messages.value.forEach(x => { x.copiedAt = null })
  m.copiedAt = Date.now()
  if (copyTimer) clearTimeout(copyTimer)
  copyTimer = setTimeout(() => { m.copiedAt = null; copyTimer = null }, 2500)
}

function autoGrow() {
  const el = taEl.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = Math.min(el.scrollHeight, 140) + 'px'
}

function fill(q) {
  input.value = q
  nextTick(autoGrow)
  taEl.value && taEl.value.focus()
}

/* ── 刷新恢复：把服务端持久化的轮次还原成消息流 ──────────────────────────
   🔴 过程卡由 `trace` 重绘，字段名必须与 SSE `tool_result` **逐字一致**
   （`tool` / `ok` / `elapsed_ms` / `summary`）—— 恢复出来必须和实时看到的长得一样，
   否则这个功能唯一要保证的事就没了。`args` 取自 `tool_call` 那一帧的同名字段。
   `trace` 里**没有 `idx`**（那是流内配对进度用的），下标用数组位置补。 */
/* 🔴 **两条到达路径的唯一入口**（P1-5）：`done` 帧（实时）与 REST 轮次行（刷新恢复）。

   此前这一小块在 `restore()` 与 `done` 分支各写一遍，而两边的**载荷键名不同**：
   实时那份轨迹叫 `agent_trace`、恢复那份叫 `trace`；耗时一边叫 `total_elapsed_ms`、
   另一边叫 `elapsed_ms`。于是「只改一处」的代价不是多写几行，而是**同一次调用在
   同一屏上有两种说法** —— v0.112.0 就正是这么坏的（实时那一轮永远显示「未调用工具」）。
   ⇒ 取键交给调用点（它们各自清楚自己的载荷），**归一放在这里一份**。
   ⚠️ 缺键一律兜成 0 / 空数组（存量行、降级路径）；⛔ 别在该兜底处编默认值。 */
function mergeMeta({ iters, elapsedMs, trace, rounds }) {
  return {
    iters: iters || 0,
    total_elapsed_ms: elapsedMs || 0,
    trace: trace || [],
    rounds: rounds || [],
  }
}

/** 🆕 P2-①：落库的研判图记录 → 内嵌卡要的 `m.eg`。**两处共用的唯一归一化点**
    （`restore()` 与 `entity_graph` 的 `done` 分支）—— 各写一份就会漂，
    症状是「刷新后那张卡少个图例 / 少个收口原因」而界面看起来只是"信息不全"。
    ⚠️ `steps` 落库的是**步数**（不是步列表）：内嵌卡只用得到"几步"。
    ⚠️ 没有 `graph` 就是 `null`（⛔ 别给空对象：模板用 `v-if="m.eg"` 判它）。 */
function egFromGraphRecord(rec) {
  if (!rec || !rec.graph) return null
  return {
    graph: rec.graph,
    legend: rec.legend || {},
    stats: rec.stats || null,
    steps: (rec.stats && rec.stats.steps_used) || rec.steps || 0,
    done: true,
    termination: rec.termination || null,
    // 问题落库了（`graphs[].question`）⇒ 刷新后的卡也能「去图谱页」并带上问题。
    question: rec.question || '',
    // 🆕 取证摘要（`graphs[].brief`）：回放卡导出**部分证据包**时要带上
    // （`brief.md` 照抄它）。缺了这一句，回放卡导出的包里摘要就是"未携带"，
    // 而屏上的卡明明有摘要 —— 包里说没有、界面说有，是两份证据。
    brief: rec.brief || '',
    // 🔴 证据包载荷**只在实时那条路有**（下面 `entity_graph.done` 里带上），
    //    刷新恢复时是 `null` —— 落库只存了步数（`_remember_graph`），没有步骤明细。
    payload: rec.payload || null,
  }
}

function restore(turns) {
  const out = []
  for (const t of turns) {
    out.push({ role: 'user', text: t.question || '' })
    out.push(reactive({
      role: 'assistant',
      procs: (t.trace || []).map((p, i) => ({
        idx: String(i),
        tool: p.tool || '',
        args: p.args || '',
        status: p.ok ? 'ok' : 'fail',
        summary: p.summary || '',
        ms: p.elapsed_ms || 0,
        // 🆕 批 10：与 SSE 那一遍**同一个键、同一个口径**（缺键 = 未知，⛔ 不 `|| 1`）
        // —— 这两处必须同改，否则「实时看到重试过 2 次」与「刷新之后什么都没有」
        // 就是同一次调用的两个说法。
        attempts: p.attempts,
      })),
      answer: t.answer || '',
      // 🆕 S10b-B2：这一轮的图（`[{"src","option"}]`，服务端建好的 option）。
      // 🔴 与 `done` 分支那一处**必须同时存在**：只做一处就是「实时有图、刷新没图」，
      // 而那一对不一致是本文件已经栽过的坑（见 `rounds` 那段）。
      // ⚠️ `_turn_dict` 已经把 NULL 收敛成 `[]`，这里再兜一次是防旧服务端。
      charts: Array.isArray(t.charts) ? t.charts : [],
      // 🆕 P2-①：这一轮的研判图（`agent_turns.graphs`，落库时是**列表**）。
      // 🔴 与 SSE `entity_graph` 那一支**必须同时存在**：只做一处就是
      // 「实时有图、刷新没图」（同 `charts` / `rounds` 那两对）。
      // ⚠️ 一次 run 可能调多次 `entity_graph`（落库留最近 3 张）⇒ 与实时那一遍
      // 同一个取舍：**最后一张说了算**（`m.eg` 是单张卡，见 `entity_graph(evt, m)`）。
      eg: (Array.isArray(t.graphs) && t.graphs.length)
        ? egFromGraphRecord(t.graphs[t.graphs.length - 1]) : null,
      thinking: '',
      // 🔴 服务端的行 id / 落库时间**只给右栏导出用**（`turnId` / `createdAt`），
      // 界面上不显示。实时那一轮这两个是空的 —— `done` 帧不带它们，
      // ⛔ 别为了"补齐"去编一个：导出文件里如实写着 null 是什么含义。
      turnId: t.id || '',
      createdAt: t.created_at || '',
      // `restored: true` 只表示「这条是从服务端回放出来的」—— 模板靠它显示
      // 「思考未留存」那一行（见模板里那段说明）。⛔ 别用 `!thinking` 代替它：
      // 实时那一轮**也可能**没有思考（非 OpenAI 兼容 provider / 全是工具调用），
      // 那时说"未留存"同样是编造。
      restored: true,
      notes: '',
      unfinished: t.unfinished || '',
      err: '',
      // 🆕 `rounds` = 每个「要了工具的轮」里模型自己说的话（`[{iter, text}]`），
      // 右栏 Trace 按 `iter` 并进轮分组 —— 回答「为什么又开了一轮」。
      // 🔴 **这一处与 `done` 分支那一处必须同时存在**：只做一处就是
      // 「实时有、刷新没有」（那一对不一致是本文件已经栽过的坑，见 `done` 里那段）。
      // ⚠️ `rounds` 的 `|| []` 兜的是**存量行**：这一列加之前落的轮次在库里是 NULL，
      // 服务端 `_turn_dict` 已经兜成 `[]`，这里再兜一次是防旧服务端/降级路径。
      // 🔴 形状归一在 `mergeMeta()`（与 `done` 分支共用，见那段注释）。
      meta: mergeMeta({
        iters: t.iters,
        elapsedMs: t.elapsed_ms,   // ⚠️ REST 这一侧叫 elapsed_ms
        trace: t.trace,            // ⚠️ REST 这一侧叫 trace（实时叫 agent_trace）
        rounds: t.rounds,
      }),
      // 🆕 批 ⑦：**临时**那一份轮级步号（来自实时流的 `round_start` / `round_end`）。
      // 🔴 翻历史这一路**必须是空的**：回放出来的轮次，步号就在上面 `meta.rounds`
      // 那些行里（服务端落库时一并写进去的）—— 这里再填一份就是第二个真值源，
      // 而两份迟早不一致（比如流程改版后 `roundSteps` 是新 M、落库那份是旧 M）。
      // ⚠️ 留着这个空对象只为**形状一致**（`TracePanel.build` 无条件读它）。
      roundSteps: {},
      // 🆕 2026-11-08 同一条纪律：实时副本（每轮正文 / 模型耗时）**翻历史必须为空**
      // —— 权威值就在 `meta.rounds` 里，这里再填一份就是第二个真值源。
      roundLive: {},
      streaming: false,
    }))
  }
  return out
}

/** 「新对话」—— 见 composer 里那段说明：必须落服务端。 */
async function startNew() {
  if (sending.value) return
  try {
    await app.newConversation()
  } catch (e) {
    // 🔴 失败**必须说出来**：吞掉的话界面清空了、服务端没建，
    // 用户刷新一下又回到旧线程，会以为是「新对话坏了」而不是「刚才没建成」。
    app.t('新建对话失败：' + ((e && e.message) || e), 'error')
    return
  }
  messages.value = []
  resetScrollAnchor()
  input.value = ''
  nextTick(() => { autoGrow(); taEl.value && taEl.value.focus() })
}

function cancel() {
  if (abortCtl) abortCtl.abort()
}

/* ── 流内每一帧的处理体（**表驱动**，路线图批 5 后半）─────────────────────────
   🔴 这个对象的**键集**必须与 `lib/agent-events.js::HANDLED` 逐字相同 —— 那条相等由
   `checks/agentevent_struct_check.js` 钉着（前端这一半没有 eslint / vitest，检查脚本
   是唯一真检查）。
   起因：这里原本是一条 if/else 链，服务端加一帧而链上没跟，就是**静默丢掉**：
   界面照常转、只是少一块内容，构建全绿、控制台一声不响（轮级事件批 2/3 撞的正是它）。
   ⛔ 别退回 if/else 链：链式写法里「没写这个 stage」与「有意不管」长得一模一样，
   而这两种情况的正确处置完全相反 —— 前者要报出来，后者必须安静。 */
const HANDLERS = {
  /** 🆕 阶段 2：**流的第一帧**，把任务 id 交给前端。
     🔴 它是「调用中暂停」唯一可能的入口：在此之前 `task_id` 只出现在终止帧里，
     而那时任务已经停了 —— 没有这一帧，跑着的时候就没有按钮可点。 */
  task(evt, m) { m.taskId = evt.task_id || '' },

  /** 🆕 P2-①：研判图谱（`entity_graph` 工具）把图**推回对话**。
     🔴 三档 `phase`：`start`（预算已定）/ `step`（第几步跑完，只喂进度）/ `done`（整张图）。
     图**只在 `done` 到**，所以前两档不能建画布 —— 建了就是一张空图在那儿转圈。
     ⚠️ 图例（`legend`）跟着 `done` 一起下发（后端从 `query_started` 攒下来的）：
     缺了它点会全部画成中性灰，而图仍然"画出来了"，没人会报错。 */
  entity_graph(evt, m) {
    const eg = m.eg || (m.eg = { graph: null, legend: null, stats: null,
                                 steps: 0, done: false, termination: null, question: '' })
    // 问题只在 `start` 帧里 ⇒ 先记下来：`done` 帧不带它，而「去图谱页」要把问题带过去。
    if (evt.question) eg.question = evt.question
    if (evt.phase === 'step') { eg.steps = evt.count || eg.steps; return }
    if (evt.phase !== 'done') return
    // 🔴 与 `restore()` **共用** `egFromGraphRecord()`：两处各自拼一份，
    // 迟早有一处少个字段（少图例 = 全灰点、少收口原因 = 空图没有解释），
    // 而两种症状都不会报错。`steps` 传步数：帧里那个列表落库时也只留长度。
    Object.assign(eg, egFromGraphRecord({
      graph: evt.graph || {},
      legend: evt.legend || {},
      question: evt.question || eg.question || '',
      // 摘要与图例同一档：`done` 帧带下来，落库那份在 `graphs[].brief`。
      brief: evt.brief || '',
      stats: evt.stats || null,
      steps: (evt.steps || []).length,
      termination: evt.termination || null,
      // 证据包：只改形状（把帧里那几档原样装进载荷），⛔ 不在这里算统计。
      payload: {
        termination: evt.termination || {},
        stats: evt.stats || {},
        graph: evt.graph || {},
        steps: evt.steps || [],
        // 🔴 负证据随载荷走：内嵌卡也据此提示「已查无」；导出包同样需要它。
        negatives: evt.negatives || [],
        brief: evt.brief || '',
      },
    }))
  },

  paused(evt, m) {
    /* 🆕 任务停下来了（暂停 / 等你确认 / 被终止），**不是 `done`**：
       没有答案，任务还在，可以恢复或被批准。`task_status` 是这三者的判别依据
       （`paused` / `waiting_human` / `failed`），别只看"停没停"。 */
    m.taskId = evt.task_id || m.taskId
    m.streaming = false
    m.controlPending = ''
    if (evt.conversation_id && app.conversationId === m.cid) {
      app.conversationId = evt.conversation_id
    }
    m.ended = true
    // 先用帧里那点字段撑起一张卡（轮询 1.5s 内就会把权威行填进来）：
    // 用户在流刚断的那一瞬间就该看见"发生了什么"，而不是一个空白气泡。
    m.task = {
      id: m.taskId, status: evt.task_status || '', control_req: '',
      question: '', answer: '', unfinished: evt.text || '', iters: 0, resume_count: 0,
      is_stub: true,
    }
    // 任务行建不出来时（降级路径）`task_id` 是空的 ⇒ 只能当成一句说明来显示。
    if (!m.taskId) { m.task = null; m.unfinished = evt.text || '任务已暂停。' }
    else watchTask(m.taskId)
  },

  llm_delta(evt, m) {
    if (evt.text) {
      m.answer += evt.text
      // 🆕 2026-11-08：同时攒进**这一轮**的正文（`noteRoundText`），
      // 面板在 `done` 之前就有东西可显示（见那个函数的注释）。
      noteRoundText(evt, m)
    }
    // 🔴 `reasoning` 是**模型思考**（deepseek 的 `reasoning_content`）。
    // 它走的是「两块缓冲各自攒够 40 字就一起发」的攒批（见 `agent/loop.py::_mk_delta_cb`）
    // ⇒ 每次事件里 text 或 reasoning **可能有一个是空的**，两条累加都必须是"有才加"。
    if (evt.reasoning) m.thinking += evt.reasoning
  },

  think(evt, m) {
    // `think` 是**平台**的话（工具集为空的原因 / 任务状态），进 `notes` 而不是 `thinking`。
    m.notes += (m.notes ? '\n' : '') + (evt.text || '')
  },

  /* 🆕 批 ⑦：轮级起止两帧 —— 本屏从它们取「这一轮挂在流程的哪一步」。
     🆕 2026-11-08 用户报障「五轮全跑完才一次性输出」⇒ `round_end` **另外**记下
     这一轮的模型耗时（`elapsed_ms`，只包模型调用）。原来的纪律是"轮级数字只走
     `done.rounds`"，代价是**跑着的时候一条轮级数据都没有**（面板的轮分组要等流结束
     才长出时间条与正文）—— 用户宁可见到实时值，也不接受最后一次性冒出来。
     🔴 两条路的先后由 `TracePanel.build()` 写死：**live 先、`meta.rounds` 后**
     （后者是权威值，`done` / 刷新后 REST 同源）⇒ 不会出现"实时一个数、结束另一个数"
     且无人裁决的情况。耗时这一帧与 `done` 里那个数**同一次测量**（`_emit_round_end`
     与 `_note_round_usage` 取的 `_llm_ms` 相差几毫秒，面板会以 `done` 为准）。
     ⚠️ 两帧都记步号是**有意的**，不是重复：后端两帧都带这对键（见
     `agent/loop.py::_emit_round_start` 那段），谁先到谁先用。 */
  round_start(evt, m) { noteRoundStep(evt, m) },
  round_end(evt, m) {
    noteRoundStep(evt, m)
    if (typeof evt.iter !== 'number' || typeof evt.elapsed_ms !== 'number') return
    if (!m.roundLive) m.roundLive = {}
    const e = m.roundLive[evt.iter] || (m.roundLive[evt.iter] = { text: '', ms: null })
    e.ms = evt.elapsed_ms
  },

  tool_call(evt, m) {
    m.procs.push({ idx: String(evt.idx ?? m.procs.length), tool: evt.tool, args: evt.args || '', status: 'running', summary: '', ms: 0 })
  },

  /* 🆕 子智能体进度：子运行期间（最长 ~90s）父流原本只有一行 `run_subagent` 卡着，
     观感上就是「主 agent 停了」。后端把子循环的三档进度（第几轮 / 正在调什么 /
     调完没成）挂到**父层那一行**的 `idx` 上（`round.slot`，与 `tool_call` 同一个值）。
     🔴 只写 `p.subagent` 这一句文案：⛔ 不 `push` 新行（那不是父层的工具调用）、
     ⛔ 不碰 `m.answer`（那是子智能体说的话，不是父层这一轮说的话）。
     ⚠️ `p` 取不到（进度帧先于 `tool_call` 到、或 idx 对不上）⇒ **什么都不做**：
     宁可少一行进度，也不在过程卡里凭空插一条没有对应调用的行。 */
  subagent_progress(evt, m) {
    const idx = String(evt.idx ?? '')
    const p = m.procs.find(x => x.idx === idx)
    if (!p) return
    /* 🆕 批 6a：并行派发时帧里多一个 `sub`（第几个子运行，1 起）。
       ⚠️ `undefined` = 单发（或契约 <7 的服务端）⇒ **文案与批 6 逐字相同**，
       ⛔ 别 `|| 1` 兜底成「子1」：那是把"只有一路"说成"这是第 1 路"
       （与 `attempts` 那条"缺键 = 未知"同一条纪律）。 */
    const sub = typeof evt.sub === 'number' ? evt.sub : null
    const tag = sub === null ? '' : `子${sub} · `
    // 轮号只在这一档里发 ⇒ 按**每一路**分开记，否则 8 路会互相覆盖成一句。
    if (sub !== null && !p.subIters) p.subIters = {}
    if (evt.phase === 'round') {
      if (sub === null) p.subIter = evt.iter
      else p.subIters[sub] = evt.iter
      p.subagent = tag + (typeof evt.iter === 'number' ? `第 ${evt.iter} 轮` : '运行中')
    } else if (evt.phase === 'tool') {
      const it = sub === null ? p.subIter : p.subIters[sub]
      const head = it ? `第 ${it} 轮 · ` : ''
      p.subagent = tag + head + `正在调 ${evt.tool || '工具'}`
    } else if (evt.phase === 'tool_done') {
      p.subagent = tag + (evt.ok ? '完成 ' : '失败 ') + (evt.tool || '工具')
    } else if (evt.phase === 'done') {
      /* 🆕 批 6b：**后台**子运行的结果已经在下一轮之前投递给父模型 ⇒ 收掉进度文案。
         🔴 后台那条路上这一行的 `tool_result` 早就到了（handler 立刻返回“已派出”），
         不补这一帧的话「正在调 X」会在一个**已经成功**的行上永远挂着。 */
      if (sub === null) p.subIter = null
      else if (p.subIters) delete p.subIters[sub]
      p.subagent = ''
    }
  },

  tool_result(evt, m) {
    const idx = String(evt.idx ?? '')
    const p = m.procs.find(x => x.idx === idx) || m.procs[m.procs.length - 1]
    if (p) {
      p.status = evt.ok ? 'ok' : 'fail'
      p.summary = evt.summary || ''
      p.ms = evt.elapsed_ms || 0
      // 子运行结束了 ⇒ 进度那句话退场（收尾行有结论与耗时，再挂一句"第 3 轮"是噪声）。
      p.subagent = ''
      // 🆕 批 6a：并行版的逐路轮号也一起清掉（下一次调用从干净状态开始）。
      p.subIters = null
      // 🆕 批 10：实际尝试次数。⚠️ 原样接过来（可能是 `undefined` = 未知），
      // ⛔ **不要 `|| 1`** —— 模板按 `> 1` 判，`undefined > 1` 是 false，正好是"不显示"，
      // 而 `|| 1` 会把未知说成"确实只试了一次"（两者在排障时意思相反）。
      p.attempts = evt.attempts
    }
    /* 🆕 2026-10-07：模型**刚导出了一份文件** —— 文件落在**另一屏**（侧栏「文件」）里，
       用户此刻正看着对话，此前**没有任何信号**。

    🔴🔴 **这一段不是主路径** —— `file_export` 的 `needs_approval=True` ⇒ 真实链路上
       它必然先停在 K1′ 等人点头，而**那一停就把这一条 SSE 流断掉了**（`_Paused`），
       批准之后工具跑完的那一帧 `tool_result` **没有 reader**（恢复是服务端自己接着跑的）。
       ⇒ 真正管用的是 `trackExportGate()`（轮询那条路）。这一段留着是给
       "将来某个不需要确认的导出"兜底，⛔ 别因为它在这就以为主路径接上了 ——
       本轮用户报障「刷新一下才出现」就是这么来的。

       🔴 判据是 `isFileTool(p.tool)`（那张表见 `FILE_TOOLS`：`file_export` +
       `report_generate`，两者落的是同一个附件存储）**且 `evt.ok`**：
       · 只判工具名 ⇒ 导出**失败**（格式不认识 / 缺库 / 存盘失败）也白跑一趟；
       · 只判 `evt.ok` ⇒ 任何工具成功都白跑一趟。
       ⚠️ **别把这两个读成正确性边界**：角标不是就地加的，`noteExported()` 每次都拿
       `listMyFiles()` **重算** —— 导出失败时服务端本来**没有新行**，重算出来自然是 0，
       谎报不出来。这两句是**省一次请求**，⛔ 不是"少了它就会冒假角标"。
       ⚠️ `p` 可能取不到（`evt.idx` 对不上任何一条时那个兜底也会落空）⇒
       这一句跟着 `p` 一起判，别写成"取不到 tool 名就当不是导出"那种默认。

       ⚠️ 顺带 `refreshAtts()`：跑完一轮**此前不刷附件条**（只在挂载/切线程/上传/移除时刷）
       ⇒ 刚导出的文件**连「本次对话」那条 chip 里都不出现**，而本轮新加的那颗下载键
       正是挂在那条 chip 上的 —— 不刷就等于这个功能只对"刷新过页面的人"生效。
       🔴 两个 `await` 都**不阻塞**这一帧的渲染（`tool_result` 之后还有后续帧要处理），
       但也不能 fire-and-forget 到 `void`：读失败在 store 里自己吞掉了，不会外抛。 */
    if (p && isFileTool(p.tool) && evt.ok) {
      app.noteExported()
      refreshAtts(true)
    }
  },

  done(evt, m) {
    m.ended = true
    m.controlPending = ''
    m.taskId = evt.task_id || m.taskId
    // 记下服务端回吐的线程 id —— 懒建时前端手里是空的，不回吐下一轮就续不上。
    // 🔴 只在「线程指针没被挪动过」时采纳（`m.cid` = 本轮发出时挂的那条）：
    // 用户中途点了「新对话」，这一轮的 done 属于**旧**线程，照单全收会把刚开的新线程顶掉。
    if (evt.conversation_id && app.conversationId === m.cid) {
      app.conversationId = evt.conversation_id
    }
    // 🔴 `done.answer` 是**权威全文**：逐字替换掉流式累积的那份，
    // 因为服务端才存着最终答案（流式期间若有重试/拼接，累积值可能与它不一致）。
    m.answer = evt.answer || m.answer
    m.unfinished = evt.unfinished || ''
    // 🆕 S10b-B2：这一轮的图。**必须 `.get` 语义**（`|| []`）：契约版本 < 5 的服务端
    // 不发这个键 ⇒ 那几张 ```chart 围栏按源码显示（不是错误，是旧服务端）。
    // 🔴 与 `restore()` 那一处**必须同时存在**，理由见那边。
    m.charts = Array.isArray(evt.charts) ? evt.charts : []
    // 🔴 元信息**逐字段显式取**，不是 `m.meta = evt`：`done` 里的轨迹字段叫
    // `agent_trace`，而模板读的是 `meta.trace` —— 直接赋值会让「工具 N 次」
    // 在**实时**那一轮永远显示「未调用工具」（v0.112.0 的真实 bug），
    // 而恢复出来的那一轮却显示正确 —— 同一屏两种口径。
    // 🔴 形状归一在 `mergeMeta()`（与 `restore()` 共用，见那段注释）。
    m.meta = mergeMeta({
      iters: evt.iters,
      elapsedMs: evt.total_elapsed_ms,   // ⚠️ 实时这一侧叫 total_elapsed_ms
      trace: evt.agent_trace,            // ⚠️ 实时这一侧叫 agent_trace（REST 叫 trace）
      rounds: evt.rounds,
    })
    // `done.note` 与 `think` 同类（平台的话）⇒ 同进 `notes`。
    // ⚠️ 判空键也必须是 `notes`：写成 `!m.thinking` 会让模型思考把平台这句挤掉。
    if (evt.note && !m.notes) m.notes = evt.note
  },

  error(evt, m) {
    m.ended = true
    m.controlPending = ''
    m.err = evt.error || '处理失败'
  },
}

/* 🆕 批 ⑦：把这一轮的流程步号按 `iter` 记下来（`round_start` / `round_end` 共用）。
   🔴 **缺键 ⇒ 什么都不记**（⛔ 不写 `0`）：`step` 是 **0 基**，`0` 是**合法的第一步**
   ⇒ 兜成 0 会把"这一轮没挂流程"显示成「第 1 步 / 共 M 步」。同一份纪律见
   `models/agent.py` 里 `rounds` 那一列的注释。
   🔴 **单独一个字段、⛔ 不建 `m.meta`**：`m.meta === null` 是「还不知道」的判据
   （`TracePanel` 靠它把轮数/总耗时显示成 `—` 而不是 `0`）—— 为了塞一个步号就把它
   建出来，会让那一屏重新开始谎报「0 次 · 0.00 s」，而那正是批 3 修掉的 bug。 */
function noteRoundStep(evt, m) {
  if (typeof evt.iter !== 'number') return
  if (typeof evt.step !== 'number' || typeof evt.steps !== 'number') return
  if (!m.roundSteps) m.roundSteps = {}
  m.roundSteps[evt.iter] = { step: evt.step, steps: evt.steps }
}

/* 🆕 2026-11-08：把**这一轮模型正在说**的话按 `iter` 攒起来。
   🔴 为什么要有它：`meta.rounds`（每轮正文 + 耗时 + 用量）**只在 `done` 帧里**下发
   ⇒ 用户盯着一轮轮跑，轮分组里的「模型说」直到流结束才一次性冒出来
   （用户原话：「执行了五轮，直到最终结束才一次性输出了五轮」）。
   这里攒的是同一份数据的**实时副本**，`done` / 刷新后的 REST 一到就整份覆盖——
   面板里那个先后顺序是判据（见 `TracePanel.build()`，⛔ 别反过来）。
   ⚠️ 截到 200 字，与 `loop._ROUND_TEXT_MAX` 同长：不截的话 `done` 一到正文会
   **缩短**（服务端落库那份是截过的），看起来像"说出去的话被吞回去"。
   ⚠️ `evt.step` 是 **0 基轮次号**（字符串），与 `trace.iter` / `rounds.iter` 同源；
   ⛔ 别在这里 `Number()` 之后又当 1 基用。 */
function noteRoundText(evt, m) {
  const k = String(evt.step ?? '')
  if (!k) return
  if (!m.roundLive) m.roundLive = {}
  const e = m.roundLive[k] || (m.roundLive[k] = { text: '', ms: null })
  e.text = (e.text + evt.text).slice(0, 200)
}

function handleEvent(evt, m) {
  const h = HANDLERS[evt.stage]
  /* 🔴 认识的、不认识的，**都先问一句「这一帧我认得吗」** —— 这一句不在 `if (h)` 里面：
     `if (h)` 只管**有没有处理体**，而版本对不上是另一回事（认识的 stage 也可能带着
     本屏不认识的契约版本）⇒ 挪进分支里就等于"只要解得出来就永不报版本"。 */
  reportFrameIssue(frameIssue(evt))
  if (h) h(evt, m)
}

/* ── 回车发送：**组词中那一下回车是选字，不是发送** ──────────────────────────
   🔴 口径与门户提问框**逐字同源**（`src/octoever/static/js/stores/query-store.js`
   的 `onEnter`）：`isComposing` 是主判据，`keyCode === 229` 兜底 Safari / 旧浏览器
   —— 组词中那条 keydown 的 `key` 可能是 `Process`，只认 `isComposing` 会漏。
   ⚠️ **`preventDefault()` 必须排在守卫之后**：组词中把这一下拦掉，等于把输入法
   「确认候选」的默认行为一起拦了。⇒ ⛔ 别改回模板上的 `@keydown.enter.exact.prevent="send"`
   —— `.prevent` 是**先拦后调**，守卫写在函数里也来不及，而且 `send` 一定会跑。
   `.exact` 仍留在模板上：Shift+回车要留给「换行」（见下方 foot 文案）。 */
function onEnter(e) {
  if (e.isComposing || e.keyCode === 229) return
  e.preventDefault()
  send()
}

/* ── 🆕 语音输入：录音 → 转 16k 单声道 WAV → POST /agent/asr → 回填输入框 ──────
   🔴🔴 **重采样在浏览器里做，⛔ 不是服务端**：ASR 侧车刻意"格式不对就 400、
   绝不重采样"（`asr_service.py` §音频格式 写了理由 —— 服务端宽容一次，那道闸门就
   变成"有时候管用"）。而浏览器这边：`MediaRecorder` 只会吐 webm-opus / mp4-aac，
   且设备原生采样率 44.1k / 48k 都有 ⇒ 不转就**一定是 400**。
   ⇒ 这一段的职责就是产出那个唯一被接受的格式：**16kHz / 单声道 / PCM16**。

   ⚠️ 三步都不能省：`decodeAudioData` 解容器（webm 与 mp4 都认）→
   `OfflineAudioContext` 渲染成 **16000Hz 单声道**（重采样 + 下混一次做完，
   ⛔ 别自己写线性插值：那正是"听起来差不多、识别率悄悄变差"的一类改动）→
   手写 44 字节 WAV 头打包。最后那步没引任何库（ffmpeg.wasm 那类几十 MB 的
   东西不该为一次录音进包），而 WAV 头就是 44 个固定字节，写死比引依赖稳。 */
const REC_MAX_MS = 60000   // 忘了停的兜底：到点自动停，⛔ 不无限录

let mediaRec = null
let recChunks = []
let recStream = null
let recTimer = null

const recTitle = computed(() => {
  if (transcribing.value) return '正在识别…'
  return recording.value ? '点击停止并识别' : '语音输入（点击开始录音）'
})

function _stopTracks() {
  if (recStream) {
    for (const t of recStream.getTracks()) t.stop()
    recStream = null
  }
}

function toggleRec() {
  if (transcribing.value) return
  if (recording.value) {
    if (mediaRec) mediaRec.stop()
    return
  }
  startRec()
}

async function startRec() {
  recError.value = ''
  /* ⚠️ 没有 `getUserMedia` 基本只有一种情况：**非安全上下文**。
     它在 `http://` 的**非 localhost** 地址上不存在 —— 而本平台完全可以被
     局域网 IP 访问（用户就是本地服务器）⇒ 这句话必须说出来，
     否则表现是"点了没反应"，用户只会以为按钮坏了。 */
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    recError.value = '这个页面打不开麦克风 —— 浏览器只在 https 或 localhost 下允许录音'
    return
  }
  let stream
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true })
  } catch (e) {
    recError.value = e && e.name === 'NotAllowedError'
      ? '麦克风权限被拒 —— 在浏览器地址栏放开权限后再试'
      : ('打不开麦克风：' + ((e && e.message) || e))
    return
  }
  recStream = stream
  recChunks = []
  mediaRec = new MediaRecorder(stream)
  mediaRec.ondataavailable = e => { if (e.data && e.data.size) recChunks.push(e.data) }
  mediaRec.onstop = onRecStopped
  mediaRec.start()
  recording.value = true
  recTimer = setTimeout(() => { if (mediaRec) mediaRec.stop() }, REC_MAX_MS)
}

function onRecStopped() {
  clearTimeout(recTimer)
  recTimer = null
  recording.value = false
  _stopTracks()
  const rec = mediaRec
  mediaRec = null
  const blob = new Blob(recChunks, { type: (rec && rec.mimeType) || 'audio/webm' })
  recChunks = []
  if (!blob.size) { recError.value = '没录到声音'; return }
  finishRec(blob)
}

async function finishRec(blob) {
  transcribing.value = true
  try {
    const wav = await toWav16kMono(blob)
    const d = await app.transcribeAudio(wav)
    const text = (d.text || '').trim()
    /* 🔴 识别为空是**合法**结果（用户没说话 / 只有环境音），但必须说出来：
       静默什么都不做，用户看到的是"按了没反应"（同 `asr_service.py` 里
       `empty` 那个字段存在的理由，两边是同一件事的两端）。 */
    if (!text) { recError.value = '这段录音里没识别到内容'; return }
    // 🔴 **追加**而不是覆盖：用户完全可能先打了一半字、再补一句语音。
    input.value = input.value ? input.value + text : text
    autoGrow()
    nextTick(() => { if (taEl.value) taEl.value.focus() })
  } catch (e) {
    // 🔴 显示服务端/侧车那句人话（`api()` 已经把 `detail` 提出来了）——
    // "录音格式不对"与"语音服务没在运行"是两句不同的话，处置方向也相反。
    recError.value = '语音识别失败：' + ((e && e.message) || e)
  } finally {
    transcribing.value = false
  }
}

async function toWav16kMono(blob) {
  const decoded = await blob.arrayBuffer()
  const ac = new AudioContext()
  let buf
  try {
    buf = await ac.decodeAudioData(decoded)
  } finally {
    await ac.close()
  }
  const frames = Math.max(1, Math.ceil(buf.duration * 16000))
  // ⚠️ 目标是**单声道**：源若是 2 声道，由 `OfflineAudioContext` 自动下混，
  //    ⛔ 别手写"左右取平均"—— 那是同一个坑的另一个入口。
  const off = new OfflineAudioContext(1, frames, 16000)
  const src = off.createBufferSource()
  src.buffer = buf
  src.connect(off.destination)
  src.start()
  const rendered = await off.startRendering()
  return new Blob([_encodeWav(rendered.getChannelData(0))], { type: 'audio/wav' })
}

/** float32 [-1,1] → 44 字节头的 PCM16 WAV。 */
function _encodeWav(samples) {
  const n = samples.length
  const ab = new ArrayBuffer(44 + n * 2)
  const dv = new DataView(ab)
  const tag = (o, str) => { for (let i = 0; i < str.length; i++) dv.setUint8(o + i, str.charCodeAt(i)) }
  tag(0, 'RIFF'); dv.setUint32(4, 36 + n * 2, true); tag(8, 'WAVE')
  tag(12, 'fmt '); dv.setUint32(16, 16, true)
  dv.setUint16(20, 1, true)              // PCM
  dv.setUint16(22, 1, true)              // 单声道
  dv.setUint32(24, 16000, true)          // 采样率
  dv.setUint32(28, 32000, true)          // 字节率 = 16000 × 1 × 2
  dv.setUint16(32, 2, true)              // 块对齐
  dv.setUint16(34, 16, true)             // 位宽
  tag(36, 'data'); dv.setUint32(40, n * 2, true)
  for (let i = 0; i < n; i++) {
    /* 🔴 先钳到 [-1,1] 再乘：解码出来的样本**可以**略微越界，直接 `× 32767`
       会绕回一个反向的大尖峰 —— 那听起来是一声爆音，而不是"稍微过载"。 */
    const v = Math.max(-1, Math.min(1, samples[i]))
    dv.setInt16(44 + i * 2, v < 0 ? v * 0x8000 : v * 0x7fff, true)
  }
  return ab
}

async function send() {
  const q = input.value.trim()
  if (!q || sending.value) return
  input.value = ''
  autoGrow()
  /* 🆕 用户**问了新问题** ⇒ "刚生成"这一档当场作废（用户拍板的时限就是它）。
     这一句放在这里而不是 `done` 里：用户是**在这一刻**把注意力从文件挪回问题的，
     而答案可能跑好几分钟 —— 期间它一直亮着才是对的（那份文件正是这一步的输入）。 */
  attNew.value = []

  messages.value.push({ role: 'user', text: q })
  // 🔴 必须 `reactive(m)` 再 push，**不能 push 裸对象后继续改那个局部变量** ——
  // Vue 的响应式发生在代理上，改原对象上的属性不会触发重渲染（表现：流式期间界面不动，
  // 直到别的什么把它碰一下才一次性刷出来）。
  // 🆕 `charts: []` —— 流式期间恒为空（服务端在 `done` 才建 option），
  // 但**先声明**它，指令的绑定值从一开始就是个数组（⛔ 别让 `v-chart` 先收 undefined）。
  const m = reactive({ role: 'assistant', procs: [], answer: '', thinking: '', notes: '', restored: false, unfinished: '', err: '', meta: null, streaming: true, cid: app.conversationId, roundSteps: {}, roundLive: {}, charts: [] })
  messages.value.push(m)
  sending.value = true
  scrollToEnd()

  const ctl = new AbortController()
  abortCtl = ctl
  // 不用 `AbortSignal.timeout()`：它无法与「手动点停止」共用同一个 controller。
  // ⚠️ 在这里（发起时）取 `abortMs.value`，⛔ 不在别处缓存一份：配置是**随时可到的**
  // （`loadAgentConfig` 可能在面板收起再展开时重读），缓存会让"改完配置重启、界面仍按旧值
  // 中止"变成一个查不出来的现象。取值理由（预算 + 60s 缓冲 / 未知时的兜底）见顶部那段。
  const timer = setTimeout(() => ctl.abort(), abortMs.value)
  const tick = setInterval(scrollToEnd, 400)

  try {
    const resp = await fetch('/api/v1/agent/run', {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      // `conversation_id` 为 `null` ⇒ 服务端**懒建**一条新线程（首次提问走这条）。
      // 只传 id、不传历史：历史由服务端按 (租户, 用户) 从库里取，
      // 客户端塞历史等于把「模型看到什么」交给浏览器 —— 那是一条注入面。
      body: JSON.stringify({ question: q, enable_masking: masking.value, conversation_id: m.cid || null }),
      signal: ctl.signal,
    })

    /* 🔴 这里是本模块**唯一**不走 `api()` 的请求（要读 SSE 流，`api()` 那层读不了）
       ⇒ 401 与错误文案这两件事都得自己接上，而它们的口径**必须与 `api()` 一样**：
       · 401 ⇒ 走 `forceLogin()`（清缓存 + 送登录页），⛔ 不是停在页面上读一句 HTTP 码。
         漏了的症状：cookie 过期时提问只得到一句"请求失败（HTTP 401）"，而同一屏
         点「新对话」却会跳登录 —— 同屏两种行为。
       · 403 ⇒ **用服务端那句 `detail`**。它本来就是一句精确的中文
         （`module_gate.py` 的「模块未开通：智能调度」），而这个端点（`/agent/run`）
         **只挂模块门、没有角色门** ⇒ 原来那句「…或你的账号无权使用该模块」里的
         后半截**在这条路径上没有对应的代码**，是编造出来的第二个成因。 */
    if (resp.status === 401) { app.forceLogin(); m.err = '登录已过期，正在跳转到登录页…'; return }
    if (!resp.ok) {
      let detail = ''
      try { const ej = await resp.json(); detail = ej.detail || ej.error || '' } catch (e) {}
      m.err = detail || `请求失败（HTTP ${resp.status}）`
      return
    }
    if (!resp.body) { m.err = '浏览器不支持流式响应。'; return }

    // 🔴 事件源用 `fetch` + `ReadableStream`，**不是 `EventSource`** ——
    // `EventSource` 是 GET-only，塞不进请求体。分帧逻辑与主 SPA
    // `static/js/stores/query-store.js` 逐字一致（`\n` 切开、留最后一段在 buffer）。
    const reader = resp.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() || ''
      for (const line of lines) {
        if (!line.startsWith('data: ')) continue
        try { handleEvent(JSON.parse(line.slice(6)), m) } catch (e) { /* 单帧坏不致命 */ }
      }
      scrollToEnd()
    }
  } catch (e) {
    if (e && e.name === 'AbortError') m.err = '已停止（若为自动超时，则服务端仍在处理，可稍后在查询历史中查看结果）。'
    else m.err = '请求失败：' + ((e && e.message) || e)
  } finally {
    clearTimeout(timer)
    clearInterval(tick)
    sending.value = false
    m.streaming = false
    abortCtl = null
    // 「已经请求了暂停」那句提示是**流内**的临时状态：流一断就交给轮询的回读
    // （卡上的状态色来自服务端那一列），留着它会让界面永远停在一句过期的承诺上。
    m.controlPending = ''
    /* 🔴 流断了但**没有终止帧**（用户点了停止 / 客户端预算+60s 超时 / 网络断）⇒
       服务端那次提问**还在跑**：阶段 1 已实测「断连不取消」（`runner.py` 文件头）。
       所以要接手把它看起来 —— 否则用户既看不到它、也停不掉它，
       而它照样花着钱、落着库。这是阶段 2 之前那个「不可见的孤儿」在界面上的正面处理。
       ⚠️ 只在拿到过 `task_id` 时成立（降级路径没有任务行，那时真的没有东西可看）。
       🔴 **这句是异步的**（`abort()` 之后才跑）⇒ 卸载时它来得**比 `stopAllPolls()` 晚**，
       拦它的是 `watchTask` 里那道 `disposed` 守卫，⛔ 不是在这里再判一次（判在这里
       等于只在三个调用点里堵住这一个）。 */
    if (m.taskId && !m.ended) watchTask(m.taskId)
    scrollToEnd()
    nextTick(() => taEl.value && taEl.value.focus())
  }
}

onMounted(async () => {
  taEl.value && taEl.value.focus()
  // 取「当前线程」的轮次。与 App.vue 的 `bootstrap()` **并发**（不 await 它）：
  // 本模块未开通时整壳已被 App 换掉、这个组件随即卸载，返回的轮次无用也无害；
  // 而 await bootstrap 会让首次进入多等一个来回。
  const turns = await app.loadConversation()
  // 🔴 只在「用户还没开始说话」时覆盖 —— 网络慢时用户可能已经问上了，
  // 那时把 messages 整个换掉会把在飞的那一轮从界面上抹掉（后端其实还在跑）。
  if (turns.length && !messages.value.length && !sending.value) {
    messages.value = restore(turns)
    scrollToEnd()
  }
  // 🆕 阶段 2：**还活着的任务**（暂停的 / 等你确认的）在消息流里没有对应的一行
  // —— 被暂停/终止的那一轮不落 `agent_turns`。不主动去取的话，用户刷新之后
  // 那条等着批准的调用就再没有任何入口了（服务端还挂着它）。
  // ⚠️ 与上面并发、不 await：任务区慢不该拖住对话的首屏。
  refreshTasks()

  // 🆕 页脚那半句「单轮最长 N 分钟」要的预算，就在这一步取。
  // 🔴 **必须在这里主动取**：权威的那份（`GET /agent/config`）原本**只有左栏配置面板
  // 挂载时**才读（`AgentConfigPanel.vue` 的 onMounted），而左栏是 admin+ 才渲染的、
  // 还能整个收起 ⇒ 只靠那条路径的话，**非 admin 用户与从没展开过左栏的人永远看不到那个数字**
  // （页脚一直缺那半句），而这条链上**没有任何一环会报错**。
  // ⚠️ 与上面并发、不 await：它是 `_silent` 的、读不到就保持现值（`0` = 那半句不出现），
  // 不该拖住首屏、也不该在模块/网络异常时把对话拦下来。
  app.loadAgentConfig()
})
onBeforeUnmount(() => {
  /* 🔴 **`disposed` 必须在最前面**：它一置位，这一记 `abort()` 唤醒的那个 `finally`
     （微任务）里就再也登记不上新轮询了 —— 顺序反过来（先 abort 再置位）**今天也
     是对的**（整个回调是同步的，微任务排不到中间），但那是靠"JS 不会在同步块里
     插队"这条性质撑着，读的人得推一遍才敢确认 ⇒ 按语义排序，别按巧合排序。 */
  disposed = true
  if (abortCtl) abortCtl.abort()
  // 闪光那个 timer 不清的话，卸载 1.6s 后回调会去碰一个已经不在 DOM 里的节点
  // （`classList.remove` 不报错，属于静默的无效操作 —— 但白留一个定时器）。
  if (flashTimer) { clearTimeout(flashTimer); flashTimer = null }
  if (copyTimer) { clearTimeout(copyTimer); copyTimer = null }
  /* 🆕 录音中卸载（切去别的屏）必须**把麦克风关掉**：`MediaRecorder` 不会因为
     组件没了就停，轨道还开着 ⇒ 浏览器标签页上那个"正在录音"的红点一直亮着，
     而界面已经换走了。⚠️ 这里**刻意不触发转写**（`onstop` 会被清掉）——
     用户是"离开了"，不是"说完了"。 */
  if (recTimer) { clearTimeout(recTimer); recTimer = null }
  if (mediaRec) { mediaRec.onstop = null; mediaRec.stop(); mediaRec = null }
  _stopTracks()
  // 🔴 漏了这句的表现是**静默的**：轮询继续打服务端，而回调去写一个已经卸载的
  // 组件里的响应式对象（不报错、界面上也看不见）。
  // ⚠️ 它**只**清"已经在跑的"那几路；"卸载之后才来登记的"由 `disposed` 挡。
  stopAllPolls()
  /* 🆕 心跳同理，而且**更安静**：漏了它不会有任何报错，只是这一屏每 15s
     继续往服务端写一次 `last_viewed_at` —— 用户早就离开了，而服务端据此认为
     「他还在看」⇒ **完成提醒永远不发**（那正是本批要做的那个功能）。
     顺序上放在 `stopAllPolls()` 之后：`polls` 已经清空，即便有一次已在途的
     `setInterval` 回调漏进来，它扫到的也是空集合。 */
  /* ⚠️ 2026-09-28 之后它的职责多了一半：除了清定时器，还要**摘掉那 8 个输入监听**
     （`stopActivityWatch`，见 `startActivityWatch`）。🪤 摘的时候 `capture` 必须
     跟着带上，否则监听**静默留着** —— 表现是这一屏卸载后每次 `mousemove` 还在跑
     一遍 `noteActivity`（不报错、界面上也看不见，只是白烧 CPU，而它还会去碰
     一个已经卸载的组件的响应式对象）。 */
  stopPresence()
})
</script>
