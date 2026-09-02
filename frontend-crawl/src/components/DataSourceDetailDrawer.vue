<template>
  <div class="drawer-mask" v-escape="close" @click.self="close">
    <aside class="drawer ds-drawer right" role="dialog" aria-modal="true" :aria-label="ds ? ds.name : '站点详情'">
      <div class="drawer-head">
        <div class="drawer-head-l">
          <b>{{ ds ? ds.name : '站点' }}</b>
          <span v-if="ds" class="tag pill-ds" :class="ds.enabled ? 'on' : 'off'">{{ ds.enabled ? '已启用' : '已停用' }}</span>
        </div>
        <button class="btn btn-ghost btn-icon" @click="close" title="关闭" aria-label="关闭"><span v-html="app.icons.close"></span></button>
      </div>

      <div style="padding:10px 18px 0">
        <div class="tabs">
          <button class="tab" :class="{ active: tab === 'info' }" @click="tab = 'info'">基础信息</button>
          <button class="tab" :class="{ active: tab === 'urls' }" @click="tab = 'urls'">
            入口链接 <span class="count">{{ ds ? ds.url_count : urls.length }}</span>
          </button>
          <button class="tab" :class="{ active: tab === 'sources' }" @click="tab = 'sources'">
            关联采集源 <span class="count">{{ ds ? ds.linked_source_count : linked.length }}</span>
          </button>
        </div>
      </div>

      <div class="drawer-body">
        <!-- ── Tab1 基础信息 ── -->
        <template v-if="tab === 'info'">
          <div v-if="!ds">
            <!-- G2.5 加载失败 → 错误态 + 重试（不再死挂「加载中…」） -->
            <div v-if="loadError" class="empty-state" style="padding:30px 0">
              <div class="icon" v-html="app.icons.alert"></div>
              <h3>台账加载失败</h3>
              <p>{{ loadError }}</p>
              <button class="btn btn-ghost btn-sm" @click="load"><span v-html="app.icons.refresh"></span> 重试</button>
            </div>
            <div v-else class="empty-state" style="padding:30px 0">加载中…</div>
          </div>
          <template v-else>
            <div class="drawer-sec">台账</div>
            <div class="kv"><span class="kv-k">名称</span><span class="kv-v"><b>{{ ds.name }}</b></span></div>
            <div class="kv"><span class="kv-k">主域名</span><span class="kv-v mono">{{ ds.domain }}</span></div>
            <div class="kv"><span class="kv-k">业务分类</span><span class="kv-v">{{ ds.category || '其他' }}</span></div>
            <div class="kv"><span class="kv-k">标签</span>
              <span class="kv-v">
                <span v-if="ds.tags && ds.tags.length" class="ds-tags">
                  <span v-for="t in ds.tags" :key="t" class="tag ds-tag">{{ t }}</span>
                </span>
                <span v-else>—</span>
              </span>
            </div>
            <div class="kv"><span class="kv-k">启用状态</span><span class="kv-v">{{ ds.enabled ? '已启用' : '已停用' }}</span></div>
            <div class="drawer-sec">备注</div>
            <div class="kv"><span class="kv-k">简介</span><span class="kv-v">{{ ds.description || '—' }}</span></div>
            <div class="kv"><span class="kv-k">站点备注</span><span class="kv-v">{{ ds.site_remark || '—' }}</span></div>
            <div class="drawer-sec">审计</div>
            <div class="kv"><span class="kv-k">创建人</span><span class="kv-v">{{ ds.created_by || '—' }}</span></div>
            <div class="kv"><span class="kv-k">创建时间</span><span class="kv-v">{{ fmt(ds.created_at) }}</span></div>
            <div class="kv"><span class="kv-k">最近更新</span><span class="kv-v">{{ fmt(ds.updated_at) }}</span></div>
          </template>
        </template>

        <!-- ── Tab2 入口链接 ── -->
        <template v-else-if="tab === 'urls'">
          <div class="drawer-ops">
            <span class="hint">共 {{ urls.length }} 条入口链接</span>
            <div class="spacer"></div>
            <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" title="批量导入" @click="openImport">
              <span v-html="app.icons.plus"></span> 批量导入
            </button>
            <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" title="添加链接" @click="openAddUrl">
              <span v-html="app.icons.plus"></span> 添加
            </button>
          </div>
          <div v-if="!urls.length" class="empty-state" style="padding:26px 0">
            <div class="icon" v-html="app.icons.link"></div>
            <h3>暂无入口链接</h3>
            <p>点「添加」或「批量导入」；入口链接可作为采集源种子的候选。</p>
          </div>
          <div v-else class="ds-url-list">
            <div v-for="u in urls" :key="u.id" class="ds-url-item">
              <div class="ds-url-head">
                <label class="toggle mini" :class="{ disabled: !dsStore.canWrite }" :title="dsStore.canWrite ? (u.enabled ? '停用' : '启用') : ''">
                  <input type="checkbox" :checked="u.enabled" :disabled="!dsStore.canWrite" @change="dsStore.toggleUrl(ds.id, u)" />
                  <span class="slider"></span>
                </label>
                <span class="mono u-url" :title="u.url">{{ u.url }}</span>
                <span class="tag u-type">{{ URL_TYPE_LABEL[u.url_type] || u.url_type }}</span>
              </div>
              <div class="ds-url-sub">
                <span class="muted" v-if="u.url_desc">{{ u.url_desc }}</span>
                <span class="muted" v-else>—</span>
                <div class="spacer"></div>
                <button v-if="dsStore.canWrite" class="icon-btn" title="编辑" aria-label="编辑" @click="editUrl(u)"><span v-html="app.icons.edit"></span></button>
                <button v-if="dsStore.canWrite" class="icon-btn hover-red" title="删除" aria-label="删除" :disabled="busyUrlDel.has(u.id)" @click="removeUrl(u)"><span v-if="busyUrlDel.has(u.id)" class="spinner"></span><span v-else v-html="app.icons.trash"></span></button>
              </div>
              <!-- v0.35 模板血缘 + 备注行（独立于描述，避免挤占操作位；两者皆无则不占行） -->
              <div v-if="urlTplInfo(u) || (u.remark || '').trim()" class="ds-url-sub" style="margin-top:2px">
                <span v-if="urlTplInfo(u)" class="tag" :style="tplBadgeStyle(urlTplInfo(u).builtin)" :title="'关联模板：' + urlTplInfo(u).name">{{ urlTplInfo(u).builtin ? '内置' : '模板' }}·{{ urlTplInfo(u).name }}</span>
                <span v-if="(u.remark || '').trim()" class="muted" style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" :title="u.remark">{{ u.remark }}</span>
              </div>
            </div>
          </div>
        </template>

        <!-- ── Tab3 关联采集源 ── -->
        <template v-else>
          <div class="drawer-ops"><span class="hint">共 {{ linked.length }} 个采集源归属该站点</span></div>
          <!-- G2.5 关联源加载失败 → 错误态 + 重试（不显示「暂无关联」假空态） -->
          <div v-if="linkedError" class="empty-state" style="padding:26px 0">
            <div class="icon" v-html="app.icons.alert"></div>
            <h3>关联采集源加载失败</h3>
            <p>{{ linkedError }}</p>
            <button class="btn btn-ghost btn-sm" @click="load"><span v-html="app.icons.refresh"></span> 重试</button>
          </div>
          <div v-else-if="!linked.length" class="empty-state" style="padding:26px 0">
            <div class="icon" v-html="app.icons.database"></div>
            <h3>暂无关联采集源</h3>
            <p>新建/编辑采集源时选择「归属站点」即可建立关联。</p>
          </div>
          <div v-else class="ds-src-list">
            <div v-for="s in linked" :key="s.id" class="ds-src-item">
              <div class="ds-src-head">
                <b class="nm" :title="s.name">{{ s.name }}</b>
                <span class="tag status-pill" :style="statusPill(s.status)">{{ STATUS_LABEL[s.status] }}</span>
              </div>
              <div class="ds-src-sub">
                <span class="muted">{{ TYPE_LABEL[s.type] || s.type }}</span>
                <span class="muted">{{ s.enabled ? '已启用' : '已停用' }}</span>
                <span class="muted" :title="lastRunTip(s)">最近抓取 {{ lastRunTime(s) }}</span>
                <div class="spacer"></div>
                <button class="btn btn-ghost btn-sm" title="编辑采集源" @click="editSource(s)"><span v-html="app.icons.edit"></span> 编辑</button>
              </div>
            </div>
          </div>
        </template>
      </div>

      <div class="drawer-foot">
        <span class="muted" style="font-size:11.5px" v-if="ds">创建于 {{ fmt(ds.created_at) }}</span>
        <div class="drawer-foot-ops">
          <button v-if="dsStore.canWrite" class="btn btn-primary btn-sm" @click="editDs"><span v-html="app.icons.edit"></span> 编辑台账</button>
        </div>
      </div>
    </aside>

    <!-- 嵌套：添加 / 编辑入口链接（v-escape 须传函数：指令值在渲染期即求值，写成赋值会刚打开就自关） -->
    <div v-if="urlModal" class="modal-overlay" v-escape="closeUrlModal" @click.self="closeUrlModal" style="z-index:95">
      <div class="modal-box" style="width:min(480px,92vw)" role="dialog" aria-modal="true" :aria-label="urlModal.id ? '编辑入口链接' : '添加入口链接'">
        <div class="modal-header">
          <span class="modal-title">{{ urlModal.id ? '编辑入口链接' : '添加入口链接' }}</span>
          <div class="spacer"></div>
          <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="urlModal = false"><span v-html="app.icons.close"></span></button>
        </div>
        <div class="modal-body">
          <div class="form-grid">
            <div class="form-group full">
              <label class="form-label"><span>URL <span class="req">*</span></span></label>
              <input class="form-input mono" v-model="urlForm.url" placeholder="https://…" />
            </div>
            <div class="form-group">
              <label class="form-label"><span>链接描述</span></label>
              <input class="form-input" v-model="urlForm.url_desc" placeholder="如：新闻列表页" />
            </div>
            <div class="form-group">
              <label class="form-label"><span>链接类型</span></label>
              <select class="form-select" v-model="urlForm.url_type">
                <option v-for="(l, k) in URL_TYPE_LABEL" :key="k" :value="k">{{ l }}</option>
              </select>
            </div>
            <div class="form-group">
              <label class="form-label"><span>关联模板</span>
                <span class="form-hint" style="font-weight:400;display:inline">血缘标记，随建源下落</span>
              </label>
              <select class="form-select" v-model="urlForm.template_id">
                <option value="">不关联</option>
                <option v-for="t in srcStore.templates" :key="t.id" :value="t.id">{{ t.builtin ? '内置·' : '自定义·' }}{{ t.name }}</option>
              </select>
            </div>
            <div class="form-group">
              <label class="form-label"><span>备注</span></label>
              <input class="form-input" v-model="urlForm.remark" maxlength="200" placeholder="如：改版后该栏目路径变化" />
            </div>
            <div class="form-group full">
              <label class="chk-row"><input type="checkbox" v-model="urlForm.enabled" /> 启用</label>
            </div>
          </div>
        </div>
        <div class="modal-footer">
          <button class="btn" :disabled="urlBusy" @click="urlModal = false">取消</button>
          <button class="btn btn-primary" :disabled="urlBusy" @click="saveUrl">
            <span v-if="urlBusy" class="spinner"></span>保存
          </button>
        </div>
      </div>
    </div>

    <!-- 嵌套：批量导入入口链接（v-escape 须传函数，同上方注释） -->
    <div v-if="importOpen" class="modal-overlay" v-escape="closeImportOverlay" @click.self="closeImportOverlay" style="z-index:95">
      <div class="modal-box" style="width:min(560px,92vw)" role="dialog" aria-modal="true" aria-label="批量导入入口链接">
        <div class="modal-header">
          <span class="modal-title">批量导入入口链接</span>
          <span class="muted" style="font-size:12px;margin-left:6px">每行「URL[, 描述]」· 空行 / # 跳过</span>
          <div class="spacer"></div>
          <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="importOpen = false"><span v-html="app.icons.close"></span></button>
        </div>
        <div class="modal-body">
          <textarea class="form-textarea" rows="8" v-model="importText" placeholder="https://example.gov.cn/news/
https://example.gov.cn/list/1, 列表第1页"></textarea>
          <div v-if="importResult" class="import-result">
            <div class="kv"><span class="kv-k">新增</span><span class="kv-v mono-num">{{ importResult.added }}</span></div>
            <div class="kv"><span class="kv-k">跳过</span><span class="kv-v mono-num">{{ importResult.skipped }}</span></div>
            <div class="kv"><span class="kv-k">失败</span><span class="kv-v mono-num">{{ importResult.errors.length }}</span></div>
            <ul v-if="importResult.errors.length" class="import-errors">
              <li v-for="e in importResult.errors" :key="e.line">第 {{ e.line }} 行：{{ e.reason }}</li>
            </ul>
          </div>
        </div>
        <div class="modal-footer">
          <button class="btn" @click="importOpen = false">取消</button>
          <button class="btn btn-primary" :disabled="importBusy" @click="runImport">
            <span v-if="importBusy" class="spinner"></span>
            导入
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, STATUS_LABEL, TYPE_LABEL } from '../stores/sources.js'
import { useDataSourceStore, URL_TYPE_LABEL } from '../stores/dataSources.js'
import { useUiStore } from '../stores/ui.js'
import { useConfirmStore } from '../stores/confirm.js'
import { statusPill } from '../utils/style.js'

const props = defineProps({ id: { type: String, default: '' }, initialTab: { type: String, default: 'info' } })
const emit = defineEmits(['close'])
const app = useAppStore()
const dsStore = useDataSourceStore()
const srcStore = useSourceStore()
const ui = useUiStore()
const confirm = useConfirmStore()

const tab = ref('info')
const dsDetail = ref(null)   // 跨视图打开时按 id 拉的副本（不污染 dsStore.dataSources）
const linked = ref([])
const urlModal = ref(false)
const urlForm = ref({ url: '', url_desc: '', url_type: 'list', enabled: true, template_id: '', remark: '' })
const importOpen = ref(false)
const importText = ref('')
const importResult = ref(null)
const importBusy = ref(false)
const urlBusy = ref(false)          // A5 入口链接保存 busy
const busyUrlDel = reactive(new Set())  // A5 入口链接删除 busy（按行）
const loadError = ref('')           // G2.5 台账加载失败信息（空=正常）
const linkedError = ref('')         // G2.5 关联源加载失败信息

const ds = computed(() => dsStore.dataSources.find(d => d.id === props.id) || dsDetail.value || null)
const urls = computed(() => (ds.value && ds.value.urls) || [])

watch(() => props.initialTab, v => { if (v) tab.value = v }, { immediate: true })

async function load() {
  loadError.value = ''
  linkedError.value = ''
  if (!srcStore.templates.length) srcStore.loadTemplates()  // v0.35 血缘下拉/徽标数据兜底（静默）
  if (!ds.value) {  // 跨视图打开：列表可能无此 DS → 按 id 拉；失败进错误态（不假「加载中」）
    try { dsDetail.value = await dsStore.loadDataSource(props.id) }
    catch (e) { dsDetail.value = null; loadError.value = e.message || '站点加载失败' }
  }
  if (tab.value === 'sources') {
    try { linked.value = await dsStore.loadLinkedSources(props.id) }
    catch (e) { linked.value = []; linkedError.value = e.message || '关联采集源加载失败' }
  }
}
watch(tab, load)
onMounted(load)

function close() { emit('close') }
function fmt(s) { return s ? String(s).slice(0, 19).replace('T', ' ') : '—' }

/* ── 入口链接 ── */
/* v0.35 模板血缘展示（行徽标 + 下拉均读 srcStore 目录）；builtin 字段由后端合并目录统一打标 */
function urlTplInfo(u) { return (u && u.template_id) ? srcStore.templateInfo(u.template_id) : null }
function tplBadgeStyle(builtin) {
  return builtin
    ? { background: 'var(--c-accent-soft)', color: 'var(--c-accent)', borderColor: 'transparent' }
    : { background: 'var(--c-success-light)', color: 'var(--c-success)', borderColor: 'transparent' }
}

function closeUrlModal() { urlModal.value = false }      // 供嵌套弹窗 v-escape/@click.self（指令值不能传赋值式）
function closeImportOverlay() { importOpen.value = false }  // 同上：v-escape 值在渲染期即求值，传函数才安全
function openAddUrl() {
  urlForm.value = { url: '', url_desc: '', url_type: 'list', enabled: true, template_id: '', remark: '' }
  urlModal.value = {}
}
function editUrl(u) {
  urlForm.value = { url: u.url || '', url_desc: u.url_desc || '', url_type: u.url_type || 'list', enabled: !!u.enabled,
                     template_id: (u.template_id || '').trim(), remark: (u.remark || '').trim() }
  urlModal.value = { id: u.id }
}
async function saveUrl() {
  const u = urlForm.value.url.trim()
  if (!u) { app.t('URL 不能为空', 'error'); return }
  if (!/^https?:\/\//i.test(u)) { app.t('入口链接必须为 http(s)', 'error'); return }
  urlBusy.value = true
  try {
    await dsStore.saveUrl(props.id, { ...urlForm.value }, urlModal.value.id || '')
    urlModal.value = false
  } catch (e) { app.t(e.message, 'error') }
  finally { urlBusy.value = false }
}
async function removeUrl(u) {
  if (!(await confirm.ask({ title: '删除入口链接', message: `${u.url}\n（已被采集源引用时后端将拒绝）`, danger: true, confirmText: '删除' }))) return
  busyUrlDel.add(u.id)
  try {
    await dsStore.removeUrl(props.id, u)
  } catch (e) { app.t(e.message, 'error') }
  finally { busyUrlDel.delete(u.id) }
}
function openImport() {
  importText.value = ''
  importResult.value = null
  importOpen.value = true
}
async function runImport() {
  if (!importText.value.trim()) { app.t('请先填写导入内容', 'error'); return }
  importBusy.value = true
  try {
    importResult.value = await dsStore.batchImportUrls(props.id, { text: importText.value, url_type: 'list', enabled: true })
  } catch (e) { app.t(e.message, 'error') }
  finally { importBusy.value = false }
}

/* ── 关联采集源：最近抓取时间取 crawl_runs 最新一条 ── */
const runBySource = computed(() => {
  const m = {}
  for (const r of srcStore.runs) if (!m[r.source_id]) m[r.source_id] = r
  return m
})
function lastRun(s) { return runBySource.value[s.id] || null }
function lastRunTime(s) { const r = lastRun(s); return r ? fmt(r.finished_at) : '—' }
function lastRunTip(s) {
  const r = lastRun(s)
  return r ? `trigger=${r.trigger} 抓取 ${r.fetched} 产出 ${r.produced}` : '暂无抓取记录'
}
function editSource(s) {
  // 用 store.sources 的活对象编辑（编辑后回到采集源表单，抽屉关闭）
  const live = srcStore.sources.find(x => x.id === s.id) || s
  ui.open('form', { editing: live })
}
function editDs() {
  emit('close')
  ui.open('datasource', { editing: ds.value })
}
</script>
