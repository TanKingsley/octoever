<template>
  <div class="drawer-mask" @click.self="$emit('close')">
    <aside class="drawer right wb-drawer" role="dialog" aria-modal="true" :aria-label="'任务详情 #' + d.id">
      <div class="drawer-head">
        <b>任务详情 #{{ d.id }}</b>
        <button class="btn btn-ghost btn-icon" @click="$emit('close')" title="关闭" aria-label="关闭"><span v-html="app.icons.close"></span></button>
      </div>
      <div class="drawer-body">
        <div class="drawer-sec">任务</div>
        <div class="kv"><span class="kv-k">采集源</span><span class="kv-v">{{ d.source_name }}</span></div>
        <div class="kv"><span class="kv-k">触发方式</span><span class="kv-v">{{ d.trigger === 'schedule' ? '定时调度' : '手动触发' }}</span></div>
        <div class="kv">
          <span class="kv-k">状态</span>
          <span class="kv-v">
            <span class="task-status" :class="'ts-' + d.status">
              <span v-if="d.status==='running'" class="spinner"></span>
              {{ statusText(d.status) }}
            </span>
          </span>
        </div>
        <div class="kv"><span class="kv-k">开始时间</span><span class="kv-v">{{ fmt(d.started_at) }}</span></div>
        <div class="kv"><span class="kv-k">结束时间</span><span class="kv-v">{{ fmt(d.finished_at) }}</span></div>
        <div class="kv"><span class="kv-k">耗时</span><span class="kv-v">{{ duration(d) }}</span></div>

        <div class="drawer-sec">抓取统计</div>
        <div class="kv"><span class="kv-k">抓取</span><span class="kv-v mono-num">{{ d.fetched }}</span></div>
        <div class="kv"><span class="kv-k">产出</span><span class="kv-v mono-num">{{ d.produced }}</span></div>
        <div v-if="incrDelta(d)" class="kv">
          <span class="kv-k">增量</span>
          <span class="kv-v">
            <span class="task-status ts-incr">新增 {{ incrDelta(d).new }}</span>
            <span class="muted" style="margin-left:6px">跳过已见 {{ incrDelta(d).skipped }}</span>
          </span>
        </div>
        <div v-if="qualityFlags(d).empty" class="kv">
          <span class="kv-k">质量</span>
          <span class="kv-v quality-hint">{{ qualityTitle(d) }}</span>
        </div>
        <div v-if="d.status !== 'running'" class="kv">
          <span class="kv-k">结果</span>
          <span class="kv-v" :class="{ err: resultText(d) !== '正常完成' && !d.error }">{{ resultText(d) }}</span>
        </div>
        <div v-if="d.next_retry_at" class="kv">
          <span class="kv-k">自动重试</span>
          <span class="kv-v">已重试 <b>{{ d.retry_count }}</b> 次 · 下次 {{ fmt(d.next_retry_at) }}</span>
        </div>
        <div v-else-if="d.status === 'error' && d.retry_count" class="kv">
          <span class="kv-k">自动重试</span>
          <span class="kv-v">已重试 <b>{{ d.retry_count }}</b> 次（已耗尽，此为终局失败）</span>
        </div>

        <div class="drawer-sec">输出目标</div>
        <div class="kv">
          <span class="kv-k">落库表</span>
          <span class="kv-v mono">
            <button v-if="d.target_table" class="table-link mono" @click="openInNl2sql(d.target_table)">
              <span v-html="app.icons.link" style="opacity:.65"></span>{{ d.target_table }}
            </button>
            <span v-else>—</span>
          </span>
        </div>
        <div class="kv"><span class="kv-k">数据源</span><span class="kv-v">{{ d.datasource_id || '空间默认库' }}</span></div>

        <div v-if="d.error" class="drawer-sec">错误摘要</div>
        <div v-if="d.error" class="err-box">{{ d.error }}</div>

        <template v-if="d.failed_urls && d.failed_urls.length">
          <div class="drawer-sec">失败 URL 样本 <span class="count">{{ d.failed_urls.length }}</span></div>
          <div class="fail-list">
            <div v-for="(f, i) in d.failed_urls" :key="i" class="fail-item">
              <span class="fail-reason">{{ f.reason }}</span>
              <span class="mono fail-url" :title="f.url">{{ f.url }}</span>
            </div>
          </div>
        </template>

        <div class="drawer-foot">
          <button v-if="d.status === 'running'" class="btn btn-danger btn-sm"
                  :class="{ 'is-stopping': isStopping(d) }"
                  :title="isStopping(d) ? '终止已受理：引擎在页面边界收手' : '终止任务（本轮立即收手，已抓部分照常保留；终止不可逆）'"
                  :disabled="busyStop.has(d.id) || isStopping(d)" @click="stopTask(d)">
            <span v-if="busyStop.has(d.id) || isStopping(d)" class="spinner"></span><span v-else v-html="app.icons.stop"></span> {{ isStopping(d) ? '终止已受理' : '终止任务' }}
          </button>
          <template v-else>
            <button v-if="needsDelivery(d) && store.canEdit && !isOccRound(d)" class="btn btn-primary btn-sm" @click="showDeliver = true">
              <span v-html="app.icons.database" style="opacity:.9"></span> 推送落库
            </button>
            <button v-if="canExportRun(d)" class="btn btn-ghost btn-sm" :disabled="busyCsv.has(d.id)" @click="downloadCsv(d)">
              <span v-if="busyCsv.has(d.id)" class="spinner"></span><span v-else v-html="app.icons.download"></span> 导出 CSV
            </button>
          </template>
          <!-- 暂停：仅非持续任务（持续父行会被下一 tick 刷回 running，后端 409）；账本轮亦排除 -->
          <button v-if="d.status === 'running' && !d.continuous && !isOccRound(d)" class="btn btn-ghost btn-sm"
                  :title="isPausing(d) ? '暂停已受理（引擎到页边界才收手）' : '暂停任务（本轮优雅收手，已抓部分保留；之后可点「继续抓取」再抓一次）'"
                  :class="{ 'is-pausing': isPausing(d) }"
                  :disabled="isPausing(d)" @click="pauseTask(d)">
            <span v-if="isPausing(d)" class="spinner"></span><span v-else v-html="app.icons.pause"></span> {{ isPausing(d) ? '暂停已受理' : '暂停' }}
          </button>
          <!-- 继续：轻量语义 = 对该源重新发起一次采集（非游标续跑），title 如实标注能否跳过已抓 URL。
               title 走 store.resumeTip（三处「继续」入口共用一份文案，勿再本地拼）。 -->
          <button v-if="d.status === 'paused'" class="btn btn-primary btn-sm" :title="store.resumeTip(d)"
                  :disabled="busyRetry.has(d.id)" @click="resumeTask(d)">
            <span v-if="busyRetry.has(d.id)" class="spinner"></span><span v-else v-html="app.icons.play"></span> 继续抓取
          </button>
          <button v-if="d.status === 'error' || d.status === 'empty'"
                  class="btn btn-primary btn-sm" :disabled="busyRetry.has(d.id)" @click="retry(d)">
            <span v-if="busyRetry.has(d.id)" class="spinner"></span><span v-else v-html="app.icons.refresh"></span> 重新抓取该源
          </button>
          <button v-else class="btn btn-ghost btn-sm" @click="$emit('close')">关闭</button>
          <span class="spacer"></span>
          <button v-if="d.source_id" class="btn btn-ghost btn-sm" @click="openSource(d)"><span v-html="app.icons.eye" style="opacity:.7"></span> 查看采集源</button>
        </div>
      </div>
    </aside>

    <!-- 任务投放（推送落库 / 导出文件）：未落库留存任务的跑后投放抽屉 -->
    <TaskDeliverModal v-if="showDeliver" :task="d" @close="showDeliver = false" @delivered="onDelivered" />
  </div>
</template>

<script setup>
import { ref, reactive, onMounted, onBeforeUnmount } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore } from '../stores/sources.js'
import { useConfirmStore } from '../stores/confirm.js'
import { canExportRun, needsDelivery } from '../stores/sources.js'
import TaskDeliverModal from './TaskDeliverModal.vue'
import { go } from '../router.js'

const props = defineProps({ task: { type: Object, required: true } })
const emit = defineEmits(['close', 'changed'])

const app = useAppStore()
const store = useSourceStore()
const confirm = useConfirmStore()

const d = ref(props.task)
/* 详情深操作归属「任务 id」：Dashboard 传的 recentTasks 可能是账本轮（round_of 指向连续父行），
   拉详情/终止/导出一律走父行 id（账本轮自身不在 crawl_runs，按它操作会 404）。 */
const taskIdOf = store.taskIdOf
/* 纯账本轮（父行已删/未加载成功时落到 occurrence）不做投放，投放回任务历史父行操作 */
const isOccRound = (t) => !!(t && t.round_of && t.round_of !== t.id)

onMounted(async () => {
  try {
    const full = await store.loadRun(taskIdOf(props.task))
    if (full && full.id) d.value = full
  } catch { /* 列表数据够用，静默降级 */ }
})

/* 除 running/success 外每个值都必须显式列出：默认分支是「完成」，漏一个就会把
   未采集到/部分采集/已暂停静默谎报成跑完了。
   错误列文案不在此处（errText 走 t.error 透出后端写的「已暂停，可继续」）。 */
function statusText(st) {
  return st === 'running' ? '运行中' : st === 'error' ? '失败'
    : st === 'cancelled' ? '已终止' : st === 'paused' ? '已暂停'
      : st === 'partial' ? '部分采集' : st === 'empty' ? '未采集到' : '完成'
}
function fmt(s) { return s ? String(s).slice(0, 19).replace('T', ' ') : '—' }

function qualityFlags(t) {
  const q = (t && t.quality_flags) || {}
  return q && typeof q === 'object' ? q : {}
}
function qualityTitle(t) {
  const q = qualityFlags(t)
  const parts = [`抓取 ${q.fetched ?? t.fetched ?? 0} 页但产出 0 条，疑似选择器/页面结构未命中`]
  if (q.dedup_ratio > 0) parts.push(`本次运行内容去重率 ${Math.round(q.dedup_ratio * 100)}%`)
  return parts.join('，')
}

/* ── 持续增量（v0.34）：quality_flags.seen_new/seen_skipped → 本轮新增/跳过已见口径 ── */
function incrDelta(t) {
  const q = qualityFlags(t)
  const n = Number(q.seen_new) || 0
  const s = Number(q.seen_skipped) || 0
  return (n > 0 || s > 0) ? { new: n, skipped: s } : null
}

/* ── 结果文案（产出 0 也绝不空白）：增量全已见空轮 ≠ 抓取失效 ──
   partial/empty 各有诚实文案；all_seen 优先级仍最高（「正常无事发生」不是「抓不到」）。 */
function resultText(t) {
  if (t.error) return t.error
  if (qualityFlags(t).all_seen) return '本轮无新增（增量全已见）'
  if (t.status === 'partial') return '部分采集（部分页面未提取到内容）'
  if (t.status === 'empty') return '未采集到（本轮未提取到任何数据）'
  if (t.produced === 0) return '未提取到有效数据'
  return '正常完成'
}
function errText(t) {
  if (t.status === 'running') return '—'
  if (t.status === 'cancelled') return '已手动终止'
  if (t.error) return t.error
  if (qualityFlags(t).all_seen) return '本轮无新增（增量全已见）'
  if (t.status === 'partial') return '部分页面未提取到内容（已抓部分已保留）'
  if (t.status === 'empty') return '本轮未提取到任何数据'
  if (t.produced === 0) return '未提取到有效数据'
  return '—'
}
function duration(t) {
  if (!t.finished_at || !t.started_at) return '—'
  const a = new Date(String(t.started_at).replace(' ', 'T')).getTime()
  const b = new Date(String(t.finished_at).replace(' ', 'T')).getTime()
  if (isNaN(a) || isNaN(b) || b < a) return '—'
  const s = Math.round((b - a) / 1000)
  if (s < 60) return s + ' 秒'
  return Math.floor(s / 60) + ' 分 ' + (s % 60) + ' 秒'
}

const busyRetry = reactive(new Set())
const busyStop = reactive(new Set())
const pausing = reactive(new Set())   // 已受理暂停的 run_id（后端"pausing"只是受理，行仍 running）
const stopping = reactive(new Set())  // 已受理终止的 run_id（同理：页边界才收手）
const busyCsv = reactive(new Set())
const showDeliver = ref(false)  // 任务投放抽屉（推送落库 / 导出文件）

function onDelivered() {
  showDeliver.value = false
  emitChanged()  // 推送成功：关抽屉 + 通知父层刷新（任务落库表列随之出现）
}

async function retry(t) {
  const name = t.source_name || t.source_id
  if (!(await confirm.ask({ title: '重新抓取', message: `重新触发一次抓取？\n采集源：${name}\n（会为该源新建一条任务记录）`, confirmText: '重新抓取' }))) return
  busyRetry.add(t.id)
  try {
    await store.runSource(t.source_id)
    emitChanged()
  } finally { busyRetry.delete(t.id) }
}

/* 终止：**不弹确认框**（用户 2026-09-10，与暂停/继续同款）；不可逆说明移进按钮 title，
   受理后转 spinner「终止已受理」，由 ensurePoll 的 2s 轮询把行刷到 cancelled 后自动复位。 */
async function stopTask(t) {
  const runId = taskIdOf(t)
  if (stopping.has(runId) || busyStop.has(t.id)) return
  busyStop.add(t.id)
  try {
    await store.stopTask(runId)
    stopping.add(runId)
    emitChanged()
    ensurePoll()
  } catch (e) {
    app.t(e.message || '终止失败', 'error')
  } finally { busyStop.delete(t.id) }
}

/* 暂停/继续后**刻意不关抽屉**（emitChanged 会关）：暂态变化正是用户要看的，
   原地重拉详情刷新即可（轮询把行刷成 paused 后此处同步）。 */
async function refresh() {
  try {
    const full = await store.loadRun(taskIdOf(d.value))
    if (full && full.id) d.value = full
  } catch { /* 拉取失败保留旧数据，不挡抽屉 */ }
  emit('changed')
}

/* ── 任务暂停：与「终止」共用收手机制（页边界收手 + 已抓部分落库），只差终局状态 paused ──
   无确认框、点击即发（用户 2026-09-10 定）；后端返回 "pausing" 只是**已受理**，故不乐观翻 status，
   改记 run_id 进 pausing 集合 → spinner +「暂停已受理」，watch 在行不再是 running 时自动清账。 */
async function pauseTask(t) {
  const runId = taskIdOf(t)
  busyStop.add(t.id)
  try {
    await store.pauseTask(runId)
    pausing.add(runId)
    await refresh()
    ensurePoll()
  } catch (e) {
    app.t(e.message || '暂停失败', 'error')
  } finally { busyStop.delete(t.id) }
}
/* 受理窗口可持续数十秒（引擎到页边界才收手），期间按钮保持 spinner 且不吃 :disabled 降透明度 */
function isPausing(t) { return pausing.has(taskIdOf(t)) }
function isStopping(t) { return stopping.has(taskIdOf(t)) }
/* 受理后清账靠自己轮询本 run —— 本组件挂在 Dashboard（只刷 mergedTasks/recentTasks，**不维护
   store.tasks**），跟随父层刷新会永远等不到。停止/暂停共用一条 2s 轮询：两者都只在页边界生效，
   故都只能「读真值」、不能乐观翻转 status。 */
let poller = null
function stopPoll() { if (poller) { clearInterval(poller); poller = null } }
function ensurePoll() {
  const pending = () => pausing.size + stopping.size > 0
  if (poller || !pending()) return
  poller = setInterval(async () => {
    try {
      const full = await store.loadRun(taskIdOf(d.value))
      if (full && full.id) d.value = full
    } catch { /* 单跳失败不打断，下一跳重试 */ }
    if (d.value.status !== 'running') {
      const rid = taskIdOf(d.value)
      pausing.delete(rid); stopping.delete(rid)
    }
    if (!pending()) stopPoll()
  }, 2000)
}
onBeforeUnmount(stopPoll)

/* ── 任务继续：轻量语义 = 对该源重新发起一次采集（等价「立即抓取」），不是游标续跑。
   如实说明（断点续跑 vs 从头重抓 + append 警告）挂按钮 title，见 store.resumeTip —— 无确认框。 ── */
async function resumeTask(t) {
  busyRetry.add(t.id)
  try {
    await store.runSource(t.source_id)
    await refresh()
  } catch (e) {
    app.t(e.message || '继续失败', 'error')
  } finally { busyRetry.delete(t.id) }
}

async function downloadCsv(t) {
  const runId = taskIdOf(t)
  busyCsv.add(t.id)
  try {
    const r = await app.api('/api/v1/crawl/tasks/' + runId + '/export', { _silent: true })
    const blob = await r.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'task_' + runId + '_' + (t.target_table || 'results') + '.csv'
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  } catch (e) {
    app.t(e.message || '导出失败', 'error')
  } finally { busyCsv.delete(t.id) }
}

function openInNl2sql(table) {
  if (!table) return
  localStorage.setItem('nl2sql_preset_table', table)
  window.location.href = '/'
}

function openSource(t) {
  if (!t.source_id) return
  $emitClose()
  go('/sources/' + t.source_id)
}

function $emitClose() { emit('close') }
function emitChanged() {
  $emitClose()
  emit('changed')
}
</script>
