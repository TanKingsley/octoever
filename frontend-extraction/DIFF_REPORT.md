# 前端迁移 Diff 审计报告
# 原版: src/octoever/static/extraction.html
# Vite: frontend-extraction/src
# 时间: 2026-08-06 15:10
# 模块: configs


──────────────────────────────────────────────────
  模块: configs
──────────────────────────────────────────────────

──────────────────────────────────────────────────
  按钮数量差异
──────────────────────────────────────────────────
  '=cfgTotalPages" @click="cfgPage++" style="border-radius:6px;' → 原版:1个 Vite:0个
  '◀ 上一页' → 原版:1个 Vite:0个
  '＋ 新建配置' → 原版:2个 Vite:0个

──────────────────────────────────────────────────
  v-model 原版独有 (3个)
──────────────────────────────────────────────────
  cfgFilter
  cfgJumpPage
  selectedConfigIds

──────────────────────────────────────────────────
  v-if 原版独有 (8个)
──────────────────────────────────────────────────
  cfgHighlightId
  cfgTotalPages>1
  configs.length===0
  confirmingDelete!==c.id
  confirmingDelete==='cfg-batch'
  pagedConfigs.length>0
  selectedConfigIds.length>0
  tab==='configs'

──────────────────────────────────────────────────
  @click 原版独有 (20个)
──────────────────────────────────────────────────
  batchDeleteConfigs
  batchExportConfigs
  cfgActiveCard='calls';tab='tasks';loadTasks();taskFilter.status='';taskFilter.source='';taskFilter.search='';taskFilter.type=''
  cfgActiveCard='disabled';cfgFilter='disabled';cfgPage=1
  cfgActiveCard='enabled';cfgFilter='enabled';cfgPage=1
  cfgActiveCard='total';cfgFilter='';cfgPage=1;document.querySelector('.config-table-wrap')?.scrollIntoView({behavior:'smooth'})
  cfgHighlightId='';loadConfigs();
  cfgPage++
  cfgPage--
  copyConfig(c.id)
  deleteConfig(c.id)
  goTasksByConfig(c.id)
  pickCfgImport
  showConfigEdit(c.id)
  showConfigEdit(null)
  toggleConfigEnabled(c)
  usePreset('blank')
  usePreset('communication')
  usePreset('finance')
  usePreset('interrogation')

──────────────────────────────────────────────────
  style属性 原版独有 (10个)
──────────────────────────────────────────────────
  background:#ecfdf5;color:#10b981;
  background:#ecfeff;color:#06b6d4;
  background:#eff6ff;color:#3b82f6;
  background:#f3f4f6;color:#6b7280;
  background:#fde68a;border-radius:2px;padding:1px 2px;
  background:#fdf2f8;color:#ec4899;
  background:#fff7ed;color:#f59e0b;
  background:linear-gradient(135deg,#06b6d4,#22d3ee);
  background:linear-gradient(135deg,#10b981,#34d399);
  background:linear-gradient(135deg,#3b82f6,#6366f1);

──────────────────────────────────────────────────
  placeholder 原版独有
──────────────────────────────────────────────────
  'N'

──────────────────────────────────────────────────
  API URL 原版独有 (43个)
──────────────────────────────────────────────────
  /api/v1/admin/users
  /api/v1/admin/users/
  /api/v1/alerts/channels
  /api/v1/alerts/channels/
  /api/v1/alerts/history/
  /api/v1/alerts/history?
  /api/v1/alerts/rules
  /api/v1/alerts/rules/
  /api/v1/alerts/rules/reorder
  /api/v1/cost/models
  /api/v1/cost/models/
  /api/v1/cost/models/available
  /api/v1/cost/stats
  /api/v1/docs
  /api/v1/docs/upload
  /api/v1/extraction/configs
  /api/v1/extraction/configs/
  /api/v1/extraction/dag/summarize
  /api/v1/extraction/models
  /api/v1/extraction/models/
  /api/v1/extraction/models/_test_unsaved
  /api/v1/extraction/schedules
  /api/v1/extraction/stats/overview
  /api/v1/extraction/tasks
  /api/v1/extraction/tasks/
  /api/v1/extraction/tasks/_validate_cron
  /api/v1/extraction/tasks/_validate_dir
  /api/v1/extraction/tasks?
  /api/v1/extraction/tasks?limit=200&type=chain
  /api/v1/extraction/tasks?limit=300&type=chain
  /api/v1/review/auditors
  /api/v1/review/auditors/
  /api/v1/review/logs
  /api/v1/review/logs?limit=100
  /api/v1/review/records?limit=500
  /api/v1/review/rules
  /api/v1/review/rules/
  /api/v1/review/stats
  /api/v1/schedule/policies
  /api/v1/schedule/policies/
  /api/v1/schedule/stats
  /api/v1/schema
  /api/v1/schema/preview/

──────────────────────────────────────────────────
  函数 原版独有 (15个)
──────────────────────────────────────────────────
  _alertAllConds()
  _buildGroups()
  _condText()
  _dagEnter()
  _dagExit()
  _dagIs()
  _dagMarkSaved()
  _dagRedo()
  _dagSyncTemp()
  _dagTrimForSave()
  _dagUndo()
  _deepMerge()
  _ensureMaps()
  _fmtVal()
  _initExtracted()

──────────────────────────────────────────────────
  computed 原版独有 (15个)
──────────────────────────────────────────────────
  activeCard
  alertCondsValid
  alertLogicPreview
  allConfigsSelected
  allCostSelected
  allResultsSelected
  allSelected
  canSaveModel
  cfgDisabledCount
  cfgEnabledCount
  cfgTotalCalls
  cfgTotalPages
  costTotalPages
  deskBadge
  deskCurrentIndex

──────────────────────────────────────────────────
  文本 原版独有 (25个)
──────────────────────────────────────────────────
  '

'
  '
  '
  '
    '
  '
      '
  '
        '
  '
          '
  '
            '
  ' 导入'
  '&times;'
  '')+''
  ''+m+''
  ''+match+''
  '// 无模型输出'
  '/g,'&gt;').replace(/\n/g,''
  '/g,'&gt;');sourceHighlight.value=before+''
  '/g,'&gt;');var after=text.slice(cur.idx+cur.len).replace(/&/g,'&amp;').replace(/'
  '3个字段 · 金额/币种/交易时间 · 正则提取模式'
  '5个字段 · 手机号/QQ/微信/邮箱/社交平台'
  '5个字段 · 警情类型/发生地点/涉案人员/报警时间/处置结果'
  '6个字段 · 姓名/性别/出生日期/身份证号/手机号/住址'
  '8个字段 · 嫌疑人姓名/身份证号/涉案金额/案由/时间/地点/性别/出生日期'
  '= '
  '=0&&j'
  '=d1&&d'
  'maxX)maxX=n.x;if(n.y'

──────────────────────────────────────────────────
  ref/reactive初始值差异
──────────────────────────────────────────────────
  cronPreview: 原版='' | Vite=---
  dagSelected: 原版=-1 | Vite=---
  dagTasks: 原版=[] | Vite=---
  detailTask: 原版=null | Vite=---
  editingTaskName: 原版='' | Vite=---
  histStatusFilter: 原版='' | Vite=---
  newTask: 原版={name:'',config_id:'',model_id:'',_useChain:false,source:{type:'db_field',table_ | Vite=---
  newTaskId: 原版='' | Vite=---
  resSelectedIds: 原版=[] | Vite=---
  selectedAlertIds: 原版=[] | Vite=---
  selectedIds: 原版=[] | Vite=---
  selectedModelIds: 原版=[] | Vite=---
  showCreateTask: 原版=false | Vite=---
  tasks: 原版=[] | Vite=---
  tasksTotal: 原版=0 | Vite=---