<template>
  <div class="main-header"><div><h2>任务链</h2><p>编排多节点 DAG 流水线，支持多模型串联、条件分流、投票择优</p></div>
    <button class="btn btn-primary" @click="openDagCreate()">＋ 新建任务链</button>
  </div>
  <div class="main-body">
    <div class="stat-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:16px;">
      <div class="stat-card" style="background:linear-gradient(135deg,#f8fafc,#eef2f6);border-left:4px solid #3b82f6;"><div class="stat-val" style="color:#2563eb;">{{dagTasks.length}}</div><div class="stat-lbl">总任务链</div></div>
      <div class="stat-card" style="background:linear-gradient(135deg,#eff6ff,#dbeafe);border-left:4px solid #10b981;"><div class="stat-val" style="color:#059669;">{{dagTasks.filter(t=>t.status==='running').length}}</div><div class="stat-lbl">运行中</div></div>
      <div class="stat-card" style="background:linear-gradient(135deg,#fefafa,#fef0f0);border-left:4px solid #fca5a5;"><div class="stat-val" style="color:#dc2626;">{{dagTasks.filter(t=>t.status==='failed'||t.status==='partial').length}}</div><div class="stat-lbl">异常</div></div>
      <div class="stat-card" style="background:linear-gradient(135deg,#f5fdf9,#e6f9f0);border-left:4px solid #6ee7b7;"><div class="stat-val" style="color:#059669;">{{dagTasks.filter(t=>t.status==='completed').length}}</div><div class="stat-lbl">已完成</div></div>
    </div>
    <div class="card fill" style="overflow:hidden;" v-if="dagTasks.length>0">
      <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table>
        <thead><tr><th>任务名称</th><th>DAG策略</th><th>状态</th><th>进度</th><th>耗时</th><th>创建时间</th><th style="width:120px;">操作</th></tr></thead>
        <tbody>
          <tr v-for="t in dagTasks" :key="t.id" style="height:34px;" :style="{opacity:t.status==='cancelled'?'.5':'1'}">
            <td style="font-weight:500;font-size:12px;"><a href="javascript:void(0)" @click="openTaskDetail(t.id)" style="color:var(--c-accent);">{{t.name}}</a></td>
            <td style="font-size:11px;color:var(--c-text-muted);">{{dagPolicyName(t.exec_settings&&t.exec_settings.policy_id)||'—'}}</td>
            <td><span class="tag" :class="'tag-'+t.status">{{stLabel(t.status)}}</span></td>
            <td style="min-width:80px;"><div class="progress" style="width:100%;"><div class="progress-bar" :class="t.status==='completed'?'success':t.status==='failed'?'danger':t.status==='running'?'running':'pending'" :style="{width:(t.progress_pct||0)+'%'}"></div></div></td>
            <td style="font-size:11px;color:var(--c-text-muted);">{{t.total_duration_ms?fmtMs(t.total_duration_ms):'—'}}</td>
            <td style="font-size:11px;color:var(--c-text-muted);">{{(t.created_at||'').slice(0,16)}}</td>
            <td><div class="btn-group">
              <button class="btn btn-xs btn-icon hover-blue" @click="openTaskDetail(t.id)" title="查看详情" v-html="icons.eye"></button>
              <button class="btn btn-xs btn-icon hover-red" @click="deleteTask(t.id)" title="删除" v-html="icons.trash"></button>
            </div></td>
          </tr>
        </tbody></table></div>
    </div>
    <div v-if="dagTasks.length===0" style="padding:40px 20px;flex:1;">
      <task-chain-octopus @new-chain="openDagCreate()" @data-flow="app.activeTab='dagflow'"></task-chain-octopus>
    </div>
  </div>
  <!-- 任务链创建抽屉 -->
  <div v-if="dagCreateOpen" style="position:fixed;inset:0;z-index:1000;display:flex;">
    <div @click="dagCreateOpen=false" style="position:absolute;inset:0;background:rgba(15,23,42,.2);backdrop-filter:blur(2px);"></div>
    <div style="position:absolute;right:0;top:0;bottom:0;width:720px;background:var(--c-surface);box-shadow:-8px 0 32px rgba(0,0,0,.12);display:flex;flex-direction:column;">
      <div style="display:flex;align-items:center;justify-content:space-between;padding:18px 24px;border-bottom:1px solid var(--c-border-light);flex-shrink:0;">
        <h3 style="font-size:15px;font-weight:700;margin:0;"><span v-html="icons.link" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>新建任务链</h3>
        <button class="btn btn-ghost btn-sm" @click="dagCreateOpen=false" style="font-size:16px;width:32px;height:32px;padding:0;"><span v-html="icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button>
      </div>
      <div style="flex:1;overflow-y:auto;padding:20px 24px;display:flex;flex-direction:column;gap:16px;">
        <div style="border:1px solid var(--c-border);border-radius:10px;padding:14px 16px;background:#fff;">
          <div style="font-size:12px;font-weight:700;margin-bottom:12px;">基本信息与执行设置</div>
          <div class="form-row"><div class="form-group"><label style="font-size:11px;">任务名称 <span style="color:var(--c-danger);">*</span></label><input class="form-input" v-model="dagCreateName" style="font-size:13px;" placeholder="例：多模型提取+投票择优"></div><div class="form-group"><label style="font-size:11px;">编排模板 <span style="color:var(--c-danger);">*</span></label><select class="form-select" v-model="dagCreatePolicyId" style="font-size:12px;" @change="calcPrevFit(dagCreatePolicyId)"><option value="">选择...</option><option v-for="p in dagFlows" :value="p.id">{{p.name}} ({{(p.config?.dag_nodes||[]).length||0}}节点 {{(p.config?.dag_edges||[]).length||0}}连线)</option></select></div></div>
          <div style="margin-top:10px;padding-top:10px;border-top:1px solid var(--c-border-light);">
            <div class="form-row"><div class="form-group"><label style="font-size:11px;">数据源类型</label><select class="form-select" v-model="dagCreateSourceType" style="font-size:12px;"><option value="file_upload">文件上传</option><option value="server_dir">服务器目录</option><option value="db_field">数据库字段</option></select></div><div class="form-group"><label style="font-size:11px;">解析方式</label><select class="form-select" v-model="dagCreateParseMode" style="font-size:12px;"><option value="local">本地解析</option></select></div></div>
            <div class="form-row" style="margin-top:10px;"><div class="form-group"><label style="font-size:11px;">优先级</label><select class="form-select" v-model.number="dagCreatePriority" style="font-size:12px;"><option :value="5">5-普通</option><option :value="7">7-高</option><option :value="9">9-紧急</option><option :value="3">3-低</option></select></div><div class="form-group"><label style="font-size:11px;">并发数</label><input class="form-input" type="number" v-model.number="dagCreateConcurrency" min="1" max="20" style="font-size:13px;"></div></div>
          </div>
        </div>
        <!-- DAG Preview -->
        <div v-if="dagCreatePolicyId" style="border:1px solid var(--c-border);border-radius:10px;padding:12px 14px;background:#fff;">
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">
            <span style="font-size:12px;font-weight:700;">🔀 编排预览 · {{(dagFlows.find(x=>x.id===dagCreatePolicyId)||{}).name||''}}</span>
            <button class="btn btn-xs" @click="dagCreateOpen=false;app.activeTab='dagflow';editDagFlow(dagCreatePolicyId)" style="display:flex;align-items:center;gap:3px;border:1px solid var(--c-border);background:#fff;color:var(--c-accent);"><span v-html="icons.edit" style="width:12px;height:12px;display:inline-flex;vertical-align:middle;margin-right:3px;"></span>编辑模板</button>
          </div>
          <div v-if="dagPrevFit" style="border:1px solid var(--c-border-light);border-radius:8px;overflow:hidden;background:#f8fafc;position:relative;height:240px;" @wheel.prevent="dagCreatePrevZoom=Math.max(0.3,Math.min(2.5,(dagCreatePrevZoom||1)+($event.deltaY>0?-0.1:0.1)))">
            <div :style="{transform:'scale('+(dagCreatePrevZoom||1)+')',transformOrigin:'center center',position:'absolute',inset:0}">
              <svg width="640" height="220" style="position:absolute;top:10px;left:0;pointer-events:none;z-index:1;">
                <g :transform="'translate('+(320-dagPrevFit.cx*dagPrevFit.s)+','+(110-dagPrevFit.cy*dagPrevFit.s)+') scale('+dagPrevFit.s+')'">
                  <line v-for="e in dagPrevFit.edges" :key="'pv'+e.from+e.to" :x1="(dagPrevFit.nodes.find(nn=>nn.id===e.from)||{}).x||0" :y1="(dagPrevFit.nodes.find(nn=>nn.id===e.from)||{}).y||0" :x2="(dagPrevFit.nodes.find(nn=>nn.id===e.to)||{}).x||0" :y2="(dagPrevFit.nodes.find(nn=>nn.id===e.to)||{}).y||0" stroke="#cbd5e1" stroke-width="1.5"/>
                </g>
              </svg>
              <div v-for="n in dagPrevFit.nodes" :key="'pv'+n.id" :style="{position:'absolute',left:(320+(n.x-dagPrevFit.cx)*dagPrevFit.s-55)+'px',top:(110+(n.y-dagPrevFit.cy)*dagPrevFit.s-14)+'px',pointerEvents:'none',zIndex:2}">
                <div :style="{display:'flex',alignItems:'center',justifyContent:'center',padding:'4px 12px',borderRadius:'8px',fontSize:'11px',fontWeight:500,color:'#fff',background:dagNodeBg(n.type),boxShadow:'0 1px 3px rgba(0,0,0,.1)',whiteSpace:'nowrap'}">{{dagNodeIcon(n.type)}} {{n.config_id?cfgName(n.config_id):n.type}}</div>
              </div>
            </div>
            <div style="position:absolute;bottom:6px;right:8px;font-size:10px;color:var(--c-text-muted);background:rgba(255,255,255,.8);padding:1px 5px;border-radius:3px;">{{Math.round((dagCreatePrevZoom||1)*100)}}% · 滚轮缩放</div>
          </div>
        </div>
      </div>
      <div style="display:flex;align-items:center;justify-content:flex-end;gap:8px;padding:14px 24px;border-top:1px solid var(--c-border-light);flex-shrink:0;">
        <button class="btn btn-sm" @click="dagCreateOpen=false" style="border:1px solid var(--c-border);background:#fff;">取消</button>
        <button class="tool-btn tool-btn-primary" @click="doDagCreate" style="padding:7px 28px;">🚀 创建并执行</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted, nextTick } from 'vue'; import { useAppStore } from '../stores/app.js'; import { useTaskStore } from '../stores/tasks.js'
const app=useAppStore();const icons=window.Icons||{}
const dagTasks=ref([]);const dagFlows=ref([]);const dagCreateOpen=ref(false)
const dagCreateName=ref('');const dagCreatePolicyId=ref('');const dagCreateSourceType=ref('file_upload')
const dagCreateParseMode=ref('local');const dagCreatePriority=ref(5);const dagCreateConcurrency=ref(3)
const dagCreatePrevZoom=ref(0.8);const dagPrevFit=ref(null);const configs=ref([])
const confirmingDelete=ref(null)

onMounted(()=>loadAll())
async function loadAll(){
  try{const r=await app.api('/api/v1/extraction/tasks?type=chain&days=90');dagTasks.value=((await r.json()).tasks||[])}catch(e){}
  try{const r=await app.api('/api/v1/schedule/policies?type=task_chain');dagFlows.value=((await r.json()).policies||[]).filter(p=>p.policy_type==='task_chain')}catch(e){}
  try{configs.value=await(await app.api('/api/v1/extraction/configs')).json()}catch(e){}
}

function stLabel(st){const m={pending:'待执行',running:'运行中',completed:'完成',failed:'失败',paused:'已暂停',partial:'部分完成',cancelled:'已取消'};return m[st]||st||'-'}
function fmtMs(ms){if(!ms)return'-';if(ms<1000)return ms.toFixed(0)+'ms';if(ms<60000)return(ms/1000).toFixed(1)+'s';return Math.floor(ms/60000)+'m'+Math.round((ms%60000)/1000)+'s'}
function dagPolicyName(pid){if(!pid)return'—';const p=dagFlows.value.find(x=>x.id===pid);return p?p.name:'—'}
function cfgName(id){const c=configs.value.find(x=>x.id===id);return c?c.name:id?.slice(0,8)||'—'}

function dagNodeBg(t){const m={start:'#6366f1',task:'#3b82f6',condition:'#f59e0b',end:'#10b981',retry:'#ef4444',vote:'#8b5cf6',merge:'#06b6d4',split:'#ec4899'};return'linear-gradient(135deg,'+(m[t]||'#6b7280')+','+(m[t]||'#6b7280')+'dd)'}
function dagNodeIcon(t){const m={start:'▶',task:'⚙',condition:'◇',end:'■',retry:'↻',vote:'⊕',merge:'∪',split:'⇉'};return m[t]||'●'}

function calcPrevFit(pid){
  if(!pid){dagPrevFit.value=null;return}
  const tpl=dagFlows.value.find(x=>x.id===pid);if(!tpl||!(tpl.config||{}).dag_nodes||!tpl.config.dag_nodes.length){dagPrevFit.value=null;return}
  const ns=tpl.config.dag_nodes;const xs=ns.map(n=>n.x),ys=ns.map(n=>n.y)
  const minX=Math.min(...xs),maxX=Math.max(...xs)||400,minY=Math.min(...ys),maxY=Math.max(...ys)||200
  const bw=Math.max(maxX-minX,200),bh=Math.max(maxY-minY,100)
  dagPrevFit.value={cx:(minX+maxX)/2,cy:(minY+maxY)/2,s:Math.min(580/bw,190/bh,1.2),nodes:ns,edges:tpl.config.dag_edges||[]}
}

function openDagCreate(){dagCreateName.value='';dagCreatePolicyId.value='';dagCreatePrevZoom.value=0.8;dagPrevFit.value=null;dagCreateOpen.value=true}

async function doDagCreate(){
  if(!(dagCreateName.value||'').trim()){app.t('请输入任务名称','warning');return}
  if(!dagCreatePolicyId.value){app.t('请选择编排模板','warning');return}
  const src={type:dagCreateSourceType.value,parse_mode:dagCreateParseMode.value}
  const template=dagFlows.value.find(x=>x.id===dagCreatePolicyId.value)
  const dagSnapshot=template&&template.config?{dag_nodes:JSON.parse(JSON.stringify(template.config.dag_nodes||[])),dag_edges:JSON.parse(JSON.stringify(template.config.dag_edges||[])),template_version:template.version||1,template_name:template.name}:null
  try{
    await app.api('/api/v1/extraction/tasks',{method:'POST',body:{name:dagCreateName.value,source:src,exec_settings:{policy_id:dagCreatePolicyId.value,dag_snapshot:dagSnapshot,call_mode:'async',concurrency:dagCreateConcurrency.value,priority:dagCreatePriority.value,timeout:120,max_retries:1}}})
    dagCreateOpen.value=false;app.t('任务链已创建','success');loadAll()
  }catch(e){app.t('创建失败','error')}
}

async function deleteTask(id){
  if(confirmingDelete.value===id){await app.api('/api/v1/extraction/tasks/'+id,{method:'DELETE'});confirmingDelete.value=null;loadAll();return}
  confirmingDelete.value=id;setTimeout(()=>confirmingDelete.value=null,3000)
}

function openTaskDetail(id){
  // Switch to tasks tab and open detail - achieved by setting app state + navigating
  app.activeTab='tasks'
  nextTick(()=>{const ts=useTaskStore();ts.loadDetail(id);const u='/api/v1/extraction/tasks/'+id+'/results?offset=0&limit=10';app.api(u).then(r=>r.json()).then(j=>{ts.results=j.results||(Array.isArray(j)?j:[]);ts.resTotal=j.total||(Array.isArray(j)?j.length:0)}).catch(e=>{})})
}
function editDagFlow(pid){app.activeTab='dagflow';nextTick(()=>{window.open('/extraction?tab=dagflow&edit='+(pid||''),'_blank')})}
</script>
<style scoped>
.dag-view{display:flex;flex-direction:column}
</style>
