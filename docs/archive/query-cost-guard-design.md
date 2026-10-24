# 查询成本防护（P0-2）—— 设计与落地

> 状态：**已落地 2026-10-23（未提交）**。落地事实见 `docs/pending-worklist.md` §P0-2。
> 定位：拦住「一条自然语言生成的 `SELECT * FROM 大表` 把数据库打满」，⛔ **不是**查询优化器，
> 也**不是**权限机制（那是 RLS 的事）。

---

## 1. 为什么不是「按行数一刀切」

两个便宜的做法都不成立：

| 做法 | 为什么不行 |
|---|---|
| **只按估算行数** | `SELECT * FROM orders WHERE created_at > '今天' LIMIT 10` 的估算行数同样是全表量级（优化器在 `LIMIT` 之前估算）⇒ 正常查询被拒 |
| **只按有没有 WHERE** | `WHERE 1=1` / `WHERE tenant_id='x'` 一样过；反过来 `ORDER BY id LIMIT 10` 没有 WHERE 却很便宜 |

所以**三条同时成立才拦**：

1. EXPLAIN 计划里有**全表扫描**节点（MySQL `type='ALL'` / PG `Seq Scan` / Oracle `TABLE ACCESS FULL`）；
2. 该节点**估算行数 ≥ 阈值**；
3. 语句**根节点**没有 `WHERE` / `HAVING` / `LIMIT`（`LIMIT` 也算过滤）。

> 「根节点」是有意的：`SELECT * FROM (SELECT id FROM orders WHERE id=1) t` 里子查询的 WHERE
> **不算** —— 外层照样扫全表。装置：`test_execution_error_free_outer_query_with_subquery_filter_is_not_filtered`。

---

## 2. 判定顺序：先便宜后昂贵

`SQLExecutor.execute()` 在 **AST 校验之后、真正执行之前**调 `_cost_guard()`：

```
① 方言支持吗（SQLite / MSSQL / 未知 ⇒ 不做）
② 配置开着吗（租户覆盖 → 平台；阈值 <= 0 视为关）
③ 根节点有过滤吗（纯 AST，不连库）—— 有 ⇒ 直接放行，连 EXPLAIN 都不跑
④ 跑 EXPLAIN，拿计划 → decide()
```

🔴 **③ 在 ④ 之前**是关键：绝大多数查询带 WHERE/LIMIT，它们在**零额外往返**的情况下通过；
EXPLAIN 的开销只落在「本来就可疑」的裸全表扫上。变异 E2 钉住这一点。

## 3. fail-open 是红线，不是偷懒

以下四类一律**放行**并记日志：

| 情形 | 理由 |
|---|---|
| EXPLAIN 失败（权限 / 方言细节 / 连接抖动） | 拿不到证据就不判 —— 误杀一条正常查询比漏拦一条贵得多 |
| 方言不支持 | 同上；SQLite/MSSQL 不在 `SUPPORTED_DIALECTS` |
| 估算行数未知（计划里没有 / 解析不出来） | **未知 ≠ 很大** |
| SQL 解析失败（sqlglot） | 解析不了就不敢断言「它没有过滤」 |

🔴 **fail-open 的失败模式是静默的**：查询照样成功、日志只有一行 warning。所以另配
`query_cost_guard_failopen_total{tenant_id, dialect}` 计数器 —— 它涨起来 = 防护「看着开着、其实没在拦」。

### 3.1 踩过的坑：内部方言名 ≠ sqlglot 方言名

sqlglot 不认 `postgresql`（要 `postgres`）、不认 `mariadb`（要 `mysql`）。
`is_filtered()` 把方言名原样喂给 `sqlglot.parse(read=...)` 时，它会抛 "Unknown dialect"，
**被 fail-open 接住** ⇒ 每一条 PG / MariaDB 查询都被判成「有过滤」⇒ **这两个库上防护从没生效过，而且全绿**。

修复：`query_cost_guard._SQLGLOT_DIALECT = {postgresql→postgres, mariadb→mysql, mssql→tsql}`。
变异 E4 钉住。⚠️ 新加支持方言时**必须同时看这张表**。

---

## 4. 方言适配（`db/explain_plan.py`）

| 方言 | 做法 | 全表扫描判据 | 备注 |
|---|---|---|---|
| MySQL / MariaDB | `EXPLAIN <sql>` | `type == 'ALL'` | 派生表/子查询行没有 `table` ⇒ 跳过 |
| PostgreSQL | `EXPLAIN (FORMAT JSON) <sql>` | 计划树里 `Node Type` 以 `Seq Scan` 结尾 | 驱动差异：asyncpg 给 dict、psycopg 给 `[{"Plan": …}]`，两种都吃 |
| Oracle | `EXPLAIN PLAN SET STATEMENT_ID=… FOR <sql>` + 读 `PLAN_TABLE` | `TABLE ACCESS` + `FULL` | 🔴 **PLAN_TABLE 是共享表** ⇒ 必须带随机 statement_id 并在 `finally` 里删自己的行 |
| SQLite / MSSQL | 不做 | —— | |

EXPLAIN 自身的超时：PG `statement_timeout`、MySQL `max_execution_time`；Oracle 靠连接级 `call_timeout`（已在 `__init__` 注册）。

⚠️ Oracle 账号没有 `PLAN_TABLE` 权限 ⇒ `EXPLAIN PLAN` 直接失败 ⇒ 走 fail-open。日志写的是
「EXPLAIN 失败」而不是「查询有问题」—— 归因别混。

---

## 5. 配置

平台默认（`config.py`，已进 `.env.example`）：

| 键 | 默认 | 说明 |
|---|---|---|
| `QUERY_COST_GUARD_ENABLED` | `true` | |
| `QUERY_COST_GUARD_MAX_SCAN_ROWS` | `5_000_000` | `0` / 负数 = **关**（不是「每条都拦」） |
| `QUERY_COST_GUARD_EXPLAIN_TIMEOUT_MS` | `2000` | 防护的防护 |
| `QUERY_COST_GUARD_WHITELIST` | 空 | 逗号分隔；裸名或 `库.表`，大小写不敏感 |

**租户覆盖**：`Tenant.config["query_cost_guard"]`，可写 `enabled` / `max_scan_rows` / `whitelist`。

- 🔴 **缺键回落平台值**，⛔ 不是回落「关」—— 少写一个键就静默关掉防护是最危险的默认（变异 Q4）。
- 🔴 **白名单是并集**：平台值为下限，租户只能**加**。否则租户把表全加进去等于关掉防护，而界面还显示「开着」。

---

## 6. 出口：审计 + 指标 + 文案

| 面 | 落点 | 形态 |
|---|---|---|
| 执行结果 | `ExecuteResult.error` / `.cost_guard` | `"COST_GUARD_FULL_SCAN: <中文原因>"` / `{code, table, estimated_rows, threshold}` |
| 用户看到的文案 | `error_i18n.ERROR_PATTERNS` | `查询已被成本防护拦截：<原因>`（只剥机器码，⛔ 不重写原因 —— 原因只有 `decide()` 一份） |
| 审计 | `pipeline._audit_detail()` | 被拦时升级 JSON `{question, blocked, table, estimated_rows, threshold, tables, sql_hash}`；🔴 **只存 SQL 哈希，不落原文** |
| 指标 | `utils/query_cost_guard_metrics.py` | `query_cost_guard_blocked_total{tenant_id, table}` / `query_cost_guard_failopen_total{tenant_id, dialect}` |
| 操作日志弹层 | `app.js::detailText()` | `成本防护已拦截：表 orders · 预计 10,000,000 行（阈值 5,000,000）` |

⚠️ 指标**不设独立开关**：多一个键就多一处升级时 `.env` 漂移的机会（见 `deploy-env-key-upgrade-drift`）。

---

## 7. 已知边界（**没做，别当成已做**）

1. **`/schema/preview` 不受防护**：采样 SQL 在 connector 内部拼，不走 `SQLExecutor.execute()`。
   与 RLS 同一个缺口。采样是小 LIMIT，实际风险低，但**口径上要说清楚**。
2. **RLS 与成本防护的耦合**：管线先注入 RLS 谓词，再交给执行器；注入的 `WHERE` 会让
   `is_filtered()` 判成「有过滤」⇒ **开了 RLS 的数据源上，成本防护对那些被注入的查询不生效**。
   多数情况下 RLS 谓词可走索引，可以接受；但这是**静默**的，所以写在这里。
3. **租户覆盖没有界面**：只能改 `Tenant.config`（与 RLS 同批，走配置面）。
4. **大盘「拒绝量」**：计数器已就绪，接线在 P1-4（运维大盘）。

---

## 8. 装置

| 文件 | 条数 | 覆盖 |
|---|---|---|
| `tests/test_query_cost_guard.py` | 26 | 白名单 / 配置解析 / 过滤判据 / 方言名翻译 / `decide()` 全分支（变异 Q1–Q6） |
| `tests/test_cost_guard_executor.py` | 15 | EXPLAIN 方言解析 / 拦截后不执行 / 过滤不跑 EXPLAIN / fail-open / 指标 / 文案（变异 E1–E5） |
| `tests/test_audit_sensitive_hits.py` | 14 | 审计 detail 三个出口（含 P0-2 拦截），只存哈希（变异 H1–H6） |

运行：`.venv/bin/python -m pytest <file> --no-cov -p no:cacheprovider`；
变异：`.venv/bin/python scripts/mutate.py <file>`。

---

## 9. 运维

- 上线后先看 `query_cost_guard_failopen_total` 是否为 0。**不为 0 也不算故障**，
  但要能解释：是权限、方言细节，还是别的。持续上涨 = 防护实际没在起作用。
- 若正常业务被拦：先确认语句是不是**根节点**没有 WHERE/LIMIT；确需全量导出时加白名单
  （平台级 `QUERY_COST_GUARD_WHITELIST` 或租户覆盖），⛔ 不要抬全局阈值。
