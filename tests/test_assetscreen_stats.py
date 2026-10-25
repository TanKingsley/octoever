"""数据资产大屏 BFF（`GET /api/v1/stats/assetscreen`）的判据。

### 为什么单独一组

「独立资产大屏」不是全局大屏的第 13 块 —— 它换的是**主题**：资产台账是主语，
运营量退到背景。数据面因此是一个独立端点，但**沿用同一套块级四态纪律**：
`ok` 才带 `data`；`disabled` / `error` 必须带原因且**没有 `data`**
（否则页面上会被画成「0 张表 / 0 条血缘」，治理方会据此以为治理没开工）。

### 口径纪律

- 资产 / 治理缺项 / 数据源 / 语义四块**直接复用** `stats_bigscreen` 的同一批函数；
- 分级 / 标注 / 血缘 / 访问控制 / 增量五块只数已有 store 或台账行，⛔ 本文件不新造业务口径。
- 🔴 **未分级 ≠ 公开**：分级块只报已分级计数（见 `_as_levels` docstring）。

### 与全局大屏的差异

- 没有 `denied` 块（治理计数与资产台账同属空间内登录用户可见的态势）；
- 缓存键仍带角色（与兄弟端点同形态，见 `_assetscreen_cache` 上方注释）。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

JWT_SECRET = "test-secret-for-assetscreen-0123456789"
URL = "/api/v1/stats/assetscreen"
BLOCKS = {"assets", "governance", "datasource", "semantic",
          "levels", "annotations", "lineage", "access", "growth"}


def _token(username: str, role: str, tenant_id: str) -> str:
    import octoever.config as _config

    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore

    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    return create_token(username, tenant_id, role)


def _client(role: str, tenant_id: str):
    from fastapi.testclient import TestClient

    from octoever.main import app

    name = f"as_{tenant_id}_{role}"
    return TestClient(app, headers={"Authorization": f"Bearer {_token(name, role, tenant_id)}"})


@pytest.fixture(autouse=True)
def _reset_cache():
    """服务端缓存是进程级的：不清掉，前一条用例的结果会漏进下一条。"""
    from octoever.api import routes_crud_stats as mod

    mod._assetscreen_cache.clear()
    yield
    mod._assetscreen_cache.clear()


@pytest.fixture
def stores(tmp_path, monkeypatch):
    """四个治理 store 全部指向临时根 —— 绝不写仓库里的 `data/`。

    ⚠️ `_as_access` 里是**函数内** `from ... import`（`load_policy` / `get_rls_store`），
    所以补丁必须打在**它们所属模块**的全局名上，而不是 `routes_crud_stats` 上。
    """
    import octoever.utils.column_acl as cl
    import octoever.utils.column_annotations as ca
    import octoever.utils.data_levels as dl
    import octoever.utils.rls_policy as rp

    ns = SimpleNamespace(project_root=tmp_path)
    monkeypatch.setattr(dl, "settings", ns)
    monkeypatch.setattr(dl, "_level_stores", {})
    monkeypatch.setattr(ca, "settings", ns)
    monkeypatch.setattr(ca, "_STORES", {})

    acl_path = tmp_path / "column_acl.json"
    rls_path = tmp_path / "rls.json"
    real_acl, real_rls = cl.ColumnAclStore, rp.RlsPolicyStore
    monkeypatch.setattr(cl, "get_acl_store",
                        lambda tid="default", path=None: real_acl(tid, path=acl_path))
    monkeypatch.setattr(rp, "get_rls_store",
                        lambda tid="default": real_rls(tid, path=rls_path))
    return SimpleNamespace(tmp=tmp_path, acl=real_acl, rls=real_rls,
                           acl_path=acl_path, rls_path=rls_path)


def test_块集合完整且空台账是合法的_0(monkeypatch):
    """空空间：九块都是 `ok`，资产总数是 **0**（合法的 0，不是 `—`）。

    ⚠️ 「台账为空」与「模块没开通 / 取数失败」必须分开：前者是真实的 0，
    后者是「没有数」。把后者画成 0 是本屏最贵的错。

    变异：`blocks[key] = {"status": "error", …}` 改成 ok + 空数据 ⇒ 第二条用例红。
    """
    # 语义块读真实 store（空）⇒ 0；其余块读空台账 / 空配置 ⇒ 0。
    body = _client("admin", "as_empty").get(URL).json()
    assert set(body["blocks"]) == BLOCKS, body["blocks"].keys()
    for key, blk in body["blocks"].items():
        assert blk["status"] == "ok", (key, blk)
        assert "data" in blk, (key, "ok 的块必须带 data")
    assert body["blocks"]["assets"]["data"]["total"] == 0
    assert body["blocks"]["levels"]["data"]["labeled"] == 0
    # 增量**零填充**：14 天每天都有一条，值都是整数（0 也是数）。
    daily = body["blocks"]["growth"]["data"]["daily"]
    assert len(daily) == 14, daily
    assert all(isinstance(x["new"], int) for x in daily), daily


def test_语义块跟随问答模块_没开就是_disabled(monkeypatch):
    """语义层属于问答模块：模块没开 ⇒ `disabled` + 原因，⛔ 不是 0 个指标。

    变异：把语义块的 `"status": "disabled"` 改成 `"ok"`（MA8）⇒ 本用例红。
    """
    from octoever.utils import tenant_features

    monkeypatch.setattr(tenant_features, "is_enabled", lambda tid, m: m != "nl2sql")
    body = _client("admin", "as_off").get(URL).json()

    blk = body["blocks"]["semantic"]
    assert blk["status"] == "disabled", blk
    assert "模块未开通" in blk["detail"]
    assert "data" not in blk, "模块没开却还带着数字 —— 页面上会被画成 0"
    assert body["blocks"]["assets"]["status"] == "ok", "一个模块没开不该连坐其他块"


def test_一块取数失败不拖垮整屏(monkeypatch):
    """单块抛异常 ⇒ 该块 `error` + 原因、**没有 data**；其余块照常 `ok`。

    变异：`blocks[key] = {"status": "error", …}` 改成 `{"status": "ok", "data": {}}`（MA1）
    ⇒ 本用例红。
    """
    from octoever.api import routes_crud_stats as mod

    def _boom(tenant_id: str) -> dict:
        raise RuntimeError("分级文件读不了")

    monkeypatch.setattr(mod, "_as_levels", _boom)
    body = _client("admin", "as_err").get(URL).json()

    blk = body["blocks"]["levels"]
    assert blk["status"] == "error", blk
    assert "分级文件读不了" in blk["detail"]
    assert "data" not in blk
    assert body["blocks"]["assets"]["status"] == "ok"
    assert body["blocks"]["lineage"]["status"] == "ok"


def test_缓存按租户隔离且_fresh_能绕过():
    """同一租户 15s 内复用缓存；`?fresh=true` 当场重算。

    变异：`_assetscreen_cache[cache_key] = …` 改成常量键（MA2）⇒ 跨租户段红；
         `if not fresh:` 改成 `if True:`（MA3）⇒ fresh 段红。
    """
    from datetime import datetime

    from octoever.models.base import get_meta_session
    from octoever.models.catalog import DataAsset

    tid_a, tid_b = "as_cache_a", "as_cache_b"
    session = get_meta_session()
    try:
        session.query(DataAsset).filter(
            DataAsset.tenant_id.in_([tid_a, tid_b])).delete(synchronize_session=False)
        session.add(DataAsset(id="ascach01", tenant_id=tid_a, datasource_id="d1",
                              table_name="t1", owner="a", first_seen_at=datetime.now()))
        session.add_all([
            DataAsset(id="ascach02", tenant_id=tid_b, datasource_id="d2",
                      table_name="x1", owner="b"),
            DataAsset(id="ascach03", tenant_id=tid_b, datasource_id="d2",
                      table_name="x2", owner="b"),
        ])
        session.commit()
    finally:
        session.close()

    ca = _client("admin", tid_a)
    assert ca.get(URL).json()["blocks"]["assets"]["data"]["total"] == 1
    assert ca.get(URL).json()["blocks"]["assets"]["data"]["total"] == 1, "缓存没生效"

    # 再插一行：不带 fresh 仍是 1（读缓存），带 fresh 变 2。
    session = get_meta_session()
    try:
        session.add(DataAsset(id="ascach04", tenant_id=tid_a, datasource_id="d1",
                              table_name="t2", owner="a"))
        session.commit()
    finally:
        session.close()
    assert ca.get(URL).json()["blocks"]["assets"]["data"]["total"] == 1
    assert ca.get(URL + "?fresh=true").json()["blocks"]["assets"]["data"]["total"] == 2

    # 另一个租户不受 A 的缓存影响。
    assert _client("admin", tid_b).get(URL).json()["blocks"]["assets"]["data"]["total"] == 2


def test_资产血缘增量只聚本租户_喂真行():
    """直接查 ORM 的三块喂真行（⛔ 不用桩）—— 漏 `tenant_id` 会把别的空间的数搬上屏且全绿。

    变异：血缘查询去掉租户过滤（MA4）⇒ 本用例红；
         增长块去掉租户过滤 ⇒ 本用例红。
    """
    from datetime import datetime, timedelta

    from octoever.api import routes_crud_stats as mod
    from octoever.models.base import get_meta_session
    from octoever.models.catalog import DataAsset
    from octoever.models.catalog import DataLineageEdge as LE

    tid_a, tid_b = "as_agg_a", "as_agg_b"
    now = datetime.now()
    session = get_meta_session()
    try:
        session.query(DataAsset).filter(
            DataAsset.tenant_id.in_([tid_a, tid_b])).delete(synchronize_session=False)
        session.query(LE).filter(
            LE.tenant_id.in_([tid_a, tid_b])).delete(synchronize_session=False)
        session.add_all([
            DataAsset(id="asagg001", tenant_id=tid_a, datasource_id="d1", table_name="t1",
                      owner="甲", first_seen_at=now),
            DataAsset(id="asagg002", tenant_id=tid_a, datasource_id="d1", table_name="t2",
                      owner="", first_seen_at=now - timedelta(days=3)),
            DataAsset(id="asagg003", tenant_id=tid_b, datasource_id="d2", table_name="t3",
                      owner="乙", first_seen_at=now),
            LE(id="asle0001", tenant_id=tid_a, from_ref="crawl:s1", to_ref="asset:t1",
               ref_key="k1", edge_kind="crawl_landing", status="active"),
            LE(id="asle0002", tenant_id=tid_a, from_ref="asset:t1", to_ref="asset:t2",
               ref_key="k2", edge_kind="manual", status="stale"),
            LE(id="asle0003", tenant_id=tid_b, from_ref="crawl:s9", to_ref="asset:t3",
               ref_key="k3", edge_kind="crawl_landing", status="active"),
        ])
        session.commit()
    finally:
        session.close()

    assert mod._bs_assets(tid_a)["total"] == 2
    assert mod._bs_assets(tid_b)["total"] == 1

    g = mod._as_growth(tid_a)
    assert g["window_new"] == 2, g
    assert g["today_new"] == 1, g

    ln = mod._as_lineage(tid_a)
    assert ln["total"] == 2, ln
    assert ln["active"] == 1 and ln["stale"] == 1, ln
    assert ln["by_kind"] == {"crawl_landing": 1, "manual": 1}, ln
    assert mod._as_lineage(tid_b)["total"] == 1, "血缘把别的租户的边数进来了"


def test_分级只数已分级_未分级绝不算公开(stores):
    """`_as_levels`：只数有标签的列；名字随数据下发（前端不抄一份映射）。

    变异：`"labeled": sum(counts.values())` 改成 `0`（MA7）⇒ 本用例红。
    """
    from octoever.api import routes_crud_stats as mod
    from octoever.utils.data_levels import get_levels_store

    store = get_levels_store("as_lv")
    store.set_level("orders", "phone", "sensitive", by="admin")
    store.set_level("orders", "amount", "internal", by="admin")
    store.set_level("users", "id_card", "core", by="admin")
    store.set_level("users", "nickname", "public", by="admin")
    # 没打标签的列**不出现**在任何一级里（未分级 ≠ public）。
    out = mod._as_levels("as_lv")
    assert out["labeled"] == 4, out
    assert out["tables"] == 2, out
    by_key = {i["key"]: i for i in out["items"]}
    assert by_key["sensitive"] == {"key": "sensitive", "name": "敏感", "count": 1}
    assert by_key["core"]["count"] == 1 and by_key["public"]["count"] == 1
    assert sum(i["count"] for i in out["items"]) == out["labeled"]


def test_字段标注覆盖与体检问题数(stores):
    """`_as_annotations`：逐字段数 description / enum / range 覆盖，并带 lint 问题数。

    变异：`if rec.get("enum_values"):` 改成 `if True:`（MA6）⇒ 本用例红。
    """
    from octoever.api import routes_crud_stats as mod
    from octoever.utils.column_annotations import get_annotations_store

    store = get_annotations_store("as_ann")
    store.set_column("orders", "status", {
        "description": "订单状态", "enum_values": ["paid", "unpaid"], "range": None})
    store.set_column("orders", "amount", {
        "description": "", "enum_values": None, "range": {"min": "0", "max": "999"}})
    out = mod._as_annotations("as_ann")
    assert out["tables"] == 1 and out["fields"] == 2, out
    assert out["with_description"] == 1, out
    assert out["with_enum"] == 1, out
    assert out["with_range"] == 1, out
    assert isinstance(out["lint_issues"], int)


def test_访问控制计数_损坏策略不是_0(stores):
    """`_as_access`：同表多条规则只算一张表；停用的 RLS 规则不计入生效数；
    列级策略**损坏时抛错**（由端点翻成 `error`），⛔ 不是「0 条规则」。
    """
    from octoever.api import routes_crud_stats as mod
    from octoever.utils.column_acl import AclPolicy, AclRule
    from octoever.utils.rls_policy import RlsPolicy, RlsRule

    acl_store = stores.acl("as_acc", path=stores.acl_path)
    acl_store.save(AclPolicy(enabled=True, rules=[
        AclRule(id="r1", datasource="d1", db="dw", table="orders", column="phone",
                allow_roles=["admin"]),
        AclRule(id="r2", datasource="d1", db="dw", table="orders", column="amount",
                allow_roles=["admin"]),
    ]), by="tester")
    rls_store = stores.rls("as_acc", path=stores.rls_path)
    rls_store.save(RlsPolicy(enabled=True, rules=[
        RlsRule(id="q1", table="orders", column="region", op="=", source="user_attr",
                datasource="d1", key="region"),
        RlsRule(id="q2", table="orders", column="owner", op="=", source="user",
                datasource="d1", enabled=False),
    ]), by="tester")

    out = mod._as_access("as_acc")
    assert out["acl"]["rules"] == 2 and out["acl"]["tables"] == 1, out
    assert out["acl"]["enabled"] is True and out["acl"]["broken"] is False
    assert out["rls"]["rules"] == 1, "停用的规则不该计入生效数"
    assert out["rls"]["tables"] == 1, out
    assert out["rls"]["broken"] is False

    # 损坏的列级策略：抛错（端点会翻成块级 error），⛔ 不是 0。
    stores.acl_path.write_text("{ not json", encoding="utf-8")
    from octoever.utils.column_acl import ColumnAclError

    with pytest.raises(ColumnAclError):
        mod._as_access("as_acc")


MUTATIONS = [
    ("MA1 资产大屏取数失败回 ok + 空数据（静默的 0）",
     "src/octoever/api/routes_crud_stats.py",
     ('            logger.warning("资产大屏：%s 取数失败：%s", key, result)\n'
      '            blocks[key] = {"status": "error", "detail": str(result)[:160]}'),
     ('            logger.warning("资产大屏：%s 取数失败：%s", key, result)\n'
      '            blocks[key] = {"status": "ok", "data": {}}'),
     "tests/test_assetscreen_stats.py::test_一块取数失败不拖垮整屏"),

    ("MA2 资产大屏缓存写入键改成常量（跨租户复用别人的数）",
     "src/octoever/api/routes_crud_stats.py",
     "_assetscreen_cache[cache_key] = (time.monotonic() + _BIGSCREEN_TTL, payload)",
     '_assetscreen_cache["shared"] = (time.monotonic() + _BIGSCREEN_TTL, payload)',
     "tests/test_assetscreen_stats.py::test_缓存按租户隔离且_fresh_能绕过"),

    ("MA3 资产大屏 fresh=true 不再绕过缓存（刷新按钮变死按钮）",
     "src/octoever/api/routes_crud_stats.py",
     ("    cache_key = (tenant_id, is_admin)\n"
      "\n"
      "    if not fresh:\n"
      "        hit = _assetscreen_cache.get(cache_key)"),
     ("    cache_key = (tenant_id, is_admin)\n"
      "\n"
      "    if True:\n"
      "        hit = _assetscreen_cache.get(cache_key)"),
     "tests/test_assetscreen_stats.py::test_缓存按租户隔离且_fresh_能绕过"),

    ("MA4 血缘查询去掉租户过滤（把别的空间的血缘搬上屏）",
     "src/octoever/api/routes_crud_stats.py",
     ("            .filter(LE.tenant_id == tenant_id)\n"
      "            .group_by(LE.edge_kind, LE.status)"),
     ("            .filter(LE.tenant_id.isnot(None))\n"
      "            .group_by(LE.edge_kind, LE.status)"),
     "tests/test_assetscreen_stats.py::test_资产血缘增量只聚本租户_喂真行"),

    ("MA5 失联血缘被算成生效（stale 边不再单独统计）",
     "src/octoever/api/routes_crud_stats.py",
     '        if (status or "active") == "stale":',
     "        if False:",
     "tests/test_assetscreen_stats.py::test_资产血缘增量只聚本租户_喂真行"),

    ("MA6 标注覆盖把每列都算成有枚举（覆盖虚高）",
     "src/octoever/api/routes_crud_stats.py",
     '            if rec.get("enum_values"):',
     "            if True:",
     "tests/test_assetscreen_stats.py::test_字段标注覆盖与体检问题数"),

    ("MA7 已分级字段数恒为 0（分级分布画成空）",
     "src/octoever/api/routes_crud_stats.py",
     '        "labeled": sum(counts.values()),',
     '        "labeled": 0,',
     "tests/test_assetscreen_stats.py::test_分级只数已分级_未分级绝不算公开"),

    ("MA8 语义块模块没开仍回 ok（指标 0 被画成真实数据）",
     "src/octoever/api/routes_crud_stats.py",
     ('            # 资产大屏专属的这段原因文案 —— 与全局大屏那处刻意不同（变异装置要求锚点唯一）。\n'
      '            "status": "disabled",'),
     ('            # 资产大屏专属的这段原因文案 —— 与全局大屏那处刻意不同（变异装置要求锚点唯一）。\n'
      '            "status": "ok",'),
     "tests/test_assetscreen_stats.py::test_语义块跟随问答模块_没开就是_disabled"),
]
