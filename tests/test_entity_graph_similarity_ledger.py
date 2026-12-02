"""S5 台账三态 + 处置成员（形状校验）+ 补列兜底腿。

🔴 三态判据：`done` 里**没有** `similarity` 键 ⇒ 台账 `similarity_evaluated = NULL`
（没跑），⛔ 不是 `False`（那会被读成「跑了但 0 个簇」）。
"""
from __future__ import annotations

from datetime import datetime

import pytest
import sqlalchemy as sa

from octoever.models.utilities import (
    ensure_entity_graph_cluster_decision_members_column,
    ensure_entity_graph_run_similarity_columns,
)
from octoever.utils.entity_graph_cluster_store import _clean_members
from octoever.utils.entity_graph_run_store import (
    latest_similarity,
    record,
    summarize_done,
    trim_similarity_payload,
)

# ---------------------------------------------------------------- 台账三态


def test_summarize_done_without_similarity_key_is_none():
    row = summarize_done({})
    assert row["similarity_evaluated"] is None
    assert row["similarity_clusters"] == 0
    assert row["similarity_cases"] == 0
    assert row["similarity_degraded"] == ""


def test_summarize_done_degraded_keeps_reason():
    row = summarize_done({"similarity": {
        "evaluated": False,
        "degraded": {"reason": "too_many_cases", "message": "…"},
    }})
    assert row["similarity_evaluated"] is False
    assert row["similarity_degraded"] == "too_many_cases"
    assert row["similarity_clusters"] == 0


def test_summarize_done_zero_clusters_is_evaluated():
    row = summarize_done({"similarity": {
        "evaluated": True, "clusters": [], "case_count": 37, "degraded": None,
    }})
    assert row["similarity_evaluated"] is True
    assert row["similarity_clusters"] == 0  # 0 个簇是合法结论
    assert row["similarity_cases"] == 37


# ---------------------------------------------------------------- 处置成员


def test_clean_members_none_means_keep_old():
    assert _clean_members(None) is None


def test_clean_members_normalizes_and_dedupes_guard():
    assert _clean_members([100, "101"]) == ["100", "101"]
    with pytest.raises(ValueError, match="重复"):
        _clean_members([100, "100"])
    with pytest.raises(ValueError, match="至少 2"):
        _clean_members([100])
    with pytest.raises(ValueError, match="案件 id"):
        _clean_members([{"case_id": 1}])


# ---------------------------------------------------------------- 候选簇 JSON


def test_trim_similarity_payload_keeps_only_ui_keys():
    """瘦身版只留串并屏要画的键，⛔ 把图载荷（top_edges/nodes）存进台账。"""
    trimmed = trim_similarity_payload({
        "evaluated": True, "case_count": 5, "text_mode": "bigram",
        "params": {"eps": 0.7},
        "clusters": [{
            "id": "abc", "label": "手法相似 · 3 起案件", "type": "feature_similar",
            "size": 3, "confidence": 0.8, "cohesion": 0.6,
            "cohesion_ok": False, "longest_chain": 4,
            "members": [{"case_id": 1, "node": "case:1", "edge_to_center": 1.0},
                        {"case_id": 2, "node": "case:2", "edge_to_center": 0.8}],
            "evidence": [{"key": "time", "label": "时空", "weight": 0.4,
                          "score": 0.9}],
            "top_edges": [{"from": 1, "to": 2, "dims": {"time": 1}}],
            "nodes": ["case:1", "case:2"],
        }],
    })
    c = trimmed["clusters"][0]
    assert c["members"] == ["1", "2"]
    assert c["evidence"][0] == {"key": "time", "label": "时空",
                                "weight": 0.4, "score": 0.9}
    assert "top_edges" not in c and "nodes" not in c
    # v7 凝聚标记必须活过瘦身，否则串并屏看不到。
    assert c["cohesion_ok"] is False and c["longest_chain"] == 4
    assert trimmed["params"] == {"eps": 0.7}
    assert trimmed["case_count"] == 5


def test_trim_keeps_long_member_summary_for_cluster_detail():
    """🔴 落快照时再切 80 字 = 生成侧改口径白改；概要保留到 120。"""
    long_summary = "案" * 150
    trimmed = trim_similarity_payload({
        "evaluated": True, "case_count": 1, "params": {},
        "clusters": [{
            "id": "abc", "size": 1,
            "members": [{"case_id": 1, "edge_to_center": 1.0,
                         "brief": {"summary": long_summary, "time": "",
                                   "place": "", "method": ""}}],
        }],
    })
    got = trimmed["clusters"][0]["member_briefs"][0]["summary"]
    assert len(got) == 120, "成员概要没有按 120 字落快照"


def test_trim_keeps_member_briefs_separate_from_members():
    """右栏明细要「时间/地点/手法」；`members` 必须仍是纯 id 数组
    —— 首判提交给决策端点的就是它（混成对象数组会被 400）。

    🔴 旧结果没有 brief ⇒ 明细留空串（前端画「—」/换编号），⛔ 补默认值。
    """
    trimmed = trim_similarity_payload({
        "evaluated": True, "case_count": 2, "params": {"eps": 0.7},
        "clusters": [{
            "id": "abc",
            "title": "破坏U型锁入户盗窃",
            "methods": ["入户盗窃", "撬门"],
            "districts": ["滨江区"],
            "streets": [{"name": "西兴街道", "count": 2}], "street_count": 1,
            "time_buckets": [{"name": "上午", "count": 2}], "time_bucket_count": 1,
            "time_from": "2026-05-01 09:00", "time_to": "2026-05-02 21:00",
            "members": [
                {"case_id": 1, "node": "case:1", "edge_to_center": 1.0,
                 "brief": {"time": "2026-05-01 09:00",
                           "place": "杭州市滨江区西兴街道",
                           "method": "入户盗窃、撬门",
                           "summary": "被害人家中门锁被撬，丢失现金与首饰。"}},
                {"case_id": 2, "node": "case:2", "edge_to_center": 0.82},
            ],
        }],
    })
    c = trimmed["clusters"][0]
    assert c["members"] == ["1", "2"]
    # 卡片标题/概况：⛔ 别在 trim 时丢了这几个键（丢了卡片只剩「手法相似」）
    assert c["title"] == "破坏U型锁入户盗窃"
    assert c["methods"] == ["入户盗窃", "撬门"]
    assert c["districts"] == ["滨江区"]
    assert c["streets"] == [{"name": "西兴街道", "count": 2}]
    assert c["street_count"] == 1
    assert c["time_buckets"] == [{"name": "上午", "count": 2}]
    assert c["time_bucket_count"] == 1
    assert (c["time_from"], c["time_to"]) == ("2026-05-01 09:00", "2026-05-02 21:00")
    assert c["member_briefs"] == [
        {"case_id": "1", "time": "2026-05-01 09:00",
         "place": "杭州市滨江区西兴街道", "method": "入户盗窃、撬门",
         "summary": "被害人家中门锁被撬，丢失现金与首饰。", "score": 1.0},
        {"case_id": "2", "time": "", "place": "", "method": "",
         "summary": "", "score": 0.82},
    ]
    assert c["member_briefs_omitted"] == 0


def test_trim_keeps_action_status_and_reason():
    """v5 动作指纹三态必须原样进台账；缺键 ⇒ None，⛔ 补 0/ok。"""
    trimmed = trim_similarity_payload({
        "evaluated": True, "case_count": 20, "params": {"eps": 0.8},
        "action": {"status": "skipped_budget", "used": 0, "extracted": 0,
                   "failed": 0, "cache_hits": 0, "llm_calls": 0,
                   "reason": "案件 558 起 > 动作抽取预算 500"},
        "clusters": [],
    })
    assert trimmed["action"]["status"] == "skipped_budget"
    assert "558" in trimmed["action"]["reason"]
    assert trimmed["action"]["used"] == 0
    assert trim_similarity_payload({"evaluated": True})["action"] is None


def test_trim_caps_member_briefs_and_reports_the_rest():
    """明细有上限，但**不许静默截断** —— 截了几条要说出来。"""
    members = [{"case_id": i, "edge_to_center": 0.9} for i in range(65)]
    trimmed = trim_similarity_payload({
        "evaluated": True, "case_count": 65, "params": {"eps": 0.7},
        "clusters": [{"id": "big", "members": members}],
    })
    c = trimmed["clusters"][0]
    assert len(c["member_briefs"]) == 60
    assert c["member_briefs_omitted"] == 5
    assert len(c["members"]) == 65, "编号必须全量保留（处置要提交全部成员）"


def _sim_done(*, clusters=None, case_count=2):
    return {
        "similarity": {
            "evaluated": True, "case_count": case_count, "text_mode": "bigram",
            "params": {"eps": 0.7}, "degraded": None,
            "clusters": clusters or [],
        },
    }


def test_latest_similarity_three_states_and_payload_roundtrip(monkeypatch):
    from octoever.config import settings

    monkeypatch.setattr(settings, "entity_graph_run_retention_days", 0)
    # 没有行 ⇒ null（不是 0 组）
    assert latest_similarity("t1") == {
        "evaluated": None, "run": None, "payload": None, "degraded": ""}

    # 没跑（`done` 里没有 similarity 键）⇒ NULL
    record(tenant_id="t1", question="没跑",
           done={"termination": {}, "stats": {}, "steps": []},
           created_at=datetime(2026, 11, 29, 10, 0, 0))
    assert latest_similarity("t1")["evaluated"] is None

    # 降级 ⇒ False + 原因码
    record(tenant_id="t1", question="降级",
           done={"termination": {}, "stats": {}, "steps": [], "similarity": {
               "evaluated": False,
               "degraded": {"reason": "too_many_cases", "message": "…"}}},
           created_at=datetime(2026, 11, 29, 10, 1, 0))
    got = latest_similarity("t1")
    assert got["evaluated"] is False
    assert got["degraded"] == "too_many_cases"

    # 真跑成 ⇒ True + 瘦身 JSON（成员是字符串 id）
    record(tenant_id="t1", question="跑成", done=_sim_done(clusters=[{
        "id": "abc", "size": 2, "confidence": 0.8, "cohesion": 0.5,
        "members": [{"case_id": 1, "node": "case:1"},
                    {"case_id": 2, "node": "case:2"}],
        "evidence": [{"key": "time", "label": "时空", "weight": 0.4,
                      "score": 0.9}],
    }]), created_at=datetime(2026, 11, 29, 10, 2, 0))
    got = latest_similarity("t1")
    assert got["evaluated"] is True
    assert got["run"]["question"] == "跑成"
    assert got["payload"]["clusters"][0]["members"] == ["1", "2"]

    # 之后又跑了一次「没开」⇒ 仍取**最近一条带 JSON 的**，不是最近一行
    record(tenant_id="t1", question="关掉后再跑",
           done={"termination": {}, "stats": {}, "steps": []},
           created_at=datetime(2026, 11, 29, 10, 3, 0))
    got = latest_similarity("t1")
    assert got["evaluated"] is True
    assert got["run"]["question"] == "跑成"

    # 租户隔离
    assert latest_similarity("t2")["evaluated"] is None


def test_latest_similarity_zero_clusters_is_still_evaluated(monkeypatch):
    from octoever.config import settings

    monkeypatch.setattr(settings, "entity_graph_run_retention_days", 0)
    record(tenant_id="t3", question="0 组",
           done=_sim_done(clusters=[], case_count=37),
           created_at=datetime(2026, 11, 29, 11, 0, 0))
    got = latest_similarity("t3")
    assert got["evaluated"] is True
    assert got["payload"]["clusters"] == []
    assert got["payload"]["case_count"] == 37


# ---------------------------------------------------------------- 补列腿


def _old_engine() -> sa.Engine:
    engine = sa.create_engine("sqlite://")
    with engine.connect() as conn:
        conn.execute(sa.text(
            "CREATE TABLE entity_graph_runs (id VARCHAR(32) PRIMARY KEY)"))
        conn.execute(sa.text(
            "CREATE TABLE entity_graph_cluster_decisions"
            " (id VARCHAR(64) PRIMARY KEY)"))
        conn.commit()
    return engine


def test_ensure_legs_add_columns_idempotently():
    engine = _old_engine()
    assert ensure_entity_graph_run_similarity_columns(engine) is True
    assert ensure_entity_graph_cluster_decision_members_column(engine) is True
    # 第二遍 = 目标状态已达成 ⇒ False（幂等），⛔ 再 ALTER 一次会报重复列。
    assert ensure_entity_graph_run_similarity_columns(engine) is False
    assert ensure_entity_graph_cluster_decision_members_column(engine) is False
    insp = sa.inspect(engine)
    cols = {c["name"] for c in insp.get_columns("entity_graph_runs")}
    assert {"similarity_evaluated", "similarity_clusters",
            "similarity_cases", "similarity_degraded",
            "similarity_payload"} <= cols
    dcols = {c["name"] for c in insp.get_columns(
        "entity_graph_cluster_decisions")}
    assert "members" in dcols


MUTATIONS = [
    ("P1 瘦身载荷丢成员明细（右栏只能画成员编号）",
     "src/octoever/utils/entity_graph_run_store.py",
     ('            "member_briefs": briefs[:MEMBER_BRIEFS_MAX],\n'
      '            "member_briefs_omitted": max(0, len(briefs) - MEMBER_BRIEFS_MAX),\n'),
     "",
     ("tests/test_entity_graph_similarity_ledger.py::"
      "test_trim_keeps_member_briefs_separate_from_members")),

    ("P2 明细超上限静默截断（少了几条不说）",
     "src/octoever/utils/entity_graph_run_store.py",
     '            "member_briefs_omitted": max(0, len(briefs) - MEMBER_BRIEFS_MAX),',
     '            "member_briefs_omitted": 0,',
     ("tests/test_entity_graph_similarity_ledger.py::"
      "test_trim_caps_member_briefs_and_reports_the_rest")),

    ("P3 成员明细不带时间（明细表画不出基本情况）",
     "src/octoever/entity_graph/similarity_candidates.py",
     '    time_text = happen.strftime("%Y-%m-%d %H:%M") if hasattr(happen, "strftime") else ""',
     '    time_text = ""',
     ("tests/test_entity_graph_similarity.py::"
      "test_cluster_members_carry_a_brief_for_the_detail_panel")),

    ("P4 瘦身载荷丢手法词/辖区/时间跨度（卡片只剩「手法相似」）",
     "src/octoever/utils/entity_graph_run_store.py",
     '            "methods": [str(t) for t in (c.get("methods") or [])',
     '            "methods": [],\n            "x_methods": [str(t) for t in (c.get("methods") or [])',
     ("tests/test_entity_graph_similarity_ledger.py::"
      "test_trim_keeps_member_briefs_separate_from_members")),

    ("P5 单案独有的手法词也算共同手法（标题串味）",
     "src/octoever/entity_graph/similarity_candidates.py",
     "                        if cnt >= 2][:3],",
     "                        if cnt >= 1][:3],",
     ("tests/test_entity_graph_similarity.py::"
      "test_cluster_methods_only_keep_terms_shared_by_two_cases")),

    ("P6 瘦身载荷丢原文标题（卡片退回词拼接）",
     "src/octoever/utils/entity_graph_run_store.py",
     '            "title": str(c.get("title") or "")[:40],',
     '            "title": "",',
     ("tests/test_entity_graph_similarity_ledger.py::"
      "test_trim_keeps_member_briefs_separate_from_members")),

    ("P7 标题不剥句首主语（标题里冒出「嫌疑人」）",
     "src/octoever/entity_graph/similarity_candidates.py",
     "            if phrase.startswith(prefix) and len(phrase) - len(prefix) >= 6:",
     "            if False:",
     ("tests/test_entity_graph_similarity.py::"
      "test_cluster_title_is_a_phrase_from_the_case_text")),
]
