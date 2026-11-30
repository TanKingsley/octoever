"""P2-①：研判图谱进对话 —— `session` 公共装配 + `entity_graph` 工具 + 事件通道。

这批的三条静默失效面（都**不报错**，所以必须有判据）：

1. **两处装配漂移**：网页（`api/routes_entity_graph.py`）与对话（`agent/tools.py`）
   各装一遍预算/schema/关系词表 ⇒ 同一个问题两处答得不一样。
   ⇒ 本文件钉住 `entity_graph/session.py` 的行为，两处都只调它。
2. **图出不来**：工具跑完了但没把帧推到父流（`_SUBAGENT_EVENT_SINK`）——
   用户看到的是一句"研判已完成"而屏幕上什么都没有。
3. **词表不复位**：`set_extra` 之后异常路径漏 `reset_extra` ⇒ 下一轮沿用上一个
   空间的关系词表（跨空间串味），而它不会让任何断言变红。
"""

from __future__ import annotations

import asyncio

import pytest

from octoever.agent import loop as L
from octoever.agent.events import STAGE_ENTITY_GRAPH
from octoever.agent.registry import ToolCtx
from octoever.entity_graph import session, vocab
from octoever.entity_graph.gates import SchemaSnapshot

MUTATIONS = [
    ("P2S1 种子不去重",
     "src/octoever/entity_graph/session.py",
     "        if node_id in seen:\n            continue\n", ""),
    ("P2S2 预算上界不再夹", "src/octoever/entity_graph/session.py",
     "    if value > maximum:", "    if False:"),
    ("P2S3 并行步不再夹硬上限",
     "src/octoever/entity_graph/session.py",
     "    max_parallel = min(PARALLEL_HARD_CAP, max(",
     "    max_parallel = min(10 ** 6, max("),
    ("P2S4 取表结构失败时返回空快照（= 所有表都不存在）",
     "src/octoever/entity_graph/session.py",
     "        return SchemaSnapshot(degraded={\"reason\": \"schema_unavailable\",\n"
     "                                        \"tables\": [], \"error\": str(e)[:200]})",
     "        return SchemaSnapshot()"),
    ("P2S5 词表不复位（异常路径串到下一轮）",
     "src/octoever/entity_graph/session.py",
     "        vocab.reset_extra(token)\n", "        pass\n"),
    ("P2T6 循环不认识 entity_graph 帧（图永远到不了对话）",
     "src/octoever/agent/loop.py",
     "        elif stage == STAGE_ENTITY_GRAPH:", "        elif False:"),
]


# ---------------------------------------------------------------- 夹具


class _Connector:
    def __init__(self, fails: bool = False):
        self.fails = fails

    def _get_dialect_name(self):
        return "mysql"

    def get_all_tables_info(self):
        if self.fails:
            raise RuntimeError("连接断了")
        return []


def _wire(monkeypatch, *, connector=None):
    """把 handler 里那几个惰性 import 的工厂换成假的（它们都是模块属性）。"""
    import octoever.api.deps as deps

    conn = connector or _Connector()
    monkeypatch.setattr(deps, "get_connector", lambda *a, **k: conn)
    monkeypatch.setattr(deps, "get_executor", lambda *a, **k: object())
    monkeypatch.setattr(deps, "get_validator", lambda **k: object())
    monkeypatch.setattr(session, "relations", lambda tenant_id: [])
    # 领域包解析会读一次元库（租户覆盖）；测试里固定默认包，⛔ 别让单测连库。
    from octoever.entity_graph import domain_pack

    monkeypatch.setattr(session, "pack_for",
                        lambda tenant_id: domain_pack.DEFAULT_PACK)


def _ctx() -> ToolCtx:
    return ToolCtx(tenant_id="t_eg", username="alice", role="analyst")


# ---------------------------------------------------------------- session 装配


def test_种子类型不认识时把可用类型说出来():
    """模型没有别的途径知道平台实体词表 ⇒ 错误信息必须自带清单。

    变异：换成一句「类型不合法」⇒ 红（模型只能瞎猜，猜错再来一轮）。
    """
    with pytest.raises(ValueError) as ei:
        session.normalize_seeds([{"type": "qq", "id": "123"}])
    msg = str(ei.value)
    assert "qq" in msg
    for key in sorted(vocab.NODE_KEYS):
        assert key in msg, f"可用类型里漏了 {key}"


def test_种子按归一化后的_id_去重():
    """同一个实体说两遍不是错（静默收一次）；⛔ 也不能变成两个节点。

    变异：见 P2S1。
    """
    got = session.normalize_seeds([
        {"type": "phone", "id": "138-0013-8000"},
        {"type": "phone", "id": "13800138000", "label": "张三的号"},
    ])
    assert len(got) == 1 and got[0]["id"] == "phone:13800138000"


def test_种子值已经是节点_id_时归一幂等():
    """🔴 图上给的是**归一化节点 id**（`suspect:1` / `phone:136…`）；再归一一次必须原样。

    失效形态：`suspect:suspect:1` —— 起点是个**不存在的实体**，模型照着它查，
    跑出来一张空图，而三处（前端回填、工具入参、服务端）谁都不报错。
    （2026-11-23 浏览器验证 #503 实测：`continueFromNode` 正是这么喂的。）
    """
    got = session.normalize_seeds([
        {"type": "suspect", "id": "suspect:1"},
        {"type": "phone", "id": "phone:13800138000"},
    ])
    assert [s["id"] for s in got] == ["suspect:1", "phone:13800138000"]
    # ⛔ 只剥**本类型**的前缀：类型对不上时不猜（`phone` 收到 `account:…` 照旧当值处理）
    other = session.normalize_seeds([{"type": "phone", "id": "account:6222"}])
    assert other[0]["id"] == "phone:account:6222"


def test_空种子是合法的_纯条件题没有起点():
    """🔴 网页上「起始实体」可空：纯条件/统计题（"杭州有多少起杀猪盘"）没有"从哪开始"。

    「至少要一个种子」是 **agent 工具**那条路的约束（`agent/tools.py::_entity_graph`），
    ⛔ 下沉到这个共用函数 —— 一下沉网页那条路就 400，而界面上写着"可空"，
    且两边都不觉得对方错了（实测：2026-11-15 用户报「之前都不需要的啊」）。
    """
    assert session.normalize_seeds([]) == []
    assert session.normalize_seeds(None) == []


def test_默认预算大于上限时以上限为准(monkeypatch):
    """`default > max` 的失效形态是"界面写 3 跳、实际按 9 跳跑"，而两处都不报错。

    变异：见 P2S2。
    """
    from octoever.config import settings

    monkeypatch.setattr(settings, "entity_graph_max_depth", 3, raising=False)
    monkeypatch.setattr(settings, "entity_graph_default_depth", 9, raising=False)
    # 请求值本身超上限 / 低于下限 —— 直接把那两条夹取判据钉住
    # （只测 default>max 的话，`min()` 与 `clamp_budget` 互为备份，
    #  变异掉任何一边都不会红 —— 本用例第一版就是这么假绿的）
    assert session.clamp_budget(99, 2, 5) == (5, True)
    assert session.clamp_budget(0, 2, 5) == (1, True)
    depth, _steps, _clamped = session.budgets(None, None)
    # ⚠️ `clamped` 只记**请求**被夹（`depth=None` ⇒ 用默认值，不算被夹）；
    # 这里要钉的是"实际按上限跑"，不是那个痕迹位。
    assert depth == 3


def test_并行步夹到硬上限(monkeypatch):
    """平台配置再大也不能超过 `PARALLEL_HARD_CAP` —— 提示词与线程上界同一个数。

    变异：见 P2S3。
    """
    from octoever.config import settings

    monkeypatch.setattr(settings, "entity_graph_max_parallel_steps", 99, raising=False)
    from octoever.entity_graph.runner import PARALLEL_HARD_CAP

    assert session.limits()[2] == PARALLEL_HARD_CAP


def test_并行步默认五(monkeypatch):
    """2026-11-30 用户拍板：默认 5（不是 0，也不是 3）。"""
    from octoever.config import settings

    monkeypatch.setattr(settings, "entity_graph_max_parallel_steps", 5, raising=False)
    assert session.limits()[2] == 5


def test_取表结构失败必须降级而不是当成空库():
    """🔴 空快照 = 「所有表都不存在」⇒ 每一步查询都会被判表不存在，研判全废。

    变异：见 P2S4。
    """
    snap = session.snapshot(_Connector(fails=True), tenant_id="t", role="viewer",
                            datasource_id="", db_name="", db_names=[])
    assert snap.degraded, "取失败必须留下 degraded 痕迹（否则下游当它是真空库）"
    assert snap.degraded["reason"] == "schema_unavailable"


def test_关系词表装上了且异常路径也复位(monkeypatch):
    """🔴 复位漏了 ⇒ 下一轮沿用这一轮的词表（跨空间串味，零报错）。

    ⚠️ 断言必须与 `set_extra` **在同一个 context 里**：`asyncio.run` 会把协程包成
    Task 并复制当前 context ⇒ 在 `asyncio.run` 外面前后取值，测的是两份不同的
    ContextVar（那样写两条断言都恒真，变异永远不红 —— 本用例第一版就是这么假绿的）。
    """
    seen: list[tuple] = []
    peak = vocab.custom_edge(key="peak", label="P", sources=vocab.NODE_KEYS,
                             targets=vocab.NODE_KEYS, attrs={})

    async def _boom(ctx):
        seen.append(vocab.extra_kinds())
        yield {"event": "query_started", "data": {}}
        raise RuntimeError("模型挂了")

    class _CV:
        @staticmethod
        def load_edges():
            return [vocab.custom_edge(key="x", label="X", sources=vocab.NODE_KEYS,
                                      targets=vocab.NODE_KEYS, attrs={})]

    monkeypatch.setattr(session, "custom_vocab", _CV)
    monkeypatch.setattr(session, "run_entity_graph", _boom)

    async def _run():
        outer = vocab.set_extra([peak])
        try:
            with pytest.raises(RuntimeError):
                async for _ in session.iter_events(object()):
                    pass
            assert [k.key for k in vocab.extra_kinds()] == ["peak"], (
                "异常路径没复位 ⇒ 下一轮沿用上一轮的关系词表（串味，零报错）")
        finally:
            vocab.reset_extra(outer)

    asyncio.run(_run())
    assert seen and [k.key for k in seen[0]] == ["x"], (
        "词表没装上（模型用不出平台加的关系）")


# ---------------------------------------------------------------- 工具规格


def test_工具只读且入参不含授权字段():
    """🔴 `tenant_id` / `role` / `max_rows` 这类只能由外层请求派生（`registry.ToolCtx` 红线）。"""
    from octoever.agent.tools import ENTITY_GRAPH

    assert ENTITY_GRAPH.readonly is True
    assert ENTITY_GRAPH.replayable is False, "每次都重新跑模型 + 查库 ⇒ 不可重放"
    props = ENTITY_GRAPH.input_schema["properties"]
    assert set(props) == {"question", "seeds", "depth", "steps"}
    for forbidden in ("tenant_id", "role", "username", "max_rows", "enable_masking"):
        assert forbidden not in props


def test_工具挂上了且超时表覆盖它():
    from octoever.agent.tools import ENTITY_GRAPH, TOOL_REGISTRY, TOOL_TIMEOUT_SETTING

    assert TOOL_REGISTRY[ENTITY_GRAPH.name] is ENTITY_GRAPH
    assert TOOL_TIMEOUT_SETTING[ENTITY_GRAPH.name] == "agent_tool_entity_graph_timeout"


# ---------------------------------------------------------------- handler


def test_种子不合法时如实回报而不是抛(monkeypatch):
    """`ToolSpec.handler` 的契约是**永不抛**（抛出去就是一次工具失败 + 模型挨一句笼统错误）。"""
    from octoever.agent.tools import _entity_graph

    out = asyncio.run(_entity_graph(
        {"question": "q", "seeds": [{"type": "qq", "id": "1"}]}, _ctx()))
    assert isinstance(out, str) and "可用" in out


def test_种子太多时要求收窄():
    from octoever.agent.tools import _MAX_EG_SEEDS, _entity_graph

    seeds = [{"type": "phone", "id": f"1380000000{i}"} for i in range(_MAX_EG_SEEDS + 1)]
    out = asyncio.run(_entity_graph({"question": "q", "seeds": seeds}, _ctx()))
    assert str(_MAX_EG_SEEDS) in out, "没告诉模型上限是多少，它只会再撞一次"
    assert "重试" in out


def test_数据源不可用时给一句人话(monkeypatch):
    import octoever.api.deps as deps

    from octoever.agent.tools import _entity_graph

    def _raise(*a, **k):
        raise RuntimeError("连接池空")

    monkeypatch.setattr(deps, "get_connector", _raise)
    out = asyncio.run(_entity_graph(
        {"question": "q", "seeds": [{"type": "phone", "id": "13800138000"}]}, _ctx()))
    assert "数据源不可用" in out


def test_跑完把三帧推给父流并把摘要还给模型(monkeypatch):
    """🔴 「图出不来」的判据：帧数 3（start / step / done），且 `done` 带整张图。

    变异：`_eg_publish` 的 done 那行删掉 ⇒ 红（对话里永远只有一句"研判已完成"）。
    """
    from octoever.agent import tools as T

    _wire(monkeypatch)
    monkeypatch.setattr(session, "snapshot",
                        lambda *a, **k: SchemaSnapshot())
    graph = {"nodes": [{"id": "phone:1"}], "edges": [], "truncated": False}

    async def _fake(ctx, pack=None):
        yield {"event": "query_started", "data": {}}
        for i in range(2):
            yield {"event": "step_result", "data": {"step_id": i + 1, "ok": True}}
        yield {"event": "done", "data": {
            "termination": {"reason": "done", "message": "预算内跑完"},
            "summary": "s", "stats": {"nodes": 1, "edges": 0, "steps_used": 2},
            "truncated": False, "graph": graph, "steps": [{"id": 1}],
            "brief": "## 取证摘要\n- 有一条"}}

    monkeypatch.setattr(session, "iter_events", _fake)
    frames: list[dict] = []
    tok = L._SUBAGENT_EVENT_SINK.set(frames.append)
    try:
        out = asyncio.run(T._entity_graph(
            {"question": "这号怎么连的", "seeds": [{"type": "phone", "id": "13800138000"}]},
            _ctx()))
    finally:
        L._SUBAGENT_EVENT_SINK.reset(tok)

    assert [f["phase"] for f in frames] == ["start", "step", "step", "done"], frames
    assert all(f["stage"] == STAGE_ENTITY_GRAPH for f in frames)
    assert frames[-1]["graph"] == graph
    assert "1 个节点" in out and "取证摘要" in out
    assert "画在对话里" in out, "必须如实告诉模型图已经给用户看了（否则它会复述一遍）"


def test_没有父流通道时照样跑完():
    """`_SUBAGENT_EVENT_SINK` 为 None（评测回放 / 直调 handler）⇒ 静默跳过，⛔ 不炸。"""
    from octoever.agent.tools import _eg_publish

    assert L._SUBAGENT_EVENT_SINK.get() is None
    _eg_publish({"stage": STAGE_ENTITY_GRAPH, "phase": "start"})


# ---------------------------------------------------------------- 通道


def test_循环把图谱帧原样透传并挂上_idx():
    """新 stage 必须在 `_subagent_sink` 那一支里 —— 否则前端只当成子运行进度（或者干脆丢）。

    变异：见 P2T6。
    """
    out: list[dict] = []
    sink = L._subagent_sink(out.append, "7")
    sink({"stage": STAGE_ENTITY_GRAPH, "phase": "done", "graph": {"nodes": []},
          "idx": "不该被采信"})
    assert out == [{"stage": STAGE_ENTITY_GRAPH, "idx": "7", "phase": "done",
                    "graph": {"nodes": []}}]
