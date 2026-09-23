"""租户级「外部工具」开关（⑤ P0b）—— **全案唯一「写错就是安全事故」的一处**。

## 🔴 本文件的全部重量压在一条不变式上：**缺键 = 关**

`utils/tenant_features.py` 的不变式是「缺键 = 开」（缺键是升级前的历史行，
多给一个模块最多是"多给了"）。本开关的语义完全不同：它管的是
**「允不允许把本租户数据发给平台外的第三方」**。写成 `feats.get("mcp_ext", True)`
= **给所有存量空间静默开通一个第三方工具面**，没有任何人点过同意。

⇒ 判据只能来自**显式写过**的那一列。本文件用三种输入钉它：

1. **列是 NULL**（存量行升级后的真实形态）⇒ 关；
2. **列是 `{}` / 脏值**（`{"enabled": "yes"}`）⇒ 关；
3. **模块能力全开**（`nl2sql` / `crawl` / `extraction` / `agent` 全 True）**但没开这个** ⇒ 关。

第 3 条是本文件的核心：它正面排除「把两个开关合并成一个 dict / 共用一个默认值」这个错法。

⚠️ 另一条同样重要：**它必须是**独立的一列，不能塞进 `features`。
`test_switch_is_not_inside_features` 盯这条 —— 塞进去的第一个后果就是默认值方向打架。
"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from octoever.agent.registry import ToolCtx
from octoever.cost.store import RECORD_TYPES
from octoever.main import app
from octoever.mcp_ext import config_store as cs
from octoever.mcp_ext import loader
from octoever.utils import tenant_features as tf
from octoever.utils import tenant_mcp_ext as tme
from octoever.utils.tenant_store import get_tenant_store

JWT_SECRET = "test-secret-for-mcp-ext-tenant-tests-0123456789"


@pytest.fixture(autouse=True)
def _clear_caches():
    tf._features_cache.clear()
    tme._cache.clear()
    loader.invalidate()
    loader._refresh_task = None
    yield
    tf._features_cache.clear()
    tme._cache.clear()
    loader.invalidate()
    loader._refresh_task = None


def _token(username: str, role: str, tenant_id: str = "default") -> str:
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    return create_token(username, tenant_id, role)


@pytest.fixture
def sa_client():
    return TestClient(app, headers={"Authorization": f"Bearer {_token('sa_ext', 'super_admin')}"})


@pytest.fixture
def admin_client():
    return TestClient(app, headers={"Authorization": f"Bearer {_token('admin_ext', 'admin')}"})


def _tenant(tid: str) -> str:
    """建一个空间并把那一列**清成 NULL** —— 即「升级前就存在的行」的真实形态。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant as TenantModel

    get_tenant_store().create(tid, f"外部工具测试 {tid}", "")
    session = get_meta_session()
    try:
        session.query(TenantModel).filter(TenantModel.tenant_id == tid).update({"mcp_ext": None})
        session.commit()
    finally:
        session.close()
    tme.invalidate_mcp_ext(tid)
    return tid


# ═══════════════════════════════════════════════════════════
# 1. 归一函数：只认显式的 {"enabled": True}
# ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("raw,expected", [
    (None, False),                       # 列是 NULL —— **存量行的真实形态**
    ({}, False),                         # 空对象
    ({"enabled": False}, False),
    ({"enabled": True}, True),
    ({"enabled": "yes"}, False),         # 字符串不是真值（宽容解读的方向是"把数据发出去"）
    ({"enabled": 1}, False),
    ({"enabled": True, "foo": 1}, True),  # 多余键不影响
    ("true", False),                     # 脏 JSON（不是 dict）
    ([], False),
])
def test_mcp_ext_on_only_accepts_explicit_true(raw, expected):
    """🔴 **缺键 / 非 dict / 值畸形 ⇒ 关**（fail-closed）。

    变异：把 `raw.get("enabled") is True` 改成 `raw.get("enabled", True)`（或去掉 `is True`）
    ⇒ 前四行立刻变红 —— 那就是「给所有存量空间静默开通第三方工具面」。
    """
    assert tme.mcp_ext_on(raw) is expected


# ═══════════════════════════════════════════════════════════
# 2. 与「能力模块」是两个独立开关，**默认值方向相反**
# ═══════════════════════════════════════════════════════════

def test_module_features_full_does_not_turn_it_on():
    """🔴 核心用例：**模块能力全开 ≠ 外部工具开通**。

    这一条正面排除「把 mcp_ext 塞进 `features` 那个 dict / 共用一个默认值」这个错法：
    存量空间的 `features` 是「缺键 = 开」，如果本开关跟着那个默认值走，
    这里每个模块都是 True，本断言必然红。

    变异：`mcp_ext_enabled` 改成读 `get_features(tenant_id).get("mcp_ext", True)` ⇒ 变红。
    """
    tid = _tenant("t_ext_default")
    feats = tf.get_features(tid)
    assert set(feats) == set(RECORD_TYPES) and all(feats.values()), feats   # 能力全开
    assert tme.mcp_ext_enabled(tid) is False, "模块全开就把外部工具也开通了"


def test_switch_is_not_inside_features():
    """本开关**不属于** `RECORD_TYPES`（它是横切的准入开关，不是第 5 个模块）。"""
    assert "mcp_ext" not in RECORD_TYPES


# ═══════════════════════════════════════════════════════════
# 3. 端到端：开关真的决定「挂不挂外部工具」
# ═══════════════════════════════════════════════════════════

def _warm_platform_config_and_cache():
    """平台侧配好一台 server 并塞一份**新鲜**的发现缓存（不产生任何外呼）。"""
    cs.save_config({"enabled": True, "internal_host_allowlist": [], "servers": [
        {"id": "legal", "url": "https://mcp.example.com/mcp", "enabled": True, "headers": {},
         "tools": {"q": {"enabled": True, "data_egress": "none"}}},
    ]})
    loader._CACHE["legal"] = loader._Entry(
        tools=[{"name": "q", "description": "查法条", "schema": {"type": "object"},
                "readonly": True}],
        expire_at=time.monotonic() + 300)


def _ctx(tid: str) -> ToolCtx:
    return ToolCtx(tenant_id=tid, username="alice")


def test_loader_gates_on_tenant_switch_end_to_end():
    """🔴 端到端：同一份平台配置 + 同一份缓存，**只改租户开关** ⇒ 装配结果随之翻转。

    这样一条用例能同时证明三件事：开关真的读得到、真的在装配路径上、
    关掉之后**不是"少挂一个工具"而是"一个都不挂"**。
    """
    tid = _tenant("t_ext_live")
    _warm_platform_config_and_cache()

    assert [s.name for s in loader.external_specs(tid, _ctx(tid))] == [], \
        "租户没开通，外部工具却挂上了"

    store = get_tenant_store()
    store.update(tid, mcp_ext={"enabled": True})
    tme.invalidate_mcp_ext(tid)          # 写侧必须主动失效，否则要等满 TTL
    assert [s.name for s in loader.external_specs(tid, _ctx(tid))] == ["mcp__legal__q"]

    store.update(tid, mcp_ext={"enabled": False})
    tme.invalidate_mcp_ext(tid)
    assert loader.external_specs(tid, _ctx(tid)) == []


def test_tenant_cache_is_actually_used():
    """进程内 TTL 缓存确实生效（它在**每一次问答**的装配路径上，不缓存 = 每轮多查一次库）。"""
    tid = _tenant("t_ext_cache")
    assert tme.mcp_ext_enabled(tid) is False
    tme._cache[tid] = (time.monotonic() + 45, True)     # 直接改缓存
    assert tme.mcp_ext_enabled(tid) is True
    tme.invalidate_mcp_ext(tid)
    assert tme.mcp_ext_enabled(tid) is False


def test_read_failure_falls_back_to_off(monkeypatch):
    """🔴 读库失败 ⇒ **关**（与 `tenant_features` 的回落方向相反，且必须相反：
    读不到 ≠ 已开通；多发数据给第三方比少发严重）。"""
    monkeypatch.setattr(tme, "_cache", {})
    import octoever.utils.tenant_store as ts
    monkeypatch.setattr(ts, "get_tenant_store",
                        lambda: (_ for _ in ()).throw(RuntimeError("db down")))
    assert tme.mcp_ext_enabled("t_ext_boom") is False


# ═══════════════════════════════════════════════════════════
# 4. 写侧 API（PUT /api/v1/admin/tenants/{id}）
# ═══════════════════════════════════════════════════════════

def test_put_enables_and_reads_back(sa_client):
    tid = _tenant("t_ext_api")
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabled": True}})
    assert r.status_code == 200, r.text
    assert r.json()["mcp_ext"] == {"enabled": True}
    assert tme.mcp_ext_enabled(tid) is True, "PUT 之后没清缓存，开关要等 TTL 才生效"

    r = sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabled": False}})
    assert r.json()["mcp_ext"] == {"enabled": False}
    assert tme.mcp_ext_enabled(tid) is False


def test_list_always_carries_the_flag(sa_client):
    """🔴 列表**必须**下发这个键 —— 缺了前端只能把勾选框画成"未知"，
    而"未知"在页面上长得和"已开通"一样（空间编辑弹窗就是靠它回显的）。

    （没有详情 GET 路由：本模块只有 `GET ""` / `POST ""` / `PUT|DELETE /{id}`。）
    """
    tid = _tenant("t_ext_list")
    rows = sa_client.get("/api/v1/admin/tenants").json()
    row = next(r for r in rows if r["id"] == tid)
    assert row["mcp_ext"] == {"enabled": False}


def test_put_without_the_key_leaves_it_untouched(sa_client):
    """只改名字 ⇒ 开关原样不动（PUT 是**按键合并**，不是整体替换）。"""
    tid = _tenant("t_ext_keep")
    sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabled": True}})
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"name": "改个名字"})
    assert r.status_code == 200, r.text
    assert r.json()["mcp_ext"] == {"enabled": True}
    assert r.json()["name"] == "改个名字"


def test_two_switches_do_not_cross_write(sa_client):
    """🔴 两个开关**互不干扰**：改能力不能动外部工具，反之亦然。

    （这正是"绝不能合并成一个 dict"的可执行版本 —— 合并后任何一次写都会带上另一边。）
    """
    tid = _tenant("t_ext_cross")
    sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabled": True}})
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"features": {"crawl": False}})
    assert r.json()["mcp_ext"] == {"enabled": True}, "改能力把外部工具开关带走了"
    assert r.json()["features"]["crawl"] is False

    r = sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabled": False}})
    assert tf.is_enabled(tid, "crawl") is False, "改外部工具把能力开关带走了"


def test_put_rejects_unknown_key(sa_client):
    """未知键 400 —— 本开关**比能力开关更要紧**：

    静默忽略一个拼错的键 ⇒ 管理员以为开通了（或以为关掉了），而实际相反。
    """
    tid = _tenant("t_ext_bad")
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabld": True}})
    assert r.status_code == 400, r.text
    assert "未知的外部工具键" in r.json()["detail"]
    assert tme.mcp_ext_enabled(tid) is False, "非法 payload 不得改动库里的值"


def test_non_super_admin_is_rejected(admin_client):
    """admin（非超管）改不了 —— 这是"数据能不能出平台"的开关，只有超管能碰。"""
    tid = _tenant("t_ext_perm")
    r = admin_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabled": True}})
    assert r.status_code == 403
    assert tme.mcp_ext_enabled(tid) is False


def test_switch_change_is_audited(sa_client):
    """🔴 这一笔审计比能力开关那笔重要：它是「数据可以出平台」这件事的**唯一记录**。

    所以详情里必须写清**开还是关**，而不是只记一个 dict（回看时 dict 还得人脑解释）。
    """
    from octoever.utils.audit_log import category_for_action, list_audit_logs

    tid = _tenant("t_ext_audit")
    sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabled": True}})
    sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabled": False}})

    assert category_for_action("修改租户外部工具开关") == "系统配置"
    entries = list_audit_logs(limit=200, action="修改租户外部工具开关")
    assert entries, "改外部工具开关没有落审计日志"
    mine = [e for e in entries if tid in e.get("detail", "")]
    assert any("已开通" in e["detail"] for e in mine), mine
    assert any("已关闭" in e["detail"] for e in mine), mine
