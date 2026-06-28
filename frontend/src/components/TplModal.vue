<template>
  <div class="modal-overlay" :class="{ open }" @click.self="$emit('close')">
    <div class="modal-box" style="max-width:960px;height:80vh">
      <h2>📝 Prompt 模板 <button class="modal-close" @click="$emit('close')">✕</button></h2>
      <div class="tpl-layout">
        <div class="tpl-sidebar">
          <button class="btn btn-sm btn-primary" @click="newTpl" style="width:100%;margin-bottom:6px">+ 新建</button>
          <div v-for="t in tplList" :key="t.id" class="tpl-item" :class="{ active: editingId === t.id }" @click="select(t.id)">
            {{ t.name }}
            <span v-if="t.is_default" class="tag-success">默认</span>
            <span v-if="(t.id||'').indexOf('builtin_')===0" class="tag-builtin">内置</span>
          </div>
        </div>
        <div class="tpl-main">
          <div class="var-chips">
            <span v-for="(desc, k) in vars" :key="k" class="var-chip" @click="insertVar(k)" :title="desc">{{ '{' + k + '}' }}</span>
          </div>
          <input v-model="name" placeholder="模板名称" class="input-sm" />
          <input v-model="desc" placeholder="用途说明" class="input-sm" />
          <label class="field-label">System Prompt</label>
          <textarea v-model="sys" rows="10" class="input-mono" />
          <label class="field-label">User Prompt</label>
          <textarea v-model="usr" rows="3" class="input-mono" />
          <div class="tpl-actions">
            <button class="btn btn-sm btn-ghost" @click="setDefault">⭐ 设为默认</button>
            <button class="btn btn-sm btn-ghost" @click="del" style="color:var(--danger)">🗑 删除</button>
            <button class="btn btn-sm btn-primary" @click="save">💾 保存</button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { QueryStore as Q } from '../stores/query-store.js'

const props = defineProps({ open: Boolean })
const emit = defineEmits(['close'])

const editingId = ref(null)
const name = ref(''), desc = ref(''), sys = ref(''), usr = ref('')
const vars = ref({}), tplList = ref([])

async function initModal() { await load(); if (tplList.value.length) select(tplList.value[0].id); else newTpl() }
async function load() { try { tplList.value = await fetch('/api/v1/prompts').then(r => r.json()) } catch (e) { } }
function select(id) { const t = tplList.value.find(x => x.id === id); if (!t) return; editingId.value = id; name.value = t.name; desc.value = t.description; sys.value = t.system_prompt; usr.value = t.user_prompt }
function newTpl() { editingId.value = '__new__'; name.value = ''; desc.value = ''; sys.value = ''; usr.value = '' }
function insertVar(v) { sys.value += '{' + v + '}' }
async function save() {
  if (!name.value || !sys.value) return alert('名称和System Prompt不能为空')
  const body = JSON.stringify({ name: name.value, description: desc.value, system_prompt: sys.value, user_prompt: usr.value })
  if (editingId.value === '__new__') { const r = await fetch('/api/v1/prompts', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body }); const t = await r.json(); editingId.value = t.id }
  else { await fetch('/api/v1/prompts/' + editingId.value, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body }) }
  await load(); await Q.loadTemplates(); alert('✅ 已保存')
}
async function setDefault() { if (!editingId.value || editingId.value === '__new__') return; await fetch('/api/v1/prompts/' + editingId.value + '/default', { method: 'POST' }); await load(); await Q.loadTemplates() }
async function del() { if (!editingId.value || editingId.value === '__new__' || editingId.value.startsWith('builtin_')) return; if (!confirm('确定删除?')) return; await fetch('/api/v1/prompts/' + editingId.value, { method: 'DELETE' }); editingId.value = null; await load(); await Q.loadTemplates() }

onMounted(async () => {
  try { const r = await fetch('/api/v1/prompts/variables').then(r => r.json()); vars.value = r.variables || {} } catch (e) { }
  initModal()
})
</script>

<style scoped>
.tpl-layout { display: flex; gap: 14px; flex: 1; overflow: hidden; }
.tpl-sidebar { width: 200px; border-right: 1px solid var(--border); overflow-y: auto; }
.tpl-item { padding: 6px 8px; cursor: pointer; border-radius: 4px; font-size: 11px; margin-bottom: 1px; }
.tpl-item.active { background: var(--primary-light); border-left: 2px solid var(--primary); }
.tpl-item:hover { background: var(--primary-light); }
.tag-success { font-size: 9px; color: var(--success); }
.tag-builtin { font-size: 9px; color: var(--text-dim); }
.tpl-main { flex: 1; display: flex; flex-direction: column; gap: 6px; overflow-y: auto; }
.var-chips { display: flex; flex-wrap: wrap; gap: 3px; }
.var-chip { font-size: 10px; background: var(--primary-light); color: var(--primary); padding: 2px 6px; border-radius: 3px; cursor: pointer; font-family: monospace; }
.field-label { font-size: 11px; color: var(--text-muted); }
.tpl-actions { display: flex; gap: 6px; justify-content: flex-end; }
.input-sm { padding: 6px; border: 1px solid var(--border); border-radius: 4px; font-size: 12px; background: var(--bg); color: var(--text); outline: none; }
.input-mono { font-family: var(--mono); font-size: 11px; padding: 8px; border: 1px solid var(--border); border-radius: 4px; resize: vertical; background: var(--bg); color: var(--text); outline: none; }
</style>
