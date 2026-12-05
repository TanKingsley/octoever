"""重点人员主索引（批 1）：身份归并、一人一档、数据体检。

⚠️ 只跑本文件：`pytest tests/test_personnel_store.py --no-cov`
"""

from __future__ import annotations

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
            "case_type TEXT, case_name TEXT, happen_time TEXT, file_time TEXT, "
            "total_loss_money REAL, police_unit TEXT, crime_address TEXT, "
            "district TEXT, street TEXT, case_status INTEGER, delete_mark INTEGER DEFAULT 0)"))
        conn.execute(text(
            "CREATE TABLE case_suspect (suspect_id INTEGER PRIMARY KEY, "
            "case_id INTEGER, name TEXT, alias TEXT, id_card TEXT, phone TEXT, "
            "gender INTEGER, birth TEXT, native_place TEXT, current_address TEXT, "
            "suspect_role INTEGER, arrest_status INTEGER, involve_money REAL, "
            "prior_record INTEGER, occupation TEXT, industry TEXT, work_status TEXT, "
            "family_status TEXT, delete_mark INTEGER DEFAULT 0)"))
        conn.execute(text(
            "CREATE TABLE case_victim (victim_id INTEGER PRIMARY KEY, "
            "case_id INTEGER, name TEXT, id_card TEXT, phone TEXT, age INTEGER, "
            "gender INTEGER, address TEXT, loss_money REAL, report_time TEXT, "
            "occupation TEXT, is_alone INTEGER, delete_mark INTEGER DEFAULT 0)"))
        conn.execute(text(
            "CREATE TABLE case_suspect_relation (relation_id INTEGER PRIMARY KEY, "
            "case_id INTEGER, suspect_a_id INTEGER, suspect_b_id INTEGER, "
            "relation_type INTEGER, confidence REAL, source TEXT, "
            "delete_mark INTEGER DEFAULT 0)"))
        conn.execute(text(
            "CREATE TABLE case_account (account_id INTEGER PRIMARY KEY, "
            "case_id INTEGER, suspect_id INTEGER, account_no TEXT, "
            "register_phone TEXT, account_type INTEGER, risk_level INTEGER, "
            "delete_mark INTEGER DEFAULT 0)"))
        conn.execute(text(
            "CREATE TABLE case_device (device_id INTEGER PRIMARY KEY, "
            "case_id INTEGER, suspect_id INTEGER, imei TEXT, mac_addr TEXT, "
            "device_type INTEGER, is_control INTEGER, delete_mark INTEGER DEFAULT 0)"))
        conn.execute(text(
            "CREATE TABLE case_bank_card (card_id INTEGER PRIMARY KEY, "
            "case_id INTEGER, suspect_id INTEGER, card_no TEXT, bank_name TEXT, "
            "risk_level INTEGER, delete_mark INTEGER DEFAULT 0)"))
        conn.execute(text(
            "INSERT INTO case_info VALUES "
            "(1,'1','刷单案','2026-06-01 10:00:00','2026-06-02 10:00:00',"
            "10000,'西湖派出所','西湖区文三路','西湖区','文三路',1,0),"
            "(2,'1','客服案','2026-06-03 10:00:00','2026-06-04 10:00:00',"
            "20000,'西湖派出所','西湖区文一路','西湖区','文一路',1,0),"
            "(3,'2','赌博案','2026-06-05 10:00:00','2026-06-06 10:00:00',"
            "30000,'滨江派出所','滨江区江南大道','滨江区','江南大道',1,0)"))
        conn.execute(text(
            "INSERT INTO case_suspect VALUES "
            "(1,1,'张三','','330106199001011234','13800000001,13900000001',1,"
            "'1990-01-01','福建安溪','杭州西湖',1,1,30000,1,'无业','电信网络',"
            "'无业','未婚',0),"
            "(2,2,'张三','阿三','330106199001011234','13800000002',1,"
            "'1990-01-01','福建安溪','杭州西湖',4,0,60000,1,'无业','电信网络',"
            "'无业','未婚',0),"
            "(3,1,'张三','','330106199999999999','13700000001',1,"
            "'1999-09-09','浙江杭州','杭州拱墅',2,1,5000,2,'务工','建筑',"
            "'在职','未婚',0),"
            "(4,2,'李四','','','13600000001',1,'1995-05-05','安徽','杭州滨江',"
            "5,1,8000,2,'学生','无固定行业','学生','未婚',0),"
            "(5,3,'李四','','','13600000002',1,'1995-05-05','安徽','杭州滨江',"
            "5,0,9000,2,'学生','无固定行业','学生','未婚',0)"))
        conn.execute(text(
            "INSERT INTO case_victim VALUES "
            "(1,1,'张三','330106199001011234','13800000001',36,1,"
            "'杭州西湖文三路',10000,'2026-06-02 10:00:00','公司职员',0,0),"
            "(2,3,'王五','','13500000001',50,2,'杭州滨江江南大道',30000,"
            "'2026-06-06 10:00:00','退休人员',1,0)"))
        conn.execute(text(
            "INSERT INTO case_suspect_relation VALUES "
            "(1,1,1,3,3,0.9,'同案',0)"))
        conn.execute(text(
            "INSERT INTO case_account VALUES "
            "(1,1,1,'6222000011112222','13800000001',1,3,0)"))
        conn.execute(text(
            "INSERT INTO case_device VALUES "
            "(1,1,1,'IMEI-ABC-1234','AA:BB:CC:DD:EE:FF',1,1,0)"))
        conn.execute(text(
            "INSERT INTO case_bank_card VALUES "
            "(1,1,1,'6222000011112222','某银行',3,0)"))
    return engine


def _prepare(monkeypatch):
    from octoever.models.base import get_meta_session
    from octoever.models.control import ensure_control_tables
    from octoever.models.personnel import ensure_personnel_tables
    from octoever.utils import personnel_store as store

    engine = _biz_engine()
    monkeypatch.setattr(store, "_connector",
                        lambda _t, _d: _FakeConnector(engine))
    session = get_meta_session()
    try:
        ensure_personnel_tables(session.get_bind())
        ensure_control_tables(session.get_bind())
    finally:
        session.close()
    return store, engine


def test_profile_data_reports_columns_and_cross_case_ids(monkeypatch):
    store, _engine = _prepare(monkeypatch)
    out = store.profile_data(T, DS)
    tables = {t["table"]: t for t in out["tables"]}
    assert tables["case_suspect"]["rows"] == 5
    assert tables["case_suspect"]["fields"]["id_card"]["rate"] == 0.6  # 3/5
    assert out["cross_case_id_cards"]["case_suspect"] == 1
    assert out["cross_case_id_cards"]["case_victim"] == 0
    assert any("case_bank_card" in w for w in out["warnings"]) is False


def test_rebuild_resolves_identity_and_keeps_name_collision_apart(monkeypatch):
    store, _engine = _prepare(monkeypatch)
    out = store.rebuild_person_index(T, DS, username="admin")
    assert out["persons"] == 4, "身份证合并/候选人/重名硬负例有人被误并"
    assert out["links"] == 7

    page = store.list_persons(T, DS)
    assert page["total"] == 4
    assert page["summary"]["suspect"] == 3
    assert page["summary"]["victim"] == 2
    assert page["summary"]["candidate"] == 1

    # 同一身份证的嫌疑人 + 受害人 ⇒ 一人多角色、两起案件。
    same = [p for p in page["items"] if p["id_card_mask"].startswith("330106")
            and p["role_flags"] and "victim" in p["role_flags"]][0]
    detail = store.get_person(T, DS, same["id"])
    assert detail is not None
    assert len(detail["cases"]) == 2
    assert {"suspect", "victim"} <= set(detail["person"]["role_flags"])
    kinds = {i["kind"] for i in detail["identifiers"]}
    assert {"id_card", "phone", "account", "device", "card"} <= kinds
    assert detail["relations"], "同案关系没有被映射到人员"
    raw = store.reveal_identifiers(T, DS, same["id"])
    values = {(x["kind"], x["value"]) for x in raw["items"]}
    assert ("id_card", "330106199001011234") in values
    assert ("phone", "13800000001") in values
    assert ("account", "6222000011112222") in values


def test_no_id_card_same_name_birth_is_candidate_not_resolved(monkeypatch):
    store, _engine = _prepare(monkeypatch)
    store.rebuild_person_index(T, DS)
    page = store.list_persons(T, DS, query="李四")
    assert page["total"] == 1
    person = page["items"][0]
    assert person["identity_status"] == "candidate"
    assert "身份待核" in person["risk_tags"]


def test_risk_signals_and_manual_watch_survive_rebuild(monkeypatch):
    store, _engine = _prepare(monkeypatch)
    store.rebuild_person_index(T, DS)
    page = store.list_persons(T, DS, query="张三")
    same = [p for p in page["items"]
            if p["case_count"] == 2 and "victim" in p["role_flags"]][0]
    assert same["risk_level"] == "high"
    labels = set(same["risk_tags"])
    assert {"前科", "在逃", "多次涉案"} <= labels
    assert any("prior_record" == s["key"] for s in same["risk_signals"])
    assert same["watch_status"] == "candidate"
    listing = same["listing"]
    assert set(listing) >= {"q1", "q2", "q3", "q4", "status", "basis"}
    assert listing["q2"]["level"] == "high"
    assert listing["status"] == "listed"
    assert same["listing_status"] == "listed"
    assert listing["q3"]["manageable"] is True
    pid = same["id"]

    store.set_watch(T, DS, pid, status="confirmed", username="admin",
                    days=30)
    assert store.list_persons(T, DS, watch="confirmed")["total"] == 1
    watch_detail = store.get_person(T, DS, pid)["person"]
    assert watch_detail["watch_valid_until"]
    assert watch_detail["watch_expired"] is False
    # 重建后稳定 person_id 仍在，人工确认不能变成孤儿。
    store.rebuild_person_index(T, DS)
    page2 = store.list_persons(T, DS, watch="confirmed")
    assert page2["total"] == 1
    assert page2["items"][0]["id"] == pid

    store.set_watch(T, DS, pid, status="excluded", username="admin")
    assert store.list_persons(T, DS, watch="excluded")["total"] == 1
    cleared = store.set_watch(T, DS, pid, status="clear", username="admin")
    assert cleared["watch_status"] == "candidate"


def test_merge_split_overrides_survive_rebuild(monkeypatch):
    store, _engine = _prepare(monkeypatch)
    store.rebuild_person_index(T, DS)
    page = store.list_persons(T, DS)
    target = [p for p in page["items"]
              if p["case_count"] == 2 and "victim" in p["role_flags"]][0]
    other = [p for p in page["items"]
             if p["id"] != target["id"] and p["name"] == "张三"][0]
    assert page["total"] == 4
    store.merge_persons(T, DS, other["id"], target["id"], username="admin")
    merged = store.list_persons(T, DS)
    assert merged["total"] == 3, "合并覆盖没有生效"
    assert all(p["id"] != other["id"] for p in merged["items"])

    detail = store.get_person(T, DS, target["id"])
    case = next(c for c in detail["cases"] if c["source_id"])
    out = store.split_person_row(
        T, DS, target["id"], case["source_table"], case["source_id"],
        username="admin")
    assert out["new_person_id"]
    assert store.list_persons(T, DS)["total"] == 4, "拆分覆盖没有生效"
    # 再重建一次，人工 merge/split 仍然生效。
    store.rebuild_person_index(T, DS)
    assert store.list_persons(T, DS)["total"] == 4


def test_manual_merge_can_be_undone(monkeypatch):
    store, _engine = _prepare(monkeypatch)
    store.rebuild_person_index(T, DS)
    page = store.list_persons(T, DS)
    target = [p for p in page["items"]
              if p["case_count"] == 2 and "victim" in p["role_flags"]][0]
    other = [p for p in page["items"]
             if p["id"] != target["id"] and p["name"] == "张三"][0]
    from octoever.utils import control_store

    rule = control_store.create_rule(T, DS, template="wanted",
                                     name="全员规则", username="admin")
    control_store.update_rule(T, DS, rule["id"], signals=[], risk_levels=[],
                              min_case_count=0, username="admin")
    control_store.evaluate_rules(T, DS)
    store.set_watch(T, DS, other["id"], status="confirmed", username="admin")
    store.merge_persons(T, DS, other["id"], target["id"], username="admin")
    assert store.list_persons(T, DS)["total"] == 3
    overrides = store.list_overrides(T, DS)["items"]
    assert overrides and overrides[0]["kind"] == "merge"
    undo = store.delete_override(T, DS, overrides[0]["id"], username="admin")
    assert undo["watch_restored"] is True
    assert undo["hits_restored"] >= 1
    assert store.list_persons(T, DS)["total"] == 4, "撤销合并没有恢复来源人员"
    restored = store.get_person(T, DS, other["id"])
    assert restored and restored["person"]["watch_status"] == "confirmed"
    assert any(h["person_id"] == other["id"]
               for h in control_store.list_hits(T, DS)["items"])


def test_exclusive_rule_keeps_only_highest_priority_hit(monkeypatch):
    from octoever.utils import control_store

    store, _engine = _prepare(monkeypatch)
    store.rebuild_person_index(T, DS)
    wanted = control_store.create_rule(
        T, DS, template="wanted", name="互斥在逃", username="admin")
    control_store.update_rule(
        T, DS, wanted["id"], priority=10, exclusive=True, username="admin")
    control_store.create_rule(
        T, DS, template="high_risk", name="高风险", username="admin")
    control_store.evaluate_rules(T, DS)
    hits = control_store.list_hits(T, DS)
    assert len(hits["items"]) == 1
    assert hits["items"][0]["rule_name"] == "互斥在逃"


def test_incremental_refresh_only_rebuilds_when_business_changes(monkeypatch):
    store, engine = _prepare(monkeypatch)
    first = store.refresh_person_index(T, DS)
    assert first["changed"] is True
    second = store.refresh_person_index(T, DS)
    assert second["changed"] is False, "无变化时仍全量重建"
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO case_info VALUES "
            "(4,'1','新案','2026-07-01 10:00:00','2026-07-02 10:00:00',"
            "5000,'西湖派出所','西湖区','西湖区','文三路',1,0)"))
        conn.execute(text(
            "INSERT INTO case_suspect VALUES "
            "(6,4,'新人','','330106200001016666','13600000009',1,"
            "'2000-01-01','浙江','杭州',1,0,5000,2,'学生','无固定行业',"
            "'学生','未婚',0)"))
    third = store.refresh_person_index(T, DS)
    assert third["changed"] is True
    assert store.get_sync_state(T, DS)["rebuilt_at"]


def test_personnel_export_masked_and_raw(monkeypatch):
    store, _engine = _prepare(monkeypatch)
    store.rebuild_person_index(T, DS)
    masked = store.export_personnel_rows(T, DS, raw=False)
    assert masked["count"] == 4
    assert "身份证" not in masked["headers"]
    raw = store.export_personnel_rows(T, DS, raw=True)
    assert "身份证" in raw["headers"]
    assert any("330106199001011234" in row for row in raw["rows"])


def test_candidate_queue_lists_unresolved_people(monkeypatch):
    store, _engine = _prepare(monkeypatch)
    store.rebuild_person_index(T, DS)
    out = store.list_candidates(T, DS)
    assert out["total"] >= 1
    assert any(item["person"]["identity_status"] in ("candidate", "unresolved")
               for item in out["items"])
    assert "suggestions" in out["items"][0]


def test_candidate_dismissal_hides_suggestion(monkeypatch):
    store, engine = _prepare(monkeypatch)
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO case_suspect VALUES "
            "(6,1,'王五','','','13500000001',2,'1990-02-02','浙江','杭州',"
            "1,0,5000,2,'学生','无固定行业','学生','未婚',0)"))
    store.rebuild_person_index(T, DS)
    page = store.list_persons(T, DS)
    victim = [p for p in page["items"]
              if "victim" in p["role_flags"] and p["name"] == "王五"][0]
    suspect = [p for p in page["items"]
               if p["role_flags"] == ["suspect"] and p["name"] == "王五"][0]
    cands = store.list_candidates(T, DS)["items"]
    victim_item = [x for x in cands if x["person"]["id"] == victim["id"]][0]
    assert any(s["person_id"] == suspect["id"]
               for s in victim_item["suggestions"])
    store.dismiss_candidate(T, DS, victim["id"], suspect["id"], username="admin")
    cands2 = store.list_candidates(T, DS)["items"]
    victim_item2 = [x for x in cands2 if x["person"]["id"] == victim["id"]][0]
    assert all(s["person_id"] != suspect["id"]
               for s in victim_item2["suggestions"])


def test_watch_history_is_appended(monkeypatch):
    """关注态每次显式变更都追加历史；clear 也要留痕。"""
    store, _engine = _prepare(monkeypatch)
    store.rebuild_person_index(T, DS)
    person = store.list_persons(T, DS)["items"][0]
    # 元库可能被前面的用例写过关注态；先归一，保证 from_status 可断言。
    store.set_watch(T, DS, person["id"], status="clear",
                    note="test reset", username="test")

    store.set_watch(T, DS, person["id"], status="confirmed",
                    note="核实为重点", username="张三")
    store.set_watch(T, DS, person["id"], status="excluded",
                    note="排除", username="李四")
    store.set_watch(T, DS, person["id"], status="clear",
                    note="恢复候选", username="王五")

    detail = store.get_person(T, DS, person["id"])
    assert detail["person"]["watch_status"] in ("none", "candidate")
    history = detail["watch_history"][:3]
    assert [x["to_status"] for x in history] == ["none", "excluded",
                                                 "confirmed"]
    assert [x["from_status"] for x in history] == ["excluded", "confirmed",
                                                  "none"]
    assert history[0]["changed_by"] == "王五"
    assert history[0]["note"] == "恢复候选"


def test_manual_suspended_watch_is_allowed(monkeypatch):
    """人工挂起是中间态：保留在人员列表，但不进入布控池。"""
    store, _engine = _prepare(monkeypatch)
    store.rebuild_person_index(T, DS)
    person = store.list_persons(T, DS)["items"][0]
    store.set_watch(T, DS, person["id"], status="clear", username="test")
    out = store.set_watch(T, DS, person["id"], status="suspended",
                          note="暂无落脚点", username="李四")
    assert out["watch_status"] == "suspended"
    assert store.list_persons(T, DS, watch="suspended")["total"] == 1
    detail = store.get_person(T, DS, person["id"])
    assert detail["person"]["watch_status"] == "suspended"
    store.set_watch(T, DS, person["id"], status="clear", username="test")


def test_victim_protection_status_and_filter(monkeypatch):
    """受害人保护是与嫌疑人列管分开的一条轨：状态、动作、筛选都独立。"""
    store, _engine = _prepare(monkeypatch)
    store.rebuild_person_index(T, DS)
    victim = [p for p in store.list_persons(T, DS)["items"]
              if "victim" in p["role_flags"]][0]
    assert victim["victim_listing"]["victim_case_count"] >= 1
    store.set_victim_watch(T, DS, victim["id"], status="pending",
                           note="待回访", username="李四")
    pending = store.list_persons(T, DS, state="v_pending")
    assert any(x["id"] == victim["id"] for x in pending["items"])
    store.set_victim_watch(T, DS, victim["id"], status="contacted",
                           note="已电话回访", username="李四")
    detail = store.get_person(T, DS, victim["id"])
    assert detail["person"]["victim_watch_status"] == "contacted"
    assert detail["person"]["victim_protection_status"] == "contacted"
    contacted = store.list_persons(T, DS, state="v_contacted")
    assert any(x["id"] == victim["id"] for x in contacted["items"])
    store.set_victim_watch(T, DS, victim["id"], status="clear",
                           username="李四")
    detail = store.get_person(T, DS, victim["id"])
    history = detail["victim_watch_history"]
    assert len(history) >= 3, "保护动作没有追加历史"
    assert {h["to_status"] for h in history} >= {"pending", "contacted", "none"}
    assert history[0]["changed_by"] == "李四"
    analysis = store.victim_analysis(T, DS, days=90)
    assert analysis["victims"] >= 1
    assert analysis["cases"] >= 1
    assert analysis["methods"]
    assert analysis["method_profiles"]
    assert analysis["method_profiles"][0]["profile"]
    assert any(x["count"] for x in analysis["bands"]
               if x["label"] in ("31-45", "46-60")), (
        "受害人年龄没有从 birth / case_victim.age 落进年龄段")
    assert len(analysis["trend"]) == 12
    assert analysis["matrix"]
    # 小样本（<20 人）不抑制，避免演示库全部变成「—」。
    assert analysis["suppression"]["applied"] is False
    repeat_scope = store.victim_analysis(T, DS, days=90, scope="repeat")
    assert repeat_scope["scope"] == "repeat"
    assert repeat_scope["victims"] <= analysis["victims"]
    readonly = store.victim_analysis(T, DS, days=90, can_detail=False)
    assert readonly["can_detail"] is False
    assert all(x["name"] == "—" for x in readonly["repeat_list"])
    exported = store.export_victim_analysis_rows(T, DS, days=90)
    assert exported["rows"][0][0] == "分析范围"
    assert any(row and row[0] == "高频手法" for row in exported["rows"])
    # 单人重判只重写这一人，四问与保护建议都应重新出现。
    rejudged = store.rejudge_person(T, DS, victim["id"], username="测试")
    assert rejudged["listing"]["status"] in ("listed", "conditional", "none")
    assert rejudged["victim_listing"]
    batch = store.rejudge_conditional(T, DS, username="测试")
    assert batch["scanned"] >= batch["rejudged"] >= 0
    all_batch = store.rejudge_all_conditional(T, username="测试")
    assert all_batch["datasources"] >= 1
    # 纯受害人明文独立开关：关闭后导出只留脱敏证件，手机/卡等留空。
    pure = [p for p in store.list_persons(T, DS)["items"]
            if "victim" in p["role_flags"]
            and "suspect" not in p["role_flags"]][0]
    out = store.export_personnel_rows(T, DS, raw=True, victim_raw=False)
    row = next(r for r in out["rows"] if r[0] == pure["id"])
    assert row[-4] == "" and row[-1] == "", "受害人明文开关关闭后仍导出了原值"


def test_control_rules_create_evaluate_and_handle(monkeypatch):
    from octoever.utils import control_store

    store, _engine = _prepare(monkeypatch)
    store.rebuild_person_index(T, DS)
    # 模板列表来自后端；前端只提交 template key。
    templates = control_store.list_rules(T, DS)["templates"]
    assert any(t["key"] == "wanted" for t in templates)
    created = control_store.create_rule(
        T, DS, template="wanted", name="在逃测试", cooldown_hours=24,
        username="admin")
    assert created["rule_type"] == "person"
    edited = control_store.update_rule(
        T, DS, created["id"], signals=["prior_record"],
        risk_levels=["high", "medium"], min_case_count=2, priority=7,
        username="admin")
    assert edited["config"]["signals"] == ["prior_record"]
    assert edited["config"]["min_case_count"] == 2
    assert edited["priority"] == 7
    history = control_store.list_rule_revisions(
        T, DS, created["id"])["items"]
    assert {x["action"] for x in history} >= {"create", "update"}
    # 回滚到「创建」那条 = 恢复模板默认条件；并且回滚本身也留痕。
    create_rev = [x for x in history if x["action"] == "create"][0]
    restored = control_store.rollback_rule(
        T, DS, created["id"], create_rev["id"], username="admin")
    assert restored["config"]["signals"] != ["prior_record"]
    assert restored["config"]["min_case_count"] == 0
    assert restored["priority"] == 0
    after = control_store.list_rule_revisions(
        T, DS, created["id"])["items"]
    assert any(x["action"] == "rollback" for x in after)
    # 再改回去，后续评估/命中用例保持原条件。
    control_store.update_rule(
        T, DS, created["id"], signals=["prior_record"],
        risk_levels=["high", "medium"], min_case_count=2, priority=7,
        username="admin")

    preview = control_store.preview_rule(
        T, DS, signals=["prior_record"], min_case_count=2)
    assert preview["matched"] >= 1
    out = control_store.evaluate_rules(T, DS)
    assert out["new"] >= 1
    assert out.get("notified", 0) >= 1, "新命中没有写站内通知"
    hit_people = store.list_persons(T, DS, hit="open")
    assert hit_people["total"] >= 1
    assert hit_people["summary"]["hit_people"] >= 1
    assert any(x["hit_open_count"] >= 1 for x in hit_people["items"])
    hits = control_store.list_hits(T, DS)
    hit = hits["items"][0]
    assert hit["rule_name"] == "在逃测试"
    assert hit["person_name"] == "张三"
    assert hit["status"] == "new"
    assert hit["cases"], "命中详情没有带出案件"
    rule_item = [r for r in control_store.list_rules(T, DS)["items"]
                 if r["id"] == created["id"]][0]
    assert rule_item["hit_count"] >= 1
    assert rule_item["hit_status_counts"].get("new", 0) >= 1
    stats = control_store.control_stats(T, DS, days=14)
    assert stats["summary"]["new"] >= 1
    assert stats["total"] >= 1
    assert stats["trend"][-1]["count"] >= 1
    assert any(r["id"] == created["id"] and r["hit_count"] >= 1
               for r in stats["rules"])
    assert stats["pending_oldest_hours"] >= 0
    filtered = control_store.list_hits(
        T, DS, rule_id=created["id"], query="张三")
    assert filtered["total"] >= 1
    assert all(x["rule_id"] == created["id"] for x in filtered["items"])
    assert any(x["id"] == created["id"] for x in filtered["rules"])
    assert control_store.list_hits(T, DS, query="不存在的人")["total"] == 0
    ledger = control_store.export_hits(T, DS, rule_id=created["id"])
    assert "布控规则" in ledger["headers"]
    assert ledger["count"] >= 1

    bulk = control_store.update_hits_bulk(
        T, DS, [hit["id"]], status="acknowledged", username="admin")
    assert bulk["updated"] == 1
    assert control_store.list_hits(
        T, DS, status="acknowledged")["summary"]["acknowledged"] == 1

    control_store.update_hit(T, DS, hit["id"], status="handled",
                             note="已核查", assigned_to="李警官",
                             username="admin")
    handled = control_store.list_hits(T, DS, status="handled")["items"][0]
    assert handled["assigned_to"] == "李警官"
    # 一人一档必须回显布控命中与关注态操作人/时间 —— 否则“全程留痕”只留在命中页。
    detail = store.get_person(T, DS, hit["person_id"])
    hit_record = [x for x in detail["control_hits"] if x["id"] == hit["id"]][0]
    assert hit_record["rule_name"] == "在逃测试"
    assert hit_record["status"] == "handled"
    assert hit_record["handled_by"] == "admin"
    # 处置结果回灌：命中 handled 后 Q4 的待处置命中数应归零。
    assert detail["person"]["listing"]["q4"].get("open_hits") == 0
    store.set_watch(T, DS, hit["person_id"], status="confirmed",
                    note="已核实", username="李警官")
    detail = store.get_person(T, DS, hit["person_id"])
    assert detail["person"]["watch_updated_by"] == "李警官"
    assert detail["person"]["watch_updated_at"]
    again = control_store.evaluate_rules(T, DS)
    assert again["skipped"] >= 1, "冷却/无新案件时不应重复提醒"
    assert control_store.list_hits(
        T, DS, status="handled")["summary"]["handled"] == 1


def test_birth_from_id_card_covers_18_and_15_digit():
    from octoever.utils.personnel_store import _birth_from_id_card

    assert _birth_from_id_card("330106199001011234") == "1990-01-01"
    assert _birth_from_id_card("330106900101123") == "1990-01-01"
    assert _birth_from_id_card("") == ""


def test_snapshot_center_backfill_fills_highest_score_member():
    from octoever.utils.entity_graph_run_store import _fill_cluster_centers

    payload = {"clusters": [{
        "members": ["1", "2"],
        "member_briefs": [{"case_id": "1", "score": 0.2},
                          {"case_id": "2", "score": 0.9}],
    }]}
    filled, cases = _fill_cluster_centers(payload)
    assert filled == 1
    assert payload["clusters"][0]["center"] == "2"
    assert cases == {"1", "2"}


def test_reveal_route_helpers_exist():
    """明文路由用到的私有 helper 必须在本模块定义；漏了就是运行时 NameError/500。"""
    from pathlib import Path

    src = Path(
        "src/octoever/api/routes_personnel.py").read_text(encoding="utf-8")
    for helper in ("_username", "_analyst", "_datasource"):
        assert "def " + helper + "(" in src, f"明文路由缺 helper {helper}"


def test_routes_are_registered_under_investigation_personnel():
    """前端和路由表一旦分叉，页面会静默 404。"""
    from octoever.api.routes_control import router as control_router
    from octoever.api.routes_personnel import router

    got = {}
    for route in router.routes:
        path = getattr(route, "path", "")
        if path.startswith("/investigation/personnel"):
            got.setdefault(path, set()).update(route.methods or ())
    assert got["/investigation/personnel"] == {"GET"}
    assert got["/investigation/personnel/data-profile"] == {"GET"}
    assert got["/investigation/personnel/candidates"] == {"GET"}
    assert got["/investigation/personnel/candidates/dismiss"] == {"POST"}
    assert got["/investigation/personnel/export"] == {"GET"}
    assert got["/investigation/personnel/victim-analysis"] == {"GET"}
    assert got["/investigation/personnel/sync-state"] == {"GET"}
    assert got["/investigation/personnel/refresh"] == {"POST"}
    assert got["/investigation/personnel/overrides"] == {"GET"}
    assert got["/investigation/personnel/overrides/{override_id}"] == {"DELETE"}
    assert got["/investigation/personnel/rebuild"] == {"POST"}
    assert got["/investigation/personnel/{person_id}"] == {"GET"}
    assert got["/investigation/personnel/{person_id}/watch"] == {"PUT"}
    assert got[
        "/investigation/personnel/{person_id}/victim-watch"] == {"PUT"}
    assert got[
        "/investigation/personnel/{person_id}/rejudge"] == {"POST"}
    assert got["/investigation/personnel/rejudge-batch"] == {"POST"}
    assert got["/investigation/personnel/snapshot-centers"] == {"POST"}
    assert got[
        "/investigation/personnel/victim-analysis/export"] == {"GET"}
    assert got["/investigation/personnel/{person_id}/merge"] == {"POST"}
    assert got["/investigation/personnel/{person_id}/split"] == {"POST"}
    assert got[
        "/investigation/personnel/{person_id}/identifiers/reveal"] == {"GET"}

    got_control = {}
    for route in control_router.routes:
        path = getattr(route, "path", "")
        if path.startswith("/investigation/control"):
            got_control.setdefault(path, set()).update(route.methods or ())
    assert got_control["/investigation/control/rules"] == {"GET", "POST"}
    assert got_control["/investigation/control/rules/{rule_id}"] == {"PUT", "DELETE"}
    assert got_control["/investigation/control/rules/{rule_id}/history"] == {"GET"}
    assert got_control[
        "/investigation/control/rules/{rule_id}/rollback"] == {"POST"}
    assert got_control["/investigation/control/preview"] == {"POST"}
    assert got_control["/investigation/control/evaluate"] == {"POST"}
    assert got_control["/investigation/control/stats"] == {"GET"}
    assert got_control["/investigation/control/hits"] == {"GET"}
    assert got_control["/investigation/control/hits/export"] == {"GET"}
    assert got_control["/investigation/control/hits/bulk"] == {"PUT"}
    assert got_control["/investigation/control/hits/{hit_id}"] == {"PUT"}
