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
        <button class="btn btn-ghost btn-sm" :disabled="store.loading" @click="store.loadAll()">
          <span v-if="store.loading" class="spinner"></span>
          <span v-else v-html="app.icons.refresh"></span>
          刷新
        </button>
      </div>

      <div class="card" style="margin-bottom:0">
        <div class="table-wrap">
          <table class="src-table">
            <thead>
              <tr>
                <th style="width:34px"><input type="checkbox" :checked="allChecked" @change="toggleAll" /></th>
                <th>采集源</th>
                <th>状态</th>
                <th>类型</th>
                <th>域名</th>
                <th>限速</th>
                <th>启用</th>
                <th>创建人</th>
                <th>最近运行</th>
                <th style="width:150px">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="s in filtered" :key="s.id" :class="{ running: s.run_state && s.run_state.running }"
                  @click="go('/sources/' + s.id)" style="cursor:pointer">
                <td @click.stop><input type="checkbox" :value="s.id" v-model="sel" /></td>
                <td>
                  <div class="src-name">
                    <span class="nm" :title="s.name">{{ s.name }}</span>
                    <span class="tag" :style="pill(s.status)" style="padding:1px 8px;font-size:10.5px">{{ STATUS_LABEL[s.status] }}</span>
                  </div>
                </td>
                <td>
                  <span class="td-status">
                    <span class="dot" :class="'d-' + s.status"></span>{{ STATUS_LABEL[s.status] }}
                  </span>
                </td>
                <td class="muted">{{ TYPE_LABEL[s.type] || s.type }}</td>
                <td class="muted dom" :title="(s.allowed_domains || []).join('，')">
                  {{ firstDomain(s) }}
                  <template v-if="(s.allowed_domains || []).length > 1"> +{{ s.allowed_domains.length - 1 }}</template>
                </td>
                <td class="muted">{{ (s.fetch && s.fetch.rate_per_min) || 0 }}/分</td>
                <td>
                  <label v-if="s.status === 'approved'" class="toggle" :class="{ disabled: !store.isSuper }"
                         :title="store.isSuper ? (s.enabled ? '停用' : '启用') : '仅超管可启停'">
                    <input type="checkbox" :checked="s.enabled" :disabled="!store.isSuper"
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
                    <button class="btn btn-ghost btn-sm" title="详情" @click="go('/sources/' + s.id)"><span v-html="app.icons.eye"></span></button>
                    <button v-if="store.canEdit && (s.status !== 'approved' || store.isSuper)" class="btn btn-ghost btn-sm" title="编辑" @click="$emit('edit', s)"><span v-html="app.icons.edit"></span></button>
                    <button v-if="s.status === 'draft' && store.canEdit" class="btn btn-ghost btn-sm" title="提交审核" @click="store.submitSource(s.id)"><span v-html="app.icons.check"></span></button>
                    <button v-if="canRun(s)" class="btn btn-primary btn-sm" title="立即抓取" @click="store.runSource(s.id)"><span v-html="app.icons.play"></span></button>
                    <button v-if="store.canEdit && (s.status !== 'approved' || store.isSuper)" class="btn btn-ghost btn-sm hover-red" title="删除" @click="remove(s)"><span v-html="app.icons.trash"></span></button>
                  </div>
                </td>
              </tr>
              <tr v-if="!filtered.length">
                <td colspan="10" class="empty-state" style="padding:40px">
                  {{ store.sources.length ? '没有匹配的采集源，调整筛选试试。' : '还没有采集源 —— 点击右上角「新建采集源」开始。' }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>

    <div v-if="sel.length" class="batch-bar" :class="{ disabled: store.loading }">
      <span class="hint">已选 {{ sel.length }} 项</span>
      <button v-if="store.isSuper" class="btn btn-ghost btn-sm" @click="batchToggle(true)">批量启用</button>
      <button v-if="store.isSuper" class="btn btn-ghost btn-sm" @click="batchToggle(false)">批量停用</button>
      <button class="btn btn-danger btn-sm" @click="batchRemove">批量删除</button>
      <button class="btn btn-ghost btn-sm" @click="sel = []">取消</button>
    </div>
  </div>
</template>

<script setup>
import { ref, computed } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, STATUS_LABEL, TYPE_LABEL } from '../stores/sources.js'
import { go } from '../router.js'

defineEmits(['new', 'edit', 'check', 'reject', 'snapshot'])
const app = useAppStore()
const store = useSourceStore()

const q = ref('')
const st = ref('')
const ty = ref('')
const sel = ref([])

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

const pill = status => {
  const map = {
    draft: { background: 'var(--c-surface-alt)', color: 'var(--c-text-muted)' },
    auto_check: { background: 'var(--c-info-light)', color: 'var(--c-info)' },
    pending_approval: { background: 'var(--c-warning-light)', color: '#d97706' },
    approved: { background: 'var(--c-success-light)', color: 'var(--c-success)' },
    rejected: { background: 'var(--c-danger-light)', color: 'var(--c-danger)' },
  }
  return map[status] || map.draft
}

async function remove(s) {
  if (!confirm(`确定删除采集源「${s.name}」？此操作不可恢复。`)) return
  await store.removeSource(s.id)
}

async function batchToggle(on) {
  const targets = sel.value.slice()
  if (!confirm(`${on ? '启用' : '停用'}已选 ${targets.length} 个采集源？`)) return
  for (const id of targets) {
    const s = store.sources.find(x => x.id === id)
    if (s && s.status === 'approved' && s.enabled !== on) await store.toggleEnabled(s)
  }
  sel.value = []
}
async function batchRemove() {
  const targets = sel.value.slice()
  if (!confirm(`确定删除已选 ${targets.length} 个采集源？此操作不可恢复。`)) return
  for (const id of targets) await store.removeSource(id)
  sel.value = []
}
</script>
