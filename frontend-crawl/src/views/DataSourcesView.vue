<template>
  <div class="ds-page ds-site-archive">
    <!-- 资产大盘指标行（纯前端真实数据，无伪造健康/归档） -->
    <div class="ds-metrics" aria-label="站点资产概览">
      <div class="ds-metric">
        <div class="ds-metric-info">
          <div class="ds-metric-lbl">站点总数</div>
          <div class="ds-metric-val">{{ metrics.total }}</div>
          <div class="ds-metric-sub">台账站点</div>
        </div>
        <div class="ds-metric-badge total" v-html="app.icons.database"></div>
      </div>
      <div class="ds-metric">
        <div class="ds-metric-info">
          <div class="ds-metric-lbl">已启用</div>
          <div class="ds-metric-val on">{{ metrics.enabled }}</div>
          <div class="ds-metric-sub">{{ pct(metrics.enabled) }} 占比</div>
        </div>
        <div class="ds-metric-badge on" v-html="app.icons.check"></div>
      </div>
      <div class="ds-metric">
        <div class="ds-metric-info">
          <div class="ds-metric-lbl">已停用</div>
          <div class="ds-metric-val off">{{ metrics.disabled }}</div>
          <div class="ds-metric-sub">{{ pct(metrics.disabled) }} 占比</div>
        </div>
        <div class="ds-metric-badge off" v-html="app.icons.stop"></div>
      </div>
      <div class="ds-metric">
        <div class="ds-metric-info">
          <div class="ds-metric-lbl">入口链接总数</div>
          <div class="ds-metric-val link">{{ metrics.urls }}</div>
          <div class="ds-metric-sub">候选抓取入口</div>
        </div>
        <div class="ds-metric-badge link" v-html="app.icons.link"></div>
      </div>
    </div>

    <!-- 工具栏 -->
    <div class="ds-toolbar">
      <input class="search-input" v-model="q" placeholder="搜索名称 / 主域名 / 标签…" />
      <select class="mini-select" v-model="cat" title="按业务分类筛选">
        <option value="">全部分类</option>
        <option v-for="c in CATEGORIES" :key="c" :value="c">{{ c }}</option>
      </select>
      <select class="mini-select" v-model="st" title="按启用状态筛选">
        <option value="">全部状态</option>
        <option value="1">已启用</option>
        <option value="0">已停用</option>
      </select>
      <div class="spacer"></div>
      <div class="ds-view-toggle" role="group" aria-label="视图切换">
        <button type="button" :class="{ active: view === 'card' }" @click="view = 'card'">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/></svg>
          卡片
        </button>
        <button type="button" :class="{ active: view === 'table' }" @click="view = 'table'">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>
          表格
        </button>
      </div>
      <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" @click="$emit('import')">
        <span v-html="app.icons.importFile"></span> 批量导入
      </button>
      <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" :disabled="exportBusy"
              title="导出站点台账为 CSV（盘点/归档/交接；凭据键 proxy 不导出；入口链接内容到各站「入口链接」页单导）"
              @click="doExport">
        <span v-if="exportBusy" class="spinner"></span><span v-else v-html="app.icons.exportFile"></span> 批量导出
      </button>
      <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" title="维护「栏目类型」建议词表（打标 datalist 与跨站装配共用；改名会同步已打标入口链接）"
              @click="ui.open('coltypes')">
        <span v-html="app.icons.settings"></span> 栏目词表
      </button>
      <button v-if="dsStore.canWrite" class="btn btn-primary btn-sm" @click="$emit('new')">
        <span v-html="app.icons.plus"></span> 新建站点
      </button>
    </div>

    <!-- 卡片视图 -->
    <div v-show="view === 'card'" class="ds-card-view">
      <div v-if="filtered.length" class="ds-card-grid">
        <div v-for="d in paged" :key="d.id" class="site-card" :class="{ selected: sel.includes(d.id) }" :data-tone="catTone(d)"
             role="button" tabindex="0" :aria-label="d.name" @click="ui.openDsDetail(d.id)" @keyup.enter="ui.openDsDetail(d.id)">
          <span class="sc-checkbox" :class="{ checked: sel.includes(d.id) }" role="checkbox" :aria-checked="sel.includes(d.id)"
                :tabindex="0" @click.stop="toggleSel(d)" @keyup.enter.stop="toggleSel(d)">
            <span v-html="app.icons.check"></span>
          </span>
          <div class="sc-header">
            <div class="sc-title-group">
              <div class="sc-title" :title="d.name">{{ d.name }}</div>
              <div class="sc-domain">{{ d.domain }}</div>
            </div>
            <div class="sc-actions">
              <button v-if="dsStore.canWrite" class="icon-btn" title="编辑" aria-label="编辑" @click.stop="ui.open('datasource', { editing: d })"><span v-html="app.icons.edit"></span></button>
              <button class="icon-btn" title="入口链接" aria-label="入口链接" @click.stop="ui.openDsDetail(d.id, 'urls')"><span v-html="app.icons.link"></span></button>
              <button v-if="dsStore.canWrite" class="icon-btn hover-red" :class="{ 'arm-on': armed === d.id }" :title="armed === d.id ? '再次点击确认删除' : '删除'" aria-label="删除" @click.stop="remove(d)"><span v-if="armed === d.id" class="arm-txt">确认删除</span><span v-else v-html="app.icons.trash"></span></button>
            </div>
          </div>
          <div class="sc-tags">
            <span class="tag">{{ d.category || '其他' }}</span>
            <!-- 启用 = 卡片直拨玻璃开关；无写权限角色保留只读 pill -->
            <label v-if="dsStore.canWrite" class="toggle mini" :title="d.enabled ? '停用该站点' : '启用该站点'" @click.stop>
              <input type="checkbox" :checked="d.enabled" :aria-label="d.enabled ? '停用该站点' : '启用该站点'" @change="dsStore.toggleDataSource(d)" />
              <span class="slider"></span>
            </label>
            <span v-else class="tag pill-ds" :class="d.enabled ? 'on' : 'off'">{{ d.enabled ? '已启用' : '已停用' }}</span>
          </div>
          <div v-if="d.tags && d.tags.length" class="sc-tags sc-tags-sub">
            <span v-for="t in d.tags" :key="t" class="tag ds-tag">{{ t }}</span>
          </div>
          <div class="sc-props">
            <div class="sc-prop">
              <div class="sc-prop-lbl">入口链接</div>
              <div class="sc-prop-val mono-num">{{ d.url_count }} 个</div>
            </div>
            <div class="sc-prop">
              <div class="sc-prop-lbl">关联采集源</div>
              <div class="sc-prop-val mono-num">{{ d.linked_source_count }} 个</div>
            </div>
          </div>
          <div class="sc-footer">
            <div class="sc-metric">
              <div class="sc-metric-lbl">最近抓取</div>
              <div class="sc-lastrow">
                <span class="sc-run-tag" :class="runState(d).k" :title="lastRunTip(d)">{{ runState(d).label }}</span>
                <span v-if="runState(d).when" class="sc-last-time">{{ runState(d).when }}</span>
              </div>
            </div>
            <div class="sc-metric sc-metric-right">
              <div class="sc-metric-lbl">最近更新</div>
              <div class="sc-last-time">{{ fmt(d.updated_at) }}</div>
            </div>
          </div>
        </div>
      </div>

      <!-- 空态 -->
      <div v-else class="empty-state ds-empty">
        <template v-if="dsStore.dataSources.length">
          <div class="icon" v-html="app.icons.filter"></div>
          <h3>没有匹配的站点</h3>
          <p>调整上方筛选或搜索关键词试试。</p>
        </template>
        <template v-else>
          <div class="icon" v-html="app.icons.database"></div>
          <h3>还没有站点台账</h3>
          <p class="start-example">这样开始：</p>
          <ol class="start-steps">
            <li>点击工具栏「新建站点」，填名称与主域名（如 <code>example.gov.cn</code>）</li>
            <li>保存后「入口链接」页可批量导入候选 URL</li>
            <li>新建采集源时选择「归属站点」即自动约束种子域名</li>
          </ol>
        </template>
      </div>
    </div>

    <!-- 表格视图 -->
    <div v-show="view === 'table'">
      <div class="card">
        <div class="table-wrap">
          <table class="src-table">
            <thead>
              <tr>
                <th style="width:34px"><input type="checkbox" :checked="allChecked" @change="toggleAll" /></th>
                <th>站点</th>
                <th>主域名</th>
                <th>业务分类</th>
                <th>标签</th>
                <th>入口链接</th>
                <th>关联采集源</th>
                <th>启用</th>
                <th>最近抓取</th>
                <th>创建时间</th>
                <th style="width:140px">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="d in paged" :key="d.id" class="row-click" @click="ui.openDsDetail(d.id)">
                <td @click.stop><input type="checkbox" :value="d.id" v-model="sel" /></td>
                <td>
                  <div class="src-name">
                    <span class="nm ds-name" :title="d.name">{{ d.name }}</span>
                  </div>
                </td>
                <td class="muted dom" :title="d.domain">{{ d.domain }}</td>
                <td><span class="tag">{{ d.category || '其他' }}</span></td>
                <td>
                  <div v-if="d.tags && d.tags.length" class="ds-tags">
                    <span v-for="t in d.tags" :key="t" class="tag ds-tag">{{ t }}</span>
                  </div>
                  <span v-else class="muted">—</span>
                </td>
                <td class="mono-num">
                  <a class="ds-count-link" :title="'查看入口链接'" @click.stop="ui.openDsDetail(d.id, 'urls')">{{ d.url_count }}</a>
                </td>
                <td class="mono-num">
                  <a class="ds-count-link" :title="'查看关联采集源'" @click.stop="ui.openDsDetail(d.id, 'sources')">{{ d.linked_source_count }}</a>
                </td>
                <td @click.stop>
                  <label v-if="dsStore.canWrite" class="toggle mini" :title="d.enabled ? '停用该站点' : '启用该站点'">
                    <input type="checkbox" :checked="d.enabled" :aria-label="d.enabled ? '停用该站点' : '启用该站点'" @change="dsStore.toggleDataSource(d)" />
                    <span class="slider"></span>
                  </label>
                  <span v-else class="tag pill-ds" :class="d.enabled ? 'on' : 'off'">{{ d.enabled ? '已启用' : '已停用' }}</span>
                </td>
                <td class="muted run-cell" :class="runTone(d)" :title="lastRunTip(d)">{{ lastRunText(d) }}</td>
                <td class="muted">{{ fmt(d.created_at) }}</td>
                <td @click.stop>
                  <div class="btn-group">
                    <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" title="编辑" aria-label="编辑" @click="ui.open('datasource', { editing: d })"><span v-html="app.icons.edit"></span></button>
                    <button class="btn btn-ghost btn-sm" title="入口链接" aria-label="入口链接" @click="ui.openDsDetail(d.id, 'urls')"><span v-html="app.icons.link"></span></button>
                    <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm hover-red" :class="{ 'arm-on': armed === d.id }" :title="armed === d.id ? '再次点击确认删除' : '删除'" aria-label="删除" @click="remove(d)"><span v-if="armed === d.id" class="arm-txt">确认删除</span><span v-else v-html="app.icons.trash"></span></button>
                  </div>
                </td>
              </tr>
              <tr v-if="!filtered.length">
                <td colspan="11" class="empty-state empty-cell">
                  <template v-if="dsStore.dataSources.length">
                    <div class="icon" v-html="app.icons.filter"></div>
                    <h3>没有匹配的站点</h3>
                    <p>调整上方筛选或搜索关键词试试。</p>
                  </template>
                  <template v-else>
                    <div class="icon" v-html="app.icons.database"></div>
                    <h3>还没有站点台账</h3>
                    <p class="start-example">这样开始：</p>
                    <ol class="start-steps">
                      <li>点击工具栏「新建站点」，填名称与主域名（如 <code>example.gov.cn</code>）</li>
                      <li>保存后「入口链接」页可批量导入候选 URL</li>
                      <li>新建采集源时选择「归属站点」即自动约束种子域名</li>
                    </ol>
                  </template>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- 客户端分页（双视图共用） -->
    <div v-if="filtered.length > pageSize" class="page-nav">
      <span class="hint">第 {{ page }} / {{ totalPages }} 页 · 共 {{ filtered.length }} 条</span>
      <div class="btn-group">
        <button class="btn btn-ghost btn-sm" :disabled="page <= 1" @click="page--">上一页</button>
        <button class="btn btn-ghost btn-sm" :disabled="page >= totalPages" @click="page++">下一页</button>
      </div>
    </div>

    <!-- 底部批量操作栏（保留真实批量启停/删除 + 防双击） -->
    <div v-if="sel.length" class="batch-bar" :class="{ disabled: dsStore.loading }">
      <span class="hint">已选 <strong class="mono-num">{{ sel.length }}</strong> 个站点</span>
      <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="batchToggle(true)"><span v-if="batchBusy" class="spinner"></span>批量启用</button>
      <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="batchToggle(false)"><span v-if="batchBusy" class="spinner"></span>批量停用</button>
      <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" :disabled="exportBusy" @click="exportSelected"><span v-if="exportBusy" class="spinner"></span>导出所选</button>
      <button v-if="dsStore.canWrite" class="btn btn-danger btn-sm" :class="{ 'arm-on': armed === 'batch' }" :disabled="batchBusy" @click="batchRemove"><span v-if="batchBusy" class="spinner"></span><span v-if="armed === 'batch'" class="arm-txt">确认删除</span><template v-else>批量删除</template></button>
      <button class="btn btn-ghost btn-sm" @click="sel = []">取消选择</button>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useDataSourceStore, CATEGORIES } from '../stores/dataSources.js'
import { useSourceStore } from '../stores/sources.js'
import { useUiStore } from '../stores/ui.js'
import { useConfirmStore } from '../stores/confirm.js'
import { useArmConfirm } from '../utils/arm.js'
import { categoryTone } from '../utils/tone.js'

defineEmits(['new', 'import'])
const app = useAppStore()
const dsStore = useDataSourceStore()
const srcStore = useSourceStore()
const ui = useUiStore()
const confirm = useConfirmStore()
/* 两击删除（v0.38.3）：首击武装红钮「确认删除」，二击才删；无弹窗/toast */
const { armed, press } = useArmConfirm()

const q = ref('')
const cat = ref('')
const st = ref('')
const view = ref('card')
const sel = ref([])
const page = ref(1)
const pageSize = 10
const exportBusy = ref(false)  // 批量导出 in-flight 防双击

/* ── 资产指标（纯前端真实数据） ── */
const metrics = computed(() => {
  const arr = dsStore.dataSources
  const enabled = arr.filter(d => d.enabled).length
  const urls = arr.reduce((s, d) => s + (Number(d.url_count) || 0), 0)
  return { total: arr.length, enabled, disabled: arr.length - enabled, urls }
})
function pct(n) {
  return metrics.value.total ? Math.round(n / metrics.value.total * 100) + '%' : '—'
}

/* ── 筛选 / 分页 ── */
const filtered = computed(() => {
  let arr = dsStore.dataSources
  if (cat.value) arr = arr.filter(d => d.category === cat.value)
  if (st.value !== '') arr = arr.filter(d => (st.value === '1') === !!d.enabled)
  if (q.value) {
    const t = q.value.toLowerCase()
    arr = arr.filter(d =>
      (d.name || '').toLowerCase().includes(t)
      || (d.domain || '').toLowerCase().includes(t)
      || (d.tags || []).some(x => String(x).toLowerCase().includes(t)))
  }
  return arr
})
const totalPages = computed(() => Math.max(1, Math.ceil(filtered.value.length / pageSize)))
const paged = computed(() => filtered.value.slice((page.value - 1) * pageSize, page.value * pageSize))

watch([q, cat, st], () => { page.value = 1 })
watch(() => dsStore.dataSources.length, () => { if (page.value > totalPages.value) page.value = totalPages.value })

const allChecked = computed(() => filtered.value.length > 0 && sel.value.length === filtered.value.length)
function toggleAll(e) {
  sel.value = e.target.checked ? filtered.value.map(d => d.id) : []
}
function toggleSel(d) {
  const i = sel.value.indexOf(d.id)
  if (i >= 0) sel.value.splice(i, 1)
  else sel.value.push(d.id)
}

function fmt(s) { return s ? String(s).slice(0, 19).replace('T', ' ') : '—' }

/* 批量导出（后端生成整表 CSV，admin+；失败 toast 已由 store 承接，此处只复位 busy） */
async function doExport() {
  exportBusy.value = true
  try { await dsStore.exportSites('csv') } catch { /* 已在 store 内 toast */ }
  finally { exportBusy.value = false }
}

/* 导出所选站点（勾选 → 底部批量栏，复用整表导出端点 + ids 子集；admin+） */
async function exportSelected() {
  if (!sel.value.length) return
  exportBusy.value = true
  try { await dsStore.exportSites('csv', sel.value) } catch { /* 已在 store 内 toast */ }
  finally { exportBusy.value = false }
}

/* ── 最近抓取：站点 → 关联采集源 → 全局 runs 缓存 join（真实 best-effort，无新接口） ── */
const sourcesCache = ref({})   // dsId → linked sources 数组
const enrichState = ref({})    // dsId → true 加载中 | false 已结束
const RUN_LABEL = { success: '成功', error: '失败', running: '运行中', cancelled: '已取消', paused: '已暂停', partial: '部分采集', empty: '未采集到' }

function enrichCurrent() {
  for (const d of paged.value) {
    if (!(d.linked_source_count > 0)) { enrichState.value = { ...enrichState.value, [d.id]: false }; continue }
    if (enrichState.value[d.id] != null) continue
    enrichState.value = { ...enrichState.value, [d.id]: true }
    dsStore.loadLinkedSources(d.id)
      .then(list => { sourcesCache.value[d.id] = list || [] })
      .catch(() => { sourcesCache.value[d.id] = [] })
      .finally(() => { enrichState.value = { ...enrichState.value, [d.id]: false } })
  }
}
watch(
  () => paged.value.map(d => d.id).join(','),
  () => { enrichCurrent() },
  { immediate: true }
)

/* 站点最近一次运行 = 其关联采集源 runs 中 finished_at 最大者 */
function lastRun(d) {
  if (!(d.linked_source_count > 0)) return null
  const list = sourcesCache.value[d.id]
  if (!list) return null
  let best = null
  for (const s of list) {
    for (const r of srcStore.runs) {
      if (r.source_id !== s.id) continue
      if (!best || (r.finished_at || '') > (best.finished_at || '')) best = r
    }
  }
  return best
}
function lastRunText(d) {
  const state = enrichState.value[d.id]
  const r = lastRun(d)
  if (state === true) return '加载中…'
  if (!r) return '暂无抓取'
  return `${RUN_LABEL[r.status] || '未知'} · ${fmt(r.finished_at || r.started_at)}`
}
function lastRunTip(d) {
  const r = lastRun(d)
  return r ? `trigger=${r.trigger} 抓取 ${r.fetched} 产出 ${r.produced}` : '关联采集源暂无运行记录'
}
function runTone(d) {
  const r = lastRun(d)
  if (!r) return ''
  return 'run-' + (r.status || '')
}
/* 分类色板 tone：走共享 utils/tone.js（站点/采集源两页同源，未知/空分类回落 other） */
function catTone(d) { return categoryTone(d.category) }

/* 卡片「最近抓取」状态标签：绿=正常 / 紫=运行中 / 橙=异常 / 灰=未抓取·已终止
   （仅小标签着色；卡面统一磨砂白 + data-tone 分类轻点缀：顶部渐变带与分类 chip） */
function runState(d) {
  const st = enrichState.value[d.id]
  if (st === true) return { k: 'busy', label: '检测中…', when: '' }
  const r = lastRun(d)
  if (!r) return { k: 'none', label: '未抓取', when: '' }
  // partial/empty 必须显式列出：漏掉会走 `|| ['none','—']` 静默显示成「—」，看不出抓了什么
  const M = { success: ['ok', '正常'], running: ['running', '运行中'], error: ['err', '异常'], cancelled: ['cancelled', '已终止'], paused: ['paused', '已暂停'], partial: ['partial', '部分采集'], empty: ['empty', '未采集到'] }
  const pair = M[r.status] || ['none', '—']
  return { k: pair[0], label: pair[1], when: fmt(r.finished_at || r.started_at) }
}

async function remove(d) {
  if (!press(d.id)) return  // 两击删除：首击武装，二击才真删（无弹窗/toast）
  await dsStore.removeDataSource(d.id)
}

/* A5 防双击：批量启停 / 删除共用 in-flight guard（批量循环多个请求，双击即双跑） */
const batchBusy = ref(false)

async function batchToggle(on) {
  const targets = sel.value.slice()
  if (!(await confirm.ask({ title: on ? '批量启用' : '批量停用', message: `${on ? '启用' : '停用'}已选 ${targets.length} 个站点？`, confirmText: on ? '启用' : '停用' }))) return
  batchBusy.value = true
  try {
    for (const id of targets) {
      const d = dsStore.dataSources.find(x => x.id === id)
      if (d && d.enabled !== on) await dsStore.toggleDataSource(d)
    }
  } finally {
    sel.value = []
    batchBusy.value = false
  }
}
async function batchRemove() {
  if (!press('batch')) return  // 两击删除：首击武装「确认删除」，二击执行（无弹窗/toast）
  const targets = sel.value.slice()
  batchBusy.value = true
  try {
    for (const id of targets) await dsStore.removeDataSource(id)
  } finally {
    sel.value = []
    batchBusy.value = false
  }
}
</script>
