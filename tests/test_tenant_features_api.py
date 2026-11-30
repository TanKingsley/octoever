"""能力开关的写侧 API（`PUT /api/v1/admin/tenants/{id}`）。

三条语义必须钉死，每条都对应一个真实踩过的坑：
1. **按键合并**，不是整体替换（整体替换 + 缺键=开 ⇒「关掉爬虫」反而把另外两个打开）；
2. **未知键拒绝**（静默忽略会让人以为「已经关掉了」而其实没关）；
3. **非超管 403** + 审计落库（设计稿 §3.7：租户管理此前完全没有审计）。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.cost.store import MODULE_TYPES
from octoever.main import app
from octoever.utils import tenant_features as tf
from octoever.utils.tenant_store import get_tenant_store

JWT_SECRET = "test-secret-for-tenant-features-tests-0123456789"


@pytest.fixture(autouse=True)
def _clear_features_cache():
    tf._features_cache.clear()
    yield
    tf._features_cache.clear()


def _token(username: str, role: str, tenant_id: str = "default") -> str:
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.user_store import UserStore
    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    from octoever.auth.jwt_handler import create_token
    return create_token(username, tenant_id, role)


@pytest.fixture
def sa_client():
    return TestClient(app, headers={"Authorization": f"Bearer {_token('sa_feat', 'super_admin')}"})


@pytest.fixture
def admin_client():
    return TestClient(app, headers={"Authorization": f"Bearer {_token('admin_feat', 'admin')}"})


@pytest.fixture
def target_tenant():
    store = get_tenant_store()
    store.create("t_api", "接口测试空间", "")
    tf.invalidate_features("t_api")
    return "t_api"


def test_put_merges_keywise_not_replaces(sa_client, target_tenant):
    """🔴 按键合并：先关两个，再只关爬虫 —— 先前关掉的两个必须保持关着。"""
    r = sa_client.put(f"/api/v1/admin/tenants/{target_tenant}",
                      json={"features": {"extraction": False, "nl2sql": False}})
    assert r.status_code == 200, r.text
    # 🆕 2026-10-06（方向 B）：长期记忆批次给**计费口径** `RECORD_TYPES` 加了
    # `agent_memory`，但**能力口径**（本接口）不再跟着涨 —— 两者已拆开，
    # 判据见 `cost/store.py::MODULE_TYPES`。
    assert r.json()["features"] == {
        "extraction": False, "nl2sql": False, "crawl": True, "agent": True,
        "investigation": True,
    }

    r = sa_client.put(f"/api/v1/admin/tenants/{target_tenant}",
                      json={"features": {"crawl": False}})
    assert r.status_code == 200, r.text
    got = r.json()["features"]
    assert got == {
        "nl2sql": False, "extraction": False, "crawl": False, "agent": True,
        "investigation": True,
    }, (
        f"PUT 被写成了整体替换：{got} —— 关掉爬虫却把另外两个打开了"
    )
    assert all(tf.is_enabled(target_tenant, m) is False for m in ("nl2sql", "extraction", "crawl"))


def test_put_without_features_leaves_them_untouched(sa_client, target_tenant):
    """只改名字不传 features ⇒ 开关原样不动。"""
    sa_client.put(f"/api/v1/admin/tenants/{target_tenant}", json={"features": {"crawl": False}})
    r = sa_client.put(f"/api/v1/admin/tenants/{target_tenant}", json={"name": "改个名字"})
    assert r.status_code == 200, r.text
    assert r.json()["features"]["crawl"] is False
    assert r.json()["name"] == "改个名字"


def test_put_rejects_unknown_feature_key(sa_client, target_tenant):
    """未知键 400 —— 不静默忽略。写错一个键名不会是「没生效」，而是当场报错。"""
    r = sa_client.put(f"/api/v1/admin/tenants/{target_tenant}",
                      json={"features": {"crwal": False}})
    assert r.status_code == 400, r.text
    assert "未知的能力键" in r.json()["detail"]
    # 非法 payload 不得改动库里的值
    assert tf.is_enabled(target_tenant, "crawl") is True


def test_auxiliary_record_type_is_not_a_capability_key(sa_client, target_tenant):
    """🆕 2026-10-06（方向 B）：`agent_memory` 在**计费口径**里、**不在能力口径**里。

    🔴 这条守的是一个真出现过的形态：长期记忆批次给 `RECORD_TYPES` 加了
    `agent_memory`，而 `DEFAULT_FEATURES` 当时是 `{k: True for k in RECORD_TYPES}`
    派生的 ⇒ 空间配置里**顺带长出一个开关**。它没有任何消费点（抽取/召回都不判它），
    但 `describe_capabilities` 会对模型播报「长期记忆：未开通」——
    关掉了记忆照跑，模型却在跟用户说没开。**那道开关是假的。**

    ⇒ 现在写侧如实 400（⛔ 别为了"兼容"把它收下：收下就是又造一个假开关）。
    """
    from octoever.cost.store import RECORD_TYPES

    assert "agent_memory" in RECORD_TYPES, "它仍是计费口径的一项（成本页要能看到它）"
    assert "agent_memory" not in MODULE_TYPES, "它不该是业务模块"
    assert "agent_memory" not in tf.DEFAULT_FEATURES, "它不该有开关"

    r = sa_client.put(f"/api/v1/admin/tenants/{target_tenant}",
                      json={"features": {"agent_memory": False}})
    assert r.status_code == 400, r.text
    assert "未知的能力键" in r.json()["detail"]


def test_list_returns_normalized_features(sa_client, target_tenant):
    """🔴 列表里每个空间的 features 都必须是**归一后**的全部模块键齐全 —— 下发 {} 会让前端
    把所有模块都画成关闭。

    键集**从 MODULE_TYPES 派生**而不是写字面量：这条断言的本意就是「所有模块键都出现」，
    派生比枚举更贴原意，且下次登记新模块时不用再改这里（改了反而会漏）。
    🔴 是 `MODULE_TYPES`（业务模块）**不是** `RECORD_TYPES`（计费口径）——
    后者含 `agent_memory`，而它不该出现在这里（见下一条用例）。
    """
    rows = sa_client.get("/api/v1/admin/tenants").json()
    row = next(r for r in rows if r["id"] == target_tenant)
    assert set(row["features"]) == set(MODULE_TYPES)
    assert all(isinstance(v, bool) for v in row["features"].values())


def test_non_super_admin_is_rejected(admin_client, target_tenant):
    """admin（非超管）改不了能力开关。"""
    r = admin_client.put(f"/api/v1/admin/tenants/{target_tenant}",
                         json={"features": {"crawl": False}})
    assert r.status_code == 403
    assert tf.is_enabled(target_tenant, "crawl") is True


def test_capability_change_is_audited(sa_client, target_tenant):
    """🔴 设计稿 §3.7：租户管理此前**完全没有审计**。改能力必须留痕。"""
    sa_client.put(f"/api/v1/admin/tenants/{target_tenant}",
                  json={"features": {"crawl": False}})
    from octoever.utils.audit_log import category_for_action, list_audit_logs

    assert category_for_action("修改租户能力") == "系统配置"
    entries = list_audit_logs(limit=200, action="修改租户能力")
    assert entries, "改能力没有落审计日志"
    assert any(target_tenant in e.get("detail", "") for e in entries)


def test_change_takes_effect_immediately(sa_client):
    """写侧主动失效 ⇒ 同一进程内立刻生效，不用等 TTL（且 HTTP 闸门当场就变）。"""
    store = get_tenant_store()
    store.create("t_live", "即时生效", "")
    tf.invalidate_features("t_live")
    # token 必须是 **t_live 自己的**：闸门按请求头里的租户判，用 default 的 token 验不出东西
    client = TestClient(app, headers={"Authorization": f"Bearer {_token('sa_live', 'super_admin', 't_live')}"})
    assert tf.is_enabled("t_live", "crawl") is True
    assert client.get("/api/v1/crawl/tasks").status_code != 403

    sa_client.put("/api/v1/admin/tenants/t_live", json={"features": {"crawl": False}})
    assert tf.is_enabled("t_live", "crawl") is False, "PUT 之后没清缓存，开关要等 TTL 才生效"
    assert client.get("/api/v1/crawl/tasks").status_code == 403
