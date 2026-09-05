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
          <button v-if="d.status === 'running'" class="btn btn-danger btn-sm" :disabled="busyStop.has(d.id)" @click="stopTask(d)">
            <span v-if="busyStop.has(d.id)" class="spinner"></span><span v-else v-html="app.icons.stop"></span> 终止任务
          </button>
          <template v-else>
            <button v-if="needsDelivery(d) && store.canEdit && !isOccRound(d)" class="btn btn-primary btn-sm" @click="showDeliver = true">
              <span v-html="app.icons.database" style="opacity:.9"></span> 推送落库
            </button>
            <button v-if="canExportRun(d)" class="btn btn-ghost btn-sm" :disabled="busyCsv.has(d.id)" @click="downloadCsv(d)">
              <span v-if="busyCsv.has(d.id)" class="spinner"></span><span v-else v-html="app.icons.download"></span> 导出 CSV
            </button>
          </template>
          <button v-if="d.status === 'error' || (d.status === 'success' && d.produced === 0)"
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
import { ref, reactive, onMounted } from 'vue'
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

function statusText(st) {
  return st === 'running' ? '运行中' : st === 'error' ? '失败' : st === 'cancelled' ? '已终止' : '完成'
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

/* ── 结果文案（产出 0 也绝不空白）：增量全已见空轮 ≠ 抓取失效 ── */
function resultText(t) {
  if (t.error) return t.error
  if (qualityFlags(t).all_seen) return '本轮无新增（增量全已见）'
  if (t.produced === 0) return '未提取到有效数据'
  return '正常完成'
}
function errText(t) {
  if (t.status === 'running') return '—'
  if (t.status === 'cancelled') return '已手动终止'
  if (t.error) return t.error
  if (qualityFlags(t).all_seen) return '本轮无新增（增量全已见）'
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

async function stopTask(t) {
  const runId = taskIdOf(t)
  const name = t.source_name || t.source_id
  if (!(await confirm.ask({ title: `终止任务 #${runId}`, message: `采集源：${name}（已抓取 ${t.fetched || 0} 条）\n终止后不再继续抓取，已抓取部分照常保留。`, danger: true, confirmText: '终止任务' }))) return
  busyStop.add(t.id)
  try {
    await store.stopTask(runId)
    app.t('已发送终止指令', 'success')
    emitChanged()
  } catch (e) {
    app.t(e.message || '终止失败', 'error')
  } finally { busyStop.delete(t.id) }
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
    app.t('已导出 CSV', 'success')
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
