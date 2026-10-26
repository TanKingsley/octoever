"""悬挂引用（O-10#3）+ 刷新时的表/列增删（O-10#5）。

**病**：术语 / 指标 / 关联 / 字段标注里的表名列名都是**手写**的。表被删、列改名，配置
不跟着变 —— 它们照旧拼进提示词，模型拿着一个不存在的列去写 SQL。错在生成之后才暴露，
既花了 token 也看不出根因。

**判据**（宁漏不误）：
① 指标默认表不存在 ⇒ `dangling_table`；存在 ⇒ 什么都不报；
② `表.列` 对：前半段是已知表、后半段不是 ⇒ `dangling_column`；
③ 前半段**不是**已知表 ⇒ 一律不判（可能是 `库.表` / 别名 / 巧合）；
④ 关联两端都查；标注的表/列都查（带库前缀的按裸名比）；
⑤ 扫不到 schema ⇒ 一条都不报，**但接口必须回 `scan`**（0 张表 ≠ 没问题）；
⑥ 刷新前后集合差：增删表 / 增删列都报；完全一致 ⇒ `None`。
"""

from __future__ import annotations

import types

import pytest
from fastapi.testclient import TestClient

from octoever.main import app
from octoever.semantic.dangling import check_annotations, check_semantic

SCHEMA = {"orders": {"id", "user_id", "total"}, "users": {"id", "name"}}


def _metric(**kw):
    base = dict(id="m1", name="成交额", default_table="", expr="")
    base.update(kw)
    return types.SimpleNamespace(**base)


def _store(terms=(), metrics=(), relations=()):
    return types.SimpleNamespace(terms=list(terms), metrics=list(metrics),
                                 relations=list(relations))


# ═══════════════════════════════════════════════════════════
# 语义层
# ═══════════════════════════════════════════════════════════

def test_metric_default_table_dangling():
    hits = check_semantic(_store(metrics=[_metric(default_table="orderz")]), SCHEMA)
    assert [h["code"] for h in hits] == ["dangling_table"]
    assert "orderz" in hits[0]["message"]
    # 存在 ⇒ 不报
    assert check_semantic(_store(metrics=[_metric(default_table="`orders`")]), SCHEMA) == []


def test_column_pair_rules():
    hits = check_semantic(_store(metrics=[_metric(expr="SUM(orders.amount)")]), SCHEMA)
    assert [h["code"] for h in hits] == ["dangling_column"]
    # 对的列不报
    assert check_semantic(_store(metrics=[_metric(expr="SUM(orders.total)")]), SCHEMA) == []
    # ③ 前半段不是已知表 ⇒ 不判（可能是库名 / 别名）
    assert check_semantic(_store(metrics=[_metric(expr="SUM(zzz.total)")]), SCHEMA) == []
    # 裸列名不判（与关键字分不开）
    assert check_semantic(_store(metrics=[_metric(expr="SUM(total)")]), SCHEMA) == []


def test_terms_and_relations():
    term = types.SimpleNamespace(id="t1", name="大额单", sql_fragment="orders.amt > 100")
    hits = check_semantic(_store(terms=[term]), SCHEMA)
    assert [h["code"] for h in hits] == ["dangling_column"]

    dead = types.SimpleNamespace(id="r1", name="订单-客户", from_col="orders.user_id",
                                 to_col="customers.id")
    hits = check_semantic(_store(relations=[dead]), SCHEMA)
    assert [h["code"] for h in hits] == ["dangling_table"]
    bad = types.SimpleNamespace(id="r2", name="订单-客户", from_col="orders.buyer_id",
                                to_col="users.id")
    hits = check_semantic(_store(relations=[bad]), SCHEMA)
    assert [h["code"] for h in hits] == ["dangling_column"]


def test_empty_schema_reports_nothing():
    """⑤ schema 为空 ⇒ 一条都不报（判不了就别判）。⚠️ 接口层的 scan 字段负责说真话。"""
    assert check_semantic(_store(metrics=[_metric(default_table="orderz")]), {}) == []


# ═══════════════════════════════════════════════════════════
# 字段标注
# ═══════════════════════════════════════════════════════════

def test_annotation_dangling():
    cfg = {"orders": {"total": {"description": "金额"},
                      "amount": {"description": "已改名的列"}},
           "orderz": {"id": {"description": "整张表没了"}},
           "db.users": {"name": {"description": "带库前缀"}}}
    hits = check_annotations(cfg, SCHEMA)
    codes = {(h["table"], h["column"], h["code"]) for h in hits}
    assert codes == {("orders", "amount", "dangling_column"), ("orderz", "", "dangling_table")}
    # 空 schema ⇒ 不报
    assert check_annotations(cfg, {}) == []


# ═══════════════════════════════════════════════════════════
# ⑥ 刷新前后差集
# ═══════════════════════════════════════════════════════════

def _t(name, cols):
    return types.SimpleNamespace(name=name, columns=[{"name": c} for c in cols])


def test_cached_tables_never_introspects(monkeypatch):
    """基线只读**已在缓存里**的那份 —— 冷缓存时⛔ 不许顺手内省（否则刷新前后同一份数据被比成「全新增」）。"""
    import time

    import octoever.api.deps as deps

    calls = []
    conn = types.SimpleNamespace(
        _schema_cache=None, _schema_cache_at=0.0, _schema_cache_ttl=30.0,
        get_all_tables_info=lambda use_cache=True: calls.append(use_cache) or ["假表"],
    )
    monkeypatch.setattr(deps, "get_connector", lambda *a, **k: conn)
    from octoever.admin.datasource_routes import _cached_tables

    assert _cached_tables("t", "ds", "db") is None and calls == []
    # 过期缓存同样不算基线
    conn._schema_cache = ["旧表"]
    conn._schema_cache_at = time.monotonic() - 100
    assert _cached_tables("t", "ds", "db") is None and calls == []
    # 缓存新鲜 ⇒ 直接给缓存内容，仍然不内省
    conn._schema_cache_at = time.monotonic()
    assert _cached_tables("t", "ds", "db") == ["旧表"] and calls == []


def test_schema_diff():
    from octoever.admin.datasource_routes import _schema_diff

    before = [_t("orders", ["id", "total"]), _t("old_t", ["x"])]
    after = [_t("orders", ["id", "total", "status"]), _t("new_t", ["y"])]
    d = _schema_diff(before, after)
    assert d["added_tables"] == ["new_t"] and d["removed_tables"] == ["old_t"]
    assert d["added_columns"] == {"orders": ["status"]}
    assert d["removed_columns"] == {}
    assert _schema_diff(before, before) is None


# ═══════════════════════════════════════════════════════════
# ⑤ 接口层：scan 必须露出来
# ═══════════════════════════════════════════════════════════

JWT_SECRET = "test-secret-for-dangling-refs-0123456789"
TENANT = "t-dangling"


@pytest.fixture
def client():
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore

    UserStore().create("dang_analyst", "Dang@12345", TENANT, role="analyst")
    tok = create_token("dang_analyst", TENANT, "analyst")
    return TestClient(app, headers={"Authorization": f"Bearer {tok}"})


def test_lint_reports_scan_when_nothing_scanned(client, monkeypatch):
    """扫到 0 张表时必须回 `scan`（界面上「没问题」才不会变成假话）。"""
    import octoever.semantic.dangling as D

    monkeypatch.setattr(D, "collect_schema",
                        lambda tenant: ({}, [{"datasource": "主库", "reason": "未指定库，未扫描"}]))
    r = client.get("/api/v1/column-annotations/lint")
    assert r.status_code == 200
    body = r.json()
    assert body["scan"]["tables"] == 0
    assert body["scan"]["failures"][0]["datasource"] == "主库"


# ═══════════════════════════════════════════════════════════
# 变异清单
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("C1 不查默认表（指标挂在一张已经不存在的表上，一路进提示词）",
     "src/octoever/semantic/dangling.py",
     "        if table and table not in schema:\n"
     "            items.append({\"id\": metric.id, \"name\": metric.name, \"code\": \"dangling_table\",\n",
     "        if False:  # 变异：不查默认表\n"
     "            items.append({\"id\": metric.id, \"name\": metric.name, \"code\": \"dangling_table\",\n",
     "tests/test_dangling_refs.py::test_metric_default_table_dangling"),

    ("C2 前半段不是已知表也开判（库名 / 表别名一律被当成悬挂 = 满屏误报）",
     "src/octoever/semantic/dangling.py",
     "    if table not in schema:\n"
     "        return None  # 前半段不是已知表 ⇒ 可能是库名 / 别名 / 巧合，不判\n",
     "    if table not in schema:\n"
     "        return (\"dangling_table\", f\"表 {table} 不存在\")\n",
     "tests/test_dangling_refs.py::test_column_pair_rules"),

    ("C3 接口不回 scan（0 张表被显示成「没有发现问题」）",
     "src/octoever/api/routes_annotations.py",
     "    return {\"items\": items, \"total\": len(items),\n"
     "            \"scan\": {\"tables\": len(schema), \"failures\": failures}}\n",
     "    return {\"items\": items, \"total\": len(items)}\n",
     "tests/test_dangling_refs.py::test_lint_reports_scan_when_nothing_scanned"),

    ("C5 冷缓存也拿基线（那次读自己内省一遍 ⇒ 刷新前后同一份数据被比成「每张表都是新加的」）",
     "src/octoever/admin/datasource_routes.py",
     "    if cache is None or time.monotonic() - at >= ttl:\n"
     "        return None\n",
     "    if cache is None or time.monotonic() - at >= ttl:\n"
     "        return conn.get_all_tables_info(use_cache=True)\n",
     "tests/test_dangling_refs.py::test_cached_tables_never_introspects"),

    ("C4 刷新差集把「新增列」算漏（表结构变了界面一声不响）",
     "src/octoever/admin/datasource_routes.py",
     "    added_columns = {k: sorted(new[k] - old[k]) for k in new if k in old and new[k] - old[k]}\n",
     "    added_columns = {}  # 变异：不算新增列\n",
     "tests/test_dangling_refs.py::test_schema_diff"),
]
