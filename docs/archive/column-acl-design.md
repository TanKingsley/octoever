# 列级权限（角色化列可见性）—— 设计稿

> 状态：📐 **设计稿，未实现**（2026-10-25）。
> 起因：`docs/archive/rls-design.md:50` 把「列级 ACL」登记为**另一个产品面**，
> 并明确它与 `masking.json` 会打架 —— 本文就是回答「撞在哪、怎么拆」。
>
> 三条已有资产必须先读，本文所有判断都建立在它们之上：
> 行级权限（`rls-design.md`）、分级脱敏（`data_levels.py` + `data_masking.py`）、
> 字段标注（`column-annotations-landed`，入口与文件形态可直接照抄）。

---

## 0. 结论先行

1. 🔴🔴 **列 ACL ≠ 脱敏**。脱敏是**值变形、列还在**；列 ACL 是**列消失**。
   两者不共文件、不共语义（脱敏缺键 = 不脱敏；列 ACL 缺键 = 不限制，但规则命中即硬约束），
   执行顺序固定：**先裁列 → 再脱敏**（脱敏只看得到的列）。
2. 🔴🔴 **绝不能改连接器缓存里的 `TableInfo` 对象**。连接器是空间级单例
   （`api/deps.py:127-133`），`get_all_tables_info()` 返回的是**同一批对象**；
   原地删 `columns` 会让 A 角色裁剪后的结构被 B 角色继承 ——
   与批 1-5 的 `_sample_cache` 是**同一个形态的坑**（「看着对、实际越权」）。
   ⇒ 一律返回**新对象**。
3. 🔴 **裁剪必须发生在「进提示词之前」**，不是出口才裁。模型从 schema 里看到的列
   就是它能写的列；出口再裁只能挡住值，挡不住「这个列存在」这件事本身。
4. 🔴 **本功能只在「有配置」时生效**：没有 `column_acl.json` 或规则为空 ⇒
   所有读面**逐字节不变**（与分级「缺键=不变」同向；与租户能力门控「缺键=必须开」反向）。
5. 🔴 **配置损坏 = fail-closed**（拒绝服务并给明确原因），⛔ 不静默放行。
   恢复路径 = `PUT /api/v1/column-acl`（与 RLS 同款）。
6. 🔴 **语义缓存命中要过列可见性**：SQL 是按问题缓存的、跨角色共享；
   命中的 SQL 引用了调用方看不见的列 ⇒ **当未命中**（重新生成）。
7. ⚠️ 代价必须提前说：提示词按角色裁剪 ⇒ **前缀缓存按角色分裂**（最多 5 份）。
   与采样那次不同（那里选了「有 RLS 就不带样例」来避免分裂），
   列可见性是**授权**，没有「干脆不显示整张表」以外的省法。

---

## 1. 现状：谁能看到列（今天全是「所有人」）

| 读面 | 现状 | 列 ACL 要改 |
|---|---|---|
| NL2SQL 提示词 | `schema/retriever.py:408`、`pipeline.py:147/579` | 🔴 隐藏列不进提示词 |
| 语义上下文（术语/指标） | `semantic/resolver.py:149` 直接把 `metric.expr` 拼进提示词 | 🔴 依赖隐藏列的指标整条不出现 |
| Few-shot 示例 | `pipeline.py:677` → `fewshot_retriever.retrieve_prompt` | 🔴 示例 SQL 引用隐藏列 ⇒ 跳过该示例 |
| `GET /schema` | `routes_query.py:211/234`（**无 `require_permission`**） | 🔴 `tables[].columns` 与 `ddl` 同步裁 |
| `GET /schema/preview/{table}` | `routes_query.py:409+`（批 1-5 已接治理链） | 🔴 `columns` + `sample_rows` 同步裁 |
| `GET /schema/profile` | `routes_query.py:314+` 按列算 NULL/DISTINCT | 🔴 隐藏列**连 SQL 都不拼** |
| Meta 类问答的 schema 摘要 | `routes_query.py:1001-1055` | 🔴 摘要不含隐藏列 |
| Agent `schema_describe` | `agent/tools.py:521+` | 🔴 同 `/schema` |
| Agent `schema_preview` | `agent/tools.py:558+` | 🔴 同预览 |
| NL2SQL 结果 | `pipeline.py:1181`（仅 `enable_masking` 时脱敏） | 🔴 裁列**不看** `enable_masking` |
| `POST /execute` | `routes_query.py:1383+`（现在连脱敏都没有） | 🔴 裁列 + 值 |
| `POST /metrics/query` | `routes_metrics.py:333` | 🔴 依赖隐藏列 ⇒ 与不可见同口径 404 |
| 语义缓存 | `cache/semantic_cache.py:138+` 只存 SQL | 🔴 命中后校验列可见性 |
| `POST /export` | `routes_query.py:1287+` 纯格式化（数据已在客户端） | ⛔ 不处理（不是执行面） |

> 行号只作定位线索。**实施前逐条 `grep` 复核** —— 这份表是本稿唯一容易过期的东西。

---

## 2. 红线

1. 🔴🔴 **不改共享对象**：`filter_table_info()` 返回新 `TableInfo`；
   ⛔ `table.columns.remove(...)`、⛔ 原地改 `t.columns`。
   装置必须钉住：「同一连接器实例，两个角色先后取 schema，各自看到的列正确」。
2. 🔴 **缺配置 = 零行为变化**。无文件 / `enabled=false` / `rules=[]` ⇒
   所有调用点直接返回原对象（不是拷贝后再比较）。
3. 🔴 **损坏 = 拒绝**。`ColumnAclError` 必须冒到端点（503 + 原因）；
   ⛔ 不许被 `pipeline.py` Step 1 的 `except Exception` 吞成「降级全量 DDL」——
   那条降级路径本身也必须裁剪，否则修好一半等于没修。
4. 🔴 **role 缺省 = 最严**。调用点没传 role（`""`）时，命中规则的列**一律隐藏**
   （不是「不限制」）。漏接一条调用点的表现是「少一列」，不是「多一列」。
5. 🔴 **规则只在命中时生效**（白名单模型）：没被任何规则命中的列对所有角色可见。
   命中 ⇒ 只有 `allow_roles` 里的角色可见。**`allow_roles=[]` = 谁都不给**
   （⛔ 不是「所有人」—— 与 `Metric.visible_roles` 的方向**相反**，两处都要写注释）。
6. 🔴 **`allow_roles` 里的角色名必须校验**（未知角色 400）：写错一个字母
   等于把那列从所有人眼前藏起来，而管理员会以为「已配置好」。
7. 🔴 **指标是「整条可见性」**：`metric.expr / default_filter` 里出现隐藏列 ⇒
   这个角色对这个指标回 **404**（与「不存在/不可见」同口径，⛔ 不单独报 403）。
8. 🔴 **采样不要先取后裁**：`fetch_sample` 改成**只选可见列**的投影
   （`SELECT a, b FROM t`），⛔ 不 `SELECT *` 再裁 —— 否则隐藏值仍然进了进程内存与日志。
9. 🔴 **审计记「裁了哪些列」**（列名可以进审计，与脱敏同口径；⛔ 不记值）。
10. 🔴 **不做推理防护**：分析师大可写 `WHERE id_card LIKE '110%'` 从行数推断。
    列 ACL 挡的是**直接读取**，不是统计推断。写进文档，别让人以为它能防住。

---

## 3. 配置模型

文件：`data/{tenant}/column_acl.json`（**独立文件**，理由同 `data_levels.json` 文首：
出口热路径要读它，GET 配置面要整份返回，混进 `masking.json` 会让两者互相变形）。

```json
{
  "version": 1,
  "enabled": true,
  "admin_bypass_roles": ["super_admin", "admin"],
  "updated_at": "2026-10-25T10:00:00",
  "rules": [
    {
      "id": "c1",
      "datasource": "ds1",
      "db": "",
      "table": "cases",
      "column": "id_card",
      "allow_roles": ["admin"],
      "note": "身份证号仅管理员可见"
    }
  ]
}
```

**匹配语义**

- `datasource` 空串或 `"*"` ⇒ 覆盖全部数据源（与 RLS 规则的维度一致）；
- `db` 空串或 `"*"` ⇒ 不区分库；多库模式下按 `TableInfo.db_name` 精确匹配；
- `table` / `column` **大小写不敏感**；
- 多条规则命中同一列 ⇒ **并集**（任一条允许即可见）。方向与脱敏相反：
  脱敏取最严（多脱），可见性取最宽（少藏）—— ⚠️ 因为「允许」是白名单，
  取严会让一条写错的规则把列藏掉，而取宽只是让本该藏的多露一列。
  **这条必须写死在测试里**，否则下一个人凭直觉改成「取最严」。
- `enabled=false` ⇒ 整份不生效（但仍可在界面里编辑、`GET` 能读到）。

**与其它治理层的关系**

| 层 | 管什么 | 与列 ACL 的顺序 |
|---|---|---|
| 列 ACL（本稿） | 列**在不在** | 第一步 |
| 分级脱敏（批 1-3） | 值**长什么样** | 裁列之后（只看得到的列） |
| 显式脱敏规则 | 值**长什么样** | 同上 |
| RLS | 行**在不在** | 与列 ACL 独立；RSL 在执行前注入 |
| 字段标注 | 列的**含义** | 标注块只对「本次 schema 里出现的列」注入（现有实现天然满足） |

**存储实现**（照 `RlsPolicyStore`，⛔ 不照 `DataLevelStore` 的 `_loaded` 一次读）：
安全策略改了必须**立刻生效**，用 `(mtime_ns, size, inode)` 三元组做失效
（`rls_policy.py:215-241` 的现成范式）。`DataLevelStore` 只读一次是**展示配置**的合理选择，
列权限不是。

---

## 4. 中央 helper：`utils/column_acl.py`（新文件）

```python
class ColumnAclError(RuntimeError):
    """配置文件损坏 / 校验不过。🔴 调用方必须让它冒到端点，⛔ 不许吞成「不限制」。"""

@dataclass
class AclPolicy:
    enabled: bool
    rules: list[AclRule]
    admin_bypass_roles: list[str]
    broken: bool = False
    broken_reason: str = ""

def get_acl_store(tenant_id) -> ColumnAclStore           # 每租户单例，mtime 失效
def hidden_columns(tenant_id, *, role, datasource_id, db_name, table, columns) -> set[str]
    """精确到表：返回该角色在这张表上**看不见**的列名（原大小写）。"""

def filter_table_info(tenant_id, *, role, datasource_id, table_info) -> tuple[TableInfo, list[int]]
    """返回**新** TableInfo + 保留下来的列下标。
    - 没有生效规则 ⇒ 原对象 + 全下标（零拷贝，保证「缺键=不变」）；
    - `columns` 被裁后为空 ⇒ 返回 `None`（调用方应让整张表消失）。
    ⛔ 永远不要就地改 `table_info.columns`。"""

def trim_columns(tenant_id, *, role, datasource_id, db_name, columns) -> tuple[list[str], list[int]]
    """出口用：只有列名、没有表名 ⇒ 按**跨表并集**判（任一张表藏了同名列传就藏）。
    这与 `DataLevelStore.column_levels()` 的折中同族，但方向相反：
    那里取最严（多脱敏），这里取最宽（少藏）；同名误伤登记为已知边界。"""

def trim_rows(rows, keep_indices) -> list[list]
def trim_samples(rows, keep_indices) -> list[list]   # 与列同一套下标，⛔ 别按位置重排
```

**为什么出口是「按列名并集」而不是「解析 SQL 定位表」**：
多表 JOIN + 别名 + 子查询在 v1 解析不可靠，宁可少藏一列（并集在「同名」时才是问题），
也不要用一个半准的解析器把不相干的列藏掉。二期若要精确，先解决 `to_ref` 级的表归因。

**采样的投影**：`fetch_sample(..., visible_columns: list[str] | None = None)`：
非空 ⇒ `SELECT <quote(c1), quote(c2)> FROM t LIMIT n`；空 ⇒ 不执行、回 `blocked`。
⚠️ 参数只接受**列名**，SQL 仍由本模块拼（D10 边界：⛔ 不加 `sql=` 形参）。

---

## 5. 改动点（按「先提示词、再出口」分组）

### 5.1 提示词 / 结构面（裁在源头）

| 文件 | 改法 |
|---|---|
| `schema/retriever.py::retrieve_prompt` | 加 `role` 形参（默认 `""` = 最严）；每张表 `filter_table_info`；空列 ⇒ 该表整行不出现。样例行用 `keep_indices` 同步裁（**位置对齐**，别只裁列名） |
| `api/pipeline.py` Step 1 | 把 `role` 传给 `retrieve_prompt`；**降级分支**（全量 DDL 前 15 张）同样过 `filter_table_info` |
| `api/pipeline.py` 修复提示词 | 两处 `to_prompt_text()` 都走同一 helper |
| `semantic/resolver.py` | `resolve()` 已拿 role；把「依赖隐藏列」的 metric 从 `matched_metrics` 剔除（含 expr 标识符提取，复用 `_BARE_RE` 同族写法） |
| `fewshot` 检索 | 传入隐藏列名集合，示例 SQL 命中即跳过该条（先摘单引号字面量再扫标识符） |
| `routes_query.py::get_schema` | 每个 `t` 过 `filter_table_info`；`ddl` 用过滤后的对象重建（⛔ 别调 `get_full_ddl()`） |
| `routes_query.py::_schema_summary` | 列清单来自过滤后的对象 |
| `agent/tools.py::_schema_describe` | 同上；`ctx.role` 直接用 |

### 5.2 出口面（裁返回）

| 文件 | 改法 |
|---|---|
| `api/pipeline.py:1181` 附近 | `trim_columns` + `trim_rows`，**无条件执行**（⛔ 包在 `if req.enable_masking` 里） |
| `routes_query.py::execute_sql` | 同样裁剪；审计详情追加「列权限裁列 N」 |
| `routes_query.py::preview_table` | `target.columns` 与 `sample_rows` 同步裁（用样例的 `keep_indices`）；**全隐藏 ⇒ 404**（该表对这个角色等于不存在，与指标口径一致） |
| `routes_query.py::get_schema_profile` | 在拼 `agg_parts` **之前**裁；空列 ⇒ 直接回 `columns: []` |
| `routes_metrics.py::query_metric` | 指标依赖隐藏列 ⇒ 404（在 `visible_to` 判定旁边）；结果再按并集裁一次（纵深） |
| `agent/tools.py::_schema_preview` | 采样投影 + 结果裁 |
| `cache/semantic_cache.py` 调用点（`pipeline.py:700-710`） | 命中 SQL 过 `hidden_columns` 扫描 ⇒ 命中则 `cache_result = None`（走 LLM 重新生成）。⛔ 不改缓存键（RLS 设计那条红线的同款理由） |

---

## 6. 管理面

**端点**（`api/routes_column_acl.py`，前缀 `/api/v1/column-acl`）：

- `GET /api/v1/column-acl` —— 整份配置 + `exists` / `broken` / `broken_reason`
  （⚠️ 损坏也回 200 + 原因，照 `routes_rls.py:44-52`；否则界面只能显示「加载失败」）。
  权限 `require_permission(request, "masking_config")`。
- `PUT /api/v1/column-acl` —— **整份覆盖写**，必填 `enabled` / `rules`（缺键 400，
  ⛔ 不把缺键当空数组：`skills` 误发 `[]` 的坑）。校验：
  - `allow_roles` 非空且每个角色都在 `get_role_level` 已知集合里；
  - `table`/`column` 非空；表/列在该数据源 schema 里**存在**（不存在不拒，只回 warning —— 
    多库/未选库时内省可能拿不到，硬拒会让配置根本存不进去）；
  - 写审计（规则增删 + 开关）。
- 🔴 **必须在 `cost/store.py::NON_MODULE_ROUTES` 里登记 `/api/v1/column-acl`**，
  否则 `test_module_routes_coverage` 红（字段标注/RLS 两批就漏过这一次）。

**前端入口**（回答「用户从哪点进去」）：

- 主入口：**数据地图弹层每列「编辑」**（字段标注已经在那里，列权限是同一类列级元数据）
  —— 弹层里加一组「可见角色」多选；未配置 = 全角色可见。
- 次入口：数据地图工具栏「列权限」，打开规则总览（表格 + 删除 + 导入/导出）。
- ⛔ 不新开 tab、⛔ 不塞进 `mask-config-modal`（那是**值脱敏**，语义不同，混在一起
  会让用户以为「勾了可见角色就自动脱敏」）。

---

## 7. 装置（`tests/test_column_acl.py`）

| # | 判据 | 变异（应红） |
|---|---|---|
| C1 | 无配置文件 ⇒ 所有读面结果与今天逐字节相同 | `hidden_columns` 缺文件时返回全列 |
| C2 | 🔴🔴 两个角色先后取 schema，连接器缓存对象**没被改**（各自正确） | `filter_table_info` 原地 `table_info.columns = kept` |
| C3 | 隐藏列不进提示词（`retrieve_prompt`） | 删掉 prompt 里的 filter 调用 |
| C4 | 出口裁列（NL2SQL 行与列都少一列） | 出口只裁 `columns` 不裁 `rows`（**列行错位**） |
| C5 | `enable_masking=false` 时仍然裁列 | 把裁剪包进 `if enable_masking` |
| C6 | 空列 ⇒ 表整张消失（`/schema` 无该表；预览回 **404**，与「不可见=不存在」同口径） | 保留空表壳 |
| C7 | 样例行与裁后的列**位置对齐**（裁中间列后值不串位） | 只裁列名、样例行原样 |
| C8 | 配置文件损坏 ⇒ 503 + 原因（⛔ 不是 200 全列） | `except` 分支返回空 `hidden` |
| C9 | 语义缓存命中但 SQL 引用隐藏列 ⇒ 重新生成（LLM 被调用） | 去掉命中后的可见性扫描 |
| C10 | 指标 expr 依赖隐藏列 ⇒ 404（不是 200 空结果） | 只裁结果列、仍回 200 |
| C11 | `allow_roles=[]` ⇒ 除旁路角色外谁都看不见 | 空列表按「所有人可见」处理 |
| C12 | 未知角色名 ⇒ PUT 400 | 跳过角色校验 |
| C13 | `allow_roles` 多条命中取**并集** | 改成取交集 |

> 变异最少 10 条，每条必须挂到具体用例；**C2 / C4 / C7 是本稿的三条命门**，
> 它们对应的都是「看着对、实际错位/越权」的形态。

---

## 8. 工时

| 项 | 人日 |
|---|---|
| `utils/column_acl.py`（store + 匹配 + 三个 helper） | 1 |
| 提示词面 6 处 + 出口面 7 处 | 1.5–2.5 |
| 管理面（2 个端点 + `NON_MODULE_ROUTES` + 审计） | 0.5–1 |
| 前端（列编辑弹层 + 规则总览 + 前后端对齐） | 1–2 |
| 装置（13 条 + ≥10 变异） | 1–1.5 |
| 文档 / 验收 | 0.5 |
| **合计** | **5.5–8.5 人日** |

分两批交付更稳：**批 A** = helper + 提示词面 + 出口面 + 装置（4–6 人日，无 UI，
靠 JSON 配置即可用）；**批 B** = 管理面 + UI（1.5–2.5 人日）。

---

## 9. 验收（手工，curl）

1. 写一条 `cases.id_card` 仅 `admin` 可见的规则；
2. 用 analyst 调 `GET /api/v1/schema` ⇒ 没有 `id_card`（`columns` 和 `ddl` 都没有）；
3. analyst 问一个需要 `id_card` 的问题 ⇒ 生成的 SQL **不含**该列；
4. analyst 调 `POST /api/v1/execute` 执行 `SELECT id_card FROM cases` ⇒
   `columns=[]`、`rows=[]`（列被裁），审计里有「列权限裁列」；
5. analyst 调 `/schema/preview/cases` ⇒ `columns` 与 `sample_rows` 列数一致、无串位；
6. 用 admin 重复 2~5 ⇒ 与今天一致（旁路生效）；
7. 故意写坏 `column_acl.json` ⇒ 上述读面回 503 且原因可读；`PUT` 能修回来；
8. 开关 `enabled=false` ⇒ 全部恢复原样（不需要重启）。

⚠️ 改完 `.py` 请重启 :8000（无 `--reload`）。

---

## 10. 明确不做 / 已知边界

- ⛔ **不做推理防护**（见红线 10）；
- ⛔ **不做表级 ACL**（表可见性已有「业务表白名单」；本稿只管列）；
- ⛔ **不改 RLS / 脱敏 / 成本防护 / 缓存键**；
- ⛔ **不处理 `/export`**（纯格式化）；
- ⚠️ **同名列跨表共用规则会误伤**（出口只有列名）—— 与分级/标注同族，登记不修；
- ⚠️ **提示词前缀按角色分裂**（最多 5 份）—— 授权面的必要代价；
- ⚠️ **`/schema` 与 `/schema/profile` 仍无 `require_permission`**
  （见 `preview-sample-governance-design.md` §9：先确认为设计，别顺手补门）；
- ⚠️ **视图与采集「总表」**：视图的列同样适用规则；但采集写侧的字段映射不受影响
  （不是读面）。

---

## 11. 要拍板的两个岔路口

1. **规则粒度**：只支持「列 → 可见角色」，还是也要「列 → 最低角色等级」
   （`min_role_level`，与分级阈值同款）？推荐**只做角色名** —— 角色等级是全局标量，
   而本仓的多处 ACL（`Metric.visible_roles`）都是角色名单，一致比灵活重要。
2. **批 A / 批 B 是否合并交付**？推荐分开：批 A 用 JSON 就能上线并验证权限正确性，
   UI 晚一批不阻塞安全收益。
