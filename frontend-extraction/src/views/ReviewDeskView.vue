<template>
  <div class="review-desk">
    <div class="toolbar">
      <select v-model="statusFilter" class="input" style="width:100px">
        <option value="">全部状态</option>
        <option value="pending">待审核</option>
        <option value="approved">已通过</option>
        <option value="rejected">已驳回</option>
      </select>
      <input v-model="search" placeholder="搜索..." class="input" style="width:180px" />
      <span class="text-muted">{{ store.records.length }} 条记录</span>
    </div>

    <div class="split-pane">
      <!-- 左侧列表 -->
      <div class="list-panel">
        <div v-for="r in filteredList" :key="r.id" class="list-item" :class="{ active: selected?.id === r.id }" @click="select(r)">
          <span class="status-dot" :style="{background: statusColor(r.status)}"></span>
          <span class="item-ref">{{ r.source_ref || '#' + (r.result_id || '').slice(0, 8) }}</span>
          <span class="status-tag" :style="statusStyle(r.status)">{{ statusLabel(r.status) }}</span>
        </div>
        <div v-if="filteredList.length === 0" class="empty">暂无审校记录</div>
      </div>

      <!-- 右侧详情 -->
      <div class="detail-panel" v-if="selected">
        <div class="detail-header">
          <h3>{{ selected.source_ref || '文档' }}</h3>
          <span class="status-tag" :style="statusStyle(selected.status)">{{ statusLabel(selected.status) }}</span>
        </div>

        <div v-if="detailTask" class="info-row">
          <span class="label">任务:</span> {{ detailTask.name }}
        </div>

        <div v-if="previewResult" class="result-preview">
          <h4>提取结果</h4>
          <pre>{{ JSON.stringify(previewResult.extracted || {}, null, 2) }}</pre>
          <div v-if="previewResult.error" class="error-msg">{{ previewResult.error }}</div>
        </div>

        <div class="actions" v-if="selected.status === 'pending'">
          <button class="btn btn-success" @click="approve">✓ 通过</button>
          <button class="btn btn-danger" @click="reject">✕ 驳回</button>
          <button class="btn" @click="skip">→ 跳过</button>
        </div>
        <div class="actions" v-else>
          <button class="btn" @click="undo">撤回</button>
          <button class="btn" @click="next">→ 下一个</button>
        </div>
      </div>

      <div class="detail-panel empty-detail" v-else>
        <span>← 选择左侧记录开始审校</span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'

const app = useAppStore()
const records = ref([])
const selected = ref(null)
const search = ref('')
const statusFilter = ref('pending')
const detailTask = ref(null)
const previewResult = ref(null)

const filteredList = computed(() => {
  let list = records.value
  if (statusFilter.value) list = list.filter(r => r.status === statusFilter.value)
  if (search.value) {
    const q = search.value.toLowerCase()
    list = list.filter(r => (r.source_ref || '').toLowerCase().includes(q))
  }
  return list
})

async function load() {
  try {
    const r = await app.api('/api/v1/review/records?limit=500')
    const d = await r.json()
    records.value = (d.records || []).map(r => ({ ...r, locked_by: '' }))
  } catch (e) {}
}

async function select(r) {
  selected.value = r; previewResult.value = null; detailTask.value = null
  try {
    const tResp = await app.api('/api/v1/extraction/tasks/' + r.task_id)
    detailTask.value = await tResp.json()
    const rr = await app.api('/api/v1/extraction/tasks/' + r.task_id + '/results?limit=9999')
    const j = await rr.json()
    const found = (j.results || []).find(x => x.id === r.result_id)
    if (found) previewResult.value = found
  } catch (e) {}
}

async function approve() {
  if (!selected.value) return
  const rid = selected.value.id
  await app.api('/api/v1/review/records/' + rid, { method: 'PUT', body: { action: 'approve' } })
  next()
}

async function reject() {
  if (!selected.value) return
  const reason = prompt('驳回原因（可选）:') || ''
  const rid = selected.value.id
  await app.api('/api/v1/review/records/' + rid, { method: 'PUT', body: { action: 'reject', reject_reason: reason } })
  next()
}

async function skip() { selected.value = null; load() }

function next() {
  const list = filteredList.value
  if (!selected.value || list.length === 0) { load(); return }
  const idx = list.findIndex(r => r.id === selected.value.id)
  if (idx >= 0 && idx < list.length - 1) select(list[idx + 1])
  else { selected.value = null }
  load()
}

async function undo() {
  if (!selected.value || selected.value.status === 'pending') return
  try {
    await app.api('/api/v1/review/records/' + selected.value.id, { method: 'PUT', body: { action: 'undo' } })
    selected.value.status = 'pending'
    load()
    app.t('已撤回', 'success')
  } catch (e) { app.t('撤回失败', 'error') }
}

function statusLabel(st) {
  const m = { pending: '待审核', approved: '已通过', rejected: '已驳回', corrected: '已修正', auto_passed: '自动通过' }
  return m[st] || st
}

function statusColor(st) {
  const m = { pending: '#9ca3af', approved: '#10b981', rejected: '#ef4444', corrected: '#059669', auto_passed: '#10b981' }
  return m[st] || '#9ca3af'
}

function statusStyle(st) {
  const bg = { pending: '#f3f4f6', approved: '#ecfdf5', rejected: '#fef2f2', corrected: '#ecfdf5', auto_passed: '#ecfdf5' }
  const fg = { pending: '#374151', approved: '#059669', rejected: '#dc2626', corrected: '#059669', auto_passed: '#059669' }
  return { background: bg[st] || '#f3f4f6', color: fg[st] || '#374151' }
}

onMounted(load)
</script>

<style scoped>
.review-desk { display: flex; flex-direction: column; gap: 12px; height: 100%; }
.toolbar { display: flex; gap: 8px; align-items: center; }
.split-pane { display: flex; gap: 12px; flex: 1; min-height: 0; }
.list-panel { width: 280px; flex-shrink: 0; overflow-y: auto; border: 1px solid var(--c-border); border-radius: 8px; }
.list-item { display: flex; gap: 8px; align-items: center; padding: 10px 12px; cursor: pointer; border-bottom: 1px solid var(--c-border-light); font-size: 13px; }
.list-item:hover { background: var(--c-bg-alt); }
.list-item.active { background: #eff6ff; border-left: 3px solid #3b82f6; }
.status-dot { width: 6px; height: 6px; border-radius: 50%; flex-shrink: 0; }
.item-ref { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.status-tag { padding: 2px 6px; border-radius: 3px; font-size: 10px; }
.detail-panel { flex: 1; background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 8px; padding: 20px; overflow-y: auto; display: flex; flex-direction: column; gap: 12px; }
.empty-detail { align-items: center; justify-content: center; color: var(--c-text-muted); }
.detail-header { display: flex; gap: 10px; align-items: center; }
.detail-header h3 { margin: 0; font-size: 15px; }
.info-row { font-size: 13px; }
.label { color: var(--c-text-muted); }
.result-preview h4 { margin: 0 0 6px 0; font-size: 13px; }
.result-preview pre { background: var(--c-bg); padding: 10px; border-radius: 6px; font-size: 12px; max-height: 300px; overflow-y: auto; }
.error-msg { background: #fef2f2; color: #dc2626; padding: 6px 10px; border-radius: 4px; font-size: 12px; margin-top: 6px; }
.actions { display: flex; gap: 8px; margin-top: auto; padding-top: 12px; }
.empty { text-align: center; padding: 24px; color: var(--c-text-muted); font-size: 13px; }
.input { padding: 6px 10px; border: 1px solid var(--c-border); border-radius: 6px; font-size: 13px; background: var(--c-bg); color: var(--c-text); }
.btn { padding: 6px 16px; border: 1px solid var(--c-border); border-radius: 6px; cursor: pointer; font-size: 13px; background: var(--c-surface); color: var(--c-text); }
.btn-success { background: #10b981; color: #fff; border-color: #10b981; }
.btn-danger { background: #ef4444; color: #fff; border-color: #ef4444; }
.text-muted { color: var(--c-text-muted); font-size: 12px; }
</style>
