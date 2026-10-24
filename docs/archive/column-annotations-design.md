# 字段标注（P0-4）—— 描述 / 枚举值 / 值域

> 状态：**已落地**（2026-10-23，A~D 四段同批，未提交）。
> 账本：`docs/pending-worklist.md` §P0-4。前序设计：`docs/archive/data-governance-product-design.md`（数据地图 P1b / 分级 P2a）。
> 一句话：把数据地图从**只读目录**变成**可治理资产**，并让这些人工知识**进提示词**。

---

## 1. 要解决什么

数据地图（P1b）能看表、看列、看引用，但**看不出一列的业务含义**；数据库注释常年缺失或写的是
「status」这种废话。而 NL2SQL 错得最多的不是语法，是**取值猜错**（`status='已完成'` vs `status='done'`）。

三样东西，都是**人写给模型看的**：

| 字段 | 作用 | 是否进提示词 |
|---|---|---|
| `description` | 这一列的业务含义（优先于数据库注释） | ✅ |
| `enum_values` | 已知取值集合 | ✅（限量） |
| `range{min,max}` | 值域，**字符串** | ✅（只作提示） |

⛔ 不参与 SQL 校验、⛔ 不参与脱敏/分级、⛔ 不改执行链路 —— 与 RLS / 成本防护是**完全并行的另一条线**。

---

## 2. 存储

`data/{tenant}/column_annotations.json`：

```json
{"orders": {"status": {"description": "订单状态", "enum_values": ["paid", "refunded"],
                       "range": {"min": "", "max": ""},
                       "updated_at": "2026-10-23T10:00:00+00:00", "by": "alice"}}}
```

四条决定：

1. 🔴 **与分级（`data_levels.json`）、脱敏（`masking.json`）分文件**。三者读法不同：分级只在配置屏读、
   脱敏在查询出口热路径读、标注**每问都读**。混存会让每次读提示词都去解一份含脱敏规则的大 JSON。
2. 🔴 **三项全空 ⇒ 删除该列**（列都空了连表键一起删）。否则配置文件里堆满空记录，配置屏一片
   「有标注」的假象。
3. 🔴 **值域保持字符串、不做数值校验**：`2020-01-01`、`A-001` 都照存。它进提示词帮模型写对 WHERE，
   不是约束。
4. **文件解析失败 ⇒ 按「没有标注」处理**（⛔ 不是抛错）。配置屏这时显示「—（读取失败）」，
   与「没标注」分开；再保存一次就把它重写成合法 JSON（**写是唯一的恢复路径**，与 RLS 的 PUT 同一条纪律）。

### 已知边界

- 🔴 **同名列跨库共用标注**：键是**表名**（不带库名）。因为提示词注入侧按 schema 里的无库名表名匹配，
  改键就得同步改注入侧。MySQL 多库数据源里两个 `orders` 会互相覆盖 —— 登记为已知限制，未修。
- 单字段枚举落盘上限 **500**（防误粘贴）；单字段描述 500 字；总字符 4000 超出整条丢弃并 WARNING。

---

## 3. 提示词注入（成本红线）

`prompt_block(tables)` 的形态：

```text
字段备注（业务口径，优先于数据库注释；值域只是提示，不是约束）：
  orders.status — 订单状态；取值: paid / refunded（共 87 个，仅列前 50）
  orders.amount — 订单金额；范围: 0 ~ 999999.99
```

三条纪律：

1. 🔴 **只注入本次 schema 里出现的表**。全库标注每问都进 prompt 是成本事故（记忆
   `prompt-cache-prefix-order`：成本取决于「多少 token 是新的」）。
2. 🔴 **没有标注 ⇒ 返回空串**，调用方跳过拼接 ⇒ 提示词**逐字节不变**，前缀缓存不失效。
3. 🔴 **枚举进提示词单字段截到 50 并提示总数**（`MAX_ENUM_IN_PROMPT`）。截断是**提示词侧**的事，
   配置屏要看得到全部（所以落盘不截）。

接入点两处：

| 路径 | 落点 | 说明 |
|---|---|---|
| 主管线 | `api/pipeline.py` Step 1 | `_schema_tables` 取表名 → `prompt_block` 追加在 schema 之后 |
| SQL 修复 | `_build_fix_schema` | `if not lines: return fallback` **之后**追加，相关表才带 |

🔴 顺手修的老问题：`_schema_tables` 原来只认 `CREATE TABLE`，但**向量检索**那条路给的是
`[table]` 头部（`to_prompt_info`）⇒ 正则恒空，连原有的「定位 N 张相关表」提示都失效。现补
`^\[([A-Za-z_][\w.]*)\]` 兜底。

---

## 4. API

| 方法 | 路径 | 门 | 作用 |
|---|---|---|---|
| GET | `/api/v1/column-annotations` | `masking_config` | 整份标注 |
| POST | `/api/v1/column-annotations` | `masking_config` | 设置/清除一列（空 ⇒ 删） |
| GET | `/api/v1/column-annotations/export` | `masking_config` | 导出 CSV（BOM，ASCII 文件名） |
| POST | `/api/v1/column-annotations/import` | `masking_config` | 导入 CSV，返回四项计数 + 逐行错误 |
| GET | `/api/v1/column-annotations/lint` | `masking_config` | 体检，只报告 |
| GET | `/api/v1/admin/datasources/{id}/catalog` | admin | 每列带 `annotation`（读面，**不新增入口**） |

审计：设置/清除记一条；导入记「新增 N · 更新 M · 清除 K · 跳过 S」。

🔴🔴 **路径为什么叫 `/column-annotations` 而不是 `/annotations`**（10-23 用户实测 422 后改的）：
`/annotations` 已被 **NL2SQL 标注**（`routes_crud_training.py`，字段是 `question` / `original_sql`）占用，
而 `routes.py` 里 `crud_router` **先** `include_router`。FastAPI 是**先注册的先匹配**，于是：

| 本模块的意图 | 实际打到 |
|---|---|
| `POST /annotations`（存字段标注） | `AnnotationCreate` ⇒ 422 `question`/`original_sql` Field required |
| `GET /annotations/export`（导出字段标注） | NL2SQL 的训练数据 CSV |
| `GET /annotations`（读整份标注） | NL2SQL 标注列表（形状完全不同） |

只有 `/import`、`/lint` 不撞——所以「部分能用」最容易骗过人。
⚠️ **单元用例当时全绿**，因为它们直接 `RA.set_annotation(...)` 调处理函数，从不经过装配。
⇒ 新增 `test_装配后的真实路由里没有重复的_method_路径()`（装配层判重）+ 变异 N6。

### 导入导出格式

```csv
table,column,description,enum_values,range_min,range_max
orders,status,订单状态,"[""paid"",""refunded""]","",""
orders,amount,订单金额,"","0","999999.99"
```

- 枚举格是 **JSON 数组**：逗号/引号由 `csv` 模块兜住，往返不丢；手工填也接受 `paid|refunded`。
- 导出带 BOM（Excel 中文不乱码），导入先剥 BOM。
- 🔴 导入**一次落盘**（⛔ 逐行写文件）；空记录 = 清除；**本来就没有的算 `skipped`**
  —— 导一份没有标注的文件不该报成「删了 N 列」。
- 🔴 解析错误**必须带行号**（从 2 起）：没行号用户在 Excel 里找不到那一行。
- 上限 2 MB。

### 体检（只报告，⛔ 不阻断保存）

| code | level | 判据 | 为什么值得报 |
|---|---|---|---|
| `enum_breaking_char` | warn | 取值含 `/` 或换行 | 提示词用 `" / "` 连接、一条标注一行 ⇒ 相邻取值会被糊成一项 |
| `enum_over_prompt_limit` | info | 单字段 >50 | 进提示词会截断，用户得知道 |
| `range_inverted` | warn | min/max 都是数字且 min>max | 只看能转数字的；日期/编号不判（值域不校验） |

⛔ **没做「枚举越界」**（对照真实数据里不存在的取值）：那要扫列值，属于
`data-governance-product-design.md` §8「数据体检」P3 条件项，P0-4 不碰。

---

## 5. 界面

入口唯一：**数据源管理 → 每行「目录」→ 数据地图弹层 `ds-catalog-modal`**（`static/js/app.js`）。

- 列详情表新增「标注」列：摘要（描述 / 取值 N 个 / 范围）+ 每行一颗「编辑」。
- 编辑器**贴在被点的那一列的正下方**（`<tr v-if="editing === c.name">`，占满 8 列）：
  描述、枚举值（换行 / 逗号 / 中文逗号 / 顿号都能分）、值域 min~max；
  保存 / 取消 / 清除标注。**保存失败就地红条**，不关闭编辑器。
  🔴 是**跟着那一列走**，⛔ 不是挂在整张表末尾（10-23 用户实测反馈后改的）。
- 保存成功**就地回填那一列**（⛔ 重新内省）。
- 工具栏：「导出标注 / 导入标注 / 标注体检」。导入成功后**回读目录**（走缓存，不重新内省）。
- 三态照分级列同一口径：`{}` = 没标注（「—」）、`null` = 读取失败（「—（读取失败）」）。

### 已修：点「编辑」后整个弹层消失、再点「目录」打不开（2026-10-23 用户实测）

根因两处，都在前端：

1. 🔴🔴 **`annEnumCount` 写在 `computed:` 里，模板却写成 `{{ annEnumCount() }}`** ⇒ 渲染期
   `TypeError: annEnumCount is not a function` ⇒ Vue 把整棵子树卸掉（弹层消失）。
   ⚠️ **父组件的 `catalogDs` 仍是「已设置」** ⇒ 再点「目录」赋的是同一个对象 ⇒ 不触发重渲染
   ⇒ 表现为「进不去了」。**修好后也不会自愈**——这个状态只能靠刷新页面恢复。
2. 「清除标注」按钮判的是 `hasAnn(cur)`（**整张表**）而不是正在编辑的那一列 ⇒ 永远不显示。
   改用 computed `editCol`。

**为什么装置没拦住**：`compile()` 只判语法，`annEnumCount()` 语法完全合法；这个 `TypeError`
是**运行期**的，而且首屏不报（编辑器那段 `v-if` 关着，渲染函数没走到）。原用例里那句
`assert "annEnumCount()" in cat` 反而**把 bug 焊成了绿**。
现已加 `test_computed_绝不能当函数调用()`（扫全仓组件：computed 键不得在模板里带括号调用，
带抽取退化下限），变异 M8 实测红。

---

## 6. 装置

`tests/test_column_annotations.py`（22 条）

- 规范化 / 删除语义 / 快照隔离 / 坏文件 / 提示词三形态 / >50 截断 / 按表过滤 / 上限行数 /
  API 三例 / **导出→导入往返逐字段相等** / 空记录清除 vs skipped / 行号 / 缺表头 / 竖线写法 /
  三条体检规则
- 变异（逐条实测红）：N1 枚举不去重 · N2 清空留空记录 · N3 不截断 · N4 不按 schema 过滤 ·
  N5 交出内部字典 · D1 导入不删 · D2 导出丢描述 · D3 体检不查分隔符

`tests/test_portal_templates_compile.py::test_字段标注在数据地图里可编辑`

- 入口挂每一列 · 读取失败≠没标注 · 枚举以数组发送 · 失败提示归调用点 · 保存后回填 ·
  清除路径 · 换表收起 · **导入/导出/体检三个入口都在**
- 变异：M1 删 `openAnn` · M2 失败态并进「没标注」· M3 静默保存失败 · M4 不回填 ·
  M5 整颗导出按钮删掉 · M6 导入后不回读 · M7 删体检入口 · **M8 `annEnumCount` 带回括号**（已入装置）

`test_computed_绝不能当函数调用()` —— 扫 `app.js` 每个组件的 computed 键，判模板里有没有带括号调用。
它补的是「compile 能过、运行期才炸」这一类；M8 是它的红色变异，已接进 `scripts/mutate.py`。

**装置接线（2026-10-24）**：上面这 6 条后端变异（N1~N6，含路由撞车）与 9 条前端变异
（M1~M9）**全部**在 `scripts/mutate.py` 里，`--list` 逐条可列、逐条实测红、逐字节还原。
⚠️ 之前有一段时间 D1~D3 / M1~M7 只是**手跑过一次**、没进装置 —— 那等于没有；文档写着「已验」
而装置里查不到，是最容易骗过下一次复核的形状。

---

## 7. 运维

- 配置改动**即时生效**（进程内 store 缓存 + 每次读文件锁内快照），无需重启。
- 导出/导入是**跨空间搬标注**的唯一官方通道；跨库同名列的边界见 §2。
- 观感未验：记忆 `pending-browser-verification` #253（编辑器在窄弹层里挤不挤 /
  导入结果条 / 体检面板）。
