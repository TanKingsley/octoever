"""涉案账户风险分析（`case_account_risk`）+ 出厂指标「冻结账户数」口径修复。

背景（2026-10-31 真库实测，`anti_fraud_case`）：
· `case_account.freeze_status` 是 **tinyint**（1止付 2冻结 3未登记含义），
  而旧出厂口径写的是 `freeze_status = '冻结'` ⇒ MySQL 把中文字面量转数字，
  恒不成立 ⇒「冻结账户数」**一直是 0**，且不报错（46 个冻结账户，口径返回 0 行）。
· 技能包装配器按**名字**去重 ⇒ 重装包修不到同名行 ⇒ 必须有 `semantic/repairs.py`
  这条**按旧口径逐字匹配**的修复路径（用户改过的行一个字都不动）。

🔴 每条判据都配了变异（文件末尾 `MUTATIONS`）。
"""

from __future__ import annotations

from octoever.report.spec import REPORTS

# ── ① 出厂指标口径 ──────────────────────────────────────────────

def _preset_metrics() -> dict:
    from octoever.semantic.presets import INDUSTRY_PRESETS

    for pack in INDUSTRY_PRESETS.values():
        ms = pack.get("metrics") or []
        if any(m.get("name") == "冻结账户数" for m in ms):
            return {m["name"]: m for m in ms}
    raise AssertionError("找不到含「冻结账户数」的行业包")


def test_freeze_metric_filter_is_numeric_code():
    """冻结 = `freeze_status = 2`（数值码），⛔ 不是中文字面量。

    旧写法 `= '冻结'` 在 MySQL 里恒不成立 ⇒ 这个指标恒为 0（真库 46 个冻结账户）。
    """
    m = _preset_metrics()["冻结账户数"]
    assert m["default_filter"] == "freeze_status = 2", m["default_filter"]


def test_pay_stop_and_freeze_are_distinct_codes():
    """止付(1) 与冻结(2) 必须各算各的 —— 合成一个数，只止付未冻结的账户就消失了。"""
    ms = _preset_metrics()
    assert ms["止付账户数"]["default_filter"] == "freeze_status = 1"
    assert ms["冻结账户数"]["default_filter"] == "freeze_status = 2"
    assert ms["止付账户数"]["default_filter"] != ms["冻结账户数"]["default_filter"]


def test_battle_metrics_follow_column_comments():
    """战果指标的码值逐字跟列注释走（`case_status` / `arrest_status`）。"""
    ms = _preset_metrics()
    # 破案 = 移送起诉(2) + 已结案(3)；立案(1) 只是受理，撤案(4) 不能算战果
    assert ms["破案数"]["default_filter"] == "case_status IN (2, 3)"
    assert ms["已结案数"]["default_filter"] == "case_status = 3"
    # 已到案 = 1~4；0 是在逃
    assert ms["已抓获嫌疑人数"]["default_filter"] == "arrest_status >= 1"
    assert ms["在逃嫌疑人数"]["default_filter"] == "arrest_status = 0"


# ── ② 模板形状 ──────────────────────────────────────────────────

def test_template_registered_as_public_safety_official():
    spec = REPORTS["case_account_risk"]
    assert spec.domain == "公共安全"
    assert spec.layout == "official" and spec.cover is True
    assert spec.format == "docx"
    assert spec.version


def test_template_chapters_and_dimensions():
    spec = REPORTS["case_account_risk"]
    heads = [s.heading for s in spec.sections]
    assert heads[:4] == ["账户与资金总览", "开户银行分布", "风险等级分布", "止付与冻结"]
    dims = {s.heading: tuple(m.dimensions) for s in spec.sections for m in s.metrics}
    assert dims["开户银行分布"] == ("bank_name",)
    assert dims["风险等级分布"] == ("risk_level",)


def test_risk_code_map_matches_column_comment():
    """码表只许抄列注释：1低 2中 3高危卡农（`case_account.risk_level`）。"""
    spec = REPORTS["case_account_risk"]
    slot = next(m for s in spec.sections for m in s.metrics if m.label == "各风险等级账户数")
    assert slot.code_map == {"risk_level": {"1": "低风险", "2": "中风险", "3": "高危卡农"}}
    # 码表键必须逐字等于维度列名，否则这张映射**静默不生效**
    assert set(slot.code_map) == set(slot.dimensions)


def test_template_has_no_victim_identity():
    """这份可以对外送：槽位里不许出现受害人身份口径（姓名/身份证/手机号/卡号）。"""
    # ⚠️ 只扫**槽位与维度**，不扫 description —— 描述里那句「不涉及受害人身份信息」
    # 本身带「受害人」三个字，扫全文会把它判成违规（判据要盯可被取到的字段）。
    spec = REPORTS["case_account_risk"]
    parts: list[str] = []
    for sec in spec.sections:
        for m in sec.metrics:
            parts += [m.label, m.metric, *m.metrics, *m.dimensions]
    blob = " ".join(p for p in parts if p)
    for word in ("姓名", "身份证", "手机号", "卡号", "受害人", "victim"):
        assert word not in blob, f"涉案账户风险分析里出现了身份信息：{word}"


def test_止付冻结_chapter_reports_both_counts():
    """止付与冻结两个口径都要摆，⛔ 只报一个。"""
    spec = REPORTS["case_account_risk"]
    slot = next(m for s in spec.sections for m in s.metrics if s.heading == "止付与冻结")
    assert slot.metrics == ("止付账户数", "冻结账户数")


# ── ③ 存量行修复（幂等 + 不动用户编辑） ─────────────────────────

def _add_metric(name: str, table: str, expr: str, flt: str, tenant: str = "t_fix") -> str:
    from octoever.models.base import get_meta_session
    from octoever.models.semantic import SemanticMetric

    session = get_meta_session()
    try:
        row = SemanticMetric(id=f"m_{name}_{tenant}", tenant_id=tenant, name=name,
                             expr=expr, default_table=table, default_filter=flt)
        session.add(row)
        session.commit()
        return row.id
    finally:
        session.close()


def _filter_of(mid: str) -> str:
    from octoever.models.base import get_meta_session
    from octoever.models.semantic import SemanticMetric

    session = get_meta_session()
    try:
        return (session.get(SemanticMetric, mid).default_filter or "")
    finally:
        session.close()


def test_repair_fixes_stale_row_and_is_idempotent():
    from octoever.semantic.repairs import repair_known_metrics

    mid = _add_metric("冻结账户数", "case_account", "COUNT(*)", "freeze_status = '冻结'")
    first = dict(repair_known_metrics())
    assert first.get("冻结账户数") == 1
    assert _filter_of(mid) == "freeze_status = 2"
    # 第二次：已经修过 ⇒ 0 行（幂等，⛔ 不能每次启动都当新增刷一遍）
    second = dict(repair_known_metrics())
    assert second.get("冻结账户数") == 0


def test_repair_leaves_user_edited_row_alone():
    """同名但口径不是旧出厂值的行 = 用户改过 ⇒ 一个字都不动。"""
    from octoever.semantic.repairs import repair_known_metrics

    mid = _add_metric("冻结账户数", "case_account", "COUNT(*)", "freeze_status = 0")
    repair_known_metrics()
    assert _filter_of(mid) == "freeze_status = 0"


def test_repair_requires_all_four_fields_to_match():
    """名字相同但表/表达式不同 ⇒ 不是那条出厂行，不动。"""
    from octoever.semantic.repairs import repair_known_metrics

    mid = _add_metric("冻结账户数", "case_info", "COUNT(*)", "freeze_status = '冻结'")
    repair_known_metrics()
    assert _filter_of(mid) == "freeze_status = '冻结'"


def _cols_of(mid: str) -> tuple[str, str, str]:
    """`(default_table, expr, default_filter)` —— 这三项要一起看才判得出修没修对。"""
    from octoever.models.base import get_meta_session
    from octoever.models.semantic import SemanticMetric

    session = get_meta_session()
    try:
        row = session.get(SemanticMetric, mid)
        return row.default_table, row.expr, (row.default_filter or "")
    finally:
        session.close()


def test_repair_fixes_police_case_metrics():
    """2026-11-28 实测的两个坏指标：破案数算错档、已结案数表名带别名 ⇒ 400。

    两条都要能被修到**与出厂定义一致**：`COUNT(*)` + 过滤不动。
    """
    from octoever.semantic.repairs import repair_known_metrics

    solved = _add_metric(
        "破案数", "case_info", "SUM(CASE WHEN case_status = 3 THEN 1 ELSE 0 END)",
        "case_status IN (2, 3)", tenant="t_case_fix")
    closed = _add_metric(
        "已结案数", "case_info i", "SUM(CASE WHEN i.case_status = 3 THEN 1 ELSE 0 END)",
        "case_status = 3", tenant="t_case_fix")

    got = dict(repair_known_metrics())
    assert got.get("破案数") == 1 and got.get("已结案数") == 1
    # 破案数：只改表达式，过滤（2 或 3）**逐字不动** —— 改成三档就变成另一个口径了
    assert _cols_of(solved) == ("case_info", "COUNT(*)", "case_status IN (2, 3)")
    # 已结案数：表名去掉别名，表达式回到 COUNT(*)
    assert _cols_of(closed) == ("case_info", "COUNT(*)", "case_status = 3")
    # 幂等：第二次 0 行（否则每次启动都会把这两条当新增刷一遍）
    again = dict(repair_known_metrics())
    assert again.get("破案数") == 0 and again.get("已结案数") == 0


def test_repair_leaves_user_edited_case_metric_alone():
    """同名但过滤被用户改过 ⇒ 不是那条坏行，**表达式也不许动**。"""
    from octoever.semantic.repairs import repair_known_metrics

    mid = _add_metric(
        "破案数", "case_info", "SUM(CASE WHEN case_status = 3 THEN 1 ELSE 0 END)",
        "case_status = 3", tenant="t_case_fix")   # 过滤与坏行差一个字
    repair_known_metrics()
    assert _cols_of(mid) == (
        "case_info", "SUM(CASE WHEN case_status = 3 THEN 1 ELSE 0 END)", "case_status = 3")


MUTATIONS = [
    ("R1 口径修复只按名字匹配（用户改过的行被冲掉）",
     "src/octoever/semantic/repairs.py",
     """            conds = [SemanticMetric.name == fx["name"]]
            for col, val in fx["match"].items():
                conds.append(getattr(SemanticMetric, col) == val)""",
     """            conds = [SemanticMetric.name == fx["name"]]""",
     "tests/test_case_account_risk.py::test_repair_leaves_user_edited_row_alone"),

    ("R2 出厂冻结口径退回中文字面量（指标恒为 0）",
     "src/octoever/semantic/presets.py",
     '"default_filter": "freeze_status = 2"',
     '"default_filter": "freeze_status = \'冻结\'"',
     "tests/test_case_account_risk.py::test_freeze_metric_filter_is_numeric_code"),

    ("R3 止付口径抄成冻结码（两个指标算同一批账户）",
     "src/octoever/semantic/presets.py",
     '"default_filter": "freeze_status = 1"',
     '"default_filter": "freeze_status = 2"',
     "tests/test_case_account_risk.py::test_pay_stop_and_freeze_are_distinct_codes"),

    ("T1 风险等级章按开户银行分组（码表同时失效）",
     "src/octoever/report/spec.py",
     'dimensions=("risk_level",),',
     'dimensions=("bank_name",),',
     "tests/test_case_account_risk.py::test_template_chapters_and_dimensions"),

    ("T2 风险等级码表照猜改一个字（报告里每一类都是假的）",
     "src/octoever/report/spec.py",
     '"3": "高危卡农"',
     '"3": "其他"',
     "tests/test_case_account_risk.py::test_risk_code_map_matches_column_comment"),

    ("T3 止付章只报冻结（只止付未冻结的账户从文档里消失）",
     "src/octoever/report/spec.py",
     'metrics=("止付账户数", "冻结账户数")',
     'metrics=("冻结账户数",)',
     "tests/test_case_account_risk.py::test_止付冻结_chapter_reports_both_counts"),
]
