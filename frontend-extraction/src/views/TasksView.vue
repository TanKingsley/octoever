<template>
<template v-if="!store.detail">
  <div class="main-header">
    <div><h2>任务中心</h2><p>管理提取任务，查看执行进度与结果</p></div>
    <div style="display:flex;align-items:center;gap:6px;">
    <button class="tool-btn tool-btn-primary" @click="app.activeTab='sys';app.sysTab='schedule'">⚙ 调度</button>
    <button class="btn btn-primary" @click="openCreateWizard('file_upload')" style="box-shadow:0 4px 14px rgba(79,110,247,.25);transition:all .2s;" onmouseenter="this.style.transform='translateY(-1px)';this.style.boxShadow='0 6px 20px rgba(79,110,247,.35)'" onmouseleave="this.style.transform='';this.style.boxShadow='0 4px 14px rgba(79,110,247,.25)'">+ 新建任务</button>
    </div>
  </div>
  <div class="main-body">
    <div class="stat-grid">
      <div class="stat-card" style="background:linear-gradient(180deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa,#3b82f6) left/4px 100% no-repeat,linear-gradient(90deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa,#3b82f6) bottom/100% 2px no-repeat,#f8fafc;box-shadow:0 0 0 1px rgba(0,0,0,.04),0 4px 16px -4px rgba(0,0,0,.06);border-radius:12px;grid-column:span 2;" @click="store.filter.status='';store.load()">
        <div style="display:flex;align-items:center;gap:18px;"><div style="position:relative;width:64px;height:64px;">
          <svg viewBox="0 0 40 40" style="width:64px;height:64px;transform:rotate(-90deg);filter:drop-shadow(0 2px 3px rgba(0,0,0,.12));">
            <circle cx="20" cy="20" r="15" fill="none" stroke="#e5e7eb" stroke-width="5"/>
            <circle cx="20" cy="20" r="15" fill="none" stroke="url(#g1)" stroke-width="5" :stroke-dasharray="(store.stats.total>0?Math.round(store.stats.success/store.stats.total*94.2):0)+' 94.2'"/><circle cx="20" cy="20" r="15" fill="none" stroke="url(#g2)" stroke-width="5" :stroke-dasharray="(store.stats.total>0?Math.round(store.stats.failed/store.stats.total*94.2):0)+' 94.2'" :stroke-dashoffset="-(store.stats.total>0?Math.round(store.stats.success/store.stats.total*94.2):0)"/><circle cx="20" cy="20" r="15" fill="none" stroke="url(#g3)" stroke-width="5" :stroke-dasharray="(store.stats.total>0?Math.round(store.stats.running/store.stats.total*94.2):0)+' 94.2'" :stroke-dashoffset="-(store.stats.total>0?Math.round((store.stats.success+store.stats.failed)/store.stats.total*94.2):0)"/><circle cx="20" cy="20" r="15" fill="none" stroke="url(#g4)" stroke-width="5" :stroke-dasharray="(store.stats.total>0?Math.round((store.stats.total-store.stats.success-store.stats.failed-store.stats.running-store.stats.scheduled)/store.stats.total*94.2):0)+' 94.2'" :stroke-dashoffset="-(store.stats.total>0?Math.round(store.stats.success/store.stats.total*94.2):0)"/><circle cx="20" cy="20" r="15" fill="none" stroke="url(#g5)" stroke-width="5" :stroke-dasharray="(store.stats.total>0?Math.round(store.stats.scheduled/store.stats.total*94.2):0)+' 94.2'" :stroke-dashoffset="-(store.stats.total>0?Math.round((store.stats.success+store.stats.failed+store.stats.running)/store.stats.total*94.2):0)"/>
            <defs><linearGradient id="g1"><stop offset="0%" stop-color="#4ade80"/><stop offset="100%" stop-color="#10b981"/></linearGradient><linearGradient id="g2"><stop offset="0%" stop-color="#f87171"/><stop offset="100%" stop-color="#ef4444"/></linearGradient><linearGradient id="g3"><stop offset="0%" stop-color="#60a5fa"/><stop offset="100%" stop-color="#3b82f6"/></linearGradient><linearGradient id="g4"><stop offset="0%" stop-color="#fbbf24"/><stop offset="100%" stop-color="#f59e0b"/></linearGradient><linearGradient id="g5"><stop offset="0%" stop-color="#a78bfa"/><stop offset="100%" stop-color="#8b5cf6"/></linearGradient></defs>
          </svg>
          <div style="position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);text-align:center"><span style="font-size:24px;font-weight:700;color:#1f2937;">{{store.stats.total||0}}</span></div>
        </div>
        <div style="flex:1;"><div style="font-size:24px;font-weight:700;color:#475569;">总任务</div><div class="stat-trend" :class="store.stats.today>0?'up':'neutral'" style="font-size:14px;margin-top:2px;">{{store.stats.today>0?'+'+store.stats.today+' 今日':'—'}}</div><div style="display:flex;gap:14px;margin-top:6px;font-size:14px;"><span style="color:#10b981;font-weight:600;">● {{store.stats.success||0}} 完成</span>|<span style="color:#ef4444;font-weight:600;">● {{store.stats.failed||0}} 失败</span>|<span style="color:#06b6d4;font-weight:600;">● {{store.stats.running||0}} 运行中</span></div></div></div>
      </div>
      <div class="stat-card" @click="toggleFilter('completed')" style="background:linear-gradient(135deg,#f5fdf9,#e6f9f0,#d1f5e3);box-shadow:0 8px 24px -4px rgba(16,185,129,.25);border-left:4px solid #6ee7b7;" :class="{'card-active completed-card':store.filter.status==='completed','card-glow completed-glow':highlightCard==='completed'}"><div class="stat-icon" v-html="icons.check"></div><div class="stat-val" style="color:#10b981;">{{store.stats.success||0}}</div><div class="stat-lbl">已完成</div><div style="display:flex;align-items:center;gap:8px;margin-top:4px;"><div class="progress" style="height:6px;flex:1;border-radius:3px;background:#e5e7eb;"><div class="progress-bar success" style="border-radius:3px;" :style="{width:(store.stats.total>0?Math.round(store.stats.success/store.stats.total*100):0)+'%'}"></div></div><span style="font-size:10px;color:var(--c-text-muted);">{{store.stats.total>0?Math.round(store.stats.success/store.stats.total*100):0}}%</span></div></div>
      <div class="stat-card" @click="toggleFilter('failed')" style="background:linear-gradient(135deg,#fefafa,#fef0f0,#fdd5d5);box-shadow:0 8px 24px -4px rgba(239,68,68,.2);border-left:4px solid #fca5a5;" :class="{'card-active failed-card':store.filter.status==='failed','failed-pulse':store.stats.failed>0,'card-glow failed-glow':highlightCard==='failed'}"><div class="stat-icon" v-html="icons.alert"></div><div class="stat-val" style="color:#dc2626;">{{store.stats.failed||0}}</div><div class="stat-lbl">处理失败</div></div>
      <div class="stat-card" @click="app.activeTab='schedules'" style="background:linear-gradient(135deg,#f5fdfd,#e6f9fa,#d0f2f5);border-left:4px solid #67e8f9;cursor:pointer;"><div class="stat-icon" v-html="icons.clock"></div><div class="stat-val" style="color:#0891b2;">{{store.stats.scheduled||0}}</div><div class="stat-lbl">定时任务</div></div>
      <div class="stat-card" style="background:linear-gradient(135deg,#fffcf5,#fef6e0,#fde9b0);border-left:4px solid #fcd34d;"><div class="stat-icon" v-html="icons.cube"></div><div class="stat-val" style="color:#d97706;">{{store.stats.total_processed||0}}</div><div class="stat-lbl">累计处理 · 今日+{{store.stats.today_processed||0}}</div></div>
    </div>
    <div class="card" style="margin-bottom:8px;"><div class="card-toolbar">
      <select class="form-select" v-model="store.filter.status" @change="store.page=1;store.load()" style="width:120px;"><option value="">全部状态</option><option value="pending">待执行</option><option value="running">处理中</option><option value="completed">完成</option><option value="failed">失败</option></select>
      <select class="form-select" v-model="store.filter.type" @change="store.page=1;store.load()" style="width:110px;"><option value="">全部类型</option><option value="once">一次性</option><option value="daily">每天</option><option value="hourly">每小时</option><option value="weekly">每周</option><option value="cron">Cron</option></select>
      <select class="form-select" v-model="store.filter.source" @change="store.page=1;store.load()" style="width:120px;"><option value="">全部数据源</option><option value="db_field">数据库字段</option><option value="file_upload">文件上传</option><option value="server_dir">服务器目录</option></select>
      <div style="position:relative;flex:1;max-width:240px;"><input class="form-input" v-model="store.filter.search" @input="onSearch" placeholder="搜索任务名称..." style="padding-left:30px;"><span v-html="icons.search" style="position:absolute;left:10px;top:50%;transform:translateY(-50%);color:var(--c-text-muted);"></span></div>
      <div v-if="store.filter.config_id" style="display:flex;align-items:center;gap:4px;padding:4px 10px;background:var(--c-accent-light);border-radius:20px;font-size:11px;color:var(--c-accent);">📋 {{cfgName(store.filter.config_id)}}<span @click="store.filter.config_id='';store.page=1;store.load()" style="cursor:pointer;font-weight:700">&times;</span></div>
      <div style="flex:1;"></div>
      <button class="btn btn-sm" @click="batchDelete" v-if="store.selectedIds.length">🗑 删除({{store.selectedIds.length}})</button>
    </div></div>
    <div class="card fill" style="box-shadow:0 2px 8px rgba(0,0,0,.06);border-radius:12px;overflow:hidden;"><div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table>
      <thead><tr><th style="width:32px;"><input type="checkbox" @change="toggleAll" :checked="allSelected"></th><th>任务名称</th><th>数据源</th><th>配置</th><th>模型</th><th>状态</th><th style="width:50px;">并发</th><th style="width:55px;">优先级</th><th>进度</th><th>平均耗时</th><th>调度</th><th style="width:80px;">落库</th><th style="width:120px;">落库策略</th><th>创建时间</th><th style="width:130px;">操作</th></tr></thead>
      <tbody>
        <tr v-for="(t,i) in store.paged" :key="t.id" :style="i===0?'border-left:2px solid var(--c-accent)':''" :class="{'row-flash':t.id===newTaskId}">
          <td><input type="checkbox" :value="t.id" v-model="store.selectedIds"></td>
          <td><a href="javascript:void(0)" @click="openDetail(t.id)" style="font-weight:600;">{{t.name}}</a></td>
          <td style="font-size:12px;color:var(--c-text-secondary);max-width:150px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="store.sLabel(t.source)">{{store.sLabel(t.source)}}</td>
          <td style="font-size:12px;"><a href="javascript:void(0)" @click="goConfigs(t.config_id)" style="color:var(--c-accent);">{{cfgName(t.config_id)}}</a></td>
          <td style="font-size:12px;"><a href="javascript:void(0)" @click="app.activeTab='models'" style="color:var(--c-accent);">{{mdlName(t.model_id)}}</a></td>
          <td><span class="tag" :class="'tag-'+t.status" @mouseenter="highlightCard=t.status" @mouseleave="highlightCard=''">{{store.stLabel(t.status)}}</span></td>
          <td style="text-align:center;font-size:11px;" :style="{color:(t.actual_concurrency||0)>0&&t.actual_concurrency<(t.exec_settings&&t.exec_settings.concurrency||5)?'#f59e0b':'var(--c-text-secondary)'}">{{(t.actual_concurrency||0)>0?t.actual_concurrency:(t.exec_settings&&t.exec_settings.concurrency||5)}}</td>
          <td style="text-align:center;font-size:11px;font-weight:500;" :style="{color:(t.exec_settings&&t.exec_settings.priority||5)>=7?'#ef4444':(t.exec_settings&&t.exec_settings.priority||5)<=3?'#6b7280':''}">{{t.exec_settings&&t.exec_settings.priority||5}}</td>
          <td style="min-width:100px;"><div class="progress" style="width:100%;"><div class="progress-bar" :class="t.status==='completed'?'success':t.status==='failed'?'danger':'running'" :style="{width:(t.status==='completed'||t.status==='failed'?100:t.total_count>0?Math.round(t.success_count/t.total_count*100):0)+'%'}"></div></div><div style="font-size:11px;color:#6b7280;">{{t.success_count||0}}/{{t.total_count||0}}</div></td>
          <td style="font-size:11px;color:var(--c-text-secondary);">{{store.fmtMs(t.avg_duration_ms)}}</td>
          <td style="font-size:14px;">{{store.schLabel(t)}}</td>
          <td style="text-align:center;"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;" :style="{background:(t.saved_count||0)>0?'#10b981':'#d1d5db'}"></span></td>
          <td style="font-size:11px;color:var(--c-text-secondary);">{{t.exec_settings&&t.exec_settings.conflict_strategy==='overwrite'?'覆盖':t.exec_settings&&t.exec_settings.conflict_strategy==='append'?'追加':'跳过'}}</td>
          <td style="font-size:11px;color:var(--c-text-secondary);" v-html="store.fmtDate(t.created_at)"></td>
          <td><div class="btn-group">
            <button class="btn btn-xs btn-icon" :class="t.status==='completed'?'hover-green':t.status==='failed'?'hover-red':t.status==='partial'?'hover-orange':t.status==='running'?'hover-blue':'hover-purple'" @click="openDetail(t.id)" title="详情" v-html="icons.edit||'📋'"></button>
            <button v-if="t.status==='running'" class="btn btn-xs btn-icon hover-blue" @click="store.pause(t.id)" title="暂停" v-html="icons.pause||'⏸'"></button>
            <button v-if="t.status==='paused'" class="btn btn-xs btn-icon hover-green" @click="store.resume(t.id)" title="继续" v-html="icons.play||'▶'"></button>
            <button class="btn btn-xs btn-icon hover-purple" @click="cloneTask(t)" title="克隆" v-html="icons.copy||'📋'"></button>
            <button class="btn btn-xs" @click.stop="confirmDelete(t)" :class="confirmingDelete===t.id?'':'btn-icon hover-red'" :style="confirmingDelete===t.id?{background:'#ff8a8a',color:'#fff',borderColor:'#ff8a8a'}:{}">{{confirmingDelete===t.id?'确认删除':''}}<span v-if="confirmingDelete!==t.id" v-html="icons.trash||'🗑'"></span></button>
          </div></td>
        </tr>
      </tbody>
    </table></div>
    <div v-if="store.list.length===0"><div class="empty-state"><div class="icon" v-html="icons.ai||'🐙'"></div><h3>暂无提取任务</h3><p>让八爪鱼帮你从文档和数据库中提取结构化数据</p><div class="quick-actions"><button class="btn btn-primary" @click="openCreateWizard('db_field')">🗄 从数据库提取</button><button class="btn" @click="openCreateWizard('file_upload')">📁 从文件提取</button></div></div></div>
    <div class="pagination" v-if="store.totalPages>1" style="margin-top:auto;">
      <span style="font-size:12px;color:var(--c-text-muted);margin-right:16px;">共 {{store.total}} 条</span>
      <button :disabled="store.page<=1" @click="store.page--;store.load();" style="border-radius:6px;">◀ 上一页</button>
      <span style="padding:4px 12px;border-radius:6px;font-weight:600;" :style="{background:store.page>0?'linear-gradient(135deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa)':'',color:store.page>0?'#fff':''}">第 {{store.page}} 页</span>
      <span style="color:var(--c-text-muted);">/ 共 {{store.totalPages}} 页</span>
      <button :disabled="store.page>=store.totalPages" @click="store.page++;store.load();" style="border-radius:6px;">下一页 ▶</button>
      <span style="margin-left:12px;font-size:11px;color:var(--c-text-muted);">跳至</span>
      <input v-model="jumpPage" @keyup.enter="goPage" style="width:40px;padding:2px 6px;border:1px solid var(--c-border);border-radius:4px;text-align:center;font-size:12px;" placeholder="N">
    </div></div>
  </div>
  <div v-if="store.creating" class="modal-overlay" @click.self="store.creating=false"><div class="modal-box" style="max-width:500px"><div class="modal-header"><h3>新建任务</h3><button class="btn btn-ghost btn-sm" @click="store.creating=false">✕</button></div><div class="modal-body">
    <div class="form-group"><label class="form-label">任务名称</label><input class="form-input" v-model="store.newTask.name"></div>
    <div class="form-group"><label class="form-label">数据源类型</label><select class="form-select" v-model="store.newTask.source.type"><option value="file_upload">📁 文件上传</option><option value="db_field">🗄 数据库字段</option></select></div>
    <div class="form-group"><label class="form-label">并发数</label><input v-model.number="store.newTask.exec_settings.concurrency" type="number" class="form-input" style="width:80px"></div>
    <div class="modal-actions"><button class="btn" @click="store.creating=false">取消</button><button class="btn btn-primary" @click="createTask">创建</button></div>
  </div></div></div>
</template>

<template v-else>
  <div class="main-header">
    <div style="display:flex;align-items:center;gap:12px;">
      <button class="btn btn-sm" @click="backToList" :style="{borderColor:'#3b82f6',background:'#eff6ff',color:'#2563eb'}">← 返回</button>
      <h2 style="margin:0;font-size:18px;">{{store.detail.name}}</h2>
      <span class="tag" :class="'tag-'+store.detail.status">{{store.stLabel(store.detail.status)}}</span>
      <span style="font-size:12px;color:var(--c-text-muted);">配置: {{cfgName(store.detail.config_id)}} · 模型: {{mdlName(store.detail.model_id)}}</span>
      <div style="position:relative;">
        <span @click.stop="cfgConflictOpen=!cfgConflictOpen" style="font-size:11px;color:var(--c-accent);cursor:pointer;padding:2px 8px;border:1px dashed var(--c-border);border-radius:4px;">落库: {{store.detail.exec_settings&&store.detail.exec_settings.conflict_strategy==='overwrite'?'覆盖':store.detail.exec_settings&&store.detail.exec_settings.conflict_strategy==='append'?'追加':'跳过'}}</span>
        <div v-if="cfgConflictOpen" style="position:fixed;inset:0;z-index:99;" @click="cfgConflictOpen=false"></div>
        <div v-if="cfgConflictOpen" @click.stop style="position:absolute;top:100%;left:0;margin-top:6px;background:var(--c-surface);border:1px solid var(--c-border);border-radius:10px;box-shadow:0 8px 32px rgba(0,0,0,.1);z-index:100;padding:4px;min-width:110px;">
          <div @click="setConflictStrategy('skip')" :style="{background:store.detail.exec_settings.conflict_strategy==='skip'?'#f3f4f6':'',fontWeight:store.detail.exec_settings.conflict_strategy==='skip'?600:400}" class="cfg-strategy-item" style="padding:5px 10px;cursor:pointer;border-radius:4px;">↩ 跳过已有</div>
          <div @click="setConflictStrategy('overwrite')" :style="{background:store.detail.exec_settings.conflict_strategy==='overwrite'?'#f3f4f6':'',fontWeight:store.detail.exec_settings.conflict_strategy==='overwrite'?600:400}" class="cfg-strategy-item" style="padding:5px 10px;cursor:pointer;border-radius:4px;">↻ 覆盖已有</div>
          <div @click="setConflictStrategy('append')" :style="{background:store.detail.exec_settings.conflict_strategy==='append'?'#f3f4f6':'',fontWeight:store.detail.exec_settings.conflict_strategy==='append'?600:400}" class="cfg-strategy-item" style="padding:5px 10px;cursor:pointer;border-radius:4px;">＋ 追加</div>
        </div>
      </div>
      <span v-if="store.detail.status==='running'" style="font-size:11px;color:#3b82f6">🟢 实时</span>
    </div>
    <div class="btn-group">
      <button v-if="store.detail.status==='running'" class="tool-btn tool-btn-primary" @click="store.pause(store.detail.id)">⏸ 暂停</button>
      <button v-if="store.detail.status==='paused'||store.detail.status==='partial'||store.detail.status==='failed'" class="tool-btn tool-btn-primary" @click="store.resume(store.detail.id)">▶ 继续</button>
      <button v-if="store.detail.status==='running'" class="tool-btn tool-btn-primary" @click="store.cancel(store.detail.id)">🗑 取消</button>
    </div>
  </div>
  <div class="main-body">
    <div v-if="store.detail.cursor&&store.detail.cursor.last_idx>0" class="banner banner-warn" style="margin-bottom:8px;">💾 断点续传: 上次处理到第 {{store.detail.cursor.last_idx+1}}/{{store.detail.total_count}} 条 <button class="btn btn-sm btn-primary" @click="store.resume(store.detail.id);backToList()" style="margin-left:auto;">▶ 从断点继续</button></div>
    <div class="stat-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:10px;">
      <div class="stat-card" @click="detailTab='results';resFilter=''" style="border-left:4px solid #94a3b8;cursor:pointer"><div class="stat-val">{{store.detail.total_count||0}}</div><div class="stat-lbl">总数</div></div>
      <div class="stat-card" @click="detailTab='results';resFilter='success'" style="background:linear-gradient(135deg,#f5fdf9,#e6f9f0,#d1f5e3);border-left:4px solid #6ee7b7;cursor:pointer"><div class="stat-val" style="color:#10b981">{{store.detail.success_count||0}}</div><div class="stat-lbl">成功</div></div>
      <div class="stat-card" @click="detailTab='results';resFilter='failed'" style="background:linear-gradient(135deg,#fefafa,#fef0f0,#fdd5d5);border-left:4px solid #fca5a5;cursor:pointer" :class="{'failed-pulse':store.detail.failed_count>0}"><div class="stat-val" style="color:#dc2626">{{store.detail.failed_count||0}}</div><div class="stat-lbl">失败</div></div>
      <div class="stat-card" style="border-left:4px solid #fcd34d"><div style="display:grid;grid-template-columns:1fr 1fr"><div style="text-align:center"><div style="font-size:14px;font-weight:700">{{store.fmtMs(store.detail.avg_duration_ms)}}</div><div style="font-size:10px;color:var(--c-text-muted)">单条</div></div><div style="text-align:center"><div style="font-size:14px;font-weight:700">{{store.fmtMs(store.detail.total_duration_ms)}}</div><div style="font-size:10px;color:var(--c-text-muted)">总耗时</div></div></div></div>
    </div>
    <div class="card" style="margin-bottom:8px"><div class="card-body" style="padding:12px 16px;">
      <div style="font-weight:600;font-size:13px;margin-bottom:8px;">📊 执行进度</div>
      <div class="stage-item"><span style="font-size:14px;width:20px;">📂</span><span style="width:70px;font-size:12px;">读取数据</span><div class="bar-wrap"><div class="bar-fill" style="background:#10b981;width:100%;"></div></div><span style="width:55px;text-align:right;font-size:11px;color:var(--c-text-muted);">{{store.detail.total_count}}/{{store.detail.total_count}}</span></div>
      <div class="stage-item"><span style="font-size:14px;width:20px;">🤖</span><span style="width:70px;font-size:12px;">模型调用</span><div class="bar-wrap"><div class="bar-fill" style="background:linear-gradient(90deg,#3b82f6,#6366f1);" :style="{width:stagePct('call')+'%'}"></div></div><span style="width:55px;text-align:right;font-size:11px;color:var(--c-text-muted);">{{store.detail.success_count+store.detail.failed_count}}/{{store.detail.total_count}}</span></div>
      <div class="stage-item"><span style="font-size:14px;width:20px;">🔍</span><span style="width:70px;font-size:12px;">解析提取</span><div class="bar-wrap"><div class="bar-fill" style="background:linear-gradient(90deg,#8b5cf6,#a78bfa);" :style="{width:stagePct('parse')+'%'}"></div></div><span style="width:55px;text-align:right;font-size:11px;color:var(--c-text-muted);">{{store.detail.success_count}}/{{(store.detail.success_count+store.detail.failed_count)||1}}</span></div>
      <div class="stage-item"><span style="font-size:14px;width:20px;">💾</span><span style="width:70px;font-size:12px;">数据落库</span><div class="bar-wrap"><div class="bar-fill" :style="{width:stagePct('save')+'%',background:'#d1d5db'}"></div></div><span style="width:55px;text-align:right;font-size:11px;color:var(--c-text-muted);">{{stagePct('save')>=100?'✅':'—'}}</span></div>
    </div></div>
    <div class="card fill" style="overflow:hidden;flex:1">
      <div style="display:flex;border-bottom:1px solid var(--c-border)">
        <div v-for="dt in ['results','failures','perf','logs']" :key="dt" @click="detailTab=dt;if(dt==='perf')renderPerf()" style="padding:10px 18px;cursor:pointer;font-size:13px;font-weight:500;" :style="{color:detailTab===dt?'var(--c-accent)':'var(--c-text-secondary)',borderBottom:detailTab===dt?'2px solid var(--c-accent)':'2px solid transparent'}"><span v-html="tabIcon(dt)" style="width:14px;height:14px;flex-shrink:0"></span>{{tabLabel(dt)}}<span v-if="dt==='failures'&&(store.detail.failure_items||[]).length>0" style="color:var(--c-danger);font-size:14px;">({{store.detail.failure_items.length}})</span></div>
      </div>
      <div style="flex:1;min-height:0;overflow-y:auto;padding:16px 20px;">
        <div v-if="detailTab==='results'">
          <div class="btn-group" style="margin-bottom:10px">
            <button class="btn btn-xs" :style="{background:resFilter===''?'var(--c-accent-light)':''}" @click="resFilter=''">全部</button>
            <button class="btn btn-xs" :style="{background:resFilter==='success'?'var(--c-accent-light)':''}" @click="resFilter='success'"><span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:#10b981;margin-right:4px;vertical-align:middle;"></span>成功</button>
            <button class="btn btn-xs" :style="{background:resFilter==='failed'?'var(--c-accent-light)':''}" @click="resFilter='failed'"><span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:#ef4444;margin-right:4px;vertical-align:middle;"></span>失败</button>
            <button class="btn btn-xs" :style="{background:resFilter==='pending_review'?'var(--c-accent-light)':''}" @click="resFilter='pending_review'"><span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:#f59e0b;margin-right:4px;vertical-align:middle;"></span>待确认</button>
            <span style="flex:1;"></span>
            <button class="tool-btn" @click="toggleAllResults">{{resSelectedIds.length===store.results.length?'取消全选':'全选'}}</button>
            <div style="position:relative;display:inline-block;">
              <button class="tool-btn tool-btn-primary" @click.stop="resExportOpen=!resExportOpen">📤 导出</button>
              <div v-if="resExportOpen" style="position:fixed;inset:0;z-index:99;" @click="resExportOpen=false"></div>
              <div v-if="resExportOpen" @click.stop style="position:absolute;top:100%;right:0;margin-top:6px;background:var(--c-surface);border:1px solid var(--c-border);border-radius:10px;box-shadow:0 12px 40px rgba(0,0,0,.12);z-index:100;min-width:130px;padding:6px;">
                <div @click="exportResults('json')" class="export-item" style="padding:5px 10px;cursor:pointer;border-radius:4px;">JSON</div>
                <div @click="exportResults('csv')" class="export-item" style="padding:5px 10px;cursor:pointer;border-radius:4px;">CSV</div>
                <div @click="exportResults('xlsx')" class="export-item" style="padding:5px 10px;cursor:pointer;border-radius:4px;">Excel</div>
                <div @click="exportResults('jsonl')" class="export-item" style="padding:5px 10px;cursor:pointer;border-radius:4px;">JSONLines</div>
              </div>
            </div>
            <button class="tool-btn tool-btn-primary" v-if="resSelectedIds.length>0" @click="batchSaveToDb">💾 落库({{resSelectedIds.length}})</button>
          </div>
          <div class="table-wrap" v-if="filteredResults.length"><table>
            <thead><tr><th style="width:28px;"><input type="checkbox" @change="toggleAllResults" :checked="allResultsSelected"></th><th style="width:40px;">序号</th><th>数据源</th><th style="min-width:180px;">提取结果</th><th>耗时</th><th>操作</th></tr></thead>
            <tbody><tr v-for="r in filteredResults" :key="r.id" :style="{background:r.status==='failed'?'var(--c-danger-light)':'',height:'36px'}"><td><input type="checkbox" :value="r.id" v-model="resSelectedIds"></td><td style="font-size:11px">{{(r.index||0)+1}}</td><td style="font-size:11px;max-width:140px;overflow:hidden;text-overflow:ellipsis">{{r.source_ref}}</td><td style="font-size:11px;max-width:300px;overflow:hidden;text-overflow:ellipsis"><span v-if="r.status==='success'"><span v-for="(v,k,i) in r.extracted" :key="k">{{k}}:{{v}}<span v-if="i<Object.keys(r.extracted).length-1">, </span></span></span><span v-else style="color:var(--c-danger)">{{r.error}}</span></td><td style="font-size:11px">{{store.fmtMs(r.duration_ms)}}</td><td><button class="btn btn-xs btn-icon hover-blue" @click="previewResult(r)" title="预览">📋</button><button v-if="!r.saved_to_db&&r.status==='success'" class="btn btn-xs btn-icon hover-green" @click="saveOneToDb(r)" title="落库">💾</button></td></tr></tbody>
          </table></div>
          <div v-else class="empty-state">暂无结果</div>
        </div>
        <div v-if="detailTab==='failures'">
          <div v-if="pagedFailures.length"><div v-for="(f,i) in pagedFailures" :key="i" style="display:flex;gap:8px;align-items:center;height:36px;padding:0 10px;margin-bottom:2px;background:#fef2f2;border-radius:4px;font-size:12px"><span class="tag tag-failed">failed</span><span class="text-muted" style="min-width:120px">{{f.source_ref}}</span><span style="color:#dc2626;flex:1;overflow:hidden;text-overflow:ellipsis">{{f.error}}</span></div></div>
          <div v-else class="empty-state">暂无失败记录</div>
        </div>
        <div v-if="detailTab==='perf'"><div id="chart-duration" style="height:200px"></div><div id="chart-failure" style="height:200px;margin-top:10px"></div></div>
        <div v-if="detailTab==='logs'" @vue-mounted="scrollLogToBottom">
          <pre v-if="store.detail.logs?.length" class="log-console" style="background:var(--c-bg);padding:10px;border-radius:6px;font-size:11px;max-height:400px;overflow-y:auto;white-space:pre-wrap;">{{store.detail.logs.map(l=>l.time+' ['+l.level+'] '+l.msg).join('\n')}}</pre>
          <div v-else class="empty-state">暂无日志</div>
        </div>
      </div>
    </div>
  </div>
</template>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useTaskStore } from '../stores/tasks.js'
import { useAppStore } from '../stores/app.js'
const store=useTaskStore();const app=useAppStore();const icons=window.Icons||{}
const confirmingDelete=ref(null);const confirmingBatch=ref(false);const jumpPage=ref('');const newTaskId=ref('')
const configs=ref([]);const models=ref([]);const detailTab=ref('results');const resFilter=ref('')
const highlightCard=ref('');const resSelectedIds=ref([]);const resExportOpen=ref(false);const cfgConflictOpen=ref(false);const resPage=ref(1)
const failPage=ref(1);const editingName=ref('')
const uploadFiles=ref([]);const schemaTables=ref([]);const schemaFields=ref([])
const allSelected=computed(()=>store.paged.length>0&&store.paged.every(t=>store.selectedIds.includes(t.id)))
const allResultsSelected=computed(()=>store.results.length>0&&resSelectedIds.value.length===store.results.length)
const pagedFailures=computed(()=>{const f=store.detail?.failure_items||[];const s=(failPage.value-1)*10;return f.slice(s,s+10)})
const filteredResults=computed(()=>{let l=store.results;if(resFilter.value)l=l.filter(r=>r.status===resFilter.value);return l})
onMounted(async()=>{store.load();store.loadStats()
  try{configs.value=await(await app.api('/api/v1/extraction/configs')).json()}catch(e){}
  try{models.value=await(await app.api('/api/v1/extraction/models')).json()}catch(e){}
  setInterval(()=>{if(app.activeTab==='tasks'){const hr=store.list.some(t=>t.status==='running');if(hr||!store.list.length){store.load();store.loadStats()}}},1000)})
function toggleFilter(s){store.filter.status=store.filter.status===s?'':s;store.page=1;store.load()}
function onSearch(){clearTimeout(window._st);window._st=setTimeout(()=>{store.page=1;store.load()},300)}
function toggleAll(){if(allSelected.value)store.selectedIds=store.selectedIds.filter(id=>!store.paged.some(t=>t.id===id));else store.paged.forEach(t=>{if(!store.selectedIds.includes(t.id))store.selectedIds.push(t.id)})}
function goPage(){const n=Math.min(store.totalPages,Math.max(1,parseInt(jumpPage.value)||1));store.page=n;jumpPage.value='';store.load()}
function cfgName(id){const c=configs.value.find(x=>x.id===id);return c?c.name:id?.slice(0,8)||'—'}
function mdlName(id){const m=models.value.find(x=>x.id===id);return m?m.name:id?.slice(0,8)||'—'}
function openDetail(id){store.loadDetail(id);calcPerf()}
function backToList(){store.detail=null;resFilter.value='';store.load()}
function confirmDelete(t){if(confirmingDelete.value===t.id){store.remove(t.id);confirmingDelete.value=null}else confirmingDelete.value=t.id}
async function batchDelete(){if(!confirmingBatch.value){confirmingBatch.value=true;setTimeout(()=>confirmingBatch.value=false,3000);return};for(const id of store.selectedIds){try{await app.api('/api/v1/extraction/tasks/'+id,{method:'DELETE'})}catch(e){}};store.selectedIds=[];confirmingBatch.value=false;store.load()}
function cloneTask(t){store.newTask.name=(t.name||'')+' (副本)';store.newTask.config_id=t.config_id;store.newTask.model_id=t.model_id;store.newTask.source=JSON.parse(JSON.stringify(t.source||{}));store.wizardStep=1;store.creating=true}
function goConfigs(cid){store.filter.config_id=cid;store.page=1;store.load()}
function openCreateWizard(type){store.creating=true;store.wizardStep=0;store.newTask.source.type=type}
function stagePct(st){const t=store.detail;if(!t||!t.total_count)return 0;const done=t.success_count+t.failed_count;if(st==='read')return 100;if(st==='call')return t.total_count>0?Math.round(done/t.total_count*100):0;if(st==='parse')return done>0?Math.round(t.success_count/done*100):0;if(st==='save')return t.status==='completed'||t.status==='partial'?100:0;return 0}
function avgConf(r){const c=r.confidence||{};const v=Object.values(c).filter(x=>typeof x==="number");return v.length?v.reduce((a,b)=>a+b,0)/v.length:0}
function saveName(){if(editingName.value.trim()){app.api("/api/v1/extraction/tasks/"+store.detail.id,{method:"PUT",body:{name:editingName.value.trim()}});store.detail.name=editingName.value.trim()}editingName.value=""}
async function setConflictStrategy(s){store.detail.exec_settings.conflict_strategy=s;await app.api("/api/v1/extraction/tasks/"+store.detail.id,{method:"PUT",body:{exec_settings:store.detail.exec_settings}});cfgConflictOpen.value=false}
function toggleAllResults(){if(resSelectedIds.value.length===store.results.length)resSelectedIds.value=[];else resSelectedIds.value=store.results.map(r=>r.id)}
async function batchSaveToDb(){await app.api("/api/v1/extraction/tasks/"+store.detail.id+"/save",{method:"POST",body:{result_ids:resSelectedIds.value}});resSelectedIds.value=[];backToList()}
async function exportResults(fmt){const r=await app.api("/api/v1/extraction/tasks/"+store.detail.id+"/export",{method:"POST",body:{format:fmt}});if(fmt==="json"){const d=await r.json();const b=new Blob([JSON.stringify(d.results,null,2)],{type:"application/json"});const a=document.createElement("a");a.href=URL.createObjectURL(b);a.download=store.detail.id+".json";a.click()}else{const b=await r.blob();const a=document.createElement("a");a.href=URL.createObjectURL(b);a.download=store.detail.id+"."+fmt;a.click()}resExportOpen.value=false}
function renderPerf(){setTimeout(()=>{const rs=store.results;if(!rs.length)return;const durBins=[0,0,0,0,0];rs.forEach(r=>{const d=r.duration_ms||0;if(d<500)durBins[0]++;else if(d<1000)durBins[1]++;else if(d<30000)durBins[2]++;else if(d<60000)durBins[3]++;else durBins[4]++});const fails={};rs.filter(r=>r.status==='failed').forEach(r=>{const k=r.error||'未知';fails[k]=(fails[k]||0)+1});const el=document.getElementById('chart-duration');if(el&&window.echarts){const c=window.echarts.init(el);c.setOption({tooltip:{trigger:'axis'},xAxis:{data:['0-500ms','0.5-1s','1-30s','30s-1m','>1m'],axisLabel:{fontSize:10}},yAxis:{axisLabel:{fontSize:10}},series:[{type:'bar',data:durBins,itemStyle:{color:'#6366f1'}}],grid:{top:10,left:40,right:10,bottom:30}});const el2=document.getElementById('chart-failure');if(el2){const c2=window.echarts.init(el2);c2.setOption({tooltip:{trigger:'item'},series:[{type:'pie',radius:['40%','70%'],data:Object.entries(fails).map(e=>({name:e[0].slice(0,20),value:e[1]})),label:{fontSize:10}}],grid:{top:10}})}}},300)}
function calcPerf(){const t=store.detail;if(!t||!t.total_count)return;const done=t.success_count+t.failed_count;if(t.total_duration_ms&&done>0){speedPerMin.value=Math.round(done/(t.total_duration_ms/1000/60))+"/min";const remain=t.total_count-done;if(speedPerMin.value!="-"&&remain>0){const min=Math.round(remain/(done/(t.total_duration_ms/1000/60)));etaText.value=min>60?Math.round(min/60)+"h"+min%60+"m":min+"m"}}else{speedPerMin.value="-";etaText.value="-"}}
function goResPage(p){resPage.value=p}
function tabIcon(dt){const m={results:"📋",failures:"❌",perf:"📊",logs:"📝"};return m[dt]||""}
function tabLabel(dt){const m={results:"结果",failures:"失败",perf:"性能",logs:"日志"};return m[dt]||dt}
function scrollLogToBottom(){setTimeout(()=>{const el=document.querySelector(".log-console");if(el)el.scrollTop=el.scrollHeight},100)}
async function saveOneToDb(r){await app.api('/api/v1/extraction/tasks/'+store.detail.id+'/results/'+r.id,{method:'POST',body:{saved_to_db:true}});r.saved_to_db=true}
function previewResult(r){app.t('预览: '+(r.source_ref||r.id),'success')}
function showRawOutput(f){app.t((f.raw_response||'').slice(0,200),'warning')}
async function createTask(){const r=await app.api('/api/v1/extraction/tasks',{method:'POST',body:{...store.newTask}});const j=await r.json();newTaskId.value=j.id||'';store.creating=false;store.load();store.loadStats();setTimeout(()=>newTaskId.value='',3000)}
</script>
