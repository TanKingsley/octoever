<template>
  <div class="schedules-view">
    <div class="main-header"><div><h2>定时任务</h2><p>管理所有定时调度的提取任务</p></div></div>
    <div class="toolbar"><input v-model="store.filter" placeholder="搜索..." class="input" style="width:200px" @input="store.page=1" /><span class="text-muted">共 {{ store.items.length }} 个</span></div>
    <div class="card-grid">
      <div v-for="s in store.paged" :key="s.id" class="card">
        <div class="card-header">
          <span class="card-title">{{ s.name }}</span>
          <button class="btn-sm" :class="s.schedule_enabled!==false?'btn-active':''" @click="store.toggle(s.id)">{{ s.schedule_enabled!==false?'已启用':'已停用' }}</button>
        </div>
        <div class="card-body">
          <span class="badge">{{ store.schType(s.schedule_type) }}</span>
          <span v-if="s.next_run" class="text-muted">下次: {{ s.next_run }}</span>
          <span class="status-tag" :style="stStyle(s.status)">{{ stLabel(s.status) }}</span>
        </div>
        <div v-if="s.history?.length" class="card-body"><span class="text-muted">最近:</span><span v-for="(h,i) in s.history.slice(-3)" :key="i" class="badge" :class="h.status==='ok'?'badge-ok':'badge-err'">{{ h.time }}</span></div>
      </div>
    </div>
    <div class="pager" v-if="store.totalPages>1"><button :disabled="store.page<=1" @click="store.page--">上一页</button><span>{{ store.page }}/{{ store.totalPages }}</span><button :disabled="store.page>=store.totalPages" @click="store.page++">下一页</button></div>
  </div>
</template>

<script setup>
import { onMounted } from 'vue'
import { useScheduleStore } from '../stores/schedules.js'
const store = useScheduleStore(); onMounted(() => store.load())
function stLabel(st) { const m={pending:'待执行',running:'运行中',completed:'完成',failed:'失败'}; return m[st]||st||'-' }
function stStyle(st) { const bg={completed:'#ecfdf5',running:'#eff6ff',failed:'#fef2f2'},fg={completed:'#059669',running:'#3b82f6',failed:'#dc2626'}; return {background:bg[st]||'#f3f4f6',color:fg[st]||'#374151'} }
</script>

<style scoped>
.schedules-view { display: flex; flex-direction: column; gap: 16px; }
.btn-active { background: #ecfdf5; color: #059669; border-color: #a7f3d0; }
.badge-ok { background: #ecfdf5; color: #059669; }
.badge-err { background: #fef2f2; color: #dc2626; }
</style>
