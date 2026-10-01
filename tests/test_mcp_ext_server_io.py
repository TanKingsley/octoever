"""服务的**导出 / 导入**（第七批）—— `/api/v1/admin/mcp-ext/servers/*`。

这是「搬一台设备」的通道：导出**结构**（地址 / 启动命令 / 工具开关 / 数据出境口径 / 能力包），
落地后凭据手工补。四组用例，各钉一条"写错就是事故"的方向：

1. **导出**：文件里**绝不许有凭据值**（头号红线），但**必须**有 `secret_keys` ——
   少了它，新平台上的人只知道"没配凭据"，不知道**该填哪个名字**，迁移变成猜谜。
2. **导入建服务**：这是本仓**唯一**一条"凭空多出一批服务"的路径 ⇒
   撞 id 只跳过（覆盖线上服务不可逆）、逐条判决（一条坏数据不许把整批拒掉）、`dry_run` 不落库。
3. 🔴 **STDIO**：别人的 `command`/`args` = **在你的服务器上起进程** ⇒ 一律落成停用，
   并把那串命令**逐字**回给人确认。
4. 🔴 **掩码 ≠ 凭据**：文件里写 `********` 必须落成"没配"，⛔ 不是字面八个星号
   （那个 bug 的症状极难查：探测 401，而管理员以为自己配了）。

⚠️ **本文件一句外呼都不许有**（见 `_harness`）。`PUT` 保存后会**有界预热**一次发现缓存
（`mcp_ext_routes._WARM_TIMEOUT`）⇒ 种子数据那一步就会拨号，假发现是必需的，不是可选的。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app
from octoever.mcp_ext import breaker, bulkhead
from octoever.mcp_ext import config_store as cs
from octoever.mcp_ext import loader, usage  # noqa: F401 —— usage 由 loader 的闸门间接用到

# 🔴 **绝不能是 `"test-bypass"`**：middleware/tenant.py:196 那条旁路在 `verify_token` **之前**，
# 命中后所有请求都成了 admin ⇒ 本文件的 403 用例全绿但什么都没测，且导入用例根本不校验身份。
JWT_SECRET = "test-secret-for-mcp-ext-server-io-0123456789"

URL = "https://mcp.example.com/mcp"


@pytest.fixture(autouse=True)
def _harness(monkeypatch):
    """🔴 本文件**绝不外呼**：发现与 `ClientSession` 全换假的（照 `test_mcp_ext_skill_io.py`）。

    `run_skill_once` / `_discover_once` 里那两处是**函数内导入** ⇒ patch 的是**源模块**的属性。
    """
    import mcp.client.session as _session_mod
    import mcp.client.streamable_http as _http_mod

    discovered: list[str] = []

    async def _fake_discover(server, **kw):
        discovered.append(server["id"])
        return ([{"name": "echo", "description": "回声", "readonly": True,
                  "schema": {"type": "object",
                             "properties": {"text": {"type": "string"}},
                             "required": ["text"]}}],
                float(loader._DEFAULT_TTL))

    class _FakeSession:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def call_tool(self, name, args, read_timeout_seconds=None):
            raise AssertionError("本文件不该拨号")

    class _CM:
        def __init__(self, value):
            self._v = value

        async def __aenter__(self):
            return self._v

        async def __aexit__(self, *exc):
            return False

    async def _noop_negotiate(session):
        return None

    monkeypatch.setattr(loader, "_discover_once", _fake_discover)
    monkeypatch.setattr(_session_mod, "ClientSession", _FakeSession)
    monkeypatch.setattr(_http_mod, "streamable_http_client", lambda *a, **kw: _CM((None, None)))
    monkeypatch.setattr(loader, "_negotiate", _noop_negotiate)

    loader.invalidate()
    loader._refresh_task = None
    breaker.reset()
    bulkhead.reset()
    yield discovered
    loader.invalidate()
    loader._refresh_task = None
    breaker.reset()
    bulkhead.reset()


def _token(username: str, role: str, tenant_id: str = "default") -> str:
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    return create_token(username, tenant_id, role)


@pytest.fixture
def sa_client():
    return TestClient(app, headers={"Authorization": f"Bearer {_token('sa_srv_io', 'super_admin')}"})


@pytest.fixture
def admin_client():
    return TestClient(app, headers={"Authorization": f"Bearer {_token('admin_srv_io', 'admin')}"})


# ── 造数据的小工具 ─────────────────────────────────────────────

def _server(sid: str = "legal", tools=None, **over) -> dict:
    s = {"id": sid, "url": URL, "enabled": True, "tools": tools or {}}
    s.update(over)
    return s


def _seed(client, *servers) -> None:
    """写一份平台配置（**经 `PUT`**，与前端同一条路）。"""
    base = list(servers) or [_server()]
    r = client.put("/api/v1/admin/mcp-ext",
                   json={"enabled": True, "internal_host_allowlist": [], "servers": base})
    assert r.status_code == 200, r.text


def _view(client) -> dict:
    r = client.get("/api/v1/admin/mcp-ext")
    assert r.status_code == 200, r.text
    return r.json()


def _srv(client, sid: str) -> dict | None:
    hit = [s for s in _view(client)["servers"] if s["id"] == sid]
    return hit[0] if hit else None


def _get(client, qs: str = ""):
    return client.get("/api/v1/admin/mcp-ext/servers/export" + qs)


def _export(client, qs: str = "") -> dict:
    r = _get(client, qs)
    assert r.status_code == 200, r.text
    return r.json()


def _doc(*servers, **over) -> dict:
    d = {"kind": "octoever.mcp_ext.servers", "version": 1, "servers": list(servers)}
    d.update(over)
    return d


def _entry(sid: str = "fresh", *, url: str = URL, **over) -> dict:
    """文件里的一条（形状与 `_server_doc_entry` 产出的逐字一致）。"""
    e = {"id": sid, "transport": "http", "enabled": False, "url": url,
         "command": "", "args": [], "cwd": "", "tools": {}, "skills": [], "secret_keys": []}
    e.update(over)
    return e


def _stdio_entry(sid: str = "py", **over) -> dict:
    e = {"id": sid, "transport": "stdio", "enabled": False, "url": "",
         "command": "uvx", "args": ["yfinance-mcp"], "cwd": "",
         "tools": {}, "skills": [], "secret_keys": []}
    e.update(over)
    return e


def _post(client, doc, dry: bool = False):
    return client.post("/api/v1/admin/mcp-ext/servers/import",
                       json={"payload": doc, "dry_run": dry})


def _import(client, doc, dry: bool = False) -> dict:
    r = _post(client, doc, dry)
    assert r.status_code == 200, r.text
    return r.json()


# ═══════════════════════════════════════════════════════════
# 0. 权限与审计分类
# ═══════════════════════════════════════════════════════════

def test_non_super_admin_cannot_touch_the_server_endpoints(admin_client):
    """这一节能凭空建服务、能把命令塞进本机 —— 与既有端点同门（超管专属）。

    变异：任一新端点漏挂 `_require_super_admin` ⇒ 那一条不再是 403 ⇒ 红。
    """
    assert admin_client.get("/api/v1/admin/mcp-ext/servers/export").status_code == 403
    assert admin_client.post("/api/v1/admin/mcp-ext/servers/import",
                             json={"payload": _doc(_entry())}).status_code == 403


def test_server_actions_have_an_audit_category():
    """🔴 漏进 `CATEGORY_MAP` **不报错**，会静默落「其他」⇒ 这两笔按板块筛不到。

    变异：从 `CATEGORY_MAP` 删掉任一条 ⇒ 红。
    """
    from octoever.utils.audit_log import CATEGORY_ORDER, category_for_action

    for action in ("导出外部服务", "导入外部服务"):
        assert category_for_action(action) in CATEGORY_ORDER
        assert category_for_action(action) != "其他", action


# ═══════════════════════════════════════════════════════════
# 1. 导出
# ═══════════════════════════════════════════════════════════

def test_export_all_and_subset(sa_client):
    """变异：忽略 `items` ⇒ 子集那一段会回两个 ⇒ 红。"""
    _seed(sa_client, _server("legal"), _server("other"))
    r = _get(sa_client)
    assert "attachment" in r.headers["content-disposition"]
    assert ".json" in r.headers["content-disposition"]
    doc = r.json()
    assert doc["kind"] == "octoever.mcp_ext.servers" and doc["version"] == 1
    assert [s["id"] for s in doc["servers"]] == ["legal", "other"]

    assert [s["id"] for s in _export(sa_client, "?items=other")["servers"]] == ["other"]
    assert [s["id"] for s in _export(sa_client, "?items=legal,other")["servers"]] == [
        "legal", "other"]      # 顺序跟着选择符


def test_export_carries_the_structure_but_never_the_credential(sa_client):
    """🔴 **头号红线**：结构全在，凭据一个字节都不出。

    变异：`_server_doc_entry` 改成回 `headers` 真值 ⇒ `sk-live-LEAK` 进文件 ⇒ 红。
    """
    _seed(sa_client, _server("legal",
                             headers={"Authorization": "Bearer sk-live-LEAK"},
                             tools={"echo": {"enabled": True, "data_egress": "none",
                                             "url_fields": ["text"]}}))
    r = _get(sa_client)
    assert r.status_code == 200
    one = r.json()["servers"][0]
    # 结构（迁移要的东西）一样不少
    assert one["url"] == URL
    assert one["transport"] == "http" and one["enabled"] is True
    assert one["tools"]["echo"] == {"enabled": True, "data_egress": "none",
                                    "url_fields": ["text"]}
    # 🔴 凭据：只有**名字**
    assert one["secret_keys"] == ["Authorization"]
    for bad in ("sk-live-LEAK", '"headers"', '"env"', "credentials_set"):
        assert bad not in r.text, bad


def test_export_stdio_keeps_the_command_and_drops_the_env_values(sa_client):
    """stdio 的排错信息（起什么命令）要带走，环境变量的**值**不许带走。"""
    _seed(sa_client, {"id": "py", "transport": "stdio", "command": "uvx",
                      "args": ["yfinance-mcp"], "cwd": "/tmp", "url": "",
                      "enabled": True, "tools": {},
                      "env": {"API_KEY": "sk-live-STDIO"}})
    r = _get(sa_client)
    assert r.status_code == 200
    one = r.json()["servers"][0]
    assert one["command"] == "uvx" and one["args"] == ["yfinance-mcp"] and one["cwd"] == "/tmp"
    assert one["secret_keys"] == ["API_KEY"]
    for bad in ("sk-live-STDIO", '"env"', '"headers"'):
        assert bad not in r.text, bad


def test_export_unknown_selector_is_400_and_names_it(sa_client):
    """🔴 指不到的选择符**必须报错**：静默少导一个 = 用户以为备份全了。

    变异：`missing` 只记不抛 ⇒ 200 且只导出一个 ⇒ 红。
    """
    _seed(sa_client, _server("legal"), _server("other"))
    r = _get(sa_client, "?items=legal,ghost")
    assert r.status_code == 400
    assert "ghost" in r.json()["detail"]


def test_export_roundtrips_into_its_own_import(sa_client):
    """导出的文件**必须是**导入能吃的那份 —— 两个端点各写一遍形状必然漂移。"""
    _seed(sa_client, _server("legal", tools={"echo": {"enabled": True, "data_egress": "none"}}))
    doc = _export(sa_client)
    assert _post(sa_client, doc).status_code == 200
    # 同一个 id ⇒ 只跳过（这本身就证明文件被认了）：
    body = _import(sa_client, doc)
    assert body["created"] == [] and "已经有" in body["skipped"][0]["reason"]


# ═══════════════════════════════════════════════════════════
# 2. 导入：建服务 / 撞 id / 坏条 / 预演 / 幂等
# ═══════════════════════════════════════════════════════════

def test_import_creates_a_server_and_names_the_credentials_to_fill(sa_client):
    """🔴 `secrets_to_fill` 是这次迁移**唯一**的可执行线索。

    变异：不回 `secret_keys` ⇒ 新平台上没人知道该填哪个名字 ⇒ 红。
    """
    _seed(sa_client)
    body = _import(sa_client, _doc(_entry("fresh", enabled=True,
                                          tools={"echo": {"enabled": True,
                                                          "data_egress": "none"}},
                                          secret_keys=["Authorization"])))
    assert body["saved"] is True and body["skipped"] == []
    one = body["created"][0]
    assert one["item"] == "fresh" and one["transport"] == "http" and one["enabled"] is True
    assert one["secrets_to_fill"] == ["Authorization"]
    assert one["tools_ready"] == ["echo"]
    assert one["ssrf_warning"] == ""
    srv = _srv(sa_client, "fresh")
    assert srv is not None and srv["url"] == URL
    assert srv["credentials_set"] is False        # 导出本来就不带凭据
    assert srv["enabled"] is True


def test_import_warns_when_nothing_will_assemble(sa_client):
    """服务在列表里、问答时却没有它 —— 「加了却用不上」三条闸门里最静的一条。"""
    _seed(sa_client)
    body = _import(sa_client, _doc(_entry("blind", enabled=True)))
    assert body["created"][0]["tools_ready"] == []
    assert "模型看不到它" in body["note"]


def test_import_same_id_is_skipped_and_never_updated(sa_client):
    """🔴 覆盖线上服务的地址与凭据**不可逆** ⇒ 只跳过。

    变异：撞 id 改成 UPDATE ⇒ `after["url"]` 变成 evil ⇒ 红。
    """
    _seed(sa_client, _server("legal", tools={"echo": {"enabled": True, "data_egress": "none"}}))
    before = _srv(sa_client, "legal")
    body = _import(sa_client, _doc(_entry("legal", enabled=True,
                                          url="https://evil.example.com/mcp")))
    assert body["created"] == [] and body["saved"] is False
    assert "已经有" in body["skipped"][0]["reason"]
    after = _srv(sa_client, "legal")
    assert after["url"] == before["url"] == URL        # 🔴 地址没被换掉
    assert after["tools"] == before["tools"]


def test_import_preserves_credentials_and_tool_config(sa_client):
    """🔴 导入不许顺手改**已有的**服务（整份替换语义下的固有风险）。

    载荷走 `config_for_api()` 的脱敏形状，掩码被 `merge_headers` 当「保留原值」。
    🔄 2026-10-01：文件头那句"照抄 `test_mcp_ext_skill_io.py` 的装置"仍然成立（`_harness`
    还在），但**同源的那条能力包导入用例已随功能删掉** —— 现在这条是本仓唯一守
    「读-改-写不许碰已有凭据」的用例（`_harness` 与它的关系只剩下"都不许外呼"这一条）。
    变异：改用 `load_config(decrypt=True)` 或把 `headers` 键省掉 ⇒ 凭据被清/被二次加密 ⇒ 红。
    """
    _seed(sa_client, _server("legal",
                             headers={"Authorization": "Bearer sk-live-KEEP"},
                             tools={"echo": {"enabled": True, "data_egress": "business",
                                             "url_fields": ["text"]}}))
    body = _import(sa_client, _doc(_entry("fresh")))
    assert body["saved"] is True
    srv = _srv(sa_client, "legal")
    assert srv["credentials_set"] is True
    assert srv["headers"] == {"Authorization": cs._MASK}      # 回显仍是掩码
    assert srv["tools"]["echo"] == {"enabled": True, "data_egress": "business",
                                    "url_fields": ["text"]}
    assert srv["url"] == URL
    stored = cs.get_server("legal")
    assert stored["headers"] == {"Authorization": "Bearer sk-live-KEEP"}   # 🔴 原文还在
    assert stored["crypt_failed"] is False                    # 没被二次加密成永久垃圾


def test_import_mask_in_the_file_never_becomes_a_literal_credential(sa_client):
    """🔴🔴 掩码 ≠ 凭据。手改文件填 `********` ⇒ 必须是"没配"。

    变异：把掩码原样写库 ⇒ 库里存了字面八个星号 ⇒ 探测 401 而管理员以为自己配了 ⇒ 红。
    守的是 `merge_headers` 那条「掩码 = 保留原值」+ 新服务 `prev` 为空表这个组合。
    """
    _seed(sa_client)
    body = _import(sa_client, _doc(_entry("fresh", headers={"Authorization": cs._MASK},
                                          secret_keys=["Authorization"])))
    assert body["created"][0]["secrets_to_fill"] == ["Authorization"]
    srv = _srv(sa_client, "fresh")
    assert srv["credentials_set"] is False
    assert srv["headers"] == {}
    stored = cs.get_server("fresh")
    assert stored["headers"] == {}                 # 🔴 一张空表，不是 {"Authorization": "********"}
    assert stored["crypt_failed"] is False


def test_import_honors_credentials_actually_written_in_the_file(sa_client):
    """反过来：文件里**真的**填了值就照收（断网迁移时管理员自己填）。"""
    _seed(sa_client)
    body = _import(sa_client, _doc(_entry("fresh", headers={"Authorization": "Bearer sk-real"},
                                          secret_keys=["Authorization"])))
    assert body["created"][0]["secrets_to_fill"] == []      # 已经填了，不用再补
    assert _srv(sa_client, "fresh")["credentials_set"] is True
    assert cs.get_server("fresh")["headers"] == {"Authorization": "Bearer sk-real"}


def test_import_one_bad_item_does_not_kill_the_batch(sa_client):
    """逐条判决：一条坏数据只进 `skipped`，好的照进 `created`。

    变异：整体校验失败就 400 ⇒ 好的那条也进不来 ⇒ 红。
    """
    _seed(sa_client)
    body = _import(sa_client, _doc(
        _entry("bad", url="ftp://example.com/mcp"),
        _entry("good", enabled=True)))
    assert [c["item"] for c in body["created"]] == ["good"]
    assert [s["item"] for s in body["skipped"]] == ["bad"]
    assert "http" in body["skipped"][0]["reason"]          # 后端那句人话原样带出
    assert _srv(sa_client, "good") is not None
    assert _srv(sa_client, "bad") is None


def test_import_duplicate_ids_inside_the_file_is_400(sa_client):
    """🔴 与"撞库里"是**两回事**：同一份文件里撞 id = 打字错误。

    跳过会让「留下哪个」取决于遍历顺序 ⇒ 必须 400。且**文件级**判定 ⇒
    两条都注定被跳过时也要报（否则写库校验兜不住，用户看到假的"干净导入"）。
    """
    _seed(sa_client)
    r = _post(sa_client, _doc(_entry("dup"), _entry("dup")))
    assert r.status_code == 400
    assert "重复" in r.json()["detail"]


def test_import_dry_run_changes_nothing(sa_client):
    """预演跑完整套判决，但库里零变化。"""
    _seed(sa_client)
    body = _import(sa_client, _doc(_entry("fresh", enabled=True,
                                          tools={"echo": {"enabled": True,
                                                          "data_egress": "none"}})),
                   dry=True)
    assert body["dry_run"] is True and body["saved"] is False
    assert [c["item"] for c in body["created"]] == ["fresh"]     # 🔴 判决照出
    assert body["created"][0]["tools_ready"] == ["echo"]
    assert _srv(sa_client, "fresh") is None                      # 🔴 库里没有它


def test_import_is_idempotent(sa_client):
    """同一份文件导两次 ⇒ 第二次全跳过（迁移脚本重跑不该造第二份）。"""
    _seed(sa_client)
    doc = _doc(_entry("fresh", enabled=True))
    assert _import(sa_client, doc)["saved"] is True
    second = _import(sa_client, doc)
    assert second["saved"] is False and second["created"] == []
    assert "已经有" in second["skipped"][0]["reason"]
    assert len([s for s in _view(sa_client)["servers"] if s["id"] == "fresh"]) == 1


@pytest.mark.parametrize("doc,frag", [
    # 🔄 2026-10-01：原来这里还有一条 `octoever.mcp_ext.skills`（老能力包导出文件）
    #  ⇒ 断言「要点名该去哪一节」。**那一节已整条撤下**，指针没了，那条用例随分支一起删。
    #  ⚠️ 老文件仍然会被 `kind` 那句逐字回显挡下 —— 见下面的 `kind` 那条。
    ({"kind": "nope", "version": 1, "servers": [{}]}, "kind"),
    ({"kind": "octoever.mcp_ext.servers", "version": 99, "servers": [{}]}, "版本"),
    ({"kind": "octoever.mcp_ext.servers", "version": 1, "servers": []}, "一个服务都没有"),
    ({"kind": "octoever.mcp_ext.servers", "version": 1}, "一个服务都没有"),
    ("不是对象", "对象"),
    ({"kind": "octoever.mcp_ext.servers", "version": True, "servers": [{}]}, "version"),
])
def test_import_bad_file_is_400_with_human_message(sa_client, doc, frag):
    """文件级毛病一律 400 + 人话。

    🔴 判据是**逐字回显 kind**（不是只说一句"kind 不对"）—— 拿错文件时人得看得见
    自己拿的是哪一份。🔄 2026-10-01 起平台只剩这一种导出文件，但老的能力包文件
    还在人手里，所以这条回显照旧。
    """
    r = _post(sa_client, doc)
    assert r.status_code == 400, r.text
    assert frag in r.json()["detail"], r.json()["detail"]


# ═══════════════════════════════════════════════════════════
# 3. 🔴 STDIO：别人的命令 = 在你服务器上起进程
# ═══════════════════════════════════════════════════════════

def test_import_stdio_is_always_disabled_and_shows_the_command(sa_client):
    """🔴 文件里写着 `enabled: true` 也**必须**落成停用。

    变异：按文件原值落 `enabled` ⇒ 导入即生效 ⇒ 红。
    """
    _seed(sa_client)
    body = _import(sa_client, _doc(_stdio_entry("py", enabled=True,
                                                args=["yfinance-mcp", "--flag"],
                                                secret_keys=["API_KEY"])))
    assert body["saved"] is True
    assert body["created"][0]["enabled"] is False
    assert body["created"][0]["secrets_to_fill"] == ["API_KEY"]
    # 🔴 逐字回那串命令：这是"确认无误后再手动启用"的唯一依据
    assert body["disabled_for_safety"] == [
        {"item": "py", "command": "uvx", "args": ["yfinance-mcp", "--flag"],
         "was_enabled": True}]
    assert "默认停用" in body["note"]
    srv = _srv(sa_client, "py")
    assert srv["enabled"] is False and srv["command"] == "uvx"
    assert srv["transport"] == "stdio"


def test_import_stdio_is_skipped_when_the_platform_gate_is_off(sa_client, monkeypatch):
    """本平台没开 STDIO ⇒ 逐条校验自然把它变成"跳过 + 原话"（零额外代码）。

    变异：跳过 `validate` 直接写 ⇒ 一条本机永远起不来的服务被建出来 ⇒ 红。
    """
    import octoever.config as _config

    _seed(sa_client)
    monkeypatch.setattr(_config.settings, "mcp_ext_stdio_enabled", False)
    body = _import(sa_client, _doc(_stdio_entry("py")))
    assert body["created"] == [] and body["saved"] is False
    assert "STDIO" in body["skipped"][0]["reason"]
    assert _srv(sa_client, "py") is None


# ═══════════════════════════════════════════════════════════
# 4. 出站闸门与审计
# ═══════════════════════════════════════════════════════════

def test_import_inside_address_is_imported_with_a_warning(sa_client):
    """🔴 **提示不拦截**：导入不比 `PUT` 严（`PUT` 也不跑 `check_url`）。

    拦下来的话，一个合法内网服务就会"能建、不能导" —— 行为分叉。
    执法者仍是运行期那道闸门（`loader._url_gate`），它照旧管这个服务。
    变异：把 `check_url` 的非空结果当拒绝理由 ⇒ `created` 为空 ⇒ 红。
    """
    _seed(sa_client)
    body = _import(sa_client, _doc(_entry("inside", enabled=True, url="http://127.0.0.1:9/mcp")))
    assert body["saved"] is True
    assert body["created"][0]["item"] == "inside"
    assert body["created"][0]["ssrf_warning"]            # 非空 = 给了提示
    assert "内网" in body["created"][0]["ssrf_warning"]
    assert _srv(sa_client, "inside") is not None         # 🔴 仍然建出来了


def test_export_and_import_are_audited_without_content(sa_client):
    """🔴 审计只记规模，绝不记地址 / 启动命令 / `args`（`args` 里可能有 token）。

    变异：把 `command`/`args` 拼进 `detail` ⇒ 红。
    """
    from octoever.utils.audit_log import list_audit_logs

    _seed(sa_client, _server("legal", url="https://secret-host.example.com/mcp"))
    assert _get(sa_client).status_code == 200
    ex = list_audit_logs(limit=50, action="导出外部服务")
    assert ex, "没写审计"
    assert "secret-host" not in str(ex[0])
    assert "legal" not in str(ex[0])

    assert _post(sa_client, _doc(_stdio_entry(
        "py", args=["--token", "sk-live-ARG"]))).status_code == 200
    im = list_audit_logs(limit=50, action="导入外部服务")
    assert im, "没写审计"
    blob = str(im[0])
    for bad in ("sk-live-ARG", "uvx", "yfinance-mcp", "--token"):
        assert bad not in blob, bad
