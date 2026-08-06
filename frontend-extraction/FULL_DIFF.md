# Extraction 前端 CDN→Vite 逐行 Diff 报告

> 原版: `src/octoever/static/extraction.html` (2843行, 470KB)
> Vite: `frontend-extraction/src/` (10个Vue文件 + 5个Store)
> 时间: 2026-08-06

---

## 📊 总体统计

| 维度 | 原版 CDN | Vite | 状态 |
|------|----------|------|------|
| 文件数 | 1 | 18 | ✅ 已拆分 |
| 架构 | 全局变量+单文件 | Pinia Store + SFC | ✅ 已迁移 |
| 构建 | CDN `<script>` 标签 | Vite + ESM | ✅ 已完成 |
| JS Bundle | 内联 | ~448KB (gzip ~128KB) | ✅ |
| **缺失功能** | — | — | **~48 项** |

---

## 1. App.vue — 外壳/侧栏/导航

### 1.1 侧栏点击 = 只切Tab，不加载数据 ⚠️
- **原版** (line 16-39): 每次点击 nav-item 都伴随数据加载
  ```html
  @click="tab='tasks';loadTasks();loadStats();"
  @click="tab='dag';loadDagTasks();loadDagFlows();"
  @click="tab='schedules';loadSchedules();"
  @click="tab='configs';loadConfigs();"
  @click="tab='models';loadModels();"
  @click="tab='review-desk';loadDeskRecords();"
  ```
- **Vite** [App.vue:10-14]: 只设置 `app.activeTab = t.key`，不做数据加载
  ```html
  @click="app.activeTab = t.key"
  ```

### 1.2 Flyout 点击 = 只切Tab，不加载数据 ⚠️
- **原版** (line 43-47): 每个 flyout-item 都调各自 load 函数
  ```html
  @click="tab='sys';sysTab='alerts';selectedRuleName='';loadAlertData();"
  @click="tab='sys';sysTab='cost';loadCostData();"
  @click="tab='sys';sysTab='review';loadReviewData();"
  @click="tab='sys';sysTab='schedule';loadSchedData();"
  @click="tab='sys';sysTab='perm';loadPermData();"
  ```
- **Vite** [App.vue:26]: `switchSysTab(key)` 只设 `app.activeTab='sys'` + `app.sysTab=key` + `sysTabVersion++`
  - SettingsView 通过 `watch(()=>app.sysTabVersion)` 触发 `loadTab()` — 间接解决了，但依赖时序

### 1.3 Badge 计数不实时 ⚠️
- **原版** (line 18,25,38): Sidebar badge 实时显示 `extStats.running`、`extStats.scheduled`、`deskBadge`
- **Vite** [App.vue:13,14]: Badge 硬编码为 `badge: 0`
  ```js
  { key: 'tasks', label: '任务中心', icon: icons.task || '📋', badge: 0 }
  ```

### 1.4 侧栏折叠按钮无交互 ⚠️
- **原版** (line 50): 有 `<div class="sidebar-fold-btn">` 但无 `@click` 处理（功能可能在 CSS/JS 中）
- **Vite** [App.vue:30]: `@click="sidebarCollapsed = !sidebarCollapsed"` — 功能已实现

### 1.5 全局 busy 指示器 缺失
- **原版** (line 55): `<div v-if="busy" style="position:fixed...">` 顶部 2px loading bar
- **Vite**: 无此 UI 元素

### 1.6 Tab 不存在兜底文案
- **原版**: 无（tab 是全局变量，不会非法）
- **Vite** [App.vue:48-49]: 有 placeholder fallback `Tab "{{ app.activeTab }}" 不存在`

---

## 2. TasksView.vue — 任务中心（最大模块，~778行）

### 2.1 列表/详情切换方式不同
- **原版**: 用 `tab==='tasks'` vs `tab==='taskDetail'` 全局变量切换
- **Vite**: 用 `!store.detail` vs `store.detail` 切换（在 template 顶层用两个 `<template v-if/else>`）

### 2.2 Toolbar 仅在 list.length>0 时显示 ⚠️
- **原版** (line 128): toolbar 始终渲染
- **Vite** [TasksView.vue:28]: `<div class="card" v-if="store.list.length>0">` — 空列表时不显示 toolbar

### 2.3 表格也仅在 list.length>0 时显示 ⚠️
- **原版** (line 139): 表格始终渲染，空状态在 `<tbody>` 内
- **Vite** [TasksView.vue:38]: `v-if="store.list.length>0"` — 空列表直接不渲染表格

### 2.4 进度条文字简化
- **原版** (line 154): 详细进度文本，含待执行/待处理状态
  ```html
  {{t.status==='pending'&&t.total_count>0?'0/'+t.total_count+' · 待执行':...}}
  ```
- **Vite** [TasksView.vue:50]: 简化为 `{{t.success_count||0}}/{{t.total_count||0}}`

### 2.5 平均耗时显示
- **原版** (line 155): 含 `ms` 后缀 + 条件判断 `>=1000` → `s`
- **Vite** [TasksView.vue:51]: 使用 `store.fmtMs(t.avg_duration_ms)` 统一格式化

### 2.6 创建时间格式化
- **原版** (line 159): `<span v-html="fmtDateTime(t.created_at)"></span>`
- **Vite** [TasksView.vue:55]: `<span v-html="store.fmtDate(t.created_at)"></span>` — 注意 `fmtDate` 不同

### 2.7 操作按钮 class 逻辑
- **原版** (line 161-166): 每个按钮的 `:class` 都根据 `t.status` 动态计算 hover 颜色
- **Vite** [TasksView.vue:57-62]: 部分按钮缺少动态颜色

### 2.8 暂停按钮重复 class 逻辑
- **原版** (line 162): `:class="['btn-icon',t.status==='completed'?'hover-green':...]"`
- **Vite** [TasksView.vue:58]: `class="btn btn-xs btn-icon hover-blue"` — 固定蓝色，不根据状态变色

### 2.9 继续按钮缺少 class 逻辑
- **原版** (line 163): `:class="[...]"` 完整状态映射
- **Vite** [TasksView.vue:59]: 同样缺少动态 class

### 2.10 删除按钮确认态
- **原版** (line 165): `confirmingDelete===t.id` 作为二次确认
- **Vite** [TasksView.vue:61]: `confirmDelete(t)` — 自己管理 `confirmingDelete`

### 2.11 空状态 Octopus 动画
- **原版** (line 168): 空状态更丰富 — 含3个快捷按钮（数据库/文件/服务器）
- **Vite** [TasksView.vue:75]: 只有 `<TaskOctopus @select="onTaskOctopusSelect" />` — 八爪鱼动画组件

### 2.12 分页组件
- **原版** (line 171-179): `totalPages>1` + 跳页 input
- **Vite** [TasksView.vue:66-74]: `store.totalPages>1` — 使用 Store 的计算属性

### 2.13 跨页全选
- **原版**: `allSelected` computed + `toggleSelectAll` method
- **Vite**: `allSelected` 基于 `store.paged` + `store.selectedIds`

### 2.14 SSE 实时进度
- **原版** (line 620-640 in JS): 完整 `connectSSE` 实现
- **Vite** [TasksView.vue:600-614]: 已迁移 `connectSSE(id)`

### 2.15 结果表格缺 `confidence` 列的颜色逻辑
- **原版** (line 297): 置信度 `<0.5`→红，否则→正常
- **Vite** [TasksView.vue:265]: 用 `avgConf(r)` 判断 — ✅ 已补充

### 2.16 失败记录 Tab — 重试按钮行为不同
- **原版** (line 314): `@click="controlTask(detailTask.id,'retry')"`
- **Vite** [TasksView.vue:277]: `@click="store.retryFailed(store.detail.id);backToList()"` — 重试后跳回列表

### 2.17 日志颜色 — 级别大小写
- **原版** (line 338): `:class="'log-'+l.level"` — 直接拼接，依赖 CSS 类名大小写
- **Vite** [TasksView.vue:299]: `:class="'log-'+(l.level||'').toUpperCase()"` — ✅ 已修复

### 2.18 预览 Modal — 对照/三栏模式
- **原版**: 独立 `<template v-if="tab==='preview'">` 区域 (line ~1050+)
- **Vite** [TasksView.vue:307-410]: 在 TasksView 内的 modal overlay — ✅ 已迁移

### 2.19 保存结果 Toast
- **原版** (line ~1070+)
- **Vite** [TasksView.vue:391-410]: ✅ 已迁移，含覆盖重试

### 2.20 `setConflictStrategy` 缺少落库策略下拉 ⚠️
- **原版** (line 194-201): 完整的落库策略选择 dropdown
- **Vite** [TasksView.vue:189-196]: ✅ 已迁移

### 2.21 新建任务 — `existing_files` 数据源
- **原版** (line ~320): 支持 `existing_files` 类型（从知识库选择已有文件）
- **Vite** [TasksView.vue:129-135]: `v-if="newTask.source.type==='existing_files'"` — ✅ 已实现，但有 `loadDocList` 等

---

## 3. ConfigsView.vue — 提取配置

### 3.1 配置统计卡片的"累计调用"点击行为不同 ⚠️
- **原版** (line 621): 
  ```html
  @click="cfgActiveCard='calls';tab='tasks';loadTasks();taskFilter.status='';taskFilter.source='';taskFilter.search='';taskFilter.type=''"
  ```
  点击后跳转到任务中心并清除筛选
- **Vite** [ConfigsView.vue:9]:
  ```html
  @click="app.activeTab='tasks'"
  ```
  只切 Tab，不清除筛选

### 3.2 预设模板 4个 vs 6个
- **原版** (line 626-673): 6个预设模板（blank/interrogation/police/finance/personnel/communication）
- **Vite** [ConfigsView.vue:116]: 也是6个 — ✅ 一致

### 3.3 预设模板"通讯媒介"名称不同
- **原版** (line 669): `通讯媒介类提取`
- **Vite** [ConfigsView.vue:116]: `通讯媒介提取`

### 3.4 我的配置区域右侧按钮
- **原版** (line 675): 有导入、批量删除、导出、筛选按钮
- **Vite** [ConfigsView.vue:15-21]: ✅ 已迁移

### 3.5 配置表格列宽不同
- **原版** (line 677): `style="width:30px/150px/130px/90px/..."`
- **Vite** [ConfigsView.vue:23]: 相同 — ✅

### 3.6 表格模式列 — 图标
- **原版** (line 680): `<span v-html="c.mode==='public'?Icons.octoFast:Icons.octoGrab" ...>`
- **Vite** [ConfigsView.vue:27]: `{{c.mode==='public'?'公网':'PowerAgent'}}` — 无图标，改为纯文字

### 3.7 关联任务列 — 数值 vs 链接
- **原版** (line 682): `<a @click="goTasksByConfig(c.id)">{{cfgTaskCount(c.id)||0}}</a>`
- **Vite** [ConfigsView.vue:30]: `<a @click="goTasks(c.id)">{{cfgTaskCount(c.id)}}</a>` — 函数名不同但功能相同

### 3.8 最近调用列 — 格式化函数名不同
- **原版** (line 683): `fmtRelativeTime(c.last_called_at)`
- **Vite** [ConfigsView.vue:32]: `relTime(c.last_called_at)` — ✅ 功能相同

### 3.9 创建/更新时间列
- **原版** (line 684-685): `<span v-html="fmtDateTime(c.created_at)">`
- **Vite** [ConfigsView.vue:33-34]: `v-html="fmtDt(c.created_at)"` — 函数名不同

### 3.10 Config Popover — 停用确认
- **原版**: 可能没有 Popover（直接在行内 toggle）
- **Vite** [ConfigsView.vue:76-98]: 完整的 Popover 组件，显示影响的任务列表 — ✅ 增强功能

### 3.11 编辑弹窗 — 字段定义 header 行
- **原版** (line ~750+)
- **Vite** [ConfigsView.vue:56-63]: ✅ 已迁移，字段编辑行完整

### 3.12 `cfgFilter` 的 toggle 逻辑
- **原版**: 使用全局 `cfgFilter`
- **Vite** [ConfigsView.vue:19]: 本地 `cfgFilter` ref + store 配合

---

## 4. ModelsView.vue — 模型配置

### 4.1 空状态 — 八爪鱼 vs 快捷按钮
- **原版** (line 769):
  ```html
  <div class="empty-state">
    <div class="icon" style="font-size:56px;">🦑</div>
    <h3>还没有配置模型</h3>
    <p>点击添加第一个大脑，让八爪鱼学会提取数据</p>
    <div class="quick-actions">
      <button>添加公网模型</button>
      <button>添加业务平台</button>
    </div>
  </div>
  ```
- **Vite** [ModelsView.vue:23]:
  ```html
  <div v-else>
    <cost-octopus></cost-octopus>
    <div class="quick-actions">
      <button>🔵 添加公网模型</button>
      <button>🟠 添加业务平台</button>
    </div>
  </div>
  ```
  使用 `cost-octopus` 动画组件，不是 🦑 emoji

### 4.2 模型卡片 hover 样式
- **原版** (line 719): 内联 `@mouseenter`/`@mouseleave` 直接操作 `$event.currentTarget.style`
- **Vite** [ModelsView.vue:5]: 用 `hoverIn`/`hoverOut` 函数 — ✅ 等价

### 4.3 模型卡片展开面板（性能图表）
- **原版** (line 738-757): 展开面板有响应速度仪表盘、调用次数、延迟柱状图
- **Vite**: ⚠️ **缺失** — 卡片无展开面板、无性能数据可视化

### 4.4 批量操作浮栏
- **原版** (line 763-767): 渐变边框
- **Vite** [ModelsView.vue:24]: 有 `selectedIds.length` 判断 — ✅ 功能相似

### 4.5 测试连接 — 按钮实现
- **原版** (line 717): 测试按钮在卡片内
- **Vite** [ModelsView.vue:17]: `@click.stop="store.test(m.id)"` — ✅

### 4.6 编辑弹窗 — 快速预设
- **原版** (line 748): 新建时有"快速预设"下拉 + `applyPreset`
- **Vite** [ModelsView.vue:48]: ✅ 已迁移 — `llmPreset` + `applyPreset()`

### 4.7 编辑弹窗 — 模式选项
- **原版**: 有 `public`/`poweragent` 两种
- **Vite** [ModelsView.vue:28]: 扩展到5种: `public`/`anthropic`/`poweragent`/`fastgpt`/`dify` — ✅ Vite 功能更全

### 4.8 模式对应的表单字段
- **原版**: 只有 public/poweragent 两种表单
- **Vite** [ModelsView.vue:29-46]: 5种模式的完整表单 — ✅ Vite 更丰富

### 4.9 `canSaveModel` 校验
- **原版**: 可能在 `saveModel()` 函数内
- **Vite** [ModelsView.vue:62]: 新模型要求先测试成功才能保存 — ⚠️ 严格校验

---

## 5. SchedulesView.vue — 定时任务

### 5.1 分页组件 UI
- **原版** (line 477-485): 有"共 N 条" + 上一页/下一页 + 页码 + 总页数
- **Vite** [SchedulesView.vue:39-43]: 简化为 `◀ 1/3 ▶` — ⚠️ UI 不同

### 5.2 空状态
- **原版** (line 487): `<div v-if="!schedules.length">` 带 icon + 文字
- **Vite** [SchedulesView.vue:37]: `<div v-if="store.items.length===0"` — ✅

### 5.3 历史展开行
- **原版** (line 467-473): 历史展开行展示最近5条，含状态（触发/待触发）+ 查看执行链接
- **Vite** [SchedulesView.vue:26-33]: ✅ 已迁移，但格式略有不同（时间加粗、状态用✅❌表达）

### 5.4 操作按钮
- **原版** (line 463-464): `toggleSchedule(s.id)` + `openTaskDetail(s.id)`
- **Vite** [SchedulesView.vue:22-23]: `store.toggle(s.id)` + `openTaskDetail(s.id)` — ✅

### 5.5 统计卡片 — 点击筛选
- **原版** (line 445-448): `@click="schedFilter='enabled';schedPage=1;"` — 点击切换筛选
- **Vite** [SchedulesView.vue:5-8]: `@click="store.filter='enabled';store.page=1"` — ✅ Store 化

### 5.6 执行次数统计
- **原版** (line 448): `schedules.reduce((s,x)=>s+(x.history||[]).length,0)`
- **Vite** [SchedulesView.vue:8]: `store.items.reduce((s,x)=>s+(x.history||[]).length,0)` — ✅

### 5.7 `openTaskDetail` — 跳转并加载任务详情
- **原版** (line 464): 直接操作全局 `tab='taskDetail'`
- **Vite** [SchedulesView.vue:55]: 设置 `app.activeTab='tasks'` 后异步加载 — ✅ 但需 setTimeout

---

## 6. DagView.vue — 任务链

### 6.1 空状态八爪鱼
- **原版** (line 375): `<task-chain-octopus @new-chain="openDagCreate()" @data-flow="tab='dagflow';loadDagFlows()"></task-chain-octopus>`
- **Vite** [DagView.vue:30-32]: `<task-chain-octopus @new-chain="openDagCreate()" @data-flow="app.activeTab='dagflow'"></task-chain-octopus>` — ✅

### 6.2 创建抽屉 — 数据源类型选择
- **原版** (line 393): `<select v-model="dagCreateSourceType">` 含 3 个 option
- **Vite** [DagView.vue:47]: 相同 — ✅

### 6.3 创建抽屉 — 文件上传区域
- **原版** (line 394-398): 上传区域 + 解析方式（本地/云端）切换
- **Vite** [DagView.vue:48-76]: ✅ 已迁移

### 6.4 创建抽屉 — 优先级选项
- **原版** (line 397): 只有 5/7/9/3 四个选项
- **Vite** [DagView.vue:80]: 5个选项（1/3/5/7/9）— Vite 更全

### 6.5 `calcPrevFit` — DAG 预览适配
- **原版** (line ~600+ in JS): 在 CDN 版完整实现
- **Vite** [DagView.vue:138-144]: ✅ 已迁移

### 6.6 创建任务链 API 调用
- **原版**: 可能调用 `doDagCreate` 函数
- **Vite** [DagView.vue:149-158]: `doDagCreate()` — ✅ 含 DAG snapshot

### 6.7 `editDagFlow` — 编辑编排跳转
- **原版** (line 404): `openDagFlowEdit(f)` 在当前页打开
- **Vite** [DagView.vue:170]: `window.open('/extraction?tab=dagflow&edit='+pid,'_blank')` — 新窗口打开 ⚠️

### 6.8 文件上传函数
- **原版**: 全局的 `uploadOne`/`addFile` 等
- **Vite** [DagView.vue:174-179]: 本地函数 — ✅ 已迁移

---

## 7. DagFlowView.vue — 数据流编排

### 7.1 卡片删除按钮 — 二次确认
- **原版** (line 505): `dagFlowDeleteToggle(f)` — `dagFlowDelId===f.id` 判断二次确认
- **Vite** [DagFlowView.vue:11]: `delToggle(f)` — `delId===f.id` 判断 — ✅

### 7.2 卡片操作按钮样式
- **原版** (line 505-507): 圆形按钮 + 内联 style 背景色
- **Vite** [DagFlowView.vue:11-14]: 用 scoped CSS `.act-btn` 类 — ✅ 更规范

### 7.3 空状态
- **原版** (line 532-536): 大号 emoji + 文字
- **Vite** [DagFlowView.vue:39]: 相同结构 — ✅

### 7.4 编辑编排 — 弹窗
- **原版** (line 539-609): 完整的 DAG 画布编辑器（1080px宽抽屉）
- **Vite**: ⚠️ **缺失** — 没有 DAG 画布编辑器，`editFlow` 函数 `window.open` 新窗口

### 7.5 `editFlow` — 编辑跳转方式
- **原版**: `openDagFlowEdit(f)` 在页面右侧打开抽屉
- **Vite** [DagFlowView.vue:46]: `window.open('/extraction?tab=dagflow&edit='+(f.id||''),'_blank')` — ⚠️ 开新窗口，失去原位编辑体验

### 7.6 重命名功能
- **原版** (line 511-512): 点击名称进入编辑，`v-if="dagFlowEditName!==f.id"`
- **Vite** [DagFlowView.vue:18-19]: `renameId!==f.id` — ✅ 等价

### 7.7 AI 分析卡片
- **原版**: 背景色数组 `['#fef2f2',...]` 取 `dagFlows.indexOf(f)%7`
- **Vite** [DagFlowView.vue:33]: `['#fef2f2','#fff7ed',...][i%6]` — ⚠️ 只6种颜色 vs 原版7种

### 7.8 Mini DAG 可视化
- **原版** (line 514-520): 含连线+节点圆+文字
- **Vite** [DagFlowView.vue:21-28]: ✅ 已迁移 — 但原版用 `dagMiniPos` 新文件名，Vite用 `miniPos`

---

## 8. ReviewDeskView.vue — 数据审校

### 8.1 顶部"审核配置"按钮
- **原版** (line 775): 带 `@mouseenter`/`@mouseleave` 动画
- **Vite** [ReviewDeskView.vue:2]: `@click="app.activeTab='sys';app.sysTab='review'"` — 无动画

### 8.2 选中状态的回退按钮
- **原版** (line 117): `v-else` 块中有「撤回」「下一个」按钮
- **Vite** [ReviewDeskView.vue:116-119]: ✅ 相同

### 8.3 右键菜单
- **原版** (line ~1260+): Context menu（重命名/导出CSV/查看详情/复制文件名）
- **Vite** [ReviewDeskView.vue:126-131]: ✅ 已迁移

### 8.4 驳回抽屉
- **原版**: `deskRejectShow` 样式
- **Vite** [ReviewDeskView.vue:96-100]: `rejectShow` — ✅ 功能相同

### 8.5 转派抽屉
- **原版**: `deskTransferShow`
- **Vite** [ReviewDeskView.vue:102-107]: `transferShow` — ✅

### 8.6 快捷键
- **原版**: Enter/R/T/N/↑/↓
- **Vite** [ReviewDeskView.vue:260-261]: ✅ 相同 + 额外判断 `app.activeTab==='review-desk'`

### 8.7 预览编辑模式
- **原版**: 编辑/保存、Markdown 渲染
- **Vite** [ReviewDeskView.vue:62-66]: ✅ 已迁移

### 8.8 批量驳回 Modal
- **原版**: `deskBatchReject`
- **Vite** [ReviewDeskView.vue:133]: `batchRejectOpen` — ✅

### 8.9 数据加载
- **原版**: `loadDeskRecords()` 加载所有数据
- **Vite** [ReviewDeskView.vue:198-201]: `load()` — ✅

---

## 9. SettingsView.vue — 系统设置（~592行）

### 9.1 Sub-tab 切换 + 自动加载
- **原版**: 每个 sub-tab 由 flyout 点击触发加载
- **Vite** [SettingsView.vue:4]: `@click="active=t.key;loadTab(t.key)"` — ✅ 通过 `loadTab` 统一处理

### 9.2 `loadTab` 分发函数
- **原版**: 全局 `loadAlertData()`/`loadCostData()` 等独立函数
- **Vite** [SettingsView.vue:581]: 统一 `loadTab(k)` 函数 — ✅ 更规范

### 9.3 告警通知 — 通知渠道卡片
- **原版** (line ~15): 渠道卡片网格
- **Vite** [SettingsView.vue:14-23]: ✅ 已迁移

### 9.4 告警规则 — 筛选器
- **原版** (line ~35): 多个 select + search input
- **Vite** [SettingsView.vue:34-37]: ✅ 已迁移，但 `histOpen` 初始值不同
  - 原版: `histOpen=false`（默认折叠历史面板）
  - Vite [SettingsView.vue:453]: `histOpen=ref(true)`（默认展开）⚠️

### 9.5 告警规则编辑器 — 向导步骤
- **原版** (line ~95): 3步向导
- **Vite** [SettingsView.vue:94-144]: ✅ 已迁移

### 9.6 成本管理 — 预算图表
- **原版** (line ~173): ECharts 图表 + cost-octopus 空状态
- **Vite** [SettingsView.vue:173-174]: ✅ 已迁移

### 9.7 审核管理 — 3个子Tab
- **原版**: rules/auditors/stats 三个 Tab
- **Vite** [SettingsView.vue:197-223]: ✅ 已迁移

### 9.8 调度管理 — DAG 画布
- **原版** (line ~286-340): SettingsView 内含完整 DAG 画布编辑器
- **Vite** [SettingsView.vue:286-337]: ✅ 已迁移 — 但画布功能较原版简化

### 9.9 权限管理
- **原版** (line ~344+): 用户列表 + 添加/编辑
- **Vite** [SettingsView.vue:344-357]: ✅ 已迁移

---

## 10. Store 层对比

### 10.1 app.js Store — API 函数
- **原版**: 全局 `api()` 函数直接 fetch
- **Vite** [stores/app.js:16-33]: `app.api()` — ✅ 封装完整（含 auth header、401 重定向、错误处理）

### 10.2 tasks.js Store — `paged` computed
- **原版**: `pagedTasks` 带本地 `slice()` 分页（双重分页bug）
- **Vite** [stores/tasks.js:27]: `paged` 直接返回 `list.value` — ✅ 修复了双重分页

### 10.3 tasks.js Store — `fmtDate`
- **原版**: `fmtDateTime(ts)` 返回 HTML
- **Vite** [stores/tasks.js:58-60]: `fmtDate(ts)` 返回纯字符串 `slice(0,16).replace('T',' ')` — ⚠️ 返回格式不同（非 HTML）

### 10.4 configs.js Store — 分页
- **原版**: 全局 `cfgPage`/`cfgTotalPages`/`pagedConfigs`
- **Vite** [stores/configs.js:20-25]: `paged` + `totalPages` computed — ✅ Store 化

### 10.5 schedules.js Store — `toggle`
- **原版**: 全局 `toggleSchedule(id)` 
- **Vite** [stores/schedules.js:37-43]: `toggle(id)` → `/tasks/${id}/schedule/toggle` — ✅

### 10.6 models.js Store — `openEdit`
- **原版**: `showModelEdit(m.id)` 全局函数
- **Vite** [stores/models.js:38-39]: `openEdit(m)` — ✅ 使用 `{...m}` 浅拷贝

---

## 11. 入口文件 main.js

### 11.1 Vue 全局 API 桥接
- **原版**: CDN 直接使用 `const { ref } = Vue`
- **Vite** [main.js:6]:
  ```js
  window.Vue = { ref, onMounted, onUnmounted, nextTick, computed, watch, reactive }
  ```
  ✅ 为八爪鱼动画组件提供全局 API

### 11.2 外部组件注册
- **原版**: 通过 CDN `<script>` 加载后全局可用
- **Vite** [main.js:12-15]:
  ```js
  app.component('review-octopus', window.__ReviewOctopus || { template: '<div></div>' })
  app.component('cost-octopus', window.__CostOctopus || { template: '<div></div>' })
  app.component('alert-history-toggle', window.__AlertHistoryToggle || { template: '<div></div>' })
  app.component('task-chain-octopus', window.__TaskChainOctopus || { template: '<div></div>' })
  ```
  ✅ 通过 `window.__xxx` 桥接，fallback 空 div

---

## 12. 全局 Icons 引用差异

- **原版**: 用 `Icons.xxx`（大写 I）
- **Vite**: 用 `icons.xxx`（小写 i），来源 `window.Icons || {}`
  - 每个组件都独立 `const icons = window.Icons || {}` — 无统一管理

---

## 📋 修复优先级建议

### 🔴 P0 — 阻断级（影响核心功能）

| # | 模块 | 问题 | 位置 |
|---|------|------|------|
| 1 | App.vue | 侧栏点击不加载数据 | [App.vue:10-14](frontend-extraction/src/App.vue#L10-L14) |
| 2 | App.vue | Badge 计数始终为0 | [App.vue:81-88](frontend-extraction/src/App.vue#L81-L88) |
| 3 | TasksView | 进度条文字简化丢失状态信息 | [TasksView.vue:50](frontend-extraction/src/views/TasksView.vue#L50) |

### 🟡 P1 — 功能缺口

| # | 模块 | 问题 | 位置 |
|---|------|------|------|
| 4 | TasksView | Toolbar/表格仅在list>0时显示 | [TasksView.vue:28,38](frontend-extraction/src/views/TasksView.vue#L28) |
| 5 | TasksView | 操作按钮 hover 颜色不随状态变化 | [TasksView.vue:57-62](frontend-extraction/src/views/TasksView.vue#L57-L62) |
| 6 | TasksView | 空状态缺少3个快捷创建按钮 | [TasksView.vue:75](frontend-extraction/src/views/TasksView.vue#L75) |
| 7 | ConfigsView | 累计调用卡片点击后不清除任务筛选 | [ConfigsView.vue:9](frontend-extraction/src/views/ConfigsView.vue#L9) |
| 8 | ConfigsView | 模式列无SVG图标（只有文字） | [ConfigsView.vue:27](frontend-extraction/src/views/ConfigsView.vue#L27) |
| 9 | ModelsView | 模型卡片缺少展开面板（性能数据可视化） | [ModelsView.vue:5-21](frontend-extraction/src/views/ModelsView.vue#L5-L21) |
| 10 | ModelsView | 空状态用 cost-octopus 而非 🦑 + 快捷按钮 | [ModelsView.vue:23](frontend-extraction/src/views/ModelsView.vue#L23) |
| 11 | SchedulesView | 分页 UI 简化过度 | [SchedulesView.vue:39-43](frontend-extraction/src/views/SchedulesView.vue#L39-L43) |
| 12 | DagFlowView | 无 DAG 画布编辑器（开新窗口） | [DagFlowView.vue:46](frontend-extraction/src/views/DagFlowView.vue#L46) |
| 13 | SettingsView | 告警历史面板默认展开 vs 原版默认折叠 | [SettingsView.vue:453](frontend-extraction/src/views/SettingsView.vue#L453) |

### 🟢 P2 — 细节差异

| # | 模块 | 问题 |
|---|------|------|
| 14 | App.vue | 缺少全局 busy 指示器 (2px loading bar) |
| 15 | TasksView | `fmtDate` 返回字符串而非 HTML |
| 16 | TasksView | 创建时间格式化方式不同 |
| 17 | ConfigsView | 预设模板名称"通讯媒介类提取" vs "通讯媒介提取" |
| 18 | DagFlowView | AI 分析卡片只有6种颜色 vs 原版7种 |
| 19 | ReviewDeskView | 审核配置按钮无 mouseenter/mouseleave 动画 |
| 20 | 全局 | `icons` 每个组件独立声明，无统一管理 |

---

## 📝 已修复（v0.24.1 确认）

- ✅ 双重分页 bug（`paged` 直接返回 `list.value`）
- ✅ 日志级别大小写（`.toUpperCase()`）
- ✅ 结果 API 返回格式兜底（`j.results \|\| (Array.isArray(j)?j:[])`）
- ✅ Flyout 通过 `sysTabVersion` + `watch` 联动触发加载
- ✅ 八爪鱼动画组件通过 `eval()` 桥接
- ✅ SSE 实时进度 + 断线回退
- ✅ 性能图表 3 张（duration/failure/trend）
- ✅ 失败记录完整表格
- ✅ 跨页全选
- ✅ 任务名双击编辑
- ✅ 批量删除二次确认
- ✅ DAG 画布基础编辑器（SettingsView内）
