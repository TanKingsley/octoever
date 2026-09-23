"""外部工具的平台级配置面（`/api/v1/admin/mcp-ext`）—— ⑤ P0b 的管理侧。

三条线，每条都对应一个"写错就是事故"的方向：

1. **凭据只进不出**：`GET` 只回掩码 + `credentials_set`；探针的失败文本也不带凭据。
2. **写后立即生效**：`PUT` 内部 `save_config` 会失效发现缓存 ⇒ 不用等满 TTL。
3. **mutating 端点写审计，且审计里不含 headers**；动作名必须在 `CATEGORY_MAP` 里有归属
   （漏了**不报错**，它会静默落进「其他」—— 于是"平台的数据发给谁"这条记录在筛选时看不见）。

⚠️ 超管判定复用 `admin/routes._require_super_admin`（本仓有两份副本，本文件不重构它）。
"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from octoever.admin import mcp_ext_routes
from octoever.main import app
from octoever.mcp_ext import config_store as cs
from octoever.mcp_ext import loader
from octoever.utils.settings_store import get_override

JWT_SECRET = "test-secret-for-mcp-ext-admin-api-0123456789"


@pytest.fixture(autouse=True)
def _clear_cache():
    loader.invalidate()
    loader._refresh_task = None
    yield
    loader.invalidate()
    loader._refresh_task = None


@pytest.fixture(autouse=True)
def _fake_discovery(monkeypatch):
    """🔴 **本文件一句外呼都不许有** —— 它谈的是 HTTP 面，不是连通性。

    没有这层的话，`PUT` 里的「保存后预热」会真的去拨 `https://mcp.example.com/mcp`：
    测试要么慢到顶 `_WARM_TIMEOUT`，要么结果取决于这台机器有没有 DNS ——
    两种都是"绿得没有意义"（而且 CI 上是不确定的红）。
    假的发现结果是**固定**的，于是所有断言都只谈"缓存被填成了什么"。
    返回的 `calls` 给用例断"到底有没有触发发现"。
    """
    calls: list[str] = []

    async def _fake(server):
        calls.append(server["id"])
        if server["id"] == "broken":
            raise RuntimeError("simulated connect failure")
        return ([{
            "name": "echo", "description": "回声", "readonly": True,
            "schema": {"type": "object", "properties": {"text": {"type": "string"}}},
        }], float(loader._DEFAULT_TTL))

    monkeypatch.setattr(loader, "_discover_once", _fake)
    return calls


def _token(username: str, role: str, tenant_id: str = "default") -> str:
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    return create_token(username, tenant_id, role)


@pytest.fixture
def sa_client():
    return TestClient(app, headers={"Authorization": f"Bearer {_token('sa_mx', 'super_admin')}"})


@pytest.fixture
def admin_client():
    return TestClient(app, headers={"Authorization": f"Bearer {_token('admin_mx', 'admin')}"})


@pytest.fixture
def user_client():
    return TestClient(app, headers={"Authorization": f"Bearer {_token('user_mx', 'user')}"})


def _payload(**over):
    cfg = {"enabled": True, "internal_host_allowlist": [],
           "servers": [{"id": "legal", "url": "https://mcp.example.com/mcp",
                        "enabled": True, "tools": {}}]}
    cfg.update(over)
    return cfg


# ═══════════════════════════════════════════════════════════
# 1. 权限：连"配了什么"都不给看
# ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("fixture_name", ["admin_client", "user_client"])
def test_non_super_admin_cannot_see_anything(fixture_name, request):
    """🔴 admin / user 连 `GET` 都拿不到（不是"只读"）—— 这里回的是
    "平台正在往哪些第三方发数据"，本身就是敏感面。"""
    client = request.getfixturevalue(fixture_name)
    assert client.get("/api/v1/admin/mcp-ext").status_code == 403
    assert client.put("/api/v1/admin/mcp-ext", json=_payload()).status_code == 403
    assert client.post("/api/v1/admin/mcp-ext/probe",
                       json={"id": "legal", "url": "https://mcp.example.com/mcp"}).status_code == 403


# ═══════════════════════════════════════════════════════════
# 2. 凭据只进不出
# ═══════════════════════════════════════════════════════════

def test_get_returns_masked_credentials_only(sa_client):
    cs.save_config(_payload(servers=[{
        "id": "legal", "url": "https://mcp.example.com/mcp", "enabled": True,
        "headers": {"Authorization": "Bearer s3cr3t"}, "tools": {}}]))

    r = sa_client.get("/api/v1/admin/mcp-ext")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["servers"][0]["headers"] == {"Authorization": cs._MASK}
    assert body["servers"][0]["credentials_set"] is True
    assert "s3cr3t" not in r.text
    # 附带的现状快照：管理员最常问的是"配了、为什么用不了"
    assert body["status"]["servers_configured"] == 1


def test_put_roundtrip_keeps_credentials(sa_client):
    """🔴 最常发生的一次交互：`GET` → 改个地址 → 原样 `PUT` 回来 ⇒ 凭据**不变**。"""
    cs.save_config(_payload(servers=[{
        "id": "legal", "url": "https://mcp.example.com/mcp", "enabled": True,
        "headers": {"Authorization": "Bearer s3cr3t"}, "tools": {}}]))

    view = sa_client.get("/api/v1/admin/mcp-ext").json()
    view["servers"][0]["url"] = "https://mcp2.example.com/mcp"
    r = sa_client.put("/api/v1/admin/mcp-ext", json=view)
    assert r.status_code == 200, r.text
    assert cs.get_server("legal")["headers"] == {"Authorization": "Bearer s3cr3t"}
    assert cs.get_server("legal")["url"] == "https://mcp2.example.com/mcp"


def test_probe_error_text_has_no_credentials(sa_client):
    """探针失败也只回一句人话（**不回显凭据**，它会原样进浏览器）。"""
    r = sa_client.post("/api/v1/admin/mcp-ext/probe", json={
        "id": "legal", "url": "http://10.0.0.5/mcp",
        "headers": {"Authorization": "Bearer super-secret"}, "tools": {}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is False
    assert "super-secret" not in r.text


# ═══════════════════════════════════════════════════════════
# 3. 写入：校验失败 400（人话），成功即失效缓存
# ═══════════════════════════════════════════════════════════

def test_invalid_config_is_400_with_human_message(sa_client):
    """非法配置 ⇒ 400 + **照着能改**的原因（不是 500，也不是静默忽略）。"""
    r = sa_client.put("/api/v1/admin/mcp-ext",
                      json=_payload(servers=[{"id": "BAD ID", "url": "https://x/y"}]))
    assert r.status_code == 400, r.text
    assert "id" in r.json()["detail"]
    assert get_override(cs.KEY) is None, "校验失败却写了库"


def test_put_warms_discovery_so_admin_sees_tools_immediately(sa_client, _fake_discovery):
    """🔴 `save_config` 会**失效**缓存；紧接着必须把它**填回来**。

    只失效不预热 = 管理员保存完去提问，一个外部工具都挂不上，看到的还是
    "配了没反应"，而唯一的解释入口是翻日志。这条钉两件事：
    ① 陈旧条目被**换掉**（不是留在那儿装作还新鲜）；② 返回体带上发现结果，
    也就是"管理员当场能看到的证据"。

    变异：去掉 `put_mcp_ext` 里的预热 ⇒ 缓存里还是 `stale_tool`、`discovered` 为 0。
    """
    loader._CACHE["legal"] = loader._Entry(
        tools=[{"name": "stale_tool", "description": "", "readonly": True,
                "schema": {"type": "object"}}],
        expire_at=9e9)

    r = sa_client.put("/api/v1/admin/mcp-ext", json=_payload())
    assert r.status_code == 200, r.text
    assert "legal" in _fake_discovery, "保存后没有触发发现"
    assert [t["name"] for t in loader._CACHE["legal"].tools] == ["echo"], "陈旧条目没被换掉"
    detail = r.json()["status_detail"]
    assert detail["discovered"] == 1 and detail["servers_ready"] == 1


def test_put_succeeds_even_when_warm_fails(sa_client, _fake_discovery):
    """🔴 **保存的结果不能取决于第三方连不连得上**。

    预发现失败时配置照常落库、HTTP 照常 200，但 `status_detail` 必须带一句
    "为什么现在还没有工具" —— 否则管理员看到的是"保存成功 + 一个工具都没有"，
    第一反应会是"这个功能坏了"，而不是"我填的地址连不上"。
    """
    r = sa_client.put("/api/v1/admin/mcp-ext", json=_payload(servers=[{
        "id": "broken", "url": "https://mcp.example.com/mcp", "enabled": True, "tools": {}}]))
    assert r.status_code == 200, r.text
    assert cs.get_server("broken") is not None, "预发现失败把配置回滚了"
    detail = r.json()["status_detail"]
    assert detail["servers_ready"] == 0
    assert detail["last_error"], "连不上却不说原因"


def test_warm_is_bounded_and_never_hangs_the_save(sa_client, monkeypatch):
    """🔴 预热必须**有界**：一个挂死的第三方不能把"保存"这个动作拖住。

    把 `_WARM_TIMEOUT` 压到 0.3s、让假发现睡 3s —— 于是"等多久"变成可测的量。

    变异：去掉 `asyncio.wait_for` ⇒ 这个 PUT 跑满 3s（对 >2.0 的断言变红）；
    去掉超时文案那条兜底 ⇒ `last_error` 为空，变成"保存成功但什么都没发生"。
    """
    import asyncio as _a

    async def _hang(server):
        await _a.sleep(3)
        return ([], 1.0)

    monkeypatch.setattr(loader, "_discover_once", _hang)
    monkeypatch.setattr(mcp_ext_routes, "_WARM_TIMEOUT", 0.3)

    t0 = time.monotonic()
    r = sa_client.put("/api/v1/admin/mcp-ext", json=_payload())
    dt = time.monotonic() - t0

    assert r.status_code == 200, r.text
    assert dt < 2.0, f"保存被一个连不上的第三方拖了 {dt:.1f}s"
    assert "超" in r.json()["status_detail"]["last_error"]


def test_probe_requires_id_and_url(sa_client):
    assert sa_client.post("/api/v1/admin/mcp-ext/probe", json={}).status_code == 400
    assert sa_client.post("/api/v1/admin/mcp-ext/probe",
                          json={"id": "legal"}).status_code == 400


# ═══════════════════════════════════════════════════════════
# 4. 审计
# ═══════════════════════════════════════════════════════════

def test_audit_records_the_change_without_headers(sa_client):
    """🔴 审计写"哪些 server / 开没开 / 白名单几条"，**绝不带 headers**（那是凭据）。"""
    from octoever.utils.audit_log import list_audit_logs

    sa_client.put("/api/v1/admin/mcp-ext", json=_payload(servers=[{
        "id": "legal", "url": "https://mcp.example.com/mcp", "enabled": True,
        "headers": {"Authorization": "Bearer s3cr3t"}, "tools": {}}]))

    entries = list_audit_logs(limit=200, action="修改外部工具配置")
    assert entries, "改平台级外部工具配置没有落审计日志"
    e = entries[0]
    assert "legal" in e["detail"] and "开" in e["detail"]
    assert "s3cr3t" not in e["detail"], "审计里带了凭据"


def test_audit_actions_have_a_category():
    """🔴 动作名必须在 `CATEGORY_MAP` 里有归属 —— **漏了不报错**，
    它会静默落进「其他」，于是"平台的数据发给谁"这条记录在按板块筛选时看不见。

    变异：从 `CATEGORY_MAP` 里删掉这两条 ⇒ 变红。
    """
    from octoever.utils.audit_log import CATEGORY_ORDER, category_for_action

    for action in ("修改外部工具配置", "检测外部工具服务"):
        assert category_for_action(action) != "其他", action
        assert category_for_action(action) in CATEGORY_ORDER


def test_probe_is_audited_too(sa_client):
    """探针要连一次第三方（管理员在验证凭据）⇒ 也留痕。"""
    from octoever.utils.audit_log import list_audit_logs

    sa_client.post("/api/v1/admin/mcp-ext/probe",
                   json={"id": "legal", "url": "http://10.0.0.5/mcp", "tools": {}})
    entries = list_audit_logs(limit=200, action="检测外部工具服务")
    assert entries and "legal" in entries[0]["detail"]
