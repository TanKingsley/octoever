"""语义层导入的**试跑**（O-7 前两段）：`?preview=1` 报「会发生什么」，⛔ 一行都不写库。

## 为什么

导入是批量动作。旧实现直接写库、逐条回 200：一行别名撞了别人的词，也要等到**写完之后**
体检才报出来，那时人已经在用那批数据了。所以要能在不写库的前提下先看结果。

🔴 **预览与真导入共用 `plan_import`**。两套实现必然分叉 —— 预览说「新增 30」，落地只进 23，
用户没法判断是自己的文件有问题还是系统在骗他。

## 判据

① 预览不写库；预览说会新增几条，真导入就真的新增几条；
② 别名撞了库里别的条目 ⇒ 该行**不落库**并逐行报；⛔ 其余行照常导入（一行坏不废整份）；
③ 同一份文件里两行别名互撞 ⇒ 后一行算冲突（只查库里会漏掉这一种）；
④ 悬挂只报警不拦（表可能在别的数据源 / 连接暂时不通）；
⑤ 没扫到表结构 ⇒ 一条悬挂都不报，但 `scan.failures` 必须带出来；
⑥ 按**表头**取列（插一列不会整批错位）；没有「名称」列 ⇒ 一张表记一条错，⛔ 不逐行刷屏。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app
from octoever.semantic.import_plan import parse_workbook, plan_import

JWT_SECRET = "test-secret-for-semantic-import-preview-0123456789"

TERM_HEADER = ["名称", "别名", "定义", "SQL片段", "分组", "标签"]
METRIC_HEADER = ["名称", "别名", "表达式", "默认表", "默认过滤", "格式", "目标值", "分组",
                 "定义", "发布", "可见角色"]


@pytest.fixture
def client():
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore

    UserStore().create("prev_analyst", "Prev@12345", "default", role="analyst")
    tok = create_token("prev_analyst", "default", "analyst")
    return TestClient(app, headers={"Authorization": f"Bearer {tok}"})


@pytest.fixture
def store():
    from octoever.semantic.store import get_semantic_store

    st = get_semantic_store("default")
    st.terms, st.metrics, st.relations = [], [], []
    st.term_folders, st.metric_folders = [], []
    st._loaded = True
    yield st
    st.terms, st.metrics, st.relations = [], [], []
    st._loaded = True


@pytest.fixture(autouse=True)
def fixed_schema(monkeypatch):
    """导入默认按「一个已知表 orders」评估悬挂；需要「扫不到」的用例自己再改。"""
    import octoever.semantic.dangling as D

    monkeypatch.setattr(D, "collect_schema",
                        lambda tenant: ({"orders": {"id", "total"}}, []))
    yield


def _xlsx(terms=(), metrics=(), term_header=None, metric_header=None):
    import io

    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "术语"
    ws.append(term_header if term_header is not None else TERM_HEADER)
    for t in terms:
        ws.append(list(t))
    ws2 = wb.create_sheet("指标")
    ws2.append(metric_header if metric_header is not None else METRIC_HEADER)
    for m in metrics:
        ws2.append(list(m))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _metric(name, aliases="", expr="SUM(orders.total)", table="orders"):
    return (name, aliases, expr, table, "", "", "", "营收", "", "是", "")


def _term(name, aliases=""):
    return (name, aliases, "", "", "", "")


def _post(client, data, preview=False):
    url = "/api/v1/semantic/import" + ("?preview=1" if preview else "")
    return client.post(url, files={"file": ("s.xlsx", data, "application/vnd.ms-excel")})


# ─────────────────────────── ① 试跑不写库 ───────────────────────────

def test_preview_writes_nothing_and_matches_real_import(client, store):
    data = _xlsx(terms=[_term("订单量"), _term("客单价")], metrics=[_metric("销售额")])

    d = _post(client, data, preview=True).json()
    assert d["status"] == "preview"
    assert d["add"] == {"terms": 2, "metrics": 1}
    assert len(store.terms) == 0 and len(store.metrics) == 0     # 🔴 一行都没写

    real = _post(client, data).json()
    assert real["imported"] == d["add"]                          # 预告 = 实际
    assert len(store.terms) == 2 and len(store.metrics) == 1


# ─────────────────────────── ②③ 冲突 ───────────────────────────

def test_alias_conflict_blocks_only_that_row(client, store):
    store.add_term("收入", aliases="营业额")
    data = _xlsx(terms=[_term("净收入", aliases="营业额"),   # ← 撞了
                        _term("客户数")])

    d = _post(client, data, preview=True).json()
    assert d["add"]["terms"] == 1
    assert len(d["conflicts"]) == 1
    assert d["conflicts"][0]["row"] == 2 and "营业额" in d["conflicts"][0]["message"]

    real = _post(client, data).json()
    assert real["imported"]["terms"] == 1
    assert [t.name for t in store.terms] == ["收入", "客户数"]    # 冲突行没落库


def test_conflict_inside_the_same_file(client, store):
    data = _xlsx(terms=[_term("活跃客户"), _term("活跃用户", aliases="活跃客户")])
    d = _post(client, data, preview=True).json()
    assert d["add"]["terms"] == 1 and len(d["conflicts"]) == 1
    assert d["conflicts"][0]["row"] == 3
    assert "文件第 2 行" in d["conflicts"][0]["message"]


# ─────────────────────────── ④⑤ 悬挂 ───────────────────────────

def test_dangling_is_reported_not_blocked(client, store):
    data = _xlsx(metrics=[_metric("坏指标", table="orderz")])
    d = _post(client, data, preview=True).json()
    assert d["add"]["metrics"] == 1                              # ⛔ 不拦
    assert [x["code"] for x in d["dangling"]] == ["dangling_table"]
    assert d["dangling"][0]["row"] == 2


def test_nothing_scanned_says_so(client, store, monkeypatch):
    import octoever.semantic.dangling as D

    monkeypatch.setattr(D, "collect_schema",
                        lambda tenant: ({}, [{"datasource": "主库", "reason": "未指定库，未扫描"}]))
    d = _post(client, _xlsx(metrics=[_metric("坏指标", table="orderz")]), preview=True).json()
    assert d["dangling"] == []                                   # 判不了就别判
    assert d["scan"]["tables"] == 0
    assert d["scan"]["failures"][0]["datasource"] == "主库"       # 但必须说出来


# ─────────────────────────── ⑥ 按表头取列 ───────────────────────────

def test_columns_are_read_by_header_not_position():
    import io

    import openpyxl

    header = ["备注"] + METRIC_HEADER[:5] + ["备注2"] + METRIC_HEADER[5:]
    row = ["x", "销售额", "", "SUM(orders.total)", "orders", "", "y",
           "", "", "营收", "", "是", "z"]
    wb = openpyxl.load_workbook(io.BytesIO(_xlsx(metrics=[row], metric_header=header)))
    parsed = parse_workbook(wb)
    item = parsed["metrics"][0]
    assert item["name"] == "销售额" and item["expr"] == "SUM(orders.total)"
    assert item["default_table"] == "orders" and item["published"] is True


def test_missing_name_column_reports_once_per_sheet():
    wb = __import__("openpyxl").load_workbook(__import__("io").BytesIO(
        _xlsx(terms=[("a",)], term_header=["标题", "别名"])))
    parsed = parse_workbook(wb)
    assert parsed["terms"] == []
    assert [e["code"] for e in parsed["errors"]] == ["no_name_column"]

    report, decisions = plan_import(_FakeStore(), parsed, {"orders": {"total"}})
    assert report["errors"] and decisions == []


class _FakeStore:
    terms: list = []
    metrics: list = []


# ─────────────────────────── 变异清单 ───────────────────────────

MUTATIONS = [
    ("P1 试跑也写库（预览改坏了数据，用户以为只是看一眼）",
     "src/octoever/api/routes_semantic.py",
     "    if preview:\n        return {\"status\": \"preview\", **report}\n",
     "    if False:  # 变异：试跑也往下走去写库\n        return {\"status\": \"preview\", **report}\n",
     "tests/test_semantic_import_preview.py::test_preview_writes_nothing_and_matches_real_import"),

    ("P2 不查别名冲突（撞词的行照常落库，模型拿到两个同义口径）",
     "src/octoever/semantic/import_plan.py",
     "            if hits:\n",
     "            if False:  # 变异：不查冲突\n",
     "tests/test_semantic_import_preview.py::test_alias_conflict_blocks_only_that_row"),

    ("P3 只查库里、不查文件内（同一份文件里两行互撞放行）",
     "src/octoever/semantic/import_plan.py",
     "                other = claimed.get(form.lower())\n                if other:\n",
     "                other = claimed.get(form.lower())\n                if False:  # 变异：不查文件内重复\n",
     "tests/test_semantic_import_preview.py::test_conflict_inside_the_same_file"),

    ("P4 丢掉 scan.failures（0 张表被读成「没有悬挂」）",
     "src/octoever/semantic/import_plan.py",
     "        \"scan\": {\"tables\": len(schema), \"failures\": list(failures or [])},\n",
     "        \"scan\": {\"tables\": len(schema), \"failures\": []},\n",
     "tests/test_semantic_import_preview.py::test_nothing_scanned_says_so"),
]
