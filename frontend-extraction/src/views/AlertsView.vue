<template>
  <!-- v0.96：本文件是 `frontend-alerts/src/views/SettingsAlerts.vue` 的原样副本（用户明确选定
       「两个前端各持一份」，理由见 `components/AlertHistoryToggle.vue` 的抬头）。
       唯一的结构改动是根节点多挂了共享样式表的 `.main-body` —— 在 frontend-alerts 里这屏的
       父级 `<main class="main">` 自带内边距，而提取的每个视图自己就是 `.main-body`
       （见 `SettingsView.vue:4`），不挂就会贴边。`.tab-content` 是本文件自己的 scoped 规则
       （不在 extraction.css 里），两者属性不冲突。 -->
  <div class="main-body tab-content">
    <!-- 页头：**始终只有两个孩子**（左标题 / 右操作组）。若把 .seg-control 与「新建规则」摊成三个
         兄弟，`justify-content:space-between` 会把 tab 条挤到中间，而「新建规则」只在规则屏出现
         → 切屏时 tab 条在「中间」与「右边」之间横跳。flex-wrap 是补窄屏的：原来是 nowrap，
         多了 tab 条之后会横向裁掉。 -->
    <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:14px;flex-shrink:0;">
      <div><h2>告警通知</h2><p>管理任务执行异常、完成、资源阈值等场景的通知策略</p></div>
      <div style="display:flex;align-items:center;gap:8px;">
        <!-- 两屏切换复用共享样式表里已有的 .seg-control（extraction.css:1022）—— 零新增共享 CSS。
             role/aria 是补的：.seg-btn 只是个 <button>，`.active` 类对读屏毫无意义，加端点别漏。 -->
        <div class="seg-control" role="tablist">
          <button v-for="t in TABS" :key="t" class="seg-btn" :class="{active:TAB===t}"
                  role="tab" :aria-selected="TAB===t" @click="openTab(t)">{{TAB_LABELS[t]}}</button>
        </div>
        <button v-if="TAB==='rules'" class="tool-btn tool-btn-primary" @click="openAlertRuleEdit(null)"><span v-html="app.icons.edit" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>新建规则</button>
      </div>
    </div>
    <!-- ── 准入闸门（v0.96 随本视图一起抄进来）───────────────────────────────
         `frontend-alerts` 那份的门在**外壳** `App.vue` 里，本视图被抄过来时没跟着来 ——
         少了它，无权限用户看到的是「视图拉数据 → 后端 403 → 静默 catch → 一片空白」。
         故这里**必须自带**（爬虫 `frontend-crawl/src/views/AlertsView.vue` 是同一份）。
         判定中 / 无权时**不挂载任何子屏**，因此不会有任何 /api/v1/alerts/* 请求发出。 -->
    <div v-if="gate === null" class="empty-fill">正在检查访问权限…</div>
    <div v-else-if="!gate.ok" class="empty-fill">
      <span v-html="app.icons.lock" style="width:34px;height:34px;display:inline-flex;opacity:.3;margin-bottom:12px;"></span>
      <div style="font-size:14px;font-weight:600;color:var(--c-text);margin-bottom:6px;">无权访问告警配置</div>
      <div style="font-size:12px;">需要分析师及以上权限，请联系管理员开通</div>
    </div>
    <!-- ── 规则屏：本模块侧栏「告警通知」落到这；`/extraction#/alerts` 深链也落这
           （子屏状态在 `../router.js` 的 `ALERT_TAB`，默认 `rules`）──
         两屏一起被包进 `<template v-else>`：这样闸门那两支与 pane 各自成链，
         规则屏仍写 `v-if`（第一个 pane），历史屏 `v-else` —— 与闸门之前逐字一致。 -->
    <template v-else>
    <div class="tab-pane" v-if="TAB==='rules'">
    <!-- 告警规则 -->
    <div class="card fill" style="overflow:hidden;">
      <div style="font-weight:600;font-size:13px;padding:12px 20px;border-bottom:1px solid var(--c-border-light);display:flex;align-items:center;gap:8px;flex-wrap:wrap;">告警规则
        <!-- v0.94：个人渠道搬去 `/user` 之后的**指路**。必须留 —— 下面的渠道勾选框选的是**租户级**
             渠道（全租户都发），而「我自己额外收一份」这个动作已经不在这一屏了，没有这行用户找不到。
             文案刻意说清「谁能收到」而不是「去哪配渠道」：两者是**两层**，不是同一件事的两个入口。 -->
        <span style="font-size:11px;font-weight:400;color:var(--c-text-muted);">想让某个订阅者额外收到一份？个人渠道在 <a href="/user?tab=channels" style="color:var(--c-accent);">用户中心 → 通知渠道</a></span>
        <span style="flex:1;"></span>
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
        <tr v-for="r in filteredAlertRules" :key="r.id" class="hover-row" @click="focusRuleHistory(r)" :style="{opacity:r.enabled?'1':'.55',background:selectedRuleName===r.name?'var(--c-accent-light)':''}">
          <td><input type="checkbox" :value="r.id" v-model="selectedAlertIds" @click.stop></td>
          <td style="font-weight:500;font-size:12px;max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="r.name">{{r.name}}</td>
          <td style="text-align:center;"><span v-for="t in alertTriggerTypes(r)" :key="t" style="font-size:10px;padding:2px 8px;border-radius:10px;margin:1px 2px;display:inline-block;" :style="{background:t==='metric'?'#fef3c7':t==='quality'?'#fce7f3':t==='resource'?'#f3e8ff':'#eff6ff',color:t==='metric'?'#d97706':t==='quality'?'#db2777':t==='resource'?'#7c3aed':'#2563eb'}">{{typeMap[t]||t}}</span></td>
          <td style="font-size:11px;color:var(--c-text-muted);text-align:center;max-width:140px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="alertTriggerDetail(r)">{{alertTriggerDetail(r)}}</td>
          <td style="font-size:11px;color:var(--c-text-muted);text-align:center;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="alertChanLabels(r.channels)">{{alertChanLabels(r.channels)}}</td>
          <td style="font-size:10px;color:var(--c-text-muted);text-align:center;white-space:nowrap;">{{(r.created_at||'').slice(0,16)}}</td>
          <td style="text-align:center;"><span @click.stop="toggleAlertEnabled(r)" style="display:inline-block;width:32px;height:18px;border-radius:9px;cursor:pointer;transition:background .2s;position:relative;vertical-align:middle;" :style="{background:r.enabled?'#10b981':'#d1d5db'}"><span style="position:absolute;top:2px;width:14px;height:14px;border-radius:50%;background:#fff;transition:left .2s;box-shadow:0 1px 3px rgba(0,0,0,.15);" :style="{left:r.enabled?'16px':'2px'}"></span></span></td>
          <td style="text-align:center;" @click.stop><div class="btn-group" style="gap:2px;justify-content:center;"><button class="btn btn-xs btn-icon" :style="isAlertSubbed(r)?{color:'var(--c-accent)',borderColor:'var(--c-accent)'}:{}" @click="toggleAlertSub(r)" :title="isAlertSubbed(r)?'已订阅：本条规则告警会额外通知你本人（点击取消）':'订阅：本条规则告警额外通知你本人'" v-html="app.icons.star"></button><button class="btn btn-xs btn-icon hover-blue" @click="copyAlertRule(r)" title="复制" v-html="app.icons.copy"></button><button class="btn btn-xs btn-icon hover-blue" @click="openAlertRuleEdit(r)" title="编辑" v-html="app.icons.edit"></button><button class="btn btn-xs btn-icon" :style="alertDelConfirm===r.id?{background:'#ff8a8a',color:'#fff',borderColor:'#ff8a8a'}:{}" :class="alertDelConfirm===r.id?'':'hover-red'" @click="confirmDeleteAlert(r)" title="删除" v-html="app.icons.trash"></button></div></td></tr>
      </tbody></table></div>
      <!-- 空状态**分两种，别合成一个**：
           · 真的一条规则都没有 → 八爪鱼。它那 14 句台词全在讲「0 条规则」，放这儿原意才对得上；
             它自己就是可点的（点开新建向导），所以不再另给「新建规则」按钮。
           · 有规则、只是被筛掉了 → 下面的「无匹配」。让八爪鱼在这儿说「我数了 8 遍，确实是 0 条
             规则」是在说谎。
           八爪鱼靠自身 flex:1;height:100% 撑满卡片，故**不能**再套一层 .empty-fill（那会双重 40px
           内边距，且它自带 #fafbfc 底色，套进去会变成卡片里的一块方块）。 -->
      <alert-history-toggle v-if="filteredAlertRules.length===0&&alertRules.length===0" @toggle="openAlertRuleEdit(null)"></alert-history-toggle>
      <div v-else-if="filteredAlertRules.length===0" class="empty-fill"><span v-html="app.icons.search" style="width:36px;height:36px;display:inline-flex;opacity:.3;margin-bottom:12px;"></span><div style="font-size:13px;font-weight:600;margin-bottom:4px;">没有匹配的告警规则</div><div style="font-size:11px;margin-bottom:16px;">换个筛选条件试试</div><a href="javascript:void(0)" @click="clearRuleFilters">重置筛选</a></div>
    </div>
    </div>
    <!-- ── 历史屏：任务中心那条「查看告警历史」（失败/部分完成时出现）落到这 ── -->
    <div class="tab-pane" v-else>
    <div style="font-weight:600;font-size:13px;padding:12px 20px;border:1px solid var(--c-border);border-bottom:none;border-radius:10px 10px 0 0;display:flex;align-items:center;gap:8px;flex-wrap:wrap;background:#fff;flex-shrink:0;">告警历史<span style="flex:1;"></span>
      <!-- 从「规则」屏点行跳过来时带的筛选条。必须**落屏后可见** —— 否则用户看到的就是少了几行的
           历史、且无从知道为什么少。这是那个隐形筛选唯一的正常出口（下方「重置筛选」也会清它，
           直接点「历史」tab 进来时也会清 —— 见 openTab）。 -->
      <span v-if="selectedRuleName" style="display:inline-flex;align-items:center;gap:4px;font-size:10px;padding:2px 8px;border-radius:10px;background:var(--c-accent-light);color:var(--c-accent);white-space:nowrap;max-width:200px;" :title="'仅显示规则「'+selectedRuleName+'」的告警'"><span style="overflow:hidden;text-overflow:ellipsis;">规则：{{selectedRuleName}}</span><span @click="selectedRuleName=''" style="cursor:pointer;font-weight:700;flex-shrink:0;" title="清除筛选">✕</span></span>
      <select v-model="histTimeFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:80px;"><option value="30d">近30天</option><option value="7d">近7天</option><option value="today">今日</option><option value="yesterday">昨日</option><option value="">全部时间</option></select>
      <select v-model="histStatusFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:80px;"><option value="">全部状态</option><option value="success">成功</option><option value="failed">失败</option><option value="skipped">跳过</option></select>
      <select v-model="histChannelFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:90px;"><option value="">全部渠道</option><option v-for="ch in alertChannels" :key="ch.type" :value="ch.type">{{ch.name}}</option></select>
      <!-- 搜索框：filteredAlertHistory 一直在读 histSearch、下面「重置筛选」也一直在重置它，
           但页面上从来没有绑定它的输入框 —— 即它恒为空串，那段重置是空转。历史屏现在整屏归它。 -->
      <input v-model="histSearch" placeholder="搜索..." style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:120px;">
      <button class="btn btn-xs" @click="exportAlertHistory" style="height:24px;font-size:10px;border-color:var(--c-accent);color:var(--c-accent);"><span v-html="app.icons.export" style="display:inline-flex;margin-right:2px;color:var(--c-accent);"></span>导出</button>
    </div>
    <div class="card fill" style="border-radius:0 0 10px 10px;border-top:none;margin-bottom:0;">
      <div class="col-scroll" style="background:#fafbfc;" v-if="filteredAlertHistory.length>0">
        <div v-for="h in filteredAlertHistory" :key="h.id" class="timeline-entry" :class="{failed:h.status==='failed'}">
          <span class="tl-time">{{(h.triggered_at||h.created_at||'').slice(5,16)}}</span>
          <span class="tl-chan">{{h.channel||'—'}}</span>
          <span class="tl-status"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;" :style="{background:h.status==='success'?'#10b981':h.status==='failed'?'#ef4444':h.status==='skipped'?'#f59e0b':'#d1d5db'}"></span></span>
          <span class="tl-name" :title="h.rule_name">{{h.rule_name||'—'}}</span>
          <span class="tl-msg" :title="h.message">{{h.message||'—'}}</span>
          <span class="tl-actions"><button class="btn btn-xs btn-icon hover-blue" @click="openAlertDetail(h)" title="详情" v-html="app.icons.edit"></button><button v-if="h.status==='failed'" class="btn btn-xs btn-icon hover-green" @click="resendAlert(h)" title="重发" v-html="app.icons.restart"></button></span>
        </div>
      </div>
      <div v-if="filteredAlertHistory.length===0&&(selectedRuleName||histStatusFilter||histChannelFilter||histSearch||histTimeFilter!=='30d')" style="flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:30px;color:var(--c-text-muted);"><span v-html="app.icons.search" style="width:28px;height:28px;display:inline-flex;opacity:.3;margin-bottom:8px;"></span><div style="font-size:12px;">暂无匹配条件的告警历史</div><div style="font-size:10px;margin-top:4px;"><a href="javascript:void(0)" @click="clearHistFilters">重置筛选</a></div></div>
      <div v-else-if="filteredAlertHistory.length===0" style="flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:30px;color:var(--c-text-muted);"><span v-html="app.icons.history" style="width:28px;height:28px;display:inline-flex;opacity:.3;margin-bottom:8px;"></span><div style="font-size:12px;">暂无告警推送历史记录</div></div>
    </div>
    </div>
    </template>
    <!-- 两个弹窗留在 `<template v-else>` **外面**（与抄来之前逐字一致的位置）：它们是两屏共用的，
         挂进去会让「闸门判定中/无权」时也被迫走一遍 pane 的分支。 -->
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
          <div class="form-group"><label class="form-label">告警范围</label><select class="form-select" v-model="alertRuleEdit.audience"><option value="user">订阅者 + 发起人（推荐）</option><option value="tenant">仅租户级渠道</option></select><div style="font-size:10px;color:var(--c-text-muted);margin-top:4px;">{{alertRuleEdit.audience==='tenant'?'只发到租户级渠道（如巡检类系统通知），个人订阅一律不生效。':'租户级渠道照发，订阅了本条规则的人另外收到一份个人通知。'}}</div></div>
          <div class="form-row"><div class="form-group"><label class="form-label">抑制间隔 (分钟)</label><input class="form-input" type="number" v-model.number="alertRuleEdit.suppress_interval" min="1"></div><div class="form-group"><label class="form-label">最多通知次数</label><input class="form-input" type="number" v-model.number="alertRuleEdit.max_notifications" min="1" max="100"></div></div>
          <div class="form-group"><label class="form-label">启用状态</label><select class="form-select" v-model="alertRuleEdit.enabled"><option :value="true">● 启用</option><option :value="false">○ 停用</option></select></div>
        </div>
      </div>
      <div class="modal-footer" style="display:flex;align-items:center;justify-content:space-between;padding:14px 24px;"><button class="btn btn-sm" v-if="alertWizStep>0" @click="alertWizStep--">← 上一步</button><div style="flex:1;"></div><button class="btn btn-sm" @click="alertRuleEdit=null">取消</button><button class="tool-btn tool-btn-primary" v-if="alertWizStep<2" @click="if(alertWizStep===1&&!(alertRuleEdit.channels||[]).length){alertWizChanWarn=true}else{alertWizChanWarn=false;alertWizStep++;alertWizMaxStep=Math.max(alertWizMaxStep,alertWizStep)}" :disabled="alertWizStep===0&&(!alertRuleEdit.condition_groups||!alertRuleEdit.condition_groups.length||!alertRuleEdit.condition_groups[0].length||!alertCondsValid)">下一步 →</button><button class="tool-btn tool-btn-primary" v-if="alertWizStep===2" @click="(alertRuleEdit.name||'').trim()?saveAlertRule():alertWizNameWarn=true">{{alertRuleEdit.id?'保存修改':'创建规则'}}</button></div>
    </div></div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
/* 子屏状态挂模块层（`App.vue` 用 v-if 挂载本视图，去别的 tab 再回来会卸载重建，
   放本文件里的 ref 会被重置回规则屏）—— 故它住在 `../router.js`。 */
import { ALERT_TAB as TAB, setAlertTab } from '../router.js'
import AlertHistoryToggle from '../components/AlertHistoryToggle.vue'

const app = useAppStore()

/* ── 准入闸门（v0.96 随本视图一起抄进来）────────────────────────────────────
   来源是 `frontend-alerts/src/App.vue` 的 `checkAccess`（那份外壳已随 /alerts 收缩而删掉那份门）。
   后端 `/alerts` 读侧全是 analyst+（`routes_alerts.py` 二十个端点都过 `_require_role`），
   而本屏的读路径失败几乎全是**静默 catch** —— 后端一返 403，用户看到的是**空白**。
   阈值**不写死 60**：`/auth/me` 下发的 `permissions` 就是后端那张能力表
   （`utils/permissions.PERMISSIONS`），这里只做大小比较，判据仍以服务端为准；
   `permissions` 缺失（匿名 / get_user_info 异常分支）→ `Infinity` → 一律当**拒绝**。
   刻意用**裸 fetch**：`app.api` 遇 401 会 localStorage.clear() 并整页跳 /login，
   一个只读的准入判定不该带那种副作用。 */
const gate = ref(null)
async function checkAccess() {
  let level = -1, perms = {}
  try {
    const r = await fetch('/api/v1/auth/me', { credentials: 'include' })
    if (r.ok) { const me = await r.json(); level = Number(me.level) || 0; perms = me.permissions || {} }
  } catch (e) { /* 网络失败 → level 保持 -1，按拒绝处理 */ }
  gate.value = { ok: level >= (perms.alert ?? Infinity) }
}
/* 🔴 首个 `loadAlerts()` 必须**等闸门放行之后**再发 —— 在 frontend-alerts 里这一步是外壳的
   `onMounted → loadCurrent()` 干的，抄视图时不会跟着来；漏了它的症状很隐蔽：表是空的、
   八爪鱼空状态出来说「0 条规则」，而同一条规则在库里好好躺着。（拉数据在无权时要能省则省。） */
onMounted(async () => { await checkAccess(); if (gate.value?.ok) loadAlerts() })

/* 页内两屏：规则 / 历史。TAB 是**模块级**的（`router.js`）—— `App.vue` 用 v-if 挂载视图，
   去 `#/cost` 再回来会卸载重建，放这里的 ref 会被重置回入口给的默认屏，放模块层的不会。 */
const TABS = ['rules', 'history']
const TAB_LABELS = { rules: '规则', history: '历史' }
/* v0.94：**个人渠道屏已整屏搬去 `/user`「通知渠道」**（与 v0.93 把租户级搬进门户「系统配置」对偶：
   租户级 = 管理员的基础设施 → 系统配置；个人 = 每个人的偏好 → 用户中心）。此处不再有任何渠道编辑
   表单，个人渠道那条链路（`alertMyChannels` / `openAlertChannelConfig` / `saveAlertChannel` /
   `testAlertChannel`）整条删掉 —— 两处配同一批数据是本仓反复踩过的坑，**只能是搬不能是抄**。
   ⚠️ `alertChannels`（**租户级**列表）**仍然要拉** —— 规则屏的渠道筛选下拉与规则编辑器的渠道勾选框
   都读它。别顺手把 `GET /channels` 删掉（它跟个人渠道是两回事）。 */
const alertChannels = ref([]); const alertRules = ref([]); const alertHistory = ref([])
const alertRuleEdit = ref(null); const alertWizStep = ref(0); const alertWizMaxStep = ref(0)
const alertWizChanWarn = ref(false); const alertWizNameWarn = ref(false)
const histSearch = ref(''); const ruleSearch = ref('')
const ruleTypeFilter = ref('')
const selectedAlertIds = ref([]); const alertStatusFilter = ref(''); const alertChannelFilter = ref('')
const alertDelConfirm = ref(null); const selectedRuleName = ref('')
const histStatusFilter = ref(''); const histChannelFilter = ref(''); const histTimeFilter = ref('30d')
const alertDetail = ref(null)
// 我订阅了哪些告警目标，元素形如 'rule|<id>'。订阅是纯个人行为（后端按登录用户钉死作用域），
// 故与 alertRules 平行存放、不自建缓存 —— 每次 loadAlerts 重取，免得两份状态打架。
const myAlertSubs = ref([])
const typeMap = { task_status: '任务状态', metric: '执行指标', quality: '结果质量', resource: '资源用量' }
function subKey(tt, tid) { return tt + '|' + tid }
function isAlertSubbed(r) { return !!r && myAlertSubs.value.indexOf(subKey('rule', r.id)) >= 0 }

/* ── 三屏切换 ─────────────────────────────────────────────────────────────
   直接点「历史」tab = 看全量，故先清掉上一次从规则行带过来的规则筛选 —— 不清的话它会静默地
   一直生效，用户切来切去看到的是残缺历史且无从知道为什么。只有 focusRuleHistory 才把筛选带过去。 */
/* 走模块层的 `setAlertTab`（带白名单）而不是直接写 `TAB.value` —— 本 SPA 的 `router.js`
   那份 `TABS` 才是合法值的单一事实源；这里的 `TABS` 只管界面排列，别把两者搞混。 */
function openTab(t) { if (t === 'history') selectedRuleName.value = ''; setAlertTab(t) }
/* v0.92：规则行点击从「就地筛选右边的历史面板」（v0.13.10）改成「跳到历史屏并带上这条规则的筛选」。
   再点同一行 = 取消筛选（原语义保留），但仍然跳过去 —— 落在一个不带筛选的历史上，比停在原地好解释。
   行高亮（:49 的 background）保留：回到规则屏时能看出上次看的是哪条。 */
function focusRuleHistory(r) { selectedRuleName.value = selectedRuleName.value === r.name ? '' : r.name; TAB.value = 'history' }
function clearRuleFilters() { ruleSearch.value = ''; ruleTypeFilter.value = ''; alertStatusFilter.value = ''; alertChannelFilter.value = '' }
// 注意**含 selectedRuleName** —— 它是从规则屏带过来的隐形筛选，重置筛选却不重置它 = 用户点了「重置」
// 却仍看不到全部历史。两处空状态（规则屏 / 历史屏）共用它。
function clearHistFilters() { selectedRuleName.value = ''; histStatusFilter.value = ''; histChannelFilter.value = ''; histSearch.value = ''; histTimeFilter.value = '30d' }

const filteredAlertRules = computed(() => {
  let rs = alertRules.value
  if (ruleSearch.value) rs = rs.filter(r => r.name.toLowerCase().includes(ruleSearch.value.toLowerCase()))
  if (ruleTypeFilter.value) rs = rs.filter(r => r.trigger_type === ruleTypeFilter.value)
  if (alertStatusFilter.value === 'enabled') rs = rs.filter(r => r.enabled)
  if (alertStatusFilter.value === 'disabled') rs = rs.filter(r => !r.enabled)
  if (alertChannelFilter.value) rs = rs.filter(r => (r.channels || []).indexOf(alertChannelFilter.value) >= 0)
  return rs
})
const filteredAlertHistory = computed(() => {
  let hs = alertHistory.value
  if (selectedRuleName.value) hs = hs.filter(h => h.rule_name === selectedRuleName.value)
  if (histStatusFilter.value) hs = hs.filter(h => (h.status || '').toLowerCase() === histStatusFilter.value.toLowerCase())
  if (histChannelFilter.value) hs = hs.filter(h => (h.channel || '').indexOf(histChannelFilter.value) >= 0)
  if (histSearch.value) hs = hs.filter(h => (h.message || '').includes(histSearch.value) || (h.rule_name || '').includes(histSearch.value))
  if (histTimeFilter.value === 'today') { const t = new Date(); t.setHours(0, 0, 0, 0); hs = hs.filter(h => new Date(h.triggered_at || h.created_at) >= t) }
  else if (histTimeFilter.value === 'yesterday') { const d1 = new Date(); d1.setDate(d1.getDate() - 1); d1.setHours(0, 0, 0, 0); const d2 = new Date(); d2.setHours(0, 0, 0, 0); hs = hs.filter(h => { const d = new Date(h.triggered_at || h.created_at); return d >= d1 && d < d2 }) }
  else if (histTimeFilter.value === '7d') { const d7 = new Date(); d7.setDate(d7.getDate() - 7); hs = hs.filter(h => new Date(h.triggered_at || h.created_at) >= d7) }
  return hs
})
const totalAlertConds = computed(() => { if (!alertRuleEdit.value || !alertRuleEdit.value.condition_groups) return 0; let n = 0; alertRuleEdit.value.condition_groups.forEach(g => { n += g.length }); return n })
const alertLogicPreview = computed(() => { const gs = alertRuleEdit.value && alertRuleEdit.value.condition_groups; if (!gs || !gs.length) return '(请添加条件)'; const parts = []; gs.forEach(grp => { if (!grp.length) return; const inner = grp.map(c => condText(c)).filter(Boolean).join(' AND '); if (grp.length > 1) parts.push('(' + inner + ')'); else parts.push(inner) }); return parts.join(' OR ') || '(请添加条件)' })
const alertCondsValid = computed(() => { const gs = alertRuleEdit.value && alertRuleEdit.value.condition_groups; if (!gs || !gs.length) return false; let valid = true; gs.forEach(grp => { grp.forEach(c => { if (c.threshold < 0) valid = false; if ((c.type === 'task_status' || c.type === 'quality') && c.threshold > 100) valid = false }) }); return valid })

function condText(c) { const m = { task_status: '任务状态', metric: '执行指标', quality: '结果质量', resource: '资源用量' }; const sm = { failed: '失败', completed: '完成', partial: '部分完成' }; const mn = { response_time: '响应时间', duration: '执行时长', total_count: '处理条目数' }; const t = m[c.type] || c.type; if (c.type === 'task_status') return (sm[c.status] || c.status) + ' ' + c.operator + ' ' + c.threshold + '%'; if (c.type === 'metric') return (mn[c.metric] || c.metric) + ' ' + c.operator + ' ' + c.threshold + (c.unit || 's'); if (c.type === 'quality') return '置信度 ' + c.operator + ' ' + c.threshold + '%'; if (c.type === 'resource') return 'Token ' + c.operator + ' ' + c.threshold; return t }
function resetAlertCondition(cond) { cond.status = 'failed'; cond.operator = '>'; cond.threshold = 0; cond.metric = 'response_time'; cond.unit = 's' }
function alertTriggerTypes(r) { const conds = _alertAllConds(r); if (!conds.length) return [r.trigger_type || 'task_status']; const types = []; conds.forEach(c => { const t = c.type || 'task_status'; if (types.indexOf(t) < 0) types.push(t) }); return types }
function _alertAllConds(r) { const gs = r.condition_groups || []; if (gs.length) return gs.flat(); return r.conditions || [] }
function alertTriggerDetail(r) { const conds = _alertAllConds(r); if (!conds.length) return '—'; return conds.map(c => condText(c)).join(' ；') }
function alertChanLabels(chs) { const m = { wecom: '企微', feishu: '飞书', email: '邮件', webhook: 'Webhook', sms: '短信' }; return (chs || []).map(c => m[c] || c).join('+') || '—' }
// v0.94：`alertChanColor` / `alertChanIcon` 随渠道屏一起删了（唯一消费者是那张卡墙）。

function addAlertGroup() { const gs = alertRuleEdit.value && alertRuleEdit.value.condition_groups; if (!gs) return; gs.push([{ type: 'task_status', status: 'failed', operator: '>', threshold: 0 }]) }
function removeAlertGroup(gi) { const gs = alertRuleEdit.value && alertRuleEdit.value.condition_groups; if (!gs || gs.length <= 1) return; gs.splice(gi, 1) }
function copyAlertGroup(gi) { const gs = alertRuleEdit.value && alertRuleEdit.value.condition_groups; if (!gs || totalAlertConds.value + gs[gi].length > 8) return; const clone = JSON.parse(JSON.stringify(gs[gi])); gs.splice(gi + 1, 0, clone) }
function toggleAllAlertRules() { if (selectedAlertIds.value.length === filteredAlertRules.value.length) selectedAlertIds.value = []; else selectedAlertIds.value = filteredAlertRules.value.map(r => r.id) }
function batchToggleAlerts(enable) { const ids = selectedAlertIds.value; if (!ids.length) return; ids.forEach(id => { const r = alertRules.value.find(x => x.id === id); if (r && r.enabled !== enable) { r.enabled = enable; saveAlertRule(r) } }); selectedAlertIds.value = []; app.t((enable ? '已启用' : '已停用') + ids.length + '条规则', 'success') }
function batchDeleteAlerts() { const ids = selectedAlertIds.value; if (!ids.length) return; if (alertDelConfirm.value === 'batch') { ids.forEach(id => { deleteAlertRule(alertRules.value.find(x => x.id === id)) }); selectedAlertIds.value = []; alertDelConfirm.value = null } else { alertDelConfirm.value = 'batch' } }
function confirmDeleteAlert(r) { if (alertDelConfirm.value === r.id) { deleteAlertRule(r); alertDelConfirm.value = null } else { alertDelConfirm.value = r.id; app.t('再次点击删除确认', 'warning') } }
function copyAlertRule(r) { const d = JSON.parse(JSON.stringify(r)); d.id = ''; d.name = (r.name || '规则') + '-副本'; openAlertRuleEdit(d); app.t('已复制规则配置', 'success') }
function openAlertDetail(h) { alertDetail.value = h }
async function resendAlert(h) { if (!h) return; try { const r = await app.api('/api/v1/alerts/history/' + h.id + '/resend', { method: 'POST' }); if (r.ok) app.t('已重新推送', 'success'); else app.t('推送失败', 'error') } catch (e) { app.t('推送失败', 'error') } }
function exportAlertHistory() { const lines = ['触发时间,规则,渠道,状态,内容']; alertHistory.value.forEach(h => { const msg = (h.message || '').replace(/"/g, '""'); lines.push([(h.triggered_at || h.created_at || '').slice(0, 16), h.rule_name || '', h.channel || '', h.status || '', h.message || ''].map(v => '"' + v + '"').join(',')) }); const blob = new Blob(['﻿' + lines.join('\n')], { type: 'text/csv;charset=utf-8' }); const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'alert_history_' + new Date().toISOString().slice(0, 10) + '.csv'; a.click() }

async function loadAlerts() {
  try {
    alertRules.value = ((await (await app.api('/api/v1/alerts/rules')).json()).rules || [])
    const cr = await app.api('/api/v1/alerts/channels'); const cj = await cr.json()
    alertChannels.value = (cj.channels || []).filter(c => c && c.type)
    const hr = await app.api('/api/v1/alerts/history?days=30&limit=50')
    alertHistory.value = ((await hr.json()).history || [])
    // 我的订阅 —— 单独兜底：拿不到不该把规则/历史一起拖垮（同 my-channels 的处理）
    try {
      const sr = await app.api('/api/v1/alerts/subscriptions/mine'); const sj = await sr.json()
      myAlertSubs.value = (sj.subscriptions || []).map(s => subKey(s.target_type, s.target_id))
    } catch (e) { myAlertSubs.value = [] }
  } catch (e) { /* 静默忽略：原行为，失败时保持原状、不打断渲染 */ }
}
// 订阅/取消订阅本条规则。后端把 user_id 钉死成当前登录用户，这里只决定发哪个动词。
async function toggleAlertSub(r) {
  if (!r || !r.id) return
  const k = subKey('rule', r.id); const has = myAlertSubs.value.indexOf(k) >= 0
  try {
    if (has) {
      await app.api('/api/v1/alerts/subscriptions?target_type=rule&target_id=' + encodeURIComponent(r.id), { method: 'DELETE' })
      myAlertSubs.value = myAlertSubs.value.filter(x => x !== k)
      app.t('已取消订阅', 'success')
    } else {
      await app.api('/api/v1/alerts/subscriptions', { method: 'POST', body: { target_type: 'rule', target_id: r.id } })
      myAlertSubs.value = myAlertSubs.value.concat([k])
      app.t('已订阅，本条规则告警将额外通知你本人', 'success')
    }
  } catch (e) { app.t(e.message || '操作失败', 'error') }
}
function openAlertRuleEdit(rule) {
  alertWizStep.value = 0; alertWizMaxStep.value = 0; alertWizChanWarn.value = false; alertWizNameWarn.value = false
  if (!rule) {
    alertRuleEdit.value = reactive({ id: '', name: '', enabled: true, condition_groups: [[{ type: 'task_status', status: 'failed', operator: '>', threshold: 0 }]], channels: [], audience: 'user', notification_template: '📢 任务告警\n\n任务名称：{{taskName}}\n执行状态：{{status}}\n触发时间：{{time}}\n\n执行结果：成功 {{successCount}} / 失败 {{failedCount}} / 总计 {{totalCount}}\n完成进度：{{progressPct}}\n总耗时：{{duration}}（平均 {{avgDuration}}/条）\n\n详情链接：{{detailUrl}}', scope_type: 'all', scope_config: {}, suppress_interval: 30, max_notifications: 1 })
  } else {
    const d = JSON.parse(JSON.stringify(rule))
    if (!d.condition_groups || d.condition_groups.length === 0) {
      const conds = d.conditions || []
      if (!conds.length) { const c = {}; if (d.trigger_type === 'task_status') { c.type = 'task_status'; c.status = 'failed'; c.operator = '>'; c.threshold = 0 } else { c.type = 'task_status'; c.status = 'failed'; c.operator = '>'; c.threshold = 0 }; conds.push(c) }
      d.condition_groups = [conds]
    }
    alertRuleEdit.value = reactive(d)
  }
}
async function saveAlertRule(rule) {
  const r = rule || alertRuleEdit.value; if (!(r.name || '').trim()) return
  const isNew = !r.id; const body = JSON.parse(JSON.stringify(r))
  const gs = body.condition_groups || []; const flat = []
  gs.forEach((grp, i) => { grp.forEach((c, j) => { const o = {}; Object.keys(c).forEach(k => o[k] = c[k]); if (i > 0 || j > 0) o.logic = j === 0 ? 'or' : 'and'; flat.push(o) }) })
  body.conditions = flat
  if (flat.length > 0) {
    const c = flat[0]; body.trigger_type = c.type || 'task_status'; body.trigger_config = {}
    if (c.type === 'task_status') { body.trigger_config.status = [c.status || 'failed']; body.trigger_config.operator = c.operator || '>'; body.trigger_config.threshold = c.threshold || 0 }
    else if (c.type === 'metric') { body.trigger_config.metric = c.metric || 'response_time'; body.trigger_config.operator = c.operator || '>'; body.trigger_config.threshold = c.threshold || 10; body.trigger_config.unit = c.unit || 's' }
    else if (c.type === 'quality') { body.trigger_config.operator = c.operator || '<'; body.trigger_config.threshold = c.threshold || 80 }
    else if (c.type === 'resource') { body.trigger_config.operator = '>'; body.trigger_config.threshold = c.threshold || 1000000 }
  }
  const url = isNew ? '/api/v1/alerts/rules' : '/api/v1/alerts/rules/' + r.id
  try { await app.api(url, { method: isNew ? 'POST' : 'PUT', body: body }); alertRuleEdit.value = null; loadAlerts() } catch (e) { /* 静默忽略：原行为，失败时保持原状、不打断渲染 */ }
}
async function toggleAlertEnabled(r) { r.enabled = !r.enabled; try { await app.api('/api/v1/alerts/rules/' + r.id, { method: 'PUT', body: { enabled: r.enabled } }) } catch (e) { r.enabled = !r.enabled } }
async function deleteAlertRule(r) { try { await app.api('/api/v1/alerts/rules/' + r.id, { method: 'DELETE' }); loadAlerts() } catch (e) { /* 静默忽略：原行为，失败时保持原状、不打断渲染 */ } }

defineExpose({ loadAlerts, alertChannels, alertRules })
</script>

<style scoped>
.tab-content{display:flex;flex-direction:column;flex:1;min-height:0;gap:12px}
/* 屏内容容器（v0.92 三屏）。
   🔴 **刻意单独一条、刻意不带 gap**，绝不能并进上面 .tab-content 的选择器：
   历史屏的工具栏（border-bottom:none + 上圆角）与历史卡片（border-top:none + 下圆角）是拼成
   一整块的，它们今天能严丝合缝只因为原来的 .split-right 是没有 gap 的 flex 列（extraction.css:1052）。
   并进去会裂出 12px 白缝；若顺手把 gap 从合并后的规则里删掉，页头间距又会从 26px 缩成 14px。
   `.card.fill` 的 flex:1 在这里照常生效（嵌套 flex 各自算余量）—— 规则屏与历史屏都能撑满。 */
.tab-pane{display:flex;flex-direction:column;flex:1;min-height:0}
/* .seg-control 是 overflow:hidden（extraction.css:1023），会把默认焦点环整个裁掉 */
.seg-btn:focus-visible{outline:2px solid var(--c-accent);outline-offset:-2px}
h2{font-size:20px;font-weight:700;margin:0}
h2+p{font-size:12px;color:var(--c-text-muted);margin:4px 0 0}
</style>
