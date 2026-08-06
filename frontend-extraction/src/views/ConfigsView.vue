<template>
<div class="configs-view">
  <div class="main-header"><div><h2>提取配置</h2><p>定义目标输出字段与提示词模板 — 让模型按你的规则提取</p></div><button class="btn btn-primary" @click="store.openEdit(null)">＋ 新建配置</button></div>
  <div class="main-body" style="overflow-y:auto">
    <div class="stat-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:16px;">
      <div class="stat-card" @click="activeCard='total';cfgFilter='';store.page=1" style="border-left:4px solid #3b82f6;cursor:pointer;" :style="{background:activeCard==='total'?'rgba(59,130,246,.06)':''}"><div class="stat-icon" style="color:#3b82f6">📋</div><div class="stat-val" style="color:var(--c-text)">{{store.items.length}}</div><div class="stat-lbl">总配置数</div></div>
      <div class="stat-card" @click="activeCard='enabled';cfgFilter='enabled';store.page=1" style="border-left:4px solid #10b981;cursor:pointer;" :style="{background:activeCard==='enabled'?'rgba(16,185,129,.06)':''}"><div class="stat-icon" style="color:#10b981">●</div><div class="stat-val" style="color:#10b981">{{enabledCount}}</div><div class="stat-lbl">已启用 · 活跃</div></div>
      <div class="stat-card" @click="activeCard='disabled';cfgFilter='disabled';store.page=1" style="border-left:4px solid #ef4444;cursor:pointer;" :style="{background:activeCard==='disabled'?'rgba(239,68,68,.06)':''}"><div class="stat-icon" style="color:#ef4444">●</div><div class="stat-val" style="color:#ef4444">{{disabledCount}}</div><div class="stat-lbl">已停用 · 静默</div></div>
      <div class="stat-card" @click="app.activeTab='tasks'" style="border-left:4px solid #8b5cf6;cursor:pointer;" :style="{background:activeCard==='calls'?'rgba(139,92,246,.06)':''}"><div class="stat-icon" style="color:#8b5cf6">⚡</div><div class="stat-val" style="color:#8b5cf6">{{totalCalls}}</div><div class="stat-lbl">累计调用</div></div>
    </div>
    <div style="font-size:15px;font-weight:600;margin-bottom:10px;padding-left:10px;border-left:3px solid;border-image:linear-gradient(180deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa) 1;line-height:1.4;">预设模板</div>
    <div class="preset-grid">
      <div v-for="p in presets" :key="p.key" class="preset-card" @click="usePreset(p.key)"><div class="preset-bar" :style="{background:p.bar}"></div><div class="preset-body"><div class="preset-icon">{{p.icon}}</div><div class="preset-name">{{p.name}}</div><div class="preset-summary" :title="p.desc">{{p.desc}}</div><div class="preset-btn" :style="{background:p.btnBg,color:p.btnColor}">使用此模板</div></div></div>
    </div>
    <div style="display:flex;align-items:center;justify-content:space-between;margin:0 0 10px;"><div style="font-size:15px;font-weight:600;padding-left:10px;border-left:3px solid;border-image:linear-gradient(180deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa) 1;line-height:1.4;">我的配置</div>
      <div v-if="cfgHighlightId" style="display:flex;align-items:center;gap:4px;padding:4px 10px;background:var(--c-accent-light);border-radius:20px;font-size:11px;color:var(--c-accent);">📋 {{cfgName(cfgHighlightId)}}<span @click="cfgHighlightId='';store.load()" style="cursor:pointer;font-weight:700;font-size:14px;line-height:1;" title="清除筛选">&times;</span></div>
      <div style="display:flex;gap:8px;align-items:center;">
        <button class="btn btn-sm" @click="pickImport"><span v-html="icons.download" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>导入</button><input type="file" ref="importInput" @change="doImport" accept=".json" style="display:none">
        <button class="btn btn-sm" :class="confirmingBatch?'':'hover-red'" v-if="store.selectedIds.length" @click="batchDelete" :style="confirmingBatch?{background:'#ff8a8a',color:'#fff',borderColor:'#ff8a8a'}:{}"><span v-if="confirmingBatch">确认删除 {{store.selectedIds.length}}</span><span v-else><span v-html="icons.trash" style="width:12px;height:12px;display:inline-flex;vertical-align:middle;margin-right:3px;"></span>删除({{store.selectedIds.length}})</span></button>
        <button class="btn btn-sm" v-if="store.selectedIds.length" @click="batchExport"><span v-html="icons.export" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>导出({{store.selectedIds.length}})</button>
        <select v-model="cfgFilter" @change="store.page=1" style="width:100px;padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:8px;background:var(--c-surface);cursor:pointer;"><option value="">全部</option><option value="enabled">启用</option><option value="disabled">停用</option></select>
      </div>
    </div>
    <div class="card fill config-table-wrap" style="overflow:hidden;"><div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table>
      <thead><tr><th style="width:30px"><input type="checkbox" @change="toggleAll" :checked="allSelected" style="width:13px;height:13px"></th><th style="width:150px">名称</th><th style="width:130px">模式</th><th style="width:90px">状态</th><th style="width:90px">字段数</th><th style="width:90px">关联任务</th><th style="width:90px">使用次数</th><th style="width:120px">最近调用</th><th style="width:150px">创建时间</th><th style="width:150px">更新时间</th><th style="width:140px">操作</th></tr></thead>
      <tbody><tr v-for="c in filteredPage" :key="c.id" :style="{background:!c.enabled?'#f8f9fb':''}">
        <td><input type="checkbox" :value="c.id" v-model="store.selectedIds" style="width:13px;height:13px"></td>
        <td style="font-weight:600;max-width:150px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" :title="c.name">{{c.name}}</td>
        <td><span :style="{color:c.mode==='public'?'#3b82f6':'#f59e0b'}">{{c.mode==='public'?'公网':'PowerAgent'}}</span></td>
        <td><span style="display:inline-flex;align-items:center;gap:4px;font-size:12px" :style="{color:c.enabled!==false?'#10b981':'#ef4444'}">{{c.enabled!==false?'● 启用':'● 停用'}}</span></td>
        <td>{{c.field_count||0}}</td>
        <td style="font-size:12px"><a href="javascript:void(0)" @click="goTasks(c.id)" style="color:var(--c-accent);font-weight:600">{{cfgTaskCount(c.id)}}</a></td>
        <td>{{c.usage_count||0}}</td>
        <td style="font-size:11px;color:var(--c-text-muted)">{{relTime(c.last_called_at)||'—'}}</td>
        <td style="font-size:12px" v-html="fmtDt(c.created_at)"></td>
        <td style="font-size:12px" v-html="fmtDt(c.updated_at)"></td>
        <td><div class="btn-group">
          <button class="btn btn-xs btn-icon hover-blue" @click="store.openEdit(c)" title="编辑" v-html="icons.edit||'📋'"></button>
          <button class="btn btn-xs btn-icon hover-purple" @click="copyConfig(c.id)" title="复制" v-html="icons.copy||'📋'"></button>
          <button class="btn btn-xs btn-icon" @click="openCfgPopover(c)" :class="c.enabled!==false?'hover-orange':'hover-green'" :title="c.enabled!==false?'停用':'启用'" :style="c.enabled===false?'color:#10b981':''" v-html="c.enabled!==false?(icons.pause||'⏸'):(icons.play||'▶')"></button>
          <button class="btn btn-xs" @click.stop="confirmDelete(c)" :class="confirmingDelete===c.id?'':'btn-icon hover-red'" :style="confirmingDelete===c.id?{background:'#ff8a8a',color:'#fff',borderColor:'#ff8a8a'}:{}">{{confirmingDelete===c.id?'确认删除':''}}<span v-if="confirmingDelete!==c.id" v-html="icons.trash||'🗑'" style="display:inline-flex;"></span></button>
        </div></td>
      </tr></tbody>
    </table></div>
    <div v-if="store.items.length===0"><div class="empty-state"><div class="icon" v-html="icons.config||'⚙'"></div><h3>暂无自定义配置</h3><p>上方预设模板不满足需求？创建你的专属提取规则</p><div class="quick-actions"><button class="btn btn-primary" @click="store.openEdit(null)">＋ 新建配置</button></div></div></div>
    <div class="pagination" style="margin-top:auto" v-if="totalPages>1"><span style="font-size:12px;color:var(--c-text-muted);margin-right:16px">共 {{filtered.length}} 条</span>
      <button :disabled="store.page<=1" @click="store.page--" style="border-radius:6px">◀ 上一页</button>
      <span style="padding:4px 12px;border-radius:6px;font-weight:600" :style="{background:store.page>0?'linear-gradient(135deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa)':'',color:store.page>0?'#fff':''}">第 {{store.page}} 页</span>
      <span style="color:var(--c-text-muted)">/ 共 {{totalPages}} 页</span>
      <button :disabled="store.page>=totalPages" @click="store.page++" style="border-radius:6px">下一页 ▶</button>
      <span style="margin-left:12px;font-size:11px;color:var(--c-text-muted);">跳至</span>
      <input v-model="cfgJumpPage" @keyup.enter="goCfgPage" style="width:40px;padding:2px 6px;border:1px solid var(--c-border);border-radius:4px;text-align:center;font-size:12px;" placeholder="N">
    </div></div>
    <!-- 编辑弹窗 -->
    <div v-if="store.editing" class="modal-overlay" @click.self="store.editing=null"><div class="modal-box" style="max-width:700px"><div class="modal-header"><h3>{{store.editing.id?'编辑配置':'新建配置'}}</h3><button class="btn btn-ghost btn-sm" @click="store.editing=null"><span v-html="icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div><div class="modal-body">
      <div class="form-group"><label class="form-label">名称</label><input v-model="store.editing.name" class="form-input" style="width:100%"></div>
      <div class="form-row"><div class="form-group"><label class="form-label">规则类型</label><select v-model="store.editing.rule_type" class="form-select"><option value="direct">Direct (LLM)</option><option value="regex">Regex (正则)</option></select></div><div class="form-group"><label class="form-label">&nbsp;</label><label class="checkbox-label"><input type="checkbox" v-model="store.editing.block_on_required"> 必填字段缺失阻断</label></div></div>
      <div class="form-group"><label class="form-label">字段定义</label>
        <div v-for="(f,i) in store.editing.fields" :key="i" style="display:flex;gap:6px;align-items:center;margin-bottom:4px"><input v-model="f.name" placeholder="key" class="form-input" style="width:90px"><input v-model="f.label" placeholder="标签" class="form-input" style="width:90px"><select v-model="f.type" class="form-select" style="width:70px"><option value="string">string</option><option value="number">number</option><option value="enum">enum</option></select><label class="checkbox-label"><input type="checkbox" v-model="f.required">必填</label><button class="btn-sm" @click="store.moveField(i,-1)" :disabled="i===0">↑</button><button class="btn-sm" @click="store.moveField(i,1)" :disabled="i===store.editing.fields.length-1">↓</button><button class="btn-sm btn-danger" @click="store.removeField(i)">×</button></div>
        <button class="btn" @click="store.addField">+ 添加字段</button>
      </div>
      <div class="form-group"><label class="form-label">System Prompt</label><textarea v-model="store.editing.system_prompt" class="form-textarea" rows="6" style="min-height:120px;font-size:12px;line-height:1.5;"></textarea></div>
      <div class="form-group"><label class="form-label">User Prompt</label><textarea v-model="store.editing.user_prompt" class="form-textarea" rows="8" style="min-height:160px;font-size:12px;line-height:1.5;"></textarea></div>
      <div class="modal-actions"><button class="btn" @click="store.editing=null">取消</button><button class="btn btn-primary" @click="store.save(store.editing)">保存</button></div>
    </div></div></div>
  </div>
</div>

<!-- ═══ Config Popover ═══ -->
<div class="popover-backdrop" v-if="cfgPopover" @click="cfgPopover=null" @keydown.escape="cfgPopover=null"></div>
<div class="popover-card" v-if="cfgPopover" @keydown.escape="cfgPopover=null" style="max-width:440px;">
  <div class="popover-msg">{{cfgPopover.enabled!==false?'确认停用':'确认启用'}}「{{cfgPopover.name}}」？</div>
  <div v-if="cfgPopover.tasks.length===0&&cfgPopover.enabled!==false" style="font-size:12px;color:var(--c-text-secondary);margin:8px 0 14px;padding:8px 12px;background:#f0f9ff;border-radius:8px;display:flex;align-items:flex-start;gap:6px;"><span>ℹ️</span><div><div>此配置暂无关联任务</div><div style="color:var(--c-text-muted);font-size:11px;">停用后不会影响任何任务执行，可随时重新启用</div></div></div>
  <div v-if="cfgPopover.tasks.length>0&&cfgPopover.enabled!==false" style="margin:8px 0 14px;">
    <div style="font-size:12px;color:var(--c-text-secondary);margin-bottom:8px;">⚠️ 停用后将影响 {{cfgPopover.tasks.length}} 个任务：</div>
    <div style="max-height:180px;overflow-y:auto;border:1px solid var(--c-border-light);border-radius:8px;">
      <div v-for="(t,i) in cfgPopover.showTasks" :key="t.id" style="padding:6px 10px;font-size:12px;border-bottom:1px solid var(--c-border-light);display:flex;align-items:center;gap:6px;">
        <span v-if="t.status==='running'" style="color:#eab308;font-size:14px;">🟡</span>
        <span v-else style="font-size:14px;">📋</span>
        <span style="flex:1;font-weight:500;">{{t.name}}</span>
        <span style="font-size:10px;color:var(--c-text-muted);">{{stLabelShort(t.status)}} · {{schLabelShort(t)}}</span>
      </div>
    </div>
    <div v-if="cfgPopover.runningCount>0" style="font-size:11px;color:#d97706;margin-top:6px;padding:4px 8px;background:#fffbeb;border-radius:4px;">🟡 运行中的任务将继续执行直至完成，但结果可能不完整</div>
    <div v-if="cfgPopover.tasks.length>cfgPopover.showTasks.length" style="font-size:11px;color:var(--c-accent);margin-top:4px;cursor:pointer;" @click="cfgPopover.showAll=!cfgPopover.showAll;cfgPopover.showTasks=cfgPopover.showAll?cfgPopover.tasks:cfgPopover.tasks.slice(0,5)">{{cfgPopover.showAll?'收起':'展开查看全部 '+cfgPopover.tasks.length+' 个 →'}}</div>
  </div>
  <div v-if="cfgPopover.enabled===false" style="font-size:12px;color:var(--c-text-secondary);margin:8px 0 14px;padding:8px 12px;background:#f0fdf4;border-radius:8px;">✅ 启用后关联任务即可正常执行</div>
  <div class="popover-actions">
    <button class="btn btn-sm" @click="cfgPopover=null">取消</button>
    <button class="btn btn-sm" :class="cfgPopover.enabled!==false?'btn-danger':'btn-success'" @click="confirmToggleConfig">{{cfgPopover.enabled!==false?'确认停用':'确认启用'}}</button>
  </div>
</div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useConfigStore } from '../stores/configs.js'
import { useAppStore } from '../stores/app.js'
const store=useConfigStore();const app=useAppStore();const icons=window.Icons||{}
const confirmingDelete=ref(null);const confirmingBatch=ref(false);const activeCard=ref('total');const cfgFilter=ref('');const cfgJumpPage=ref('');const importInput=ref(null);const taskCounts=ref({})
const cfgPopover=ref(null);const allTasks=ref([]);const cfgHighlightId=ref('')
const enabledCount=computed(()=>store.items.filter(c=>c.enabled!==false).length)
const disabledCount=computed(()=>store.items.filter(c=>c.enabled===false).length)
const totalCalls=computed(()=>store.items.reduce((s,c)=>s+(c.usage_count||0),0))
const filtered=computed(()=>{let l=store.items;if(cfgFilter.value==='enabled')l=l.filter(c=>c.enabled!==false);else if(cfgFilter.value==='disabled')l=l.filter(c=>c.enabled===false);return l})
const filteredPage=computed(()=>{const s=(store.page-1)*10;return filtered.value.slice(s,s+10)})
const totalPages=computed(()=>Math.max(1,Math.ceil(filtered.value.length/10)))
const allSelected=computed(()=>filteredPage.value.length>0&&filteredPage.value.every(c=>store.selectedIds.includes(c.id)))
const presets=[{key:'blank',bar:'linear-gradient(135deg,#9ca3af,#6b7280)',icon:'📋',name:'空白基底',desc:'无预设字段 · 从零开始构建提取规则',btnBg:'#f3f4f6',btnColor:'#6b7280'},{key:'interrogation',bar:'linear-gradient(135deg,#3b82f6,#6366f1)',icon:'📄',name:'笔录结构化',desc:'8个字段 · 嫌疑人姓名/身份证号/涉案金额等',btnBg:'#eff6ff',btnColor:'#3b82f6'},{key:'police',bar:'linear-gradient(135deg,#f59e0b,#f97316)',icon:'🚔',name:'警情分类提取',desc:'5个字段 · 警情类型/发生地点/涉案人员等',btnBg:'#fff7ed',btnColor:'#f59e0b'},{key:'finance',bar:'linear-gradient(135deg,#10b981,#34d399)',icon:'💰',name:'金额提取',desc:'3个字段 · 金额/币种/交易时间 · 正则模式',btnBg:'#ecfdf5',btnColor:'#10b981'},{key:'personnel',bar:'linear-gradient(135deg,#ec4899,#f472b6)',icon:'👤',name:'人员类要素',desc:'6个字段 · 姓名/身份证号/手机号/住址等',btnBg:'#fdf2f8',btnColor:'#ec4899'},{key:'communication',bar:'linear-gradient(135deg,#06b6d4,#22d3ee)',icon:'📱',name:'通讯媒介提取',desc:'5个字段 · 手机号/QQ/微信/邮箱等',btnBg:'#ecfeff',btnColor:'#06b6d4'}]
onMounted(async()=>{store.load();try{const r=await app.api('/api/v1/extraction/tasks?days=999');const tasks=(await r.json()).tasks||[];tasks.forEach(t=>{if(t.config_id)taskCounts.value[t.config_id]=(taskCounts.value[t.config_id]||0)+1});allTasks.value=tasks}catch(e){}})
function cfgTaskCount(cid){return taskCounts.value[cid]||0}
function fmtDt(ts){if(!ts)return'';const d=ts.slice(0,10);const t=ts.slice(11,19);return'<span style="font-size:12px;">'+d+'</span> <span style="font-size:10px;color:var(--c-text-muted);">'+t+'</span>'}
function relTime(ts){if(!ts)return'';const d=new Date(ts);if(isNaN(d.getTime()))return ts?.slice(0,10);const diff=Date.now()-d,m=Math.floor(diff/60000);if(m<60)return m<=1?'刚刚':m+'分钟前';if(m<1440)return Math.floor(m/60)+'小时前';return Math.floor(m/1440)+'天前'}
function toggleAll(){if(allSelected.value)store.selectedIds=store.selectedIds.filter(id=>!filteredPage.value.some(c=>c.id===id));else filteredPage.value.forEach(c=>{if(!store.selectedIds.includes(c.id))store.selectedIds.push(c.id)})}
function goCfgPage(){const n=Math.min(totalPages.value,Math.max(1,parseInt(cfgJumpPage.value)||1));store.page=n;cfgJumpPage.value=''}
function confirmDelete(c){if(confirmingDelete.value===c.id){store.remove(c.id);confirmingDelete.value=null}else confirmingDelete.value=c.id}
async function batchDelete(){if(!confirmingBatch.value){confirmingBatch.value=true;setTimeout(()=>confirmingBatch.value=false,3000);return};for(const id of store.selectedIds){try{await app.api('/api/v1/extraction/configs/'+id,{method:'DELETE'})}catch(e){}};store.selectedIds=[];confirmingBatch.value=false;store.load()}
async function batchExport(){const all=[];for(const id of store.selectedIds){all.push(await(await app.api('/api/v1/extraction/configs/'+id)).json())};const b=new Blob([JSON.stringify(all,null,2)],{type:'application/json'});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='configs.json';a.click()}
function pickImport(){importInput.value.click()}
async function doImport(e){const f=e.target.files[0];if(!f)return;try{const list=JSON.parse(await f.text());if(!Array.isArray(list))return;for(const item of list){delete item.id;delete item.created_at;delete item.updated_at;item.enabled=true;try{await app.api('/api/v1/extraction/configs',{method:'POST',body:item})}catch(ex){}};store.load()}catch(ex){};e.target.value=''}
async function copyConfig(id){try{const d=await(await app.api('/api/v1/extraction/configs/'+id)).json();const base=(d.name||'')+' (副本)';let nm=base,n=1;while(store.items.some(x=>x.name===nm)){n++;nm=base+n};d.name=nm;delete d.id;await app.api('/api/v1/extraction/configs',{method:'POST',body:d});store.load()}catch(e){}}
function goTasks(cid){cfgHighlightId.value=cid;store.filter=cid;app.activeTab='tasks'}
function usePreset(key){store.openEdit(null);const d={blank:{fields:[],system_prompt:'你是一位专业的数据提取助手。请从以下内容中提取指定字段，以 JSON 格式返回。',user_prompt:'请提取:\n\n{{content}}\n\n字段:\n{{field_definitions}}'}};const p=d[key];if(p){store.editing.fields=p.fields||[];store.editing.system_prompt=p.system_prompt;store.editing.user_prompt=p.user_prompt}}

// ── Config Popover ──
async function openCfgPopover(c){
  const tasks=allTasks.value.filter(t=>t.config_id===c.id)
  const runningCount=tasks.filter(t=>t.status==='running').length
  cfgPopover.value={id:c.id,name:c.name,enabled:c.enabled,tasks:tasks,showTasks:tasks.slice(0,5),runningCount:runningCount,showAll:false}
}

async function confirmToggleConfig(){
  const p=cfgPopover.value;cfgPopover.value=null
  const c=store.items.find(x=>x.id===p.id);if(c)await doToggleConfig(c)
}

async function doToggleConfig(c){
  try{await app.api(`/api/v1/extraction/configs/${c.id}/toggle`,{method:'POST'});store.load()}catch(e){app.t('操作失败','error')}
}

function stLabelShort(st){const m={pending:'待执行',running:'运行中',completed:'完成',failed:'失败',paused:'已暂停',partial:'部分完成',cancelled:'已取消'};return m[st]||st||'-'}
function schLabelShort(t){const st=t.schedule_type||t.exec_settings?.schedule_type;if(!st||st==='once')return'一次';const m={hourly:'每小时',daily:'每天',weekly:'每周',cron:'Cron'};return m[st]||st}
</script>
<style scoped>
.configs-view{display:flex;flex-direction:column;flex:1;min-height:0;overflow-y:auto}
</style>
