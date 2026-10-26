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
        <!-- 「新建规则」在**两个规则屏**都在（个人 / 通用）—— 按钮文案不区分，因为向导自己
             知道自己属于哪一档（`wizScope`）。「从模板新建」只出现在个人屏：模板预填出来的一定是
             一条**你自己的**规则（模板没有 owner，也不参与求值，见后端 `alert_rule_templates`）。 -->
        <button v-if="TAB==='rules'||TAB==='mine'" class="tool-btn tool-btn-primary" @click="openAlertRuleEdit(null)"><span v-html="app.icons.edit" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>新建规则</button>
        <button v-if="TAB==='mine'" class="tool-btn" @click="openTab('templates')"><span v-html="app.icons.copy" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>从模板新建</button>
        <button v-if="TAB==='templates'&&canAdmin" class="tool-btn tool-btn-primary" @click="openTemplateEdit(null)"><span v-html="app.icons.edit" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>新建模板</button>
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
      <div style="font-size:12px;">需要编辑者及以上权限，请联系管理员开通</div>
    </div>
    <!-- ── 规则屏：本模块侧栏「告警通知」落到这；`/extraction#/alerts` 深链也落这
           （子屏状态在 `../router.js` 的 `ALERT_TAB`，默认 `rules`）──
         两屏一起被包进 `<template v-else>`：这样闸门那两支与 pane 各自成链，
         规则屏仍写 `v-if`（第一个 pane），历史屏 `v-else` —— 与闸门之前逐字一致。 -->
    <template v-else>
    <!-- ── 规则屏（v0.99 起**两档共用同一张表 + 同一个向导**）───────────────────────
         `mine` = 我的个人规则（editor+，走 `/my-rules`）；`rules` = 通用规则（analyst+，走 `/rules`）。
         两档的结构、筛选、批量操作逐字相同，差别只有三处：数据源、渠道勾选框的来源、
         以及订阅星标（个人规则恒发本人，订阅没有意义）。这三处各由 `activeRules` /
         `wizardChannels` / `TAB==='rules'` 决定，不复制整张表。 -->
    <div class="tab-pane" v-if="TAB==='rules'||TAB==='mine'">
    <div class="card fill" style="overflow:hidden;">
      <div style="font-weight:600;font-size:13px;padding:12px 20px;border-bottom:1px solid var(--c-border-light);display:flex;align-items:center;gap:8px;flex-wrap:wrap;">{{TAB==='mine' ? '我的规则' : '告警规则'}}
        <!-- 个人屏把这档规则**是什么**说清楚：这两句话就是它的全部语义（后端 `resolve_instances`
            owner 分支逐字实现），而且「只有你自己看得到」正是这轮要做的事，不写用户不知道。 -->
        <span v-if="TAB==='mine'" style="font-size:11px;font-weight:400;color:var(--c-text-muted);">只有你自己看得到；触发时只发到<strong>你的个人渠道</strong>（不通知租户、不通知订阅者）</span>
        <!-- v0.94：个人渠道搬去 `/user` 之后的**指路**。必须留 —— 下面的渠道勾选框选的是**租户级**
             渠道（全租户都发），而「我自己额外收一份」这个动作已经不在这一屏了，没有这行用户找不到。
             文案刻意说清「谁能收到」而不是「去哪配渠道」：两者是**两层**，不是同一件事的两个入口。 -->
        <span v-else style="font-size:11px;font-weight:400;color:var(--c-text-muted);">想让某个订阅者额外收到一份？个人渠道在 <a href="/user?tab=channels" style="color:var(--c-accent);">用户中心 → 通知渠道</a></span>
        <span style="flex:1;"></span>
        <span v-if="selectedAlertIds.length>0" style="display:inline-flex;align-items:center;gap:8px;">
          <span style="font-size:11px;color:var(--c-accent);white-space:nowrap;">已选 {{selectedAlertIds.length}} 项</span>
          <button class="batch-btn" @click="batchToggleAlerts(true)"><span v-html="app.icons.play" style="width:13px;height:13px;display:inline-flex;margin-right:5px;"></span>批量启用</button>
          <button class="batch-btn" @click="batchToggleAlerts(false)"><span v-html="app.icons.pause" style="width:13px;height:13px;display:inline-flex;margin-right:5px;"></span>批量禁用</button>
          <button class="batch-btn" :class="armed==='batch'?'arm-on':''" @click="batchDeleteAlerts"><span v-html="app.icons.trash" style="width:12px;height:12px;display:inline-flex;margin-right:5px;"></span>{{armed==='batch'?'确认删除':'批量删除'}}</button>
        </span>
        <select v-model="alertStatusFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:80px;"><option value="">全部</option><option value="enabled">已启用</option><option value="disabled">已禁用</option></select>
        <select v-model="alertChannelFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:90px;"><option value="">全部渠道</option><option v-for="ch in ruleChannelOptions" :key="ch.type" :value="ch.type">{{ch.name}}</option></select>
        <select v-model="ruleTypeFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:90px;"><option value="">全部类型</option><option value="task_status">任务状态</option><option value="metric">执行指标</option><option value="quality">结果质量</option><option value="resource">资源用量</option></select>
        <input v-model="ruleSearch" placeholder="搜索规则..." style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:120px;">
      </div>
      <div style="flex:1;min-height:0;overflow-y:auto;" v-if="filteredAlertRules.length>0"><table><thead><tr><th style="width:28px;"><input type="checkbox" @change="toggleAllAlertRules" :checked="selectedAlertIds.length===filteredAlertRules.length&&filteredAlertRules.length>0"></th><th style="width:120px;">规则名称</th><th style="width:100px;text-align:center;">触发类型</th><th style="width:150px;text-align:center;">触发条件</th><th style="width:120px;text-align:center;">通知渠道</th><th style="width:110px;text-align:center;">创建时间</th><th style="width:70px;text-align:center;">状态</th><th style="width:120px;text-align:center;">操作</th></tr></thead><tbody>
        <tr v-for="r in filteredAlertRules" :key="r.id" class="hover-row" @click="focusRuleHistory(r)" :style="{opacity:r.enabled?'1':'.55',background:selectedRuleName===r.name?'var(--c-accent-light)':''}">
          <td><input type="checkbox" :value="r.id" v-model="selectedAlertIds" @click.stop></td>
          <td style="font-weight:500;font-size:12px;max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="r.name">{{r.name}}</td>
          <td style="text-align:center;"><span v-for="t in alertTriggerTypes(r)" :key="t" style="font-size:10px;padding:2px 8px;border-radius:10px;margin:1px 2px;display:inline-block;" :style="{background:t==='metric'?'#fef3c7':t==='quality'?'#fce7f3':t==='resource'?'#f3e8ff':'#eff6ff',color:t==='metric'?'#d97706':t==='quality'?'#db2777':t==='resource'?'#7c3aed':'#2563eb'}">{{alertTypeLabel(r,t)}}</span><span v-if="r.is_system" style="font-size:9px;padding:1px 6px;border-radius:8px;margin:1px 2px;display:inline-block;background:#eef2f7;color:var(--c-text-secondary);border:1px solid #dbe3ec;" title="系统规则：触发条件由平台维护，名称/渠道/启停可改">系统</span></td>
          <td style="font-size:11px;color:var(--c-text-muted);text-align:center;max-width:140px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="alertTriggerDetail(r)">{{alertTriggerDetail(r)}}</td>
          <td style="font-size:11px;color:var(--c-text-muted);text-align:center;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="alertChanLabels(r.channels)">{{alertChanLabels(r.channels)}}</td>
          <td style="font-size:10px;color:var(--c-text-muted);text-align:center;white-space:nowrap;">{{(r.created_at||'').slice(0,16)}}</td>
          <td style="text-align:center;"><span @click.stop="toggleAlertEnabled(r)" style="display:inline-block;width:32px;height:18px;border-radius:9px;cursor:pointer;transition:background .2s;position:relative;vertical-align:middle;" :style="{background:r.enabled?'#10b981':'#d1d5db'}"><span style="position:absolute;top:2px;width:14px;height:14px;border-radius:50%;background:#fff;transition:left .2s;box-shadow:0 1px 3px rgba(0,0,0,.15);" :style="{left:r.enabled?'16px':'2px'}"></span></span></td>
          <td style="text-align:center;" @click.stop><div class="btn-group" style="gap:2px;justify-content:center;"><button v-if="TAB==='rules'" class="btn btn-xs btn-icon" :style="isAlertSubbed(r)?{color:'var(--c-accent)',borderColor:'var(--c-accent)'}:{}" @click="toggleAlertSub(r)" :title="isAlertSubbed(r)?'已订阅：本条规则告警会额外通知你本人（点击取消）':'订阅：本条规则告警额外通知你本人'" v-html="app.icons.star"></button><button class="btn btn-xs btn-icon hover-blue" @click="copyAlertRule(r)" title="复制" v-html="app.icons.copy"></button><button class="btn btn-xs btn-icon hover-blue" @click="openAlertRuleEdit(r)" title="编辑" v-html="app.icons.edit"></button><button class="btn btn-xs btn-icon" :class="armed==='rule'+r.id?'arm-on':'hover-red'" @click="confirmDeleteAlert(r)" :title="armed==='rule'+r.id?'再点一次确认删除':'删除'"><span v-if="armed==='rule'+r.id" class="arm-txt">确认删除</span><span v-else v-html="app.icons.trash"></span></button></div></td></tr>
      </tbody></table></div>
      <!-- 空状态**分两种，别合成一个**：
           · 真的一条规则都没有 → 八爪鱼。它那 14 句台词全在讲「0 条规则」，放这儿原意才对得上；
             它自己就是可点的（点开新建向导），所以不再另给「新建规则」按钮。
           · 有规则、只是被筛掉了 → 下面的「无匹配」。让八爪鱼在这儿说「我数了 8 遍，确实是 0 条
             规则」是在说谎。
           八爪鱼靠自身 flex:1;height:100% 撑满卡片，故**不能**再套一层 .empty-fill（那会双重 40px
           内边距，且它自带 #fafbfc 底色，套进去会变成卡片里的一块方块）。 -->
      <alert-history-toggle v-if="filteredAlertRules.length===0&&activeRules.length===0" @toggle="openAlertRuleEdit(null)"></alert-history-toggle>
      <div v-else-if="filteredAlertRules.length===0" class="empty-fill"><span v-html="app.icons.search" style="width:36px;height:36px;display:inline-flex;opacity:.3;margin-bottom:12px;"></span><div style="font-size:13px;font-weight:600;margin-bottom:4px;">没有匹配的告警规则</div><div style="font-size:11px;margin-bottom:16px;">换个筛选条件试试</div><a href="javascript:void(0)" @click="clearRuleFilters">重置筛选</a></div>
    </div>
    </div>
    <!-- ── 模板库屏（v0.99）──────────────────────────────────────────────────
         模板是**纯草稿**：它不参与求值，唯一的出路是「用这个新建」→ 预填向导 →
         用户确认后存成一条**自己的**规则（与既有的「复制规则」同一个手法）。
         读 editor+（它服务的正是那个人），维护 admin+ —— 按钮按 `canAdmin` 显示，
         但**判据在后端**（写侧 admin 门），这里只是别摆一个点了必然 403 的按钮。 -->
    <div class="tab-pane" v-else-if="TAB==='templates'">
    <div class="card fill" style="overflow:hidden;">
      <div style="font-weight:600;font-size:13px;padding:12px 20px;border-bottom:1px solid var(--c-border-light);display:flex;align-items:center;gap:8px;flex-wrap:wrap;">规则模板
        <span style="font-size:11px;font-weight:400;color:var(--c-text-muted);">选中一条点「用这个新建」，会预填成一条<strong>你自己的</strong>规则，确认后才生效</span>
        <span style="flex:1;"></span>
        <span v-if="!canAdmin" style="font-size:11px;color:var(--c-text-muted);">维护模板需要管理员权限</span>
      </div>
      <div style="flex:1;min-height:0;overflow-y:auto;" v-if="templates.length>0"><table><thead><tr><th style="width:160px;">模板名称</th><th>说明</th><th style="width:220px;">触发条件</th><th style="width:150px;text-align:center;">操作</th></tr></thead><tbody>
        <tr v-for="t in templates" :key="t.id" class="hover-row" :style="{opacity:t.enabled?'1':'.55'}">
          <td style="font-weight:500;font-size:12px;" :title="t.name">{{t.name}}<span v-if="!t.enabled" style="font-size:10px;color:var(--c-text-muted);font-weight:400;"> · 已停用</span></td>
          <td style="font-size:11px;color:var(--c-text-muted);">{{t.description||'—'}}</td>
          <td style="font-size:11px;color:var(--c-text-muted);" :title="templateCondText(t)">{{templateCondText(t)}}</td>
          <td style="text-align:center;"><div class="btn-group" style="gap:2px;justify-content:center;">
            <button class="btn btn-xs" style="border-color:var(--c-accent);color:var(--c-accent);" @click="useTemplate(t)">用这个新建</button>
            <button v-if="canAdmin" class="btn btn-xs btn-icon hover-blue" @click="openTemplateEdit(t)" title="编辑" v-html="app.icons.edit"></button>
            <button v-if="canAdmin" class="btn btn-xs btn-icon" :class="armed==='tmpl'+t.id?'arm-on':'hover-red'" @click="confirmDeleteTemplate(t)" :title="armed==='tmpl'+t.id?'再点一次确认删除':'删除'"><span v-if="armed==='tmpl'+t.id" class="arm-txt">确认删除</span><span v-else v-html="app.icons.trash"></span></button>
          </div></td></tr>
      </tbody></table></div>
      <div v-else-if="templatesLoaded" class="empty-fill"><span v-html="app.icons.search" style="width:36px;height:36px;display:inline-flex;opacity:.3;margin-bottom:12px;"></span><div style="font-size:13px;font-weight:600;margin-bottom:4px;">暂无规则模板</div><div style="font-size:11px;">{{ canAdmin ? '点右上角「新建模板」加一条' : '请联系管理员添加' }}</div></div>
      <div v-else class="empty-fill">正在加载模板…</div>
    </div>
    </div>
    <!-- ── 历史屏：任务中心那条「查看告警历史」（失败/部分完成时出现）落到这 ── -->
    <div class="tab-pane" v-else>
    <div style="font-weight:600;font-size:13px;padding:12px 20px;border:1px solid var(--c-border);border-bottom:none;border-radius:10px 10px 0 0;display:flex;align-items:center;gap:8px;flex-wrap:wrap;background:var(--c-surface);flex-shrink:0;">告警历史<span style="flex:1;"></span>
      <!-- 从「规则」屏点行跳过来时带的筛选条。必须**落屏后可见** —— 否则用户看到的就是少了几行的
           历史、且无从知道为什么少。这是那个隐形筛选唯一的正常出口（下方「重置筛选」也会清它，
           直接点「历史」tab 进来时也会清 —— 见 openTab）。 -->
      <span v-if="selectedRuleName" style="display:inline-flex;align-items:center;gap:4px;font-size:10px;padding:2px 8px;border-radius:10px;background:var(--c-accent-light);color:var(--c-accent);white-space:nowrap;max-width:200px;" :title="'仅显示规则「'+selectedRuleName+'」的告警'"><span style="overflow:hidden;text-overflow:ellipsis;">规则：{{selectedRuleName}}</span><span @click="selectedRuleName=''" style="cursor:pointer;font-weight:700;flex-shrink:0;" title="清除筛选">✕</span></span>
      <select v-model="histTimeFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:80px;"><option value="30d">近30天</option><option value="7d">近7天</option><option value="today">今日</option><option value="yesterday">昨日</option><option value="">全部时间</option></select>
      <select v-model="histStatusFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:80px;"><option value="">全部状态</option><option value="success">成功</option><option value="failed">失败</option><option value="skipped">跳过</option></select>
      <select v-model="histChannelFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:90px;"><option value="">全部渠道</option><option v-for="ch in histChannelOptions" :key="ch.type" :value="ch.type">{{ch.name}}</option></select>
      <!-- 搜索框：filteredAlertHistory 一直在读 histSearch、下面「重置筛选」也一直在重置它，
           但页面上从来没有绑定它的输入框 —— 即它恒为空串，那段重置是空转。历史屏现在整屏归它。 -->
      <input v-model="histSearch" placeholder="搜索..." style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:120px;">
      <button class="btn btn-xs" @click="exportAlertHistory" style="height:24px;font-size:10px;border-color:var(--c-accent);color:var(--c-accent);"><span v-html="app.icons.export" style="display:inline-flex;margin-right:2px;color:var(--c-accent);"></span>导出</button>
    </div>
    <div class="card fill" style="border-radius:0 0 10px 10px;border-top:none;margin-bottom:0;">
      <div class="col-scroll" style="background:var(--c-surface-alt);" v-if="filteredAlertHistory.length>0">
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
      <div class="modal-header"><h3>{{alertRuleEdit.id?'编辑':'新建'}}{{wizIsTemplate?'模板':(wizIsMine?'我的规则':'告警规则')}}</h3><button class="btn btn-ghost btn-sm" @click="alertRuleEdit=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div>
      <div style="display:flex;gap:0;padding:0 24px;border-bottom:1px solid var(--c-border-light);"><div v-for="(s,i) in ['配置触发条件','通知方式','高级设置']" :key="i" style="flex:1;text-align:center;padding:10px 0;font-size:11px;font-weight:600;position:relative;cursor:pointer;" :style="{color:i<alertWizStep?'#10b981':i===alertWizStep?'var(--c-accent)':'#d1d5db'}" @click="i<=alertWizMaxStep?alertWizStep=i:null">{{i+1}}. {{s}}<div style="position:absolute;bottom:0;left:0;right:0;height:2px;border-radius:1px;" :style="{background:i<alertWizStep?'#10b981':i===alertWizStep?'var(--c-accent)':'#e5e7eb'}"></div></div></div>
      <div class="modal-body">
        <!-- Step 0: 条件组 -->
        <div v-if="alertWizStep===0">
          <!-- 🔴 系统规则（巡检那两条）**不渲染条件编辑器**：它们的触发条件由平台维护，
               逐项也搬不动（服务端 `_protect_patrol_fields` 静默保留原值）。
               渲染一个改了没用的编辑器、再回填一条凭空生成的条件，只会让用户以为配错了。 -->
          <div v-if="alertRuleEdit.is_system" style="padding:14px 16px;background:var(--c-surface-alt);border-radius:8px;font-size:12px;line-height:1.9;">
            <div style="font-weight:600;margin-bottom:4px;">系统规则：触发条件由平台维护</div>
            <div style="color:var(--c-text-muted);">这条规则由平台巡检按<strong>租户配额用量</strong>触发，这里只能改<strong>名称</strong>、<strong>通知渠道</strong>与<strong>启停</strong>。</div>
          </div>
          <template v-else>
          <div style="font-size:12px;color:var(--c-text-muted);margin-bottom:4px;">多个条件组为「或者」关系；同一组内为「并且」关系</div>
          <div v-if="alertRuleEdit.condition_groups&&totalAlertConds>0" style="padding:8px 12px;margin-bottom:10px;background:var(--c-surface-alt);border-radius:6px;font-family:SF Mono,Fira Code,Consolas,monospace;font-size:10px;color:var(--c-fg-indigo);line-height:1.6;">{{alertLogicPreview}}</div>
          <div v-for="(grp,gi) in (alertRuleEdit.condition_groups||[])" :key="gi" style="padding:12px 14px;margin-bottom:10px;border:2px solid #93c5fd;border-radius:8px;background:var(--c-surface-alt);">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:6px;"><span style="font-size:10px;color:var(--c-fg-indigo);font-weight:600;">条件组 {{gi+1}} · 组内所有条件需同时满足</span><span style="display:flex;gap:4px;"><span @click="copyAlertGroup(gi)" v-html="app.icons.copy" style="width:14px;height:14px;display:inline-flex;cursor:pointer;color:var(--c-text-muted);" title="复制本组"></span><span @click="removeAlertGroup(gi)" v-if="(alertRuleEdit.condition_groups||[]).length>1" v-html="app.icons.close" style="width:16px;height:16px;display:inline-flex;cursor:pointer;" title="删除本组"></span></span></div>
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
          </template>
        </div>
        <!-- Step 1: 通知方式 -->
        <div v-if="alertWizStep===1"><div style="font-weight:600;font-size:13px;margin-bottom:12px;">配置通知方式 <span style="color:#ef4444;">*</span><span v-if="alertWizChanWarn&&!(alertRuleEdit.channels||[]).length" style="font-size:10px;color:#ef4444;font-weight:400;margin-left:8px;">⚠ 至少选择一个通知渠道</span></div>
          <!-- 渠道清单按**向导所属档**取：个人规则只能选我的个人渠道（`/my-channels`），
               通用规则只能选租户级渠道（`/channels`）。错了的话后端也不会发到对面去
               （owner 分支不回落），但用户会配出一个「怎么都不响」的规则。 -->
          <div v-for="ch in wizardChannels" :key="ch.type" style="display:flex;align-items:center;gap:8px;padding:6px 0;"><input type="checkbox" :value="ch.type" v-model="alertRuleEdit.channels" :disabled="!ch.connected" @change="alertWizChanWarn=false"><span style="font-size:13px;">{{ch.name}}</span><span v-if="!ch.connected" style="font-size:10px;color:var(--c-text-muted);">（未配置）</span></div>
          <div v-if="wizardChannels.length===0" style="font-size:11px;color:var(--c-text-muted);">没有可用的渠道 —— 先去 <a :href="wizIsMine?'/user?tab=channels':'/?open=alert-channels'" style="color:var(--c-accent);">{{ wizIsMine ? '用户中心 → 通知渠道' : '门户「系统配置 → 告警渠道」' }}</a> 配置</div>
          <div style="margin-top:12px;"><div style="font-size:12px;font-weight:600;margin-bottom:4px;">通知内容模板</div><textarea v-model="alertRuleEdit.notification_template" rows="3" style="width:100%;padding:8px;border:1px solid var(--c-border);border-radius:6px;font-size:12px;font-family:SF Mono,monospace;" readonly></textarea><div style="font-size:10px;color:var(--c-text-muted);margin-top:2px;">变量: <span v-pre>{{taskName}} {{status}} {{time}} {{detailUrl}} {{successCount}} {{failedCount}} {{totalCount}} {{progressPct}} {{duration}} {{avgDuration}}</span></div></div>
        </div>
        <!-- Step 2: 高级设置 -->
        <div v-if="alertWizStep===2"><div style="font-weight:600;font-size:13px;margin-bottom:12px;">高级设置</div>
          <div class="form-group"><label class="form-label">规则名称 <span style="color:#ef4444;">*</span></label><input class="form-input" :class="alertWizNameWarn?'input-invalid':''" v-model="alertRuleEdit.name" maxlength="50" @input="alertWizNameWarn=false" :style="{borderColor:alertWizNameWarn?'#ef4444':''}"><div v-if="alertWizNameWarn" style="font-size:11px;color:#ef4444;margin-top:4px;">⚠️ 请输入规则名称</div></div>
          <!-- 模板多一个说明字段（列表里那一列）—— 它是模板独有的，规则没有 -->
          <div class="form-group" v-if="wizIsTemplate"><label class="form-label">模板说明</label><input class="form-input" v-model="alertRuleEdit.description" maxlength="100" placeholder="这条模板适合什么场景（列表里展示）"></div>
          <!-- 系统规则不按任务触发 ⇒ 生效范围是**平台定死的**，换成一句陈述（同下面「告警范围」那处的做法）。 -->
          <div class="form-group"><label class="form-label">生效范围</label><select v-if="!alertRuleEdit.is_system" class="form-select" v-model="alertRuleEdit.scope_type"><option value="all">全部任务</option><option value="config">指定配置</option></select><div v-else style="font-size:12px;padding:8px 10px;background:var(--c-surface-alt);border-radius:6px;">不跟随任务 —— 只由平台巡检发出</div></div>
          <!-- 「告警范围」对个人规则**无意义**：收件人恒为所有者本人（后端 owner 分支把
               租户级基线与订阅者/发起人两段**同时跳过**），留一个改了没用的下拉只会让人
               以为自己配错了。原位换成一句陈述 —— 这正是这档规则的语义本身。
               `audience` 字段照旧提交默认值（`_rule_from_body` 有它，后端忽略）。 -->
          <div class="form-group" v-if="wizIsMine"><label class="form-label">告警范围</label><div style="font-size:12px;padding:8px 10px;background:var(--c-surface-alt);border-radius:6px;">只通知<strong>你本人</strong> —— 通过你的个人渠道投递，不发租户级、不发订阅者</div></div>
          <div class="form-group" v-else><label class="form-label">告警范围</label><select class="form-select" v-model="alertRuleEdit.audience"><option value="user">订阅者 + 发起人（推荐）</option><option value="tenant">仅租户级渠道</option></select><div style="font-size:10px;color:var(--c-text-muted);margin-top:4px;">{{alertRuleEdit.audience==='tenant'?'只发到租户级渠道（如巡检类系统通知），个人订阅一律不生效。':'租户级渠道照发，订阅了本条规则的人另外收到一份个人通知。'}}</div></div>
          <div class="form-row"><div class="form-group"><label class="form-label">抑制间隔 (分钟)</label><input class="form-input" type="number" v-model.number="alertRuleEdit.suppress_interval" min="1"></div><div class="form-group"><label class="form-label">最多通知次数</label><input class="form-input" type="number" v-model.number="alertRuleEdit.max_notifications" min="1" max="100"></div></div>
          <div class="form-group"><label class="form-label">启用状态</label><select class="form-select" v-model="alertRuleEdit.enabled"><option :value="true">● 启用</option><option :value="false">○ 停用</option></select></div>
        </div>
      </div>
      <div class="modal-footer" style="display:flex;align-items:center;justify-content:space-between;padding:14px 24px;"><button class="btn btn-sm" v-if="alertWizStep>0" @click="alertWizStep--">← 上一步</button><div style="flex:1;"></div><button class="btn btn-sm" @click="alertRuleEdit=null">取消</button><button class="tool-btn tool-btn-primary" v-if="alertWizStep<2" @click="if(alertWizStep===1&&!(alertRuleEdit.channels||[]).length){alertWizChanWarn=true}else{alertWizChanWarn=false;alertWizStep++;alertWizMaxStep=Math.max(alertWizMaxStep,alertWizStep)}" :disabled="alertWizStep===0&&!alertRuleEdit.is_system&&(!alertRuleEdit.condition_groups||!alertRuleEdit.condition_groups.length||!alertRuleEdit.condition_groups[0].length||!alertCondsValid)">下一步 →</button><button class="tool-btn tool-btn-primary" v-if="alertWizStep===2" @click="(alertRuleEdit.name||'').trim()?saveAlertRule():alertWizNameWarn=true">{{alertRuleEdit.id?'保存修改':(wizIsTemplate?'创建模板':(wizIsMine?'创建我的规则':'创建规则'))}}</button></div>
    </div></div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, watch } from 'vue'
import { useAppStore } from '../stores/app.js'
/* 子屏状态挂模块层（`App.vue` 用 v-if 挂载本视图，去别的 tab 再回来会卸载重建，
   放本文件里的 ref 会被重置回规则屏）—— 故它住在 `../router.js`。 */
import { ALERT_TAB as TAB, setAlertTab } from '../router.js'
import { useArmConfirm } from '../lib/arm.js'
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
  /* v0.99 起是**两档**：`personal` = 我的个人规则（editor+，`alert_personal`=40），
     `tenant` = 通用规则/全量历史（analyst+，`alert`=60）。两者仍只比大小，阈值全来自
     服务端下发的能力表 —— 后端 403 永远是权威闸门，这里只是别把没权限的人放进空屏。 */
  const personal = level >= (perms.alert_personal ?? Infinity)
  const tenant = level >= (perms.alert ?? Infinity)
  /* 模板库的**写**侧是 admin+（后端 `_require_role(request, "admin")`）。`permissions` 表里
     没有「admin」这个键，只有两个同为 100 的能力键；取 `system_config`（=100）当阈值。
     它只决定**模板屏上那几个维护按钮露不露脸** —— 真正的判据在后端，这里露错了也只会 403。 */
  const admin = level >= (perms.system_config ?? Infinity)
  gate.value = { personal, tenant, admin, ok: personal || tenant }
}
/* 🔴 首个 `loadAlerts()` 必须**等闸门放行之后**再发 —— 在 frontend-alerts 里这一步是外壳的
   `onMounted → loadCurrent()` 干的，抄视图时不会跟着来；漏了它的症状很隐蔽：表是空的、
   八爪鱼空状态出来说「0 条规则」，而同一条规则在库里好好躺着。（拉数据在无权时要能省则省。） */
onMounted(async () => {
  await checkAccess()
  if (!gate.value?.ok) return
  loadAlerts()
  // 深链/上一轮停在模板屏时也要有数据 —— `openTab` 的懒加载只管「点进来」那条路
  if (TAB.value === 'templates' && gate.value.personal) loadTemplates()
})

/* 页内四屏：我的规则 / 通用规则 / 模板库 / 历史。TAB 是**模块级**的（`router.js`）——
   `App.vue` 用 v-if 挂载视图，去 `#/cost` 再回来会卸载重建，放这里的 ref 会被重置回入口给的
   默认屏，放模块层的不会。
   ⚠️ 键名 `rules` **保持不变**（`ALERT_TAB` 的默认值也是它，改名会打断既有的子屏状态与深链）。 */
const TAB_LABELS = { mine: '我的规则', rules: '通用规则', templates: '模板库', history: '历史' }
/* 🔴 页签**按能力出现**（编辑者只该看到「我的规则」），但 `ALERT_TAB` 是模块级 ref ——
   它可能停在上一轮的 `rules` 上而当前角色只被允许 `mine`，那会渲染出一个**空屏**。
   故：判定中先只给「通用规则 + 历史」这个保守集合（免得闪一下又消失），
   判定完由下面的 `watch` 把非法页签落回第一个可用的。 */
const TABS = computed(() => {
  const g = gate.value
  if (!g) return ['rules', 'history']
  const out = []
  if (g.personal) out.push('mine')
  if (g.tenant) out.push('rules')
  if (g.personal) out.push('templates')   // 模板读侧 editor+，与个人规则同档
  out.push('history')
  return out
})
const canAdmin = computed(() => !!gate.value && gate.value.admin)
watch(gate, g => { if (g && TABS.value.indexOf(TAB.value) < 0) setAlertTab(TABS.value[0]) })
/* v0.94：**个人渠道屏已整屏搬去 `/user`「通知渠道」**（与 v0.93 把租户级搬进门户「系统配置」对偶：
   租户级 = 管理员的基础设施 → 系统配置；个人 = 每个人的偏好 → 用户中心）。此处不再有任何渠道编辑
   表单，个人渠道那条链路（`alertMyChannels` / `openAlertChannelConfig` / `saveAlertChannel` /
   `testAlertChannel`）整条删掉 —— 两处配同一批数据是本仓反复踩过的坑，**只能是搬不能是抄**。
   ⚠️ `alertChannels`（**租户级**列表）**仍然要拉** —— 规则屏的渠道筛选下拉与规则编辑器的渠道勾选框
   都读它。别顺手把 `GET /channels` 删掉（它跟个人渠道是两回事）。 */
const alertChannels = ref([]); const alertRules = ref([]); const alertHistory = ref([])
/* v0.99 的个人档：我的个人规则（`/my-rules`）与我的个人渠道（`/my-channels`，只当向导的
   渠道清单用）以及模板库。三者都只在有相应权限时才拉 —— 无权时后端 403，白拉一趟还会
   在控制台留下噪音。 */
const myRules = ref([]); const myChannels = ref([]); const templates = ref([])
const templatesLoaded = ref(false)
const alertRuleEdit = ref(null); const alertWizStep = ref(0); const alertWizMaxStep = ref(0)
const alertWizChanWarn = ref(false); const alertWizNameWarn = ref(false)
/* 向导的**档**：'mine'（个人规则/模板预填）| 'tenant'（通用规则）。
   已有规则一律认它自己的 `owner_user_id`（见 `_ruleUrl`），这两个 ref 只服务
   「新规则」与界面分支 —— 新规则还没有归属，得有个地方记住它是在哪一屏建的。 */
const wizScope = ref('tenant'); const wizIsTemplate = ref(false)
const wizIsMine = computed(() => wizScope.value === 'mine')
const histSearch = ref(''); const ruleSearch = ref('')
const ruleTypeFilter = ref('')
const selectedAlertIds = ref([]); const alertStatusFilter = ref(''); const alertChannelFilter = ref('')
const { armed, press } = useArmConfirm(); const selectedRuleName = ref('')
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
function openTab(t) {
  if (t === 'history') selectedRuleName.value = ''   // 直接点「历史」= 看全量，清掉规则筛选
  if (t === 'templates' && !templatesLoaded.value) loadTemplates()
  setAlertTab(t)
}
/* v0.92：规则行点击从「就地筛选右边的历史面板」（v0.13.10）改成「跳到历史屏并带上这条规则的筛选」。
   再点同一行 = 取消筛选（原语义保留），但仍然跳过去 —— 落在一个不带筛选的历史上，比停在原地好解释。
   行高亮（:49 的 background）保留：回到规则屏时能看出上次看的是哪条。 */
function focusRuleHistory(r) { selectedRuleName.value = selectedRuleName.value === r.name ? '' : r.name; TAB.value = 'history' }
function clearRuleFilters() { ruleSearch.value = ''; ruleTypeFilter.value = ''; alertStatusFilter.value = ''; alertChannelFilter.value = '' }
// 注意**含 selectedRuleName** —— 它是从规则屏带过来的隐形筛选，重置筛选却不重置它 = 用户点了「重置」
// 却仍看不到全部历史。两处空状态（规则屏 / 历史屏）共用它。
function clearHistFilters() { selectedRuleName.value = ''; histStatusFilter.value = ''; histChannelFilter.value = ''; histSearch.value = ''; histTimeFilter.value = '30d' }

/* 两档规则屏共用这一张表：`mine` 读我的个人规则，其余读通用规则。
   筛选与批量操作都挂在它上面，所以两边行为**逐字一致**（同一个 bug 也只会是一处）。 */
const activeRules = computed(() => TAB.value === 'mine' ? myRules.value : alertRules.value)
/* 渠道下拉的候选：个人档只能是我的个人渠道，通用档只能是租户级渠道。 */
const ruleChannelOptions = computed(() => TAB.value === 'mine' ? myChannels.value : alertChannels.value)
const histChannelOptions = computed(() => gate.value?.tenant ? alertChannels.value : myChannels.value)
/* 向导里的渠道勾选框 —— 按**向导所属档**取，不是按当前页签（从模板新建时两者一致，
   但编辑既有规则时用户可能刚切过页签）。 */
const wizardChannels = computed(() => wizIsMine.value ? myChannels.value : alertChannels.value)

const filteredAlertRules = computed(() => {
  let rs = activeRules.value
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
/* 触发类型的显示名。🔴 系统规则（巡检那两条）用**服务端下发的** `trigger_label` ——
   `typeMap` 里没有 `patrol_quota` 这种键，不接管就会以英文原串露在列表里；
   而在这里再抄一份中文名就是第二个事实源（`alerts/patrol.py` 才是唯一那份）。 */
function alertTypeLabel(r, t) { return (r && r.is_system && r.trigger_label) ? r.trigger_label : (typeMap[t] || t) }
function _alertAllConds(r) { const gs = r.condition_groups || []; if (gs.length) return gs.flat(); return r.conditions || [] }
function alertTriggerDetail(r) { const conds = _alertAllConds(r); if (!conds.length) return '—'; return conds.map(c => condText(c)).join(' ；') }
function alertChanLabels(chs) { const m = { wecom: '企微', feishu: '飞书', email: '邮件', webhook: 'Webhook', sms: '短信' }; return (chs || []).map(c => m[c] || c).join('+') || '—' }
// v0.94：`alertChanColor` / `alertChanIcon` 随渠道屏一起删了（唯一消费者是那张卡墙）。

function addAlertGroup() { const gs = alertRuleEdit.value && alertRuleEdit.value.condition_groups; if (!gs) return; gs.push([{ type: 'task_status', status: 'failed', operator: '>', threshold: 0 }]) }
function removeAlertGroup(gi) { const gs = alertRuleEdit.value && alertRuleEdit.value.condition_groups; if (!gs || gs.length <= 1) return; gs.splice(gi, 1) }
function copyAlertGroup(gi) { const gs = alertRuleEdit.value && alertRuleEdit.value.condition_groups; if (!gs || totalAlertConds.value + gs[gi].length > 8) return; const clone = JSON.parse(JSON.stringify(gs[gi])); gs.splice(gi + 1, 0, clone) }
function toggleAllAlertRules() { if (selectedAlertIds.value.length === filteredAlertRules.value.length) selectedAlertIds.value = []; else selectedAlertIds.value = filteredAlertRules.value.map(r => r.id) }
/* 逐条保存，逐条成败 ⇒ 结尾那句「已启用 N 条」必须按**真实成功数**说（原来不管成败都报 N）。 */
function batchToggleAlerts(enable) { const ids = selectedAlertIds.value; if (!ids.length) return; let n = 0; ids.forEach(id => { const r = activeRules.value.find(x => x.id === id); if (r && r.enabled !== enable) { r.enabled = enable; n++; saveAlertRule(r) } }); selectedAlertIds.value = [];
  // saveAlertRule 自己会弹失败；这里只在**一条都没发出去**时说一句，避免和它重复
  if (n === 0) app.t('所选规则已是该状态', 'info') }
/* 两击武装（`lib/arm.js`）：首击只点亮（红实底 + 「确认删除」），二击才真删；4s 撤防。
   🔴 首击**不弹任何提示**了（原来发一条 `'再次点击删除确认'` warning）—— 按钮自己变成
   「确认删除」就是提示，再弹一条是噪音，与采集同口径。
   🔴 键必须**带命名空间**：规则 id 与模板 id 来自两张表、可能撞号 ⇒ `'rule'+id` / `'tmpl'+id`
   / `'batch'` 三者互不串。 */
function batchDeleteAlerts() { const ids = selectedAlertIds.value; if (!ids.length) return; if (!press('batch')) return; ids.forEach(id => { deleteAlertRule(activeRules.value.find(x => x.id === id)) }); selectedAlertIds.value = [] }
function confirmDeleteAlert(r) { if (!press('rule' + r.id)) return; deleteAlertRule(r) }
/* 原名 `已复制规则配置` 容易读成「副本已保存」—— 实际只是把参数填进编辑弹窗，**还没提交**。改口径。 */
/* ⚠️ 副本一律是**你自己的普通规则** ⇒ 必须清掉 `is_system`：带着它进向导的话，
   Step 1 会显示「条件由平台维护」的说明（副本恰恰要你自己配条件），保存时也不会回写
   `trigger_type`（于是建出一条没有触发条件的规则）。`trigger_label` 一并清掉，
   免得副本继续顶着「抓取配额预警」的中文类型名。 */
function copyAlertRule(r) { const d = JSON.parse(JSON.stringify(r)); d.id = ''; d.is_system = false; d.trigger_label = ''; d.name = (r.name || '规则') + '-副本'; openAlertRuleEdit(d); app.t('已填入副本参数，确认后保存', 'info') }
function openAlertDetail(h) { alertDetail.value = h }
/* 重发的地址按**这条历史属于谁**选：我的个人规则走 `/my-history/{id}/resend`（editor+），
   其余走租户级那条（analyst+）。判据是「这条规则在不在我的个人规则列表里」——
   两个列表都是后端按作用域下发的，前端不重算归属。 */
async function resendAlert(h) {
  if (!h) return
  const mine = myRules.value.some(r => r.id === h.rule_id)
  const url = '/api/v1/alerts/' + (mine ? 'my-history/' : 'history/') + h.id + '/resend'
  try { const r = await app.api(url, { method: 'POST' }); if (r.ok) app.t('已重新推送', 'success'); else app.t('推送失败', 'error') } catch (e) { app.t('推送失败', 'error') }
}
function exportAlertHistory() { const lines = ['触发时间,规则,渠道,状态,内容']; alertHistory.value.forEach(h => { const msg = (h.message || '').replace(/"/g, '""'); lines.push([(h.triggered_at || h.created_at || '').slice(0, 16), h.rule_name || '', h.channel || '', h.status || '', h.message || ''].map(v => '"' + v + '"').join(',')) }); const blob = new Blob(['﻿' + lines.join('\n')], { type: 'text/csv;charset=utf-8' }); const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'alert_history_' + new Date().toISOString().slice(0, 10) + '.csv'; a.click() }

/* 两档各自取各自那份数据，**互不拖累**：编辑者拉 `/rules` 必然 403，若把它和
   `/my-rules` 串在同一个 try 里，先炸的那次会让后面的都不执行 —— 症状是「我的规则」
   整屏空白，而数据好好躺在库里。（同一个坑在 v0.96 抄这屏时踩过一次，见抬头的注释。） */
async function loadAlerts() {
  const g = gate.value || {}
  if (g.tenant) {
    try {
      alertRules.value = ((await (await app.api('/api/v1/alerts/rules')).json()).rules || [])
      const cr = await app.api('/api/v1/alerts/channels'); const cj = await cr.json()
      alertChannels.value = (cj.channels || []).filter(c => c && c.type)
    } catch (e) { /* 静默忽略：原行为，失败时保持原状、不打断渲染 */ }
  } else { alertRules.value = []; alertChannels.value = [] }
  if (g.personal) {
    try { myRules.value = ((await (await app.api('/api/v1/alerts/my-rules')).json()).rules || []) } catch (e) { myRules.value = [] }
    // 个人渠道：规则编辑器的勾选框与渠道筛选读它（维护入口在 `/user?tab=channels`，此处只读）
    try {
      const mr = await app.api('/api/v1/alerts/my-channels'); const mj = await mr.json()
      myChannels.value = (mj.channels || []).filter(c => c && c.type)
    } catch (e) { myChannels.value = [] }
  } else { myRules.value = []; myChannels.value = [] }
  try {
    const hr = await app.api(g.tenant ? '/api/v1/alerts/history?days=30&limit=50'
                                      : '/api/v1/alerts/my-history?days=30&limit=50')
    alertHistory.value = ((await hr.json()).history || [])
  } catch (e) { /* 静默忽略：原行为 */ }
  // 我的订阅 —— 单独兜底：拿不到不该把规则/历史一起拖垮（同 my-channels 的处理）
  try {
    const sr = await app.api('/api/v1/alerts/subscriptions/mine'); const sj = await sr.json()
    myAlertSubs.value = (sj.subscriptions || []).map(s => subKey(s.target_type, s.target_id))
  } catch (e) { myAlertSubs.value = [] }
}

/* ── 规则模板库（v0.99）────────────────────────────────────────────────────
   模板是**纯草稿**：这里只做三件事 —— 列出来、预填进向导、管理员维护。
   「模板 → 规则」的唯一通路是 `useTemplate`（预填）+ 用户点保存，与既有的
   `copyAlertRule` 同一个手法；前端**没有任何**把模板直接写成规则的路径。 */
async function loadTemplates() {
  try {
    const q = canAdmin.value ? '?include_disabled=true' : ''
    const r = await app.api('/api/v1/alerts/rule-templates' + q)
    templates.value = ((await r.json()).templates || [])
  } catch (e) { templates.value = [] } finally { templatesLoaded.value = true }
}
function templateCondText(t) { return alertTriggerDetail((t.payload || {}).condition_groups ? { condition_groups: t.payload.condition_groups } : (t.payload || {})) }
/* 「用这个新建」：把模板 payload 当草稿预填进**规则**向导，存下来的是**你的**个人规则。 */
function useTemplate(t) {
  const p = t.payload || {}
  openAlertRuleEdit(null, Object.assign({}, p, { name: p.name || t.name }))
  alertRuleEdit.value.name = t.name          // 名字默认取模板名，用户可改
  // 不弹提示：回执就是**眼前被填满的那个向导**（和 `copyAlertRule` 的 info 不同，
  // 那条说的是「还没提交」，这里用户点保存前也看得见草稿）。
}
function openTemplateEdit(t) {
  alertWizStep.value = 0; alertWizMaxStep.value = 0; alertWizChanWarn.value = false; alertWizNameWarn.value = false
  wizIsTemplate.value = true; wizScope.value = 'mine'
  if (!t) {
    alertRuleEdit.value = reactive({ id: '', name: '', description: '', enabled: true, condition_groups: [[{ type: 'task_status', status: 'failed', operator: '>', threshold: 0 }]], channels: [], audience: 'user', notification_template: '', scope_type: 'all', scope_config: {}, suppress_interval: 30, max_notifications: 1, sort_order: 0 })
  } else {
    const d = JSON.parse(JSON.stringify(t.payload || {}))
    d.id = t.id; d.name = t.name; d.description = t.description || ''
    d.enabled = t.enabled; d.sort_order = t.sort_order || 0
    if (!d.condition_groups || !d.condition_groups.length) d.condition_groups = [[{ type: 'task_status', status: 'failed', operator: '>', threshold: 0 }]]
    if (!d.channels) d.channels = []
    alertRuleEdit.value = reactive(d)
  }
}
async function saveTemplate() {
  const t = alertRuleEdit.value; if (!(t.name || '').trim()) return
  const isNew = !t.id
  // payload = **整条规则草稿**：向导里的字段原样存下来，回来时再原样预填。
  // 只挑这几个键而不是整对象 —— 免得把界面的临时态（如 `conditions` 扁平表）一起存进去。
  const keys = ['condition_groups', 'trigger_type', 'trigger_config', 'scope_type', 'scope_config',
                'channels', 'audience', 'notification_template', 'suppress_interval', 'max_notifications']
  const payload = {}; keys.forEach(k => { if (t[k] !== undefined) payload[k] = t[k] })
  const body = { name: t.name, description: t.description || '', enabled: t.enabled !== false,
                 sort_order: t.sort_order || 0, payload: payload }
  const url = isNew ? '/api/v1/alerts/rule-templates' : '/api/v1/alerts/rule-templates/' + t.id
  try {
    await app.api(url, { method: isNew ? 'POST' : 'PUT', body: body })
    alertRuleEdit.value = null; loadTemplates()   // 弹窗关闭 + 列表刷新即回执，成功不弹提示
  } catch (e) { app.t(e.message || '保存失败', 'error') }
}
function confirmDeleteTemplate(t) { if (!press('tmpl' + t.id)) return; deleteTemplate(t) }
async function deleteTemplate(t) {
  try { await app.api('/api/v1/alerts/rule-templates/' + t.id, { method: 'DELETE' }); loadTemplates() }
  catch (e) { app.t(e.message || '删除失败', 'error') }
}
// 订阅/取消订阅本条规则。后端把 user_id 钉死成当前登录用户，这里只决定发哪个动词。
async function toggleAlertSub(r) {
  if (!r || !r.id) return
  const k = subKey('rule', r.id); const has = myAlertSubs.value.indexOf(k) >= 0
  try {
    if (has) {
      await app.api('/api/v1/alerts/subscriptions?target_type=rule&target_id=' + encodeURIComponent(r.id), { method: 'DELETE' })
      myAlertSubs.value = myAlertSubs.value.filter(x => x !== k)
    } else {
      await app.api('/api/v1/alerts/subscriptions', { method: 'POST', body: { target_type: 'rule', target_id: r.id } })
      myAlertSubs.value = myAlertSubs.value.concat([k])
    }
    // 成功不弹提示：回执是**这颗星变不变色**（模板里按 `isAlertSubbed` 上色）。
    // 「额外通知你本人」这层语义不靠这句话传达 —— 它就在星标的 `title` 里，hover 即见。
  } catch (e) { app.t(e.message || '操作失败', 'error') }
}
const _DEFAULT_TEMPLATE_TEXT = '📢 任务告警\n\n任务名称：{{taskName}}\n执行状态：{{status}}\n触发时间：{{time}}\n\n执行结果：成功 {{successCount}} / 失败 {{failedCount}} / 总计 {{totalCount}}\n完成进度：{{progressPct}}\n总耗时：{{duration}}（平均 {{avgDuration}}/条）\n\n详情链接：{{detailUrl}}'
/* 条件组兜底：老规则只有扁平的 `conditions`（v0.92 之前建的），模板 payload 里可能干脆没有。
   两种来源共用这一份归一化，别在向导的每一处入口各写一遍。 */
function _normConds(d) {
  if (d.condition_groups && d.condition_groups.length) return d
  const conds = (d.conditions || []).slice()
  /* 🔴 **系统规则（巡检那两条）一条条件都不许凭空造**：兜底那条硬编码的
     `task_status/failed` 是「任务失败就发」，而保存路径按第一条条件重算 `trigger_type` ——
     它一旦被这么存下去，就从"巡检规则"变成了"任务失败告警"。没有条件就让它空着，
     向导对系统规则另有一段「条件由平台维护」的说明（服务端 `_protect_patrol_fields`
     是最终护栏，这里只是**界面别撒谎**）。
     ⚠️ 非系统规则维持原样：那条兜底同时也是对老式扁平 `trigger_config` 的**投影**
     （`alertTriggerDetail` / `alertTriggerTypes` 都直接吃扁平形状），
     改它属于另一批 —— 见 docs/archive/notification-channels-plan.md 的登记项。 */
  if (!conds.length && !d.is_system) conds.push({ type: 'task_status', status: 'failed', operator: '>', threshold: 0 })
  d.condition_groups = conds.length ? [conds] : []
  return d
}
/* 向导的档：已有规则**认它自己的归属**（`owner_user_id` 是服务端下发的，前端不重算）；
   复制出来的草稿跟着源规则；模板预填出来的一定是**我的**规则；全新草稿认当前页签。 */
function _scopeFor(rule, preset) {
  if (rule && rule.owner_user_id) return 'mine'
  if (rule) return 'tenant'
  if (preset) return 'mine'
  return TAB.value === 'mine' ? 'mine' : 'tenant'
}
/* `preset`（可选）= 从模板新建时那份草稿。传它时**一定**是个新规则（id 被清空）—— 否则
   保存会 PUT 到模板的 id 上（那条路由是 admin+ 的模板维护，用户只会看到一个 403）。 */
function openAlertRuleEdit(rule, preset) {
  alertWizStep.value = 0; alertWizMaxStep.value = 0; alertWizChanWarn.value = false; alertWizNameWarn.value = false
  wizIsTemplate.value = false
  wizScope.value = _scopeFor(rule, preset)
  if (!rule && !preset) {
    alertRuleEdit.value = reactive({ id: '', name: '', enabled: true, condition_groups: [[{ type: 'task_status', status: 'failed', operator: '>', threshold: 0 }]], channels: [], audience: 'user', notification_template: _DEFAULT_TEMPLATE_TEXT, scope_type: 'all', scope_config: {}, suppress_interval: 30, max_notifications: 1 })
  } else {
    // 深拷贝：模板那份 payload 是 `templates` 里的活对象，就地改会污染列表（关掉不清就串味）
    const d = _normConds(JSON.parse(JSON.stringify(rule || preset)))
    if (!rule) d.id = ''
    alertRuleEdit.value = reactive(d)
  }
}
/* 规则/模板的保存地址。已有规则一律**认它自己的归属**（`owner_user_id` 由服务端下发），
   全新草稿才看向导的档 —— 拿 `wizScope` 当唯一判据是不行的：批量启用/停用会带着
   一个**当前页签**的规则进来，而 `wizScope` 可能还是上一次开向导时留下的值。 */
function _ruleUrl(r) {
  const mine = (r && r.id) ? !!r.owner_user_id : wizScope.value === 'mine'
  return mine ? '/api/v1/alerts/my-rules' : '/api/v1/alerts/rules'
}
async function saveAlertRule(rule) {
  const r = rule || alertRuleEdit.value; if (!(r.name || '').trim()) return
  // ⚠️ 模板维护与规则保存共用向导与同一个「保存」按钮 —— 目标表不同，先分流。
  if (wizIsTemplate.value) return saveTemplate()
  const isNew = !r.id; let body = JSON.parse(JSON.stringify(r))
  /* 🔴 **系统规则（巡检那两条）只发改得动的字段。** 触发条件那几项由平台维护，服务端
     `AlertStore._protect_patrol_fields` 本来也会静默保留 —— 前端少送一份，请求体里就不会
     出现「`trigger_type: 'task_status'` + 一条 fabricated 条件」这种看着像"用户真把它改成了
     任务失败规则"的迷惑项（排查线上问题时少一个假线索）。
     这里也顺带绕开了下面那段按第一条条件重算 `trigger_type` 的逻辑。
     ⚠️ 服务端那道护栏**不会**因此可以被删：`tests/test_patrol_rule_seeded.py::test_p5_*`
     守的就是"直接 PUT 整份 body"这条路径（curl / 老版本前端 / 复制粘贴）。 */
  if (r.is_system) {
    body = { name: body.name, enabled: body.enabled, channels: body.channels,
             audience: body.audience, notification_template: body.notification_template,
             sort_order: body.sort_order }
  } else {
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
  }
  const base = _ruleUrl(r)
  const url = isNew ? base : base + '/' + r.id
  /* ⚠️ 原来这里写的是「静默忽略：原行为」：保存**规则**（写操作）失败时弹窗照关、列表照旧，
     用户以为存上了 ⇒ 这里必须提示。失败也不关弹窗（刚配的条件组还在）。 */
  try { await app.api(url, { method: isNew ? 'POST' : 'PUT', body: body }); alertRuleEdit.value = null; loadAlerts() } catch (e) { app.t(e.message || '保存规则失败', 'error') }
}
/* 乐观更新 ⇒ 回滚必须说一句，否则开关自己弹回去像「鼠标点歪了」 */
async function toggleAlertEnabled(r) { r.enabled = !r.enabled; try { await app.api(_ruleUrl(r) + '/' + r.id, { method: 'PUT', body: { enabled: r.enabled } }) } catch (e) { r.enabled = !r.enabled; app.t(e.message || '启停规则失败', 'error') } }
async function deleteAlertRule(r) { try { await app.api(_ruleUrl(r) + '/' + r.id, { method: 'DELETE' }); loadAlerts() } catch (e) { app.t(e.message || '删除规则失败', 'error') } }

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
