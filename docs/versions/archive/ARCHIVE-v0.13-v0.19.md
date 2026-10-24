# 版本存档 · v0.13 – v0.19

> 2026-10-24 由 40 份逐版本发布记录合并（按版本号顺排，正文逐字保留，标题降一级）。
> 阶段性的叙述版见上级目录 `docs/versions/0X-*.md`。


---

<!-- ⬇️ 原 docs/versions/archive/v0.13.1.md -->

## v0.13.1 — 任务详情全面重构 + 落库增强 + 预览编辑 + 双向筛选 + 布局弹性化

> 基于 v0.12.9，任务详情页全面重构，落库逻辑修复增强，结果预览支持编辑与原文定位，配置↔任务双向筛选，表格布局弹性化。

---

### 改动总览

```
4 files changed, 215 insertions, 93 deletions
核心改动: extraction.html / routes_extraction.py / engine.py / store.py
```

---

### 一、任务详情页重构

#### 1.1 Z1 顶部栏

- 返回按钮：去掉 `btn-ghost`，改为状态对应色边框 + 浅色底 + 色字体
- 状态标签：去掉内嵌 `<span class="tag-dot">`，只留 CSS `::before` 圆点
- 操作按钮：全部改用 SVG 图标 + `tool-btn` 32px 高度
- 冲突策略选择器：点击弹出下拉菜单，当前项灰底加粗，hover 灰底

#### 1.2 Z3 统计卡片

8 张卡片缩减为 5 张一行：

| 卡片 | 渐变 | 左边栏 | 交互 |
|------|------|--------|------|
| 总数 | 灰蓝 | `#94a3b8` | 点击→全部结果 |
| 成功 | 绿 | `#6ee7b7` | 点击→筛选成功 |
| 失败 | 红 | `#fca5a5` + 脉冲动画 | 点击→筛选失败 |
| 待处理 | 紫 | `#a78bfa` | — |
| 性能(2×2) | 琥珀 | `#fcd34d` | 单条平均/模型耗时/处理速度/总耗时 |

所有卡片：对角渐变 + 发光投影 + 左边栏 + `::after` 装饰圆 + `position: relative`

#### 1.4 Z4 执行进度

- 总进度条移到四阶段上方：running→彩虹流动，completed→绿色，100%→右侧七彩星星 10×10px
- 四个阶段：绿/蓝靛/紫/橙，不落库时灰色+淡化
- 图标统一 SVG（`Icons.database` / `Icons.robot` / `Icons.search` / `Icons.save`）
- 间距统一 `gap: 10px`，进度条高度 6px
- 四阶段始终显示，即使 `total_count` 为 0

#### 1.5 Z5/Z6 内容区

- Z5/Z6 卡片改为 `card.fill` + `overflow:hidden`
- 子Tab栏 `flex-shrink:0`
- 内容区 `flex:1; min-height:0; overflow-y:auto` 弹性滚动
- 结果表每页 30→10 条
- 失败 tab 新增分页（10 条/页）
- 两处分页控件统一为任务中心风格
- 结果表格：固定行高 36px，提取结果单行截断，序号从 1 开始
- 表头全局 `position: sticky; top: 0; z-index: 5`
- 筛选项 emoji 换为实心圆点
- 全选：表头 checkbox 选当前页，右上角按钮选全部
- 导出：下拉菜单 4 种格式，浅蓝 hover
- 落库：浮动卡片（右下角滑入，5s 倒计时进度条，hover 暂停）
- 预览按钮：`Icons.edit` 取代 👁，落库按钮：`Icons.save` 取代 💾

---

### 二、落库增强

#### 2.1 后端修复

`POST /tasks/{id}/save` 核心 bug 修复：
- **之前**：忽略前端 `result_ids`，全量落库所有 success 结果
- **之后**：按 `result_ids` 过滤，仅落库选中条目

新增返回字段：
```json
{"status":"ok","saved":3,"failed":1,"table":"extract_result_xxx","detail":"2 条已落库、1 条提取失败"}
```

`_save_results_to_db` 新增可选 `result_ids` 参数。

#### 2.2 前端增强

预检选中条目：
- 已落库 → 跳过提示
- 提取失败 → 跳过提示
- 待确认 → 跳过提示
- 仅落库 `success` + `unsaved` 条目

#### 2.3 浮动卡片

右下角弹出，5 秒自动消失：
- 成功：`✅ 落库完成 — N 条已入库` + 副信息 + 警告列表 + 覆盖重试
- 失败：具体错误信息（API 错误体 + HTTP 状态码）
- CSS 动画：`slideUpIn` 300ms 滑入 + `stBar` 进度条

#### 2.4 冲突策略

- Z1 头部新增策略选择器（跳过/覆盖/追加）
- `PUT /tasks/{id}` 端点新增（之前不存在）
- 策略即时生效 + 持久化
- 覆盖重试：落库完成后有跳过项时显示链接，临时切换 overwrite 重试

---

### 三、结果预览增强

#### 3.1 标题图标

- 左半屏：`Icons.database` 红色 + "原始内容"
- 右半屏：`Icons.robot` 绿色 + "提取结果"
- 图标与文字间距 6px

#### 3.2 编辑按钮

编辑按钮改为 `.tool-btn` 28px，SVG 图标，保存按钮 `.tool-btn-primary` 32px

#### 3.3 原文搜索定位

编辑模式下，每个字段输入框右侧 `Icons.search` 图标：
- 点击→在左半屏原文搜索该字段值
- 逐次跳转：匹配 1→匹配 2→...→回到匹配 1
- 黄色 `<mark>` 高亮 + 自动滚动
- 关闭弹窗/切结果/切字段→自动清除

#### 3.4 编辑后落库

`saveResultEdit` 修复：编辑后重置 `saved_to_db: false`，确保下次落库时覆盖更新

---

### 四、双向筛选

| 方向 | 触发 | 效果 |
|------|------|------|
| 配置→任务 | 点击关联任务数 | 任务中心筛选该配置的任务 + 胶囊标签 |
| 任务→配置 | 点击配置名 | 配置列表仅显示该配置 + 高亮 + 胶囊标签 |

两端均有点 `×` 清除筛选恢复全部。

#### 4.1 后端

- `list_tasks` 新增 `config_id` 查询参数
- `list_configs` 返回 `enabled`/`last_called_at`/`rule_type`
- 任务列表返回 `exec_settings`（之前遗漏）
- 任务列表新增 `saved_count`（实际落库条目数）

---

### 五、任务中心表格新增列

| 列 | 数据来源 | 显示 |
|------|------|------|
| 落库 | `saved_count` | 绿色/灰色圆点 |
| 落库策略 | `exec_settings.conflict_strategy` | 跳过/覆盖/追加 |

---

### 六、后端新增端点

| 方法 | 路径 | 说明 |
|------|------|------|
| PUT | `/tasks/{task_id}` | 更新任务（之前不存在） |
| POST | `/configs/{config_id}/toggle` | 切换配置启用状态 |

---

### 七、前端基础设施

#### 7.1 tool-btn 按钮体系

```css
.tool-btn { height:32px; padding:0 12px; gap:6px; background:#f9fafb; border:1px solid #e5e7eb; border-radius:6px; font-size:13px; }
.tool-btn-primary { background:var(--c-accent); color:#fff; }
.tool-btn span { width:14px; height:14px; flex-shrink:0; }
```

#### 7.2 时间格式化

`fmtDateTime(ts)` → `YYYY-MM-DD` 12px + `HH:mm:ss` 10px 灰色

#### 7.3 API 错误信息

`api()` 函数增强：非 2xx 响应自动解析 JSON 错误体，携带 `status` 和 `detail`

---

### 八、修改文件清单

| 文件 | 改动 |
|------|------|
| `extraction/store.py` | ExtractionConfig 加 enabled/last_called_at，list_configs 排序，list_tasks 加 config_id |
| `api/routes_extraction.py` | list_configs 返回新字段，toggle 端点，PUT task，save 端点修复，list_tasks 返回 exec_settings+saved_count |
| `extraction/engine.py` | _save_results_to_db 加 result_ids，任务完成更新 last_called_at |
| `static/extraction.html` | 详情页重构/落库卡片/预览编辑/双向筛选/按钮体系/布局弹性/分页/表头吸顶 |

---

### 九、版本号

`pyproject.toml` → `0.13.1`

---

<!-- ⬇️ 原 docs/versions/archive/v0.13.4.md -->

## v0.13.4 — 系统设置 6 子页完整上线 + 告警/成本/审核/调度全面增强

> 基于 v0.13.3，系统设置 6 个子页全部完成，告警/成本/审核/调度 4 大模块深度补强。

---

### 改动总览

```
14 files changed, 1880 insertions, 18 deletions
新增: cost/store.py, review/store.py, schedule/store.py
新增: routes_cost.py, routes_review.py, routes_schedule.py
核心改动: extraction.html (前端) / engine.py (引擎钩子)
```

---

### 一、系统设置 — 6 子页全覆盖

| 子页 | PO 状态 | 说明 |
|------|:--:|------|
| 告警通知 | ✅ 完整 | 渠道配置 + 规则 CRUD + 3 步向导 + 历史 |
| 成本管理 | ✅ 完整 | 模型计费 + 统计 + 详情 + 趋势图 |
| 审核管理 | ✅ 完整 | 规则 + 审核员 + 统计 + 操作日志 |
| 调度管理 | ✅ 完整 | 策略 CRUD + DAG 编辑器 + 队列/限流 |
| 权限管理 | ✅ 完整 | 用户 CRUD + 角色管理 |
| 外观设置 | 🚧 占位 | 预留切换入口 |

---

### 二、告警通知增强

#### 2.1 渠道测试连接
- `POST /alerts/channels/{type}/test` — 实际调用发送器验证连通性
- 前端已在连接状态的渠道旁显示「测试」按钮

#### 2.2 告警历史筛选
- `GET /alerts/history?status/success/failed/suppressed&search=keyword`
- 前端历史卡片新增状态筛选下拉 + 搜索框

#### 2.3 规则拖拽排序
- 每行左侧 ▲▼ 上移/下移按钮
- `POST /alerts/rules/reorder` 批量更新 sort_order

#### 2.4 抑制/升级逻辑完善
- 升级阈值达到后放开抑制，允许通知更高级别接收人

#### 2.5 通知模板
- 变量提示 `{{taskName}} {{status}} {{time}} {{detailUrl}}`

---

### 三、成本管理增强

#### 3.1 批量操作栏
勾选行后底部浮现：
```
已选 3 项 [批量启用] [批量停用] [批量删除] [取消选择]
```

#### 3.2 卡片点击下钻
- 点「本月总成本」→ 成本明细
- 点「预警模型数」→ 筛选预警模型

#### 3.3 表格排序
名称/提供商/单价/本月成本列可点击升序/降序排列

#### 3.4 操作日志 Tab
详情面板第 5 个 Tab，通过审计模块记录配置变更

#### 3.5 成本趋势图
ECharts 折线图渲染最近 30 条成本记录

---

### 四、审核管理增强

#### 4.1 条件编辑器
- 动态多条件构建器（字段 + 运算符 + 值 + 添加/删除）
- 支持：置信度 / 提取字段 / 字段类型 / 任务类型 / 数据源大小

#### 4.2 审核触发引擎
`_trigger_review()` — 任务完成后异步检查审核规则：
- 作用域过滤 → 条件匹配 → 创建 ReviewRecord（状态：pending）

#### 4.3 审核状态流转 API
`PUT /api/v1/review/records/{record_id}` — 4 种操作：

| action | 效果 |
|------|------|
| `approve` | status→approved，记录耗时 |
| `correct` | status→corrected，修正写入结果 |
| `reject` | status→rejected，记录原因 |
| `transfer` | 转派，记录原审核人 |

#### 4.4 预览内审核
结果预览中待审核项 → 黄色提示栏 + [✅通过] [❌驳回] 按钮

---

### 五、调度管理增强

#### 5.1 优先级策略完整表单
- 默认优先级 + 继承 + 抢占(含子动作) + 多条件提升规则

#### 5.2 限流策略完整表单
- 维度(全局/用户/模型) + 最大并发 + 超限(排队/拒绝/降级) + 排队设置 + 预留槽位

#### 5.3 任务链 DAG 编辑器
- SVG 画布 + 5 种节点（开始/结束/提取/条件/重试）
- 拖拽移动 + 连线 + 节点配置 + 断点/重试设置
- 数据存于 `config.dag_nodes` + `config.dag_edges`

#### 5.4 定时预留策略完整表单
- 预留槽位 + 多时段配置(start/end/repeat)

#### 5.5 4 个 Tab 内容填充

| Tab | 原状态 | 现状态 |
|------|------|------|
| 优先级队列 | 空白 | 实时运行中/排队中任务列表 |
| 任务链 | 空白 | 任务链策略列表 |
| 限流配置 | 空白 | 限流策略表格 |
| 资源监控 | 空白 | 引导占位（运行时自动采集） |

---

### 六、权限管理

- 用户列表（调用 `/api/v1/admin/users`）
- 4 统计卡片：总用户/管理员/分析师/其他角色
- 添加/编辑/删除用户弹窗（角色/昵称/邮箱）
- 角色标签着色（管理员红/分析师蓝/编辑者绿）

---

### 七、后端新增端点

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/alerts/channels/{type}/test` | 渠道连接测试 |
| POST | `/alerts/rules/reorder` | 规则批量排序 |
| GET | `/alerts/history?status/search` | 历史筛选 |
| GET | `/cost/models` | 成本模型 CRUD |
| POST | `/cost/models` | 创建成本模型 |
| PUT | `/cost/models/{id}` | 更新成本模型 |
| DELETE | `/cost/models/{id}` | 删除成本模型 |
| GET | `/cost/stats` | 成本统计 |
| GET | `/cost/models/{id}/records` | 模型调用记录 |
| GET/POST/PUT/DELETE | `/review/*` | 审核规则/审核员 CRUD |
| PUT | `/review/records/{id}` | 审核操作(通过/驳回) |
| GET | `/review/stats` | 审核统计 |
| GET | `/review/logs` | 操作日志 |
| GET/POST/PUT/DELETE | `/schedule/*` | 调度策略 CRUD |

---

### 八、引擎钩子

```python
# engine.py — 任务完成后（均为异步不阻塞）：
_asyncio.create_task(check_and_trigger(task))     # 告警检查
_asyncio.create_task(_record_task_cost(task))     # 成本记录  
_asyncio.create_task(_trigger_review(task))       # 审核触发
```

---

### 九、修改文件清单

| 文件 | 改动 |
|------|------|
| `extraction.html` | 系统设置 6 子页 + 告警/成本/审核/调度增强 |
| `engine.py` | 成本记录 + 审核触发引擎钩子 |
| `config.py` | SMTP 全局配置字段 |
| `api/routes.py` | 注册 cost/review/schedule 路由 |
| `api/routes_alerts.py` | 渠道测试 + 历史筛选 + 合并逻辑 |
| `api/routes_cost.py` | 新增 — 成本模型 CRUD + 统计 + 明细 |
| `api/routes_review.py` | 新增 — 审核规则/审核员 CRUD + 流转 |
| `api/routes_schedule.py` | 新增 — 调度策略 CRUD + 队列/统计 |
| `alerts/senders.py` | 飞书发送器 + 邮件 SMTP + 短信阿里云 |
| `alerts/store.py` | 渠道持久化修复 + 飞书 |
| `alerts/trigger.py` | 抑制/升级逻辑完善 |
| `cost/store.py` | 新增 — 成本模型 + 记录数据模型 |
| `review/store.py` | 新增 — 审核规则/审核员/记录/日志 |
| `schedule/store.py` | 新增 — 调度策略数据模型 |
| `utils/log_setup.py` | TimedRotatingFileHandler 文件日志 |

---

### 十、版本号

`pyproject.toml` → `0.13.4`

---

<!-- ⬇️ 原 docs/versions/archive/v0.13.5.md -->

## v0.13.5 — 告警通知 UI 全面升级 + 调度引擎 + 文件夹上传 + PDF 解析修复

> 基于 v0.13.4，告警通知页视觉重构，调度引擎正式接入，文件夹上传，扫描件 PDF 错误提示修复。

---

### 一、告警通知 UI 全面升级

#### 1.1 通知渠道卡片化

5 种渠道从列表行改为**模型卡片风格**：

| 渠道 | 颜色 | 八爪鱼图标 | 状态 |
|------|------|------|------|
| 企业微信 | 绿 `#10b981` | `octoHappy` | 启用+已连接/连接失败/未测试 |
| 飞书 | 蓝 `#3b82f6` | `octoFast` | 同上 |
| 邮件 | 橙 `#f59e0b` | `octoWork` | 同上 |
| Webhook | 紫 `#8b5cf6` | `octoThink` | 同上 |
| 短信 | 红 `#ef4444` | `octoCurl` | 同上 |

视觉特征：
- 对角渐变背景（连接态深，未连接态浅）
- 彩色发光投影（连接态）
- hover 上浮 `scale(1.02)` + 阴影加深
- 八爪鱼 SVG 图标三态着色（绿/红/灰）
- 状态圆点三态（绿+呼吸光/红/灰）
- 卡片文字：名称 14px + 状态 11px

#### 1.2 渠道配置弹窗优化

- 标题栏：窄化（`padding:8px 16px`），卡片同色渐变背景 + 2px 彩色底边
- 敏感字段默认隐藏（`Icons.eye` SVG 切换显示/隐藏）
- 飞书签名密钥支持
- Webhook 完整配置：请求方式（GET/POST/PUT）+ 地址 + 请求头 JSON + 请求体模板 + 变量提示
- 短信开通提示已移入弹窗（之前是卡片下方横幅）
- 弹窗内「测试连接」按钮 + 左侧实时显示结果（✅/❌）

#### 1.3 渠道测试连接

- 后端 `POST /alerts/channels/{type}/test` 调用真实发送器
- 前端三个关键修复：
  1. `loadAlertData()` 冲掉测试结果 → 改为本地更新 + 后端持久化
  2. 测试失败不设 `connected=false` → 已修复
  3. 弹窗副本与卡片数据源不同步 → 测试后 `loadAlertData()` 刷新

#### 1.4 告警规则表格优化

- 列宽重分配：名称 200 / 类型 100 居中 / 条件 150 居中 / 渠道 120 居中 / 状态 80 居中 / 操作 120 右对齐
- 标题栏新增搜索框 + 触发类型筛选下拉
- 操作按钮从竖排改为横排
- 状态列：圆点 + 文字（启用/停用）
- 排序箭头移入名称列
- 4 种触发条件完整配置表单：

| 类型 | 表单字段 |
|------|------|
| 任务状态 | 多选：失败/完成/部分完成 |
| 执行指标 | 指标 + 运算符 + 阈值 + 单位 |
| 结果质量 | 置信度 + 运算符 + 阈值% |
| 资源用量 | Token 消耗 + 阈值 |

#### 1.5 模板变量修复

- 问题：前端存模板用 `[taskName]` 方括号，后端 `_build_message` 用 `{{taskName}}` 双花括号替换，根本没对上
- 修复：统一为 `{{taskName}}` / `{{status}}` / `{{time}}` / `{{detailUrl}}`
- 提示区显示变量说明（`v-pre` 防止 Vue 误编译）

#### 1.6 卡片点击交互

全部 5 张卡片点击打开配置弹窗（短信也一致），去掉了卡片上的配置/测试按钮。

---

### 二、调度引擎

#### 2.1 ScheduleEngine 实现

```
任务提交 → ScheduleEngine.enqueue()
  ├─ 限流检查（全局上限 + 预留槽位）
  ├─ 有空位 → 直接执行
  └─ 无空位 → asyncio.PriorityQueue 排队

后台 _dequeue_loop()
  └─ 等待空位 → 取最高优先级 → ExtractionEngine.run_task()

任务完成 → task_done() → 释放槽位 → 循环继续
```

新增文件：`schedule/engine.py`（200+ 行）

#### 2.2 集成到 ExtractionEngine

- `run_task()` 入口接入调度：优先读取策略中的默认优先级 → `sched.enqueue()` → 有空位直接跑，无空位排队
- `finally` 块中调用 `sched.task_done()` 释放槽位
- `main.py` lifespan 中启动调度器 + 注入执行回调

#### 2.3 前端联动

- 限流配置 Tab：实时水位面板（当前并发/最大并发/排队数/利用率）
- 队列 API 返回真实调度状态
- 资源监控 Tab：24h ECharts 柱状图 + Top 5 用户排行

---

### 三、文件夹上传

#### 3.1 功能

新建任务时，文件上传区改为双栏：
- 📄 **选择文件** — 单/多文件上传（拖拽或点击），最多 100 个
- 📁 **选择文件夹** — `webkitdirectory` 属性，浏览器递归选取整个文件夹

#### 3.2 实现

```html
<input type="file" ref="folderInput" webkitdirectory @change="handleFolder">
```

`handleFolder` 拿到 `e.target.files` → `addFiles(Array.from(files))`

---

### 四、PDF 扫描件错误修复

#### 问题

扫描件 PDF → PyMuPDF 成功打开但无文字 → 抛 `RuntimeError("PDF 无文字内容")` → 降级 pypdf → pypdf 没装 → ImportError → **用户看到误导提示"请安装 PyMuPDF"**，而非"这是扫描件"。

#### 修复

`_parse_pdf` 中：
- PyMuPDF 返回"无文字内容"时 → `break` 跳出循环，不试 pypdf
- 错误消息改为：`"PDF 为扫描件或纯图片，无文字内容，建议使用 OCR 处理后重试"`
- pypdf 也抛出相同错误时同样处理

---

### 五、修改文件清单

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | 告警页重构（卡片化/三态/图标/筛选/列宽/配置弹窗/测试逻辑）+ 调度前端 + 文件夹上传 |
| `alerts/senders.py` | Webhook 完整请求配置 + 飞书签名 + 模板变量替换 |
| `alerts/store.py` | SMTP 同步不再自动标 connected=true |
| `schedule/engine.py` | **新增** 调度引擎核心 |
| `schedule/__init__.py` | 导出 ScheduleEngine |
| `extraction/engine.py` | run_task 接入调度 + task_done |
| `api/routes_schedule.py` | 队列/统计 API 返回真实数据 |
| `main.py` | lifespan 启动调度引擎 |
| `utils/doc_store.py` | PDF 扫描件错误消息修复 |

---

### 六、版本号

`pyproject.toml` → `0.13.5`

---

<!-- ⬇️ 原 docs/versions/archive/v0.13.6.md -->

## v0.13.6 — 智能提取体验优化：日志增强、限流修复、云端解析改进、UI 完善

> 基于 v0.13.5，执行日志全面增强、本地限流绕过、云端解析 source_content 修复、UI 图标 SVG 化与布局优化。

---

### 一、执行日志全面增强

#### 1.1 问题

之前任务执行日志窗口信息极少：仅记录每 20 条成功、失败和关键阶段节点。大量 `logger.info/warning/error` 调用（50+ 处）只输出到控制台，前端完全看不到。排查问题时无从下手。

#### 1.2 方案

新增双写方法，所有日志同时输出到控制台 + 前端任务日志窗口：

- `ExtractionEngine._emit_log(level, msg)` — 引擎层双写，通过 `_current_task` 引用当前任务
- `_PowerAgentLLM._plog(level, msg)` — PA 适配器双写，通过 `log_cb` 回调投递

#### 1.3 改造范围

| 模块 | 日志数量 | 新增内容 |
|------|---------|---------|
| `_execute` | 6 处 | 任务启动详情、预估计数、数据源读取、落库结果 |
| `_extract_one` | 7 处 | 每次 LLM 调用/返回（模型名、prompt 预览、耗时、响应预览）、JSON 解析失败、最终失败 |
| `_read_files` / `_read_db` / `_count_source` | 10 处 | 文件解析状态、DB SQL、Excel/CSV 行数估算 |
| `_save_results_to_db` | 4 处 | 建表、每条落库、写回 |
| `_PowerAgentLLM` | 11 处 | Token 获取/刷新、文件上传、推理请求/响应/失败 |

#### 1.4 降噪

- 去掉了 `_emit_log` 与 `_log` 重复调用
- 后端 uvicorn `log_level` 从 `info` 改为 `warning`，静音 HTTP access log
- 前端任务列表轮询间隔从 1s 拉长到 3s，减少 2/3 请求量

---

### 二、速率限制本地绕过

#### 2.1 问题

前端同时加载多个 API + 1s 轮询 = 每分钟 180+ 请求，超过 120/min 限制。本地开发频繁触发 429 Too Many Requests。

```
速率限制触发: IP=127.0.0.1, 120/120
GET /api/v1/extraction/stats/overview HTTP/1.1 429
GET /api/v1/review/records?limit=500 HTTP/1.1 429
```

#### 2.2 修复

`RateLimitMiddleware.dispatch()` 中增加本地回环地址白名单：

```python
# 先通过 X-Forwarded-For 获取真实 IP（反向代理场景）
# 再判断真实 IP 是否为 localhost，是则放行
if client_ip in ("127.0.0.1", "localhost", "testclient"):
    return await call_next(request)
```

本地开发不限流，部署后外部请求依然受 120/min 保护。

---

### 三、云端解析 source_content 修复

#### 3.1 问题

云端模式（`parse_mode=cloud`）下，`_read_files` 跳过本地文本解析，直接上传原始文件到 PA 平台。结果中 `source_content` 仅存储占位字符串 `"[云端解析] 文件: xxx.pdf"`，用户查看任务结果时看不到原始内容。

#### 3.2 修复

云端模式下仍调用 `ds.get_content(fid)` 做本地文本解析，存入 `source_content` 用于前端回溯。PA prompt 保持轻量（仅字段定义，不传文件全文），PA 平台通过已上传的文件自行解析。

---

### 四、PA Token 重试机制精简

#### 4.1 问题

PA 调用的重试逻辑分三层，401 场景被 Layer 2（ainvoke 内部重试）和 Layer 3（_extract_one 外层重试）叠加重试，冗余。

#### 4.2 修复

```
之前：Layer 1 (token获取 3次) + Layer 2 (401内部重试1次) + Layer 3 (外层指数退避)
之后：Layer 1 (token获取 3次) + Layer 2 (401仅刷新token+抛异常) + Layer 3 (统一重试)
```

`ainvoke` / `upload_file` 401 时强制刷新 token 后直接 `raise_for_status()`，不内部重试，交给 Layer 3 统一处理。

---

### 五、UI 图标 SVG 化

#### 5.1 结果预览面板

| 位置 | 之前 | 之后 |
|------|------|------|
| 待审核状态 | ⏳ emoji | `Icons.approval` SVG |
| 驳回按钮 | `Icons.trash` 🗑️ | `Icons.close` ✕ |
| 背景 | 纯色 `#fffbeb` | 微渐变 |
| 待审核卡片整体 | 内联样式散落 | 统一风格 |

#### 5.2 失败子页

| 位置 | 之前 | 之后 |
|------|------|------|
| 重试按钮 | 🔄 emoji | `Icons.restart` SVG |
| 下载按钮 | 📥 emoji | `Icons.download` SVG |

#### 5.3 文件夹上传

- 📁 emoji → `Icons.folderOpen` SVG

---

### 六、结果预览面板布局修复

#### 6.1 问题

原始内容 / 提取结果对比面板使用 `grid-template-columns: 1fr 1fr`，但因提取结果中存在无断行长字符串且 CSS Grid 默认 `min-width: auto`，结果面板被撑到 80% 宽度。

#### 6.2 修复

```css
.result-compare > * { min-width: 0; overflow: hidden; }
.result-panel { word-break: break-word; overflow-wrap: anywhere; }
```

两列严格 1:1，长字符串在任意位置断行。

---

### 七、性能分析耗时分布优化

横坐标分档从过细的毫秒级改为适合 LLM 调用的分布：

| 档位 | 之前 | 之后 |
|------|------|------|
| 1 | 0-100ms | 0-500ms |
| 2 | 100-300ms | 500ms-1s |
| 3 | 300-500ms | 1s-30s |
| 4 | 500ms-1s | 30s-1m |
| 5 | >1s | >1m |

---

### 八、文件夹上传弹窗优化

#### 8.1 问题

`<input webkitdirectory>` 触发浏览器安全确认弹窗（"将 N 个文件上传到此网站？"），无法跳过。

#### 8.2 修复

优先使用 File System Access API `showDirectoryPicker()`（无确认弹窗，现代浏览器均支持），不支持时才降级到 `webkitdirectory`。

---

### 九、修改文件清单

| 文件 | 改动 |
|------|------|
| `extraction/engine.py` | 日志双写（`_emit_log`/`_plog`）、云端解析 source_content 修复、PA 重试精简 |
| `middleware/rate_limit.py` | localhost 不限流白名单 |
| `static/extraction.html` | SVG 图标替换、面板宽度修复、耗时分布优化、文件夹上传 API 升级、轮询间隔 1s→3s |
| `main.py` | uvicorn log_level info→warning |

---

### 十、版本号

`pyproject.toml` → `0.13.6`

---

<!-- ⬇️ 原 docs/versions/archive/v0.13.7.md -->

## v0.13.7 — 结果预览页三栏布局重构

> 基于 v0.13.6，结果预览弹窗重构为对照/三栏双模式 + JSON 语法高亮 + 零预设字段解析。

---

### 一、结果预览页重构

#### 1.1 双视图模式

标题栏新增 Segmented Control（对照 | 三栏），替代原有单一左右对照布局。

| 模式 | 布局 | 左栏 | 中栏 | 右栏 |
|------|------|------|------|------|
| 对照 | 两栏 50/50 | 原始内容 | — | 模型输出（格式化 JSON） |
| 三栏 | 33% / 34% / 33% | 原始内容 | 提取字段 | 模型输出（格式化 JSON） |

#### 1.2 弹窗规格调整

| 属性 | 之前 | 之后 |
|------|------|------|
| 宽度 | `min(1200px, 94vw)` | `min(1300px, 94vw)` |
| 高度 | `max-height: 90vh` | `90vh` 固定 |
| 面板高度 | `max-height` 随内容 | flex 填满，独立滚动 |

#### 1.3 三栏布局

```
┌─────────────┬──────────────┬─────────────┐
│ 原始内容     │ 提取字段      │ 模型输出     │
│ ~413px      │ ~426px       │ ~413px      │
│ × ~872px    │ × ~872px     │ × ~872px    │
│ 浅灰底      │ 白底          │ 深色底       │
│ col-original│ col-fields   │ col-json    │
└─────────────┴──────────────┴─────────────┘
```

每栏结构统一为 `col-header` + `col-scroll`（flex:1, overflow-y:auto），各自独立滚动。

---

### 二、模型输出 JSON 语法高亮

#### 2.1 数据来源

右栏取 `previewItem.raw_response`（LLM 原始返回）。

#### 2.2 渲染

- `JSON.parse` → `JSON.stringify(obj, null, 2)` 格式化
- `syntaxHighlight()` 正则分色：

| 元素 | 颜色 |
|------|------|
| Key | `#82aaff` |
| String | `#c3e88d` |
| Number | `#f78c6c` |
| Boolean/Null | `#ff5370` |

- 复制按钮 → `navigator.clipboard.writeText()` + Toast

---

### 三、零预设字段解析

#### 3.1 问题

当提取配置无字段定义时，LLM 返回的 JSON 结构直接显示为 `_raw_output` 字符串，可读性差。

#### 3.2 方案

`previewFieldDefs` computed 新增零预设解析路径：

1. **有配置字段** → 按配置顺序 + label 展示
2. **无配置、raw_response 是合法 JSON** → `_buildGroups()` 自动解析 JSON 树结构
3. **兜底** → 用 extracted 原始 key 展示

#### 3.3 分组规则

| JSON 路径 | 推断分组 |
|-----------|---------|
| `fund_flow.bank_transfer.0.suspect_bank_card` | `bank_transfer` |
| `personnel_flow.suspect_other_information.1.name` | `suspect_other_information` |
| `crime_method` | `crime_method` |

- 取路径第二段 key 作为分组名（一段 key 则即为分组名）
- snake_case 下划线替换为空格作为字段标签
- 数组元素自动生成 `#1` `#2` `#3` 序号
- `null`/`undefined` 展示为 `-`

#### 3.4 中栏样式

- 分组标题：蓝色文字 + 浅蓝背景（`#4a6cf7` / `#f0f3ff`）
- 字段标签：等宽字体（SF Mono），`min-width: 100px`
- 字段值：`word-break: break-all`
- 置信度圆点：绿/黄/红，8px 直径

---

### 四、侧边栏导航图标修复

图标均为 SVG（`Icons.*`），不再使用 emoji。

---

### 五、修改文件清单

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | 结果预览 Modal 重构：双模式切换、三栏布局、JSON 语法高亮、零预设字段解析、CSS 新增 ~80 行 |

---

### 六、版本号

`v0.13.7`

---

<!-- ⬇️ 原 docs/versions/archive/v0.13.8.md -->

## v0.13.8 — 三栏结果预览优化：零预设分组解析、源文高亮、编辑同步JSON

> 基于 v0.13.7，三栏模式下中间栏零预设 JSON 自动分组渲染、左栏源文提取高亮、编辑实时同步右栏 JSON、行内保存。

---

### 一、零预设分组解析增强

#### 1.1 解析逻辑修正

`previewFieldDefs` 零预设路径不再依赖 `extracted` 状态判断，始终从 `raw_response` 解析 JSON 树结构。

| 场景 | 渲染来源 |
|------|---------|
| 有配置字段 | 配置驱动（label + 顺序） |
| 无配置、raw_response 合法 JSON | `_buildGroups()` 分组渲染 |
| 兜底 | extracted 原始 key |

#### 1.2 分组与字段渲染

- 分组标题：蓝色左边条 + 13px 加粗深蓝字
- 数组序号：pill 标签样式（`#1` `#2`）
- 字段标签：11px `#999` 等宽字体
- 字段值：13px `#1f2937` 常规字体
- 长值：单行省略 `...`，点击展开/收起
- 置信度：绿/黄/红圆点

---

### 二、源文自动高亮

#### 2.1 实现

`highlightedSource` computed 遍历所有提取字段值，在原文中匹配并加 `<mark class="src-extracted">` 黄色背景。

#### 2.2 效果

左栏原始内容中已被提取的文本自动标黄底 `#fff3cd`，左右对照时一眼辨识。

---

### 三、编辑实时同步右栏 JSON

#### 3.1 数据结构

`syncJsonFromExtracted()` + `_deepMerge()` 将编辑后的叶子值 deep-merge 回原始 `raw_response` JSON 结构，保持嵌套层级和数组不变。

#### 3.2 持久化

保存时 POST 同时提交 `extracted` + `raw_response`，后端 `update_result` → `r.update(data)` 双字段持久化。

#### 3.3 初始化

`previewResult` 打开零预设结果时，`_initExtracted()` 自动将 `raw_response` 解析值写入 `extracted`，保证编辑框有初始值。

---

### 四、行内保存

#### 4.1 改动

去掉底部全局"保存修改"按钮，改为每行输入框右侧 ✓ SVG 图标 + Enter 快捷键。

```
[victim account] [1289821028@qq.com  ] [✓] [●] [🔍]
                   ↑ input            ↑ 点击/Enter 保存
```

- 点 ✓ → `saveResultEdit()` → sync + POST
- 按 Enter → `saveResultEdit()` → sync + POST
- 不需要滚到底部

---

### 五、交互优化

#### 5.1 🔍 定位高亮

点击字段 🔍 图标 → 左栏原文滚动到匹配处，图标变蓝色标识当前激活字段。

#### 5.2 hover 效果

- 字段行 hover → 浅蓝背景
- 🔍 图标 hover → 完全显示（默认半透明）

---

### 六、其他修复

| 问题 | 修复 |
|------|------|
| `source_content` 截断 2000 字符 | → 50000 字符 |
| uvicorn access log 刷屏 | `access_log=False` + logger handler 清理 |
| 对照模式 JSON 不随导航更新 | `navPreview` 中调用 `formatJsonOutput` |
| 编辑时中栏回退成 JSON | `previewFieldDefs` 始终从 `raw_response` 解析 |

---

### 七、修改文件清单

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | 零预设分组、源文高亮、编辑同步、行内保存、交互优化 |
| `extraction/engine.py` | source_content 截断 2000→50000 |
| `main.py` | uvicorn access_log=False |

---

### 八、版本号

`v0.13.8`

---

<!-- ⬇️ 原 docs/versions/archive/v0.13.9.md -->

## v0.13.9 — Markdown 渲染与编辑、输出类型标识、交互优化

> 基于 v0.13.8，中栏新增 Markdown 渲染模式、编辑支持、输出类型自动识别与标识、图标修复及交互细节优化。

---

### 一、Markdown 渲染与编辑

#### 1.1 自动识别

`isMarkdownMode` 判断：`raw_response` 非合法 JSON → Markdown 模式。

#### 1.2 中栏渲染

Markdown 模式下中栏标题自动切换为"输出渲染"，内容由 `marked.parse()` 渲染，支持 h1-h3、代码块、列表、引用等标准 MD 语法。

#### 1.3 编辑支持

- 非编辑态：渲染 Markdown HTML
- 编辑态：textarea 直接编辑原始 MD 文本
- 编辑时实时更新右栏显示
- 点 ✓ 或 Enter 保存持久化

---

### 二、输出类型标识

#### 2.1 后端日志

每条 LLM 返回后在执行日志中新增输出类型判断：

```
[提取] 输出类型 [file:xxx.pdf]: JSON
[提取] 输出类型 [file:xxx.txt]: Markdown/文本
```

#### 2.2 右栏标题

右栏标题自动标识输出类型：

| 类型 | 图标 | 标题 |
|------|------|------|
| JSON | `{ }` | 模型输出-JSON |
| Markdown | 文件 | 模型输出-MD |

---

### 三、图标修复

#### 3.1 `Icons.code` 修复

原定义 `polyline` 标签混入 `M`/`l` 路径命令导致浏览器解析失败，拆为两个标准 polyline。

#### 3.2 新增 `Icons.json`

新增 `{ }` 花括号图标用于 JSON 类型标识。

#### 3.3 SVG 颜色统一

三栏标题 SVG 统一去掉内联颜色，间距调整为 `gap: 8px`。右栏深色底 SVG 使用 `color: #c8ccd4`。

---

### 四、交互优化

| 优化 | 说明 |
|------|------|
| 全局编辑按钮移除 | 编辑仅在中栏有效，删除标题栏编辑按钮 |
| 行内保存 | 每行 ✓ + Enter 保存，不再需要滚到底部 |
| 长值展开 | `expandedKeys` reactive 追踪展开状态 |
| v-if/v-else 修正 | Markdown/JSON 两种模式互斥渲染 |

---

### 五、修改文件清单

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | Markdown 渲染编辑、输出类型标识、交互优化 |
| `static/js/icons.js` | `code` 图标修复 + 新增 `json` 图标 |
| `extraction/engine.py` | 输出类型日志 |

---

### 六、版本号

`v0.13.9`

---

<!-- ⬇️ 原 docs/versions/archive/v0.13.10.md -->

## v0.13.10 — 告警通知页面重构：左右分栏 + 时序日志 + 多条件组合 + 联动筛选

> 基于 v0.13.9，告警通知页面整体重构为左右分栏布局、告警历史改为时序日志面板、规则编辑升级为多条件 AND/OR 组合、新增左右联动筛选、后端匹配逻辑同步升级。

---

### 一、页面布局重构：纵向堆叠 → 左右分栏

#### 1.1 布局变化

```
之前（纵向三层）                   之后（左右分栏 + 拖拽分割线）
┌──────────────────┐             ┌─────────────────────────┐
│ 通知渠道卡片      │             │ 通知渠道卡片（通栏）      │
├──────────────────┤             ├────────────┬────────────┤
│ 告警规则表格      │             │ 告警规则    │ 告警日志    │
│                  │             │ 2/3        │ 1/3        │
├──────────────────┤             │ ← 可拖拽 → │ 时序流     │
│ 告警历史表格      │             └────────────┴────────────┘
└──────────────────┘
```

- CSS Grid 左右分栏，默认比例 67/33
- 中间可拖拽分割线，最小宽度 320px
- ＜1440px 自动切换上下堆叠布局

#### 1.2 遇到的问题：sticky 标题栏不生效

**现象**：告警历史工具栏设置 `position: sticky` 后无法固定。

**排查**：sticky 要求从目标元素到根元素的所有祖先容器 `overflow` 均为 `visible`（默认值）。但 `.split-pane`、`.split-right`、`.card` 均设置了 `overflow: hidden`，整条祖先链被阻断。

**方案**：将标题栏从 `.card` 内部移出，作为 `.split-right` 的独立子元素（`flex-shrink: 0`），内容区用 `.card.fill` 承接。不再依赖 sticky 定位，天然固定。

---

### 二、告警历史：表格 → 时序日志面板

#### 2.1 改造点

| 模块 | 之前 | 之后 |
|------|------|------|
| 展示形式 | 多列表格 | 单行时序日志流 |
| 筛选栏 | 搜索框 + 状态筛选 | 时间快捷 + 状态 + 渠道筛选 |
| 状态标识 | 文字标签 | 绿/红实心圆点 |
| 操作列 | 可见 | hover 时浮出 |
| 导出按钮 | emoji | SVG 图标 |
| 空状态 | 一行灰字 | 图标 + 文案 + 重置链接 |

#### 2.2 样式

```
[07-25 00:09] | 邮件 | ● | 大市局好看 | 任务执行部分完成... | [详情][重发]
              ↑灰色    ↑绿/红   ↑加粗        ↑截断+hover气泡    ↑hover浮出
```

失败条目整行浅红底色（`#fef2f2`），成功条目正常白色。

---

### 三、左右联动筛选

点击左侧规则行 → 右侧自动过滤只显示该规则的告警日志，行高亮蓝色底。
再点同一行取消筛选。切出告警 Tab 自动清空。

实现：`selectedRuleName` ref → `filteredAlertHistory` computed 联动过滤。

---

### 四、规则编辑弹窗：多条件组合

#### 4.1 改造点

| 能力 | 之前 | 之后 |
|------|------|------|
| 条件数量 | 1 条单选 | 1-8 条动态增删 |
| 逻辑组合 | 无 | AND / OR |
| 任务状态 | 仅选状态 | 状态 + 运算符 + 百分比阈值 |
| 执行指标 | 固定秒/毫秒 | 指标联动单位（ms/s/min/条） |

#### 4.2 步骤条

弹窗顶部新增三段步骤进度条：① 配置触发条件 → ② 通知方式 → ③ 高级设置，可点击跳转。

#### 4.3 遇到的 Bug：编辑保存后不持久化

**现象**：编辑规则保存后重新打开，条件丢失。

**排查**：
1. 前端 `conditions` 数组提交正常
2. 后端 `AlertRule` dataclass 缺少 `conditions` 字段
3. `_save_rules` 序列化时未包含 `conditions`

**修复**：`AlertRule` 新增 `conditions: list` 字段，`_save_rules` 序列化时输出。

---

### 五、后端匹配逻辑升级

`_match_condition` 新增多条件路径：

```
新版 conditions 数组 → 逐条 _match_single_cond → AND/OR 组合
旧版 trigger_type     → 兼容降级
```

#### 5.1 任务状态百分比阈值

之前仅检查 `task.status in ["failed"]`。现在支持：

```
"失败 > 50%" → 总任务 100 条，失败超过 50 条才触发
```

---

### 六、告警规则表格优化

| 优化 | 说明 |
|------|------|
| 筛选栏 | 新增状态、渠道、触发类型筛选 + 搜索 |
| 复选框 + 批量操作 | 全选 → 批量启用/禁用/删除 |
| 状态列 | 文字 → Switch 开关，点击即切换 |
| 操作列 | 新增复制规则按钮 |
| 删除 | 二次确认弹窗 |
| 空状态 | 图标 + 文案 + 新建按钮 |

---

### 七、按钮 SVG 对齐修复

**问题**：按钮内 SVG 图标与文字无间距、不垂直居中。

**根因**：
1. `v-html` 拼接 SVG 和文字破坏了 flex `gap`
2. span 包裹层限制了 SVG 尺寸（`width:10px` vs 实际 18px）

**方案**：
1. span 不设 `width/height`，仅 `display:inline-flex`
2. 文字作为独立 flex 子节点，`gap:7px` 生效
3. `align-items:center` 垂直居中

---

### 八、icons.js 缓存问题

**问题**：新增 `Icons.json` 后 JSON 模式 SVG 不显示。

**根因**：`<script src="icons.js?v=20250719c">` 版本号未更新，浏览器缓存了旧版文件（不含 `Icons.json`）。

**修复**：版本号改为 `?v=20250725`。

---

### 九、修改文件清单

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | 左右分栏布局、时序日志面板、多条件弹窗、联动筛选、表格优化、SVG 修复 |
| `alerts/store.py` | AlertRule 新增 conditions 字段 + 序列化 |
| `alerts/trigger.py` | 多条件 AND/OR 匹配 + 百分比阈值 |

---

### 十、版本号

`v0.13.10`

---

<!-- ⬇️ 原 docs/versions/archive/v0.13.11.md -->

## v0.13.11 — 告警匹配逻辑全面修复：多条件持久化 + 占比判断 + 单位换算 + 置信度/Token 统计 + 通知格式修复

> 基于 v0.13.10，修复告警规则多条件持久化三段缺失、条件匹配逻辑错误、执行指标单位不一致、结果质量与资源用量假数据、通知模板换行失效、飞书推送兼容性等问题。

---

### 一、多条件持久化三段缺失

#### 问题

编辑告警规则多条件后保存，重新打开只剩第一条。

#### 排查

`conditions` 字段在三个独立环节被静默丢弃：

| 环节 | 位置 | 原因 |
|------|------|------|
| 创建规则 | `create_rule` API | 构造函数逐字段传参，漏了 `conditions` |
| 更新规则 | `update_rule` store | `allowed` 白名单不含 `conditions` |
| 读取规则 | `list_rules` API | 返回字段列表不含 `conditions` |

虽然 `_save_rules` 序列化已包含，但创建/更新/读取三条路径均不通过，前端永远拿到空数组。

#### 修复

三处补齐 `conditions`：
- `create_rule` 构造函数加 `conditions=body.get("conditions", [])`
- `update_rule` allowed 集合加 `"conditions"`
- `list_rules` 返回值加 `"conditions": r.conditions`

---

### 二、任务状态占比判断逻辑错误

#### 问题

设置了"失败 > 30%"，任务 3/5 失败（60%）却不触发。

#### 排查

旧代码要求 `task.status == status`（精确匹配），规则设 `status='failed'` 但任务状态是 `partial`，被第一行直接 `return False`。

```python
if task.status != status:
    return False  # ← partial ≠ failed → 直接阻断
```

#### 修复

有阈值时不要求任务状态精确匹配，`status` 字段仅用于选择统计指标：

```
有阈值 → 统计对应占比（失败数/完成数/部分数 ÷ 总数 × 100）
无阈值 → 精确匹配任务状态
```

---

### 三、执行指标单位不一致

#### 问题

前端可选 ms/s/min/条，后端固定按秒比较。选"10ms"时和"10秒"的原始值一样。

#### 修复

`_get_metric_value` 新增 `unit` 参数，按单位换算：
- ms → 原始值 / 1000
- s → 原始值 / 1000
- min → 原始值 / 60000
- items → 直接返回

---

### 四、结果质量与资源用量假数据

#### 问题

- 置信度检查：`_get_quality_value` 硬编码返回 `100.0`，永远不触发
- Token 消耗：直接 `return False`，永远不触发

#### 修复

- `_get_quality_value`：遍历 results 计算所有字段置信度均值 × 100
- `_get_resource_value`：遍历 results 累加 `token_usage`

---

### 五、告警通知模板换行失效

#### 问题

企业微信推送消息中 `\n` 显示为字面文本，没有换行。

#### 排查

JS 源码 `\\n` 产生字面量 `\n`（反斜杠+n），经 JSON 传输后到 Python 仍是字面量，不会变成真实换行符。

#### 修复

1. 前端默认模板改用 JS 模板字符串（真实换行）
2. `_build_message` 加兜底：最后 `tmpl.replace("\\n", "\n")` 兼容旧数据

---

### 六、飞书推送失败

#### 问题

飞书渠道测试通过，但告警推送失败。

#### 排查

飞书响应有 V1/V2 两种格式（`code` vs `StatusCode`），原代码只判断了 `code == 0`，V1 格式被误判为失败。

#### 修复

同时兼容 `resp_body.get("code") == 0` 和 `resp_body.get("StatusCode") == 0`，并加详细日志。

---

### 七、平均耗时改为算术平均

`avg_duration_ms` 从 EMA（指数移动平均）改为算术平均（总耗时 ÷ 已处理条数），更直观。

---

### 八、其他修复

| 问题 | 修复 |
|------|------|
| 告警规则排序 | `sort_order` → `created_at` 降序，最新在前 |
| 规则表格列 | 新增"创建时间"列，名称限宽 120px |
| 联动冲突 | 勾选框/开关/操作按钮加 `@click.stop` |
| 删除弹窗 | 去掉 `confirm()` 原生弹窗，靠按钮变红二次确认 |

---

### 九、修改文件清单

| 文件 | 改动 |
|------|------|
| `alerts/trigger.py` | 占比判断修复、单位换算、置信度/Token 统计、换行兜底 |
| `alerts/store.py` | `conditions` 字段 allowed + 序列化 + 排序 |
| `alerts/senders.py` | 飞书 V1/V2 兼容 + 日志 |
| `api/routes_alerts.py` | `conditions` 创建/返回补齐、默认模板换行 |
| `extraction/engine.py` | 平均耗时 EMA → 算术平均 |
| `static/extraction.html` | 规则表格优化、checkbox 冒泡修复、模板换行 |

---

### 十、版本号

`v0.13.11`

---

<!-- ⬇️ 原 docs/versions/archive/v0.14.1.md -->

## v0.14.1 — 告警条件分组模式 + 侧边栏拖拽 + 备案号 + 成本模块修复

> 基于 v0.13.11，告警规则条件编辑重构为分组卡片模式（组内 AND、组间 OR），侧边栏支持拖拽缩放与折叠，全站添加工信部备案号，成本管理模块匹配逻辑修复。

---

### 一、告警规则条件分组模式

#### 1.1 从线性平铺到分组卡片

```
之前：线性 AND/OR 平铺，逻辑歧义
之后：📦 条件组卡片 · 组内 AND、组间 OR
```

| 改动 | 说明 |
|------|------|
| 数据结构 | `conditions[]` → `condition_groups[][]` |
| 逻辑 | 组内所有条件 AND，组间 OR |
| UI | 浅蓝实体卡片 + 实时逻辑预览表达式 |
| 操作 | 添加条件组、组内添加条件、删除组/行、复制条件组 |
| 校验 | 百分比 0-100、负数即时红框，校验不通过"下一步"置灰 |

#### 1.2 后端匹配同步

`_match_condition` 优先用 `condition_groups`（组内 all() → 组间 any()），兜底兼容旧 `conditions` 格式。

#### 1.3 存量数据自动迁移

`openAlertRuleEdit` 打开旧规则时，`condsToGroups()` 将线性 AND/OR 条件按 `logic='or'` 拆分为分组。

#### 1.4 步骤向导优化

- 步骤条：已完成绿色、当前蓝色、未到灰色
- 第二步通知渠道必选校验（红色星号 + 点击下一步时提示）
- 第三步规则名称红色星号 + 输入框抖动警告

---

### 二、侧边栏拖拽与导航升级

#### 2.1 拖拽缩放

- 右侧拖拽手柄，宽度范围 56px ~ 280px
- 双击手柄折叠/展开（56px 仅显示图标）
- 缩到 70px 以下自动进入折叠态

#### 2.2 导航样式

| 属性 | 之前 | 之后 |
|------|------|------|
| 字号 | 13px | 15px |
| 行高 | ~34px | ~40px |
| hover 底色 | 浅灰 | 浅蓝 `#eff6ff` |
| 活跃态 | 灰底 | accent 浅底 + 蓝色字 |

---

### 三、全站备案号

#### 3.1 覆盖范围

所有 8 个页面添加固定底部备案栏：

| 页面 | 路径 |
|------|------|
| 工作台 | `/` (index.html) |
| 登录 | `/login` |
| 用户中心 | `/user` |
| 仪表盘 | `/dashboard` |
| 看板 | `/board` |
| 分享 | `/share/{sid}` |
| 智能提取 | `/extraction` |

#### 3.2 样式

- 固定底部 `position:fixed; bottom:0`，高度 20px
- 内容区 `height: calc(100vh - 20px)` 扣掉 footer 高度
- `© 2026 OctoEver` + `浙ICP备2026053808号` 链接到 `beian.miit.gov.cn`

#### 3.3 遇到的问题

- user.html：`#user-app` 独占 100vh，footer 被挤出视口 → 改为 flex 列布局，footer 作为 flex 子元素
- board.html：footer 被注入到 JavaScript 字符串内部 → 回退 git 后重新添加
- `app.css` 中 `body { overflow:hidden }` 裁掉 footer → 添加 `overflow:visible` 覆盖

---

### 四、成本管理模块修复

#### 4.1 问题

成本记录 `cost_records.json` 始终为空。

#### 4.2 排查

`_record_task_cost` 匹配逻辑：`result.model_name.lower() == cost_model.identifier.lower()`。

- result 中的 `model_name` = `"deepseek-v4-flash"`（实际模型名）
- cost model 的 `identifier` = `"11d"`（用户自定义别名）
- 永远不匹配 → total_input 恒为 0 → 无记录生成

#### 4.3 修复

- cost model 的 `identifier` 改为与提取模型 `model_name` 一致
- `except: pass` 改为打日志，不再静默吞错

---

### 五、其他修复

| 问题 | 修复 |
|------|------|
| 飞书签名 HMAC 参数顺序 | 跟官方示例对齐 |
| conditions 三段缺失 | `create_rule` / `update_rule` / `list_rules` 补齐 |
| 告警规则列表排序 | `created_at` 降序，新规则在前 |
| 触发类型列 | 多条件各类型独立药丸标签 |
| 规则与历史联动 | `selectedRuleName` 点击切换过滤 |

---

### 六、修改文件清单

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | 条件分组模式、侧边栏拖拽、步骤向导、触发类型药丸、备案号 |
| `static/js/icons.js` | `code` 图标修复 + 新增 `json` 图标 |
| `alerts/trigger.py` | 分组匹配逻辑 + 单位换算 + 置信度/Token 统计 |
| `alerts/store.py` | `condition_groups` 字段 + 排序 |
| `alerts/senders.py` | 飞书签名修复 + 指数退避重试 |
| `api/routes_alerts.py` | `condition_groups` 创建/返回/重发 API |
| `extraction/engine.py` | 成本匹配修复 + 日志 |
| 其他 7 个 HTML | 备案号 footer + 高度适配 |

---

### 七、版本号

`v0.14.1`

---

<!-- ⬇️ 原 docs/versions/archive/v0.14.2.md -->

## v0.14.2 — 安全加固 + 部署优化 + 体验账户

> 基于 v0.14.1，默认密码强化、敏感字段脱敏、ChromaDB 版本兼容修复、容器时区修正、体验账户新增。

---

### 一、安全加固

#### 1.1 默认密码强化

`admin / admin123` → `admin / @staticpw110`

| 文件 | 改动 |
|------|------|
| `auth/user_store.py` | 初始化密码改为 `@staticpw110` |
| `main.py` | 启动提示更新 |
| `login.html` | 登录页提示更新 |

#### 1.2 敏感字段脱敏

非 admin 用户查看模型配置和告警渠道时，敏感字段自动掩码或隐藏。

**模型配置（`routes_extraction.py`）：**

新增 `_mask_sensitive()` 函数，`list_models` / `get_model` 对非 admin 返回 `sk-a****ab` 格式掩码。

**告警渠道（`routes_alerts.py`）：**

`get_channel` 接口非 admin 不返回 `password`、`secret_key`、`secret`、`sign_key`。

#### 1.3 体验账户

新增 `test / Aa123456`，角色 `viewer`，仅首次初始化时自动创建。

---

### 二、Docker 部署修复

#### 2.1 数据路径修复

`alerts/store.py`、`cost/store.py`、`schedule/store.py`、`review/store.py` 四个文件路径计算差一级，在 Docker 里走到只读的 `/app/src/data/`，统一改用 `settings.project_root`。

#### 2.2 ChromaDB 版本固定

`chromadb/chroma:latest` → `0.5.23`，避免自动升级导致客户端不兼容。

#### 2.3 ChromaDB 命令兼容

0.5.23 不支持 `--path` CLI 参数，改为 `PERSIST_DIRECTORY` 环境变量。

#### 2.4 DocStore 初始化容错

ChromaDB 连接失败时不再崩溃，文件存储和文本解析仍可用。

#### 2.5 容器时区

docker-compose.yml 挂载 `- /etc/localtime:/etc/localtime:ro`，日志时间从 UTC 修正为本地时区。

#### 2.6 Prometheus 禁用

`prometheus_fastapi_instrumentator` 与 `include_router` 版本冲突导致 API 报错，暂时跳过。

---

### 三、部署手册更新

`docs/deploy.md` 从 v0.11.12 更新到 v0.14.2，新增源码挂载说明、智能提取页面列表、备案号排查等。

---

### 四、部署遇到的问题

#### 4.1 数据路径迁移后数据"丢失"

**现象**：四个 store 文件路径从 `src/data/` 改为 `data/`（项目根）后，告警通知、成本、审核等模块配置全部清空。

**原因**：旧数据在 `src/data/default/`，新路径在 `data/default/`（项目根），文件没有自动迁移。

**解决**：手动复制 `src/data/default/*.json` → `data/default/`。

#### 4.2 ChromaDB 容器启动失败

**现象**：`docker compose up -d` 后 chromadb 容器报 `--path` 参数不支持。

**原因**：`chromadb/chroma:latest` → `0.5.23` 后 CLI 参数变化，不再支持 `--path`。

**解决**：去掉 `command: run --path`，改用 `PERSIST_DIRECTORY` 环境变量。

#### 4.3 ChromaDB `_type` KeyError

**现象**：文件上传接口报 `KeyError: '_type'`，日志持续刷屏。

**原因**：`chromadb/chroma:latest` 自动升级后客户端库版本不兼容。

**解决**：固定镜像版本 `chromadb/chroma:0.5.23` + DocStore 初始化容错。

#### 4.4 系统设置 flyout 菜单无法点击

**现象**：光标移到子菜单时，菜单立刻消失，永远选不中。

**原因**：flyout 菜单改为 `position:fixed` 定位后，菜单与导航项之间有 4px 间隙，hover 断开。

**解决**：`left: r.right + 4` → `left: r.right`，去掉间隙。

#### 4.5 alert/store.py 缺少 settings import

**现象**：`NameError: name 'settings' is not defined`。

**原因**：路径修复时 `Path(__file__)...` → `Path(settings.project_root)`，但在 `alerts/store.py` 漏了 `from ..config import settings`。

**解决**：补上 import。

#### 4.6 Prometheus 与 include_router 冲突

**现象**：API 请求报 `'_IncludedRouter' object has no attribute 'path'`。

**原因**：`prometheus_fastapi_instrumentator` 与 FastAPI `include_router` 当前版本不兼容。

**解决**：暂时禁用 Prometheus 指标。

---

### 五、修改文件清单

| 文件 | 改动 |
|------|------|
| `auth/user_store.py` | 默认密码强化 + 体验账户 |
| `api/routes_extraction.py` | 敏感字段脱敏 |
| `api/routes_alerts.py` | 渠道详情权限控制 |
| `api/routes_query.py` | ChromaDB 健康检查跳过 |
| `alerts/store.py` | 数据路径修复 |
| `cost/store.py` | 数据路径修复 |
| `schedule/store.py` | 数据路径修复 |
| `review/store.py` | 数据路径修复 |
| `utils/doc_store.py` | ChromaDB 初始化容错 |
| `main.py` | 启动提示 + Prometheus 跳过 |
| `docker-compose.yml` | ChromaDB 版本固定 + 时区挂载 |
| `static/login.html` | 登录页文案 |
| `docs/deploy.md` | 部署手册更新 |

---

### 六、版本号

`v0.14.2`

---

<!-- ⬇️ 原 docs/versions/archive/v0.14.3.md -->

## v0.14.3 — Reranker 轻量化 + 进程隔离 + OCR + Prometheus

> 基于 v0.14.2。Reranker 模型从 2.1GB 瘦身至 1.1GB 并拆为独立微服务；集成 RapidOCR 扫描件识别；恢复 Prometheus 监控；测试覆盖率 32% → 47%。16 个提交。

---

### 一、Reranker 模型瘦身

#### 1.1 问题

`data/models/bge-reranker/` 下 `model.safetensors` 文件 **2.1 GB**，占项目体积过大。模型为 `BAAI/bge-reranker-v2-m3`，568M 参数 fp32 精度。

#### 1.2 方案

替换为同系列 **`BAAI/bge-reranker-base`**，278M 参数，1.1GB fp32，体积减半。

| | v2-m3 (旧) | base (新) |
|---|---|---|
| 参数量 | 568M | 278M |
| 磁盘 | 2.1 GB | 1.1 GB |
| 内存 | ~2.1 GB | ~1.1 GB |
| 加载时间 | ~10s | <1s |

#### 1.3 模型不入 Git

`data/models/` 加入 `.gitignore`，模型文件不提交到仓库。改为以下方式获取：

- **Docker 部署**：`run.sh` 启动时检测缺失自动下载（hf-mirror 镜像）
- **源码部署**：手动 `huggingface-cli download BAAI/bge-reranker-base --local-dir data/models/bge-reranker-base`

#### 1.4 遇到的问题

| 问题 | 根因 | 解决 |
|------|------|------|
| 模型从 600MB→2.1GB 对不上 | v0.12.2 文档写的 600MB 是错误估算，实际 v2-m3 fp32 就是 2.27GB | 实测 568M 参数 × 4 bytes = 2.27GB |
| INT8 量化不省磁盘 | bitsandbytes int8 是运行时转换，磁盘文件仍为 fp32 | 放弃 int8，直接换小模型 |
| HuggingFace 直连超时 | 国内网络屏蔽 huggingface.co | `HF_ENDPOINT=https://hf-mirror.com` |
| `huggingface-cli` 报 bad interpreter | venv 原路径 `/Users/xxx/nl2sql-project/` 已改名 | 改用 `python -c "from huggingface_hub import snapshot_download"` |
| MPS 设备兼容性 | macOS Apple Silicon 上 bitsandbytes int8 与 MPS 不兼容 | 最终方案不依赖 bitsandbytes |

---

### 二、Reranker 进程隔离

#### 2.1 问题

Reranker 模型（1.1GB）与 Embedding 模型（90MB）、业务逻辑共处同一 uvicorn 进程，总内存约 1.3GB。存在以下问题：

- 首次查询触发 Reranker 懒加载时阻塞请求线程
- 主进程 OOM 风险
- 无法独立扩缩容

#### 2.2 方案

Reranker 拆为独立 FastAPI 微服务，通过 HTTP 通信。

```
改前:  octoever 进程 (~1.3GB)
       ├── FastAPI 业务逻辑
       ├── Embedding 模型 (90MB)
       └── Reranker 模型 (1.1GB)

改后:  octoever 进程 (~200MB)     reranker 进程 (~1.2GB)
       ├── FastAPI 业务逻辑         └── Reranker 模型
       ├── Embedding 模型 (90MB)    ← 端口 8002
       └── RerankerClient (HTTP)
            ↓ 失败自动回退余弦距离
```

#### 2.3 新增文件

| 文件 | 说明 |
|------|------|
| `src/octoever/reranker_service.py` | 独立 FastAPI 应用，`GET /health` + `POST /rerank`，启动时加载模型 |

#### 2.4 修改文件

| 文件 | 改动 |
|------|------|
| `src/octoever/schema/retriever.py` | `_load_reranker()` 替换为 `RerankerClient` HTTP 客户端；失败时自动回退余弦距离排序 |
| `src/octoever/config.py` | 新增 `reranker_service_url` 配置项（默认 `http://localhost:8002`） |
| `docker-compose.yml` | 新增 `reranker` 服务（2G 内存 / 2 CPU，healthcheck 60s 启动等待） |
| `Dockerfile` | 删除 reranker 模型预下载（改由 reranker 容器自行管理） |
| `run.sh` | 删除模型下载逻辑，启动时检测 reranker 服务状态 |
| `docs/deploy.md` | 更新服务表格 + 故障排查 |
| `.gitignore` | 新增 `data/models/` |

#### 2.5 Reranker API

```bash
# 健康检查
GET http://localhost:8002/health
→ {"status": "ok", "model_loaded": true}

# 精排打分
POST http://localhost:8002/rerank
Body: {"pairs": [["问题", "文档1"], ["问题", "文档2"]]}
→ {"scores": [0.094, 0.00004]}
```

#### 2.6 RerankerClient 回退机制

```python
# retriever.py — RerankerClient.rerank()
try:
    resp = httpx.post(f"{base_url}/rerank", json={"pairs": pairs})
    return resp.json()["scores"]
except Exception:
    raise  # 由 SchemaRetriever.retrieve() 捕获，日志 warn + 回退余弦距离
```

reranker 服务不可用时，查询不阻塞、不报错，自动使用 ChromaDB 余弦距离排序。

---

### 三、部署变更

#### 3.1 Docker Compose 服务

| 服务 | 端口 | 内存 | 说明 |
|------|------|------|------|
| octoever | 8000 | 512M | FastAPI 应用（无 Reranker） |
| reranker | 8002 | 2G | Cross-Encoder 精排服务（**新增**） |
| chromadb | 内部 | 512M | 向量数据库 |

#### 3.2 启动顺序

```
reranker healthy (60s start_period)
  → chromadb healthy
    → octoever 启动
```

#### 3.3 日常更新

reranker 容器也挂载了 `./src:/app/src:ro`，代码更新后：

```bash
git pull
docker compose restart octoever reranker
```

#### 3.4 首次部署注意事项

reranker 容器首次启动需从 HuggingFace 镜像下载 bge-reranker-base（~1.1GB），需 5-10 分钟。观察日志等待 `✅ Reranker 模型加载成功`。

---

### 四、本地开发

```bash
# 1. 下载模型（仅首次）
HF_ENDPOINT=https://hf-mirror.com python -c "
from huggingface_hub import snapshot_download
snapshot_download('BAAI/bge-reranker-base',
    local_dir='data/models/bge-reranker-base',
    ignore_patterns=['*.bin','*.md','.git*','*.py','onnx/*'])
"

# 2. 启动 Reranker 服务
python -m uvicorn octoever.reranker_service:app --port 8002 &

# 3. 启动主服务
./run.sh
```

---

### 五、技术决策记录

| 决策 | 结论 | 原因 |
|------|------|------|
| INT8 量化 | ❌ 放弃 | 只省内存不省磁盘，且需要 bitsandbytes + accelerate 两个额外依赖 |
| bge-base-zh-v1.5 | ❌ 不可用 | 是 Embedding 模型不是 Cross-Encoder Reranker，API 不兼容 |
| 模型入 Git | ❌ 不入 | 1.1GB 超过 GitHub 100MB 限制；Dockerfile/run.sh 启动时自动下载 |
| 本地路径 vs HF Hub | 优先本地 | `data/models/bge-reranker-base/` 存在时直接用；否则从 HF Hub 下载 |
| FP8 量化 | ❌ 不可用 | 生态不成熟，sentence-transformers 不支持 fp8 加载 |

---

### 六、RapidOCR 扫描件识别

#### 6.1 问题

PDF 解析用 PyMuPDF/pypdf 提取文本，遇到扫描件（纯图片 PDF）直接报错「建议 OCR 后重新上传」。没有实际 OCR 能力。

#### 6.2 方案

集成 **RapidOCR**（基于 ONNX 的轻量 OCR 引擎），模型仅 20MB，运行内存约 200MB。

```
PDF 无文字
  → PyMuPDF 逐页渲染为 PNG (150 DPI)
  → RapidOCR 识别每页图片
  → 拼接所有页结果
```

同时支持直接上传图片格式（jpg/png/bmp/tiff）。

#### 6.3 修改文件

| 文件 | 改动 |
|------|------|
| `utils/doc_store.py` | 新增 `_get_ocr()` 单例 + `_parse_image()`；`_parse_pdf()` 文本提取失败自动降级 OCR |
| `pyproject.toml` | `[docs]` 依赖组新增 `rapidocr-onnxruntime` |
| `Dockerfile` | 构建时安装 `.[docs]` 依赖（含 pymupdf/python-docx/rapidocr） |
| `docker-compose.yml` | 启动命令简化，无需运行时 pip install |

#### 6.4 遇到的问题

| 问题 | 根因 | 解决 |
|------|------|------|
| `'bool' object is not callable` | `_get_ocr()` 初始化失败用 `False` 做哨兵，但 `is not None` 拦不住 | 改用独立 `_ocr_failed` 标志位 |
| `cannot identify image file` | RapidOCR 不支持直接读 PDF | 改为 PyMuPDF 逐页渲染图片后 OCR |
| venv 与系统 Python | `.venv/` 有 rapidocr 但 `./run.sh` 用的是系统 `python3.11` | 给系统 Python 也装一份 |

#### 6.5 技术决策

| 决策 | 结论 | 原因 |
|------|------|------|
| PaddleOCR | ❌ | 700MB 模型 + 1.5G 内存，2C4G 跑不动 |
| Tesseract | ❌ 不推荐 | 需系统安装二进制，中文效果一般 |
| DOC/DOCX 扫描件 | ❌ 不做 | 扫描件几乎只以 PDF/图片存在，DOCX 扫描件极少见 |

---

### 七、Prometheus 恢复

#### 7.1 问题

`prometheus-fastapi-instrumentator` 7.x 版本与 FastAPI `include_router` 不兼容，`/metrics` 端点被禁用。

#### 7.2 方案

升级到 `>=8.0.0`，8.x 已修复该兼容问题。版本约束从 `<8.0.0` 改为 `<9.0.0`。

---

### 八、测试覆盖率 32% → 47%

#### 8.1 新增测试文件

| 文件 | 用例数 | 覆盖模块 |
|------|:---:|------|
| `tests/test_doc_store.py` | 22 | PDF/CSV/XLSX/图片解析、OCR、分词、分块 |
| `tests/test_extraction.py` | 26 | JSON 解析、字段校验、正则提取、审核匹配、置信度计算 |
| `tests/test_alerts_data.py` | 23 | 告警条件匹配、数据脱敏 |
| `tests/test_fewshot.py` | 13 | Few-shot CRUD、SQL 骨架提取 |

487 → 523 passed，覆盖率从 32% 提升至 47%。

---

### 九、其他改进

| 项 | 说明 |
|------|------|
| Reranker 模型名/路径可配置 | 新增 `RERANKER_MODEL_NAME` / `RERANKER_LOCAL_DIR` 环境变量 |
| 容器内存优化 | octoever: 1G→512M，Reranker 已独立 |
| `run.sh` 自动拉起 | 启动时自动拉起 Reranker 服务，退出时清理 |
| 架构总览文档 | `docs/versions/architecture-overview.md` |

---

### 十、修改文件清单

| 文件 | 改动 |
|------|------|
| `src/octoever/reranker_service.py` | **新增** Reranker 独立服务 |
| `src/octoever/schema/retriever.py` | RerankerClient HTTP 替代本地模型 |
| `src/octoever/config.py` | 新增 reranker 和 OCR 配置项 |
| `src/octoever/main.py` | 恢复 Prometheus |
| `src/octoever/utils/doc_store.py` | 集成 RapidOCR |
| `docker-compose.yml` | 新增 reranker 服务 + 内存调整 |
| `Dockerfile` | 构建时安装 `[docs]` 依赖 |
| `run.sh` | 自动拉起 Reranker + 退出清理 |
| `pyproject.toml` | 新增 rapidocr-onnxruntime + prometheus 版本修正 |
| `.gitignore` | 新增 `data/models/` |
| `docs/deploy.md` | 更新部署文档 |
| `docs/versions/architecture-overview.md` | **新增** 项目架构总览 |
| `tests/test_doc_store.py` | **新增** 22 用例 |
| `tests/test_extraction.py` | **新增** 26 用例 |
| `tests/test_alerts_data.py` | **新增** 23 用例 |
| `tests/test_fewshot.py` | **新增** 13 用例 |

---

### 十一、版本号

`v0.14.3`

---

<!-- ⬇️ 原 docs/versions/archive/v0.14.4.md -->

## v0.14.4 — 全场景成本追踪 + 成本管理 v2.0 + UI 优化

> 基于 v0.14.3。全场景 LLM 调用成本自动追踪（14 个调用点）；成本管理支持 5 种计费模式 + 分级预算管控；告警编辑区优化；多项 UI 细节提升。

---

### 零、反思：一次本可避免的排错

#### 问题

提取引擎报 `NameError: name 'llm' is not defined`，来来回回排查超过 1 小时。

#### 根因

`cost/store.py` 中 `CostTrackingLLM.set_context()` 方法体内有一行：

```python
for attr in dir(llm):  # ← llm 未定义！
```

这段代码来自 `__init__`（`llm` 是构造参数），在重构时被误粘贴到 `set_context` 方法中（`set_context` 只有 `self`、`label`、`username` 三个参数）。调用 `set_context` 时触发 NameError。

**修复**：删除 `set_context` 中冗余的属性透传代码（`__init__` 已经做过）。

#### 为什么走了这么多弯路

| 问题 | 反思 |
|------|------|
| 没有第一时间看 traceback | traceback 明确写了 `line 366, in set_context`，但反复去查 `_build_llm`、`_build_model_llm`、pyc 缓存 |
| 模拟测试不完整 | 只测了 `_build_model_llm` 能返回对象，没测 `set_context()` 调用 |
| 被自己的假设困住 | 一直认定"源码没问题"，忽略了方法级别的错误 |
| 没有听用户的 | 用户说"就两个文件"，实际只需要在 `store.py` 搜 `llm` 就能定位 |

**教训**：traceback 是第一线索，不要跳过它去猜别的地方。

---

### 一、全场景 LLM 成本追踪

#### 1.1 覆盖范围

14 个 LLM 调用点全部接入成本记录：

| 场景 | label | 记录文件 |
|------|------|----------|
| NL2SQL 生成/修复/解释 | `nl2sql` | `cost_records_nl2sql.json` |
| SQL 解释 | `explain` | `cost_records_nl2sql.json` |
| 预检查/缓存填值 | `precheck` | `cost_records_nl2sql.json` |
| 时间解析 | `timeresolve` | `cost_records_nl2sql.json` |
| 洞察分析 | `insight` | `cost_records_nl2sql.json` |
| 追问推荐 | `followup` | `cost_records_nl2sql.json` |
| 语义校验 | `scorer` | `cost_records_nl2sql.json` |
| 空结果诊断 | `emptydiag` | `cost_records_nl2sql.json` |
| 闲聊回复 | `chat` | `cost_records_nl2sql.json` |
| 数据分析 | `analyze` | `cost_records_nl2sql.json` |
| 语义提取 | `semantic` | `cost_records_nl2sql.json` |
| 智能提取 (OpenAI) | `extraction` | `cost_records.json` |
| 智能提取 (PowerAgent) | 内置 | `cost_records.json` |
| LLM 连接测试 | `test-llm` / `test-model` | `cost_records_nl2sql.json` |

#### 1.2 实现方式

**语法糖（代理模式）**：NL2SQL / 洞察 / 追问场景通过 `CostTrackingLLM` 代理类自动记录，创建时传 `cost_label` 即生效，调用方零感知。

```python
llm = _build_llm(model="deepseek-chat", cost_label="insight")
response = await llm.ainvoke(messages)  # 自动记账
```

**手动记录（PowerAgent）**：PowerAgent 是自定义 HTTP 客户端，无法使用代理模式，改在 `_PowerAgentLLM.ainvoke()` 内直接调用 `store.add_record()`。

#### 1.3 Token 兼容

DeepSeek 返回的 `token_usage` 键名与 OpenAI 不同：

| Provider | 输入 | 输出 | 总量 |
|----------|------|------|------|
| OpenAI | `input_tokens` | `output_tokens` | `total_tokens` |
| DeepSeek | `prompt_tokens` | `completion_tokens` | `total_tokens` |

代码中两种键名均读取：`usage.get("input_tokens") or usage.get("prompt_tokens", 0)`。

#### 1.4 存储设计

```
data/default/
├── cost_records.json          ← 智能提取（extraction engine）
│   max 10,000 条, FIFO, 批量刷盘(30s), ~2MB
│
├── cost_records_nl2sql.json   ← NL2SQL + 洞察/追问 等
│   max 10,000 条, FIFO, 批量刷盘(30s), ~2MB
│
└── cost_models.json           ← 定价模型（两文件共用）
```

**批量刷盘**：每条 LLM 调用不再立即写盘，改为内存积攒 30 秒后统一写入，减少 90%+ 磁盘 I/O。

#### 1.5 遇到的问题

| 问题 | 根因 | 解决 |
|------|------|------|
| NL2SQL 成本记录 token 为 0 | DeepSeek 键名不匹配（`prompt_tokens` vs `input_tokens`） | 两套键名均读取，fallback |
| 提取引擎无成本记录 | `_build_model_llm` 未包装 CostTrackingLLM | 三个分支全部接入 |
| PA 成本只记成功不记失败 | `except` 直接 `raise`，无记录 | 抽取 `_record_cost()` 统一处理 |
| PA 记录 task_id 硬编码 "extraction" | 未传任务上下文 | 新增 `set_task_context()` |
| 提取任务级 `_record_task_cost` 与逐条记录重复 | 两条路径都写 | 移除任务级汇总，保留逐条 |
| `set_context` NameError | 重构时误把 `for attr in dir(llm)` 复制到 `set_context` 方法 | 删除冗余代码 |

---

### 二、成本管理 v2.0

#### 2.1 5 种计费模式

| 模式 | 收费方式 | 计算公式 |
|------|---------|----------|
| Token 计量 | 输入/输出分别计价 | `input/1M × inp_price + output/1M × out_price` |
| Token + 多媒体 | Token + 图片 | 上式 + `images × image_price` |
| 按请求 | 每次调用 | `request_price` |
| 按推理时长 | 按秒 | `duration_ms/1000 × dur_price` |
| 周期定额 | 固定成本 | 人工填写 |

#### 2.2 分级预算管控

每个模型可配置两级阈值：

```
预警阈值 (warn):  80% → 仅告警通知 → 继续用
限额阈值 (limit): 100% → 可选处置:仅告警/限流/暂停/降级
```

- 阈值类型：百分比 或 固定金额
- 通知渠道：从已有渠道（企微/飞书/邮件）中选择
- 通知模板：支持 `{{name}}` `{{pct}}` `{{cost}}` `{{limit}}` 变量
- 未启用/未连接渠道自动置灰

#### 2.3 定时巡检

main.py lifespan 启动后每 5 分钟检查所有模型预算使用率，超阈值自动推送（仅统计提取 `cost_records.json`）。

#### 2.4 模型关联

- 成本模型从「模型管理」中已测试成功的模型列表选择
- 模型改名时自动同步成本管理中的 identifier
- 未填 model_name 时用配置名称兜底

#### 2.5 成本明细可视化

```
模型详情 → 成本明细 tab:
  ┌─ 近7天日趋势柱状图 ────┐ ┌─ 场景分布饼图 ────┐
  │                        │ │                  │
  └────────────────────────┘ └──────────────────┘
  ┌─ 明细表格: 用户 | 场景 | 输入 | 输出 | 耗时 | 成本 | 状态 | 时间 ─┐
```

#### 2.6 UI 优化

- 弹窗三区块统一 SVG 图标 + 白色卡片风格
- 阈值区域 toggle slider 替换 checkbox
- 计价字段默认空，保存时自动补 0
- 计费模式 option 含详细 title tooltip
- 成本结算设置默认折叠
- label 简化（"输入单价" + 灰色 form-hint 显示单位）
- 保存按钮 emoji → SVG icon
- 预算上限行内错误提示 + 红色 shake 动画

---

### 三、告警编辑区优化

- 批量操作按钮改为圆角浅蓝 `.batch-btn`，与标题同行
- tool-btn icon 间距 6→7px，span 内 `align-items: center`
- 空状态 `.empty-fill` 撑满剩余空间

---

### 四、其他修复

| 项 | 说明 |
|------|------|
| DB 密码脱敏 | 启动日志 `mysql://root:***@host/db` 不再明文 |
| Prometheus 恢复 | 升级到 v8.0.x 修复 `include_router` 冲突 |
| RapidOCR 完善 | `_get_ocr()` False 哨兵修复；PyMuPDF 逐页渲染后 OCR |
| 模型变更同步成本 | extraction model_name 变更时自动更新 cost identifier |
| `finalize()` 误删 return | 清理 helper 时误切 `return signal`，导致 confidence 崩溃 |
| 缓存命中 confidence crash | `confidence is None` 时加守卫 |
| 成本巡检只查提取侧 | 移除 NL2SQL 合并，巡检间隔 3600s→300s |
| 轻量 LLM 按 role 分实例 | 不同场景各自独立 CostTrackingLLM，label 不再混用 |

---

### 五、成本记录字段明细

每条 CostRecord 15 个字段：

| 字段 | 用途 |
|------|------|
| `model_id` | 模型标识，匹配 CostModel |
| `model_name` | 模型显示名 |
| `task_id` | 所属任务 ID |
| `task_name` | 任务名称 / 场景标签 |
| `username` | 调用方 |
| `input_tokens` | 输入 Token（兼容 OpenAI/DeepSeek 键名） |
| `output_tokens` | 输出 Token |
| `image_count` | 图片数（多模态） |
| `duration_ms` | 调用耗时 |
| `cost` | 费用 |
| `currency` | CNY/USD |
| `status` | success / failed |
| `created_at` | 记录时间 |

---

### 六、修改文件清单

| 文件 | 改动 |
|------|------|
| `cost/store.py` | CostModel 5 模式 + 预算配置 + CostTrackingLLM 代理 + 批量刷盘 + set_context 修复 |
| `cost/__init__.py` | 导出新符号 |
| `api/routes_cost.py` | /models/available + 新字段 + 旧数据迁移 + 模型缓存 |
| `llm/langchain_agent.py` | _build_llm 重构 + cost_label 参数 |
| `extraction/engine.py` | 三路接入成本追踪 + PA 耗时/失败记录 + set_task_context |
| `interpreter/__init__.py` | 按 role 分实例 |
| `interpreter/insight_analyzer.py` | 成本记录 |
| `interpreter/followup_generator.py` | 成本记录 |
| `confidence/scorer.py` | 成本记录 |
| `confidence/empty_diagnoser.py` | 成本记录 |
| `utils/time_resolver.py` | 成本记录 |
| `api/routes_semantic.py` | 成本记录 |
| `api/routes_query.py` | explain/analyze 成本记录 |
| `admin/routes.py` | test-llm 成本记录 |
| `api/routes_extraction.py` | test-model 成本记录 |
| `main.py` | 成本巡检 + 批量刷盘 + DB 密码脱敏  |
| `static/extraction.html` | 成本管理 v2.0 UI + 图表 + 告警编辑区优化 |
| `static/css/app.css` | tool-btn / batch-btn / threshold / toggle 样式 |
| `pyproject.toml` | 依赖版本更新 |
| `run.sh` | 自动拉起 Reranker |
| `docs/versions/v0.14.3.md` | v0.14.3 版本记录 |
| `docs/versions/architecture-overview.md` | 架构总览 |

---

### 七、版本号

`v0.14.4`

---

<!-- ⬇️ 原 docs/versions/archive/v0.14.5.md -->

## v0.14.5 — 成本管理 v2.0 完整版 + 全场景成本追踪 + UI 全面优化

> 基于 v0.14.4。成本管理左右分栏重构、全场景 LLM 调用成本追踪、5 种计费模式 + 分级预算管控、巡检告警、图表可视化、Q 版八爪鱼空状态动画。27 个提交。

---

### 一、成本管理 v2.0 — 完整版

#### 1.1 三种计费模式扩展至五种

| 模式 | 收费方式 | 定价字段 |
|------|---------|---------|
| Token 计量 | 输入/输出分别计价 | `input_price` / `output_price`（元 / 百万 tokens） |
| Token + 多媒体 | Token + 图片 | 加 `image_price`（元 / 张） |
| 按请求 | 每次调用 | `request_price`（元 / 次） |
| 按推理时长 | 按秒 | `duration_price`（元 / 秒） |
| 周期定额 | 固定成本 | `periodic_cost`（元 / 月）|

#### 1.2 成本模型关联

- 从「模型管理」中已测试成功的模型列表选择，自动填充标识
- 未填 `model_name` 时用配置名称兜底
- 模型改名时自动同步成本管理中的 identifier
- 新增 `/models/available` API 返回可定价模型列表

#### 1.3 分级预算管控

每个模型可配置两级阈值：

```
预警阈值 (warn):  80% → 仅告警通知 → 继续用
限额阈值 (limit): 100% → 可选处置：仅告警 / 限流 / 暂停 / 降级
```

- 阈值类型：百分比 或 固定金额
- 通知渠道：从已有渠道（企微/飞书/邮件）中选择
- 通知模板：支持 `{{name}}` `{{pct}}` `{{cost}}` `{{limit}}` `{{action}}` 变量
- 未启用/未连接渠道自动置灰不可选
- 仅「仅告警」处置时显示渠道和模板配置

#### 1.4 定时巡检

- `main.py` lifespan 启动后每 5 分钟检查所有模型预算使用率
- 仅统计提取侧 `cost_records.json`
- 超预警/限额时通过已配置渠道自动推送
- 旧数据自动迁移（`time`→`request`、`alert_*`→`warn_*`/`limit_*`）

#### 1.5 成本明细可视化

三张 ECharts 图表：

| 图表 | 类型 | 说明 |
|------|------|------|
| 日成本趋势 | 蓝色柱状图 (全宽) | 左上角 Cost ¥xxx.xx |
| API 调用量 | 蓝色折线图 | 今日按分钟打点，其他按天聚合 |
| 日 Token 消耗 | 堆叠柱状图 | Input 深蓝 + Output 浅蓝，左上角 Tokens 总量 |

- 时间范围筛选：今日 / 近 7 天 / 本月
- 今日模式下 X 轴标签隐藏（hover tooltip 显示），按小时聚合
- 导出 CSV 按钮（蓝色边框）
- 明细表格隔行变色

#### 1.6 左右分栏布局

```
┌── 左 58% ──────────────────┐ ┌── 右 42% ────────────┐
│ 统计卡片 + 筛选             │ │ 模型详情 (选中显示)     │
│ 模型列表表格                │ │ [基础信息] [成本明细]  │
│ 整行点击选中/取消 + hover   │ │ 三张图表 + 明细表格     │
│ 分页精简为页码              │ │ 空状态: Q版八爪鱼动画   │
└────────────────────────────┘ └────────────────────────┘
```

#### 1.7 基础信息 Tab 重组

三大卡片（基础信息 / 价格档位 / 预算预警），SVG 图标：

| 卡片 | 新增字段 |
|------|---------|
| 基础信息 | 币种、最大输出、超时/重试、启用状态 |
| 价格档位 | 按模式显示专属价格行，左右对齐，单位标注 |
| 预算预警 | 预警/限额渠道、处置动作 |

#### 1.8 交互增强

- 统计卡片点击交互（本月总成本/预算使用率/累计调用清除筛选，预警模型数 toggle 筛选）
- 导出按钮蓝色边框
- 进度条 hover tooltip 显示精确百分比
- 右侧详情面板清空按钮（✕）
- 空状态：Q 版八爪鱼动画（身体浮动 + 触手波浪 + 眨眼 + 打字机气泡 + 光标闪烁）

---

### 二、全场景 LLM 成本追踪

#### 2.1 覆盖范围

14 个 LLM 调用点全部接入成本记录。

**语法糖（代理模式）**：`CostTrackingLLM` 代理类，创建 LLM 时传 `cost_label` 即自动记账，调用方零感知。

**轻量 LLM 按 role 分实例**：insight / followup / precheck / timeresolve / scorer / emptydiag / chat，不再共用标签。

#### 2.2 Token 兼容

| Provider | 输入 | 输出 |
|----------|------|------|
| OpenAI | `input_tokens` | `output_tokens` |
| DeepSeek | `prompt_tokens` | `completion_tokens` |

两种键名均读取。

#### 2.3 存储设计

```
cost_records.json          ← 智能提取, max 10k, FIFO, 批量刷盘(30s)
cost_records_nl2sql.json   ← NL2SQL/洞察/追问, max 10k, FIFO, 批量刷盘(30s)
cost_models.json           ← 定价模型（两文件共用）
```

#### 2.4 成本记录字段

每条记录 15 个字段：`model_id`, `model_name`, `task_id`, `task_name`, `username`, `input_tokens`, `output_tokens`, `image_count`, `duration_ms`, `cost`, `currency`, `status`, `created_at`

#### 2.5 计入提取成本

- 三种 LLM 路径全部接入（自定义 API / 默认全局 / PowerAgent）
- PA 失败也记账，包含 `duration_ms`
- 普通 LLM 通过 `CostTrackingLLM` 自动记录
- `set_context()` 缺陷修复：重构时误将 `__init__` 的 `for attr in dir(llm)` 粘贴到 `set_context` 导致 NameError

---

### 三、UI 优化细节

#### 3.1 告警编辑区
- 批量操作按钮圆角浅蓝 `.batch-btn`，与标题同行
- tool-btn icon 间距 6→7px
- 空状态 `.empty-fill` 撑满剩余空间

#### 3.2 成本弹窗
- 三区块统一 SVG 图标 + 白色卡片风格
- 阈值区域 toggle slider 替换 checkbox
- 计价字段默认空，保存时自动补 0
- 计费模式 option 含详细 title tooltip
- 成本结算设置默认折叠
- 保存按钮 SVG icon

#### 3.3 其他
- SVG 图标对齐遵循 v0.13.10 方案（span+display:inline-flex+margin-right）
- 导出按钮蓝色边框 + 蓝色文字
- 卡片标题/导出 SVG 间距 3px
- 基础信息三卡片 emoji → SVG 图标

---

### 四、Bug 修复

| 问题 | 根因 | 解决 |
|------|------|------|
| `set_context()` NameError | 重构时误粘贴 `for attr in dir(llm)` | 删除冗余代码 |
| 成本迁移重复执行 | 每次 `list_models` 都跑 | 加 `_done` 标志 |
| DeepSeek token 键名不匹配 | `prompt_tokens` vs `input_tokens` | 两套键名均读取 |
| PA 成本日志重复 | `_record_task_cost` + 逐条记录双重记账 | 移除任务级汇总 |
| PA 不记失败调用 | `except` 直接 `raise` | 抽取 `_record_cost()` 统一处理 |
| 提取未归因模型 | `model_name` 为空时无法匹配定价 | `model_name or model.name` 兜底 |
| 成本巡检只查提取侧 | 合并了 NL2SQL 数据 | 移除合并，纯提取 |
| `finalize()` 误删 `return signal` | 清理 helper 时误切 | 补回 |
| 缓存命中 confidence crash | `confidence is None` | 加守卫 |
| 成本明细切 tab 图表消失 | echarts 容器被销毁 | loadCostData 末尾回调重绘 |

---

### 五、修改文件清单

| 文件 | 改动 |
|------|------|
| `cost/store.py` | CostModel 5 模式 + 预算配置 + CostTrackingLLM 代理 + 批量刷盘 + set_context 修复 |
| `api/routes_cost.py` | /models/available + 新字段 + 旧数据迁移 + 模型缓存 |
| `llm/langchain_agent.py` | _build_llm 重构 + cost_label 参数 |
| `extraction/engine.py` | 三路接入成本追踪 + PA 耗时/失败记录 + set_task_context |
| `interpreter/__init__.py` | 按 role 分实例 |
| `interpreter/insight_analyzer.py` | 成本记录 |
| `interpreter/followup_generator.py` | 成本记录 |
| `confidence/scorer.py` | 成本记录 |
| `confidence/empty_diagnoser.py` | 成本记录 |
| `utils/time_resolver.py` | 成本记录 |
| `api/routes_semantic.py` | 成本记录 |
| `api/routes_query.py` | explain/analyze 成本记录 |
| `admin/routes.py` | test-llm 成本记录 |
| `api/routes_extraction.py` | test-model 成本记录 + 模型改名同步 |
| `main.py` | 成本巡检 + 批量刷盘 |
| `static/extraction.html` | 成本管理 v2.0 完整重构 |
| `pyproject.toml` | 依赖更新 |
| `docs/versions/v0.14.4.md` | v0.14.4 记录 |
| `docs/versions/v0.14.5.md` | v0.14.5 记录 |

---

### 六、版本号

`v0.14.5`

---

<!-- ⬇️ 原 docs/versions/archive/v0.14.6.md -->

## v0.14.6 — 预算周期修复 + 访问限流 + 周预算

> 基于 v0.14.5。修复巡检预算计算 bug（model_id 未分组、周期不生效）；新增访问限流处置动作 + 周预算周期；预估 QPS 工具。11 个提交。

---

### 一、巡检预算计算修复

#### 1.1 model_id 分组

**问题**：巡检对所有模型的 cost 总和除以单个模型预算，3 个模型都显示相同的 ¥37.01。

**根因**：`sum(r.cost for r in all_records)` 未按模型过滤。

**修复**：`sum(r.cost for r in all_records if (r.model_id or "") == m.identifier ...)`。

#### 1.2 预算周期按模型生效

**问题**：`store.get_stats(days=30)` 写死 30 天，`budget_period: "daily"` 完全没生效。

**修复**：巡检直接遍历 `all_records`，按模型逐个计算：

| 周期 | 统计窗口 |
|------|---------|
| 日 | 今天 `created_at.startswith("2026-07-30")` |
| 周 | 本周一至今 |
| 月 | 本月 1 号至今 |

#### 1.3 预算使用率卡片

**问题**：卡片使用旧字段 `monthly_budget`（默认 0），不读新字段 `budget_limit`。

**修复**：`m.budget_limit || m.monthly_budget || 0` 兜底。

---

### 二、访问限流

#### 2.1 实现

CostModel 新增 `throttle_rps` 字段（默认 1.0 次/秒）。巡检发现超限额 + `limit_action="throttle"` 时，为模型创建 `asyncio.Semaphore(rps)`。

`_extract_one` 调 LLM 前 `await sem.acquire()` 限速。

#### 2.2 前端

选择「访问限流」后显示限流速率输入框 +「估算当前 QPS」按钮。

**QPS 估计算法**：从近 5 分钟开始查，无数据自动扩大到 30 分钟 → 1 小时 → 24 小时，逐步放宽窗口，直到找到数据。

**遇到的问题**：
- `toISOString()` 输出 UTC 时间，与 `created_at` 北京时间不匹配 → 改为本地时间格式
- `days=0` 导致 API 无数据 → `Math.max(1, ...)` 兜底

---

### 三、预算周期新增「周」

前端下拉 + 巡检逻辑均支持三选一（日/周/月）。周一 00:00 开始，周日 23:59 截止。

---

### 四、Bug 修复

| 问题 | 根因 | 解决 |
|------|------|------|
| 巡检所有模型成本相同 | `sum(r.cost)` 未按 `model_id` 过滤 | 添加 `model_id == m.identifier` |
| 日预算不生效 | `get_stats(days=30)` 写死 | 巡检直接按 `budget_period` 筛选 |
| 预算使用率卡片显示— | 旧字段 `monthly_budget` 为 0 | `budget_limit \|\| monthly_budget` |
| 预估 QPS 始终为 0 | UTC/本地时间格式不匹配 | 本地时间格式对齐 `created_at` |
| exportCostRecords 重复定义 | 编辑时误粘贴 | 删除重复，保留 1 个 |
| exportCostRecords JS 语法错误 | BOM 字符被 node 解析为非法 token | 改用数组 push+join，消除特殊字符 |
| 页面白屏 | JS 语法错误导致 Vue 初始化失败 | 逐函数 bracket 检查 + node --check 验证 |

---

### 五、修改文件清单

| 文件 | 改动 |
|------|------|
| `cost/store.py` | CostModel 新增 `throttle_rps`、`budget_period` 更新 |
| `api/routes_cost.py` | throttle_rps 字段读写 |
| `extraction/engine.py` | 信号量限速 + `_get_throttle_sem()` |
| `main.py` | 巡检 model_id 分组 + 周期窗口 + 周预算 |
| `static/extraction.html` | 限流配置 + QPS 估算 + 周选项 + exportCostRecords 修复 |
| `docs/versions/v0.14.6.md` | 版本记录 |

---

### 六、版本号

`v0.14.6`

---

<!-- ⬇️ 原 docs/versions/archive/v0.14.7.md -->

## v0.14.7 — 八爪鱼动画组件体系 + 巡检持久化修复 + 成本管理交互优化

> 基于 v0.14.6。新增 7 个八爪鱼动画组件覆盖全场景（Cost/Error/Success/Loading/EmptySearch/Forbidden/Offline）；重构告警历史为独立 CDN 组件；修复巡检持久化/预算使用率/今日筛选等多个数据 bug；成本管理支持左右分栏拖拽。32 个提交 + 7 个新组件文件。

---

### 一、八爪鱼动画组件体系

四种状态场景统一使用章鱼 IP 形象，全部抽为独立 CDN 兼容组件。

#### 1.1 CostOctopus — 成本管理空状态

**触发**：未选中成本模型时显示。

- 打字机对话气泡，随机播放引导文案（"选个模型吧，算完价格我请你吃电子小鱼干"）
- 八爪鱼身体 + 眨眼 + 扭动 + 瞳孔随机移动
- 前端提示箭头 👈 指向左侧模型列表
- 15 条文案 + 5 条提示语，从 `lines[]` 和 `hints[]` 数组随机轮播

#### 1.2 LoadingOctopus — 加载中状态

**触发**：数据加载/处理中。

- 打字机对话气泡（8 条加载主题文案）
- 双圆环旋转动画（正向 + 反向）
- 8 条触手围绕身体旋转，`--r` CSS 变量控制角度分发
- 螺旋眼（`conic-gradient` + 旋转）表现"转晕"效果
- 伪进度条（800ms 间隔随机递增，模拟加载进度）

#### 1.3 SuccessOctopus — 成功状态

**触发**：任务完成/操作成功。

- 打字机对话气泡（8 条庆祝文案）
- `bubblePop` 缓出动画
- 6 条彩色 confetti 下落 + 3 颗星星闪烁
- 4 条举手触手（`soWaveUp` 动画）+ 4 条下垂触手（`soSway` 动画）
- 身体弹跳（`soBodyBounce`）+ 皇冠摇晃（`soCrownShine`）
- 开心弯眼 + 腮红 + 大笑嘴（含舌头）
- 确认按钮 emit `confirm` 事件

#### 1.4 ErrorOctopus — 错误状态

**触发**：请求失败/系统错误。

- 打字机对话气泡（15 条哀嚎文案）
- ❌💥⚠️ 三个错误符号浮动
- 灰色烟雾上升消散
- 身体变灰 + 15° 倾斜 + 间歇抽搐（`eoBodyTwitch`）
- 8 条瘫软触手（`v-for` 遍历，静态角度分布）
- 叉叉眼（✕）+ 痛苦倒弧嘴 + 汗珠滴落
- 显示 `errorCode` prop + 双按钮（重试 / 回首页）

#### 1.5 EmptySearchOctopus — 搜索无结果

**触发**：搜索返回 0 条结果。

- 打字机对话气泡（12 条搜索主题文案），紫色 `#9b59b6` 主题
- 放大镜移动搜索 + 大问号浮动
- 侦探帽 + 眯眼动画（`esSquint`：搜索时眼睛宽度变化）
- 困惑小圆嘴（`esMouthConfused` 缩放）
- 2 条前触手拿放大镜（`esHoldWave`）+ 6 条下垂触手（`esTentacleWave`）
- 显示搜索关键词 + 建议标签（可点击 emit `search` 事件）

#### 1.6 ForbiddenOctopus — 权限不足

**触发**：用户无权限访问。

- 打字机对话气泡（12 条权限主题文案），橙色 `#e67e22` 主题
- 🚫 禁止符号脉冲 + 🔒 锁摇晃
- 🛡️ 保安帽徽章闪烁
- 严肃眼睛（带瞳孔高光）+ 倒八字眉 + 扁平嘴
- 2 条被挡触手（`foBlockedWave`）+ 4 条站岗触手（静态）
- 显示当前身份/所需身份 + 申请权限/返回按钮

#### 1.7 OfflineOctopus — 网络断开

**触发**：网络连接断开。

- 打字机对话气泡（15 条断网主题文案），灰色 `#7f8c8d` 主题
- 左右两根断开网线 + 断口火花闪烁
- WiFi 三弧 + 红色 ✕
- 身体变灰 + 睡帽 + 晕眩螺旋眼（复用 `loSpiralSpin`）
- Zzz 飘浮动画
- 8 条耷拉触手（静态，`v-for` 遍历）
- 显示断网状态 + 最后在线时间 + 重新连接按钮

#### 1.8 技术规范

所有 7 个组件统一 CDN 兼容格式：`const Component = { template, setup() { const { ref, onMounted, onUnmounted } = Vue; ... } }`，通过 `module.exports` 导出。CSS 使用命名空间前缀（`octo-` / `lo-` / `so-` / `eo-` / `es-` / `fo-` / `oo-`）避免冲突，统一定义在 `extraction.html` 中。

---

### 二、告警历史面板组件化 (AlertHistoryToggle)

#### 2.1 重构历程

| 版本 | 方式 | 问题 |
|------|------|------|
| 初版 | 内联 SVG 模板 + 条件渲染 | Vue SFC 语法（`<script setup>`、`import`）在 CDN 下不工作 |
| 终版 | 独立 JS 文件 + CDN 兼容 | 使用 `const AlertHistoryToggle = { props, template, setup() }` 格式 |

#### 2.2 功能

- 点击规则行 → 自动展开告警历史面板（触发 `rule-click` 事件）
- ✕ 蓝色 SVG 关闭按钮（位于导出按钮右侧）
- 展开状态通过 `expanded` prop 控制
- `alert-history-toggle.js` 独立文件 + `app.component()` 注册

---

### 三、巡检持久化修复

#### 3.1 问题链

| # | 问题 | 根因 | 修复 |
|---|------|------|------|
| 1 | 统计卡片数据被 30 天汇总覆盖 | API 层 `store.get_stats(days=30)` 重新计算，覆盖巡检持久化值 | API 不再用 30 天覆盖，直接读取 `cost_models.json` |
| 2 | 编辑模型后巡检值被覆盖 | `save_stats()` 写回时丢失 `month_cost` 等运行时字段 | `update_model` 保留运行时值 |
| 3 | 预算使用率不持久化 | 巡检只在内存计算，页面刷新丢失 | 巡检后写入 `budget_usage_pct` |
| 4 | 统计卡片用旧字段 | 读 `monthly_budget`（默认 0）而非 `budget_limit` | 改用 `budget_limit \|\| monthly_budget` |
| 5 | 预警模型数从 30 天窗口取 | 不应该用窗口数据判断预警 | 改用模型级 `budget_usage_pct` |
| 6 | cost_models.json 残留旧字段 | 历史遗留 | 清理无用字段 |

#### 3.2 巡检性能

巡检间隔从 300s 降至 5s，卡片近乎实时刷新。

---

### 四、成本管理 UI 优化

#### 4.1 左右分栏拖拽缩放

- 左侧模型列表 + 右侧详情，中间 2px 分割线
- 拖拽 `cost-split-divider` 调整左右比例
- 松手时自动 resize echarts 图表

#### 4.2 告警渠道卡片

- 卡片从右栏移至左栏，与规则共用宽度
- 分割间距统一：6px + 3px + 6px = 15px

#### 4.3 其他交互

| 项 | 改动 |
|----|------|
| 表头 | 「周期成本」→「周期花费」 |
| 今日筛选 | `created_at` 只显示当天数据，不再含昨天 24h |
| 动画容器 | 外包固定宽度容器，防止文字变化影响布局 |
| 动画高度 | 100% 撑满右侧面板 |

---

### 五、模型暂停/恢复

- 超限 + `limit_action="throttle"` 时自动停用模型
- 新周期（日/周/月）自动恢复
- `_extract_one` 调 LLM 前检查模型启用状态

---

### 六、QPS 估算优化

- 取近 5 分钟 / 30 分钟 / 1 小时 / 24 小时四个窗口的**最大峰值**
- QPS < 0.01 时自动换算为「次/分」或「次/时」
- 打开成本编辑弹窗时重置 QPS 估算值

---

### 七、Bug 修复汇总

| 问题 | 根因 | 解决 |
|------|------|------|
| 巡检所有模型成本相同 | `sum(r.cost)` 未按 `model_id` 过滤 | 添加 model_id 过滤（已在 v0.14.6 记录） |
| 预算使用率卡片显示— | 旧字段 `monthly_budget` 为 0 | `budget_limit \|\| monthly_budget` |
| 编辑模型覆盖巡检值 | `save_stats()` 未保留运行时字段 | `update_model` 保留运行时值 |
| API 用 30 天覆盖持久化值 | `store.get_stats(days=30)` | API 直接读成本模型数据 |
| 预警模型数不准确 | 从 30 天窗口聚合 | 改读模型级 `budget_usage_pct` |
| 今日筛选含昨天数据 | `created_at` 时间范围处理 | 严格限定当天 00:00 起 |
| Vue SFC 组件 CDN 报错 | `<script setup>` + ESM import | 全部改为 `Vue.ref` 格式 |
| 动画触手角度重叠 | keyframe 用 `var(--r)` 但未传入 | 内联 style 设置 `--r` |
| 动画 `lineTimer` 未清理 | 闭包 setTimeout 未存引用 | 补声明 + `onUnmounted` cleanup |

---

### 八、修改文件清单

| 文件 | 改动 |
|------|------|
| `static/js/cost-octopus.js` | **新增** — 成本管理空状态八爪鱼组件 |
| `static/js/loading-octopus.js` | **新增** — 加载中八爪鱼动画组件 |
| `static/js/success-octopus.js` | **新增** — 成功状态八爪鱼动画组件 |
| `static/js/error-octopus.js` | **新增** — 错误状态八爪鱼动画组件 |
| `static/js/empty-search-octopus.js` | **新增** — 搜索无结果八爪鱼动画组件 |
| `static/js/forbidden-octopus.js` | **新增** — 权限不足八爪鱼动画组件 |
| `static/js/offline-octopus.js` | **新增** — 网络断开八爪鱼动画组件 |
| `static/js/alert-history-toggle.js` | **新增** — 告警历史面板 CDN 组件 |
| `static/extraction.html` | 七组件 CSS（octo-/lo-/so-/eo-/es-/fo-/oo-）+ 告警历史重构 + 拖拽分栏 + UI 调整 + QPS 估算优化 |
| `cost/store.py` | 运行时字段保留 + 旧字段清理 + 暂停/恢复 |
| `api/routes_cost.py` | 读取持久化值 + 暂停/恢复接口 |
| `main.py` | 巡检持久化 budget_usage_pct + 新周期恢复 + 性能优化 |
| `docs/versions/v0.14.7.md` | 版本记录 |

---

### 九、版本号

`v0.14.7`

---

<!-- ⬇️ 原 docs/versions/archive/v0.14.8.md -->

## v0.14.8 — 数据审校树形化 + ReviewOctopus 动画组件 + JSON 修复

> 基于 v0.14.7。数据审校左侧列表从一维平铺升级为任务树形结构；新增 ReviewOctopus 空状态动画组件；管线集成 json_repair 修复残缺 JSON；成本巡检改为可配置。4 个文件变更 + 2 个新增文件。

---

### 一、数据审校左侧列表树形化

#### 1.1 改造前

一维平铺列表，所有审校记录不分任务直接排列。审核员无法直观区分文档归属，批量操作只支持单选，列表信息杂乱。

#### 1.2 改造后

| 功能 | 实现 |
|------|------|
| 树形结构 | `deskRawTree` → `deskFilteredTree` → `pagedDeskTree` 三层 computed，按 `task_id` 分组 |
| 展开/收起 | 父节点 ▶ 箭头，点击切换，`localStorage` 缓存状态，刷新不丢失 |
| 搜索自动展开 | 搜任务名/文档名 → 匹配的任务自动展开 + 高亮子文档 |
| 双层复选框 | 父节点：全选 ✓ / 半选 ◐ / 空 ○；子节点独立勾选；底部浮现批量操作 bar |
| 批量操作 | 批量通过/驳回，自动过滤已办结/占用中文档 |
| 任务进度标签 | 📁 任务名 + `待审: N / 总数 M`，全部办结置灰 |
| 文档状态标签 | 待审核(灰) / 已通过(绿) / 已驳回(红)，复用现有 tag 体系 |
| 键盘导航 | N 键遍历 `deskVisibleDocs`——只走展开的可见子文档，跳过父节点，跨任务连续切换 |
| 分页 | 外层按任务组分页，每页 10 个任务组，不用改 API |

#### 1.3 审核统计联动

审核统计新增「按任务汇总」表——展示每个任务的待审/已审/通过率，点击任务名直接跳转数据审校并自动搜索该任务名。

---

### 二、ReviewOctopus 空状态动画组件

#### 2.1 组件设计

审校页面未选中文档时，右侧展示审核主题八爪鱼动画，替代原来的纯文字提示。

| 元素 | 说明 |
|------|------|
| 对话气泡 | 15 条审核主题文案 + 5 条提示语，打字机轮播 |
| 法官帽 ⚖️ | 黑色帽顶+帽檐+徽章 |
| 待审文件堆 | 3 张叠放文档，带红色「待审」印章，浮动动画（`roDocFloat` + `--r` 角度变量） |
| 放大镜 🔍 | 金色镜框+手柄+反光，搜索移动动画（`roMagReview`） |
| 印章「审」 | 随机触发盖章动画（`roStampDown` + 墨水扩散 `roInkSpread`） |
| 对勾 ✓ | 盖章后闪现 |
| 4 条审核触手 | v-for + `--r` 角度，`roReviewWave` 波浪动画 |
| 4 条下垂触手 | `roTentacleWave` 波浪动画（与 cost-octopus 的 `tentacleWave` 独立，避免 +5deg 旋转冲突） |
| 待审计数 badge | `pendingCount` prop 传入，红色脉冲动画 |

#### 2.2 技术规范

严格对标 `loading-octopus.js` CDN 范式：
- `const ReviewOctopus = { props, template, setup() { const { ref, onMounted, onUnmounted } = Vue; ... } }`
- CSS `ro-` 命名空间，8 个独立 keyframe
- 复用已有 keyframe：`blink` / `bubblePop` / `bodyFloat` / `lookAround` / `pointLeft`
- 触手用 `v-for` + `--r` CSS 变量控制角度
- 对话气泡用双 div 箭头（与 `loading-octopus` 一致）

#### 2.3 遇到的问题

1. **初始版本直接用原版 class 名（无前缀）**——与 cost-octopus 的 `tentacleWave` keyframe 冲突（该版本额外 +5deg 旋转），改名为 `roTentacleWave` 解决
2. **尝试用 `transform: scale()` 放大整体**——CSS `transform` 是单值属性，子元素动画（触手 keyframe）的 `transform` 会覆盖父级 `scale`，改为逐元素放大尺寸
3. **整体放大 1.3 倍**——舞台 220→286×200→260，身体 90→115×80→105，所有子元素等比缩放

---

### 三、JSON 修复

管线 `_parse_json_response` 新增第二步：直接 `json.loads` 失败后，调用 `json_repair.repair_json()` 修复残缺 JSON 再解析。能修的问题：缺引号、多余逗号、尾部截断、单引号 key 等。

解析链路：`json.loads → repair_json → 提取 ```json 块 → 提取 { } 对`

新增依赖：`json-repair>=0.30.0,<1.0.0`（pyproject.toml）

---

### 四、成本巡检可配置

| 配置项 | 默认值 | 说明 |
|------|--------|------|
| `COST_PATROL_INTERVAL_SECONDS` | 120 | 巡检间隔（秒） |
| `COST_PATROL_LOG_INTERVAL_SECONDS` | 3600 | 日志打印间隔（秒），0=每次打印 |

在 `.env` 中修改即可，无需改代码。`config.py` 新增 `Settings` 字段，`main.py` 读取。

---

### 五、其他优化

- **`_trigger_review` 异常不再静默吞掉**——原 `except Exception: pass` 改为 `logger.warning`
- **离开数据审校 Tab 自动清理 `previewItem`**——`watch(tab, ...)` 防止切到其他页面弹出结果预览 Modal
- **告警历史导出/关闭按钮 SVG 间距**：`3px → 2px`

---

### 六、修改文件清单

| 文件 | 改动 |
|------|------|
| `static/js/review-octopus.js` | **新增** — 数据审校空状态八爪鱼动画组件（210 行） |
| `static/css/extraction.css` | **新增** — `ro-` 命名空间 CSS（70 行） |
| `static/extraction.html` | 数据审校树形化（+150 行 JS + 50 行模板）+ ReviewOctopus 集成 + 审核统计联动 |
| `extraction/engine.py` | `_parse_json_response` 新增 `json_repair` 修复步骤；`_trigger_review` 异常日志 |
| `pyproject.toml` | 新增 `json-repair` 依赖 |
| `config.py` | 新增 `cost_patrol_interval_seconds` / `cost_patrol_log_interval_seconds` |
| `main.py` | 成本巡检读取配置；巡检间隔 5s→120s；日志每小时打印一次 |
| `.env.example` | 新增 `COST_PATROL_*` 配置项说明 |
| `docs/versions/v0.14.8.md` | 版本记录 |

---

### 七、版本号

`v0.14.8`

---

<!-- ⬇️ 原 docs/versions/archive/v0.14.9.md -->

## v0.14.9 — 数据审校交互深度优化 + 文档锁机制 + 状态筛选

> 基于 v0.14.8。数据审校左侧列表 UI 规范化、树形交互完善、文档并发锁、状态筛选、右键菜单、键盘导航增强。3 个文件变更。

---

### 一、左侧树形列表 UI 规范化

#### 1.1 视觉规范

| 规范项 | 数值 |
|--------|------|
| 父节点（任务文件夹）行高 | 44px |
| 子节点（文档）行高 | 36px |
| 父节点字重 | 500（Medium） |
| 子节点字重 | 400（Regular） |
| 子节点缩进 | padding-left:36px + border-left:2px 竖线 |
| 节点间距 | gap:8px 统一 |
| 文字颜色 | 主 #333 / 次要 #666 |
| 父节点背景 | `var(--c-surface-alt)` 浅灰区分层级 |
| 父名称截断 | `text-overflow:ellipsis` + `:title` tooltip |

#### 1.2 图标体系

| 位置 | 收起 | 展开 |
|------|------|------|
| 展开箭头 | `Icons.chevronRight` | `Icons.chevronDown` |
| 文件夹 | `Icons.folder` | `Icons.folderOpen`（蓝色） |
| 文档 | `Icons.file`（灰色 12px） |

全部使用 SVG 线性图标，统一 `align-items:center` 确保与文字基线对齐。

#### 1.3 进度标签

父节点右侧：`待审：N/M`，待审数 ≥ 5 时数字变橙色 `#f59e0b` 弱提醒。

#### 1.4 文档状态标签

- 待审核：**隐藏标签**，仅显示时间（减少视觉噪音）
- 已通过：绿色标签
- 已驳回：红色标签
- 占用中：红色标签 + opacity:0.6 + cursor:not-allowed + 禁止点击/勾选

#### 1.5 列表内置功能

| 功能 | 说明 |
|------|------|
| 面板内搜索栏 | 🔍 搜索任务/文档名称，支持文件名（source_ref）模糊匹配，与头部搜索同步 |
| 全部展开/收起 | 两个按钮，hover 蓝底蓝字特效 |
| 状态筛选标签 | 全部 / 待审核 / 已通过 / 已驳回，切换即过滤 |

---

### 二、文档并发锁机制

#### 2.1 后端

| 改动 | 文件 |
|------|------|
| `ReviewRecord` 新增 `locked_by`、`locked_at` 字段 | `review/store.py` |
| `POST /review/records/:id/lock` | `api/routes_review.py` |
| `POST /review/records/:id/unlock` | 同上 |
| `PUT /review/records/:id` 操作前锁校验 | 同上 |
| 操作完成自动解锁 | 同上 |
| 锁超时：30 分钟自动过期 | 同上 |
| list 响应新增 `locked_by`、`locked_at` | 同上 |
| list 响应新增 `source_ref`（从提取结果查文件名） | 同上 |

#### 2.2 前端锁逻辑

```
点文档 → POST /lock → 成功：正常加载
                     → 409：toast "已被 XX 占用"，无法打开

切文档 → deskUnlock() 释放旧锁 + 锁新文档
操作（通过/驳回/转派） → 自动解锁
离开审校 Tab → watch(tab) 自动解锁
```

`deskIsLockedByOther(c)` 判断规则：`c.locked_by` 存在且当前未选中该文档 → 占用中。

#### 2.3 遇到的问题

1. **页面加载后所有文档显示「占用中」**：`loadDeskRecords` 从 API 拉取的记录可能带有上次会话遗留的 `locked_by`。修复：加载时本地清空所有 `locked_by`，真正的并发由 API 409 拦截。
2. **切换文档后旧文档仍显示占用中**：`deskSelect` 未在选新文档前释放旧锁。修复：`deskSelect` 首行调用 `deskUnlock()`。
3. **JWT 解析用户名失败导致误判**：最初尝试从 JWT 解析 `sub` 字段匹配 `locked_by`，但不同部署环境 JWT 格式不一致。修复：改为基于 `deskSelected` 判断——当前选中的文档就是自己锁的。

---

### 三、交互增强

#### 3.1 键盘导航

| 键 | 无选中 | 有选中 |
|----|--------|--------|
| ↓ | 选中第一条 | 下一条 |
| ↑ | 选中第一条 | 上一条 |
| Enter | — | 通过 |
| R | — | 驳回 |
| T | — | 转派 |

跨任务跨页连续遍历，输入框内自动禁用。

#### 3.2 右键菜单

| 右键位置 | 菜单项 |
|---------|--------|
| 任务文件夹 | ✏️ 重命名 / 📥 导出 CSV |
| 文档条目 | 📋 查看详情 / 复制文件名 |

`position:fixed` 浮层，点击空白处自动关闭。

#### 3.3 审核配置按钮

参考「告警通知 → 新建规则」按钮风格：`tool-btn tool-btn-primary`，32px 高，13px 字号，蓝色阴影 + hover 上浮 1px。

---

### 四、数据展示优化

- 去掉 `?status=pending` 筛选，左侧树展示全部记录（待审+已通过+已驳回）
- `deskBadge` 只统计 `status==='pending'`
- 去掉头部 "N 条" 计数显示
- `deskDocName(c)` 优先显示 `source_ref`（文件名），无则降级 `#结果ID`
- 审核统计「按任务汇总」表点击任务名 → 跳转数据审校并自动搜索

---

### 五、修改文件清单

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | 树形 UI 规范化 + 锁机制 + 状态筛选 + 右键菜单 + 键盘导航 + 审核配置按钮 |
| `api/routes_review.py` | lock/unlock 端点 + 操作锁校验 + source_ref 补充 + 响应字段 |
| `review/store.py` | ReviewRecord 加 locked_by/locked_at + 持久化 |
| `docs/versions/v0.14.9.md` | 版本记录 |

---

### 六、版本号

`v0.14.9`

---

<!-- ⬇️ 原 docs/versions/archive/v0.14.10.md -->

## v0.14.10 — 驳回抽屉 + 转派面板 + 四栏拖拽

> 基于 v0.14.9。驳回/转派交互从浏览器 prompt() 替换为内嵌抽屉面板；四栏支持拖拽调整宽度。2 个文件变更。

---

### 一、驳回抽屉

#### 1.1 改造前

`deskReject()` → 浏览器 `prompt('驳回原因（可选）:')` — 系统弹窗，阻断操作。

#### 1.2 改造后

点击【驳回】→ 底部引出内嵌抽屉（`max-height: 0 → 260px`），推高三栏但不遮挡内容。

| 功能 | 实现 |
|------|------|
| 标题 | 「驳回文档」+ ✕ 关闭 |
| 输入区 | Textarea 自动聚焦，占位「请填写驳回意见...」 |
| 操作 | [取消] + [确认驳回]（红色危险按钮） |
| 关闭方式 | ✕ / 取消 / ESC / 点遮罩 |
| 提交 | Ctrl+Enter / 点击确认 → API 提交 → 自动下一条 |
| 缓存 | `localStorage` 保存输入，关闭重开自动恢复 |
| 批量驳回 | 复用同一抽屉，批量提交 |

#### 1.3 联动

点击通过/跳过/转派时，驳回抽屉自动关闭。

---

### 二、转派面板

#### 2.1 改造前

`deskTransfer()` → 浏览器 `prompt('转派给（输入用户名）:')`。

#### 2.2 改造后

点击【转派】→ 内嵌面板，搜索+多选用户。

| 功能 | 实现 |
|------|------|
| 用户来源 | 审核员（reviewAuditors）+ 权限用户（permUsers），去重合并 |
| 搜索 | 输入即时过滤 |
| 多选 | 点击用户标签切换选中/取消，蓝底高亮 |
| 确认 | 显示已选人数，无选中时 disabled |

---

### 三、四栏拖拽分割线

#### 3.1 改造

| 位置 | 改动 |
|------|------|
| 树形列表 ↔ 审校区 | 分割线可拖拽，最小 200px |
| 原文 ↔ 字段 | 分割线可拖拽，最小 180px |
| 字段 ↔ JSON | 分割线可拖拽，最小 180px |
| `result-three` | `display:grid` → `display:flex`，各栏 `flex:1` |

分割线 4px 宽，hover 蓝色，点击区扩到 10px。

---

### 四、遇到的问题

1. **页面白屏（多次）**：反复出现额外 `</div>` 导致模板编译失败。根因是 Edit 替换时匹配到了多余的空行或缩进，产生孤儿闭合标签。
2. **排查方法论**：最终通过 `git stash` 回退 HTML 确认问题在 extraction.html，再通过"干净模板 + 当前 JS"验证问题在 JS，最后从零开始逐步加功能，每步验证。

---

### 五、修改文件清单

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | 驳回抽屉 JS+模板 + 转派面板 JS+模板 + 四栏分割线 + 拖拽 handler + return 更新 |
| `static/css/extraction.css` | 驳回抽屉样式 + col-divider 样式 + result-three flex 改造 |
| `docs/versions/v0.14.10.md` | 版本记录 |

---

### 六、设计讨论：文件解析时机

#### 6.1 现状

新建任务 Wizard Step 0（选择数据源）上传文件后**立即在本地解析**（PDF/DOCX → 纯文本），而非等到任务执行时再解析。

#### 6.2 原因

当前本地文件解析走的是**前端 JS**（浏览器端读取文件内容），不是后端服务。如果不在上传时就完成解析，纯文本内容没有地方持久化存储——后端只存了文件元数据（`doc_id`），执行引擎拿不到文本。

#### 6.3 理想方案

解析应在任务执行阶段由后端引擎完成：`读取文件 → 解析 PDF/DOCX → 得到文本 → LLM 提取`。这样 Wizard 回归纯粹配置（选文件、选配置、选模型），不卡等待。但需要将文件解析能力从前端 JS 迁移到后端 Python服务。

#### 6.4 暂缓原因

当前本地解析依赖浏览器能力（FileReader API），无需后端额外部署解析服务。迁移到后端需要引入 PDF/DOCX 解析库（如 PyMuPDF、python-docx），增加部署依赖和处理大文件的资源开销。

---

### 七、修复：成本管理预算使用率数值反复横跳

#### 7.1 问题

前端 `month_cost`（周期花费）和 `budget_usage_pct`（预算使用率）数值不稳定——一会儿显示正确的周期值，一会儿变成 30 天累计值。

#### 7.2 根因

巡检每次循环先调用 `store.get_stats()`，该方法内部会**用 30 天累计数据覆盖** `budget_usage_pct` 和 `month_cost`；之后巡检再按 `budget_period` 重新计算一遍。如果前端在两步之间读取数据，就会拿到错误的 30 天值。

#### 7.3 修复

`cost/store.py` `get_stats()` 不再覆盖 `budget_usage_pct` 和 `month_cost`。`pct` 仍保留为局部变量用于 `alert_count` 统计。这两个字段**仅由巡检写入**，数值不再横跳。

---

### 八、版本号

`v0.14.10`

---

<!-- ⬇️ 原 docs/versions/archive/v0.14.11.md -->

## v0.14.11 — 批量驳回走抽屉 + 操作日志修复 + 审校修正记录

> 基于 v0.14.10。批量驳回从 prompt() 迁移到抽屉；修复操作日志用户名始终显示 unknown；新增审校修正操作记录。2 个文件变更。

---

### 一、批量驳回走抽屉

#### 1.1 改造前

`deskBatchReject()` → `prompt('批量驳回原因（可选）:')`，与单条驳回体验不统一。

#### 1.2 改造后

批量驳回复用单条驳回的同一抽屉。勾选多条 → 点击批量驳回 → 抽屉填入原因 → 确认后逐条提交，成功/失败计数提示。

`deskRejectConfirm` 统一处理单条和批量两种模式。

---

### 二、操作日志用户名修复

#### 2.1 问题

审核管理操作日志中**所有操作人都是 `unknown`**。

#### 2.2 根因

`routes_review.py` 使用 `request.scope.get("user", "unknown")` 获取用户名，但 auth 中间件存入的键是 `"username"`，键名不匹配导致始终返回兜底值。

#### 2.3 修复

9 处 `scope.get("user", ...)` → `scope.get("username", ...)`。

---

### 三、审校修正操作记录

#### 3.1 新增端点

`POST /api/v1/review/logs` — 前端主动写入操作日志。

#### 3.2 前端集成

`saveResultEdit()` 保存修改后异步调用 `POST /review/logs` 记录 `action:"correct"`，目标为 `source_ref`，详情为"修正提取字段"。

---

### 四、「分配给我的」筛选

树形列表搜索栏右侧新增「我的」按钮，点击只显示当前用户的待审文档。JWT 解析获取当前用户，按 `auditor_username` 过滤。

---

### 五、已办结自动折叠

任务文档全部审完后，父节点置灰（opacity:0.6），标签改为「已办结」，自动收起不再展开。

---

### 六、审核员负载可视化

审核员列表+审核统计中，待审数颜色预警：≥10 橙色、≥20 红色。

---

### 七、撤回操作

已通过/已驳回的文档支持撤回，操作栏显示「↩ 撤回」按钮。后端 `PUT /review/records/:id` 新增 `action:"undo"`，恢复 `pending` 状态并写入操作日志。

---

### 八、修改文件清单

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | 批量驳回走抽屉 + saveResultEdit 加修正日志 +「我的」筛选 |
| `api/routes_review.py` | 操作日志 `user→username` + 新增 POST /logs 端点 |
| `docs/versions/v0.14.11.md` | 版本记录 |

---

### 九、审核趋势图表 + 布局优化

- 审核统计新增近7天趋势图（柱状+折线，双Y轴）
- 按任务汇总与趋势图左右分栏（38%/62%），col-divider 可拖拽
- 修复首次切换到统计Tab图表不渲染（watch+setTimeout）
- 通过率修正：approved/total 替代 reviewed/total
- 已办结自动折叠：pendingCount=0 时置灰+收起+标签改「已办结」
- 审核员负载可视化：待审数≥10橙色、≥20红色

---

### 十、版本号

`v0.14.11`

---

<!-- ⬇️ 原 docs/versions/archive/v0.14.12.md -->

## v0.14.12 — 全局任务并发上限 + 审核统计趋势图 + 多项交互优化

> 基于 v0.14.11。新增系统级全局任务并发上限配置；审核统计新增趋势图表；多项数据审校交互优化。7 个文件变更。

---

### 一、全局任务并发上限

#### 1.1 问题

此前无系统级并发控制——无 `rate_limit` 策略时任务来多少跑多少，存在打爆模型 API 的风险。

#### 1.2 实现

| 层 | 改动 |
|----|------|
| `config.py` | 新增 `max_concurrent_tasks: int = 3` |
| `.env.example` | 新增 `MAX_CONCURRENT_TASKS=3` |
| `schedule/engine.py` | `_check_limits` 用系统配置兜底，替代 `None`（不限） |
| `api/routes_schedule.py` | stats 返回 `max_concurrent`，利用率按实际值计算 |
| `main.py` | 启动日志显示最大并发数 |

#### 1.3 设计讨论

调度管理（优先级、限流策略、任务链）是在多用户高并发假设下提前建设的。`priority` 策略的 `boost_conditions` 字段在前端可配但后端未实现（`boost_priority` 方法仅打日志，未操作队列）。全局并发上限是当前唯一真正起控制作用的调度功能。

---

### 二、审核统计趋势图

- 审核统计新增近 7 天趋势图（柱状审核量/通过量 + 折线通过率，双 Y 轴）
- 按任务汇总与趋势图左右分栏（38%/62%），`col-divider` 可拖拽
- 切到统计 Tab 时 `watch(reviewTab)` 延迟渲染 echarts
- 通过率公式修正：`approved/total`

---

### 三、数据审校交互优化

| 功能 | 说明 |
|------|------|
| 「分配给我的」筛选 | 树形列表搜索栏右侧「我的」按钮，JWT 解析用户名过滤 |
| 已办结自动折叠 | `pendingCount=0` 时节点置灰/收起/标签改「已办结」 |
| 审核员负载可视化 | 待审数 ≥10 橙色、≥20 红色 |
| 撤回操作 | 已通过/驳回文档可撤回，后端新增 `action:"undo"` |
| 审校修正记录 | `saveResultEdit` 保存时自动写操作日志 |
| 批量驳回走抽屉 | 复用单条驳回抽屉，`deskRejectConfirm` 统一处理 |
| 操作日志用户名修复 | `routes_review.py` 9 处 `"user"` → `"username"` |
| 已办结不展开 | `pendingCount===0` 时禁止展开子文档 |

---

### 四、修改文件清单

| 文件 | 改动 |
|------|------|
| `config.py` | 新增 `max_concurrent_tasks` |
| `.env.example` | 新增 `MAX_CONCURRENT_TASKS` |
| `schedule/engine.py` | 系统配置兜底全局并发 |
| `api/routes_schedule.py` | stats 返回 `max_concurrent` |
| `api/routes_review.py` | 日志用户名修复 + POST logs + undo 操作 |
| `static/extraction.html` | 趋势图 + 筛选 + 折叠 + 撤回 + 批量驳回 + 修正日志 |
| `main.py` | 启动日志显示并发上限 |
| `docs/versions/v0.14.12.md` | 版本记录 |

---

### 五、版本号

`v0.14.12`

---

<!-- ⬇️ 原 docs/versions/archive/v0.14.13.md -->

## v0.14.13 — 任务优先级系统 + 抢占调度 + 数据库 LIMIT

> 基于 v0.14.12。任务创建时支持设置优先级；调度引擎实现抢占（高优先级暂停低优先级）；修复 enqueue 死循环；数据库字段读取支持 LIMIT。5 个文件变更。

---

### 一、任务优先级系统

#### 1.1 Wizard 新增优先级

新建任务 Step 3（执行设置）新增「任务优先级」选择器：1(最低)/3(低)/5(普通)/7(高)/9(紧急)，默认 5。

#### 1.2 调度引擎优先级队列

不再需要"优先级策略"——优先级排队和抢占是系统默认行为，始终生效：

```
max_concurrent_tasks=3 个 slot 全满时：
  ├─ 新任务直接排队，按优先级 max-heap 排序出队
  └─ 新任务优先级 > 某个运行中任务 → 抢占：暂停低优先级的，新任务立刻跑
```

被抢占任务：协程暂停（不销毁），`cursor.last_idx` 记录进度，slot 空出后自动恢复，从断点继续。

#### 1.3 优先级策略移除

从前端下拉和配置模板中删除「优先级策略」类型。该策略原本的 `default_priority`/`preemption`/`boost_conditions` 全部废除——优先级由任务自身决定，抢占默认开启，无手动配置项。

---

### 二、关键修复

| 问题 | 根因 | 修复 |
|------|------|------|
| 任务死循环重复执行 | `enqueue` 里 `can_run=true` 时 spawn 了 `run_task`，而 `run_task` 又调 `enqueue` | `enqueue` 移除 executor 调用，只做队列管理，执行由调用方负责 |
| 已有文件集数据为空 | 前端发 `file_ids` 数组，后端读 `file_set_id` 字符串 | `_read_existing_files` 改为读 `file_ids` |
| 数据库读取无 LIMIT | `batch_size` 字段未在 SQL 中使用 | `_read_db` 加 `LIMIT {batch_size}` |

---

### 三、调度策略现状梳理

| 策略类型 | 状态 |
|---------|------|
| 优先级 `priority` | 已移除 — 优先级排队+抢占是系统默认行为，不再作为可选策略 |
| 限流 `rate_limit` | 部分实现 — `max_concurrent` 可覆盖系统值，但多维度/溢出处理未实现 |
| 任务链 `task_chain` | 未实现 — 无引擎代码 |
| 定时预留 `scheduled_reserve` | 部分实现 — 全局预留槽位生效，时间段窗口未实现 |

---

### 四、修改文件清单

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | Wizard 加优先级选择器 + 删优先级策略 + 数据库字段去 batch_size 改读取上限 |
| `schedule/engine.py` | 抢占+boost 实现 + enqueue 修复 + 策略简化 |
| `extraction/engine.py` | 任务自身优先级读取 + _read_db LIMIT + _read_existing_files 修复 + 暂停恢复 |
| `config.py` | `max_concurrent_tasks` 系统配置 |
| `.env.example` | `MAX_CONCURRENT_TASKS` 配置项 |
| `docs/versions/v0.14.13.md` | 版本记录 |

---

### 五、版本号

`v0.14.13`

---

<!-- ⬇️ 原 docs/versions/archive/v0.14.14.md -->

## v0.14.14 — 限流策略完善 + 单用户并发限制 + 多项引擎修复

> 基于 v0.14.13。限流策略从多维度单选升级为独立配置项；引擎新增单用户并发限制；修复 enqueue 竞争条件、degraded 字段缺失等多个 bug。5 个文件变更。

---

### 一、限流策略重构

#### 1.1 问题

旧版 `rate_limit` 用 `dimension` 单选（global / per_user / per_model 三选一），无法同时设全局和单用户限制。多个字段（max_queue、queue_timeout）前端可见但引擎未实现。

#### 1.2 改造

| 配置项 | 状态 | 说明 |
|--------|------|------|
| `max_concurrent` | ✅ | 覆盖 `MAX_CONCURRENT_TASKS`，策略值优先 |
| `per_user_max` | ✅ 新增 | 覆盖 `MAX_CONCURRENT_TASKS_PER_USER`，0=不限 |
| `reserved_slots` | ✅ | 给定时任务预留的快速通道 |
| `overflow: queue/reject` | ✅ | 排队 / 拒绝 |
| `overflow: degrade` | 🔸 占位 | 已预留字段，引擎占位未实现具体降级逻辑 |
| `max_queue` | ✅ 新增 | 队列上限，超限返回 rejected |
| `queue_timeout` | ✅ 新增 | 排队超时分自动取消 |
| `show_wait` | ✅ 新增 | `get_queue_status` 返回估算等待时间 |
| `dimension` | ❌ 移除 | 被 `max_concurrent` + `per_user_max` 替代 |

前端策略编辑 Modal 同步精简，task_chain/scheduled_reserve 从下拉隐藏。

---

### 二、单用户并发限制

#### 2.1 实现

`_dequeue_loop` 出队时检查单用户上限：

```
队列取到任务 → 查 per_user_max 和全局 max_concurrent
  → 总数已满 + 该用户达上限 + 队列有其他用户 → 跳过，让给他人
  → 队列全是该用户 → 不限制（避免浪费资源）
```

#### 2.2 遇到的问题 & 解决

| 问题 | 根因 | 解决 |
|------|------|------|
| 6 个任务全部并发，无视限制 | 多任务同时提交时 `_check_limits()` 是 async 的，6 个请求全都读到 `running=0`，全部放行 | 加 `asyncio.Lock` 串行化入队 |
| 加锁后 `enqueue` 完全不工作 | `_QueueItem.degraded` 字段缺默认值，构造抛 TypeError | 加 `default=False` |
| enqueue 抛错被 `except: pass` 静默吞掉 | `run_task` 里调度异常直接回退执行 | 改为打 warning 日志 |

#### 2.3 公平性规则

单个用户提交多个任务时：系统空闲则不限制，充分利用资源。有其他用户排队时才触发单用户上限，确保公平。

---

### 三、调度引擎其他优化

- 每 60 秒打印运行/排队状态日志
- `get_queue_status` 返回估算等待时间
- `_check_limits` 简化，移除 `scheduled_reserve` 和 `dimension` 逻辑
- 引擎文件头部统一 `from ..config import settings`

---

### 四、修改文件清单

| 文件 | 改动 |
|------|------|
| `schedule/engine.py` | enqueue 加锁 + per_user 检查 + max_queue/queue_timeout + degrade 占位 + 状态日志 |
| `extraction/engine.py` | run_task 异常日志 + 调度引擎调用失败不再静默 |
| `static/extraction.html` | 限流策略 Modal 重构 + per_user_max/max_queue/queue_timeout 字段 |
| `config.py` | 新增 `max_concurrent_tasks_per_user` |
| `.env.example` | 新增 `MAX_CONCURRENT_TASKS_PER_USER` |
| `docs/versions/v0.14.14.md` | 版本记录 |

---

### 五、版本号

`v0.14.14`

---

<!-- ⬇️ 原 docs/versions/archive/v0.15.1.md -->

## v0.15.1 — 降级策略同步实际并发数 + 任务列表并发/优先级列

> 基于 v0.14.14。overflow=degrade 策略的运行时并发数从未同步到前端；新增 actual_concurrency 字段打通整条链路。5 个文件变更。

---

### 一、问题

`rate_limit` 策略设 `overflow: degrade` 后，调度引擎虽然放行（槽满也执行），但任务内部 LLM 并发数仍按创建时的 `exec_settings.concurrency` 跑，从未真正降级。

具体原因：
- `extraction/engine.py` 尝试写入 `actual_concurrency = 1`，但 `ExtractionTask` dataclass 没有此字段，`hasattr` 检查失败 → 静默丢弃
- `_persist_tasks()` 序列化也未包含该字段 → 即使写入也会在重启后丢失
- API 接口未返回该字段 → 前端拿不到

### 二、改造

#### 2.1 触发降级标记

`schedule/engine.py` — `_enqueue_locked` 中，当 `reason == "degraded"`（即 overflow=degrade 放行），给 `_QueueItem` 打上 `degraded = True`：

```python
if reason == "degraded":
    item.degraded = True
```

此前只有排队出队路径才会打标记，溢出 degrade 路径缺失。

#### 2.2 持久化 actual_concurrency

`extraction/store.py`：
- `ExtractionTask` dataclass 新增 `actual_concurrency: int = 0` 字段
- `_persist_tasks()` 序列化加入 `"actual_concurrency": t.actual_concurrency`

#### 2.3 API 返回

`api/routes_extraction.py`：
- `list_tasks` 和 `get_task` 接口均返回 `actual_concurrency`

### 三、前端

前端已有正确的回退逻辑（优先显示 `actual_concurrency`，没有则显示 `exec_settings.concurrency`），无需改动。前端新增了并发列和优先级列。

---

### 四、链路

```
用户设 overflow=degrade，max_concurrent=5，第 6 个任务入队
  → _check_limits() → can_run=True, reason="degraded"
  → item.degraded = True
  → 进 _running，立即执行
  → extraction engine 检测 degraded → concurrency=1
  → update_task({"actual_concurrency": 1}) → 持久化
  → API 返回 actual_concurrency: 1
  → 前端「并发」列显示 1（琥珀色）
```

---

### 五、修改文件

| 文件 | 改动 |
|------|------|
| `schedule/engine.py` | `_enqueue_locked` 中 degrade 放行时设 `item.degraded = True` |
| `extraction/store.py` | `ExtractionTask` 加 `actual_concurrency` 字段 + 持久化 |
| `extraction/engine.py` | 降级时调用 `update_task({"actual_concurrency": 1})` |
| `api/routes_extraction.py` | `list_tasks` / `get_task` 返回 `actual_concurrency` |
| `static/extraction.html` | 新增并发列 + 优先级列 |

---

### 六、版本号

`v0.15.1`

---

<!-- ⬇️ 原 docs/versions/archive/v0.15.2.md -->

## v0.15.2 — 降级任务动态恢复并发数

> 基于 v0.15.1。降级任务在系统有空位后自动恢复原始并发数。3 个文件变更。

---

### 一、问题

v0.15.1 实现了降级（concurrency → 1），但一旦降级，任务整个生命周期都以 1 并发运行，即使其他任务完成后释放了槽位也不恢复。

核心难点：
- `asyncio.Semaphore` 上限在构造时锁死，不可动态调整
- 所有协程在 `_execute` 开始时一次性创建，信号量贯穿整个生命周期

### 二、改造

#### 2.1 ResizableSemaphore（新增工具类）

`schedule/engine.py` — 实现可动态调整上限的信号量，接口兼容 `asyncio.Semaphore`：

```python
class ResizableSemaphore:
    # _limit: 可调上限
    # _in_use: 当前占用数
    # _waiters: 等待队列（deque of Future）
    #
    # resize(new_limit): 变大时唤醒等待者
    # acquire/release: 标准信号量语义
    # __aenter__/__aexit__: 支持 async with
```

`resize()` 变大时遍历等待队列，逐个 `future.set_result(None)` 唤醒休眠协程。不做新协程创建，不分配新资源。

#### 2.2 调度引擎：槽释放触发恢复

`schedule/engine.py`：
- `__init__` 加 `_sems: dict[str, tuple[ResizableSemaphore, int]]` — task_id → (信号量, 原始并发数)
- `register_sem(task_id, sem, original_concurrency)` — 执行引擎降级时注册
- `task_done()` 加 `_try_upgrade_degraded()` 调用
- `_try_upgrade_degraded()` — 遍历 degraded 任务，`running < global_max` 时 `sem.resize(orig)`

#### 2.3 执行引擎：接入 ResizableSemaphore

`extraction/engine.py`：
- 降级检测时记录 `_degraded = True` 和 `_orig_concurrency`
- `asyncio.Semaphore(concurrency)` → `ResizableSemaphore(concurrency)`
- 降级时调用 `sched.register_sem(task.id, sem, _orig_concurrency)`
- 每条数据完成后检测 `sem.limit > actual_concurrency`，自动更新持久化

### 三、时序

```
T1~T5 在跑，T6 降级进入 concurrency=1
  → T6 sem = ResizableSemaphore(1)，注册到调度引擎
  → T1 完成 → running=5, global_max=5 → 暂不恢复
  → T2 完成 → running=4 < global_max=5
      → _try_upgrade_degraded() 找到 T6
      → sem.resize(5) → 唤醒 4 个等待协程
      → item.degraded = False
  → T6 下次 flush: actual_concurrency: 1 → 5
  → 前端：1（琥珀色）→ 5（正常色）
```

### 四、修改文件

| 文件 | 改动 |
|------|------|
| `schedule/engine.py` | +`ResizableSemaphore`（~60 行）+ `_sems` + `register_sem` + `_try_upgrade_degraded` |
| `schedule/__init__.py` | 导出 `ResizableSemaphore` |
| `extraction/engine.py` | `Semaphore` → `ResizableSemaphore` + 降级注册 + 恢复检测 |

---

### 五、版本号

`v0.15.2`

---

<!-- ⬇️ 原 docs/versions/archive/v0.15.3.md -->

## v0.15.3 — 并发恢复检测移出 flush 间隔 + 日志修复

> 基于 v0.15.2。修复三个 bug：小任务恢复检测失效、非降级任务误触发、恢复日志显示错误。2 个文件变更。

---

### 一、Bug 修复

#### 1.1 小任务永不触发恢复检测

**根因**：恢复检测写在 `if completed % RESULT_FLUSH_INTERVAL == 0` 块内。`RESULT_FLUSH_INTERVAL = 5`，任务只有 4 条数据时 `4 % 5` 永远不为 0，检测从不执行。

**修复**：将恢复检测移出 flush 块，每条数据完成后都检查。

#### 1.2 非降级任务误触发

**根因**：恢复检测未判断 `_degraded` 标志。对于非降级任务（`actual_concurrency = 0`），`sem.limit > (0 or 1)` → `5 > 1` 恒为 True，每次都会误写 `actual_concurrency = 5`。

**修复**：加 `if _degraded:` 前置条件，且恢复后将 `_degraded = False` 防止重复触发。`_degraded` 加入 `_process` 闭包的 `nonlocal` 声明。

#### 1.3 调度层恢复日志显示 `5 → 5`

**根因**：先 `sem.resize(orig)` 再读 `sem.limit`，此时已是新值，日志显示 `并发恢复: 5 → 5`。

**修复**：`resize` 前保存 `old_limit = sem.limit`，日志用旧值 `并发恢复: 1 → 5`。

### 二、修改文件

| 文件 | 改动 |
|------|------|
| `extraction/engine.py` | 恢复检测移出 flush 块 + `_degraded` 条件 + nonlocal 声明 |
| `schedule/engine.py` | 恢复日志用 resize 前值 |

---

### 三、版本号

`v0.15.3`

---

<!-- ⬇️ 原 docs/versions/archive/v0.15.4.md -->

## v0.15.4 — 版本记录归档

> 基于 v0.15.3。将 v0.15.1 ~ v0.15.3 的变更内容整理为版本记录文档。无代码变更。

---

### 一、归档内容

| 版本 | 内容 |
|------|------|
| v0.15.1 | 降级策略同步实际并发数 (`actual_concurrency`) + 任务列表并发/优先级列 |
| v0.15.2 | `ResizableSemaphore` + 降级任务动态恢复并发数 |
| v0.15.3 | 恢复检测移出 flush 间隔 + `_degraded` 误触发 + 日志修复 |

---

### 二、修改文件

| 文件 | 改动 |
|------|------|
| `docs/versions/v0.15.1.md` | 新增 |
| `docs/versions/v0.15.2.md` | 新增 |
| `docs/versions/v0.15.3.md` | 新增 |

---

### 三、版本号

`v0.15.4`

---

<!-- ⬇️ 原 docs/versions/archive/v0.15.5.md -->

## v0.15.5 — 调度策略编辑区超限处理增加策略说明

> 基于 v0.15.4。三种超限策略（排队/拒绝/降级）切换时显示对应的行为说明。1 个文件变更。

---

### 一、改动

`static/extraction.html` — 在「超限处理」下拉框下方，根据当前选中值 `v-if` 显示对应的策略说明：

| 策略 | 图标色 | 说明 |
|------|--------|------|
| `queue` 排队等待 | 🔵 蓝 | 进入等待队列，按优先级出队。并发不变。可通过最大排队数/排队超时控制。 |
| `reject` 拒绝执行 | 🔴 红 | 直接取消任务。适合严格限流场景，需手动重试。 |
| `degrade` 降级执行 | 🟠 琥珀 | 立即执行但内部并发降至 1，槽位释放后自动恢复。 |

每条说明用 `v-if="schedPolicyEdit.config.overflow==='...'"` 控制显隐，复用已有的 `Icons.bulb` 图标。

---

### 二、修改文件

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | 超限处理 select 下方新增 3 条策略说明 |

---

### 三、版本号

`v0.15.5`

---

<!-- ⬇️ 原 docs/versions/archive/v0.15.6.md -->

## v0.15.6 — 调度策略编辑表单必填校验 + 呼吸红框提醒

> 基于 v0.15.5。策略编辑 Modal 增加必填校验：空字段提交时显示呼吸红框动画和错误提示。2 个文件变更。

---

### 一、改动

#### 1.1 必填标记

| 字段 | 改动 |
|------|------|
| 策略名称 | 加红色 `*`，空值提交显示呼吸红框 + 错误提示 |
| 最大并发数 | 加红色 `*`，未设或 <1 时显示呼吸红框 + 错误提示 |
| 策略类型 | 去掉红色 `*`（仅一个选项，无需标记必填） |

#### 1.2 呼吸红框动画

`extraction.css` 新增 `@keyframes pulseError`：红框明暗呼吸效果（`1.2s ease-in-out infinite`）。

提交校验失败时给对应 input 添加 `.pulse-error` class，用户输入时自动清除。

#### 1.3 校验逻辑

`saveSchedPolicy()` 中检查：
- 名称非空
- `max_concurrent >= 1`

任一失败 → 设置对应 error ref → 显示呼吸框 + 错误文字 → `return` 阻止提交。

---

### 二、修改文件

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | 必填红星 + 校验状态 + saveSchedPolicy 重构 |
| `static/css/extraction.css` | +`@keyframes pulseError` + `.pulse-error` |

---

### 三、版本号

`v0.15.6`

---

<!-- ⬇️ 原 docs/versions/archive/v0.15.7.md -->

## v0.15.7 — 移除调度管理「优先级队列」tab

> 基于 v0.15.6。优先级已内置到引擎中，无需独立配置页面。1 个文件变更。

---

### 一、改动

`static/extraction.html` — 调度管理页删除「优先级队列」子 tab（tab 数组去项 + 内容区移除）。

优先级通过任务创建时的 `exec_settings.priority` 设置，引擎 `ScheduleEngine` 内置 priority queue + 抢占调度，不需要额外策略配置。

---

### 二、修改文件

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | -14 行，移除队列 tab |

---

### 三、版本号

`v0.15.7`

---

<!-- ⬇️ 原 docs/versions/archive/v0.16.0.md -->

## v0.16.0 — 调度策略编辑 Modal 重构为右侧抽屉 + DAG 编辑器全面升级

> 基于 v0.15.7。将居中弹窗改为右侧 520px 抽屉；DAG 画布从直线/无端口/demo 级升级为贝塞尔曲线/端口系统/网格吸附。2 个文件变更。

---

### 一、Modal → 右侧抽屉

| 项目 | 旧 | 新 |
|------|----|----|
| 容器 | 居中 Modal (540px) | 右侧抽屉 (520px) |
| 遮罩 | 全屏半透明黑 | 半透明 + backdrop-blur |
| 动画 | 无 | `dragIn` 从右滑入 250ms |
| 内容 | 平铺表单 | 独立卡片分组 |
| 按钮 | 内联底部 | 固定底部，取消描边 + 保存主色 |

#### 卡片结构

- 📋 **基本信息**：策略名称 `*`、策略类型、启用/停用
- ⚙️ **限流配置** (rate_limit)：最大并发、单用户上限、超限处理 + 策略提示、预留槽位、排队参数
- 🔀 **数据流预览** (task_chain)：链路描述、DAG 画布、节点工具栏、节点配置面板
- ⏱️ **调度配置** (task_chain)：断点续传、节点最大重试

### 二、DAG 编辑器升级

| 改进 | 说明 |
|------|------|
| 贝塞尔曲线 | `dagEdgePath()` 生成三次贝塞尔 SVG path |
| 节点端口 | 蓝点输入 / 绿点输出，容器固定 110px |
| 网格吸附 | 20px 背景网格 + `Math.round(x/20)*20`，Shift 跳过 |
| 节点视觉 | 提取/重试 100×36 圆角矩形，条件 80×80 圆形琥珀色 |
| 选中态 | 蓝色辉光 + scale(1.05) |
| 连选态 | `_sel` 节点琥珀光标记连线起点 |
| 工具栏 | 补全开始/结束按钮，所有按钮带 emoji |
| 连线逻辑 | 序列选中两节点 → 点击连线 → 防重复检查 |

### 三、task_chain 策略类型开放

策略类型下拉新增「任务链」选项，可直接创建和编辑。

### 四、修改文件

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | +117/-56，Modal 重构为抽屉，DAG 全面升级 |
| `static/css/extraction.css` | +`@keyframes dragIn` 抽屉滑入动画 |

### 五、版本号

`v0.16.0`

---

<!-- ⬇️ 原 docs/versions/archive/v0.16.1.md -->

## v0.16.1 — 抽屉加宽720px + DAG网格/缩放/平移优化

> 基于 v0.16.0。抽屉尺寸、间距、画布交互细节打磨。1 个文件变更。

---

### 一、改动

| 项目 | 旧 | 新 |
|------|----|----|
| 抽屉宽度 | 520px | 720px |
| 内边距 | 16/20px | 24px 统一 |
| 卡片间距 | 14px | 16px |
| DAG 画布高度 | 220px 定高 | 320px min-height |
| 点阵网格 | 20px | 16px 更细 |
| 工具栏 | 左对齐铺满 | 居中排列 |
| 滚轮缩放 | 无 | 0.4× ~ 2× |
| 右键平移 | 无 | 右键拖拽平移画布 |
| 拖拽坐标 | 屏幕坐标 | 适配缩放变换，z 轴修正 |
| 拖拽边界 | 720×298 | 1400×600 |

---

### 二、版本号

`v0.16.1`

---

<!-- ⬇️ 原 docs/versions/archive/v0.17.0.md -->

## v0.17.0 — DAG 编辑器一期完整重构 + 全屏展开

> 基于 v0.16.1。按 PRD 方案 A 彻底重构 DAG 编辑器交互：零工具切换、元素自包含操作、端口拖拽连线、全屏展开。1 个文件变更，+122/-59。

---

### 一、核心交互重构（方案 A 落标）

| 功能 | 实现 |
|------|------|
| 端口拖拽连线 | 按住输出端口拖拽 → 虚线贝塞尔跟随 → drop 输入端口创建连线 |
| 节点快捷操作 | 选中节点显示左上 ⧉ 复制 + 右上 ✕ 红色删除，删除弹轻量确认 |
| 连线悬浮删除 | hover 连线变红加粗，中点显示 ✕ 按钮，独立删除 |
| 废除底部工具栏 | 所有操作移至元素自包含，画布右下角仅保留小图标添加按钮 |
| 端口实时校验 | Start 无入、End 无出、Condition 双出独立端口、每端口一对一、防重复 |

### 二、Condition 节点修复

- 130×52px 宽体节点，双端口独立可拖拽
- 上端口「满足」（绿），下端口「不满足」（橙）
- 连线上自动显示 `✓ 满足` / `✗ 不满足` 文字标签
- `v-for` + `v-if` 同元素冲突修复（白屏根因）

### 三、画布视口

| 能力 | 实现 |
|------|------|
| 画布尺寸 | min-height 450px |
| 右键平移 | 拖拽平移视图 |
| 滚轮缩放 | 0.5× ~ 1.5× |
| 全屏展开 | 右上角 ⛶ 按钮，全屏悬浮覆盖 + 半透明遮罩 |
| 收起 | 再次点击按钮或按 ESC |
| 自动居中 | 展开/初始化自动重置视图 |
| 网格吸附 | 16px 点阵背景 + 20px 吸附 + Shift 微调 |

### 四、新增节点类型

- **Vote（投票）**：紫色 #7c3aed，多路并行提取结果择优
- **Merge（合并）**：紫色 #7c3aed，多分支数据汇聚

### 五、修改文件

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | +122/-59，DAG 编辑器完整重构 |

### 六、版本号

`v0.17.0`

---

<!-- ⬇️ 原 docs/versions/archive/v0.18.0.md -->

## v0.18.0 — DAG 编辑器二期：精致体验完善

> 基于 v0.17.0。分支视觉差异化、节点命名规范化、保存前置校验、左上角物料面板。1 个文件变更，+70/-16。

---

### 一、分支链路视觉

| 改动 | 说明 |
|------|------|
| 标签文案 | `✓ 满足` → `满足阈值`，`✗ 不满足` → `不满足阈值` |
| True 连线 | 绿色 `#10b981`（与端口同色） |
| False 连线 | 橙色 `#f59e0b`（与端口同色） |

### 二、节点命名规范化

| 旧名 | 新名 |
|------|------|
| 开始 | 数据起始 |
| 提取 | LLM提取 |
| 条件 | 条件分流 |
| 结束 | 数据落库 |
| 重试 | 失败重试 |
| 投票 | 模型投票 |
| 合并 | 分支合并 |

End 节点颜色从红色改为灰色 `#6b7280`，Retry 改为浅蓝 `#60a5fa`。

### 三、保存前置校验

`dagValidate()` 在保存时自动执行，不通过则拦截并列出明细：

| 校验项 | 规则 |
|------|------|
| 起止节点 | 必须有且仅 1 个 Start + 至少 1 个 End |
| 孤立节点 | 每个节点至少有一条连线 |
| Condition 双分支 | true/false 两端口必须均已连线 |
| 闭环检测 | DFS 染色法检测环路 |
| 端口合规 | Start 无入边、End 无出边 |

### 四、物料面板

- 左上角常驻 4 组折叠面板：起始结束 / 任务执行 / 路由分支 / 汇聚合并
- 点击面板项创建节点，拖拽到画布任意位置创建
- hover 显示 Tooltip 功能描述
- 废除右下角 old-style 按钮区

### 五、修改文件

| 文件 | 改动 |
|------|------|
| `static/extraction.html` | +70/-16 |

### 六、版本号

`v0.18.0`

---

<!-- ⬇️ 原 docs/versions/archive/v0.19.0.md -->

## v0.19.0 — FastGPT 业务平台接入 + DAG 交互 Bug 修复

> 基于 v0.18.0。5 个文件变更，+285/-33。

---

### 一、FastGPT 后端：数据模型

#### `extraction/store.py` — ModelConfig

**新增字段**（第 120-121 行）：
```python
app_id: str = ""
authorization: str = ""
```

**mode 注释更新**（第 101 行）：`"public | poweragent | anthropic | fastgpt"`

**持久化修复**（5 处序列化 + 1 处白名单）：
- `create_model` 序列化（第 372 行）：加 `"app_id": x.app_id, "authorization": x.authorization`
- `update_model` allowed 白名单（第 389 行）：加 `"app_id", "authorization"`
- `update_model` 重序列化 × 2（第 403、425 行）
- `delete_model` 重序列化（第 454 行）

> ⚠️ 此前旧代码仅在 dataclass 声明字段，未在序列化/白名单中补全，导致前端填入的值无法落盘、重启即丢。

---

### 二、FastGPT 后端：API

#### `api/routes_extraction.py`

**脱敏列表**（第 44 行）：`"authorization"` 加入 `_SENSITIVE_KEYS`

**模型列表 `list_models`**（第 171 行）：
```python
"app_id": getattr(m, "app_id", ""), "authorization": getattr(m, "authorization", ""),
```

**模型详情 `get_model`**（第 191 行）：
```python
"app_id": m.app_id, "authorization": m.authorization,
```

**创建模型 `create_model`**（第 202-223 行）：
- UUID 自动生成扩展：`_needs_uuid = mode in ("poweragent", "fastgpt")`
- 构造函数新增：`app_id=body.get("app_id", ""), authorization=body.get("authorization", "")`

**未保存测试 `test_unsaved_model`**（第 293-339 行）：
- 新增 fastgpt 必填校验：`["base_url", "app_id", "authorization"]`
- 新增 FastGPT 专用测试分支（替换原 `resp.raise_for_status()`）：
  ```python
  if resp.status_code >= 400:
      raw = resp.content
      err_body = raw.decode('utf-8', errors='replace')[:500]
      raise RuntimeError(f"HTTP {resp.status_code}: {err_body}")
  ```
- 请求体格式：
  ```json
  {"chatId": "<uuid>", "stream": false, "detail": false,
   "responseChatItemId": "<uuid>", "appId": "...", "variables": {},
   "messages": [{"role": "user", "content": "你好"}]}
  ```
- Authorization 清洗：`_auth = _raw_auth.encode('ascii', errors='ignore').decode('ascii').strip()`
- 三级日志：入参 → 发送请求 → 响应状态

**已保存测试 `test_model`**（第 359-447 行）：同上逻辑，字段从 `ModelConfig` 读取

---

### 三、FastGPT 后端：提取引擎

#### `extraction/engine.py`

**_build_model_llm**（第 933-935 行）：
```python
elif model and model.mode == "fastgpt" and model.base_url:
    return _FastGPTLLM(model, temperature, log_cb=self._emit_log)
```

**_build_user_prompt 兜底修复**（第 973-977 行）：
```python
if "{{content}}" in tpl:
    result = tpl.replace("{{content}}", content)
else:
    result = tpl + "\n\n" + content
```
> 旧代码 `tpl.replace("{{content}}", content)` —— 若模板不含占位符，文件内容静默丢弃，任何模型类型均受影响

**FastGPT 云端自动切换本地**（第 1268-1271 行）：
```python
_model = self._store.get_model(self._current_task.model_id) if self._current_task else None
if parse_mode == "cloud" and _model and _model.mode == "fastgpt":
    self._emit_log("WARN", "FastGPT 不支持云端解析，自动切换为本地解析模式")
    parse_mode = "local"
```

**_FastGPTLLM 类**（第 1561-1643 行，新增 ~80 行）：
| 方法 | 说明 |
|------|------|
| `__init__` | 存储 model / temperature / log_cb |
| `set_task_context` | 记录任务上下文 |
| `_plog` | 双写：Python logger + 任务 UI 日志 |
| `_get_client` | 懒加载 httpx.AsyncClient |
| `ainvoke(messages)` | 拼接消息 → 构造 FastGPT payload → POST → 解析响应 |
| `_FakeResponse` | 兼容 LangChain 接口（content + response_metadata） |

`ainvoke` 流程：
1. 遍历 `messages`（`SystemMessage` + `HumanMessage`），拼接 `content` 为单一字符串
2. 构造 payload：`{chatId, appId, messages: [{role: "user", content}]}`
3. POST → `base_url`，Header `Authorization` 直传
4. 解析 `choices[0].message.content` + `usage.total_tokens`

---

### 四、FastGPT 前端

#### `static/extraction.html`

**模式下拉**（第 1588 行）：新增 `<option value="fastgpt">🟢 FastGPT</option>`

**FastGPT 表单**（第 1610-1614 行，新增 5 行）：
- Base URL（placeholder: `https://cloud.fastgpt.cn/api/v2/chat/completions`）
- App ID（placeholder: `6a6ea8d22cd48dc6df51ab36`）
- Authorization（密码框 + 眼睛切换，placeholder: `Bearer fastgpt-...`）

**卡片图标**（第 501 行）：FastGPT 绿色 `#10b981`，复用 `Icons.octoFast`

**新建模型默认值**（第 2405 行）：加 `app_id:''`, `authorization:''`

**测试校验**（第 2419-2422 行）：
```javascript
if(inModal&&(modelEdit.value.mode==='poweragent'||modelEdit.value.mode==='fastgpt')){
  var required = modelEdit.value.mode==='fastgpt'
    ? ['base_url','app_id','authorization']
    : ['base_url','agent_id','access_key','secret_key'];
}
```

**测试请求体**（第 2424 行）：加 `app_id: modelEdit.value.app_id||''`, `authorization: modelEdit.value.authorization||''`

---

### 五、附带修复：DAG 交互 Bug

**删除按钮两击确认**（第 1337-1338、1974、1976 行）：
- 旧：单击弹确认框 `dagShowDeleteConfirm`
- 新：第一击高亮红色 + 红晕，第二击直接删除 `dagDeleteToggle(i)` + `dagDeleteConfirmIdx`

**按钮绝对定位修复**（第 1334-1338 行）：
- 旧：`style="top:'-12px'"` → 引号包裹导致 CSS 无效
- 新：`style="top:-8px;left:-8px"` → 数值无引号
- 删除按钮 20px → 16px，红色实心

**canvas overflow**（第 1284 行）：`overflow:hidden` → `overflow:visible`（防止裁切外侧按钮）

**旧确认框移除**（第 1393 行）：删除 `dagShowDeleteConfirm` 独立确认弹窗

**JS 清理**：`dagShowDeleteConfirm` → `dagDeleteConfirmIdx`；`dagDeleteNode`/`dagConfirmDelete` → `dagDeleteToggle`

---

### 六、四类模型调用逻辑全景

#### 6.1 模型总览

| 模型标识 | mode | 适配器 | API 协议 | 鉴权方式 | 文件上传 |
|---------|------|--------|---------|---------|---------|
| ds-v4-flash | `public` | `ChatOpenAI` (LangChain) | OpenAI Chat Completions | `api_key` → Header `Authorization: Bearer {key}` | 不支持 |
| fastgpt | `fastgpt` | `_FastGPTLLM` (自研) | FastGPT `/api/v2/chat/completions` | `authorization` → Header `Authorization` 直传 | 不支持（仅本地） |
| pa-json | `poweragent` | `_PowerAgentLLM` (自研) | PowerAgent `/openapi/engine/chat/v1/completions` | AK/SK → `/openapi/auth/v1/api-key/token` 换 token | 云端上传 |
| pa-md | `poweragent` | `_PowerAgentLLM` (自研) | 同上 | 同上 | 云端上传 |

> pa-json 和 pa-md 使用同一个 `_PowerAgentLLM` 类，区别在于**提取配置**：pa-json 有字段定义（`config.fields`），输出走 JSON 解析；pa-md 无字段定义，输出保留原始 Markdown。

---

#### 6.2 调度入口：`_build_model_llm`

代码位置：[`engine.py:925-955`](../../../src/octoever/extraction/engine.py#L925-L955)

```
model.mode == "poweragent" && base_url → _PowerAgentLLM
model.mode == "fastgpt"    && base_url → _FastGPTLLM
model.mode == "public"     && base_url → ChatOpenAI（自定义 base_url）
其他                                   → ChatOpenAI（系统默认配置）
```

---

#### 6.3 ds-v4-flash（OpenAI 模式，本地解析）

```
_extract_one(content, config, model)
  │
  ├── sys_prompt = config.system_prompt 或默认 prompt
  ├── user_prompt = _build_user_prompt(content, config)
  │     └── tpl.replace("{{content}}", content)  // 模板替换
  │
  ├── llm = ChatOpenAI(model=model_name, api_key, base_url)
  │     └── LangChain 封装，调用 OpenAI Chat Completions API
  │
  ├── messages = [SystemMessage(sys_prompt), HumanMessage(user_prompt)]
  ├── response = llm.ainvoke(messages)
  │     └── POST {base_url}/chat/completions
  │         Headers: Authorization: Bearer {api_key}
  │         Body: {model, messages: [{role:"system",content},{role:"user",content}], temperature}
  │
  └── 解析 response.content → JSON → 字段校验 → 结果
```

**HTTP 请求示例**：
```json
POST https://api.deepseek.com/v1/chat/completions
Authorization: Bearer sk-xxx
{"model": "deepseek-chat", "temperature": 0.1,
 "messages": [{"role":"system","content":"你是一位专业的数据提取助手..."},
              {"role":"user","content":"请从以下内容提取...\n\n{文件内容}"}]}
```

**文件处理**：仅本地解析。PDF/Docx 等文件由 `_read_source` 调用 `doc_store.get_content()` 解析为文本，直接拼入 `user_prompt`。

---

#### 6.4 fastgpt（FastGPT 模式，仅本地解析）

```
_extract_one(content, config, model)
  │
  ├── sys_prompt, user_prompt 同上
  │
  ├── llm = _FastGPTLLM(model, temperature, log_cb)
  │
  ├── messages = [SystemMessage(sys_prompt), HumanMessage(user_prompt)]
  ├── response = llm.ainvoke(messages)
  │     │
  │     ├── 遍历 messages，拼接 content 为单一字符串
  │     ├── payload = {chatId: uuid, stream: false, detail: false,
  │     │              responseChatItemId: uuid, appId: model.app_id,
  │     │              variables: {}, messages: [{role:"user", content: 拼接内容}]}
  │     │
  │     └── POST {base_url}
  │           Headers: Authorization: {model.authorization}
  │           Body: payload
  │
  └── 解析 response.choices[0].message.content → JSON → 字段校验 → 结果
```

**HTTP 请求示例**：
```json
POST https://cloud.fastgpt.cn/api/v2/chat/completions
Authorization: Bearer fastgpt-xxx
{"chatId": "a1b2c3d4", "stream": false, "detail": false,
 "responseChatItemId": "e5f6g7h8", "appId": "6a6ea8d22cd48dc6df51ab36",
 "variables": {},
 "messages": [{"role":"user","content":"你是一位专业的数据提取助手...\n\n{文件内容}"}]}
```

**文件处理**：仅本地解析。`_read_source` 中检测到 FastGPT 模型 + `parse_mode == "cloud"` 时，自动切换为 `parse_mode = "local"` 并打 WARN 日志。

---

#### 6.5 pa-json / pa-md（PowerAgent 模式，本地解析）

```
_extract_one(content, config, model)
  │
  ├── sys_prompt, user_prompt 同上（content 为空字符串！）
  │     └── 本地解析模式下，文件内容仍由 _build_user_prompt 拼入
  │
  ├── llm = _PowerAgentLLM(model, temperature, log_cb)
  │
  ├── messages = [SystemMessage(sys_prompt), HumanMessage(user_prompt)]
  ├── response = llm.ainvoke(messages)
  │     │
  │     ├── _get_token()
  │     │     └── POST {base_url}/openapi/auth/v1/api-key/token
  │     │         Body: {ak, sk}  → 缓存 24h，提前 30min 刷新
  │     │
  │     ├── Body = {chatId, chatItemId, appId: agent_id, messages, variables, detail: false, stream: false}
  │     │
  │     └── POST {base_url}/openapi/engine/chat/v1/completions
  │           Headers: Content-Type: application/json, token: {token}
  │           Body: body
  │
  └── 解析 response.data.choices[0].message.content → JSON/Markdown → 结果
```

**HTTP 请求示例（推断）**：
```json
POST {base_url}/openapi/auth/v1/api-key/token
{"ak": "xxx", "sk": "yyy"}
→ {"data": {"token": "zzz"}}

POST {base_url}/openapi/engine/chat/v1/completions
Content-Type: application/json
token: zzz
{"chatId": "...", "chatItemId": "...", "appId": "agent-xxx",
 "messages": [{"role":"system","content":"..."},{"role":"user","content":"{文件内容}"}],
 "variables": {}, "detail": false, "stream": false}
```

**文件处理**：本地模式同 OpenAI，文件由 doc_store 解析后拼入 prompt。

---

#### 6.6 pa-json / pa-md（PowerAgent 模式，云端解析）

```
_extract_one(content, config, model, _cloud_file=True, _file_path, _filename)
  │
  ├── llm = _PowerAgentLLM(model, temperature)
  │
  ├── 检测 _cloud_file && isinstance(llm, _PowerAgentLLM)
  │     ├── upload_file(chat_id, chatitem_id, filepath)
  │     │     └── POST {base_url}/openapi/agentflow/chat/v1/file/upload
  │     │         Headers: token: {token}
  │     │         FormData: chatId, chatItemId, agentId, source, file
  │     │
  │     └── user_prompt = _build_user_prompt("", config)  ← 内容清空！
  │           PA 平台自行解析上传的文件，prompt 无需传文件内容
  │
  ├── response = llm.ainvoke(messages, chat_id, chatitem_id)
  │     └── 同本地解析的推理请求
  │
  └── 解析 → JSON/Markdown → 结果
```

**关键差异**：
- 文件**上传到 PA 平台**（`/openapi/agentflow/chat/v1/file/upload`）
- `user_prompt` 的 `content` 参数传**空字符串**（PA 平台自行解析上传的文件）
- 推理请求仍走 `/openapi/engine/chat/v1/completions`，但 messages 不含文件内容

---

#### 6.7 本地 vs 云端解析：数据流全景

##### 6.7.1 本地解析（所有模型通用）

```
用户上传 PDF
  → doc_store 本地解析（PyMuPDF/python-docx）
  → 提取纯文本 content（如 4332 字符）
  → _read_source 产出 item = {"content": "4332字符的文本...", "_cloud_file": false}
  → _extract_one(content="4332字符的文本...", config, model)
  → _build_user_prompt(content, config)
       tpl = config.user_prompt 或 "{{content}}"
       result = tpl.replace("{{content}}", content)  ← 文件文本替换进模板
       如: "请提取以下内容:\n\n{4332字符的PDF文本}"
  → messages = [SystemMessage(sys_prompt), HumanMessage(user_prompt)]
  → llm.ainvoke(messages)  ← HTTP body 的 messages 字段包含完整文件文本
```

**三类模型的实际 HTTP 请求 body（本地解析同一份 PDF）**：

ds-v4-flash:
```json
POST /v1/chat/completions
{"model":"deepseek-chat", "messages":[
  {"role":"system","content":"你是一位专业的数据提取助手。请从以下内容中提取指定字段..."},
  {"role":"user","content":"请提取以下内容:\n\n{4332字符的PDF全文}"}
]}
```

fastgpt:
```json
POST /api/v2/chat/completions
{"chatId":"uuid","appId":"xxx",
 "messages":[
   {"role":"user","content":"你是一位专业的数据提取助手...\n\n请提取以下内容:\n\n{4332字符的PDF全文}"}
 ]}
```
> 注：FastGPT 将 SystemMessage + HumanMessage 拼接为单一 user message

pa-json / pa-md:
```json
POST /openapi/engine/chat/v1/completions
{"chatId":"uuid","chatItemId":"uuid","appId":"agent-xxx",
 "messages":[
   {"role":"system","content":"你是一位专业的数据提取助手..."},
   {"role":"user","content":"请提取以下内容:\n\n{4332字符的PDF全文}"}
 ]}
Headers: token: {ak/sk换来的token}
```

---

##### 6.7.2 云端解析（仅 PowerAgent）

```
用户上传 PDF
  → doc_store 保存文件到磁盘（不解析文本！）
  → _read_source 产出 item = {"content": "本地解析的简短回溯文本",
                               "_cloud_file": true,
                               "_file_path": "/path/to/file.pdf"}
  → _extract_one(content, config, model, _cloud_file=True, _file_path=..., _filename=...)
  → 检测 _cloud_file && isinstance(llm, _PowerAgentLLM):
      │
      ├── Step 1: upload_file(chat_id, chatitem_id, filepath)
      │     POST /openapi/agentflow/chat/v1/file/upload
      │     FormData: chatId, chatItemId, agentId, source=1, file=@xxx.pdf
      │     Headers: token: {ak/sk换来的token}
      │     → PA 平台接收文件，存入临时存储
      │
      ├── Step 2: user_prompt = _build_user_prompt("", config)
      │     content 传空字符串！文件内容不进入 prompt
      │     result = "请提取以下内容:\n\n"  ← 模板替换后 content 为空
      │
      └── Step 3: llm.ainvoke(messages, chat_id, chatitem_id)
            POST /openapi/engine/chat/v1/completions
            Body: {chatId, chatItemId, appId: agent_id,
                   messages: [
                     {"role":"system","content":"你是一位专业的数据提取助手..."},
                     {"role":"user","content":"请提取以下内容:\n\n"}  ← 内容为空！
                   ]}
            → PA 平台根据 chatId 关联已上传的文件，自行解析并执行推理
```

**云端模式关键点**：
- 文件由 PA 平台解析，本地不做完整文本提取（仅做简短回溯用的浅解析）
- `user_prompt` 的 `content` 参数传**空字符串**
- PA 推理引擎通过 `chatId` / `chatItemId` 关联已上传的文件
- 优点：PA 平台有专业文档解析引擎，处理复杂 PDF 更准确
- 缺点：仅 PA 平台可用；需额外上传耗时（大文件明显）；多一层网络依赖

---

##### 6.7.3 对比总结

| 维度 | 本地解析 | 云端解析 |
|------|---------|---------|
| 谁解析文件 | OctoEver 本地（PyMuPDF 等） | PA 平台 |
| 文件内容在哪 | HTTP body `messages[].content` 中 | 已上传到 PA，HTTP body 的 content 为空 |
| 额外网络请求 | 无 | `/file/upload` 上传文件 |
| SDK/依赖 | PyMuPDF, python-docx | 无（PA 平台自带） |
| 适用模型 | public / fastgpt / poweragent | 仅 poweragent |
| FastGPT 行为 | 正常 | 自动切换为本地 + WARN |
| 缺点 | 本地解析精度有限 | 仅 PA 平台可用，需额外上传耗时 |

---

#### 6.8 pa-json vs pa-md 输出差异

| | pa-json | pa-md |
|---|---|---|
| 提取配置 | 有 `config.fields`（字段定义） | 无字段定义或 `rule_type == "regex"` |
| 输出处理 | JSON 解析 → `_parse_json_response()` → 字段校验 → `_validate_fields()` | 原始文本 → `result["extracted"] = {"_raw_output": raw}` |
| 重试逻辑 | JSON 解析失败时自动重试（`_build_retry_prompt`） | 无 JSON 校验，一次通过 |

---

#### 6.9 三种模型本地解析 HTTP 请求逐字段对比

以下基于同一个任务（配置「空白基底v1」+ 文件「笔录0.pdf」4332字符）的实际请求。

##### ds-v4-flash（OpenAI 模式）

代码路径：`_build_model_llm` → `settings.openai_base_url` 临时替换 → `_build_llm` → `ChatOpenAI`

```
POST https://api.deepseek.com/v1/chat/completions
Authorization: Bearer sk-xxx
Content-Type: application/json

{
  "model": "deepseek-chat",
  "temperature": 0.1,
  "messages": [
    {
      "role": "system",
      "content": "你是一位专业的数据提取助手。请从以下内容中提取指定字段，以 JSON 格式返回。"
    },
    {
      "role": "user",
      "content": "{config.user_prompt 模板，{{content}} 替换为 4332 字符 PDF 全文}\n\n字段定义..."
    }
  ]
}
```

| 维度 | 说明 |
|------|------|
| 鉴权 | `Authorization: Bearer {api_key}` |
| URL | `base_url` 传 API 根路径，SDK 自动拼 `/chat/completions` |
| messages 角色 | system + user 分开 |
| 文件内容位置 | `messages[1].content`（user） |
| 构建方式 | LangChain `ChatOpenAI` → openai SDK |

---

##### fastgpt

代码路径：`_build_model_llm` → `_FastGPTLLM.ainvoke`

```python
# engine.py:1605-1610 — 所有 messages 的 content 拼成单一字符串
user_content = ""
for msg in messages:
    user_content += str(msg.content)
```

```
POST https://cloud.fastgpt.cn/api/v2/chat/completions
Authorization: Bearer fastgpt-xxx
Content-Type: application/json

{
  "chatId": "a1b2c3d4-...",
  "stream": false,
  "detail": false,
  "responseChatItemId": "e5f6g7h8-...",
  "appId": "6a6ea8d22cd48dc6df51ab36",
  "variables": {},
  "messages": [
    {
      "role": "user",
      "content": "你是一位专业的数据提取助手...{config.user_prompt + 4332 字符 PDF 全文}\n\n字段定义..."
    }
  ]
}
```

| 维度 | 说明 |
|------|------|
| 鉴权 | `Authorization: Bearer {token}` 直传 |
| URL | `base_url` 是完整 URL（含路径），直接 POST |
| messages 角色 | 仅一条 user，**system + user 拼接为一串** |
| 文件内容位置 | `messages[0].content`（拼接后的单一字符串） |
| 特有字段 | `chatId`, `appId`, `responseChatItemId`, `variables`, `detail`, `stream` |
| ⚠️ 注意 | FastGPT 是否支持 `role: "system"` 待确认——如支持应保留两条 message |

---

##### pa-json / pa-md（PowerAgent）

代码路径：`_build_model_llm` → `_PowerAgentLLM.ainvoke`

```python
# engine.py:1782-1785 — 保留 system/user 角色区分
for m in (messages or []):
    role = "system" if m.__class__.__name__ == "SystemMessage" else "user"
    pa_messages.append({"content": m.content, "role": role})
```

```
POST https://poweragent.xxx.com/openapi/engine/chat/v1/completions
Content-Type: application/json
token: eyJhbGciOi...（ak/sk 换来的临时 token）

{
  "chatId": "a1b2c3d4-...",
  "chatItemId": "e5f6g7h8-...",
  "appId": "agent-xxx",
  "messages": [
    {
      "role": "system",
      "content": "你是一位专业的数据提取助手。请从以下内容中提取指定字段，以 JSON 格式返回。"
    },
    {
      "role": "user",
      "content": "{config.user_prompt 模板 + 4332 字符 PDF 全文}\n\n字段定义..."
    }
  ],
  "variables": {},
  "detail": false,
  "stream": false
}
```

| 维度 | 说明 |
|------|------|
| 鉴权 | `token: {临时token}`（AK/SK → `POST /openapi/auth/v1/api-key/token` 换取，缓存 24h） |
| URL | `base_url` 传平台根路径，代码拼 `/openapi/engine/chat/v1/completions` |
| messages 角色 | system + user 分开 |
| 文件内容位置 | `messages[1].content`（user） |
| 特有字段 | `chatId`, `chatItemId`, `appId`, `variables`, `detail`, `stream` |
| tokens=0 说明 | PA 响应不含 `usage.total_tokens`，非代码问题 |

---

##### 三模型差异总表

| | ds-v4-flash | fastgpt | pa |
|---|---|---|---|
| **鉴权 Header** | `Authorization: Bearer {key}` | `Authorization: Bearer {token}` | `token: {临时token}` |
| **额外请求** | 无 | 无 | `POST /api-key/token` |
| **messages 角色** | system + user | 仅 user（拼接） | system + user |
| **URL 方式** | SDK 自动拼路径 | 完整 URL 直传 | 代码拼路径 |
| **特有字段** | `model`, `temperature` | `chatId`, `appId`, `responseChatItemId` | `chatId`, `chatItemId`, `appId` |
| **云端解析** | 不支持 | 不支持（自动切本地） | 支持（文件上传到 PA） |

---

### 七、版本号

`v0.19.0`

---

<!-- ⬇️ 原 docs/versions/archive/v0.19.2.md -->

## v0.19.2 — 预算超限 block 拦截 + 巡检自动恢复修复

> 基于 v0.19.1。2 个文件变更。

---

### 一、预算 block 拦截（engine.py）

新增 `_check_budget_blocked()` 函数，在 `_extract_one` LLM 调用前检查：

- `limit_action == "block"` 且 `limit_enabled` 且预算超限 → 返回 failed，不调 LLM
- 错误信息：`预算超限（95.2%/100%），模型调用已暂停`
- 周期感知：`month_cost` 由巡检按 `budget_period` 实时计算，次日/下周/下月自动归零

### 二、巡检自动恢复修复（main.py）

旧代码先 `if not m.enabled: continue` 跳过 disabled 模型，再检查 `not m.enabled` 尝试恢复 → 死代码，永不触发。

修复：恢复逻辑提到循环最前面，disabled 模型先判断 `blocked_reason == "budget_exceeded"`，是则恢复 `enabled=True`，再继续正常流程。

---

### 三、版本号

`v0.19.2`

---

<!-- ⬇️ 原 docs/versions/archive/v0.19.3.md -->

## v0.19.3 — Dify 业务平台接入

> 基于 v0.19.2。4 个文件变更，+235/-22。

---

### 一、新增字段

| 字段 | 说明 |
|------|------|
| `dify_inputs` | JSON 字符串，存储 Dify workflow 的 inputs 变量映射，如 `{"input_content": "{{content}}"}` |

### 二、后端

#### store — `dify_inputs` 持久化

- 4 处序列化 + 1 处 allowed 白名单补全

#### engine — `_DifyLLM` 适配器

- `ainvoke()` 拼接 messages → 解析 `dify_inputs` JSON → 替换 `{{content}}` → POST Dify
- `_build_model_llm` 加 `mode == "dify"` 分支
- 云端模式自动切换本地

#### API — 测试端点

- `test_unsaved_model` / `test_model` 加 Dify 专用分支
- 必填校验：`base_url` + `authorization`
- 请求格式：`{inputs, response_mode: "blocking", user}`

### 三、前端

- 模式下拉新增 `🟡 Dify`
- 表单：Base URL + Authorization（密码框）
- **Inputs 变量 K/V 编辑器**：动态增删行，`{{content}}` 占位符
- `syncDifyKV` / `initDifyKV` 保存/加载时同步 JSON
- 卡片图标黄色 `#e6b422`

### 四、调用格式

```json
POST {base_url}
Authorization: Bearer app-xxx
{
  "inputs": {"input_content": "{文件内容}"},
  "response_mode": "blocking",
  "user": "octoever"
}
```

### 五、版本号

`v0.19.3`

---

<!-- ⬇️ 原 docs/versions/archive/v0.19.4.md -->

## v0.19.4 — DAG 编辑器交互完善

> 基于 v0.19.3。1 个文件变更，+34/-16。

---

### 一、新增交互

| 功能 | 说明 |
|------|------|
| Delete/Backspace 键删除 | 选中节点后按键盘删除键触发两击删除 |
| 右键菜单 | 右键节点弹出：⧉ 复制 / ✕ 删除 / 🔗 清空连线 / ⊙ 居中 |
| 滚轮缩放优化 | 以鼠标位置为中心缩放，节点不再飞出画布 |
| 自适应居中 ⊙ | 点击后自动计算 bounding box，缩放+平移适配视口 |

### 二、视觉优化

| 功能 | 说明 |
|------|------|
| 空画布引导 | 无节点时显示 ⚡「从左侧面板拖拽节点开始编排」|
| 缩放指示器 | 画布左下角显示 `100%` 等百分比 |
| 配置状态标记 | Task/Retry/Condition 节点右下角小圆点：绿=已配，灰=未配 |
| overflow:hidden | 画布裁剪，组件不再逃逸到画布外 |

### 三、精简

| 改动 | 说明 |
|------|------|
| 删除「链路描述」字段 | 鸡肋，去掉 |
| 调度配置合并到基本信息 | 断点续传 + 节点最大重试挪入基本信息卡片底部，删独立卡片 |
| 物料拖放修复 | drop 坐标考虑 zoom/pan 偏移 |

---

### 四、版本号

`v0.19.4`

---

<!-- ⬇️ 原 docs/versions/archive/v0.19.5.md -->

## v0.19.5 — DAG 编辑器体验优化

> 基于 v0.19.4。1 个文件变更，+35/-21。

---

### 一、视觉优化

| 改动 | 说明 |
|------|------|
| Condition 菱形 | `clip-path: polygon(50% 0%, 100% 50%, 50% 100%, 0% 50%)` 真菱形 80×80px |
| 端口缩小 | 12/16px → 8/12px（默认/hover） |
| 输出端口标签 | 标签从点左侧移到右侧，点紧贴组件边 |

### 二、交互优化

| 改动 | 说明 |
|------|------|
| 点击连线 | 选中节点 A → 点 B 的输入端口 → 自动创建 A→B |
| 触边平移 | 拖节点到画布边缘 50px 内 → 自动滚动视图 |
| 贝塞尔算法 | 控制点距离 = `min(dist*0.5, 120)`，近节点不绕弯 |
| 临时连线修复 | 屏幕坐标转画布坐标，拖拽线紧贴光标 |
| 初始居中 | 模板节点 (300,250) + nextTick 复位；新增节点放可视中心 |

### 三、版本号

`v0.19.5`

---

<!-- ⬇️ 原 docs/versions/archive/v0.19.6.md -->

## v0.19.6 — DAG 节点双击原位配置卡片

> 基于 v0.19.5。1 个文件变更，+53/-13。

---

### 改动

- 双击节点 → 节点体原位展开为 220px 配置卡片（白底边框）
- 卡片在画布坐标系内，跟随 zoom/pan 移动
- Task/Retry: 提取配置 + 模型下拉
- Condition: 字段 + 运算符(<,>=,<=,>) + 阈值
- Vote: 策略（最高置信度优先/多数一致）
- Merge: 策略（Union/优先级覆盖）
- 双击空白/⊙/单击空白 → 收起卡片
- 删除画布下方独立配置面板

### 版本号

`v0.19.6`
