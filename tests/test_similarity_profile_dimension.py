"""B1b 画像维：受害人对像（`target`）/ 团伙结构（`actor`）两个子维。

判据（设计稿 §B1b）：
- 每个特征带可用性掩码；覆盖率 < 50% ⇒ 子维 `absent`（⛔ 0 分）；
- 角色集合取不到 ⇒ `actor` 整维 absent（⛔ 只拿人数档冒充团伙结构）；
- 画像两维合计权重 < eps ⇒ **画像不能单独撑过阈值**（硬护栏）。
"""
from __future__ import annotations

from datetime import datetime
from typing import ClassVar

import pytest

from octoever.db.executor import ExecuteResult
from octoever.entity_graph import similarity_run as S
from octoever.entity_graph import similarity_features, similarity
from octoever.entity_graph.domain_pack import SimilaritySpec
from octoever.entity_graph.gates import GateContext, SchemaSnapshot
from octoever.entity_graph.similarity import (
    actor_score,
    actor_slot_score,
    pair_score,
    target_score,
)
from octoever.validator.sql_validator import SQLValidator

V3_DIMS = ("time", "space", "method", "text", "amount", "target", "actor")
V3_WEIGHTS = {"time": 0.18, "space": 0.108, "method": 0.18, "text": 0.252,
              "amount": 0.08, "target": 0.12, "actor": 0.08}
V2_DIMS = V3_DIMS[:5]
V2_WEIGHTS = {"time": 0.225, "space": 0.135, "method": 0.225,
              "text": 0.315, "amount": 0.10}


def _profile(**kw) -> dict:
    base = {"victim_age": 65, "victim_gender": 2, "victim_count": 1,
            "suspect_count": 4, "suspect_roles": ("引流", "客服")}
    base.update(kw)
    return base


# ---------------------------------------------------------------- target


def test_target_age_decay_weighting() -> None:
    a = _profile(victim_age=60)
    b = _profile(victim_age=65)
    import math
    expected = 0.5 * math.exp(-5.0 / similarity.AGE_SCALE_YEARS) + 0.3 + 0.2
    assert target_score(a, b) == pytest.approx(expected)
    # 年龄差 10 岁明显低于 5 岁；性别不同再掉 0.3
    assert target_score(_profile(victim_age=60), _profile(victim_age=70)) < 0.65
    assert target_score(a, _profile(victim_age=65, victim_gender=1)) < 0.75


def test_target_partial_coverage_rule() -> None:
    """只有年龄 ⇒ 覆盖率 0.5 仍可算；只有人数（0.2）⇒ absent。"""
    only_age_a = _profile(victim_gender=None, victim_count=None, victim_age=60)
    only_age_b = _profile(victim_gender=None, victim_count=None, victim_age=60)
    assert target_score(only_age_a, only_age_b) == pytest.approx(1.0)
    only_count_a = _profile(victim_age=None, victim_gender=None, victim_count=1)
    only_count_b = _profile(victim_age=None, victim_gender=None, victim_count=3)
    assert target_score(only_count_a, only_count_b) is None


def test_target_missing_count_is_not_scored_as_mismatch() -> None:
    """一侧人数缺失 ⇒ 该特征不可用，⛔ 按「不同档 = 0 分」往下拖。"""
    a = _profile(victim_count=3)
    b = _profile(victim_count=None)
    assert target_score(a, b) == pytest.approx(1.0)


# ---------------------------------------------------------------- actor


def test_actor_role_jaccard_and_count_band() -> None:
    a = _profile(suspect_roles=("引流", "客服"), suspect_count=4)
    b = _profile(suspect_roles=("客服", "卡农"), suspect_count=5)
    # 角色 Jaccard = 1/3；人数 4 与 5 同属 4+ 档 ⇒ 1.0
    assert actor_score(a, b) == pytest.approx(0.6 * (1.0 / 3.0) + 0.4)
    # 人数档跨档（2~3 vs 4+）⇒ 人数特征 0
    c = _profile(suspect_roles=("引流", "客服"), suspect_count=2)
    assert actor_score(a, c) == pytest.approx(0.6 * 1.0)


def test_actor_without_roles_is_absent_not_count_only() -> None:
    """角色取不到 / 空集合 ⇒ 覆盖率只有 0.4 < 0.5 ⇒ 整维 absent（⛔ 人数冒充）。"""
    a = _profile(suspect_roles=None, suspect_count=4)
    b = _profile(suspect_roles=None, suspect_count=4)
    assert actor_score(a, b) is None
    empty_a = _profile(suspect_roles=(), suspect_count=4)
    empty_b = _profile(suspect_roles=(), suspect_count=4)
    assert actor_score(empty_a, empty_b) is None
    # 一侧为空也不当「完全不同」
    assert actor_score(empty_a, _profile(suspect_count=4)) is None


def _slot(**kw) -> dict:
    base = {
        "suspect_count": 4,
        "suspect_profile": {
            "birth": ("1988-01-01", "1992-06-01"),
            "gender": (1, 1),
            "prior_record": (0, 1),
            "native_place": ("福建省安溪县",),
            "occupation": ("无业", "务工"),
            "industry": ("电信网络",),
            "work_status": ("无业",),
            "family_status": ("已婚有子女",),
        },
    }
    base.update(kw)
    return base


def test_v7_actor_slot_uses_individual_features_not_roles() -> None:
    """v7 人员槽不比角色构成：角色完全不同但个体特征一致仍应接近满分。

    角色构成留给输出侧解释；v6 的 `actor_score` 逐字节不变。
    """
    a = _slot(suspect_roles=("引流",))
    b = _slot(suspect_roles=("卡农",))
    assert actor_slot_score(a, b) == pytest.approx(1.0)
    assert actor_score(a, b) == pytest.approx(
        0.6 * 0.0 + 0.4 * 1.0)  # v6：角色 Jaccard 0 + 同人数档


def test_v7_actor_slot_penalizes_different_individual_profile() -> None:
    a = _slot()
    b = _slot(suspect_profile={
        "birth": ("1975-01-01",),
        "gender": (2,),
        "prior_record": (0,),
        "native_place": ("广东省深圳市",),
        "occupation": ("公司职员",),
        "industry": ("金融",),
        "work_status": ("在职",),
        "family_status": ("未婚",),
    })
    score = actor_slot_score(a, b)
    assert score is not None and score < 0.35


def test_v7_actor_slot_only_count_is_absent() -> None:
    """只有人数档 ⇒ 覆盖率 0.10 < 0.5 ⇒ 整槽 absent（⛔ 人数冒充人员画像）。"""
    only = {"suspect_count": 4}
    assert actor_slot_score(only, only) is None


# ---------------------------------------------------------------- 硬护栏


def test_profile_alone_cannot_cross_eps() -> None:
    """其它维全 0、画像满分 ⇒ 仍 < eps（「专挑老人」不是并案理由）。"""
    a = {"case_id": 1, "case_type": None, "method_tokens": (), "text": "",
         "happen_time": None, "amount": None, "district": "", "city": "",
         **_profile(), "victim_age": 65, "victim_gender": 2, "victim_count": 1}
    b = {"case_id": 2, "case_type": None, "method_tokens": (), "text": "",
         "happen_time": None, "amount": None, "district": "", "city": "",
         **_profile(), "victim_age": 65, "victim_gender": 2, "victim_count": 1}
    out = pair_score(a, b, weights=V3_WEIGHTS, dimensions=V3_DIMS)
    assert out["dims"]["target"] == pytest.approx(1.0)
    assert out["dims"]["actor"] == pytest.approx(1.0)
    # 金额未知 ⇒ 该维 absent，分母只剩 0.92；画像仍然只能拿到 0.20/0.92 ≈ 0.217
    assert out["absent"] == ["amount"]
    assert out["score"] == pytest.approx(
        (V3_WEIGHTS["target"] + V3_WEIGHTS["actor"]) / 0.92)
    assert out["score"] < 0.70


def test_v3_without_profile_equals_v2_scores() -> None:
    """画像两维 absent ⇒ v3 在剩余五维上重新归一，分数与 v2 逐位相同。"""
    def case(cid: int, amount: float) -> dict:
        return {"case_id": cid, "case_type": 1, "method_tokens": ("刷单", "垫付"),
                "text": "刷单 返利 垫付", "happen_time": datetime(2026, 5, 1, 10),
                "amount": amount, "district": "西湖区", "city": "杭州市",
                "victim_age": None, "victim_gender": None, "victim_count": None,
                "suspect_count": None, "suspect_roles": None}

    a, b = case(1, 28_000), case(2, 30_000)
    v2 = pair_score(a, b, weights=V2_WEIGHTS, dimensions=V2_DIMS)
    v3 = pair_score(a, b, weights=V3_WEIGHTS, dimensions=V3_DIMS)
    assert v3["absent"] == ["target", "actor"]
    assert v3["weight_used"] == pytest.approx(0.8)
    assert v3["score"] == pytest.approx(v2["score"])


# ---------------------------------------------------------------- 取数


def test_extract_features_parses_profile_fields() -> None:
    row = {"case_id": 7, "happen_time": "2026-05-01 10:00:00",
           "victim_age": "65", "victim_gender": 2, "victim_count": 1,
           "suspect_count": 4, "suspect_roles": "引流,客服|卡农"}
    f = similarity_features.extract_features(row)
    assert f["victim_age"] == 65
    assert f["victim_gender"] == 2
    assert f["victim_count"] == 1
    assert f["suspect_count"] == 4
    assert set(f["suspect_roles"]) == {"引流", "客服", "卡农"}
    # 越界/坏值 ⇒ None（⛔ 猜 0）
    bad = similarity_features.extract_features(
        {"case_id": 8, "victim_age": "130", "victim_gender": 9,
         "suspect_count": 0})
    assert bad["victim_age"] is None
    assert bad["victim_gender"] is None
    assert bad["suspect_count"] is None
    assert bad["suspect_roles"] is None


def _sql_spec(**over) -> SimilaritySpec:
    from dataclasses import replace

    base = SimilaritySpec(
        version="v3", dimensions=V3_DIMS, weights=V3_WEIGHTS,
        case_table="case_info",
        case_columns={"case_id": "case_id", "case_type": "case_type",
                      "crime_address": "crime_address",
                      "happen_time": "happen_time", "text": "case_summary",
                      "victim_count": "victim_count",
                      "suspect_count": "suspect_count"},
        case_profile_sql=("(SELECT MAX(v.age) FROM case_victim v) AS victim_age",),
        case_profile_tables=("case_victim",),
        case_role_table="case_suspect",
    )
    return replace(base, **over) if over else base


def test_build_sql_adds_profile_only_when_subtable_visible() -> None:
    cols = {"case_id", "happen_time", "victim_count"}
    with_profile = S._build_sql(_sql_spec(), "case_info", cols,
                                simple_text=True, simple_profile=False)
    assert with_profile is not None and "victim_age" in with_profile
    without = S._build_sql(_sql_spec(), "case_info", cols,
                           simple_text=True, simple_profile=True)
    assert "victim_age" not in without


# ---------------------------------------------------------------- 接线


class _QueuedExecutor:
    def __init__(self, results):
        self.results = list(results)
        self.calls: list[str] = []

    def validate(self, sql, allow_dml=False):
        return True, None

    def execute(self, sql, allow_dml=False, max_rows=None, tenant_id=None,
                guard_sql=None):
        self.calls.append(sql)
        return self.results.pop(0)


class _Ctx:
    def __init__(self, schema, gate):
        self.schema = schema
        self.tenant_id = "t1"
        self._gate = gate

    def gate_context(self):
        return self._gate


def _result(columns, rows):
    return ExecuteResult(success=True, sql="", columns=list(columns),
                         rows=[tuple(r) for r in rows], row_count=len(rows),
                         error=None, truncated=False, cost_guard={})


@pytest.fixture(autouse=True)
def _no_rls(monkeypatch):
    class _R:
        blocked = None
        applied = False
        sql = ""
        code = ""
        bypassed = False
        rule_ids: ClassVar[list] = []

    monkeypatch.setattr("octoever.utils.rls_policy.apply_rls", lambda **kw: _R())


@pytest.fixture(autouse=True)
def _bigram(monkeypatch):
    async def _attach(cases):
        return "bigram", None

    monkeypatch.setattr(S, "_attach_vectors", _attach)


@pytest.fixture(autouse=True)
def _implicit_off(monkeypatch):
    from octoever.entity_graph import implicit_features as IM

    monkeypatch.setattr(IM, "switch", lambda _tenant: False)


@pytest.fixture(autouse=True)
def _v6_profile(monkeypatch):
    """本文件的 analyze 用例固定 v6；v7 人员槽另行单测。"""
    from octoever.config import settings

    monkeypatch.setattr(settings, "entity_graph_similarity_profile", "v6")


@pytest.fixture(autouse=True)
def _no_cluster_narrative(monkeypatch):
    """簇级模型说明 / S4 兜底另测；这里不连模型。"""
    from octoever.entity_graph import cluster_narrative, edge_fallback

    monkeypatch.setattr(cluster_narrative, "switch", lambda: False)
    monkeypatch.setattr(edge_fallback, "switch", lambda: False)


def test_analyze_attaches_roles_from_second_query() -> None:
    """角色集合来自 `case_id IN (...)` 的第二条查询；取不到时 actor 整维 absent。"""
    spec = SimilaritySpec(
        version="v3", dimensions=V3_DIMS, weights=V3_WEIGHTS,
        case_table="case_info",
        case_columns={"case_id": "case_id", "case_type": "case_type",
                      "crime_address": "crime_address",
                      "happen_time": "happen_time",
                      "amount": "total_loss_money", "text": "case_summary",
                      "victim_count": "victim_count",
                      "suspect_count": "suspect_count"},
        case_profile_sql=(
            "(SELECT MAX(v.age) FROM case_victim v) AS victim_age",
            "(SELECT MAX(v.gender) FROM case_victim v) AS victim_gender",
        ),
        case_profile_tables=("case_victim",),
        case_role_table="case_suspect",
    )
    pack = type("P", (), {"similarity": spec})()
    case_cols = ["case_id", "case_type", "crime_address", "happen_time",
                 "total_loss_money", "text", "victim_count", "suspect_count",
                 "victim_age", "victim_gender"]
    now = datetime(2026, 5, 1, 10)
    case_rows = [[101, 1, "杭州市西湖区文三路", now, 28000.0, "刷单 返利", 1, 4, 65, 2],
                 [102, 1, "杭州市西湖区文三路", now, 30000.0, "刷单 返利", 1, 4, 65, 2]]
    role_rows = [[101, "引流"], [101, "客服"], [102, "引流"], [102, "客服"]]
    executor = _QueuedExecutor([
        _result(case_cols, case_rows),
        _result(["case_id", "role"], role_rows),
    ])
    schema = SchemaSnapshot(
        table_names={"case_info", "case_victim", "case_suspect"},
        columns={"case_info": set(case_cols),
                 "case_victim": {"age", "gender", "delete_mark"},
                 "case_suspect": {"case_id", "suspect_role", "delete_mark"}},
    )
    gate = GateContext(tenant_id="t1", dialect="mysql", schema=schema,
                       validator=SQLValidator(dialect="mysql"),
                       executor=executor, audit_enabled=False,
                       breaker_enabled=False)
    out = __import__("asyncio").run(S.analyze(_Ctx(schema, gate), pack))
    assert out["evaluated"] is True
    assert out["profile_mode"] == {"victim": "ok", "roles": "ok"}
    assert len(executor.calls) == 2
    assert "case_suspect" in executor.calls[1]
    ev = {e["key"]: e for e in out["clusters"][0]["evidence"]}
    assert ev["target"]["score"] == pytest.approx(1.0)
    assert ev["actor"]["score"] == pytest.approx(1.0)


def test_attach_roles_reads_optional_suspect_profile_columns() -> None:
    """v7 人员槽的可选列：映射里写了 + schema 里存在才查；缺列不报错。"""
    keys = {
        "case_id": "case_id", "role": "suspect_role",
        "birth": "birth", "gender": "gender", "prior_record": "prior_record",
        "native_place": "native_place", "occupation": "occupation",
        "industry": "industry", "work_status": "work_status",
        "family_status": "family_status",
    }
    spec = _sql_spec(case_role_columns=keys)
    cols = ["case_id", "role", "birth", "gender", "prior_record",
            "native_place", "occupation", "industry", "work_status",
            "family_status"]
    rows = [
        [101, "引流", "1985-01-01", 1, 0, "福建省安溪县", "无业", "电信网络",
         "无业", "已婚有子女"],
        [101, "客服", "1990-01-01", 1, 1, "福建省安溪县", "无业", "电信网络",
         "无业", "已婚有子女"],
    ]
    executor = _QueuedExecutor([_result(cols, rows)])
    schema = SchemaSnapshot(
        table_names={"case_suspect"},
        columns={"case_suspect": set(cols) | {"delete_mark"}},
    )
    gate = GateContext(tenant_id="t1", dialect="mysql", schema=schema,
                       validator=SQLValidator(dialect="mysql"),
                       executor=executor, audit_enabled=False,
                       breaker_enabled=False)
    cases = [{"case_id": 101}]
    status = __import__("asyncio").run(
        S._attach_roles(gate, spec, _Ctx(schema, gate), cases))
    assert status == "ok"
    assert set(cases[0]["suspect_roles"]) == {"引流", "客服"}
    # 每个嫌疑人一条 ⇒ 两人同职业时保留两条（分布计数有意义；Jaccard 会去重）。
    assert cases[0]["suspect_profile"]["occupation"] == ("无业", "无业")
    assert set(cases[0]["suspect_profile"]["family_status"]) == {"已婚有子女"}


def test_escape_hash_is_tenant_scoped_and_never_raw() -> None:
    from octoever.entity_graph.similarity_run import _hash_identifier

    h1 = _hash_identifier("t1", "phone", "13800001111")
    h2 = _hash_identifier("t2", "phone", "13800001111")
    assert h1 != h2 and len(h1) == 32
    assert "13800001111" not in h1


def test_analyze_attaches_hashed_identifiers_for_escape() -> None:
    """逃生标识只保留哈希；载荷回 kind 状态，⛔ 回原号码。"""
    spec = _sql_spec(
        case_role_table="", escape_enabled=True,
        case_identifier_sources=(("phone", "case_account", "register_phone"),),
        escape_identifiers={"phone": "actor"},
    )
    pack = type("P", (), {"similarity": spec})()
    case_cols = ["case_id", "case_type", "crime_address", "happen_time",
                 "text", "victim_count", "suspect_count"]
    now = datetime(2026, 5, 1, 10)
    case_rows = [[101, 1, "杭州市西湖区文三路", now, "刷单 返利", 1, 4],
                 [102, 1, "杭州市西湖区文三路", now, "刷单 返利", 1, 4]]
    ident_rows = [[101, "13800001111"], [102, "13800001111"]]
    executor = _QueuedExecutor([
        _result(case_cols, case_rows),
        _result(["case_id", "ident"], ident_rows),
    ])
    schema = SchemaSnapshot(
        table_names={"case_info", "case_account"},
        columns={"case_info": set(case_cols),
                 "case_account": {"case_id", "register_phone", "delete_mark"}},
    )
    gate = GateContext(tenant_id="t1", dialect="mysql", schema=schema,
                       validator=SQLValidator(dialect="mysql"),
                       executor=executor, audit_enabled=False,
                       breaker_enabled=False)
    out = __import__("asyncio").run(S.analyze(_Ctx(schema, gate), pack))
    assert out["evaluated"] is True
    assert out["identifiers"] == {"kinds": {"phone": "ok"}, "attached": 2}
    assert "13800001111" not in __import__("json").dumps(out, ensure_ascii=False)


def test_text_preview_counts_sources_masks_samples_and_warns(monkeypatch):
    from types import SimpleNamespace

    spec = _sql_spec(case_role_table="", case_text_sql="c.case_summary",
                     case_text_source_sql="'report'",
                     case_text_tables=("case_report",))
    pack = type("P", (), {"similarity": spec})()
    rows = [
        {"case_id": 1, "text": "报案人电话13800001111被骗", "text_source": "report"},
        {"case_id": 2, "text": "受害人称转账", "text_source": "victim"},
        {"case_id": 3, "text": "同类型模板", "text_source": "case_summary"},
    ]
    async def fake_fetch(*_a, **_k):
        return SimpleNamespace(state="ok", rows=rows, message="")
    monkeypatch.setattr(S, "_fetch", fake_fetch)
    monkeypatch.setattr(S, "_visible_table", lambda *_a, **_k: "case_info")
    monkeypatch.setattr(S, "_visible_tables", lambda *_a, **_k: True)
    monkeypatch.setattr(S, "_columns_of", lambda *_a, **_k: {"happen_time"})
    ctx = SimpleNamespace(schema=SimpleNamespace(degraded=None),
                          time_from="", time_to="",
                          gate_context=lambda: SimpleNamespace(executor=object()))
    out = __import__("asyncio").run(S.preview_text_sources(ctx, pack))
    assert out["ok"] is True and out["total_cases"] == 3
    assert out["by_source"] == {"report": 1, "victim": 1, "case_summary": 1}
    assert out["warnings"], "模板占 1/3 应报警"
    assert "13800001111" not in str(out["samples"])
    assert out["samples"]["report"][0]["case_id"] == 1
    assert out["text_policy"] == "auto"
    assert out["estimates"]["max_model_calls"] >= 0


def test_analyze_without_role_table_marks_actor_absent() -> None:
    spec = _sql_spec(case_role_table="")
    pack = type("P", (), {"similarity": spec})()
    case_cols = ["case_id", "case_type", "crime_address", "happen_time",
                 "text", "victim_count", "suspect_count"]
    now = datetime(2026, 5, 1, 10)
    case_rows = [[101, 1, "杭州市西湖区文三路", now, "刷单 返利", 1, 4],
                 [102, 1, "杭州市西湖区文三路", now, "刷单 返利", 1, 4]]
    executor = _QueuedExecutor([_result(case_cols, case_rows)])
    schema = SchemaSnapshot(
        table_names={"case_info"},
        columns={"case_info": set(case_cols)},
    )
    gate = GateContext(tenant_id="t1", dialect="mysql", schema=schema,
                       validator=SQLValidator(dialect="mysql"),
                       executor=executor, audit_enabled=False,
                       breaker_enabled=False)
    out = __import__("asyncio").run(S.analyze(_Ctx(schema, gate), pack))
    assert out["evaluated"] is True
    assert out["profile_mode"]["roles"] == "unavailable"
    ev = {e["key"]: e for e in out["clusters"][0]["evidence"]}
    assert ev["actor"]["score"] is None
    assert ev["target"]["score"] is None  # 画像副表不可见 ⇒ 只有 victim_count，覆盖率不足


MUTATIONS = [
    ("Z1 覆盖率闸门失效（人数档单独也能算 actor）",
     "src/octoever/entity_graph/similarity.py",
     "    if coverage < PROFILE_MIN_COVERAGE:",
     "    if coverage < 0.0:",
     ("tests/test_similarity_profile_dimension.py::"
      "test_actor_without_roles_is_absent_not_count_only")),

    ("Z2 画像表达式无视副表白名单（表被裁也拼进 SQL ⇒ 整块取数炸）",
     "src/octoever/entity_graph/similarity_run.py",
     "    if spec.case_profile_sql and not simple_profile:",
     "    if spec.case_profile_sql:",
     ("tests/test_similarity_profile_dimension.py::"
      "test_build_sql_adds_profile_only_when_subtable_visible")),

    ("Z4 团伙结构只看角色集合相同/不同，丢掉 Jaccard（部分重叠被当 0）",
     "src/octoever/entity_graph/similarity.py",
     "            roles = len(set_a & set_b) / len(set_a | set_b)",
     "            roles = 1.0 if set_a == set_b else 0.0",
     ("tests/test_similarity_profile_dimension.py::"
      "test_actor_role_jaccard_and_count_band")),

    ("Z3 一侧人数缺失当成「不同档」（未知 ≠ 不相似）",
     "src/octoever/entity_graph/similarity.py",
     "    if band_a is not None and band_b is not None:\n"
     "        count = 1.0 if band_a == band_b else 0.0\n"
     "    return _feature_mean({\"age\": age, \"gender\": gender, \"victim_count\": count},",
     "    if True:\n"
     "        count = 1.0 if band_a == band_b else 0.0\n"
     "    return _feature_mean({\"age\": age, \"gender\": gender, \"victim_count\": count},",
     ("tests/test_similarity_profile_dimension.py::"
      "test_target_missing_count_is_not_scored_as_mismatch")),
]
