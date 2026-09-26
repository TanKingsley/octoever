# 成本口径 ①：把「前缀缓存命中的输入 token」记下来并让它可见（设计稿）

> 状态：✅ **已拍板并施工完成**（2026-09-26）。施工记录与**推翻的草案判断**见 **§10**。
> 用户拍板三件：**① 只做展示口径**（不加缓存单价列、不静默乘系数）·
> **② 展示范围 = 明细 + 聚合命中率** · **③ 文案 = 只陈述事实**。
> 🔴 **本稿 §9 记的 `_insert_record` 降级防御经实测做不到，已删** —— 原因见 §7，
> 那是一处**不能靠代码兜住**的地基性事实，不是待办。

---

## §0 三句话结论

1. **偏差是真的、方向是高估**：provider **自动开着前缀缓存**，usage 里给了缓存命中数，
   而 `prompt_tokens` 是「**命中 + 未命中**」的总数（实测 `2064 = 1920 + 144`，**93% 命中**）。
   本仓成本层只读 `prompt_tokens`、从不看那两个缓存字段 ⇒ 命中那部分按**未命中单价**记了一笔。
2. **本批只让偏差可见，不修偏差**：`cached_tokens` 一列**只做展示**，
   `cost` 金额**逐字不变**（预算巡检 / 告警 / `limit_action="block"` 行为不动）。
   ⇒ 预算池仍会比真实提前触发，这是**有意留下**的。
3. 🔴 **承重的是那条 `ensure_*` 补列腿**：ORM 一旦声明了这一列，它就会进**每一条**语句
   （含 `count(*)` 探针）⇒ 补列没生效 = **整个成本模块读写全停**（§7），
   而不是「丢一个展示字段」。

---

## §1 实测（不是推测）

| 事实 | 证据 |
|---|---|
| 缓存字段三家形状不同 | DeepSeek 顶层扁平 `prompt_cache_hit_tokens`；OpenAI 系 `prompt_tokens_details.cached_tokens`（`Optional[...] = None`，且 **DeepSeek 根本不发**）；langchain 规范化 `usage_metadata.input_token_details.cache_read` |
| 有 provider **不上报**缓存 | `llm/engine_providers.py:120/198/310`（poweragent / dify / fastgpt 自造 metadata）⇒ 必须落 `NULL`，⛔ 不是 0 |
| `prompt_tokens` 是**总数** | 生产实测 `2064 = 1920 + 144`；D11 那次 1920 命中出在**流式**路径上 |
| 这两个字段在仓里**零引用** | 全仓 grep 确认（`src/` `tests/` `docs/`）⇒ 全新字段，没有兼容包袱 |

## §2 为什么必须加列：⛔ 不复用 `image_count`

`cost_records`（`models/cost.py`）**没有任何 JSON / 自由文本列**，16 列全强类型
⇒ 零 DDL **无处落脚**。

`image_count` 今天恒 0、计价公式从不读它，看着可以「零迁移复用」—— **不做**：
那句注释的意思是「**还没**算」，真落地图片计价那一刻 ① 图片数已被覆盖 ⇒ 图片计价永久错；
② 被覆盖的值**已落库**，回不去。本仓对「复用孤儿列」有成文禁令
（`models/utilities.py` 讲 `tenants.skills` 那段：复用 = 把「看到它 = 遗迹不是待办」
那条注释变成错的）。

## §3 🔴🔴 四个压扁点 —— 只改派发点是**不够**的

缓存信息到成本层之间有**四道只留两个 int 的窄门**：

| # | 位置 | 说明 |
|---|---|---|
| 1 | `cost/store.py` 垫片**非流式** | 手上是原始 `CompletionUsage`，只取了两个 int |
| 2 | `cost/store.py` 垫片**流式** | 同上 |
| 3 | `CostTrackingLLM.astream` | 用量在 `usage_metadata`，只取了两个 int |
| 4 | `llm/langchain_agent.py` 通用 `astream` | 把 `usage_metadata` 压成 3 键 dict —— ⚠️ **那个 dict 被所有调用方丢弃**，改它「看起来像修好了，其实什么都没变」，⛔ 不碰 |

第 2、3 条的载体是 `_Recordable.__init__` —— **第一现场**，它在缓存信息**到达派发点之前**
就把它丢了。而 2/3 正是**流式**路径，**第 3 条就是 agent 路径**（花钱最多的一条）。

⇒ 只改派发点的结果是「**非流式有值、流式恒 `NULL`**」：在审查里看着对、在非流式用例里也绿，
而真正重要的那条路**永远是空的**。这是本批最危险的单一失败形态，由 `test_*_records_cached_tokens`
（三条通道各一条）钉住。

## §4 取值的唯一实现必须是**全函数**

`_usage_pair` 是在**生成器的 `finally` 块**里被调的，**在 `_record` 的保护性 `try` 之外**。
⇒ 一个会抛的取值器**不被兜住**：shim 路径 → `langchain_agent` 捕成「降级」并
**截断用户已收到的答案**；agent 路径 → `loop.py` 把这一轮报成「**模型调用失败**」。
而这一切只为了一列展示字段。

⇒ `_cached_of` 按「构造上全函数」的纪律写：任何嵌套访问都 `(get(u, k) or {})`，
任何异常（含敌意对象的 `__getattr__`）都吞成 `None`。三家形状依次探测，
⛔ **不放进 `llm/langchain_agent.py`**（`cost/store.py` 刻意不 import langchain，
反向依赖会造出「成本层 → LLM 层」的真 import 边）。

⚠️ **子集关系只在「规范化对象」上成立**：Anthropic 原始 `usage.input_tokens` **不含**缓存 token，
是 langchain 把它加回去的。⇒ 将来若有人把取值器指向**原始** Anthropic 对象，
`cached <= input` 会**静默反转**、界面开始说谎（前端那条夹取分支只挡脏值，不挡这个）。

## §5 🔴 三态：`NULL` = 不知道，`0` = 确实没命中

列必须写成 `Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)`。
三条都是实测（SQLAlchemy 2.0.52）得来的，⛔ 别凭直觉改：

1. **`Mapped[int]` 隐含 `nullable=False`** —— 只有 `int | None` 才可空。
2. 🔴 **`default=0` 会在属性显式为 `None` 时照样生效**（实测：传 `None` 进去、落库得到 `0`）
   ⇒ 对**所有不上报缓存的 provider**（ollama / poweragent / dify / fastgpt）**每次调用**都发生。
3. 🔴 `Mapped[int]` + 无 default + 传 `None` ⇒ `NOT NULL` 违例；那是个 **`IntegrityError`**
   ⇒ `_insert_record`（只捕 `IntegrityError`）**误诊成主键冲突**、重试 3 次、
   最后打出「连续 3 次主键冲突，放弃」⇒ **一条 nullability bug 被误诊成主键撞车，记录被丢掉**。

### 聚合命中率

- 分母**只能是「有可信数据的那些行」的 `input_tokens`**。拿全体 `input_tokens` 当分母
  会把历史行 / 不上报的行的输入量当成「没命中」，**系统性拉低**命中率 ——
  与「成本被高估」同一类的不准。
- 桶里同时带 `cache_known_calls` / `cache_unknown_calls` / `cache_known_input_tokens`。
- 分母 ≤ 0 ⇒ `cache_hit_rate = None`（**数据不足**），⛔ 不是 `0.0` ——
  后者是在说「一次都没命中」。**一次调用都没有的模块**同理（桶初值就是 `None`）。
- 比率**后端算好**（`_cache_rate` 是全仓唯一实现）：前端自己重算必然有人拿全体当分母。

## §6 🔴 「—」的歧义（本设计最危险的单一属性）

`_record_from_row` 用 `getattr(row, f, None)` —— **读侧是宽容的**。于是
**「功能完全没接上」与「正确地显示未知」长得一模一样**（都渲染成「—」）。
⇒ 任何「断言那个键存在」的用例，在功能**全死**时照样绿。
⇒ 用例一律断言**具体数值**；前端契约也只认逐字的键名（§10）。

## §7 🔴🔴 补列没生效 = **整个成本模块停摆**（不是「丢一列展示字段」）

`models/cost.py` 一旦声明了这一列，它就在**每一条** ORM 语句里：

| 位置 | 后果 |
|---|---|
| `_ensure_loaded()` 里 `_has_records()` 的 `count(*)` 探针 | **连建成本模型都建不了**（`CostStore._ensure_loaded` 共用这张表） |
| `get_all_records()` | 它是 `background.run_cost_patrol` 的**唯一数据源** ⇒ 预算预警与 `limit_action="block"` 自动停用**永久静默停摆**（巡检体整个包在 `except Exception → logger.warning` 里） |
| `get_stats()` | `/cost/stats` 500，成本页整页死 |
| `_insert_record()` 的 INSERT | **这一笔钱真的丢** |

**实测证据**：`tests/test_cost_cache_tokens.py::test_missing_column_takes_down_the_whole_cost_module`
把这三件事都钉住了（建模型 / 读 / 写，全部 `OperationalError`）。

### ⛔ 已否决：`_insert_record` 里「去掉该字段再写一次」的降级

草案 §9 提议捕 `TypeError` / `OperationalError`、`data.pop("cached_tokens")` 后重写一次，
理由是「漏记比重复记更糟」。**实测该降级不可能生效**（施工时被用例打红才发现）：

```python
session.add(CostRecordORM(**data))     # ← 是 ORM 对象
```

**映射过的列无论 kwargs 里有没有都会进 SQL**（实测：`data.pop` 后 `CostRecordORM(**data)`
照样带 `cached_tokens` 属性，INSERT 的列清单不变）。弹出字典键纯属白做。
更早一步，`add_record` 开头那句 `_ensure_loaded()` 的探针会先炸 ——
连 `_insert_record` 的 `try` 都进不去。

⇒ **删掉了那版防御**（死的安全代码比没有更坏：注释在宣称一件事，代码做不到）。
真能救的写法只有绕开 ORM（`sa.insert(表).values(**data)` 的 Core 路径，列清单只含 dict 里的键），
但那要么做一半（JSON 回填那条腿仍会炸）、要么把一个「读侧完全没护栏」的残缺降级模式
变成正式契约 —— 而它买到的东西很少：补列永久失败时那些行也永远读不出来，
补列只是暂时失败时下次重启就自愈。**判断：不值得，不做。**
⇒ 结论是让那条 `ensure_` 腿**成功**，并把它的失败文案**点名后果**（`models/base.py` 已按此写）。

## §8 取名与文案：⛔ 别叫「缓存命中」

🔴 本仓**已经在用**「缓存命中」指 **NL2SQL 结果缓存**
（`metrics_business.nl2sql_cache_hit_rate`、`stats/aggregator.py`、`dashboard.html`、
`api/pipeline.py` 里 `cache_hit` 指的是**整个 LLM 调用被跳过**）。
两个仪表盘上两个意思 = 客诉生成器 ⇒ 文案一律写 **「前缀缓存」**。

「**其中**」这个词**必须留** —— 它编码了「子集」这个关键事实
（`input_tokens` 本身**已含**命中那部分 ⇒ 绝不能再乘一次价，同 `image_count` 那条口径）。

### 🔴 已知局限（用户拍板下**有意接受**的代价，不是漏写）

文案**只陈述事实**：「其中前缀缓存 N（X%）」，⛔ **不写**「因此金额偏高」。
⇒ **用户看到命中率，不会被告知命中部分仍按全价计**，可能误以为已打过折。
要改这个口径 = 改那句话，不是改这里。

比率渲染**必须夹取**：只在 `0 <= cached <= input` 时显示百分比，
否则只显示原值 —— ⛔ 不能让脏值渲染成「命中 300%」。

## §9 逐文件改动

| # | 文件 | 改动 |
|---|---|---|
| 1 | `models/cost.py` | 新列 `cached_tokens: Mapped[int \| None]`（可空、`default=None`） |
| 2 | `cost/store.py` | 全函数 `_cached_of` / `_get_any` / `_as_count`；`_usage_pair` 扩成三元组 |
| 3 | `cost/store.py` | `_Recordable(..., cached=None)`（**只在知道时才加那两个键** ⇒ 存量路径一字不变） |
| 4 | `cost/store.py` | 三个出口串起来（垫片流式 / 垫片非流式 / `astream`） |
| 5 | `cost/store.py` | `CostRecord.cached_tokens`（放 `record_type` **之后** ⇒ 不动位置参数） |
| 6 | `cost/store.py` | 两个计价函数都传 `cached_tokens=cached_t`；⛔ `cost_val` 一个字符没动 |
| 7 | `cost/store.py` | 桶 + 明细加字段（含分母、未知条数、后端算好的比率） |
| 8 | `api/routes_cost.py` | 明细序列化白名单加字段（**两处白名单都要加**） |
| 9 | `models/utilities.py` | `ensure_cost_record_cache_columns`（照 `_ensure_columns` 薄封装 + 表存在守卫） |
| 10 | `models/base.py` | `init_meta_db()` 加一条腿；⚠️ 文案**点名后果**（§7） |
| 11 | `alembic/versions/d4e5f6a7b8c9_*.py` | 迁移**自带存在性守卫**（见下） |
| 12 | `static/user.html` | 四处：模块卡一行 + 两张明细表输入格一行（`rowCacheHint` 三态） |
| 13 | `tests/test_cost_cache_tokens.py` | 24 条（§10） |
| 14 | 本文件 | 设计稿 |

### 🔴 我的迁移自带守卫（顺带查出的存量隐患）

运行期 `init_meta_db()` **无条件**跑那条 `ensure_*` 腿，「先重启、后 alembic upgrade」是常态
⇒ 那次 `upgrade()` 必须静默跳过，否则撞 MySQL 1060 duplicate column。

⚠️ **存量那三个补列迁移用的是无保护的 `op.add_column`**
（`a5b6c7d8e9f0` / `b6c7d8e9f1a2` / `f4a5b6c7d8e9`），在同样场景下**会失败** ——
这是**已登记的待办**（本仓另一笔账），⛔ 本批**不顺手改它们**（越界）。

## §10 验证：24 条用例 + 16 条变异**全部按预期变红**

命令：`PYTHONPATH=src .venv/bin/python -m pytest tests/test_cost_cache_tokens.py -q --no-cov`
（**`--no-cov` 必须**）。**本仓铁律：没红的用例是空用例** ⇒ 每条都用变异自证过。

| 变异 | 打红的用例 |
|---|---|
| 断掉 `_Recordable` 的串接（只留派发点取值） | T1 三条通道 + 三出口一致 |
| ORM 列改 `default=0` | 未知 ⇒ `is None` |
| 计价公式减掉 cached（三处） | `cost` 逐字不变 |
| `ensure_` 直接 `return []` / DDL 改成 `NOT NULL DEFAULT 0` | 旧表补列 + 四个读方 |
| dataclass 加字段不加列 | 字段集 `<=` 列集 |
| dataclass 默认值改 `0` | 遗留 JSON 回填 |
| 取值器改成裸嵌套访问 | 全函数 |
| 命中率分母改成全体 `input_tokens` / 桶初值 `0.0` | 已知行为分母 / 数据不足报 `None` |
| 无条件塞那两个键 | 零扰动（用量 dict 逐字相同） |
| 夹具不再摘列 | 缺列的爆炸半径 |
| 迁移去掉存在性守卫 | 列已存在时不抛 |
| 前端去掉 `null` 守卫 | `rowCacheHint` 三态 |
| 模板引入**结构**错（标签不闭合） | 模板真编闸门 |
| 去掉「仅统计有上报的 N/M 次」 | 键名/覆盖面静态闸门 |

前端的真检查（本仓纪律）：`user.html` 是**手写无构建页** ⇒ 用
`frontend-agent/node_modules/@vue/compiler-dom` **真编**一遍 in-DOM 模板
（⛔ 不是「看着对」、也不是 `node --check`：结构错直接**白屏**而静态断言全绿）。
⚠️ 实测边界：编译器**容忍** `v-if` 里括号不闭合这类**表达式**错（留到运行期才报），
闸门抓的是**结构**错。

施工中被用例打红、因而**改正**的三处（记在这里，别重蹈）：
1. 🔴 **§7 那版降级防御做不到**（ORM 映射列必进 SQL）⇒ 删除，改为钉住真实爆炸半径。
2. 🔴 **桶初值的错误在「有数据」的用例里不可见**：有行的桶每行都会就地重算、
   把初值覆盖掉 ⇒ 必须**额外**断言「一次调用都没有的模块也是 `None`」，否则那条变异是绿的。
3. 🔴 **只显示命中率是一个新的误导数字**：模块有 100 次调用、只有 3 次上报缓存时，
   `其中前缀缓存 300（50%）` 会被读成「这个模块一半是缓存命中」。
   ⇒ 补一句**事实性**的覆盖面「仅统计有上报的 3/100 次」（仍属「只陈述事实」，不解释金额）。

## §11 风险

**产品**

1. **上线头几周聚合命中率基本是空的**（只有新调用 / 支持该字段的 provider 才有数据）
   ⇒ 显示「数据不足」，⛔ 不是 `0%`。
2. 🔴 **文案只陈述事实 ⇒ 用户不会被告知「仍按全价计」，可能误以为打过折**（§8，已拍板接受）。
3. **本批只让偏差可见，不修偏差** ⇒ 预算池仍会比真实提前触发。

**工程**

4. 🔴 **四个压扁点漏一个 = 某条通道永远没数据，且不报错**（表现是「有些记录有值、
   有些全是 `NULL`」，极易误读成「那些调用真的没命中」）。
5. 🔴 **`ensure_` 腿失败 = 整个成本模块停摆**（§7），而失败本身只是一条 warning。
6. **新迁移挂在 `bb22cc33dd44` 之后，而那条到底跑没跑至今未确证**（用户报的
   `alembic current` 输出与 `alembic heads` 同形）。本批不受影响（两条腿兜底），
   但迁移链的诚实性这笔账仍在。
7. **存量三个无保护迁移**（§9）：任何「先跑过应用、后又 `alembic upgrade head`」的机器
   都可能在 `retry_count` 那步失败。

## §12 部署

- 🔴 有 `.py` 改动 ⇒ **请重启 :8000**（无 `--reload`）。
- ✅ **迁移写了但不要求跑**：补列由 `init_meta_db()` 启动时幂等完成。
- ⚠️ 重启后确认启动日志里**没有**那条点名后果的补列失败 warning（有就是 §7 走到了）。
- 静态页 `user.html` 改完**即生效**；本批不碰 `frontend-agent/` ⇒ 无 dist 构建。
