<template>
  <div class="dagflow-view">
    <div class="main-header"><div><h2>数据流编排</h2><p>创建和管理 DAG 提取流水线模板</p></div>
      <div style="display:flex;gap:8px">
        <button class="btn btn-primary" @click="pickImport">📥 导入</button>
        <button class="btn btn-primary" @click="openNew">＋ 新建编排</button>
      </div>
      <input type="file" ref="importInput" accept=".json" @change="doImport" style="display:none">
    </div>

    <div v-if="flows.length>0" class="flow-grid">
      <div v-for="(f,i) in flows" :key="f.id" style="display:flex;flex-direction:column;gap:6px">
        <div class="flow-card" @click="editInCDN(f)">
          <div style="position:absolute;top:8px;right:10px;display:flex;gap:6px;z-index:5">
            <div class="act-btn del" :class="{confirm:delId===f.id}" @click.stop="delToggle(f)" title="删除"><span v-html="icons.trash||'🗑'"></span></div>
            <div class="act-btn copy" @click.stop="copyFlow(f)" title="复制"><span v-html="icons.copy||'📋'"></span></div>
            <div class="act-btn export" @click.stop="exportFlow(f)" title="导出"><span v-html="icons.download||'📥'"></span></div>
          </div>
          <div style="display:flex;align-items:center;gap:8px;margin-bottom:4px;padding-right:80px">
            <span v-html="icons.link||'🔗'" style="color:#7c3aed;flex-shrink:0"></span>
            <div v-if="renameId!==f.id" @click.stop="renameId=f.id;renameVal=f.name" class="flow-name" title="单击编辑名称">{{f.name||'未命名'}}</div>
            <input v-else ref="renameInput" v-model="renameVal" @blur="doRename(f)" @keydown.enter="doRename(f)" @keydown.escape="renameId=''" @click.stop class="rename-input">
          </div>
          <!-- Mini DAG preview -->
          <svg v-if="(f.config?.dag_nodes||[]).length>0" width="100%" height="80" style="flex:1;margin:4px 0">
            <line v-for="(e,ei) in (f.config?.dag_edges||[])" :key="'l'+ei" :x1="miniPos(f,e.from).x" :y1="miniPos(f,e.from).y" :x2="miniPos(f,e.to).x" :y2="miniPos(f,e.to).y" stroke="#d1d5db" stroke-width="1.5"/>
            <g v-for="(n,ni) in (f.config?.dag_nodes||[]).slice(0,10)" :key="'n'+ni">
              <circle :cx="miniPos(f,n.id).x" :cy="miniPos(f,n.id).y" r="10" :fill="nodeColor(n.type)" opacity=".85"/>
              <text :x="miniPos(f,n.id).x" :y="miniPos(f,n.id).y+3" text-anchor="middle" font-size="8" fill="#fff" font-weight="600">{{nodeIcon(n.type)}}</text>
            </g>
          </svg>
          <div class="flow-meta">
            <span>{{(f.config?.dag_nodes||[]).length}} 节点 · {{(f.config?.dag_edges||[]).length}} 连线</span>
            <span @click.stop="aiSummary(f)" :style="{cursor:f._aiLoading?'default':'pointer',color:'#7c3aed'}">
              <span v-if="f._aiLoading" class="spinner"></span>
              <span v-else v-html="icons.robot||'🤖'"></span>
            </span>
          </div>
        </div>
        <div v-if="f._aiSummary" class="ai-card" :style="{background:['#fef2f2','#fff7ed','#fefce8','#f0fdf4','#eff6ff','#f5f3ff'][i%6]}">
          <div style="display:flex;justify-content:space-between;margin-bottom:4px"><span style="font-weight:700;font-size:11px">🤖 分析</span><span @click="f._aiSummary=''" style="cursor:pointer">✕</span></div>
          <div style="white-space:pre-wrap;font-size:11px;line-height:1.7">{{f._aiSummary}}</div>
        </div>
      </div>
    </div>

    <div v-else class="empty-state"><div style="font-size:48px">🔀</div><div style="font-size:14px;font-weight:600">还没有编排模板</div><div style="font-size:12px;color:var(--c-text-muted)">点击「新建编排」开始画 DAG 流程</div></div>
  </div>
</template>

<script setup>
import { ref, onMounted, nextTick } from 'vue'
import { useAppStore } from '../stores/app.js'

const app = useAppStore(); const icons = window.Icons||{}
const flows = ref([]); const delId = ref(null)
const renameId = ref(null); const renameVal = ref('')
const importInput = ref(null)

onMounted(()=>load())

async function load(){try{flows.value=((await(await app.api('/api/v1/schedule/policies?type=task_chain')).json()).policies||[]).filter(p=>p.policy_type==='task_chain')}catch(e){}}

function openNew(){flows.value.unshift({id:'',name:'未命名编排',enabled:true,policy_type:'task_chain',config:{dag_nodes:[],dag_edges:[]}});renameId.value='';nextTick(()=>{const el=flows.value[0];renameId.value=el.id||'_new';renameVal.value=el.name})}

async function doRename(f){if(renameVal.value.trim()){f.name=renameVal.value.trim();try{await app.api(`/api/v1/schedule/policies/${f.id}`,{method:'PUT',body:{name:f.name}})}catch(e){}};renameId.value=''}

function delToggle(f){if(delId.value===f.id){delFlow(f);delId.value=null}else delId.value=f.id}

async function delFlow(f){try{await app.api(`/api/v1/schedule/policies/${f.id}`,{method:'DELETE'});load()}catch(e){}}

async function copyFlow(f){const d=JSON.parse(JSON.stringify(f));d.id='';d.name=(f.name||'编排')+' (副本)';try{await app.api('/api/v1/schedule/policies',{method:'POST',body:d});load()}catch(e){}}

function exportFlow(f){const b=new Blob([JSON.stringify(f,null,2)],{type:'application/json'});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download=(f.name||'dag')+'.json';a.click()}

function pickImport(){importInput.value.click()}

async function doImport(e){const f=e.target.files[0];if(!f)return;try{const d=JSON.parse(await f.text());d.id='';await app.api('/api/v1/schedule/policies',{method:'POST',body:d});load()}catch(ex){app.t('导入失败','error')};e.target.value=''}

async function aiSummary(f){if(f._aiLoading)return;f._aiLoading=true;try{const r=await app.api('/api/v1/extraction/dag/summarize',{method:'POST',body:{nodes:f.config?.dag_nodes||[],edges:f.config?.dag_edges||[]}});const d=await r.json();if(d.status==='success')f._aiSummary=d.summary;else f._aiSummary='分析失败: '+(d.error||'')}catch(e){f._aiSummary='分析失败'}f._aiLoading=false}

function editInCDN(f){window.open('/extraction?tab=dagflow&edit='+(f.id||''),'_blank')}

function nodeColor(t){const m={start:'#6366f1',task:'#3b82f6',condition:'#f59e0b',end:'#10b981',retry:'#ef4444',vote:'#8b5cf6',merge:'#06b6d4',split:'#ec4899'};return m[t]||'#6b7280'}

function nodeIcon(t){const m={start:'▶',task:'⚙',condition:'◇',end:'■',retry:'↻',vote:'⊕',merge:'∪',split:'⇉'};return m[t]||'●'}

function miniPos(f,nid){const nodes=f.config?.dag_nodes||[];const n=nodes.find(x=>x.id===nid);if(n)return{x:Math.round(n.x/10)+15,y:Math.round(n.y/10)+18};const i=nodes.findIndex(x=>x.id===nid);return{x:15+(i%5)*62,y:18+Math.floor(i/5)*28}}
</script>

<style scoped>
.dagflow-view { display: flex; flex-direction: column; gap: 16px; height: calc(100vh - 50px); overflow-y: auto; padding-bottom: 20px; }
.flow-grid { display: grid; grid-template-columns: repeat(auto-fill,minmax(340px,1fr)); gap: 16px; }
.flow-card { border: 1px solid var(--c-border); border-radius: 12px; padding: 16px 18px; background: var(--c-surface); cursor: pointer; transition: box-shadow .15s; position: relative; min-height: 180px; display: flex; flex-direction: column; }
.flow-card:hover { box-shadow: 0 4px 16px rgba(0,0,0,.08); }
.act-btn { width: 24px; height: 24px; border-radius: 50%; display: flex; align-items: center; justify-content: center; cursor: pointer; font-size: 10px; transition: all .15s; }
.act-btn.del { background: rgba(239,68,68,.08); color: #ef4444; }
.act-btn.del.confirm { background: #dc2626; color: #fff; }
.act-btn.copy { background: rgba(59,130,246,.08); color: #3b82f6; }
.act-btn.export { background: rgba(16,185,129,.08); color: #10b981; }
.flow-name { font-weight: 600; font-size: 13px; cursor: text; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; }
.rename-input { flex: 1; font-weight: 600; font-size: 13px; border: none; border-bottom: 2px solid var(--c-accent); outline: none; padding: 0; background: transparent; }
.flow-meta { font-size: 10px; color: var(--c-text-muted); margin-top: auto; display: flex; align-items: center; justify-content: space-between; border-top: 1px solid var(--c-border-light); padding-top: 8px; }
.ai-card { border: 1px solid var(--c-border); border-radius: 12px; padding: 12px 16px; }
.spinner { display: inline-block; width: 12px; height: 12px; border: 2px solid #7c3aed; border-top-color: transparent; border-radius: 50%; animation: spin .6s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
</style>
