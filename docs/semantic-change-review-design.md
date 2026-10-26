# 语义层变更：草稿 / 审核 / 版本快照与回滚（O-7 后半 + O-8）

> 状态：**✅ 已落地**（2026-10-26；批 A `1a3d014f` · 批 B `a7d08e80` · 批 C 前端；均未推）
> ⚠️ 与本文三处**刻意不同**：① 追加式表**不做**幂等键（版本号是算出来的，没有外部版本号可撞）；
> ② 权限拆成「提交 60 / 审核 100」，**未**再拆出「发布」点（`published` 是字段不是动作）；
> ③ 审计用 `diff_summary` 文本，⛔ 不新增 delta 列。理由见 [`pending-worklist.md`](pending-worklist.md) §O-8。
> ⚠️ 界面零验证 ⇒ 验证债 **#315**。迁移 `a3c4d5e6f7b8`（本地 alembic 托管需 `upgrade head`）。
> 覆盖：账本 [`pending-worklist.md`](pending-worklist.md) §O-7 的第 3/4 项（草稿态、审核上线）
> 与 §O-8 全部（版本快照、回滚、编辑/审核/使用分离）。
> 前置已落：导入试跑与冲突闸门 —— [`semantic/import_plan.py`](../src/octoever/semantic/import_plan.py)（`ab358fb0`）。

---

## 0. 一句话结论

**同一张表、同一条链**：把「编辑」「导入」「回滚」都写成**追加式的变更记录**（`semantic_revisions`），
待审的改动**只存在于这张表**、不进正式三表；审核通过才落到正式三表；回滚 = 再追加一条
「把某版本的内容再应用一次」的记录。⇒ 草稿态、审核流、版本快照、改前改后审计，**四个需求一次满足**。

---

## 1. 先纠正一处前提：「值域编码唯一」本仓没有这个实体

O-7 第 2 项里剩下的「值域编码（`standard_code`）跨实体唯一」：全仓 grep 只有
[`semantic/conflicts.py:123`](../src/octoever/semantic/conflicts.py#L123) 的 `find_dup_codes`，
而**模型里根本没有 `standard_code` 列**（`models/semantic.py` 四张表逐列看过）。
那个函数的 docstring 自己写着「字段哪天真加上，这段自动开始工作」—— 也就是说它今天恒返回 `[]`。

⇒ 这一项不是「加个唯一校验」，而是**新建一个实体**（值域/枚举编码字典：表 + 迁移 + 导入导出 +
界面 + 与列标注 `enum_values` 的关系）。**建议从账本删掉**，真要做另立一条。本设计**不含**它。

✅ **已裁决（2026-10-26）：不做**，已记入账本 §4「明确不做」—— 真实需求（同名不同叫法共享一套取值）
已由字段标注的枚举值 / 值域覆盖，没有消费者。⚠️ `find_dup_codes` **留着当钩子**，⛔ 别当死代码删。

---

## 2. 现状（决定形状的三条事实）

| 事实 | 证据 | 对设计的影响 |
|---|---|---|
| 正式三表**没有任何历史** | `models/semantic.py` 只有当前值；`update_term/update_metric` 直接 `setattr` + commit | 快照只能**从设计这一刻起**才有；历史改动无法补 |
| 「草稿」这个概念**已存在一半** | `Metric.published=False` ⇒ 仅 `level>=40` 可见（[`store.py:89`](../src/octoever/semantic/store.py#L89)） | ⛔ **别把它当审核流**：那是「发布/不发布」的可见性，不是「改了还没批」 |
| 提示词只认正式三表 | [`resolver.py:52/60`](../src/octoever/semantic/resolver.py#L52) 逐条遍历 `self._store.terms/metrics`（⚠️ `store.py:69` 的注释叫它 `to_prompt`，实际函数名是 `resolve` / `_build_prompt`） | 待审改动放独立表 ⇒ **天然不进提示词**，不需要额外闸门 |
| 用户服务器是 `create_all` 模式，本地是 alembic 托管 | 见 `models/semantic.py` 里三处 `ensure_*` 的注释 | **新表**在服务器由 `create_all` 建（要 import 到 `models/base.py`），本地要写 alembic 迁移 |

---

## 3. 存储形状

### 3.1 新表 `semantic_revisions`（不入正式三表、不加列）

照「模板版本」的结论：**独立表，不给正式三表加列**（P1-1 同样选择）。

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | Integer PK autoincrement | 追加序 |
| `tenant_id` | String(64) index | |
| `entity_kind` | String(16) | `term` / `metric` / `relation` |
| `entity_id` | String(8) index | 正式三表的主键；**新建时先占好 id**（审核通过就用它落地） |
| `action` | String(16) | `create` / `update` / `delete` |
| `status` | String(16) index | `pending` / `approved` / `rejected` / `superseded` |
| `payload` | JSON | 目标状态**全量**（不是 diff）；`delete` 时是 `{}` |
| `before` | JSON nullable | 提交那一刻正式表里的值（`create` 为 NULL）——**改前改后**与冲突检测都靠它 |
| `batch_id` | String(32) nullable | 同一次导入的若干行共用一个；也用于「整批通过/驳回」 |
| `source` | String(16) | `ui` / `import` / `rollback` |
| `note` | String(256) | 提交说明 / 回滚注记（`回滚到 r12`） |
| `submitted_by` / `submitted_at` | String(64) / DateTime | |
| `reviewed_by` / `reviewed_at` / `review_note` | 同名 | 驳回理由必填（见 §6.4） |

**唯一约束刻意不加**：同一实体可以有多条历史版本（这是功能，不是脏数据）。

### 3.2 两条状态机

```
提交 ─→ pending ─┬─ 通过 ─→ approved（同事务写正式三表）
                 ├─ 驳回 ─→ rejected（正式表不动；记录永久保留，可查可再提交）
                 └─ 被新提交覆盖 ─→ superseded（同一实体的旧待审条目自动让位）
```

🔴 **`superseded` 不是可选项**：同一实体连改三次，第一条不该在审核列表里还挂着 ——
否则审的人会同时看到 v2 和 v3，点「通过」的顺序决定线上是什么（本仓最恨这种不确定）。

### 3.3 版本号

版本 = **该实体 `status='approved'` 的条目数**（`r1, r2, …`），不另存列：
- 与 `Metric.version`（**口径版本号，自由文本**，如 `v1.2`）**不是一回事**，⛔ 别合并。
- 展示时合成 `r3 · 2026-10-26 14:02 · 张三`，人能对上。

---

## 4. 流程

### 4.1 编辑（review 关 —— 今天的行为，逐字节不变）

```
保存 → 写正式三表 → 同时追加一条 status=approved 的 revision（source=ui）
```
⇒ 即使不开审核，**从这一刻起就有历史和改前改后**（O-8 的诉求，且堵上「审计无改前改后」那条缺口）。

🔴 追加 revision 失败**不许**让保存失败（fail-soft，只记日志 + 计数）：历史是附带收益，
不是保存的前置条件。⚠️ 反过来也不行 —— 正式表写失败时**⛔ 不许**留下一条 approved 记录。

### 4.2 编辑（review 开）

```
保存 → 只写 semantic_revisions(status=pending, before=<提交时正式表的值>)
     → 界面上该条目显示「有改动待审核」（正式表仍是旧值）
审核 → 通过：同事务把 payload 写进正式表 + status=approved
     → 驳回：status=rejected + review_note（必填），正式表不动
```

**谁能审**：新增权限键 `semantic_review`（✅ **已拍板 2026-10-26：100 = admin+**）；提交照旧 `semantic`（60 = analyst+）。
🔴 若日后抬到 200，**两处同改**：`permissions.py` 的键值 **和** `revisions.needs_review` 的 `actor_level < 100`
（后者是「超管自己提交直接生效」的门；只改权限表会让 admin 提交即生效却无权审别人的改动）。
⚠️ 已有的 `review` 键（60）是**抽取审校记录**那个模块的，⛔ 不要复用，否则「谁能审口径」被
另一个模块的角色策略顺手放宽。

管理者（admin/super_admin）自己提交的改动**仍然要审**吗？→ **不用**：同一个人既是提交者又是
审核者，审核流就名存实亡。判据：`get_role_level(role) >= 100` 的提交**直接 approved**，
但**照样记 revision**（历史一致，只是跳过 pending）。

### 4.3 导入

- 预览（已落，`?preview=1`）不变。
- 真导入：review 关 ⇒ 每行一条 `approved` revision，共用一个 `batch_id`；
  review 开 ⇒ 每行一条 `pending`，`source=import`、共用 `batch_id`，界面上「本批 N 行待审核」。
- 🔴 冲突行**仍然不落库**（沿用 `plan_import` 的判定），它们连 revision 都不生成 ——
  否则审核列表里会混进「注定通不过的草稿」，审核的意义就没了。

### 4.4 回滚

```
点「回滚到 r3」→ 追加一条 revision：action=update, source=rollback,
                 payload=r3.payload, before=当前值, note="回滚到 r3"
             → review 关：直接 approved 并落地；review 开：进 pending
```

🔴 **⛔ 不是 DELETE 历史、也不是把 `approved` 改回 `pending`**：历史是账本，
「回滚」是一次新的变更（与「模板回滚=新版本+自留档」同一口径）。这样回滚本身也留痕、也可再回滚。

回滚到某版本的**删除前**状态同样成立：`delete` 的 revision 里 `payload` 是 `{}` 但
**`before` 有旧值** ⇒ 恢复 = 追加 `action=create`、`payload=那一版的 before`。

### 4.5 与技能包（`pack_id`）的关系

包安装/卸载**不走审核、不记 revision**（范围外）：
- 包是「平台发的货」，不是人在编辑口径；
- 它们已有的准入门是 `manifest` 校验与 `pack_id` 卸载判据。
⚠️ 但因此 **回滚不能跨越一次包卸载**：卸载把行删了、revision 里没有它的删除记录 ⇒
回滚到更早的版本会把这个行复活，而它引用的表可能已经不在了。⇒ 回滚前跑一次悬挂检测，
**只提示不拦**（与 O-10#3 同一口径）。

---

## 5. 接口

| 端点 | 权限 | 说明 |
|---|---|---|
| `GET /semantic/revisions?kind=&entity_id=` | `semantic` | 某条目的版本列表（含 pending），按 id 倒序 |
| `GET /semantic/revisions/pending` | `semantic_review` | 待审列表（含 `batch_id` 分组） |
| `POST /semantic/revisions/{id}/approve` | `semantic_review` | 通过；同事务写正式表 |
| `POST /semantic/revisions/{id}/reject` | `semantic_review` | 驳回，`note` **必填** |
| `POST /semantic/revisions/{id}/rollback` | `semantic` | 追加回滚条目（review 开则进 pending） |
| `POST /semantic/review` | `semantic_review` | 开/关本空间审核（body `{enabled}` **必填**）；返回落库后的 `review_enabled` + `pending_count` |

⚠️ 端点前缀留在 `/semantic/` 下（**不要**新开一级），否则模块开关关掉时它还在。

**响应形状**：`payload`/`before` 原样回给前端做「改了什么」的对比；⛔ 不要在后端拼人话 diff
（前端已有字段级并对，且后端拼的文案改一次要回归一次）。

---

## 6. 实现要点与坑

### 6.1 冲突检测（并发编辑）

审核通过前必须做一次 **CAS**：
```
正式表当前值 != revision.before  ⇒ 409，把「谁先改了什么」说出来，⛔ 不静默覆盖
```
这就是本仓三态 CAS 的同一思路，只不过对象是「一条语义条目」。

### 6.2 `entity_id` 先占好

新建条目在**提交时**生成 id（8 位 hex，与现有一致），revision 与将来落地行共用。
否则「同一条待审改动」没法与正式行对上，版本列表也会断。

### 6.3 review 开关

`Tenant.config["semantic_review"]`，**缺键=关**（与「方案」`scenario` 同一口径，
与 ① 的能力门控相反）。理由：默认开 = 所有人的保存突然变成「待审核」，是**破坏性变更**，
而这条需求本身是治理增强、不是安全边界。

**入口**（原本缺，2026-10-26 补）：语义层配置弹层工具条末尾一颗「口径审核：开/关」勾选框，
门 `semantic_review`（admin+ 才看得见）。⇒ 答得出「用户从哪点进去」，⛔ 不必再手写库。
🔴 写 `Tenant.config` 必须**读-改-写整包 + 按租户共享锁 + 行锁**
（`utils/tenant_config_store.py` 那一套）——整块替换会静默抹掉爬虫/数据源/智能调度的子键。
⚠️ 关掉开关**不清 pending**：那条待审是在开着的时候提交的，清掉就再没人找得到。

### 6.4 驳回理由必填

没有理由的驳回 = 提交者不知道该怎么改。`note` 空 ⇒ 400。

### 6.5 迁移三条腿

1. `models/semantic.py` 加 `SemanticRevision`（模块已被 [`models/__init__.py:12`](../src/octoever/models/__init__.py#L12)
   的 `from . import semantic` 导入 ⇒ `Base.metadata` 自动带上，`create_all` 会建表；
   **不需要**再往 `base.py` 的 import 列表里加 —— 那里加的是 `ensure_*` 加列函数的调用点，与本表无关）。
   ⚠️ 仍要补一条**判据**钉住「这张表在 `Base.metadata.tables` 里」：漏 import 时的症状是
   「服务器上表不存在 ⇒ 一保存就 500」，而本地 alembic 模式会**掩盖**它。
2. alembic 迁移一条（revision id **先 grep 全目录**确认没撞），`downgrade` 只 drop 这张新表；
3. 本地是 alembic 托管、服务器是 `create_all` ⇒ **两条腿都要**，别只写迁移。

### 6.6 不进提示词，也不需要额外闸门

`resolver.resolve()` 只读正式三表的 `store.terms/metrics/relations` ⇒ pending 天然不可见。
⚠️ 判据②要**喂真 resolver**（`_build_prompt` 输出逐字节比对），⛔ 别只断言「表里没多行」——
那测的是存储，不是提示词。
🔴 **不要**给正式三表加 `status` 列来实现草稿 —— 那会让每一条读路径都必须记得过滤，
漏一处就是「草稿进了提示词」且没有任何报错。

### 6.7 前端落点

- 编辑弹层的保存按钮：review 开 ⇒ 文案「提交审核」+ 页内提示「已提交，正在用的口径暂时不变」；
- 版本历史：编辑弹层里一个「历史 · r3」链接 ⇒ 面板列出条目（时间/人/动作/状态）+「回滚到此版本」；
- 待审核：语义层弹层工具条一颗「待审核 N」，点开面板（照「体检」`lintOpen` 的范式，
  **不新开 tab、不加新页面**）。⛔ 页内提示，不用 toast。
- 审核开关：「口径审核：开/关」勾选框（同一条工具条末尾，门 `semantic_review`）。

🔴 **三条前端坑（落地时踩到）**：

1. 标题行⛔ **别用 `float:right`** 摆「历史 · rN」与 ✕：浮动不占父框高度 ⇒ 两个键溢出到父框下沿，
   正下方的输入框在绘制顺序上压在它们之上 ⇒ **点历史键落在输入框上**（表现为「点不动」），
   且顺序被反转成「✕ 历史」。改成 flex + `margin-left:auto` 一组。
2. 历史/待审面板渲染在弹层正文**顶部**，而「历史」键在第 N 张卡片的表单上 ⇒ 打开后不滚过去
   就是「点了没反应」⇒ `scrollIntoView({block:'nearest'})`。
3. ⛔ **别把表单留在原地**（原先新增走「持续新增」：清空字段但不收起）：审核开时待审条目
   **不会**出现在列表里，屏幕上只剩一个空表单 + 「已提交」⇒ 看着像没存上。保存成功后一律
   `resetForm()` 收起；提示走工具条下方的 `saveNotice`，不随表单消失。

---

## 7. 判据（每条配一个必红变异）

| # | 判据 | 变异 |
|---|---|---|
| ① | review 开：保存后**正式表未变**、只剩一条 pending | 提交即落库 |
| ② | review 开：pending 条目**不进提示词**（`resolver.to_prompt` 逐字节等于改前） | pending 也并进 `store.terms/metrics` |
| ③ | 通过后才落地，且落地值 = `payload` 全量（含空串字段，⛔ 只改几列） | 只 `setattr` 非空字段 |
| ④ | review 关：保存行为与今天**逐字节一致**，但多一条 `approved` revision | 无条件走审核 |
| ⑤ | 驳回 ⇒ 正式表不变 + 记录保留可查 + 无理由驳回被拒 | 驳回即删记录 / 允许空理由 |
| ⑥ | 回滚 = **追加**一条新 revision，旧行仍在 | 回滚时 DELETE 历史 |
| ⑦ | 同一实体第二次提交 ⇒ 前一条待审变 `superseded` | 两条 pending 并存 |
| ⑧ | 并发：`before` 与正式表当前值不一致 ⇒ 409 | 静默覆盖 |
| ⑨ | 导入 `batch_id`：一批 N 行的 pending 共享同一个 id，冲突行**不生成** revision | 冲突行也生成 |
| ⑩ | 新增条目 `entity_id` 在提交时就固定，落地后与正式行 id 相同 | 落地时重新生成 |

---

## 8. 风险

| # | 风险 | 缓解 |
|---|---|---|
| R1 | 存储膨胀（每次编辑一条 JSON，无 TTL） | 先不设 TTL，与 `agent_turns` 同一现状；上量后再定（别现在假装有保留策略） |
| R2 | review 默认开 ⇒ 打断所有现有用户 | **缺键=关**；试点空间先开 |
| R3 | 审核列表堆积（没人审） | 界面显示「待审核 N」；⛔ 不做自动过期（防止静默丢弃） |
| R4 | 回滚复活了已被包卸载删除的行 | 回滚前悬挂检测，只提示不拦 |
| R5 | `Metric.version` 被误当成版本号 | 文档与界面都写清：那是**口径版本（自由文本）**，与 `r3` 不是一回事 |
| R6 | 审核通过时正式行已被删（另一人或包卸载） | 同 §6.1 的 CAS：不存在 ⇒ 409 + 说明 |

---

## 9. 工时与分批

| 批 | 内容 | 人日 |
|---|---|---|
| A | 表 + 模型 + 迁移 + `models/base.py` + 存取层（纯函数：追加/查询/CAS） + 判据 ①②③④⑥⑦⑧ | 1.5–2 |
| B | 接口 5 个 + 权限门 + 审计（带改前改后）+ 判据 ⑤⑨⑩ | 1–1.5 |
| C | 前端三处（保存文案 / 历史面板 / 待审核面板） | 1–1.5 |
| D | 导入接 `batch_id`（沿用已落的 `plan_import`） | 0.5 |
| **合计** | | **4–5.5** |

依赖：无。可与观感债并行（不改 `loop.py` 与提示词）。
