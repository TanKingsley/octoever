"""报告向导（批 4）：问卷选项 + 候选指标 + **每条当场跑**。

## 本文件守的不变式

1. 🔴 **候选的 SQL 由 `build_metric_sql` 生成**（与真跑同一份实现）——
   变异：向导里另写一句 `SELECT ...` ⇒ 那条"SQL 形状"断言变红。
2. 🔴 **每条候选都真的执行了一次**（执行次数 == 候选数）——
   变异：只跑第一条 / 懒执行 ⇒ 次数断言变红。
3. 🔴 **跑不通的那条如实带 `reason`**，⛔ 不静默跳过、⛔ 不画成 0。
4. 🔴 **schema 草案的列名逐字来自内省结果**：主键 / 编号 / 电话这类**不提议求和**
   （加起来的数没有意义，还会把金额列挤出候选）。
5. 🔴 **业务对象按列级权限裁过**（`filter_tables`）：看不到的表⛔ 出现在选项里。
6. 🔴 **语义库优先**：命中关键词的已发布指标排在 schema 草案之前，且带 `metric_id`。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.db.connector import TableInfo
from octoever.main import app

JWT_SECRET = "test-secret-for-report-wizard-0123456789"
TENANT = "default"


# ── schema 替身 ──────────────────────────────────────────────

def _case_table() -> TableInfo:
    return TableInfo(
        name="case_info",
        columns=[
            {"name": "id", "type": "INTEGER", "nullable": False, "primary_key": True, "comment": "主键"},
            {"name": "police_unit", "type": "VARCHAR(64)", "nullable": True, "primary_key": False, "comment": "派出所"},
            {"name": "happen_time", "type": "DATETIME", "nullable": True, "primary_key": False, "comment": "发生时间"},
            {"name": "total_loss_money", "type": "DECIMAL(12,2)", "nullable": True, "primary_key": False, "comment": "损失金额"},
            {"name": "victim_phone", "type": "VARCHAR(20)", "nullable": True, "primary_key": False, "comment": "受害人电话"},
            {"name": "case_no", "type": "VARCHAR(32)", "nullable": True, "primary_key": False, "comment": "案件编号"},
        ],
        foreign_keys=[], comment="案件基本信息",
    )


def _other_table() -> TableInfo:
    return TableInfo(name="secret_table", columns=[{"name": "id", "type": "INTEGER"}],
                     foreign_keys=[], comment="不该出现在选项里")


class _Validator:
    def validate_syntax(self, sql):
        class _V:
            is_valid = True
            errors: list[str] = []
        return _V()


class _Result:
    def __init__(self, *, success: bool = True, error: str | None = None):
        self.success = success
        self.error = error
        self.columns = ["metric_value"] if success else []
        self.rows = [[109]] if success else []
        self.row_count = 1 if success else 0
        self.truncated = False


class _Executor:
    def __init__(self, *, success: bool = True, error: str | None = None):
        self.sqls: list[str] = []
        self._success = success
        self._error = error

    async def execute_async(self, sql, **_kw):
        self.sqls.append(sql)
        return _Result(success=self._success, error=self._error)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    """schema 替身 + 执行器替身 + 干净的语义库缓存。"""
    import octoever.api.deps as deps
    import octoever.utils.curated_exec as ce
    import octoever.utils.tenant_features as tf

    tables = [_case_table(), _other_table()]
    monkeypatch.setattr(deps, "get_connector", lambda *a, **k: _Conn(tables))
    monkeypatch.setattr(tf, "get_features",
                        lambda _tid: {"agent": True, "nl2sql": True})
    monkeypatch.setattr(ce, "get_validator", lambda: _Validator())
    monkeypatch.setattr(ce, "get_executor", lambda *a, **k: _Executor())
    yield
    # 🔴 语义库是**进程级缓存**，不清的话上一条用例种的指标会在下一条里生效。
    from octoever.semantic.store import _stores
    _stores.clear()


class _Conn:
    def __init__(self, tables):
        self._tables = tables

    def get_all_tables_info(self, use_cache: bool = True):
        return list(self._tables)


def _client(role: str = "analyst") -> TestClient:
    import octoever.config as _config
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore

    _config.settings.jwt_secret = JWT_SECRET
    user = f"wz_{role}"
    if UserStore().get(user) is None:
        UserStore().create(user, "Wizard@12345", TENANT, role=role)
    return TestClient(app, headers={
        "Authorization": f"Bearer {create_token(user, TENANT, role)}"})


def _seed_metric(**kw):
    from octoever.semantic.store import Metric, get_semantic_store

    store = get_semantic_store(TENANT)
    store.ensure_loaded()
    base = dict(id="m_cases", name="案件数", expr="COUNT(*)", default_table="case_info",
                definition="案件基本信息表里的记录条数", published=True,
                group_columns=["police_unit"], time_column="happen_time",
                category="案件")
    base.update(kw)
    store.metrics.append(Metric(**base))


# ══════════════════════════════════════════════════════════
#  问卷选项
# ══════════════════════════════════════════════════════════

def test_options_list_visible_objects_and_the_same_grain_set():
    from octoever.utils.metric_dimensions import DIM_GRANULARITIES

    body = _client().get("/api/v1/reports/wizard/options").json()
    names = [o["name"] for o in body["objects"]]
    assert names == ["case_info", "secret_table"]
    assert body["grains"] == list(DIM_GRANULARITIES), "粒度集合必须与执行器同一份"


def test_options_go_through_the_column_acl_trimming(monkeypatch):
    """🔴 整表不可见 ⇒ **选项里没有它**（⛔ 不是"有但点不了"）。"""
    import octoever.utils.column_acl as acl

    _ = acl  # 仅用于说明这里是**列级权限**那一层
    monkeypatch.setattr(acl, "filter_tables",
                        lambda ts, **kw: [(t, []) for t in ts if t.name != "secret_table"])
    body = _client().get("/api/v1/reports/wizard/options").json()
    assert [o["name"] for o in body["objects"]] == ["case_info"]


def test_columns_marks_numeric_ones_and_404s_on_unknown_tables():
    client = _client()
    body = client.get("/api/v1/reports/wizard/columns?object=case_info").json()
    flags = {c["name"]: c["numeric"] for c in body["columns"]}
    assert flags["total_loss_money"] is True
    assert flags["police_unit"] is False
    assert client.get("/api/v1/reports/wizard/columns?object=nope").status_code == 404


# ══════════════════════════════════════════════════════════
#  schema 草案
# ══════════════════════════════════════════════════════════

def test_schema_candidates_land_on_real_columns_and_never_on_ids_or_phones():
    body = _client().post("/api/v1/reports/wizard/candidates",
                          json={"object": "case_info"}).json()
    names = [c["name"] for c in body["candidates"]]
    exprs = [c["expr"] for c in body["candidates"]]
    assert "COUNT(*)" in exprs
    assert "SUM(total_loss_money)" in exprs and "AVG(total_loss_money)" in exprs
    # 🔴 主键 / 编号 / 电话⛔ 提议求和
    assert not any("id" == (e.split("(")[1].rstrip(")")) for e in exprs if "(" in e)
    assert not any("victim_phone" in e or "case_no" in e for e in exprs)
    assert all(n.startswith("case_info") for n in names)


def test_every_candidate_is_actually_run_once(monkeypatch):
    """🔴 每条都跑了一次；只跑第一条 / 懒执行 ⇒ 这里变红。"""
    import octoever.utils.curated_exec as ce

    runs: list[str] = []

    class _Counting(_Executor):
        async def execute_async(self, sql, **_kw):
            runs.append(sql)
            return _Result()

    monkeypatch.setattr(ce, "get_executor", lambda *a, **k: _Counting())
    body = _client().post("/api/v1/reports/wizard/candidates",
                          json={"object": "case_info"}).json()
    assert len(runs) == len(body["candidates"])
    assert body["ok_count"] == len(body["candidates"])


def test_the_preview_sql_is_the_metric_executor_sql():
    """🔴 试跑 SQL 必须与真跑**同一份实现**：带 `AS metric_value`、带 `LIMIT 20`。"""
    body = _client().post("/api/v1/reports/wizard/candidates",
                          json={"object": "case_info"}).json()
    count = next(c for c in body["candidates"] if c["expr"] == "COUNT(*)")
    assert count["preview"]["sql"] == \
        "SELECT COUNT(*) AS metric_value FROM case_info LIMIT 20"
    assert count["preview"]["ok"] is True
    assert count["preview"]["columns"] == ["metric_value"]


def test_group_and_time_grain_reach_the_sql():
    body = _client().post("/api/v1/reports/wizard/candidates", json={
        "object": "case_info", "group_column": "police_unit",
        "time_column": "happen_time", "grain": "@month"}).json()
    cand = next(c for c in body["candidates"] if c["expr"] == "COUNT(*)")
    assert cand["dimensions"] == ["police_unit", "happen_time@month"]
    sql = cand["preview"]["sql"]
    assert "police_unit" in sql
    assert "DATE_FORMAT(happen_time, '%Y-%m') AS 月份" in sql
    assert "GROUP BY" in sql


def test_a_column_that_is_not_in_the_table_is_ignored_with_a_reason():
    body = _client().post("/api/v1/reports/wizard/candidates", json={
        "object": "case_info", "group_column": "no_such_column"}).json()
    cand = next(c for c in body["candidates"] if c["expr"] == "COUNT(*)")
    assert cand["dimensions"] == []
    assert any("no_such_column" in n for n in body["notes"]), "忽略要说出名字，⛔ 静默"


def test_an_invisible_object_is_named_as_invisible_not_missing(monkeypatch):
    """🔴「看不到」与「不存在」是两句话：前者是权限，后者是数据。"""
    import octoever.utils.column_acl as acl

    monkeypatch.setattr(acl, "filter_tables",
                        lambda ts, **kw: [(t, []) for t in ts if t.name != "case_info"])
    body = _client().post("/api/v1/reports/wizard/candidates",
                          json={"object": "case_info"}).json()
    assert any("不可见" in n for n in body["notes"])
    assert not any("不存在" in n for n in body["notes"])


def test_a_failing_candidate_says_so_instead_of_showing_a_zero(monkeypatch):
    import octoever.utils.curated_exec as ce

    monkeypatch.setattr(ce, "get_executor",
                        lambda *a, **k: _Executor(success=False, error="表被锁住了"))
    body = _client().post("/api/v1/reports/wizard/candidates",
                          json={"object": "case_info"}).json()
    assert body["ok_count"] == 0
    first = body["candidates"][0]
    assert first["preview"]["ok"] is False
    assert "表被锁住了" in first["preview"]["reason"]
    assert first["preview"]["rows"] == []
    assert any("一条都没跑通" in n for n in body["notes"])


# ══════════════════════════════════════════════════════════
#  语义库优先
# ══════════════════════════════════════════════════════════

def test_a_library_metric_that_matches_comes_first_and_carries_its_id():
    _seed_metric()
    body = _client().post("/api/v1/reports/wizard/candidates",
                          json={"object": "case_info", "focus": "案件"}).json()
    first = body["candidates"][0]
    assert first["source"] == "library"
    assert first["metric_id"] == "m_cases"
    assert first["name"] == "案件数"
    assert first["preview"]["ok"] is True


def test_unpublished_metrics_are_not_offered():
    _seed_metric(id="m_draft", name="草稿案件数", published=False)
    body = _client().post("/api/v1/reports/wizard/candidates",
                          json={"object": "case_info", "focus": "草稿"}).json()
    assert all(c["metric_id"] != "m_draft" for c in body["candidates"])


def test_role_invisible_metrics_are_not_offered():
    _seed_metric(id="m_admin_only", name="管理员案件数", visible_roles=["admin"])
    body = _client("analyst").post("/api/v1/reports/wizard/candidates",
                                   json={"object": "case_info", "focus": "管理员"}).json()
    assert all(c["metric_id"] != "m_admin_only" for c in body["candidates"])


def test_candidates_are_capped_and_the_audience_only_suggests_a_tone():
    body = _client().post("/api/v1/reports/wizard/candidates", json={
        "object": "case_info", "audience": "局领导（三句话看完）"}).json()
    from octoever.report.wizard import MAX_CANDIDATES

    assert len(body["candidates"]) <= MAX_CANDIDATES
    assert body["suggested_tone"] == "局领导（三句话看完）"
    assert body["total"] == len(body["candidates"])


# ══════════════════════════════════════════════════════════
#  批 5：确认 → 落库 → 结构与绑定一次写全
# ══════════════════════════════════════════════════════════

def _confirm(items, template_id="data_overview", client=None):
    return (client or _client()).post("/api/v1/reports/wizard/confirm",
                                      json={"template_id": template_id, "items": items})


def test_confirm_creates_metrics_and_returns_structure_and_bindings():
    """草案 → 指标（带分组标记）+ 结构 + 绑定，一次返回。"""
    from octoever.semantic.store import get_semantic_store

    body = _confirm([
        {"name": "案件数", "expr": "COUNT(*)", "default_table": "case_info",
         "dimensions": ["police_unit"], "chart": {"auto": True, "type": "bar"}},
        {"name": "损失金额", "expr": "SUM(total_loss_money)", "default_table": "case_info"},
    ]).json()

    assert [m["created"] for m in body["metrics"]] == [True, True]
    ids = [m["id"] for m in body["metrics"]]

    store = get_semantic_store(TENANT)
    store.ensure_loaded()
    made = {m.name: m for m in store.metrics}
    assert made["案件数"].category == "报告向导", "来源标记落在 category（指标字典按它分组）"
    assert made["案件数"].group_columns == ["police_unit"], "粒度不进指标（@month 是槽位那一层）"
    assert made["损失金额"].expr == "SUM(total_loss_money)"

    # 第一条进总览，其余各占分项一个槽位；绑定键 = 章节.槽位
    assert body["bindings"] == {"总览.核心指标": ids[0], "分项.损失金额": ids[1]}
    heads = [s["heading"] for s in body["sections"]]
    assert heads == ["总览", "分项", "结论"]


def test_confirm_writes_slot_attributes_so_the_chart_can_be_drawn():
    """🔴 维度与图必须写进 `spec_override` 的槽位对象 —— 只给 label 的话，
    `apply_override` 给的是"干净槽位"，图永远出不来（设计稿 §1 的真瓶颈）。"""
    from octoever.report import spec as sp

    body = _confirm([
        {"name": "案件数", "expr": "COUNT(*)", "default_table": "case_info"},
        {"name": "按单位损失", "expr": "SUM(total_loss_money)", "default_table": "case_info",
         "dimensions": ["police_unit"], "chart": {"auto": True, "type": "bar"}},
    ]).json()

    sec = {s["heading"]: s for s in body["spec_override"]["sections"]}
    slot = sec["分项"]["slots"][0]
    assert isinstance(slot, dict), "带图的槽位必须写成对象，⛔ 不能只是一串 label"
    assert slot["dimensions"] == ["police_unit"]
    assert slot["chart"]["type"] == "bar"

    # 运行时同一个解析函数：属性要活下来，narrative 要按同名章节继承
    resolved = sp.apply_override(sp.REPORTS["data_overview"], body["spec_override"])
    by_head = {s.heading: s for s in resolved.sections}
    assert by_head["分项"].metrics[0].dimensions == ("police_unit",)
    assert by_head["结论"].narrative is True, "纯叙述章不写 narrative 键 ⇒ 必须继承成 True"


def test_confirm_does_not_overwrite_an_existing_metric_and_says_so():
    """同名 ⇒ 用库里那份，**且把这件事说出来**（否则用户以为新口径生效了）。"""
    from octoever.semantic.store import get_semantic_store

    _seed_metric(id="m_cases", name="案件数", expr="COUNT(*)")
    body = _confirm([{"name": "案件数", "expr": "SUM(total_loss_money)",
                      "default_table": "case_info"}]).json()

    assert body["metrics"][0]["created"] is False
    assert body["metrics"][0]["id"] == "m_cases"
    store = get_semantic_store(TENANT)
    store.ensure_loaded()
    assert [m.name for m in store.metrics].count("案件数") == 1, "⛔ 不许建出第二条同名指标"
    assert next(m for m in store.metrics if m.id == "m_cases").expr == "COUNT(*)", \
        "旧口径⛔ 不许被草案覆盖"
    assert any("没有写入" in n for n in body["notes"])


def test_confirm_rejects_an_expression_that_references_an_unknown_column():
    """v1 只认单表列名：编出来的列名必须**当场 400**（⛔ 别写进库里等它跑不动）。"""
    r = _confirm([{"name": "假指标", "expr": "SUM(不存在的列)",
                   "default_table": "case_info"}])
    assert r.status_code == 400
    assert "不存在的列" in r.json()["detail"]


def test_confirm_rejects_a_metric_id_the_role_cannot_see():
    from octoever.semantic.store import Metric, get_semantic_store

    store = get_semantic_store(TENANT)
    store.ensure_loaded()
    store.metrics.append(Metric(id="m_admin_only", name="内部口径", expr="COUNT(*)",
                                default_table="case_info", visible_roles=["admin"]))
    r = _confirm([{"metric_id": "m_admin_only"}])
    assert r.status_code == 400
    assert "看不到" in r.json()["detail"], "跳过了全部 ⇒ 必须把原因带回来"


def test_confirm_caps_items_and_rejects_unknown_templates():
    many = [{"name": f"指标{i}", "expr": "COUNT(*)", "default_table": "case_info"}
            for i in range(9)]
    assert _confirm(many).status_code == 400
    assert _confirm([{"name": "x", "expr": "COUNT(*)", "default_table": "case_info"}],
                    template_id="nope").status_code == 400


def test_confirm_counts_a_metric_only_once_even_if_selected_twice():
    """同一个指标确认两次 ⇒ 一个槽位（否则 `apply_override` 报"槽位名重复"）。"""
    body = _confirm([
        {"name": "案件数", "expr": "COUNT(*)", "default_table": "case_info"},
        {"name": "案件数", "expr": "COUNT(*)", "default_table": "case_info"},
    ]).json()
    assert len(body["metrics"]) == 1
    assert len(body["bindings"]) == 1
    assert any("只算一次" in n for n in body["notes"])


def test_confirm_gives_a_grouped_slot_an_auto_chart_when_none_is_sent():
    """有维度但没给图配置 ⇒ 补 `{"auto": True}`（图型交给运行时按数据形状挑）。

    🔴 新槽位名在基础模板里**没有同名项可继承** ⇒ 不补的话这条永远不出图，
    而保存与生成都不报错（用户只会问"我的报告为什么没有图"）。"""
    body = _confirm([
        {"name": "案件数", "expr": "COUNT(*)", "default_table": "case_info"},
        {"name": "按单位案件数", "expr": "COUNT(*)", "default_table": "case_info",
         "dimensions": ["police_unit"]},
    ]).json()
    slot = {s["heading"]: s for s in body["spec_override"]["sections"]}["分项"]["slots"][0]
    # ⚠️ `additive` 是「按数据形状挑图型」的提示（COUNT/SUM 口径）——它必须一起存，
    # 否则运行时看到的只有 False/False，永远落柱状（预览与报告会不是同一张）。
    assert slot["chart"] == {"auto": True, "additive": True}
    assert slot["dimensions"] == ["police_unit"]


def test_confirm_stores_time_axis_so_the_runtime_kind_matches_the_preview():
    """时间列做分组 ⇒ 存 `time_axis`；运行时才会与预览一样挑折线。"""
    body = _confirm([
        {"name": "案件数", "expr": "COUNT(*)", "default_table": "case_info"},
        {"name": "按月案件数", "expr": "COUNT(*)", "default_table": "case_info",
         "time_column": "happen_time",
         "dimensions": ["happen_time@month"]},
    ]).json()
    slot = {s["heading"]: s for s in body["spec_override"]["sections"]}["分项"]["slots"][0]
    assert slot["chart"] == {"auto": True, "time_axis": True, "additive": True}


def test_confirm_keeps_the_chart_kind_picked_in_the_preview():
    """🆕 预览里选的图型要随确认落库（否则"看着能选、生成出来还是柱状"）。"""
    body = _confirm([
        {"name": "案件数", "expr": "COUNT(*)", "default_table": "case_info"},
        {"name": "按单位案件数", "expr": "COUNT(*)", "default_table": "case_info",
         "dimensions": ["police_unit"], "chart": {"auto": True, "type": "pie"}},
    ]).json()
    slot = {s["heading"]: s for s in body["spec_override"]["sections"]}["分项"]["slots"][0]
    assert slot["chart"] == {"auto": True, "type": "pie"}


def test_confirm_adds_auto_to_a_bare_type_so_the_axis_can_be_derived():
    """🔴 只给 `type` 不给 `auto` ⇒ 运行时不会走 `derive_spec`，图静默画不出来。"""
    body = _confirm([
        {"name": "案件数", "expr": "COUNT(*)", "default_table": "case_info"},
        {"name": "按单位案件数", "expr": "COUNT(*)", "default_table": "case_info",
         "dimensions": ["police_unit"], "chart": {"type": "line"}},
    ]).json()
    slot = {s["heading"]: s for s in body["spec_override"]["sections"]}["分项"]["slots"][0]
    assert slot["chart"] == {"auto": True, "type": "line"}


def test_confirm_rejects_an_unknown_chart_kind():
    """图型写错当场 400 —— ⛔ 别等渲染期静默降级成柱状（保存与生成都不报错）。"""
    r = _confirm([
        {"name": "案件数", "expr": "COUNT(*)", "default_table": "case_info"},
        {"name": "按单位案件数", "expr": "COUNT(*)", "default_table": "case_info",
         "dimensions": ["police_unit"], "chart": {"auto": True, "type": "radar"}},
    ])
    assert r.status_code == 400
    assert "不支持的图表类型" in r.json()["detail"]


def test_confirm_drops_chart_config_without_a_dimension():
    from octoever.report.wizard import _clean_chart

    assert _clean_chart({"auto": True, "type": "pie"}, []) == {}


def test_preview_default_kind_follows_the_data_shape():
    """预览打开时默认那一档必须与运行时的 `pick_kind` 同一结果（⛔ 写死 bar）。"""
    from octoever.report.wizard import _chart_preview

    timed = _chart_preview(
        {"auto": True},
        {"columns": ["month", "cases"],
         "rows": [["2026-01", 1], ["2026-02", 2], ["2026-03", 3]]},
        time_axis=True, additive=True)
    assert timed["default_kind"] == "line"
    # 🆕 2026-11-05：推荐标记要有出处与理由 —— 界面只对「按数据形状挑的」说「推荐」。
    assert timed["default_from"] == "pick"
    assert "折线" in timed["default_reason"]

    share = _chart_preview(
        {"auto": True},
        {"columns": ["unit", "cases"],
         "rows": [["A", 3], ["B", 2], ["C", 1]]},
        additive=True)
    assert share["default_kind"] == "pie"
    assert share["default_from"] == "pick"
    assert "饼图" in share["default_reason"]

    # 模板/用户钉住的档是「已指定」，⛔ 不是「推荐」（否则用户以为还有更合适的一档没选）。
    pinned = _chart_preview(
        {"type": "bar", "x": "month", "series": ["cases"], "title": "", "unit": ""},
        {"columns": ["month", "cases"],
         "rows": [["2026-01", 1], ["2026-02", 2], ["2026-03", 3]]},
        time_axis=True, additive=True)
    assert pinned["default_kind"] == "bar"
    assert pinned["default_from"] == "type"
    assert "指定" in pinned["default_reason"]
