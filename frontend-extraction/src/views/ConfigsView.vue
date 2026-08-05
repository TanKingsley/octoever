<template>
  <div class="configs-view">
    <div class="main-header"><div><h2>提取配置</h2><p>定义目标输出字段与提示词模板 — 让模型按你的规则提取</p></div><button class="btn btn-primary" @click="openNew">＋ 新建配置</button></div>

    <!-- 统计卡片 -->
    <div class="stat-grid">
      <div class="stat-card" :class="{active:activeCard==='total'}" @click="activeCard='total';cfgFilter='';load()"><div class="stat-icon" style="color:#3b82f6">📋</div><div class="stat-val">{{store.items.length}}</div><div class="stat-lbl">总配置数</div></div>
      <div class="stat-card" :class="{active:activeCard==='enabled'}" @click="activeCard='enabled';cfgFilter='enabled'"><div class="stat-icon" style="color:#10b981">●</div><div class="stat-val" style="color:#10b981">{{enabledCount}}</div><div class="stat-lbl">已启用 · 活跃</div></div>
      <div class="stat-card" :class="{active:activeCard==='disabled'}" @click="activeCard='disabled';cfgFilter='disabled'"><div class="stat-icon" style="color:#ef4444">●</div><div class="stat-val" style="color:#ef4444">{{disabledCount}}</div><div class="stat-lbl">已停用 · 静默</div></div>
      <div class="stat-card" :class="{active:activeCard==='calls'}" @click="app.activeTab='tasks'"><div class="stat-icon" style="color:#8b5cf6">⚡</div><div class="stat-val" style="color:#8b5cf6">{{totalCalls}}</div><div class="stat-lbl">累计调用</div></div>
    </div>

    <!-- 预设模板 -->
    <div class="section-title">预设模板</div>
    <div class="preset-grid">
      <div v-for="p in presets" :key="p.key" class="preset-card" @click="usePreset(p.key)">
        <div class="preset-bar" :style="{background:p.bar}"></div>
        <div class="preset-body"><div class="preset-icon">{{p.icon}}</div><div class="preset-name">{{p.name}}</div><div class="preset-summary">{{p.desc}}</div><div class="preset-btn" :style="{background:p.btnBg,color:p.btnColor}">使用此模板</div></div>
      </div>
    </div>

    <!-- 我的配置 -->
    <div class="section-header">
      <div class="section-title" style="margin-bottom:0">我的配置</div>
      <div style="display:flex;gap:8px;align-items:center">
        <button class="btn-sm" @click="pickImport">📥 导入</button><input type="file" ref="importInput" @change="doImport" accept=".json" style="display:none">
        <button class="btn-sm btn-danger-batch" v-if="store.selectedIds.length" @click="batchDelete" :class="{confirm:confirmingBatch}">{{confirmingBatch?'确认删除 '+store.selectedIds.length:'🗑 删除('+store.selectedIds.length+')'}}</button>
        <button class="btn-sm" v-if="store.selectedIds.length" @click="batchExport">📤 导出({{store.selectedIds.length}})</button>
        <select v-model="cfgFilter" @change="load()" class="f-select" style="width:80px"><option value="">全部</option><option value="enabled">启用</option><option value="disabled">停用</option></select>
      </div>
    </div>

    <!-- 表格 -->
    <div class="table-card">
      <div class="table-wrap"><table>
        <thead><tr><th style="width:30px"><input type="checkbox" @change="toggleAll" :checked="allSelected"></th><th style="width:150px">名称</th><th style="width:80px">状态</th><th style="width:60px">字段数</th><th style="width:70px">关联任务</th><th style="width:70px">使用次数</th><th style="width:100px">最近调用</th><th style="width:140px">操作</th></tr></thead>
        <tbody>
          <tr v-for="c in paged" :key="c.id" :style="{background:!c.enabled?'#f8f9fb':''}">
            <td><input type="checkbox" :value="c.id" v-model="store.selectedIds"></td>
            <td style="font-weight:600;max-width:150px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" :title="c.name">{{c.name}}</td>
            <td><span :style="{color:c.enabled!==false?'#10b981':'#ef4444',fontSize:'12px'}">{{c.enabled!==false?'● 启用':'● 停用'}}</span></td>
            <td>{{c.field_count||0}}</td>
            <td><a href="javascript:void(0)" @click="goTasks(c.id)" style="color:var(--c-accent);font-weight:600">{{taskCount(c.id)}}</a></td>
            <td>{{c.usage_count||0}}</td>
            <td style="font-size:11px;color:var(--c-text-muted)">{{relTime(c.last_called_at)||'—'}}</td>
            <td><div class="btn-group">
              <button class="btn-icon" @click="store.openEdit(c)" title="编辑" v-html="icons.edit||'📋'"></button>
              <button class="btn-icon" @click="copyConfig(c.id)" title="复制" v-html="icons.copy||'📋'"></button>
              <button class="btn-icon" @click="store.toggleEnabled(c)" :title="c.enabled!==false?'停用':'启用'">{{c.enabled!==false?'⏸':'▶'}}</button>
              <button class="btn-icon btn-icon-del" :class="{confirm:confirmingDelete===c.id}" @click.stop="confirmDelete(c)">{{confirmingDelete===c.id?'✓':(icons.trash||'🗑')}}</button>
            </div></td>
          </tr>
        </tbody>
      </table></div>
      <div v-if="store.items.length===0" class="empty-state"><div class="empty-icon" v-html="icons.config||'⚙'"></div><h3>暂无自定义配置</h3><p>上方预设模板不满足需求？创建你的专属提取规则</p><button class="btn btn-primary" @click="openNew">＋ 新建配置</button></div>
      <div class="pagination" v-if="totalPages>1"><span class="text-muted">共 {{filtered.length}} 条</span><button :disabled="page<=1" @click="page--">◀</button><span class="page-cur">第 {{page}} 页</span><span class="text-muted">/ {{totalPages}} 页</span><button :disabled="page>=totalPages" @click="page++">▶</button></div>
    </div>

    <!-- 编辑弹窗 -->
    <div v-if="store.editing" class="modal-overlay" @click.self="store.editing=null"><div class="modal modal-lg">
      <h3>{{store.editing.id?'编辑配置':'新建配置'}}</h3>
      <label>名称 <input v-model="store.editing.name" class="form-input" style="width:100%" /></label>
      <div style="display:flex;gap:12px"><label style="flex:1">规则类型 <select v-model="store.editing.rule_type" class="form-select" style="width:100%"><option value="direct">Direct (LLM)</option><option value="regex">Regex (正则)</option></select></label><label class="checkbox-label"><input type="checkbox" v-model="store.editing.block_on_required" /> 必填字段缺失阻断</label></div>
      <label>字段定义
        <div v-for="(f,i) in store.editing.fields" :key="i" class="field-row">
          <input v-model="f.name" placeholder="字段名" class="form-input" style="width:90px" /><input v-model="f.label" placeholder="标签" class="form-input" style="width:90px" />
          <select v-model="f.type" class="form-select" style="width:70px"><option value="string">string</option><option value="number">number</option><option value="enum">enum</option></select>
          <label class="checkbox-label"><input type="checkbox" v-model="f.required" /> 必填</label>
          <button class="btn-sm" @click="store.moveField(i,-1)" :disabled="i===0">↑</button>
          <button class="btn-sm" @click="store.moveField(i,1)" :disabled="i===store.editing.fields.length-1">↓</button>
          <button class="btn-sm btn-danger" @click="store.removeField(i)">×</button>
        </div>
        <button class="btn" @click="store.addField">+ 添加字段</button>
      </label>
      <label>System Prompt <textarea v-model="store.editing.system_prompt" class="form-input" rows="3"></textarea></label>
      <label>User Prompt <textarea v-model="store.editing.user_prompt" class="form-input" rows="4"></textarea></label>
      <label v-if="store.editing.rule_type==='direct'">Output Example <textarea v-model="store.editing.output_example" class="form-input" rows="2" placeholder='{"name":"张三","age":25}'></textarea></label>
      <div class="modal-actions"><button class="btn" @click="store.editing=null">取消</button><button class="btn btn-primary" @click="save">保存</button></div>
    </div></div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, nextTick } from 'vue'
import { useConfigStore } from '../stores/configs.js'
import { useAppStore } from '../stores/app.js'

const store = useConfigStore(); const app = useAppStore()
const icons = window.Icons || {}
const confirmingDelete = ref(null); const confirmingBatch = ref(false)
const activeCard = ref('total'); const cfgFilter = ref('')
const page = ref(1); const pageSize = 9; const importInput = ref(null)

const presets = [
  {key:'blank',bar:'linear-gradient(135deg,#9ca3af,#6b7280)',icon:'📋',name:'空白基底',desc:'无预设字段 · 从零开始构建提取规则',btnBg:'#f3f4f6',btnColor:'#6b7280'},
  {key:'interrogation',bar:'linear-gradient(135deg,#3b82f6,#6366f1)',icon:'📄',name:'笔录结构化',desc:'8个字段 · 嫌疑人姓名/身份证号/涉案金额等',btnBg:'#eff6ff',btnColor:'#3b82f6'},
  {key:'police',bar:'linear-gradient(135deg,#f59e0b,#f97316)',icon:'🚔',name:'警情分类提取',desc:'5个字段 · 警情类型/发生地点/涉案人员等',btnBg:'#fff7ed',btnColor:'#f59e0b'},
  {key:'finance',bar:'linear-gradient(135deg,#10b981,#34d399)',icon:'💰',name:'金额提取',desc:'3个字段 · 金额/币种/交易时间 · 正则模式',btnBg:'#ecfdf5',btnColor:'#10b981'},
  {key:'personnel',bar:'linear-gradient(135deg,#ec4899,#f472b6)',icon:'👤',name:'人员类要素',desc:'6个字段 · 姓名/身份证号/手机号/住址等',btnBg:'#fdf2f8',btnColor:'#ec4899'},
  {key:'communication',bar:'linear-gradient(135deg,#06b6d4,#22d3ee)',icon:'📱',name:'通讯媒介提取',desc:'5个字段 · 手机号/QQ/微信/邮箱等',btnBg:'#ecfeff',btnColor:'#06b6d4'},
]

const allSelected = computed(()=>paged.value.length>0 && paged.value.every(c=>store.selectedIds.includes(c.id)))
const enabledCount = computed(()=>store.items.filter(c=>c.enabled!==false).length)
const disabledCount = computed(()=>store.items.filter(c=>c.enabled===false).length)
const totalCalls = computed(()=>store.items.reduce((s,c)=>s+(c.usage_count||0),0))

const filtered = computed(()=>{
  let l=store.items; if(cfgFilter.value==='enabled')l=l.filter(c=>c.enabled!==false); else if(cfgFilter.value==='disabled')l=l.filter(c=>c.enabled===false); return l
})
const paged = computed(()=>{const s=(page.value-1)*pageSize; return filtered.value.slice(s,s+pageSize)})
const totalPages = computed(()=>Math.max(1,Math.ceil(filtered.value.length/pageSize)))

async function load(){await store.load(); nextTick()}

onMounted(()=>store.load())

function openNew(){store.openEdit(null);store.editing.rule_type='direct';store.editing.block_on_required=false}
async function save(){await store.save(store.editing);load()}
async function copyConfig(id){try{const r=await app.api('/api/v1/extraction/configs/'+id);const d=await r.json();const base=(d.name||'')+' (副本)';let nm=base,n=1;while(store.items.some(x=>x.name===nm)){n++;nm=base+n};d.name=nm;delete d.id;await app.api('/api/v1/extraction/configs',{method:'POST',body:d});load()}catch(e){}}
function confirmDelete(c){if(confirmingDelete.value===c.id){store.remove(c.id);confirmingDelete.value=null}else confirmingDelete.value=c.id}
async function batchDelete(){if(!confirmingBatch.value){confirmingBatch.value=true;setTimeout(()=>confirmingBatch.value=false,3000);return};for(const id of store.selectedIds){try{await app.api('/api/v1/extraction/configs/'+id,{method:'DELETE'})}catch(e){}};store.selectedIds=[];confirmingBatch.value=false;load()}
async function batchExport(){const all=[];for(const id of store.selectedIds){const r=await app.api('/api/v1/extraction/configs/'+id);all.push(await r.json())};const b=new Blob([JSON.stringify(all,null,2)],{type:'application/json'});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='configs_export.json';a.click()}
function pickImport(){importInput.value.click()}
async function doImport(e){const f=e.target.files[0];if(!f)return;try{const list=JSON.parse(await f.text());if(!Array.isArray(list))return;let ok=0;for(const item of list){delete item.id;delete item.created_at;delete item.updated_at;delete item.usage_count;item.enabled=true;try{await app.api('/api/v1/extraction/configs',{method:'POST',body:item});ok++}catch(ex){}};load()}catch(ex){app.t('导入失败','error')};e.target.value=''}
function toggleAll(){if(allSelected.value)store.selectedIds=store.selectedIds.filter(id=>!paged.value.some(c=>c.id===id));else paged.value.forEach(c=>{if(!store.selectedIds.includes(c.id))store.selectedIds.push(c.id)})}
function taskCount(cid){return 0}
function goTasks(cid){store.filter=cid;app.activeTab='tasks'}
function relTime(ts){if(!ts)return'';const d=new Date(ts);if(isNaN(d.getTime()))return ts?.slice(0,10);const diff=Date.now()-d,m=Math.floor(diff/60000);if(m<60)return m<=1?'刚刚':m+'分钟前';if(m<1440)return Math.floor(m/60)+'小时前';if(m<10080)return Math.floor(m/1440)+'天前';return ts?.slice(0,10)}

const presetsData = {
  blank:{fields:[],system_prompt:'你是一位专业的数据提取助手。请从以下内容中提取指定字段，以 JSON 格式返回。',user_prompt:'请提取:\n\n{{content}}\n\n字段:\n{{field_definitions}}'},
  personnel:{fields:[{name:'name',label:'姓名',type:'string',required:true},{name:'gender',label:'性别',type:'enum',validation:'男,女'},{name:'birth_date',label:'出生日期',type:'string'},{name:'id_number',label:'身份证号',type:'string',validation:'^[1-9]\\d{5}(19|20)\\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\\d|3[01])\\d{3}[\\dXx]$'},{name:'phone',label:'手机号',type:'string'},{name:'address',label:'住址',type:'string'}],system_prompt:'从文本中提取人员基本信息，以 JSON 返回。',user_prompt:'{{content}}\n\n{{field_definitions}}'},
}
function usePreset(key){const p=presetsData[key];store.openEdit(null);if(p){store.editing.fields=p.fields||[];store.editing.system_prompt=p.system_prompt||'';store.editing.user_prompt=p.user_prompt||''}}
</script>

<style scoped>
.configs-view { display: flex; flex-direction: column; gap: 14px; height: calc(100vh - 50px); overflow-y: auto; padding-bottom: 20px; }
.stat-grid { display: grid; grid-template-columns: repeat(4,1fr); gap: 10px; }
.stat-card { border: 1px solid var(--c-border); border-radius: 10px; padding: 14px; cursor: pointer; transition: all .15s; border-left: 4px solid transparent; }
.stat-card.active { box-shadow: 0 0 0 2px var(--c-accent); }
.stat-card:hover { background: var(--c-surface-alt); }
.stat-icon { font-size: 18px; margin-bottom: 4px; }
.stat-val { font-size: 22px; font-weight: 700; }
.stat-lbl { font-size: 11px; color: var(--c-text-muted); }
/* presets */
.section-title { font-size: 15px; font-weight: 600; padding-left: 10px; border-left: 3px solid; border-image: linear-gradient(180deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa) 1; line-height: 1.4; }
.section-header { display: flex; align-items: center; justify-content: space-between; margin: 0; }
.preset-grid { display: grid; grid-template-columns: repeat(6,1fr); gap: 10px; }
.preset-card { border-radius: 10px; overflow: hidden; background: var(--c-surface); border: 1px solid var(--c-border); cursor: pointer; transition: all .2s; }
.preset-card:hover { transform: translateY(-2px); box-shadow: 0 4px 16px rgba(0,0,0,.08); }
.preset-bar { height: 4px; }
.preset-body { padding: 12px; }
.preset-icon { font-size: 22px; margin-bottom: 6px; }
.preset-name { font-size: 13px; font-weight: 600; margin-bottom: 4px; }
.preset-summary { font-size: 11px; color: var(--c-text-muted); margin-bottom: 8px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.preset-btn { text-align: center; padding: 4px 8px; border-radius: 6px; font-size: 11px; font-weight: 500; }
/* table */
.table-card { background: var(--c-surface); border-radius: 12px; box-shadow: 0 2px 8px rgba(0,0,0,.06); overflow: hidden; }
.btn-group { display: flex; gap: 3px; }
.btn-icon { width: 26px; height: 26px; border: 1px solid var(--c-border); border-radius: 6px; background: var(--c-surface); cursor: pointer; display: inline-flex; align-items: center; justify-content: center; font-size: 12px; }
.btn-icon:hover { background: var(--c-bg); }
.btn-icon-del:hover { color: #ef4444; border-color: #fca5a5; background: #fef2f2; }
.btn-icon-del.confirm { background: #ff8a8a; color: #fff; border-color: #ff8a8a; }
.btn-danger-batch { border: 1px solid #fca5a5; color: #ef4444; }
.btn-danger-batch.confirm { background: #ff8a8a; color: #fff; border-color: #ff8a8a; }
.pagination { display: flex; align-items: center; gap: 6px; padding: 10px 14px; border-top: 1px solid var(--c-border-light); }
.page-cur { padding: 4px 10px; border-radius: 6px; font-weight: 600; background: linear-gradient(135deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa); color: #fff; font-size: 12px; }
/* modal */
.modal-lg { max-width: 700px !important; }
.field-row { display: flex; gap: 6px; align-items: center; }
.checkbox-label { font-size: 12px; display: flex; align-items: center; gap: 4px; flex-direction: row; }
.f-select { padding: 5px 8px; border: 1px solid var(--c-border); border-radius: 6px; font-size: 12px; background: var(--c-surface); }
.empty-state { text-align: center; padding: 48px 20px; }
.empty-icon { font-size: 40px; margin-bottom: 12px; }
.empty-state h3 { font-size: 16px; margin: 0 0 4px; }
.empty-state p { font-size: 13px; color: var(--c-text-muted); margin: 0 0 16px; }
</style>
