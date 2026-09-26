<template>
<div class="configs-view">
  <div class="main-header"><div><h2>提取配置</h2><p>定义目标输出字段与提示词模板 — 让模型按你的规则提取</p></div><button class="btn btn-primary" @click="store.openEdit(null)">＋ 新建配置</button></div>
  <div class="main-body" style="overflow-y:auto">
    <div class="stat-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:16px;">
      <div class="stat-card" @click="activeCard='total';cfgFilter='';store.page=1" style="border-left:4px solid #3b82f6;cursor:pointer;" :style="{background:activeCard==='total'?'rgba(59,130,246,.06)':''}"><div class="stat-icon" style="color:#3b82f6">📋</div><div class="stat-val" style="color:var(--c-text)">{{store.items.length}}</div><div class="stat-lbl">总配置数</div></div>
      <div class="stat-card" @click="activeCard='enabled';cfgFilter='enabled';store.page=1" style="border-left:4px solid #10b981;cursor:pointer;" :style="{background:activeCard==='enabled'?'rgba(16,185,129,.06)':''}"><div class="stat-icon" style="color:#10b981">●</div><div class="stat-val" style="color:#10b981">{{enabledCount}}</div><div class="stat-lbl">已启用 · 活跃</div></div>
      <div class="stat-card" @click="activeCard='disabled';cfgFilter='disabled';store.page=1" style="border-left:4px solid #ef4444;cursor:pointer;" :style="{background:activeCard==='disabled'?'rgba(239,68,68,.06)':''}"><div class="stat-icon" style="color:#ef4444">●</div><div class="stat-val" style="color:#ef4444">{{disabledCount}}</div><div class="stat-lbl">已停用 · 静默</div></div>
      <div class="stat-card" @click="goToTasksFromCalls" style="border-left:4px solid #8b5cf6;cursor:pointer;" :style="{background:activeCard==='calls'?'rgba(139,92,246,.06)':''}"><div class="stat-icon" style="color:#8b5cf6">⚡</div><div class="stat-val" style="color:#8b5cf6">{{totalCalls}}</div><div class="stat-lbl">累计调用</div></div>
    </div>
    <div style="font-size:15px;font-weight:600;margin-bottom:10px;padding-left:10px;border-left:3px solid;border-image:linear-gradient(180deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa) 1;line-height:1.4;">预设模板</div>
    <div class="preset-grid">
      <div v-for="p in presets" :key="p.key" class="preset-card" @click="usePreset(p.key)"><div class="preset-bar" :style="{background:p.bar}"></div><div class="preset-body"><div class="preset-icon">{{p.icon}}</div><div class="preset-name">{{p.name}}</div><div class="preset-summary" :title="p.desc">{{p.desc}}</div><div class="preset-btn" :style="{background:p.btnBg,color:p.btnColor}">使用此模板</div></div></div>
    </div>
    <div style="display:flex;align-items:center;justify-content:space-between;margin:0 0 10px;"><div style="font-size:15px;font-weight:600;padding-left:10px;border-left:3px solid;border-image:linear-gradient(180deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa) 1;line-height:1.4;">我的配置</div><div v-if="cfgHighlightId" style="display:flex;align-items:center;gap:4px;padding:4px 10px;background:var(--c-accent-light);border-radius:20px;font-size:11px;color:var(--c-accent);white-space:nowrap;">📋 {{cfgName(cfgHighlightId)}}<span @click="cfgHighlightId='';store.load()" style="cursor:pointer;margin-left:2px;font-weight:700;font-size:14px;line-height:1;" title="清除筛选">&times;</span></div><div style="display:flex;gap:8px;align-items:center;">
        <button class="btn btn-sm" @click="pickImport" style="display:inline-flex;align-items:center;gap:5px;"><span v-html="app.icons.export" style="width:13px;height:13px;display:inline-flex;align-items:center;transform:rotate(180deg);"></span>导入</button><input type="file" ref="importInput" @change="doImport" accept=".json" style="display:none">
        <button class="btn btn-sm" :class="confirmingBatch?'':'hover-red'" v-if="store.selectedIds.length" @click="batchDelete" :style="confirmingBatch?{background:'#ff8a8a',color:'#fff',borderColor:'#ff8a8a',display:'inline-flex',alignItems:'center',gap:'5px'}:{display:'inline-flex',alignItems:'center',gap:'5px'}"><span v-if="confirmingBatch">确认删除 {{store.selectedIds.length}}</span><span v-else style="display:inline-flex;align-items:center;gap:5px;"><span v-html="app.icons.trash" style="width:13px;height:13px;display:inline-flex;align-items:center;flex-shrink:0;"></span>删除({{store.selectedIds.length}})</span></button>
        <button class="btn btn-sm" v-if="store.selectedIds.length" @click="batchExport" style="display:inline-flex;align-items:center;gap:5px;"><span v-html="app.icons.export" style="width:13px;height:13px;display:inline-flex;align-items:center;flex-shrink:0;"></span>导出({{store.selectedIds.length}})</button>
        <select v-model="cfgFilter" @change="store.page=1" style="width:100px;padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:8px;background:var(--c-surface);cursor:pointer;"><option value="">全部</option><option value="enabled">启用</option><option value="disabled">停用</option></select>
      </div>
    </div>
    <div class="card fill config-table-wrap" style="overflow:hidden;border-radius:12px;"><div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table style="border-collapse:collapse;">
      <thead><tr><th style="width:30px"><input type="checkbox" @change="toggleAll" :checked="allSelected" style="width:13px;height:13px"></th><th style="width:180px">名称</th><th style="width:90px">状态</th><th style="width:90px">字段数</th><th style="width:90px">关联任务</th><th style="width:90px">使用次数</th><th style="width:120px">最近调用</th><th style="width:150px">创建时间</th><th style="width:150px">更新时间</th><th style="width:140px">操作</th></tr></thead>
      <tbody><tr v-for="c in filteredPage" :key="c.id" class="hover-row" :style="{background:!c.enabled?'#f8f9fb':'',opacity:!c.enabled?'.7':'1'}">
        <td><input type="checkbox" :value="c.id" v-model="store.selectedIds" style="width:13px;height:13px"></td>
        <td style="font-weight:600;max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" :title="c.name">{{c.name}}</td>
        <td><span style="display:inline-flex;align-items:center;gap:4px;font-size:12px" :style="{color:c.enabled!==false?'#10b981':'#ef4444'}">{{c.enabled!==false?'● 启用':'● 停用'}}</span></td>
        <td>{{c.field_count||0}}</td>
        <td style="font-size:12px"><a href="javascript:void(0)" @click="goTasks(c.id)" style="color:var(--c-accent);font-weight:600">{{cfgTaskCount(c.id)}}</a></td>
        <td>{{c.usage_count||0}}</td>
        <td style="font-size:11px;color:var(--c-text-muted)">{{relTime(c.last_called_at)||'—'}}</td>
        <td style="font-size:12px" v-html="fmtDt(c.created_at)"></td>
        <td style="font-size:12px" v-html="fmtDt(c.updated_at)"></td>
        <td><div class="btn-group">
          <button class="btn btn-xs btn-icon hover-blue" @click="store.openEdit(c)" title="编辑" v-html="app.icons.edit||'📋'"></button>
          <button class="btn btn-xs btn-icon hover-purple" @click="copyConfig(c.id)" title="复制" v-html="app.icons.copy||'📋'"></button>
          <button class="btn btn-xs btn-icon" @click="openCfgPopover(c)" :class="c.enabled!==false?'hover-orange':'hover-green'" :title="c.enabled!==false?'停用':'启用'" :style="c.enabled===false?'color:#10b981':''" v-html="c.enabled!==false?(app.icons.pause||'⏸'):(app.icons.play||'▶')"></button>
          <button class="btn btn-xs" @click.stop="confirmDelete(c)" :class="confirmingDelete===c.id?'':'btn-icon hover-red'" :style="confirmingDelete===c.id?{background:'#ff8a8a',color:'#fff',borderColor:'#ff8a8a'}:{}">{{confirmingDelete===c.id?'确认删除':''}}<span v-if="confirmingDelete!==c.id" v-html="app.icons.trash||'🗑'" style="display:inline-flex;"></span></button>
        </div></td>
      </tr></tbody>
    </table></div>
    <ExtractConfigGuide v-if="store.items.length===0" @create="store.openEdit(null)" />
    <div class="pagination" style="margin-top:auto" v-if="totalPages>1"><span style="font-size:12px;color:var(--c-text-muted);margin-right:16px">共 {{filtered.length}} 条</span>
      <button :disabled="store.page<=1" @click="store.page--" style="border-radius:6px">◀ 上一页</button>
      <span style="padding:4px 12px;border-radius:6px;font-weight:600" :style="{background:store.page>0?'linear-gradient(135deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa)':'',color:store.page>0?'#fff':''}">第 {{store.page}} 页</span>
      <span style="color:var(--c-text-muted)">/ 共 {{totalPages}} 页</span>
      <button :disabled="store.page>=totalPages" @click="store.page++" style="border-radius:6px">下一页 ▶</button>
      <span style="margin-left:12px;font-size:11px;color:var(--c-text-muted);">跳至</span>
      <input v-model="cfgJumpPage" @keyup.enter="goCfgPage" style="width:40px;padding:2px 6px;border:1px solid var(--c-border);border-radius:4px;text-align:center;font-size:12px;" placeholder=""><span style="font-size:11px;color:var(--c-text-muted);margin-left:2px;">页</span>
    </div></div>
    <!-- 编辑弹窗 -->
    <div v-if="store.editing" class="modal-overlay" @click.self="store.editing=null"><div class="modal-box"><div class="modal-header"><h3>{{store.editing.id?'编辑配置':'新建配置'}}</h3><button class="btn btn-ghost btn-sm" @click="store.editing=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div><div class="modal-body">
      <div class="form-group"><label class="form-label">名称</label><input v-model="store.editing.name" class="form-input" style="width:100%"></div>
      <div class="form-group"><label class="form-label">字段定义</label>
        <div style="border:1px solid var(--c-border);border-radius:8px;padding:8px;margin-bottom:6px;background:var(--c-surface-alt);overflow-x:auto;">
          <div class="field-row" style="font-size:10.5px;color:var(--c-text-muted);font-weight:600;margin-bottom:4px;white-space:nowrap;"><span style="width:24px;flex-shrink:0;"></span><span style="width:65px;flex-shrink:0;">字段名</span><span style="width:60px;flex-shrink:0;">标签</span><span style="width:55px;flex-shrink:0;">类型</span><span style="width:30px;flex-shrink:0;">必填</span><span style="width:34px;flex-shrink:0;">敏感</span><span style="width:105px;flex-shrink:0;">校验/枚举值</span><span style="flex:1;min-width:60px;">说明</span><span style="width:24px;flex-shrink:0;"></span></div>
          <div class="field-row" v-for="(f,i) in store.editing.fields" :key="i" style="white-space:nowrap;">
            <span style="width:24px;flex-shrink:0;display:flex;flex-direction:column;gap:1px;"><button class="btn btn-xs btn-ghost" @click="store.moveField(i,-1)" :disabled="i===0" style="padding:0 3px;line-height:1;">▲</button><button class="btn btn-xs btn-ghost" @click="store.moveField(i,1)" :disabled="i===store.editing.fields.length-1" style="padding:0 3px;line-height:1;">▼</button></span>
            <input v-model="f.name" style="width:65px;flex-shrink:0;" placeholder="name"><input v-model="f.label" style="width:60px;flex-shrink:0;" placeholder="标签"><select v-model="f.type" style="width:55px;flex-shrink:0;font-size:10.5px;"><option value="string">string</option><option value="number">number</option><option value="date">date</option><option value="enum">enum</option><option value="boolean">boolean</option><option value="array">array</option></select>
            <label style="width:30px;flex-shrink:0;text-align:center;font-size:14px;"><input type="checkbox" v-model="f.required"></label><label style="width:34px;flex-shrink:0;text-align:center;font-size:14px;" title="PIPL 敏感字段（身份证/手机号/住址等）：抽出值命中即转人工审核，确认后才可落库"><input type="checkbox" v-model="f.sensitive"></label>
            <input v-if="f.type!=='enum'" v-model="f.validation" style="width:105px;flex-shrink:0;" placeholder="校验正则"><input v-if="f.type==='enum'" v-model="f.enum_values" style="width:105px;flex-shrink:0;" placeholder="诈骗,盗窃,抢劫"><input v-model="f.description" style="flex:1;min-width:60px;" placeholder="字段说明"><button class="btn btn-xs btn-danger" @click="store.removeField(i)">✕</button>
          </div>
          <div style="text-align:center;padding:8px;cursor:pointer;border-top:1px dashed var(--c-border);color:var(--c-accent);font-size:13px;font-weight:500;" @click="store.addField">＋ 点击添加字段</div>
        </div></div>
      <div class="form-row"><div class="form-group"><label class="form-label">规则类型</label><select class="form-select" v-model="store.editing.rule_type"><option value="direct">直接映射 (LLM提取)</option><option value="regex">正则提取 (无LLM)</option></select></div><div class="form-group" style="display:flex;align-items:flex-end;padding-bottom:16px;"><label style="font-size:12px;cursor:pointer;"><input type="checkbox" v-model="store.editing.block_on_required"> 必填缺失直接标记失败</label></div></div>
      <div class="form-group"><label class="form-label">系统提示词</label><textarea v-model="store.editing.system_prompt" class="form-textarea" rows="3" style="font-family:SF Mono,monospace;font-size:12px;"></textarea></div>
      <div class="form-group"><label class="form-label">用户提示词模板</label><textarea v-model="store.editing.user_prompt" class="form-textarea" rows="2" style="font-family:SF Mono,monospace;font-size:12px;"></textarea></div>
      <div class="form-row"><div class="form-group"><label class="form-label">输出示例 (JSON)</label><textarea v-model="store.editing.output_example" class="form-textarea" rows="3" style="font-family:SF Mono,monospace;font-size:12px;"></textarea></div></div>
      <div class="modal-footer"><button class="btn btn-sm" @click="store.editing=null">取消</button><button class="btn btn-primary" @click="store.save(store.editing)">{{store.editing.id?'保存修改':'创建配置'}}</button></div>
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
import { useTaskStore } from '../stores/tasks.js'
import ExtractConfigGuide from '../components/ExtractConfigGuide.vue'
const store=useConfigStore();const app=useAppStore()
const confirmingDelete=ref(null);const confirmingBatch=ref(false);const activeCard=ref('total');const cfgFilter=ref('');const cfgJumpPage=ref('');const importInput=ref(null);const taskCounts=ref({})
const cfgPopover=ref(null);const allTasks=ref([]);const cfgHighlightId=ref('')
const enabledCount=computed(()=>store.items.filter(c=>c.enabled!==false).length)
const disabledCount=computed(()=>store.items.filter(c=>c.enabled===false).length)
const totalCalls=computed(()=>store.items.reduce((s,c)=>s+(c.usage_count||0),0))
const filtered=computed(()=>{let l=store.items;if(cfgFilter.value==='enabled')l=l.filter(c=>c.enabled!==false);else if(cfgFilter.value==='disabled')l=l.filter(c=>c.enabled===false);return l})
const filteredPage=computed(()=>{const s=(store.page-1)*10;return filtered.value.slice(s,s+10)})
const totalPages=computed(()=>Math.max(1,Math.ceil(filtered.value.length/10)))
const allSelected=computed(()=>filteredPage.value.length>0&&filteredPage.value.every(c=>store.selectedIds.includes(c.id)))
const presets=[{key:'blank',bar:'linear-gradient(135deg,#9ca3af,#6b7280)',icon:'📋',name:'空白基底',desc:'无预设字段 · 从零开始构建提取规则',btnBg:'#f3f4f6',btnColor:'#6b7280'},{key:'interrogation',bar:'linear-gradient(135deg,#3b82f6,#6366f1)',icon:'📄',name:'笔录结构化',desc:'8个字段 · 嫌疑人姓名/身份证号/涉案金额等',btnBg:'#eff6ff',btnColor:'#3b82f6'},{key:'police',bar:'linear-gradient(135deg,#f59e0b,#f97316)',icon:'🚔',name:'警情分类提取',desc:'5个字段 · 警情类型/发生地点/涉案人员等',btnBg:'#fff7ed',btnColor:'#f59e0b'},{key:'finance',bar:'linear-gradient(135deg,#10b981,#34d399)',icon:'💰',name:'金额提取',desc:'3个字段 · 金额/币种/交易时间 · 正则模式',btnBg:'#ecfdf5',btnColor:'#10b981'},{key:'personnel',bar:'linear-gradient(135deg,#ec4899,#f472b6)',icon:'👤',name:'人员类要素',desc:'6个字段 · 姓名/身份证号/手机号/住址等',btnBg:'#fdf2f8',btnColor:'#ec4899'},{key:'communication',bar:'linear-gradient(135deg,#06b6d4,#22d3ee)',icon:'📱',name:'通讯媒介类提取',desc:'5个字段 · 手机号/QQ/微信/邮箱等',btnBg:'#ecfeff',btnColor:'#06b6d4'}]
onMounted(async()=>{store.load();try{const r=await app.api('/api/v1/extraction/tasks?days=999');const tasks=(await r.json()).tasks||[];tasks.forEach(t=>{if(t.config_id)taskCounts.value[t.config_id]=(taskCounts.value[t.config_id]||0)+1});allTasks.value=tasks}catch(e){}})
function cfgTaskCount(cid){return taskCounts.value[cid]||0}
function fmtDt(ts){if(!ts)return'';const d=ts.slice(0,10);const t=ts.slice(11,19);return'<span style="font-size:12px;">'+d+'</span> <span style="font-size:10px;color:var(--c-text-muted);">'+t+'</span>'}
function relTime(ts){if(!ts)return'';const d=new Date(ts);if(isNaN(d.getTime()))return ts?.slice(0,10);const diff=Date.now()-d,m=Math.floor(diff/60000);if(m<60)return m<=1?'刚刚':m+'分钟前';if(m<1440)return Math.floor(m/60)+'小时前';return Math.floor(m/1440)+'天前'}
function toggleAll(){if(allSelected.value)store.selectedIds=store.selectedIds.filter(id=>!filteredPage.value.some(c=>c.id===id));else filteredPage.value.forEach(c=>{if(!store.selectedIds.includes(c.id))store.selectedIds.push(c.id)})}
function goCfgPage(){const n=Math.min(totalPages.value,Math.max(1,parseInt(cfgJumpPage.value)||1));store.page=n;cfgJumpPage.value=''}
function confirmDelete(c){if(confirmingDelete.value===c.id){store.remove(c.id);confirmingDelete.value=null}else confirmingDelete.value=c.id}
/* 批量：逐条请求 ⇒ 逐条成败。**部分成功必须说出来**（否则用户以为全成了），
   全失败用 error、部分失败用 warning（同一档 8s，见 stores/app.js 顶部）。全成功不弹：列表已刷新。 */
async function batchDelete(){if(!confirmingBatch.value){confirmingBatch.value=true;setTimeout(()=>confirmingBatch.value=false,3000);return};let ok=0,fail=0,first='';for(const id of store.selectedIds){try{await app.api('/api/v1/extraction/configs/'+id,{method:'DELETE'});ok++}catch(e){fail++;if(!first)first=e.message||'删除失败'}};store.selectedIds=[];confirmingBatch.value=false;store.load();if(fail)app.t(`删除 ${ok} 个，${fail} 个失败（${first}）`,ok?'warning':'error')}
/* 只读导出：失败必须弹 —— 用户点的是「导出」，失败时**浏览器不会有任何反应**（拿不到文件），
   静默等于「点了没用」。 */
async function batchExport(){try{const all=[];for(const id of store.selectedIds){all.push(await(await app.api('/api/v1/extraction/configs/'+id)).json())};const b=new Blob([JSON.stringify(all,null,2)],{type:'application/json'});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='configs.json';a.click()}catch(e){app.t(e.message||'导出失败','error')}}
function pickImport(){importInput.value.click()}
/* 🔴 这里原来是**双层空 catch**：文件不是 JSON、顶层不是数组、单条 POST 失败（例如 `block_on_required`
   写成了字符串 ⇒ 服务端 400）三种情形**全都静默**，用户看到的是「选了文件、什么也没发生」。
   现在三层各自说清楚：文件读不出来 / 顶层形状不对 / 逐条成败（部分成功用 warning，并带上第一条的原因）。 */
async function doImport(e){const f=e.target.files[0];if(!f)return;try{const list=JSON.parse(await f.text());if(!Array.isArray(list)){app.t('导入文件格式不对：顶层应是配置数组','error');return}let ok=0,fail=0,first='';for(const item of list){delete item.id;delete item.created_at;delete item.updated_at;item.enabled=true;try{await app.api('/api/v1/extraction/configs',{method:'POST',body:item});ok++}catch(ex){fail++;if(!first)first=(item.name||'未命名')+'：'+(ex.message||'导入失败')}};store.load();if(fail)app.t(`导入 ${ok} 个，${fail} 个失败（${first}）`,ok?'warning':'error')}catch(ex){app.t('导入失败：'+(ex.message||'文件读不出来'),'error')}finally{e.target.value=''}}
async function copyConfig(id){try{const d=await(await app.api('/api/v1/extraction/configs/'+id)).json();const base=(d.name||'')+' (副本)';let nm=base,n=1;while(store.items.some(x=>x.name===nm)){n++;nm=base+n};d.name=nm;delete d.id;await app.api('/api/v1/extraction/configs',{method:'POST',body:d});store.load()}catch(e){app.t(e.message||'复制配置失败','error')}}
function goTasks(cid){cfgHighlightId.value=cid;const ts=useTaskStore();ts.filter.status='';ts.filter.type='';ts.filter.search='';ts.filter.source='';ts.filter.config_id=cid;ts.page=1;app.activeTab='tasks';ts.load()}
function goToTasksFromCalls(){activeCard.value='calls';const ts=useTaskStore();ts.resetFilter();app.activeTab='tasks'}
function usePreset(type){
  const presets={interrogation:{name:'笔录结构化 v1',mode:'public',fields:[{name:'suspect_name',label:'嫌疑人姓名',type:'string',required:true,validation:'',description:'主要嫌疑人姓名'},{name:'id_card',label:'身份证号',type:'string',required:true,validation:'\\d{17}[\\dXx]',description:'18位身份证号',sensitive:true},{name:'amount',label:'涉案金额',type:'number',required:false,validation:'',description:'统一转为数字(元)'},{name:'crime_type',label:'案件类型',type:'enum',required:false,validation:'诈骗,盗窃,抢劫,故意伤害,其他',description:'从枚举中选择'},{name:'record_time',label:'笔录时间',type:'date',required:false,validation:'',description:'YYYY-MM-DD HH:mm:ss'},{name:'location',label:'笔录地点',type:'string',required:false,validation:'',description:''},{name:'suspect_gender',label:'嫌疑人性别',type:'enum',required:false,validation:'男,女',description:''},{name:'suspect_dob',label:'出生日期',type:'date',required:false,validation:'',description:''}],system_prompt:'你是一位专业的案件信息提取助手。请从以下笔录内容中提取指定字段，以JSON格式返回。不要添加任何解释，只返回JSON。',user_prompt:'请从以下笔录中提取信息：\n\n{{content}}\n\n字段：\n{{field_definitions}}',rule_type:'direct',block_on_required:false,output_example:'{"suspect_name":"张三","id_card":"330483199001011234","amount":50000,"crime_type":"诈骗","record_time":"2026-07-10 14:30:00","location":"杭州市西湖区","suspect_gender":"男","suspect_dob":"1990-01-01"}'},
    police:{name:'警情分类提取 v1',mode:'public',fields:[{name:'incident_type',label:'警情类型',type:'enum',required:true,validation:'盗窃,抢劫,诈骗,打架斗殴,交通事故,求助,其他',description:''},{name:'location',label:'发生地点',type:'string',required:true,validation:'',description:''},{name:'persons',label:'涉案人员',type:'string',required:false,validation:'',description:'多人用逗号分隔'},{name:'report_time',label:'报警时间',type:'date',required:true,validation:'',description:'YYYY-MM-DD HH:mm:ss'},{name:'resolution',label:'处置结果',type:'string',required:false,validation:'',description:''}],system_prompt:'你是一位警情分析助手。请从以下警情描述中提取关键字段，以JSON格式返回。',user_prompt:'请提取：\n\n{{content}}\n\n字段：\n{{field_definitions}}',rule_type:'direct',block_on_required:true,output_example:'{"incident_type":"盗窃","location":"杭州市西湖区","persons":"张三,李四","report_time":"2026-07-10 14:30:00","resolution":"已处理"}'},
    finance:{name:'金额提取 v1',mode:'public',fields:[{name:'amount',label:'金额',type:'number',required:true,validation:'',description:'统一转为数字(元)'},{name:'currency',label:'币种',type:'enum',required:false,validation:'人民币,美元,欧元,港币,日元',description:''},{name:'transaction_time',label:'交易时间',type:'date',required:false,validation:'',description:'YYYY-MM-DD HH:mm:ss'}],system_prompt:'请从文本中提取金额信息，以JSON格式返回。金额单位统一为"元"。',user_prompt:'请提取金额：\n\n{{content}}\n\n字段：\n{{field_definitions}}',rule_type:'regex',block_on_required:false,output_example:'{"amount":50000,"currency":"人民币","transaction_time":"2026-07-10 14:30:00"}'},
    blank:{name:'',mode:'public',fields:[],system_prompt:'',user_prompt:'',rule_type:'direct',block_on_required:false,output_example:''},
    personnel:{name:'人员类要素 v1',mode:'public',fields:[{name:'name',label:'姓名',type:'string',required:true,validation:'',description:''},{name:'gender',label:'性别',type:'enum',required:false,validation:'男,女',description:''},{name:'dob',label:'出生日期',type:'date',required:false,validation:'',description:'YYYY-MM-DD'},{name:'id_card',label:'身份证号',type:'string',required:false,validation:'\\d{17}[\\dXx]',description:'18位',sensitive:true},{name:'phone',label:'手机号',type:'string',required:false,validation:'1\\d{10}',description:'11位手机号',sensitive:true},{name:'address',label:'住址',type:'string',required:false,validation:'',description:'',sensitive:true}],system_prompt:'你是一位信息提取助手。请从以下内容中提取人员相关要素，以JSON格式返回。',user_prompt:'请提取人员信息：\n\n{{content}}\n\n字段：\n{{field_definitions}}',rule_type:'direct',block_on_required:false,output_example:'{"name":"张三","gender":"男","dob":"1990-01-01","id_card":"330483199001011234","phone":"13800138000","address":"杭州市西湖区"}'},
    communication:{name:'通讯媒介提取 v1',mode:'public',fields:[{name:'phone',label:'手机号',type:'string',required:true,validation:'1\\d{10}',description:'11位手机号',sensitive:true},{name:'qq',label:'QQ号',type:'string',required:false,validation:'\\d{5,12}',description:'5-12位数字'},{name:'wechat',label:'微信号',type:'string',required:false,validation:'',description:''},{name:'email',label:'邮箱',type:'string',required:false,validation:'',description:''},{name:'platform',label:'社交平台',type:'enum',required:false,validation:'微信,QQ,微博,抖音,快手,小红书,其他',description:''}],system_prompt:'你是一位通讯信息提取助手。请从以下内容中提取通讯媒介相关信息，以JSON格式返回。',user_prompt:'请提取通讯信息：\n\n{{content}}\n\n字段：\n{{field_definitions}}',rule_type:'direct',block_on_required:false,output_example:'{"phone":"13800138000","qq":"12345678","wechat":"wxid_abc","email":"test@example.com","platform":"微信"}'}}
  const p=presets[type];if(!p)return
  store.openEdit(null)
  const d=JSON.parse(JSON.stringify(p))
  store.editing.name=d.name;store.editing.mode=d.mode||'public';store.editing.fields=d.fields||[];store.editing.system_prompt=d.system_prompt||'';store.editing.user_prompt=d.user_prompt||'';store.editing.output_example=d.output_example||'';store.editing.rule_type=d.rule_type||'direct';store.editing.block_on_required=d.block_on_required||false
}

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
  try{await app.api(`/api/v1/extraction/configs/${c.id}/toggle`,{method:'POST'});store.load()}catch(e){app.t(e.message||'启停失败','error')}
}

function stLabelShort(st){const m={pending:'待执行',running:'运行中',completed:'完成',failed:'失败',paused:'已暂停',partial:'部分完成',cancelled:'已取消'};return m[st]||st||'-'}
function schLabelShort(t){const st=t.schedule_type||t.exec_settings?.schedule_type;if(!st||st==='once')return'一次';const m={hourly:'每小时',daily:'每天',weekly:'每周',cron:'Cron'};return m[st]||st}
</script>
<style scoped>
.configs-view{display:flex;flex-direction:column;flex:1;min-height:0;overflow-y:auto}
</style>
