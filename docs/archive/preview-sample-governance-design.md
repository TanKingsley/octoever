# 采样数据治理收口（批 1-5）

> 状态：✅ **§1~§6 全部落地**（2026-10-25，未提交；
> `tests/test_sample_governance.py` 18 条 + `test_schema_retriever.py` 1 条 / **9 变异实测红**）。
> §6 按 **(a)** 实施：有 RLS 策略覆盖的数据源，提示词不带样例行。
>
> **落地时的三处落实**：① `fetch_sample` 用 `execute_async`（不阻塞事件循环）；
> ② 脱敏失败 **fail-closed**（不返回行），与 §2 红线一致，与 `routes_metrics` 的 fail-soft 不同；
> ③ `/schema/preview` 响应**新增** `sample_error` / `rls_applied` 两个键（前端可忽略），
> 目的是让「采样失败」与「这张表没数据」不再同形。
> 起因：批 1-4 落地后复盘，`/schema/preview` 是 RLS 设计稿自己登记的**唯一未覆盖读路径**
> （`docs/archive/rls-design.md` §8 表格）。核查后发现真实缺口**比那一行大**：
> 采样数据有**三个消费方**，且共用的缓存是**空间级单例**。
> 本文所有判断均带 `文件:行号`，行号只作定位线索。

---

## 0. 结论先行

1. 🔴 **`/schema/preview` 的三条治理全绕**：RLS、出口脱敏、成本防护，一条都没走。
   它不是「RLS 少接一个口」，而是**采样 SQL 根本不在执行链上**。
2. 🔴🔴 **`_sample_cache` 是空间级单例、键只有表名**（`db/connector.py:150`），
   而连接器按「空间/数据源/库」缓存（`api/deps.py:127-133`，docstring 明写「空间级单例」）。
   ⇒ 只要把 RLS 注入塞进现在的采样路径，**A 用户过滤后的行会被 B 用户读到**。
   这是「修完看着对、其实更危险」的形态，**不能只加一行 `apply_rls`**。
3. 🔴 **同一份采样数据还有两个消费方**（不只是 REST 预览）：
   - Agent 工具 `schema_preview`（`agent/tools.py:593/596`）—— 模型看到的样例行；
   - Schema 检索 → **样例进提示词**（`schema/retriever.py:396/398` → `api/pipeline.py:557`），
     默认每表 2 行（`config.py:119` `schema_sample_rows: int = 2`）。
   后者的「该怎么治」是一条**产品取舍**（见 §6），本文**只给建议、不擅自决定**。
4. ✅ **`assets:read` 那条不是漏洞**，不改代码。`scope` 只收窄、不放宽；
   `/api/v1/admin/catalog/*` 本来就走 `_require_admin`（`admin/asset_routes.py:50` →
   `admin/routes.py:42-50`，只认 `admin`/`super_admin`）。要为机器凭据读资产，
   必须签发**绑管理员用户**的 key —— 这是权限模型的正确结果，不是缺陷（见 §5）。

---

## 1. 现状对照（谁走了治理，谁没走）

| 读入口 | 执行者 | RLS | 出口脱敏 | 成本闸 | 采样缓存 |
|---|---|---|---|---|---|
| `POST /query`（pipeline） | `executor` | ✅ | ✅ `pipeline.py:1181` | ✅ `executor.py:366` | — |
| `GET /schema/profile`（聚合统计） | `executor` | ✅ 已注入（`routes_query.py:357-372`） | ⛔ 不需要（只有计数） | ✅ | — |
| `GET /schema/preview/{table}` | **connector 直连** | ⛔ | ⛔ | ⛔ | 🔴 **表名做键** |
| Agent 工具 `schema_preview` | **connector 直连** | ⛔ | ⛔（它本来就返回给模型） | ⛔ | 🔴 同一份缓存 |
| `SchemaRetriever.retrieve_prompt` → 提示词 | **connector 直连** | ⛔ | ⛔（提示词不脱敏） | ⛔ | 🔴 同一份缓存 |
| `POST /metrics/query`（批 1-4） | `executor` | ✅ | ✅ `routes_metrics.py:282` | ✅ | — |

> `routes_query.py:365-366` 的注释自己写着：「`/schema/preview` 的采样 SQL 在 connector
> 内部执行、本批**未覆盖**」。本文就是补这一行下面那半句。

---

## 2. 红线

1. 🔴🔴 **采样缓存不得跨用户复用**。修法只有两条：键里加「策略指纹 + 角色档位」，
   或者**这两条用户面出口干脆不用共享缓存**。⛔ 绝不允许「注入 RLS + 复用原缓存」。
2. 🔴 **脱敏在返回前做**，用与查询出口同一个函数
   `get_masker(tenant).apply_with_report(columns, rows, role_level=get_role_level(role))`
   （范式见 `api/routes_metrics.py:282`）。⛔ 不要在执行前「过滤列」——列名本身也是元数据。
3. 🔴 **采样 SQL 走 `executor`**，这样只读校验与成本闸顺带生效。
   ⚠️ 但**别把成本闸当成主要收益**：`SELECT * FROM t LIMIT 5` 的根节点有 `LIMIT`，
   三条判定里第三条就不成立 ⇒ 成本闸在这里基本不会拦（判定见 `executor.py:427+`）。
   写进文档是为了避免下一个人误以为「补了成本闸就防住了大表」。
4. 🔴 **连接层不许 import 策略层**。`db/connector.py` 不能依赖 `utils/rls_policy` /
   `utils/data_masking`（会把「连接」与「治理」焊死，且 `schema/`、`agent/` 都会被动继承）。
   ⇒ 治理一定发生在**调用方**，或者一个**新的、显式接收 role 的采样服务**。
5. 🔴 **表名白名单不能退化**：现有两道（`routes_query.py:422/434` 在已算好的表清单里匹配、
   `connector.py:437` 的标识符正则）。改造后两道都还在。
6. ⚠️ **采样失败保持 fail-soft**：现在异常吞掉、返回空样例（`connector.py:449-453`）。
   ⛔ 不要改成 500 —— 预览失败不该让整个屏白掉；但**要记一条 warning**（现状已有）。

---

## 3. 方案对比

| 方案 | 做法 | 判定 |
|---|---|---|
| A | 在 `connector.get_table_sample()` 里加 `role`/`policy` 参数并注入 RLS | ⛔ 违反红线 4；且 `retriever` / `agent` 都得跟着改签名 |
| B | 新增 `utils/sample_rows.py::fetch_sample(tenant, role, datasource, db, table, limit)`：**自己拼 SQL → `apply_rls` → `executor.execute` → 脱敏**，两个用户面出口改调它 | ✅ **推荐** |
| C | 保留连接器采样，只把缓存键改成 `(table, policy_fp, role_level)` | 🟡 折中：仍绕 executor；且要往连接层传策略指纹 |

**推荐 B**，理由：治理链与查询完全同形（同一套 `apply_rls` / `executor` / masker），
新代码只有一个函数，连接器**一个字都不用改**（`retriever` 路径的行为保持原样，
直到 §6 的产品取舍拍板）。

### 3.1 函数形状

```python
# utils/sample_rows.py（新文件）
def fetch_sample(*, tenant_id, username, role, datasource_id, db_name,
                 qualified_name, limit=5) -> tuple[list[list], list[dict]]:
    """取样例行并走治理链。返回 (rows, columns) —— 调用方自己决定怎么呈现。

    1. qualified_name 必须是**调用方已从表清单里匹配出来的那个**（这里不做白名单，
       只做标识符校验 —— 白名单是调用方的职责，两道都在）。
    2. apply_rls(...) —— blocked ⇒ 抛 HTTPException(403)（与查询同文案风格）。
    3. executor.execute(...) —— 失败 ⇒ 返回 ([], columns) + warning（fail-soft）。
    4. apply_with_report(..., role_level=get_role_level(role)) —— 出口脱敏。
    """
```

> ⚠️ **不要缓存**（v1）。理由：preview 是人工点击触发的单次查询，`LIMIT 5` 代价可忽略；
> 一旦要加缓存，键**必须**含策略指纹，否则回到红线 1。实测确有一张表预览很慢再加，
> 且加的时候要连**缓存失效**一起设计（改策略后旧缓存不能继续喂人）。

### 3.2 两个调用点

- `routes_query.py:407 preview_table` → 两处（单库 `:440` / 多库 `:428`）改为 `fetch_sample`，
  返回结构不变（`sample_rows` / `sample_count` / `columns` 三键保持），⛔ 前端不用改。
- `agent/tools.py:593/596 _schema_preview` → 改为 `fetch_sample`，`ctx` 里有用户身份
  （已核实：`ctx.username` / `ctx.role` / `ctx.tenant_id`，见 `agent/tools.py:169` 的用法）。
  ⚠️ 工具的失败语义要保留：取数失败 ⇒ 返回 `rows=[]` + `sample_note`，⛔ 不要抛给模型。

---

## 4. 装置（每条判据配 red node）

新增 `tests/test_sample_governance.py`：

| # | 判据 | 变异（应红） |
|---|---|---|
| S1 | 有 RLS 策略时，两个角色的 `sample_rows` 不同 | 去掉 `apply_rls` 调用 |
| S2 | RLS 命中阻断（fail-closed 文件损坏）时返回 403 且**执行器未被调用** | `blocked` 分支改成直接往下走 |
| S3 | 分级策略把敏感列掩码后，`sample_rows` 里看不到原值 | 去掉 `apply_with_report` |
| S4 | `role_level` 传的是真实角色（不是写死 100） | 把 `get_role_level(role)` 改成常量 `100` |
| S5 | 两次不同角色的调用**不共享结果**（先建用户 A 查一次，再用户 B 查一次） | 给 `fetch_sample` 加 `lru_cache` 不分键 |
| S6 | 非法表名（`"; DROP"`）被拒 | 去掉标识符校验 |
| S7 | 执行器收到的 SQL 是 **RLS 注入后的那句** | 回显注入结果但执行原句（照 `test_metrics_api` 的写法） |
| S8 | 采样 SQL 失败时返回空样例 + 200（不是 500） | 把异常改成 `raise` |

> S7 是批 1-4 那条教训的复用：只看响应里的 `sql` 字段会放过「回显注入结果、执行原句」。

---

## 5. `assets:read` —— 结论：不改代码

- `utils/api_scopes.py:32` 把 `assets:read` 映射到 `/api/v1/admin/catalog/`，
  而这个前缀下的每个端点都走 `_require_admin`（`admin/asset_routes.py:50`）。
- 所以「机器 key 拿 `assets:read` 读不到资产」是**两层门正确叠加**的结果：
  scope 是**收窄**，角色门是**授权**。⛔ 不要为了「让 scope 有用」而放宽角色门 ——
  那是拿 scope 当权限系统，正是 `api_scopes.py` 文首明确禁止的用法。
- **该做的只有一件事**：在 API Key 的创建界面/文档里写清
  「`assets:read` 需要该 key 绑定到管理员用户，否则 403」。
- 如果将来真要面向**数据消费方**开放资产元数据，那是一条独立产品决策
  （新端点 + 分级过滤 + 是否展示表名本身），**不是本次补洞**。

---

## 6. 提示词里的样例行（`retriever` 路径）—— 需要拍板，本文不决定

`SchemaRetriever.retrieve_prompt()`（`schema/retriever.py:383-402`）把每表
`schema_sample_rows`（默认 2）行样例拼进 schema 提示词（`api/pipeline.py:557`）。
这里有三个约束互相拉扯：

1. **正确性**：提示词里的样例行同样绕 RLS ⇒ 模型可能看到并复述用户看不见的行；
2. **提示词缓存**：前缀缓存的成本取决于「多少 token 是新的」（见记忆 `prompt-cache-prefix-order`），
   样例按角色变化 ⇒ **每个角色一份前缀**，跨用户命中率下降；
3. **召回质量**：掩码后的样例常常失去教学价值（日期掩成 `***`、金额掩成 `0`）。

三个选项：

| 选项 | 做法 | 代价 |
|---|---|---|
| (a) **有策略的空间直接带 0 行样例** | 采样前判「本空间是否存在任何 RLS 策略」，有则不采样 | 提示词质量轻微下降；实现最省（一行判空） |
| (b) 样例按角色注入 RLS | 把 role 一路传进 retriever | 提示词前缀按角色分裂；`SchemaRetriever` 要多两个字段 |
| (c) 维持现状 | 登记为已知缺口 | 每一问的提示词都可能带别人的行 |

**选 (a)**，理由：`schema_sample_rows` 本来就是可调项（`0` = 不带样例），
说明「没有样例也能用」是本仓已接受的形态；而 (b) 的代价刚好撞在**成本红线**上。

✅ **已落地**（`utils/sample_rows.py::rls_restricts_samples` + `schema/retriever.py::retrieve_prompt`）：

- 判据是「**这个数据源**有没有生效规则」—— 规则带 `datasource` 维度，
  只在 ds1 上有策略时 ds2 照常带样例（⛔ 不一刀切到全空间）；
  `datasource=""` 或 `"*"` 视为覆盖全部；
- 🔴 **策略文件读不出来 ⇒ 按有策略处理**（fail-closed）：宁可少两行样例；
- 触发时打一条**每 (租户,数据源) 一次**的 info 日志（别每问都刷）。

---

## 7. 工时

| 项 | 人日 |
|---|---|
| `utils/sample_rows.py` + 两个调用点 | 0.5 |
| `tests/test_sample_governance.py`（8 条 + 8 变异） | 0.5–1 |
| 文档/待办登记 | 0.2 |
| **合计** | **1–1.5** |

§6 拍板后另算（(a) 约 0.3 人日，(b) 约 1–2 人日）。

---

## 8. 验收（手工，curl）

> 需要真实策略文件与分级配置；建议在一个测试空间做。**改完 `.py` 请重启 :8000**（无 `--reload`）。

1. 写一条 RLS 策略（例如 `orders.region = 用户所在辖区`），用两个不同辖区的用户各调
   `GET /api/v1/schema/preview/orders`，断言 `sample_rows` 不含对方辖区的值；
2. 把某列标成高等级，用低等级角色 preview 该表，断言该列在 `sample_rows` 里被掩码；
3. 故意写坏策略文件，断言 preview 返回 403 且**没有**执行 `SELECT`（日志里无采样记录）；
4. Agent 侧：让模型调一次 `schema_preview`，TracePanel 里的工具出参不含对方辖区的值。

---

## 9. 顺带发现（登记，不在本批做）

- 🔴 **`/schema/preview` 与 `/schema/profile` 都没有 `require_permission`**：
  整个 `api/routes_query.py` 只有一处（`:1423`，在别的端点里）。⇒ 任何已认证用户
  （含 viewer）都能内省**任意表结构**。这可能**本来就是设计**（viewer 要能看表结构才能提问），
  但在补齐之前必须写成明确结论 —— 否则下一个人会当成漏掉的门再补一次，
  进而让前端 403。**建议在待办清单里写成「确认这是设计」，而不是「待修」。**
- ⚠️ `connector._sample_cache` 的失败结果也会缓存 5 分钟（`:452/475`）—— 这是**有意**的
  （防止失败重试打爆库），本批不动。

---

## 10. 明确不做

- ⛔ 不改 `db/connector.py`（保持连接层无治理依赖）；
- ⛔ 不改 `utils/api_scopes.py` 的映射（§5）；
- ⛔ 不动 `retriever` 路径（等 §6 拍板）；
- ⛔ 不给 `api_scopes` 加「资产只读新端点」；
- ⛔ 不清理 `_sample_cache` 本身（`retriever` 还在用）。
