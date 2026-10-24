# 版本存档 · v0.24 – v0.25

> 2026-10-24 由 21 份逐版本发布记录合并（按版本号顺排，正文逐字保留，标题降一级）。
> 阶段性的叙述版见上级目录 `docs/versions/0X-*.md`。


---

<!-- ⬇️ 原 docs/versions/archive/v0.24.0.md -->

## v0.24.0 — Extraction 前端 CDN→Vite 迁移

> 日期：2026-08-05

---

### 背景

`static/extraction.html`（2843行单文件 CDN Vue3）维护困难，本轮将其完整迁移到 Vite + ES Modules + Pinia 架构，输出到 `static/extraction-dist/`。CDN 版保留用于对照测试。

### 架构变更

| | CDN 原版 | Vite 版 |
|------|----------|---------|
| 文件数 | 1 个 HTML | 8 个 .vue + 5 个 store .js |
| 总行数 | 2843 | ~2500 |
| 架构 | 单文件 Options API | Vite + Composition API + Pinia |
| JS | 外部加载 `vue.global.prod.js` | npm `vue@3.5` 打包 |
| 构建 | 无 | `vite build` → ~430KB (gzip ~122KB) |

### 模块映射

| 模块 | CDN 行号 | Vite 文件 | 行数 | 
|------|---------|------|------|
| App外壳+侧栏 | 1-53 | App.vue | 111 |
| 任务中心(列表+详情+向导+预览) | 58-344, 1717-2087 | TasksView.vue | ~700 |
| 任务链 | 345-438 | DagView.vue | 141 |
| 数据流编排 | 491-611 | DagFlowView.vue | 71 |
| 定时任务 | 439-490 | SchedulesView.vue | 54 |
| 提取配置 | 612-709, 1821-1853 | ConfigsView.vue | 142 |
| 模型配置 | 710-772, 1854-1951 | ModelsView.vue | 65 |
| 数据审校 | 773-918 | ReviewDeskView.vue | 263 |
| 系统设置 | 919-1716 | SettingsView.vue | ~570 |
| API+状态 | 2098-2841 | stores/*.js | 367 |

### 关键问题修复

#### 构建/运行时
- **octopus 组件白屏**: CDN 用 `const` 声明全局组件，ES module 无法通过 `window.xxx` 访问 → `eval()` 桥接
- **icons 变量未声明**: ModelsView、DagFlowView 缺失 `const icons` → ReferenceError 白屏
- **双重分页**: 服务端返回分页数据，`paged` computed 又本地 slice → 翻页空数组
- **Pinia ref 响应式**: 直接赋值不触发更新 → `length=0; push(...data)` 原地更新
- **重复函数/单行过长**: 多次编辑产生重复定义 + Vue SFC parser 超长行限制

#### UI/样式
- **图标 emoji→SVG**: 按钮、标签、Tab、阶段条全量替换为 `icons.xxx`
- **sub-tab 导航**: 原版通过侧栏 flyout，Vite 顶栏需补 CSS
- **Flyout 不加载数据**: 加 `sysTabVersion` + `watch` 联动
- **日志终端**: 补 `log-INFO/WARN/ERROR/SUCCESS` 彩色级别 + `toUpperCase()` 匹配
- **结果表格**: 补置信度列(绿/黄/红) + 落库状态列 + 表头 + 分页
- **性能图表**: 2张→3张（+耗时趋势折线图）
- **失败记录**: 列表→完整表格 + 分页 + 重试按钮
- **定时任务**: 卡片→表格 + 统计卡片 + 可展开历史
- **模型配置**: 卡片样式对齐（渐变背景+状态灯动效+八爪鱼SVG）

#### 功能
- **SSE 实时进度**: EventSource + 断线 3 秒轮询回退
- **处理速度/ETA**: `speedPerMin` + `etaText` computed
- **结果分页**: 服务端翻页 + 跨页全选
- **批量操作**: 删除二次确认(粉色按钮) + 导出 + 选中计数
- **DAG 画布**: 节点面板 + 拖拽移动 + 端口连线 + 条件双输出
- **任务名编辑**: 双击 → inline input → Enter 保存

### 待完善
- DAG 画布：完整端口拖拽、自动保存、展开全屏、右键菜单
- DeskOctopus.init() 集成预览审核按钮
- 像素级 CSS 微调

### 变动统计

- 20 files changed, 1788 insertions(+), 351 deletions(-)
- 净增：+1437 行
- `static/extraction.html`：0 改动（保留 CDN 版）
- `static/extraction-dist/`：构建产物更新

---

<!-- ⬇️ 原 docs/versions/archive/v0.24.1.md -->

## v0.24.1 — Extraction 前端迁移修复

> 日期：2026-08-05

---

### 修复清单

#### 阻断性Bug

| 问题 | 根因 | 修复 |
|------|------|------|
| 任务详情打不开 | `store.resPage.value = 1` 对 Pinia 自动解包的 ref 无效（`1.value` 报错） | 改 `store.resPage = 1` |
| 翻页无数据 | `paged` computed 对已分页数据二次 slice | `paged` 直接返回 `list.value` |
| 翻页结果空 | `loadDetail` 合并了任务详情+结果加载，翻页时重拉详情 | 拆为 `loadDetail` + `loadResults` 独立函数 |
| 模型配置白屏 | ModelsView 缺 `const icons` 声明 | 补声明 |
| 数据流编排打不开 | DagFlowView 同上 | 补声明 |
| 八爪鱼动画全部不显示 | **三重原因**：<br>1. 经典脚本 `const` 声明 ES module 无法访问<br>2. `Vue` 全局不存在（Vite 打包后无 `window.Vue`）<br>3. Vite 默认 runtime-only 无模板编译器，组件 `template: '...'` 字符串无法编译 | 1. index.html 加桥接脚本挂 `window.__xxx`<br>2. main.js 设 `window.Vue = { ref, onMounted, ... }`<br>3. vite.config.js 启用完整 Vue（`vue.esm-bundler.js`） |

#### 图标/样式

| 问题 | 修复 |
|------|------|
| 按钮 SVG 与文字不对齐 | 统一 `display:inline-flex;align-items:center;gap:5px` |
| 批量删除无二次确认 | 加粉色确认态 + 选中计数 |
| 批量导出不触发下载 | `r.blob()` + `downloadBlob()` |
| 日志终端无彩色 | `.toUpperCase()` 匹配 CSS 级别类 |
| 性能图表缺第三张 | 补 `chart-trend` 耗时趋势折线 |

#### 功能

| 问题 | 修复 |
|------|------|
| 结果表格缺置信度+落库列 | 补 `avgConf()` + 落库状态点 |
| 结果分页 | 服务端分页 + `resTotal`/`resPage` |
| 跨页全选 | `selectAllResults` API 遍历 |
| 任务名双击编辑 | 补 `startEditTaskName`/`saveTaskName` |
| 返回按钮动态色 | 根据任务状态绿/红/蓝/橙/紫 |
| 详情5卡片布局 | 第4张 `pending_count`，第5张 2x2 四宫格 |
| 总进度条+星星 | 完成时 `progress_pct>=100` 弹出闪烁星 |
| ETA 预测 | `speedPerMin` + `etaText` |
| SSE 进度 | EventSource + 断线轮询回退 |
| 数据源4种 | 补 `existing_files` 已有文件集 |
| 向导字段映射 | `selectedConfigFields` 预览 |
| 预览Modal失败项跳转 | `hasFailedItem` + `jumpToFailed` |
| 预览Modal审核按钮 | `pendingReviewId` + `doReview` |
| 模型预设 | `applyPreset` DeepSeek/千问/GPT 等 |
| 模型保存校验 | `canSaveModel` |
| 删除/导出按钮 toast | 去掉了 batchDelete/batchExport 的提示 |
| DAG 画布 | 节点面板+拖拽+端口连线+条件双输出+连线删除 |

### DIFF 审计工具

新增 `scripts/diff_frontend.py`，12 维度自动化对比：
按钮数量、v-model、v-if、@click、style 属性、placeholder、API URL、函数定义、computed、文本节点、SVG 图标、ref 初始值

用法：`python3 scripts/diff_frontend.py <原版HTML> <Vite源码目录> [模块名]`

---

<!-- ⬇️ 原 docs/versions/archive/v0.24.2.md -->

## v0.24.2 — Extraction 前端迁移细节修复

> 日期：2026-08-06

---

### 修复总览

| 类别 | 数量 | 核心问题 |
|------|------|---------|
| 八爪鱼动画 | 4 | const 隔离 + Vue 全局缺失 + 模板编译器缺失 + 桥接失效 |
| CSS 布局 | 2 | 翻页被 overflow:hidden 裁剪 + SFC 包裹层缺 flex:1 |
| 功能补全 | 12 | 批量操作二次确认、结果分页、SSE 进度、模型预设、字段映射等 |
| SVG 图标 | 全量 | emoji→icons.xxx |
| DIFF 工具 | 1 | 自动化审计脚本 |
| 空状态动画 | 1 | 新建 TaskOctopus 组件 |

---

### 一、八爪鱼动画 —— 三重绑定全断

#### 是什么
`task-chain-octopus`、`review-octopus`、`cost-octopus`、`alert-history-toggle` 四个 CDN 动画组件全部不显示。

#### 为什么（三重根因）

**第一重：const 隔离**
CDN 经典脚本用 `const TaskChainOctopus = {...}` 声明。ES module 无法访问经典脚本的 `const` 全局变量。

- 踩坑路径：`window.TaskChainOctopus` → `undefined`
- 换 `typeof TaskChainOctopus` → ES module 作用域内也是 `undefined`
- 换 `eval('TaskChainOctopus')` → 同样取不到

**第二重：Vue 全局缺失**
组件内部写 `const { ref, onMounted } = Vue`，依赖 CDN 版的 `window.Vue`。Vite 打包后 `Vue` 全局不存在。

**第三重：模板编译器缺失**
组件用 `template: '...'` 字符串模板。Vite 默认 alias `vue` → runtime-only 构建，不含模板编译器。组件注册成功、setup 能跑，但 template 无法编译→渲染为空 div。

#### 怎么修的

1. `index.html` 加桥接脚本：经典脚本 `const` → 拷贝到 `window.__xxx`
2. `main.js` 设 `window.Vue = { ref, onMounted, ... }`
3. `vite.config.js` 改 `vue: 'vue/dist/vue.esm-bundler.js'` 启用完整 Vue

#### 后续改进
`TaskChainOctopus` 已改写为纯 SFC（`components/TaskChainOctopus.vue`），不依赖 CDN 桥接。

---

### 二、配置页翻页不可见 —— 六次方向错误的尝试

#### 是什么
提取配置列表有 12 条数据，翻页控件始终不显示。

#### 排查全过程（弯路记录）

| 轮次 | 尝试 | 结果 | 为什么错了 |
|------|------|------|-----------|
| 1 | 怀疑 `v-if="totalPages>1"` 条件不满足 | 去掉 v-if 仍不显示 | 不是条件问题 |
| 2 | 加 `flex-shrink:0` | 不显示 | flex 容器根本没给 pagination 分配空间 |
| 3 | 换 `position:sticky; bottom:0` | 不显示 | 父容器 `.card` 有 `overflow:hidden`，sticky 不生效 |
| 4 | 去掉卡片的 `overflow:hidden` | 不显示 | `.card` CSS 类自带 `overflow:hidden`，inline style 覆盖不了 |
| 5 | 把翻页移到卡片外面 | 不显示 | 移到外面后被 `.main`（`overflow:hidden`）裁掉 |
| 6 | `main-body` 加 `overflow-y:auto` | 滚不动 | 滚动了但没滚动空间 |

#### 真正根因
Vite SFC 比 CDN 多了一层 `<div class="configs-view">` 包裹——CDN 版 `<main class="main">` 直接包含 `main-body`，Vite 版是 `<main>` → `<configs-view>` → `<main-body>`。`configs-view` 只有 `display:flex; flex-direction:column`，缺 `flex:1`，导致整条 flex 链断了——`main-body` 的 `flex:1` 撑不起来，卡片占不满空间，翻页既不在卡片内也不在滚动区内。

#### 怎么修的
`configs-view` 加 `flex:1; min-height:0; overflow-y:auto`。

#### 教训
**所有带 `<style scoped>` 的 SFC 根 div，如果内部用了 `main-body`（flex:1），根 div 必须也设 `flex:1; min-height:0`，否则 flex 链断裂。**

---

### 三、功能补全清单

| 功能 | 原版有 | Vite 缺 | 修复 |
|------|--------|---------|------|
| 任务列表翻页 | 客户端 slice + 服务端 offset/limit | 本地二次 slice 导致空页 | `paged` 直接返回 `list.value` |
| 结果分页 | `resTotal` + `goResPage` | 一次加载 100 条无分页 | `loadResults()` + `resTotal` |
| 跨页全选 | `selectAllResults` API 遍历 | `toggleAllResults` 只选当前页 | API 分页收集全部 ID |
| SSE 实时进度 | EventSource + 断线轮询 | `setInterval` 每秒轮询 | `connectSSE` + `stopPoll` |
| 处理速度/ETA | `speedPerMin` + `etaText` | 未实现 | 补 computed |
| 批量删除二次确认 | 粉色按钮 + "确认删除 N" | 无二次确认 | 补 `confirmingBatch` 状态 |
| 批量导出 | `batchExport` + `downloadBlob` | 只调 API 不下载 | `r.blob()` + `downloadBlob()` |
| 模型保存校验 | `canSaveModel` | 无校验 | 补 computed |
| LLM 预设 | DeepSeek/千问/GPT 等预设 | 无 | `applyPreset` + 下拉选择器 |
| 字段映射预览 | `selectedConfigFields` | 无 | 补 computed + 向导 Step4 模板 |
| 预览跳失败项 | `hasFailedItem` + `jumpToFailed` | 无 | 补按钮 + computed |
| 预览审核按钮 | `pendingReviewId` + `doReview` | 无 | 补卡片 + API 调用 |
| 配置跳页输入 | `cfgJumpPage` | 无 | 补 input + `goCfgPage` |
| 筛选芯片 | `cfgHighlightId` | 无 | 补 chip + 清除按钮 |
| 数据源类型 | 3 种→4 种（缺 `existing_files`） | 补选项 + 模板 + 函数 |
| 任务名双击编辑 | `startEditTaskName` + `saveTaskName` | 纯展示 | 补 inline 编辑 |
| 返回按钮动态色 | 根据状态绿/红/蓝/橙/紫 | 固定蓝色 | 改为动态 computed |
| 进度条颜色 | partial→orange | partial 当 running 处理 | 加 warning 分支 |
| 日志终端彩色 | 黑底 + 级别色 | 白底纯文本 | `<div class="log-console">` + `.log-INFO/WARN/ERROR/SUCCESS` |
| 性能第三张图 | chart-trend | 只有 2 张 | 补趋势折线图 |
| 失败记录表 | 完整表格 + 分页 + 重试 | 简化列表 | 补表头 + 列 + 分页 |

---

### 四、DIFF 审计工具

新增 `scripts/diff_frontend.py`，12 维度：按钮数量、v-model、v-if、@click、style 属性、placeholder、API URL、函数、computed、文本节点、SVG 图标、ref 初始值。

用法：`python3 scripts/diff_frontend.py <原版> <Vite目录> [模块名]`

---

### 五、新增 TaskOctopus 空状态动画

`components/TaskOctopus.vue`：章鱼 + 对话气泡 + 三种提取方式卡片，用于任务中心无数据时展示。三个卡片点击后打开新建任务向导并切换到对应数据源类型。

### 六、变动统计

- 改动文件：15+
- JS Bundle：~450KB (gzip ~128KB)
- Tag：v0.24.2

---

<!-- ⬇️ 原 docs/versions/archive/v0.24.3.md -->

## v0.24.3 — Extraction 前端 CDN→Vite 迁移完善

> 日期: 2026-08-06
> 上一版本: v0.24.2

### 概述

在 v0.24.1/0.24.2 完成主体迁移的基础上，本轮通过逐行 Diff→修复→验证的方式，消除了 CDN 版与 Vite 版之间 **21 项差异**，覆盖数据加载、交互行为、视觉细节、以及全新的 DAG 画布编辑器迁移。

JS Bundle: 617KB (gzip 185KB)

---

### 修复清单

#### P0 — 阻断级 (3项)

| # | 文件 | 问题 | 修复 |
|---|------|------|------|
| 1 | App.vue | Sidebar Badge 硬编码为 0 | 接入 `taskStore.stats`，`onMounted` 预加载 + 30s 定时刷新 |
| 2 | TasksView.vue | 进度条文字过度简化 | 恢复完整状态文本（待执行/已完成/已失败/百分比），pending 进度条 100% |
| 3 | stores/tasks.js | `load()` 漏了 `config_id` 参数 | 补上 `if (filter.config_id) params.set('config_id', filter.config_id)` |

#### P1 — 功能缺口 (8项)

| # | 文件 | 问题 | 修复 |
|---|------|------|------|
| 4 | TasksView.vue | Toolbar/表格 `v-if="store.list.length>0"` 导致空数据时工具栏消失 | 改为 `v-if="store.total>0"` |
| 5 | TasksView.vue | 克隆按钮 hover 颜色固定紫色 | 改为根据任务状态动态着色 |
| 6 | ConfigsView.vue | 累计调用卡片点击后未清除任务筛选 | 新增 `goToTasksFromCalls()` 调用 `resetFilter()` |
| 7 | ConfigsView.vue | 模式列无 SVG 图标 | 恢复 `octoFast`/`octoGrab` SVG 图标 |
| 8 | ConfigsView.vue | 配置列表"模式"列无存在必要 | 删除该列 |
| 9 | ModelsView.vue | 模型卡片缺少性能展开面板 | 添加环形仪表盘 + 响应速度 + 调用次数 + 延迟柱状图 |
| 10 | SchedulesView.vue | 分页 UI 过度简化 | 对齐原版：共N条 + 上一页/页码/总页数/下一页 |
| 11 | DagFlowView.vue | 无 DAG 画布编辑器，编辑跳转系统设置 | **完整迁移 CDN 1080px 抽屉式 DAG 画布编辑器**（~300行模板 + ~200行 JS） |

#### P2 — 细节优化 (7项)

| # | 文件 | 问题 | 修复 |
|---|------|------|------|
| 12 | stores/app.js + App.vue | 缺少全局 busy 指示器 | `api()` 追踪 pending 计数，App.vue 顶部 2px loading bar |
| 13 | stores/tasks.js | `fmtDate` 返回纯字符串 | 改为返回 HTML 对齐原版（日期+时间分两行展示） |
| 14 | ConfigsView.vue | 预设模板名"通讯媒介提取" | 改为"通讯媒介类提取"对齐 CDN |
| 15 | DagFlowView.vue | AI 分析卡片 6 色 | 扩展为 7 色 |
| 16 | ReviewDeskView.vue | 审核配置按钮无 hover 动画 | 添加 `@mouseenter`/`@mouseleave` 浮起效果 |
| 17 | stores/app.js + 全部 9 视图 | 每个组件独立 `const icons = window.Icons\|\|{}` | 集中到 app store 的 `app.icons`，消除 8 处重复 |
| 18 | stores/tasks.js + ReviewDeskView.vue | `console.error` 调试语句 + `var` 泄漏 | 移除 + `var`→`let` |

#### 行为细节修复 (3项)

| # | 文件 | 问题 | 修复 |
|---|------|------|------|
| 19 | TasksView.vue | 断点续传按钮跳回列表 | 新增 `resumeFromCheckpoint()`，留在详情页刷新 + 重连 SSE |
| 20 | TasksView.vue | 详情页"重试失败"跳回列表 | 新增 `retryAndReload()`，留在详情页刷新 |
| 21 | TasksView.vue | 状态标签缺少 `failTip` tooltip | 新增 `failTip(t)` 函数，失败/部分完成显示错误详情 |

---

### DAG 画布编辑器迁移

这是本轮最大的单项工作。CDN 版 DagFlowView 只有卡片列表，点击编辑跳转到系统设置。现在拥有完整的 1080px 右侧抽屉编辑器：

**画布功能：**
- 左侧节点面板（输入输出/处理/高级三组，可折叠，支持点击添加 + 拖拽添加）
- 节点拖拽移动、滚轮缩放、Space+拖拽平移
- 端口拖拽创建连线（普通节点单输出，条件节点双输出：满足/不满足）
- 双击节点打开配置面板（task 可选 config/model，condition 设字段/阈值，vote/merge 选策略）
- 右键菜单（复制/删除/清空连线/居中视图）
- 帮助面板（节点说明 + 快捷键列表）
- 全屏模式
- 自动保存（800ms 防抖）
- 键盘快捷键（Delete/Ctrl+C/Escape/Space）

**卡片交互对齐 CDN：**
- 点击卡片 → 打开编辑器（不再是单独 ✏ 按钮）
- 点击名称 → 行内编辑，点击其他区域 → 自动保存退出
- 右上角 3 个 SVG 圆形按钮（删除/复制/导出），移除 emoji ✏ 按钮
- AI 分析按钮改为 SVG 紫色圆形，与其他按钮统一

**遇到的问题及解决：**
1. 节点数据丢失：`JSON.parse(JSON.stringify(f))` 在 Vue reactive 代理对象上丢字段 → 改用 `toRaw(f)` 再序列化
2. 临时连线不跟光标：`e.offsetX` 相对于触发事件的子元素而非画布 → 改用 `clientX - getBoundingClientRect().left`
3. 卡片底部间距过大：`.card` 类自带 `flex column` + `min-height` 导致多余空间堆积 → 去掉 class 用 inline style 自绘，`min-height: 200px`
4. 重复 style 属性导致构建失败：`:style` + `style` 同一元素 → 合并为单个 `:style`

---

### 构建产物

```
JS:  617.60 kB (gzip: 184.77 kB)
CSS:  11.21 kB (gzip:   2.89 kB)
```

---

<!-- ⬇️ 原 docs/versions/archive/v0.24.4.md -->

## v0.24.4 — DAG 画布编辑器完善 + 任务链行内详情

> 日期: 2026-08-07 ~ 2026-08-08
> 上一版本: v0.24.3

### 概述

在 v0.24.3 完成 DAG 画布编辑器基础迁移后，本轮聚焦：
1. DAG 节点体系重构（补全/合并/UI 升级）
2. 任务链行内详情（DagView 独立详情页）
3. 卡片交互打磨
4. 两个线上 Bug 定位与修复

JS Bundle: 635KB (gzip 190KB)

---

### DAG 节点体系重构

#### 节点面板 (9 种 → 10 种)

```
输入/输出  → start 数据起始, end 结果输出
处理节点  → task LLM提取, condition 条件分流
流程控制  → split 数据分流, vote 模型投票, merge 分支合并
外部集成  → http HTTP请求, transform 模板转换
```

| 变更 | 说明 |
|------|------|
| + http | HTTP请求节点，支持 URL/方法/Headers/Body 模板配置 |
| + transform | 模板转换节点，支持 `{{field}}` 取值、if 条件、管道过滤器 |
| - retry | 重试逻辑合并到 LLM提取节点内部（内聚优于分散） |
| end 重命名 | "数据落库" → "结果输出"，语义不再绑定落库 |

#### end 节点输出策略

```
输出方式: 落库 / 文件导出 / HTTP回调 / 仅展示
  ├─ 落库 → 目标表名 + 冲突处理(跳过/覆盖/追加)
  ├─ 文件导出 → 格式(CSV/JSON/Excel) + 文件名模板
  ├─ HTTP回调 → 回调地址 + 请求方法(POST/GET)
  └─ 仅展示 → 无额外配置
```

#### LLM提取 节点配置升级

双击 task 节点，配置面板新增重试与降级字段：

```
提取配置 + 模型 + 重试次数 + 重试间隔(s) + 降级模型
```

#### 输出策略补全

| 节点 | 之前 | 之后 |
|------|------|------|
| vote | 最高置信度、多数一致 | + 加权投票、全票通过 |
| merge | Union去重、优先级覆盖 | + 取首个非空、数组拼接 |

#### DAG 校验升级

- 不再强制要求 end 节点（输出方式可选仅展示）
- 改为连通性检查：每条边两端节点存在、非起始节点至少连一条线
- 保存时校验不通过 → 底部红色错误横幅

#### 配置面板 UI 升级

```
之前 (260px, 白底+彩色边框):
┌──────────────────────┐
│ LLM提取          ✕   │
│ 提取配置 [v]         │
│ 模型     [v]         │
└──────────────────────┘

现在 (280px, 彩色Header):
┌──────────────────────────┐
│ ⚙ LLM提取             ✕  │ ← 彩色header
├──────────────────────────┤
│ 提取配置                  │ ← label 在控件上方
│ [选择配置...        ▼]   │
│ 模型                      │
│ [选择模型...        ▼]   │
│ ───────────────────────  │
│ 6 个提取字段              │ ← 分隔线 + accent 色
└──────────────────────────┘
```

---

### 任务链行内详情

DagView 列表点击任务链 → 展开行内详情，不再跳转 TasksView：

```
← 返回   任务名称  [状态]  🟢实时  [暂停/继续/取消/重试]

总数  成功  失败  待处理  单条平均/总耗时
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
执行进度 ████████░░ 80%
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[结果] [失败记录] [日志]
 序号  数据源  提取结果  置信度  耗时
```

- SSE 实时进度推送 + 断线 3s 轮询回退
- 结果/失败记录分页
- 状态动态着色返回按钮

---

### 卡片交互打磨

| 改动 | 说明 |
|------|------|
| 卡片点击 → 打开编辑器 | 去除单独 ✏ 按钮，整卡即入口 |
| 右上角 3 个 SVG 按钮 | 删(红)/复(蓝)/导(绿)，圆形24×24 |
| 点击标题 → 行内编辑 | `@click.stop` 冒泡，`@blur` 自动保存 |
| 点击其他区域 → 退出编辑+保存 | `cardClick` 智能判断 |
| 卡片列宽 320-360px | 对齐 CDN |
| AI 按钮 SVG 紫色圆形 | 统一右上角按钮风格 |
| 名称 16px/700 | 字号加大 |
| 标题→SVG 14px 间距 | -- |

---

### Bug 复盘

#### Bug 1: `setTimeout is not a function`

**现象**：鼠标移到边缘连线上时白屏报错

**根因**：Vue SFC 模板中直接写 `setTimeout`，编译器无法将其解析为全局函数，而是尝试通过组件上下文访问 → `undefined`

**涉及位置**：
- SVG 边线 `@mouseleave="dagHoverTimer=setTimeout(...)"`
- 删除按钮 `@mouseleave="dagHoverTimer=setTimeout(...)"`

**修复**：所有 `setTimeout`/`clearTimeout` 从模板移入 script 方法 (`edgeHoverIn`/`edgeHoverOut`/`edgeDelClick`)，模板只调用方法名。

**教训**：Vue 模板中不能直接使用浏览器全局 API（`setTimeout`/`setInterval`/`fetch` 等），需要通过 script 方法间接调用。

#### Bug 2: `Cannot read properties of undefined (reading 'length')`

**现象**：双击 LLM提取 节点打开配置面板时报错

**根因**：`getNodeConfigFields` 的 task 分支中，`configs.value` 和 `models.value` 在特定渲染周期内短暂处于未就绪状态（`openEditor` 异步加载数据后才赋值，但双击节点时可能未完成），返回 `undefined`。后续 `.fields.length` 访问 undefined 直接报错。

**修复**：
```js
// 之前
configs.value.find(...)
(models.value || []).map(...)

// 之后
const cfs = configs.value || []
const mds = models.value || []
if (!n) return { note: '', fields: [] }
const t = n.type || ''
```

**教训**：模板中调用的函数必须在所有执行路径上返回合法结构，关键取值处加 `||[]` / `||''` 兜底。

#### Bug 3: `const models` TDZ 遮蔽

**现象**：构建后在编辑器中报 `ReferenceError: Cannot access 'q' before initialization`

**根因**：`getNodeConfigFields` 的 task 分支内写了 `const models = (models.value||[]).map(...)`，块级 `const models` 在整个块作用域内遮蔽了外层 `const models = ref([])`，包括初始化表达式的右侧——造成 Temporal Dead Zone 访问。

**修复**：`const models` → `const modelOpts`，不再与外层变量同名。

**教训**：函数内部局部变量绝不能与外层 ref/reactive 同名，JS 的 TDZ 规则下初始化表达式右侧也被新声明遮蔽。

---

### 文件变更

| 文件 | 变更 |
|------|------|
| DagFlowView.vue | DAG 编辑器全部逻辑：节点面板、画布交互、配置面板、校验、保存 |
| DagView.vue | 任务链行内详情：结果/失败/日志 Tab、SSE、控制按钮 |
| stores/app.js | `busy` 计数器 + `icons` 集中管理 |
| stores/tasks.js | `config_id` 参数 + `fmtDate` HTML 格式 |
| App.vue | Badge 响应式 + busy 指示器 |
| TasksView.vue | 进度条/按钮/断点续传修复 |
| ConfigsView.vue | 模式列删除 + 图标 + 累计调用筛选 |
| ModelsView.vue | 性能展开面板 |
| SchedulesView.vue | 分页 UI 对齐 |
| ReviewDeskView.vue | 按钮动画 |
| DagFlowView cards | 标题/SVG 间距、字号、列宽微调 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.24.5.md -->

## v0.24.5 — Octopus动画优化 + DAG面板升级 + Bug修复

> 日期: 2026-08-08
> 上一版本: v0.24.4

### 概述

本轮聚焦三个方向：八爪鱼入口动画打磨、DAG编辑器节点面板+帮助文档升级、以及筛选栏消失/打字机延迟等交互Bug修复。

---

### 八爪鱼动画优化 (TaskOctopus)

#### 交互修复
- 卡片点击参数传递修复：`@click="onCardClick"` → `@click="onCardClick(card)"`，解决点击卡片无法打开向导的问题
- 退出向导后打字机不再重启：去掉 `onCardClick` 和 `onCardLeave` 中的 `restoreIdle()` 调用，动画持续运行不中断
- 去掉 `isExiting` 退出动画状态：点击卡片直接 emit，向导 overlay 盖在上面，关闭即露出来，零延迟
- 三种卡片与数据源类型正确映射：database→db_field, file→file_upload, server→server_dir

#### 空状态展示逻辑重构
- 新增 `hasData` / `hasChainData` 标志位，只升不降
- 无数据：统计卡片 + 八爪鱼动画（筛选栏+表格隐藏）
- 有数据：统计卡片 + 筛选栏 + 表格（八爪鱼隐藏）
- 筛选到空结果 → 筛选栏仍固定在屏幕上，可随时切换回有数据状态
- 任务中心和任务链两个页面统一采用此逻辑

---

### DAG编辑器增强

#### 节点面板
- 面板整体放大 1.5 倍：字号 10→13px，图标 12→16px，组标题 9→12px
- 节点分组改为 4 组：输入/输出、处理节点、流程控制、外部集成
- 面板圆角 6→8px，间距加大更易操作

#### 帮助面板（右下角 ? 按钮）
- 面板宽度 320→340px，max-height 360→420px
- 新增 sticky header，滚动时固定
- 节点说明补全配置能力描述（LLM提取的重试+降级、结果输出的四种策略、HTTP请求的参数模板等）
- 快捷键从 9 条扩到 12 条：补充拖拽节点、连线中点删除、面板拖拽添加等

#### Space+拖拽平移画布
- 新增 `dagCanvasMouseDown` 画布背景 mousedown 处理
- `dagMouseMove` 新增平移模式：更新 `dagPanX`/`dagPanY`
- `dagMouseUp` 和 `onKeyUp` 停止平移
- 修复前 Holding Space → 光标变 grab 但拖拽无效

#### 配置面板 UI
- 新增彩色 header（节点颜色填充 + 白色文字 + 节点图标）
- 280px 宽度 + 圆角卡片 + 阴影
- 每个字段独立一行：label 在控件上方，select/input 全宽
- 底部 note 用 accent 色 + 分隔线

---

### 其他 Bug 修复

- **筛选栏消失** — `v-if="store.total>0"` 在筛选无结果时灭掉工具栏。改用 `hasData` 标志位（只升不降），筛选到空不影响工具栏显示
- **打字机延迟** — `onCardClick` 和 `onCardLeave` 中调用 `restoreIdle()` 重启打字机，导致退出向导后半秒白屏。去掉重启逻辑
- **任务链筛选栏缺失** — DagView 新增状态筛选 + 名称搜索 + 计数显示
- **任务链空状态同时显示表格+动画** — 表格 `v-if` 改为 `hasChainData`，与动画互斥

---

### 文件变更

| 文件 | 变更 |
|------|------|
| TaskOctopus.vue | 动画交互修复：参数传递、退出态、打字机延迟 |
| TasksView.vue | 空状态逻辑重构：hasData 标志位 |
| DagView.vue | 任务链筛选栏 + hasChainData + 行内详情 |
| DagFlowView.vue | 节点面板放大 + 帮助文档更新 + Space平移 + 配置面板UI |
| stores/tasks.js | hasData 标志位 + config_id 参数修复 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.24.6.md -->

## v0.24.6 — 任务中心与任务链数据分流

> 日期: 2026-08-08
> 上一版本: v0.24.5

### 概述

实现任务中心与任务链的数据分流：普通任务只展示在任务中心，链任务只展示在任务链。改为后端过滤，保证分页精确。

---

### 需求

- 任务中心 → 只展示普通任务（无 `policy_id`）
- 任务链 → 只展示链任务（有 `policy_id`）
- 拒绝前端过滤（会导致分页缩水），必须后端过滤

### 实现

#### 前端

**任务中心** `stores/tasks.js` — `load()` 查询加 `exclude_type=chain`：
```js
params.set('exclude_type', 'chain')
```

**任务链** `views/DagView.vue` — `loadAll()` 查询 `?type=chain`：
```js
const r = await app.api('/api/v1/extraction/tasks?limit=200&type=chain')
```

#### 后端

**`routes_extraction_task.py`** — 新增 `exclude_type` 参数 + 过滤逻辑：
```python
exclude_type: str = Query("", description="排除类型: chain")

if exclude_type == "chain":
    all_tasks = [t for t in all_tasks if not t.exec_settings.get("policy_id")]
```

**`store.py`** — `list_tasks` 修复：`type=chain` 时跳过 `schedule_type` 过滤：
```python
if task_type and task_type != "chain":   # ← 加了 "and task_type != 'chain'"
    tasks = [t for t in tasks if t.exec_settings.get("schedule_type", "once") == task_type]
```

---

### Bug 复盘

#### Bug 1：任务链新建后查询不到

**现象**：DagView `loadAll` 用 `?type=chain` 查，即使刚建完链任务也返回空

**根因**：`store.list_tasks(task_type="chain")` 把 `type` 参数当成 `schedule_type` 去匹配 `exec_settings.schedule_type == "chain"`。链任务没有 `schedule_type` 字段，全部被过滤掉。

**修复**：`store.py` 加 `and task_type != "chain"`，让 API 层的 `type == "chain"` 检查（基于 `policy_id`）来筛选。

#### Bug 2：任务中心仍然显示链任务

**现象**：后端加了 `exclude_type=chain` 后，任务中心仍能看到链任务

**根因**：Python 缩进错误。`if exclude_type == "chain"` 被嵌套在 `if type == "chain"` 代码块内（多缩进 4 格）。任务中心请求没有 `type` 参数，所以外层 `if type == "chain"` 为 false，内层 `exclude_type` 永远不会执行。

**修复**：`exclude_type` 检查与 `type` 检查平级。

**教训**：sed 编辑 Python 文件时注意缩进，很容易在不该缩进的地方多加空格。

---

### 分流逻辑总览

```
创建:
  任务中心 POST → exec_settings 无 policy_id
  任务链 POST   → exec_settings 有 policy_id + dag_snapshot

查询:
  任务中心 GET → ?exclude_type=chain  → 后端返回无 policy_id 的任务
  任务链 GET   → ?type=chain          → 后端返回有 policy_id 的任务
```

---

<!-- ⬇️ 原 docs/versions/archive/v0.24.7.md -->

## v0.24.7 — DAG后端逻辑补全 + 实时进度 + 节点后端实现

> 日期: 2026-08-08
> 上一版本: v0.24.6

### 概述

本轮聚焦 DAG 引擎后端逻辑补全：新增 split/http/transform 三个节点的后端实现，补全 vote/merge 策略，重构 task 节点重试与降级逻辑，实现逐条实时进度推送。

---

### DAG 引擎后端补全

#### 新增节点实现

| 节点 | 方法 | 逻辑 |
|------|------|------|
| **split** | `_exec_split` | 透传上游数据到所有下游 |
| **http** | `_exec_http` | 调用外部 API，支持 `{{field}}` 模板替换，结果写入 `_http_response` |
| **transform** | `_exec_transform` | JSON 模板映射 `{"target":"{{source}}"}` |

#### 策略补全

| 节点 | 之前 | 之后 |
|------|------|------|
| **vote** | 仅 highest_confidence | + majority(多数一致) / weighted(加权) / unanimous(全票) |
| **merge** | 仅 union | + priority(优先级覆盖) / first(首个非空) / concat(数组拼接) |

#### 重试机制重构

```
之前: DAG 外层循环 + _extract_one 内部默认3次重试 → 双重叠加，最多9次
之后: DAG 把 max_retries/retry_interval 透传给 _extract_one，DAG 只额外做降级模型切换
```

#### 实时进度

**问题**：进度只按节点数粗算（3节点=33/66/100%），task 节点批量处理 50 条数据时长时间卡在一个百分比。

**修复**：
- `_exec_task` 逐条处理时实时更新 `progress_pct`、`avg_duration_ms`
- 每处理一条就 `store.update_task()` 写入内存
- SSE 每 2s 推送给前端，进度条和平均耗时实时可见

**计数分离**：
- `_exec_task` → 更新进度（`progress_pct`、`avg_duration_ms`）
- `_exec_end` → 判定最终结果（`success_count`、`failed_count`）

#### SSE 列表推送修复

**问题**：SSE 只推 `status == "running"` 的任务，任务完成后 status 变 `completed`，前端收到最后一次进度就卡住。

**修复**：
- SSE 推送所有链任务（不限制 running）
- 完成后推送 `done` 信号
- 前端收到新 done ID 后 `loadAll()` 整表刷新

#### end 节点 output_mode 支持

**问题**：前端选了"仅展示"，后端仍然落库。

**修复**：`_exec_end` 读取 `node["output_mode"]`：
- `save_to_db` → 落库
- `display_only` → 仅写结果存储（前端展示用）
- `export_file` / `http_callback` → 预留日志

#### 平均耗时计算

**问题**：DAG 任务完成后 `avg_duration_ms` 始终为 0。

**修复**：`engine.py` 在 DAG 执行完成后计算 `total_duration_ms / total_done`。

---

### 文件变更

| 文件 | 变更 |
|------|------|
| dag_engine.py | +3 节点实现 + 策略补全 + 重试重构 + 实时进度 |
| engine.py | DAG 完成时计算 avg_duration_ms |
| routes_extraction_task.py | SSE 列表端点 + 路由排序修复 + done 信号 |
| DagView.vue | SSE 列表接入 + done 信号 reload |

---

<!-- ⬇️ 原 docs/versions/archive/v0.24.8.md -->

## v0.24.8 — 模型配置编辑弹窗重设计 + 多项优化

> 日期: 2026-08-08
> 上一版本: v0.24.7

### 概述

本轮重点：模型配置编辑弹窗 UI 对齐 CDN 版（分板块、彩色渐变、Temperature 拖拽条+章鱼动作），同时修了模型卡片交互、测试状态本地更新、Dify 变量映射、调用次数日期归零等多项细节。

---

### 模型配置编辑弹窗重设计

#### 布局对齐 CDN

```
┌─ 彩色渐变 Header ─────────────────────────────┐
│ 🐙 编辑大模型配置                          ✕   │
├───────────────────────────────────────────────┤
│ 🔗 连接配置 (蓝色左边框 #3b82f6 + #fafbfc 背景) │
│   名称 · 模式                                   │
│   模式专属字段（Base URL/API Key 等）             │
│   ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─            │
│   ✅ 通过 · 350ms          [⚡ 测试连接]         │
├───────────────────────────────────────────────┤
│ ⚙ 模型参数 (紫色左边框 #8b5cf6 + #f3f4f6 背景)  │
│   模型名称 · 超时(s)                             │
│   随机性 · Temperature       [0.1]              │
│   ▓▓▓▓▓▓▓░░░░░░░░░░  🦑 拖拽条                  │
│   精确·稳定              创意·发散              │
│   较低值输出更确定，较高值更有创造性              │
│   Max Tokens                                    │
│   建议 ≤ 8192                                   │
├───────────────────────────────────────────────┤
│ 取消          [🌈 彩虹渐变 保存修改 / 接入大脑]   │
└───────────────────────────────────────────────┘
```

#### Temperature 拖拽章鱼

- 渐变色拖拽条（蓝→紫）
- 🦑 章鱼 SVG 随温度值左右滑动 + 旋转（值越大转得越多）
- 温度 < 1 蓝色，≥ 1 紫色
- 等宽字体数值显示
- 底部提示文字

#### 测试连接改进

- 闪电 SVG 替代 emoji 图标
- 蓝色边框对齐连接配置区左边栏
- 按钮右对齐在连接配置区右下角
- 测试中显示旋转小圈圈 + "⏳ 连接中"
- 测试结果 3 秒后自动消失
- 测试成功后立即更新卡片数据（`last_test_ok` + `last_test_msg`），无需等 DB 刷新
- 保存时不再全量 `load()` 覆盖测试结果：现有模型用 `Object.assign` 增量更新，新建模型才 `load()`

#### Dify Inputs 变量映射

- 新增 Inputs 变量映射区域
- 默认一行 `input` → `{{content}}`
- 支持增删变量行
- 保存时自动序列化为 `dify_inputs` JSON

#### 模型卡片微调

- 删除按钮移除
- 测试闪电图标移至卡片右上角（纯 SVG，无边框）
- hover 变蓝，测试中半透明不可点
- 测试结果文字 3 秒自动消失
- 按钮状态文字："连接中"（非"测试中"）

---

### 其他修复

#### 调用次数日期归零

**问题**：模型昨天被调用 10 次，今天没被调用，`today_call_count` 仍显示 10。

**根因**：`increment_model_call_count` 只在模型被调用时才检查日期并重置。没有每日零点自动归零。

**修复**：`list_models` API 返回时，如果 `call_count_date ≠ 今天`，`today_call_count` 置 0。

#### 任务链复制

复制链任务不再直接 POST 执行，改为打开创建抽屉，预填原任务配置，用户确认后再创建。

#### 任务链创建 toast 移除

新建链任务不再弹 toast 提示，创建后静默刷新列表。

---

### 文件变更

| 文件 | 变更 |
|------|------|
| ModelsView.vue | 编辑弹窗重设计 + 卡片交互 + Dify inputs + Temperature 章鱼 |
| stores/models.js | 测试状态本地更新 + 保存增量 + 调用计数 |
| stores/app.js | API `_silent` 静默模式 |
| DagView.vue | 链任务复制预填 + toast 移除 + 1.5s 静默轮询 |
| routes_extraction_model.py | `today_call_count` 日期归零 |
| index.html | 移除 CDN marked 外链 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.24.9.md -->

## v0.24.9 — 审校面板修复 + 调用次数归零 + 级联删除

> 日期: 2026-08-08
> 上一版本: v0.24.8

### 概述

修复数据审校面板的任务名显示（懒加载真实名称），实现任务删除时级联清理审核记录，修复模型调用次数跨天不归零的问题。

---

### 数据审校面板

#### 任务名懒加载

**问题**：文件夹名只显示 `task_id` 前 8 位哈希

**修复**：`taskName(tid)` 首次调用时异步请求任务 API，拿到真实名称后自动刷新树节点。之后走缓存秒出。任务已删除的标记为 `[已删除]`。

#### 孤儿数据检测

**问题**：任务删除后审核记录还在，页面报大量 404

**修复**：`checkOrphans()` 在加载时遍历所有记录去重 task_id，逐个 GET 检查任务是否存在，404 的自动标为 `[已删除]`。

### 级联删除

**后端**：
- `review/store.py` — 新增 `delete_record()` 和 `delete_records_by_task()`
- `extraction/store.py` — `delete_task()` 末尾调用级联删除
- `routes_review.py` — 新增 `DELETE /records/{record_id}` 接口

删任务 → 删结果文件 → 清审核记录，一条链完成。

### 模型调用次数日期归零

**问题**：`increment_model_call_count` 只在调用时才检查日期并重置，零点不自归零。

**修复**：`list_models` API 返回时，如果 `call_count_date ≠ 今天`，`today_call_count` 置 0。

---

### 文件变更

| 文件 | 变更 |
|------|------|
| ReviewDeskView.vue | 任务名懒加载 + 孤儿检测 + 级联清理 |
| routes_review.py | DELETE 接口 + 路由修复 |
| review/store.py | delete_record + delete_records_by_task |
| extraction/store.py | delete_task 级联 |
| routes_extraction_model.py | today_call_count 日期归零 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.24.10.md -->

## v0.24.10 — 侧栏 Badge + 审校面板完善 + 系统设置优化 + Loading 延迟

> 日期: 2026-08-09
> 上一版本: v0.24.9

### 概述

侧栏 Badge 补全彩色计数、审校面板图标/拖拽/驳回优化、系统设置子 tab 标题统一、loading bar 200ms 延迟防闪烁。

---

### 侧栏 Badge

- **任务中心** — 显示运行中任务数（蓝色 `#3b82f6`）
- **任务链** — 显示运行中链任务数（青色 `#06b6d4`）
- **定时任务** — 显示已调度任务数（橙色 `#f59e0b`）
- **数据审校** — 显示待审核数（红色 `#ef4444`）
- 数据流编排图标改为 `share` SVG（和任务链区分）
- Badge 文字统一白色，通过 `margin-left:auto` 推到右侧
- flyout 菜单 JS 定位到侧栏右侧，不再覆盖侧栏内容

### 审校面板

- 三栏图标换 SVG（`database`/`robot`/`file`/`json`）
- 分栏间隔线支持拖拽调整宽度
- 驳回/转派抽屉限制宽度（`position:relative` 父容器），不跨到左侧列表
- 驳回 textarea hover 变红边框 + placeholder 改为"请填写驳回意见，便于后续复核溯源（选填）"
- 编辑按钮加 SVG 图标（`edit`/`save`）
- 右上角从配置名改为文件名（`docName`）
- 展开条件去掉 `pendingCount>0` 限制，已通过/已驳回也可查看
- 已驳回项显示红色驳回原因

### 系统设置

- 去掉顶部"系统设置"固定标题，各子 tab 用自己的标题
- 去掉顶部子 tab 切换栏，完全通过左侧 flyout 切换
- 5 个子 tab 标题统一 `h2` 字体 + 无背景色
- 告警通知标题与通知渠道间距加大（14px）
- split-pane 分割线支持拖拽
- 告警历史初始宽度扩大（flex 2:1 → 1.6:1）

### Loading Bar 优化

**问题**：切 Tab 时 API 请求瞬间触发 loading bar 闪烁

**修复**：`api()` 加 200ms 延迟才 `busy++`。快速请求（<200ms）在定时器触发前完成，loading bar 不出现。

---

### 文件变更

| 文件 | 变更 |
|------|------|
| App.vue | 侧栏 Badge 彩色计数 + flyout 定位 + 图标区分 |
| ReviewDeskView.vue | 图标/拖拽/驳回/孤儿检测/文件名/列宽 |
| SettingsView.vue | 标题统一 + 分割拖拽 + 子 tab 简化 |
| stores/app.js | api() 200ms 延迟 bus>
| stores/models.js | lastTestId 记录 + Object.assign 增量保存 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.24.11.md -->

## v0.24.11 — JWT 自动续签 + CDN 八爪鱼全量迁移 + 侧栏折叠修复

> 日期: 2026-08-10
> 上一版本: v0.24.10

### 概述

JWT 24h 过期后自动无感续签、CDN 八爪鱼组件全部迁移为 Vite SFC、侧栏折叠/拖拽联动修复、成本限额逻辑解耦。

---

### JWT 自动续签

**问题**：JWT 24h 过期后所有 API 请求 401，需重新登录。

**方案**：
- **后端** `routes_auth.py` — 新增 `POST /api/v1/auth/refresh`，容忍 7 天内过期 token（`verify_exp=False`），校验 `token_version` 后签发新 JWT
- **前端** `stores/app.js` — `api()` 非登录请求自动调用 `_tryRefresh()`：
  - 剩余 > 1h → 跳过
  - 过期 > 7 天 → 放弃（需重新登录）
  - 中间态 → 并发安全的 `_refreshPromise` 单例模式，只发一次续签请求

---

### CDN→Vite 八爪鱼组件全量迁移

之前 `main.js` 通过 `window.__*` 桥接 CDN 脚本注册组件，这轮全部转为 Vite SFC：

| 组件 | CDN 来源 | Vite SFC |
|------|----------|----------|
| CostOctopus | `cost-octopus.js` → `window.__CostOctopus` | `CostOctopus.vue` |
| ReviewOctopus | `review-octopus.js` → `window.__ReviewOctopus` | `ReviewOctopus.vue` |
| AlertHistoryToggle | `alert-history-toggle.js` → `window.__AlertHistoryToggle` | `AlertHistoryToggle.vue` |
| TaskChainOctopus | `task-chain-octopus.js` → `window.__TaskChainOctopus` | `TaskChainOctopus.vue` |
| Icons | CDN 全局 `Icons` 对象 | `icons.js` ES module |

**`main.js` 变化**：
- 移除 `window.__*` 兜底逻辑（`|| { template: '<div></div>' }`）
- 改为直接 `import` + `app.component()` 注册
- `window.Icons` 从 `icons.js` 导出，保留全局引用兼容性

**`desk-octopus.js`** 确认无需迁移 — `init(ctx)` 模式的审校工作台逻辑已在 `ReviewDeskView.vue` 中以 `<script setup>` 完整重写。

---

### 侧栏折叠/拖拽联动

**问题**：拖拽侧栏边线改变宽度后，折叠再展开无法恢复拖拽后的宽度；折叠态拖拽边线无反馈。

**修复**：
- `toggleSidebar()` 显式管理 `el.style.width`（折叠写 `56px`，展开恢复 `_sidebarSavedWidth`）
- 拖拽时同步更新 `_sidebarSavedWidth`
- 折叠态拖拽边线 → 自动展开侧栏
- 折叠图标改为 panel 风格 SVG（rect + line + polyline）
- Badge 折叠时 `v-show="!sidebarCollapsed"` 隐藏

---

### 成本限额逻辑修复

- `main.py:247` — `block`/`throttle`/`fallback` 执行不再依赖 `limit_channels`（之前无通知渠道就无法 block）
- 通知渠道单独判断：`limit_channels` 有值才发告警
- 模板变量对齐：前端 `{{name}}`/`{{pct}}`/`{{cost}}`/`{{budget}}`/`{{action}}` 匹配后端 `main.py:277`

---

### SettingsView UI 优化

- 图标 span 统一 `align-items:center;justify-content:center;flex-shrink:0` 修复对齐
- 告警/限额阈值按钮化、通知模板按处置动作联动显示
- QPS 估算按钮
- 审校统计左右分栏、操作日志 tab
- 定时任务图表用真实数据（`allTasks` 按时/按用户聚合）

---

### 文件变更

| 文件 | 变更 |
|------|------|
| `src/octoever/api/routes_auth.py` | 新增 `POST /api/v1/auth/refresh` JWT 续签端点 |
| `frontend-extraction/src/stores/app.js` | `_tryRefresh()` 自动续签 + `api()` 调用链 |
| `frontend-extraction/src/main.js` | CDN 桥接→Vite SFC 直接导入 |
| `frontend-extraction/src/components/icons.js` | 新增，Icons ES module |
| `frontend-extraction/src/components/CostOctopus.vue` | 新增，CDN→SFC 迁移 |
| `frontend-extraction/src/components/ReviewOctopus.vue` | 新增，CDN→SFC 迁移 |
| `frontend-extraction/src/components/AlertHistoryToggle.vue` | 新增，CDN→SFC 迁移 |
| `frontend-extraction/src/App.vue` | 侧栏折叠/拖拽联动修复 + 图标替换 |
| `frontend-extraction/src/views/SettingsView.vue` | 图标对齐 + 模板变量 + 图表真实数据 + UI 优化 |
| `frontend-extraction/src/views/DagView.vue` | 批量操作 + 输入验证红框呼吸动画 |
| `src/octoever/main.py` | 限额逻辑与通知渠道解耦 |
| `src/octoever/static/extraction-dist/` | Build 产物更新（新 hash） |

---

<!-- ⬇️ 原 docs/versions/archive/v0.25.0.md -->

## v0.25.0 — CDN 全面下线，纯 Vite 架构

> 日期: 2026-08-10
> 上一版本: v0.24.11

### 概述

智能提取模块彻底移除 CDN 依赖，进入纯 Vite 时代。删除 13 个旧 CDN 文件（-5978 行），ECharts 从 CDN 全局变量迁移为 npm 依赖，路由归并，项目目录清理。

---

### CDN 全面下线

#### 删除的文件（13 个）

| 文件 | 替代方案 |
|------|----------|
| `static/extraction.html` | Vite `extraction-dist/index.html` |
| `static/js/extraction-utils.js` | 已无引用 |
| `static/js/alert-history-toggle.js` | `AlertHistoryToggle.vue` |
| `static/js/cost-octopus.js` | `CostOctopus.vue` |
| `static/js/review-octopus.js` | `ReviewOctopus.vue` |
| `static/js/task-chain-octopus.js` | `TaskChainOctopus.vue` |
| `static/js/desk-octopus.js` | `ReviewDeskView.vue` |
| `static/js/loading-octopus.js` | 孤儿文件 |
| `static/js/empty-search-octopus.js` | 孤儿文件 |
| `static/js/error-octopus.js` | 孤儿文件 |
| `static/js/forbidden-octopus.js` | 孤儿文件 |
| `static/js/offline-octopus.js` | 孤儿文件 |
| `static/js/success-octopus.js` | 孤儿文件 |

#### 保留的 CDN 文件（主应用 `index.html` 仍在使用）

- `static/js/icons.js` — index / user / board 页面
- `static/js/lib/echarts/` — index / dashboard / board 页面
- `static/js/lib/vue/` — 主应用 Vue 3 CDN
- `static/js/app.js` / `stores/` — 主应用逻辑

---

### ECharts 迁移

- `SettingsView.vue` — 11 处 `window.echarts` → `echarts`（npm import），+`import * as echarts from 'echarts'`
- `TasksView.vue` — 4 处 `window.echarts` → `echarts`（npm import）
- `index.html` 源文件 — 移除 `<script src="/js/lib/echarts/echarts.min.js">`
- ECharts 已在 `package.json` 中（`^5.5.0`），此前下载了但从未 import，现已正确引用

---

### 路由归并

- `/extraction` → 指向 Vite 构建 `extraction-dist/index.html`（原指 CDN `extraction.html`）
- `/extraction-v2` → 已移除
- `middleware/tenant.py` — 清理 `/extraction-v2` 公开路径

---

### 目录清理

| 删除项 | 类型 |
|--------|------|
| `frontend-extraction/DIFF_REPORT.md` | 迁移临时报告 |
| `frontend-extraction/FULL_DIFF.md` | 迁移临时报告 |
| `frontend-extraction/MIGRATION_LOG.md` | 迁移临时报告 |
| `crawler`（根目录） | 空文件 |
| `src/nl2sql.egg-info/` | 旧项目名残留 |
| `data/logs/octoever.log.2026-08-*` | 滚动日志 |
| `static/js/components/`（空目录） | 残留目录 |

---

### 文件变更

| 文件 | 变更 |
|------|------|
| `src/octoever/static/extraction.html` | 删除（CDN 页面） |
| `src/octoever/static/js/*.js` | 删除 12 个 CDN 脚本 |
| `frontend-extraction/index.html` | 移除所有 CDN script 标签 |
| `frontend-extraction/src/main.js` | 注释更新（纯 Vite 模式） |
| `frontend-extraction/src/views/SettingsView.vue` | `window.echarts` → npm `echarts` |
| `frontend-extraction/src/views/TasksView.vue` | `window.echarts` → npm `echarts` |
| `src/octoever/main.py` | `/extraction` 路由指向 Vite 构建 |
| `src/octoever/middleware/tenant.py` | 移除 `/extraction-v2` |
| `frontend-extraction/DIFF_REPORT.md` 等 3 个 | 删除迁移日志 |
| `src/nl2sql.egg-info/` | 删除旧 egg-info |

---

<!-- ⬇️ 原 docs/versions/archive/v0.25.1.md -->

## v0.25.1 — SettingsView 组件拆分

> 日期: 2026-08-10
> 上一版本: v0.25.0

### 概述

将 726 行的单体 `SettingsView.vue` 拆分为 6 个独立组件，每个子 tab 自包含状态/API/弹窗/ECharts 生命周期。

---

### 组件拆分

| 文件 | 行数 | 职责 |
|------|------|------|
| `SettingsView.vue` | 85 | 父壳：`v-if` 动态切换 + split drag + tab 调度 |
| `SettingsAlerts.vue` | 272 | 告警规则/渠道/历史 + 3步向导 + 渠道编辑器 |
| `SettingsCost.vue` | 273 | 成本模型/详情/记录 + 3个 ECharts + 模型编辑弹窗 |
| `SettingsReview.vue` | 149 | 审核规则/审核员/统计/日志 + 2个弹窗 |
| `SettingsSchedule.vue` | 113 | 调度策略/资源监控 + 2个 ECharts |
| `SettingsPerm.vue` | 40 | 用户管理 + 用户弹窗 |

**合计 932 行**（拆分前 726 行，+206 行来自各组件独立的 import/defineExpose/样板代码）

### 架构设计

- 每个子组件完全自包含：state、API 调用、弹窗、ECharts 生命周期（`onUnmounted` dispose）
- `defineExpose` 暴露 `loadXxx()` 方法，父壳通过 `nextTick` + ref 调用
- 每个子组件自带 scoped CSS（`h2`、`h2+p`、`.tab-content` flex 布局）
- 父壳只负责 tab 切换调度 + split drag 事件代理
- `alertChannels` 由 alerts 和 cost 各自独立加载（两者无耦合）

### 文件变更

| 文件 | 变更 |
|------|------|
| `frontend-extraction/src/views/SettingsView.vue` | 726→85 行，精简为纯壳层 |
| `frontend-extraction/src/views/SettingsAlerts.vue` | 新建 |
| `frontend-extraction/src/views/SettingsCost.vue` | 新建 |
| `frontend-extraction/src/views/SettingsReview.vue` | 新建 |
| `frontend-extraction/src/views/SettingsSchedule.vue` | 新建 |
| `frontend-extraction/src/views/SettingsPerm.vue` | 新建 |
| `src/octoever/static/extraction-dist/` | Vite 构建产物更新 |

---

<!-- ⬇️ 原 docs/versions/archive/v0.25.2.md -->

## v0.25.2

### 链任务独立存储 + 全局日志补完

#### 链任务模块 (`src/octoever/chain/`)

- **ChainStore** — 链任务与 DAG 策略独立持久化，从 ExtractionStore/ScheduleStore 解耦
  - `chain_tasks.json` / `chain_policies.json` / `chain_results/{task_id}.json`
  - 完整 CRUD + 结果管理，复用 atomic write 模式
- **数据迁移** (`migrate.py`) — 启动时一次性将旧数据迁入新存储，幂等、有备份
- **API** (`routes_chains.py`) — 独立 `/api/v1/chains/*` 端点，路由顺序修复（`/flows` → `/{task_id}`）
- **前端适配** — DagView/DagFlowView/TasksView/App.vue 全部切换到新 API

#### 引擎修复

- **链任务状态更新** — 修复 `_update_status` 只写 ExtractionStore 导致链任务永远 pending
  - 新增 `_active_store` 追踪，`_get_store_for_task()` 双 store 探测
  - `pause/resume/cancel/retry` 全部适配 ChainStore
- **日志前缀** — 引擎 `_emit_log` 自动加 `[Chain]` 前缀，grep 即可区分任务类型
- **DAG 路径日志** — 策略定位、执行入口/完成补充日志节点

#### 全局日志补完（~50 处新增）

| 优先级 | 模块 | 新增 |
|--------|------|------|
| 🔴 高危 | 认证安全 (auth) | 登录/改密/改资料/Token续签/全端登出/TOTP |
| 🔴 高危 | DML审批 (approval) | 执行/提交/通过/拒绝 |
| 🟠 重要 | 数据审校 (review) | 规则/审核人/记录全部写操作 |
| 🟠 重要 | 调度策略 (schedule) | 策略增删改 |
| 🟠 重要 | 业务文档 (docs) | 上传/处理/删除/重处理 |
| 🟠 重要 | SQL查询 (query) | 执行/导出/报告/重建索引 |
| 🟡 一般 | 智能提取 (extraction) | 任务更新/重试/定时切换/配置更新/模型更新 |
| 🟡 一般 | 告警/成本/脱敏 | 补全所有写操作日志 |

#### 其他

- 清理 `routes_extraction_dag.py`（端点已迁入 routes_chains.py）
- 清理成本模型无操作的 `_migrate_old_models()`
- 前端 OctoDagEmpty.vue 空状态动画组件

---

<!-- ⬇️ 原 docs/versions/archive/v0.25.3.md -->

## v0.25.3

### 架构修复 — 单例/租户/调度/去重

#### 引擎修复 (`engine.py`)

- **#9 内联 import 清理** — 移除 4 处 `from ..chain.store import get_chain_store` 内联导入，统一为顶部 import
- **#8 `_RUNNING_TASKS` 多租户感知** — 从 `{task_id: Control}` 改为 `{tenant_id: {task_id: Control}}`，防止跨租户 task_id 碰撞
  - 7 处引用全部适配：`get(self._tenant_id, {}).get(...)` 模式
- **#4 DAG 任务链接入调度引擎** — 将 `sched.enqueue()` 容量检查提到 DAG 策略检查**之前**
  - DAG 任务链不再绕过调度引擎的并发控制/优先级队列/抢占逻辑
  - DAG 执行加 `try/except/finally`，异常时更新状态 + `sched.task_done()` 释放槽位

#### Store 修复

- **#6 DAGExecutor store 引用统一** — 3 处 `get_extraction_store()` 回退改为 `self._engine._active_store`，防止 DAG 执行中写到错误 store
- **#7 单例 bug** — `ExtractionStore` 全局 `_store` 改为 `_stores: dict[str, Store]` 模式，支持多租户、加线程锁

#### 共享路由提取 (`_shared.py`)

- **#3 消除 ~200 行路由重复代码** — 新建 `src/octoever/api/_shared.py`（245 行）
  - `build_sse_event_stream()` — SSE 实时进度流（参数化 store + 错误文案）
  - `sse_response()` — 标准 SSE StreamingResponse 包装
  - `export_results()` — JSON/JSONL/CSV/XLSX 导出（参数化 store + 工作表标题）
  - `save_results_to_db()` — 批量落库公共逻辑（参数化 store + 文案 + 日志前缀）
- routes_chains.py: -122 行
- routes_extraction_task.py: -49 行
- routes_extraction_result.py: -96 行
- 净减 22 行，逻辑集中到一处维护

#### 其他

- 清理路由文件未使用的 import（`csv`, `io`, `json`, `AsyncGenerator`, `StreamingResponse`, `PlainTextResponse`, `Response`）

---

<!-- ⬇️ 原 docs/versions/archive/v0.25.4.md -->

## v0.25.4

### 多租户全线接入 + 代码去重 + Bug 修复

#### 多租户路由层接入

- **9 个路由文件 / 126 处** store/engine/scheduler getter 调用全部传入 `get_tenant(request)`
  - `routes_chains.py`（26）、`routes_review.py`（26）、`routes_extraction_task.py`（19）
  - `routes_alerts.py`（12）、`routes_cost.py`（11）、`routes_extraction_model.py`（11）
  - `routes_schedule.py`（8）、`routes_extraction_result.py`（7）、`routes_extraction_config.py`（6）
- `routes_extraction_utils.py`: `_get_tenant` → `get_tenant` 公开
- `extraction/scheduler.py`: 单例改为 `{tenant_id: Scheduler}` dict 模式

#### 非路由文件租户接入（14 处）

- `engine_budget.py`: `_get_throttle_sem`/`_check_budget_blocked`/`_check_budget_fallback` 添加 `tenant_id` 参数
- `engine_extract.py`: `_extract_one()` 透传 `tenant_id` → 预算函数 + `set_task_context()`
- `engine_providers.py`: `_PowerAgentLLM.set_task_context()` + `_record_cost()` 支持 tenant_id
- `engine_sources.py`: `_count_source()` / `_read_source()` / `_read_files()` / `_read_existing_files()` 全链路传入 `get_doc_store(tenant_id)`
- `engine.py`: `_extract_one`/`_count_source` wrapper 传递 `self._tenant_id`
- `alerts/trigger.py`: `_get_quality_value`/`_get_resource_value` 调用链透传 tenant_id
- `schedule/engine.py`: 抢占逻辑 `_RUNNING_TASKS` tenant-aware + `get_extraction_engine(tenant_id)`
- `_shared.py`: `save_results_to_db` 从 request.scope 取 tenant_id
- `cost/store.py`: `_get_models_cached`/`record_extraction_cost` 显式参数（缓存改 per-tenant TODO）
- `background.py` / `main.py`: 显式 `"default"` + TODO（多租户迭代待后续）

#### 代码去重

- 移除 4 份重复 `_require_role`（alerts/cost/review/schedule）→ 统一从 `routes_extraction_utils` 导入
- `routes_alerts.py`: `_log_audit` 替换为共享的 `_log`

#### Bug 修复

- `_DifyLLM.set_task_context` / `_FastGPTLLM.set_task_context` 补充 `tenant_id` 参数，修复 `TypeError`
- `_PowerAgentLLM.upload_file` timeout 30s → 60s
- Token 获取/文件上传异常日志补充异常类型 `[{type(e).__name__}]`

---

<!-- ⬇️ 原 docs/versions/archive/v0.25.5.md -->

## v0.25.5

### 前端空间管理 + 文档租户隔离

#### 空间管理页面

- **新增** `spaces.html` — 独立空间管理页面（`/spaces`）
  - 空间列表：名称、ID、描述、用户数、创建时间
  - 创建空间：ID 校验（小写字母/数字/-/_）、名称、描述
  - 内联编辑：名称和描述
  - 删除空间：阻止删除有用户存在的空间，"default" 空间不可删除
  - 权限控制：仅 super_admin 可访问，非授权用户 2 秒后自动跳转
- `main.py`: `/spaces` 页面路由注册
- `middleware/tenant.py`: `/spaces` 加入公开路径

#### Nav 栏空间切换器

- **status-bar** 新增空间切换下拉菜单（仅 super_admin 可见）
  - 显示当前空间名称，点击展开所有空间列表
  - 每项显示用户数，当前空间高亮
  - 底部「⚙️ 管理空间」链接跳转 `/spaces`
  - 切换调用 `POST /api/v1/auth/switch-tenant` → 重新签发 JWT → 页面刷新
  - `watch: {'App.role'}` 确保在 `App.loadRole()` 异步完成后自动加载空间列表
- **left-nav-bar** 新增立方体图标链接（仅 super_admin 可见）→ `/spaces`
- `app.css`: 空间切换器样式（`.sb-tenant-switcher` 等）

#### 登录角色持久化

- `login.html`: 登录成功时存储 `nl2sql_role` 到 localStorage（之前遗漏，导致非主页面的 role 始终为 viewer）
- `spaces.html`: mounted 时补调 `/api/v1/auth/me` 作为 role 兜底
- `main.py` NoCacheStaticMiddleware: 扩展 no-cache 到 `.js` 和 `.css` 文件

#### 管理员保护逻辑

- `auth/user_store.py`:
  - 登录锁定保护：`is_admin` 从仅 `role == "admin"` 扩展到 `role in ("admin", "super_admin")`
  - 删除保护：同样覆盖 `super_admin`

#### 文档模块租户隔离

- `api/routes_docs.py`: **全部 14 个接口**从 `get_doc_store()` 改为 `get_doc_store(tenant_id=get_tenant(request))`
  - 之前所有文档数据落在 `default` 空间，现已按登录租户隔离
  - `_doc_meta()` 改为接受 store 参数

#### 后端空间 API（已有）

- `utils/tenant_store.py`: 线程安全全局空间存储（`data/tenants.json`）
- `admin/tenant_routes.py`: CRUD API（仅 super_admin）
- `api/routes_auth.py`: `POST /api/v1/auth/switch-tenant` 空间切换端点
- `api/schemas.py`: TenantCreateRequest / TenantUpdateRequest / TenantOut / TenantSwitchRequest

---

<!-- ⬇️ 原 docs/versions/archive/v0.25.6.md -->

## v0.25.6

### 任务链章鱼动画重写 + 提取配置空状态 + 多租户完善

#### 任务链空状态章鱼 SVG 重写

- **TaskChainOctopus.vue** 全面重写：
  - `<style scoped>` 完全自包含样式，解决与 `extraction.css` 的 CSS 冲突（两套 `.otc-*` 规则互相覆盖）
  - HTML div 章鱼替换为 inline SVG 章鱼（`viewBox="0 0 140 190"`），包含渐变身体、8 条触手路径、眼睛高光、腮红、嘴巴、学士帽
  - `.otc-wrap` 背景色 `#f0f2f8` 去掉
  - 章鱼尺寸放大 50%（100×136 → 150×204），定位到 n3（转换）→ n4（校验）连线中点（169, 85）
  - 节点从 42px 扩到 48px，改虚线边框，label 移到节点下方
  - 按钮区域重设计：图标 + 标题 + 副标题三段式

- **问题与解决**：`git checkout` 回退误将组件恢复到旧版本（HTML div 章鱼），而 `extraction.css` 中旧 `.otc-*` 样式在上个 session 已作为死代码删除 → 动画完全空白。根因是重写版未 commit 就丢失。解决：从 HEAD 恢复 `extraction.css` 的 `.otc-*` 样式，并给 scoped `.otc-octopus` 加 `transform: none` 覆盖全局的 `translate(-50%, -50%)`。

#### 提取配置空状态动画

- **新增** `ExtractConfigGuide.vue` — 提取配置页空状态组件
  - SVG 章鱼动画（渐变身体、触手拿笔指向左侧、支撑触手八字外撇、眼球跟随、腮红、沉思嘴、浮动动画）
  - 三个配置区（字段定义 / 提示词模板 / 输出格式）带虚线框 + 闪光扫描动画
  - hover 任意配置区时章鱼眼球跟随移动、嘴巴变微笑
  - 点击任意配置区触发退场动画 → `emit('create')` → 打开新建配置弹窗
  - `.extract-stage` 高度 340px，章鱼与配置区间距 5px
  - **已删除**底部「新建配置」引导卡片，改为三个配置区各自可点击

- **ConfigsView.vue**：接入 `ExtractConfigGuide`，替换原简陋空状态（图标 + 文字）

#### 多租户用户多空间归属

- **User 模型**新增 `tenant_ids: list[str]` 字段，支持一个用户属于多个空间
  - `auth/migrate.py`：自动补齐存量用户的 `tenant_ids` 字段
  - `auth/user_store.py`：`list_by_tenant()` 改为按 `tenant_ids` 列表匹配；`create()` 支持 `tenant_ids` 参数
- **空间切换放开权限**：`POST /auth/switch-tenant` 非 super_admin 也可切换（校验 `tenant_id in user.tenant_ids`）
- **权限查询** `utils/permissions.py`：`get_user_info()` 返回完整 `tenant_ids`
- **空间统计** `utils/tenant_store.py`：按 `tenant_ids` 列表统计各空间用户数
- **用户管理** `admin/routes.py`：创建/更新用户支持 `tenant_ids`；管理员查看用户时返回多空间归属

#### 浏览器缓存破坏

- **main.py** 启动时自动获取 `git rev-parse --short HEAD` 作为 `_CACHE_VER`
  - 所有 HTML 页面中的 JS/CSS 引用 `?v={{CACHE_VER}}` 在响应时自动替换
  - 回退策略：取 `static/js` 目录最新文件 mtime
  - 解决 DevTools 打开时缓存被绕过、关闭后加载旧文件的问题

#### UI 细节

- **resize handles**：分隔线从 2px/4px 改为 1.5px/3px（hover 蓝色）
- **登录页**：加「AI 驱动的一站式数据平台」描述，卡片放大 15%
- **footer**：除登录页外全部移除
- **loading skeleton**：修复闪现问题
- **inline critical CSS**：`index.html` 内联关键 CSS 避免刷新闪白
- **侧栏 Badge + 审校面板**：完善状态角标和审校交互
- **loading 延迟**：优化加载体验

---

<!-- ⬇️ 原 docs/versions/archive/v0.25.7.md -->

## v0.25.7

### 任务链章鱼动画等比缩小 + 数据流编排一键直达 + 提取配置动画交互优化

#### 任务链章鱼动画整体缩小 15%

- **TaskChainOctopus.vue** 所有尺寸等比缩小 15%（×0.85）：
  - 主场景 550×300 → 468×255
  - 章鱼 150×204 → 128×173
  - 节点 48×48 → 41×41，node pulse 12→10
  - 气泡 padding/max-width/字号 等比例缩小
  - 按钮 padding/字号/icon 等比例缩小
  - SVG 连线路径坐标同步更新
- 气泡到章鱼光环间距收紧：wrap gap 17→7px，octopus top 72→37px，光环 cy 75→67

#### 数据流编排一键直达

- **DagView.vue**：「数据流编排」按钮点击时设置 `app._autoCreateFlow=true`
- **DagFlowView.vue**：`onMounted` 中检查 `_autoCreateFlow` 标志，自动调用 `openEditor(null)` 打开新建编排弹窗
- 效果：从任务链空状态点「数据流编排」→ 直接弹出新建编排编辑器，无需再手动点「＋ 新建编排」

#### 提取配置空状态动画

- **新增** `ExtractConfigGuide.vue`：提取配置页空状态 SVG 章鱼动画
  - 三个配置区（字段定义 / 提示词模板 / 输出格式）可点击
  - hover 时章鱼眼球跟随，点击触发退场动画并 emit `create`
  - 移除底部引导卡片，三个配置区各自触发新建
  - 章鱼与配置区间距从 10px 缩到 5px
- **ConfigsView.vue**：接入 ExtractConfigGuide 替换原简陋空状态

#### 已知问题修复

- CSS 冲突：extraction.css 旧 `.otc-octopus` 的 `transform:translate(-50%,-50%)` 与 scoped 定位冲突，加 `transform:none` 覆盖
- extraction.css `.otc-*` 样式恢复：上个 session 误删导致动画空白，从 HEAD 恢复

---

<!-- ⬇️ 原 docs/versions/archive/v0.25.9.md -->

## v0.25.9

### 移除 JSON 存储后端 + 安全漏洞修复

#### JSON 存储后端彻底移除（Phase 3）

- 删除全部 22 个 `_XxxStoreJSON` 类，重命名 `_XxxStoreMySQL` → `XxxStore`（21 个 store 文件）
- 删除 `config.py` 的 `meta_store_backend` 配置开关与各 store 文件的工厂行
- 路由层改用 `list_all()` / 直接查询，移除 `_ensure_loaded()` / `_items` 等 JSON 后端兼容桩
  - `routes_crud_userdata.py`、`routes_crud_insight.py`、`routes_crud_cache.py`、`routes_semantic.py`
- `DocStore` 特殊处理：MySQL 类原先继承 `_DocStoreJSON` 的 `__init__` + 共享方法，现抽取共享逻辑重建为独立 MySQL 实现
- SQLAlchemy autoflush 修复：`session.add()` 后紧跟 `session.query()` 会触发提前 INSERT，改为 `session.flush()` + `session.no_autoflush`
- 删除已迁移到 MySQL 的 JSON 数据文件（约 170 个），保留 `audit_log.json` / `semantic_stats.json` / `data/models/`

#### 安全修复（全量代码审计）

##### 抽取模块 SQL 注入（Critical）

- **`extraction/engine_sources.py`**：`table_name` / `field_name` / `pk_field` 原先直接 f-string 拼接进 `sa.text()` 执行，现经 `_valid_ident()` 白名单校验（`^[A-Za-z0-9_.$]+$`），整条 SQL 再经 `SQLExecutor.validate()` AST 只读校验拦截 WHERE 子句注入
- **`extraction/engine_persist.py`**：关联回写路径 `src_table` / `pk_field` 同样校验，非法则跳过回写

##### server_dir 数据源任意文件读取（Critical）

- 新增 `config.py` 的 `server_dir_root` 配置（**为空则禁用该数据源**，fail-closed）
- **`engine_sources._resolve_server_dir()`**：路径强制收敛到根目录内，拦截 `..`、绝对路径越界
- `routes_extraction_task.py` 的 `validate_dir` 端点同步加角色门控 + 根目录限制

##### SQLExecutor 危险函数黑名单（Critical）

- 新增 `_FORBIDDEN_FUNCTIONS`：`pg_read_file` / `pg_ls_dir` / `LOAD_FILE` / `sys_exec` / `pg_sleep` / `sleep` / `benchmark` 等
- `validate()` 增加函数名遍历检查，拦截 SELECT 副作用函数（文件读取 / 命令执行 / DoS）

##### SSRF / 越权角色门控（High）

- `routes_extraction_model.py` 的 `test_unsaved_model`：补 `_require_role("analyst")`，封死任意 base_url SSRF
- `routes_alerts.py` 的 `test_channel`：补 `_require_role("admin")`
- `routes_extraction_task.py` 的 `validate_dir`：补 `_require_role("analyst")`

#### 已知遗留（下个版本处理）

- 硬编码 MySQL 密码 `***REDACTED***` + 2 把 API key 已进 git 历史（`config.py` / `data/logs/`），需轮换凭证 + `git filter-repo` 清历史 + `data/logs/` 加入 `.gitignore`
- 数据层零租户隔离：所有租户共享一个业务库，查询引擎未按 tenant 过滤
- 默认超级管理员 `admin / @staticpw110` 未强制首登改密
- `SET` 语句白名单无作用域限制（`SET GLOBAL` 等可穿透）
