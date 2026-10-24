# 按租户能力开关（商业分层）设计方案

> 适用：要给**不同客户开通不同模块**（数据问答 / 智能提取 / 爬虫采集），平台方一处配置、租户间互不影响。
> 面向实现者：每一节都精确到**文件:行号**，可以直接照着改。
> ✅ **状态：已实现并已提交**（`a0159b2` / **v0.104.0**）。
> ⚠️ 原文写的是「**设计稿，尚未实现**」—— 那是**写作时点**的实况，已过期（2026-09-24 订正）。
> **落地判据**（现查）：读取/缓存 `utils/tenant_features.py::get_features`（`:59`，进程内 TTL）·
> 闸门工厂 `utils/module_gate.py::require_module`（`:37`，未开通抛 403）·
> **真实挂闸点 8 处**（`api/routes_query.py:85` · extraction 四文件 · `crawl/routes.py:116` 与
> `crawl/data_source_routes.py:42` · `api/routes_agent.py:104`）·
> 执行层兜底 `crawl/runner.py:178` / `crawl/scheduler.py:108` 直调 `is_enabled` · 迁移 `f5a6b7c8d9e0`。
> ⚠️ 落地比本稿**多一个模块键** `agent`（智能调度，第 4 个模块）。
> 三条关键语义已由产品侧拍定（见 §2）—— **那三条仍是权威口径，别因为"已实现"就跳过**。
>
> 基线：2026-09-22 由「商业分层 + 物理拆解」讨论触发。
> 关联：[module-assessment.md](module-assessment.md)（模块现状评估）、
> [architecture.md](../architecture.md)、[deploy.md](../deploy.md)、
> [crawler-production-gaps.md](crawler-capability-report.md)。

---

## 0. 先回答三个最常被问的问题

**① 大概多少工作量？**
全量 **6.25–9.25 人天**（单人，含测试）；只做后端闸门 + API 写侧（可用脚本验证全部语义）**3.25–4.25 人天**。
分阶段见 §11。

**② 会不会影响现有客户？**
只要默认值写对（§4.3），**不会**。写错就是"升级即所有客户模块全关"——这是本方案**唯一的致命失败模式**，
所以 §4.3 和 §12 的 R7 要反复看。

**③ 最大的技术风险是什么？**
**热路径**。现在每个业务请求解析租户是**纯内存**的（读 JWT claim，零查库，见 §3.2）。
加能力判定等于在一条零 IO 的路径上加一次 DB 往返——必须缓存，且**缓存必须带 TTL 兜底**（§5）。

---

## 1. 目标与非目标

### 目标

| | |
|---|---|
| 商业分层 | 平台方能按租户开关三个业务模块，租户间完全隔离 |
| 操作者 | **仅平台 SuperAdmin 可写**，租户管理员**只读** |
| 关闭语义 | 隐藏入口 · 接口 403 · **拦截新任务** · **不杀在跑的任务** · **保留全部历史数据** |

### 非目标（本方案不做，避免以后被当成漏做）

- **不做物理拆解**（不按模块裁掉部署单元、不拆进程/容器）。那是独立的一步，本方案只解决"同一份部署对不同客户表现不同"。
- **不做计费 / 订单 / 自助升降级**。能力是平台方手工配置的策略位，不是交易系统的产物。
- **不做新后台、不开新端口、不新建页面**（理由见 §8）。
- **不动任何前端构建产物**（`frontend-crawl/`、`frontend-extraction/` 的源码要改，但流程沿用现有 vite 构建）。

> **与既有开关的关系**（避免混淆）：仓库现在唯一的部署级开关是 `ENABLE_PLAYWRIGHT`
> （[Dockerfile:8](../../Dockerfile#L8)，默认 0）。它是**基础设施级、全局、构建期**的
> ——决定镜像里有没有浏览器。本方案的 `features` 是**租户级、运行期、可随时改**的。
> 两者正交，可共存：一个租户可以"开通爬虫"但整个部署没装 Playwright（那就用非渲染模式抓）。

---

## 2. 决策记录（产品侧已拍定）

| # | 问题 | 决策 | 影响 |
|---|---|---|---|
| **D1** | 读接口放不放行？ | **不放行**（全拦） | 实现更简单：闸门不需区分读写谓词，整片前缀一刀切 |
| **D2** | 失败重试算不算新任务？ | **不算**，放行 | 闸门必须按**调用来源**判定，不能简单加 if（§6.2） |
| **D3** | SuperAdmin 豁免吗？ | **不豁免** | 不需特例分支；代价是排障路径变长（§6.4） |
| **D4** | 跨模块联动被切断怎么办？ | **⚠️ 待定** | `crawl_extraction_link` 是全局开关，见 §12 R10 |

### 2.1 三条决策拼出的不变式

> **闸门只挡「新进入系统的工作」；已经进入系统的工作，一律让它走完。**

D2（重试放行）与「不杀在跑的任务」是同一条规则的两面——重试是既有执行流的延续，不是新工作。
实现时**照这个不变式写**，比照三条 decision 逐条写更不容易出错。

### 2.2 D3 的一个真实收益（要写进运维手册）

超管不豁免 ⇒ 平台方通过**正常 API 也进不去**被关闭的模块 ⇒ 平台方每一次"进去看客户数据"都**必须先改开关**，
而改开关**有审计留痕**。比"超管随时可看"更干净。

代价：客户报"我们的数据不见了"，**在 API 层看不见任何东西**。排障第一步必须是查开关状态，而不是怀疑数据丢失：

```bash
# 平台路径不受模块闸门影响，始终可查
curl -H "Authorization: Bearer $SUPER_TOKEN" http://localhost:8000/api/v1/admin/tenants
```

---

## 3. 现状事实（全部已核实，2026-09-22）

### 3.1 完全不存在 per-tenant 开关机制

彻底 grep 过 `feature_flag` / `enabled_modules` / `module_gate` / `capabilities` / `entitlement` / `license` / `tier` / `plan`
—— **命中全是无关词**（LLM 的 `explanation` 字段、爬虫入队去重的 `planned`、prompt 里的 `"## Capabilities"` 文本）。

现有的"开关"全是**全局/平台级**，无一带租户维度：

- `.env`：`backup_enabled`、`cache_enabled`、`doc_retrieval_enabled`、`ENABLE_PLAYWRIGHT`
- `PlatformSetting` 表：`crawl_extraction_link`、`crawl_auto_approve`、`crawl_templates_global`（**该表无 `tenant_id` 列**，不能复用来做 per-tenant）
- per-user 的 `enabled`：单条告警规则/渠道的启用位

### 3.2 租户解析 = JWT claim，请求期零查库

```
JWT payload {"sub":username, "tenant":tenant_id, "role":role, "tv":token_version}
  ↓ verify_token                       auth/jwt_handler.py:70-81
TenantMiddleware.dispatch              middleware/tenant.py:117-135
  → request.scope["tenant_id"|"username"|"role"]
  ↓
get_tenant(request)                    api/deps.py:48-56   ← 只读 scope，不查库
```

**这是全案最重要的事实**：租户解析现在是纯内存的。任何"每请求读一次租户能力"的设计，
都是在零 IO 路径上加一次 DB 往返。见 §5。

### 3.3 三个模块的执行咽喉点

| 模块 | 咽喉函数 | 覆盖 | 是否单一入口 |
|---|---|---|---|
| 爬虫 | [crawl/runner.py:142](../../src/octoever/crawl/runner.py#L142) `launch_run` | 手动 + 定时 + 重试 | ✅ 单一 |
| 智能提取 | [extraction/engine.py:128](../../src/octoever/extraction/engine.py#L128) `run_task` | 手动 + 定时 + 补齐 | ❌ **另有 `retry_failed` 独立路径** |
| 数据问答 | [api/pipeline.py:272](../../src/octoever/api/pipeline.py#L272) `run_pipeline` | `/query` + `/query/stream` | ❌ **不含 `/execute`、`/execute-curated`** |

爬虫来源的封闭集合（全仓只有三种，已核）：

| `trigger` | 调用点 |
|---|---|
| `manual` | [crawl/routes.py:908](../../src/octoever/crawl/routes.py#L908) |
| `schedule` | [crawl/scheduler.py:131](../../src/octoever/crawl/scheduler.py#L131) |
| `schedule_retry` | [crawl/scheduler.py:190](../../src/octoever/crawl/scheduler.py#L190)、[:193](../../src/octoever/crawl/scheduler.py#L193) |

提取侧的三个入口：

- `run_task` [extraction/engine.py:128](../../src/octoever/extraction/engine.py#L128) —— 主执行
- `resume_task` [:345](../../src/octoever/extraction/engine.py#L345) —— **内部调 `run_task`**
- `retry_failed` [:377](../../src/octoever/extraction/engine.py#L377) —— **独立路径，不走 `run_task`**

### 3.4 路由归属：没有天然接缝

| 模块 | 路由前缀 | 好不好拦 |
|---|---|---|
| 爬虫 | `/api/v1/crawl/*`（[routes.py:110](../../src/octoever/crawl/routes.py#L110) + [data_source_routes.py:37](../../src/octoever/crawl/data_source_routes.py#L37) 两个 router 共用前缀） | 好 |
| 智能提取 | `/api/v1/extraction/*`（[routes_extraction.py:15](../../src/octoever/api/routes_extraction.py#L15) 主 + 4 子 router） | 好 |
| 数据问答 | **无前缀**：`/query` `/query/stream` `/execute` `/execute-curated` `/export` `/analyze` `/generate-report` `/format-sql` `/polish-text` `/schema*` | **难** |

🔴 **`routes_query.py` 这个 router 上同时挂着 `/system` 和 `/health`**，而
[docker-compose.yml:44](../../docker-compose.yml#L44) 的容器健康探针就是
`curl -sf http://localhost:8000/api/v1/health`。

> **给这个 router 挂整片依赖 = 关掉数据问答的租户会让容器 unhealthy → 编排反复重启 → 全站故障。**
> 这是本方案最容易踩的单个陷阱。

全仓 `APIRouter(dependencies=[...])` **零命中**，`FastAPI()` 也没有全局 `dependencies=`
——所有校验都是端点体内手写的 `_require_role(...)` / `require_permission(...)`。

### 3.5 前端入口：门户极便宜，SPA 不便宜

| | 位置 | 现状 |
|---|---|---|
| 门户爬虫入口 | [app.js:159](../../src/octoever/static/js/app.js#L159) | `<a href="/crawl">`，**无任何 v-if**，全仓唯一入口 |
| 门户提取入口 | [app.js:160](../../src/octoever/static/js/app.js#L160) | 同上 |
| 数据问答 | —— | **没有入口**，它**就是**门户主壳 `/` 本身（见 §7.3） |
| 现成范式 | app.js:161-162 | `v-if="App.can('semantic')"` ← 照抄这两行 |
| 两个 SPA 壳 | `frontend-crawl/`、`frontend-extraction/` | **都不调 `/auth/me`，都没有租户概念** |

已核实**没有第二个渲染路径**：无工作台卡片、无下拉菜单、无快捷键、无空态引导。
页面壳 `/crawl`、`/extraction` 都在 `_PUBLIC_EXACT` 里（[middleware/tenant.py:45-46](../../src/octoever/middleware/tenant.py#L45-L46)）
—— **匿名可访问** ⇒ **壳里塞不进任何按租户的信息**，SPA 想按租户隐藏只能自己重新问后端。

### 3.6 🔴 租户管理有两份实现

| | 位置 | 状态 |
|---|---|---|
| 在用 | `user.html`：入口 [375](../../src/octoever/static/user.html#L375)、模板 [1555](../../src/octoever/static/user.html#L1555)、CRUD [2929-2977](../../src/octoever/static/user.html#L2929-L2977) | 门户「管理空间」指向它（[app.js:291](../../src/octoever/static/js/app.js#L291)） |
| **孤儿** | [static/spaces.html](../../src/octoever/static/spaces.html)（311 行，[245-296](../../src/octoever/static/spaces.html#L245-L296) 独立一套完整 CRUD） | **没有任何东西链接它**，但路由还在、功能完好 |

与 v0.94「是搬不是抄」、v0.100「别把跳转当垃圾清掉」同类坑。**改的时候必须知道有两处。**

**风险可控**：[tenant_store.py:141-168](../../src/octoever/utils/tenant_store.py#L141-L168) 的 `update()` 是
**逐字段 `if x is not None` 部分更新**，且**完全不碰 `config` 列** ⇒ 孤儿页不会擦掉能力开关。

### 3.7 租户管理今天完全没有审计

[admin/tenant_routes.py](../../src/octoever/admin/tenant_routes.py) 里**一个 `audit()` 调用都没有**。
即：**现在谁改了租户名、改了哪个租户的连接串，系统不留痕。**

⇒ "加能力开关"这件事**必须连审计一起补**，不能假设"审计已经在了，顺手挂一下"。
"关掉某客户模块"是高后果动作，事后必须可追溯。

顺带记录两个**既有缺陷**（不在本方案范围内，但要知道）：

- `CATEGORY_MAP`（[audit_log.py:60-87](../../src/octoever/utils/audit_log.py#L60-L87)）有「智能提取」板块，
  但**爬虫的所有动作一条都没登记**——采集源创建/更新/删除/审批/立即抓取/模板/版本/增量基线，
  **全部落到「其他」分类 + 灰色默认色**。审计页的筛选器里，爬虫实际不可筛。
- 新增的「修改租户能力」若**不**登记进 `CATEGORY_MAP`，同样落进「其他」。

### 3.8 迁移链路

`alembic/versions/` 共 26 个 revision。

> ⚠️ **`down_revision` 必须跑 `alembic heads` 现查，不要把哈希写死、更不要用 grep 判 head。**
> 本仓历史踩过：`grep "^down_revision"` 把 26 个迁移全报成 head
> （文件里是 `down_revision: Union[str, Sequence[str], None] = ...` 带类型注解的写法），
> 曾因此接错 `down_revision` 导致双 head 分支。

可抄的加列模板：

- [d1e2f3a4b5c6_add_rag_meta_columns.py](../../alembic/versions/d1e2f3a4b5c6_add_rag_meta_columns.py) —— 加两个 `sa.JSON()`
- [f2a3b4c5d6e7_add_semantic_metric_acl.py](../../alembic/versions/f2a3b4c5d6e7_add_semantic_metric_acl.py) —— 关键约定注释：
  **「JSON 列 MySQL 不支持 `server_default`，用 ORM `default=dict` 兜底」**

同时按仓库既有的**幂等补列**范式写一个 `ensure_tenant_feature_columns(engine)`
（先例：[models/utilities.py](../../src/octoever/models/utilities.py) 的 `ensure_board_columns` / `ensure_crawl_run_retry_columns` 等 8 个）。

---

## 4. 存储设计

### 4.1 `Tenant.config` 的实际占用情况（为什么不用它）

[models/core.py:36-46](../../src/octoever/models/core.py#L36-L46) 的 `Tenant` **已经有一个 `config: JSON` 列**，
但它是**业务数据槽**，被 **6–7 个 store** 共用：

| 顶层键 | store |
|---|---|
| `crawl_sources` | [crawl/source_store.py](../../src/octoever/crawl/source_store.py) |
| `data_sources` | [crawl/data_source_store.py](../../src/octoever/crawl/data_source_store.py) |
| `datasources` | [utils/datasource_store.py](../../src/octoever/utils/datasource_store.py) |
| `crawl_templates` | [crawl/template_store.py](../../src/octoever/crawl/template_store.py) |
| `col_type_suggest` | [crawl/col_type_store.py](../../src/octoever/crawl/col_type_store.py) |
| `anti_crawl` | [crawl/anticrawl.py](../../src/octoever/crawl/anticrawl.py) |

写入统一走 [utils/tenant_config_store.py](../../src/octoever/utils/tenant_config_store.py) 的 `TenantConfigStoreMixin`：
`_get_config`（`with_for_update()` 行锁）+ `_save_config`（**深拷贝整包写回**）。它的注释明确警告过 lost-update 风险。

### 4.2 方案对比

| 方案 | 迁移 | 风险 | 评价 |
|---|---|---|---|
| (A) `Tenant.config` 加 `"features"` 键 | 无 | 🟠 必须走 mixin 的加锁读改写；与 6–7 个业务 store 同居一个 blob，任何"重置 config"会连带带走 | 零迁移，可接受 |
| **(B) `tenants` 加 `features JSON` 列** | 一个迁移 | 🟢 平台策略与租户业务数据分离 | ✅ **推荐** |
| (C) 新表 | 一个迁移 | 🟢 最干净，但为一个租户几个布尔值建表，每次读都要 join | 过度设计 |
| (D) 复用 `PlatformSetting` | — | ❌ **不可行**：该表**没有 `tenant_id` 列** | 排除 |

### 4.3 ✅ 决策：方案 (B)，`tenants` 加 `features JSON` 列

**理由**：能力是「**平台方对租户的策略**」，不是「租户自己的业务数据」。
生命周斯不同——将来做数据导出 / 租户重置 / 故障取证时，混在一个 blob 里会互相牵连。

```python
# models/core.py — Tenant 类内新增
features: Mapped[dict] = mapped_column(JSON, default=dict)
```

🔴 **默认值语义（R7，本方案唯一的致命失败模式）**：

```python
DEFAULT_FEATURES = {"nl2sql": True, "extraction": True, "crawl": True}

def features_of(tenant_id: str) -> dict:
    """缺键 = 开。存量租户读出来是 {}，必须全开。"""
    raw = _load(tenant_id) or {}
    return {k: bool(raw.get(k, True)) for k in MODULE_KEYS}
```

**两层保险，缺一不可**：

1. 列**可空** + ORM `default=dict`（MySQL 的 JSON 列不支持 `server_default`）
2. **判定函数显式「缺键 = 开」**，不依赖列里到底存了什么

为什么两层都要：如果迁移里写 `nullable=False` 且无默认值，升级那一刻存量行会失败或被填 `NULL`，
然后 `NULL or {}` 走成空能力集——若判定写成"空 = 关"，**就是全客户模块瞬间熄火**。

### 4.4 模块键名

复用仓库唯一的「模块」权威定义 [cost/store.py:235](../../src/octoever/cost/store.py#L235) 的
**`MODULE_TYPES`**：

```python
# cost/store.py 已有
RECORD_TYPES = ("extraction", "nl2sql", "crawl", "agent", "agent_memory")  # 计费口径
MODULE_TYPES = ("extraction", "nl2sql", "crawl", "agent")                  # 能力口径
RECORD_TYPE_LABELS = {"extraction": "智能提取", "nl2sql": "数据问答", "crawl": "爬虫采集",
                      "agent": "智能调度", "agent_memory": "长期记忆"}
```

**能力键直接用 `MODULE_TYPES` 的取值**，不要另起一套（如 `crawler` vs `crawl` 混用会成为长期隐患）。
中文明细复用 `RECORD_TYPE_LABELS`，前端不再各抄一份映射。

> 🔴 **2026-10-06 收窄（本节原文写的是 `RECORD_TYPES`）**：长期记忆批次给**计费口径**
> `RECORD_TYPES` 加了 `agent_memory`，而 `DEFAULT_FEATURES` 当时是
> `{k: True for k in RECORD_TYPES}` 派生的 ⇒ **加一项计费口径，能力开关也跟着长一个**。
> 那个开关**没有任何消费点**（抽取/召回都不判它），但 `describe_capabilities` 会对模型
> 逐项播报「长期记忆：未开通」—— 超管关掉它，记忆照跑，模型却在跟用户说没开。
> **那道开关是假的。**
>
> 机理是：`RECORD_TYPES` 里混了两种东西 —— **业务模块**（有屏、有用户动作、能整块关掉）
> 与**辅助性花销归属**（`agent_memory` 这种零操作、纯后台的钱）。两者不是一个集合。
> ⇒ 拆成 `RECORD_TYPES`（计费，5 项）与 `MODULE_TYPES`（能力，4 项）。
>
> ✅ **§4.3 那条不变式对本节仍然逐字成立**：对**业务模块**而言，计费口径 / 能力口径 /
> 前端 tab 仍是同一组字符串（这四项就是成本页的四张模块卡、也是 `user.html` 那四个开关）。
> 变的只是：**辅助性花销可以只进计费口径，不进能力口径。**
> ⚠️ 判据不要写成"计费口径 == 能力口径" —— 那样写会把这个刻意留出的缝重新焊死。
> 连带面见 §14.8 表格下面的补记。

---

## 5. 读取设计（全案最大的技术风险）

每个请求都要知道"这个租户能不能用爬虫"。三种做法：

| 方案 | 每请求开销 | 生效速度 | 评价 |
|---|---|---|---|
| (a) 每请求查 `tenants` 表 | **+1 DB 往返**（全站所有接口） | 立即 | ❌ 把零 IO 路径变成有 IO |
| **(b) 进程内缓存 + 写时失效** | 0（命中） | 立即 | ✅ **推荐** |
| (c) 塞进 JWT claim | 0 | **必须重登录** | ❌ 撤销不及时，能力与令牌耦合 |

### 5.1 方案 (b) 规格

```python
# 模块级
_features_cache: dict[str, tuple[float, dict]] = {}   # tenant_id -> (expire_at, features)
_TTL = 45.0
_lock = threading.Lock()

def get_features(tenant_id: str) -> dict:
    now = time.monotonic()
    hit = _features_cache.get(tenant_id)
    if hit and hit[0] > now:
        return hit[1]
    feats = features_of(tenant_id)          # 查库
    with _lock:
        _features_cache[tenant_id] = (now + _TTL, feats)
    return feats

def invalidate_features(tenant_id: str) -> None:
    """写侧调用：admin PUT 改完立即清，避免等 TTL。"""
    with _lock:
        _features_cache.pop(tenant_id, None)
```

🔴 **TTL 是必须的，不是可选的**：显式失效只在**单进程**下成立。
这个仓目前就是单进程设计（已有明确记录："任务终止是进程内语义，扩 worker/副本前须先补跨进程终止"）。
**一旦扩副本，显式失效会静默失效**——不报错、不崩，只是某些副本上的开关永远不更新，**TTL 是唯一兜底**。

> **这条耦合必须写进代码注释**，否则将来扩副本的人不会知道。
> 同时也意味着本方案给"扩副本"又加了一条前置条件（与既有的跨进程终止并列）。

### 5.2 `/auth/me` 的顺带问题

[auth/routes_auth.py:593](../../src/octoever/api/routes_auth.py#L593) 的 `/auth/me` 是前端唯一的权限来源，
由 [utils/permissions.py:75-93](../../src/octoever/utils/permissions.py#L75-L93) 的 `get_user_info` 构造。

它现在**每次调用都有 N+1 次租户表查询且无缓存**（`tenant_ids_with_names` 对每个 id 各查一次）。

能力字段加在这里最自然（响应里多一个 `features`），但**别让它更慢**——
建议把 `tenant_ids_with_names` 的结果纳入同一份缓存。

注意 `get_user_info` 的异常回退路径（`:91-93`）返回的字典**不含 `permissions`**，
新增的 `features` 也要考虑这条回退路径。

**`features` 的线上形状（照 `permissions` 的既有惯例，全量下发、不做裁剪）**：

```jsonc
{
  "username": "...", "tenant_id": "default", "tenant_ids": ["default"],
  "role": "admin", "level": 100,
  "permissions": { /* 既有，不变 */ },
  "features": { "nl2sql": true, "extraction": true, "crawl": false },   // ← 新增
  "tenant_info": [ /* 既有，不变 */ ]
}
```

**所有键都必须出现**（缺键的补 `True`），前端不做"缺键=开"的二次推断——
那样前后端就有两份默认值实现，迟早分叉。**默认值的唯一实现留在服务端**（§4.3）。

**取不到时的前端行为：`fail-open`**（不隐藏任何入口）。
理由：**服务端 403 才是权威闸门**，前端隐藏只是体验优化。
`fail-open` 的失败模式是"用户看到一个点不动的入口"（可解释）；
`fail-closed` 的失败模式是"模块明明是通的却不给用"（不可解释、且是可用性事故）。
这条与 [app-store.js:107](../../src/octoever/static/js/stores/app-store.js#L107) 既有注释的口径一致
（"后端 403 永远是权威闸门，前端只是别把没权限的人放进页面"）。

---

## 6. 服务端闸门

> 🔴 **勘误（2026-09-22，实码逐行复核）**：本节初版有 **5 处描述与实码不符**，其中两处会**直接写出 bug**。
> 已**在下面原位更正**（不静默改写，保留错处可见），另附本表备查：
>
> | # | 初版说法 | 实际 | 后果 |
> |---|---|---|---|
> | 1 | §6.2.1「`_tick` **开头** return」 | `_retry_due_runs` 在**源循环之后**（`scheduler.py:138`） | 🔴🔴 开头 return 会**杀掉禁用租户全部到期重试** → 违反 D2 |
> | 2 | §6.2 放行集合 `{"resume","retry"}` | `"retry"` 是**死值**（`retry_failed` 不走 `run_task`）；真正会卡死的 **`"dequeue"`** 未提 | 🔴🔴 关闭前已排队的任务**永远卡在 pending** |
> | 3 | §6.5「整片前缀一刀切」 | 提取前缀下 `/tasks/{id}/retry`、`/resume` 是 D2 续跑入口 | 🔴 整片挂会把它们一起 403 → 违反 D2 |
> | 4 | §6.1/§6.2 `run_pipeline`「抛异常」 | 两个调用方都是裸 `except Exception` | 🔴 403 被吞成 **500**；SSE 那条连状态码都改不了 |
> | 5 | §14.2 提取只写 `_tick` 早退 | `_catch_up`(`:114`) **先建行再 run_task** | 🟠 禁用租户每次重启堆一条永远 pending 的补齐行 |
>
> 另有三处 🟡 级补充：§6.2.1 漏了第四处 `except RuntimeError`（`scheduler.py:202-205` → 无限重排）、
> §6.1 把 `run_pipeline` 当 nl2sql 执行咽喉（`/execute`、`/execute-curated` 绕开它）、
> §6.2.1 引用的行号偏移（RuntimeError 捕获在 `:133` 非 `:130`；手动 409 在 `:913-916` 非 `:912`）。
>
> **实施以 [plan](../../.claude/plans/wondrous-percolating-aurora.md) 为准**（每条都读过实码）。

### 6.0 设计原则

> **执行层是真正的安全边界，HTTP 层只是给人看的错误信息。**

定时任务根本不经过 HTTP —— 只在 HTTP 层拦，等于"入口关了但夜里照样在跑"。
**两层缺一不可。**

### 6.1 第 1 层：执行层硬闸（必须）

| 位置 | 改造 |
|---|---|
| [crawl/runner.py:142](../../src/octoever/crawl/runner.py#L142) `launch_run` | 按 `trigger` 判定（见 6.2） |
| [crawl/scheduler.py](../../src/octoever/crawl/scheduler.py) `_tick` | **只把源循环包进闸门**，重试留在外面（见 6.2.1） |
| [extraction/engine.py:128](../../src/octoever/extraction/engine.py#L128) `run_task` | 加 `origin` 参数（见 6.2） |
| [extraction/scheduler.py](../../src/octoever/extraction/scheduler.py) `_tick` **与 `_catch_up`** | 两处都要早退（见 6.2.1） |
| [api/pipeline.py:272](../../src/octoever/api/pipeline.py#L272) `run_pipeline` | 直接查 `nl2sql`；🔴 抛 `HTTPException`，**两个调用方各要补一条 `except`**（见 6.2.2） |

> ⚠️ **`run_pipeline` 不是 nl2sql 的唯一执行路径**：`/execute`、`/execute-curated` **绕开它**
> （它只被 `/query`(:1110) 与 `/query/stream`(:1173) 调用）⇒ 那两个端点**只有 HTTP 403 一道**，
> 没有执行层闸门。D1 下够用；一旦将来给某类 nl2sql 端点开白名单，它们会立刻变成无执行层保护的口子。
> **这是已知缺口，照实记录，别当成全覆盖。**

### 6.2 🔴 闸门必须按「调用来源」判定（D2 的落地）

**爬虫**——来源是封闭集合，直接判：

```python
# crawl/runner.py launch_run 开头
if trigger != "schedule_retry" and not get_features(tenant_id).get("crawl", True):
    raise RuntimeError("模块未开通")     # ← 必须复用 RuntimeError，见 6.2.1
```

**智能提取**——**不能只在 `run_task` 头上加判断**，因为：
- `resume_task`（[:345](../../src/octoever/extraction/engine.py#L345)）**有一条分支调 `run_task`** ⇒ 会被误拦，与 D2 矛盾
- `retry_failed`（[:377](../../src/octoever/extraction/engine.py#L377)）**不走 `run_task`** ⇒ 本就无需处理

> 🔴 **勘误（2026-09-22）**：初版规格写的 `origin in ("resume", "retry")` **自相矛盾** ——
> 既然 `retry_failed` 不走 `run_task`，`"retry"` 就**永远没人传**（死值）；
> 而**真正会卡死的来源漏掉了**：`"dequeue"`。
>
> 排队容量满时任务落成 **pending 行**（[engine.py:198-205](../../src/octoever/extraction/engine.py#L198-L205)
> → `sched.enqueue`），靠 [schedule/engine.py:271](../../src/octoever/schedule/engine.py#L271)
> 的 `asyncio.create_task(self._executor(item.task_id))` 重新拉起。**该任务在入队那刻就已进入系统。**
> 漏了 `"dequeue"` ⇒ **关闭前已排队的任务永远卡在 pending**，正面违反不变式。
>
> 另：初版说 `resume_task`「内部调 `run_task`」也不准 —— `_RUNNING_TASKS` 里还留着 ctrl 的那条分支
> （[:352-355](../../src/octoever/extraction/engine.py#L352-L355)）**根本不经过 `run_task`**，天然绕过闸门
> （与 D2 同向，是对的）；只有"重启恢复/后台丢任务"那条（[:359](../../src/octoever/extraction/engine.py#L359)）才调。
>
> 还有：`run_task` 实际有 **8 个调用点**，不是初版说的"手动+定时+补齐"三个。

**正确规格**：

```python
# extraction/engine.py 模块级
_GATE_EXEMPT_ORIGINS = frozenset({"resume", "dequeue", "retry"})  # retry 保留仅为将来新调用方

async def run_task(self, task_id, on_event=None, *, origin: str = "manual") -> None:
    if origin not in _GATE_EXEMPT_ORIGINS and not get_features(self._tenant_id).get("extraction", True):
        logger.info("[提取] 租户未开通智能提取，拒绝启动: task=%s origin=%s", task_id[:12], origin)
        return          # 返回而非抛：调用方全是 create_task，抛 = 未处理的任务异常
```

**默认值取 `"manual"`（最严）⇒ 8 个调用点只有 4 处要改**：

| 调用点 | 改成 | 理由 |
|---|---|---|
| [engine.py:359](../../src/octoever/extraction/engine.py#L359) `resume_task` | `origin="resume"` | 恢复，D2 |
| [engine.py:197](../../src/octoever/extraction/engine.py#L197) `sched.set_executor` | `origin="dequeue"` | 出队，D2 |
| [tenant.py:47](../../src/octoever/tenant.py#L47) `sched_engine.set_executor` | `origin="dequeue"` | 出队，D2 |
| [api/_shared.py:61](../../src/octoever/api/_shared.py#L61) SSE 打开 pending/paused | `origin="resume"` | 拉起已有行 |
| `routes_extraction_task.py:125,127` / `routes_chains.py:259` / `scheduler.py:114,209` | **不动** | 默认即拦（新工作） |

### 6.2.1 🔴 闸门必须抛 `RuntimeError`，**不要新造异常类型**

已核实的既有约定（[crawl/scheduler.py:127-135](../../src/octoever/crawl/scheduler.py#L127-L135)）：
`launch_run` 用 **`RuntimeError`** 表示"被拦截"（配额、单飞锁），调用方分别处理：

| 调用方 | `RuntimeError` 的待遇 | 副作用 |
|---|---|---|
| 调度器 [:133](../../src/octoever/crawl/scheduler.py#L133) | `due_skipped += 1` + `logger.warning`（"被拦截"） | ✅ **不建失败 run、不发告警** |
| 手动路由 [:913-916](../../src/octoever/crawl/routes.py#L913-L916) | → HTTP **409** | ✅ 语义正确的拒绝 |
| 调度器 [:136](../../src/octoever/crawl/scheduler.py#L136) | `except Exception` → **`logger.error`** | ❌ 错误级日志噪音 |
| 🔴 调度器 [:202-205](../../src/octoever/crawl/scheduler.py#L202-L205) | `reschedule_retry(+5min)` | ⚠️ **不是安全网，是隐形死循环** |

> 🔴 **第四处最值得注意**（初版漏了）：`_retry_due_runs` 内的 `except RuntimeError` 会**重新排期 5 分钟后重试**。
> 所以 `schedule_retry` 万一哪天被误拦（比如 trigger 条件写反），
> **不会静默丢弃，而是每 5 分钟无限重排** —— 不报错、不告警、行永远在。
> **建议在 `launch_run` 的 trigger 判断旁写一条注释点明这层耦合。**
>
> 行号勘误：初版引的 `:130` 实为 `:133`（`:130` 是 `await launch_run` 那行）、
> `:912` 实为 `:913-916`（`:909-912` 是 `QuotaExceeded` → **429**，不是 409）。

⇒ **若自造一个 `ModuleDisabled`，会掉进最后一行**：每分钟每个采集源刷一条 ERROR，
却不产生失败 run、不发告警——日志里看着像故障，实际是正常行为，**运维会被误导**。

**同时**：不要在关闭时逐源 raise，应在调度器里**租户级跳过**。

> 🔴🔴 **勘误（2026-09-22，本节初版会直接写出 bug）**：初版写的是「`_tick` **开头** `return`」。
> 但 `_tick` 的实际结构是 `清理 → 源循环 → _retry_due_runs(:138) → metrics(:139)`，
> **`_retry_due_runs` 在源循环之后** ⇒ 开头 return 会让 `:138` **永不执行** ⇒
> **杀掉禁用租户的全部到期重试**，正面违反 D2，且 §13 验收项「关掉 crawl 后已排队的 retry 仍然执行」
> 当场变红。
>
> **正确形态：只把源循环包进闸门，重试留在闸门外。**

```python
# crawl/scheduler.py _tick
due_skipped = 0
if get_features(self._tenant_id).get("crawl", True):
    ...站点 health 映射（原 :101-109 原样缩进进来）...
    for source in get_crawl_source_store().list(self._tenant_id):   # 原 :110-137 原样缩进
        ...
await self._retry_due_runs(minute_key)      # 原 :138 ← 必须在 if 之外，始终执行
metrics.set_queue_depth(self._tenant_id, due_skipped)   # 禁用租户恒 0，不污染容量告警
```

这样一举两得：① 不逐源 raise（`due_skipped` 不随源数累加）② `set_queue_depth` 报 0
（**一个已关闭的租户在监控上不会看起来像在积压**，不污染容量告警口径）—— 而重试照跑。

> **`launch_run` 里的判断仍然保留**，作为手动路径与未来新调用方的兜底。
> 两处都要有：调度器跳过是"省事 + 不污染监控"，`launch_run` 是"安全边界"。

**🔴 提取侧还有一处初版漏掉的**：[extraction/scheduler.py:113-114](../../src/octoever/extraction/scheduler.py#L113-L114)
的 `_catch_up` 是**先 `create_task` 建行、再 `run_task`** ⇒ 只在 `run_task` 拦的话，
禁用租户**每次应用重启都会新增一条永远 pending 的「补齐」行**（每个定时任务一条），无人回收。
**所以 `_catch_up` 与 `_tick` 两处都要早退。**

⚠️ **`_tick` 的早退位置放在 `_maybe_cleanup` 之后**（TTL 清理 + 日闸）：清理是卫生工作，
不是"新进入系统的工作"，停掉它会让禁用租户的数据无限增长，与不变式同向。

### 6.2.2 🔴 nl2sql 侧：`run_pipeline` 抛异常**拿不到 403**（初版完全没说）

两个调用方都是**裸 `except Exception`**：

| 调用方 | 行为 | 后果 |
|---|---|---|
| [routes_query.py:1116](../../src/octoever/api/routes_query.py#L1116) `POST /query` | `logger.exception` → 重抛 `HTTPException(500)` | `HTTPException` 正是 `Exception` 子类 ⇒ **403 被吞成 500** |
| [routes_query.py:1196](../../src/octoever/api/routes_query.py#L1196) `POST /query/stream` | 往队列塞泛化 `error` 事件 | StreamingResponse 响应头**已发出**，状态码根本改不了 |

⇒ **`run_pipeline` 里用 `HTTPException(403)`，两个调用方各补一条**，否则执行层闸门永远只表现为
500／泛化错误：

```python
# pipeline.py 顶部加 from fastapi import HTTPException；函数体第一行
if not get_features(tenant_id).get("nl2sql", True):
    raise HTTPException(status_code=403, detail="模块未开通：数据问答")
```

```python
# routes_query.py:1116 之前
except HTTPException:
    raise
# routes_query.py:1196 之前（SSE 后台协程）
except HTTPException as e:
    await queue.put({'stage': 'error', 'error': e.detail, 'code': 'module_disabled'})
```

> 用 `HTTPException` 而非自造异常类型，正是为了让两个调用方**各加一行就能原样透出**。

### 6.3 ✅ 必须有的测试

> **断言"模块关闭时，重试/恢复路径仍然能跑通"。**

这是三条决策里**唯一一条"放行"规则**，最容易在后续重构中被误删。
**这条测试写不出来，就说明规格没落对。**

### 6.4 第 2 层：HTTP 403

🔴 **不要用中间件按路径字符串匹配**——三个理由：

1. 数据问答**没有统一前缀**，字符串匹配天然漏网
2. `/api/v1/admin/datasources`（平台数据源）与 `/api/v1/crawl/data-sources`（爬虫站点台账）是
   **两套完全不同的东西**，前缀匹配容易误伤
3. 中间件在路由解析**之前**跑，会让"不存在的路径"也返回 403 而不是 404，排查困难

🔴 **也不要在 `routes_query.py` 上挂整片 router 依赖**——会连带 `/health` 一起拦，**把容器打成 unhealthy**（§3.4）。

**推荐做法：显式声明模块端点归属表，逐端点挂。** 放在 `cost/store.py` 的 `RECORD_TYPES` 旁边：

```python
# cost/store.py，紧邻 RECORD_TYPES
MODULE_ROUTES: dict[str, tuple[str, ...]] = {
    "crawl":      ("/api/v1/crawl/",),
    # 🔴 勘误：整片前缀挂闸会把 D2 的续跑入口一起 403 —— 见下方说明
    "extraction": ("/api/v1/extraction/",),
    # 数据问答无前缀，必须显式枚举；/system 与 /health **不属于任何模块**，永不加闸
    "nl2sql": (
        "/api/v1/query", "/api/v1/query/stream", "/api/v1/execute", "/api/v1/execute-curated",
        "/api/v1/export", "/api/v1/format-sql", "/api/v1/polish-text",
        "/api/v1/generate-report", "/api/v1/analyze",
        "/api/v1/schema", "/api/v1/schema/index", "/api/v1/schema/profile", "/api/v1/schema/preview/",
    ),
}
```

### 6.4.1 🔴 匹配必须是「精确 or 段边界」，**不许裸 `startswith`**

**已实测的撞车**（2026-09-22）：

| 路径 | 所属 | 文件 |
|---|---|---|
| `/api/v1/export` | **数据问答** | [routes_query.py:1240](../../src/octoever/api/routes_query.py#L1240) |
| `/api/v1/export-report` | **平台**（报告导出） | [routes_crud_insight.py:112](../../src/octoever/api/routes_crud_insight.py#L112) |

⇒ 裸 `path.startswith("/api/v1/export")` 会**把平台的 `/export-report` 一起拦掉**。
配合 D1（全拦）就是：关掉数据问答 ⇒ **一个平台功能静默失效**，且没有任何测试会红。

> ⚠️ 这正是 §6.4 开头警告中间件的那个失败模式。**同一个坑不会因为换了个地方就不存在**——
> 一旦匹配逻辑是"按字符串前缀"，它就有这个毛病，无论写在中间件里还是写在依赖里。

```python
def matches_module(path: str, prefixes: tuple[str, ...]) -> bool:
    """精确匹配，或**段边界**匹配（前缀必须以 / 收尾）。
    /api/v1/export        → 命中 "/api/v1/export"      ✓
    /api/v1/export-report → 不命中（下一段是 "-report" 不是 "/"）✓
    """
    for p in prefixes:
        if path == p or path.startswith(p if p.endswith("/") else p + "/"):
            return True
    return False
```

### 6.4.2 配套的覆盖测试（**本方案真正的交付物**）

枚举 `app.routes`，逐条断言：

1. 每个 `/api/v1/*` 路径**要么**明确归到某个模块、**要么**明确标为平台层，**不允许"未知归属"**
2. **任意两个模块的路径集合无交集**（上面那类撞车当场红）
3. 平台层显式包含 `/api/v1/health`、`/api/v1/system`、`/api/v1/admin/`（断言它们**永不**被任何模块命中）

> 没有它，半年后有人加了新端点没人归类，就是一道静默的漏门；有了它，漏门当场红。
> **第 2 条尤其重要**——它是唯一能自动发现"新增端点与既有模块前缀撞车"的机制。

这正面回答了一个常见疑问——"删掉前端 dist，后端路由不是还在吗？"：
`_PAGES` 里的页面是**无条件**注册的（[main.py:356-381](../../src/octoever/main.py#L356-L381)），
`read_text()` 读不到文件会**抛服务端错误**，不是 404。

> 🔴 **勘误（2026-09-22）**：上面这张表把 `extraction` 写成整片前缀 `/api/v1/extraction/`，
> 但该前缀下有 **D2 的续跑入口**：
> `POST /api/v1/extraction/tasks/{id}/retry`（[:192](../../src/octoever/api/routes_extraction.py#L192)）与
> `POST /api/v1/extraction/tasks/{id}/resume`（[:170](../../src/octoever/api/routes_extraction.py#L170)）。
> **整片挂闸会把它们一起 403 ⇒ 正面违反 D2。**
>
> **正确做法：提取侧必须逐端点挂，并显式排除这两个**（爬虫侧无 HTTP 续跑端点，故无此问题）。
> 这与下方 §6.5「整片前缀一刀切」**不冲突** —— §6.5 简化的是"不区分读写谓词"，
> 而不是"可以无视续跑端点"。

> 🔴 **勘误①-补（2026-09-22，实现期实测）**：上面这条勘误自己**还漏了第三条** ——
> `GET /api/v1/extraction/tasks/{task_id}/progress`（SSE）。
> 它不是普通的进度查询：该端点的实现是
> `build_sse_event_stream(...)` → `engine.run_task(task_id, origin="resume")`
> ——**打开进度流会真的把任务拉起来跑**。所以它同样属于 D2 的续跑入口，必须一并放行，
> 否则「关掉提取后，一个正在跑的任务连进度都看不到，且再也推不动」。
>
> **D2 的 HTTP 例外共三条，缺一不可**（实现见 [cost/store.py](../../src/octoever/cost/store.py) 的 `GATE_EXEMPT_PATHS`）：
>
> | 例外端点 | 为什么 |
> |---|---|
> | `POST /api/v1/extraction/tasks/{id}/retry` | 失败重试 = 既有工作的延续 |
> | `POST /api/v1/extraction/tasks/{id}/resume` | 恢复暂停 = 既有工作的延续 |
> | `GET  /api/v1/extraction/tasks/{id}/progress` | 🔴 **SSE 会触发 `run_task(origin="resume")`**，不是只读查询 |
>
> `tests/test_module_routes_coverage.py::test_exempt_paths_all_exist` 会断言这三条路径真实存在
> ——写错一个字就等于"以为放行了，其实没这条"。

### 6.5 D1（读全拦）的实现简化

既然读也拦，闸门**不需要区分读写谓词**，省掉一个最容易出错的分类维度
（"这个 GET 算读还是算执行"）。

> 🔴 **但"一刀切"仅限于此，不等于"整片前缀无脑挂"**：D2 的续跑端点（提取的 `retry`/`resume`）
> 读侧写侧都要放行，它们是**唯一必须逐个排除的例外**。见上方 §6.4 的勘误。

### 6.6 D3 的代价要写进运维手册

超管不豁免 ⇒ 平台方也进不去 ⇒ 排障第一步是查开关，不是怀疑数据丢失。
`GET /api/v1/admin/tenants` 是平台路径、不受模块闸门影响，始终可查（§2.2）。

---

## 7. 前端

### 7.1 门户入口（2 行）

[app.js:159-160](../../src/octoever/static/js/app.js#L159-L160) 照抄 161-162 的写法加 `v-if`。

🔴 **门户的 `can()` 不能复用**：[stores/app-store.js:107](../../src/octoever/static/js/stores/app-store.js#L107)
的注释已明确警告——**未知键默认 100 ⇒ 静默收窄到 admin**。
能力判断必须走独立的 `App.features`，**绝不能塞进 `can()`**。

### 7.2 两个 SPA

两个壳都**不调 `/auth/me`、都没有租户概念**（crawl 从 localStorage 读全局 role；extraction 壳里根本不读 role）。
壳又是**匿名可访问**的 ⇒ **不可能在壳里注入按租户的信息**。

⇒ 每个 SPA 需要自己加一次 `/auth/me` 拉取 + 未开通时的空态页。

**现成可抄的范式**（全仓唯一先例，两边各一份，是复制粘贴不是组件）：

- [frontend-crawl/src/views/AlertsView.vue:23-28](../../frontend-crawl/src/views/AlertsView.vue#L23-L28)
- [frontend-extraction/src/views/AlertsView.vue:35-39](../../frontend-extraction/src/views/AlertsView.vue#L35-L39)
- 共用样式 `.empty-fill` 在 [extraction.css:192](../../src/octoever/static/css/extraction.css#L192)

**没有现成的"模块未开通"组件**，两处 `AlertsView` 的写法可直接挪用（文案换成"该模块未开通，请联系平台管理员"）。

> ⚠️ **空态页是必须项，不是锦上添花**：D3 之后**连超管都会看到全 403**，
> 没有空态页就是"每个面板都报错"，看起来像系统坏了。

**每个 SPA 的接线规格**（两处对称，可复制）：

```js
// App.vue 或 main.js 里挂一次
const r = await fetch('/api/v1/auth/me', { credentials: 'include' })
const feats = r.ok ? ((await r.json()).features || {}) : {}
const disabled = feats[mod] === false      // ← 只在「显式 false」时才算关
```

🔴 **判断写成 `=== false` 而不是 `!feats[mod]`**：拿不到 / 请求失败 ⇒ 落到空对象 ⇒
两个写法都判成"未开通"，把 **fail-open**（§5.2）变成了 fail-closed。
必须只有服务端**明确说了 `false`** 才隐藏。

**默认值不要在两个 SPA 里各抄一份**——`features` 由 `/auth/me` 全量下发（§5.2），
前端只读不推断。

### 7.3 🔴 数据问答没有入口可隐藏

前面所有讨论默认"三个模块各有一个入口可隐藏"。**数据问答不是。**

- 它**就是门户主壳 `/` 本身**（已核实：无卡片、无图标、无菜单项，整个页面就是它）
- [login.html:103](../../src/octoever/static/login.html#L103)：
  `window.location.href = (data.role === 'viewer') ? '/board' : '/'`

⇒ 关闭数据问答的后果**按角色分两种**（比"所有人满屏 403"要窄）：

| 角色 | 登录后落到 | 影响 |
|---|---|---|
| `viewer` | `/board`（**平台页**，非模块页） | ✅ **不受影响**，看板照常用 |
| `editor` / `analyst` / `admin` / `super_admin` | `/`（就是被关掉的模块本身） | ❌ 满屏 403 |

> 这条是**收窄**上一版的说法。以 `viewer` 为主的客户（只读用户居多）受冲击比想象小，
> 但**恰恰是重度用户（editor+）受影响**——而他们是客户那边说话最响的人。
> 这个分布对"要不要为此补一页空态"的决策是有利的：影响面小、但影响的人地位高 ⇒ 该补。

| 方案 | 说明 |
|---|---|
| **(A) 整页空态** ✅ | 门户加载时若 `/auth/me` 显示 nl2sql 关闭，直接渲染"该模块未开通"，不渲染工作台 |
| (B) 服务端跳转 | ❌ **做不到**：`/` 在 `_PUBLIC_EXACT` 里，**匿名可访问**，服务端此刻不知道你是谁 |

**只能走 (A)**，且这是本方案新增的一块工作量（门户是手写无构建页，`app.js` 根组件加一个前置分支 + 一页空态）。

### 7.4 生效模型：必须写在开关旁边

前端读的是 **localStorage 里的 `/auth/me` 快照**：

```
nl2sql_role / nl2sql_level / nl2sql_perms / nl2sql_tenant / nl2sql_tenant_ids / nl2sql_tenant_info
nl2sql_features   ← 本轮新增，与上面同一份快照
```

只在根挂载时 [app.js:86](../../src/octoever/static/js/app.js#L86) `App.loadRole()` 刷一次。
**改完，客户不刷新/不重登录就不会变。**

新键要跟着既有的三个位置一起改，**漏一处就是"有时生效有时不生效"**：

| 位置 | 改什么 |
|---|---|
| [app-store.js:20-27](../../src/octoever/static/js/stores/app-store.js#L20-L27) | data 冷启动读（照 `nl2sql_perms` 的 IIFE 写法） |
| [app-store.js:108](../../src/octoever/static/js/stores/app-store.js#L108) `loadRole()` | 写入 `localStorage.setItem('nl2sql_features', ...)` |
| [app-store.js:11-18](../../src/octoever/static/js/stores/app-store.js#L11-L18) 的 401 处理 | 已有的 `localStorage.clear()` 会连带清掉，**无需单独改**——但要确认它确实是 `clear()` 而非逐键删 |

> ⚠️ 顺带说明：**`App.features` 与 `App.can()` 是两个正交维度，不要互相调用**。
> `can()` 答的是"**这个人**够不够级别"，`features` 答的是"**这个租户**买没买"。
> 合成一个函数就再也说不清"游客没权限"和"客户没购买"的区别，而这两种情况
> **对用户的提示文案、对平台的排障路径完全不同**。

这本身可接受（不值得为它做长轮询），但**必须写在开关旁边**，否则第一次用就会以为没生效。
建议文案：「更改在对方下次刷新页面后生效」。

另：`user.html` **从不调 `/auth/me`**（[user.html:1969](../../src/octoever/static/user.html#L1969)
直接读 `window.AppStore?.role`）⇒ 这一页的角色是**存量快照**。对"只有超管能进"这个用途足够。

---

## 8. 写入面

### 8.1 落在 `/user?tab=spaces`，不新建页面、不开新端口

已核实的三条事实：

- 后端 `PUT /api/v1/admin/tenants/{id}`（[tenant_routes.py:70-90](../../src/octoever/admin/tenant_routes.py#L70-L90)）**已经存在**，只需给 `TenantUpdateRequest` 加字段
- 前端 `loadSpaces()` / `doUpdateSpace()`（[user.html:2925-2986](../../src/octoever/static/user.html#L2925-L2986)）**已经存在**，只需加一列开关
- `_require_super_admin`（[tenant_routes.py:21-30](../../src/octoever/admin/tenant_routes.py#L21-L30)）**已经在了**，天然就是"仅平台 SuperAdmin"

**为什么不开新端口**：① 多一个入口壳 = 多一份 `_PUBLIC_EXACT` 白名单风险（v0.90 因此白屏过）
② 多一套鉴权/部署/日志/备份 ③ 政企环境多端口要过防火墙审批。
真正的"时开时关"是**权限拦截**，不是端口开关——关掉时不该有一个常驻监听端口在那。

### 8.2 改动点（`TenantOut` 有 3 处手写构造）

🔴 `TenantOut` **不是 `from_orm`**，是在 [tenant_routes.py](../../src/octoever/admin/tenant_routes.py)
的 `list` / `create` / `update` **三处逐字段手写**。加 `features` 字段 = **三处都要改**，
漏一处就是"列表里有、创建后没有"这种最难查的不一致。

同时 [tenant_store.py](../../src/octoever/utils/tenant_store.py) 的 store 层 dataclass `Tenant`（`:19-35`）
**没有 `config`/`features` 字段**，`_row_to_tenant`（`:41`）也不读 ⇒ 读取链路要补。

### 8.2.1 🔴 PUT 的语义必须写死：**按键合并，不是整体替换**

这是本仓的**已知地雷**——告警渠道那轮踩过同一个坑
（`config` 整体替换、前端不传完整就静默丢字段）。这次必须在接口契约里写死：

```jsonc
// PUT /api/v1/admin/tenants/{id}
{ "name": "客户A", "features": { "crawl": false } }
```

**规格**：

| 行为 | 规定 |
|---|---|
| `features` 键**省略**（不传） | 三项能力**全部不变**（与 `name`/`description` 的"不传即不改"一致） |
| `features` 传了、只含部分键 | **按键合并**：只改传入的键，未传的键**保持不变** |
| `features` 传 `{}` 或不传 | 绝不解释成"全部关闭"。**"全部关闭"必须显式写 `{"crawl":false,"extraction":false,"nl2sql":false}`** |
| 想恢复默认（全开） | 显式传三项 `true`。**不提供"传 null 即重置"** —— 那是第三种语义，只会增加误用面 |

**为什么"不传 ≠ 全关"必须写死**：`features` 是**部分更新**的字段，而人的直觉容易把它当成整体替换。
一旦实现成整体替换，**孤儿页 `spaces.html`（§3.6）就成了静默的数据破坏者**——
它只传 `name`/`description`，不传 `features`，于是每次在那边改个空间名就会把能力开关清空。
配合"缺键=开"（§4.3），后果是**客服在孤儿页改了个名字，客户的爬虫就自己开通了**——静默、无日志、极难排查。

> ⇒ **这也是 §8.4 建议顺手摘掉孤儿页的现实理由**：即使接口语义写对了，
> 留着一个不感知新字段的写入口，就是在给未来的自己埋雷。

**并发**：两个超管同时改同一租户 —— 存储层应比照
[tenant_config_store.py](../../src/octoever/utils/tenant_config_store.py) 的 `_get_config`
用 `with_for_update()` 行锁，或至少保证读-改-写在一个事务里。
（已有同类测试先例：[tests/test_tenant_config_concurrency.py](../../tests/test_tenant_config_concurrency.py)）

### 8.3 审计（必须，见 §3.7）

在 [tenant_routes.py](../../src/octoever/admin/tenant_routes.py) 的 `update_tenant` 里加：

```python
audit(username, "修改租户能力", f"{tenant_id}: crawl={...} extraction={...} nl2sql={...}", ip)
```

并把 `"修改租户能力"` **登记进** [audit_log.py:60-87](../../src/octoever/utils/audit_log.py#L60-L87) 的 `CATEGORY_MAP`
（建议归 `"系统配置"`），否则它会落进「其他」、在审计页不可筛。

`_require_super_admin` 已经返回 `username`，`request.client.host` 可取 IP。

### 8.4 建议顺手收敛孤儿页

`/spaces`（[static/spaces.html](../../src/octoever/static/spaces.html)）是第二个完整实现且无人链接。
与 v0.100 处理 `/cost` `/alerts` 同一手法：`_PAGES` 摘掉 + `_PUBLIC_EXACT` 摘掉 + 加一条 307 跳转
到 `/user?tab=spaces`。

> 🔴 **两个白名单必须同时摘。**
> 只从 `_PUBLIC_EXACT` 摘掉 ⇒ **401 白屏**（v0.90 踩过）；
> 只从 `_PAGES` 摘掉是安全的（白名单多个不存在的路径而已）。**顺序别搞反。**

---

## 9. 数据保留（D 的正确实现）

「不杀在跑任务、保留全部历史」**几乎不需要写代码**——那就是当前默认行为。

要写的只有一件事：**确保不引入任何删除/清理逻辑**。

具体来说，闸门必须**只拦"启动"，绝不触碰已存在的行**：

- ❌ 不要在关闭时停掉 `CrawlScheduler`（那会顺带影响该进程里其它租户的调度）
- ❌ 不要在关闭时 `mark_stale_runs` / 清理快照 / 删交付产物
- ✅ 只在 `launch_run` / `run_task` 入口拒绝**新**启动

已核实：爬虫的删除是**显式用户动作**（`DELETE` 端点，且删任务会**级联删**对应的快照与导出产物），
没有"超时自动清理"这类后台任务会误伤。

**定时任务本身不动**：关闭期间，采集源上的 `enabled=true` 与 cron 表达式**原样保留**，
只是不再被触发。重新开通后**自动恢复**，不需要客户重配。

> 这一点要写进给客户/售前的说明里——「关掉」不丢配置、不丢排期，
> 否则客户会以为重新开通后要一切重来。

---

## 10. 跨模块联动（R10）

> ⚠️ **本节在 2026-09-22 被实测推翻重写过一次。**
> 初稿断言"联动会被闸门拦掉、客户两边看不见"，**是错的**——见 §10.1 的真实机制。
> 结论方向相反：**闸门拦不住它**。

### 10.1 真实机制：这条接线服务的是**数据问答**，不是智能提取

`crawl_extraction_link`（[crawl/settings.py:13](../../src/octoever/crawl/settings.py#L13)，
**全局** `PlatformSetting`、无租户维度、**env 默认 False**）在
[crawl/persist.py:557](../../src/octoever/crawl/persist.py#L557) 唯一的消费点是：

```text
爬虫落库成功
  → _ensure_crawl_landing_queryable(tenant_id, datasource_id, target_table)
      ① 空间默认库未注册 → 自动注册为数据源
      ② ensure_schema_indexed(tenant_id, datasource_id)   ← 新表写进 schema 索引
```

**它服务的是数据问答。** 该处的注释原文就是「NL2SQL 可查性接线」。
函数住在 [extraction/engine_persist.py:290](../../src/octoever/extraction/engine_persist.py#L290)
里是**文件组织**，不是语义。

> 🔴 **因此这个开关的名字是误导性的。** 任何按名字去判 `extraction` 能力的实现都是错的
> （见 §10.3）。

### 10.2 风险的真实形状：**拦不住，不是被拦掉**

它是**内部函数调用** ⇒ 不走 HTTP（HTTP 403 闸门无效）⇒ 也不走 `run_pipeline`（执行层闸门无效）。

| | |
|---|---|
| 初稿的说法 | 联动被闸门拦掉，客户两边都看不见 |
| **实际** | 租户关掉了数据问答，爬虫落库时**仍在替它注册数据源、建 schema 索引**——后台为一个已关闭的模块继续干活 |

**初稿给的第 (c) 选项「写入面禁止这种组合」不成立**：这是「全局开关 × 租户能力」的交叉，
联动开关在平台配置页、能力开关在租户管理页，**任何单一写入点都校验不了**。已删除该选项。

### 10.3 ✅ 已拍板（2026-09-22）：在接线处判能力

```python
# extraction/engine_persist.py  _ensure_crawl_landing_queryable 开头
if not get_features(tenant_id).get("nl2sql", True):
    emit_log("INFO", f"[crawl] 租户未开通数据问答，跳过可查性接线: table={target_table}")
    return
```

🔴 **判 `nl2sql`，不是判 `extraction`。** 按名字判 `extraction` 是**最自然的误写**，
且错了以后**大多数场景看起来是对的**（很多客户两个模块一起开），
只在「爬虫开、提取关、问数开」这种组合下才暴露。

**为什么建议做（五条，第 ② 条是决定性的）：**

| # | 理由 |
|---|---|
| ① | **成本几乎为零**：几行 + 一条 `emit_log`，落在 P0-2 内，不需单独排期 |
| ② | 🔴 **不留洞——这条决定了它能做**。`ensure_schema_indexed` 是**自愈**的：比对「已索引表名集合」与「当前库表名集合」，**不一致即清空重建**（[api/deps.py:428-430](../../src/octoever/api/deps.py#L428-L430)，2026-09-22 实码复核更正），且它就在**正常查询路径**上（[api/pipeline.py:412](../../src/octoever/api/pipeline.py#L412)）⇒ 关闭期间落库的表**在重新开通后的下一次任意查询即自动补齐**。若它不是自愈的，本条建议不成立——那会把一个噪音问题换成一个数据问题 |
| ③ | **把行为从"偶然正确"变成"显式正确"**：现在跑不跑取决于超管有没有同时踩两个开关；加 guard 后无论怎么配都一致 |
| ④ | **顺带得到排查线索**：那条 `emit_log` 就是"爬虫数据为什么在问数里查不到"的直接答案——**现在这个问题没有任何日志能回答** |
| ⑤ | **与 D1 的精神一致**：既然选了"读全拦"，就该"关了是真关"，后台不该偷偷为一个关掉的模块干活 |

**反对意见（(a) 不处理）也成立，但代价明显更大**：
联动默认关、且只能由超管开启 ⇒ 这是平台方自己的配置矛盾，不是客户能触发的。
但代价是**没有任何机制会提醒他踩了这个组合**，后果是沉默地干多余的活 + 一个没人能解释的排查黑洞。

**✅ 状态：2026-09-22 产品侧确认，采纳 (b)。** 实现时注意两处细节：

- 判据是 **`nl2sql`**，不是 `extraction`（`crawl_extraction_link` 这个开关名会误导人）
- guard 放在**函数开头一处**即覆盖全部 3 个调用点
  （[crawl/persist.py:565](../../src/octoever/crawl/persist.py#L565)、
  [engine_persist.py:199](../../src/octoever/extraction/engine_persist.py#L199)、
  [crawl/routes.py:1906](../../src/octoever/crawl/routes.py#L1906)），
  比逐个改调用点干净。该函数整体被 try/except 包住降级成 WARN，guard 放开头不改变任何异常语义。

---

## 11. 工时与分期

| 阶段 | 内容 | 人天 |
|---|---|---|
| **P0-1 存储与读取** | `tenants` 加 `features` 列 + 幂等补列 + alembic + 进程内缓存(TTL) + `/auth/me` 下发 | 1.0–1.5 |
| **P0-2 服务端闸门** | `MODULE_ROUTES` 归属表 + 3 个执行层咽喉闸门（含来源参数化）+ 逐端点 HTTP 403 + **覆盖测试 + 重试放行测试** | 1.75–2.25 |
| **P0-3 写侧 API** | `TenantUpdateRequest`/`TenantOut` 加字段（3 处）+ PUT 写入 + 审计登记 | 0.25–0.5 |
| **P1-0 门户整页空态** | 数据问答无入口的补救（§7.3） | 0.5–0.75 |
| **P1-1 门户入口 + 写侧 UI** | app.js 2 行 + `user.html` spaces tab 加开关列 | 1.0–1.5 |
| **P1-2 两个 SPA 空态** | 各加 `/auth/me` 门槛 + 未开通空态 | 1.0–1.5 |
| **P2 收尾** | 孤儿 `/spaces` 收敛 + 联调 + 回归 | 0.75–1.25 |
| | **合计** | **6.25–9.25** |

**最小可用版 = P0 全部（3.25–4.25 人天）**，写侧先只留 API（手工改库验证语义），跑通再上界面。

> **P0 结束就能验证真正在意的事**：① 关掉后不再有新任务 ② 接口全 403 ③ 历史数据完好 ④ 在跑的任务跑完。
> **界面只是让手不敢抖。**

估算的不确定度主要在两处：覆盖测试要跑一遍全量路由归类（可能发现归属有争议的端点）；
两个 SPA 的空态要与各自现有布局对齐。

---

## 12. 风险清单

| # | 风险 | 严重度 | 说明与对策 |
|---|---|---|---|
| **R7** | **存量租户默认值** | 🔴🔴 | **本方案唯一的致命失败模式**。升级瞬间所有租户都没有 `features` 键。**默认必须全开**。要有专门测试断言空 config 的租户三个模块都可用。见 §4.3 |
| **R1** | 热路径多一次 DB 读 | 🔴 | 必须缓存，且**必须带 TTL 兜底**。见 §5 |
| **R2** | 缓存失效在多进程下静默失效 | 🔴 | 当前单进程 OK。**扩副本前必须先改成 TTL-only 或引入失效广播**——这是新增的一条"扩副本前置条件"，要写进注释 |
| **R11** | **数据问答无入口** | 🔴 | 见 §7.3。P1-0 整页空态是必须项而非可选项 |
| **R12** | 关闭后有**重试尾巴** | 🟠 | 重试链一旦启动就跑完（默认 3 次、退避上限 1800s）⇒ **最长约 1 小时**。"关掉即刻安静"不成立，要写进文档 |
| **R3** | 端点归属漏门 | 🟠 | 数据问答无前缀 + 与平台端点混在一个 router。对策就是 §6.4 那条覆盖测试，别靠人肉检查 |
| **R4** | 孤儿 `/spaces` 页 | 🟠 | 第二个租户写入口。已核实不会擦掉能力（update 是部分更新且不碰 config），但会形成两处 UI 不同步 |
| **R5** | 前端快照导致"改了没生效" | 🟠 | 见 §7.4。纯文案问题，但会反复产生支持工单 |
| **R10** | 联动**拦不住**：问数已关，爬虫落库仍替它注册数据源 + 建索引 | 🟠 | 见 §10。✅ **2026-09-22 拍板加 guard**。🔴 判 `nl2sql` 不判 `extraction` |
| **R6** | 403 切断观测面 | ✅ 已接受 | D1 的结果。排障必须先改开关（§2.2），要写进运维手册 |
| **R8** | 超管不豁免 | ✅ 已接受 | D3 的结果。收益：所有窥探留痕 |
| **R9** | 重试算不算新任务 | ✅ 已定 | D2：不算，放行。实现见 §6.2，测试见 §6.3 |

---

## 13. 验收标准

**P0 结束（用 API/脚本验证，不含界面）：**

- [ ] 新建租户（无 `features` 字段）三个模块**全部可用**（R7）
- [ ] 关掉 `crawl` 后：`POST /crawl/sources/{id}/run` 返回 403
- [ ] 关掉 `crawl` 后：**定时器到点不再产生新 run**（观察一个调度周期）
- [ ] 关掉 `crawl` 后：**已排队的 retry 仍然执行**（D2）
- [ ] 关掉 `crawl` 后：`GET /crawl/tasks` **也**返回 403（D1）
- [ ] 关掉 `crawl` 后：超管账号访问同样 403（D3）
- [ ] 关掉 `crawl` 后：库里既有的 run / 快照 / 交付产物**一条没少**
- [ ] 🔴 关掉 `extraction` 后：`POST /tasks/{id}/retry` 仍返回 **200**（D2；最易被整片前缀闸门误伤，§6.4 勘误）
- [ ] 关掉 `crawl` 后：`POST /crawl/sources/{id}/run` 执行层给 **409**、HTTP 层给 403（两者语义不同，§6.2.1）
- [ ] 🔴 关掉 `nl2sql` 后：`POST /query` 返回 **403 而非 500**（易被 `except Exception` 吞成 500，§6.2.2）
- [ ] 关掉 `nl2sql` 后：`/api/v1/health` **仍然 200**（容器不能被判 unhealthy，§3.4）
- [ ] 关掉 `nl2sql` 后：`/api/v1/system` 仍然 200（平台端点不归任何模块）
- [ ] 覆盖测试：枚举 `app.routes`，每个 `/api/v1/*` 都有明确归属，无"未知"
- [ ] `/auth/me` 返回 `features`，且 P95 延迟无明显变化

**P1/P2 结束：**

- [ ] 门户左栏看不到被关闭模块的入口
- [ ] 手输 `/crawl` 看到"该模块未开通"空态，而不是满屏报错
- [ ] 关闭 `nl2sql` 的租户登录后看到整页空态，而不是满屏 403
- [ ] `/user?tab=spaces` 能改能力，且**审计页能按分类筛到**「修改租户能力」
- [ ] 改完刷新页面即生效；开关旁有生效时机说明

---

## 14. 改动文件清单

> 上一版文档只有散落的行号引用，没有汇总。**开工前先照这张表把任务拆出来。**

### 14.1 后端 — 存储与读取

| 文件 | 动作 |
|---|---|
| [models/core.py](../../src/octoever/models/core.py) | `Tenant` 加 `features: Mapped[dict] = mapped_column(JSON, default=dict)` |
| [models/utilities.py](../../src/octoever/models/utilities.py) | **新增** `ensure_tenant_feature_columns(engine)`（照 `ensure_board_columns` 写） |
| `alembic/versions/<new>_add_tenant_features.py` | **新增**迁移。⚠️ `down_revision` **跑 `alembic heads` 现查**（§3.8） |
| `utils/tenant_features.py` | **新增**：`DEFAULT_FEATURES` / `features_of()` / `get_features()` / `invalidate_features()`（§4.3、§5.1） |
| [utils/tenant_store.py](../../src/octoever/utils/tenant_store.py) | dataclass `Tenant` 加字段；`_row_to_tenant` 读；`update()` 支持按键合并 |
| [utils/permissions.py](../../src/octoever/utils/permissions.py) | `get_user_info` 响应加 `features`（§5.2） |

### 14.2 后端 — 闸门

| 文件 | 动作 |
|---|---|
| [cost/store.py](../../src/octoever/cost/store.py) | **新增** `MODULE_ROUTES` + `matches_module()`（紧邻 `RECORD_TYPES`，§6.4） |
| `utils/module_gate.py` | **新增**：FastAPI 依赖 `require_module(name)` → 未开通抛 403 |
| [crawl/routes.py](../../src/octoever/crawl/routes.py) | 挂闸（§6.4） |
| [crawl/data_source_routes.py](../../src/octoever/crawl/data_source_routes.py) | 挂闸（**独立 router，不能漏**） |
| [api/routes_extraction.py](../../src/octoever/api/routes_extraction.py) | **逐端点**挂闸，🔴 **显式排除 `/tasks/{id}/retry`、`/tasks/{id}/resume`**（§6.4 勘误） |
| [api/routes_query.py](../../src/octoever/api/routes_query.py) | **逐端点**挂闸。🔴 **`/system`、`/health` 绝不加**（§3.4） |
| [crawl/runner.py](../../src/octoever/crawl/runner.py) | `launch_run` 闸门，**抛 `RuntimeError`**（§6.2.1） |
| [crawl/scheduler.py](../../src/octoever/crawl/scheduler.py) | `_tick`：🔴 **只把源循环包进闸门**，`_retry_due_runs` 留在外面（§6.2.1 勘误） |
| [extraction/engine.py](../../src/octoever/extraction/engine.py) | `run_task` 加 `origin`；🔴 放行集合 `{resume, dequeue, retry}`，**`retry_failed` 本身不用改**（§6.2 勘误） |
| [extraction/scheduler.py](../../src/octoever/extraction/scheduler.py) | 🔴 **`_tick` 与 `_catch_up` 两处**都要早退；`_tick` 的早退放在 `_maybe_cleanup` **之后**（§6.2.1 勘误） |
| [tenant.py](../../src/octoever/tenant.py) | `set_executor` 回调传 `origin="dequeue"`（§6.2 勘误） |
| [api/_shared.py](../../src/octoever/api/_shared.py) | SSE 打开 pending/paused 任务传 `origin="resume"`（§6.2） |
| [api/pipeline.py](../../src/octoever/api/pipeline.py) | `run_pipeline` 闸门，🔴 抛 `HTTPException`（§6.2.2） |
| [api/routes_query.py](../../src/octoever/api/routes_query.py) | 🔴 **另需**在 `:1116`、`:1196` 两处补 `except HTTPException`，否则 403 被吞成 500（§6.2.2） |
| [extraction/engine_persist.py](../../src/octoever/extraction/engine_persist.py) | `_ensure_crawl_landing_queryable` 开头加 guard，**判 `nl2sql`**（§10.3；✅ **2026-09-22 已拍板**） |

### 14.3 后端 — 写侧

| 文件 | 动作 |
|---|---|
| [api/schemas.py](../../src/octoever/api/schemas.py) | `TenantUpdateRequest` / `TenantOut` 加 `features` |
| [admin/tenant_routes.py](../../src/octoever/admin/tenant_routes.py) | **3 处** `TenantOut` 构造都补字段；PUT 按键合并（§8.2.1）；调 `invalidate_features`；加 `audit()`；校验未知键 |
| [utils/audit_log.py](../../src/octoever/utils/audit_log.py) | `CATEGORY_MAP` 登记 `"修改租户能力"`（§8.3） |

### 14.4 前端 — 门户

| 文件 | 动作 |
|---|---|
| [js/stores/app-store.js](../../src/octoever/static/js/stores/app-store.js) | `nl2sql_features` 冷启动 + `loadRole()` 写入（§7.4） |
| [js/app.js](../../src/octoever/static/js/app.js) | :159-160 两个入口加 `v-if`；**根组件加 nl2sql 关闭的整页空态**（§7.3） |
| [static/user.html](../../src/octoever/static/user.html) | spaces tab 加开关列 + `spEditForm`/PUT body 带 `features` |
| [static/css/app.css](../../src/octoever/static/css/app.css) | 整页空态样式（若现有 `.empty-state` 不够用） |

### 14.5 前端 — 两个 SPA

| 文件 | 动作 |
|---|---|
| `frontend-crawl/src/App.vue`（或 `main.js`） | 拉 `/auth/me`，`features.crawl === false` ⇒ 渲染空态 |
| `frontend-extraction/src/App.vue`（或 `main.js`） | 同上（`features.extraction`） |
| 两个 SPA 各加一个空态组件 | 抄 `AlertsView.vue` 的 `.empty-fill` 写法（§7.2） |

⚠️ 改完要跑各自的 vite 构建（`outDir` 到 `static/crawl-dist`、`static/extraction-dist`），产物**入库**。

### 14.6 测试（`tests/`，命名 `test_*.py`）

| 文件 | 断言什么 |
|---|---|
| `tests/test_module_routes_coverage.py` | 🔴 **最重要**：全量路由归属 + **模块间无交集** + 平台路径永不被命中（§6.4.2） |
| `tests/test_tenant_features_default_open.py` | 🔴 **R7**：空 `features` 的租户三个模块**全部可用**（§4.3） |
| `tests/test_module_gate_execution.py` | 执行层闸门；**且重试/恢复路径仍能跑通**（§6.3） |
| `tests/test_tenant_features_api.py` | PUT 按键合并语义；未知键拒绝；审计落库；非超管 403（§8.2.1） |
| `tests/test_tenant_features_health.py` | 关闭 `nl2sql` 后 `/api/v1/health` 仍 200（§3.4 那个陷阱） |

### 14.7 文档

| 文件 | 动作 |
|---|---|
| 本文 | 实现后回填"已完成/偏离" |
| [deploy-troubleshoot.md](../legacy-notes.md) | 加一节：**排障第一步先查模块开关**（§2.2） |
| [module-assessment.md](module-assessment.md) | 若该文档描述模块边界，需同步 |

---

## 14.8 ✅ 回填（2026-09-23）：④ 智能调度**复用本表，一处未改**

第 4 个模块（智能调度 / `agent`）是**本套能力闸门第一次被复用**。照 §14 那张表走一遍的实测结论：

| 14.x | ④ 的实际动作 |
|---|---|
| 14.1 存储与读取 | 🟢 **零改动** —— `DEFAULT_FEATURES` 由 `MODULE_TYPES` 派生，登记 `agent` 即可（§4.3 那条不变式的红利） |
| 14.2 闸门 | 只加自己的 `MODULE_ROUTES["agent"] = ("/api/v1/agent",)` + 新端点上逐端点挂 `require_module("agent")`。**没有一行改到前三个模块** |
| 14.3 写侧 | 🟢 **零改动** —— 写侧本来就在模块键上校验、按 key 合并 |

> 🔴 **2026-10-06 补记：第 5 个"模块"办不到了 —— 而这是对的。**
> 长期记忆（`agent_memory`）进的是**计费口径**（`RECORD_TYPES`），不是能力口径。
> 它**不是**一次"照 §14 表格走一遍"的复用，因为 §14.1/14.3 那两格"零改动"的红利
> 恰恰是**不想要**的：它当时会顺带长出一个没有消费点的假开关（机理见 §4.4 那段引文）。
> ⇒ **登记一个模块之前先问：它有没有自己的屏与用户动作？** 没有 ⇒ 它只有 `record_type`，
> 没有能力键。这条路以后还会用到（探针、评估之类的辅助花销都会落在这一档）。
| 14.4 门户 | 两行（第四个入口 + 空态页的 otherModules） |
| 14.5 SPA | 新工程 `frontend-agent/`，空态判据照 §7.2（`=== false`，不是 `!`） |
| 14.6 测试 | 🔴 **唯一一处需要改既有测试**：`test_gate_covers_every_module_route` 的 `n >= 5` 改成按模块声明的 `MODULE_GATE_FLOOR`（新模块 P0 只有 2 个端点）。**改成表之后比原来的绝对阈值更严** —— 新模块忘声明下限会当场红 |

🔴 **两条可复用的结论**：

1. **「缺键=开」让新模块默认全开**，所以 ④ 对存量空间是**默认开通**的（用户已拍板接受）——
   **每次用这套机制上商业分层的新模块，都要在发布说明里点名这一条**，否则客户看到账单多一项会当成 bug。
2. **新模块必须有属于自己路径前缀的端点**（§6.4.2 的模块间无交集断言），否则它会变成一个
   **没有任何端点、因而关不掉的模块**。详见 [agent-design.md](agent-design.md) §2 D1。

---

## 15. 发布与回滚

### 15.1 发布顺序

**列必须先于代码生效。** 但本仓有一个现成的宽松条件：
`ensure_*` 幂等补列在**应用启动时**自动跑（§3.8），所以不必严格两步走。

推荐：

```text
① git pull                （代码 + 迁移文件一起到）
② alembic upgrade head    （显式加列，保持 alembic 版本一致）
③ restart 应用            （ensure_* 兜底；缓存开始工作）
```

**② 不能省**。只靠 `ensure_*` 也能跑起来，但 alembic 版本会落后于 schema，
下次别人跑 `alembic upgrade head` 就会撞"列已存在"（本仓在
[server-upgrade-runbook.md](../server-upgrade-runbook.md) 记录过同类事故：库是 `create_all` 建的，
`alembic upgrade head` 直接撞 `1050 Table already exists`）。

### 15.2 回滚：**不需要 down 迁移**

这是"可空列 + 缺键=开"（§4.3）带来的一个真实好处：

- 代码回滚 ⇒ 没人再读 `features` ⇒ 行为退化成"这个功能不存在"，**全模块可用**
- 新列留着不动，**不产生任何副作用**（没有 NOT NULL 约束、没有触发器）
- 已写的 `features` 值原样留着，将来重新上线**自动接上**——不会丢配置

⇒ **回滚 = 只回代码，不动数据库。** 这比"加一个不可空列 + 带默认值"的方案安全得多，
也是选择 §4.3 那套默认值语义的一个附带收益。

🔴 **前提是别在迁移里写 `nullable=False`**。写了就失去这个性质，回滚时要额外处理存量行。

### 15.3 上线前的最后一条自检

```text
□ 新建一个租户，直接调三个模块的接口 —— 全部可用？（R7）
□ 关掉 crawl，看容器健康状态 —— octoever 仍是 healthy？（§3.4 的 /health 陷阱）
□ 关掉 crawl，等一个调度周期 —— 日志里没有 ERROR 级噪音？（§6.2.1）
```

## 16. 范围外（明说，避免以后被当成漏做）

- **物理拆解**（按模块裁剪部署单元、拆进程/容器）——独立一步
- **计费 / 订单 / 自助升降级**
- **按能力差异化计费口径**（`RECORD_TYPES` 已有 `record_type` 维度，但那是统计口径，不是授权）
- **爬虫审计分类缺失的修复**（§3.7 记录的既有缺陷）
- **`/api/v1/admin/datasources` 与 `/api/v1/crawl/data-sources` 的命名混淆**（§6.4 提到的两套东西，本方案只是不误伤它）
- **`docs/*.md` 那批过期开发者文档**
