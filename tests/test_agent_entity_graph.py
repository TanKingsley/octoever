"""`entity_graph/session.py` 的公共装配判据（调度侧工具已于 2026-12-01 整体删除）。

研判图谱现在只属于 `/investigation` 壳；调度侧不再有 ToolSpec / handler / SSE 帧。
本文件保留 session 层的三条静默失效面：

1. **装配漂移**：网页与研判壳都必须只调 `entity_graph/session.py`；
2. **种子归一**：类型校验与去重错一次，图上就会多出/少掉不存在的实体；
3. **词表不复位**：`set_extra` 之后异常路径漏 `reset_extra` ⇒ 下一轮沿用上一个
   空间的关系词表（跨空间串味），而它不会让任何断言变红。
"""

from __future__ import annotations

import asyncio

import pytest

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

    「至少要一个种子」曾是 agent 工具那条路的约束；工具已从调度删除，
    ⛔ 更不要把它下沉到这个共用函数 —— 一下沉网页那条路就 400，而界面上写着"可空"
    （实测：2026-11-15 用户报「之前都不需要的啊」）。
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


# ---------------------------------------------------------------- 工具已移除

# 2026-12-01 模块脱离：`entity_graph` 的 ToolSpec / handler / 事件帧已整体从
# `agent/tools.py` / `agent/events.py` / `agent/loop.py` 删除。研判图谱只在
# `/investigation` 壳里；这里只保留 `entity_graph/session.py` 的装配判据。

