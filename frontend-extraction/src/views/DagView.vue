<template>
  <div class="main-header"><div><h2>任务链</h2><p>编排多节点 DAG 流水线，支持多模型串联、条件分流、投票择优</p></div>
    <button class="btn btn-primary" @click="openDagCreate()">＋ 新建任务链</button>
  </div>
  <div class="main-body">
    <template v-if="!detailTask">
    <div class="stat-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:16px;">
      <div class="stat-card" style="background:linear-gradient(135deg,#f8fafc,#eef2f6);border-left:4px solid #3b82f6;"><div class="stat-val" style="color:#2563eb;">{{dagTasks.length}}</div><div class="stat-lbl">总任务链</div></div>
      <div class="stat-card" style="background:linear-gradient(135deg,#eff6ff,#dbeafe);border-left:4px solid #10b981;"><div class="stat-val" style="color:#059669;">{{dagTasks.filter(t=>t.status==='running').length}}</div><div class="stat-lbl">运行中</div></div>
      <div class="stat-card" style="background:linear-gradient(135deg,#fefafa,#fef0f0);border-left:4px solid #fca5a5;"><div class="stat-val" style="color:#dc2626;">{{dagTasks.filter(t=>t.status==='failed'||t.status==='partial').length}}</div><div class="stat-lbl">异常</div></div>
      <div class="stat-card" style="background:linear-gradient(135deg,#f5fdf9,#e6f9f0);border-left:4px solid #6ee7b7;"><div class="stat-val" style="color:#059669;">{{dagTasks.filter(t=>t.status==='completed').length}}</div><div class="stat-lbl">已完成</div></div>
    </div>
    <div class="card" style="margin-bottom:8px;" v-if="hasChainData"><div class="card-toolbar">
      <select class="form-select" v-model="chainFilter.status" @change="chainPage=1" style="width:110px;"><option value="">全部状态</option><option value="pending">待执行</option><option value="running">运行中</option><option value="completed">完成</option><option value="failed">失败</option><option value="partial">部分</option></select>
      <div style="position:relative;flex:1;max-width:200px;"><input class="form-input" v-model="chainFilter.search" @input="chainPage=1" placeholder="搜索任务名称..." style="padding-left:28px;"><span v-html="app.icons.search" style="position:absolute;left:8px;top:50%;transform:translateY(-50%);color:var(--c-text-muted);"></span></div>
      <div style="flex:1;"></div>
      <button class="btn btn-sm" :class="armed==='batch'?'arm-on':'hover-red'" v-if="chainSelectedIds.length" @click="batchDeleteChain"><template v-if="armed==='batch'">确认删除 {{chainSelectedIds.length}}</template><template v-else><span v-html="app.icons.trash" style="width:13px;height:13px;display:inline-flex;align-items:center;flex-shrink:0;margin-right:5px;"></span>删除({{chainSelectedIds.length}})</template></button>
      <button class="btn btn-sm" v-if="chainSelectedIds.length" @click="batchExportChain"><span v-html="app.icons.export" style="width:13px;height:13px;display:inline-flex;align-items:center;flex-shrink:0;margin-right:5px;"></span>导出({{chainSelectedIds.length}})</button>
    </div></div>
    <div class="card fill" style="overflow:hidden;" v-if="hasChainData" :ref="(el)=>{if(el)setupDagRowObserver(el)}">
      <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table>
        <thead><tr style="text-align:center"><th style="width:32px;"><input type="checkbox" @change="toggleAllChain" :checked="chainAllSelected"></th><th style="width:300px;">任务名称</th><th>数据源</th><th>DAG策略</th><th style="width:100px;">状态</th><th style="width:50px;">并发</th><th style="width:50px;">优先级</th><th style="width:165px;">进度</th><th>平均耗时</th><th style="width:60px;">调度</th><th style="width:50px;">落库</th><th>创建时间</th><th style="width:140px;">操作</th></tr></thead>
        <tbody>
          <tr v-for="t in filteredDagTasks" :key="t.id" :style="'height:'+dagRowHeight+'px;'+(t.status==='cancelled'?'opacity:.5':'')">
            <td><input type="checkbox" :value="t.id" v-model="chainSelectedIds"></td>
            <td style="font-weight:500;font-size:12px;"><a href="javascript:void(0)" @click="openTaskDetail(t.id)" style="color:var(--c-accent);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;word-break:break-all;" :title="t.name">{{t.name}}</a></td>
            <td style="font-size:11px;color:var(--c-text-secondary);max-width:110px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="chainSLabel(t.source)">{{chainSLabel(t.source)}}</td>
            <td style="font-size:11px;"><a v-if="t.exec_settings&&t.exec_settings.policy_id" href="javascript:void(0)" @click="goEditFlow(t.exec_settings.policy_id)" style="color:var(--c-accent);">{{dagPolicyName(t.exec_settings.policy_id)}}</a><span v-else style="color:var(--c-text-muted);">—</span></td>
            <td><span class="tag" :class="'tag-'+t.status">{{stLabel(t.status)}}</span></td>
            <td style="text-align:center;font-size:11px;" :style="{color:(t.actual_concurrency||0)>0&&t.actual_concurrency<(t.exec_settings&&t.exec_settings.concurrency||5)?'#f59e0b':'var(--c-text-secondary)'}">{{(t.actual_concurrency||0)>0?t.actual_concurrency:(t.exec_settings&&t.exec_settings.concurrency||5)}}</td>
            <td style="text-align:center;font-size:11px;font-weight:500;" :style="{color:(t.exec_settings&&t.exec_settings.priority||5)>=7?'#ef4444':(t.exec_settings&&t.exec_settings.priority||5)<=3?'#6b7280':''}">{{t.exec_settings&&t.exec_settings.priority||5}}</td>
            <td style="width:165px;"><div class="progress" style="width:100%;"><div class="progress-bar" :class="t.status==='completed'?'success':t.status==='failed'?'danger':t.status==='running'?'running':'pending'" :style="{width:(t.progress_pct||0)+'%'}"></div></div><div style="font-size:10px;color:#6b7280;">{{t.success_count||0}}/{{t.total_count||0}}</div></td>
            <td style="font-size:11px;color:var(--c-text-secondary);">{{t.avg_duration_ms?t.avg_duration_ms>=1000?(t.avg_duration_ms/1000).toFixed(1)+' s':t.avg_duration_ms.toFixed(0)+' ms':'-'}}</td>
            <td style="font-size:14px;">{{chainSchLabel(t)}}</td>
            <td style="text-align:center;"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;" :style="{background:(t.saved_count||0)>0?'#10b981':'#d1d5db'}"></span></td>
            <td style="font-size:11px;color:var(--c-text-muted);">{{(t.created_at||'').slice(0,19)}}</td>
            <td><div class="btn-group">
              <button class="btn btn-xs btn-icon hover-blue" @click="openTaskDetail(t.id)" title="查看详情" v-html="app.icons.eye"></button>
              <button class="btn btn-xs btn-icon hover-purple" @click="cloneChainTask(t)" title="复制" v-html="app.icons.copy"></button>
              <button class="btn btn-xs btn-icon" @click="deleteTask(t.id)" :class="armed==='row'+t.id?'arm-on':'hover-red'" :title="armed==='row'+t.id?'再点一次确认删除':'删除'"><span v-if="armed==='row'+t.id" class="arm-txt">确认删除</span><span v-else v-html="app.icons.trash"></span></button>
            </div></td>
          </tr>
        </tbody></table></div>
      <div class="pagination" v-if="chainTotalPages>1" style="margin-top:auto;">
        <span style="font-size:12px;color:var(--c-text-muted);margin-right:16px;">共 {{chainTotal}} 条</span>
        <button :disabled="chainPage<=1" @click="chainPage--" style="border-radius:6px;">◀ 上一页</button>
        <span style="padding:4px 12px;border-radius:6px;font-weight:600;" :style="{background:chainPage>0?'linear-gradient(135deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa)':'',color:chainPage>0?'#fff':''}">第 {{chainPage}} 页</span>
        <span style="color:var(--c-text-muted);">/ 共 {{chainTotalPages}} 页</span>
        <button :disabled="chainPage>=chainTotalPages" @click="chainPage++" style="border-radius:6px;">下一页 ▶</button>
        <span style="margin-left:12px;font-size:11px;color:var(--c-text-muted);">跳至</span>
        <input v-model="chainJumpPage" @keyup.enter="chainJumpGo" style="width:40px;padding:2px 6px;border:1px solid var(--c-border);border-radius:4px;text-align:center;font-size:12px;" placeholder=""><span style="font-size:11px;color:var(--c-text-muted);margin-left:2px;">页</span>
      </div>
    </div>
    <div v-if="!hasChainData" style="flex:1;display:flex;align-items:center;justify-content:center;">
      <task-chain-octopus @new-chain="openDagCreate()" @data-flow="app.activeTab='dagflow';app._autoCreateFlow=true"></task-chain-octopus>
    </div>
    </template>

    <!-- ═══ 任务链详情 ═══ -->
    <template v-if="detailTask">
      <div class="main-header">
        <div style="display:flex;align-items:center;gap:12px;">
          <button class="btn btn-sm" @click="closeDetail" :style="{borderColor:detailTask.status==='completed'?'#10b981':detailTask.status==='failed'?'#ef4444':detailTask.status==='running'?'#3b82f6':detailTask.status==='partial'?'#f59e0b':'#8b5cf6',background:detailTask.status==='completed'?'#ecfdf5':detailTask.status==='failed'?'#fef2f2':detailTask.status==='running'?'#eff6ff':detailTask.status==='partial'?'#fff7ed':'#f5f3ff',color:detailTask.status==='completed'?'#059669':detailTask.status==='failed'?'#dc2626':detailTask.status==='running'?'#2563eb':detailTask.status==='partial'?'#d97706':'#7c3aed'}">← 返回</button>
          <h2 style="margin:0;font-size:18px;">{{detailTask.name}}</h2>
          <span class="tag" :class="'tag-'+detailTask.status">{{stLabel(detailTask.status)}}</span>
          <span v-if="detailTask.status==='running'" style="font-size:11px;color:#3b82f6">🟢 实时</span>
        </div>
        <div class="btn-group">
          <button v-if="detailTask.status==='running'" class="tool-btn tool-btn-primary" @click="chainCtrl('pause')">⏸ 暂停</button>
          <button v-if="detailTask.status==='paused'||detailTask.status==='partial'||detailTask.status==='failed'" class="tool-btn tool-btn-primary" @click="chainCtrl('resume')">▶ 继续</button>
          <button v-if="detailTask.status==='running'" class="tool-btn tool-btn-primary" @click="chainCtrl('cancel')">✕ 取消</button>
          <button v-if="detailTask.status==='partial'||detailTask.status==='failed'" class="tool-btn tool-btn-primary" @click="chainCtrl('retry')">↻ 重试失败</button>
        </div>
      </div>
      <div class="main-body" style="overflow-y:auto">
        <div v-if="detailTask.cursor&&detailTask.cursor.last_idx>0&&(detailTask.status==='failed'||detailTask.status==='paused'||detailTask.status==='cancelled')" class="banner banner-warn" style="margin-bottom:8px;">💾 断点续传: 第 {{detailTask.cursor.last_idx+1}}/{{detailTask.total_count}} 条 <button class="btn btn-sm btn-primary" @click="chainCtrl('resume')" style="margin-left:auto;">▶ 从断点继续</button></div>
        <div class="stat-grid" style="grid-template-columns:repeat(5,1fr);">
          <div class="stat-card" @click="chainDetailTab='results';chainResFilter='';chainResPage=1;loadChainResults()" style="background:linear-gradient(135deg,#f8fafc,#eef2f6);box-shadow:0 4px 16px -4px rgba(100,116,139,.15);border-left:4px solid #94a3b8;cursor:pointer;"><div class="stat-val">{{detailTask.total_count||0}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#94a3b8;margin-right:6px;vertical-align:middle;"></span>总数</div></div>
          <div class="stat-card" @click="chainDetailTab='results';chainResFilter='success';chainResPage=1;loadChainResults()" style="background:linear-gradient(135deg,#f5fdf9,#e6f9f0,#d1f5e3);box-shadow:0 8px 24px -4px rgba(16,185,129,.25);border-left:4px solid #6ee7b7;cursor:pointer;"><div class="stat-val" style="color:#10b981;">{{detailTask.success_count||0}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#10b981;margin-right:6px;vertical-align:middle;"></span>成功</div></div>
          <div class="stat-card" @click="chainDetailTab='results';chainResFilter='failed';chainResPage=1;loadChainResults()" style="background:linear-gradient(135deg,#fefafa,#fef0f0,#fdd5d5);box-shadow:0 8px 24px -4px rgba(239,68,68,.2);border-left:4px solid #fca5a5;cursor:pointer;" :class="{'failed-pulse':detailTask.failed_count>0}"><div class="stat-val" style="color:#dc2626;">{{detailTask.failed_count||0}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#ef4444;margin-right:6px;vertical-align:middle;"></span>失败</div></div>
          <div class="stat-card" style="background:linear-gradient(135deg,#f5f3ff,#ede9fe,#ddd6fe);box-shadow:0 8px 24px -4px rgba(139,92,246,.2);border-left:4px solid #a78bfa;"><div class="stat-val" style="color:#7c3aed;">{{detailTask.pending_count||0}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#8b5cf6;margin-right:6px;vertical-align:middle;"></span>待处理</div></div>
          <div class="stat-card" style="background:linear-gradient(135deg,#fffcf5,#fef6e0,#fde9b0);box-shadow:0 8px 24px -4px rgba(234,179,8,.2);border-left:4px solid #fcd34d;"><div style="display:grid;grid-template-columns:1fr 1fr;gap:4px 8px;height:100%;"><div style="text-align:center;font-size:12px;">{{fmtMs(detailTask.avg_duration_ms)}}</div><div style="text-align:center;font-size:12px;">{{fmtMs(detailTask.total_duration_ms)}}</div><div style="text-align:center;font-size:9px;color:var(--c-text-muted);">单条平均</div><div style="text-align:center;font-size:9px;color:var(--c-text-muted);">总耗时</div></div></div>
        </div>
        <!-- 总进度 -->
        <div class="card" style="margin-bottom:8px"><div class="card-body" style="padding:12px 20px;">
          <div style="font-weight:600;font-size:12px;margin-bottom:8px;">执行进度</div>
          <div style="margin-bottom:8px;"><div class="progress" style="height:10px;" :style="{overflow:detailTask.progress_pct>=100?'visible':'hidden'}"><div class="progress-bar" :class="detailTask.status==='completed'?'success':'running'" :style="{width:(detailTask.progress_pct||0)+'%'}"></div></div><div style="font-size:10px;color:var(--c-text-muted);margin-top:2px;">{{detailTask.success_count+detailTask.failed_count}}/{{detailTask.total_count}} · {{detailTask.progress_pct||0}}%</div></div>
        </div></div>
        <!-- Tabs -->
        <div class="card fill" style="overflow:hidden;flex:1">
          <div style="display:flex;border-bottom:1px solid var(--c-border)">
            <div v-for="dt in ['results','failures','logs']" :key="dt" @click="chainDetailTab=dt;if(dt==='logs')scrollLog()" style="padding:10px 18px;cursor:pointer;font-size:12px;font-weight:500;" :style="{color:chainDetailTab===dt?'var(--c-accent)':'var(--c-text-secondary)',borderBottom:chainDetailTab===dt?'2px solid var(--c-accent)':'2px solid transparent'}">{{dt==='results'?'结果':dt==='failures'?'失败记录':'日志'}}<span v-if="dt==='failures'&&(detailTask.failure_items||[]).length>0" style="color:var(--c-danger);margin-left:4px;">({{(detailTask.failure_items||[]).length}})</span></div>
          </div>
          <div style="flex:1;min-height:0;overflow-y:auto;padding:12px 16px;">
            <div v-if="chainDetailTab==='results'">
              <div class="btn-group" style="margin-bottom:8px">
                <button class="btn btn-xs" :style="{background:chainResFilter===''?'var(--c-accent-light)':''}" @click="chainResFilter='';chainResPage=1;loadChainResults()">全部</button>
                <button class="btn btn-xs" :style="{background:chainResFilter==='success'?'var(--c-accent-light)':''}" @click="chainResFilter='success';chainResPage=1;loadChainResults()">成功</button>
                <button class="btn btn-xs" :style="{background:chainResFilter==='failed'?'var(--c-accent-light)':''}" @click="chainResFilter='failed';chainResPage=1;loadChainResults()">失败</button>
              </div>
              <div v-if="chainResults.length" class="table-wrap" style="max-height:calc(100vh - 520px);overflow-y:auto;"><table>
                <thead><tr><th>序号</th><th>数据源</th><th style="min-width:160px;">提取结果</th><th>置信度</th><th>耗时</th></tr></thead>
                <tbody><tr v-for="r in chainResults" :key="r.id" style="height:32px;"><td style="font-size:11px;">{{(r.index||0)+1}}</td><td style="font-size:11px;max-width:120px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="r.source_ref">{{r.source_ref}}</td><td style="max-width:200px;"><div v-if="r.status==='success'" style="font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"><span v-for="(v,k,i) in (r.extracted||{})" :key="k"><span style="color:var(--c-text-muted);">{{k}}:</span>{{v}}<span v-if="i<Object.keys(r.extracted||{}).length-1">, </span></span></div><span v-else style="color:var(--c-danger);font-size:10px;">{{r.error||'失败'}}</span></td><td><span style="font-size:11px;font-weight:600;" :style="{color:(avgConf(r)>0.7?'#10b981':avgConf(r)>0.4?'#f59e0b':'#ef4444')}">{{avgConf(r)>0?Math.round(avgConf(r)*100)+'%':'-'}}</span></td><td style="font-size:11px;">{{r.duration_ms?r.duration_ms.toFixed(0)+'ms':'-'}}</td></tr></tbody>
              </table></div>
              <div v-else style="text-align:center;padding:20px;color:var(--c-text-muted);">暂无结果</div>
              <div v-if="chainResTotal>10" style="margin-top:6px;display:flex;align-items:center;gap:8px;font-size:11px;">
                <button :disabled="chainResPage<=1" @click="chainResPage--;loadChainResults()">◀</button>
                <span>{{chainResPage}}/{{Math.ceil(chainResTotal/10)}}</span>
                <button :disabled="chainResPage>=Math.ceil(chainResTotal/10)" @click="chainResPage++;loadChainResults()">▶</button>
              </div>
            </div>
            <div v-if="chainDetailTab==='failures'">
              <div v-if="(detailTask.failure_items||[]).length>0"><div v-for="(f,i) in pagedChainFailures" :key="i" style="padding:6px 0;border-bottom:1px solid var(--c-border-light);font-size:11px;"><span style="color:var(--c-text-muted);">{{i+1}}.</span> <span>{{f.source_ref}}</span> <span style="color:var(--c-danger);">— {{f.error}}</span></div>
                <div v-if="failTotalPages>1" style="margin-top:6px;display:flex;align-items:center;gap:8px;"><button :disabled="chainFailPage<=1" @click="chainFailPage--">◀</button><span style="font-size:11px;">{{chainFailPage}}/{{failTotalPages}}</span><button :disabled="chainFailPage>=failTotalPages" @click="chainFailPage++">▶</button></div></div>
              <div v-else style="text-align:center;padding:20px;color:var(--c-text-muted);">无失败记录</div>
            </div>
            <div v-if="chainDetailTab==='logs'">
              <div class="log-console"><div v-for="(l,i) in chainLogs" :key="i" :class="'log-'+((l.level||'').toUpperCase())">{{l.time}} [{{l.level}}] {{l.msg}}</div><div v-if="!chainLogs.length" style="color:var(--c-text-muted);text-align:center;padding:20px;">暂无日志</div></div>
            </div>
          </div>
        </div>
      </div>
    </template>
  </div>
  <!-- 任务链创建抽屉 -->
  <div v-if="dagCreateOpen" style="position:fixed;inset:0;z-index:1000;display:flex;">
    <div @click="dagCreateOpen=false" style="position:absolute;inset:0;background:rgba(15,23,42,.2);backdrop-filter:blur(2px);"></div>
    <div style="position:absolute;right:0;top:0;bottom:0;width:min(720px,100vw);background:var(--c-surface);box-shadow:-8px 0 32px rgba(0,0,0,.12);display:flex;flex-direction:column;">
      <div style="display:flex;align-items:center;justify-content:space-between;padding:18px 24px;border-bottom:1px solid var(--c-border-light);flex-shrink:0;">
        <h3 style="font-size:15px;font-weight:700;margin:0;"><span v-html="app.icons.link" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>新建任务链</h3>
        <button class="btn btn-ghost btn-sm" @click="dagCreateOpen=false" style="font-size:16px;width:32px;height:32px;padding:0;"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button>
      </div>
      <div style="flex:1;overflow-y:auto;padding:20px 24px;display:flex;flex-direction:column;gap:16px;">
        <div style="border:1px solid var(--c-border);border-radius:10px;padding:14px 16px;background:#fff;">
          <div style="font-size:12px;font-weight:700;margin-bottom:12px;">基本信息与执行设置</div>
          <div class="form-row"><div class="form-group"><label style="font-size:11px;">任务名称 <span style="color:var(--c-danger);">*</span></label><input class="form-input" :class="{'input-invalid pulse-error':dagCreateNameErr}" v-model="dagCreateName" @input="dagCreateNameErr=false" style="font-size:13px;" placeholder="例：多模型提取+投票择优"></div><div class="form-group"><label style="font-size:11px;">编排模板 <span style="color:var(--c-danger);">*</span></label><select class="form-select" :class="{'input-invalid pulse-error':dagCreatePolicyErr}" v-model="dagCreatePolicyId" @change="dagCreatePolicyErr=false;calcPrevFit(dagCreatePolicyId)" style="font-size:12px;"><option value="">选择...</option><option v-for="p in dagFlows" :value="p.id">{{p.name}} ({{(p.config?.dag_nodes||[]).length||0}}节点 {{(p.config?.dag_edges||[]).length||0}}连线)</option></select></div></div>
          <div style="margin-top:10px;padding-top:10px;border-top:1px solid var(--c-border-light);">
            <div class="form-group"><label style="font-size:11px;">数据源类型</label><select class="form-select" v-model="dagCreateSourceType" style="font-size:12px;"><option value="file_upload">文件上传</option><option value="server_dir">服务器目录</option><option value="db_field">数据库字段</option></select></div>
            <template v-if="dagCreateSourceType==='file_upload'">
              <div class="form-group"><label style="font-size:11px;">解析方式</label>
                <div style="display:flex;align-items:center;gap:12px;">
                  <div style="display:flex;background:var(--c-border-light);border-radius:8px;padding:2px;">
                    <div @click="dagCreateParseMode='local'" :style="{padding:'6px 16px',borderRadius:'6px',fontSize:'12px',fontWeight:500,cursor:'pointer',transition:'all .15s',background:dagCreateParseMode==='local'?'var(--c-accent)':'transparent',color:dagCreateParseMode==='local'?'#fff':'var(--c-text-muted)'}">本地解析</div>
                    <div @click="dagCreateParseMode='cloud'" :style="{padding:'6px 16px',borderRadius:'6px',fontSize:'12px',fontWeight:500,cursor:'pointer',transition:'all .15s',background:dagCreateParseMode==='cloud'?'var(--c-accent)':'transparent',color:dagCreateParseMode==='cloud'?'#fff':'var(--c-text-muted)'}">云端解析</div>
                  </div>
                  <span style="font-size:11px;color:var(--c-text-muted);">{{dagCreateParseMode==='local'?'文件先在本地进行解析处理，适用于大文件或敏感数据场景':'文件直接上传至服务端进行解析处理'}}</span>
                </div>
              </div>
              <div class="form-group" :class="{'input-invalid pulse-error':dagCreateSourceErr}" style="padding:8px;border-radius:6px;border:1px solid transparent;"><label style="font-size:11px;">上传文件 <span style="color:var(--c-danger);">*</span>（20MB/个，文件夹总大小 500MB，单个或批量上传）</label>
                <div style="display:flex;gap:10px;" @change="dagCreateSourceErr=false">
                  <div class="upload-zone" :class="{drag:dragOver}" :style="{flex:1}" @dragover.prevent="dragOver=true" @dragleave.prevent="dragOver=false" @drop.prevent="handleDrop" @click.stop="pickFile">
                    <div style="font-size:24px;margin-bottom:4px;">📄</div><div style="font-size:12px;font-weight:500;">选择文件</div><div style="font-size:10px;color:var(--c-text-muted);">PDF/DOCX/TXT/MD/XLSX/CSV</div>
                    <input type="file" ref="fileInput" multiple @change="handleFiles" style="display:none;" accept=".pdf,.docx,.doc,.txt,.md,.xlsx,.xls,.csv">
                  </div>
                  <div class="upload-zone" :style="{flex:1}" @click.stop="pickFolder">
                    <div style="font-size:24px;margin-bottom:4px;"><span v-html="app.icons.folderOpen" style="width:24px;height:24px;display:inline-flex;color:var(--c-accent);"></span></div><div style="font-size:12px;font-weight:500;">选择文件夹</div><div style="font-size:10px;color:var(--c-text-muted);">整个文件夹上传</div>
                    <input type="file" ref="folderInput" webkitdirectory @change="handleFolder" style="display:none;">
                  </div>
                </div>
              </div>
              <div v-if="uploadFiles.length>0"><div v-for="(f,i) in uploadFiles" :key="i" class="file-item">
                <span>{{fileIcons[f.name.split('.').pop().toLowerCase()]||'📎'}}</span><span style="flex:1;">{{f.name}}</span><span style="font-size:10px;color:var(--c-text-muted);">{{formatSize(f.size)}}</span>
                <span v-if="f.status==='uploading'" style="color:var(--c-info);">上传中...</span>
                <span v-else-if="f.status==='done'" style="color:var(--c-success);font-size:10px;">{{f.doc_id.slice(0,8)}} ✅</span>
                <span v-else-if="f.status==='error'" style="color:var(--c-danger);font-size:10px;">{{f.error}}</span>
                <span class="remove" @click="uploadFiles.splice(i,1)">✕</span>
              </div></div>
            </template>
            <div class="form-group" v-if="dagCreateSourceType==='server_dir'"><label style="font-size:11px;">服务器目录路径 <span style="color:var(--c-danger);">*</span></label><input class="form-input" :class="{'input-invalid pulse-error':dagCreateSourceErr}" v-model="dagCreateDirPath" @input="dagCreateSourceErr=false" placeholder="/data/extract/" style="font-size:13px;"></div>
            <div class="form-group" v-if="dagCreateSourceType==='db_field'"><label style="font-size:11px;">表名 <span style="color:var(--c-danger);">*</span></label><input class="form-input" :class="{'input-invalid pulse-error':dagCreateSourceErr}" v-model="dagCreateTableName" @input="dagCreateSourceErr=false" placeholder="table_name" style="font-size:13px;"></div>
            <div class="form-row" style="margin-top:10px;"><div class="form-group"><label style="font-size:11px;">优先级</label><select class="form-select" v-model.number="dagCreatePriority" style="font-size:12px;"><option :value="1">1-最低</option><option :value="3">3-低</option><option :value="5">5-普通</option><option :value="7">7-高</option><option :value="9">9-紧急</option></select></div><div class="form-group"><label style="font-size:11px;">并发数</label><input class="form-input" type="number" v-model.number="dagCreateConcurrency" min="1" max="20" style="font-size:13px;"></div></div>
          </div>
        </div>
        <div v-if="dagCreatePolicyId" style="border:1px solid var(--c-border);border-radius:10px;padding:12px 14px;background:#fff;">
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">
            <span style="font-size:12px;font-weight:700;">🔀 编排预览 · {{(dagFlows.find(x=>x.id===dagCreatePolicyId)||{}).name||''}}</span>
            <button class="btn btn-xs" @click="dagCreateOpen=false;app.activeTab='dagflow';editDagFlow(dagCreatePolicyId)" style="display:flex;align-items:center;gap:3px;border:1px solid var(--c-border);background:#fff;color:var(--c-accent);"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="margin-right:3px;flex-shrink:0;"><path d="M18 13v6a2 2 0 01-2 2H5a2 2 0 01-2-2V8a2 2 0 012-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>编辑模板</button>
          </div>
          <div v-if="dagPrevFit" style="border:1px solid var(--c-border-light);border-radius:8px;overflow:hidden;background:#f8fafc;position:relative;height:240px;" @wheel.prevent="dagCreatePrevZoom=Math.max(0.3,Math.min(2.5,(dagCreatePrevZoom||1)+($event.deltaY>0?-0.1:0.1)))">
            <div :style="{transform:'scale('+(dagCreatePrevZoom||1)+')',transformOrigin:'center center',position:'absolute',inset:0}">
              <svg width="640" height="220" style="position:absolute;top:10px;left:0;pointer-events:none;z-index:1;">
                <g :transform="'translate('+(320-dagPrevFit.cx*dagPrevFit.s)+','+(110-dagPrevFit.cy*dagPrevFit.s)+') scale('+dagPrevFit.s+')'">
                  <line v-for="e in dagPrevFit.edges" :key="'pv'+e.from+e.to" :x1="(dagPrevFit.nodes.find(nn=>nn.id===e.from)||{}).x||0" :y1="(dagPrevFit.nodes.find(nn=>nn.id===e.from)||{}).y||0" :x2="(dagPrevFit.nodes.find(nn=>nn.id===e.to)||{}).x||0" :y2="(dagPrevFit.nodes.find(nn=>nn.id===e.to)||{}).y||0" stroke="#cbd5e1" stroke-width="1.5"/>
                </g>
              </svg>
              <div v-for="n in dagPrevFit.nodes" :key="'pv'+n.id" :style="{position:'absolute',left:(320+(n.x-dagPrevFit.cx)*dagPrevFit.s-55)+'px',top:(110+(n.y-dagPrevFit.cy)*dagPrevFit.s-14)+'px',pointerEvents:'none',zIndex:2}">
                <div :style="{display:'flex',alignItems:'center',justifyContent:'center',padding:'4px 12px',borderRadius:'8px',fontSize:'11px',fontWeight:500,color:'#fff',background:dagNodeBg(n.type),boxShadow:'0 1px 3px rgba(0,0,0,.1)',whiteSpace:'nowrap'}">{{dagNodeIcon(n.type)}} {{n.config_id?cfgName(n.config_id):n.type}}</div>
              </div>
            </div>
            <div style="position:absolute;bottom:6px;right:8px;font-size:10px;color:var(--c-text-muted);background:rgba(255,255,255,.8);padding:1px 5px;border-radius:3px;">{{Math.round((dagCreatePrevZoom||1)*100)}}% · 滚轮缩放</div>
          </div>
        </div>
      </div>
      <div style="display:flex;align-items:center;justify-content:flex-end;gap:8px;padding:14px 24px;border-top:1px solid var(--c-border-light);flex-shrink:0;">
        <button class="btn btn-sm" @click="dagCreateOpen=false" style="border:1px solid var(--c-border);background:#fff;">取消</button>
        <button class="tool-btn tool-btn-primary" @click="doDagCreate" style="padding:7px 28px;">🚀 创建并执行</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onUnmounted, nextTick } from 'vue'; import { useAppStore } from '../stores/app.js'; import { useTaskStore } from '../stores/tasks.js'; import { useArmConfirm } from '../lib/arm.js'; import TaskChainOctopus from '../components/TaskChainOctopus.vue'
const app=useAppStore()
const { armed, press } = useArmConfirm()
const dagTasks=ref([]);const dagFlows=ref([]);const dagCreateOpen=ref(false);const hasChainData=ref(false)
const chainFilter=reactive({status:'',search:''})
const chainPage=ref(1);const chainPageSize=10;const chainTotal=ref(0);const chainJumpPage=ref('');const chainSelectedIds=ref([])
function chainJumpGo(){const n=Math.min(chainTotalPages.value,Math.max(1,parseInt(chainJumpPage.value)||1));chainPage.value=n;chainJumpPage.value=''}
const chainTotalPages=computed(()=>Math.max(1,Math.ceil(chainTotal.value/chainPageSize)))
const filteredDagTasks=computed(()=>{let l=dagTasks.value;if(chainFilter.status)l=l.filter(t=>t.status===chainFilter.status);if(chainFilter.search){const q=chainFilter.search.toLowerCase();l=l.filter(t=>t.name.toLowerCase().includes(q))};return l.slice((chainPage.value-1)*chainPageSize,chainPage.value*chainPageSize)})
const chainAllSelected=computed(()=>filteredDagTasks.value.length>0&&filteredDagTasks.value.every(t=>chainSelectedIds.value.includes(t.id)))
function toggleAllChain(){if(chainAllSelected.value)chainSelectedIds.value=[];else chainSelectedIds.value=filteredDagTasks.value.map(t=>t.id)}
/* 批量逐条成败：部分失败必须说出来。全成功不弹（列表 500ms 后自己刷新）。 */
async function batchDeleteChain(){if(!press('batch'))return;let ok=0,fail=0,first='';for(const id of chainSelectedIds.value){try{await app.api('/api/v1/chains/'+id,{method:'DELETE'});ok++}catch(e){fail++;if(!first)first=e.message||'删除失败'}};chainSelectedIds.value=[];setTimeout(async()=>{await loadAll()},500);if(fail)app.t(`删除 ${ok} 个，${fail} 个失败（${first}）`,ok?'warning':'error')}
function batchExportChain(){const names=chainSelectedIds.value.join(',');const a=document.createElement('a');a.href='/api/v1/chains/export?ids='+names;a.download='dag_tasks_export.json';a.click()}
const dagCreateName=ref('');const dagCreatePolicyId=ref('');const dagCreateNameErr=ref(false);const dagCreatePolicyErr=ref(false);const dagCreateSourceErr=ref(false)
const dagCreateSourceType=ref('file_upload')
const dagCreateParseMode=ref('local');const dagCreateDirPath=ref('');const dagCreateTableName=ref('')
const dagCreatePriority=ref(5);const dagCreateConcurrency=ref(3)
const dagCreatePrevZoom=ref(0.8);const dagPrevFit=ref(null);const configs=ref([])
// ── 任务链详情 ──
const detailTask=ref(null);const chainDetailTab=ref('results');const chainResFilter=ref('');const chainResPage=ref(1);const chainResTotal=ref(0);const chainResults=ref([]);const chainLogs=ref([]);const chainFailPage=ref(1)
const pagedChainFailures=computed(()=>{const f=detailTask.value?.failure_items||[];const s=(chainFailPage.value-1)*10;return f.slice(s,s+10)})
const failTotalPages=computed(()=>{const f=detailTask.value?.failure_items||[];return Math.max(1,Math.ceil(f.length/10))})
const dragOver=ref(false);const uploadFiles=ref([]);const fileInput=ref(null);const folderInput=ref(null)
const fileIcons={pdf:'📕',docx:'📘',doc:'📘',txt:'📄',md:'📝',xlsx:'📊',xls:'📊',csv:'📊'}

const dagRowHeight=ref(60);let _dagRowObserver=null
function setupDagRowObserver(el){if(_dagRowObserver)_dagRowObserver.disconnect();_dagRowObserver=new ResizeObserver(()=>{const th=el.querySelector('thead');const pg=el.querySelector('.pagination');const thH=th?th.offsetHeight:32;const pgH=pg?pg.offsetHeight:0;dagRowHeight.value=Math.max(40,Math.min(80,Math.floor((el.clientHeight-thH-pgH)/10)))});_dagRowObserver.observe(el)}
onMounted(()=>{loadAll();startChainPoll()})
// 🔴 卸载时必须把**本组件拥有的一切异步生产者**收干净：链轮询定时器 + SSE 长连接。
//    `stopChainPoll()` 原先只有 `closeDetail()` / `connectChainSSE()` / 终态帧在调 ⇒
//    点侧栏切走（`App.vue` 是 `v-if`）会把两者都留在后台：每访问一次攒一个 1500ms 定时器，
//    详情的 EventSource 也永远不关。
onUnmounted(()=>{
  if(_dagRowObserver){_dagRowObserver.disconnect();_dagRowObserver=null}
  if(_chainTimer){clearInterval(_chainTimer);_chainTimer=null}
  stopChainPoll()
})
let _chainTimer=null
function startChainPoll(){
  if(_chainTimer)clearInterval(_chainTimer)
  _chainTimer=setInterval(()=>{
    if(app.activeTab!=='dag'||detailTask.value)return
    const hasRunning=dagTasks.value.some(t=>t.status==='running')
    if(hasRunning)loadAll(true)
  },1500)
}
async function loadAll(silent=false){
  try{const r=await app.api('/api/v1/chains?limit=200',{_silent:silent});const d=await r.json();dagTasks.value=d.tasks||[];chainTotal.value=dagTasks.value.length;if(dagTasks.value.length>0)hasChainData.value=true}catch(e){}
  try{const r=await app.api('/api/v1/chains/flows',{_silent:silent});dagFlows.value=((await r.json()).policies||[])}catch(e){}
  try{configs.value=await(await app.api('/api/v1/extraction/configs',{_silent:silent})).json()}catch(e){}
}

function stLabel(st){const m={pending:'待执行',running:'运行中',completed:'完成',failed:'失败',paused:'已暂停',partial:'部分',cancelled:'已取消'};return m[st]||st||'-'}
function fmtMs(ms){if(!ms)return'-';if(ms<1000)return ms.toFixed(0)+'ms';if(ms<60000)return(ms/1000).toFixed(1)+'s';return Math.floor(ms/60000)+'m'+Math.round((ms%60000)/1000)+'s'}
function dagPolicyName(pid){if(!pid)return'—';const p=dagFlows.value.find(x=>x.id===pid);return p?p.name:'—'}
function chainSLabel(s){if(!s||!s.type)return'-';if(s.type==='db_field')return'库: '+s.table_name+'.'+s.field_name;if(s.type==='file_upload')return(s.file_ids||[]).length+'个文件';if(s.type==='server_dir')return'目录: '+s.dir_path;return s.type}
function chainSchLabel(t){const st=t.schedule_type||t.exec_settings?.schedule_type;if(!st||st==='once')return'一次';const m={hourly:'每小时',daily:'每天',weekly:'每周',cron:'Cron'};return m[st]||st}
function goEditFlow(pid){app._autoEditFlowId=pid;app.activeTab='dagflow'}
function cfgName(id){const c=configs.value.find(x=>x.id===id);return c?c.name:id?.slice(0,8)||'—'}

function dagNodeBg(t){const m={start:'#6366f1',task:'#3b82f6',condition:'#f59e0b',end:'#10b981',retry:'#ef4444',vote:'#8b5cf6',merge:'#06b6d4',split:'#ec4899'};return'linear-gradient(135deg,'+(m[t]||'#6b7280')+','+(m[t]||'#6b7280')+'dd)'}
function dagNodeIcon(t){const m={start:'▶',task:'⚙',condition:'◇',end:'■',retry:'↻',vote:'⊕',merge:'∪',split:'⇉'};return m[t]||'●'}

function calcPrevFit(pid){
  if(!pid){dagPrevFit.value=null;return}
  const tpl=dagFlows.value.find(x=>x.id===pid);if(!tpl||!(tpl.config||{}).dag_nodes||!tpl.config.dag_nodes.length){dagPrevFit.value=null;return}
  const ns=tpl.config.dag_nodes;const xs=ns.map(n=>n.x),ys=ns.map(n=>n.y)
  const minX=Math.min(...xs),maxX=Math.max(...xs)||400,minY=Math.min(...ys),maxY=Math.max(...ys)||200
  const bw=Math.max(maxX-minX,200),bh=Math.max(maxY-minY,100)
  dagPrevFit.value={cx:(minX+maxX)/2,cy:(minY+maxY)/2,s:Math.min(580/bw,190/bh,1.2),nodes:ns,edges:tpl.config.dag_edges||[]}
}

function openDagCreate(){dagCreateName.value='';dagCreatePolicyId.value='';dagCreateNameErr.value=false;dagCreatePolicyErr.value=false;dagCreateSourceErr.value=false;dagCreatePrevZoom.value=0.8;dagPrevFit.value=null;dagCreateOpen.value=true}

async function doDagCreate(){
  dagCreateNameErr.value=!(dagCreateName.value||'').trim();dagCreatePolicyErr.value=!dagCreatePolicyId.value
  if(dagCreateSourceType.value==='file_upload')dagCreateSourceErr.value=!uploadFiles.value.some(f=>f.status==='done'&&f.doc_id)
  else if(dagCreateSourceType.value==='server_dir')dagCreateSourceErr.value=!dagCreateDirPath.value.trim()
  else if(dagCreateSourceType.value==='db_field')dagCreateSourceErr.value=!dagCreateTableName.value.trim()
  if(dagCreateNameErr.value||dagCreatePolicyErr.value||dagCreateSourceErr.value)return
  const src={type:dagCreateSourceType.value,parse_mode:dagCreateParseMode.value};if(dagCreateSourceType.value==='file_upload'){src.file_ids=uploadFiles.value.filter(x=>x.status==='done'&&x.doc_id).map(x=>x.doc_id)}else if(dagCreateSourceType.value==='server_dir'){src.dir_path=dagCreateDirPath.value}else if(dagCreateSourceType.value==='db_field'){src.table_name=dagCreateTableName.value}
  const template=dagFlows.value.find(x=>x.id===dagCreatePolicyId.value)
  const dagSnapshot=template&&template.config?{dag_nodes:JSON.parse(JSON.stringify(template.config.dag_nodes||[])),dag_edges:JSON.parse(JSON.stringify(template.config.dag_edges||[])),template_version:template.version||1,template_name:template.name}:null
  try{
    await app.api('/api/v1/chains',{method:'POST',body:{name:dagCreateName.value,source:src,exec_settings:{policy_id:dagCreatePolicyId.value,dag_snapshot:dagSnapshot,call_mode:'async',concurrency:dagCreateConcurrency.value,priority:dagCreatePriority.value,timeout:120,max_retries:1,save_to_db:false}}})
    dagCreateOpen.value=false;chainPage.value=1;setTimeout(async()=>{await loadAll()},800)
  }catch(e){app.t(e.message||'创建失败','error')}   // 弹窗保持打开：参数与已上传文件都还在
}

/* 两击武装：首击只点亮，二击才真删；4s 无第二击自动撤防。
   🔴 原来这里是**坏的**：`confirmingDelete` 在模板里**一次都没被引用**（模板那个删除按钮上既没有
   红态也没有文案）⇒ 首击毫无提示、只有盲点第二下才会删。改走 `lib/arm.js` 后模板必须出现 `armed`
   —— 回归闸 `src/__tests__/no-native-dialogs.test.js` 钉的就是这条（见文件内 "模板必须引用 armed"）。 */
async function deleteTask(id){
  if(!press('row'+id))return
  try{await app.api('/api/v1/chains/'+id,{method:'DELETE'});await loadAll()}catch(e){app.t(e.message||'删除失败','error')}
}

function avgConf(r){const c=r.confidence||{};const v=Object.values(c).filter(x=>typeof x==='number');return v.length?v.reduce((a,b)=>a+b,0)/v.length:0}
let _chainPoll=null,_chainSSE=null
// 🔴 后端 `GET /progress` 已改成**纯只读**（此前打开 pending/paused 行会静默 run_task）。
// 排队中（pending）的任务链要显式续跑一次，否则打开详情页就永远停在「排队中」。
// `paused` **不在此列**（用户主动暂停的，交还「继续」按钮）。
// ⛔ 不复用 chainCtrl('resume')：它成功后会回调本函数 ⇒ 任务仍在排队时无限递归。
async function openTaskDetail(id){
  /* 详情本身是**用户点开的** ⇒ 取不到必须说（否则抽屉是空的、看着像没有数据）。
     续跑（POST resume）失败则上面那条详情已经拿到、页面可用 ⇒ 单说一句即可，⛔ 别把它一起吞掉。 */
  try{detailTask.value=await(await app.api('/api/v1/chains/'+id)).json()}catch(e){app.t(e.message||'加载任务详情失败','error')}
  if(detailTask.value&&detailTask.value.status==='pending'){try{await app.api('/api/v1/chains/'+id+'/resume',{method:'POST'});detailTask.value=await(await app.api('/api/v1/chains/'+id)).json()}catch(e){app.t(e.message||'续跑失败','error')}}
  chainDetailTab.value='results';chainResFilter.value='';chainResPage.value=1;chainFailPage.value=1
  loadChainResults();loadChainLogs()
  connectChainSSE(id)
}
function closeDetail(){stopChainPoll();detailTask.value=null;chainResults.value=[];chainLogs.value=[];chainPage.value=1;startChainPoll();loadAll()}
async function cloneChainTask(t){try{const d=await(await app.api('/api/v1/chains/'+t.id)).json();dagCreateName.value=(d.name||'')+' (副本)';dagCreatePolicyId.value=(d.exec_settings||{}).policy_id||'';dagCreateNameErr.value=false;dagCreatePolicyErr.value=false;dagCreateSourceErr.value=false;dagCreatePriority.value=(d.exec_settings||{}).priority||5;dagCreateConcurrency.value=(d.exec_settings||{}).concurrency||3;if(d.source){dagCreateSourceType.value=d.source.type||'file_upload';if(d.source.type==='server_dir')dagCreateDirPath.value=d.source.dir_path||'';else if(d.source.type==='db_field')dagCreateTableName.value=d.source.table_name||''}dagCreatePrevZoom.value=0.8;dagPrevFit.value=null;dagCreateOpen.value=true;calcPrevFit(dagCreatePolicyId.value)}catch(e){app.t(e.message||'复制失败','error')}}
function stopChainPoll(){if(_chainPoll){clearInterval(_chainPoll);_chainPoll=null}if(_chainSSE){_chainSSE.close();_chainSSE=null}}
function connectChainSSE(id){
  stopChainPoll()
  // B3：SSE 同源自动带 httpOnly cookie，URL 不再传 token
  _chainSSE=new EventSource('/api/v1/chains/'+id+'/progress')
  _chainSSE.onmessage=function(ev){
    try{const d=JSON.parse(ev.data)
      if(d.stage==='progress'&&detailTask.value){detailTask.value.success_count=d.data.success;detailTask.value.failed_count=d.data.failed;detailTask.value.progress_pct=d.data.pct}
      else if(d.stage==='done'){stopChainPoll();loadChainResults();loadChainLogs()}
      else if(d.stage==='error'){stopChainPoll()}
    }catch(e){}
  }
  _chainSSE.onerror=function(){stopChainPoll();_chainPoll=setInterval(function(){loadChainResults();loadChainLogs()},3000)}
}
async function loadChainResults(){
  if(!detailTask.value)return
  try{const offset=(chainResPage.value-1)*10;let u='/api/v1/chains/'+detailTask.value.id+'/results?offset='+offset+'&limit=10';if(chainResFilter.value)u+='&status='+chainResFilter.value;const j=await(await app.api(u)).json();chainResults.value=j.results||(Array.isArray(j)?j:[]);chainResTotal.value=j.total||(Array.isArray(j)?j.length:0)}catch(e){}
}
async function loadChainLogs(){
  if(!detailTask.value)return
  try{const j=await(await app.api('/api/v1/chains/'+detailTask.value.id+'/logs')).json();chainLogs.value=j.logs||j||[]}catch(e){}
}
async function chainCtrl(action){
  if(!detailTask.value)return
  /* 成功后不弹：`openTaskDetail` 会立刻重取详情，状态标签就是结果本身。失败必须弹。 */
  try{await app.api('/api/v1/chains/'+detailTask.value.id+'/'+action,{method:'POST'});openTaskDetail(detailTask.value.id)}catch(e){app.t(e.message||'操作失败','error')}
}
function scrollLog(){setTimeout(()=>{const el=document.querySelector('.log-console');if(el)el.scrollTop=el.scrollHeight},100)}
function editDagFlow(pid){ app.activeTab='dagflow'; app._autoEditFlowId=pid }
function pickFile(){if(fileInput.value)fileInput.value.click()}
function pickFolder(){if(folderInput.value)folderInput.value.click()}
function formatSize(n){if(!n)return'0B';if(n<1024)return n+'B';if(n<1048576)return(n/1024).toFixed(1)+'KB';return(n/1048576).toFixed(1)+'MB'}
function handleFiles(e){addFiles(Array.from(e.target.files||[]));e.target.value=''}
function handleDrop(e){dragOver.value=false;addFiles(Array.from(e.dataTransfer.files||[]))}
function handleFolder(e){const files=e.target.files;if(!files||!files.length)return;Array.from(files).forEach(f=>addFile(f));e.target.value=''}
function addFiles(files){files.forEach(f=>addFile(f))}
function addFile(f){const ext=(f.name||'').split('.').pop().toLowerCase();const allowed=['pdf','docx','doc','txt','md','xlsx','xls','csv'];if(!allowed.includes(ext))return;if(f.size>20*1024*1024)return;uploadFiles.value.push({name:f.name,size:f.size,status:'uploading',doc_id:'',file:f});uploadOne(f,uploadFiles.value[uploadFiles.value.length-1])}
/* ⛔ `@no-toast-ok` 理由：**逐文件**上传，失败落在那一行的状态位上（`item.status='error'`
   + `item.error` 渲染成 ✗ 与原因）。批量传 10 个文件时弹 10 条 toast 会把别的东西全顶掉 ——
   行级回执才是对的粒度；提交时 `dagCreateSourceErr` 还会再拦一次「一个都没成功」。 */
async function uploadOne(f,item){try{const fd=new FormData();fd.append('files',f);const r=await app.api('/api/v1/docs/upload',{method:'POST',body:fd});const j=await r.json();const first=(j.results||[])[0];if(first&&first.id){item.doc_id=first.id;item.status='done'}else{item.status='error';item.error='上传失败'}}catch(e){item.status='error';item.error=e.message||'上传失败'}}
</script>
<style scoped>
.dag-view{display:flex;flex-direction:column}
thead th { text-align: center !important; }
</style>
