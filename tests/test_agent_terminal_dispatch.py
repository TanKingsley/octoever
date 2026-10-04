"""🔴 `signal.kind` → 落库状态 的分档**完整性**（`runner._emit_terminal`）。

## 为什么单独一个文件

这一条断的不是"某个 kind 落得对"（那由 `test_agent_pause.py` /
`test_agent_await_event.py` / `test_agent_approval.py` 各管各的），
而是「**有没有哪个 kind 没人管**」。

改成表驱动之前，`_emit_terminal` 的末尾是一个**敞着的 `else`**（落 `paused`）：
新加一种中断原因**不报错、不崩、测试全绿**，只是静默落成「**可恢复**」。
后果不是崩溃而是**说谎** —— 界面上出现一个「恢复」按钮，用户点一下，
`claim_resume`（谓词 `status='paused'`）就把一个**平台刚判定不该继续**的任务放行了。

⇒ 这个文件把「加了 `control.KINDS`、忘了改分档」变成**当场红**。

## 与 `test_agent_stats.py::test_every_unfinished_literal_is_bucketed_or_declared` 同构

两条是同一个机制的两个实例：**开放枚举 + 显式豁免清单 + 反向校验**。
⛔ 别把豁免清单删掉换成"全都要有分支" —— `""` 与 `pause` **本来就该**落默认档，
删了它只会逼出两个假分支。

## ⚠️ 本文件**没有**覆盖的一处（只登记，未修）

`control.mark_hit(kind)` **不校验 `kind`**（它只翻 `.hit`/`.kind`/`.ref`，
那个 `kind` 是自由文本）。所以 `mark_hit("ploycy_abort")` 这种拼错**不会**被本文件
任何一条抓到：`KINDS` 是**声明**，不是**闸门**，而分档表是按串查的
⇒ 拼错仍然静默落默认档（`paused`）。

⇒ 今天所有调用点传的都是已声明档（`raise_for_approval` / `raise_for_await` /
`raise_if_requested` 的 `pause`/`stop`），所以现实里碰不到。
要真堵上，得让 `mark_hit` 对未声明的 `kind` 报错（**那是行为改动**，
⛔ 不在批 11「只做处置」的范围内）⇒ 本批**只登记**。
"""
from __future__ import annotations

import pytest

from octoever.agent import control, runner
from octoever.agent.task_store import (
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_PAUSED,
    STATUS_RUNNING,
    STATUS_WAITING_EVENT,
    STATUS_WAITING_HUMAN,
)

#: 允许**不**在 `runner._TERMINAL_BY_KIND` 里、落到 `_TERMINAL_DEFAULT` 的 kind。
#: 🔴 往这里加一条 = 宣布「这一档落 `paused` 是对的」—— 必须写清理由。
#: ⚠️ 清单里只有这两条，而且它们**都不能被新增的档蹭**：
#: `""` 是"信号没命中"（那时 `_emit_terminal` 根本不会被走到），
#: `pause` 是**用户按的那个按钮**，它的出口就是「恢复」。
DEFAULT_FALLTHROUGH_OK: dict[str, str] = {
    "": "信号没命中 ⇒ 本函数不会被走到（`runner` 里 `if signal.hit` 守着）",
    control.CONTROL_PAUSE: "用户主动暂停，出口就是「恢复」按钮 —— 落 `paused` 是它的定义",
}

#: 🔴 **逐档钉死 `(状态, note)`** —— note 是**用户可见文案**，改动它等于改界面。
#: ⛔ 改这里之前先确认改的是实现而不是测试（本仓纪律：文案是契约的一部分）。
EXPECTED: dict[str, tuple[str, str]] = {
    control.CONTROL_STOP: (STATUS_FAILED, "任务已被终止。"),
    control.KIND_APPROVAL: (STATUS_WAITING_HUMAN,
                            "任务在等待人工确认，批准后会从断点继续。"),
    control.KIND_AWAIT: (STATUS_WAITING_EVENT,
                         "任务正在等待采集完成，采集结束后会自动继续。"),
}

#: `task_store.finish` 认得的全部状态（六态）—— 表里**任何**一格都不得跑出这个集合。
ALL_STATUSES = frozenset({STATUS_RUNNING, STATUS_WAITING_HUMAN, STATUS_WAITING_EVENT,
                          STATUS_PAUSED, STATUS_COMPLETED, STATUS_FAILED})


def test_every_kind_is_either_tabled_or_declared_fallthrough():
    """🔴 完整性：`control.KINDS` 里每一档，要么在表里，要么在豁免清单里。

    变异：往 `control.KINDS` 加一个 `"policy_probe"` 而**不改** `runner` 的表
    ⇒ 变红（这正是"加了档、忘了改分档"那一天的样子）。
    """
    declared = set(control.KINDS)
    untabled = declared - set(runner._TERMINAL_BY_KIND)

    assert untabled == set(DEFAULT_FALLTHROUGH_OK), (
        "`control.KINDS` 与 `runner._TERMINAL_BY_KIND` 对不上：\n"
        f"  落默认档但没声明的：{sorted(untabled - set(DEFAULT_FALLTHROUGH_OK))}\n"
        f"  声明了但已不在 KINDS 的：{sorted(set(DEFAULT_FALLTHROUGH_OK) - untabled)}\n"
        "⇒ 前者意味着**新档静默落成 `paused`**（界面上会多出一个「恢复」按钮，"
        "点一下就把平台判定不该继续的任务放行了）—— 必须补进 `_TERMINAL_BY_KIND`；"
        "\n⇒ 后者意味着豁免清单在对着空气说话 —— 删掉那条。"
    )


def test_kinds_has_no_duplicates_and_covers_db_writable_ones():
    """`KINDS` 是"完整取值集"，它自己得先说清楚：没有重复、且含 DB 那两档。

    ⚠️ `KINDS` 的后几档**只出现在信号对象上、不是 `control_req` 列的取值**
    （`task_store.request_control` 会 `ValueError` 拒绝别的）—— 那条区分由
    `control.py` 各档上方的注释承担，这里只钉"声明本身没写错"。
    """
    assert len(control.KINDS) == len(set(control.KINDS)), "KINDS 里有重复项"
    assert control.CONTROL_PAUSE in control.KINDS
    assert control.CONTROL_STOP in control.KINDS
    assert control.KINDS[0] == "", "`''`（尚未命中）应当是第一个，它是信号建出来时的值"


def test_table_entries_are_byte_identical_to_the_old_branch_chain():
    """🔴 回归：表驱动的结果必须与**收口前那条 `if/elif/else` 链逐字节一致**。

    ⛔ 这不是"重复断言"—— 它是把"收口"这件事钉住的唯一一道闸门：
    没有它，一次"顺手统一措辞"的改动在别处**看不出来**（note 只进界面，
    不进任何一份结构化契约）。
    """
    for kind, expected in EXPECTED.items():
        assert runner._TERMINAL_BY_KIND.get(kind) == expected, f"{kind} 这一档变了"

    assert runner._TERMINAL_DEFAULT == (STATUS_PAUSED, "任务已暂停，可以恢复继续。"), (
        "默认档（`''` 与 `pause` 共用）变了 —— 它是 `claim_resume` 谓词依赖的那个状态"
    )


def test_no_tabled_kind_may_land_on_paused():
    """🔴 表里任何一格都**不许**落 `paused`。

    ⚠️ 少了这一条，「加了档、忘了改分档」可以用另一种方式复发：
    把新档**写进表**、值填 `paused` —— 完整性判据（上面第一条）会**全绿**，
    而后果与"没写进表"一模一样。豁免清单是唯一的 `paused` 来源。
    """
    for kind, (status, _note) in runner._TERMINAL_BY_KIND.items():
        assert status != STATUS_PAUSED, (
            f"`{kind}` 在表里却落 `paused` —— 落 `paused` 的唯一合法来源是默认档，"
            "且只有 DEFAULT_FALLTHROUGH_OK 里那两档允许走到它"
        )


def test_every_produced_status_is_a_real_task_status():
    """表里每一格（含默认档）产出的状态都必须是 `task_store` 六态之一。

    纯防御，但很便宜：`finish` 收到不认识的状态不会报错（它只是往列里写），
    于是错别字会一路走到对账/告警/前端才炸。
    """
    produced = {s for s, _ in runner._TERMINAL_BY_KIND.values()}
    produced.add(runner._TERMINAL_DEFAULT[0])
    assert produced <= ALL_STATUSES, f"出现了不存在的状态：{sorted(produced - ALL_STATUSES)}"


def test_no_checkpoint_kinds_are_real_tabled_kinds():
    """「没有断点可恢复」那一档必须都是**表里的真档**。

    ⚠️ 判据不是"是不是失败"—— 是"用户能不能接着跑"。清快照与「带工具轨迹的失败通知」
    都挂在它上面（见 `runner.py` 里 `stopped` 那一支的长注释）。
    把一个**落默认档**的 kind 塞进来意味着作者以为它会落 `failed`，
    而实际落的是 `paused`（有断点）⇒ 清快照反而把可恢复的任务变成不可恢复。
    """
    assert runner._NO_CHECKPOINT_KINDS <= set(runner._TERMINAL_BY_KIND), (
        "`_NO_CHECKPOINT_KINDS` 里出现了不在表里的 kind —— 它其实会落默认档（`paused`）"
    )
    assert control.CONTROL_STOP in runner._NO_CHECKPOINT_KINDS, (
        "`stop` 必须在这一档里（它是这条不变式的原始成员，`test_agent_pause.py` 依赖它）"
    )


# ═══════════════════════════════════════════════════════════
# 端到端：每一档**真的跑一遍** `start_task`，看它落到库里是什么
# ═══════════════════════════════════════════════════════════
# 🔴 上面那些判据读的都是**表**。表说对了不等于**那一刻真的按表落库**
# （本仓的老坑：「值接上了」≠「这一屏会去取它」）。这一组把表**执行**一遍。
#
# ⚠️ 范式取自 `test_agent_await_event.py::test_a10`：monkeypatch 掉 `run_agent`，
# 让它在返回前**翻信号**（`_emit_terminal` 读的是 `signal.hit`），
# 再走真的 `start_task` ⇒ 真落库 ⇒ 查真的行。
# ⛔ 别改成直接调 `_emit_terminal`：那样跳过了 `signal.hit` 那个守卫
# （`""` 档在真实路径上**根本走不到** `_emit_terminal`），
# 判据就会与"真实会发生什么"脱钩。

TENANT = "default"

#: `""` 走不到 `_emit_terminal`（`signal.hit` 为假），所以不参与参数化 ——
#: 它只活在"信号建出来、还没命中"那一刻。
DRIVABLE_KINDS = tuple(k for k in control.KINDS if k != "")


def _store():
    from octoever.agent.task_store import AgentTaskStore
    return AgentTaskStore(TENANT, "alice")


def _ctx():
    from octoever.agent.registry import ToolCtx
    return ToolCtx(tenant_id=TENANT, username="alice")


@pytest.mark.parametrize("kind", DRIVABLE_KINDS)
async def test_every_kind_lands_exactly_what_the_table_says(kind, monkeypatch):
    """🔴 对**每一档**端到端钉死 `(落库状态, note, 终止帧)` ≡ 表里那一行。

    🔴 它断的是「**表**与**实际落库**一致」—— 也就是「新档静默掉进默认档」那一类
    （改了 `control.KINDS`、忘了改表，或表里写了但代码没照它走）。

    ⛔🔴 **它断不了「表里的值本身写错了」。** `expected` 是**从表里读出来的** ——
    表错的时候期望值与实际值**一起错**，于是它们仍然相等、用例仍然绿。
    实测过：把 `KIND_POLICY_ABORT` 那一格改成 `STATUS_PAUSED`，**本条用例照绿**。
    ⇒ 钉**值**的是另外两条，⛔ 别把这条读成值回归：
      · `test_no_tabled_kind_may_land_on_paused`（负向：任何一格都不许落 `paused`）
      · `test_policy_abort_cannot_be_resumed`（正向：端到端钉 `abort` ⇒ `failed`）
    这是本仓记过的假绿形状（断言与它要验的东西**同源**）：写在这里，免得下一个人
    以为"端到端跑过了"就等于"值是对的"。

    变异（`MUTATIONS` 的 D3）：把 `runner` 里那句
    `_TERMINAL_BY_KIND.get(signal.kind, _TERMINAL_DEFAULT)` 换成恒取 `_TERMINAL_DEFAULT`
    —— 「表写了、代码没用它」⇒ 每档都落 `paused` ⇒ 本用例红，
    而**别的判据全绿**（表本身没动，完整性判据与值判据都只看表）。
    ⛔ 「加了档、忘了改表」那类是**另一条**用例的活（`..._declared_fallthrough`）。
    """
    import asyncio

    from octoever.agent import runner as R
    from octoever.agent.runner import Job

    expected_status, expected_note = runner._TERMINAL_BY_KIND.get(
        kind, runner._TERMINAL_DEFAULT)

    async def _fake_run(question, ctx, *, history=None, on_event=None,
                        store=None, task_id="", resume_from=None,
                        await_outcome=None):
        control.current().kind = kind
        control.current().hit = True
        return {"answer": "", "agent_trace": [], "tools_available": [],
                "note": "", "unfinished": expected_note, "iters": 1,
                "elapsed_ms": 1, "max_iters": 5, "total_timeout_ms": 1,
                "rounds": [], "paused": True, "pause_kind": kind}

    class _Conv:
        def append_turn(self, *a, **kw):
            return True

    monkeypatch.setattr(R, "run_agent", _fake_run)
    st = _store()
    job = Job(store=st, conversation_id="c00000000001", question="问题",
              ctx=_ctx(), conv_store=_Conv())

    events: list[dict] = []
    tid = await R.start_task(job, events.append)
    await asyncio.sleep(0.05)

    row = st.get(tid)
    assert row["status"] == expected_status, (
        f"`{kind}` 落成了 {row['status']!r}，表里写的是 {expected_status!r}。"
        "\n🔴 若实际是 `paused` 而表里是别的：新档**静默掉进了默认档** ——"
        "\n界面上会多出一个「恢复」按钮，点一下就把平台判定不该继续的任务放行了。"
    )
    assert row["unfinished"] == expected_note, f"`{kind}` 的用户可见文案与表里不一致"

    term = [e for e in events if e["stage"] == R.STAGE_PAUSED]
    assert len(term) == 1, (
        f"`{kind}` 发了 {len(term)} 个终止帧 —— 不变式是**恰好一个**"
        "（漏发 ⇒ 界面永久转圈；多发 ⇒ 前端状态错乱）")
    assert term[0]["task_status"] == expected_status, "终止帧载荷里的状态与落库的不一致"


async def test_policy_abort_cannot_be_resumed(monkeypatch):
    """🔴 政策终止**不能被「恢复」放行** —— 这是本档存在的全部意义。

    前一条钉的是"落 `failed`"。这一条钉的是**后果**：`claim_resume` 的谓词是
    `status='paused'`，所以落 `failed` 的任务它**本来就抢不到** ——
    ⛔ 把这一档并进 `paused`，用户点一次「恢复」就能把平台刚判定不该继续的任务
    放行，而**落库状态那一列看上去毫无异常**（`paused` 是个正常状态）。
    ⇒ 判据必须落到"抢不到"，而不是"状态列等于某个值"。
    """
    import asyncio

    from octoever.agent import runner as R
    from octoever.agent.runner import Job

    async def _fake_run(question, ctx, *, history=None, on_event=None,
                        store=None, task_id="", resume_from=None,
                        await_outcome=None):
        control.current().kind = control.KIND_POLICY_ABORT
        control.current().hit = True
        return {"answer": "", "agent_trace": [], "tools_available": [],
                "note": "", "unfinished": control.POLICY_ABORT_NOTE, "iters": 1,
                "elapsed_ms": 1, "max_iters": 5, "total_timeout_ms": 1,
                "rounds": [], "paused": True, "pause_kind": control.KIND_POLICY_ABORT}

    class _Conv:
        def append_turn(self, *a, **kw):
            return True

    monkeypatch.setattr(R, "run_agent", _fake_run)
    st = _store()
    job = Job(store=st, conversation_id="c00000000001", question="问题",
              ctx=_ctx(), conv_store=_Conv())
    tid = await R.start_task(job, lambda e: None)
    await asyncio.sleep(0.05)

    assert st.get(tid)["status"] == STATUS_FAILED
    # ⚠️ `claim_resume` 的谓词是 `id + tenant + username + status='paused'`
    # （`owner` 只被**写**、不参与过滤，见 `task_store.py:236-247`）
    # ⇒ 这里返回 False **只可能**是因为状态不是 `paused`，判据不会被 owner 干扰。
    won = await asyncio.to_thread(st.claim_resume, tid, owner="probe")
    assert won is False, (
        "🔴 政策终止的任务被 `claim_resume` 抢到了 —— 它的谓词是 `status='paused'`，"
        "抢得到说明这一档落成了 `paused`：用户点一次「恢复」就放行了"
    )


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
MUTATIONS = [
    # 🔴 D1 的**动作形状**就是「加了档、忘了改分档」那一天的样子：
    #    只动 `control.KINDS`，⛔ 不动 `runner` 的表。
    # ⛔ 别改成"把表里某一格删掉"：那会被下面 `test_table_entries_...` 一起抓到，
    #    红是红了，但分不清坏的是完整性还是逐档回归。
    ("D1 往 control.KINDS 加一档而不改 runner 的分档表",
     "src/octoever/agent/control.py",
     "                          KIND_APPROVAL, KIND_AWAIT, KIND_POLICY_ABORT)",
     '                          KIND_APPROVAL, KIND_AWAIT, KIND_POLICY_ABORT, "policy_probe")',
     "tests/test_agent_terminal_dispatch.py::test_every_kind_is_either_tabled_or_declared_fallthrough"),
    # 🔴 D2 打的是**表里的值**，不是成员资格 —— 这是 D1 抓不到的那一半：
    #    「新档写进表了、但填 `paused`」会让完整性判据（D1 守的那条）**全绿**，
    #    而后果与"忘了写进表"**逐字相同**（用户点「恢复」就放行）。
    # ⛔ 别把它改成"从表里删掉那一行"：那是 D1 那一类，红的原因会混在一起。
    # ⚠️ **红的是哪一条是实测出来的，不是我挑的**：第一版我把 red node 写成
    #    `test_every_kind_lands_exactly_what_the_table_says`（端到端那条），
    #    实测**它没红** —— 那条的期望值是从表里读的，表错的时候两边一起错。
    #    ⇒ red node 只能是**绝对**钉值的那条。这正是"变异要能指认凶手"的用处。
    ("D2 政策终止档在表里填成 paused（写进表 ≠ 填对值）",
     "src/octoever/agent/runner.py",
     "    control.KIND_POLICY_ABORT: (STATUS_FAILED, control.POLICY_ABORT_NOTE),",
     "    control.KIND_POLICY_ABORT: (STATUS_PAUSED, control.POLICY_ABORT_NOTE),",
     "tests/test_agent_terminal_dispatch.py::test_policy_abort_cannot_be_resumed"),
    # 🔴 D3：「表写了、代码没用它」—— 完整性判据与值判据**都只看表**，所以它俩全绿。
    #    只有端到端那条能把这类抓出来（它是本文件里唯一"表 ←→ 实际"的对账）。
    ("D3 runner 不查表、恒取默认档（表写了但没人用）",
     "src/octoever/agent/runner.py",
     "        status, note = _TERMINAL_BY_KIND.get(signal.kind, _TERMINAL_DEFAULT)",
     "        status, note = _TERMINAL_DEFAULT",
     "tests/test_agent_terminal_dispatch.py::test_every_kind_lands_exactly_what_the_table_says"),
]
