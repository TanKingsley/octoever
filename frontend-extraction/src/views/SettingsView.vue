<template>
<div class="settings-view">
  <div class="main-header"><div><h2>系统设置</h2><p>告警通知 · 成本管理 · 审核规则 · 调度策略 · 权限管理</p></div></div>
  <div class="main-body">
    <div class="sub-tabs"><button v-for="t in subTabs" :key="t.key" class="sub-tab" :class="{active:active===t.key}" @click="active=t.key;loadTab(t.key)">{{t.label}}</button></div>

    <!-- 告警通知 -->
    <div v-if="active==='alerts'" class="tab-content">
      <div style="display:flex;gap:12px;margin-bottom:12px"><button class="btn btn-primary" @click="openAlertEdit(null)">＋ 新建规则</button></div>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px">
        <div v-for="r in alertRules" :key="r.id" class="card"><div style="display:flex;justify-content:space-between;align-items:center"><span style="font-weight:600;font-size:14px">{{r.name}}</span><div style="display:flex;gap:6px"><button class="btn-sm" @click="openAlertEdit(r)">编辑</button><button class="btn-sm" @click="toggleAlert(r)">{{r.enabled?'停用':'启用'}}</button><button class="btn-sm btn-danger" @click="delAlert(r)">删除</button></div></div><div style="font-size:12px;color:var(--c-text-muted);margin-top:8px"><span class="badge">{{r.trigger_type}}</span> → {{(r.channels||[]).join(',')||'未配置'}}</div></div>
      </div>
    </div>

    <!-- 成本管理 -->
    <div v-if="active==='cost'" class="tab-content">
      <div id="costChart" style="height:240px" v-if="costModels.length"></div>
      <div style="display:flex;gap:12px;margin-bottom:12px"><button class="btn btn-primary" @click="openCostEdit(null)">＋ 新建成本模型</button></div>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px">
        <div v-for="m in costModels" :key="m.identifier" class="card" @click="openCostEdit(m)" style="cursor:pointer"><div style="font-weight:600">{{m.name}} <span class="badge">{{m.pricing_mode}}</span></div><div style="font-size:12px;color:var(--c-text-muted);margin-top:4px">预算: ¥{{m.budget_limit||0}}/{{m.budget_period||'month'}} · <span :style="{color:(m.budget_usage_pct||0)>80?'#ef4444':'#10b981'}">{{m.budget_usage_pct||0}}%</span></div></div>
      </div>
    </div>

    <!-- 审核管理 -->
    <div v-if="active==='review'" class="tab-content">
      <div style="display:flex;gap:12px;margin-bottom:12px"><button class="btn btn-primary" @click="openReviewRuleEdit(null)">＋ 新建规则</button></div>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px"><div v-for="r in reviewRules" :key="r.id" class="card"><span style="font-weight:600">{{r.name}}</span><div style="font-size:12px;color:var(--c-text-muted)"><span class="badge">{{r.trigger_mode}}</span> 审核员: {{r.primary_auditor||'未指定'}}</div></div></div>
    </div>

    <!-- 调度策略 -->
    <div v-if="active==='schedule'" class="tab-content">
      <div style="display:flex;gap:12px;margin-bottom:12px"><button class="btn btn-primary" @click="openSchedEdit(null)">＋ 新建策略</button></div>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px"><div v-for="p in schedPolicies" :key="p.id" class="card" @click="openSchedEdit(p)" style="cursor:pointer"><span style="font-weight:600">{{p.name}}</span><div style="font-size:12px;color:var(--c-text-muted)"><span class="badge">{{p.policy_type}}</span> {{p.enabled?'● 启用':'○ 停用'}}</div></div></div>
    </div>

    <!-- 权限管理 -->
    <div v-if="active==='perm'" class="tab-content">
      <div style="display:flex;gap:12px;margin-bottom:12px"><button class="btn btn-primary" @click="openUserEdit(null)">＋ 新建用户</button></div>
      <div class="table-wrap"><table><thead><tr><th>用户名</th><th>角色</th><th>昵称</th><th>邮箱</th><th>操作</th></tr></thead><tbody><tr v-for="u in permUsers" :key="u.username"><td>{{u.username}}</td><td><span class="badge">{{u.role}}</span></td><td>{{u.nickname||'—'}}</td><td>{{u.email||'—'}}</td><td><button class="btn-sm" @click="openUserEdit(u)">编辑</button><button class="btn-sm btn-danger" @click="delUser(u)">删除</button></td></tr></tbody></table></div>
    </div>

    <!-- 弹窗区域 -->
    <div v-if="alertEdit" class="modal-overlay" @click.self="alertEdit=null"><div class="modal-box" style="max-width:520px"><div class="modal-header"><h3>{{alertEdit.id?'编辑':'新建'}}告警规则</h3><button class="btn btn-ghost btn-sm" @click="alertEdit=null">✕</button></div><div class="modal-body"><div class="form-group"><label class="form-label">名称</label><input v-model="alertEdit.name" class="form-input"></div><div class="form-group"><label class="form-label">触发类型</label><select v-model="alertEdit.trigger_type" class="form-select"><option value="task_completed">任务完成</option><option value="task_failed">任务失败</option><option value="cost_warn">成本预警</option></select></div><div class="form-group"><label class="form-label">通知渠道</label><input v-model="alertEdit.channelsStr" class="form-input" placeholder="webhook,email (逗号分隔)"></div><div class="modal-actions"><button class="btn" @click="alertEdit=null">取消</button><button class="btn btn-primary" @click="saveAlert">保存</button></div></div></div></div>

    <div v-if="costEdit" class="modal-overlay" @click.self="costEdit=null"><div class="modal-box" style="max-width:560px"><div class="modal-header"><h3>{{costEdit.identifier?'编辑':'新建'}}成本模型</h3><button class="btn btn-ghost btn-sm" @click="costEdit=null">✕</button></div><div class="modal-body"><div class="form-group"><label class="form-label">名称</label><input v-model="costEdit.name" class="form-input"></div><div class="form-row"><div class="form-group"><label class="form-label">计费模式</label><select v-model="costEdit.pricing_mode" class="form-select"><option value="token">Token</option><option value="token_media">Token+多媒体</option><option value="request">按请求</option><option value="duration">按时长</option><option value="periodic">周期定额</option></select></div><div class="form-group"><label class="form-label">预算周期</label><select v-model="costEdit.budget_period" class="form-select"><option value="daily">每天</option><option value="weekly">每周</option><option value="monthly">每月</option></select></div></div><div class="form-row"><div class="form-group"><label class="form-label">预算上限(¥)</label><input v-model.number="costEdit.budget_limit" type="number" class="form-input"></div><div class="form-group"><label class="form-label">Input Price(/1M tokens)</label><input v-model.number="costEdit.input_price" type="number" class="form-input" step="0.01"></div></div><div class="modal-actions"><button class="btn" @click="costEdit=null">取消</button><button class="btn btn-primary" @click="saveCost">保存</button></div></div></div></div>

    <div v-if="reviewEdit" class="modal-overlay" @click.self="reviewEdit=null"><div class="modal-box" style="max-width:500px"><div class="modal-header"><h3>{{reviewEdit.id?'编辑':'新建'}}审核规则</h3><button class="btn btn-ghost btn-sm" @click="reviewEdit=null">✕</button></div><div class="modal-body"><div class="form-group"><label class="form-label">名称</label><input v-model="reviewEdit.name" class="form-input"></div><div class="form-group"><label class="form-label">触发模式</label><select v-model="reviewEdit.trigger_mode" class="form-select"><option value="all">全部</option><option value="any">任一</option><option value="none">手动</option></select></div><div class="form-group"><label class="form-label">审核员</label><input v-model="reviewEdit.primary_auditor" class="form-input" placeholder="输入用户名"></div><div class="modal-actions"><button class="btn" @click="reviewEdit=null">取消</button><button class="btn btn-primary" @click="saveReview">保存</button></div></div></div></div>

    <div v-if="schedEdit" class="modal-overlay" @click.self="schedEdit=null"><div class="modal-box" style="max-width:500px"><div class="modal-header"><h3>{{schedEdit.id?'编辑':'新建'}}调度策略</h3><button class="btn btn-ghost btn-sm" @click="schedEdit=null">✕</button></div><div class="modal-body"><div class="form-group"><label class="form-label">名称</label><input v-model="schedEdit.name" class="form-input"></div><div class="form-group"><label class="form-label">策略类型</label><select v-model="schedEdit.policy_type" class="form-select"><option value="rate_limit">限流</option><option value="priority">优先级</option><option value="task_chain">任务链</option></select></div><div class="form-group"><label class="form-label">最大并发</label><input v-model.number="schedEdit.config.max_concurrent" type="number" class="form-input"></div><div class="modal-actions"><button class="btn" @click="schedEdit=null">取消</button><button class="btn btn-primary" @click="saveSched">保存</button></div></div></div></div>

    <div v-if="userEdit" class="modal-overlay" @click.self="userEdit=null"><div class="modal-box" style="max-width:440px"><div class="modal-header"><h3>{{userEdit._isNew?'新建':'编辑'}}用户</h3><button class="btn btn-ghost btn-sm" @click="userEdit=null">✕</button></div><div class="modal-body"><div class="form-group"><label class="form-label">用户名</label><input v-model="userEdit.username" class="form-input" :disabled="!userEdit._isNew"></div><div class="form-group" v-if="userEdit._isNew"><label class="form-label">密码</label><input v-model="userEdit.password" type="password" class="form-input"></div><div class="form-group"><label class="form-label">角色</label><select v-model="userEdit.role" class="form-select"><option value="admin">admin</option><option value="analyst">analyst</option><option value="editor">editor</option><option value="viewer">viewer</option></select></div><div class="form-group"><label class="form-label">昵称</label><input v-model="userEdit.nickname" class="form-input"></div><div class="form-group"><label class="form-label">邮箱</label><input v-model="userEdit.email" class="form-input"></div><div class="modal-actions"><button class="btn" @click="userEdit=null">取消</button><button class="btn btn-primary" @click="saveUser">保存</button></div></div></div></div>
  </div>
</div>
</template>

<script setup>
import { ref, onMounted } from 'vue'; import { useAppStore } from '../stores/app.js'
const app=useAppStore();const active=ref('alerts')
const subTabs=[{key:'alerts',label:'告警通知'},{key:'cost',label:'成本管理'},{key:'review',label:'审核管理'},{key:'schedule',label:'调度管理'},{key:'perm',label:'权限管理'}]
const alertRules=ref([]),alertEdit=ref(null),costModels=ref([]),costEdit=ref(null),reviewRules=ref([]),reviewEdit=ref(null),schedPolicies=ref([]),schedEdit=ref(null),permUsers=ref([]),userEdit=ref(null)
function loadTab(k){if(k==='alerts')loadAlerts();else if(k==='cost')loadCost();else if(k==='review')loadReview();else if(k==='schedule')loadSched();else if(k==='perm')loadPerm()}
async function loadAlerts(){try{alertRules.value=await(await app.api('/api/v1/alerts/rules')).json();const cr=await app.api('/api/v1/alerts/channels');const channels=(await cr.json()).channels||[];alertRules.value.forEach(r=>{if(!r.channels||!r.channels.length)r.channels=channels.filter(c=>c.enabled).map(c=>c.type)})}catch(e){}}
function openAlertEdit(r){alertEdit.value=r?{...r,channelsStr:(r.channels||[]).join(',')}:{id:'',name:'',trigger_type:'task_completed',enabled:true,channels:[],channelsStr:''}}
async function saveAlert(){const a=alertEdit.value;a.channels=(a.channelsStr||'').split(',').map(s=>s.trim()).filter(Boolean);await app.api(a.id?`/api/v1/alerts/rules/${a.id}`:'/api/v1/alerts/rules',{method:a.id?'PUT':'POST',body:a});alertEdit.value=null;loadAlerts()}
async function toggleAlert(r){r.enabled=!r.enabled;await app.api(`/api/v1/alerts/rules/${r.id}`,{method:'PUT',body:{enabled:r.enabled}});loadAlerts()}
async function delAlert(r){await app.api(`/api/v1/alerts/rules/${r.id}`,{method:'DELETE'});loadAlerts()}
async function loadCost(){try{costModels.value=await(await app.api('/api/v1/cost/models')).json()}catch(e){};setTimeout(renderChart,300)}
function openCostEdit(m){costEdit.value=m?{...m,pricing_mode:m.pricing_mode||'token',budget_period:m.budget_period||'monthly',budget_limit:m.budget_limit||0,input_price:m.input_price||0}:{identifier:'',name:'',pricing_mode:'token',budget_period:'monthly',budget_limit:0,input_price:0}}
async function saveCost(){const c=costEdit.value;await app.api(c.identifier?`/api/v1/cost/models/${c.identifier}`:'/api/v1/cost/models',{method:c.identifier?'PUT':'POST',body:c});costEdit.value=null;loadCost()}
function renderChart(){const el=document.getElementById('costChart');if(!el||!window.echarts||!costModels.value.length)return;const c=window.echarts.init(el);c.setOption({tooltip:{trigger:'axis'},grid:{top:10,left:40,right:20,bottom:30},xAxis:{type:'category',data:costModels.value.map(m=>m.name?.slice(0,12)||''),axisLabel:{fontSize:9}},yAxis:{type:'value',max:100,axisLabel:{fontSize:9,formatter:'{value}%'}},series:[{type:'bar',data:costModels.value.map(m=>({value:m.budget_usage_pct||0,itemStyle:{color:(m.budget_usage_pct||0)>80?'#ef4444':'#3b82f6'}})),barMaxWidth:30}]})}
async function loadReview(){try{reviewRules.value=((await(await app.api('/api/v1/review/rules')).json()).rules||[]);const ar=await app.api('/api/v1/review/auditors');reviewRules.value.forEach(r=>{if(!r.primary_auditor){const auditors=((await ar.json()).auditors||[]);if(auditors.length)r.primary_auditor=auditors[0].username}})}catch(e){}}
function openReviewRuleEdit(r){reviewEdit.value=r?{...r}:{id:'',name:'',trigger_mode:'all',primary_auditor:'',enabled:true}}
async function saveReview(){const r=reviewEdit.value;await app.api(r.id?`/api/v1/review/rules/${r.id}`:'/api/v1/review/rules',{method:r.id?'PUT':'POST',body:r});reviewEdit.value=null;loadReview()}
async function loadSched(){try{schedPolicies.value=((await(await app.api('/api/v1/schedule/policies')).json()).policies||[])}catch(e){}}
function openSchedEdit(p){schedEdit.value=p?{...p,config:{...p.config||{},max_concurrent:p.config?.max_concurrent||5}}:{id:'',name:'',policy_type:'rate_limit',enabled:true,config:{max_concurrent:5}}}
async function saveSched(){const p=schedEdit.value;await app.api(p.id?`/api/v1/schedule/policies/${p.id}`:'/api/v1/schedule/policies',{method:p.id?'PUT':'POST',body:p});schedEdit.value=null;loadSched()}
async function loadPerm(){try{permUsers.value=await(await app.api('/api/v1/admin/users')).json()}catch(e){}}
function openUserEdit(u){userEdit.value=u?{...u,_isNew:false,password:''}:{_isNew:true,username:'',password:'',role:'analyst',nickname:'',email:''}}
async function saveUser(){const u=userEdit.value;await app.api(u._isNew?'/api/v1/admin/users':`/api/v1/admin/users/${u.username}`,{method:u._isNew?'POST':'PUT',body:u});userEdit.value=null;loadPerm()}
async function delUser(u){if(!confirm(`确认删除「${u.username}」？`))return;await app.api(`/api/v1/admin/users/${u.username}`,{method:'DELETE'});loadPerm()}
onMounted(()=>loadAlerts())
</script>
<style scoped>
.settings-view{display:flex;flex-direction:column}.main-body{padding:16px 24px 20px}.tab-content{display:flex;flex-direction:column;gap:12px}
</style>
