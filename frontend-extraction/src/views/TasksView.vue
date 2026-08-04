<template>
  <div class="tasks-view">
    <div class="stat-cards">
      <div class="stat-card"><span class="stat-num">{{ store.stats.total }}</span><span class="stat-label">总计</span></div>
      <div class="stat-card"><span class="stat-num" style="color:#10b981">{{ store.stats.success }}</span><span class="stat-label">成功</span></div>
      <div class="stat-card"><span class="stat-num" style="color:#ef4444">{{ store.stats.failed }}</span><span class="stat-label">失败</span></div>
      <div class="stat-card"><span class="stat-num" style="color:#3b82f6">{{ store.stats.running }}</span><span class="stat-label">运行中</span></div>
      <div class="stat-card"><span class="stat-num" style="color:#f59e0b">{{ store.stats.scheduled }}</span><span class="stat-label">定时</span></div>
      <div class="stat-card"><span class="stat-num">{{ store.stats.today }}</span><span class="stat-label">今日</span></div>
    </div>
    <div class="toolbar">
      <select v-model="store.filter.status" @change="store.page=1;store.load()" class="input" style="width:100px">
        <option value="">全部状态</option>
        <option v-for="s in ['pending','running','completed','failed']" :key="s" :value="s">{{ store.stLabel(s) }}</option>
      </select>
      <input v-model="store.filter.search" placeholder="搜索任务..." class="input" style="width:180px" @input="store.page=1;store.load()" />
      <button class="btn" @click="store.resetFilter">清除</button>
      <div style="flex:1"></div>
      <button class="btn btn-primary" @click="openCreate">+ 新建任务</button>
    </div>
    <div class="table-wrap">
      <table>
        <thead><tr><th style="width:30px"></th><th>任务名称</th><th style="width:70px">状态</th><th style="width:90px">进度</th><th style="width:70px">数据源</th><th style="width:70px">调度</th><th style="width:100px">创建时间</th><th style="width:120px">操作</th></tr></thead>
        <tbody>
          <tr v-for="t in store.paged" :key="t.id" @click="openDetail(t.id)" style="cursor:pointer">
            <td><span :style="{display:'inline-block',width:8,height:8,borderRadius:'50%',background:statusColor(t.status)}"></span></td>
            <td class="name-cell">{{ t.name }}</td>
            <td><span class="status-tag" :style="statusStyle(t.status)">{{ store.stLabel(t.status) }}</span></td>
            <td><div class="progress-bar"><div :style="{width:t.progress_pct+'%',background:statusColor(t.status)}"></div></div><span style="font-size:10px">{{ t.progress_pct }}%</span></td>
            <td><span class="text-muted">{{ store.sLabel(t.source) }}</span></td>
            <td><span class="text-muted">{{ store.schLabel(t) }}</span></td>
            <td><span class="text-muted">{{ store.fmtDate(t.created_at) }}</span></td>
            <td><div class="action-btns" @click.stop>
              <button v-if="t.status==='running'" class="btn-sm" @click="store.pause(t.id)">暂停</button>
              <button v-if="t.status==='paused'" class="btn-sm" @click="store.resume(t.id)">继续</button>
              <button v-if="t.status==='running'" class="btn-sm btn-danger" @click="store.cancel(t.id)">取消</button>
              <button v-if="t.failed_count" class="btn-sm" @click="store.retryFailed(t.id)">重试</button>
              <button class="btn-sm btn-danger" @click="confirmDelete(t)">{{ confirmingDelete===t.id?'确认?':'删除' }}</button>
            </div></td>
          </tr>
          <tr v-if="store.paged.length===0"><td colspan="8" class="empty">暂无任务</td></tr>
        </tbody>
      </table>
    </div>
    <div class="pager" v-if="store.totalPages > 1">
      <button :disabled="store.page<=1" @click="store.page--">上一页</button><span>{{ store.page }} / {{ store.totalPages }}</span>
      <button :disabled="store.page>=store.totalPages" @click="store.page++">下一页</button>
    </div>

    <div v-if="store.detail" class="modal-overlay" @click.self="store.detail=null">
      <div class="modal detail-modal">
        <h3>{{ store.detail.name }}</h3>
        <div class="detail-grid">
          <div><span class="text-muted">状态:</span> <span class="status-tag" :style="statusStyle(store.detail.status)">{{ store.stLabel(store.detail.status) }}</span></div>
          <div><span class="text-muted">进度:</span> {{ store.detail.success_count }}/{{ store.detail.total_count }} ({{ store.detail.progress_pct }}%)</div>
          <div><span class="text-muted">耗时:</span> {{ store.fmtMs(store.detail.total_duration_ms) }}</div>
          <div><span class="text-muted">平均:</span> {{ store.fmtMs(store.detail.avg_duration_ms) }}/条</div>
        </div>
        <h4 style="margin:8px 0 4px">结果 ({{ store.results.length }})</h4>
        <div class="results-list">
          <div v-for="r in store.results.slice(0,30)" :key="r.id" class="result-item">
            <span class="status-tag" :style="r.status==='success'?{background:'#ecfdf5',color:'#059669'}:{background:'#fef2f2',color:'#dc2626'}">{{ r.status }}</span>
            <span class="text-muted">{{ r.source_ref }}</span>
            <span class="text-muted">{{ store.fmtMs(r.duration_ms) }}</span>
            <span v-if="r.extracted" style="font-size:11px;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ JSON.stringify(r.extracted).slice(0,80) }}</span>
          </div>
        </div>
        <details v-if="store.detail.logs?.length"><summary>执行日志 ({{ store.detail.logs.length }})</summary>
          <pre class="log-block">{{ store.detail.logs.map(l => `${l.time} [${l.level}] ${l.msg}`).join('\n') }}</pre>
        </details>
        <div class="modal-actions"><button class="btn" @click="store.detail=null">关闭</button></div>
      </div>
    </div>

    <div v-if="store.creating" class="modal-overlay" @click.self="store.creating=false">
      <div class="modal" style="max-width:500px">
        <h3>新建任务 — 步骤 {{ store.wizardStep+1 }}/2</h3>
        <template v-if="store.wizardStep===0">
          <label>任务名称 <input v-model="store.newTask.name" class="input" style="width:100%" placeholder="输入任务名称" /></label>
          <label>并发数 <input v-model.number="store.newTask.exec_settings.concurrency" type="number" class="input" style="width:80px" min="1" max="20" /></label>
        </template>
        <template v-if="store.wizardStep===1">
          <label>提取配置 <select v-model="store.newTask.config_id" class="input" style="width:100%"><option value="">— 选择 —</option><option v-for="c in configs" :key="c.id" :value="c.id">{{ c.name }}</option></select></label>
          <label>模型 <select v-model="store.newTask.model_id" class="input" style="width:100%"><option value="">— 选择 —</option><option v-for="m in models" :key="m.id" :value="m.id">{{ m.name }}</option></select></label>
        </template>
        <div class="modal-actions">
          <button class="btn" v-if="store.wizardStep>0" @click="store.wizardStep--">上一步</button>
          <button class="btn" @click="store.creating=false">取消</button>
          <button v-if="store.wizardStep<1" class="btn btn-primary" @click="store.wizardStep++">下一步</button>
          <button v-else class="btn btn-primary" @click="store.create()" :disabled="!store.newTask.name">创建</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useTaskStore } from '../stores/tasks.js'
import { useAppStore } from '../stores/app.js'

const store = useTaskStore(); const app = useAppStore()
const confirmingDelete = ref(null); const configs = ref([]); const models = ref([])

onMounted(async () => { store.load(); store.loadStats()
  try { configs.value = await (await app.api('/api/v1/extraction/configs')).json() } catch(e){}
  try { models.value = await (await app.api('/api/v1/extraction/models')).json() } catch(e){} })

function statusColor(st) { const m={pending:'#9ca3af',running:'#3b82f6',paused:'#f59e0b',completed:'#10b981',failed:'#ef4444',cancelled:'#9ca3af',partial:'#f59e0b'}; return m[st]||'#9ca3af' }
function statusStyle(st) { const bg={pending:'#f3f4f6',running:'#eff6ff',completed:'#ecfdf5',failed:'#fef2f2',paused:'#fffbeb'},fg={pending:'#374151',running:'#3b82f6',completed:'#059669',failed:'#dc2626',paused:'#d97706'}; return {background:bg[st]||'#f3f4f6',color:fg[st]||'#374151'} }
function openCreate() { store.newTask.name=''; store.newTask.config_id=''; store.newTask.model_id=''; store.wizardStep=0; store.creating=true }
function openDetail(id) { store.loadDetail(id) }
function confirmDelete(t) { if(confirmingDelete.value===t.id){store.remove(t.id);confirmingDelete.value=null}else confirmingDelete.value=t.id }
</script>

<style scoped>
.tasks-view { display: flex; flex-direction: column; gap: 16px; }
.name-cell { font-weight: 500; max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.action-btns { display: flex; gap: 4px; }
.detail-modal { max-width: 800px !important; }
.detail-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; font-size: 13px; }
.results-list { max-height: 300px; overflow-y: auto; display: flex; flex-direction: column; gap: 4px; }
.result-item { display: flex; gap: 8px; align-items: center; padding: 4px 8px; background: var(--c-bg); border-radius: 4px; font-size: 12px; }
.log-block { background: var(--c-bg); padding: 8px; border-radius: 6px; font-size: 11px; max-height: 200px; overflow-y: auto; white-space: pre-wrap; }
details { margin-top: 12px; font-size: 12px; }
summary { cursor: pointer; color: var(--c-accent); }
</style>
