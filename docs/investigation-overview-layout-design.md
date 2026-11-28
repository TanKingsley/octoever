# 研判总览 v3：实时预警流 + 数据源接入改造 + 布局自定义

> 状态：**设计稿**（2026-11-29）。本文档只定形状与落点，**不含代码**。
> 前置：`docs/investigation-shell-design.md`（壳）、`docs/entity-graph-roadmap.md`（研判）。
> 上一稿总览 = 业务态势（趋势 / 类型构成 / 辖区 / 数据源 / 最近运行 / 4 KPI），
> 用户 2026-11-29 的新要求：
> 「中间右侧的需要先换成实时预警流、数据源接入就是目前已经接入的数据库，
> 几张表设计一下，目前过于普通简单了」。

---

## 0. 一句话结论

三件事、三种性质：

| 需求 | 性质 | 结论 |
|---|---|---|
| 中间右侧 → **实时预警流** | **要新建数据** | 预警今天**不落库**（研判结果图刻意不存）。必须新开 2 张表（`inv_alerts` / `inv_alert_hits`），在**唯一漏斗** `entity_graph/session.py::_record_run` 的 `done` 上 fail-soft 生成，页面按 30s **轮询**（⛔ 不是推送），三态如实。 |
| **数据源接入**改造 | **要新开 1 张表 + 一个惰性端点** | 现在只有「名字/类型/最近一次心跳」。加探测史（`inv_ds_probes`）⇒ 24h 可用率；表清单**按需**请求（连库慢，⛔ 开屏拉）。 |
| **布局自定义** | **纯配置 + 前端重构** | 复用 `bigscreen_layout_store` 的形状，落 `Tenant.config["investigation_overview"]`；**可配置的是「哪些块、什么顺序、窗口几天」，⛔ 不是拖拽像素**。 |

三张新表都走**三条腿**（ORM / alembic 迁移 / `ensure_*` 启动腿）。生产服务器
**靠 `ensure_*` 建表，⛔ 跑 `alembic upgrade head`**（见 §7）。

---

## 1. 今天为什么长这样（现状与约束）

### 1.1 总览现在有什么

`static/investigation-dist/packs/police/live.js::loadOverview`：

- 4 个 KPI：近 14 天警情 / 已破案 / 研判运行 / 数据源在线；
- `.ov-chart`（跨两列）：近 14 天警情趋势（窗口**锚在业务库最后一天**）；
- `.ov-side`（第 3 列第 1 行）：**警情类型构成** —— 本次要被「实时预警流」替换；
- `.ov-district` / `.ov-sources` / `.ov-runs`（第 2 行 3 格）。

CSS：`.ov-root` 定高 grid（2 行），`.ov-main` 3 列
`minmax(0,1.6fr) minmax(0,1fr) minmax(0,1fr)`；≤1180px 折回整页滚动。

> ⚠️ **与旧设计稿的一处冲突，以本文为准**：`docs/investigation-shell-design.md` §1.2
> 把 `investigation` 总览归为「平台运维 / 运营入口」，§2 的「五个槽位」也把它放在
> 运维组。那是 2026-11 早期的形态；2026-11-29 用户已把总览改成**业务态势**，
> 运维面归驾驶舱。⇒ 将来做「五槽位」时，⛔ 别按旧稿把总览搬回运维组。
> 旧文档本批不改（避免两处同时改动漂移），状态行以本文为准。

### 1.2 三条不能违反的现状

1. **研判结果图不落库**（`models/utilities.py::EntityGraphRun` 文档 + 路线图 §9.9）。
   台账只存统计摘要。⇒ 预警**必须**单独设计，⛔ 从台账里「读出来」。
2. **唯一写入漏斗是 `iter_events` 的 done**
   （`entity_graph/session.py:218 _record_run`，注释明写 ⛔ 不从 `runner._done` 写）。
   预警也只能挂在这里：HTTP 与 agent 工具两条入口都经过它。
3. **标签是单档**（`entity_graph/labels.py:134`：只有 `value >= threshold` 才记命中，
   ⛔ 不分高/中/低）⇒ **预警流里不造红黄绿三档**（见 §3.4）。

### 1.3 数据源接入「过于普通简单」的准确形状

`GET /api/v1/investigation/datasources`（`api/routes_investigation.py:100`）只回
`{id, name, db_type, health|null}` —— 心跳是 **Tenant.config 里的最新一次**，
没有历史、没有库里的表、没有再往下钻的面。用户看到的是一列「在线/离线」。

---

## 2. 布局模型（先把槽位定死，三块才落得下）

### 2.1 定稿：3 列 × 2 行（趋势占两列，下方三张）

> ⚠️ 2026-11-29 用户当天改版：「我需要下方三张卡片，然后这个警情趋势图需要占两列的」。
> 早先的「4 列 × 2 行、类型构成占中间整列通高」已否 —— 它让下排只剩两张，
> 且趋势只占 4 列中的 2 列、视觉上不够主图。以下为准。

```
┌─────────── KPI ×4（固定，不参与自定义）───────────┐
┌── 警情趋势（跨 2 列，wide）──────────┬─ 实时预警流 ┐
├── 类型构成 ──┬── 辖区警情分布 ──┬── 数据源接入 ─┤ （同高）   │
└──────────────┴──────────────────┴──────────────┴────────────┘
   下排三张并排；「最近研判运行」降级为预警流卡片底部一行
```

- `.ov-main{grid-template-columns:repeat(3,minmax(0,1fr))}` —— **三列等宽**
  （2026-11-29 第二轮用户口径：「左边这两列要宽一些呢，你试试等宽的三列」；
  趋势跨 2 格 = 2/3，预警流 1 格，下排三张各 1 格）
- `.ov-chart{grid-column:1 / 3;grid-row:1}`；`.ov-alerts{grid-column:3;grid-row:1}`；
  下排 `{1,2}` 类型构成、`{2,2}` 辖区分布、`{3,2}` 数据源接入。
- **「最近研判运行」不再是一张卡**：降级为预警流卡片 footer 的一行
  「最近运行：失败归因摘要 · 3 分钟前」（口径仍取 `/overview`）。
  预警流若被隐藏，它改挂 `.ov-runbar`（页面底部一行），⛔ 静默消失。
- 缺预警流 ⇒ 趋势独占上排整行；只剩主图 ⇒ 铺满整块（⛔ 留空槽）。
- 窄屏 ≤1180px：两列 + 趋势通栏，其余卡自动流（媒体查询 `!important` 覆盖内联槽位）。

> 默认布局 = 本节版式，且**隐藏所有块时不出现空槽**（见 §6.2）。

### 2.2 宽度与折叠

- ≥1440px：3 列**等宽**（`repeat(3, minmax(0,1fr))`）。预警流列最小 280px；趋势卡（跨两列）≥ 640px。
- 1180–1440px：仍 3 列等宽；列变窄时卡片内部滚动，⛔ 改回不等比例。
- ≤1180px：整页滚动、两列 + 趋势通栏（现有规则保留）。

---

## 3. 实时预警流

### 3.1 预警从哪来（v1 只有两个生成器，都在代码里）

| `source` | 来源 | 触发条件 | 载荷 |
|---|---|---|---|
| `label` | `done.labels.hits`（`labels.py::evaluate`） | `labels.evaluated == true` 且命中 | `node_id / key / label / value / threshold / unit` |
| `cluster` | `done.clusters.clusters`（`cluster.py::find`） | 簇成员 ≥2 案 | `id`（`cluster:<sha1>`）/ 成员 / `case_count` |

- **失败归因（E4）不进预警流**：它是运维口径，不是业务预警。
- 演示库的标签规则见 `entity_graph/domain_pack.py:227`
  （高频通话 / 大额资金流入 / 夜间活跃 / 资金归集）—— 预警标题直接取规则的
  `label`，⛔ 前端再编一套中文名。
- **`evaluated=false` ⇒ 不生成、也不把「没有」当结论**：`labels_out.skipped[].reason`
  要随读面一起下发（§3.6 的 `unknown_reason`）。

### 3.2 表 1：`inv_alerts`（预警本体，去重后一行）

```sql
CREATE TABLE inv_alerts (
  id              VARCHAR(32)  NOT NULL PRIMARY KEY,
  tenant_id       VARCHAR(64)  NOT NULL,
  source          VARCHAR(16)  NOT NULL,              -- label | cluster
  category        VARCHAR(32)  NOT NULL,              -- high_freq_call / ... / cluster
  category_label  VARCHAR(64)  NOT NULL DEFAULT '',   -- 写入时的中文名（规则改名后老行不漂）
  title           VARCHAR(200) NOT NULL DEFAULT '',   -- 确定性模板，⛔ 不调模型
  entity_type     VARCHAR(32)  NOT NULL DEFAULT '',   -- phone / account / cluster
  entity_value    VARCHAR(128) NOT NULL DEFAULT '',   -- 号码 / 卡号（cluster 为空）
  entity_id       VARCHAR(192) NOT NULL DEFAULT '',   -- 节点 id（可跳图谱）
  members         TEXT,                               -- JSON：簇成员（≤16），label 源为 NULL
  member_count    INT          NOT NULL DEFAULT 0,
  value           DOUBLE       NULL,                  -- 命中值（cluster 为 NULL，⛔ 写 0）
  threshold       DOUBLE       NULL,                  -- 阈值（同上）
  unit            VARCHAR(16)  NOT NULL DEFAULT '',
  dedupe_key      VARCHAR(64)  NOT NULL,              -- sha1(tenant|source|category|entity_id)
  hits            INT          NOT NULL DEFAULT 1,
  status          VARCHAR(16)  NOT NULL DEFAULT 'open',  -- open | ack
  acked_by        VARCHAR(64)  NOT NULL DEFAULT '',
  acked_at        DATETIME     NULL,
  run_id          VARCHAR(32)  NOT NULL DEFAULT '',   -- 最后一次触发的台账行 id
  plan_id         VARCHAR(32)  NOT NULL DEFAULT '',
  first_seen_at   DATETIME     NOT NULL,
  last_seen_at    DATETIME     NOT NULL,
  created_at      DATETIME     NULL,
  updated_at      DATETIME     NULL,
  UNIQUE KEY uq_inv_alerts_dedupe (tenant_id, dedupe_key),
  KEY ix_inv_alerts_feed   (tenant_id, status, last_seen_at),
  KEY ix_inv_alerts_entity (tenant_id, entity_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
```

### 3.3 表 2：`inv_alert_hits`（每次触发一条，回答「为什么现在弹」）

```sql
CREATE TABLE inv_alert_hits (
  id         VARCHAR(32) NOT NULL PRIMARY KEY,
  tenant_id  VARCHAR(64) NOT NULL,
  alert_id   VARCHAR(32) NOT NULL,
  run_id     VARCHAR(32) NOT NULL DEFAULT '',
  plan_id    VARCHAR(32) NOT NULL DEFAULT '',
  source     VARCHAR(16) NOT NULL DEFAULT '',
  value      DOUBLE      NULL,
  threshold  DOUBLE      NULL,
  fired_at   DATETIME    NOT NULL,
  KEY ix_inv_alert_hits_alert (tenant_id, alert_id, fired_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
```

- 只存**值/阈值/哪次运行**，⛔ 不存 SQL、行样本、模型原文（与台账同一条纪律）。
- 展开一条预警 → 「命中 N 次 · 最近一次的值/阈值/时间」；页面不展示全量（v1 只回最近 20 条）。

### 3.4 去重、等级、关闭（三个容易做错的地方）

1. **去重键**：`sha1(f"{tenant_id}|{source}|{category}|{entity_id}")`。
   `entity_id` 对簇是 `cluster:<sha1(成员排序)>` —— **成员集合不变时跨运行稳定**
   （`cluster.py:68`），所以同一簇不会每次重跑都变成新预警。
2. **同一键再次命中**：`hits += 1`、`last_seen_at = now`、`run_id/plan_id` 覆盖、
   写一条 hit；**⛔ 不新建行**、**⛔ 不重置 `status`**（已确认的预警后续命中只更新
   次数与时间，默认流里不再弹 —— 代价是「确认了但还在发生」要靠「全部」筛选看到，
   界面文案必须说清）。
3. **等级：不造**。标签是单档（§1.2），簇也没有严重度。`inv_alerts` **没有 level 列**；
   界面用「类别徽标 + 值/阈值」表达强弱，⛔ 红/黄/绿三档（那是编的）。
4. **关闭只由三件事触发**：用户 ack、保留期清理、簇被人工**排除**
   （`entity_graph_cluster_decisions` 有 `excluded` ⇒ 写入时跳过该簇，并在读面
   把已有行标 `status=ack`/`acked_by="system"`？**v1 采取最小动作：写入跳过，
   已有行不自动改** —— 自动改状态等于系统替人下结论；界面在展开里显示
   「该簇已被排除」由读面现查）。**⛔ 不因「本次图里没有这个节点」而关闭**：
   换了个种子跑出来的图不含它 ≠ 风险消失。

### 3.5 写入路径（唯一漏斗 + fail-soft + 幂等）

```
runner._done() ──► done{labels, clusters, ...}
                        │
iter_events(done) ──► session._record_run(ctx, pack, done)   ← 唯一漏斗（已有）
                        ├─ run_store.record(...)             ← 已有，fail-soft
                        └─ inv_alert_store.record_from_done(tenant_id, done,
                               run_id=<台账行 id>, plan_id=..., trigger=...)
                               ├─ labels.evaluated=false  ⇒ 一条都不写，只留 skipped 原因
                               ├─ 逐 hit upsert（先 UPDATE hits/last_seen，无行才 INSERT）
                               ├─ 簇：排除决策的跳过；否则 upsert
                               ├─ 顺手清本租户过期预警/hit
                               └─ 任何异常 ⇒ warning，⛔ 不抛
```

- **必须幂等**：`record_from_done` 被重试/重放时只能 `hits+1` 一次。实现用
  `(tenant_id, dedupe_key)` 唯一键 + `INSERT ... ON DUPLICATE`（SQLite/MySQL 双栈
  用「先 UPDATE、rowcount=0 再 INSERT」的写法，避免方言分叉）。
- **不阻塞 SSE**：写库走 `asyncio.to_thread`（与台账同一手法），超时/异常都吞。
- **量级**：一次运行最多 = 命中节点数 × 规则数 + 簇数（labels 已按 `CHUNK=200 ×
  MAX_CHUNKS=8` 有界）⇒ 单次写入 ≤ 数千行；按 `(tenant, dedupe)` 去重后表规模 = 
  空间内「仍被命中的实体」数，不是运行次数。

### 3.6 读面 API

`GET /api/v1/investigation/alerts`
（闸门：`require_module("agent")` + 角色 ≥ analyst；理由：载荷是业务实体值）

| 参数 | 默认 | 说明 |
|---|---|---|
| `limit` | 20 | 1–100 |
| `since` | — | ISO，按 `last_seen_at > since` 增量轮询 |
| `status` | `open` | `open` / `all`（`ack` 的只在 all 里） |
| `source` | — | `label` / `cluster` |

响应：

```jsonc
{
  "as_of": "2026-11-29T10:00:03",
  "poll_seconds": 30,
  "retention_days": 90,
  "generator": {
    "labels_enabled": true,
    "last_run_at": "2026-11-29T09:58:00",
    "last_run_id": "eg_...",
    "last_labels_evaluated": false,          // null = 还没有运行
    "last_labels_reason": "执行器未配置，本次未判标签"
  },
  "items": [{
    "id": "ia_...", "source": "label", "category": "night_active",
    "category_label": "夜间活跃", "title": "账户 6220… 夜间入账 7 笔（阈值 3 笔）",
    "entity_type": "account", "entity_value": "6220…", "entity_id": "account:6220…",
    "value": 7, "threshold": 3, "unit": "笔",
    "hits": 3, "status": "open",
    "first_seen_at": "...", "last_seen_at": "...",
    "run_id": "...", "plan_id": "", "member_count": 0, "cluster_excluded": false
  }],
  "unknown_reason": ""            // 非空 ⇒ 前端必须显示它，⛔ 不画「暂无预警 = 平安」
}
```

**三态（前端必须分开画）**：

| 情况 | `items` | `unknown_reason` | 卡片文案 |
|---|---|---|---|
| 本空间从没跑过研判 | `[]` | 「本空间还没有研判运行：预警只由研判产出」 | ⛔ 「暂无预警」，要说「还没有来源」 |
| 最近一次没判标签 | `[]` 或旧行 | `last_labels_reason` | 「最近一次运行没判标签：…，这段时间的预警是未知」 |
| 读了但确实 0 条命中 | `[]` | `""` | 「最近一次运行没有命中任何预警规则」 |
| 读库失败 | HTTP 5xx | — | 「预警流读取失败（HTTP 500）」，⛔ 空列表 |

`POST /api/v1/investigation/alerts/{id}/ack`（analyst+）⇒ `{id, status:"ack", acked_by, acked_at}`；
不存在 ⇒ 404。审计：`audit(username, "研判预警", "确认预警：<category_label> <entity_value>")`。

### 3.7 「实时」的诚实口径

- **不是推送**：静态壳没有 SSE 客户端（agent 的 SSE 是 POST + token），v1 用
  `setInterval(30s)` 轮询 `since=上一批的 as_of`。卡片抬头必须写
  「每 30 秒刷新 · 上次 HH:MM:SS」；文案里 ⛔ 出现「实时推送」。
- **轮询生命周期**：定时器 id 挂在容器节点上；回调先 `document.getElementById("ovAlerts")`
  判存活，容器没了就自清（切页不清理 ⇒ 离开总览后还在每 30s 打接口）。
- **数据新鲜度 ≠ 业务新鲜度**：演示库止于 2026-06，但预警是**本次运行产生的**，
  所以预警时间用 `first_seen_at/last_seen_at`（系统时间），⛔ 用业务表时间冒充。

### 3.8 权限与隐私

- 载荷含手机号/卡号（`entity_value`）；读面 ≥ analyst，写面仅系统 + ack。
- 导出/分享不带预警载荷（v1 无导出）。
- 演示环境若想要内容，**只能**用带 `GENERATED` 标记的种子脚本
  （`scripts/seed_demo_alerts.py`，卡片显示「演示数据」徽标）；⛔ 用假规则自动生成。

---

## 4. 数据源接入改造

### 4.1 卡片结构（自上而下）

1. **头行**：已接入 `N` 个库 · 心跳开关（开/关）· 最近探测时间。
2. **每个库一行**：
   `名称` + `db_type` 徽标 + 状态灯（在线 / 离线 / **未探测** / 心跳关闭）
   + 延迟 `12 ms` + **24h 可用率**（探测史；没有史 ⇒ `—`，⛔ 画 100%）
   + 「演示」徽标（`GENERATED_SENTINEL`）。
3. **展开「表清单」**（默认收起，点开才请求）：
   `表 N / 列 M` · 范围外 `K` 张（`get_table_scope`）· 前 8 张表名（范围外灰字）。
4. **foot**：`心跳每 N 分钟` —— 取后端 `interval_s`，⛔ 前端写死。

### 4.2 表 3：`inv_ds_probes`（探测流水）

```sql
CREATE TABLE inv_ds_probes (
  id            VARCHAR(32) NOT NULL PRIMARY KEY,
  tenant_id     VARCHAR(64) NOT NULL,
  datasource_id VARCHAR(64) NOT NULL,
  checked_at    DATETIME    NOT NULL,
  ok            TINYINT(1)  NOT NULL,
  latency_ms    INT         NOT NULL DEFAULT 0,
  error         VARCHAR(200) NOT NULL DEFAULT '',
  KEY ix_inv_ds_probes_ds (tenant_id, datasource_id, checked_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
```

- **写点**：`background.py:1028` `store.set_health(...)` 之后，`probe_store.record(...)`
  **fail-soft**（探测史是旁路，⛔ 不许影响心跳循环）。
- **保留**：默认 7 天，写入时顺手清本租户过期行（同台账手法）。
- **可用率口径**：`ok_24h / total_24h`；`total_24h == 0` ⇒ `null`（未知）。
  延迟给 `p50_ms`（已有样本 ≥1 才算）。

### 4.3 读面扩展

`GET /api/v1/investigation/datasources` 每项**追加**：

```jsonc
"probe": {
  "ok_24h": 47, "total_24h": 48, "p50_ms": 12,
  "last_error": "Access denied for user ...",   // 截 200 字，仅错误文案
  "since": "2026-11-22T10:00:00"                // 探测史的起点（部署/开表日）
}
// 没有史 ⇒ "probe": null（⛔ 写 0/0 或 100%）
```

⛔ 仍然**只回名字/类型/心跳**，禁止 `host / port / user / db_name`（凭据面在超管）。

`GET /api/v1/investigation/datasources/{id}/tables`（新增，惰性）

- 闸门：`agent` 模块 + ≥ analyst + **`nl2sql` 模块开启**
  （表清单原本只在问答模块暴露，这层保持同一口径；模块关 ⇒
  `{status:"unavailable", reason:"问答模块未开通：表清单不可用"}`）。
- 逻辑：`get_connector(tenant, ds_id, db_name)`（30s 内省缓存）+ `get_table_scope`；
  只回 `{name, columns, in_scope}`，⛔ 列类型注释之外的任何库内数据。
- 慢/失败：单库 5s 超时 → `{status:"error", reason}`；**一个库失败不影响别的库**。
- 结果**不落库**（表结构现取，落库就又多一份会漂的真值）。

### 4.4 三态表

| 现象 | 含义 | 界面 |
|---|---|---|
| `health == null` | 从没探测 | 「未探测」灰灯 |
| `enabled == false` | 心跳循环关着（`health` 可能是旧值） | 「心跳关闭」+ 显示旧值时间 |
| `health.ok == false` | 探测过、失败 | 「离线」+ 错误截断 |
| `probe == null` | 没有 24h 史（新表刚上/刚加库） | 可用率 `—` |
| 表清单 `unavailable` | 模块关 / 无权限 / 连接失败 | 灰字原因，⛔ 空表列表 |

---

## 5. 布局自定义（v1：块 + 顺序 + 窗口天数）

### 5.1 数据形状

`Tenant.config["investigation_overview"]`：

```json
{
  "widgets": ["trend", "alerts", "districts", "sources", "types"],
  "window_days": 14
}
```

- `widgets` = **存在即可见**、数组顺序 = 排布顺序（照 `bigscreen_layout_store` 的
  约定，⛔ 另造 `visible` 字段）。
- **没有 `size`**：本页槽位固定（wide / normal / footer 由目录决定）。
  放开尺寸只会产生「放不进一屏」的布局 —— v2 若做拖拽，尺寸也由**槽位**决定，
  不是任意像素。
- `window_days` ∈ `{7, 14, 30}`，默认 14。KPI 1/2 与趋势窗口**同一个值**
  （⛔ 两处各写一个数）。

### 5.2 目录（服务端唯一真值）

| key | 名称 | 槽位 | 必选 | 说明 |
|---|---|---|---|---|
| `trend` | 警情趋势 | wide（跨 2 列，上排） | **是** | 一屏的主图；缺它 400 |
| `alerts` | 实时预警流 | normal（上排右列） | 否 | 默认在 |
| `districts` | 辖区警情分布 | normal（下排第二格） | 否 | 默认在 |
| `sources` | 数据源接入 | normal（下排第三格） | 否 | 默认在 |
| `types` | 警情类型构成 | normal（下排第一格） | 否 | 默认在 |
| `runs` | 最近研判运行 | footer | 否 | 不再独立成卡；默认在（= 预警流底部一行） |

容量：下排恒为 3 个 normal 槽（`types` / `districts` / `sources`）；
`alerts` 占上排第 3 列，与趋势同高。`len(widgets) ≤ 6`
（trend + 3 normal + alerts + runs）；超过 ⇒ 读面截断并 `dropped` 回吐，写面 400。

### 5.3 store 与端点（照抄 bigscreen 的纪律，不照抄它的实现）

新模块 `utils/investigation_layout_store.py`（**⛔ 不去改大屏那份**：目录、容量、
默认值完全不同，合并会同时动两个已上线的面）：

- `WIDGETS` / `DEFAULT_WIDGETS` / `MAX_WIDGETS` / `WINDOW_DAYS`
- `normalize_layout(raw) -> (dict, dropped)`：**fail-open** —— 缺键/畸形/未知 key/
  重复 key/非法 `window_days` ⇒ 回落默认；`trend` 缺 ⇒ 补回首位（读面永不空屏）。
- `validate_layout(raw) -> dict`：**strict** —— 任何一条不合法 `ValueError`（→ 400），
  ⛔ 「尽量修好再存」。
- 每租户缓存 + `invalidate_layout_cache`（保存后失效，同大屏）。

端点（`api/routes_investigation.py`）：

- `GET /investigation/overview/layout` → `{widgets, window_days, can_edit, catalog, window_days_options}`
  读面对空间内登录用户开放；`catalog` 服务端下发（前端 ⛔ 抄名单）。
- `PUT /investigation/overview/layout` → 仅 admin/super_admin；`ValueError` ⇒ 400；
  租户不存在 ⇒ 404；`audit(username, "研判总览", "更新总览布局：trend、alerts…（窗口 14 天）")`。

### 5.4 前端重构（判据：默认布局逐字节一致）

`loadOverview` 拆成三件：

1. `loadOvLayout()` —— 先取布局（失败 ⇒ 默认，**不挡首屏**）；
2. `loadOvData(windowDays)` —— 现有两轮取数（指标/cockpit/geo/sources）；
3. `OV_BLOCKS = {trend:{slot,needs,render(ctx)}, alerts:{…}, …}` —— 按布局里
   **存在的 key** 渲染，槽位由 `slot` 定；缺块不渲染、不留空槽。

- `alerts` 块自己管 30s 定时器与「上次刷新」；`sources` 块仍**共用**
  `loadSourceHealth` 的同一 Promise（这条已有用例钉着）。
- 自定义入口：**顶栏**「◧ 布局」按钮（`#ovTopLayBtn`，插在 `.topbar-right`
  最前 = 「返回工作台 / ⓘ 数据口径」原来的位置；admin 才显示）。总览页用
  body 类 `ov-layout-on` 顶掉「ⓘ 数据口径」（2026-11-29 用户：「布局这个放在
  顶部吧，替换掉数据口径，我觉得数据口径不需要」）；换页必须摘按钮并去掉
  类名（⛔ 别的页点它 = 对着一棵已脱离文档的容器）。打开右抽屉：
  勾选块 + 上下移 + 窗口天数（7/14/30）+ 保存。保存失败提示归调用点；
  **保存成功后重新 `loadOverview`**，⛔ 只改本地状态（否则刷新后回到旧布局）。
- 观感纪律（本仓「每批都带外观层」的既有要求）：块卡底 ≠ 屏面底、
  状态四档颜色可辨、暗色 token、无 `overflow:hidden` 裁掉悬浮层。

### 5.5 v2（不在本批）

拖拽换位、像素尺寸、按角色默认布局、导出/导入布局。理由：先证明块集合稳定，
再谈自由布局 —— 自由布局会把「一屏」这条唯一约束变成无解。

---

## 6. 与现有判据的冲突（必须同批改，⛔ 留着当假绿）

`tests/test_investigation_shell_overview.py` 现在钉着：

| 现有断言 | 变化 | 处理 |
|---|---|---|
| `test_business_blocks_from_the_design_source`（要求 `<h3>警情类型构成` 等 5 块；类型/辖区两卡的标题后已跟口径 ⓘ） | 预警流替换右列、类型构成挪位置 | 改成读 `OV_BLOCKS` 的目录 + 断言 5 个块 key 都在 |
| `test_runs_card_keeps_the_not_realtime_warning`（「线索/预警尚未落库，⛔ 不是实时预警」） | **这句话将变成假的**（预警已落库） | 删除该断言；换成「预警流三态」新断言（⛔ 留着旧文案 = 焊死一句谎） |
| `.ov-side{grid-column:3;grid-row:1}` 等 CSS 断言 | 4 列新布局 | 同批改 CSS 断言 + 新增 `.ov-alerts{grid-column:4;grid-row:1 / 3}` |
| `test_sources_go_through_the_shared_promise` | 不变 | 保留 |

`tests/test_police_sources_runs_wiring.py` / `test_police_district_wiring.py` 里
凡是按「3 列 / 运行卡标题」定位的，同批按新锚点更新。

---

## 7. 三张新表：三条腿 + 生产口径

每张表**缺一腿的失败形态**都写在下面（这是这套架构里最容易「启动全绿、用时才炸」的缝）：

| 腿 | 落点 | 缺了会怎样 |
|---|---|---|
| ORM | `models/utilities.py`（`EntityGraphRun` 旁边，或新建 `models/investigation.py` 并在 `models/base.py` import） | `metadata.create_all` 看不见 ⇒ 新库也不建 |
| 迁移 | `alembic/versions/` 新 revision（带**存在性守卫**，照 `ensure_*` 的幂等写法） | CI/开发库与 ORM 漂移；⛔ 不影响生产（生产不跑 upgrade） |
| 启动腿 | `models/base.py` 的 ensure 链（`ensure_inv_alerts_table` / `ensure_inv_alert_hits_table` / `ensure_inv_ds_probes_table`，写在新表定义同一文件） | **生产服务器有 `alembic_version`（停旧版）⇒ `create_all` 跳过 ⇒ 只有这条腿能建表**；缺它 = 首次写预警 500/静默空 |

- 生产部署：**改 `.py` ⇒ 请用户重启 :8000**（绝不自己杀进程）；重启即由 ensure 腿建表；
  **⛔ `alembic upgrade head`**。
- 保留期进 `settings_registry.py`（每字段必须带 `desc`）：
  `inv_alert_retention_days=90` / `inv_alert_hit_retention_days=30` /
  `inv_ds_probe_retention_days=7`。**计数真值 = `tests/test_settings_registry.py`**，
  ⛔ 手抄总数。
- 新表排序规则：`COLLATE=utf8mb4_unicode_ci`（演示库有中文/大小写混用表名，缺它会 JOIN 1267）。

---

## 8. 分批实施

| 批 | 内容 | 交付 | 估时（人日） |
|---|---|---|---|
| **1** 表与 store | 3 张表 ORM + ensure 三腿 + alembic + 保留期清理 + `inv_alert_store` / `inv_probe_store` + 单测 | 后端 | 2–3 |
| **2** 生成接线 | `session._record_run` 增 `record_from_done`（fail-soft/幂等） + `/alerts` 读写面 + ack + 三态 + 单测 | 后端 | 2–3 |
| **3** 预警卡 | `OV_BLOCKS` 抽取 + 预警流卡（轮询/三态/展开）+ 运行降级 footer + 旧断言替换 + 变异 | 前端 | 2 |
| **4** 数据源卡 | `background.py` 探测史接线 + `/datasources` 扩展 + `/{id}/tables` 惰性端点 + 卡片重做 + 单测 | 前后端 | 2–3 |
| **5** 布局自定义 | `investigation_layout_store` + GET/PUT + 自定义抽屉 + 默认逐字节一致 + 变异 | 前后端 | 3–4 |
| **合计** | | | **11–15** |

依赖：3 依赖 2（没有读面就没卡）；4 与 2 可并行；5 最后（它要重构 loadOverview，
必须在块稳定之后）。每批遵守：**≤30 次工具调用**、外观层同批、文档/记忆另起批。

---

## 9. 风险与红线

| # | 风险 | 触发 | 缓解 |
|---|---|---|---|
| R1 | 预警写入拖慢研判 | 写库在 `done` 热路径 | `to_thread` + fail-soft + 批量 upsert；单次 `MAX_ALERTS_PER_RUN=500`，超出截断并回吐 `truncated` |
| R2 | 换种子重跑 ⇒ 预警风暴 | 去重键不含运行 | 键 = 实体级（§3.4）；表规模按实体数收敛 |
| R3 | 已 ack 的预警继续命中却不再显示 | 默认只列 `open` | 「全部」筛选 + 展开里显示 `last_seen_at`/`hits`，文案写明 |
| R4 | 「0 条预警」被读成平安 | 三态没分开 | §3.6 四态表 + `unknown_reason` 必显 |
| R5 | 表清单开屏拉 ⇒ 总览慢 | 每个库连一次 | 惰性端点 + 30s 内省缓存 + 5s 超时 + 逐库失败隔离 |
| R6 | 探测史开表后「可用率」突然变有意义 | 旧数据不存在 | `probe=null` + `since` 明示起点 |
| R7 | 新表漏 ensure 腿 | 生产不跑 alembic | §7 三腿 + 启动日志 + 单测（idempotent double-call） |
| R8 | 布局读失败 ⇒ 空屏 | 缺键/畸形 | normalize fail-open 补 `trend` |
| R9 | 布局写面被非管理员改 | 只做前端隐藏 | PUT 服务端 `_require_admin` + 审计 |
| R10 | 旧断言把假话焊死 | 「不是实时预警」文案 | 同批删断言、改成三态断言（§6） |
| R11 | 轮询泄漏 | 切页没清定时器 | 容器存活判据 + 页面切换即清（§3.7） |
| R12 | 预警等级被前端补三档 | 有人觉得「不够醒目」 | 表里没有 level；目录/文案写明单档原因 |

---

## 10. 待拍板（不阻塞文档，动手前定即可）

1. ~~**布局**~~：已定 —— 3 列 × 2 行（趋势跨 2 列 + 预警流上排右列；下方三张），见 §2.1 的改版说明。
2. **ack**：v1 是否要「确认」动作？要 ⇒ 默认流只显示 `open`（§3.4 的代价）。
3. **演示数据**：是否加 `scripts/seed_demo_alerts.py`（带「演示数据」徽标）让演示环境有内容？
   不加的话，演示环境的预警流会如实显示「还没有研判运行」。

---

## 11. 验收判据（每批自带变异）

**后端**
- `test_inv_alerts_store.py`：同键二次命中 ⇒ `hits+1` 且不新增行；`evaluated=False` ⇒ 0 行；
  被排除的簇 ⇒ 0 行；跨租户隔离；保留期清理；`ensure_*` 双跑幂等。
- `test_inv_alerts_api.py`：四态（无运行/未判标签/0 命中/500）文案各不相同；
  `since` 增量；ack 非 analyst ⇒ 403；载荷**不含** SQL。
- `test_inv_ds_probes.py`：探测史聚合（`total=0 ⇒ null`）；`/datasources` 不回 host/user；
  表清单模块关 ⇒ `unavailable`。
- `test_investigation_overview_layout.py`：默认布局 == 今天的块集合；未知 key 读面丢弃、
  写面 400；`trend` 缺失 400；`window_days` 闭集；PUT 非 admin 403 + 审计。

**前端（结构检查）**
- `OV_BLOCKS` 目录与 `/layout` 的 `catalog` 键集合一致（⛔ 前端另抄名单）；
- 预警卡存在三态分支与「每 30 秒刷新」字样，且**没有**「实时推送」；
- 轮询有容器存活判据；
- 默认布局渲染顺序 == 目录默认（防止「默认就漂了」）。

**变异（红）**：去重键去掉 `entity_id`、`evaluated` 忽略、默认流显示 ack、
`probe=null` 画 100%、布局读面不补 `trend`、PUT 不校验 admin、运行卡旧警告文案回归 ——
每条必须让对应用例变红再逐字节还原。
