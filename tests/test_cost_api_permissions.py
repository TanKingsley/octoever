"""成本接口的角色门槛与「个人消耗」归属（v0.97）。

三件事：

1. **租户级读接口此前对任何登录用户敞开** —— `GET /cost/models`、`/cost/stats`、
   `/cost/models/{id}/records` 没有任何角色门，viewer 可读全租户的成本与调用明细。
   v0.97 按 v0.91「`/alerts` 读侧统一 analyst+」的同一口径收到 analyst+。
2. **`GET /cost/my-usage` 是低权限用户唯一能读的成本接口**，因此**刻意没有角色门**
   （与用户中心「通知渠道」同口径）—— 风险由身份来源封死而非角色门。
3. 🔴 **归属只认服务端身份**：`username` 只从 `request.scope["username"]` 取，
   请求里塞 `?username=别人` / body 里的同名字段**一律不读**。这是 v0.94
   「订阅 user_id 绝不从 body 读」的同一条红线。

矩阵即断言：以后往 routes_cost.py 加读端点忘了挂门槛，这里会红。
"""

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

_TENANT = "default"


@pytest.fixture(autouse=True)
def cost_env(tmp_path, monkeypatch):
    """重定向 project_root（防止真 JSON 回填进测试库）+ 清空成本单例缓存。"""
    import octoever.config as _cfg
    from octoever.cost import store as _mod

    monkeypatch.setattr(_cfg.Settings, "project_root", property(lambda self: tmp_path))
    _mod._stores.clear()
    _mod._nl2sql_stores.clear()
    _mod._record_stores.clear()
    yield tmp_path
    _mod._stores.clear()
    _mod._nl2sql_stores.clear()
    _mod._record_stores.clear()


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-cost-perms-0123456789"
    yield
    _config.settings.jwt_secret = ""


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore
    us = UserStore()
    us.create("cost_viewer", "Viewer@12345", _TENANT, role="viewer")
    us.create("cost_analyst", "Analyst@12345", _TENANT, role="analyst")


def _client(user: str, role: str) -> TestClient:
    from octoever.auth.jwt_handler import create_token
    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, _TENANT, role)}"})


# 全部收到 analyst+ 的租户级端点。
#
# ⚠️ 后两条（`/models/available`、`/models/{id}/check`）原本**无门**：
# `available` 读的是**提取模块**的 store，会吐出租户下所有测试通过的模型连接清单
# （连接名 / model_name / mode / max_tokens）—— 放行等于让任何登录用户绕过提取模块的
# 权限枚举它。两条在全仓（含 dist）都**没有任何调用方**，收口零副作用。
_ANALYST_ENDPOINTS = [
    ("get", "/api/v1/cost/models", {}),
    ("get", "/api/v1/cost/stats", {}),
    ("get", "/api/v1/cost/models/m1/records", {}),
    ("get", "/api/v1/cost/models/available", {}),
    ("post", "/api/v1/cost/models/m1/check", {}),
]


@pytest.mark.parametrize("method,path,kwargs", _ANALYST_ENDPOINTS)
def test_viewer_is_403_on_tenant_wide_reads(_users, method, path, kwargs):
    """viewer 读全租户成本拿 403（门槛挂在 handler 第一行）。"""
    fn = getattr(_client("cost_viewer", "viewer"), method)
    r = fn(path, **kwargs)
    assert r.status_code == 403, f"{method.upper()} {path} → {r.status_code}（漏挂 analyst 门槛？）"


def test_analyst_passes_tenant_wide_reads(_users):
    """反向证伪：上面那批 403 是角色不够，不是端点本身坏了。"""
    analyst = _client("cost_analyst", "analyst")
    assert analyst.get("/api/v1/cost/models").status_code == 200
    assert analyst.get("/api/v1/cost/stats").status_code == 200
    assert analyst.get("/api/v1/cost/models/available").status_code == 200
    assert analyst.post("/api/v1/cost/models/m1/check").status_code == 200


def test_my_usage_is_open_to_viewer(_users):
    """🔴 `/cost/my-usage` **不能**有角色门 —— 低权限用户本就该看得到自己的花销。"""
    r = _client("cost_viewer", "viewer").get("/api/v1/cost/my-usage")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["username"] == "cost_viewer"
    # 🔴 字面量而非 `set(RECORD_TYPES)`：per_module 由 RECORD_TYPES 派生，
    # 用派生量断言是同义反复。字面量的作用是「新增模块时有人来看一眼」。
    # 🆕 v0.161 加了 `agent_memory`（长期记忆抽取）。
    assert set(body["per_module"]) == {
        "extraction", "nl2sql", "crawl", "agent", "agent_memory",
        "investigation"}


# ═══════════════════════════════════════════════════════════
# 归属：只认服务端身份
# ═══════════════════════════════════════════════════════════


def _seed():
    """给两个用户各造一条成本记录（外加一条未归属的）。"""
    from octoever.cost.store import CostRecord, get_cost_store
    from octoever.cost.store import RECORD_TYPE_CRAWL

    store = get_cost_store(_TENANT)
    store.add_record(CostRecord(id="a1", model_id="m1", model_name="M1", username="cost_viewer",
                                cost=1.0, input_tokens=10, output_tokens=2))
    store.add_record(CostRecord(id="b1", model_id="m1", model_name="M1", username="cost_analyst",
                                cost=9.0, input_tokens=99, output_tokens=9))
    # 未归属（存量 nl2sql 有 72% 是这种）—— 谁的账都不算，但条数要如实回报
    store.add_record(CostRecord(id="n1", model_id="m2", model_name="M2", username="",
                                cost=5.0))
    # 跨模块：确认 my-usage 也按模块分栏（爬虫口径已登记）
    from octoever.cost.store import _get_record_store
    _get_record_store(RECORD_TYPE_CRAWL, _TENANT).add_record(
        CostRecord(id="c1", model_id="m1", model_name="M1", username="cost_viewer",
                   cost=0.5, input_tokens=3, output_tokens=1))


def test_my_usage_only_returns_own_records(_users):
    _seed()
    body = _client("cost_viewer", "viewer").get("/api/v1/cost/my-usage").json()

    assert sorted(r["id"] for r in body["records"]) == ["a1", "c1"]
    assert body["total_cost"] == pytest.approx(1.5)
    assert body["total_calls"] == 2
    # 别人的账一分都不许出现
    assert "b1" not in [r["id"] for r in body["records"]]


def test_my_usage_counts_crawl_module(_users):
    _seed()
    body = _client("cost_viewer", "viewer").get("/api/v1/cost/my-usage").json()
    assert body["per_module"]["crawl"]["calls"] == 1
    assert body["per_module"]["crawl"]["cost"] == pytest.approx(0.5)
    assert body["per_module"]["extraction"]["cost"] == pytest.approx(1.0)


def test_my_usage_reports_unattributed_count(_users):
    """未归属记录不进「我的消耗」，但**如实回报条数**而不是静默吞掉。"""
    _seed()
    body = _client("cost_viewer", "viewer").get("/api/v1/cost/my-usage").json()
    assert body["unattributed_calls"] == 1


def test_my_usage_ignores_username_in_query_and_body(_users):
    """🔴 越权红线：JWT 是 A，query/body 里塞 B —— 只返回 A 的记录。

    身份来源写死成 `request.scope["username"]`；哪天有人图方便改成读 query/body，
    这条会红。
    """
    _seed()
    me = _client("cost_viewer", "viewer")

    for kwargs in (
        {"params": {"username": "cost_analyst"}},
        {"json": {"username": "cost_analyst"}},
    ):
        method = "post" if "json" in kwargs else "get"
        r = getattr(me, method)("/api/v1/cost/my-usage", **kwargs)
        assert r.status_code in (200, 405), r.text          # GET 挂 body 时 FastAPI 可能 405
        if r.status_code != 200:
            r = me.get("/api/v1/cost/my-usage")             # body 通道不通就退回 query 那条断言
        body = r.json()
        assert body["username"] == "cost_viewer"
        assert sorted(x["id"] for x in body["records"]) == ["a1", "c1"], (
            f"塞了 {kwargs} 之后读到了别人的账")


def test_my_usage_records_carry_record_type(_users):
    """明细带 record_type —— 用户中心要按模块显示，前端不该自己猜。"""
    _seed()
    body = _client("cost_viewer", "viewer").get("/api/v1/cost/my-usage").json()
    types = {r["id"]: r["record_type"] for r in body["records"]}
    assert types == {"a1": "extraction", "c1": "crawl"}
