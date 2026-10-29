# 行级权限（RLS）详细设计

> 2026-10-23 起草。**状态：R1~R5 全部落地**（同日）。上游文档：`docs/archive/nl2sql-commercial-gap-analysis.md` §3.1（P0 第 1 项）。
> ✅ 7 条变异全绿且 red node 正确（`python scripts/mutate.py tests/test_rls_api.py`），
> 还原后 4 份判据 81 passed。~~唯一**未覆盖**的读路径 = `/schema/preview`~~ ⇒ **已收口**（2026-10-25 批 1-5：`utils/sample_rows.py` 拼 SQL → `apply_rls` → executor → 脱敏），见 §8。
> 本文回答「怎么做、改哪些文件、失败时怎么办、怎么验」，所有判断均基于当前代码，锚点行号只作定位线索。
> ⚠️ 本设计**推翻**了上游文档 §3.1 的两条初稿结论（见 §2.3、§2.4），以本文为准。

---

## 0. 结论先行

| # | 决策 | 一句话理由 |
|---|---|---|
| D1 | 注入点在**SQL 选定之后、执行之前**（Step 6.9），不是「三路候选各注入一次」 | 候选只做静态校验，只有被选中的一条会执行；三路注入是无效劳动 |
| D2 | **缓存键不改**，缓存/历史/语料/评估集**一律存未注入的原始 SQL** | 注入后移 ⇒ 缓存天然与策略无关；跨用户复用率不降，且不会把 A 的辖区条件教给 B |
| D3 | 策略规则带 **`datasource` 维度** | 两个数据源都可能有 `users` 表，只按表名匹配会串库 |
| D4 | fail-closed 是**按命中规则**生效，不是「全局一律拒绝」 | 全局拒绝等于没配置就全站不可用；精确边界见 §7 表 |
| D5 | 管理员绕过 = **白名单角色 + 只在实际改变结果时审计** | 隐式全量是最容易漏的越权面；每条查询都写审计则等于噪声 |

交付物：新 2 个模块（策略存储 / AST 注入器）+ 管线 1 个接缝 + 3 个执行入口接线 + 1 个配置接口 + 1 个弹层。**约 8–12 人日**。

### 0.1 已拍板（2026-10-23）

| 事项 | 结论 | 落点 |
|---|---|---|
| 规则命中但用户**没有对应属性** | **403 拒绝**（`on_missing` 默认 `deny`），逐条规则可覆盖 | §4 身份解析 / §7 失败语义 |
| 管理员绕过名单 | **只给 `super_admin`**；租户管理员要看全量走显式开关 + 每次审计 | §7 / §11 |
| 与 P0-4（字段标注）的关系 | **并行两条线**：RLS+审计 一条，标注另一条（标注⛔ 不碰执行链路） | 账本 §5 推荐顺序 |

判据（为什么要 403 而不是空结果）：政务/公安场景里**「无权限」与「没有数据」必须可区分**，否则用户会把权限问题报成数据问题。

---

## 1. 目标与非目标

### 1.1 目标（验收必须全部成立）

1. 同一句问题，两个不同辖区的用户 → 实际执行的 SQL 不同、结果不交叉。
2. 缓存命中路径同样被过滤（A 先问、B 后问命中 A 的缓存，B 只看得到自己的行）。
3. 策略文件损坏 → 查询被明确拒绝，⛔ 不是「不过滤」。
4. 被保护的表无论出现在主查询、JOIN、子查询、UNION 还是 CTE 里，都被过滤（有覆盖校验兜底）。
5. 评估集回放使用**固定身份**，同一批用例两次运行结果一致。
6. 管理员绕过可查：何时、谁、绕过了哪几条规则。

### 1.2 非目标（明确不做，避免范围外溢）

| 不做 | 理由 |
|---|---|
| 列级 ACL（角色化列可见性） | 已有脱敏遮列；列 ACL 是另一个产品面，且与 `masking.json` 会打架 |
| DML 的行级校验 | DML 走确认/审批链路（`routes_approval.py`），风险面不同，本设计不碰 |
| 策略下发到数据库（DB 原生 RLS / 视图） | 需要 DBA 配合、跨方言不一致；应用层改写是唯一能立刻落地的口径 |
| 策略继承/分组/表达式引擎 | v1 只做「表 + 列 + 取值来源」的声明式规则；复杂条件让用户写成视图 |
| 多租户共享策略模板 | 先单空间自管，跨空间模板等真实需求 |

---

## 2. 架构：注入点为什么放在执行边界

### 2.1 现状链路（本仓真实执行点）

`api/pipeline.py:290` 的 `run_pipeline` 是唯一主管线，顺序是：

```
schema → fewshot → cache(<615> lookup) → LLM(3 候选) → 校验(选 1 条)
      → [缓存写入 <958>] → 解释 → 执行(<1002-1024>) → 洞察 → 记录
```

关键事实（本会话已核实）：

- 三路候选**只做静态校验**（`validator.validate`，`:849-857`），**没有任何一条被执行**；执行的是 `gen_result` 这一条。
- `exec_sql` 在 Step 7 才从 `gen_result.sql` 复制出来（`:1004`），随后做 as-of 改写（`:1006-1020`），再 `execute_async`（`:1022`）。
- 缓存写入 `<958-961>` 发生在**执行之前**，存的是 `gen_result.sql`。
- 缓存命中时（`:623-626`）直接把 `cache_result.sql` 赋给 `gen_result`，**后续同样走到 Step 7**。
- 另有两个直执行入口：`routes_query.py` 的 `/execute`（`:1349` 起）与 `/execute-curated`（`:1384` 起），它们**不经过 run_pipeline**。
- `grep -rn "execute_async\|executor.execute" src/octoever` 的全部命中：`routes_query.py:366`（schema 画像聚合）、`:1363`、`:1437`；`routes_approval.py:46/195/257`（DML 审批链）；`pipeline.py:1022`。→ **共 3 个读路径入口必须接**，DML 与画像另行处理（§8）。

### 2.2 注入位置

```
Step 6  校验 / 选优 ──► gen_result.sql（原始，未注入）
Step 6.5 解释
Step 6.6 写缓存（原始 SQL）
Step 6.9 ★ RLS：exec_sql = inject(gen_result.sql)     ← 新增
Step 7  as-of 改写（在 exec_sql 上继续）→ 执行
```

为什么在 6.9 而不是更早：

1. **覆盖所有来源**：LLM 生成、`cache_direct`、`cache_substituted`、`cache_llm_fill_needed` 四条路径最终都汇到 `gen_result.sql`，一个接缝全覆盖。
2. **不污染沉淀物**：缓存、历史、few-shot 语料、评估集用的都是原始 SQL。RLS 谓词里含用户的辖区值，落进语料会被当成「范例」教给模型和别的用户 —— 这是比越权更隐蔽的污染。
3. **as-of 顺序**：RLS 先跑，as-of 后跑。as-of 只改表名（影子表），`WHERE` 原样保留；反过来先 as-of 再 RLS 会因影子表名不匹配而**漏过滤**。

### 2.3 订正一：不是「三路候选都要注入」

上游 §3.1 写的是「3 路候选每一路都要注入，⛔ 只改最终选中的那条」。这条要求**无效**：候选不执行。真正的红线应表述为：

> 🔴🔴 **必须是唯一收口点**：任何要执行的 SQL 都必须经过 `apply_rls()`，包括缓存命中、变量填值、直接执行接口。漏一个入口 = 静默越权。

对应地，装置要钉的不是「三个候选」，而是「所有执行入口都调用同一个函数」（变异：删掉 `/execute` 那处调用 ⇒ 红）。

### 2.4 订正二：缓存键不加策略指纹

上游 §3.1 红线 1 是「RLS 指纹必须进缓存键」。在注入点后移之后，这条**弊大于利**：

| | 指纹进缓存键 | 注入后移（本设计） |
|---|---|---|
| 缓存命中率 | 每个用户/角色一份，几乎打穿 | 全空间共享 |
| 跨用户泄漏 | 不泄漏 | 不泄漏（命中后仍注入） |
| 污染语料 | 仍可能（取决于写入时机） | 结构上不可能 |
| 新增失败面 | 指纹算法/过期/多 worker 不一致 | 无 |

保留一条**结构性断言**代替它：`test_rls_sql_never_cached` —— 用一条策略命中查询跑完管线，然后读缓存集合，断言所有 entries 的 SQL 都不含 RLS 谓词（按列名 + 规则 id 双重判定）。这条断言把「注入点被后人挪到缓存写入之前」直接钉红。

⚠️ 若将来引入**结果缓存**（按问题缓存 rows），则指纹必须进结果缓存键 —— 本设计不涉及，落文档备忘。

---

## 3. 策略存储

### 3.1 文件位置与形状

`data/{tenant}/rls_policies.json`（与 `data_levels.json`、`masking.json` 同范式，**不建表、不写迁移**；用户服务器是 create_all 模式，建表反而多一条腿）。

```json
{
  "version": 1,
  "enabled": true,
  "updated_at": "2026-10-23T10:00:00",
  "updated_by": "admin",
  "admin_bypass_roles": ["super_admin"],
  "user_attrs": {
    "zhangsan": {"region": ["330100"], "unit": "交警支队"},
    "lisi":     {"region": ["330200"]}
  },
  "rules": [
    {
      "id": "r_region_case",
      "enabled": true,
      "datasource": "ds_abc",
      "db": "",
      "table": "case_info",
      "column": "region_code",
      "op": "in",
      "source": "user_attr",
      "key": "region",
      "on_missing": "deny",
      "note": "按辖区隔离"
    },
    {
      "id": "r_tenant_all",
      "enabled": true,
      "datasource": "*",
      "db": "*",
      "table": "orders",
      "column": "tenant_id",
      "op": "=",
      "source": "tenant",
      "on_missing": "deny",
      "note": "多租户行隔离"
    }
  ]
}
```

字段约定：

| 字段 | 取值 | 说明 |
|---|---|---|
| `datasource` | `ds_id` 或 `"*"` | 🔴 必填。缺省视为 `"*"` 会让规则串数据源，**加载时报错**而不是猜 |
| `db` | 库名、`""`、`"*"` | `""`/`"*"` = 任意库；跨库 SQL 用 `db.table` 匹配 |
| `table` / `column` | 标识符 | 大小写不敏感匹配；列名必须能被 sqlglot 解析为普通列名 |
| `op` | `=` · `in` · `like` | v1 只这三种。`like` 为**前缀匹配**（`值%`），不做后缀/通配透传 |
| `source` | `user` · `role` · `tenant` · `user_attr` · `literal` | 取值来源 |
| `key` | 字符串 | 仅 `user_attr` 用：`user_attrs[username][key]` |
| `values` | 数组 | 仅 `literal` 用 |
| `on_missing` | `deny`（默认）· `empty` | 取值解析为空时的行为，见 §7 |
| `enabled` | bool | 缺省 true |

约束（**加载时校验，违反即整个文件判为损坏**）：

- `source=user_attr` 必须有非空 `key`；`source=literal` 必须有非空 `values`。
- `values` / 解析结果超过 `RLS_MAX_VALUES = 500` → 拒绝（防 `IN (...)` 撑爆 SQL 与 SQL 解析器）。
- `datasource` 缺失或为空串 → 拒绝（⛔ 不回落 `"*"`）。
- 同 `(datasource, db, table, column)` 出现多条规则 → **不报错，AND 叠加**（更严，不是更松）。
- `id` 重复 → 拒绝。

### 3.2 存储类

新文件 `src/octoever/utils/rls_policy.py`，照 `DataLevelStore` 的骨架，但**两处刻意不同**：

```python
class RlsPolicyStore:
    """按租户读写行级权限策略。🔴 形状异常一律 fail-closed。"""

    def __init__(self, tenant_id: str = "default") -> None: ...

    def load(self) -> RlsPolicy:
        """每次都 stat(mtime, size)；变了才重读。
        🔴 与 masking/data_levels 的「_loaded 粘住」刻意不同：
        策略是安全边界，多 worker 下长期吃旧策略 = 管理员改了规则却不生效。
        """

    def save(self, policy: RlsPolicy, by: str = "") -> None: ...
```

- **mtime + size 热重载**：`stat` 一次约 1–3 µs，每查询一次可忽略；跨进程（gunicorn 多 worker、`--reload` 开发机）无需重启。
- **解析失败 ≠ 未配置**：
  - 文件**不存在** → `RlsPolicy.empty()`（`enabled=False`），这是升级前的存量状态，允许查询。
  - 文件**存在但 JSON 坏 / 校验不过 / 读失败** → `RlsPolicy.broken(reason)`，查询一律拒绝（§7）。
- 写盘用 `utils/atomic_write.atomic_write_json`（与 `DataLevelStore._save` 一致），避免半文件。
- 进程内单例 `get_rls_store(tenant_id)`，与 `get_levels_store` 同形。

### 3.3 为什么不复用 `masking.json` / `data_levels.json`

- `masking.json` 在出口热路径（`pipeline.py` 每次查询都 `apply()`），形状被弹层与审计钉死；RLS 需要的是「表→规则」而不是「表.列→脱敏规则名」。
- `data_levels.json` 是**纯台账**（分级不驱动任何执行），RLS 反过来**直接改执行**。两者混存会让「改分级」这种无风险操作碰到安全边界。

---

## 4. 身份与策略解析

### 4.1 身份来源（全部现成，不需要改签名）

`run_pipeline` 已有 `username`、`tenant_id`、`role`（`:283-290`），调用点传的是 `request.scope["username"|"role"]`（`routes_query.py:1108-1110`、`:1176-1178`）。评估回放传 `role="admin"`、`username=批次创建人`（`nl2sql_eval.py:744-747`）。

用户属性（辖区/单位等）**不进 `users` 表**，放策略文件的 `user_attrs`：

- 理由：加列 = ORM + alembic + `ensure_*` 三腿（用户服务器只吃 `ensure_*`），且要为它做一套用户管理界面；而属性天然是「与策略一起配置」的东西。
- 代价：属性管理与策略同屏，删策略时容易连属性一起删 —— 界面把两块分区，删规则不删属性。

### 4.2 解析规则

```
resolve(policy, username, role, tenant_id, datasource_id, refs) -> list[Predicate] | Blocked
```

对每条 `enabled` 规则：

1. **数据源匹配**：`rule.datasource in ("*", datasource_id)`；不匹配跳过。
2. **表匹配**：遍历 SQL 引用的表 `refs = [(db, name)]`，`name` 大小写不敏感相等；`rule.db in ("", "*")` 时忽略库名，否则 `db` 相等。
3. 表都没引用 → 规则不参与（也就不会因它 `on_missing` 而拒绝）。
4. **取值解析**：

   | source | 解析 | 示例 |
   |---|---|---|
   | `user` | `[username]` | 按本人账号隔离 |
   | `role` | `[role]` | 按角色 |
   | `tenant` | `[tenant_id]` | 多租户行 |
   | `user_attr` | `user_attrs.get(username, {}).get(key)`，字符串→单元素数组 | 按辖区/单位 |
   | `literal` | `rule.values` | 写死 |

5. **空值处理**（见 §7）：`on_missing="deny"` → 整单阻断；`"empty"` → 生成恒假谓词。
6. 同一表多条规则 → 依次 AND。

### 4.3 与表范围白名单的关系

两者**串联**，不合并：

| 闸门 | 管什么 | 现状锚点 |
|---|---|---|
| 表范围白名单 | **能不能看这张表**（表级可见） | `utils/datasource_store.py:198` `get_table_scope()`；schema 提示词按它裁剪（`pipeline.py:497-506`）；校验用真实 schema 表名拦幻觉表（`:840-857`） |
| RLS | **能看这张表的哪些行** | 本设计 |

⚠️ 白名单**只在数据源维度**配置，RLS 规则若引用了白名单外的表，说明策略本身配错了 —— 配置接口保存时用目录校验并给出警告（不阻断：表可能来自另一个数据源）。

---

## 5. AST 注入算法

新文件 `src/octoever/validator/rls_injector.py`。**纯函数，不读文件、不查库**，输入 SQL + 谓词，输出新 SQL。这样单测不需要任何 fixture。

### 5.1 对外签名

```python
@dataclass(frozen=True)
class RlsPredicate:
    table: str
    column: str
    op: str            # "=" | "in" | "like"
    values: tuple[str, ...]
    force_false: bool = False   # on_missing="empty"
    rule_id: str = ""
    db: str = ""       # 🆕 实施时追加（默认空 = 不限库），理由见 §5.5

@dataclass
class InjectResult:
    ok: bool
    sql: str
    predicates_applied: int
    error: str = ""

def inject_rls(sql: str, predicates: list[RlsPredicate],
               dialect: str | None = None, cte_names: set[str] | None = None) -> InjectResult: ...

def get_table_refs(sql: str, dialect: str | None = None) -> list[tuple[str, str]]:
    """[(db, name)]，db 为空串表示裸名。解析失败返回 [] —— 调用方必须区分「无表」与「解析失败」。"""
```

### 5.2 算法（按 scope 注入）

```
tree = sqlglot.parse_one(sql, read=dialect)          # 失败 → ok=False
if not isinstance(tree, (exp.Select, exp.SetOperation)): 拒绝（DML/DDL 不走这里）
cte_names = 收集整棵树所有 WITH 定义的别名（保守地全局生效）
for select in tree.walk() 且在 exp.Select 上:
    for src in select 的 from + joins 里的**直接表**:
        if src 不是 exp.Table: continue             # 子查询/函数/UNNEST 交给递归
        if src.name 在 cte_names: continue           # CTE 引用不是真表
        matched = 按 (db, name) 匹配 predicates
        if not matched: continue
        cond = AND(每个 matched 的谓词)              # 同一表多条规则 = AND
        select.where(cond, append=True)              # 🔴 注入到**该表所在的那个 Select 的 WHERE**
        applied.add((id(select), src.alias_or_name))
```

关键细节（每一条都对应一个已知坑）：

1. **谓词里的列必须带别名**：用 `exp.column(col, table=alias_or_name)`。自连接 `FROM t a JOIN t b` 时，`a` 与 `b` 各自拿到自己的谓词；若无别名，用表名（`db.t` 场景用 `t`）。
2. **注入到「表所在的那个 Select」**，不是根查询。`FROM (SELECT * FROM t) x` 过滤内层；根查询看到的是派生表 `x`，不重复过滤。UNION 的每个分支是独立 Select，各自过滤。
3. **CTE 名不算表**：`WITH t AS (...)` 之后再 `FROM t`，`t` 是 CTE 引用；真正的表在 CTE 定义体里，已经被过滤。⚠️ 保守做法是全局收集 CTE 名 —— 若 CTE 与真实受保护表同名，外部引用**不再过滤**，但定义体过滤了，结果仍安全（少过滤一层不会越权）。
4. **值一律走 `exp.Literal.string()`**（字符串）或 `exp.convert()`（数字），⛔ 任何字符串拼接。`like` 用 `exp.Like(this=col, expression=Literal.string(v + "%"))`。`in` 用 `exp.In(this=col, expressions=[...])`；单值 `in` 退化成 `=` 更可读。
5. **`force_false`** 生成 `exp.false()`（方言由 sqlglot 输出 `1=0` / `FALSE`），⛔ 生成 `WHERE 0=1` 字符串。
6. **输出**：`tree.sql(dialect=dialect, pretty=False)`。SQL 会被规范化（关键字大小写、空白），这是可接受代价；记录原始 SQL 的地方不受影响（§2.2）。
7. **覆盖率校验（必须做）**：注入后再扫一遍全树，收集所有「匹配到规则的表的直接引用」；凡不在 `applied` 集合里的（比如被某种未识别的语法包住）→ `ok=False`，整单拒绝。这条是 fail-closed 的最后一道保险。
8. **解析失败**：若 `predicates` 为空 → 直接返回原 SQL（连解析都跳过，零成本、零风险）；若非空 → 拒绝。⛔ 不能「解析失败就当没有保护表」。

### 5.3 必须覆盖的 SQL 形状（单测清单）

| # | 形状 | 期望 |
|---|---|---|
| 1 | `SELECT * FROM t` | 顶层 WHERE 加谓词 |
| 2 | `SELECT a.x FROM t a WHERE a.y=1` | 谓词列为 `a.col`，与既有 WHERE AND |
| 3 | `SELECT * FROM t a JOIN u b ON a.id=b.tid` | 两表各自谓词，各在自己的 scope |
| 4 | `SELECT * FROM (SELECT * FROM t) x` | 内层过滤，外层不加 |
| 5 | `SELECT * FROM t WHERE id IN (SELECT id FROM u)` | t 在顶层、u 在子查询，各自过滤 |
| 6 | `SELECT * FROM t1 UNION ALL SELECT * FROM t2` | 两个分支各自过滤 |
| 7 | `WITH c AS (SELECT * FROM t) SELECT * FROM c` | CTE 定义体过滤，`c` 不再过滤 |
| 8 | `SELECT * FROM db1.t` | 库名参与匹配 |
| 9 | `SELECT * FROM t a JOIN t b ON ...` | 自连接两个别名各自过滤 |
| 10 | `SELECT 1` / `SELECT * FROM (VALUES (1)) v(x)` | 无表无规则 → 原样返回 |
| 11 | 语法无法解析 + 有规则 | 拒绝（ok=False） |
| 12 | 值含单引号 `O'Brien` | 正确转义，可被重新解析 |

### 5.4 方言

`dialect` 直接用 `SQLValidator` 的映射（`validator/sql_validator.py:29-33`），`get_validator(req.dialect).dialect` 拿到的就是 sqlglot 方言名。Oracle / T-SQL 若 round-trip 出问题，走 §5.2 第 8 条（拒绝）而不是放行。

### 5.5 R1 实施时实测到的三件事（2026-10-23，已写进代码）

| # | 事实 | 后果（如果不知道） |
|---|---|---|
| 1 | sqlglot 25 的 `exp.From` 把**第一张表**放在 `.this`，`.expressions` 只装逗号追加项（`FROM a, b` 里 `b` 其实是 `Join`） | 只读 `.expressions` ⇒ 主表永远拿不到、一个谓词都注不进去，**且覆盖率校验一起瞎**（它依赖同一份匹配） |
| 2 | `Select.where(...)` 的 builder **默认返回副本、原树不动**，必须 `where(cond, append=True, copy=False)` | 最毒的一种假绿：`predicates_applied` 照常计数、`ok=True`、SQL 原样输出 ⇒ 全量查询原样放行 |
| 3 | `RlsPredicate` 需要**库名维度** | 规则带 `db` 时，若只按表名匹配，`db1.t` 的辖区条件会被同时注进 `db2.t`（拦错，且别名/同名列场景下还可能多给数据）。⇒ 解析层按 **ref** 生成谓词（`db` = 该 ref 在 SQL 里的实际限定名），注入器按 `(db, name)` 命中 |

配套的两条自检（已落在装置里）：

- 覆盖率校验**不复用**注入那一遍的匹配结果，而是独立地 `find_all(exp.Table)` 全树重扫；
- 只有确认 `select.args["where"]` 真的落在树上才记「已覆盖」⇒ 第 2 条那种静默 no-op 会被判成 `RLS_COVERAGE` 拒绝，而不是放行。

热重载的 stat 指纹用 **`(mtime_ns, size, inode)`**：原子写走 `os.replace` ⇒ inode 必变，
补上「同长度写入 + mtime 被按回原值」这个 `(mtime, size)` 分辨不了的窗口（已实测：去掉 inode 后会静默吃旧策略）。

### 5.6 R3 实施时补记（2026-10-23）

| # | 事实 | 后果 |
| --- | --- | --- |
| 1 | `/schema/profile` 的聚合执行整块包在 `try/except Exception` 里，失败只 `logger.warning` | 「注入后的 SQL 执行炸了」会退化成 **200 + 列全空**，用例若只断言 `tables[0].name` 就照绿 ⇒ 断言必须验**列真的算出来** |
| 2 | `SQLResult(**data)` 会**静默丢弃**未在模型上声明的键（pydantic 默认忽略多余字段） | 管线里塞 `rls_applied` 而模型没加字段 ⇒ 前端永远收不到，且**全绿**。⇒ 响应契约字段必须显式加在 `schemas.py` 上（已加两个） |
| 3 | `routes_query.py` 的 `audit` / `require_permission` / `get_favorites_store` 都是**函数体内 import** | monkeypatch 必须打到**源模块属性**（`octoever.utils.audit_log.audit` 等），打 `routes_query.audit` 无效 |

---

## 6. 管线接线（逐处）

### 6.1 `run_pipeline`（主接缝）

> 🔴 **2026-10-23 实施订正**：注入点比本节初稿**再往前一步 —— 放在「缓存写入之前」**。
> 初稿写的是「缓存写完（Step 6 末尾）之后、Step 7 执行之前」，实测发现那样
> **「缺属性 ⇒ 403」时缓存里已经躺了一条本该被拒的查询**（§9.3 明确要求「未产生缓存写入」）。
> 正确形态要同时满足两条，实施后为：
> ① 403 发生在**任何留痕之前**（缓存 / 历史 / 对话 / 语料 / 知识库）；
> ② **写进缓存的仍是 `gen_result.sql`（未注入）**。
> 装置：`tests/test_rls_pipeline.py::test_missing_attr_403_before_any_trace`。

在 `pipeline.py` 的缓存写入之前、Step 7 的 `exec_sql = gen_result.sql` 处替换为：

```python
exec_sql = gen_result.sql
rls_meta: dict = {}
if gen_result.sql and not is_dml:
    from ..utils.rls_policy import apply_rls
    rls = apply_rls(
        sql=exec_sql, tenant_id=tenant_id, username=username, role=role,
        datasource_id=datasource_id or "", db_name=db_name, db_names=db_names,
        dialect=get_validator(req.dialect).dialect if req.dialect else None,
        eval_mode=eval_mode,          # 评估回放走固定身份，见 §6.4
    )
    if rls.blocked:
        # 🔴 403 必须在 Step 8 之前抛：不执行、不写历史、不写缓存
        raise HTTPException(status_code=403, detail=rls.blocked)
    exec_sql = rls.sql
    rls_meta = {"applied": rls.applied, "bypassed": rls.bypassed}
    if rls.applied:
        _emit({"stage": "rls", "status": "applied", "rules": [a["rule_id"] for a in rls.applied]})
```

`apply_rls()` 内部顺序：`load policy → 无规则直接返回 → get_table_refs → 解析身份 → 注入 → 覆盖率 → 返回`。

**返回值与展示**：

- 响应里的 `sql` 用 `exec_sql`（用户看到的就是真正跑的 SQL），并新增 `rls_applied: bool` / `rls_rules: [{rule_id, table, column}]`。
- 历史 / 缓存 / few-shot / 评估集仍然用 `gen_result.sql`（Step 8 现有写入点不动；同批加断言，见 §9）。
- ⚠️ 若产品不愿在界面暴露过滤条件，可只回 `rls_applied` 不回 SQL —— 但这会让「SQL 展示」与「实际执行」不一致，**不推荐**。

### 6.2 `/execute`（`routes_query.py:1349`）

```python
result_sql = req.sql
rls = apply_rls(sql=req.sql, tenant_id=get_tenant(request), username=username, role=role,
                datasource_id=req.datasource_id or "", db_name=req.db_name, db_names=req.db_names)
if rls.blocked: raise HTTPException(403, detail=rls.blocked)
executor.execute_async(rls.sql)
```

同时把响应 `sql` 改成 `rls.sql`，并在审计 detail 里带 `rls_rules`（§10）。⚠️ 该端点角色门是 analyst+，但 analyst 也一样要过滤。

### 6.3 `/execute-curated`（`routes_query.py:1384`）

问题：这里 `executor = get_executor(tenant)`（`：1437`），**没有数据源上下文**，而规则是按数据源匹配的。

- 首选：从来源（收藏 / 看板卡片）取 `datasource_id` 并传给 `get_executor` 与 `apply_rls`。需先确认这两个 store 是否存了数据源字段；没有就补（同批）。
- 兜底：只用 `datasource="*"` 的规则匹配，并对每条因缺数据源而**跳过**的规则写 `logger.warning`。⛔ 不能静默跳过 —— 这是最容易漏的越权面之一。

> 🔴 **R3 实施结论：走兜底。** 2026-10-23 grep 确认 `favorites_store.py` / `board_store.py` **都没有数据源字段**
> ⇒ 「首选」要先给两个 store 加列 + 让存量 JSON 找到默认数据源，属于独立批次。
> 兜底的告警实现为**每进程每租户一次**（`RlsPolicyStore._warned_no_ds`）：这是「配错了」而不是「每次都错」，
> 逐次刷 warning 会把它变成噪音。⚠️ 该标志只对 `datasource_id` 为空的调用点存在意义，
> 一旦改用首选方案就应删掉。

### 6.4 评估回放（`nl2sql_eval.py:744-747`）

现状：`role="admin"`、`username=批次创建人`。

- `eval_mode=True` 时走**固定身份**：`role="super_admin"`（在 `admin_bypass_roles` 里）⇒ 策略不参与，两次回放结果一致。
- `run` 记录里落 `rls_mode: "bypass_eval"`，大盘/批次明细显示「本批未启用行级权限」——否则两批数字不可比。
- 替代方案（不采用）：按用例创建人的真实策略回放。问题是评估集是跨用户共享的，正确率会随创建人变；且历史批次无法复现。

### 6.5 agent 工具 / MCP 服务端

- 智能调度的 NL2SQL 工具调用 `run_pipeline`（`record=False`）⇒ 自动覆盖。它的 `username/role` 是发起任务的人（需在实施时确认 `runner` 传参），**不能回落成空串**，否则 `user_attr` 解析为空 → `deny` → agent 全挂。实施时加一条断言：`record=False` 路径的 username 非空。
- MCP 服务端若也调用 `run_pipeline`，天然覆盖；若另有直连执行，按 §2.1 的 grep 清单补。

---

## 7. 失败语义（fail-closed 的精确边界）

| 情形 | 行为 | 用户看到 | 理由 |
|---|---|---|---|
| 文件不存在（从未配置） | 不过滤 | 正常 | 升级兼容；存量空间零影响 |
| `enabled: false` | 不过滤 | 正常 | 显式关闭 |
| 文件存在但 JSON 坏 / 校验不过 / 读失败 | **拒绝全部查询** | 403「行级权限配置损坏，请联系管理员」 | 此时无法知道该不该过滤 |
| SQL 解析失败 且 有启用规则 | 拒绝 | 400/403 + 日志 | 无法确认是否引用了受保护表 |
| SQL 解析失败 且 无任何启用规则 | 不过滤 | 正常 | 连规则都没有，解析失败与安全无关 |
| 规则命中表，但取值解析为空，`on_missing=deny` | 拒绝 | 403「未配置数据范围（region），请联系管理员」 | 空值 ≠ 全量；直接返回空集会伪装成「没有数据」 |
| 同上，`on_missing=empty` | 注入恒假 | 0 行 + `rls_applied=true` | 给「宁可见空」的场景 |
| 规则命中表，取值非空 | 注入 | 正常 | — |
| 注入后覆盖率校验不过 | 拒绝 | 403 + 错误码 `RLS_COVERAGE` | 最后一道保险 |
| 策略写盘失败 | 接口 500，**内存中的旧策略继续生效** | 保存失败提示（调用点弹） | ⛔ 不因写失败清空策略 |
| 多 worker 读到不同版本 | mtime 重载，最坏一个查询的窗口 | — | 原子写 + stat 后重读，窗口极小 |

错误码统一前缀，便于前端区分「业务无数据」与「被策略拒绝」：`RLS_CONFIG_BROKEN` / `RLS_PARSE_FAILED` / `RLS_MISSING_ATTR:<key>` / `RLS_COVERAGE` / `RLS_BYPASS`（仅审计）。

---

## 8. 已知未覆盖的读路径（必须在文档里写清，不许假装没有）

| 路径 | 状态 | 处理 |
|---|---|---|
| `/execute`（`:1365`）、`/execute-curated`（`:1413`）、`/schema/profile`（`:314`） | ✅ **v1 已覆盖**（R3） | 三处都在**执行器拿到 SQL 之前**过 `apply_rls`；拒绝 ⇒ 403 且不留任何执行痕迹。`/schema/profile` 的 `COUNT(*)`/`COUNT(DISTINCT)` 会泄露「看不见的行的统计」，故一并覆盖 |
| `/schema/preview`（`:407`） | ✅ 已覆盖（2026-10-25） | 批 1-5 新增 `utils/sample_rows.py::fetch_sample`（拼 SQL → `apply_rls` → `executor` → 脱敏），两条采样点与 agent `schema_preview` 全部改走它；`db/connector.py` 一字未改 |
| 审批链 DML（`routes_approval.py:46/195/257`） | 不覆盖 | 写操作的风险面是「改错」，已有审批与审计 |
| 导出的 CSV/Excel | 无需覆盖 | 导出的是**已过滤的结果集**，不再执行 SQL |
| 看板刷新 | 取决于实现 | 若走 `/execute-curated` 则覆盖；若前端缓存旧结果则天然是旧策略，需在实施时 grep 确认 |

> 纪律：**没接的入口必须列在表里**。RLS 最危险的失败不是拦错，而是让人以为拦住了。

---

## 9. 装置（测试）

### 9.1 单元：注入器 `tests/test_rls_injector.py`

§5.3 的 12 种形状逐条一个用例；再加：

- 同一表两条规则 → 生成 AND，且两条都在 WHERE 里；
- 同表不同别名 → 两条谓词列前缀各自正确；
- `force_false` 输出可被 sqlglot 重新解析；
- 值含 `'`、`\`、中文；
- 覆盖率：手工构造一个「表在未识别节点下」的 SQL（如 `TABLE(...)` 语法）→ `ok=False`。

### 9.2 单元：策略解析 `tests/test_rls_policy.py`

- 五种 source 各一条；
- `on_missing` 两档；
- 规则未命中表 → 不阻断、不注入；
- 损坏文件（坏 JSON / 未知 op / 缺 datasource / 值超 500 / id 重复）→ `broken`；
- 文件不存在 → `empty`；
- mtime 变更后读到新规则（改文件 → 第二次 load 生效）。

### 9.3 集成：管线 `tests/test_rls_pipeline.py`

| 用例 | 断言 |
|---|---|
| 两个用户同一问题 | 两次执行的 SQL 都含各自谓词；A 的结果 id 集合与 B 不相交 |
| 缓存隔离 | A 问完 → B 问同一句且 `from_cache=true` → B 的 SQL 仍含 B 的谓词 |
| 缓存不被污染 | 读缓存集合全部 entry，SQL 不含谓词（`test_rls_sql_never_cached`） |
| 策略损坏 | 请求 403，且**未产生**历史记录与缓存写入 |
| 管理员绕过 | 审计里有一条 `RLS_BYPASS`，普通用户没有 |
| 评估回放 | 两次运行 SQL 完全一致，`run.rls_mode=bypass_eval` |

### 9.4 接口 `tests/test_rls_api.py`

> ✅ **R3 已建**（8 条，覆盖 `/execute`、`/execute-curated`、`/schema/profile` 三个读入口）。
> 下面四条的**配置端点**用例随 R4 补进同一个文件 —— 它们测的是 `GET/PUT /rls/policies`，与读路径无关。

- `GET` 权限档（analyst 可读）、`PUT` 需 admin；
- 保存非法规则 → 400 且**不落盘**（原子写前置校验）；
- `POST /rls/preview` 返回注入后 SQL 与命中规则，且**不执行**；
- 跨租户：A 空间的策略对 B 空间不可见、不生效。

### 9.5 变异（每条都要有 red node）

> ✅ **已落**：7 条在 `tests/test_rls_api.py` 的模块级 `MUTATIONS` 里，跑法
> `python scripts/mutate.py tests/test_rls_api.py`。每条都带 red node，实测 7/7 如期红、
> 还原逐字节一致、复跑全绿。⚠️ 本仓反模式「红了却不知道是不是这条」已被 red 字段挡住。

1. 删掉 `apply_rls` 调用 → 集成用例红；
2. 把 `on_missing=deny` 改成放行 → 对应用例红；
3. 注入到根 Select 而不是表所在 scope → 子查询用例红；
4. 去掉覆盖率校验 → 覆盖率用例红；
5. 把缓存写入挪到注入之后 → `test_rls_sql_never_cached` 红；
6. 解析失败回落「不过滤」→ 对应用例红；
7. `/execute` 少接一处 → 该端点用例红。

---

## 10. API 与界面

### 10.1 接口（新文件 `src/octoever/api/routes_rls.py`）

| 方法 | 路径 | 门 | 说明 |
|---|---|---|---|
| `GET` | `/rls/policies` | `masking_config`（60） | 读整份策略 + 解析后的统计（规则数、用户属性数、损坏原因） |
| `PUT` | `/rls/policies` | `system_config`（100） | 整份覆盖写；先校验后落盘；写审计 |
| `POST` | `/rls/preview` | `system_config`（100） | `{username, role, sql, datasource_id, db_name}` → 解析 + 注入结果，**不执行** |
| ~~`GET`~~ | ~~`/rls/catalog`~~ | — | **不做**：表/列候选直接复用 `GET /admin/datasources/{id}/catalog`，不新造内省 |

⚠️ 用户服务器是 create_all 模式 ⇒ **本功能零迁移**，纯文件存储，无需 `alembic`。

> ✅ **R4a 已落（2026-10-23）**，三条实施约束写进代码：
>
> 1. **PUT 必填 `enabled` 与 `rules`**（缺键 ⇒ 400）。整份覆盖写里「少传一个键」与「显式传 `[]`」
>    后果天差地别，前者会静默清空全空间规则。
> 2. **配置损坏时 PUT 仍可用** —— 那是唯一恢复路径；校验不过 ⇒ 400 且**不落盘**。
> 3. `/rls/preview` **模块级零 executor 导入** ⇒ 「预览绝不执行」是结构保证，不是纪律。
>    用例断言了模块命名空间里没有任何 executor 符号（`test_preview_is_dry_run`）。

### 10.2 界面（`static/js/app.js` 新增 `rls-modal`）

入口：**设置面板底部**「脱敏与分级」右侧加一颗「行级权限」（同层、同字号）。理由：RLS 是空间级安全配置，与分级/脱敏同属「数据安全」簇；放数据源屏会让人以为规则只对一个数据源生效。

弹层三段：

```
┌ 行级权限 ───────────────────────────── [启用 ☑] ┐
│ ① 用户属性                                      │
│   zhangsan   region=330100,330200   unit=交警支队│
│   [+ 添加用户]                                  │
│                                                  │
│ ② 规则（表 → 过滤条件）                          │
│   数据源     表          列          条件  取值    │
│   [全部▾]   case_info   region_code  in    用户属性 region ▾ │
│   缺值：拒绝 ▾   说明：按辖区        [×]        │
│   [+ 添加规则]                                   │
│                                                  │
│ ③ 预览   用户[zhangsan▾]  SQL[____________]      │
│   [预览注入结果]                                 │
│   → SELECT ... WHERE case_info.region_code IN (...)│
└──────────────────────────────────────────────────┘
```

红线：

- 🔴 **空态必须说人话**：「未配置规则 = 不过滤；配了规则但用户缺属性 = 拒绝查询」。这两句不写，运维一定会踩。
- 🔴 用户属性与规则**分区**，删规则不连坐属性（`semantic` 那次教训：删除键要独立）。
- 🔴 「预览」是**只读 dry-run**，⛔ 不执行 SQL（否则等于给了一个任意查询入口）。
- 删除规则沿用全局两击武装（`armDelete('rls:rule:'+id)`）—— 删规则会立刻放大可见范围，比删指标更该防误触。
- 弹层内下拉用原生 `<select>` 或 `<datalist>`，⛔ 自绘浮层（会被滚动容器裁掉，见 `agent-icons` 那类坑）。

> ✅ **R4b 已落（2026-10-23）**：`app.js` 的 `rls-modal` + `index.html` 挂载 + `app-store.rlsOpen` + ESC 分支；
> 入口在设置面板工具栏「脱敏与分级」右侧。规则行=原生 `<select>`×3 + 两个共享 `<datalist>`（数据源/用户）。
> 🔴 模板串里写 `<!-- -->` 注释时**绝不能用反引号**（`can('system_config')` 那一下直接把 JS 语法打红）。
> 闸门：模板清点 41→42（新模板自动进「每个模板真编一遍」），另加一条红线用例（两句空态 / 三分区 / 两击 / 预览不执行）。

---

## 11. 审计

| 时机 | 动作 | detail（JSON 串） |
|---|---|---|
| 查询被 RLS 过滤 | 不逐条写审计 | 只进 `query_history.rls_rules`，避免审计表被噪声淹没 |
| 管理员绕过且**本来会被过滤** | `audit(username, "行级权限", ...)` | `{bypass:true, role, rules:[...], tables:[...]}` |
| 查询被拒绝 | `audit(username, "行级权限", ...)` | `{blocked:code, rules:[...]}` |
| 策略保存 | `audit(username, "行级权限配置", ...)` | `{rules:n, added:[ids], removed:[ids], enabled}` |

- 🔴 审计里**不落用户属性值**（辖区/单位可能敏感），只落 key 与规则 id。
- 🔴 「管理员绕过且本来会被过滤」的判定必须先算后判：绕过发生在解析后，比较「若无 bypass 会命中几条规则」，命中数 >0 才写。

> ✅ **R4a 已落**：三条审计全部写在 **`apply_rls` 内部**（唯一收口点），任何新读入口
> 都不可能「接了过滤却忘了审计」。`rule_ids` = 真正注入的，`would_rules` = 绕过时本来会命中的
> （两者**刻意分开**：混在一起会让「绕过」看起来像「已过滤」）。
> 评估回放传 `audit_enabled=False` —— 固定身份绕过是设计行为，记进去只会淹没真正的越权记录。
> `/rls/preview` 同样不写审计（dry-run 看一眼不该变成安全事件）。

---

## 12. 分批实施与工时

| 批 | 内容 | 交付 | 人日 |
|---|---|---|---|
| **R1** | `rls_policy.py`（存储 + 解析）+ `rls_injector.py` + 单测 | 两个模块全绿，不接线 | 3–4 |
| **R2** | `pipeline.py` Step 6.9 + 缓存污染断言 + 历史/语料不落谓词断言 | 主链路生效 | 2–3 |
| **R3** | `/execute`、`/execute-curated`、`/schema/profile` 接线 | 所有读入口收口 | 1–2 |
| **R4** | API + 弹层 + 预览 + 审计 + 评估固定身份 | 管理员可用 | 2–3 |
| **R5** | 变异装置 7 条 + 文档 + 待验清单登记 | 可验收 | 1 |
| **合计** | | | **9–13**（与上游 8–12 的估计一致，上限+1 是覆盖率校验） |

顺序理由：R1 是纯函数、零风险，可先把 §5.3 的 12 条形状全钉死；R2 一动管线就必须同批做缓存污染断言，否则等于把安全边界交给后人；R4 的预览是运维敢开 RLS 的前提。

### 12.1 开工前必须先确认的三件事

1. `fallback` 方案：`/execute-curated` 的来源是否带 `datasource_id`（决定 §6.3 走首选还是兜底）。
2. `record=False` 的 agent 路径是否真的传了操作人 username（决定 `user_attr` 会不会把 agent 全拒了）。
3. 用户服务器上是否有**多进程**（gunicorn workers > 1）。若有，mtime 重载是必选项，且要实测「保存后另一个 worker 立刻生效」。

---

## 13. 风险

| # | 风险 | 触发 | 缓解 |
|---|---|---|---|
| 1 | **有入口没接**，用户以为拦住了 | 新增执行路径 / 漏了 `/execute-curated` | §8 清单 + §9.5 变异 7；每个新执行入口的 PR 模板加一问 |
| 2 | 注入后 SQL 被规范化，用户看到的不再是原样 | sqlglot round-trip | 响应明确「已按行级权限改写」；原 SQL 保留在历史 |
| 3 | 大 `IN (...)` 拖慢查询 | 用户属性配了几百个辖区 | `RLS_MAX_VALUES=500`；超过拒绝并提示改用视图/映射表 |
| 4 | 多 worker 策略陈旧 | 未做 mtime 重载 | R1 强制 mtime；用例改文件后重读 |
| 5 | 用户属性维护成本高 | 人数多 | v1 只做手工；后续可接 LDAP/SSO 属性（`external_id` 已有） |
| 6 | 方言 round-trip 失败误杀 | Oracle hint / T-SQL 特有语法 | 只对「命中了规则」的 SQL 注入；失败拒绝并可关闭该租户 RLS |
| 7 | 评估指标不可比 | 不固定身份 | `rls_mode=bypass_eval` 落库并在大盘展示 |
| 8 | 与脱敏界面混淆 | 两个入口都在设置面板底部 | 标题写清「管行」「管列」，弹层首行各一句 |

---

## 14. 验收清单（对客户可复述）

- [ ] 甲辖区用户问「查所有案件」→ SQL 带 `region_code IN ('330100')`；乙辖区用户同一问 → 带 `'330200'`；两边结果 id 无交集。
- [ ] 乙用户命中甲的缓存 → 仍只看得到乙的行（`from_cache=true` 且 SQL 含乙的谓词）。
- [ ] 把 `rls_policies.json` 改坏一个字节 → 查询返回 403 且提示明确；恢复后立刻正常（无需重启）。
- [ ] 受保护的表写在子查询 / UNION / CTE 里 → 全部被过滤。
- [ ] 管理员点「预览」→ 能看到注入后的完整 SQL，且这次预览没有真的查库。
- [ ] 管理员绕过 → 审计能查到 `bypass:true`；普通用户查询不产生审计噪声。
- [ ] 评估集同一批跑两次 → 正确率完全一致，批次明细写着「未启用行级权限」。
- [ ] 缓存集合里没有任何一条 SQL 含 RLS 谓词。
