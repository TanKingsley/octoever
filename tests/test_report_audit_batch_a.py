"""批 A：审计三列落库 + 两遍式开关可下发 + 开定时拦未确认指标 + 预览耗时。

对应 PRD §5.3（预览弹窗的耗时/脱敏）、§5.4（章节绑定页的两遍式开关）、
§5.7 / §8（审计详情弹窗的三块数据）、§10.2（定时按钮的后端那一半）。

## 这一批治的四个"没有报错"的形态

1. **审计详情永远三块空** —— 那三块（告警&缺口 / LLM 调用 / spec 快照）
   **从来没落过库**。界面做出来也只能写"未记录"，而用户会读成"这次没问题"。
2. **两遍式开关是个装饰** —— `_OVERRIDE_KEYS` 不收这个键 ⇒ 界面拨了，
   存进 `spec_override` 当场 400；"新向导默认开"永远做不到。
3. **开定时时带着没确认的指标** —— 每期都跑、每期都写「缺数据」，
   而用户是在"开定时"那一刻做决定的，那时屏幕上什么提示都没有。
4. **`NULL` 与 `[]` 被抹成同一个状态** —— 前者是"这一版之前跑的，当初没采"，
   后者是"采了、空"。合成一句"没有记录"就是谎。

🔴 每条判据都配了变异（文件末尾 `MUTATIONS`）。
"""

from __future__ import annotations

import asyncio

import pytest

from octoever.report.builder import build_report
from octoever.report.spec import (
    MetricSlot,
    ReportSpec,
    SectionSpec,
    SpecOverrideError,
    apply_override,
)

TENANT = "default"


def _spec(two_pass: bool = False) -> ReportSpec:
    return ReportSpec(
        id="t_audit", name="审计测试", description="",
        sections=(
            SectionSpec(heading="总览", metrics=(MetricSlot(label="总量", metric="立案数"),),
                        narrative=True, narrative_hint="说总体"),
            # 综合章：零数据槽位 ⇒ 两遍式下单独一遍
            SectionSpec(heading="结论", metrics=(), narrative=True,
                        narrative_hint="写结论"),
        ),
        format="docx", title_template="审计（{period}）", version="1.0.0",
        requires_modules=(), periodic_default="", layout="plain",
        enable_two_pass_narrative=two_pass,
    )


async def _fetch(metric, slot):
    return {"ok": True, "sql": "select 1 as n", "columns": ["n"],
            "rows": [[1]], "row_count": 1}


def _run(spec):
    async def _narrative(payload):
        return ({p["章节"]: "写了一段" for p in payload}, "")

    return asyncio.run(build_report(spec, fetch_metric=_fetch,
                                    narrative=_narrative, period="第1期"))


# ══════════════════════════════════════════════════════════
#  ① 每一次叙述调用都留下一条记录（单遍 / 两遍都走同一个注入口）
# ══════════════════════════════════════════════════════════

def test_single_pass_records_exactly_one_llm_call():
    built = _run(_spec(two_pass=False))
    assert len(built.llm_calls) == 1, "单遍式是**一次**调用"
    one = built.llm_calls[0]
    assert one["mode"] == "single"
    assert one["ok"] is True and one["error"] == ""
    # 单遍式的 payload 含**全部**叙述章 ⇒ 记的章节也是全部（这是给审计看的，不是给模型看的）
    assert one["sections"] == ["总览", "结论"]
    assert one["prompt_chars"] > 0 and one["out_chars"] > 0
    assert one["elapsed_ms"] >= 0


def test_two_pass_records_one_call_per_section():
    built = _run(_spec(two_pass=True))
    # 数据章 1 次 + 综合章 1 次（S3 的 ① 口径）
    assert len(built.llm_calls) == 2, [c["sections"] for c in built.llm_calls]
    assert all(c["mode"] == "two_pass" for c in built.llm_calls)
    assert [c["sections"] for c in built.llm_calls] == [["总览"], ["结论"]], (
        "两遍式每一遍**只看自己那一章** —— 记错章节，审计的人会以为模型跨章看了数")


def test_a_failed_narrative_call_is_recorded_as_not_ok():
    """超时/解析失败也是"一次调用"，⛔ 不能因为失败就从记录里消失。"""
    async def _boom(payload):
        raise RuntimeError("模型挂了")

    built = asyncio.run(build_report(_spec(), fetch_metric=_fetch,
                                     narrative=_boom, period="第1期"))
    assert len(built.llm_calls) == 1
    assert built.llm_calls[0]["ok"] is False
    assert "模型挂了" in built.llm_calls[0]["error"]


def test_spec_snapshot_is_the_effective_one():
    built = _run(_spec(two_pass=True))
    snap = built.spec_snapshot
    assert snap["id"] == "t_audit"
    assert snap["enable_two_pass_narrative"] is True
    assert [s["heading"] for s in snap["sections"]] == ["总览", "结论"]
    assert snap["sections"][0]["slots"] == ["总量"]
    assert snap["sections"][1]["narrative_hint"] == "写结论"


# ══════════════════════════════════════════════════════════
#  ② 落库 + 回读（三块各自成块、各自能坏）
# ══════════════════════════════════════════════════════════

def test_record_run_and_get_run_roundtrip():
    from octoever.report.store import get_run, record_run

    run_id = record_run(
        tenant_id=TENANT, report_id="t_audit", report_version="1.0.0",
        trigger="schedule", status="partial", title="审计（第1期）",
        username="tester", sections=[{"label": "总量", "ok": True}], period="第1期",
        gaps=["结论：未绑定指标"], warnings=["总览：数字 999 不在表里"],
        llm_calls=[{"mode": "single", "sections": ["总览"], "prompt_chars": 10,
                    "out_chars": 4, "elapsed_ms": 3, "ok": True, "error": ""}],
        spec_snapshot={"id": "t_audit", "version": "1.0.0"},
    )
    assert run_id

    got = get_run(TENANT, run_id)
    assert got["gaps"] == ["结论：未绑定指标"]
    assert got["warnings"] == ["总览：数字 999 不在表里"]
    assert got["llm_calls"][0]["mode"] == "single"
    assert got["spec_snapshot"]["id"] == "t_audit"
    assert got["period_label"] == "第1期" and got["period_text"]


def test_old_rows_say_so_instead_of_looking_clean():
    """🔴 这一列在**旧记录上是 NULL** —— 必须回「当初没有记录」，⛔ 不是「0 条」。"""
    from octoever.models.base import get_meta_session
    from octoever.models.report import ReportRun
    from octoever.report.store import get_run

    session = get_meta_session()
    try:
        session.add(ReportRun(id="old_run_1", tenant_id=TENANT, report_id="t_audit",
                              report_version="1.0.0", trigger="chat", status="ok",
                              title="老报告", username="tester"))
        session.commit()
    finally:
        session.close()

    got = get_run(TENANT, "old_run_1")
    assert got["gaps"] == [] and got["llm_calls"] == [] and got["spec_snapshot"] == {}
    assert "没有保存" in got["alerts_error"], got["alerts_error"]
    assert "没有保存" in got["llm_calls_error"], got["llm_calls_error"]
    assert got["alerts_truncated"] is False


def test_list_runs_says_how_many_gaps_without_inventing_zero():
    """🆕 批 C：运行记录列表的「缺口」列 —— **三态**，⛔ 别把"不知道"画成 0。

    `0` = 这次一个缺口都没有；非 0 = 有几个槽位缺数据；`None` = 不知道
    （旧记录 / 这次没采 / 记录读不出来）。合成一个 0，用户会读成"这条没问题"。

    变异：把 `_gap_count_of` 开头的 `if raw is None: return None, "这一版之前跑的"`
    改成 `if raw is None: return 0, ""` ⇒ 这条用例当场红。
    """
    from octoever.models.base import get_meta_session
    from octoever.models.report import ReportRun
    from octoever.report.store import list_runs, record_run

    record_run(
        tenant_id=TENANT, report_id="t_audit", report_version="1.0.0",
        trigger="schedule", status="partial", title="批C有缺口", username="tester",
        sections=[{"label": "总量", "ok": True}], period="第1期",
        gaps=["结论：未绑定指标", "总览：取数失败"], warnings=[],
    )
    record_run(
        tenant_id=TENANT, report_id="t_audit", report_version="1.0.0",
        trigger="chat", status="ok", title="批C没缺口", username="tester",
        sections=[{"label": "总量", "ok": True}], period="第1期",
        gaps=[], warnings=[],
    )
    session = get_meta_session()
    try:
        session.add(ReportRun(id="old_run_gap_c", tenant_id=TENANT, report_id="t_audit",
                              report_version="1.0.0", trigger="chat", status="ok",
                              title="批C老记录", username="tester"))
        session.commit()
    finally:
        session.close()

    rows = {r["title"]: r for r in list_runs(TENANT, limit=50)}
    assert rows["批C有缺口"]["gap_count"] == 2
    assert rows["批C有缺口"]["gap_note"] == ""
    assert rows["批C没缺口"]["gap_count"] == 0
    assert rows["批C没缺口"]["gap_note"] == ""
    assert rows["批C老记录"]["gap_count"] is None, "旧记录的缺口数必须**不知道**，⛔ 不是 0"
    assert rows["批C老记录"]["gap_note"], "读不出来时必须给一句话原因，⛔ 只留一个空串"


def test_a_broken_audit_column_does_not_take_the_others_down():
    from octoever.models.base import get_meta_session
    from octoever.models.report import ReportRun
    from octoever.report.store import get_run

    session = get_meta_session()
    try:
        session.add(ReportRun(id="broken_run_1", tenant_id=TENANT, report_id="t_audit",
                              report_version="1.0.0", trigger="chat", status="ok",
                              title="坏记录", username="tester",
                              llm_calls_json="{不是 JSON",
                              gaps_json='{"gaps": ["真的缺"], "warnings": []}'))
        session.commit()
    finally:
        session.close()

    got = get_run(TENANT, "broken_run_1")
    assert "无法解析" in got["llm_calls_error"]
    assert got["gaps"] == ["真的缺"], "一块坏了⛔ 不许连累另一块"


# ══════════════════════════════════════════════════════════
#  ③ 两遍式开关能经覆盖下发
# ══════════════════════════════════════════════════════════

def test_override_can_turn_two_pass_on_and_off():
    base = _spec(two_pass=False)
    on = apply_override(base, {"sections": [{"heading": "总览", "slots": ["总量"]}],
                               "enable_two_pass_narrative": True})
    assert on.enable_two_pass_narrative is True

    base_on = _spec(two_pass=True)
    off = apply_override(base_on, {"sections": [{"heading": "总览", "slots": ["总量"]}],
                                   "enable_two_pass_narrative": False})
    assert off.enable_two_pass_narrative is False


def test_override_inherits_the_switch_when_not_given():
    base = _spec(two_pass=True)
    out = apply_override(base, {"sections": [{"heading": "总览", "slots": ["总量"]}]})
    assert out.enable_two_pass_narrative is True, (
        "没给就继承模板 —— 漏带它 ⇒ 改过章节的计划静默退回单遍式，而屏幕写「跟随模板」")


def test_a_non_boolean_switch_is_rejected():
    """`"false"` / `0` 都会被 `bool()` 判成 True ⇒ 存量模板悄悄切成两遍式。"""
    for bad in ("false", 0, "0", 1, None):
        with pytest.raises(SpecOverrideError, match="必须是布尔值"):
            apply_override(_spec(), {"sections": [{"heading": "总览", "slots": ["总量"]}],
                                     "enable_two_pass_narrative": bad})


# ══════════════════════════════════════════════════════════
#  ④ 模板对象下发开关 + 开定时拦未确认指标（HTTP）
# ══════════════════════════════════════════════════════════

def _users():
    from octoever.auth.user_store import UserStore

    store = UserStore()
    for name, role in (("aud_analyst", "analyst"), ("aud_admin", "admin")):
        if store.get(name) is None:
            store.create(name, "Report@12345", TENANT, role=role)


def _client(user: str = "aud_admin", role: str = "admin"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.main import app

    return TestClient(
        app, headers={"Authorization": f"Bearer {create_token(user, TENANT, role)}"})


@pytest.fixture
def _api(monkeypatch):
    import octoever.config as _config

    _config.settings.jwt_secret = "test-secret-for-reports-api-0123456789"
    _users()
    import octoever.utils.tenant_features as tf

    monkeypatch.setattr(tf, "get_features",
                        lambda _tid: {"agent": True, "nl2sql": True})
    yield
    _config.settings.jwt_secret = ""


def test_template_payload_carries_the_switch(_api):
    items = {t["id"]: t for t in _client().get("/api/v1/reports/templates").json()["templates"]}
    # ⚠️ 判据是**值是真的布尔**，不是"键在不在"：`None` 也能让 `in` 判真，
    # 而界面上 `null` 会被当成"关" —— 那正是"我什么都没改，输出却变了"。
    assert all(isinstance(t.get("enable_two_pass_narrative"), bool)
               for t in items.values()), (
        "界面要把开关拨到模板现状，⛔ 不许让前端猜默认值")


def test_enabling_a_plan_with_unconfirmed_metrics_is_refused(_api):
    r = _client().post("/api/v1/reports/plans", json={
        "report_id": "data_overview",
        "name": "带未确认指标的计划",
        "cron": "0 8 * * 1",
        "enabled": True,
        "bindings": {"总览.核心指标": "这条指标并不存在"},
    })
    assert r.status_code == 400, r.text
    assert "这条指标并不存在" in r.json()["detail"]
    assert "还没确认" in r.json()["detail"]


def test_a_draft_plan_may_still_hold_unconfirmed_metrics(_api):
    """先存草稿、后补指标是正常的工作流 —— 拦掉它等于逼人一次填完。"""
    r = _client().post("/api/v1/reports/plans", json={
        "report_id": "data_overview",
        "name": "草稿计划",
        "cron": "0 8 * * 1",
        "enabled": False,
        "bindings": {"总览.核心指标": "还没建的指标"},
    })
    assert r.status_code == 200, r.text
    assert r.json()["unresolved_bindings"] == ["还没建的指标"]


# ══════════════════════════════════════════════════════════
#  ⑤ 迁移与模型一致（两条腿同构）
# ══════════════════════════════════════════════════════════

def test_migration_matches_the_model_and_chains_onto_the_previous_head():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from octoever.models.report import ReportRun

    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    script = ScriptDirectory.from_config(cfg)

    rev = script.get_revision("f4b7c9d1e3a5")
    assert rev.down_revision == "a9c1e3f5b7d2"
    heads = script.get_heads()
    assert len(heads) == 1, f"分叉了：{heads}"
    chain = {r.revision for r in script.iterate_revisions(heads[0], "base")}
    assert "f4b7c9d1e3a5" in chain, f"这条不在主线上：{sorted(chain)}"

    cols = {c.name for c in ReportRun.__table__.columns}
    assert {"gaps_json", "llm_calls_json", "spec_snapshot_json"} <= cols


def _migrate_at(tmp_dir, direction: str, *, create_table: bool) -> str:
    """在**只有这一条**迁移要跑的空库上真跑一次（`alembic/env.py` 会无条件覆盖 URL ⇒
    必须先用 `alembic_version` 把库钉在 `a9c1e3f5b7d2`）。"""
    from pathlib import Path

    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config

    root = Path(__file__).resolve().parent.parent
    url = f"sqlite:///{Path(tmp_dir) / 'meta.db'}"
    eng = sa.create_engine(url)
    try:
        if not sa.inspect(eng).has_table("alembic_version"):  # 降级那一趟库已经在了
            with eng.begin() as conn:
                conn.execute(sa.text(
                    "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
                conn.execute(sa.text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                             {"v": "a9c1e3f5b7d2"})
                if create_table:
                    conn.execute(sa.text(
                        "CREATE TABLE report_runs (id VARCHAR(64) PRIMARY KEY, "
                        "tenant_id VARCHAR(64) NOT NULL, status VARCHAR(16) NOT NULL)"))
    finally:
        eng.dispose()

    from octoever.config import settings

    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        if direction == "up":
            command.upgrade(cfg, "f4b7c9d1e3a5")
        else:
            command.downgrade(cfg, "a9c1e3f5b7d2")
    finally:
        settings.meta_database_url = old
    return url


def _cols(url: str, table: str) -> set:
    import sqlalchemy as sa

    eng = sa.create_engine(url)
    try:
        return {c["name"] for c in sa.inspect(eng).get_columns(table)}
    finally:
        eng.dispose()


def test_the_migration_actually_adds_the_three_columns():
    """🔴 判据是**列真的出现了** —— 光看脚本元数据（上面那条）在早退分支下也会绿：
    `report_runs` 不在时迁移直接 `return`，一切照常、列永远没有。"""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        url = _migrate_at(tmp, "up", create_table=True)
        assert {"gaps_json", "llm_calls_json", "spec_snapshot_json"} <= _cols(url, "report_runs")
        _migrate_at(tmp, "down", create_table=True)
        assert not ({"gaps_json", "llm_calls_json", "spec_snapshot_json"}
                    & _cols(url, "report_runs")), "降级要真把列去掉（⛔ 只写不删）"


def test_the_migration_is_a_no_opus_when_the_table_is_absent():
    """服务器是 create_all 模式：`report_runs` 还没建时迁移**不许炸**（建表会带上新列）。"""
    import tempfile

    import sqlalchemy as sa

    with tempfile.TemporaryDirectory() as tmp:
        url = _migrate_at(tmp, "up", create_table=False)
        eng = sa.create_engine(url)
        try:
            tables = set(sa.inspect(eng).get_table_names())
        finally:
            eng.dispose()
        assert "report_runs" not in tables


MUTATIONS = [
    ("A-1 开关接受任意真值（`\"false\"` 被当成 True ⇒ 存量模板悄悄变两遍式）",
     "src/octoever/report/spec.py",
     '''        if not isinstance(raw_flag, bool):
            raise SpecOverrideError("两遍式叙述开关必须是布尔值（true / false）")''',
     '''        if False:
            raise SpecOverrideError("两遍式叙述开关必须是布尔值（true / false）")''',
     "tests/test_report_audit_batch_a.py::test_a_non_boolean_switch_is_rejected"),

    ("A-2 覆盖里的开关被忽略（界面拨了等于没拨）",
     "src/octoever/report/spec.py",
     "        two_pass = raw_flag",
     "        two_pass = base.enable_two_pass_narrative",
     "tests/test_report_audit_batch_a.py::test_override_can_turn_two_pass_on_and_off"),

    ("A-3 叙述注入口不再包审计（LLM 调用记录恒空）",
     "src/octoever/report/builder.py",
     "        narrative = _audited_narrative(narrative, llm_calls, two_pass=two_pass)",
     "        pass",
     "tests/test_report_audit_batch_a.py::test_single_pass_records_exactly_one_llm_call"),

    ("A-4 `NULL` 当成「采了、空」（旧记录看起来干净，用户会读成「这次没问题」）",
     "src/octoever/report/store.py",
     '''        return None, False, f"本次运行没有保存{what}（早于审计落库的那一版）"''',
     '''        return None, False, ""''',
     "tests/test_report_audit_batch_a.py::test_old_rows_say_so_instead_of_looking_clean"),

    ("A-5 开定时不再拦未确认指标（每期白跑、每期写「缺数据」）",
     "src/octoever/api/routes_reports.py",
     '''    if req.enabled and unresolved:
        raise HTTPException(status_code=400, detail=_unconfirmed_msg(unresolved))''',
     '''    if False:
        raise HTTPException(status_code=400, detail=_unconfirmed_msg(unresolved))''',
     "tests/test_report_audit_batch_a.py::test_enabling_a_plan_with_unconfirmed_metrics_is_refused"),

    ("A-6 模板对象不再下发开关（界面只能猜默认值）",
     "src/octoever/api/routes_reports.py",
     '        "enable_two_pass_narrative": bool(spec.enable_two_pass_narrative),',
     '        "enable_two_pass_narrative": None,',
     "tests/test_report_audit_batch_a.py::test_template_payload_carries_the_switch"),
]
