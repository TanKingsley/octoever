<template>
<template v-if="!store.detail">
  <div class="main-header">
    <div><h2>任务中心</h2><p>管理提取任务，查看执行进度与结果</p></div>
    <div style="display:flex;align-items:center;gap:6px;">
    <button class="tool-btn tool-btn-primary" @click="app.activeTab='sys';app.sysTab='schedule'" title="跳转调度策略配置" style="box-shadow:0 4px 14px rgba(79,110,247,.25);transition:all .2s;" onmouseenter="this.style.transform='translateY(-1px)';this.style.boxShadow='0 6px 20px rgba(79,110,247,.35)'" onmouseleave="this.style.transform='';this.style.boxShadow='0 4px 14px rgba(79,110,247,.25)'"><span v-html="app.icons.settings" style="width:13px;height:13px;display:inline-flex;"></span>调度</button>
    <button class="btn btn-primary" @click="openCreateWizard('file_upload')" style="box-shadow:0 4px 14px rgba(79,110,247,.25);transition:all .2s;" onmouseenter="this.style.transform='translateY(-1px)';this.style.boxShadow='0 6px 20px rgba(79,110,247,.35)'" onmouseleave="this.style.transform='';this.style.boxShadow='0 4px 14px rgba(79,110,247,.25)'">+ 新建任务</button>
    </div>
  </div>
  <div class="main-body">
    <div class="stat-grid">
      <div class="stat-card" style="background:linear-gradient(180deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa,#3b82f6) left/4px 100% no-repeat,linear-gradient(90deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa,#3b82f6) bottom/100% 2px no-repeat,var(--c-surface-alt);box-shadow:0 0 0 1px rgba(0,0,0,.04),0 4px 16px -4px rgba(0,0,0,.06);border-radius:12px;grid-column:span 2;" @click="store.filter.status='';store.load()">
        <div style="display:flex;align-items:center;gap:18px;"><div style="position:relative;width:64px;height:64px;">
          <svg viewBox="0 0 40 40" style="width:64px;height:64px;transform:rotate(-90deg);filter:drop-shadow(0 2px 3px rgba(0,0,0,.12));">
            <circle cx="20" cy="20" r="15" fill="none" stroke="#e5e7eb" stroke-width="5"/>
            <circle cx="20" cy="20" r="15" fill="none" stroke="url(#g1)" stroke-width="5" :stroke-dasharray="(store.stats.total>0?Math.round(store.stats.success/store.stats.total*94.2):0)+' 94.2'"/><circle cx="20" cy="20" r="15" fill="none" stroke="url(#g2)" stroke-width="5" :stroke-dasharray="(store.stats.total>0?Math.round(store.stats.failed/store.stats.total*94.2):0)+' 94.2'" :stroke-dashoffset="-(store.stats.total>0?Math.round(store.stats.success/store.stats.total*94.2):0)"/><circle cx="20" cy="20" r="15" fill="none" stroke="url(#g3)" stroke-width="5" :stroke-dasharray="(store.stats.total>0?Math.round(store.stats.running/store.stats.total*94.2):0)+' 94.2'" :stroke-dashoffset="-(store.stats.total>0?Math.round((store.stats.success+store.stats.failed)/store.stats.total*94.2):0)"/><circle cx="20" cy="20" r="15" fill="none" stroke="url(#g4)" stroke-width="5" :stroke-dasharray="(store.stats.total>0?Math.round((store.stats.total-store.stats.success-store.stats.failed-store.stats.running-store.stats.scheduled)/store.stats.total*94.2):0)+' 94.2'" :stroke-dashoffset="-(store.stats.total>0?Math.round((store.stats.success+store.stats.failed+store.stats.running)/store.stats.total*94.2):0)"/><circle cx="20" cy="20" r="15" fill="none" stroke="url(#g5)" stroke-width="5" :stroke-dasharray="(store.stats.total>0?Math.round(store.stats.scheduled/store.stats.total*94.2):0)+' 94.2'" :stroke-dashoffset="-(store.stats.total>0?Math.round((store.stats.total-store.stats.scheduled)/store.stats.total*94.2):0)"/>
            <defs><linearGradient id="g1"><stop offset="0%" stop-color="#4ade80"/><stop offset="100%" stop-color="#10b981"/></linearGradient><linearGradient id="g2"><stop offset="0%" stop-color="#f87171"/><stop offset="100%" stop-color="#ef4444"/></linearGradient><linearGradient id="g3"><stop offset="0%" stop-color="#60a5fa"/><stop offset="100%" stop-color="#3b82f6"/></linearGradient><linearGradient id="g4"><stop offset="0%" stop-color="#fbbf24"/><stop offset="100%" stop-color="#f59e0b"/></linearGradient><linearGradient id="g5"><stop offset="0%" stop-color="#a78bfa"/><stop offset="100%" stop-color="#8b5cf6"/></linearGradient></defs>
          </svg>
          <div style="position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);text-align:center"><span style="font-size:24px;font-weight:700;color:var(--c-text);">{{store.stats.total||0}}</span></div>
        </div>
        <div style="flex:1;"><div style="font-size:24px;font-weight:700;color:var(--c-text-secondary);">总任务</div><div class="stat-trend" :class="store.stats.today>0?'up':'neutral'" style="font-size:14px;margin-top:2px;">{{store.stats.today>0?'+'+store.stats.today+' 今日':'—'}}</div><div style="display:flex;gap:14px;margin-top:6px;font-size:14px;"><span style="color:var(--c-fg-green);font-weight:600;">● {{store.stats.success||0}} 完成</span><span style="color:#e5e7eb;">|</span><span style="color:#ef4444;font-weight:600;">● {{store.stats.failed||0}} 失败</span><span style="color:#e5e7eb;">|</span><span style="color:#06b6d4;font-weight:600;">● {{store.stats.running||0}} 运行中</span></div></div></div>
      </div>
      <div class="stat-card" @click="toggleFilter('completed')" style="background:var(--c-card-green-deep);box-shadow:0 8px 24px -4px rgba(16,185,129,.25);border-left:4px solid #6ee7b7;" :class="{'card-active completed-card':store.filter.status==='completed','card-glow completed-glow':highlightCard==='completed'}"><div class="stat-icon" v-html="app.icons.check"></div><div class="stat-val" style="color:var(--c-fg-green);">{{store.stats.success||0}}</div><div class="stat-lbl">已完成</div><div style="display:flex;align-items:center;gap:8px;margin-top:4px;"><div class="progress" style="height:6px;flex:1;border-radius:3px;background:#e5e7eb;"><div class="progress-bar success" style="border-radius:3px;" :style="{width:(store.stats.total>0?Math.round(store.stats.success/store.stats.total*100):0)+'%'}"></div></div><span style="font-size:10px;color:var(--c-text-muted);">{{store.stats.total>0?Math.round(store.stats.success/store.stats.total*100):0}}%</span></div></div>
      <div class="stat-card" @click="toggleFilter('failed')" style="background:var(--c-card-red-deep);box-shadow:0 8px 24px -4px rgba(239,68,68,.2);border-left:4px solid #fca5a5;" :class="{'card-active failed-card':store.filter.status==='failed','failed-pulse':store.stats.failed>0,'card-glow failed-glow':highlightCard==='failed'}"><div class="stat-icon" v-html="app.icons.alert"></div><div class="stat-val" style="color:var(--c-fg-red);">{{store.stats.failed||0}}</div><div class="stat-lbl">处理失败</div><div class="stat-trend" :class="store.stats.failed>0?'down':'neutral'">{{store.stats.failed>0?store.stats.failed+' 项失败':'—'}}</div></div>
      <div class="stat-card" @click="app.activeTab='schedules'" style="background:var(--c-card-cyan);border-left:4px solid #67e8f9;cursor:pointer;"><div class="stat-icon" v-html="app.icons.clock"></div><div class="stat-val" style="color:#0891b2;">{{store.stats.scheduled||0}}</div><div class="stat-lbl">定时任务</div></div>
      <div class="stat-card" style="background:var(--c-card-amber);border-left:4px solid #fcd34d;"><div class="stat-icon" v-html="app.icons.cube"></div><div class="stat-val" style="color:var(--c-fg-amber);">{{store.stats.total_processed||0}}</div><div style="display:flex;align-items:center;gap:8px;margin-bottom:2px;"><div class="stat-lbl" style="margin-bottom:0;">累计处理</div><div style="font-size:10px;color:var(--c-fg-amber);">{{store.stats.today_processed>0?'今日 +'+store.stats.today_processed:'—'}}</div></div><div class="stat-lbl" style="margin-bottom:0;text-align:left;">并发上限 {{store.stats.max_concurrent||3}}</div></div>
    </div>
    <div class="card" style="margin-bottom:8px;" v-if="store.hasData"><div class="card-toolbar">
      <select class="form-select" v-model="store.filter.status" @change="store.page=1;store.load()" style="width:120px;"><option value="">全部状态</option><option value="pending">待执行</option><option value="running">处理中</option><option value="paused">已暂停</option><option value="partial">部分完成</option><option value="completed">完成</option><option value="failed">失败</option><option value="cancelled">已取消</option></select>
      <select class="form-select" v-model="store.filter.type" @change="store.page=1;store.load()" style="width:110px;"><option value="">全部类型</option><option value="once">一次性</option><option value="daily">每天</option><option value="hourly">每小时</option><option value="weekly">每周</option><option value="cron">Cron</option></select>
      <select class="form-select" v-model="store.filter.source" @change="store.page=1;store.load()" style="width:120px;"><option value="">全部数据源</option><option value="db_field">数据库字段</option><option value="file_upload">文件上传</option><option value="server_dir">服务器目录</option><option value="crawl">公网爬取</option></select>
      <div style="position:relative;flex:1;max-width:240px;"><input class="form-input" v-model="store.filter.search" @input="onSearch" placeholder="搜索任务名称..." style="padding-left:30px;"><span v-html="app.icons.search" style="position:absolute;left:10px;top:50%;transform:translateY(-50%);color:var(--c-text-muted);"></span></div>
      <div v-if="store.filter.config_id" style="display:flex;align-items:center;gap:4px;padding:4px 10px;background:var(--c-accent-light);border-radius:20px;font-size:11px;color:var(--c-accent);">📋 {{cfgName(store.filter.config_id)}}<span @click="store.filter.config_id='';store.page=1;store.load()" style="cursor:pointer;font-weight:700">&times;</span></div>
      <div style="flex:1;"></div>
      <button class="btn btn-sm" :class="armed==='batch'?'arm-on':'hover-red'" v-if="store.selectedIds.length" @click="batchDelete"><template v-if="armed==='batch'">确认删除 {{store.selectedIds.length}}</template><template v-else><span v-html="app.icons.trash" style="width:13px;height:13px;display:inline-flex;align-items:center;flex-shrink:0;margin-right:5px;"></span>删除({{store.selectedIds.length}})</template></button>
      <button class="btn btn-sm" v-if="store.selectedIds.length" @click="batchExport"><span v-html="app.icons.export" style="width:13px;height:13px;display:inline-flex;align-items:center;flex-shrink:0;margin-right:5px;"></span>导出({{store.selectedIds.length}})</button>
    </div></div>
    <div class="card fill" style="box-shadow:0 2px 8px rgba(0,0,0,.06);border-radius:12px;overflow:hidden;" v-if="store.hasData" :ref="(el)=>{if(el)setupRowObserver(el)}"><div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table>
      <thead><tr style="text-align:center"><th style="width:32px;"><input type="checkbox" @change="toggleAll" :checked="allSelected"></th><th style="width:300px;">任务名称</th><th>数据源</th><th>配置</th><th>模型</th><th style="width:100px;">状态</th><th style="width:50px;">并发</th><th style="width:50px;">优先级</th><th style="width:165px;">进度</th><th>平均耗时</th><th style="width:60px;">调度</th><th style="width:50px;">落库</th><th style="width:80px;">落库策略</th><th>创建时间</th><th style="width:130px;">操作</th></tr></thead>
      <tbody>
        <tr v-for="(t,i) in store.paged" :key="t.id" :style="(i===0?'border-left:2px solid var(--c-accent);':'')+'height:'+rowHeight+'px;'" :class="{'row-flash':t.id===newTaskId}">
          <td><input type="checkbox" :value="t.id" v-model="store.selectedIds"></td>
          <td><a href="javascript:void(0)" @click="openDetail(t.id)" style="font-weight:600;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;word-break:break-all;" :title="t.name">{{t.name}}</a></td>
          <td style="font-size:12px;color:var(--c-text-secondary);max-width:150px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="store.sLabel(t.source)">{{store.sLabel(t.source)}}</td>
          <td style="font-size:12px;"><a href="javascript:void(0)" @click="goConfigs(t.config_id)" style="color:var(--c-accent);">{{cfgName(t.config_id)}}</a></td>
          <td style="font-size:12px;"><a href="javascript:void(0)" @click="app.activeTab='models'" style="color:var(--c-accent);">{{mdlName(t.model_id)}}</a></td>
          <td><span class="tag" :class="'tag-'+t.status" :title="failTip(t)" @mouseenter="highlightCard=t.status" @mouseleave="highlightCard=''">{{store.stLabel(t.status, t)}}</span></td>
          <td style="text-align:center;font-size:11px;" :style="{color:(t.actual_concurrency||0)>0&&t.actual_concurrency<(t.exec_settings&&t.exec_settings.concurrency||5)?'#f59e0b':'var(--c-text-secondary)'}">{{(t.actual_concurrency||0)>0?t.actual_concurrency:(t.exec_settings&&t.exec_settings.concurrency||5)}}</td>
          <td style="text-align:center;font-size:11px;font-weight:500;" :style="{color:(t.exec_settings&&t.exec_settings.priority||5)>=7?'#ef4444':(t.exec_settings&&t.exec_settings.priority||5)<=3?'#6b7280':''}">{{t.exec_settings&&t.exec_settings.priority||5}}</td>
          <td style="width:165px;"><div class="progress" style="width:100%;"><div class="progress-bar" :class="t.status==='completed'?'success':t.status==='failed'?'danger':t.status==='partial'?'warning':t.status==='running'?'running':'pending'" :style="{width:(t.status==='completed'||t.status==='failed'?100:t.status==='pending'?100:(t.total_count>0?Math.round(t.success_count/t.total_count*100):0))+'%'}"></div></div><div style="font-size:11px;color:var(--c-text-secondary);margin-top:4px;font-family:var(--font-mono);font-size:11px;">{{t.status==='pending'&&t.total_count>0?'0/'+t.total_count+' · '+store.pendingText(t):t.total_count===0?(t.status==='completed'?'已完成':t.status==='failed'?'已失败':t.status==='pending'?store.pendingText(t):t.status==='partial'?'部分完成':t.status==='running'?'处理中':t.status==='cancelled'?'已取消':'待处理'):t.success_count+'/'+t.total_count+' · '+Math.round(t.success_count/t.total_count*100)+'%'}}</div></td>
          <td style="font-size:11px;color:var(--c-text-secondary);">{{store.fmtMs(t.avg_duration_ms)}}</td>
          <td style="font-size:14px;">{{store.schLabel(t)}}</td>
          <td style="text-align:center;"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;" :style="{background:(t.saved_count||0)>0?'#10b981':'#d1d5db'}"></span></td>
          <td style="font-size:11px;color:var(--c-text-secondary);">{{t.exec_settings&&t.exec_settings.conflict_strategy==='overwrite'?'覆盖':t.exec_settings&&t.exec_settings.conflict_strategy==='append'?'追加':'跳过'}}</td>
          <td style="font-size:11px;color:var(--c-text-secondary);" v-html="store.fmtDate(t.created_at)"></td>
          <td><div class="btn-group">
            <button class="btn btn-xs btn-icon" :class="t.status==='completed'?'hover-green':t.status==='failed'?'hover-red':t.status==='partial'?'hover-orange':t.status==='running'?'hover-blue':'hover-purple'" @click="openDetail(t.id)" title="详情" v-html="app.icons.edit||'📋'"></button>
            <button v-if="t.status==='running'" class="btn btn-xs btn-icon hover-blue" @click="store.pause(t.id)" title="暂停" v-html="app.icons.pause||'⏸'"></button>
            <button v-if="t.status==='paused'" class="btn btn-xs btn-icon" @click="store.resume(t.id)" title="继续" :class="t.status==='completed'?'hover-green':t.status==='failed'?'hover-red':t.status==='partial'?'hover-orange':t.status==='running'?'hover-blue':'hover-purple'" v-html="app.icons.play"></button>
            <button class="btn btn-xs btn-icon" :class="t.status==='completed'?'hover-green':t.status==='failed'?'hover-red':t.status==='partial'?'hover-orange':t.status==='running'?'hover-blue':'hover-purple'" @click="cloneTask(t)" title="克隆" v-html="app.icons.copy||'📋'"></button>
            <button class="btn btn-xs btn-icon" @click.stop="confirmDelete(t)" :class="armed==='row'+t.id?'arm-on':'hover-red'" :title="armed==='row'+t.id?'再点一次确认删除':'删除'"><span v-if="armed==='row'+t.id" class="arm-txt">确认删除</span><span v-else v-html="app.icons.trash||'🗑'"></span></button>
          </div></td>
        </tr>
      </tbody>
    </table></div>
    <div class="pagination" v-if="store.totalPages>1" style="margin-top:auto;">
      <span style="font-size:12px;color:var(--c-text-muted);margin-right:16px;">共 {{store.total}} 条</span>
      <button :disabled="store.page<=1" @click="store.page--;store.load();" style="border-radius:6px;">◀ 上一页</button>
      <span style="padding:4px 12px;border-radius:6px;font-weight:600;" :style="{background:store.page>0?'linear-gradient(135deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa)':'',color:store.page>0?'#fff':''}">第 {{store.page}} 页</span>
      <span style="color:var(--c-text-muted);">/ 共 {{store.totalPages}} 页</span>
      <button :disabled="store.page>=store.totalPages" @click="store.page++;store.load();" style="border-radius:6px;">下一页 ▶</button>
      <span style="margin-left:12px;font-size:11px;color:var(--c-text-muted);">跳至</span>
      <input v-model="jumpPage" @keyup.enter="goPage" style="width:40px;padding:2px 6px;border:1px solid var(--c-border);border-radius:4px;text-align:center;font-size:12px;" placeholder=""><span style="font-size:11px;color:var(--c-text-muted);margin-left:2px;">页</span>
    </div></div>
    <div v-if="!store.hasData" style="flex:1;display:flex;align-items:center;justify-content:center;"><TaskOctopus @select="onTaskOctopusSelect" /></div>
  </div>
  <!-- ═══ 新建任务向导 ═══ -->
  <div v-if="showCreateTask" class="modal-overlay" @click.self="showCreateTask=false"><div class="modal-box">
    <div class="modal-header"><h3>新建提取任务</h3><button class="btn btn-ghost btn-sm" @click="showCreateTask=false"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div>
    <div class="modal-body">
      <div class="wizard"><div class="wizard-step" :class="{active:wizardStep===0,done:wizardStep>0}" @click="goWizardStep(0)">① 选择数据源</div><div class="wizard-step" :class="{active:wizardStep===1,done:wizardStep>1}" @click="goWizardStep(1)">② 提取配置</div><div class="wizard-step" :class="{active:wizardStep===2,done:wizardStep>2}" @click="goWizardStep(2)">③ 模型配置</div><div class="wizard-step" :class="{active:wizardStep===3}" @click="goWizardStep(3)">④ 执行设置</div></div>
      <!-- Step 0: 数据源 -->
      <div v-if="wizardStep===0">
        <div class="form-group"><label class="form-label">任务名称 <span style="color:var(--c-danger);">*</span></label><input class="form-input" v-model="newTask.name" placeholder="例：笔录批量提取、警情结构化" :class="wizShakeField==='name'?'input-invalid':''" :style="{borderColor:(wizValidating&&!(newTask.name||'').trim())||wizNameError?'#ef4444':''}" @input="wizNameError=''"><div v-if="wizNameError" style="font-size:11px;color:#ef4444;margin-top:4px;display:flex;align-items:center;gap:4px;">⚠️ {{wizNameError}}</div></div>
        <div class="form-group"><label class="form-label">数据源类型</label><select class="form-select" v-model="newTask.source.type" @change="onSourceTypeChange"><option v-for="st in sourceTypes" :value="st.v">{{st.n}}</option></select></div>
        <template v-if="newTask.source.type==='db_field'">
          <div class="form-group"><label class="form-label">源数据库</label>
            <select class="form-select" v-model="newTask.source.datasource_id" @change="onSourceDsChange" style="font-size:13px;">
              <option value="">空间默认库（与改动前一致）</option>
              <option v-for="d in dsOptions" :key="'src-'+d.id" :value="d.id">{{ d.name }}{{ d.db_name ? ' · ' + d.db_name : '' }}</option>
            </select>
            <div class="form-hint" style="margin-top:4px;">{{ srcDsHint }}</div>
          </div>
          <div class="form-row"><div class="form-group"><label class="form-label">表名 <span style="color:var(--c-danger);">*</span></label><select class="form-select" v-model="newTask.source.table_name" @change="onTableChange" :class="wizShakeField==='table_name'?'input-invalid':''" :style="{borderColor:wizValidating&&!newTask.source.table_name?'#ef4444':''}"><option value="">选择表...</option><option v-for="t in schemaTables" :value="t.name">{{t.name}} ({{t.columns.length}}列)</option></select></div><div class="form-group"><label class="form-label">文本字段 <span style="color:var(--c-danger);">*</span></label><select class="form-select" v-model="newTask.source.field_name" :class="wizShakeField==='field_name'?'input-invalid':''" :style="{borderColor:wizValidating&&!newTask.source.field_name?'#ef4444':''}"><option value="">选择字段...</option><option v-for="c in schemaFields" :value="c.name">{{c.name}} — {{c.type}}</option></select></div></div>
          <div style="margin-bottom:16px;"><button class="btn btn-xs" @click="previewTableData" :disabled="!newTask.source.table_name"><span v-html="app.icons.search" style="width:12px;height:12px;display:inline-flex;vertical-align:middle;margin-right:3px;"></span>预览数据</button><span v-if="previewLoading" style="font-size:11px;color:var(--c-text-muted);margin-left:8px;">加载中...</span></div>
          <div v-if="tablePreview" style="margin-bottom:16px;border:1px solid var(--c-border);border-radius:8px;padding:10px;max-height:180px;overflow:auto;font-size:11.5px;background:var(--c-surface-alt);">
            <div style="font-weight:600;margin-bottom:4px;">📋 {{tablePreview.table_name}} · {{tablePreview.sample_count}}行 · {{tablePreview.col_names}}</div>
            <div v-for="(row,i) in (tablePreview.sample_rows||[]).slice(0,5)" :key="i" style="line-height:1.5;color:var(--c-text-secondary);font-family:SF Mono,monospace;font-size:14px;">{{JSON.stringify(row)}}</div>
          </div>
          <div class="form-group"><label class="form-label">筛选条件</label><input class="form-input" v-model="newTask.source.where_clause" placeholder="WHERE created_at >= '2026-01-01'"></div>
          <div class="form-row"><div class="form-group"><label class="form-label">读取上限</label><input class="form-input" type="number" v-model.number="newTask.source.batch_size" placeholder="0=不限制"></div><div class="form-group"><label class="form-label">主键字段</label><input class="form-input" v-model="newTask.source.pk_field" placeholder="id"></div></div>
        </template>
        <template v-if="newTask.source.type==='file_upload'">
          <div class="form-group"><label class="form-label">解析方式</label>
            <div style="display:flex;align-items:center;gap:12px;">
              <div style="display:flex;background:var(--c-border-light);border-radius:8px;padding:2px;">
                <div @click="newTask.source.parse_mode='local'" :style="{padding:'6px 16px',borderRadius:'6px',fontSize:'12px',fontWeight:500,cursor:'pointer',transition:'all .15s',background:newTask.source.parse_mode==='local'?'var(--c-accent)':'transparent',color:newTask.source.parse_mode==='local'?'#fff':'var(--c-text-muted)'}">本地解析</div>
                <div @click="newTask.source.parse_mode='cloud'" :style="{padding:'6px 16px',borderRadius:'6px',fontSize:'12px',fontWeight:500,cursor:'pointer',transition:'all .15s',background:newTask.source.parse_mode==='cloud'?'var(--c-accent)':'transparent',color:newTask.source.parse_mode==='cloud'?'#fff':'var(--c-text-muted)'}">云端解析</div>
              </div>
              <span style="font-size:11px;color:var(--c-text-muted);">{{newTask.source.parse_mode==='local'?'文件先在本地进行解析处理，适用于大文件或敏感数据场景':'文件直接上传至服务端进行解析处理'}}</span>
            </div>
          </div>
          <div class="form-group"><label class="form-label">上传文件 <span style="color:var(--c-danger);">*</span>（20MB/个，文件夹总大小 500MB，单个或批量上传）</label>
            <div style="display:flex;gap:10px;">
              <div class="upload-zone" :class="{drag:dragOver}" :style="{flex:1,borderColor:wizValidating&&!uploadFiles.filter(function(x){return x.status==='done'}).length?'#ef4444':''}" @dragover.prevent="dragOver=true" @dragleave.prevent="dragOver=false" @drop.prevent="handleDrop" @click.stop="pickFile">
                <div style="font-size:24px;margin-bottom:4px;">📄</div><div style="font-size:12px;font-weight:500;">选择文件</div><div style="font-size:10px;color:var(--c-text-muted);">PDF/DOCX/TXT/MD/XLSX/CSV</div>
                <input type="file" ref="fileInput" multiple @change="handleFiles" style="display:none;" accept=".pdf,.docx,.doc,.txt,.md,.xlsx,.xls,.csv">
              </div>
              <div class="upload-zone" :style="{flex:1}" @click.stop="pickFolder">
                <div style="font-size:24px;margin-bottom:4px;"><span v-html="app.icons.folderOpen" style="width:24px;height:24px;display:inline-flex;color:var(--c-accent);"></span></div><div style="font-size:12px;font-weight:500;">选择文件夹</div><div style="font-size:10px;color:var(--c-text-muted);">整个文件夹上传</div>
                <input type="file" ref="folderInput" webkitdirectory @change="handleFolder" style="display:none;">
              </div>
            </div></div>
          <div v-if="uploadFiles.length>0"><div v-for="(f,i) in uploadFiles" :key="i" class="file-item">
            <span>{{fileIcons[f.name.split('.').pop().toLowerCase()]||'📎'}}</span><span style="flex:1;">{{f.name}}</span><span style="font-size:10px;color:var(--c-text-muted);">{{formatSize(f.size)}}</span>
            <span v-if="f.status==='uploading'" style="color:var(--c-info);">上传中...</span>
            <span v-else-if="f.status==='done'" style="color:var(--c-success);font-size:10px;">{{f.doc_id.slice(0,8)}} ✅</span>
            <span v-else-if="f.status==='error'" style="color:var(--c-danger);font-size:10px;">{{f.error}}</span>
            <span class="remove" @click="uploadFiles.splice(i,1)"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></span>
          </div></div>
        </template>
        <template v-if="newTask.source.type==='server_dir'">
          <div class="form-group"><label class="form-label">服务器目录路径 <span style="color:var(--c-danger);">*</span></label><div class="form-inline"><input class="form-input" v-model="newTask.source.dir_path" placeholder="/data/extract/" style="flex:1;" :class="wizShakeField==='dir_path'?'input-invalid':''" :style="{borderColor:wizValidating&&!newTask.source.dir_path?'#ef4444':''}"><button class="btn btn-xs" @click="validateDir"><span v-html="app.icons.search" style="width:12px;height:12px;display:inline-flex;vertical-align:middle;margin-right:3px;"></span>验证</button></div><div v-if="dirValidate" class="form-hint" :style="{color:dirValidate.valid?'var(--c-success)':'var(--c-danger)'}">{{dirValidate.valid?'✅ 匹配 '+dirValidate.file_count+' 个文件':dirValidate.error}}<div v-if="dirValidate.sample&&dirValidate.sample.length" style="max-height:60px;overflow-y:auto;margin-top:2px;">{{dirValidate.sample.join(', ')}}</div></div></div>
          <div class="form-row"><div class="form-group"><label class="form-label">文件通配符</label><input class="form-input" v-model="newTask.source.file_pattern"></div><div style="display:flex;align-items:flex-end;padding-bottom:16px;"><label style="font-size:12px;cursor:pointer;"><input type="checkbox" v-model="newTask.source.recursive"> 递归子目录</label></div></div>
        </template>
        <template v-if="newTask.source.type==='existing_files'">
          <div class="form-group"><label class="form-label">从知识库选择 <span style="color:var(--c-danger);">*</span></label><button class="btn btn-xs" @click="loadDocList"><span v-html="app.icons.search" style="width:12px;height:12px;display:inline-flex;vertical-align:middle;margin-right:3px;"></span>加载文件列表</button>
            <div v-if="docList.length>0" style="max-height:200px;overflow-y:auto;border:1px solid var(--c-border);border-radius:8px;margin-top:8px;" :style="{borderColor:wizValidating&&pickFileIds.length===0?'#ef4444':''}">
              <div v-for="d in docList" :key="d.id" style="cursor:pointer;padding:6px 10px;display:flex;align-items:center;gap:8px;border-bottom:1px solid var(--c-border-light);" :style="{background:pickFileIds.indexOf(d.id)>=0?'var(--c-accent-light)':''}" @click="togglePickFile(d.id)">
                <input type="checkbox" :checked="pickFileIds.indexOf(d.id)>=0"><span>{{d.filename}}</span><span style="margin-left:auto;font-size:10px;color:var(--c-text-muted);">{{d.file_type}} · {{formatSize(d.file_size)}}</span>
              </div></div><div v-if="pickFileIds.length>0" style="font-size:11px;color:var(--c-success);margin-top:4px;">已选 {{pickFileIds.length}} 个文件</div></div>
        </template>
        <template v-if="newTask.source.type==='crawl'">
          <div class="form-group"><label class="form-label">采集源 <span style="color:var(--c-danger);">*</span></label>
            <div class="form-inline">
              <button class="btn btn-xs" @click="loadCrawlSources"><span v-html="app.icons.refresh" style="width:12px;height:12px;display:inline-flex;vertical-align:middle;margin-right:3px;"></span>刷新</button>
              <span style="font-size:11px;color:var(--c-text-muted);">可多选，并发上限内同时抓取</span>
            </div>
            <div v-if="approvedCrawlSources.length>0" style="max-height:200px;overflow-y:auto;border:1px solid var(--c-border);border-radius:8px;margin-top:8px;" :style="{borderColor:wizValidating&&(newTask.source.crawl_source_ids||[]).length===0?'#ef4444':''}">
              <div v-for="s in approvedCrawlSources" :key="s.id" style="cursor:pointer;padding:6px 10px;display:flex;align-items:center;gap:8px;border-bottom:1px solid var(--c-border-light);" :style="{background:(newTask.source.crawl_source_ids||[]).indexOf(s.id)>=0?'var(--c-accent-light)':''}" @click="toggleCrawlSource(s.id)">
                <input type="checkbox" :checked="(newTask.source.crawl_source_ids||[]).indexOf(s.id)>=0"><span>{{s.name}}</span><span style="margin-left:auto;font-size:10px;color:var(--c-text-muted);">{{crawlTypeLabel(s.type)}} · {{(s.allowed_domains||[]).length}}域 · 限速{{(s.fetch&&s.fetch.rate_per_min)||30}}/min</span>
              </div>
            </div>
            <div v-if="crawlSourcesLoaded&&approvedCrawlSources.length===0" class="form-hint" style="color:#ef4444;">暂无已批准启用的采集源 —— 请先在「采集源」页创建并等待超管审批</div>
            <div v-if="(newTask.source.crawl_source_ids||[]).length>0" class="form-hint" style="margin-top:6px;">✅ 已选 {{newTask.source.crawl_source_ids.length}} 个采集源 · 并发 {{newTask.source.concurrency||1}}</div>
          </div>
          <!-- 消费方式（爬虫 → 提取联动）：缺键 = recrawl（与「缺键必须=开」方向相反） -->
          <div class="form-group" v-if="(newTask.source.crawl_source_ids||[]).length">
            <label class="form-label">消费方式 <span style="color:var(--c-danger);">*</span></label>
            <div style="display:flex;gap:18px;font-size:12px;">
              <label style="display:flex;align-items:center;gap:5px;cursor:pointer;">
                <input type="radio" value="recrawl" v-model="newTask.source.consume_mode" @change="onConsumeModeChange">
                现场重新抓取（默认）
              </label>
              <label style="display:flex;align-items:center;gap:5px;cursor:pointer;">
                <input type="radio" value="landing" v-model="newTask.source.consume_mode" @change="onConsumeModeChange">
                消费已落库数据（联动）
              </label>
            </div>
            <div class="form-hint" v-if="newTask.source.consume_mode==='landing'">
              采集源每趟产生<b>真·新增行</b>后自动触发本任务；本任务不再自己抓取，也不配定时。
            </div>
            <div class="form-hint" v-if="landingSkipSources.length" style="color:var(--c-fg-amber);">
              ⚠️ 所选源「{{ landingSkipSources.map(s => s.name).join('、') }}」的落库冲突策略不是「覆盖」：
              老 URL 的内容更新后不会重写，提取只会在首次新增时发生。
              <a v-for="s in landingSkipSources" :key="s.id" :href="'/crawl#/sources/' + s.id"
                 target="_blank" style="margin-left:6px;">去「{{ s.name }}」改为覆盖 →</a>
            </div>
            <div class="form-hint" v-if="landingNotDbSources.length" style="color:var(--c-danger);">
              ❌ 所选源「{{ landingNotDbSources.map(s => s.name).join('、') }}」的输出不落业务库（当前为快照/文件），
              没有已落库数据可消费。
              <a v-for="s in landingNotDbSources" :key="s.id" :href="'/crawl#/sources/' + s.id"
                 target="_blank" style="margin-left:6px;">去「{{ s.name }}」改成自动落库 →</a>
            </div>
          </div>
          <div class="form-row">
            <div class="form-group" v-if="newTask.source.consume_mode!=='landing'"><label class="form-label">每源抓取上限</label><input class="form-input" type="number" v-model.number="newTask.source.fetch_limit" min="1" placeholder="每源最多抓取多少页/条（默认 200）"></div>
            <div class="form-group"><label class="form-label">并发上限</label><input class="form-input" type="number" v-model.number="newTask.source.concurrency" min="1" max="20" placeholder="并发抓取源数（默认 1）"><div class="form-hint">多源在并发上限内同时抓取，各源仍守自己的限速/robots</div></div>
          </div>
        </template>
      </div>
      <!-- Step 1: 配置 -->
      <div v-if="wizardStep===1">
        <div class="form-group"><label class="form-label">提取配置 <span style="color:var(--c-danger);">*</span></label><select class="form-select" v-model="newTask.config_id" :class="wizShakeField==='config_id'?'input-invalid':''" :style="{borderColor:wizValidating&&!newTask.config_id?'#ef4444':''}"><option value="">选择已有配置...</option><option v-for="c in configs" :value="c.id">{{c.name}} ({{c.field_count||0}}字段 · {{c.rule_type||'direct'}})</option></select></div>
        <div class="form-hint">或 <a href="javascript:void(0)" @click="app.activeTab='configs';showCreateTask=false">跳转到配置管理页新建</a></div>
      </div>
      <!-- Step 2: 模型 -->
      <div v-if="wizardStep===2">
        <div class="form-group"><label class="form-label">模型配置 <span style="color:var(--c-danger);">*</span></label><select class="form-select" v-model="newTask.model_id" :class="wizShakeField==='model_id'?'input-invalid':''" :style="{borderColor:wizValidating&&!newTask.model_id?'#ef4444':''}"><option value="">选择模型...</option><option v-for="m in models" :value="m.id">{{m.name}} ({{m.mode==='public'?m.model_name:'PowerAgent'}})</option></select></div>
        <div class="form-hint">或 <a href="javascript:void(0)" @click="app.activeTab='models';showCreateTask=false">跳转到模型管理页新建</a></div>
      </div>
      <!-- Step 3: 执行设置 -->
      <div v-if="wizardStep===3" style="display:flex;flex-direction:column;gap:14px;">
        <div style="border:1px solid var(--c-border);border-left:3px solid #f59e0b;border-radius:10px;padding:14px 16px;background:var(--c-surface);">
          <div style="font-size:12px;font-weight:700;margin-bottom:12px;display:flex;align-items:center;gap:6px;"><span v-html="app.icons.zap" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;margin-right:6px;"></span>运行参数</div>
          <div class="form-row" style="margin-bottom:10px;"><div class="form-group"><label class="form-label" style="font-size:11px;">任务优先级</label><select class="form-select" v-model.number="newTask.exec_settings.priority" style="font-size:12px;"><option :value="1">1-最低</option><option :value="3">3-低</option><option :value="5">5-普通</option><option :value="7">7-高</option><option :value="9">9-紧急</option></select></div><div class="form-group"><label class="form-label" style="font-size:11px;">调用模式 <span style="color:var(--c-danger);">*</span></label><select class="form-select" v-model="newTask.exec_settings.call_mode" :class="wizShakeField==='call_mode'?'input-invalid':''" :style="{borderColor:wizValidating&&!newTask.exec_settings.call_mode?'#ef4444':''}" style="font-size:12px;"><option value="async">异步</option><option value="sync">同步</option></select></div><div class="form-group"><label class="form-label" style="font-size:11px;">并发数</label><input class="form-input" type="number" v-model.number="newTask.exec_settings.concurrency" min="1" max="20" style="font-size:13px;"></div></div>
          <div class="form-row" style="margin-bottom:0;"><div class="form-group"><label class="form-label" style="font-size:11px;">超时 (s)</label><input class="form-input" type="number" v-model.number="newTask.exec_settings.timeout" style="font-size:13px;"></div><div class="form-group"><label class="form-label" style="font-size:11px;">重试</label><div style="display:flex;gap:6px;"><input class="form-input" type="number" v-model.number="newTask.exec_settings.max_retries" min="0" max="5" style="width:50px;font-size:13px;" title="最大重试次数"><span style="font-size:11px;color:var(--c-text-muted);align-self:center;">次 · 间隔</span><input class="form-input" type="number" v-model.number="newTask.exec_settings.retry_interval" style="width:50px;font-size:13px;" title="重试间隔秒数"><span style="font-size:11px;color:var(--c-text-muted);align-self:center;">s</span></div></div></div>
        </div>
        <div style="border:1px solid var(--c-border);border-left:3px solid #3b82f6;border-radius:10px;padding:14px 16px;background:var(--c-surface);">
          <div style="font-size:12px;font-weight:700;margin-bottom:12px;display:flex;align-items:center;gap:6px;"><span v-html="app.icons.database" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>数据落库</div>
          <div class="form-group" style="margin-bottom:10px;">
            <label class="form-label" style="font-size:11px;">落库数据库</label>
            <select class="form-select" v-model="newTask.exec_settings.datasource_id" style="font-size:12px;">
              <option value="">自动（推荐）</option>
              <option value="__generated__">生成数据专用库（首次使用时创建）</option>
              <option v-for="d in dsPicks" :key="d.id" :value="d.id">{{ d.name }}{{ d.db_name ? ' · ' + d.db_name : '' }}</option>
            </select>
            <div class="form-hint" style="margin-top:4px;">{{ dsHint }}</div>
          </div>
          <template v-if="isLanding">
            <div class="form-hint" style="margin-bottom:10px;">联动任务的落库口径由「已有落库数据」决定，无需另配：</div>
            <div style="display:flex;flex-wrap:wrap;gap:6px 18px;font-size:11px;color:var(--c-text-secondary);margin-bottom:10px;">
              <span>写入数据库：<b>是</b></span>
              <span>冲突处理：<b>覆盖</b>（同一来源重复提取以最新为准）</span>
              <span>保存采集原文：<b>关</b>（正文已在采集侧落地表，⛔ 不存第二份）</span>
            </div>
            <div class="form-group" style="margin-bottom:0;"><label class="form-label" style="font-size:11px;">目标表名</label><input class="form-input" v-model="newTask.exec_settings.target_table" :placeholder="landingTableSuggestion || '留空=自动命名'" style="font-size:13px;"></div>
          </template>
          <template v-else>
          <div class="form-row" style="margin-bottom:10px;"><div class="form-group"><label class="form-label" style="font-size:11px;">写入数据库</label><select class="form-select" v-model="newTask.exec_settings.save_to_db" style="font-size:12px;"><option :value="true">是</option><option :value="false">否</option></select></div><div class="form-group"><label class="form-label" style="font-size:11px;">冲突处理</label><select class="form-select" v-model="newTask.exec_settings.conflict_strategy" style="font-size:12px;"><option value="skip">跳过已有</option><option value="overwrite">覆盖</option><option value="append">追加</option></select></div></div>
          <div class="form-group" style="margin-bottom:0;"><label class="form-label" style="font-size:11px;">目标表名</label><input class="form-input" v-model="newTask.exec_settings.target_table" placeholder="留空=按天一张表，所有任务共用" style="font-size:13px;"><div class="form-hint" style="margin-top:4px;">留空 ⇒ 自动命名 <code>extract_result_YYYYMMDD_&lt;6 位本任务标记&gt;</code>：<b>每个任务一张、每天一张</b>。本次改动之前建的老任务没有标记，仍会落当天那张共用表 <code>extract_result_YYYYMMDD</code>（同 <code>source_ref</code> 先到先得、不同任务的字段合并）。要固定表名就直接填。</div></div>
          <div v-if="newTask.exec_settings.save_to_db" class="form-group" style="margin-top:10px;margin-bottom:0;">
            <label class="form-label" style="font-size:11px;">原始解析内容入库</label>
            <select class="form-select" v-model="newTask.exec_settings.store_source_content" style="font-size:12px;">
              <option :value="true">存到 source_content 列（推荐）</option>
              <option :value="false">不存（目标表该列为空）</option>
            </select>
            <div class="form-hint" style="margin-top:4px;">原文 = 送进模型的那段文本（≤5 万字）。选「不存」时它仍留在元库 extraction_results.source_content，只是不写进你的目标表。</div>
          </div>
          </template>
          <div v-if="newTask.exec_settings.save_to_db&&newTask.config_id&&selectedConfigFields.length>0" style="background:var(--c-surface-alt);border-radius:8px;padding:10px;margin-top:10px;font-size:11px;">
            <div style="font-weight:600;margin-bottom:4px;">📋 字段映射</div>
            <div v-for="f in selectedConfigFields" :key="f.name" style="color:var(--c-text-secondary);font-size:10px;">{{f.name}} → {{f.name.replace(/[^a-zA-Z0-9_]/g,'_').toLowerCase()}}</div>
          </div>
        </div>
        <div style="border:1px solid var(--c-border);border-left:3px solid #8b5cf6;border-radius:10px;padding:14px 16px;background:var(--c-surface);">
          <div style="font-size:12px;font-weight:700;margin-bottom:12px;display:flex;align-items:center;gap:6px;"><span v-html="app.icons.approval" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>抽样人工确认</div>
          <div class="form-row" style="margin-bottom:10px;">
            <div class="form-group"><label class="form-label" style="font-size:11px;">模式</label>
              <select class="form-select" v-model="newTask.exec_settings.sampling.mode" style="font-size:12px;">
                <option value="off">关闭（抽取后自动落库）</option>
                <option value="sample">抽样 N 条人工确认</option>
                <option value="all">全量人工确认</option>
              </select>
            </div>
            <div class="form-group" v-if="newTask.exec_settings.sampling.mode==='sample'"><label class="form-label" style="font-size:11px;">抽样条数</label>
              <input class="form-input" type="number" v-model.number="newTask.exec_settings.sampling.sample_size" min="1" :class="wizShakeField==='sample_size'?'input-invalid':''" :style="{borderColor:wizValidating&&(!newTask.exec_settings.sampling.sample_size||newTask.exec_settings.sampling.sample_size<1)?'#ef4444':''}" style="font-size:13px;" placeholder="每批抽 N 条">
            </div>
            <div class="form-group" v-if="newTask.exec_settings.sampling.mode==='sample'"><label class="form-label" style="font-size:11px;">置信度阈值</label>
              <input class="form-input" type="number" v-model.number="newTask.exec_settings.sampling.confidence_max" min="0" max="1" step="0.05" :class="wizShakeField==='confidence_max'?'input-invalid':''" :style="{borderColor:wizValidating&&newTask.exec_settings.sampling.confidence_max>1?'#ef4444':''}" style="font-size:13px;" placeholder="0=随机抽样">
            </div>
          </div>
          <div class="form-hint" style="margin-bottom:0;">抽样/全量结果会进入「数据审校」，人工确认通过后才落目标库；置信度阈值 &gt;0 时优先抽低置信度结果，0=随机。</div>
        </div>
        <div style="border:1px solid var(--c-border);border-left:3px solid #6b7280;border-radius:10px;padding:14px 16px;background:var(--c-surface);">
          <div style="font-size:12px;font-weight:700;margin-bottom:12px;display:flex;align-items:center;gap:6px;"><span v-html="app.icons.clock" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>定时执行</div>
          <div v-if="isLanding" class="form-hint" style="margin-bottom:0;">由采集源触发 —— 每趟采集产生真·新增行后自动运行一次，<b>不按日历定时</b>（避免与采集节奏错位时重复提取同一批数据）。</div>
          <template v-else>
          <div class="form-group" style="margin-bottom:8px;"><select class="form-select" v-model="newTask.exec_settings.schedule_type" style="font-size:12px;"><option v-for="st in scheduleTypes" :value="st.v">{{st.n}}</option></select></div>
          <div v-if="newTask.exec_settings.schedule_type==='cron'" class="form-group" style="margin-bottom:6px;"><input class="form-input" v-model="newTask.exec_settings.schedule_cron" placeholder="0 8 * * *" style="flex:1;font-size:13px;"></div>
          <div v-if="newTask.exec_settings.schedule_type!=='once'" class="form-group" style="margin-bottom:0;"><label class="form-label" style="font-size:11px;">重叠策略</label><select class="form-select" v-model="newTask.exec_settings.schedule_overlap" style="font-size:12px;"><option value="skip">跳过本次</option><option value="queue">排队等待</option><option value="terminate">终止上次</option></select></div>
          </template>
        </div>
      </div>
    </div>
    <div class="modal-footer">
      <button class="btn btn-sm" v-if="wizardStep>0" @click="wizardStep--">← 上一步</button><div style="flex:1;"></div>
      <button class="btn btn-sm" @click="showCreateTask=false">取消</button>
      <button class="btn btn-primary" v-if="wizardStep<3" @click="goWizardStep(wizardStep+1)">下一步 →</button>
      <button class="btn btn-primary" v-if="wizardStep===3" @click="doCreateTask">🚀 创建并执行</button>
    </div>
  </div></div>
</template>

<template v-else>
  <div class="main-header">
    <div style="display:flex;align-items:center;gap:12px;">
      <button class="btn btn-sm" @click="backToList" :style="{borderColor:store.detail.status==='completed'?'#10b981':store.detail.status==='failed'?'#ef4444':store.detail.status==='running'?'#3b82f6':store.detail.status==='partial'?'#f59e0b':'#8b5cf6',background:store.detail.status==='completed'?'#ecfdf5':store.detail.status==='failed'?'#fef2f2':store.detail.status==='running'?'#eff6ff':store.detail.status==='partial'?'#fff7ed':'#f5f3ff',color:store.detail.status==='completed'?'#059669':store.detail.status==='failed'?'#dc2626':store.detail.status==='running'?'#2563eb':store.detail.status==='partial'?'#d97706':'#7c3aed'}">← 返回</button>
      <h2 v-if="!editingTaskName" style="margin:0;font-size:18px;cursor:pointer;" @dblclick="startEditTaskName" :title="store.detail.name">{{store.detail.name}}</h2>
      <input v-else ref="taskNameInput" v-model="editingTaskName" @keydown.enter="saveTaskName" @keydown.escape="editingTaskName=''" @blur="saveTaskName" style="font-size:20px;font-weight:700;margin:0;padding:2px 6px;border:2px solid var(--c-accent);border-radius:4px;background:var(--c-accent-light);color:var(--c-text);width:300px;" maxlength="50">
      <span class="tag" :class="'tag-'+store.detail.status">{{store.stLabel(store.detail.status, store.detail)}}</span>
      <span style="font-size:12px;color:var(--c-text-muted);">配置: {{cfgName(store.detail.config_id)}} · 模型: {{mdlName(store.detail.model_id)}}</span>
      <div style="position:relative;">
        <span @click.stop="cfgConflictOpen=!cfgConflictOpen" style="font-size:11px;color:var(--c-accent);cursor:pointer;padding:2px 8px;border:1px dashed var(--c-border);border-radius:4px;">落库: {{store.detail.exec_settings&&store.detail.exec_settings.conflict_strategy==='overwrite'?'覆盖':store.detail.exec_settings&&store.detail.exec_settings.conflict_strategy==='append'?'追加':'跳过'}}</span>
        <div v-if="cfgConflictOpen" style="position:fixed;inset:0;z-index:99;" @click="cfgConflictOpen=false"></div>
        <div v-if="cfgConflictOpen" @click.stop style="position:absolute;top:100%;left:0;margin-top:6px;background:var(--c-surface);border:1px solid var(--c-border);border-radius:10px;box-shadow:0 8px 32px rgba(0,0,0,.1);z-index:100;padding:4px;min-width:110px;">
          <div @click="setConflictStrategy('skip')" :style="{background:store.detail.exec_settings.conflict_strategy==='skip'?'#f3f4f6':'',fontWeight:store.detail.exec_settings.conflict_strategy==='skip'?600:400}" class="cfg-strategy-item" style="padding:5px 10px;cursor:pointer;border-radius:4px;">↩ 跳过已有</div>
          <div @click="setConflictStrategy('overwrite')" :style="{background:store.detail.exec_settings.conflict_strategy==='overwrite'?'#f3f4f6':'',fontWeight:store.detail.exec_settings.conflict_strategy==='overwrite'?600:400}" class="cfg-strategy-item" style="padding:5px 10px;cursor:pointer;border-radius:4px;">↻ 覆盖已有</div>
          <div @click="setConflictStrategy('append')" :style="{background:store.detail.exec_settings.conflict_strategy==='append'?'#f3f4f6':'',fontWeight:store.detail.exec_settings.conflict_strategy==='append'?600:400}" class="cfg-strategy-item" style="padding:5px 10px;cursor:pointer;border-radius:4px;">＋ 追加</div>
          <!-- 🔴 目标表名此前**只能看不能改**（工具条上就一行「自动落库: xxx」）⇒ 建完发现所有任务
               都落到当天的同一张表里，只能重建任务。留空 = 当天所有任务共用一张，同 source_ref 会互相跳过。 -->
          <div style="border-top:1px solid var(--c-border-light);margin:6px 4px 4px;padding-top:8px;">
            <div style="font-size:10px;color:var(--c-text-muted);margin-bottom:3px;">目标表名</div>
            <input class="form-input" :value="store.detail.exec_settings.target_table||''" @change="setTargetTable($event.target.value)" placeholder="留空=按天一张表" style="font-size:11px;width:168px;padding:3px 6px;">
            <div style="font-size:10px;color:var(--c-text-muted);margin-top:4px;line-height:1.5;">留空 ⇒ 落到 <code>extract_result_YYYYMMDD_&lt;本任务标记&gt;</code>；<b>本次改动前建的老任务</b>没有标记，仍落当天共用表。<br>已写进旧表的行不会自动搬过来。</div>
          </div>
        </div>
      </div>
      <span v-if="store.detail.source&&store.detail.source.consume_mode!=='landing'" @click.stop="toggleStoreSource" style="font-size:11px;color:var(--c-accent);cursor:pointer;padding:2px 8px;border:1px dashed var(--c-border);border-radius:4px;" title="是否把原始解析文本写进结果表的 source_content 列">原文: {{store.detail.exec_settings&&store.detail.exec_settings.store_source_content?'入库':'不入库'}}</span>
      <span v-if="store.detail.status==='running'" style="font-size:11px;color:var(--c-fg-blue)">🟢 实时 · {{speedPerMin}} · {{etaText}}</span>
    </div>
    <div class="btn-group">
      <button v-if="store.detail.status==='running'" class="tool-btn tool-btn-primary" @click="store.pause(store.detail.id)"><span v-html="app.icons.pause" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>暂停</button>
      <button v-if="store.detail.status==='paused'||store.detail.status==='partial'||store.detail.status==='failed'" class="tool-btn tool-btn-primary" @click="store.resume(store.detail.id)"><span v-html="app.icons.play" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>继续</button>
      <button v-if="store.detail.status==='running'" class="tool-btn tool-btn-primary" @click="store.cancel(store.detail.id)"><span v-html="app.icons.trash" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>取消</button>
      <button v-if="store.detail.status==='partial'||store.detail.status==='failed'" class="tool-btn tool-btn-primary" @click="retryAndReload"><span v-html="app.icons.restart" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>重试失败</button>
      <!-- v0.96：失败/部分完成时一键看告警历史。**改成本模块内跳转** —— v0.90 起这里是整页跳到
           /alerts，`target="_blank"` 是为了不让那次整页加载把当前任务详情冲掉；现在只是
           `app.activeTab` 换一下，任务详情状态（`store.detail`）留在 store 里，切回来还在，
           所以 **`target="_blank"` 已删、不要再加回来**（加了反而多一个标签页）。
           `setAlertTab('history')` 先定目标屏再切 tab（App.vue 用 v-if 挂载视图，
           顺序反了也没关系 —— 子屏状态挂在模块层的 `../router.js`，不受卸载重建影响）。
           .tool-btn 是类选择器，`<button>` 挂上就有按钮外观。 -->
      <button v-if="store.detail.status==='partial'||store.detail.status==='failed'" class="tool-btn" @click="setAlertTab('history');app.activeTab='alerts'">查看告警历史</button>
    </div>
  </div>
  <div class="main-body">
    <div v-if="store.detail.cursor&&store.detail.cursor.last_idx>0&&(store.detail.status==='failed'||store.detail.status==='paused'||store.detail.status==='cancelled')" class="banner banner-warn" style="margin-bottom:8px;">💾 断点续传: 上次处理到第 {{store.detail.cursor.last_idx+1}}/{{store.detail.total_count}} 条 <button class="btn btn-sm btn-primary" @click="resumeFromCheckpoint" style="margin-left:auto;">▶ 从断点继续</button></div>
    <div class="stat-grid" style="grid-template-columns:repeat(5,1fr);">
      <div class="stat-card" @click="detailTab='results';resFilter='';store.resPage=1;loadResults()" style="background:var(--c-card-neutral);box-shadow:0 4px 16px -4px rgba(100,116,139,.15);border-left:4px solid #94a3b8;cursor:pointer;"><div class="stat-val">{{store.detail.total_count||0}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#94a3b8;margin-right:6px;vertical-align:middle;"></span>总数</div></div>
      <div class="stat-card" @click="detailTab='results';resFilter='success';store.resPage=1;loadResults()" style="background:var(--c-card-green-deep);box-shadow:0 8px 24px -4px rgba(16,185,129,.25);border-left:4px solid #6ee7b7;cursor:pointer;"><div class="stat-val" style="color:var(--c-fg-green);">{{store.detail.success_count||0}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#10b981;margin-right:6px;vertical-align:middle;"></span>成功</div></div>
      <div class="stat-card" @click="detailTab='results';resFilter='failed';store.resPage=1;loadResults()" style="background:var(--c-card-red-deep);box-shadow:0 8px 24px -4px rgba(239,68,68,.2);border-left:4px solid #fca5a5;cursor:pointer;" :class="{'failed-pulse':store.detail.failed_count>0}"><div class="stat-val" style="color:var(--c-fg-red);">{{store.detail.failed_count||0}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#ef4444;margin-right:6px;vertical-align:middle;"></span>失败</div></div>
      <div class="stat-card" style="background:var(--c-card-purple);box-shadow:0 8px 24px -4px rgba(139,92,246,.2);border-left:4px solid #a78bfa;"><div class="stat-val" style="color:var(--c-fg-purple);">{{store.detail.pending_count||0}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#8b5cf6;margin-right:6px;vertical-align:middle;"></span>待处理</div></div>
      <div class="stat-card" style="background:var(--c-card-amber);box-shadow:0 8px 24px -4px rgba(234,179,8,.2);border-left:4px solid #fcd34d;">
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px 16px;height:100%;">
          <div style="text-align:center;"><div style="font-size:15px;font-weight:700;color:var(--c-text);">{{store.detail.avg_duration_ms?store.detail.avg_duration_ms.toFixed(0)+'ms':'-'}}</div><div style="font-size:10px;color:var(--c-text-muted);">单条平均</div></div>
          <div style="text-align:center;"><div style="font-size:15px;font-weight:700;color:var(--c-text);">{{store.detail.model_avg_ms?store.detail.model_avg_ms.toFixed(0)+'ms':'-'}}</div><div style="font-size:10px;color:var(--c-text-muted);">模型耗时</div></div>
          <div style="text-align:center;"><div style="font-size:15px;font-weight:700;color:var(--c-text);">{{speedPerMin}}</div><div style="font-size:10px;color:var(--c-text-muted);">处理速度</div></div>
          <div style="text-align:center;"><div style="font-size:15px;font-weight:700;color:var(--c-text);">{{store.fmtMs(store.detail.total_duration_ms)}}</div><div style="font-size:10px;color:var(--c-text-muted);">总耗时</div></div>
        </div>
      </div>
    </div>
    <div v-if="store.detail.status==='running'&&speedPerMin!=='-'" style="text-align:center;font-size:12px;color:var(--c-text-muted);margin-bottom:16px;">⏱ 预计剩余: {{etaText}}</div>
    <div class="card" style="margin-bottom:8px"><div class="card-body" style="padding:16px 20px;">
      <div style="font-weight:600;font-size:13px;margin-bottom:12px;display:flex;align-items:center;gap:6px;"><span v-html="app.icons.chart" style="width:14px;height:14px;display:inline-flex;"></span>执行进度</div>
      <div style="margin-bottom:16px;">
        <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:4px;"><span style="font-size:12px;font-weight:600;color:var(--c-text);">总进度</span><span style="font-size:12px;color:var(--c-text-muted);">{{store.detail.success_count+store.detail.failed_count}}/{{store.detail.total_count}} · {{store.detail.progress_pct||0}}%</span></div>
        <div class="progress" style="height:10px;position:relative;" :style="{overflow:store.detail.progress_pct>=100?'visible':'hidden'}">
          <div class="progress-bar" :class="store.detail.status==='completed'?'success':'running'" :style="{width:(store.detail.progress_pct||0)+'%'}"></div>
          <span v-if="store.detail.progress_pct>=100" v-html="app.icons.star" style="position:absolute;top:-10px;font-size:18px;animation:blink 1s infinite;" :style="{left:'calc('+(store.detail.progress_pct||0)+'% - 10px)'}"></span>
        </div>
      </div>
      <div class="stage-item"><span class="icon" v-html="app.icons.database" style="width:14px;height:14px;display:inline-flex;flex-shrink:0;"></span><span style="width:70px;font-size:12px;color:var(--c-text-secondary);flex-shrink:0;">读取数据</span><div class="bar-wrap"><div class="bar-fill" style="background:#10b981;width:100%;"></div></div><span style="width:55px;text-align:right;font-size:11px;color:var(--c-text-muted);flex-shrink:0;">{{store.detail.total_count}}/{{store.detail.total_count}}</span></div>
      <div class="stage-item"><span class="icon" v-html="app.icons.robot" style="width:14px;height:14px;display:inline-flex;flex-shrink:0;"></span><span style="width:70px;font-size:12px;color:var(--c-text-secondary);flex-shrink:0;">模型调用</span><div class="bar-wrap"><div class="bar-fill" style="background:linear-gradient(90deg,#3b82f6,#6366f1);" :style="{width:stagePct('call')+'%'}"></div></div><span style="width:55px;text-align:right;font-size:11px;color:var(--c-text-muted);flex-shrink:0;">{{store.detail.success_count+store.detail.failed_count}}/{{store.detail.total_count}}</span></div>
      <div class="stage-item"><span class="icon" v-html="app.icons.search" style="width:14px;height:14px;display:inline-flex;flex-shrink:0;"></span><span style="width:70px;font-size:12px;color:var(--c-text-secondary);flex-shrink:0;">解析提取</span><div class="bar-wrap"><div class="bar-fill" style="background:linear-gradient(90deg,#8b5cf6,#a78bfa);" :style="{width:stagePct('parse')+'%'}"></div></div><span style="width:55px;text-align:right;font-size:11px;color:var(--c-text-muted);flex-shrink:0;">{{store.detail.success_count}}/{{(store.detail.success_count+store.detail.failed_count)||1}}</span></div>
      <div class="stage-item"><span class="icon" v-html="app.icons.save" style="width:14px;height:14px;display:inline-flex;flex-shrink:0;" :style="{opacity:store.detail.exec_settings&&store.detail.exec_settings.save_to_db?1:0.4}"></span><span style="width:70px;font-size:12px;color:var(--c-text-secondary);flex-shrink:0;" :style="{opacity:store.detail.exec_settings&&store.detail.exec_settings.save_to_db?1:0.4}">数据落库</span><div class="bar-wrap"><div class="bar-fill" :style="{width:stagePct('save')+'%',background:(store.detail.exec_settings&&store.detail.exec_settings.save_to_db)?'linear-gradient(90deg,#f59e0b,#f97316)':'#d1d5db'}"></div></div><span style="width:55px;text-align:right;font-size:11px;color:var(--c-text-muted);flex-shrink:0;">{{(store.detail.exec_settings&&store.detail.exec_settings.save_to_db)?(stagePct('save')>=100?'✅':'-'):'—'}}</span></div>
    </div></div>
    <div class="card fill" style="overflow:hidden;flex:1">
      <div style="display:flex;border-bottom:1px solid var(--c-border)">
        <div v-for="dt in ['results','failures','perf','logs']" :key="dt" @click="detailTab=dt;if(dt==='perf')renderPerf();if(dt==='logs')scrollLogToBottom();if(dt==='failures')failPage=1" style="padding:12px 20px;cursor:pointer;font-size:13px;font-weight:500;transition:all .15s;display:flex;align-items:center;gap:6px;" :style="{color:detailTab===dt?'var(--c-accent)':'var(--c-text-secondary)',borderBottom:detailTab===dt?'2px solid var(--c-accent)':'2px solid transparent'}"><span v-html="tabIcon(dt)" style="width:14px;height:14px;flex-shrink:0"></span>{{tabLabel(dt)}}<span v-if="dt==='failures'&&(store.detail.failure_items||[]).length>0" style="color:var(--c-danger);font-size:14px;">({{store.detail.failure_items.length}})</span></div>
      </div>
      <div style="flex:1;min-height:0;overflow-y:auto;padding:16px 20px;">
        <div v-if="detailTab==='results'">
          <div class="btn-group" style="margin-bottom:10px">
            <button class="btn btn-xs" :style="{background:resFilter===''?'var(--c-accent-light)':''}" @click="resFilter='';store.resPage=1;loadResults()">全部</button>
            <button class="btn btn-xs" :style="{background:resFilter==='success'?'var(--c-accent-light)':''}" @click="resFilter='success';store.resPage=1;loadResults()"><span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:#10b981;margin-right:4px;vertical-align:middle;"></span>成功</button>
            <button class="btn btn-xs" :style="{background:resFilter==='failed'?'var(--c-accent-light)':''}" @click="resFilter='failed';store.resPage=1;loadResults()"><span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:#ef4444;margin-right:4px;vertical-align:middle;"></span>失败</button>
            <button class="btn btn-xs" :style="{background:resFilter==='pending_review'?'var(--c-accent-light)':''}" @click="resFilter='pending_review';store.resPage=1;loadResults()"><span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:#f59e0b;margin-right:4px;vertical-align:middle;"></span>待确认</button>
            <span style="flex:1;"></span>
            <button class="tool-btn" @click="selectAllResults(resSelectedIds.length!==store.resTotal)" :class="{'tool-btn-active':resSelectedIds.length===store.resTotal}" style="display:inline-flex;align-items:center;gap:5px;"><span v-html="app.icons.dashboard" style="width:14px;height:14px;display:inline-flex;align-items:center;flex-shrink:0;"></span>{{resSelectedIds.length===store.resTotal?'取消全选':'全选'}}</button>
            <div style="position:relative;display:inline-block;">
              <button class="tool-btn tool-btn-primary" @click.stop="resExportOpen=!resExportOpen" style="display:inline-flex;align-items:center;gap:5px;"><span v-html="app.icons.export" style="width:14px;height:14px;display:inline-flex;align-items:center;flex-shrink:0;"></span>导出</button>
              <div v-if="resExportOpen" style="position:fixed;inset:0;z-index:99;" @click="resExportOpen=false"></div>
              <div v-if="resExportOpen" @click.stop style="position:absolute;top:100%;right:0;margin-top:6px;background:var(--c-surface);border:1px solid var(--c-border);border-radius:10px;box-shadow:0 12px 40px rgba(0,0,0,.12);z-index:100;min-width:130px;padding:6px;">
                <div @click="exportResults('json');resExportOpen=false" class="export-item" style="padding:5px 10px;cursor:pointer;border-radius:4px;">JSON</div>
                <div @click="exportResults('csv');resExportOpen=false" class="export-item" style="padding:5px 10px;cursor:pointer;border-radius:4px;">CSV</div>
                <div @click="exportResults('xlsx');resExportOpen=false" class="export-item" style="padding:5px 10px;cursor:pointer;border-radius:4px;">Excel</div>
                <div @click="exportResults('jsonl');resExportOpen=false" class="export-item" style="padding:5px 10px;cursor:pointer;border-radius:4px;">JSONLines</div>
              </div>
            </div>
            <button class="tool-btn tool-btn-primary" v-if="resSelectedIds.length>0" @click="batchSaveToDb"><span v-html="app.icons.save" style="width:13px;height:13px;display:inline-flex;align-items:center;flex-shrink:0;margin-right:5px;"></span>落库({{resSelectedIds.length}})</button>
            <select v-if="store.detail&&store.detail.exec_settings" class="form-select" :value="store.detail.exec_settings.datasource_id||''" @change="setTargetDatasource($event.target.value)" style="font-size:11px;padding:2px 6px;max-width:230px;width:auto;" :title="'落库数据库：'+dsLabel(store.detail.exec_settings.datasource_id)"><option value="">自动（推荐）</option><option value="__generated__">生成数据专用库</option><option v-for="d in dsPicks" :key="'dt-'+d.id" :value="d.id">落: {{ d.name }}</option></select>
            <span v-if="store.detail.exec_settings&&store.detail.exec_settings.save_to_db" style="font-size:11px;color:var(--c-success);"><span v-html="app.icons.save" style="width:12px;height:12px;display:inline-flex;vertical-align:middle;margin-right:2px;"></span>自动落库: {{store.detail.exec_settings.target_table||autoTableName(store.detail.exec_settings)}}</span>
          </div>
          <div class="table-wrap" v-if="filteredResults.length" style="max-height:calc(100vh - 640px);overflow-y:auto;"><table>
            <thead><tr><th style="width:28px;"><input type="checkbox" @change="toggleAllResults" :checked="allResultsSelected"></th><th style="width:40px;">序号</th><th>数据源</th><th style="min-width:180px;">提取结果</th><th>置信度</th><th>落库</th><th>耗时</th><th>操作</th></tr></thead>
            <tbody><tr v-for="r in filteredResults" :key="r.id" :style="{background:r.status==='failed'?'var(--c-danger-light)':'',height:'36px'}"><td><input type="checkbox" :value="r.id" v-model="resSelectedIds"></td><td style="font-size:11px;color:var(--c-text-muted);">{{(r.index||0)+1}}</td><td style="font-size:11px;max-width:140px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="r.source_ref">{{r.source_ref}}</td><td style="max-width:200px;"><div v-if="r.status==='success'||r.status==='pending_review'" style="font-size:11.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="Object.entries(r.extracted||{}).map(e=>e[0]+': '+e[1]).join(', ')"><span v-for="(v,k,i) in r.extracted" :key="k"><span style="color:var(--c-text-muted);">{{k}}:</span>{{v}}<span v-if="i<Object.keys(r.extracted).length-1">, </span></span></div><span v-else style="color:var(--c-danger);font-size:10px;">{{r.error||'失败'}}</span></td><td><span style="font-size:11px;font-weight:600;" :style="{color:avgConf(r)>0.7?'#10b981':avgConf(r)>0.4?'#f59e0b':'#ef4444'}">{{avgConf(r)>0?Math.round(avgConf(r)*100)+'%':'-'}}</span></td><td><span style="display:inline-block;width:8px;height:8px;border-radius:50%;" :style="{background:r.saved_to_db?'#10b981':'#d1d5db'}"></span></td><td style="font-size:14px;">{{r.duration_ms?r.duration_ms.toFixed(0)+' ms':'-'}}</td><td><button class="btn btn-xs btn-icon hover-blue" @click="previewResult(r)" title="预览" v-html="app.icons.edit"></button><button v-if="!r.saved_to_db&&r.status==='success'" class="btn btn-xs btn-icon hover-green" @click="saveOneToDb(r)" title="落库" v-html="app.icons.save"></button></td></tr></tbody>
          </table></div>
          <div v-else class="empty-state">暂无结果</div>
          <div v-if="store.resTotal>10" class="pagination" style="margin-top:8px;"><span style="font-size:12px;color:var(--c-text-muted);margin-right:16px;">共 {{store.resTotal}} 条</span><button :disabled="store.resPage<=1" @click="goResPage(store.resPage-1)" style="border-radius:6px;">◀ 上一页</button><span style="padding:4px 12px;border-radius:6px;font-weight:600;" :style="{background:store.resPage>0?'linear-gradient(135deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa)':'',color:store.resPage>0?'#fff':''}">第 {{store.resPage}} 页</span><span style="color:var(--c-text-muted);">/ 共 {{Math.ceil(store.resTotal/10)}} 页</span><button :disabled="store.resPage>=Math.ceil(store.resTotal/10)" @click="goResPage(store.resPage+1)" style="border-radius:6px;">下一页 ▶</button></div>
        </div>
        <div v-if="detailTab==='failures'">
          <div v-if="(store.detail.failure_items||[]).length>0"><div class="table-wrap" style="max-height:calc(100vh - 600px);overflow-y:auto;"><table>
            <thead><tr><th>序号</th><th>数据源</th><th>失败原因</th><th>原始输出</th><th>操作</th></tr></thead>
            <tbody><tr v-for="(f,i) in pagedFailures" :key="i" style="height:36px;">
              <td style="font-size:11px;color:var(--c-text-muted);">{{(failPage-1)*10+i+1}}</td><td style="font-size:14px;">{{f.source_ref}}</td>
              <td style="font-size:11px;color:var(--c-danger);">{{f.error}}</td>
              <td style="cursor:pointer;max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:10px;color:var(--c-text-muted);" @click="showRawOutput(f)" :title="f.raw_response">{{(f.raw_response||'').slice(0,80)}}</td>
              <td><button class="btn btn-xs" @click="store.retryFailed(store.detail.id);backToList()" style="gap:4px;"><span v-html="app.icons.restart" style="width:12px;height:12px;display:inline-flex;"></span>重试</button></td>
            </tr></tbody>
          </table></div>
          <div v-if="failTotalPages>1" class="pagination" style="margin-top:8px;">
            <span style="font-size:12px;color:var(--c-text-muted);margin-right:16px;">共 {{(store.detail.failure_items||[]).length}} 条</span>
            <button :disabled="failPage<=1" @click="failPage--" style="border-radius:6px;">◀ 上一页</button>
            <span style="padding:4px 12px;border-radius:6px;font-weight:600;" :style="{background:failPage>0?'linear-gradient(135deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa)':'',color:failPage>0?'#fff':''}">第 {{failPage}} 页</span>
            <span style="color:var(--c-text-muted);">/ 共 {{failTotalPages}} 页</span>
            <button :disabled="failPage>=failTotalPages" @click="failPage++" style="border-radius:6px;">下一页 ▶</button>
          </div></div>
          <div v-else><div class="empty-state"><div class="icon" v-html="app.icons.check"></div><h4>无失败记录</h4></div></div>
        </div>
        <div v-if="detailTab==='perf'">
          <div class="form-row"><div class="chart-box" id="chart-duration"></div><div class="chart-box" id="chart-failure"></div></div>
          <div class="chart-box" id="chart-trend" style="height:220px;margin-top:12px;"></div>
        </div>
        <div v-if="detailTab==='logs'">
          <div class="form-inline" style="margin-bottom:16px;">
            <select class="form-select" v-model="logFilter.level" style="width:100px;"><option value="">全部级别</option><option value="INFO">INFO</option><option value="WARN">WARN</option><option value="ERROR">ERROR</option><option value="SUCCESS">SUCCESS</option></select>
            <input class="form-input" v-model="logFilter.search" placeholder="搜索日志..." style="width:200px;">
            <button class="btn btn-sm" @click="downloadLogs" style="gap:4px;"><span v-html="app.icons.download" style="width:12px;height:12px;display:inline-flex;"></span>下载</button>
          </div>
          <div class="log-console"><div v-for="(l,i) in filteredLogs" :key="i" :class="'log-'+(l.level||'').toUpperCase()">{{l.time}} [{{l.level}}] {{l.msg}}</div><div v-if="!filteredLogs.length" style="color:var(--c-text-muted);text-align:center;padding:20px;">暂无日志</div></div>
        </div>
      </div>
    </div>
  </div>
</template>

<!-- ═══════════ 结果预览 Modal ═══════════ -->
<div class="modal-overlay" v-if="previewItem" @click.self="previewItem=null;sourceHighlight=''">
  <div class="modal-box" style="max-width:95vw;">
    <div class="modal-header">
      <h3>结果 #{{(previewItem.index||0)+1}}</h3>
      <div style="display:flex;align-items:center;gap:12px;">
        <div class="seg-control">
          <button class="seg-btn" :class="{active:viewMode==='compare'}" @click="viewMode='compare'">对照</button>
          <button class="seg-btn" :class="{active:viewMode==='three'}" @click="viewMode='three'">三栏</button>
        </div>
        <div class="btn-group">
          <button class="btn btn-xs" @click="navPreview(-1)" :disabled="!hasPrevItem">◀ 上一条</button>
          <button class="btn btn-xs" @click="navPreview(1)" :disabled="!hasNextItem">下一条 ▶</button>
          <button v-if="hasFailedItem" class="btn btn-xs" @click="jumpToFailed" style="color:#ef4444;border-color:#fca5a5;">❌ 失败项</button>
          <button class="btn btn-ghost btn-sm" @click="previewItem=null;sourceHighlight=''"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button>
        </div>
      </div>
    </div>
    <!-- ── 对照模式 ── -->
    <div class="modal-body" v-if="viewMode==='compare'">
      <div class="result-compare">
        <div>
          <div style="font-weight:600;margin-bottom:8px;font-size:13px;display:flex;align-items:center;gap:6px;"><span v-html="app.icons.database" style="width:14px;height:14px;display:inline-flex;color:#ef4444;"></span>原始内容</div>
          <div class="result-panel" style="max-height:calc(90vh - 180px);overflow-y:auto;background:var(--c-surface-alt);padding:16px;border-radius:8px;border:1px solid var(--c-border-light);"><pre style="white-space:pre-wrap;font-size:13px;line-height:1.7;margin:0;font-family:inherit;" v-html="sourceHighlight||showHighlightedSource"></pre></div>
        </div>
        <div>
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;"><span style="font-weight:600;font-size:13px;display:flex;align-items:center;gap:6px;color:#a6accd;"><span v-html="isMarkdownMode?app.icons.file:app.icons.json" style="width:14px;height:14px;display:inline-flex;margin-right:4px;"></span>模型输出-{{outputTypeLabel}}</span><button class="json-copy" @click="copyJsonOutput">复制</button></div>
          <div class="result-panel" style="background:#1e1e2e;max-height:calc(90vh - 180px);overflow-y:auto;padding:16px;border-radius:8px;"><pre v-html="formattedJson" style="font-family:SF Mono,Fira Code,Consolas,monospace;font-size:12px;line-height:1.7;color:#a6accd;margin:0;white-space:pre-wrap;"></pre></div>
        </div>
      </div>
    </div>
    <!-- ── 三栏模式 ── -->
    <div class="result-three" v-if="viewMode==='three'">
      <div class="col-original">
        <div class="col-header"><span class="col-title"><span v-html="app.icons.database" style="width:13px;height:13px;display:inline-flex;"></span>原始内容</span></div>
        <div class="col-scroll" style="font-size:13px;line-height:1.8;color:var(--c-text);white-space:pre-wrap;word-break:break-word;"><span v-html="sourceHighlight||showHighlightedSource"></span></div>
      </div>
      <div class="col-fields">
        <div class="col-header"><span class="col-title"><span v-html="app.icons.robot" style="width:13px;height:13px;display:inline-flex;"></span>{{isMarkdownMode?'输出渲染':'提取字段'}}</span><span style="font-size:10px;color:var(--c-text-muted);margin-left:8px;">{{previewItem.status}}</span><span style="flex:1;"></span><button class="tool-btn" @click="previewEdit=!previewEdit" style="height:22px;font-size:10px;margin-right:4px;"><span v-html="app.icons.edit" style="width:10px;height:10px;"></span>{{previewEdit?'取消':'编辑'}}</button><button v-if="isMarkdownMode&&previewEdit" class="tool-btn" @click="saveResultEdit()" style="height:22px;font-size:10px;"><span v-html="app.icons.check" style="width:10px;height:10px;display:inline-flex;color:var(--c-fg-blue);"></span>保存</button></div>
        <div class="col-scroll">
          <template v-if="isMarkdownMode">
            <div v-if="!previewEdit" class="markdown-body" v-html="renderedMarkdown" style="font-size:13px;line-height:1.8;color:var(--c-text);padding:4px 0;"></div>
            <textarea v-if="previewEdit" :value="previewItem.raw_response" @input="previewItem.raw_response=$event.target.value;formattedJson=escHtml($event.target.value)" style="width:100%;max-width:100%;height:100%;min-height:200px;padding:12px;border:1px solid var(--c-accent);border-radius:6px;font-size:13px;line-height:1.7;background:var(--c-surface);color:var(--c-text);resize:none;font-family:SF Mono,Fira Code,Consolas,monospace;box-sizing:border-box;display:block;"></textarea>
          </template>
          <template v-else v-for="g in previewFieldDefs" :key="g.group||'__flat__'">
            <div v-if="g.group" class="field-group-title">{{g.group}}</div>
            <template v-if="!g.isArray">
              <div v-for="f in g.fields" :key="f.name" class="field-item" @mouseenter="hoverField=f.name" @mouseleave="hoverField=''">
                <span class="field-label">{{f.name}}</span>
                <span v-if="!previewEdit" class="field-value" :class="{expanded:expandedKeys[f.name]}" @click="expandedKeys[f.name]=!expandedKeys[f.name]">{{f.value}}</span>
                <input v-if="previewEdit" :value="previewItem.extracted[f.name]||f.value" @input="previewItem.extracted[f.name]=$event.target.value" @keydown.enter="saveResultEdit()" style="flex:1;padding:4px 8px;border:1px solid var(--c-accent);border-radius:4px;font-size:12.5px;background:var(--c-accent-light);color:var(--c-text);">
                <span v-if="previewItem.confidence&&previewItem.confidence[f.name]" class="field-dot" :style="{background:previewItem.confidence[f.name]>0.7?'#27ae60':previewItem.confidence[f.name]>0.4?'#f39c12':'#e74c3c'}" :title="previewItem.confidence[f.name]>0.7?'高置信度':previewItem.confidence[f.name]>0.4?'中置信度，建议核对':'低置信度，请重点核对'"></span>
                <span @click="highlightInSource(f.value)" v-html="app.icons.search" style="width:14px;height:14px;display:inline-flex;cursor:pointer;flex-shrink:0;transition:all .2s;" :style="{color:activeSearchVal===String(f.value)?'var(--c-accent)':'var(--c-text-muted)',opacity:hoverField===f.name||activeSearchVal===String(f.value)?'1':'.4'}" title="在原文中定位"></span>
              </div>
            </template>
            <template v-if="g.isArray">
              <div v-for="arr in g.arrayItems" :key="g.group+'-'+arr.idx">
                <div class="field-arr-idx">#{{arr.idx}}</div>
                <div v-for="f in arr.fields" :key="f.name" class="field-item" style="padding-left:22px;" @mouseenter="hoverField=f.name" @mouseleave="hoverField=''">
                  <span class="field-label">{{f.name}}</span>
                  <span v-if="!previewEdit" class="field-value" :class="{expanded:expandedKeys[f.name]}" @click="expandedKeys[f.name]=!expandedKeys[f.name]">{{f.value}}</span>
                  <input v-if="previewEdit" :value="previewItem.extracted[f.name]||f.value" @input="previewItem.extracted[f.name]=$event.target.value" @keydown.enter="saveResultEdit()" style="flex:1;padding:4px 8px;border:1px solid var(--c-accent);border-radius:4px;font-size:12.5px;background:var(--c-accent-light);color:var(--c-text);">
                  <span v-if="previewItem.confidence&&previewItem.confidence[f.name]" class="field-dot" :style="{background:previewItem.confidence[f.name]>0.7?'#27ae60':previewItem.confidence[f.name]>0.4?'#f39c12':'#e74c3c'}" :title="previewItem.confidence[f.name]>0.7?'高置信度':previewItem.confidence[f.name]>0.4?'中置信度，建议核对':'低置信度，请重点核对'"></span>
                  <span @click="highlightInSource(f.value)" v-html="app.icons.search" style="width:14px;height:14px;display:inline-flex;cursor:pointer;flex-shrink:0;transition:all .2s;" :style="{color:activeSearchVal===String(f.value)?'var(--c-accent)':'var(--c-text-muted)',opacity:hoverField===f.name||activeSearchVal===String(f.value)?'1':'.4'}" title="在原文中定位"></span>
                </div>
              </div>
            </template>
          </template>
          <div v-if="previewItem.error" style="color:var(--c-danger);font-size:11px;margin-top:8px;">⚠️ {{previewItem.error}}</div>
          <div v-if="pendingReviewId" style="margin-top:12px;padding:12px 14px;border:1px solid #fcd34d;border-radius:8px;background:var(--c-card-warm);display:flex;align-items:center;gap:10px;">
            <span v-html="app.icons.approval" style="width:16px;height:16px;display:inline-flex;color:var(--c-fg-amber);flex-shrink:0;"></span><span style="font-size:12px;font-weight:600;color:var(--c-fg-amber);">待审核</span><span style="flex:1;"></span>
            <button class="tool-btn" @click="doReview('approve')" style="height:28px;font-size:12px;gap:4px;"><span v-html="app.icons.check" style="width:14px;height:14px;display:inline-flex;"></span>通过</button>
            <button class="tool-btn" @click="doReview('reject')" style="height:28px;font-size:12px;color:var(--c-fg-red);gap:4px;"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;"></span>驳回</button>
          </div>
        </div>
      </div>
      <div class="col-json">
        <div class="col-header"><span class="col-title" style="color:#a6accd;"><span v-html="isMarkdownMode?app.icons.file:app.icons.json" style="width:13px;height:13px;display:inline-flex;"></span>模型输出-{{outputTypeLabel}}</span><button class="json-copy" @click="copyJsonOutput">复制</button></div>
        <div class="col-scroll"><pre v-html="formattedJson" style="font-family:SF Mono,Fira Code,Consolas,monospace;font-size:12px;line-height:1.7;margin:0;"></pre></div>
      </div>
    </div>
  </div>
</div>

<!-- ═══════════ Save Toast ═══════════ -->
<div class="save-toast" v-if="saveResult.show" @mouseenter="pauseSaveTimer()" @mouseleave="resumeSaveTimer()">
  <span @click="saveResult.show=false" style="position:absolute;top:10px;right:12px;cursor:pointer;color:var(--c-text-muted);font-size:14px;line-height:1;"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></span>
  <div style="font-size:14px;font-weight:600;margin-bottom:4px;padding-right:20px;">{{saveResult.ok>0?'✅ 落库完成 — '+saveResult.ok+' 条已入库':'⚠️ 未写入任何数据'}}</div>
  <div style="font-size:11px;color:var(--c-text-muted);margin-bottom:4px;line-height:1.5;">
    <template v-if="saveResult.ok>0">
      <span v-if="saveResult.fail>0">{{saveResult.fail}} 条失败 · </span>
      <span v-if="saveResult.skipped>0">{{saveResult.skipped}} 条跳过 · </span>
      目标表 {{saveResult.table||'extract_result_*'}}
    </template>
    <template v-else>{{saveResult.error||'未知错误'}}</template>
  </div>
  <div v-if="saveResult.ok>0&&saveResult.warnings.length>0" style="border-top:1px solid var(--c-border-light);padding-top:6px;margin-bottom:4px;">
    <div v-for="(w,i) in saveResult.warnings.slice(0,3)" :key="i" style="font-size:11px;color:var(--c-fg-amber);line-height:1.5;">⚠️ {{w}}</div>
    <div v-if="saveResult.warnings.length>3" style="font-size:10px;color:var(--c-text-muted);margin-top:2px;">...还有 {{saveResult.warnings.length-3}} 条警告</div>
  </div>
  <div v-if="saveResult.skipped>0" style="margin-top:2px;">
    <a href="javascript:void(0)" @click="retrySaveWithOverwrite" style="font-size:11px;color:var(--c-accent);font-weight:600;">覆盖重试 →</a>
  </div>
  <div class="st-bar" :style="{background:saveResult.ok>0?'#10b981':'#ef4444'}"></div>
</div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onUnmounted, nextTick } from 'vue'
import { useTaskStore } from '../stores/tasks.js'
import { useAppStore } from '../stores/app.js'
import { setAlertTab } from '../router.js'  // v0.96 告警通知并回本模块后，就地跳转不再整页加载
import { escHtml, syntaxHighlight, renderMarkdown } from '../lib/render.js'
// ⛔ 别改回 `import * as echarts from 'echarts'` —— 静态 import 会把 1MB 的 echarts 钉进入口
//    chunk（本页是默认 tab ⇒ 首屏白付），而图表只在「性能」页签里用。见 lib/echarts.js。
import { loadEcharts } from '../lib/echarts.js'
import { useArmConfirm } from '../lib/arm.js'
import TaskOctopus from '../components/TaskOctopus.vue'

const store=useTaskStore();const app=useAppStore()
const { armed, press } = useArmConfirm()
const jumpPage=ref('');const newTaskId=ref('')
const rowHeight=ref(60);let _rowObserver=null
function setupRowObserver(el){if(_rowObserver)_rowObserver.disconnect();_rowObserver=new ResizeObserver(()=>{const th=el.querySelector('thead');const pg=el.querySelector('.pagination');const thH=th?th.offsetHeight:32;const pgH=pg?pg.offsetHeight:0;rowHeight.value=Math.max(40,Math.min(80,Math.floor((el.clientHeight-thH-pgH)/10)))});_rowObserver.observe(el)}
const configs=ref([]);const models=ref([]);const detailTab=ref('results');const resFilter=ref('')
const highlightCard=ref('');const resSelectedIds=ref([]);const resExportOpen=ref(false);const cfgConflictOpen=ref(false)
const failPage=ref(1);const editingTaskName=ref('');const taskNameInput=ref(null)

// ── 新建任务向导 ──
const showCreateTask=ref(false);const wizardStep=ref(0)
const wizValidating=ref(false);const wizShakeField=ref('');const wizNameError=ref('')
const uploadFiles=ref([]);const dragOver=ref(false);const fileInput=ref(null);const folderInput=ref(null)
const docList=ref([]);const pickFileIds=ref([])
const schemaTables=ref([]);const schemaFields=ref([]);const tablePreview=ref(null);const previewLoading=ref(false)
const dirValidate=ref(null)
const crawlSources=ref([]);const crawlSourcesLoaded=ref(false)
const approvedCrawlSources=computed(()=>crawlSources.value.filter(s=>s.status==='approved'&&s.enabled))
function toggleCrawlSource(id){
  if(!Array.isArray(newTask.source.crawl_source_ids))newTask.source.crawl_source_ids=[]
  const i=newTask.source.crawl_source_ids.indexOf(id)
  if(i>=0)newTask.source.crawl_source_ids.splice(i,1);else newTask.source.crawl_source_ids.push(id)
}
function crawlTypeLabel(t){const m={single_page:'单页',list_page:'列表页',api:'API 接口',sitemap:'站点地图'};return m[t]||t||'多页'}
async function loadCrawlSources(){crawlSourcesLoaded.value=false;try{const r=await app.api('/api/v1/crawl/sources');const d=await r.json();crawlSources.value=Array.isArray(d)?d:(d.sources||d.items||[])}catch(e){}crawlSourcesLoaded.value=true}
const sourceTypes=[{v:'db_field',n:'数据库字段'},{v:'file_upload',n:'文件上传'},{v:'server_dir',n:'服务器目录'},{v:'existing_files',n:'已有文件集'},{v:'crawl',n:'公网爬取'}]
const scheduleTypes=[{v:'once',n:'一次执行'},{v:'hourly',n:'每小时整点'},{v:'daily',n:'每天 08:00'},{v:'weekly',n:'每周一 08:00'},{v:'cron',n:'Cron 表达式'}]
const fileIcons={pdf:'📕',docx:'📘',doc:'📘',txt:'📄',md:'📝',xlsx:'📊',xls:'📊',csv:'📊'}
const selectedConfigFields=computed(()=>{if(!newTask.config_id)return[];const c=configs.value.find(x=>x.id===newTask.config_id);return c?.fields||[]})
const newTask=reactive({name:'',config_id:'',model_id:'',source:{type:'db_field',datasource_id:'',table_name:'',field_name:'',where_clause:'',batch_size:100,pk_field:'id',file_ids_str:'',dir_path:'',file_pattern:'*',recursive:false,parse_mode:'local',file_ids:[],crawl_source_id:'',crawl_source_ids:[],concurrency:1,fetch_limit:200,consume_mode:'recrawl'},exec_settings:{call_mode:'async',concurrency:5,timeout:120,max_retries:1,retry_interval:5,datasource_id:'',target_table:'',save_to_db:false,conflict_strategy:'skip',store_source_content:true,schedule_type:'once',schedule_cron:'',schedule_overlap:'skip',priority:5,sampling:{mode:'off',sample_size:10,confidence_max:0}}})

// ── 爬虫 → 提取联动（consume_mode='landing'）──
// 🔴 缺键 = recrawl：与「缺键必须=开」方向相反，老任务一个字节都不改行为
const isLanding=computed(()=>newTask.source.type==='crawl'&&newTask.source.consume_mode==='landing')
const landingSources=computed(()=>(newTask.source.crawl_source_ids||[]).map(id=>approvedCrawlSources.value.find(s=>s.id===id)).filter(Boolean))
// 冲突策略不是 overwrite 的源：老 URL 内容更新后不会重写 ⇒ 提取只发生在首次新增，必须提示
const landingSkipSources=computed(()=>isLanding.value?landingSources.value.filter(s=>((s.output&&s.output.conflict_strategy)||'skip')!=='overwrite'):[])
// 输出不落业务库（none/file）的源根本没得消费 ⇒ 后端会 400，这里先讲清楚是哪几个
const landingNotDbSources=computed(()=>isLanding.value?landingSources.value.filter(s=>((s.output&&s.output.mode)||'db')!=='db'):[])
// 目标表建议值：首选源的落地表名 + _ext（用户可改）
const landingTableSuggestion=computed(()=>{const s=landingSources.value[0];const t=(s&&s.output&&s.output.target_table)||'';return t?t+'_ext':''})
/* 落库数据库下拉：本空间全部数据源（`GET /extraction/datasources`，analyst 可读）。
   🔴 哨兵 `__generated__` 与具体数据源 id 是两件事：前者首次使用才建库，后者是**已经存在**的库。
   拉不到就只剩「自动」两项 —— ⛔ 不静默回退成"随便挑一个库"（写错库比写不了更糟）。 */
const dsOptions=ref([])
const dsPicks=computed(()=>dsOptions.value.filter(d=>!d.is_generated))
async function loadTargetDatasources(){try{const r=await app.api('/api/v1/extraction/datasources',{_silent:true});const j=await r.json();dsOptions.value=Array.isArray(j.items)?j.items:[]}catch(e){dsOptions.value=[]}}
const dsHint=computed(()=>isLanding.value
  ?'自动 = 跟随落地表所在库（同库才能出「总表」视图）。⚠️ 选另一个库 ⇒ 总表视图跳过，写入照常。'
  :'自动 = 优先落「生成数据专用库」（已开通时），否则落空间默认库。')
function dsLabel(id){if(!id)return '自动';if(id==='__generated__')return '生成数据专用库';const d=dsOptions.value.find(x=>x.id===id);return d?(d.name+(d.db_name?' · '+d.db_name:'')):id}
function onSourceTypeChange(){
  if(newTask.source.type!=='crawl'){
    // 换走非爬虫类型 ⇒ 消费方式回落缺省值，⛔ 别把 landing 留给下一次
    newTask.source.consume_mode='recrawl'
    onConsumeModeChange()
  }
}
function onConsumeModeChange(){
  if(isLanding.value){
    // landing 的落库口径是硬约束（消费侧按这些值写入自己的结果表）
    newTask.exec_settings.save_to_db=true
    newTask.exec_settings.conflict_strategy='overwrite'
    newTask.exec_settings.store_source_content=false  // 正文已在采集侧落地表，⛔ 不存第二份
    newTask.exec_settings.schedule_type='once'
    newTask.exec_settings.schedule_cron=''
    if(!newTask.exec_settings.target_table)newTask.exec_settings.target_table=landingTableSuggestion.value
  }else if(newTask.source.type==='crawl'){
    // 切回 recrawl：只还原「由 landing 强制过」的那几项，⛔ 不重置用户自己设的
    newTask.exec_settings.schedule_type='once'
    newTask.exec_settings.schedule_cron=''
  }
}
// ── 深链：/extraction/?crawl_source=<id>&consume=landing（从采集源详情页「配置提取」跳来）──
function consumeHandoffQuery(){
  let qs=''
  try{qs=new URLSearchParams(window.location.search)}catch(e){return}
  const sid=qs.get('crawl_source');const consume=qs.get('consume')
  if(!sid&&!consume)return
  if(sid&&!newTask.source.crawl_source_ids.includes(sid))newTask.source.crawl_source_ids.push(sid)
  if(consume==='landing')newTask.source.consume_mode='landing'
  newTask.source.type='crawl'
  onConsumeModeChange()
  wizardStep.value=0
  showCreateTask.value=true
  if(typeof history!=='undefined'&&history.replaceState){
    // 消费掉 query：刷新/回退时⛔ 别再把用户拽回向导
    const u=new URL(window.location.href);['crawl_source','consume'].forEach(k=>u.searchParams.delete(k))
    history.replaceState({},'',u.pathname+(u.search||'')+(u.hash||''))
  }
}

// ── 结果预览 ──
const previewItem=ref(null);const previewEdit=ref(false);const viewMode=ref('compare');const formattedJson=ref('');const hoverField=ref('');const expandedKeys=ref({})
const sourceHighlight=ref('');const _matchPositions=ref([]);const _matchIndex=ref(-1);const _lastSearchTerm=ref('');const activeSearchVal=ref('')

// ── Log filter ──
const logFilter=reactive({level:'',search:''})
const filteredLogs=computed(()=>{let logs=(store.detail?.logs)||[];if(logFilter.level)logs=logs.filter(l=>(l.level||'').toUpperCase()===logFilter.level.toUpperCase());if(logFilter.search){const q=logFilter.search.toLowerCase();logs=logs.filter(l=>l.msg.toLowerCase().includes(q))}return logs.slice(-200)})

// ── Save Result Toast ──
const saveResult=reactive({show:false,ok:0,fail:0,skipped:0,table:'',error:'',warnings:[],paused:false,_timer:null})

// ── Computed: list ──
const allSelected=computed(()=>store.paged.length>0&&store.paged.every(t=>store.selectedIds.includes(t.id)))
const allResultsSelected=computed(()=>store.results.length>0&&resSelectedIds.value.length===store.results.length)
const pagedFailures=computed(()=>{const f=store.detail?.failure_items||[];const s=(failPage.value-1)*10;return f.slice(s,s+10)})
const failTotalPages=computed(()=>{const f=store.detail?.failure_items||[];return Math.max(1,Math.ceil(f.length/10))})
const filteredResults=computed(()=>{let l=store.results;if(resFilter.value)l=l.filter(r=>r.status===resFilter.value);return l})

// ── Computed: preview ──
const hasPrevItem=computed(()=>{if(!previewItem.value||!store.results.length)return false;const i=store.results.findIndex(x=>x.id===previewItem.value.id);return i>0})
const hasNextItem=computed(()=>{if(!previewItem.value||!store.results.length)return false;const i=store.results.findIndex(x=>x.id===previewItem.value.id);return i<store.results.length-1})

const isMarkdownMode=computed(()=>{
  if(!previewItem.value)return false
  const raw=previewItem.value.raw_response||''
  if(!raw.trim())return false
  try{const p=JSON.parse(raw);if(typeof p==='object'&&p!==null)return false}catch(e){}
  const keys=Object.keys(previewItem.value.extracted||{})
  if(keys.length===1&&keys[0]==='_raw_output')return true
  return !configs.value.find(x=>x.id===store.detail?.config_id&&x.fields&&x.fields.length)
})

const outputTypeLabel=computed(()=>isMarkdownMode.value?'MD':'JSON')

// 消毒在 lib/render.js::renderMarkdown 里（照抄 agent 前端那套双层 + fail-closed）
const renderedMarkdown=computed(()=>{
  if(!isMarkdownMode.value)return''
  return renderMarkdown(previewItem.value?.raw_response||'')
})

const previewFieldDefs=computed(()=>{
  if(!previewItem.value||!store.detail)return[]
  const ext=previewItem.value.extracted||{}
  const cfg=configs.value.find(x=>x.id===store.detail.config_id)
  if(cfg&&cfg.fields&&cfg.fields.length>0){
    const fs=cfg.fields.filter(f=>f.name in ext).map(f=>({name:f.name,label:f.label||f.name,value:ext[f.name]}))
    return[{group:'',fields:fs,isArray:false,arrayItems:[]}]
  }
  let obj=null
  try{const p=JSON.parse(previewItem.value.raw_response||'');if(typeof p==='object'&&p!==null)obj=p}catch(e){}
  if(obj)return buildGroups(obj)
  const keys=Object.keys(ext)
  return[{group:'',fields:keys.map(k=>({name:k,label:snakeLabel(k),value:ext[k]})),isArray:false,arrayItems:[]}]
})

const highlightedSource=computed(()=>{
  if(!previewItem.value)return''
  const src=previewItem.value.source_content||''
  if(!src)return''
  const vals=[]
  previewFieldDefs.value.forEach(g=>{
    function collect(fs){fs.forEach(f=>{if(f.value&&f.value!=='-'&&f.value.length>1)vals.push(f.value)})}
    if(g.fields)collect(g.fields)
    if(g.arrayItems)g.arrayItems.forEach(a=>collect(a.fields))
  })
  const uniq={};vals.forEach(v=>{const s=String(v);if(s.length>1)uniq[s]=true})
  let result=src.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
  Object.keys(uniq).sort((a,b)=>b.length-a.length).forEach(v=>{
    const re=new RegExp(v.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),'gi')
    result=result.replace(re,m=>'<mark class="src-extracted">'+m+'</mark>')
  })
  return result
})

// 🔴 兜底那一支今天是**死的**（highlightedSource 对任何非空 source_content 都返回非空的转义串），
//    但仍然必须转义：它拿的是**用户上传的原文**，谁给 highlightedSource 加一个 early return，
//    兜底立刻变成拿原文喂 v-html 的活口子。成本一行，不留这个"一次编辑之外"的坑。
const showHighlightedSource=computed(()=>highlightedSource.value||(previewItem.value?escHtml(previewItem.value.source_content||''):''))
const speedPerMin=computed(()=>{if(!store.detail||!store.detail.total_duration_ms||store.detail.total_duration_ms<1000)return'-';const n=store.detail.success_count+store.detail.failed_count;return Math.round(n/(store.detail.total_duration_ms/60000))+'/min'})
const currentSpeed=computed(()=>speedPerMin.value)
const etaText=computed(()=>{if(!store.detail||!store.detail.pending_count||!store.detail.avg_duration_ms)return'';const eta=store.detail.pending_count*store.detail.avg_duration_ms;if(eta<60000)return Math.round(eta/1000)+' s';return Math.round(eta/60000)+' min'})

// ── Lifecycle ──
onMounted(async()=>{store.detail=null;store.load();store.loadStats();loadTargetDatasources()
  try{configs.value=await(await app.api('/api/v1/extraction/configs')).json()}catch(e){}
  try{models.value=await(await app.api('/api/v1/extraction/models')).json()}catch(e){}
  // 深链要在源列表到货之后再解析：目标表建议值来自源的 output.target_table
  loadCrawlSources().then(()=>{consumeHandoffQuery();if(isLanding.value&&!newTask.exec_settings.target_table)newTask.exec_settings.target_table=landingTableSuggestion.value})
  // 🔴 这个句柄**必须存下来**：`App.vue` 用 `v-if` 切 tab，本组件在切走时卸载 ——
  //    句柄不存就没法 clear，定时器会一直活着（切回来还会与新的那个并存 ⇒ 重复拉取）。
  _listPoll=setInterval(()=>{if(app.activeTab==='tasks'&&!store.detail){const active=store.list.some(t=>t.status==='running'||t.status==='pending'||t.status==='paused');if(active||!store.list.length){store.load();store.loadStats()}}},2200)})
// 🔴 卸载时必须把**本组件拥有的一切异步生产者**收干净：定时器 + SSE 长连接
//    （`stopPoll()` 原先只有 `backToList()` 在调 ⇒ 点侧栏切走会把 EventSource 留在后台，
//    每访问一次攒一条，永远不关）。
onUnmounted(()=>{
  if(_rowObserver){_rowObserver.disconnect();_rowObserver=null}
  if(_listPoll){clearInterval(_listPoll);_listPoll=null}
  // 图表实例同理：`echarts.init` 在同一个 DOM 上重复调用会**另建一个实例**（并打印警告），
  // 旧实例的事件监听与 ResizeObserver 会一直挂着 —— 原先这里三个实例全裸、无人 dispose。
  // 同一件事的样板在 `SettingsSchedule.vue::_disposeSchedCharts`。
  _disposePerfCharts()
  stopPoll()
})

// ── Methods: list ──
function toggleFilter(s){store.filter.status=store.filter.status===s?'':s;store.page=1;store.load()}
function onSearch(){clearTimeout(window._st);window._st=setTimeout(()=>{store.page=1;store.load()},300)}
function toggleAll(){if(allSelected.value)store.selectedIds=store.selectedIds.filter(id=>!store.paged.some(t=>t.id===id));else store.paged.forEach(t=>{if(!store.selectedIds.includes(t.id))store.selectedIds.push(t.id)})}
function goPage(){const n=Math.min(store.totalPages,Math.max(1,parseInt(jumpPage.value)||1));store.page=n;jumpPage.value='';store.load()}
function cfgName(id){const c=configs.value.find(x=>x.id===id);return c?c.name:id?.slice(0,8)||'—'}
function mdlName(id){const m=models.value.find(x=>x.id===id);return m?m.name:id?.slice(0,8)||'—'}
function failTip(t){if(!t)return'';if(t.status==='failed')return t.last_error||t.error_msg||'任务执行失败';if(t.status==='partial')return '部分完成: '+(t.failed_count||0)+'/'+t.total_count+' 失败';return''}
// `_listPoll` = 列表页的 2200ms 刷新（在 onMounted 里赋值）。它与下面这两个**不是一回事**，
// ⛔ 别折进 `stopPoll()`：那个在 `connectSSE()` 开头就会被调（打开详情时），
// 而列表刷新在详情打开期间本来就靠自己的守卫让路、回到列表还要继续用。
let _poll=null,_sseSource=null,_listPoll=null
// 「性能」页签那三个 echarts 实例（`renderPerf` 建、每次重渲染前先全部 dispose）。
// 与上面几个是同一类东西：**本组件建出来的、必须由本组件收干净**。
let _perfCharts=[]
function _disposePerfCharts(){_perfCharts.forEach(c=>{try{c.dispose()}catch(e){}});_perfCharts=[]}
// 🔴 后端 `GET /progress` 已改成**纯只读**（此前打开 pending/paused 行会静默 run_task）。
// 排队中（pending）的任务要显式续跑，否则打开详情页就永远停在「排队中」——
// 那正是「先 GET 后改」的旧副作用，只是换了个方向。`paused` **不在此列**：
// 它是用户主动暂停的，交还给「继续」按钮（UI 本来就有）。
async function openDetail(id){detailTab.value='results';resFilter.value='';failPage.value=1;store.resPage=1;await store.loadDetail(id);await resumeIfQueued(id);loadResults();connectSSE(id)}
/* ⛔ `@silent-ok` 理由：这里**刻意不弹提示**（与写操作的默认口径相反，写下来免得被当成漏点）——
   这是「打开详情」的**附带**动作，不是用户点的按钮；任务本来就在 pending，失败后 SSE 仍会显示真实状态。
   若在这里弹，正常打开一个刚创建（还没被调度器领走）的任务也会冒一条错。 */
async function resumeIfQueued(id){try{if(!store.detail||store.detail.status!=='pending')return;await app.api('/api/v1/extraction/tasks/'+id+'/resume',{method:'POST'});await store.loadDetail(id)}catch(e){}}
function stopPoll(){if(_poll){clearInterval(_poll);_poll=null}if(_sseSource){_sseSource.close();_sseSource=null}}
function backToList(){stopPoll();store.detail=null;resFilter.value='';editingTaskName.value='';store.resPage=1;store.load()}
/* 成功后不弹：`loadDetail` 会立刻重取，状态标签/进度条就是结果。失败必须弹。 */
async function resumeFromCheckpoint(){if(!store.detail)return;try{await store.resume(store.detail.id);await store.loadDetail(store.detail.id);loadResults();connectSSE(store.detail.id)}catch(e){app.t('恢复失败: '+(e.message||''),'error')}}
async function retryAndReload(){if(!store.detail)return;try{await store.retryFailed(store.detail.id);await store.loadDetail(store.detail.id);loadResults();connectSSE(store.detail.id)}catch(e){}}
function startEditTaskName(){editingTaskName.value=store.detail.name;setTimeout(()=>{if(taskNameInput.value)taskNameInput.value.focus()},50)}
/* 乐观更新（先改本地名再发请求）⇒ 失败必须**改回原名 + 说一句**，否则屏幕上是个没存进去的名字。 */
async function saveTaskName(){const nm=(editingTaskName.value||'').trim();if(!nm||nm===store.detail.name){editingTaskName.value='';return};const before=store.detail.name;store.detail.name=nm;editingTaskName.value='';try{await app.api('/api/v1/extraction/tasks/'+store.detail.id,{method:'PUT',body:{name:nm}});store.load()}catch(e){store.detail.name=before;app.t(e.message||'重命名失败','error')}}
/* 两击武装：首击只点亮（红底 + 「确认删除」），二击才真删；4s 无第二击自动撤防。 */
function confirmDelete(t){if(!press('row'+t.id))return;store.remove(t.id)}
/* 批量逐条成败：部分失败必须说出来。全成功不弹（列表已刷新）。 */
async function batchDelete(){if(!press('batch'))return;let ok=0,fail=0,first='';for(const id of store.selectedIds){try{await app.api('/api/v1/extraction/tasks/'+id,{method:'DELETE'});ok++}catch(e){fail++;if(!first)first=e.message||'删除失败'}};store.selectedIds=[];store.load();if(fail)app.t(`删除 ${ok} 个，${fail} 个失败（${first}）`,ok?'warning':'error')}
/* 导出失败必须弹：拿不到文件时浏览器毫无反应，静默 = 「点了没用」。逐条导出、逐条成败。 */
async function batchExport(){let ok=0,fail=0,first='';for(const id of store.selectedIds){try{const r=await app.api('/api/v1/extraction/tasks/'+id+'/export',{method:'POST',body:{format:'xlsx'}});const b=await r.blob();downloadBlob(b,id+'.xlsx');ok++}catch(e){fail++;if(!first)first=e.message||'导出失败'}};if(fail)app.t(`导出 ${ok} 个，${fail} 个失败（${first}）`,ok?'warning':'error')}
function cloneTask(t){
  newTask.name=(t.name||'')+' (副本)';newTask.config_id=t.config_id;newTask.model_id=t.model_id
  newTask.source=JSON.parse(JSON.stringify(t.source||{}))
  // 旧单源任务（crawl_source_id）迁移为数组形态，多选勾选不丢
  if(newTask.source.type==='crawl'){
    if(!Array.isArray(newTask.source.crawl_source_ids)&&(newTask.source.crawl_source_id||'').trim())newTask.source.crawl_source_ids=[newTask.source.crawl_source_id]
    if(!Array.isArray(newTask.source.crawl_source_ids))newTask.source.crawl_source_ids=[]
    if(!newTask.source.concurrency)newTask.source.concurrency=1
  }
  wizardStep.value=0;showCreateTask.value=true
}
function goConfigs(cid){store.filter.config_id=cid;store.page=1;store.load()}
function openCreateWizard(type){showCreateTask.value=true;wizardStep.value=0;resetWizValidation();newTask.source.type=type;loadSchema()}
function onTaskOctopusSelect(method){const m={database:'db_field',file:'file_upload',server:'server_dir'};openCreateWizard(m[method]||'file_upload')}
function stagePct(st){const t=store.detail;if(!t||!t.total_count)return 0;const done=t.success_count+t.failed_count;if(st==='read')return 100;if(st==='call')return t.total_count>0?Math.round(done/t.total_count*100):0;if(st==='parse')return done>0?Math.round(t.success_count/done*100):0;if(st==='save')return t.status==='completed'||t.status==='partial'?100:0;return 0}
/* 原来是「先发请求、成功与否都关下拉」。失败必须弹并且**不关**（关掉看着像已生效，实际这条设置没落库）。 */
/* 🔴 改落库库**只**改 `exec_settings.datasource_id`（PUT 白名单键 `exec_settings` 整块收）。
   失败必须回滚下拉：不回滚 ⇒ 界面显示"已切到 B 库"、实际还在 A 库 ⇒ 下次落库落错地方还查不出原因。
   ⚠️ 联动任务切到落地表所在库**之外**的库 ⇒ 总表视图会被跳过（同库才能 JOIN），写入照常。 */
async function setTargetDatasource(v){const before=store.detail.exec_settings.datasource_id||'';if(v===before)return;store.detail.exec_settings.datasource_id=v;try{await app.api("/api/v1/extraction/tasks/"+store.detail.id,{method:"PUT",body:{exec_settings:store.detail.exec_settings}})}catch(e){store.detail.exec_settings.datasource_id=before;app.t(e.message||"设置落库数据库失败","error")}}
function todayStamp(){const d=new Date();return ''+d.getFullYear()+String(d.getMonth()+1).padStart(2,'0')+String(d.getDate()).padStart(2,'0')}
function autoTableName(e){const tk=e&&e.result_table_token;return tk?('extract_result_'+todayStamp()+'_'+tk):'extract_result_*'}
async function setTargetTable(v){
  const before=store.detail.exec_settings.target_table||''
  const nv=(v||'').trim()
  if(nv===before)return
  store.detail.exec_settings.target_table=nv
  try{await app.api('/api/v1/extraction/tasks/'+store.detail.id,{method:'PUT',body:{exec_settings:store.detail.exec_settings}})}
  catch(e){store.detail.exec_settings.target_table=before;app.t(e.message||"设置目标表失败","error")}
}
async function setStoreSourceContent(v){
  const before=!!store.detail.exec_settings.store_source_content
  if(v===before)return
  store.detail.exec_settings.store_source_content=v
  try{await app.api("/api/v1/extraction/tasks/"+store.detail.id,{method:"PUT",body:{exec_settings:store.detail.exec_settings}})}
  catch(e){store.detail.exec_settings.store_source_content=before;app.t(e.message||"设置原文入库失败","error")}
}
function toggleStoreSource(){setStoreSourceContent(!store.detail.exec_settings.store_source_content)}
async function setConflictStrategy(s){const before=store.detail.exec_settings.conflict_strategy;store.detail.exec_settings.conflict_strategy=s;try{await app.api("/api/v1/extraction/tasks/"+store.detail.id,{method:"PUT",body:{exec_settings:store.detail.exec_settings}});cfgConflictOpen.value=false}catch(e){store.detail.exec_settings.conflict_strategy=before;app.t(e.message||"设置冲突策略失败","error")}}
function toggleAllResults(){if(resSelectedIds.value.length===store.results.length)resSelectedIds.value=[];else resSelectedIds.value=store.results.map(r=>r.id)}
/* 全选要**翻页拉全量 id**（不只这一屏）⇒ 中途失败必须说：静默失败会得到一个「看着像全选、其实少了一截」的集合，
   后面无论落库还是导出都按这个残缺集合走。 */
async function selectAllResults(v){if(!v){resSelectedIds.value=[];return};const allIds=[];let p=1;const total=store.resTotal;try{while(allIds.length<total){const r=await app.api('/api/v1/extraction/tasks/'+store.detail.id+'/results?offset='+((p-1)*10)+'&limit=10',{_silent:true});const j=await r.json();const items=j.results||j||[];allIds.push(...items.map(x=>x.id));if(items.length<10)break;p++};resSelectedIds.value=allIds}catch(e){resSelectedIds.value=allIds.length?allIds:[];app.t(`全选未完成（已取 ${allIds.length}/${total} 条）：`+(e.message||''),'error')}}
/* ⛔ `@no-toast-ok` 理由：落库结果走 `showSaveResult(...)` **内联面板**（成功/失败两个分支都调它），
   面板列在结果表上方；toast 会把「哪几条落失败了」这条信息压成一句话。 */
async function saveOneToDb(r){try{await app.api('/api/v1/extraction/tasks/'+store.detail.id+'/results/'+r.id,{method:'POST',body:{saved_to_db:true}});r.saved_to_db=true;showSaveResult(true,1,0,'',[])}catch(e){const msg=e.message||'';showSaveResult(false,0,0,'',e.status?'HTTP '+e.status+': '+msg:msg)}}
/* ⛔ `@no-toast-ok` 理由：同 `saveOneToDb` —— 逐条累计后由 `showSaveResult(...)` 一次性报
   成功数/失败数/跳过数，`j.table` 指向新建的表名。这句「几成几败」toast 装不下。 */
async function batchSaveToDb(){try{const ids=resSelectedIds.value.slice();const selected=store.results.filter(r=>ids.indexOf(r.id)>=0);const unsaved=selected.filter(r=>r.status==='success'&&!r.saved_to_db);if(unsaved.length===0){
    /* 逐类点名：能落库的只有 status==='success' 且未落库的条目（见后端 save_results_to_db）。
       ⛔ 别再回一句「无落库条件」—— 用户选了 5 条一条没动，必须知道是待审校还是已落库。 */
    const sel=selected,nDone=sel.filter(r=>r.saved_to_db).length
    const nRev=sel.filter(r=>!r.saved_to_db&&r.status==='pending_review').length
    const nFail=sel.filter(r=>!r.saved_to_db&&r.status!=='success'&&r.status!=='pending_review').length
    const parts=[];if(nDone)parts.push(nDone+' 条已落库');if(nRev)parts.push(nRev+' 条待人工确认（到「数据审校」通过后才落库）');if(nFail)parts.push(nFail+' 条提取未成功，无可落库数据')
    showSaveResult(false,0,nFail,'',parts.join('；')||'所选条目没有可落库的数据');return}const warnings=[];selected.forEach(r=>{if(r.status==='failed')warnings.push(r.source_ref+': '+(r.error||'失败'));else if(r.status==='pending_review'&&r.error)warnings.push(r.source_ref+': '+r.error)});const r=await app.api('/api/v1/extraction/tasks/'+store.detail.id+'/save',{method:'POST',body:{result_ids:ids}});const j=await r.json();const ok=j.saved||0,fail=j.failed||0;const skipped=unsaved.length-ok;/* 🔴 后端的 `detail` 是**精确原因**（「3 条已落库」「1 条待确认」），
    此前被一句「所有条目已存在」盖掉 —— 那句话只对「冲突策略=跳过 且目标表里有同 source_ref」成立，
    对「其实早就落过库」是**误报**，还会把用户往「覆盖重试」上引（白跑一趟）。先信后端，拿不到才回落。 */
  const errMsg=ok===0?(j.detail||(skipped>0?'目标表里已有这些条目（冲突策略=跳过已有），要更新请用「覆盖已有」重试':'')):'';/* 🔴 只在真落了才标记（ok>0）：ok===0 时全部标成已落库 ⇒ 用户重选也再落不了，看着像「落过了」。 */
  if(ok>0)store.results.forEach(r=>{if(ids.indexOf(r.id)>=0&&unsaved.some(x=>x.id===r.id))r.saved_to_db=true});if(errMsg)showSaveResult(false,0,fail,j.table||'',errMsg,skipped);else showSaveResult(true,ok,fail,j.table||'',warnings,skipped)}catch(e){const msg=e.message||'';showSaveResult(false,0,0,'',e.status?'HTTP '+e.status+': '+msg:msg)}}
/* 导出失败必须弹（拿不到文件时浏览器毫无反应）且**不关**导出下拉。 */
async function exportResults(fmt){try{const r=await app.api("/api/v1/extraction/tasks/"+store.detail.id+"/export",{method:"POST",body:{format:fmt}});if(fmt==="json"){const d=await r.json();downloadBlob(JSON.stringify(d.results,null,2),store.detail.id+".json","application/json")}else{const b=await r.blob();downloadBlob(b,store.detail.id+"."+fmt)}resExportOpen.value=false}catch(e){app.t(e.message||"导出失败","error")}}

// ── 向导方法 ──
function resetWizValidation(){wizValidating.value=false;wizShakeField.value='';wizNameError.value=''}
function shakeField(f){wizValidating.value=true;wizShakeField.value=f;setTimeout(()=>wizShakeField.value='',400)}
function goWizardStep(n){if(n<=wizardStep.value){wizardStep.value=n;return}wizValidating.value=true;for(let s=0;s<n;s++){const err=validateWizardStep(s);if(err){shakeField(err.field);return}}wizardStep.value=n}
function validateWizardStep(s){
  if(s===0){if(!(newTask.name||'').trim()){wizNameError.value='请输入任务名称';return{field:'name'}}if(newTask.source.type==='db_field'){if(!newTask.source.table_name)return{field:'table_name'};if(!newTask.source.field_name)return{field:'field_name'}}if(newTask.source.type==='file_upload'){const done=uploadFiles.value.filter(x=>x.status==='done');if(done.length===0)return{field:'upload_files'}}if(newTask.source.type==='server_dir'){if(!newTask.source.dir_path)return{field:'dir_path'}}if(newTask.source.type==='existing_files'){if(pickFileIds.value.length===0)return{field:'pick_files'}}if(newTask.source.type==='crawl'){if(!(newTask.source.crawl_source_ids||[]).length)return{field:'crawl_source_ids'}}}
  if(s===1){if(!newTask.config_id)return{field:'config_id'}}
  if(s===2){if(!newTask.model_id)return{field:'model_id'}}
  if(s===3){if(!newTask.exec_settings.call_mode)return{field:'call_mode'};if(newTask.exec_settings.sampling.mode==='sample'&&(!newTask.exec_settings.sampling.sample_size||newTask.exec_settings.sampling.sample_size<1))return{field:'sample_size'};if(newTask.exec_settings.sampling.mode==='sample'&&newTask.exec_settings.sampling.confidence_max>1)return{field:'confidence_max'}}
  return null
}
async function doCreateTask(){
  wizValidating.value=true;for(let s=0;s<4;s++){const err=validateWizardStep(s);if(err){shakeField(err.field);return}}
  try{
    const b=JSON.parse(JSON.stringify(newTask));b.source.file_ids_str=''
    if(b.source.type==='file_upload')b.source.file_ids=uploadFiles.value.filter(x=>x.status==='done'&&x.doc_id).map(x=>x.doc_id)
    if(b.source.type==='existing_files')b.source.file_ids=pickFileIds.value
    if(b.source.type!=='crawl')delete b.source.consume_mode  // ⛔ 非爬虫源别带这个键
    if(b.source.consume_mode==='landing'){
      // 提交前兜一遍 landing 的硬约束：界面上的隐藏/只读控件拦不住脚本或被改过的草稿
      b.exec_settings.save_to_db=true;b.exec_settings.conflict_strategy='overwrite'
      b.exec_settings.store_source_content=false
      b.exec_settings.schedule_type='once';b.exec_settings.schedule_cron=''  // 空串≠不传，⛔ 后端会按 cron 校验
    }
    const r=await app.api('/api/v1/extraction/tasks',{method:'POST',body:b});const j=await r.json()
    if(j.status==='ok'||j.id){
      newTaskId.value=j.id;showCreateTask.value=false;store.load();store.loadStats()
      // landing 任务不会当场跑（否则会把落地表历史全量提取一遍）⇒ 如实告诉用户它在等事件
      if(j.waiting_trigger)app.t('任务已创建：等采集源产生真·新增行后自动运行','info')
      setTimeout(()=>openDetail(j.id),500)
    }
  }catch(e){app.t('创建失败: '+(e.message||''),'error')}
}

// ── Schema ──
async function loadSchema(){schemaTables.value=[];try{const ds=newTask.source.datasource_id;const q=ds?('?datasource_id='+encodeURIComponent(ds)):'';const r=await app.api('/api/v1/schema'+q);const d=await r.json();schemaTables.value=d.tables||[]}catch(e){}}
/* 🔴 换源库 ⇒ 表名/字段/预览全部作废：同名的表在另一个库里可能根本不存在，
   留着旧选择会让"创建"直接写到一个不存在的表上（读源时 0 条、不报错）。 */
function onSourceDsChange(){newTask.source.table_name='';newTask.source.field_name='';schemaFields.value=[];tablePreview.value=null;loadSchema()}
const srcDsHint=computed(()=>{const id=newTask.source.datasource_id;if(!id)return '读取的是空间默认库（与改动前一致）。';const d=dsOptions.value.find(x=>x.id===id);if(!d)return '';return d.db_name?('从「'+d.name+'」的库 '+d.db_name+' 读取。'):'该数据源是实例级（未指定库名），表清单会为空 —— 请先在数据源管理里给它指定库名。'})
function onTableChange(){schemaFields.value=[];tablePreview.value=null;const t=schemaTables.value.find(x=>x.name===newTask.source.table_name);if(t){const tt=['TEXT','VARCHAR','CHAR','CLOB','LONGTEXT','MEDIUMTEXT','TINYTEXT','NVARCHAR','NCHAR','NTEXT','STRING'];schemaFields.value=(t.columns||[]).filter(c=>{const ty=(c.type||'').toUpperCase();return tt.some(tx=>ty.indexOf(tx)>=0)})}newTask.source.field_name=''}
async function previewTableData(){const tn=newTask.source.table_name;if(!tn)return;previewLoading.value=true;tablePreview.value=null;try{const ds=newTask.source.datasource_id;const q=ds?('?datasource_id='+encodeURIComponent(ds)):'';const r=await app.api('/api/v1/schema/preview/'+encodeURIComponent(tn)+q);const d=await r.json();d.col_names=(d.columns||[]).map(c=>c.name).join(', ');tablePreview.value=d}catch(e){app.t(e.message||'预览失败','error')}previewLoading.value=false}

// ── File upload ──
function pickFile(){if(fileInput.value)fileInput.value.click()}
async function pickFolder(){if(window.showDirectoryPicker){try{const handles=[];async function scan(dir){try{const it=dir.values();let r;while(!(r=(await it.next())).done){const h=r.value;if(h.kind==='file')handles.push(h);else if(h.kind==='directory')await scan(h)}}catch(e){}}const dirHandle=await window.showDirectoryPicker();await scan(dirHandle);if(handles.length===0){app.t('文件夹内没有支持的文件类型','warning');return}await addFolderFiles(handles)}catch(e){if(e.name==='AbortError')return}}else{folderInput.value.click()}}
function handleFolder(e){const files=e.target.files;if(!files||files.length===0)return;const allowed=['pdf','docx','doc','txt','md','xlsx','xls','csv'];const list=Array.from(files);list.forEach(f=>addFile(f));e.target.value=''}
async function addFolderFiles(handles){newTask.source.parse_mode='cloud';const files=[];for(let i=0;i<handles.length;i++){const f=await handles[i].getFile();if(f.size>20*1024*1024)continue;files.push(f)}files.forEach(f=>addFile(f))}
function addFile(f){const ext=(f.name||'').split('.').pop().toLowerCase();const allowed=['pdf','docx','doc','txt','md','xlsx','xls','csv'];if(allowed.indexOf(ext)<0)return;if(f.size>20*1024*1024)return;uploadFiles.value.push({name:f.name,size:f.size,status:'uploading',doc_id:'',file:f});uploadOne(f,uploadFiles.value[uploadFiles.value.length-1])}
function handleFiles(e){addFiles(Array.from(e.target.files||[]));e.target.value=''}
function handleDrop(e){dragOver.value=false;addFiles(Array.from(e.dataTransfer.files||[]))}
function addFiles(files){files.forEach(f=>{const ext=(f.name||'').split('.').pop().toLowerCase();const allowed=['pdf','docx','doc','txt','md','xlsx','xls','csv'];if(allowed.indexOf(ext)<0){app.t('不支持: '+f.name,'warning');return}if(f.size>20*1024*1024){app.t(f.name+' 超20MB','warning');return}if(uploadFiles.value.length>=100){app.t('最多100个','warning');return}uploadFiles.value.push({name:f.name,size:f.size,status:'uploading',doc_id:'',file:f});uploadOne(f,uploadFiles.value[uploadFiles.value.length-1])})}
/* ⛔ `@no-toast-ok` 理由：同 `DagView.uploadOne` —— 逐文件上传，失败落在那行的 ✗ 状态位上。 */
async function uploadOne(f,item){try{const fd=new FormData();fd.append('files',f);const r=await app.api('/api/v1/docs/upload',{method:'POST',body:fd});const j=await r.json();const first=(j.results||[])[0];if(first&&first.id){item.doc_id=first.id;item.status='done'}else{item.status='error';item.error='上传失败'}}catch(e){item.status='error';item.error=e.message||'上传失败'}}
/* ⛔ `@no-toast-ok` 理由：校验结果写进 `dirValidate.value`，模板把它直接渲染在输入框下面
   （绿 `✅ 匹配 N 个文件` + 取样文件名 / 红 `dirValidate.error`）⇒ 回执就在被打断的那一处。
   注意这条**不弹 error 是对的**：目录配错时用户要的是「改成什么」，不是一句失败通知。 */
async function validateDir(){const dp=newTask.source.dir_path;if(!dp){app.t('请输入目录路径','warning');return}try{const r=await app.api('/api/v1/extraction/tasks/_validate_dir',{method:'POST',body:{dir_path:dp,file_pattern:newTask.source.file_pattern,recursive:newTask.source.recursive}});dirValidate.value=await r.json()}catch(e){dirValidate.value={valid:false,error:e.message||'验证失败'}}}
function formatSize(n){if(!n)return'0B';if(n<1024)return n+'B';if(n<1048576)return (n/1024).toFixed(1)+'KB';return (n/1048576).toFixed(1)+'MB'}
/* 「选择已有文件」弹窗里的列表是用户点开后**要据以选择**的 ⇒ 取不到必须说（空列表会被读成「没有文件」）。 */
async function loadDocList(){try{const r=await app.api('/api/v1/docs');docList.value=await r.json()}catch(e){app.t(e.message||'文件列表加载失败','error')}}
function togglePickFile(id){const i=pickFileIds.value.indexOf(id);if(i>=0)pickFileIds.value.splice(i,1);else pickFileIds.value.push(id)}
function tabIcon(dt){const m={results:app.icons.table,failures:app.icons.alert,perf:app.icons.chart,logs:app.icons.log};return m[dt]||""}
function tabLabel(dt){const m={results:"结果预览",failures:"失败记录",perf:"性能分析",logs:"执行日志"};return m[dt]||dt}
async function goResPage(p){store.resPage=p;await loadResults()}
async function loadResults(){if(!store.detail)return;const offset=Math.max(0,(store.resPage-1)*10);let u='/api/v1/extraction/tasks/'+store.detail.id+'/results?offset='+offset+'&limit=10';if(resFilter.value)u+='&status='+resFilter.value;try{const r=await app.api(u);const j=await r.json();const data=j.results||(Array.isArray(j)?j:[]);store.results.length=0;store.results.push(...data);store.resTotal=j.total||(Array.isArray(j)?j.length:0)}catch(e){}}
function connectSSE(id){
  stopPoll()
  // B3：SSE 同源自动带 httpOnly cookie，URL 不再传 token
  _sseSource=new EventSource('/api/v1/extraction/tasks/'+id+'/progress')
  _sseSource.onmessage=function(ev){
    try{
      const d=JSON.parse(ev.data)
      if(d.stage==='progress'){
        if(store.detail){store.detail.success_count=d.data.success;store.detail.failed_count=d.data.failed;store.detail.progress_pct=d.data.pct}
      }else if(d.stage==='done'){stopPoll();store.loadDetail(id).then(()=>loadResults())}
      else if(d.stage==='error'){stopPoll()}
    }catch(e){}
  }
  _sseSource.onerror=function(){stopPoll();_poll=setInterval(function(){store.loadDetail(id).then(()=>loadResults())},3000)}
}
function scrollLogToBottom(){setTimeout(()=>{const el=document.querySelector(".log-console");if(el)el.scrollTop=el.scrollHeight},100)}
function downloadLogs(){const logs=(store.detail?.logs)||[];const text=logs.map(l=>l.time+' ['+l.level+'] '+l.msg).join('\n');const b=new Blob([text],{type:'text/plain'});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='task_'+store.detail.id+'.log';a.click()}
function showRawOutput(f){app.t((f.raw_response||'').slice(0,200),'warning')}
function avgConf(r){const c=r.confidence||{};const v=Object.values(c).filter(x=>typeof x==='number');return v.length?v.reduce((a,b)=>a+b,0)/v.length:0}
function renderPerf(){setTimeout(async()=>{const rs=store.results;if(!rs.length)return
  // 先 await 再查 DOM：`await` 之后组件可能已经卸载，元素随之消失 ⇒ 那三个 `getElementById`
  // 必须放到 await **之后**（放在之前的话，拿到的可能是即将被摘掉的元素）。
  let echarts;try{echarts=await loadEcharts()}catch(e){return}   // 图表是装饰性的，拉不到就静默不出图
  const durBins=[0,0,0,0,0];rs.forEach(r=>{const d=r.duration_ms||0;if(d<500)durBins[0]++;else if(d<1000)durBins[1]++;else if(d<30000)durBins[2]++;else if(d<60000)durBins[3]++;else durBins[4]++});const fails={};rs.filter(r=>r.status==='failed').forEach(r=>{const k=r.error||'未知';fails[k]=(fails[k]||0)+1});const trendData=rs.slice(-50).map((r,i)=>[i,r.duration_ms||0]);_disposePerfCharts();const el=document.getElementById('chart-duration');if(el){const c=echarts.init(el);_perfCharts.push(c);c.setOption({tooltip:{trigger:'axis'},xAxis:{data:['0-500ms','0.5-1s','1-30s','30s-1m','>1m'],axisLabel:{fontSize:10}},yAxis:{axisLabel:{fontSize:10}},series:[{type:'bar',data:durBins,itemStyle:{color:'#6366f1'}}],grid:{top:10,left:40,right:10,bottom:30}});const el2=document.getElementById('chart-failure');if(el2){const c2=echarts.init(el2);_perfCharts.push(c2);c2.setOption({tooltip:{trigger:'item'},series:[{type:'pie',radius:['40%','70%'],data:Object.entries(fails).map(e=>({name:e[0].slice(0,20),value:e[1]})),label:{fontSize:10}}],grid:{top:10}})}const el3=document.getElementById('chart-trend');if(el3&&trendData.length>1){const c3=echarts.init(el3);_perfCharts.push(c3);c3.setOption({tooltip:{trigger:'axis'},xAxis:{axisLabel:{fontSize:10}},yAxis:{axisLabel:{fontSize:10}},series:[{type:'line',data:trendData.map(d=>d[1]),smooth:true,itemStyle:{color:'#10b981'}}],grid:{top:10,left:50,right:20,bottom:28}})}}},300)}

// ── Methods: preview ──
function previewResult(r){
  previewItem.value=r;previewEdit.value=false;sourceHighlight.value='';_matchPositions.value=[];_matchIndex.value=-1;_lastSearchTerm.value='';activeSearchVal.value=''
  formatJsonOutput(r)
  const ext=r.extracted||{};const isRaw=Object.keys(ext).length===1&&ext._raw_output
  if(isRaw){try{const obj=JSON.parse(r.raw_response||'');if(obj&&typeof obj==='object')initExtracted(obj)}catch(e){}}
}

function initExtracted(obj){
  if(!obj||!previewItem.value)return
  Object.keys(obj).forEach(tk=>{
    const v=obj[tk]
    if(v&&typeof v==='object'&&!Array.isArray(v)){
      Object.keys(v).forEach(sk=>{
        const sv=v[sk]
        if(Array.isArray(sv)){sv.forEach(it=>{if(it&&typeof it==='object')Object.keys(it).forEach(fk=>{previewItem.value.extracted[fk]=fmtVal(it[fk])})})}
        else if(sv&&typeof sv==='object'){Object.keys(sv).forEach(fk=>{previewItem.value.extracted[fk]=fmtVal(sv[fk])})}
        else{previewItem.value.extracted[sk]=fmtVal(sv)}
      })
    }else if(Array.isArray(v)){
      v.forEach(it=>{if(it&&typeof it==='object')Object.keys(it).forEach(fk=>{previewItem.value.extracted[fk]=fmtVal(it[fk])})})
    }else{previewItem.value.extracted[tk]=fmtVal(v)}
  })
}

function formatJsonOutput(r){
  const raw=(r&&r.raw_response)||(previewItem.value&&previewItem.value.raw_response)||''
  try{const obj=JSON.parse(raw);formattedJson.value=syntaxHighlight(JSON.stringify(obj,null,2))}catch(e){formattedJson.value=escHtml(raw)||'<span style="color:#676e95">// 无模型输出</span>'}
}

// syntaxHighlight / escHtml 已搬到 lib/render.js —— 这两个函数原先在本文件与
// ReviewDeskView.vue 里各有一份逐字相同的副本（bug 也逐字相同）。别再往这里抄回来。

function highlightInSource(val){
  if(!val||!previewItem.value)return
  const text=previewItem.value.source_content||''
  if(val!==_lastSearchTerm.value){
    _matchPositions.value=[];_matchIndex.value=-1;_lastSearchTerm.value=val;activeSearchVal.value=val
    const re=new RegExp(val.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),'gi');let m
    while((m=re.exec(text))!==null)_matchPositions.value.push({idx:m.index,len:m[0].length})
  }
  if(_matchPositions.value.length===0){sourceHighlight.value='';return}
  _matchIndex.value=(_matchIndex.value+1)%_matchPositions.value.length
  const cur=_matchPositions.value[_matchIndex.value]
  const before=text.slice(0,cur.idx).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
  const match=text.slice(cur.idx,cur.idx+cur.len).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
  const after=text.slice(cur.idx+cur.len).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
  sourceHighlight.value=before+'<mark style="background:var(--c-mark-bg);border-radius:2px;padding:1px 2px;">'+match+'</mark>'+after
  nextTick(()=>{const el=document.querySelector('.col-original mark,.result-panel mark');if(el)el.scrollIntoView({behavior:'smooth',block:'center'})})
}

const hasFailedItem=computed(()=>store.results.some(x=>x.status==='failed'))
const pendingReviewId=computed(()=>{if(!previewItem.value||!store.detail)return null;return previewItem.value._reviewId||null})
/* 成功后不弹：`_reviewId` 清空后待审标记就消失了，卡片本身是回执。失败必须弹（并**保留待审标记**）。 */
async function doReview(action){if(!pendingReviewId.value)return;try{await app.api('/api/v1/review/records/'+pendingReviewId.value,{method:'PUT',body:{action:action}});previewItem.value._reviewId=null}catch(e){app.t(e.message||(action==='approve'?'通过失败':'驳回失败'),'error')}}
function jumpToFailed(){const f=store.results.find(x=>x.status==='failed');if(f)previewItem.value=f}
function navPreview(dir){
  if(!previewItem.value||!store.results.length)return
  const i=store.results.findIndex(x=>x.id===previewItem.value.id);const j=i+dir
  if(j>=0&&j<store.results.length){previewItem.value=store.results[j];formatJsonOutput(store.results[j])}
  sourceHighlight.value='';_matchPositions.value=[];_matchIndex.value=-1;_lastSearchTerm.value=''
}

async function saveResultEdit(){
  const p=previewItem.value;if(!p||!store.detail)return
  if(!isMarkdownMode.value)syncJsonFromExtracted();else formattedJson.value=escHtml(p.raw_response||'')
  /* ⚠️ 两条调用**必须分行**：留痕那条要打调用点标记，而标记是**按行**认的 ——
     挤回一行会把同行的主写 PUT 一起豁免掉，主写从此可以静默失败。 */
  try{
    await app.api('/api/v1/extraction/tasks/'+store.detail.id+'/results/'+p.id,{method:'POST',body:{extracted:p.extracted,raw_response:p.raw_response,status:'success',saved_to_db:false}})
    p.status='success';p.saved_to_db=false;previewEdit.value=false;if(detailTab.value==='results')store.loadDetail(store.detail.id)
    app.api('/api/v1/review/logs',{method:'POST',body:{action:'correct',target:p.source_ref||p.id,detail:'修正提取字段'}},{_silent:true}).catch(()=>{})   // @silent-ok 理由：纯留痕请求，结果不在屏上体现（`_silent` 已压掉忙碌条）
  }catch(e){app.t(e.message||'保存修正失败','error')}  // 失败不退出编辑态：改了一半的内容还在。
}

function syncJsonFromExtracted(){
  if(!previewItem.value)return
  const ext=previewItem.value.extracted||{};const raw=previewItem.value.raw_response||''
  try{const obj=JSON.parse(raw);if(!obj||typeof obj!=='object')return;deepMerge(obj,ext);previewItem.value.raw_response=JSON.stringify(obj);formattedJson.value=syntaxHighlight(JSON.stringify(obj,null,2))}catch(e){}
}

function deepMerge(target,ext){
  if(!target||typeof target!=='object')return
  Object.keys(target).forEach(k=>{
    const v=target[k]
    if(v&&typeof v==='object'&&!Array.isArray(v))deepMerge(v,ext)
    else if(Array.isArray(v))v.forEach(it=>deepMerge(it,ext))
    else{if(ext[k]!==undefined)target[k]=ext[k]}
  })
}

function copyJsonOutput(){
  const raw=previewItem.value&&previewItem.value.raw_response||''
  if(!raw){app.t('无内容可复制','warning');return}
  try{navigator.clipboard.writeText(JSON.stringify(JSON.parse(raw),null,2))}catch(e){navigator.clipboard.writeText(raw)}
  app.t('已复制','success')
}

function batchExportResults(){const selected=store.results.filter(r=>resSelectedIds.value.indexOf(r.id)>=0);downloadBlob(JSON.stringify(selected,null,2),'results_selected.json','application/json')}
function downloadBlob(data,filename,type){
  const b=new Blob([data],{type:type||'application/octet-stream'})
  const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download=filename;a.click()
}

// ── Methods: helpers ──
function fmtVal(v){if(v===null||v===undefined)return'-';if(typeof v==='string')return v;return String(v)}
function snakeLabel(k){return String(k).replace(/_/g,' ')}

function buildGroups(obj){
  if(!obj||typeof obj!=='object')return[]
  const groups=[]
  Object.keys(obj).forEach(tk=>{
    const v=obj[tk]
    if(v&&typeof v==='object'&&!Array.isArray(v)){
      Object.keys(v).forEach(sk=>{
        const sv=v[sk],g={group:sk,fields:[],isArray:false,arrayItems:[]}
        if(Array.isArray(sv)){g.isArray=true;g.arrayItems=sv.map((it,idx)=>({idx:idx+1,fields:objFields(it)}))}
        else if(sv&&typeof sv==='object')g.fields=objFields(sv)
        else g.fields=[{name:sk,label:snakeLabel(sk),value:fmtVal(sv)}]
        groups.push(g)
      })
    }else if(Array.isArray(v)){
      groups.push({group:tk,isArray:true,fields:[],arrayItems:v.map((it,idx)=>({idx:idx+1,fields:objFields(it)}))})
    }else{
      groups.push({group:tk,fields:[{name:tk,label:snakeLabel(tk),value:fmtVal(v)}],isArray:false,arrayItems:[]})
    }
  })
  return groups
}

function objFields(it){
  if(!it||typeof it!=='object')return[{name:'value',label:'value',value:fmtVal(it)}]
  return Object.keys(it).map(fk=>({name:fk,label:snakeLabel(fk),value:fmtVal(it[fk])}))
}

// ── Methods: save toast ──
function showSaveResult(ok,total,fail,table,warnings,skipped){
  const list=Array.isArray(warnings)?warnings:(warnings?[warnings]:[])
  saveResult.show=true;saveResult.ok=ok?total:0;saveResult.fail=fail;saveResult.skipped=skipped||0;saveResult.table=table;saveResult.warnings=list
  saveResult.error=typeof warnings==='string'?warnings:''
  /* 🔴 这句写死过：「未保存任何数据，可能已全部落库或不满足落库条件」。它把
     **待人工确认**（抽样闸门在等「数据审校」）、**提取失败**、**真·已落库**三种完全不同的
     原因糊成一句 —— 用户据此以为落库功能坏了，实际一条都没坏。现在按拿得到的事实分档，
     真拿不到才回落原话（「判不了」要说成判不了，⛔ 不许猜一个最像的）。 */
  if(saveResult.ok===0&&!saveResult.error){
    if(saveResult.fail>0)saveResult.error=saveResult.fail+' 条提取失败（见下方明细）'
    else if(list.length)saveResult.error=list[0]+(list.length>1?' 等 '+list.length+' 条':'')
    else if(saveResult.skipped>0)saveResult.error=saveResult.skipped+' 条数据已在目标表中（要更新请用「覆盖已有」重试）'
  }
  if(saveResult.ok===0&&!saveResult.error)saveResult.error='未保存任何数据，可能已全部落库或不满足落库条件'
  clearTimeout(saveResult._timer);saveResult._timer=setTimeout(()=>{saveResult.show=false},8000)
}

function pauseSaveTimer(){clearTimeout(saveResult._timer)}
function resumeSaveTimer(){saveResult._timer=setTimeout(()=>{saveResult.show=false},3000)}

async function retrySaveWithOverwrite(){
  saveResult.show=false;if(!store.detail)return
  const orig=store.detail.exec_settings.conflict_strategy;store.detail.exec_settings.conflict_strategy='overwrite'
  /* 这一次 PUT 失败**绝不能继续**：`batchSaveToDb` 会拿着旧策略跑，用户点的是「覆盖已有」
     却得到同一句「所有条目已存在」，而错误被吞掉、无从解释。 */
  try{await app.api('/api/v1/extraction/tasks/'+store.detail.id,{method:'PUT',body:{exec_settings:store.detail.exec_settings}})}catch(e){store.detail.exec_settings.conflict_strategy=orig;app.t('切换「覆盖已有」失败：'+(e.message||''),'error');return}
  await batchSaveToDb()
  store.detail.exec_settings.conflict_strategy=orig
  /* 回填失败 ⇒ 库里留着临时的 overwrite（**下次落库会静默覆盖已有数据**，是实质破坏）⇒ 必须说。 */
  try{await app.api('/api/v1/extraction/tasks/'+store.detail.id,{method:'PUT',body:{exec_settings:store.detail.exec_settings}})}catch(e){app.t('冲突策略没能改回「'+(orig||'默认')+'」，请到任务设置里确认：'+(e.message||''),'warning')}
}
</script>
<style scoped>
thead th { text-align: center !important; }
</style>
