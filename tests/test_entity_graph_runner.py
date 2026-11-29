"""实体关系检索 P0-3：取数循环 + 预算 + 终止契约（`entity_graph/runner.py`）。

本文件钉住的五条口径：

1. 🔴 **一次流恰好一个 `done`**，且 `termination.reason` 按真实原因区分
   （`complete` / `depth` / `steps` / `time` / `model_error` / `cancelled`）。
2. 🔴 **被拒的步也计入步数预算**，且**仍然有一行 `step_result`**（否则界面上这一步消失）。
3. 🔴 **`empty` 不终止** —— 没数据不是错误，模型可以换 SQL 再试。
4. 🔴 **跳数用尽即终止**（`depth`），⛔ 不是"再来一步试试"。
5. 🔴 **图只画 `produces` 声明的东西**：结果里的其它列再像实体也不进图。
"""

from __future__ import annotations

import asyncio
import json
import threading

import pytest

from octoever.db.executor import ExecuteResult
from octoever.entity_graph import prompt as P
from octoever.entity_graph.gates import SchemaSnapshot
from octoever.entity_graph.runner import RunnerContext, run_entity_graph
from octoever.validator.sql_validator import SQLValidator

# ---------------------------------------------------------------- 假件


class _Msg:
    def __init__(self, text: str):
        self.content = text


class FakeLLM:
    """按顺序吐出预设输出；用尽后一律「结束」。"""

    def __init__(self, outputs=()):
        self.outputs = list(outputs)
        self.calls: list[list] = []

    async def ainvoke(self, messages):
        self.calls.append(list(messages))
        if not self.outputs:
            return _Msg(json.dumps({"finished": True, "summary": "已够"}))
        item = self.outputs.pop(0)
        if isinstance(item, Exception):
            raise item
        return _Msg(item if isinstance(item, str) else json.dumps(item))


class FakeExecutor:
    def __init__(self, results=()):
        self.results = list(results)
        self.calls: list[dict] = []

    def validate(self, sql, allow_dml=False):
        return True, None

    def execute(self, sql, allow_dml=False, max_rows=None, tenant_id=None, guard_sql=None):
        self.calls.append({"sql": sql, "guard_sql": guard_sql})
        if self.results:
            return self.results.pop(0)
        return ExecuteResult(success=True, sql="", columns=[], rows=[], row_count=0)


def _ok(columns, rows, *, truncated=False):
    return ExecuteResult(success=True, sql="", columns=list(columns),
                         rows=[tuple(r) for r in rows], row_count=len(rows),
                         truncated=truncated)


class _BySqlExecutor(FakeExecutor):
    """按 SQL 里的标记返回结果。

    🔴 并行批次里 `FakeExecutor.results.pop(0)` 的弹出顺序取决于**线程完成顺序**，
    测试结果会随机错位。这里按 SQL 内容映射，顺序无关。
    """

    def __init__(self, mapping):
        super().__init__([])
        self.mapping = mapping
        self._lock = threading.Lock()

    def execute(self, sql, allow_dml=False, max_rows=None, tenant_id=None, guard_sql=None):
        with self._lock:
            self.calls.append({"sql": sql, "guard_sql": guard_sql})
        for marker, result in self.mapping.items():
            if marker in sql:
                return result
        return ExecuteResult(success=True, sql="", columns=[], rows=[], row_count=0)


def _schema() -> SchemaSnapshot:
    return SchemaSnapshot(
        table_names={"case_call_record"},
        columns={"case_call_record": {"caller_phone", "callee_phone", "cnt"}},
    )


def _ctx(llm, executor, **over) -> RunnerContext:
    kw = dict(
        tenant_id="t-runner", username="tester", role="", dialect="mysql",
        schema=_schema(), validator=SQLValidator(dialect="mysql"),
        executor=executor, question="从种子号码找人", llm=llm,
        seeds=[{"id": "phone:13600010001", "type": "phone", "label": "13600010001"}],
        depth=3, steps=6, time_budget=30.0, audit_enabled=False,
        breaker_enabled=False,
    )
    kw.update(over)
    return RunnerContext(**kw)


def _step(**over) -> dict:
    raw = {
        "purpose": "找通话对象",
        "sql": ("SELECT callee_phone AS peer, COUNT(*) AS cnt FROM case_call_record "
                "WHERE caller_phone = :seed GROUP BY callee_phone"),
        "params": {"seed": "13600010001"},
        "produces": {
            "nodes": [{"type": "phone", "id_col": "peer"}],
            "edges": [{"kind": "calls",
                       "source": {"ref": "node", "id": "phone:13600010001"},
                       "target": {"type": "phone", "id_col": "peer"},
                       "attrs": ["cnt"]}],
        },
        "advances_depth": 1,
    }
    raw.update(over)
    return raw


def _run(ctx) -> list[dict]:
    async def go():
        return [ev async for ev in run_entity_graph(ctx)]
    return asyncio.run(go())


def _names(events) -> list[str]:
    return [e["event"] for e in events]


def _done(events) -> dict:
    dones = [e for e in events if e["event"] == "done"]
    assert len(dones) == 1, f"done 应当恰好一个，实际 {len(dones)}"
    return dones[0]["data"]


@pytest.fixture(autouse=True)
def _no_rls(monkeypatch):
    def _apply(**kw):
        class R:
            blocked = None
            applied = False
            sql = kw["sql"]
            code = ""
            bypassed = False
            rule_ids: list = []
            rule_details: list = []
        return R()
    monkeypatch.setattr("octoever.utils.rls_policy.apply_rls", _apply)
    monkeypatch.setattr("octoever.utils.column_acl.hidden_columns_any_table",
                        lambda *a, **kw: set())


# ---------------------------------------------------------------- 正常链


def test_正常两步后模型结束_事件顺序与终止契约():
    llm = FakeLLM([_step()])
    ex = FakeExecutor([_ok(["peer", "cnt"], [["13900000001", 3]])])
    events = _run(_ctx(llm, ex))
    names = _names(events)
    assert names[0] == "query_started"
    assert names[-1] == "done"
    assert names.count("done") == 1
    # 一个执行步：step_started → step_sql → step_result → graph_delta
    assert names.index("graph_delta") > names.index("step_result")
    done = _done(events)
    assert done["termination"]["reason"] == "complete"
    assert done["stats"]["nodes"] == 2
    assert done["stats"]["edges"] == 1
    assert done["stats"]["steps_used"] == 2  # 第 2 轮是结束消息，也算一步


def test_图只画produces声明的东西():
    """结果里多一列 `victim_name`：没在 produces 点名 ⇒ 不进图。"""
    step = _step(
        sql=("SELECT callee_phone AS peer, COUNT(*) AS cnt, '张三' AS victim_name "
             "FROM case_call_record WHERE caller_phone = :seed GROUP BY callee_phone"),
    )
    ex = FakeExecutor([_ok(["peer", "cnt", "victim_name"], [["139", 1, "张三"]])])
    done = _done(_run(_ctx(FakeLLM([step]), ex)))
    ids = {n["id"] for n in done["graph"]["nodes"]}
    assert ids == {"phone:13600010001", "phone:139"}
    assert all(n["type"] != "victim" for n in done["graph"]["nodes"])


def test_空结果不终止():
    llm = FakeLLM([_step(), _step(purpose="换条线索")])
    ex = FakeExecutor([_ok(["peer", "cnt"], []), _ok(["peer", "cnt"], [["139", 1]])])
    events = _run(_ctx(llm, ex))
    results = [e["data"] for e in events if e["event"] == "step_result"]
    assert results[0]["state"] == "empty"
    assert results[1]["state"] == "ok"
    assert _done(events)["termination"]["reason"] == "complete"
    assert len(ex.calls) == 2


def test_被拒的步计步数且仍有一行step_result():
    raw = _step()
    raw["produces"]["edges"][0]["kind"] = "spouse"
    events = _run(_ctx(FakeLLM([raw]), FakeExecutor()))
    names = _names(events)
    assert "step_verdict" in names
    verdict = next(e["data"] for e in events if e["event"] == "step_verdict")
    assert verdict["code"] == "bad_kind"
    results = [e["data"] for e in events if e["event"] == "step_result"]
    assert results[0]["state"] == "denied"
    assert _done(events)["stats"]["steps_used"] == 2  # 被拒那步 + 结束消息


def test_坏JSON收到提示后可以继续():
    llm = FakeLLM(["我不是 JSON", _step()])
    ex = FakeExecutor([_ok(["peer", "cnt"], [["139", 1]])])
    events = _run(_ctx(llm, ex))
    codes = [e["data"]["code"] for e in events if e["event"] == "step_verdict"]
    assert codes == ["bad_json"]
    # 第二次模型调用必须看得到「输出不是合法 JSON」的提示
    last_human = llm.calls[1][-1].content
    assert "JSON" in last_human
    assert _done(events)["termination"]["reason"] == "complete"


def test_结束消息夹带别的键被拒():
    llm = FakeLLM([{"finished": True, "summary": "够了", "sql": "SELECT 1"}])
    events = _run(_ctx(llm, FakeExecutor()))
    codes = [e["data"]["code"] for e in events if e["event"] == "step_verdict"]
    assert codes == ["bad_finish"]


# ---------------------------------------------------------------- 预算


def test_跳数用尽即终止且原因如实():
    ex = FakeExecutor([_ok(["peer", "cnt"], [["139", 1]]),
                       _ok(["peer", "cnt"], [["138", 1]])])
    llm = FakeLLM([_step(), _step()])
    done = _done(_run(_ctx(llm, ex, depth=2, steps=10)))
    assert done["termination"]["reason"] == "depth"
    assert len(ex.calls) == 2
    assert done["stats"]["steps_used"] == 2


def test_步数用尽终止且原因不是depth():
    step = _step(advances_depth=0)
    llm = FakeLLM([step, step, step])
    ex = FakeExecutor([_ok(["peer", "cnt"], [["139", 1]])] * 3)
    done = _done(_run(_ctx(llm, ex, depth=5, steps=2)))
    assert done["termination"]["reason"] == "steps"
    assert done["stats"]["steps_used"] == 2


def test_深度为0时推进步被拒且不执行():
    llm = FakeLLM([_step()])
    ex = FakeExecutor()
    events = _run(_ctx(llm, ex, depth=0))
    verdict = next(e["data"] for e in events if e["event"] == "step_verdict")
    assert verdict["gate"] == "depth"
    assert verdict["code"] == "depth_exhausted"
    assert ex.calls == []
    assert _done(events)["termination"]["reason"] == "depth"


def test_超时终止():
    llm = FakeLLM([_step()])
    ex = FakeExecutor([_ok(["peer", "cnt"], [["139", 1]])])
    events = _run(_ctx(llm, ex, time_budget=-1.0))
    assert ex.calls == []
    assert _done(events)["termination"]["reason"] == "time"


def test_取消终止():
    events = _run(_ctx(FakeLLM([_step()]), FakeExecutor(), cancel=lambda: True))
    assert _done(events)["termination"]["reason"] == "cancelled"


def test_模型异常终止且仍只有一个done():
    events = _run(_ctx(FakeLLM([RuntimeError("boom")]), FakeExecutor()))
    done = _done(events)
    assert done["termination"]["reason"] == "model_error"
    assert "boom" in done["termination"]["message"]


# ---------------------------------------------------------------- 提示词


def test_系统提示逐字节稳定_预算不在里面逐轮变():
    schema = _schema()
    one = P.system_prompt(schema=schema, seeds=[{"id": "phone:1", "type": "phone"}],
                          depth=2, steps=8, dialect="mysql")
    two = P.system_prompt(schema=schema, seeds=[{"id": "phone:1", "type": "phone"}],
                          depth=2, steps=8, dialect="mysql")
    assert one == two
    assert "calls（通话）" in one
    assert "case_call_record" in one
    # 表结构块不许出现被裁掉的列（白名单本身就是裁过的）
    assert "id_card" not in one


def test_条件问题先聚合再按TopK展开_且K进提示词():
    """P1 条件研判：没有锚点时先聚合，再从证据最强的至多 K 个对象展开。

    K **只进提示词**（模型据此写 `LIMIT`），⛔ 不在程序侧截断聚合统计 ——
    截断会把「这类条件摊开了多大」的结论直接改小。
    """
    schema = _schema()
    text = P.system_prompt(schema=schema, seeds=[], depth=2, steps=8,
                           dialect="mysql", top_k=3)
    assert "条件问题" in text and "先聚合" in text
    assert "Top-3" in text and "LIMIT 3" in text
    assert "TOP_K_PLACEHOLDER" not in text
    # 🔴 Top-K 之后只许从图上已有 id 继续：实测模型会按地区条件重查全量，
    #    把另一群互不相干的人画进同一张图 ⇒ 图必然零散。
    assert "此后只从图上已有节点继续" in text
    assert "⛔ 不许再用地区 / 类型 / 金额" in text
    assert "共享实体" in text and "N 个互不相连的案件/对象" in text

    # 默认 K=10（与 `RunnerContext.top_k` 同档），且逐字节稳定
    a = P.system_prompt(schema=schema, seeds=[], depth=2, steps=8, dialect="mysql")
    b = P.system_prompt(schema=schema, seeds=[], depth=2, steps=8, dialect="mysql")
    assert a == b and "Top-10" in a


def test_语义层表关联只下发ACL后可见的两端():
    """类型字典接线：`case_info.case_type → case_type_dict.type_code` 从列名猜不出来，
    关系必须来自语义层并进提示词。

    🔴 可见性跟 schema 那份 **ACL 后**的快照走：任一端的表不在可查范围、或列被裁，
    整条关系都不下发 —— 否则等于把被保护的表名/列名写进提示词。
    """
    # 🔴 用**限定名**建快照：真实 `SchemaSnapshot` 存的是 `TableInfo.qualified_name`
    # （`db.table`），而语义层关系写裸表名。不比裸名 ⇒ 关联永远为空且不报错。
    schema = SchemaSnapshot(
        table_names={"demo.case_info", "demo.case_type_dict", "demo.case_suspect"},
        columns={"demo.case_info": {"case_id", "case_type"},
                 "demo.case_type_dict": {"type_code", "type_name"},
                 "demo.case_suspect": {"suspect_id"}},  # id_card 被列级权限裁掉
    )
    rels = [
        {"from_col": "case_info.case_type", "to_col": "case_type_dict.type_code",
         "description": "案件 → 案件类型字典"},
        {"from_col": "case_suspect.id_card", "to_col": "case_info.case_type",
         "description": "被裁列 ⇒ 不下发"},
        {"from_col": "case_info.case_id", "to_col": "case_victim.case_id",
         "description": "不可见表 ⇒ 不下发"},
    ]
    text = P.system_prompt(schema=schema, seeds=[], depth=2, steps=8,
                           dialect="mysql", relations=rels)
    assert "已知表关联" in text
    assert "case_info.case_type = case_type_dict.type_code" in text
    assert "id_card" not in text and "case_victim" not in text

    # 没有关系 ⇒ 整块不出现（⛔ 留一个空标题）
    assert "已知表关联" not in P.system_prompt(
        schema=schema, seeds=[], depth=2, steps=8, dialect="mysql", relations=[])


def test_表结构降级时不下发表关联():
    """表结构都没读到 ⇒ 关联的可见性无从判断 ⇒ 一律不下发（⛔ 猜）。"""
    schema = SchemaSnapshot(degraded={"reason": "schema_unavailable"})
    text = P.system_prompt(
        schema=schema, seeds=[], depth=2, steps=8,
        relations=[{"from_col": "case_info.case_type",
                    "to_col": "case_type_dict.type_code"}])
    assert "已知表关联" not in text


def test_custom边上限从RunnerContext传入():
    """custom 边上限是平台配置 → `RunnerContext.max_custom_edges` → `ResultGraph`。

    这条走真实循环：上限 0 ⇒ 该边被丢，`truncated.why` 里有 `custom`，
    ⛔ 不是悄悄画上（P1 把写死的 `MAX_CUSTOM=20` 抬成可配）。
    """
    step = {
        "purpose": "查同住关系",
        "sql": ("SELECT callee_phone AS peer FROM case_call_record "
                "WHERE caller_phone = :seed"),
        "params": {"seed": "13600010001"},
        "produces": {
            "nodes": [{"type": "phone", "id_col": "peer"}],
            "edges": [{"kind": "custom",
                       "source": {"ref": "node", "id": "phone:13600010001"},
                       "target": {"type": "phone", "id_col": "peer"},
                       "attrs": [], "label": "同住", "meaning": "登记地址相同"}],
        },
        "advances_depth": 0,
    }
    ex = FakeExecutor([_ok(["peer"], [["13900000001"]])])
    events = _run(_ctx(FakeLLM([step]), ex, max_custom_edges=0))
    done = _done(events)
    assert done["graph"]["counts"]["custom_edges"] == 0
    assert "custom" in (done["graph"]["truncated"]["why"] or [])


def test_条件问题每轮回执提醒只按已有id展开_锚点问题不打扰():
    """无种子 = 条件问题：每轮回执都要把「只按已画出的 id 展开」再说一次。

    实测原因：模型在 Top-K 之后按地区条件重查全量（`WHERE suspect_id IN (子查询)`），
    把另一群与 top-K 无关的人画进图里 ⇒ 多个互不相连的组。锚点问题有种子，
    没有这个约束，⛔ 不要每轮都念一遍。
    """
    from octoever.entity_graph.graph import ResultGraph

    outcome = {"state": "ok", "row_count": 2, "rows": [], "columns": []}

    condition = ResultGraph()
    condition.add_node("case:c1", node_type="case", step_id=1)
    condition.add_node("suspect:s1", node_type="suspect", step_id=1)
    condition.add_edge("involved_case", "suspect:s1", "case:c1", step_id=1)
    text = P.step_feedback(step_id=2, outcome=outcome, delta=None, graph=condition,
                           depth_left=2, steps_left=6)
    assert "条件问题" in text and "只能从上面列出的节点 id 出发展开" in text
    assert "共享实体" in text

    anchor = ResultGraph()
    anchor.add_node("phone:1", node_type="phone", step_id=0)
    anchor.add_node("phone:2", node_type="phone", step_id=1)
    anchor.add_edge("calls", "phone:1", "phone:2", step_id=1)
    text = P.step_feedback(step_id=2, outcome=outcome, delta=None, graph=anchor,
                           depth_left=2, steps_left=6)
    assert "条件问题" not in text

    # 还没画出任何节点（第一步聚合）⇒ 不提醒，此时 Top-K 还没选
    text = P.step_feedback(step_id=1, outcome=outcome, delta=None,
                           graph=ResultGraph(), depth_left=2, steps_left=6)
    assert "条件问题" not in text


def test_图摘要只统计画出来的():
    from octoever.entity_graph.graph import ResultGraph

    g = ResultGraph()
    g.add_node("phone:1", node_type="phone", step_id=0)
    g.add_node("phone:2", node_type="phone", step_id=1)
    g.add_edge("calls", "phone:1", "phone:2", step_id=1)
    text = P.graph_digest(g)
    assert "节点 2" in text
    assert "关系 1" in text


def test_图摘要把零度节点标成不可展开的叶子():
    """0 度节点是线索，⛔ 不能再当展开起点（用户口径：没有对应边就暂停）。

    种子即使 0 度也必须留在「可继续展开」里 —— 第一步还没连边时它本来就没有度，
    把它划成叶子会让模型第一步之后立刻停住。
    """
    from octoever.entity_graph.graph import ResultGraph

    g = ResultGraph()
    g.add_node("phone:1", node_type="phone", step_id=0)
    g.add_node("phone:2", node_type="phone", step_id=1)
    g.add_node("phone:3", node_type="phone", step_id=2)
    g.add_edge("calls", "phone:1", "phone:2", step_id=1)
    text = P.graph_digest(g)
    linked, _, leaves = text.partition("孤立节点")
    assert "phone:1" in linked and "phone:2" in linked
    assert "phone:3" in leaves
    assert "⛔" in leaves
    assert "phone:1" not in leaves and "phone:2" not in leaves

    # 种子 0 度时仍算可展开
    only_seed = ResultGraph()
    only_seed.add_node("phone:1", node_type="phone", step_id=0)
    text = P.graph_digest(only_seed)
    assert "孤立节点" not in text
    assert "phone:1" in text.split("孤立节点")[0]


# ---------------------------------------------------------------- SSE 序列化边界


def test_SSE帧能编码取数结果里的Decimal与日期():
    """🔴 取数结果里的 `DECIMAL / DATE / TIME / bytes` 必须能过 SSE 编码。

    事故现场（2026-11-15，:8000 实测）：`routes_entity_graph.py` 的 `event_stream`
    直接 `json.dumps(event)`，MySQL 的 `DECIMAL` 让整条流在 `step_result` 处断掉，
    前端只看到一个 `model_error`，像是模型挂了。这条用例走**真实循环 + 真实 SSE 帧**，
    而不是只测编码函数 —— 只测函数的话，路由漏传 `default=` 仍然全绿。
    """
    from datetime import date, timedelta
    from decimal import Decimal

    from octoever.api.routes_entity_graph import _sse_frame
    from octoever.entity_graph.serde import json_default as _json_default

    # `calls` 支持的属性是 cnt/dur/…（见 `vocab`）；Decimal 放 `cnt` 上：它既进
    # `step_result.rows`，又会累加进 `done.graph` 的边属性，两个出口都被覆盖。
    step = _step()
    ex = FakeExecutor([_ok(
        ["peer", "cnt", "victim", "seen", "dur"],
        [["13900000001", Decimal("12.30"), "张某".encode(), date(2026, 11, 15),
          timedelta(seconds=83)]],
    )])
    events = _run(_ctx(FakeLLM([step]), ex))
    assert any(e["event"] == "step_result" for e in events)

    frames = [_sse_frame(e) for e in events]      # 编码失败会在这里抛 TypeError
    joined = "".join(frames)
    assert '"cnt": 12.3' in joined               # Decimal 按仓里既有口径落成 float
    assert "2026-11-15" in joined                # 日期 ISO
    assert "0:01:23" in joined                   # TIME（timedelta）走 str
    assert "张某" in joined                       # bytes 按 utf-8 解码
    assert joined.count("data: ") == len(events)
    assert all(f.endswith("\n\n") for f in frames)

    with pytest.raises(TypeError):
        _json_default(object())


def test_路由的每条SSE帧都走_sse_frame():
    """⛔ 别再新增裸 `json.dumps` 出口：漏一处就断一次流，而且只在有数据时断。"""
    from pathlib import Path

    src = Path("src/octoever/api/routes_entity_graph.py").read_text(encoding="utf-8")
    assert src.count("json.dumps(") == 1, "`json.dumps` 只允许出现在 `_sse_frame` 里"
    assert src.count("_sse_frame(") >= 3, "定义 + 两处出口（正常帧 / 异常兜底帧）"


def test_没有边接到已有图_不消耗跳数():
    """🔴 只产出节点、没有跨边界的边 ⇒ 不算推进，跳数不减。

    事故现场（2026-11-15）：深度 5 / 步数 15 跑出一堆孤立分支。模型把
    「查号码归属」这类旁支声明成 `advances_depth=1`，旧逻辑照单全收 ——
    跳数被花在与主图无关的叶子上，图变成一片散点。
    """
    side = {
        "purpose": "查号码归属",
        "sql": ("SELECT callee_phone AS peer FROM case_call_record "
                "WHERE caller_phone = :seed"),
        "params": {"seed": "13600010001"},
        # 只有节点，没有 edges ⇒ 接不回种子
        "produces": {"nodes": [{"type": "phone", "id_col": "peer"}]},
        "advances_depth": 1,
    }
    ex = FakeExecutor([
        _ok(["peer"], [["13900000001"]]),          # 旁支：不推进
        _ok(["peer", "cnt"], [["13900000002", 3]]),  # 正常：接到种子 ⇒ 推进
    ])
    llm = FakeLLM([side, _step()])
    events = _run(_ctx(llm, ex, depth=1, steps=4))
    done = _done(events)
    assert done["termination"]["reason"] == "depth", done["termination"]
    assert done["stats"]["steps_used"] == 2
    assert done["steps"][0]["advanced"] is False
    assert done["steps"][0]["advances_depth"] is True
    assert done["steps"][1]["advanced"] is True
    # 第一步没扣跳数 ⇒ 第二步才有跳数可扣（否则第一步后就 depth 终止了）
    feedback = llm.calls[1][-1]
    assert "叶子" in str(getattr(feedback, "content", feedback))


# ---------------------------------------------------------------- 并行独立步


def _batch(*steps) -> dict:
    return {"steps": list(steps)}


def _two_independent():
    """两个只依赖种子的步（都从种子接边，彼此不引用）。"""
    return (_step(params={"seed": "13600010001"}),
            _step(params={"seed": "13600020002"}))


def test_并行批次按声明顺序合并与发事件():
    """🔴 完成顺序取决于数据库；**图与事件必须是声明顺序**（可复现）。

    一步都没有依赖另一步：两者的边都接在种子（`phone:13600010001`）上。
    """
    a, b = _two_independent()
    ex = _BySqlExecutor({
        "13600010001": _ok(["peer", "cnt"], [["13900000001", 3]]),
        "13600020002": _ok(["peer", "cnt"], [["13900000002", 5]]),
    })
    llm = FakeLLM([_batch(a, b)])
    events = _run(_ctx(llm, ex, max_parallel_steps=2, depth=3, steps=6))
    done = _done(events)
    assert done["termination"]["reason"] == "complete"
    assert done["stats"]["nodes"] == 3 and done["stats"]["edges"] == 2
    assert done["stats"]["steps_used"] == 3  # 一批 2 步 + 结束消息 1 步

    started = [e["data"]["step_id"] for e in events if e["event"] == "step_started"]
    results = [e["data"]["step_id"] for e in events if e["event"] == "step_result"]
    sqls = [e["data"]["step_id"] for e in events if e["event"] == "step_sql"]
    # 第 1 行的 step_started 在模型调用前就发了（那时还不知道是批次），
    # 第 3 行是结束消息那一轮。批次补发的只有第 2 行 ⇒ 不出现重复帧。
    assert started == [1, 2, 3] and results == [1, 2] and sqls == [1, 2]
    # 批内两行的 step_started 都在任何结果之前（时间线先建两行）
    names = [e["event"] for e in events]
    starts = [i for i, n in enumerate(names) if n == "step_started"][:2]
    assert len(starts) == 2 and max(starts) < names.index("step_result")
    # 批后一条 Human 消息里两步的回执都在
    feedback = str(getattr(llm.calls[1][-1], "content", ""))
    assert "第 1 步结果" in feedback and "第 2 步结果" in feedback


def test_批内引用同批产出的节点_整批拒绝且一步都不执行():
    """🔴 独立性由**批前**节点 id 集合判定，不是模型自述。

    第 2 步把边接到「第 1 步才会产出的节点」上 ⇒ 解析失败 ⇒ 整批不执行。
    """
    a, b = _two_independent()
    b["produces"]["edges"][0]["source"] = {"ref": "node", "id": "phone:13900000001"}
    ex = _BySqlExecutor({
        "13600010001": _ok(["peer", "cnt"], [["13900000001", 3]]),
        "13600020002": _ok(["peer", "cnt"], [["13900000002", 5]]),
    })
    events = _run(_ctx(FakeLLM([_batch(a, b)]), ex, max_parallel_steps=2))
    verdict = next(e["data"] for e in events if e["event"] == "step_verdict")
    assert verdict["code"] == "bad_batch"
    assert "第 2 步" in verdict["message"]
    assert ex.calls == []
    results = [e["data"] for e in events if e["event"] == "step_result"]
    assert len(results) == 1 and results[0]["state"] == "denied"


def test_未开启并行时批次形状被拒():
    """默认关：模型若仍发 `{"steps": [...]}`，明确告诉它一次只交一步。"""
    events = _run(_ctx(FakeLLM([_batch(_step())]), FakeExecutor(), max_parallel_steps=0))
    verdict = next(e["data"] for e in events if e["event"] == "step_verdict")
    assert verdict["code"] == "parallel_disabled"
    assert _done(events)["stats"]["steps_used"] == 2  # 被拒的轮 + 结束消息


def test_批内推进跳数超预算_整批拒绝但不终止():
    """跳数在批前预留：声明推进 2 跳但只剩 1 跳 ⇒ 整批拒（⛔ 执行一半）。"""
    a, b = _two_independent()
    ex = FakeExecutor()
    events = _run(_ctx(FakeLLM([_batch(a, b)]), ex,
                       max_parallel_steps=2, depth=1))
    verdict = next(e["data"] for e in events if e["event"] == "step_verdict")
    assert verdict["gate"] == "depth" and verdict["code"] == "depth_exhausted"
    assert ex.calls == []
    assert _done(events)["termination"]["reason"] == "complete"


def test_批内步数超剩余步数_整批拒绝():
    a, b = _two_independent()
    ex = FakeExecutor()
    events = _run(_ctx(FakeLLM([_batch(a, b)]), ex,
                       max_parallel_steps=2, steps=1, depth=3))
    verdict = next(e["data"] for e in events if e["event"] == "step_verdict")
    assert verdict["code"] == "bad_batch" and "剩余步数只有 1 步" in verdict["message"]
    assert ex.calls == []


def test_批内一步失败不影响其余步():
    a, b = _two_independent()
    ex = _BySqlExecutor({
        "13600010001": ExecuteResult(success=False, sql="", error="boom"),
        "13600020002": _ok(["peer", "cnt"], [["13900000002", 5]]),
    })
    events = _run(_ctx(FakeLLM([_batch(a, b)]), ex, max_parallel_steps=2))
    results = {e["data"]["step_id"]: e["data"]
               for e in events if e["event"] == "step_result"}
    assert results[1]["state"] == "failed"
    assert results[2]["state"] == "ok"
    assert _done(events)["stats"]["nodes"] == 2  # 种子 + 第二步的 peer


def test_提问时的时间范围进提示词_未给时逐字节不变():
    """时间范围是**取数条件**，⛔ 不是画完再筛。

    用户 2026-11-29：「不应该是询问的时候选上时间段嘛，而不是生成了之后去筛选，
    这也不会有结果啊」⇒ 给了范围才多出「本次时间范围」一块；两个都空 ⇒
    与没有这个参数时逐字节一致（前缀缓存不动）。
    """
    schema = _schema()
    base = P.system_prompt(schema=schema, seeds=[], depth=2, steps=8, dialect="mysql")
    assert base == P.system_prompt(schema=schema, seeds=[], depth=2, steps=8,
                                   dialect="mysql", time_from="", time_to="")
    assert "本次时间范围" not in base
    text = P.system_prompt(schema=schema, seeds=[], depth=2, steps=8, dialect="mysql",
                           time_from="2026-01-01", time_to="2026-03-31")
    assert "本次时间范围" in text
    assert "2026-01-01 ~ 2026-03-31" in text
    assert ":t_from" in text and ":t_to" in text
    # 只给一端：另一端如实写「不限」，⛔ 不替用户补一个日期
    one = P.system_prompt(schema=schema, seeds=[], depth=2, steps=8, dialect="mysql",
                          time_from="2026-01-01")
    assert "2026-01-01 ~ 不限" in one


def test_时间范围归一与非法值():
    """写错 / 起止颠倒 ⇒ `ValueError`（路由翻 400），⛔ 静默丢掉。"""
    from octoever.entity_graph import session as S

    assert S.time_range(None, None) == ("", "")
    assert S.time_range("2026-01-01", "2026-03-31") == ("2026-01-01", "2026-03-31")
    assert S.time_range("2026-01-01", "") == ("2026-01-01", "")
    with pytest.raises(ValueError):
        S.time_range("2026-03-31", "2026-01-01")
    with pytest.raises(ValueError):
        S.time_range("2026/01/01", "")


def test_时间范围随query_started回显():
    """界面按**真正生效的**范围变暗，⛔ 不回读输入框。"""
    ctx = _ctx(FakeLLM([]), FakeExecutor([]),
               time_from="2026-01-01", time_to="2026-02-01")
    started = _run(ctx)[0]["data"]
    assert started["time_from"] == "2026-01-01"
    assert started["time_to"] == "2026-02-01"


def test_并行关闭时提示词逐字节不变_开启才教批次形状():
    schema = _schema()
    off = P.system_prompt(schema=schema, seeds=[], depth=2, steps=8, dialect="mysql")
    assert off == P.system_prompt(schema=schema, seeds=[], depth=2, steps=8,
                                  dialect="mysql", max_parallel=0)
    assert "并行独立步" not in off
    on = P.system_prompt(schema=schema, seeds=[], depth=2, steps=8,
                         dialect="mysql", max_parallel=2)
    assert "并行独立步" in on and "最多一批 2 步" in on
    assert '"steps": [' in on


# ------------------------------------------------------------ 取证摘要（done.brief）


def test_取证摘要是确定性Markdown_且不替模型编结论():
    """模型没给结论就如实写「没有给出结论」—— ⛔ 程序替它编一句。"""
    from octoever.entity_graph.brief import brief_markdown

    graph = {"nodes": [
        {"id": "phone:136", "type": "phone", "label": "136", "degree": 3},
        {"id": "case:1", "type": "case", "label": "案件 1", "degree": 1},
    ]}
    steps = [
        {"state": "ok", "purpose": "找通话对象", "sql": "SELECT 1\nFROM t",
         "row_count": 2, "elapsed_ms": 12},
        {"state": "denied", "purpose": "想删表", "message": "只读", "sql": "DELETE FROM t"},
    ]
    md = brief_markdown(
        question="看下临平区主要案件",
        seeds=[{"type": "phone", "id": "136"}],
        reason="depth", message="跳数预算用尽", summary="",
        stats={"nodes": 2, "edges": 1, "custom_edges": 0, "unresolved": 0,
               "steps_used": 2, "elapsed_ms": 123},
        steps=steps, graph=graph, scope={"tables": 15, "degraded": False})

    assert "看下临平区主要案件" in md
    assert "- 起始实体：phone:136" in md
    assert "跳数预算用尽" in md
    assert "（模型没有给出结论）" in md
    assert "已够" not in md
    assert "1. [成功] 找通话对象 — 2 行 / 12 ms" in md
    assert "2. [被拒绝] 想删表" in md and "原因：只读" in md
    assert "SELECT 1" in md and "DELETE FROM t" in md
    assert "可见表 15 张" in md
    # 关键实体按关系数降序（先画的要是骨架）
    assert md.index("136（phone，关系数 3）") < md.index("案件 1（case，关系数 1）")


def test_done_带取证摘要且如实写终止原因():
    step = _step()
    ex = FakeExecutor([_ok(["peer", "cnt"], [("13900000001", 2)])])
    done = _done(_run(_ctx(FakeLLM([step]), ex)))
    brief = done["brief"]
    assert brief.startswith("# 研判图谱 · 取证摘要")
    assert "从种子号码找人" in brief
    assert "模型自报完成" in brief
    assert "phone:13600010001" in brief
    assert "SELECT callee_phone" in brief
    assert "已够" in brief  # 模型自报的结论要原样带上


MUTATIONS = [
    ("EGT1 时间范围块没进系统提示（框里选了、模型不知道）",
     "src/octoever/entity_graph/prompt.py",
     "        *([time_block] if time_block else []),\n",
     "",
     "tests/test_entity_graph_runner.py::"
     "test_提问时的时间范围进提示词_未给时逐字节不变"),

    ("EGT2 只给一端时替用户补了日期（提示词与提问不一致）",
     "src/octoever/entity_graph/prompt.py",
     '        span = (time_from or "不限") + " ~ " + (time_to or "不限")\n',
     '        span = (time_from or "不限") + " ~ " + (time_to or "2099-12-31")\n',
     "tests/test_entity_graph_runner.py::"
     "test_提问时的时间范围进提示词_未给时逐字节不变"),

    ("EGT3 起止颠倒不报错（发一趟模型、注定查空）",
     "src/octoever/entity_graph/session.py",
     '    if start and end and start > end:\n'
     '        raise ValueError("起始日期晚于截止日期")\n',
     "",
     "tests/test_entity_graph_runner.py::test_时间范围归一与非法值"),

    ("EGT4 query_started 不回显时间范围（界面按空范围画）",
     "src/octoever/entity_graph/runner.py",
     '        "time_from": ctx.time_from, "time_to": ctx.time_to,\n',
     "",
     "tests/test_entity_graph_runner.py::test_时间范围随query_started回显"),
]
