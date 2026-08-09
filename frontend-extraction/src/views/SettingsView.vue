<template>
  <div class="main-body">

    <!-- ══════════ 告警通知 ══════════ -->
    <template v-if="active==='alerts'">
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:14px;"><div><h2>告警通知</h2><p>管理任务执行异常、完成、资源阈值等场景的通知策略</p></div><button class="tool-btn tool-btn-primary" @click="openAlertRuleEdit(null)"><span v-html="app.icons.edit" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>新建规则</button></div>
      <div class="split-pane" style="position:relative;">
      <div class="split-left" style="flex:1.6;">
      <!-- 通知渠道 -->
      <div class="card" style="margin-bottom:8px;overflow:hidden;">
        <div style="font-weight:600;font-size:13px;padding:10px 16px;border-bottom:1px solid var(--c-border-light);display:flex;align-items:center;gap:6px;"><span v-html="app.icons.settings" style="width:14px;height:14px;display:inline-flex;color:var(--c-accent);"></span>通知渠道</div>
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
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:14px;"><div><h2>成本管理</h2><p>管理模型计费规则、预算限额与成本统计</p></div><button class="tool-btn tool-btn-primary" @click="openCostEdit(null)">新增模型</button></div>
      <div class="stat-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:12px;">
        <div class="stat-card" style="background:linear-gradient(135deg,#f8fafc,#eef2f6);border-left:4px solid #3b82f6;cursor:pointer;padding:10px 12px;"><div class="stat-val" style="font-size:16px;">{{costTotal>0?'¥'+costTotal.toFixed(2):'—'}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#3b82f6;margin-right:6px;"></span>本期总成本</div></div>
        <div class="stat-card" style="background:linear-gradient(135deg,#f5fdf9,#e6f9f0,#d1f5e3);border-left:4px solid #6ee7b7;cursor:pointer;padding:10px 12px;"><div class="stat-val" style="color:#10b981;font-size:16px;">{{costBudgetPct>0?costBudgetPct.toFixed(1)+'%':'—'}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#10b981;margin-right:6px;"></span>预算使用率</div></div>
        <div class="stat-card" style="background:linear-gradient(135deg,#fffcf5,#fef6e0,#fde9b0);border-left:4px solid #f59e0b;cursor:pointer;padding:10px 12px;"><div class="stat-val" style="color:#d97706;font-size:16px;">{{costAlertCount}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#f59e0b;margin-right:6px;"></span>预警模型数</div></div>
        <div class="stat-card" style="background:linear-gradient(135deg,#f5f3ff,#ede9fe,#ddd6fe);border-left:4px solid #8b5cf6;cursor:pointer;padding:10px 12px;"><div class="stat-val" style="color:#7c3aed;font-size:16px;">{{costTotalCalls}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#8b5cf6;margin-right:6px;"></span>累计调用</div></div>
      </div>
      <div id="costChart" style="height:240px" v-if="costModels.length"></div>
      <cost-octopus v-if="!costModels.length"></cost-octopus>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px;margin-top:12px">
        <div v-for="m in costModels" :key="m.identifier" class="card" @click="openCostEdit(m)" style="cursor:pointer">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
            <span style="font-weight:600">{{m.name}} <span class="badge">{{m.pricing_mode}}</span></span>
            <span :style="{color:m.enabled?'#10b981':'#d1d5db'}">● {{m.enabled?'启用':'停用'}}</span>
          </div>
          <div class="progress" style="height:6px;margin-bottom:4px;"><div class="progress-bar" :class="(m.budget_usage_pct||0)>=80?'warning':(m.budget_usage_pct||0)>=100?'danger':'success'" :style="{width:Math.min(100,m.budget_usage_pct||0)+'%'}"></div></div>
          <div style="font-size:12px;color:var(--c-text-muted);">预算: ¥{{m.budget_limit||0}}/{{m.budget_period||'month'}} · <span :style="{color:(m.budget_usage_pct||0)>80?'#ef4444':'#10b981'}">{{(m.budget_usage_pct||0).toFixed(1)}}%</span> · 本月: ¥{{(m.month_cost||0).toFixed(2)}}</div>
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
      <div id="reviewTrendChart" style="height:200px;margin-bottom:12px;"></div>
      <div style="display:flex;border-bottom:2px solid var(--c-border-light);margin-bottom:12px;">
        <div v-for="rt in [{k:'rules',l:'审核规则'},{k:'auditors',l:'审核员'},{k:'stats',l:'审核统计'}]" :key="rt.k" @click="reviewSubTab=rt.k" style="padding:8px 16px;cursor:pointer;font-size:13px;font-weight:500;" :style="{color:reviewSubTab===rt.k?'var(--c-accent)':'var(--c-text-secondary)',borderBottom:reviewSubTab===rt.k?'2px solid var(--c-accent)':'2px solid transparent'}">{{rt.l}}</div>
      </div>
      <!-- 审核规则 Tab -->
      <div v-if="reviewSubTab==='rules'" class="card fill" style="overflow:hidden;">
        <div class="btn-group" style="padding:8px 12px;border-bottom:1px solid var(--c-border-light);"><button class="tool-btn tool-btn-primary" @click="openReviewRuleEdit(null)">新增规则</button><span style="flex:1;"></span><select v-model="rvFilter" @change="rvPage=1" style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:120px;"><option value="">全部类型</option><option v-for="c in allConfigs" :value="c.id">{{c.name}}</option></select><select v-model="rvStatusFilter" @change="rvPage=1" style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:100px;"><option value="">全部状态</option><option value="enabled">启用</option><option value="disabled">停用</option></select><input v-model="rvSearch" @input="rvPage=1" placeholder="搜索规则..." style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:160px;"></div>
        <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table><thead><tr><th>规则名称</th><th>适用配置</th><th>触发条件</th><th>审核人</th><th>状态</th><th style="width:130px;">操作</th></tr></thead><tbody>
          <tr v-for="r in pagedReviewRules" :key="r.id" style="height:34px;" :style="{opacity:r.enabled?'1':'.5'}"><td style="font-weight:500;font-size:12px;">{{r.name}}</td><td style="font-size:11px;color:var(--c-text-muted);">{{rvConfigLabel(r)}}</td><td style="font-size:11px;color:var(--c-text-muted);">{{r.trigger_mode==='all'?'全部结果':r.trigger_mode==='any'?'任一条件':'手动触发'}}</td><td style="font-size:11px;">{{r.primary_auditor||'—'}}<span v-if="r.backup_auditors&&r.backup_auditors.length"> 等{{r.backup_auditors.length+1}}人</span></td><td><span :style="{color:r.enabled?'#10b981':'#d1d5db'}">● {{r.enabled?'启用':'停用'}}</span></td><td><div class="btn-group"><button class="btn btn-xs btn-icon hover-blue" @click="openReviewRuleEdit(r)" title="编辑" v-html="app.icons.edit"></button><button class="btn btn-xs btn-icon" @click="toggleReviewRule(r)" :class="r.enabled?'hover-orange':'hover-green'" :title="r.enabled?'停用':'启用'" v-html="r.enabled?icons.pause:icons.play"></button><button class="btn btn-xs btn-icon hover-red" v-if="!r.enabled" @click="deleteReviewRule(r)" title="删除" v-html="app.icons.trash"></button></div></td></tr>
        </tbody></table></div>
        <div v-if="reviewRules.length===0" style="text-align:center;padding:40px;color:var(--c-text-muted);">暂无审核规则</div>
      </div>
      <!-- 审核员 Tab -->
      <div v-if="reviewSubTab==='auditors'" class="card fill" style="overflow:hidden;">
        <div style="padding:8px 12px;border-bottom:1px solid var(--c-border-light);"><button class="tool-btn tool-btn-primary" @click="openAuditorEdit(null)">添加审核员</button></div>
        <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table><thead><tr><th>审核员</th><th>负责配置</th><th>日上限</th><th>当前待审</th><th>今日已审</th><th>平均耗时</th><th>状态</th><th style="width:100px;">操作</th></tr></thead><tbody>
          <tr v-for="a in reviewAuditors" :key="a.username" style="height:34px;"><td style="font-weight:500;font-size:12px;">{{a.username}}</td><td style="font-size:11px;color:var(--c-text-muted);">{{(a.config_types||[]).join(', ')||'—'}}</td><td style="font-size:11px;">{{a.daily_limit||'—'}}</td><td style="font-size:11px;font-weight:500;" :style="{color:(a.current_pending||0)>=20?'#ef4444':(a.current_pending||0)>=10?'#f59e0b':''}">{{a.current_pending||0}}</td><td style="font-size:11px;">{{a.today_reviewed||0}}</td><td style="font-size:11px;">{{a.avg_duration_sec>0?(a.avg_duration_sec/60).toFixed(1)+'min':'—'}}</td><td><span :style="{color:a.status==='online'?'#10b981':a.status==='overload'?'#f59e0b':'#d1d5db'}">{{a.status==='online'?'● 在岗':a.status==='overload'?'⚠️ 过载':'○ 离岗'}}</span></td><td><div class="btn-group"><button class="btn btn-xs btn-icon hover-blue" @click="openAuditorEdit(a)" title="编辑" v-html="app.icons.edit"></button></div></td></tr>
        </tbody></table></div>
        <div v-if="reviewAuditors.length===0" style="text-align:center;padding:40px;color:var(--c-text-muted);">暂无审核员配置</div>
      </div>
      <!-- 审核统计 Tab -->
      <div v-if="reviewSubTab==='stats'" class="card fill" style="overflow:hidden;">
        <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:16px;padding:16px 20px;">
          <div style="text-align:center;padding:16px;background:#f8fafc;border-radius:8px;"><div style="font-size:24px;font-weight:700;">{{reviewStats.pending||0}}</div><div style="font-size:11px;color:var(--c-text-muted);">待审核</div></div>
          <div style="text-align:center;padding:16px;background:#f0fdf4;border-radius:8px;"><div style="font-size:24px;font-weight:700;color:#10b981;">{{reviewStats.today_reviewed||0}}</div><div style="font-size:11px;color:var(--c-text-muted);">今日审核数</div></div>
          <div style="text-align:center;padding:16px;background:#eff6ff;border-radius:8px;"><div style="font-size:24px;font-weight:700;color:#3b82f6;">{{reviewStats.pass_rate||0}}%</div><div style="font-size:11px;color:var(--c-text-muted);">通过率</div></div>
        </div>
      </div>
    </div>

    <!-- ══ 调度策略 ══ -->
    <div v-if="active==='schedule'" class="tab-content">
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:14px;"><div><h2>调度管理</h2><p>配置任务优先级、并发限流、任务链编排</p></div><button class="tool-btn tool-btn-primary" @click="openSchedEdit(null)">新增策略</button></div>
      <div class="stat-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:16px;">
        <div class="stat-card" style="background:linear-gradient(135deg,#eff6ff,#dbeafe);box-shadow:0 8px 24px -4px rgba(59,130,246,.2);border-left:4px solid #3b82f6;"><div class="stat-val" style="color:#2563eb;">{{schedStats.running||0}}</div><div class="stat-lbl">运行中</div></div>
        <div class="stat-card" style="background:linear-gradient(135deg,#fff7ed,#fef3c7);box-shadow:0 8px 24px -4px rgba(249,115,22,.2);border-left:4px solid #f59e0b;"><div class="stat-val" style="color:#d97706;">{{schedStats.queued||0}}</div><div class="stat-lbl">排队中</div></div>
        <div class="stat-card" style="background:linear-gradient(135deg,#f5fdf9,#e6f9f0,#d1f5e3);box-shadow:0 8px 24px -4px rgba(16,185,129,.25);border-left:4px solid #6ee7b7;"><div class="stat-val" style="color:#10b981;">{{schedStats.completed_today||0}}</div><div class="stat-lbl">今日完成</div></div>
        <div class="stat-card" style="background:linear-gradient(135deg,#f5f3ff,#ede9fe,#ddd6fe);box-shadow:0 8px 24px -4px rgba(139,92,246,.2);border-left:4px solid #a78bfa;"><div class="stat-val" style="color:#7c3aed;">{{schedStats.utilization||0}}%</div><div class="stat-lbl">资源利用率</div></div>
      </div>
      <div style="display:flex;border-bottom:2px solid var(--c-border-light);margin-bottom:12px;">
        <div v-for="st in [{k:'policies',l:'调度策略'},{k:'chain',l:'任务链'},{k:'limit',l:'限流配置'},{k:'monitor',l:'资源监控'}]" :key="st.k" @click="schedTab=st.k;if(st.k==='monitor'){setTimeout(renderSchedTrend,300)}" style="padding:8px 16px;cursor:pointer;font-size:13px;font-weight:500;" :style="{color:schedTab===st.k?'var(--c-accent)':'var(--c-text-secondary)',borderBottom:schedTab===st.k?'2px solid var(--c-accent)':'2px solid transparent'}">{{st.l}}</div>
      </div>
      <!-- 调度策略 Tab -->
      <div v-if="schedTab==='policies'" class="card fill" style="overflow:hidden;">
        <div class="btn-group" style="padding:8px 12px;border-bottom:1px solid var(--c-border-light);"><select v-model="spFilter" @change="spPage=1" style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:120px;"><option value="">全部类型</option><option value="priority">优先级</option><option value="rate_limit">限流</option><option value="task_chain">任务链</option></select><select v-model="spStatusFilter" @change="spPage=1" style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:100px;"><option value="">全部状态</option><option value="enabled">启用</option><option value="disabled">停用</option></select><input v-model="spSearch" @input="spPage=1" placeholder="搜索策略..." style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:150px;"></div>
        <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table><thead><tr><th style="width:30px;"></th><th>策略名称</th><th>类型</th><th>配置摘要</th><th>状态</th><th style="width:130px;">操作</th></tr></thead><tbody>
          <tr v-for="p in pagedSchedPolicies" :key="p.id" style="height:34px;" :style="{opacity:p.enabled?'1':'.5'}"><td><input type="checkbox" :value="p.id" v-model="spSelectedIds" style="width:13px;height:13px;"></td><td style="font-weight:500;font-size:12px;">{{p.name}}</td><td style="font-size:11px;">{{spTypeLabel(p.policy_type)}}</td><td style="font-size:11px;color:var(--c-text-muted);">{{spSummary(p)}}</td><td><span :style="{color:p.enabled?'#10b981':'#d1d5db'}">● {{p.enabled?'启用':'停用'}}</span></td><td><div class="btn-group"><button class="btn btn-xs btn-icon hover-blue" @click="openSchedEdit(p)" title="编辑" v-html="app.icons.edit"></button><button class="btn btn-xs btn-icon" @click="toggleSchedPolicy(p)" :class="p.enabled?'hover-orange':'hover-green'" :title="p.enabled?'停用':'启用'" v-html="p.enabled?icons.pause:icons.play"></button><button class="btn btn-xs btn-icon hover-red" v-if="!p.enabled" @click="deleteSchedPolicy(p)" title="删除" v-html="app.icons.trash"></button></div></td></tr>
        </tbody></table></div>
        <div v-if="schedPolicies.length===0" style="text-align:center;padding:40px;color:var(--c-text-muted);">暂无调度策略</div>
      </div>
      <!-- 任务链 Tab -->
      <div v-if="schedTab==='chain'" class="card fill" style="overflow:hidden;">
        <div style="padding:10px 16px;font-weight:600;font-size:12px;border-bottom:1px solid var(--c-border-light);">任务链模板 <span style="font-weight:400;color:var(--c-text-muted);">（通过调度策略—任务链创建和管理）</span></div>
        <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table><thead><tr><th>策略名称</th><th>节点描述</th><th>断点</th><th>重试</th><th>状态</th></tr></thead><tbody>
          <tr v-for="p in schedPolicies.filter(p=>p.policy_type==='task_chain')" :key="p.id" style="height:34px;"><td style="font-weight:500;">{{p.name}}</td><td style="font-size:11px;color:var(--c-text-muted);">{{p.config?.nodes_desc||'—'}}</td><td>{{p.config?.checkpoint?'✅':'—'}}</td><td>{{p.config?.max_retry||3}}次</td><td><span :style="{color:p.enabled?'#10b981':'#d1d5db'}">● {{p.enabled?'启用':'停用'}}</span></td></tr>
        </tbody></table></div>
      </div>
      <!-- 限流配置 Tab -->
      <div v-if="schedTab==='limit'" class="card fill" style="overflow:hidden;">
        <div style="padding:16px 20px;display:grid;grid-template-columns:repeat(3,1fr);gap:16px;">
          <div style="text-align:center;padding:16px;background:#f8fafc;border-radius:8px;"><div style="font-size:28px;font-weight:700;color:#3b82f6;">{{schedStats.running||0}} / {{schedStats.max_concurrent||10}}</div><div style="font-size:11px;color:var(--c-text-muted);margin-top:4px;">当前并发 / 最大并发</div><div class="progress" style="margin-top:8px;height:6px;"><div class="progress-bar" :class="(schedStats.running||0)/(schedStats.max_concurrent||10)>=1?'danger':(schedStats.running||0)/(schedStats.max_concurrent||10)>=0.8?'warning':'success'" :style="{width:Math.min(100,(schedStats.running||0)/(schedStats.max_concurrent||10)*100)+'%'}"></div></div></div>
          <div style="text-align:center;padding:16px;background:#fffbeb;border-radius:8px;"><div style="font-size:28px;font-weight:700;color:#d97706;">{{schedStats.queued||0}}</div><div style="font-size:11px;color:var(--c-text-muted);margin-top:4px;">排队等待中</div></div>
          <div style="text-align:center;padding:16px;background:#f0fdf4;border-radius:8px;"><div style="font-size:28px;font-weight:700;color:#10b981;">{{schedStats.utilization||0}}%</div><div style="font-size:11px;color:var(--c-text-muted);margin-top:4px;">资源利用率</div></div>
        </div>
        <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table><thead><tr><th>策略名称</th><th>维度</th><th>最大并发</th><th>当前运行</th><th>超限处理</th><th>预留槽位</th><th>状态</th></tr></thead><tbody>
          <tr v-for="p in schedPolicies.filter(p=>p.policy_type==='rate_limit')" :key="p.id" style="height:34px;"><td style="font-weight:500;">{{p.name}}</td><td style="font-size:11px;">{{({global:'全局',per_user:'单用户',per_model:'单模型'})[p.config?.dimension]||'—'}}</td><td>{{p.config?.max_concurrent||'—'}}</td><td style="color:var(--c-accent);font-weight:600;">{{schedStats.running||0}}</td><td style="font-size:11px;">{{({queue:'排队',reject:'拒绝',degrade:'降级'})[p.config?.overflow]||'—'}}</td><td>{{p.config?.reserved_slots||0}}</td><td><span :style="{color:p.enabled?'#10b981':'#d1d5db'}">● {{p.enabled?'启用':'停用'}}</span></td></tr>
        </tbody></table></div>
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
        </div>
      </div>
      <!-- 调度策略编辑 Modal -->
      <div v-if="schedEdit" class="modal-overlay" @click.self="schedEdit=null"><div class="modal-box" style="max-width:560px"><div class="modal-header"><h3>{{schedEdit.id?'编辑':'新建'}}调度策略</h3><button class="btn btn-ghost btn-sm" @click="schedEdit=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div><div class="modal-body">
        <div class="form-group"><label class="form-label">策略名称 <span style="color:var(--c-danger);">*</span></label><input class="form-input" v-model="schedEdit.name" maxlength="64" placeholder="例：通用限流策略"></div>
        <div class="form-row"><div class="form-group"><label class="form-label">策略类型</label><select class="form-select" v-model="schedEdit.policy_type"><option value="rate_limit">限流策略</option><option value="task_chain">任务链</option></select></div><div class="form-group"><label class="form-label">状态</label><select class="form-select" v-model="schedEdit.enabled"><option :value="true">● 启用</option><option :value="false">○ 停用</option></select></div></div>
        <div v-if="schedEdit.policy_type==='rate_limit'">
          <div class="form-row"><div class="form-group"><label class="form-label">最大并发数 <span style="color:var(--c-danger);">*</span></label><input class="form-input" type="number" v-model.number="schedEdit.config.max_concurrent" min="1"></div><div class="form-group"><label class="form-label">单用户上限</label><input class="form-input" type="number" v-model.number="schedEdit.config.per_user_max" min="0" placeholder="0=不限"></div></div>
          <div class="form-row"><div class="form-group"><label class="form-label">超限处理</label><select class="form-select" v-model="schedEdit.config.overflow"><option value="queue">排队等待</option><option value="reject">拒绝执行</option><option value="degrade">降级执行</option></select></div><div class="form-group"><label class="form-label">预留槽位</label><input class="form-input" type="number" v-model.number="schedEdit.config.reserved_slots" min="0"></div></div>
        </div>
        <!-- DAG画布 (task_chain) -->
        <div v-if="schedEdit.policy_type==='task_chain'" style="border:1px solid var(--c-border);border-radius:10px;padding:14px 16px;background:#fff;margin-top:12px;">
          <div style="font-size:12px;font-weight:700;margin-bottom:10px;">🔀 数据流编排 <span style="font-weight:400;font-size:10px;color:var(--c-text-muted);">点击左侧节点添加 · 拖拽移动 · 双击配置</span></div>
          <div style="border:1px solid var(--c-border);border-radius:10px;overflow:hidden;position:relative;min-height:400px;background:#f8fafc;" @wheel.prevent="dagWheel" @mousemove="dagMouseMove" @mouseup="dagMouseUp" @mouseleave="dagMouseUp" @contextmenu.prevent @click="dagCanvasClick" @dragover.prevent>
            <svg width="100%" height="100%" style="position:absolute;inset:0;pointer-events:none;z-index:0;">
              <defs><pattern id="dagGrid3" width="20" height="20" patternUnits="userSpaceOnUse"><circle cx="10" cy="10" r="0.4" fill="#e2e8f0"/></pattern></defs>
              <rect width="100%" height="100%" fill="url(#dagGrid3)"/>
            </svg>
            <div v-if="!(schedEdit.config.dag_nodes||[]).length" style="position:absolute;inset:0;display:flex;align-items:center;justify-content:center;pointer-events:none;z-index:1;"><div style="text-align:center;color:var(--c-text-muted);"><div style="font-size:32px;margin-bottom:8px;">⚡</div><div style="font-size:12px;font-weight:600;">从左侧面板点击节点添加到画布</div></div></div>
            <div v-if="(schedEdit.config.dag_nodes||[]).length" style="position:absolute;bottom:8px;left:8px;z-index:20;font-size:10px;color:var(--c-text-muted);background:rgba(255,255,255,.8);padding:2px 6px;border-radius:4px;">{{Math.round((_dagZoom||1)*100)}}%</div>
            <div :style="{transform:'scale('+(_dagZoom||1)+') translate('+(_dagPanX||0)+'px,'+(_dagPanY||0)+'px)',transformOrigin:'0 0',width:'100%',height:'100%',position:'absolute',inset:0}">
              <svg width="100%" height="100%" style="position:absolute;inset:0;pointer-events:none;z-index:5;">
                <defs><marker id="dagArrow3" markerWidth="6" markerHeight="4" refX="5" refY="2" orient="auto"><polygon points="0 0, 6 2, 0 4" fill="#a8b4c4"/></marker></defs>
                <g v-for="(e,ei) in (schedEdit.config.dag_edges||[])" :key="'e3'+ei" style="cursor:pointer;" @click.stop="dagDeleteEdge(ei)" @mouseenter="$event.target.querySelector('line').setAttribute('stroke','#ef4444');$event.target.querySelector('line').setAttribute('stroke-width','3')" @mouseleave="$event.target.querySelector('line').setAttribute('stroke','#a8b4c4');$event.target.querySelector('line').setAttribute('stroke-width','2')">
                  <line :x1="dagNodeById(e.from)?.x||0" :y1="(dagNodeById(e.from)?.y||0)+18" :x2="dagNodeById(e.to)?.x||0" :y2="(dagNodeById(e.to)?.y||0)+18" stroke="#a8b4c4" stroke-width="2" marker-end="url(#dagArrow3)"/>
                  <text v-if="e.port==='true'||e.port==='false'" :x="((dagNodeById(e.from)?.x||0)+(dagNodeById(e.to)?.x||0))/2" :y="((dagNodeById(e.from)?.y||0)+(dagNodeById(e.to)?.y||0))/2+12" text-anchor="middle" font-size="9" :fill="e.port==='true'?'#10b981':'#f59e0b'" font-weight="600">{{e.port==='true'?'满足':'不满足'}}</text>
                </g>
              </svg>
              <div v-for="(n,i) in (schedEdit.config.dag_nodes||[])" :key="'n3'+i"
                   :style="{position:'absolute',left:(n.x-55)+'px',top:(n.y-18)+'px',width:'110px',zIndex:10,cursor:'move',userSelect:'none'}"
                   @mousedown.stop="dagNodeDown(i,$event)" @dblclick.stop="_dagCfgIdx===i?_dagCfgIdx=-1:_dagCfgIdx=i">
                <!-- Input port -->
                <div v-if="n.type!=='start'" @mouseup.stop="dagPortInUp(i)" @mouseenter="_dagPortHover=i" @mouseleave="_dagPortHover=-1" :style="{position:'absolute',left:'-3px',top:'50%',transform:'translateY(-50%)',width:_dagPortHover===i||_dagEdgeDragging?'10px':'6px',height:_dagPortHover===i||_dagEdgeDragging?'10px':'6px',borderRadius:'50%',background:_dagPortHover===i||_dagEdgeDragging?'#3b82f6':'#9ca3af',border:_dagPortHover===i||_dagEdgeDragging?'2px solid #fff':'2px solid transparent',boxShadow:_dagPortHover===i||_dagEdgeDragging?'0 0 0 1px #3b82f6':'none',zIndex:3,transition:'all .15s',cursor:'crosshair'}" title="连线至此"></div>
                <!-- Node body -->
                <div :style="{background:'linear-gradient(135deg,'+dagNodeColor(n.type)+','+dagNodeColor(n.type)+'dd)',color:'#fff',borderRadius:'10px',display:'flex',alignItems:'center',justifyContent:'center',fontSize:'11px',fontWeight:'500',padding:'8px 12px',boxShadow:_dagSelected===i?'0 0 0 2px rgba(59,130,246,.4),0 6px 20px rgba(0,0,0,.12)':'0 1px 3px rgba(0,0,0,.08)',transition:'box-shadow .2s',transform:_dagSelected===i?'scale(1.04)':'scale(1)'}">{{dagNodeIcon(n.type)}} {{dagNodeLabel(n)}}</div>
                <!-- Single output port -->
                <div v-if="n.type!=='end'&&n.type!=='condition'" @mousedown.stop="dagPortOutDown(i,'out',$event)" @mouseenter="_dagPortHover=i" @mouseleave="_dagPortHover=-1" :style="{position:'absolute',right:'-3px',top:'50%',transform:'translateY(-50%)',width:_dagPortHover===i||_dagEdgeDragging?'10px':'6px',height:_dagPortHover===i||_dagEdgeDragging?'10px':'6px',borderRadius:'50%',background:_dagPortHover===i||_dagEdgeDragging?'#10b981':'#9ca3af',border:_dagPortHover===i||_dagEdgeDragging?'2px solid #fff':'2px solid transparent',boxShadow:_dagPortHover===i||_dagEdgeDragging?'0 0 0 1px #10b981':'none',zIndex:3,transition:'all .15s',cursor:'grab'}" title="拖拽连线"></div>
                <!-- Condition dual output -->
                <div v-if="n.type==='condition'" @mousedown.stop="dagPortOutDown(i,'true',$event)" :style="{position:'absolute',right:'-3px',top:'25%',width:_dagPortHover===i?'10px':'6px',height:_dagPortHover===i?'10px':'6px',borderRadius:'50%',background:_dagPortHover===i?'#10b981':'#9ca3af',border:_dagPortHover===i?'2px solid #fff':'2px solid transparent',boxShadow:_dagPortHover===i?'0 0 0 1px #10b981':'none',zIndex:3,transition:'all .15s',cursor:'grab'}" title="满足条件"><span v-if="_dagPortHover===i" style="position:absolute;left:10px;top:-2px;font-size:8px;color:#10b981;white-space:nowrap;">满足</span></div>
                <div v-if="n.type==='condition'" @mousedown.stop="dagPortOutDown(i,'false',$event)" :style="{position:'absolute',right:'-3px',top:'70%',width:_dagPortHover===i?'10px':'6px',height:_dagPortHover===i?'10px':'6px',borderRadius:'50%',background:_dagPortHover===i?'#f59e0b':'#9ca3af',border:_dagPortHover===i?'2px solid #fff':'2px solid transparent',boxShadow:_dagPortHover===i?'0 0 0 1px #f59e0b':'none',zIndex:3,transition:'all .15s',cursor:'grab'}" title="不满足"><span v-if="_dagPortHover===i" style="position:absolute;left:10px;top:-2px;font-size:8px;color:#f59e0b;white-space:nowrap;">不满足</span></div>
                <!-- Delete button -->
                <div v-if="_dagSelected===i" @click.stop="dagDeleteNode(i)" style="position:absolute;top:-8px;right:-8px;z-index:20;width:18px;height:18px;border-radius:50%;background:#ef4444;color:#fff;display:flex;align-items:center;justify-content:center;font-size:10px;cursor:pointer;box-shadow:0 0 0 3px rgba(239,68,68,.2);"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></div>
              </div>
              <!-- Temp edge line while dragging -->
              <svg v-if="_dagEdgeDragging" width="100%" height="100%" style="position:absolute;inset:0;pointer-events:none;z-index:8;">
                <line :x1="_dagEdgeFromNode?.x||0" :y1="(_dagEdgeFromNode?.y||0)+18" :x2="_dagTempX" :y2="_dagTempY" stroke="#3b82f6" stroke-width="2" stroke-dasharray="6 3"/>
              </svg>
            </div>
            <div style="position:absolute;top:8px;right:8px;z-index:20;"><div @click.stop="dagResetView" title="居中" style="width:26px;height:26px;border-radius:6px;background:rgba(255,255,255,.9);border:1px solid var(--c-border);display:flex;align-items:center;justify-content:center;cursor:pointer;font-size:12px;box-shadow:0 1px 4px rgba(0,0,0,.08);">⊞</div></div>
            <div style="position:absolute;top:8px;left:8px;z-index:20;display:flex;flex-direction:column;gap:2px;">
              <div style="background:rgba(255,255,255,.94);border:1px solid var(--c-border);border-radius:6px;overflow:hidden;box-shadow:0 1px 4px rgba(0,0,0,.06);">
                <div v-for="t in dagNodeTypes" :key="t.type" @click="dagAddNode(t.type)" style="display:flex;align-items:center;gap:4px;padding:3px 8px;cursor:pointer;font-size:10px;color:var(--c-text);white-space:nowrap;border-bottom:1px solid var(--c-border-light);" @mouseenter="$event.target.style.background='var(--c-surface-alt)'" @mouseleave="$event.target.style.background=''"><span :style="{color:dagNodeColor(t.type),fontSize:'12px'}">{{dagNodeIcon({type:t.type})}}</span>{{t.name}}</div>
              </div>
            </div>
          </div>
          <div v-if="_dagCfgIdx>=0&&schedEdit.config.dag_nodes[_dagCfgIdx]" style="margin-top:10px;padding:12px 14px;border:1px solid var(--c-border);border-radius:8px;background:var(--c-surface-alt);">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;"><span style="font-weight:700;font-size:12px;">{{dagNodeLabel(schedEdit.config.dag_nodes[_dagCfgIdx])}} 配置</span><span @click="_dagCfgIdx=-1" style="cursor:pointer;"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></span></div>
            <div v-if="schedEdit.config.dag_nodes[_dagCfgIdx].type==='task'" style="display:flex;gap:8px;">
              <select v-model="schedEdit.config.dag_nodes[_dagCfgIdx].config_id" style="flex:1;padding:4px 6px;border:1px solid var(--c-border);border-radius:4px;font-size:11px;"><option value="">选择提取配置...</option><option v-for="c in allConfigs" :value="c.id">{{c.name}}</option></select>
              <select v-model="schedEdit.config.dag_nodes[_dagCfgIdx].model_id" style="flex:1;padding:4px 6px;border:1px solid var(--c-border);border-radius:4px;font-size:11px;"><option value="">选择模型...</option><option v-for="m in availableModels" :value="m.identifier">{{m.name}}</option></select>
            </div>
            <div v-else style="font-size:10px;color:var(--c-text-muted);">此节点类型无需额外配置</div>
          </div>
        </div>
        <div class="modal-actions"><button class="btn" @click="schedEdit=null">取消</button><button class="btn btn-primary" @click="saveSched">保存</button></div>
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
        <div class="form-row" style="margin-bottom:16px;"><div class="form-group"><label class="form-label">提供商</label><select class="form-select" v-model="costEdit.provider"><option value="deepseek">深度求索</option><option value="anthropic">Anthropic</option><option value="openai">OpenAI</option><option value="internal">内部模型</option><option value="other">其他</option></select></div><div class="form-group"><label class="form-label">状态</label><div style="display:flex;align-items:center;gap:10px;height:38px;"><label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;"><input type="checkbox" v-model="costEdit.enabled" style="display:none;"><span :style="{display:'inline-block',width:'32px',height:'18px',borderRadius:'9px',background:costEdit.enabled?'#10b981':'#d1d5db',position:'relative',transition:'background .2s'}"><span style="position:absolute;top:'2px';width:'14px';height:'14px';borderRadius:'50%';background:'#fff';transition:'left .2s';boxShadow:'0 1px 3px rgba(0,0,0,.15)'" :style="{left:costEdit.enabled?'16px':'2px'}"></span></span><span style="font-size:12px;">{{costEdit.enabled?'启用':'停用'}}</span></label></div></div></div>
        <!-- 计费与计价 -->
        <div style="border:1px solid var(--c-border);border-radius:8px;margin-bottom:12px;">
          <div style="font-weight:600;font-size:12px;padding:8px 12px;border-bottom:1px solid var(--c-border-light);background:var(--c-surface-alt);">⚡ 计费与计价</div>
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
          <div style="font-weight:600;font-size:12px;padding:8px 12px;border-bottom:1px solid var(--c-border-light);background:var(--c-surface-alt);">📊 预算与超限管控</div>
          <div style="padding:14px;">
            <div class="form-row"><div class="form-group"><label class="form-label">预算周期</label><select class="form-select" v-model="costEdit.budget_period"><option value="monthly">月度</option><option value="weekly">每周</option><option value="daily">每日</option></select></div><div class="form-group"><label class="form-label">预算上限 <span style="color:var(--c-danger);">*</span></label><input class="form-input" type="number" v-model.number="costEdit.budget_limit" min="0" step="0.01" placeholder="0.00"></div></div>
            <!-- 预警阈值 -->
            <div style="border:1px solid var(--c-border-light);border-radius:6px;padding:10px;margin-top:10px;">
              <div style="display:flex;align-items:center;gap:8px;">
                <label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;"><input type="checkbox" v-model="costEdit.warn_enabled" style="display:none;"><span :style="{display:'inline-block',width:'32px',height:'18px',borderRadius:'9px',background:costEdit.warn_enabled?'#10b981':'#d1d5db',position:'relative'}"><span style="position:absolute;top:'2px';width:'14px';height:'14px';borderRadius:'50%';background:'#fff';boxShadow:'0 1px 3px rgba(0,0,0,.15)'" :style="{left:costEdit.warn_enabled?'16px':'2px'}"></span></span></label>
                <span style="font-size:12px;font-weight:500;">预警阈值</span>
                <select v-if="costEdit.warn_enabled" v-model="costEdit.warn_type" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:100px;"><option value="percent">按百分比</option><option value="fixed">按固定金额</option></select>
                <input v-if="costEdit.warn_enabled" v-model.number="costEdit.warn_value" type="number" :placeholder="costEdit.warn_type==='percent'?'80':'500'" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:100px;">
                <span v-if="!costEdit.warn_enabled" style="font-size:11px;color:var(--c-text-muted);">未启用</span>
              </div>
              <div v-if="costEdit.warn_enabled" style="margin-top:8px;padding-top:8px;border-top:1px dashed var(--c-border-light);">
                <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px;"><span style="font-size:11px;font-weight:500;">通知渠道</span>
                  <label v-for="ch in alertChannels" :key="ch.type" style="display:inline-flex;align-items:center;gap:4px;font-size:11px;cursor:pointer;" :style="{opacity:(!ch.enabled||ch.connected===false)?'.4':'1'}"><input type="checkbox" :value="ch.type" v-model="costEdit.warn_channels" :disabled="!ch.enabled||ch.connected===false"> {{ch.name}}</label>
                </div>
              </div>
            </div>
            <!-- 限额阈值 -->
            <div style="border:1px solid var(--c-border-light);border-radius:6px;padding:10px;margin-top:8px;">
              <div style="display:flex;align-items:center;gap:8px;">
                <label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;"><input type="checkbox" v-model="costEdit.limit_enabled" style="display:none;"><span :style="{display:'inline-block',width:'32px',height:'18px',borderRadius:'9px',background:costEdit.limit_enabled?'#10b981':'#d1d5db',position:'relative'}"><span style="position:absolute;top:'2px';width:'14px';height:'14px';borderRadius:'50%';background:'#fff';boxShadow:'0 1px 3px rgba(0,0,0,.15)'" :style="{left:costEdit.limit_enabled?'16px':'2px'}"></span></span></label>
                <span style="font-size:12px;font-weight:500;">限额阈值</span>
                <select v-if="costEdit.limit_enabled" v-model="costEdit.limit_type" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:100px;"><option value="percent">按百分比</option><option value="fixed">按固定金额</option></select>
                <input v-if="costEdit.limit_enabled" v-model.number="costEdit.limit_value" type="number" :placeholder="costEdit.limit_type==='percent'?'100':'1000'" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:100px;">
                <span v-if="!costEdit.limit_enabled" style="font-size:11px;color:var(--c-text-muted);">未启用</span>
              </div>
              <div v-if="costEdit.limit_enabled" style="margin-top:8px;padding-top:8px;border-top:1px dashed var(--c-border-light);">
                <div style="display:flex;align-items:center;gap:10px;"><span style="font-size:11px;font-weight:500;">处置动作</span><select v-model="costEdit.limit_action" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;max-width:200px;"><option value="alert">仅告警</option><option value="throttle">访问限流</option><option value="block">暂停模型调用</option><option value="fallback">自动降级路由</option></select></div>
                <div v-if="costEdit.limit_action==='alert'" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:8px;"><span style="font-size:11px;font-weight:500;">通知渠道</span>
                  <label v-for="ch in alertChannels" :key="ch.type" style="display:inline-flex;align-items:center;gap:4px;font-size:11px;cursor:pointer;" :style="{opacity:(!ch.enabled||ch.connected===false)?'.4':'1'}"><input type="checkbox" :value="ch.type" v-model="costEdit.limit_channels" :disabled="!ch.enabled||ch.connected===false"> {{ch.name}}</label>
                </div>
                <div v-if="costEdit.limit_action==='throttle'" style="margin-top:8px;padding:8px 12px;background:#fffbeb;border-radius:6px;border:1px dashed #fcd34d;"><div style="display:flex;align-items:center;gap:10px;"><span style="font-size:11px;font-weight:500;">限流速率</span><input v-model.number="costEdit.throttle_rps" type="number" min="0.1" step="0.1" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:80px;"><span style="font-size:11px;color:var(--c-text-muted);">次/秒</span></div></div>
              </div>
            </div>
          </div>
        </div>
      </div>
      <div class="modal-footer"><span v-if="costFormError" style="font-size:12px;color:var(--c-danger);">{{costFormError}}</span><span v-else></span><div style="display:flex;gap:8px;"><button class="btn btn-sm" @click="costEdit=null">取消</button><button class="tool-btn tool-btn-primary" @click="saveCost">{{costEdit.id?'保存修改':'创建模型'}}</button></div></div>
    </div></div>

    <div v-if="reviewEdit" class="modal-overlay" @click.self="reviewEdit=null"><div class="modal-box" style="max-width:500px"><div class="modal-header"><h3>{{reviewEdit.id?'编辑':'新建'}}审核规则</h3><button class="btn btn-ghost btn-sm" @click="reviewEdit=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div><div class="modal-body"><div class="form-group"><label class="form-label">名称</label><input v-model="reviewEdit.name" class="form-input"></div><div class="form-group"><label class="form-label">触发模式</label><select v-model="reviewEdit.trigger_mode" class="form-select"><option value="all">全部</option><option value="any">任一</option><option value="none">手动</option></select></div><div class="form-group"><label class="form-label">审核员</label><select v-model="reviewEdit.primary_auditor" class="form-select"><option value="">— 选择 —</option><option v-for="a in reviewAuditors" :key="a.username" :value="a.username">{{a.username}}</option></select></div><div class="modal-actions"><button class="btn" @click="reviewEdit=null">取消</button><button class="btn btn-primary" @click="saveReview">保存</button></div></div></div></div>

    <div v-if="auditorEdit" class="modal-overlay" @click.self="auditorEdit=null"><div class="modal-box" style="max-width:440px"><div class="modal-header"><h3>{{auditorEdit._new?'添加':'编辑'}}审核员</h3><button class="btn btn-ghost btn-sm" @click="auditorEdit=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div><div class="modal-body"><div class="form-group"><label class="form-label">用户名</label><input v-model="auditorEdit.username" class="form-input" :disabled="!auditorEdit._new"></div><div class="form-group"><label class="form-label">邮箱</label><input v-model="auditorEdit.email" class="form-input"></div><div class="modal-actions"><button class="btn" @click="auditorEdit=null">取消</button><button class="btn btn-primary" @click="saveAuditor">保存</button></div></div></div></div>


    <div v-if="userEdit" class="modal-overlay" @click.self="userEdit=null"><div class="modal-box" style="max-width:440px"><div class="modal-header"><h3>{{userEdit._isNew?'新建':'编辑'}}用户</h3><button class="btn btn-ghost btn-sm" @click="userEdit=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div><div class="modal-body"><div class="form-group"><label class="form-label">用户名</label><input v-model="userEdit.username" class="form-input" :disabled="!userEdit._isNew"></div><div class="form-group" v-if="userEdit._isNew"><label class="form-label">密码</label><input v-model="userEdit.password" type="password" class="form-input"></div><div class="form-group"><label class="form-label">角色</label><select v-model="userEdit.role" class="form-select"><option value="admin">admin</option><option value="analyst">analyst</option><option value="editor">editor</option><option value="viewer">viewer</option></select></div><div class="form-group"><label class="form-label">昵称</label><input v-model="userEdit.nickname" class="form-input"></div><div class="form-group"><label class="form-label">邮箱</label><input v-model="userEdit.email" class="form-input"></div><div class="modal-actions"><button class="btn" @click="userEdit=null">取消</button><button class="btn btn-primary" @click="saveUser">保存</button></div></div></div></div>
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
  let hs=alertHistory.value;if(selectedRuleName.value)hs=hs.filter(h=>h.rule_name===selectedRuleName.value);if(histStatusFilter.value)hs=hs.filter(h=>h.status===histStatusFilter.value);if(histChannelFilter.value)hs=hs.filter(h=>(h.channel||'').indexOf(histChannelFilter.value)>=0);if(histSearch.value)hs=hs.filter(h=>(h.message||'').includes(histSearch.value)||(h.rule_name||'').includes(histSearch.value));if(histTimeFilter.value==='today'){const t=new Date();t.setHours(0,0,0,0);hs=hs.filter(h=>new Date(h.triggered_at||h.created_at)>=t)}else if(histTimeFilter.value==='yesterday'){const d1=new Date();d1.setDate(d1.getDate()-1);d1.setHours(0,0,0,0);const d2=new Date();d2.setHours(0,0,0,0);hs=hs.filter(h=>{const d=new Date(h.triggered_at||h.created_at);return d>=d1&&d<d2})}else if(histTimeFilter.value==='7d'){const d7=new Date();d7.setDate(d7.getDate()-7);hs=hs.filter(h=>new Date(h.triggered_at||h.created_at)>=d7)}return hs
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
const costSubTab=ref('models');const costModels=ref([]);const costEdit=ref(null);const costPickedModel=ref('');const availableModels=ref([]);const costFormError=ref('')
const costTotal=computed(()=>costModels.value.reduce((s,m)=>s+(m.month_cost||0),0))
const costBudgetPct=computed(()=>{const totalCost=costModels.value.reduce((s,m)=>s+(m.month_cost||0),0);const totalBudget=costModels.value.reduce((s,m)=>s+((m.budget_limit||m.monthly_budget||0)),0);return totalBudget>0?totalCost/totalBudget*100:0})
const costAlertCount=computed(()=>costModels.value.filter(m=>m.warn_enabled&&(m.budget_usage_pct||0)>=(m.warn_value||80)).length)
const costTotalCalls=computed(()=>costModels.value.reduce((s,m)=>s+(m.total_calls||0),0))
const costSettleOpen=ref(false)

async function loadCost(){try{costModels.value=await(await app.api('/api/v1/cost/models')).json()}catch(e){};try{availableModels.value=((await(await app.api('/api/v1/extraction/models')).json())||[]).map(m=>({...m,identifier:m.id,has_pricing:costModels.value.some(c=>c.identifier===m.id)}))}catch(e){};setTimeout(renderChart,300)}
function openCostEdit(m){costFormError.value='';costPickedModel.value='';costSettleOpen.value=false;costEdit.value=m?reactive(JSON.parse(JSON.stringify({...m,pricing_mode:m.pricing_mode||'token',budget_period:m.budget_period||'monthly',budget_limit:m.budget_limit||0,input_price:m.input_price||0,output_price:m.output_price||0,warn_enabled:m.warn_enabled||false,warn_type:m.warn_type||'percent',warn_value:m.warn_value||80,warn_channels:m.warn_channels||[],limit_enabled:m.limit_enabled||false,limit_type:m.limit_type||'percent',limit_value:m.limit_value||100,limit_action:m.limit_action||'alert',limit_channels:m.limit_channels||[],throttle_rps:m.throttle_rps||1,provider:m.provider||'deepseek',enabled:m.enabled!==false}))):reactive({id:'',identifier:'',name:'',pricing_mode:'token',budget_period:'monthly',budget_limit:0,input_price:0,output_price:0,warn_enabled:false,warn_type:'percent',warn_value:80,warn_channels:[],limit_enabled:false,limit_type:'percent',limit_value:100,limit_action:'alert',limit_channels:[],throttle_rps:1,provider:'deepseek',enabled:true})}
function onPricingModeChange(){}
function onPickCostModel(){const m=availableModels.value.find(x=>x.identifier===costPickedModel.value);if(m){costEdit.value.name=m.name;costEdit.value.identifier=m.identifier;costEdit.value.provider=m.provider||'deepseek'}}
async function saveCost(){const c=JSON.parse(JSON.stringify(costEdit.value));delete c._init;const isNew=!c.id;if(!c.name){costFormError.value='请输入模型名称';return}try{await app.api(isNew?'/api/v1/cost/models':'/api/v1/cost/models/'+c.identifier,{method:isNew?'POST':'PUT',body:c});costEdit.value=null;loadCost()}catch(e){costFormError.value=e.message||'保存失败'}}
function renderChart(){setTimeout(()=>{const el=document.getElementById('costChart');if(!el||!window.echarts||!costModels.value.length)return;const c=window.echarts.init(el);c.setOption({tooltip:{trigger:'axis'},grid:{top:10,left:40,right:20,bottom:30},xAxis:{type:'category',data:costModels.value.map(m=>m.name?.slice(0,12)||''),axisLabel:{fontSize:9}},yAxis:{type:'value',max:100,axisLabel:{fontSize:9,formatter:'{value}%'}},series:[{type:'bar',data:costModels.value.map(m=>({value:m.budget_usage_pct||0,itemStyle:{color:(m.budget_usage_pct||0)>80?'#ef4444':'#3b82f6'}})),barMaxWidth:30}]})},300)}

// ── Review ──
const reviewSubTab=ref('rules');const reviewRules=ref([]);const reviewEdit=ref(null);const reviewAuditors=ref([]);const auditorEdit=ref(null)
const reviewStats=ref({pending:0,today_reviewed:0,pass_rate:0,avg_duration:0})
const rvFilter=ref('');const rvStatusFilter=ref('');const rvSearch=ref('');const rvPage=ref(1);const allConfigs=ref([])
const filteredReview=computed(()=>{let l=reviewRules.value;if(rvFilter.value)l=l.filter(r=>(r.config_ids||[]).includes(rvFilter.value));if(rvStatusFilter.value==='enabled')l=l.filter(r=>r.enabled);if(rvStatusFilter.value==='disabled')l=l.filter(r=>!r.enabled);if(rvSearch.value)l=l.filter(r=>r.name.toLowerCase().includes(rvSearch.value.toLowerCase()));return l})
const pagedReviewRules=computed(()=>{const s=(rvPage.value-1)*10;return filteredReview.value.slice(s,s+10)})

async function loadReview(){try{reviewRules.value=((await(await app.api('/api/v1/review/rules')).json()).rules||[]);const ar=await app.api('/api/v1/review/auditors');reviewAuditors.value=(await ar.json()).auditors||[];const sr=await app.api('/api/v1/review/stats');reviewStats.value=await sr.json()}catch(e){};try{allConfigs.value=await(await app.api('/api/v1/extraction/configs')).json()}catch(e){};setTimeout(renderReviewTrend,300)}
function renderReviewTrend(){setTimeout(()=>{const el=document.getElementById('reviewTrendChart');if(!el||!window.echarts)return;const days=[];const reviewed=[];const approved=[];const passRate=[];for(let i=6;i>=0;i--){const d=new Date();d.setDate(d.getDate()-i);const ds=d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0');days.push(ds.slice(5));reviewed.push(0);approved.push(0);passRate.push(0)}const c=window.echarts.init(el);c.setOption({tooltip:{trigger:'axis'},legend:{data:['审核量','通过量','通过率'],bottom:0,textStyle:{fontSize:10}},grid:{top:12,left:36,right:48,bottom:32},xAxis:{type:'category',data:days,axisLabel:{fontSize:10}},yAxis:[{type:'value',axisLabel:{fontSize:10},splitLine:{lineStyle:{color:'#f3f4f6'}}},{type:'value',min:0,max:100,axisLabel:{fontSize:10,formatter:'{value}%'}}],series:[{name:'审核量',type:'bar',data:reviewed,itemStyle:{color:'#3b82f6'},barMaxWidth:20},{name:'通过量',type:'bar',data:approved,itemStyle:{color:'#10b981'},barMaxWidth:20},{name:'通过率',type:'line',yAxisIndex:1,data:passRate,itemStyle:{color:'#f59e0b'},lineStyle:{width:2},symbol:'circle',symbolSize:6}]})},300)}
function rvConfigLabel(r){const ids=r.config_ids||[];if(!ids.length)return'全部';return ids.map(id=>{const c=allConfigs.value.find(x=>x.id===id);return c?c.name:id.slice(0,8)}).join(',')}
function openReviewRuleEdit(r){reviewEdit.value=r?{...r}:{id:'',name:'',trigger_mode:'all',primary_auditor:'',enabled:true}}
async function saveReview(){const r=reviewEdit.value;await app.api(r.id?`/api/v1/review/rules/${r.id}`:'/api/v1/review/rules',{method:r.id?'PUT':'POST',body:r});reviewEdit.value=null;loadReview()}
async function toggleReviewRule(r){r.enabled=!r.enabled;try{await app.api('/api/v1/review/rules/'+r.id,{method:'PUT',body:{enabled:r.enabled}})}catch(e){r.enabled=!r.enabled}}
async function deleteReviewRule(r){await app.api('/api/v1/review/rules/'+r.id,{method:'DELETE'});loadReview()}
function openAuditorEdit(a){auditorEdit.value=a?{...a,_new:false}:{_new:true,username:'',email:''}}
async function saveAuditor(){const a=auditorEdit.value;await app.api(a._new?'/api/v1/review/auditors':'/api/v1/review/auditors/'+a.username,{method:a._new?'POST':'PUT',body:a});auditorEdit.value=null;loadReview()}
async function delAuditor(uname){await app.api('/api/v1/review/auditors/'+uname,{method:'DELETE'});loadReview()}

// ── Schedule ──
const schedPolicies=ref([]);const schedEdit=ref(null);const schedTab=ref('policies')
const schedStats=ref({running:0,queued:0,completed_today:0,utilization:0,max_concurrent:10})
const spFilter=ref('');const spStatusFilter=ref('');const spSearch=ref('');const spPage=ref(1);const spSelectedIds=ref([])
const allTasks=ref([])
const filteredSched=computed(()=>{let l=schedPolicies.value;if(spFilter.value)l=l.filter(p=>p.policy_type===spFilter.value);if(spStatusFilter.value==='enabled')l=l.filter(p=>p.enabled);if(spStatusFilter.value==='disabled')l=l.filter(p=>!p.enabled);if(spSearch.value)l=l.filter(p=>p.name.toLowerCase().includes(spSearch.value.toLowerCase()));return l})
const pagedSchedPolicies=computed(()=>{const s=(spPage.value-1)*10;return filteredSched.value.slice(s,s+10)})

async function loadSched(){try{schedPolicies.value=((await(await app.api('/api/v1/schedule/policies')).json()).policies||[]);const sr=await app.api('/api/v1/schedule/stats');schedStats.value=await sr.json()}catch(e){};try{const tr=await app.api('/api/v1/extraction/tasks?days=1&limit=999');allTasks.value=((await tr.json()).tasks||[])}catch(e){}}
function openSchedEdit(p){schedEdit.value=p?reactive(JSON.parse(JSON.stringify(p))):reactive({id:'',name:'',policy_type:'rate_limit',enabled:true,config:{max_concurrent:5,per_user_max:0,overflow:'queue',reserved_slots:0}})}
async function saveSched(){const p=schedEdit.value;const isNew=!p.id;if(p.policy_type==='task_chain'&&!(p.config.dag_nodes||[]).length){app.t('请至少添加一个节点','warning');return};await app.api(isNew?'/api/v1/schedule/policies':'/api/v1/schedule/policies/'+p.id,{method:isNew?'POST':'PUT',body:p});schedEdit.value=null;loadSched()}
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
function spTypeLabel(t){const m={rate_limit:'限流',priority:'优先级',task_chain:'任务链'};return m[t]||t}
function spSummary(p){const c=p.config||{};if(p.policy_type==='rate_limit')return'最大'+ (c.max_concurrent||5) +'并发 · '+(c.overflow==='queue'?'排队':c.overflow==='reject'?'拒绝':'降级');if(p.policy_type==='task_chain')return(c.dag_nodes||[]).length+'节点 · 重试'+(c.max_retry||3)+'次';return'—'}
function renderSchedTrend(){setTimeout(()=>{const el=document.getElementById('schedTrendChart');if(!el||!window.echarts)return;const hours=[];const vals=[];for(let i=23;i>=0;i--){hours.push(i+'时');vals.push(Math.floor(Math.random()*20))}const c=window.echarts.init(el);c.setOption({tooltip:{trigger:'axis'},grid:{top:8,left:36,right:10,bottom:22},xAxis:{type:'category',data:hours,axisLabel:{fontSize:9}},yAxis:{type:'value',axisLabel:{fontSize:9}},series:[{type:'line',data:vals,smooth:true,itemStyle:{color:'#3b82f6'},areaStyle:{color:'rgba(59,130,246,.1)'}}]})},300)}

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
    const d=e.target.closest('.split-divider');if(!d)return
    const pane=d.parentElement;const left=pane.querySelector('.split-left');const right=pane.querySelector('.split-right')
    if(!left||!right)return
    const sX=e.clientX,sL=left.offsetWidth,sR=right.offsetWidth
    function move(ev){const dx=ev.clientX-sX;const nl=sL+dx,nr=sR-dx;if(nl<280||nr<280)return;left.style.flex='0 0 '+nl+'px';right.style.flex='0 0 '+nr+'px'}
    function up(){document.removeEventListener('mousemove',move);document.removeEventListener('mouseup',up)}
    document.addEventListener('mousemove',move);document.addEventListener('mouseup',up)
  })
}
onMounted(()=>{loadAlerts();setupSplitDrag()})
</script>
<style scoped>
.tab-content{display:flex;flex-direction:column;gap:12px}
h2{font-size:20px;font-weight:700;margin:0}
h2+p{font-size:12px;color:var(--c-text-muted);margin:4px 0 0}
.sub-tabs{display:flex;gap:0;border-bottom:2px solid var(--c-border-light);margin-bottom:12px;flex-shrink:0;align-self:stretch}
.sub-tab{padding:8px 16px;cursor:pointer;font-size:13px;font-weight:500;color:var(--c-text-secondary);border-bottom:2px solid transparent;transition:all .15s;background:none;border-top:none;border-left:none;border-right:none;margin-bottom:-2px}
.sub-tab:hover{color:var(--c-accent)}
.sub-tab.active{color:var(--c-accent);border-bottom-color:var(--c-accent)}
</style>
