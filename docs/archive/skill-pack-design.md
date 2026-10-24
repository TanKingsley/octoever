# 技能包（Skill Packs）设计方案

> ✅ **状态：已实现并已提交**（`d8daca0` / **v0.107.0**）。
> ⚠️ 原文写的是「设计稿，**未实现**」—— 已过期（2026-09-24 订正）。
> **落地判据**（现查）：`src/octoever/skill_packs/`（`manifest.py::SkillPack` · `catalog.py` · `installer.py`）·
> `utils/tenant_packs.py`（`packs_of` / `is_installed` / `installed_version` / `record_install`）·
> `api/routes_skill_packs.py`（GET 列表 / POST install / DELETE 三个路由）·
> `Tenant.skill_packs` 列（`models/core.py:55`）+ 迁移 `d9e0f1a2b3c4`。
> 🔴 **缺键语义与 ① 相反**（`skill_packs` 缺键 = **未安装**，而 `features` 缺键 = **开**）——
> 这条设计约束落地时确实照做了，`models/utilities.py` 有明确注释；⛔ **别把两者塞进同一个 dict**。
> 姊妹篇之四。
> 系列：① [租户能力门控](tenant-capability-design.md) → ② [API Key 凭据](api-key-design.md) → ③ [MCP 服务端](mcp-server-design.md) → **④ 本篇** → ⑤ [MCP 客户端](mcp-client-design.md)
>
> **依赖**：④ 与 ① 共用 `tenants` 表（见 §4，**建议同一个迁移落地**）；与 ②③ 无硬依赖。

---

## §0 三个最常被问的问题

### Q1 「技能包」是新东西吗？

**不是。它是本仓已经存在三遍的「内置内容 + 租户覆盖」模式的第四个用户。**

| # | 位置 | 内置来源 | 租户覆盖 | 卸载 | 成熟度 |
|---|---|---|---|---|---|
| 1 | [prompt/store.py:52](../../src/octoever/prompt/store.py#L52) | `BUILTIN_PRESETS`（4 个，代码 dict） | `prompt_templates` 表 / `prompt_templates.json` | 单行删 | 🟢 有内置概念 |
| 2 | [interpreter/template_store.py:19](../../src/octoever/interpreter/template_store.py#L19) | `BUILTIN_TEMPLATES`（代码 dict） | `insight_templates` 表 / json | 单行删 | 🟢 同上 |
| 3 | [crawl/template_store.py](../../src/octoever/crawl/template_store.py) | `crawl/templates.py` **6 preset**（只读） | `Tenant.config["crawl_templates"]` | **有孤儿守卫 → 409** | 🟢🟢 **已经是完整的包机制** |
| 4 | [semantic/presets.py:6](../../src/octoever/semantic/presets.py#L6) | `INDUSTRY_PRESETS`（公安/金融/…，代码 dict） | **没有覆盖层**——只有一次性 import | ❌ **做不到** | 🔴 **唯一坏掉的一条** |

**第 3 条已经是技能包了**，只不过名字叫「解析模板」：

```
内置 6 preset（代码，全租户共享、不可改删）
  + 全局 hidden / override   ← 平台方开关（update_builtin / delete_builtin）
  + 租户用户模板（Tenant.config["crawl_templates"]）
  = catalog() 合并目录，用户模板打 builtin:false
删除孤儿守卫：被 cs_*.template_id 或 sds urls[*].template_id 引用 → ValueError → 409
```

**这正是技能包要的全部语义**。所以本方案的真实工作量不在"发明机制"，在**把第 4 条补齐到第 3 条的水位，并给四条一个统一的装卸面**。

### Q2 那为什么不能现在就用语义层包？

因为**语义层这一条是坏的**，实测：

- 🔴 **无来源**：`semantic_terms` / `semantic_metrics` / `semantic_relations` **都没有 `pack_id` 之类的来源列**（[models/semantic.py:13-58](../../src/octoever/models/semantic.py#L13-L58)）⇒ 装完之后**无法回答「哪些行是哪个包带来的」**⇒ 卸载做不到、重装做不到、升级做不到
- 🟠 导入后**与包再无关系**——包改了，已装租户不跟随（这是复制式的固有属性，但至少要有版本号才能提示）

> ⚠️ **勘误（2026-09-22 实测修正）**：本稿初版断言「`POST /semantic/presets/{name}` 重复调用**翻倍**」，
> 理由写的是「无条件 INSERT、无唯一约束」。**这个结论只在 relations 上成立，对 terms/metrics 是错的**——
> 我把路由层的 `for t in preset["terms"]: store.add_term(...)` 当成了无条件 INSERT，
> **没有读 `add_term` 的函数体**。实际上 [store.py:292](../../src/octoever/semantic/store.py#L292) 早已按 name 去重：
> ```python
> for existing in self.terms:
>     if existing.name == name:
>         return existing          # ← 已存在则跳过
> ```
> `add_metric`（:395）同款，且**测试里就有一条 `test_add_term_dedup`**。
>
> **真正漏掉去重的是 `add_relation`**（:497，无任何存在性检查）——而 7 个预设包里
> **只有「反诈」带 relations**（6 条），所以这个洞长期没暴露。
> **该洞已修**（`add_relation` 补上与两个兄弟函数同款的 `(from_col, to_col)` 去重）+ 回归测试
> `tests/test_semantic_store.py::TestPresetImportIdempotent`（撤掉修复即 `assert 18 == 6` 失败）。
>
> **对 ④ 的影响**：`terms`/`metrics` 那两段的幂等**是现成的**，本方案不用重做；
> 剩下要补的仍然只有**来源列 + 卸载**（§0 Q2 原结论不变，只是理由更正）。

**结论：把语义层补到「有来源列 + 能卸载」= 技能包工作量的 80%。** 剩下 20% 是统一门面。
（幂等那条：terms/metrics 现成，relations 见上面的勘误、已修。）

> 🔴 **勘误二（2026-09-22 实现期修正，M1/M2/M3）**：落地时与本稿正文有三处偏离，
> **正文那三处写法不要再照抄**。实测依据与代码里的注释一一对应
> （[installer.py:12-21](../../src/octoever/skill_packs/installer.py#L12-L21)）：
>
> | # | 本稿原文 | 实际实现 | 理由 |
> |---|---|---|---|
> | **M1** | §6.2 第 3 步：幂等键 `(tenant_id, pack_id, name)`，**已存在则 UPDATE** | **撞名只跳过，绝不 UPDATE、绝不打标** | UPDATE 会把 `pack_id` 写到**用户手工建的同名行**上，卸载 `DELETE WHERE pack_id=?` 当场**删掉用户数据**，正面撞 R3/D5。这是本批最重要的一条红线 |
> | **M2** | §7.2：引用面查不清就宁可不提供卸载 | **提供卸载，不做孤儿守卫** | §0 Q2 已实测语义层**无硬引用**（Board/Favorite/问题库都没有 metric/term 列，唯一消费点是按 name 字符串匹配的提示词拼装）⇒ 守卫防的是不存在的东西 |
> | **M3** | §6.2 第 2 步：同版本**直接返回 `changed:0`** 省掉一次写 | **不提前返回**，每次都跑逐行扫描 | 成本极低（7 包 × <100 行），换来「重装能修复被手工删掉的包行」。语义仍幂等：无缺失时 `changed==0`、行数不增长，§12-2 依然满足 |
>
> **对 §12 验收的影响**：八条全部不变（M1/M3 都是**加强**幂等与安全，不是放宽）。

### Q3 跟 ① 的关系？（🔴 用户原话里有个坑）

用户原话：**「技能包开关复用租户能力表」**。

> 🔴 **不能复用。** 这两件事的**默认值必须相反**——见 §4，这是本方案第一个要拍板的事。

**分工**：① 管「**模块开不开**」（nl2sql / extraction / crawl）；④ 管「**模块里的内容装不装**」（术语、指标、模板）。**正交**，与 ①§5 那条「`App.features` 与 `App.can()` 是两个正交维度」同构。

---

## §1 目标与非目标

**目标**
- 把 `INDUSTRY_PRESETS` 这类**内置内容集合**产品化为「技能包」：可列出、可安装、可卸载。
- 补上语义层的**来源列 + 卸载**（修既有洞，不只是为技能包）。
- 给四条既有实现一个**统一的装卸入口**（不要求统一存储——见 §5.4）。
- 与 ③ 的发现工具对接：装了什么，agent 要能看见。

**非目标**
- ❌ **不做插件系统**（不执行第三方代码，见 §8.1）。
- ❌ **不做租户上传包**（首期；见 §8.2）。
- ❌ 不统一四条实现的存储后端（成本高、收益低；`crawl` 在 config blob、其余在表，各自成熟）。
- ❌ 不做包市场 / 计费 / 分成。

---

## §2 决策记录

| # | 决策 | 级别 | 一句话理由 |
|---|---|---|---|
| **D1** | 包 = **纯数据 manifest**，永不含代码 | 🔴 架构强制 | 用户要求「租户管理员自助安装」⇒ 含代码即等于**让租户往服务器灌可执行体**（§8.1） |
| **D2** | 包开关用**独立的 `skill_packs` 存储**，默认**缺键 = 未安装** | 🔴 架构强制 | 与 ① 的 `features` 默认值**相反**，同一 dict 装不下两个规则（§4） |
| **D3** | **复制式**安装（装完是租户自己的行），但补 `pack_id` + `pack_version` 来源列 | 🟡 | 让卸载/重装/升级**可能**；沿用 crawl 用户模板的既有形态 |
| **D4** | 首期**只装平台内置包**（目录来自只读文件），不支持租户上传 | 🟡 | 用户说的是「自助**安装**」，不是「自助**上传**」——这两个词差别很大 |
| **D5** | 卸载**绝不碰 `pack_id IS NULL` 的行** | 🔴 | 手工创建的行必须与包行严格可分（§7.2） |
| **D6** | 装/卸**不受 ① 门控拦截** | 🟡 | 与 ①-R10 同源判断：**内容不是"新进入系统的工作"**（§9.1） |

---

## §3 现状事实（均已实测）

### 3.1 四条实现的差异不是"实现风格"，是能力断层

| 能力 | prompt | insight | crawl | **semantic** |
|---|---|---|---|---|
| 有内置集合 | ✅ | ✅ | ✅ | ✅ |
| 租户可覆盖 | ✅ | ✅ | ✅ | ✅（导入即写入） |
| **幂等安装** | ✅（按 id upsert） | ✅ | ✅ | 🟠 terms/metrics 按 name 跳过 ✅；relations 曾缺去重 —— **已修**（§0 Q2 勘误） |
| **来源可追溯** | 🟠 内置靠 `builtin_` 前缀 | 🟠 同 | ✅ `builtin` 标志 | ❌ **无** |
| **可卸载** | ✅ | ✅ | ✅ **+ 孤儿守卫** | ❌ |
| 全局覆盖层 | ❌ | ❌ | ✅ `update_builtin` | ❌ |

### 3.2 `INDUSTRY_PRESETS` 的形状已经就是 manifest 的内容段

```python
# semantic/presets.py:6
INDUSTRY_PRESETS = {
    "公安": {"terms": [...], "metrics": [...], "relations": [...]},
    "金融": {"terms": [...], "metrics": [...]},
    ...
}
```

字段名与 `store.add_term / add_metric / add_relation` 的签名**逐字对应**。
⇒ **`manifest.contents` 就是把它从 Python dict 序列化成 JSON**，零语义改动。

### 3.3 🔴 「校验规则」不是实体，装不进包

用户原话要打包三样：**prompt 模板 · 指标口径 · 校验规则**。前两样是实体，第三样**不是**：

```
validator/sql_validator.py:56   validate_syntax / validate_tables / validate_columns / validate_references
crawl/routes.py:136             _validate_source(item, lint_selectors=True)
crawl/data_source_routes.py:169 _validate_domain / _validate_url / _validate_extra_domains
extraction/engine_extract.py:453 _validate_fields(data, config)
extraction/engine_sources.py:26  _validate_read_sql(engine, sql)
```

**全是 Python 函数，散在四条执行路径上，没有任何「规则表」。**
⇒ 🔴 **C（校验规则）不能作为数据打包**。它是代码，只能随版本发布。

> 🟡 若用户确实要「可配置的校验规则」，那是一个**独立方案**（把散落的硬编码提取成一张规则表 + 一个求值器），
> **不要**塞进技能包——它会把 D1（包不含代码）直接破掉。

### 3.4 三个非 MS 的小事实

- `require_permission(request, "semantic")`（[routes_semantic.py:203](../../src/octoever/api/routes_semantic.py#L203)）——装包走的是既有的 `semantic` 权限，不是新权限。
- 导入已经有 `audit()` 调用（`routes_semantic.py:239`）⇒ **审计基建现成**。
- 语义层的导出/导入是 **Excel**（`GET /semantic/export` / `POST /semantic/import`）——🟠 这意味着**已经有一条"包"的雏形通道**，只是用的是 xlsx 而不是 json。

---

## §4 🔴 默认值矛盾（本方案第一个要拍板的事）

> **同一张表上的两个 dict，默认值必须相反。写反任何一个都是灾难级。**

| 存储 | 默认规则 | 写反的后果 |
|---|---|---|
| `tenants.features`（① §4.3） | **缺键 = 开** | 升级 → **每个客户所有模块全关**（①-R7 已记录） |
| `tenants.skill_packs`（本篇 D2） | **缺键 = 未安装** | 升级 → **每个租户被灌入公安/金融全部术语**，语义层被污染且**不易察觉** |

**为什么不能塞进一个 dict**：`features` 的判定函数是

```python
# tenant-capability-design.md §4.3
def features_of(tenant_id: str) -> dict:
    """缺键 = 开。存量租户读出来是 {}，必须全开。"""
```

要在同一个 dict 里表达「模块缺键=开、包缺键=关」，只能靠**约定前缀**或**三态值**——
两种都会让后来者写错，而写错的后果不对称（模块全关立刻被发现；静默灌包可能几周后才被用户发现）。

**✅ 决策 D2：独立列 + 独立判定函数，缺键 = 空集。**

```python
# tenants 表（与 ① 的 features 列并列）
features:    Mapped[dict] = mapped_column(JSON, default=dict)   # ① 缺键=开
skill_packs: Mapped[dict] = mapped_column(JSON, default=dict)   # ④ 缺键=未安装

def packs_of(tenant_id: str) -> dict:
    """已安装的技能包 {pack_id: {version, installed_at, installed_by}}。缺键 = 没装过。"""
    return _row(tenant_id).skill_packs or {}
```

🟡 **建议同一个迁移落地**：① 与本篇都要给 `tenants` 加列，分两次迁移没有收益。
🟡 **不要**加第二个 `skill_packs` 缓存——① 已经建了 `_features_cache`（TTL），包读取频率低得多（只在装卸时写、在发现工具里读），**直接查库**更简单。

---

## §5 包的形状

### 5.1 manifest（D1：纯数据）

```json
{
  "id": "public-security",
  "name": "公安行业包",
  "version": "1.0.0",
  "vendor": "octoever",
  "description": "公安行业常用术语、指标与提示词模板",
  "contents": {
    "semantic_terms":     [{"name": "...", "aliases": "...", "definition": "...", "category": "...", "tags": "..."}],
    "semantic_metrics":   [{"name": "...", "aliases": "...", "expr": "...", "format": "...", "definition": "...", "published": true}],
    "semantic_relations": [{"from_col": "...", "to_col": "...", "join_type": "LEFT JOIN"}],
    "prompt_templates":   [{"id": "...", "name": "...", "system_prompt": "...", "user_prompt": "..."}],
    "insight_templates":  [{"id": "...", "name": "...", "insight_system_prompt": "..."}],
    "crawl_templates":    []
  }
}
```

- `contents` 的键 = **目标集合名**，值 = **要写入的行**。字段名逐字对齐既有 store 的签名（§3.2）。
- 空段可省略。
- `id` / `version` 必填；`version` 用于升级判定（§7.3）。
- 🔴 **不允许 `contents` 里出现任何"行为"字段**（无 `expr` 之外的表达式求值、无 URL、无脚本）。

### 5.2 目录从哪来

首期（D4）：**只读文件**，与 `prompt_templates.json` 同一形态：

```
src/octoever/skill_packs/public-security.json
src/octoever/skill_packs/finance.json
src/octoever/skill_packs/...            ← 平台方新增包 = 加一个文件 + 发版
```

`INDUSTRY_PRESETS` 迁移为 `public-security.json` 等文件（或首期直接由代码 dict 序列化，不迁文件）。
🟡 **建议首期直接读代码 dict**（零文件、零迁移），把"文件化"留到 P1——文件化的唯一好处是**不改代码就能加包**，而首期根本没有这个需求。

### 5.3 安装记录

```python
# tenants.skill_packs
{
  "public-security": {"version": "1.0.0", "installed_at": "2026-09-22T10:00:00Z", "installed_by": "admin"},
  "finance":         {"version": "1.0.0", "installed_at": "...", "installed_by": "admin"}
}
```

🔴 **`skill_packs` 只存"装了什么 + 什么版本"**，**不存清单内容**——
内容行在各自的表里。这份记录是**卸载的依据**（D5）与**升级的比较基准**（§7.3）。

### 5.4 为什么不统一四条实现的存储

`crawl` 在 `Tenant.config["crawl_templates"]`，其余三张在表里。统一意味着一次高风险重构，
而**收益只是"代码好看"**。本方案改为**统一的是「入口」而不是「存储」**（§6）。

---

## §6 装卸面

### 6.1 端点

```
GET    /api/v1/skill-packs                 列出可用包（目录）+ 本租户已装状态
POST   /api/v1/skill-packs/{pack_id}/install   安装
DELETE /api/v1/skill-packs/{pack_id}           卸载
```

权限：**`require_permission(request, "semantic")`**（沿用 §3.4 的既有权限口径，不新增权限位）。
写侧审计沿用 `audit()`。

### 6.2 一个装包请求的内部流程

```
install(pack_id, tenant_id)
  ├─ 1. 取 manifest（内置目录）。不存在 → 404
  ├─ 2. 幂等判定：packs_of(tenant_id) 里已有该 pack_id？
  │      ├─ 同版本 → 直接返回 {"status":"ok","changed":0}   ← 省掉一次无意义的写
  │      └─ 旧版本 → 走升级（§7.3）
  ├─ 3. 按 contents 逐段写入，每行带 pack_id + pack_version
  ├─ 4. 记录 tenants.skill_packs[pack_id] = {version, installed_at, installed_by}
  └─ 5. audit("技能包", f"安装 {pack_id}@{version}")
```

🔴 **第 3 步的幂等键**：`(tenant_id, pack_id, name)`——已存在则 **UPDATE 而非 INSERT**。
这条同时是「重复安装不产生重复行」与「升级能覆盖」的同一个实现。

> ⚠️ 注意与 §7.3 的**升级口径**是同一件事：现有 store 的 `add_term`/`add_metric` 是「**已存在则跳过**」
> （不更新），所以当前语义层的实际行为 = §7.3 选的保守方案 (a)。
> 本方案要的「UPDATE」是**为了升级**，不只是为了去重——去重已经现成了。

### 6.3 前端

🟡 最小面：在**语义层配置页**加一个「技能包」区块（列表 + 安装/卸载按钮 + 已装徽标），
**不新建页面**。理由：`GET /semantic/presets` 已经有列表接口（[routes_semantic.py:148](../../src/octoever/api/routes_semantic.py#L148)），
把它扩展成「带 `installed` 标志」即可，前端零新概念。

---

## §7 生命周期

### 7.1 安装

见 §6.2。

### 7.2 🔴 卸载（D5）

```python
DELETE FROM semantic_terms   WHERE tenant_id = ? AND pack_id = ?
DELETE FROM semantic_metrics WHERE tenant_id = ? AND pack_id = ?
DELETE FROM semantic_relations WHERE tenant_id = ? AND pack_id = ?
```

🔴 **`pack_id = ?` 是唯一安全的判据**。绝不能写成「按名字删除」「按 category 删除」——
手工建的术语与包带来的术语**可以同名同分组**，按名字删会**删掉用户自己的数据**。

**孤儿守卫**（照抄 crawl 的既有做法，§0 Q1）：

卸载前检查被引用情况，被引用则 **409 + 明确引用方**：
- 语义指标 → 是否被**看板/收藏/问题库**引用（🟡 **待实测**：这三个面各自怎么引用指标，是按 name 还是 id）
- 🔴 **若引用面查不清，宁可先不提供卸载**（只提供装 + 重装），也不要提供一个会删用户数据的卸载。

> ⚠️ 这一条**必须先实测再定**。crawl 的守卫能写出来是因为它清楚引用键是 `template_id`；
> 语义层的引用面本方案**尚未核实**，标为开工前必做。
>
> ✅ **已办结（2026-09-24 追记）：实测过了，结论是「不做孤儿守卫」。**
> 落地时把这条列为**与设计稿的三处偏离**之一（**M2**，见 `skill_packs/installer.py:12-21` 的模块头）：
> **已实测语义层无硬引用** ⇒ 据此**提供卸载**，**不写守卫**（R3/D5 那条「手工行 `pack_id IS NULL`
> 永不触碰」由卸载实现本身保证，与引用面无关）。
> ⇒ ⛔ **别再把下面这段当成"待实测项"去查那三个引用面**（会白做一遍）；
> 读作「当时为什么想加、后来凭什么判断不用加」的决策记录。
> 🔴 但**上面那句仍然成立且已落地**：删除判据只能是 `pack_id = ?`（`uninstall()` 正是这么写的）。

### 7.3 升级

装过 `1.0.0`，目录里出现 `1.1.0`：

- 比较 `packs_of(tenant_id)[pack_id]["version"]` 与 manifest 的 `version`
- 不同 → 逐行 upsert（`(tenant_id, pack_id, name)` 命中则更新）
- 🟠 **租户改过的行怎么办？** 两种口径：
  - (a) **升级跳过已存在行**（保守，租户改动永不丢，但永远拿不到包的更新）
  - (b) **升级覆盖**（拿到更新，但租户改动丢失）
  - 🟡 **首期选 (a)**，并在列表里标注「已装 1.0.0，可更新到 1.1.0 —— 更新不会覆盖你改过的行」。
    理由：**静默覆盖用户数据**比「拿不到更新」严重得多。真正的 dirty 追踪留 P1。

### 7.4 重装

`卸载 → 安装`。语义上等于 `install` 对已装包幂等（§6.2 第 2 步）——所以「重装」其实**就是 install**。

---

## §8 安全

### 8.1 🔴 D1：包是数据，不是代码

用户的原话是「**租户管理员可自助安装卸载**」。这句话一旦遇到"包"这个词，最自然的误读是做成**插件系统**——
那等于**给租户一个往服务器灌可执行代码的入口**。

**本方案把包限定为纯 JSON 行集合**：没有 `__import__`、没有表达式求值、没有 hook、没有 URL。
**这是与插件系统的唯一分界线，也是本方案的架构前提。**

> ⚠️ `semantic_metrics.expr` 是 SQL 片段——它**本来就存在**（手工建指标也能写），
> 包只是搬运它，**没有引入新的能力面**。所以它不构成违反 D1 的例外。

### 8.2 🔴 D4：自助"安装" ≠ 自助"上传"

| | 含义 | 首期 |
|---|---|---|
| 自助**安装** | 从**平台方提供的目录**里选一个装 | ✅ 支持 |
| 自助**上传** | 租户提交自己的包文件 | ❌ **不支持** |

用户原话支持前者。后者要开放，需要**独立的包评审流程**（内容审查 + 签名 + 版本 pin），
不在本方案范围。

### 8.3 包内容的安全口径

- 🔴 **包不含凭据**——沿用 crawl 的既有铁律（模板本身即安全体，不是"回显时再脱敏"）。
  语义层与提示词天然无凭据，但要**在 manifest 加载时做一次断言**（出现 `password/token/secret/api_key` 键名即拒绝加载）。
- 🟡 包体积上限（防止一个包塞几万行卡住一次请求）。

---

## §9 与 ①②③ 的交互

### 9.1 与 ①（门控）：🟡 D6 装/卸**不受门控拦截**

与 **①-R10 同源的判断**：门控的不变式是「**只挡新进入系统的工作**」。
装一个包**不产生任何工作**——它只是往表里写内容行。

**具体后果**：`crawl` 模块关着的租户仍可安装 `crawl_templates` 段非空的包（装了也看不见，因为入口没有）。
🟡 **这是可接受的**：与 ① 里「已进入系统的一律走完」一致，且**不装反而更奇怪**（关着模块时包变得不可管理）。

### 9.2 与 ②（API Key）

装/卸是**写操作**，需要 admin 级的 key（viewer 只读 key 打 403）。**无需新逻辑**——沿用 §6.1 的 `require_permission`。

### 9.3 与 ③（MCP 服务端）：🔴 包的元数据必须进发现工具

③ 的 §6.6 已经定了纪律：**会变的东西要作为「工具的返回值」暴露**。

**已安装的技能包正是"会变的东西"**——它决定了语义层里有哪些术语/指标。
⇒ **`octoever_describe_capabilities` 必须包含「本租户已装的技能包及其版本」一节**，
否则外部 agent 看不到租户装了什么，只能靠瞎猜指标名。

> 这同时反哺 ③：`describe_capabilities` 因此有了一个**具体且必要**的字段，不再是纯建议。

---

## §10 工时与分期

| 阶段 | 内容 | 人天 |
|---|---|---|
| **P0** | `tenants.skill_packs` 列 + `packs_of()`（可与 ① 合并迁移）；语义层三表加 `pack_id`/`pack_version`（可空，**不回填**）；幂等 install；卸载判据 | **2.0** |
| **P0b** | `GET/POST/DELETE /skill-packs*`；`GET /semantic/presets` 扩展出 `installed` 标志；前端语义层页的区块 | **1.5** |
| **P1** | 升级（§7.3）；crawl 模板并入统一门面；孤儿守卫（**依赖 §7.2 的实测**）；包文件化 | **1.5–2.5** |
| | | **合计 ≈ 5–6** |

**P0 独立可用**：手工调 API 就能装包。
（⚠️ 初版说 P0「顺带修掉重复导入翻倍」——**该 bug 已单独修掉**，见 §0 Q2 勘误，不再是 P0 的内容。）

---

## §11 风险清单

| # | 风险 | 级别 | 说明与对策 |
|---|---|---|---|
| **R1** | 🔴 **`skill_packs` 默认值写成"缺键=开"** | 🔴 | §4。升级即给所有租户灌包，**静默污染语义层**。对策：独立列 + 独立 helper；**测试断言空租户 `packs_of()` 返回 `{}`** |
| **R2** | 🔴 **把包开关塞进 `features` dict** | 🔴 | §4。一个 dict 两个默认规则 → 必然有一方错。对策：D2 独立存储；**review 时搜 `features` 里有没有 `pack` 字样** |
| **R3** | 🔴 **卸载删掉用户手工建的行** | 🔴 | §7.2。对策：**只按 `pack_id = ?` 删**；`pack_id IS NULL` 的行永不触碰。**必须有测试**：手工建一行 + 装包 + 卸载 → 手工行仍在 |
| **R4** | **升级覆盖租户改过的行** | 🟠 | §7.3。对策：首期升级**跳过已存在行**（保守优先） |
| **R5** | **`pack_id` 列不回填 → 历史行语义正确但"看着像包行"** | 🟡 | 历史行 `pack_id IS NULL` = 手工行，语义**正确**。⚠️ 别写"数据迁移"去回填——那会把手工行标成包行，卸载时被删 |
| **R6** | **把"校验规则"当数据打包** | 🟠 | §3.3。它是代码，不是实体。对策：明确写在范围外 |
| **R7** | **有人把包机制升级成插件系统** | 🟠 | §8.1。D1 是架构前提。对策：manifest 加载时**键名断言**（§8.3） |
| **R8** | **`expr` 字段的 SQL 片段被当作执行入口** | 🟡 | §8.1 末尾。它**不是新能力**（手工建指标同款），但要在文档里写明「包不扩大 SQL 执行面」 |

---

## §12 验收标准

**可脚本验证（P0 必须全过）**
1. 空租户 `packs_of(t)` → `{}`（**缺键=未安装**的断言，R1）
2. 装同一个包两次 → 第二次 `{"changed": 0}`，各类行数**不增长**
3. 装包后每行的 `pack_id` = 包 id、`pack_version` = manifest 版本
4. 手工建一条术语 → 装包 → 卸载 → **手工那条仍在**（R3）
5. 卸载后 `packs_of(t)` 里没有该 pack_id
6. 装包**不需要** crawl/extraction 模块开着（D6，§9.1）
7. viewer 的 key 调 install → **403**
8. `GET /skill-packs` 返回每个包带 `installed` / `installed_version`

**人工冒烟**
语义层页看到技能包区块 → 装公安包 → 术语列表出现"重点人员"等 → 卸载 → 消失且自建术语还在。

**不跑**：全量 pytest（用户默认）；纯后端改动不做 playwright。

---

## §13 改动文件清单

### 13.1 新增
- `src/octoever/skill_packs/__init__.py`、`manifest.py`（加载 + 校验）、`installer.py`（幂等安装/卸载/升级）
- `src/octoever/api/routes_skill_packs.py`
- `tests/test_skill_pack_install.py`（§12 的 1–6）

### 13.2 修改
- `src/octoever/models/core.py` —— `Tenant` 加 `skill_packs` **JSON 列**（与 ① 的 `features` 同列位）
- `src/octoever/models/semantic.py` —— 三张表各加 `pack_id String(64) nullable` + `pack_version String(16) nullable`（**可空、不回填**）
- `src/octoever/semantic/presets.py` —— 保留为数据源；`INDUSTRY_PRESETS` 或迁成 manifest 内容段
- `src/octoever/semantic/store.py` —— `add_term/add_metric/add_relation` 增加 `pack_id`/`pack_version` 参数
- `src/octoever/api/routes_semantic.py:207` —— **`import_preset` 改调 installer**（换取来源列 + 幂等记录）
- `src/octoever/main.py` —— 注册新 router
- `src/octoever/admin/routes.py` —— 租户详情/列表若需展示已装包（可选）
- 前端语义层页 —— 技能包区块

### 13.3 🔴 `ensure_*` 守卫（本仓 schema 由三套机制并存维护，启动**不自动** migrate）

**只写 alembic 迁移 = 缺列 502**。必须同时写幂等守卫：
- `ensure_tenant_skill_packs_column(engine)` —— **与 ① 的 `ensure_tenant_features_column` 同一个函数**（同一张表同一批列）
- `ensure_semantic_pack_columns(engine)` —— 照 `ensure_semantic_metric_acl_column`（[models/semantic.py:72](../../src/octoever/models/semantic.py#L72)）的既有模式：先自省再 ALTER，跨 SQLite/MySQL

> ⚠️ alembic head **现查**（`alembic heads`），别写死哈希、别 grep（本仓 grep 会误判成多个 head）。

---

## §14 范围外

- **不做插件系统 / 代码执行**（D1）——永不。
- **不做租户上传包**（D4）。
- **不做包市场 / 计费**。
- **不统一四条实现的存储后端**（§5.4）。
- **不打包「校验规则」**（§3.3）——它是代码，需独立方案。
- **不做包的依赖声明**（包 A 依赖包 B）——首期包之间独立。
- **不回填 `pack_id`**（R5）。

---

## 附：一页速查

```
本质：技能包 ≠ 新机制。它是本仓已有三遍的「内置内容 + 租户覆盖」模式的第四个用户。
      crawl/template_store.py 已经是完整的包机制（内置 + hidden/override + 孤儿守卫）。
      真正要做的：把 semantic/presets.py 补齐到同一水位。

🔴 第一个要拍板的：默认值
       features（①）   缺键 = 开    ← 写反 → 升级即所有模块全关
       skill_packs（④）缺键 = 未安装 ← 写反 → 升级即给所有租户灌包（更难发现）
       ⇒ 独立列 + 独立 helper。绝不能塞进同一个 features dict。

🔴 包的形状：纯 JSON 数据，永不含代码（D1）
       用户说「租户自助安装」⇒ 一旦含代码，就是让租户往服务器灌可执行体。
       自助"安装"（从平台目录选）= 支持；自助"上传" = 首期不支持（D4）。

🔴 卸载：只按 pack_id 删，pack_id IS NULL 的行永不触碰（D5）
       ⚠️ 孤儿守卫的引用面【未实测】，查不清就宁可不提供卸载。

✅ 既有 bug 已修（2026-09-22）：add_relation 曾缺去重 ⇒ 重复导入「反诈」包会让关联成倍增长。
       ⚠️ 初版说「terms/metrics 也会翻倍」是**错的**——它们早已按 name 去重（见 §0 Q2 勘误）。
       来源列 + 卸载仍然是 ④ 要补的东西。

🔴 与 ①：装/卸不受门控拦截（内容不是"新进入系统的工作"，同 ①-R10 判断）
🟢 与 ②：写操作，沿用 require_permission("semantic")，零新逻辑
🔴 与 ③：已装包必须进 octoever_describe_capabilities 的返回值（③ §6.6 纪律）

工时：P0 2.0 + P0b 1.5 + P1 1.5–2.5 ≈ 5–6 人天。P0 独立可用且已修掉既有 bug。
```
