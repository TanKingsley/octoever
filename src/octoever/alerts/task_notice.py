"""智能调度任务到了要告诉用户的时刻 → 告知**发起人本人**。

## 🔴 两个通道**同源**：同一道闸、同一个在场判据（本模块最该先读的一段）

| # | 产出 | 判据 | 失败方向 |
|---|---|---|---|
| ① | **站内收件箱行**（`alerts/inbox.py`） | 与 ② **逐字相同** | 吞掉 + warning |
| ② | **站外推送**（企微/飞书/邮件/Webhook/短信） | 与 ① **逐字相同** | 吞掉 + warning |

⇒ 两条通道**要么都出、要么都不出**，今天**不存在**「只出站内行」的档。
唯一的判据是两道：`_worth_telling(notice)`（值不值得说）⇒ `_stale(last_viewed_at)`
（他是不是已经走开了）。

🔴 **2026-09-28 用户拍板**（原话，本模块的中心决定）：
「其实一般的消息没有必要站点提醒吧，我就发送个你好，也提醒一下你觉得合适吗？
站内提醒的前提是**缺失有任务在跑**，然后用户**不在当前页面**的时候，
其实说实话和**站外提醒的逻辑应该是一样的啊**」
⇒ 本模块此前那条中心不变式「**站内行永远写、绝不判在场**」**已被本批推翻**：
用户就坐在屏幕前看着任务跑完 ⇒ 铃铛里**一行都不写**（他刚亲眼看见，那行是噪声）。
⛔ 别再把它改回去 —— 代价已登记（`_worth_telling` 的 docstring + 设计稿 §9.12 的 ④）。

⚠️ **顺序是一条硬不变式**：`_worth_telling` → `_stale` → `_write_inbox` → 投递。
在场判定**只在写行之前那一处**（两个通道必须用同一个判据 —— 各判各的会漂成
「一个说在场、一个说不在场」那种没人能复现的缺口）。🔴 全模块 `_stale` **只有一次调用**
（结构用例 `test_the_two_channels_share_one_presence_call` 钉着）。

⚠️ **覆盖面（两个通道共用）**：三档（`completed` / `failed` / `waiting_human`）
**都出**，其余档一律不出。🔴 `waiting_human` 是 2026-09-28 用户拍板加进推送集合的
（此前只出站内行），理由与代价见 `_PUSH_STATUSES` 上方那段。

🔴🆕 **2026-09-28 报障后的第二道闸（两个通道共用）**：`completed` **且** 这一轮
`awaited=False`（没等过任何东西、当场答完）⇒ **什么都不出**（不推、也不写站内行）。
起因是用户收到「✅ 智能调度任务已完成：爬一批新浪新闻」而**采集一次都没起** ——
模型在正文里说它起了，而平台的推送替它背了书。判据与代价见 `_worth_telling`。
⚠️ 它**只**卡这一档：`failed` / `waiting_human` / 残缺的 `completed`
**照出**（用户需要知道没办成）。

⚠️ 代价如实登记：本函数**一个名字干两件事**。缓解是上面那张表 + 函数体三段一眼可分。

## 🔴 为什么这一半住在 `alerts/` 而不是 `agent/`

因为它是**投递策略**（选渠道、判在场、写历史），而 `agent/` 被 AST 白名单闸门
禁止 import `alerts`（见 `agent/notifier.py` 的 docstring）。两边的分工是：
`agent/` 负责**什么时候算终局**并把信封递出来，这里负责**要不要推、推给谁、怎么推**。

## 🔴 判据：落库的「在场」时间戳（`last_viewed_at`）

用户拍板的判据是「**连接还在不在**」。实测本仓**没有**这个载体：uvicorn 的 `send()`
遇到断连是**静默 `return`**、断连也**不取消**任务 ⇒ SSE 生成器永远不知道自己
已被抛下（`docs/archive/agent-cockpit-stage2-design.md` §1.1 逐行核过）。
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
1. **`…发起人还在场…不推送、也不写站内行`** —— 他当时正开着那条任务的对话屏
   （心跳 15s / 窗口 60s）⇒ **设计如此**，而且**两个通道都不出**（2026-09-28 起，
   铃铛里同样没有那一行）。让他在另一个页面等，或直接关掉标签页再看。
1b. 🆕 **`…不值得打扰…站内与站外都不出`** —— 两种形状共用这一条日志：
   ① 任务**没等任何后台作业、几秒就答完了**（`completed` 且 `awaited=False`，
   `_worth_telling` 的第二道判据）；② 信封带了一个不在 `_PUSH_STATUSES` 里的档
   （前者的判据见 `_worth_telling` 的 docstring，后者见 `_PUSH_STATUSES` 上方那段）。
   ⇒ 都**设计如此**。⚠️ ① 是**故意不看在场时间戳**的：`completed` 且完整时
   **一律**不出，与心跳无关。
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
#: （本批刻意不走规则引擎，见 `docs/archive/agent-await-event-design.md` §6.6），
#: 而 `alert_history.rule_id` 是 `String(64)` 的自由列 ⇒ 用一个可读的固定串，
#: 让「我为什么收到这条」在告警历史里一眼可查。
_NOTE_RULE_ID = "agent_task_done"

#: **平台支持的渠道全集**（`store.py::_ensure_default_channels` 的 `name_map` 与
#: `senders.py::send_alert` 的 sender 表都恰好是这 5 档）。
#: 它**不是**投递清单 —— 投递清单是 `_targets()` 算出来的子集。
_CHANNELS = ["wecom", "feishu", "email", "webhook", "sms"]

#: 会**告诉用户**的档 —— **三档**（2026-09-28 起，它管的是**两个通道**：
#: 站内行与站外推送同源，见模块 docstring。此前注释写的是「会站外推送的档」）。
#:
#: 🔴 `waiting_human` 是 **2026-09-28 用户拍板**加进来的（原设计只出站内行，理由是
#: 「要你点头」在手机推送里说不清也点不了）。改动之后那条理由并没有被推翻，而是被
#: **定价过了**：「等你点头」是**时效性最强**的一档 —— 任务停在闸门上一动不动，
#: 用户在场时由站内行覆盖，不在场时不推就等于**整条任务卡死且他永远不知道**。
#: 说不清的那部分由 `_message` 的文案承担（它明写了「进任务屏点批准/拒绝」）。
#: ⇒ **同一批被一并改掉的还有 `_message` 的二元 `done` 判断**（见它的 docstring）。
#:
#: ⛔ **再加档 = 一次用户可见的行为变更**，必须显式拍板；且**必须同时**改 `_message`
#: —— 两处不同步的后果是静默的（`_message` 会把新档渲染成「任务失败」，
#: 而那正是本模块第一版的 bug 形状）。`_message` 现在有第二道网：认不出的档返回 `""`
#: ⇒ **不投递**，所以两处不同步的表现是「推不出去 + 一条 warning」，不是「推一条假的」。
#: ⚠️ 与它成对的是 `_worth_telling` 的**第一道判据**（`status not in _PUSH_STATUSES`
#: ⇒ 两个通道都不出）：那道闸管的是**站内行**，这一道只管站外正文 —— 两道都需要，
#: 判据不同（前者的形状是「凭空写一行『任务失败』」，后者的形状是「推一条假的」）。
_PUSH_STATUSES = frozenset({"completed", "failed", "waiting_human"})

#: 站外正文里**逐个点名**的工具数上限，超出写「…（共 N 次）」（截断自报）。
#: ⚠️ 与 `agent/loop._ROUND_TEXT_MAX` 同款约定的另一处；取 6 是因为一行推送里
#: 再多的名字也读不完，而**第二行（写操作结论）才是用户真正要看的**。
_TOOLS_MAX = 6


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


def _is_done(notice) -> bool:
    """「这一轮**真的答完了**吗」。🔴 三处渲染面（本模块两份 + 对话屏 `ChatView.note()`）
    共用这一个判据，⛔ 不许各写各的。

    `status='completed'` 的唯一含义是「模型把话说完了」—— 模型如实回答「我没等到那件事，
    状态未知」时它**照样为真**（见 `notifier.TaskNotice.unfinished`）。
    ⇒ 必须再看 `unfinished`。2026-09-28 用户报障的第一半（界面上出现「你问「x」的
    那条任务已完成」）就是只看 `status` 的产物。
    """
    return notice.status == "completed" and not notice.unfinished


def _worth_telling(notice) -> bool:
    """🔴 **两个通道共用的唯一一道「值不值得说」闸**（2026-09-28 用户拍板，见模块 docstring）。

    两道判据，缺一不可：

    ① **档**：只有 `_PUSH_STATUSES` 那三档。⛔ 别删这一条 —— `paused` / `waiting_event`
       其实到不了这儿（`runner._emit_terminal` 就不通知它们），但信封一旦带着一个
       没见过的档进来，`_inbox_text` 会把它落进 `failed` 那一支 ⇒ 用户收到一行
       「❌ 任务失败：…」，而那条任务其实还停在那里等他按按钮。
       ⚠️ 这与 `_message` 的「认不出的档返回 `""`」是**两道网**：一道管站内行、
       一道管站外正文，判据不同、都要有。

    ② **这一轮是不是被某个等待的终局唤醒的**（`notice.awaited`）：`completed` 且
       **没等过任何东西**（模型跑几个只读工具当场答完）⇒ **不值得说**。
       推送与提醒存在的理由都是「用户走开 ⇒ 结果好了叫他回来」，而「走开」只可能在
       **他等某件事**的时候发生；当场答完的那一轮他就在屏幕前。
       起因见 `_message` 的 docstring（「✅ 任务已完成：爬一批新浪新闻」，采集一次没起）。

    ## 🔴 它**连站内行一起吞掉**（2026-09-28 用户第二句报障）

    用户原话：「其实一般的消息没有必要站点提醒吧，我就发送个你好，也提醒一下你觉得合适吗？
    站内提醒的前提是**有任务在跑**，然后用户**不在当前页面**的时候」。
    一句「你好」当场答完，却在门户顶栏留一行「✅ 任务已完成」—— 站内是**提醒**不是**日志**。
    ⇒ 本批把闸门从「只管站外推送」扩到「两个通道」，模块 docstring 那条
    「站内行永远写」的不变式**已被推翻**。

    ⚠️ **代价如实登记**：他在屏幕前把任务跑完 ⇒ 事后想回头翻「刚才那条跑完了没有」
    会**翻不到**（记录也没留）。这是用户显式选的方向（少打扰 > 留台账）。
    ⛔ 别加「但 `completed` 还是写一行吧」那种折中 —— 那正是用户要去掉的噪声。

    ## 落法（两条是**合取**，顺序不影响结果）

    ⚠️ 顺序**刻意**是「② 在前、① 收尾」，⛔ 别顺手倒过来：倒过来写成
    `if status not in …: return False` + `return True` 那种形状，会被
    `ruff SIM103` 记一条**新** lint —— 而 CI 的 lint 闸是**增量对比**
    （`scripts/lint-diff.sh`：改动的文件不许比 base 多出 finding）。
    收尾那个 `return notice.status in _PUSH_STATUSES` 就是①本身，不是冗余写法。
    """
    # ② 这一轮是不是被某个等待的终局唤醒的（当下唯一会被 `awaited` 影响的地方）。
    if _is_done(notice) and not notice.awaited:
        return False
    # ① 档
    return notice.status in _PUSH_STATUSES


def _write_verdict(notice) -> tuple[str, tuple[str, ...]]:
    """本次任务的**写操作事实** → `(档, 写工具名)`，档只有三档：
    `"none"`（一个写操作都没调）/ `"ok"`（调了且全成）/ `"failed"`（调了但有没成的）。

    🔴 **判据只在这一处**：站外正文与站内行两种措辞都从它派生（`_message` / `_inbox_text`）。
    两处各判一次的话，「写操作未成功」与「已执行写操作」这对**方向相反**的话迟早会在某一
    面上写反 —— 而这一行存在的全部意义就是**不能替模型的话背书**，写反等于回到报障前。

    ⚠️ `is_write` 对**外部 MCP 工具**是「未知」而非「否」（平台的 `write_op` 只覆盖内置
    工具，见 `notifier.ToolCallFact`）⇒ 文案只能说「未调用任何**写**操作」（平台口径），
    ⛔ 不许说成「只读」。这是如实，不是保守。
    """
    writes = tuple(c for c in (getattr(notice, "tool_calls", ()) or ()) if c.is_write)
    if not writes:
        return ("none", ())
    return ("failed" if any(not c.ok for c in writes) else "ok",
            tuple(c.name for c in writes))


def _tool_lines(notice) -> list[str]:
    """**站外**正文的工具轨迹（两行；没有调用过工具时只有一行）。见 §9.12。

    逐字：`本次任务调用：a（成功）、b（失败）` / `未调用任何写操作`。
    第二行是**给用户看的判据行**（第一行的工具名他多半不认识，这一行他看得懂），
    所以它恒出现、且三档措辞的第一句就点明结论。

    ⚠️ 是「本次**任务**」不是「本轮」：`out["agent_trace"]` 是**整个任务**的
    （恢复路径会把暂停前的调用回填进去，`loop._append_trace`）⇒ 写「本轮」是假话。

    ⚠️ 截断**自报**（本仓既有纪律）：超过 `_TOOLS_MAX` 个时写「…（共 N 次）」。

    ⛔ 别把这个函数接到 `waiting_human` 那一档（设计稿 §7.5：那一档的正文不许提
    工具名与入参，要看到底拦下了什么得去任务屏的待决卡片）。
    """
    calls = tuple(getattr(notice, "tool_calls", ()) or ())
    if not calls:
        return ["本次任务没有调用任何工具"]
    parts = [f"{c.name}（{'成功' if c.ok else '失败'}）" for c in calls[:_TOOLS_MAX]]
    if len(calls) > _TOOLS_MAX:
        parts.append(f"…（共 {len(calls)} 次）")
    lines = ["本次任务调用：" + "、".join(parts)]
    verdict, names = _write_verdict(notice)
    if verdict == "none":
        lines.append("未调用任何写操作")
    elif verdict == "ok":
        lines.append("已执行写操作：" + "、".join(names))
    else:
        lines.append("写操作未成功：" + "、".join(names))
    return lines


def _message(notice) -> str:
    """**站外推送**的正文（企微卡片/邮件体）。**只陈述事实**，与 `loop._note_awaited`
    给模型的那段无关（那是给模型看的，这是给人看的）。

    ## 🔴 三档各说各的；**认不出的档返回 `""` ⇒ 调用侧不投递**

    第一版是二元的 `done = notice.status == "completed"` ⇒ 一封 `waiting_human`
    信封走到这里会渲染成「❌ 智能调度任务失败」（既不是「需要确认」，也不是真的失败）。
    当时靠 `_PUSH_STATUSES` 的早返回挡着；**2026-09-28 那一档被放进推送**
    （见 `_PUSH_STATUSES` 上方），于是这个二元判断必须当场拆成三档。

    ⛔ **不许再写成 `else: 失败`**：那样下一个人加第四档状态时，用户会**静默**收到
    一封「任务失败」。判不出来的档一律返回 `""`，由 `deliver_task_notice` 判掉不投递
    —— **失败方向朝「不说」而不是「说错」**。⚠️ 这与本模块其它判定**刻意相反**
    （那些判不了都朝「推」，因为「静默失声」更坏）；这里反过来，因为「说错一件事的
    性质」比「少说一句」坏得多，而且是不可撤回的。

    ⚠️ `waiting_human` 的 `answer` 是**半截的**（任务还没跑完，`agent_tasks.answer`
    里没有结果）⇒ 这一档**不引用 `answer`**，改成告诉他去哪儿点。

    ## 🔴 `completed` 还要再看一眼 `notice.unfinished`（2026-09-28 用户报障）

    `status='completed'` 的唯一含义是「模型把话说完了」—— 模型如实回答
    「我没等到那件事，状态未知」时它**照样为真**。只看 `status` 就会给他推一句
    「✅ 智能调度任务已完成」，而**同一封信的正文**写着"结果未知"：
    标题与正文自相矛盾，而且**站外这一路发出去就收不回来了**。

    ⇒ 判据改成 `completed and not unfinished` 才算答完；有 `unfinished` 的那一档
    **不许出现「已完成」三个字**（`_inbox_text` 与对话屏同款，三处必须一起改）。
    ⚠️ 判据**必然是通用的**（`unfinished` 有五条来源：模型失败/触顶/超时/空正文/
    等的采集没结果）—— 那四条同样不该被说成「已完成」，这里不用逐条枚举。

    ## 🆕 正文里**主动**给出工具轨迹（2026-09-28 报障的第二半，见 §9.12）

    上一条只堵住了「模型**如实**说它不知道」；堵不住「模型**声称**它做了、实际没做」——
    那一档 `status='completed'`、`unfinished=''`，判据上**完全合法**，而用户收到的是
    「✅ 任务已完成：爬一批新浪新闻」+ 正文「已经帮你起好了采集」，采集**一次都没起**。

    平台手里其实有硬事实（它自己调过哪些工具、成没成），此前只是**没有管道**递过来
    （`runner._notify_terminal` 当时手里没有 `out`）⇒ 现在随信封带来，由 `_tool_lines`
    渲染。⚠️ 它**不能**判出「谎报」（机器判不了意图），它的作用是**让用户自己一眼看出**
    矛盾：一行「未调用任何写操作」比正文里那句「已经起采集了」硬。
    """
    status = notice.status
    # 🔴 「这一轮真的答完了吗」——⛔ 别退回 `status == "completed"` 单判。
    done = _is_done(notice)
    if status == "completed":
        if done:
            head = "✅ 智能调度任务已完成"
        else:
            # ⚠️ 措辞只说**这次答得不完整**，不说「失败」（`failed` 那一档才有失败可言）,
            # 也不写「等待的采集」之类的具体原因 —— 原因有五条，逐条往标题里塞
            # 就会有一半时候是错的；真正的原文放在下面那行 `未完成原因`。
            head = "⚠️ 智能调度任务已结束，但结果不完整"
        tail = "" if done else ("这一轮没有把问题答完（原因见下），"
                               "进「智能调度」能看见完整过程与它卡在哪一步。")
    elif status == "waiting_human":
        head = "⏳ 智能调度任务需要你确认"
        tail = ("有一个高危操作停在闸门上等你点头，批准后会从断点继续。"
                "进「智能调度」→ 任务屏，点「批准」或「拒绝」。")
    elif status == "failed":
        head = "❌ 智能调度任务失败"
        tail = "任务没有跑完，可以进「智能调度」看详情或重新提问。"
    else:
        logger.warning(
            f"[通知] 任务 {notice.task_id} 的状态 {status!r} 没有对应文案"
            "（`_PUSH_STATUSES` 与 `_message` 三档不同步）⇒ 本次不投递")
        return ""

    lines = [f"{head}：{notice.question[:80]}"]
    # 🆕 **系统看到的事实放在模型说的话**之前（2026-09-28 报障，见 §9.12）：
    # 先读的人会拿它去校准后面那句「结果摘要」。顺序反过来的话，用户先信了
    # 「已经帮你起好了采集」，再看一行工具名也未必反应得过来。
    # ⛔ `waiting_human` 那一档**不给**（§7.5：不许提工具名与入参）。
    if status in ("completed", "failed"):
        lines.extend(_tool_lines(notice))
    if done and (notice.answer or "").strip():
        lines.append(f"结果摘要：{notice.answer.strip()[:200]}")
    if status == "completed" and not done:
        # 🔴 有正文也不叫「结果摘要」（它按前提是"我不知道"）。这里给的是**事实**：
        # 为什么这一轮不完整 —— 也就是 `agent_tasks.unfinished` 的原文。
        # ⚠️ 空 `unfinished` 时上面那个 `done` 必为真 ⇒ 这一行不会印出空话。
        lines.append(f"未完成原因：{notice.unfinished.strip()[:200]}")
    if tail:
        lines.append(tail)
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

    🔴 **`completed` 也要再看 `unfinished`**（理由与后果逐字同 `_message`，2026-09-28
    用户报障）：只看 `status` 会把「模型说它不知道」渲染成「✅ 任务已完成」。
    三处判据（本函数 / `_message` / 对话屏 `ChatView.note()`）**必须一起改**。

    ## 🆕 标题也分档：**没等过任何东西**的那一轮不许写「任务已完成」

    2026-09-28 报障要求站内跟着诚实（用户拍板「跟着改」）：企微里不再推了，铃铛里那句
    「✅ 任务已完成：爬一批新浪新闻」也**站不住** —— 采集一次没起。
    ⇒ `awaited=False` 的那一档标题降级成「✅ **本轮回答已生成**」：它陈述的是
    **平台确知**的那件事（模型答完了、结果出来了），而不是替模型背书。
    ⚠️ `awaited=True`（真的等过某个后台作业、被它的终局叫回来的）**照旧**写「任务已完成」。

    🔴 **这一支今天走不到了**：`deliver_task_notice` 的第一道闸（`_worth_telling`）
    已经把 `completed && _is_done && !awaited` 整个拦在外面 ⇒ 那一档**一行都不写**
    （2026-09-28 用户第二句拍板，见 `_worth_telling`）。
    ⛔ **别把这一支删掉** —— 它是**渲染层的守卫**：万一哪天有人把闸门放宽、
    或者给 `_write_inbox` 添了第二个调用点，标题也不许替模型的话背书。
    判据 = `tests/test_agent_inbox_notice.py::test_the_bell_copy_stays_honest_if_it_is_ever_written`
    （直接调本函数，⛔ 不走 `deliver_task_notice` —— 走它就再也到不了这一行了）。

    ## 🔴 站内的工具行**刻意比站外短**（⛔ 别去"统一"两者）

    正文的载体是 `.notify-item-body`（`static/css/notify.css`），它只有
    `-webkit-line-clamp: 2`、**没有** `white-space: pre-line` ⇒ 两个后果：
    ① `\\n` 会被折成**空格**（不会换行）；② 只有**两行**可见。
    所以这里用**一句**话（`本次任务调用 N 次工具，未调用任何写操作。`），
    并把结论放在**摘要之前** —— 那句摘要正是可能说谎的那一句，它若把工具结论挤没，
    这一行就白加了。⛔ 别直接复用 `_tool_lines` 的 `\\n` 版：在铃铛里它会变成
    一长串被截断的句子。
    """
    q = (notice.question or "").strip()[:60]
    # ⛔ `waiting_human` **在算 `fact` 之前**返回：设计稿 §7.5 不许那一档提工具名
    # （要看到底拦下了什么，去任务屏的待决卡片）。
    if notice.status == "waiting_human":
        return (f"⏳ 需要你确认：{q}",
                "有一个高危操作停在闸门上等你点头，批准后会从断点继续。")
    verdict, names = _write_verdict(notice)
    calls = len(tuple(getattr(notice, "tool_calls", ()) or ()))
    if verdict == "none":
        fact = (f"本次任务调用 {calls} 次工具，未调用任何写操作。"
                if calls else "本次任务没有调用任何工具。")
    elif verdict == "ok":
        fact = "本次任务已执行写操作：" + "、".join(names) + "。"
    else:
        fact = "本次任务的写操作未成功：" + "、".join(names) + "。"
    if notice.status == "completed":
        if not _is_done(notice):
            reason = (notice.unfinished.strip()[:200]
                      or "这一轮没有把问题答完，点开看详情。")
            return (f"⚠️ 任务已结束，结果不完整：{q}", f"{fact} {reason}")
        # 🔴 `awaited` 分档见上面那节：没等过任何东西的一轮，标题只说「回答已生成」。
        title = (f"✅ 任务已完成：{q}" if notice.awaited
                 else f"✅ 本轮回答已生成：{q}")
        summary = (notice.answer or "").strip()[:200] or "这次没有生成正文，点开看详情。"
        return (title, f"{fact} {summary}")
    # `failed`：⚠️ 同一句话在**终止**那一档尤其值钱 —— 「我按了终止，采集到底起没起？」
    return (f"❌ 任务失败：{q}",
            f"{fact} 任务没有跑完，可以进「智能调度」看详情或重新提问。")


async def _write_inbox(notice) -> None:
    """**产出 ①**：往站内收件箱写一行。**自己不判在场、永不抛**。

    🔴 它只收 `notice` 一个形参，而 `InboxItem` 结构上**没有**在场字段
    （见 `alerts/inbox.py`）⇒ 在这个函数里判在场**在类型上做不到**，
    而不是「靠一句注释劝阻」。⚠️ 2026-09-28 起语义变了一层：站内行**不再「永远写」**
    （它和站外共用 `_worth_telling` + `_stale` 两道闸），但「判在场只有调用点那一处」
    这条**结构**性质不变，而且正是「两个通道同源」的落法 ——
    调用点唯一（`deliver_task_notice` 第 ③ 段）、`_stale` 全模块也只调用一次
    （用例 `test_the_two_channels_share_one_presence_call` 钉着）。

    ⚠️ 写入走 `asyncio.to_thread` 但**同步等它完成**（不是 `create_task`）：
    换来「终局一落，铃铛立刻能看见」这条可写进用例的保证。用 fire-and-forget 的话，
    进程在那一瞬间被关就丢行 —— 而丢的是**唯一不依赖用户配置**的通道。
    慢的那一半（网络投递）才在 `_send` 里脱离调用栈。

    🔴 **那个 `try/except` 保的**不是**主线**（实测：把它收窄成 `ZeroDivisionError`，
    主线那两条断言照样绿 —— 因为 `notifier.notify_terminal` 自己还有一道网）：
    它保的是**同一条路上的另一半** —— 异常一旦从 `deliver_task_notice` 里穿出去，
    **站外推送也会一起没有**（`_message` 与 `_send` 都在它后面）⇒ 用户两个通道都没收到，
    而他正是那个走开了的人。判据 = `test_a_broken_inbox_does_not_swallow_the_push`
    （变异 N31）。⛔ 别把「支线绝不带崩主线」当成它的全部理由。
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

    ## 🔴 三段，**两个通道共用前两段**（2026-09-28 起，见模块 docstring）

    1. **值得说吗**（`_worth_telling`，纯本地）—— 不值得 ⇒ 直接返回，
       **一件产出都不留**（既不写站内行、也不推）。
    2. **他在不在场**（`_stale`，纯本地）—— 还在场 ⇒ 也直接返回，**同样什么都不出**：
       他刚亲眼看着它跑完。🔴 全模块**唯一一次** `_stale` 调用就在这一行。
    3. **不在场** ⇒ ① 站内行当场 `await` 写完（他走开时那条行是唯一不依赖他配过渠道的
       通道）；② 站外推送 `create_task` 出去。

    ## 第 3 段的②为什么必须脱离调用栈

    `deliver_alert` 自带 `timeout=15` × `retries=3` ⇒ **最坏 ~45 秒**。⛔ 绝不能让这
    45 秒挂在终局那条路上（用户的答案与 `finish` 都已经落了，但 SSE 的 `done` 帧还压
    在这里 ⇒ 界面要多转 45 秒）。⇒ `create_task` 出去并**持强引用**（见 `_INFLIGHT`）。
    ⚠️ 于是「推送发出去了吗」与「任务终局」在时序上解耦 —— 这是有意的，
    代价是进程若在那一瞬间被关掉，这条推送会丢（历史行也不会有）。
    可接受：告警是旁路，本仓对它的既有立场就是「炸了不能影响主流程」。
    ⚠️ 但**站内行没有这个代价**（它当场 await 完）—— 别把两段的时序保证混为一谈。
    """
    # ① 值得说吗 —— 两个通道共用的一道闸（判据与代价见 `_worth_telling`）。
    if not _worth_telling(notice):
        logger.info(f"[通知] 任务 {notice.task_id} 的 {notice.status} 档不值得打扰"
                    "（当场答完没等过任何后台作业 / 不在推送档里）⇒ 站内与站外都不出")
        return

    # ② 在场 —— 🔴 **全模块唯一一次 `_stale` 调用**。两个通道必须用同一个判据：
    # 各判各的，迟早会漂成「站内说在场、站外说不在场」那种没人能复现的缺口。
    if not _stale(notice.last_viewed_at):
        # 🆕 用户还在看 ⇒ **两个通道都不出**（2026-09-28 用户拍板；此前站内行照写）。
        #
        # 🔴 这里是 **info 不是 debug**（第一版写成了 debug，代价当场就付了）：
        # 「配了渠道却没收到」的第一大原因是**这条判定为真**，而 debug 级在默认配置下
        # 一个字都不打 ⇒ 「不出」与「压根没接线」在日志上**长得一模一样**，
        # 现场只剩猜。本地没有 `--reload`、日志只有一条 stdout，看得见比安静值钱。
        logger.info(f"[通知] 任务 {notice.task_id} 的发起人还在场（"
                    f"last_viewed_at={notice.last_viewed_at}），不推送、也不写站内行")
        return

    # ③ 不在场 ⇒ 站内行（**当场 await 完**）+ 站外（脱离调用栈）。
    await _write_inbox(notice)

    # 🔴 文案在**主调用栈上**算：算不出来（第四档状态）就不投递。
    # ⛔ 别挪进 `_send` —— 那是个脱离调用栈的 task，判出来也没人听，
    # 而失败的形态会是「静默投递了一条空正文」或「回落成一句假的」。
    # ⚠️ 纯字符串拼接，没有 I/O ⇒ 挂在终局这条路上不影响上面的 ~45s 论证。
    message = _message(notice)
    if not message:
        return  # `_message` 里已经打过 warning，这里只负责不发

    task = asyncio.create_task(_send(notice, message))
    _INFLIGHT.add(task)
    task.add_done_callback(_INFLIGHT.discard)


async def _send(notice: TaskNotice, message: str) -> None:
    """真投递（慢半）。**内部吞掉一切异常** —— 见 `deliver_task_notice`。

    ⚠️ `message` 由调用方**算好传进来**（⛔ 不在这里现算）：理由见上面那段注释。
    """
    try:
        store = get_alert_store(notice.tenant_id)
        entries = await deliver_alert(
            store, _targets(store, notice.username), message,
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
