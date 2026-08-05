<template>
<div class="review-desk">
  <div class="main-header"><div><h2>数据审校</h2><p>对照原文逐条审校提取结果 · ↑↓ 切换 · Enter 通过 · R 驳回 · T 转派</p></div></div>
  <div class="main-body" style="padding:12px 16px;">
    <div style="display:flex;gap:10px;height:100%;">
      <!-- LEFT -->
      <div style="flex:0 0 300px;display:flex;flex-direction:column;overflow:hidden;min-width:200px;">
        <div style="display:flex;gap:0;padding:4px 8px;border-bottom:1px solid var(--c-border-light);flex-shrink:0;">
          <div v-for="f in [{v:'',l:'全部'},{v:'pending',l:'待审核'},{v:'approved',l:'已通过'},{v:'rejected',l:'已驳回'}]" :key="f.v" @click="statusFilter=f.v;page=1" style="flex:1;text-align:center;padding:4px 0;font-size:11px;cursor:pointer;border-radius:4px;transition:all .15s;" :style="{background:statusFilter===f.v?'var(--c-accent-light)':'',color:statusFilter===f.v?'var(--c-accent)':'var(--c-text-muted)',fontWeight:statusFilter===f.v?600:400}">{{f.l}}</div>
        </div>
        <div style="display:flex;gap:4px;padding:6px 8px;border-bottom:1px solid var(--c-border-light);flex-shrink:0;">
          <div style="position:relative;flex:1;"><input class="form-input" v-model="search" @input="page=1" placeholder="搜索任务/文档..." style="padding:5px 8px 5px 24px;font-size:11px;border-radius:6px;"><span v-html="icons.search||'🔍'" style="position:absolute;left:6px;top:50%;transform:translateY(-50%);width:12px;height:12px;display:inline-flex;align-items:center;justify-content:center;color:var(--c-text-muted);"></span></div>
          <button class="btn btn-xs" @click="expandAll" style="font-size:10px;">展开</button>
          <button class="btn btn-xs" @click="collapseAll" style="font-size:10px;">收起</button>
          <button class="btn btn-xs" @click="myOnly=!myOnly;page=1" :style="{fontSize:'10px',background:myOnly?'var(--c-accent-light)':'',color:myOnly?'var(--c-accent)':'',borderColor:myOnly?'var(--c-accent)':''}">我的</button>
        </div>
        <div class="col-scroll" style="flex:1;">
          <template v-for="g in pagedTree" :key="g.task.id">
            <div style="display:flex;align-items:center;height:44px;padding:0 12px;cursor:pointer;border-bottom:1px solid var(--c-border-light);gap:8px;user-select:none;" :style="{background:g.pendingCount===0?'#f9fafb':'var(--c-surface-alt)',opacity:g.pendingCount===0?.6:1}" @click="toggleExpand(g.task.id)">
              <span v-html="expanded[g.task.id]?(icons.chevronDown||'▼'):(icons.chevronRight||'▶')" style="width:10px;height:10px;display:inline-flex;align-items:center;flex-shrink:0;color:var(--c-text-muted);"></span>
              <span style="font-weight:500;font-size:12.5px;color:#333;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1;min-width:0;" :title="g.task.name">{{g.task.name}}</span>
              <span style="font-size:10px;white-space:nowrap;flex-shrink:0;" :style="{color:g.pendingCount>=5?'#f59e0b':g.pendingCount===0?'#8c8c8c':'#666'}">{{g.pendingCount===0?'已办结':'待审：'+g.pendingCount+'/'+g.totalCount}}</span>
            </div>
            <template v-if="expanded[g.task.id]||search.trim()">
              <div v-for="c in g.children" :key="c.id" @click="select(c)" :style="{padding:'0 12px 0 36px',height:'36px',display:'flex',alignItems:'center',cursor:'pointer',borderLeft:'2px solid var(--c-border-light)',borderBottom:'1px solid '+(selected&&selected.id===c.id?'var(--c-accent)':'var(--c-border-light)'),background:selected&&selected.id===c.id?'var(--c-accent-light)':''}">
                <div style="display:flex;align-items:center;gap:8px;flex:1;min-width:0;">
                  <input type="checkbox" :checked="selectedIds.indexOf(c.id)>=0" @click.stop="toggleChild(c.id)" style="width:13px;height:13px;flex-shrink:0">
                  <span v-html="icons.file||'📄'" style="width:12px;height:12px;display:inline-flex;align-items:center;flex-shrink:0;color:var(--c-text-muted);"></span>
                  <span style="font-weight:400;font-size:11.5px;color:#333;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1;" :title="docName(c)">{{docName(c)}}</span>
                  <span v-if="c.status!=='pending'" :style="{fontSize:'9px',padding:'1px 5px',borderRadius:'8px',fontWeight:500,flexShrink:0,background:stBg(c.status),color:stFg(c.status)}">{{stLabel(c.status)}}</span>
                </div>
              </div>
            </template>
          </template>
          <div v-if="pagedTree.length===0" style="text-align:center;padding:40px;color:var(--c-text-muted);font-size:13px;">{{search?'无匹配':'暂无待审 🎉'}}</div>
        </div>
        <!-- 批量操作栏 -->
        <div v-if="selectedIds.length" style="display:flex;gap:6px;padding:6px 8px;border-top:1px solid var(--c-border-light);background:var(--c-accent-light);flex-shrink:0;"><span style="font-size:11px;font-weight:600;color:var(--c-accent);flex:1">已选 {{selectedIds.length}}</span><button class="btn btn-xs" @click="batchApprove" style="border-color:#10b981;color:#10b981">通过</button><button class="btn btn-xs" @click="batchRejectOpen=true" style="border-color:#ef4444;color:#ef4444">驳回</button></div>
        <!-- 分页 -->
        <div v-if="totalPages>1" style="display:flex;justify-content:center;gap:4px;padding:6px 0;border-top:1px solid var(--c-border-light);flex-shrink:0"><button class="btn btn-xs" :disabled="page<=1" @click="page--">‹</button><span style="font-size:10px;padding:2px 6px;color:var(--c-text-muted)">{{page}}/{{totalPages}}</span><button class="btn btn-xs" :disabled="page>=totalPages" @click="page++">›</button></div>
      </div>
      <div class="col-divider"></div>
      <!-- RIGHT -->
      <div v-if="!selected" style="flex:1;display:flex;align-items:center;justify-content:center;background:var(--c-surface);border-radius:10px;border:1px dashed var(--c-border);overflow:hidden;"><review-octopus :pending-count="badgeCount"></review-octopus></div>
      <template v-if="selected&&previewResult">
        <div style="flex:1;display:flex;flex-direction:column;overflow:hidden;min-width:0;">
          <div style="display:flex;align-items:center;justify-content:space-between;padding:0 0 6px;flex-shrink:0;">
            <span style="font-weight:600;font-size:13px;">{{taskName(selected.task_id)}}</span>
          </div>
          <div style="flex:1;display:flex;gap:10px;min-height:0;">
            <div style="flex:1;display:flex;flex-direction:column;border:1px solid var(--c-border);border-radius:8px;overflow:hidden;">
              <div class="col-header"><span class="col-title">📄 原文</span></div>
              <div class="col-scroll" style="font-size:13px;line-height:1.8;color:#333;white-space:pre-wrap;word-break:break-word;padding:10px;">{{previewResult.source_content||'(无内容)'}}</div>
            </div>
            <div style="flex:1;display:flex;flex-direction:column;border:1px solid var(--c-border);border-radius:8px;overflow:hidden;">
              <div class="col-header"><span class="col-title">🤖 提取字段</span><span style="font-size:10px;color:var(--c-text-muted);margin-left:8px;">{{previewResult.status}}</span></div>
              <div class="col-scroll" style="padding:10px;"><pre v-if="previewResult.extracted" style="font-size:12px;line-height:1.6;margin:0;white-space:pre-wrap;">{{JSON.stringify(previewResult.extracted,null,2)}}</pre></div>
            </div>
          </div>
          <div style="display:flex;gap:8px;padding:10px 0;flex-shrink:0;">
            <template v-if="selected.status==='pending'">
              <button class="btn btn-success" @click="approve" style="padding:8px 20px;">✓ 通过 (Enter)</button>
              <button class="btn btn-danger" @click="rejectOpen" style="padding:8px 20px;">✕ 驳回 (R)</button>
              <button class="btn" @click="skip">→ 跳过 (N)</button>
            </template>
            <template v-else>
              <button class="btn" @click="undo">撤回</button>
              <button class="btn" @click="next">→ 下一个 (↓)</button>
            </template>
          </div>
        </div>
      </template>
    </div>
    <!-- 驳回弹窗 -->
    <div v-if="rejectShow" class="modal-overlay" @click.self="rejectShow=false"><div class="modal-box" style="max-width:420px"><div class="modal-header"><h3>驳回原因</h3><button class="btn btn-ghost btn-sm" @click="rejectShow=false">✕</button></div><div class="modal-body"><textarea ref="rejectTextarea" v-model="rejectReason" class="form-input" rows="3" placeholder="输入驳回原因（可选）" @keydown.escape="rejectShow=false" @keydown.ctrl.enter="rejectConfirm"></textarea><div class="modal-actions"><button class="btn" @click="rejectShow=false">取消</button><button class="btn btn-danger" @click="rejectConfirm">确认驳回</button></div></div></div></div>
    <!-- 批量驳回弹窗 -->
    <div v-if="batchRejectOpen" class="modal-overlay" @click.self="batchRejectOpen=false"><div class="modal-box" style="max-width:420px"><div class="modal-header"><h3>批量驳回 ({{selectedIds.length}})</h3><button class="btn btn-ghost btn-sm" @click="batchRejectOpen=false">✕</button></div><div class="modal-body"><textarea v-model="rejectReason" class="form-input" rows="3" placeholder="批量驳回原因"></textarea><div class="modal-actions"><button class="btn" @click="batchRejectOpen=false">取消</button><button class="btn btn-danger" @click="batchRejectConfirm">确认驳回 {{selectedIds.length}}</button></div></div></div></div>
  </div>
</div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onUnmounted } from 'vue'
import { useAppStore } from '../stores/app.js'
const app = useAppStore(); const icons = window.Icons||{}
const records=ref([]); const selected=ref(null); const search=ref(''); const statusFilter=ref('pending')
const page=ref(1); const pageSize=10; const expanded=reactive({})
const detailTask=ref(null); const previewResult=ref(null); const rejectShow=ref(false); const rejectReason=ref(''); const batchRejectOpen=ref(false)
const myOnly=ref(false); const selectedIds=ref([]); const totalPages=computed(()=>Math.max(1,Math.ceil(tree.value.length/pageSize)))

const tree = computed(()=>{
  let recs=filteredRecords.value; if(!recs.length)return[]
  let myName='';try{const tk=localStorage.getItem('nl2sql_token');if(tk){const pl=JSON.parse(atob(tk.split('.')[1]));myName=pl.username||pl.sub||''}}catch(e){}
  if(myOnly.value&&myName)recs=recs.filter(r=>r.auditor_username===myName)
  const map={}; recs.forEach(r=>{const tid=r.task_id||'_unknown'; if(!map[tid])map[tid]={task:{id:tid,name:taskName(tid)},children:[],pendingCount:0,totalCount:0}; map[tid].children.push(r); if(r.status==='pending')map[tid].pendingCount++; map[tid].totalCount++})
  return Object.values(map).sort((a,b)=>a.task.name.localeCompare(b.task.name))
})
const filteredRecords = computed(()=>{
  let l=records.value; if(statusFilter.value)l=l.filter(r=>r.status===statusFilter.value)
  if(search.value){const q=search.value.toLowerCase();l=l.filter(r=>(r.source_ref||'').toLowerCase().includes(q))}; return l
})
const pagedTree = computed(()=>{const s=(page.value-1)*pageSize; return tree.value.slice(s,s+pageSize)})
const badgeCount = computed(()=>records.value.filter(r=>r.status==='pending').length)

async function load(){try{const r=await app.api('/api/v1/review/records?limit=9999');records.value=((await r.json()).records||[]).map(r=>({...r,locked_by:''}))}catch(e){}}
async function select(r){selected.value=r;previewResult.value=null;detailTask.value=null;try{detailTask.value=await(await app.api('/api/v1/extraction/tasks/'+r.task_id)).json();const j=await(await app.api('/api/v1/extraction/tasks/'+r.task_id+'/results?limit=9999')).json();previewResult.value=(j.results||[]).find(x=>x.id===r.result_id)||null}catch(e){}}
async function approve(){if(!selected.value)return;await app.api('/api/v1/review/records/'+selected.value.id,{method:'PUT',body:{action:'approve'}});next()}
function rejectOpen(){rejectReason.value='';rejectShow.value=true;setTimeout(()=>{const ta=document.getElementById('rejectTextarea')||document.querySelector('.modal-box textarea');if(ta)ta.focus()},100)}
async function rejectConfirm(){const r=rejectReason.value;if(selected.value)await app.api('/api/v1/review/records/'+selected.value.id,{method:'PUT',body:{action:'reject',reject_reason:r}});rejectShow.value=false;next()}
async function batchRejectConfirm(){const r=rejectReason.value;for(const id of selectedIds.value){try{await app.api('/api/v1/review/records/'+id,{method:'PUT',body:{action:'reject',reject_reason:r}})}catch(e){}};selectedIds.value=[];batchRejectOpen.value=false;load()}
async function batchApprove(){for(const id of selectedIds.value){try{await app.api('/api/v1/review/records/'+id,{method:'PUT',body:{action:'approve'}})}catch(e){}};selectedIds.value=[];load()}
function reject(){rejectOpen()}
async function undo(){if(!selected.value||selected.value.status==='pending')return;try{await app.api('/api/v1/review/records/'+selected.value.id,{method:'PUT',body:{action:'undo'}});selected.value.status='pending';load()}catch(e){}}
function toggleChild(rid){const i=selectedIds.value.indexOf(rid);if(i>=0)selectedIds.value.splice(i,1);else selectedIds.value.push(rid)}
function skip(){selected.value=null;load()}
function next(){const l=filteredRecords.value;if(!selected.value||!l.length){load();return};const i=l.findIndex(r=>r.id===selected.value.id);if(i>=0&&i<l.length-1)select(l[i+1]);else selected.value=null;load()}
async function undo(){if(!selected.value||selected.value.status==='pending')return;try{await app.api('/api/v1/review/records/'+selected.value.id,{method:'PUT',body:{action:'undo'}});selected.value.status='pending';load()}catch(e){}}
function taskName(tid){return tid?.slice(0,8)||'?'}
function docName(c){return c.source_ref||('#'+(c.result_id||'').slice(0,8))}
function toggleExpand(tid){expanded[tid]=!expanded[tid]}
function expandAll(){tree.value.forEach(g=>expanded[g.task.id]=true)}
function collapseAll(){tree.value.forEach(g=>expanded[g.task.id]=false)}
function stLabel(st){const m={pending:'待审核',approved:'已通过',rejected:'已驳回',corrected:'已修正',auto_passed:'自动通过'};return m[st]||st}
function stBg(st){const m={pending:'#f3f4f6',approved:'#ecfdf5',rejected:'#fef2f2',corrected:'#ecfdf5'};return m[st]||'#f3f4f6'}
function stFg(st){const m={pending:'#374151',approved:'#059669',rejected:'#dc2626',corrected:'#059669'};return m[st]||'#374151'}
function onKey(e){if(app.activeTab!=='review-desk')return;if(e.target.tagName==='INPUT'||e.target.tagName==='TEXTAREA')return;if(!selected.value){if(e.key==='ArrowDown'){e.preventDefault();const docs=filteredRecords.value;if(docs.length)select(docs[0])}return}
  switch(e.key){case'Enter':e.preventDefault();approve();break;case'r':case'R':e.preventDefault();rejectOpen();break;case'n':case'N':e.preventDefault();skip();break;case'ArrowDown':e.preventDefault();next();break;case'ArrowUp':e.preventDefault();const docs=filteredRecords.value;const i=docs.findIndex(r=>r.id===selected.value.id);if(i>0)select(docs[i-1]);break}}
onMounted(()=>{load();document.addEventListener('keydown',onKey)})
onUnmounted(()=>document.removeEventListener('keydown',onKey))
</script>

<style scoped>
.review-desk { display: flex; flex-direction: column; height: 100%; }
.main-body { flex: 1; overflow: hidden; }
</style>
