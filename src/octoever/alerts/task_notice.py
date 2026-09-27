"""智能调度任务到了要告诉用户的时刻 → 告知**发起人本人**。

## 🔴 本函数有**两份产出**，判据完全不同（本模块最该先读的一段）

| # | 产出 | 判据 | 失败方向 |
|---|---|---|---|
| ① | **站内收件箱行**（`alerts/inbox.py`） | **永远写** —— 不判在场、不看渠道配置 | 吞掉 + warning |
| ② | **站外推送**（企微/飞书/邮件/Webhook/短信） | `_stale(last_viewed_at)` ⇒ **不在场**才推 | 吞掉 + warning |

⚠️ ①② 的**顺序是一条硬不变式**：① 必须在 `deliver_task_notice` 的**第一句**、
在**任何** `return` **之前**。谁把 ① 挪到 `_stale` 判定后面，就得到
「用户正看着屏幕时任务完成 ⇒ 铃铛里没有那条」—— 一个静默的、只在特定时机出现的缺口。
（用例 `test_completed_writes_an_inbox_row_even_when_present` 钉着。）

⚠️ 代价如实登记：本函数**一个名字干两件事**。缓解是上面那张表 + 函数体两段一眼可分。

## 🔴 为什么这一半住在 `alerts/` 而不是 `agent/`

因为它是**投递策略**（选渠道、判在场、写历史），而 `agent/` 被 AST 白名单闸门
禁止 import `alerts`（见 `agent/notifier.py` 的 docstring）。两边的分工是：
`agent/` 负责**什么时候算终局**并把信封递出来，这里负责**要不要推、推给谁、怎么推**。

## 🔴 判据：落库的「在场」时间戳（`last_viewed_at`）

用户拍板的判据是「**连接还在不在**」。实测本仓**没有**这个载体：uvicorn 的 `send()`
遇到断连是**静默 `return`**、断连也**不取消**任务 ⇒ SSE 生成器永远不知道自己
已被抛下（`docs/agent-cockpit-stage2-design.md` §1.1 逐行核过）。
⇒ 「用户在不在场」必须由**客户端主动落库**（对话屏 15s 心跳，
`POST /agent/tasks/{id}/viewed`）。本模块只是那个事实的**读方**。

⚠️ **失败方向朝「推」，不朝「静默不推」**：判不出来的（`NULL` = 从没看过、
时间戳解析不了、窗口配置读不到）一律当成**不在场**。代价是多推一条，
而反向的代价是「用户其实早就走了，却在屏幕前等一个永远不会自己出现的答案」
—— 那才是本设计最坏的失效形态（见 §9 里那条如实交代）。

## 🔴 收件人**只有发起人本人**（用户拍板，代价已登记）

走 `deliver_alert(..., owner_user_id=<发起人>)` ⇒ **个人规则**分支：
① 租户级基线、② 订阅者 ∪ 发起人两段**整体跳过**，只发他本人的个人渠道。

**代价必须说清**：他**没配过个人渠道** ⇒ 只留一条 `status='failed'` 的历史行、
**实际收不到**。这是**有意选择**（不打扰别人 > 保证送达），
⛔ **不要偷偷加租户级回落** —— 回落 = 「某人的任务完成」进租户群，与本决定相反。

⇒ **诊断入口（别处不用再猜）**：用户说「配了渠道却没收到」时，只有三种可能，
按这个顺序看（`[通知]` 前缀的日志在 :8000 那条进程的 stdout）：
1. **`…发起人还在场，不推送`** —— 他当时正开着那条任务的对话屏（心跳 15s / 窗口 60s）
   ⇒ **设计如此**。让他在另一个页面等，或直接关掉标签页再看。
2. **什么都**没有** —— 任务没进终局（还在 `waiting_event`），或进程没重启到这份代码。
3. **`…投递失败`／历史屏里那条红行** —— 走到了投递，卡在渠道上。钉子有三颗：
   ① 用户在用户中心**启用了哪些**个人渠道（`_targets` 只送这些，一档都没启用时
   回落成一条「未配置或未启用」的记录）；② 个人**邮件**还额外要求**租户级邮件渠道
   也是启用的**（`store::_personal_instance`）；③ 渠道配置本身（SMTP/webhook 地址）。
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from .inbox import InboxItem, NotificationInbox, dedupe_key_of
from .senders import deliver_alert
from .store import get_alert_store

if TYPE_CHECKING:
    from ..agent.notifier import TaskNotice

logger = logging.getLogger(__name__)

#: 历史行上的 `rule_id` —— 这一条**不是** `alert_rules` 表里的规则
#: （本批刻意不走规则引擎，见 `docs/agent-await-event-design.md` §6.6），
#: 而 `alert_history.rule_id` 是 `String(64)` 的自由列 ⇒ 用一个可读的固定串，
#: 让「我为什么收到这条」在告警历史里一眼可查。
_NOTE_RULE_ID = "agent_task_done"

#: **平台支持的渠道全集**（`store.py::_ensure_default_channels` 的 `name_map` 与
#: `senders.py::send_alert` 的 sender 表都恰好是这 5 档）。
#: 它**不是**投递清单 —— 投递清单是 `_targets()` 算出来的子集。
_CHANNELS = ["wecom", "feishu", "email", "webhook", "sms"]

#: 会**站外推送**的档。🔴 `waiting_human` **不在**里面 —— 它只出站内行
#: （「要你点头」这件事在手机推送里既说不清也点不了，点进来还得切屏）。
#: ⛔ 要加它 = 一次**用户可见的行为变更**，必须显式拍板（改这一行就够了），
#: 而且**必须同时**改 `_message`（见它 docstring 里那个 `done` 陷阱）。
_PUSH_STATUSES = frozenset({"completed", "failed"})


def _targets(store, owner_user_id: str) -> list[str]:
    """推给**这个用户亲手启用过的**个人渠道；一个都没有 ⇒ 只留一档去留记录。

    🔴 第一版是写死 `["email","wecom"]` 的常量，理由**是错的**：注释说「`webhook` 不在
    渠道表里」—— 它**在**，用户中心里能启用的个人渠道有 5 档。于是「只启用了**飞书**」
    这种完全正常的配置会变成**一个渠道都不走**，用户那边看到的就是「配了也收不到」
    （本模块最该避免的**静默失声**，也正是用户 2026-09-28 报的那个症状）。

    读的是**缓存里的实例**（`get_channel` 只查 `_channels`，⛔ 不走 `list_channels`
    —— 那条路会给缺的类型**建默认行**，通知路径不该有写副作用）。

    ⚠️ 过滤 `enabled` 是在**本地**再做一次，与 `store._personal_instance` 的判据同口径。
    两道都要有：这里决定「试哪几个」，那边决定「这个实例到底能不能用」
    （email 还额外要求租户级邮件渠道也是启用的）。

    ⛔ 一个都没启用时**不许**把全集丢进去「让 store 自己筛」：`resolve_instances`
    会为**每一档**留一条 `failed` 历史行 ⇒ 每个没配渠道的人**每条任务刷 5 条红行**，
    把真正发出去的那条淹掉。给一档就够：那一条的文案正是
    「你的个人渠道「x」未配置或未启用，本条告警**没有发出去**」= 排查线索本身。
    """
    def _on(ch_type: str) -> bool:
        ch = store.get_channel(ch_type, owner_user_id)
        return bool(ch) and bool(ch.enabled)

    enabled = [t for t in _CHANNELS if _on(t)]
    # 一个都没有 ⇒ 给**第一档**（与 `store._ensure_default_channels` 的顺序同源）：
    # 哪一档是任意的，重要的是**一条**记录而不是零条。
    return enabled or [_CHANNELS[0]]

#: 慢半（真发出去）那些 task 的**强引用**。
#: 🔴 裸 `asyncio.create_task` 的返回值可被 GC 回收 ⇒ **告警静默不发**。
#: 本仓既有教训同款：`crawl/runner.py::_INFLIGHT`、`agent/runner.py::_HEARTBEATS`。
_INFLIGHT: set[asyncio.Task] = set()


def _stale(last_viewed_at) -> bool:
    """「用户已经不在场了吗」。判不了 ⇒ **True**（朝推的方向失败，见模块 docstring）。"""
    if last_viewed_at is None:
        # 🔴 `NULL` = **从没看过**（API 发起 / 没来得及打第一次心跳 / 早期行）。
        # 这一档最容易被写反成「刚看过」—— 那正是「静默失声」那一档。
        return True
    try:
        from ..agent import task_store

        if isinstance(last_viewed_at, str):
            from datetime import datetime

            last_viewed_at = datetime.fromisoformat(last_viewed_at)
        window = float(getattr(task_store.settings, "agent_presence_window_s", 60))
        return (task_store.now() - last_viewed_at).total_seconds() >= window
    except Exception as e:  # noqa: BLE001 —— 见模块 docstring：判不了就推
        logger.warning(f"[通知] 判定在场失败（按不在场处理）：{e}")
        return True


def _message(notice) -> str:
    """**站外推送**的正文（企微卡片/邮件体）。**只陈述事实**，与 `loop._note_awaited`
    给模型的那段无关（那是给模型看的，这是给人看的）。

    🔴 **陷阱**：下面那句 `done = notice.status == "completed"` 是二元的 ——
    一封 `waiting_human` 信封若走到这里，正文会渲染成「❌ 智能调度任务失败」
    （既不是「需要确认」，也不是真的失败）。今天由 `_PUSH_STATUSES` 的早返回挡着，
    ⛔ **将来谁往里加 `waiting_human`，必须同时把这个二元判断改掉**。
    """
    done = notice.status == "completed"
    head = "✅ 智能调度任务已完成" if done else "❌ 智能调度任务失败"
    lines = [f"{head}：{notice.question[:80]}"]
    if done and (notice.answer or "").strip():
        lines.append(f"结果摘要：{notice.answer.strip()[:200]}")
    if not done:
        lines.append("任务没有跑完，可以进「智能调度」看详情或重新提问。")
    lines.append(f"（发起人：{notice.username}）")
    return "\n".join(lines)


def _inbox_text(notice) -> tuple[str, str]:
    """**站内行**的 `(title, body)`。与 `_message` **刻意分开**：两者受众不同。

    🔴 站内这一份**没有渠道长度限制**，也不必替用户复述答案 —— 他点开就能看见
    完整结果，正文再抄 200 字反而是噪声。⛔ 别把 `_message` 的产物直接拿来用：
    那会同时把「（发起人：xxx）」这种写给别人的抬头塞进**他自己**的收件箱。

    ⚠️ `waiting_human` 的正文**不提工具名与入参**：那是「一个高危操作在等你确认」，
    要看到底是什么操作得去任务屏（那里有待决卡片）。理由见设计稿 §7.5 ——
    把入参塞进信封就得往控制信号里加展示文本，那是错的载体。
    """
    q = (notice.question or "").strip()[:60]
    if notice.status == "waiting_human":
        return (f"⏳ 需要你确认：{q}",
                "有一个高危操作停在闸门上等你点头，批准后会从断点继续。")
    if notice.status == "completed":
        summary = (notice.answer or "").strip()[:200]
        return (f"✅ 任务已完成：{q}", summary or "这次没有生成正文，点开看详情。")
    return (f"❌ 任务失败：{q}", "任务没有跑完，可以进「智能调度」看详情或重新提问。")


async def _write_inbox(notice) -> None:
    """**产出 ①**：往站内收件箱写一行。**永远写、绝不判在场、永不抛**。

    🔴 它只收 `notice` 一个参数，而 `InboxItem` 结构上**没有**在场字段
    （见 `alerts/inbox.py`）⇒ 在这个函数里判在场**在类型上做不到**，
    而不是「靠一句注释劝阻」。这是本批中心不变式的落法。

    ⚠️ 写入走 `asyncio.to_thread` 但**同步等它完成**（不是 `create_task`）：
    换来「终局一落，铃铛立刻能看见」这条可写进用例的保证。用 fire-and-forget 的话，
    进程在那一瞬间被关就丢行 —— 而丢的是**唯一不依赖用户配置**的通道。
    慢的那一半（网络投递）才在 `_send` 里脱离调用栈。
    """
    try:
        title, body = _inbox_text(notice)
        box = NotificationInbox(notice.tenant_id, notice.username)
        item = InboxItem(
            tenant_id=notice.tenant_id,
            owner=notice.username,
            kind=notice.status,
            task_id=notice.task_id,
            title=title,
            body=body,
            ref_id=notice.ref or "",
            dedupe_key=dedupe_key_of(notice.status, notice.task_id, notice.ref or ""),
        )
        await asyncio.to_thread(box.add, item)
    except Exception as e:  # noqa: BLE001 —— 支线绝不带崩主线（见模块 docstring）
        logger.warning(f"[通知] 写站内收件箱失败（任务 {notice.task_id}）：{e}")


async def deliver_task_notice(notice: TaskNotice) -> None:
    """`agent.notifier.set_notifier` 挂上来的那一个实现。**由 notifier 逐个 await**。

    ## 🔴 两段产出 + 一段只有第二段才在调用栈上

    1. **站内行**（`_write_inbox`）—— 永远写、当场 `await` 完。**必须是第一句。**
    2. **站外判定**（在场窗口）—— 很快，当场做完：不在场才往下走。
    3. **真投递** —— `deliver_alert` 自带 `timeout=15` × `retries=3`
       ⇒ **最坏 ~45 秒**。⛔ 绝不能让这 45 秒挂在终局那条路上（用户的答案与
       `finish` 都已经落了，但 SSE 的 `done` 帧还压在这里 ⇒ 界面要多转 45 秒）。

    ⇒ 第三段 `create_task` 出去并**持强引用**（见 `_INFLIGHT`）。
    ⚠️ 于是「推送发出去了吗」与「任务终局」在时序上解耦 —— 这是有意的，
    代价是进程若在那一瞬间被关掉，这条推送会丢（历史行也不会有）。
    可接受：告警是旁路，本仓对它的既有立场就是「炸了不能影响主流程」。
    ⚠️ 但**站内行没有这个代价**（它当场 await 完）—— 别把两段的时序保证混为一谈。
    """
    # ① 站内：**第一句，任何 return 之前**（见模块 docstring 那条硬不变式）。
    await _write_inbox(notice)

    # ②③ 站外：只给 `_PUSH_STATUSES` 那几档。
    if notice.status not in _PUSH_STATUSES:
        # `waiting_human` 走到这里 ⇒ 只有站内行，这是**设计如此**。
        # 🔴 留一条 info：否则「收件箱有、手机没有」会被读成投递出故障。
        logger.info(f"[通知] 任务 {notice.task_id} 的 {notice.status} 档只出站内行（不推送）")
        return

    if not _stale(notice.last_viewed_at):
        # 🆕 用户还在看 ⇒ **不推**。这一条是本设计「不打扰」那一半的全部实现。
        # ⚠️⚠️ **它只管站外的②③** —— 站内行在上面的 `_write_inbox` 里已经写完了。
        # 把它挪到函数最上面 = 站内行也被在场判据吃掉（见模块 docstring）。
        #
        # 🔴 这里是 **info 不是 debug**（第一版写成了 debug，代价当场就付了）：
        # 「配了渠道却没收到」的第一大原因是**这条判定为真**，而 debug 级在默认配置下
        # 一个字都不打 ⇒ 「不推」与「压根没接线」在日志上**长得一模一样**，
        # 现场只剩猜。本地没有 `--reload`、日志只有一条 stdout，看得见比安静值钱。
        logger.info(f"[通知] 任务 {notice.task_id} 的发起人还在场（"
                    f"last_viewed_at={notice.last_viewed_at}），不推送")
        return

    task = asyncio.create_task(_send(notice))
    _INFLIGHT.add(task)
    task.add_done_callback(_INFLIGHT.discard)


async def _send(notice: TaskNotice) -> None:
    """真投递（慢半）。**内部吞掉一切异常** —— 见 `deliver_task_notice`。"""
    try:
        store = get_alert_store(notice.tenant_id)
        entries = await deliver_alert(
            store, _targets(store, notice.username), _message(notice),
            # 🔴 `owner_user_id` 非空 ⇒ **个人规则**分支：只发他本人的个人渠道。
            # ⛔ 别传 `audience` / `initiator` 来"补一份"（那两个参数在个人分支里
            # 会被整体忽略，传了只会让人以为这里有第二条路）。见模块 docstring。
            owner_user_id=notice.username,
            # ⚠️ `target_type` 只有 `rule|source|cost_model`（`models/alerts.py:121`
            # 明文拒绝 `task`）⇒ **别加 `task` 档**，用发起人种子代替。
            target_type="rule", target_id=_NOTE_RULE_ID,
        )
    except Exception as e:  # noqa: BLE001 —— 见 docstring
        logger.warning(f"[通知] 任务 {notice.task_id} 的完成提醒投递失败：{e}")
        return

    for entry in entries:
        try:
            # 🔴 `deliver_alert` **不落库**：元数据由调用方盖完再 `add_history`
            # （与 `trigger.py` 逐字同款）。
            entry.rule_id = _NOTE_RULE_ID
            entry.rule_name = "智能调度任务完成提醒"
            entry.task_id = notice.task_id
            entry.task_name = notice.question[:200]
            store.add_history(entry)
        except Exception as e:  # noqa: BLE001 —— 写历史失败不该影响已经发出去的
            logger.warning(f"[通知] 写告警历史失败（任务 {notice.task_id}）：{e}")
    logger.info(f"[通知] 任务 {notice.task_id} 的完成提醒已投递："
                f"{[(e.channel, e.status) for e in entries]}")


async def drain_task_notices(timeout: float = 30.0) -> int:
    """优雅停机：等在途的完成提醒发完（最长 `timeout` 秒）。返回未发完的条数。

    ⚠️ 与 `crawl/runner.py::drain_inflight_runs` 同一个形状、同一个理由：
    那些 task 是 `create_task` 出来的，进程一关就没了 —— 排干让「刚好在这一刻
    完成的任务」也有机会把通知发出去。超时未完成的不取消（它们是纯网络等待，
    取消只会让对端收到一个半截请求），如实返回条数。
    """
    pending = [t for t in _INFLIGHT if not t.done()]
    if not pending:
        return 0
    logger.info(f"[通知] 优雅停机：等待 {len(pending)} 条完成提醒发出（最长 {timeout}s）…")
    _, not_done = await asyncio.wait(pending, timeout=timeout)
    if not_done:
        logger.warning(f"[通知] 优雅停机超时：{len(not_done)} 条完成提醒未发完")
    return len(not_done)
