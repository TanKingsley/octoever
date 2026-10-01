"""🆕 检测回执（`mcp_ext/probe_state.py`）—— 状态胶囊活过刷新（2026-09-30 翻案批）。

上半部分测模块本身（指纹 / 过期 / 回收），下半部分测它**接在 HTTP 面上**的样子
（`GET` 多一个只读键、`PUT` 不认它、`PUT` 不许抹掉刚记下的那条）。

🔴 本文件一句外呼都不许有：`/probe` 真连一次，所以发现那一步必须打桩
（同 `test_mcp_ext_admin_api.py` 的 `_fake_discovery`，理由见那边的 docstring）。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app
from octoever.mcp_ext import config_store as cs
from octoever.mcp_ext import loader, probe_state

JWT_SECRET = "test-secret-for-mcp-ext-probe-state-0123456789"


@pytest.fixture(autouse=True)
def _clean():
    """回执是**模块级**状态 ⇒ 用例之间必须互不污染，否则顺序一变就红。"""
    loader.invalidate()
    loader._refresh_task = None
    probe_state.reset()
    yield
    probe_state.reset()
    loader.invalidate()
    loader._refresh_task = None


@pytest.fixture(autouse=True)
def _fake_discovery(monkeypatch):
    async def _fake(server, **kw):
        return ([{"name": "echo", "description": "回声", "readonly": True,
                  "schema": {"type": "object"}}], float(loader._DEFAULT_TTL))

    monkeypatch.setattr(loader, "_discover_once", _fake)


def _token(username: str, role: str, tenant_id: str = "default") -> str:
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    return create_token(username, tenant_id, role)


@pytest.fixture
def sa_client():
    return TestClient(app, headers={
        "Authorization": f"Bearer {_token('sa_ps', 'super_admin')}"})


# ═══════════════════════════════════════════════════════════
# 1. 指纹：吃「连哪儿 + 什么凭据」，刻意不吃别的
# ═══════════════════════════════════════════════════════════

def _http(**over):
    s = {"id": "legal", "transport": "http", "url": "https://mcp.example.com/mcp",
         "headers": {"Authorization": "Bearer aaa"}}
    s.update(over)
    return s


def test_fingerprint_is_stable_and_sensitive_to_the_connection_face():
    """同一份连接面 ⇒ 同一个指纹；**改了地址或凭据 ⇒ 换指纹**。

    不比对的话症状是：改了地址、还没保存、点过一次检测 ⇒ 刷新后那颗绿胶囊
    对着**旧配置**说「连接正常」，而它和一个真回执长得一模一样。
    """
    base = probe_state.fingerprint(_http())
    assert base == probe_state.fingerprint(_http()), "同一份连接面必须稳定"
    assert base != probe_state.fingerprint(_http(url="https://mcp.example.com/mcp2"))
    assert base != probe_state.fingerprint(_http(headers={"Authorization": "Bearer bbb"}))
    # 凭据表里的**键顺序**不是差异（前端按表单顺序发，两边顺序不保证一样）
    assert probe_state.fingerprint(_http(headers={"A": "1", "B": "2"})) == \
        probe_state.fingerprint(_http(headers={"B": "2", "A": "1"}))
    # 传输方式换了就是另一回事
    assert base != probe_state.fingerprint(
        {"id": "legal", "transport": "stdio", "command": "npx", "args": ["-y", "x"],
         "env": {"Authorization": "Bearer aaa"}})


def test_fingerprint_ignores_what_cannot_change_connectivity():
    """🔴 `tools` / `data_egress` / `enabled` / `skills` **不进指纹**。

    混进来的后果不是"多算一点"：管理员改一个出境口径、保存 ⇒ 胶囊退回「未检测」，
    那是一句**假的**"要重新检测"（它其实什么也没变），而管理员会照着去点一次真出站。
    """
    base = probe_state.fingerprint(_http())
    assert base == probe_state.fingerprint(_http(enabled=False))
    assert base == probe_state.fingerprint(_http(tools={"echo": {"enabled": True}}))
    assert base == probe_state.fingerprint(_http(skills=[{"id": "s1", "tool": "echo"}]))


def test_fingerprint_normalizes_stdio_like_the_store_does():
    """stdio 侧按 `_norm_server` 的口径归一（`strip` / `args` 只留字符串）。

    两边差一个字符 = "永远对不上"，而症状只是"胶囊刷新后没了"。
    """
    a = probe_state.fingerprint({"id": "loc", "transport": "stdio", "command": "npx",
                                 "args": ["-y", "x"], "cwd": ""})
    b = probe_state.fingerprint({"id": "loc", "transport": "stdio", "command": " npx ",
                                 "args": ["-y", "x", 3], "cwd": ""})
    assert a == b, "`command` 的首尾空白与 `args` 里的非字符串都不该算差异"
    assert a != probe_state.fingerprint({"id": "loc", "transport": "stdio",
                                         "command": "npx", "args": ["-y", "y"], "cwd": ""})


# ═══════════════════════════════════════════════════════════
# 2. 记 / 发 / 过期 / 回收
# ═══════════════════════════════════════════════════════════

def test_for_api_only_emits_receipts_that_match_the_stored_config():
    """`for_api` 只发**与传进来那份配置对得上**的回执（那是"库里那份"的化身）。"""
    server = _http()
    probe_state.record(server, {"ok": True, "transport": "http", "stdio": None,
                                "tools": [{"name": "echo"}]})
    hit = probe_state.for_api([server])
    assert hit["legal"]["ok"] is True and hit["legal"]["stale"] is False
    assert hit["legal"]["tool_count"] == 1
    # 库里那份换了地址 ⇒ 回执不成立（**不是**"回执丢了"，是"说的不是这一份"）
    assert probe_state.for_api([_http(url="https://other.example.com/mcp")]) == {}
    # 服务被删了 ⇒ 也没有
    assert probe_state.for_api([]) == {}


def test_receipt_keeps_the_failure_text_and_the_stdio_argv():
    """失败回执要带**原文**与 stdio 的 argv —— 前端拿它重建那句话。

    少了 `stdio` 的话，本地复现出来的症状是「刷新之后那句红字比当场看到的短一截」，
    而两处都看着对（`FileNotFoundError` 的两种来源从此分不出来）。
    """
    server = {"id": "loc", "transport": "stdio", "command": "npx", "args": ["-y", "x"],
              "cwd": "/tmp", "env": {"T": "1"}}
    probe_state.record(server, {
        "ok": False, "error": "连不上", "transport": "stdio",
        "stdio": {"command": "npx", "args": ["-y", "x"], "cwd": "/tmp", "env_names": ["T"]},
        "tools": []})
    got = probe_state.for_api([server])["loc"]
    assert got["error"] == "连不上"
    assert got["stdio"]["args"] == ["-y", "x"]
    assert got["tool_count"] == 0


def test_a_successful_receipt_never_carries_a_stale_error_text():
    """成功那条必须把 `error` 清空 —— 否则界面上一颗绿胶囊底下挂着上次的红字。"""
    server = _http()
    probe_state.record(server, {"ok": False, "error": "上次的失败", "tools": []})
    probe_state.record(server, {"ok": True, "tools": [{"name": "echo"}]})
    got = probe_state.for_api([server])["legal"]
    assert got["ok"] is True and got["error"] == ""


class _Clock:
    """可控的墙钟。⚠️ **换掉 `probe_state` 里那个模块引用**，⛔ 不 patch 全局 `time`
    （那会顺手改掉 pytest 自己的计时）。"""

    def __init__(self, t: float) -> None:
        self.t = t

    def time(self) -> float:
        return self.t


def test_receipt_goes_stale_after_24h_but_is_not_deleted(monkeypatch):
    """🔴 过期 = 翻一个 `stale` 旗，**不删**：那句时刻本身仍是给管理员的信息。

    ⚠️ 时钟是 `time.time()`（墙钟）—— 它要发给前端显示「昨天 14:20」，
    `monotonic` 没有绝对时刻（原点随进程启动变）⇒ 前端只能瞎算。
    """
    clock = _Clock(1_700_000_000.0)
    monkeypatch.setattr(probe_state, "time", clock)
    server = _http()
    probe_state.record(server, {"ok": True, "tools": []})

    assert probe_state.for_api([server])["legal"]["stale"] is False
    clock.t += probe_state.TTL - 1
    assert probe_state.for_api([server])["legal"]["stale"] is False, "差一秒还不算过期"
    clock.t += 2
    got = probe_state.for_api([server])["legal"]
    assert got["stale"] is True, "过了 24h 必须翻旗"
    assert got["at"] == 1_700_000_000.0, "过期不等于删掉 —— 时刻还得在"


def test_record_ignores_a_server_without_an_id():
    probe_state.record({"url": "https://x.example.com/mcp"}, {"ok": True, "tools": []})
    assert probe_state.for_api([_http()]) == {}


def test_retain_only_drops_receipts_of_servers_that_are_gone():
    """🔴 `retain` **不是**"保存了就清空"：留着的那条必须活下来。

    写成"保存即清空"的话，「改完 → 检测 → 保存」（最常见的那条路）会在保存那一刻
    把刚记下的回执抹掉 —— 而本功能的全部意义就是它活过保存与刷新。
    """
    probe_state.record(_http(), {"ok": True, "tools": []})
    probe_state.record({"id": "gone", "transport": "http", "url": "https://g.example.com/mcp"},
                       {"ok": True, "tools": []})
    probe_state.retain(["legal", None, 3])
    assert probe_state.for_api([_http()]) != {}, "还在配置里的服务，回执必须留着"
    assert probe_state.for_api(
        [{"id": "gone", "transport": "http", "url": "https://g.example.com/mcp"}]) == {}


# ═══════════════════════════════════════════════════════════
# 3. 接在 HTTP 面上：GET 只读键 / PUT 不认它 / 保存不许抹
# ═══════════════════════════════════════════════════════════

def _payload(servers, **over):
    cfg = {"enabled": True, "internal_host_allowlist": [], "servers": servers}
    cfg.update(over)
    return cfg


def _save_http():
    return cs.save_config(_payload([{
        "id": "legal", "url": "https://mcp.example.com/mcp", "enabled": True,
        "tools": {"echo": {"enabled": True, "data_egress": "none"}},
        "headers": {"Authorization": "Bearer stored-token"}}]))


URL = "https://mcp.example.com/mcp"


def test_get_returns_probe_state_as_a_readonly_key(sa_client):
    """探过一次 ⇒ `GET` 多一格 `probe_state`，键就是服务 id。

    🔴 不带 `headers` / `env` 发探测（模拟前端"没改凭据"那条路）⇒ 后端回落**库里
    解密后的**那份 ⇒ 指纹对得上。若 `GET` 那边拿掩码去算哈希，这条**必红**。
    """
    _save_http()
    r = sa_client.post("/api/v1/admin/mcp-ext/probe",
                       json={"id": "legal", "url": URL, "tools": {}})
    assert r.status_code == 200 and r.json()["ok"] is True, r.text

    got = sa_client.get("/api/v1/admin/mcp-ext").json()
    assert "probe_state" in got
    entry = got["probe_state"]["legal"]
    assert entry["ok"] is True and entry["stale"] is False and entry["at"] > 0


def test_get_does_not_report_a_receipt_for_a_draft_that_was_never_saved(sa_client):
    """🔴 改了地址、**没保存**就检测 ⇒ 刷新（= 重读 `GET`）后**不许**显示那条回执。

    库里那份没被测过 —— 拿旧回执顶上去，等于对着一份没连过的配置说「连接正常」。
    """
    _save_http()
    sa_client.post("/api/v1/admin/mcp-ext/probe",
                   json={"id": "legal", "url": "https://draft.example.com/mcp", "tools": {}})
    assert "legal" not in sa_client.get("/api/v1/admin/mcp-ext").json()["probe_state"]


def test_probe_then_save_keeps_the_receipt(sa_client):
    """**最常见的那条路**：改完 → 检测 → 保存 ⇒ 回执还在。

    这条钉的是 `PUT` 里那次回收（`retain`）—— 写成"保存即清空"就必红。
    """
    _save_http()
    draft = {"id": "legal", "url": "https://new.example.com/mcp", "tools": {}}
    sa_client.post("/api/v1/admin/mcp-ext/probe", json=draft)
    cfg = sa_client.get("/api/v1/admin/mcp-ext").json()
    cfg["servers"][0]["url"] = "https://new.example.com/mcp"
    assert sa_client.put("/api/v1/admin/mcp-ext", json={
        "enabled": True,
        "internal_host_allowlist": cfg["internal_host_allowlist"],
        "servers": cfg["servers"],
    }).status_code == 200

    entry = sa_client.get("/api/v1/admin/mcp-ext").json()["probe_state"].get("legal")
    assert entry is not None, "保存把刚记下的回执抹掉了（retain 用错了）"
    assert entry["ok"] is True


def test_get_put_round_trip_survives_the_extra_keys(sa_client):
    """🔴 只读附加键：`PUT` **不认**它们 ⇒ `GET` 的响应体原样发回去必须收下。

    这是真正有意义的回环断言（前端"读进来、原样改一改、发回去"就是这条形状）：
    哪天 `PUT` 开始对未知键 400，这一屏会**整个存不了**，而报错里只有一句
    "多余的字段" —— 不会有人说得出是哪个键。
    """
    _save_http()
    cfg = sa_client.get("/api/v1/admin/mcp-ext").json()
    assert set(cfg) >= {"status", "orphans", "builtin_tools", "probe_state"}
    r = sa_client.put("/api/v1/admin/mcp-ext", json=cfg)
    assert r.status_code == 200, r.text


def test_probe_state_in_the_payload_cannot_forge_a_capsule(sa_client):
    """载荷里带一个假的 `probe_state` ⇒ 忽略（**不许**因此显示出胶囊）。

    ⚠️ 即使它长得和真的回执一样：回执只由 `/probe` 记，⛔ 没有"写侧"。
    """
    _save_http()
    cfg = sa_client.get("/api/v1/admin/mcp-ext").json()
    cfg["probe_state"] = {"legal": {"ok": True, "at": 1, "stale": False}}
    assert sa_client.put("/api/v1/admin/mcp-ext", json=cfg).status_code == 200
    assert sa_client.get("/api/v1/admin/mcp-ext").json()["probe_state"] == {}, (
        "没检测过却因为载荷里带了个 probe_state 就显示出胶囊")


def test_stdio_receipt_survives_the_masked_env_round_trip(sa_client):
    """stdio 侧同一条：前端回传掩码 `********` ⇒ 后端回落库里那份 ⇒ 指纹对得上。

    掩码被当成凭据的话，两个指纹（草稿的、库里的）永远不同 ⇒ 胶囊一刷新就没了，
    而**没有任何报错**。
    """
    cs.save_config(_payload([{
        "id": "loc", "transport": "stdio", "command": "npx", "args": ["-y", "x"],
        "cwd": "", "enabled": True, "tools": {}, "env": {"OCTOEVER_TOKEN": "t0k3n"}}]))
    sa_client.post("/api/v1/admin/mcp-ext/probe", json={
        "id": "loc", "transport": "stdio", "command": "npx", "args": ["-y", "x"],
        "cwd": "", "tools": {}, "env": {"OCTOEVER_TOKEN": cs._MASK}})
    entry = sa_client.get("/api/v1/admin/mcp-ext").json()["probe_state"].get("loc")
    assert entry is not None and entry["transport"] == "stdio"
    assert entry["stdio"]["env_names"] == ["OCTOEVER_TOKEN"]
