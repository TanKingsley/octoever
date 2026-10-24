# B 轮「访问风控上收站点」聚合口径评审（已拍板，2026-09-02）

> 对应 `docs/archive/crawler-module-description.md` §13 B 轮。本文为**口径定稿**，进实现方案与排期前以此为基线。A 轮（v0.35.0）已落地，本文为其续。
>
> **状态更新（2026-09-03）：B 轮已按本文拍板口径落地 v0.36.0**（feat `0938ee4`，版本记录 `docs/versions/11-爬虫访问风控上收站点-v0.36.0.md`）。文中 `merge_site_access` 为规划名，落地名为 `crawl/access.py:effective_source`（唯一 merge 点，见 version doc §落地形态）。§6「待排期」为评审当时状态，实现排期前两个待确认项（站点级恢复管理端入口 + access 编辑表单）已随前端一并落地。

## 0. 结论

存量聚合风险经 live 盘点**实际接近零**——default 租户 4 个采集源 fetch 配置**全同默认值**（rpm=30 / timeout=15 / retry=2 / 无 proxy·cookies·login·render·headers），站点内部**无一处冲突**。真正的设计风险在三个核心口径，**已于 2026-09-02 全部拍板**（§4）：

1. **无归属源** → **A 部分上收**：站点权威只约束已归属源，无归属源保留源级 `cs.fetch`（存量零迁移）。
2. **上收字段范围** → **A 传输风控上收**：会话凭据 cookies/login/headers **留源级**。
3. **站点限速语义** → **a 每 run 站点档**（真·全局令牌桶留作后续增强）。

次要口径（§4.4 一次性回填取档规则、§4.5 无归属引导提示）按推荐默认采纳。

## 1. 现状核实（代码事实，2026-09-02）

### 存储侧

- **sds_* 站点行目前无 `access` 块**。`_new_data_source`（`data_source_store.py:66`）只落 `{id,name,domain,category,tags,description,site_remark,enabled,urls,created_by,created_at,updated_at}`。
- **cs_*.fetch 归一化为 9 键**（`source_store.py:190 _normalize_fetch`）：`rate_per_min`(默认30)/`timeout`(15)/`proxy`('')/`retry`(2)/`proxies`([])/`cookies`({})/`login`({})/`render`('')/`headers`({})。
- 另两个**顶层**访问相关字段也在源上：`user_agent`（默认 `OctoEverDataBot/1.0`）、`respect_robots`（默认 True）。契约把 UA 列入站点职责，但现状 UA 在 cs 顶层不在 fetch。

### 运行时消费点（B 轮要改「读取来源」的地方）

| 消费点 | 读取内容 | 位置 |
|---|---|---|
| `engine.run_crawl` | `source.fetch` 全 9 键 + 顶层 `user_agent`/`respect_robots` | `engine.py:201-243` |
| `compliance.run_auto_check`（提交/批准前探测） | `fetch.timeout/proxy/proxies[0]/cookies/headers` + UA | `compliance.py:171-188` |
| 反爬暂停冷却期闸 | `source.anti_crawl`（cs 级 runtime state） | `anticrawl.py`；runner `launch_run:96`、scheduler、`engine_sources._read_crawl:354` |
| 脱敏/快照 | `fetch` 凭据剥离（写路径，上收后仍适用） | `redact.py` / `versioning.py` |

- **引擎保持纯函数**：`run_crawl(source: dict, ...)` 只读传入 dict。三条运行入口（runner 手动/定时、`engine_sources._read_crawl` 单源与 orchestrator 批量）都由 `store.get` 取回存储源后直传 → **合并点集中在入口层**，engine 本体可零改动（读什么字段由上游 dict 决定）。
- **`_RateLimit` 是每 run 一次**（`engine.py:124`「每源全局限速」，实例在 run_crawl 内创建）。同一站点两个并发 run 各自限速 → 现状对站点的合计请求率 = N×rpm。**当前不存在跨 run/跨源的站点级共享令牌桶**。
- `fetch` 不在 `_SENSITIVE_FIELDS`（`routes.py:155`：seeds/allowed_domains/output/type/data_source_id）→ **已批准源改 fetch 不重审批**，与「改站点 access 不触发源重审批」对齐（上收不引入审批语义变化）。

## 2. 存量盘点（live MySQL，default 租户，2026-09-02）

租户 `default`（显示名「默认空间」）：crawl_sources=4，data_sources=2，crawl_templates=6 内置+0 用户。

### 采集源（全部 fetch 相同 → 站点内一致性 = 无冲突）

| cs | 状态 | enabled | data_source_id | fetch（全部） |
|---|---|---|---|---|
| 百度新闻 | approved | ✓ | 无 | rpm30/t15/retry2/无代理·凭据·render·headers |
| 新浪测试111 | approved | ✓ | 无 | 同上 |
| 新闻资讯 | rejected | – | 无 | 同上 |
| xinlamnhg | rejected | – | sds_b321336abba0（新浪新闻） | 同上 |

### 站点

| sds | 域名 | urls | 关联 cs |
|---|---|---|---|
| 新浪新闻 | news.sina.com.cn | 4 | 仅 xinlamnhg（**rejected，不运行**） |
| 湖北省公安厅 | gat.hubei.gov.cn | 1 | 无 |

### 盘点结论

1. **4/4 fetch 全同默认**——任何聚合取档规则在存量上都产出同一结果，规则只在未来差异化配置时生效。
2. **2 个 active（approved+enabled）源全部无归属**——站点权威对现状**一个 active 源都不服务**；若无归属源处理口径，上收会让现行运行负载失去配置来源。
3. 站点级冲突（同站多 cs 不同限速/代理）= **0 例**；被引用的站点（新浪新闻）其唯一链接源还是 rejected（不参与运行）。
4. sds 全无 `access` 块——全新字段，零存量兼容负担。

## 3. 上收方案（按已拍板口径）

### 3.1 目标形态

- `sds_*` 新增 `access` 块 = **已归属源的全站访问风控唯一权威**（admin 维护）。
- 引擎对**已归属源**不再读 `cs.fetch` 的传输/出口/身份字段，改读所属站点的 `access`（`effective_access`）；`user_agent` 也随站点（已归属时）。**无归属源保持现状**（读自己的 `cs.fetch`）。
- 反爬 403/429 的**暂停/恢复状态上收为站点级**（同域被封 = 整站冷却）；无归属源维持源级暂停。双轨。
- 一次性回填：存量**已归属且 active** 的源按其 fetch 聚合生成站点 `access`，然后剥离其传输字段；无归属源不动。

### 3.2 `sds.access` 结构（定稿）

```jsonc
"access": {
  // —— 传输/出口/身份（已归属源引擎读取的唯一权威；未归属源不读此块）——
  "rate_per_min": 30,        // 站点档限速（语义=每 run 读此档，无共享桶，见 4.3）
  "timeout": 15,
  "retry": 2,
  "proxy": "",               // 出口代理（单一）
  "proxies": [],             // 代理池
  "render": "",              // JS 渲染后端（可选，默认关）
  "user_agent": "OctoEverDataBot/1.0",
  // —— 会话凭据不上收（4.2 拍板）：cookies/login/headers 留源级 cs.fetch ——
  // —— 站点级反爬暂停态（原已归属源的 cs.anti_crawl 上收于此）——
  "health": {
    "paused": false, "paused_at": "", "paused_until": "", "reason": "",
    "consecutive_blocks": 0, "last_blocked_at": ""
  },
  "updated_at": "", "updated_by": ""
}
```

改站点 `access` = 同 `fetch` 现状，**不触发源重审批**（§1 已核实）。

### 3.3 引擎改造形态（评审级）

- `engine.run_crawl` 保持纯函数零改动；在**入口层**（runner `_execute_run`、`engine_sources._read_crawl`、orchestrator batch、preview）先 `merge_site_access(source, tenant_id)` 再传入：
  - 有 `data_source_id` → 用 sds.access 覆盖 fetch 的传输子集 + UA（会话子键 cookies/login/headers 保留源级）+ 用 sds.health 判暂停；
  - 无归属 → 原样（`cs.fetch` 现状）。
- `compliance.run_auto_check` 探测同走 effective（探测通道与运行通道一致，防「探测 A 代理、运行 B 代理」）。
- 暂停/恢复：403/429 连续超阈值 → 源已归属则 pause 站点（sds.health），未归属维持源级。`assert_source_active` 双查（源暂停 + 所属站点暂停）。
- 前端：站点详情抽屉新增「访问风控」区（admin 编辑）；建源向导②抓取&反爬——已归属 = 只读「继承自站点档案」+ 源级会话凭据仍可填；无归属 = 照旧可编辑（§4.5 加引导提示）。

## 4. 决策点（2026-09-02 已拍板）

### 4.1 【已拍板 A】无归属源保留源级 fetch（部分上收）

站点权威只约束**已归属源**；无归属源保留源级 `cs.fetch`（现状行为零变化，存量无归属源**不迁移**）。`cs.fetch` 非全废弃——无归属是契约「完全自定义」建源下的合法例外路径，其传输字段在无归属源上继续生效。

> 备选已弃：C 租户默认档（新增概念面，存量并入成本）、B 强制归属（砍自定义源能力）。

### 4.2 【已拍板 A】传输风控上收，会话凭据留源级

上收 `rate_per_min/timeout/retry/proxy/proxies/render` + 顶层 `user_agent`；`cookies/login/headers`（私有请求头常含认证）**留在 `cs.fetch`**。理由：① 会话是「该源该账号」，非全站访问控制——单一权威会让同站两源被迫共用一套登录（能力倒退）；② 上收凭据到站点 = 敏感面扩大（改站点 access 一把牵动全站会话）；③ 契约 site 清单本就不含凭据。

> 备选已弃：B 字面全量上收（含 cookies/login/headers，站点单一会话，能力有损）。

### 4.3 【已拍板 a】每 run 用站点档（不做共享桶）

merge 后每个 run 的 `_RateLimit` 读 sds.access.rate。现有限速机制零改动，语义 = 「站点定档、各 run 独立」；N 并发 run 合计仍 N×rpm。**真·站点全局令牌桶（跨 run 共享、按域键控）留作后续增强**——它才是契约「限流令牌桶」的合并流量治理字面义，但需引擎/runner 加全局共享限速器 + 跨进程一致性设计，不宜并进首批。

### 4.4 【已拍板·推荐默认采纳】一次性回填取档规则

- **只聚合「已批准且启用」的链接源**（rejected/停用源不参与，如 xinlamnhg——它们不产生实际行为）。
- `rate_per_min`：取 active 源中**最小非零**；全员 0（不限）才保留 0。（min 永不把任何源提速超其自设值，方向保守 = 行为变化最小）
- `timeout` / `retry`：取 **max**（不让依赖更长超时/更多重试的源被站点档砍短）。
- `proxy/proxies`：取**非空优先**且只取一份；若 active 源间代理**互不相同** → 落冲突清单交 admin 手择（存量 0 例，此路径默认不触发）。
- 冲突/回填留 diff 台账（源快照 → 站点档），与孤儿守卫删除、配额回填同族审计风格。

### 4.5 【已拍板·推荐默认采纳】无归属引导提示（非硬门槛）

B 轮前端在无归属源「抓取&反爬」区提示：「未归属站点，访问风控按源配置；建议归属站点后统一由站点档案管理」。只读提示，不拦截。

## 5. 风险与行为变化清单

| # | 场景 | 现状 | 上收后（按拍板口径） | 变化 |
|---|---|---|---|---|
| R1 | 已归属源改限速 | 改自身 fetch | 改站点 access（影响同站全部源） | 预期内，管理面收敛；不重审批（现状改 fetch 亦不重审批） |
| R2 | 同站多源限速不同 | 各守各档 | 全部按站点档 | 唯一真·行为变化面；min 口径保证**不加速**任何源 |
| R3 | 同站并发合计限速 | N×rpm（无共享桶） | 每 run 站点档 = 同现状语义（无共享桶） | **无变化**；全局桶留后续增强 |
| R4 | 会话凭据 | 源级独立 | 留源级 | **无变化** |
| R5 | 存量无归属源 | cs.fetch | 部分上收 = 保留源级 | **零迁移、零变化** |
| R6 | 反爬暂停 | 源级 | 站点级（已归属）+ 源级（无归属）双轨 | 已归属源「整站冷却」是新行为——方向更贴近现实，需确认管理端有站点级恢复入口 |

**数据支撑**：default 租户存量 = 4 源全默认、0 站点内冲突、0 active 已归属源 → R2/R3 在存量**无实际变化**；R1/R4/R5/R6 按拍板口径对存量**零迁移**。

## 6. 状态

- 2026-09-02：评审定稿，决策拍板（4.1=A / 4.2=A / 4.3=a，4.4/4.5 按推荐默认）。
- 下一步：B 轮进入**待排期**——进实现方案前需确认站点级暂停恢复的管理端入口设计与 access 编辑表单（含代理冲突手择路径）细节。§13 状态同步见 module-description。
