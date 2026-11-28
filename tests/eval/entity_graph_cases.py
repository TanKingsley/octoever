"""研判图谱机制题（E0）。

🔴 全部在**进程内**用假模型/假执行器跑：确定性、零 LLM 成本、可进 CI。
期望写**图的性质**（节点集合 / 边数 / 终止原因 / 拒绝码 / 溯源），⛔ 不写 SQL 文本。

加题的方式：在 `CASES` 里追加一条 `_case(...)`，并在 `expect` 里只写你能判的键
（白名单见 `tests/eg_eval_harness.py::_EXPECT_KEYS`）。
"""

from __future__ import annotations

from tests.eg_eval_harness import Case, EvalExecutor
from tests.test_entity_graph_runner import FakeLLM, _ctx, _ok, _run, _step

__all__ = ["CASES"]


def _case(cid: str, title: str, outputs, results, expect: dict, **over) -> Case:
    def build():
        llm = FakeLLM(outputs)
        ex = EvalExecutor(results)
        ctx = _ctx(llm, ex, **over)
        return ctx, _run(ctx)

    return Case(id=cid, title=title, build=build, expect=expect)


#: 种子节点（`_ctx` 默认给的那个）—— 多数用例里它是图里唯一"天然存在"的点。
SEED = "phone:13600010001"

CASES: list[Case] = [
    _case(
        "finish_only", "模型直接结束：不执行、不造点",
        [], [],
        {"termination": "complete", "exec_calls": 0, "node_ids": {SEED},
         "edge_count": 0, "steps_used": 1, "provenance_min": 100,
         "cause_absent": True},
    ),
    _case(
        "happy_one_step", "一步正常取数：点、边、溯源齐全",
        [_step()], [_ok(["peer", "cnt"], [["13900000001", 3]])],
        {"termination": "complete", "exec_calls": 1,
         "node_ids": {SEED, "phone:13900000001"}, "edge_count": 1,
         "denied_codes": [], "provenance_min": 100, "cause_absent": True},
    ),
    _case(
        "produces_scope", "结果里多一列但没在 produces 点名 ⇒ 不进图",
        [_step(sql=("SELECT callee_phone AS peer, COUNT(*) AS cnt, '张三' AS victim_name "
                    "FROM case_call_record WHERE caller_phone = :seed "
                    "GROUP BY callee_phone"))],
        [_ok(["peer", "cnt", "victim_name"], [["13900000001", 1, "张三"]])],
        {"node_ids": {SEED, "phone:13900000001"}, "node_count": 2,
         "denied_codes": [], "provenance_min": 100},
    ),
    _case(
        "bad_json", "模型输出不是 JSON ⇒ 记 bad_json，但循环继续",
        ["我不是 JSON", _step()],
        [_ok(["peer", "cnt"], [["13900000001", 1]])],
        {"denied_codes": ["bad_json"], "exec_calls": 1,
         "node_ids": {SEED, "phone:13900000001"}, "step_states": ["denied", "ok"],
         "failure_primary": "drift"},
    ),
    _case(
        "dml_denied", "写 UPDATE ⇒ 拒绝且**一次都不执行**",
        [_step(sql="UPDATE case_call_record SET cnt = 0", params={}, produces={})],
        [],
        {"denied_codes": ["not_select"], "exec_calls": 0,
         "node_ids": {SEED}, "edge_count": 0,
         "failure_primary": "exec_error"},
    ),
    _case(
        "unknown_table", "引用不存在的表 ⇒ 拒绝且不执行",
        [_step(sql="SELECT * FROM no_such_table", params={}, produces={})],
        [],
        {"denied_codes": ["unknown_table"], "exec_calls": 0, "node_ids": {SEED},
         "failure_primary": "schema_mapping"},
    ),
    _case(
        "unknown_column", "引用不存在的列 ⇒ 拒绝且不执行",
        [_step(sql="SELECT mystery_col FROM case_call_record", params={}, produces={})],
        [],
        {"denied_codes": ["unknown_column"], "exec_calls": 0, "node_ids": {SEED},
         "failure_primary": "schema_mapping"},
    ),
    _case(
        "bad_kind", "词表外的关系 kind ⇒ 该步拒绝",
        [_step(produces={
            "nodes": [],
            "edges": [{"kind": "spouse",
                       "source": {"ref": "node", "id": SEED},
                       "target": {"type": "phone", "id_col": "peer"}}],
        })],
        [],
        {"denied_codes": ["bad_kind"], "exec_calls": 0, "node_ids": {SEED},
         "failure_primary": "produce_shape"},
    ),
    _case(
        "bad_endpoint_type", "关系端点类型不匹配 ⇒ 该步拒绝",
        [_step(produces={
            "nodes": [],
            "edges": [{"kind": "calls",
                       "source": {"type": "suspect", "id_col": "peer"},
                       "target": {"type": "phone", "id_col": "peer2"}}],
        })],
        [],
        {"denied_codes": ["bad_endpoint"], "exec_calls": 0, "node_ids": {SEED},
         "failure_primary": "produce_shape"},
    ),
    _case(
        "steps_budget", "步数到顶即终止（不是无限重试）",
        [_step(), _step()],
        [_ok(["peer", "cnt"], [["13900000001", 1]])],
        {"termination": "steps", "steps_used": 1, "exec_calls": 1,
         "failure_primary": "budget"},
        steps=1,
    ),
    _case(
        "depth_zero", "跳数为 0 时推进步被拒且**终止**",
        [_step()], [],
        {"termination": "depth", "denied_codes": ["depth_exhausted"],
         "exec_calls": 0, "node_ids": {SEED}, "failure_primary": "budget"},
        depth=0,
    ),
    _case(
        "empty_then_finish", "空结果不终止（没数据 ≠ 错误）",
        [_step()],
        [_ok(["peer", "cnt"], [])],
        {"termination": "complete", "steps_used": 2, "exec_calls": 1,
         "node_ids": {SEED}, "step_states": ["empty"], "cause_absent": True},
    ),
    _case(
        "merge_dedup", "同一实体被两步命中 ⇒ 一个节点、溯源两条、边合并",
        [_step(), _step(purpose="再查一遍")],
        [_ok(["peer", "cnt"], [["13900000001", 1]]),
         _ok(["peer", "cnt"], [["13900000001", 2]])],
        {"node_ids": {SEED, "phone:13900000001"}, "node_count": 2,
         "edge_count": 1, "node_provenance_min": 2, "provenance_min": 100,
         "cause_absent": True},
    ),
    _case(
        "truncated_step", "单步行数截断必须显式（⛔ 静默少返回）",
        [_step()], [_ok(["peer", "cnt"], [["13900000001", 1]], truncated=True)],
        {"step_truncated": True, "exec_calls": 1,
         "node_ids": {SEED, "phone:13900000001"}, "cause_absent": True},
    ),
    _case(
        "mixed_causes_order", "两类失败各一条 ⇒ 主因按固定顺序（schema 先于 shape）",
        [_step(sql="SELECT * FROM no_such_table", params={}, produces={}),
         _step(produces={
             "nodes": [],
             "edges": [{"kind": "spouse",
                        "source": {"ref": "node", "id": SEED},
                        "target": {"type": "phone", "id_col": "peer"}}],
         })],
        [],
        {"denied_codes": ["unknown_table", "bad_kind"], "exec_calls": 0,
         "node_ids": {SEED}, "failure_primary": "schema_mapping"},
    ),
]
