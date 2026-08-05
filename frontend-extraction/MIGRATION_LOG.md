# Extraction 前端 CDN→Vite 迁移记录

## 概述
将 `src/octoever/static/extraction.html`（2843行单文件CDN Vue3）迁移到 Vite + ES Modules + Pinia 架构，输出到 `src/octoever/static/extraction-dist/`。

- 开始：2026-08-05
- 版本：v0.24.1
- JS Bundle: ~448KB (gzip ~128KB)
- v0.24.1 修复：14个阻断Bug + 12个样式/功能缺口 + 八爪鱼动画三重修复 + DIFF审计工具

## 已迁移模块

| 模块 | 文件 | 状态 |
|------|------|------|
| App外壳+侧栏+系统设置Flyout | App.vue | ✅ |
| 任务中心(列表+详情+向导+预览) | TasksView.vue (~700行) | ✅ |
| 任务链(表格+创建抽屉) | DagView.vue | ✅ |
| 数据流编排(卡片列表) | DagFlowView.vue | ✅ |
| 定时任务(表格+统计卡片) | SchedulesView.vue | ✅ |
| 提取配置(表格+编辑弹窗+Popover) | ConfigsView.vue | ✅ |
| 模型配置(卡片+编辑弹窗) | ModelsView.vue | ✅ |
| 数据审校(树形列表+三栏预览+右键菜单) | ReviewDeskView.vue | ✅ |
| 系统设置(告警+成本+审核+调度+权限) | SettingsView.vue (~570行) | ✅ |
| 5个Pinia Store | stores/*.js | ✅ |

## 关键问题修复记录

### 构建/运行时
- **octopus 组件白屏**: 原版 CDN 用 `const` 声明全局组件，ES module 无法通过 `window.xxx` 访问，改用 `eval()` 桥接
- **icons 变量未声明**: ModelsView、DagFlowView 缺失 `const icons = window.Icons || {}`，导致 ReferenceError 白屏
- **重复函数定义**: TasksView 中 `connectSSE`/`openDetail` 因多次编辑产生重复定义，构建报错
- **函数单行过长**: `connectSSE` 超长单行导致 Vue SFC parser 报错，拆成多行

### 数据加载
- **任务列表翻页空**: 服务端分页返回10条，`paged` computed 又做本地 `slice()` 造成双重分页。修复：`paged` 直接返回 `list.value`
- **结果列表翻页空**: `loadDetail` 合并了任务详情+结果加载，翻页时重拉详情。拆成 `loadDetail`(只拉详情) + `loadResults`(只拉结果)
- **结果API返回格式**: 接口可能返回纯数组而非 `{results:[]}`，兜底 `j.results || (Array.isArray(j)?j:[])`
- **Pinia ref 响应式**: 直接赋值 `store.results = newArray` 可能不触发更新，改为 `length=0; push(...data)`

### UI/样式
- **sub-tab 导航无样式**: 原版通过侧栏 flyout 导航，Vite 加了顶栏 sub-tab，需补充 `.sub-tabs`/`.sub-tab` CSS
- **Flyout 不触发数据加载**: App.vue flyout 只设 `sysTab` 不调 `loadTab()`，加 `sysTabVersion` + `watch` 联动
- **图标 emoji→SVG 全量替换**: 按钮、标签、Tab、阶段条全部改用 `icons.xxx` SVG
- **日志终端无彩色**: `.log-INFO/WARN/ERROR/SUCCESS` CSS 类需要级别大写匹配，加 `.toUpperCase()`
- **结果表格缺列**: 补置信度列(绿/黄/红)+落库状态列(绿/灰点)+表头+分页
- **性能图表缺趋势**: 补 `chart-trend` 第三张耗时趋势折线图
- **失败记录Tab**: 简化列表→完整表格(序号/数据源/失败原因/原始输出/重试按钮+分页)
- **任务详情返回按钮**: 固定蓝色→根据状态动态着色(绿/红/蓝/橙/紫)
- **任务名双击编辑**: 补 `startEditTaskName`/`saveTaskName`
- **批量删除二次确认**: 补粉色确认态+选中计数+导出按钮
- **状态筛选不完整**: 补 paused/partial/cancelled 三种状态选项
- **进度条颜色**: partial→orange(warning), running→rainbow(running)
- **累计处理卡片**: 补「并发上限」行
- **任务列表分隔线**: 补灰色 `|` 颜色
- **定时任务**: 卡片模式→表格+统计卡片+可展开历史

### 功能
- **SSE实时进度**: 补 `connectSSE` EventSource + 断线3秒轮询回退
- **处理速度/ETA**: 补 `speedPerMin` + `etaText` computed
- **结果分页**: 补 `resTotal`/`resPage` 服务端分页+翻页UI
- **跨页全选**: 补 `selectAllResults` API遍历收集全部ID
- **DAG画布编辑器**: 节点面板+点击添加+拖拽移动+双击配置+输入/输出端口+连线拖拽创建+条件节点双输出+连线删除

## 待完善
- DAG画布：完整连线端口拖拽、自动保存、展开全屏、右键菜单
- DeskOctopus.init() 集成预览Modal审核按钮
- `histSearch` 输入框（不影响核心功能）
- 像素级CSS微调（需浏览器side-by-side对比）
