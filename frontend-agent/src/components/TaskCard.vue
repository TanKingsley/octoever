<template>
  <!-- 一条任务的状态卡 + 它的控制面。**唯一实现**：对话气泡里和「任务」屏里
       都是这一个组件（两份写法第二次改必然漏一处，这是本仓的既有教训）。

       🔴 **状态不从本地推断，一律读回读来的那一行**（`status` / `control_req`）：
       点了暂停之后界面显示什么，取决于服务端那一列现在是什么，而不是取决于
       "我刚才点过按钮"。202 只代表请求受理，本地推断出的状态会领先于事实。 -->
  <div class="tk-card" :class="[`st-${state.key}`, { dense }]">
    <div class="tk-head">
      <span class="tk-chip" :class="state.key">
        <span v-if="state.spin" class="tk-spin"></span>
        <span v-else v-html="state.icon" class="tk-ico"></span>
        {{ state.label }}
      </span>
      <span v-if="showQuestion && task.question" class="tk-q" :title="task.question">{{ task.question }}</span>
      <span v-if="task.resume_count" class="tk-meta">已恢复 {{ task.resume_count }} 次</span>
    </div>

    <!-- 待决的人工确认（HITL）。**只有**它能让那条被拦下的高危调用真的发出去。 -->
    <div v-for="d in pendings" :key="d.id" class="tk-hitl">
      <div class="tk-hitl-head">
        <span v-html="Icons.lock" style="width:14px;height:14px;"></span>
        <span>这一步需要你确认：模型要调用 <code>{{ d.tool }}</code></span>
      </div>
      <!-- 🔴 入参是**模型的提议**，按不可信文本渲染（与工具结果同一个口径）：
           用插值而不是 `v-html`，绝不把模型给的内容当标记解析。 -->
      <pre class="tk-args">{{ argsText(d) }}</pre>
      <div class="tk-actions">
        <button class="tk-btn primary" :disabled="!!busy" @click="approve(d)"
                :title="approveTitle(d)">
          <span v-html="Icons.check"></span> 批准并执行
        </button>
        <button class="tk-btn" :disabled="!!busy" @click="reject(d)"
                title="拒绝：这次调用不会发生，任务会用一句「已被用户拒绝」继续往下跑">
          <span v-html="Icons.close"></span> 拒绝
        </button>
      </div>
      <!-- 🔴 两档文案，判据是服务端给的 `d.replayable`。**原来这一句是无条件的
           「且不可撤销」** —— 对幂等的写工具（`schema_reindex`）那是假描述，
           而假描述的代价是训练用户对着真·不可撤销的调用也照点（§11.3）。 -->
      <div class="tk-dim">
        <template v-if="canReplay(d)">
          批准之后这条调用会真的发出去。这一步<strong>可以重放</strong>：重复执行的结果
          相同，不会因为重跑多出第二次副作用。
        </template>
        <template v-else>
          批准之后这条调用会真的发出去，且不可撤销。
        </template>
        拒绝只是<strong>跳过这一次</strong>，任务会换条路继续（不会因此失败）。
      </div>
    </div>

    <!-- 🆕 挂起唤醒批：**在等哪条采集**。没有这一行，用户看到的只是「等待采集完成」
         这一个笼统的状态，既不知道在等什么、也无从判断要等多久。
         ⚠️ `await_ref` 是**服务端列里的值**（crawl run_id），按不可信文本插值渲染
         （与工具结果同一个口径），⛔ 不用 `v-html`。 -->
    <div v-if="waiting" class="tk-dim">
      正在等采集任务 <code>#{{ task.await_ref || '?' }}</code> 跑完 ——
      跑完之后它会自动接着分析，你不用守在这里。
      <!-- 🔴 **「不等了」不是暂停采集**（2026-09-28 用户报障：「我暂停，为啥后台还在跑」）。
           两件事在界面上长得很像，实际差得远：
             · 「不等了」/「终止」只结束**这条对话任务**，采集**照跑完**；
             · 想停采集，唯一的入口在**采集屏**（`agent/` 被 AST 闸门禁止 import `crawl.*`，
               这一侧结构上够不着那条 run）。
           光把这句话塞进按钮的 `title`（悬停才看得见）不够 —— 用户报障时那句 `title`
           里**已经写着**「不会取消那条采集任务」，他还是没看见。所以它必须是**常显**的，
           且必须给出**去哪儿点**（只说"停不了"= 把人堵死）。 -->
      ⚠️ 「不等了」只是让你这条对话不必再等，<strong>采集会在后台继续跑完</strong>
      —— 要停它请到「爬虫采集」→ 任务历史，对 <code>#{{ task.await_ref || '?' }}</code> 点「暂停」或「终止」。
      <!-- 🔴 「会给你发提醒」必须带条件：提醒只发**发起人本人的个人渠道**，
           而那是他在用户中心里自己配的。没配过就**只留一条发送失败的历史、
           实际收不到**（`alerts/task_notice.py` 的 docstring 里登记了这个取舍）。
           写成无条件的承诺 = 让一个没配渠道的用户关掉页面、白等一条永远不来的提醒。 -->
      若你在「用户中心」配过个人告警渠道，完成时也会收到一条提醒。
    </div>

    <div v-if="note" class="tk-note" :class="{ err: noteErr }">{{ note }}</div>

    <div class="tk-actions">
      <button v-if="can.pause" class="tk-btn" :disabled="!!busy" @click="control('pause')"
              title="请求暂停：执行体走到下一个检查点才停（工具在途时要等它返回）">
        <span v-html="Icons.stop"></span> 暂停
      </button>
      <!-- 🔴 **恢复只给 `paused`**。`waiting_human` 的出口是上面的「批准/拒绝」
           —— 服务端两个 CAS 谓词是分开写死的（`status='paused'` vs
           `status='waiting_human'`）。给它渲染一个恢复按钮，等于让一次
           **没有人批准过**的高危调用被放行；而且点下去只会拿到 409。
           ⛔ 别为了「少一个按钮」把两者合成一个「继续」。 -->
      <button v-if="can.resume" class="tk-btn primary" :disabled="!!busy" @click="control('resume')"
              title="从断点继续（会在另一条连接上跑，这里会跟着刷新）">
        <span v-html="Icons.restore"></span> 恢复
      </button>
      <!-- 🆕 挂起唤醒批：「不等了，现在就继续」。
           🔴 它是**等待期唯一一个"往前推"的出口**：不给它的话，用户在等待期只剩
           「干等（最长 15 分钟）」和「终止（白扔掉整个任务）」两个选择。
           ⚠️ 文案必须带上代价 —— 它**不会**把采集的结果补上，
           而是让模型在「状态未知」的前提下接着往下跑（后端注入的正文就是这么写的）。
           🔴 而且它**不是**「暂停采集」：采集照跑完（`docs/agent-await-event-design.md`
           §「不取消那条 crawl run」）。**开头就把这两件事切开**，别把「不会取消」
           埋在句子末尾 —— 用户 2026-09-28 报障时那句 title 里已经有了，仍然读成了「暂停」。 -->
      <button v-if="can.skip" class="tk-btn" :disabled="!!busy" @click="skipWait"
              title="让这条对话不再等采集（采集本身会继续跑完，不取消）。采集的状态会记为「未知」。要停那条采集请到「爬虫采集」→ 任务历史点「暂停」或「终止」">
        <span v-html="Icons.restore"></span> 不等了，现在就继续
      </button>
      <button v-if="can.stop" class="tk-btn danger" :disabled="!!busy" @click="control('stop')"
              title="终止：任务立即结束，不留断点（与暂停不同，之后无法恢复）">
        <span v-html="Icons.stop"></span> 终止
      </button>
      <span v-if="task.iters" class="tk-dim" style="margin-left:auto">{{ task.iters }} 轮</span>
    </div>

    <!-- 🆕 按**任务**维度回放轨迹（`docs/agent-task-trace-replay-design.md` §3）。
         🔴 **只在「任务」屏渲染**（`showTrace`，默认关）：轨迹是**任务**的属性，
         而对话屏右栏已经有一份 `TracePanel` —— 同一个屏上摆两份同源数据，
         第二次改必然只改一处（本仓既有教训）。

         ⚠️ **展开时才取数**（`@toggle`）：任务屏最多列 100 张卡（服务端
         `MAX_LIST_TASKS`），一屏预取 = 打开这一屏就打 100 个请求，而其中绝大多数
         没人看。收起态因此**什么数字都不显示** —— 显示「N 轮」就必须先取数，
         那一取就是 100 个请求。

         ⚠️ 它排在 `.tk-actions` **之后**：上面那排按钮是这一屏的行动点，
         不能让一块复盘用的折叠区把按钮推下去。 -->
    <details v-if="showTrace" class="tk-trace" @toggle="onTraceToggle">
      <summary>
        <span class="tk-tr-t">轨迹</span>
        <!-- 收起态（`trace === null`）**什么数字都不显示** —— 理由见上面那段：
             要显示「N 轮」就得先取数，而一屏 100 张卡就是 100 个请求。
             ⚠️ 「读取失败」是**唯一**在收起态就能看见的坏消息（否则用户不会去展开它）。 -->
        <span v-if="traceErr" class="tk-tr-bad">读取失败</span>
        <span v-else-if="trace" class="tk-tr-n">{{ trace.turns.length }} 轮</span>
      </summary>

      <div v-if="traceErr" class="tk-note err">{{ traceErr }}</div>
      <div v-else-if="!trace" class="tk-dim">正在读取…</div>
      <template v-else>
        <!-- 空态：⛔ 不留白。`turns` 与快照**都**空是 §4-1 登记过的一条**已知**路径
             （被终止 / 触顶 / 模型故障的任务不落轮次行），不是异常。 -->
        <div v-if="!trace.turns.length && !snapshot" class="tk-dim">
          这个任务没有留下轨迹。
        </div>

        <div v-for="(t, i) in trace.turns" :key="t.id || i" class="tk-tr-turn">
          <div class="tk-tr-q">
            <span class="tk-tr-no">第 {{ i + 1 }} 轮</span>
            {{ brief(t.question, 60) || '（没有问句）' }}
          </div>
          <!-- 🔴 「未得出结论」必须显形（触顶 / 超时 / 模型故障 / 空答案四档，服务端
               `agent/stats.py` 是分桶的权威处，这里**原文照摆**、不重做口径）。
               漏了它，一个撞到轮次上限的任务在这块里看起来与正常跑完的一模一样 ——
               而"没得出答案"恰是复盘时第一个要看的事。 -->
          <div v-if="t.unfinished" class="tk-tr-why">{{ t.unfinished }}</div>
          <div v-if="t.answer" class="tk-tr-a">{{ brief(t.answer, 140) }}</div>
          <div v-if="!t.trace.length" class="tk-dim">这一轮没有调用工具。</div>
          <!-- 逐条调用：**与 `TracePanel` 同一份口径** —— 同一个 `secs()`
               （`lib/duration.js`，⛔ 别在这里就地写 `toFixed`）、同一条判失败的方式
               （只有**显式** `ok === false` 才算失败）。视觉另起一份 `.tk-tr-*`：
               那套 `.tp-*` 规则全挂在 `.trace-panel`（380px 定宽 + 左边框 + 自滚动）
               下面，搬进来会把一张卡撑成一个面板。 -->
          <div v-for="(r, j) in t.trace" :key="j" class="tk-tr-call" :class="{ fail: r.ok === false }">
            <span class="tk-tr-dot"></span>
            <code>{{ r.tool }}</code>
            <span class="tk-tr-ms">{{ secs(r.elapsed_ms) }}</span>
            <div v-if="r.summary" class="tk-tr-sum">{{ r.summary }}</div>
          </div>
        </div>

        <!-- 🔴 快照**另起一段**，⛔ 不许并进上面的轮次里当成一条时间线：
             它是「中断那一刻」的样子，而一个「暂停过 → 恢复 → 跑完」的任务，
             库里留的仍是**恢复前**那一份（只有 `stop` 那条路会清掉它）
             ⇒ 混排会让它看起来像"最后那几步"，而它其实是中间的旧状态。 -->
        <div v-if="snapshot" class="tk-tr-snap">
          <div class="tk-tr-snap-h">中断时的快照</div>
          <div class="tk-dim">
            这是<strong>中断那一刻</strong>的步级状态，<strong>不是</strong>任务的最终轨迹：
            它说得出一件事<strong>没做完</strong>（下面是没跑完的那几步），
            而上面的轮次只记成功返回的调用。
            <template v-if="snapshot.created_at">中断时间：{{ snapshot.created_at }}。</template>
          </div>
          <div v-if="!snapshot.steps.length" class="tk-dim">快照里没有步级记录。</div>
          <div v-for="(s, i) in snapshot.steps" :key="i" class="tk-tr-call"
               :class="{ fail: s.ok === false }">
            <span class="tk-tr-dot"></span>
            <code>{{ s.tool || '(未知工具)' }}</code>
            <!-- 六档 `state` 的原文照摆（⛔ 不在前端翻译成中文再映射 —
                 服务端 `loop.py` 就是这套词，多一份映射就多一处会漂的东西）。 -->
            <span class="tk-tr-state">{{ s.state }}</span>
            <span class="tk-tr-ms">{{ secs(s.elapsed_ms) }}</span>
          </div>
        </div>
      </template>
    </details>
  </div>
</template>

<script setup>
import { ref, computed } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import { secs } from '../lib/duration.js'

const props = defineProps({
  //: `GET /agent/tasks[/{id}]` 回的那一行（+ 可选的 `pending_decisions`）。
  task: { type: Object, required: true },
  //: 对话气泡里用的紧凑版（去掉问题原文与轮次脚注）。
  dense: { type: Boolean, default: false },
  showQuestion: { type: Boolean, default: true },
  /*: 🆕 要不要渲染「轨迹」折叠区。**默认关**，只有任务屏（`TasksView`）打它。
   *
   *  ⛔ 别把它改成默认开：这条按任务串起逐轮轨迹的读面是**任务**的属性
   *  （`docs/agent-task-trace-replay-design.md` §3 的第一个字就是「落点是任务屏」），
   *  而对话屏右栏的 `TracePanel` 已经把**本线程**的同一批数据摆在那里了 ——
   *  同一个屏上两份同源数据是两份口径，第二次改必然只改一处。 */
  showTrace: { type: Boolean, default: false },
})
const emit = defineEmits(['changed'])
const app = useAppStore()

/* 哪个动作正在飞（**只用来按灰按钮**，绝不参与状态显示）。 */
const busy = ref('')
/* 就地提示（本仓口径：失败类提示就地、不弹 toast）。 */
const note = ref('')
const noteErr = ref(false)

const pendings = computed(() => props.task.pending_decisions || [])

/* 🔴 状态机只有这五档，且 `running` 那一档按 `control_req` **再分三态** ——
   后两态就是设计稿要求的「第三态」：点了暂停到真的停下之间，界面必须是
   「暂停中…」而不是「已暂停」。「已暂停」会让人以为可以立刻恢复，
   而那一刻执行体可能正卡在一个不可重放的工具里（最坏要等到它自己超时）。 */
const STATES = {
  running:       { label: '进行中',     key: 'running', spin: true,  icon: '' },
  pausing:       { label: '暂停中…',    key: 'pausing', spin: true,  icon: '' },
  stopping:      { label: '终止中…',    key: 'stopping', spin: true, icon: '' },
  paused:        { label: '已暂停',     key: 'paused',  spin: false, icon: Icons.stop },
  waiting_human: { label: '等待你确认', key: 'hitl',    spin: false, icon: Icons.lock },
  /* 🆕 第六态（挂起唤醒批）：任务在等**采集跑完**，之后会自己接着往下跑。
     🔴 `spin: true` 是刻意的：它与 `running` 都属于「平台在做事、等着就行」，
     转圈是唯一能让用户看出"它没死"的东西 —— `paused` / `waiting_human` 那两个
     **静止**的才是"轮到你动手了"。⛔ 别因为"它其实没在算"就把它改成静止的。 */
  waiting_event: { label: '等待采集完成', key: 'waiting', spin: true, icon: '' },
  completed:     { label: '已完成',     key: 'done',    spin: false, icon: Icons.check },
  failed:        { label: '已结束',     key: 'failed',  spin: false, icon: Icons.close },
}
const state = computed(() => {
  const st = props.task.status
  const ctrl = props.task.control_req
  if (st === 'running' && ctrl === 'pause') return STATES.pausing
  if (st === 'running' && ctrl === 'stop') return STATES.stopping
  return STATES[st] || { label: st || '未知', key: 'failed', spin: false, icon: Icons.alert }
})

const can = computed(() => {
  const st = props.task.status
  const ctrl = props.task.control_req
  return {
    // 已经请求过暂停/终止就不再重复给按钮：第二次点击只会再写一次同一个信号。
    pause: st === 'running' && !ctrl,
    // 🔴 **恢复只给 `paused`**（服务端的 CAS 谓词写死 `status='paused'`）。
    // ⛔ `waiting_event` 绝不能加进来 —— 见模板里那段注释与下面 `skip`。
    resume: st === 'paused',
    /* 🆕 「不等了」**只给 `waiting_event`**。它与 `resume` 是**两个不同的出口**：
       后者的谓词是 `status='paused'`，前者是 `status='waiting_event'`。
       把它们合成一个按钮就会退化成「用户点一次恢复，把一条采集还没跑完的任务放行」
       —— 那正是本批最贵的误伤面（模型会拿到一个不存在的采集结果）。 */
    // ⚠️ 这里**不判 `busy`**：其余按钮都是「在飞时置灰」而不是「消失」
    // （`:disabled="!!busy"`），单独让这一个消失会让卡片的高度在点击瞬间跳一下。
    skip: st === 'waiting_event',
    // ⚠️ 等待期**必须给终止**：那时没有执行体在读信号列，`request_control` 是
    // **当场落终态**（服务端那一列有交代）—— 不给就等于用户只能等到超期。
    stop: (st === 'running' && ctrl !== 'stop') || st === 'paused'
          || st === 'waiting_human' || st === 'waiting_event',
  }
})

/** 等待采集期（模板里那段说明用它）。 */
const waiting = computed(() => props.task.status === 'waiting_event')

/* ── 🆕 轨迹回放（只在 `showTrace` 时渲染）────────────────────────────── */

/*: `GET /agent/tasks/{id}/trace` 的响应体；`null` = **还没取过**。
    ⚠️ 三态必须分开：`null`（没取）/ 取到了 / `traceErr` 非空。
    把"还没取"渲染成空态，用户展开后看到的是「这个任务没有留下轨迹」——
    而那是一句**假话**（他还没取呢），且他无从分辨。 */
const trace = ref(null)
const traceErr = ref('')

/** 快照（`null` 时整段不渲染）。模板里三处用它，抽出来免得三处各写一遍 `trace &&`。 */
const snapshot = computed(() => (trace.value && trace.value.interrupted_snapshot) || null)

/* 🔴 **`@toggle` 是懒取的唯一钩子，且必须带 `opened` 判断**：
   `<details>` 的 `toggle` 事件**收起时也会触发**（它报的是"状态变了"，
   `e.target.open` 才是新状态）。不判它 ⇒ 收起一次就再取一次接口，
   而这块的值一次就够（轨迹是**已发生事实**的回放，不会变）。 */
function onTraceToggle(e) {
  if (!e || !e.target || !e.target.open) return
  // 🔴 只挡「**取成功过**」这一档（⛔ 不是 `|| traceErr`）：失败后再展开一次就是
  //   用户发起的重试，而这条读面没有别的重试入口。挡上它 = 一次网络抖动之后
  //   这一块到刷新页面为止**永远是「读取失败」**。
  if (trace.value) return
  loadTrace()
}

/** ⚠️ 失败就地把话说清楚（复用 `failMsg` —— 它给的 404 那句话正是这一档要说的：
    任务已不在你的范围内），⛔ 不弹 toast（本仓口径：失败类提示就地，见 §3.1）。 */
async function loadTrace() {
  trace.value = null
  traceErr.value = ''
  try {
    trace.value = await app.getTaskTrace(props.task.id)
  } catch (err) {
    traceErr.value = failMsg(err)
  }
}

/** 问答原文的**摘要**（截断 + 一个省略号）。
 *
 *  🔴 折行在这里不可行：一张任务卡里塞两段完整问答，卡片会长到把「批准」按钮
 *  挤出视野。摘要是**有损**的，所以必须留下"这里还有下文"的痕迹 ——
 *  ⛔ 别省掉那个 `…`：截得干干净净的句子读起来像**说完了**。
 *
 *  ⚠️ 按**字符**截（⛔ 不是 `slice` 前的字节数）：JS 的字符串下标就是 UTF-16 码元，
 *  中文一个字一个下标，这里够用。真要用 `Intl.Segmenter` 处理组合字/emoji 是
 *  over-kill —— 摘要本来就不求精确。 */
function brief(s, n) {
  const t = String(s || '').replace(/\s+/g, ' ').trim()
  return t.length > n ? t.slice(0, n) + '…' : t
}

function argsText(d) {
  try { return JSON.stringify(d.args || {}, null, 2) } catch (e) { return String(d.args) }
}

/** 这一步能不能**重放**（`agent-crawl-run-tool-design.md` §11.3）。
 *
 * 🔴 **缺键 = 不可重放**，与后端 `tool_replayable` 的 fail-closed 默认**同一方向**
 * （那边认不出来也回 `false`）。报错的那一档必须是**更重**的那一档：
 * 说错了的代价是不对称的 —— 把不可撤销的说成可重放会让人少想一秒，
 * 反过来只是多一句提醒。
 *
 * ⚠️ 判据是**服务端给的这一位**，⛔ 不是前端按工具名猜（另一份名单必然会漂移）。 */
function canReplay(d) {
  return d && d.replayable === true
}

/** 批准按钮的 tooltip。两档的差别只在**这一次点下去会不会不可逆**。 */
function approveTitle(d) {
  return canReplay(d)
    ? '批准：这次调用会真的执行；这一步是幂等的（重复执行结果相同，可安全重放）'
    : '批准：这次调用会真的执行（不可撤销）'
}

/** 出错时给一句**能据此行动**的话。409/404 的 `detail` 服务端已经写成人话了。 */
function failMsg(e) {
  if (e && e.status === 404) return '这条任务不存在，或者已经不在你的范围内。'
  if (e && e.status === 409) return (e.message || '') + '（刷新一下看看最新状态）'
  if (e && e.status === 503) return '写入失败，请稍后重试。'
  return '请求失败：' + ((e && e.message) || e)
}

async function run(kind, fn, okMsg) {
  if (busy.value) return
  busy.value = kind
  note.value = ''
  noteErr.value = false
  try {
    const d = await fn()
    if (d && d.resumed === false) {
      // 🔴 决定**已经生效**（不会被回滚），只是这次没把执行体接回去 ——
      // 重试只会拿到 409「已经决过了」。所以文案里**不许**出现「请重试」。
      noteErr.value = true
      note.value = d.note || '决定已生效，但本次未能接回执行体。'
    } else {
      note.value = okMsg
    }
    emit('changed')
  } catch (e) {
    noteErr.value = true
    note.value = failMsg(e)
  } finally {
    busy.value = ''
  }
}

function control(kind) {
  const okMsg = {
    // ⚠️ 这三句都是「已受理」，**不是**「已完成」：真正的状态由外层轮询回读。
    pause: '已请求暂停，执行体走到下一个检查点就会停下（工具在途时要等它返回）。',
    resume: '正在从断点继续…',
    stop: '已请求终止。',
  }[kind]
  return run(kind, () => app.controlTask(props.task.id, kind), okMsg)
}

/** 🆕 「不等了，现在就继续」。**走的是与自动唤醒同一条服务端路径**
 *  （同一把 `claim_awaited` CAS），所以并发下也只有一个赢家。
 *
 *  ⚠️ 这句话里**不许**出现「采集已完成」之类的暗示：它注入给模型的正文是
 *  「状态未知」，模型接下来多半会据此说明这一点。文案说成"已完成"，
 *  用户就会拿一个不存在的采集结果去读模型的分析。
 *  ⚠️ 也**不是**「终止那条采集任务」：采集照跑完，数据落在采集侧照样看得见。 */
function skipWait() {
  return run('skip', () => app.skipWait(props.task.id),
             '已不再等待，任务正在接着跑。采集任务本身不受影响，仍旧会跑完。')
}

function approve(d) {
  return run('approve', () => app.decideTask(props.task.id, d.id, true),
             '已批准，这次调用会真的执行 —— 稍等它跑完。')
}
function reject(d) {
  return run('reject', () => app.decideTask(props.task.id, d.id, false),
             '已拒绝，任务会换条路继续。')
}
</script>
