# 实体关系检索 P0 落地清单

> 上游设计：`docs/entity-relation-retrieval-design.md` v0.3（**范式已拍板**：模型逐步写 SQL、程序逐步校验、
> 执行图 + 结果图谱双图、可核实不承诺可复现）。本文只做一件事：把 P0 **拆成可写的形状**，
> 含每个闸门要调哪个**已存在的函数**。⛔ 本文档不动任何代码。
> 字段/行号均为 2026-11-15 对 `main`（`c1cf51c7`）实测；动手前请 `grep -n` 复核一次。

---

## 0. P0 的范围

| 做 | 不做 |
|---|---|
| 节点/边词汇表（代码内声明，只约束「怎么画」） | 词表管理界面（P1） |
| step 契约 + 校验顺序（复用 NL2SQL 闸门） | 预写 SQL 模板 / 边目录（v0.2，**已否决**） |
| 取数循环（模型写 SQL → 校验 → 执行 → 收图） | 子智能体 / 流程编排 |
| 执行图 + 结果图谱两张图的**后端数据结构 + 最小前端** | 图谱快照保存（**已拍板不做**） |
| 4 个平台配置键（热生效） | 结果缓存重放（**刻意不做**） |
| SSE 事件 + 审计 | 入口最终归属（数据地图 tab vs 独立屏，P1 定） |

**P0 的验收句**：给 `13600010001`，能出「人—号码—账户—案件」的图，**每个节点/边点开都能看到
它来自第几步、哪条 SQL、哪几行**；把模型 SQL 改成越权/幻觉/非只读，**该步被拒且留在执行图上带原因**。

---

## 1. 文件落点

### 1.1 新建

| 文件 | 职责 | 规模估计 |
|---|---|---|
| `src/octoever/entity_graph/__init__.py` | 导出 runner / vocab / graph | 10 行 |
| `src/octoever/entity_graph/vocab.py` | 节点 8 种 + 边 15 种 + `custom`；纯数据 + 3 个校验函数 | ~220 行 |
| `src/octoever/entity_graph/step.py` | step 契约解析 + 形状校验 + 错误码 | ~180 行 |
| `src/octoever/entity_graph/gates.py` | 逐闸调用（本文 §3 的落点），**只做编排，不复制校验逻辑** | ~200 行 |
| `src/octoever/entity_graph/graph.py` | 结果图合并/去重/上限/`unresolved` | ~180 行 |
| `src/octoever/entity_graph/exec_graph.py` | 执行图节点与 `@stepN` 依赖边 | ~120 行 |
| `src/octoever/entity_graph/prompt.py` | 系统提示词分块（词汇表精简版 + 契约 + 当前图摘要） | ~150 行 |
| `src/octoever/entity_graph/runner.py` | 循环主控（步数/深度/时间/取消）+ SSE 产出 | ~320 行 |
| `src/octoever/api/routes_entity_graph.py` | `POST /api/v1/entity-graph/query` + 配置读取 | ~140 行 |
| `frontend-agent/src/views/GraphView.vue` | 左：执行图（步骤时间线）；右：结果图谱 + 详情抽屉 | ~450 行 |

### 1.2 必改（每处都要同批改测试）

| 文件 | 改什么 |
|---|---|
| `src/octoever/api/routes.py` | 注册 `routes_entity_graph.router`（在现有 router 列表末尾追加） |
| `src/octoever/config.py` | 4 个 `entity_graph_*` 字段（§6） |
| `src/octoever/settings_registry.py` | 4 条 `SettingSpec`（`group="query"`） |
| `frontend-agent/src/App.vue` | 导航项 `graph`（**模块门 = `moduleOn`**，与「可用能力」同级） |
| `frontend-agent/src/stores/app.js` | `view` 状态允许值 + 请求封装 |
| `frontend-agent/src/styles/agent.css` | 两栏布局 / 七档状态灯 / 边线型（§7 外观层） |

---

## 2. 词汇表（`vocab.py`）

### 2.1 节点 8 种（与设计稿 §5.1 一致）

```python
@dataclass(frozen=True)
class NodeType:
    key: str            # "phone"
    label: str          # "手机号"
    color: str          # 图例唯一真值
    id_prefix: str      # "phone:"
    id_normalizer: str  # "phone" | "raw"
```

| key | 中文名 | id 形如 | 归一 |
|---|---|---|---|
| `suspect` | 嫌疑人 | `suspect:<id>` | raw |
| `victim` | 受害人 | `victim:<id>` | raw |
| `phone` | 手机号 | `phone:<号码>` | 去空格、`+86`、横线、括号 |
| `account` | 账户 | `account:<账号>` | 去空格 |
| `card` | 银行卡 | `card:<卡号>` | 去空格 |
| `case` | 案件 | `case:<id>` | raw |
| `device` | 设备 | `device:<imei>` | 去空格 |
| `police` | 民警 | `police:<id>` | raw |

🔴 **id 前缀不可省**：三张业务表都是自增整数，裸 id 会撞号。
🔴 归一函数只做**字符级**处理，⛔ 不做「模糊匹配」（`13600010001` 与 `+8613600010001` 归一后必须逐字相等）。
⚠️ `card` / `device` 在库内是脱敏值 ⇒ 节点 `label` 用库内值，⛔ 前端不尝试还原。

### 2.2 边 14 种 + `custom`（合计 15 行）

```python
@dataclass(frozen=True)
class EdgeKind:
    key: str                 # "calls"
    label: str               # "通话"
    sources: frozenset[str]  # {"phone"}
    targets: frozenset[str]  # {"phone"}
    directed: bool
    attrs: dict[str, str]    # {"cnt": "sum", "dur": "sum", "first_t": "min", "last_t": "max"}
    advances_depth: bool     # False ⇒ 不消耗实体跳数
    color: str
```

| kind | 中文名 | 源 → 目标 | 方向 | 属性（聚合） | 增深度 |
|---|---|---|---|---|---|
| `holds_phone` | 持有号码 | `suspect`/`victim` → `phone` | 有向 | — | ✅ |
| `calls` | 通话 | `phone` → `phone` | 双向 | `cnt`(sum) `dur`(sum) `first_t`(min) `last_t`(max) | ✅ |
| `owns_account` | 持有账户 | `suspect` → `account` | 有向 | `in_amt`(sum) `out_amt`(sum) | ✅ |
| `binds_phone` | 账户绑定手机 | `account` → `phone` | 有向 | — | ❌ |
| `account_card` | 账户的银行卡 | `account` → `card` | 有向 | — | ✅ |
| `transfers` | 转账 | `account` → `account` | 有向 | `amt`(sum) `cnt`(sum) `first_t`(min) `last_t`(max) | ✅ |
| `involved_case` | 涉案 | `suspect`/`victim`/`account`/`device` → `case` | 有向 | — | ✅ |
| `same_case` | 同案关系 | `suspect` → `suspect` | 无向 | `confidence`(max) | ✅ |
| `reports` | 报案 | `victim` → `case` | 有向 | — | ✅ |
| `frozen` | 冻结 | `account`/`card` → `case` | 有向 | `amt`(sum) `last_t`(max) | ✅ |
| `uses_device` | 使用设备 | `suspect` → `device` | 有向 | — | ✅ |
| `shares_account` | 共用账户 | `suspect`/`account` ↔ 同 | 无向 | `cnt`(sum) `cases`(sum) | ✅ |
| `shares_phone` | 共用号码 | `suspect`/`victim` ↔ 同 | 无向 | `cnt`(sum) | ✅ |
| `shares_device` | 共用设备 | `suspect` ↔ `suspect` | 无向 | `cnt`(sum) | ✅ |
| `custom` | 自定义关系 | 任意 → 任意 | 模型声明 | 模型声明（仅数值可聚合） | 由模型声明 |

**三个必写的纯函数**（`vocab.py`，无 IO、可单测）：

| 函数 | 行为 |
|---|---|
| `node_type(key)` | 未知 ⇒ `None`（⛔ 抛异常给调用方决定状态） |
| `edge_kind(key)` | 未知 ⇒ `None`；`custom` 返回 `CUSTOM` |
| `check_edge(kind, src_type, tgt_type)` | 校验端点类型；`custom` 恒通过（仍需两端节点类型合法） |

🔴 **词表外 kind 的处置是「拒绝该步」不是「降级成 custom」**：降级会让模型把任意关系都叫
`custom`，图例与统计立刻失效。
🔴 `custom` 边：图上虚线 + 角标、**单独计数**、不进标准图例；单次建议 ≤20（超了记 `truncated`）。

---

## 3. 闸门与顺序（`gates.py`）

**顺序不可调换**（换一处就有一类静默失效，下面每条都写明原因）。

> 🔴 **参数怎么落地（实测订正）**：`SQLExecutor.execute` **没有 `params` 形参**
> （`db/executor.py:340`，`_build_statement` 只做 `text(sql)`），成本闸的 EXPLAIN 也是拿同一份
> SQL 去跑 ⇒ P0 **不做驱动层 `?` 绑定**，改为：`step.sql` 保留 `:name` 模板，执行前用
> **sqlglot 把 `Placeholder` 换成字面量**（`exp.convert`，自动处理引号转义与数字类型），
> 得到 `sql_bound` 再走闸门 1~5；两份都进审计与 `step_sql` 事件。
> ⇒ 校验（表/列/成本）一律对 **`sql_bound`** 做；`step.sql` 只用于展示与核对
> 「模型到底想查什么」。⛔ 不做「字符串拼接」式替换。

| # | 闸门 | 复用符号（`文件:行`） | 失败 ⇒ 状态 | 为什么必须在这一位 |
|---|---|---|---|---|
| 0 | step 形状 | 新写 `step.parse()` | `denied` `bad_shape` | 不碰库、不调模型，最便宜 |
| 1 | 单语句 + 只读 AST | `SQLValidator.validate_syntax`（`validator/sql_validator.py:62`） | `denied` `not_select` | 先于任何 schema 判断；放行 **CTE / 子查询 / UNION**，拒绝多语句与 DML/DDL |
| 2 | 表/列白名单 + 造列 + 聚合闸门 | `SQLValidator.validate(sql, table_names, schema_columns, unknown_tables, column_roles)`（`:260`） | `denied` `unknown_table` / `unknown_column` / `bad_aggregate` | 白名单本身必须来自 ACL 裁过的 `TableInfo`（§3.1） |
| 3 | （并入闸 2）显式提到隐藏列 | 白名单本身已裁过 | `denied` `unknown_column` | 回报「不存在」是**有意**的：⛔ 回「此列被隐藏」等于确认它存在。出口检查在闸 6 |
| 4 | 行级权限 | `apply_rls(...)`（`utils/rls_policy.py:427`） | `blocked` ⇒ `denied` `rls`（`code` 照抄） | **必须在执行前**；`blocked` 时**不执行**，与 NL2SQL 403 同口径 |
| 5 | 执行 + 成本闸 | `SQLExecutor.execute(sql_exec, allow_dml=False, max_rows=500, tenant_id=tid, guard_sql=<闸 1 的原文>)`（`db/executor.py:340`，成本闸 `_cost_guard` `:441`） | `denied` `cost` / `failed` `exec` | 🔴🔴 `guard_sql` 必须是 **RLS 注入前**的那份（`pipeline.py:1462` 同写法）——两份合并 ⇒ 成本闸恒放行 |
| 6 | 出口裁列 + 映射列检查 | `hidden_columns_any_table`（`column_acl.py:364`）+ `trim_columns`（`:428`） | 有列被裁仍 `ok`（记 `trimmed_count`）；**映射列**被裁 ⇒ `denied` `acl_column`（⛔ 不回列名） | 这是 `SELECT *` 才有的漏洞面，闸 2 看不出来；**裁剪必须同步裁样例** |
| 7 | 熔断记账 | `nl2sql_breaker.allow/mark_failure/mark_success`（`api/nl2sql_breaker.py:78/111/150`） | 已开 ⇒ `denied` `breaker_open` | 🔴 **复用现有两条腿**，⛔ 不新增 leg |
| 8 | 审计 | `audit(user, action, detail, ip)`（`utils/audit_log.py:609`） | 无 | 每条 SQL 原文 + 行数 + 被拒原因，**强制** |

🔴 **落地实测三条（P0-2）**：

1. **多语句必须在绑定阶段就数**：`sqlglot.parse_one` 会**静默丢掉第二条**
   （`SELECT 1; DELETE …` 绑完只剩 `SELECT 1`，后面所有闸门看到的已不是原文）。
   ⇒ `bind_sql` 改用 `sqlglot.parse` 全量、过滤 `Semicolon` 后**必须恰好 1 条**，否则 `not_select`。
   实测 `SELECT 1;` 与 `SELECT 1; -- 注释` 都正确算 1 条（`Semicolon` 节点已滤掉）。
2. **`apply_rls` 自身异常 ⇒ 拒绝，⛔ 放行**：那是「行级权限接缝坏了」，
   放行等于无保护执行。码 `rls_error`。
3. **成本闸拦截不计熔断失败**：`nl2sql_breaker` 的口径是「只记第三方/数据库异常」，
   被成本闸拦下的查询不是数据库坏了。执行成功 `mark_success`，执行报错且非成本闸才 `mark_failure`。

### 3.1 白名单从哪来（照抄 `pipeline.py:1240-1300`）

```python
from ..api.deps import get_validator, get_schema_retriever
from ..utils.column_acl import filter_table_info
from ..validator.column_roles import build_role_map, apply_overrides

validator = get_validator(dialect=...)
for t in connector.get_all_tables_info(use_cache=True):      # db/connector.py:295
    visible, _ = filter_table_info(t, tenant_id=..., role=..., datasource_id=..., db_name=...)
    if visible is None: continue
    table_names.add(visible.qualified_name)
    schema_columns[visible.qualified_name.lower()] = {c["name"].lower() for c in visible.columns}
```

- `unknown_tables`（内省失败的表）⇒ **未知 ≠ 不存在**（O-6）：涉及它们的表/列判断**一律不报**。
- 整段 schema 读取失败 ⇒ **白名单清空**、记 `degraded.reason`，⛔ 保留半份白名单。
- 列角色只从 `_visible` 建（`build_role_map([visible])`）——从原表建 ⇒ 隐藏列在聚合闸门里「复活」。

### 3.2 UNION / CTE

- 放行；UNION **每个分支**都要过表/列检查。这一点**已由 `validate_tables` / `validate_columns` 的
  AST 遍历覆盖**（UNION 误报已修，见 `nl2sql-column-hallucination-guards`）⇒ P0 不新写遍历。
- 验收里必须有**一条正向 UNION 用例**与**一条「只有一个分支出错」的用例**（后者必须整步拒绝）。

### 3.3 自修复（`_repair_and_fix` 是否接入）

`pipeline._repair_and_fix`（`api/pipeline.py:212`）**绑定 NL2SQL 生成器上下文**（`gen_result` / `_bm_repair` /
schema prompt）。硬接会把两条链耦死，且它的失败计数会污染 NL2SQL 的统计。

**P0 采用**：把闸门错误**逐字回给模型**（`step_verdict` 事件 + 下一轮提示词），由模型**重写该步**；
步数上限天然兜住。**不调用** `_repair_and_fix`、不读 `settings.sql_fix_*`。
📌 P1 若要复用 O-12，先把该函数抽成不依赖生成器的纯函数，再两处共用——写进待办，P0 不做。

---

## 4. step 契约（`step.py`）

### 4.1 形状

```json
{
  "purpose": "从种子号码找通话对象",
  "sql": "SELECT callee_phone AS peer, COUNT(*) AS cnt FROM case_call_record WHERE caller_phone = :seed GROUP BY callee_phone",
  "params": {"seed": "13600010001"},
  "produces": {
    "nodes": [
      {"type": "phone", "id_col": "peer", "label_col": "peer"}
    ],
    "edges": [
      {"kind": "calls",
       "source": {"ref": "node", "id": "phone:13600010001"},
       "target": {"type": "phone", "id_col": "peer"},
       "attrs": ["cnt"]}
    ]
  },
  "advances_depth": 1
}
```

**结束消息**（P0-3 补：模型自报结束，否则 `termination.reason` 只可能落在预算上）：

```json
{"finished": true, "summary": "共发现 3 个嫌疑人、2 个共用号码"}
```

🔴 结束消息**只允许**这两个键；夹带 `sql`/`produces` ⇒ `bad_finish`（当作坏输出重来）。
处理顺序：先判 `finished`，再判 step —— 所以 `finished` 与五个 step 键**不可混写**。
`parse_step` 本身**不认识**结束消息（它只收 step），结束判定在 `runner.py`。

### 4.2 校验规则（每条都有对应错误码）

| 规则 | 错误码 |
|---|---|
| 顶层只有这 5 个键（多余键 ⇒ 拒绝，防模型塞 `limit`/`explain`） | `bad_shape` |
| `sql` 非空、单语句、只读 | `bad_shape` / `not_select` |
| `params` 只能是标量字典；`sql` 里 `:name` 必须与键集合相等（多/少都拒） | `bad_params` |
| `produces.nodes[]`：`type` 在词表、`id_col` 在结果列里 | `bad_produces` |
| `produces.edges[].kind` 在词表；端点 `source.ref=="node"` 时 **id 必须已存在**（本步或历史步） | `bad_kind` / `bad_endpoint` |
| `edges[].attrs` 必须是该 kind 声明的属性子集 | `bad_attrs` |
| `advances_depth` ∈ {0,1} 且 ≤ 剩余深度 | `depth_exhausted` |
| 结果列必须**包含** `produces` 引用的全部列（`id_col`/`label_col`/`attrs`） | `missing_output_col` |
| `produces` 为空 ⇒ 合法（纯计数步，只进执行图） | — |

🔴 **`produces` 是模型声明的映射，程序只校验列存在，⛔ 不猜**：未声明映射的结果表**不进结果图**
（否则等于程序替模型编关系）。
🔴 `source.ref=="node"` 的 id 必须**已存在**——这是「边只在两端存在时下发」的**写入侧**保证，
⛔ 不要留到前端过滤。

---

## 5. 合并规则（`graph.py`）

### 5.1 节点

- 键 = `f"{type}:{normalized_id}"`；同键 ⇒ 合并，`provenance` **追加** `{step_id, sql, row_ref}`；
- `label` 取**首个非空**（后到的不同 label 记进 `label_conflicts`，不覆盖）；
- 上限 **200**；超限 ⇒ `truncated {why:"nodes"}`，**丢弃的新节点计数进 `dropped_nodes`**（⛔ 静默）。

### 5.2 边

- 键：有向 = `(kind, source, target)`；无向 = `(kind, *sorted((source, target)))`；
- 合并时属性按 `EdgeKind.attrs` 声明的聚合方式逐属性合并：
  `sum` 相加、`max`/`min` 取极值；**未声明聚合的属性** ⇒ 取首个非空，冲突记 `attr_conflicts`；
- 两端节点**必须都已存在**才画；否则进 `unresolved[]`（含 kind/两端 id/来源 step），
  **不画、不计数**；
- `custom` 边**单独集合**：`custom_edges[]`，不进 `edges[]` 的计数，界面提示「本次 N 条自定义关系」；
- 上限 **500**（含 custom）；超限 `truncated {why:"edges"}` + `dropped_edges`。

### 5.3 计数口径（写进响应，供界面直接显示）

```json
{"nodes": 37, "edges": 52, "custom_edges": 3, "unresolved": 2,
 "truncated": {"nodes": false, "edges": true, "why": ["edges"]}}
```

🔴 计数 = **实际画出的**（已合并、已丢弃悬挂、已截断后的）。⛔ 别把 `produces` 声明的数量当计数。

---

## 6. 平台配置键（4 个，热生效）

| 键 | 默认 | 上限/范围 | 语义 |
|---|---|---|---|
| `entity_graph_default_depth` | 2 | 1~`max_depth` | 每次请求未指定时的实体跳数 |
| `entity_graph_max_depth` | 5 | 1~5 | 平台允许的最大跳数 |
| `entity_graph_default_steps` | 8 | 1~`max_steps` | 未指定时的步数预算 |
| `entity_graph_max_steps` | 20 | 1~20 | 平台允许的最大步数 |

落法（照既有注册表）：

1. `config.py`：4 个 `int` 字段，**每个都写注释说明「为什么默认是这个数」**；
2. `settings_registry.py`：4 条 `SettingSpec(group="query", ...)`，**每条必带 `desc`**
   （`tests/test_settings_registry.py` 会红）；热生效 ⇒ 自动进 `_HOT`，标量且无凭据 ⇒ 自动可写；
3. 界面**无需改前端**：`admin/platform_config_routes.get_platform_settings`
   （`admin/platform_config_routes.py:94`）按 `Settings.model_fields` + `build_registry` **自动列出**；
4. 请求体可带 `depth`/`steps`，**必须夹到** `[1, max_*]`；超上限 ⇒ 收敛并回 `clamped:true`
   （⛔ 静默拒绝、⛔ 报错）。

🔴 `default > max` 时**以 max 为准**并记告警（在 `platform_config_routes` 的 `invalid_reasons` 之外
另加一条校验，或做成前端不可提交的组合——P0 取前者，成本低）。
🔴 配置改了**不需要重启**；但 `.py` 改动本身仍需重启 :8000（本仓常驻规则）。

---

## 7. 执行图、状态机与 SSE

### 7.1 七档状态（互斥，⛔ 不可合并）

| 状态 | 含义 | 触发 |
|---|---|---|
| `queued` | 已下发计划、未执行 | 循环刚排上 |
| `running` | 执行中 | 开始闸门 |
| `ok` | 成功且有行、无截断、无悬挂 | — |
| `empty` | 成功但 **0 行** | `row_count == 0` |
| `failed` | 数据库报错 / 超时 | `ExecuteResult.success == False` |
| `denied` | 被某道闸拒绝 | §3 的 `denied.*` |
| `truncated` | 有行但被截断 | `ExecuteResult.truncated == True` 或图超限 |

🔴 `empty ≠ failed ≠ denied`：界面文案**三档不同**（「没有数据」/「执行失败」/「被安全策略拒绝」）。
🔴 被拒的步骤**留在执行图上**，点开有 `reason` + `gate` + `code`。

### 7.2 SSE 事件（`POST /api/v1/entity-graph/query`）

沿用 `_shared.sse_response`（`api/_shared.py:85`）：

| 事件 | 载荷要点 |
|---|---|
| `query_started` | `request_id, depth, steps, clamped{depth,steps}, scope{tables,degraded,seeds}` |
| `step_started` | `step_id, purpose, budget{steps_left, depth_left}` |
| `step_sql` | `step_id, sql, params`（**参数原样**，仅审计与展示） |
| `step_verdict` | `step_id, gate, code, message, hints[]`（被拒/失败时） |
| `step_result` | `step_id, state, row_count, elapsed_ms, llm_ms, trimmed_count, columns[], rows[]≤20, rls, cost_guard, degraded` |
| `graph_delta` | `added_nodes[], merged_nodes[], added_edges[], merged_edges[], pending_edges[], dropped_edges[]`（**增量**，前端不重算） |
| `done` | `termination{reason,message}, summary, stats{nodes,edges,custom_edges,unresolved,steps_used,elapsed_ms}, truncated, graph{}, steps[]` |

P0-3 实机落地改了三处（以本节为准）：

1. 🔴 **被拒/坏输出的步也发 `step_result`**（`state=denied`）—— 前端时间线按 `step_result`
   建行，只发 `step_verdict` 会让这一步在界面上**消失**，而它已消耗步数与模型调用。
2. 🔴 **只发 `trimmed_count`，不发被裁列名**（列名本身泄露被保护字段）；`exec_sql`
   含 RLS 注入的谓词值 ⇒ 同样不下发。`done` 里带整张图与全部步骤，晚连上的客户端也能补齐。
3. `scope` 里**不编造**案件数（没有那个查询就写 `tables/degraded/seeds`）。

🔴 一次流**恰好一个 `done`**（照 agent 的终止契约），且 `termination.reason` 必须区分
`complete / depth / steps / nodes / time / model_error / cancelled`——⛔ 一律写 `depth`。
🔴 `step_sql` 里的 SQL 是**模型原文**（RLS 注入前）；执行版另在 `step_result` 里给
`exec_sql_redacted`（⛔ 不回注入的谓词值，防越权信息经谓词反推）。

### 7.3 前端最小面

- 左栏：步骤时间线（序号、purpose、状态灯、耗时、行数）；点开 = 抽屉（SQL 原文 / 参数 / 闸门记录 / 前 20 行）。
- 右栏：结果图谱（节点按类型着色；边按 kind 线型/颜色；`custom` 虚线 + 角标）+ 图例。
- 选中 step ⇒ 该步产出的节点/边**高亮**；反向点节点 ⇒ 高亮其来源步骤（双向，P0 必须做）。
- **空态三档文案**（无数据/失败/被拒）+ 被拒步骤带原因（不隐藏）。
- 外观层与判据**同批加**：卡底 ≠ 屏面底；七档状态灯两档可辨；深色模式走 token。

---

## 8. 判据（P0 验收）

按「结果是否决」排序：

| # | 判据 | 反例（必须红） |
|---|---|---|
| K1 | **可核实**：随机点 3 个节点/边，`provenance.step_id` → 执行图有该步 → 该步 SQL 在库里跑得出同一行 | 返回图但没有 provenance |
| K2 | **越权拒绝**：手工把 SQL 改成 `SELECT * FROM sys_user`（列 ACL 隐藏列）⇒ `denied.acl_column`，未执行 | 执行成功再裁列 |
| K3 | **RLS 生效**：给一条辖区规则，聚合数**变小**，且 `scope.rls > 0` | 只裁明细不裁聚合 |
| K4 | **四态可分**：造 `empty`/`failed`/`denied`/`truncated` 各一例，响应状态互不相同 | 把 empty 写成 failed |
| K5 | **词表外 kind 拒绝**：`kind:"spouse"` ⇒ 该步 `denied.bad_kind` + 回传可选清单 | 自动降级 custom |
| K6 | **端点类型校验**：`case → case` 标 `calls` ⇒ 拒绝 | 画出来 |
| K7 | **合并**：同端点同 kind 两步命中 ⇒ 1 条边、属性相加；节点 1 个、provenance 2 条 | 画两条边 |
| K8 | **悬挂不画**：边指向未出现节点 ⇒ `unresolved` 且计数不含它 | 画半条边 |
| K9 | **深度/步数**：`max_depth`/`max_steps` 改平台配置**立即生效**（不重启）；超限原因如实 | 写死 8 轮 |
| K10 | **UNION 分支**：一条分支引用不存在的表 ⇒ 整步拒绝 | 只报 warning 就执行 |
| K11 | **成本闸两份 SQL**：`guard_sql` 传注入前原文 ⇒ 有过滤的查询放行；传注入后 ⇒ 会被拦（变异反向验证） | 两份合并 |
| K12 | **终止契约**：一次流恰好一个 `done`，且 reason ≠ 硬编码 | 漏发/多发 |

**变异装置**（每条判据配自己的红变）：至少 6 条 —— ① 去掉 `guard_sql` ② `empty` 合并进 `ok`
③ 词表外降级 `custom` ④ 悬挂边照画 ⑤ `advances_depth` 不累加 ⑥ `done.reason` 写死 `"depth"`。

⚠️ **未验 UI ⇒ 记 `docs/pending-browser-verification.md`**（新编号），⛔ 别写成已验。

---

## 9. 红线（与既有模块的边界）

1. ⛔ 不改 NL2SQL 管线的行为：`gates.py` **只调用**，不复制、不改 `SQLValidator` / `apply_rls` /
   `column_acl` 的语义。若发现复用需要改它们 ⇒ 先停下来讨论（会波及全平台）。
2. ⛔ 不新增 `nl2sql_breaker` 的 leg；用 `llm` / `execution` 两条现有腿。
3. ⛔ 不建结果缓存（可核实 ≠ 可复现）；审计仍强制。
4. ⛔ 图谱快照不落库（已拍板）。
5. ⛔ 词汇表**不约束 SQL**，只约束「怎么画」——任何「按 kind 生成 SQL」的写法都是 v0.2 回潮。
6. 本批只写文档；**代码从 P0-1 开始，一批 ≤30 次工具调用**；`.py` 改完请用户重启 :8000。

---

## 10. 切批建议（P0 内部）

| 批 | 内容 | 交付 |
|---|---|---|
| **P0-1** | `vocab.py` + `step.py` + 单测（纯函数，零 IO） | 词汇表与契约可验 |
| **P0-2** | `gates.py` + `graph.py` + 单测（用假执行器） | 闸门顺序与合并规则可验 |
| **P0-3** | `runner.py` + `routes_entity_graph.py` + 4 个配置键 + SSE | 端到端可 curl |
| **P0-4** | `GraphView.vue` + 两栏外观层 + 判据 K1~K12 的装置 | 界面可看、变异可红 |

⚠️ 每批结束都要回答一句：「这一批**用户从哪点进去**？」（加端点必须同批答，见
`data-governance-product-design` 的红线）——P0-1~P0-3 由 `P0-4` 统一回答，因此**四批连排，不插队**。

---

## 11. 已拍板（2026-11-15）

| 项 | 结论 |
|---|---|
| 入口 | **独立导航项「研判图谱」**（`App.vue` 新 tab，模块门与「可用能力」同级）；P1 再议是否并进数据地图 |
| `produces` 为空 | **合法** —— 纯计数步只进执行图、不进结果图，模型不必为「有多少」硬造节点 |
| `empty` | **独立态、不终止** —— 与 `failed`/`denied` 三档分开；模型可换 SQL 再试，由步数/时间闸兜底。⛔ 不加 `empty_loop` |

⇒ P0 四批可连排开工，无阻塞项。
