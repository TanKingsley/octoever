"""S2：① 单次 `build_report` 内的**指标 memo**；② 证据链的**首行数值快照**。

设计：`docs/report-pipeline-design.md` §3 G4 / §5 S2。

四条要钉住的事：

1. **相同请求体只执行一次** —— 同一条指标绑在两个槽位上时，执行器只被调用一次。
   判据数的是**调用次数**，⛔ 不是"两处数一样"（两次调用拿到同一个数也能一样）。
2. **去重键是请求体，不是指标名** —— `time_range` / `filters` / `dimensions` 不同的两个
   槽位必须各取一次，否则一个槽位的数被塞进另一个槽位，而两份都"自洽"。
3. **memo 生命周期 = 一次 `build_report`** —— 连续两次生成必须取两次。
4. **快照只收文档里展示过的首行**，且带得上界（12 列 / 64 字），空结果就是空的。

🔴 每条判据都配了变异（文件末尾 `MUTATIONS`）。
"""

from __future__ import annotations

import asyncio
from decimal import Decimal

from octoever.report.builder import build_report
from octoever.report.spec import MetricSlot, ReportSpec, SectionSpec


def _spec(slots_a, slots_b=None, *, title="S2 测试", sections_=None):
    if sections_ is not None:
        secs = sections_
    else:
        secs = (SectionSpec(heading="总览", metrics=tuple(slots_a)),
                SectionSpec(heading="明细", metrics=tuple(slots_b or ())))
    return ReportSpec(
        id="t_s2", name="S2 测试", description="", sections=secs,
        format="docx", title_template=title, version="1.0.0",
        requires_modules=(), periodic_default="", layout="plain",
    )


def _data(metric, slot, *, value=1, columns=("n",), extra_rows=()):
    """一个形状正确的取数结果。`sql` 里带上槽位的 `time_range` ⇒ 判据能分辨是谁的数。"""
    return {
        "ok": True,
        "sql": f"select {value} /* {slot.time_range or 'default'} */",
        "columns": list(columns),
        "rows": [[value], *[list(r) for r in extra_rows]],
        "row_count": 1 + len(extra_rows),
    }


def _run(spec, fetch):
    """跑一次 `build_report`，返回 `(built, 调用记录)`。"""
    calls: list[str] = []

    async def _fetch(metric, slot):
        calls.append(metric)
        return await fetch(metric, slot)

    built = asyncio.run(build_report(spec, fetch_metric=_fetch))
    return built, calls


# ── ① 相同请求体只执行一次 ─────────────────────────────────


def test_same_metric_in_two_slots_runs_executor_once():
    spec = _spec([MetricSlot(label="总量", metric="立案数")],
                 [MetricSlot(label="总量", metric="立案数")])
    built, calls = _run(spec, lambda m, s: _as_coro(_data(m, s, value=42)))

    assert calls == ["立案数"]            # 🔴 两次绑定 ⇒ 一次执行
    slots = [s["slots"][0] for s in built.sections]
    assert all(s["ok"] for s in slots)
    assert slots[0]["values"] == slots[1]["values"]


def test_multi_metric_slot_shares_memo_with_single_slot():
    """多指标槽位与单指标槽位对同一条指标**共用**同一份结果。"""
    spec = _spec([MetricSlot(label="并列", metric="a,b"),
                  MetricSlot(label="单条", metric="a")])
    built, calls = _run(spec, lambda m, s: _as_coro(_data(m, s, value=7)))

    assert sorted(calls) == ["a", "b"]
    assert built.gap_count == 0


def test_same_metric_different_slot_params_fetch_separately():
    """🔴 去重键是请求体：口径不同的两个槽位⛔ 不许共用一次取数。"""
    spec = _spec([MetricSlot(label="本月", metric="立案数", time_range="this_month")],
                 [MetricSlot(label="近30天", metric="立案数", time_range="last_30_days")])

    async def _fetch(metric, slot):
        return _data(metric, slot, value=1 if slot.time_range == "this_month" else 2)

    built, calls = _run(spec, _fetch)
    assert calls == ["立案数", "立案数"]   # 两次 —— 请求体不同

    a, b = built.sections[0]["slots"][0], built.sections[1]["slots"][0]
    assert a["values"] == {"n": 1} and b["values"] == {"n": 2}
    assert "this_month" in a["sql"] and "last_30_days" in b["sql"]


def test_failed_fetch_is_memoized_too():
    """失败也缓存：同一份报告里两个槽位对同一条请求给出"一成一败"最难解释。"""
    spec = _spec([MetricSlot(label="甲", metric="立案数")],
                 [MetricSlot(label="乙", metric="立案数")])

    async def _boom(metric, slot):
        raise RuntimeError("执行器炸了")

    built, calls = _run(spec, _boom)
    assert calls == ["立案数"]
    assert built.gap_count == 2
    assert built.status == "failed"


def test_memo_does_not_outlive_one_build():
    """🔴 生命周期 = 单次 `build_report`；⛔ 不是进程级缓存。"""
    spec = _spec([MetricSlot(label="总量", metric="立案数")])
    calls: list[str] = []

    async def _fetch(metric, slot):
        calls.append(metric)
        return _data(metric, slot)

    for _ in range(2):
        asyncio.run(build_report(spec, fetch_metric=_fetch))
    assert calls == ["立案数", "立案数"]   # 两次生成 ⇒ 两次取数


# ── ② 首行数值快照 ─────────────────────────────────────────


def _slot_dict(built, si=0, i=0):
    return built.sections[si]["slots"][i]


def test_snapshot_keeps_first_row_numeric_values():
    spec = _spec([MetricSlot(label="总量", metric="立案数")])

    async def _fetch(metric, slot):
        return {"ok": True, "sql": "select 1", "columns": ["辖区", "立案数", "占比"],
                "rows": [[1, 1234, Decimal("0.35")], [2, 999, 0.2]],
                "row_count": 2}

    built, _ = _run(spec, _fetch)
    values = _slot_dict(built)["values"]
    # 只收首行；`Decimal` 归一成数字（否则两次运行的比较取决于格式化位数）。
    assert values == {"辖区": 1, "立案数": 1234, "占比": 0.35}
    # 多行时行数仍在证据里 —— 读的人据此知道"还有别的行"。
    assert _slot_dict(built)["row_count"] == 2


def test_snapshot_only_records_values_shown_in_the_document():
    """码表已换过的值才是文档里的值；快照⛔ 不许存"换之前的裸码"。"""
    spec = _spec([MetricSlot(label="分项", metric="立案数",
                             code_map={"case_level": {"1": "一般案件"}},
                             dimensions=("case_level",))])

    async def _fetch(metric, slot):
        return {"ok": True, "sql": "select 1", "columns": ["case_level", "n"],
                "rows": [[1, 12]], "row_count": 1}

    built, _ = _run(spec, _fetch)
    assert _slot_dict(built)["values"] == {"case_level": "一般案件", "n": 12}


def test_snapshot_is_bounded():
    spec = _spec([MetricSlot(label="宽表", metric="立案数")])
    columns = [f"c{i}" for i in range(20)]
    long_text = "长" * 200

    async def _fetch(metric, slot):
        return {"ok": True, "sql": "select 1", "columns": columns,
                "rows": [[long_text] + list(range(19))], "row_count": 1}

    built, _ = _run(spec, _fetch)
    values = _slot_dict(built)["values"]
    assert len(values) == 12                     # 列上界
    assert values["c0"].endswith("…")            # 单元格上界
    assert len(values["c0"]) == 65               # 64 字 + 省略号


def test_snapshot_empty_result_is_empty():
    spec = _spec([MetricSlot(label="空表", metric="立案数")])

    async def _fetch(metric, slot):
        return {"ok": True, "sql": "select 1", "columns": ["n"], "rows": [],
                "row_count": 0}

    built, _ = _run(spec, _fetch)
    assert _slot_dict(built)["values"] == {}     # ⛔ 不要写成假值
    assert _slot_dict(built)["ok"] is True


def test_snapshot_two_runs_are_comparable():
    """验收 ②：两次运行的关键快照可对比（变了没有、变了多少）。"""
    spec = _spec([MetricSlot(label="总量", metric="立案数")])
    runs = []
    for value in (1234, 1240):
        built, _ = _run(spec, lambda m, s, v=value: _as_coro(_data(m, s, value=v)))
        runs.append(_slot_dict(built)["values"])

    assert runs[0]["n"] == 1234 and runs[1]["n"] == 1240
    assert runs[1]["n"] - runs[0]["n"] == 6


async def _as_coro(value):
    return value


MUTATIONS = [
    ("S1 关掉 memo（重复取数——设计稿 G4 的原始缺陷）", [
        ("src/octoever/report/builder.py", [(
            "        task = memo.get(key)",
            "        task = None")]),
    ], ["tests/test_report_memo_snapshot.py::test_same_metric_in_two_slots_runs_executor_once"]),

    ("S2 去重键退化成指标名（口径不同的槽位共用一次取数）", [
        ("src/octoever/report/runner.py", [(
            '    return json.dumps(metric_request_body(metric, slot), sort_keys=True,',
            '    return json.dumps({"metric": metric}, sort_keys=True,')]),
    ], ["tests/test_report_memo_snapshot.py::test_same_metric_different_slot_params_fetch_separately"]),

    ("S3 memo 提成模块级缓存（上一次请求的数喂给下一次）", [
        ("src/octoever/report/builder.py", [
            ("logger = logging.getLogger(__name__)",
             "logger = logging.getLogger(__name__)\n\n_LEAKED_MEMO: dict = {}"),
            ("    memo: dict[str, asyncio.Task] = {}",
             "    memo: dict[str, asyncio.Task] = _LEAKED_MEMO"),
        ]),
    ], ["tests/test_report_memo_snapshot.py::test_memo_does_not_outlive_one_build"]),

    ("S4 快照存末行（「变了多少」对不上文档里那一行）", [
        ("src/octoever/report/builder.py", [(
            "    row = rows[0]", "    row = rows[-1]")]),
    ], ["tests/test_report_memo_snapshot.py::test_snapshot_keeps_first_row_numeric_values"]),

    ("S5 快照不设上界（宽表把证据链撑成第二份明细）", [
        ("src/octoever/report/builder.py", [(
            "    for i, name in enumerate(list(columns)[:SNAPSHOT_COLUMNS]):",
            "    for i, name in enumerate(list(columns)):")]),
    ], ["tests/test_report_memo_snapshot.py::test_snapshot_is_bounded"]),

    ("S6 数字存成字符串（两次运行比不了「变了多少」）", [
        ("src/octoever/report/builder.py", [(
            "    if isinstance(value, int | float):\n        return value",
            "    if isinstance(value, int | float):\n        return str(value)")]),
    ], ["tests/test_report_memo_snapshot.py::test_snapshot_keeps_first_row_numeric_values"]),
]
