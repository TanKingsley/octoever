<template>
  <div class="settings-view">
    <div class="main-header"><div><h2>系统设置</h2><p>告警通知 · 成本管理 · 审核规则 · 调度策略 · 权限管理</p></div></div>
    <div class="sub-tabs"><button v-for="t in subTabs" :key="t.key" class="sub-tab" :class="{active:active===t.key}" @click="active=t.key;loadTab(t.key)">{{t.label}}</button></div>

    <!-- 告警通知 -->
    <div v-if="active==='alerts'" class="tab-content">
      <div class="toolbar"><button class="btn btn-primary" @click="openAlertEdit(null)">＋ 新建规则</button></div>
      <div class="card-grid"><div v-for="r in alertRules" :key="r.id" class="card"><div class="card-header"><span class="card-title">{{r.name}}</span><div class="card-actions"><button class="btn-sm" @click="openAlertEdit(r)">编辑</button><button class="btn-sm" @click="toggleAlert(r)">{{r.enabled?'停用':'启用'}}</button><button class="btn-sm btn-danger" @click="delAlert(r)">删除</button></div></div><div class="card-body"><span class="badge">{{r.trigger_type}}</span><span class="text-muted">→ {{(r.channels||[]).join(',')||'未配置通知渠道'}}</span></div></div></div>
      <div v-if="alertEdit" class="modal-overlay" @click.self="alertEdit=null"><div class="modal"><h3>{{alertEdit.id?'编辑':'新建'}}告警规则</h3><label>名称 <input v-model="alertEdit.name" class="form-input" style="width:100%" /></label><label>触发类型 <select v-model="alertEdit.trigger_type" class="form-select"><option value="task_completed">任务完成</option><option value="task_failed">任务失败</option><option value="cost_warn">成本预警</option></select></label><label>通知渠道 <input v-model="alertEdit.channelsStr" class="form-input" style="width:100%" placeholder="webhook,email (逗号分隔)" /></label><div class="modal-actions"><button class="btn" @click="alertEdit=null">取消</button><button class="btn btn-primary" @click="saveAlert">保存</button></div></div></div>
    </div>

    <!-- 成本 -->
    <div v-if="active==='cost'" class="tab-content"><div class="toolbar"><span class="text-muted">共 {{costModels.length}} 个成本模型</span></div><div id="costChart" style="height:240px" v-if="costModels.length>0"></div><div class="card-grid"><div v-for="m in costModels" :key="m.identifier" class="card"><div style="font-weight:600">{{m.name}} <span class="badge">{{m.pricing_mode}}</span></div><div class="card-body"><span class="text-muted">预算: ¥{{m.budget_limit||0}}/{{m.budget_period||'month'}}</span><span class="text-muted" :style="{color:(m.budget_usage_pct||0)>80?'#ef4444':'#10b981'}">使用: {{m.budget_usage_pct||0}}%</span></div></div></div></div>

    <!-- 审核 -->
    <div v-if="active==='review'" class="tab-content"><div class="card-grid"><div v-for="r in reviewRules" :key="r.id" class="card"><span class="card-title">{{r.name}}</span><span class="badge">{{r.trigger_mode}}</span><span class="text-muted">审核员: {{r.primary_auditor||'未指定'}}</span></div></div></div>

    <!-- 调度 -->
    <div v-if="active==='schedule'" class="tab-content"><div class="card-grid"><div v-for="p in schedPolicies" :key="p.id" class="card"><span class="card-title">{{p.name}}</span><div class="card-body"><span class="badge">{{p.policy_type}}</span><span class="text-muted">{{p.enabled?'● 启用':'○ 停用'}}</span></div></div></div></div>

    <!-- 权限 -->
    <div v-if="active==='perm'" class="tab-content">
      <div class="toolbar"><button class="btn btn-primary" @click="openUserEdit(null)">＋ 新建用户</button></div>
      <div class="table-card"><div class="table-wrap"><table><thead><tr><th>用户名</th><th>角色</th><th>昵称</th><th>邮箱</th><th>操作</th></tr></thead><tbody><tr v-for="u in permUsers" :key="u.username"><td>{{u.username}}</td><td><span class="badge">{{u.role}}</span></td><td>{{u.nickname||'—'}}</td><td>{{u.email||'—'}}</td><td><button class="btn-sm" @click="openUserEdit(u)">编辑</button><button class="btn-sm btn-danger" @click="delUser(u)">删除</button></td></tr></tbody></table></div></div>
      <div v-if="userEdit" class="modal-overlay" @click.self="userEdit=null"><div class="modal"><h3>{{userEdit._isNew?'新建':'编辑'}}用户</h3><label>用户名 <input v-model="userEdit.username" class="form-input" style="width:100%" :disabled="!userEdit._isNew" /></label><label v-if="userEdit._isNew">密码 <input v-model="userEdit.password" type="password" class="form-input" style="width:100%" /></label><label>角色 <select v-model="userEdit.role" class="form-select"><option value="admin">admin</option><option value="analyst">analyst</option><option value="editor">editor</option><option value="viewer">viewer</option></select></label><label>昵称 <input v-model="userEdit.nickname" class="form-input" style="width:100%" /></label><label>邮箱 <input v-model="userEdit.email" class="form-input" style="width:100%" /></label><div class="modal-actions"><button class="btn" @click="userEdit=null">取消</button><button class="btn btn-primary" @click="saveUser">保存</button></div></div></div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'; import { useAppStore } from '../stores/app.js'
const app=useAppStore();const active=ref('alerts')
const subTabs=[{key:'alerts',label:'告警通知'},{key:'cost',label:'成本管理'},{key:'review',label:'审核管理'},{key:'schedule',label:'调度管理'},{key:'perm',label:'权限管理'}]
const alertRules=ref([]),alertEdit=ref(null),costModels=ref([]),reviewRules=ref([]),schedPolicies=ref([]),permUsers=ref([]),userEdit=ref(null)
function loadTab(k){if(k==='alerts')loadAlerts();else if(k==='cost')loadCost();else if(k==='review')loadReview();else if(k==='schedule')loadSched();else if(k==='perm')loadPerm()}
async function loadAlerts(){try{alertRules.value=await(await app.api('/api/v1/alerts/rules')).json()}catch(e){}}
function openAlertEdit(r){alertEdit.value=r?{...r,channelsStr:(r.channels||[]).join(',')}:{id:'',name:'',trigger_type:'task_completed',enabled:true,channels:[],channelsStr:''}}
async function saveAlert(){const a=alertEdit.value;a.channels=(a.channelsStr||'').split(',').map(s=>s.trim()).filter(Boolean);await app.api(a.id?`/api/v1/alerts/rules/${a.id}`:'/api/v1/alerts/rules',{method:a.id?'PUT':'POST',body:a});alertEdit.value=null;loadAlerts()}
async function toggleAlert(r){r.enabled=!r.enabled;await app.api(`/api/v1/alerts/rules/${r.id}`,{method:'PUT',body:{enabled:r.enabled}});loadAlerts()}
async function delAlert(r){await app.api(`/api/v1/alerts/rules/${r.id}`,{method:'DELETE'});loadAlerts()}
async function loadCost(){try{costModels.value=await(await app.api('/api/v1/cost/models')).json()}catch(e){};renderCostChart()}
function renderCostChart(){setTimeout(()=>{const el=document.getElementById('costChart');if(!el||!window.echarts||!costModels.value.length)return;const c=window.echarts.init(el);c.setOption({tooltip:{trigger:'axis'},legend:{data:['预算使用%'],bottom:0},grid:{top:10,left:40,right:20,bottom:30},xAxis:{type:'category',data:costModels.value.map(m=>m.name?.slice(0,10)||''),axisLabel:{fontSize:9,rotate:30}},yAxis:{type:'value',max:100,axisLabel:{fontSize:9,formatter:'{value}%'}},series:[{name:'预算使用%',type:'bar',data:costModels.value.map(m=>({value:m.budget_usage_pct||0,itemStyle:{color:(m.budget_usage_pct||0)>80?'#ef4444':'#3b82f6'}})),barMaxWidth:30}]})},300)}
async function loadReview(){try{reviewRules.value=((await(await app.api('/api/v1/review/rules')).json()).rules||[])}catch(e){}}
async function loadSched(){try{schedPolicies.value=((await(await app.api('/api/v1/schedule/policies')).json()).policies||[])}catch(e){}}
async function loadPerm(){try{permUsers.value=await(await app.api('/api/v1/admin/users')).json()}catch(e){}}
function openUserEdit(u){userEdit.value=u?{...u,_isNew:false,password:''}:{_isNew:true,username:'',password:'',role:'analyst',nickname:'',email:''}}
async function saveUser(){const u=userEdit.value;await app.api(u._isNew?'/api/v1/admin/users':`/api/v1/admin/users/${u.username}`,{method:u._isNew?'POST':'PUT',body:u});userEdit.value=null;loadPerm()}
async function delUser(u){if(!confirm(`确认删除「${u.username}」？`))return;await app.api(`/api/v1/admin/users/${u.username}`,{method:'DELETE'});loadPerm()}
onMounted(()=>loadAlerts())
</script>

<style scoped>
.settings-view { display: flex; flex-direction: column; gap: 14px; height: calc(100vh - 50px); overflow-y: auto; padding-bottom: 20px; }
.sub-tabs { display: flex; gap: 0; border-bottom: 2px solid var(--c-border); }
.sub-tab { padding: 8px 16px; border: none; background: none; cursor: pointer; font-size: 13px; color: var(--c-text-muted); border-bottom: 2px solid transparent; margin-bottom: -2px; transition: all .15s; }
.sub-tab:hover { color: var(--c-text); }
.sub-tab.active { color: var(--c-accent); border-bottom-color: var(--c-accent); font-weight: 600; }
.tab-content { display: flex; flex-direction: column; gap: 12px; }
.toolbar { display: flex; gap: 12px; align-items: center; }
.card-grid { display: grid; grid-template-columns: repeat(auto-fill,minmax(300px,1fr)); gap: 12px; }
.card { background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 10px; padding: 14px; display: flex; flex-direction: column; gap: 8px; }
.card-title { font-weight: 600; font-size: 14px; }
.card-actions { display: flex; gap: 6px; }
.card-body { display: flex; gap: 8px; align-items: center; font-size: 12px; }
.badge { background: var(--c-surface-alt); padding: 2px 8px; border-radius: 4px; font-size: 11px; }
.table-card { background: var(--c-surface); border-radius: 10px; overflow: hidden; border: 1px solid var(--c-border); }
</style>
