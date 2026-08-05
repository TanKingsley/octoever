<template>
  <div class="schedules-view">
    <div class="main-header"><div><h2>定时任务</h2><p>管理所有定时调度的提取任务</p></div></div>
    <div class="toolbar"><input v-model="store.filter" placeholder="搜索..." class="form-input" style="width:200px" @input="store.page=1" /><span class="text-muted">共 {{store.items.length}} 个</span></div>
    <div class="card-grid">
      <div v-for="s in store.paged" :key="s.id" class="card" :style="{opacity:s.schedule_enabled===false?0.6:1}">
        <div class="card-header"><span class="card-title">{{s.name}}</span><span class="status-tag" :style="stStyle(s.status)">{{ stLabel(s.status) }}</span></div>
        <div class="card-body">
          <span class="badge">{{store.schType(s.schedule_type)}}</span>
          <span v-if="s.next_run" class="text-muted">下次: {{s.next_run}}</span>
        </div>
        <div v-if="s.history?.length" class="card-body"><span class="text-muted">最近:</span><span v-for="(h,i) in s.history.slice(-5)" :key="i" class="badge" :class="h.status==='ok'?'badge-ok':'badge-err'">{{h.time}}</span></div>
        <div class="card-actions"><button class="btn-sm" :class="{on:s.schedule_enabled!==false}" @click="store.toggle(s.id)">{{s.schedule_enabled!==false?'⏸ 停用':'▶ 启用'}}</button></div>
      </div>
    </div>
    <div class="pager" v-if="store.totalPages>1"><button :disabled="store.page<=1" @click="store.page--">◀</button><span>{{store.page}}/{{store.totalPages}}</span><button :disabled="store.page>=store.totalPages" @click="store.page++">▶</button></div>
  </div>
</template>

<script setup>
import { onMounted } from 'vue'
import { useScheduleStore } from '../stores/schedules.js'
const store = useScheduleStore(); onMounted(()=>store.load())
function stLabel(st){const m={pending:'待执行',running:'运行中',completed:'完成',failed:'失败'};return m[st]||st||'-'}
function stStyle(st){const bg={running:'#eff6ff',completed:'#ecfdf5',failed:'#fef2f2'},fg={running:'#3b82f6',completed:'#059669',failed:'#dc2626'};return{background:bg[st]||'#f3f4f6',color:fg[st]||'#374151'}}
</script>

<style scoped>
.schedules-view { display: flex; flex-direction: column; gap: 14px; height: calc(100vh - 50px); overflow-y: auto; padding-bottom: 20px; }
.card-grid { display: grid; grid-template-columns: repeat(auto-fill,minmax(320px,1fr)); gap: 12px; }
.card { background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 10px; padding: 14px; display: flex; flex-direction: column; gap: 8px; }
.card-title { font-weight: 600; font-size: 14px; }
.badge-ok { background: #ecfdf5; color: #059669; }
.badge-err { background: #fef2f2; color: #dc2626; }
.btn-sm.on { background: #ecfdf5; color: #059669; border-color: #a7f3d0; }
.status-tag { padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 500; }
.toolbar { display: flex; gap: 12px; align-items: center; }
.pager { display: flex; gap: 8px; align-items: center; justify-content: center; }
</style>
