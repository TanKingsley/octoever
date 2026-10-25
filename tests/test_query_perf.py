"""P1-4 慢查询 / 拒绝量口径 —— 采样缓冲 + 大盘接线。

口径三条（与 `utils/query_perf.py` 的 docstring 同源，改之前先看那里）：
1. 样本 = 一次**真正执行过**的 SQL；
2. `>= slow_ms` 算慢查询（含等于）；
3. SQL 只留前 300 字。

⚠️ 这两个模块都是**进程内**计数：重启清零。大盘必须把这句话显示出来，否则会被
当成历史累计来读（测试第 9 条同时钉住「字段进了响应」与「scope 文案在」）。
"""

import asyncio
import re
from types import SimpleNamespace

import pytest

from octoever.utils import query_cost_guard_metrics as qcg
from octoever.utils import query_perf


@pytest.fixture(autouse=True)
def _clean():
    query_perf.reset_for_tests()
    qcg.reset_for_tests()
    yield
    query_perf.reset_for_tests()
    qcg.reset_for_tests()


# ---- 耗时采样 ----

def test_记录与分位():
    for v in (10, 20, 30, 4000):
        query_perf.record("t1", v, sql="SELECT 1", datasource="ds1")
    s = query_perf.snapshot("t1")
    assert s["samples"] == 4
    assert s["p50_ms"] == 20   # 最近秩：4 个样本的 P50 = 第 2 个；⚠️ 插值/银行家舍入会得 25 / 30
    assert s["p95_ms"] == 4000
    assert s["max_ms"] == 4000
    assert s["slow_ms"] == query_perf.SLOW_MS
    assert s["slow_count"] == 1


def test_空样本的分位是_0_不是报错():
    s = query_perf.snapshot("nobody")
    assert s["samples"] == 0 and s["p50_ms"] == 0 and s["p95_ms"] == 0 and s["max_ms"] == 0
    assert s["slow"] == []


def test_有界缓冲满后丢最旧的():
    total = query_perf.MAX_SAMPLES + 50
    for i in range(total):
        query_perf.record("t1", i)
    s = query_perf.snapshot("t1")
    assert s["samples"] == query_perf.MAX_SAMPLES
    # 最旧的 50 条被挤掉 ⇒ 最慢的一条是最后那个样本，不是 0
    assert s["max_ms"] == total - 1


def test_按租户过滤():
    query_perf.record("t1", 100)
    query_perf.record("t2", 9000)
    assert query_perf.snapshot("t1")["samples"] == 1
    assert query_perf.snapshot("t1")["max_ms"] == 100
    # 不传租户 = 全平台
    assert query_perf.snapshot()["samples"] == 2


def test_慢查询判定含等于_且按耗时倒序_只回前10():
    query_perf.record("t1", query_perf.SLOW_MS)  # 恰好等于判定线 ⇒ 必须算慢
    for i in range(12):
        query_perf.record("t1", query_perf.SLOW_MS + 100 + i)
    s = query_perf.snapshot("t1")
    assert s["slow_count"] == 13
    assert len(s["slow"]) == 10
    el = [x["elapsed_ms"] for x in s["slow"]]
    assert el == sorted(el, reverse=True)
    assert s["slow"][0]["elapsed_ms"] == query_perf.SLOW_MS + 111


def test_sql_与问题截断_且不落租户以外的字段():
    query_perf.record("t1", 5, sql="S" * 1000, question="Q" * 1000)
    item = query_perf.snapshot("t1")["slow"]
    # 5ms < 3000ms ⇒ 不在 slow 里；检查采样本身用内部结构
    assert item == []
    raw = query_perf._samples[-1]
    assert len(raw["sql"]) == query_perf.SQL_PREVIEW
    assert len(raw["question"]) == 120
    assert "tenant" in raw  # 内部有归属，读出时被过滤掉


def test_坏入参不抛():
    query_perf.record(None, None, sql=None, question=None)
    s = query_perf.snapshot()
    assert s["samples"] == 1 and s["max_ms"] == 0


# ---- 成本防护拒绝量 ----

def test_防护快照两块都在():
    qcg.record_blocked("t1", "orders")
    qcg.record_blocked("t1", "orders")
    qcg.record_blocked("t1", "users")
    qcg.record_failopen("t1", "postgresql")
    s = qcg.snapshot("t1")
    assert s["blocked"] == 3 and s["failopen"] == 1
    assert s["blocked_by_table"][0] == {"table": "orders", "count": 2}
    assert s["failopen_by_dialect"] == [{"dialect": "postgresql", "count": 1}]
    assert "重启清零" in s["scope"]


def test_防护快照按租户过滤():
    qcg.record_blocked("t1", "a")
    qcg.record_blocked("t2", "b")
    assert qcg.snapshot("t1")["blocked"] == 1
    assert qcg.snapshot()["blocked"] == 2


def test_prometheus_缺失时镜像计数仍然工作(monkeypatch):
    """`prometheus_client` 缺失 ⇒ 指标对象是 None。大盘不能因此读到 0。"""
    monkeypatch.setattr(qcg, "BLOCKED", None)
    monkeypatch.setattr(qcg, "FAILOPEN", None)
    qcg.record_blocked("t1", "orders")
    assert qcg.snapshot("t1")["blocked"] == 1


# ---- 大盘接线 ----

def test_大盘响应带上耗时与拒绝量(monkeypatch):
    from octoever.api import routes_crud_stats as R

    query_perf.record("t1", 4200, sql="SELECT * FROM big_table", datasource="ds1")
    qcg.record_blocked("t1", "big_table")

    class _Agg:
        def dashboard(self):
            return {
                "overview": {}, "daily_trend": [], "top_tables": [],
                "dialect_distribution": [], "cache": {}, "annotations": {},
            }

    monkeypatch.setattr(R, "get_tenant", lambda request: "t1")
    monkeypatch.setattr(R, "get_stats_aggregator", lambda tid: _Agg())

    out = asyncio.run(R.dashboard(SimpleNamespace(scope={"tenant_id": "t1"})))
    perf = out.perf
    assert perf["execution"]["samples"] == 1
    assert perf["execution"]["slow_count"] == 1
    assert perf["execution"]["slow"][0]["sql"] == "SELECT * FROM big_table"
    assert perf["cost_guard"]["blocked"] == 1
    # 🔴 「重启清零」必须出现在响应里 —— 前端靠它，⛔ 别只在代码注释里
    assert "重启清零" in perf["execution"]["scope"]
    assert "重启清零" in perf["cost_guard"]["scope"]


def test_采样模块炸了也不拖挂大盘(monkeypatch):
    """fail-soft：性能块出问题时返回 `available: False`，⛔ 不是整页 500。"""
    from octoever.api import routes_crud_stats as R

    class _Agg:
        def dashboard(self):
            return {
                "overview": {}, "daily_trend": [], "top_tables": [],
                "dialect_distribution": [], "cache": {}, "annotations": {},
            }

    def _boom(*a, **k):
        raise RuntimeError("炸了")

    monkeypatch.setattr(R, "get_tenant", lambda request: "t1")
    monkeypatch.setattr(R, "get_stats_aggregator", lambda tid: _Agg())
    monkeypatch.setattr(query_perf, "snapshot", _boom)

    out = asyncio.run(R.dashboard(SimpleNamespace(scope={"tenant_id": "t1"})))
    assert out.perf == {"available": False}


def test_管线两处执行分支都记了耗时():
    """🔴 只接成功那条 ⇒ 超时/报错的慢查询永远不出现在大盘上，而它们正是最该被看见的。"""
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "src" / "octoever" / "api"
           / "pipeline.py").read_text(encoding="utf-8")
    assert src.count("query_perf.record(tenant_id,") == 2
    assert "P1-4：失败的执行同样进样本" in src


def test_大盘页有耗时与拒绝量两块():
    from pathlib import Path

    raw = (Path(__file__).resolve().parents[1] / "src" / "octoever" / "static"
           / "dashboard.html").read_text(encoding="utf-8")
    assert "data.perf?.execution?.p95_ms" in raw
    assert "data.perf?.cost_guard?.failopen" in raw
    # 🔴 2026-10-25 用户要求删掉「最慢的 10 次查询」明细表（它把上面几块挤窄了）。
    #    数据面**没删**：API 照旧下发 `perf.execution.slow`（见上一条用例），只是不再画在这张大盘上。
    #    ⛔ 别把这两行当成"待补的面"给改回去；要恢复请连同理由一起重写这条用例。
    #
    #    🔴 判据前必须**先剥注释**（`<!-- -->` 与 `/* */`）：页面里两处注释都写着这块的名字
    #    （HTML 里写"2026-10-25 删掉了它"、CSS 里写"那 6 条规则一并删了"）⇒ 不剥注释时
    #    「有没有这个名字」是**恒真**的，删没删都绿。本仓 `false-green-test-traps` 里的老脸。
    html = re.sub(r"<!--.*?-->", "", raw, flags=re.DOTALL)
    html = re.sub(r"/\*.*?\*/", "", html, flags=re.DOTALL)
    assert "最慢的 10 次查询" not in html
    assert "perf-table" not in html
    # 「没采到」≠「0ms」：格式化函数必须有 null 分支
    assert "if (v == null) return '—';" in html


# 变异清单（`scripts/mutate.py` 只跑「判据自带 MUTATIONS」的文件）。
# 每条都在 2026-10-24 实测红并逐字节还原。
MUTATIONS = [
    ("Q1 只接成功分支（失败/超时的慢查询看不见）",
     "src/octoever/api/pipeline.py",
     '                # P1-4：失败的执行同样进样本 —— 「超时 60s 报错」正是最该被看见的慢查询\n'
     '                query_perf.record(tenant_id, (time.perf_counter() - t7) * 1000,\n'
     '                                  sql=gen_result.sql, datasource=datasource_id,\n'
     '                                  question=getattr(req, "question", ""))',
     '                # P1-4：失败的执行同样进样本 —— 「超时 60s 报错」正是最该被看见的慢查询\n'
     '                pass',
     "tests/test_query_perf.py::test_管线两处执行分支都记了耗时"),

    ("Q2 分位退回 round(q*(n-1))（4 个样本的 P50 被抬到第 3 个）",
     "src/octoever/utils/query_perf.py",
     "    idx = max(0, min(len(sorted_vals) - 1, math.ceil(q * len(sorted_vals)) - 1))",
     "    idx = max(0, min(len(sorted_vals) - 1, int(round(q * (len(sorted_vals) - 1)))))",
     "tests/test_query_perf.py::test_记录与分位"),

    ("Q3 按租户过滤失效（每个空间看到全平台的耗时）",
     "src/octoever/utils/query_perf.py",
     '        items = [i for i in items if i["tenant"] == tenant_id]',
     "        pass",
     "tests/test_query_perf.py::test_按租户过滤"),

    ("Q4 慢查询判定从 >= 改成 >（正好卡在判定线上的漏掉）",
     "src/octoever/utils/query_perf.py",
     '    slow = sorted((i for i in items if i["elapsed_ms"] >= slow_ms),',
     '    slow = sorted((i for i in items if i["elapsed_ms"] > slow_ms),',
     "tests/test_query_perf.py::test_慢查询判定含等于_且按耗时倒序_只回前10"),

    ("Q5 SQL 预览不截断（大盘被长 SQL 撑爆）",
     "src/octoever/utils/query_perf.py",
     "SQL_PREVIEW = 300",
     "SQL_PREVIEW = 4000",
     "tests/test_query_perf.py::test_sql_与问题截断_且不落租户以外的字段"),

    ("Q6 防护镜像计数不再累加（prometheus 缺失时大盘恒 0）",
     "src/octoever/utils/query_cost_guard_metrics.py",
     '    _bump("blocked", tenant_id, table)',
     "    pass",
     "tests/test_query_perf.py::test_prometheus_缺失时镜像计数仍然工作"),

    ("Q7 防护快照只回被拦数（『没在拦』被读成『很干净』）",
     "src/octoever/utils/query_cost_guard_metrics.py",
     '        "failopen": sum(f.values()),',
     '        "failopen": 0,',
     "tests/test_query_perf.py::test_防护快照两块都在"),

    ("Q8 防护快照不按租户过滤",
     "src/octoever/utils/query_cost_guard_metrics.py",
     '        return {k: v for k, v in d.items() if not tenant_id or k[0] == tenant_id}',
     "        return dict(d)",
     "tests/test_query_perf.py::test_防护快照按租户过滤"),

    ("Q9 大盘不接 perf 块",
     "src/octoever/api/routes_crud_stats.py",
     '        data["perf"] = {\n'
     '            "execution": query_perf.snapshot(tenant_id),\n'
     '            "cost_guard": _qcg.snapshot(tenant_id),\n'
     '        }',
     '        data["perf"] = {}',
     "tests/test_query_perf.py::test_大盘响应带上耗时与拒绝量"),

    ("Q10 性能块不再 fail-soft（采样一炸整页 500）",
     "src/octoever/api/routes_crud_stats.py",
     '        data["perf"] = {"available": False}',
     '        data["perf"] = {}',
     "tests/test_query_perf.py::test_采样模块炸了也不拖挂大盘"),

    ("Q11 耗时缺样本时显示 0 ms（『没采到』被读成『很快』）",
     "src/octoever/static/dashboard.html",
     "      if (v == null) return '—';",
     "      if (v == null) return '0 ms';",
     "tests/test_query_perf.py::test_大盘页有耗时与拒绝量两块"),

    ("Q12 把删掉的「最慢的 10 次查询」明细表贴回去（用户已明确不要它）",
     "src/octoever/static/dashboard.html",
     "见 utils/query_perf.py）⇒ 以后要恢复，照原样贴回 chart-grid 末尾即可。 -->",
     '见 utils/query_perf.py）⇒ 以后要恢复，照原样贴回 chart-grid 末尾即可。 -->\n'
     '          <div class="perf-table-wrap"></div>',
     "tests/test_query_perf.py::test_大盘页有耗时与拒绝量两块"),
]
