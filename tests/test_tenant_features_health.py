"""平台端点不被能力闸门误伤 —— 尤其是 `/api/v1/health`。

🔴 这是唯一会酿成**全站故障**的误伤：`/api/v1/health` 与数据问答的其它端点在
**同一个 router**（`api/routes_query.py`）上。若图省事在 router 上挂整片依赖，
health 会跟着 403 ⇒ 编排层判容器 unhealthy ⇒ 反复重启 ⇒ 全站不可用。

注意 health 在 `_PUBLIC_PREFIXES` 里、匿名可达，此时 TenantMiddleware 不注入租户，
`scope["tenant_id"]` 是字面量 "default"。所以真正要验的是：
**默认空间被关掉 nl2sql 时，health 依然 200**。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app
from octoever.utils import tenant_features as tf
from octoever.utils.tenant_store import get_tenant_store

JWT_SECRET = "test-secret-for-tenant-features-tests-0123456789"


@pytest.fixture(autouse=True)
def _clear_features_cache():
    tf._features_cache.clear()
    yield
    tf._features_cache.clear()


@pytest.fixture
def off_tenant():
    """建一个三个模块全关的租户 + 该租户的 super_admin（D3：超管也不豁免）。"""
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET

    store = get_tenant_store()
    store.create("t_off", "全关空间", "")
    store.update("t_off", features={"nl2sql": False, "extraction": False, "crawl": False})
    tf.invalidate_features("t_off")

    from octoever.auth.user_store import UserStore
    UserStore().create("sa_off", "SaOff@12345", "t_off", role="super_admin")
    from octoever.auth.jwt_handler import create_token
    return create_token("sa_off", "t_off", "super_admin")


@pytest.fixture
def off_client(off_tenant):
    return TestClient(app, headers={"Authorization": f"Bearer {off_tenant}"})


def test_health_stays_200_when_default_tenant_has_nl2sql_off():
    """🔴 容器存活探针：默认空间关掉数据问答，health 也必须 200。

    假装「关掉 nl2sql ⇒ 把 routes_query 整片挂闸」的实现会在这里红。
    """
    store = get_tenant_store()
    try:
        store.create("t_default_off", "默认空间模拟", "")
    except Exception:
        pass
    # "default" 租户一定存在（迁移/启动时会建）；直接关掉它
    store.update("default", features={"nl2sql": False})
    tf.invalidate_features("default")
    try:
        client = TestClient(app)
        r = client.get("/api/v1/health")
        assert r.status_code == 200, f"/api/v1/health 被闸门打成 {r.status_code} —— 容器会被判 unhealthy"
    finally:
        store.update("default", features={"nl2sql": True})
        tf.invalidate_features("default")


def test_system_and_platform_survive_when_module_off(off_client):
    """排障入口 /system 与平台面在模块全关时仍可用（D3 之后排障第一步是查开关）。"""
    assert off_client.get("/api/v1/system").status_code == 200
    assert off_client.get("/api/v1/auth/me").status_code == 200


def test_module_endpoints_do_403_when_off(off_client):
    """对照：同一租户下，真属于模块的端点确实 403（否则上面的「仍 200」毫无意义）。"""
    for method, path in [
        ("GET", "/api/v1/schema"),
        ("GET", "/api/v1/extraction/tasks"),
        ("GET", "/api/v1/crawl/tasks"),
    ]:
        r = off_client.request(method, path)
        assert r.status_code == 403, f"{method} {path} 期望 403，实际 {r.status_code}"
        assert "模块未开通" in r.json().get("detail", "")


def test_default_open_tenant_is_not_blocked():
    """反向对照：没配置过 features 的租户（存量客户）一个新端点都不该被拦。"""
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET

    store = get_tenant_store()
    store.create("t_stock", "存量空间", "")   # 不写 features，模拟升级上来的老租户
    tf.invalidate_features("t_stock")

    from octoever.auth.user_store import UserStore
    UserStore().create("sa_stock", "SaStock@123", "t_stock", role="super_admin")
    from octoever.auth.jwt_handler import create_token
    token = create_token("sa_stock", "t_stock", "super_admin")
    client = TestClient(app, headers={"Authorization": f"Bearer {token}"})

    # 只断言「不是 403」：这些端点还会因为缺少数据/参数返回别的码，
    # 但**绝不能**是闸门打出来的 403。
    for method, path in [
        ("GET", "/api/v1/schema"),
        ("GET", "/api/v1/extraction/tasks"),
        ("GET", "/api/v1/crawl/tasks"),
    ]:
        r = client.request(method, path)
        assert r.status_code != 403, (
            f"{method} {path} 对**未配置 features 的存量租户**返回了 403 —— "
            "R7 踩雷：升级后所有客户模块全关"
        )
