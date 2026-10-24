# 爬虫模块后端代码地图

> 目的：给后续开发/排查的人一张「后端代码在哪、各文件干什么、一次运行怎么走」的导航图。
> 适用范围：`src/octoever/crawl/`（31 模块，约 6700 行）。前端独立工程在 `frontend-crawl/`，不在此文档范围。
> 更新日期：2026-08-31（C6 漂移刷新）

## 0. 一眼总览

```
crawl/
├── routes.py        对外 HTTP 端点（703 行，最厚）
├── data_source_routes.py  站点台账 HTTP 端点（12 个，/data-sources*）
├── runner.py        统一运行启动器（手动端点与调度器共用入口）
├── engine.py        抓取引擎 —— 核心中的核心
├── fetcher.py       网络层（httpx / 重试 / 代理 / Cookie / 自定义头 / 重定向黑名单 hook）
├── renderer.py      JS 渲染（playwright）
├── parser.py        解析器（CSS / XPath 自动识别 + 翻页 + 字段映射）
├── orchestrator.py  多源并发批量（ResizableSemaphore）
│
├── compliance.py    提交审核自动检查（结构 / robots / 可达性 / 选择器）
├── security.py      SSRF 防护 + 全局黑名单子域同判 + 授权域名归一化
├── anticrawl.py     反爬自适应（403/429 连续阻断 → 自动暂停 + 冷却恢复）
├── quality.py       内容质量护栏（空产出/全重复/低文本/低产出率 四信号）+ 终局状态事实字段
│                   （no_data/partial → runner._resolve_status → empty/partial）
├── robots.py        robots.txt 解析 + 运行时尊重
├── metrics.py       抓取统计计数
│
├── persist.py       落库（建表/补列幂等 + 冲突策略 + 版本快照 + 闭环接线）
├── versioning.py    crawl_versions 不可变快照（恢复/删除/TTL）
├── asof.py          as-of 时间回溯（NL2SQL 影子表 __asof_{ver}）
├── export.py        任务结果导出 CSV/XLSX（BOM + 公式注入防护 + 单元格守卫/超长外置 zip）
├── runs_store.py    crawl_runs 任务表读写
├── redact.py        API 边界凭据脱敏（GET /sources 不回显 cookies/login/proxy userinfo）
│
├── scheduler.py     定时调度（daily / cron 命中触发 + 调度重试链 + 配额耗尽退避）
├── cronviz.py       cron 可视化（describe + 未来命中扫描）
├── locks.py         分布式锁（MySQL GET_LOCK / SQLite 进程内兜底）
├── settings.py      闭环联动有效值（meta 库覆盖 > env 默认）
├── quota.py         每日抓取配额
├── usage.py         资源大盘只读聚合
├── templates.py     6 类预置源模板
├── drift.py         漂移告警评估
├── source_store.py  采集源状态机 + 存取层（配置存 Tenant.config JSON）
└── data_source_store.py  站点台账存储（sds_*，Tenant.config JSON，零迁移）
```

---

## 1. 入口 & 对外 API —— routes.py

对外 **27 个** HTTP 端点都在 [routes.py](../../src/octoever/crawl/routes.py)（703 行），另有 **12 个**站点台账端点在 [data_source_routes.py](../../src/octoever/crawl/data_source_routes.py)。按功能分：

| 端点（前缀 `/api/v1/crawl`） | 作用 |
|---|---|
| `GET/POST /sources`、`GET /sources/pending`、`GET/PUT/DELETE /sources/{id}` | 采集源 CRUD + 审批队列（pending 仅 super） |
| `POST /sources`（draft）、`POST /sources/{id}/submit` | 提交审核 → 同步跑 `run_auto_check` → pending_approval / rejected |
| `POST /sources/{id}/approve`、`/reject` | 超管两级审批 |
| `POST /sources/{id}/run` | 立即抓取（走 runner） |
| `POST /sources/{id}/resume` | 反爬暂停源手动恢复（超管，冷却可提前） |
| `POST /preview` | 试抓预览（跳过审批门槛、不写原始 HTML、小样本） |
| `GET /tasks`、`GET /tasks/{id}`、`POST /tasks/{id}/stop`、`POST /tasks/{id}/pause`、`GET /tasks/{id}/export` | 任务历史（分页）/ 详情 / 终止（→`cancelled`）/ 任务暂停（→`paused`，可「继续」）/ 导出 CSV。**注意：终止与暂停都在 `/tasks/{id}/` 下，不在 `/sources/{id}/`**（源级 `/sources/{id}/stop` 不存在；`/sources/{id}/resume` 是反爬源恢复，与任务暂停无关） |
| `GET /versions`、`POST /versions/{id}/restore`、`DELETE /versions/{id}` | 版本快照 |
| `GET /config`、`PUT /config/extraction_link` | 运行配置 + 闭环联动运行时开关（仅超管） |
| `GET /cron/describe` | cron 表达式人话描述 |
| `GET /quota`、`GET /usage`、`GET /templates`、`GET /templates/{id}` | 配额用量 / 资源大盘 / 模板市场 |
| `GET/POST/PUT/DELETE /data-sources`、`/data-sources/{ds_id}`、`/data-sources/{ds_id}/urls...`、`/batch-import` | **站点台账**（data_source_routes.py，12 个端点：台账 CRUD + 种子 URL 管理 + 批量导入 + 归属源列表） |

**审批状态机**（source_store.py 定义常量）：
`draft → (submit) → auto_check → pending_approval → (approve) approved / (reject) rejected`，rejected 可重新提交。

---

## 2. 抓取核心执行链

### 2.1 runner.py —— 统一运行启动器

[runner.py](../../src/octoever/crawl/runner.py) 是「一次抓取」的统一入口，**手动端点与调度器共用**：
`task_id = crawl_runs.id` 串起血缘（任务记录 → 版本快照 → 落库表）。

```
launch_run(source, tenant, trigger, fetch_limit)
  ① runs_store.start_run()  → 写 crawl_runs 行(status=running, trigger=manual|schedule) → run_id
  ② 置 _run_state（并发守卫；运行中 → 不重复启动）
  ③ asyncio.create_task(_execute_run(...))

_execute_run:
  items = run_crawl(source, stats=stats)        # engine.py
  record_run(source, stats)                      # drift.py 漂移评估
  persist_crawl_results(...)                     # persist.py 落库+快照+可查性
  quality = _finalize_quality(stats, items, ...) # quality.py + 原始计数（list/detail/content/outcomes）
  status  = _resolve_status(quality)             # no_data→empty / partial→partial / 否则 success
  runs_store.finish_run(...)                     # 回写 status/fetched/produced/error
```

**任务终局状态由事实判定（v0.52）**：`status` 原为**初值 `success`**，只有异常路径才改写 →
「success」实际等于「进程没崩」，于是「抓了 N 页一条没提出」也显示「完成」。现由
`_resolve_status(quality)` 判定：`empty`（`produced==0` 且非增量空轮 `all_seen`，**不看 fetched**）/
`partial`（`produced>0` 且漏抓详情 >0 或 outcomes 有 4xx·5xx·error，**无人工阈值**）/ 其余 `success`。
**`empty`/`partial` 不进告警与重试谓词**（谓词只认 `status == "error"`，一行未改），`partial` 也不并入
`bad`（并进去会让「部分采集」开始告警）。四个 **`except` 分支**（CrawlCancelled / AntiCrawlBlocked /
CancelledError / Exception）也调 `_finalize_quality` 落 `quality_flags`（含 outcomes 与原始计数），
但 **`record_quality` 仍只在成功分支调用** —— 收手 run 只落库、不告警。

**收手信号（终止 / 任务暂停共用一套）**：`request_signal(run_id, kind)` 是
`_cancel_by_run_id`（`asyncio.Event`）与 `_pause_intent`（`set[int]`）的**唯一写者**，
两者在同一把 `_cancel_lock` 内一起改 —— 否则暂停落在 `_execute_run` 的 finally 清理之后，
会留下一个永不被移除的 run_id（run_id 不复用 → 单调泄漏）。引擎在页边界检查 Event 并抛
`CrawlCancelled`，`except` 分支按 `run_id in _pause_intent` 分叉：在 → `status=paused` /
`error="已暂停，可继续"`，不在 → `status=cancelled` / `"已手动终止"`。**该分支其余行不动**
（补抓 `stats["fetched"]` + `_persist_partial` 落已抓部分），暂停的「已抓部分保留」就靠它。

两种终局态性质相同：都不发失败告警、都不布防重试（谓词只认 `status == "error"`）、
都可删可导出、**都受 TTL 清理**（保留期到点行连同「继续」入口一起消失）。
「继续」= 对该源重新发起一次采集（复用 `POST /sources/{id}/run`，**不是游标续跑**）；
真·断点续跑靠源级「增量」开关（`crawl_seen` 跳过已抓 URL），后端已实现 —— 但**只有增量源**
（`incremental=True` 且 `type ∈ {list_page, sitemap}`）才有，且是 **URL 级**去重而非进度级：
列表页每轮照走，只有详情 URL 被跳过。基线入账口径 = **抓取与提取都成功**（2026-09-10 修，见
engine.py `_detail_consume` 末尾写点）：正文选择器 0 命中 → 该行被 `_emit` 丢弃（产出 0 条）→
**不入基线**，下轮重抓；此前 HTTP<400 即入账，选择器写坏会让整批 URL 被永久跳过且永不自愈。
持续任务（`continuous`）**不支持暂停** → 409（`start_continuous_round` 的 else 分支会把父行刷回 `running`）。

**暂停 / 继续各有三个 UI 入口**（2026-09-10）：①「任务历史」行 + 其详情抽屉（`TasksView.vue`）；
②「任务详情抽屉」组件（`components/TaskDetailDrawer.vue`，DashboardView 用）；③「采集源管理」卡片 ⏸
（运行中时 ▶「立即抓取」原地换成 ⏸，run_id 取自 `store.runs` 的 running 行而非 `s.run_state`（进程内
实况不带 run_id）；持续任务/账本轮显示**禁用态 + tooltip**，避免点出 409）+「采集源详情」本源任务历史表
（`SourceDetailView.vue`）。**三处行为必须一致** —— 「继续」的文案由 `stores/sources.js` 的
`resumeTip(t)` / `canSkipSeen(t)` **单源下发**（本会话踩过的坑：先只改了 TasksView，用户两次报「还有弹窗」，
根因就是漏改后两处各抄一份的本地实现）。
三处 ⏸ **都无确认框，点击即发**（用户 2026-09-10），状态全由按钮自身表达：`POST .../pause` 返回
`"pausing"` 只代表**已受理**（引擎在页边界才收手，此刻 run 行仍是 `running`），故**不做乐观翻转**，
改为把 run_id 记进 `pausing` 集合 → 按钮转 spinner + 「暂停已受理」title，待心跳把行刷成 `paused`
后由 `watch` 自动清账（行不再是 running 即移除，防长会话堆积）。「与启用开关的区别」那句说明
从原弹窗移进 `title`（不再用模态打断）。「继续」同样**不弹确认框**，如实说明（断点续跑 vs 从头重抓、
`append` 重复行警告）挂 `title`。**「终止」同样三处都去掉确认框**（2026-09-10，用户第三次追问；与暂停同款表达：受理后转
spinner「终止已受理」，心跳把行刷到 `cancelled` 后自动复位）。**只剩「重试 / 批量重试」保留二次确认**。

**采集源详情的自适应心跳**（`SourceDetailView`，2026-09-10 补）：本页原先**只在挂载/操作后拉一次**
runs，于是运行中任务的进度冻在进入那一刻（用户报「采集源详情里任务历史没有实时抓取进度」）。
现与 TasksView 同款：有 running（或受理中的暂停/终止）→ **2s**、空闲 → 15s；有 live 时连
`store.sources` 一起刷（顶部「运行状态」卡读 `src.run_state`）。数据侧后端零改动 ——
`/crawl/tasks?view=runs` 本就带 `_live_overlay` 的进程内实况，缺的只是前端刷新。表格 `fetched/produced`
两列加 `.live-num` + `:key` 随值重建以重放跳动动画。

**任务历史的自适应心跳**（`TasksView`，与 `SourcesView.tickCards` 同款）：旧实现是「onMounted 时
若已有 running 才 setInterval(3s)」，于是**空闲挂页时之后才启动的 run 永远等不到轮询** ——
本页点「继续 / 重试」、调度器到点、另一端发起，进度都冻在进入那一刻。改自续心跳：有 running → **2s**，
空闲 → 15s 兜底；`schedule()` 幂等（先 clearTimeout 再排），起 run 的动作（重试/继续/批重试）
收尾后显式调一次立刻提速。轮询走 `loadTasks({silent:true})`，失败不弹 toast。

**toast 纪律（2026-09-10 用户定：不需要 toast 提醒）**：爬虫前端**只保留失败类 toast**，
成功/警告类的「告知型」提示一律去掉 —— 列表/按钮状态本身就是结果。已静默：
`TasksView` 删除（单条 + 批量，含级联快照 / 跳过运行中 / 在用持续任务三种原本的提示）、
批量重试「无可重试行」、`SourcesView` 复制为草稿、批量启停「均无需启用/停用」、
导出「请先勾选」、`SourceFormModal` 装配「无可装配入口」。**保留**：表单校验失败（`bad`）、
部分失败（「站点已保存，N 条入口链接未生效」「已触发 N 个源，M 个失败」）、合规拒绝原因
（`已拒绝：原因` —— 需告知用户才能决定下一步）、以及所有 `'error'` 类。
判据：**用户需要据此改变行为**才弹（失败/拒绝/部分完成），**结果自明**的一律静默。

**提示形态（v0.56 重做）**：纪律不变（只留失败/部分失败），改的是**弹法** —— 旧实现是
`stores/app.js` 里 `t(msg, ty)` 一句 `setTimeout(() => toasts.value.shift(), 3000)`：**不分轻重
一律 3 秒**、无图标、无关闭、同文案不合并、位置固定屏幕顶部中央。三条硬结论：

1. **`error` 8s 自走**（`TOAST_DWELL = { error: 8000, warning: 8000, success: 3000 }`）。
   *（2026-09-14 用户决定：原为 `error: 0` 常驻等手动关；改的依据是「消失后无处回看」这一条已不成立
   —— 采集源被拒有源卡片 `.reject-note` + 检查明细弹窗，表单校验有就地红字，批量动作有 `.inline-err`。
   判据保留：**这条提示消失后用户还能不能从界面本身读到同一件事**，读不到就不该缩短。）*
   另修两个旧 bug：`closeToast(id)` 按 id 关（旧 `shift()` 删队首，队首常驻时会删错对象）；
   合并命中时 `clearTimeout` 重排计时（warning 不沿用第一次的倒计时）。
2. **上限 4 条、超量先挤非 error**（`TOAST_MAX`）—— 批量操作一次冒一堆时，宁可牺牲 warning
   也不主动丢失败。
3. **样式只能同名覆盖**：`.toast*` 定义在 `src/octoever/static/css/extraction.css:173-178`
   （**跨模块共用红线，改不得**），`crawl.css` 末尾按同名类覆盖（右下角定位、flex 卡片、
   `.toast-ic/.toast-tx/.toast-n/.toast-x/.toast-clear` + `@keyframes ctToastIn`）。
   `crawl.css` 只在采集页加载 → 作用域天然限定。级别图标取自 `components/icons.js`
   的 `alert/warn/check/info`（v0.56 补了 `warn` 三角与 `info`）。

**就地失败条（v0.56，与全局提示并列的第二层）**：`utils/actionError.js` 的 `useActionError()`
+ `components/InlineErr.vue`（`.inline-err`）——**详情面**的动作失败长在触发它的卡片里，而不是
飘到屏幕右下角。刻意只给 `set(e, fallback)` 而**不做** `await guard(fn)` 那种包办式写法：后者
吞掉异常，catch 之后本该只在成功路径上跑的代码（清 busy / 置已受理 / 刷新列表）会照跑。
已落位：`SourceDetailView` 4 槽（`headErr` 运行卡「恢复采集」· `incrErr` 增量基线 · `verErr`
版本快照恢复 · `runErr` 任务行终止/暂停/导出）、`DataSourceDetailDrawer` 3 处（入口链接保存
**复用既有 `cascadeNote` 红字槽**——该槽本就为「后端拒绝并说明原因」而设；`opsErr` 导出；
`impErr` 导入弹窗内读文件/提交）。⚠️ **`useActionError()` 返回的是 `reactive({ err, clear, set })`
而非裸 `{ err, ... }`，别改回去**：模板 `:msg="x.err"` 编译成 `_unref(x).err`，而 `_unref` 只拆
**外层**对象——普通对象时 `.err` 传出的是 **Ref 本体**，Ref 恒真 ⇒ 红框必渲染，`toDisplayString(Ref)`
又是 `''` ⇒ **只有 ⚠ 没有文字**（v0.56 曾因此 6 处全中）。代价是**不能解构**（解构得到非响应式
快照），这与 `useArmConfirm()` 的 `const { armed } = ...` 用法**相反**，勿照抄。
**不给槽位的不硬塞**：列表行内表格没有位置，且任务行已用
按钮自状态（spinner / 「暂停已受理」/「确认删除」）表达受理结果，其失败的只剩「请求被拒」，
全局提示是正解；`store.runSource` / `store.resumeSite` **自吞异常并统一弹提示**（`runSourceMuted`
才是抛出版本），故 `resumeTask`（详情页/任务页）与 `SourcesView.resume` 的 catch **不再复读一遍**
（原先 store 弹一次、调用方再弹一次 = 同一条提示投递两次）。

**确认纪律（2026-09-26 用户定：原生弹窗全清 + 删除按钮两击）**：全仓**零**原生
`confirm` / `alert` / `prompt`（含两个手写门户页 `board.html` / `user.html`）。两条规则：

1. **删除按钮 ⇒ 两击武装**，不用弹窗：首击把按钮变红 + 文字换成 **「确认删除」**（字面量，
   不带问号、不弹任何提示 = 采集口径），二击才真删。实现全仓同族同义：采集
   `src/utils/arm.js::useArmConfirm(timeout=4000)` → `{armed, isArmed, press, disarm}`
   （同组件单武装键、点别的键 = **武装转移**、4s 自动撤防、`press()` 第二击返回 `true`），
   提取 `src/lib/arm.js`、调度 `src/lib/arm.js` 各逐字一份（门户那套因按钮与数据分属不同组件，
   状态放在 store 上：`QueryStore.delArm` / `armDelete(key)` / `disarmDelete()`；组件内逐行的那份
   在 `app.mixin` 里，也叫 `delArm`）。
   🔴🔴 **门户的武装状态绝不能叫 `_delArm` 这类下划线开头的名字**（2026-09-27 踩过：用户报
   「搜索框上方工具栏里 prompt／洞察的 ✎ 点了打不开」）。机理：门户模板是运行时编译的，生成
   `with (_ctx) { … }`，而 vue 的 `has` 处理器是 `"_" !== t[0] && !<全局白名单>`（实测仓库那份
   `vue.global.prod.js` v3.5.38 的原文）⇒ **data 里真有这个键也没用**，`with` 会说不存在、全局
   也没有 ⇒ 渲染时 `ReferenceError`。**首屏不报**（`v-if` 关着，那段渲染函数没走到），弹窗一挂载
   才抛 ⇒ 界面上就是「点了没反应」。⛔ 成员访问（`Q._x` / `this._x`）不受影响，同一个 store 里
   其余 `_editingFav` 之类照旧。闸门：`tests/test_portal_templates_compile.py::test_no_bare_underscore_identifier_in_expressions`
   （扫 39 个模板串的表达式，裸 `_` 一律红、裸 `$` 只放行 Vue 公开实例属性与 `$event`）。
   样式 `.arm-on` / `.arm-txt` 同名**四份**（各家引不到对方的表，只能各写一份）：`crawl.css` ·
   `css/app.css`（门户 7 个页 `<link>`：`index/dashboard/board/user/spaces/docs/login.html`）·
   `css/agent.css`（仅 `frontend-agent/index.html` 加载）· 以及提取的
   `frontend-extraction/src/App.vue` 全局 `<style>`。⚠️ `css/extraction.css` 虽然提取页也在用，
   但它是**跨模块共用红线，不碰**。
   ⚠️ 两个坑：① 按钮上的**内联 `style` 会盖过 `.arm-on`**（吃 hover 规则同理，上 `!important`
   压回去）；② 同一屏不要出现两套武装长相（本批把门户里各写各的几套统一成了 `.arm-on`）。
   ⚠️ **已知未并入的一处**：`static/board.html` 自带一套 scoped `.armed`（该页 `<style>` 里 4 条
   规则、粉底红字，模板 2 处 `:class`，状态名 `state.delArmId`/`delCardArmId`）—— HEAD 上就有、
   **红态是生效的**（它的按钮落在 `.gallery-tile .tile-hover` / `.board-card .card-ft` 里，规则
   都对得上），本批**没动它**，所以它整页自洽但与 `.arm-on` 的实心红不同。要不要对齐（2 处
   `'armed'` → `'arm-on'` + 删那 4 条规则）等用户拍板。
   ⛔ 与本条**无关**的另一件事：`board.html` 的 `<style>` 是页面自有的，不是 `css/app.css`。
2. **非删除类确认 ⇒ 去掉确认直接执行**，不加应用内确认框；原本靠那句确认独有传达的信息
   （如「恢复会覆盖当前全部配置，请先备份」「手动规则优先」）**就地写进界面**（常驻说明 / `:title`），
   ⛔ 不要靠提示条补。

样式与 JS 里连**字面**都不再出现：全仓 `\.(confirm|alert|prompt)\(` 唯一一处是
`css/app.css:189` 的**注释**（z-index 口径里写 `.confirm(10000)`），不是弹窗。闸门两条：`frontend-extraction/src/__tests__/no-native-dialogs.test.js`
（走 `@babel/parser` **AST** 扫四个根下的 `.js/.vue` **及 `.html` 的 `<script>` 块**；⚠️ 必须走 AST ——
`frontend-crawl/src/utils/download.js:15` 那个含引号的正则字面量会让手写分词器从此失去字符串态、
**静默漏掉后面真正的 `confirm(`**）与 `tests/test_portal_templates_compile.py`（门户无构建 ⇒ 用
`@vue/compiler-dom` 真编 39 个模板串；模板结构错 `node --check` 拦不住、直接白屏）。
⚠️ 后者这类 Python 模板闸门**在 CI 里恒为 skip**（`test` job 从不 `npm ci`）⇒ 只有本机跑才有判定力。

**导出长正文（v0.57，`export.py`）**：用户报「content 特别长时下载下来文件内部数据格式错乱」。
根因**不在我们的渲染**（`snapshot_row_csv` 产出的是合法 RFC4180，Python `csv` 回读逐列正确），
而是 **Excel / WPS 单元格硬上限 32767 字**：超出的部分打开时挤到后续行 → 整表列错位；
openpyxl 则另一种坏法 —— **不报错、静默截断到 32767**。故 CSV/XLSX 换谁都不行，只能把长正文
挪出表格。两条规则：

1. **单元格守卫**（`_cell_text` + `_clamp_cell`，收口在 `_csv_cell_safe`，一切出口共用）：
   剥 C0 控制字符（保留 `\t\n\r`；`\x00/\x0b/\x1f` 会让 openpyxl 抛 `IllegalCharacterError`
   致 xlsx 导出直接失败/产物静默降级）+ 超 32767 截断并标注「原始 N 字」。
2. **超长自动外置**（`build_rows_export(rows, fmt) -> (bytes, ext)`）：命中任一超限格 → 改出
   **zip**（`data.csv|xlsx` 表格 + `content/{行号}_{列}.txt` 完整正文 + `README.txt`）；
   无超限 → 单文件，与历史行为完全一致。扩展名随返回值给调用方，**下载文件名以服务端
   `Content-Disposition` 为准**（前端 `utils/download.js` 的 `saveBlob`，别写死 `.csv`）。
   超限判定在**解密后**的明文上做（`oc1:` 密文长度不等价）。
   出口三处同源：导出端点 `routes.py` / `file` 模式产物 `persist.py` / delivery 的 artifact
   状态（配置格式没命中时按 `zip` 再找一次）。导出端点**不再「artifact 命中先取现成文件」**
   —— 产物是跑时按旧口径生成的，回吐会把脏文件原样发给用户。

⚠️ 与右上「**启用**」开关**语义正交**：那是**调度开关**（`PUT /sources/{id}` 只写 `enabled`），
关掉**不影响正在跑的这一轮** → 文案已改「**停用调度**」/「**已停用**」，「暂停」一词专指任务暂停。

### 2.2 engine.py —— 抓取引擎（核心）

[engine.py](../../src/octoever/crawl/engine.py)（586 行）核心函数 `run_crawl(source, ...)`，一次运行内完成：

- **种子展开**：遍历 seeds → 列表页 → 详情页（`list_page`/`sitemap`/`api` 类型）
- **运行时合规红线**（`_may_fetch`）：
  1. 授权域名硬校验（`_allowed` → `host_in_allowed`，子域同判）
  2. 全局域名黑名单（`is_blacklisted_host`，任何源不可越界）
  3. robots.txt 尊重（`RobotsChecker`）
- **反爬**：限速 `rate_per_min`、代理池、静态 Cookie、表单登录、可选 JS 渲染
- **配额预算**：`fetch_budget` 快照，跑满优雅截断 + `quota_hit`
- **失败隔离**：单 URL 失败不中断；`stats["failed_urls"]` 收集 → 任务详情展示。
  `_record_fail(url, reason, extract=False)` **两类分槽、各 ≤10 条（总 ≤20）**：抓取层
  （连接错误 / HTTP 错误 / 黑名单跳过）与提取层（正文或标题选择器 0 命中，`extract=True`）。
  分槽是为了防「正文未提取到」这种同因高频一次占满 20 格、把 HTTP 失败样本整批挤掉 ——
  两者排查方向完全不同（改选择器 vs 查站点可用性），样本缺哪一类都误导。
  ⚠️ 正文 miss 只在**详情页规则路径**记（`count_this` 为真、即正文开关开着）；
  `whole_site` 的薄页是**设计内跳过**（`min_content_len` 甄别），不记，否则导航页会淹掉样本。
- **漂移评估**：产出率与历史对比，异常连续触发告警

### 2.3 网络 / 渲染 / 解析

| 文件 | 要点 |
|---|---|
| [fetcher.py](../../src/octoever/crawl/fetcher.py) | httpx AsyncClient；跟随重定向；重试策略；`fetch.headers` 自定义请求头；代理池轮换；**`legacy_tls` 老式 TLS 重协商兼容**（`_legacy_tls_context()` / `legacy_tls_hint()`，见 §3 与 §2.6） |
| [renderer.py](../../src/octoever/crawl/renderer.py) | playwright 无头渲染（`render` 配置项） |
| [parser.py](../../src/octoever/crawl/parser.py) | 解析器 `_select` 自动识别 CSS / XPath；翻页规则；字段映射抽取；产出 `{ref, url, title, content, ...}` |

### 2.4 orchestrator.py —— 多源并发批量

[orchestrator.py](../../src/octoever/crawl/orchestrator.py) 的 `run_crawl_batch`：多源并发抓取，复用 `ResizableSemaphore` 控并发；单源失败隔离（不影响其他源）；跨源 ref 去重。

### 2.5 解析覆盖优先级与「谁在生效」可见化（v0.49.1 语义 / v0.53 可见化 / v0.54 接管显式化）

**优先级 = 「入口 > 站点 > 源级」，按键无条件覆盖**（v0.49.1 起；取代 v0.49 的空值填充）。
**台账接管自 v0.54 起是「显式标记专属」** —— 见下表第三种形态（这是 2026-09-11 第二次真故障的产物）。

| 源形态 | 运行时解析来源 |
|---|---|
| **归属源**（`data_source_id` 非空） | [access.py](../../src/octoever/crawl/access.py) `effective_source` 把站点 `parse_default` **merge 进 `out["parse"]`**（全种子兜底），带 `parse_override` 的种子另发一条 **URL 规则** 进 `parse_rules`（`fields` 是唯一例外：站点 fields 只在源级为空时补入） |
| **无归属 + `parse_from_ledger=true`**（装配源） | `access._apply_ledger_rules` 每轮从台账实时重算 `parse_rules`（各站 `parse_default` → **域名规则**，各站被选种子 override → **URL 规则**）→ [engine.py](../../src/octoever/crawl/engine.py) `_resolve_parse_for(url, base_parse, rules)` 逐 URL merge |
| **无归属 + `parse_from_ledger` 缺省/false**（手配源） | **台账完全不参与**：`effective_source` 把 `parse_rules` 置 `[]`（**含清空存量域名命中快照**），源级 parse 说了算 |

⚠️ **`parse_from_ledger` 为什么必须显式**：v0.49.1～v0.53 的触发判据是「种子域名命中台账任一站点」，
`_apply_ledger_rules` **完全不看 `data_source_id`** —— 于是「我没关联站点」≠「不受站点台账影响」：
任何无归属 `list_page` 源只要种子域名撞上**任意**（哪怕是给别的源建的）同域站点就被接管，用户全程无显式动作。
`parse_rules` **不能**当这个判据：前端 `SourceFormModal.buildPayload` 每次保存都把它同步成当下派生值，
它是保存产物、不是用户声明。且装配源的**源级 `parse` 里存的就是台账快照**，所以「改合并方向让源级优先」
会连带打掉「站点改了即时生效」——只能靠独立标记区分「装配源」与「手配源」。

⚠️ **必须清 `parse_rules` 而非只跳过重算**：`engine._rules_of` 与 `compliance._selector_check`
（决定「跨站规则源 → 跳过 per-site 选择器采样」；v0.58 起含 URL 规则时改为逐种子探测，见 §2.6）都直读该键，存量库里可能残留旧快照 ——
留着会出现「合规按快照跳过探测、运行时却已不合并」的口径打架。在 `effective_source`
**唯一 merge 点**统一决定，六条路径（runner / scheduler 暂停闸 / compliance 提交+重审批 / preview / 抽取联动）自动一致。

`parse_from_ledger` 是 [source_store.py](../../src/octoever/crawl/source_store.py) 顶层布尔（同 `content_crypt` 族）：
**不进** `versioning._CONFIG_KEYS`（16 键快照白名单）、**不进** `routes._SENSITIVE_FIELDS`（非敏感、不触发重审批）。
**唯一置位入口 = 装配屏**（`SourceFormModal.runAssemble`）；存量装配源由
[scripts/backfill_parse_from_ledger.py](../../scripts/backfill_parse_from_ledger.py) 按**固定 id 列表**打标（默认 dry-run）。

`_resolve_parse_for` 的调用点只有 2 处：列表页种子解析（`stage="list"`）与 `_detail_consume` 内的详情解析
（`stage="detail"`，绝大多数故障在这里）。v0.53 把它的「选规则」步骤抽成 `_match_rule_for(url, rules)`，
纯重构（逐字节等价），唯一好处是调用方能拿到**命中了哪条规则**。

### 2.6 入口链接级解析**真分流**（v0.58：URL 规则）

**问题**（2026-09-11 湖北 `gat.hubei.gov.cn` 事故）：一条源 3 条种子，其中 `.../zc/gfxwj/zcwj.json`
在站点台账挂了「入口链接独立解析」（`data_path=data` / `url_field=URL`）。v0.57 前 `effective_source`
把这条 override **摊平进整个源**的 `parse` —— JSON 的 `data_path` 被套到另外两条 HTML 种子上 →
自动合规检查报「列表接口未返回可用条目」（拿 HTML 当 JSON 解析）→ 源批不下来。**用户配置没错，
是存储（URL 精确）与解析（整源摊平）粒度错配**；UI 文案（`ParseOverrideField.vue`）早已承诺 per-link。

**做法**：per-URL 解析统一收敛到 `parse_rules`，新增 **URL 规则** `{urls, parse[, origin]}` 与既有
**域名规则** `{domains, parse}` 并存（[source_store._normalize_parse_rules](../../src/octoever/crawl/source_store.py)）：

- **归属源**（`effective_source`）与**装配源**（`_apply_ledger_rules`）都**不再摊平 override**，
  改为每个命中 override 的种子发一条 URL 规则；站点 `parse_default` 仍摊平进域名规则/base。
- **引擎**（[engine.py](../../src/octoever/crawl/engine.py)）：`_match_url_rule`（trim 精确相等，无需 host）
  优先于 `_match_domain_rule`；`_resolve_parse_for` = `base ∪ 域名规则 ∪ URL 规则`（URL 规则恒最优先）。
  带 URL 规则的归属源走**既有的** `list_page and rules` 逐种子分支 → per-seed 列表解析几乎零新增代码。
- ⚠️ **`_rules_of` 必须同时收 `urls` 规则**：它原先只认 `domains`，会把 URL 规则静默滤掉 → 分支根本不进
  → per-link 分流整条失效（这是本轮唯一一处必须同步改的「闸」）。
- ⚠️ **详情页归属**：`detail_urls` 是裸 `list[str]`，详情阶段原按**详情 URL 自己的 host** 重新解析 ——
  湖北三条种子**同域名**，host 分辨不了。新增旁挂 `run_crawl` 局部 `detail_parse: {URL → 发现它的种子的 eff}`，
  **仅同 host 才登记**（跨站链接不继承，保住 v0.49 装配源逐站语义）；`_detail_consume` 取
  `detail_parse.get(u) or _resolve_parse_for(u, parse_cfg, rules)`（无 URL 规则时 `eff is parse_cfg` → 零变化）。
- **行为键随 override**（v0.58 用户决策）：**URL 规则保留** `_RUNTIME_ONLY_PARSE_KEYS`（`max_pages` /
  `include_title` / `include_content`），域名规则照旧剥除（多站路径无跨站冲突问题）。规则分支按
  `seed_limit = min(整轮预算, resolve_list_pages(eff))` 逐种子限页；`_detail_consume` / `_ws_consume`
  从 `eff` 读 `include_*`（`_emit` 新增可选 `content_on`，决定空正文行是产出还是丢弃）。
- **`whole_site`**：不走规则分支，故进 BFS 前先 `ws_eff = _resolve_parse_for(seed, parse_cfg, rules)`；
  多种子 eff 不同则 WARN 并统一按源级（整站递归无法逐页归属，建议拆分源）。
- **合规**（[compliance._selector_check](../../src/octoever/crawl/compliance.py)）：**含 URL 规则时必须逐种子探测**
  （用该 URL 的生效解析），否则「修复后反而失明」；**纯域名规则老装配源维持跳过**（不追溯性判失败）。
- **出处可见化**：`_rule_source_label` → `link:<url>` / `site:<域>·<域>`；`_note_parse_used` 的 `ledger`
  优先取 `rule["origin"]`（`{site, kind:"override"|"site"}`）。前端 `parseUsedLabel` 认 `link:` 前缀、
  `runtimeRuleRows` 收 `runtime.url_rules` 成一组（`kind:"url"`）。

**v0.53 解析覆盖可见化**（2026-09-11 真故障的产物：源 `cs_b2d58e08b52f` 17 页有 2 页 `content=0`，
源级 union 选择器被站点台账的同键覆盖而无人察觉）：

- **后端**：`engine._note_parse_used(stats, url, stage, base, eff, rule, prov=None)` 记
  `stats["parse_used"]`（≤20 条），字段 `{url, stage, source, content_selector, title_selector,
  selector, overridden}`；`source` = `"site:<域名>"` 或 `"source"`；`overridden` **只标取值真的不同**的键
  （同值覆盖不吓人）。**仅 `preview=True` 时记录** —— 正式 run 的 `stats` 会被 `runner._finalize_quality`
  拿去落 `quality_flags`，诊断字段不能污染落库口径。`routes.preview_crawl` 三个分支（成功/超时/异常）
  payload 都追加 `"parse_used": stats.get("parse_used") or []`（additive）。
  **`prov`（v0.54）= 归属源专用出处痕迹**：归属源的台账值是在 `effective_source` 里被**静默并进
  `out["parse"]`** 的（引擎看到的 `rules` 恒空），不带它面板就会把站点来的值标成「源级配置」。
  `effective_source` 归属分支逐键记 `out["_parse_from"] = {"site": <站名>, "keys": {键: "site"|"override"}}`
  （运行期私有键、下划线前缀，按既有约定**从不落库**），`run_crawl` 取出后透传给两个调用点；
  行 payload 仅在 `keys` 非空时追加 `"ledger"`。
  缓存注意：`preview_cache_key` 抽的是 `req` 的固定字段子集，**不含台账 `parse_default`** —— 缓存命中时
  `parse_used` 与同批 `items`/`html` 同源同版本（不自相矛盾）；5min TTL 内站点改了规则要看新值，
  面板「重新抓取」（`no_cache=true`）绕过即可。**不扩缓存 key**（会打掉既有快照命中率）。
- **前端**：四处显示「运行时实际用的是什么、来自哪一层」——
  ① 采集源表单 ③解析 卡（`.ce-ovr` 逐键徽标 + `.ce-ovr-note` 卡级汇总，`overrideKeys` 覆盖归属/装配两形态；
  装配形态的出处文案写明「（非本源归属，仅域名相同）」）；
  ② 试抓面板「服务端实际生效的解析」块（`.pd-used`，直接渲染后端 `parse_used`，**非前端镜像**；
  出处标签走纯函数 `parseProfile.parseUsedLabel(row, key?)` —— **归属源优先读 `row.ledger`**，
  装配源写「站点规则 <域名>（按域名生效）」，否则「源级配置」；同行的键出处不一致时才展开 `.pd-used-keys`）；
  ③ 站点档案 卡③（`.lp-ovr-note` 反向影响面提示 + `LedgerParseEditor` 的 `overridesSource` prop）；
  ④ **采集源详情页「解析」卡**（v0.55，`SourceDetailView.vue`：`.rt-*`）——该卡原直读源级 `parse`
  **快照**，归属源显示的是「不是真正跑的」选择器。现渲染 `GET /sources/{id}` 的 `runtime_parse`
  （`access.runtime_parse_display` = `effective_source` 产物再摊平，**不另立第三份合并**），
  行构造走纯函数 `parseProfile.runtimeParseRows(runtime, sourceParse)` / `runtimeRuleRows(runtime)`
  （同 `parseUsedLabel` 出出处标签）。⚠️ 两条与既有口径**故意不同**的取舍：① 只出「实际声明」的键
  （`max_pages` 与 `list_pages_default` 同值、`include_*` 为真、空 `fields` 都不冒行）——用户要的是
  「声明了什么」，不是 11 个键的当前值；装配规则块反过来用 `hasOwnProperty`（键在即声明）因为
  `_normalize_site_parse` 只留声明过的键。② `mode` 判据是「`data_source_id` 非空 + 站点查得到」，
  **不是** `_parse_from` 是否缺席 —— 归属源 + 站点没配解析时痕迹同样缺席，那是「按源级生效」的
  合法常态，误判成手配源会让卡片说不出「随站点档案」这句话。
  共享纯函数 `parseProfile.parseOverrideDiff(base, higher)`（口径 = 非空 trim 串 / `=== true`）是四处的唯一比对实现。
- **反向说明**（v0.54，`.ce-ledger-note`）：无归属源有同域台账站点但**未**启用台账接管时，
  ③解析 卡内中性说明「本表选择器**不会被它覆盖**」—— 这正是用户要的「明确写出非归属」，
  且是**说明不受影响**而非「被接管」（故用中性色，非 `--c-warning`）。
- `SourceFormModal.ruleSummary` 从「只打键名」（`正文 · 标题`）改为「键名 = 值（截断 44 字符）+ `_clip`」，
  并对被本条规则盖过的键加 `.rp-ovr` 警示 —— 装配源跨站时同一键各站取值不同，只打键名等于没有信息。

⚠️ **试抓面板的命中徽标是本地核对，不是服务端生效**：`INJECT_HL_SCRIPT` 在沙箱 iframe 里用**草稿**选择器数
回传 HTML 的 DOM 命中（`postMessage({type:'HLC'})` → `hits[key]`），与 `effective_source` 之后的真实提取无关。
绿 ✓ 只说明「你的选择器能匹配这份 HTML」，不代表服务端按它抽了。这是「我明明测试是可以的啊」的真正来源。

### 2.6 连接层失败的人话诊断（`legacy_tls` 起）

用户报的 `ConnectError: [SSL: UNSAFE_LEGACY_RENEGOTIATION_DISABLED]` 是一行不可读的 OpenSSL 串，
且**没说该开哪个开关**。故把「特征串识别 + 人话文案」做成**单一事实源**
[fetcher.py](../../src/octoever/crawl/fetcher.py) 的 `LEGACY_TLS_ERR` + `legacy_tls_hint(text)`（纯函数、无 IO），
三个出口共用同一份文案，改文案只改一处：

| 出口 | 位置 | 表现 |
|---|---|---|
| 「自动识别」（`/detect`） | [routes.py](../../src/octoever/crawl/routes.py) 兜底 except 分支（照 `BlacklistBlocked` 先例） | 返回 `{ok:false, message:<人话>, legacy_tls:true}` —— **用户最可能撞在这**，此刻还没有任何源配置可开 |
| 试抓预览 0 命中归因 | [preview_diagnosis.py](../../src/octoever/crawl/preview_diagnosis.py) `diagnose_zero_hits()` 内 `fetched==0` 分支，**先于** `_FAIL_MARKERS` 泛化文案 | `kind="tls_legacy"`（前端只读 `message` / `suggests_render`，新增 kind 安全；`suggests_render=false`，渲染不是该场景的解法） |
| 正式 run 的 `failed_urls[].reason` | [engine.py](../../src/octoever/crawl/engine.py) `_conn_fail_reason(e)` 收口全部连接层失败点 | 命中特征串 → 人话；否则原串。**顺带修掉 `[:120]` 把 SSL 细节截断**的问题；原始异常照常进 WARN 日志 |

对应开关 `legacy_tls` 的生效层级 = **站点档案权威 + 源级兜底**，与 `rate_per_min/timeout/retry/proxy/proxies/render`
同族（进 `_TRANSPORT_KEYS` → 归属源写库被 `_strip_transport` 剥离、运行期由 `effective_source` 从站点档合并回来）。

---

## 3. 合规 / 安全 / 反爬

| 文件 | 要点 |
|---|---|
| [compliance.py](../../src/octoever/crawl/compliance.py) | `run_auto_check(source)` 同步四项：① 结构（种子⊆授权域名、URL 合法）② robots.txt ③ 种子可达性 ④ 选择器命中（list_page 才有）。任一失败 → rejected + 原因 + `last_check` 明细。**注意：这是源配置自洽性校验，与角色无关，超管同样被拦**。`proxy`/`cookies`/`headers`/`legacy_tls` 从 `source.fetch` 透传进探测通道——**与运行时同通道**，否则「检查拒掉但运行能通」自相矛盾 |
| [security.py](../../src/octoever/crawl/security.py) | SSRF 防护 `find_internal_targets`（内网/环回/保留段/内网后缀，由 `CRAWL_ALLOW_INTERNAL_TARGETS` 开关控制）；全局黑名单 `is_blacklisted_host`（**子域同判**：`example.com` 封 `sub.example.com`）；`bare_domain` + `host_in_allowed`（授权域名归一化 + 子域匹配，2026-08-30 修复） |
| [robots.py](../../src/octoever/crawl/robots.py) | `parse_robots` / `robots_allows`（最长前缀 + Allow 覆盖同级 Disallow）/ `RobotsChecker`（按 origin 缓存，供运行时逐 URL 判定）；`domain_of` / `origin_of` 工具 |
| [anticrawl.py](../../src/octoever/crawl/anticrawl.py) | 反爬自适应：403/429 连续阻断 → 源自动暂停 + 冷却到期自动恢复；`assert_source_active` 公共闸（手动 409/调度跳过/引擎/orchestrator 全走同一判定）；超管 `POST /resume` 手动恢复 |
| [quality.py](../../src/octoever/crawl/quality.py) | 内容质量护栏：`evaluate_quality` 空产出（empty）/ 全重复（dedup_high）/ 低文本（low_text）/ 低产出率（ratio_low）四信号 → 闩锁 + 告警。另出**两个仅供任务行状态判定的事实字段**（`no_data` / `partial` + `miss_detail` / `http_bad`）→ `runner._resolve_status` 判 `empty`/`partial`/`success`；这四个键**与 `bad` 解耦**，不驱动告警 |
| [metrics.py](../../src/octoever/crawl/metrics.py) | 抓取计数：fetched / list / detail / skip / error 等 |

**`legacy_tls` 的安全口径（别误读成 `verify=False`）**：`fetcher._legacy_tls_context()` 走
`ssl.create_default_context()` 后**只置回 `OP_LEGACY_SERVER_CONNECT`（`0x4`）** —— 证书链与 hostname
校验**全程不变**（回归断言 `verify_mode == CERT_REQUIRED` + `check_hostname is True`）。
放宽的仅是「服务端不支持 RFC 5746 时，还允不允许完成**首次**握手」；残留风险 = 重协商阶段的 MITM 前缀注入，
对公开只读页面可接受。**不用**更激进的 `ALLOW_UNSAFE_LEGACY_RENEGOTIATION(0x40000)`；
**默认关**（存量配置解析出 `False` → 行为零变化）；**关时不传 `verify`**（= httpx 默认上下文，逐字节同历史）。
Playwright 渲染路径不受此开关影响（Chromium 自带 RFC 5746 回退，TLS 由 BoringSSL 自理）。

⚠️ **Python 3.11 没有 `ssl.OP_LEGACY_SERVER_CONNECT`**（3.12 才加命名常量）→ 必须
`getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4)` 兜底，直接写常量名在 3.11 上 AttributeError。

---

## 4. 数据落库 & 版本

| 文件 | 要点 |
|---|---|
| [persist.py](../../src/octoever/crawl/persist.py) | `persist_crawl_results`：解析 output 配置（`target_table` 默认=源 ID、`datasource_id` 空=空间默认库、`conflict_strategy` ∈ skip/overwrite/append）；建表/补列幂等（复用 versioning `build_typed_table` + 幂等 ALTER ADD）；写快照；**闭环联动**：`effective_extraction_link()` 为真时 `_ensure_crawl_landing_queryable`（自动注册数据源 + schema 索引 → NL2SQL 立即可查） |
| [versioning.py](../../src/octoever/crawl/versioning.py) | `crawl_versions` 不可变快照：`record_snapshot`（每次落库）；详情 / 超管恢复（upsert 回落库表）/ 删除；TTL 每日清理 |
| [asof.py](../../src/octoever/crawl/asof.py) | **as-of 时间回溯**：NL2SQL 问数页选版本快照 → pipeline Step 7b 局部 `exec_sql` 改写指影子表 `__asof_{ver}`；不碰 `gen_result.sql` / 缓存 / 历史；影子表零残留 |
| [export.py](../../src/octoever/crawl/export.py) | 任务结果导出：`run_rows_csv` / `snapshot_row_csv` / `snapshot_row_xlsx` / `render_rows`（BOM + 公式注入防护 + max_rows）；**单元格守卫** `_cell_text`（剥控制字符）+ `_clamp_cell`（超 32767 截断带标记）；**`build_rows_export` 超长自动外置 zip** |
| [runs_store.py](../../src/octoever/crawl/runs_store.py) | `crawl_runs` 任务表：`start_run` / `finish_run` / `list_runs(tenant, source_id, limit)` / `get_run`；配额 `_sum_fetched_today`；调度重试链 `reschedule_retry` / `claim_due_retry` / `_due_retries`（retry_count + next_retry_at + initial_retry_count，跨源链式累计） |
| [data_source_store.py](../../src/octoever/crawl/data_source_store.py) | 站点台账（`sds_*`）存储：`Tenant.config["data_sources"]` JSON，零迁移；`_resolve_data_source_link` 采集源归属（1:N）；守卫语义 ValueError → 路由 400 |

**数据模型**：`crawl_runs`、`crawl_versions` 定义在 [models/crawl.py](../../src/octoever/models/crawl.py)，7 个 crawl 迁移在 [alembic/versions/](../../alembic/versions/)（`f1d2e3f4a5b6` 任务表 / `e2f3a4b5c6d7` 快照表 / `a2b3c4d5e6f7` failed_urls / `a3b4c5d6e7f8` 快照 config / `a5b6c7d8e9f0` retry 链 / `b6c7d8e9f1a2` quality_flags / `a4b5c6d7e8f9` platform_settings）；采集源配置与站点台账存租户 `Tenant.config` JSON（不建表）。

---

## 5. 调度 & 配置 & 运维

| 文件 | 要点 |
|---|---|
| [scheduler.py](../../src/octoever/crawl/scheduler.py) | `CrawlScheduler`：60s tick；扫 approved+enabled 源；`daily`（hour 整点）或 `cron`（复用 `utils/cron.py::cron_match`）命中 → `launch_run(trigger="schedule")`；`_last_triggered` 内存防同分钟双跑；懒启动（首次 API 命中 start）；**调度重试链**（失败 `reschedule_retry` 退避 + `claim_due_retry` 原子领取，配额耗尽退避到次日零点防死循环）；反爬暂停源跳过；跨进程用 `distributed_lock` 单 tick |
| [cronviz.py](../../src/octoever/crawl/cronviz.py) | cron 可视化：`describe`（人话）+ `next`（未来 366 天命中扫描） |
| [settings.py](../../src/octoever/crawl/settings.py) | 闭环联动**有效值**：`effective_extraction_link()` = meta 库 `platform_settings` 覆盖 > env `CRAWL_EXTRACTION_LINK`；`set_extraction_link` 写持久化 |
| [quota.py](../../src/octoever/crawl/quota.py) | 每日抓取配额：`CRAWL_QUOTA_DAILY_PAGES`（0=不限）；`runs_store._sum_fetched_today` 本地自然日累计；引擎预算快照启动拒接 → 429 |
| [usage.py](../../src/octoever/crawl/usage.py) | 资源大盘只读聚合：近 14 天（`func.date`）、按源排行、快照数、磁盘占用。日桶按**六态**分列（success/partial/empty/error/cancelled/paused），不变式 `六态之和 == runs`（running 不在内）；折进 success 会把「没抓全/没抓到」谎报成正常 |
| [templates.py](../../src/octoever/crawl/templates.py) | 6 类预置源模板：`source` 与表单同构，直接回填 |
| [drift.py](../../src/octoever/crawl/drift.py) | 漂移告警：产出率 vs 阈值连续 N 次触发，通知渠道 |

---

## 6. 一次「立即抓取」的执行链路

```
POST /api/v1/crawl/sources/{id}/run
  → routes.py
      → runner.launch_run()
          → runs_store.start_run()          # 写 crawl_runs 行（status=running）
          → engine.run_crawl()              # 抓取+解析
              → fetcher.py                  # 网络（httpx / 代理 / Cookie / 头）
              → renderer.py                 # 需要时 JS 渲染
              → parser.py                   # CSS / XPath 解析 + 字段映射
              → security/robots 每 URL 判定   # 授权域名 / 黑名单 / robots
          → drift.record_run()              # 漂移评估
          → persist.persist_crawl_results() # 落库 + 版本快照
              → versioning.record_snapshot()
              → [闭环开] _ensure_crawl_landing_queryable()  # 注册数据源 + schema 索引
          → runs_store.finish_run()         # 回写 status / fetched / produced / error
```

## 7. 关键配置项（env）

| 环境变量 | 默认 | 用途 |
|---|---|---|
| `CRAWL_ALLOW_INTERNAL_TARGETS` | `False` | SSRF 防护开关（True=自托管内网采集放行） |
| `CRAWL_SNAPSHOT_TTL_DAYS` | `30` | 版本快照保留天数（0/负=永久） |
| `CRAWL_DOMAIN_BLACKLIST` | `""` | 全局域名黑名单（逗号分隔，子域同判） |
| `CRAWL_QUOTA_DAILY_PAGES` | `0` | 每日抓取配额（0=不限） |
| `CRAWL_EXTRACTION_LINK` | `False` | 闭环联动 env 默认值（meta 库运行时开关可覆盖） |

## 8. 排查常用入口

- **看一次抓取失败原因**：`GET /crawl/tasks/{id}` → `error` / `failed_urls` / `fetched` / `produced`
- **看提交为何被拒**：`GET /crawl/sources/{id}` → `reject_reason` + `last_check.items[]` 明细
- **看闭环联动当前状态**：`GET /crawl/config` → `extraction_link`（有效值）；超管在驾驶舱滑动开关切换
- **看定时任务是否触发**：`GET /crawl/tasks?trigger=schedule`；`cronviz` 描述下一个命中时间
- **看某页「为什么抽不出正文」（源级选择器改了不生效）**：`POST /crawl/preview` → 响应 `parse_used[]`
  直接给出该 URL 实际生效的选择器与出处（`source=site:<域名>` / `ledger` 痕迹 vs `source`）+ `overridden` 被盖键；
  优先看它，**别信面板里的绿色命中徽标**（那是浏览器本地按草稿数 DOM，见 §2.5）
- **无归属源「我明明没关联站点，为什么被站点规则接管」**：v0.54 前按种子域名隐式接管（不看 `data_source_id`）；
  现在只认 `parse_from_ledger=true`（装配屏/回填脚本置位）。查某源有无标记：
  `GET /crawl/sources/{id}` → `parse_from_ledger`；存量装配源漏打标会**解析不出条目**，跑
  `scripts/backfill_parse_from_ledger.py`（默认 dry-run）。
