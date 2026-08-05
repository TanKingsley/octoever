<template>
<div class="schedules-view">
  <div class="main-header"><div><h2>定时任务</h2><p>管理所有定时调度的提取任务</p></div></div>
  <div class="main-body">
    <div v-if="store.items.length>0" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:12px;">
      <div v-for="s in store.paged" :key="s.id" class="card" :style="{opacity:s.schedule_enabled===false?0.6:1}">
        <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">
          <span style="font-weight:600;font-size:14px;">{{s.name}}</span>
          <span class="tag" :class="'tag-'+s.status" style="font-size:10px;">{{stLabel(s.status)}}</span>
        </div>
        <div style="font-size:12px;color:var(--c-text-muted);margin-bottom:6px;">
          <span class="badge">{{store.schType(s.schedule_type)}}</span>
          <span v-if="s.next_run" style="margin-left:8px;">下次: {{s.next_run}}</span>
        </div>
        <div v-if="s.history?.length" style="display:flex;gap:4px;align-items:center;flex-wrap:wrap;margin-bottom:6px;">
          <span style="font-size:10px;color:var(--c-text-muted);">最近:</span>
          <span v-for="(h,i) in s.history.slice(-5)" :key="i" class="badge" :style="{background:h.status==='ok'?'#ecfdf5':'#fef2f2',color:h.status==='ok'?'#059669':'#dc2626'}">{{h.time}}</span>
        </div>
        <div style="display:flex;gap:6px;">
          <button class="btn-sm" :style="s.schedule_enabled!==false?{background:'#ecfdf5',color:'#059669',borderColor:'#a7f3d0'}:{}" @click="store.toggle(s.id)">{{s.schedule_enabled!==false?'⏸ 停用':'▶ 启用'}}</button>
        </div>
      </div>
    </div>
    <div v-else class="empty-state"><div class="icon" v-html="icons.clock||'⏰'"></div><h4>暂无定时任务</h4><p style="font-size:12px;">新建任务时选择定时执行即可创建</p></div>
    <div v-if="store.totalPages>1" style="display:flex;justify-content:center;gap:8px;padding:12px 0;">
      <button :disabled="store.page<=1" @click="store.page--">◀</button>
      <span style="font-size:12px;color:var(--c-text-muted);">{{store.page}}/{{store.totalPages}}</span>
      <button :disabled="store.page>=store.totalPages" @click="store.page++">▶</button>
    </div>
  </div>
</div>
</template>

<script setup>
import { onMounted } from 'vue'
import { useScheduleStore } from '../stores/schedules.js'
const store = useScheduleStore(); const icons = window.Icons||{}
onMounted(()=>store.load())
function stLabel(st){const m={pending:'待执行',running:'运行中',completed:'完成',failed:'失败'};return m[st]||st||'-'}
</script>
<style scoped>
.schedules-view { display: flex; flex-direction: column; }
.main-body { padding: 16px 24px 20px; }
</style>
