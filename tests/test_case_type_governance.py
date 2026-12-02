"""B0 类型治理 store：扫描 / 提议 / 审批 / 覆盖率 / 版本。

判据集中在**会静默错**的五处：

1. 再扫描把人工 approved 的规范名/状态冲掉 ⇒ 治理成果一夜回滚；
2. 模型提议直接落 approved ⇒ 没人审就参与语义类型组；
3. 覆盖率用**码数**而不是**案件数**加权 ⇒ 一个 1 案的小类拉高覆盖；
4. 样例把正文/PII 落库 ⇒ 治理表变成第二份案件库；
5. 版本哈希/覆盖率分页截断（>500 行）⇒ 改了治理却不改版本、缓存不失效。

⚠️ 只跑本文件：`pytest tests/test_case_type_governance.py --no-cov`
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

T = "default"
DS = "ds_case"


class _FakeConnector:
    def __init__(self, engine):
        self.engine = engine


def _biz_engine():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False},
        poolclass=StaticPool)
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE case_info (case_id INTEGER PRIMARY KEY, "
            "case_type TEXT, case_summary TEXT, delete_mark INTEGER DEFAULT 0)"))
        conn.execute(text(
            "CREATE TABLE case_report (case_id INTEGER, report_id INTEGER, "
            "report_content TEXT, delete_mark INTEGER DEFAULT 0)"))
        conn.execute(text(
            "CREATE TABLE case_victim (case_id INTEGER, victim_id INTEGER, "
            "victim_desc TEXT, delete_mark INTEGER DEFAULT 0)"))
        conn.execute(text(
            "CREATE TABLE case_type_dict (type_code TEXT, type_name TEXT)"))
        conn.execute(text(
            "INSERT INTO case_type_dict VALUES "
            "('A','冒充客服'),('B','冒充公检法'),('C','贷款诈骗')"))
        conn.execute(text(
            "INSERT INTO case_info VALUES "
            "(1,'A','',0),(2,'A','',0),(3,'B','',0),(4,'C','',0)"))
        conn.execute(text(
            "INSERT INTO case_report VALUES "
            "(1,1,'受害人接到冒充客服电话 13800001111',0),"
            "(2,1,'冒充客服退款 13900002222',0),"
            "(3,1,'冒充公检法要求转账',0),"
            "(4,1,'贷款被骗',0)"))
    return engine


@pytest.fixture
def gov(monkeypatch):
    from octoever.utils import case_type_governance_store as store

    engine = _biz_engine()
    monkeypatch.setattr(store, "_connector",
                        lambda _t, _d: _FakeConnector(engine))
    return store, engine


def test_detect_sources_lists_table_field_and_name_dict(gov):
    """第 1 步提示：扫哪张表、哪个字段、名称从哪来；⛔ 把摘要当类型字段。"""
    store, _engine = gov
    out = store.detect_sources(T, DS)
    assert out["table"] == "case_info"
    assert out["primary"] == "case_type"
    fields = {c["field"] for c in out["candidates"]}
    assert "case_type" in fields
    assert "case_summary" not in fields, "摘要文本被当成类型候选字段"
    first = out["candidates"][0]
    assert first["field"] == "case_type" and first["primary"] is True
    assert first["samples"][:3] == ["A", "B", "C"]
    assert out["name_source"] == {
        "table": "case_type_dict", "code_field": "type_code",
        "name_field": "type_name"}
    text_fields = {(t["table"], t["field"]) for t in out["text_sources"]}
    assert ("case_report", "report_content") in text_fields


def test_scan_can_use_confirmed_source_field(gov):
    """检测出多个候选时，用户选中的列必须真的进入扫描 SQL。"""
    store, engine = gov
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE case_info ADD COLUMN case_category TEXT"))
        conn.execute(text(
            "UPDATE case_info SET case_category = CASE case_type "
            "WHEN 'A' THEN 'cat_a' WHEN 'B' THEN 'cat_b' ELSE 'cat_c' END"))
    detected = store.detect_sources(T, DS)
    assert {"case_type", "case_category"} <= {
        c["field"] for c in detected["candidates"]}
    assert any("多个候选" in w for w in detected["warnings"])
    out = store.scan(T, DS, username="admin", source_field="case_category")
    assert out["codes"] == 3 and out["total_cases"] == 4
    rows = {r["raw_code"]: r for r in store.list_rows(T, DS)["items"]}
    assert set(rows) == {"cat_a", "cat_b", "cat_c"}
    with pytest.raises(ValueError, match="没有字段"):
        store.scan(T, DS, source_field="not_a_column")
    with pytest.raises(ValueError, match="不像类型字段"):
        store.scan(T, DS, source_field="case_summary")


def test_approve_and_backfill_map_labels_to_taxonomy(gov):
    """只填规范名也必须落 taxonomy；旧 approved 行读时幂等回填。"""
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import CaseTypeGovernance

    store, engine = gov
    store.scan(T, DS, username="admin")
    out = store.approve(T, DS, "A", canonical_label="刷单返利诈骗",
                        username="admin")
    assert out["taxonomy_id"], "批准时没有按规范名补 taxonomy"
    assert "刷单返利" in out["taxonomy_path"]

    # 模拟旧版模型提议：只有 label，没有 taxonomy 字段。
    s = get_meta_session()
    try:
        row = s.query(CaseTypeGovernance).filter(
            CaseTypeGovernance.tenant_id == T,
            CaseTypeGovernance.datasource_id == DS,
            CaseTypeGovernance.raw_code == "A").first()
        row.taxonomy_id = ""
        row.taxonomy_path = ""
        row.taxonomy_level = 0
        row.behavior_key = ""
        s.commit()
    finally:
        s.close()
    filled = store.backfill_taxonomy(T, DS)
    assert filled["filled"] == 1
    row = [r for r in store.list_rows(T, DS)["items"]
           if r["raw_code"] == "A"][0]
    assert row["taxonomy_id"] and "刷单返利" in row["taxonomy_path"]
    assert store.coverage(T, DS)["taxonomy_coverage"] > 0


def test_scan_upserts_and_never_overwrites_approved(gov):
    store, engine = gov
    first = store.scan(T, DS, username="admin")
    assert first == {"inserted": 3, "updated": 0, "codes": 3,
                     "total_cases": 4}

    store.approve(T, DS, "A", canonical_label="冒充客服诈骗",
                  group_hint="冒充客服", username="admin")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO case_info VALUES (5,'A','',0)"))
    second = store.scan(T, DS, username="admin")
    assert second["inserted"] == 0 and second["updated"] == 3
    row = [r for r in store.list_rows(T, DS)["items"]
           if r["raw_code"] == "A"][0]
    assert row["status"] == "approved", "扫描把人工审批状态冲掉了"
    assert row["canonical_label"] == "冒充客服诈骗"
    assert row["group_hint"] == "冒充客服"
    assert row["case_count"] == 3, "案件数必须跟着业务库更新"


@pytest.mark.asyncio
async def test_propose_is_never_auto_approved_and_samples_are_masked(
        gov, monkeypatch):
    store, _engine = gov
    store.scan(T, DS, username="admin")
    captured = {}

    async def fake_ask(rows, existing, username):
        captured["rows"] = rows
        return ([{"raw_code": "A", "canonical_label": "冒充客服诈骗",
                  "group_hint": "冒充客服", "confidence": 0.9,
                  "reason": "话术明确"},
                 {"raw_code": "B", "canonical_label": "",
                  "group_hint": "", "confidence": 0.2,
                  "reason": "看不清"}],
                "fake")

    monkeypatch.setattr(store, "_ask_proposals", fake_ask)
    result = await store.propose(T, DS, username="admin")
    assert result["proposed"] == 2
    rows = {r["raw_code"]: r for r in store.list_rows(T, DS)["items"]}
    assert rows["A"]["status"] == "pending", "提议⛔ 自动 approved"
    assert rows["B"]["status"] == "unknown", "空规范名必须是 unknown"
    assert rows["C"]["status"] == "pending"

    sent = "\n".join(s for item in captured["rows"]
                     for s in item.get("samples") or [])
    assert "13800001111" not in sent, "样例把手机号原样喂给模型"
    assert "13900002222" not in sent
    assert sent, "提议根本没带样例文本"
    # 治理表只存 id，不存正文
    assert "13800001111" not in str(rows["A"])
    assert rows["A"]["sample_case_ids"] == [1, 2]


@pytest.mark.asyncio
async def test_propose_does_not_clobber_approval_made_during_llm(
        gov, monkeypatch):
    """模型跑着时管理员批准了 ⇒ 写回只认 pending/unknown，⛔ 覆盖回 pending。"""
    store, _engine = gov
    store.scan(T, DS, username="admin")

    async def fake_ask(rows, existing, username):
        store.approve(T, DS, "A", canonical_label="人工定名",
                      group_hint="人工组", username="admin")
        return ([{"raw_code": "A", "canonical_label": "模型定名",
                  "group_hint": "模型组", "confidence": 0.9,
                  "reason": "x"}], "fake")

    monkeypatch.setattr(store, "_ask_proposals", fake_ask)
    result = await store.propose(T, DS, username="admin")
    assert result["proposed"] == 0
    row = [r for r in store.list_rows(T, DS)["items"]
           if r["raw_code"] == "A"][0]
    assert row["status"] == "approved"
    assert row["canonical_label"] == "人工定名", "模型写回把人工审批冲掉了"


def test_approval_requires_label_and_coverage_is_case_weighted(gov):
    store, _engine = gov
    store.scan(T, DS, username="admin")
    with pytest.raises(ValueError, match="canonical_label"):
        store.approve(T, DS, "A", canonical_label="")
    store.approve(T, DS, "A", canonical_label="冒充客服诈骗",
                  group_hint="冒充客服", username="admin")
    cov = store.coverage(T, DS)
    assert cov["approved_codes"] == 1
    assert cov["case_coverage"] == pytest.approx(0.5), "应按案件数加权"
    v1 = cov["governance_version"]
    store.approve(T, DS, "B", canonical_label="冒充公检法诈骗",
                  group_hint="冒充公检法", username="admin")
    cov2 = store.coverage(T, DS)
    assert cov2["case_coverage"] == pytest.approx(0.75)
    assert cov2["governance_version"] != v1, "审批后版本必须变"


def test_list_pagination_filters_and_forces_scan_first(gov):
    store, _engine = gov
    assert store.list_rows(T, DS)["total"] == 0
    with pytest.raises(ValueError, match="先 scan"):
        store.approve(T, DS, "A", canonical_label="x")
    store.scan(T, DS, username="admin")
    store.approve(T, DS, "A", canonical_label="冒充客服诈骗")
    page = store.list_rows(T, DS, status="approved", limit=1)
    assert page["total"] == 1
    assert page["items"][0]["raw_code"] == "A"
    assert store.list_rows(T, DS, status="pending")["total"] == 2


def test_bulk_approve_only_high_confidence_rows(gov):
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import CaseTypeGovernance

    store, _engine = gov
    store.scan(T, DS, username="admin")
    s = get_meta_session()
    try:
        for code, label, conf in (
                ("A", "冒充客服", 0.92), ("B", "冒充公检法", 0.60)):
            row = s.query(CaseTypeGovernance).filter(
                CaseTypeGovernance.tenant_id == T,
                CaseTypeGovernance.datasource_id == DS,
                CaseTypeGovernance.raw_code == code).first()
            row.canonical_label = label
            row.confidence = conf
            row.status = "pending"
        s.commit()
    finally:
        s.close()
    out = store.bulk_approve(T, DS, username="admin", min_confidence=0.85)
    assert out["approved"] == 1 and out["codes"] == ["A"]
    assert out["threshold"] == 0.85
    assert out["labeled_pending"] == 2
    assert out["max_confidence"] == pytest.approx(0.92)
    rows = {r["raw_code"]: r for r in store.list_rows(T, DS)["items"]}
    assert rows["A"]["status"] == "approved"
    assert rows["B"]["status"] == "pending", "低置信提议被批量放行了"
    # 阈值可调低：0 个时界面必须能解释/继续操作。
    out2 = store.bulk_approve(T, DS, username="admin", min_confidence=0.5)
    assert out2["approved"] == 1 and out2["codes"] == ["B"]


def test_reset_status_restores_all_rows_without_deleting_labels(gov):
    store, _engine = gov
    store.scan(T, DS, username="admin")
    store.approve(T, DS, "A", canonical_label="刷单返利诈骗",
                  username="admin")
    store.approve(T, DS, "B", canonical_label="冒充公检法诈骗",
                  status="ignored", username="admin")
    out = store.reset_status(T, DS, username="admin")
    assert out["reset"] == 3
    rows = {r["raw_code"]: r for r in store.list_rows(T, DS)["items"]}
    assert rows["A"]["status"] == "pending"
    assert rows["B"]["status"] == "pending"
    assert rows["A"]["canonical_label"] == "刷单返利诈骗", "恢复把已有标签清掉了"
    assert rows["A"]["taxonomy_id"], "恢复把映射清掉了"


def test_csv_import_updates_existing_and_reports_unknown(gov):
    store, _engine = gov
    store.scan(T, DS, username="admin")
    out = store.import_rows(T, DS, [
        {"raw_code": "A", "canonical_label": "冒充客服诈骗",
         "group_hint": "客服", "status": "approved"},
        {"raw_code": "ZZZ", "canonical_label": "不存在", "status": "approved"},
    ], username="admin")
    assert out["updated"] == 1 and out["skipped"] == 1
    assert any("ZZZ" in e for e in out["errors"])
    row = [r for r in store.list_rows(T, DS)["items"]
           if r["raw_code"] == "A"][0]
    assert row["status"] == "approved"
    assert row["canonical_label"] == "冒充客服诈骗"


def test_routes_are_registered_under_investigation():
    """导入即校验端点形状；⛔ 改路径却漏改前端（或反之）会静默 404。"""
    from octoever.api.routes_investigation import router

    got = {}
    for route in router.routes:
        path = getattr(route, "path", "")
        if path.startswith("/investigation/type") or path == "/investigation/gate":
            got.setdefault(path, set()).update(route.methods or ())
    assert got["/investigation/type-governance"] == {"GET"}
    assert got["/investigation/type-governance/coverage"] == {"GET"}
    assert got["/investigation/type-governance/sources"] == {"GET"}
    assert got["/investigation/type-governance/scan"] == {"POST"}
    assert got["/investigation/type-governance/auto-map"] == {"POST"}
    assert got["/investigation/type-governance/reset"] == {"POST"}
    assert got["/investigation/type-governance/propose"] == {"POST"}
    assert got["/investigation/type-governance/approve"] == {"PUT"}
    assert got["/investigation/type-governance/rebuild"] == {"POST"}
    assert got["/investigation/type-governance/bulk-approve"] == {"POST"}
    assert got["/investigation/type-governance/export"] == {"GET"}
    assert got["/investigation/type-governance/import"] == {"POST"}
    assert got["/investigation/type-groups"] == {"GET"}
    assert got["/investigation/gate"] == {"GET", "PUT"}
