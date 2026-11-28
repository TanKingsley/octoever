"""大屏「受害人地域分布」的判据 —— 建 SQL / 归并口径 / 端点状态。

## 为什么这组判据值得存在

这个功能的失败形态**全是静默的**：

1. 地址匹配不上时把它们丢掉 ⇒ 地图上每块都有数、看起来"覆盖全市"，其实是假的；
2. 表不存在时返回 0 人 ⇒ 屏上写着"今日 0 人"，没人知道是没数据还是没接通；
3. 旧区名（下城区 / 江干区）不归并 ⇒ 那批案件凭空消失。

⇒ 本文件的核心不是"数字对不对"，而是**三种"没有数"必须长得不一样**：
`disabled` / `denied` / `error` 各自带原因，⛔ 都不能画成 `ok` + 0。

## 装置说明

纯函数部分（建 SQL / 归并）直接判；端点部分用 `TestClient` 走真路由，
只把**地图包**与**取数**两处接缝换掉（`map_registry.get_pack` / `curated_exec.run_sql`）——
地图包在 `data/` 下不入库（CI 没有），取数要业务库（CI 也没有）。
"""

from __future__ import annotations

from datetime import date

import pytest

from octoever.utils import victim_geo

JWT_SECRET = "test-secret-for-victim-geo-0123456789"
URL = "/api/v1/stats/bigscreen/geo"

#: 三个区足够覆盖三种情况：有数 / 没数 / 旧区名归并
PACK = {
    "key": "3301", "city": "杭州市", "province": "浙江省",
    "districts": {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "西湖区"}},
        {"type": "Feature", "properties": {"name": "上城区"}},
        {"type": "Feature", "properties": {"name": "拱墅区"}},
        {"type": "Feature", "properties": {"name": "钱塘区"}},
        {"type": "Feature", "properties": {"name": "bad'name"}},   # 非法：会被过滤
    ]},
}


# ── 纯函数：区县名单 ────────────────────────────────────────────────


def test_district_names_filters_unsafe_and_keeps_order():
    names = victim_geo.district_names(PACK)
    assert names == ["西湖区", "上城区", "拱墅区", "钱塘区"]
    assert victim_geo.district_names(None) == []
    assert victim_geo.district_names({}) == []


# ── 纯函数：建 SQL ──────────────────────────────────────────────────


def test_build_sql_groups_by_case_and_filters_deleted():
    sql = victim_geo.build_sql(["西湖区", "上城区"])
    assert "FROM case_victim" in sql
    assert "GROUP BY" in sql
    assert "COALESCE(delete_mark, 0) = 0" in sql
    # 匹配不上的必须落空串 ⇒ 归并时能认出来单列，⛔ 不是并进第一个区
    assert "ELSE '' END" in sql
    assert "SUM(loss_money)" in sql


def test_build_sql_puts_legacy_aliases_before_base_names():
    """「江干区下沙街道」必须判成钱塘区而不是上城区 —— 顺序反了不报错，只是数错。"""
    sql = victim_geo.build_sql(["西湖区", "上城区", "钱塘区"])
    assert sql.index("下沙") < sql.index("江干区")
    assert sql.index("江干区") < sql.index("上城区")


def test_build_sql_time_window_only_when_days_positive():
    assert "report_time" not in victim_geo.build_sql(["西湖区"], days=0)
    sql = victim_geo.build_sql(["西湖区"], days=30, today=date(2026, 11, 7))
    assert "report_time >= '2026-10-08'" in sql


def test_build_sql_refuses_empty_names():
    with pytest.raises(ValueError):
        victim_geo.build_sql([])


# ── 纯函数：归并 ───────────────────────────────────────────────────


def test_summarize_fills_zero_and_keeps_unmatched_separate():
    rows = [["西湖区", 3, 1200.0], ["", 2, 500.0], ["上城区", 1, 100.5]]
    out = victim_geo.summarize(rows, ["西湖区", "上城区", "余杭区"])

    by_name = {d["name"]: d for d in out["districts"]}
    assert [d["name"] for d in out["districts"]] == ["西湖区", "上城区", "余杭区"]
    assert by_name["西湖区"] == {"name": "西湖区", "victims": 3, "amount": 1200.0}
    # 名单里有、数据里没有 ⇒ 显式 0（地图可以把"0"与"不可用"分开画）
    assert by_name["余杭区"]["victims"] == 0
    # 🔴 匹配不上的必须单列，且不计入任何区
    assert out["unmatched"] == {"victims": 2, "amount": 500.0}
    assert out["matched"]["victims"] == 4
    assert out["total"]["victims"] == 6
    assert "unknown_districts" not in out


def test_summarize_reports_unknown_district_names():
    """数据里出现名单外的区名 ⇒ 计入 unmatched，但**名字要报出来**（名单对不上）。"""
    out = victim_geo.summarize([["滨江区", 1, 10.0]], ["西湖区"])
    assert out["unmatched"]["victims"] == 1
    assert out["unknown_districts"] == ["滨江区"]


def test_summarize_handles_null_amount():
    out = victim_geo.summarize([["西湖区", 2, None]], ["西湖区"])
    assert out["districts"][0]["amount"] == 0.0


def test_is_missing_object_does_not_swallow_real_errors():
    assert victim_geo.is_missing_object("(1146, \"Table 'x.case_victim' doesn't exist\")")
    assert victim_geo.is_missing_object("Unknown column 'address' in 'field list'")
    assert not victim_geo.is_missing_object("Lost connection to MySQL server")
    assert not victim_geo.is_missing_object("")


# ── 端点 ───────────────────────────────────────────────────────────


def _token(username: str, role: str, tenant_id: str) -> str:
    import octoever.config as _config

    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore

    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    return create_token(username, tenant_id, role)


def _client(role: str, tenant_id: str, username: str = ""):
    from fastapi.testclient import TestClient

    from octoever.main import app

    name = username or f"vg_{tenant_id}_{role}"
    return TestClient(app, headers={"Authorization": f"Bearer {_token(name, role, tenant_id)}"})


@pytest.fixture(autouse=True)
def _reset_cache():
    from octoever.api import routes_crud_stats as mod

    mod._geo_cache.clear()
    yield
    mod._geo_cache.clear()


def _patch(monkeypatch, *, pack=PACK, result=None):
    from octoever.utils import curated_exec, map_registry

    monkeypatch.setattr(map_registry, "get_pack", lambda key: pack)
    calls: list[str] = []

    async def _run_sql(tenant_id, username, role, sql, **kw):
        calls.append(sql)
        return result if result is not None else {
            "ok": True, "status": 200, "rows": [["西湖区", 3, 1200.0], ["", 2, 500.0]],
            "columns": ["district", "victims", "amount"], "row_count": 2,
            "execution_error": None, "detail": "", "rls_applied": False,
        }

    monkeypatch.setattr(curated_exec, "run_sql", _run_sql)
    return calls


def test_endpoint_ok_shape_and_unmatched(monkeypatch):
    calls = _patch(monkeypatch)
    r = _client("user", "vg_ok_tenant").get(URL)
    assert r.status_code == 200
    body = r.json()

    assert body["status"] == "ok"
    assert body["city"]["city"] == "杭州市"
    assert {d["name"] for d in body["districts"]} == {"西湖区", "上城区", "拱墅区", "钱塘区"}
    assert body["unmatched"]["victims"] == 2
    assert body["total"]["victims"] == 5
    assert body["as_of"]
    # 只跑一条聚合 SQL，⛔ 不是"拉全表再在 Python 里匹配"
    assert len(calls) == 1 and "GROUP BY" in calls[0]


def test_endpoint_missing_pack_is_disabled_not_zero(monkeypatch):
    _patch(monkeypatch, pack=None)
    body = _client("user", "vg_nopack").get(URL).json()
    assert body["status"] == "disabled"
    assert "districts" not in body, "不可用时⛔ 不许带 data —— 前端会把它画成 0"


def test_endpoint_missing_table_is_disabled_not_error(monkeypatch):
    _patch(monkeypatch, result={
        "ok": False, "status": 200, "rows": [], "columns": [], "row_count": 0,
        "execution_error": "(1146, \"Table 'octoever.case_victim' doesn't exist\")",
        "detail": "执行失败", "rls_applied": False,
    })
    body = _client("user", "vg_notable").get(URL).json()
    assert body["status"] == "disabled"
    assert "case_victim" in body["detail"]
    assert "districts" not in body


def test_endpoint_rls_denied_is_reported_as_denied(monkeypatch):
    _patch(monkeypatch, result={
        "ok": False, "status": 403, "rows": [], "columns": [], "row_count": 0,
        "execution_error": None, "detail": "行级权限拒绝：越权读取", "rls_applied": True,
    })
    body = _client("user", "vg_denied").get(URL).json()
    assert body["status"] == "denied"
    assert "districts" not in body


def test_endpoint_real_failure_is_error(monkeypatch):
    _patch(monkeypatch, result={
        "ok": False, "status": 200, "rows": [], "columns": [], "row_count": 0,
        "execution_error": "Lost connection to MySQL server", "detail": "执行失败",
        "rls_applied": False,
    })
    body = _client("user", "vg_error").get(URL).json()
    assert body["status"] == "error"


def test_endpoint_cache_key_includes_identity(monkeypatch):
    """🔴 不同用户的行级规则不同 ⇒ 缓存⛔ 不能跨人复用。"""
    calls = _patch(monkeypatch)
    # 同一个租户、两个用户：只差身份，最能证明键里有身份
    client_a = _client("user", "vg_cache", username="vg_cache_user_a")
    client_b = _client("user", "vg_cache", username="vg_cache_user_b")
    client_a.get(URL)
    client_a.get(URL)          # 第二次命中缓存
    client_b.get(URL)          # 换人 ⇒ 必须重新取数
    assert len(calls) == 2


# ── 第二种口径：source=case（案发地址，研判总览用） ──────────────────
#
# 🔴 这不是"同一张图的另一个参数"，是**另一列、另一个问题**：
#    victim = 受害人住哪（case_victim.address）；case = 案子发生在哪（case_info.crime_address）。
#    两者口径不同，⛔ 不能互相解释；默认值必须是 victim（大屏那条老调用逐字不变）。


def test_case_source_builds_sql_on_case_table():
    spec = victim_geo.SOURCES["case"]
    sql = victim_geo.build_sql(
        ["西湖区"], table=spec["table"], region_col=spec["region"],
        amount_col=spec["amount"], delete_col=spec["delete"], time_col=spec["time"])
    assert "FROM case_info" in sql
    assert "crime_address LIKE '%西湖区%'" in sql
    assert "SUM(total_loss_money)" in sql
    assert "delete_mark" in sql


def test_default_source_still_victim_untouched():
    """不带 source 的老调用（大屏）必须**逐字**还是原来那条 SQL。"""
    sql = victim_geo.build_sql(["西湖区"])
    assert "FROM case_victim" in sql and "address LIKE" in sql, sql
    assert "loss_money" in sql


def test_unknown_source_is_400():
    """未知 source ⇒ 400。表列名会被拼进 SQL ⇒ ⛔ 绝不接受自由传参。"""
    from octoever.main import app
    from fastapi.testclient import TestClient

    r = _client("user", "vg_badsrc").get(URL + "?source=nope")
    assert r.status_code == 400, r.text
    assert "source" in r.json()["detail"]


def test_case_source_endpoint_uses_case_spec(monkeypatch):
    calls = _patch(monkeypatch)
    body = _client("user", "vg_case_src").get(URL + "?source=case").json()
    assert body["status"] == "ok"
    assert body["source"]["region"] == "crime_address"
    assert body["source"]["label"] == "案发地址"
    assert "FROM case_info" in calls[0], calls[0]


def test_cache_key_includes_source(monkeypatch):
    """🔴 缓存键漏了 source ⇒ 案发地那张图会拿到受害人那张图的数字，且**不报错**。"""
    calls = _patch(monkeypatch)
    client = _client("user", "vg_src_key")
    client.get(URL + "?source=case")
    client.get(URL)              # 换口径 ⇒ 必须重新取数
    assert len(calls) == 2, calls


MUTATIONS = [
    ("VG1 案发地口径读成了受害人那一列（两列混用，数字全错但不报错）",
     "src/octoever/utils/victim_geo.py",
     '"case": {"table": CASE_TABLE, "region": CASE_REGION_COL,',
     '"case": {"table": CASE_TABLE, "region": DEFAULT_REGION_COL,',
     "tests/test_victim_geo.py::test_case_source_builds_sql_on_case_table"),

    ("VG2 未知 source 不再 400（表列名被拼进 SQL 的注入面）",
     "src/octoever/api/routes_crud_stats.py",
     "    spec = victim_geo.SOURCES.get(source)\n"
     "    if spec is None:\n"
     "        raise HTTPException(status_code=400,\n"
     """                            detail=f"未知的 source：{source}（只认 {'/'.join(sorted(victim_geo.SOURCES))}）")\n""",
     "    spec = victim_geo.SOURCES.get(source) or victim_geo.SOURCES[\"victim\"]\n",
     "tests/test_victim_geo.py::test_unknown_source_is_400"),

    ("VG3 缓存键漏了 source（两种口径互相串数）",
     "src/octoever/api/routes_crud_stats.py",
     "    cache_key = (tenant_id, username, role, city, days, source)  # 🔴 含 source，见 docstring",
     "    cache_key = (tenant_id, username, role, city, days)",
     "tests/test_victim_geo.py::test_cache_key_includes_source"),
]
