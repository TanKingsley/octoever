<template>
  <div class="main-body">

    <!-- ══════════ 告警通知 ══════════ -->
    <template v-if="active==='alerts'">
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:14px;"><div><h2>告警通知</h2><p>管理任务执行异常、完成、资源阈值等场景的通知策略</p></div><button class="tool-btn tool-btn-primary" @click="openAlertRuleEdit(null)"><span v-html="app.icons.edit" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>新建规则</button></div>
      <div class="split-pane" style="position:relative;">
      <div class="split-left" style="flex:1.6;">
      <!-- 通知渠道 -->
      <div class="card" style="margin-bottom:8px;overflow:hidden;">
        <div style="font-weight:600;font-size:13px;padding:10px 16px;border-bottom:1px solid var(--c-border-light);display:flex;align-items:center;gap:6px;"><span v-html="app.icons.settings" style="width:14px;height:14px;display:inline-flex;align-items:center;justify-content:center;color:var(--c-accent);flex-shrink:0;"></span>通知渠道</div>
        <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:8px;padding:10px 14px;">
          <div v-for="ch in alertChannels" :key="ch.type" class="model-card" @click="openAlertChannelConfig(ch)" :style="{background:ch.connected?'linear-gradient(135deg,'+alertChanColor(ch,0.15)+','+alertChanColor(ch,0.06)+')':'linear-gradient(135deg,'+alertChanColor(ch,0.06)+','+alertChanColor(ch,0.02)+')',boxShadow:ch.connected?'0 4px 16px -4px '+alertChanColor(ch,0.2):'0 2px 8px -2px '+alertChanColor(ch,0.1)}" @mouseenter="$event.currentTarget.style.transform='scale(1.02)';$event.currentTarget.style.boxShadow=ch.connected?'0 8px 24px -4px '+alertChanColor(ch,0.3):'0 4px 16px rgba(0,0,0,.1)'" @mouseleave="$event.currentTarget.style.transform='';$event.currentTarget.style.boxShadow=ch.connected?'0 4px 16px -4px '+alertChanColor(ch,0.2):'0 2px 8px -2px '+alertChanColor(ch,0.1)">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:6px;">
              <span v-html="alertChanIcon(ch)" :style="{width:'20px',height:'20px',display:'inline-flex',color:ch.connected===true?'#10b981':ch.connected===false&&ch.status_msg?'#ef4444':'#94a3b8'}"></span>
              <span style="width:8px;height:8px;border-radius:50%;display:inline-block;flex-shrink:0;" :style="{background:ch.connected===true?'#10b981':ch.connected===false&&ch.status_msg?'#ef4444':'#d1d5db',boxShadow:ch.connected===true?'0 0 8px #10b981':ch.connected===false?'none':'none',animation:ch.connected===true?'breathe 2s infinite':'none'}"></span>
            </div>
            <div style="font-size:13px;font-weight:600;color:#1f2937;margin-bottom:3px;">{{ch.name}}</div>
            <div style="font-size:10px;color:#6b7280;">{{ch.enabled!==false?'● 已启用':'○ 未启用'}}{{ch.connected===true?' · 已连接':ch.connected===false&&ch.status_msg?' · 连接失败':''}}</div>
          </div>
        </div>
      </div>
      <!-- 告警规则 -->
      <div class="card fill" style="overflow:hidden;">
        <div style="font-weight:600;font-size:13px;padding:12px 20px;border-bottom:1px solid var(--c-border-light);display:flex;align-items:center;gap:8px;flex-wrap:wrap;">告警规则<span style="flex:1;"></span>
          <span v-if="selectedAlertIds.length>0" style="display:inline-flex;align-items:center;gap:8px;">
            <span style="font-size:11px;color:var(--c-accent);white-space:nowrap;">已选 {{selectedAlertIds.length}} 项</span>
            <button class="batch-btn" @click="batchToggleAlerts(true)"><span v-html="app.icons.play" style="width:13px;height:13px;display:inline-flex;margin-right:5px;"></span>批量启用</button>
            <button class="batch-btn" @click="batchToggleAlerts(false)"><span v-html="app.icons.pause" style="width:13px;height:13px;display:inline-flex;margin-right:5px;"></span>批量禁用</button>
            <button class="batch-btn" :style="alertDelConfirm==='batch'?{background:'#ffe0e0',color:'#dc2626',borderColor:'#fca5a5'}:{}" @click="batchDeleteAlerts"><span v-html="app.icons.trash" style="width:12px;height:12px;display:inline-flex;margin-right:5px;"></span>{{alertDelConfirm==='batch'?'确认删除':'批量删除'}}</button>
          </span>
          <select v-model="alertStatusFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:80px;"><option value="">全部</option><option value="enabled">已启用</option><option value="disabled">已禁用</option></select>
          <select v-model="alertChannelFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:90px;"><option value="">全部渠道</option><option v-for="ch in alertChannels" :key="ch.type" :value="ch.type">{{ch.name}}</option></select>
          <select v-model="ruleTypeFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:90px;"><option value="">全部类型</option><option value="task_status">任务状态</option><option value="metric">执行指标</option><option value="quality">结果质量</option><option value="resource">资源用量</option></select>
          <input v-model="ruleSearch" placeholder="搜索规则..." style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:120px;">
        </div>
        <div style="flex:1;min-height:0;overflow-y:auto;" v-if="filteredAlertRules.length>0"><table><thead><tr><th style="width:28px;"><input type="checkbox" @change="toggleAllAlertRules" :checked="selectedAlertIds.length===filteredAlertRules.length&&filteredAlertRules.length>0"></th><th style="width:120px;">规则名称</th><th style="width:100px;text-align:center;">触发类型</th><th style="width:150px;text-align:center;">触发条件</th><th style="width:120px;text-align:center;">通知渠道</th><th style="width:110px;text-align:center;">创建时间</th><th style="width:70px;text-align:center;">状态</th><th style="width:120px;text-align:center;">操作</th></tr></thead><tbody>
          <tr v-for="r in filteredAlertRules" :key="r.id" class="hover-row" @click="selectedRuleName=selectedRuleName===r.name?'':r.name;histOpen=true" :style="{opacity:r.enabled?'1':'.55',background:selectedRuleName===r.name?'var(--c-accent-light)':''}">
            <td><input type="checkbox" :value="r.id" v-model="selectedAlertIds" @click.stop></td>
            <td style="font-weight:500;font-size:12px;max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="r.name">{{r.name}}</td>
            <td style="text-align:center;"><span v-for="t in alertTriggerTypes(r)" :key="t" style="font-size:10px;padding:2px 8px;border-radius:10px;margin:1px 2px;display:inline-block;" :style="{background:t==='metric'?'#fef3c7':t==='quality'?'#fce7f3':t==='resource'?'#f3e8ff':'#eff6ff',color:t==='metric'?'#d97706':t==='quality'?'#db2777':t==='resource'?'#7c3aed':'#2563eb'}">{{typeMap[t]||t}}</span></td>
            <td style="font-size:11px;color:var(--c-text-muted);text-align:center;max-width:140px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="alertTriggerDetail(r)">{{alertTriggerDetail(r)}}</td>
            <td style="font-size:11px;color:var(--c-text-muted);text-align:center;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="alertChanLabels(r.channels)">{{alertChanLabels(r.channels)}}</td>
            <td style="font-size:10px;color:var(--c-text-muted);text-align:center;white-space:nowrap;">{{(r.created_at||'').slice(0,16)}}</td>
            <td style="text-align:center;"><span @click.stop="toggleAlertEnabled(r)" style="display:inline-block;width:32px;height:18px;border-radius:9px;cursor:pointer;transition:background .2s;position:relative;vertical-align:middle;" :style="{background:r.enabled?'#10b981':'#d1d5db'}"><span style="position:absolute;top:2px;width:14px;height:14px;border-radius:50%;background:#fff;transition:left .2s;box-shadow:0 1px 3px rgba(0,0,0,.15);" :style="{left:r.enabled?'16px':'2px'}"></span></span></td>
            <td style="text-align:center;" @click.stop><div class="btn-group" style="gap:2px;justify-content:center;"><button class="btn btn-xs btn-icon hover-blue" @click="copyAlertRule(r)" title="复制" v-html="app.icons.copy"></button><button class="btn btn-xs btn-icon hover-blue" @click="openAlertRuleEdit(r)" title="编辑" v-html="app.icons.edit"></button><button class="btn btn-xs btn-icon" :style="alertDelConfirm===r.id?{background:'#ff8a8a',color:'#fff',borderColor:'#ff8a8a'}:{}" :class="alertDelConfirm===r.id?'':'hover-red'" @click="confirmDeleteAlert(r)" title="删除" v-html="app.icons.trash"></button></div></td></tr>
        </tbody></table></div>
        <div v-if="filteredAlertRules.length===0" class="empty-fill"><span v-html="app.icons.alert" style="width:36px;height:36px;display:inline-flex;opacity:.3;margin-bottom:12px;"></span><div style="font-size:13px;font-weight:600;margin-bottom:4px;">暂无告警规则</div><div style="font-size:11px;margin-bottom:16px;">创建规则实现系统异常自动推送</div><button class="tool-btn tool-btn-primary" @click="openAlertRuleEdit(null)">新建规则</button></div>
      </div>
      </div>
      <div class="split-divider"></div>
      <!-- 告警历史 -->
      <div v-if="!histOpen" style="flex:1;min-width:320px;overflow:hidden;display:flex;flex-direction:column;padding-left:6px;height:100%;"><alert-history-toggle @toggle="histOpen=true" style="flex:1;height:100%;"></alert-history-toggle></div>
      <div class="split-right" v-if="histOpen">
      <div style="font-weight:600;font-size:13px;padding:12px 20px;border:1px solid var(--c-border);border-bottom:none;border-radius:10px 10px 0 0;display:flex;align-items:center;gap:8px;flex-wrap:wrap;background:#fff;flex-shrink:0;">告警历史<span style="flex:1;"></span>
        <select v-model="histTimeFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:80px;"><option value="30d">近30天</option><option value="7d">近7天</option><option value="today">今日</option><option value="yesterday">昨日</option><option value="">全部时间</option></select>
        <select v-model="histStatusFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:80px;"><option value="">全部状态</option><option value="success">成功</option><option value="failed">失败</option></select>
        <select v-model="histChannelFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:90px;"><option value="">全部渠道</option><option v-for="ch in alertChannels" :key="ch.type" :value="ch.type">{{ch.name}}</option></select>
        <button class="btn btn-xs" @click="exportAlertHistory" style="height:24px;font-size:10px;border-color:var(--c-accent);color:var(--c-accent);"><span v-html="app.icons.export" style="display:inline-flex;margin-right:2px;color:var(--c-accent);"></span>导出</button>
        <button class="btn btn-xs" @click="histOpen=false" style="height:24px;font-size:10px;border-color:var(--c-accent);color:var(--c-accent);" title="关闭历史面板"><span v-html="app.icons.close" style="display:inline-flex;margin-right:2px;color:var(--c-accent);"></span>关闭</button>
      </div>
      <div class="card fill" style="border-radius:0 0 10px 10px;border-top:none;margin-bottom:0;">
        <div class="col-scroll" style="background:#fafbfc;" v-if="filteredAlertHistory.length>0">
          <div v-for="h in filteredAlertHistory" :key="h.id" class="timeline-entry" :class="{failed:h.status==='failed'}">
            <span class="tl-time">{{(h.triggered_at||h.created_at||'').slice(5,16)}}</span>
            <span class="tl-chan">{{h.channel||'—'}}</span>
            <span class="tl-status"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;" :style="{background:h.status==='success'?'#10b981':h.status==='failed'?'#ef4444':'#d1d5db'}"></span></span>
            <span class="tl-name" :title="h.rule_name">{{h.rule_name||'—'}}</span>
            <span class="tl-msg" :title="h.message">{{h.message||'—'}}</span>
            <span class="tl-actions"><button class="btn btn-xs btn-icon hover-blue" @click="openAlertDetail(h)" title="详情" v-html="app.icons.edit"></button><button v-if="h.status==='failed'" class="btn btn-xs btn-icon hover-green" @click="resendAlert(h)" title="重发" v-html="app.icons.restart"></button></span>
          </div>
        </div>
        <div v-if="filteredAlertHistory.length===0&&(histStatusFilter||histChannelFilter||histSearch||histTimeFilter!=='30d')" style="flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:30px;color:var(--c-text-muted);"><span v-html="app.icons.search" style="width:28px;height:28px;display:inline-flex;opacity:.3;margin-bottom:8px;"></span><div style="font-size:12px;">暂无匹配条件的告警历史</div><div style="font-size:10px;margin-top:4px;"><a href="javascript:void(0)" @click="histStatusFilter='';histChannelFilter='';histSearch='';histTimeFilter='30d'">重置筛选</a></div></div>
        <div v-else-if="filteredAlertHistory.length===0" style="flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:30px;color:var(--c-text-muted);"><span v-html="app.icons.history" style="width:28px;height:28px;display:inline-flex;opacity:.3;margin-bottom:8px;"></span><div style="font-size:12px;">暂无告警推送历史记录</div></div>
      </div>
      </div>
      </div>
      <!-- 告警详情弹窗 -->
      <div class="modal-overlay" v-if="alertDetail" @click.self="alertDetail=null"><div class="modal-box" style="max-width:520px;">
        <div class="modal-header"><h3>告警详情</h3><button class="btn btn-ghost btn-sm" @click="alertDetail=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div>
        <div class="modal-body" style="font-size:13px;line-height:1.8;">
          <div style="display:flex;gap:8px;margin-bottom:8px;"><span style="color:var(--c-text-muted);min-width:60px;">规则</span><span style="font-weight:500;">{{alertDetail.rule_name||'—'}}</span></div>
          <div style="display:flex;gap:8px;margin-bottom:8px;"><span style="color:var(--c-text-muted);min-width:60px;">时间</span><span>{{(alertDetail.triggered_at||alertDetail.created_at||'').slice(0,19)}}</span></div>
          <div style="display:flex;gap:8px;margin-bottom:8px;"><span style="color:var(--c-text-muted);min-width:60px;">渠道</span><span>{{alertDetail.channel||'—'}}</span></div>
          <div style="display:flex;gap:8px;margin-bottom:8px;"><span style="color:var(--c-text-muted);min-width:60px;">状态</span><span :style="{color:alertDetail.status==='failed'?'#dc2626':alertDetail.status==='success'?'#10b981':'#6b7280',fontWeight:600}">{{alertDetail.status==='success'?'推送成功':alertDetail.status==='failed'?'推送失败':'已抑制'}}</span></div>
          <div style="margin-top:12px;"><div style="color:var(--c-text-muted);font-size:11px;margin-bottom:4px;">告警内容</div><div style="padding:10px;background:var(--c-surface-alt);border-radius:6px;font-size:12px;line-height:1.6;white-space:pre-wrap;word-break:break-all;">{{alertDetail.message||'—'}}</div></div>
        </div>
      </div></div>
      <!-- 告警规则编辑器向导 -->
      <div class="modal-overlay" v-if="alertRuleEdit" @click.self="alertRuleEdit=null"><div class="modal-box" style="max-width:680px;">
        <div class="modal-header"><h3>{{alertRuleEdit.id?'编辑':'新建'}}告警规则</h3><button class="btn btn-ghost btn-sm" @click="alertRuleEdit=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div>
        <div style="display:flex;gap:0;padding:0 24px;border-bottom:1px solid var(--c-border-light);"><div v-for="(s,i) in ['配置触发条件','通知方式','高级设置']" :key="i" style="flex:1;text-align:center;padding:10px 0;font-size:11px;font-weight:600;position:relative;cursor:pointer;" :style="{color:i<alertWizStep?'#10b981':i===alertWizStep?'var(--c-accent)':'#d1d5db'}" @click="i<=alertWizMaxStep?alertWizStep=i:null">{{i+1}}. {{s}}<div style="position:absolute;bottom:0;left:0;right:0;height:2px;border-radius:1px;" :style="{background:i<alertWizStep?'#10b981':i===alertWizStep?'var(--c-accent)':'#e5e7eb'}"></div></div></div>
        <div class="modal-body">
          <!-- Step 0: 条件组 -->
          <div v-if="alertWizStep===0">
            <div style="font-size:12px;color:var(--c-text-muted);margin-bottom:4px;">多个条件组为「或者」关系；同一组内为「并且」关系</div>
            <div v-if="alertRuleEdit.condition_groups&&totalAlertConds>0" style="padding:8px 12px;margin-bottom:10px;background:#f8f9fc;border-radius:6px;font-family:SF Mono,Fira Code,Consolas,monospace;font-size:10px;color:#6366f1;line-height:1.6;">{{alertLogicPreview}}</div>
            <div v-for="(grp,gi) in (alertRuleEdit.condition_groups||[])" :key="gi" style="padding:12px 14px;margin-bottom:10px;border:2px solid #93c5fd;border-radius:8px;background:#f8faff;">
              <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:6px;"><span style="font-size:10px;color:#6366f1;font-weight:600;">条件组 {{gi+1}} · 组内所有条件需同时满足</span><span style="display:flex;gap:4px;"><span @click="copyAlertGroup(gi)" v-html="app.icons.copy" style="width:14px;height:14px;display:inline-flex;cursor:pointer;color:var(--c-text-muted);" title="复制本组"></span><span @click="removeAlertGroup(gi)" v-if="(alertRuleEdit.condition_groups||[]).length>1" v-html="app.icons.close" style="width:16px;height:16px;display:inline-flex;cursor:pointer;" title="删除本组"></span></span></div>
              <div v-for="(c,i) in grp" :key="i" style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:4px 0;border-top:1px solid #e8ecf4;">
                <select v-model="c.type" @change="resetAlertCondition(c)" style="padding:3px 6px;font-size:10px;font-weight:500;border:1px solid var(--c-border);border-radius:4px;width:95px;"><option value="task_status">任务状态</option><option value="metric">执行指标</option><option value="quality">结果质量</option><option value="resource">资源用量</option></select>
                <template v-if="c.type==='task_status'">
                  <select v-model="c.status" style="padding:3px 4px;font-size:10px;border:1px solid var(--c-border);border-radius:4px;width:70px;"><option value="failed">失败</option><option value="completed">完成</option><option value="partial">部分完成</option></select>
                  <select v-model="c.operator" style="padding:3px 2px;font-size:10px;border:1px solid var(--c-border);border-radius:4px;width:40px;"><option value=">">&gt;</option><option value=">=">&ge;</option><option value="<">&lt;</option><option value="<=">&le;</option><option value="=">=</option></select>
                  <input v-model.number="c.threshold" style="width:46px;padding:3px 4px;border:1px solid;border-radius:4px;font-size:10px;" :style="{borderColor:c.threshold<0||c.threshold>100?'#ef4444':'var(--c-border)'}" placeholder="60" type="number" min="0" max="100"><span style="font-size:10px;color:var(--c-text-muted);">%</span>
                </template>
                <template v-if="c.type==='metric'">
                  <select v-model="c.metric" @change="c.unit=c.metric==='total_count'?'items':'s'" style="padding:3px 4px;font-size:10px;border:1px solid var(--c-border);border-radius:4px;width:80px;"><option value="response_time">响应时间</option><option value="duration">执行时长</option><option value="total_count">处理条目数</option></select>
                  <select v-model="c.operator" style="padding:3px 2px;font-size:10px;border:1px solid var(--c-border);border-radius:4px;width:40px;"><option value=">">&gt;</option><option value=">=">&ge;</option><option value="<">&lt;</option><option value="<=">&le;</option></select>
                  <input v-model.number="c.threshold" style="width:56px;padding:3px 4px;border:1px solid;border-radius:4px;font-size:10px;" :style="{borderColor:c.threshold<0?'#ef4444':'var(--c-border)'}" placeholder="10" type="number" min="0">
                  <select v-model="c.unit" :disabled="c.metric==='total_count'" style="padding:3px 2px;font-size:10px;border:1px solid var(--c-border);border-radius:4px;width:48px;" :style="{opacity:c.metric==='total_count'?'.5':'1'}"><option v-if="c.metric!=='total_count'" value="ms">毫秒</option><option v-if="c.metric!=='total_count'" value="s">秒</option><option v-if="c.metric!=='total_count'" value="min">分钟</option><option value="items">条</option></select>
                </template>
                <template v-if="c.type==='quality'">
                  <span style="font-size:10px;color:var(--c-text-muted);">置信度</span><select v-model="c.operator" style="padding:3px 2px;font-size:10px;border:1px solid var(--c-border);border-radius:4px;width:40px;"><option value="<">&lt;</option><option value="<=">&le;</option></select>
                  <input v-model.number="c.threshold" style="width:46px;padding:3px 4px;border:1px solid;border-radius:4px;font-size:10px;" :style="{borderColor:c.threshold<0||c.threshold>100?'#ef4444':'var(--c-border)'}" placeholder="80" type="number" min="0" max="100"><span style="font-size:10px;color:var(--c-text-muted);">%</span>
                </template>
                <template v-if="c.type==='resource'">
                  <span style="font-size:10px;color:var(--c-text-muted);">Token</span><select v-model="c.operator" style="padding:3px 2px;font-size:10px;border:1px solid var(--c-border);border-radius:4px;width:40px;"><option value=">">&gt;</option><option value=">=">&ge;</option></select>
                  <input v-model.number="c.threshold" style="width:70px;padding:3px 4px;border:1px solid;border-radius:4px;font-size:10px;" :style="{borderColor:c.threshold<0?'#ef4444':'var(--c-border)'}" placeholder="1000000" type="number" min="0"><span style="font-size:10px;color:var(--c-text-muted);">tokens</span>
                </template>
                <span style="flex:1;"></span>
                <span @click="grp.splice(i,1);if(!grp.length)removeAlertGroup(gi)" v-if="grp.length>1" v-html="app.icons.trash" style="width:12px;height:12px;display:inline-flex;cursor:pointer;color:var(--c-text-muted);" title="删除此行"></span>
              </div>
              <button class="btn btn-xs" @click="grp.push({type:'task_status',status:'failed',operator:'>',threshold:0})" :disabled="totalAlertConds>=8" style="width:100%;margin-top:6px;border:1px dashed var(--c-border);border-radius:6px;padding:5px;font-size:10px;color:var(--c-accent);">+ 组内添加条件</button>
            </div>
            <button class="btn btn-sm" @click="addAlertGroup()" :disabled="totalAlertConds>=8" style="width:100%;border:1px dashed var(--c-border);border-radius:8px;padding:8px;font-size:11px;color:var(--c-accent);">+ 添加条件组（{{totalAlertConds}}/8）</button>
          </div>
          <!-- Step 1: 通知方式 -->
          <div v-if="alertWizStep===1"><div style="font-weight:600;font-size:13px;margin-bottom:12px;">配置通知方式 <span style="color:#ef4444;">*</span><span v-if="alertWizChanWarn&&!(alertRuleEdit.channels||[]).length" style="font-size:10px;color:#ef4444;font-weight:400;margin-left:8px;">⚠ 至少选择一个通知渠道</span></div>
            <div v-for="ch in alertChannels" :key="ch.type" style="display:flex;align-items:center;gap:8px;padding:6px 0;"><input type="checkbox" :value="ch.type" v-model="alertRuleEdit.channels" :disabled="!ch.connected" @change="alertWizChanWarn=false"><span style="font-size:13px;">{{ch.name}}</span><span v-if="!ch.connected" style="font-size:10px;color:var(--c-text-muted);">（未配置）</span></div>
            <div style="margin-top:12px;"><div style="font-size:12px;font-weight:600;margin-bottom:4px;">通知内容模板</div><textarea v-model="alertRuleEdit.notification_template" rows="3" style="width:100%;padding:8px;border:1px solid var(--c-border);border-radius:6px;font-size:12px;font-family:SF Mono,monospace;" readonly></textarea><div style="font-size:10px;color:var(--c-text-muted);margin-top:2px;">变量: <span v-pre>{{taskName}} {{status}} {{time}} {{detailUrl}} {{successCount}} {{failedCount}} {{totalCount}} {{progressPct}} {{duration}} {{avgDuration}}</span></div></div>
          </div>
          <!-- Step 2: 高级设置 -->
          <div v-if="alertWizStep===2"><div style="font-weight:600;font-size:13px;margin-bottom:12px;">高级设置</div>
            <div class="form-group"><label class="form-label">规则名称 <span style="color:#ef4444;">*</span></label><input class="form-input" :class="alertWizNameWarn?'input-invalid':''" v-model="alertRuleEdit.name" maxlength="50" @input="alertWizNameWarn=false" :style="{borderColor:alertWizNameWarn?'#ef4444':''}"><div v-if="alertWizNameWarn" style="font-size:11px;color:#ef4444;margin-top:4px;">⚠️ 请输入规则名称</div></div>
            <div class="form-group"><label class="form-label">生效范围</label><select class="form-select" v-model="alertRuleEdit.scope_type"><option value="all">全部任务</option><option value="config">指定配置</option></select></div>
            <div class="form-row"><div class="form-group"><label class="form-label">抑制间隔 (分钟)</label><input class="form-input" type="number" v-model.number="alertRuleEdit.suppress_interval" min="1"></div><div class="form-group"><label class="form-label">最多通知次数</label><input class="form-input" type="number" v-model.number="alertRuleEdit.max_notifications" min="1" max="100"></div></div>
            <div class="form-group"><label class="form-label">启用状态</label><select class="form-select" v-model="alertRuleEdit.enabled"><option :value="true">● 启用</option><option :value="false">○ 停用</option></select></div>
          </div>
        </div>
        <div class="modal-footer" style="display:flex;align-items:center;justify-content:space-between;padding:14px 24px;"><button class="btn btn-sm" v-if="alertWizStep>0" @click="alertWizStep--">← 上一步</button><div style="flex:1;"></div><button class="btn btn-sm" @click="alertRuleEdit=null">取消</button><button class="tool-btn tool-btn-primary" v-if="alertWizStep<2" @click="if(alertWizStep===1&&!(alertRuleEdit.channels||[]).length){alertWizChanWarn=true}else{alertWizChanWarn=false;alertWizStep++;alertWizMaxStep=Math.max(alertWizMaxStep,alertWizStep)}" :disabled="alertWizStep===0&&(!alertRuleEdit.condition_groups||!alertRuleEdit.condition_groups.length||!alertRuleEdit.condition_groups[0].length||!alertCondsValid)">下一步 →</button><button class="tool-btn tool-btn-primary" v-if="alertWizStep===2" @click="(alertRuleEdit.name||'').trim()?saveAlertRule():alertWizNameWarn=true">{{alertRuleEdit.id?'保存修改':'创建规则'}}</button></div>
      </div></div>
      <!-- 渠道编辑器 -->
      <div class="modal-overlay" v-if="alertChannelEdit" @click.self="alertChannelEdit=null"><div class="modal-box" style="max-width:480px;">
        <div :style="{padding:'8px 16px',display:'flex',alignItems:'center',justifyContent:'space-between',background:'linear-gradient(135deg,'+alertChanColor(alertChannelEdit,0.08)+','+alertChanColor(alertChannelEdit,0.04)+')',borderBottom:'2px solid '+alertChanColor(alertChannelEdit,0.2)}"><h3 style="font-size:14px;margin:0;">配置 {{alertChannelEdit.name}}</h3><button class="btn btn-ghost btn-sm" @click="alertChannelEdit=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div>
        <div class="modal-body"><div class="form-group"><label class="form-label">启用</label><select class="form-select" v-model="alertChannelEdit.enabled"><option :value="true">是</option><option :value="false">否</option></select></div>
          <div class="form-group" v-if="alertChannelEdit.type==='wecom'"><label class="form-label">Webhook URL</label><div style="position:relative;"><input class="form-input" :type="showChanUrl?'text':'password'" v-model="alertChannelEdit.config.webhook_url" placeholder="https://qyapi.weixin.qq.com/..." style="padding-right:36px;"><span @click="showChanUrl=!showChanUrl" style="position:absolute;right:8px;top:50%;transform:translateY(-50%);cursor:pointer;color:var(--c-text-muted);width:16px;height:16px;display:inline-flex;" v-html="app.icons.eye"></span></div></div>
          <div class="form-group" v-if="alertChannelEdit.type==='feishu'"><label class="form-label">Webhook URL</label><div style="position:relative;"><input class="form-input" :type="showChanUrl?'text':'password'" v-model="alertChannelEdit.config.webhook_url" placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..." style="padding-right:36px;"><span @click="showChanUrl=!showChanUrl" style="position:absolute;right:8px;top:50%;transform:translateY(-50%);cursor:pointer;color:var(--c-text-muted);width:16px;height:16px;display:inline-flex;" v-html="app.icons.eye"></span></div></div>
          <div class="form-group" v-if="alertChannelEdit.type==='feishu'"><label class="form-label">签名密钥</label><div style="position:relative;"><input class="form-input" :type="showChanKey?'text':'password'" v-model="alertChannelEdit.config.sign_key" placeholder="飞书签名校验密钥" style="padding-right:36px;"><span @click="showChanKey=!showChanKey" style="position:absolute;right:8px;top:50%;transform:translateY(-50%);cursor:pointer;color:var(--c-text-muted);width:16px;height:16px;display:inline-flex;" v-html="app.icons.eye"></span></div></div>
          <template v-if="alertChannelEdit.type==='webhook'">
            <div class="form-group"><label class="form-label">请求方式</label><select class="form-select" v-model="alertChannelEdit.config.method"><option value="POST">POST</option><option value="GET">GET</option><option value="PUT">PUT</option></select></div>
            <div class="form-group"><label class="form-label">请求地址</label><div style="position:relative;"><input class="form-input" :type="showChanUrl?'text':'password'" v-model="alertChannelEdit.config.url" placeholder="https://your-platform.com/api/alert" style="padding-right:36px;"><span @click="showChanUrl=!showChanUrl" style="position:absolute;right:8px;top:50%;transform:translateY(-50%);cursor:pointer;color:var(--c-text-muted);width:16px;height:16px;display:inline-flex;" v-html="app.icons.eye"></span></div></div>
            <div class="form-group"><label class="form-label">请求头（JSON，可选）</label><textarea class="form-textarea" v-model="alertChannelEdit.config.headers_str" rows="2" placeholder='{"Authorization":"Bearer xxx"}' style="font-family:SF Mono,monospace;font-size:11px;"></textarea></div>
            <div class="form-group"><label class="form-label">请求体模板</label><textarea class="form-textarea" v-model="alertChannelEdit.config.body_template" rows="3" placeholder='{"msg":"{{message}}","time":"{{time}}"}' style="font-family:SF Mono,monospace;font-size:11px;"></textarea><div style="font-size:10px;color:var(--c-text-muted);margin-top:2px;">变量: <span v-pre>{{message}} {{taskName}} {{status}} {{time}}</span></div></div>
          </template>
          <template v-if="alertChannelEdit.type==='email'"><div class="form-group"><label class="form-label">SMTP 服务器</label><input class="form-input" v-model="alertChannelEdit.config.smtp_host" placeholder="smtp.example.com"></div><div class="form-row"><div class="form-group"><label class="form-label">端口</label><input class="form-input" type="number" v-model.number="alertChannelEdit.config.smtp_port"></div><div class="form-group"><label class="form-label">用户名</label><input class="form-input" v-model="alertChannelEdit.config.username"></div></div><div class="form-group"><label class="form-label">密码</label><input class="form-input" type="password" v-model="alertChannelEdit.config.password"></div><div class="form-group"><label class="form-label">发件人</label><input class="form-input" v-model="alertChannelEdit.config.from_addr"></div><div class="form-group"><label class="form-label">收件人（逗号分隔）</label><input class="form-input" v-model="alertChannelEdit.config.to_addrs" placeholder="a@b.com,c@d.com"></div></template>
        </div>
        <div class="modal-footer" style="display:flex;align-items:center;justify-content:space-between;"><span v-if="channelTestResult" style="font-size:11px;" :style="{color:channelTestResult.ok?'#10b981':'#ef4444'}">{{channelTestResult.ok?'✅ '+channelTestResult.msg:'❌ '+channelTestResult.msg}}</span><span v-else></span><div style="display:flex;gap:8px;"><button class="btn btn-sm" @click="alertChannelEdit=null">取消</button><button class="btn btn-sm" @click="testAlertChannel(alertChannelEdit)" :style="{color:alertChanColor(alertChannelEdit,0.9)}">测试连接</button><button class="tool-btn tool-btn-primary" @click="saveAlertChannel">保存</button></div></div>
      </div></div>
    </template>

    <!-- ══ 成本管理 ══ -->
    <div v-if="active==='cost'" class="tab-content">
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:14px;"><div><h2>成本管理</h2><p>管理模型计费规则、预算限额与成本统计</p></div><button class="tool-btn tool-btn-primary" @click="openCostEdit(null)"><span v-html="app.icons.edit" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>新增模型</button></div>
      <div class="cost-split" style="display:flex;gap:0;flex:1;min-height:0;">
      <div class="cost-split-left" style="flex:0 0 58%;min-width:420px;overflow:hidden;display:flex;flex-direction:column;padding-right:6px;">
      <div class="stat-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:12px;">
        <div class="stat-card" @click="costFilter='';costPage=1;selectedCostId='';costDetail=null" style="background:linear-gradient(135deg,#f8fafc,#eef2f6);border-left:4px solid #3b82f6;cursor:pointer;padding:10px 12px;"><div class="stat-val" style="font-size:16px;">{{costTotal>0?'¥'+costTotal.toFixed(2):'—'}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#3b82f6;margin-right:6px;"></span>本期总成本</div></div>
        <div class="stat-card" @click="costFilter='';costPage=1;selectedCostId='';costDetail=null" style="background:linear-gradient(135deg,#f5fdf9,#e6f9f0,#d1f5e3);border-left:4px solid #6ee7b7;cursor:pointer;padding:10px 12px;"><div class="stat-val" style="color:#10b981;font-size:16px;">{{costBudgetPct>0?costBudgetPct.toFixed(1)+'%':'—'}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#10b981;margin-right:6px;"></span>预算使用率</div></div>
        <div class="stat-card" @click="costFilter=costFilter==='alert'?'':'alert';costPage=1;selectedCostId='';costDetail=null" style="background:linear-gradient(135deg,#fffcf5,#fef6e0,#fde9b0);border-left:4px solid #f59e0b;cursor:pointer;padding:10px 12px;"><div class="stat-val" style="color:#d97706;font-size:16px;">{{costAlertCount}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#f59e0b;margin-right:6px;"></span>预警模型数</div></div>
        <div class="stat-card" @click="costFilter='';costPage=1;selectedCostId='';costDetail=null" style="background:linear-gradient(135deg,#f5f3ff,#ede9fe,#ddd6fe);border-left:4px solid #8b5cf6;cursor:pointer;padding:10px 12px;"><div class="stat-val" style="color:#7c3aed;font-size:16px;">{{costStats.total_calls||0}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#8b5cf6;margin-right:6px;"></span>累计调用</div></div>
      </div>
      <div class="btn-group" style="margin-bottom:12px;">
        <select v-model="costProvFilter" @change="costPage=1" style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:110px;"><option value="">全部提供商</option><option value="deepseek">深度求索</option><option value="anthropic">Anthropic</option><option value="openai">OpenAI</option><option value="internal">内部模型</option><option value="other">其他</option></select>
        <select v-model="costModeFilter" @change="costPage=1" style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:130px;"><option value="">全部计费模式</option><option value="token">Token 计量</option><option value="token_media">Token+多媒体</option><option value="request">按请求计量</option><option value="duration">按推理时长</option><option value="periodic">周期定额</option></select>
        <select v-model="costFilter" @change="costPage=1" style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:100px;"><option value="">全部状态</option><option value="enabled">启用</option><option value="disabled">停用</option><option value="alert">预警</option></select>
        <input v-model="costSearch" @input="costPage=1" placeholder="搜索模型名称..." style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:180px;">
      </div>
      <div class="card fill" style="overflow:hidden;">
        <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table>
          <thead><tr><th style="width:30px;"></th><th>模型名称</th><th>提供商</th><th style="text-align:center;">计费模式</th><th>周期花费</th><th>预算使用率</th><th>状态</th><th style="width:130px;">操作</th></tr></thead><tbody>
            <tr v-for="m in pagedCostModels" :key="m.id" style="height:34px;cursor:pointer;" :class="{'cost-row-selected':selectedCostId===m.id}" :style="{opacity:m.enabled?'1':'.55'}" @click="selectedCostId=selectedCostId===m.id?'':m.id;costDetail=m;costDetailTab='basic';if(selectedCostId)loadCostRecords()">
              <td @click.stop><input type="checkbox" :value="m.id" v-model="costSelectedIds" style="width:13px;height:13px;"></td>
              <td style="font-weight:500;font-size:12px;">{{m.name}}<div style="font-size:10px;color:var(--c-text-muted);">{{m.id}}</div></td>
              <td style="font-size:12px;">{{costProvLabel(m.provider)}}</td>
              <td style="font-size:11px;color:var(--c-text-muted);text-align:center;">{{costPricingLabel(m.pricing_mode)}}</td>
              <td style="font-size:11px;">{{m.month_cost>0?'¥'+m.month_cost.toFixed(2):'—'}}</td>
              <td><div class="progress" style="height:6px;width:80px;display:inline-block;vertical-align:middle;margin-right:6px;"><div class="progress-bar" :class="(m.budget_usage_pct||0)>=80?'warning':(m.budget_usage_pct||0)>=100?'danger':'success'" :style="{width:Math.min(100,m.budget_usage_pct||0)+'%'}"></div></div><span style="font-size:10px;color:var(--c-text-muted);">{{(m.budget_usage_pct||0)>0?(m.budget_usage_pct||0).toFixed(1)+'%':'—'}}</span></td>
              <td><span :style="{color:m.enabled?'#10b981':'#d1d5db'}">● {{m.enabled?'启用':'停用'}}</span></td>
              <td @click.stop><div class="btn-group"><button class="btn btn-xs btn-icon hover-blue" @click="openCostEdit(m)" title="编辑" v-html="app.icons.edit"></button><button class="btn btn-xs btn-icon" @click="toggleCostModel(m)" :class="m.enabled?'hover-orange':'hover-green'" :title="m.enabled?'停用':'启用'" v-html="m.enabled?app.icons.pause:app.icons.play"></button></div></td>
            </tr>
          </tbody></table></div>
        <div v-if="costModels.length===0" style="text-align:center;padding:40px;color:var(--c-text-muted);">暂无模型配置</div>
      </div>
      <div v-if="costSelectedIds.length>0" style="position:fixed;bottom:24px;left:50%;transform:translateX(-50%);background:var(--c-surface);border-radius:14px;padding:12px 24px;box-shadow:0 8px 32px rgba(0,0,0,.12);z-index:50;display:flex;align-items:center;gap:16px;border:1px solid var(--c-border);"><span style="font-size:13px;font-weight:600;">已选 {{costSelectedIds.length}} 项</span><button class="btn btn-sm" @click="costSelectedIds=[]">取消选择</button></div>
      <div v-if="costTotalPages>1" class="pagination" style="margin-top:auto;display:flex;align-items:center;justify-content:center;gap:6px;padding:6px 0;"><button :disabled="costPage<=1" @click="costPage--" style="border-radius:6px;font-size:11px;padding:3px 10px;">◀</button><span style="font-size:11px;color:var(--c-text-muted);">{{costPage}}/{{costTotalPages}}</span><button :disabled="costPage>=costTotalPages" @click="costPage++" style="border-radius:6px;font-size:11px;padding:3px 10px;">▶</button></div>
      </div>
      <div class="cost-split-divider" style="width:3px;cursor:col-resize;background:var(--c-border-light);border-radius:2px;flex-shrink:0;"></div>
      <div class="cost-split-right" style="flex:1;min-width:340px;overflow:hidden;display:flex;flex-direction:column;padding-left:6px;">
      <cost-octopus v-if="!selectedCostId"></cost-octopus>
      <div v-if="selectedCostId&&costDetail" class="card fill" style="overflow:hidden;border-radius:10px;margin-bottom:0;">
        <div style="display:flex;align-items:center;padding:10px 14px;border-bottom:1px solid var(--c-border-light);background:var(--c-surface-alt);gap:8px;"><span style="font-weight:600;font-size:13px;flex:1;">{{costDetail.name}} 详情</span><span @click="selectedCostId='';costDetail=null" style="cursor:pointer;font-size:12px;color:var(--c-text-muted);" title="关闭">✕</span></div>
        <div style="display:flex;border-bottom:1px solid var(--c-border-light);"><div v-for="ct in [{k:'basic',l:'基础信息'},{k:'records',l:'成本明细'}]" :key="ct.k" @click="costDetailTab=ct.k;if(ct.k==='records')loadCostRecords()" style="padding:7px 14px;cursor:pointer;font-size:12px;font-weight:600;" :style="{color:costDetailTab===ct.k?'var(--c-accent)':'var(--c-text-secondary)',borderBottom:costDetailTab===ct.k?'2px solid var(--c-accent)':'2px solid transparent'}">{{ct.l}}</div></div>
        <div style="padding:12px 14px;flex:1;min-height:0;display:flex;flex-direction:column;">
          <div v-if="costDetailTab==='basic'" style="overflow-y:auto;flex:1;min-height:0;">
            <div class="cost-info-card">
              <div class="cost-info-card-title"><span v-html="app.icons.info||''" style="display:inline-flex;color:var(--c-text);margin-right:3px;"></span>基础信息</div>
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px 16px;">
                <div><span style="font-size:10px;color:var(--c-text-muted);">模型标识</span><div style="font-size:13px;font-weight:600;">{{costDetail.identifier}}</div></div>
                <div><span style="font-size:10px;color:var(--c-text-muted);">提供商</span><div style="font-size:13px;">{{costProvLabel(costDetail.provider)}}</div></div>
                <div><span style="font-size:10px;color:var(--c-text-muted);">计费模式</span><div style="font-size:13px;">{{costPricingLabel(costDetail.pricing_mode)}}</div></div>
                <div><span style="font-size:10px;color:var(--c-text-muted);">结算币种</span><div style="font-size:13px;">{{costDetail.currency||'CNY'}}</div></div>
                <div><span style="font-size:10px;color:var(--c-text-muted);">上下文限制</span><div style="font-size:13px;">{{costDetail.context_limit||4096}} tokens</div></div>
                <div><span style="font-size:10px;color:var(--c-text-muted);">最大输出</span><div style="font-size:13px;">{{costDetail.max_output_tokens||8192}} tokens</div></div>
                <div><span style="font-size:10px;color:var(--c-text-muted);">超时 / 重试</span><div style="font-size:13px;">{{costDetail.timeout||60}}s / {{costDetail.max_retries||3}}次</div></div>
                <div><span style="font-size:10px;color:var(--c-text-muted);">状态</span><div style="font-size:13px;"><span :style="{color:costDetail.enabled?'#10b981':'#d1d5db'}">● {{costDetail.enabled?'启用':(costDetail.blocked_reason?'⏸️ 预算暂停':'停用')}}</span></div></div>
              </div>
            </div>
            <div class="cost-info-card">
              <div class="cost-info-card-title"><span v-html="app.icons.zap" style="display:inline-flex;color:var(--c-text);margin-right:3px;"></span>价格档位</div>
              <div v-if="costDetail.pricing_mode==='token'||costDetail.pricing_mode==='token_media'" style="font-size:12px;line-height:2.2;">
                <div style="display:flex;justify-content:space-between;"><span>输入单价</span><b>{{costDetail.currency==='USD'?'$':'¥'}}{{(costDetail.input_price||0).toFixed(2)}}</b></div>
                <div style="display:flex;justify-content:space-between;"><span>输出单价</span><b>{{costDetail.currency==='USD'?'$':'¥'}}{{(costDetail.output_price||0).toFixed(2)}}</b></div>
                <div style="font-size:10px;color:var(--c-text-muted);text-align:right;">单位：{{costDetail.price_unit||'1M'}} tokens</div>
              </div>
              <div v-if="costDetail.pricing_mode=='token_media'" style="font-size:12px;line-height:2.2;border-top:1px dashed var(--c-border-light);margin-top:6px;padding-top:6px;"><div style="display:flex;justify-content:space-between;"><span>图片单价</span><b>{{costDetail.currency==='USD'?'$':'¥'}}{{(costDetail.image_price||0).toFixed(4)}}</b></div><div style="font-size:10px;color:var(--c-text-muted);text-align:right;">单位：张</div></div>
              <div v-if="costDetail.pricing_mode=='request'" style="font-size:13px;"><div style="display:flex;justify-content:space-between;"><span>请求单价</span><b>{{costDetail.currency==='USD'?'$':'¥'}}{{(costDetail.request_price||0).toFixed(4)}}</b></div></div>
              <div v-if="costDetail.pricing_mode=='duration'" style="font-size:13px;"><div style="display:flex;justify-content:space-between;"><span>推理单价</span><b>{{costDetail.currency==='USD'?'$':'¥'}}{{(costDetail.duration_price||0).toFixed(6)}}</b></div><div style="font-size:10px;color:var(--c-text-muted);text-align:right;">单位：秒</div></div>
              <div v-if="costDetail.pricing_mode=='periodic'" style="font-size:13px;"><div style="display:flex;justify-content:space-between;"><span>固定成本</span><b>{{costDetail.currency==='USD'?'$':'¥'}}{{(costDetail.periodic_cost||0).toFixed(2)}}</b></div><div style="font-size:10px;color:var(--c-text-muted);text-align:right;">单位：月</div></div>
            </div>
            <div class="cost-info-card">
              <div class="cost-info-card-title"><span v-html="app.icons.chart" style="display:inline-flex;color:var(--c-text);margin-right:3px;"></span>预算预警</div>
              <div style="display:flex;gap:10px;margin-bottom:8px;">
                <div style="flex:1;text-align:center;"><div style="font-size:10px;color:var(--c-text-muted);">{{(costDetail.budget_period||'monthly')==='daily'?'日预算':(costDetail.budget_period||'monthly')==='weekly'?'周预算':'月预算'}}</div><div style="font-size:18px;font-weight:700;">{{costDetail.currency==='USD'?'$':'¥'}}{{((costDetail.budget_limit||costDetail.monthly_budget||0)).toFixed(2)}}</div></div>
                <div style="flex:1;text-align:center;"><div style="font-size:10px;color:var(--c-text-muted);">已消耗</div><div style="font-size:18px;font-weight:700;" :style="{color:(costDetail.budget_usage_pct||0)>=80?'#f59e0b':''}">{{costDetail.currency==='USD'?'$':'¥'}}{{(costDetail.month_cost||0).toFixed(2)}}</div></div>
                <div style="flex:1;text-align:center;"><div style="font-size:10px;color:var(--c-text-muted);">使用率</div><div style="font-size:18px;font-weight:700;" :style="{color:(costDetail.budget_usage_pct||0)>=80?'#f59e0b':'#10b981'}">{{(costDetail.budget_usage_pct||0).toFixed(1)}}%</div></div>
              </div>
              <div class="progress" style="margin:6px 0;"><div class="progress-bar" :class="(costDetail.budget_usage_pct||0)>=80?'warning':(costDetail.budget_usage_pct||0)>=100?'danger':'success'" :style="{width:Math.min(100,costDetail.budget_usage_pct||0)+'%'}"></div></div>
              <div v-if="(costDetail.budget_usage_pct||0)>=80" style="margin-top:4px;padding:5px 10px;background:#fffbeb;border-radius:6px;font-size:11px;color:#92400e;">⚠️ 已超 {{(costDetail.budget_usage_pct||0)>=100?'100':'80'}}% 预警线</div>
              <div style="margin-top:10px;display:flex;gap:12px;font-size:10.5px;color:var(--c-text-muted);">
                <div style="flex:1;" v-if="costDetail.warn_enabled"><span style="color:#f59e0b;">⚠️ 预警</span> {{costDetail.warn_type==='percent'?costDetail.warn_value+'%':'¥'+costDetail.warn_value}}<span v-if="(costDetail.warn_channels||[]).length"> → {{costDetail.warn_channels.join(',')}}</span></div>
                <div style="flex:1;" v-if="costDetail.limit_enabled"><span style="color:#ef4444;">🛑 限额</span> {{costDetail.limit_type==='percent'?costDetail.limit_value+'%':'¥'+costDetail.limit_value}} · {{({alert:'仅告警',throttle:'访问限流',block:'暂停调用',fallback:'自动降级'})[costDetail.limit_action]||costDetail.limit_action}}<span v-if="(costDetail.limit_channels||[]).length"> → {{costDetail.limit_channels.join(',')}}</span></div>
              </div>
            </div>
          </div>
          <div v-if="costDetailTab==='records'" style="display:flex;flex-direction:column;flex:1;min-height:0;">
            <div style="display:flex;align-items:center;gap:8px;margin-bottom:8px;flex-shrink:0;"><span style="font-size:11px;font-weight:500;color:var(--c-text-muted);">时间范围</span><select v-model="costRecordDays" @change="loadCostRecords()" style="padding:3px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;"><option :value="1">今日</option><option :value="7" selected>近7天</option><option :value="30">本月</option></select><span style="flex:1;"></span><span style="font-size:10px;color:var(--c-text-muted);">{{costRecords.length}} 条记录</span></div>
            <!-- 图表区 -->
            <div v-if="costRecords.length>0" style="display:flex;flex-direction:column;gap:8px;margin-bottom:8px;flex-shrink:0;">
              <div style="position:relative;background:var(--c-surface-alt);border-radius:8px;border:1px solid var(--c-border-light);height:180px;"><span style="position:absolute;top:8px;left:12px;font-size:11px;font-weight:600;color:var(--c-text-muted);z-index:5;pointer-events:none;">每日成本趋势 · ¥{{costRecordsTotalCost}}</span><div id="costTrendChart" style="width:100%;height:100%;"></div></div>
              <div style="display:flex;gap:8px;">
                <div style="position:relative;flex:1;background:var(--c-surface-alt);border-radius:8px;border:1px solid var(--c-border-light);height:180px;"><span style="position:absolute;top:8px;left:12px;font-size:11px;font-weight:600;color:var(--c-text-muted);z-index:5;pointer-events:none;">API 调用次数 · {{costRecordsTotalCalls}} 次</span><div id="costCallChart" style="width:100%;height:100%;"></div></div>
                <div style="position:relative;flex:1;background:var(--c-surface-alt);border-radius:8px;border:1px solid var(--c-border-light);height:180px;"><span style="position:absolute;top:8px;left:12px;font-size:11px;font-weight:600;color:var(--c-text-muted);z-index:5;pointer-events:none;">Token 消耗量 · {{costRecordsTotalTokens}}</span><div id="costTokenChart" style="width:100%;height:100%;"></div></div>
              </div>
            </div>
            <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table><thead style="position:sticky;top:0;z-index:2;background:var(--c-surface);"><tr><th>用户</th><th>场景</th><th>输入</th><th>输出</th><th>耗时</th><th>成本</th><th>状态</th><th>时间</th></tr></thead><tbody>
              <tr v-for="cr in costRecords" :key="cr.id" style="height:26px;font-size:10.5px;"><td>{{cr.username||'—'}}</td><td>{{cr.task_name?cr.task_name.slice(0,12):'—'}}</td><td>{{cr.input_tokens||0}}</td><td>{{cr.output_tokens||0}}</td><td style="color:var(--c-text-muted);">{{cr.duration_ms?cr.duration_ms+'ms':'—'}}</td><td>¥{{(cr.cost||0).toFixed(6)}}</td><td :style="{color:cr.status==='success'?'#10b981':'#ef4444'}">{{cr.status||'—'}}</td><td style="color:var(--c-text-muted);">{{(cr.created_at||'').slice(5,16)}}</td></tr>
            </tbody></table></div>
            <div v-if="costRecords.length===0" style="text-align:center;padding:20px;color:var(--c-text-muted);font-size:12px;">暂无调用记录</div>
          </div>
        </div>
      </div>
      </div>
      </div>
    </div>

    <!-- ══ 审核管理 ══ -->
    <div v-if="active==='review'" class="tab-content">
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:14px;"><div><h2>审核管理</h2><p>配置审核规则、分配审核人、追踪审核质量</p></div><button class="tool-btn tool-btn-primary" @click="openReviewRuleEdit(null)">新增规则</button></div>
      <div class="stat-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:16px;">
        <div class="stat-card" style="background:linear-gradient(135deg,#fefafa,#fef0f0,#fdd5d5);box-shadow:0 8px 24px -4px rgba(239,68,68,.2);border-left:4px solid #fca5a5;"><div class="stat-val" style="color:#dc2626;">{{reviewStats.pending||0}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#ef4444;margin-right:6px;"></span>待审核</div></div>
        <div class="stat-card" style="background:linear-gradient(135deg,#f5fdf9,#e6f9f0,#d1f5e3);box-shadow:0 8px 24px -4px rgba(16,185,129,.25);border-left:4px solid #6ee7b7;"><div class="stat-val" style="color:#10b981;">{{reviewStats.today_reviewed||0}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#10b981;margin-right:6px;"></span>今日已审核</div></div>
        <div class="stat-card" style="background:linear-gradient(135deg,#f5fdfd,#e6f9fa,#d0f2f5);box-shadow:0 8px 24px -4px rgba(6,182,212,.2);border-left:4px solid #67e8f9;"><div class="stat-val" style="color:#0891b2;">{{reviewStats.pass_rate||0}}%</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#06b6d4;margin-right:6px;"></span>审核通过率</div></div>
        <div class="stat-card" style="background:linear-gradient(135deg,#f5f3ff,#ede9fe,#ddd6fe);box-shadow:0 8px 24px -4px rgba(139,92,246,.2);border-left:4px solid #a78bfa;"><div class="stat-val" style="color:#7c3aed;">{{reviewStats.avg_duration>0?(reviewStats.avg_duration/60).toFixed(1)+' min':'—'}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#8b5cf6;margin-right:6px;"></span>平均审核耗时</div></div>
      </div>
      <div style="display:flex;border-bottom:2px solid var(--c-border-light);margin-bottom:12px;">
        <div v-for="rt in [{k:'rules',l:'审核规则'},{k:'auditors',l:'审核员'},{k:'stats',l:'审核统计'},{k:'logs',l:'操作日志'}]" :key="rt.k" @click="reviewSubTab=rt.k;if(rt.k==='stats')_delay(renderReviewTrend,100);if(rt.k==='logs')loadReviewLogs()" style="padding:8px 16px;cursor:pointer;font-size:13px;font-weight:500;" :style="{color:reviewSubTab===rt.k?'var(--c-accent)':'var(--c-text-secondary)',borderBottom:reviewSubTab===rt.k?'2px solid var(--c-accent)':'2px solid transparent'}">{{rt.l}}</div>
      </div>
      <!-- 审核规则 Tab -->
      <div v-if="reviewSubTab==='rules'" class="card fill" style="overflow:hidden;">
        <div class="btn-group" style="padding:8px 12px;border-bottom:1px solid var(--c-border-light);"><select v-model="rvFilter" @change="rvPage=1" style="margin-left:auto;padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:120px;"><option value="">全部类型</option><option v-for="c in allConfigs" :value="c.id">{{c.name}}</option></select><select v-model="rvStatusFilter" @change="rvPage=1" style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:100px;"><option value="">全部状态</option><option value="enabled">启用</option><option value="disabled">停用</option></select><input v-model="rvSearch" @input="rvPage=1" placeholder="搜索规则..." style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:160px;"></div>
        <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table><thead><tr><th>规则名称</th><th>适用配置</th><th>触发条件</th><th>审核人</th><th>状态</th><th style="width:130px;">操作</th></tr></thead><tbody>
          <tr v-for="r in pagedReviewRules" :key="r.id" style="height:34px;" :style="{opacity:r.enabled?'1':'.5'}"><td style="font-weight:500;font-size:12px;">{{r.name}}</td><td style="font-size:11px;color:var(--c-text-muted);">{{rvConfigLabel(r)}}</td><td style="font-size:11px;color:var(--c-text-muted);">{{r.trigger_mode==='all'?'全部结果':r.trigger_mode==='any'?'任一条件':'手动触发'}}</td><td style="font-size:11px;">{{r.primary_auditor||'—'}}<span v-if="r.backup_auditors&&r.backup_auditors.length"> 等{{r.backup_auditors.length+1}}人</span></td><td><span :style="{color:r.enabled?'#10b981':'#d1d5db'}">● {{r.enabled?'启用':'停用'}}</span></td><td><div class="btn-group"><button class="btn btn-xs btn-icon hover-blue" @click="openReviewRuleEdit(r)" title="编辑" v-html="app.icons.edit"></button><button class="btn btn-xs btn-icon" @click="toggleReviewRule(r)" :class="r.enabled?'hover-orange':'hover-green'" :title="r.enabled?'停用':'启用'" v-html="r.enabled?app.icons.pause:app.icons.play"></button><button class="btn btn-xs btn-icon hover-red" v-if="!r.enabled" @click="deleteReviewRule(r)" title="删除" v-html="app.icons.trash"></button></div></td></tr>
        </tbody></table></div>
        <div v-if="reviewRules.length===0" style="text-align:center;padding:40px;color:var(--c-text-muted);">暂无审核规则</div>
      </div>
      <!-- 审核员 Tab -->
      <div v-if="reviewSubTab==='auditors'" class="card fill" style="overflow:hidden;">
        <div style="padding:8px 12px;border-bottom:1px solid var(--c-border-light);display:flex;justify-content:flex-end;"><button class="tool-btn tool-btn-primary" @click="openAuditorEdit(null)">添加审核员</button></div>
        <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table><thead><tr><th>审核员</th><th>负责配置</th><th>日上限</th><th>当前待审</th><th>今日已审</th><th>平均耗时</th><th>状态</th><th style="width:100px;">操作</th></tr></thead><tbody>
          <tr v-for="a in reviewAuditors" :key="a.username" style="height:34px;"><td style="font-weight:500;font-size:12px;">{{a.username}}</td><td style="font-size:11px;color:var(--c-text-muted);">{{(a.config_types||[]).join(', ')||'—'}}</td><td style="font-size:11px;">{{a.daily_limit||'—'}}</td><td style="font-size:11px;font-weight:500;" :style="{color:(a.current_pending||0)>=20?'#ef4444':(a.current_pending||0)>=10?'#f59e0b':''}">{{a.current_pending||0}}</td><td style="font-size:11px;">{{a.today_reviewed||0}}</td><td style="font-size:11px;">{{a.avg_duration_sec>0?(a.avg_duration_sec/60).toFixed(1)+'min':'—'}}</td><td><span :style="{color:a.status==='online'?'#10b981':a.status==='overload'?'#f59e0b':'#d1d5db'}">{{a.status==='online'?'● 在岗':a.status==='overload'?'⚠️ 过载':'○ 离岗'}}</span></td><td><div class="btn-group"><button class="btn btn-xs btn-icon hover-blue" @click="openAuditorEdit(a)" title="编辑" v-html="app.icons.edit"></button></div></td></tr>
        </tbody></table></div>
        <div v-if="reviewAuditors.length===0" style="text-align:center;padding:40px;color:var(--c-text-muted);">暂无审核员配置</div>
      </div>
      <!-- 审核统计 Tab -->
      <div v-if="reviewSubTab==='stats'" class="review-stats-split" style="display:flex;flex:1;min-height:0;border:1px solid var(--c-border);border-radius:10px;background:var(--c-surface);overflow:hidden;">
        <div class="review-stats-left" style="flex:1;min-width:0;display:flex;flex-direction:column;min-height:0;">
          <div style="font-weight:600;font-size:12px;margin-bottom:8px;padding:12px 12px 0;flex-shrink:0;">按任务汇总</div>
          <div style="flex:1;min-height:0;overflow-y:auto;padding:0 12px 12px;"><table><thead style="position:sticky;top:0;z-index:2;background:var(--c-surface);"><tr><th>任务名称</th><th style="text-align:center;">总量</th><th style="text-align:center;">待审</th><th style="text-align:center;">已审</th><th style="text-align:center;">通过率</th></tr></thead><tbody>
            <tr v-for="t in reviewTaskSummary" :key="t.task_id" style="height:30px;font-size:11px;"><td>{{t.task_name||'—'}}</td><td style="text-align:center;">{{t.total}}</td><td style="text-align:center;color:#f59e0b;font-weight:500;">{{t.pending||0}}</td><td style="text-align:center;color:#10b981;">{{t.approved||0}}</td><td style="text-align:center;">{{t.total?Math.min(100,Math.round((t.approved||0)/t.total*100))+'%':'—'}}</td></tr>
          </tbody></table></div>
          <div v-if="!reviewTaskSummary.length" style="text-align:center;padding:20px;color:var(--c-text-muted);font-size:12px;">暂无审核记录</div>
        </div>
        <div class="review-stats-divider" style="width:5px;cursor:col-resize;background:var(--c-border-light);border-radius:2px;flex-shrink:0;transition:background .15s;" @mouseenter="$event.target.style.background='var(--c-accent)'" @mouseleave="$event.target.style.background='var(--c-border-light)'"></div>
        <div class="review-stats-right" style="flex:1.2;min-width:240px;padding:12px;display:flex;flex-direction:column;">
          <div style="font-weight:600;font-size:12px;margin-bottom:8px;">审核趋势 (近7天)</div>
          <div id="reviewTrendChart" style="flex:1;min-height:200px;"></div>
        </div>
      </div>
      <!-- 操作日志 Tab -->
      <div v-if="reviewSubTab==='logs'" class="card fill" style="overflow:hidden;">
        <div style="display:flex;align-items:center;padding:8px 12px;border-bottom:1px solid var(--c-border-light);gap:8px;"><span style="font-size:11px;font-weight:500;color:var(--c-text-muted);">时间范围</span><select v-model="rvLogDays" @change="loadReviewLogs()" style="padding:3px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;"><option :value="1">今日</option><option :value="7">近7天</option><option :value="30" selected>近30天</option></select><span style="flex:1;"></span><span style="font-size:10px;color:var(--c-text-muted);">{{reviewLogs.length}} 条</span></div>
        <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table><thead style="position:sticky;top:0;z-index:2;background:var(--c-surface);"><tr><th>时间</th><th>操作人</th><th>动作</th><th>任务名</th><th>文件名</th><th>详情</th></tr></thead><tbody>
          <tr v-for="l in reviewLogs" :key="l.id" style="height:28px;font-size:11px;"><td style="color:var(--c-text-muted);white-space:nowrap;">{{(l.created_at||'').slice(5,16)}}</td><td>{{l.username||'—'}}</td><td><span :style="{color:({create_rule:'#3b82f6',edit_rule:'#6366f1',delete_rule:'#ef4444',approve:'#10b981',reject:'#ef4444',correct:'#f59e0b',transfer:'#8b5cf6',timeout:'#94a3b8'})[l.action]||'#6b7280',fontWeight:500}">{{({create_rule:'创建规则',edit_rule:'编辑规则',delete_rule:'删除规则',approve:'通过',reject:'驳回',correct:'修正',transfer:'转派',timeout:'超时',undo:'撤回',add_auditor:'添加审核员',import:'导入'})[l.action]||l.action}}</span></td><td>{{rvLogTaskName(l)}}</td><td style="color:var(--c-text-muted);max-width:160px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="rvLogFileName(l)">{{rvLogFileName(l)||'—'}}</td><td style="color:var(--c-text-muted);max-width:160px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="l.detail">{{l.detail||'—'}}</td></tr>
        </tbody></table></div>
        <div v-if="reviewLogs.length===0" style="text-align:center;padding:40px;color:var(--c-text-muted);font-size:12px;">暂无操作日志</div>
      </div>
    </div>

    <!-- ══ 调度策略 ══ -->
    <div v-if="active==='schedule'" class="tab-content">
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:14px;"><div><h2>调度管理</h2><p>配置任务优先级与并发限流策略</p></div><button class="tool-btn tool-btn-primary" @click="openSchedEdit(null)">新增策略</button></div>
      <div class="stat-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:16px;">
        <div class="stat-card" style="background:linear-gradient(135deg,#eff6ff,#dbeafe);box-shadow:0 8px 24px -4px rgba(59,130,246,.2);border-left:4px solid #3b82f6;"><div class="stat-val" style="color:#2563eb;">{{schedStats.running||0}}</div><div class="stat-lbl">运行中</div></div>
        <div class="stat-card" style="background:linear-gradient(135deg,#fff7ed,#fef3c7);box-shadow:0 8px 24px -4px rgba(249,115,22,.2);border-left:4px solid #f59e0b;"><div class="stat-val" style="color:#d97706;">{{schedStats.queued||0}}</div><div class="stat-lbl">排队中</div></div>
        <div class="stat-card" style="background:linear-gradient(135deg,#f5fdf9,#e6f9f0,#d1f5e3);box-shadow:0 8px 24px -4px rgba(16,185,129,.25);border-left:4px solid #6ee7b7;"><div class="stat-val" style="color:#10b981;">{{schedStats.completed_today||0}}</div><div class="stat-lbl">今日完成</div></div>
        <div class="stat-card" style="background:linear-gradient(135deg,#f5f3ff,#ede9fe,#ddd6fe);box-shadow:0 8px 24px -4px rgba(139,92,246,.2);border-left:4px solid #a78bfa;"><div class="stat-val" style="color:#7c3aed;">{{schedStats.utilization||0}}%</div><div class="stat-lbl">资源利用率</div></div>
      </div>
      <div style="display:flex;border-bottom:2px solid var(--c-border-light);margin-bottom:12px;">
        <div v-for="st in [{k:'policies',l:'调度策略'},{k:'monitor',l:'资源监控'}]" :key="st.k" @click="schedTab=st.k;if(st.k==='monitor'){_delay(renderSchedTrend,300)}" style="padding:8px 16px;cursor:pointer;font-size:13px;font-weight:500;" :style="{color:schedTab===st.k?'var(--c-accent)':'var(--c-text-secondary)',borderBottom:schedTab===st.k?'2px solid var(--c-accent)':'2px solid transparent'}">{{st.l}}</div>
      </div>
      <!-- 调度策略 Tab -->
      <div v-if="schedTab==='policies'" class="card fill" style="overflow:hidden;">
        <div class="btn-group" style="padding:8px 12px;border-bottom:1px solid var(--c-border-light);"><select v-model="spFilter" @change="spPage=1" style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:120px;"><option value="">全部类型</option><option value="priority">优先级</option><option value="rate_limit">限流</option></select><select v-model="spStatusFilter" @change="spPage=1" style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:100px;"><option value="">全部状态</option><option value="enabled">启用</option><option value="disabled">停用</option></select><input v-model="spSearch" @input="spPage=1" placeholder="搜索策略..." style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:150px;"></div>
        <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table><thead><tr><th style="width:30px;"></th><th>策略名称</th><th>类型</th><th>配置摘要</th><th>状态</th><th style="width:130px;">操作</th></tr></thead><tbody>
          <tr v-for="p in pagedSchedPolicies" :key="p.id" style="height:34px;" :style="{opacity:p.enabled?'1':'.5'}"><td><input type="checkbox" :value="p.id" v-model="spSelectedIds" style="width:13px;height:13px;"></td><td style="font-weight:500;font-size:12px;">{{p.name}}</td><td style="font-size:11px;">{{spTypeLabel(p.policy_type)}}</td><td style="font-size:11px;color:var(--c-text-muted);">{{spSummary(p)}}</td><td><span :style="{color:p.enabled?'#10b981':'#d1d5db'}">● {{p.enabled?'启用':'停用'}}</span></td><td><div class="btn-group"><button class="btn btn-xs btn-icon hover-blue" @click="openSchedEdit(p)" title="编辑" v-html="app.icons.edit"></button><button class="btn btn-xs btn-icon" @click="toggleSchedPolicy(p)" :class="p.enabled?'hover-orange':'hover-green'" :title="p.enabled?'停用':'启用'" v-html="p.enabled?app.icons.pause:app.icons.play"></button><button class="btn btn-xs btn-icon hover-red" v-if="!p.enabled" @click="deleteSchedPolicy(p)" title="删除" v-html="app.icons.trash"></button></div></td></tr>
        </tbody></table></div>
        <div v-if="schedPolicies.length===0" style="text-align:center;padding:40px;color:var(--c-text-muted);">暂无调度策略</div>
      </div>
      <!-- 资源监控 Tab -->
      <div v-if="schedTab==='monitor'" class="card" style="overflow:hidden;flex:1;display:flex;flex-direction:column;">
        <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:12px;padding:16px 20px;">
          <div style="text-align:center;padding:12px;background:#eff6ff;border-radius:8px;"><div style="font-size:22px;font-weight:700;color:#3b82f6;">{{schedStats.running||0}}</div><div style="font-size:10px;color:var(--c-text-muted);">运行中任务</div></div>
          <div style="text-align:center;padding:12px;background:#fffbeb;border-radius:8px;"><div style="font-size:22px;font-weight:700;color:#d97706;">{{schedStats.queued||0}}</div><div style="font-size:10px;color:var(--c-text-muted);">排队中任务</div></div>
          <div style="text-align:center;padding:12px;background:#f0fdf4;border-radius:8px;"><div style="font-size:22px;font-weight:700;color:#10b981;">{{schedStats.completed_today||0}}</div><div style="font-size:10px;color:var(--c-text-muted);">今日完成</div></div>
          <div style="text-align:center;padding:12px;background:#f5f3ff;border-radius:8px;"><div style="font-size:22px;font-weight:700;color:#8b5cf6;">{{allTasks.filter(t=>t.status==='running').length}}</div><div style="font-size:10px;color:var(--c-text-muted);">活跃任务数</div></div>
        </div>
        <div style="flex:1;min-height:0;overflow-y:auto;padding:0 20px 16px;">
          <div style="font-weight:600;font-size:12px;margin-bottom:8px;">24小时执行趋势</div>
          <div id="schedTrendChart" style="width:100%;height:180px;"></div>
          <div style="font-weight:600;font-size:12px;margin:14px 0 8px;">用户资源使用</div>
          <div id="schedUserChart" style="width:100%;height:200px;"></div>
        </div>
      </div>
      <!-- 调度策略编辑 Modal -->
      <div v-if="schedEdit" class="modal-overlay" @click.self="schedEdit=null"><div class="modal-box" style="max-width:560px"><div class="modal-header"><h3>{{schedEdit.id?'编辑':'新建'}}调度策略</h3><button class="btn btn-ghost btn-sm" @click="schedEdit=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div><div class="modal-body">
        <div class="form-group"><label class="form-label">策略名称 <span style="color:var(--c-danger);">*</span></label><input class="form-input" v-model="schedEdit.name" maxlength="64" placeholder="例：通用限流策略"></div>
        <div class="form-row"><div class="form-group"><label class="form-label">策略类型</label><select class="form-select" v-model="schedEdit.policy_type"><option value="rate_limit">限流策略</option></select></div><div class="form-group"><label class="form-label">状态</label><select class="form-select" v-model="schedEdit.enabled"><option :value="true">● 启用</option><option :value="false">○ 停用</option></select></div></div>
        <div v-if="schedEdit.policy_type==='rate_limit'">
          <div class="form-row"><div class="form-group"><label class="form-label">最大并发数 <span style="color:var(--c-danger);">*</span></label><input class="form-input" type="number" v-model.number="schedEdit.config.max_concurrent" min="1"></div><div class="form-group"><label class="form-label">单用户上限</label><input class="form-input" type="number" v-model.number="schedEdit.config.per_user_max" min="0" placeholder="0=不限"></div></div>
          <div class="form-row"><div class="form-group"><label class="form-label">超限处理</label><select class="form-select" v-model="schedEdit.config.overflow"><option value="queue">排队等待</option><option value="reject">拒绝执行</option><option value="degrade">降级执行</option></select></div><div class="form-group"><label class="form-label">预留槽位</label><input class="form-input" type="number" v-model.number="schedEdit.config.reserved_slots" min="0"></div></div>
        </div>
        <div class="modal-footer" style="display:flex;justify-content:flex-end;gap:8px;"><button class="btn btn-sm" @click="schedEdit=null">取消</button><button class="tool-btn tool-btn-primary" @click="saveSched">保存</button></div>
      </div></div></div>
    </div>

    <!-- ══ 权限管理 ══ -->
    <div v-if="active==='perm'" class="tab-content">
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:14px;"><div><h2>权限管理</h2><p>管理用户角色与访问权限</p></div><button class="tool-btn tool-btn-primary" @click="openUserEdit(null)">添加用户</button></div>
      <div class="stat-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:16px;">
        <div class="stat-card" style="background:linear-gradient(135deg,#f8fafc,#eef2f6);border-left:4px solid #94a3b8;"><div class="stat-val">{{permUsers.length}}</div><div class="stat-lbl">总用户数</div></div>
        <div class="stat-card" style="background:linear-gradient(135deg,#fefafa,#fef0f0,#fdd5d5);border-left:4px solid #fca5a5;"><div class="stat-val" style="color:#dc2626;">{{permUsers.filter(u=>u.role==='admin').length}}</div><div class="stat-lbl">管理员</div></div>
        <div class="stat-card" style="background:linear-gradient(135deg,#eff6ff,#dbeafe);border-left:4px solid #3b82f6;"><div class="stat-val" style="color:#2563eb;">{{permUsers.filter(u=>u.role==='analyst').length}}</div><div class="stat-lbl">分析师</div></div>
        <div class="stat-card" style="background:linear-gradient(135deg,#f5fdf9,#e6f9f0,#d1f5e3);border-left:4px solid #6ee7b7;"><div class="stat-val" style="color:#10b981;">{{permUsers.filter(u=>u.role==='viewer'||u.role==='editor').length}}</div><div class="stat-lbl">其他角色</div></div>
      </div>
      <div class="card fill" style="overflow:hidden;">
        <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table><thead><tr><th>用户名</th><th>昵称</th><th>角色</th><th>邮箱</th><th>最近登录</th><th>状态</th><th style="width:100px;">操作</th></tr></thead><tbody>
          <tr v-for="u in permUsers" :key="u.username" style="height:34px;"><td style="font-weight:500;font-size:12px;">{{u.username}}</td><td style="font-size:12px;">{{u.nickname||'—'}}</td><td><span style="font-size:11px;padding:2px 8px;border-radius:10px;" :style="{background:u.role==='admin'?'#fef2f2':u.role==='analyst'?'#eff6ff':u.role==='editor'?'#f5fdf9':'#f8fafc',color:u.role==='admin'?'#dc2626':u.role==='analyst'?'#2563eb':u.role==='editor'?'#059669':'#64748b'}">{{u.role||'viewer'}}</span></td><td style="font-size:11px;color:var(--c-text-muted);">{{u.email||'—'}}</td><td style="font-size:11px;color:var(--c-text-muted);">{{(u.last_login_at||'').slice(0,16)||'—'}}</td><td><span :style="{color:u.locked_until?'#ef4444':'#10b981'}">{{u.locked_until?'🔒 锁定':'● 正常'}}</span></td><td><div class="btn-group"><button class="btn btn-xs btn-icon hover-blue" @click="openUserEdit(u)" title="编辑" v-html="app.icons.edit"></button><button class="btn btn-xs btn-icon hover-red" @click="delUser(u)" title="删除" v-html="app.icons.trash"></button></div></td></tr>
        </tbody></table></div>
        <div v-if="permUsers.length===0" style="text-align:center;padding:40px;color:var(--c-text-muted);">暂无用户</div>
      </div>
    </div>

    <!-- ══ 弹窗们 ══ -->
    <!-- 成本模型编辑 Modal -->
    <div v-if="costEdit" class="modal-overlay" @click.self="costEdit=null"><div class="modal-box" style="max-width:640px;">
      <div class="modal-header"><h3>{{costEdit.id?'编辑':'新增'}}模型配置</h3><button class="btn btn-ghost btn-sm" @click="costEdit=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div>
      <div class="modal-body" style="max-height:calc(90vh - 120px);overflow-y:auto;padding:20px 24px;">
        <!-- 选择模型 (仅新建) -->
        <div v-if="!costEdit.id" class="form-group" style="margin-bottom:16px;">
          <label class="form-label">选择模型 <span style="color:var(--c-danger);">*</span></label>
          <select class="form-select" v-model="costPickedModel" @change="onPickCostModel" style="width:100%;">
            <option value="">-- 从模型管理中选择已测试成功的模型 --</option>
            <option v-for="am in availableModels" :key="am.identifier" :value="am.identifier" :disabled="am.has_pricing">{{am.name}} ({{am.model_name}}){{am.has_pricing?' — 已定价':''}}</option>
          </select>
        </div>
        <div v-if="costEdit.id&&costEdit.name" style="margin-bottom:16px;font-size:12px;color:var(--c-accent);">🔗 已关联模型：{{costEdit.name}}（{{costEdit.identifier}}）</div>
        <!-- 基础信息 -->
        <div class="form-row"><div class="form-group"><label class="form-label">模型名称 <span style="color:var(--c-danger);">*</span></label><input class="form-input" v-model="costEdit.name" maxlength="64" placeholder="如 DeepSeek V3"></div><div class="form-group"><label class="form-label">模型标识</label><input class="form-input" v-model="costEdit.identifier" disabled :style="{color:'var(--c-text-muted)',background:'var(--c-surface-alt)'}"></div></div>
        <div class="form-row" style="margin-bottom:16px;"><div class="form-group"><label class="form-label">提供商</label><select class="form-select" v-model="costEdit.provider"><option value="deepseek">深度求索</option><option value="anthropic">Anthropic</option><option value="openai">OpenAI</option><option value="internal">内部模型</option><option value="other">其他</option></select></div><div class="form-group"><label class="form-label">状态</label><div style="display:flex;align-items:center;height:38px;"><label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;"><input type="checkbox" v-model="costEdit.enabled" style="display:none;"><span :style="{display:'inline-block',width:'32px',height:'18px',borderRadius:'9px',background:costEdit.enabled?'var(--c-accent)':'#d1d5db',position:'relative',transition:'background .2s'}"><span style="position:absolute;top:2px;width:14px;height:14px;borderRadius:50%;background:#fff;transition:left .2s;boxShadow:0 1px 3px rgba(0,0,0,.15)" :style="{left:costEdit.enabled?'16px':'2px'}"></span></span><span style="font-size:12px;">{{costEdit.enabled?'启用':'停用'}}</span></label></div></div></div>
        <!-- 计费与计价 -->
        <div style="border:1px solid var(--c-border);border-radius:8px;margin-bottom:12px;">
          <div style="font-weight:600;font-size:12px;padding:8px 12px;border-bottom:1px solid var(--c-border-light);background:var(--c-surface-alt);display:flex;align-items:center;gap:6px;"><span v-html="app.icons.zap" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;margin-right:4px;color:var(--c-accent);"></span>计费与计价</div>
          <div style="padding:14px;">
            <div class="form-group" style="margin-bottom:12px;"><label class="form-label">计费模式 <span style="color:var(--c-danger);">*</span></label>
              <select class="form-select" v-model="costEdit.pricing_mode" @change="onPricingModeChange" style="width:100%;"><option value="token">Token 计量 — 按输入/输出 Token 分别计价</option><option value="token_media">Token + 多媒体混合计量 — 同时支持图片计费</option><option value="request">按请求计量 — 按 API 调用次数计费</option><option value="duration">按推理时长计量 — 按 GPU 推理耗时计费</option><option value="periodic">周期定额计费 — 固定周期分摊硬件成本</option></select></div>
            <div style="border-top:1px dashed var(--c-border-light);padding-top:12px;">
              <div v-if="costEdit.pricing_mode==='token'||costEdit.pricing_mode==='token_media'">
                <div class="form-row"><div class="form-group"><label class="form-label">输入单价<div style="font-size:10px;color:var(--c-text-muted);">元 / 百万 tokens</div></label><input class="form-input" type="number" v-model.number="costEdit.input_price" min="0" step="0.00001" placeholder="如 1.0"></div><div class="form-group"><label class="form-label">输出单价<div style="font-size:10px;color:var(--c-text-muted);">元 / 百万 tokens</div></label><input class="form-input" type="number" v-model.number="costEdit.output_price" min="0" step="0.00001" placeholder="如 2.0"></div></div>
                <div v-if="costEdit.pricing_mode==='token_media'" class="form-group"><label class="form-label">图片单价<div style="font-size:10px;color:var(--c-text-muted);">元 / 张</div></label><input class="form-input" type="number" v-model.number="costEdit.image_price" min="0" step="0.00001" placeholder="如 0.02" style="max-width:260px;"></div>
              </div>
              <div v-if="costEdit.pricing_mode==='request'" class="form-group"><label class="form-label">请求单价<div style="font-size:10px;color:var(--c-text-muted);">元 / 次</div></label><input class="form-input" type="number" v-model.number="costEdit.request_price" min="0" step="0.00001" placeholder="如 0.01" style="max-width:260px;"></div>
              <div v-if="costEdit.pricing_mode==='duration'" class="form-group"><label class="form-label">推理单价<div style="font-size:10px;color:var(--c-text-muted);">元 / 秒</div></label><input class="form-input" type="number" v-model.number="costEdit.duration_price" min="0" step="0.00001" placeholder="如 0.0001" style="max-width:260px;"></div>
              <div v-if="costEdit.pricing_mode==='periodic'" class="form-group"><label class="form-label">周期固定成本<div style="font-size:10px;color:var(--c-text-muted);">元 / 月</div></label><input class="form-input" type="number" v-model.number="costEdit.periodic_cost" min="0" step="0.01" placeholder="如 2000" style="max-width:260px;"></div>
            </div>
          </div>
        </div>
        <!-- 预算与超限管控 -->
        <div style="border:1px solid var(--c-border);border-radius:8px;">
          <div style="font-weight:600;font-size:12px;padding:8px 12px;border-bottom:1px solid var(--c-border-light);background:var(--c-surface-alt);display:flex;align-items:center;gap:6px;"><span v-html="app.icons.chart" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;margin-right:4px;color:var(--c-accent);"></span>预算与超限管控</div>
          <div style="padding:14px;">
            <div class="form-row"><div class="form-group"><label class="form-label">预算周期</label><select class="form-select" v-model="costEdit.budget_period"><option value="monthly">月度</option><option value="weekly">每周</option><option value="daily">每日</option></select></div><div class="form-group"><label class="form-label">预算上限 <span style="color:var(--c-danger);">*</span></label><input class="form-input" type="number" v-model.number="costEdit.budget_limit" min="0" step="0.01" placeholder="0.00"></div></div>
            <!-- 预警阈值 -->
            <div style="border:1px solid var(--c-border-light);border-radius:6px;padding:10px;margin-top:10px;">
              <div style="display:flex;align-items:center;gap:8px;">
                <label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;"><input type="checkbox" v-model="costEdit.warn_enabled" style="display:none;"><span :style="{display:'inline-block',width:'32px',height:'18px',borderRadius:'9px',background:costEdit.warn_enabled?'var(--c-accent)':'#d1d5db',position:'relative'}"><span style="position:absolute;top:2px;width:14px;height:14px;borderRadius:50%;background:#fff;boxShadow:'0 1px 3px rgba(0,0,0,.15)'" :style="{left:costEdit.warn_enabled?'16px':'2px'}"></span></span></label>
                <span style="font-size:12px;font-weight:500;">预警阈值</span>
                <select v-if="costEdit.warn_enabled" v-model="costEdit.warn_type" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:100px;"><option value="percent">按百分比</option><option value="fixed">按固定金额</option></select>
                <input v-if="costEdit.warn_enabled" v-model.number="costEdit.warn_value" type="number" :placeholder="costEdit.warn_type==='percent'?'80':'500'" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:100px;">
                <span v-if="!costEdit.warn_enabled" style="font-size:11px;color:var(--c-text-muted);">未启用</span>
              </div>
              <div v-if="costEdit.warn_enabled" style="margin-top:8px;padding-top:8px;border-top:1px dashed var(--c-border-light);">
                <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px;"><span style="font-size:11px;font-weight:500;">通知渠道</span>
                  <label v-for="ch in alertChannels" :key="ch.type" style="display:inline-flex;align-items:center;gap:4px;font-size:11px;cursor:pointer;" :style="{opacity:(!ch.enabled||ch.connected===false)?'.4':'1'}"><input type="checkbox" :value="ch.type" v-model="costEdit.warn_channels" :disabled="!ch.enabled||ch.connected===false"> {{ch.name}}</label>
                </div>
                <div style="margin-top:8px;"><span style="font-size:11px;font-weight:500;display:block;margin-bottom:3px;">通知模版</span><textarea v-model="costEdit.warn_template" rows="2" style="width:100%;padding:6px 8px;border:1px solid var(--c-border);border-radius:6px;font-size:11px;font-family:SF Mono,monospace;" :placeholder="warnTplHint"></textarea><div style="font-size:10px;color:var(--c-text-muted);margin-top:2px;"><span v-pre>变量: {{name}} {{pct}} {{cost}} {{budget}}</span></div></div>
              </div>
            </div>
            <!-- 限额阈值 -->
            <div style="border:1px solid var(--c-border-light);border-radius:6px;padding:10px;margin-top:8px;">
              <div style="display:flex;align-items:center;gap:8px;">
                <label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;"><input type="checkbox" v-model="costEdit.limit_enabled" style="display:none;"><span :style="{display:'inline-block',width:'32px',height:'18px',borderRadius:'9px',background:costEdit.limit_enabled?'var(--c-accent)':'#d1d5db',position:'relative'}"><span style="position:absolute;top:2px;width:14px;height:14px;borderRadius:50%;background:#fff;boxShadow:'0 1px 3px rgba(0,0,0,.15)'" :style="{left:costEdit.limit_enabled?'16px':'2px'}"></span></span></label>
                <span style="font-size:12px;font-weight:500;">限额阈值</span>
                <select v-if="costEdit.limit_enabled" v-model="costEdit.limit_type" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:100px;"><option value="percent">按百分比</option><option value="fixed">按固定金额</option></select>
                <input v-if="costEdit.limit_enabled" v-model.number="costEdit.limit_value" type="number" :placeholder="costEdit.limit_type==='percent'?'100':'1000'" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:100px;">
                <span v-if="!costEdit.limit_enabled" style="font-size:11px;color:var(--c-text-muted);">未启用</span>
              </div>
              <div v-if="costEdit.limit_enabled" style="margin-top:8px;padding-top:8px;border-top:1px dashed var(--c-border-light);">
                <div style="display:flex;align-items:center;gap:10px;margin-bottom:8px;"><span style="font-size:11px;font-weight:500;">处置动作</span><select v-model="costEdit.limit_action" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;max-width:200px;"><option value="alert">仅告警</option><option value="throttle">访问限流</option><option value="block">暂停模型调用</option><option value="fallback">自动降级路由</option></select></div>
                <div v-if="costEdit.limit_action==='alert'" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;"><span style="font-size:11px;font-weight:500;">通知渠道</span>
                  <label v-for="ch in alertChannels" :key="ch.type" style="display:inline-flex;align-items:center;gap:4px;font-size:11px;cursor:pointer;" :style="{opacity:(!ch.enabled||ch.connected===false)?'.4':'1'}"><input type="checkbox" :value="ch.type" v-model="costEdit.limit_channels" :disabled="!ch.enabled||ch.connected===false"> {{ch.name}}</label>
                </div>
                <div v-if="costEdit.limit_action==='alert'" style="margin-bottom:6px;"><span style="font-size:11px;font-weight:500;display:block;margin-bottom:3px;">通知模版</span><textarea v-model="costEdit.limit_template" rows="2" style="width:100%;padding:6px 8px;border:1px solid var(--c-border);border-radius:6px;font-size:11px;font-family:SF Mono,monospace;" :placeholder="limitTplHint"></textarea><div style="font-size:10px;color:var(--c-text-muted);margin-top:2px;"><span v-pre>变量: {{name}} {{pct}} {{cost}} {{budget}} {{action}}</span></div></div>
                <div v-if="costEdit.limit_action==='throttle'" style="padding:8px 12px;background:#fffbeb;border-radius:6px;border:1px dashed #fcd34d;margin-bottom:6px;"><div style="display:flex;align-items:center;gap:10px;"><span style="font-size:11px;font-weight:500;">限流速率</span><input v-model.number="costEdit.throttle_rps" type="number" min="0.1" step="0.1" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:80px;"><span style="font-size:11px;color:var(--c-text-muted);">次/秒</span></div><div style="font-size:10px;color:var(--c-text-muted);margin-top:4px;">💡 建议设为正常 QPS 的 50%~80% <button class="btn btn-xs" @click="estimateCurrentQps" :disabled="costQpsEstimating" style="font-size:10px;padding:1px 8px;margin:0 4px;border-color:var(--c-accent);color:var(--c-accent);">{{costQpsEstimating?'估算中...':'估算当前QPS'}}</button><span v-if="costEditQpsEst!=='—'">→ {{costEditQpsEst}} 次/时 (近{{costEditQpsWindow}}分钟)</span></div></div>
              </div>
            </div>
          </div>
        </div>
      </div>
      <div class="modal-footer"><span v-if="costFormError" style="font-size:12px;color:var(--c-danger);">{{costFormError}}</span><span v-else></span><div style="display:flex;gap:8px;"><button class="btn btn-sm" @click="costEdit=null">取消</button><button class="tool-btn tool-btn-primary" @click="saveCost">{{costEdit.id?'保存修改':'创建模型'}}</button></div></div>
    </div></div>

        <div v-if="reviewEdit" class="modal-overlay" @click.self="reviewEdit=null"><div class="modal-box" style="max-width:600px;">
      <div class="modal-header"><h3>{{reviewEdit.id?'编辑':'新建'}}审核规则</h3><button class="btn btn-ghost btn-sm" @click="reviewEdit=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div>
      <div class="modal-body" style="max-height:calc(90vh - 120px);overflow-y:auto;padding:20px 24px;">
        <!-- 基础信息 -->
        <div style="border:1px solid var(--c-border);border-radius:8px;margin-bottom:12px;">
          <div style="font-weight:600;font-size:12px;padding:8px 12px;border-bottom:1px solid var(--c-border-light);background:var(--c-surface-alt);display:flex;align-items:center;gap:6px;"><span v-html="app.icons.info||''" style="width:14px;height:14px;display:inline-flex;align-items:center;justify-content:center;color:var(--c-accent);flex-shrink:0;"></span>基础信息</div>
          <div style="padding:14px;">
            <div class="form-row"><div class="form-group"><label class="form-label">规则名称 <span style="color:var(--c-danger);">*</span></label><input v-model="reviewEdit.name" class="form-input" maxlength="64" placeholder="例：关键字段审核"></div><div class="form-group"><label class="form-label">状态</label><div style="display:flex;align-items:center;height:38px;"><label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;"><input type="checkbox" v-model="reviewEdit.enabled" style="display:none;"><span :style="{display:'inline-block',width:'32px',height:'18px',borderRadius:'9px',background:reviewEdit.enabled?'var(--c-accent)':'#d1d5db',position:'relative'}"><span style="position:absolute;top:2px;width:14px;height:14px;border-radius:50%;background:#fff;box-shadow:0 1px 3px rgba(0,0,0,.15);transition:left .2s" :style="{left:reviewEdit.enabled?'16px':'2px'}"></span></span><span style="font-size:12px;">{{reviewEdit.enabled?'启用':'停用'}}</span></label></div></div></div>
            <div class="form-group" style="margin-top:4px;"><label class="form-label">适用配置</label><select v-model="reviewEdit.config_ids" class="form-select" multiple style="min-height:52px;"><option v-for="c in allConfigs" :key="c.id" :value="c.id">{{c.name}}</option></select><div style="font-size:10px;color:var(--c-text-muted);margin-top:2px;">按住 Cmd/Ctrl 多选，不选则为全部配置生效</div></div>
          </div>
        </div>
        <!-- 审核条件 -->
        <div style="border:1px solid var(--c-border);border-radius:8px;margin-bottom:12px;">
          <div style="font-weight:600;font-size:12px;padding:8px 12px;border-bottom:1px solid var(--c-border-light);background:var(--c-surface-alt);display:flex;align-items:center;gap:6px;"><span v-html="app.icons.magic||app.icons.robot||''" style="width:14px;height:14px;display:inline-flex;align-items:center;justify-content:center;color:var(--c-accent);flex-shrink:0;"></span>审核条件</div>
          <div style="padding:14px;">
            <div v-if="(reviewEdit.conditions||[]).length">
              <div v-for="(c,i) in (reviewEdit.conditions||[])" :key="i" style="display:flex;align-items:center;gap:8px;padding:6px 10px;margin-bottom:6px;background:var(--c-surface-alt);border-radius:6px;border:1px solid var(--c-border-light);">
                <span style="font-size:10px;color:var(--c-text-muted);flex-shrink:0;">条件{{i+1}}</span>
                <select v-model="c.field" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;flex:1;"><option value="confidence">置信度</option><option value="empty_count">空值数量</option><option value="row_count">行数</option><option value="duration">耗时(ms)</option></select>
                <select v-model="c.operator" style="padding:3px 4px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:56px;"><option value=">">&gt;</option><option value=">=">&ge;</option><option value="<">&lt;</option><option value="<=">&le;</option><option value="=">=</option></select>
                <input v-model.number="c.value" type="number" style="width:70px;padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;" placeholder="值">
                <span @click="(reviewEdit.conditions||[]).splice(i,1)" v-html="app.icons.trash" style="width:14px;height:14px;display:inline-flex;cursor:pointer;color:var(--c-text-muted);flex-shrink:0;" title="删除"></span>
              </div>
            </div>
            <button class="btn btn-xs" @click="if(!reviewEdit.conditions)reviewEdit.conditions=[];reviewEdit.conditions.push({field:'confidence',operator:'<',value:80})" :disabled="(reviewEdit.conditions||[]).length>=5" style="width:100%;border:1px dashed var(--c-border);border-radius:6px;padding:6px;font-size:11px;color:var(--c-accent);">+ 添加条件 ({{(reviewEdit.conditions||[]).length}}/5)</button>
            <div v-if="!(reviewEdit.conditions||[]).length" style="font-size:11px;color:var(--c-text-muted);text-align:center;">不填则配合触发模式「全部结果」对所有提取结果生效</div>
          </div>
        </div>
        <!-- 审核人与时限 -->
        <div style="border:1px solid var(--c-border);border-radius:8px;margin-bottom:12px;">
          <div style="font-weight:600;font-size:12px;padding:8px 12px;border-bottom:1px solid var(--c-border-light);background:var(--c-surface-alt);display:flex;align-items:center;gap:6px;"><span v-html="app.icons.user||''" style="width:14px;height:14px;display:inline-flex;align-items:center;justify-content:center;color:var(--c-accent);flex-shrink:0;"></span>审核人与时限</div>
          <div style="padding:14px;">
            <div class="form-row"><div class="form-group"><label class="form-label">审核模式</label><select v-model="reviewEdit.audit_mode" class="form-select"><option value="single">单人审核</option><option value="joint">多人会审</option></select></div><div class="form-group"><label class="form-label">触发模式</label><select v-model="reviewEdit.trigger_mode" class="form-select"><option value="all">全部结果</option><option value="any">任一条件满足</option><option value="none">手动触发</option></select></div></div>
            <div class="form-row"><div class="form-group"><label class="form-label">主审核人</label><select v-model="reviewEdit.primary_auditor" class="form-select"><option value="">— 选择 —</option><option v-for="a in reviewAuditors" :key="a.username" :value="a.username">{{a.username}}</option></select></div><div class="form-group"><label class="form-label">备用审核人</label><select v-model="reviewEdit.backup_auditors" class="form-select" multiple style="min-height:52px;"><option v-for="a in reviewAuditors" :key="a.username" :value="a.username">{{a.username}}</option></select></div></div>
            <div class="form-row" style="margin-top:8px;"><div class="form-group"><label class="form-label">审核时限 (小时)</label><input v-model.number="reviewEdit.audit_timeout" class="form-input" type="number" min="1" max="168"></div><div class="form-group"><label class="form-label">超时处置</label><select v-model="reviewEdit.timeout_action" class="form-select"><option value="auto_pass">自动通过</option><option value="auto_reject">自动驳回</option><option value="escalate">升级处理</option></select></div></div>
            <div v-if="reviewEdit.audit_mode==='joint'" class="form-row" style="margin-top:8px;"><div class="form-group"><label class="form-label">会审时限 (小时)</label><input v-model.number="reviewEdit.joint_timeout" class="form-input" type="number" min="1" max="336"></div><div class="form-group"><label class="form-label">批量上限 (条)</label><input v-model.number="reviewEdit.batch_limit" class="form-input" type="number" min="1" max="500"></div></div>
            <div style="margin-top:10px;display:flex;align-items:center;gap:6px;"><label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;"><input type="checkbox" v-model="reviewEdit.allow_transfer" style="display:none;"><span :style="{display:'inline-block',width:'32px',height:'18px',borderRadius:'9px',background:reviewEdit.allow_transfer?'var(--c-accent)':'#d1d5db',position:'relative'}"><span style="position:absolute;top:2px;width:14px;height:14px;border-radius:50%;background:#fff;box-shadow:0 1px 3px rgba(0,0,0,.15);transition:left .2s" :style="{left:reviewEdit.allow_transfer?'16px':'2px'}"></span></span><span style="font-size:12px;">允许转派</span></label></div>
          </div>
        </div>
      </div>
      <div class="modal-footer"><button class="btn btn-sm" @click="reviewEdit=null">取消</button><button class="tool-btn tool-btn-primary" @click="saveReview">{{reviewEdit.id?'保存修改':'创建规则'}}</button></div>
    </div></div>
<div v-if="auditorEdit" class="modal-overlay" @click.self="auditorEdit=null"><div class="modal-box" style="max-width:480px;"><div class="modal-header"><h3>{{auditorEdit._new?'添加':'编辑'}}审核员</h3><button class="btn btn-ghost btn-sm" @click="auditorEdit=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div><div class="modal-body" style="padding:20px 24px;"><div class="form-row"><div class="form-group"><label class="form-label">用户名 <span style="color:var(--c-danger);" v-if="auditorEdit._new">*</span></label><input v-model="auditorEdit.username" class="form-input" :disabled="!auditorEdit._new" placeholder="审核员登录名"></div><div class="form-group"><label class="form-label">优先级</label><select v-model="auditorEdit.priority" class="form-select"><option value="high">高</option><option value="medium">中</option><option value="low">低</option></select></div></div><div class="form-group"><label class="form-label">负责配置</label><select v-model="auditorEdit.config_types" class="form-select" multiple style="min-height:52px;"><option v-for="c in allConfigs" :key="c.id" :value="c.name">{{c.name}}</option></select><div style="font-size:10px;color:var(--c-text-muted);margin-top:2px;">按住 Cmd/Ctrl 多选</div></div><div class="form-row"><div class="form-group"><label class="form-label">日审核上限</label><input v-model.number="auditorEdit.daily_limit" class="form-input" type="number" min="1" max="9999"></div><div class="form-group"><label class="form-label">工作状态</label><select v-model="auditorEdit.status" class="form-select"><option value="online">● 在岗</option><option value="offline">○ 离岗</option><option value="overload">⚠️ 过载</option></select></div></div></div><div class="modal-footer"><button class="btn btn-sm" @click="auditorEdit=null">取消</button><button class="tool-btn tool-btn-primary" @click="saveAuditor">{{auditorEdit._new?'添加':'保存'}}</button></div></div></div>


    <div v-if="userEdit" class="modal-overlay" @click.self="userEdit=null"><div class="modal-box" style="max-width:440px"><div class="modal-header"><h3>{{userEdit._isNew?'新建':'编辑'}}用户</h3><button class="btn btn-ghost btn-sm" @click="userEdit=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div><div class="modal-body"><div class="form-group"><label class="form-label">用户名</label><input v-model="userEdit.username" class="form-input" :disabled="!userEdit._isNew"></div><div class="form-group" v-if="userEdit._isNew"><label class="form-label">密码</label><input v-model="userEdit.password" type="password" class="form-input"></div><div class="form-group"><label class="form-label">角色</label><select v-model="userEdit.role" class="form-select"><option value="admin">admin</option><option value="analyst">analyst</option><option value="editor">editor</option><option value="viewer">viewer</option></select></div><div class="form-group"><label class="form-label">昵称</label><input v-model="userEdit.nickname" class="form-input"></div><div class="form-group"><label class="form-label">邮箱</label><input v-model="userEdit.email" class="form-input"></div><div class="modal-footer" style="display:flex;justify-content:flex-end;gap:8px;"><button class="btn btn-sm" @click="userEdit=null">取消</button><button class="tool-btn tool-btn-primary" @click="saveUser">{{userEdit._isNew?'创建':'保存'}}</button></div></div></div></div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, watch } from 'vue'; import { useAppStore } from '../stores/app.js'
const app=useAppStore();const active=ref('alerts')
const subTabs=[{key:'alerts',label:'告警通知'},{key:'cost',label:'成本管理'},{key:'review',label:'审核管理'},{key:'schedule',label:'调度管理'},{key:'perm',label:'权限管理'}]

// ── Alerts ──
const alertChannels=ref([]);const alertRules=ref([]);const alertHistory=ref([]);const alertRuleEdit=ref(null);const alertWizStep=ref(0);const alertWizMaxStep=ref(0);const alertWizChanWarn=ref(false);const alertWizNameWarn=ref(false);const alertChannelEdit=ref(null);const channelTestResult=ref(null);const showChanUrl=ref(false);const showChanKey=ref(false)
const histFilter=ref('');const histSearch=ref('');const ruleSearch=ref('');const ruleTypeFilter=ref('');const histOpen=ref(true)
const selectedAlertIds=ref([]);const alertStatusFilter=ref('');const alertChannelFilter=ref('');const alertDelConfirm=ref(null);const selectedRuleName=ref('')
const histStatusFilter=ref('');const histChannelFilter=ref('');const histTimeFilter=ref('30d');const alertDetail=ref(null)
const typeMap={task_status:'任务状态',metric:'执行指标',quality:'结果质量',resource:'资源用量'}

const filteredAlertRules=computed(()=>{
  let rs=alertRules.value;if(ruleSearch.value)rs=rs.filter(r=>r.name.toLowerCase().includes(ruleSearch.value.toLowerCase()));if(ruleTypeFilter.value)rs=rs.filter(r=>r.trigger_type===ruleTypeFilter.value);if(alertStatusFilter.value==='enabled')rs=rs.filter(r=>r.enabled);if(alertStatusFilter.value==='disabled')rs=rs.filter(r=>!r.enabled);if(alertChannelFilter.value)rs=rs.filter(r=>(r.channels||[]).indexOf(alertChannelFilter.value)>=0);return rs
})
const filteredAlertHistory=computed(()=>{
  let hs=alertHistory.value;if(selectedRuleName.value)hs=hs.filter(h=>h.rule_name===selectedRuleName.value);if(histStatusFilter.value)hs=hs.filter(h=>(h.status||'').toLowerCase()===histStatusFilter.value.toLowerCase());if(histChannelFilter.value)hs=hs.filter(h=>(h.channel||'').indexOf(histChannelFilter.value)>=0);if(histSearch.value)hs=hs.filter(h=>(h.message||'').includes(histSearch.value)||(h.rule_name||'').includes(histSearch.value));if(histTimeFilter.value==='today'){const t=new Date();t.setHours(0,0,0,0);hs=hs.filter(h=>new Date(h.triggered_at||h.created_at)>=t)}else if(histTimeFilter.value==='yesterday'){const d1=new Date();d1.setDate(d1.getDate()-1);d1.setHours(0,0,0,0);const d2=new Date();d2.setHours(0,0,0,0);hs=hs.filter(h=>{const d=new Date(h.triggered_at||h.created_at);return d>=d1&&d<d2})}else if(histTimeFilter.value==='7d'){const d7=new Date();d7.setDate(d7.getDate()-7);hs=hs.filter(h=>new Date(h.triggered_at||h.created_at)>=d7)}return hs
})
const totalAlertConds=computed(()=>{if(!alertRuleEdit.value||!alertRuleEdit.value.condition_groups)return 0;let n=0;alertRuleEdit.value.condition_groups.forEach(g=>{n+=g.length});return n})
const alertLogicPreview=computed(()=>{const gs=alertRuleEdit.value&&alertRuleEdit.value.condition_groups;if(!gs||!gs.length)return'(请添加条件)';const parts=[];gs.forEach(grp=>{if(!grp.length)return;const inner=grp.map(c=>condText(c)).filter(Boolean).join(' AND ');if(grp.length>1)parts.push('('+inner+')');else parts.push(inner)});return parts.join(' OR ')||'(请添加条件)'})
const alertCondsValid=computed(()=>{const gs=alertRuleEdit.value&&alertRuleEdit.value.condition_groups;if(!gs||!gs.length)return false;let valid=true;gs.forEach(grp=>{grp.forEach(c=>{if(c.threshold<0)valid=false;if((c.type==='task_status'||c.type==='quality')&&c.threshold>100)valid=false})});return valid})

function condText(c){const m={task_status:'任务状态',metric:'执行指标',quality:'结果质量',resource:'资源用量'};const sm={failed:'失败',completed:'完成',partial:'部分完成'};const mn={response_time:'响应时间',duration:'执行时长',total_count:'处理条目数'};const t=m[c.type]||c.type;if(c.type==='task_status')return(sm[c.status]||c.status)+' '+c.operator+' '+c.threshold+'%';if(c.type==='metric')return(mn[c.metric]||c.metric)+' '+c.operator+' '+c.threshold+(c.unit||'s');if(c.type==='quality')return'置信度 '+c.operator+' '+c.threshold+'%';if(c.type==='resource')return'Token '+c.operator+' '+c.threshold;return t}
function resetAlertCondition(cond){cond.status='failed';cond.operator='>';cond.threshold=0;cond.metric='response_time';cond.unit='s'}
function alertTriggerTypes(r){const conds=_alertAllConds(r);if(!conds.length)return[r.trigger_type||'task_status'];const types=[];conds.forEach(c=>{const t=c.type||'task_status';if(types.indexOf(t)<0)types.push(t)});return types}
function _alertAllConds(r){const gs=r.condition_groups||[];if(gs.length)return gs.flat();return r.conditions||[]}
function alertTriggerDetail(r){const conds=_alertAllConds(r);if(!conds.length)return'—';return conds.map(c=>condText(c)).join(' ；')}
function alertChanLabels(chs){const m={wecom:'企微',feishu:'飞书',email:'邮件',webhook:'Webhook',sms:'短信'};return(chs||[]).map(c=>m[c]||c).join('+')||'—'}
function alertChanColor(ch,a){const m={wecom:'16,185,129',feishu:'59,130,246',email:'245,158,11',webhook:'139,92,246',sms:'239,68,68'};const v=(m[ch&&ch.type]||'107,114,128');return a!==undefined?'rgba('+v+','+a+')':v}
function alertChanIcon(ch){const m={wecom:'octoHappy',feishu:'octoFast',email:'octoWork',webhook:'octoThink',sms:'octoCurl'};const k=m[ch&&ch.type]||'octopus';return app.icons[k]}

function addAlertGroup(){const gs=alertRuleEdit.value&&alertRuleEdit.value.condition_groups;if(!gs)return;gs.push([{type:'task_status',status:'failed',operator:'>',threshold:0}])}
function removeAlertGroup(gi){const gs=alertRuleEdit.value&&alertRuleEdit.value.condition_groups;if(!gs||gs.length<=1)return;gs.splice(gi,1)}
function copyAlertGroup(gi){const gs=alertRuleEdit.value&&alertRuleEdit.value.condition_groups;if(!gs||totalAlertConds.value+gs[gi].length>8)return;const clone=JSON.parse(JSON.stringify(gs[gi]));gs.splice(gi+1,0,clone)}
function toggleAllAlertRules(){if(selectedAlertIds.value.length===filteredAlertRules.value.length)selectedAlertIds.value=[];else selectedAlertIds.value=filteredAlertRules.value.map(r=>r.id)}
function batchToggleAlerts(enable){const ids=selectedAlertIds.value;if(!ids.length)return;ids.forEach(id=>{const r=alertRules.value.find(x=>x.id===id);if(r&&r.enabled!==enable){r.enabled=enable;saveAlertRule(r)}});selectedAlertIds.value=[];app.t((enable?'已启用':'已停用')+ids.length+'条规则','success')}
function batchDeleteAlerts(){const ids=selectedAlertIds.value;if(!ids.length)return;if(alertDelConfirm.value==='batch'){ids.forEach(id=>{deleteAlertRule(alertRules.value.find(x=>x.id===id))});selectedAlertIds.value=[];alertDelConfirm.value=null}else{alertDelConfirm.value='batch'}}
function confirmDeleteAlert(r){if(alertDelConfirm.value===r.id){deleteAlertRule(r);alertDelConfirm.value=null}else{alertDelConfirm.value=r.id;app.t('再次点击删除确认','warning')}}
function copyAlertRule(r){const d=JSON.parse(JSON.stringify(r));d.id='';d.name=(r.name||'规则')+'-副本';openAlertRuleEdit(d);app.t('已复制规则配置','success')}
function openAlertDetail(h){alertDetail.value=h}
async function resendAlert(h){if(!h)return;try{const r=await app.api('/api/v1/alerts/history/'+h.id+'/resend',{method:'POST'});if(r.ok)app.t('已重新推送','success');else app.t('推送失败','error')}catch(e){app.t('推送失败','error')}}
function exportAlertHistory(){const lines=['触发时间,规则,渠道,状态,内容'];alertHistory.value.forEach(h=>{const msg=(h.message||'').replace(/"/g,'""');lines.push([(h.triggered_at||h.created_at||'').slice(0,16),h.rule_name||'',h.channel||'',h.status||'',h.message||''].map(v=>'"'+v+'"').join(','))});const blob=new Blob(['﻿'+lines.join('\n')],{type:'text/csv;charset=utf-8'});const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='alert_history_'+new Date().toISOString().slice(0,10)+'.csv';a.click()}

async function loadAlerts(){try{alertRules.value=((await(await app.api('/api/v1/alerts/rules')).json()).rules||[]);const cr=await app.api('/api/v1/alerts/channels');const cj=await cr.json();alertChannels.value=(cj.channels||[]).filter(c=>c&&c.type);const hr=await app.api('/api/v1/alerts/history?days=30&limit=50');alertHistory.value=((await hr.json()).history||[])}catch(e){}}
function openAlertRuleEdit(rule){alertWizStep.value=0;alertWizMaxStep.value=0;alertWizChanWarn.value=false;alertWizNameWarn.value=false;if(!rule){alertRuleEdit.value=reactive({id:'',name:'',enabled:true,condition_groups:[[{type:'task_status',status:'failed',operator:'>',threshold:0}]],channels:[],recipients:{},notification_template:'📢 任务告警\n\n任务名称：{{taskName}}\n执行状态：{{status}}\n触发时间：{{time}}\n\n执行结果：成功 {{successCount}} / 失败 {{failedCount}} / 总计 {{totalCount}}\n完成进度：{{progressPct}}\n总耗时：{{duration}}（平均 {{avgDuration}}/条）\n\n详情链接：{{detailUrl}}',scope_type:'all',scope_config:{},suppress_interval:30,max_notifications:1})}else{const d=JSON.parse(JSON.stringify(rule));if(!d.condition_groups||d.condition_groups.length===0){const conds=d.conditions||[];if(!conds.length){const c={};if(d.trigger_type==='task_status'){c.type='task_status';c.status='failed';c.operator='>';c.threshold=0}else{c.type='task_status';c.status='failed';c.operator='>';c.threshold=0}conds.push(c)}d.condition_groups=[conds]}alertRuleEdit.value=reactive(d)}}
async function saveAlertRule(rule){const r=rule||alertRuleEdit.value;if(!(r.name||'').trim())return;const isNew=!r.id;const body=JSON.parse(JSON.stringify(r));const gs=body.condition_groups||[];const flat=[];gs.forEach((grp,i)=>{grp.forEach((c,j)=>{const o={};Object.keys(c).forEach(k=>o[k]=c[k]);if(i>0||j>0)o.logic=j===0?'or':'and';flat.push(o)})});body.conditions=flat;if(flat.length>0){const c=flat[0];body.trigger_type=c.type||'task_status';body.trigger_config={};if(c.type==='task_status'){body.trigger_config.status=[c.status||'failed'];body.trigger_config.operator=c.operator||'>';body.trigger_config.threshold=c.threshold||0}else if(c.type==='metric'){body.trigger_config.metric=c.metric||'response_time';body.trigger_config.operator=c.operator||'>';body.trigger_config.threshold=c.threshold||10;body.trigger_config.unit=c.unit||'s'}else if(c.type==='quality'){body.trigger_config.operator=c.operator||'<';body.trigger_config.threshold=c.threshold||80}else if(c.type==='resource'){body.trigger_config.operator='>';body.trigger_config.threshold=c.threshold||1000000}}const url=isNew?'/api/v1/alerts/rules':'/api/v1/alerts/rules/'+r.id;try{await app.api(url,{method:isNew?'POST':'PUT',body:body});alertRuleEdit.value=null;loadAlerts()}catch(e){}}
async function toggleAlertEnabled(r){r.enabled=!r.enabled;try{await app.api('/api/v1/alerts/rules/'+r.id,{method:'PUT',body:{enabled:r.enabled}})}catch(e){r.enabled=!r.enabled}}
async function deleteAlertRule(r){try{await app.api('/api/v1/alerts/rules/'+r.id,{method:'DELETE'});loadAlerts()}catch(e){}}
function openAlertChannelConfig(ch){channelTestResult.value=null;showChanUrl.value=false;showChanKey.value=false;alertChannelEdit.value=reactive(JSON.parse(JSON.stringify(ch)))}
async function saveAlertChannel(){const ch=alertChannelEdit.value;const cfg=JSON.parse(JSON.stringify(ch.config));cfg._manual=true;try{await app.api('/api/v1/alerts/channels/'+ch.type,{method:'PUT',body:{enabled:ch.enabled,config:cfg}});alertChannelEdit.value=null;loadAlerts()}catch(e){}}
async function testAlertChannel(ch){try{const r=await app.api('/api/v1/alerts/channels/'+ch.type+'/test',{method:'POST'});channelTestResult.value=await r.json()}catch(e){channelTestResult.value={ok:false,msg:e.message||'测试失败'}}}

// ── Cost ──
const costModels=ref([]);const costStats=ref({total_calls:0});const costEdit=ref(null);const costPickedModel=ref('');const availableModels=ref([]);const costFormError=ref('')
const costFilter=ref('');const costProvFilter=ref('');const costModeFilter=ref('');const costSearch=ref('')
const costPage=ref(1);const costPageSize=10;const costSelectedIds=ref([])
const selectedCostId=ref('');const costDetail=ref(null);const costDetailTab=ref('basic')
const costSettleOpen=ref(false);const costRecords=ref([]);const costRecordDays=ref(7);const costQpsEstimating=ref(false);const costQpsRecords=ref(null)
async function loadCostRecords(){if(!selectedCostId.value)return;const ident=costDetail.value?.identifier||selectedCostId.value;try{const res=await(await app.api('/api/v1/cost/models/'+ident+'/records?days='+costRecordDays.value+'&limit=2000')).json();costRecords.value=res.records||[];setTimeout(renderCostCharts,200)}catch(e){costRecords.value=[]}}
async function estimateCurrentQps(){costQpsEstimating.value=true;try{const ident=costEdit.value?.identifier;if(!ident)return;const res=await(await app.api('/api/v1/cost/models/'+ident+'/records?days=30&limit=2000')).json();costQpsRecords.value=res.records||[]}catch(e){}costQpsEstimating.value=false}
const filteredCostModels=computed(()=>{
  let l=costModels.value
  if(costFilter.value==='enabled')l=l.filter(m=>m.enabled)
  else if(costFilter.value==='disabled')l=l.filter(m=>!m.enabled)
  else if(costFilter.value==='alert')l=l.filter(m=>m.warn_enabled&&(m.budget_usage_pct||0)>=(m.warn_value||80))
  if(costProvFilter.value)l=l.filter(m=>m.provider===costProvFilter.value)
  if(costModeFilter.value)l=l.filter(m=>m.pricing_mode===costModeFilter.value)
  if(costSearch.value){const q=costSearch.value.toLowerCase();l=l.filter(m=>m.name.toLowerCase().includes(q))}
  return l
})
const pagedCostModels=computed(()=>{const s=(costPage.value-1)*costPageSize;return filteredCostModels.value.slice(s,s+costPageSize)})
const costTotalPages=computed(()=>Math.max(1,Math.ceil(filteredCostModels.value.length/costPageSize)))
const costTotal=computed(()=>(Array.isArray(costModels.value)?costModels.value:[]).reduce((s,m)=>s+(m.month_cost||0),0))
const costBudgetPct=computed(()=>{const arr=Array.isArray(costModels.value)?costModels.value:[];const totalCost=arr.reduce((s,m)=>s+(m.month_cost||0),0);const totalBudget=arr.reduce((s,m)=>s+((m.budget_limit||m.monthly_budget||0)),0);return totalBudget>0?totalCost/totalBudget*100:0})
const costAlertCount=computed(()=>(Array.isArray(costModels.value)?costModels.value:[]).filter(m=>m.warn_enabled&&(m.budget_usage_pct||0)>=(m.warn_value||80)).length)
const costRecordsTotalCost=computed(()=>{const rs=costRecords.value;if(!rs||!rs.length)return'0';const t=rs.reduce((s,r)=>s+(r.cost||0),0);return t.toFixed(4)})
const costRecordsTotalCalls=computed(()=>{const rs=costRecords.value;return rs&&rs.length?rs.length:0})
const costRecordsTotalTokens=computed(()=>{const rs=costRecords.value;if(!rs||!rs.length)return'0 tokens';const t=rs.reduce((s,r)=>s+(r.input_tokens||0)+(r.output_tokens||0),0);return t>=1000?(t/1000).toFixed(1)+'k tokens':t+' tokens'})
function costProvLabel(p){const m={deepseek:'深度求索',anthropic:'Anthropic',openai:'OpenAI',internal:'内部模型',other:'其他'};return m[p]||p||'—'}
function costPricingLabel(p){const m={token:'Token 计量',token_media:'Token+多媒体',request:'按请求计量',duration:'按推理时长',periodic:'周期定额'};return m[p]||p||'—'}
const warnTplHint='模型 {{name}} 已达预警线 {{pct}}%，当前花费 {{cost}}，预算上限 {{budget}}'
const limitTplHint='模型 {{name}} 已达限额 {{pct}}%，当前花费 {{cost}}，预算上限 {{budget}}，处置: {{action}}'
const costEditQpsWindow=computed(()=>{const rs=costQpsRecords.value||costRecords.value;if(!rs||!rs.length)return 1440;const times=rs.map(r=>new Date(r.created_at).getTime()).filter(Boolean);if(!times.length)return 1440;return Math.round((Math.max(...times)-Math.min(...times))/60000)||1440})
const costEditQpsEst=computed(()=>{const rs=costQpsRecords.value;if(!rs||!rs.length)return'—';const w=costEditQpsWindow.value;const h=w/60;const rate=rs.length/h;return rate>=0.1?rate.toFixed(1):'<0.1'})
function selectCostModel(m){selectedCostId.value=selectedCostId.value===m.id?'':m.id;costDetail.value=m;costDetailTab.value='basic'}
async function toggleCostModel(m){try{m.enabled=!m.enabled;await app.api('/api/v1/cost/models/'+m.id,{method:'PUT',body:{enabled:m.enabled}});loadCost()}catch(e){m.enabled=!m.enabled;app.t('操作失败','error')}}

async function loadCost(){try{const d=await(await app.api('/api/v1/cost/models')).json();costModels.value=Array.isArray(d)?d:(d.models||d.data||[])}catch(e){};try{const s=await(await app.api('/api/v1/cost/stats')).json();costStats.value=s||{}}catch(e){};try{const ml=await(await app.api('/api/v1/extraction/models')).json();const arr=Array.isArray(ml)?ml:(ml.models||ml.data||[]);availableModels.value=arr.map(m=>({...m,identifier:m.id,has_pricing:(Array.isArray(costModels.value)?costModels.value:[]).some(c=>c.id===m.id)}))}catch(e){};try{const cr=await app.api('/api/v1/alerts/channels');const cj=await cr.json();alertChannels.value=(cj.channels||[]).filter(c=>c&&c.type)}catch(e){}}
function openCostEdit(m){costFormError.value='';costPickedModel.value='';costSettleOpen.value=false;costEdit.value=m?reactive(JSON.parse(JSON.stringify({...m,pricing_mode:m.pricing_mode||'token',budget_period:m.budget_period||'monthly',budget_limit:m.budget_limit||0,input_price:m.input_price||0,output_price:m.output_price||0,warn_enabled:m.warn_enabled||false,warn_type:m.warn_type||'percent',warn_value:m.warn_value||80,warn_channels:m.warn_channels||[],warn_template:m.warn_template||'',limit_enabled:m.limit_enabled||false,limit_type:m.limit_type||'percent',limit_value:m.limit_value||100,limit_action:m.limit_action||'alert',limit_channels:m.limit_channels||[],limit_template:m.limit_template||'',throttle_rps:m.throttle_rps||1,provider:m.provider||'deepseek',enabled:m.enabled!==false}))):reactive({id:'',identifier:'',name:'',pricing_mode:'token',budget_period:'monthly',budget_limit:0,input_price:0,output_price:0,warn_enabled:false,warn_type:'percent',warn_value:80,warn_channels:[],warn_template:'',limit_enabled:false,limit_type:'percent',limit_value:100,limit_action:'alert',limit_channels:[],limit_template:'',throttle_rps:1,provider:'deepseek',enabled:true})}
function onPricingModeChange(){}
function onPickCostModel(){const m=availableModels.value.find(x=>x.identifier===costPickedModel.value);if(m){costEdit.value.name=m.name;costEdit.value.identifier=m.identifier;costEdit.value.provider=m.provider||'deepseek'}}
async function saveCost(){const c=JSON.parse(JSON.stringify(costEdit.value));delete c._init;const isNew=!c.id;if(!c.name){costFormError.value='请输入模型名称';return}try{await app.api(isNew?'/api/v1/cost/models':'/api/v1/cost/models/'+c.identifier,{method:isNew?'POST':'PUT',body:c});costEdit.value=null;loadCost()}catch(e){costFormError.value=e.message||'保存失败'}}
function renderChart(){setTimeout(()=>{const el=document.getElementById('costChart');if(!el||!window.echarts||!costModels.value.length)return;const c=window.echarts.init(el);c.setOption({tooltip:{trigger:'axis'},grid:{top:10,left:40,right:20,bottom:30},xAxis:{type:'category',data:costModels.value.map(m=>m.name?.slice(0,12)||''),axisLabel:{fontSize:9}},yAxis:{type:'value',max:100,axisLabel:{fontSize:9,formatter:'{value}%'}},series:[{type:'bar',data:costModels.value.map(m=>({value:m.budget_usage_pct||0,itemStyle:{color:(m.budget_usage_pct||0)>80?'#ef4444':'#3b82f6'}})),barMaxWidth:30}]})},300)}

// ── Cost Charts ──
let _costChartInstances=[]
function disposeCostCharts(){_costChartInstances.forEach(c=>{try{c.dispose()}catch(e){}});_costChartInstances=[]}
function renderCostCharts(){if(!window.echarts)return;disposeCostCharts();const records=costRecords.value;if(!records||!records.length)return
  // 按天聚合
  const dayMap={};records.forEach(r=>{const d=(r.created_at||'').slice(0,10);if(!dayMap[d])dayMap[d]={cost:0,calls:0,input:0,output:0};dayMap[d].cost+=r.cost||0;dayMap[d].calls+=1;dayMap[d].input+=r.input_tokens||0;dayMap[d].output+=r.output_tokens||0})
  const days=Object.keys(dayMap).sort()
  const dayLabels=days.map(d=>d.slice(5))
  // ① 每日成本趋势（柱形图）
  const el1=document.getElementById('costTrendChart');if(el1){const c1=window.echarts.init(el1);_costChartInstances.push(c1);c1.setOption({tooltip:{trigger:'axis',formatter:p=>p[0].axisValue+'<br/>成本: ¥'+p[0].value.toFixed(4)},grid:{top:28,left:60,right:18,bottom:28},xAxis:{type:'category',data:dayLabels,axisLabel:{fontSize:9}},yAxis:{type:'value',axisLabel:{fontSize:9,formatter:'¥{value}'},splitLine:{lineStyle:{color:'#f3f4f6'}}},series:[{type:'bar',data:days.map(d=>+dayMap[d].cost.toFixed(4)),itemStyle:{color:'#3b82f6'},barWidth:20}]})}
  // ② API 调用次数（折线图）
  const el2=document.getElementById('costCallChart');if(el2){const c2=window.echarts.init(el2);_costChartInstances.push(c2);c2.setOption({tooltip:{trigger:'axis',formatter:p=>p[0].axisValue+'<br/>调用: '+p[0].value+' 次'},grid:{top:28,left:56,right:18,bottom:28},xAxis:{type:'category',data:dayLabels,axisLabel:{fontSize:9}},yAxis:{type:'value',minInterval:1,axisLabel:{fontSize:9,formatter:'{value} 次'},splitLine:{lineStyle:{color:'#f3f4f6'}}},series:[{type:'line',data:days.map(d=>dayMap[d].calls),smooth:true,symbol:'circle',symbolSize:5,lineStyle:{color:'#3b82f6',width:2},itemStyle:{color:'#3b82f6'},areaStyle:{color:'rgba(59,130,246,.08)'}}]})}
  // ③ Token 消耗量（堆叠柱形：深色输入在上，浅色输出在下，无图例）
  const el3=document.getElementById('costTokenChart');if(el3){const c3=window.echarts.init(el3);_costChartInstances.push(c3);c3.setOption({tooltip:{trigger:'axis',formatter:ps=>{let h=ps[0].axisValue;ps.forEach(p=>{h+='<br/>'+p.marker+' '+p.seriesName+': '+(p.value>=1000?(p.value/1000).toFixed(1)+'k':p.value)});return h}},grid:{top:28,left:56,right:14,bottom:28},xAxis:{type:'category',data:dayLabels,axisLabel:{fontSize:9}},yAxis:{type:'value',axisLabel:{fontSize:9,formatter:v=>v>=1000?(v/1000).toFixed(0)+'k':v},splitLine:{lineStyle:{color:'#f3f4f6'}}},series:[{name:'输入',type:'bar',stack:'tokens',data:days.map(d=>dayMap[d].input),itemStyle:{color:'#3b82f6'},barWidth:14},{name:'输出',type:'bar',stack:'tokens',data:days.map(d=>dayMap[d].output),itemStyle:{color:'#93c5fd'},barWidth:14}]})}
}

// ── Review ──
function _delay(fn,ms){setTimeout(fn,ms)}
const reviewSubTab=ref('rules');const reviewRules=ref([]);const reviewEdit=ref(null);const reviewAuditors=ref([]);const auditorEdit=ref(null)
const reviewStats=ref({pending:0,today_reviewed:0,pass_rate:0,avg_duration:0});const reviewLogs=ref([]);const rvLogDays=ref(30)
const rvFilter=ref('');const rvStatusFilter=ref('');const rvSearch=ref('');const rvPage=ref(1);const allConfigs=ref([])
const filteredReview=computed(()=>{let l=reviewRules.value;if(rvFilter.value)l=l.filter(r=>(r.config_ids||[]).includes(rvFilter.value));if(rvStatusFilter.value==='enabled')l=l.filter(r=>r.enabled);if(rvStatusFilter.value==='disabled')l=l.filter(r=>!r.enabled);if(rvSearch.value)l=l.filter(r=>r.name.toLowerCase().includes(rvSearch.value.toLowerCase()));return l})
const pagedReviewRules=computed(()=>{const s=(rvPage.value-1)*10;return filteredReview.value.slice(s,s+10)})

async function loadReview(){try{const[p1,p2,p3,p4,p5,p6]=await Promise.all([app.api('/api/v1/review/rules'),app.api('/api/v1/review/auditors'),app.api('/api/v1/review/stats'),app.api('/api/v1/review/records?days=30&limit=9999'),app.api('/api/v1/extraction/tasks?days=30&limit=9999'),app.api('/api/v1/extraction/configs')]);const[j1,j2,j3,j4,j5,j6]=await Promise.all([p1.json(),p2.json(),p3.json(),p4.json(),p5.json(),p6.json()]);reviewRules.value=j1.rules||[];reviewAuditors.value=j2.auditors||[];reviewStats.value=j3;reviewRecords.value=j4.records||[];const tasks=j5.tasks||[];_taskNameMap={};tasks.forEach(t=>{_taskNameMap[t.id]=t.name||''});allConfigs.value=j6}catch(e){};renderReviewTrend()}
async function loadReviewLogs(){try{const r=await app.api('/api/v1/review/logs?days='+rvLogDays.value+'&limit=500');reviewLogs.value=((await r.json()).logs||[])}catch(e){}}
function rvLogTaskName(l){const t=l.target||'';const m=t.match(/^任务(.+)$/);if(m){const tid=m[1];return _taskNameMap[tid]||tid.slice(0,12)}return t||'—'}
function rvLogFileName(l){const t=l.target||'';const m=t.match(/^任务(.+)$/);if(m){const tid=m[1];const rr=reviewRecords.value.find(r=>r.task_id===tid);return (rr&&rr.source_ref)||''}return ''}
let _taskNameMap={}
const reviewRecords=ref([])
const reviewTaskSummary=computed(()=>{const map={};reviewRecords.value.forEach(r=>{const tid=r.task_id||'__unknown__';if(!map[tid])map[tid]={task_id:tid,task_name:_taskNameMap[tid]||tid,total:0,pending:0,approved:0,rejected:0};map[tid].total++;if(r.status==='pending')map[tid].pending++;else if(r.status==='approved'||r.status==='corrected')map[tid].approved++;else if(r.status==='rejected')map[tid].rejected++});return Object.values(map).sort((a,b)=>b.total-a.total)})
let _reviewTrendChart=null
function renderReviewTrend(){setTimeout(()=>{const el=document.getElementById('reviewTrendChart');if(!el||!window.echarts)return;if(_reviewTrendChart)try{_reviewTrendChart.dispose()}catch(e){}const days=[];const reviewed=[];const approved=[];const passRate=[];const now=new Date();for(let i=6;i>=0;i--){const d=new Date(now);d.setDate(d.getDate()-i);const ds=d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0');days.push(ds.slice(5));const prefix=ds;let rv=0,ap=0;reviewRecords.value.forEach(r=>{if((r.completed_at||r.created_at||'').startsWith(prefix)){rv++;if(r.status==='approved'||r.status==='corrected')ap++}});reviewed.push(rv);approved.push(ap);passRate.push(Math.min(100,rv>0?Math.round(ap/rv*100):0))}_reviewTrendChart=window.echarts.init(el);_reviewTrendChart.setOption({tooltip:{trigger:'axis'},legend:{data:['审核量','通过量','通过率'],top:4,left:'center',textStyle:{fontSize:10}},grid:{top:36,left:40,right:52,bottom:20},xAxis:{type:'category',data:days,axisLabel:{fontSize:10}},yAxis:[{type:'value',axisLabel:{fontSize:10},splitLine:{lineStyle:{color:'#f3f4f6'}}},{type:'value',min:0,max:100,axisLabel:{fontSize:10,formatter:'{value}%'}}],series:[{name:'审核量',type:'bar',data:reviewed,itemStyle:{color:'#3b82f6'},barMaxWidth:16,barGap:'0%'},{name:'通过量',type:'bar',data:approved,itemStyle:{color:'#93c5fd'},barMaxWidth:16},{name:'通过率',type:'line',yAxisIndex:1,data:passRate,itemStyle:{color:'#f59e0b'},lineStyle:{width:2},symbol:'circle',symbolSize:6}]})},300)}
function rvConfigLabel(r){const ids=r.config_ids||[];if(!ids.length)return'全部';return ids.map(id=>{const c=allConfigs.value.find(x=>x.id===id);return c?c.name:id.slice(0,8)}).join(',')}
function openReviewRuleEdit(r){reviewEdit.value=r?{...r,conditions:r.conditions||[]}:{id:'',name:'',enabled:true,config_ids:[],conditions:[],audit_mode:'single',trigger_mode:'any',primary_auditor:'',backup_auditors:[],audit_timeout:24,timeout_action:'auto_pass',joint_timeout:48,batch_limit:50,allow_transfer:true}}
async function saveReview(){const r=reviewEdit.value;if(!r.name.trim())return;await app.api(r.id?`/api/v1/review/rules/${r.id}`:'/api/v1/review/rules',{method:r.id?'PUT':'POST',body:r});reviewEdit.value=null;loadReview()}
async function toggleReviewRule(r){r.enabled=!r.enabled;try{await app.api('/api/v1/review/rules/'+r.id,{method:'PUT',body:{enabled:r.enabled}})}catch(e){r.enabled=!r.enabled}}
async function deleteReviewRule(r){await app.api('/api/v1/review/rules/'+r.id,{method:'DELETE'});loadReview()}
function openAuditorEdit(a){auditorEdit.value=a?{...a,_new:false}:{_new:true,username:'',config_types:[],daily_limit:200,priority:'high',status:'online'}}
async function saveAuditor(){const a=auditorEdit.value;if(!a.username.trim())return;await app.api(a._new?'/api/v1/review/auditors':'/api/v1/review/auditors/'+a.username,{method:a._new?'POST':'PUT',body:a});auditorEdit.value=null;loadReview()}
async function delAuditor(uname){await app.api('/api/v1/review/auditors/'+uname,{method:'DELETE'});loadReview()}

// ── Schedule ──
const schedPolicies=ref([]);const schedEdit=ref(null);const schedTab=ref('policies')
const schedStats=ref({running:0,queued:0,completed_today:0,utilization:0,max_concurrent:10})
const spFilter=ref('');const spStatusFilter=ref('');const spSearch=ref('');const spPage=ref(1);const spSelectedIds=ref([])
const allTasks=ref([])
const filteredSched=computed(()=>{let l=schedPolicies.value.filter(p=>p.policy_type!=='task_chain');if(spFilter.value)l=l.filter(p=>p.policy_type===spFilter.value);if(spStatusFilter.value==='enabled')l=l.filter(p=>p.enabled);if(spStatusFilter.value==='disabled')l=l.filter(p=>!p.enabled);if(spSearch.value)l=l.filter(p=>p.name.toLowerCase().includes(spSearch.value.toLowerCase()));return l})
const pagedSchedPolicies=computed(()=>{const s=(spPage.value-1)*10;return filteredSched.value.slice(s,s+10)})

async function loadSched(){try{schedPolicies.value=((await(await app.api('/api/v1/schedule/policies')).json()).policies||[]);const sr=await app.api('/api/v1/schedule/stats');schedStats.value=await sr.json()}catch(e){};try{const tr=await app.api('/api/v1/extraction/tasks?days=1&limit=999');allTasks.value=((await tr.json()).tasks||[])}catch(e){};if(schedTab.value==='monitor')_delay(renderSchedTrend,300)}
function openSchedEdit(p){schedEdit.value=p?reactive(JSON.parse(JSON.stringify(p))):reactive({id:'',name:'',policy_type:'rate_limit',enabled:true,config:{max_concurrent:5,per_user_max:0,overflow:'queue',reserved_slots:0}})}
async function saveSched(){const p=schedEdit.value;const isNew=!p.id;await app.api(isNew?'/api/v1/schedule/policies':'/api/v1/schedule/policies/'+p.id,{method:isNew?'POST':'PUT',body:p});schedEdit.value=null;loadSched()}
async function toggleSchedPolicy(p){p.enabled=!p.enabled;try{await app.api('/api/v1/schedule/policies/'+p.id,{method:'PUT',body:{enabled:p.enabled}})}catch(e){p.enabled=!p.enabled}}

// ── DAG Canvas ──
const _dagZoom=ref(1);const _dagPanX=ref(0);const _dagPanY=ref(0);const _dagSelected=ref(-1);const _dagCfgIdx=ref(-1)
const _dagDragging=ref(-1);const _dagDragSX=ref(0);const _dagDragSY=ref(0)
const _dagEdgeDragging=ref(false);const _dagEdgeFrom=ref('');const _dagEdgeFromPort=ref('');const _dagEdgeFromNode=ref(null)
const _dagTempX=ref(0);const _dagTempY=ref(0);const _dagPortHover=ref(-1)
const dagNodeTypes=[{type:'start',name:'开始'},{type:'task',name:'提取任务'},{type:'condition',name:'条件判断'},{type:'vote',name:'投票择优'},{type:'merge',name:'结果合并'},{type:'end',name:'结束'}]
function dagNodeById(id){return(schedEdit.value?.config?.dag_nodes||[]).find(n=>n.id===id)}
function dagNodeColor(t){const m={start:'#6366f1',task:'#3b82f6',condition:'#f59e0b',end:'#10b981',retry:'#ef4444',vote:'#8b5cf6',merge:'#06b6d4',split:'#ec4899'};return m[t]||'#6b7280'}
function dagNodeIcon(n){const m={start:'▶',task:'⚙',condition:'◇',end:'■',retry:'↻',vote:'⊕',merge:'∪',split:'⇉'};return m[n.type]||'●'}
function dagNodeLabel(n){const m={start:'数据输入',task:'模型提取',condition:'条件分流',end:'数据落库',retry:'失败重试',vote:'投票择优',merge:'结果合并',split:'数据拆分'};return m[n.type]||n.type||'节点'}
function dagAddNode(type){const p=schedEdit.value;if(!p)return;if(!p.config)p.config={};if(!p.config.dag_nodes)p.config.dag_nodes=[];if(!p.config.dag_edges)p.config.dag_edges=[]
  const x=100+Math.random()*400;const y=60+p.config.dag_nodes.length*70
  p.config.dag_nodes.push({id:'node_'+(p.config.dag_nodes.length+1)+'_'+Date.now(),type,x,y})
  _dagSelected.value=p.config.dag_nodes.length-1;_dagCfgIdx.value=p.config.dag_nodes.length-1
}
function dagDeleteNode(i){const p=schedEdit.value;if(!p)return;const nid=p.config.dag_nodes[i]?.id;p.config.dag_nodes.splice(i,1);p.config.dag_edges=(p.config.dag_edges||[]).filter(e=>e.from!==nid&&e.to!==nid);_dagSelected.value=-1;_dagCfgIdx.value=-1}
function dagNodeDown(i,e){_dagSelected.value=i;_dagDragging.value=i;_dagDragSX.value=e.clientX;_dagDragSY.value=e.clientY;e.stopPropagation()}
function dagPortOutDown(i,port,e){e.stopPropagation();e.preventDefault();const p=schedEdit.value;if(!p)return;const n=p.config.dag_nodes[i];_dagEdgeDragging.value=true;_dagEdgeFrom.value=n.id;_dagEdgeFromPort.value=port;_dagEdgeFromNode.value=n;_dagTempX.value=n.x;_dagTempY.value=n.y+18;_dagDragging.value=-1}
function dagPortInUp(i){if(!_dagEdgeDragging.value)return;const p=schedEdit.value;if(!p)return;const toNode=p.config.dag_nodes[i];const fromId=_dagEdgeFrom.value;const port=_dagEdgeFromPort.value;if(toNode.id===fromId){_dagEdgeDragging.value=false;return};if(!p.config.dag_edges)p.config.dag_edges=[];p.config.dag_edges=p.config.dag_edges.filter(e=>!(e.to===toNode.id&&e.from===fromId));p.config.dag_edges.push({from:fromId,to:toNode.id,port:port!=='out'?port:undefined});_dagEdgeDragging.value=false}
function dagMouseMove(e){const z=_dagZoom.value||1;if(_dagEdgeDragging.value){_dagTempX.value=Math.round(e.offsetX/z);_dagTempY.value=Math.round(e.offsetY/z);return}if(_dagDragging.value<0)return;const p=schedEdit.value;if(!p)return;const dx=(e.clientX-_dagDragSX.value)/z;const dy=(e.clientY-_dagDragSY.value)/z;const n=p.config.dag_nodes[_dagDragging.value];if(n){n.x=Math.round(n.x+dx);n.y=Math.round(n.y+dy)};_dagDragSX.value=e.clientX;_dagDragSY.value=e.clientY}
function dagMouseUp(){_dagDragging.value=-1;_dagEdgeDragging.value=false}
function dagCanvasClick(e){if(e.target===e.currentTarget||e.target.tagName==='svg'||e.target.tagName==='rect'||e.target.tagName==='pattern'){_dagSelected.value=-1;_dagEdgeDragging.value=false}}
function dagWheel(e){if(e.deltaY>0)_dagZoom.value=Math.max(0.3,(_dagZoom.value||1)-0.1);else _dagZoom.value=Math.min(2.5,(_dagZoom.value||1)+0.1)}
function dagResetView(){_dagZoom.value=1;_dagPanX.value=0;_dagPanY.value=0;_dagSelected.value=-1}
function dagDeleteEdge(idx){const p=schedEdit.value;if(!p)return;p.config.dag_edges.splice(idx,1)}
async function deleteSchedPolicy(p){await app.api('/api/v1/schedule/policies/'+p.id,{method:'DELETE'});loadSched()}
function spTypeLabel(t){const m={rate_limit:'限流',priority:'优先级'};return m[t]||t}
function spSummary(p){const c=p.config||{};if(p.policy_type==='rate_limit')return'最大'+ (c.max_concurrent||5) +'并发 · '+(c.overflow==='queue'?'排队':c.overflow==='reject'?'拒绝':'降级');return'—'}
let _schedChartInstances=[]
function _disposeSchedCharts(){_schedChartInstances.forEach(c=>{try{c.dispose()}catch(e){}});_schedChartInstances=[]}
function renderSchedTrend(){_disposeSchedCharts();const tasks=allTasks.value;if(!tasks||!tasks.length)return
  const el1=document.getElementById('schedTrendChart');if(el1){const hourMap={};for(let i=0;i<24;i++)hourMap[i]=0;tasks.forEach(t=>{try{const h=new Date(t.created_at).getHours();if(h>=0&&h<24)hourMap[h]++}catch(e){}});const hours=[],vals=[];for(let i=0;i<24;i++){hours.push(i+'时');vals.push(hourMap[i])}const c1=window.echarts.init(el1);_schedChartInstances.push(c1);c1.setOption({tooltip:{trigger:'axis'},grid:{top:8,left:44,right:14,bottom:22},xAxis:{type:'category',data:hours,axisLabel:{fontSize:9}},yAxis:{type:'value',minInterval:1,axisLabel:{fontSize:9},splitLine:{lineStyle:{color:'#f3f4f6'}}},series:[{type:'line',data:vals,smooth:true,itemStyle:{color:'#3b82f6'},lineStyle:{width:2},symbol:'circle',symbolSize:4,areaStyle:{color:'rgba(59,130,246,.08)'}}]})}
  const el2=document.getElementById('schedUserChart');if(el2){const userMap={};tasks.forEach(t=>{const u=t.created_by||t.username||'unknown';if(!userMap[u]){userMap[u]={};for(let i=0;i<24;i++)userMap[u][i]=0}try{const h=new Date(t.created_at).getHours();if(h>=0&&h<24)userMap[u][h]++}catch(e){}});const users=Object.keys(userMap);const colors=['#3b82f6','#10b981','#f59e0b','#ef4444','#8b5cf6','#06b6d4','#ec4899','#84cc16'];const series=users.map((u,i)=>({name:u,type:'line',data:Object.values(userMap[u]),smooth:true,symbol:'circle',symbolSize:3,lineStyle:{width:1.5},itemStyle:{color:colors[i%colors.length]}}));const hours=[];for(let i=0;i<24;i++)hours.push(i+'时');const c2=window.echarts.init(el2);_schedChartInstances.push(c2);c2.setOption({tooltip:{trigger:'axis'},legend:{type:'scroll',bottom:0,textStyle:{fontSize:9},itemWidth:12,itemHeight:8},grid:{top:8,left:44,right:14,bottom:36},xAxis:{type:'category',data:hours,axisLabel:{fontSize:9}},yAxis:{type:'value',minInterval:1,axisLabel:{fontSize:9},splitLine:{lineStyle:{color:'#f3f4f6'}}},series})}}

// ── Perm ──
const permUsers=ref([]);const userEdit=ref(null)
async function loadPerm(){try{permUsers.value=await(await app.api('/api/v1/admin/users')).json()}catch(e){}}
function openUserEdit(u){userEdit.value=u?{...u,_isNew:false,password:''}:{_isNew:true,username:'',password:'',role:'analyst',nickname:'',email:''}}
async function saveUser(){const u=userEdit.value;await app.api(u._isNew?'/api/v1/admin/users':`/api/v1/admin/users/${u.username}`,{method:u._isNew?'POST':'PUT',body:u});userEdit.value=null;loadPerm()}
async function delUser(u){if(!confirm(`确认删除「${u.username}」？`))return;await app.api(`/api/v1/admin/users/${u.username}`,{method:'DELETE'});loadPerm()}

function loadTab(k){active.value=k;if(k==='alerts')loadAlerts();else if(k==='cost')loadCost();else if(k==='review')loadReview();else if(k==='schedule')loadSched();else if(k==='perm')loadPerm()}
watch(()=>app.sysTabVersion,()=>{if(app.activeTab==='sys')loadTab(app.sysTab)})
function setupSplitDrag(){
  document.addEventListener('mousedown',function(e){
    const d=e.target.closest('.split-divider,.review-stats-divider,.cost-split-divider');if(!d)return
    const pane=d.parentElement;const left=pane.querySelector('.split-left,.review-stats-left,.cost-split-left');const right=pane.querySelector('.split-right,.review-stats-right,.cost-split-right')
    if(!left||!right)return
    const sX=e.clientX,sL=left.offsetWidth,sR=right.offsetWidth
    function move(ev){const dx=ev.clientX-sX;const nl=sL+dx,nr=sR-dx;if(nl<180||nr<180)return;left.style.flex='0 0 '+nl+'px';right.style.flex='0 0 '+nr+'px'}
    function up(){document.removeEventListener('mousemove',move);document.removeEventListener('mouseup',up)}
    document.addEventListener('mousemove',move);document.addEventListener('mouseup',up)
  })
}
onMounted(()=>{loadTab(app.sysTab);setupSplitDrag()})
</script>
<style scoped>
.tab-content{display:flex;flex-direction:column;flex:1;min-height:0;gap:12px}
h2{font-size:20px;font-weight:700;margin:0}
h2+p{font-size:12px;color:var(--c-text-muted);margin:4px 0 0}
.sub-tabs{display:flex;gap:0;border-bottom:2px solid var(--c-border-light);margin-bottom:12px;flex-shrink:0;align-self:stretch}
.sub-tab{padding:8px 16px;cursor:pointer;font-size:13px;font-weight:500;color:var(--c-text-secondary);border-bottom:2px solid transparent;transition:all .15s;background:none;border-top:none;border-left:none;border-right:none;margin-bottom:-2px}
.sub-tab:hover{color:var(--c-accent)}
.sub-tab.active{color:var(--c-accent);border-bottom-color:var(--c-accent)}
</style>
