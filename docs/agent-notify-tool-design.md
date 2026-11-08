# 对话内推送工具（`send_notification`）设计稿

> 状态：**✅ P1 + P3 已实现（未提交）**（2026-11-08 拍板后同批落地；实现偏差见 §十三）
> 目标：在「智能调度」对话里说一句「把这份 Excel 发我邮箱」就能真的发出去。
> 范围：**本空间内的用户名或本平台注册邮箱**（平台外地址不做）· 附件**只在邮件腿** · 跨人才审批。

---

## 一、为什么不是"每个渠道写一个工具"

推送这件事在平台上**已经有整套执行器**，告警链路一直在用：

| 已有资产 | 位置 | 说明 |
|---|---|---|
| 5 个发送器 | `alerts/senders.py:22-40`（分发表）、`:203`（email） | `wecom / feishu / email / webhook / sms` |
| 渠道实例表 | `alert_channels`（`models/alerts.py:19`） | 每空间 × 每用户 × 每类型一份，自带配置 |
| 受众解析 | `AlertStore.resolve_instances`（`alerts/store.py:634`） | 「发给谁」的**唯一实现** |
| 逐条结果 | `send_alert_to_channels`（`alerts/senders.py`） | 每条 = 成功/失败 + 原因 |
| 站内铃铛 | `alerts/inbox.py` | 报告送达已经在用（`report/delivery.py:122`） |

⇒ 新增的东西只有三样：**一个工具壳**、**一条附件腿**、**一套收件人闸**。
企业微信 / 飞书 / 短信 / Webhook **不新增代码**，它们缺的是「渠道被启用」。

---

## 二、工具契约

```python
ToolSpec(
    name="send_notification",
    description="把一条消息推给指定的人……",   # 只写"什么时候该用我"
    input_schema={
        "text":          {"type": "string", "description": "正文（纯文本，≤2000 字）"},
        "to":            {"type": "array", "items": {"type": "string"},
                          "description": "收件人用户名；不填 = 发给自己"},
        "title":         {"type": "string", "description": "邮件主题；不填由正文首行截取"},
        "attachment_id": {"type": "string", "description": "本次会话里已有的文件 id（只走邮件腿）"},
    },
    readonly=False,          # 写工具
    needs_approval=True,     # 🔴 装配的第二把钥匙，必须为 True（见 §五）
    write_op="notify",       # 必须 ∈ WRITE_OPS
    replayable=False,        # 🔴 重发一条 = 收件人收到两遍
)
```

### 为什么 `attachment_id` 而不是"路径/文件名"

`AgentAttachmentStore(tenant, user, conversation)`（`agent/attachments.py:444`）
**三个维度缺一不可**，且空值 fail-closed。工具只能读写**当前用户 + 当前会话**桶里的
文件 ⇒ 天然挡住「拿别人的文件外发」。`id` 随机不可猜，但**随机不是权限**——
查不到就回 404 语义，不做"存在但不是你的"这种可探针的区分（照
`routes_reports.py::deliver_report_now` 的判例）。

---

## 三、收件人解析（本批的唯一合法形状）

| 输入 | 处理 | 备注 |
|---|---|---|
| 不填 / `["@self"]` | 当前用户 | 默认路径，最常用 |
| 本空间用户名 | 查 `UserStore`；`tenant_ids` 不含本空间 ⇒ **拒绝并说明** | 与 `report/scheduler.py::_creator_available` 同一条判据 |
| 邮箱地址 | **反查到本平台注册用户才发**（仍过本空间闸）；查无此邮箱 ⇒ 整次拒绝并说明 | 见 §九 R2；2026-11-08 用户确认「内部注册邮箱也要能发」 |
| 不存在的用户名 | 逐个回「查无此人」，其余照发 | 一个人失败不拖累别人 |

**每个收件人的两条腿**（照 `report/delivery.py::deliver` 的成熟语义）：

1. 一律写站内通知（`NotificationInbox`，`dedupe_key` 由 调用 id + 收件人 组成）；
2. 该用户**填了邮箱** ⇒ 再走渠道发信；没填 ⇒ 只站内，`channel="inbox"`。

> 🔴 实测前提：`cq` 这个账号在库里 **没有邮箱**（`users.email` 空）。
> 不先补上，所谓「发我邮箱」只会落成一条站内通知，而且**必须如实回报**成
> `channel="inbox"`、`reason="该用户没填邮箱"`，⛔ 不能显示"已发送"。

---

## 四、渠道解析与附件

### 4.1 渠道

> 🔴 **实现时改道（见 §十三）**：**邮件腿不走 `resolve_instances`**，走
> `EmailScheduler.send_single`（报告送达用的那条，支持附件、有 `.env` 兜底）。
> 原因：实测本部署**所有个人邮件渠道都是 `enabled=0` + 空配置**，而告警的
> `_send_email` **只读 `channel.config`、没有 `.env` 兜底** ⇒ 按原设计会恒回
> 「SMTP 未配置」。非邮件渠道（企微/飞书/webhook/短信）仍照下面走个人实例。

```python
instances, notices = AlertStore.resolve_instances(
    channels,                     # 非邮件渠道；个人实例 semantic
    audience="user",
    owner_user_id=收件人,          # 🔴 非空 = 个人规则语义：收件人恒为本人
)
entries = await send_alert_to_channels(instances, text)
```

- 模型**不应该**被迫知道渠道名 ⇒ `channels` 可省略，服务端按「该收件人已启用且配好的实例」解析。
- 解析不出任何实例 ⇒ 如实回「该用户没有可用的推送渠道」，⛔ 不静默成功。
- ⚠️ `audience` / `initiator` 在 `owner_user_id` 非空时**同时失效**（store.py:651 的
  成文语义）。要发给"空间全体"是另一件事，本批**不做**。

### 4.2 附件只有邮件腿

- `attachments/senders.py::_send_email` 目前**只构造纯文本**（`MIMEText`）。
- 改法：加 `attachments: list[tuple[str, bytes]] | None = None` 形参，`None` ⇒ **现状逐字节不变**
  （守 `test_*` 的既有断言）；有附件时改 `MIMEMultipart("mixed")`，**照抄**
  `email_scheduler.py:257-269` 的 RFC 2231 文件名编码。
- 企微 / 飞书 / Webhook / 短信：**不支持附件** ⇒ 若用户只启用了这些渠道而要求带附件，
  回「附件只能走邮件，该用户没配邮件渠道；文件仍在会话「文件」里可下载」。
- 附件来源只认 `attachment_id`，走 `AgentAttachmentStore.find()` + `path_of()`；
  大小上限沿用 `report/delivery.py` 的口径，**超限不带并在结果里说明**。

---

## 五、审批：本仓的闸门是**按工具**的，要先扩成「工具 + 入参」

用户拍板：**发给别人要审批，发给自己不审批**。

但今天的实现是静态的：

```python
# loop.py:3299
def _needs_approval(specs, tc) -> bool:
    spec = find(specs, tc.name)
    return bool(spec is not None and spec.needs_approval)   # ← 只看工具，不看 args
```

并且装配是**两把钥匙**（`tools.py:5005/5023`）：`needs_approval=True` **且**
`write_op ∈ WRITE_OPS`，否则 `space_toggleable` 根本不装它。
⛔ 所以不能"自发时把 needs_approval 设 False"——那会让工具**整个装不上**。

**最小改法（本稿推荐）**：给 `ToolSpec` 加一个可选谓词

```python
approval_if: Callable[[dict, ToolCtx], bool] | None = None   # None = 沿用 needs_approval
# _needs_approval(specs, tc, ctx): spec.needs_approval and (pred is None or pred(args, ctx))
```

- 🔴 **签名必须带 `ctx`**（实现时的订正）：`ToolSpec` 是模块级单例，谓词拿不到
  当前用户 ⇒ 认不出「自己」就判不出「是不是别人」。谓词异常 ⇒ **fail-closed**（要审批）。
- `send_notification` 传 `approval_if=_notify_needs_approval`（`(args, ctx) -> bool`）。
- ⚠️ 谓词必须是**纯函数 + 零 I/O**：暂停判定要在**调用前**算完，⛔ 不许在里面查库
  （查库失败会把"要不要审批"变成不确定状态；调用前查 = `_needs_approval` 被调用时）。
  "是不是别人"只看 args 里有没有**非空且不等于自己**的 `to` ⇒ 猜不到就审批（fail-closed）。
- 🔴 影响面：`_needs_approval` 的两个调用点（真实链路 + 回放 `deny_approval` 分支，
  `loop.py:1973`）必须同改；回放里仍然一律拒绝 `needs_approval=True` 的调用（批 12 纪律）。
- 若不想动核心：退回"每次都要审批"，用户多点一下——**但那就不是用户要的形态**，列为备选。

---

## 六、配额与审计

| 项 | 做法 | 理由 |
|---|---|---|
| 每日配额 | 新键 `agent_notify_daily_limit`（默认 **50 条/空间**，缺键=默认值） | 防"一句就发"变成刷屏器；照爬虫日配额的形状 |
| 计数口径 | 计**成功送达的收件人数**（×渠道不算） | 与用户直觉一致：发了 3 个人算 3 条 |
| 超限 | 不调用任何发送器，回「今日推送已达上限 N 条」 | ⛔ 部分发送比拒绝更糟 |
| 审计 | `utils/audit_log.audit(操作人, "对话推送", "收件人→渠道→结果")` | 照 `deliver_report_now` 的判例：没有审计，「发给了谁」事后查不到 |
| 失败 | 不进审计就算失败？→ **进**，但与成功分开写 | 失败也要留痕 |

---

## 七、失败形态（每一条都必须如实回给模型与用户）

| 情形 | 回给模型的话 |
|---|---|
| 收件人不在本空间 | 「用户 `xxx` 不在本空间（或不存在），没有发给他」 |
| 收件人没填邮箱 | 「`xxx` 只收到站内通知（他没填邮箱）」 |
| 该用户没有任何可用渠道 | 「`xxx` 没有启用任何推送渠道，本次没有送达」 |
| 渠道发送失败 | 「`xxx` 的邮件没发出去：`<原因>`」 |
| 附件不是本次会话的 | 「这份文件不在本次会话里，不能作为附件外发」 |
| 附件但无邮件腿 | 「附件只能走邮件；`xxx` 没配邮件渠道，文件仍在会话「文件」里」 |
| 超配额 | 「今日推送已达上限（N 条）」 |

🔴 `channel` 三档（`email` / `inbox` / `inbox+email` / `none`）必须原样回给调用方
——2026-10-28 用户看过"已发送 1 位"却一封没收到，就是因为它被压成了一个 `ok`。

---

## 八、装配与三处同步（本仓的老坑）

加内置工具要**同时**改三处（`tools.py:5306` 的成文警告）：

1. `TOOL_REGISTRY`（`tools.py:4909`）
2. `MODULE_BUILTINS`（`tools.py:5293` 一带）——这个工具归 `agent` 模块
3. `tests/test_agent_tools.py::MODULE_BUILTINS` 那张表

外加：
- `WRITE_OPS` 加 `"notify"`；
- `TOOL_TIMEOUT_SETTING` 加一档（建议 30s：邮件带附件可能 10s/人）；
- 系统提示词里"内置 17 个"这类**计数**若在种子里，**绝不改种子**（客户资产）；运行时目录自动跟随。

---

## 九、风险

| # | 风险 | 触发 | 缓解 |
|---|---|---|---|
| R1 | 审批谓词改动 `_needs_approval` ⇒ 影响所有写工具 | 改核心判定 | 谓词默认 `None` ⇒ 行为逐字节不变；两个调用点同改；补用例钉"未传谓词时结果与今天一致" |
| R2 | **外部**邮箱仍不支持 | 用户想发给平台外的人（gmail 等） | 本平台**注册邮箱**已支持（`UserStore.get_by_email` 反查，仍过本空间闸）；平台外地址另做一期（域名白名单 + 配额 + 审计） |
| R3 | 提示词注入借用推送权限 | KB 文档进上下文 | 写工具一律 `needs_approval`；跨人必审批；收件人限本空间；配额 |
| R4 | 重放导致重复推送 | 暂停/恢复 | `replayable=False`；恢复时喂"结果未知"而不是重调 |
| R5 | 渠道配置与告警共用 ⇒ 改推送配额/启用态影响告警 | 共用 `alert_channels` | 启用态**只读**，工具不写渠道表 |
| R6 | 附件把私密文件发给别人 | 同空间内恶意指定 | 附件桶绑定 `(tenant, 当前用户, 当前会话)`；跨会话查不到 |

---

## 十、分批

| 批 | 内容 | 出口判据 |
|---|---|---|
| **P1** | 工具 + 收件人解析 + 站内 + 渠道解析 + 三档结果 + 审计 + 配额 | 对话里「总结一下发给我」⇒ 站内 + 邮件（配了才发），结果三档如实 |
| **P2** | 附件腿（`_send_email` 加 attachments） | 「这份 Excel 发我邮箱」⇒ 真的带附件 |
| **P3** | 审批谓词（跨人才暂停）——⚠️ 也可以并入 P1 | 发自己不等确认，发别人必暂停 |
| **P4（另一期）** | 裸邮箱 / 渠道启用引导面 | 不在本稿范围 |

> ⚠️ P3 若并入 P1，则 P1 必须同时改 `_needs_approval`。分开做的话 P1 先"每次都审批"，
> 用户体验与最终形态不同 —— 建议**合并**。

---

## 十一、判据（实现时同批写）

- pytest：收件人越权（别人空间）、无邮箱、无渠道、超配额、附件跨会话、`channel` 三档、
  `approval_if` 未传时 `_needs_approval` 与今天一致（回归钉）。**已落**：`tests/test_agent_notify.py` 19 条。
- 变异（`tests/test_agent_notify.py::MUTATIONS`，`scripts/mutate.py --only NT` 实测 **5/5 如期红**）：
  NT1 邮件失败仍记成「邮件」成功（模型照说谎）；NT2 去掉收件人的本空间校验；
  NT3 `replayable=True`（恢复后重复推送）；NT4 去掉日配额闸；NT5 审批谓词恒 False。
- 结构：`tests/test_agent_tools.py::MODULE_BUILTINS` 表 + 工具数断言已同步
  （`test_agent_api.py` 26→27、`test_agent_config_api.py` 25→26 / 24→25 / 28→29）。

---

## 十二、落地前你必须先做的两件事

1. **给 `cq` 填邮箱**（用户中心）——否则"发我邮箱"只会落成站内通知。
2. **启用要用的渠道**：`default` 空间里现在只有 email 是 `enabled=true`；
   企微/飞书那几条都是 `enabled=false`，工具做完了也发不出去。

---

## 十三、实现记录（2026-11-08 落地，未提交）

**落点**：

| 文件 | 内容 |
|---|---|
| `agent/registry.py` | `ToolSpec.approval_if: Callable[[dict, ToolCtx], bool] \| None`（默认 `None` ⇒ 与加字段之前逐字节相同） |
| `agent/loop.py` | `_needs_approval(specs, tc, ctx=None)` 读谓词；谓词异常 ⇒ **fail-closed**（要审批）；回放 `deny_approval` 分支**刻意不动** |
| `agent/tools.py` | `send_notification` 工具壳 + 收件人闸 + 三档 `channel` + 配额 + 附件；`WRITE_OPS` 增 `"notify"`；注册表与 `agent` 桶（排在 `file_export` **之前**，尾部顺序被 `test_agent_file_export.py` 钉死） |
| `config.py` | `agent_notify_daily_limit=50`（按**成功送达人数**计）· `agent_tool_notify_timeout=120.0`（10 人 × 10s 最坏 + 20s 余量） |
| `utils/agent_config_store.py` | `take_notify_quota(..., n)` → `_take_daily_quota` 支持一次占 N 个名额（**全有或全无**） |
| `settings_registry.py` | 两个新键进 `_HOT` + `_DESC`；**配额**进 `_WRITABLE`（成本旋钮），**外层超时只读**（部署常量，改小会静默掐断） |
| `tests/test_agent_notify.py` | 19 条判据 + 5 条变异 |

**与设计稿的四处分歧（均已在正文标注）**：

1. **邮件腿改走 `EmailScheduler.send_single`**，不走 `resolve_instances`。实测本部署所有
   个人邮件渠道都是 `enabled=0` + 空配置，而告警 `_send_email` **没有 `.env` 兜底**
   ⇒ 按原稿会恒回「SMTP 未配置」。`send_single` 已在报告送达里跑通，且原生支持附件。
2. **`approval_if` 签名带 `ctx`**：`ToolSpec` 是模块级单例，谓词拿不到当前用户就判不出「是不是别人」。
3. **配额口径 = 成功送达的收件人数**，调用前一次占 N 个名额；不足 ⇒ 整次不发。
   失败不退额（宁严不松，防「发一半」）。
4. **非邮件渠道只认该用户的个人实例**（`owner_user_id=收件人`），⛔ 不广播空间基线；
   没配任何渠道 ⇒ `channel="none"` 如实回报，不静默成功。
5. **收件人支持本平台注册邮箱**（2026-11-08 用户追加）：`to` 里含 `@` 的条目走
   `UserStore.get_by_email` **反查账号**，命中的仍过**本空间闸**，之后按用户名转发；
   查无此邮箱 ⇒ 整条记失败并说明。用户名与邮箱指向同一人 ⇒ 只发一次。
   ⛔ 平台外地址仍然拒绝（R2）；写成邮箱时审批谓词恒判「别人」⇒ 一定先确认
   （纯函数认不出邮箱归属，宁可多点一次）。

**同日补做的三处打磨**：

1. **审批卡说清「发给谁」**：`TaskCard.vue` 新增 `notifyTarget(d)`，审批暂停时那一行
   写「将发给：张三、李四（含附件）」；⛔ 只对 `send_notification` 渲染，别的工具
   返回 `''`（缺事实时宁可不说，也不谎报收件人）。结构检查 + 变异 M12 已钉。
2. **邮箱反查大小写不敏感**：`UserStore.get_by_email` 改 `func.lower(email) == want`；
   否则「Bob@X.com」查不到「bob@x.com」，症状是"这个邮箱没注册过"。
3. **每日配额可写**：`agent_notify_daily_limit` 进 `_WRITABLE`（成本旋钮，与子智能体
   配额同档）；**外层超时 `agent_tool_notify_timeout` 刻意只读**——它要盖住 10 人 × 10s
   的最坏情况，改小会让工具被外层掐断、用户只看到半截结果。

**仍需人工做**（见 §十二）：给 `cq` 填邮箱、启用企微/飞书渠道；`.py` 改完**请重启
:8000** 才生效。界面侧行为（审批卡「将发给」那一行、工具结果在对话里的呈现）
**未目验**，已登记 `docs/pending-browser-verification.md` 第 463 条。
