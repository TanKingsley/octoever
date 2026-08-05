<template>
<div class="dag-view">
  <div class="main-header"><div><h2>任务链</h2><p>编排多节点 DAG 流水线，支持多模型串联、条件分流、投票择优</p></div><button class="btn btn-primary" @click="openCreate">＋ 新建任务链</button></div>
  <div class="main-body">
    <div class="stat-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:14px;">
      <div class="stat-card" style="border-left:4px solid #7c3aed;"><div class="stat-val">{{dagTasks.length}}</div><div class="stat-lbl">任务链</div></div>
      <div class="stat-card" style="border-left:4px solid #3b82f6;"><div class="stat-val" style="color:#3b82f6">{{dagTasks.filter(t=>t.status==='running').length}}</div><div class="stat-lbl">运行中</div></div>
      <div class="stat-card" style="border-left:4px solid #10b981;"><div class="stat-val" style="color:#10b981">{{dagTasks.filter(t=>t.status==='completed').length}}</div><div class="stat-lbl">已完成</div></div>
      <div class="stat-card" style="border-left:4px solid #ef4444;"><div class="stat-val" style="color:#ef4444">{{dagTasks.filter(t=>t.status==='failed').length}}</div><div class="stat-lbl">失败</div></div>
    </div>
    <div v-if="dagTasks.length>0" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:12px;">
      <div v-for="t in dagTasks" :key="t.id" class="card">
        <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">
          <span style="font-weight:600;font-size:14px;">{{t.name}}</span>
          <span class="tag" :class="'tag-'+t.status">{{stLabel(t.status)}}</span>
        </div>
        <div style="font-size:12px;color:var(--c-text-muted);">
          <span v-if="t.exec_settings?.policy_id">策略: {{policyName(t.exec_settings.policy_id)}} · </span>
          <span>{{t.success_count||0}}/{{t.total_count||0}} 成功</span>
          <span v-if="t.progress_pct" style="margin-left:6px;">{{t.progress_pct}}%</span>
        </div>
      </div>
    </div>
    <div v-else class="empty-state"><div style="font-size:40px;">🔀</div><h3>暂无任务链</h3><p style="font-size:12px;">选择一个 DAG 模板创建任务链流水线</p></div>
    <div v-if="showCreate" class="modal-overlay" @click.self="showCreate=false"><div class="modal-box"><h3>🔀 新建任务链</h3>
      <label>任务名称 <input v-model="create.name" class="form-input" style="width:100%" placeholder="例：多模型提取+投票择优" /></label>
      <label>编排模板 <select v-model="create.policy_id" class="form-select" style="width:100%"><option value="">选择...</option><option v-for="p in policies" :value="p.id">{{p.name}} ({{(p.config.dag_nodes||[]).length}}节点 {{(p.config.dag_edges||[]).length}}连线)</option></select></label>
      <label>提取配置 <select v-model="create.config_id" class="form-select" style="width:100%"><option value="">— 选择 —</option><option v-for="c in configs" :key="c.id" :value="c.id">{{c.name}}</option></select></label>
      <label>并发数 <input v-model.number="create.concurrency" type="number" class="form-input" style="width:80px" min="1" max="20" /></label>
      <div class="modal-actions"><button class="btn" @click="showCreate=false">取消</button><button class="btn btn-primary" @click="doCreate" :disabled="!create.name">创建</button></div>
    </div></div>
  </div>
</div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'; import { useAppStore } from '../stores/app.js'
const app=useAppStore();const dagTasks=ref([]);const policies=ref([]);const configs=ref([]);const showCreate=ref(false)
const create=reactive({name:'',policy_id:'',config_id:'',concurrency:5})
onMounted(async()=>{try{dagTasks.value=((await(await app.api('/api/v1/extraction/tasks?type=chain&days=90')).json()).tasks||[])}catch(e){};try{policies.value=((await(await app.api('/api/v1/schedule/policies')).json()).policies||[])}catch(e){};try{configs.value=await(await app.api('/api/v1/extraction/configs')).json()}catch(e){}})
function openCreate(){showCreate.value=true;create.name='';create.policy_id='';create.config_id=''}
async function doCreate(){await app.api('/api/v1/extraction/tasks',{method:'POST',body:{name:create.name,config_id:create.config_id,source:{type:'file_upload'},exec_settings:{policy_id:create.policy_id,concurrency:create.concurrency,schedule_type:'once'}}});showCreate.value=false;app.t('任务链已创建','success');dagTasks.value=((await(await app.api('/api/v1/extraction/tasks?type=chain&days=90')).json()).tasks||[])}
function policyName(id){return policies.value.find(p=>p.id===id)?.name||id.slice(0,8)}
function stLabel(st){const m={pending:'待执行',running:'运行中',completed:'完成',failed:'失败'};return m[st]||st||'-'}
</script>
<style scoped>
.dag-view { display: flex; flex-direction: column; }
.main-body { padding: 16px 24px 20px; }
</style>
