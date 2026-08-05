<template>
<div class="settings-view">
  <div class="main-header"><div><h2>系统设置</h2><p>告警通知 · 成本管理 · 审核规则 · 调度策略 · 权限管理</p></div></div>
  <div class="main-body">
    <div class="sub-tabs"><button v-for="t in subTabs" :key="t.key" class="sub-tab" :class="{active:active===t.key}" @click="active=t.key;loadTab(t.key)">{{t.label}}</button></div>

    <!-- ══ 告警通知 ══ -->
    <div v-if="active==='alerts'" class="tab-content">
      <div style="display:flex;gap:8px;margin-bottom:12px;flex-wrap:wrap;align-items:center">
        <button class="btn btn-primary" @click="openAlertEdit(null)">＋ 新建规则</button>
        <button class="btn" @click="alertSubTab='channels'">📡 通知渠道</button>
        <button class="btn" @click="alertSubTab='history'">📋 推送历史</button>
      </div>
      <div v-if="alertSubTab==='rules'&&!alertRules.length" style="flex:1;min-height:360px"><alert-history-toggle></alert-history-toggle></div>
      <div v-if="alertSubTab==='rules'&&alertRules.length" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px">
        <div v-for="r in alertRules" :key="r.id" class="card"><div style="display:flex;justify-content:space-between"><span style="font-weight:600;font-size:14px">{{r.name}}</span><div style="display:flex;gap:4px"><button class="btn-sm" @click="openAlertEdit(r)">编辑</button><button class="btn-sm" @click="toggleAlert(r)">{{r.enabled?'停用':'启用'}}</button><button class="btn-sm btn-danger" @click="delAlert(r)">删除</button></div></div><div style="font-size:12px;color:var(--c-text-muted);margin-top:6px"><span class="badge">{{r.trigger_type}}</span> → {{(r.channels||[]).join(',')||'未配置'}}</div></div>
      </div>
      <!-- 渠道管理 -->
      <div v-if="alertSubTab==='channels'">
        <div style="margin-bottom:8px"><button class="btn btn-sm btn-primary" @click="openChanEdit(null)">＋ 添加渠道</button></div>
        <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:10px"><div v-for="c in alertChannels" :key="c.type" class="card"><div style="display:flex;justify-content:space-between"><span style="font-weight:600">{{c.type}}</span><span class="badge" :style="{background:c.enabled?'#ecfdf5':'#f3f4f6',color:c.enabled?'#059669':'#9ca3af'}">{{c.enabled?'启用':'停用'}}</span></div><div style="font-size:11px;color:var(--c-text-muted);margin-top:4px;overflow:hidden;text-overflow:ellipsis">{{c.webhook_url||c.email||'—'}}</div><div style="display:flex;gap:4px;margin-top:8px"><button class="btn-sm" @click="openChanEdit(c)">编辑</button><button class="btn-sm btn-danger" @click="delChan(c.type)">删除</button></div></div></div>
      </div>
      <!-- 历史 -->
      <div v-if="alertSubTab==='history'" style="text-align:center;padding:30px;color:var(--c-text-muted)">推送历史 — 可通过 API 查询</div>
    </div>

    <!-- ══ 成本管理 ══ -->
    <div v-if="active==='cost'" class="tab-content">
      <div style="display:flex;gap:8px;margin-bottom:12px"><button class="btn btn-primary" @click="openCostEdit(null)">＋ 新建成本模型</button><button class="btn" @click="costSubTab='records'">📊 调用记录</button></div>
      <div v-if="costSubTab==='models'">
        <cost-octopus v-if="!costModels.length"></cost-octopus>
        <div id="costChart" style="height:240px" v-if="costModels.length"></div>
        <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px;margin-top:12px"><div v-for="m in costModels" :key="m.identifier" class="card" @click="openCostEdit(m)" style="cursor:pointer"><div style="font-weight:600">{{m.name}} <span class="badge">{{m.pricing_mode}}</span></div><div style="font-size:12px;color:var(--c-text-muted);margin-top:4px">预算: ¥{{m.budget_limit||0}}/{{m.budget_period||'month'}} · <span :style="{color:(m.budget_usage_pct||0)>80?'#ef4444':'#10b981'}">{{m.budget_usage_pct||0}}%</span></div></div></div>
      </div>
      <div v-if="costSubTab==='records'" style="text-align:center;padding:30px;color:var(--c-text-muted)">调用记录 — 可通过 API 查询</div>
    </div>

    <!-- ══ 审核管理 ══ -->
    <div v-if="active==='review'" class="tab-content">
      <div style="display:flex;gap:8px;margin-bottom:12px"><button class="btn btn-primary" @click="openReviewRuleEdit(null)">＋ 新建规则</button><button class="btn" @click="reviewSubTab='auditors'">👤 审核员</button></div>
      <div v-if="reviewSubTab==='rules'" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px"><div v-for="r in reviewRules" :key="r.id" class="card" @click="openReviewRuleEdit(r)" style="cursor:pointer"><span style="font-weight:600">{{r.name}}</span><div style="font-size:12px;color:var(--c-text-muted);margin-top:4px"><span class="badge">{{r.trigger_mode}}</span> 审核员: {{r.primary_auditor||'未指定'}}</div></div></div>
      <div v-if="reviewSubTab==='auditors'">
        <div style="margin-bottom:8px"><button class="btn btn-sm btn-primary" @click="openAuditorEdit(null)">＋ 添加审核员</button></div>
        <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:10px"><div v-for="a in reviewAuditors" :key="a.username" class="card"><div style="font-weight:600">{{a.username}}</div><div style="font-size:11px;color:var(--c-text-muted)">{{a.email||'—'}}</div><div style="display:flex;gap:4px;margin-top:6px"><button class="btn-sm" @click="openAuditorEdit(a)">编辑</button><button class="btn-sm btn-danger" @click="delAuditor(a.username)">删除</button></div></div></div>
      </div>
    </div>

    <!-- ══ 调度策略 ══ -->
    <div v-if="active==='schedule'" class="tab-content">
      <div style="display:flex;gap:8px;margin-bottom:12px"><button class="btn btn-primary" @click="openSchedEdit(null)">＋ 新建策略</button></div>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px"><div v-for="p in schedPolicies" :key="p.id" class="card" @click="openSchedEdit(p)" style="cursor:pointer"><span style="font-weight:600">{{p.name}}</span><div style="font-size:12px;color:var(--c-text-muted);margin-top:4px"><span class="badge">{{p.policy_type}}</span> {{p.enabled?'● 启用':'○ 停用'}}</div></div></div>
    </div>

    <!-- ══ 权限管理 ══ -->
    <div v-if="active==='perm'" class="tab-content">
      <div style="margin-bottom:12px"><button class="btn btn-primary" @click="openUserEdit(null)">＋ 新建用户</button></div>
      <div class="table-wrap"><table><thead><tr><th>用户名</th><th>角色</th><th>昵称</th><th>邮箱</th><th>操作</th></tr></thead><tbody><tr v-for="u in permUsers" :key="u.username"><td>{{u.username}}</td><td><span class="badge">{{u.role}}</span></td><td>{{u.nickname||'—'}}</td><td>{{u.email||'—'}}</td><td><button class="btn-sm" @click="openUserEdit(u)">编辑</button><button class="btn-sm btn-danger" @click="delUser(u)">删除</button></td></tr></tbody></table></div>
    </div>

    <!-- ══ 弹窗们 ══ -->
    <div v-if="alertEdit" class="modal-overlay" @click.self="alertEdit=null"><div class="modal-box" style="max-width:520px"><div class="modal-header"><h3>{{alertEdit.id?'编辑':'新建'}}告警规则</h3><button class="btn btn-ghost btn-sm" @click="alertEdit=null">✕</button></div><div class="modal-body"><div class="form-group"><label class="form-label">名称</label><input v-model="alertEdit.name" class="form-input"></div><div class="form-group"><label class="form-label">触发类型</label><select v-model="alertEdit.trigger_type" class="form-select"><option value="task_completed">任务完成</option><option value="task_failed">任务失败</option><option value="cost_warn">成本预警</option></select></div><div class="form-group"><label class="form-label">通知渠道</label><input v-model="alertEdit.channelsStr" class="form-input" placeholder="webhook,email (逗号分隔)"></div><div class="modal-actions"><button class="btn" @click="alertEdit=null">取消</button><button class="btn btn-primary" @click="saveAlert">保存</button></div></div></div></div>

    <div v-if="chanEdit" class="modal-overlay" @click.self="chanEdit=null"><div class="modal-box" style="max-width:480px"><div class="modal-header"><h3>{{chanEdit._new?'添加':'编辑'}}通知渠道</h3><button class="btn btn-ghost btn-sm" @click="chanEdit=null">✕</button></div><div class="modal-body"><div class="form-group"><label class="form-label">渠道类型</label><select v-model="chanEdit.type" class="form-select"><option value="webhook">Webhook</option><option value="email">Email</option></select></div><div class="form-group" v-if="chanEdit.type==='webhook'"><label class="form-label">URL</label><input v-model="chanEdit.webhook_url" class="form-input"></div><div class="form-group" v-if="chanEdit.type==='email'"><label class="form-label">邮箱</label><input v-model="chanEdit.email" class="form-input"></div><div class="form-group"><label class="form-label"><input type="checkbox" v-model="chanEdit.enabled"> 启用</label></div><div class="modal-actions"><button class="btn" @click="chanEdit=null">取消</button><button class="btn btn-primary" @click="saveChan">保存</button></div></div></div></div>

    <div v-if="costEdit" class="modal-overlay" @click.self="costEdit=null"><div class="modal-box" style="max-width:560px"><div class="modal-header"><h3>{{costEdit.identifier?'编辑':'新建'}}成本模型</h3><button class="btn btn-ghost btn-sm" @click="costEdit=null">✕</button></div><div class="modal-body"><div class="form-group"><label class="form-label">名称</label><input v-model="costEdit.name" class="form-input"></div><div class="form-row"><div class="form-group"><label class="form-label">计费模式</label><select v-model="costEdit.pricing_mode" class="form-select"><option value="token">Token</option><option value="token_media">Token+多媒体</option><option value="request">按请求</option><option value="duration">按时长</option><option value="periodic">周期定额</option></select></div><div class="form-group"><label class="form-label">预算周期</label><select v-model="costEdit.budget_period" class="form-select"><option value="daily">每天</option><option value="weekly">每周</option><option value="monthly">每月</option></select></div></div><div class="form-row"><div class="form-group"><label class="form-label">预算上限(¥)</label><input v-model.number="costEdit.budget_limit" type="number" class="form-input"></div><div class="form-group"><label class="form-label">Input Price(/1M)</label><input v-model.number="costEdit.input_price" type="number" class="form-input" step="0.01"></div></div><div class="modal-actions"><button class="btn" @click="costEdit=null">取消</button><button class="btn btn-primary" @click="saveCost">保存</button></div></div></div></div>

    <div v-if="reviewEdit" class="modal-overlay" @click.self="reviewEdit=null"><div class="modal-box" style="max-width:500px"><div class="modal-header"><h3>{{reviewEdit.id?'编辑':'新建'}}审核规则</h3><button class="btn btn-ghost btn-sm" @click="reviewEdit=null">✕</button></div><div class="modal-body"><div class="form-group"><label class="form-label">名称</label><input v-model="reviewEdit.name" class="form-input"></div><div class="form-group"><label class="form-label">触发模式</label><select v-model="reviewEdit.trigger_mode" class="form-select"><option value="all">全部</option><option value="any">任一</option><option value="none">手动</option></select></div><div class="form-group"><label class="form-label">审核员</label><select v-model="reviewEdit.primary_auditor" class="form-select"><option value="">— 选择 —</option><option v-for="a in reviewAuditors" :key="a.username" :value="a.username">{{a.username}}</option></select></div><div class="modal-actions"><button class="btn" @click="reviewEdit=null">取消</button><button class="btn btn-primary" @click="saveReview">保存</button></div></div></div></div>

    <div v-if="auditorEdit" class="modal-overlay" @click.self="auditorEdit=null"><div class="modal-box" style="max-width:440px"><div class="modal-header"><h3>{{auditorEdit._new?'添加':'编辑'}}审核员</h3><button class="btn btn-ghost btn-sm" @click="auditorEdit=null">✕</button></div><div class="modal-body"><div class="form-group"><label class="form-label">用户名</label><input v-model="auditorEdit.username" class="form-input" :disabled="!auditorEdit._new"></div><div class="form-group"><label class="form-label">邮箱</label><input v-model="auditorEdit.email" class="form-input"></div><div class="modal-actions"><button class="btn" @click="auditorEdit=null">取消</button><button class="btn btn-primary" @click="saveAuditor">保存</button></div></div></div></div>

    <div v-if="schedEdit" class="modal-overlay" @click.self="schedEdit=null"><div class="modal-box" style="max-width:500px"><div class="modal-header"><h3>{{schedEdit.id?'编辑':'新建'}}调度策略</h3><button class="btn btn-ghost btn-sm" @click="schedEdit=null">✕</button></div><div class="modal-body"><div class="form-group"><label class="form-label">名称</label><input v-model="schedEdit.name" class="form-input"></div><div class="form-group"><label class="form-label">策略类型</label><select v-model="schedEdit.policy_type" class="form-select"><option value="rate_limit">限流</option><option value="priority">优先级</option><option value="task_chain">任务链</option></select></div><div class="form-group"><label class="form-label">最大并发</label><input v-model.number="schedEdit.config.max_concurrent" type="number" class="form-input"></div><div class="modal-actions"><button class="btn" @click="schedEdit=null">取消</button><button class="btn btn-primary" @click="saveSched">保存</button></div></div></div></div>

    <div v-if="userEdit" class="modal-overlay" @click.self="userEdit=null"><div class="modal-box" style="max-width:440px"><div class="modal-header"><h3>{{userEdit._isNew?'新建':'编辑'}}用户</h3><button class="btn btn-ghost btn-sm" @click="userEdit=null">✕</button></div><div class="modal-body"><div class="form-group"><label class="form-label">用户名</label><input v-model="userEdit.username" class="form-input" :disabled="!userEdit._isNew"></div><div class="form-group" v-if="userEdit._isNew"><label class="form-label">密码</label><input v-model="userEdit.password" type="password" class="form-input"></div><div class="form-group"><label class="form-label">角色</label><select v-model="userEdit.role" class="form-select"><option value="admin">admin</option><option value="analyst">analyst</option><option value="editor">editor</option><option value="viewer">viewer</option></select></div><div class="form-group"><label class="form-label">昵称</label><input v-model="userEdit.nickname" class="form-input"></div><div class="form-group"><label class="form-label">邮箱</label><input v-model="userEdit.email" class="form-input"></div><div class="modal-actions"><button class="btn" @click="userEdit=null">取消</button><button class="btn btn-primary" @click="saveUser">保存</button></div></div></div></div>
  </div>
</div>
</template>

<script setup>
import { ref, onMounted } from 'vue'; import { useAppStore } from '../stores/app.js'
const app=useAppStore();const active=ref('alerts')
const subTabs=[{key:'alerts',label:'告警通知'},{key:'cost',label:'成本管理'},{key:'review',label:'审核管理'},{key:'schedule',label:'调度管理'},{key:'perm',label:'权限管理'}]
const alertSubTab=ref('rules');const costSubTab=ref('models');const reviewSubTab=ref('rules')
const alertRules=ref([]),alertEdit=ref(null),alertChannels=ref([]),chanEdit=ref(null)
const costModels=ref([]),costEdit=ref(null)
const reviewRules=ref([]),reviewEdit=ref(null),reviewAuditors=ref([]),auditorEdit=ref(null)
const schedPolicies=ref([]),schedEdit=ref(null)
const permUsers=ref([]),userEdit=ref(null)

function loadTab(k){if(k==='alerts')loadAlerts();else if(k==='cost')loadCost();else if(k==='review')loadReview();else if(k==='schedule')loadSched();else if(k==='perm')loadPerm()}

// ── Alerts ──
async function loadAlerts(){try{alertRules.value=await(await app.api('/api/v1/alerts/rules')).json();const cr=await app.api('/api/v1/alerts/channels');alertChannels.value=(await cr.json()).channels||[]}catch(e){}}
function openAlertEdit(r){alertEdit.value=r?{...r,channelsStr:(r.channels||[]).join(',')}:{id:'',name:'',trigger_type:'task_completed',enabled:true,channels:[],channelsStr:''}}
async function saveAlert(){const a=alertEdit.value;a.channels=(a.channelsStr||'').split(',').map(s=>s.trim()).filter(Boolean);await app.api(a.id?`/api/v1/alerts/rules/${a.id}`:'/api/v1/alerts/rules',{method:a.id?'PUT':'POST',body:a});alertEdit.value=null;loadAlerts()}
async function toggleAlert(r){r.enabled=!r.enabled;await app.api(`/api/v1/alerts/rules/${r.id}`,{method:'PUT',body:{enabled:r.enabled}});loadAlerts()}
async function delAlert(r){await app.api(`/api/v1/alerts/rules/${r.id}`,{method:'DELETE'});loadAlerts()}
function openChanEdit(c){chanEdit.value=c?{...c,_new:false}:{_new:true,type:'webhook',webhook_url:'',email:'',enabled:true}}
async function saveChan(){const c=chanEdit.value;await app.api(c._new?'/api/v1/alerts/channels':'/api/v1/alerts/channels/'+c.type,{method:c._new?'POST':'PUT',body:c});chanEdit.value=null;loadAlerts()}
async function delChan(type){await app.api('/api/v1/alerts/channels/'+type,{method:'DELETE'});loadAlerts()}

// ── Cost ──
async function loadCost(){try{costModels.value=await(await app.api('/api/v1/cost/models')).json()}catch(e){};setTimeout(renderChart,300)}
function openCostEdit(m){costEdit.value=m?{...m,pricing_mode:m.pricing_mode||'token',budget_period:m.budget_period||'monthly',budget_limit:m.budget_limit||0,input_price:m.input_price||0}:{identifier:'',name:'',pricing_mode:'token',budget_period:'monthly',budget_limit:0,input_price:0}}
async function saveCost(){const c=costEdit.value;await app.api(c.identifier?`/api/v1/cost/models/${c.identifier}`:'/api/v1/cost/models',{method:c.identifier?'PUT':'POST',body:c});costEdit.value=null;loadCost()}
function renderChart(){setTimeout(()=>{const el=document.getElementById('costChart');if(!el||!window.echarts||!costModels.value.length)return;const c=window.echarts.init(el);c.setOption({tooltip:{trigger:'axis'},grid:{top:10,left:40,right:20,bottom:30},xAxis:{type:'category',data:costModels.value.map(m=>m.name?.slice(0,12)||''),axisLabel:{fontSize:9}},yAxis:{type:'value',max:100,axisLabel:{fontSize:9,formatter:'{value}%'}},series:[{type:'bar',data:costModels.value.map(m=>({value:m.budget_usage_pct||0,itemStyle:{color:(m.budget_usage_pct||0)>80?'#ef4444':'#3b82f6'}})),barMaxWidth:30}]})},300)}

// ── Review ──
async function loadReview(){try{reviewRules.value=((await(await app.api('/api/v1/review/rules')).json()).rules||[]);const ar=await app.api('/api/v1/review/auditors');reviewAuditors.value=(await ar.json()).auditors||[]}catch(e){}}
function openReviewRuleEdit(r){reviewEdit.value=r?{...r}:{id:'',name:'',trigger_mode:'all',primary_auditor:'',enabled:true}}
async function saveReview(){const r=reviewEdit.value;await app.api(r.id?`/api/v1/review/rules/${r.id}`:'/api/v1/review/rules',{method:r.id?'PUT':'POST',body:r});reviewEdit.value=null;loadReview()}
function openAuditorEdit(a){auditorEdit.value=a?{...a,_new:false}:{_new:true,username:'',email:''}}
async function saveAuditor(){const a=auditorEdit.value;await app.api(a._new?'/api/v1/review/auditors':'/api/v1/review/auditors/'+a.username,{method:a._new?'POST':'PUT',body:a});auditorEdit.value=null;loadReview()}
async function delAuditor(uname){await app.api('/api/v1/review/auditors/'+uname,{method:'DELETE'});loadReview()}

// ── Schedule ──
async function loadSched(){try{schedPolicies.value=((await(await app.api('/api/v1/schedule/policies')).json()).policies||[])}catch(e){}}
function openSchedEdit(p){schedEdit.value=p?{...p,config:{...p.config||{},max_concurrent:p.config?.max_concurrent||5}}:{id:'',name:'',policy_type:'rate_limit',enabled:true,config:{max_concurrent:5}}}
async function saveSched(){const p=schedEdit.value;await app.api(p.id?`/api/v1/schedule/policies/${p.id}`:'/api/v1/schedule/policies',{method:p.id?'PUT':'POST',body:p});schedEdit.value=null;loadSched()}

// ── Perm ──
async function loadPerm(){try{permUsers.value=await(await app.api('/api/v1/admin/users')).json()}catch(e){}}
function openUserEdit(u){userEdit.value=u?{...u,_isNew:false,password:''}:{_isNew:true,username:'',password:'',role:'analyst',nickname:'',email:''}}
async function saveUser(){const u=userEdit.value;await app.api(u._isNew?'/api/v1/admin/users':`/api/v1/admin/users/${u.username}`,{method:u._isNew?'POST':'PUT',body:u});userEdit.value=null;loadPerm()}
async function delUser(u){if(!confirm(`确认删除「${u.username}」？`))return;await app.api(`/api/v1/admin/users/${u.username}`,{method:'DELETE'});loadPerm()}
onMounted(()=>loadAlerts())
</script>
<style scoped>
.settings-view{display:flex;flex-direction:column}.main-body{padding:16px 24px 20px}.tab-content{display:flex;flex-direction:column;gap:12px}
</style>
