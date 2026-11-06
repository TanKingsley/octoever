"""批 7 · 绑定落 id + 口径漂移（`report/bindings.py`）。

两个失效形态，都只在**无人值守**时炸：

1. 绑定存名字 ⇒ 改个指标名，定时报告静默变「缺数据」；更坏的是新建同名指标 ⇒
   **报告照常生成、数字全换了、文档上看不出来**。
2. 指标定义被改 ⇒ 两期报告用两把尺子，而报告看起来完全正常。

⚠️ 语义库用**假 store** 注入（`get_semantic_store` 打桩）：不起服务、不查库。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from octoever.report import bindings as B


class _Store:
    def __init__(self, metrics):
        self.metrics = metrics
        self.loaded = 0

    def ensure_loaded(self):
        self.loaded += 1


@pytest.fixture
def store(monkeypatch):
    metrics = [
        SimpleNamespace(id="m1", name="案件数量", expr="COUNT(*)",
                        default_table="case_info"),
        SimpleNamespace(id="m2", name="转账总额", expr="SUM(transfer_money)",
                        default_table="case_fund_flow"),
    ]
    s = _Store(metrics)
    monkeypatch.setattr("octoever.semantic.store.get_semantic_store", lambda t="default": s)
    return s


# ═══════════════════════════════════════════════════════════
#  ① 名字 → id
# ═══════════════════════════════════════════════════════════

def test_name_is_resolved_to_metric_id(store):
    bound, unresolved, snap = B.resolve_bindings("default", {"总览.核心指标": "案件数量"})
    assert bound == {"总览.核心指标": "m1"}
    assert unresolved == []
    assert snap["总览.核心指标"]["expr"] == "COUNT(*)"
    assert snap["总览.核心指标"]["name"] == "案件数量"


def test_id_stays_id_and_unknown_name_is_kept_verbatim(store):
    bound, unresolved, snap = B.resolve_bindings(
        "default", {"分项.甲": "m2", "分项.乙": "没这个指标"})
    # 🔴 解析不到**原样保留**（计划可以先于指标存在），但必须回给调用方 —— 静默保住
    #    一个错名字，就是"报告换了数、文档上看不出来"的入口。
    assert bound == {"分项.甲": "m2", "分项.乙": "没这个指标"}
    assert unresolved == ["没这个指标"]
    assert "分项.乙" not in snap, "解析不到就不进快照（没有基线，⛔ 不许编一个）"


def test_resolve_loads_the_store(store):
    """🔴 漏了 `ensure_loaded()` ⇒ `store.metrics` 是空列表、一个都解析不到，且**不报错**。"""
    B.resolve_bindings("default", {"总览": "案件数量"})
    assert store.loaded == 1


def test_name_match_is_trimmed_and_case_insensitive(store):
    bound, _, _ = B.resolve_bindings("default", {"总览": "  案件数量 "})
    assert bound == {"总览": "m1"}


def test_display_bindings_maps_id_to_current_name(store):
    out = B.display_bindings("default", {"总览": "m1", "分项": "m_gone"})
    # 解析不到的 id 原样返回：⛔ 别渲染成空药丸（那会让"绑定坏了"看起来像"没绑"）
    assert out == {"总览": "案件数量", "分项": "m_gone"}


def test_rename_shows_new_name_but_keeps_the_same_metric(store):
    """改名的正确语义：界面显示新名，绑定没变 —— 因为落库的是 id。"""
    store.metrics[0].name = "案件总量"
    assert B.display_bindings("default", {"总览": "m1"}) == {"总览": "案件总量"}


# ═══════════════════════════════════════════════════════════
#  ② 口径漂移
# ═══════════════════════════════════════════════════════════

def _snap(**over):
    base = {"id": "m1", "name": "案件数量", "expr": "COUNT(*)",
            "default_table": "case_info"}
    base.update(over)
    return {"总览.核心指标": base}


def test_expr_change_is_reported(store):
    drift = B.detect_drift("default", _snap(expr="COUNT(DISTINCT case_id)"))
    assert drift == ["总览.核心指标（案件数量）：口径表达式已改"]


def test_table_change_is_reported(store):
    drift = B.detect_drift("default", _snap(default_table="case_victim"))
    assert drift and "取数表已改" in drift[0]


def test_sql_metric_change_is_reported(store):
    """SQL 型指标的 `expr` 恒为空 —— 只比 expr+default_table 等于「改了 SQL 永不报」。"""
    store.metrics[0].source_kind = "sql"
    store.metrics[0].sql_text = "SELECT COUNT(*) FROM case_info WHERE a = 1"
    snap = _snap(source_kind="sql",
                 sql_text="SELECT COUNT(*) FROM case_info")
    drift = B.detect_drift("default", snap)
    assert drift == ["总览.核心指标（案件数量）：SQL 口径已改"], drift


def test_legacy_snapshot_without_source_kind_is_not_a_drift(store):
    """旧快照没有 `source_kind` 这个键 ⇒ 必须读成 "table"。

    ⛔ 直接比会得到 `"table" != ""`：升级后**每一份历史计划**都被报成"口径已改"，
    假警报把真警报淹掉（比不报还糟）。
    """
    assert B.detect_drift("default", _snap()) == []


def test_rename_alone_is_not_a_drift_alert(store):
    """名字改了不影响算出来的数 ⇒ 只记日志，⛔ 不进"口径变更"（噪音会淹掉真警报）。"""
    assert B.detect_drift("default", _snap(name="旧名字")) == []


def test_deleted_metric_is_reported(store):
    drift = B.detect_drift("default", _snap(id="m_gone"))
    assert drift == ["总览.核心指标（案件数量）：指标已不存在"]


def test_empty_snapshot_means_no_baseline_not_no_drift(store):
    """🔴 没有基线 ⇒ 返回空，但**不能**据此写"本期无变更"（那是未核对谎报成核对过）。"""
    assert B.detect_drift("default", {}) == []
    assert B.detect_drift("default", None) == []


# ═══════════════════════════════════════════════════════════
#  ③ 落到正文的位置
# ═══════════════════════════════════════════════════════════

def test_drift_block_is_empty_when_nothing_drifted():
    assert B.drift_block([]) == ""
    assert B.insert_drift("# 标题\n\n## 总览\n", []) == "# 标题\n\n## 总览\n"


def test_insert_drift_goes_right_after_the_title():
    md = "# 案件趋势报告\n\n## 总体情况\n\n| a |\n"
    out = B.insert_drift(md, ["分项.甲（案件数量）：口径表达式已改"])
    lines = out.splitlines()
    assert lines[0] == "# 案件趋势报告", "H1 必须仍是第一行（docx 标题与文件名都取它）"
    assert "口径变更" in lines[2]
    assert out.rstrip().endswith("| a |") or "## 总体情况" in out


def test_drift_block_caps_the_list_and_says_how_many_more():
    drift = [f"槽位{i}（指标）：口径表达式已改" for i in range(B.MAX_DRIFT_LINES + 2)]
    block = B.drift_block(drift)
    assert f"另有 {2} 个槽位同样有变更" in block
    assert block.count("口径表达式已改") == B.MAX_DRIFT_LINES
