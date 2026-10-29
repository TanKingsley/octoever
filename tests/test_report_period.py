"""S1 期次（`report/period.py` + 三个注入点）的判据。

设计：`docs/report-pipeline-design.md` §3 G3 / §5 S1。

四条要钉住的事：

1. **永不出现「本期」** —— 推不出来时写「未识别时间区间」，那是一个读者能据此追问的说法。
2. **从 cron 推上一完整周期**（日 / 周 / 月），判不了的形状**不猜**。
3. **期次进三处**：标题、每章正文、叙述 payload（还有 `report_runs` 三列）。
4. **定时链路真的把期次传下去了** —— 这是原缺陷的落点（`scheduler._run` 不传 ⇒ 恒「本期」）。

🔴 每条判据都配了变异（见文件末尾 `MUTATIONS`）：判据写在**被测物**的行为上，
⛔ 不写"源码里有没有这行字"。
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest

from octoever.report.builder import SlotResult, build_report
from octoever.report.narrative import build_payload
from octoever.report.period import UNKNOWN_TEXT, Period, as_period, derive_from_cron

# ── 1. 文案：⛔ 永不「本期」 ────────────────────────────────


def test_unknown_period_never_says_this_period():
    for value in (None, "", "   "):
        per = as_period(value)
        assert per.text() == UNKNOWN_TEXT
        assert per.title() == UNKNOWN_TEXT
        assert "本期" not in per.text() + per.title()


def test_text_prefers_range_then_label():
    full = Period(label="2026年第43周", start="2026-10-22", end="2026-10-28",
                  source="plan")
    assert full.text() == "2026-10-22 ~ 2026-10-28"
    assert full.title() == "2026年第43周"        # 标题用标签（短）
    assert full.note() == "（按计划周期推导）"

    label_only = Period(label="2026 年第 41 周")
    assert label_only.text() == "2026 年第 41 周"
    assert label_only.note() == ""               # 人工给的，⛔ 不标"推导"


# ── 2. 从 cron 推上一完整周期 ───────────────────────────────

# 周四。⚠️ 刻意用 naive 本地时间：被测函数只取 `.date()`，而生产侧也是
# `datetime.now()`（计划 cron 同一条 naive 口径）—— 带时区反而与真实调用不同形。
_NOW = datetime(2026, 10, 29, 9, 0)      # noqa: DTZ001


def test_derive_weekly():
    per = derive_from_cron("0 8 * * 1", _NOW)
    assert (per.start, per.end) == ("2026-10-22", "2026-10-28")
    assert per.source == "plan"
    assert per.label.startswith("2026年第")


def test_derive_monthly():
    per = derive_from_cron("0 9 1 * *", _NOW)
    assert (per.start, per.end) == ("2026-09-01", "2026-09-30")
    assert per.label == "2026年9月"


def test_derive_daily():
    per = derive_from_cron("0 8 * * *", _NOW)
    assert (per.start, per.end) == ("2026-10-28", "2026-10-28")


@pytest.mark.parametrize("cron", [
    "",                     # 不是 5 段
    "0 8 * *",              # 段数不对
    "0 8 * * 1,3",          # 列表
    "0 8 */2 * *",          # dom 是步长（⚠️ 分钟字段带 `*/5` **不算**：日周期仍然唯一）
    "0 8 1-5 * *",          # 范围
    "0 8 1 * 1",            # dom 与 dow 同时受限 ⇒ 一个 cron 两个周期，判不了
    "0 8 * 3 *",            # 月字段有值（有"每年 3 月"的歧义）
])
def test_derive_refuses_ambiguous_shapes(cron):
    per = derive_from_cron(cron, _NOW)
    assert per.known is False
    assert per.text() == UNKNOWN_TEXT       # ⛔ 不猜一个近似区间


# ── 3. 三个注入点 ──────────────────────────────────────────

def _spec(narrative: bool = False):
    from octoever.report.spec import MetricSlot, ReportSpec, SectionSpec

    return ReportSpec(
        id="t_period", name="期次测试", description="",
        sections=(
            SectionSpec(heading="总览", metrics=(MetricSlot(label="核心"),),
                        narrative=narrative),
            SectionSpec(heading="结论", metrics=(), narrative=narrative),
        ),
        format="docx", title_template="测试报告（{period}）", version="1.0.0",
        requires_modules=(), periodic_default="", layout="plain",
    )


async def _fake_fetch(metric, slot):
    return {"ok": True, "sql": "select 1", "columns": ["a"], "rows": [[1]],
            "row_count": 1}


def test_build_report_puts_period_in_title_header_and_every_section():
    per = Period(label="2026年第43周", start="2026-10-22", end="2026-10-28",
                 source="plan")
    built = asyncio.run(build_report(_spec(), fetch_metric=_fake_fetch, period=per))

    assert "2026年第43周" in built.title
    assert "本期" not in built.markdown
    assert "> 报告期：2026-10-22 ~ 2026-10-28（按计划周期推导）" in built.markdown
    # 🔴 **每一章**都要有那一行（含零槽位的「结论」章）—— 读者不该往回翻。
    # ⚠️ 断言的是**带区间的那一句**，不是前缀：只数前缀时"行还在、内容空了"照样绿
    # （变异 P5 就是这么漏的）。
    assert built.markdown.count(
        "> 数据区间：2026-10-22 ~ 2026-10-28（按计划周期推导）"
    ) == len(_spec().sections)


def test_data_range_line_can_be_turned_off_and_stays_on_by_default():
    """🆕 批 5：导出配置里的「每章追加数据区间」开关。

    🔴 关掉的只是**那一行说明**，期次本身仍在标题里（⛔ 别把 `period` 一起丢了）。
    """
    per = Period(label="2026年第43周", start="2026-10-22", end="2026-10-28",
                 source="plan")
    on = asyncio.run(build_report(_spec(), fetch_metric=_fake_fetch, period=per))
    off = asyncio.run(build_report(_spec(), fetch_metric=_fake_fetch, period=per,
                                   data_range=False))

    assert on.markdown.count("> 数据区间：") == len(_spec().sections)
    assert "> 数据区间：" not in off.markdown
    assert "2026年第43周" in off.title


def test_build_report_unknown_period_is_explicit():
    built = asyncio.run(build_report(_spec(), fetch_metric=_fake_fetch,
                                     period=as_period("")))
    assert UNKNOWN_TEXT in built.title
    assert "本期" not in built.markdown
    assert built.markdown.count(f"> 数据区间：{UNKNOWN_TEXT}") == len(_spec().sections)


def test_build_report_flags_slot_level_time_range():
    """槽位自己声明了 `time_range` ⇒ 必须点名，否则读者会把报告期当成数据区间。"""
    from octoever.report.spec import MetricSlot, ReportSpec, SectionSpec

    spec = ReportSpec(
        id="t_period2", name="期次测试", description="",
        sections=(SectionSpec(heading="总览",
                              metrics=(MetricSlot(label="核心", time_range="last_30_days"),),
                              narrative=False),),
        format="docx", title_template="测试报告（{period}）", version="1.0.0",
        requires_modules=(), periodic_default="", layout="plain",
    )
    built = asyncio.run(build_report(spec, fetch_metric=_fake_fetch,
                                     period=as_period("第41周")))
    assert "本章另有指标口径：last_30_days" in built.markdown


def test_narrative_payload_carries_period():
    slot = SimpleNamespace(label="核心", metrics=(), metric="")
    res = SlotResult(label="核心", ok=True, columns=("a",), rows=((1,),), row_count=1)
    items = [("m", 0, slot, res)]
    per = Period(start="2026-10-22", end="2026-10-28", source="plan")

    # ⚠️ `build_payload` **只收 `narrative=True` 的章**（⛔ 不喂它不该写的章）。
    payload = build_payload(_spec(narrative=True), [items, []], per)
    assert payload[0]["报告期"] == "2026-10-22 ~ 2026-10-28（按计划周期推导）"
    # 不给期次 ⇒ 不多一个键（老形状逐字节不变）。
    assert "报告期" not in build_payload(_spec(narrative=True), [items, []])[0]


# ── 4. 定时链路真的传了（原缺陷的落点）─────────────────────


def test_scheduler_passes_derived_period(monkeypatch):
    from octoever.report import scheduler as sch

    plan = SimpleNamespace(
        id="p1", report_id="data_overview", spec_override=None,
        visual="", cover=None, created_by="u1", bindings={},
        prompt_id="", prompt_version=0, metric_snapshot=None,
        cron="0 8 * * 1", name="周报", recipients=[],
    )
    captured: dict = {}

    async def _fake_generate(spec, **kw):
        captured.update(kw)
        return {"ok": True, "status": "ok", "error": ""}

    class _Store:
        def finish(self, *a, **k):
            pass

        def disable(self, *a, **k):
            pass

        def note_delivery(self, *a, **k):
            pass

    async def _no_deliver(*a, **k):
        pass

    monkeypatch.setattr(sch, "generate_report", _fake_generate)
    monkeypatch.setattr(sch, "get_plan_store", lambda tid: _Store())
    monkeypatch.setattr(sch, "_creator_available", lambda t, u: True)
    monkeypatch.setattr(sch.ReportScheduler, "_deliver", _no_deliver)

    asyncio.run(sch.ReportScheduler("t1")._run(plan, "202610290800"))

    per = captured["period"]
    assert per.source == "plan"
    assert per.known is True          # 🔴 原缺陷：这里传的是空 ⇒ 标题恒「本期」
    assert per.text() != UNKNOWN_TEXT


MUTATIONS = [
    ("P1 期次区间退化成空串（正文与证据链都没有数据区间了）", [
        ("src/octoever/report/period.py", [(
            '            return f"{self.start} ~ {self.end}"', '            return ""')]),
    ], ["tests/test_report_period.py::test_text_prefers_range_then_label"]),

    ("P2 标题回落到「本期」", [
        ("src/octoever/report/period.py", [(
            "        return self.label or self.text()", '        return "本期"')]),
    ], ["tests/test_report_period.py::test_unknown_period_never_says_this_period"]),

    ("P3 周的起点不往前推（区间从 7 天缩成 1 天）", [
        ("src/octoever/report/period.py", [(
            "        start = end - timedelta(days=6)", "        start = end")]),
    ], ["tests/test_report_period.py::test_derive_weekly"]),

    ("P4 标题不接期次（回到调用方给的 title_vars）", [
        ("src/octoever/report/builder.py", [(
            '        _tv["period"] = per.title()', '        _tv["period"] = "本期"')]),
    ], ["tests/test_report_period.py::test_build_report_puts_period_in_title_header_and_every_section"]),

    ("P5 每章不写数据区间", [
        ("src/octoever/report/builder.py", [(
            '            _line = f"> 数据区间：{per.line()}"', '            _line = "> 数据区间："')]),
    ], ["tests/test_report_period.py::test_build_report_puts_period_in_title_header_and_every_section"]),

    ("P8 数据区间开关不生效（关掉仍照写）", [
        ("src/octoever/report/builder.py", [(
            "        if period is not None and data_range:",
            "        if period is not None:")]),
    ], ["tests/test_report_period.py::test_data_range_line_can_be_turned_off_and_stays_on_by_default"]),

    # ⚠️ 锚点跟着 `narrative.py` 走：这句话的两处（单遍/两遍 payload）现在都写成
    # `entry["报告期"] = line`（批 S3 重构时改的）。锚旧串 ⇒ 变异「写了就是空操作」，
    # 而结果是**绿**的 —— 这就是"锚点腐烂"的形状。
    ("P6 叙述 payload 不带期次", [
        # 两处都写成同一句（单遍/两遍 payload）⇒ 锚点必须带上后文才唯一，
        # 否则装置报"出现了 2 次（改的是哪一处？）" —— 那和没写一样。
        ("src/octoever/report/narrative.py", [(
            '        entry["报告期"] = line\n    return entry\n\n\ndef build_combined_payload(',
            '        entry["报告期"] = ""\n    return entry\n\n\ndef build_combined_payload(')]),
    ], ["tests/test_report_period.py::test_narrative_payload_carries_period"]),

    ("P7 定时链路不传期次（原缺陷复现）", [
        ("src/octoever/report/scheduler.py", [(
            "            period=_period_for(plan),", '            period="",')]),
    ], ["tests/test_report_period.py::test_scheduler_passes_derived_period"]),
]
