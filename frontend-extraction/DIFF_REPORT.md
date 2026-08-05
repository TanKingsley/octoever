# 前端迁移 Diff 审计报告
# 原版: src/octoever/static/extraction.html
# Vite: frontend-extraction/src
# 时间: 2026-08-05 22:16
# 模块: tasks


──────────────────────────────────────────────────
  模块: tasks
──────────────────────────────────────────────────

──────────────────────────────────────────────────
  按钮数量差异
──────────────────────────────────────────────────
  '+ 新建任务' → 原版:1个 Vite:0个
  '=totalPages" @click="page++;loadTasks();" style="border-radi' → 原版:1个 Vite:0个
  '◀ 上一页' → 原版:1个 Vite:0个

──────────────────────────────────────────────────
  v-model 原版独有 (6个)
──────────────────────────────────────────────────
  jumpPage
  selectedIds
  taskFilter.search
  taskFilter.source
  taskFilter.status
  taskFilter.type

──────────────────────────────────────────────────
  v-if 原版独有 (9个)
──────────────────────────────────────────────────
  confirmingDelete!==t.id
  confirmingDelete==='batch'
  selectedIds.length>0
  t.status==='paused'
  t.status==='running'
  tab==='tasks'
  taskFilter.config_id
  tasks.length===0
  totalPages>1

──────────────────────────────────────────────────
  @click 原版独有 (20个)
──────────────────────────────────────────────────
  batchDelete
  batchExport
  cloneTask(t.id)
  controlTask(t.id,'pause')
  controlTask(t.id,'resume')
  deleteTask(t.id)
  goConfigsById(t.config_id)
  openTaskDetail(t.id)
  page++;loadTasks();
  page--;loadTasks();
  showCreateTask=true;wizardStep=0;resetWizValidation();loadSchema();loadSchedData();
  showCreateTask=true;wizardStep=0;resetWizValidation();loadSchema();newTask.source.type='db_field';
  showCreateTask=true;wizardStep=0;resetWizValidation();newTask.source.type='file_upload';
  showCreateTask=true;wizardStep=0;resetWizValidation();newTask.source.type='server_dir';
  tab='models';loadModels();
  tab='schedules';loadSchedules();
  tab='sys';sysTab='schedule';loadSchedData()
  taskFilter.config_id='';page=1;loadTasks();
  taskFilter.status='';loadTasks();
  taskFilter.status==='completed'?(taskFilter.status='',loadTasks()):(taskFilter.status='completed',loadTasks());

──────────────────────────────────────────────────
  style属性 原版独有 (10个)
──────────────────────────────────────────────────
  background:#fde68a;border-radius:2px;padding:1px 2px;
  background:linear-gradient(135deg,#f5fdf9 0%,#e6f9f0 50%,#d1f5e3 100%);box-shadow:0 8px 24px -4px rg
  background:linear-gradient(135deg,#f5fdfd 0%,#e6f9fa 50%,#d0f2f5 100%);box-shadow:0 8px 24px -4px rg
  background:linear-gradient(135deg,#fefafa 0%,#fef0f0 50%,#fdd5d5 100%);box-shadow:0 8px 24px -4px rg
  background:linear-gradient(135deg,#fffcf5 0%,#fef6e0 50%,#fde9b0 100%);box-shadow:0 8px 24px -4px rg
  background:linear-gradient(180deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa,#3b82f6) left/4px 100% no-
  border-radius:3px;position:relative;
  border-radius:6px;
  box-shadow:0 2px 8px rgba(0,0,0,.06);border-radius:12px;overflow:hidden;
  box-shadow:0 4px 14px rgba(79,110,247,.25);transition:all .2s;

──────────────────────────────────────────────────
  placeholder 原版独有
──────────────────────────────────────────────────
  'N'
  '搜索任务名称...'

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
  '
            '
  '&times;'
  '')+''
  ''+m+''
  ''+match+''
  '+ 新建任务'
  '// 无模型输出'
  '/g,'&gt;').replace(/\n/g,''
  '/g,'&gt;');sourceHighlight.value=before+''
  '/g,'&gt;');var after=text.slice(cur.idx+cur.len).replace(/&/g,'&amp;').replace(/'
  '0&&t.actual_concurrency'
  '= '
  '=0&&j'
  '=7?'#ef4444':(t.exec_settings&&t.exec_settings.priority||5)'
  '=d1&&d'
  'Cron'
  'maxX)maxX=n.x;if(n.y'
  'vb?costSortDir.value:va'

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