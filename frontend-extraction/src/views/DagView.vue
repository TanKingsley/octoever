<template>
  <div class="dag-view">
    <div class="main-header"><div><h2>任务链</h2><p>编排多节点 DAG 流水线，支持多模型串联、条件分流、投票择优</p></div><button class="btn btn-primary" @click="showCreate=true">＋ 新建任务链</button></div>
    <div class="stat-cards">
      <div class="stat-card"><span class="stat-num">{{ dagTasks.length }}</span><span class="stat-label">任务链</span></div>
      <div class="stat-card"><span class="stat-num" style="color:#3b82f6">{{ dagTasks.filter(t=>t.status==='running').length }}</span><span class="stat-label">运行中</span></div>
      <div class="stat-card"><span class="stat-num" style="color:#10b981">{{ dagTasks.filter(t=>t.status==='completed').length }}</span><span class="stat-label">已完成</span></div>
    </div>
    <div class="toolbar"><button class="btn btn-primary" @click="showCreate=true">+ 新建任务链</button><span class="text-muted">共 {{ dagTasks.length }} 个</span></div>
    <div class="card-grid">
      <div v-for="t in dagTasks" :key="t.id" class="card"><div class="card-header"><span class="card-title">{{ t.name }}</span><span class="status-tag" :style="stStyle(t.status)">{{ stLabel(t.status) }}</span></div><div class="card-body"><span class="text-muted" v-if="t.exec_settings?.policy_id">策略: {{ policyName(t.exec_settings.policy_id) }}</span><span class="text-muted">{{ t.success_count||0 }}/{{ t.total_count||0 }} 成功</span></div></div>
      <div v-if="dagTasks.length===0" class="empty">暂无任务链</div>
    </div>
    <div v-if="showCreate" class="modal-overlay" @click.self="showCreate=false"><div class="modal"><h3>新建任务链</h3>
      <label>任务名称 <input v-model="create.name" class="input" style="width:100%" /></label>
      <label>DAG 模板 <select v-model="create.policy_id" class="input" style="width:100%"><option value="">— 无 —</option><option v-for="p in policies" :key="p.id" :value="p.id">{{ p.name }}</option></select></label>
      <label>提取配置 <select v-model="create.config_id" class="input" style="width:100%"><option value="">— 选择 —</option><option v-for="c in configs" :key="c.id" :value="c.id">{{ c.name }}</option></select></label>
      <label>并发数 <input v-model.number="create.concurrency" type="number" class="input" style="width:80px" min="1" max="20" /></label>
      <div class="modal-actions"><button class="btn" @click="showCreate=false">取消</button><button class="btn btn-primary" @click="doCreate" :disabled="!create.name">创建</button></div>
    </div></div>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
const app=useAppStore();const dagTasks=ref([]);const policies=ref([]);const configs=ref([]);const showCreate=ref(false)
const create=reactive({name:'',policy_id:'',config_id:'',concurrency:5})
onMounted(async()=>{try{dagTasks.value=((await(await app.api('/api/v1/extraction/tasks?type=chain&days=90')).json()).tasks||[])}catch(e){};try{policies.value=((await(await app.api('/api/v1/schedule/policies')).json()).policies||[])}catch(e){};try{configs.value=await(await app.api('/api/v1/extraction/configs')).json()}catch(e){}})
async function doCreate(){await app.api('/api/v1/extraction/tasks',{method:'POST',body:{name:create.name,config_id:create.config_id,source:{type:'file_upload'},exec_settings:{policy_id:create.policy_id,concurrency:create.concurrency,schedule_type:'once'}}});showCreate.value=false;create.name='';app.t('任务链已创建','success');dagTasks.value=((await(await app.api('/api/v1/extraction/tasks?type=chain&days=90')).json()).tasks||[])}
function policyName(id){return policies.value.find(p=>p.id===id)?.name||id.slice(0,8)}
function stLabel(st){const m={pending:'待执行',running:'运行中',completed:'完成',failed:'失败'};return m[st]||st||'-'}
function stStyle(st){const bg={running:'#eff6ff',completed:'#ecfdf5',failed:'#fef2f2'},fg={running:'#3b82f6',completed:'#059669',failed:'#dc2626'};return{background:bg[st]||'#f3f4f6',color:fg[st]||'#374151'}}
</script>

<style scoped>
.dag-view { display: flex; flex-direction: column; gap: 16px; }
</style>
