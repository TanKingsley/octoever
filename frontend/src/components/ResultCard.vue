<template>
  <div v-if="data">
    <!-- SQL Block -->
    <div v-if="data.sql" class="sql-block">
      <div class="sql-header">
        <span>SQL</span>
        <span class="sql-meta">{{ data.from_cache ? '⚡ 缓存' : '' }} {{ data.retry_count ? `(修复${data.retry_count}次)` : '' }}</span>
      </div>
      <div class="cm-wrapper">
        <textarea :value="editing ? editedSql : data.sql" readonly class="cm-ta" />
      </div>
      <div class="sql-actions">
        <button @click="copySQL">📋 复制</button>
        <button @click="Q.formatSQL(data.sql)">✨ 格式化</button>
      </div>
    </div>

    <!-- Tabs -->
    <div v-if="data.executed" class="tabs">
      <button :class="{ active: tab === 'insight' && data.insight }" @click="tab = 'insight'" v-if="data.insight">💡 洞察</button>
      <button :class="{ active: tab === 'table' }" @click="tab = 'table'">📋 表格</button>
    </div>

    <!-- Insight -->
    <div v-if="tab === 'insight' && data.insight" class="insight-card">
      <div v-html="insightHtml" />
      <div v-if="data.followup_questions?.length" class="followup-section">
        <div class="followup-title">💭 推荐追问</div>
        <div class="followup-chips">
          <span v-for="q in data.followup_questions" :key="q" class="followup-chip" @click="Q.question = q; Q.doQuery()">{{ q }}</span>
        </div>
      </div>
    </div>

    <!-- Table -->
    <div v-if="tab === 'table' && data.columns?.length" class="result-table-wrap">
      <table class="result-table">
        <thead v-if="data.columns">
          <tr><th v-for="c in data.columns" :key="c">{{ c }}</th></tr>
        </thead>
        <tbody>
          <tr v-for="(r, ri) in displayRows" :key="ri">
            <td v-for="(v, ci) in r" :key="ci" :title="String(v)">{{ v ?? '' }}</td>
          </tr>
        </tbody>
      </table>
      <div class="result-info">
        <span>共 <strong>{{ data.row_count }}</strong> 行{{ data.truncated ? ' (截断)' : '' }}</span>
        <span>
          <button class="btn-ghost-sm" @click="Q.exportCSV()">📥 CSV</button>
          <button class="btn-ghost-sm" @click="Q.exportXLSX()">📊 Excel</button>
        </span>
      </div>
    </div>

    <div v-if="data.execution_error" class="error-box">{{ data.execution_error }}</div>
  </div>
</template>

<script setup>
import { ref, computed } from 'vue'
import { QueryStore as Q } from '../stores/query-store.js'

const props = defineProps({ data: Object })

const tab = ref(props.data?.insight ? 'insight' : 'table')
const editing = ref(false)
const editedSql = ref(props.data?.sql || '')

const displayRows = computed(() => {
  return (props.data?.rows || []).slice(0, 100)
})

const insightHtml = computed(() => {
  const text = props.data?.insight || ''
  return text.replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>').replace(/\n/g, '<br>')
})

function copySQL() {
  navigator.clipboard.writeText(props.data?.sql || '').catch(() => { })
}
</script>

<style scoped>
.sql-block { margin-bottom: 12px; }
.sql-header { display: flex; justify-content: space-between; align-items: center; padding: 6px 0; font-size: 11px; font-weight: 600; color: var(--text-muted); }
.sql-meta { font-weight: 400; }
.cm-wrapper { border-radius: 6px; overflow: hidden; border: 1px solid var(--border); }
.cm-ta { width: 100%; min-height: 60px; padding: 8px; background: var(--surface); color: var(--text); border: none; font-family: var(--mono); font-size: 12px; resize: vertical; outline: none; }
.sql-actions { display: flex; gap: 4px; margin-top: 4px; }
.sql-actions button { font-size: 10px; padding: 2px 8px; border: 1px solid var(--border); border-radius: 3px; background: var(--surface); cursor: pointer; color: var(--text-muted); }
.tabs { display: flex; gap: 2px; margin-bottom: 8px; }
.tabs button { padding: 4px 12px; border: none; background: transparent; cursor: pointer; font-size: 12px; color: var(--text-muted); border-bottom: 2px solid transparent; }
.tabs button.active { color: var(--primary); border-bottom-color: var(--primary); }
.insight-card { background: var(--surface); padding: 12px; border-radius: 8px; border: 1px solid var(--border); font-size: 13px; line-height: 1.6; }
.followup-section { margin-top: 12px; padding-top: 8px; border-top: 1px solid var(--border); }
.followup-title { font-size: 11px; color: var(--text-muted); font-weight: 600; margin-bottom: 6px; }
.followup-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.followup-chip { padding: 4px 10px; background: var(--bg); border: 1px solid var(--border); border-radius: 12px; cursor: pointer; font-size: 11px; color: var(--text); }
.followup-chip:hover { border-color: var(--primary); color: var(--primary); }
.result-table-wrap { overflow-x: auto; }
.result-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.result-table th { text-align: left; padding: 6px 8px; background: var(--surface); border-bottom: 2px solid var(--border); font-weight: 600; white-space: nowrap; }
.result-table td { padding: 4px 8px; border-bottom: 1px solid var(--border); white-space: nowrap; max-width: 200px; overflow: hidden; text-overflow: ellipsis; }
.result-table tr:hover { background: var(--primary-light); }
.result-info { display: flex; justify-content: space-between; align-items: center; padding: 6px 0; font-size: 11px; color: var(--text-muted); }
.btn-ghost-sm { font-size: 10px; border: 1px solid var(--border); border-radius: 3px; background: var(--surface); cursor: pointer; padding: 2px 6px; color: var(--text-muted); }
.error-box { padding: 8px 12px; background: var(--danger-light, #fce4e4); border: 1px solid var(--danger); border-radius: 6px; color: var(--danger); font-size: 12px; margin-top: 8px; }
</style>
