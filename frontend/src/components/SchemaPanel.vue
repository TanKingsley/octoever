<template>
  <aside id="sidebar" :class="{ closed: !App.sidebarOpen }">
    <div class="sidebar-header">
      <span>📊 Schema</span>
      <button @click="App.toggleSidebar()">✕</button>
    </div>
    <input v-model="search" placeholder="搜索表名..." class="schema-search" />
    <div v-if="Q.schemaLoading" class="loading-text">加载中...</div>
    <div v-else class="table-list">
      <div v-for="t in filtered" :key="t.name" class="table-item">
        <div class="table-name" @click="toggle(t.name)">
          <span style="font-size:10px">{{ expanded[t.name] ? '▼' : '▶' }}</span>
          {{ t.name }}
          <span class="col-count">{{ t.columns?.length || 0 }}</span>
        </div>
        <div v-if="expanded[t.name]" class="table-cols">
          <div v-for="c in t.columns" :key="c.name" class="col-item" :title="c.type">
            <span v-if="c.primary_key" style="color:var(--warning);margin-right:2px">🔑</span>
            {{ c.name }}
            <span class="col-type">{{ c.type }}</span>
          </div>
          <div v-if="t.foreign_keys?.length" class="fk-section">
            <span class="fk-label">FK:</span>
            <span v-for="fk in t.foreign_keys" :key="fk.column" class="fk-item">
              {{ fk.column }} → {{ fk.referred_table }}.{{ fk.referred_column }}
            </span>
          </div>
        </div>
      </div>
    </div>
  </aside>
</template>

<script setup>
import { ref, computed } from 'vue'
import { AppStore as App } from '../stores/app-store.js'
import { QueryStore as Q } from '../stores/query-store.js'

const search = ref('')
const expanded = ref({})

function toggle(name) {
  expanded.value[name] = !expanded.value[name]
}

const filtered = computed(() => {
  const s = search.value.toLowerCase()
  return (Q.schema || []).filter(t => !s || t.name.toLowerCase().includes(s))
})
</script>

<style scoped>
#sidebar { width: 220px; min-width: 220px; border-right: 1px solid var(--border); background: var(--surface); display: flex; flex-direction: column; overflow: hidden; transition: width 0.2s, min-width 0.2s; }
#sidebar.closed { width: 0; min-width: 0; border: none; }
.sidebar-header { padding: 8px 10px; font-weight: 600; font-size: 12px; display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--border); }
.sidebar-header button { border: none; background: none; cursor: pointer; font-size: 12px; color: var(--text-muted); }
.schema-search { margin: 6px 8px; padding: 4px 8px; border: 1px solid var(--border); border-radius: 4px; font-size: 11px; background: var(--bg); color: var(--text); outline: none; }
.loading-text { padding: 12px; text-align: center; font-size: 11px; color: var(--text-muted); }
.table-list { flex: 1; overflow-y: auto; padding: 0 0 12px; }
.table-item { border-bottom: 1px solid var(--border); }
.table-name { padding: 6px 10px; font-size: 12px; cursor: pointer; display: flex; align-items: center; gap: 4px; }
.table-name:hover { background: var(--primary-light); }
.col-count { font-size: 10px; color: var(--text-dim); margin-left: auto; }
.table-cols { padding: 0 0 4px 18px; }
.col-item { font-size: 11px; padding: 2px 0; color: var(--text); display: flex; align-items: center; }
.col-type { font-size: 9px; color: var(--text-dim); margin-left: auto; font-family: var(--mono); }
.fk-section { margin-top: 4px; padding: 2px 0; }
.fk-label { font-size: 9px; color: var(--primary); font-weight: 600; }
.fk-item { font-size: 9px; color: var(--text-dim); display: block; margin-left: 8px; }
</style>
