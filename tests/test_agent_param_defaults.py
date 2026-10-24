"""批 17 · 结构化参数默认值（只做内置方案）—— **强制并值**的判据。

## 本文件守的五条

1. 🔴 **强制覆盖**，⛔ 不是"缺了才补"：模型给了别的值 ⇒ 压回去。
   「只在缺失时补」在**模型自己瞎填一个值时恰好失效**，而"不许模型按偏好改"
   正是这条方案存在的理由（设计稿 §9 ①(b)）。
2. 🔴 **并值先于闸门**：`pre_check` 看到的必须是**真正发出去的那份** args。
   并到闸门之后 ⇒ SSRF 闸门校验的是一份**从没发出去过**的入参。
3. 🔴 **恢复路径照样压**，而且**两边各取一面的"当前"**：值取平台**当前**声明
   （⛔ 不从快照读旧值）、id 集取**快照**（⛔ 不重读配置 —— 在途任务不换规矩）。
4. 🔴 **冲突谁都不赢**：两条方案抢同一个工具 ⇒ 那个工具**一个值都不压**，
   而且**有可见原因**（写侧 400 / 读侧 `catalog` 的 `arg_conflicts` + 一条 warning）。
   ⛔ 不是"先勾的赢"：谁赢取决于存储顺序，而那不是任何人做过的决定。
5. **没有声明 ⇒ args 逐字节不变**：没启用方案的空间今天必须**一模一样**。

⚠️ 本文件**全程跑真装配**（`_scenario_mount` → `resolve_forced_args` → `_run_one_tool`），
只换最外层的三样：配置 store、模块开关、工具集。
⛔ 别图省事去 patch `L._apply_forced` 或 `L.resolve_forced_args` 自己 ——
那样"算出来的值没送到工具手里"这种分歧**测不出来**，而它正是这一批最不能有的错。
"""

from __future__ import annotations

import asyncio
import json

import pytest
from langchain_core.messages import AIMessageChunk

import octoever.agent.loop as L
from octoever.agent.registry import ToolSpec
from octoever.agent.skills import prompt as P
from octoever.agent.skills.catalog import validate_and_split
from tests.test_agent_pause import _ctx, _ScriptedLLM
from tests.test_agent_pause import env as _env_fixture
from tests.test_agent_pause import signal as _signal_fixture

# 🔴 别名 import + 模块级别名赋值（与 `test_agent_scenario_attribution.py` 同一处理）：
# 用例把 `env` / `signal` 写成形参，直接 `from … import env` 会被 ruff 的 F811
# 判成"形参遮蔽同名 import"，而新文件要过 `scripts/lint-diff.sh` 的增量闸。
env = _env_fixture
signal = _signal_fixture


# ═══════════════════════════════════════════════════════════
#  脚手架
# ═══════════════════════════════════════════════════════════


@pytest.fixture(autouse=True)
def _skill_samples(install_skill_samples):
    """本文件**自带样本** —— 出厂「方案 / 流程」注册表自 2026-10-05 起为空。

    见 `docs/archive/agent-skills-removal-plan.md` §0.5（只删内容、留机制）：机制一行未动，
    只是样本不再借生产注册表 —— 测的仍是同一套机制。
    """


def _syn(sid: str = "syn_qa", *, args: dict | None = None, tools=("sql_query",)):
    """一条**合成方案**（⛔ 不用内置那两条：它们的声明是产品口径，用例不该跟着它走）。

    ⚠️ `requires_modules=()` 是刻意的：本文件测的是**并值**，不是模块门
    （模块门由 `tests/test_agent_scenarios.py` 钉）。
    """
    return P.ScenarioSpec(
        id=sid, name=f"合成方案 {sid}", description="测试用",
        instruction="照做。", tools=tuple(tools),
        default_args=dict(args or {}))


def _install(monkeypatch, *specs) -> None:
    """把合成方案塞进注册表。

    🔴 用 `monkeypatch.setitem` **原地改那个 dict**，⛔ 不是换掉 `P.SCENARIOS`：
    `skills/registry.py` 是 `from .prompt import SCENARIOS`（import 期绑死的引用），
    换对象的话 `get_skill` 看不见新方案 ⇒ 写侧 400 那条用例会**假绿**。
    """
    for s in specs:
        monkeypatch.setitem(P.SCENARIOS, s.id, s)


class _Cfg:
    """`agent_config_store` 的替身：只回"勾了哪几条"，并数**被读了几次**。"""

    def __init__(self, ids):
        self.ids = list(ids)
        self.calls = 0

    def scenarios_block(self, _tenant_id):
        self.calls += 1
        return {"scenario_ids": list(self.ids)}

    def uploaded_block(self, _tenant_id):
        return {}


def _patch_cfg(monkeypatch, ids, *, modules=None) -> _Cfg:
    cfg = _Cfg(ids)
    monkeypatch.setattr("octoever.utils.agent_config_store.get_agent_config_store",
                        lambda: cfg)
    monkeypatch.setattr("octoever.utils.tenant_features.get_features",
                        lambda _t: dict(modules if modules is not None else {"nl2sql": True}))
    return cfg


class _Store:
    """循环层碰得到的那些 store 方法（够跑一次带暂停的问答）。"""

    def __init__(self):
        self.req = ""
        self.ckpt: dict = {}

    def control_of(self, _task_id):
        return self.req

    def decision_statuses(self, _task_id):
        return {}

    def save_checkpoint(self, _task_id, payload):
        self.ckpt = payload
        return True


def _call_args(name: str, args: dict, index: int = 0) -> list[AIMessageChunk]:
    """一次**带入参**的工具调用分块流（args 分两片，照真实流式的形状）。"""
    raw = json.dumps(args, ensure_ascii=False)
    cut = len(raw) // 2
    return [
        AIMessageChunk(content="", tool_call_chunks=[
            {"name": name, "args": raw[:cut], "id": f"c_{index}", "index": index}]),
        AIMessageChunk(content="", tool_call_chunks=[
            {"name": None, "args": raw[cut:], "id": None, "index": index}]),
    ]


class _Tool:
    """假工具：记下**每次真正进 handler** 的 args，以及**闸门看到**的 args。

    🔴 两份都要记、⛔ 不能只记一份：设计稿 §4.2 的判别力全在"闸门看到的是哪一份"，
    而"工具拿到的是哪一份"是另一条（两条各自都可能单独坏）。
    """

    def __init__(self, store: _Store, *, gate: asyncio.Event | None = None,
                 pause_on_enter: bool = False):
        self.store = store
        self.gate = gate
        self.armed = pause_on_enter
        self.seen: list[dict] = []
        self.at_gate: list[dict] = []

    def spec(self, name: str = "sql_query") -> ToolSpec:
        def _pre(args):
            self.at_gate.append(dict(args))

        async def _h(args, _ctx):
            self.seen.append(dict(args))
            if self.armed:
                # 「用户此刻点了按钮」——必须在 `await` **之前**同步设置，
                # 否则 K2 竞速的另一方可能先轮询到空值（同 `test_agent_pause.Tools`）。
                self.armed = False
                self.store.req = "pause"
                await self.gate.wait()      # 永不 set ⇒ 这次调用**永远在途**
            return "结果"

        return ToolSpec(
            name=name, description="测试工具", readonly=True, handler=_h,
            pre_check=_pre, replayable=True,
            input_schema={"type": "object",
                          "properties": {"question": {"type": "string"}}})


async def _run(env, cfg, store, llm, specs, *, events=None, **kw):
    env.install(llm, specs)
    out = await asyncio.wait_for(
        L.run_agent("问题", _ctx(), store=store, task_id="t1",
                    on_event=(events.append if events is not None else None), **kw),
        timeout=5)
    return out


# ═══════════════════════════════════════════════════════════
#  1. 没有声明 ⇒ 一个字节都不动（V1）
# ═══════════════════════════════════════════════════════════


def test_没有默认值声明时并值原样回传同一个对象():
    """🔴 判据是**同一个对象**，⛔ 不是"值相等"：拷一份虽然值相等，
    但会让"这份 args 有没有被碰过"在下游**不可判**（而没启用方案的空间
    走这条路的次数是 100%）。

    变异：`_apply_forced` 里去掉 `if not forced:` 那个早返回（无条件 `dict(args)`）
    ⇒ 这里拿到的是一个**不同的对象** ⇒ 红。
    """
    raw = {"question": "查立案数"}
    got, keys = L._apply_forced(raw, None)
    assert got is raw
    assert keys == frozenset()
    got, keys = L._apply_forced(raw, {})
    assert got is raw
    assert keys == frozenset()


@pytest.mark.asyncio
async def test_没声明默认值的方案不改入参(env, monkeypatch):
    """端到端：方案挂着、但它一条 `default_args` 都没写 ⇒ 工具拿到的
    与模型填的**逐字节相同**（同 `data_qa` 今天的形状）。"""
    _patch_cfg(monkeypatch, ["syn_qa"])
    _install(monkeypatch, _syn("syn_qa"))
    st = _Store()
    t = _Tool(st)
    await _run(env, None, st, _ScriptedLLM([
        _call_args("sql_query", {"question": "模型填的"}), _say_plain()]),
        [t.spec()])
    assert t.seen == [{"question": "模型填的"}]
    assert t.at_gate == [{"question": "模型填的"}]


def _say_plain(text: str = "答") -> list[AIMessageChunk]:
    return [AIMessageChunk(content=text)]


# ═══════════════════════════════════════════════════════════
#  2. 强制覆盖（V2）+ 闸门看到的是压过的那份（V3）+ 可区分（V8）
# ═══════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_模型给了别的值也压回去(env, monkeypatch):
    """🔴 **本文件最值钱的一条**：模型填了 `模型填的`，方案声明了 `压过的`
    ⇒ 工具拿到的必须是 `压过的`。

    变异：`_apply_forced` 的 `out.update(forced)` 改成
    `setdefault`（只在缺失时补）⇒ 这里拿到 `模型填的` ⇒ 红。
    """
    _patch_cfg(monkeypatch, ["syn_qa"])
    _install(monkeypatch, _syn("syn_qa", args={"sql_query": {"question": "压过的"}}))
    st = _Store()
    t = _Tool(st)
    await _run(env, None, st, _ScriptedLLM([
        _call_args("sql_query", {"question": "模型填的"}), _say_plain()]),
        [t.spec()])
    assert t.seen == [{"question": "压过的"}], "模型填的值没被压回去 ⇒ 这是'只在缺失时补'"


@pytest.mark.asyncio
async def test_模型没给这个键时补上它(env, monkeypatch):
    """反向：模型一个参数都没填 ⇒ 方案的值补进去（V2 的另一半）。

    ⚠️ 与上一条**是两条用例**：只写一条的话，"覆盖"与"补齐"哪个坏了分不出来。
    """
    _patch_cfg(monkeypatch, ["syn_qa"])
    _install(monkeypatch, _syn("syn_qa", args={"sql_query": {"question": "补上的"}}))
    st = _Store()
    t = _Tool(st)
    await _run(env, None, st, _ScriptedLLM([
        _call_args("sql_query", {}), _say_plain()]), [t.spec()])
    assert t.seen == [{"question": "补上的"}]


@pytest.mark.asyncio
async def test_闸门看到的是压过的那份(env, monkeypatch):
    """🔴 **V3**：`pre_check` 拿到的是**真正发出去**的那份。

    并到闸门之后 ⇒ 闸门校验的是一份**从没发出去过**的入参
    （外部工具那条路上，这就是 SSRF 闸门对着假 args 放行）。

    变异：把 `deny = _run_pre_check(spec, args)` 改成 `... spec, raw)`
    （闸门看模型原件）⇒ 这里拿到 `模型填的` ⇒ 红。
    """
    _patch_cfg(monkeypatch, ["syn_qa"])
    _install(monkeypatch, _syn("syn_qa", args={"sql_query": {"question": "压过的"}}))
    st = _Store()
    t = _Tool(st)
    await _run(env, None, st, _ScriptedLLM([
        _call_args("sql_query", {"question": "模型填的"}), _say_plain()]),
        [t.spec()])
    assert t.at_gate == [{"question": "压过的"}], "闸门看到的是模型原件 ⇒ 并值跑到它后面去了"


@pytest.mark.asyncio
async def test_事件里那几个键带方案标记(env, monkeypatch):
    """🔴 **V8**：trace 上要能看出**哪几个键是后端压的**。

    没有这个标记，一个被压死的值会被复盘者读成"模型知道该这么填"
    —— 那是在拿**平台的**决定给**模型的能力**打分（设计稿 §5-3 / R5）。

    变异：`_brief_args` 里去掉 `_FORCED_MARK`（渲染与模型填的一模一样）⇒ 红。
    """
    _patch_cfg(monkeypatch, ["syn_qa"])
    _install(monkeypatch, _syn("syn_qa", args={"sql_query": {"question": "压过的"}}))
    st = _Store()
    t = _Tool(st)
    ev: list[dict] = []
    await _run(env, None, st, _ScriptedLLM([
        _call_args("sql_query", {"question": "模型填的"}), _say_plain()]),
        [t.spec()], events=ev)
    calls = [e for e in ev if e["stage"] == "tool_call"]
    assert len(calls) == 1
    assert "压过的" in calls[0]["args"]
    assert L._FORCED_MARK in calls[0]["args"], "压上去的键与模型填的长得一样 ⇒ 复盘分不出来"


# ═══════════════════════════════════════════════════════════
#  3. 声明期自检（V7）
# ═══════════════════════════════════════════════════════════


def test_压给不存在的工具时声明期就炸():
    """① 工具名必须是**内置**的（`mcp__…` 也在被拦之列）。

    这个错**本身是静默的**：并值按工具名查，查不到就什么也不做、不报错
    ⇒ 声明写成 `sql_querry` 的后果是"这条方案的默认值**从来没生效过**"。

    变异：`_validate_default_args` 里去掉工具名那一支 ⇒ 这里不抛 ⇒ 红。
    """
    with pytest.raises(ValueError, match="不是平台内置工具"):
        P._validate_default_args("syn", _syn("syn", args={"sql_querry": {"x": 1}}))
    with pytest.raises(ValueError, match="不是平台内置工具"):
        P._validate_default_args(
            "syn", _syn("syn", args={"mcp__crawl__article_parse__extract": {"x": 1}}))


def test_压一个工具不认识的参数时声明期就炸():
    """② 参数名要在该工具的 `input_schema.properties` 里。

    变异：去掉那一支 ⇒ 不抛 ⇒ 红。
    """
    with pytest.raises(ValueError, match="入参里没有这个键"):
        P._validate_default_args(
            "syn", _syn("syn", args={"sql_query": {"questoin": "拼错了"}}))


def test_压一个类型不对的值时声明期就炸():
    """②′ 值类型要与 schema 相容。

    这个错**没有红灯**：闸门可能不认这个键，也可能工具自己 `str()` 一下就用了。
    ⚠️ `1` 给 `"string"` 参数是最常见的写法错误（JSON 里数字没加引号）。

    变异：去掉类型那一支 ⇒ 不抛 ⇒ 红。
    """
    with pytest.raises(ValueError, match="而该参数要 string"):
        P._validate_default_args(
            "syn", _syn("syn", args={"sql_query": {"question": 1}}))


def test_样本里那条爬虫方案声明的条数上限本身是合法的():
    """反向锚：一份**真的**声明要能过自检。

    ⚠️ 少了这条，上面三条把自检写死成"永远抛"也全绿。
    🆕 2026-10-05：出厂注册表已清空（`docs/archive/agent-skills-removal-plan.md` §0.5），
    所以这里的"真的声明"改由**本测试自带的样本**充当（`install_skill_samples`）——
    它证明的仍是同一件事：`_validate_registry` 对合法声明**放行**，而不只是会拦坏的。
    """
    assert P.SCENARIOS["site_briefing"].default_args == {"crawl_run": {"fetch_limit": 20}}
    assert P.SCENARIOS["data_qa"].default_args == {}
    P._validate_registry()          # 不抛即为通过（import 期已经在跑同一条）


# ═══════════════════════════════════════════════════════════
#  4. 冲突（V5 写侧 400 / V6 读侧可见）
# ═══════════════════════════════════════════════════════════


def test_两条方案抢同一个工具的参数时写侧拒绝(monkeypatch):
    """🔴 **V5**：勾选集合里有冲突 ⇒ `ValueError`（路由翻成 400）。

    文案必须说清**哪两条、哪个工具、两个值分别是什么** —— 只回"有冲突"的话，
    用户面对一份几十条工具的清单无从下手。

    变异：`validate_and_split` 里去掉这段 ⇒ 不抛 ⇒ 红。
    """
    _install(monkeypatch,
             _syn("syn_a", args={"sql_query": {"question": "A 的"}}),
             _syn("syn_b", args={"sql_query": {"question": "B 的"}}))
    with pytest.raises(ValueError) as ei:
        validate_and_split(["syn_a", "syn_b"])
    msg = str(ei.value)
    assert "合成方案 syn_a" in msg
    assert "合成方案 syn_b" in msg
    assert "sql_query" in msg
    assert "A 的" in msg and "B 的" in msg


def test_不抢同一个工具的方案可以同时启用(monkeypatch):
    """反向锚：**冲突**才拒，不是"有默认值就拒"。

    ⚠️ 少了这条，上面那条把校验写成"见 default_args 就抛"也全绿。
    """
    _install(monkeypatch,
             _syn("syn_a", args={"sql_query": {"question": "A 的"}}),
             _syn("syn_b", args={"schema_preview": {"table_name": "t"}}))
    assert validate_and_split(["syn_a", "syn_b"]) == (["syn_a", "syn_b"], "", [])


def test_冲突的工具一个值都不压且读侧看得见(monkeypatch):
    """🔴 **V6**：库里躺着冲突配置（写侧拦之前存的 / 发版新加的声明）⇒
    **谁都不压**，而且原因要**看得见**（⛔ 不静默降级成"都不压"）。

    变异：① `_scan_forced` 里去掉 `forced.pop(tool)` ⇒ "先勾的赢" ⇒ 红；
         ② `catalog()` 里把 `arg_conflicts` 去掉 ⇒ 读侧又变静默 ⇒ 红。
    """
    _install(monkeypatch,
             _syn("syn_a", args={"sql_query": {"question": "A 的"}}),
             _syn("syn_b", args={"sql_query": {"question": "B 的"}}))
    block = {"scenario_ids": ["syn_a", "syn_b"]}
    tools = {"sql_query"}
    forced, clash = P.resolve_forced_args(block, tools, set())
    assert forced == {}, "冲突还压了一个值 ⇒ 有一条会静默赢（而赢家由存储顺序决定）"
    assert sorted(clash["sql_query"]) == ["syn_a", "syn_b"]

    items = {i["id"]: i for i in P.catalog(block, tools, set())["items"]}
    for sid in ("syn_a", "syn_b"):
        assert items[sid]["arg_conflicts"] == [{
            "tool": "sql_query", "with": [i for i in ("syn_a", "syn_b") if i != sid],
            "values": {"syn_a": {"question": "A 的"}, "syn_b": {"question": "B 的"}}}]


def test_冲突不影响挂载所以不能塞进blocked_by(monkeypatch):
    """🔴 冲突**不阻止方案挂载**（指令照进 system，只是那个工具的参数压不上）
    ⇒ 它**不能**出现在 `blocked_by` 里：前端的 `usable = not blocked_by`
    会据此画"这一条不会被挂载"，而那是一句**假话**。

    变异：把 `arg_conflicts` 挪进 `reasons` ⇒ 这里的 `usable` 变 False ⇒ 红。
    """
    _install(monkeypatch,
             _syn("syn_a", args={"sql_query": {"question": "A 的"}}),
             _syn("syn_b", args={"sql_query": {"question": "B 的"}}))
    items = {i["id"]: i
             for i in P.catalog({"scenario_ids": ["syn_a", "syn_b"]}, {"sql_query"}, set())["items"]}
    assert items["syn_a"]["usable"] is True
    assert items["syn_a"]["blocked_by"] == []


# ═══════════════════════════════════════════════════════════
#  5. 恢复路径（V4 —— 本批最该写的那条）
# ═══════════════════════════════════════════════════════════


def test_恢复时值取平台当前声明而不是快照(monkeypatch):
    """🔴 **两边各取一面的"当前"**：

    - **值**取 `SCENARIOS` 里**平台当前**的声明（发版即生效）——
      ⛔ 不是快照里"当时压了什么"（那正是设计稿 §4.2 明令禁的"从快照读旧值"）；
    - **id 集**取**快照**（下一条用例钉住"⛔ 不重读配置"）。

    变异：`forced_args_of` 改成回 `{}`（恢复时不压）⇒ 红。
    """
    _install(monkeypatch, _syn("syn_qa", args={"sql_query": {"question": "第一版"}}))
    assert P.forced_args_of(["syn_qa"]) == {"sql_query": {"question": "第一版"}}
    # 平台发版：声明改了
    _install(monkeypatch, _syn("syn_qa", args={"sql_query": {"question": "第二版"}}))
    assert P.forced_args_of(["syn_qa"]) == {"sql_query": {"question": "第二版"}}
    # 平台删了那条方案 / 快照里是个不认识的 id ⇒ 白名单滤掉，⛔ 不抛
    assert P.forced_args_of(["没有了这条"]) == {}


def test_快照里那份id是未知时一个值都不压():
    """🔴 `None`（未知）⇒ `{}`，⛔ 不是"当成空表再回退到当前配置"。

    猜一套出来比不压更糟：那会把一次**读不到**变成一次**看起来正常的**强制，
    同 `AgentTurn.scenario_ids` 那条三态纪律（⛔ 别把"不知道"当成"没有"）。

    变异：`_forced_args_on_resume` 里 `None` 那一支改成去读配置 ⇒ 红。
    """
    assert L._forced_args_on_resume(None) == {}
    assert L._forced_args_on_resume("不是列表") == {}
    assert L._forced_args_on_resume([1, True, "syn_qa"]) == {}   # 非串一律丢


@pytest.mark.asyncio
async def test_恢复时补跑的那一次照样压且用平台当前的值(env, signal, monkeypatch):
    """🔴🔴 **V4：本批最容易漏的那条**。

    链路：模型调工具 ⇒ **调用中**点暂停（K2 竞速）⇒ 这一行落 `interrupted`
    （`replayable=True`）⇒ 恢复时 `_prepare_resume` **重放**它。
    重放走的是 `_run_one_tool` 的**另一条调用点** ⇒ 那里不传 `forced` 的话，
    症状是「暂停过之后就不压了」—— 而它**只在"暂停过"的任务上出现**。

    ⚠️ 顺带钉住**恢复路径一次都不许去碰配置**（`cfg.calls` 在恢复前后都是 0）：
    恢复出来的那一轮 system 整份来自快照（模型看见的还是"启用了这条方案"），
    所以压的值也必须按**快照里那几条**算。⛔ 重读配置的后果是**两套规矩同时生效**。

    变异：`_prepare_resume` 的两个 `_run_one_tool` 调用点去掉 `forced=forced`
    ⇒ 这里第二次的 args 是模型原件 ⇒ 红。
    """
    _install(monkeypatch,
             _syn("syn_qa", args={"sql_query": {"question": "暂停前的值"}}))
    cfg = _patch_cfg(monkeypatch, ["syn_qa"])
    st = _Store()
    t = _Tool(st, gate=asyncio.Event(), pause_on_enter=True)
    # 第一轮：模型调工具，工具刚进去就点暂停 ⇒ 竞速把它取消掉 ⇒ 落 interrupted
    out = await _run(env, cfg, st, _ScriptedLLM([
        _call_args("sql_query", {"question": "模型填的"})]), [t.spec()])
    assert out["paused"] is True
    assert st.ckpt["scenario_ids"] == ["syn_qa"]
    # 第一次进 handler 时就已经被压过（暂停前的那一次也得压）
    assert t.seen == [{"question": "暂停前的值"}]

    # 暂停期间：**平台发版改了声明**（⛔ 不是管理员改勾选 —— 那条路另有红线）
    _install(monkeypatch,
             _syn("syn_qa", args={"sql_query": {"question": "恢复后的值"}}))
    st.req = ""                       # 恢复前清控制面（同 `test_agent_rounds.py`）
    cfg.calls = 0                     # 只数**恢复**这一程读了几次配置
    await _run(env, cfg, st, _ScriptedLLM([_say_plain("答案。")]), [t.spec()],
               resume_from=st.ckpt)
    assert t.seen == [{"question": "暂停前的值"}, {"question": "恢复后的值"}], (
        "重放的那一次没被强制（或者按快照里的旧值压了）")
    assert cfg.calls == 0, "恢复路径去读配置了 ⇒ 在途任务被换了一套规矩"


# ═══════════════════════════════════════════════════════════
#  变异清单（本仓铁律：**没红的用例是空用例**）
# ═══════════════════════════════════════════════════════════
#
#     .venv/bin/python scripts/mutate.py tests/test_agent_param_defaults.py
#
# 🔴 5 元组：`(名字, 目标文件, 旧, 新, 该红的 pytest node 串)`。
# ⚠️ 锚点必须在目标文件里**恰好出现一次**（`mutate.py` 机械校验）。
MUTATIONS = [
    # ① 并值整个不生效
    ("P1 强制并值没接上（args 原样进去）", "src/octoever/agent/loop.py",
     "    args, forced_keys = _apply_forced(raw, (forced or {}).get(name))",
     "    args, forced_keys = raw, frozenset()",
     "tests/test_agent_param_defaults.py::test_模型给了别的值也压回去"),

    # ② 只在缺失时补（= 设计稿 §9 ① 否掉的那个备选）
    ("P2 只在模型没填时才补", "src/octoever/agent/loop.py",
     "    out.update(forced)",
     "    for _k, _v in forced.items():\n        out.setdefault(_k, _v)",
     "tests/test_agent_param_defaults.py::test_模型给了别的值也压回去"),

    # ③ 闸门看模型原件（并值跑到 pre_check 后面去了）
    ("P3 闸门看到的是模型原件", "src/octoever/agent/loop.py",
     "            deny = _run_pre_check(spec, args)",
     "            deny = _run_pre_check(spec, raw)",
     "tests/test_agent_param_defaults.py::test_闸门看到的是压过的那份"),

    # ④ 没有声明时也拷一份（args 不再是同一个对象）
    ("P4 空声明时也拷一份 args", "src/octoever/agent/loop.py",
     "    if not forced:\n        return args, frozenset()",
     "    if not forced:\n        return dict(args), frozenset()",
     "tests/test_agent_param_defaults.py::test_没有默认值声明时并值原样回传同一个对象"),

    # ⑤ 恢复路径不压（"暂停过之后就不压了"）
    ("P5 恢复路径不压参数", "src/octoever/agent/loop.py",
     "    return forced_args_of(ids)",
     "    return {}",
     "tests/test_agent_param_defaults.py::test_恢复时补跑的那一次照样压且用平台当前的值"),

    # ⑥ 恢复路径重读配置（在途任务被换了一套规矩）
    ("P6 恢复时重读配置", "src/octoever/agent/loop.py",
     '        forced = _forced_args_on_resume(resume_from.get("scenario_ids"))',
     '        forced = _scenario_mount(ctx.tenant_id, tool_names)[3] or {}',
     "tests/test_agent_param_defaults.py::test_恢复时补跑的那一次照样压且用平台当前的值"),

    # ⑦ 快照里那个 id 平台上没有了 ⇒ 直取（KeyError 冒到恢复路径上）
    ("P7 未知 id 不滤直接查表", "src/octoever/agent/skills/prompt.py",
     "        [(SCENARIOS[i], (), ()) for i in ids if i in SCENARIOS])",
     "        [(SCENARIOS[i], (), ()) for i in ids])",
     "tests/test_agent_param_defaults.py::test_快照里那份id是未知时一个值都不压"),

    # ⑧ 冲突时"先勾的赢"
    ("P8 冲突时先勾的赢", "src/octoever/agent/skills/prompt.py",
     "    for tool in conflicts:\n        forced.pop(tool, None)",
     "    pass",
     "tests/test_agent_param_defaults.py::test_冲突的工具一个值都不压且读侧看得见"),

    # ⑨ 读侧把冲突藏起来（静默降级）
    ("P9 读侧不报冲突", "src/octoever/agent/skills/prompt.py",
     ('            "arg_conflicts": [\n'
      '                {"tool": t, "with": [i for i in seat if i != sid], "values": dict(seat)}\n'
      '                for t, seat in _arg_conflicts.items() if sid in seat\n'
      '            ],'),
     '            "arg_conflicts": [],',
     "tests/test_agent_param_defaults.py::test_冲突的工具一个值都不压且读侧看得见"),

    # ⑩ 冲突塞进 blocked_by（把"照挂"说成"不会挂"）
    ("P10 冲突塞进 blocked_by", "src/octoever/agent/skills/prompt.py",
     ('        if spec.tools and not any(t["available"] for t in tools):\n'
      '            reasons.append(BLOCKED_TOOL_GONE)'),
     ('        if spec.tools and not any(t["available"] for t in tools):\n'
      '            reasons.append(BLOCKED_TOOL_GONE)\n'
      '        if any(sid in seat for seat in _arg_conflicts.values()):\n'
      '            reasons.append(BLOCKED_ARG_CONFLICT)'),
     "tests/test_agent_param_defaults.py::test_冲突不影响挂载所以不能塞进blocked_by"),

    # ⑪ 写侧不拒冲突
    ("P11 写侧静默放行冲突", "src/octoever/agent/skills/catalog.py",
     "    if clash:\n        detail = ",
     "    if False:\n        detail = ",
     "tests/test_agent_param_defaults.py::test_两条方案抢同一个工具的参数时写侧拒绝"),

    # ⑫ 不抢同一个工具也拒（把判据写成"有默认值就拒"）
    ("P12 见 default_args 就拒", "src/octoever/agent/skills/prompt.py",
     ("        for tool, vals in spec.default_args.items():\n"
      "            if tool in owner and owner[tool] != spec.id:"),
     ("        for tool, vals in spec.default_args.items():\n"
      "            if True:"),
     "tests/test_agent_param_defaults.py::test_不抢同一个工具的方案可以同时启用"),

    # ⑬ 标记没了（被压的键与模型填的长得一样）
    ("P13 trace 里不标'方案强制'", "src/octoever/agent/loop.py",
     '        f"{k}={v}{_FORCED_MARK}" if k in forced else f"{k}={v}"',
     '        f"{k}={v}"',
     "tests/test_agent_param_defaults.py::test_事件里那几个键带方案标记"),

    # ⑭ 声明期不查工具名
    ("P14 声明期不查工具名", "src/octoever/agent/skills/prompt.py",
     "        tspec = builtins.get(tool)\n        if tspec is None:",
     "        tspec = builtins.get(tool)\n        if tspec is None and False:",
     "tests/test_agent_param_defaults.py::test_压给不存在的工具时声明期就炸"),

    # ⑮ 声明期不查参数名
    ("P15 声明期不查参数名", "src/octoever/agent/skills/prompt.py",
     "            prop = props.get(key)\n            if prop is None:",
     "            prop = props.get(key)\n            if prop is None and False:",
     "tests/test_agent_param_defaults.py::test_压一个工具不认识的参数时声明期就炸"),

    # ⑯ 声明期不查值类型
    ("P16 声明期不查值类型", "src/octoever/agent/skills/prompt.py",
     "            if jtype and not _value_matches(val, jtype):",
     "            if False:",
     "tests/test_agent_param_defaults.py::test_压一个类型不对的值时声明期就炸"),
]
