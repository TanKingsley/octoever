<template>
  <div class="main-header"><div><h2>定时任务</h2><p>管理所有定时调度的提取任务</p></div></div>
  <div class="main-body">
    <div class="stat-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:20px;">
      <div class="stat-card" @click="store.filter='';store.page=1" style="background:linear-gradient(135deg,#f8fafc,#eef2f6);box-shadow:0 4px 16px -4px rgba(100,116,139,.15);border-left:4px solid #94a3b8;cursor:pointer;"><div class="stat-val">{{store.items.length}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#94a3b8;margin-right:6px;vertical-align:middle;"></span>总调度</div></div>
      <div class="stat-card" @click="store.filter='enabled';store.page=1" style="background:linear-gradient(135deg,#f5fdf9,#e6f9f0,#d1f5e3);box-shadow:0 8px 24px -4px rgba(16,185,129,.25);border-left:4px solid #6ee7b7;cursor:pointer;"><div class="stat-val" style="color:#10b981;">{{store.items.filter(s=>s.schedule_enabled!==false).length}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#10b981;margin-right:6px;vertical-align:middle;"></span>已启用</div></div>
      <div class="stat-card" @click="store.filter='disabled';store.page=1" style="background:linear-gradient(135deg,#fefafa,#fef0f0,#fdd5d5);box-shadow:0 8px 24px -4px rgba(239,68,68,.2);border-left:4px solid #fca5a5;cursor:pointer;"><div class="stat-val" style="color:#dc2626;">{{store.items.filter(s=>s.schedule_enabled===false).length}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#ef4444;margin-right:6px;vertical-align:middle;"></span>已暂停</div></div>
      <div class="stat-card" @click="store.filter='';store.page=1" style="background:linear-gradient(135deg,#f5f3ff,#ede9fe,#ddd6fe);box-shadow:0 8px 24px -4px rgba(139,92,246,.2);border-left:4px solid #a78bfa;cursor:pointer;"><div class="stat-val" style="color:#7c3aed;">{{store.items.reduce((s,x)=>s+(x.history||[]).length,0)}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#8b5cf6;margin-right:6px;vertical-align:middle;"></span>执行次数</div></div>
    </div>
    <div class="card fill" style="overflow:hidden;">
      <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;">
        <table>
          <thead><tr><th>任务名称</th><th>频率</th><th>下次执行</th><th>状态</th><th>历史</th><th>操作</th></tr></thead>
          <tbody><template v-for="s in store.paged" :key="s.id">
            <tr style="cursor:pointer;height:36px;" @click="schedOpen[s.id]=!schedOpen[s.id]">
              <td style="font-weight:600;">{{s.name}}</td>
              <td>{{store.schType(s.schedule_type)}}</td>
              <td style="font-size:12px;">{{s.next_run||'-'}}</td>
              <td><span :style="{color:s.schedule_enabled!==false?'#10b981':'var(--c-text-muted)'}"><span style="display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:4px;vertical-align:middle;" :style="{background:s.schedule_enabled!==false?'#10b981':'#d1d5db'}"></span>{{s.schedule_enabled!==false?'启用':'暂停'}}</span></td>
              <td style="font-size:12px;">{{(s.history||[]).length}} 次 {{schedOpen[s.id]?'▲':'▼'}}</td>
              <td><div class="btn-group">
                <button class="btn btn-xs btn-icon" @click.stop="store.toggle(s.id)" :class="s.schedule_enabled!==false?'hover-orange':'hover-green'" :title="s.schedule_enabled!==false?'暂停':'启用'" v-html="s.schedule_enabled!==false?(app.icons.pause||''):(app.icons.play||'')"></button>
                <button class="btn btn-xs btn-icon hover-blue" @click.stop="openTaskDetail(s.id)" title="详情" v-html="app.icons.edit||''"></button>
              </div></td>
            </tr>
            <tr v-if="schedOpen[s.id]&&(s.history||[]).length>0"><td colspan="6" style="background:var(--c-surface-alt);padding:8px 20px;">
              <div v-for="h in (s.history||[]).slice(-5).reverse()" :key="h.time" style="font-size:12px;padding:5px 0;border-bottom:1px solid var(--c-border-light);display:flex;gap:16px;align-items:center;">
                <span style="font-weight:500;min-width:80px;">{{h.time}}</span>
                <span :style="{color:h.status==='ok'?'#10b981':'#ef4444'}">{{h.status==='ok'?'✅ 成功':'❌ 失败'}}</span>
                <span style="color:var(--c-text-muted);flex:1;">{{h.message||h.task_id||''}}</span>
                <button v-if="h.task_id" class="btn btn-xs btn-icon hover-blue" @click.stop="openTaskDetail(h.task_id)" title="查看任务" v-html="app.icons.edit||''"></button>
              </div>
            </td></tr>
          </template></tbody>
        </table>
      </div>
      <div v-if="store.items.length===0" class="empty-state"><div class="icon" v-html="app.icons.clock||''"></div><h4>暂无定时任务</h4><p style="font-size:12px;">新建任务时选择定时执行即可创建</p></div>
    </div>
    <div class="pagination" style="margin-top:auto;" v-if="store.totalPages>1">
      <span style="font-size:12px;color:var(--c-text-muted);margin-right:16px;">共 {{store.filtered.length}} 条</span>
      <button :disabled="store.page<=1" @click="store.page--" style="border-radius:6px;">◀ 上一页</button>
      <span style="padding:4px 12px;border-radius:6px;font-weight:600;" :style="{background:store.page>0?'linear-gradient(135deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa)':'',color:store.page>0?'#fff':''}">第 {{store.page}} 页</span>
      <span style="color:var(--c-text-muted);">/ 共 {{store.totalPages}} 页</span>
      <button :disabled="store.page>=store.totalPages" @click="store.page++" style="border-radius:6px;">下一页 ▶</button>
    </div>
  </div>
</template>

<script setup>
import { reactive, onMounted } from 'vue'
import { useScheduleStore } from '../stores/schedules.js'
import { useAppStore } from '../stores/app.js'
import { useTaskStore } from '../stores/tasks.js'
const store = useScheduleStore(); const app = useAppStore()
const schedOpen = reactive({})
onMounted(()=>store.load())
/* 只读：跳去任务屏时顺带预取结果列表。失败**静默**（详情本身由 `ts.loadDetail` 负责提示，
   这里再弹一条就成了同一件事弹两次）；用 `_silent` 免得跳屏瞬间闪一下忙碌条。 */
function openTaskDetail(id){ app.activeTab='tasks'; setTimeout(()=>{ const ts=useTaskStore();ts.loadDetail(id);const u='/api/v1/extraction/tasks/'+id+'/results?offset=0&limit=10';app.api(u,{_silent:true}).then(r=>r.json()).then(j=>{ts.results=j.results||(Array.isArray(j)?j:[]);ts.resTotal=j.total||(Array.isArray(j)?j.length:0)}).catch(e=>{}) },100) }
</script>
