<template>
  <div class="settings-view">
    <div class="sub-tabs">
      <button v-for="t in subTabs" :key="t.key" class="sub-tab" :class="{ active: active === t.key }" @click="active = t.key; loadTab(t.key)">{{ t.label }}</button>
    </div>

    <!-- 告警通知 -->
    <div v-if="active === 'alerts'" class="tab-content">
      <div class="toolbar"><button class="btn btn-primary" @click="openAlertEdit(null)">+ 新建规则</button></div>
      <div class="card-grid">
        <div v-for="r in alertRules" :key="r.id" class="card">
          <div class="card-header">
            <span class="card-title">{{ r.name }}</span>
            <div class="card-actions">
              <button class="btn-sm" @click="openAlertEdit(r)">编辑</button>
              <button class="btn-sm" @click="toggleAlert(r)">{{ r.enabled ? '停用' : '启用' }}</button>
              <button class="btn-sm btn-danger" @click="delAlert(r)">删除</button>
            </div>
          </div>
          <div class="card-body">
            <span class="badge">{{ r.trigger_type }}</span>
            <span class="text-muted">→ {{ (r.channels || []).join(', ') || '未配置' }}</span>
          </div>
        </div>
      </div>
      <!-- Alert edit modal (simplified) -->
      <div v-if="alertEdit" class="modal-overlay" @click.self="alertEdit = null">
        <div class="modal">
          <h3>{{ alertEdit.id ? '编辑' : '新建' }}告警规则</h3>
          <label>名称 <input v-model="alertEdit.name" class="input" style="width:100%" /></label>
          <label>触发类型 <select v-model="alertEdit.trigger_type" class="input"><option value="task_completed">任务完成</option><option value="task_failed">任务失败</option><option value="cost_warn">成本预警</option></select></label>
          <div class="modal-actions">
            <button class="btn" @click="alertEdit = null">取消</button><button class="btn btn-primary" @click="saveAlert">保存</button>
          </div>
        </div>
      </div>
    </div>

    <!-- 成本管理 -->
    <div v-if="active === 'cost'" class="tab-content">
      <div class="toolbar"><button class="btn btn-primary" @click="openCostEdit(null)">+ 新建成本模型</button></div>
      <div class="card-grid">
        <div v-for="m in costModels" :key="m.identifier" class="card">
          <div><strong>{{ m.name }}</strong> <span class="badge">{{ m.pricing_mode }}</span></div>
          <div class="text-muted">¥{{ m.budget_limit || 0 }}/{{ m.budget_period || 'month' }}</div>
        </div>
      </div>
    </div>

    <!-- 审核管理 -->
    <div v-if="active === 'review'" class="tab-content">
      <div class="toolbar"><button class="btn btn-primary" @click="openReviewRuleEdit(null)">+ 新建审核规则</button></div>
      <div class="card-grid">
        <div v-for="r in reviewRules" :key="r.id" class="card">
          <span class="card-title">{{ r.name }}</span>
          <span class="badge">{{ r.trigger_mode }}</span>
          <span class="text-muted">审核员: {{ r.primary_auditor || '未指定' }}</span>
        </div>
      </div>
    </div>

    <!-- 调度策略 -->
    <div v-if="active === 'schedule'" class="tab-content">
      <div class="toolbar"><button class="btn btn-primary" @click="openSchedEdit(null)">+ 新建策略</button></div>
      <div class="card-grid">
        <div v-for="p in schedPolicies" :key="p.id" class="card">
          <span class="card-title">{{ p.name }}</span>
          <span class="badge">{{ p.policy_type }}</span>
          <span class="text-muted">{{ p.enabled ? '启用' : '停用' }}</span>
        </div>
      </div>
    </div>

    <!-- 权限管理 -->
    <div v-if="active === 'perm'" class="tab-content">
      <div class="toolbar"><button class="btn btn-primary" @click="openUserEdit(null)">+ 新建用户</button></div>
      <table><thead><tr><th>用户名</th><th>角色</th><th>昵称</th><th>操作</th></tr></thead>
        <tbody>
          <tr v-for="u in permUsers" :key="u.username">
            <td>{{ u.username }}</td><td>{{ u.role }}</td><td>{{ u.nickname }}</td>
            <td><button class="btn-sm" @click="openUserEdit(u)">编辑</button>
                <button class="btn-sm btn-danger" @click="delUser(u)">删除</button></td>
          </tr>
        </tbody>
      </table>
      <!-- User edit -->
      <div v-if="userEdit" class="modal-overlay" @click.self="userEdit = null">
        <div class="modal">
          <h3>{{ userEdit._isNew ? '新建' : '编辑' }}用户</h3>
          <label>用户名 <input v-model="userEdit.username" class="input" style="width:100%" :disabled="!userEdit._isNew" /></label>
          <label v-if="userEdit._isNew">密码 <input v-model="userEdit.password" type="password" class="input" style="width:100%" /></label>
          <label>角色 <select v-model="userEdit.role" class="input"><option value="admin">admin</option><option value="analyst">analyst</option><option value="editor">editor</option><option value="viewer">viewer</option></select></label>
          <label>昵称 <input v-model="userEdit.nickname" class="input" style="width:100%" /></label>
          <div class="modal-actions"><button class="btn" @click="userEdit = null">取消</button><button class="btn btn-primary" @click="saveUser">保存</button></div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'

const app = useAppStore()
const active = ref('alerts')
const subTabs = [
  { key: 'alerts', label: '告警通知' }, { key: 'cost', label: '成本管理' },
  { key: 'review', label: '审核管理' }, { key: 'schedule', label: '调度管理' },
  { key: 'perm', label: '权限管理' }
]

const alertRules = ref([]), alertEdit = ref(null)
const costModels = ref([]), costEdit = ref(null)
const reviewRules = ref([]), reviewEdit = ref(null)
const schedPolicies = ref([]), schedEdit = ref(null)
const permUsers = ref([]), userEdit = ref(null)

function loadTab(k) {
  if (k === 'alerts') loadAlerts()
  else if (k === 'cost') loadCost()
  else if (k === 'review') loadReview()
  else if (k === 'schedule') loadSched()
  else if (k === 'perm') loadPerm()
}

async function loadAlerts() {
  try { alertRules.value = await (await app.api('/api/v1/alerts/rules')).json() } catch (e) {}
}

async function openAlertEdit(r) {
  alertEdit.value = r ? { ...r } : { id: '', name: '', trigger_type: 'task_completed', enabled: true, channels: [] }
}

async function saveAlert() {
  const a = alertEdit.value
  const url = a.id ? `/api/v1/alerts/rules/${a.id}` : '/api/v1/alerts/rules'
  await app.api(url, { method: a.id ? 'PUT' : 'POST', body: a })
  alertEdit.value = null; loadAlerts()
}

async function toggleAlert(r) {
  r.enabled = !r.enabled
  await app.api(`/api/v1/alerts/rules/${r.id}`, { method: 'PUT', body: { enabled: r.enabled } })
  loadAlerts()
}

async function delAlert(r) {
  await app.api(`/api/v1/alerts/rules/${r.id}`, { method: 'DELETE' }); loadAlerts()
}

async function loadCost() {
  try { costModels.value = await (await app.api('/api/v1/cost/models')).json() } catch (e) {}
}

function openCostEdit(m) { costEdit.value = m ? { ...m } : { name: '', pricing_mode: 'token' } }

async function loadReview() {
  try { reviewRules.value = (await (await app.api('/api/v1/review/rules')).json()).rules || [] } catch (e) {}
}

function openReviewRuleEdit(r) { reviewEdit.value = r ? { ...r } : { name: '', trigger_mode: 'all' } }

async function loadSched() {
  try { schedPolicies.value = (await (await app.api('/api/v1/schedule/policies')).json()).policies || [] } catch (e) {}
}

function openSchedEdit(p) { schedEdit.value = p ? { ...p } : { name: '', policy_type: 'rate_limit', enabled: true } }

async function loadPerm() {
  try { permUsers.value = await (await app.api('/api/v1/admin/users')).json() } catch (e) {}
}

function openUserEdit(u) {
  userEdit.value = u ? { ...u, _isNew: false, password: '' } : { _isNew: true, username: '', password: '', role: 'analyst', nickname: '' }
}

async function saveUser() {
  const u = userEdit.value
  const url = u._isNew ? '/api/v1/admin/users' : `/api/v1/admin/users/${u.username}`
  await app.api(url, { method: u._isNew ? 'POST' : 'PUT', body: u })
  userEdit.value = null; loadPerm()
}

async function delUser(u) {
  if (!confirm(`确认删除用户「${u.username}」？`)) return
  await app.api(`/api/v1/admin/users/${u.username}`, { method: 'DELETE' }); loadPerm()
}

onMounted(() => loadAlerts())
</script>

<style scoped>
.settings-view { display: flex; flex-direction: column; gap: 16px; }
.sub-tabs { display: flex; gap: 0; border-bottom: 2px solid var(--c-border); }
.sub-tab { padding: 8px 16px; border: none; background: none; cursor: pointer; font-size: 13px; color: var(--c-text-muted); border-bottom: 2px solid transparent; margin-bottom: -2px; }
.sub-tab.active { color: #3b82f6; border-bottom-color: #3b82f6; }
.tab-content { display: flex; flex-direction: column; gap: 12px; }
.toolbar { display: flex; gap: 12px; align-items: center; }
.card-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 12px; }
.card { background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 10px; padding: 14px; display: flex; flex-direction: column; gap: 8px; }
.card-header { display: flex; justify-content: space-between; align-items: center; }
.card-title { font-weight: 600; font-size: 14px; }
.card-actions { display: flex; gap: 6px; }
.card-body { display: flex; gap: 8px; align-items: center; font-size: 12px; }
.badge { background: var(--c-bg-alt); padding: 2px 8px; border-radius: 4px; font-size: 11px; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th { text-align: left; padding: 8px 10px; border-bottom: 2px solid var(--c-border); font-size: 11px; color: var(--c-text-muted); }
td { padding: 6px 10px; border-bottom: 1px solid var(--c-border-light); }
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,.4); display: flex; align-items: center; justify-content: center; z-index: 100; }
.modal { background: var(--c-surface); border-radius: 12px; padding: 24px; max-width: 500px; width: 90%; display: flex; flex-direction: column; gap: 10px; }
.modal h3 { margin: 0; font-size: 16px; }
.modal-actions { display: flex; gap: 8px; justify-content: flex-end; }
.input { padding: 6px 10px; border: 1px solid var(--c-border); border-radius: 6px; font-size: 13px; background: var(--c-bg); color: var(--c-text); }
.btn { padding: 6px 14px; border: 1px solid var(--c-border); border-radius: 6px; cursor: pointer; font-size: 13px; background: var(--c-surface); color: var(--c-text); }
.btn-primary { background: #3b82f6; color: #fff; border-color: #3b82f6; }
.btn-sm { padding: 3px 8px; border: 1px solid var(--c-border); border-radius: 4px; cursor: pointer; font-size: 11px; background: var(--c-surface); }
.btn-danger { color: #ef4444; border-color: #ef4444; }
.text-muted { color: var(--c-text-muted); font-size: 12px; }
</style>
