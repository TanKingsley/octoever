# 通知渠道分层（租户 / 用户）— 设计报告

> ✅ **状态订正（2026-09-24）：P0 + P1 + P2 均已落地，P3 只做了一半。**
> ✅ **再次订正（2026-09-27）：P3 那半也落地了。** 配额与外部工具用量的渠道改由**本租户的
> 巡检规则行**提供（`AlertStore.ensure_patrol_rule`，惰性补种；kind 表 `alerts/patrol.py`），
> 磁盘仍取 `settings.crawl_patrol_channels`。下面 P3 行与 §7.2 表内的 `rule_id` 一句都已更正。
> ⚠️ 原文写的是「设计已定稿，**未实施**」—— 那是**写作时点**的实况，已过期；
> **而且本文件自己就自相矛盾**：§7.4 早就写着「P1 实施记录（已落地）」。
>
> | 阶段 | 实况 | 落地判据（现查） |
> |------|------|------------------|
> | **P0** 主键重建 | ✅ 已落地 | `models/alerts.py:11-29`：主键改 `id` + `owner_user_id` + `UniqueConstraint(tenant_id, owner_user_id, type)` |
> | **P1** 「我的渠道」个人作用域 | ✅ 已落地 | `api/routes_alerts.py:195/218/228` 的 `/my-channels`；提交 `9c31829`（v0.88）+ `38396c2`（v0.88.1，§7.4 末那条凭据往返修复） |
> | **P2** 订阅表 + `audience` + 运行时解析 | ✅ 已落地 | `models/alerts.py:66`（`audience` 默认 `"user"`）· `:115` `AlertSubscription` · 迁移 `c2d3e4f5a6b7` · `alerts/store.py:613` `resolve_instances` · `alerts/senders.py:65` 调用 · `routes_alerts.py:612-674` 订阅端点 |
> | **P3** `recipients` 退场 + 配额巡检走系统规则 | ✅ **已落地** | `recipients` **已删**（三处零命中）；配额 / 外部工具用量的渠道取**本租户那条巡检规则行**（`alerts/store.py::ensure_patrol_rule` 惰性补种，`background.py::_send_patrol_alert` 读取），磁盘仍取 `settings.crawl_patrol_channels`；三种 kind 的静态表在 `alerts/patrol.py`，目标屏在 `routes_alerts.py::_patrol_targets` |
>
> 🔴 **本稿的口径仍然是权威的**（叠加不替换 · 个人**没配=跳过绝不回落** · 订阅 `user_id` 绝不从 body 读
> · `owner_user_id` 空串非 NULL）—— 别因为「已实施」就跳过 §一 的家底与 §七 的口径。
> ⛔ 也别照 §八「技术实现（本期范围）」的状态列去排期：那一列与这份表头同步过期。
> 目标：把「通知渠道」从**平台单例**改成**租户级 + 用户级**两层实例，并补上全仓缺失的**受众**概念；
> 各板块按**类型**引用渠道，运行时按**层级 + 订阅关系**解析。

---

## 〇、本轮拍板结论

| # | 议题 | 结论 |
|---|---|---|
| 1 | `crawl_patrol_channels` 搬迁 | **拆开**：配额巡检进租户级（改走 `alert_rules` 系统规则）；磁盘巡检**保留平台级**，不租户级化 |
| 2 | `audience` 默认值 | **`user`（放开）** |
| 3 | 受众模型 | **订阅制（b）**，其中「任务发起人」作为订阅的自动种子 |
| 4 | `recipients` 字段 | 订阅制落地后**删除**（见 §6） |

### 为什么 2 + 3 组合起来是自洽的

单看第 2 条，「默认放开」听起来像一次静默行为变更。但**订阅制的存在把它中和了**：

> 「谁能收到个人渠道」由**显式的订阅行**决定，**不由默认值决定**。
> `audience='user'` 只是说「这条规则的告警**允许**被订阅接管」——
> 一条订阅行都没有时，解析照旧只发租户级，与今天**完全相同**。

所以放开的真实含义是「新规则默认**可被**订阅接管」，而不是「新规则默认**会**发到个人渠道」。零订阅 = 零变化。

---

## 一、现状（先看清家底）

### 1.1 渠道表已经是「全局单例」，而且是坏的

`alert_channels` 真实建表语句（`SHOW CREATE TABLE`，非模型推断）：

```sql
CREATE TABLE `alert_channels` (
  `type`       varchar(32)  NOT NULL,
  `tenant_id`  varchar(64)  NOT NULL,
  ...
  PRIMARY KEY (`type`),                      -- ← 主键只有 type 一列
  KEY `ix_alert_channels_tenant_id` (`tenant_id`)
)
```

主键是 **`type` 单列**。含义：**全库每种渠道只能存在一行**。

实测数据（2026-09-19 复核）：`alert_channels` 5 行（wecom / feishu / email / webhook / sms），
`tenant_id` **全是 `default`**；`tenants` 表有 **两个租户**（`default`、`huggingbe`）；
`alert_rules` 4 条，**全是 `default`**，`huggingbe` 0 渠道 0 规则。

所以这是一个**活的 bug**，不是理论问题：

```
huggingbe 租户打开「告警通知」设置
  → GET /api/v1/alerts/channels
  → store.list_channels() → _ensure_default_channels()   查出该租户一行都没有
  → INSERT alert_channel(type='wecom', tenant_id='huggingbe')
  → 💥 主键冲突 IntegrityError
```

**推论：任何「租户级渠道」的设计，第 0 步都必须是改主键。**

### 1.2 email 渠道还叠了一层平台单例

`store._sync_email_from_config()` 无条件把**全局** `settings.smtp_*` 灌进 email 渠道的 `config`
（除非该渠道被标记 `_manual`）。所以 email 天然是平台级——租户想用自己的 SMTP 是做不到的。

### 1.3 发送链路里**根本没有「用户」**

这是本次真正的缺口。全部 6 个发送调用点的签名完全一致：

```python
send_alert_to_channels(channels: list[str], store, message)
```

| 调用点 | 场景 |
|---|---|
| `background.py:164` | 成本预警 / 限额 |
| `background.py:515` | 配额 / 磁盘巡检 |
| `alerts/trigger.py:54` | 提取任务告警规则 |
| `crawl/runner.py:588` | 爬虫任务事件 |
| `crawl/drift.py:80` | 结构漂移 |
| `crawl/quality.py:201` | 质量异常 |

入参**只有渠道类型**。整条链路上没有发起人、没有收件人、没有订阅关系。
`recipients` 字段从模型→store→API→前端一路都在，唯独**发送时零引用**（见 §1.4）。

**结论：只说「用户可以绑定自己的渠道」是不够的——引擎还必须知道「这条告警该发给谁」。**
受众模型是本次设计的另一半，见 §3。

### 1.4 一个埋好但从未接线的伏笔：`recipients`

`alert_rules.recipients`，注释写着 `{"wecom": ["@群ID"], "email": ["a@b.com"]}`，
前端表单里也有，但全仓检索：**没有任何发送路径读它**；库里 4 条规则全是 `{}`。

它表达的是「**一套企业凭据 + 一份收件人名单**」——那正是订阅制要替代的东西，
只是位置错了（放在规则上而非订阅关系上）。**订阅制落地后删除**（见 §6）。

### 1.5 五套并行链路（本次只统一「渠道」，不动链路）

| 链路 | 载体 | 本方案是否纳入 |
|---|---|---|
| A `alerts/`（senders + store） | HTTP/SMTP/SMS/webhook | ✅ **就是它** |
| B DML 审批 SSE | 进程内 asyncio 队列 | ❌ 进度/实时推送，不是「渠道」 |
| C `email_scheduler` | SMTP 直发（邀请、改密、日报） | ❌ 事务性邮件，受众模型不同 |
| D 部署层 Prometheus/Alertmanager | 应用之外 | ❌ |
| E 进度 SSE（提取/链/查询） | 流式 | ❌ |

---

## 二、领域模型

### 2.1 四层职责分离

| 层 | 内容 | 归属 | 是否可配 |
|---|---|---|---|
| ① 渠道**类型** | wecom / feishu / email / webhook / sms | 平台常量（代码里） | ❌ |
| ② 渠道**实例** | 谁的机器人 webhook、谁的 SMTP、谁的短信签名 | **租户级 + 用户级** | ✅ |
| ③ **受众** | 这条告警该发给谁 | **订阅关系**（+ 发起人种子） | ✅ |
| ④ **引用方** | 提取规则、爬虫源、成本模型、巡检 | 各板块 | ✅ 按**类型**引用 |

**关键取舍：引用方继续按「类型」引用，不改成按实例 id 引用。**
这样 crawl 的 `drift.py` / `quality.py` / `runner.py`、成本、巡检的调用点写 `channels: ["email", "wecom"]` 的**语法一行都不用改**——
「到底发到哪个实例」由运行时解析（§4）。

### 2.2 `alert_channels` 重建

```sql
CREATE TABLE `alert_channels` (
  `id`            varchar(16)  NOT NULL,            -- 新主键（沿用 su_/cs_ 风格短 id）
  `tenant_id`     varchar(64)  NOT NULL,
  `owner_user_id` varchar(64)  NOT NULL DEFAULT '', -- '' = 租户级；非空 = 该用户的个人渠道（= users.username）
  `type`          varchar(32)  NOT NULL,            -- 受支持类型（写侧白名单）
  `name`          varchar(64)  NOT NULL DEFAULT '',
  `enabled`       tinyint(1)   NOT NULL DEFAULT 0,
  `config`        json         NOT NULL,
  `connected`     tinyint(1)   NOT NULL DEFAULT 0,
  `status_msg`    varchar(256) NOT NULL DEFAULT '',
  `created_at`    datetime     DEFAULT NULL,
  `updated_at`    datetime     DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_alert_channels_scope` (`tenant_id`, `owner_user_id`, `type`)
)
```

> 不另建 `(tenant_id, owner_user_id)` 索引：唯一键的最左前缀已经覆盖它，
> 再加就是冗余（`ix_alert_channels_tenant_id` 单列索引则由 P0 前的存量保留）。

🔴 **`owner_user_id` 用空串 `''` 而不是 `NULL`**。MySQL 唯一索引里 **NULL 互不相等**——
用 `NULL` 表示租户级会让 `UNIQUE(tenant_id, owner_user_id, type)` **形同虚设**，
同一租户可以插进任意多条 `type='wecom'` 的租户级渠道。这是本表最容易踩的坑。

`owner_user_id` 取值 = `users.username`（该表主键就是 username，String(64)，
**不需要引入新的 ID 体系**）。

### 2.3 层级语义

| `owner_user_id` | 含义 | 谁能配 |
|---|---|---|
| `''` | **租户级**渠道（该租户所有人的兜底） | 租户管理员（**不是超管专属**） |
| `<username>` | **用户级**渠道（这个人自己的） | 本人 |

不做「平台级兜底实例」那一层。若将来要超管统一兜底，加 `tenant_id='__platform__'` 哨兵即可，不动主键。

### 2.4 `alert_subscriptions`（新表）

```sql
CREATE TABLE `alert_subscriptions` (
  `id`          varchar(16) NOT NULL,
  `tenant_id`   varchar(64) NOT NULL,
  `user_id`     varchar(64) NOT NULL,          -- users.username
  `target_type` varchar(16) NOT NULL,          -- 'rule' | 'source' | 'cost_model'
  `target_id`   varchar(64) NOT NULL,          -- 规则 id / 采集源 id / 模型名
  `created_at`  datetime    DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_alert_sub_user_target` (`tenant_id`, `user_id`, `target_type`, `target_id`),
  KEY `ix_alert_sub_target` (`tenant_id`, `target_type`, `target_id`)
)
```

`target_type='rule'` 是主用法；`'source'` 让用户订阅某个采集源的全部告警（爬虫场景高频）；
`'cost_model'` 给成本预警。**不建 `target_type='task'`**——任务级订阅等价于规则级 + 发起人种子，不值得多一个维度。

---

## 三、受众模型（本方案的另一半）

### 3.1 受众从哪来：订阅 + 发起人种子

| 触发场景 | 受众来源 | 发起人可用？ |
|---|---|---|
| 提取任务告警 | 显式订阅 ∪ **`task.created_by`** | ✅ 表里已有（`models/extraction.py:94`） |
| 爬虫任务事件 | 显式订阅（`source` / `rule`） | ❌ 定时自动跑，无发起人 |
| 成本预警 | 显式订阅（`cost_model`） | ❌ |
| 配额 / 磁盘巡检 | 无——`audience` **硬编码 `tenant`** | ❌ 系统级 |

**「发起人自动订阅」是本设计里唯一的隐式受众**：谁跑的任务，告警就白送给谁一份
（前提是他配了个人渠道）。它等价于「创建任务时自动插一条订阅行」，实现上不必真插行——
`check_and_trigger(task, tenant_id)` 手里就是完整 `task` 对象（`alerts/trigger.py:23`），
`task.created_by` 直接可读，**零额外查询**。

> 为什么要这一条：否则「用户绑定自己的渠道」在**最高频**的场景（我自己跑的任务跑挂了）上
> 反而无效，必须先手动去订阅一条规则。发起人种子把最常见的场景变成零配置。

### 3.2 `audience` —— 一个闸门，不是一条路径

挂在**规则 / 告警源**上，不挂在渠道上：

```
audience = 'tenant'  →  忽略全部订阅，只发租户级实例
audience = 'user'    →  租户级实例（基线） + 订阅者/发起人的个人实例（叠加）
```

- `alert_rules.audience`（新增列，**默认 `'user'`**）
- 爬虫源内嵌 `alerts.rules[].audience`（新键，默认 `'user'`）
- 成本模型 warn/limit（新增 `audience` 字段，默认 `'user'`）
- **巡检：硬编码 `'tenant'`**，不暴露给用户配 —— 这正是「系统级通知不能被个人渠道接走」的落点

### 3.3 🔴 叠加，不是替换

`audience='user'` 时，**租户级实例是基线，永远发；个人实例是额外交付**。

不这么做的话：一旦有第一个人订阅，租户级渠道就会**静默停止**收到该告警——
管理员会以为告警坏了。叠加语义下不存在这个悬崖。

---

## 四、解析算法（单一实现，放 `alerts/store.py`）

```python
def resolve_instances(rule, *, tenant_id, initiator: str = "") -> list[AlertChannel]:
    """把「规则里的渠道类型列表」解析成「要发哪几个渠道实例」。

    唯一实现 —— 6 个调用点都走它，不允许各板块自行拼装。
    """
    out: list[AlertChannel] = []

    # ① 租户级基线（两种 audience 都有）
    for t in rule.channels:
        inst = _instance(tenant_id, owner="", type=t)
        if inst and inst.enabled:
            out.append(inst)

    # ② 系统级：到此为止，订阅一律不生效
    if rule.audience == "tenant":
        return _dedup(out)

    # ③ 受众 = 显式订阅 ∪ 发起人
    users = store.list_subscribers(tenant_id, rule)          # 显式订阅
    if initiator:
        users.add(initiator)                                 # 发起人自动种子

    for uid in users:
        for t in rule.channels:
            inst = _instance(tenant_id, owner=uid, type=t)
            if inst and inst.enabled:
                out.append(inst)
            else:
                _record_skipped(rule, uid, t)                # 写 AlertHistory，status='skipped'
    return _dedup(out)                                       # 按实例 id 去重
```

### 四条硬约束

1. **不回落**。用户级实例不存在/未启用 → **跳过并记 `skipped`**，**不回落**租户级。
   回落没有意义：租户级已经在 ① 无条件发过了，再发一次就是重复。
2. **去重按实例 id**，不按 type。同一个人配了两个 email 实例（业务上不该，但表允许）时各发各的。
3. **`skipped` 要落 `AlertHistory`**。否则「我配了渠道怎么没收到」无从排查——
   这是 `status` 字段的第三个取值（现有：`success` / `failed`）。
4. **解析失败绝不冒泡**。沿用现有口径（`drift.py` / `quality.py` / `_send_patrol_alert` 都是 try/except 吞掉），
   告警失败不影响业务收尾。
5. **个人 email 实例要借租户级的 SMTP 凭据**（P1 定的，见 §7.4）。合并规则是**白名单式的**：
   个人实例的 `config` 只覆盖 `to_addrs`，`smtp_host/smtp_port/username/password/from_addr`
   一律取租户级 email 实例 —— **不是** 两边 dict 整体 `{**a, **b}` 合并（那样个人实例里
   一个半填的 `smtp_host` 就能把可用的租户级配置顶掉）。租户级 email 实例不存在或未启用时，
   个人 email 实例记 `skipped`（走约束 1，不回落）。

---

## 五、影响面清单

### 5.1 必须改

| 位置 | 改动 |
|---|---|
| `models/alerts.py` | `AlertChannel` 换主键 + `owner_user_id`；`AlertRule` 加 `audience`；**新增 `AlertSubscription`**；删 `recipients` |
| **新 alembic 迁移** | 重建 `alert_channels`（存量 5 行搬迁）；`alert_rules` 加列删列；建 `alert_subscriptions` |
| `alerts/store.py` | `get_channel(type)` → `resolve_instances(rule, ...)`；`list_channels` / `update_channel` 改按实例 id；新增订阅 CRUD；解开 `_sync_email_from_config` 的强制覆盖 |
| `alerts/senders.py` | `send_alert_to_channels(channels, store, message)` → 入参改**实例列表** |
| `api/routes_alerts.py` | `/channels/{channel_type}` → `/channels/{channel_id}`；新增「我的渠道」作用域与订阅端点 |
| `alerts/trigger.py` | 传 `initiator=task.created_by` |
| `background.py`（成本 + 巡检） | 成本传 `audience`；巡检硬编码 `tenant`；配额改造见 §7 P3 |
| `crawl/runner.py` / `drift.py` / `quality.py` | 传 `audience`（渠道类型语法不变） |
| `frontend-extraction/src/views/SettingsAlerts.vue` | 渠道区拆「租户渠道 / 我的渠道」；规则表单加「告警范围」+ 去掉 recipients 输入 |

⚠️ `/channels/{channel_type}` → `/channels/{channel_id}` 是**破坏性 API 变更**，前后端必须同批上线。

### 5.2 明确不动

- crawl 三条链路的**渠道引用语法**（`channels: ["email"]`）保持不变
- `email_scheduler`（邀请/改密/日报）不并入 —— 事务性邮件，无「受众」概念
- DML 审批 SSE、进度 SSE 不并入
- 渠道**类型**集合不变（wecom / feishu / email / webhook / sms）

---

## 六、为什么删 `recipients`

它的语义是「**一套企业凭据 + 一份收件人名单**」，和订阅制的「**每人自己一套凭据 + 显式订阅**」
是**两个模型**。同时留着会出现**两个真相源**（渠道实例里的收件人 vs 规则里的 recipients，谁生效？）。

它现在是个空壳（库里全 `{}`、代码零引用），删掉零风险；留着反而会让后来的人以为它有用。
将来若真需要「企业统一凭据 + 按人分发」，那是独立特性，届时作为新字段加回来更清楚。

---

## 七、存量搬迁与分期

### 7.1 存量数据

| 数据 | 处理 |
|---|---|
| `alert_channels` 5 行（`default`） | 主键换新 `id`，`owner_user_id=''` 保持租户级 |
| `alert_rules` 4 条 | 加 `audience='user'`；删 `recipients`。**零订阅 ⇒ 行为不变**（见 §0） |
| `email` 渠道的 `_manual` 标记 | 保留；解开 `_sync_email_from_config` 强制覆盖，否则租户配了也被平台 SMTP 冲掉 |
| `settings.crawl_patrol_channels` | **拆开**（见 7.2） |

### 7.2 `crawl_patrol_channels` 拆分（决策 1）

现状：`config.py:263` 的逗号分隔字符串，**平台一份**。
`_send_patrol_alert(kind, tenant_id, message)`（`background.py:495`）虽然收了 `tenant_id`，
但只拿它写 history 行；**渠道列表对每个租户是同一份**。而 `_usage_patrol_once` 里
**配额巡检逐租户跑、磁盘巡检平台级跑一次**。

于是今天的真实行为是：`huggingbe` 的配额告警 → 落 `huggingbe` 的 history 行 →
**发到 `default` 管理员配的那批渠道**。

**拆开处理**：

| 巡检 | 归属 | 理由 |
|---|---|---|
| **配额** | **租户级** → 改走 `alert_rules` 里一条系统规则（`audience='tenant'`） | 配额是 per-tenant 的（各租户自己的日额度）。改走规则表后天然有 UI、天然租户级、天然不受订阅影响 |
| **磁盘** | **保留平台级**（`settings.crawl_patrol_channels` 不动） | 磁盘是**整台机器一块盘**，`_usage_patrol_once` 本就平台级跑一次。租户级化后同一块盘满了会给 N 个租户各发一遍，而修复动作只有一个（运维清盘）→ **N 倍噪声** |

> 配额改走规则表是自然收敛：`_send_patrol_alert` **早就在往 AlertHistory 写
> `rule_id='crawl_quota_warn'`** 了——虚拟规则的概念已经存在，只是渠道没走规则表。
>
> 代价：`huggingbe` 的配额告警在新方案下**没配就没渠道**（今天它在收 `default` 的）。
> 迁移时给所有活跃租户各建一条规则行（channels 取现平台值），**行为保持不变**。
>
> 🔴 **更正（2026-09-27，实施时发现）：上面两处把「符号 rule_id」当成了规则行的主键。**
> `crawl_quota_warn` 是 **16 字符**，而 `alert_rules.id` 是 `String(12)`
> （`models/alerts.py:50`）——**塞不进去**。两者是两个东西：
>
> - `rule_id`（`crawl_quota_warn` / `mcp_ext_quota_warn`）只写进 `alert_history.rule_id`
>   （那列已加宽到 64），并作为目标屏的 `target_id` 口径；**存量历史与既有用例都建在它上面**；
> - 规则行另有自己的 12 位**确定性** id：`_hash_id(f"patrol|{tenant}|{kind}|seed")`
>   —— 拌 tenant 是必须的（`alert_rules.id` 是**全库单列主键**），用字面 `seed` 而非时间戳
>   是为幂等（逐租户循环播种，同一秒里多个租户都在建）。
>
> 另外两处实施口径与原文不同，都是有意为之：
>
> 1. **外部工具用量（`mcp_quota`）一起改**（每租户两条规则行）；
> 2. **迁移改成惰性补种**，不写数据迁移：首次读规则列表 / 首次巡检时现建，`channels`
>    取当时的平台串 ⇒ 存量租户行为不变。**判据是「逐条存在性」**（与
>    `_ensure_default_templates` 的「整表为空」**刻意相反**）：这条行不是「预设」而是
>    **巡检的渠道容器**，没了不是「少一个可选项」而是该租户的配额预警**静默失声**。
>    想关掉请用 `enabled`（**会被尊重**：行停用 ⇒ 跳过该租户） —— 见
>    `tests/test_patrol_rule_seeded.py`。

### 7.3 分期

| 期 | 内容 | 可独立上线 |
|---|---|---|
| **P0** | 修主键（迁移 + store/API 改按实例 id）——**不修的话 `huggingbe` 现在打开告警设置就是 500** | ✅ |
| **P1** | 渠道实例加 `owner_user_id` + 「我的渠道」API / UI —— **已落地，见 §7.4；单独上线是惰性的** | ⚠️ |
| **P2** | `alert_subscriptions` + `audience` + 解析算法 + 发起人种子 | ✅ |
| **P3** | 巡检改造（配额进规则表 / 磁盘保平台）+ 删 `recipients` | ✅ |

**P0 建议立刻做**：它是现存故障，且拖得越久存量渠道行越多、迁移越麻烦。

### 7.4 P1 实施记录（已落地）

**⚠️ P1 单独上线是「惰性」的**：用户能配个人渠道，但**没有任何告警会发给它** ——
送达要等 P2 的 `resolve_instances` + 订阅表。P1 的价值是**把作用域落到数据层**（P2 的前提），
以及让「我的渠道」这一栏先能被真实用户看到、配起来。**P1 + P2 是意义完整的一批**。

| 决策 | 取法 | 理由 |
|---|---|---|
| 用户级可配的类型 | **全部 5 种**，与租户级同一套卡面 | 不加第二份类型白名单（新白名单 = 新的事实源，必然漂移）；风险由 P2 的订阅闸把住 |
| `/my-channels` 权限 | **不设角色门槛**（任何登录用户） | 作用域被 `owner_user_id` 钉死成请求者自己，改不到别人；这是「租户自服务」定位的落点 |
| 租户级 `/channels` 权限 | **原样不动**（读无反槛 / 写 admin） | P1 不顺手改既有行为 |
| 前端怎么分栏 | 同一张 `.model-card` 渲染两栏，标题下小字说明作用域 | 两栏形状一致，用户不需要学两套 |

**三条实现要点**：

1. **store 缓存键从 `type` 改成 `(owner_user_id, type)`** —— 引入个人渠道后同一 type 在每个作用域
   各有一份实例，裸 `type` 必然互相覆盖。公开接口维持 `list_channels()/get_channel(t)/update_channel(t, d)`
   （owner 默认空串），所以 senders / readiness / 既有路由**零改动**。
2. **个人 email 实例只填「收件人」**：SMTP 服务器是租户基础设施，让每个用户各配一份是错的。
   P2 发送时的合并规则 = **个人实例只覆盖 `to_addrs`，其余字段一律取租户级 email 实例**。
   前端同步：个人邮件表单只渲染 `to_addrs`，「测试连接」按钮也不给（无凭据直发必失败），
   后端 `POST /my-channels/email/test` 回一句「沿用租户级 SMTP，请去那边测」。
3. **`_current_user` 取不到用户名必须 400，绝不回落空串** —— 空串就是租户级，
   静默回落等于让普通用户把配置写进全租户渠道（唯一键会顶掉那一行）。

**顺带修掉的两个既有小坑**（都在 P1 触碰的那几行内）：

- 非管理员能看到租户级渠道卡、点开编辑器、保存 → 403 被 `catch(e){}` 吞掉（无任何反馈）。
  P1 把租户级卡片对非管理员设为只读（提示「需管理员权限」），并把保存失败改为显式提示。
- 🔴 **凭据往返被静默抹掉**（在 P1 之后单独一笔修掉，`routes_alerts.py`）：
  `GET /channels` 会把 `password/secret_key/secret` 从 config 里**摘掉**（不是掩码、**对所有角色都摘**），
  而前端是「读回来 → 编辑 → 原样 PUT 回」。于是管理员打开邮件卡片（config 里根本没有 password）、
  保存一次（哪怕只改「启用」开关）→ **SMTP 密码消失**；且保存时打了 `_manual=true`，
  之后 `_sync_email_from_config` 也不会再补回来。

  **修法（与 `crawl` 的凭据脱敏同口径）：读侧照旧摘，写侧把「没带」当「不改」。**
  新增 `_HIDDEN_CONFIG_KEYS` 常量 + `_preserve_hidden_credentials()`，在**两个 PUT 端点**上合并：
  缺失/空串/None → 从存量配置补回；带了非空新值 → 照写（不拦正常改密码）。
  合并放在**路由层**：API 边界是唯一同时知道「读了什么」和「写了什么」的地方，
  store 不该知道「哪些键会被读侧摘掉」。代价 = **没法把已配的密码清空**（清空与「没动」
  在表单上是同一个状态）—— 可以接受，真要清就删掉渠道重配。

  `/my-channels` 的读侧不摘任何键，所以那层合并**眼下是空转**，留着是为了让「读侧摘掉的键
  写侧不得当删除」成为**这条写路径的固有性质**，而不是依赖「读侧恰好没摘」这个当下事实。

---

### 7.5 P3 实施记录（已落地，2026-09-27）

**新模块 `src/octoever/alerts/patrol.py` = kind 表的唯一事实源**（纯数据 + `platform_patrol_channels()`
一个解析函数）。此前 kind→(符号 id, 名字) 有两份且**已经漂移**：`background.py` 有 3 支（含 `mcp_quota`），
路由侧只有 2 支。渠道串的解析也抄了两遍。

**关键设计点**（详见上方 §7.2 的更正块）：

- 播种行**惰性**建（`AlertStore.ensure_patrol_rule`），判据是**逐条存在性** ⇒ 删了会被补回；
  行停用 / 渠道被清空 ⇒ **跳过该租户**，⛔ 不回落平台串（回落正是本批要消灭的串台）。
- 建的三列是**故意非法的**（`trigger_type="patrol_quota"`、`conditions=[]`、`scope_type="patrol"`）：
  三重独立闸保证它**不会被 `check_and_trigger` 当成活规则**，它只是**渠道容器**。
- **写侧护栏在 `AlertStore._protect_patrol_fields`**（按库里那行的 `trigger_type` 判定）：
  前端向导会把整份 body 发上来（`body.trigger_type = c.type || 'task_status'` + `_normConds` 凭空造条件），
  用户「打开→保存」一次就能把巡检行**变成一条真的「任务失败就发」规则**。护栏**静默保留**这 6 个字段，
  其余（名称/渠道/启停/受众）照常可改 —— 用户改渠道是合法操作，400 会让「可改」变成假的。
- `GET /rules` 开头播种两支租户级 kind ⇒ 租户一打开规则列表就看得见（**可见**）。
  ⛔ 别把播种塞进 `store.list_rules`：发送侧 `trigger.py` 每次任务状态变化都会调它。
- 路由侧 `_rule_targets` **排除**巡检行（`trigger_type in PATROL_TRIGGER_TYPES`），
  巡检的呈现由 `_patrol_targets` **唯一负责**，否则同名两条。
- 顺带修 `create_rule` 的 id 不拌 `tenant_id`（`alert_rules.id` 是**全库单列主键**，
  两个租户同一秒建同名规则会撞主键）。只影响将来新建的 id，无迁移。

**运维口径变化**：`CRAWL_PATROL_CHANNELS` 从此**只管磁盘巡检 + 只作为新租户规则行的播种初值**；
改它**不会**改已播种行的渠道（那些要在界面上逐租户改）。

**只登记、本批不做**：

1. **`_normConds` 对普通规则仍会凭空造条件**（`AlertsView.vue`）。本批只堵住了系统规则那一支：
   没有条件就**不** push 一条 `{type:'task_status',status:'failed'}`。**普通规则那条没改** —— 因为
   那段 push 同时兼着「把 legacy 扁平 `trigger_config` 形状投影成条件数组」的活儿，
   全局改掉会让**存量规则**打不开编辑器（超出本批范围）。⚠️ 结果是既有 bug 仍在：
   任何**无条件的普通规则**（如纯 `resource` 规则）**打开 + 保存一次就会被改写成一条
   「任务失败 占比 > 0%」规则**。要修得让「投影」与「补默认」分开，属单独一批。
2. 磁盘巡检**不**租户级化（整机一块盘，N 倍噪声，见 §7.2 表述）。
3. `CRAWL_PATROL_CHANNELS` 里若写了 5 类之外的 type（如 `dingtalk`），会**原样**进规则行：
   `deliver_alert` 解析不到实例（今天也一样发不出去），而规则编辑器里看不见它、保存时会掉。
   **不静默过滤**（静默丢配置比留着更坏），只登记。
4. 历史行的 `rule_id` 仍是**符号 id**（不改成规则行的 12 位 id）：存量历史 + 既有用例 +
   目标屏的 `target_id`（`"quota"`/`"disk"`）都建在它上面，改它要回填历史。
5. 规则列表的**类型筛选器**不加这两个新类型 ⇒ 巡检规则在「全部/启用」下可见，但按类型筛不出来。
6. `_send_patrol_alert` 的消息标题对 mcp 那一支仍写「【爬虫外部工具用量预警】」（既有措辞瑕疵）。
7. 平台串**不再**是「配额渠道的唯一真相」，界面上没有任何地方配它，**不新开设置项**
   （渠道在规则屏逐租户改）。

---

## 八、风险与未决

- **P0 的迁移是重建表**。存量只有 5 行且 `tenant_id` 单一，风险极低；但仍要走「建新表 → 搬 → 改引用」而非原地 `ALTER`（MySQL 改主键需重建）。
- **`huggingbe` 目前 0 规则 0 渠道**——P0 的 500 一修，它会**首次**生成 5 行默认渠道（全 `enabled=0`）。这是预期内的，不是 bug。
- **`skipped` 是新 `status` 取值**，前端 `AlertHistoryToggle.vue` 的历史列表要能渲染（否则显示空白）。
- **未决**：`audience='user'` 的**存量 4 条规则**，是否保持 `'user'`？
  按 §0 的论证，零订阅 ⇒ 行为不变，所以**建议直接填 `'user'`**，不特殊处理。若要绝对保守，填 `'tenant'` 也行，代价是这 4 条永远不能被订阅接管，得手动改。

---

## 九、实施顺序建议

P0 独立提交（纯 bug fix，与本次设计解耦）→ 设计确认后 P1 → P2 → P3。
P1/P2 有前后端联动，各自整体提交并打 tag。
