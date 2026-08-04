<template>
  <div class="review-desk">
    <div class="main-header"><div><h2>数据审校</h2><p>对照原文逐条审校提取结果 · ↑↓ 切换 · Enter 通过 · R 驳回 · T 转派</p></div></div>

    <div class="desk-layout">
      <!-- LEFT: 树形列表 -->
      <div class="desk-left">
        <div class="filter-tabs"><div v-for="f in statusFilters" :key="f.v" class="ftab" :class="{active:statusFilter===f.v}" @click="statusFilter=f.v;page=1">{{f.l}}</div></div>
        <div class="desk-search-bar"><span class="search-icon" v-html="icons.search||'🔍'"></span><input v-model="search" @input="page=1" placeholder="搜索任务/文档..." class="f-input" style="width:100%;padding-left:24px" /><button class="btn-xs" @click="expandAll">展开</button><button class="btn-xs" @click="collapseAll">收起</button><button class="btn-xs" :class="{active:myOnly}" @click="myOnly=!myOnly;page=1">我的</button></div>
        <div class="tree-list">
          <template v-for="g in pagedTree" :key="g.task.id">
            <div class="tree-task" @click="toggleExpand(g.task.id)" @contextmenu.prevent>
              <span v-html="expanded[g.task.id]?icons.chevronDown||'▼':icons.chevronRight||'▶'" class="tree-arrow"></span>
              <input type="checkbox" :checked="taskChecked(g)" :indeterminate="taskPartial(g)" @click.stop="toggleTask(g)" />
              <span class="tree-name" :title="g.task.name">{{g.task.name}}</span>
              <span class="tree-count">{{g.pendingCount===0?'已办结':'待审:'+g.pendingCount+'/'+g.totalCount}}</span>
            </div>
            <template v-if="expanded[g.task.id]||(search&&search.trim())">
              <div v-for="c in g.children" :key="c.id" class="tree-doc" :class="{active:selected?.id===c.id}" @click="select(c)">
                <input type="checkbox" :checked="selectedIds.includes(c.id)" @click.stop="toggleChild(c.id)" />
                <span style="font-size:11.5px;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{c.source_ref||'#'+(c.result_id||'').slice(0,8)}}</span>
                <span v-if="c.status!=='pending'" class="tag tag-sm" :style="stStyle(c.status)">{{stLabel(c.status)}}</span>
              </div>
            </template>
          </template>
          <div v-if="pagedTree.length===0" class="empty-list">{{search?'无匹配':'暂无待审 🎉'}}</div>
        </div>
        <div v-if="selectedIds.length" class="batch-bar"><span>已选 {{selectedIds.length}}</span><button class="btn-xs btn-ok" @click="batchApprove">通过</button><button class="btn-xs btn-err" @click="batchReject">驳回</button></div>
        <div v-if="totalPages>1" class="mini-pager"><button :disabled="page<=1" @click="page--">‹</button><span>{{page}}/{{totalPages}}</span><button :disabled="page>=totalPages" @click="page++">›</button></div>
      </div>

      <!-- RIGHT: 详情/空状态 -->
      <div class="desk-right" v-if="!selected"><div class="desk-empty"><review-octopus :pending-count="records.filter(r=>r.status==='pending').length"></review-octopus></div></div>
      <div class="desk-right" v-else>
        <div class="desk-detail-header"><span style="font-weight:600">{{selected.source_ref||'文档'}}</span><span style="font-size:11px;color:var(--c-text-muted)">{{detailTask?.name}}</span><span class="tag" :style="stStyle(selected.status)">{{stLabel(selected.status)}}</span></div>
        <div class="desk-split">
          <div class="desk-original"><div class="col-title">原文</div><div class="col-body" style="white-space:pre-wrap;word-break:break-word">{{previewResult?.source_content||'(无内容)'}}</div></div>
          <div class="desk-extracted"><div class="col-title">提取结果</div><div class="col-body"><pre v-if="previewResult?.extracted" style="font-size:12px;line-height:1.6">{{JSON.stringify(previewResult.extracted,null,2)}}</pre><div v-else class="text-muted">加载中...</div></div></div>
        </div>
        <div class="desk-actions">
          <template v-if="selected.status==='pending'">
            <button class="btn btn-success btn-lg" @click="approve">✓ 通过 (Enter)</button>
            <button class="btn btn-danger btn-lg" @click="reject">✕ 驳回 (R)</button>
            <button class="btn" @click="skip">→ 跳过 (N)</button>
          </template>
          <template v-else>
            <button class="btn" @click="undo">撤回</button>
            <button class="btn" @click="next">→ 下一个 (↓)</button>
          </template>
        </div>
        <div class="kbd-hints">快捷键: ↑↓ 导航 · Enter 通过 · R 驳回 · T 转派 · N 跳过</div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onUnmounted } from 'vue'
import { useAppStore } from '../stores/app.js'

const app = useAppStore(); const icons = window.Icons||{}
const records=ref([]); const selected=ref(null); const search=ref(''); const statusFilter=ref('pending')
const page=ref(1); const pageSize=10; const selectedIds=ref([]); const expanded=reactive({})
const myOnly=ref(false); const detailTask=ref(null); const previewResult=ref(null)
const statusFilters=[{v:'',l:'全部'},{v:'pending',l:'待审核'},{v:'approved',l:'已通过'},{v:'rejected',l:'已驳回'}]

const filteredRecords=computed(()=>{
  let l=records.value; if(statusFilter.value)l=l.filter(r=>r.status===statusFilter.value)
  if(search.value){const q=search.value.toLowerCase();l=l.filter(r=>(r.source_ref||'').toLowerCase().includes(q))}; return l
})
const tree=computed(()=>{
  const recs=filteredRecords.value; if(!recs.length)return[]
  const map={};recs.forEach(r=>{const tid=r.task_id||'_unknown';if(!map[tid])map[tid]={task:{id:tid,name:taskName(tid)},children:[],pendingCount:0,totalCount:0};map[tid].children.push(r);if(r.status==='pending')map[tid].pendingCount++;map[tid].totalCount++})
  return Object.values(map).sort((a,b)=>a.task.name.localeCompare(b.task.name))
})
const pagedTree=computed(()=>{const s=(page.value-1)*pageSize;return tree.value.slice(s,s+pageSize)})
const totalPages=computed(()=>Math.max(1,Math.ceil(tree.value.length/pageSize)))

async function load(){try{const r=await app.api('/api/v1/review/records?limit=9999');records.value=((await r.json()).records||[]).map(r=>({...r,locked_by:''}))}catch(e){}}
async function select(r){selected.value=r;previewResult.value=null;detailTask.value=null;try{detailTask.value=await(await app.api('/api/v1/extraction/tasks/'+r.task_id)).json();const j=await(await app.api('/api/v1/extraction/tasks/'+r.task_id+'/results?limit=9999')).json();previewResult.value=(j.results||[]).find(x=>x.id===r.result_id)||null}catch(e){}}
async function approve(){if(!selected.value)return;await app.api('/api/v1/review/records/'+selected.value.id,{method:'PUT',body:{action:'approve'}});next()}
async function reject(){if(!selected.value)return;const r=prompt('驳回原因:')||'';await app.api('/api/v1/review/records/'+selected.value.id,{method:'PUT',body:{action:'reject',reject_reason:r}});next()}
function skip(){selected.value=null;load()}
function next(){const l=filteredRecords.value;if(!selected.value||!l.length){load();return};const i=l.findIndex(r=>r.id===selected.value.id);if(i>=0&&i<l.length-1)select(l[i+1]);else selected.value=null;load()}
async function undo(){if(!selected.value||selected.value.status==='pending')return;try{await app.api('/api/v1/review/records/'+selected.value.id,{method:'PUT',body:{action:'undo'}});selected.value.status='pending';app.t('已撤回','success')}catch(e){app.t('撤回失败','error')}}
async function batchApprove(){for(const id of selectedIds.value){try{await app.api('/api/v1/review/records/'+id,{method:'PUT',body:{action:'approve'}})}catch(e){}};selectedIds.value=[];load()}
async function batchReject(){const reason=prompt('批量驳回原因:')||'';for(const id of selectedIds.value){try{await app.api('/api/v1/review/records/'+id,{method:'PUT',body:{action:'reject',reject_reason:reason}})}catch(e){}};selectedIds.value=[];load()}

function taskName(tid){return tid?.slice(0,8)||'?'}
function toggleExpand(tid){expanded[tid]=!expanded[tid]}
function expandAll(){tree.value.forEach(g=>expanded[g.task.id]=true)}
function collapseAll(){tree.value.forEach(g=>expanded[g.task.id]=false)}
function taskChecked(g){return g.children.length>0&&g.children.every(c=>selectedIds.value.includes(c.id))}
function taskPartial(g){const s=g.children.some(c=>selectedIds.value.includes(c.id));return s&&!taskChecked(g)}
function toggleTask(g){if(taskChecked(g))g.children.forEach(c=>{const i=selectedIds.value.indexOf(c.id);if(i>=0)selectedIds.value.splice(i,1)});else g.children.forEach(c=>{if(!selectedIds.value.includes(c.id))selectedIds.value.push(c.id)})}
function toggleChild(rid){const i=selectedIds.value.indexOf(rid);if(i>=0)selectedIds.value.splice(i,1);else selectedIds.value.push(rid)}
function stLabel(st){const m={pending:'待审核',approved:'已通过',rejected:'已驳回',corrected:'已修正',auto_passed:'自动通过'};return m[st]||st}
function stStyle(st){const bg={pending:'#f3f4f6',approved:'#ecfdf5',rejected:'#fef2f2'},fg={pending:'#374151',approved:'#059669',rejected:'#dc2626'};return{background:bg[st]||'#f3f4f6',color:fg[st]||'#374151'}}

function onKey(e){if(app.activeTab!=='review-desk')return;if(e.target.tagName==='INPUT'||e.target.tagName==='TEXTAREA')return;if(!selected.value){if(e.key==='ArrowDown'){e.preventDefault();const docs=filteredRecords.value;if(docs.length)select(docs[0])}return}
  switch(e.key){case'Enter':e.preventDefault();approve();break;case'r':case'R':e.preventDefault();reject();break;case'n':case'N':e.preventDefault();skip();break;case'ArrowDown':e.preventDefault();next();break;case'ArrowUp':e.preventDefault();const docs=filteredRecords.value;const i=docs.findIndex(r=>r.id===selected.value.id);if(i>0)select(docs[i-1]);break}}

onMounted(()=>{load();document.addEventListener('keydown',onKey)})
onUnmounted(()=>document.removeEventListener('keydown',onKey))
</script>

<style scoped>
.review-desk { display: flex; flex-direction: column; gap: 8px; height: calc(100vh - 50px); overflow: hidden; }
.desk-layout { display: flex; gap: 10px; flex: 1; min-height: 0; }
.desk-left { width: 300px; flex-shrink: 0; display: flex; flex-direction: column; border: 1px solid var(--c-border); border-radius: 10px; overflow: hidden; background: var(--c-surface); }
.filter-tabs { display: flex; padding: 4px 8px; border-bottom: 1px solid var(--c-border-light); }
.ftab { flex:1; text-align:center; padding:4px 0; font-size:11px; cursor:pointer; border-radius:4px; color:var(--c-text-muted); }
.ftab.active { background: #eff6ff; color: var(--c-accent); font-weight: 600; }
.desk-search-bar { display: flex; gap: 4px; padding: 6px 8px; border-bottom: 1px solid var(--c-border-light); position: relative; }
.search-icon { position: absolute; left: 14px; top: 50%; transform: translateY(-50%); color: var(--c-text-muted); }
.btn-xs { padding: 2px 6px; border: 1px solid var(--c-border); border-radius: 4px; font-size: 10px; cursor: pointer; background: var(--c-surface); }
.btn-xs.active { background: #eff6ff; color: var(--c-accent); border-color: var(--c-accent); }
.btn-ok { color: #10b981; border-color: #10b981; }
.btn-err { color: #ef4444; border-color: #ef4444; }
.tree-list { flex: 1; overflow-y: auto; }
.tree-task { display: flex; align-items: center; height: 40px; padding: 0 12px; gap: 8px; cursor: pointer; border-bottom: 1px solid var(--c-border-light); font-size: 12px; }
.tree-task:hover { background: var(--c-bg-alt); }
.tree-arrow { width: 10px; height: 10px; display: inline-flex; align-items: center; flex-shrink: 0; color: var(--c-text-muted); }
.tree-name { font-weight: 500; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tree-count { font-size: 10px; color: var(--c-text-muted); white-space: nowrap; }
.tree-doc { display: flex; align-items: center; height: 34px; padding: 0 12px 0 36px; gap: 8px; cursor: pointer; border-bottom: 1px solid var(--c-border-light); font-size: 12px; }
.tree-doc:hover { background: var(--c-bg-alt); }
.tree-doc.active { background: #eff6ff; border-left: 2px solid var(--c-accent); }
.empty-list { text-align: center; padding: 30px; color: var(--c-text-muted); font-size: 13px; }
.batch-bar { display: flex; gap: 6px; padding: 6px 8px; background: #eff6ff; border-top: 1px solid var(--c-border-light); align-items: center; font-size: 11px; font-weight: 600; color: var(--c-accent); }
.mini-pager { display: flex; justify-content: center; gap: 4px; padding: 4px; border-top: 1px solid var(--c-border-light); font-size: 10px; }
/* right */
.desk-right { flex: 1; display: flex; flex-direction: column; overflow: hidden; min-width: 0; }
.desk-empty { flex: 1; display: flex; align-items: center; justify-content: center; background: var(--c-surface); border-radius: 10px; border: 1px dashed var(--c-border); }
.desk-detail-header { display: flex; align-items: center; gap: 10px; padding: 8px 0; flex-shrink: 0; }
.desk-split { display: flex; gap: 10px; flex: 1; min-height: 0; }
.desk-original,.desk-extracted { flex: 1; display: flex; flex-direction: column; border: 1px solid var(--c-border); border-radius: 8px; overflow: hidden; }
.col-title { padding: 6px 10px; font-size: 11px; font-weight: 600; background: var(--c-bg); border-bottom: 1px solid var(--c-border); }
.col-body { flex: 1; padding: 10px; overflow-y: auto; font-size: 13px; line-height: 1.8; }
.desk-actions { display: flex; gap: 8px; padding: 10px 0; flex-shrink: 0; }
.btn-lg { padding: 8px 24px; font-size: 14px; }
.kbd-hints { font-size: 10px; color: var(--c-text-muted); text-align: center; }
.tag { display: inline-block; padding: 2px 6px; border-radius: 3px; font-size: 11px; }
.tag-sm { font-size: 9px; padding: 1px 5px; }
</style>
