<template>
  <div class="schedules-view">
    <div class="toolbar">
      <input v-model="store.filter" placeholder="搜索..." class="input" style="width:200px" @input="store.page=1" />
      <span class="text-muted">共 {{ store.items.length }} 个定时任务</span>
    </div>

    <div class="card-grid">
      <div v-for="s in store.paged" :key="s.id" class="card">
        <div class="card-header">
          <span class="card-title">{{ s.name }}</span>
          <div class="card-actions">
            <button class="btn-sm" :class="s.schedule_enabled !== false ? 'btn-on' : ''" @click="store.toggle(s.id)">
              {{ s.schedule_enabled !== false ? '已启用' : '已停用' }}
            </button>
          </div>
        </div>
        <div class="card-body">
          <span class="badge">{{ store.schType(s.schedule_type) }}</span>
          <span v-if="s.next_run" class="text-muted">下次: {{ s.next_run }}</span>
          <span class="status-tag" :style="statusStyle(s.status)">{{ stLabel(s.status) }}</span>
        </div>
        <div v-if="s.history?.length" class="history">
          <span class="text-muted">最近执行:</span>
          <span v-for="(h, i) in s.history.slice(-3)" :key="i" class="badge" :class="h.status === 'ok' ? 'badge-ok' : 'badge-err'">{{ h.time }}</span>
        </div>
      </div>
    </div>

    <div class="pager" v-if="store.totalPages > 1">
      <button :disabled="store.page <= 1" @click="store.page--">上一页</button>
      <span>{{ store.page }} / {{ store.totalPages }}</span>
      <button :disabled="store.page >= store.totalPages" @click="store.page++">下一页</button>
    </div>
  </div>
</template>

<script setup>
import { onMounted } from 'vue'
import { useScheduleStore } from '../stores/schedules.js'

const store = useScheduleStore()
onMounted(() => store.load())

function stLabel(st) {
  const m = { pending: '待执行', running: '运行中', completed: '完成', failed: '失败' }
  return m[st] || st || '-'
}

function statusStyle(st) {
  const bg = { completed: '#ecfdf5', running: '#eff6ff', failed: '#fef2f2', pending: '#f3f4f6' }
  const fg = { completed: '#059669', running: '#3b82f6', failed: '#dc2626', pending: '#374151' }
  return { background: bg[st] || '#f3f4f6', color: fg[st] || '#374151' }
}
</script>

<style scoped>
.schedules-view { display: flex; flex-direction: column; gap: 16px; }
.toolbar { display: flex; gap: 12px; align-items: center; }
.card-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 12px; }
.card { background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 10px; padding: 14px; }
.card-header { display: flex; justify-content: space-between; align-items: center; }
.card-title { font-weight: 600; font-size: 14px; }
.card-actions { display: flex; gap: 6px; }
.card-body { display: flex; gap: 8px; align-items: center; margin-top: 8px; font-size: 12px; }
.badge { background: var(--c-bg-alt); padding: 2px 8px; border-radius: 4px; font-size: 11px; }
.badge-ok { background: #ecfdf5; color: #059669; }
.badge-err { background: #fef2f2; color: #dc2626; }
.status-tag { padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 500; }
.history { display: flex; gap: 6px; align-items: center; margin-top: 8px; }
.btn-sm { padding: 3px 10px; border: 1px solid var(--c-border); border-radius: 4px; cursor: pointer; font-size: 11px; background: var(--c-surface); }
.btn-on { background: #ecfdf5; color: #059669; border-color: #a7f3d0; }
.text-muted { color: var(--c-text-muted); font-size: 12px; }
.input { padding: 6px 10px; border: 1px solid var(--c-border); border-radius: 6px; font-size: 13px; background: var(--c-bg); color: var(--c-text); }
.pager { display: flex; gap: 8px; align-items: center; justify-content: center; }
</style>
