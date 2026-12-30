# 待办清单（可勾选账本）

> 2026-10-23 建立。**本文件是「要改代码 / 要处置」事项的唯一账本**。
> 观感类验证债**不抄进来** —— 它们在 `~/.claude/.../memory/pending-browser-verification.md`（编号 1~297）。
> 判当前状态前先实测：`git status` + `git describe --tags`。

**基线**（2026-10-25 实测 `git status` + `git describe --tags`）：
HEAD = 最新提交（写这份基线时是 `b9bee6a3`，**未推**；判当前以 `git log --oneline -1` 为准）
· 当时 `git describe` = `v0.189.0-10-gb9bee6a3`
⇒ **最新 tag 仍停在 `101f3155`（v0.189.0）**，其后 **12 个提交没有 tag**；
`origin/main` 仍是 `8e4609e2` ⇒ 这 **13 个提交都没推**（tag 之后 12 个 + tag 前 1 个）。
工作区：`git status --porcelain` = 未跟踪的 `data/`（含真实数据 ⛔ 不提交）
+ **2 个未提交改动**（`src/octoever/validator/sql_validator.py` / `tests/test_validator.py`，
2026-10-26 校验器修复，见 §3 O-6 的「已落部分」）。
这 12 个提交 = 悬停问句条 / 语音输入（平台级 ASR）/ 资源目录读面 + SDK /
资产大屏 / Excel+Word 预览 / chatjump ⑤ 判据修正 / nl2sql-eval 与 mcp-ext 两处修复 /
**A1~A3 指标接线 + 标识符词法三份收汉字** / 文档与账本。
🔴 判状态⛔ 别只看 tag：`v0.189.0` 落后 HEAD 十二个提交，「有 tag」不等于「都提交了」。
⚠️ 本行原先写「10 个提交」，实测当时已是 11 ⇒ 这类计数**当场 `git rev-list --count` 量，别手抄**。

## 0. 使用纪律

- 一次只推**一个批次**；一批活 ≤30 次工具调用，超了停下问。
- 「完成」= 代码 + 受影响文件的用例 + 文档状态行 + 本文件勾选并写 commit/tag。
- 有 `.py` 改动 ⇒ 请用户重启 :8000（无 `--reload`，⛔ 绝不自己杀）。
- 只跑 `grep` 扫出的受影响测试文件；⛔ 全量 pytest。
- 观感/端到端验收**不当场写「已验」**，登记到验证债清单。

---

## 1. P0 · 投标与验收会被直接问到

### [x] P0-1 行级权限 RLS（9–13 人日）—— ✅ 2026-10-23 全部落地（R1~R5）

**设计已定稿**：[`docs/archive/rls-design.md`](archive/rls-design.md)。⛔ 不要再按旧稿的「三路候选各注入 / 指纹进缓存键」做。

- [x] **R1** `utils/rls_policy.py`（策略存储 + 身份解析，mtime 热重载）+ `validator/rls_injector.py`（纯函数 AST 注入）+ 单测（12 种 SQL 形状 / 5 种 source / 损坏文件）—— 2026-10-23 **已落**，`tests/test_rls_injector.py` 25 条 + `tests/test_rls_policy.py` 31 条全绿。
  实施中发现**设计稿之外的两个坑**（已回写 `rls-design.md` §5.1/§5.2）：① sqlglot 25 的 `From.this` 才是第一张表（只读 `expressions` ⇒ 主表永远拿不到）；② `Select.where()` 默认**返回副本、原树不动**，必须 `copy=False`，否则「全绿但一条谓词都没进去」且计数照常。
- [x] **R2** `api/pipeline.py` Step 6.9 接缝（选定后、执行前）+ `test_rls_sql_never_cached` + 历史/语料不落谓词断言 —— 2026-10-23 **已落**，`tests/test_rls_pipeline.py` 6 条全绿；响应新增 `rls_applied` / `rls_rules`（`SQLResult` + SSE `done` 两处）。
  🔴 **接缝位置比设计稿更靠前一步**：必须在**缓存写入之前**。设计稿 §6.1 写的是「缓存写完再注入」，实测那样「缺属性 ⇒ 403」时缓存里已经躺了一条本该被拒的查询（§9.3 要求「未产生缓存写入」）。现在两条同时成立：拒绝发生在任何留痕之前，而**写进缓存的仍是原始 SQL**。
- [x] **R3** 其余读入口收口：`routes_query.py` 的 `/execute`、`/execute-curated`、`/schema/profile` —— 2026-10-23 **已落**，`tests/test_rls_api.py` 8 条全绿（直接 await 路由函数，断言的是**执行器真正收到的那条 SQL**，不是返回值）。
  - `/execute`：注入在 `get_executor` 之前，`response.sql` 回的是**真正执行的那份**；审计详情追加命中规则 id。
  - `/execute-curated`：**没有数据源上下文** ⇒ 只有 `datasource="*"` 的规则参与；`apply_rls` 对「有具名数据源规则被跳过」每进程每租户**吼一次 warning**（`RlsPolicyStore._warned_no_ds`）——静默跳过是最容易漏的越权面。
  - `/schema/profile`：`COUNT(*)` / `COUNT(DISTINCT)` 同样会泄露看不见的行的统计 ⇒ 聚合 SQL 走同一条接缝。⚠️ 该函数内层 `except` 会把执行异常吞成「列全空 ⇒ 200」，所以用例额外验了**列真的算出来了**（2 列），否则假绿。
  - `/schema/preview` —— ~~仍**未覆盖**（采样 SQL 在 connector 内部执行）~~ ⇒ ✅ **2026-10-25 已收口**（批 1-5 `utils/sample_rows.py`：拼 SQL → `apply_rls` → executor → 出口脱敏；缓存键含身份，不再是「只有表名」）。
- [x] **R4a** 后端：`api/routes_rls.py`（`GET/PUT /rls/policies` + `POST /rls/preview`）+ 三类审计 —— 2026-10-23 **已落**，`test_rls_api.py` 19 条全绿。
  - 🔴 **PUT 必填 `enabled` 与 `rules`**：整份覆盖写里「缺键」与「空数组」必须分开 —— 少传一个键就把全空间规则清空（本仓踩过 `skills` 那条）。
  - 🔴 **配置损坏时 PUT 仍可用**（唯一恢复路径）；校验不过 ⇒ 400 且**不落盘**，内存旧策略继续生效。
  - 🔴 审计挂在 `apply_rls` **内部**（唯一收口点）⇒ 任何新读入口不可能「接了过滤却忘了审计」。绕过审计只记 `would_rules`（本来会命中哪几条），空则不写；评估回放 `audit_enabled=False`。
  - 🔴 **`/rls/preview` 模块级零 executor 导入** ⇒ 结构上不可能执行（用例断言了模块命名空间）。`/rls/catalog` **不做**：表/列候选复用 `GET /admin/datasources/{id}/catalog`。
  - ⚠️ 实施坑：`routes_rls` 是**模块级** `from ... import get_rls_store` ⇒ 测试只打 `RP.get_rls_store` 会写到真实 `data/{tenant}/rls_policies.json`（已删污染目录 `data/t_rls_api/`）。
- [x] **R4b** 前端：设置面板底部「行级权限」按钮 + 弹层（用户属性 / 规则 / 预览三段）—— 2026-10-23 **已落**（`app.js` 组件 + `index.html` 挂载 + `app-store.rlsOpen` + ESC 分支）。
  - 结构闸门：`test_portal_templates_compile.py` 的模板清点 **41 → 42**，新组件**自动进**「每个模板真编一遍」的参数化用例；另加一条红线用例（两句空态文案 / 三块分区 / 删规则两击 / 预览「不执行」），**已实测变异红**。
  - 🔴 又一次踩到**模板串里的反引号**：写在 `<!-- -->` 注释里的 `can('system_config')` 让 `node --check` 直接报错（比白屏好，但仍属同一族）。
  - ⚠️ 观感未验：整页一次都没在浏览器里渲过（见 [[pending-browser-verification]] #250）。
- [x] **R5** 变异 7 条 + 文档 + 验证债登记 —— 2026-10-23 **已落**。7 条在 `tests/test_rls_api.py::MUTATIONS`（带 red node），`scripts/mutate.py` 实测 **7/7 如期红**、4 个被改文件逐字节还原、复跑 81 passed。
  - ⚠️ **P0-1 验收口径**：四个读入口全接；`/schema/preview` **仍未覆盖**（采样 SQL 在 `connector.py:444/467` 内部拼并执行，接缝不在 API 层）⇒ 它漏的是「预览样例行」，不改变任何查询结果的行集范围，但**不是零风险**，已单列在 `rls-design.md` §8。
  - 📌 观感债 #250（弹层整页未渲）未验；`/rls/*` 三类审计（拒绝/绕过/改配置）只有单测，**没有端到端看过真实审计表**。

**前置三问**（2026-10-23 已自查，无需用户回答）：
1. `/execute-curated` **没有** `datasource_id`：`ExecuteCuratedRequest` 只有 `source_type/favorite_id/board_id/card_id`，
   执行走 `get_executor(tenant)`（默认数据源）⇒ **按默认数据源的策略注入即可**，**不需要**改收藏/看板的数据形状
   （它们今天本来也只能跑默认库）。实现时确认 `datasource_id=None` 的解析口径。
2. agent 工具**传了操作人**：`tools.py:167` 的 `username=ctx.username`，`ctx` 由 `loop.py:2170` 的 `auth.username` 构造 ⇒ ✅ 无障碍。
3. **单进程**：`main.py:805` 的 `uvicorn.run` 未传 `workers` ⇒ mtime 热重载够用，不必做跨进程失效通道。

**验收**：两用户同问结果不交叉 · 缓存命中仍过滤 · 策略损坏 403 · 子查询/UNION/CTE 全覆盖 · 回放固定身份 · 管理员绕过可审计。

**已拍板（10-23）**：无属性 ⇒ **403**（`on_missing` 默认 `deny`）· 绕过名单**只给 `super_admin`** · P0-4 与本项**并行两条线**。

---

### [x] P0-2 查询成本防护（4–6 人日）—— ✅ 2026-10-23 落地（C1 判定 + C2 执行器 + C3 出口；变异 11/11）

**落点**：`db/executor.py` 执行前 `EXPLAIN`（方言分支：MySQL/PG 直接、Oracle `EXPLAIN PLAN FOR`、SQLite 跳过）；阈值进 `settings` + 租户覆盖；拒绝事件进审计与大盘「拒绝量」。

**红线**：EXPLAIN 自身要有超时；阈值可配 + 白名单；默认只拦「明显全表扫描」，⛔ 不一刀切；EXPLAIN 失败 ⇒ 放行 + 记日志。

**验收**：大表无过滤被拒且原因可读 · 带时间范围正常通过 · EXPLAIN 失败不误杀。

#### 落地事实 · P0-2（10-23，提交 f1068d7f）

设计稿：[docs/archive/query-cost-guard-design.md](archive/query-cost-guard-design.md)。

- **C1 · 判定**（`utils/query_cost_guard.py`，纯函数）：**三条同时成立才拦** —— ① EXPLAIN 有全表扫描节点
  ② 估算行数 ≥ 阈值 ③ **根节点**没有 WHERE/HAVING/LIMIT（子查询里的 WHERE 不算）。
  - 🔴 租户覆盖**缺键回落平台值**（⛔ 不是关）；白名单**并集**（租户只能加）。
  - 🔴 `0` / 负数阈值 = **关**，不是「每条都拦」。
- **C2 · 执行器**（`db/executor.py:366-372` + `_cost_guard()`）：顺序是「方言 → 配置 → **AST 过滤判据** →
  才 EXPLAIN」⇒ 带过滤的查询**零额外往返**。拦下之后**真正的 SQL 一次都不执行**。
  - 🔴 **fail-open 四类**：EXPLAIN 失败 / 方言不支持 / 估算行数未知 / SQL 解析失败。
  - 🔴🔴 **当场抓到的静默洞**：sqlglot 不认 `postgresql` / `mariadb` ⇒ 解析抛错被 fail-open 接住 ⇒
    **PG 与 MariaDB 上防护从没生效过而且全绿**。已加 `_SQLGLOT_DIALECT` 翻译表 + 参数化用例 + 变异 E4。
    后端新增支持方言时**必须同步看这张表**。
  - Oracle：`EXPLAIN PLAN` 往 `PLAN_TABLE` **写行** ⇒ 随机 `statement_id` + `finally` 删自己的行。
  - `execute_async` 里取 `current_tenant()` 显式传参（`run_in_executor` 不传播 contextvar）。
- **C3 · 出口**：审计 detail 在被拦时升级 JSON（`{blocked, table, estimated_rows, threshold, tables, sql_hash}`，
  🔴 **只存哈希不落原文**）· `error_i18n` 翻成「查询已被成本防护拦截：…」（只剥机器码，原因只有 `decide()` 一份）·
  操作日志 `detailText()` 摊平 · 指标 `query_cost_guard_blocked_total{tenant_id,table}` +
  `query_cost_guard_failopen_total{tenant_id,dialect}`（🔴 后者是「看着开着其实没拦」的唯一信号）。
- **装置**：`test_query_cost_guard.py` 26 / `test_cost_guard_executor.py` 20 / `test_audit_sensitive_hits.py` 14；
  变异 Q1–Q6 + E1–E9 + H1–H6。
- **已知边界**：✅ `/schema/preview` **已收口**（2026-10-29 复核：批 1-5 的 `utils/sample_rows.py::fetch_sample`
  走「拼 SQL → `apply_rls` → executor → 脱敏」，三条治理都过执行器；它那句 SQL 恒带 `LIMIT` ⇒ `is_filtered` 为真
  ⇒ 成本闸本来也不该拦它）；
  ✅ **2026-10-30 收口**：RLS 注入的 WHERE 曾让 `is_filtered()` 判成「有过滤」⇒ 开了 RLS 的数据源上防护对
  被注入的查询**一次都没生效过**（静默）。修法 = `executor.execute/execute_async` 新增 `guard_sql`：
  **③ 判形状看注入前原文，④ EXPLAIN 跑注入后的实际 SQL**（只改 ③ ⇒ 注入谓词走索引的查询会被误杀；
  只改 ④ ⇒ 误杀照旧）。六个注入点全部传原文（`curated_exec` / `sample_rows` / `/schema/profile` /
  `/execute` / `/metrics/query` / `pipeline`；DML 审批链没有 RLS，不传）。装置：`test_cost_guard_executor`
  5 条新判据 + 四个调用面各一条「传的是原文」断言 + 变异 **E6/E7/E8/E9/R8/R9/C1/S10/U1**（9/9 如期红）。
  ⚠️ **没接装置的一处**：`pipeline.py` 的 `guard_sql=gen_result.sql` 改掉不会让任何用例变红（`test_rls_pipeline`
  走真执行器，形状与计划都不变）⇒ 这是缺口，不是"已覆盖"。
  仍开着：租户覆盖无界面；大盘「拒绝量」接线在 P1-4。
- ✅ **2026-10-29 复核补齐（方言表统一）**：`db/executor.py::_SQLGLOT_DIALECT` 当时只有
  `postgresql→postgres` / `mssql→tsql`，**漏了 `mariadb→mysql`** —— 与成本闸那张表漂开，而注释写着「同一张表」。
  今天 `mariadb` 不在数据源下拉里（只有 mysql/postgresql/sqlite/oracle/mssql）⇒ **没有活的受害者**，
  但 `explain_plan.SUPPORTED_DIALECTS` 与成本闸都已认它。已补齐 + 加两条契约用例
  （每种内部方言名都能通过 `validate`；两张表**必须逐字相等**）+ 变异 **E3**（不翻译）/ **E4**（漏 mariadb），
  3/3 如期红、逐字节还原。⚠️ **归因订正**：MEMORY 里「postgresql/mariadb 一直 fail-open」那句是
  修复**之前**的状态，被当成了现状 —— 实际 10-23 就已修好并有 E4 钉着（那是成本闸那本账的 E4）。

---

### [x] P0-3 审计补「敏感命中」（2–3 人日）—— ✅ 2026-10-23 落地（A 段 + B 段 + 变异 7/7）

**落点**：`api/pipeline.py` 出口 `DataMasker.apply()` 处收集命中规则与列；`audit_action.detail` 升级为结构化 JSON `{tables, rules, masked_columns, row_count, sql_hash}`。

**已拍板（10-23）**：审计保留期**默认 30 天、可配**（不是 180）。⚠️ 保留期一落地就要有清理任务，
否则「可配」只是字段，盘照样涨。

**红线**：⛔ 不存完整 SQL（只存哈希）· ⛔ 不记脱敏前的值。

**建议**：与 P0-1 同批 —— 同一个出口、同一套审计字段。

#### 落地事实 · P0-3（10-23，提交 f1068d7f）

- **A · 结构化 detail**：`DataMasker.apply_with_report()` 返回 `(rows, MaskReport)`，`apply()` 变薄壳
  （3 份既有用例不改）。`_audit_detail()` 只在**真命中**时升级 JSON，否则逐字节保持
  `查询: {问题前 80 字}` —— ⛔ 不给没命中的查询塞一份字段全空的 JSON。
  - 🔴 **「配了规则」≠「命中」**：自动检测只按**列名**认规则（值正则在 `apply` 时才卡），
    所以 `rules` 非空、`masked_columns` 可能为空 ⇒ 后者才是审计判据。
  - 🔴 **哈希取执行态**（RLS 注入后 / as-of 改写后），不是生成态：要能证明「跑的就是这一条」。
  - 🔴 多一个 `question` 字段（问题前 80 字）：结构化之后只剩列名的话，审计员看不出「这次查的是什么」。
  - ⚠️ `exec_sql` / `mask_report` 必须在 Step 7 之前**给初值**（未执行 / DML 跳过时审计要读它们）。
- **B · 时间保留**：`AUDIT_RETENTION_DAYS=30` / `_ENABLED=true` / `_INTERVAL_SECONDS=86400`
  （`audit_retention_*`，已进 `.env.example`）。`AuditLog.purge_expired(days)` +
  `background.run_audit_retention`（进程级 + `audit:retention` 分布式锁，挂在 `main.py` lifespan）。
  - 🔴 **`0` = 关**，`purge_expired` 与 `_audit_retention_once` **两处都单独判**，⛔ 任何一处 `or 30` 都会让「关了」变「照删」。
  - 🔴 与 `AUDIT_MAX_ENTRIES`（每租户 5000 条）**是两把锁**：计数治「单租户涨到顶」，时间治「多租户长期低速增长」。反过来也都不成立。
  - 护栏：首次真的删行记一条 WARNING（按进程记一次）。
- **C · 呈现**：`audit-log-modal` 的 `detailText()` 把命中 JSON 摊成一句话（`敏感命中：phone（手机号）· N 行 · 表 users`），
  完整 JSON 进 `title`；其它 detail（含 RLS 的两类 JSON）**原样呈现**。
- **变异 7/7 如期红**：`scripts/mutate.py tests/test_audit_sensitive_hits.py`（5 条）+
  `tests/test_audit_retention.py`（2 条），逐字节还原、复跑 18 passed。
- ⚠️ **验收口径**：`enable_masking` 在 `NLQueryRequest` 里**默认 False** ⇒ 默认部署下这条审计不会产生记录（先有脱敏才有命中）；观感未验见 `#251`。

---

### [x] P0-4 字段标注可编辑 + 枚举值 / 值域（8–10 人日）—— ✅ 全落（2026-10-23，提交 f1068d7f）

**落稿**：`docs/archive/column-annotations-design.md`（存储 / 提示词 / API / 导入导出 / 体检 / 装置 / 已知边界）。

**A 段落地（10-23）**：
- 存储 `utils/column_annotations.py`（`data/{tenant}/column_annotations.json`，与分级/脱敏**分文件**）：
  形状 `{table: {column: {description, enum_values, range{min,max}, updated_at, by}}}`；三项全空 ⇒ **删列**（空了连表键一起删）。
  🔴 值域**保持字符串、不做数值校验**；枚举落盘上限 500，**进提示词时单字段截到 50 并提示总数**（`MAX_ENUM_IN_PROMPT`）。
- 提示词：`prompt_block(tables)` **只注入本次 schema 里出现的表**（没标注 ⇒ 空串，提示词逐字节不变）；
  主管线 Step 1 注入 + SQL 修复 `_build_fix_schema` 带相关表标注。
  ⚠️ 顺手修了 `_schema_tables` 只认 `CREATE TABLE` 的老问题：向量检索那条路给的是 `[table]` 头部 ⇒ 正则永远空。
- API `api/routes_annotations.py`：`GET/POST /api/v1/column-annotations`（权限沿用 `masking_config`，审计记「设置/清除」）。
- 读面：`GET /admin/datasources/{id}/catalog` 每列新增 `annotation` 字段（`{}` = 没标注；`None` = 读取失败，与分级同口径）。
- 装置：`tests/test_column_annotations.py` 16 条 + 变异 N1–N5 **5/5 如期红**；`run_pipeline` 相关 6 份用例 **182 passed**。

**C 段落地（10-23）· 界面**：

- 入口 = 数据源管理每行「目录」→ 数据地图弹层 `ds-catalog-modal`（`static/js/app.js`）：
  列详情表新增「标注」列（摘要 + 每行「编辑」）；编辑器在表下方展开（描述 / 枚举 / 值域 min~max）。
- 🔴 三态照分级列同一口径：`{}` = 没标注（「—」）、`null` = 读取失败（「—（读取失败）」）。
- 🔴 保存失败**就地红条**、不关闭编辑器（静默关掉会被读成「保存成功」）；保存成功**就地回填**那一列。
- 换表收起编辑器（`editing` 只存列名，不收起会指到另一张表的同名列上）。
- 装置 `test_字段标注在数据地图里可编辑`（7 组判据）+ 变异 M1–M4 **4/4 红**。

**D 段落地（10-23）· lint / 导入导出**：

- `GET /annotations/lint`：三条只报告规则 —— `enum_breaking_char`（取值含 `/` 或换行 ⇒ 提示词里
  相邻取值会糊成一项）· `enum_over_prompt_limit`（>50 会截断）· `range_inverted`（min/max 都是数字且 min>max）。
  ⛔ **没做「枚举越界」**（对照真实数据）—— 属数据体检 P3 条件项。
- `GET /annotations/export` / `POST /annotations/import`：CSV（枚举格 JSON 数组、BOM、ASCII 文件名）；
  导入一次落盘、空记录=清除、本来没有的算 skipped、**错误带行号**；上限 2 MB。
- 界面工具栏：「导出标注 / 导入标注 / 标注体检」，导入成功**回读目录**。
- 装置：往返逐字段相等 + 5 条导入/lint 用例（共 22 条）；变异 M5–M7 + D1–D3 **6/6 红**。
  ⚠️ M5 第一版只删按钮文字、留着 `@click` ⇒ **照绿**（变异形状写错，不是断言弱）⇒ 按整颗元素重做才红。

**已知边界**：🔴 同名列跨库**共用标注**（键是表名；注入侧按无库名匹配）· 值域不校验 ·
文件损坏时「保存一次」是唯一恢复路径。

**🔴 已修（2026-10-23 用户实测 bug）**：数据地图里点某列「编辑」⇒ 整个弹层消失，再点「目录」打不开。
根因 ① `annEnumCount` 是 computed，模板写成 `{{ annEnumCount() }}` ⇒ 渲染期 TypeError ⇒ 子树被卸掉；
**父组件 `catalogDs` 仍是「已设置」⇒ 再点赋同一个对象 ⇒ 不重渲染**（不刷新页面恢复不了）。
② 「清除标注」判 `hasAnn(cur)`（整张表）⇒ 永不显示，改判 `editCol`。
装置：新增 `test_computed_绝不能当函数调用()`（扫全仓组件 computed 键）+ 变异 **M8 已进
`scripts/mutate.py`**（实测红、逐字节还原）。⚠️ 原用例里 `assert "annEnumCount()" in cat`
**把 bug 焊成了绿**，已改为钉「不带括号」。

**落点**：新文件 `data/{tenant}/column_annotations.json`（⛔ 不塞 `data_levels.json` / `masking.json`）；数据地图弹层可编辑描述；枚举值只对配置过的字段限量进提示词；导入导出带上标注。

**红线**：单字段枚举 >50 截断并提示 · 值域先只提示不强校验 · 标注与分级分文件。

**验收**：改描述目录与提示词同步 · 非法枚举值能被 lint/评估发现 · 导入导出往返不丢。

---

## 2. P1 · 体验与运营

### [x] P1-1 Prompt 版本 / 回滚（3–5 人日）—— ✅ 2026-10-24 落地（提交 b7bfb745；变异 8/8）
模板 CRUD 已有，缺版本号、历史与回滚。落点 `prompt/store.py` + 模板屏。⛔ 不改生成链路（已验证：只动 store/路由/模板屏）。

- **独立表 `prompt_template_history`**（`models/nl2sql.py`）：`template_id / tenant_id / version / 四段内容 / author / created_at`。
  ⛔ 不给 `prompt_templates` 加 `version` 列 —— 用户服务器**不跑迁移**（`alembic_version` 在、
  但 `create_all` 被跳过），
  而版本号本来就是历史序列的属性，不需要第二个真值源。⛔ **没有 FK**：历史是审计物证，删模板时不跟着消失。
- 🔴 **存的是旧值**：`update()` 先读库里的当前内容（`_read_snapshot`，⛔ 不用内存镜像）→ `history.record()` → 再写新值。
  反过来（先写后记）若写成功而留档失败 ⇒ 旧值**永久丢失**，而它正是回滚唯一的往返回路。
- **版本号 = 历史最大 `version` + 1**（无历史 = 1）；列表页由 `_apply_versions()` 一条 `GROUP BY max()` 批量补。
  内容没变 / 只改 `is_default` ⇒ **不留档也不升版本**（"设为默认"不是模板内容）。
- **回滚也是新版本**（序列只增不减）+ **回滚本身先留档当前值** ⇒ 回滚可以再回滚；版本不存在回 404（可能已被裁掉）。
- **上限 50**（`MAX_VERSIONS`），**写入时裁剪**；🔴 排序只认 `version` —— `created_at` 是**秒级**，同一秒连存的两次分不出新旧。
- 🔴 **`record()` 按 (模板, 租户, version) 幂等**，⛔ 不能按"内容与最新一条相同"去重：版本号是推出来的，
  跳过一次写入会让下一次算出同一个号 ⇒ 两次保存共用一个版本号而内容不同。"没变"由 store 侧判。
- **失败口径**：留档失败不抛（保存照常成功），但 `record()` 返 bool ⇒ 路由回 `snapshot_saved`，
  前端必须如实提示「已保存，但旧版本没有留档成功」。读面（列表/历史）fail-open ⇒ 空。
- **接口**：`PUT /prompts/{id}` 带 `version` + `snapshot_saved`；新增 `GET /prompts/{id}/history`（新的在前，
  ⚠️ **只回 300 字摘要**，50 版 × 几 KB 全文会把弹窗拖慢）、`POST /prompts/{id}/rollback`（只传 `version`，内容由服务端取）。
- **界面**：左栏模板名后显示 `vN`；右侧「历史版本」折叠面板（默认收起）+ **两击回滚**；留档失败走 warn toast。
- **迁移** `f6b7c8d9e0a1`（down_revision `e3f4a5b6c7d8`）。🔴 **实施中撞了 revision id**：原选的
  `f4a5b6c7d8e9` 已被 `add_crawl_run_rounds.py` 占用 ⇒ 迁移图出现重复 revision、`single head` 判据直接红。
  定 id 前必须 `grep` 全部 `alembic/versions/*.py`。
- **装置**：`tests/test_prompt_versions.py` 18 条 + 变异 V1~V8（逐条实测红、逐字节还原）；
  `tests/test_alembic_prompt_history_migration.py` 4 条（裸库 / 兜底腿已建表时静默跳过 / 两条腿同构 / downgrade）。

### [x] P1-2 提示词灰度（3–5 人日）—— ✅ 2026-10-24 落地（提交 61a8073e；30 条 / 变异 15/15）
用户拍板：**分流单位 = 空间**、对象 = **提示词模板**、入口 = **空间管理页**；
正文形态**改为平台级可编辑文本**（第一版是代码常量 `BUILTIN_CANDIDATES`，用户实测后否掉：
调提示词是文字实验，每改一版都要改 Python 并发版 ⇒ 功能实际没人会用）。

- 🔴 **为什么需要灰度**：模板本来就按租户存；内置模板文本是代码常量 `BUILTIN_PRESETS` 在
  `_load` 时合进内存的，空间自己改不了（`update()` 对内置 id 返回 `None`）。灰度 = 给一部分
  空间先看一份**新正文**；回滚 = 取消勾选/关闭（不重新发版、不写模板表、不进 P1-1 历史）。
- **配置**（`utils/prompt_gray.py`）：`platform_settings['prompt_gray'] =
  {"template_id","tenant_ids","system_prompt","user_prompt"}`，零新表、零迁移。
  ⛔ 不设 `enabled` 布尔（模板置空 = 关闭，两个真值源会打架）。
  🔴 **坏配置 / 缺键 / 读库失败 / 老形状（没有正文）⇒ 不灰度**（与能力开关"缺键=开"方向相反：
  这是额外风险开关，往保守倒；缺正文若放行会把空间切成空提示词）。
  🔴 **故意不缓存**：回滚必须**立刻**看得见，一次主键查询换这个语义很值。
- 🔴 **未知占位符必须挡在保存之前**：渲染是 `text.format(**vars)`，未知变量抛 `KeyError` 后被
  `langchain_agent` **静默回落默认提示词** ⇒ 界面显示灰度已开启、实际一个字没生效，两端零报错。
  反向不校验"必须含 `{schema_prompt}`"（渲染层会自动补齐）。
  同批修掉 `TEMPLATE_VARIABLES` 漏登记 `last_sql`（渲染层真实提供），否则合法占位符会被误拒。
- **覆盖**（`prompt/store.py::_gray_overlay`）：只挂在 `get` / `list_all` / `get_default` 三个读入口，
  只换 `system_prompt` / `user_prompt`（name/description 保持稳定版），返回 `replace()` 的**副本**。
  🔴 原地改 `_templates` 会让灰度粘在 `lru_cache` 的 store 实例上，且下次保存把候选文本写进库。
  空间**自选过默认模板** = 主动退出灰度（id 不同，覆盖自然不命中）。
- **路由**（`admin/prompt_gray_routes.py`）：`GET/PUT /api/v1/admin/prompt-gray`，超管门。
  GET 下发 `templates`（含稳定版正文，供「载入稳定版」）与 `variables`（⛔ 前端别写死清单）。
  🔴 **拼错空间 id 必须在落库之前拒绝**：先存后报错 = 调用方看到 400、配置却已生效一半。
  🔴 **读取要滤掉已注销空间**：注销的空间留在名单里 ⇒ 界面上没有它的复选框（列表来自现有空间），
  用户取消不掉、一保存就被写侧校验 400 拒掉 ⇒ 整张卡片从此存不了任何改动。
- **界面**：`user.html` 的「空间管理」tab（⛔ 不是 `/spaces` 独立页 —— 那个页全仓**没有任何
  入口链接**，卡片放那儿等于不存在）的「提示词灰度」卡片，位置在**空间列表卡片下方**
  （10-24 用户指定；先看现有空间，再挑试点）：内置模板下拉 + 两块正文编辑框
  （切换模板时预填稳定版，可「载入该模板当前稳定版」）+ 空间勾选 + 保存/关闭。
  🔴 **反馈留在页内**：统一红色，成功 = 铃铛（`Icons.notification`）、失败 = 感叹号，
  **驻足 3 秒自动消失**；本 tab 的空间创建/更新/删除与灰度保存**都不再弹角落 toast**
  （用户 10-24 明确要求，颜色也是用户指定）。
- **装置**：`tests/test_prompt_gray.py` 30 条 + 变异 G1~G15（逐条实测红、逐字节还原）。
  🔴 「不缓存」那条必须排在任何 `enabled_for` 调用之前，否则模块级缓存会先被别的用例填上，
  红的不是它（变异装置要求红 node 精确命中）。

### [x] P1-3 数据源心跳（2–3 人日）—— ✅ 2026-10-24 落地（提交 `a385bfda`；变异 8/8）
后台定时探活 + 数据源行状态；失败进告警。⛔ 不要复用查询执行（会污染慢查询口径）。

- **探测**（`utils/datasource_heartbeat.py`）：**独立短连接 + 原生 `SELECT 1`**，用完 `dispose()`。
  ⛔ 不碰 `get_executor`/`get_connector`（那两个是按租户常驻的缓存，心跳去改它们会把正常查询的连接池搅乱）。
  ⛔ 也不复用查询链路：那条带 RLS 注入、脱敏、成本防护、缓存，而心跳只回答「现在连不连得上」。
- 🔴 **坏记录不许去探本机开发库**：`compose_db_url({})` 兜底成 `sqlite:///data/dev.db`，
  所以「拼好的 URL 为空」这支**永远不可达** —— 缺类型/缺库名的记录会报「连接正常」。
  改成先判**原始字段**（实施中发现的真缺陷，已钉成变异 H8）。
- **状态落库**：`datasource_store.set_health()` 写 `tenants.config` 里 `datasources[].health`
  `{ok, checked_at(UTC 带时区), latency_ms, error[:200]}`。⛔ 不走 `update()` —— 后者只动白名单连接字段
  （这正是「用户改个名字不会抹掉心跳结果」的原因，已有用例钉住）。
- **巡检**：第 4 种 `datasource` kind（**租户级**，`rule_id=datasource_down`）；`PatrolKind` 新增 `prefix`，
  数据源是 `【数据源连接异常】`，采集侧三条仍是 `【爬虫…】`（逐字节不变）。
  探测走 `asyncio.to_thread`（驱动阻塞，直接 await 会卡死事件循环：5s × N 个数据源）。
- 🔴 **只在失败时告警，且只有真发出去才置位当日账本**：规则停用 / 没配渠道 ⇒ `_send_patrol_alert` 返
  False ⇒ 不写去重键（管理员当天补好渠道，下一轮立刻能收到）。
- **目标屏** `_patrol_targets` 改为遍历 `PATROL_KINDS`（原来写死元组 ⇒ 新巡检「告警照发、屏上没有」）。
- **界面**：数据源列表行加连接状态角标；**没有 `health` 键 = 还没跑过第一轮，不显示成「正常」**。
- **配置**：`DATASOURCE_HEARTBEAT_ENABLED`（默认开）/ `_INTERVAL_SECONDS`（默认 900，下限 300）。
- **装置**：`tests/test_datasource_heartbeat.py` 11 条 + 变异 H1~H8（逐条实测红、逐字节还原）；
  连带更新两条断言「目标屏三行」的既有用例。

### [x] P1-4 慢查询 / 拒绝量口径（2 人日）—— ✅ 2026-10-24 落地（提交 9be345ae；变异 11/11）
⚠️ 原描述「后端已有耗时数据」要订正：耗时**只进 Prometheus Histogram**（`metrics_business.py::stage_duration`），
`query_history` **没有耗数列**，大盘读不到。⇒ 走**进程内有界缓冲**（`utils/query_perf.py`，500 条，零 DDL），
与 `AlertStore` 同一条「重启清零」边界。

- **口径三条**：样本 = 一次**真正执行过**的 SQL（缓存命中轮次**不进样本**，否则 P95 被拉低）·
  `>= 3000ms` 算慢查询（含等于）· SQL 只留前 300 字。分位用 **nearest-rank**（⛔ `round(q*(n-1))`：
  4 个样本取 P50 会被银行家舍入抬到第 3 个）。
- **接线**：`api/pipeline.py` 成功 / 失败**两条**分支各记一次（只接成功那条 ⇒ 超时/报错的慢查询永远看不见）；
  记 `gen_result.sql` ⛔ 不是 `exec_sql`（后者可能带 RLS 注入谓词）。
- **拒绝量**：`query_cost_guard_metrics` 加**进程内镜像计数** + `snapshot()`。⛔ 不能直接读 Prometheus
  —— `prometheus_client` 缺失时整块 no-op，大盘会读到 0（「今天没人被拦」的假象）。
- **出口**：`/stats/dashboard` 加 `perf` 块（fail-soft）+ `DashboardOut.perf`；大盘第 1 页两块 + 最慢 10 次查询表。
  界面上必须写「进程内（重启清零）」，且「放行数」与「被拦数」**并列**展示。
- **装置**：`tests/test_query_perf.py` 14 条 + 变异 Q1~Q11（逐条实测红、逐字节还原）。

---

## 2.5 平台能力批 1（通用平台补强）

**设计稿**：[`docs/archive/platform-capability-batch1-design.md`](archive/platform-capability-batch1-design.md)。
来源 = 对照交管大数据平台需求做的能力盘点：只补**换个行业也仍然需要**的通用面。
⛔ **不做行业专属**（GIS 一张图、信控治堵、执法审核等交付项）—— 这条口径记在**本条**，
⛔ 别去设计稿 §7 里找：那一节列的是「不做列级血缘、不做数仓分层、不自动识别分级」等技术取舍，
**没有**行业专属项。（旧文写的「见设计稿 §7」指向了不存在的内容，2026-10-25 订正。）

顺序 **1 → 2 → 3 → 4**（2 依赖 1 的资产标识，3 依赖 1 的台账，4 复用 NL2SQL 管线）。

### [x] 批 1-1 资产台账（`data_assets`）—— ✅ 2026-10-25 落地（提交 1169ec82）

- **表**：`models/catalog.py::DataAsset` + 迁移 `d9e8f7a6b5c4`（幂等守卫；create_all / 迁移两条腿同构，用例钉住索引名）。
  ⚠️ 原定 revision `a7b8c9d0e1f2` **已被占用** ⇒ 改 id 时先 `get_heads()` 验单 head。
- **存储层** `admin/asset_catalog.py`：三条护栏 —— ① 内省失败**不改台账**（⛔ 不标 missing）·
  ② UPSERT **不覆盖**人工字段（`description/owner/tags`；`display_name` 仅在原值为空时补）·
  ③ 表消失只标 `missing` **不删行**，`deprecated` 不被内省复活。
- 🔴 **两条写入路径共用 `asset_db_key()`**：单库类型（sqlite 等）台账 `db_name` 恒为空串 ——
  各算各的会把同一张表落成两行（唯一键是 `(tenant, ds, db, table)`，拦不住）。
- **接口** `admin/asset_routes.py`：`GET/PUT /api/v1/admin/catalog/assets[/{id}]` · `POST /catalog/sync`
  （逐源隔离失败，200 + `ok:false`；实例级数据源跳过并如实列出）。
- **入口**：数据地图弹层（`static/js/app.js` `ds-catalog-modal`）工具栏「同步资产」+ 表详情「资产登记」块。
- **装置**：`tests/test_asset_catalog.py` 20 条 + `tests/test_alembic_data_assets_migration.py` 4 条；
  ⚠️ API 用例必须**真的在用户库建 admin**（JWT 路径会校验"用户仍存在"）+ 钉死 `jwt_secret`。
- ⏳ **界面观感未验**（已登记验证债）。

### [x] 批 1-2 任务级血缘（`data_lineage_edges`）—— ✅ 2026-10-25 落地（提交 1169ec82；唯一键修复 df6e93d3）

- **表**：`models/catalog.py::DataLineageEdge` + 迁移 `e7c8d9f0a1b2`（幂等；两条腿同构，用例钉索引）。
- **存储/遍历** `admin/lineage.py`：`record_edge` 按唯一键幂等（重跑只刷时间、`run_id` 取最新）·
  `safe_record_edge` **永不抛** + 失败计数 · `mark_stale_for_missing_assets` 只改状态 ⛔ 不删边 ·
  `lineage_graph` 应用层 BFS（深度 ≤5、单层 ≤500，`truncated` 如实上报；⛔ 不用递归 CTE）。
- **写入接缝**（🔴 只在**真正写出成功**之后）：
  - 爬虫 `crawl/persist.py`：`crawl:<源 id>` → `asset:…<落地表>`；外部 sink（只写不查）**不记**；
    `task_id` = **采集源 id**（重跑不新增边），`run_id` = 本次 run。
  - 抽取 `extraction/engine_persist.py`：`saved > 0` 才记；`crawl:`（每个源）/ `file:`（每个文件）/
    `db_field`（`asset:…<源表>`）；`server_dir` 无稳定标识 ⇒ **不记**（⛔ 别编路径当 id）。
  - ⚠️ v1 已知边界：`db_field` 源走空间默认连接，没有数据源上下文时记成 `asset:space:…`，
    与台账里默认库的 `asset:<ds id>:…` **可能 join 不上**（不修复，登记为已知限制）。
- **接口**：`GET /api/v1/admin/catalog/assets/{id}/lineage?direction=up|down&depth=3`；
  同步端点返回里附带 `stale_edges`（`null` = 标记失败，⛔ 不是 0）。
- **入口**：数据地图弹层「资产登记」块下的「上游 / 下游」按钮（页内列表，标层级/截断/失效）。
- **装置**：`tests/test_lineage.py` 18 条（含两条**接缝**用例：落库成功留边 / 空产出零边）+
  `tests/test_alembic_data_lineage_migration.py` 4 条；受影响旧用例 708 条全绿。
- 🔴 **唯一键曾是「线上不存在」（10-25 修复，`df6e93d3`）**：原五列唯一索引在 MySQL/utf8mb4 下
  4736B > InnoDB 3072B ⇒ `ERROR 1071` **建不出来**；SQLite 不限制 ⇒ 测试全绿、线上静默缺索引。
  现改为 sha256 定长列 `ref_key` + 唯一键 `(tenant_id, ref_key)`；模型 / 迁移 `d2e3f4a5b6c8` /
  兜底腿 `ensure_lineage_ref_key` **三腿同构**。回填若遇重复身份 ⇒ 建索引前先查重复，
  有重复则**跳过并告警**（⛔ 不删行）。
- ⏳ **界面观感未验**（已登记验证债）。

### [x] 批 1-3 分类分级联动（只展示，不改行为）—— ✅ 2026-10-25 落地（提交 1169ec82）

- **存储**：独立 `data/{tenant}/level_policy.json`（`LevelPolicyStore`，⛔ 不塞 `masking.json`）。
- **出口**：`apply_with_report(..., role_level=)`；生产只有 `api/pipeline.py` 一处传
  `get_role_level(role)`。**不传 role_level = 老行为**（既有调用点/用例零改动）。
- **口径**：列名跨表合并取最严（出口没有表名）· 显式规则 > 分级 > 自动检测 ·
  分级不看值正则 · 兜底 `"***"` · 计数 `mask_by_level_total{level=}` 只按**真改过值的列**。
- **入口**：`mask-config-modal` 顶部四个下拉（`GET/POST /api/v1/masking/level-policy`）；
  同轮把「敏感未脱敏」统计改成**无保护**（无规则 ∧ 该级别无闸门）。
- **装置**：`tests/test_level_policy.py` 30 条 + `test_portal_templates_compile.py` 的界面红线
  （标签变更已同改）；10 处变异实测红。受影响旧用例 135 条全绿。
- ⏳ **界面观感未验**（已登记验证债）。
- 🔴 缺键 ⇒ 行为逐字节不变（与「租户能力门控缺键必须=开」方向**相反**）。

### [x] 批 1-4 指标服务 API（`POST /api/v1/metrics/query`）—— ✅ 2026-10-25 落地（提交 1169ec82；用量面 df6e93d3）

- **端点**：`api/routes_metrics.py`（`/api/v1/metrics`，挂 `require_module("nl2sql")`）。
  SQL 由 `Metric.expr/default_table/default_filter` 生成，字段名**两级白名单**
  （schema 列 + 表达式函数/关键字表），值走字面量转义（拒控制字符/反斜杠）。
- 🔴 **执行链一步不少**：`apply_rls`（执行前注入，被拒 ⇒ 403 且**不执行**）→
  `executor.execute_async`（内部 AST 只读校验 + **成本防护**）→ 出口
  `apply_with_report(role_level=...)`（含 1-3 的分级联动）。降级摘要如实回给调用方。
- **可见性**：`Metric.visible_to(role)`，不可见与不存在**共用 404**。
- **对外契约**：`utils/api_scopes.py`（`metrics:read` / `assets:read` / `query`，
  **空 = 全权**、未映射路径 fail-closed）+ `X-API-Key` 头 + `/openapi.json`
  的 `HTTPBearer` / `ApiKeyAuth`；`POST /admin/api-keys` 接受并校验 `scopes`。
- **装置**：`tests/test_metrics_api.py` 46 条（含真策略文件的 RLS 注入、出口脱敏、
  分级联动、作用域 fail-closed、OpenAPI 声明）；**13 处变异实测红**。受影响旧用例
  98 条全绿（api_key 四份 + module routes + level policy）。
- 🔴 **偏离设计稿一处**：`record_type="query"` 不存在且无 token 可记 ⇒ 计费口径改为
  **审计 + `metrics_query_total` 计数**（设计稿 §4.7 第 2 条）。
- ✅ **v1.1（10-25）：列表契约 + SDK 已落**（`GET /api/v1/metrics` + `api_key=` /
  `metrics.list()` / `metrics.query()`；52 + 7 条，**10 处变异实测红**）。设计稿 §4.8。
  - 🔴 列表**不下发** `expr` / `default_filter`（只给人话口径）；不可见 = **不出现**
    （⛔ 非 403 —— 那等于报出「还有哪些指标」）。
  - 🔴 `_PATH_RULES` 的 metrics 前缀**去掉了尾斜杠**，否则只授 `metrics:read` 的 key
    读列表会被判成「未映射路径」；`startswith` 同时覆盖 `/query`。
  - ✅ **「按 key 用量面」已于 10-25 落地**（`df6e93d3`，界面中文名见 `42faeeb1`）：
    API Key 管理页每行「近 7 天调用 / 失败」；作用域中文名由服务端 `_meta` 下发
    （前端 ⛔ 不抄对照表），`id` 仍是落库/鉴权/审计契约值。
  - ✅ **v1.2（10-25）：资源目录机器读面 + SDK 已落**（`GET /api/v1/assets` /
    `/assets/{id}` / `/assets/{id}/lineage` + `client.assets.list/get/lineage`；
    `tests/test_assets_api.py` 9 条 + `test_sdk_client.py` 3 条，**12 处变异实测红**）。
    拍板的岔路：**开新路径，只认 API Key**（人类 JWT 哪怕超管也 403），
    ⛔ 不是放宽 `/admin/catalog/*` 的角色门 —— 服务账号读目录不必被提权成 admin。
    - 🔴 **作用域三态各走各的**：人类 JWT → 403 且报错**指路**；API Key 未收窄（NULL）
      → 放行（「空 = 全权」的既有语义）；收窄但缺 `assets:read` → 403
      **且 detail 点名缺哪个 scope**（⛔ 不能只判状态码：删掉 `_PATH_RULES` 那行**照样 403**，
      变成「未映射路径」，只有那句话不同）。
    - 🔴 `_PATH_RULES` 前缀**不带尾斜杠**（与 metrics 那次同一个坑）；同一行覆盖
      集合 / 明细 / 血缘三条。路由归 `NON_MODULE_ROUTES`（治理元数据不隶属任何模块）。
    - 🔴 实现**共用** `admin/asset_catalog.py` + `admin/lineage.py`；⛔ 别复制查询逻辑，
      否则「消失的表只标 missing 不删行」这类护栏会静默分叉。
  - ✅ **① 结果缓存（2026-10-29 落地）**：`utils/metric_result_cache.py` + `POST /metrics/query`
    里"SQL 生成之后、RLS 注入之前"那一跳。
    - 🔴 键 = **租户 × 用户 × 角色 × 数据源 × 原始 SQL × 四份策略内容指纹**
      （RLS / 列级权限 / 脱敏规则 / 分级含分级策略）。`sql` 表达"取什么"（口径 / 维度 /
      过滤 / 时间范围 / limit 全在里面），指纹表达"注入什么"。
    - 🔴 **两条失效路径**：① 策略或口径变 ⇒ 指纹或 SQL 变 ⇒ 换键（⛔ 不是"启动算一次"）；
      ② TTL 60s —— 这是"最多看到多旧的数"的唯一界。
    - 🔴 指纹**算不出来** ⇒ 每次不同的串（等价禁用缓存）。方向是**多执行一次**，
      ⛔ 不是拿旧结果凑（那会把策略损坏静默成"查询成功"）。
    - 🔴 命中**照样**写审计（detail 带「缓存命中」）与记账（新状态 `cache_hit`，算成功）；
      失败（成本防护 / 403）⛔ 不缓存；行数 > 5000 ⛔ 不进缓存。
    - 装置：`tests/test_metrics_result_cache.py` 14 条 / 变异 **C1~C12 逐条实测红**；
      `tests/conftest.py` 加了一条 autouse 的清缓存 fixture（进程级缓存不隔离 ⇒ 跨用例串行）。
    - 🔴 **顺带修了 HEAD 上一处真缺陷**：`tests/test_metrics_api.py` 里
      `test_rls_blocked_before_execution` 的 `def` 行**丢了**（第二个用例整段落进了
      `test_real_rls_injects_predicate` 的函数体，于是它**一直只算一个用例**、后半段靠
      前一次的残留状态跑）。已补回 `def`，用例数 49 → 50。

- ⚠️ **本文件原来的 13 处变异是手工跑的、没有 `MUTATIONS` 表**；新增 6 条已入表。
  下次动 `routes_metrics.py` 别把那 13 条当成已有装置。
- 🔴 **同轮修了一处既有红**：`/api/v1/column-annotations`、`/api/v1/rls` 未登记进
  `NON_MODULE_ROUTES`，`test_module_routes_coverage` 在 HEAD 上就红。

### [x] 批 1-5 采样数据治理收口（1–1.5 人日）—— ✅ 2026-10-25 落地（提交 1169ec82；18 条 / 变异 9/9）

📐 `docs/archive/preview-sample-governance-design.md`（2026-10-25）

- 🔴🔴 **`/schema/preview` 三条治理全绕**：RLS / 出口脱敏 / 成本闸，一条都没走
  （采样 SQL 在 `db/connector.py` 内部拼并直连，不在执行链上）。
  RLS 设计稿 §8 只登记了「RLS 未覆盖」，实际**脱敏也未覆盖**。
- 🔴🔴 **采样缓存不能跨用户复用**：`_sample_cache` 键只有表名（`connector.py:150`），
  而连接器是空间级单例（`api/deps.py:127-133`）⇒ 「注入 RLS + 复用旧缓存」会让
  A 的行喂给 B，**看着对、实际越权**。修法 = 新 helper **不用**共享缓存。
- 🔴 **同一份采样还有第三个消费方**：`schema/retriever.py:396/398` → 提示词
  （默认每表 2 行，`config.py:119`）。治法有三选一，**需拍板**（设计稿 §6 建议 (a)）。
- 落点：新 `utils/sample_rows.py::fetch_sample`（拼 SQL → `apply_rls` → `executor`
  → `apply_with_report`），改 `routes_query.py:428/440` 与 `agent/tools.py:593/596`；
  ⛔ `db/connector.py` 一个字不改（连接层不许依赖策略层）。
- 装置：`tests/test_sample_governance.py` 8 条 + 8 变异（含「执行的是注入后的 SQL」）。
- ⚠️ **`assets:read` 那条不是漏洞**：`/admin/catalog/*` 走 `_require_admin`，
  scope 只收窄不放宽 ⇒ 只为「让 scope 有用」放宽角色门是反模式。**结论：不改代码，只补文档。**
  - ✅ **10-25 续**：这条结论**仍然成立**（管理端点的角色门一个字没动）。
    机器凭据的那条读路径是**新开的** `/api/v1/assets/*`，见上面批 1-4 v1.2。
- 📌 **待确认（写成结论，别当待修）**：`/schema/preview` 与 `/schema/profile` 都没有
  `require_permission`（整个 `routes_query.py` 只有 `:1423` 一处）⇒ 任何已认证用户
  可内省任意表结构。可能**本来就是设计**（viewer 要能看表结构）；补齐前先确认，
  否则会误加一道门把前端打成 403。
- ✅ **已落**：新 `utils/sample_rows.py::fetch_sample`（`execute_async` 不阻塞循环）；
  `routes_query.py` 两个采样点与 `agent/tools.py::_schema_preview` 全部改走它；
  `db/connector.py` **一个字未改**。脱敏失败 **fail-closed**（不给行）；
  端点响应新增 `sample_error` / `rls_applied`（让「采样失败」≠「这张表没数据」）。
  用例 `tests/test_sample_governance.py` **18 条** + `test_schema_retriever.py` 1 条 /
  **变异 9/9 实测红**；
  受影响旧用例 `test_agent_tools.py`(63) + `test_rls_api.py` + `test_multi_db_schema.py`(45) 全绿。
- ✅ **提示词那条也已收口**（设计稿 §6 取 (a)）：`utils/sample_rows.py::rls_restricts_samples`
  ⇒ 有策略覆盖该数据源时，`schema/retriever.py::retrieve_prompt` **不带样例行**
  （规则按 `datasource` 维度判，⛔ 不一刀切；策略读不出来 = 按有策略处理）。
  前端表预览空态已区分「样例加载失败」与「表为空」（📌 观感未验 = 261）。

### [x] 批 1-6 列级权限（角色化列可见性）—— ✅ 批 A + 批 B 均已落地（2026-10-25，提交 1169ec82）

📐 `docs/archive/column-acl-design.md`（2026-10-25）· ✅ 批 A：`utils/column_acl.py` +
13 个读面接线 · ✅ 批 B：`api/routes_column_acl.py` + 数据地图 UI。
`tests/test_column_acl.py` 共 **30 条 / 23 变异全红**（批 A 15 + 批 B 8）。

- ✅ **已拍板**：只用「角色名白名单」（不做 `min_role_level`）；批 A/B 分开交付。
- ✅ **批 A 已接**：提示词检索 + 管线降级 DDL + 校验白名单 + 语义缓存命中复验 +
  语义上下文（指标/术语/关联）+ few-shot + `/schema` + `/schema/preview`
  （采样改成**只选可见列**）+ `/schema/profile`（拼聚合 SQL 前裁）+ meta 摘要 +
  agent `schema_describe` / `schema_preview` + NL2SQL 出口 + `/execute` +
  `/execute-curated` + 指标列表/查询（依赖隐藏列 ⇒ 404）。
- ✅ **批 B 已做**：`GET/PUT /api/v1/column-acl`（已登记 `NON_MODULE_ROUTES`；
  GET 损坏回 200 + 原因、PUT 整份覆盖写且缺键 400、坏策略不落盘、写审计）+
  数据地图 UI（每列「编辑」里的**可见角色**多选 = 主入口；工具栏「列权限」规则总览
  含启停、删除、导入/导出 = 次入口）。**损坏配置现在可由 PUT 恢复**。
  🔴 UI 只改「当前数据源 + 当前库」这一层规则；平台级/其他来源的同列规则只提示
  （实际可见 = 并集），⛔ 不吞改。
- ⚠️ 管理接口**拒绝 `allow_roles=[]`**（多半是前端漏传）；读写侧手写文件里的 `[]`
  仍然是「谁都不给」（批 A C11），两者刻意不同，见 `routes_column_acl.py` docstring。
- ⚠️ 本轮未接：`/schema/index` 的向量索引仍含全部列（输出面已裁，检索面未裁）。

- 🔴🔴 **列 ACL ≠ 脱敏**：脱敏是值变形、列还在；列 ACL 是**列消失**。
  顺序固定：**先裁列 → 再脱敏**。⛔ 不共 `masking.json`（`rls-design.md:50` 已预警撞车）。
- 🔴🔴 **绝不能原地改连接器缓存的 `TableInfo`**：连接器是空间级单例（`api/deps.py:127-133`），
  原地删列会把 A 角色的裁剪结果喂给 B —— 与批 1-5 `_sample_cache` 同一形态的坑。
  `filter_table_info()` 一律返回**新对象**。
- 🔴 **裁在提示词之前**：模型看得见的列 = 它能写的列；出口再裁只挡值、不挡「列存在」。
- 🔴 **缺键 = 不变**；**配置损坏 = fail-closed**（503 + 原因，`PUT` 是恢复路径）；
  **`allow_roles=[]` = 谁都不给**（⚠️ 与 `Metric.visible_roles` 空=所有人**方向相反**）；
  多条命中取**并集**（允许取宽、脱敏取严）。
- 🔴 **语义缓存命中要过列可见性**（SQL 按问题缓存、跨角色共享）⇒ 引用隐藏列 = 当未命中。
- 覆盖 13 个读面：提示词 / 语义上下文（`resolver.py:149` 直接拼 `metric.expr`）/
  few-shot / `/schema` / `/schema/preview` / `/schema/profile` / meta 摘要 /
  agent `schema_describe` + `schema_preview` / NL2SQL 结果 / `/execute` / 指标 / 缓存。
- 建议拆两批：**批 A**（helper + 读面 + 装置，4–6 人日，JSON 配置即可用）→
  **批 B**（端点 + 数据地图列编辑 UI，1.5–2.5 人日）。
- ✅ **已拍板并落地**：① 走**角色名白名单**（`allow_roles`，不做 `min_role_level`）；
  ② 批 A/B **分开交付**（批 1-6 已落，A+B 全量）。见 memory `column-acl-design`。

---

### [x] 批 1-7 操作审计「板块 + 配色」扩容（2026-10-25）—— ✅ 已落（提交 `664ead2e`）

用户中心 → 操作审计。原先 7 个板块、颜色是纯手工字典 ⇒ 新功能上线后动作
**一律落「其他」并渲染成灰**，看着像分类失败。本批：

- 板块 **7 → 11**：新增 **数据采集 / 智能调度 / 数据治理 / 告警与通知**；
  `CATEGORY_ORDER` 与前端 `user.html:categoryOrder` 同序（手工同步，改一处要改两处）。
- 颜色改**三级回落**：单动作色 > 板块底色（`CATEGORY_COLORS`）> `_UNKNOWN_COLOR`。
  🔴 关键动作仍单独配色（删除偏红 / 审批通过偏绿），**板块色只兜底**。
- 动作映射补齐：智能调度从「数据查询」拆出；告警动作从「智能提取」拆到独立板块；
  爬虫约 55 个动作归「数据采集」；治理/评估动作归「数据治理」。
- 🔴 **`action_types()` 改按当前空间统计**（原固定读单例 `default` ⇒ 其他空间
  管理员的筛选清单静默缺项）。
- 补关键写操作审计：资产 PUT / 同步（一条汇总，⛔ 不逐表）、评估用例增删改 /
  发起回放 / 抽验 / 采纳 / 拒绝。
- ⚠️ **附件上传/下载/删除刻意不记审计**：`routes_agent.py` 的 docstring 已写明
  「文件级增删会淹掉审计表」，知识库文档删除同样不记 —— 沿用该设计，⛔ 不要当遗漏补。
- **界面**：列表改为**内滚**（页标题 + 工具条固定、表头吸顶），页面底部留 14px；
  「快捷时间 + 日期」重做成一条工具条（分段控件 + 日期区间 + 右侧操作），
  ⛔ 面板根 div 不能加 class（切片试的 `_PANEL_START` 是逐字匹配）。
- 装置：`tests/test_audit_taxonomy.py`（18 条 + 变异 T1~T4 全红）；受影响的
  asset/eval/governance/portal 用例共 221 条全绿。
- 📌 观感债 **#262**（板块顺序 / 徽章配色 / 深浅主题），⛔ 未验不说已验。

### [x] 批 1-8 平台配置 tab（提示词灰度搬家）（2026-10-25）—— ✅ 已落（提交 `b4ac57f7`）

用户指出「提示词灰度放在空间管理里不太合适」⇒ 新建 **用户管理 → 平台配置**（`tab==='config'`，
仅超管）。定位：**平台级、跨空间**的发布/开关都归这屏；空间管理只留租户 CRUD。

- 灰度卡片**整块**从空间管理移入平台配置（DOM 结构与交互不变，只换容器）。
- 🔴 为什么搬：灰度对象是**内置模板**，试点空间只是候选正文的**白名单** ——
  它不是某个空间的属性；混在租户 CRUD 屏里会让人误读。
- 接线：`qtab` 白名单 + `isSuperAdmin` 门、mount 分支、`watch: tab`、新增 `loadConfig()`
  （拉 `/admin/tenants` 供勾选 + `loadGray()`）；`loadSpaces()` **不再**调 `loadGray()`
  （空间页失败不该拖住/污染灰度卡）。
- 同步改口径注释：`prompt_gray_routes.py` 模块头、`user.html` 的页内反馈/自动消失注释。
- 装置：`tests/test_portal_templates_compile.py` 65 条全绿（新面板被切片自动覆盖）。
- 📌 观感债 **#263**；⛔ 未验不说已验。

---

### [x] 全局大屏（全模块）批 1 —— ✅ 已落（2026-10-25，提交 `101f3155` / `v0.189.0`）

独立投屏页 `/bigscreen`（空间管理员看本空间）+ 单 BFF `GET /api/v1/stats/bigscreen`。

- [x] 后端：六块扇出（问答 / 采集 / 提取 / 智能体 / 成本 / 通知），块级 `ok|disabled|error`，
      `asyncio.to_thread` + `gather(return_exceptions=True)`，15s **租户级**缓存，`fresh=true` 绕过。
- [x] 口径：⛔ 不新造 —— 提取统计抽成 `extraction_stats_overview`，`/stats/overview` 与 BFF 共用。
- [x] 前端：六张 KPI 卡 + 四面板（问答 7 日折线 / 采集 7 日柱 / 成本按模块 / 最近通知），
      30s 自动刷新（隐藏标签页跳过）、手动 fresh 刷新、全屏、块级降级文案。
      🔴 `disabled` / `error` 一律显示 `—` + 原因，**数字 0 只由 `ok` 给**。
- [x] 接线：`main.py::_PAGES` + `middleware/tenant.py::_PUBLIC_EXACT`；
      左栏（admin / super_admin 门）+ 监控大盘右上「全局大屏 →」。
- [x] 装置：`tests/test_bigscreen_stats.py`（6 条 / 变异 5/5 红）+ 模板切片真编（M18 红）。
- [ ] 🔴 **浏览器验收**：已登记 [[pending-browser-verification]] #273，⛔ 别写成已验。

### [x] 全局大屏（全模块）批 2 —— ✅ 已落（2026-10-25，提交 `101f3155` / `v0.189.0`）

- [x] 后端新增四块：`assets`（资产台账）、`audit`（今日操作）、`datasource`（数据源心跳）、
      `quality`（问答正确率）。共 **10 块**。质量块**挂在 `nl2sql` 模块门下**（模块没开就一起降级），
      且 `quality_summary` 的 `available=False` 翻成块级 `disabled`（⛔ 不能回 0%）。
- [x] 前端：KPI 卡 6 → **10 张**（5 列 × 2 行），面板 4 → **6 个**（新增「问答正确率·最近批次」
      「今日操作·按板块」）；8 张卡带右上 `→` 深链（资产 / 数据源**刻意不给**：入口是弹层，无稳定 URL）。
- [x] 新增真实数据用例 `test_资产与审计只聚本租户`（喂 DataAsset / AuditLogEntry 真行 + 清理），
      补 M7/M8 两条租户过滤变异；M2 的锚点因新增同形 `"status": "disabled"` 改为带 `detail` 行以保唯一。
- [x] 装置：`tests/test_bigscreen_stats.py` **8 条 / 变异 8 条**（M1~M8 逐条 `--only` 实测红）；
      模板切片/`_html_exprs` 闸门 66 条全绿；`test_module_routes_coverage.py` 13 条全绿。
- [ ] 🔴 **浏览器验收**：已登记 [[pending-browser-verification]] **#274**，⛔ 别写成已验。

### [x] 全局大屏（全模块）批 3 —— ✅ 已落（2026-10-25，提交 `101f3155` / `v0.189.0`）

- [x] 后端新增 `semantic` 块（语义层规模 + **累计**命中），共 **11 块**；与 `quality` 一样挂在
      `nl2sql` 模块门下。🔴 必须 `ensure_loaded()` —— `SemanticStore` 懒加载，漏了就是永远
      「指标 0」且**零报错**。
- [x] 前端卡 10 → **11 张**，拆成两行：业务模块 **6 列**（问答 / 正确率 / 采集 / 提取 / 智能体 / 成本）
      + 治理与运行 **5 列**（语义层 / 资产 / 数据源 / 操作 / 通知）。
      ⚠️ 媒体查询里必须同时写 `.kpis.modules`（两个类的特异性否则压住 `.kpis`）。
- [x] 语义层入口在 SPA 里是**弹层**（`App.semanticOpen`）⇒ 与资产 / 数据源一样**不给深链**；
      带 `→` 的仍是 8 张。
- [x] 装置：`test_语义块规模与累计命中`（喂真 `SemanticMetric` 行 + 真统计文件；`Settings.project_root`
      是只读 property ⇒ 替换**本模块的 `settings` 引用**而不是 setattr）+ M9 实测红。
      `tests/test_bigscreen_stats.py` **9 条 / 变异 9 条**。
- [ ] 🔴 **浏览器验收**：已登记 [[pending-browser-verification]] **#275**。

### [x] 全局大屏（全模块）批 4 —— ✅ 已落（2026-10-25，提交 `101f3155` / `v0.189.0`）

- [x] 面板 6 → **8 个**（4 列 × 2 行）：新增「语义命中 · Top 指标（累计次数）」
      与「资产治理 · 缺项（条）」。
- [x] 后端：`_bs_semantic` 补 `top`（名字从同一份 store 取，**累计**、只取前 8）；
      新增 `_bs_governance` 块（缺责任人 / 缺描述 / 已下线 / 已失联），共 **12 块**。
      🔴 缺项数用 `total - 已填数`，⛔ 不用 `== ""` 直接数 —— 历史行可能是 NULL，
      否则与资产卡的 `owner_rate` 长期对不上。
- [x] 装置：`test_资产审计与治理只聚本租户` 扩治理断言 + 语义 top 断言；
      **变异 10 条**（新增 M10 治理去租户过滤，实测红）。
- [ ] 🔴 **浏览器验收**：已登记 [[pending-browser-verification]] **#276**。

### [x] 全局大屏（全模块）批 5 —— ✅ 已落（2026-10-25，提交 `101f3155` / `v0.189.0`）

- [x] 面板 8 → **10 个**（4 列 × 3 行）：新增「提取任务 · 状态分布（个）」
      与「智能体未完成原因 · 近 24h（轮）」。两行业务量 / 能力与治理之后，第三行
      「今日操作」「最近通知」各横跨两列（`.panel.wide`）。
      🔴 窄屏单列时必须把 `grid-column` 还原成 `auto`，否则 `span 2` 会在单列网格里
      造出第二列、整页横向溢出。
- [x] 后端：`_bs_agent` 补 `tools` 与 `reasons`（`overview(unfinished_reasons)` 的原文
      前 6 条，**原样转发**、⛔ 不重新分类）。提取面板复用既有块，后端零改动。
- [x] 前端：两块面板各带一行**脚注**（`.pn-note`）——「今日新增 / 定时任务 / 今日处理」
      与「未完成 N 轮 / 工具调用 / 失败率」；块非 ok 或确实没有数据时脚注不出现。
      提取的「其他」柱 = 总数 − 三种已知状态（按差算，提取模块以后加状态不用改前端）。
      智能体空态分两句：有轮次但都完成 / 近 24h 根本没有轮次。
- [x] 装置：`test_智能体块转发未完成原因且只聚本租户`（喂真 `AgentTurn` 行 + 清理），
      M11 去掉租户过滤 / M12 原因置空 —— 均实测红；`tests/test_bigscreen_stats.py`
      **10 条 / 变异 12 条**；模板切片 66 条全绿；内联 `setup()` `node --check` 通过。
- [ ] 🔴 **浏览器验收**：已登记 [[pending-browser-verification]] **#277**。

### [x] 全局大屏（全模块）批 6 —— ✅ 已落（2026-10-25，提交 `101f3155` / `v0.189.0`）

- [x] **投屏轮播**（纯前端，后端零改动）：10 块按 5 块一页分成「业务」与「治理与运行」，
      开启后一次只显示一页（3 块并排 + 2 块横跨），每块约为静态模式的 1.5 倍高；
      自动翻页，页头显示「轮播 · 业务 Ns」。
- [x] **每页时长可配**（2026-10-25 用户要求：默认 **15s** 且可调）：
      页头轮播开启后出现「每页 [5/10/15/20/30/60 秒]」选择器，改档**当场**按新时长重新计时；
      选择存本机 `localStorage`（`octoever.bigscreen.rotateSeconds`，读时校验档位合法、
      存储不可用/被清掉一律回落 15s）。🔴 倒计时读 `rotateSeconds`，⛔ 别再写回常量。
- [x] 🔴 **默认开**（2026-10-25 用户拍板；此前默认关）：投屏场景下一屏只放 5 块、
      字图更大；取消勾选 ⇒ 两页都显示，布局与批 5 逐字一致（静态查看用）。
      ⛔ **别擅自改回默认关** —— 这是用户明确要的默认值。
- [x] 🔴 **隐藏页的 ECharts 容器宽高为 0** ⇒ 换页/开关轮播后必须
      `nextTick → renderCharts + resize`，只 `setOption` 会留一片 0×0 的空白画布。
      默认开之后**每次加载**都有一整页藏着 ⇒ `chart()` 对 `offsetParent === null`
      的容器**先不 init**（否则 console 每次刷 0 宽警告），等那页显示出来再由 `redraw()` 建。
- [x] 🔴 轮播与「自动刷新」是**两个独立开关**：`tick()` 先翻页、再判 `auto`，
      ⛔ 别把翻页塞进 `if (!auto.value) return;` 下面；`document.hidden` 时两者都暂停。
- [x] 窄屏（≤1180px）轮播 ⇒ 单列 5 行（⛔ 不是 10 行空轨道）。CT：模板切片真编 66 条 +
      内联 `setup()` `node --check` 通过。
- [x] 接线自证：`test_全局大屏的挂载片编得过` 里加 4 条字面断言（选择器绑对名字 /
      档位表有来源 / 默认常量 10 / 档位表已 return），配 **M19**（绑到不存在的名字 ⇒ 实测红）。
      ⚠️ 这只是「接线没断」，**不是**行为验收。
- [ ] 🔴 **浏览器验收**：已登记 [[pending-browser-verification]] **#278**（轮播本体）与
      **#280**（时长可配 + 持久化，纯前端 ⇒ 无行为级 pytest 判据）。

### [x] 全局大屏（全模块）批 7 —— ✅ 已落（2026-10-25，提交 `101f3155` / `v0.189.0`）

**受众拍板 = 开放给空间内登录用户**（用户 2026-10-25 选择，备选是「保持仅管理员」）。

- [x] 数据面去掉整屏 admin 门：登录用户都能进；**成本 / 操作审计 / 通知**三块
      对 `role ∉ {admin, super_admin}` 回块级 `denied` + 「仅管理员可查看：xxx」，
      🔴 **不取数、不带 `data`** —— 给了空对象前端就会画成「今天 0 元 / 0 条操作」。
      其余 9 块（含质量 / 语义）照常可见。匿名仍是 401。
- [x] 🔴🔴 **缓存键必须带角色**：`(tenant_id, is_admin)`。只按租户会在「普通用户先打开、
      管理员 15s 内再打开」时把 denied 漏给管理员 —— 权限没越界，但功能看起来坏了。
- [x] 前端入口**去掉角色门**：左栏屏幕图标（`Icons.monitor`，同日从 `chart` 换掉 ——
      那是监控大盘的图标）+ 监控大盘右上「全局大屏 →」两处都改；
      `dashboard.html` 的 `isAdmin` 别名随之删除（`canAnnotate` 仍给标注队列用）。
      前端块级文案早已支持 `denied`（`STATUS_TEXT.denied = '无权查看'`，优先显示 `detail`）。
- [x] 装置：原 `test_只有管理员能看_普通角色一律403` 重写为 `test_普通角色能看大屏但三块_denied`
      （三种非管理员角色 × 三块 denied + 其余 9 块 ok + 匿名 401 + 用会炸的桩证明**没取数**）；
      新增 `test_缓存按角色分开_普通用户的结果不会漏给管理员`。
      `tests/test_bigscreen_stats.py` **11 条 / 变异 14 条**（M1 锚点改到 `cache_key`，
      新增 M13 缓存键丢角色 / M14 无权块回 ok —— 三条 `--only` 实测红）。
- [ ] 🔴 **浏览器验收**：已登记 [[pending-browser-verification]] **#279**。#273 ① 的
      「普通角色两处看不到」已被本批推翻，已在该条就地标注。

### [x] 数据资产大屏（资产治理视图）—— ✅ 已落（2026-10-25，未提交）

定位：**同一个页面壳的第二个视图**，不是新页面 —— `main.py::_PAGES` /
`middleware/tenant.py::_PUBLIC_EXACT` 那两个页面壳登记点**一处都不用加**（漏一处就是
匿名 401 白屏）。投屏链接：`/bigscreen?view=assets`；页头「运行 / 资产治理」切换。

- [x] 数据面：`GET /api/v1/stats/assetscreen`，**9 块**（`assets` / `governance` /
      `datasource` / `semantic` / `levels` / `annotations` / `lineage` / `access` / `growth`），
      块级四态与全局大屏同纪律。`/api/v1/stats` 已在 `NON_MODULE_ROUTES` 段边界内 ⇒ 无需改分类表。
- [x] 口径：资产 / 治理缺项 / 数据源 / 语义四块**直接复用** `stats_bigscreen` 的同一批函数；
      其余五块只数已有 store / 台账行，⛔ 不新造业务口径。
- [x] 🔴 **未分级 ≠ 公开**：分级块只报**已分级**计数（`get_levels()` 已滤空级），
      ⛔ 不拿「总列数 − 已分级」凑「未分级」——那需要一份列清单（内省结果）。
- [x] 🔴 **列级策略损坏 ⇒ 整块 `error`**（`load_policy` 抛错），不是「0 条规则」；
      血缘 `stale`（上游已消失）**不删边**、单独计数，脚注里并列。
- [x] 前端：6 张卡 + 6 个面板（3 列 × 2 行；窄屏单列 6 行）。**轮播只属于运行视图**
      （`?view=assets` 一页放得下，页头不显示轮播/每页秒数控件）。
- [x] 🔴 切视图的请求竞态：`load()` 加**请求序号**，换视图可抢占在途请求；
      迟到的旧视图响应一律丢弃（否则资产屏会闪一下运行屏的数字）。URL **不随切换改写**
      （投屏机上误点一下不该把默认视图永久改掉）。
- [x] 装置：`tests/test_assetscreen_stats.py` **8 条 / 变异 8 条（MA1~MA8 逐条实测红、逐字节还原）**；
      `test_全局大屏的挂载片编得过` 加 3 条接线自证 + **M20 实测红**；模板真编 + `node --check` 通过；
      受影响四份判据合并 99 passed。
- [ ] 🔴 **浏览器验收**：已登记 [[pending-browser-verification]] **#292**，⛔ 别写成已验。

### [x] 血缘影响面（删除 / 停用前的决策点）—— ✅ 已落（2026-10-25，未提交）

起因：盘点后确认血缘此前**只有读面、零决策点** —— 图能查，但没有任何动作因为这张图改变。
用户当场确认「会」碰到「这张表能不能停 / 这个库能不能删」，于是补这一处接缝。

- [x] 后端：`admin/lineage.py::lineage_impact(tenant_id)` —— 按数据源聚合
      `out_edges/out_tables`（删了断下游）+ `in_edges/in_tables`（删了断生产）+ `tasks` + `stale`。
- [x] 端点：`GET /api/v1/admin/catalog/impact`（`asset_routes.py`，`asyncio.to_thread`）。
- [x] 🔴 **口径三条**：① `crawl:` / `file:` 不归属数据源，但**作为对端要数**（删表后那份文件没人生产）；
      ② 两端同属一个库（库内派生）两侧都计、`stale` 只计一次；③ 查询按 `tenant_id` 先过滤。
- [x] 前端两处入口：数据源管理 → **删除按钮武装态**旁边显示「下游 N 条边 · 涉及 k 个作业」；
      资产详情 → 状态改「停用」自动展开既有「下游」面板 + 编辑区琥珀提示。
- [x] 🔴 **不拦删除**：接口失败只如实说「影响面查询失败（不阻断删除）」；
      **空结果写成「没有已登记的血缘（≠ 无人使用）」**，⛔ 不渲染成「无影响」。
- [x] 装置：`tests/test_lineage_impact.py` **5 条 / 变异 MI1~MI3 逐条实测红、逐字节还原**；
      `tests/test_lineage.py` 合并 24 passed；`test_portal_templates_compile.py` 67 passed。
- [ ] 🔴 **浏览器验收**：已登记 [[pending-browser-verification]] **#293**，⛔ 别写成已验。

### [x] 落库目标数据库可选（多库）+ 落库失败提示分档 —— ✅ 已落（2026-10-25，未提交）

两件用户当场报的事，同一个入口：**提取落库**。

**① 「❌ 落库失败 / 未保存任何数据，可能已全部落库或不满足落库条件」** —— 功能没坏，是提示在撒谎。
抽样的 `mode="all"` 让每条结果都是 `pending_review`，而后端**只落 `status==="success"`**；
`batchSaveToDb` 走 `unsaved.length===0` 分支时把一句数组警告塞进 `showSaveResult`，
`errMsg` 为空 ⇒ 落到那句写死的话上。三种完全不同的原因（待审校 / 已落库 / 提取失败）糊成一句。

- [x] `showSaveResult` 分档：`fail>0` → 「N 条提取失败」；有警告 → 首条 + 条数；
      `skipped>0` → 「已在目标表中（要更新请用覆盖已有）」；**真判不了才回落原话**。
- [x] `batchSaveToDb` 的 `unsaved.length===0` 分支逐类点名（已落库 / 待人工确认 · 去「数据审校」 / 提取未成功）。
- [x] 🔴 **顺手修一个真缺陷**：原来无论 `ok` 是几都把 `unsaved` 全部标成 `saved_to_db=true`
      ⇒ `ok===0` 时界面显示「已落库」、重选也再落不了。现在只在 `ok>0` 时标。
- [x] 🔴 **`21:44:49 [SUCCESS] 落库完成: 0 条` 是谎报**（实测任务 `4e372e67cfbc`：4 条结果 2 成功，
      两条的 `source_ref` 早在 `extract_result_20261025` 里，冲突策略=跳过已有 ⇒ 写 0 条）。
      `engine.py` 的收尾日志改成：`saved>0` 才 SUCCESS；`saved==0` ⇒ **WARN + 说清为什么**
      （跳过已有 / 写库报错见上方 WARN），并给出「改覆盖已有再跑」的动作。
- [x] 🔴 **`ok===0` 时优先用后端 `detail`**（「3 条已落库」「1 条待确认」），拿不到才回落到
      「目标表里已有这些条目（冲突策略=跳过已有）」；标题 `❌ 落库失败` → `⚠️ 未写入任何数据`
      （这一档里**一条都没失败**，写「失败」是误报，还会把人往「覆盖重试」上白引一趟）。
- [x] 🔴 **落库表名只有一个**（用户当场问）—— 根因不是"只有一个名可选"，而是 `target_table` **留空 ⇒
      `extract_result_{YYYYMMDD}` 由当天所有任务共用**（`_result_table_name` 第三档；不能用 `task_id`：
      定时/联动每次运行都是新 id）。⇒ 同 `source_ref` 先到先得、不同任务的字段合并进同一张表。
      **建完还改不了**（详情里只有一行只读的「自动落库: xxx」）。
- [x] 表名加**本任务标记**（用户拍板「后面再随机加个 id」）：
      `extract_result_{YYYYMMDD}_{6 位}`，**每个任务一张、每天一张**。
      - 标记来自**请求指纹**（`md5(dedupe_key)[:6]`），⛔ 不是 `random`：同一次提交重发必须拿到同一个名字；
        且**在 `dedupe_key_for` 之后**才写进 `exec_settings` —— 掺进指纹就等于次次新键、**幂等当场失效**。
      - 定时/联动子任务整块复制父任务 `exec_settings` ⇒ 名字跨运行稳定（⛔ 不会每跑一次建一张）。
      - **老任务（无标记）行为逐字节不变**，继续落当天那张共用表。
      - 🔴 `retention._AUTO_TABLE_RE` 同步放开后缀，否则带标记的表**永不回收**、一天一天堆下去。
      - 🔴 `POST /tasks/{id}/save` 返回的 `table` 改调 `_result_table_name`（原来自拼今天日期 ⇒ 报错表名）。
- [x] 「落库: xxx」浮层里**可改目标表名**（PUT `exec_settings`，失败回滚、不自动关浮层）；
      详情与向导都显示**解析后的真实表名**。
- [x] 装置：新增 3 条用例（自动表名/派生标记+重发不换名/填了表名不派生 + 保留期回收带标记表），
      变异 **MA1/MA2/MA3 逐条实测红**；受影响 5 份 **89 passed**、本文件+保留期 **23 passed**。
- [ ] 🔴 浏览器验收登记 **#297**；⚠️ **已建的老任务不会自动获得标记**（要新的名字得重建任务或手填表名）。

**② 「有多个数据库，提取里只能选到默认的」** —— 后端早就支持 `exec_settings.datasource_id`，
缺的是「一个 analyst 能读的下拉」和「前端能选」。

- [x] 后端 `GET /api/v1/extraction/datasources`（`routes_extraction_task.py`，`analyst` 起步）：
      只回 `id/name/db_type/db_name/is_generated`，⛔ **不回 host/user/pass**；
      伪数据源 `__generated__` 不进列表（前端自己作为一项「生成数据专用库（首次使用时创建）」）；
      `generated_datasource_id(create=False)` ⇒ **点开下拉不建库**。
- [x] 🔴 写入口闸门 `_validate_target_datasource`（`POST /tasks` + `PUT /tasks/{id}`）：
      具体 id 查不到 ⇒ **400 且点名**。不挡的话只在**结果要落库时**才 `get_connector` 失败
      （症状=「N 条提取完成但一条没落库」）；数据源 store 按租户取 ⇒ 顺带挡住跨租户 id。
      空串（自动）与哨兵（迟建）放行。
- [x] 前端 `TasksView.vue`：新建向导「数据落库」卡顶部「落库数据库」（**联动/非联动两支共用**：
      自动 / 生成数据专用库 / 各数据源）；详情面板加同款下拉 + `setTargetDatasource`
      （PUT `exec_settings`，**失败回滚下拉**——不回滚就成了「界面显示切了、实际没切」）。
      联动任务的提示如实写：选落地表所在库**之外**的库 ⇒ **总表视图会被跳过**（同库才能 JOIN），写入照常。
- [x] 装置：`tests/test_extraction_target_datasource.py` **8 条 / 变异 ME1~ME3 逐条实测红、逐字节还原**；
      受影响 `test_extraction_put_whitelist.py` + `test_extraction.py` + `test_extraction_hardening.py`
      合并 **68 passed**；`npm run build` 通过、产物已入库。
**③ 「第一步选数据源类型为数据库字段时只有默认库」** —— 真正被问的是**读取源**（不是落库目标）。
后端 `/api/v1/schema` 与 `/api/v1/schema/preview/{table}` **早就支持** `datasource_id`，缺的只是前端没传。

- [x] 前端 `TasksView.vue` 第一步（`db_field`）新增「源数据库」下拉：`空间默认库（与改动前一致）` +
      本空间每个真实数据源（**含已存在的生成库**，它是真连接）；换库 ⇒ 表名/字段/预览**全部作废**并重拉 schema
      （⚠️ 不清空会拿旧表名去新库读 ⇒ 0 条且不报错）；实例级数据源（无库名）当场提示「表清单会为空」。
- [x] 🔴 读取链路同源：`engine_sources.py::_source_connector` 让 `_count_source`（预估）与
      `_read_db`（真读）**同一个库** —— 估算走默认库、读取走指定库 ⇒ 「预估 N 条」与真实条数对不上且不报错。
      空 `datasource_id` 仍走 `get_connector(tenant, None)`（存量行为逐字节不变）。
- [x] 🔴🔴 **修掉一个会写错库的既有缺陷**：`engine_persist` 的「关联回写 extract_id」此前用**落库目标**连接
      去 UPDATE 源表 ⇒ 源库与目标库不同时，要么 WARN 失败，要么**在目标库里改到同名的另一张表**。
      现在一律用 `_source_connector(tenant, source)`，并补了同名表的对照用例。
- [x] 写入口 `_validate_source_datasource`：读取源 id 查不到 ⇒ 400 点名；**哨兵 `__generated__` 当源 ⇒ 400**
      （它是落库时才建库的伪数据源，没有东西可读；真实生成库是另一条已存在的 id）。
- [x] 装置：`tests/test_extraction_target_datasource.py` 增至 **14 条 / 变异 ME1~ME3 + MR1~MR3 逐条实测红**；
      受影响 landing_persist / persist_drift / engine_concurrency / review / landing **41 passed**；
      extraction + hardening + put_whitelist + 本文件 **82 passed**；`npm run build` 通过、产物已入库。
- ⚠️ **未覆盖**：DAG / 链路（`chain`）只有链级 `exec_settings`，**没有逐节点目标库**；
      链路里想指定另一台库仍得走链级的自动口径。
- [ ] 🔴 **浏览器验收**：落库目标 + 提示分档登记 **#294**、读取源下拉登记 **#295**、
      原文入库开关登记 **#296**，⛔ 别写成已验。

### 原始解析内容（`source_content`）此前**从界面上永远不入库**

- [x] **根因**：前端把 `store_source_content: false` 写死进新任务默认值（`TasksView.vue` / `stores/tasks.js`），
      于是后端「**缺键**才按类型判（非 landing ⇒ 存）」那条分支**永远走不到** ⇒ UI 建的任务落库后
      结果表 `source_content` 全是空串。实测：生成库 `extract_result_20261025` 三行长度均 **0**，
      而元库 `extraction_results` 同三条是 **6084 / 2741 / 4332** 字。
- [x] 默认值改 **true**；第四步「数据落库」在 `save_to_db=是` 时多一个「原始解析内容入库」下拉；
      任务详情工具条加「原文: 入库/不入库」切换（landing 不显示——那边正文在落地表里已有真值，硬约束 false）。
- ⚠️ 老任务/已写入的行**不会自动补**：`conflict_strategy=skip` 时重跑也不补（界面如实写「目标表该列为空」）。


## 3. 其他已登记缺口

### [x] S13 平台配置注册表 + 前端可改配置 —— ✅ V1~V4f 全落（2026-10-25，提交 `b4ac57f7`）

📐 [`docs/platform-config-registry-design.md`](platform-config-registry-design.md)

目标：运维参数尽量在前端改、改完不重启。实测口径：`Settings` **226 字段** /
**597 处** `settings.X` 直读 / 只有 **7 个消费点**走 DB 覆盖；**模块顶层读数 12 处**
（AST 扫出，闸门 2 钉住）。方案 = 注册表（四档 `hot/rebuild/restart/bootstrap`，
另加 V1 专用 `unverified`）+ **对单例 `setattr`**（代理方案已否决，见 V2a）。

- ✅ **V1 已落**（2026-10-25，提交 `b4ac57f7`）：
  `settings_registry.py`（V1 时 225/225 全覆盖；**当前 V4b 后 226/226**：apply =
  unverified 89 / hot 93 / rebuild 20 / restart 13 / bootstrap 11）+ `admin/platform_config_routes.py`（`GET /api/v1/admin/platform-settings`，
  超管）+ 平台配置页**左右分布 10 个板块**（用户拍板：左栏子 tab；采集/提取、调度/外部 MCP 拆开）
  + 跨板块搜索 + 4 道闸门（`tests/test_settings_registry.py`，14 条；4 条突变已实测转红）。
  🔴 有覆盖行时**展示覆盖值**（`get_override` 读到的那个），不是 `settings.X`。
  🔴 凭据 **15 个**字段（V4b 后实测）只回「是否已设置」，`secret` 字段的值不下发因而也不参与搜索。
- ✅ **V2a 已落**（2026-10-25，提交 `b4ac57f7`）：**不用代理**（`settings.__dict__` 分裂 ⇒ 否决；
  既有 `PUT /admin/config` 已证明 `setattr` 就够）。`utils/settings_overrides.py` =
  `TypeAdapter` 校验 → `set_overrides` 一次 commit → `setattr`；lifespan 里
  `apply_overrides()` 重启重新应用；恢复默认回到**覆盖前快照**。
  `PUT`/`DELETE /api/v1/admin/platform-settings` + 前端可写行输入框 / 每卡一颗保存 / 恢复默认。
  🔴 可写白名单 = **34 个标量**（`hot` 的子集）⇒ V2b 扩到 54；限流、巡检/保留间隔、
  `crawl_concurrency` 等**不在其中**（理由见 V2b 那条）。
  🔴 全有或全无（任一条 400 ⇒ 内存与库都不动）；启动期坏值不应用但界面红字（`invalid`）。
  用例 `tests/test_settings_overrides.py` 13 条（V2b 后共 48 条）；可写闸门 / 恢复默认
  两条突变已实测转红。
- ✅ **V2b 已落**（2026-10-25，提交 `b4ac57f7`）：可写白名单 **34 → 54**，20 个新字段逐条 grep 过读点：
  外部 MCP 10 个（熔断 2 / 舱壁 3 / 配额 2 / 连接与读超时 2 / 发现 TTL 1）、
  采集 10 个（反爬 4 / 质量 5 / 日配额 1）。每条一个参数化用例（写 ⇒ 内存+库；清 ⇒ 覆盖行消失），
  另加一条「run 起点/循环起点字段一律不可写」的反向闸门（含 19 个点名字段）。
  两条突变实测转红：把 `crawl_retry_max_retries` 塞进白名单 ⇒ 反向闸门红；
  摘掉 `mcp_ext_breaker_cooldown` ⇒ 参数化用例红。
  🔴 **订正一条猜错的排除理由**：`mcp_ext_bulkhead_*` 原按"限流器可能缓存"排除，
  实际 `_limits()` 每次现读、`_sem()` 在 cap 变化时重建信号量（`bulkhead.py:121-147/162-173`）
  ⇒ 已放开。其余排除项理由按读点改写（`crawl_concurrency` = run 起点读一次；
  `crawl_retry_*` = 策略快照进 run 行；`crawl_rate_per_min_default` = `templates.py:17`
  模块级常量 ⇒ 只生效一半；巡检/保留/心跳 17 个 = 循环起点算好 `sleep`）。
- ✅ **V3 已落**（2026-10-25，提交 `b4ac57f7`）：**逐个复核 40 个 `rebuild` 字段的读点**，
  发现其中 **15 个根本不是 rebuild**（每次请求/每次装配现读）⇒ 归 `hot` 并开放写入：
  **SSO 11**（`sso_config_from_settings()` 每次请求现拼；OIDC 的 discovery/JWKS 缓存
  **按 issuer/uri 分键** ⇒ 换 issuer 不会命中旧缓存，⛔ 不需要 `reset_caches`）、
  **stdio 3**（开关/命令/上限每次现读）、**`asr_service_url`**（每次转写现拼 URL）。
  可写 54 → **69**。
  🔴 剩下 **25 个仍关着**（密钥 7 个归 V4，非密钥 18 个），每条卡点写进 `_REBUILD` 注释：
  LLM provider/base_url（`interpreter` 按角色缓存的轻量 LLM）、embedding（doc_store 缓存
  provider）、`chroma_*`（模块级客户端 + 不可达静默降级成桩）、reranker（随 retriever 实例）、
  ASR 模型/线程（识别器常驻）、`smtp_*`（设置页 `email_schedule.json` 优先，.env 只是回退）。
  🔴 **`on_change` 钩子本批没做**：唯一看起来需要它的 SSO 其实按 issuer 分键、无需失效；
  给零消费者的钩子先落地就是死代码。等 `chroma`/`embedding` 真要开放时一起做（V3b）。
  用例 `tests/test_settings_overrides.py` 48 → **64 条**（15 条参数化 + 1 条反向闸门）；
  两条突变实测转红（把 `reranker_local_dir` 塞进白名单 / 摘掉 `sso_label`）。
- ✅ **V3b 已落**（2026-10-25，提交 `b4ac57f7`）：**写后钩子** `settings_overrides._HOOKS` +
  `run_hooks()`，`PUT`/`DELETE` 响应新增 `notes`，前端把提示原样显示（`notes` 非空时按告警色）。
  **chroma 3 个字段**开放：写成功 ⇒ `chroma.reset_client()` 丢共享 `_client`
  （🔴 **不 close 旧客户端**：在途请求还握着它，close 会把一次配置变更变成别人的 500）；
  重建是**惰性**的，新地址不可达会降级成桩 ⇒ 这句后果由钩子写进 `notes`。
  🔴 可写闸门因此改成**两条路**：`hot` **或** 登记了钩子（`HOOK_FIELDS`）。
  🔴 `apply_overrides()`（启动重放）**不跑钩子**；恢复默认**照样跑**。
  钩子抛异常 ⇒ 写入仍成功（200）但回红字，⛔ 不回滚。
  **embedding 仍关**：provider 缓存散在 `doc_store` 实例与管线 retriever 里，没有单一接缝。
  用例 71 条；两条突变实测转红（清空 `_HOOKS` / 让钩子异常不兜）。
- 🔴 **V4 方案已拍板（2026-10-25），V4a/V4b + V4c 换钥/盘点 + V4f 模型池迁库全部已落** —— 设计与理由见
  [`platform-config-registry-design.md`](platform-config-registry-design.md#25-密钥类v4-方案已定未开工)。
  **前提纠正**：密钥**今天已经能从前端改**——旧 `PUT /admin/config`（系统设置页）写
  `openai_api_key` / `anthropic_api_key` / `sso_client_secret` 等到 **`project_root/.env` 明文**，
  而 compose 只挂 `./data`、`./backup`、`./src` ⇒ **`up -d` 重建即丢**。
  ⇒ V4 不是"第一次开密钥写面"，是"把已有的写面做对"，**必须同批收敛旧端点**。
  - ✅ **V4a 已落**（2026-10-25，提交 `b4ac57f7`）：根钥 `platform_secret_key`（独立 `.env` 键、
    **⛔ 不回落 `jwt_secret`**；缺键只禁密钥写面）+ `utils/secret_box.py`（密文
    `enc:<keyid8>:<fernet>`，Fernet 密钥 = `sha256(盐 + 根钥)`）+ 加解密**只挂在
    `settings_overrides`**（⛔ 不改 `settings_store`，那张表还服务巡检账本/提示灰度）
    + 审计/响应/`applied` 全脱敏（⛔ 不记 old→new）+ `sso_client_secret` 开放
    （`_SECRET_WRITABLE` 是唯一入口；`apply` 归 `hot` 并移出 rebuild）。
    **fail-closed**：缺钥 / 错钥 / 库里是明文 ⇒ 不应用、**行保留**、界面红字；写面缺钥整批 400。
    `serialize()` 同步改成容器走 JSON（`str()` = Python repr ⇒ 重启后 `coerce` **静默解不开**）。
    字段 225 → **226**、可写 72 → **73**；用例 71 → **79 条**，4 条突变实测转红。
    🔴 换钥工具见下面 V4c（已落）。
  - ✅ **V4b 已落**（2026-10-25，提交 `b4ac57f7`）：**密钥热改 + 旧端点收敛**。
    `settings_overrides` 新增两个写后钩子 —— `_reset_llm_clients()`（丢
    `api/deps._engine` / `_embedding_provider` / `_clear_tenant_caches()` /
    `interpreter.reset_light_llm()` / `routes_query._rag_pool_cache` /
    `doc_store._stores[*]._providers` / `memory_index._provider`，**六个缓存清单逐个 grep 过**；
    ⚠️ 在途任务仍握旧客户端）与 `_reset_redis()`（`redis_client.reset_client()`：
    ⛔ 不 close 旧连接，**`_probed` 一并归零**，否则新地址不可达时一句日志都没有）。
    开放 `openai_api_key` / `anthropic_api_key` / `mcp_ext_stdio_env` / `redis_url`
    （`_SECRET_WRITABLE` 共 5 个；`mcp_ext_stdio_env` **无缓存**：每次 spawn 现读）⇒
    可写 73 → **77**、hot 89 → **93**、rebuild 24 → **20**。
    🔴 **旧 `PUT /admin/config` 收敛**：`openai_api_key` / `anthropic_api_key` /
    `sso_client_secret` 移出 `_ALLOWED_FIELDS`，只发这些字段 ⇒ 400；顺带发 ⇒
    **忽略但回 `moved_to_platform` + 提示**（⛔ 不静默丢弃）；`_engine_changed` /
    轻量 LLM 重置集合同步摘掉它们。系统设置页那个密码框换成「去平台配置改」的指路。
    🔴 **容器字段必须多行框**：后端下发 `multiline`（`isinstance(default, (dict, list))`），
    `mcp_ext_stdio_env` 用 `<textarea>` + 写明「整段 JSON 替换，⛔ 不与默认值合并」。
    ⚠️ 模型池条目自带 `api_key` ⇒ 它**优先于**平台配置的 key，界面已写清。
    用例 79 → **83 条**（另：`test_admin_routes.py` 69 / 门户模板编译 65 全绿）；
    5 条突变实测转红（`_SECRET_WRITABLE` 漏 openai / 不丢 embedding / 不归零 `_probed` /
    openai 塞回 `_ALLOWED_FIELDS` / `multiline=False`）。
    🔴 改 **key** 可以清缓存；改 `embedding_provider`/`embedding_model` **仍关**（换模型=向量维度变）。
  - ✅ **V4c 换钥 / 盘点已落**（2026-10-25，提交 `b4ac57f7`）：`utils/secret_rekey.py` +
    `scripts/rekey_platform_secrets.py`（默认 dry-run；`--apply` 才写）。
    `secret_box` 新增 `key_id_for()` / `encrypt_with()` / `decrypt_with()`
    （换钥要同时认旧钥与新钥；旧 `encrypt()`/`decrypt()` 行为与报错不变）。
    🔴 **全有或全无**：明文行 / 格式坏行 / **第三把钥匙**加密的行 ⇒ 一行都不写；
    🔴 **幂等**：已是新钥的行跳过 ⇒ 换一半崩了可原样重跑；
    🔴 **TOCTOU**：盘点后行被改过 ⇒ 中止（⛔ 不拿旧明文覆盖新值）；
    🔴 备份**只写密文**（`backup/platform-secrets-*.json`，0600）；
    🔴 顺序写进 runbook §2.5：`.env` 保持旧钥 → CLI → 换 `.env` → **重启**，
    重启前别在前端保存密钥（运行中的进程仍用旧钥加密）。
    用例 `tests/test_secret_rekey.py` **7 条**；4 条突变实测转红（不校验 key id /
    阻断不中止 / 已换钥行当待换 / dry-run 照写）。
  - ✅ **V4d LLM 接入三字段开放**（2026-10-25，提交 `b4ac57f7`）：`llm_provider` /
    `openai_base_url` / `ollama_base_url` 加入 `_WRITABLE` + `_HOOKS`
    （复用 V4b 的 `_reset_llm_clients`；**档位仍是 `rebuild`**，与 chroma 同款
    「靠钩子才可写」）。**可写 77 → 80**；hot 93 / rebuild 20 不变。
    🔴 三个字段的读点全在客户端构造时（`llm/langchain_agent.py:140/158/176`、
    `embedding/openai.py:42`），漏清任一缓存 = 主链路新端点、解读/嵌入/RAG 旧端点。
    ⛔ `embedding_provider` / `embedding_model` 仍关（换模型 = 向量维度变，旧集合作废）；
    ⛔ `llm_models` 仍关（模型池有自己的写面，不开第二个真值源）。
    用例 83 → **84 条**（新增一条同时钉住三个字段的可写性与缓存清空）；
    3 条突变实测转红（摘钩子 / 不清 RAG 池 / 不清嵌入 provider）。
  - ✅ **V4e 重排服务地址开放**（2026-10-25，提交 `b4ac57f7`）：`reranker_service_url` 加入
    `_WRITABLE` + `_HOOKS`（复用 `_reset_llm_clients`；**档位仍 `rebuild`**）。
    **可写 80 → 81**；hot 93 / rebuild 20 不变。
    🔴 读点只有主应用侧一处（`schema/retriever.py:43` 的 `RerankerClient.__init__`），
    但 `base_url` 被**两处**缓存握着 ⇒ 钩子里两处都要清：`SchemaRetriever._reranker`
    （随租户 LRU，由 `_clear_tenant_caches()` 清）与 `doc_store._stores[*]._reranker`
    （循环里一并置 `None`）。⚠️ 只清一处 = 检索器走新地址、文档库走旧地址。
    ⛔ `reranker_model_name` / `reranker_local_dir` 仍关：**属侧车进程**，那个进程
    在启动时加载模型、根本不读这张表。
    用例 84 → **85 条**；3 条突变实测转红（不清 doc_store 的 `_reranker` /
    摘钩子 / 从 `_WRITABLE` 摘字段）。
  - ✅ **V4f 模型池持久化迁 DB**（2026-10-25，提交 `b4ac57f7`；用户拍板「加密存 DB，缺钥回落 .env」）：
    3 处写路径（`PUT /admin/config` 池分支 / 连通性测试回写 / 同步提取模型）收敛到
    `_persist_pool` + `_apply_pool`。
    🔴🔴 **有根钥 ⇒ 池（含逐条 `api_key`）加密进 `platform_settings`、⛔ 不再写 `.env`；
    缺根钥 ⇒ 回落 `.env`（出厂行为）**。这条是「新路径不可用 ⇒ 保持原状」，
    ⛔ 不是「退回明文落库」——明文进 DB 的口子一次都不开。
    🔴 `llm_models` **仍不在通用写面**（模型池页是唯一编辑入口，不开第二个真值源），
    但启动重放必须认它（`settings_overrides._INTERNAL_APPLIED`），否则「存了库、重启回 .env 旧值」。
    🔴 换池统一走 `llm_models` 写后钩子（= `_reset_llm_clients` 的七个缓存），
    旧代码只清 `_engine` + 轻量池，**漏了 RAG 池与嵌入/doc_store**。
    ⚠️ 加钥后**不会自动迁移**：要在模型池页保存一次（或点一次测试回写）；
    之后 `.env` 的 `LLM_MODELS` 不再被读（除非删库里的覆盖行）。
    🔴 保存回执必须报**池落在哪**（「已加密存入元库」/「写入 .env（未配置根钥）」）：
    两种存储共用一句「已保存」，管理员就无法判断迁移有没有发生。
    用例：overrides 71 → **74**（+3）、admin 69 → **71**（+2）；合计 90 条；**7** 条突变实测转红。
- ⛔ sidecar（reranker 的**型号/本地目录**、ASR 全部字段）没有 DB 访问 ⇒ 不给它们做"热改"假象。
  （`reranker_service_url` 是例外：它由**主应用**读取并拼进请求，V4e 已开放。）
- ✅ **每字段说明 + 指路链接已落**（2026-10-25）：226 个字段逐个补 `desc`（这个旋钮干什么），
  与 `reason`（这一档怎么生效）**分层**展示 —— 只有 `reason` 会让 `hot` 行只剩光秃秃的键名；
  闸门 `test_闸门1_每个字段都有人话说明` 钉住新增字段必须补。`unverified` 的长解释⛔ 不内联
  （那句最长、会把整屏未开放行撑高），只在悬停徽章时以 `title` 出现；徽章文案「未验证」→「未开放」。
  4 个**另有前端入口**的字段（`sql_gen_model` / `light_model` / `crawl_extraction_link` /
  `crawl_auto_approve`）下发 `edit_at = {label, href}` 指路链接，⚠️ **不改变 `writable`**。
  🔴🔴 踩过的坑：「没有入口」必须回 `null`，⛔ 不能回 `{}` —— JSON 空对象在 JS 里是**真值**，
  `v-if="f.edit_at"` 会对 222 行全部成立，每行长出一条「去「undefined」修改」且**零报错**。
  前端判据同时咬 `f.edit_at.href`（两层）。
- ⛔ **多副本未支持**：写入只影响当前进程；补失效通道前不要开 `--workers`。
- ⚠️ **观感零验证**：10 板块左栏 / 表格 / 徽章配色 / 写面输入框 / 窄屏折叠 ⇒ 只跑过编译闸门，
  真机没看过（见 `docs/pending-browser-verification.md` #264）；V4b 新增的密钥输入框 /
  JSON 多行框 / 旧端点迁移提示 = **#267**。

### [x] S1 数据侧报告 + 图 + XMind（0 代码，2026-10-23 完成）

产出 `docs/data-side/`：主报告 `数据侧解决方案.md` · 6 张 Mermaid 设计图 · `数据图册` · XMind 大纲。
🔴 全部是**设计图**，⛔ 没有实测血缘图（需要外部 ETL 任务元数据）。ETL 被画成**外部集成边界**，
并明确写进「明确不做」。`抽取引擎` 已按事实描述为「结构化抽取」，⛔ 不是 ETL。

### [x] S10a 报告出图（批 A，2026-10-23 完成，已提交 `ff766e21`）

`doc_export._blocks()` 新增 `code` / `image` 两类块；`docx` / `pdf` / `pptx` 三种格式真嵌图
（实测 docx/pptx 的 `media/image1.png` + PDF `get_images()=1`）。
Mermaid 渲染走 **playwright**（⛔ 不是 mermaid-cli —— 它会再拉一份 chromium，和
`crawl/renderer.py` 那份重复）⇒ 与 `ENABLE_PLAYWRIGHT=1` **共用一份成本**。
`mermaid.min.js` 已 vendor 进 `static/js/lib/mermaid/`（2.5MB，与 `echarts/` 同做法，离线可用）。

- 新增 `utils/mermaid_render.py`：懒加载 + 单图 8s 预算 + 失败降级（⛔ 永不抛）
- `file_export` 渲染后传给 `export(images=...)`；**降级时如实告知模型**
  （"⛔ 不要说图已经画好了"）
- 🔴 三条红线：⛔ http 图片（SSRF）· `securityLevel:'strict'` · 源码走 `textContent` 不走 HTML 拼接
- `xlsx` / `csv` **不出图**（跳过且明说，因为表格软件里没有插图位置）；`md` 保留 Mermaid 源码

⚠️ 服务器要出图必须**重建镜像**：`ENABLE_PLAYWRIGHT=1 docker compose build octoever`。
默认 0 ⇒ 未开启时 Mermaid 按源码保留并提示"未渲染成图"。
📌 部署文档已同步：`docs/server-upgrade-runbook.md` **§2.9**（升级）+ `docs/deploy.md` **第 9 步**（首次部署）。

### [x] S10c 对话屏 / 文件预览内联渲染 Mermaid（2026-10-23 完成，已提交 `1667afa6`）

`v-mermaid` 指令把 ```mermaid 围栏**就地**画成图，每张图带 PNG / SVG 下载。
浏览器就是 Mermaid 的原生环境 ⇒ 这条链路**不需要 chromium**，与 S10a 是两条独立的路径。

- `frontend-agent/src/lib/mermaid.js`：懒加载 `/static/js/lib/mermaid/mermaid.min.js`
  —— 🔴 与服务端导出**共用同一份**，⛔ 别 npm 再装一份（两份会各自漂，
  症状是「界面正常、导出报语法错」；agent-dist 也会平白多 2.5MB）
- 🔴🔴 **只写 `flowchart:{htmlLabels:false}` 不够**：实测仍残留 4 个 `<foreignObject>`，
  SVG 进 `<img>` 后画布被污染、`toBlob()` 抛 `SecurityError`，症状是
  **PNG 按钮点了什么都不发生**。必须写**根级** `htmlLabels:false`
  （实测 foreignObject 0 个、119364 非底色像素 / 58KB PNG）
- 流式：`v-html` 每次重渲染都整个重设 `innerHTML`（复制按钮改状态也会）⇒
  已渲染的按「主题 + 源码」缓存并**同步**补回，只有未渲染过的才防抖 300ms
- 两处接线：对话屏 `.md` + 「文件」屏预览 `.pv-body`（CSS 用 `:is()` 一份规则）
- 新增 `checks/mermaid_struct_check.js`：**18 条断言 + 10 条变异**，守的全是
  「没有一处会报错」的失败 ⇒ 计数四处同步 **1404 → 1422**（24 份脚本）/ 变异 **783 → 793**
- 📌 「切主题后已有图不重画」**不是缺陷**：`data-theme` 只在页面加载时设一次
  （`frontend-agent/index.html:9`），本 SPA 没有运行时开关；从门户换主题 = 重新加载
- ⚠️ **真实页面观感未验**（指令接线 / 两个按钮的实际下载 / 深色下的图）⇒ 验证债

### [x] S10b 数据图表导出（批 B，2026-10-23 完成，已提交 `43a7e70a` / v0.185.0）

agent 把 SQL 结果画成折线/柱状图（生成 echarts 配置 → 渲染 PNG → 嵌进导出件）。
与 S10a **校验口径完全不同**（要定"模型给什么配置、平台怎么校验"）⇒ 单独立项，
⛔ 别混进 S10a 的改动里。

**2026-10-23 已拍板：平台取数，模型只给映射**（另两条被否：模型给整份 option ⇒
数字靠转抄、token 翻倍、`formatter` 可被当 HTML；混合带数据 ⇒ 仍是模型抄数）。

#### [x] B1 服务端导出（已完成，已提交 `43a7e70a`）

```chart 围栏里**没有数据**，只有列名映射：
`{"type":"bar","title":"8 月立案数","x":"month","series":["cases"]}`。

- `utils/chart_spec.py` —— `parse_spec` 只挑 `type/title/x/series/unit` 五个键，
  `build_option` 用**同一次 run 最近一次 `sql_query`** 的结果集按列名取值
  ⇒ 🔴🔴 **绝不 `setOption(json.loads(模型给的))`**（ECharts 的 `tooltip/label.formatter`
  会把字符串当 HTML；导出侧今天是静态图，但 B2 内联会复用同一个 option）
- 降级三条（都保留源码 + 一句能让人改对的话）：没查过数 / 列名对不上（**列出实际列名**）/
  有效点 < 2。⛔ 绝不出空图、全 0 图
- 数值口径：`bool` 不算数（`isinstance(True,int)` 为真）· `None` 留**断点**不填 0 ·
  `"1,200"` / `"35%"` **不收**（猜它等于改口径）· 超过 200 点**截断**并在副标题写明
- `utils/chart_render.py` —— 与 mermaid 同构（单图 6s / 总 10s / ⛔ 永不抛），
  **共用同一个 chromium**（`mermaid_render.ensure_browser()` 改公开；⛔ 别再起一个进程，
  2 核 4G 的机器上那是 +100MB）；`animation:false`（否则截图抓到柱子长一半）
- `doc_export`：新增 `chart_key()` + 围栏分支；复用了既有的 `("image", …)` 块
  ⇒ docx/pdf/pptx 三种 writer **零改动**
- `ToolCtx.last_query`：新字段，⚠️ `frozen=True` ⇒ 只能 `clear()/update()` 原地改；
  🔴 **必需进恢复快照**（2026-11-05 订正：`file_export` 审批后靠它画图；此前"刻意剔掉"⇒ 每次导出都画不出图）
- 实测（本机，2026-10-23）：柱状图 27012 字节 PNG 正常出图；端到端 docx 55217 字节、
  `word/media/image1.png` 在
- 新增 `tests/test_chart_spec.py`：**26 条**；受影响既有用例 147 + 57 全绿

**🔴 同批顺手治的两个真故障**（由「一句话为什么调这么多次工具」那次实测暴露）：

- **① `Semicolon` 假拒绝**：模型大量生成的 SQL 是「尾分号 + 行尾 `-- 注释`」，
  `sqlglot.parse` 会**多解析出一个 `exp.Semicolon` 节点** ⇒ `executor.validate` 的类型白名单
  回「不允许的 SQL 语句类型: Semicolon」，而 SQL 完全合法（实测一次 run 撞了 5 次）。
  修法：`db/executor.py:225` 与 `api/routes_approval.py:134` 各加一行过滤（同一个坑两处）。
  ✅ **不放宽安全边界**：`SELECT 1; DROP TABLE x` 里 `Drop` 仍是独立节点（有用例守着）。
- **② 「查不到就一直换说法」没有刹车**：0 行 / 执行失败时模型只会换个说法再问，
  实测把 15 轮预算全烧在反复探查上，最后 `unfinished=True`、**一句答案都没给**。
  修法：`tools.py` 的 `_with_strike_note` / `_bump_query_strikes`，连续 3 次没拿到数据后
  在结果前加一句「⛔ 不要再换一种说法重试」；拿到行即清零。
  🔴 计数存在 `ctx.last_query["_strikes"]`（不给 `ToolCtx` 加字段 ⇒ 不进快照），
  且 `_remember_query` 的 `clear()` 必须**显式保住它**，否则计数永远是 1、刹车永远不亮。
- 装置：新增变异 **T16/T17**（`tests/test_agent_tools.py`）+ **E2**（`tests/test_executor.py`），
  三条均已跑出如期红并逐字节还原。
- 验证：`test_agent_tools.py` + `test_chart_spec.py` = **89 passed**；
  `test_executor.py` = 33 passed / 2 skipped。

#### [x] B2 对话屏内联 + 下载

**形态已定（10-23）：服务端建 option，前端只画。**
🔴 否决了"SSE 带结果集 + 前端在 JS 里重算 option"——那等于
`build_option` 有**两份实现**，会各自漂（症状是「对话里的图和导出的图不是同一张」，
与 `mermaid.min.js` 只留一份是同一条纪律）。⇒ 前端拿不到行，也拿不到重算能力。

##### [x] B2a 后端（已完成，已提交 `43a7e70a`）

- `utils/chart_spec.build_all(content, dataset)` → `[{"src": 围栏源码, "option": {...}}]`；
  画不出来的**不进数组**（前端保留围栏源码）
- `loop.py::_inline_charts(answer, ctx)` 在答案定稿时调一次（**永不抛**：展示层出事不许
  带崩一次已经答完的 run）；数据只来自 `ctx.last_query`
- `done` 帧新增 `charts`（**总是发**，没有图就是 `[]`）+ `events.CONTRACT_VERSION` **4 → 5**
- 落库：`agent_turns.charts`（JSON，可空无 DEFAULT，三态 `NULL` = 未知）+ 迁移
  `e3f4a5b6c7d8` + `_TURN_CHARTS_DDL` + `_turn_dict` 读面
  🔴 与 `scenario_ids` 相反：那一列只采集不读，这一列**当下就有读面**
- 🔴 **顺手修了一条 HEAD 上的既有红灯**：`d1e2f3a4b5c7`（semantic_metrics）**没有
  `_has_table` 守卫** ⇒ 裸库上跑迁移链时 `NoSuchTableError`，让
  `test_both_legs_produce_the_same_schema` 红在一个与它无关的迁移上（不是本批引入的）
- 验证：`test_alembic_agent_tasks_migration` / `test_agent_events` /
  `test_agent_conversation_store` / `test_agent_rounds` = **59 passed**；
  `test_chart_spec` + `test_agent_tools` = **92 passed**

##### [x] B2b 前端（已完成，已提交 `43a7e70a`）

`lib/chart.js`（懒加载 `/static/js/lib/echarts/echarts.min.js`，照 `mermaid.js` 的
指令形态）+ `ChatView` 两处接线（`done` 帧 / `restore()`）+ PNG 下载 +
深色主题（`backgroundColor` 由前端改透明、`echarts.init(el, 'dark')`）+
结构检查与变异 + 计数四处同步。

- 🔴🔴 **前端不建 option**：只把 `done.charts` 按 `src` 逐字匹配到围栏，`option` 原样
  `setOption`；唯一改写的键是 `backgroundColor`（导出用 `#fff` ⇒ 深色界面上是白板）。
  检查里用「**`lib/chart.js` 里不许出现 `JSON.parse`**」钉死这条（围栏里没有数据 ⇒ 解析它只能编数）
- 🔴 **与 mermaid 的一处刻意偏离：不缓存重放**。mermaid 在**流式期间**每个 token 都重设
  `innerHTML` ⇒ 必须缓存 + 同步补回；chart 的 option 只在 `done` 之后才有
  ⇒ 重建只发生在「定稿」与「切线程恢复」两个瞬间，少一层缓存 = 少一处对不上的缝
- 🔴 四条**不报错**的失败（检查与变异逐条守）：`.ech-canvas` 没写高度（ECharts 量到 0
  ⇒ 一片空白）、`v-chart` 被挪到父级（永远扫不到 `v-html` 换上的节点）、
  `done` / `restore()` 只接一处（「实时有图、刷新没图」）、画不出来的围栏被补成空图
- `agent.css`：`.ech` 卡片 + `.ech-tools`（按钮与画布**兄弟**）+ `.ech-canvas{height:320px}`
- 🔴🔴 **「怎么验证」那一问当场逮出一条真缺陷**：服务端 `extract_specs` 取的是
  `strip("\n")` 之后的源码，而 marked 渲染出的 `<code>` 文本**末尾带一个换行**（实测 marked 18）
  ⇒ 按 `src` 逐字查表**永远命中不了**，图静默退回围栏源码、两端一行错都没有。
  修法：`norm()` 去首尾换行，**两侧都走它**（CH9 守这条）。⚠️ 结构检查与单测都测不到它 ——
  它是两个实现（Python 正则 / marked DOM）之间的**形状差**，只有真机或这种交叉实测能发现。
- 装置：新增 `checks/chart_struct_check.js`（**16** 条断言 / **9** 条变异 CH1~CH9，
  逐条实测如期红、逐字节还原、还原后复跑全绿）
- 🔴 顺带抬两处**已存在**的锚点（都因本批改了被锚的内容）：
  `agentevent_struct_check.js` 的 T2（契约版本 4→**5**）、
  `mermaid_struct_check.js` 的 MM9（ChatView 那一行现在挂 `v-mermaid` + `v-chart` 两个指令）
- 计数四处同步：`run_all.js:8`、`run_all.js` 的 `EXPECTED`、`checks/README.md:8`、`ci.yml:97`
  ⇒ **二十五个脚本 / 1438 条断言**；变异总数按 `--list` 抬头逐份相加**实测 802**（替换旧跑数 754）
- 验证：`node checks/run_all.js` **全绿**（25 份 / 1437 条）；
  受影响 pytest 6 份（flow_step / events / chart_spec / alembic / tools / executor）
  = **152 passed, 2 skipped**
- ⚠️ **页面观感一次都没验过**（真机上图有没有画出来、PNG 按钮、深色主题、切线程恢复）
  ⇒ 已登记为观感验证债，⛔ 别写成已验

### [x] O-1 外部工具屏「离开页二次确认」—— ✅ 2026-10-24 已实施（提交 db6fe523）
FR-P0-03 后半：现状 = 改了字段不保存就切走，**静默丢失**（该屏 `v-if` 挂载，一卸载草稿全没）。

- **形态（本仓没有 vue-router，判据是"唯一换屏入口"）**：守卫挂在 `App.vue::switchTab`
  （侧栏那一行是**唯一**的用户换屏入口）⇒ `ExtView` 挂载时 `provide`/`inject` 注册
  `canLeave`（判 **整屏 `dirty`**，`docSig` 那一份），被拦下时亮出**页内确认条**
  （⛔ 原生弹窗 / toast）：「放弃修改，去「X」」/「留下继续编辑」。
- 🔴 本批的命门三条（都有变异守着，M224~M228）：侧栏⛔ 不许改回 `app.activeTab = …`
  （绕过守卫）· `switchTab` 拦下之后**必须 `return`**（否则确认条一帧都不出现）·
  `App.vue` **必须 `provide`**（少了它 `inject` 得 `null`，注册整段静默跳过）。
- 落点：`frontend-agent/src/App.vue`、`views/ExtView.vue`、`src/octoever/static/css/agent.css`；
  装置 `checks/step5_struct_check.js` ⑪（+11 条）+ M224~M228（+5 变异）。
- 已验证：`step5` 全绿（363）· 5 条变异逐条如期红并逐字节还原 · `npm run build` 通过 ·
  `test_agent_css_scale.py` = **13 passed / 5 failed**（那 5 条是 **HEAD 上就红**的存量，
  见 [[css-scale-five-red-at-head]]，⛔ 不是本批引入）。
- ⚠️ **浏览器端观感一次都没验过**（确认条排布 / 窄屏 / 深色 / 真按一次侧栏）⇒ 已登记
  观感验证债，⛔ 别写成已验。

### [x] O-2 平台化 #6「参数声明与默认值」复核（0.5 人日，**决策项**）—— ✅ 2026-10-24 结案
🔴 **这条登记已过期**：判决其实 **2026-10-04 就下了**，还落地了（批 17）—— 账本没同步，是
「部分过期比全过期更险」的又一个实例。裁决原文：`agent-platformization-roadmap.md` §5.1 **S1** + §3.6 **判定五**。

- **判成「拆两半」**：**默认值 ⇒ 做**（已随**批 17** 落地，`forced_args` / `default_args`）·
  **声明 ⇒ 维持不做**（`input_schema` 远端透传，平台自己声明＝给同一事实造第二个真值源，方向错）。
- 语义口径 = **「场景偏好」**（同一个工具、两条方案两套值），**推翻**了「平台策略」的建议 ——
  判定二的分析没错，错在它把需求一起消掉了。冲突处置 = **配置期拒绝**（`catalog.py::validate_and_split`）。
- **复杂度核对（10-24 实测）**：`forced_args` 在 `agent/loop.py` 有 12 处接线、`skills/prompt.py` 有
  `resolve_forced_args`/`forced_args_of`；`tests/test_agent_param_defaults.py` 17 条 + 16 变异的落地记录在
  `agent-param-defaults-design.md` §11。前端**零引用**是**对的**（方案是**代码声明**，不在界面里配，见
  [[agent-skill-unification]]）⇒ ⛔ 别把「前端没读 `default_args`」当成缺口。
- ⇒ 本条**无剩余工作**，也不需要再排期。

### [ ] O-3 凭据轮换：3 个 webhook —— 📌 **用户自办**
> 🔴 2026-10-24 用户指示：**这是用户自己那边的事项** ⇒ ⛔ 以后不再在对话里提、不列进「还有哪些待办」的汇报。
- 企微 webhook ×1（`default` 个人 admin）
- 飞书 webhook ×2（租户级 + 个人 admin）
webhook 地址**不能原位重设**，只能重建机器人。⛔ 只打印掩码/指纹，不打印值。
证据与行号见 memory `tracked-credentials-src-data`。

**2026-10-23 已清空 4 条**（meta 库 `octoever_meta`）：
`d9ac50185ef7` feishu 租户级 · `da4d72d58e41` feishu 个人 admin · `a7073675e7c2` wecom 个人 admin ·
`5cc0716eb223` wecom 租户级
→ `webhook_url` 置空 + `enabled=0` + `connected=0` + `status_msg` 写明原因。
✅ **用户已删除旧机器人群组 ⇒ 旧地址已真正失效**（吊销这一半完成）。

**仍未完成**：① 创建新机器人 → 门户回填新地址（飞书**连 `sign_key` 一起换**）→ 重新启用；
② 回填后**重启 :8000**（`AlertStore` 按租户常驻内存，`alerts/store.py:1328`）。
📌 当前仅剩邮件（租户级 + admin）可用；通用 Webhook `12171fe834aa`（`octoever.test.com`，不可解析）
也已在 10-23 清空停用。`default` 租户启用行 = **2**。

### [x] O-4 爬虫：选择器「匹配级验一下」—— ✅ 2026-10-24 已实施
输入框旁一颗「验一下」，拿**真实样本页**数命中，三态「命中 N / 0 命中 / 选择器无效」，**零阻断权**。
- 后端 `POST /crawl/verify-selectors`（复用 `/preview` 的 `_preview_run_source` + `allow_preview`；
  计数唯一实现 `_count_selector_on_page`；缓存 `crawl:verify:v1:` 的 key **剥掉选择器键**）。
- 🔴 两处**刻意与 `/preview` 反向**：① 先查缓存、命中**不扣**限流额度；② 独立命名空间只存瘦样本。
- 前端 `SelectorVerifyButton.vue` + `utils/selectorVerify.js`；挂载 = 源表单 / 站点「解析默认」/ 入口链接覆盖
  （含详情抽屉）。样式只动 `crawl.css`。
- 验证：`tests/test_crawl_source.py` 197 passed（新增 11 条）· 前端 `selectorVerify.test.js` 18 passed ·
  `npm run build` 通过（产物已更新）。
- ⚠️ **浏览器观感/真站点一次未验**（按钮在 4 列 grid 里的排布、徽标换行、连点限流）⇒ 已登记观感债。
- 方案与实施记录：`docs/archive/crawl-selector-verify-plan.md` §8。

### [x] O-5 爬虫：渲染按入口链接粒度配置 —— ✅ 已落（2026-10-25，保守接线）
入口链接行新增 `fetch_override`（白名单只有 `render` / `render_scope`），引擎逐 URL 决定是否渲染；
**任一链要渲染则该阶段整段串行**（⛔ 未做按链分组与窗口重推，见方案 §9.1）。
预览面板回显「静态 / 已渲染 / 渲染已降级」，列表行有「渲染覆盖」徽标。
- 单测：`tests/test_crawl_per_link_render.py` 20 passed；受影响既有测试 468 passed。
- ⚠️ **浏览器观感与真实站点零验证** ⇒ 验证债 #272。

---

### [x] O-6 NL2SQL 字段校验的「未知 ≠ 不存在」（schema 不可得 / 部分表内省失败）—— ✅ 2026-10-26 已落

来源：2026-10-26 用户投诉「NL2SQL 经常自己造列名，找不到应该提示而不是硬造」。
核查结论 = 拦截框架**本来就有**（提示词严禁编造 → 执行前 AST 表/字段校验 → 修复回路 →
前端逐条展示），但实测出两处真实漏点；本条登记**尚未修的那一半**。

**已落部分（2026-10-26，未提交）**：① `validator/sql_validator.py` 的集合运算误报 ——
`_collect_select_sources` 只认 `exp.Select` ⇒ 顶层是 `Union` 时一张表都没登记 ⇒ **合法** UNION
的每个列被判「不存在于任何已引用表」⇒ 判非法 ⇒ 进 LLM 修复时把列名改成猜的（用户看到的
「AI 造列名」可能正是这一步改坏的）；② 列级补 `_closest_names`（difflib，cutoff 0.5，最多 3 个）
进错误文案，此前只有表级有相似匹配。用例 +7 / 变异 V1·V2 实测红。详见 memory
`nl2sql-column-hallucination-guards`。

**✅ 已落（2026-10-26，未提交）** —— 15 用例 / 变异 **V1~V8 全红**。

- **connector**：`_schema_failed` / `_multi_db_failed` 与 schema 缓存**同寿命**
  （内省成功时写入、`invalidate_schema_cache()` 清空），只读出口 `schema_failures(db_names=None)`；
  多库失败表记 `db.tbl`，**整库列不出来记 `db.*`**（该库下全部表视为未知）。⛔ 没改共享 `TableInfo`。
- **validator**：`validate / validate_tables / validate_columns / repair_tables` 新增可选
  `unknown_tables`。排除规则三处：失败表不算「不存在」；落在其上的限定列不判幻觉；
  语句涉及任一未知表时**无限定列**也不判（归属判不了）；CTE 体内读未知表 ⇒ 该 CTE 的输出列集
  不完整、同样不判。`repair_tables` 把未知表**从缺失集里拿掉** ⇒ 宁可不改，也不改成另一张真表。
- **pipeline**：Step 6 收集 `_schema_failures()` 并传给全部 6 处校验（含 Step 8b 入库校验）；
  整体失败时**清空半份白名单**（原先边裁边加，中途抛异常会用半份白名单把后半个库判「不存在」）；
  `validation` 事件与响应**有值才带** `degraded: {reason, tables}`
  （`partial_introspection` / `schema_unavailable`）。⛔ `_bm_validation` 的 pass/fail 契约没动。
- **观测**：新计数 `nl2sql_validation_degraded_total{reason}`（⛔ 不计入 pass/fail）；
  每条降级各打一行 warning。
- **前端**：结果卡在校验块旁多一块琥珀提示（两种原因两套文案），过程面板的校验行也如实写
  「已放宽」；**无降级时 DOM 与事件都为零变化**。

**判据（用例 = `tests/test_schema_unknown_not_missing.py`，8 条变异见文件末）**

| 用例 | 变异（红节点） |
|---|---|
| 部分失败 ⇒ 该表不报「不存在」，同句里的真幻觉照报 | V1 把失败表重新纳入判定域 |
| 未知表的限定列不判幻觉 / 已知表幻觉列照判 | V2 限定列不排除未知表 |
| 语句涉及未知表 ⇒ 无限定列不判（对照组：不涉及就照判） | V3 无限定列不排除 |
| CTE 体内读未知表 ⇒ 输出列不判 | V4 CTE 输出不排除 |
| 确定性改名不碰未知表（对照组：无 unknown 会改名） | V5 改名不看未知表 |
| 失败清单与缓存同寿命、`invalidate` 清空 | V6 连接器丢掉失败清单 |
| 管线部分失败 ⇒ 响应/事件带 `partial_introspection` | V7 收集了但没接线 |
| 整体失败 ⇒ `schema_unavailable`，**仍然执行** | V8 整体失败装没事 |

⚠️ 界面未人工验 ⇒ 验证债 **#308**。
⚠️ `api/deps.py::get_schema_whitelist` 有同样的退化（管理面用，影响面小）⇒ 本轮不动。

### [x] O-7 语义治理 · 导入闸门（预览 / 冲突 / 草稿 / 审核）

**✅ 已全部落地（2026-10-26，批 A/B/C；与 O-8 同一张表、同一批）。**
- 批 A `1a3d014f`：`semantic_revisions` 表 + `semantic/revisions.py`（提交/通过/驳回/回滚，CAS）；
  迁移 `a3c4d5e6f7b8`（⚠️ 本地元库是 alembic 托管 ⇒ 先 `upgrade head`；服务器 create_all 自建）。
- 批 B `a7d08e80`：六个 CRUD + 导入全部过 `submit_change`；五个审核端点；审计带改前改后。
- 批 C：前端「提交审核」/ 页内回执 / 「待审核 N」面板 / 「历史 · rN」+ 回滚；`GET /semantic`
  增发 `review_enabled` / `pending_count`。
- 判据：`tests/test_semantic_revisions.py`（11 条 / 变异 A1~A9）、`tests/test_semantic_revisions_api.py`
  （6 条 / 变异 B1~B5 + C1~C2），全部变异如期红。
- ⚠️ **观感零验证 ⇒ 验证债 #315**；✅ `standard_code` 那条**已裁决不做**（理由见 §4「明确不做」）。


来源：2026-10-26 对照「商用 NL2SQL 语义治理」清单做的代码核查（19 项：3 达标 / 13 部分 / 3 缺失）。
本条合并清单里的 **I.3 导入预览+草稿**、**I.4 冲突校验**、**V.2 重复体检** —— 它们是**同一套东西**，
分开做会做三遍。

**现状（逐条带证据；⚠️ 前三条已被 O-10 修掉，见行内打勾）**

- ~~`POST /semantic/import` 逐行直接写库、逐条回 200，**没有预览/冲突提示/草稿态/审核**~~
  ⇒ ✅ 预览（`?preview=1`）、冲突逐行报、草稿/审核（`semantic_revisions`）**均已落**。
- ✅ **计数说谎已修（O-10#1，`9ed37f75`）**：`imported` 改成真实新增 + 多给 `skipped`。
- ✅ **别名冲突保存即拦（O-10#2，`4f64ab0e`）**：两条口径共用同一个词 ⇒ `409` + 报撞了谁；
  存量冲突由 `metric_lint` 的 `dup_surface` 报出。
- ✅ **`dup_code` 不再是死代码（O-10#2）**：`find_dup_codes()` 真扫 `standard_code`，
  `metric_lint` 的 `dup_code` 由它下发。
- ~~值域编码**跨实体唯一**~~ ⇒ ✅ **已裁决不做**（2026-10-26；本仓无此实体，理由见 §4）；
  ~~导入路径没调悬挂检测~~ ⇒ ✅ 已落（预览报 `dangling`，只报警不拦）。

**要做的**
1. ✅ **已落（2026-10-26，提交 `ab358fb0`）** 后端 dry-run：`POST /semantic/import?preview=1`
   只解析+校验、**一行不写库**，回 `add / skip / conflicts / dangling / errors / scan`；
   真导入走**同一份** `semantic/import_plan.plan_import`（⛔ 别让前端模拟校验）。
   列改成按**表头**取（旧实现按 `row[9]`，导出件插一列就整批错位）。
2. 四类冲突规则：~~别名跨实体唯一~~ ✅ **已落（保存时拦 + 导入时逐行报）**；
   ~~引用不存在的表/列~~ ✅ **已落**（导入预览报 dangling，只报警不拦）；
   🔴 **订正（2026-10-26 核查）**：值域编码（`standard_code`）**全仓没有这个字段** ——
   `find_dup_codes` 恒返回 `[]`（它自己的 docstring 写着「字段哪天真加上，这段自动开始工作」）。
   这一项不是「加个唯一校验」，而是新建一个实体。
   ⇒ ✅ **已裁决（2026-10-26）：不做，从本条删掉**，理由记入 §4「明确不做」。
   ⚠️ `find_dup_codes` 本身**留着不删**：它是「字段真加上时自动开始工作」的钩子，删了反而要重写一遍。
3. ✅ **已落** 草稿态：审核开时导入行落 `semantic_revisions`（`action=create`、共用 `batch_id`），
   正式三表一行不写；审核关时行为与历史逐字节一致（只是多一条 approved 记录）。
4. ✅ **已落** 审核上线：`GET /semantic/revisions/pending` + `approve` / `reject` / `rollback`，
   `semantic_review=100` 与提交权限 `semantic=60` 分开；驳回**必须**写理由。
   ✅ **权限值已拍板（2026-10-26）：`semantic_review = 100`（admin+）**，提交仍是 `semantic = 60`。
   🔴 若日后要抬到 200（只给超管），**两处必须同改**：`utils/permissions.py` 的键值
   **和** `semantic/revisions.py::needs_review` 里的 `actor_level < 100`（那是「自己提交的直接生效」的门，
   留 100 会让 admin 提交即生效、却无权审别人的改动）+ 用例里 `admin_client` 的期望。

> 🆕 **3 与 4 的设计已定稿**：见 [`semantic-change-review-design.md`](semantic-change-review-design.md)
> —— 与 O-8 合并成**一张追加式 `semantic_revisions` 表**（草稿/审核/快照/回滚/改前改后一次满足），
> **review 开关缺键=关**（默认开是破坏性变更），待审改动只存该表 ⇒ 天然不进提示词。

**判据（各配一条必红变异）**

| 用例 | 变异 |
|---|---|
| 预览不写库（跑完 store 行数不变） | 预览路径也调 `add_term` |
| 重名导入 ⇒ 报告 `skipped=1` 且 `imported=0` | 无条件 `imported += 1`（**就是现状**） |
| 两条术语别名相撞 ⇒ 保存被拒且报冲突位置 | 关掉别名唯一校验 |
| 草稿未审核 ⇒ 不进提示词 | 草稿也参与 `visible_to` |

**代价**：后端为主（新 staging + 校验函数）+ 前端导入面板改造 ≈ 2~3 轮。
⚠️ 与 O-8 共用「版本/状态」这一层存储 ⇒ 若同期做，先定存储形状。

---

### [x] O-8 语义资产的版本快照、回滚与审核流 —— ✅ **已落地**（设计稿：[`semantic-change-review-design.md`](semantic-change-review-design.md)）

**✅ 已落地（2026-10-26，与 O-7 同批）。** 与下面「要做的」有两处**刻意不同**（以实测为准）：

| 设计稿原话 | 实际落地 | 为什么 |
|---|---|---|
| 照 P1-1 范式「独立版本表 + 存旧值 + 按 (实体,租户,版本) 幂等」 | 一张**追加式** `semantic_revisions`，`payload`=目标全量、`before`=提交时正式值；**不做**幂等键 | 幂等键防的是「同一版本被写两次」，这里版本号是**算出来的**（`version_of` 数 approved 行），没有外部版本号可撞 |
| 「发布」与「编辑」拆成两个权限点 | 拆成 **提交 60 / 审核 100** 两档，未新增「发布」点 | 发布（`published`）是条目上的字段，不是动作；真正的分离需求是「谁改 / 谁批」 |
| 审计补结构化 delta | 审计文本用 `diff_summary`（`定义: 旧 → 新；…`），⛔ 不新增列 | `audit_logs.detail` 本就是 Text，加列要动三腿迁移，收益不成比例 |

判据与变异见上面的 O-7 块（A1~A9 / B1~B5 / C1~C2）；⚠️ 观感零验证 ⇒ **#315**。

**落地后补的五件（2026-10-26）**
- ✅ **审核开关的用户入口**：原本只能手写库 ⇒ 现在语义层配置工具条末尾一颗「口径审核：开/关」勾选框，
  `POST /semantic/review`（门 `semantic_review`，`{enabled}` 必填 ⇒ 漏传 422）。
  🔴 写 `Tenant.config` 是**读-改-写整包 + 按租户共享锁 + 行锁**（⛔ 整块替换会抹掉别的子键）；
  ⚠️ 关掉**不清 pending**。判据 `test_review_switch_endpoint_writes_and_keeps_other_config`，
  变异 D1~D3 全红。
- ✅ **「历史 · rN」点不动 / 与 ✕ 粘一起**（用户报的）：根因是标题行两个 `float:right` 不占父框高度
  ⇒ 溢出到父框下沿、被下方的输入框在绘制顺序上盖住；改 flex + `margin-left:auto`。
  连带修「面板在正文顶部、卡片在下面 ⇒ 打开后看不见」⇒ `scrollIntoView({block:'nearest'})`。
- ✅ **「有时候 admin 打开语义层配置，选了公安却没有分组目录」**（用户报的，独立缺陷）：根因是
  `GET /semantic` **没调 `store.ensure_loaded()`** —— `get_semantic_store()` 只创建/取**进程缓存**实例，
  `terms/metrics/relations/*_folders` 都是**普通属性不是 property** ⇒ 不加载就原样返回空列表，且**零报错**。
  「有时候」＝`GET /skill-packs` 的 `count_by_pack()` 会把同一实例顺带加载好 ⇒ **首开空、再开有**。
  同批补 `GET /semantic/dictionary`、`GET /semantic/export`（否则导出一份只有表头的工作簿还 200）、
  `POST /semantic/auto-discover`（不加载 ⇒ 每条外键都被判「还没有」⇒ 重复插入关联）；
  前端 `semantic-modal.load()` 改成**拉取失败要说话**（红条「空列表不代表没有数据」），⛔ 不再 `catch(e){}` 静默。
  判据 `tests/test_semantic_lazy_load.py`（冷缓存 = 清 `_stores`），变异 E1/E2 全红。⚠️ 观感零验证 ⇒ **#316**。
- ✅ **列表顺序：新加的排最上面**（用户报「新增的都没有顺序」）：原先 = **库的插入顺序** ⇒ 刚保存的那条
  沉在分组最末。改为 `folderItems` / `relationItems` 按 `created_at` **倒序**（⛔ 别按 id 排 —— id 是随机 hex）；
  并列（同秒导入）保持原顺序、`created_at` 为空的历史行排最后。⚠️ 观感零验证 ⇒ **#317**。
- ✅ **保存/提交成功后编辑窗口自动收起**（用户报「新增、提交审核之后窗口常驻」）：原先新增走
  「持续新增」= 清空字段但**留在原地**，审核开时尤其误导（待审条目不出现在列表里 ⇒ 屏幕上只剩空表单）。
  现在一律 `resetForm()`；提示走工具条下方的 `saveNotice`，不随表单消失。⇒ **#315 ⑫**。


来源：同上核查，对应清单 **III.3 版本快照回滚** + **III.4 编辑/审核/使用分离**。

**现状**
- `Metric.version` 是**口径版本号（自由文本）**，不是快照（[`store.py:71`](../src/octoever/semantic/store.py#L71)）；
  术语 / 指标 / 关联**没有任何历史**，改坏只能人肉改回。
- 审计只记动作文本：`更新指标: 名称 (id=…)`（[`routes_semantic.py:481`](../src/octoever/api/routes_semantic.py#L481)），
  **不记改前改后内容** ⇒ 满足不了「谁改了哪个同义词、改前改后是什么」。
- 权限只有一档 `semantic` = analyst+（[`permissions.py:27`](../src/octoever/utils/permissions.py#L27)），
  编辑与审核是同一批人。

**要做的**：照 **P1-1 提示词模板版本/回滚**的现成范式（独立版本表、存**旧值**、回滚 = 新版本 +
自留档、按 `(实体, 租户, 版本)` 幂等）扩到术语/指标/关联三张表；审计补结构化 delta
（字段名 + 前后摘要，⛔ 不记凭据类）；「发布」与「编辑」拆成两个权限点。

**判据**：① 改一条指标 ⇒ 生成一条旧值快照，可回滚且回滚后列表与库都变（**必红变异**：回滚只改库
不 `reload()`）；② 审计可读出改前值；③ 未发布改动对业务侧不可见。
⚠️ 🔴 `SemanticStore` 是**内存缓存 + 写穿透**，批量改库后必须 `reload()`
（[`store.py:647`](../src/octoever/semantic/store.py#L647) 的注释写了「点了卸载没反应」这个事故形）。

---

### [x] O-9 字段的维度 / 度量标签 + 聚合合法性闸门

**✅ 已落地（2026-10-26，与判据同批提交）。**

**同类的病有多危险**：`SUM(case_id)`、`AVG(delete_mark)` 这类写法**列是真的** ⇒ 老校验器一路
放行、SQL 跑得通、返回一个看起来正常的数字。幻觉列名会报错会被修复，语义错的聚合
**不会** —— 这是唯一一类「静默出错且看起来对」的失败。

**两层来路（人工只在第二层）**

| 层 | 实现 | 人工成本 | 提示词影响 |
|---|---|---|---|
| 自动 | [`column_roles.py::classify`](../src/octoever/validator/column_roles.py)：主键/外键 ⇒ `key`；数值 ⇒ `measure`；日期时间 ⇒ `time`；其余 ⇒ `dimension` | 0 | **零** |
| 人工 | 标注加 `role`（`measure/dimension/time/key`，见 `ROLE_VALUES`），弹层里「角色」一行按钮 | 只标自动层看不出的（`delete_mark`(int)、`status`(1/2/3)） | **只给标了的列**加一句，没标 ⇒ 逐字节不变 |

**闸门口径**（[`sql_validator.py::validate_aggregates`](../src/octoever/validator/sql_validator.py)）

- 只拦 `SUM / AVG / STDDEV* / VARIANCE* / MEDIAN` 打在 `key / dimension / time` 上；
  **`MAX / MIN / COUNT` 一律不拦**（它们对任何类型都有意义，拦了就是误伤）。
- 四条 fail-open（宁漏不误，与 O-6 同源）：没传角色表 / 表不在角色表 / 聚合参数不是裸列
  （`SUM(a+b)`、`SUM(CASE…)`）/ 多表未限定且判不准。
- 报错文案带**该表最多 3 个可度量列**，让模型下一步能改对。
- `validate(..., column_roles=None)` 缺省 ⇒ 与历史逐字节一致（老调用点零改动零风险）。

**三条接线红线**

1. 🔴 角色表必须从**已按列级权限裁过**的 `_visible` 构建 —— 拿原表会让被隐藏的列在这层「复活」
   （报错文案会说出隐藏列存在）。
2. 🔴 `apply_overrides` **只覆盖已存在的表/列**，⛔ 不「补」新条目（同上，ACL 泄漏）。
3. 🔴 降级态（读 schema 抛异常）必须**连同角色表一起清空** —— 否则半份角色表会拿
   「查不到角色」当「度量」，与半份白名单是同一个事故形。

**装置**：[`tests/test_column_roles_aggregate.py`](../tests/test_column_roles_aggregate.py) 12 条
（分类 / 三种拦截 / 四种放行 / 标注覆盖双向 / 提示词字节 / CSV 往返 + 老文件 / 管线端到端
`SELECT SUM(id) FROM users`），4 条变异**全红**：A1 闸门不看角色、A2 管线收表不接线、
A3 覆盖不上、A4 提示词忽略角色。

**真实数据**：21 条用例批 `99bda84734154b8d8ee24a30e4f766a0`，闸门**触发 0 次**（零误伤；
该集合里本来就没有聚合误用 ⇒「拦得住」靠单测证明，⛔ 别把零触发读成没生效）。

**未验**：标注弹层新增的「角色」按钮行（观感 + 保存/清除往返）⇒ 登记
[`pending-browser-verification.md`](pending-browser-verification.md) **#312**。

<details><summary>原始登记（2026-10 核查）</summary>

来源：同上核查，对应清单 **II.2**。这是「降低幻觉」那一侧**唯一**缺失的地基。

**现状**：字段标注只有 `description / enum_values / range`（[`column_annotations.py:37`](../src/octoever/utils/column_annotations.py#L37)）；
全仓无 `dimension` / `measure` 概念；校验器只判表/列**存在性**，不会拦住 `SUM(id)` 这类
「列存在但语义非法」的写法。

**要做的**：标注加 `role`（`dimension` / `measure` / `time` / `key`，**缺键 = 不拦**）；`prompt_block()`
按 role 输出一句类型提示（缺键 ⇒ 提示词**逐字节不变**）；校验器加一条
「对 `dimension`/`key` 列做 SUM/AVG/STDDEV ⇒ 报错并给最近的可度量列」。

**判据**：① 标注为 key 的列被 SUM ⇒ 拦下；② 未标注列的聚合**一律放行**；
③ 没有任何标注的空间，提示词与今天逐字节相同。三处各一条必红变异。

</details>

---

### [x] O-10 语义治理 · 便宜项（一天量级，可散着做）—— ✅ 5/5 全落（2026-10-26）

1. ✅ **已落（2026-10-26，提交 `9ed37f75`）** `/semantic/import` 的 `imported` 改成真实新增，
   并多给 `skipped`（同名跳过数）；前端 toast 补「跳过 N 条同名」（照预设包那份语义，见 O-7）；
2. ✅ **已落（2026-10-26，提交 `4f64ab0e`）** 别名 / 名称冲突的最小校验：保存时拦**新**冲突
   （`409` + 撞了谁），更新只在 `name`/`aliases` 变动时查（否则「只改分类」的批量移动会被
   存量冲突卡死）；别名与名称共用一条词表（`semantic/conflicts.py`）。存量冲突进指标体检
   （`dup_surface` / `dup_code` 两类 warn）。⚠️ 顺手修了前端 `save()` 不看 `r.ok` ⇒ 409 被当成功、
   表单被清空。
3. ✅ **已落（2026-10-26，提交 `a9af5fb8`）** 悬挂检测（`semantic/dangling.py`）：指标
   `default_table` / 关联 `from_col,to_col` / 术语 `sql_fragment` / 字段标注 指向已删表或已删列
   ⇒ warn，进 `/semantic/lint` 与 `/column-annotations/lint`。
   🔴 判据只认「明确的表名」与「前半段是已知表的 `表.列`」——前半段不是已知表的一律不判
   （可能是 `库.表` / 别名 / 巧合），裸列名不判。⚠️ **空结果 ≠ 安全**：两个接口都回
   `scan.{tables,failures}`，界面把扫描范围与失败原因原样显示。
   ⚠️ **没用 `collect_refs` 反查**：它给的是「这行 SQL 提到了哪些表」，方向相反（要从配置里的
   手写名字出发），所以另起了 schema 内省（走连接器缓存）。
4. ✅ **已落（2026-10-26，与 O-13 同批）** 评估页失败条目加**跳转 + 归因**：
   `static/nl2sql-eval.html` 条目上标「无匹配术语 / 指标未命中 / 校验失败」，
   并链到语义层（`/?open=semantic`）与字段标注页（`/column-annotations`）；
   术语数由 pipeline 响应的 `semantic_terms` 带出（**三态**：0=没匹配到 / NULL=解析失败）；
5. ✅ **已落（2026-10-26，提交 `a9af5fb8`）** 表结构变更提示：数据地图 `refresh=1` 时比对
   前后表/列**集合**（不报类型/注释变化 —— 内省口径不稳定，报出来全是噪音），响应多一个
   `schema_changes`，页面弹一条琥珀提示（页内，⛔ 不用 toast）。
   🔴 基线**只读已在缓存里的那一份**（`_cached_tables`，⛔ 不触发内省）：冷缓存下
   `get_all_tables_info(use_cache=True)` 会自己内省并写时间戳 ⇒ 刷新前后同一份数据被比成
   「每张表都是新加的」。没基线 ⇒ `None`，界面不显示那块。
   ⛔ 仍不做后台告警（没有「发现变更」的扫描器，先别假装有）。

### [x] O-11 链路观测 · 召回与 Schema 选择的内容埋点（A 批 · **O-12/O-13 的前置**）

来源：2026-10-26 对照「NL2SQL 推理链路」五段拆解做的核查。今天**阶段有指标、内容没有**：
`schema` 事件只带耗时（[`pipeline.py:631`](../src/octoever/api/pipeline.py#L631)），阶段直方图只有
`(tenant, stage)` 两个标签 → 「召回了哪几张表、得分多少、裁掉了什么」**一处都没记** ⇒
召回率 / Schema 准确率**算不出来**，后面所有归因与调优都只能凭感觉。

**要做**
1. `schema/retriever.py::retrieve_prompt` 改为可返回 `(prompt, sources)`；`sources` 带
   `{表名, 得分, 来源(vector/fallback)}`。✅ 全仓只有 `pipeline.py:589` 一个调用点。
2. `schema` 事件加 `tables`（表名 + 得分）与 `trimmed`（裁剪前后列数）；**降级路径也要发**，
   带 `status:"degraded"`。
3. 指标只记**数量**：候选表数、裁剪前后列数（直方图）。
4. 同批回答「从哪个屏看」——⛔ 只发事件不给看处 = 这批没有可见收益。

**判据（各配必红变异）**
① 正常召回 ⇒ 事件里 `tables` 非空且张数 = `top_k` 内实际表数；
② 向量失败走降级 ⇒ `status:"degraded"` + `tables` 仍有 15 张内的清单（⛔ 不是空表）；
③ 指标家族不出现表名标签（防基数爆炸）。

**🔴 风险与约束**
- ⛔ **表名绝不进 Prometheus label**（`(tenant, stage)` 之外的维度会按租户×表数爆炸）；
- ⛔ **列名绝不进事件**：列级 ACL 的纪律是"模型看不见"，日志面同样适用 ⇒ 只发表名/得分；
- ⚠️ 降级时若不打点，看板上会读成「召回 0」——本仓反复踩的「空 ≠ 0」。

**代价**：后端 2 处 + 前端展示 1 处 ≈ 半天~一天。

**✅ 已落（2026-10-26，提交 `7ba69220`）** —— 与上面四条判据逐条对应：
- `SchemaRetriever.retrieve(..., trace={})` 填 `trace["tables"]`（`{table, score, via}`）；
  得分优先精排分，没精排回落到余弦相似度，FK 补的表 ⇒ `None`（⛔ 不填 0）。
- `retrieve_prompt(..., with_sources=True)` 返回 `(prompt, sources)`，**缺省仍是纯字符串**
  ⇒ 老调用点与测试替身一字不改；流水线侧连「替身只回字符串」的形状也兼容。
- done / 降级两分支都发 `tables` + `trimmed{before,after}`；降级仍带 15 张内清单。
- 指标只记数量：`nl2sql_schema_recall_tables{status}` / `nl2sql_schema_columns{phase}`
  （表名 ⛔ 进 label；列名 ⛔ 进事件）。
- **看处 = 查询页「过程」面板 Step 1**：「召回 N 张表：a、b、c…，列 120→118」。
- 判据 4 条、变异 V1~V4 全红；⚠️ 前端那一行**未人工验** ⇒ `docs/pending-browser-verification.md` #305。

---

### [x] O-12 自修复开关 + 重试上限（B 批 · ⚠️ **这不是熔断**）

**现状**：`_repair_and_fix` 里 `retry_count = 1` **硬编码**（[`pipeline.py:195`](../src/octoever/api/pipeline.py#L195)）；
没有开关、没有按租户分档、不区分「可修 / 不可修」。边界本身是对的 —— 修复只用同一份
`schema_table_names` / `schema_columns` 重校验，**不会扩召回**。

**要做**：开关 + 上限落 `settings_registry`（🔴 每个新字段**必须补 `desc`**，否则闸门红）；
默认值 = **开 + 1 次**（与今天逐字节一致，⛔ 默认关掉等于发布即回归）；上限 >1 时同时给
**单请求时间/token 预算**；`eval_mode` 下必须可复现。

**判据**：① 关掉后不再走 LLM 修复（规则修复仍在）；② 上限=1 时行为与今天逐字节相同；③ 注册表 desc 闸门绿。

**🔴 纪律**：开关判在 `_repair_and_fix` **函数内部** —— 它被「多候选」与「缓存命中重生成」两条路
共用（[`pipeline.py:186`](../src/octoever/api/pipeline.py#L186) docstring 明写），⛔ 别在两个调用点各写一遍。

**✅ 已落（2026-10-26，提交 `53a07c6f`）**：
- 两个字段进注册表并补了 `desc`：`sql_fix_enabled`（默认 **True**）、`sql_fix_max_retries`（默认 **1**）
  ⇒ 出厂行为与历史**逐字节一致**；`hot` + `writable`。看处 = **平台配置 → 查询与执行 › 执行与防护**。
- 闸门在 `_repair_and_fix` **内部**；规则表名修复**不受开关影响**（只关 LLM 那半）。
- 上限 >1 时循环，且**模型给出同一句 SQL 就停**（⛔ 不空转到上限）；每轮用上一轮产出重建修复 schema。
- `retry_count` 语义保持「进过修复路径」（`was_fixed` 用它）⇒ 关掉或上限 0 时为 0。
- 判据 4 条、变异 V1~V3 全红（V1 闸门不看开关 / V2 上限硬编码 / V3 desc 为空）。
- ⚠️ `eval_mode` 下可复现靠「同一批用同一份全局配置」，本批没做逐请求快照 —— 归 O-14 一起复核。

**⚠️ 它不满足「可熔断」**：开关是人按的，熔断是"连续失败自动打开 + 冷却 + 半开试探" ⇒ 见 **O-15**。

**代价**：半天。

---

### [x] O-13 失败根因归因（C 批 · ✅ 已落 2026-10-26）

**现状**：置信度有六类信号（表/列/join/执行/结果/语义判断）与空结果诊断，但**没有映射成
「召回漏表 / 裁剪错误 / 语义配置缺失 / 幻觉 / DB 报错」**，也没接治理侧；评估页 `match_detail`
只有对错，`nl2sql-eval.html` 里 grep 不到任何 `semantic` 链接。**与 O-10#4 是同一件事，合并做。**

**要做**：用已有信号映射五类 + **`unknown` 档**（⛔ 不许多类硬塞）；评估页条目标签 + 跳转；
与 O-10#4 一次改完。

**判据**：① 表名不在 schema 且**不是**降级态 ⇒ `recall_miss`；② 处于降级态 ⇒ **必须 `unknown`**
（⛔ 不许判成 recall_miss）；③ 校验失败但表列都在 ⇒ `hallucination`。

**🔴🔴 最大风险 = 归错因会让人改错地方**：schema 内省失败会让真实表被判幻觉，若归因成
「召回漏表」，运营去加同义词，真问题（O-6）没人碰。**O-6 不落，本条的标签是带毒的。**
✅ O-6 已落（2026-10-26）：降级态现在由 `schema_degraded.reason` 带出来 ⇒ 本条有
`unknown` 档的**输入端**了；判据②可以直接读它。

**代价**：一天（含 O-10#4 的页面部分）。

**✅ 已落（2026-10-26）** —— 11 用例 / 变异 **V1~V8 全红**
（`tests/test_nl2sql_eval_cause.py`）：
- **分类器** `nl2sql_eval.classify_cause()` 是**纯函数**，一条失败只出一个档：
  `recall_miss` / `hallucination` / `exec_error` / `result_mismatch` / `unknown`；
  `""` = 这条没失败，或只有标准侧不可用（压根没测到模型，⛔ 别记成模型的失败）。
- **顺序即判据**：降级态第一（`schema_degraded` 非空 ⇒ 一律 `unknown`）；
  然后表名缺失 ⇒ `recall_miss`；再列名缺失 ⇒ `hallucination`；其余 `unknown`。
  语法错误**不硬塞**成幻觉（V4 守）。
- **文案耦合是有意的**：两条判据用例**喂真 `SQLValidator` 输出**，
  改校验器错误措辞会让归因用例变红，而不是静默退化成 `unknown`。
- 落库三列（迁移 `e9f0a1b2c3d4`，幂等）：`cause` / `cause_detail` / `semantic_terms`；
  `models/utilities.py::ensure_nl2sql_eval_tables` 同步补列（服务器不跑迁移，
  只走这一条，V8 守）。三列全可空 ⇒ 旧批次是 NULL，⛔ 别当 `''`/`0`。
- **输入端**：`semantic_terms` 由 pipeline 响应带出（`0` = 匹配不到，`None` = 语义解析
  失败，V7 守）；降级态读 `out["schema_degraded"]`（V5 守）。
- **页面**：`static/nl2sql-eval.html` 条目上「归因徽标（`title`=原因一句话）」+
  治理提示链接（`无匹配术语`/`指标未命中` → `/?open=semantic`；`校验失败` →
  `/column-annotations`），**只对没答对的条目**显示；`app.js` 新增 `?open=semantic`
  分支（门在组件与接口层，非管理员看到「无权限」而不是打不开的页面）。
- ⚠️ 页面观感与跳转未人工验 ⇒ 验证债 **#309**。
- ⛔ 没做「裁剪错误」这一档：现有信号里**列被裁掉**与**列本来就没有**分不开
  （白名单是裁后集合），硬判就是 O-13 自己警告的「多类硬塞」。等有裁前列集
  或 `schema` 事件带逐表裁剪量再补。

---

### [x] O-14 提示词约束补齐（D 批 · ✅ **规则 10 已转正 2026-10-26 / 规则 11 留灰度**）

**现状**：`builtin_zh` 只有 7 条规则（[`prompt/store.py:110-130`](../src/octoever/prompt/store.py#L110)），
其中只有「严禁编造表/列」与「GROUP BY 合规」；**没有**禁 `select *`、禁 DDL/DML（提示词层）。

**要做**：补这两条。**另外两条现在做不到，⛔ 别硬写**：枚举转编码（缺「值域别名→编码」映射，
写进提示词只会让模型更爱编）；敏感字段加脱敏函数（本仓在**结果出口**脱敏，比 SQL 函数强，⛔ 别改回去）。

**判据**：① 灰度 10% 分流生效（未命中灰度的一侧提示词逐字节不变）；② 同一评估集前后对比有数；
③ 语料里不存在 `select *` 与规则自相矛盾。

**🔴🔴 风险**：改系统提示词 = **改前缀缓存** ⇒ 上线当天全体租户缓存命中归零、成本与时延双尖峰。
必须走 P1-2 的灰度；必须先扫 fewshot 语料（示例里若有 `select *`，提示词与示例打架）。

**代价**：一天 + 一次评估重跑。

**⚠️ 2026-10-26 已落（灰度机制 + 语料清理；判据 ② 待定）**：

- **先跑判据 ③**：`fewshot_examples`（37 条）里原有 **3 条** `SELECT *` ——
  `dd1d91a54a`（`SELECT * FROM case_suspect;`）、`f195adebf3`（`crawl_9740e6`，`LIMIT 10`）、
  `f79fddd7af`（`case_account`，带 `delete_mark`）。三条都改成**显式列**，并且
  **先改库、再 upsert 索引**（「索引是尾沿」）；复查 `lower(sql) like '%select *%'` = **0**。
  ⚠️ `f195adebf3` 引用的 `crawl_9740e6` 现在**库里已不存在**（爬虫建的临时表被删）——
  这条示例仍在教模型一张幻影表，建议后续**删行**（本批只去 `select *`，没删数据）。
- **🔴🔴 灰度对象只能是 `builtin_default`**：`PromptTemplateStore.update()` 对内置模板
  **直接 `return None`**（[`prompt/store.py:419`](../src/octoever/prompt/store.py#L419)，`:496`/`:561` 同理）
  ⇒ 空间**无法**把 `builtin_zh` 设为默认，新空间 `get_default()` 恒为预设第一个（`builtin_default`）。
  而 `prompt_gray.save()` 又只收内置 id ⇒ **灰度覆盖不到任何用自建模板的空间**
  （本实例主空间 `default` 的默认模板就是自建的 `ebeca2796949`「无言乱去」）。
  ⇒ 账本原话「灰度 `builtin_zh`」在本仓**不可达**，按 `builtin_default` 落地。
- **落法**：新建试点空间 `pilot_prompt`（空空间、不绑数据源），灰度 `builtin_default`，
  白名单**只有它**；候选正文 = 稳定正文 **+ 两条规则**，`candidate.replace(RULES, "") == stable`
  逐字节可验（只插不改，缓存影响面 = 纯新增）。
- **判据 ①（实测）**：`tenant_demo` / `t_cat`（同用 `builtin_default`、**不在**白名单）正文
  sha256 指纹 `a2802d29669101ac` **前后一致**；主空间（自建模板）指纹不变；
  `pilot_prompt` 拿到候选（比稳定版多 441 字符）。
- **规则措辞两处订正（⛔ 别照账本原话写）**：
  - `SELECT *` 必须留 **`COUNT(*)` 例外** —— 不留会把最常用的计数查询一起打掉；
  - **DML 不能一票禁**：`SQLExecutor.is_dml()` 把 DML 与 DDL 都判成写操作、走**人工确认**
    （[`api/pipeline.py:1105`](../src/octoever/api/pipeline.py#L1105)）⇒ 规则写成
    「默认只生成 SELECT；用户明确要求改数据时才 INSERT/UPDATE/DELETE（会进人工确认）；
    任何情况都不出 DDL」。
- **判据 ② 未做，且本实例上两条路互斥**：重跑评估要 LLM + 有数据源的空间；有评估集的正是主空间，
  而它用自建模板 ⇒ 灰度够不着。可选 ⓐ 主空间临时切回 `builtin_default`（切回本身也是一次提示词
  变化，前后对比会混入这个变量）；ⓑ 给试点空间配数据源 + 评估集（干净，但要复制数据源）。
- **判据 ②（2026-10-26 实测：试点空间 21 条 × 两批，同一评估集同一数据源）**：
  - 稳定版：`judged=20 / matched=7 / accuracy 0.35`，exec_rate 0.90，cols_rate 0.1667，avg 6757ms
  - 候选版：`judged=20 / matched=7 / accuracy 0.35`，exec_rate 0.95，cols_rate 0.1579，avg 6406ms
  - **规则确实打上了**（不是"开着没生效"）：19/21 条 SQL 逐字节不同；稳定版里有 1 条裸
    `SELECT * FROM case_info ORDER BY case_id LIMIT 3`，候选版 **0 条**（改成显式列）。
  - **净效果 = 0**：逐条 6 处翻转，3 好 3 坏 —— `里面有多少条数据` / `哪个分类的总流入金额最高` /
    `各分类的total_out_flow总和` 由中变错；`各分类的总入流量最大` / `哪种账户类型贡献的流入最多` /
    `各风险等级的账户总数` 由错变中。⇒ n=20 下这是噪声，**看不出正确性收益**；
    `SELECT *` 那一条是**可测的正向**。
  - 口径校准：13 条 mismatch **全部** `cols_match=0`，但 `compare_results` 对列名/列顺序差异是
    容忍的（按名字重排后比行）⇒ 判错的都是**列数不同或行值不同**，0.35 是真实难度，不是口径缺陷。
- ⚠️ 端到端未验 ⇒ 验证债 **#310**（其第 ⑥ 条即判据 ②，现已出数）。

**✅ 判决与转正（2026-10-26，按判据 ② 分条处置）**：

- **只把 `SELECT *` 规则转正**，落 [`prompt/store.py`](../src/octoever/prompt/store.py) 的
  `BUILTIN_SYSTEM_PROMPT` = **规则 10**（`Never use \`SELECT *\` except inside aggregate functions
  such as \`COUNT(*)\``），常量上方加注释写清「为什么转正 / 为什么 `COUNT(*)` 例外不能删 /
  另一条候选证据不足别抄进来」。
  ⚠️ 理由只写进 **Python 注释**，⛔ 不写进提示词字符串本身 —— 那段会被原样喂给模型。
- **DDL/DML 那条（规则 11）留在灰度里**：判据 ② 只能证明「`SELECT *` 被压到 0」，
  n=20 且净正确率 0 ⇒ 没有证据支持第二条。现候选正文 = 稳定正文 **+ 规则 11 一条**（+242 字符），
  试点空间实测「规则 10 只出现一次、规则 11 只多一条、`tenant_demo` 不受影响」。
- **装置**：`tests/test_prompt.py::TestSelectStarRulePromotion`（2 条）+ 变异 `P1`（删 `COUNT(*)` 例外）/
  `P2`（把 DDL 规则顺手抄进稳定模板）**双双如期红**、逐字节还原后复跑 20 passed。
  🔴 为什么必须新加断言：老的 `test_get_default` 判的是 `tpl.system_prompt == BUILTIN_SYSTEM_PROMPT`
  —— **自引用**，常量怎么改它都绿，改提示词这件事它一个字都判不了。
- 🔴 **缓存影响面**：改内置模板 ⇒ **用 `builtin_default` 的空间**前缀缓存从「规则段」起整块失效
  （新增在规则列表尾部，前段 schema/dialect 不变）；**用自建模板的空间零影响**（本实例主空间
  `default` 就是自建的 `ebeca2796949`）⇒ 这次不是「全体租户归零」。
  灰度**仍开着**（试点空间 = 稳定 + 规则 11），按需关闭：`prompt_gray.save("", [], "", "")`。
- 遗留：`f195adebf3` 那条示例引用的 `crawl_9740e6` 是幻影表（见上），仍待删行。

---

### [x] O-15 NL2SQL 链路断路器（独立项 · **✅ 已落（2026-10-26）**）

**现状**：熔断只在 `mcp_ext/breaker.py`（外部工具）。NL2SQL 链路上**没有任何**计数器或短路：
数据库连续报错、修复连续失败、召回服务挂掉，全都只是每次各失败一次。

**要做**：照 `mcp_ext/breaker.py` 的形状（阈值 + 冷却 + 半开试探 + 指标 + 设置热读）做一个
查询链路的断路器：连续 N 次执行报错 / 修复失败 ⇒ 短暂短路并给用户人话原因。
⚠️ 只短路**链路**，⛔ 不要影响单次查询的其它阶段；半开期间**限流**而不是全放。

**判据**：① 连续失败达阈值 ⇒ 打开且有指标；② 冷却后半开只放一个请求；③ 成功一次即复位。

**代价**：一天~一天半。

**✅ 已落（2026-10-26）**：
- 新模块 [`api/nl2sql_breaker.py`](../src/octoever/api/nl2sql_breaker.py)：阈值 + 冷却 + 半开试探 +
  `snapshot()` + 设置热读，纯内存、进程内、不落库（同 `mcp_ext/breaker.py` 的语义）。
- **两条腿分键**：`llm` 键 = 租户（模型接入按空间配置）；`execution` 键 = `租户|数据源`（坏的是那个库）。
  ⛔ 合成一个计数器会让「模型偶发超时」把好好的数据库一并停掉。
- **接缝**：
  - 模型腿：`pipeline._llm_call()` 包住「编辑生成 / 多候选 gather / DML 修复 / LLM 修复」四处；
    闸门在 `if not from_cache` 内、`metric_first_sql` 之外（缓存命中与指标优先**不经过模型**，照旧可用），
    打开时抛 `HTTPException(503)`；SSE 侧 `code` 由 `module_disabled` 细分为 `breaker_open`。
  - 执行腿：Step 7b0 先 `allow()`，打开时**不执行**、`execution_error` 给人话原因（`reason: breaker_open`）。
- **🔴 半开限流**：用 `allow()` 发**一张试探许可**（`_probe_at`），第二个并发调用仍被拒；
  许可超过一个冷却周期未回报视为丢失（防线程死掉把链路焊死）。⛔ 照抄 `mcp_ext` 的
  「冷却到期就全放」在并发入口上等于把恢复瞬间变成小雪崩。
- **⛔ 不计 SQL 质量**：模型腿只收调用异常；执行腿**不计成本防护拦截**（`cost_guard_info` 非空时不记），
  DML 待审批同样不算。
- 指标：`nl2sql_breaker_open_total{leg}`（跳闸次数）+ `nl2sql_breaker_rejected_total{leg}`（被短路次数）；
  ⛔ label 不带租户/数据源/表名。看处 = `/metrics` + 日志 `[nl2sql] leg=... key=...`。
- 三个旋钮进注册表并补 `desc`（`nl2sql_breaker_enabled` 默认 **True**、`failures` **5**、`cooldown` **60.0**），
  `hot` + `writable`；看处 = **平台配置 → 查询与执行 › 执行与防护**。
- 判据 4 组 + 变异 **V1~V7 全红**（半开全放 / 试探失败重攒 / 成功不清零 / 执行段不看熔断 /
  LLM 不记账 / 总开关失效 / desc 为空）。
- ⚠️ 界面未人工验 ⇒ 验证债 **#307**。

---

### [x] O-16 修复路径的表名提取对「带围栏的原始输出」永远失败（成本项）—— ✅ 2026-10-26 落地

**结论**：根因比原描述更窄，已核实并修掉。实测形状是**尾部残留围栏** `'SELECT * FROM orders\n```'`：
`LangChainSQLAgent._extract_sql` 的「按行收集」分支 `started` **粘性** ——
模型输出「说明 + ```sql + `--` 注释开头 + SELECT」时，代码块正则那条路因
`_looks_like_sql("-- …")` 为假而放弃，首行说明与 ```sql 被跳过，**尾部 ``` 却收进来**。
（纯围栏 ```` ```sql … ``` ```` 同样失败，因为 `get_referenced_tables` 内部一点不清洗。）

**修法**：`api/pipeline.py` 新增 `_strip_sql_fence()`，**只**在 `_build_fix_schema` 那一次
`get_referenced_tables` 调用前剥围栏；⛔ 没动 `validate()` / `validate_tables()` 的清洗路径。
⚠️ 尾部**普通文字**（`'SELECT …\n以上是 SQL'`）同样解析失败，但需要猜 SQL 结束位置 ⇒
**不治**，继续走 fail-safe 回退（`_strip_sql_fence` docstring 已写明）。

**装置**：`tests/test_repair_schema_fence.py` 5 条（含对照组「干净 SQL 本来就通」）
+ 变异 F1/F2/F3 **全部如期红**、逐字节还原后复跑 5 passed。

**判据③ 已出数**（2026-10-26，真实评估集 `aff6e9f1…`，21 条，run `0151ac02…`，
label「O-16 修复后 · 探针」；探针在**同一批、同一批 SQL** 上同时量新旧两种行为）：

- 修复路径被调用 **18 次**，18/18 的入参**都带尾围栏**（这就是它在线上必然命中的原因）；
- 旧行为（不剥）18/18 返回 `[]` ⇒ 每次都回退完整 `schema_prompt`；
- 新行为：生产侧 `get_referenced_tables` 返回空 **0 次** ⇒ `SQL 表名提取失败` warning **0 条**
  （上一批同样 21 条里是 ~19 条）；
- 修复提示词长度：**827 / 2311 / 3750** 字符，对应回退长度 **9819 / 10456 / 10651** ⇒
  降 **70%~92%**，与设计目标「~10k → ~2-3k」吻合。
- 同批健康度（不是本单结论，只作对照）：judged 20 / matched 8（40%）· exec_rate 95% ·
  `from_cache` 0。
- ⚠️ 探针脚本是 `/tmp` 一次性的，未入库；`O-16 冒烟`（2 条，0%）是同一会话的冒烟批次，
  留在评估历史里**不计入**上面任何结论。

<details><summary>原始登记（保留）</summary>

**现状**：`api/pipeline.py:142` 用 `get_validator().get_referenced_tables(sql)` 给**修复提示词缩表**；
`validator/sql_validator.py:569` 在 `sqlglot.parse` 失败时只 `logger.warning` 然后 `return []`。
而这条路径的入参是**模型原始输出**（带 ` ```sql ` 围栏）⇒ 解析必失败 ⇒ `refs=[]` ⇒
`_build_repair_schema` 走「解析失败 / 无相关表」回退**完整 schema_prompt**。

**后果**：设计里「从 ~10k 字符缩到 ~2-3k」的优化**从未生效**，每次修复的上下文是设计值的几倍
（纯 token 成本，**不影响正确性** —— 回退是 fail-safe）。零报错，只有日志里一串 warning。
证据：2026-10-26 一次 21 条评估批次里该 warning 出现 **~19 次**，日志里被解析的 SQL 末尾都能看到围栏。

**判据**：① 先钉现状：拿一条带围栏的 SQL 调 `get_referenced_tables` ⇒ 返回 `[]`；
② 剥围栏（或直接传清洗后的 `sql`）再调 ⇒ 返回真实表名；
③ 一次真实评估批次里该 warning 计数从 ~19 降到 0，且修复路径的提示词长度相应下降。

**⛔ 注意**：只改**这条调用**的入参，⛔ 别动 `validate()` 自己的清洗路径（那是另一条路，
改错会让校验整体失效）。

</details>

---

### 看板 / 报告两条出口（BR 批）—— 2026-10-28 登记

📐 [`docs/board-report-outlet-design.md`](board-report-outlet-design.md)。
**定位**：看板侧 = **草稿件**（选卡 + 提示词模板 + 裸 LLM 拼文本），调度侧 = **正式件**
（槽位 + 骨架 + 证据链 + 归档 + 定期）。两条都留，⛔ 不合并，但要定贵贱、补闸门。

- [x] **BR-1 看板日报取数补身份**（P0，**0.5–1 人日**，安全项、与产品取舍无关）—— ✅ **2026-10-28 已落（未提交）**
  🔴🔴 原状：`email_scheduler.py:213-217` 用 `get_executor(tenant).execute(card.sql)` —— **没有用户身份**
  ⇒ RLS / 列级权限 / 脱敏 / 成本闸一条都不走，界面上裁掉的行列邮件里全在且静默。
  🔴🔴 **顺带挖出一个更早的静默缺陷**：`EmailScheduler.__init__` 只用 `tenant_id` 拼路径、
  **没存成字段**，而 `send_daily_report` 里 `get_board_store(self._tenant_id)` 每次都抛
  `AttributeError`，被 `except` 吞成「看板数据加载失败: …」⇒ **每一天的日报都没有卡片数据，
  界面上配的看板一次也没进过邮件，且不报错**（权限洞因此从未真正跑到）。已修 + 回归断言。
  - [x] 抽 `utils/curated_exec.py::run_sql/run_card`，`/execute-curated`（`routes_query.py`）与后台**共用一份**
  - [x] `PUT /email-schedule` 经 `set_identity(u)` 记 `saved_by`（⛔ 不进 `_ALLOWED_EMAIL_KEYS`）；身份 = `board.owner → saved_by`（后者为「前者不可用」时的回落，日志 + 脚注可见）
  - [x] 都解不出 ⇒ **不发** + 审计 + 通知空间管理员（⛔ 不回落系统身份）
  - [x] 日报脚注「按「<username>」的数据权限统计」；另补：卡片 >8 张写总数、单卡失败写原因、行数截断写总数
  - [x] 用例 `tests/test_email_daily_identity.py`（12 条 / 变异 **6/6** 红）；`test_execute_curated`+`test_rls_api` 的替身打点移到 `curated_exec.get_executor`（实现搬家的必然）
  - [ ] ⚠️ **验收（未做）**：配一条 `datasource="*"` 的 RLS 规则 ⇒ 日报行数 = 界面行数（要真 SMTP，登记 #330）
  - [ ] ⚠️ 既有部署的 `email_schedule.json` **没有 `saved_by`** ⇒ 需管理员在设置页**重存一次**（否则：看板有策展人仍能用；无主看板会 fail-closed 并通知）
- [x] **BR-2 看板报告「不许裸算」**（P0，0.5 人日）—— ✅ **2026-10-28 已落（未提交）**，全在 `board.html`
  - [x] **如实说截断**：每卡带一句数据完整性说明（`_cardDataNote`）。
        🔴 关键订正：`row_count` 是**已返回**的行数、`truncated` 只表示"还有更多" ⇒
        **确切总数谁也拿不到** ⇒ 服务端截断时只能写「确切总数未知」，⛔ 不许编一个数；
        缓存路径（没带 row_count）写「服务端行数未知」。原登记里的「前 30 行，共 N 行」
        只在 N 真的知道时才成立。
  - [x] `{truncated}` 变量 + 报告模板专用变量组 `reportVars`（`{count}` / `{sections}` / `{truncated}`）；
        ⚠️ 单卡分析不替换这几个键 ⇒ ⛔ 别混进 `promptVars`
  - [x] 硬闸「⛔ 不许做任何计算」**追加在模板替换之后**（`state._NO_CALC`）——
        模板是用户可编辑的，写在模板里等于可以删；默认 4 个报告模板 + `addTmpl` 新建默认值里
        也各写了这句（让人看得见、不会以为能删）
  - [x] 正文首行自动元信息（生成时间 / 来源看板与卡数 / 数据完整性 / 「数字未经核对，不能作为对外口径」）——
        🔴 进**正文**而不是页脚：导出 PDF/Word 走的是另一套拼装，写页脚等于导出的文件里没有这句话
  - [x] 弹窗顶部**常驻**琥珀条（`.rpt-draft-note`，浅/深两套写死成对颜色）+ 写明出路（正式件去「智能调度 › 报告」）
  - [x] 单卡分析（`analyzeCard`）同样处理：静默切 100 行改成分明写出来 + 同一条硬闸
  - [x] 判据 8 条（`tests/test_board_report_honesty.py`）+ 变异 **M1~M9**（9/9 如期红、逐字节还原、复跑 8 passed）
  - 🔴 **顺带修的三处谎报/坑**：① `/api/v1/analyze` 不看 `r.ok` ⇒ 500 时正文空着却写「生成完成」；
        ② `state.reportFormat = fmt` 在 `var fmt` 赋值**之前**（提升成 undefined）⇒ 选了 HTML 模板也按
        Markdown 预览、满屏标签；③ `board.html` 的 `</html>` 之后挂着一坨孤立的模板碎片（历史残留，已切掉）
  - [ ] ⚠️ **已知未修（不在本项范围）**：分析模板「公文分析」的提示词用了 `{sections}`，而
        `analyzeCard` 不替换它 ⇒ 那一条会把 `{sections}` 原样发给模型
  - ⚠️ 提示词没有代码闸 ⇒ 只治"骗人"，不治正确性；正路是 BR-3
  - ⚠️ 界面零验证 = **#334**
- [x] ✅ **BR-3 看板 → 正式报告**（2026-10-29 落地，未提交）
  - [x] `POST /api/v1/reports/from-board`（挂 `_GATE`）；逐卡 `run_card` 以**本人**身份重算
        （⛔ 不读 `board_card_result` 缓存）→ `results`（`qid=card:<id>`）→ `generate_report(trigger="board")`
  - [x] 槽位映射：前端 n 卡 n 下拉；自动匹配**只认同名**，匹配不上照旧 `⚠️ 缺数据`
  - [x] 文档脚注「来源：看板《X》第 N 张卡」；⛔ 不加新列（`generate_report(source_note=…)`）
  - [x] docstring 与 `/generate` 划清：`results`=调用方自己算好，`from-board`=服务端按本人权限重算
  - 🔴 **`bindings` 在两个端点里含义不同**：`/generate` 是「槽位←指标 id」，
    `from-board` 是「槽位←卡片 id」（只用来拼 `sources`）⇒ 后者**⛔ 不原样转进**
    `generate_report(bindings=…)`（变异 F-2 钉这一条）。
  - 🔴 **只有「结果槽位」接得进来**：`sources` 只被 `_resolve_result` 消费 ⇒ 模板没有结果槽位时
    端点回 400 并写明原因，看板那边的下拉只列出**确实有结果槽位**的模板。
  - 🔴 **卡片跑不通 = 留缺口，卡片越权 = 整单打回**（两个方向刻意不同：前者是数据问题，
    后者是权限问题 —— 悄悄跳过等于告诉用户"你没权限的那张卡不存在"）。
  - 装置：`tests/test_report_from_board.py` 10 条 / 变异 F1~F5 · `test_board_report_honesty.py`
    +4 条 / M11~M13（全绿 / 全红，2026-10-29 实测）。⚠️ 观感未验 ⇒ **#353**
- [x] 🟢 **BR-4 报告方案界面**（✅ 2026-10-29 **向导全链已落**，未提交）—— 🔴 **开放"方案"，不开放"骨架"**
  - [x] 骨架仍代码声明（标题序列 / 槽位空=合法 是判据钉住的契约）——
        **B2 开的口子**：结构可以改，但只在**计划级覆写**（`report_plans.spec_override_json`），
        出厂模板仍是代码声明、⛔ 没有租户级模板库（见上面 B2 条与设计 §9.6）
  - [x] 向导：选模板 → 逐槽位选指标 → 试跑（走 `/generate`，不写计划）→ 收件人 → cron → 存 `report_plans`
        —— 向导批 3~7 + 批 E（四步步进）+ R4（并入右栏）已落，见上面的向导各条
  - [x] 卡片来源的方案标「仅即时生成，不能定期」—— **BR-3 已落**（同批）：`/from-board` 是
        一次性端点，⛔ 不产计划、⛔ 不进 cron；看板那边只出「生成正式报告」一个动作
  - 🔴 剩下**只有**「骨架/槽位的可视化编辑器」（B2 已覆盖大半：计划级改章节名/结构）。
    ⛔ 别为了补这点去建租户级模板库 —— 出厂优先是 `resolve_for_tenant` 的唯一解析入口。
- [x] ✅ **BR-5 报告产物给到收件人**（✅ 2026-10-29 全落，未提交）—— 邮件附件 / 送达三桶 / 下载端点 / 授权表都在下面钉住了
  - [x] **邮件带 docx 附件**（`send_single` 加 `mixed`）：正文里那句「文件在智能调度→文件里」
        对**裸邮箱收件人**是假的（附件按创建者列，他打开文件屏看不到那份 docx）⇒ 改成带附件，
        取不到文件时才如实写"归档在谁的「文件」里"
  - [x] **送达失败可见**：`_deliver` 逐人结果写审计 + 追加计划行 `last_error`
        （⛔ 不改 `last_status` —— "生成失败"与"生成成功但没发出去"处置不同）
  - [x] **SMTP 配不出来就拦住保存计划**（收件人里有裸邮箱时才拦；用户名收件人走站内铃铛）
  - [x] `POST /api/v1/reports/deliver`：把**刚生成的这份**发出去（admin+，附件按
        `(tenant, 当前用户, conversation_id)` 作用域取 ⇒ 别人的附件查不到）
  - [x] `GET /api/v1/reports/runs/{run_id}/file`：授权 = `created_by` / 计划 `recipients` / admin；下载写审计
        —— ✅ **2026-10-29 已落（后端，未提交）**。`report_runs` 补三列
        `attachment_id` / `conversation_id` / `plan_id`（迁移 `b5d9e2f7a1c3` + `ensure_report_runs_columns`，
        两腿同构）；`record_run` 只收 `plan_id`，文件位置由 `update_run_file()` 在**归档成功后**回填
        （证据链必须在导出**之前**，那时文件还不存在）；调度器传 `plan_id`。
        🔴 拒绝与"不存在"是**同一句 404**（差异即存在性探针）；裸邮箱收件人**不参与**比对
        （他们没有登录身份，拿的是邮件附件）；`path_of()` **不判存在** ⇒ 端点自己 `exists()`，
        否则文件被回收后回 200 + 空响应体。
        `tests/test_report_run_file.py` 8 条 + `test_alembic_report_run_file_migration.py` 4 条。
        ✅ **前端入口已接（同日）**：路径只在 `stores/app.js::reportRunFileUrl()` 拼一份
        （同源 `<a download>` 自带会话 cookie，⛔ 不走 fetch+blob）；报告屏运行记录明细列
        `v-if="r.has_file"` 才出「下载」，并挂 `@click.stop`（整行 `@click` 是「看审计」）。
        结构检查 90→**98** 条（变异 RB6~RB11 实测全红）。⚠️ 观感/端到端**未验** ⇒ 见
        `docs/pending-browser-verification.md` **#350**。
  - [x] ⛔ 不做成"任何登录用户按 run_id 可下载"（`run_id` 不是秘密）—— ✅ 已由上面的授权表钉住（用例里"别人"与"不存在"逐字同句）
- [x] 🆕 **B1g「SMTP 未配置」给跳转链接 + 表单草稿自动保存**（2026-10-28，未提交）
  起因：用户原话「如果没配置，是不是给个跳转链接，然后这块自动保存」。
  - [x] `GET /api/v1/reports/mail-status` ⇒ `{ready, reason}`。🔴 判据是 **`smtp_status()`**
        （按「设置页 json → `.env`」逐字段回落），⛔ 不是让前端读 `GET /email-schedule` 的
        `smtp_host` 判空 —— 那只反映设置页那份，`.env` 配好的空间会被误报成「未配置」
        （假缺口和假满分一样坏）。读不出来 ⇒ `ready=true`（判不了不许凭空指路）。
  - [x] 报告屏：`mailState` **四态**（loading/ready/missing/unknown），只有 `missing` 才出
        「去配置邮件 ↗」；出现时机是**点发送之前**（点一轮再看到失败 = 白等一轮）。
        发送失败/保存被拦时（原因串含 `SMTP`）在同一处再给一次链接。
  - [x] 门户深链 `/?open=email-smtp` ⇒ 自动弹「定时邮件推送」（`static/js/app.js` 的 mount 前置位）。
  - [x] 🔴 **顺手修一条谎报**：该弹窗的 `save()` 原来看都不看响应就写「已保存」，
        而 `PUT /email-schedule` 是 `_require_admin` ⇒ 非管理员 403 却报成功。
        现在失败出红字，且 `test()` 存不下去就不发测试信（否则测的是上一份配置）。
  - [x] 草稿：`localStorage['octoever.report-draft.v1']` 存 `{picked, editing, form, at}`
        （300ms 防抖，7 天过期，形状逐项验，存不进静默放弃）；保存计划成功 / 收起面板时清掉；
        恢复后挂「已恢复上次没保存的填写」；模板下线则如实说一句再丢。
  - [x] 🔴 **「已发送 N 位」是句过头话 ⇒ 拆三条腿**（用户原话「已发送有两条的，但是
        gmail 就是没有收到」）。`report/delivery.py::deliver` 逐人回 **`channel`**
        （`email` / `inbox` / `inbox+email` / `none`）；报告屏显示
        **`邮件已交寄 N · 仅站内通知 N · 没发出去 N`**，并写明「已交寄 = 对方服务器
        收下了这封信，进不进收件箱取决于地址对不对、是否被判垃圾」。
        旧文案把"用户名收件人没填邮箱、只写了站内铃铛"也算进「已发送」
        ⇒ `ok=true` 但一封信都没寄出去。后端未重启时按原因串兜底（`channelOf`）。
  - [x] 🔴 手动发送**写审计**（`POST /reports/deliver` 原来不留痕 ⇒ 事后答不出"发给了谁"）。
        审计正文逐人写 `who→成功/失败（channel）：reason`。
  - [x] 🔴 **发件缺 `Date` / `Message-ID`**（`utils/email_scheduler.py::_stamp`）：
        缺 `Date` 是 RFC 5322 违规，`sendmail()` 照样成功、发件箱里也有，而收件方
        **可能直接判垃圾/丢弃且不给回执** —— 正是"发件箱有两条、对方收不到"的形状。
  - ⚠️ 行为零验证 = 验证债 **#332** 的 ⑨~⑮（这一屏仍**没有**结构检查）
- [x] 🆕 **B1i 一个槽位并列多个指标（「指标一览」）**（2026-10-28，未提交）
  起因：用户问「只是绑定指标槽位来生成报告会不会有点过于简单了」。评估后确认**最卡的一件事**
  是「一个槽位只能一个指标」—— 业务报告最常见的「核心指标一览」要堆成 6 个槽位、
  6 个独立缺口。
  - [x] 绑定写法：`bindings` 的值写成 `指标A,指标B`（半角/全角逗号与分号都认，去重保序）；
        模板声明期也可用 `MetricSlot.metrics`。前端输入框与 `report_generate` 工具说明同步。
  - [x] 🔴 **拼表条件收得很窄**：只有每个指标都是**单列单行**才并成一张 `| 指标 | 值 |`；
        形状不同 ⇒ 各自成块（多行块补一行 `**指标名**`，否则两张表分不清谁是谁）。
        ⛔ 绝不硬拼：列名与行数互不相干，拼出来的表看着整齐、每行都可能配错数。
  - [x] 🔴 **计数按指标**（`ok_count + gap_count` = 实际取了多少个），⛔ 不按槽位 ——
        4 个里挂 3 个还记成"1 个槽位成功"，整份会显示「全部成功」。
  - [x] 缺的那几个：正文写「> ⚠️ 其中未取到数：<名字>」，文末缺口清单逐条写原因。
  - [x] 多指标槽位**不画图**（一张图只能画一个结果集），但⛔ 不静默跳过 ⇒ 进 `chart_failures`。
  - [x] 单槽位上限 `MAX_METRICS_PER_SLOT = 8`（成本闸）；超出的**逐个记成缺口**，⛔ 不静默丢。
  - [x] 前端 `bindingState` 多一档 `partial`（部分命中）——「已识别 2 个」不能说成全认识，
        也不能说成"字典里没有"。
  - [x] 判据 6 条 + 变异 **B1i-1~4**（硬拼 / 静默丢 / 按槽位计数 / 超上限静默）。
  - ⚠️ 行为零验证 = 验证债 **#332** 的 ⑯。
- [x] 🆕 **B1h 缺口行带上指标名**（2026-10-28，未提交）
  起因：用户拿到 `⚠️ 缺数据（1 处）：分项.分项指标 — 调用失败：请求被拒绝（400）。该指标未配置默认表（default_table）。`
  问「这个提示啥意思」—— 而「分项指标」是**出厂模板里的占位名**，照着这行去语义库根本不知道查哪个指标。
  - [x] `builder.py` 缺口行改成 `章节.槽位（指标：<名>） — <原因>`；`res.metric` 为空（未绑定 / 结果槽位）
        **不加**空的 `（）`。
  - [x] 判据 `test_j2_gap_line_names_the_metric_not_just_the_slot` + 变异 **B1h-1**（如期红、逐字节还原、复跑 44 passed）。
  - ⚠️ 行为零验证（屏上那行仍靠 #332 ⑮ 那批一起看）。
- [x] 🆕 **B2 模板可配：章节增删 + 改标题 + 槽位增删**（2026-10-28，未提交）
  起因：B1i 之后用户问「目前只是绑定指标槽位来生成报告会不会有点过于简单了」，评估后确认
  第二卡的是**结构被焊死**（三章 / 四个槽位都是代码声明，业务要「本周概况」只能改代码）。
  📐 设计：`docs/report-definition-design.md` §9.6。
  - [x] 结构落在**计划级**（`report_plans.spec_override_json`），⚠️ **不是**租户级模板库——
        出厂模板仍**代码声明**（同 §10-① 的红线），否则第二套模板注册表就和 `validate_registry` 打架
  - [x] 覆写是**整份 `sections` 替换**（⛔ 不是 patch）：章节有顺序，patch 拼出来的顺序没人说得准
  - [x] 🔴🔴 **槽位语义按「同名」继承**：只写 `{heading, slots:[名字]}` ⇒ `narrative` / `narrative_hint` /
        每个槽位的 `metrics` 默认值都从**同名的基础章节/槽位**取。少了这条，用户只改个章节名
        就会把「结论」章悄悄变成**空标题**（`narrative` 默认 False）—— 屏幕上什么都不报
  - [x] 🔴 **结构不合法 ⇒ 400 / 跑失败，绝不回退出厂结构**：`resolve_spec` 返回 `None` 时
        调度器**不跑**、在计划行写原因（「请修正这条计划的结构，或恢复出厂结构」）；
        ⛔ 也**不自动停用计划** —— 停用会让他以为是自己关的
  - [x] `report_runs.report_version` 打 **`+custom`** 标记（⛔ 不加新列：章节快照本身就是真值，
        加列就是第二个真值来源）
  - [x] 🔴 **PATCH 用 `model_fields_set` 判"发没发"**：`is not None` 会把「恢复出厂结构」
        （发 `null`）当成"没改"，用户点了恢复、保存、重开还是自定义结构
  - [x] 校验的是**改完之后的组合**（`report_id` + 覆写一起验）—— 只改模板会把旧结构挂到新模板上
  - [x] 三条腿：迁移 `c7e1a4b9d2f6`（本地已 `upgrade head`）· 服务器 `create_all` · `ensure_report_plans_table` 自省补列
  - [x] 前端「模板结构（可选）」块：改成自定义结构 / 加删章节 / 加删槽位 / 改标题 / 「让模型写一段」勾选 /
        恢复出厂结构；🔴 **改名搬绑定**（改章节名或槽位名时把已填的指标跟着搬过去，⛔ 不是清空）；
        结构有问题时「保存」「先试一次」被挡且原因在页内；草稿里也带 `struct`
  - [x] 判据：`test_report_spec.py` / `test_reports_api.py` / `test_report_schedule.py` 共 11 条 +
        变异 **B2-1~B2-11**（全如期红、逐字节还原、复跑 104 + 132 passed）
  - ⚠️ 界面零验证 = 验证债 **#333**（这一屏仍**没有**结构检查）
- [x] 🆕 **向导批 3：叙述提示词三层**（2026-10-28，未提交）— 用户原话「提示词应该任何一个用户都可以自行创建」
  📐 设计：`docs/report-wizard-design.md` §3.5（已落地表）
  - [x] ① 合规红线**仍在代码**（`narrative.REDLINE`，原文一字未改），`compose_system` 拼成
        「② 文风 → ③ 口味 → ① 红线」，**红线永远最后** ⇒ 用户把提示词写成"随便编"也越不过它
  - [x] ② 文风模板复用 `PromptTemplateStore`，加 `owner/scope/kind` 三列；**任何登录用户都能建**
        （默认 `personal`），空间公共要管理员
  - [x] 🔴 `kind` 列是**两个下拉不串味**的唯一保障：报告文风⛔ 出现在 `/prompts`（问数屏），
        问数模板也⛔ 出现在 `/reports/prompts`（`get_default()` 同一口径）
  - [x] 🔴 **个人模板对平级用户不出现**（列表没有 / 按 id 404 / 改删同一个 404）；
        **管理员看得见**别人的个人模板但⛔ 不能改 —— 否则「共享到空间」没人走得通
        （作者不是管理员、管理员看不见它）
  - [x] 路由：`GET/POST /reports/prompts`、`GET/PATCH/DELETE /reports/prompts/{id}`、
        `POST /reports/prompts/{id}/share`；列表**下发红线原文**（用户得能看见哪些话他改不了）
  - [x] 计划钉 `prompt_id + prompt_version`；运行时取**当前**版本，漂移写进
        `narrative_prompt.note` 与计划列表的 `prompt_drift`（"已从 v1 更新到 v2"）
  - [x] ③ 一次性口味 `tone`（不落库，`MAX_TONE_CHARS` 超限 400）；看不见的提示词**400**，⛔ 不静默降级
  - [x] 三条腿：迁移 `d2f8a6c4b1e3`（本地已 upgrade）· 服务器 `create_all` 不补列 ⇒
        `ensure_prompt_template_scope_columns` / `ensure_report_plans_table` 自省补列
  - [x] 判据：`tests/test_report_prompts.py` 20 条；`MODULE_GATE_FLOOR["agent"]` 按实际重数 **36 → 52**
  - ⚠️ 这一批**没有前端**（文风下拉还没接进 `ReportsView`，留给批 4/5 一起看图）
        ⇒ 不登记浏览器验证债（没有可看的屏）；接口用 `tests/test_report_prompts.py` 20 条钉住
- [x] 🟡 **向导批 4：问卷 + 候选指标（后端）**（2026-10-28，未提交）
  📐 设计：`docs/report-wizard-design.md` §3「已落地（批 4）」
  - [x] `report/wizard.py`：问卷选项（业务对象走 `filter_tables`，整表不可见的不进选项）+
        候选生成 + `_preview` **逐条真跑**（限 20 行）
  - [x] 候选只有两个来源：① 语义库**已发布且当前角色可见**的指标（关键词命中，排前面、带 `metric_id`）
        ② 真实 schema 推的 `COUNT(*)` / `SUM` / `AVG` 草案 —— 🔴 **列名逐字来自内省**，⛔ 不让模型编 `expr`
  - [x] 🔴 **试跑 SQL = 真跑 SQL**：`build_metric_sql`（执行器唯一实现）生成 →
        `curated_exec.run_sql`（三个出口闸唯一实现）执行 ⇒ 两副口径这个坑不成立
  - [x] ⛔ 不对主键/编号/电话求和；用户填了但表里没有的列**逐名录出**（静默丢 = 按"没分组"出总数）
  - [x] 端点：`GET /reports/wizard/options`、`GET /reports/wizard/columns`、`POST /reports/wizard/candidates`；
        `suggested_tone` 把受众接回 ③ 层（⛔ 不影响口径）
  - [x] 判据：`tests/test_report_wizard.py` 14 条；`MODULE_GATE_FLOOR["agent"]` 按实际重数 **52 → 55**
- [x] 🟡 **向导批 5：落库 + 结构与绑定一次写全**（2026-10-29，未提交 · **需重启 :8000**）
  📐 设计：`docs/report-wizard-design.md` §3「已落地（批 5）」
  - [x] `report/wizard.py::confirm` → 语义库指标（`category="报告向导"`）+ 结构 + `slot_meta` + `bindings`
  - [x] `POST /reports/wizard/confirm`；`MODULE_GATE_FLOOR["agent"]` **55 → 56**
  - [x] 🔴 表达式过执行器那套校验、表与列**先过列级权限**（权限裁在列名上）；
        同名指标**不覆盖**且在 `notes` 里写明"本次口径没写入"
  - [x] 🔴 生成的结构当场用 `apply_override` 解析一遍（运行时同一个函数），不过就 400
  - [x] ⛔ **不建计划**：只准备；写计划仍只有 `savePlan` 一条路径，人能先看再存
  - [x] 界面：候选卡改「加入这份报告」（跑不通的禁点），页脚「确认 N 条 → 生成结构与绑定」；
        `slot_meta` 合进 `overrideOf()` 的槽位对象（否则向导造的分项**永远没图**），并进草稿
  - [x] 判据：`tests/test_report_wizard.py` **22 条**（新增 8 条）；报告相邻五份 140 条全绿；
        结构检查 26 份 / 1477 全绿
  - [ ] ⚠️ 确认流程界面零验证 ⇒ `docs/pending-browser-verification.md` **#336**
- [x] 🟢 **向导批 6：出厂模板 5 份 + 码值映射**（2026-10-29，未提交 · **需重启 :8000**）
  📐 设计：`docs/report-wizard-design.md` §3.7 / §3.8「已落地（批 6）」
  - [x] 新增 `case_weekly / case_type_struct / case_fund / data_quality`（`case_trend` 不动）⇒ 域内模板 **5** 份
  - [x] 🔴 **码表出处找到了**：`information_schema.COLUMNS.COLUMN_COMMENT`（业务库自己的列注释）——
        先前记的「库里没有码表」**是错的**，已回写设计稿
  - [x] `MetricSlot.code_map`（追加在最后）+ 自检两条：键必须是自己的维度列、标签非空
  - [x] `builder._apply_code_map` 在**建 `SlotResult` 之前**翻译 ⇒ 表/图/预览/叙述同一份；`sql` 不动
  - [x] `_code_key` 归一 `int/float/Decimal/str`（不归一 ⇒ 部分行静默落「未登记含义」）
  - [x] 🔴 缺映射的码值写 `3（未登记含义）`，⛔ 不回落裸码、⛔ 不补猜测
  - [x] 🔴 **没为了让模板"完整"而撒谎**：`冻结账户数` 的 `expr` 是 `COUNT(*)` ⇒ 不拿它印「冻结情况」；
        空值率两章留空槽位（`required=False` = 不标红，但**末尾缺口清单照样列**）
  - [x] 判据：`tests/test_report_factory_templates.py` **17 条**；报告相邻八份 **202 条**全绿
  - [ ] ⚠️ 模板库列表从 2 份变 6 份、公文版式的实际观感**零验证** ⇒ `docs/pending-browser-verification.md` **#337**
- [x] 🟢 **向导批 7：绑定落 id + 口径漂移**（2026-10-29，未提交 · **需重启 :8000 + `alembic upgrade head`**）
  📐 设计：`docs/report-wizard-design.md` §3.9「已落地（批 7）」
  - [x] 新 `report/bindings.py`：`resolve_bindings` / `display_bindings` / `detect_drift` / `insert_drift`
  - [x] 计划 create/update 把名字解析成 `Metric.id` 再落库（执行器本来就认 id，运行期一行没改）
  - [x] 🔴 解析不到**不 400**（计划可先于指标存在），但进响应 `unresolved_bindings` + 审计；界面药丸显示**当前名字**
  - [x] 新列 `metric_snapshot_json` + 迁移 `b8e3f1a5d6c2`（单 head）+ `ensure_report_plans_table` 自省补列
  - [x] 运行时只比 `expr` / `default_table`；**改名只记日志**；空快照 = 没有基线 ⇒ 不报、⛔ 不写"本期无变更"
  - [x] 漂移块插在**标题之后、第一章之前**（H1 仍是第一行），最多 6 条 + 「另有 N 个」
  - [x] 判据：`tests/test_report_binding_ids.py` **14 条**；报告相邻八份 **196 条**全绿；结构检查 26 份 / 1477；dist 重建
  - [ ] ⚠️ 计划表单药丸显示名字（⛔ 不是 `m_…`）、口径变更提示在第一屏 **零验证** ⇒ `docs/pending-browser-verification.md` **#338**
- [x] 🟢 **报告屏 UI 重构 R1+R2：主从两栏 + 折叠组**（2026-10-29，未提交 · **零 `.py`**，只需硬刷新）
  📐 设计：`docs/reports-ui-redesign.md`（拍板：主从两栏 / 默认只展开 ①）
  - [x] R1 外壳：`.rpt-shell` 两栏（左 `280px` 列表 / 右配置）+ 左栏搜索 + 三档筛选带计数；
        模板行 44–56px 两行封顶；**缺模块仍列出**（灰显 + 第二行「缺模块：…」，`title` 不可靠因为
        `disabled` 不派发鼠标事件）；窄屏 < 1080px 上下堆叠 + 选完自动 `scrollIntoView` 到右栏
  - [x] R2 密度：①②③ 折叠组（① 默认展开，标题行带摘要）、L3 解释收进原生 `<details class="rpt-note">`、
        顶部导语 4 行 → 2 句；`.rpt-hint` 从整段解释改成 ≤40 字一句话
  - [x] 🔴 折叠不是隐藏：保存校验/结构不合法时**自动展开**出问题那组（`watch(structErr)`）；
        搜索把当前选中项筛掉时右栏保留 + 一行提示（⛔ 不静默清空表单）
  - [x] 判据：`node checks/run_all.js` 26 份 / **1477** 全绿；`npm run build` 产物入库
        （`index.BWXriVgF.js`，旧包已删）。⚠️ 本批当时**该屏仍无结构检查**（#331）⇒ 零装置兜底；
        同日 R5 补上了 `reports_struct_check.js`（见下）
  - [ ] ⚠️ 观感零验证 ⇒ `docs/pending-browser-verification.md` **#341**
- [x] 🟢 **报告屏 UI 重构 R3：计划 / 运行记录表格化**（2026-10-29，未提交 · 零 `.py`）
  - [x] 计划表：名称 / 模板 / 状态 / 周期 / 下次执行 / 收件人 / 操作；行点击展开（收件人逐个、
        失败原因、绑定摘要、视觉·封面·结构）；操作列 `@click.stop`
  - [x] 运行记录表：时间 / 触发 / 模板·标题 / 状态 / 谁 / 明细；明细行 `@click.stop` 保住 `<details>`
  - [x] 🔴 **砍掉设计稿里的「缺口 / 耗时」两列**：`list_runs` 没存这两个数 ⇒ 加列要先加字段+迁移，
        ⛔ 不用 `partial` 反推（那是猜）
  - [x] 判据：结构检查 26 份 / **1477** 全绿；`npm run build`（`index.PJ14wKRv.js`，旧包已删）
  - [ ] ⚠️ 观感零验证 ⇒ `docs/pending-browser-verification.md` **#342**
- [x] 🟢 **报告屏 UI 重构 R4：向导并入右栏**（2026-10-29，未提交 · 零 `.py`）
  - [x] 向导从 `.ext-sk-mask` 浮层改成右栏里的 `<section v-if="wizOpen" class="rpt-sec rpt-wiz">`
        —— 左栏模板列表仍可见可点（浮层在矮屏会把"选哪份模板"整个盖住）；`rpt-editor` 改
        `v-else-if="cur"` 与它争同一个位置；开着向导时点左栏另一份模板 ⇒ `pickTemplate` 里
        `closeWizard()`
  - [x] 窄屏 <1080px：点「向导建报告」/ 点模板后 `scrollIntoView({behavior:'auto'})` 到右栏
        （⛔ 不用 `smooth`：容器上的 `scroll-behavior:smooth` 会把所有 `scrollTop=` 变成动画）
  - [x] 判据：结构检查 26 份 / **1477** 全绿；`npm run build`（`index.SauHcGct.js`，旧包已删）
  - [ ] ⚠️ 观感零验证 ⇒ `docs/pending-browser-verification.md` **#343**
- [x] 🟢 **报告屏 UI 重构 R5：`checks/reports_struct_check.js`**（2026-10-29，未提交 · 零 `.py`）
  - [x] **27 条断言 + 7 条变异**（`node checks/mutate.js checks/reports_struct_check.js` 实测
        **7/7 如期红**、被改文件逐字节还原、还原后复跑全绿）—— 该屏从 #331 的「零结构检查」里出来了
  - [x] 守的都是**删了也不会报错**的：主从两栏网格 / 缺模块模板**仍列出**（`:disabled` 而非 `v-if`）/
        默认只展开 ① / `watch(structErr)` 自动展开 ③ / 筛选不清表单 / 两张表的表头与 `@click.stop` /
        运行记录**没有**缺口·耗时列 / 表格里的删除按钮**也要红**（选择器漏 `.rpt-td-act` ⇒ 只剩文字变化）/
        向导住在右栏 / 展开行底 ≠ 槽位块底
  - [x] 🔴 顺带修掉一条**真回归**：R3 把删除按钮从 `.rpt-actions` 挪进 `<td class="rpt-td-act">`，
        而武装态红底的选择器只写了 `.rpt-actions` ⇒ 武装后**只剩文字变化**（RM4/RM5 两条变异守着它）
  - [x] 四处计数同步：26→**27** 份 · 1477→**1504** 条（`run_all.js:8` 抬头 / `EXPECTED` 表 /
        `checks/README.md:8` / `ci.yml:97`）；前端变异 824→**831**
  - 📌 设计稿原写的「三态空态 / `cursor:help` / hint 分级」**没进这份装置**：观感与文案，静态断言抓不住

- [x] 🟢 **报告屏 R6：每章写作要求 + ④ 叙述文风（提示词看得见、改得动）**（2026-10-29，未提交 · 零 `.py`）
  📐 设计：`docs/reports-ui-redesign.md` §4.6
  起因是用户原话「现在模版的提示词是完全看不到了是吗？对于每个章节的内容的提示此无法定制吗？」
  —— 核查结论：**后端三层早就是真的**（平台红线 `report/narrative.py::REDLINE` / `report_narrative`
  文风模板 `/reports/prompts` / 每章 `narrative_hint`），**缺的只是前端入口**。
  - [x] ③ 每章一行「写作要求」（`sec.narrative_hint`，界面限 200 字），**只在勾了「让模型写一段」时出现**
  - [x] ④ 叙述文风（**所有人都能用**，后端：任何登录用户都能建自己的）：下拉绑 `form.prompt_id` +
        内联新建/编辑 + **平台红线只读原文**（`GET /reports/prompts` 的 `redline`）+ 列表读不到时
        明说"仍可用不用文风"、计划钉的文风已不可见时当场写原因
  - [x] 🔴 编辑前 `getReportPrompt` 取**全文**再回填 —— 列表形状只有 80 字 `preview`，拿它回填
        ⇒ 一保存就把长文风截断，而服务端**不报错**
  - [x] `prompt_id` 在**保存计划**与**先试一次**两处都送（只送一处 ⇒ 试跑与定时跑腔调不同）；
        `editPlan` 原样回填、`pickTemplate` 复位成空、草稿恢复只认字符串；计划详情行多显示「文风」
  - [x] ⚠️ 刻意没接「共享到空间」（后端 `POST /reports/prompts/{id}/share` 有了）：推到全空间是需要
        审核语义的动作，单独一批
  - [x] 装置跟着走：`reports_struct_check.js` **27→35 条 / 7→12 条变异**（RM8 复位漏键 · RM9 写作要求
        不再受勾选约束 · RM10 填了不送 · RM11 拿 `preview` 回填 · RM12 试跑不带文风），实测 **12/12 如期红**
  - [x] 四处计数同步：27 份不变 · 1504→**1512** 条；前端变异 831→**836**（逐份 `--list` 实测）
  - [x] `npm run build`：`index.DsBwQ_mK.js`（**前端手工验收零** ⇒ 硬刷新即可，⛔ 不用重启 :8000）
  - [ ] ⚠️ 观感零验证 ⇒ `docs/pending-browser-verification.md` **#344**

- [x] 🟢 **向导批 4b：界面**（2026-10-28，未提交 · 只需刷新页面，本批**零 `.py`**）
  📐 落点：`ReportsView.vue` 模板库 tab 顶部的入口条 + `.ext-sk-mask` 浮层（复用 ExtView 那一对）
  - [x] store 三个方法 `reportWizardOptions` / `reportWizardColumns` / `reportWizardCandidates`
  - [x] 浮层里 5 题：业务对象（下拉，选项已按列级权限裁）/ 关心什么数 / 时间列 + 粒度 / 分组列 / 给谁看；
        换对象 ⇒ 第 ③④ 题**清空**（否则服务端逐条回「列不在表里，已忽略」而用户以为生效了）
  - [x] 候选卡三档如实：跑通 ⇒ 列名 + 前几行（`truncated` 另说）；跑通但零行 ⇒ 明说"一行都没有"；
        跑不通 ⇒ **原因写在这一条上**（⛔ 不渲染成空格子表）；`notes` 逐条照登
  - [x] 「用这条」只对**指标库**的候选开放（绑 `metric_id` 到当前计划第一个空槽位）；
        schema 草案的卡片上写明「还不算指标库里的口径 ⇒ 暂时不能绑」（一键入库 = 批 5）
  - [x] 判据：`node checks/run_all.js` 26 份全绿 / 1477；`test_agent_css_scale.py` 5 红**在 HEAD 就是红的**
  - [ ] ⚠️ **浏览器零验证** ⇒ `docs/pending-browser-verification.md` **#335**

- [x] **BR-7 报告屏前端重构** —— ✅ **7a 后端 + 7b 前端已落（2026-10-28，未提交）**；余项见 7c
  🔴 原状 `ReportsView.vue` 520 行 = **一张长表单**，最关键的输入是 `placeholder="指标名或 id（留空 = 缺数据）"`
  —— **用户不知道能填什么**。
  - [x] **7a 后端**：`report/store.py::get_run`（按 `(tenant_id, id)`，坏 JSON / 截断**如实回报**，
        ⛔ 不回空数组）+ `GET /reports/runs/{run_id}`（不存在与"不是你的"同一个 404）+ `_plan_dict` 下发
        `next_fire_at`（复用 `utils/cron::cron_match`，7 天窗口；**停用计划置空** —— 给"下次时间"就是谎报）
  - [x] 页内三 tab（模板库 / 计划 / 运行记录）—— ⛔ 未加侧栏 tab（`App.vue` 的 `tabs` 被 Ⓐ0 按 `indexOf` 钉先后）
  - [x] 指标槽位接**指标字典**（`GET /api/v1/semantic/dictionary`，业务前门、只含已发布+本角色可见）
        做候选：原生 `<datalist>`（可搜索、可自由输入、弹层画在 DOM 之外 ⇒ 不会被 `.rpt-view` 裁掉）。
        每行右侧给**五态**判词：留空 / 正在核对 / 已识别 / 字典里没有 / **未核对（字典未读到）**
        —— 🔴 字典读不到时 ⛔ 不许把手打的名字说成"没有"（那是拿没做的检查当结论）
  - [x] 运行记录**可下钻**：每章每槽「取到数 / 缺数据」+ 行数 + `rls_applied` / `masked_columns` 胶囊 + 可折叠 SQL
  - [x] 计划显示**下次执行**；停用行写「已停用，不会自动执行」
  - [x] 空态/灰态沿用并加强；提示走页内，⛔ toast
  - [x] 🔴 **必须保留**：删除武装态 · `last_error` 原样显示 · 侧栏入口挂 `moduleOn` —— 三项都留着
  - [x] 样式只加 `.rpt-*`，全走既有 token/档位（`test_agent_css_scale.py` 的 5 条红是 **HEAD 既有**）
  - 🔴🆕 **顺带修的两个谎报**：① 运行状态原先把 `partial` 写成「成功」⇒ 改成三档（成功/部分缺数据/失败）；
        ② 非管理员的槽位输入框被整块隐藏 ⇒ 他只能跑一份**全槽位缺数据**的报告，而横幅还写着"你可以先试一次"
  - [x] 🆕 **计划行「立即跑一次」**（2026-10-29 已落，未提交）
        `POST /api/v1/reports/plans/{id}/run`（`admin`+，`distributed_lock` 拿不到 ⇒ 409）
        + `report/scheduler.py::run_plan_once()`。🔴 与定时那条三处**刻意不同**：
        **不发信** · **不写计划行**（`last_status`/`last_error`/`last_fired_key` 答的是
        "定时那一次怎么样"）· **身份仍是 `created_by`**（改用点按钮的人 = 换一套
        列级/行级/脱敏视野，而两份报告长得一样）。期次与定时同源（`_period_for`）。
        顺带把"计划 → 结构"收成唯一一份 `resolve_plan_spec`（定时/手工共用，
        ⛔ 各写一遍 ⇒ 手工带配色、定时不带，两边都不报错）。
        前端：回执画在**展开行**里（点完自动展开）· 按 `ok` 判成败（`ok=false` 也是 200）·
        跑完重读运行记录。`reports_struct_check.js` 98→**109**（变异 RP1~RP4 全红）+
        `tests/test_report_plan_run.py` 8 条。⚠️ 观感/端到端**未验** ⇒ #351。
  - [x] ✅ **7c 余项**（2026-10-29 落地，零 `.py`，未提交）：
    - [x] 运行记录 `trigger="board"` 显示「看板」（`triggerText` 四档 + 未知值兜底）
    - [x] 试跑回执**当场下载这一份**（`app.reportRunFileUrl(genOut.run_id)` 的 `<a download>`，
          同源会话 cookie；并给一个直接去「文件」屏的入口）
    - [x] 收件人 **chip 输入**：草稿框回车/逗号/失焦收一颗、去重、`×` 删一颗；
          真值仍只有 `form.value.recipients` 一份（⛔ 不另存一份数组）
    - [x] 「复制为新计划」：走**同一份** `editPlan` 回填，然后清空 `editing`（⛔ 落库 ——
          复制出来的是草稿，按「保存」才新建；变异 RT5 钉这条）
    - ⚠️ **组件拆分刻意没做**：全屏共用一份表单实现（编辑计划 = 跳回模板库并回填），拆成 5 个 SFC 需要
      把这份状态提出来；等 7c 定稿再拆，免得拆完又改
    - 装置：`checks/reports_struct_check.js` **109 → 122**（变异 RT1~RT10 全红）。⚠️ 观感未验 ⇒ **#352**
  - ⚠️ 观感登记 **#331**（原写 #329），⛔ 写"已验"。
        （🔴 原句「一屏**没有**结构检查」**已过期**：`checks/reports_struct_check.js` 现有
        **122 条 / 54 变异**（`--list` 实测），别再说这屏零装置；全仓 **1599 断言 / 27 份**）
- [x] ✅ **BR-6 ①②（2026-10-29 已落，未提交 · **需重启 :8000 + 本地 `alembic upgrade head`**）**
  - **① 上期对比**：`report_runs.binding_sig`（`VARCHAR(40)`；签名 = 模板 id + 版本 + 排序后的绑定哈希）
    —— alembic `c7e1f3a9b2d4` + `_ensure_columns`（服务器腿）。`store.previous_run_for_sig()` 只认同签名
    且 `status in (ok, partial)` 的那一份；**裸数组与字典两种证据形状都认**（`record_run` 落的是数组，
    原先只认字典 ⇒ 永远"没有上期"、全绿不报错）。`builder._compare_slot` 比不了就不比
    （列名对不上 / 非数值 / 同一期 / 多指标槽位），上期为 0 单独一态。
  - **② 日报 = 正式报告附件**：`EmailScheduler.send_daily_report()` 走 `report/from_board.py`
    （与报告屏「用看板生成」**同一份**逐卡重算），产物 docx/pdf 作为附件发出；HTML 卡片快照退役。
    四条 fail-closed 均留痕（审计 + 管理员收件箱）：没看板/没卡 · 解不出身份 · 没选 `report_id` ·
    模板无结果槽位/单卡 403（**整单打回**，⛔ 跳过继续生成）。
  - 🔴 **两处删掉了重复判据**：「模板有没有结果槽位」原先调度器与 `from_board` 各判一遍
    （漂掉的那份不报错，只会让借口消失）⇒ 只留共享服务里那一条。
  - 🔴🔴 **踩到一个真 bug**：`report/spec.py` 末尾原有一个 `resolve_spec(report_id, override) -> tuple`，
    新加的 `resolve_spec(tenant_id, report_id)` 写在**前面**被静默遮蔽 ⇒ `_require_spec` 拿到元组 ⇒
    `spec.requires_modules` AttributeError，报告路由 23 条红。新的已改名 `resolve_template`。
  - 装置：`tests/test_report_compare.py` 10 条 / C1~C12 全红 ·
    `test_email_daily_identity.py` 13 条 / **E1~E8 全红**（E8 已改锚到 `from_board.py`）·
    `reports_struct_check.js` 160 → **164** / RC1~RC4。
  - ⚠️ **升级动作（人工）**：既有部署必须去「设置 › 定时邮件推送」补选**看板 + 日报模板**，
    否则日报每天不发（只留管理员收件箱一条原因）。门户现在**有**这两个选择器了。
  - ⚠️ 观感未验 ⇒ **#359**
- [x] ✅ **BR-6 ③ 看板真 docx/pdf**（2026-10-29 已落，未提交 · **需重启 :8000**）
  - 起因：两颗按钮原来都是**假的** —— 「PDF」= `window.open(HTML); w.print()`（弹打印对话框，
    **一个字节都没落盘**）、「Word」= HTML 存成 `.doc`（后缀 Word、内容是网页）。
    两个都叫「下载」，用户点完只会去下载目录找，找不到，而页面全绿。
  - `POST /api/v1/boards/{bid}/report/export`（`routes_crud_userdata.py`）：
    收 `{format, title, markdown, images}`，走 `doc_export.export()` 出真文件，
    `Content-Disposition` 带 RFC 5987 文件名（ASCII 兜底那份**不含中文**）。
  - 🔴🔴 **授权先于载荷**：看不见这份看板时，坏载荷与好载荷必须回**同一个码**（403）——
    顺序反了，400 与 403 之差就是一个"这个 id 背后有没有东西"的探针（变异 BE1）。
  - 🔴 **图表按魔术字节认**（PNG 头），⛔ 信 `data:image/png` 前缀 —— 前缀与内容对不上时
    一路放过去，得到的是一份"打开是坏图"的文件，而导出当时全绿（同 xlsx 那条）。
  - 🔴 **占位符只替换带图的那几张**：没带图的 `[图表:<id>]` **原样留着**
    （变异 BE7 钉这条）—— 悄悄抹掉会把"这次没画出来"变成"本来就没有图"。
  - 🔴 服务端出文件而不是重算：用户在弹窗里改过正文 ⇒ 重算等于把他改的那份丢掉；
    而数字仍只来自各卡缓存（草稿件语义不变）。
  - 形状闸：正文 ≤20 万字 · 图 ≤40 张 · 单图 ≤4MB（同一份字节在请求里要活四份）。
  - 前端：Word/PDF 走 `fetch` + blob 下载，`state._exporting` 挡重复点击，
    失败落**页内** `state.exportErr`（`.rpt-export-err`，浅/深成对）—— ⛔ toast、⛔ console。
  - 装置：`tests/test_board_report_export.py` 16 条 / 变异 BE1~BE7（全红）·
    `test_board_report_honesty.py` +2 条 / M14~M16（全红）。⚠️ 观感未验 ⇒ **#354**

---

### 报告视觉层（批 A/B）—— ✅ 2026-10-29 已落（设计稿 §3.10）

- [x] **A · 主题即数据**：`utils/doc_theme.py`（`business` 深蓝 / `gov` 深红，冻结 dataclass）
      ⇒ docx 表头底纹 + 斑马纹 + 主题色边框 + 标题色 + 数值列右对齐；图表 `palette/axis_color/labels`
      **与文档同源**；PDF 走 `theme_css`（只出颜色，⛔ 不碰字号/边距）
- [x] **默认逐字节不变**：`theme=None` ⇒ 无 `<w:shd>`、图表 `option` 无 `color` 键
- [x] **AST 反写死**：`RGBColor` 只许在 `_rgb`；5 个 writer 里⛔ 不许有 hex 字面量
- [x] **出厂 6 份模板**显式 `visual="business"`；`validate_registry` 对未知 `visual` **报错**
- [x] **B · 计划级**：`report_plans.visual`（`VARCHAR(32)`，`""`=跟随模板）· PATCH 用 `model_fields_set` ·
      未知值 **400** · `/templates` 顺带下发 `themes`（⛔ 不加新端点）· 计划表单一个下拉
- [x] alembic `c3d5f7a9e1b2`（单 head，自省幂等）+ `ensure_report_plans_table` 补列（服务器腿）
- [x] 装置：`tests/test_report_theme.py` 14 条 · `test_reports_api.py` +4 · `test_report_schedule.py` +2
      ⇒ 报表相关 229 passed；结构检查 26 份全绿 1477 断言；`npm run build` 产物 `index.Cbc_BmwY.js`
- [ ] ⚠️ 观感登记 **#339**（⛔ 写"已验"）
- [x] **C · 装帧**：`doc_export` 的 `cover`（封面页 + 页眉 + 页脚**真 Word 域**页码）·
      四份公文模板开、plain 模板不开 · 计划级三态 `cover`（`NULL`=跟随模板）·
      `apply_override` 补带 `visual`/`cover`（原先改过结构会静默丢配色/封面）·
      alembic `d4a7c2e9f1b8` · 装置 `test_report_cover.py` 10 条 + API 3 + 调度 1
- [ ] ⚠️ 观感登记 **#340**（⛔ 写"已验"）
- [ ] **本批未做（⛔ 不是「已决定不做」，仍可排期）**：雷达热力等新图型 · ~~pptx 换肤~~ ·
      ~~xlsx 换肤~~ · 主题管理界面（现在是代码声明 + 计划下拉）· ~~pdf 装帧~~
      —— 用户 2026-11-03 明确：**没有拍板过不做**，这四项是**本批范围外的待办**，不是决策结论。
      🆕 **pptx 换肤已于 2026-11-07 落地**（连同 16:9 版式重画，见下方「导出 pptx 版式重画」）。
      🆕 **xlsx 换肤 + pdf 装帧已于 2026-11-08 落地**：
      xlsx 表头底/字、斑马纹、细边框、正文字体全改读 `Theme.table`（`theme=None` ⇒ 靛蓝表头**逐字节不变**）；
      pdf 装帧走**出完之后 `_stamp_pdf` 盖一层**（封面插页 + 逐页页眉/页脚），
      两条 pdf 渲染路径共用一份，`cover=None` 时逐字节不变。
      剩下的只有「主题管理界面」与「雷达等新图型」——用户 2026-11-08 明确先不做。

### MCP stdio · 包缓存自愈（独立项）—— ✅ 2026-10-29 已落

> 起因：现网**第三次**报 `server=yfinance_mcp 发现失败: Connection closed`，三次里两次真因是
> `<stdio HOME>/.cache/uv` 里留下「uv 认为有效、其实缺文件」的 archive（10-25 `cryptography`、
> 10-29 `urllib3`），处理一直是**人工**：认日志 → `rm -rf` → 重跑。本批把这一步收进发现路径。

- [x] **先捕获、后回放**（`loader._discover_once`）：stdio 一律先落临时文件（尾部 8KB），
      这一轮结束再回放给调用方给的那一路（生产 DEVNULL / 管理面 `sys.stderr`）。
      ⇒ 缺口⑥「生产路径只拿得到管道关了」在这一层补上；🔴 **仍然不进任何响应体**（不受信文本）
- [x] **只认签名**：`_stdio_cache_corruption` 要 uv 的两句原文（`Failed to install` /
      `failed to open file`）**且**路径里有 `.cache/uv`/`archive-v0`。⛔ 不做无条件重试 ——
      命令/包名写错也报 `CONNECTION_CLOSED`，那种清缓存只会白等一次几百 MB 重建
- [x] **只删 `<HOME>/.cache/uv`**：删前验它在 HOME 之下；`_stdio_home` 由 `_stdio_params`
      与自愈**共用一份**（各写一遍 = 清掉另一个目录，而日志全绿）
- [x] **冷却 300s/每份缓存** + 每路径一把锁（双检）：清完又坏 ⇒ **停下并 warning**，
      ⛔ 不进入"发现一次、重建一次"的抖动
- [x] `probe` 四个出口都多一个 `self_healed`（布尔；🆕 **仍不把路径回给前端**）
- [x] 装置：`tests/test_mcp_ext_stdio.py` +5 条（签名正/反、只删 uv 目录、冷却、自愈重试、
      签名不匹配**不动缓存**）；变异 **S15/S16/S17** 三条如期红在各点名的 node 上
- [x] 实测：清掉 584MB 损坏缓存后真实发现 **18 tools / 24.5s**（冷重建没撞 60s 超时）；
      改完代码再跑真实 stdio **18 tools / 1.5s**、`probe.self_healed=False`
- [x] lint：`loader.py` 错误数 **10 = HEAD 基线**（同规则集）；`test_mcp_ext_stdio.py` 0
- [x] ✅ **跨进程清理锁（2026-10-29 补上）**：多副本共用一个 HOME 时的并发清理。
      - 锁文件 = `<HOME>/.cache/uv.heal.lock`，🔴 **⛔ 不能放进 `.cache/uv`** —— 那正是被
        整棵删掉的目录，锁随目标一起消失（第二个副本立刻"拿到锁"）。
      - 拿不到（`flock LOCK_EX|LOCK_NB`）⇒ **跳过**这次清理并记日志：另一个副本已经在清，
        这边再清一遍会把它刚重建的成果删掉。`fcntl` 不可用（Windows）⇒ 退回进程内互斥。
      - 🔴 **跨进程冷却**：进程内那张 `_STDIO_HEAL_LAST` 只记得住自己 ⇒ 改用锁文件 mtime
        当共享戳，清完 `utime` 一下。⚠️ 取戳必须在**开锁文件之前** ——
        `open(..., "a+")` 会把不存在的锁文件建出来，它的 mtime 就成了"刚刚清过"，
        于是**第一次自愈永远被自己挡住**（这一条当场踩到，5 条既有用例一起红）。
      - 装置：`test_mcp_ext_stdio.py` +5 条（锁在删除范围之外 / 别人持锁时跳过 /
        别人刚清过时跳过 / 清完刷新共享戳 / 无 `fcntl` 仍能自愈）；变异 **S18~S21** 如期红。
        ⚠️ S19 第一版**没红**：持锁那条用例里共享戳是"刚刚"，跨进程冷却那条替它挡下了
        ⇒ 两条红线互相掩护（同 `false-green-test-traps` 第 25 条）。已把该用例的戳拨到 10h 前。
- ⚠️ **仍未覆盖**：清理与**正在跑的 uv 子进程**之间的竞争（与加锁之前相同）——
  要彻底解决得等 uv 自己提供缓存级并发协议

---

## 3.6 2026-11-06 用户提出的四个方向（未排期、未定稿）

> 四条都是**产品方向**，尚未拍板做哪条 / 按什么顺序。下面是让人能直接开工的锚点，
> ⛔ 不是设计稿。判「现在什么样」请重新实测，本节行号会过期。

### [~] F-1 智能调度模块前端优化（全局视角）—— **第 1 刀已落（2026-11-07，提交 `e1676c4b` / `1cc4272a`，含在 `v0.203.0`；⚠️ 未目验 ⇒ #420）**

- ✅ **体检结论**：`agent.css` 里其实有**两套尺度**（共享壳 986 条规则 / `.rpt-*` 668 条），
  `test_agent_css_scale.py` 在 HEAD 上是 **6 条红** ⇒ 那道闸门**已经停止工作**。
  实测越界 183 条，其中 **172 条（94%）在报告屏**，共享壳只有 11 条。
- ✅ **第 1 刀（尺度收口）**：
  - 闸门改为**按作用域两份闭集**（`_FONT_SIZES` / `_RPT_ONLY_*`）；报告屏那套从"未登记"
    变成"已登记 + 写清出处"（用户给的原型，2026-10-31 整屏重做）。
  - 新增 3 条判据：**档位不许漏到共享壳** / **`var()` 必须定义过** / **规则切分必须无损**。
  - 修 **6 个未定义 token**（真缺陷，不是风格）：`--c-warn`×2 ⇒ 警告文案字色**一直没生效**、
    `--radius-md` ⇒ **导出弹窗四角是直角**；`--radius-lg`×2 靠回退值装成 10px。
  - 修 2 条**假红**：`_values()` 没 `strip()`（`font-size: 12px` 被当成第二档）、
    `color:inherit` 被判成硬编码字色。
  - 结果：**6 failed / 12 passed → 21 passed**；变异 **B20~B26** 逐条如期红。
- ✅ **第 2 刀（字号起名）**：用户拍板"起名"。四对半档收成 7 个**按用途**命名的
  `--rpt-fs-*` 令牌（badge/tag/group/lede/item/title/kpi），31 处字面量改走令牌，
  **视觉零变化**；`test_agent_css_scale.py` 新增 `_RPT_FS_RAMP` 钉住"定义位置 + 值 + 至少有处用"，
  变异 B20~B28 逐条红。⇒ 文档 §3 那条已结。
- ✅ **第 3 刀（状态五态）**：初版名单（ToolsView/ExtSkillForm/ReportFreeDrawer 的 loading、
  TaskCard/ConversationList 的 empty）来自关键词粗扫，**逐屏读代码后全数撤回** ——
  五屏的三态都在。真缺口只有一处：定时计划删除在两击武装后到行消失之间界面一字不变
  （网络慢 ⇒ 再点 ⇒ 第二发 DELETE 404 ⇒ 提示"删除失败"，而它其实已删）。已补「删除中」档。
- 🟡 **第 4 刀（拆壳）· 十四块已落 —— 拆完了**（`ReportsView.vue` 6517 → **4619 行**）：
  1. 运行记录 → `components/ReportRunsTable.vue`
  2. 导出配置弹窗 → `components/ReportExportDialog.vue`（六个 `defineModel`，模板逐字未改）
  3. 定期计划（三态 + 四张统计卡 + 表格 + 展开行）→ `components/ReportPlansTable.vue`
  4. 右栏操作条 → `components/ReportActionsBar.vue`
  5. 指标候选浮层（`Teleport` + 视口定位）→ `components/ReportMetricPicker.vue`
  6. 指标预览弹窗（四 Tab + ECharts 实例）→ `components/ReportPreviewDialog.vue`
  7. 模板库左栏（搜索 / 分组 / 模板行 / 改名 / 删除 / 新建空白）→ `components/ReportTemplateRail.vue`
  8. **指标向导**（四步问卷 / 候选表 / 试跑回执 / 两遍式开关 / 确认）→ `components/ReportWizard.vue`
     （2026-11-07，`16c9e380`）。子件自己**不写 `v-if`**，挂载开关只归父屏；与父屏只剩四个接缝：
     `wizOpen`（挂载）· `wizSel`（勾选，预览弹窗的 `pvPick`/`pvUnpick` 也改它，⛔ 不能搬走）·
     `wizRange`/`wizRangeErr`（`previewOverride()` 与两处试跑闸要用，从 computed 改 ref、
     子件 `watch(immediate)` 回灌）· `apply` 事件（铺表单仍留在父屏：先换模板再盖的那个顺序
     + `form` 三处键集合相等，都不该搬）。`GRAIN_TEXT`/`grainText` 搬进 `lib/report-text.js`
     （父屏 `pvGrain` 与子件共用一份）。
     🔴 **拆壳的新形态陷阱**：「向导住在 `.rpt-pane` 里」原来靠 `parentsOf(wiz[0]).some(...)`
     一条判据同时守"唯一"和"位置"，搬走后父链在**另一个文件**里，`some(...)` **静默为假**。
     已拆成两条：① 子件只有一个 section 且 `exp(...,'if') === ''`；② 父屏的
     `<ReportWizard v-if="wizOpen">` 自己 `parentsOf(...).some(hasCls 'rpt-pane')` + 显式 import 一条。
     ⚠️ **有意的行为变化**：关掉再打开，问卷答案清空（子件随 `v-if` 卸载）。与旧
     `closeWizard` 里「刻意不留草稿」那条注释一致；`wizSel` 仍不清。
     变异：21 条锚点随正文搬进子件并重新对齐缩进（`RM6` 改成"mask 类挂回 section"、
     `WI9`/`WI11` 因原文是字符串拼接改写成单个字面量）；新增 `RX2b`（子件有了选择却没 emit 回去）。
  `reports_struct_check.js` 的 `SOURCES` 每块同批加进新组件（合并读多个 SFC），
  变异锚点跟着搬。**⚠️ 拆壳的通用陷阱（两次踩到）**：把"某个元素不在某容器里"这类判据
  留在 AST 里 —— 拆完两者已不在同一棵树，`!parentsOf(a).includes(b)` **恒真**；
  必须改成判**父屏的写法**（组件标签在某个注释/容器之后），且先用 `indexOf` 判标记**存在**
  （返回 `-1` 时"在它之后"恒真 ⇒ 删掉标记就能骗过）。第 4 块由 SR27 统一判"分属两个区域"。
  `--preflight` 384/384 恰好命中 1 次；`npm run test` **440 条全绿**（断言 1935→1937、
  变异 1214→1218，四处同步）。
  ~~**⛔ 剩下的是模板库右栏的编辑器本体**（~1210 行；`form` / `struct` / `spec_override` /
  草稿三处重建全在它里面）~~ —— 🔴 **这条是第 9~14 块之前的过期快照**：它写的拆分顺序
  （摘要 → 回执 → 预览 → ④ → ② → ①）**就是**第 9~14 块，已全部落下（见下）。
  今天父屏里与"编辑器"有关的只剩 **⑤「叙述提示词」组**（模板 ~60 行：文风单选 +
  两遍式 + 章节 hint）与「把计划级结构存进这份模板」那条（`.rpt-tplstruct`）；
  其余是**刻意不搬**的状态机（`form` 三处重建 / `struct` / `planCharts` / `wizSlotMeta` /
  `drafts` / `pickKey` / `spec_override` / 保存与预检）—— 拆的价值在"一组能独立改"，
  ⛔ 不是行数。
  9. **右栏只读摘要**（模板结构卡 + 配置摘要卡 + 点行跳组）→ `components/ReportAside.vue`
     （2026-11-07）。接口**只收数据**：`allBound` / `cronSet` / `boundNamesText` / `asideNext`
     / `toneLabel` 全在父屏算好；唯一收的"方法"是 `isSlotBound`（`_bindingNames` 的父屏那一份，
     ⛔ 子件别自己再拆 `form.bindings` 串 —— 口径一变右栏与 ① 各说各的且不报错）。
     跳组的闸门（"通过的行不可点"）搬进子件 `jumpIf(key, ok)`，父屏 `onSumRow` 只剩跳转；
     结构断言同批改成跨两文件判（子件里的 `jumpIf` + 父屏 `onSumRow` 不再自带第二份闸门）。
     变异 9 条重定向（RA6/SR30/SR31/SR32/SR33/RN1/RN2/RU7/RG2），`--only` 逐条如期红。
  10. **生成回执**（成败 / 产物下载 / 四类缺数据说明 / 「还没发给收件人」/ 三腿发送回执）→
      `components/ReportGenerateReceipt.vue`（2026-11-07）。接口只收数据：`genOut` /
      `sendOut` / `sendTally` / `smtpInSendOut` / `recipientsCount` / `mailState` /
      `mailReason` / `sending` / `canPlan`；三个动作走同名薄壳（`openAuditById` /
      `sendNow` / `draftSave` → emit）。`channelOf` 与 `SMTP_CONSOLE_URL` 搬进
      `lib/report-text.js`（父屏的 `sendTally` 与子件的三条腿文案**共用一份**）。
      🔴 子件里**刻意保留** `app.reportRunFileUrl(genOut.run_id)` 与
      `app.activeTab = 'files'` 两处表达式字面 —— 结构检查逐字比对它们，改成纯 props
      会让两条判据静默失效。变异 OUT16 / RT9 / RT10 目标文件重定向（锚点原文一字未动）。
      ⚠️ 与第 9 块同款陷阱：断言里 `nodes` / `tplSrc` 是**多源合并**的，不加进 `SOURCES`
      时 `tplSrc.match(...).length === 2` 会变 1，而 `some(...)` 那类会静默放过。
  11. **预览面板**（三态数值校验 / 缺数据·图表·区间三类说明 / 逐章叙述与示意图 / 逐槽位表格与图 /
      **列映射编辑器** / 上期对比 / 底部两个出口）→ `components/ReportPreviewPanel.vue`
      （2026-11-07）。子件只画：`previewOut` / `blocks`（父屏 `previewBlocks`）/ `previewing` /
      `lastRunId` / `colEditKey` / `colDraft` / `mapOptions` / `slotKindOptions` 全从父屏进；
      七个动作走同名薄壳（`previewNow` / `openColEdit` / `onColKind` / `toggleColSeries` /
      `applyColEdit` / `openExportCfg` / `openAuditById` → emit）。
      🔴 **列映射的状态机与写路径刻意留在父屏**：`openColEdit` / `toggleColSeries` /
      `applyColEdit` / `saveBlockChart` 写的是 `planCharts` / `wizSlotMeta`，且
      「改完立刻 `await previewNow(false)` 重查」那条判据钉在 `applyColEdit` 函数体里。
      🔴 **七个只读函数走函数 props**（`colKeyOf` / `colMapHintOf` / `numColsOf` /
      `maxSeriesOf` / `cmpNum` / `mmdHtml` / `previewWarnOf`）：`colMapHintOf` 依赖父屏的
      `struct` / `planCharts` / `wizSlotMeta` / `cur`，拷一份进子件必与父屏漂开。
      ⚠️ 子件里那个 `const` 改名了（`SLOT_KIND_OPTIONS` → prop `slotKindOptions`）——
      父屏的 `const SLOT_KIND_OPTIONS = [` 一字未动（检查按它抠清单比对图型集合）。
      变异 **8 条**目标文件重定向（DGF5 / OUT15 / RY2 / RY3 / RV14 / RC2 / RC3 / CK13；
      OUT15 的锚点原文随正文缩进 10 → 4 空格同步改），`--only` 8 条逐条如期红。
  12. **④ 运行设置**（计划名称 / 周期芯片 + 时刻 + 下次运行 / 统计区间 / 收件人 chips /
      呈现与提醒 / 说明）→ `components/ReportScheduleGroup.vue`（2026-11-07）。
      🔴 切法与前十块不同：**`form` 整个对象传进去**，子件直接写 `v-model="form.xxx"`
      （名称 / cron / 统计区间 / 视觉 / 封面 / 格式 / 失败通知）—— 这组控件全是 `form` 的字段，
      拆成十来个 props 只会多出第二份"④ 有哪些键"的清单；`form` 三处重建仍在父屏。
      ⚠️ 例外：`rcptDraft` **不是真值**（真值永远是 `form.recipients`）⇒ `v-model:rcpt-draft`。
      派生全在父屏（`schedState` / `schedFreqText` / `schedNextText` / `schedCronHint` /
      `schedPeriod` / `schedTime` / `schedTimeOptions` / `schedLook` / `planRangeText` /
      `planRangeErr` / `recipientCount`），`schedPeriod` 从 `form.cron` 反解的唯一口径不分叉。
      🔴 **`cronEl` 跟着模板搬走**：`pickPeriod('custom')` 的两半被拆开 —— "把光标放进 cron 框"
      在子件（框在那边），"`custom` 一个字都不写"仍在父屏（`schedCron` 也在那边）。
      子件里 `SCHED_PERIODS` / `EXP_FORMATS` 改名 prop `schedPeriods` / `expFormats`，
      父屏那两个 `const` 名字不变（检查按它们抠清单）。
      变异 **4 条**目标文件重定向（OUT14 / RK2 / RL2 / RL3；OUT14 锚点缩进 20 → 12、
      14 → 6 空格同步改），`--only` 4 条逐条如期红。
  13. **② 模板结构**（出厂只读大纲 + 章节/槽位编辑器 + 计划级示意图勾选）→
      `components/ReportStructureGroup.vue`（2026-11-07）。与 ④ 同一种切法：`struct` /
      `cur` / `planDiagrams` 直接进子件（`v-model` 改字段与元素）；**增删与重建**
      （`editStructure` / `addSection` / `removeSection` / `resetStructure` …）全留父屏。
      六个只读判定走函数 props（`planSlotKind` / `planSlotMap` / `planSlotOutput` /
      `inheritKindHint` / `inheritOutputHint` / `slotKindHint`）—— "跟随模板是哪一档"只有
      父屏一个口径。子件里 `SLOT_KIND_OPTIONS` / `SLOT_OUTPUT_OPTIONS` 改名 prop，
      父屏 const 不动。
      🔴🔴 **拆壳的新形态陷阱（本批第一次踩）**：四组组头**不再都在一个文件里** ⇒
      「组序号点状态」那条判据原来按**文档顺序**取下标（`gnums[1]` = struct），搬走后
      下标变成 prompt 而判据**照样绿**。已改成**按 `gi-*` 组名配对**（gnums 用自带
      `gi-*`，gsums 回到所在 `rpt-ghead` 里找图标）—— ⛔ 别再改回按下标。
      变异 **5 条**目标文件重定向（RM9 / DGF8 / TM3b / TM3d / CK11；RM9 原来写了两处，
      父屏那处在 `.rpt-tplstruct` 里、检查本就排除 ⇒ 收成子件一处，缩进 20 → 12），
      `--only` 5 条 + 受判据改写影响的 SG4 / SG2 / GI2 各自如期红。
  14. **① 绑定指标槽位**（组头 / 缺失说明 / 逐槽位行：状态点 / 必选签 / 输出形式 / 图型 /
      地图包 / 指标药丸与草稿框 / 画图提示 / 补图控件 / 分组列 / 口径 / 取数原因 /
      结果槽位说明）→ `components/ReportBindingsGroup.vue`（2026-11-07）。
      ⚠️ **本组没有 `v-if`**（普通用户也要能绑：试跑按他自己的权限取数）—— 与 ② / ④ 不同，
      父屏挂载标签上也没有开关。
      🔴 `drafts`（草稿输入）与 `pickKey`（候选面板开着哪个槽位）**留父屏**：弹层
      `ReportMetricPicker` 还在这边，子件只把"要开面板 / 选了 / 回车 / 失焦"回抛（13 个 emit）。
      🔴 二十二个只读判定走**函数 props**（`_bindingNames` / `_bindingDefs` /
      `bindingState` / `bindingText` / `metricLookup` / `metricMeta` / `planSlotOutput` /
      `planSlotKindOf` / `planSlotMapOf` / `inheritOutputHint` / `inheritKindHintRow` /
      `slotKindHint` / `slotIssue` / `chartHint` / `colPickEligible` / `sampleOf` /
      `sampleColsOf` / `slotColPickOf` / `dimPickEligible` / `dimSlots` / `dimOptionsOf` /
      `planDimOf`）—— 它们读父屏的 `form.bindings` / `metrics` / `planOutputs` /
      `planCharts` / `planDims` / `samples` / `bindChecks`；"这个名字认不认得"只许一个口径。
      ⚠️ `_bindingNames` / `_bindingDefs` 带下划线，**不做 prop 名**（Vue 对 `_` 开头的
      props 有保留前缀告警）⇒ prop 叫 `bindingNames` / `bindingDefs`，子件里保留同名薄壳，
      模板逐字不动。
      子件里 `SLOT_KIND_OPTIONS` / `SLOT_OUTPUT_OPTIONS` 改名 prop `slotKindOptions` /
      `slotOutputOptions`，父屏 const 名字不变。
      变异 **21 条**目标文件重定向（OUT6 / OUT7 / CHR1 / COL1 / COL8 / RA1 / RA2 / SG4 /
      GI2 / RQ1 / RQ2 / RQ3 / RQ3b / R1 / BC4 / BG4 / RU3 / PB3 / RR1 / CK6 / RI2；
      COL8 锚点缩进 30 → 22、SG4 14 → 6、PB3 27 → 19 空格同步改），`--only` 23 条
      （RA1 / RA2 各有两条同名变异）逐条如期红。
  ⛔ **别把四组整块搬进一个 `ReportEditor.vue`**：那是把同一团东西换个文件，接缝一个没少；
  拆的价值在"一组能独立改"，不在行数。

  ⚠️ 第 6 块是**纯展示件**：`pvGrain` / `pvWindow` / `pvKindOpt` / `pvRec*` / `pvFootHint`
  仍只在父屏算一份，子件不重新推导；唯一有状态的是 **ECharts 实例**（ref + dispose 在子件，
  父屏经 `defineExpose` 的 `mount(opt)` / `unmount()` 驱动）。⚠️ **这条没有任何自动判据**
  （结构检查只管"`mountOption` 还是服务端那份 option"），已进未验清单。
- ✅ 间距批已办：`.rpt-*` 作用域内 **49 处** `gap` 字面量与共享台阶取值完全重合
  （4/6/8/12/16px）⇒ 换成 `var(--space-1..5)`，**视觉零变化**；`_RPT_ONLY_GAP` 19 → 13 项。
  剩下 13 项是**原型自调值**（2/5/7/9/10/20/22px 与五组 `a b` 简写），要动就是**改视觉**，
  先看屏（登记在 `tests/test_agent_css_scale.py` 的注释里，⛔ 别为了闸门好看去改）。
  同批修了两条既有假绿（B20 / B23 的锚点已对不上源码）、补一条 B29 —— 此前报告屏那半边
  **没有间距变异**。pytest 侧变异 28 → 29（`scripts/mutate.py` 另一套账，⛔ 不进前端 1218）。
- ✅ **拆壳已收口**：十四块全落（①~④ 四组整屏都在子件里，父屏只剩状态机与接缝）。
  `.vue` 改了 ⇒ `npm run build` 产物随本批提交；四组交互**未经真机点击**（见未验清单 #431~#434）。
- ✅ **文件屏左栏 · 卡片等高 60px**（2026-11-07，未提交；⚠️ 目视未验 ⇒ 未验清单 #440）。
  用户原话：「左栏每一张卡片是不是可以同等高度」，拍板方案 = **固定 60px + 状态徽标**。
  - `.fl-row` 行高**写死** 60px（⛔ `min-height`：它只抬不压，"等高"就成空话）；
    `.fl-split .fl-row` 由 `wrap` 改 `nowrap`（折行会把「下载/删除」推到第二行、被 60px 裁掉）。
  - 元数据行加 `.fl-meta`（`nowrap` + `ellipsis`）—— 内容是变长的（有没有「解析出 N 字」），
    一折行就是两行，而高度写死 ⇒ 第二行被吃掉半截。
  - 「解析失败」从各占一行的 `<div>` 改成 `.fl-top` 里的**行内徽标**，服务端那句 `error`
    **原文仍挂在 `:title`**（⛔ 不是只画个标记）。
  - 🆕 2026-11-07（用户：「我觉得不需要这个标识」）：另一枚中性灰「已卸下」（`.fl-detached`）
    **整条撤下** —— 模板、CSS（含与 `.fl-bad` 共用的那条规则里的份额）、Ⓕ13 断言、
    变异 F14 一起走；Ⓕ51 收窄到只剩「解析失败」，变异 F58 重锚到那颗 `.fl-bad`。
    ⚠️ 服务端 `detached_at` **照旧返回**：它决定注入面（模型还读不读这份），⛔ 不是给
    文件屏看的。`filesview_struct_check.js` 130 → **129**、变异 -1、合计 **1993 → 1992**。
  - 装置：`filesview_struct_check.js` **114 → 118 条**（Ⓕ49~Ⓕ52）、变异 **+5**（F55~F59 如期红）；
    `filesview_render_smoke_check.js` 的 R6/R7 锚点跟着改成新形状（`--only R6,R7` 如期红）。
    四处计数已同步（28 份 / **1978** 条）。
  - 🔴 **60px 装不装得下两行只有真浏览器能答** —— 判据只证明"写死了 60px"，证明不了"没被裁"。

- ✅ **文件屏 · 页内编辑，第一批只放 `.md` / `.txt`**（2026-11-07，未提交；⚠️ 零目视 ⇒ 未验清单 #439）。
  后端 `agent/attachments.py::replace_text()` + `PUT /agent/attachments/{conv}/{id}/content`；
  前端 `FilesView.vue`（`editing` / `draft` / `draftBase` / `baseStamp` / `armedCancel`）+
  `stores/app.js::saveAttachmentText` + `agent.css`（`.pv-edit` / `.pv-edit-foot`）。
  - **语义**：**就地覆盖原文件**（⛔ 不是复制一份 —— 复制会让旧的那份继续挂在对话里、
    模型同时读到新旧两版，而界面看不出来）。第一次保存前留一份 `{id}.orig.{ext}` 快照，
    仍可下载；并发用 `updated_at` 做乐观锁（409 且**留在编辑态**，用户刚打的字不丢）。
  - 🔴🔴 **两条静默失效已各配判据**：① 只写原字节、不重算 `.parsed.txt` ⇒ 界面新、**模型下一轮
    读到的还是旧的**，零报错（Ⓕ44）；② 向量片的 id 是 `{附件id}#{序号}`，内容变了而片数没变
    ⇒ `_sync` 认为「什么都不缺」⇒ 永远召回旧片段（`replace_text` 末尾整份 `_purge_vectors`，
    pytest 第 9 节钉住）。
  - 🔴 **为什么先只放两个后缀**：能不能页内改 = 「显示的文本能否映射回原位」×「写回的文件是否等价」。
    `csv` 过不了第二关（`_parse_csv` 只留前 51 行）；`docx` / `xlsx` / `pdf` 的解析产物都是有损的
    （映射与保真两关都过不了）。`REWRITABLE_EXTS` 就是那道名单（Ⓕ46）。
  - ⛔ **截断过的预览不许进编辑态**（Ⓕ40）：`PREVIEW_MAX_CHARS` 之外的内容根本没读进来，
    保存一次就是把后半段删掉，而界面会说「已保存」。
  - 装置：`filesview_struct_check.js` **104 → 114 条**（Ⓕ39~Ⓕ48）、变异 **+10**（F45~F54，
    `--only` 逐条如期红）；四处计数已同步（28 份 / **1974** 条）。
    pytest `tests/test_agent_attachments.py` 第 9 节 **8 条**（含落表失败时磁盘回滚、
    向量注销、`<html` 开头源码的逐字节往返、端点 200/409/400/404）。
  - 🔴 **待办：重启 :8000** —— 这是新端点，旧进程只有 404。
  - 🚧 **下一批（未开工）**：`docx` 段落级页内改（`<w:t>` 逐段替换），需要 5~8 人日。
    （原先规划的 `xlsx` 单元格级已落地，见下一条。）

- ✅ **文件屏 · 右栏预览整块修好 + `xlsx` 单元格级就地改**（2026-11-07，未提交；⚠️ 未目验 ⇒ 未验清单 #441）。
  - 🔴🔴 **先修的是我自己上一批造的回归**：`FilesView.vue` 里「这一份能页内改」那句提示
    （`pvNote`）被我写成了预览链上的 `v-else-if` ⇒ `image` / `pdf` / `sheet` / `docx`
    **四个分支全部不可达**，右栏只剩一行提示、Vue 一条警告都不报。修法 = 编辑态与预览态
    两个互斥的 `<template>` 块，`pvNote` 回**独立** `v-if` + 新的 `v-if` 链。
    更糟的是旧判据 Ⓕ48 把**错误形状**逐字钉住了（写成 `v-else-if` 才绿）⇒ 已重写为
    「两个块 + `pvNote` 独立 + `pv === 'loading'` 是新链首项」，变异 F54 同步改成把
    `v-if` 换回 `v-else-if`（原变异改的是不存在的串，等于没测）。
  - 后端：`utils/xlsx_patch.py::patch_cell()`（zip 内**只换 `sheetN.xml` 一个 part**，
    其余 part 逐字节不动 —— 图表 / 图片 / 条件格式 / 样式表全部原样）+ `attachments.py::replace_cell()`
    + `PUT /agent/attachments/{conv}/{id}/cell`。与 md/txt 一条同构：重算 `.parsed.txt`、
    首存前留 `{id}.orig.xlsx`、`updated_at` 乐观锁 409、整份 `_purge_vectors`。
  - 前端：`SheetPreview.vue` 内联输入框（点一格 → 聚焦 → Enter/blur 保存、Esc 取消），
    `onSave` 是**函数 prop 不是事件** —— 只有等得到"成没成"，失败才能**留在输入框里**
    （用户刚打的字最贵）。写成功后就地改模型而**不重解析**（重解析会因 `watch(model)`
    把页签弹回第一张）。
  - 🔴🔴 **回填的必须是未格式化值**：`lib/sheet.js` 现在对每格多带一个 `cell.raw`
    （第二遍 `sheet_to_json({raw:true})`）。拿显示串 `cell.v` 回填再保存的话，
    `"1,234.50"` / `"2026/11/7"` 会被当**文本**写进文件（数字变字符串、日期废掉），
    而界面说「已保存」。代价如实记着：改日期时输入框里是 Excel 的**序列号**。
  - 边界：`value` 必须是 `str`（`null` ⇒ 400，只有 `""` 才是清空）；单格上限
    `MAX_CELL_CHARS = 32767`（超了 Excel 会弹"修复"对话框）；`.xls` 不进（OLE2 无结构写实现，
    Ⓕ56 钉着 `=== 'xlsx'`）；损坏 zip ⇒ `BadZipFile` 转成 400 人话而非 500。
  - 装置：`filesview_struct_check.js` **114 → 123**（Ⓕ53~Ⓕ57）、变异 **+5**（F60~F64）；
    `sheetpreview_smoke_check.js` **15 → 18**（⑪/⑪b/⑪c，⑪b 是反控）、变异 S7/S8（S6 锚点随新标记更新）；
    四处计数已同步（28 份 / **1986** 条）；`run_all` 28/28 绿、`npm run build` 通过。
    pytest：`tests/test_xlsx_patch.py` 25 条 + `test_agent_attachments.py` 新增第 10 节 9 条
    （逐 part 不变、坏 ref 不动字节、截断文件不崩、落表失败磁盘回滚、端点 200/409/400×4）。
  - 🔴🔴 **保存成功后「再点回来就打不开」（用户实测报的，已修）**：两条写回路径返回的是
    `_row_dict`，**没有 `conversation_id`**；而文件屏拿这个返回值**顶替列表行**
    ⇒ 右栏之后拼出 `/attachments/undefined/<id>` ⇒ 404「会话不存在」+「读不到这份文件的内容」。
    文件本身一个字节没坏，看着却像刚保存就丢了。修法 = `_write_row_dict()`
    （`_row_dict` + `conversation_id`），`.md/.txt` 与 `.xlsx` **两条一起**走它；
    判据 = 两条端点用例各 `assert new["conversation_id"] == conv`。
  - ⚠️ **「点一格 → 存进去」这一段没有自动化覆盖**（只有 SSR 烟测证明输入框会渲染出来）。
  - 🔴 **待办：重启 :8000** —— `PUT …/cell` 是新端点，旧进程只有 404。

- ✅ **文件屏右栏 · PDF / Word 缩放**（2026-11-07，纯前端，未提交；⚠️ 未目验 ⇒ 未验清单 #442）。
  用户原话：「doc、pdf 预览的时候显示区域为啥有点小呢，而且并不能放大缩小展示」。
  - 根因两条，**都在默认值上**，⛔ 不是缺按钮：PDF 走浏览器自带阅读器，默认是"整页"(fit page)
    ⇒ 纸在宽而矮的框里居中，**左右各留一条阅读器自己的深灰底**（浅色主题下也是深的，
    用户说的"黑边"就是它）；Word 的纸按原始像素宽排（A4 ≈ 794px），栏宽不够时只能横向滚。
  - 🔴 所以默认给了**「适应宽度」**：PDF 走 `#zoom=page-width`（⛔ 不是数字 —— 数字就是
    "居中 + 两条边"），Word 由组件按栏宽算。两只「适应宽度」按钮都亮着就对了
    （Ⓕ59 里那句 `fitWidth.value ? '#zoom=page-width'`，变异 F71）。
  - PDF：`#zoom=` 这条 PDF Open Parameter（拼在 `attachmentInlineUrl` 后面）。🔴 **必须换 `key`**
    逼 iframe 重建 —— 只改 hash 时浏览器只当锚点跳转，已加载的 PDF **不会**重新排版，
    表现是按钮点了没反应且零报错（Ⓕ59 / 变异 F65、F66）。
  - Word：`DocxPreview` 收 `zoom`（百分比）+ `fit`（**模式**），「适应宽度」由组件按栏宽实时算，
    并用 `@fit-scale` 把**实际百分比**报回父屏 —— 折成一个数字送进去的话，窗口一变它就停在
    旧值上，而按钮还亮着（Ⓕ60 / 变异 F70）。
  - 🔴 缩放用 CSS `zoom`，⛔ 不用 `transform:scale`：后者只放大画面、内容仍按原尺寸占位
    ⇒ 放大后右侧一片空白还滚不到（Ⓩ9 / 变异 F67）。
  - 🔴🔴 **2026-11-07 二次现场（用户：「doc 呢，没能全屏啊」）**：`DocxPreview` 传的是
    `className: 'pv-docx-page'` ⇒ docx-preview 把包装层渲染成 `.pv-docx-page-wrapper`；
    而 `agent.css` 里从 2026-10-25 起写的是它的**默认**类名 `.docx-wrapper`
    ⇒ 那两条覆盖（透明底、去投影、30px 内边距）与 `zoom:var(--docx-zoom,1)` **一条都没匹配上**，
    Word 一直顶着它自带的灰底 + 白色小纸居中、字号原尺寸。PDF 那半当时已好，所以只报 Word。
    Ⓩ9 原先只看"CSS 里有没有 `zoom`" ⇒ **照样绿**：判据改成把组件的 `className:`
    与 CSS 选择器**逐字钉在一起**（新变异 F72 = 只改组件那一行、CSS 不跟）。
    另：`measure()` 里 `querySelector('section')` 收窄成 `section.pv-docx-page`，
    且栏宽量到 0（`v-show` 刚翻开那一帧）时限 30 帧重试 —— 拿 0 会永远回落 100%。
  - 🆕 纸面透明 + 去投影之后与栏底连成一片 ⇒ 给纸留一道 **1px `--c-border-light`** 边
    （用户：「稍微加一点点边框即可」；Ⓩ13 / 变异 F73）。纸是 `box-sizing:border-box`，
    这道边吃的是纸内 1px，⛔ 不会把纸撑出栏宽。
  - 🆕🔴 **Ctrl+滚轮缩放**（用户：「点击到对应预览区域，然后通过 ctrl+鼠标来实现放大缩小」）：
    监听挂在 `DocxPreview` 的滚动容器 `@wheel.ctrl.prevent` ⇒ `zoomStep` ⇒ 父屏
    `stepZoom(dir, 10)`（按钮仍是 25%）。🔴 `.ctrl` 是**载荷不是口味**：去掉它，普通滚轮
    也会被 `.prevent` 吃掉 ⇒ 长文档滚不动、零报错（变异 F74）。PDF 那半接不了
    （阅读器 iframe 里的滚轮不冒泡），但 Chrome/Edge 阅读器自己认 Ctrl+滚轮。
  - 换文件复位缩放（Ⓕ61 / 变异 F68）；缩放条只给 PDF / Word（Ⓕ58 / 变异 F69）。
  - 装置：`filesview_struct_check.js` **123 → 130**、变异 **+10**（F65~F74）计数已同步
    （28 份 / **1993** 条）；`--docx-zoom` 已在 CSS 里声明（否则 `test_agent_css_scale.py`
    的 token 闸当场红 —— 那个闸是对的：`var()` 引用不存在的 token 时整条声明静默失效）。
  - ⚠️ **PDF 那半条依赖浏览器内核认 `#zoom=`**（Chrome / Edge 认，别的可能不认）。
    不认的表现是按钮点了页面纹丝不动、零报错 —— 机器验不了，只能目验。

- ✅ **文件屏右栏 · PPT 渲染后预览（.pptx → 服务端转 PDF）**（2026-11-07，**未提交**；
  后端改了 `.py` ⇒ **需要重启 :8000**；⚠️ 未目验 ⇒ 未验清单 #443）。
  用户原话：「目前生成的 ppt 可以渲染之后预览吗」。之前 `.pptx` 落在文本重排那一档，
  看到的是 `_parse_pptx` 逐页抠出来的文字（版式 / 位置 / 图片全丢，像一份大纲）。
  - 路线：**服务端转 PDF，复用已经通了的阅读器链路**（⛔ 不在前端渲染 pptx ——
    浏览器侧没有成熟的 pptx 渲染器，PDFXjs 那一族复杂版式基本不保真）。
  - 新模块 `utils/office_render.py`：白名单 `RENDERABLE_EXTS={"pptx"}`（docx/xlsx/pdf
    各自已有更好的本地预览，⛔ "soffice 认什么就放什么"）、`TIMEOUT_S=60`、模块级串行锁、
    **唯一临时 profile**（`-env:UserInstallation`，⛔ 不碰服务器既有用户目录、不受上次崩溃的锁文件影响）、
    源文件先**复制进临时目录**再转（⛔ 不在 `data/` 下留 `.~lock.*`）。
  - 🔴🔴 **失败一律是可读错误码**：`no_engine` / `failed` / `timeout` / `unsupported`。
    合成一句"转不出来"的话，「服务器没装引擎」（整台机器的事，找管理员）与
    「这份文件坏了」（换一份）就分不开了。
  - 🔴🔴 **先写 `.part` 再 `os.replace`**：半截 pdf 会被 `is_fresh` 当成缓存**永久**发出去
    （阅读器报"文件已损坏"，重开一百次都一样）；外加 `%PDF-` 魔数闸。
  - 存储：`RENDER_SUFFIX = ".render.pdf"`，**派生件**（缓存，⛔ 不是事实来源），
    与 `.parsed.txt` 同族 ⇒ `delete()` 的 `targets` 里必须一起删
    （否则用户删掉一份敏感 pptx，转换出来的 pdf 还躺在盘上 —— 同 2026-10 那次
    "行删了、旁挂还在"的事故）。
  - 两条端点（`routes_agent.py`）：`GET …/{id}/render`（JSON 结论，`ok:false` 走 **200**）
    + `GET …/{id}/render.pdf`（`application/pdf` + `inline`，**同源** ⇒ 阅读器不会被 CSP 拒嵌，
    同 `attachmentInlineUrl` 那条的理由）。转换走 `asyncio.to_thread`（同步阻塞活，⛔ 堵事件循环）。
  - 前端：`FilesView` 的 `.pptx` 分支 **先 prepare、`ok:true` 才 `pv='pdf'`**（复用阅读器 +
    现成的缩放条）；`pdfSrc` 按**后缀**选 `…/render.pdf` 或 `…?inline=1`（两档都叫 `pdf`，
    ⛔ 按 `pv` 分）；转不成 ⇒ **退回文字预览并写明原因**（⛔ 空白横幅）。
    store 加 `prepareAttachmentRender` / `attachmentRenderUrl` 两条（路径只拼一份）。
  - 装置：`tests/test_office_render.py` 6 条（假 `soffice` 脚本；真引擎不在 CI 镜像里）
    + `test_agent_attachments.py` 6 条（整份 108 条全过）；
    `filesview_struct_check.js` **129 → 134**（Ⓕ63~Ⓕ67，含**前端白名单与
    `RENDERABLE_EXTS` 逐项相等**这条跨文件判据）、变异 **F75~F79 五条如期红**；
    顺手修掉 5 条早就失效的旧锚点（F15/F16/F23/F38/F42，`--preflight` 原来报
    "原文一次都没出现"）；计数已同步（28 份 / **1997** 条）。
    pytest 变异 **R1~R4 四条如期红**（漏删转换件 / 摘掉魔数闸 / 缓存不判 mtime /
    `…/render.pdf` 不判白名单）；模块闸用例点名补了 `/render` 与 `/render.pdf`。
  - 🔴 **部署面**：`Dockerfile`（`python:3.11-slim-bookworm`）**没有装 LibreOffice**
    ⇒ 生产上默认会走 `no_engine` 那一档（文字预览 + 说明）。要上渲染预览必须在镜像里
    加安装（`libreoffice-impress` 一类，镜像会大几百 MB）。本机 macOS 有
    `/opt/homebrew/bin/soffice`，所以本地验得到 ①。
    ⚠️ `.doc`（97-2003）的降级解析找的是**同一个** `soffice` —— 装了它两处同时可用。

- ✅ **导出 pptx 版式重画（"太丑"那一批）**（2026-11-07，**未提交**；后端 `.py` 改了 ⇒
  **需要重启 :8000**）。用户原话：「目前生成的 ppt 太丑了，能优化吗」。
  - 四个真病根（前两条比配色更致命）：
    ① python-pptx 默认模板是 **4:3**、坐标全按 10×7.5 英寸排 ⇒ 投影仪上两条黑边、版式溢出；
    ② 分页只认 `#` ⇒ 报告模板「`# 标题` + `## 章节`」**整份挤成一页**；
    ③ `Table Grid` 裸表 + ECharts 默认色板；④ 图片绝对定位、与文字重叠。
  - 版式：**16:9**（13.333×7.5）· 封面（左侧色条 + 40pt 大标题 + accent 细线 + 副标题）·
    内容页（accent 短条 + 26pt 标题 + 发丝线 + 页脚「标题 / 页码」）·
    指标条（圆角卡片，`tint(accent, .10)`）· 表格（表头底白字、斑马纹、细边框、
    **按内容量选字号** 14→9pt、数字列右对齐）· 图片居中加细边框。
  - 🔴 放不下**拆页**（标题加「（续）」、正文 14pt），⛔ 不缩到豆腐块 —— 投影上小字=没字。
  - 🔴 **演示稿没有"无色版"**：`theme=None` 用 `doc_theme.DEFAULT_THEME`（business）；
    docx/pdf 的 `theme=None` 仍是逐字节一致的历史行为，⛔ 别把兜底扩散过去。
  - 🔴 `_plain` 剥掉行首 `>`（报告正文首行 `> 报告模板：…` 的引用符会原样印上封面）；
    只影响 `_plain`（docx/pdf 的正文段落走 `_runs`/`_html` ⇒ 历史字节不变）。
  - 装置：`test_doc_export.py` +4 条（16:9 & 主题上色 / 无主题兜底色 / 报告形状封面 /
    长节拆页）；变异 **D5~D9 五条如期红**（只按 # 分页 / 退回 4:3 / 表头底色用斑马纹 /
    首屏不排封面 / 不剥引用符）。7 份 grep 出的相关测试文件全过
    （doc_export 38 + report_theme 15 + spec/layout/chart 231 + cover 11）。
  - ⚠️ 视觉我用 `/opt/homebrew/bin/soffice` → PDF → PNG 逐页看过（封面/指标条/表格/图片/续页）；
    **App 里点导出那条路未目验**。`Dockerfile` 仍无 LibreOffice（那是渲染预览那条的事，
    与导出无关 —— 导出只用 python-pptx，不需要 soffice）。

- ✅ **新增导出格式「网页演示稿 `.html`」+ 文件屏内预览**（2026-11-07，**未提交**；后端 `.py`
  改了 ⇒ **需要重启 :8000**；前端 `npm run build` 已跑、产物未提交，**硬刷新即可**）。
  用户原话：「用 HTML 当演示/预览的载体」。目的：**不依赖 LibreOffice 也能在 App 里看到
  真版式**（pptx 预览那条要求服务器装 soffice，Docker 里没有）。
  - 生成：`doc_export._write_html_deck()` —— **纯字符串、同步、零依赖**（调度链路与
    `_missing("html")` 都因此为空）。版式**与 pptx 同源**：同一套 `_pptx_sections` +
    `_kpi_group` + `_pptx_split`（14pt 拆页）⇒ 封面/内容页/指标条/表格分页规则**逐条一致**。
  - 页面：`<style>` 全内联、`aspect-ratio:16/9`、`scroll-snap` 竖滚翻页、方向键 /
    PageDown/PageUp/Home/End 内联脚本；`@media print` 走 `@page{size:A4 landscape}`。
    ⛔ 无任何外链（`<link>` / `<script src>` / 网络字体 / CDN）—— 产物要能离线双击打开。
  - 🔴 模型文本一律转义后输出（`<script>alert(1)</script>` 实测被转成字面量）；
    图片走 `data:` URI 内联；数字列按 `_NUM_CELL_RE` 右对齐 + `tabular-nums`。
  - 🔴 **主题不是可选装饰**：`theme=None` 回落 `DEFAULT_THEME`（业务蓝）；CSS 里
    `primary/accent/head_bg/head_fg/tint(accent,.10)` 全部由 `doc_theme` 生成 ——
    `test_report_theme` 的 `_WRITERS` AST 闸门同步把 8 个 `_deck_*` 函数纳入
    （写死 hex / `RGBColor` 照样红）。
  - 接口面三处：`EXPORT_FORMATS` 加 `html` · `REPORT_FORMATS` 加 `html`（报告模板可选；
    三条报错文案同步改成 `pdf/pptx/html/png`） · `runner.render_chart` 把 `html` 并进
    "要画图"那一档 · `_MEDIA_TYPES["html"]="text/html; charset=utf-8"`
    （下载走 `Content-Disposition: attachment`，⛔ 不在站内当页面渲染）。
  - 前端：`ReportsView` 导出下拉新增「网页演示（.html）」；`FilesView` 新增 `pv==='deck'`
    一档 —— **先用 `attachmentBlob()` 取文本，再用 `<iframe :srcdoc>` 沙箱渲染**。
    🔴🔴 **为什么必须 `srcdoc`**：同源的 `text/html` 响应带 `X-Frame-Options: DENY` +
    `default-src 'self'`（`middleware/security.py`），`blob:` 文档**继承创建者页面的 CSP**
    ⇒ 两种常规 iframe 都被拦。`srcdoc` 不走 `frame-src`，配 `sandbox="allow-scripts"`
    （**刻意不给 `allow-same-origin`**）⇒ 稿子的脚本在**不透明源**里跑，读不到 App 的
    cookie / DOM。⛔ 绝不能改成 `v-html`（那等于在 App 源里执行稿内脚本）。
    ⚠️ 该分支必须排在 `ext === 'pdf'` **之前** —— 结构检查里 `pdfSeg` 是 pdf→isImage 的
    切片，把 html 分支塞进去会连带失败。
  - 装置：`test_doc_export.py` +5 条（自包含 3 页含封面 / 无外链 / 指标条+数字右对齐 /
    模型文本转义 / 图片 data-URI）；变异 **D10~D13 四条如期红**（指标条恒不渲染 /
    封面类名摘掉 / 图片分支变空壳 / 段落转义摘掉）。前端
    `filesview_struct_check.js` **134 → 135 条**（Ⓕ80：`srcdoc`+`sandbox` 且**不含**
    `allow-same-origin`、html 分支在 `attachmentBlob` 之后置 `deck`、⛔ 无 `v-html`），
    变异 **F80 如期红**且逐字节还原。`run_all` **28 份 / 1998 条**全绿。
  - ⚠️ 我用 playwright 截了封面 / 指标条 / 表格三页看过（深蓝左条、accent 细线、引用符
    已剥、表头白字斑马纹）；**App 里 FilesView 的 deck 预览未目验**（⇒ `pending-browser-verification`）。
  - ⚠️ 已知未做：`doc_parser` **没有 html 分支** —— 导出的 `.html` 若被重新上传进会话，
    会落到纯文本档（标签原样显示）。本条只服务「导出 + 预览」，不影响判据。

- ✅ **文件分享（匿名只读链接 · 可设时长）**（2026-11-07，**未提交**；后端 `.py` 改了 ⇒
  **需要重启 :8000**；新表 `file_shares` ⇒ alembic 托管的库要 `alembic upgrade head`；
  前端 `npm run build` 已跑、产物未提交；⚠️ 未目验 ⇒ 未验清单 #445）。
  用户原话：「我想在所有的文件，都加上一个分享的按钮，可以设定分享的时间」；
  三处口径由用户拍板：**任何拿到链接的人**（无需登录）· **预设几档**（1 小时 / 1 天 /
  7 天 / 30 天 / 永久）· 分享页**在线预览 + 下载**。
  - 模型照抄既有卡片/看板分享：**sid 即凭证**（`uuid4().hex`，128bit）· 到期按
    「不存在或已过期」一律 404（⛔ 不暴露"这条存在过"）· 撤销仍要登录且只认建链接的人。
  - 新表 `file_shares`（`models/utilities.py`）+ 迁移 `b8f2d4e6c1a3`（幂等 `_has_table` 守卫，
    **当前唯一 head**）；`utils/file_share_store.py` 收全部读写。
  - 🔴🔴 **`expires_at` 三态**：`NULL` = **永久**（选「永久」落 0 小时）/ 未来 / 过去。
    把 NULL 当过期 ⇒ 永久链接当场打不开，且任何地方都不报错。
  - 🔴🔴 **公开面只回这一份文件**：`public_dict` 不带 tenant / owner / 会话 id / 附件 id；
    `path_for` 只用记录自己的四元组拼路径（`shared_path`，三道穿越判），⛔ 不接受调用方传路径。
  - 🔴🔴 **内联白名单不含 `text/html` / `image/svg+xml`**（能在本站源里执行脚本）；
    `.html` 演示稿的分享页预览走「取文本 + iframe `srcdoc` 沙箱」，与文件屏同一条口径。
    `Cache-Control: no-store` —— 否则浏览器/CDN 一缓存，到期就形同虚设。
  - 级联：删附件 / 清空会话 / TTL purge / 空间注销 **四条都撤链接**
    （`attachments.py` 里懒引用 `file_share_store`，失败只 warning ⛔ 不带崩删除）。
  - 模块闸：公开读面 `GET /api/v1/file-shares/…` 进 `NON_MODULE_ROUTES`
    （模块关掉时链接照样能打开）；建/撤仍在 `/api/v1/agent/attachments/…` 的 `_GATE` 下。
  - 前端：`FilesView` 每行 下载 / **分享** / 删除；浮层 `Teleport` 到 body，**点开先读**
    当前状态（⛔ 打开就生成）；五档时长；链接显示 `location.origin + /fs/{sid}`（复制绝对
    地址，走 `lib/clipboard.js` 两路复制）；撤销**两击**（⛔ `confirm()`）。
  - 公开页 `static/fileshare.html`（`/fs/{sid}`）：文件名 / 大小 / 有效期 + 下载；
    预览分 `pdf` / `image` / `text` / `html`（srcdoc 沙箱）/ 仅下载五档。
  - 🆕 2026-11-07 用户：「分享出去的文件都支持预览吗？能做到吗。再就是预览页面能不能
    占据屏幕大点」—— 两件一起做了：
    - **页面铺满视口**：`100dvh` 三行布局（顶栏 / 预览 / 无），`min-height:0` 让 iframe
      自己滚；旧的 980px 居中卡片撤掉；另加「全屏」按钮（`requestFullscreen`）。
    - **原字节读不了的档也有预览**：`public_dict` 多下发两个**服务端判出来的事实** ——
      `text_preview`（`{id}.parsed.txt` 在）与 `render_pdf`（后缀可转**且**这台机器装了
      `soffice`）。`raw` 端点加 `?as=text`（发解析产物，`X-Truncated: 1` 如实标截断）
      与 `?as=pdf`（`ensure_pdf` 转到 `{id}.render.pdf`，匿名面也有全局串行闸 + 缓存）；
      新增 `GET /api/v1/file-shares/{sid}/prepare`（JSON 说结论，照
      `prepare_attachment_render` 的先例）。
    - 页面选路：pdf/图片/纯文本/html 照旧 → **docx 在页内真排版** → `render_pdf` 先试 PDF
      → `text_preview` 给文字（**必须写明「版式没有保留」**）→ 都没有才「只能下载」。
    - 🆕 **docx 走 docx-preview**（用户当天分享一份 `.docx` 报告，看到"文字、版式不保留"
      后回「？？」）：与「文件」屏**同一个库、同一组选项**（`renderHeaders/Footers/
      Footnotes/Endnotes=false`、`useBase64URL=true`、按分页符断页），「适应宽度」量纸原宽
      再算比例（量前先把 zoom 归 1）。库是**仓库自带**的两份：
      `static/js/lib/jszip`（3.10.2）+ `static/js/lib/docx-preview`（0.4.1），
      🔴 **必须先 jszip 后 docx-preview**（后者加载时读 `window.JSZip`）。
      这条路**不依赖服务器装 LibreOffice**（生产镜像没有）。`.doc`（OLE2）它读不了，仍退文字。
    - 路径复用同一份实现：`attachments.py` 新增 `shared_text_path` / `shared_render_path`，
      `text_path_of` / `render_pdf_path_of` 委托过去（同 `path_of` → `shared_path`）。
    - 🆕 **`.md` 默认给渲染后的样子**（用户当天追问「分享出去之后还能看到渲染后的效果吗」）：
      顶栏多一颗「源码 / 渲染」切换。库**只用仓库自带的** `lib/marked` + `lib/dompurify`
      （CSP `script-src 'self'`，⛔ CDN），按需注入、加载失败退纯文本。
      🔴 与前端 `lib/md.js` 同源的两道安全：① 源文本 `<` 全转义（根除原始标签注入）；
      ② `DOMPurify.sanitize`（拦 `javascript:` 这类**不含 `<`** 的 URL 注入）——⛔ 少一道都不算数。
      正文排成 900px 可读栏，外链一律 `target=_blank rel=noopener`。
  - 🆕🔴 **时长档"点击没反应"**（用户报障）：`.tk-btn` **全仓没有通用的 `on` 规则**
    （只有 `.pv-sheet-tabs` / `.rpt-wiz-cardfoot` 两处按屏私有）⇒ 点档位只换了内存里的
    `shareHours`、屏上一个像素不动，看着就是按钮坏了。补 `.fl-share-opts .tk-btn.on`
    与 `.fl-row .tk-btn.on`；结构检查 Ⓕ87 + 变异 F86 钉住。
  - 🆕🔴 **分享管理不同步**（用户报障）：`GET /shares/list` 现在**合并**卡片/整板与文件分享
    （文件那条 `kind:"file"`、`question=filename`、**带 `url:"/fs/{sid}"`**）；
    新增 `DELETE /api/v1/file-shares/{sid}`（登录、按租户、**含已过期**）。
    门户 `share-list-modal` 按 `kind` 选端点与地址（删除 ⛔ 再拼 `/shares/...`，
    复制 ⛔ 再拼 `/share/...`），徽标多一档「文件」。
  - 装置：`tests/test_file_share.py` **31 条**（存储层/预览事实 12 + 公开端点 10 + 登录面/管理面 6
    + 分享页形状 3；`?as=text` / `?as=pdf` / `/prepare` 三条都有用例，转换用假 `ensure_pdf`）；
    `test_agent_attachments.py` / `test_module_routes_coverage.py` / `test_agent_css_scale.py`
    **全绿**；`filesview_struct_check.js` **135 → 142**（Ⓕ81~Ⓕ87）、变异 **F81~F86 六条如期红**；
    计数四处已同步（28 份 / **2005** 条）。

- 📄 全局方向（四条，含拆壳/五态/性能键盘）与实测数据：**`docs/agent-ui-global-optimization.md`**.

_以下为立项时的原始判断（2026-11-06，保留作对照）_

- **现状规模（2026-11-06 实测）**：`ReportsView.vue` **6517 行**、`ExtView` 2783、`ChatView` 2134、
  `EvalView` 1393、`AgentConfigPanel` 1282；`static/css/agent.css` **5577 行 / 只有 23 个 `--c-*` 变量**。
- **方向（按先后，⛔ 别一上来换框架）**：
  1. **设计 token**：间距 / 字级 / 圆角 / 状态色收成变量。现在颜色写死导致「深色缺口」反复出现
     （对比度判据是 `--c-bg` 不是 `--c-surface`，见 [[agent-workbench-design]]）。
  2. **状态完整性**：空 / 加载 / 失败 / 无权限 / 超时五态，多数视图只有 1~2 态；长任务（报告/采集）缺「进行中」的可感知反馈。
  3. **拆壳**：把 6517 行里的表格 / 抽屉 / 操作条 / 空态抽成可复用块，顺带统一列宽与行高。
  4. 性能（大表虚拟滚动、轮询与 SSE 的边界）与键盘可达性（报告屏主从两栏是高频操作）。
- ⚠️ 待用户确认：这条指的是**整个智能调度模块**，还是只指「报告调度」那一块（`ReportsView` 的调度 tab）。

### [x] F-2 全局运行大屏加「杭州受害人地域分布」动态地图 —— **已落（2026-11-07，未提交；⚠️ 浏览器未验 ⇒ #418）**

- ✅ `GET /api/v1/stats/bigscreen/geo?city=3301&days=0&fresh=1`（`api/routes_crud_stats.py`），
  纯函数在 `utils/victim_geo.py`；用例 `tests/test_victim_geo.py` **15 条**。
- 口径已定：**常住地**（`case_victim.address`）· 时间窗 `days=0` = 全部，>0 才加 `report_time` 过滤 ·
  旧区名归并（下城→拱墅、江干→上城、下沙/白杨→钱塘）· 名单随地图包（13 个区县）。
- 状态四桶：`ok` / `disabled`（模块没开、包没装、业务库没这张表）/ `denied`（RLS 或列级权限）/
  `error`。🔴 缓存键 `(tenant_id, username, role, city, days)` —— 行级规则按人裁行，⛔ 不能只按租户。
- ✅ **前端同批已落**（`static/bigscreen.html`，手写页无构建）：
  - 页头第三个切换键 / `?view=geo` 可直投；`VIEWS`/`VIEW_TITLE`/`VIEW_SCOPE` 一处定义，
    ⛔ 标题别再写回三元表达式（加第三个视图时会静默显示成"运行屏"）。
  - 左：`echarts.registerMap('octoever-city', pack.districts)`（地图包只拉一次）+
    `map` 系列（`visualMap` 色阶，🔴 `seriesIndex:0` **只染色块**）+
    `effectScatter` 涟漪点（重心 = 面外环顶点算术平均，⛔ 不引 `echarts/extension`）。
  - 右：人数/金额/有数据区县 三颗 KPI + Top8 条形榜 + **`unmatched` 那条黄色提示**
    （🔴 匹配不上的必须单列摆出来，⛔ 不许只显示 13 个区 —— 那是"看起来覆盖全市"）。
  - 数据面复用 `data`（geo 载荷没有 `blocks`）⇒ `load()` 三分支；`renderCharts()` 首行按视图分流。
  - 装置：模板编译闸门新增 4 条接线判据（**其中 `fmt` 没 return 那条是实测抓出来的 bug**），
    变异 **M20/M21/M22/M23** 逐条如期红；`node --check` 内联脚本通过、模板 `@vue/compiler-dom` 编译通过。

- **数据在哪**：业务库 `case_victim.address`（常住详细地址，自由文本）+ `case_info.crime_address`；
  地图包 `data/maps/hangzhou`（另有 `zhejiang`），读面 `GET /api/v1/maps` / `/{key}`（`api/routes_maps.py`）。
- **后端（本项先做这条）**：新增一个聚合块，区县名单**从地图包取**（`utils/map_registry.get_pack`），
  用一条 `CASE WHEN address LIKE '%西湖区%' …` 的 `GROUP BY` 在库里聚合，返回
  `[{name, victims, amount}]` + `matched/unmatched` 两个计数。
  🔴 **匹配不上的行必须单列**（⛔ 不并进某个区、⛔ 不丢），否则地图看起来「覆盖全市」是假的。
  🔴 挂在 `routes_crud_stats.py` 的大屏入口下：缓存键 `(tenant_id, is_admin, …)`、`fresh=1` 强刷、
  `require_module` 同一道门；⚠️ 少 `ensure_loaded()` 会让整块恒为 0（[[agent-bigscreen-design]]）。
- **前端（后续）**：ECharts `map` + `effectScatter` 涟漪点 + `visualMap` 色阶 + Top5 滚动榜；
  数据变化走 `setOption(..., {notMerge:false})` 让色阶**过渡**而不是整图重画。
- ⚠️ 未定：口径用「常住地」还是「案发地」；时间窗（近 30 天 / 全部）。

### [x] F-3 导出报告的文字样式与布局 —— **文字层级 + 目录 + 章节分页 + KPI 色块已落（2026-11-07，未提交；⚠️ 肉眼未验 ⇒ #419 / #422）**

- ✅ **实测出来的根因**（不是缺颜色）：`brief`/`official` 两档里 **H1/H2/H3 全是 16pt**，
  且所有段落的 `space_before`/`space_after` 都是 `None`（Word 按 0 处理）⇒ 标题紧贴正文、
  三级一样大。`brief` 的卖点本来就是"收排版"，三级同字号等于没做。
- ✅ 改法：`doc_export.py` 里新增 `TextStyle` + `_TYPO` 量表（`layout → 角色 → 样式`），
  `_heading` / `_caption` 两个助手全部从表里读 —— ⛔ 别再往 writer 里加 `if`。
  - `official`：**字号仍是三号 16pt**（GB/T 9704 靠字体分层级，⛔ 别放大冒充），
    补 **加粗 + 段前 24/12/12 + 段后 12/6/6**；H3 也吃主题色。
  - `brief`：真字号层级 **20 / 16 / 14** + 段前 18/12/8。
  - 标题/表题 `keep_with_next`（标题不再孤零零留在页脚）；图片段 keep（图与图题同页）。
  - 表格：首行 `w:tblHeader`（跨页重复表头）+ 每行 `w:cantSplit`（单行不被切两半）。
  - 🔴 `plain` 一个字节没动（历史行为），判据 L6 钉住。
- 装置：`tests/test_report_layout.py` +5 条判据 / 变异 **L2~L6** 逐条如期红；同目录 30 passed。
- ✅ **第二批（2026-11-07）：目录域 / 章节分页 / KPI 色块**（`doc_export.py`，两档共有）。
  - **目录**：标题 ≥ 3 条时插一个 `TOC \o "1-3" \h \z \u` 域 + `w:updateFields`，
    Word/WPS 打开即重算；🔴 标题段必须挂 `w:outlineLvl`（我们的标题是直排格式，
    不套内置 `Heading 1/2`）—— 不挂的话域**一条都收不到**，目录空白且 Word 不报错。
    ⛔ **不预生成假条目**：页码由 Word 按实际分页算，编一份改一个字就对不上。
  - **章节分页**：一级标题 `page_break_before`；**第一个不吃**（封面/目录已分过页，
    再分一次就是首章前一张空白页）。
  - **KPI 色块**：单值指标行 `- **名**：值` 的**连续列表块**并成一排浅色卡片
    （小字标签 + 16pt 加粗值，底色 = 主题色向白混 12%）。🔴 必须**跨块合并** ——
    `report.builder` 每个单值指标各写一个列表块，不合并永远是三行缩进段落。
    ⛔ `（该口径下没有数据）` 不许变卡片（那是把缺口装成一颗指标）。
  - `plain` 档依然一个字节不动（L6 + 新用例各钉一道）。
  - 装置：`tests/test_report_layout.py` +7 条判据 / 变异 **L7~L12** 逐条如期红。
- ✅ PDF / 长图两条出口已接（见 F-4 的「三条全落」）；目录只收 1~3 级，`####` 不进目录。
- ⚠️ 未验：用 **Word / WPS** 打开一份新导出的报告，看层级、目录、分页、色块
  是否真的对（#419 / #422）。**目录必须目验**：域不更新时只有一行占位文字。

- _以下为立项时的原始判断（2026-11-06，保留作对照）_

- **现状**：`utils/doc_export.py` 把 markdown 解析成 h/p/list/table/code/image 四类块 → python-docx；
  `utils/doc_theme.py` 只提供颜色与表格底纹；`report/spec.layout` 有 `plain/brief/official` 三档。
  图表是图片所以「好看」，文字因为缺样式所以「没结构」。
- **缺口**：标题只有字号差（无字重/颜色/段前段后）、无目录、无章节分页、无页眉页脚页码、
  列表与结论区没有版式、KPI 区只能写成普通段落。
- **方向**：把排版从 `if` 分支升级成**样式表**（Word 命名样式 + 段前段后 + 行距 + 缩进），
  再加目录域 / 章节分页 / 页眉页脚 / 图题表题 / 结论色块。
- 判据建议：导出后断言 styles 存在与段落样式名、分页符数量（⛔ 不做逐像素比对）。

### [x] F-4 报告呈现层 —— **三条全落（2026-11-07，未提交；⚠️ 肉眼未验 ⇒ #423）**

- ✅ **三条（用户「都做」）**：
  - **② 长图（一张大图）**：`png` 进 `EXPORT_FORMATS` / `REPORT_FORMATS` / 前端 `EXP_FORMATS`。
    `export_async()` 分流 → `_write_png()`：900 CSS px 宽 × 1.5 缩放，**整页截一张 PNG**
    （标题、正文、表格、彩色标题条、图表全在里面）。高度上限 16000 px，超了**明确报错**
    （⛔ 不悄悄截半张：群里发出去没人看得出下面少了）。
    🔴 同步入口 `export()` 对 png **明确拒绝**并指向 `export_async()` —— 调用方都在事件循环里，
    它要是"默默做点什么"，用户拿到的是一个后缀 `.png` 的表格。
  - **① PDF 出口**：新增 `_write_pdf_browser()`（chromium `@page` A4 + 真页号页脚 +
    表头底色，样式与长图**各一份**：一张滚动宽条 vs 一叠 A4 纸，合成一份必然有一边错）。
    `_missing("pdf")` 变成**双路**：有 playwright 即放行，没有则回落 `_write_pdf()`（PyMuPDF
    Story，历史行为逐字节不变）。🔴 回落按**部署能力**判，⛔ 不是"失败了再试一次"。
    `Dockerfile` 在 `ENABLE_PLAYWRIGHT=1` 分支装 `fonts-noto-cjk` —— slim 镜像里一个中文字体
    都没有，缺字体时中文变豆腐块且**不报错**。
  - **③ 邮件带 PDF**：`generate_report(pdf_copy=True)` 在**定时且计划有收件人**时多存一份 PDF
    （只在原件是 docx 时做）；`send_single(attachments=[...])` 支持多附件（原件在前、PDF 在后）；
    正文如实写「另附 PDF 版」，没做成写「PDF 版没生成：原因」（⛔ 不谎报）。
    手工「立即跑一次」不送信 ⇒ 不渲 PDF。
- 装置：`tests/test_doc_export.py` +2 用例 / 变异 **D3、D4**；
  `tests/test_report_schedule.py` +3 用例 / 变异 **F4-1、F4-2**（均逐条如期红）。
- ⚠️ **未验**：真机出一次 PDF 与长图并目视；镜像开 `ENABLE_PLAYWRIGHT=1` 重建后
  `fc-list :lang=zh` + 中文 PDF 是否真不糊（#423）。runner 里 `pdf_copy` 那段只有**接线**
  被判据钉住，没有端到端用例（要真库 + 真附件目录）。

- _以下为立项时的原始判断（2026-11-06，保留作对照）_

- ✅ 调研结论已落文档，含**本仓硬约束**（这三条决定了"选了也得改镜像"）：
  - 🔴 `Dockerfile` 的 `ARG ENABLE_PLAYWRIGHT=0` ⇒ chromium **默认不装**；
  - 🔴 **镜像里没有任何中文字体**（`grep font` 零命中）⇒ chromium 出 PDF 前必须先装
    `fonts-noto-cjk` 并 `fc-list :lang=zh` 验一条，否则中文走 Unifont **点阵**、放大就糊；
  - ~~🔴 邮件链路只挂 docx（`report/delivery.py`）⇒ PDF 再好也进不了附件~~（✅ 已解：见上面 ③）。
- ✅ 推荐：正式件**继续 python-docx**（F-3 已把层级补上）；展示件先走
  **Chromium + `@page`**（复用 `mermaid_render.get_browser()`，⛔ 别起第二个浏览器），
  需要目录/交叉引用时再叠 **Paged.js**（MIT）。
- ⛔ 不选：Typst（多一个二进制 + 中文要自带字体）、Vivliostyle（**AGPL**）、
  WeasyPrint（与 chromium 功能重叠却多一套系统依赖）。
- ✅ 用户 2026-11-07 拍板「都做」⇒ 三条已落（见本节顶部）。

- _以下为立项时的原始判断（2026-11-06，保留作对照）_

- **两条出口分开选，⛔ 别混成一个**：
  - **正式件（docx，邮件附件）**：`docxtpl`（python-docx-template）＋ 一套设计好的 .docx 母版，
    保留 Word 可编辑性；比手写 `python-docx` 画版式省一个数量级。
  - **展示件（PDF / 彩色大图）**：**Paged.js**（MIT）＋ 已有 Chromium（Playwright）—— 跨页大图、
    页眉页脚、目录、脚注都能做，且不新增服务。备选 Typst（快、Apache-2.0，但要二进制 + 中文字体）；
    Vivliostyle 是 AGPL，商用前先看法务。
- 与「方案 / skill」的关系：呈现层可以包成一条**报告呈现方案**（指令 + 参数 + 版式），
  但渲染本身必须是代码能力 —— ⛔ 别让模型现写 HTML。
- ⚠️ 待定：正式件是否必须保持 docx（当前邮件链路只挂 docx，见 `report/delivery.py`）。

### [x] F-5 全局大屏改**一屏**（地图主角）—— **已落（2026-11-07，未提交；⚠️ 浏览器未验 ⇒ #424）**
> 形态随后被 **F-6 可配置化**扩展（固定版变成「默认布局」，其余照旧）⇒ 以 F-6 为准。

- 用户原话（按时间）：①「分布不合理，各类都混在一起了」②「受害人分布…屏上可选」
  ③「信息量太多，触发时效、频率低的可以去掉」④「没有凸显哪些数据图表最重要」
  ⑤「受害人那张区域分布图也结合在一起，不分为多块，放不下轮播也行」。
- ✅ **最终形态 = 一屏**（⑤ 直接采纳：地图做主角，一屏放得下，轮播不需要了）：
  - 页头 **Tier 0 状态条**：`health` computed —— 有异常先报异常
    （智能体未完成轮数 / 通知失败 / 数据源异常 / 采集失败 / 提取失败 / 任一模块取数失败），
    全正常才是绿点「运行正常」；主屏载荷没到 ≠ 正常（加载中 / 状态未知）。
    🔴 `denied`（成本/通知/审计对非管理员）**不进状态条** —— 它既不表示健康也不表示故障，
    只在页脚写「成本与通知仅管理员可见」。
  - **地图卡**（左，主区）：标题 + 三档着色口径 + 四档时间窗药丸；`#c-geo` 占满剩余高度；
    地图**每个区县标签直接写「区县名 + 当前口径数值」**（榜单取消后的替代：投屏没人悬停）；
    卡内合计行 = 受害人 / 涉案金额 / 人均涉案（当前口径那格提亮）+ 覆盖区县数。
    🔴 合计行三格在 `!geoOk` 时**必须是「—」**（`geoTotal` 兜底是 0 ⇒ 直渲染就是谎报零）。
  - **右栏**：4 个运行数字（今日问答 / 今日采集 / 今日提取 / 智能体）+ 最近通知。
    🔴 「一屏最多 4 个数字 + 1 张主图」；采集为 0 时只在 hint 写「近 7 天 N 次」，
    提取没有 7 天窗口 ⇒ 用「累计任务 + 今日处理」兜底，⛔ 不编口径。
  - **页脚**：近 7 天成本 / 语义库 / 资产台账（库存类，不该占正屏但必须能查）。
  - **移除**（有意，不是漏删）：11 颗 KPI 卡、8 张趋势图（各模块屏仍有）、
    区县 Top8 榜单、涟漪点（动效只给异常）、整个轮播（`rotate/rotateSeconds/tick` 分支、
    页头轮播控件）、「受害人分布」独立视图。
- ✅ **`?view=geo` 旧深链兼容**：`readView()` 映射到 `ops`（⛔ 别让老投屏链接变空白页）。
  `?view=assets` 资产治理屏**原样保留**（没有页头入口，直投）。
- ✅ **两个数据面并行取**（`Promise.allSettled`）：`/stats/bigscreen` 与
  `/stats/bigscreen/geo?days=`；缓存键与权限裁剪都不同（geo 按人裁行）⇒
  **地图失败只写卡片里**（`geoWhy`），不占页头整屏 `error`。
  `geoPayload` 是独立 `ref`（⛔ 别再复用 `data` 的 blocks 载荷）。
- ✅ 保留上一批的屏上可选：三档指标（人数/金额/人均）+ 四档时间窗，存 localStorage；
  色阶命中数 => 线性、金额/人均 => `sqrt` 归一（只进 `visualMap`，tooltip 读 `raw`）；
  人均未知 = `null`；时间窗**真进请求**。
- 装置：`tests/test_portal_templates_compile.py` 68 passed；接线断言重写为
  「一屏存在」+「轮播/geo 独立视图**不存在**」+「两个端点并行 + days 进请求」+
  「合计行四态」。变异 **M18~M26**（9 条，含 M25 合计行画成 0、M26 地图绑到不存在的
  geo 视图）逐条如期红、逐字节还原后 68 passed。
- ⚠️ **未验**：真机**登录态**一次没看过（#424）。匿名只能验结构：1600×900 与 1000×900
  无横向溢出、无 pageerror、页头状态药丸 + 地图卡（原因文案）+ 右栏 4 数字 + 页脚三项都在。

### [x] F-6 全局大屏**可配置**（自选组件 + 拖拽排序 + 数字卡放大）—— **已落（2026-11-07，未提交；⚠️ 浏览器未验 ⇒ #425）**

- 用户原话：「能不能弄成可配置的大屏，我想放什么数据图表在上面可以自定义。然后就是位置
  可以支持拖拽展示的。另外…我点击右上方的几张卡片其实是无法展开成对应的图表的。」
- **三个决策（已拍板）**：① 配置存**空间级**（后端存，同一空间所有屏一致；⛔ 不用
  投屏机 localStorage）② 拖拽粒度 = **排序 + 尺寸档**（小 3 / 中 4 / 大 6 / 主图 6×3 行 /
  通栏 12 栏）③ 点右上 4 个数字卡 = **临时放大成主图**（带「← 返回布局」，⛔ 不改保存的布局）。
- 🔴 **初始页是左右分**（用户追加要求：「地图与其他的图表不要上下分布，左右分布比较好」）：
  默认布局 = 地图「主图」档占**左列整列通高**，运行数字 / 问答趋势 / 采集趋势三块「大」档
  在**右列自上而下**。🔴 「主图」与「大」同宽（6 栏），**差别只在高度** —— 只给宽度、
  不给三行高，地图会被压成和一张趋势图一样高，又退回上下分布。
  `grid-auto-flow: row dense`：删掉主图后右列三块回填左列，⛔ 不留整列空白。
- 🔴🔴 **地图区县名必须由 map 系列画**：⛔ 不能写成 `geo` 组件 + `geoIndex` ——
  绑了 `geoIndex` 之后 ECharts 把渲染交给 geo 组件、**忽略系列上的 `label`**，
  整张图一个区县名都不出现（2026-11-07 SSR 实测：有 geoIndex 时文字节点 0 个，
  去掉后名字与数值都在）。只有一个系列，本来也不需要第二个组件对齐投影。
- ✅ **组件目录唯一真值** = `utils/bigscreen_layout_store.py::WIDGETS`（11 个：
  geo / numbers / nl2sql_trend / crawl_trend / extraction_status / semantic_top /
  agent_reasons / cost_module / governance / audit_category / alerts_recent）。
  前端「可用组件」由 `GET /stats/bigscreen/layout` 下发，⛔ 前端不另抄一份名字与顺序
  （只有一份 `WIDGET_FALLBACK` 兜底首屏，并由用例钉住与 Python 目录逐 key 对齐）。
- ✅ **落点**：`Tenant.config["bigscreen_layout"]` = `{"widgets":[{key,size}]}`，
  **无 Alembic 迁移**（照 `agent_config_store` 复用 `_config_locked` / `_get_config` /
  `_save_config`，⛔ 不套 `_items` 那族）。
  - **读面 fail-open**：缺键 / 畸形 / 空表 / 库读失败 ⇒ 默认布局；逐元素归一
    （不认识的 key 丢、非法 size 回落该组件默认档、同 key 只留第一次）。
    🔴 空表**也**回落默认 —— 空屏不是合法用户意图，它是「这份配置读不出东西」。
  - **写面严格**：非空、白名单、不重复、size 合法，否则 `ValueError` → 400。
    ⛔ 别把畸形值悄悄修好再存（那会让用户的错误操作得到一个 200）。
  - PUT 走 `_require_admin`（admin / super_admin），并写审计「更新大屏布局：…」。
- ✅ **屏上形态**：`.wall` = 12 栏网格（`grid-auto-rows: minmax(150px, 1fr)`，
  `overflow:auto`）；`.w-sm/md/lg/xl` = span 3/4/6/12（xl 另占 3 行）。
  头部「自定义」→ 配置条（+ 组件 / 恢复默认 / 状态字）+ 每卡右上尺寸档与「移除」；
  **原生 HTML5 拖拽**（`dragstart` / `dragenter` 就地重排 / `dragend` 才落库，⛔ 不引第三方库）。
  窄屏 ≤1180px 单列。
- ✅ **数字卡放大**：`FOCUS_SPEC` 把问答/采集/提取/智能体四张卡映射到
  nl2sql_trend / crawl_trend / extraction_status / agent_reasons 四张图；
  放大态是独立 section（`.focus-wall`），保存的布局不受影响。
- 四态纪律**沿用**：`ok` 才画；`disabled`/`denied`/`error` 卡片里写原因，
  ⛔ 绝不画成 0（`widgetOk` / `widgetWhy` 与地图卡同一套）。
- 装置：`tests/test_portal_templates_compile.py` + `tests/test_bigscreen_stats.py`
  **83 passed**；新增 4 条后端用例（默认回落 + 普通用户 403 / 管理员保存往返 /
  写面六种畸形一律 400 且不落库 / 读面逐元素归一）。
  变异 **M15~M17**（后端：去默认回落、放行未知 key、放行非法 size）、
  **M27~M31**（前端：openFocus 失效、dragenter 失效、返回值漏 focusView、
  PUT 改 POST、目录兜底漏一条）与 **M32~M34**（重新绑 geoIndex、主图档退回通栏、
  服务端默认尺寸与前端兜底漂移）逐条如期红，逐字节还原后复跑全绿。
- ⚠️ **未验**：真机**登录态**（管理员）一次没看过 ⇒ #425。匿名只能验结构：
  1600/1100/760 三档无横向溢出、无 pageerror；mock 接口下增删改拖放/放大/返回均已走通，
  截图目视默认布局在 1600×900 **左右分且一屏放满**、mock 地块上名字与数值都在。
  真实杭州地图包（13 个区县）缩小到半宽后 label 会不会互相压、真机拖拽手感未验。

### [x] F-7 全前端体检 · 第一批 6 条红项 —— **已落（2026-11-07，提交 `b303aa9f`，含在 `v0.203.0`；⚠️ 未目验 ⇒ #428）**

用户原话：「调度整个前端页面，是否有可优化的空间」。三路并行只读审计（性能 / 五态可用性 /
重复与结构），合并清单交用户后**只批了 🔴 那 6 条**，本条就是这 6 条。⛔ 别把它读成"体检做完了"。

- ① **导出会静默失败**（`ExtView.exportServers`）：`a.click()` 之后**同步** `URL.revokeObjectURL`
  —— `click()` 只是**开始**下载，浏览器还没把 blob 读走。改 `setTimeout(..., 60000)`，
  与 `SkillUploadView` 同一口径。
- ② **未知状态画成绿色**（`lib/report-text.js::runStatusCls`）：认不出的状态落 `'ok'`，
  而 `runStatusText` 对同一份值说的是"未知" ⇒ 文案说不知道、颜色说一切正常。改落 `'warn'`。
- ③ **失败横幅冒充步骤**（`ReportWizard`）：`wizErrTitle` 原来写死「生成候选失败」，
  而**确认**那一步的 `catch` 也复用它 ⇒ 候选明明生成好了、只是确认断了，屏上说生成失败、
  候选列表还好端端在下面，用户会去重新生成白等一轮。改成三步各说各的
  （生成候选失败 / 确认失败 / 结构没能铺进表单）。
- ④ **回放列表两态合一**（`EvalView`）：原来只有"这个集合还没跑过"一支 ⇒ 请求在途时、
  以及读取失败后（`catch` 把 `runs` 清成 `[]`）都会说没跑过，而下面那条红色
  「回放列表读取失败」同时还在 —— 两句话互相打脸。拆成三态；刷新键 `:disabled` + 换字
  （`runsBusy` 用**计数**不用布尔：切集合会并发两次请求）。
- ⑤ **toast 对比度**（`App.vue`）：白字压在 `--c-success` / `--c-danger` 实底上约 2.5:1
  （低于 AA），且这两枚 token 深浅两套主题同值。改 `--c-*-light` 底 + `--c-*-text` 字
  （与 `.ev-msg` / `.ext-msg` 同口径）。⚠️ 注释⛔ 写进 `:style` 表达式 —— `@vue/compiler-core`
  解析不了表达式内的块注释（当场报 `Unterminated comment`）。
- ⑥ **注释记号漏到屏上**：`⛔` / `🔴` / `ℹ️` 写进了字符串字面量、`**不落库**` 的 `**` 写在模板文本里
  ⇒ 用户看见一枚 emoji / 两个星号。已清（TracePanel 改 `<strong>`）。
  🔴🔴 **`●` 与 `❌` 一个都没动** —— 那不是漏网的 emoji：`●` 是用户 2026-10-01 点名要的
  印刷体圆点（`✅` → `●`），`❌`/`⏱` 在验证债里明写"原样留着，待目验"，且 `step5` 的
  ⑦/⑨ 两条断言**逐字钉着**它们。第一版把它们一并扫掉 ⇒ `run_all` 当场两条红，已整份还原。
  ⇒ **判据**：清理屏上字形前先 `grep` 一遍 `checks/`，被钉住的字形是**已定形**，不是债。

验证：`node checks/run_all.js` **27 份 / 1937 条全绿**；`npm run build` 通过、产物在工作区；
未改 `.py`（**不需要重启 :8000**）。

⚠️ **本批改了行为与文案**（不只是结构）⇒ 六条都要真机看一眼，登记在 **#428**。

### [x] F-8 结构检查的**变异锚点已空转 15 处** —— ✅ 已修（2026-11-07，装置债；⛔ 不是判据债）

`node checks/mutate.js --preflight` 逐份扫出（2026-11-07，**committed 状态就红**，
⚠️ 本批没碰这些文件，⛔ 别记成 F-7 引入的）：

| 检查 | 条 | 症状 |
|---|---|---|
| `step5_struct_check.js` | M30 / M38 | 锚点原文（`onMounted(() => window.addEventListener('keydown', _extOverlayEsc))`）**在 HEAD 里根本不存在** |
| `toolsview_list_detail_check.js` | T2 / T13 / T94 / T99 | `agent.css` 长到让通用片段命中 **3 处**（`min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}` 之类） |
| `filesview_struct_check.js` | F2 / S5 / Z2 / Z5 / Z9 / F35 | F2 是收尾时才露出来的第 6 条；F35 命中 2 次，其余零命中 |
| `filesview_render_smoke_check.js` | R3 / R4 / R14 | 零命中（FilesView 已改形态） |

🔴 空转的变异**看起来是绿的**：`--only` 只验被点到的那几条，不 preflight 就永远发现不了。
⇒ 修法只有一条：**把锚点改成逐字唯一**（多半要带上前后文），⛔ 不是删变异、⛔ 也不是把断言放宽。
⚠️ 这也说明 `--preflight` 该进"改任何被锚定的文件"的常规动作，而它现在**不在 CI 里**
（每条变异是一次完整检查进程，跑不起全量）⇒ 只能人工跑。

**✅ 已修（2026-11-07，只动 `checks/` 四个文件，⛔ 一行源码都没改）**：15 条锚点全部改成
**逐字唯一** —— 多半是给通用片段带上选择器/前缀（`.tv-name,.tv-desc{`、`.tv-pg-pill{`、
`.nav-badge` 那三行、`.files-view{`），或跟上下一行把它定死（F35 两处同名调用 ⇒ 锚到
带 `lib/sheet.js` 的那一处）；纯改形态的（F2/R3/R4、M30/M38、S5、R14）按现状重写。
`--preflight` 27 份**全部**"恰好命中 1 次"；受影响 15 条 `--only` 逐条如期红、逐字节还原后
复跑全绿；`run_all` 27 份 / 1937 条仍全绿。🔴 **顺带记下两条装置教训**：
① 预检输出被 `tail` 截过就**别当成全貌**（F2 就是被截掉的那条）；② 用脚本重写锚点时
`[原文, 改成]` 是**一元组两元素**，写成 `[[原文], [改成]]` 会被预检当场按"不是两元组"拒掉。

---

### [x] F-9 前端体检 · 性能第一批 —— **已落 2 条（2026-11-07，提交 `6d4e6318` / `15207ce0`，含在 `v0.203.0`；⚠️ 未目验 ⇒ #429）**

体检的性能子报告列了 11 条，本批只落**改动面最小、收益可度量**的两条；其余仍在待办
（见本节末尾），⛔ 别把这条读成"性能做完了"。

- ① **markdown 逐条重渲染**（`lib/md.js`）：对话屏是 `v-html="render(m.answer)"` 写在 `v-for` 里
  ⇒ 流式时每个 SSE 增量都会把**整条线程**（恢复线程最多 200 轮）的每条助手消息重跑一遍
  `marked.parse` + `DOMPurify.sanitize`，而其中只有最后一条在变。加**结果缓存**（Map，200 条，
  命中挪队尾按插入序淘汰）。🔴 键**必须含 `opts`**：`FilesView` 传 `{breaks:true}`、对话屏不传，
  只按原文做键会把两边的 HTML 串味，而屏上看着都"渲染得好好的"。
  ⚠️ 缓存的是**消毒后**的 HTML（再 sanitize 一遍结果不变）；⛔ 别改成缓存 `marked.parse` 的
  中间结果 —— 那才是安全防线所在。
- ② **九屏全打进入口块**（`App.vue`）：除对话屏外八屏改 `defineAsyncComponent(() => import(...))`。
  入口块 **614.44 kB → 281.75 kB**（gzip **220.90 → 103.99 kB**）；按需块：ReportsView 187.18、
  ExtView 60.78、EvalView 35.54、AgentStatsView 13.48、FilesView 12.28、SkillUploadView 11.01、
  ToolsView 10.55、TasksView 2.41 kB。对话屏**刻意保持静态导入**（首屏就是它，异步化只会多一帧空白）。

**连带的装置修正（⛔ 不是判据放宽）**：
- 「产物里有 …」这一类指纹断言原来只读入口块 `index.<hash>.js`。代码分割后本屏的静态类名
  住在**自己的按需块**里 ⇒ 5 份检查（`step5` / `step2b` / `toolsview_list_detail` /
  `agentstats` / `skillsupload`）改成**拼所有 `dist/js/*.js`** 再 grep。
  ⚠️ `bundles.length === 1`（入口块唯一）那条**不动** —— 那是另一件事。
- `agentstats` / `skillsupload` 的「`App.vue` 导入了它」改成**两种形态都收**
  （静态 `import` 或 `defineAsyncComponent` 里的 `import(...)`）。⛔ 别放宽成"提到文件名就算"。
- 🔴 顺带修掉一条**在 HEAD 上就空转**的变异 **N12**（`skillsupload`）：红串原挂
  `'写在按钮之前'`，而那句话在 `SkillUploadView.vue:217` 的说明正文里**又出现一次**
  ⇒ 删掉 `<summary>` 之后按字面 grep 的那条断言照旧绿（第 25 条陷阱：匹配到邻居）。
  改挂按 `indexOf` 判层次的那条断言（`'住在 `<summary>` 里'`）。

验证：`run_all` **27 份 / 1937 条全绿**；`--preflight` 四份受影响检查全部"恰好命中 1 次"；
`step2b`(77) / `toolsview`(113) / `agentstats`(42) / `skillsupload`(43) / `step5` 全量变异逐条如期红、
逐字节还原后复跑全绿。未改 `.py`（**不需要重启 :8000**）。

**体检性能清单余下的 9 条 —— 逐条复核后：4 条已落、5 条不成立（2026-11-07，同一提交）**

已落（都是"原来每帧重算，现在一份 memo"的形状，行为不变）：
- ① **重复的 `GET /agent/config`**（`stores/app.js`）：`ChatView.onMounted`（页脚预算）与
  `AgentConfigPanel.onMounted`（左栏展开）在同一 tick 各发一次。两次本身无害，但
  `loadAgentConfig` 是**整体替换** `agentCfg` ⇒ 先回来的那份会被后回来的旧值顶掉，
  而两次都"成功"、没有一处报错。⇒ 加**在途 Promise 去重**（`_cfgGet`）。
  ⚠️ 体**留在 `loadAgentConfig` 里**（IIFE 包一层）：`step2b_struct_check.js:770` 按函数名
  取体再 grep 四条读数纪律，抽成独立函数 ⇒ 当场 4 条红（红得像是"纪律没了"）。
- ② **串行 bootstrap**（`stores/app.js`）：`syncFilesUnread` 与 `loadTools` 互不依赖，
  合并成 `Promise.all`。两处都在身份那次 `await` **之后**起跑，抢跑问题不存在。
  ⚠️ `filesview` 的 **S8** 与 `toolsview` 的 **T37** 两条变异锚在这两行上 ⇒ 同批改成整行锚。
- ③ **`cardDirty` 每帧 N 次 `JSON.stringify`**（`ExtView.vue`）：签名改 `computed` 一次算全表
  （键仍走 `srvKey`，与 `_baseCards` **同一份键**）。
- ④ **`tenantBuckets(p)` 一屏算两遍**（`AgentStatsView.vue`：`v-for` + 空态 `v-if` 各一遍）：
  按 `p` **对象**做 WeakMap 键 —— 每次刷新换新对象，缓存自然失效；⛔ 别按 `tenant_id` 做键
  （同空间换窗口后桶会变而 id 不变）。

不成立（复核后**不改**，⛔ 别照着原报告去"修"）：
- ⑤ `v-mermaid` 的 `updated` 重扫：只有 `v-html` 真的换过的那条消息会触发 `updated`；
  `refresh()` 已是"扫一遍 → 有未渲染的才防抖"。要提前退场只能再加一次 DOM 查询，
  与省下的那一次同价。
- ⑥ 滚动热路径 `querySelectorAll`：`syncPinnedQ` 每帧一次 `querySelectorAll('.msg.user')`
  + 至多 N 次 `getBoundingClientRect`。改用缓存节点表会在"同长度的整体替换"（`restore`）
  下拿到**已脱离文档**的节点（rect 全 0 ⇒ 钉错问句），而节流会改 `lastDist` 的读取时机
  （贴底判定，见 `scrollToEnd` 那条注释）⇒ 收益不值这个风险。
- ⑦ ReportsView **9 个 deep watch**：全文件只有 **1 个** `deep: true`（`draftSave` 那条）。
- ⑧ ReportsView **逐条并发绑定 POST**：全文件**没有**绑定写请求；绑定就是 `savePlan`
  那一次 POST 里的 `bindings` 字段。
- ⑨ TracePanel **聚合每帧重算**：`turns` 是 `computed`，而 `build()` **不读 `m.answer`**
  ⇒ 流式增量不会让它失效；只有 `procs` 追加（工具调用）与 `meta` 落地（done）会重算，
  那两次本来就是"内容真变了"。

验证：`run_all` **27 份 / 1937 条全绿**；`step2b`(77) / `agentstats`(42) 全量变异、
`filesview` S8 / `toolsview` T37 / `step5` M213 逐条如期红，逐字节还原后复跑全绿；
27 份 `--preflight` 全部"恰好命中 1 次"。

### [~] F-14 智能调度：确定性计算 / 代码沙箱 / 子智能体 —— 🚧 **批 1~6b 已落地（2026-11-08，`v0.206.0`）**

- 设计稿：[`docs/agent-compute-sandbox-design.md`](agent-compute-sandbox-design.md)。
- 三阶段：① `dataset_join/filter/aggregate`（零沙箱）② `run_python` + sandbox sidecar ③ 子智能体（先顺序后并行）。
- ✅ **批 1 已落地**：三个只读工具 + 登记簿复用 + `tests/test_agent_datasets.py`
  （20 条断言 / 变异 3 条全红）· 连带 timeout 表 / 工具标签 / 四份名单已同步。
- ✅ **批 2 已落地（R1 方案 A）**：`query_results` 进快照（`_snapshot_payload` 存整份
  `asdict(ctx)`）· 三条判据（含 JSON 往返 + 老快照缺键仍可恢复）· 变异 `B1b-4/5` 2/2 红。
  🔴 恢复后的数据 = **暂停那一刻**的数据，⛔ 不是"重新查了一遍"。
- ✅ **批 3 已落地（sandbox sidecar，unix socket）**：`agent/sandbox_server.py`（标准库 only）
  + `agent/sandbox.py`（flock 跨进程排队 / 有界等待 / 永不抛异常）+ `sandbox/Dockerfile`
  + compose `sandbox` 服务（`network_mode:none`、`read_only`、512M、`pids:64`）+ 4 个
  `agent_sandbox_*` 设置。判据 `tests/test_agent_sandbox.py` **17 passed / 1 skipped**，
  变异 `SB-1~SB-5` 5/5 红。细节与偏离见设计稿 §4.9。
- ✅ **批 4 已落地（`run_python` + opt-in，默认关）**：工具 `RUN_PYTHON`
  （`needs_approval=True` / `write_op="create"` / `replayable=False`）+ handler 二次复验
  opt-in（fail-closed）+ 日配额（默认 50，锁内判上限与自增、跨日重置）+ 结果落会话附件
  + 审计只记 `code_sha1`；`build_tools` **仅开通时装配**。超管页「代码执行」列
  （`user.html` 空间管理 tab —— 原先落在孤儿页 `spaces.html`，2026-11-08 搬入并删页）、
  `TenantUpdateRequest/Out.run_python_on`（`None` = 不动）。
  判据 `tests/test_agent_run_python.py` **13 passed**，变异 `RP-1~RP-6` 6/6 红；
  受影响 12 份文件 **414 passed**；前端结构检查全绿 + `agent-dist` 已重建。
  细节与偏离见设计稿 §4.10。
- ✅ **批 5 已落地（`run_subagent` 顺序版）**：复用 `run_agent`（不是新引擎），
  子运行 `store=None` + `task_id=父任务`（成本归属父任务）· 只读白名单
  （`sql_query` / `kb_search` / `dataset_*`，`run_subagent` 不在里面）· 两道递归防线
  （白名单 + `subagent_depth`）· 预算只收紧（≤6 轮 / ≤60 秒 / 子运行登记簿是全新对象）·
  日配额 `subagent_day`（默认 20，与 `run_python_day` 分开记账）· `deny_approval=True` 纵深闸门 ·
  取消靠父层 cancel 传播（`CancelledError` 原样抛）· 摘要 ≤2000 字、`unfinished` 如实回传。
  判据 `tests/test_agent_subagent.py` **18 passed**，变异 `SUB-1~SUB-10` 10/10 红；
  受影响 44 份文件 **1326 passed**；前端结构检查全绿 + `agent-dist` 已重建。
  细节与**两处有意偏离**（不做 `parent_step`/不转发子 SSE）见设计稿 §5.4。
- ✅🆕 **批 5 修正（2026-11-08 第一次真跑撞出来的三条，全落）**：
  ① 子运行**不再发** `external_tools_note`（它的判据是"specs 里有没有 `mcp__`"，而子运行
  白名单里永远没有外部工具 ⇒ 每次必中一句**假**告警「没有挂上任何能力包」，父层据此
  以为"子智能体没有工具可用"）；② 触顶且正文为空时补一次**收口轮**
  （`loop._closing_turn`，不带工具、不占 `max_iters`）—— 原来触顶直接零交付；
  ③ 预算定小了（"串行查三件事"的任务注定吃光 4 轮）—— 见下一条「预算升为设置项」。
  判据 **21 passed** / 变异 `SUB-1~SUB-13` **13/13 红** / 细节见设计稿 §5.5。
- ✅🆕 **配置面（同日）**：`agent_subagent_daily_limit` / `agent_tool_run_subagent_timeout` /
  `agent_subagent_max_iters` / `agent_subagent_max_seconds` **四项**进 `_WRITABLE`
  ⇒ 「用户中心 › 平台配置 › 智能调度」里**可以改了**（hot，无需重启）。
  顺带给「hot 但只读」那一档补了原因（沙箱 socket / 排队档原来是无输入框也不解释）。
- ✅🆕 **预算升为设置项（同日）**：轮次 / 秒数从 `tools.py` 平台常量升为
  `agent_subagent_max_iters`（默认 **8**）/ `agent_subagent_max_seconds`（默认 **90**），
  `_subagent_budget()` **每次派发现读**；外层 `agent_tool_run_subagent_timeout` 75→**110**
  （必须 > 自身秒数，否则外层先掐断、收口轮跑不完，用例
  `test_外层超时盖得住子智能体自身预算` 钉着）。
  🔴 轮次与秒数**必须成对调**：每轮 ~8~12s，只加轮次是空旋钮。
  判据 21 passed / 变异 `SUB-1~SUB-13` 13/13 + `SR1~SR4` 4/4 红。
- ✅🆕 **子运行进度可见（同日，契约 5 → 6）**：新增 stage `subagent_progress`
  （载荷 `{idx, phase, iter, tool, ok}`）+ loop.py 的 contextvar 通道
  （`_SUBAGENT_EVENT_SINK`，set 在 `asyncio.wait_for` **之前**）+ 前端把它挂在
  父层那一行的 `idx` 上（「第 N 轮 · 正在调 X」）。子运行的三档之外**不转发**
  （正文/思考一律不转，否则混进父层回答）。细节与五条纪律见设计稿 §5.6。
  判据 30 passed / 变异 `SUB-5/13/14/15/16` 5/5 红；前端 28 份 / **2016 条**全绿。
  🔴 它**不解决**"父层在 `await`"这个形态问题（那是并行/异步派发的事，设计稿 §5.2）。
- ✅🆕 **超时也必须收口（同日第二次真跑，三条缺陷）**：① 收口轮原来只接「轮次用尽」，
  真跑里 **90 秒先到**（5 轮 ≈ 90s）⇒ 补 `_timed_out` 这条失败路径；② 收口闸门原来是
  「正文为空」，而超时/触顶交出的 `answer` 是**调了工具那一轮的开场白**
  （「最后核实各表记录数」）⇒ 判据改成「有没有走到最终答案轮」；③ 超时发生在工具执行
  中途 ⇒ 末尾 `AIMessage` 有 `tool_calls` 没回应，收口轮会被网关 400 ⇒ 新增
  `_fill_missing_tool_results()`。预算随之 90 → **120 秒** / 外层 110 → **160 秒**
  （"外层 − 自身"那一段现在**是收口轮的预算**，不再是余量）。
  判据 27 passed / 变异 `SUB-1~SUB-19` **19/19** + `SR1~SR4` 4/4 红；受影响 7 份 220 passed。
  细节见设计稿 §5.7。
- ✅🆕 **收口轮跑了、但它还是"查不明白"（同日第三次真跑）**：这次先核清了事实 ——
  审计行 `轮次=3 耗时=62919ms 摘要=1171字` + 日志 `整体超时（>60s）` ⇒ **收口轮确实跑了、
  也写了 1171 字**，上一批修的三条是真生效的。真正的两条病因：① 白名单**缺了**
  `schema_describe` / `schema_preview` / `metrics_dictionary` / `metric_query`
  （用户派的子任务**就是**「查清口径、涉及哪几张表」⇒ 它只能拿 `sql_query` 猜表名）；
  ② 子运行**不知道自己有几轮几秒**，把每轮都当"还能继续查"，最后一轮还在写开场白。
  修法：四个只读工具进白名单（`metric_query` 走指标端点，权限/RLS/脱敏在服务端）+
  `loop._subagent_budget_note()` 在子运行**首跑**的 `messages[0]` 里写清预算与
  「最后一轮不要再调工具」+ `max_seconds` 说明改成「⛔ 别为了『避免超时』调小」
  （真跑里父模型正是这么想，把 120 收成 60，提前被掐断）。
  判据 29 passed / 变异 `SUB-20/21/22` 3/3 红（还原后 29 passed）。细节见设计稿 §5.8。
  ✅ **2026-11-08 18:26 真跑通过**（重启后第一次派发）：审计行
  `工具=schema_describe,schema_preview,metrics_dictionary,metric_query,sql_query
  轮次=5 耗时=45829ms 摘要=3257字` ⇒ 白名单确实换成了新的；日志 `完成 iters=5
  elapsed=45828ms unfinished=False`、**没有**「子运行收口轮」也没有「整体超时」
  ⇒ 它是自己收的尾。⇒ 此前几轮的病根确认是"**查不明白**"，不是"收口不动"。
- ✅🆕 **批 6a 已落地（并行 `run_subagents`，2026-11-08，`v0.206.0`）**：三个岔路口按用户拍板
  （每空间 opt-in **缺键=关** / 并发数 `agent_subagent_max_parallel` 默认 **2**、可调 1~8 /
  同批做 6b 后台派发 ⇒ 先做 6a）。单发与并行共用 `_spawn_subagent`（五条口径只有一份），
  并行只是 `asyncio.gather`；**逐个扣配额**（用完的那几个不派、如实回传）；
  `tasks` 份数 > 并发上限 ⇒ **直接拒绝**（⛔ 不排多波：波数 × 单子预算会冲破外层超时）；
  每份摘要按 4000 字总预算均分。事件契约 **6 → 7**（`subagent_progress` 加**可选** `sub`，
  单发帧逐字节不变）；超管页多一列「并行子智能体」。
  判据 37 passed / 变异 `SUB-23~26` + 改锚的 `SUB-3/5/14` **7/7 红**；受影响 8 份 **235 passed**；
  前端 28 份 / 2016 条全绿 + `agent-dist` 已重建。四处**刻意偏离**草稿见设计稿 §5.2 落地表。
  ⚠️ 界面未目验 ⇒ `docs/pending-browser-verification.md` ⑩。
- ✅🆕 **批 6b 已落地（后台派发，2026-11-08，`v0.206.0`）**：`run_subagents(..., background:true)`
  ⇒ **立刻返回**（"已派出 N 个，稍后投递"），父层不再 `await`。投递箱 `_SubagentOutbox`
  挂在本次 run 的 contextvar 上（⛔ 全局）；**每轮模型调用前 drain**，回执以 `#1/#2` 编号 +
  `_wrap_untrusted` 包裹、6000 字总帽。🔴 **一处必要偏离**：装机的
  `langchain_anthropic` 对非连续多条 system 直接 `ValueError` ⇒ 回执**追加到 `messages[0]`
  正文尾部**（与 `_note_disabled_tools` 同形），⛔ 不插第二条 `SystemMessage`、⛔ 不伪装
  `ToolMessage`；代价是每次投递失效一次前缀缓存。收尾/暂停/异常三条路径都 `cancel_all`
  并等收干净；说明**幂等**只写一次（`settled` / `pending_note`）。用量**每轮**记进父投递箱
  （`usage_sink`）+ 父层一次性合并 ⇒ **被取消的子运行那部分 token 也计入**。
  无投递箱 ⇒ 拒绝且**不扣配额**（choke 在扣配额之前）。
  判据 `test_agent_subagent.py` **41 passed** / 变异 `SUB-27~31` **5/5 红**；
  受影响 6 份 **233 passed**；前端 28 份 / 2016 条全绿 + `agent-dist` 已重建。
  三处**刻意偏离**草稿见设计稿 §5.2 的 6b 落地表。
  ⚠️ 界面未目验 ⇒ `docs/pending-browser-verification.md` ⑪；⚠️ `.py` 改动 ⇒ 需重启 :8000。
- ✅🆕 **调参（2026-11-08 用户拍板）：秒数 120 → 300 · 递归 1 → 2 层**：
  `agent_subagent_max_seconds` 300（一个口径 = 查指标字典 + 看表结构 + 试查，120 秒只够
  两三轮）；外层单发 160 → **340**、并行 170 → **350**（自身预算 + 收口 25 + 余量，用例
  `test_外层超时盖得住子智能体自身预算` 钉着）。递归 `_SUBAGENT_MAX_DEPTH = 2`
  （父 → 子 → 孙）：`_SUBAGENT_SPAWN_TOOL` 只在 `child_depth < 2` 时进子运行默认白名单；
  `_spawn_subagent` 到上限时滤掉并回落取数白名单；handler 用 `>=` 拒绝。
  `_run_subagents`（并行）仍只在主智能体这一层。工具描述新增「典型触发」一行（口径类
  问题 / 多口径对比 / 找制度依据 / 理表关系）⇒ 前缀缓存一次性失效。
  判据 `test_agent_subagent.py` **45 passed**（+4）/ `test_settings_registry.py` **20 passed**；
  变异 `SUB-3 / SUB-32 / SUB-33 / SUB-34 / SR3 / SR4` **6/6 红**；受影响 6 份用例全绿
  （tools+loop+flow 116 passed / mcp_catalog 全绿）。
  细节见设计稿 §5.2 的「🔧 2026-11-08 调参」表。
- ⏭ **下一批候选**：阶段 3 三块已收官。后台派发的**真跑**观感验证（配额不足/取消/成本）
  只能等真模型跑；容器边界仍待在能跑 compose 的机器上补测（见下）。
- ⚠️ 跑的是目标文件，不是全量 pytest；⚠️ `.py` 改动 ⇒ 需重启 :8000 才生效。
- ⚠️ **容器边界未在本机验证**：断网 / 只读根 / 512M 下 pandas 余量 / 并发 1 的真实排队，
  需在能跑 compose 的机器上 `docker compose build sandbox && docker compose up -d sandbox` 后补测
  （`SANDBOX_INTEGRATION=1`）。
- ⚠️ **批 4 的界面未目验**：超管页「代码执行」勾选/徽章、批准卡里的代码可读性、执行后
  文件出现在「文件」板块 ⇒ 见 `docs/pending-browser-verification.md`。
- ⏭ 下一批 = `run_subagent`（顺序版，批 5）。
- 🔴 阶段 3 开工前必须先读设计稿 §2（现状五条）与 §6（`space_toggleable` 陷阱 / 停用表缺键=全开 / 提示词缓存）。
- ⚠️ 设计稿不含代码改动，本文也⛔ 不把设计稿内容抄一遍。

## 3.7 2026-11-15 用户提出的「实体关系检索（图索引）」—— 设计稿待拍板

- 起因：用户把语义层「图谱」tab 理解成图索引页（搜手机号/身份证 ⇒ 展开关联受害人、涉诈高亮），
  问「这和设计初衷是不是不一致」。事实：那屏只画**术语**的上级/互斥（已改名「术语关系」，见
  `docs/pending-browser-verification.md` #479）；实体图是**另一个能力**。
- 关系：即 `docs/domain-capability-roadmap.md` §4.3 实体与空间层 / 批次 C1
  （「按实体 id 展开关系，而不是让模型写八表 JOIN」），此前只有路线图，**没有设计稿、没有代码**。
- 🆕 设计稿：`docs/entity-relation-retrieval-design.md`（v0.1，**待拍板**）。
- 三个岔路口（设计稿 §11）：① 入口（数据地图新 tab / 问答结果卡 / 两者）；② 默认深度与宽度；
  ③ 脱敏口径（谁能看完整号码/身份证）。
- 🔴 P0 开工前必须拿到**真实客户库表结构样本**：现有字段名与空值率全部来自演示库
  （`scripts/seed_demo_case_db.py`，合成数据）。⛔ 别照演示库臆造实体。
- ⚠️ 这是**新能力**，不并入语义层配置；入口归属与权限口径定稿前⛔ 不动代码。
- 🆕 **2026-11-15 已拍板并开工**（`docs/entity-graph-p0-plan.md` §11）：入口=独立导航项「研判图谱」；
  `produces` 为空合法；`empty` 是独立态、**不终止**。P0-1~P0-4 已落地（**未提交**）：
  `entity_graph/` 六个模块（vocab / step / gates / graph / runner / prompt）+ `POST /api/v1/entity-graph/query`
  + 4 个平台配置键（`entity_graph_*`，热生效）+ 侧栏「研判图谱」屏（`GraphView.vue`：执行时间线 /
  详情抽屉 / 结果图谱 / 七档状态灯 / 双向溯源），74 条后端用例全绿 + 64 条前端结构断言（13 条变异全红）。
  🆕🔴 **孤立点纪律（2026-11-15，用户实测「深度 5 / 步数 15 出来一堆单独分支」后加）**：
  ① 跳数只在**新实体用边接回已有图**（种子/前序节点）时才累减 —— 只产出节点、不连边的旁支
  是叶子，⛔ 不消耗跳数；回执会明说「未消耗，不要再以它为起点」。
  ② 界面默认隐藏 0 度节点（种子除外），图例底部给「显示未连接实体（N 个）」开关；
  后端 `counts` 仍是全量，界面只改「画不画」。
  ③ 回执 `graph_digest` 把 0 度节点单列成「孤立节点（… ⛔ 不要再以它们为起点）」，
  可展开清单只列有度节点 + 种子（种子第一步本来 0 度，划成叶子会让模型第一步后停住）。
  🆕🔴 **2026-11-15 首跑即断流已修**：`DECIMAL / DATE / TIME / bytes` 进 `step_result.rows`
  与 `done.graph` 属性后，路由的裸 `json.dumps` 抛 `TypeError` ⇒ 整条流在跑到数据那一步断掉、
  前端只看到 `model_error`。现全部 SSE 帧走 `_sse_frame` + `_json_default`（编码口径与
  `api/pipeline.py` 结果出口一致），并有用例走**真实循环**复现该形状。
  🔴 **界面尚未在浏览器里验过**（记 `docs/pending-browser-verification.md` #485，⛔ 别写成已验）。
  ⚠️ 真实客户库样本仍未拿到，当前只用演示库（`scripts/seed_demo_case_db.py`）验证过链路。
  🆕 **2026-11-15 P1 已落地（未提交）**：
  ① **条件研判**：没有锚点时先聚合、再按 Top-K 展开；K 走 `entity_graph_top_k`（平台配置），
  **只进提示词**、⛔ 不截断聚合统计。🆕 **Top-K 后只许从图上已有节点 id 继续**
  （`id = …` / `id IN (...)`，⛔ 再用地区/类型/金额条件重查全量）；新增**收口**规则：
  图上有互不相连的组时先查一步共享实体（账户/号码/设备/案件）桥接，确实没有就在
  `summary` 如实说明「N 个互不相连的案件/对象」，⛔ 编造边或中间实体。条件题（无种子）
  每轮回执再提醒一次，锚点题不打扰。
  ② **custom 边上限可配**：`entity_graph_max_custom_edges`（标准关系不占额度）。
  ③ **关系词表平台化**：新增 `entity_graph/custom_vocab.py`（标准 14 种**不可改**，只增改
  custom；严格校验、坏配置按「没有追加」跑并留 warning、按请求 ContextVar 装载/复位）+
  超管端点 `GET/PUT /api/v1/admin/entity-graph-vocab` + 平台配置屏「研判图谱 · 自定义关系」卡。
  ④ **类型字典接线**：公安包升 1.3.0，语义层新增
  `case_info.case_type → case_type_dict.type_code`；研判提示词把语义层表关联按 **ACL 后可见的
  表/列**过滤后注入「已知表关联」（表结构降级 ⇒ 整块不下发）。
  ⑤ **并行独立步**：平台配置 `entity_graph_max_parallel_steps`（2026-11-30 起**默认 5 / 硬上限 20**；0 = 关）。
  开启后模型可输出 `{"steps": [...]}`；独立性按**批前**节点 id 判定（批内互相引用 ⇒ 整批拒绝、
  一步都不执行）；批内 SQL 有界并发，图与事件按**声明顺序**合并；N 步计 N 步、跳数批前预留；
  单步失败不影响同批其余步。关闭时提示词与旧版**逐字节一致**（新段整块不出现）。
  ⇒ 实体图后端 **110 条用例**全绿（本轮新增 1 条）+ **93 条前端结构断言**（**35 条变异**全红）。
  🔴 新入口卡未在浏览器验过（`docs/pending-browser-verification.md` #486）。
  ⚠️ 已装 1.2.0 的空间需在技能包列表点「更新」才会补到新关联（版本升了才会显示可更新）。
  🆕 **2026-11-15 界面三栏工作台（用户拍板）**：左=结果图谱（`flex:1` 主视图）· 中右=执行过程
  320px · 最右=步骤详情 400px（选中才出现，独立兄弟栏，⛔ 再塞回底部抽屉）；≤1200px 详情改
  右滑浮层、≤900px 竖排。判据见 `entitygraph_struct_check.js`（M27~M29）。
  🆕 **P2 进度**（`docs/entity-relation-retrieval-design.md` §9）：① agent 工具接入
  ✅ 已落（2026-11-19，路由句 + `done` 帧，⚠️ 真模型「会不会调」未验 #491）② 涉诈 / 风险标签
  ✅ **公安口径已落**（2026-11-20，E5；金融口径 ✅ E5b）③ 串并案扩展 ✅ **已落**（2026-11-20，E6；
  ⚠️ 浏览器未验 #496，模型侧召回未度量 —— 见下面 E6 条目）④ 实体归一 ✅ **已落**（2026-11-20，
  E7；⚠️ 浏览器未验 #497 —— 见下面 E7 条目）⑤ 运行台账 ✅ **已落**（2026-11-20，E8；
  ⚠️ 浏览器未验 #498 —— 见下面 E8 条目）。
  🆕 **P0 收口已完成（2026-11-15）**：① 图数据带 `provenance.row_ref`（节点/边两条），
  悬浮提示与点开详情都显示**具体行**；点图节点/边直接开来源步详情，结果表里**高亮那一行**
  （`#行号` 按下标、映射列值按单元格相等）② 步骤详情新增「本步产出」：新增/合并 × 点/边
  **四档计数** + 具体节点/边名单（图未到时用 `graph_delta` 的 id 占位）③ 判据 84→**101**、
  变异 29→**44**（M30~M44）；全量结构检查 **2141 条**。 ⚠️ 仍**浏览器未验**。
  🆕 **大图渐进已做**：默认最多画 **120** 个节点（选中的步/种子优先 → 关系数降序），
  图例下方如实写「还有 N 个未画」+「画出全部」按钮（显式展开）；重新查询复位。
  🆕 **取证摘要已做**（2026-11-15，需重启 :8000）：`entity_graph/brief.py` 确定性 Markdown
  （问题 / 起始实体 / 终止原因 / 规模 / 执行过程含 SQL 原文 / 关键实体），放进 `done.brief`；
  前端图谱卡头「取证摘要」下载 `.md`（文件名带 `request_id`）。🔴 模型没给结论就写
  「（模型没有给出结论）」，**⛔ 程序替它编一句**。实体图用例 110→**112**。
  🆕 **案件类型独立成节点（2026-11-15，用户实测「近期案发率如何」后修）**：
  现象=结果图只有「类型—受害人」两两连线、没有案件枢纽。根因=模型把类型名塞进 `case`
  节点（合并成一个假案件），且 SQL 只返回两列、`produces` 只能声明一对边。修法：① 词表
  加 `case_type`（案件类型，`indigo`）与 `case_of_type`（案件 → 类型，**不消耗跳数**）；
  ② 提示词新增「类型 / 案件 / 枢纽」段：类型⛔ 冒充案件、案件 id 必须是案件号、三段画法、
  SQL 少一列就只能画一对边、程序⛔ 自动补中间节点；③ 前端深浅两套 palette 补 `indigo`。
  实体图用例 112→**113**；结构断言 104→**107**、变异 47→**50**；全量 2144→**2147**。
  ⚠️ 仍**浏览器未验**（#485 ⑭），且需重启 :8000 后新提示词才生效。
  🆕 **深色 ECharts 配色已补**（2026-11-15）：`GraphView.vue` 新增 `TOKEN_COLOR_DARK`
  （八种令牌亮档，深色卡底 `#132238` 上逐一量过 ≥4.5:1），`tokenColor` 按 `data-theme`
  选组；浅色那组**逐字节不动**。🔴 ECharts `dark` 主题只管字/轴，**不管 series 颜色**
  ⇒ 只切主题不换 palette 时 blue 3.0 / slate 3.4 / violet 3.7 / teal 4.3 全糊。
  ⚠️ 仍**浏览器未验**（#485 ⑬）。
  🆕 **共同起点「本次研判」（2026-11-15，纯前端）**：用户要求「不再出现那种分散的节点，
  能不能有共同的一个节点」。结果图**多于一组**互不相连时补一个**非实体**根（虚线圆角框，
  每组只挂一根虚线到该组关系数最多的点）；只有一组时不补。🔴 根⛔ 计入节点数、点它不清空
  选择、没有 provenance；图例脚注与悬浮都写明「不是实体 / 组间这次没有查到关系」。
  ⛔ 后端不生成它（`produces` 只画模型声明的实体与关系，摘要仍写「N 个互不相连」）。
  结构断言 107→**112**、变异 50→**55**（M51~M55）；全量 2147→**2152**。
  ⚠️ 仍**浏览器未验**（#485 ⑮）；纯 `GraphView.vue`+`agent.css`，强刷即可。
  🆕 **图谱观感重做（2026-11-15，用户报「太单薄」）**：节点加卡底色描边 + 轻投影，标签加字底
  光晕并截 14 字，种子金边；边加粗、箭头放大，**≤12 条边的小图把中文关系名横排写在线上**
  （`rotate:0`，⛔ 默认会沿边旋转），节点标签碰撞时 `labelLayout.hideOverlap` 自动藏；
  画布加点阵 + 极淡中心晕；「本次研判」改深灰实心牌。已用本地 ECharts 5.6 + 无头 Chrome
  出图看过深/浅两版，⚠️ 真实屏仍**浏览器未验**（#485 ⑯），且这次只是外观层、无新断言。
  🆕 **观感第二轮（2026-11-15 用户报「颜色有点深、土」+ 高亮回不去）**：① 浅色令牌整体换亮档
  （indigo 改 `#6366f1`，断言/M50 同步）；画布底去掉彩色中心晕，只留点阵。② 🔴 新增
  「显示全部」出口（`clearFocus()`）：点过执行过程的某一步后，图谱栏标题右侧出现，清
  `selected` / `hitSteps` / `pickedRefs` / `drawer` 四样并重画；详情栏的 × 仍只关详情、
  不复位高亮。断言 112→**113**、变异 55→**56**（M56）、全量 2152→**2153**。⚠️ #485 ⑰ 未验。
  🆕 **观感第三轮 · 圆大小按层递减（2026-11-15 用户报「从锚点第一层第二层，圆应该递减」）**：
  从种子（`step_id=0`）出发，按**图上画出来的边**做多源 BFS 得层号（⛔ 拿 `step_id` 当层号：
  一步可同时产出第 1、2 层），圆 = 36/28/22/17（层内按关系数 ≤+3.2，顶不到上一层），
  与种子连不上的点 15；没种子的条件题退回按关系数。图例加「先后」一行，悬浮加「层级」。
  断言 113→**114**、变异 56→**57**（M57）、全量 2153→**2154**。⚠️ #485 ⑱ 未验。
  🆕 **边标签（2026-11-15 用户报「拖动节点，边关系的描述文字没跟着移动」）**：本地**未复现**
  （无头 Chrome + Playwright 真鼠标拖，边标签随线中点走，ECharts 5.6.0 行为正确）；但顺手查出
  🔴🔴 `labelLayout.hideOverlap` **连边标签一起藏**（3 点 2 边只画出 1 个关系名、9 边星形也只画 1 个）。
  故 `hideOverlap` 改为**只作用于节点标签**（按 `params.dataType` 分辨）。断言 114→**115**、
  变异 57→**58**（M58）、全量 2154→**2155**。⚠️ #485 ⑲ 未验；用户若仍看到「字不动」需现场信息。
  🆕 **P0/P1 验收欠账（不是新功能，继续挂着）**：⑤ 浏览器未验 #485/#486
  ⑥ 真实客户库样本未拿到（只按演示库校准）⑦ 条件题收紧后的提示词**未用真模型复跑**。

### [x] E5b 金融口径标签规则 + 金融演示数据真值 —— ✅ 2026-11-20 落地（`f680ed62`；⚠️ 浏览器未验 #495）

- **现状**：`demo_finance` 12 表已灌（`scripts/seed_demo_finance_db.py`，E1b 验过 `doctor.check=ok`），
  但 `FINANCE_PACK.label_rules` **为空**（`entitygraph_struct_check.js` 专门钉着「金融包零规则」）⇒
  切到金融库跑研判，图例只会显示「本领域包没有标签规则」，整套标签能力在金融侧**一次也不会亮**。
- **要补三件**：
  ① **四条金融口径**（建议：大额转账 / 高频夜间交易 / 多账户归集（集中转入、分散转出）/ 共用设备）；
     🔴 阈值必须按 `demo_finance` 的真实分布重新定 —— ⛔ 抄公安的「≥50 次 / ≥30 万元」：两库的
     账号基数与交易行数差着量级，抄过来要么**全中**（图上一片徽标、失去指向）要么**全不中**；
  ② **真值**：照 `scripts/demo_ring_truth.json` 造 `scripts/demo_finance_truth.json` + `--verify`
     （⚠️ 现在的金融脚本**没有** `--verify`，**没有** `seed_meta` 幂等标记，验不了真假命中）；
  ③ 🔴 **先定补充方式**：`seed_demo_finance_db.py` 是「**空表才灌**」⇒ 对已灌过的库**补不进去**。
     照公安那套要另加 `seed_meta` 标记式**追加**脚本（`rings_v1` 同款），⛔ 用 `DROP DATABASE`
     重灌当方案（会冲掉手工改过的行，脚本自己也明写「不替你删库」）。
- **验收**：金融库里跑一次研判 ⇒ 四条规则**正样本全中、反样本 0**（真值文件里写明正/反两组）；
  图例四颗计数与真值一致；未判档**不出现**（若出现说明规则没挂上 —— 那是 E5 同一个静默形态）。
- **估**：0.5~1 人日；若顺带让真模型在金融包下复跑出图（#488），再加 0.5。
- **落地（2026-11-20）**：
  - 数据：`scripts/seed_demo_finance_rings.py`（幂等标记 `fin_rings_v1`；14 账户 / 77 流水；
    三组结构：18 转入方归集+两笔 60/70 万 → 下游各 30 万；夜间 24 笔；白天 32 笔转出）；
    真值 `scripts/demo_finance_truth.json`（每条规则都有正样本 + 对照组）。
  - 规则：`FINANCE_PACK.label_rules` 四条（`big_transfer` ≥50 万 / `night_heavy` ≥20 笔 /
    `fund_aggregation` ≥16 个 / `high_freq_out` ≥30 笔），版本 1.0.0→**1.1.0**。
  - 🔴 顺带修了一个**跨领域静默缺陷**：`{night}` 原来写死 `HOUR(transfer_time)`，而金融表
    叫 `txn_at` ⇒ 金融规则会被闸门每次拒掉（标签恒不亮且不报错）。现在 `LabelRule.time_col`
    由规则自己声明（公安默认 `transfer_time`，金融 `txn_at`）。
  - 实测（`--verify` 用**包里的同一份 SQL** 跑，⛔ 脚本里不另抄阈值）：四条规则
    **正样本 3/3、1/1、1/1、1/1，对照误中 0，基线命中 0**。
  - 装置：结构断言 170→**171**、变异 M101（阈值抄公安）/ M102（夜间写死公安时间列）2/2 红；
    全量 **2211**。后端用例 56 passed（含新 2 条：金融四条规则 + 按规则时间列渲染）。

### [x] E6 串并案（跨案共享实体分组）—— ✅ 2026-11-20 落地（`f680ed62`；⚠️ 浏览器未验 #496）

- **判据（v1，刻意保守）**：桥 = 身份节点（phone / account / device / card）；
  挂靠成员只走**身份关系**（`holds_phone` / `owns_account` / `binds_phone` / `uses_device` /
  `account_card` / `shares_*`），🔴🔴 **⛔ `transfers` / `calls` / `pays` 进连通性** ——
  行为边一进，资金链很快把全图连成一个巨组（「人人都是同伙」），误报比不做更糟；
  案件集合 = 桥自身 ∪ 成员直连的 case 邻居，**≥2 起**才算（1 起只是同案共享）；
  共享成员的桥按并查集合并（号码 + 账户同时共用 ⇒ 同一个组）；组 id = 成员集合 sha1 前 8 位；
  `MAX_CLUSTERS=20`，超出的组 `truncated` 如实计数。
- **后端**：`entity_graph/cluster.py`；`runner._done` 下发 `done.clusters`
  （🔴 **⛔ 不改节点载荷**：一个实体可同属多组，由前端决定怎么画）。
- **数据真值**：`scripts/seed_demo_case_links.py`（幂等标记 `links_v1`）—— 团伙 0/1 共用号码
  `1709000001`，团伙 0/1/2 共用账户 `6222000000000001`，两桥共享嫌疑人 ⇒ 预期 **1 组 / 3 起案件**；
  `--verify` 按真值重建迷你图跑 `cluster.find`，实测 1 组 / 3 起 / 8 节点；真值
  `scripts/demo_case_link_truth.json`。
- **前端**：`entity-graph-option.js` —— 组内节点描边取组色（填充仍按实体类型），
  悬浮显示所属组（可多组）；勾了组 ⇒ 非成员**变暗、⛔ 不从图上删**。`GraphView` 图例
  「串并案」胶囊（点一下聚焦、再点取消），截断写「另有 N 组未显示」，文案写明**候选、需人工核实**。
- **装置**：后端用例 7 条；结构断言 171→**173**；变异 M103（转账边算进身份关系）/
  M104（同案共享也算）/ M105（勾了组不聚焦）/ M106（组色被丢掉）/ M107（截断被吞）5/5 逐条
  `--only` 实测如期红、逐字节还原、还原后复跑全绿；全量 **2213**（29 份）。
- ⚠️ 未做：模型侧召回/误报**未度量**（真值验证的是分组算法本身；模型会不会把共用实体查进图里
  属于评测轮次）；组内圈选/批量导出留待后续。

### [x] E7 实体归一（候选 + 人工确认）—— ✅ 2026-11-20 落地（`f680ed62`；⚠️ 浏览器未验 #497）

- **判据（v1，刻意只出候选）**：三条出厂规则 —— ① 证件号相同（归一化后精确相等）；
  ② 号码有交集（逗号/斜杠/顿号分隔，剥 `+86`/`0086`）**且证件号不冲突**；③ 姓名 + 出生日期相同。
  🔴 **一对节点只出一个候选**（按包内规则顺序取第一条命中；配置只能开关规则，⛔ 不能改阈值）；
  🔴 **空值⛔ 算相等**（任一侧缺字段 ⇒ `na`，不适用 ≠ 不相等）；
  🔴 **证件号冲突否决号码/姓名命中** ⇒ 记 `guards`、不出候选（降级为关联）。
- **后端**：`entity_graph/resolve.py`（`evaluate` / `match_rows` / `candidate_id` / `not_evaluated`），
  取数**复用 `gates.run_step`**（只读闸 · ACL 列校验 · 成本闸 · RLS · 审计同一套，⛔ 自己 `execute`），
  按 200 分块、8 块上限、`MAX_CANDIDATES=50` 超出如实 `truncated`；三态
  `evaluated=false`（开关关 / 无规则 / 无数据源）≠ 0 个候选；`session.py` 按本次生效的领域包
  填 `merge_rules` / `merge_sources`；配置键 `entity_graph_merge_rules`（逗号分隔，空串=关，缺键=开）。
- **留痕**：新表 `entity_graph_merges`（模型 `EntityGraphMerge` + 迁移 `c3e5a7b9d1f2` +
  `ensure_entity_graph_merges_table` 三腿；唯一键 `(tenant_id, candidate_id)`）；
  `utils/entity_graph_merge_store.py` —— 再判=覆盖（⛔ 不追加历史），撤消=删行（⛔ 不写 `undone`），
  写路径**不 fail-soft**。端点 `POST /merges`（🔴 `candidate_id` 服务端重算，伪造⇒400）·
  `GET /merges?candidate_ids=` · `DELETE /merges/{id}`（无行⇒404）。
- **数据真值**：`scripts/seed_demo_case_merges.py`（幂等标记 `merges_v1`）补 4 组：
  同证件号（940001/940002）⇒ 候选；号码同但证件号冲突（940003/940004）⇒ guard；
  证件号都空、姓名生日同（940005/940006）⇒ 候选；姓名同生日不同（940009/940010）⇒ 无候选。
  `--verify` 用与生产**同一份** `match_rows` 核对（2 候选 / 1 guard）；真值
  `scripts/demo_case_merge_truth.json`。
- **前端**：`GraphView` 左栏「实体归一」卡片 —— 行 = 候选对 + 理由；确认 / 驳回 / 撤消三档
  （按钮区 `@click.stop`），已处理态就地显示，guards / skipped / 未判 / 写失败原因都留在原地；
  图上**只把这两个点描紫色虚线并高亮、其余变暗**（🔴 **⛔ 不改图**：不合并节点、不改节点 id / 边 / 计数）；
  截断「另有 N 对未显示」与「本次未判实体归一」如实写。
- **装置**：后端用例 21（resolve，含 `--verify` 真值可复现、闸门拒绝、输出不含敏感值）+ 9
  （store/API，含伪造 id 400 / 跨租户隔离 / 覆盖成一行 / 撤消删行）+ 5（迁移三腿同构）；
  结构断言 173→**175**；变异 M108（空值也算相等）/ M109（证件号冲突不否决）/
  M110（未判被当成 0 个候选）3/3 逐条 `--only` 实测如期红、逐字节还原、还原后复跑全绿；
  全量 **2215**（29 份；变异 110）。
- ⚠️ 生效需重启 :8000（`.py` 改动）；⚠️ 用户服务器的元库新表靠启动时的 `ensure_*` 腿建，
  ⛔ 别去跑 `alembic upgrade head`；⚠️ 模型侧召回未度量（真值验证的是判等算法）。

### [x] E8 运行台账（统计 + 步骤摘要）—— ✅ 2026-11-20 落地（`f680ed62`；⚠️ 浏览器未验 #498）

- **存什么（拍板：统计 + 步骤摘要，默认不存行样本）**：终止原因 / E4 单主因与分布 /
  步数（用/总/丢弃）/ 拦截·失败·空结果计数 / 节点·边 / 总耗时·模型耗时 / 提示词版本 /
  逐步骤摘要（step_id、purpose、state、row_count、elapsed_ms、llm_ms、truncated）。
  🔴 **⛔ 不存**节点/边载荷、行样本、列名、`brief` 全文、模型原文；SQL 原文默认不落
  （`entity_graph_run_keep_sql`，台账受众比请求方广）。
- **三腿**：模型 `EntityGraphRun`（`models/utilities.py`）+ 迁移 `d4f6a8b0c2e3`
  （`down_revision = c3e5a7b9d1f2`，幂等守卫 + 两索引）+ `ensure_entity_graph_runs_table`
  （已在 `init_meta_db` 接线）。⚠️ 用户服务器元库由 Alembic 托管 ⇒ **⛔ 跑 `alembic upgrade head`**，
  靠 `ensure_*` 腿；缺表时写台账 fail-soft ⇒ 台账**静默为空**（只有日志 1146）。
- **写入点**：🔴 `entity_graph/session.py::iter_events` 的 `done` 帧 —— HTTP 路由与 agent 工具
  共用的唯一漏斗；⛔ 不从 `runner._done` 写（纯构造函数，单测直接调）。写库 `asyncio.to_thread`，
  **fail-soft**（记 warning 后继续，⛔ 不许打断 SSE）。替身 ctx（缺 `tenant_id`）自然跳过。
- **端点**：`GET /api/v1/entity-graph/runs?limit=&offset=`（`require_module("agent")`，
  按租户过滤；`total` = 本空间总数，不是本页条数）。返回 `enabled` / `retention_days` / `keep_sql`。
- **保留**：`entity_graph_run_retention_days`（默认 30；0=不清理），写入时顺手清**本租户**过期行。
- **配置键**：`entity_graph_runs_enabled`（缺键=开）· `entity_graph_run_keep_sql`（默认关）·
  `entity_graph_run_retention_days`（默认 30）；三个都进 `settings_registry` 的 hot / writable / desc。
- **前端**：`GraphView` 顶栏「运行记录」按钮 → 展开面板（时间 / 问题 / 状态 / 步数 / 耗时），
  点行展开逐步骤摘要；三态「运行台账已关闭 ≠ 还没有运行记录」；`@click.stop` 保护详情区；
  跑完（`done`）时若面板开着顺手刷新。
- **装置**：后端 18 条用例（纯函数摘要口径 / 行样本不泄 / SQL 开关 / 三档计数 / 步骤超限 +
  落库读回 / 跨租户隔离 / 开关与无租户 / 保留期只清本租户 / 接缝 fail-soft / 端点）+
  6 条迁移用例（模型列同构 / 索引 / ensure 幂等 / **ensure 已接 `init_meta_db`** / 降级 / 单 head）；
  结构断言 175→**177**；变异 M111 / M112 / M113 3/3 逐条 `--only` 实测如期红、逐字节还原、
  还原后复跑全绿；全量 **2217**（29 份；变异 113）。
- ⚠️ 生效需重启 :8000（`.py` 改动）；⚠️ 线上观察口径：按租户/时间看失败率（`primary_cause` 分布）
  与成本（`llm_ms` / `elapsed_ms`），而不是看抓图。

### [x] 研判产品壳 · 「研判总览」+ 三条可拆缝（2026-11-22 落地，未提交）

- **判定**：产品壳与调度**平级**（自己的屏 + 用户动作）；但**⛔ 不拆成第五个 `MODULE_TYPES` 键** ——
  研判仍挂在 `agent` 门下。真要单独售卖时只有三步：`MODULE_TYPES` 加键 / `_GATE` + `MODULE_ROUTES`
  挪一个前缀 / 前端 `moduleOn` 与分组。设计见 `docs/entity-graph-roadmap.md` §11。
- **① 后端缝**：新文件 `api/routes_investigation.py`，前缀 `/api/v1/investigation`，
  `_GATE = require_module("agent")`；`GET /overview` = 生效领域包 + 台账总数 + 聚合
  （失败 / 空结果 / 拦截 / 平均耗时，无样本 ⇒ `None`）+ 最近 10 行。
- **② 前端缝**：`views/investigation/OverviewView.vue`（三态 + 领域包卡 + 四块砖 + 列表），
  import 白名单**逐行判**（`vue` / `stores/app.js` / `components/icons.js`）；判据 =
  **「删掉对话屏，这一屏还能 build」**（M114）。
- **③ 成本缝**：`MODULE_ROUTES["agent"]` 收了这个前缀（覆盖率用例钉住）；路由模块头写明
  这里若加直连模型调用**必须** `cost_label="investigation"` —— 空串会静默记成 `nl2sql`。
- **同批真缺陷**：`session._record_run` 写 `getattr(pack, "id", "")`，而字段是 `pack_id`
  ⇒ 台账列**恒空串、零报错**。已修；回归用例走真实接缝（`test_record_run_落真实领域包id`），
  变异 M115 改回 `id` 即红。⚠️ 存量行不回填，总览屏对空值显示「—」。
- **装置**：`tests/test_investigation_overview.py` 6 条（含模块关闭 403 / 未登录 401 /
  失败只认 `primary_cause` / 无耗时样本不给假平均 / `pack_id` 走真实接缝）；
  结构断言 177→**179**、变异 113→**115**、全量 2217→**2219**；`npm run build` 已跑。
- ⚠️ 浏览器未验 ⇒ `docs/pending-browser-verification.md` **#499**；⚠️ `.py` 改动 ⇒ 需重启 :8000。

## 3.8 2026-11-28 研判壳配色：多套可选（A 已落）+ 空间默认配色（B 待做）

用户 2026-11-28 拍板：「色彩至少多种可选，一个是为了平台主题，一种是用户侧主题」，
并确认**三套都要**（档案台 / 指挥中心 / 政务蓝白）。

- [x] **A · 多套配色 + 顶栏切换器** —— ✅ 已落（2026-11-28，见 `pending-browser-verification.md` #521；零 `.py`）。
  `<html data-palette>` 与 `data-theme` 正交；每套 × 明暗各写完整一份 49 个 token；
  三处 id 名单（引导脚本白名单 / `FW.palettes` / CSS 选择器）逐字比对；URL `?palette=` 最高优先且**不落盘**。
- [x] **B · 空间默认配色（平台层）+ 用户可覆盖** —— ✅ 已落（2026-11-28，见 `pending-browser-verification.md` #523）。
  实现：`Tenant.config["investigation"]["palette"]` + `GET/PUT /api/v1/investigation/ui`（管理员写）+ 壳开屏异步套用；
  ⚠️ 写面**没有**走全局 `platform-settings` 注册表（那是 `.env` 字段、进程级），改为本壳端点族的空间写面 —— 见 #523 的偏离记录。
  - [x] **B-2 · 门户空间配置面** —— ✅ 已落（#524）：`PUT /admin/tenants/{id}` 收 `investigation`，
    `user.html` 空间列表加「默认配色」列（跨空间可设；壳内菜单仍可设自己空间）。
  - 落点：`Tenant.config["investigation"]["palette"]`（缺键 = `archive`，⛔ 别让"没配"变成"没有配色"）。
  - 端点：读面与 `GET /api/v1/entity-graph/pack` 同一类（轻、只读配置）；写面走现有空间配置注册表（`platform-config-registry`），⛔ 不新开一套。
  - 前端：壳开屏取值顺序改为 **URL > 用户 localStorage > 空间默认 > archive**，
    并在切换器里**显示来源**（「空间默认：指挥中心」），否则用户看不出"我换的是不是只对我生效"。
  - ⚠️ 与产品现有的用户主题（`nl2sql-theme` 明/暗）是**两个键、两个维度**，⛔ 别合并成一个。
  - ⚠️ 判据要覆盖"空间默认改了、已开着的页要不要跟着变"（建议不跟，写明；跟随会让所有人的屏在管理员保存时集体重画）。
  - 🔴 加端点必须同批答「用户从哪点进去」：本项是**空间配置面**（管理员），不是研判壳内部。

---

## 3.9 2026-11-28 研判迁移收尾 —— **删 Vue 六页签，等用户核实**

用户 2026-11-28 拍板：「先放入待办，等我核实迁移没问题之后再删」。⇒ **⛔ 现在别动 Vue 端一行**。

### 迁移侧（已完成，只欠浏览器核实）

- [x] **批 1 · 研判驾驶舱** —— 壳第 1 页（`framework/inv-ops.js::renderCockpit`）；判据 10 条 + C1~C5。验证债 **#533**。
- [x] **批 2 · 自动研判计划** —— 壳第 2 页（同文件 `renderPlans`，`syncForm` 防"报错清空用户输入"）；判据 11 条 + P1~P8。验证债 **#534**。
- [x] **批 3 · 研判图谱** —— 壳第 3 页（`packs/police/live.js::loadGraphPage`）；判据 18 条 + G1~G12。验证债 **#535**。
- [x] **批 4 · 串并候选 + 资金链 = 图谱页两张卡**（**不另开屏**：簇与资金边都挂某次运行的 `done`，脱离图谱只剩没有出处的表）。
  - 串并候选：确认并案 / 排除 / 转待核（=删行）+ 成员明细（实体 + 所属案件，⛔ 时间/地点）；处置读失败 ⛔ 画成「待确认」。
  - 资金链：只认 `transfers/pays/refund`；金额只认 `strength.unit==="元"`；**缺金额单列计数⛔补 0**；总额是同一对来源→去向的**累计**。
  - ⚠️ 已知重复：簇处置与工作台 `wb*` 那份同语义两份实现（`#wbClusterActs` / `#gpClusters`）；要抽公共函数就动已验过的工作台路径，未做。
- [x] **批 4b · 研判总览整页重写（2026-11-29，当日二版）** —— 壳首页不再是大屏缩水版，也不再只是清单：一屏 = 四个同窗口 KPI + 跨两列的**研判趋势折线**（14 天运行/失败）+ 右侧**失败主因分布** + 下排三块（处理队列 / 最近运行 / 自动研判 + 报告），根 `height:100%` 三行 grid + 卡体内部滚 ⇒ **页面不滚**。趋势/KPI 取 `GET /api/v1/investigation/cockpit?days=14`（⛔ 不与 `overview` 的 50 行混算）；案件数/警情趋势/类型/辖区/总览数据源卡仍不上这一屏（回 `/bigscreen`），`data.js` 六个演示键与 `views.js` 演示骨架/趋势图同步删除；导航改名「研判总览」。顺手修 `window.FW` 恒 undefined 造成的死按钮。判据 12 条 + OV1~OV11。验证债 **#537**。
- **迁 3 个屏而不是 6 个**：Vue 的旧「研判总览」不搬 —— 壳里已按「研判工作台首页」重写（批 4b），旧页签删除时**只删**，⛔ 别把案件大屏那套搬回壳；串并案 / 资金链做成图谱页的面板。

### 待做 · 批 5（⛔ 有前置门）

**前置（「核实通过」= 下面全做到）**
1. #533 / #534 / #535 的未验项逐条在浏览器里走：尤其图谱 —— 真跑一次出图、**拖拽时边文字跟线**、两张卡的三态、簇处置确认→转待核→再确认；
2. 壳的三页在「有运行记录的空间」与「空数据空间」各开一次；明/暗 × 三套配色各看一眼；
3. 确认壳的工作台不再靠「智能调度 → 研判图谱」指路（#532 那三句文案届时改回指向壳内）。

**删除清单（届时逐项核对，别凭记忆）**
- `frontend-agent/src/App.vue`：六个 tab 项（`investigation` / `cockpit` / `graph` / `clusters` / `finance` / `plans`）+ 五个 `defineAsyncComponent` + 模板里六处 `v-if`
- `frontend-agent/src/views/investigation/` **5 个文件**（Overview / Cockpit / Clusters / Finance / Plans）+ `frontend-agent/src/views/GraphView.vue`（不在此目录）
- `frontend-agent/checks/entitygraph_struct_check.js`：`key:'graph'`、单一 `<GraphView>` 渲染点、M114「删掉对话屏还能 build」
- 计数四处同步：`ci.yml:97` / `README.md:8` / `run_all.js` 的 `EXPECTED` / `checks/README.md:8`
- **保留**：对话内嵌 `entity_graph` 卡、`frontend-agent/src/lib/entity-graph-option.js`（壳与 Vue 共用同一份画图规格）
- `npm run build` + 产物入库（`ci.yml` 硬闸）

### 待做 · 批 6（文档/记忆，另起批）

- 剩余：核对 MEMORY.md 里研判相关的旧 topic（驾驶舱阶段 1/2、`police-investigation-static-shell`、`investigation-*`）与本轮 4 批的实际落点是否一致，补「迁移已完成 / 债在 #533~#535」一行；⛔ 不重写 topic。


## 3.10 2026-11-30 研判产品壳完整脱离 `agent` 模块 —— **代码已落；闸门矩阵已自动化，HTTP 待实测**

> 🆕 **2026-11-30 已改代码（测试待跑）**：模块注册表加 `investigation`；
> `/api/v1/investigation` 归新模块；`/api/v1/entity-graph` / `/reports` / `/maps`
> 用 `require_any_module("agent","investigation")`；成本 `record_type=investigation`
> 已接；门户入口 / 用户中心开关已改。三租户矩阵仍待实测。
> 当前现状与证据见 [`docs/case-linking-business-logic.md`](case-linking-business-logic.md) §1。
>
> ✅ **2026-12-02 逐条核对代码**：下面「今天卡在哪」8 条与批 1~3 的代码项**均已落地**
> （`MODULE_TYPES`/`MODULE_LABELS` 含 `investigation`、`SHARED_MODULE_ROUTES`、
> `require_any_module`、三处路由闸门、成本 `record_type` 接线、门户/用户中心入口）。
> 原先的 `[ ]` 是 11-30 开工快照，已改为 `[x]`；**剩下的只有批 4 的实测与回写**。
> ⛔ 别再把这一节读成「还没开工」。

### 目标

租户可以只开 `investigation`、关 `agent`，仍然完整使用：

- `/investigation` 产品壳；
- `/api/v1/investigation/*`（总览 / 驾驶舱 / 计划 / 串并 / 预警 / UI）；
- `/api/v1/entity-graph/*`（研判图谱 / 串并挖掘）；
- `/api/v1/reports/*`（研判报告库）。

同时 `agent=true` 的空间不能退化：智能调度里的「研判图谱 / 报告」页照常可用。

### 今天卡在哪（2026-11-30 开工快照 · 2026-12-02 已逐条核对）

> ✅ 下面 8 条**代码均已落地**。保留原文只为对照「当时为什么卡」；⛔ 别当成未做。

- [x] **端点闸门** ✅ `routes_investigation.py` 用 `require_module("investigation")`；
      `routes_entity_graph.py` / `routes_reports.py` 用
      `require_any_module("agent", "investigation")`。
- [x] **模块注册表** ✅ `cost/store.py::MODULE_TYPES` / `RECORD_TYPE_LABELS` 与
      `utils/module_gate.py::MODULE_LABELS` 均已含 `investigation`；
      `/api/v1/investigation` 已从 agent 挪到 investigation。
- [x] **共享端点** ✅ 新增 `SHARED_MODULE_ROUTES`：
      `/api/v1/entity-graph`、`/api/v1/reports`、`/api/v1/maps` → `("agent","investigation")`。
- [x] **前端导航** ✅ `static/js/app.js` 已改 `featureOn('investigation')`（含空态入口）。
- [x] **用户中心开关** ✅ `static/user.html::spModules` 已加第 5 项「智能研判」。
- [x] **成本口径** ✅ `_build_llm(record_type=...)` 已通；研判侧
      `routes_investigation.py` / `action_features.py` / `implicit_features.py` /
      `combined_features.py` / `similarity_llm.py` 均显式传
      `RECORD_TYPE_INVESTIGATION`；`RECORD_TYPES` 已含 investigation。
- [x] **测试棘轮** ✅ `tests/test_module_routes_coverage.py` 已加共享前缀识别与
      四档租户矩阵（`test_four_tenant_module_matrix`）。
- [x] **API Key 作用域** ✅ 无需改：API Key 的 `scopes` 是**路由能力**
      （`utils/api_scopes.py` 的 `metrics:read / assets:read / query`），不按模块键收窄。

### 方案（按依赖顺序）

#### 批 1 · 后端模块注册表 + 复合闸门（0.5~1 人日）—— ✅ 已落

- [x] `cost/store.py`：`MODULE_TYPES` 含 `investigation`；`MODULE_LABELS` 在
  `utils/module_gate.py`；`/api/v1/investigation` 已从 agent 挪出；
  `SHARED_MODULE_ROUTES` 已建（entity-graph / reports / maps）。
- [x] `utils/module_gate.py`：`require_any_module` 已落；`__module_gate__` 统一存
  tuple（单模块 `("agent",)`、共享 `("agent","investigation")`）；`MODULE_LABELS` 同步。
- [x] `routes_investigation.py`：`_GATE = require_module("investigation")`。
- [x] `routes_entity_graph.py` / `routes_reports.py`：
  `_GATE = require_any_module("agent", "investigation")`；`_KGATE` 仍叠加案例知识闸门。
- [x] `tests/test_module_routes_coverage.py`：共享前缀识别、`investigation` 下限、
  声明==实际按集合校验、四档租户矩阵均已加。

#### 批 2 · 成本口径（0.5 人日）—— ✅ 代码已落

- [x] `RECORD_TYPES` / `RECORD_TYPE_LABELS` 已含 `investigation`（「智能研判」）。
- [x] `_build_llm` 已收 `record_type` 并传给 `wrap_llm`。
- [x] 研判调用点已显式传 `RECORD_TYPE_INVESTIGATION`：`routes_investigation.py`、
  `action_features.py`、`implicit_features.py`、`combined_features.py`、
  `similarity_llm.py`。
- [x] 成本页 /「我的消耗」的模块名由后端 `record_type_labels` 下发，第五张卡随
  `RECORD_TYPES` 自动出现；历史记录不重写。
- [ ] **仍缺**：一条「真实研判调用落 `record_type=investigation` 而非 `nl2sql`」的用例
  （现有测试只断言注册表含该值，⛔ 不等价）。

#### 批 3 · 前端入口与开关（0.5 人日）—— ✅ 已落

- [x] `static/js/app.js`：`/investigation` 导航已改 `featureOn('investigation')`；
  空态「其他可用模块」同步加研判。
- [x] `static/user.html::spModules` 已加第 5 项 `{key:'investigation', label:'智能研判'}`。
- [x] 智能调度 SPA 的「研判图谱 / 报告」页仍显示：它们靠 agent 模块，与研判壳是两个入口。
- [ ] 门户/成本页模板编译与结构检查同步 —— **未单独核对**（成本页模块名已动态，
  但结构检查套件这轮没跑）。

#### 批 4 · 验收矩阵 + 文档（0.5 人日）

- [~] 三租户矩阵：
  - [x] 闸门语义四档（investigation only / agent only / 全关 / 全开）已进
        `tests/test_module_routes_coverage.py::test_four_tenant_module_matrix`；
  - [ ] HTTP 端到端仍待真实租户实测（端点内部还叠加 ACL/RLS/模块资源）。
- [x] 成本：研判费用出现在「智能研判」卡，不再混进「数据问答」（口径已接线；
      待真实调用目验）。
- [ ] 模块路由覆盖测试全绿；`MODULE_GATE_FLOOR` 与 `MODULE_ROUTES` 同步
      （用例已写；⛔ 这轮没跑全量 `test_module_routes_coverage.py`）。
- [ ] 更新本清单、`docs/case-linking-business-logic.md`；API Key 无作用域变化，
      无需改文档。

### 风险 / 必须先确认

1. **报告是否依赖 `nl2sql`**：`routes_reports.py::_require_modules` 会按报告 spec 检查
   所需模块；如果研判报告需要 SQL 取数，则 `investigation-only` 空间仍要开 `nl2sql`。
   验收矩阵要把这条如实写出来，⛔ 不能假装“只开研判就能出所有报告”。
2. **共享端点的归属表达**：`MODULE_ROUTES` 当前是 `str -> tuple[str]`；加共享表会动
   `test_module_routes_coverage` 的判据。不要用裸 `startswith`，仍按段边界匹配。
3. **缺键 = 开**：`features` 里没有 `investigation` 的存量租户会**默认开通**。
   如果产品要求“新模块默认关”，必须同批做迁移，否则等于悄悄给所有空间开了。
   建议**默认开**（保持现状：现在这些空间本来就能用研判）。
4. **API Key 作用域**：如果 API Key 的 `scope` 用模块键，新增 `investigation` 会影响
   已有 key 的默认范围；先查 `api_key_routes` / 中间件再动。
5. **成本历史**：`cost_label="investigation"` 的旧记录已落 `nl2sql` 口径；⛔ 不回头改，
   只在新批之后按新 `record_type` 记账。

### 明确不做（本项内）

- ⛔ 不把 `entity_graph/` 拆成独立服务；
- ⛔ 不为研判复制一套报告/图谱端点；
- ⛔ 不改相似度权重、eps、动作抽取；
- ⛔ 不动 `agent` 的工具集与运行时。

---

## 3.11 2026-11-30 串并硬门可配置化（时间窗 / 空间 / 类型组 / 逃生通道）+ 研判并发 —— **部分已落，其余待办**

> ✅ **2026-11-30 已改代码（待测试）**：并发默认值
> `entity_graph_max_parallel_steps` 0→5、硬上限 3→20；
> `entity_graph_similarity_action_concurrency` 6→5、上限 16→20。
> ✅ **B0-1 后端代码已写（测试待跑）**：`case_type_governance` 表 + 启动兜底 + 迁移 `c7d9e1f3a5b7`；
> `scan / propose / approve / list / coverage / governance_version` 六件事；
> 端点 `/api/v1/investigation/type-governance`（GET/scan/propose/approve/coverage）。
> ✅ **B0-2 最小界面 + B1-1 类型组 + 批 A（时间窗/空间）已落（专项测试绿）**：
> 账号弹窗「案件类型治理」（扫描/提议/审批/覆盖率/重建类型组）+「串并硬门」
> （时间窗 0=不限 / radius·district·off / 半径）；
> `type_groups` 快照存 Tenant.config，hint 主路 + 无 hint embedding 完全连接，
> `type_key` 同时接 `eligible()` 与预分组；快照治理版本不一致 ⇒ 自动退回精确匹配；
> **覆盖率 <80% 时 `runtime_map()` 直接返回 None**（半套治理不启用语义组），
> 类型治理界面同步显示门槛。
> 批量批准 / CSV 导入导出、灰区模型仲裁、审批后自动重建已落；
> **逃生通道（批 C）机制已落**（见 3.13 批 C：`escape_enabled` + 标识哈希 + 只豁免
> 时间/空间 + 边载荷只回类型）；**仍缺**演示库共享标识测量与默认开灰度（平台开关默认关）。
> 来源：用户 2026-11-30 对硬门设计的确认。
> 当前实现见 [`docs/case-linking-business-logic.md`](case-linking-business-logic.md) §3.4。
> 🆕 **B0/B1 细化设计**：[`docs/case-type-governance-design.md`](case-type-governance-design.md)
> （类型治理表 + 自动提议 + 人工批准 + 覆盖率门槛 + 语义类型组 + 灰区治理模型仲裁）。

### 目标

- **时间窗**：空间级可配，默认 180 天，`0 = 不限`；
- **空间**：三模式 `radius / district / off`；
- **类型**：必须相等 / **语义类型组（先治理）** / 有向转换映射 / 不约束；
- **逃生通道**：共享强标识豁免时间/空间（保留类型组），先进打分再按 eps 判簇；
- **并发**：✅ 默认 5 / 上限 20（两个键，已改代码，待测试）。

### 现状与差异

| 设计 | 当前 | 差距 |
|---|---|---|
| 时间窗可无限 | ✅ `max_days=0` 表示不限（UI 可配） | 已落批 A |
| 空间 radius/district/off | ✅ 三模式 + 半径可配 | 已落批 A |
| 类型组 / 转换 / 不约束 | ✅ B0 治理 + B1 hint/无 hint 兜底；`transition`/`any` 已落（3.15 P2） | 跨子类可进同组；仅剩按场景包参数化 |
| 逃生通道 | ✅ 机制已落（3.13 批 C）；默认关 | 共享标识测量 + 默认开灰度未做 |
| 门按场景配置 | v6 场景包只覆盖 action 权重 | 门仍是全局 |
| 研判并发 | ✅ 已改默认 5 / 上限 20（`max_parallel_steps`）；动作抽取也 5/20 | 已落代码，待测试 |

### GateSpec（建议形状）

```yaml
time:   { days: 180 | null }        # null = 不限
space:  { mode: radius | district | off, km: 3.0 }
type:   { mode: semantic | same | transition | any,
          similarity_min: 0.90,
          transitions: { from: [to] } }
escape: { enabled: true,
          ids: [phone, card, account, device],
          effect: partial | full,   # 默认 partial：只豁免时间/空间
          keep_type: true }
```

### 类型门怎么落（先治理，再语义分组）

> **B0-V0 实测（2026-11-30，15 码 fixture）**：
> `group_hint` 正样本 **13/13**、硬负例 **0/7**；
> 纯 embedding .90/.75 正样本 **4/13**、硬负例 0/7、灰区 **0**；
> 治理模型按 label 分组 v1 正样本 **13/13**、硬负例 **2/7（冒充客服+公检法、投资+贷款）**；
> 提示词加入易混对规则后 v2 **13/13 正样本、0/7 硬负例**。
> ⇒ **B0 group_hint 是主路径；治理模型只能做提议、必须人工审；B1 embedding 只兜底无 hint 的码。**

> 用户补充（2026-11-30）：生产上的类型名**不一定**是 `case_type_dict.type_name`，
> 很多客户码表只有码、名字缺失或口径混乱，**需要人为指定/治理**。
> ⇒ **类型治理是前置且工作量大**；embedding / 治理模型只能降低人工量，不能替代命名。

0. **前置：类型治理表（独立工作量，别混进语义分组）** —— ✅ B0-1 后端已落（专项测试绿）
   - 表：`raw_code / raw_name / canonical_label / group_hint / status / source / updated_by`；
   - 流程：自动提议（治理模型读 `raw_name` + 2~3 条案件摘要）→ **人工批准/改** → 生效；
   - 范围：只治理**实际出现的 distinct code**，不按案件、不按对子；
   - 未治理 code ⇒ 精确匹配，**不参与语义合并**；
   - 覆盖率低于门槛（建议 ≥80%）⇒ 类型门不开启，避免半套口径；
   - 这是一块真正的数据治理产品，不是一个下拉框。
   - 🔴 **B0-1 实测口径**：`scan` 幂等且**绝不覆盖 approved**；模型提议只落
     `pending/unknown`；覆盖率按**案件数加权**；版本含 `(raw_code, canonical_label,
     group_hint)` 三项；样例只存案件 id，提议时现取现掩码。
   - ⏳ **B0-2**：治理清单页入口、批量批准、CSV 导入导出 —— 没有界面之前，这批
     只能靠 API 调用，⛔ 不要说「管理员可用」。

1. **从治理后的 canonical_label 派生**
   - **不假设** `case_type_dict.type_name` 可信；治理表优先，码表名只作自动提议的输入；
   - 对本批出现的**不同 canonical_label** 做一次 embedding；
   - 两两余弦 ≥ `type_similarity_min`（默认 **0.90**）⇒ 视为同一语义类型组；
   - 例：`冒充电商物流客服` / `冒充抖音客服` / `冒充平台客服` ⇒ 同一组；
   - 空间仍然只选领域包，⛔ 不做逐码映射编辑器。

2. **分组算法**
   - 用**完全连接**（组内任意两两 ≥ 阈值）而不是简单连通分量，避免 A~B、B~C 把 A/C 链进来；
   - 类型数通常几十个，O(T³) 可忽略；
   - 分组结果**只用于预分组 key**，门仍是「同一类型组」；
   - 未治理 / 没 canonical_label / 名字是「其他/未分类/未知」⇒ **不参与语义合并**，按精确码。

3. **预分组必须同 key**
   - `similarity_candidates` 现在按 `case_type` 预分组；语义模式必须改用
     `type_key(case)=type_group_id`，否则跨子类对子在 `eligible()` 之前就被丢掉；
   - `eligible()` 与预分组共用同一个 `type_key` 映射；映射由 `similarity_run`
     一次算好传给 `build_candidates`。

4. **治理模型：治理提议 + 灰区仲裁，不做主路**
   - 治理阶段：读 `raw_name` + 2~3 条案件摘要 ⇒ 提议 `canonical_label / group_hint`，
     **人工批准**后入库；
   - 语义阶段：embedding 灰区（例如余弦 0.75~0.90）⇒ 治理模型判 `same / different / uncertain`；
   - 按类型对/类型码缓存；失败/超时 ⇒ `uncertain` ⇒ 精确匹配，⛔ 阻断研判；
   - 不建议每个 case 都调治理模型：成本高、口径漂移。

5. **阈值与标定**
   - 默认 0.90；上线前用真实码表名做一次分布检查：
     客服子类应 ≥ 阈值，客服 vs 投资应明显低于；
   - 阈值是**平台/包口径**，空间可覆盖但有上下限；改阈值 ⇒ 升版本；
   - 结果载荷带 `type_mode=semantic`、`type_similarity_min`、派生出的
     `type_groups`（只读审计），历史簇能说清当时怎么分的。

6. **簇载荷与界面**
   - 簇增加 `case_type_group` 与 `case_types[]`；
   - UI 写「客服类（电商物流 / 抖音 / 平台）」；混合类型写「混合类型」，
     ⛔ 不把多数码冒充整簇类型。

7. **测试**
   - 构造客服两个子类 ⇒ 同组可过门；客服 vs 投资 ⇒ 不过；
   - 码表缺名/「其他」⇒ 精确匹配，不误合并；
   - embedding 不可用 ⇒ 精确匹配 + 明确降级；
   - 完全连接不产生 A~C 链式合并；
   - 预分组不丢跨子类对子。

### 逃生通道（与 E6 分清）

- **现状**：E6 已能识别共享号码/账户/设备/卡，但它是身份簇输出线；
  `eligible()` 不读这些标识，S 线不会因此放行。**识别有了一半，门控豁免是 0。**
- **建议**：
  - 建强标识反查索引（phone/card/account/device），只生成共享对子；
  - 命中 ⇒ 豁免时间/空间（`partial`，保留类型组），标记 `escaped`，进入正常打分；
  - 不自动并簇；E6 身份簇与 S 线特征簇可同时存在，UI 标清来源；
  - 当前无身份/资金维，逃命中没有对应维可归零；以后加资金维再映射；
  - 隐私：租户内哈希比对，⛔ 不回传原号码/卡号，只回“共享了哪类标识 + 次数”；
  - 演示库 670 起只有 2 对共享标识（1 对被 3km 挡）⇒ **先测量、后默认开**。

### 研判并发：现状 + 用户口径

**现状**

- `entity_graph/runner.py::RunnerContext.max_parallel_steps` 默认 **5**；
- 平台配置 `entity_graph_max_parallel_steps` 默认 5，代码硬上限 **20**；
- `0` ⇒ 模型一次只输出一个 step，SQL 串行；
- 开启后：模型可输出**一批互不依赖**的 step，批内 SQL 用 `asyncio.gather` 并发，
  但**模型调用仍是一批一次**；图合并按声明顺序，保证可复现；
- 动作指纹抽取是另一处并发（当前默认 5，上限 20），属于 sidecar，不是研判主循环。

**用户口径（2026-11-30）**

- [x] `entity_graph_max_parallel_steps` 默认 **5**，平台可配，硬上限 **20**
      （✅ 2026-11-30 代码已改，待测试）；
- [ ] 仍需明确：**这不是 5 路模型调用**，是「一次模型输出最多 5 个独立 step，
      批内 SQL 并发」；如果要 5 路模型并行，是另一个多智能体设计，⛔ 不在本项。
- [x] 动作抽取的 `entity_graph_similarity_action_concurrency` **也改成默认 5 / 上限 20**
      （✅ 2026-11-30 代码已改，待测试）；
      ⚠️ 它是每案一次模型调用（不是 SQL），20 路并发直接打模型，限流/成本/超时要单独压测；
      ⛔ 与 `max_parallel_steps` 仍是两个键，不混成一个。
- [ ] 保护：批内 SQL 并发必须受连接池/查询超时/成本防护约束；合并与事件按声明顺序；
- [ ] 默认 5 会改变提示词形状 ⇒ 需要回归 + 灰度，⛔ 直接全量。

**可优化点**

- [x] `max_parallel_steps` 默认 0 → 5、硬上限 3 → 20（✅ 代码已改，待测试）；
- [x] 动作抽取并发默认 6 → 5、上限 16 → 20（✅ 已改）；是否再跟随研判预算动态调；
- [ ] 相似度 embedding 是否批量并行（当前 provider 内部批量，不确定）；
- [ ] 不为并发牺牲可复现：合并/事件必须按声明顺序。

**风险**

- 20 路 SQL 并发对 2C4G 单机/MySQL 连接池是压力测试；必须有 per-batch 超时与上限；
- 20 路**动作抽取模型调用**会直接撞供应商限流；需退避/重试/超时与预算；
- 模型可能输出更多错误批次（形状/依赖/跳数），拒绝路径要可读；
- 默认 5 会让所有研判提示词与历史轨迹变化，需版本/灰度与回归。

### 分批

- **批 A**：GateSpec + 时间窗（空间级 UI，0=不限）+ 空间三模式；默认行为不变；
- **批 B0**：类型治理表 + 自动提议 + 人工批准 + 覆盖率门槛（数据治理工作量，独立）；
- **批 B1**：语义类型组（治理后 canonical_label embedding + 完全连接 + 灰区治理模型）+
  预分组改造 + 簇类型展示；
- **批 C**：逃生通道（partial、保留语义类型组、隐私口径）+ 真实数据测量；
- **批 D**：并发（`max_parallel_steps` 默认 5 / 上限 20；动作抽取并发默认 5 / 上限 20）+
  提示词/回归/灰度。

### 验收

- 时间窗 0=不限、180=默认；空间 off 确实不再按区县收；
- 类型治理覆盖率 ≥80% 才开类型门；未治理 code 精确匹配；
- 客服两个子类（如电商物流 / 抖音）能进同一候选集；客服 vs 投资仍被挡；
- 码表缺名 /「其他」/ embedding 失败 ⇒ 精确匹配，不误合并；
- 同组混合簇 UI 如实写类型，不冒充单一类型；
- 共享银行卡但超 180 天的对子能进打分（partial 豁免），最终是否成簇仍看 eps；
- `mode=same` 且默认 180/3km 时，现有 P/R 与簇数**逐字节不变**（回归门槛）；
- `max_parallel_steps=0` 时行为逐字节不变；默认 5 的灰度对照有数据。

### 风险

1. **类型治理本身是大工程**：真实码表可能只有码、没有名字或名字不可信；
   治理覆盖率上不去，类型门只能保持关闭（退化为精确匹配），⛔ 别假装已自动解决。
2. **语义类型组降低精度**：跨子类召回上来后，误并会上升；`eps`/权重必须重标；
   0.90 是起点，必须用真实码表名看分布。
3. **预分组 key 不一致**：只改 `eligible` 不改预分组 ⇒ 静默漏召回，必须同函数。
4. **完全连接 vs 连通分量**：完全连接避免链式合并，但可能拆散合理的大类；
   需要真实码表验证。
5. **混合类型簇**：摘要/标题/类型列不能只写一个码。
6. **逃生通道隐私**：强标识是 PII；只哈希比对、只回类型与次数。
7. **空间 off / 类型 any**：O(n²) 放大，必须有案件上限与显式开关。
8. **并发**：默认 5 / 上限 20 会改变提示词与事件形状；要灰度 + 回归，
   SQL 并发受连接池/超时/成本防护限制。

---

## 3.12 2026-11-30 用户 × 空间成员关系（按空间角色/部门）—— **后端批 1 已写，UI 待做**

> 用户确认：**实际会一个人同时属于多个空间，并在不同空间担任不同角色**。
> ⇒ 不能在 `User` 上加一个全局部门/角色，必须把 `(role, department)` 下沉到成员关系。

### 数据模型（已落代码）

`user_space_memberships(username, tenant_id, role, department)`，复合主键。
- 权限码仍固定五档；`super_admin` 是平台级，不写成员表（成员表里最多 admin）；
- `users.role / tenant_ids` 仅保留为兼容与回填来源；
- 启动兜底 `ensure_user_space_memberships_table`：建表 + 从旧字段**只插缺行**回填，
  ⛔ 不覆盖上线后改过的空间角色；
- 迁移 `d8e0f2a4b6c9`（down_revision `c7d9e1f3a5b7`）。

### 已接的读写路径

- 登录 / SSO：角色取**主空间**成员关系；
- `switch-tenant`：按**目标空间**成员关系重签 JWT；无成员 ⇒ 403；
- `refresh`：不信旧 token 的 role，重查成员关系；
- `create_task_token`：后台回环令牌按任务空间角色签发；
- API Key：`scope["role"]` 按 key 绑定的空间成员关系；
- `/auth/me` / `/auth/profile`：返回 `role_label`、`department`、`memberships`；
- 管理面旧动作：`set_role_all_spaces` / `sync_spaces`；**空间管理员只能改自己空间**，
  超管才改全部；角色变更 bump `token_version`。

### 待做

- [x] **批 2**：管理员用户接口收 `memberships: [{tenant_id, role, department}]`；
  成员管理 UI 超管按空间逐行编辑角色/部门；创建用户也可逐空间设置；
  旧 `role + tenant_ids` 继续兼容。空间管理员只能改自己空间那一行。
- [x] **批 3**：空间级 `role_labels`、个人资料「部门」、成员列表按
  `空间 / 角色 / 部门` 三列显示（空间名优先于 `tenant_id`）已落；
  `/auth/me`/`/auth/profile` 返回当前空间 `role_label`/`role_labels`/`department`。
  权限码不变。
- [ ] 角色标签/部门变更的审计详情带空间名。
- [ ] 旧 token 兼容：上线前签发的 token 仍带全局 role，24h 内可能显示旧角色；
  可接受则等自然过期，不可接受则一次性 bump `token_version`。

---

## 3.13 2026-12-01 串并相似度 v7 收敛（五槽位）与策略包工程化 —— **进行中（批 A 部分落地）**

> 用户拍板：当前八维是 v6 迭代叠加，不是目标模型。必须收敛为
> **手法 / 时空 / 对象 / 人员 / 财物** 五个槽位 + 子信号；文本只做特征来源。
> 相关代码：`entity_graph/similarity.py` / `similarity_candidates.py` /
> `similarity_run.py` / `domain_pack.py` / `similarity_llm.py`。

### 已定稿口径（⛔ 落地时别重新发明阈值）

- **五槽位**：手法、时空、对象、人员、财物。
  - `text` 是**特征来源**，不是相似度维度；抽完手法/对象/金额/话术要素后，
    比的是特征，不是整段文本。
  - `action` 是**手法维子信号**，不是独立维。
  - `script_fingerprint` 是**手法维的电诈形态**，不是文本维。
  - `time` / `space` 合成一个**时空维**；时间窗/空间窗仍是门控参数。
  - `amount` 归入**财物维**；后续资金链路也挂这里。
- **min_coverage**：激活维 ≥5 ⇒ `0.6`（至少 3 维参与）；<5 ⇒ `0.5`（至少 2 维参与）。
  低于门槛 ⇒ 该对子不可比，⛔ 不生成边，⛔ 不靠重归一硬凑。
- **输出侧簇凝聚校验**：冷启动簇内平均相似度下限 **0.60**、最长链 **3 跳**；
  随真实确认串并案标定回调。
- **逃生通道防双计**：共享强标识命中后，除豁免一级门（时间/空间），还要把
  该标识所属维权重归零、其余维按原比例重分配；否则同一证据算两遍。
- **版本锁定**：改 eps/权重/维度口径 ⇒ 必须升版本；同版本内 eps 不可漂移。
  v7 要把这条做成装置（测试/加载校验），⛔ 只写文档。
- **三层结构**：引擎机制 → 行业包（公安/金融/港口）→ 场景策略包（亚类）。
  行业包放行业级默认参数，场景包只覆盖差异；⛔ 合成两层。
- **三层表述重写**：核心五槽位是**输出轴**；text/action/script 是**特征来源**；
  痕迹/关系/财物/话术是**证据来源**，按数据可得性并入对应槽位，不再另立“文本维/话术维”。

### 当前实现快照（v6）

- 八维：`time / space / method / text / amount / target / actor / action`；
- `text` 独立权重（公安包约 0.2066）；
- `action` 独立维（公安包 0.18）；
- `time+space` 合占约 0.236，但是两个独立维；
- `actor` 是单案角色集合 Jaccard + 人数档（与“角色放输出侧”的原方案冲突）；
- 全局 min_coverage 未实现，只有 `target/actor` 子维内 0.5 覆盖率；
- `cohesion` 只计算、不拒绝；无最长链限制；
- 逃生通道、transition/any、按场景门参数未实现；
- S4 `similarity_llm.py` 已写但**无调用方**；S3 默认关；
- 话术指纹、资金链路、接触渠道、赃物特征未进 S 线；
- 场景只有 `ScenarioSpec`（主要覆盖 action 权重），无完整七域包/继承/生命周期；
- 行业包 `DomainPack` 是代码声明，无行业默认继承层。

### 批 A · v7 维度收敛与安全阀（P0，先做）

- [x] 定义五槽位与子信号聚合规则；默认按可用子信号**等权平均**，缺失子信号 absent、⛔ 补 0；整槽无信号才 absent。
- [x] `method` 槽 = 手法词 + action；`spacetime` = time + space；`property` = amount；
      `target/actor` 复用原画像维。文本/动作⛔ 再独立成 v7 维。
      `_V7_SCORERS` 仅在维度含 `spacetime/property` 时启用 ⇒ v6 包逐字节不变。
- [x] 全局 min_coverage 0.6/0.5；`pair_score` 返回 `coverage/min_coverage/comparable`，
      候选边生成器跳过不可比对子（默认 `enforce_min_coverage=false`，v7 包再打开）。
- [x] `text` 从 v7 口径移除：`SimilaritySpec → v7_spec()` 会折五槽位并丢弃
      `text` 权重；平台配置 `entity_graph_similarity_profile` **2026-12-02
      用户拍板默认切 v7**，转换失败/未知值仍回落 v6。
      ⚠️ 标定仍未完成 ⇒ ⛔ 宣称不掉召回；要复现旧结果把配置显式改回 `v6`。
- [~] 人员维改为单案可算的嫌疑人个体特征；团伙角色构成移出输入侧。
      ✅ 2026-12-02：v7 `actor_slot_score` 已落（年龄/性别/人数/前科/籍贯/职业/
      行业/工作状态/家庭状态，按 `ACTOR_SLOT_WEIGHTS` 聚合，覆盖率 <50% ⇒ absent）；
      v6 `actor_score` 逐字节不变。可选列只在 `case_suspect` 真有该列时才查。
      演示库已补列造数（合成值，⛔ 当标定）。仍待：真实库字段映射 + 人工标注重标定。
- [x] 输出侧簇凝聚校验：簇内平均相似度 <0.60 或最长链 >3 跳 ⇒
      `cohesion_ok=False` + `longest_chain`（先标记；⛔ 未标定前静默拆簇）。
- [x] 版本锁定：`SimilaritySpec.fingerprint()` 覆盖 version/dimensions/weights/
      eps/min_pts/场景包（⛔ 运行时时间窗/类型门）；`params.spec_fingerprint`
      随快照落库；`similarity_mine` 同版本指纹漂移 ⇒ 告警 + `spec_version_conflict`。
- [~] v6 历史快照兼容：旧 `dims`/`evidence` 按原维度渲染，新结果 v7。
      2026-12-02：壳的依据条已按 evidence key 自动选 **v6 四组 / v7 五槽位**，
      v7 的 `spacetime` / `property` 不再被漏画；簇标题兜底表也补了这两个键。
      仍待：报告/台账等其它读面逐项核对。
- [x] 同一批测试案件 v6 vs v7 对比装置：`similarity_compare.compare_v6_v7()`
      （真值对 → P/R / 漏并 / 误并；text 权重丢弃如实报告）。
      ⚠️ 当前只有**合成冷启动夹具**；真实 500+ 复核案对的标定报告仍待做。

### 批 B · 特征抽取管线（v7 的前提）

- [x] 文本 → 结构化抽取的 v7 桥接：`implicit_features` 现保留枚举字段
      （目标偏好 → `target` 槽、金额节奏 → `property` 槽）；
      `target_slot_score` / `property_slot_score` 按可用子信号平均，缺一侧 absent。
      🔴 **2026-12-02 订正**：隐性特征**不再并入 `method_tokens`**，单独挂
      `implicit_features`（手法槽 = 结构化 .3 + 隐性 .7）；且已改为**按 L2 下发 schema**
      （`implicit_schema_store.py`），不再是全局七类。见 3.16。
      ⚠️ 仍⛔ 声称已覆盖全部抽取。
- [~] 抽取提示词版本化：`implicit/action` 已有 `PROMPT_VERSION/SCHEMA_VERSION`
      与缓存键；案件侧新增 `implicit_version`。仍缺：载荷统一带 `extract_version`。
- [x] LLM 超时/失败降级：抽取失败 ⇒ 该子信号 absent（⛔ 0 分）；不上抛、不阻断串并。
- [ ] 抽取质量验收：人工标注小集，逐槽位看 P/R；抽错手法维 = 整个维错。
- [x] 子信号默认权重表：`METHOD / SPACETIME / TARGET / PROPERTY / ACTOR_SLOT`
      五张常量表已在 `similarity.py`；包⛔ 再各写一份。
      ⚠️ 这些是初始值，真实标定未做。

### 批 C · 门控补口

- [~] 逃生通道：**机制已落** —— `SimilaritySpec.escape_enabled` +
      `escape_identifiers`（kind→归零槽位）；`eligible(escaped=True)` 只豁免
      时间/空间、保留类型门/linkable/transition；`pair_score(zero_dimensions)`
      归零后重归一；边载荷回 `escaped/escape_kinds/zeroed_dimensions`（只回类型，
      ⛔ 原号码/卡号）。预分组与时间 break 在逃生开启时不再提前收敛。
      标识取数已接：`case_identifier_sources` 按 `case_id IN (...)` 分批查，
      内存里做**租户内哈希**后才进特征；平台开关 `entity_graph_similarity_escape`
      默认关，载荷只回 kind/attached，⛔ 回原值。
      仍待：演示库共享标识测量 + 默认开灰度。
- [x] 类型门 `transition` 有向转换、`any` 不约束；未映射回退原始类型。
      （与 B1 `type_key` 的共用仍按设计留到后续，分层模式⛔ 回落 type_key。）
- [~] 门按场景包参数化：`ScenarioSpec` 已有 `max_days / max_space_km /
      space_mode / eps_bigram / eps_embedding`；**类型门 / transitions 仍是全局**，
      未进场景包。全局 `investigation_gate` 只做空间默认/覆盖。
- [x] 逃生标识 → 维度映射进包：`SimilaritySpec.escape_identifiers`
      （公安包 phone/account/device → actor，card → property），⛔ 全局硬编码。

### 批 D · 策略包工程化

- [~] 行业包默认参数层（公安/金融/港口）；场景包 `extends` 继承父包已落，
      taxonmy 选择/分档匹配已落。仍缺：独立行业默认层与七域契约。
- [ ] 七域 Schema：标识与选择、门控、打分、聚类、输出置信度、反馈、生命周期。
- [ ] 包选择：规则优先 + LLM 兜底 + 优先级 + default pack。
- [ ] 生命周期 draft/calibrating/active/deprecated；版本不可变快照，历史簇标旧版本。
- [ ] 反馈四通道：eps/权重/特征参数/逃生标识回灌；⛔ 自动改 active 包而不升版本。

### 批 E · 场景算法（按业务上线计划插队）

- [ ] 话术指纹：身份冒用/主题/指令/特征句/渠道；结构式主指纹 + 语句式辅证据。
- [ ] 资金链路 L1/L2/L3：账户重叠走逃生；网络连通/模式相似进财物维。
- [ ] 接触渠道、受害人画像扩展、赃物特征。
- [ ] ⚠️ 若下一批就上电诈场景，话术指纹+资金链路必须提前到批 C 前；⛔ 固定排队。

### 标定数据与 DoD

- [ ] 标定数据过渡方案：v6 基线结果 + 人工复核案对积累（目标 500+ 对）后再重标 eps/权重；没有数据前 v7 只能标“冷启动”，⛔ 宣称已标定。
- **v7 DoD**：同批案件 v7 vs v6 不漏并/不误并劣化；min_coverage、凝聚校验、版本锁定有装置；基线报告归档。
- **策略包 DoD**：JSON Schema 契约 + 三个实例包过校验 + 配置页按契约导出 + 引擎加载演示。
- ⚠️ 不能先删 `text` 再补抽取：会直接丢召回。顺序必须是“补抽取 → 合并维度 → 重标定”。

---

## 3.14 2026-12-01 串并警情明细「概要」过于雷同 —— **已验收（重复率 58.3% → 2.2%）**

> 用户实测：全库串并的「簇内警情明细」里，概要大量重复。
> 已确认**不是模型总结**：
> - `similarity_candidates._case_summary()` 只截原文；
> - `seed_demo_case_db.case_narrative()` 每种案件类型只有 **2 套模板**；
> - 概要固定截前 **42 字**，金额/APP/卡号等区分信息多在 42 字之后；
> - `case_report` 取不到时回落 `case_info.case_summary`，同类型是一句固定模板。

### 两项要同时做

- [x] **演示数据扩充**：每类型从 2 套扩到 **5 套**（原有 2 套 + 3 套额外开场句，
      中段/结尾复用同类型模板）；开场事实（案发地/金额）前置到前 80 字。
      ⚠️ 存量库需重灌/增量回填后生效；重复执行不覆盖人工改数仍待演练。
- [x] **概要算法改抽取式**：不再固定截前 42 字；多句时优先挑包含金额/渠道/手法/动作的句子，
      上限 80 字；抽不出 ⇒ 空串（前端「—」）。
- [x] **概要去重（2026-12-01 实测 58.3% 后修）**：选句分数把金额/数字/银行
      （案件独有事实）置于通用手法词之上；顶部是「案发地/涉案金额」句时，
      再拼一句最有信息量的手法句。
- [x] **长度与生产兜底（2026-12-01）**：目标 **60~120 字**（`SUMMARY_MAX=120`，
      落快照同口径）；新增 `summary_features`：`auto` 只在规则概要不足 60 字/
      缺事实/长文无句读时调模型，`always`/`off` 可选；模型输出校验长度与
      **数字不得编造**，失败回退规则概要；缓存 + 并发 5；预检计入概要模型调用。
- [x] **兜底口径**：`case_report` / 受害人描述 / `case_summary` 的 COALESCE 仍保留，
      但成员明细的 `summary` 只认真实原文；`text_source=case_summary` 时显示「—」。
      （已加 `text_source` 三态取数与 `_member_brief` 过滤；待演示库重新生成后验证）
- [~] **回归判据**：
      - [x] 装置：`scripts/check_case_summary_dedup.py`（只读；按类型算重复率，
        `case_summary` 类型模板计 `template_skipped`，⛔ 混进概要去重；
        超阈值退出码 1）+ `tests/test_summary_dedup_check.py`；
      - [x] 重灌/回填演示库后实测：1162 条，唯一 1137，**重复率 2.2%**
        （修前 58.3%）；类型 1/4 仍有 8 条同句（4.7%/4.8%），来自平铺叙述，
        其余类型 0~5.9%；
      - [x] 概要同时保留案件独有金额/地点与手法句（见选句加权）。

### DoD

- 演示库重灌或增量补数后，同类型案件概要重复率明显下降；
- 现有 `test_case_cluster*` / 串并屏结构用例通过；
- 真实数据下缺原文不伪造概要。

### 🆕 2026-12-02 正文本身再多样化（用户反馈 report_content 同质化）

> 不是概要截取问题，是 `case_narrative` 源文本只有 5 套/类型且固定
> 「案发地X，涉案金额Y元。」开头。

- [x] **生成器扩容**：开场 / 中段 / 结尾改为**独立抽取**（5 开场 × 2 中段 ×
      8 结尾），再随机插入事实句（7 种句式）和背景句（年龄/职业/独居/家人视角）；
      去掉统一前缀；`case_id + salt` 确保可复现。
- [x] **画像入叙述**：`add_case` 与 `_backfill_narratives` 把受害人年龄/职业/
      独居状态、案发地/时段带进生成器；缺字段的句子自动弃用，⛔ 编造。
- [x] **独立重写脚本**：`scripts/rewrite_case_reports.py`（只读预览 → 备份 →
      `--apply`），只改 `case_report`，可选 `--with-victim-desc`；
      跳过 `SIMILARITY_SEED_RANGE`。
- [ ] **待跑**：先 dry-run 看重复率/样例，再 apply；跑完用
      `scripts/check_case_data_integrity.py` + `check_case_summary_dedup.py` 复验。
- [ ] 注意：`case_report` 一案多报告时按 `report_id` 各自生成，叙述会不同；
      取文本仍取 `report_id` 最小那条。

---

## 3.15 2026-12-01 警情类型主数据（四级 taxonomy）与分层硬门 —— **进行中（P0~P2 部分落地）**

> 用户提供四级警情类型树，要求先设计落地方案、再进待办。
> 完整设计：[`case-type-taxonomy-design.md`](case-type-taxonomy-design.md)。
> 核心判断：它是**平台主数据**，不是租户码表；硬门主轴用行为叶节点
> `behavior_key`，法律轨道（刑事/行政）只是属性。

### 已定方向

- 三层：主数据 taxonomy → 租户 `case_type_governance` 映射 → 硬门/场景包/报表；
- `behavior_key` 做硬门主轴；刑事/行政同叶名可归并；
- `linkable` 标记：交通/纠纷/咨询/投诉/求助/社会联动默认不进 S 线；
- 硬门模式：`same_raw`（默认，保持现状）/ `same_leaf` / `same_subcategory` /
  `same_category` / `same_domain` / `any` / `transition`；
- `eligible()` 与预分组必须共用同一个 `type_gate_key`；
- 未映射/未审批 ⇒ 回退原始 `case_type` 精确匹配，⛔ 参与语义合并；
- 分层门启用前覆盖率沿用 80% 门槛，不足自动回退并提示；
- 默认 `same_raw`，按空间/场景包灰度，⛔ 一次全量切换。

### 分批

- [x] **P0-a 解析器/归一化**：`utils/case_type_taxonomy.py` 已落——四级路径、稳定
      node_id、跨刑事/行政同叶 `behavior_key`、`linkable`、版本指纹；测试
      `tests/test_case_type_taxonomy.py`。
- [x] **P0-b 后端字段/接口**：`CaseTypeGovernance` 加
      `taxonomy_id/taxonomy_path/taxonomy_level/behavior_key/taxonomy_version`；
      启动补列 `ensure_case_type_governance_taxonomy_columns` + 迁移
      `e9b1c3d5f7a9`；approve/import/coverage/version 接 taxonomy；
      `GET /api/v1/investigation/type-taxonomy` 返回树。
- [x] **P0-c 治理页（首版）**：每行加 taxonomy 路径输入 + `datalist` 建议；
      选中后自动填规范名/父组；覆盖率显示 taxonomy 覆盖与 L1~L4 分布。
- [x] **P0-c 批量套用（已撤）**：主界面上的勾选 + 路径输入不直观，
      已移除勾选框、路径输入、`bulk-approve(taxonomy_id=...)` 分支；
      批量场景改走 **CSV 导出/填写/导入**。类型树保留为只读参考
      （点节点只显示路径，不再回填输入框）。
- [~] **P0 主数据 + 映射**：稳定 node_id / behavior_key / linkable 已做；
      JSON 根新增 `aliases` 别名表（先归一再算 id，链式/环引用安全；测试
      `test_case_type_taxonomy.py`）。治理页树形选择、覆盖率按层级已做。
      ⚠️ 「仓库 JSON → 启动同步元库」未做：当前运行时直接读 JSON，
      没有 taxonomy 表；⛔ 为同步而复制一份会先制造两套真值。
- [x] **P1 分层硬门**：`eligible()` 与 `similarity_candidates` 预分组共用
      `case_type_key(case, mode)`；支持 `same_raw/same_leaf/same_subcategory/
      same_category/same_domain/any`。`similarity_run` 只把**已批准**治理行的
      taxonomy 字段贴到案件；未映射回退原始类型（分层模式⛔ 回落 B1
      `type_key`）；分层模式覆盖率 <80% 自动回退
      `same_raw` 并在载荷 `taxonomy.fallback` 如实回报。`same_raw` 不贴
      `linkable` ⇒ 存量 v6 结果不变。硬门配置页新增「类型门（分层）」下拉
      （空 = 按领域包）。测试：`tests/test_entity_graph_similarity.py`
      （同叶/同子类/同大类/同域/any、linkable、未映射、预分组一致性）。
- [~] **P2 跨域同叶 + 转换 + 场景包**：刑事/行政 behavior_key 归并（解析器已做）；
      `ScenarioSpec` 已加 `taxonomy_ids / behavior_keys / levels`，按
      「精确叶 → 行为键 → 层级 → 旧 scene/case 码」分档匹配（⛔ 旧码抢跑）。
      `transition` 已落：`transitions` 存 `investigation_gate`，按**时间先后**
      判 from→to（同叶免配置；反向需显式配置）；硬门页可编辑。
      `ScenarioSpec.extends` 已落：子场景 → 父场景 → 行业包默认逐层继承差异
      （整组权重优先，其次最近 action_weight；环引用截断）。
      仍待：七域 Schema、包生命周期与反馈回灌。
- [~] **P3 文本分类与统计**：
  - [x] **规则优先**分类到叶节点：`utils/case_type_classifier.py` +
        `POST /api/v1/investigation/type-classify`；叶节点优先、非 linkable
        不参与、父级回退、无命中 `best=null`（⛔ 补默认类型）。
        置信度是**规则具体度**，⛔ 当校准概率。
  - [x] **LLM 兜底**：规则置信度 <0.70 / 未命中才调模型；只给**词面短名单**
        （Top 30，⛔ 整棵树进提示词）；模型置信度 <0.60 ⇒ 回父节点；
        非法节点/调用失败 ⇒ 原样回规则结果。接口 `mode=auto` 才启用。
        测试：`tests/test_case_type_classifier.py`（规则命中不调模型、短名单命中、
        低置信度父级、非法节点/失败降级）。
  - [x] **taxonomy roll-up**：`utils/case_type_rollup.py` 按路径前缀累计
        （L1~L4 每个祖先各计一次；未映射单列，⛔ 塞「其他」）；治理覆盖率
        响应新增 `rollup`，治理页显示层级案件数与最大类。
        测试：`tests/test_case_type_rollup.py` + UI 断言。
  - [x] **报表指标消费 roll-up**：`/metrics/query` 支持单维度
        `taxonomy_l1..l4`（先按 `case_type` 取数，再按已批准映射折桶；
        未映射单列「未映射」；映射指纹进缓存键）。报告槽位直接用该维度即可。
        ⚠️ 预警引擎目前是**任务指标**，没有走 `/metrics/query`，暂无接入点。
  - [~] 分类质量验收集：评估脚本 `scripts/eval_case_type_classifier.py`
        （JSON 标注 → 完全正确/父子级/错误/未命中）+ 计分测试已落；
        ⚠️ 还缺人工标注集本身，⛔ 拿规则自测冒充质量结论。

### DoD

- taxonomy 100% 可解析；重复/错字清洗有别名表；
- 默认 `same_raw` 下现有 v6 结果逐字节不变；
- 分层门用例覆盖：同叶、同子类、同大类、跨刑事/行政同叶、linkable 拒绝、未映射回退；
- 预分组与 `eligible()` 同一 key，跨子类不丢对子；
- 治理页能选节点、批量审批、按层级看覆盖。

### 未决

- taxonomy 唯一真值：仓库 JSON 还是元库表（建议 JSON 为源、表为运行时副本）；
- `behavior_key` 人工覆盖是否升 taxonomy 版本；
- 电诈默认门层级：`same_subcategory` 还是 `same_leaf`；
- 刑事/行政同叶归并默认开还是按空间开；
- 非 linkable 顶层是否完全不进 S 线。

---

## 3.16 2026-12-02 串并特征缓存 / 合并抽取 / 隐性默认开 —— **代码已落，待真跑**

> 这批是 3.13 批 B 的落地细化；账本此前停在 12-01，未记录本轮改动。

### 已落

- [x] **默认口径切 v7**：`entity_graph_similarity_profile` 默认 `v7`（用户拍板）；
  v6 可显式回落。⚠️ 标定未做，召回/误并必须真跑对照。
- [x] **v7 人员槽**：`actor_slot_score`（年龄/性别/人数/前科/籍贯/职业/行业/
  工作状态/家庭状态）；角色构成移出 v7 输入，v6 逐字节不变。
  可选列 `case_suspect.occupation/industry/work_status/family_status` 已补；
  缺列 ⇒ 子信号缺席。演示值为合成，⛔ 当标定。
- [x] **v7 显示层**：依据条按 evidence key 自动切 v6 四组 / v7 五槽位
  （`spacetime`/`property` 不再漏画），标题兜底与「人员特征」标签同步。
- [x] **P0 泛词防误并**：两侧只共享泛词时，结构化 tokens **整项剔除**，只让
  隐性/动作说话；两者都缺 ⇒ 手法槽 absent（不再只封顶 0.35）。
- [x] **P0 类型纯度**：`same_raw` 下簇内出现多个 `case_type` ⇒ 簇载荷
  `type_purity=false` + 日志告警 + 串并详情红字提示（类型门/预分组漏了）。
- [x] **P1 文本否决（2026-12-02 用户拍板默认开）**：v7 五槽位不算 text 权重，
  但两段正文相似度低于 `entity_graph_similarity_text_guard_min`（默认 .55）时
  对子 `comparable=false`，候选边直接跳过；缺文本不否决。配置两个键，
  平台配置可改。⚠️ .55 是起点，必须用真实案对看误杀后再调。
- [x] **v7 动作抽取修复**：v7 没有独立 `action` 维（并入 method 槽），旧条件
  `"action" in spec.dimensions` 会让动作抽取整段跳过、只剩隐性特征。现改为
  `action_needed`（含 v7 的 spacetime/property），合并抽取也补了进度回调。
- [x] **挖完提示修复**：跑完后「①检测通过，可以启动挖掘」改为
  「上次挖掘已完成；要再跑一次请点启动」，⛔ 让用户误以为没跑。
- [x] **挖完自动刷新串并屏**：`pollMineStatus` 结束时派发 `fw:mine-done`；
  串并屏若正打开则重读候选簇，⛔ 让用户手动刷新。
- [x] **簇标题定义化**：优先「至少两起共有」的短语（动词+对象）→ 非泛词共同手法
  → 统一类型组名 → 实际量到的顶层维（手法/时空/财物/画像…）→「同类型案件」；
  ⛔ 再用泛词截句子，⛔ 再出现「相似依据待核」。
- [x] **凝聚闸门（2026-12-02）**：`entity_graph_similarity_cohesion_gate`
  `off/mark/drop`，默认 `mark`（簇载荷 `review_required` + 卡片「内聚不足」+
  详情橙字）；`drop` 才剔除低凝聚/长链簇。标定前默认不 drop。
- [x] **场景级 text_guard**：`ScenarioSpec.text_guard_min` 可覆盖全局 0.55；
  电诈/盗窃可分别标定，⛔ 一个阈值通吃所有场景。
- [x] **每案候选边上限可配**：`entity_graph_similarity_max_pairs_per_case`
  （默认 5，0=不限，上限 50）；⛔ 为省时间盲目调小，真同伙可能被截掉。
- [x] **S4 兜底维（2026-12-02 用户拍板默认开）**：只对 `eps ± 0.05` 内的边调
  `similarity_llm` 精判；`same` 按 0.10 权重抬分并保证过 eps，`different`
  删边，失败/uncertain 保留原分；单次最多 100 条边、并发 5。第一遍只取边
  （`edges_only`），精判后用 `edges_override` 聚簇。S4 缓存已接
  `feature_cache`（Redis `eg:s4:*` + 进程内 LRU）；阈值/权重需真实案对标定。
- [x] **簇级模型说明（2026-12-02 用户拍板默认开）**：聚完簇后对每个簇调模型写
  150~300 字「为什么判为串案线索」；输入是已经算好的 evidence/短语/类型/时空/
  成员概要（掩码），输出落快照 `cluster.narrative`；失败/超预算 ⇒ 不写，前端回退
  规则文案。Redis 缓存键含模型/prompt/spec 指纹/簇事实；并发默认 5、上限 100 簇。
- [x] **短语级手法**：`METHOD_PHRASES`（动词+对象）+ `method_phrases` 特征；
  v7 手法槽权重改为 短语 .30 / 隐性 .30 / 动作 .25 / 单词 .15；泛词-only
  时单词整项剔除。`ACTION_CODES` 扩到 30+ 个并升 `action-v2` / schema-v2。
- [x] **单案类型覆盖**：新表 `case_type_overrides`（tenant + datasource + case_id
  唯一）+ 启动 `ensure_case_type_override_table`；`_attach_taxonomy` 优先级
  改为 单案覆盖 → approved 码映射 → 不贴；治理页加「纠正单案类型 / 恢复按码」
  入口，写面管理员。⚠️ 迁移文件未补，当前靠启动兜底建表。
- [x] **动作 / 隐性 / 合并抽取三层共享缓存**：`feature_cache.py` 以 Redis 为主路径、
  进程内 LRU 兜底；单独 action-only 用 `eg:action:*`、implicit-only 用
  `eg:implicit:*`、合并抽取用 `eg:case_features:*`；Redis 不可用静默降级。
  TTL 走 `entity_graph_similarity_feature_cache_ttl`（默认 30 天）。
- [x] **一次模型调用抽两块**：`combined_features.py` 同时返回
  `actions / phrases / implicit`；两块独立校验，**只有两块都 ok 才写缓存**，
  失败块重试一次；成本记 `record_type=investigation`。
- [x] **隐性特征默认开**：`entity_graph_similarity_implicit=True`，租户可覆盖；
  预算 / 并发默认 2000 / 5。
- [x] **按 L2 的隐性 schema**：`implicit_schema_store.py` + 治理页「隐性特征」tab；
  L2 规范名合并刑事/行政；L3 = 案由；键顺序固定；统计「建议新值」；导入/导出；
  `case_l3` 枚举来自 taxonomy。
- [x] **概要 vs 原文 embedding A/B（只测不改）**：演示库同类型对子原文均值 .749、
  ≥.75 有 46 对；规则概要均值 .675、≥.75 有 30 对 ⇒ **暂保留原文 embedding**，
  ⛔ 未切概要。
- [x] **定向用例**：action / implicit / combined / similarity_run 四份
  **35 passed**（`--no-cov`；coverage 红灯是只跑子集触发
  `--cov-fail-under=45`，不是用例失败）。

### 仍待

- [ ] **真实挖掘验证**：重启后跑一轮，确认 Redis 命中（`eg:action:*` /
  `eg:implicit:*`）、合并抽取 `llm_calls` ≈ 案件数（不翻倍）、默认开后的
  簇数 / 耗时。
- [ ] **v7 默认切换对照**：同批案件各跑 v6 / v7，比簇数、误并、漏并；
  v7 会丢 `text` 权重并启用 `min_coverage`，不看数据不能宣称不掉召回。
- [ ] **v7 人员字段真实映射**：演示库已补列造数；客户库如果没有
  `occupation/industry/work_status/family_status`，这些子信号永远 absent。
  拿到真实 schema 后补 `case_role_columns` 映射并重标定权重。
- [ ] **v7 其它读面**：依据条已兼容 v6/v7；报告/台账/导出是否都按
  `evidence[].key` 渲染，尚未逐项核对。
- [ ] **概要 embedding 的人工真值 P/R**：当前只有余弦分布，⛔ 不能据此宣称
  「概要更可信」。
- [ ] **两阶段 rerank**（原文召回 → 概要/特征精排）未实现；没有标注数据前先不做。
- [ ] `case_l3` 的新取值仍要先进 taxonomy 主数据；隐性 schema 只做**选择**，
  ⛔ 自造类型。
- [ ] 合并抽取的提示词与 schema 版本已进缓存键，但载荷统一 `extract_version`
  仍缺（与 3.13 批 B 同一条）。

---

## 3.17 2026-12-03 重点人员主索引（批 0 + 批 1）—— **代码已落，待真跑**

> 用户拍板先做批 0（数据体检）+ 批 1（人员主索引 / 一人一档），布控规则后置。

### 已落

- [x] **批 0 只读体检**：`GET /api/v1/investigation/personnel/data-profile` +
  `scripts/audit_personnel_data.py`；输出表行数、关键列非空率、跨案身份证、
  缺列/不可见警告。⛔ 不写业务库、不调模型。
- [x] **人员主索引派生表**：`person_master / person_case_links /
  person_identifiers / person_relations`；启动 `ensure_personnel_tables` + 迁移
  `b7e2a4c6d8f0`。按 `(tenant_id, datasource_id)` 隔离，⛔ 回写客户库。
- [x] **归并口径**：身份证精确自动归并；身份证缺失时嫌疑人
  `姓名+出生+性别` 记 `candidate`（身份待核），⛔ 不冒充分辨率；姓名相同但
  身份证不同不合并；手机/账户/设备只做标识索引，⛔ 仅凭共享标识合并。
- [x] **一人一档接口**：列表（搜索/角色/摘要）、详情（案件历史、脱敏标识、
  关系）、全量重建（管理员，审计）。所有身份证/手机号默认哈希 + 掩码。
- [x] **壳第 5 页接真数据**：`live.js::loadPersons`；`views.js::persons` 只留骨架，
  ⛔ 不再写死王某/车牌/风险分；`data-live-pages` 已列 persons。

### 仍待

- [ ] **真实客户库批 0**：确认 `prior_record / occupation / industry /
  work_status / family_status` 等列是否存在、空值率、跨案身份证规模；
  演示库是合成值，⛔ 当真实标定。
- [ ] **人工复核归并结果**：candidate（姓名+出生+性别）需人工确认/拆分；
  归并准确率、误合并率尚无真实标注。
- [ ] **真实库字段映射**：工作单位/家庭成员/前科明细/住址历史当前没有，
  需客户库字段或外部警综数据；⛔ 用代理字段冒充。
- [ ] **布控批 2+**：重点人员风险标签、布控规则、命中、签收/处置闭环、
  告警去重与冷却——尚未开始。
- [ ] **权限/审计联调**：人员列表/详情只读；明文查看、导出、跨辖区可见性
  仍需按 RLS/列级权限逐项验。

## 3.18 2026-12-03 重点人员批 2：风险信号 + 人工关注态 —— **代码已落，待真跑**

### 已落

- [x] **规则型风险信号**：前科、在逃、团伙组织者/卡农/车手、多次涉案
  （2 起中风险 / ≥3 起高风险）、跨类型、跨辖区、高危账户、作案设备、
  身份待核、重复受害。每条带 `key/label/severity/reason`，⛔ 黑盒分数。
- [x] **人工关注态**：`person_watches` 表；`confirmed`（重点人员）/
  `excluded`（人工排除）/ `clear`（回到规则候选）。稳定 `person_id`，
  重建人员索引不会把人工确认变成孤儿；迁移 `c2d4e6f8a0b2`。
- [x] **API**：列表支持 `watch=confirmed|candidate|excluded|none`；
  `PUT /api/v1/investigation/personnel/{person_id}/watch`。
- [x] **界面**：风险等级/关注态徽章、规则信号与原因、确认为重点人员/排除/
  恢复候选；列表可按关注态筛选。

### 仍待

- [ ] **真实标注校准**：当前规则阈值（2/3 起、跨区、角色）未在真实数据上
  标定；⛔ 把合成命中当准确率。
- [ ] **布控批 3**：布控规则、命中、签收/处置闭环、告警去重/冷却尚未开始。
- [ ] **权限联调**：关注态写面当前为 analyst；需按空间角色矩阵确认是否收紧。
- [ ] **受害人侧**：重复受害仅作为提示信号，未进重点人员候选。

## 3.19 2026-12-03 重点人员批 3：布控规则 / 命中 / 处置 —— **代码已落，待真跑**

### 已落

- [x] **布控规则表/命中表**：`control_rules / control_hits`；启动 ensure +
  迁移 `d5e7a9b1c3f5`。站内研判提醒，⛔ 下发警综/卡口。
- [x] **模板化规则**：在逃、前科再次涉案、多次涉案、跨区流窜、团伙核心、
  高风险人员、已确认重点人员；条件为风险信号/风险等级/关注态/最少案件数。
- [x] **评估与命中**：`POST /api/v1/investigation/control/evaluate`；按
  `rule+person` 幂等；冷却期内已处理/已排除不重复提醒；新案件可重新打开。
- [x] **重建后自动评估**：`/personnel/rebuild` 完成后自动跑一次布控评估；
  评估失败不回滚人员索引，结果/错误如实返回。
- [x] **命中详情**：列表带出命中案件（名称/类型/辖区/金额），可一键跳到
  该人员一人一档。
- [x] **批量处置**：命中列表勾选后批量签收/处理/排除；`PUT .../hits/bulk`，
  仍逐行记录处理人/备注。
- [x] **规则条件编辑**：规则行内可改风险信号、风险等级、至少案件数、冷却；
  `PUT /control/rules/{id}`；规则列表显示累计命中人数。
- [x] **定时评估**：后台 `run_control_evaluate` 按
  `investigation_control_evaluate_interval_seconds`（默认 3600，0=关闭）遍历
  已开通研判的空间/数据源执行评估；分布式锁防多实例重复跑。
- [x] **处置闭环**：新命中 / 已签收 / 已处理 / 已排除；`PUT .../hits/{id}`，
  记录处理人/备注/更新时间。
- [x] **站内通知**：新命中/重新打开时给规则创建人（缺省评估人）写
  `user_notifications`（kind=`control_hit`），标题/正文带人员、风险、命中案件数；
  ⛔ 不另造告警表，失败不阻断评估。
- [x] **界面**：人员页新增「布控规则 / 命中预警」页签；模板建规则、启停/
  删除、运行评估、命中签收/处理/排除。

- [x] **人工归并/拆分**：`person_overrides` 表；`merge` 把来源人员行归到目标，
  `split` 把单条来源行拆成新人员；重建索引时按稳定 person_id 应用，不丢人工结论；
  API `POST .../merge` / `POST .../split`，界面「待核归并」页签 + 详情「拆出」。
- [x] **身份待核队列**：`GET .../candidates` 按同手机号/账户/设备/卡或
  同姓名+出生+性别给出建议；只建议，不自动合并。
- [x] **候选反馈**：`POST .../candidates/dismiss` 标记「不是同一人」，
  这对组合不再推荐；界面建议行提供「不是同一人」。
- [x] **撤销人工覆盖**：`GET .../overrides` + `DELETE .../overrides/{id}`；
  「待核归并」页列出人工 merge/split，撤销后重建索引，恢复原人员/来源行；
  合并时快照来源关注态与布控命中，撤销时恢复来源人员关注态/命中。
- [x] **命中备注/通知深链**：命中行可填写处理备注；布控命中通知点击跳到
  `/investigation#persons` 的人员屏。
- [x] **规则试跑**：规则条件保存前可只读预览预计命中人数与样例；
  `POST /control/preview`，⛔ 不写命中。
- [x] **互斥规则**：规则可勾选「互斥」；同一人员有互斥命中时只保留
  优先级最高的那条，普通规则在该人员上不再各自刷一条。
- [x] **命中指派**：命中行可填写指派处理人，随签收/处理/排除保存；
  `assigned_to` 与 `handled_by` 分开。
- [x] **规则写面 UI 角色感知**：非 admin/super_admin 禁用新建/保存/删除/
  启停规则，避免点了才 403；读面仍可用。
- [x] **人员导出**：脱敏 CSV（analyst）/ 明文 CSV（admin，`no-store`）；
  每次导出记审计；界面「导出」菜单，非管理员禁用明文导出。
- [x] **规则变更历史**：`control_rule_revisions` 追加创建/修改/删除快照；
  规则行「变更历史」可查操作人/时间。
- [x] **规则版本回滚**：`POST /control/rules/{id}/rollback` 按历史版本恢复
  名称/条件/启停/优先级/冷却；删除过的规则可用删除前快照重建；回滚本身
  再记一条 `rollback` 历史。界面历史行「回滚到此版本」，admin 限定。
- [x] **一人一档回显布控与关注记录**：`GET .../personnel/{id}` 同时返回
  `control_hits`（规则名/状态/命中次数/处理人/备注/最近命中时间）与关注态
  最后操作人/时间；详情页新增「布控与关注记录」，避免留痕只停在命中页。
- [x] **关注态变更历史**：`person_watch_logs` 追加每次 confirmed / excluded /
  clear 的 from→to、备注、操作人、时间（迁移 `a3c5e7f9b1d2`，启动 ensure）；
  一人一档按时间倒序展示；`person_watches` 仍只留最新状态。
- [x] **案件 → 串并联动**：人员详情的涉案案件、命中行案件都可点「串并」；
  前端只读 `/entity-graph/similarity/candidates` 最近快照，找到含该案的簇后
  切到串并屏并选中；找不到/没挖过时如实提示，⛔ 不重新挖掘、不装已定位。
- [x] **布控处置台账**：命中列表支持按状态/规则/人员或备注关键词筛选；
  `GET /control/hits` 回筛选总数与规则选项；`GET /control/hits/export`
  导出脱敏 CSV（BOM、逐次审计、`no-store`），超过 5000 行在文件末行如实说明。
- [x] **命中/人员 → 研判图谱**：命中行「研判」与人员详情「带入研判图谱」
  只把一句话预填进 `/investigation#graph` 的输入框，⛔ 不自动运行；
  问题里只用脱敏证件，避免把人脸/明文带进提示词。
- [x] **布控概览**：`GET /control/stats` 返回状态分布、近 14 天新增、
  规则命中排行与最久待处置小时；命中页顶部展示四格 KPI、趋势柱与 Top5
  规则；超过 24 小时未处置标红。
- [x] **一人一档视觉增强（参考旧公安原型）**：详情头部加姓名首字头像、
  角色/证件/涉案数/风险信号数摘要；风险信号与「人员动态」时间线并排
  （窄屏自动单列），时间线合并涉案、布控命中、关注态变更三类真实时间；
  ⛔ 不补假时间、不造风险分。
- [x] **人员工作台外观收口**：列表行加首字头像与三段式信息层级，选中行
  改为渐变底 + 4px 强调条 + 姓名/头像反色（白色信息区上也能一眼看出选中）；
  行高固定 58px（窄屏 72px），左侧身份、右侧标签+日期列宽固定；风险标签
  只显示前 2 个 + `+N`，不再换行撑高；去掉人员页独立搜索框，角色/关注态/
  筛选移进「人员列表」标题右侧；**去掉页头大横幅、全宽 KPI 和数据源选择**，
  改为「左：一行 4 张数据卡 + 人员列表；右：一人一档」两栏工作台；
  **四个工作模式页签从人员页删除，收进设置窗「人员布控」**（待核归并/
  布控规则/命中预警），子视图带「返回人员列表」；维护/检测/导出收进列表
  标题「更多」；**两栏吃满一屏高，左内容与右档案各自内部滚动，整页不再
  下滑**；**删掉左栏常驻统计/索引状态/操作提示文字**（错误仍用隐藏到非空
  的 `#psnMsg` 显示）；**左栏宽度对齐串并处置台账 459px**，并改成**一张
  白卡 + 标题「重点人员」**：统计卡/药丸筛选/列表都在这张卡里，固定区
  不滚、只滚列表；4 张数据卡改成串并台账同一套 flex 一行形态（9×11
  padding、21px 数字、无顶部色条、accent/green/amber/red 四色）；
  角色/状态筛选项改成**药丸按钮**，点选即筛；角色、状态各占一行，
  ⛔ 不混排换行；「更多」也做成同尺寸药丸，菜单改成右对齐白卡浮层，
  点外部/点菜单项/Esc 自动收起；数据体检面板右上角加 18px 关闭按钮
  （头部吸顶，滚动时也能关）；卡内加一行口径提示
  （总人数/解析/待核/重点/候选，格式对齐串并「本次候选…」）；默认打开第一个人；
  一级区块统一为浅卡片（风险/时间线/记录/案件/标识/关系）；命中行按状态
  加左边色；⛔ 不改任何接口与假数据。

### 仍待

- [ ] **真实规则校准**：当前模板与冷却小时是演示口径；⛔ 当真实布控效果。
- [x] **客户库变化检测**：`personnel_sync_state` + `_business_signature`
  （行数 + MAX(update_at)）；`POST .../refresh` 只在签名变化时重建并评估；
  定时布控循环也先检测再评估；人员屏显示上次检测/重建/错误。
  仍缺真正的**入库事件**（当前是轮询/手动）。
- [ ] **外部系统**：没有警综/卡口下发、没有触网事件、没有自动布控；
  产品文案必须保持“站内提醒”。
- [~] **权限矩阵**：规则配置已收紧到 admin；命中签收/处理/批量仍是 analyst，
  上线前按空间角色复核。身份证/手机号/账户/设备/卡默认按空间开关
  `personnel_identifiers_default_raw`（缺键=true）决定详情是否直接展示明文；
  明文现取客户库原值、逐次审计、⛔ 不落人员索引。列表仍脱敏。
- [ ] **命中转人员/案件**：目前只展示人员与案件 id，未串到研判工作台。
- [x] **串并研判报告**：`POST /investigation/clusters/report` 把选中簇生成
  公安业务口径报告（案件概况/串并依据/涉案警情明细/研判意见/说明事项），
  落 `report_runs`（`report_id=cluster_similarity`、`trigger=cluster`）；
  串并屏「生成串并报告」生成后自动跳「研判报告库」，右栏按正式文书样式渲染。

---

## 3.20 2026-12-05 研判壳侧栏分组 —— **代码已落**

- [x] 侧栏 nav 项新增 `group` 展示元数据：**警情态势**（研判总览）/
  **研判作业**（驾驶舱、图谱、串并、自动研判）/ **重点关注**（重点人员与布控）/
  **研判产出**（研判报告库）。
- [x] `framework.js` 只在相邻项 `group` 变化处插入 `.nav-group` 标题；
  折叠侧栏把标题压成细分割线，第一组直接隐藏。
- [x] nav 仍是**扁平数组**，页面 id / hash / 路由不变；测试补分组连续性、
  渲染与折叠样式断言。⛔ 不要改成嵌套数组（会让导航测试扫不到页面 id）。
- [x] 「重复警情与串并」标题后加待处置角标：`GET /investigation/clusters/pending`
  按**当前候选簇 − 已确认/排除**计数；开屏拉一次，进串并屏/处置后与
  `loadClusters` 同源刷新；0 不显示，收起侧栏隐藏。⛔ 不用最近 50 条处置倒推。
  角标用**米黄偏深底 + 白字**（`--side-nav` 35% + `--side-bg` 65% 的
  `color-mix`），浅米黄 + 白字对比度不够；⛔ 不再用深红实底。
- [x] 档案台配色：信息卡 `--panel` 改**纯白**，`--surface-2` 提到近白
  （`#fbf9f5`），页面底仍是米黄 —— 保留“纸在案台上”的层级；若想全白可切
  「素白」配色。规则体仍只用 token。

## 3.21 2026-12-05 重点人员「四问列管」—— **代码已落，待真跑**

用户判定：当前「风险信号最高档 + 人工确认」本质是风险排序，不是公安列管。
列管要同时回答：值不值得盯、危不危险、盯不盯得住、现在要不要盯。

- [x] **Q1 串并价值**：从最近一次串并快照取人员案件所在簇 ——
  跨簇 ≥2 / 簇心 / 直接同伙 ≥3 ⇒ A；单簇多次或直接同伙 ⇒ B；
  否则 C；**未接入串并结果如实标「未接入」，⛔ 不当作 C**。
  同伙网络同时算直接/二度规模（`case_suspect_relation` 需有数据）。
- [x] **Q2 危害性**：复用现有规则信号的最高档（高/中/低），但只算本体信号
  （前科、在逃、组织者、卡农车手、高危账户、作案设备）；跨类型/跨区/
  多次涉案只进 Q1，⛔ 不在 Q2 重复计分。
- [x] **Q3 可管控性**：核心是「能不能唯一定位到这个人」——有身份证或
  姓名+出生+手机即可列管；有落脚点+可追踪 ⇒ 常规管控，无落脚点/无追踪
  ⇒ 轨迹管控；无身份锚点才「暂不具备条件」。⛔ 不把无落脚点直接挡在池外。
- [x] **Q4 时效性**：在逃 ⇒ 立即；近 30 天涉案 ⇒ 立即；近 90 天 ⇒ 观察；
  更久 ⇒ 暂缓。
- [x] **Q1 置信度**：跨簇 A 要求身份已解析；姓名+出生+性别等弱归并跨簇
  降为 B，并在依据里标「身份弱归并，跨簇降档」，避免误并造出高价值。
- [x] **列管池**：`worth`（Q1=A 或 Q2=高）且有身份锚点 ⇒ `listed`；
  值得但无身份锚点 ⇒ `conditional`；其余 `none`。自动「规则候选」只给
  `listed` 的嫌疑人；人工确认仍可覆盖。列表新增「列管」筛选
  （可列管 / 暂不具备 / 不列管），conditional 有独立入口。
- [x] **重复受害**：阈值改为 ≥3 起，只给「待核」提示，⛔ 不自动列管。
- [x] **布控对象收紧**：`evaluate_rules` / `preview_rule` 只处理
  `watch_status in (confirmed, candidate)` 的列管池，⛔ 不再对全员布控。
- [x] **UI 闭环**：一人一档四问卡显示 Q1~Q4 全部判据（Q1 含身份
  弱归并/待核，Q3 用 ✓/✗ 展示身份/落脚点/可追踪），并标「判定于 … ·
  串并数据截至 …」；看板改为「人员总数 / 待确认 / 已列管 / 挂起」；
  关注态新增人工「挂起观察」；列表筛选项合并为一组「状态」
  （已列管/待确认/挂起/暂不具备/已排除/普通），不再同时摆关注态与列管两排。
- [x] **参考「案卷研判台」重设计**：左卡标题改「人员清单」，宽度 459px；
  恢复检索框；「更多」改为展开风险等级筛选；行改为序号/头像/姓名/风险档 +
  第二行角色·案件数·关注态·标签·时间；右卡加档案操作（关系图谱/打印）、
  已解析印章；事实区补涉案起数/最近涉案；四问区加判定链与判定时间；
  人员页卡片/行/数据卡圆角收成 4px，编号/数字走等宽字体；
  **四问改成单个四轴雷达坐标系**（串并价值/危害性/可管控性/时效性），
  四问理由收在坐标旁的一条图例里，不再四张独立卡片。
  ⛔ 不照搬参考稿的页头骨架（面包屑/大标题/状态条），按用户要求保留无页头。
- [x] **标识不再折叠脱敏**：内网研判客户直接看明文 —— 删除一人一档的
  「标识（默认脱敏）/ 查看明文」整块；身份证、手机号、账户/设备/卡挪到
  上方个人信息区，详情打开即调 reveal 现取明文（仍记审计，仍不落索引）。
  列表仍只回脱敏证件，避免为全列表逐人取客户库原值。
- [x] **口径澄清**：Q1 的单簇规模标「簇规模，非本人案件数」；Q2 只显示
  本体信号；候选口径不再用旧「规则候选」措辞，界面统一叫「待确认」。
- [x] **布控期限**：`person_watches.valid_until`（迁移 `c9e1f3a5b7d9`，
  启动补列）；确认列管默认 90 天，详情可选 30/90/180/365；到期仍保留
  `confirmed`，界面显示「列管到期」并提供「续控」/「撤控」，支持
  `state=expired` 筛选。
- [x] **更多筛选**：最近涉案 7/30/90 天、Q1 串并价值 A/B；风险筛选原有，
  统一收进「更多」。
- [x] **单人重新判定**：`POST /personnel/{id}/rejudge` 只重算一人四问与
  保护建议，⛔ 不重建全量索引；详情页「重新判定」按钮。
- [x] **挂起名单批量重判**：`POST /personnel/rejudge-batch` 只重判
  `listing.status=conditional` 的人，人工已列管/已排除不动；维护菜单
  「重判挂起名单」。外部触网事件仍待接调度。
- [x] **命中筛选与行内提示**：列表按
  `hit=any|open|new|acknowledged|handled|dismissed` 过滤；行内显示
  「命中待处置 N / 命中 N」；summary 增加命中人数。
- [x] **命中处置结果回灌**：有 `new/acknowledged` 命中 ⇒ Q4 直接「立即」并
  写明待处置条数；`update_hit` / `update_hits_bulk` 后自动重判该人，handled/
  dismissed 后 Q4 恢复按案件时效计算。⛔ 不改人工关注态。
- [x] **存量快照 `center` 回填**：`POST /personnel/snapshot-centers` 把
  快照表与运行台账最近一份缺 `center` 的簇按最高分成员补上，并只重判
  这些案件上的人；维护菜单「回填快照簇心」。
- [x] **新快照自动增量重算**：`similarity_snapshot_store.save` 写入带簇的
  新快照后，按数据源自动重判 `conditional` 名单；失败 fail-soft，
  ⛔ 不影响快照落库。
- [x] **Q2 危害性筛选**：`GET /personnel?q2=high|medium|low|none`；
  「更多」里新增危害性一档，与风险筛选分开。
- [x] **自动重判安全上限**：新快照自动重判前先数 `conditional` 人数，
  超过 `AUTO_REJUDGE_MAX_CONDITIONAL=2000` 整体跳过并记日志，⛔ 不拖死挖掘。
- [x] **按角色收敛可见字段**：`viewer/editor` 可看分析聚合，但重复受害人
  姓名/脱敏证件/最近时间不下发、下钻禁用；`analyst/admin/super_admin`
  保留个人明细。导出同口径。
- [ ] **仍待**：2000 自动重判上限的真实大库压测；更细的空间范围（跨辖区）
  仍需权限矩阵拍板。

## 3.22 2026-12-05 受害人保护轨 —— **代码已落，待真跑**

嫌疑人列管解决“盯防”，受害人需要独立解决“保护/回访/宣防/止付”，
不能和嫌疑人管控混用同一状态。

- [x] **受害人保护表**：`person_victim_watches`（迁移 `b4d6f8a0c2e4`，
  启动 ensure）；状态 pending / contacted / educated / excluded，与
  `person_watches` 分开，同一人可同时有两条记录。
- [x] **V1~V4 自动建议**：重复受害起数、易感人群（高龄/学生/无业/
  家庭支持弱）、可触达（手机/地址）、可止付（账户/银行卡）、最近受害
  时效；无联系方式/地址 ⇒「暂不可触达」，不硬推保护动作。
- [x] **API**：`PUT /personnel/{id}/victim-watch`，analyst 可操作，逐次审计；
  `GET /personnel` 回 `victim_listing` / `victim_watch_status` /
  `victim_protection_status`，支持 `state=repeat_victim|v_pending|
  v_contacted|v_educated|v_excluded`。
- [x] **UI**：一人一档新增「受害人保护」块（重复受害/金额/易感/可触达/
  可止付 + 保护动作 + 最近操作人/时间/备注）；人员行显示待保护/已回访/
  已宣防等徽章；状态筛选新增重复受害与保护态。
- [x] **诈骗手法 × 受害人群分析**：侧栏「重点关注 → 受害人群分析」；
  `GET /personnel/victim-analysis` 输出 KPI、高频手法、年龄分布、
  手法×年龄段矩阵、辖区/职业分布、近 12 周趋势、重复受害人 Top；
  窗口锚在最近受害案件日期，不按“今天”截空。
- [x] **分析页数据源切换**：`#vaDs` 选择器 + `psnState.vaDs` 记忆；
  无受害人/读取失败时选择器仍保留，便于换库排查。
- [x] **分析页视觉/交互**：30/90/180 天窗口切换、研判摘要条、
  KPI 副指标（人均案件/重复占比/人均损失）、排名式重复受害人、
  手法矩阵与趋势图的悬停反馈。
- [x] **图表多样化**：手法环图 + 图例、年龄分段柱、手法×年龄热力图
  （明细表折叠）、辖区树图、职业横向条、趋势面积线；全部用 ECharts，
  切换页面/范围时销毁重建。
- [x] **受害人年龄取数**：`person_master.victim_age`（迁移 `d4e6f8a0c2b4`）
   从 `case_victim.age` 落库；没有 age 时从身份证取出生日期；两者都没有
   才进「未知」。年龄图六个年龄段恒显示，并回 `age_missing` 人数。
- [x] **手法 × 人群画像**：`method_profiles` 输出每种手法的案件/人数/人均损失、
  最高年龄段、最高职业、最高辖区、重复受害人数与占比，并生成一句画像结论
  （如「刷单返利以 18-30 岁、学生、西湖区为主…」）。
- [x] **重复受害人下钻**：点分析页重复受害人 → 人员页直接打开该人
  一人一档；目标不在当前筛选/前 200 条也直接开档，⛔ 不回落第一人。
- [x] **保护历史**：`person_victim_watch_logs`（迁移 `c7f9b1d3e5a8`，
  启动 ensure）；每次显式变更追加 from→to/操作人/备注，一人一档回
  `victim_watch_history`，最新态仍只在 `person_victim_watches`。
- [x] **回访周期**：pending/urgent 3 天、contacted/educated/watch 14 天、
  routine 90 天；`GET /personnel` 回 `victim_follow_up_days/sla/due`，
  人员行显示「回访超期」，可筛 `state=v_due`；一人一档显示周期与
  距上次天数。
- [x] **小样本抑制**：手法×年龄交叉格 <5 人显示「—」；辖区/职业 <5 人
  合并为「其他（小样本）」。阈值 5，**样本 ≥20 人才启用**（小样本全抑制
  没有统计意义，且会让演示库全空）。
- [x] **受害人明文独立权限**：空间配置
  `personnel_victim_identifiers_default_raw`（缺键=true，向后兼容）；
  纯受害人关闭后详情 reveal 回 403、明文导出只留脱敏证件；
  双角色（同时是嫌疑人）按嫌疑人放行。空间编辑表新增「受害人明文」列。
- [x] **分析范围切换**：全部 / 重复受害 / 待保护 / 回访超期；
  后端先收敛受害人集合再聚合，`scope` 记在响应里。
- [x] **分析结果导出**：`GET /personnel/victim-analysis/export`
  按当前数据源/窗口/范围导出 CSV（KPI、手法、年龄、矩阵、辖区、职业、
  重复受害人；只带脱敏证件）。
- [ ] **仍待**：按空间角色（admin/analyst/只读）切换分析范围与可见字段。

## 3.23 2026-12-30 Embedding 独立侧车 —— **代码已落，待真跑**

- [x] 新增 `embedding_service.py`（:8004）：`/health`、`/models`、`/embed`，
  独立加载 SentenceTransformer，支持按 model 参数加载额外模型。
- [x] 新增 `HTTPEmbeddingProvider`（`embedding_provider=http`）：
  批量调用侧车、覆盖 `/health` 维度、失败抛错不静默；配置项
  `embedding_service_url`（默认 `http://localhost:8004`）。
- [x] docker-compose 新增 `embedding` 服务；`octoever` 在 compose 中强制
  `EMBEDDING_PROVIDER=http`，主容器预加载逻辑在 http 模式跳过 torch；
  embedding / reranker 均独立容器，可供其他项目按 HTTP 复用。
- [x] 未改向量库：Chroma / pgvector 各自独立；共享的只是 embedding / rerank
  推理服务。模型切换仍需各项目自己重建向量索引。
- [ ] **仍待**：浏览器/真实 compose 启动验证；跨 compose 项目（grainever）
  共享网络与鉴权/限流策略。

## 4. 明确不做（防止被误领）

| 事项 | 理由 |
|---|---|
| NL2MQL2SQL（语义 DSL 编译） | 20+ 人日，会推翻 3 候选链路，等真实交付 |
| Hive / Doris 元数据接入 | 等真实客户环境 |
| 上传技能带大资料 / PDF | 要的是「资料留在技能之外 + RAG」，后缀白名单是硬墙；抬 20MB 没解决 |
| 任务链批量导出 404 | 登记不修，等报障 |
| 任务链「调度」列 | 无调度器扫 `chain_tasks`，登记不修 |
| 页面新建评估集 / 回流 few-shot | 已拍板不做 |
| 平台化 #1 | 本期不做 |
| 值域编码（`standard_code`）跨实体唯一（2026-10-26 裁决**不做**） | 全仓**没有这个实体**：模型无该列，`find_dup_codes` 恒返回 `[]`。这不是「补一个唯一校验」而是新建实体（编码字典 + 三实体挂接 + 迁移 + 界面）；而真实需求（同一字段的不同叫法共享一套取值）**已由字段标注的枚举值 / 值域覆盖**（P0-4 `f1068d7f`）。⇒ 无消费者，不做。⚠️ `find_dup_codes` 留着当钩子，⛔ 别当死代码删掉 |
| 三套版本号统一 | 未拍板，⛔ 别顺手改 |
| 合并看板与报告两套引擎 | 卡片用 SQL 表达任意图、模板用「指标+维度+时间窗+章节」表达口径，硬统一会得到一个既不能自由写 SQL、又不能声明章节的东西（见 `board-report-outlet-design.md` §5） |
| 向用户开放「自造报告骨架」 | 骨架是判据钉住的契约（标题序列稳定 / 槽位空=合法）；用户自造章节 ⇒ 两份报告不可比、易造出全是「缺数据」的空骨架。开放的是**方案**（模板+绑定+收件人+cron）。⚠️ **2026-10-28 部分松口**：B2 允许**计划级**覆写结构（章节名/增删章节/增删槽位，`report_plans.spec_override_json`），但**出厂模板仍代码声明**、没有租户级模板库、覆写整份替换且槽位语义按同名继承 ⇒ 「一个模板一份骨架、跑两次结构一致」这条契约没破 |
| NL2SQL / RAG 接「模型给映射」图表（2026-10-23 拍板**先不做**） | NL2SQL 已有「图表」tab（`app.js:1593/1627`，15 种图 + 手选 X/Y），缺的只是模型替用户选 ⇒ 属便利性、非新能力；要做约 2~3 人日，且**前置**是把 `_renderChart` 抽成共用构造器（否则「图表 tab」与「洞察里的图」两份实现必然漂）。RAG **结构上做不了**：没有结果集，只能模型抄数（`chart_spec.py` 整份契约就是为杜绝它）。真正第二个适合的是**提取模块**（结果本就落 `target_table`） |

---

## 5. 推荐顺序与依赖

```
P0-1 RLS ──┬── 与 P0-3 同批（同出口）
           └── P0-2 在 RLS 之后（共用 SQL 改写/拒绝通道，也可反过来，但别并行改执行链路）

P0-4 字段标注 ── 与上面**并行**（10-23 拍板）：不碰执行链路，第二个人可同时开

P1-4 慢查询口径 ── ✅ 已落（依赖 P0-2 的拒绝事件，10-24 结清）
P1-1 ── ✅ 已落（10-24 提交 b7bfb745）· P1-2 ── ✅ 已落（10-24 提交 61a8073e）· P1-3 ── ✅ 已落（10-24 提交 a385bfda）
O-4 ── ✅ 已落（10-24 提交 1fd0ab2e）· O-1 ── ✅ 已落（10-24 提交 db6fe523）· O-2 ── ✅ 已结案（10-24）
O-5 ── ✅ 已落（10-25，保守接线；按链分组留二期）
O-3 凭据 ── **用户自办**（⛔ 我不提、不列进汇报）

批 1-1 资产台账 ── ✅ 已落（10-25 提交 1169ec82）⇒ 解锁 1-2 血缘 / 1-3 分级 / 1-4 指标服务
批 1-2 血缘 ── ✅ 已落（10-25 提交 1169ec82；唯一键修复 df6e93d3）；复用 1-1 的 `asset_ref()` 标识 ⇒ **别再另写一套 ref 拼法**
批 1-3 分级联动 ── ✅ 已落（10-25 提交 1169ec82）；**只展示** ⇒ 不改执行链路 / RLS / 成本防护 / 缓存键
批 1-4 指标服务 ── ✅ 已落（10-25 提交 1169ec82）；复用 NL2SQL 的 `apply_rls` / 执行器 / 脱敏引擎；
✅ v1.1 列表契约 + SDK 已落；✅ 按 key 用量面已落（`df6e93d3`）；✅ **结果缓存已落**（2026-10-29，`utils/metric_result_cache.py`，键含四份策略指纹；见 memory `metric-result-cache`）
批 1-5 采样治理 ── ✅ 已落（10-25 提交 1169ec82）；`/schema/preview` + agent `schema_preview` +
提示词样例行（§6 取 a）三处**全部收口**

O-6 NL2SQL「未知 ≠ 不存在」── ✅ **已落**（2026-10-26，15 用例 / 变异 V1~V8 全红；见 §3 的 O-6 条目）。
    ⇒ 上面那行「⏳ 待做」是**旧版排期残留，已订正**；O-13 归因的「必须先落 O-6」前置条件已满足。

📌 **下面这张 O-7~O-15 依赖图是 2026-10-26 的排期草稿，现已是历史**：
O-7 / O-8 / O-9 / O-10 / O-11 / O-12 / O-13 / O-14 / O-15 **全部已落**（见 §3 各自的 `[x]` 块）。
保留它只为记录「当时为什么这样排」，⛔ **别照着它排新期**。

O-7 导入闸门 ──┐
O-8 版本/审核 ──┴── **同一层存储（草稿态/版本态）** ⇒ 同期做能省一半；O-7 先行（它自带存储形状决策）
O-9 维度/度量 ──── 与 O-7 **部分重叠**（都碰 `column_annotations` 的列位与体检规则）⇒ 放同批
O-10 便宜项 ────── 无依赖、可随时插队（#1 是 O-7 的子集，先修不冲突）

O-11 召回埋点 ──→ O-12 自修复开关（无强依赖，但同一天做完更省回归）
             └──→ O-13 归因 ── 🔴 **必须先落 O-6**（降级态不能被归成"召回漏表"）
                        └── 与 O-10#4 **同一件事**，合并做，⛔ 别改两遍评估页
O-14 提示词约束 ── 独立，但**必须走 P1-2 灰度 + 重跑评估**；⛔ 直接改 builtin = 全体缓存失效
O-15 断路器 ────── 独立；🔴 **O-12 的开关 ≠ 熔断**，不加这条「可熔断」永远不满足

BR 批（看板/报告两条出口）—— ✅ **BR-1 / BR-2 / BR-3 / BR-4 / BR-5 / BR-6 / BR-7 全部已落（2026-10-29，未提交）**
BR-1 取数补身份 ── ✅ 落在 `curated_exec::run_sql/run_card`
BR-2 草稿件止损 ── ✅ `board.html`（`_NO_CALC` 硬闸追加在模板替换之后）
BR-3 正式出口 ──── ✅ `POST /reports/from-board`（逐卡以本人身份重算）
BR-4 方案界面 ──── ✅ 向导全链（批 3~7 + 批 E 四步 + R4 并入右栏）
BR-5 产物分发 ──── ✅ 附件 / 三桶送达 / 下载端点 / 授权表
BR-7 报告屏重构 ── ✅ 主从两栏 + 四 tab + 向导并右栏
⇒ ✅ **BR-6 ①② 也已落（上期对比 / 日报改投正式报告附件）⇒ BR 批到此闭合**，⛔ 别再照这张依赖图排期
⚠️ 唯一的**升级动作**：既有部署要去「设置 › 定时邮件推送」补选看板 + 日报模板，否则日报不发（fail-closed，会通知管理员）
```

---

### [x] F-10 全局 UI 批 1 · 七屏页面壳归一 —— **已落（2026-11-07，提交 `9e945ba4` / tag `v0.203.0`；⚠️ 未目验 ⇒ #435）**

- **标题 / 说明收成共用壳**：`agent.css` 新增 `.page-title` / `.page-intro`；任务 / 文件 / 统计 / 技能管理 / 效果评估 五屏挂 class，删掉 5 条按屏复制的 `h2` / `>p` 规则（下边距原已漂成 14 / 16 两档）。
  ⚠️ 外部工具 / 可用能力 / 报告**保留各自 h2 规则**：它们带 `display:flex`（标题行右槽）或衬线体，不是纯字号规则。
- **整句解释灰字归一 12px**：`.stv-dim,.skv-dim,.ev-dim,.ext-dim` 并成一条（三屏原继承 13px）；`.tk-dim` / `.tk-meta` **仍 11px**（行内元数据档 —— 报告屏大量 `11px` 覆盖，抬档会连带动原型那屏）。
- **技能管理**去掉「或把 zip 直接拖到这张卡上」的行内 `font-size:11px`。
- 装置：`agentstats_struct_check` 的 SKIN 锚点保持 `.stv-dim`；h2 跨屏判据改判 `.page-title` + 剩余三条 h2 规则（`>= 5` → `>= 3`）；说明段判据改判 `.page-intro`；`skillsupload_struct_check` 的 h2 正则放宽到带属性、N22 锚点跟随。
- 验证：`run_all` **27 份 / 1937 条**全绿（build 前后各一次）；`agentstats` 42 条 / `skillsupload` 43 条 preflight 全唯一；S14 / N22 如期红；`test_agent_css_scale.py` **22 passed**。
- ~~⚠️ 批 2~4 未做~~ ✅ 批 2~4 已落（同日，见下三节）。

### [x] F-11 全局 UI 批 2 · 卡面与列表容器归一 —— **已落（2026-11-07，提交 `9e945ba4` / tag `v0.203.0`；⚠️ 未目验 ⇒ #436）**

- 新增**四类并列**的共用卡面：`.ext-card,.stv-card,.skv-card,.ev-card{border-radius:var(--radius);padding:14px 18px;border:…color-mix…}`；各屏只留底色 / 外边距 / 阴影 / 过渡。
  🔴 `.stv-card` 的半透明玻璃底**保留** —— 它背后是 `.main` 的氛围光晕，不透明底会切一条硬缝（原注释已写死这条理由）。
- `.ev-pick` / `.ev-run` 圆角 `--radius-xs` → `--radius-sm`（与 `.stv-rows` 同档）；药丸/角标那类小件仍 `xs`。
- 验证：`run_all` 27 份 / 1937 条全绿；`test_agent_css_scale.py` 22 passed。
- ~~⚠️ 批 3~4 未做~~ ✅ 批 3~4 已落（同日，见下两节）。

### [x] F-12 全局 UI 批 3 · 异步动作的在途反馈 —— **已落（2026-11-07，提交 `9e945ba4` / tag `v0.203.0`；⚠️ 未目验 ⇒ #437）**

- **任务屏「刷新」**：旧写法 `@click="load(true)"` 走静默那条（不置 `state`、按钮不置灰）⇒ 请求回来之前**界面一字不变**。新增 `refreshing` + `refreshNow()`：转圈 + 「刷新中…」+ 置灰；轮询仍静默。
- **效果评估「停止」**：新增 `stopping`（存 id 串），在途显示「停止中…」+ 置灰；`finally` 复位。
- **主动作位置**：清点七屏后**没有需要搬的** —— 外部工具/报告本来就在标题行右槽；上传在卡内、发起回放在块内是好位置。⛔ 别为了"统一"把它们从上下文里拔出来。
- 明确没加：文件屏删除 / 技能卸载（两击武装的首次点击已经有文案变化）。
- ⚠️ **装置债**：这两处**没有结构判据**，删了不会红 ⇒ 批 4 补。✅ 已补：`page_shell_check.js` Ⓟ14~Ⓟ21（变异 P9~P13）。

### [x] F-13 全局 UI 批 4 · 装置与深色 + 键盘可达 —— **已落（2026-11-07，提交 `9e945ba4` / tag `v0.203.0`；⚠️ 未目验 ⇒ #438）**

- **新检查 `checks/page_shell_check.js`**（27 条断言 / 17 条变异）：页面壳（五屏 h2 + `.page-intro`、两条共用规则各只一条、无按屏 `.*-view h2` / `>p`）、两档灰字（12px 整句 / 11px 元数据，含报告屏 `.rpt-row .tk-dim` 覆盖仍在）、共用卡面（四类并列、各屏不再声明圆角/内边距/描边、`.stv-card` 玻璃底保留）、批 3 的两处在途反馈、键盘可达、产物闸（`page-title` / 刷新中… / 停止中… 真进了 dist）、深色纪律（九条共用规则 0 个写死 hex）。
  🔴 模板判据走 `@vue/compiler-sfc` AST（`<h2>` 也出现在注释里，正则会把注释当结构）。
- **键盘可达**：文件屏 `.fl-main`、可用能力屏 `.tv-row` 补 `role="button"` + `tabindex="0"` + `@keydown.enter`；焦点环 `.fl-main:focus-visible,.tv-row:focus-visible{outline:2px solid var(--c-accent);outline-offset:-2px}`（形状照报告屏 `.rpt-tr`）。⛔ 不新发明交互约定；`.tv-row` 上"本仓 `tabindex` 是 0 处"的旧注释已过期，同批订正。
- **深色**：只做机器可判的那半（0 写死 hex）；逐屏目视比对仍欠 ⇒ #438。
- 计数四处同步：`run_all.js:8` / `EXPECTED` / `checks/README.md:8` / `ci.yml:97` ⇒ **28 份 / 1964 条**。
- 验证：`run_all` **28 份 / 1964 条**全绿（build 前后各一次）；`page_shell_check` 17 条 preflight 全唯一、P1~P17 逐条如期红；`test_agent_css_scale.py` 22 passed；`npm run build` 已跑、产物另批提交。

---

## 6. 不在这份清单里的东西

- **观感 / 端到端验证债**：memory `pending-browser-verification`，**编号已到 #438**（⛔ 别在这里写死总数——此前的「297 条」是过期快照，真值以该文件为准），按屏分批做，不按条清。
- **真实语音 ASR 零验证**：需要麦克风环境，登记在该 topic。
- **已作废 / 已验条目**：同样在上面的验证债文件里，⛔ 别重新捡起来。
