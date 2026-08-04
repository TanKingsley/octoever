<template>
  <div class="review-desk">
    <div class="main-header"><div><h2>数据审校</h2><p>审核提取结果，通过/驳回/修正，保证数据质量</p></div></div>
    <div class="toolbar">
      <select v-model="statusFilter" class="input" style="width:100px"><option value="">全部</option><option value="pending">待审核</option><option value="approved">已通过</option><option value="rejected">已驳回</option></select>
      <input v-model="search" placeholder="搜索..." class="input" style="width:180px" />
      <span class="text-muted">{{ records.length }} 条</span>
    </div>
    <div class="split-pane">
      <div class="list-panel">
        <div v-for="r in filteredList" :key="r.id" class="list-item" :class="{active:selected?.id===r.id}" @click="select(r)">
          <span class="status-dot" :style="{background:stColor(r.status)}"></span>
          <span class="item-ref">{{ r.source_ref||'#'+(r.result_id||'').slice(0,8) }}</span>
          <span class="status-tag" :style="stStyle(r.status)">{{ stLabel(r.status) }}</span>
        </div>
        <div v-if="filteredList.length===0" class="empty">暂无审校记录</div>
      </div>
      <div class="detail-panel" v-if="selected">
        <div style="display:flex;gap:10px;align-items:center"><h3>{{ selected.source_ref||'文档' }}</h3><span class="status-tag" :style="stStyle(selected.status)">{{ stLabel(selected.status) }}</span></div>
        <div v-if="detailTask" style="font-size:13px"><span class="text-muted">任务:</span> {{ detailTask.name }}</div>
        <div v-if="previewResult">
          <h4 style="margin:0 0 6px;font-size:13px">提取结果</h4>
          <pre class="result-pre">{{ JSON.stringify(previewResult.extracted||{},null,2) }}</pre>
          <div v-if="previewResult.error" class="error-msg">{{ previewResult.error }}</div>
        </div>
        <div class="actions">
          <template v-if="selected.status==='pending'">
            <button class="btn btn-success btn-lg" @click="approve">✓ 通过</button>
            <button class="btn btn-danger btn-lg" @click="reject">✕ 驳回</button>
            <button class="btn" @click="skip">→ 跳过</button>
          </template>
          <template v-else>
            <button class="btn" @click="undo">撤回</button>
            <button class="btn" @click="next">→ 下一个</button>
          </template>
        </div>
      </div>
      <div class="detail-panel empty-state" v-else><span>← 选择左侧记录开始审校</span></div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
const app = useAppStore(); const records=ref([]); const selected=ref(null); const search=ref(''); const statusFilter=ref('pending'); const detailTask=ref(null); const previewResult=ref(null)
const filteredList=computed(()=>{let l=records.value;if(statusFilter.value)l=l.filter(r=>r.status===statusFilter.value);if(search.value){const q=search.value.toLowerCase();l=l.filter(r=>(r.source_ref||'').toLowerCase().includes(q))}return l})
async function load(){try{const r=await app.api('/api/v1/review/records?limit=500');records.value=((await r.json()).records||[]).map(r=>({...r,locked_by:''}))}catch(e){}}
async function select(r){selected.value=r;previewResult.value=null;detailTask.value=null;try{detailTask.value=await(await app.api('/api/v1/extraction/tasks/'+r.task_id)).json();const j=await(await app.api('/api/v1/extraction/tasks/'+r.task_id+'/results?limit=9999')).json();previewResult.value=(j.results||[]).find(x=>x.id===r.result_id)||null}catch(e){}}
async function approve(){if(!selected.value)return;await app.api('/api/v1/review/records/'+selected.value.id,{method:'PUT',body:{action:'approve'}});next()}
async function reject(){if(!selected.value)return;const r=prompt('驳回原因:')||'';await app.api('/api/v1/review/records/'+selected.value.id,{method:'PUT',body:{action:'reject',reject_reason:r}});next()}
function skip(){selected.value=null;load()}
function next(){const l=filteredList.value;if(!selected.value||!l.length){load();return};const i=l.findIndex(r=>r.id===selected.value.id);if(i>=0&&i<l.length-1)select(l[i+1]);else selected.value=null;load()}
async function undo(){if(!selected.value||selected.value.status==='pending')return;try{await app.api('/api/v1/review/records/'+selected.value.id,{method:'PUT',body:{action:'undo'}});selected.value.status='pending';load();app.t('已撤回','success')}catch(e){app.t('撤回失败','error')}}
function stLabel(st){const m={pending:'待审核',approved:'已通过',rejected:'已驳回',corrected:'已修正',auto_passed:'自动通过'};return m[st]||st}
function stColor(st){const m={pending:'#9ca3af',approved:'#10b981',rejected:'#ef4444',corrected:'#059669'};return m[st]||'#9ca3af'}
function stStyle(st){const bg={pending:'#f3f4f6',approved:'#ecfdf5',rejected:'#fef2f2',corrected:'#ecfdf5'},fg={pending:'#374151',approved:'#059669',rejected:'#dc2626',corrected:'#059669'};return{background:bg[st]||'#f3f4f6',color:fg[st]||'#374151'}}
onMounted(load)
</script>

<style scoped>
.review-desk { display: flex; flex-direction: column; gap: 12px; height: calc(100vh - 60px); }
.status-dot { width: 6px; height: 6px; border-radius: 50%; flex-shrink: 0; }
.item-ref { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.result-pre { background: var(--c-bg); padding: 10px; border-radius: 6px; font-size: 12px; max-height: 300px; overflow-y: auto; }
.error-msg { background: #fef2f2; color: #dc2626; padding: 6px 10px; border-radius: 4px; font-size: 12px; margin-top: 6px; }
.actions { display: flex; gap: 8px; margin-top: auto; padding-top: 12px; }
.btn-lg { padding: 8px 20px; font-size: 14px; }
.empty-state { align-items: center; justify-content: center; color: var(--c-text-muted); }
</style>
