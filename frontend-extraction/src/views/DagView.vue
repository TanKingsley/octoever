<template>
  <div class="dag-view">
    <div class="main-header"><div><h2>任务链</h2><p>编排多节点 DAG 流水线，支持多模型串联、条件分流、投票择优</p></div><button class="btn btn-primary" @click="showCreate=true">＋ 新建任务链</button></div>
    <div class="stat-grid">
      <div class="stat-card"><span class="stat-num">{{dagTasks.length}}</span><span class="stat-lbl">任务链</span></div>
      <div class="stat-card" style="border-left:4px solid #3b82f6"><span class="stat-num" style="color:#3b82f6">{{dagTasks.filter(t=>t.status==='running').length}}</span><span class="stat-lbl">运行中</span></div>
      <div class="stat-card" style="border-left:4px solid #10b981"><span class="stat-num" style="color:#10b981">{{dagTasks.filter(t=>t.status==='completed').length}}</span><span class="stat-lbl">已完成</span></div>
      <div class="stat-card" style="border-left:4px solid #ef4444"><span class="stat-num" style="color:#ef4444">{{dagTasks.filter(t=>t.status==='failed').length}}</span><span class="stat-lbl">失败</span></div>
    </div>
    <div class="card-grid">
      <div v-for="t in dagTasks" :key="t.id" class="card">
        <div class="card-header"><span class="card-title">{{t.name}}</span><span class="tag" :style="stStyle(t.status)">{{stLabel(t.status)}}</span></div>
        <div class="card-body"><span class="text-muted" v-if="t.exec_settings?.policy_id">策略: {{policyName(t.exec_settings.policy_id)}}</span><span class="text-muted">{{t.success_count||0}}/{{t.total_count||0}} 成功</span><span v-if="t.progress_pct" class="text-muted">{{t.progress_pct}}%</span></div>
      </div>
      <div v-if="dagTasks.length===0" class="empty">暂无任务链任务</div>
    </div>
    <div v-if="showCreate" class="modal-overlay" @click.self="showCreate=false"><div class="modal"><h3>新建任务链</h3>
      <label>任务名称 <input v-model="create.name" class="form-input" style="width:100%" /></label>
      <label>DAG 模板 <select v-model="create.policy_id" class="form-select" style="width:100%"><option value="">— 无 —</option><option v-for="p in policies" :key="p.id" :value="p.id">{{p.name}}</option></select></label>
      <label>提取配置 <select v-model="create.config_id" class="form-select" style="width:100%"><option value="">— 选择 —</option><option v-for="c in configs" :key="c.id" :value="c.id">{{c.name}}</option></select></label>
      <label>并发数 <input v-model.number="create.concurrency" type="number" class="form-input" style="width:80px" min="1" max="20" /></label>
      <div class="modal-actions"><button class="btn" @click="showCreate=false">取消</button><button class="btn btn-primary" @click="doCreate" :disabled="!create.name">创建</button></div>
    </div></div>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'; import { useAppStore } from '../stores/app.js'
const app=useAppStore();const dagTasks=ref([]);const policies=ref([]);const configs=ref([]);const showCreate=ref(false)
const create=reactive({name:'',policy_id:'',config_id:'',concurrency:5})
onMounted(async()=>{try{dagTasks.value=((await(await app.api('/api/v1/extraction/tasks?type=chain&days=90')).json()).tasks||[])}catch(e){};try{policies.value=((await(await app.api('/api/v1/schedule/policies')).json()).policies||[])}catch(e){};try{configs.value=await(await app.api('/api/v1/extraction/configs')).json()}catch(e){}})
async function doCreate(){await app.api('/api/v1/extraction/tasks',{method:'POST',body:{name:create.name,config_id:create.config_id,source:{type:'file_upload'},exec_settings:{policy_id:create.policy_id,concurrency:create.concurrency,schedule_type:'once'}}});showCreate.value=false;app.t('任务链已创建','success');dagTasks.value=((await(await app.api('/api/v1/extraction/tasks?type=chain&days=90')).json()).tasks||[])}
function policyName(id){return policies.value.find(p=>p.id===id)?.name||id.slice(0,8)}
function stLabel(st){const m={pending:'待执行',running:'运行中',completed:'完成',failed:'失败'};return m[st]||st||'-'}
function stStyle(st){const bg={running:'#eff6ff',completed:'#ecfdf5',failed:'#fef2f2'},fg={running:'#3b82f6',completed:'#059669',failed:'#dc2626'};return{background:bg[st]||'#f3f4f6',color:fg[st]||'#374151'}}
</script>

<style scoped>
.dag-view { display: flex; flex-direction: column; gap: 14px; height: calc(100vh - 50px); overflow-y: auto; padding-bottom: 20px; }
.stat-grid { display: grid; grid-template-columns: repeat(4,1fr); gap: 10px; }
.stat-card { background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 10px; padding: 14px; text-align: center; }
.stat-num { font-size: 22px; font-weight: 700; display: block; }
.stat-lbl { font-size: 11px; color: var(--c-text-muted); }
.card-grid { display: grid; grid-template-columns: repeat(auto-fill,minmax(320px,1fr)); gap: 12px; }
.card { background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 10px; padding: 14px; display: flex; flex-direction: column; gap: 8px; }
.card-title { font-weight: 600; font-size: 14px; }
.tag { display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 500; }
.empty { text-align: center; padding: 48px; color: var(--c-text-muted); }
</style>
