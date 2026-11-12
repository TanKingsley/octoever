"""全局大屏 BFF（`GET /api/v1/stats/bigscreen`）的判据 —— 批 1 ~ 批 4。

### 为什么这组判据值得存在

大屏最容易出、又最难被发现的错**不是崩溃，而是把「没有数」画成 `0`**：
模块没开通、某块取数失败、调用者无权 —— 三种情况在页面上都会长成「今天 0 次」，
运营会据此判断「今天没人用」。⇒ 本文件的核心判据是**块级状态**：
`ok` 的块才允许带 `data`；`disabled` / `error` 必须带原因、且**没有 `data` 键**。

### 口径纪律

每个块都调用该模块现有页面的同一个聚合函数（提取那份已抽成
`extraction_stats_overview`）。这里**不判数字对不对**，只判「是否原样转发」与
「单块失败是否隔离」—— 数字口径由各模块自己的用例守，大屏不另造一份。

### 权限

数据面对**空间内登录用户**开放（中间件统一要求登录，匿名 401）；**成本 / 操作审计 /
通知**三块只给 admin / super_admin，其余角色拿到块级 `denied` + 原因（⛔ 不是 403：
那会让普通用户连业务块也看不到）。页面壳匿名可达（`middleware/tenant.py::_PUBLIC_EXACT`）。
🔴 服务端缓存键必须带「是否管理员」—— 同一租户两种角色的块集合不同。
"""

from __future__ import annotations

import logging
import re
import threading
import time
from pathlib import Path

import pytest

JWT_SECRET = "test-secret-for-bigscreen-0123456789"
URL = "/api/v1/stats/bigscreen"
BLOCKS = {"nl2sql", "crawl", "extraction", "agent", "quality", "semantic",
          "cost", "alerts", "assets", "governance", "audit", "datasource"}


def _token(username: str, role: str, tenant_id: str) -> str:
    import octoever.config as _config

    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore

    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    return create_token(username, tenant_id, role)


def _client(role: str, tenant_id: str):
    """按 `(角色, 租户)` 造客户端 —— 用户名带租户，避免同一用户名被先建的租户钉住。"""
    from fastapi.testclient import TestClient

    from octoever.main import app

    name = f"bs_{tenant_id}_{role}"
    return TestClient(app, headers={"Authorization": f"Bearer {_token(name, role, tenant_id)}"})


@pytest.fixture(autouse=True)
def _reset_bigscreen_cache():
    """服务端缓存是**进程级**的：不清掉，前一条用例的结果会漏进下一条（租户同名时）。"""
    from octoever.api import routes_crud_stats as mod

    mod._bigscreen_cache.clear()
    yield
    mod._bigscreen_cache.clear()


def _const(key: str):
    def _fn(tenant_id: str) -> dict:
        return {"block": key, "tenant": tenant_id}

    return _fn


def _stub_blocks(monkeypatch, **overrides) -> None:
    """把十二个块全换成常量，只留下被这条用例盯着的那个（⛔ 别让真实存储混进来）。"""
    from octoever.api import routes_crud_stats as mod

    for key in BLOCKS:
        monkeypatch.setattr(mod, f"_bs_{key}", overrides.get(key) or _const(key))


def test_页面壳匿名可达_漏登记就是401白屏():
    """`/bigscreen` 必须在 `_PUBLIC_EXACT` 里 —— 否则匿名进站先被 401，永远走不到页面。

    ⚠️ 这一条与上面那条**不重叠**：上面判数据面收口，这条判页面壳可达。两者漏任何一个
    的表现完全不同（401 白屏 vs 点进去 403），而都只在浏览器里才看得见。

    变异：把 `_PUBLIC_EXACT` 里的 `"/bigscreen"` 改成别的串（M5）⇒ 本用例红。
    """
    from fastapi.testclient import TestClient

    from octoever.main import app

    r = TestClient(app).get("/bigscreen")
    assert r.status_code == 200, f"页面壳不是匿名可达：{r.status_code}"
    assert 'id="bigscreen-app"' in r.text
    assert "stats/bigscreen" in r.text


def test_普通角色能看大屏但三块_denied(monkeypatch):
    """空间内**登录用户都能进大屏**；成本 / 操作审计 / 通知三块回 `denied`。

    🔴 为什么不再 403：整屏 403 会让普通用户连「本空间今天采集成功多少」都看不到，
    而他们要看的正是这些业务块；真正敏感的只有成本、操作审计、通知三块。
    🔴 为什么 `denied` **不能带 `data`**：给了空对象，前端就会画成「今天 0 元 / 0 条操作」，
    与「无权查看」是**完全相反**的结论（这正是本文件开头那条纪律的第三个来源）。
    🔴 三块**连取数都不该发生**：这里用会炸的桩验证，denied 的块被跳过。

    变异：`denied` 那段换成 `{"status": "ok", "data": {}}`（M14）⇒ 本用例红。
    """
    from fastapi.testclient import TestClient

    from octoever.main import app

    def _boom(tenant_id: str) -> dict:
        raise AssertionError("无权查看的块不该被取数")

    _stub_blocks(monkeypatch, cost=_boom, alerts=_boom, audit=_boom)

    for role in ("viewer", "editor", "analyst"):
        r = _client(role, "bs_deny").get(URL)
        assert r.status_code == 200, f"{role} 进不了大屏：{r.status_code}"
        body = r.json()
        for key, label in (("cost", "成本"), ("alerts", "通知"), ("audit", "操作审计")):
            blk = body["blocks"][key]
            assert blk["status"] == "denied", (role, key, blk)
            assert label in blk["detail"], (role, key, "没告诉用户为什么看不到")
            assert "data" not in blk, f"{role} 的 {key} 块带着数据 —— 会被画成 0"
        others = BLOCKS - {"cost", "alerts", "audit"}
        assert all(body["blocks"][k]["status"] == "ok" for k in others), \
            "三块 denied 连坐了其他块"

    # 匿名仍然进不来（页面壳可达 ≠ 数据可达）。
    assert TestClient(app).get(URL).status_code == 401


def test_缓存按角色分开_普通用户的结果不会漏给管理员(monkeypatch):
    """同一租户**先普通用户、后管理员**：管理员拿到的必须是完整块，⛔ 不是缓存里的 denied。

    🔴 为什么要单独一条：缓存键若只按租户，普通用户先打开大屏（15s 内）再让管理员刷新，
    管理员会看到三块「仅管理员可查看」—— 权限没越界，但**功能像是坏了**，
    而两种角色的数据都在同一个进程里，这种顺序依赖在单测里不写就永远发现不了。

    变异：`cache_key = (tenant_id, is_admin)` 改成 `cache_key = tenant_id`（M13）⇒ 本用例红。
    """
    calls: list[bool] = []

    def _cost(tenant_id: str) -> dict:
        calls.append(True)
        return {"total_cost": 1.0}

    _stub_blocks(monkeypatch, cost=_cost)

    viewer = _client("viewer", "bs_role").get(URL).json()
    assert viewer["blocks"]["cost"]["status"] == "denied"
    assert calls == [], "普通用户那次就把成本取数了"

    admin = _client("admin", "bs_role").get(URL).json()
    assert admin["blocks"]["cost"]["status"] == "ok", admin["blocks"]["cost"]
    assert admin["blocks"]["cost"]["data"] == {"total_cost": 1.0}
    assert calls == [True], "管理员没取数 —— 命中了普通用户那张缓存"


def test_admin_与_super_admin_都能看且十二块齐全(monkeypatch):
    """管理员拿到十二块、每块 `status=ok`，且每块拿到的是**调用者自己的租户**。

    变异：把 `_require_admin` 改成只认 super_admin ⇒ admin 那条红。
    """
    _stub_blocks(monkeypatch)
    r = _client("admin", "bs_ok").get(URL)
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["tenant_id"] == "bs_ok"
    assert body["window_days"] == 7
    assert body["as_of"], "没给数据时间 —— 页面顶部只能显示「—」"
    assert set(body["blocks"]) == BLOCKS, "块集合变了（页面会少一块 / 多一块）"
    for key, blk in body["blocks"].items():
        assert blk["status"] == "ok", (key, blk)
        assert blk["data"]["block"] == key
        assert blk["data"]["tenant"] == "bs_ok", f"{key} 块拿到的是别的租户的数据"

    assert _client("super_admin", "bs_sa").get(URL).status_code == 200


def test_模块未开通是_disabled_而不是_0(monkeypatch):
    """🔴 模块关闭回 `disabled` + 原因，**不能**回 `0` 也不能带 `data`。

    变异：把 `blocks[key] = {"status": "disabled", …}` 改成 `"ok"`（M2）⇒ 本用例红。
    """
    _stub_blocks(monkeypatch)
    from octoever.utils import tenant_features

    monkeypatch.setattr(tenant_features, "is_enabled", lambda tid, m: m != "crawl")

    body = _client("admin", "bs_off").get(URL).json()
    blk = body["blocks"]["crawl"]
    assert blk["status"] == "disabled", blk
    assert "模块未开通" in blk["detail"]
    assert "data" not in blk, "模块没开却还带着数字 —— 页面上会被画成 0"
    assert body["blocks"]["nl2sql"]["status"] == "ok", "一个模块没开不该连坐其他块"


def test_质量块不可用是_disabled_而不是_0(monkeypatch):
    """评估表缺失 / 还没建集 ⇒ 「问答正确率」**没有数**，⛔ 不能画成 0%。

    `quality_summary` 用 `available: False` 表达这一点（它自己的口径就是这样），
    BFF 必须把它翻成块级 `disabled`，否则前端拿到的是一块 `status=ok` 的空数据，
    卡片上就会显示 `—`（还是好的）而折线图会被画成 0% 的正确率（致命的那个）。
    同时判：质量块跟随问答模块 —— 模块没开时一样是 `disabled`。

    变异：把 `elif key == "quality" and … result.get("available") is False:` 判据废掉
         （M6）⇒ 本用例第一段红。
    """
    _stub_blocks(monkeypatch, quality=lambda tid: {"available": False, "reason": "评估表尚未建立"})
    blk = _client("admin", "bs_q").get(URL).json()["blocks"]["quality"]
    assert blk["status"] == "disabled", blk
    assert "评估表尚未建立" in blk["detail"], "不可用的原因没带给前端"
    assert "data" not in blk, "不可用却带着数据 ⇒ 前端会把「没有正确率」画成 0%"

    from octoever.utils import tenant_features

    monkeypatch.setattr(tenant_features, "is_enabled", lambda tid, m: m != "nl2sql")
    blocks = _client("admin", "bs_qoff").get(URL).json()["blocks"]
    for key in ("quality", "semantic"):
        assert blocks[key]["status"] == "disabled", f"问答模块没开，{key} 块不该单独绿着"
        assert "模块未开通" in blocks[key]["detail"]


def test_一块取数失败不拖垮整屏(monkeypatch):
    """单块抛异常 ⇒ 该块 `error` + 原因，其余块照常 `ok`，HTTP 仍 200。

    变异：失败分支改成 `{"status": "ok", "data": {}}`（M3）⇒ 本用例红。
    """

    def _boom(tenant_id: str) -> dict:
        raise RuntimeError("cost store down")

    _stub_blocks(monkeypatch, cost=_boom)
    r = _client("admin", "bs_err").get(URL)
    assert r.status_code == 200, "单块失败就把整屏打成 500 —— 大屏会整页空白"
    blocks = r.json()["blocks"]
    assert blocks["cost"]["status"] == "error"
    assert "cost store down" in blocks["cost"]["detail"], "失败原因没带给前端"
    assert "data" not in blocks["cost"]
    assert all(blocks[k]["status"] == "ok" for k in BLOCKS - {"cost"})


def test_缓存按租户隔离且_fresh_能绕过(monkeypatch):
    """服务端短缓存：同租户第二次命中；**不同租户绝不共用**；`fresh=true` 绕过读缓存。

    变异：把缓存写入键改成常量（`_bigscreen_cache["shared"]`，M1）⇒ 本用例红；
          `if not fresh:` 改成 `if True:`（M4）⇒ 最后一段红。
    """
    calls: list[str] = []

    def _nl2sql(tenant_id: str) -> dict:
        calls.append(tenant_id)
        return {"tenant": tenant_id, "n": len(calls)}

    _stub_blocks(monkeypatch, nl2sql=_nl2sql)
    a = _client("admin", "bs_a")
    b = _client("admin", "bs_b")

    first = a.get(URL).json()
    assert first["blocks"]["nl2sql"]["data"]["tenant"] == "bs_a"
    assert calls == ["bs_a"]

    again = a.get(URL).json()
    assert calls == ["bs_a"], "15s 内重复请求没走缓存"
    assert again["as_of"] == first["as_of"]

    other = b.get(URL).json()
    assert other["blocks"]["nl2sql"]["data"]["tenant"] == "bs_b", "缓存跨租户复用了"
    assert calls == ["bs_a", "bs_b"]

    a.get(URL + "?fresh=true")
    assert calls == ["bs_a", "bs_b", "bs_a"], "fresh=true 没有绕过缓存"


def test_资产审计与治理只聚本租户():
    """`_bs_assets` / `_bs_governance` / `_bs_audit` 的租户过滤 —— 喂真行，⛔ 不用桩。

    ⚠️ 为什么这条不能省：上面那些用例把块函数整个换成了常量，**看不见 SQL**。
    资产 / 治理 / 审计是唯三直接查 ORM 的块 —— 漏掉 `tenant_id` 过滤就会把别的空间的
    表数、缺项数、操作数搬到大屏上，而且**全绿**。审计的写入路径已核过：`AuditLog.log()`
    写的就是 `audit_log` 这张表（不是 JSON），所以这里查 ORM 与用户中心的读面同源。

    变异：资产查询去掉租户过滤（M7）、治理查询去掉租户过滤（M10）、
         审计去掉租户过滤（M8）⇒ 本用例红。
    """
    from datetime import datetime

    from octoever.api import routes_crud_stats as mod
    from octoever.models.base import get_meta_session
    from octoever.models.catalog import DataAsset
    from octoever.models.utilities import AuditLogEntry as AL

    tid_a, tid_b = "bs_agg_a", "bs_agg_b"

    def _clear(session):
        session.query(DataAsset).filter(
            DataAsset.tenant_id.in_([tid_a, tid_b])).delete(synchronize_session=False)
        session.query(AL).filter(
            AL.tenant_id.in_([tid_a, tid_b])).delete(synchronize_session=False)
        session.commit()

    session = get_meta_session()
    try:
        _clear(session)
        now = datetime.now()
        session.add_all([
            DataAsset(id="bsag0001", tenant_id=tid_a, datasource_id="ds1",
                      table_name="t1", asset_type="table", owner="张三"),
            DataAsset(id="bsag0002", tenant_id=tid_a, datasource_id="ds1",
                      table_name="t2", asset_type="view", owner=""),
            DataAsset(id="bsag0003", tenant_id=tid_b, datasource_id="ds2",
                      table_name="t3", asset_type="table", owner=""),
            AL(id="bsau0001", tenant_id=tid_a, timestamp=now, user="u1", action="登录", detail=""),
            AL(id="bsau0002", tenant_id=tid_a, timestamp=now, user="u2", action="查询", detail=""),
            AL(id="bsau0003", tenant_id=tid_b, timestamp=now, user="u9", action="登录", detail=""),
        ])
        session.commit()
    finally:
        session.close()

    try:
        a = mod._bs_assets(tid_a)
        assert a == {"total": 2, "by_type": {"table": 1, "view": 1}, "owned": 1,
                     "owner_rate": 50.0, "datasource_count": 1}, a

        g = mod._bs_governance(tid_a)
        assert g == {"total": 2, "no_owner": 1, "no_description": 2,
                     "deprecated": 0, "missing": 0}, g
        assert mod._bs_governance(tid_b)["total"] == 1, "治理缺项把别的租户的表数进来了"

        au = mod._bs_audit(tid_a)
        assert au["today_total"] == 2, au
        assert au["active_users"] == 2
        assert sum(au["by_category"].values()) == 2, au["by_category"]
        assert len(au["recent"]) == 2

        assert mod._bs_audit(tid_b)["today_total"] == 1, "审计把别的租户的操作数进来了"
    finally:
        session = get_meta_session()
        try:
            _clear(session)
        finally:
            session.close()


def test_语义块规模与累计命中(monkeypatch, tmp_path):
    """`_bs_semantic`：懒加载 + 累计计数。喂**真指标行**与真统计文件。

    🔴 为什么值得一条：`SemanticStore` 是懒加载的，漏 `ensure_loaded()` ⇒ 大屏永远
    「语义指标 0」且**没有任何报错**（本屏最怕的假零）；而命中统计是**无时间戳的累计计数器**，
    「累计」这个措辞只能从真实形状上确认，⛔ 不能写成「今日」。

    变异：删掉 `store.ensure_loaded()`（M9）⇒ 指标数/已发布数变 0，本用例红。
    """
    import json
    from types import SimpleNamespace

    from octoever.api import routes_crud_stats as mod
    from octoever.models.base import get_meta_session
    from octoever.models.semantic import SemanticMetric as SM
    from octoever.semantic.store import _stores

    tid = "bs_sem_a"

    def _clear(session):
        session.query(SM).filter(SM.tenant_id == tid).delete(synchronize_session=False)
        session.commit()

    session = get_meta_session()
    try:
        _clear(session)
        session.add_all([
            SM(id="bsm00001", tenant_id=tid, name="成交额", published=True),
            SM(id="bsm00002", tenant_id=tid, name="草稿指标", published=False),
        ])
        session.commit()
    finally:
        session.close()
    # 进程级缓存：别让别的用例留下的空 store 挡住这一条。
    _stores.pop(tid, None)

    (tmp_path / "data" / tid).mkdir(parents=True)
    (tmp_path / "data" / tid / "semantic_stats.json").write_text(
        json.dumps({"bsm00001": 3, "bsm00002": 1}), encoding="utf-8")
    # `Settings.project_root` 是**只读 property** ⇒ 只能替换本模块看到的那个对象，
    # 不能 setattr 到 settings 实例上（会抛 AttributeError）。
    monkeypatch.setattr(mod, "settings", SimpleNamespace(project_root=tmp_path))

    try:
        out = mod._bs_semantic(tid)
        assert out["metrics"] == 2, out
        assert out["published"] == 1, out
        assert out["hit_total"] == 4, out
        assert out["hit_items"] == 2, out
        assert out["top"][0] == {"name": "成交额", "count": 3}, out["top"]
    finally:
        monkeypatch.undo()
        _stores.pop(tid, None)
        session = get_meta_session()
        try:
            _clear(session)
        finally:
            session.close()


def test_智能体块转发未完成原因且只聚本租户():
    """`_bs_agent`：未完成原因**原样转发**（含条数），且只统计本租户。

    🔴 为什么值得一条：面板上的横条画的就是这些**原文**。漏掉 `tenant_id` 过滤，
    别的空间的失败原因会直接挂到本空间的屏上；把 `reasons` 写成空列表，
    面板就永远显示「没有未完成的轮次」—— 两种都**不会报错**，只会安静地说反话。

    变异：`overview(tenant_id=tenant_id, days=1)` 去掉租户过滤（M11）、
         返回里 `"reasons": reasons` 改成 `"reasons": []`（M12）⇒ 本用例红。
    """
    from datetime import datetime

    from octoever.api import routes_crud_stats as mod
    from octoever.models.agent import AgentTurn as AT
    from octoever.models.base import get_meta_session

    tid_a, tid_b = "bs_ag_a", "bs_ag_b"
    reason_a = "已达到最大工具调用轮次（8/8）"
    reason_b = "模型调用失败：upstream 502"

    def _clear(session):
        session.query(AT).filter(
            AT.tenant_id.in_([tid_a, tid_b])).delete(synchronize_session=False)
        session.commit()

    now = datetime.now()
    session = get_meta_session()
    try:
        _clear(session)
        session.add_all([
            AT(id="bsat00000001", tenant_id=tid_a, conversation_id="bsc000000001", seq=1,
               created_at=now, unfinished=reason_a, iters=8, max_iters=8,
               total_timeout_ms=300000),
            AT(id="bsat00000002", tenant_id=tid_a, conversation_id="bsc000000001", seq=2,
               created_at=now, unfinished=reason_a, iters=8, max_iters=8,
               total_timeout_ms=300000),
            AT(id="bsat00000003", tenant_id=tid_b, conversation_id="bsc000000002", seq=1,
               created_at=now, unfinished=reason_b, iters=2, max_iters=8,
               total_timeout_ms=300000),
        ])
        session.commit()
    finally:
        session.close()

    try:
        out = mod._bs_agent(tid_a)
        assert [r["text"] for r in out["reasons"]] == [reason_a], out["reasons"]
        assert out["reasons"][0]["count"] == 2, out["reasons"]
        assert out["totals"]["turns"] == 2, out["totals"]
        assert out["totals"]["unfinished"] == 2
        # 脚注要读的两个数：空 trace ⇒ 0 次调用、0 失败（是真零，不是缺键）
        assert out["tools"]["calls"] == 0, out["tools"]
        assert out["tools"]["fail_ratio"] == 0.0
    finally:
        session = get_meta_session()
        try:
            _clear(session)
        finally:
            session.close()



# ══ 可配置布局（2026-11-07，空间级）══════════════════════════════════════════════
# 🔴 三条判据：① 缺键 / 畸形 ⇒ 默认布局（fail-open，布局坏掉不该一屏空白）；
#             ② 读面谁都能看，写面仅管理员（布局是全空间共享的）；
#             ③ 写面严格（400），⛔ 不"尽量修好再存"。


def _ensure_tenant(tenant_id: str) -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant

    session = get_meta_session()
    try:
        if not session.query(Tenant).filter(Tenant.tenant_id == tenant_id).first():
            session.add(Tenant(tenant_id=tenant_id, name=tenant_id, database_url=""))
            session.commit()
    finally:
        session.close()


def test_大屏布局_缺键回落默认_普通用户只读():
    from octoever.utils.bigscreen_layout_store import WIDGETS, default_layout

    tid = "bs_layout_default"
    _ensure_tenant(tid)
    c = _client("user", tid)
    r = c.get("/api/v1/stats/bigscreen/layout")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["widgets"] == default_layout()
    assert body["can_edit"] is False
    # 组件目录由服务端下发 —— 前端 ⛔ 不另抄一份名单。
    assert [w["key"] for w in body["catalog"]] == [w["key"] for w in WIDGETS]
    # 写面仅管理员：普通用户点保存必须被拒（⛔ 不是悄悄只对自己生效）。
    r = c.put("/api/v1/stats/bigscreen/layout",
              json={"widgets": [{"key": "numbers", "size": "md"}]})
    assert r.status_code == 403


def test_大屏布局_管理员可保存_顺序与尺寸都落库():
    from octoever.utils.bigscreen_layout_store import default_layout

    tid = "bs_layout_admin"
    _ensure_tenant(tid)
    c = _client("admin", tid)
    assert c.get("/api/v1/stats/bigscreen/layout").json()["widgets"] == default_layout()

    widgets = [{"key": "crawl_trend", "size": "xl"}, {"key": "numbers", "size": "sm"}]
    r = c.put("/api/v1/stats/bigscreen/layout", json={"widgets": widgets})
    assert r.status_code == 200, r.text
    assert r.json()["widgets"] == widgets
    # 再读一遍（**换一台屏也读到同一份** ⇒ 这就是「空间级」而不是本机缓存）。
    body = c.get("/api/v1/stats/bigscreen/layout").json()
    assert body["widgets"] == widgets
    assert body["can_edit"] is True


def test_大屏布局_写面严格校验_畸形一律400且不落库():
    from octoever.utils.bigscreen_layout_store import default_layout

    tid = "bs_layout_bad"
    _ensure_tenant(tid)
    c = _client("admin", tid)
    bad = [
        [],                                                      # 空屏不是合法意图
        [{"key": "not_a_widget", "size": "md"}],                 # 白名单外
        [{"key": "numbers", "size": "huge"}],                    # 尺寸档外
        [{"key": "numbers"}, {"key": "numbers", "size": "lg"}],  # 重复
        [{"key": "numbers"}],                                    # 缺 size（读面回落默认 ≠ 写面放行）
        "not-a-list",
    ]
    for widgets in bad:
        r = c.put("/api/v1/stats/bigscreen/layout", json={"widgets": widgets})
        assert r.status_code == 400, (widgets, r.text)
    # 被拒的那几次没有留下半份布局。
    assert c.get("/api/v1/stats/bigscreen/layout").json()["widgets"] == default_layout()


# ══ 取数块：耗时可见 + 并发上界（2026-11-12）══════════════════════════════════
# 起因：用户问「大屏为啥刷新特别慢」。拆出来是两件事 ——
#   ① 12 个块一次性全放出去，每个块各自开一条元库连接，把同页面的小接口挤在队列里；
#   ② 慢的是哪个块**没有任何观测**，只能靠人手工计时。
# 判据分别钉这两条。

def test_每块耗时挂进_payload_没取数的块不写_0(monkeypatch):
    """`ok` 的块带 `ms`；`denied`（没取数）的块⛔ 不带。

    🔴 为什么不能给 denied 写 0：0 读起来是「很快」，而它们**根本没跑**。
    与「把没有数画成 0」是同一条纪律。

    变异：`timings` 无条件写进 blocks（M18）⇒ 最后一段红。
    """
    _stub_blocks(monkeypatch)
    body = _client("user", "bs_ms").get(URL).json()
    blocks = body["blocks"]
    ok_keys = [k for k in BLOCKS if blocks[k]["status"] == "ok"]
    assert ok_keys, "一个 ok 块都没有，这条用例什么都没测到"
    for k in ok_keys:
        assert isinstance(blocks[k].get("ms"), int), (k, blocks[k])
    for k in ("cost", "alerts", "audit"):
        assert blocks[k]["status"] == "denied"
        assert "ms" not in blocks[k], "没取数的块写了耗时 ⇒ 页面上会被读成「很快」"


def test_取数块并发有上界且确实在并发(monkeypatch):
    """12 个块不能一次性全放出去；但也不能被我改成串行。

    ① 观测峰值 ≤ `_BLOCK_CONCURRENCY`（上界生效）；
    ② 峰值 > 1（**仍然并发** —— 串行会让冷加载慢一个数量级，是比慢更糟的"修法"）。

    变异：`async with sem:` 去掉（M19）⇒ ① 红。
    """
    from octoever.api import routes_crud_stats as mod

    live = 0
    peak = 0
    lock = threading.Lock()

    def _slow(key):
        def _fn(tenant_id):
            nonlocal live, peak
            with lock:
                live += 1
                peak = max(peak, live)
            try:
                time.sleep(0.05)
                return {"block": key}
            finally:
                with lock:
                    live -= 1
        return _fn

    for key in BLOCKS:
        monkeypatch.setattr(mod, f"_bs_{key}", _slow(key))
    monkeypatch.setattr(mod, "_BLOCK_CONCURRENCY", 3)
    r = _client("admin", "bs_conc").get(URL)
    assert r.status_code == 200, r.text
    assert peak <= 3, f"并发上界没生效：峰值 {peak}"
    assert peak > 1, "块被串行化了 —— 大屏会比原来慢一个数量级"


def test_慢块记一条_warning(monkeypatch, caplog):
    """块超过 `_BLOCK_SLOW_MS` 要自己喊 —— 否则「谁慢」还是只能靠人拆。

    变异：warning 那行删掉（M22）⇒ 本用例红。
    """
    from octoever.api import routes_crud_stats as mod

    monkeypatch.setattr(mod, "_BLOCK_SLOW_MS", 0.0)
    _stub_blocks(monkeypatch)
    with caplog.at_level(logging.WARNING, logger=mod.__name__):
        _client("admin", "bs_slowlog").get(URL)
    assert [r for r in caplog.records if "大屏块慢" in r.getMessage()], \
        "块慢却没有任何日志 —— 下次还是只能靠人手工计时"


# ══ 布局读路径：⛔ 不在读上拿行锁（2026-11-12）══════════════════════════════

def test_布局读路径走只读入口_不拿行锁(monkeypatch):
    """布局是**纯读**：⛔ 不能借 `_get_config`（它对租户行加 `FOR UPDATE` 写锁）。

    🔴 判据用「把写入口换成会炸的桩」，**不是看 SQL**：SQLite 会忽略 `FOR UPDATE`，
    编译出来的语句里根本没这四个字 ⇒ 看 SQL 的用例在默认测试库上是**恒绿**的。

    变异：`_read_config` 改回 `_get_config`（M20）⇒ 本用例红。

    ⚠️ 桩**只能记账、不能抛异常**：`load_layout` 是 fail-open 的，异常会被吞成
    默认布局，用例就恒绿了（第一版就是这么假绿的）。
    """
    from octoever.utils import bigscreen_layout_store as mod

    writes: list[str] = []

    def _record(self, session, tenant_id):
        writes.append(tenant_id)
        return {}

    monkeypatch.setattr(mod.BigscreenLayoutStore, "_get_config", _record)
    assert mod.load_layout("bs_layout_readonly") == mod.default_layout()
    assert writes == [], "读布局走了写入口（会给租户行加行锁）"


def test_布局缓存_保存即失效且返回的是副本(monkeypatch):
    """缓存的三条纪律：读到的改了不污染、保存立刻生效、按租户分开。

    变异：保存后不失效（M21）、直接返回缓存对象（M23）⇒ 本用例红。
    """
    from octoever.utils import bigscreen_layout_store as mod

    tid = "bs_layout_cache"
    _ensure_tenant(tid)
    assert mod.load_layout(tid) == mod.default_layout()   # 冷：读库并填缓存
    second = mod.load_layout(tid)                          # 热：**从缓存返回**
    assert second == mod.default_layout()
    second.append({"key": "numbers", "size": "sm"})        # 调用方改返回值
    assert mod.load_layout(tid) == mod.default_layout(), "缓存把调用方改过的那份给出去了"

    mod.save_layout(tid, [{"key": "numbers", "size": "md"}])
    assert mod.load_layout(tid) == [{"key": "numbers", "size": "md"}], \
        "保存后还读到旧布局 —— 用户会以为没存上"

    # 另一个租户不受影响（缓存按租户分开）。
    assert mod.load_layout("bs_layout_cache_other") == mod.default_layout()


def test_布局读失败不缓存_库恢复后立刻能看到(monkeypatch):
    """库抖一下回落默认没错，但⛔ 不能把「失败」缓存 60 秒。"""
    from octoever.utils import bigscreen_layout_store as mod

    calls: list[str] = []

    def _flaky(self, tenant_id):
        calls.append(tenant_id)
        if len(calls) == 1:
            raise RuntimeError("db down")
        return [{"key": "geo", "size": "xl"}]

    monkeypatch.setattr(mod.BigscreenLayoutStore, "layout", _flaky)
    assert mod.load_layout("bs_layout_flaky") == mod.default_layout()
    assert mod.load_layout("bs_layout_flaky") == [{"key": "geo", "size": "xl"}], \
        "失败被缓存了 —— 库恢复后用户还得等满 TTL"


def test_大屏布局_读面逐元素归一_畸形元素不拖垮整屏():
    from octoever.utils.bigscreen_layout_store import normalize_layout

    assert normalize_layout(None) is None
    assert normalize_layout({"widgets": "x"}) is None
    got = normalize_layout({"widgets": [
        {"key": "numbers", "size": "md"},
        {"key": "nope", "size": "md"},           # 白名单外 ⇒ 跳过
        {"key": "numbers", "size": "xl"},        # 重复 ⇒ 只留第一次
        {"key": "geo", "size": "gigantic"},      # 尺寸坏 ⇒ 回落该组件默认档（xl）
        "junk",                                   # 非 dict ⇒ 跳过
    ]})
    assert got == [{"key": "numbers", "size": "md"},
                   {"key": "geo", "size": "xl"}]


def test_服务端缓存寿命不短于页面轮询间隔():
    """🔴 缓存 TTL 短于 `bigscreen.html` 的自动刷新间隔 ⇒ **每一次**轮询都打穿缓存。

    实测（2026-11-12）：TTL 15s × 页面 30s 轮询 = 大屏开着就每 30 秒把 12 个块全算一遍。
    这不是"命中率低一点"，而是**这个短缓存从来没起过作用**。

    变异：`_BIGSCREEN_TTL = 60.0` 改回 `15.0`（M24）⇒ 本用例红。
    """
    from octoever.api import routes_crud_stats as mod

    html = (Path(mod.__file__).resolve().parents[1] / "static" / "bigscreen.html").read_text(
        encoding="utf-8")
    m = re.search(r"const\s+REFRESH_SECONDS\s*=\s*(\d+(?:\.\d+)?)", html)
    assert m, "bigscreen.html 里找不到 `const REFRESH_SECONDS = N`（改名/改写法了？本判据要跟着改）"
    interval = float(m.group(1))
    assert mod._BIGSCREEN_TTL >= interval, (
        f"服务端缓存 {mod._BIGSCREEN_TTL:g}s 短于页面轮询 {interval:g}s ⇒ 每次自动刷新都打穿缓存")


def test_装配统计聚合器不建语义缓存(monkeypatch):
    """🔴 `get_cache()` 会开 chroma 集合（进程内首次 ~600ms），而聚合器上只有
    `cache_stats()` 用它 —— 大屏 `nl2sql` 块只调 `overview()`/`daily_trend()`，
    一次都不碰缓存，却会替它付这 600ms（还和另外 11 块抢同一个线程池）。

    ⇒ 装配只交**工厂**；`cache_stats()` 才解析，且只解析一次。

    变异：`deps` 改回 `cache=get_cache(tid)`（M25）⇒ 第一段红；
          `cache_stats` 每次都重建（去掉 `_cache_resolved` 的 memo，M26）⇒ 第二段红。
    """
    from octoever.api import deps

    class _Cache:
        def stats(self):
            return {"hits": 7}

    calls: list[str] = []

    def _factory(*a, **k):
        calls.append("built")
        return _Cache()

    monkeypatch.setattr(deps, "get_cache", _factory)
    deps._get_stats_aggregator_cached.cache_clear()
    try:
        agg = deps.get_stats_aggregator("perf-tenant")
        assert calls == [], "装配聚合器时就建了语义缓存（大屏 nl2sql 块白付 600ms）"

        assert agg.cache_stats() == {"enabled": True, "hits": 7}
        assert calls == ["built"], "cache_stats() 没有按需建缓存"
        assert agg.cache_stats() == {"enabled": True, "hits": 7}
        assert calls == ["built"], "缓存统计每调一次就重建一次（应该只解析一次）"
    finally:
        deps._get_stats_aggregator_cached.cache_clear()


MUTATIONS = [
    ("M5 页面壳没登记进 _PUBLIC_EXACT（匿名访问 401 白屏）",
     "src/octoever/middleware/tenant.py",
     '    "/bigscreen",  # 全局大屏页面壳（与 /dashboard 同）：壳里塞不进按租户的信息，',
     '    "/bigscreen-x",  # 全局大屏页面壳（与 /dashboard 同）：壳里塞不进按租户的信息，',
     "tests/test_bigscreen_stats.py::test_页面壳匿名可达_漏登记就是401白屏"),

    ("M1 大屏缓存写入键改成常量（跨租户复用别人的数）",
     "src/octoever/api/routes_crud_stats.py",
     '_bigscreen_cache[cache_key] = (time.monotonic() + _BIGSCREEN_TTL, payload)',
     '_bigscreen_cache["shared"] = (time.monotonic() + _BIGSCREEN_TTL, payload)',
     "tests/test_bigscreen_stats.py::test_缓存按租户隔离且_fresh_能绕过"),

    ("M2 模块未开通回 ok（页面上被画成 0）",
     "src/octoever/api/routes_crud_stats.py",
     '                "status": "disabled",\n'
     '                "detail": f"模块未开通：{MODULE_LABELS.get(module, module)}",',
     '                "status": "ok",\n'
     '                "detail": f"模块未开通：{MODULE_LABELS.get(module, module)}",',
     "tests/test_bigscreen_stats.py::test_模块未开通是_disabled_而不是_0"),

    ("M3 取数失败回 ok + 空数据（静默的 0）",
     "src/octoever/api/routes_crud_stats.py",
     'blocks[key] = {"status": "error", "detail": str(result)[:160]}',
     'blocks[key] = {"status": "ok", "data": {}}',
     "tests/test_bigscreen_stats.py::test_一块取数失败不拖垮整屏"),

    ("M4 fresh=true 不再绕过缓存（手动刷新按钮变成死按钮）",
     "src/octoever/api/routes_crud_stats.py",
     "    if not fresh:",
     "    if True:",
     "tests/test_bigscreen_stats.py::test_缓存按租户隔离且_fresh_能绕过"),

    ("M6 质量块 available=False 仍回 ok（正确率被画成 0%）",
     "src/octoever/api/routes_crud_stats.py",
     '        elif key == "quality" and isinstance(result, dict) and result.get("available") is False:',
     "        elif False:",
     "tests/test_bigscreen_stats.py::test_质量块不可用是_disabled_而不是_0"),

    ("M7 资产台账去掉租户过滤（把别的空间的表数搬上大屏）",
     "src/octoever/api/routes_crud_stats.py",
     "            .filter(DataAsset.tenant_id == tenant_id)\n"
     "            .group_by(DataAsset.asset_type).all()",
     "            .filter(DataAsset.tenant_id.isnot(None))\n"
     "            .group_by(DataAsset.asset_type).all()",
     "tests/test_bigscreen_stats.py::test_资产审计与治理只聚本租户"),

    ("M8 今日操作去掉租户过滤（把别的空间的操作数搬上大屏）",
     "src/octoever/api/routes_crud_stats.py",
     "            session.query(AL.action, AL.user)\n"
     "            .filter(AL.tenant_id == tenant_id, AL.timestamp >= start)\n"
     "            .all()",
     "            session.query(AL.action, AL.user)\n"
     "            .filter(AL.timestamp >= start)\n"
     "            .all()",
     "tests/test_bigscreen_stats.py::test_资产审计与治理只聚本租户"),

    ("M10 资产治理缺项去掉租户过滤（把别的空间的缺项搬上大屏）",
     "src/octoever/api/routes_crud_stats.py",
     "                .filter(DataAsset.tenant_id == tenant_id, *conds)",
     "                .filter(*conds)",
     "tests/test_bigscreen_stats.py::test_资产审计与治理只聚本租户"),

    ("M9 语义层漏 ensure_loaded（指标数永远是 0，且无报错）",
     "src/octoever/api/routes_crud_stats.py",
     "    store.ensure_loaded()\n",
     "",
     "tests/test_bigscreen_stats.py::test_语义块规模与累计命中"),

    ("M11 智能体块去掉租户过滤（把别的空间的失败原因搬上大屏）",
     "src/octoever/api/routes_crud_stats.py",
     "    out = agent_stats.overview(tenant_id=tenant_id, days=1)",
     "    out = agent_stats.overview(days=1)",
     "tests/test_bigscreen_stats.py::test_智能体块转发未完成原因且只聚本租户"),

    ("M12 智能体块把未完成原因置空（面板永远显示「没有未完成」）",
     "src/octoever/api/routes_crud_stats.py",
     '        "reasons": reasons,',
     '        "reasons": [],',
     "tests/test_bigscreen_stats.py::test_智能体块转发未完成原因且只聚本租户"),

    ("M13 缓存键丢掉角色（普通用户先开大屏 ⇒ 管理员 15s 内看到三块 denied）",
     "src/octoever/api/routes_crud_stats.py",
     "    cache_key = (tenant_id, is_admin)",
     "    cache_key = tenant_id",
     "tests/test_bigscreen_stats.py::test_缓存按角色分开_普通用户的结果不会漏给管理员"),

    ("M14 无权块回 ok + 空数据（页面上被画成「今天 0 元 / 0 条操作」）",
     "src/octoever/api/routes_crud_stats.py",
     '                "status": "denied",\n'
     '                "detail": f"仅管理员可查看：{_BIGSCREEN_BLOCK_LABELS[key]}",',
     '                "status": "ok",\n'
     '                "detail": f"仅管理员可查看：{_BIGSCREEN_BLOCK_LABELS[key]}",',
     "tests/test_bigscreen_stats.py::test_普通角色能看大屏但三块_denied"),

    ("M15 缺键 / 坏配置不再回落默认（新空间打开大屏是一块空白网格）",
     "src/octoever/utils/bigscreen_layout_store.py",
     "        return normalize_layout(cfg.get(_CONFIG_KEY)) or default_layout()",
     "        return normalize_layout(cfg.get(_CONFIG_KEY)) or []",
     "tests/test_bigscreen_stats.py::test_大屏布局_缺键回落默认_普通用户只读"),

    ("M16 写面放行白名单外的组件 key（存进一份屏上画不出来的布局，还回 200）",
     "src/octoever/utils/bigscreen_layout_store.py",
     '        if not isinstance(key, str) or key not in _BY_KEY:\n'
     '            raise ValueError(f"不认识的组件：{key!r}")',
     '        if not isinstance(key, str):\n'
     '            raise ValueError(f"不认识的组件：{key!r}")',
     "tests/test_bigscreen_stats.py::test_大屏布局_写面严格校验_畸形一律400且不落库"),

    ("M17 写面放行非法尺寸（屏上按未知档渲染 ⇒ 组件塌成一栏或溢出）",
     "src/octoever/utils/bigscreen_layout_store.py",
     "        if size not in SIZE_ORDER:\n            raise ValueError",
     "        if size not in SIZE_ORDER:\n            pass  # ",
     "tests/test_bigscreen_stats.py::test_大屏布局_写面严格校验_畸形一律400且不落库"),

    ("M18 块耗时不再挂进 payload（「哪一块在拖」又变回只能靠人拆）",
     "src/octoever/api/routes_crud_stats.py",
     '        blocks[key]["ms"] = round(ms)',
     "        pass",
     "tests/test_bigscreen_stats.py::test_每块耗时挂进_payload_没取数的块不写_0"),

    ("M19 去掉取数块并发上界（12 块一起抢连接池，小接口被挤在队列里）",
     "src/octoever/api/routes_crud_stats.py",
     "        async with sem:",
     "        if True:",
     "tests/test_bigscreen_stats.py::test_取数块并发有上界且确实在并发"),

    ("M20 布局读路径改回写入口（读一次就占着租户行锁）",
     "src/octoever/utils/bigscreen_layout_store.py",
     "            cfg = self._read_config(session, tenant_id) or {}",
     "            cfg = self._get_config(session, tenant_id) or {}",
     "tests/test_bigscreen_stats.py::test_布局读路径走只读入口_不拿行锁"),

    ("M21 保存布局后不失效缓存（改完还是看到旧屏，像没存上）",
     "src/octoever/utils/bigscreen_layout_store.py",
     "            invalidate_layout_cache(tenant_id)\n",
     "",
     "tests/test_bigscreen_stats.py::test_布局缓存_保存即失效且返回的是副本"),

    ("M22 块慢不记日志（「谁慢」又变回只能靠人手工拆）",
     "src/octoever/api/routes_crud_stats.py",
     '                logger.warning("大屏块慢 tenant=%s 块=%s %.0fms", tenant_id, key, ms)',
     "                pass",
     "tests/test_bigscreen_stats.py::test_慢块记一条_warning"),

    ("M23 缓存直接返回内部对象（调用方一改就把缓存污染了）",
     "src/octoever/utils/bigscreen_layout_store.py",
     "            return [dict(w) for w in hit[1]]",
     "            return hit[1]",
     "tests/test_bigscreen_stats.py::test_布局缓存_保存即失效且返回的是副本"),

    ("M24 缓存 TTL 缩回 15s（页面 30s 轮询的一次都吃不到 ⇒ 短缓存形同不存在）",
     "src/octoever/api/routes_crud_stats.py",
     "_BIGSCREEN_TTL = 60.0",
     "_BIGSCREEN_TTL = 15.0",
     "tests/test_bigscreen_stats.py::test_服务端缓存寿命不短于页面轮询间隔"),

    ("M25 聚合器装配时就建语义缓存（大屏 nl2sql 块白付 chroma 首次 600ms）",
     "src/octoever/api/deps.py",
     "        cache_factory=functools.partial(get_cache, tid),",
     "        cache=get_cache(tid),",
     "tests/test_bigscreen_stats.py::test_装配统计聚合器不建语义缓存"),

    ("M26 缓存统计每调一次就重建（延迟解析丢掉 memo）",
     "src/octoever/stats/aggregator.py",
     "        if not self._cache_resolved:",
     "        if True:",
     "tests/test_bigscreen_stats.py::test_装配统计聚合器不建语义缓存"),
]
