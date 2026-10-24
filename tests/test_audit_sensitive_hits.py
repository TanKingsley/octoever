"""P0-3 审计补「敏感命中」。

这条链有三段，三段各测各的，**不靠一个集成用例蒙住**：

| 段 | 判据 | 打错的后果 |
|---|---|---|
| `MaskReport` | 「配了规则」≠「真有值被改」 | 审计里全是「命中」，等于没有审计 |
| `_audit_detail` | 命中才升级 JSON，没命中退回纯文本 | 全站审计变成截断的机器话 |
| 管线接线 | 报告真的送到了 `audit()` | 报告算了没人用 ⇒ 静默空转（本仓踩过很多次） |

两条红线在 `_audit_detail` 的用例里**逐条断言**：⛔ 不存完整 SQL（只存哈希）、
⛔ 不记脱敏前的值。
"""

from __future__ import annotations

import hashlib
import json
import threading
import types

import pytest

from octoever.utils.data_masking import DataMasker, MaskReport
from tests.test_pipeline_record_flag import TENANT, env  # noqa: F401  （fixture 复用）


@pytest.fixture
def masker(tmp_path):
    """不落盘、不读真仓的脱敏器（同 `test_data_masking.py` 的做法）。"""
    data_dir = tmp_path / "data" / "default"
    data_dir.mkdir(parents=True, exist_ok=True)
    m = DataMasker.__new__(DataMasker)
    m._path = data_dir / "masking.json"
    m._lock = threading.Lock()
    m._config = {}
    m._loaded = True
    return m


def _req(question: str = "查询用户手机号", dialect: str | None = "sqlite"):
    return types.SimpleNamespace(question=question, dialect=dialect)


# ═══════════════════════════════════════════════════════════
#  ①  MaskReport：区分「配了规则」与「真命中」
# ═══════════════════════════════════════════════════════════


def test_configured_rule_without_match_is_not_a_hit(masker):
    """列名叫 `phone` ⇒ **自动检测**认定了规则；但值是 `abc` ⇒ 正则不匹配、一个字没改。

    🔴 这是整条链最重要的一格：如果这里判成命中，每一条带 `phone` 列的查询
    都会在审计里留下一条「碰到了手机号」，审计员一周内就会学会无视这列。
    （⚠️ 手动配置**不受正则约束**，它是强制脱敏 —— 所以这一格只能用自动检测造。）
    """
    rows, report = masker.apply_with_report(["phone"], [["abc"]])

    assert rows == [["abc"]], "对照组：值没被改（否则下面那句是空的）"
    assert report.rules == {"phone": "手机号"}
    assert report.masked_columns == []
    assert report.hit is False


def test_real_hit_names_the_column_and_rule(masker):
    rows, report = masker.apply_with_report(
        ["phone"], [["13800138000"]], config_override={"phone": "手机号"})

    assert rows[0][0] == "138****8000"
    assert report.masked_columns == ["phone"]
    assert report.rules == {"phone": "手机号"}
    assert report.masked_rows == 1
    assert report.hit is True


def test_report_only_covers_columns_present_in_this_result(masker):
    """配置按表全局存（跨表合并），别的表的列不该混进这次审计。"""
    masker._config = {"orders": {"phone": "手机号"}, "customers": {"id_card": "身份证"}}
    _, report = masker.apply_with_report(["phone"], [["13800138000"]])

    assert report.rules == {"phone": "手机号"}, "只应留下结果里真有的列"
    assert "id_card" in masker._config["customers"], "对照组：配置本身没被改"


def test_report_carries_no_values_at_all(masker):
    """🔴 红线：报告里不许出现原值（打码后也不许）。"""
    raw = "13800138000"
    _, report = masker.apply_with_report(["phone"], [[raw]],
                                         config_override={"phone": "手机号"})
    blob = repr(report) + json.dumps(report.__dict__, ensure_ascii=False)

    assert raw not in blob
    assert "138****8000" not in blob


def test_apply_is_a_thin_wrapper_over_apply_with_report(masker):
    """`apply()` 的签名与返回值一个字没变 —— 3 份既有用例依赖这一点。"""
    rows, report = masker.apply_with_report(["phone"], [["13800138000"]],
                                            config_override={"phone": "手机号"})
    assert DataMasker.apply(masker, ["phone"], [["13800138000"]],
                            {"phone": "手机号"}) == rows
    assert report.hit is True


# ═══════════════════════════════════════════════════════════
#  ②  _audit_detail：形状 + 两条红线
# ═══════════════════════════════════════════════════════════


def test_no_masker_keeps_the_legacy_text_detail():
    """没开脱敏（`mask_report is None`）⇒ 与今天逐字节相同的纯文本。"""
    from octoever.api.pipeline import _audit_detail

    assert _audit_detail(_req(), "SELECT 1", 3, None) == "查询: 查询用户手机号"


def test_report_without_hit_keeps_the_legacy_text_detail():
    """开脱敏但没命中 ⇒ 也是纯文本，⛔ 不给它塞一份字段全空的 JSON。"""
    from octoever.api.pipeline import _audit_detail

    plain = MaskReport(rules={"phone": "手机号"})  # 有规则、无命中
    assert plain.hit is False
    assert _audit_detail(_req(), "SELECT 1", 3, plain) == "查询: 查询用户手机号"


def test_hit_upgrades_to_structured_json_with_all_six_fields():
    from octoever.api.pipeline import _audit_detail

    sql = "SELECT id, phone FROM users WHERE id = 1"
    detail = json.loads(_audit_detail(
        _req(), sql, 2,
        MaskReport(rules={"phone": "手机号"}, masked_columns=["phone"], masked_rows=2)))

    assert set(detail) == {"question", "tables", "rules", "masked_columns", "row_count", "sql_hash"}
    assert detail["rules"] == {"phone": "手机号"}
    assert detail["masked_columns"] == ["phone"]
    assert detail["row_count"] == 2
    assert detail["tables"] == ["users"], "表名从真正执行的 SQL 里取"
    assert detail["question"] == "查询用户手机号"


def test_detail_never_stores_the_sql_itself_only_a_hash():
    """🔴 红线 ①：SQL 只许以哈希形态出现。

    变异：把 `hexdigest()[:16]` 换成 `exec_sql` ⇒ 本用例红。
    """
    from octoever.api.pipeline import _audit_detail

    sql = "SELECT id, phone FROM users WHERE phone = '13800138000'"
    raw = _audit_detail(_req(), sql, 1,
                        MaskReport(rules={"phone": "手机号"},
                                   masked_columns=["phone"], masked_rows=1))
    detail = json.loads(raw)

    assert sql not in raw
    assert "13800138000" not in raw, "SQL 里的字面量也不许漏出来"
    assert detail["sql_hash"] == hashlib.sha256(sql.encode("utf-8")).hexdigest()[:16]
    assert len(detail["sql_hash"]) == 16


def test_table_extraction_failure_does_not_block_the_audit(monkeypatch):
    """取表引用失败 ⇒ `tables` 空着也要把审计写下去（不能因为解析失败丢掉这次命中）。"""
    import octoever.validator.rls_injector as RI
    from octoever.api.pipeline import _audit_detail

    def _boom(*_a, **_k):
        raise RuntimeError("parse failed")

    monkeypatch.setattr(RI, "get_table_refs", _boom)
    detail = json.loads(_audit_detail(
        _req(), "SELECT 1", 1,
        MaskReport(rules={"phone": "手机号"}, masked_columns=["phone"], masked_rows=1)))

    assert detail["tables"] == []
    assert detail["masked_columns"] == ["phone"]


# ── P0-2：被成本防护拦截（同一份 detail 的第三个出口）────────────────────


def test_cost_guard_rejection_upgrades_to_structured_json():
    """「这次为什么没跑」必须能在这行审计里看出来 —— 否则只能去翻日志。"""
    from octoever.api.pipeline import _audit_detail

    sql = "SELECT * FROM orders"
    raw = _audit_detail(
        _req("列出所有订单"), sql, 0, None,
        {"code": "COST_GUARD_FULL_SCAN", "table": "orders",
         "estimated_rows": 10_000_000, "threshold": 5_000_000})
    detail = json.loads(raw)

    assert detail["blocked"] == "COST_GUARD_FULL_SCAN"
    assert detail["table"] == "orders"
    assert detail["estimated_rows"] == 10_000_000
    assert detail["threshold"] == 5_000_000
    assert detail["question"] == "列出所有订单"
    assert detail["tables"] == ["orders"]
    # 🔴 红线不变：被拦的那条 SQL 同样只许留哈希
    assert sql not in raw
    assert detail["sql_hash"] == hashlib.sha256(sql.encode("utf-8")).hexdigest()[:16]


def test_cost_guard_rejection_wins_over_no_masker():
    """拦截时 `mask_report` 必然是 None（没执行就没脱敏）⇒ 不能被纯文本分支抢走。"""
    from octoever.api.pipeline import _audit_detail

    detail = json.loads(_audit_detail(
        _req(), "SELECT * FROM orders", 0, None,
        {"code": "COST_GUARD_FULL_SCAN", "table": "orders", "estimated_rows": 1, "threshold": 1}))

    assert detail["blocked"] == "COST_GUARD_FULL_SCAN"


# ═══════════════════════════════════════════════════════════
#  ③  管线接线：报告真送到了 audit()
# ═══════════════════════════════════════════════════════════


class _Masker:
    """把「命中了什么」写成常量，专测管线有没有把报告接出去。"""

    def __init__(self, hit: bool = True):
        self.hit = hit

    def apply_with_report(self, columns, rows, config_override=None, *, role_level=None):
        # ⚠️ 签名必须跟真身一致（批 1-3 起多一个只读的 `role_level`）：
        # 少一个形参 ⇒ 管线里那层 try/except 把 TypeError 吞掉 ⇒ 审计静默退回纯文本。
        report = (MaskReport(rules={"phone": "手机号"}, masked_columns=["phone"],
                             masked_rows=len(rows)) if self.hit else MaskReport())
        return rows, report


@pytest.mark.asyncio
async def test_pipeline_feeds_the_report_into_audit(env, monkeypatch):  # noqa: F811
    """🔴 接线判据：报告算了却没人用，是这套改动最容易出现的静默空转。

    变异：把 `audit(..., _audit_detail(...))` 改回字面量 `f"查询: ..."` ⇒ 本用例红。
    """
    import octoever.utils.data_masking as dm

    monkeypatch.setattr(dm, "get_masker", lambda tenant_id="default": _Masker(hit=True))
    await env.run(record=True, execute=True, enable_masking=True)

    assert len(env.audits) == 1, "对照组：审计必须写了"
    detail = json.loads(env.audits[0][2])
    assert detail["masked_columns"] == ["phone"]
    assert detail["rules"] == {"phone": "手机号"}
    assert len(detail["sql_hash"]) == 16


@pytest.mark.asyncio
async def test_pipeline_without_hits_keeps_text_detail(env, monkeypatch):  # noqa: F811
    import octoever.utils.data_masking as dm

    monkeypatch.setattr(dm, "get_masker", lambda tenant_id="default": _Masker(hit=False))
    await env.run(record=True, execute=True, enable_masking=True)

    assert env.audits[0][2] == "查询: 查询所有用户"


# ═══════════════════════════════════════════════════════════
#  变异（scripts/mutate.py tests/test_audit_sensitive_hits.py）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("H1 配了规则就算命中（masked_columns = 全部列）",
     "src/octoever/utils/data_masking.py",
     "            masked_columns=[c for c in columns if c in masked_cols],",
     "            masked_columns=list(columns),",
     "tests/test_audit_sensitive_hits.py::test_configured_rule_without_match_is_not_a_hit"),

    ("H2 审计里落完整 SQL 而不是哈希",
     "src/octoever/api/pipeline.py",
     ('        "row_count": row_count,\n'
      '        "sql_hash": sql_hash,'),
     ('        "row_count": row_count,\n'
      '        "sql_hash": exec_sql,'),
     "tests/test_audit_sensitive_hits.py::test_detail_never_stores_the_sql_itself_only_a_hash"),

    ("H3 有规则但没命中时也升级成 JSON",
     "src/octoever/api/pipeline.py",
     "    if cost_guard_info is None and (mask_report is None or not mask_report.hit):",
     "    if cost_guard_info is None and mask_report is None:",
     "tests/test_audit_sensitive_hits.py::test_report_without_hit_keeps_the_legacy_text_detail"),

    ("H4 管线算了报告却不往审计里送（静默空转）",
     "src/octoever/api/pipeline.py",
     ('        audit(username or "用户", "查询",\n'
      '              _audit_detail(req, exec_sql, row_count, mask_report, cost_guard_info), "")'),
     '        audit(username or "用户", "查询", f"查询: {req.question[:80]}", "")',
     "tests/test_audit_sensitive_hits.py::test_pipeline_feeds_the_report_into_audit"),

    ("H6 成本防护的拦截不进审计（被纯文本分支抢走）",
     "src/octoever/api/pipeline.py",
     "    if cost_guard_info:\n        return json.dumps({",
     "    if False:\n        return json.dumps({",
     "tests/test_audit_sensitive_hits.py::test_cost_guard_rejection_upgrades_to_structured_json"),

    ("H5 报告带上别的表的列（配置是跨表存的）",
     "src/octoever/utils/data_masking.py",
     "            rules={c: total_rules[c] for c in columns if c in total_rules},",
     "            rules=total_rules,",
     "tests/test_audit_sensitive_hits.py::test_report_only_covers_columns_present_in_this_result"),
]
