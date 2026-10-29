# 看板与报告：两条出口的定位、闸门与接法（设计稿）

> 2026-10-28 建立。事实部分全部来自当日实测代码（锚点带行号），产品判断标 🔴。
> 相关：[`report-definition-design.md`](report-definition-design.md)（B1a~B1d + 叙述合并）。
> 待办落 [`pending-worklist.md`](pending-worklist.md) 的 **BR-1 ~ BR-5**。

---

## 0. 结论先行

1. **两条都留，但定贵贱**：看板侧 = **草稿件**；智能调度侧 = **正式件**。
2. **三件必做**（按后果方向排序，不是按容易度）：
   - **BR-1** 看板日报取数补身份（0.5–1 人日）—— ✅ **已落（2026-10-28）**。唯一一条**安全**问题，
     与产品取舍无关；实施时顺带发现日报**从来没带过卡片数据**（见 §3.1）；
   - **BR-2** 看板报告不许裸算（0.5 人日）—— 让草稿件不再骗人；
   - **BR-3** 看板 → 正式报告（2–3 人日）—— 让正式出口存在。
3. **两件明确不做**：不合并两套报告引擎；不给用户开放"造骨架"（见 §3.4）。
4. **BR-7 报告屏前端重构**（3–5 人日）：现在是一张长表单，最关键的输入还是**手打指标名**
   （§3.7）。它是这一批里唯一"用户每天会看见"的东西 ⇒ 优先级不低于 BR-3。

---

## 1. 现状（2026-10-28 实测）

### 1.1 看板侧

| 能力 | 实现 | 锚点 |
|---|---|---|
| 卡片 = 问题 + SQL + 图型 + XY | `BoardCard` | `utils/board_store.py:24-38` |
| 策展：owner / 可见范围 / 草稿态 / 描述 / 排序 | `Board` | `utils/board_store.py:41-58` |
| 看 / 改权限 | `board_can_see` / `board_can_edit` | `utils/board_store.py:83-125` |
| 取数（**带身份**） | `/execute-curated`：RLS 注入 + 列裁 + 出口裁剪 | `api/routes_query.py:1685`、RLS `:1735`、列裁 `:1750` |
| 取数（**无身份**） | 定时邮件：`get_executor(tenant).execute(card.sql)` | `utils/email_scheduler.py:213-217` |
| 四层缓存 | 会话 → localStorage(TTL) → 后端 `board_card_result`(TTL) → 兜底 curated | `static/board.html:1353-1372` |
| 「选卡 → 报告」 | 每卡前 **30 行**拼 prompt → 用户 localStorage 模板 → `/api/v1/analyze` → 弹窗编辑 → HTML/Word/PDF | `static/board.html:1589-1620`、`:1796-1812` |
| 定时邮件 | 前 **8** 张卡、只有表格、没有图 | `utils/email_scheduler.py:205-230` |

### 1.2 报告侧（智能调度）

| 能力 | 锚点 |
|---|---|
| 模板 = 代码声明（`REPORTS` 字典） | `report/spec.py:156` |
| 槽位绑定（指标槽位 / 结果槽位）+ 骨架 + 逐槽位图 | `report/builder.py`、`report/spec.py` |
| 叙述（一次调用、失败不拖垮、三档时间预算） | `report/narrative.py` |
| 证据链 `report_runs`（谁/何时/版本/状态/章节） | `report/store.py`、`models/report.py` |
| 导出 docx/pdf/pptx + 附件归档 | `report/runner.py`、`utils/doc_export.py` |
| 定期计划（cron 7 天校验 + `last_fired_key` 去重） | `report/plan_store.py`、`report/scheduler.py` |
| HTTP 面 7 端点 | `api/routes_reports.py` |
| ⚠️ 产物只落**创建者**的「定期报告」会话 | `report/runner.py:31-37`、`:113-143` |

---

## 2. 定位判据（产品规则）

**一份报告只要满足任一条，就必须走正式件（调度侧）：**

1. 会发给作者以外的人；
2. 需要归档、回看、被引用；
3. 含合计 / 占比 / 同比 / 增减（模型算的数字不可信）；
4. 需要定期重复；
5. 有人会问"这个数怎么来的"。

其余场景草稿件够用：自己看、当场改、当写文档的初稿。

🔴 **草稿件有界面义务**：报告弹窗顶部常驻一条琥珀提示 ——
「本报告由模型按卡片数据整理，**数字未经平台核对**，请勿直接作为对外依据」。
理由与「完成提醒不替模型背书」同源：⛔ 不让模型/界面替系统担保。
⚠️ 用**页内**提示，⛔ 不用 toast（本仓既有纪律）。

---

## 3. 方案

### 3.1 BR-1 看板日报取数补身份 —— ✅ **2026-10-28 已落**（未提交）

**问题**：`send_daily_report` 用 `get_executor(tenant)` 直接跑 `card.sql` ⇒ 没有用户身份 ⇒
RLS、列级权限、脱敏、成本闸**一条都不走**。界面上被裁掉的行/列，邮件里全在，且**静默**。

**🔴 实施时挖出一个更早的静默缺陷（比原问题还隐蔽）**：`EmailScheduler.__init__` 只拿
`tenant_id` 拼路径、**没存成字段**，而 `send_daily_report` 里 `get_board_store(self._tenant_id)`
每次都抛 `AttributeError`，被外层 `except` 吞成一句「看板数据加载失败: …」⇒ **每一天的日报
都没有卡片数据，界面上配的看板一次也没进过邮件，而且不报错**。也就是说那个"无身份取数"
从来没真正跑到过——原来的洞是"日报整个没工作"，而不是"日报绕过了权限"。
两件一起修（已补回归断言 `test_tenant_id_is_stored`）。

**落地形态**

1. **一份实现**：`utils/curated_exec.py` 提供 `run_sql`（语法校验 → RLS 注入 → 执行 →
   列级裁剪 → 审计）与 `run_card`（可见性校验 → `run_sql`）。`/execute-curated` 只做来源解析，
   然后调它；后台日报调 `run_card`。⛔ 不再有第二份取数。
   - ⚠️ 执行器/校验器做成**模块级薄包装 + 延迟导入**：`curated_exec` 顶层 `import api.deps`
     会成环（`api/__init__` → `routes` → `routes_query` → 回头 import 本模块的
     `clean_execute_rows`，那时还没定义，实测 `ImportError: partially initialized module`）；
     而写在函数里 `from ... import` 会让 `monkeypatch.setattr` 替不到。
2. **身份落库**：`set_identity(username)` 单独一个方法（**不并进** `set_config(**kwargs)` ——
   那个入口的入参就是请求体，身份走那里等于客户端能指定"以谁取数"）；`PUT /email-schedule`
   从已认证的 `request.scope` 取名字写进去。`saved_by` **刻意不在** `_ALLOWED_EMAIL_KEYS`。
3. **身份解析** = `board.owner` → `saved_by` → 空。**候选按顺序取第一个仍有效的**
   （存在 + 属本空间）；从 owner 回落到 saved_by 时记 warning 并在脚注里写明是谁。
4. **fail-closed**：都解不出 ⇒ **一条 SQL 都不跑**，不发邮件，写审计 + 通知空间管理员
   `admin`/`super_admin`（同日去重）。⛔ 不回落 `"default"` / 系统身份。
5. **如实性**（原设计没细分，实施时补）：脚注「本报告按「<username>」的数据权限统计」；
   卡片 >8 张写明「共 N 张，本邮件只包含前 8 张」；单卡失败写原因；行数截断写总数。

**口径说明**：`curated_exec` 没有数据源上下文 ⇒ 只有 `datasource="*"` 的 RLS 规则参与
（与 `/execute-curated` 原注释同源）。看板卡片本来也只能跑默认库 ⇒ 口径一致。

**验证**：`tests/test_email_daily_identity.py`（12 条断言 · 变异 **6/6** 如期红）。
`test_execute_curated.py` / `test_rls_api.py` 的替身打点从 `routes_query.get_executor`
移到 `curated_exec.get_executor`（实现搬家的必然，⛔ 不是放松断言）。
⚠️ **行为零验证**（要真 SMTP）⇒ 已登记 `pending-browser-verification` **#330**。
⚠️ 存量 `email_schedule.json` 没有 `saved_by` ⇒ 管理员需在设置页**重存一次**；
在此之前，有策展人的看板照常能用，无主看板会 fail-closed 并通知管理员。

### 3.2 BR-2 看板报告「不许裸算」

三处最小改动（纯前端 + 默认 prompt）：

1. **输入侧如实标截断**：`slice(0,30)` 时在 prompt 里写「（以下为前 30 行，该卡片共 N 行）」，
   并把 `{truncated}` 暴露成模板变量（默认模板里就能引用）。
2. **默认提示词加硬约束**：「⛔ 不许做任何计算（合计/占比/同比/增减/预测）；需要汇总时
   直接引用给定数字，或写「需在页面上查看汇总」」。新建模板的默认 prompt 同样带上。
3. **正文自动元信息**（不可编辑区）：生成时间 / 数据时间 / 来源（看板名 + 卡片数）/
   「数字未经核对」。

⚠️ 这不是安全边界 —— 提示词没有代码闸（与 `report/narrative.py` 同一条已知限制）。
所以它只是"让草稿件不再骗人"，正道是 §3.3。

### 3.3 BR-3 看板 → 正式报告（B1e）

**新端点** `POST /api/v1/reports/from-board`（挂 `_GATE`，与 `/generate` 同权：任何登录用户）。

```
{board_id, card_ids[], report_id, bindings{}, period, recipients?}
```

流程：

1. `board_can_see(board, username, role)` 不通过 ⇒ 403（同 `/execute-curated`）；
2. 逐卡 `run_card(...)`，以**当前用户**身份**重算**；
   🔴 ⛔ 不读 `board_card_result` 缓存 —— 那是别人算的、按别人的权限裁的；
3. 结果 → `build_report` 的 `results`（`qid = f"card:{card_id}"`）→ `sources={槽位: qid}`；
4. `runner.generate_report(trigger="board")`；
5. 返回 `out`（`filename` / `attachment_id` / `gaps` / `narrative_error` / `error`）。

**槽位映射**：前端 n 张卡 n 个下拉（卡片 → 槽位）。
自动匹配**只认同名**（槽位 label 与卡片 question 去空白后相等），
匹配不上照旧 `⚠️ 缺数据：未绑定指标`，⛔ 不按相似度猜
（既有纪律：`auto_bind_by_label` 只认同名；"猜错的图比没图更误导"）。

**与既有 `/generate` 的分工**（必须写进两边 docstring）：

| 入参 | 谁算的数 | 用途 |
|---|---|---|
| `results` / `sources` | **调用方自己算好**的（门户 B1e 结果卡） | 前端已经取过数 |
| `from-board` | **服务端按当前用户权限重算** | 看板上已有的卡 |

**来源可追溯**：文档脚注加一行「来源：看板《X》第 N 张卡」；`trigger="board"`；
**不加新列**（`report_runs` 两腿迁移要同步，收益不值）。

### 3.4 BR-4 报告方案的管理界面

🔴 **决策：开放"方案"，不开放"骨架"。**

- **骨架**（章节 / 槽位 / 图表）**仍由代码声明**：它是判据钉住的契约
  （标题序列稳定、槽位空=合法、缺数据不写 0）。用户自造章节会让两份报告不可比，
  且很容易造出"全是 ⚠️ 缺数据"的空骨架。
- **方案** = 模板 + 绑定 + 收件人 + cron + 标题时段，落 `report_plans`（**表已有**）
  ⇒ 只补**界面**，后端几乎零改动：
  - 报告屏加「新建方案」向导：选模板 → 逐槽位选指标（候选来自 metrics 列表）→
    试跑一次（走 `/generate`，不写计划）→ 收件人 → cron → 保存；
  - ⚠️ **真实约束**：后台定期只能绑指标槽位，绑不到卡片 ⇒ 从看板来的方案标成
    「仅即时生成，不能定期」，界面如实写，⛔ 不给注定落空的输入框（B1d 已有先例）。

### 3.5 BR-5 报告产物给到收件人

**问题**：附件按 `(tenant, user, conversation)` 隔离，收件人只收到通知/邮件，点不到文件。

**方案**：`GET /api/v1/reports/runs/{run_id}/file`

- 授权 = `report_runs.created_by` **或** 对应计划 `recipients` 里的用户名 **或** admin；
- 文件仍只存一份（`AgentAttachmentStore` 不动），该端点做一次**受控读取**；
- 每次下载写审计（"下载报告 run=…"）。
- 🔴 ⛔ 不能做成"任何登录用户按 run_id 可下载"——`run_id` 不是秘密，那等于开一个权限旁路。

### 3.6 P2（登记，不排期）

- ✅ **上期对比**（2026-10-29 已落）：`report_runs.binding_sig`（模板 id + 版本 + 绑定哈希），
  签名相同才出对比表；新列走两腿（alembic `c7e1f3a9b2d4` + `_ensure_columns`）。
  ⚠️ 比不了就不比：列名对不上 / 非数值 / 同一期 / 多指标槽位；上期为 0 单独一态。
- ✅ **日报改投正式报告**（2026-10-29 已落）：`send_daily_report` 不再拼 HTML 表格，
  改走 `report/from_board.py`（与「用看板生成」同一份逐卡重算）+ docx/pdf **附件**。
  退役了"只有前 8 张卡 + 没有图 + 不进报告历史"。⚠️ 必须先在设置里选模板，否则 fail-closed。
- ✅ **看板 Word/PDF**（2026-10-29 已落）：`POST /boards/{bid}/report/export` 出真文件
  （⛔ 不再是 `.doc` 的 HTML 伪装 + `window.print()`）。

### 3.7 BR-7 报告屏前端重构（3–5 人日，纯前端）

**诊断（一句话）**：`ReportsView.vue`（520 行）现在是**一张长表单** —— 把「挑模板 / 配计划 / 查历史」
三件不同的事串在一条竖线上，而最关键的那个输入（指标槽位）是**手打指标名或 id**
（`placeholder="指标名或 id（留空 = 缺数据）"`）。用户从界面上根本不知道能填什么。

**信息架构**

```
报告
├─ 模板库（默认）
│    卡片网格：名称 · 格式/版本 · 章节摘要 · 依赖模块 · 最近一次生成
│    点卡片 → 右侧抽屉「模板详情 + 建计划」
├─ 计划
│    列表：名称 · 状态 · 周期 · **下次执行** · 上次结果 · 收件人
│    行点开 → 抽屉（改绑定 / 收件人 / cron / 试跑 / 复制为新计划 / 删除武装态）
└─ 运行记录
     列表：状态 · 标题 · 触发 · 执行人 · 版本 · 时间
     点开 → 抽屉：每章每槽的状态（数据 / 缺口 / 图表失败 / 叙述未生成）
```

🔴 **三个页内 tab，⛔ 不加侧栏 tab**：`App.vue` 的 `tabs` 被结构检查按 `indexOf` 钉着先后
（Ⓐ0 那条），为"好看"加一格会连带改装置；而且它属于一屏内的视图切换，不是新模块。

**按痛点排的改造项**

1. 🔴 **绑定改成选择器**：指标槽位 → 搜索下拉（候选来自指标列表接口），每行显示
   「上次用的绑定」；空绑定做成**显式选项**「留空（该章标缺数据）」，⛔ 靠 placeholder 暗示。
   结果槽位现阶段不可绑（后台没有登记簿），照旧**只说明原因**，但位置留着给 BR-3。
2. **试跑要能看结果**：生成后直接**打开文件预览**（文件预览能力已有），旁边列出每章状态
   —— `gaps` / `chart_failures` / `narrative_error` 已经在返回体里，现在只显示了一个文件名。
3. **运行记录可下钻**：`report_runs.sections` 里有每个槽位的结果，抽屉里读出来才能回答
   "这次为什么缺"；现在只有一行状态和错误串。
4. **计划要回答"下次什么时候跑"**：cron 下一个触发时间（`utils/cron` 已有匹配器）；
   补「复制为新计划」（改绑定最常用的动作）、「立即跑一次」。
5. **收件人换成空间用户多选**（chip）+ 仍允许裸邮箱；现在是一个逗号分隔输入框。
6. **空态与灰态**：模板为空 / `modules_ready=false`（灰卡 + 缺哪个模块 + 去空间管理）/
   `admin` 以下（只读说明）。全部**页内**提示，⛔ toast。
7. **样式只加 `.rpt-*`**（现有 43 条），复用 `agent.css` 既有 token；
   对比度分母是 `--c-bg` 不是 `--c-surface`（同工作台那条铁律）；深色模式一并验。

**拆组件**：`ReportsView` 520 行已到该拆的体量 ⇒
`ReportTemplates.vue` / `ReportPlanList.vue` / `ReportRuns.vue` / `ReportPlanDrawer.vue` / `BindPicker.vue`。

🔴 **重构时必须原样保留的三条既有纪律**（现在是对的，别在重排中丢掉）：
- 删除计划的**武装态**（第一次点只换字）；
- 计划失败时 **`last_error` 原样显示**（定时任务最坏的形态是"每周静默不出"，那是唯一证据）；
- 侧栏入口挂 **`moduleOn`**（这一屏读本空间运行时数据），⛔ 不挂 `canConfigureExternal`。

**连带面**：`frontend-agent/checks/` 里若有盯这一屏的检查，改结构必须**同改断言并补变异**
（⛔ 删断言让绿）；动检查 ⇒ 1477 断言 / 26 份的**四处**计数同步；观感一律登记 #329，⛔ 写"已验"。

---

## 4. 风险

| # | 风险 | 缓解 |
|---|---|---|
| R1 | 两套取数口径仍并存：`/execute-curated` 无数据源上下文 vs 报告 runner 的回环。卡片今天只能跑默认库 ⇒ 一致；**将来卡片支持多库时两处必须同时改** | 在 `run_card` docstring 里写明 |
| R2 | 同一张卡：看板显示（缓存/别人算）与报告（本人算）**数字可能不同** | 这是设计意图；界面与文档都要写「报告按你的权限重算」，否则会被当 bug 报 |
| R3 | `/api/v1/analyze` 是裸 LLM：**没有正确性保护**（数据权限由上游输入保证） | 草稿件定位 + 常驻提示，⛔ 别宣传成"可对外" |
| R4 | BR-3 的槽位映射若做成"自动猜" | 只认同名；猜不出来标缺数据 |
| R5 | 报告叙述本身"不许算数字"仍无代码闸 | 已用"排在数据之后"作结构兜底（见 `report-definition-design.md` §9.5），不假装有闸 |

---

## 5. 明确不做

- ⛔ **不合并两套报告引擎**：卡片用 SQL 表达任意图，模板用「指标+维度+时间窗+章节」表达口径，
  硬统一会得到一个既不能自由写 SQL、又不能声明章节的东西。
- ⛔ **不让用户造骨架**（§3.4）。
- ⛔ **不在看板加模型叙述**：它无人值守、按周期重跑，给确定的数字配一段可能编的话是纯风险。
- ⛔ **不把看板的结果缓存当报告数据源**：那是别人算的、按别人权限裁的。
