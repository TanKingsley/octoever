# 版本存档 · v0.20 – v0.23

> 2026-10-24 由 13 份逐版本发布记录合并（按版本号顺排，正文逐字保留，标题降一级）。
> 阶段性的叙述版见上级目录 `docs/versions/0X-*.md`。


---

<!-- ⬇️ 原 docs/versions/archive/v0.20.0.md -->

## v0.20.0 — DAG 执行引擎 + 美学优化

> 基于 v0.19.6。3 个文件变更，+361/-15。

---

### 一、DAG 执行引擎（新增 dag_engine.py）

`DAGExecutor` 类：拓扑排序 + 7 种节点执行器

| 节点 | 逻辑 |
|------|------|
| start | 读取数据源 → List[ChainItem] |
| task/retry | 上游数据逐条调 `_extract_one`，retry 只处理失败项 |
| condition | 按字段+运算符+阈值分流，标记 `_branch` |
| vote | 最高置信度/多数一致择优 |
| merge | Union 拼接去重 / 优先级覆盖 |
| end | 落库 |

集成：`run_task` 检测 task_chain 策略 → 跳过标准流程 → `DAGExecutor.run()`

### 二、前端

- 节点双击原位展开配置卡片（select/input 正常交互）
- 端口默认隐藏（opacity:0），悬浮/拖线淡入
- 右键菜单、Delete 键删除、触边平移、点击连线
- 右下角 `?` 帮助面板（七种节点说明）
- Condition 菱形 clip-path

### 三、美学

- 节点 135° 渐变背景 + 微边框阴影
- 连线 1.8px `#a8b4c4`，箭头 5×4
- 端口 6/10px，网格 r=0.3 `#e2e8f0`

### 四、版本号

`v0.20.0`

---

<!-- ⬇️ 原 docs/versions/archive/v0.21.0.md -->

## v0.21.0 — 数据流编排独立模块

> 基于 v0.20.1。1 个文件变更，+257/-23。

---

### 一、导航重构

```
🐙 任务中心     ← 标准单任务提取
🔀 任务链       ← 选DAG模板 + 数据源 → 跑
🔀 数据流编排   ← 新增！管理DAG模板 + 画布编辑器
📐 调度管理     ← 只剩 rate_limit（task_chain已移除）
```

### 二、数据流编排页面

- 模板列表（卡片展示节点数+连线数）
- ＋新建编排 → 1080px 右侧抽屉
- 编排名称紧凑一行，DAG 画布 flex 撑满剩余空间
- 完整画布功能：全屏展开、右键菜单、缩放指示器、空画布引导、帮助面板
- 视图状态持久化（zoom/pan 存入 config._view）
- 光标离开抽屉自动保存（800ms 防抖，仅已保存过的编排）

### 三、快捷键

| 快捷键 | 功能 |
|------|------|
| Ctrl/Cmd + =/- | 缩放 |
| Ctrl/Cmd + 0 | 居中 |
| ←↑↓→ | 平移 |
| Delete | 删节点 |
| Esc | 退出全屏 |

### 四、任务链页面精简

新建任务链只需：选模板 + 填数据源 + 执行。模板在数据流编排中管理。

### 五、版本号

`v0.21.0`

---

<!-- ⬇️ 原 docs/versions/archive/v0.21.1.md -->

## v0.21.1 — 数据流编排卡片升级

> 基于 v0.21.0。3 文件变更，+148/-18。

---

### 卡片升级

- 迷你 SVG DAG 预览（居中缩放、节点连线）
- AI 链路分析（🤖→后端 LLM 总结→彩虹底色卡片）
- 名称单击内联编辑
- 右上操作按钮：删除(两击确认)/复制/导出 SVG 图标 + 淡色填充
- AI 结果在卡片下方同宽展示

### 后端

- `/dag/summarize` 端点 (90s 超时)
- `light_model` → deepseek-v4-flash

### 版本号

`v0.21.1`

---

<!-- ⬇️ 原 docs/versions/archive/v0.21.2.md -->

## v0.21.2 — 任务链空状态章鱼动画

> 基于 v0.21.1。3 文件变更（含 1 新建），+267/-5。

---

### 章鱼动画组件

任务链 tab 无数据时展示章鱼动画组件，替代空白页：

- 打字机对话气泡（10 条文案轮播）
- 6 个 DAG 节点（圆形，hover 显示中文标签），脉冲呼吸环
- SVG 连线（虚线流动动画）
- 八爪鱼本体：帽子上有齿轮 icon、大眼瞳移、腮红、微笑
- 8 条触手：4 条上层 `#5B7CF7` + 4 条下层 `#4A63D9`，独立浮动动画
- 两个 CTA 按钮：「新建任务链」→ 打开创建抽屉、「数据流编排」→ 跳转编排 tab
- 纯 CSS 动画（`otc-` 命名空间），无 JS 驱动

### 颜色规范

| 色值 | 用途 |
|------|------|
| `#5B7CF7` | 身体、触手、气泡边框、按钮 |
| `#4A63D9` | 下层触手 |
| `#2d3a8c` | 眼睛边框、眉毛 |
| `#2c3e50` | 帽子 |

### 版本号

`v0.21.2`

---

<!-- ⬇️ 原 docs/versions/archive/v0.21.3.md -->

## v0.21.3 — DAG 编排抽屉优化

> 基于 v0.21.2。1 文件变更，+11/-16。

---

### 名称必填校验

- 编排名称加红色 `*` 必填标记
- 📋 emoji 换为 SVG 文档 icon
- 空名称保存 → 输入框红色呼吸灯（`pulse-error`）+ 错误提示
- 输入内容后自动清除错误态

### AI 分析清理

- **删除编辑器画布内的 🤖 按钮**：与卡片右下角 AI 分析调同一个 API，完全重复
- 删除关联的 `dagAiResult` / `dagAiLoading` / `dagAiSummary` 变量和函数
- 卡片级分析（`f._aiSummary`）保留

### 持久化修复

- `loadDagFlows()` 刷新时保留 `_aiSummary`，切 tab 不会丢失分析卡片
- `openDagCreate()` 初始化 `schedPolicyEdit`，修复空指针报错
- 删除"管理策略"按钮，新建任务链在右上角

### 版本号

`v0.21.3`

---

<!-- ⬇️ 原 docs/versions/archive/v0.21.4.md -->

## v0.21.4 — DAG 画布性能与体验优化

> 基于 v0.21.3。2 次提交，1 文件变更，+83/-11。

---

### 性能优化

#### Map 索引缓存（P0）

- 新增 `_nodeMapCache` / `_edgeMapCache`，脏标记 `_invalidateMaps()`
- `getDagNode(id)` 从 `Array.find` O(n) → `Map.get` O(1)
- 11 个写入函数末尾统一调 `_invalidateMaps()`
- 20 节点 + 30 边场景：渲染一帧从 3600 次比较降到 60 次

#### SVG 热区精简

- 删除透明粗热区 path（`stroke-width="18"`），3 处画布统一
- 可见线加 `pointer-events:stroke` 直接响应鼠标
- 每边省 1 个 SVG 元素

### 交互体验

#### 连线预览坐标修正（关键 fix）

- **根因**：`e.clientX/Y` 是窗口坐标，未补偿画布 DOM 偏移
- `_dagCanvasEl` 缓存画布引用，`_dagSyncTemp()` 统一转换
- 初始线从端口位置开始（零长），随光标自然延伸
- 贝塞尔收紧：控制点 `0.5→0.2`，最长 `120→50`

#### FSM 模式锁

- 6 种画布交互模式互斥：`idle` | `dragNode` | `dragEdge` | `panCanvas` | `ctxMenu` | `cfgOpen`
- `_dagEnter(mode)` 入口守卫，`_dagExit(mode)` 释放
- Escape 一键回 idle

#### 删除按钮美化

- 粗红圈 + 文字 ✕ → 淡粉底 `#fef2f2` + SVG 圆角 X path
- 尺寸从 r=9 缩到 r=7

### Bug 修复

- `dagAutoSave` 未暴露到模板 → 已补到 return

### 版本号

`v0.21.4`

---

<!-- ⬇️ 原 docs/versions/archive/v0.21.5.md -->

## v0.21.5 — 撤销/重做

> 基于 v0.21.4。1 文件变更，+16/-11。

---

### Command 模式撤销/重做

- `_undoStack` / `_redoStack` 双栈，每项 `{nodes, edges}` 深拷贝，上限 50 步
- `_pushUndo()` — 变更前拍快照，新操作清空 redo 栈
- `_dagUndo()` — Ctrl+Z 恢复上一快照，当前态入 redo
- `_dagRedo()` — Ctrl+Shift+Z 前进

### 覆盖 9 个变更入口

`addDagNode` / `addDagNodeAt` / `dagCopyNode` / `dagDeleteToggle` / `dagPortInUp`×2 / `dagDeleteEdge` / `dagClearEdges` / `dagNodeDown`

### 快捷键

- `Ctrl/Cmd + Z` → 撤销
- `Ctrl/Cmd + Shift + Z` → 重做

### 版本号

`v0.21.5`

---

<!-- ⬇️ 原 docs/versions/archive/v0.21.6.md -->

## v0.21.6 — 模板导入 + 空格平移 + 保存优化

> 基于 v0.21.5。1 文件变更，+22/-13。

---

### 模板导入

- 数据流编排 header 加「导入」按钮（蓝底上传 SVG icon）
- 选择 `.json` → 校验 `name`/`config.dag_nodes` → POST 创建
- 按钮与「新建编排」并排右上角

### 空格平移（Figma/Miro 标准交互）

- 按住 Space → 光标变 `grab`
- Space + 左键拖拽 → 平移画布
- 空格时拖节点被拦截，平移优先
- 3 处画布统一支持
- 保留右键平移

### 保存优化

- **脏标记**：`dagAutoSave` 保存前指纹对比（nodes + edges + view），无变更跳过 PUT
- **payload 精简**：`_dagTrimForSave()` 剔除节点空字段（`config_id:''` / `model_id:''`），典型 task 节点省 ~40% JSON

### Bug 修复

- `_dagCanvasEl` 每次 mousemove 更新引用，修复关闭重开编辑器后连线预览坐标偏移

### 版本号

`v0.21.6`

---

<!-- ⬇️ 原 docs/versions/archive/v0.21.7.md -->

## v0.21.7 — 端口圆点视觉重构

> 基于 v0.21.6。1 文件变更，+11/-11。

---

### 端口圆点

- **默认态**：4px、灰色 `#9ca3af` 填充，始终可见（不再半透明隐藏）
- **hover / 拖线时**：放大到 10px，显示对应颜色
  - 输入端口：蓝 `#3b82f6`
  - 输出端口：绿 `#10b981`
  - 条件 false 分支：橙 `#f59e0b`

### 条件分流端口对齐

- 两个输出端口（满足/不满足）改为 `left:100%` 左对齐，同一垂直线上
- 标签（满足/不满足）始终可见，不再 hover 才显示

### 版本号

`v0.21.7`

---

<!-- ⬇️ 原 docs/versions/archive/v0.22.0.md -->

## v0.22.0 — Schema 面板 + 模板快照 + 端口重构

> 基于 v0.21.7。

---

### 配置面板 Schema 驱动

- `getNodeConfigFields(n)` — 声明式 schema，3 处模板统一渲染
- condition 面板删 `status`，加 `extracted_field`（字段名+值匹配）
- 面板加宽 260px、关闭按钮、vote/merge 策略说明
- task 选配置后显示字段数

### 模板快照固化

- 创建任务时深拷贝 `dag_nodes + dag_edges` 存入 `dag_snapshot`
- 后端优先读快照执行，无快照回退模板引用
- 模板更新后弹窗同步待执行任务快照

### 端口重构

- 端口嵌入节点边缘（`left/right: -2.5px`），5px 灰实心
- hover 节点 → 放大 10px 显色
- 编辑时端口隐藏

### 版本号

`v0.22.0`

---

<!-- ⬇️ 原 docs/versions/archive/v0.22.1.md -->

## v0.22.1 — 模板预览 + DAG SSE 推送

> 基于 v0.22.0。

---

### 任务链创建模板预览

- 选模板 → 原生 HTML 节点预览（原始坐标居中缩放）
- 滚轮缩放、"编辑模板"跳转按钮
- 抽屉宽度 720→520px

### DAG 执行 SSE 实时推送

- 后端 `dag_node` 事件：每节点开始/完成/失败推送
- SSE 双路径兼容（pending 队列 + running 注入回调）
- 前端 `dagNodeStatus` 存储节点级进度

### Bug 修复

- `_dagTrimForSave` 补 `cond_field`/`cond_field_name`
- `cond_field` 默认值 `confidence`
- 切任务链 tab 同时加载 `loadDagFlows()`

### 版本号

`v0.22.1`

---

<!-- ⬇️ 原 docs/versions/archive/v0.22.2_migr.md -->

## v0.22.2 — 代码清洗：大文件模块化拆分

> 日期：2026-08-04

---

### 背景

项目中 4 个核心文件超过 700 行，最大文件 2038 行，维护困难。本轮在不改变任何业务逻辑的前提下，将 4 个大文件拆分为 19 个单职责模块。

### 拆分清单

#### P0 extraction/engine.py（2038 → 4 文件）

| 文件 | 行数 | 职责 |
|------|------|------|
| `engine.py` | 1415 | ExtractionEngine 核心类 + 常量 + 单例 |
| `engine_providers.py` | 383 | Dify / FastGPT / PowerAgent LLM 适配器 |
| `engine_review.py` | 105 | 审核触发 + 条件匹配 |
| `engine_budget.py` | 163 | 成本记录 + 限流信号量 + 预算检查 |

#### P1 api/routes_extraction.py（1229 → 7 文件）

| 文件 | 行数 | 端点 | 职责 |
|------|------|------|------|
| `routes_extraction.py` | 22 | — | 聚合入口 |
| `routes_extraction_utils.py` | 46 | — | 权限检查 + 脱敏 + 审计 |
| `routes_extraction_config.py` | 95 | 6 | 提取配置 CRUD |
| `routes_extraction_model.py` | 417 | 7 | 模型 CRUD + 测试 |
| `routes_extraction_task.py` | 402 | 17 | 任务 CRUD + SSE + 日志 |
| `routes_extraction_result.py` | 189 | 6 | 结果 CRUD + 落库 + 导出 |
| `routes_extraction_dag.py` | 111 | 1 | DAG AI 分析 |

#### P2 api/routes_crud.py（887 → 8 文件）

| 文件 | 行数 | 端点 | 职责 |
|------|------|------|------|
| `routes_crud.py` | 23 | — | 聚合入口 |
| `routes_crud_cache.py` | 101 | 8 | 语义缓存 + 查询历史 |
| `routes_crud_prompts.py` | 84 | 7 | Prompt 模板 CRUD |
| `routes_crud_insight.py` | 161 | 9 | 洞察模板 + 反馈 + 报告导出 |
| `routes_crud_userdata.py` | 251 | 20 | 收藏 + 分享 + 看板 |
| `routes_crud_conversations.py` | 82 | 6 | 多轮对话 CRUD |
| `routes_crud_training.py` | 131 | 9 | 标注 + Few-shot 示例 |
| `routes_crud_stats.py` | 74 | 9 | 监控统计 + 邮件 + 审计 |

#### P3 utils/doc_store.py（1099 → 3 文件）

| 文件 | 行数 | 职责 |
|------|------|------|
| `doc_store.py` | 613 | DocStore 核心 + DocEntry + 单例 |
| `doc_parser.py` | 259 | PDF/DOCX/XLSX/CSV/图片 OCR 全格式解析 |
| `doc_chunker.py` | 233 | BM25 关键词检索 + 语义分块 + 分隔符 |

### 变动统计

| 轮次 | 原文件 | 行数 | → 文件数 | 外部文件改动 |
|------|--------|------|----------|-------------|
| P0 | `extraction/engine.py` | 2038 | 1→4 | routes_extraction.py (2处), test_extraction.py (6处) |
| P1 | `api/routes_extraction.py` | 1229 | 1→7 | 0 |
| P2 | `api/routes_crud.py` | 887 | 1→8 | 0 |
| P3 | `utils/doc_store.py` | 1099 | 1→3 | engine.py (1处), test_doc_store.py (8处) |
| **合计** | **4 文件** | **5253** | **4→22** | **3 文件** |

- 净增代码：+60 行（全部为 import 声明）
- 删除代码：0 行（纯剪切-粘贴）
- 26 files changed, 3420 insertions(+), 3360 deletions(-)

### 验证

- ✅ 37 + 68 个 API 端点完整保留
- ✅ 26 + 21 个测试全部通过
- ✅ lint clean
- ✅ `api/routes.py` 零改动（主路由自动聚合子路由）

### P4 static/extraction.html（2857 行 → 2841 行）

采用依赖注入模式外提自包含函数块：

| 文件 | 行数 | 职责 |
|------|------|------|
| `extraction.html` | 2841 | 主页面，内联脚本减少 ~150 行 desk 函数 |
| `js/desk-octopus.js` | 405 | DeskOctopus 命名空间，审核工作台全部逻辑 |

**模式**：`DeskOctopus.init(ctx)` 注入所有 Vue refs，48 个代理函数保持模板绑定不变。全局事件（keydown/watch/setInterval）统一在 init() 内注册。

**后续**：其余自包含块（告警管理、调度策略、DAG 编排）可继续按此模式外提。远期可迁移至 Vite 组件化。

---

<!-- ⬇️ 原 docs/versions/archive/v0.23.0.md -->

## v0.22.2 — 代码清洗：大文件模块化拆分

> 日期：2026-08-04

---

### 背景

项目中 4 个核心文件超过 700 行，最大文件 2038 行，维护困难。本轮在不改变任何业务逻辑的前提下，将 4 个大文件拆分为 19 个单职责模块。

### 拆分清单

#### P0 extraction/engine.py（2038 → 4 文件）

| 文件 | 行数 | 职责 |
|------|------|------|
| `engine.py` | 1415 | ExtractionEngine 核心类 + 常量 + 单例 |
| `engine_providers.py` | 383 | Dify / FastGPT / PowerAgent LLM 适配器 |
| `engine_review.py` | 105 | 审核触发 + 条件匹配 |
| `engine_budget.py` | 163 | 成本记录 + 限流信号量 + 预算检查 |

#### P1 api/routes_extraction.py（1229 → 7 文件）

| 文件 | 行数 | 端点 | 职责 |
|------|------|------|------|
| `routes_extraction.py` | 22 | — | 聚合入口 |
| `routes_extraction_utils.py` | 46 | — | 权限检查 + 脱敏 + 审计 |
| `routes_extraction_config.py` | 95 | 6 | 提取配置 CRUD |
| `routes_extraction_model.py` | 417 | 7 | 模型 CRUD + 测试 |
| `routes_extraction_task.py` | 402 | 17 | 任务 CRUD + SSE + 日志 |
| `routes_extraction_result.py` | 189 | 6 | 结果 CRUD + 落库 + 导出 |
| `routes_extraction_dag.py` | 111 | 1 | DAG AI 分析 |

#### P2 api/routes_crud.py（887 → 8 文件）

| 文件 | 行数 | 端点 | 职责 |
|------|------|------|------|
| `routes_crud.py` | 23 | — | 聚合入口 |
| `routes_crud_cache.py` | 101 | 8 | 语义缓存 + 查询历史 |
| `routes_crud_prompts.py` | 84 | 7 | Prompt 模板 CRUD |
| `routes_crud_insight.py` | 161 | 9 | 洞察模板 + 反馈 + 报告导出 |
| `routes_crud_userdata.py` | 251 | 20 | 收藏 + 分享 + 看板 |
| `routes_crud_conversations.py` | 82 | 6 | 多轮对话 CRUD |
| `routes_crud_training.py` | 131 | 9 | 标注 + Few-shot 示例 |
| `routes_crud_stats.py` | 74 | 9 | 监控统计 + 邮件 + 审计 |

#### P3 utils/doc_store.py（1099 → 3 文件）

| 文件 | 行数 | 职责 |
|------|------|------|
| `doc_store.py` | 613 | DocStore 核心 + DocEntry + 单例 |
| `doc_parser.py` | 259 | PDF/DOCX/XLSX/CSV/图片 OCR 全格式解析 |
| `doc_chunker.py` | 233 | BM25 关键词检索 + 语义分块 + 分隔符 |

### 变动统计

| 轮次 | 原文件 | 行数 | → 文件数 | 外部文件改动 |
|------|--------|------|----------|-------------|
| P0 | `extraction/engine.py` | 2038 | 1→4 | routes_extraction.py (2处), test_extraction.py (6处) |
| P1 | `api/routes_extraction.py` | 1229 | 1→7 | 0 |
| P2 | `api/routes_crud.py` | 887 | 1→8 | 0 |
| P3 | `utils/doc_store.py` | 1099 | 1→3 | engine.py (1处), test_doc_store.py (8处) |
| **合计** | **4 文件** | **5253** | **4→22** | **3 文件** |

- 净增代码：+60 行（全部为 import 声明）
- 删除代码：0 行（纯剪切-粘贴）
- 26 files changed, 3420 insertions(+), 3360 deletions(-)

### 验证

- ✅ 37 + 68 个 API 端点完整保留
- ✅ 26 + 21 个测试全部通过
- ✅ lint clean
- ✅ `api/routes.py` 零改动（主路由自动聚合子路由）

### P4 static/extraction.html（2857 行 → 2841 行）

采用依赖注入模式外提自包含函数块：

| 文件 | 行数 | 职责 |
|------|------|------|
| `extraction.html` | 2841 | 主页面，内联脚本减少 ~150 行 desk 函数 |
| `js/desk-octopus.js` | 405 | DeskOctopus 命名空间，审核工作台全部逻辑 |

**模式**：`DeskOctopus.init(ctx)` 注入所有 Vue refs，48 个代理函数保持模板绑定不变。全局事件（keydown/watch/setInterval）统一在 init() 内注册。

**后续**：其余自包含块（告警管理、调度策略、DAG 编排）可继续按此模式外提。远期可迁移至 Vite 组件化。
