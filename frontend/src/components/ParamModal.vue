<template>
  <div class="modal-overlay" :class="{ open }" @click.self="$emit('close')">
    <div class="modal-box" style="max-width:700px;max-height:75vh">
      <h2>📋 查询参数模板 <button class="modal-close" @click="$emit('close')">✕</button></h2>
      <div class="param-layout">
        <div class="param-list">
          <div v-if="!Q.paramTemplates.length" class="empty-state">暂无模板</div>
          <div v-for="t in Q.paramTemplates" :key="t.id" class="param-item" @click="Q.applyParamTemplate(t)">
            <strong>{{ t.name }}</strong>
            <div class="param-desc">{{ t.question }}</div>
          </div>
        </div>
        <div class="param-form">
          <input v-model="name" placeholder="模板名称" class="input-sm" />
          <input v-model="question" placeholder="自然语言模板" class="input-sm" />
          <textarea v-model="sql" placeholder="SQL 模板 (可选)" rows="6" class="input-mono" />
          <button class="btn btn-sm btn-primary" @click="save">💾 保存模板</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { QueryStore as Q } from '../stores/query-store.js'

const props = defineProps({ open: Boolean })
const emit = defineEmits(['close'])

const name = ref(''), question = ref(''), sql = ref('')

async function save() {
  if (!name.value || !question.value) return alert('名称和模板不能为空')
  await fetch('/api/v1/param-templates', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: name.value, question: question.value, sql: sql.value })
  })
  await Q.loadParamTemplates()
  alert('✅ 已保存'); name.value = ''; question.value = ''; sql.value = ''
}
</script>

<style scoped>
.param-layout { display: flex; gap: 12px; flex: 1; overflow: hidden; }
.param-list { width: 200px; border-right: 1px solid var(--border); overflow-y: auto; }
.param-item { padding: 6px 8px; cursor: pointer; font-size: 11px; border-bottom: 1px solid var(--border); }
.param-item:hover { background: var(--primary-light); }
.param-desc { color: var(--text-muted); font-size: 10px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.param-form { flex: 1; display: flex; flex-direction: column; gap: 6px; }
.input-sm { padding: 6px; border: 1px solid var(--border); border-radius: 4px; font-size: 12px; background: var(--bg); color: var(--text); outline: none; }
.input-mono { font-family: var(--mono); font-size: 11px; padding: 8px; border: 1px solid var(--border); border-radius: 4px; resize: vertical; background: var(--bg); color: var(--text); outline: none; }
.empty-state { text-align: center; padding: 20px; font-size: 11px; color: var(--text-dim); }
</style>
