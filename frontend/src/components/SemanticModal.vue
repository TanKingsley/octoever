<template>
  <div class="modal-overlay" :class="{ open }" @click.self="$emit('close')">
    <div class="modal-box" style="max-width:960px;height:85vh">
      <h2>🏷️ 语义层配置 <button class="modal-close" @click="$emit('close')">✕</button></h2>
      <div class="sem-tabs">
        <button :class="{ active: tab === 'terms' }" @click="tab = 'terms'">📝 术语</button>
        <button :class="{ active: tab === 'metrics' }" @click="tab = 'metrics'">📊 指标</button>
        <button :class="{ active: tab === 'relations' }" @click="tab = 'relations'">🔗 表关联</button>
        <button @click="suggestSemantic" style="margin-left:auto;font-size:11px">🤖 AI 建议</button>
        <button @click="autoDiscover">🔍 自动发现 FK</button>
      </div>
      <div v-if="loading" class="empty-state"><span class="spinner" /> 加载中...</div>
      <div v-else class="sem-layout">
        <!-- Folder sidebar -->
        <div v-if="tab !== 'relations'" class="sem-sidebar">
          <div v-for="f in folders" :key="f" class="folder-item" :class="{ active: selectedFolder === f }" @click="selectFolder(f)">
            {{ f || '未分组' }}
            <span class="count">{{ folderCount(f) }}</span>
          </div>
          <button class="btn-ghost-sm" @click="showNewFolder = true" v-if="!showNewFolder">+ 分组</button>
          <div v-if="showNewFolder" class="new-folder-form">
            <input v-model="newFolderName" placeholder="分组名称" @keyup.enter="addFolder" class="input-sm" />
            <button @click="addFolder" class="btn-ghost-sm">确定</button>
          </div>
        </div>
        <!-- Content -->
        <div class="sem-content">
          <div v-if="tab === 'relations'" class="rel-list">
            <div v-for="r in sdata.relations" :key="r.id" class="rel-item">
              <span class="mono">{{ r.from_col }}</span> → <span class="mono">{{ r.to_col }}</span>
              <span class="tag">{{ r.join_type }}</span>
              <span class="desc">{{ r.description }}</span>
              <button @click="editRelation(r)" class="btn-ghost-sm">✏️</button>
              <button @click="deleteRelation(r.id)" class="btn-ghost-sm" style="color:var(--danger)">🗑</button>
            </div>
            <button @click="newItem" class="btn btn-sm btn-primary" style="margin-top:8px">+ 关联</button>
          </div>
          <div v-else>
            <div class="folder-header">
              <strong>{{ selectedFolder || '未分组' }}</strong>
              <button @click="newItem" class="btn btn-sm btn-primary">+ 新增</button>
            </div>
            <input v-model="search" placeholder="搜索..." class="search-input" />
            <div v-for="item in folderItems" :key="item.id" class="sem-item" @click="editItem(item)">
              <span class="item-name">{{ item.name }}</span>
              <span v-if="item.aliases" class="item-aliases">{{ item.aliases }}</span>
              <span class="heat">{{ heat(item.id) }}</span>
              <button @click.stop="deleteItem(item)" class="sem-item-del">🗑</button>
            </div>
          </div>
        </div>
      </div>
      <!-- Edit form -->
      <div v-if="showForm" class="sem-form">
        <h3>{{ editing ? '编辑' : '新建' }}</h3>
        <div v-if="tab === 'terms'" class="grid-2-col">
          <input v-model="form.name" placeholder="名称" class="input-sm" />
          <input v-model="form.aliases" placeholder="别名(逗号分隔)" class="input-sm" />
          <input v-model="form.definition" placeholder="定义" class="input-sm" />
          <input v-model="form.sql_fragment" placeholder="SQL片段" class="input-sm" />
          <input v-model="form.tags" placeholder="标签" class="input-sm" />
          <input v-model="form.category" placeholder="分组" class="input-sm" />
        </div>
        <div v-if="tab === 'metrics'" class="grid-2-col">
          <input v-model="form.name" placeholder="名称" class="input-sm" />
          <input v-model="form.aliases" placeholder="别名" class="input-sm" />
          <input v-model="form.expr" placeholder="SQL表达式" class="input-sm" />
          <input v-model="form.default_table" placeholder="默认表" class="input-sm" />
          <input v-model="form.default_filter" placeholder="默认过滤" class="input-sm" />
          <input v-model="form.format" placeholder="格式(number/percentage)" class="input-sm" />
        </div>
        <div v-if="tab === 'relations'" class="grid-2-col">
          <input v-model="form.from_col" placeholder="来源列" class="input-sm" />
          <input v-model="form.to_col" placeholder="目标列" class="input-sm" />
          <select v-model="form.join_type" class="input-sm">
            <option>LEFT JOIN</option><option>INNER JOIN</option>
          </select>
          <input v-model="form.description" placeholder="说明" class="input-sm" />
        </div>
        <div class="form-actions">
          <button @click="showForm = false; editing = null" class="btn btn-ghost">取消</button>
          <button @click="save" class="btn btn-primary">💾 保存</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'

const props = defineProps({ open: Boolean })
const emit = defineEmits(['close'])

const tab = ref('terms')
const sdata = ref({ terms: [], metrics: [], relations: [], term_folders: [], metric_folders: [] })
const stats = ref({})
const loading = ref(false)
const selectedFolder = ref('')
const search = ref('')
const showForm = ref(false)
const editing = ref(null)
const showNewFolder = ref(false)
const newFolderName = ref('')
const form = ref({ name: '', aliases: '', definition: '', sql_fragment: '', tags: '', category: '', expr: '', default_table: '', default_filter: '', format: '', target: '', from_col: '', to_col: '', join_type: 'LEFT JOIN', description: '' })

const folders = computed(() => {
  const stored = tab.value === 'terms' ? (sdata.value.term_folders || []) : (sdata.value.metric_folders || [])
  const result = [...stored]
  const list = tab.value === 'terms' ? sdata.value.terms : tab.value === 'metrics' ? sdata.value.metrics : []
  list.forEach(x => { if (x.category && !result.includes(x.category)) result.push(x.category) })
  return result
})

const folderItems = computed(() => {
  const cat = selectedFolder.value || ''
  const list = tab.value === 'terms' ? sdata.value.terms : tab.value === 'metrics' ? sdata.value.metrics : []
  if (!cat) return []
  const q = search.value.toLowerCase()
  return list.filter(x => x.category === cat && (!q || x.name.toLowerCase().includes(q) || (x.aliases || '').toLowerCase().includes(q)))
})

function folderCount(f) {
  const list = tab.value === 'terms' ? sdata.value.terms : sdata.value.metrics
  return list.filter(x => (x.category || '') === f).length
}

function heat(id) { const n = (stats.value || {})[id] || 0; if (n >= 20) return '🔥🔥🔥'; if (n >= 10) return '🔥🔥'; if (n >= 5) return '🔥'; return '' }

async function load() {
  loading.value = true
  try { sdata.value = await fetch('/api/v1/semantic').then(r => r.json()) } catch (e) { }
  try { stats.value = await fetch('/api/v1/semantic/stats').then(r => r.json()) } catch (e) { stats.value = {} }
  loading.value = false
}

function selectFolder(f) { selectedFolder.value = f; resetForm() }

function resetForm() {
  form.value = { name: '', aliases: '', definition: '', sql_fragment: '', tags: '', category: selectedFolder.value, expr: '', default_table: '', default_filter: '', format: '', target: '', from_col: '', to_col: '', join_type: 'LEFT JOIN', description: '' }
  editing.value = null; showForm.value = false
}

function newItem() { resetForm(); form.value.category = selectedFolder.value; showForm.value = true }

function editItem(item) { resetForm(); editing.value = { type: tab.value === 'terms' ? 'term' : tab.value === 'metrics' ? 'metric' : 'relation', id: item.id }; Object.assign(form.value, item); showForm.value = true }
function editRelation(r) { resetForm(); editing.value = { type: 'relation', id: r.id }; Object.assign(form.value, r); showForm.value = true }

async function save() {
  const t = tab.value === 'terms' ? 'term' : tab.value === 'metrics' ? 'metric' : 'relation'
  const endpoint = '/api/v1/semantic/' + t + 's'
  const body = JSON.stringify(form.value)
  if (editing.value && editing.value.id) {
    await fetch(endpoint + '/' + editing.value.id, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body })
  } else {
    await fetch(endpoint, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body })
  }
  showForm.value = false; editing.value = null
  await load()
}

async function deleteItem(item) {
  const t = tab.value === 'terms' ? 'term' : tab.value === 'metrics' ? 'metric' : 'relation'
  if (!confirm('删除？')) return
  await fetch('/api/v1/semantic/' + t + 's/' + item.id, { method: 'DELETE' })
  await load()
}

async function deleteRelation(id) { await fetch('/api/v1/semantic/relations/' + id, { method: 'DELETE' }); await load() }

async function addFolder() {
  const name = newFolderName.value.trim(); if (!name) return
  const t = tab.value === 'terms' ? 'term' : 'metric'
  await fetch('/api/v1/semantic/' + t + '-folders', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }) })
  newFolderName.value = ''; showNewFolder.value = false
  await load()
}

async function suggestSemantic() { /* placeholder */ }
async function autoDiscover() {
  try { const r = await fetch('/api/v1/semantic/auto-discover', { method: 'POST' }); const d = await r.json(); alert('发现 ' + (d.discovered || 0) + ' 条新关联'); await load() } catch (e) { alert('自动发现失败') }
}

onMounted(() => { if (props.open) load() })
</script>

<style scoped>
.sem-tabs { display: flex; gap: 4px; margin-bottom: 8px; }
.sem-tabs button { padding: 4px 10px; border: none; background: transparent; cursor: pointer; font-size: 12px; color: var(--text-muted); border-radius: 4px; }
.sem-tabs button.active { background: var(--primary-light); color: var(--primary); }
.sem-layout { display: flex; gap: 12px; flex: 1; overflow: hidden; }
.sem-sidebar { width: 140px; border-right: 1px solid var(--border); overflow-y: auto; }
.folder-item { padding: 4px 8px; cursor: pointer; font-size: 11px; display: flex; justify-content: space-between; }
.folder-item.active { background: var(--primary-light); color: var(--primary); }
.count { font-size: 9px; color: var(--text-dim); }
.sem-content { flex: 1; overflow-y: auto; }
.folder-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; font-size: 12px; }
.search-input { width: 100%; padding: 4px 8px; border: 1px solid var(--border); border-radius: 4px; font-size: 11px; margin-bottom: 6px; background: var(--bg); color: var(--text); outline: none; }
.sem-item { padding: 6px 8px; border-bottom: 1px solid var(--border); cursor: pointer; display: flex; gap: 8px; align-items: center; font-size: 12px; }
.sem-item:hover { background: var(--primary-light); }
.sem-item-del { opacity: 0; border: none; background: none; cursor: pointer; color: var(--danger); }
.sem-item:hover .sem-item-del { opacity: 1; }
.item-name { font-weight: 500; }
.item-aliases { font-size: 10px; color: var(--text-dim); }
.heat { margin-left: auto; font-size: 10px; }
.rel-item { padding: 6px 8px; border-bottom: 1px solid var(--border); font-size: 12px; display: flex; gap: 6px; align-items: center; }
.mono { font-family: var(--mono); font-size: 11px; }
.tag { font-size: 9px; background: var(--primary-light); color: var(--primary); padding: 1px 4px; border-radius: 3px; }
.desc { font-size: 10px; color: var(--text-dim); flex: 1; }
.sem-form { margin-top: 12px; padding: 12px; background: var(--bg); border-radius: 8px; border: 1px solid var(--border); }
.form-actions { display: flex; gap: 6px; justify-content: flex-end; margin-top: 8px; }
.new-folder-form { display: flex; gap: 4px; padding: 4px 8px; }
.input-sm { width: 100%; padding: 5px; border: 1px solid var(--border); border-radius: 4px; font-size: 12px; background: var(--bg); color: var(--text); outline: none; }
.grid-2-col { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
.btn-ghost-sm { font-size: 10px; border: none; background: none; cursor: pointer; color: var(--text-muted); }
.empty-state { text-align: center; padding: 40px; color: var(--text-muted); }
</style>
