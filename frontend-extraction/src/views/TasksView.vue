<template>
  <div class="tasks-view">
    <div class="main-header"><div><h2>任务中心</h2><p>管理提取任务，查看执行进度与结果</p></div><button class="btn btn-primary" @click="openCreate('file_upload')">＋ 新建任务</button></div>
    <!-- ── 统计卡片 ── -->
    <div class="stat-grid">
      <div class="stat-card stat-donut" @click="store.filter.status='';store.load()">
        <div style="display:flex;align-items:center;gap:18px">
          <div style="position:relative;width:64px;height:64px;flex-shrink:0">
            <svg viewBox="0 0 40 40" style="width:64px;height:64px;transform:rotate(-90deg)">
              <circle cx="20" cy="20" r="15" fill="none" stroke="#e5e7eb" stroke-width="5"/>
              <circle cx="20" cy="20" r="15" fill="none" stroke="url(#g1)" stroke-width="5" :stroke-dasharray="arc(store.stats.total,store.stats.success)+' 94.2'" stroke-linecap="butt"/>
              <circle cx="20" cy="20" r="15" fill="none" stroke="url(#g2)" stroke-width="5" :stroke-dasharray="arc(store.stats.total,store.stats.failed)+' 94.2'" :stroke-dashoffset="-(94.2*store.stats.success/Math.max(store.stats.total,1))" stroke-linecap="butt"/>
              <circle cx="20" cy="20" r="15" fill="none" stroke="url(#g3)" stroke-width="5" :stroke-dasharray="arc(store.stats.total,store.stats.running)+' 94.2'" :stroke-dashoffset="-(94.2*(store.stats.success+store.stats.failed)/Math.max(store.stats.total,1))" stroke-linecap="butt"/>
              <defs>
                <linearGradient id="g1" x1="0%" y1="0%" x2="100%" y2="100%"><stop offset="0%" stop-color="#4ade80"/><stop offset="100%" stop-color="#10b981"/></linearGradient>
                <linearGradient id="g2" x1="0%" y1="0%" x2="100%" y2="100%"><stop offset="0%" stop-color="#f87171"/><stop offset="100%" stop-color="#ef4444"/></linearGradient>
                <linearGradient id="g3" x1="0%" y1="0%" x2="100%" y2="100%"><stop offset="0%" stop-color="#60a5fa"/><stop offset="100%" stop-color="#3b82f6"/></linearGradient>
              </defs>
            </svg>
            <div style="position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);text-align:center">
              <span style="font-size:22px;font-weight:700;color:#1f2937">{{store.stats.total||0}}</span>
            </div>
          </div>
          <div style="flex:1">
            <div style="font-size:22px;font-weight:700;color:#475569">总任务</div>
            <div style="font-size:13px;color:var(--c-text-muted);margin-top:2px">{{store.stats.today>0?'+'+store.stats.today+' 今日':'—'}}</div>
            <div style="display:flex;gap:12px;margin-top:4px;font-size:13px">
              <span style="color:#10b981;font-weight:600">● {{store.stats.success||0}} 完成</span>
              <span style="color:#e5e7eb">|</span>
              <span style="color:#ef4444;font-weight:600">● {{store.stats.failed||0}} 失败</span>
              <span style="color:#06b6d4;font-weight:600">● {{store.stats.running||0}} 运行中</span>
            </div>
          </div>
        </div>
      </div>
      <div class="stat-card stat-green" @click="toggleStatusFilter('completed')" :class="{active:store.filter.status==='completed'}">
        <div class="stat-icon" v-html="icons.check||'✓'"></div><div class="stat-val" style="color:#10b981">{{store.stats.success||0}}</div><div class="stat-lbl">已完成</div>
        <div style="display:flex;align-items:center;gap:8px;margin-top:4px"><div class="mini-progress"><div class="mini-bar" style="background:#10b981" :style="{width:pct(store.stats.success)+'%'}"></div></div><span style="font-size:10px;color:var(--c-text-muted)">{{pct(store.stats.success)}}%</span></div>
      </div>
      <div class="stat-card stat-red" @click="toggleStatusFilter('failed')" :class="{active:store.filter.status==='failed'}">
        <div class="stat-icon" v-html="icons.alert||'!'"></div><div class="stat-val" style="color:#dc2626">{{store.stats.failed||0}}</div><div class="stat-lbl">处理失败</div><div style="font-size:11px" :style="{color:store.stats.failed>0?'#dc2626':'var(--c-text-muted)'}">{{store.stats.failed>0?store.stats.failed+' 项失败':'—'}}</div>
      </div>
      <div class="stat-card stat-cyan" @click="app.activeTab='schedules'" style="cursor:pointer">
        <div class="stat-icon" v-html="icons.clock||'⏰'"></div><div class="stat-val" style="color:#0891b2">{{store.stats.scheduled||0}}</div><div class="stat-lbl">定时任务</div>
      </div>
      <div class="stat-card stat-amber">
        <div class="stat-icon" v-html="icons.cube||'📦'"></div><div class="stat-val" style="color:#d97706">{{store.stats.total_processed||0}}</div><div style="display:flex;align-items:center;gap:8px"><div class="stat-lbl" style="margin-bottom:0">累计处理</div><div style="font-size:10px;color:#d97706">{{store.stats.today_processed>0?'今日+'+store.stats.today_processed:'—'}}</div></div>
      </div>
    </div>

    <!-- ── 筛选工具栏 ── -->
    <div class="filter-bar">
      <select v-model="store.filter.status" @change="store.page=1;store.load()" class="f-select" style="width:110px"><option value="">全部状态</option><option v-for="s in ['pending','running','completed','failed','paused','cancelled']" :key="s" :value="s">{{store.stLabel(s)}}</option></select>
      <select v-model="store.filter.type" @change="store.page=1;store.load()" class="f-select" style="width:100px"><option value="">全部类型</option><option value="once">一次性</option><option value="daily">每天</option><option value="hourly">每小时</option><option value="weekly">每周</option><option value="cron">Cron</option></select>
      <select v-model="store.filter.source" @change="store.page=1;store.load()" class="f-select" style="width:110px"><option value="">全部数据源</option><option value="db_field">数据库字段</option><option value="file_upload">文件上传</option><option value="server_dir">服务器目录</option></select>
      <div style="position:relative;flex:1;max-width:220px"><span class="search-icon" v-html="icons.search||'🔍'"></span><input v-model="store.filter.search" @input="onSearchInput" placeholder="搜索任务名称..." class="f-input search-input" /></div>
      <div v-if="store.filter.config_id" class="filter-chip">📋 {{cfgName(store.filter.config_id)}}<span @click="store.filter.config_id='';store.page=1;store.load()" style="cursor:pointer;margin-left:4px;font-weight:700">&times;</span></div>
      <div style="flex:1"></div>
      <button class="btn-sm btn-danger-batch" v-if="store.selectedIds.length" @click="batchDelete" :class="{confirm:confirmingBatch}">{{confirmingBatch?'确认删除 '+store.selectedIds.length:'🗑 删除('+store.selectedIds.length+')'}}</button>
      <button class="btn-sm" v-if="store.selectedIds.length" @click="batchExport">📤 导出({{store.selectedIds.length}})</button>
    </div>

    <!-- ── 任务表格 ── -->
    <div class="table-card">
      <div class="table-wrap"><table>
        <thead><tr>
          <th style="width:32px"><input type="checkbox" @change="toggleAll" :checked="allSelected"></th>
          <th>任务名称</th><th>数据源</th><th>配置</th><th>模型</th><th>状态</th><th style="width:48px">并发</th><th style="width:52px">优先级</th><th>进度</th><th>平均耗时</th><th>调度</th><th style="width:60px">落库</th><th style="width:90px">策略</th><th>创建时间</th><th style="width:130px">操作</th>
        </tr></thead>
        <tbody>
          <tr v-for="(t,i) in store.paged" :key="t.id" :class="{'row-first':i===0}">
            <td><input type="checkbox" :value="t.id" v-model="store.selectedIds"></td>
            <td><a href="javascript:void(0)" @click="openDetail(t.id)" style="font-weight:600;color:var(--c-accent)">{{t.name}}</a></td>
            <td style="font-size:12px;color:var(--c-text-muted);max-width:150px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" :title="store.sLabel(t.source)">{{store.sLabel(t.source)}}</td>
            <td style="font-size:12px"><a href="javascript:void(0)" @click="goConfigs(t.config_id)" style="color:var(--c-accent)">{{cfgName(t.config_id)}}</a></td>
            <td style="font-size:12px"><a href="javascript:void(0)" @click="goModels" style="color:var(--c-accent)">{{mdlName(t.model_id)}}</a></td>
            <td><span class="tag" :class="'tag-'+t.status">{{store.stLabel(t.status)}}</span></td>
            <td style="text-align:center;font-size:11px" :style="{color:t.actual_concurrency&&t.actual_concurrency<(t.exec_settings?.concurrency||5)?'#f59e0b':'var(--c-text-muted)'}">{{t.actual_concurrency||t.exec_settings?.concurrency||5}}</td>
            <td style="text-align:center;font-size:11px;font-weight:500" :style="{color:(t.exec_settings?.priority||5)>=7?'#ef4444':(t.exec_settings?.priority||5)<=3?'#6b7280':''}">{{t.exec_settings?.priority||5}}</td>
            <td style="min-width:100px"><div class="progress-wrap"><div class="progress-bar" :class="'bar-'+t.status" :style="{width:progressWidth(t)+'%'}"></div></div><div style="font-size:10px;color:#6b7280;margin-top:4px">{{progressText(t)}}</div></td>
            <td style="font-size:11px;color:var(--c-text-muted)">{{store.fmtMs(t.avg_duration_ms)}}</td>
            <td style="font-size:13px">{{store.schLabel(t)}}</td>
            <td style="text-align:center"><span class="saved-dot" :style="{background:(t.saved_count||0)>0?'#10b981':'#d1d5db'}"></span></td>
            <td style="font-size:11px;color:var(--c-text-muted)">{{t.exec_settings?.conflict_strategy==='overwrite'?'覆盖':t.exec_settings?.conflict_strategy==='append'?'追加':'跳过'}}</td>
            <td style="font-size:11px;color:var(--c-text-muted)" v-html="store.fmtDate(t.created_at)"></td>
            <td><div class="btn-group">
              <button class="btn-icon" @click="openDetail(t.id)" title="详情" v-html="icons.edit||'📋'"></button>
              <button v-if="t.status==='running'" class="btn-icon" @click="store.pause(t.id)" title="暂停" v-html="icons.pause||'⏸'"></button>
              <button v-if="t.status==='paused'" class="btn-icon" @click="store.resume(t.id)" title="继续" v-html="icons.play||'▶'"></button>
              <button class="btn-icon" @click="cloneTask(t)" title="克隆" v-html="icons.copy||'📋'"></button>
              <button class="btn-icon btn-icon-del" :class="{confirm:confirmingDelete===t.id}" @click.stop="confirmDelete(t)" :title="confirmingDelete===t.id?'确认删除':'删除'" v-html="confirmingDelete===t.id?'✓':(icons.trash||'🗑')"></button>
            </div></td>
          </tr>
          <tr v-if="store.paged.length===0"><td colspan="15" class="empty-cell">
            <div class="empty-state"><div class="empty-icon" v-html="icons.ai||'🐙'"></div><h3>暂无提取任务</h3><p>让八爪鱼帮你从文档和数据库中提取结构化数据，支持定时跑批、落库导出</p>
              <div class="quick-actions">
                <button class="btn btn-primary" @click="openCreate('db_field')">🗄 从数据库提取</button>
                <button class="btn" @click="openCreate('file_upload')">📁 从文件提取</button>
                <button class="btn" @click="openCreate('server_dir')">📂 从服务器目录</button>
              </div>
            </div>
          </td></tr>
        </tbody>
      </table></div>
      <!-- 分页 -->
      <div class="pagination" v-if="store.totalPages>1">
        <span style="font-size:12px;color:var(--c-text-muted);margin-right:16px">共 {{store.total}} 条</span>
        <button :disabled="store.page<=1" @click="store.page--;store.load()">◀ 上一页</button>
        <span class="page-cur">第 {{store.page}} 页</span>
        <span style="color:var(--c-text-muted)">/ 共 {{store.totalPages}} 页</span>
        <button :disabled="store.page>=store.totalPages" @click="store.page++;store.load()">下一页 ▶</button>
        <span style="margin-left:12px;font-size:11px;color:var(--c-text-muted)">跳至</span>
        <input v-model="jumpPage" @keyup.enter="goPage" style="width:40px;padding:2px 6px;border:1px solid var(--c-border);border-radius:4px;text-align:center;font-size:12px" placeholder="N">
      </div>
    </div>

    <!-- ── 任务详情弹窗 ── -->
    <div v-if="store.detail" class="modal-overlay" @click.self="closeDetail"><div class="modal modal-xl">
      <div class="detail-header" :class="'dh-'+store.detail.status">
        <button class="btn-sm dh-back" @click="closeDetail">← 返回</button>
        <h2 style="margin:0;font-size:18px;cursor:pointer">{{store.detail.name}}</h2>
        <span class="tag" :class="'tag-'+store.detail.status">{{store.stLabel(store.detail.status)}}</span>
        <span class="text-muted">配置: {{cfgName(store.detail.config_id)}} · 模型: {{mdlName(store.detail.model_id)}}</span>
        <span v-if="store.detail.status==='running'" style="font-size:11px;color:#3b82f6">🟢 实时</span>
      </div>
      <div class="detail-grid"><div class="text-muted">进度: {{store.detail.success_count}}/{{store.detail.total_count}} ({{store.detail.progress_pct}}%)</div><div class="text-muted">耗时: {{store.fmtMs(store.detail.total_duration_ms)}}</div><div class="text-muted">平均: {{store.fmtMs(store.detail.avg_duration_ms)}}/条 · 模型: {{store.fmtMs(store.detail.model_avg_ms)}}</div><div class="text-muted">创建: {{store.detail.created_at}} · {{store.detail.created_by||''}}</div></div>
      <div v-if="store.detail.status==='paused'||store.detail.status==='partial'||store.detail.status==='failed'" class="checkpoint-banner" @click="store.resume(store.detail.id);closeDetail()">
        ⚡ 检测到断点 · 已完成 {{store.detail.success_count}}/{{store.detail.total_count}} ({{store.detail.progress_pct}}%) · 点击从此处继续
      </div>

      <!-- 子Tabs: 结果 / 失败 / 性能 / 日志 -->
      <div class="sub-tabs"><div v-for="dt in detailTabs" :key="dt.key" class="sub-tab" :class="{active:detailTab===dt.key}" @click="detailTab=dt.key;if(dt.key==='perf')renderPerf()">{{dt.label}}<span v-if="dt.key==='results'"> ({{store.results.length}})</span></div></div>

      <div v-if="detailTab==='results'" class="results-list"><div v-for="r in store.results.slice(0,100)" :key="r.id" class="result-item"><span class="tag" :class="'tag-'+r.status">{{r.status}}</span><span class="text-muted" style="min-width:120px">{{r.source_ref}}</span><span class="text-muted" style="min-width:60px">{{store.fmtMs(r.duration_ms)}}</span><span v-if="r.extracted" style="font-size:11px;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{JSON.stringify(r.extracted).slice(0,100)}}</span></div></div>

      <div v-if="detailTab==='failures'"><div v-for="f in (store.detail.failure_items||[]).slice(0,50)" :key="f.index" class="result-item fail-item"><span class="tag tag-failed">failed</span><span class="text-muted">{{f.source_ref}}</span><span style="font-size:11px;color:#dc2626;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{f.error}}</span></div><div v-if="!(store.detail.failure_items||[]).length" class="empty">暂无失败记录</div></div>

      <div v-if="detailTab==='perf'"><div id="chart-duration" style="height:200px"></div><div id="chart-failure" style="height:200px;margin-top:10px"></div></div>

      <div v-if="detailTab==='logs'"><pre v-if="store.detail.logs?.length" class="log-block">{{store.detail.logs.map(l=>l.time+' ['+l.level+'] '+l.msg).join('\n')}}</pre><div v-else class="empty">暂无日志</div></div>
    </div></div>

    <!-- ── 新建任务向导 ── -->
    <div v-if="store.creating" class="modal-overlay" @click.self="store.creating=false"><div class="modal" style="max-width:550px">
      <h3>新建任务 — 步骤 {{store.wizardStep+1}}/3</h3>

      <template v-if="store.wizardStep===0">
        <label>任务名称 <input v-model="store.newTask.name" class="form-input" style="width:100%" placeholder="输入任务名称" /></label>
        <label>数据源类型 <select v-model="store.newTask.source.type" class="form-select" style="width:100%"><option value="file_upload">📁 文件上传</option><option value="db_field">🗄 数据库字段</option><option value="server_dir">📂 服务器目录</option><option value="existing_files">📋 已有文件</option></select></label>
        <template v-if="store.newTask.source.type==='file_upload'">
          <div class="drop-zone" @dragover.prevent @drop.prevent="onDrop" @click="pickFile"><div style="font-size:28px">📁</div><div>拖拽文件到此处或点击上传</div><div style="font-size:10px;color:var(--c-text-muted)">支持 PDF/DOCX/XLSX/CSV/TXT/MD (上限50MB)</div></div>
          <input type="file" ref="fileInput" multiple @change="onFiles" accept=".pdf,.docx,.doc,.txt,.md,.xlsx,.xls,.csv" style="display:none">
          <div v-for="(f,i) in uploadFiles" :key="i" class="file-item"><span>{{f.name}}</span><span class="text-muted">{{formatSize(f.size)}}</span><span :style="{color:f.status==='done'?'#10b981':f.status==='error'?'#ef4444':'#f59e0b'}">{{f.status==='done'?'✅':f.status==='error'?'❌':'⏳'}}</span></div>
        </template>
        <template v-if="store.newTask.source.type==='db_field'">
          <label>表名 <input v-model="store.newTask.source.table_name" class="form-input" style="width:100%" placeholder="table_name" /></label>
          <label>字段名 <input v-model="store.newTask.source.field_name" class="form-input" style="width:100%" placeholder="content_field" /></label>
        </template>
        <template v-if="store.newTask.source.type==='server_dir'">
          <label>目录路径 <input v-model="store.newTask.source.dir_path" class="form-input" style="width:100%" placeholder="/data/files" /></label>
          <label>文件匹配 <input v-model="store.newTask.source.file_pattern" class="form-input" style="width:100%" placeholder="*" /></label>
        </template>
      </template>

      <template v-if="store.wizardStep===1">
        <label>提取配置 <select v-model="store.newTask.config_id" class="form-select" style="width:100%"><option value="">— 选择配置 —</option><option v-for="c in configs" :key="c.id" :value="c.id">{{c.name}} ({{c.field_count}}字段)</option></select></label>
        <label>模型 <select v-model="store.newTask.model_id" class="form-select" style="width:100%"><option value="">— 选择模型(可选) —</option><option v-for="m in models" :key="m.id" :value="m.id">{{m.name}} ({{m.mode}})</option></select></label>
        <label>并发数 <input v-model.number="store.newTask.exec_settings.concurrency" type="number" class="form-input" style="width:80px" min="1" max="20" /></label>
        <label>优先级 <select v-model.number="store.newTask.exec_settings.priority" class="form-select" style="width:80px"><option v-for="p in [1,2,3,4,5,6,7,8,9,10]" :key="p" :value="p">{{p}}</option></select></label>
      </template>

      <template v-if="store.wizardStep===2">
        <label>执行方式 <select v-model="store.newTask.exec_settings.schedule_type" class="form-select" style="width:100%"><option value="once">一次性</option><option value="daily">每天 08:00</option><option value="hourly">每小时整点</option><option value="cron">Cron 表达式</option></select></label>
        <label v-if="store.newTask.exec_settings.schedule_type==='cron'">Cron <input v-model="store.newTask.exec_settings.schedule_cron" class="form-input" style="width:100%" placeholder="0 8 * * *" /></label>
        <label>落库策略 <select v-model="store.newTask.exec_settings.conflict_strategy" class="form-select" style="width:100%"><option value="skip">跳过已有</option><option value="overwrite">覆盖已有</option><option value="append">追加</option></select></label>
        <label>落库表名 <input v-model="store.newTask.exec_settings.target_table" class="form-input" style="width:100%" placeholder="留空自动命名" /></label>
      </template>

      <div class="modal-actions">
        <button class="btn" v-if="store.wizardStep>0" @click="store.wizardStep--">上一步</button>
        <button class="btn" @click="store.creating=false">取消</button>
        <button v-if="store.wizardStep<2" class="btn btn-primary" @click="nextStep">下一步</button>
        <button v-else class="btn btn-primary" @click="createTask">创建</button>
      </div>
    </div></div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useTaskStore } from '../stores/tasks.js'
import { useAppStore } from '../stores/app.js'

const store = useTaskStore(); const app = useAppStore()
const icons = window.Icons || {}
const confirmingDelete = ref(null); const confirmingBatch = ref(false); const jumpPage = ref('')
const configs = ref([]); const models = ref([])
const allSelected = computed(() => store.paged.length>0 && store.paged.every(t=>store.selectedIds.includes(t.id)))

onMounted(async()=>{store.load();store.loadStats()
  try{configs.value=await(await app.api('/api/v1/extraction/configs')).json()}catch(e){}
  try{models.value=await(await app.api('/api/v1/extraction/models')).json()}catch(e){}
  // 运行中任务自动轮询
  setInterval(()=>{if(app.activeTab==='tasks'){const hasRunning=store.list.some(t=>t.status==='running');if(hasRunning||!store.list.length){store.load();store.loadStats()}}},1000)
})

function pct(n){const t=store.stats.total||1;return Math.round(n/t*100)}
function arc(total,n){return total>0?Math.round(n/total*94.2):0}
function progressWidth(t){if(t.status==='completed'||t.status==='failed'||t.status==='pending')return 100;return t.total_count>0?Math.round(t.success_count/t.total_count*100):0}
function progressText(t){if(t.status==='pending'&&t.total_count>0)return'0/'+t.total_count+' · 待执行';if(t.total_count===0)return t.status==='completed'?'已完成':t.status==='failed'?'已失败':'待执行';return t.success_count+'/'+t.total_count+' · '+Math.round(t.success_count/t.total_count*100)+'%'}
function cfgName(id){const c=configs.value.find(x=>x.id===id);return c?c.name:id?.slice(0,8)||'—'}
function mdlName(id){const m=models.value.find(x=>x.id===id);return m?m.name:id?.slice(0,8)||'—'}

function toggleStatusFilter(s){if(store.filter.status===s){store.filter.status=''}else store.filter.status=s;store.page=1;store.load()}
function onSearchInput(){clearTimeout(window._searchTimer);window._searchTimer=setTimeout(()=>{store.page=1;store.load()},300)}
function toggleAll(){if(allSelected.value)store.selectedIds=store.selectedIds.filter(id=>!store.paged.some(t=>t.id===id));else store.paged.forEach(t=>{if(!store.selectedIds.includes(t.id))store.selectedIds.push(t.id)})}
function goPage(){const n=Math.min(store.totalPages,Math.max(1,parseInt(jumpPage.value)||1));store.page=n;jumpPage.value='';store.load()}

const detailTab=ref('results');const detailTabs=[{key:'results',label:'结果'},{key:'failures',label:'失败'},{key:'perf',label:'性能'},{key:'logs',label:'日志'}]
let pollTimer=null;let sseSource=null
function openDetail(id){store.loadDetail(id);detailTab.value='results';startSSE(id)}
function startSSE(id){try{sseSource=new EventSource('/api/v1/extraction/tasks/'+id+'/progress');sseSource.onmessage=function(e){try{const d=JSON.parse(e.data);if(d.stage==='progress'&&d.data){store.detail.total_count=d.data.total;store.detail.success_count=d.data.success;store.detail.failed_count=d.data.failed;store.detail.progress_pct=d.data.pct}if(d.stage==='done'){sseSource.close();store.loadDetail(id)}}catch(ex){}}}catch(e){}}
function closeDetail(){clearInterval(pollTimer);if(sseSource)sseSource.close();store.detail=null}
function closeDetail(){clearInterval(pollTimer);store.detail=null}
function renderPerf(){setTimeout(()=>{const rs=store.results;if(!rs.length)return;const durBins=[0,0,0,0,0],labels=['0-500ms','0.5-1s','1-30s','30s-1m','>1m'];rs.forEach(r=>{const d=r.duration_ms||0;if(d<500)durBins[0]++;else if(d<1000)durBins[1]++;else if(d<30000)durBins[2]++;else if(d<60000)durBins[3]++;else durBins[4]++});const fails={};rs.filter(r=>r.status==='failed').forEach(r=>{const k=r.error||'未知';fails[k]=(fails[k]||0)+1});const el=document.getElementById('chart-duration');if(el&&window.echarts){const c=window.echarts.init(el);c.setOption({tooltip:{trigger:'axis'},xAxis:{data:labels,axisLabel:{fontSize:10}},yAxis:{axisLabel:{fontSize:10}},series:[{type:'bar',data:durBins,itemStyle:{color:'#6366f1'}}],grid:{top:10,left:40,right:10,bottom:30}})};const el2=document.getElementById('chart-failure');if(el2){const c2=window.echarts.init(el2);c2.setOption({tooltip:{trigger:'item'},series:[{type:'pie',radius:['40%','70%'],data:Object.entries(fails).map(e=>({name:e[0].slice(0,20),value:e[1]})),label:{fontSize:10}}],grid:{top:10}})}},300)}
function confirmDelete(t){if(confirmingDelete.value===t.id){store.remove(t.id);confirmingDelete.value=null}else confirmingDelete.value=t.id}
async function batchDelete(){if(!confirmingBatch.value){confirmingBatch.value=true;setTimeout(()=>confirmingBatch.value=false,3000);return};const ids=store.selectedIds.slice();for(const id of ids){try{await app.api('/api/v1/extraction/tasks/'+id,{method:'DELETE'})}catch(e){}};store.selectedIds=[];confirmingBatch.value=false;store.load();app.t('已删除 '+ids.length+' 个任务','success')}
async function batchExport(){for(const id of store.selectedIds){try{const r=await app.api('/api/v1/extraction/tasks/'+id+'/export',{method:'POST',body:{format:'json'}});const d=await r.json();const b=new Blob([JSON.stringify(d.results,null,2)],{type:'application/json'});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download=id+'.json';a.click()}catch(e){}}}

function openCreate(type){store.newTask.source.type=type;store.newTask.name='';store.wizardStep=0;store.creating=true}
function cloneTask(t){store.newTask.name=(t.name||'')+' (副本)';store.newTask.config_id=t.config_id;store.newTask.model_id=t.model_id;store.newTask.source=JSON.parse(JSON.stringify(t.source||{}));store.newTask.exec_settings=JSON.parse(JSON.stringify(t.exec_settings||{}));store.wizardStep=1;store.creating=true}
function goConfigs(cid){store.filter.config_id=cid;store.page=1;store.load()}
function goModels(){app.activeTab='models'}

const uploadFiles=ref([]);const fileInput=ref(null)
function pickFile(){fileInput.value?.click()}
function onDrop(e){addFiles(Array.from(e.dataTransfer.files||[]))}
function onFiles(e){addFiles(Array.from(e.target.files||[]));e.target.value=''}
function addFiles(files){const allowed=['pdf','docx','doc','txt','md','xlsx','xls','csv'];files.forEach(f=>{const ext=(f.name||'').split('.').pop().toLowerCase();if(!allowed.includes(ext)){app.t('不支持: '+f.name,'warning');return};if(f.size>50*1024*1024){app.t(f.name+' 超50MB','warning');return};uploadFiles.value.push({name:f.name,size:f.size,status:'uploading',file:f});uploadOne(f,uploadFiles.value[uploadFiles.value.length-1])})}
async function uploadOne(f,item){try{const fd=new FormData();fd.append('files',f);const r=await app.api('/api/v1/docs/upload',{method:'POST',body:fd});const j=await r.json();const first=(j.results||[])[0];if(first?.id){item.doc_id=first.id;item.status='done'}else{item.status='error';item.error='上传失败'}}catch(e){item.status='error';item.error=e.message}}
function formatSize(b){if(!b)return'0B';if(b<1024)return b+'B';if(b<1048576)return(b/1024).toFixed(1)+'KB';return(b/1048576).toFixed(1)+'MB'}
function nextStep(){store.wizardStep++;if(store.wizardStep===2){if(!store.newTask.exec_settings.priority)store.newTask.exec_settings.priority=5}}
async function createTask(){const done=uploadFiles.value.filter(f=>f.status==='done');if(store.newTask.source.type==='file_upload'&&done.length)store.newTask.source.file_ids=done.map(f=>f.doc_id);await app.api('/api/v1/extraction/tasks',{method:'POST',body:{...store.newTask}});store.creating=false;store.wizardStep=0;uploadFiles.value=[];store.load();app.t('任务已创建','success')}
</script>

<style scoped>
.tasks-view { display: flex; flex-direction: column; gap: 12px; height: calc(100vh - 50px); overflow-y: auto; padding-bottom: 20px; }
/* stat cards */
.stat-grid { display: grid; grid-template-columns: 2fr 1fr 1fr 1fr 1fr; gap: 10px; }
.stat-card { background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 10px; padding: 14px; cursor: default; transition: all .15s; }
.stat-card.active { box-shadow: 0 0 0 2px var(--c-accent); }
.stat-donut { grid-column: span 1; background: linear-gradient(180deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa,#3b82f6) left/4px 100% no-repeat, linear-gradient(90deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa,#3b82f6) bottom/100% 2px no-repeat, #f8fafc; }
.stat-green { background: linear-gradient(135deg,#f5fdf9,#e6f9f0,#d1f5e3); border-left: 4px solid #6ee7b7; cursor: pointer; }
.stat-red { background: linear-gradient(135deg,#fefafa,#fef0f0,#fdd5d5); border-left: 4px solid #fca5a5; cursor: pointer; }
.stat-cyan { background: linear-gradient(135deg,#f5fdfd,#e6f9fa,#d0f2f5); border-left: 4px solid #67e8f9; }
.stat-amber { background: linear-gradient(135deg,#fffcf5,#fef6e0,#fde9b0); border-left: 4px solid #fcd34d; }
.stat-icon { width: 20px; height: 20px; margin-bottom: 4px; color: var(--c-text-muted); }
.stat-val { font-size: 22px; font-weight: 700; }
.stat-lbl { font-size: 11px; color: var(--c-text-muted); margin-bottom: 2px; }
.mini-progress { height: 6px; flex: 1; border-radius: 3px; background: #e5e7eb; overflow: hidden; }
.mini-bar { height: 100%; border-radius: 3px; transition: width .3s; }
/* filter bar */
.filter-bar { display: flex; gap: 8px; align-items: center; padding: 8px 12px; background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 10px; flex-wrap: wrap; }
.f-select { padding: 5px 8px; border: 1px solid var(--c-border); border-radius: 6px; font-size: 12px; background: var(--c-surface); color: var(--c-text); }
.f-input { padding: 5px 8px; border: 1px solid var(--c-border); border-radius: 6px; font-size: 12px; background: var(--c-surface); color: var(--c-text); }
.search-input { padding-left: 28px !important; }
.search-icon { position: absolute; left: 8px; top: 50%; transform: translateY(-50%); color: var(--c-text-muted); }
.filter-chip { display: flex; align-items: center; gap: 4px; padding: 3px 8px; background: #eff6ff; border-radius: 20px; font-size: 11px; color: var(--c-accent); white-space: nowrap; }
/* table */
.table-card { background: var(--c-surface); border-radius: 12px; box-shadow: 0 2px 8px rgba(0,0,0,.06); overflow: hidden; display: flex; flex-direction: column; }
.table-wrap { overflow-x: auto; }
.actions { display: flex; gap: 4px; }
.btn-group { display: flex; gap: 3px; }
.btn-icon { width: 26px; height: 26px; border: 1px solid var(--c-border); border-radius: 6px; background: var(--c-surface); cursor: pointer; display: inline-flex; align-items: center; justify-content: center; font-size: 12px; }
.btn-icon:hover { background: var(--c-bg); }
.btn-icon-del { color: var(--c-text-muted); }
.btn-icon-del:hover { color: #ef4444; border-color: #fca5a5; background: #fef2f2; }
.btn-icon-del.confirm { background: #ff8a8a; color: #fff; border-color: #ff8a8a; }
.btn-danger-batch { border: 1px solid #fca5a5; color: #ef4444; }
.btn-danger-batch.confirm { background: #ff8a8a; color: #fff; border-color: #ff8a8a; }
.btn-danger-batch:hover { background: #fef2f2; }
/* tags */
.tag { display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 500; }
.tag-completed,.tag-success { background: #ecfdf5; color: #059669; }
.tag-failed { background: #fef2f2; color: #dc2626; }
.tag-running { background: #eff6ff; color: #3b82f6; }
.tag-pending { background: #f3f4f6; color: #374151; }
.tag-paused,.tag-partial { background: #fffbeb; color: #d97706; }
.tag-cancelled { background: #fef2f2; color: #9ca3af; }
/* progress */
.progress-wrap { width: 100%; height: 5px; background: #e5e7eb; border-radius: 3px; overflow: hidden; }
.progress-bar { height: 100%; border-radius: 3px; transition: width .3s; }
.bar-completed { background: #10b981; }
.bar-failed { background: #ef4444; }
.bar-running { background: #3b82f6; animation: pulse 1.5s infinite; }
.bar-partial { background: #f59e0b; }
.bar-pending { background: #e5e7eb; }
@keyframes pulse { 0%,100% { opacity:1 } 50% { opacity:.5 } }
.saved-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; }
.row-first { border-left: 2px solid var(--c-accent); }
/* pagination */
.pagination { display: flex; align-items: center; gap: 8px; padding: 10px 14px; border-top: 1px solid var(--c-border-light); }
.page-cur { padding: 4px 12px; border-radius: 6px; font-weight: 600; background: linear-gradient(135deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa); color: #fff; }
/* empty */
.empty-cell { padding: 0 !important; }
.empty-state { text-align: center; padding: 48px 20px; }
.empty-icon { font-size: 40px; margin-bottom: 12px; }
.empty-state h3 { font-size: 16px; margin: 0 0 4px; color: var(--c-text); }
.empty-state p { font-size: 13px; color: var(--c-text-muted); margin: 0 0 16px; }
.quick-actions { display: flex; gap: 8px; justify-content: center; }
/* detail modal */
.modal-xl { max-width: 900px !important; }
.detail-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; font-size: 13px; margin: 8px 0; }
.results-list { max-height: 300px; overflow-y: auto; display: flex; flex-direction: column; gap: 3px; }
.result-item { display: flex; gap: 6px; align-items: center; padding: 4px 8px; background: var(--c-bg); border-radius: 4px; font-size: 12px; }
.log-block { background: var(--c-bg); padding: 10px; border-radius: 6px; font-size: 11px; max-height: 200px; overflow-y: auto; white-space: pre-wrap; margin-top: 8px; }
details { margin-top: 8px; font-size: 12px; }
summary { cursor: pointer; color: var(--c-accent); }
.btn-close { margin-top: 12px; }
/* detail */
.detail-header { display: flex; align-items: center; gap: 10px; padding: 12px 16px; margin: -24px -24px 0; border-radius: 12px 12px 0 0; }
.dh-completed { background: #ecfdf5; }
.dh-failed { background: #fef2f2; }
.dh-running { background: #eff6ff; }
.dh-partial { background: #fff7ed; }
.dh-pending { background: #f5f3ff; }
.dh-paused { background: #fffbeb; }
.dh-back { border: 1px solid var(--c-border); background: var(--c-surface); }
.sub-tabs { display: flex; gap: 0; border-bottom: 2px solid var(--c-border); margin: 8px 0; }
.sub-tab { padding: 6px 14px; border: none; background: none; cursor: pointer; font-size: 12px; color: var(--c-text-muted); border-bottom: 2px solid transparent; margin-bottom: -2px; }
.sub-tab.active { color: var(--c-accent); border-bottom-color: var(--c-accent); font-weight: 600; }
.fail-item { background: #fef2f2; }
.checkpoint-banner { background: linear-gradient(135deg,#fef3c7,#fde68a); border: 1px solid #f59e0b; border-radius: 8px; padding: 10px 16px; font-size: 13px; cursor: pointer; color: #92400e; text-align: center; margin: 8px 0; transition: all .15s; }
.checkpoint-banner:hover { background: linear-gradient(135deg,#fde68a,#fcd34d); }
/* wizard */
.drop-zone { border: 2px dashed var(--c-border); border-radius: 10px; padding: 24px; text-align: center; cursor: pointer; transition: all .15s; font-size: 13px; color: var(--c-text-muted); }
.drop-zone:hover { border-color: var(--c-accent); background: #eff6ff; }
.file-item { display: flex; gap: 8px; align-items: center; padding: 4px 8px; background: var(--c-bg); border-radius: 4px; font-size: 12px; }
</style>
