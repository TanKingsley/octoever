<template>
  <div class="dag-view">
    <!-- 统计卡片 -->
    <div class="stat-cards">
      <div class="stat-card"><span class="stat-num">{{ dagTasks.length }}</span><span class="stat-label">任务链任务</span></div>
      <div class="stat-card"><span class="stat-num" style="color:#3b82f6">{{ dagTasks.filter(t => t.status === 'running').length }}</span><span class="stat-label">运行中</span></div>
      <div class="stat-card"><span class="stat-num" style="color:#10b981">{{ dagTasks.filter(t => t.status === 'completed').length }}</span><span class="stat-label">已完成</span></div>
    </div>

    <div class="toolbar">
      <button class="btn btn-primary" @click="showCreate = true">+ 新建任务链</button>
      <span class="text-muted">共 {{ dagTasks.length }} 个</span>
    </div>

    <div class="card-grid">
      <div v-for="t in dagTasks" :key="t.id" class="card">
        <div class="card-header">
          <span class="card-title">{{ t.name }}</span>
          <span class="status-tag" :style="stStyle(t.status)">{{ stLabel(t.status) }}</span>
        </div>
        <div class="card-body">
          <span class="text-muted" v-if="t.exec_settings?.policy_id">策略: {{ policyName(t.exec_settings.policy_id) }}</span>
          <span class="text-muted">{{ t.success_count || 0 }}/{{ t.total_count || 0 }} 成功</span>
          <span class="text-muted" v-if="t.progress_pct">{{ t.progress_pct }}%</span>
        </div>
      </div>
      <div v-if="dagTasks.length === 0" class="empty">暂无任务链任务。点击"+ 新建任务链"创建。</div>
    </div>

    <!-- 创建弹窗 -->
    <div v-if="showCreate" class="modal-overlay" @click.self="showCreate = false">
      <div class="modal">
        <h3>新建任务链任务</h3>
        <label>任务名称 <input v-model="create.name" class="input" style="width:100%" /></label>
        <label>选择 DAG 模板
          <select v-model="create.policy_id" class="input" style="width:100%">
            <option value="">— 无模板 —</option>
            <option v-for="p in policies" :key="p.id" :value="p.id">{{ p.name }} ({{ p.policy_type }})</option>
          </select>
        </label>
        <label>提取配置
          <select v-model="create.config_id" class="input" style="width:100%">
            <option value="">— 选择配置 —</option>
            <option v-for="c in configs" :key="c.id" :value="c.id">{{ c.name }}</option>
          </select>
        </label>
        <label>并发数 <input v-model.number="create.concurrency" type="number" class="input" style="width:80px" min="1" max="20" /></label>
        <div class="modal-actions">
          <button class="btn" @click="showCreate = false">取消</button>
          <button class="btn btn-primary" @click="doCreate" :disabled="!create.name">创建</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'

const app = useAppStore()
const dagTasks = ref([])
const policies = ref([])
const configs = ref([])
const showCreate = ref(false)
const create = reactive({ name: '', policy_id: '', config_id: '', concurrency: 5 })

onMounted(async () => {
  try {
    const r = await app.api('/api/v1/extraction/tasks?type=chain&days=90')
    dagTasks.value = (await r.json()).tasks || []
  } catch (e) {}
  try {
    const pr = await app.api('/api/v1/schedule/policies')
    policies.value = (await pr.json()).policies || []
  } catch (e) {}
  try {
    configs.value = await (await app.api('/api/v1/extraction/configs')).json()
  } catch (e) {}
})

async function doCreate() {
  await app.api('/api/v1/extraction/tasks', { method: 'POST', body: {
    name: create.name,
    config_id: create.config_id,
    source: { type: 'file_upload' },
    exec_settings: { policy_id: create.policy_id, concurrency: create.concurrency, schedule_type: 'once' }
  }})
  showCreate.value = false
  create.name = ''; create.policy_id = ''; create.config_id = ''
  app.t('任务链已创建', 'success')
  // Reload
  const r = await app.api('/api/v1/extraction/tasks?type=chain&days=90')
  dagTasks.value = (await r.json()).tasks || []
}

function policyName(id) {
  return policies.value.find(p => p.id === id)?.name || id.slice(0, 8)
}

function stLabel(st) {
  const m = { pending: '待执行', running: '运行中', completed: '完成', failed: '失败', partial: '部分完成' }
  return m[st] || st || '-'
}

function stStyle(st) {
  const bg = { running: '#eff6ff', completed: '#ecfdf5', failed: '#fef2f2', pending: '#f3f4f6' }
  const fg = { running: '#3b82f6', completed: '#059669', failed: '#dc2626', pending: '#374151' }
  return { background: bg[st] || '#f3f4f6', color: fg[st] || '#374151' }
}
</script>

<style scoped>
.dag-view { display: flex; flex-direction: column; gap: 16px; }
.stat-cards { display: flex; gap: 12px; }
.stat-card { background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 8px; padding: 10px 16px; text-align: center; min-width: 70px; }
.stat-num { font-size: 20px; font-weight: 700; display: block; }
.stat-label { font-size: 11px; color: var(--c-text-muted); }
.toolbar { display: flex; gap: 12px; align-items: center; }
.card-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 12px; }
.card { background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 10px; padding: 14px; display: flex; flex-direction: column; gap: 8px; }
.card-header { display: flex; justify-content: space-between; align-items: center; }
.card-title { font-weight: 600; font-size: 14px; }
.card-body { display: flex; gap: 8px; align-items: center; font-size: 12px; }
.status-tag { padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 500; }
.empty { text-align: center; padding: 40px; color: var(--c-text-muted); }
.text-muted { color: var(--c-text-muted); font-size: 12px; }
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,.4); display: flex; align-items: center; justify-content: center; z-index: 100; }
.modal { background: var(--c-surface); border-radius: 12px; padding: 24px; max-width: 500px; width: 90%; display: flex; flex-direction: column; gap: 10px; }
.modal h3 { margin: 0; font-size: 16px; }
.modal-actions { display: flex; gap: 8px; justify-content: flex-end; }
.input { padding: 6px 10px; border: 1px solid var(--c-border); border-radius: 6px; font-size: 13px; background: var(--c-bg); color: var(--c-text); }
.btn { padding: 6px 14px; border: 1px solid var(--c-border); border-radius: 6px; cursor: pointer; font-size: 13px; background: var(--c-surface); color: var(--c-text); }
.btn-primary { background: #3b82f6; color: #fff; border-color: #3b82f6; }
.btn:disabled { opacity: 0.4; cursor: not-allowed; }
</style>
