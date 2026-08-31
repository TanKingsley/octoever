<template>
  <div>
    <section class="sec">
      <div class="sec-head">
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
        <button class="btn btn-ghost btn-sm" :disabled="dsStore.loading" @click="dsStore.loadDataSources()">
          <span v-if="dsStore.loading" class="spinner"></span>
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
                <th>站点</th>
                <th>主域名</th>
                <th>业务分类</th>
                <th>标签</th>
                <th>入口链接</th>
                <th>关联采集源</th>
                <th>状态</th>
                <th>创建人</th>
                <th>创建时间</th>
                <th>最近更新</th>
                <th style="width:200px">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="d in paged" :key="d.id">
                <td @click.stop><input type="checkbox" :value="d.id" v-model="sel" /></td>
                <td>
                  <div class="src-name">
                    <span class="nm ds-name" :title="d.name" @click="ui.openDsDetail(d.id)">{{ d.name }}</span>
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
                <td>
                  <span class="tag pill-ds" :class="d.enabled ? 'on' : 'off'">{{ d.enabled ? '已启用' : '已停用' }}</span>
                </td>
                <td class="muted">{{ d.created_by || '—' }}</td>
                <td class="muted">{{ fmt(d.created_at) }}</td>
                <td class="muted">{{ fmt(d.updated_at) }}</td>
                <td @click.stop>
                  <div class="btn-group">
                    <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" title="编辑" aria-label="编辑" @click="$emit('edit', d)"><span v-html="app.icons.edit"></span></button>
                    <button class="btn btn-ghost btn-sm" title="入口链接" aria-label="入口链接" @click="ui.openDsDetail(d.id, 'urls')"><span v-html="app.icons.link"></span></button>
                    <button class="btn btn-ghost btn-sm" title="关联采集源" aria-label="关联采集源" @click="ui.openDsDetail(d.id, 'sources')"><span v-html="app.icons.database"></span></button>
                    <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm hover-red" title="删除" aria-label="删除" @click="remove(d)"><span v-html="app.icons.trash"></span></button>
                  </div>
                </td>
              </tr>
              <tr v-if="!filtered.length">
                <td colspan="12" class="empty-state empty-cell">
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
                      <li>点击右上角「新建站点」，填名称与主域名（如 <code>example.gov.cn</code>）</li>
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

      <!-- 客户端分页 -->
      <div v-if="filtered.length > pageSize" class="page-nav">
        <span class="hint">第 {{ page }} / {{ totalPages }} 页 · 共 {{ filtered.length }} 条</span>
        <div class="btn-group">
          <button class="btn btn-ghost btn-sm" :disabled="page <= 1" @click="page--">上一页</button>
          <button class="btn btn-ghost btn-sm" :disabled="page >= totalPages" @click="page++">下一页</button>
        </div>
      </div>
    </section>

    <div v-if="sel.length" class="batch-bar" :class="{ disabled: dsStore.loading }">
      <span class="hint">已选 {{ sel.length }} 项</span>
      <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="batchToggle(true)"><span v-if="batchBusy" class="spinner"></span>批量启用</button>
      <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="batchToggle(false)"><span v-if="batchBusy" class="spinner"></span>批量停用</button>
      <button v-if="dsStore.canWrite" class="btn btn-danger btn-sm" :disabled="batchBusy" @click="batchRemove"><span v-if="batchBusy" class="spinner"></span>批量删除</button>
      <button class="btn btn-ghost btn-sm" @click="sel = []">取消</button>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useDataSourceStore, CATEGORIES } from '../stores/dataSources.js'
import { useUiStore } from '../stores/ui.js'
import { useConfirmStore } from '../stores/confirm.js'

defineEmits(['new', 'import', 'edit'])
const app = useAppStore()
const dsStore = useDataSourceStore()
const ui = useUiStore()
const confirm = useConfirmStore()

const q = ref('')
const cat = ref('')
const st = ref('')
const sel = ref([])
const page = ref(1)
const pageSize = 10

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

watch([q, cat, st], () => { page.value = 1 })  // 筛选变化归位第一页
watch(() => dsStore.dataSources.length, () => { if (page.value > totalPages.value) page.value = totalPages.value })

const allChecked = computed(() => filtered.value.length > 0 && sel.value.length === filtered.value.length)
function toggleAll(e) {
  sel.value = e.target.checked ? filtered.value.map(d => d.id) : []
}

function fmt(s) { return s ? String(s).slice(0, 19).replace('T', ' ') : '—' }

async function remove(d) {
  if (!(await confirm.ask({ title: '删除站点', message: `确定删除站点「${d.name}」？此操作不可恢复。`, danger: true, confirmText: '删除' }))) return
  await dsStore.removeDataSource(d.id, d.name)
}

/* A5 防双击：批量启停 / 删除共用 in-flight guard（批量循环多个请求，双击即双跑） */
const batchBusy = ref(false)

/* 批量启停：只翻转 enabled !== 目标的行（后端守卫文案浮出时用 toast 承接） */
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
  const targets = sel.value.slice()
  if (!(await confirm.ask({ title: '批量删除站点', message: `确定删除已选 ${targets.length} 个站点？此操作不可恢复。`, danger: true, confirmText: '删除' }))) return
  batchBusy.value = true
  try {
    for (const id of targets) await dsStore.removeDataSource(id)
  } finally {
    sel.value = []
    batchBusy.value = false
  }
}
</script>
