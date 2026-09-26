<template>
  <div class="tab-content">
    <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:14px;"><div><h2>调度管理</h2><p>配置任务优先级与并发限流策略</p></div><button class="tool-btn tool-btn-primary" @click="openSchedEdit(null)">新增策略</button></div>
    <div class="stat-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:16px;">
      <div class="stat-card" style="background:linear-gradient(135deg,#eff6ff,#dbeafe);box-shadow:0 8px 24px -4px rgba(59,130,246,.2);border-left:4px solid #3b82f6;"><div class="stat-val" style="color:#2563eb;">{{schedStats.running||0}}</div><div class="stat-lbl">运行中</div></div>
      <div class="stat-card" style="background:linear-gradient(135deg,#fff7ed,#fef3c7);box-shadow:0 8px 24px -4px rgba(249,115,22,.2);border-left:4px solid #f59e0b;"><div class="stat-val" style="color:#d97706;">{{schedStats.queued||0}}</div><div class="stat-lbl">排队中</div></div>
      <div class="stat-card" style="background:linear-gradient(135deg,#f5fdf9,#e6f9f0,#d1f5e3);box-shadow:0 8px 24px -4px rgba(16,185,129,.25);border-left:4px solid #6ee7b7;"><div class="stat-val" style="color:#10b981;">{{schedStats.completed_today||0}}</div><div class="stat-lbl">今日完成</div></div>
      <div class="stat-card" style="background:linear-gradient(135deg,#f5f3ff,#ede9fe,#ddd6fe);box-shadow:0 8px 24px -4px rgba(139,92,246,.2);border-left:4px solid #a78bfa;"><div class="stat-val" style="color:#7c3aed;">{{schedStats.utilization||0}}%</div><div class="stat-lbl">资源利用率</div></div>
    </div>
    <div style="display:flex;border-bottom:2px solid var(--c-border-light);margin-bottom:12px;">
      <div v-for="st in [{k:'policies',l:'调度策略'},{k:'monitor',l:'资源监控'}]" :key="st.k" @click="schedTab=st.k;if(st.k==='monitor'){_delay(renderSchedTrend,300)}" style="padding:8px 16px;cursor:pointer;font-size:13px;font-weight:500;" :style="{color:schedTab===st.k?'var(--c-accent)':'var(--c-text-secondary)',borderBottom:schedTab===st.k?'2px solid var(--c-accent)':'2px solid transparent'}">{{st.l}}</div>
    </div>
    <!-- 调度策略 Tab -->
    <div v-if="schedTab==='policies'" class="card fill" style="overflow:hidden;">
      <div class="btn-group" style="padding:8px 12px;border-bottom:1px solid var(--c-border-light);"><select v-model="spFilter" @change="spPage=1" style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:120px;"><option value="">全部类型</option><option value="priority">优先级</option><option value="rate_limit">限流</option></select><select v-model="spStatusFilter" @change="spPage=1" style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:100px;"><option value="">全部状态</option><option value="enabled">启用</option><option value="disabled">停用</option></select><input v-model="spSearch" @input="spPage=1" placeholder="搜索策略..." style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:150px;"></div>
      <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table><thead><tr><th style="width:30px;"></th><th>策略名称</th><th>类型</th><th>配置摘要</th><th>状态</th><th style="width:130px;">操作</th></tr></thead><tbody>
        <tr v-for="p in pagedSchedPolicies" :key="p.id" style="height:34px;" :style="{opacity:p.enabled?'1':'.5'}"><td><input type="checkbox" :value="p.id" v-model="spSelectedIds" style="width:13px;height:13px;"></td><td style="font-weight:500;font-size:12px;">{{p.name}}</td><td style="font-size:11px;">{{spTypeLabel(p.policy_type)}}</td><td style="font-size:11px;color:var(--c-text-muted);">{{spSummary(p)}}</td><td><span :style="{color:p.enabled?'#10b981':'#d1d5db'}">● {{p.enabled?'启用':'停用'}}</span></td><td><div class="btn-group"><button class="btn btn-xs btn-icon hover-blue" @click="openSchedEdit(p)" title="编辑" v-html="app.icons.edit"></button><button class="btn btn-xs btn-icon" @click="toggleSchedPolicy(p)" :class="p.enabled?'hover-orange':'hover-green'" :title="p.enabled?'停用':'启用'" v-html="p.enabled?app.icons.pause:app.icons.play"></button><button class="btn btn-xs btn-icon hover-red" v-if="!p.enabled" @click="deleteSchedPolicy(p)" title="删除" v-html="app.icons.trash"></button></div></td></tr>
      </tbody></table></div>
      <div v-if="schedPolicies.length===0" style="text-align:center;padding:40px;color:var(--c-text-muted);">暂无调度策略</div>
    </div>
    <!-- 资源监控 Tab -->
    <div v-if="schedTab==='monitor'" class="card" style="overflow:hidden;flex:1;display:flex;flex-direction:column;">
      <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:12px;padding:16px 20px;">
        <div style="text-align:center;padding:12px;background:#eff6ff;border-radius:8px;"><div style="font-size:22px;font-weight:700;color:#3b82f6;">{{schedStats.running||0}}</div><div style="font-size:10px;color:var(--c-text-muted);">运行中任务</div></div>
        <div style="text-align:center;padding:12px;background:#fffbeb;border-radius:8px;"><div style="font-size:22px;font-weight:700;color:#d97706;">{{schedStats.queued||0}}</div><div style="font-size:10px;color:var(--c-text-muted);">排队中任务</div></div>
        <div style="text-align:center;padding:12px;background:#f0fdf4;border-radius:8px;"><div style="font-size:22px;font-weight:700;color:#10b981;">{{schedStats.completed_today||0}}</div><div style="font-size:10px;color:var(--c-text-muted);">今日完成</div></div>
        <div style="text-align:center;padding:12px;background:#f5f3ff;border-radius:8px;"><div style="font-size:22px;font-weight:700;color:#8b5cf6;">{{allTasks.filter(t=>t.status==='running').length}}</div><div style="font-size:10px;color:var(--c-text-muted);">活跃任务数</div></div>
      </div>
      <div style="flex:1;min-height:0;overflow-y:auto;padding:0 20px 16px;">
        <div style="font-weight:600;font-size:12px;margin-bottom:8px;">24小时执行趋势</div>
        <div id="schedTrendChart" style="width:100%;height:180px;"></div>
        <div style="font-weight:600;font-size:12px;margin:14px 0 8px;">用户资源使用</div>
        <div id="schedUserChart" style="width:100%;height:200px;"></div>
      </div>
    </div>
    <!-- 调度策略编辑 Modal -->
    <div v-if="schedEdit" class="modal-overlay" @click.self="schedEdit=null"><div class="modal-box" style="max-width:560px"><div class="modal-header"><h3>{{schedEdit.id?'编辑':'新建'}}调度策略</h3><button class="btn btn-ghost btn-sm" @click="schedEdit=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div><div class="modal-body">
      <div class="form-group"><label class="form-label">策略名称 <span style="color:var(--c-danger);">*</span></label><input class="form-input" v-model="schedEdit.name" maxlength="64" placeholder="例：通用限流策略"></div>
      <div class="form-row"><div class="form-group"><label class="form-label">策略类型</label><select class="form-select" v-model="schedEdit.policy_type"><option value="rate_limit">限流策略</option></select></div><div class="form-group"><label class="form-label">状态</label><select class="form-select" v-model="schedEdit.enabled"><option :value="true">● 启用</option><option :value="false">○ 停用</option></select></div></div>
      <div v-if="schedEdit.policy_type==='rate_limit'">
        <div class="form-row"><div class="form-group"><label class="form-label">最大并发数 <span style="color:var(--c-danger);">*</span></label><input class="form-input" type="number" v-model.number="schedEdit.config.max_concurrent" min="1"></div><div class="form-group"><label class="form-label">单用户上限</label><input class="form-input" type="number" v-model.number="schedEdit.config.per_user_max" min="0" placeholder="0=不限"></div></div>
        <div class="form-row"><div class="form-group"><label class="form-label">超限处理</label><select class="form-select" v-model="schedEdit.config.overflow"><option value="queue">排队等待</option><option value="reject">拒绝执行</option><option value="degrade">降级执行</option></select></div><div class="form-group"><label class="form-label">预留槽位</label><input class="form-input" type="number" v-model.number="schedEdit.config.reserved_slots" min="0"></div></div>
      </div>
      <div class="modal-footer" style="display:flex;justify-content:flex-end;gap:8px;"><button class="btn btn-sm" @click="schedEdit=null">取消</button><button class="tool-btn tool-btn-primary" @click="saveSched">保存</button></div>
    </div></div></div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onUnmounted } from 'vue'
import { useAppStore } from '../stores/app.js'
// ⛔ 别改回静态 `import * as echarts from 'echarts'`（1MB 会进入口 chunk）。见 lib/echarts.js。
import { loadEcharts } from '../lib/echarts.js'

const app = useAppStore()
const schedPolicies = ref([]); const schedEdit = ref(null); const schedTab = ref('policies')
const schedStats = ref({ running: 0, queued: 0, completed_today: 0, utilization: 0, max_concurrent: 10 })
const spFilter = ref(''); const spStatusFilter = ref(''); const spSearch = ref(''); const spPage = ref(1); const spSelectedIds = ref([])
const allTasks = ref([])

const filteredSched = computed(() => {
  let l = schedPolicies.value
  if (spFilter.value) l = l.filter(p => p.policy_type === spFilter.value)
  if (spStatusFilter.value === 'enabled') l = l.filter(p => p.enabled)
  if (spStatusFilter.value === 'disabled') l = l.filter(p => !p.enabled)
  if (spSearch.value) l = l.filter(p => p.name.toLowerCase().includes(spSearch.value.toLowerCase()))
  return l
})
const pagedSchedPolicies = computed(() => { const s = (spPage.value - 1) * 10; return filteredSched.value.slice(s, s + 10) })

function _delay(fn, ms) { setTimeout(fn, ms) }
function spTypeLabel(t) { const m = { rate_limit: '限流', priority: '优先级' }; return m[t] || t }
function spSummary(p) { const c = p.config || {}; if (p.policy_type === 'rate_limit') return '最大' + (c.max_concurrent || 5) + '并发 · ' + (c.overflow === 'queue' ? '排队' : c.overflow === 'reject' ? '拒绝' : '降级'); return '—' }

async function loadSched() {
  try { schedPolicies.value = ((await (await app.api('/api/v1/schedule/policies')).json()).policies || []); const sr = await app.api('/api/v1/schedule/stats'); schedStats.value = await sr.json() } catch (e) {}
  try { const tr = await app.api('/api/v1/extraction/tasks?days=1&limit=999'); allTasks.value = ((await tr.json()).tasks || []) } catch (e) {}
  if (schedTab.value === 'monitor') _delay(renderSchedTrend, 300)
}
function openSchedEdit(p) { schedEdit.value = p ? reactive(JSON.parse(JSON.stringify(p))) : reactive({ id: '', name: '', policy_type: 'rate_limit', enabled: true, config: { max_concurrent: 5, per_user_max: 0, overflow: 'queue', reserved_slots: 0 } }) }
/* 写操作：失败弹 error。开关类是**乐观更新**（先翻 UI、失败再翻回来）⇒ 回滚时必须说一句话，
   否则 UI 悄悄弹回去、用户以为是鼠标点歪了。 */
async function saveSched() { const p = schedEdit.value; const isNew = !p.id; try { await app.api(isNew ? '/api/v1/schedule/policies' : '/api/v1/schedule/policies/' + p.id, { method: isNew ? 'POST' : 'PUT', body: p }); schedEdit.value = null; loadSched() } catch (e) { app.t(e.message || '保存策略失败', 'error') } }
async function toggleSchedPolicy(p) { p.enabled = !p.enabled; try { await app.api('/api/v1/schedule/policies/' + p.id, { method: 'PUT', body: { enabled: p.enabled } }) } catch (e) { p.enabled = !p.enabled; app.t(e.message || '启停策略失败', 'error') } }
async function deleteSchedPolicy(p) { try { await app.api('/api/v1/schedule/policies/' + p.id, { method: 'DELETE' }); loadSched() } catch (e) { app.t(e.message || '删除策略失败', 'error') } }

let _schedChartInstances = []
function _disposeSchedCharts() { _schedChartInstances.forEach(c => { try { c.dispose() } catch (e) {} }); _schedChartInstances = [] }
async function renderSchedTrend() {
  _disposeSchedCharts(); const tasks = allTasks.value; if (!tasks || !tasks.length) return
  let echarts; try { echarts = await loadEcharts() } catch (e) { return }  // 图表是装饰性的，拉不到就静默不出图
  // ⚠️ 两个 `getElementById` 必须在 await **之后**：等待期间组件可能已卸载，元素随之消失。
  const el1 = document.getElementById('schedTrendChart'); if (el1) {
    const hourMap = {}; for (let i = 0; i < 24; i++) hourMap[i] = 0
    tasks.forEach(t => { try { const h = new Date(t.created_at).getHours(); if (h >= 0 && h < 24) hourMap[h]++ } catch (e) {} })
    const hours = [], vals = []; for (let i = 0; i < 24; i++) { hours.push(i + '时'); vals.push(hourMap[i]) }
    const c1 = echarts.init(el1); _schedChartInstances.push(c1)
    c1.setOption({ tooltip: { trigger: 'axis' }, grid: { top: 8, left: 44, right: 14, bottom: 22 }, xAxis: { type: 'category', data: hours, axisLabel: { fontSize: 9 } }, yAxis: { type: 'value', minInterval: 1, axisLabel: { fontSize: 9 }, splitLine: { lineStyle: { color: '#f3f4f6' } } }, series: [{ type: 'line', data: vals, smooth: true, itemStyle: { color: '#3b82f6' }, lineStyle: { width: 2 }, symbol: 'circle', symbolSize: 4, areaStyle: { color: 'rgba(59,130,246,.08)' } }] })
  }
  const el2 = document.getElementById('schedUserChart'); if (el2) {
    const userMap = {}; tasks.forEach(t => { const u = t.created_by || t.username || 'unknown'; if (!userMap[u]) { userMap[u] = {}; for (let i = 0; i < 24; i++) userMap[u][i] = 0 } try { const h = new Date(t.created_at).getHours(); if (h >= 0 && h < 24) userMap[u][h]++ } catch (e) {} })
    const users = Object.keys(userMap); const colors = ['#3b82f6', '#10b981', '#f59e0b', '#ef4444', '#8b5cf6', '#06b6d4', '#ec4899', '#84cc16']
    const series = users.map((u, i) => ({ name: u, type: 'line', data: Object.values(userMap[u]), smooth: true, symbol: 'circle', symbolSize: 3, lineStyle: { width: 1.5 }, itemStyle: { color: colors[i % colors.length] } }))
    const hours = []; for (let i = 0; i < 24; i++) hours.push(i + '时')
    const c2 = echarts.init(el2); _schedChartInstances.push(c2)
    c2.setOption({ tooltip: { trigger: 'axis' }, legend: { type: 'scroll', bottom: 0, textStyle: { fontSize: 9 }, itemWidth: 12, itemHeight: 8 }, grid: { top: 8, left: 44, right: 14, bottom: 36 }, xAxis: { type: 'category', data: hours, axisLabel: { fontSize: 9 } }, yAxis: { type: 'value', minInterval: 1, axisLabel: { fontSize: 9 }, splitLine: { lineStyle: { color: '#f3f4f6' } } }, series })
  }
}

onUnmounted(() => { _disposeSchedCharts() })

defineExpose({ loadSched })
</script>

<style scoped>
.tab-content{display:flex;flex-direction:column;flex:1;min-height:0;gap:12px}
h2{font-size:20px;font-weight:700;margin:0}
h2+p{font-size:12px;color:var(--c-text-muted);margin:4px 0 0}
</style>
