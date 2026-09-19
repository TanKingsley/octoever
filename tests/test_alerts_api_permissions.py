"""告警配置面收口（v0.91）—— 角色门槛矩阵 + 渠道地址 SSRF 闸门。

两个口子是 v0.90 核对权限时暴露的：

1. **渠道写侧无任何 URL 校验**：`/my-channels/*` 与订阅的读写当初**刻意没有角色门槛**
   （P1 的自服务定位），理由是作用域被 `owner_user_id` 钉死。但渠道 config 里的地址就是
   **服务端出站请求的目标** —— 无门槛 = 任何 viewer 都能让服务器替自己打内网。
   作用域与角色是两个**正交**的闸门，缺一不可。
2. **读侧大面积无闸门**：`GET /channels`、`GET /rules`、`GET /history`、`/subscriptions/mine`
   及订阅增删全都没检查角色 —— 任何 viewer 可读**全租户**告警历史。

v0.91 的处理：`/alerts` 读侧统一收到 analyst+（租户级写仍是 admin），渠道地址过与采集源
**同源**的 SSRF 闸门（`crawl/security.find_internal_targets` + 同一个 `CRAWL_ALLOW_INTERNAL_TARGETS`
开关，不新增配置面）。

本文件的参数化列表 = **矩阵即断言**：以后往 routes_alerts.py 加端点忘了挂门槛，这里会红。
"""

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

_TENANT = "default"


# 全部收到 analyst+ 的端点。逐条对应 routes_alerts.py 里的 `_require_role(request, "analyst")`
# —— 加端点请同步加一行，漏了就是「新端点又没人管」。
_ANALYST_ENDPOINTS = [
    ("get", "/api/v1/alerts/channels", None),
    ("get", "/api/v1/alerts/channels/wecom", None),
    ("get", "/api/v1/alerts/my-channels", None),
    ("get", "/api/v1/alerts/my-channels/wecom", None),
    ("put", "/api/v1/alerts/my-channels/wecom", {"enabled": True, "config": {}}),
    ("post", "/api/v1/alerts/my-channels/wecom/test", None),
    ("get", "/api/v1/alerts/rules", None),
    ("post", "/api/v1/alerts/rules", {"name": "甲"}),
    ("put", "/api/v1/alerts/rules/r1", {"name": "乙"}),
    ("post", "/api/v1/alerts/rules/reorder", {"rule_ids": []}),
    ("get", "/api/v1/alerts/history", None),
    ("get", "/api/v1/alerts/targets?channel=wecom", None),
    ("get", "/api/v1/alerts/rules/r1/history", None),
    ("post", "/api/v1/alerts/history/h1/resend", None),
    ("get", "/api/v1/alerts/subscriptions/mine", None),
    ("post", "/api/v1/alerts/subscriptions", {"target_type": "rule", "target_id": "r1"}),
    ("delete", "/api/v1/alerts/subscriptions?target_type=rule&target_id=r1", None),
    ("get", "/api/v1/alerts/subscriptions", None),
]

# 仍是 admin 专属：个人渠道放开到 analyst **不得**顺带把平台级配置降级。
_ADMIN_ONLY = [
    ("put", "/api/v1/alerts/channels/wecom", {"enabled": True, "config": {}}),
    ("post", "/api/v1/alerts/channels/wecom/test", None),
    ("delete", "/api/v1/alerts/rules/r1", None),
]

# admin 正向断言里排除 `/test` —— 那个端点会**真的发一次请求**（timeout=10s），
# 单测里不该有真实出站。其余两个是纯角色判定 + 本地写。
_ADMIN_ONLY_NO_SEND = [e for e in _ADMIN_ONLY if "/test" not in e[1]]


@pytest.fixture(autouse=True)
def _reset_alert_store():
    """清 alerts.store 单例缓存（in-memory 缓存跨测试残留，conftest 只清 DB 表）。"""
    from octoever.alerts import store as _astore
    _astore._stores.clear()
    yield
    _astore._stores.clear()


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-alerts-perms-0123456789"


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore
    us = UserStore()
    us.create("perm_viewer", "Viewer@12345", _TENANT, role="viewer")
    us.create("perm_analyst", "Analyst@12345", _TENANT, role="analyst")
    us.create("perm_admin", "Admin@12345", _TENANT, role="admin")


def _client(user: str, role: str) -> TestClient:
    from octoever.auth.jwt_handler import create_token
    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, _TENANT, role)}"})


def _call(client: TestClient, method: str, path: str, body):
    fn = getattr(client, method)
    return fn(path, json=body) if body is not None else fn(path)


# ═══════════════════════════════════════════════════════════
# 角色门槛矩阵
# ═══════════════════════════════════════════════════════════


@pytest.mark.parametrize("method,path,body", _ANALYST_ENDPOINTS)
def test_viewer_is_403_on_every_gated_endpoint(_users, method, path, body):
    """viewer 对每一个读侧/个人侧端点都拿 403（门槛挂在 handler 第一行，故非法 body 也先 403）。"""
    r = _call(_client("perm_viewer", "viewer"), method, path, body)
    assert r.status_code == 403, f"{method.upper()} {path} → {r.status_code}（漏挂 analyst 门槛？）"


@pytest.mark.parametrize("method,path,body", _ADMIN_ONLY)
def test_analyst_is_403_on_admin_only_endpoints(_users, method, path, body):
    """个人渠道放开到 analyst，不代表租户级配置也跟着放开。"""
    r = _call(_client("perm_analyst", "analyst"), method, path, body)
    assert r.status_code == 403


@pytest.mark.parametrize("method,path,body", _ADMIN_ONLY_NO_SEND)
def test_admin_is_not_403_on_admin_only_endpoints(_users, method, path, body):
    """admin 不该被自己的门槛挡住 —— 具体码可能是 200/404，但**绝不能是 403**。"""
    r = _call(_client("perm_admin", "admin"), method, path, body)
    assert r.status_code != 403, r.text


def test_analyst_passes_analyst_gate(_users):
    """反向证伪：上面那批 403 是**角色不够**，不是端点本身坏了（analyst 得 200）。"""
    analyst = _client("perm_analyst", "analyst")
    assert analyst.get("/api/v1/alerts/channels").status_code == 200
    assert analyst.get("/api/v1/alerts/rules").status_code == 200
    assert analyst.get("/api/v1/alerts/history").status_code == 200
    assert analyst.get("/api/v1/alerts/my-channels").status_code == 200
    assert analyst.get("/api/v1/alerts/targets?channel=wecom").status_code == 200


# ═══════════════════════════════════════════════════════════
# 渠道地址 SSRF 闸门
# ═══════════════════════════════════════════════════════════

_SSRF_BAD = [
    {"webhook_url": "http://127.0.0.1:9/x"},
    {"webhook_url": "http://localhost:8080/hook"},
    {"url": "http://10.0.0.1/x"},
    {"url": "http://172.16.3.4/x"},
    {"url": "http://192.168.1.5/hook"},
    {"url": "http://169.254.169.254/latest/meta-data/"},   # 云元数据端点
    {"url": "http://100.64.0.1/x"},                        # CGNAT 保留段
    {"url": "http://[::1]:9/x"},                           # 环回 IPv6
    {"webhook_url": "file:///etc/passwd"},                 # 非 http(s)：extract_host 取不出主机名
    {"url": "gopher://127.0.0.1:6379/_x"},                 # 非 http(s) 且指向内网
    # 非标准 IPv4 写法（v0.98 补齐）：`ipaddress` 不认，但内核照样解析成 127.0.0.1
    {"url": "http://2130706433/x"},                        # 十进制整数
    {"url": "http://127.1/x"},                             # 短式
    {"url": "http://0x7f000001/x"},                        # 十六进制
    {"url": "http://0177.0.0.1/x"},                        # 八进制
]


@pytest.mark.parametrize("bad", _SSRF_BAD)
def test_internal_or_non_http_target_is_rejected(_users, bad):
    """两个 URL 键任一命中内网/非 http(s) → 400（键与渠道类型无关，取保守口径）。"""
    r = _client("perm_analyst", "analyst").put(
        "/api/v1/alerts/my-channels/webhook", json={"enabled": True, "config": bad})
    assert r.status_code == 400, f"{bad} 应被拦下，实得 {r.status_code}"
    assert "内网" in r.text or "http(s)" in r.text


def test_public_https_target_passes(_users):
    """闸门不能误伤正常公网地址（假阳性会让所有真实渠道都存不下去）。"""
    r = _client("perm_analyst", "analyst").put(
        "/api/v1/alerts/my-channels/webhook",
        json={"enabled": True, "config": {"url": "https://example.com/hook"}})
    assert r.status_code == 200, r.text


def test_smtp_host_is_deliberately_not_checked(_users):
    """🔴 边界：`smtp_host` **刻意**不过闸门 —— 企业内网邮件中继（smtp.corp.local）是合法且
    常见的配置，且 email 渠道只有 admin 能配；拿它做内网拦截会误伤真实部署。"""
    r = _client("perm_admin", "admin").put(
        "/api/v1/alerts/channels/email",
        json={"enabled": True, "config": {"smtp_host": "smtp.corp.local", "smtp_port": 25}})
    assert r.status_code == 200, r.text


def test_tenant_channel_write_is_also_gated(_users):
    """租户级写路径（admin）同样过闸门 —— 两个写路径都要挂，漏一个就等于没挂。"""
    r = _client("perm_admin", "admin").put(
        "/api/v1/alerts/channels/wecom",
        json={"enabled": True, "config": {"webhook_url": "http://10.1.2.3/hook"}})
    assert r.status_code == 400, r.text


def test_switch_releases_internal_targets(_users, monkeypatch):
    """`CRAWL_ALLOW_INTERNAL_TARGETS=1` → 同一份内网地址放行。

    自托管内网部署（企微私有化、内网 webhook）靠它开闸；这也是**复用采集源那个开关**的
    全部意义 —— 不给告警再新造一个配置面。证伪「开关没接上」：实现里若写死了拦截，这条会红。
    """
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "crawl_allow_internal_targets", True)

    r = _client("perm_analyst", "analyst").put(
        "/api/v1/alerts/my-channels/webhook",
        json={"enabled": True, "config": {"url": "http://127.0.0.1:8765/x"}})
    assert r.status_code == 200, r.text


def test_the_former_canary_is_now_a_blocking_assertion(_users):
    """✅ **旧 canary 已兑现**（v0.98）：`http://2130706433/`（十进制 127.0.0.1）与
    `http://127.1/`（短式 IPv4）过去不被拦，v0.98 修好共享库 `crawl/security.py` 的
    `is_internal_host` 后已能拦下。

    保留这条**独立于 `_SSRF_BAD` 参数化列表**，是因为它记录着一段因果：修的是共享库一处，
    告警渠道与**采集源**两个入口同时受益。上面 `_SSRF_BAD` 里那两个地址是结论，
    这条是「为什么它们会在这儿」的出处。
    """
    for bypass in ("http://2130706433/x", "http://127.1/x"):
        r = _client("perm_analyst", "analyst").put(
            "/api/v1/alerts/my-channels/webhook",
            json={"enabled": True, "config": {"url": bypass}})
        assert r.status_code == 400, (
            f"{bypass} 未被拦下（{r.status_code}）—— crawl/security.py 的内网判定回退了？")
        assert "内网" in r.text
