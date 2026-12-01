# 警情类型主数据（Taxonomy）与分层硬门设计

> 2026-12-01。用户提供的四级警情类型树作为**平台主数据**，用于类型归一、硬门分层、
> 场景包选择和后续文本分类。本文只做设计，不含实现。

## 0. 结论先行

这份 JSON 不是租户码表，而是**主数据（master taxonomy）**：
`顶层（刑事/行政/交通/…）→ 大类 → 子类 → 叶节点`。

建议分三层使用：

1. **主数据层**：稳定节点 id / path / level / behavior_key / linkable；
2. **租户映射层**：客户 `raw_code/raw_name` → 主数据节点；
3. **业务层**：硬门、场景包、报表、预警只认主数据节点。

硬门不再直接比 `case_type` 数字，而是按 **行为叶节点（behavior_key）** 或
**最近公共祖先（LCA）** 比较；法律轨道（刑事/行政）是属性，不是硬门主轴。

## 1. 目标与非目标

### 目标

- 客户码表再乱，也能映射到统一类型坐标；
- 硬门支持 `same_leaf / same_subcategory / same_category / same_domain / any / transition`；
- 刑事/行政同名行为（如“盗窃”）可以进同一候选集；
- 场景包按 taxonomy 层级选择、继承；
- 覆盖率可按层级统计，未映射不静默合并；
- 为后续“自由文本 → 类型叶节点”分类提供标签空间。

### 非目标

- ⛔ 不把 taxonomy 直接当语义类型组：taxonomy 解决标准分类，语义组解决同义叫法；
- ⛔ 不自动把不同大类合并；
- ⛔ 不改变现有 `case_type` 数字和 API 的兼容性；
- ⛔ 不在本设计里改相似度权重/eps/动作指纹。

## 2. 数据现状与清洗

用户提供的树最多四级；存在：

- 层级深度不一致：有的 2 级，有的 4 级；空对象表示“无下级”；
- 同名叶节点跨顶层出现：盗窃 / 接触性诈骗 / 电信网络诈骗 / 抢夺 / 敲诈勒索；
- 重复与错字：如“碰瓷诈骗”重复、“拆拆补偿问题”；
- 非串并类顶层：交通、纠纷、咨询、投诉监督、群众求助、社会联动等。

导入前必须做一次主数据清洗：

- 生成稳定节点 id（建议人工码或 `sha1(path_label)`，同一版本内不可变）；
- 对同名叶节点生成统一 `behavior_key`；
- 标 `linkable`：只有适合案件串并的分支进入 S 线；
- 重复/错字合并时保留别名表，⛔ 直接删除原始名称。

## 3. 数据模型

### 3.1 主数据节点 `case_type_taxonomy`

| 字段 | 说明 |
|---|---|
| `node_id` | 稳定 id，不能随显示名变化 |
| `version` | taxonomy 版本；改节点/父子关系即升版本 |
| `parent_id` | 父节点；顶层为空 |
| `path` | 节点 id 路径，如 `criminal/property/fraud/brushing` |
| `path_label` | 中文路径，供 UI/日志 |
| `level` | 1~4，按 path 实际深度 |
| `name` | 本节点名称 |
| `domain` | `criminal` / `administrative` / `traffic` / … |
| `behavior_key` | 行为归一键；叶节点必填 |
| `linkable` | 是否允许进入案件串并 |
| `status` | `active` / `deprecated` |
| `sort_order` | 同级展示顺序 |

存储建议：仓库内 JSON 为主数据源，启动同步到元库表；运行时读表，避免每次解析 JSON。
主数据版本进 `case_type_governance` 的版本指纹。

### 3.2 租户映射：扩展现有 `CaseTypeGovernance`

保留现有字段：

`raw_code / raw_name / canonical_label / group_hint / status / source / updated_by`

新增：

| 字段 | 说明 |
|---|---|
| `taxonomy_id` | 映射到的主数据节点；空 = 未映射 |
| `behavior_key` | 可由 taxonomy 派生，允许人工覆盖 |
| `linkable` | 由 taxonomy 派生，便于快速筛 |
| `taxonomy_version` | 映射时用的主数据版本 |

规则：

- 只有 `status=approved` 且 `taxonomy_id` 非空才参与硬门分层；
- `canonical_label` 默认取 taxonomy 节点名，人工只做例外；
- `group_hint` 由 taxonomy 父节点派生，人工覆盖必须留痕；
- 未映射 / pending ⇒ 走原始 `case_type` 精确匹配，⛔ 参与语义合并。

### 3.3 behavior_key

`behavior_key` 是硬门的行为主轴，不是分类展示名。

建议格式：

```text
behavior:<父级归一>/<叶节点归一>
```

例：

- `behavior:侵犯财产权利/盗窃`
- `behavior:侵犯财产权利/电信网络诈骗/刷单返利`
- `behavior:侵犯财产权利/接触性诈骗`

规则：

- 刑事/行政同名叶节点 → 同一 `behavior_key`；
- `domain` 只作为属性，不进入 key；
- “其他/未分类/未知”不生成可合并 key，标 `linkable=false`；
- 人工可覆盖，但必须记录原因和操作人。

## 4. 硬门设计

### 4.1 模式

```yaml
type_gate:
  mode: same_raw | same_leaf | same_subcategory | same_category | same_domain | any | transition
  cross_domain_same_behavior: true
  transitions: { from_behavior_key: [to_behavior_key, ...] }
```

- `same_raw`：现有行为，等价于 exact `case_type`；默认保持，避免回归；
- `same_leaf`：同叶节点 / 同 `behavior_key`；
- `same_subcategory`：LCA 在 level 3（不足三级则回退到最近可用祖先）；
- `same_category`：LCA 在 level 2；
- `same_domain`：LCA 在 level 1；
- `any`：不约束（需显式开启，配案件上限）；
- `transition`：允许配置的有向转换。

### 4.2 关键规则

1. **预分组与 eligible 共用同一个 `type_gate_key`**  
   只改 `eligible()` 不改 `similarity_candidates` 的预分组 ⇒ 跨子类对子在预分组阶段静默丢失。
2. **映射不全时回退 exact**  
   `taxonomy_id` 为空、未审批、或 behavior_key 缺失 ⇒ 该案走原始 `case_type` 精确匹配；
   ⛔ 不拿父节点猜一个可合并 key。
3. **linkable 过滤**  
   非串并类顶层/节点（交通、纠纷、咨询、投诉等）`linkable=false`；
   任一侧 linkable=false ⇒ 不进入 S 线（或由场景包显式允许）。
4. **跨域同名行为**  
   `cross_domain_same_behavior=true` 时，刑事/行政同 `behavior_key` 可配对；
   false 时 key 加 `domain` 前缀。
5. **默认不改变现有行为**  
   新空间/未配置包仍走 `same_raw`；分层门按场景包/空间灰度开启。
6. **覆盖率门槛**  
   分层门启用前要求该空间的 approved 映射覆盖率达到门槛（沿用 80% 口径）；
   低于门槛 ⇒ 回退 `same_raw`，界面明确提示。

### 4.3 例子

| 场景 | 建议门 | 结果 |
|---|---|---|
| 入室盗窃 | `same_subcategory`（侵犯财产/盗窃） | 入户盗窃、盗窃商铺、撬盗保险柜可进候选 |
| 电诈 | `same_subcategory`（电信网络诈骗） | 刷单、客服、投资可进候选；场景包再按叶节点选权重 |
| 刑事盗窃 vs 行政盗窃 | `same_leaf` + cross_domain | 同一 behavior_key，可进候选 |
| 盗窃 vs 抢劫 | `transition` | 只有配置了转换映射才放行 |
| 交通/纠纷 | `linkable=false` | 默认不进 S 线 |

## 5. 场景包选择

`ScenarioSpec` 增加 taxonomy 匹配字段：

- `taxonomy_ids: tuple[str, ...]`：精确叶节点；
- `behavior_keys: tuple[str, ...]`；
- `levels: tuple[int, ...]`：按层级匹配；
- 匹配顺序：叶节点 → 子类 → 大类 → 行业默认；
- 找不到 ⇒ default pack；⛔ 阻断。

行业包（公安/金融/港口）保存行业级默认参数；场景包只覆盖差异。⛔ 合成一层。

## 6. 类型转换与逃生通道

- **转换映射**：单独配置表，不从树自动推导。键用 behavior_key；方向性由配置决定。
- **逃生通道**：共享强标识只豁免时间/空间（partial），**类型门仍保留**；
  命中后对应维权重归零，防双计；具体映射见 §3.13。
- **跨大类合并**：只能通过显式 transition，⛔ 因 taxonomy 父子关系自动放行。

## 7. 自由文本类型分类（后续）

如果要做“给一段警情文本判类型”：

1. 规则优先：关键词/字段规则 → taxonomy 叶节点；
2. LLM 兜底：输出叶节点 + 置信度 + 依据；
3. 置信度低 / 映射不到 ⇒ 回退到父节点；
4. 结果只作为 `taxonomy_id` 提议，仍走人工审批或置信度门槛；
5. 分类提示词版本化，随 taxonomy 版本走。

这条与“现有 `case_type` 码表映射”分开立项，⛔ 混在一起。

## 8. API / UI

- `GET /api/v1/investigation/type-taxonomy?version=`：树 + 节点元数据；
- 现有 type-governance 列表/审批增加 taxonomy 节点、path、level、linkable；
- 覆盖率按 level 返回：`top / category / subcategory / leaf`；
- 治理页按树展开，支持把 raw code 拖/选到节点；
- 批量审批按父节点选择；导出/导入带 `taxonomy_id`；
- 场景包配置页显示 taxonomy 路径，不显示裸 case_type 数字。

## 9. 兼容与迁移

- `case_type` 数字保留；taxonomy 只做附加映射；
- `CaseTypeGovernance` 新列通过 migration + `ensure_*` 腿；本地元库由 alembic 托管；
- 老治理行 `taxonomy_id` 为空 ⇒ 走 `same_raw`；
- 版本指纹包含 taxonomy_version / behavior_key / group_hint；
- 历史簇保留原口径，新口径只影响新运行。

## 10. 分批

### P0 · 主数据与映射（不改硬门）

- [ ] 清洗并导入 taxonomy（稳定 node_id / behavior_key / linkable）；
- [ ] 新表 / JSON 源 + 启动同步；
- [ ] `CaseTypeGovernance` 加 taxonomy 字段与迁移；
- [ ] 治理页树形选择、覆盖率按层级；
- [ ] 先看覆盖率，不改 `eligible()`。

### P1 · 分层硬门

- [ ] `type_gate_key(case, gate)` 与 `eligible()` 共用；
- [ ] `similarity_candidates` 预分组共用同一 key；
- [ ] 支持 same_leaf / same_subcategory / same_category / same_domain / any；
- [ ] 未映射回退 exact；linkable 过滤；覆盖率门槛；
- [ ] 默认 `same_raw`，按包/空间灰度。

### P2 · 跨域同叶 + 转换 + 场景包

- [ ] behavior_key 跨刑事/行政归并；
- [ ] transition 映射表；
- [ ] ScenarioSpec 按 taxonomy 匹配/继承；
- [ ] 行业包默认层。

### P3 · 文本分类与统计

- [ ] 规则 + LLM 分类到叶节点，置信度/父级回退；
- [ ] 报表/预警类型 roll-up；
- [ ] 分类质量验收集。

## 11. DoD

- taxonomy 100% 可解析；重复/错字清洗有别名表；
- 同 raw code 映射幂等；未映射/未审批绝不参与分层合并；
- `eligible` 与预分组同一 key，跨子类不丢对子；
- 默认 `same_raw` 下 v6 结果逐字节不变；
- 分层门开启后，有 `same_leaf / same_subcategory / same_category / cross-domain` 用例；
- 覆盖率门槛不足时自动回退并提示；
- 治理页可完成“选节点、批量审批、按层级看覆盖”。

## 12. 未决口径

1. taxonomy 主数据放仓库 JSON 还是元库表为唯一真值？（建议 JSON 为源，表为运行时副本）
2. `behavior_key` 是否允许人工覆盖？覆盖后是否升 taxonomy 版本？
3. 电诈场景默认门层级：`same_subcategory` 还是 `same_leaf`？
4. 刑事/行政同叶归并是否默认开启？建议默认开启，但需人工审核行为 key 冲突。
5. 非 linkable 顶层是否完全不进 S 线，还是只作为旁路统计？
6. 分层门覆盖率门槛是否沿用 80%？建议沿用。
