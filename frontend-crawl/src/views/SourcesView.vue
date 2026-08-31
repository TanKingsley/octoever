<template>
  <div>
    <section class="sec">
      <div class="sec-head">
        <input class="search-input" v-model="q" placeholder="搜索名称 / 域名 / 种子 URL…" />
        <select class="mini-select" v-model="st" title="按状态筛选">
          <option value="">全部状态</option>
          <option v-for="(l,k) in STATUS_LABEL" :key="k" :value="k">{{ l }}</option>
        </select>
        <select class="mini-select" v-model="ty" title="按类型筛选">
          <option value="">全部类型</option>
          <option v-for="(l,k) in TYPE_LABEL" :key="k" :value="k">{{ l }}</option>
        </select>
        <div class="spacer"></div>
        <button class="btn btn-ghost btn-sm" :disabled="refreshing" @click="refreshSources">
          <span v-if="refreshing" class="spinner"></span>
          <span v-else v-html="app.icons.refresh"></span>
          刷新
        </button>
      </div>

      <div class="card">
        <div class="table-wrap">
          <table class="src-table">
            <thead>
              <tr>
                <th style="width:34px"><input type="checkbox" :checked="allChecked" @change="toggleAll" /></th>
                <th>采集源</th>
                <th>状态</th>
                <th>类型</th>
                <th>域名</th>
                <th>所属站点</th>
                <th>限速</th>
                <th v-if="store.isSuper">启用</th>
                <th>创建人</th>
                <th>最近运行</th>
                <th style="width:220px">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="s in paged" :key="s.id" :class="{ running: s.run_state && s.run_state.running }"
                  class="row-link" @click="go('/sources/' + s.id)">
                <td @click.stop><input type="checkbox" :value="s.id" v-model="sel" /></td>
                <td>
                  <div class="src-name">
                    <span class="nm" :title="s.name">{{ s.name }}</span>
                  </div>
                </td>
                <td>
                  <!-- gaps doc D 状态合并：非超管只见「运行中/已停止/异常」，审批/启用细节折叠进详情页 -->
                  <span v-if="store.isSuper" class="td-status">
                    <span class="dot" :class="'d-' + s.status"></span>{{ STATUS_LABEL[s.status] }}
                  </span>
                  <span v-else class="td-status">
                    <span class="dot" :class="'d-' + collapsedStatus(s).key"></span>{{ collapsedStatus(s).label }}
                    <span v-if="s.status !== 'approved'" class="muted" style="font-size:11px">· {{ STATUS_LABEL[s.status] }}</span>
                    <span v-else-if="!s.enabled" class="muted" style="font-size:11px">· 未启用</span>
                  </span>
                  <!-- P1 #6 反爬自动暂停徽标：paused_until 到期即隐去（服务端惰性恢复同口径，客户端只做展示判定） -->
                  <span v-if="isPaused(s)" class="drift-badge anti-pause" :title="pauseTip(s)">
                    <span v-html="app.icons.alert" style="opacity:.85"></span>已暂停至 {{ pauseUntil(s) }}
                  </span>
                    <!-- A1 超管手动恢复反爬暂停源：后端 POST /sources/{id}/resume 清暂停态、冷却期立即解除 -->
                    <button v-if="isPaused(s) && store.isSuper" class="btn btn-ghost btn-sm" style="margin-left:6px"
                            title="手动恢复采集（清反爬暂停、冷却期立即解除）"
                            @click.stop="resume(s)"><span v-html="app.icons.play"></span>恢复</button>
                </td>
                <td class="muted">{{ TYPE_LABEL[s.type] || s.type }}</td>
                <td class="muted dom" :title="(s.allowed_domains || []).join('，')">
                  {{ firstDomain(s) }}
                  <template v-if="(s.allowed_domains || []).length > 1"> +{{ s.allowed_domains.length - 1 }}</template>
                </td>
                <td>
                  <a v-if="s.data_source_name" class="ds-count-link" :title="'查看归属站点档案'" @click.stop="openDs(s)">{{ s.data_source_name }}</a>
                  <span v-else class="muted">—</span>
                </td>
                <td class="muted">{{ (s.fetch && s.fetch.rate_per_min) || 0 }}/分</td>
                <td v-if="store.isSuper">
                  <label v-if="s.status === 'approved'" class="toggle"
                         :title="s.enabled ? '停用' : '启用'">
                    <input type="checkbox" :checked="s.enabled"
                           @change.stop="store.toggleEnabled(s)" />
                    <span class="slider"></span>
                  </label>
                  <span v-else class="muted">—</span>
                </td>
                <td class="muted">{{ s.created_by || '—' }}</td>
                <td class="muted">
                  <template v-if="s.run_state && s.run_state.running">
                    <span class="run-tag"><span class="spinner"></span> 抓取中 {{ s.run_state.fetched || 0 }}</span>
                  </template>
                  <template v-else>
                    <span v-if="runState(s).running" class="run-tag"><span class="spinner"></span> 抓取中</span>
                    <span v-else-if="runState(s).failed" class="run-tag err" :title="runState(s).error">失败</span>
                    <span v-else-if="runState(s).finished_at" class="run-tag" :title="runTip(s)">{{ fmt(runState(s).finished_at) }}</span>
                    <span v-else>—</span>
                  </template>
                </td>
                <td @click.stop>
                  <div class="btn-group">
                    <button class="btn btn-ghost btn-sm" title="详情" aria-label="详情" @click="go('/sources/' + s.id)"><span v-html="app.icons.eye"></span></button>
                    <button v-if="store.canEdit && (s.status !== 'approved' || store.isSuper)" class="btn btn-ghost btn-sm" title="编辑" aria-label="编辑" @click="$emit('edit', s)"><span v-html="app.icons.edit"></span></button>
                    <button v-if="s.status === 'draft' && store.canEdit" class="btn btn-ghost btn-sm" title="提交审核" aria-label="提交审核" :disabled="busySubmit.has(s.id)" @click="submitSource(s.id)"><span v-if="busySubmit.has(s.id)" class="spinner"></span><span v-else v-html="app.icons.check"></span></button>
                    <button v-if="canRun(s)" class="btn btn-primary btn-sm" title="立即抓取" aria-label="立即抓取" :disabled="busyRun.has(s.id)" @click="runSource(s)"><span v-if="busyRun.has(s.id)" class="spinner"></span><span v-else v-html="app.icons.play"></span></button>
                    <button v-if="store.canEdit && (s.status !== 'approved' || store.isSuper)" class="btn btn-ghost btn-sm hover-red" title="删除" aria-label="删除" @click="remove(s)"><span v-html="app.icons.trash"></span></button>
                  </div>
                </td>
              </tr>
              <!-- E5 列表骨架屏：首屏加载中先占位，避免空态/内容闪烁 -->
              <tr v-if="store.loading && !store.sources.length" class="skel-row">
                <td colspan="11">
                  <div class="skel">
                    <div class="skel-bar" style="width:28%"></div>
                    <div class="skel-bar" style="width:14%"></div>
                    <div class="skel-bar" style="width:18%"></div>
                    <div class="skel-bar" style="width:12%"></div>
                    <div class="skel-bar" style="width:10%"></div>
                  </div>
                </td>
              </tr>
              <tr v-else-if="!filtered.length">
                <!-- gaps E 空态示例引导：非超管折叠掉「启用」列，colspan 随之少 1 -->
                <td :colspan="store.isSuper ? 11 : 10" class="empty-state empty-cell">
                  <template v-if="store.sources.length">
                    <div class="icon" v-html="app.icons.filter"></div>
                    <h3>没有匹配的采集源</h3>
                    <p>调整上方筛选或搜索关键词试试。</p>
                  </template>
                  <template v-else>
                    <div class="icon" v-html="app.icons.octopus"></div>
                    <h3>还没有采集源</h3>
                    <p class="start-example">这样开始：</p>
                    <ol class="start-steps">
                      <li>点击右上角「新建采集源」，粘一个列表页 URL（如 <code>https://example.gov.cn/list</code>）</li>
                      <li>点「自动识别」→ 判定类型 + 推荐模板，一键应用</li>
                      <li>保存 → 提交（合规检查）→ 批准后点「立即抓取」</li>
                    </ol>
                  </template>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- 客户端分页 -->
      <div v-if="filtered.length > pageSize" class="page-nav">
        <span class="hint">第 {{ page }} / {{ totalPages }} 页 · 共 {{ filtered.length }} 条</span>
        <div class="btn-group">
          <button class="btn btn-ghost btn-sm" :disabled="page <= 1" @click="page--">上一页</button>
          <button class="btn btn-ghost btn-sm" :disabled="page >= totalPages" @click="page++">下一页</button>
        </div>
      </div>
    </section>

    <div v-if="sel.length" class="batch-bar" :class="{ disabled: store.loading }">
      <span class="hint">已选 {{ sel.length }} 项</span>
      <button v-if="store.isSuper" class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="batchToggle(true)"><span v-if="batchBusy" class="spinner"></span>批量启用</button>
      <button v-if="store.isSuper" class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="batchToggle(false)"><span v-if="batchBusy" class="spinner"></span>批量停用</button>
      <button class="btn btn-danger btn-sm" :disabled="batchBusy" @click="batchRemove"><span v-if="batchBusy" class="spinner"></span>批量删除</button>
      <button class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="sel = []">取消</button>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, STATUS_LABEL, TYPE_LABEL } from '../stores/sources.js'
import { useUiStore } from '../stores/ui.js'
import { useConfirmStore } from '../stores/confirm.js'
import { go } from '../router.js'

defineEmits(['edit'])
const app = useAppStore()
const store = useSourceStore()
const ui = useUiStore()
const confirm = useConfirmStore()

function openDs(s) { if (s.data_source_id) ui.openDsDetail(s.data_source_id, 'info') }  // 采集源 → 归属站点档案

/* gaps doc D 状态合并：非超管列表把审批/启停状态折叠成「运行中/已停止/异常」三态（详情页看全量） */
function collapsedStatus(s) {
  const rs = s.run_state || {}
  if (rs.running) return { key: 'running', label: '运行中' }
  if (rs.failed) return { key: 'error', label: '异常' }
  return { key: 'stopped', label: '已停止' }
}

const q = ref('')
const st = ref('')
const ty = ref('')
const sel = ref([])

/* A5 防双击：每行 in-flight guard（reactive Set 驱动按钮 disabled+spinner，防双 POST） */
const busyRun = reactive(new Set())
const busySubmit = reactive(new Set())
const batchBusy = ref(false)
async function runSource(s) {
  busyRun.add(s.id)
  try { await store.runSource(s.id) } finally { busyRun.delete(s.id) }
}
async function submitSource(id) {
  busySubmit.add(id)
  try { await store.submitSource(id) } finally { busySubmit.delete(id) }
}

/* G2.3 刷新反馈：loadSources 不置 store.loading（那是 loadAll 全量口径），本地 refreshing 驱动 spinner+禁用 */
const refreshing = ref(false)
async function refreshSources() {
  refreshing.value = true
  try { await store.loadSources() } finally { refreshing.value = false }
}

const filtered = computed(() => store.sources.filter(s => {
  if (st.value && s.status !== st.value) return false
  if (ty.value && s.type !== ty.value) return false
  if (!q.value) return true
  const t = q.value.toLowerCase()
  return (s.name || '').toLowerCase().includes(t)
    || (s.seeds || []).some(x => String(x).toLowerCase().includes(t))
    || (s.allowed_domains || []).some(x => String(x).toLowerCase().includes(t))
}))

const allChecked = computed(() => filtered.value.length > 0 && sel.value.length === filtered.value.length)
function toggleAll(e) {
  sel.value = e.target.checked ? filtered.value.map(s => s.id) : []
}

/* 客户端分页（与站点档案同款） */
const page = ref(1)
const pageSize = 10
const totalPages = computed(() => Math.max(1, Math.ceil(filtered.value.length / pageSize)))
const paged = computed(() => filtered.value.slice((page.value - 1) * pageSize, page.value * pageSize))

watch([q, st, ty], () => { page.value = 1 })  // 筛选变化归位第一页
watch(() => store.sources.length, () => { if (page.value > totalPages.value) page.value = totalPages.value })

/* P1 #6 反爬自动暂停：paused_until 到期即隐去（客户端只做展示判定，服务端惰性恢复同口径） */
function isPaused(s) {
  const ac = s.anti_crawl
  if (!ac || !ac.paused) return false
  const until = ac.paused_until ? new Date(String(ac.paused_until).replace(' ', 'T')) : null
  return !!(until && !isNaN(until.getTime()) && until.getTime() > Date.now())
}
function pauseUntil(s) {
  const until = (s.anti_crawl || {}).paused_until
  return until ? String(until).slice(5, 16).replace('T', ' ') : ''
}
function pauseTip(s) {
  const ac = s.anti_crawl || {}
  return '反爬自动暂停：' + (ac.pause_reason || '连续 403/429 被判定为反爬拦截')
}

function canRun(s) { return s.status === 'approved' && s.enabled && store.canEdit && !(s.run_state && s.run_state.running) }
function firstDomain(s) { return (s.allowed_domains || [])[0] || '—' }
function fmt(s) { return s ? String(s).slice(5, 16) : '—' }

/* 最近运行：优先 live run_state（进程内最实时）；否则取 crawl_runs 持久化任务的最近一条。
   任务行按 started_at 倒序，首个命中即该源最近一次运行。 */
const runBySource = computed(() => {
  const m = {}
  for (const r of store.runs) if (!m[r.source_id]) m[r.source_id] = r
  return m
})
function runState(s) {
  const r = runBySource.value[s.id]
  return {
    running: !!(r && r.status === 'running'),
    failed: !!(r && r.status === 'error'),
    error: (r && r.error) || '',
    finished_at: (r && r.finished_at) || '',
    trigger: (r && r.trigger) || '',
    fetched: (r && r.fetched) || 0,
    produced: (r && r.produced) || 0,
  }
}
function runTip(s) {
  const r = runState(s)
  return `trigger=${r.trigger} 抓取 ${r.fetched} 产出 ${r.produced}`
}

async function remove(s) {
  if (!(await confirm.ask({ title: '删除采集源', message: `确定删除采集源「${s.name}」？此操作不可恢复。`, danger: true, confirmText: '删除' }))) return
  await store.removeSource(s.id)
}

/* A1 超管手动恢复反爬暂停源（清暂停态 + 冷却期立即解除，仅暂停且超管可见） */
async function resume(s) {
  if (!(await confirm.ask({ title: '恢复采集', message: `确定立即恢复采集源「${s.name}」？反爬暂停冷却期将立即解除，可能再次触发反爬拦截。`, confirmText: '恢复采集' }))) return
  try {
    await store.resumeSource(s.id)
  } catch (e) {
    app.t(e.message, 'error')
  }
}

async function batchToggle(on) {
  const targets = sel.value.slice()
  // 与单条切换同口径：仅 approved 且状态相反的才可操作；其余静默跳过并明确告知
  const actionable = targets.filter(id => {
    const s = store.sources.find(x => x.id === id)
    return !!s && s.status === 'approved' && s.enabled !== on
  })
  const skipped = targets.length - actionable.length
  if (!actionable.length) {
    app.t(`所选采集源均无需${on ? '启用' : '停用'}（仅已批准且状态相反的源可操作）`, 'warning')
    return
  }
  const extra = skipped ? `（${skipped} 个非已批准/状态一致将跳过）` : ''
  if (!(await confirm.ask({ title: on ? '批量启用' : '批量停用', message: `${on ? '启用' : '停用'}已选 ${actionable.length} 个采集源？${extra}`, confirmText: on ? '启用' : '停用' }))) return
  batchBusy.value = true
  try {
    for (const id of actionable) {
      const s = store.sources.find(x => x.id === id)
      if (s) await store.toggleEnabled(s)
    }
  } finally {
    batchBusy.value = false
  }
  sel.value = []
}
async function batchRemove() {
  const targets = sel.value.slice()
  // 与单条删除同口径：approved 源仅超管可删；编辑器勾选到的 approved 源在批量里跳过
  const deletable = targets.filter(id => {
    const s = store.sources.find(x => x.id === id)
    return !!s && (s.status !== 'approved' || store.isSuper)
  })
  const skipped = targets.length - deletable.length
  if (!deletable.length) {
    app.t('所选采集源均不可删除（已批准的仅超管可删）', 'warning')
    return
  }
  const extra = skipped ? `（${skipped} 个已批准的将跳过，仅超管可删）` : ''
  if (!(await confirm.ask({ title: '批量删除采集源', message: `确定删除已选 ${deletable.length} 个采集源？此操作不可恢复。${extra}`, danger: true, confirmText: '删除' }))) return
  batchBusy.value = true
  try {
    for (const id of deletable) {
      try {
        await store.removeSource(id)
      } catch (e) {
        app.t(e.message, 'error')
      }
    }
  } finally {
    batchBusy.value = false
  }
  sel.value = []
}
</script>
