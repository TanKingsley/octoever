"""批 ⑦ · TracePanel「第 N 步 / 共 M 步」—— **后端那一半**。

设计稿 `docs/archive/agent-trace-step-display-design.md`，判据 V1~V6。

## 本文件守的三条

1. 🔴 **三态不合并**（V1 / V6）：没挂流程 / 挂但读不出步号 ⇒ **缺键**，
   ⛔ 不是 `0`。`step` 是 **0 基**，`0` 是**合法的第一步** ⇒ 写成 0 会让
   「没挂流程」显示成「第 1 步 / 共 M 步」，而那个错**不报任何红灯**。
   同款纪律的既有先例：`agent_turns.scenario_ids`。
2. 🔴 **轮开始取、⛔ 不是轮末**（V3，**最容易错的一条**）：`_drive_flow` 在**轮末**
   推进 `flow["step"]`（全仓唯一写点），推进之后归**下一轮** ⇒ 若在轮末取值，
   **每一轮都显示成"下一步"**（整条时间轴平移一格，而步号永远是个合法值）。
3. 🔴 **两条写路口径一致**（V4）：`_note_round`（本轮工具跑完）与
   `_note_round_usage`（模型一返回）由**不同事件**触发，却是界面上**同一个格子**
   ⇒ 两者必须共用同一份合并逻辑，⛔ 不许各写一遍。

⚠️ 本文件测的是**纯函数**（不发 SSE、不起 app）。端到端那一半
（真跑一次带流程的 `run_agent`，证明轮 0 是第 0 步、轮 1 是第 1 步）在
`tests/test_agent_loop.py::test_带流程时每轮的步号取自轮开始那一刻`。

## 变异

    .venv/bin/python scripts/mutate.py tests/test_agent_flow_step.py
"""

from __future__ import annotations

import inspect

import pytest

from octoever.agent import loop as L
from octoever.agent.skills import staged as F


@pytest.fixture(autouse=True)
def _skill_samples(install_skill_samples):
    """本文件**自带样本** —— 出厂「方案 / 流程」注册表自 2026-10-05 起为空。

    见 `docs/archive/agent-skills-removal-plan.md` §0.5（只删内容、留机制）：机制一行未动，
    只是样本不再借生产注册表 —— 测的仍是同一套机制。
    """


FLOW_ID = "data_qa_steps"        # 注册表里那条三步流程（inspect / query / review）
FLOW_STEPS = 3


_MOUNTED = object()      # 「没传 spec」用哨兵表示，因为 `None` 本身是一个**有意义的输入**（没挂流程）


def _flow(step: int = 0, *, spec=_MOUNTED, spec_unset: bool = False) -> dict:
    """照 `run_agent` 里那份运行态的形状造一个（那条初始化）。

    - 不传 `spec` ⇒ **挂着**那条三步流程（被测对象的正常态）
    - `spec=None` ⇒ 没挂流程（配置读不出 / 关掉了）
    - `spec_unset=True` ⇒ **连 `spec` 这个键都没有**：恢复路径上快照里可能就是这个形状
      （`spec` 刻意不进快照，恢复时按 `flow_id` 现查）—— 它与"查出来是 None"
      在行为上同一档（都不驱动），读数上也都该是**缺键**。
      ⚠️ 两者都留着不是重复：`dict.get` 对"键不存在"与"键是 None"返回同一个值，
      但**上游造出它们的路径不同** ⇒ 两条都钉住，才不用去猜实现用的是哪种。
    """
    if spec_unset:
        return {"step": step, "injected": [0]}
    if spec is _MOUNTED:
        spec = F.FLOWS[FLOW_ID]
    return {"spec": spec, "flow_id": FLOW_ID, "step": step, "injected": [0]}


# ═══════════════════════════════════════════════════════════
#  ① `_flow_step_at`：三态（V1 / V2 / V6）
# ═══════════════════════════════════════════════════════════

def test_没挂流程时不给步号而不是给0():
    """🔴 V1。`0` 是**合法的第一步** ⇒ 拿它表示"没挂流程"就是把两件事压成一件。

    判据是 `is None` 而**不是** `not x` —— 后者对 `(0, 3)`（合法的第 0 步）
    同样是假，会把「挂着流程、正处在第一步」也判成"没流程"。
    """
    assert L._flow_step_at(_flow(spec=None)) is None
    assert L._flow_step_at({"spec": None, "flow_id": None, "step": 0}) is None
    assert L._flow_step_at(_flow(spec_unset=True)) is None
    assert L._flow_step_at({}) is None, "连 spec 键都没有（手工造的 / 更老的快照）也不许猜"


def test_挂着流程时给出零基步号与总步数():
    """🔴 V2。0 基存、1 基显示是**两处**的事（显示那一半在 `TracePanel.vue`）。"""
    assert L._flow_step_at(_flow(step=0)) == (0, FLOW_STEPS), "第 0 步必须是 `0` 而不是缺键"
    assert L._flow_step_at(_flow(step=1)) == (1, FLOW_STEPS)
    assert L._flow_step_at(_flow(step=FLOW_STEPS)) == (FLOW_STEPS, FLOW_STEPS), \
        "走完的流程 `step == len(steps)`（`advance` 的恒等元把 stopped 置成这个值）"


def test_步号读不出时不猜():
    """🔴 V6：老快照 / 手工改过的行 ⇒ 缺键，⛔ 不猜成 0、也不抛。

    ⚠️ `True` 那一格不是凑数：`bool` 是 `int` 的**子类** ⇒ 裸 `isinstance(step, int)`
        会把 `True` 放过去，界面上显示成「第 2 步 / 共 3 步」。
        （同一条判法在 `_prepare_resume` 读快照那里已经用过一次。）
    """
    assert L._flow_step_at({"spec": F.FLOWS[FLOW_ID]}) is None, "没有 step 键"
    assert L._flow_step_at(_flow(step="1")) is None, "步号是字符串（老快照/序列化过）"
    assert L._flow_step_at(_flow(step=True)) is None, "bool 是 int 的子类 ⇒ 必须单独挡"
    assert L._flow_step_at(_flow(step=None)) is None
    assert L._flow_step_at(_flow(step=1.0)) is None


def test_流程没有步时也不给步号():
    """⛔ 别返回 `(0, 0)` —— 「共 0 步」是一句没有意义的话，且它会渲染出来。"""
    import dataclasses
    empty = dataclasses.replace(F.FLOWS[FLOW_ID], steps=())
    assert L._flow_step_at({"spec": empty, "step": 0}) is None


# ═══════════════════════════════════════════════════════════
#  ② 两条写路：`_merge_flow_at` 的合并语义（V4）
# ═══════════════════════════════════════════════════════════

def test_缺步号时一个键都不写():
    """🔴 V1 的落库那一半：⛔ **不是**写 `step: 0`。

    写 0 的形态在界面上完全看不出来 —— 它会显示成「第 1 步 / 共 3 步」，
    而那正是 `_flow_step_at` 返回 `None` 想避免的东西。
    """
    row: dict = {}
    L._merge_flow_at(row, None)
    assert "step" not in row and "steps" not in row
    assert row == {}


def test_两条写路写出同一个步号():
    """🔴 V4：同一个 `iter` 上，正文与用量在**同一行**里共存，且步号一致。

    这两条路由**不同事件**触发（模型一返回 / 本轮工具跑完），中间隔着整段工具执行
    ⇒ 它们是两次独立的调用，⛔ 不是"算一次存两次"。共用 `_merge_flow_at` 是它们
    不漂的唯一保证；本用例钉的就是"共用"这件事的**结果**。
    """
    rounds: list[dict] = []
    L._note_round_usage(rounds, 0, {"ms": 1200, "in": 10}, flow_at=(2, FLOW_STEPS))
    L._note_round(rounds, 0, "模型当时说的话", flow_at=(2, FLOW_STEPS))
    assert len(rounds) == 1, "同一个 iter 只该有一行（按键合并）"
    row = rounds[0]
    assert row["step"] == 2 and row["steps"] == FLOW_STEPS
    assert row["text"] == "模型当时说的话", "后写的把正文抹了"
    assert row["ms"] == 1200, "后写的把用量抹了"


def test_先写正文再写用量_步号也不会被抹():
    """写路的**顺序**不该影响结果（上面那条走的是"用量先、正文后"）。

    ⚠️ 真实顺序就是"用量先"（`_note_round_usage` 在模型一返回时调），但把这条
    反过来写能挡住"某一条路上偷偷整行替换"：替换的形态是「谁后写谁把对方抹掉」，
    而**两条都是正常路径**，一个错都不会报。
    """
    rounds: list[dict] = []
    L._note_round(rounds, 4, "话", flow_at=(1, FLOW_STEPS))
    L._note_round_usage(rounds, 4, {"ms": 9}, flow_at=(1, FLOW_STEPS))
    assert len(rounds) == 1
    assert rounds[0]["step"] == 1 and rounds[0]["text"] == "话" and rounds[0]["ms"] == 9


def test_没挂流程的轮在行里没有步号键():
    """🔴 端到端那一半的落库判据：整条 `rounds` 里**一个 `step` 键都不该有**。"""
    rounds: list[dict] = []
    L._note_round_usage(rounds, 0, {"ms": 1}, flow_at=None)
    L._note_round(rounds, 0, "话", flow_at=None)
    assert len(rounds) == 1
    assert not any(k in rounds[0] for k in ("step", "steps")), rounds[0]


# ═══════════════════════════════════════════════════════════
#  ③ 实时帧（V8 的后端那一半）：两帧都带、缺了就不发
# ═══════════════════════════════════════════════════════════

def test_轮级两帧都带步号():
    """🔴 两帧都带是**有意的**：它们是"这一轮的起"与"这一轮的止"。

    只给其中一帧，"只想在轮结束时读一次"的消费者（终端 / 离线解析 `round_end`
    的脚本）就拿不到步号 —— 而那不是它该去猜的东西。
    ⚠️ 两帧带的是**同一个快照值**（调用点算一次传进去），⛔ 不是各算一次。
    """
    ev: list[dict] = []
    L._emit_round_start(ev.append, 0, 1, omitted=0, flow_at=(1, FLOW_STEPS))
    L._emit_round_end(ev.append, 0, 1, 0.0, ok=True, flow_at=(1, FLOW_STEPS))
    start, end = ev
    assert (start["step"], start["steps"]) == (1, FLOW_STEPS)
    assert (end["step"], end["steps"]) == (1, FLOW_STEPS)
    # 别把原有那几个键挤掉（`iter` 是 0 基、`iters` 是 1 基，两个都给是有意的）
    assert start["iter"] == 0 and start["iters"] == 1 and start["omitted"] == 0
    assert end["iter"] == 0 and end["ok"] is True and isinstance(end["elapsed_ms"], int)


def test_没挂流程时两帧都不发步号键():
    """🔴 与 `omitted` 的「总是发」**方向相反**，⛔ 别照抄那一套。

    判据：下游对"未知"与"没挂流程"的**行为相同**（都不显示）⇒ 这里不需要三态，
    缺键就够。⚠️ 但**必须真的缺键** —— 发一个 `step: 0` 就是"第 1 步"。
    """
    ev: list[dict] = []
    L._emit_round_start(ev.append, 0, 1, omitted=0, flow_at=None)
    L._emit_round_end(ev.append, 0, 1, 0.0, ok=True, flow_at=None)
    for frame in ev:
        assert "step" not in frame and "steps" not in frame, frame


def test_帧载荷的两个键都登记在契约白名单里():
    """🔴 白名单是**只进不出**的：发了没登记的键会被端到端那条用例拦下。

    这里先把"两边都登记了"钉死，省得只改一处时端到端用例报出一句难懂的差异。
    """
    from octoever.agent import events as E
    assert {"step", "steps"} <= E.PAYLOAD_KEYS[E.STAGE_ROUND_START]
    assert {"step", "steps"} <= E.PAYLOAD_KEYS[E.STAGE_ROUND_END]
    assert E.CONTRACT_VERSION == 8, \
        ("批 9 抬到 3、批 ⑦ 抬到 4、S10b-B2 抬到 5（`done` 加 `charts`）、"
         "子智能体进度抬到 6、并行派发抬到 7（`subagent_progress` 加 `sub`）、"
         "8 是 P2-① 引入 `entity_graph` 时的版本（该 stage 已于 2026-12-01 从调度删除，"
         "版本号不回落）—— 每次都只抬一格，⛔ 别把两批写死成同一个数")


# ═══════════════════════════════════════════════════════════
#  ④ V3：快照点必须在**轮开始**（差一位是这一批最容易错的）
# ═══════════════════════════════════════════════════════════

def test_步号快照点在轮开始而不是轮末():
    """🔴 V3：这条错**最容易犯、也最难发现**。

    `_drive_flow` 是 `flow["step"]` 的**全仓唯一写点**，而它在**轮末**被调用
    ⇒ 推进之后的值属于**下一轮**。取错位置的现象是"每一轮都显示成下一步"，
    而**步号永远是个合法值**，不会有任何红灯。

    ⚠️ 这是一条**位置判据**（读源码的位置），不是行为判据 —— 纯函数测不出调用点。
    行为那一半在 `tests/test_agent_loop.py::test_带流程时每轮的步号取自轮开始那一刻`
    （真跑一次带流程的 `run_agent`，轮 0 必须是第 0 步）。
    """
    src = inspect.getsource(L.run_agent)
    i_cur = src.index('state["cur"] = i')
    i_snap = src.index('state["flow_at"] = _flow_step_at(flow)')
    i_drive = src.index('_drive_flow(flow, messages, steps, tool_names)')
    assert i_cur < i_snap, \
        "步号快照必须与 `state[\"cur\"]` 挨着（两者是同一轮的兜底口径）"
    assert i_snap < i_drive, (
        "🔴 步号快照**排在 `_drive_flow` 之前** —— 那是轮末推进步号的那一行，"
        "取在它之后就是「每轮显示成下一步」（差一位、且不报任何红灯）")

    # ⛔ 别在轮末那一带另算一次：两处取值 = 两个真值源
    assert src.count("_flow_step_at(flow)") == 1, \
        "全函数里只该有**一处**取步号（调用点算一次、传进两条写路与两帧）"

    # 🔴 两帧与两条写路**全部**带上了它 —— 漏一处就是"实时有、刷新没有"
    #    或"要工具的轮有、纯文本轮没有"，两种都是同一件事的两个说法。
    #
    # ⚠️ 判据写成「带上它的调用点数 == 调用点总数」而**不是**写死一个数字：
    #    写死数字的断言在将来多一处调用点时**照样绿**（那个新调用点漏传就是漏了），
    #    而它会以"检查过期"的形态被人改掉 —— 这正是假绿陷阱里"断言匹配到邻居"那一类。
    _writers = ("_emit_round_start(", "_emit_round_end(", "_note_round(", "_note_round_usage(")
    n_writers = sum(src.count(w) for w in _writers)
    n_carried = (src.count('flow_at=state["flow_at"]')
                 + src.count('flow_at=state.get("flow_at")'))
    assert n_writers == 7, f"调用点总数变了（{n_writers}）⇒ 请复核下面那条判据还成不成立"
    assert n_carried == n_writers, (
        f"{n_writers} 个调用点里只有 {n_carried} 个带上了步号 —— 漏掉的那个，"
        "它负责的那一组输入在界面上就没有步号（而其他组有）")
    assert src.count('flow_at=state.get("flow_at")') == 2, (
        "两个 `except` 里的补记用 `state.get(...)`：那条路上 `state` 可能还没建起来")
# ═══════════════════════════════════════════════════════════
#  变异清单（⚠️ 住在判据旁边 ⇒ 不会漂）
# ═══════════════════════════════════════════════════════════
#
# ⚠️ 本块必须**全是字面量**（`scripts/mutate.py` 走 `ast.literal_eval`）——
#    ⛔ 不许写成变量或 f-string：那会当场报 malformed node，而不是"跑 0 条然后全绿"。
#    所以下面每一处的文件路径与 node 串都是**逐字重复写一遍**的。
# ⚠️ 跨行拼接的串**都套了括号**：不套就是 `ISC004`，而 CI 那条 lint 闸是
#    「新增错误即失败」⇒ **新文件**上一条都不会被算作存量，整个 job 当场红。
#    （存量文件里那些没套括号的照旧留着 —— 修它们不在本批范围内。）

LOOP = "src/octoever/agent/loop.py"          # 仅给人读：清单里用的是字面路径
EVENTS = "src/octoever/agent/events.py"

MUTATIONS = [
    # ── ① 三态（V1 / V6）：把「读不出」折成 `0` 或折成 `(0, n)` ──
    ('Z1 没挂流程也报第 1 步（「没挂」与「第一步」压成同一个值）',
     'src/octoever/agent/loop.py',
     '    spec = flow.get("spec")\n    if spec is None:\n        return None',
     '    spec = flow.get("spec")\n    if spec is None:\n        return (0, 1)',
     'tests/test_agent_flow_step.py::test_没挂流程时不给步号而不是给0'),

    ('Z2 bool 被当成 int 放过去（界面上凭空多一步）',
     'src/octoever/agent/loop.py',
     '    if not isinstance(step, int) or isinstance(step, bool):\n        return None',
     '    if not isinstance(step, int):\n        return None',
     'tests/test_agent_flow_step.py::test_步号读不出时不猜'),

    ('Z3 空步骤给「共 0 步」（一句会渲染出来、但没意义的话）',
     'src/octoever/agent/loop.py',
     ('    steps = getattr(spec, "steps", None)\n'
      '    if not steps:\n        return None\n'
      '    return int(step), len(steps)'),
     ('    steps = getattr(spec, "steps", None)\n'
      '    return int(step), len(steps or ())'),
     'tests/test_agent_flow_step.py::test_流程没有步时也不给步号'),

    ('Z4 落库时把缺步号补成 0（实时不显示、刷新变成「第 1 步」）',
     'src/octoever/agent/loop.py',
     ('    if flow_at is not None:\n'
      '        row["step"], row["steps"] = int(flow_at[0]), int(flow_at[1])'),
     ('    a = flow_at or (0, 1)\n'
      '    row["step"], row["steps"] = int(a[0]), int(a[1])'),
     ['tests/test_agent_flow_step.py::test_缺步号时一个键都不写',
      'tests/test_agent_flow_step.py::test_没挂流程的轮在行里没有步号键']),

    # ── ② 两条写路（V4）：替换而不是按键合并 ──
    ('Z5 用量那条写路整行替换（谁后写谁把对方抹掉）',
     'src/octoever/agent/loop.py',
     ('    row = next((r for r in rounds if r.get("iter") == iter_no), None)\n'
      '    if row is None:\n'
      '        row = {"iter": iter_no, **entry}\n'
      '        rounds.append(row)\n'
      '    else:\n'
      '        row.update(entry)'),
     ('    rounds[:] = [r for r in rounds if r.get("iter") != iter_no]\n'
      '    row = {"iter": iter_no, **entry}\n'
      '    rounds.append(row)'),
     'tests/test_agent_flow_step.py::test_先写正文再写用量_步号也不会被抹'),

    # ── ③ 调用点漏传（「实时有、刷新没有」或「某一组输入没有」）──
    ('Z6 落库那条调用点漏传步号（同一屏里两组输入一个有、一个没有）',
     'src/octoever/agent/loop.py',
     '                _note_round(rounds, i, content, flow_at=state["flow_at"])',
     '                _note_round(rounds, i, content)',
     'tests/test_agent_flow_step.py::test_步号快照点在轮开始而不是轮末'),

    # ── ④ 帧的「缺了就不发」（与 `omitted` 的「总是发」方向相反）──
    ('Z7 没挂流程也发 `step: 0`（前端据此显示「第 1 步」）',
     'src/octoever/agent/loop.py',
     ('    frame: dict = {"stage": STAGE_ROUND_START, "iter": iter_idx, "iters": iters,\n'
      '                   "omitted": int(omitted)}\n'
      '    if flow_at is not None:\n'
      '        frame["step"], frame["steps"] = int(flow_at[0]), int(flow_at[1])'),
     ('    frame: dict = {"stage": STAGE_ROUND_START, "iter": iter_idx, "iters": iters,\n'
      '                   "omitted": int(omitted)}\n'
      '    a = flow_at or (0, 1)\n'
      '    frame["step"], frame["steps"] = int(a[0]), int(a[1])'),
     'tests/test_agent_flow_step.py::test_没挂流程时两帧都不发步号键'),

    ('Z8 `round_end` 也不条件发了（没挂流程的收尾帧凭空多两个键）',
     'src/octoever/agent/loop.py',
     ('                   "elapsed_ms": int((time.perf_counter() - t0) * 1000), "ok": ok}\n'
      '    if flow_at is not None:\n'
      '        frame["step"], frame["steps"] = int(flow_at[0]), int(flow_at[1])'),
     ('                   "elapsed_ms": int((time.perf_counter() - t0) * 1000), "ok": ok}\n'
      '    a = flow_at or (0, 1)\n'
      '    frame["step"], frame["steps"] = int(a[0]), int(a[1])'),
     'tests/test_agent_flow_step.py::test_没挂流程时两帧都不发步号键'),

    # ── ⑤ 契约（发了没登记的键 / 版本没抬）──
    ('Z9 契约版本忘了抬（前端按旧口径解新帧）',
     'src/octoever/agent/events.py',
     'CONTRACT_VERSION = 8', 'CONTRACT_VERSION = 3',
     'tests/test_agent_flow_step.py::test_帧载荷的两个键都登记在契约白名单里'),

    ('Z10 `round_end` 的载荷没登记新键（发了没登记 ⇒ 端到端会拦下）',
     'src/octoever/agent/events.py',
     ('    STAGE_ROUND_END: frozenset({"iter", "iters", "elapsed_ms", "ok",\n'
      '                                "step", "steps"}),'),
     '    STAGE_ROUND_END: frozenset({"iter", "iters", "elapsed_ms", "ok"}),',
     'tests/test_agent_flow_step.py::test_帧载荷的两个键都登记在契约白名单里'),

    # ── ⑥ V3：**取错位置**（差一位；这一批最容易错、最难发现的一条）──
    #
    # ⚠️ 这条用**两处编辑**（列表形状 = 原子，一处不算数）：光把快照删掉挪到轮末，
    #    轮首那个引用会 `KeyError` 崩掉 —— 那是「装置炸了」，不是「判据红了」。
    #    所以第一处改写成本轮先置 `None`（＝「这一轮不知道步号」，正是真实错法的后果），
    #    第二处才是真的挪到 `_drive_flow` 之后。
    ('Z11 步号快照挪到轮末（每轮都显示成「下一步」，且不报任何红灯）',
     'src/octoever/agent/loop.py',
     [('                state["flow_at"] = _flow_step_at(flow)',
       '                state["flow_at"] = None  # 变异：真正的快照挪到了轮末'),
      ('                _drive_flow(flow, messages, steps, tool_names)',
       ('                _drive_flow(flow, messages, steps, tool_names)\n'
        '                state["flow_at"] = _flow_step_at(flow)'))],
     ['tests/test_agent_flow_step.py::test_步号快照点在轮开始而不是轮末',
      'tests/test_agent_loop.py::test_带流程时每轮的步号取自轮开始那一刻']),
]
