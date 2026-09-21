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

**v0.98 的修正**：v0.91 那道「统一 analyst+」把**个人自服务**也一起关掉了 —— 编辑者/查看者
连自己的通知渠道都配不了（用户以编辑者身份实测：用户中心「通知渠道」整屏 403）。
口径改为按**作用域**分，不按读写分：

    · 个人自服务（`/my-channels` 全组 + 个人订阅三条 + `/targets`）→ **viewer+**
    · 租户级（`/channels`、`/rules`、全租户订阅名单、`/history` 全组）→ **analyst+**

SSRF 的风险改由**写侧地址闸门**承担，角色门不再充当它的替代品 —— 这正是同一轮先修
`crawl/security.py` 的非标准 IPv4 绕过（见下 `_SSRF_BAD`）的原因：闸门没修好之前，
放开角色门等于把一个可利用的 SSRF 交给 viewer。

本文件的两张参数化表 = **矩阵即断言**：以后往 routes_alerts.py 加端点忘了挂门槛（或挂错
一边），这里会红。
"""

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

_TENANT = "default"


# 收到 analyst+ 的**租户级**端点。逐条对应 routes_alerts.py 里的 `_require_role(request, "analyst")`
# —— 加端点请同步加一行，漏了就是「新端点又没人管」。
_ANALYST_ENDPOINTS = [
    ("get", "/api/v1/alerts/channels", None),
    ("get", "/api/v1/alerts/channels/wecom", None),
    ("get", "/api/v1/alerts/rules", None),
    ("post", "/api/v1/alerts/rules", {"name": "甲"}),
    ("put", "/api/v1/alerts/rules/r1", {"name": "乙"}),
    ("post", "/api/v1/alerts/rules/reorder", {"rule_ids": []}),
    ("get", "/api/v1/alerts/history", None),
    ("get", "/api/v1/alerts/rules/r1/history", None),
    ("post", "/api/v1/alerts/history/h1/resend", None),
    # 全租户订阅名单（不带 target_* = 管理视角）—— 个人那三条已挪去下面 `_VIEWER_OK_ENDPOINTS`
    ("get", "/api/v1/alerts/subscriptions", None),
]

# 🔴 v0.98：**个人自服务**端点放开到 viewer+。分界线是**作用域是不是被 `_current_user` 钉死**，
# 不是「读还是写」—— 这个矩阵与 `_ANALYST_ENDPOINTS` 对偶，加端点时两边都要摆。
# v0.91 曾把整个 /alerts 读侧统一抬到 analyst+，代价是 viewer/editor 连自己的通知偏好都配不了
# （用户以编辑者身份实测：用户中心「通知渠道」整屏 403）。SSRF 风险改由写侧地址闸门承担，
# 角色门不再充当它的替代品 —— 见 routes_alerts.py 里 `/my-channels` 的 docstring。
_VIEWER_OK_ENDPOINTS = [
    ("get", "/api/v1/alerts/my-channels", None),
    ("get", "/api/v1/alerts/my-channels/wecom", None),
    ("put", "/api/v1/alerts/my-channels/wecom", {"enabled": True, "config": {}}),
    ("post", "/api/v1/alerts/my-channels/wecom/test", None),
    ("get", "/api/v1/alerts/targets?channel=wecom", None),
    ("get", "/api/v1/alerts/subscriptions/mine", None),
    ("post", "/api/v1/alerts/subscriptions", {"target_type": "rule", "target_id": "r1"}),
    ("delete", "/api/v1/alerts/subscriptions?target_type=rule&target_id=r1", None),
]

# 🔴 v0.99：**个人规则**（`/my-rules` 全组 + `/my-history`）→ **editor+**。
# 第三档，作用域同样被 `_current_user` 钉死，只是能力更重：订个通知渠道 ≠ 定义一条
# 「什么时候算异常」的判据。三档的分界线始终是同一个（`PERMISSIONS["alert_personal"]`）。
# 与上面 `_VIEWER_OK_ENDPOINTS` 对偶 —— 端点增删时这两张表都要摆。
_EDITOR_OK_ENDPOINTS = [
    ("get", "/api/v1/alerts/my-rules", None),
    ("post", "/api/v1/alerts/my-rules", {"name": "我的规则", "channels": []}),
    ("put", "/api/v1/alerts/my-rules/r1", {"name": "改个名"}),
    ("delete", "/api/v1/alerts/my-rules/r1", None),
    ("get", "/api/v1/alerts/my-history", None),
    # 重发自己那条失败告警 —— 作用域被 `_current_user` 钉死，故与 `/my-history` 同档；
    # 租户级那条 `/history/{id}/resend` 仍是 analyst+（见 _ANALYST_ENDPOINTS）
    ("post", "/api/v1/alerts/my-history/h1/resend", None),
    # 模板**读**在 editor+（它服务的正是「从模板新建个人规则」那个人）；写侧见 _ADMIN_ONLY
    ("get", "/api/v1/alerts/rule-templates", None),
]

# 仍是 admin 专属：个人渠道放开到 analyst **不得**顺带把平台级配置降级。
_ADMIN_ONLY = [
    ("put", "/api/v1/alerts/channels/wecom", {"enabled": True, "config": {}}),
    ("post", "/api/v1/alerts/channels/wecom/test", None),
    ("delete", "/api/v1/alerts/rules/r1", None),
    # 规则模板的**写**侧：模板库是全租户共享的预设，管理员维护（读侧 editor+ 见上）
    ("post", "/api/v1/alerts/rule-templates", {"name": "新模板", "payload": {}}),
    ("put", "/api/v1/alerts/rule-templates/t1", {"name": "改名"}),
    ("delete", "/api/v1/alerts/rule-templates/t1", None),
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


# 正向断言里排除 `/test`（与 `_ADMIN_ONLY_NO_SEND` 同口径）：那个端点可能**真的发一次请求**，
# 单测里不该有真实出站。它的「viewer 不被 403 挡」由上面的 viewer 矩阵与
# `_SSRF_BAD` 那组（走 PUT 写侧闸门）间接覆盖。
_VIEWER_OK_NO_SEND = [e for e in _VIEWER_OK_ENDPOINTS if "/test" not in e[1]]


@pytest.mark.parametrize("method,path,body", _VIEWER_OK_NO_SEND)
def test_viewer_is_not_403_on_personal_self_service(_users, method, path, body):
    """🔴 v0.98：viewer 能用自己的个人自服务端点。

    具体码可能是 200/404（对象不存在），但**绝不能是 403** —— 那正是用户以编辑者身份
    实测到的毛病：用户中心「通知渠道」整屏 403，配不了自己的通知偏好。
    """
    r = _call(_client("perm_viewer", "viewer"), method, path, body)
    assert r.status_code != 403, f"{method.upper()} {path} → 403（个人自服务被角色门挡住了）"


@pytest.mark.parametrize("method,path,body", _EDITOR_OK_ENDPOINTS)
def test_viewer_is_403_on_personal_rule_endpoints(_users, method, path, body):
    """🔴 个人**规则**比个人**渠道**高一档：viewer 在这里拿 403，在 `/my-channels` 拿 200。

    两者都是「作用域被钉死的自服务」，差别只在能力轻重 —— 所以这两条断言是**成对**的，
    任何一条单独看都像把门槛挂错了。
    """
    r = _call(_client("perm_viewer", "viewer"), method, path, body)
    assert r.status_code == 403, f"{method.upper()} {path} → {r.status_code}（漏挂 editor 门槛？）"


@pytest.mark.parametrize("method,path,body", _EDITOR_OK_ENDPOINTS)
def test_editor_is_not_403_on_personal_rules(_users, method, path, body):
    """editor 能用自己的个人规则端点 —— 具体码可能是 200/404，但**绝不能是 403**。"""
    from octoever.auth.user_store import UserStore
    UserStore().create("perm_editor", "Editor@12345", _TENANT, role="editor")
    r = _call(_client("perm_editor", "editor"), method, path, body)
    assert r.status_code != 403, f"{method.upper()} {path} → 403（个人规则被角色门挡住了）"


def test_editor_is_not_403_on_personal_self_service(_users):
    """本案的当事人：编辑者（40）。后端此前按 analyst(60) 判，编辑者整屏 403。"""
    from octoever.auth.user_store import UserStore
    UserStore().create("perm_editor", "Editor@12345", _TENANT, role="editor")
    ed = _client("perm_editor", "editor")
    assert ed.get("/api/v1/alerts/my-channels").status_code == 200
    assert ed.get("/api/v1/alerts/targets?channel=wecom").status_code == 200
    # 租户级照旧挡住 —— 放开个人不等于放开平台配置
    assert ed.get("/api/v1/alerts/channels").status_code == 403
    assert ed.get("/api/v1/alerts/rules").status_code == 403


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


# ═══════════════════════════════════════════════════════════
# 端到端：编辑者走完用户中心「通知渠道」那一屏的全部动作
# ═══════════════════════════════════════════════════════════

def test_editor_walks_the_whole_personal_notification_flow(_users):
    """🔴 本案的回归用例：**编辑者一个人**走完那一屏会发出的每一个请求。

    逐条矩阵（上面两张表）钉的是「单个端点没挂错门」；这条钉的是**它们连起来能走通** ——
    用户当初看到的就是「每一步都 403」，而逐端点看每一条都「符合预期」。四步分别对应屏上的
    「我的渠道」列表 → 保存 → 「哪些告警会找到我」清单 → 点星标订阅 → 取消。

    ⚠️ 目标行由 admin 预先造：规则是租户级资产，个人只能订阅、不能创建 —— 这正是
    「个人自服务放开到 viewer+」不会顺带把租户级配置降级的原因。
    """
    from octoever.auth.user_store import UserStore
    UserStore().create("perm_editor", "Editor@12345", _TENANT, role="editor")
    editor = _client("perm_editor", "editor")
    admin = _client("perm_admin", "admin")

    # ① 目标行：一条走 webhook 的规则（admin 造，租户级）
    created = admin.post("/api/v1/alerts/rules",
                         json={"name": "端到端规则", "channels": ["webhook"], "audience": "user"})
    assert created.status_code == 200, created.text
    rule_id = created.json()["id"]

    # ② 「我的渠道」：列得出来，且含 webhook 这一栏
    channels = editor.get("/api/v1/alerts/my-channels")
    assert channels.status_code == 200, channels.text
    assert "webhook" in [c["type"] for c in channels.json()["channels"]]

    # ③ 保存自己的 webhook —— 公网地址，写侧闸门放行
    saved = editor.put("/api/v1/alerts/my-channels/webhook",
                       json={"enabled": True, "config": {"url": "https://example.com/hook"}})
    assert saved.status_code == 200, saved.text

    # ④ 「哪些告警会找到我」：规则在列、且如实说「你还没订阅」
    row = next(t for t in editor.get("/api/v1/alerts/targets?channel=webhook").json()["targets"]
               if t["target_type"] == "rule" and t["target_id"] == rule_id)
    assert row["reaches_me"] == "not_subscribed"

    # ⑤ 点星标订阅 → ⑥ 再读一次，如实变成 subscribed（这张表的唯一用途就在这一步）
    assert editor.post("/api/v1/alerts/subscriptions",
                       json={"target_type": "rule", "target_id": rule_id}).status_code == 200
    row = next(t for t in editor.get("/api/v1/alerts/targets?channel=webhook").json()["targets"]
               if t["target_type"] == "rule" and t["target_id"] == rule_id)
    assert row["reaches_me"] == "subscribed"

    # ⑦ 取消订阅 → 回到 not_subscribed
    assert editor.delete("/api/v1/alerts/subscriptions",
                         params={"target_type": "rule", "target_id": rule_id}).status_code == 200
    row = next(t for t in editor.get("/api/v1/alerts/targets?channel=webhook").json()["targets"]
               if t["target_type"] == "rule" and t["target_id"] == rule_id)
    assert row["reaches_me"] == "not_subscribed"

    # 🔴 走完全程也没碰到租户级配置面（那条线仍然只对 analyst+ 开）
    assert editor.get("/api/v1/alerts/channels").status_code == 403
