<template>
  <div class="tasks-view">
    <h2 class="page-title">任务</h2>
    <!-- 🆕 2026-11-26（客户侧可用性批）：原 100 字压到 60 字 —— 首句说"这里有什么"，
         第二句说"什么时候会消失"，第三句指路。 -->
    <p class="page-intro">
      还没走完的提问 —— 被暂停的、等你确认的。
      <span class="tk-dim">在你点「终止」或它跑完之前一直保留，刷新也找得回；已结束的去门户驾驶舱看逐轮轨迹。</span>
    </p>

    <div class="tk-bar">
      <!-- 🆕 2026-11-07（全局 UI 批 3）：**手动**刷新要有在途反馈。
           旧写法 `@click="load(true)"` 走的是"静默"那条 —— 它不置 `state`、按钮也不置灰，
           于是在请求回来之前界面**一个字都不变**（慢网下人会以为没点上、再点一次）。
           轮询仍走 `load(true)` 静默（后台重读不该闪屏），手动这一颗走 `refreshNow()`。 -->
      <button class="tk-btn" :disabled="state === 'loading' || refreshing" @click="refreshNow">
        <span v-if="refreshing" class="tk-spin" style="width:11px;height:11px"></span>
        <span v-else v-html="Icons.refresh"></span> {{ refreshing ? '刷新中…' : '刷新' }}
      </button>
      <span class="tk-dim">每 {{ Math.round(POLL_MS / 1000) }} 秒自动刷新一次</span>
      <span v-if="msg" class="tk-note err" style="margin:0 0 0 auto">{{ msg }}</span>
    </div>

    <!-- 🔴 三态：**别让「还没读到」渲染成「一条都没有」** —— 那是本仓反复
         吃过的形状（一条假的空态会让人以为任务丢了，然后去别处找）。 -->
    <div v-if="state === 'loading'" class="empty-fill">
      <span class="tk-spin" style="width:14px;height:14px"></span>
      <div style="margin-top:10px">正在读取任务…</div>
    </div>

    <div v-else-if="state === 'error'" class="chat-banner err" style="margin:0;">
      <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
      <div><b>读取失败</b><br>{{ msg }}</div>
    </div>

    <div v-else-if="!rows.length" class="empty-fill">
      <div class="empty-ico" v-html="Icons.list"></div>
      <div class="eh">现在没有进行中的任务</div>
      <div class="es">去「对话」里提问吧 —— 需要你确认、或者被你暂停的任务会出现在这里。</div>
      <button class="tk-btn primary sm empty-act" @click="app.activeTab = 'chat'">去对话</button>
    </div>

    <!-- 🆕 `show-trace` 只有这一屏传：轨迹是**任务**的属性，而这是唯一的任务屏
         （`docs/archive/agent-task-trace-replay-design.md` §3）。⛔ 别给对话屏也传上。 -->
    <TaskCard v-else v-for="t in rows" :key="t.id" :task="t" show-trace @changed="load(true)" />
  </div>
</template>

<script setup>
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import TaskCard from '../components/TaskCard.vue'

const app = useAppStore()

/*: 自动刷新间隔。**不为了"实时"调小**：这一屏列的是人的动作（暂停/批准）的结果，
   1 秒和 3 秒对使用者的差别只在于服务端的账单上。 */
const POLL_MS = 2500

const rows = ref([])
const state = ref('loading')
const msg = ref('')
/* 🆕 2026-11-07（全局 UI 批 3）：手动刷新的在途标记。⛔ 别拿 `state === 'loading'` 代它 ——
   `load(true)` 刻意**不动** `state`（后台重读不清屏），两者不是一件事。 */
const refreshing = ref(false)
let timer = null

/* 手动刷新：在途期间按钮转圈 + 换字 + 置灰；底层仍走静默那条（不闪屏、失败只落一句提示）。 */
async function refreshNow() {
  if (refreshing.value) return
  refreshing.value = true
  try { await load(true) } finally { refreshing.value = false }
}

/* `silent` = 轮询触发的刷新：失败时**不动** `state`（界面不该因为一次网络抖动
   从"有内容"跳回"读取中"），只在角落里放一句提示。 */
async function load(silent = false) {
  if (!silent) { state.value = 'loading'; msg.value = '' }
  try {
    const tasks = await app.listTasks()
    /* 🔴 只给 `waiting_human` 的行补详情，不是省事：待决行是在**进入那个状态
       之前**落下的，决定之后立刻翻成 approved/rejected ⇒ 「有待决项」与
       「状态是 waiting_human」是同一件事。逐行取详情会在 100 条上限上打出
       100 个请求，而其中 99 个的答案恒定为空。 */
    const need = tasks.filter(t => t.status === 'waiting_human')
    const details = await Promise.all(need.map(t => app.getTask(t.id).catch(() => null)))
    const byId = {}
    details.forEach(d => { if (d) byId[d.id] = d })
    rows.value = tasks.map(t => byId[t.id] || t)
    state.value = 'ok'
    msg.value = ''
  } catch (e) {
    if (silent) msg.value = '刷新失败：' + ((e && e.message) || e)
    else { state.value = 'error'; msg.value = (e && e.message) || '加载失败' }
  }
}

/* 定时器**自续**（不是 setInterval）：`load()` 慢于间隔时 setInterval 会叠请求，
   而上一次还没回来就又发一次 —— 服务端看到的是同一个用户重复拉同一份列表。 */
function schedule() {
  /* 🔴 `stopped` 这道守卫是**必需的，不是保险**：`clearTimeout` 只能清掉**还没触发**的
     那个 handle，而本函数的两个调用点都在 `await` **之后** ——
       ① 定时器回调里 `await load(true)` 之后；
       ② `onMounted` 里 `await load()` 之后。
     卸载恰好落在那段 await 里时（网络慢时最易中，而 `listTasks` 后面还跟着一串
     `getTask`），清掉的是**已经触发过**的 handle ⇒ 下一句 `schedule()` 装上一个
     再没人能清的新定时器，此后每 2.5s 无限期打 `GET /api/v1/agent/tasks`。
     ⚠️ `document.visibilityState` 守卫**救不了这个**：SPA 切 tab 时页面一直是 visible。 */
  if (stopped) return
  clearTimeout(timer)
  timer = setTimeout(async () => {
    // 后台标签页不拉：这一屏没有需要"立刻看到"的东西（有待决项时用户会回来）。
    if (document.visibilityState === 'visible') await load(true)
    schedule()
  }, POLL_MS)
}

let stopped = false
onMounted(async () => { await load(); schedule() })
onBeforeUnmount(() => { stopped = true; clearTimeout(timer) })
</script>
