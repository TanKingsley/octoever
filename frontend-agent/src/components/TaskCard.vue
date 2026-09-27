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
           而是让模型在「状态未知」的前提下接着往下跑（后端注入的正文就是这么写的）。 -->
      <button v-if="can.skip" class="tk-btn" :disabled="!!busy" @click="skipWait"
              title="不再等采集：立刻接着跑。采集那边的状态会记为「未知」，不会取消那条采集任务">
        <span v-html="Icons.restore"></span> 不等了，现在就继续
      </button>
      <button v-if="can.stop" class="tk-btn danger" :disabled="!!busy" @click="control('stop')"
              title="终止：任务立即结束，不留断点（与暂停不同，之后无法恢复）">
        <span v-html="Icons.stop"></span> 终止
      </button>
      <span v-if="task.iters" class="tk-dim" style="margin-left:auto">{{ task.iters }} 轮</span>
    </div>
  </div>
</template>

<script setup>
import { ref, computed } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'

const props = defineProps({
  //: `GET /agent/tasks[/{id}]` 回的那一行（+ 可选的 `pending_decisions`）。
  task: { type: Object, required: true },
  //: 对话气泡里用的紧凑版（去掉问题原文与轮次脚注）。
  dense: { type: Boolean, default: false },
  showQuestion: { type: Boolean, default: true },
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
             '已批准，那次调用现在会真的执行 —— 稍等它跑完。')
}
function reject(d) {
  return run('reject', () => app.decideTask(props.task.id, d.id, false),
             '已拒绝，任务会换条路继续。')
}
</script>
