"""能力包的**试跑 / 导出 / 导入**（工作台步 5）—— `/api/v1/admin/mcp-ext/skills/*`。

三组用例，各钉一条"写错就是事故"的方向：

1. **试跑**：它是 `agent/loop.py::_run_one_tool` 的**管理面副本**。少跑一段闸门
   （SSRF / 入参规矩 / 出口脱敏）⇒ 它证明不了"生产会通过"（那是本端点唯一的价值）；
   多碰一段运营状态（配额 / 熔断 / 指标）⇒ **改配置顺手改了生产可用性**，而界面上看不出来。
   ⇒ 两张表都要有用例：**哪些必须真跑**（脱敏、拦下、拨号前的顺序）与**哪些绝不许碰**。
2. **导出**：只出不进的文件。指不到的选择符**必须 400**（静默少导一个 = 用户以为备份全了）。
3. **导入**：写平台级配置。撞库内同 id **只跳过绝不覆盖**、不自动建服务、
   逐条判决（一条坏数据不许把整批拒掉）、`dry_run` 不落库，
   以及 🔴 **导入不许顺手动连接配置与凭据**（它是"读-改-写"，不是整块替换）。

⚠️ **本文件一句外呼都不许有**：发现与 `call_tool` 都换成假的（见 `_harness`）。
   `_discover_once` 的假表里是两个工具（`echo` / `sum`），于是"孤儿"能被造出来。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app
from octoever.mcp_ext import breaker, bulkhead
from octoever.mcp_ext import config_store as cs
from octoever.mcp_ext import loader, usage

JWT_SECRET = "test-secret-for-mcp-ext-skill-io-0123456789"

URL = "https://mcp.example.com/mcp"


def _text_result(text: str, is_error: bool = False):
    from mcp_types import CallToolResult, TextContent

    return CallToolResult(content=[TextContent(type="text", text=text)], is_error=is_error)


class _Harness:
    """假的出站侧：发现表 + 一次调用的返回（可换成抛异常）。"""

    def __init__(self):
        self.discovered: list[str] = []
        self.dialed: list[tuple[str, dict]] = []
        self.reply = _text_result("远端返回：13800138000")
        self.raise_with: BaseException | None = None

    def dial_count(self) -> int:
        return len(self.dialed)


@pytest.fixture(autouse=True)
def _harness(monkeypatch):
    """🔴 本文件**绝不外呼**：`_discover_once` / `ClientSession` / `_negotiate` 全换假的。

    `run_skill_once` 里那两处是**函数内导入** ⇒ patch 的是**源模块**的属性
    （同 `test_mcp_ext_breaker.py` 的手法）。发现也换掉 ⇒ 每个用例只谈"走了哪条分支"。
    """
    import mcp.client.session as _session_mod
    import mcp.client.streamable_http as _http_mod

    h = _Harness()

    async def _fake_discover(server, **kw):
        h.discovered.append(server["id"])
        if server["id"] == "broken":
            raise RuntimeError("simulated connect failure")
        return ([
            {"name": "echo", "description": "回声", "readonly": True,
             "schema": {"type": "object",
                        "properties": {"text": {"type": "string"}}, "required": ["text"]}},
            {"name": "sum", "description": "求和", "readonly": True,
             "schema": {"type": "object", "properties": {"a": {"type": "number"}}}},
        ], float(loader._DEFAULT_TTL))

    class _FakeSession:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def call_tool(self, name, args, read_timeout_seconds=None):
            h.dialed.append((name, dict(args or {})))
            if h.raise_with is not None:
                raise h.raise_with
            return h.reply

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
    monkeypatch.setattr(_http_mod, "streamable_http_client",
                        lambda *a, **kw: _CM((None, None)))
    monkeypatch.setattr(loader, "_negotiate", _noop_negotiate)

    loader.invalidate()
    loader._refresh_task = None
    breaker.reset()
    bulkhead.reset()
    yield h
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
    return TestClient(app, headers={"Authorization": f"Bearer {_token('sa_io', 'super_admin')}"})


@pytest.fixture
def admin_client():
    return TestClient(app, headers={"Authorization": f"Bearer {_token('admin_io', 'admin')}"})


# ── 造数据的小工具 ─────────────────────────────────────────────

def _server(sid: str = "legal", tools=None, **over) -> dict:
    s = {"id": sid, "url": URL, "enabled": True, "tools": tools or {}}
    s.update(over)
    return s


def _skill(sid: str = "kb_q", **over) -> dict:
    sk = {"id": sid, "tool": "echo", "enabled": True, "name": "问答",
          "description": "查知识库", "allow_args": [], "deny_args": [],
          "rules": {}, "post": {}}
    sk.update(over)
    return sk


def _seed(client, *servers, skills: dict | None = None) -> None:
    """写一份平台配置（**经 `PUT`**，与前端同一条路）。

    `skills` = `{服务id: [能力包, ...]}`，**整体替换**那台服务的能力包列表。
    ⚠️ 不传某台服务 = 那份载荷不带它的 `skills` 键 = 库里那块**不动**
    ⇒ 只要它有 `tools`，读出来就是 `skills_of` **合成**出来的包（一个远端工具一个），
    于是 `_bags()` 里会多出一条与工具同名的包。要"一台干净的新形状服务"就显式传 `[]`。
    """
    base = list(servers) or [_server()]
    r = client.put("/api/v1/admin/mcp-ext",
                   json={"enabled": True, "internal_host_allowlist": [], "servers": base})
    assert r.status_code == 200, r.text
    if skills is None:
        return
    cfg = cs.config_for_api()
    by = {s["id"]: s for s in cfg["servers"]}
    for sid, bags in skills.items():
        by[sid]["skills"] = list(bags)
    r = client.put("/api/v1/admin/mcp-ext",
                   json={"enabled": cfg["enabled"],
                         "internal_host_allowlist": cfg["internal_host_allowlist"],
                         "servers": [by[s["id"]] for s in cfg["servers"]]})
    assert r.status_code == 200, r.text


def _view(client) -> dict:
    r = client.get("/api/v1/admin/mcp-ext")
    assert r.status_code == 200, r.text
    return r.json()


def _bags(client, sid: str) -> list[dict]:
    srv = [s for s in _view(client)["servers"] if s["id"] == sid]
    return srv[0]["skills"] if srv else []


# ═══════════════════════════════════════════════════════════
# 0. 权限：三个新端点与既有端点同门（超管专属）
# ═══════════════════════════════════════════════════════════

def test_non_super_admin_cannot_touch_the_skill_endpoints(admin_client):
    """`admin` 连试跑都拿不到 —— 它真出网、真花对方资源，看到的是平台级配置。

    变异：任一新端点漏挂 `_require_super_admin` ⇒ 那一条不再是 403 ⇒ 红。
    """
    assert admin_client.post("/api/v1/admin/mcp-ext/skills/test",
                             json={"server": _server(), "skill": _skill()}).status_code == 403
    assert admin_client.get("/api/v1/admin/mcp-ext/skills/export").status_code == 403
    assert admin_client.post("/api/v1/admin/mcp-ext/skills/import",
                             json={"payload": {"kind": "octoever.mcp_ext.skills",
                                               "version": 1, "skills": [{}]}}).status_code == 403


def test_skill_actions_have_an_audit_category():
    """🔴 漏进 `CATEGORY_MAP` **不报错**，会静默落「其他」⇒ 这三笔按板块筛不到。

    变异：从 `CATEGORY_MAP` 删掉任一条 ⇒ 红。
    """
    from octoever.utils.audit_log import CATEGORY_ORDER, category_for_action

    for action in ("试跑外部能力包", "导出外部能力包", "导入外部能力包"):
        assert category_for_action(action) in CATEGORY_ORDER
        assert category_for_action(action) != "其他", action


# ═══════════════════════════════════════════════════════════
# 1. 试跑：必须真跑的那几段
# ═══════════════════════════════════════════════════════════

def _post(client, server=None, skill=None, args="__omit__", **extra) -> dict:
    body = {"server": server if server is not None else _server(),
            "skill": skill if skill is not None else _skill()}
    if args != "__omit__":
        body["args"] = args
    body.update(extra)
    r = client.post("/api/v1/admin/mcp-ext/skills/test", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_test_dials_the_draft_and_returns_the_masked_result(sa_client, _harness):
    """真拨号一次，且结果**过了能力包的出口脱敏**（`post.phone`）。

    变异：`run_skill_once` 里跳过 `post_process` ⇒ `result` 里那条手机号还在 ⇒ 红。
    """
    out = _post(sa_client, skill=_skill(post={"phone": True}), args={"text": "13800138000"})
    assert out["ok"] is True
    assert _harness.dialed == [("echo", {"text": "13800138000"})]
    assert out["post_applied"] is True
    assert "[手机号已脱敏]" in out["result"]
    assert "13800138000" not in out["result"]
    assert out["remote_tool"] == "echo"


def test_test_without_args_only_returns_hints_and_never_dials(sa_client, _harness):
    """不带入参 ⇒ 只回入参提示（`ok=None`），**一次都不拨**。

    变异：先拨号再回提示 ⇒ `dialed` 非空 ⇒ 红。
    """
    out = _post(sa_client)                      # args 这个键整个不发
    assert out["ok"] is None
    assert _harness.dial_count() == 0
    assert out["args_hints"] == [{"name": "text", "required": True}]
    assert any("试跑" in n for n in out["notes"])


def test_test_blocks_bad_args_before_dialing(sa_client, _harness):
    """入参规矩拦下 ⇒ 返回判决，且 **远端一次都没被调用**（与生产同顺序）。

    变异：把 `pre_check` 挪到拨号之后 ⇒ `dialed` 非空 ⇒ 红。
    """
    out = _post(sa_client, skill=_skill(deny_args=["text"]), args={"text": "x"})
    assert out["ok"] is False
    assert "拦下" in out["error"]
    assert _harness.dial_count() == 0
    assert any("远端一次都没被调用" in n for n in out["notes"])


def test_test_ssrf_verdict_is_a_200_not_a_500(sa_client, _harness):
    """内网地址的草稿 ⇒ **判决**（`ok=false`），不是 500 —— 试跑自己抛就没人能自助排障。

    变异：去掉 `guard.check_url` ⇒ 变成功（且真的去发现）⇒ 红。
    """
    out = _post(sa_client, server=_server(url="http://127.0.0.1:9/mcp"))
    assert out["ok"] is False
    assert "拒绝" in out["error"]
    assert _harness.dial_count() == 0
    assert _harness.discovered == []          # 闸门在发现之前 ⇒ 连发现都不该发生


def test_test_says_orphan_when_remote_tool_is_gone(sa_client, _harness):
    """包指向的远端工具这次发现里没有 ⇒ 说"孤儿"，不拨号。"""
    out = _post(sa_client, skill=_skill(tool="nope"))
    assert out["ok"] is False
    assert "孤儿" in out["error"]
    assert _harness.dial_count() == 0


def test_test_warns_when_the_tool_is_not_eligible(sa_client, _harness):
    """🔴 工具级闸门不满足时**照跑**（管理员可能正是在配它），但必须说清"生产装不上"。

    变异：删掉那段 `_tool_eligible` 提示 ⇒ 一次成功的试跑会被读成"生产上能用" ⇒ 红。
    """
    out = _post(sa_client, server=_server(tools={"echo": {"enabled": False}}),
                args={"text": "hi"})
    assert out["ok"] is True                  # 照跑
    assert any("不会被装配" in n for n in out["notes"])


def test_test_response_never_carries_credentials(sa_client, _harness):
    """凭据只进不出：草稿里给了明文头，让远端抛错，整个响应里都不许有它。"""
    _harness.raise_with = RuntimeError("boom")
    srv = _server(headers={"Authorization": "Bearer sk-live-DEADBEEF"})
    out = _post(sa_client, server=srv, args={"text": "hi"})
    assert out["ok"] is False
    assert "sk-live-DEADBEEF" not in repr(out)


def test_test_reports_remote_side_error_but_still_masks(sa_client, _harness):
    """对方判成错误 ⇒ `ok=false`，但脱敏照常生效，且说明这是**对方的**报错。"""
    _harness.reply = _text_result("错误：13800138000 不存在", is_error=True)
    out = _post(sa_client, skill=_skill(post={"phone": True}), args={"text": "x"})
    assert out["ok"] is False
    assert "13800138000" not in out["result"]
    assert any("对方服务" in n for n in out["notes"])


# ═══════════════════════════════════════════════════════════
# 2. 试跑：绝不许碰的那几段（配额 / 熔断）
# ═══════════════════════════════════════════════════════════

def test_test_never_counts_toward_quota(sa_client, _harness):
    """🔴 试跑不进 `mcp_ext_calls`、不吃每日额度。

    变异：让试跑复用 `_make_handler`（它的 `finally` 里焊着 `usage.record`）⇒ 红。
    """
    before_all, before_tenant = usage.used_today_all(), usage.used_today("default")
    out = _post(sa_client, args={"text": "hi"})
    assert out["ok"] is True                  # 确实跑成功了
    assert usage.used_today_all() == before_all
    assert usage.used_today("default") == before_tenant


def test_test_never_touches_the_breaker(sa_client, _harness):
    """🔴 对着一个**已跳闸**的服务试跑成功，它仍然跳闸。

    理由：一次配置测试不该顺手清零生产可用性状态（那等于"改配置顺手恢复了服务"）。
    变异：在成功路径上加 `breaker.mark_success(sid)` ⇒ 红。
    """
    for _ in range(8):
        breaker.mark_failure("legal")
    assert breaker.is_open("legal") is True
    out = _post(sa_client, args={"text": "hi"})
    assert out["ok"] is True
    assert breaker.is_open("legal") is True

    # 反向：试跑**失败**也不许把它推得更接近跳闸
    breaker.reset()
    _harness.raise_with = TimeoutError("simulated timeout")
    assert _post(sa_client, args={"text": "hi"})["ok"] is False
    assert breaker.is_open("legal") is False


# ═══════════════════════════════════════════════════════════
# 3. 导出
# ═══════════════════════════════════════════════════════════

def _seed_two(client):
    _seed(client,
          _server("legal", tools={"echo": {"enabled": True, "data_egress": "none"}}),
          _server("other", tools={}),
          skills={"legal": [_skill("kb_q"), _skill("kb_w")],
                  "other": [_skill("kb_q"), _skill("kb_e")]})


def test_export_all_and_subset(sa_client):
    """变异：忽略 `items` ⇒ 子集那一段会回 4 个 ⇒ 红。"""
    _seed_two(sa_client)
    r = sa_client.get("/api/v1/admin/mcp-ext/skills/export")
    assert r.status_code == 200, r.text
    assert "attachment" in r.headers["content-disposition"]
    assert ".json" in r.headers["content-disposition"]
    doc = r.json()
    assert doc["kind"] == "octoever.mcp_ext.skills" and doc["version"] == 1
    assert sorted((i["server_id"], i["skill"]["id"]) for i in doc["skills"]) == [
        ("legal", "kb_q"), ("legal", "kb_w"), ("other", "kb_e"), ("other", "kb_q")]

    r2 = sa_client.get("/api/v1/admin/mcp-ext/skills/export?items=legal:kb_q,other:kb_e")
    assert r2.status_code == 200, r2.text
    assert [(i["server_id"], i["skill"]["id"]) for i in r2.json()["skills"]] == [
        ("legal", "kb_q"), ("other", "kb_e")]        # 顺序跟着选择符


def test_export_never_carries_credentials(sa_client):
    """导出的是能力包 ⇒ 文件里不该出现任何请求头（那是连接配置）。"""
    _seed(sa_client, _server("legal", headers={"Authorization": "Bearer sk-live-LEAK"}),
          skills={"legal": [_skill()]})
    r = sa_client.get("/api/v1/admin/mcp-ext/skills/export")
    assert r.status_code == 200
    assert r.json()["skills"], "种子没写进去，这条用例什么都没验"
    for bad in ("Authorization", "sk-live-LEAK", "headers", "credentials"):
        assert bad not in r.text, bad


def test_export_unknown_selector_is_400_and_names_it(sa_client):
    """🔴 指不到的选择符**必须报错**：静默少导一个 = 用户以为备份全了。

    变异：`missing` 只记不抛 ⇒ 200 且只导出一个 ⇒ 红。
    """
    _seed_two(sa_client)
    r = sa_client.get("/api/v1/admin/mcp-ext/skills/export?items=legal:kb_q,legal:nope")
    assert r.status_code == 400
    assert "legal:nope" in r.json()["detail"]


# ═══════════════════════════════════════════════════════════
# 4. 导入
# ═══════════════════════════════════════════════════════════

def _doc(*items, **over) -> dict:
    d = {"kind": "octoever.mcp_ext.skills", "version": 1, "skills": list(items)}
    d.update(over)
    return d


def _item(sid: str = "legal", skill: dict | None = None) -> dict:
    return {"server_id": sid, "server_url": URL, "skill": skill or _skill()}


def _imp(client, doc, dry: bool = False):
    return client.post("/api/v1/admin/mcp-ext/skills/import",
                       json={"payload": doc, "dry_run": dry})


def test_import_adds_and_tells_whether_it_will_assemble(sa_client):
    _seed(sa_client, _server("legal", tools={
        "echo": {"enabled": True, "data_egress": "none"}}), skills={"legal": []})
    r = _imp(sa_client, _doc(_item()))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["saved"] is True
    assert [a["item"] for a in out["added"]] == ["legal:kb_q"]
    assert out["added"][0]["eligible"] is True
    assert out["skipped"] == []
    assert [sk["id"] for sk in _bags(sa_client, "legal")] == ["kb_q"]


def test_import_not_eligible_names_every_missing_key(sa_client):
    """🔴 导入的包在这台服务上"装不上"是**静默**的（列表里有它、问答时没有它）
    ⇒ 结果必须指名是哪个键、去哪改。

    变异：只回 `eligible: false` 不给理由 ⇒ 红（管理员无从下手）。
    """
    _seed(sa_client, _server("legal", tools={"echo": {}}))
    out = _imp(sa_client, _doc(_item())).json()
    assert out["added"][0]["eligible"] is False
    why = out["added"][0]["eligible_reason"]
    assert "未勾选启用" in why and "未声明数据出境口径" in why
    assert "外部工具" in why


def test_import_same_id_is_skipped_and_never_updated(sa_client):
    """🔴 撞库里同 id ⇒ **只跳过**，库里那份**逐字段不动**。

    变异：改成 UPDATE ⇒ 描述被改写 ⇒ 红。
    """
    _seed(sa_client, _server("legal"),
          skills={"legal": [_skill("kb_q", description="库里原有的说明")]})
    out = _imp(sa_client, _doc(_item(skill=_skill("kb_q", description="文件里的说明")))).json()
    assert out["added"] == []
    assert "已经有同 id" in out["skipped"][0]["reason"]
    assert out["saved"] is False
    assert _bags(sa_client, "legal")[0]["description"] == "库里原有的说明"


def test_import_unknown_server_is_skipped_not_created(sa_client):
    """本批的导出**不含连接配置** ⇒ 目标服务不存在时**不自动建**（建服务要地址与凭据）。

    变异：服务不存在就塞一条只有 id 的空服务 ⇒ 变红（且那条服务连 url 都没有）。
    """
    _seed(sa_client, _server("legal"))
    out = _imp(sa_client, _doc(_item("ghost"))).json()
    assert out["added"] == []
    assert "不自动建服务" in out["skipped"][0]["reason"]
    assert [s["id"] for s in _view(sa_client)["servers"]] == ["legal"]


def test_import_duplicate_ids_inside_the_file_is_400(sa_client):
    """同一份文件里撞 id ⇒ **400**（不是跳过）：跳过会让"留下哪个"取决于遍历顺序。"""
    _seed(sa_client, _server("legal"))
    r = _imp(sa_client, _doc(_item(), _item()))
    assert r.status_code == 400
    assert "重复" in r.json()["detail"]


def test_import_duplicate_check_is_file_level_not_write_level(sa_client):
    """🔴 撞 id 是**文件级**的性质：那两条会不会被跳过（服务不存在 / 库里已有）与它无关。

    ⚠️ 这条是被**变异**逼出来的：只有上面那条用例时，把"文件内撞 id 报错"整段删掉
    仍然会绿 —— 因为那两条会双双进 `pending`，写库时的整体校验又兜了一道 400。
    判别的关键是**注定被跳过的那两条**：它们永远到不了写库，
    于是文件里的重复**再没有任何人会看见**（用户拿到一份"干净导入完成"的假象）。
    """
    _seed(sa_client, _server("legal"))
    r = _imp(sa_client, _doc(_item("ghost"), _item("ghost")))
    assert r.status_code == 400
    assert "重复" in r.json()["detail"]


@pytest.mark.parametrize("doc,keyword", [
    ({"kind": "other.kind", "version": 1, "skills": [{"skill": {}}]}, "kind"),
    ({"kind": "octoever.mcp_ext.skills", "version": 99, "skills": [{"skill": {}}]}, "版本"),
    ({"kind": "octoever.mcp_ext.skills", "version": 1, "skills": []}, "一个能力包都没有"),
    ("not-a-dict", "对象"),
])
def test_import_bad_file_is_400_with_human_message(sa_client, doc, keyword):
    """变异：`_skill_doc_error` 恒返回空串 ⇒ 这四条全部不再 400 ⇒ 红。"""
    r = _imp(sa_client, doc)
    assert r.status_code == 400
    assert keyword in r.json()["detail"]


def test_import_one_bad_item_does_not_kill_the_batch(sa_client):
    """坏条不中断（照 `data_source_routes.py::batch_import` 的 `added/skipped` 口径）。

    变异：把逐条校验换成"直接交给 `save_config` 整体校验" ⇒ 一条坏数据整批 400 ⇒ 红。
    """
    _seed(sa_client, _server("legal", tools={
        "echo": {"enabled": True, "data_egress": "none"}}), skills={"legal": []})
    bad = {"server_id": "legal", "skill": {"id": "kb_bad", "tool": "带 空格 的名字"}}
    r = _imp(sa_client, _doc(bad, _item()))
    assert r.status_code == 200, r.text
    out = r.json()
    assert [a["item"] for a in out["added"]] == ["legal:kb_q"]
    assert len(out["skipped"]) == 1 and out["skipped"][0]["item"] == "legal:kb_bad"
    assert [sk["id"] for sk in _bags(sa_client, "legal")] == ["kb_q"]


def test_import_dry_run_changes_nothing(sa_client):
    """`dry_run` ⇒ 同一套判决，**库里零变化**（发错文件的后悔药）。

    变异：忽略 `dry_run` ⇒ 包真的进去了 / `saved` 变 true ⇒ 红。
    """
    _seed(sa_client, _server("legal"), skills={"legal": []})
    out = _imp(sa_client, _doc(_item()), dry=True).json()
    assert out["dry_run"] is True and out["saved"] is False
    assert [a["item"] for a in out["added"]] == ["legal:kb_q"]
    assert [sk for s in _view(sa_client)["servers"] for sk in s["skills"]] == []


def test_import_notes_how_many_will_be_live(sa_client):
    """🔴 导入的包按文件原值（很可能是启用）⇒ 立即可被模型调用，必须说出来。

    变异：`note` 恒空串 ⇒ 红。
    """
    _seed(sa_client, _server("legal"))
    out = _imp(sa_client, _doc(_item(skill=_skill(enabled=True)),
                              _item(skill=_skill("kb_off", enabled=False)))).json()
    assert "1 个是启用的" in out["note"]
    assert "模型调用" in out["note"]


def test_import_preserves_credentials_and_tool_config(sa_client):
    """🔴 **导入不许顺手改连接配置**：它是"读-改-写"，不是 `PUT` 的整块替换。

    变异：写库载荷省掉 `headers` 键 / 换成"前端回传的整份配置"⇒ 凭据或工具配置被清 ⇒ 红。
    """
    _seed(sa_client, _server("legal",
                             url="https://mcp.example.com/other",
                             headers={"Authorization": "Bearer sk-live-KEEP"},
                             tools={"echo": {"enabled": True, "data_egress": "business",
                                             "url_fields": ["text"]}}))
    assert _imp(sa_client, _doc(_item())).json()["saved"] is True

    srv = [s for s in _view(sa_client)["servers"] if s["id"] == "legal"][0]
    assert srv["credentials_set"] is True
    assert list(srv["headers"]) == ["Authorization"]            # 头还在（值仍是掩码）
    assert srv["tools"]["echo"] == {"enabled": True, "data_egress": "business",
                                    "url_fields": ["text"]}
    assert srv["url"] == "https://mcp.example.com/other"        # 地址也没被动
    # 而库里那份**仍然解得开**（没被二次加密成永久垃圾）
    stored = cs.get_server("legal")                             # decrypt=True
    assert stored["headers"]["Authorization"] == "Bearer sk-live-KEEP"
    assert stored["crypt_failed"] is False


def test_export_then_import_into_another_server(sa_client):
    """整条链路：导出 `legal` 的包 ⇒ 改 `server_id` 为 `other` ⇒ 导进去。

    变异：导入时忽略文件里的 `server_id`、一律按 `server_url` 反查服务 ⇒ 红。
    """
    _seed(sa_client,
          _server("legal", tools={"echo": {"enabled": True, "data_egress": "none"}}),
          _server("other", tools={"echo": {"enabled": True, "data_egress": "none"}}),
          skills={"legal": [_skill("kb_q", description="带着走")], "other": []})

    r = sa_client.get("/api/v1/admin/mcp-ext/skills/export?items=legal:kb_q")
    assert r.status_code == 200, r.text
    doc = r.json()
    doc["skills"][0]["server_id"] = "other"

    out = _imp(sa_client, doc).json()
    assert [a["item"] for a in out["added"]] == ["other:kb_q"]
    assert out["added"][0]["eligible"] is True
    assert [sk["id"] for sk in _bags(sa_client, "legal")] == ["kb_q"]     # 原件没被搬走
    assert _bags(sa_client, "other")[0]["description"] == "带着走"


def test_import_and_export_are_audited_without_content(sa_client):
    """两个面都要留痕，且**审计里不含能力包内容与凭据**（那是客户数据）。

    变异：两个端点不调 `_audit` ⇒ 红。
    """
    from octoever.utils.audit_log import list_audit_logs

    _seed(sa_client, _server("legal", headers={"Authorization": "Bearer sk-live-AUDIT"}),
          skills={"legal": [_skill(description="客户的内部口径")]})
    assert sa_client.get("/api/v1/admin/mcp-ext/skills/export").status_code == 200

    entries = list_audit_logs(limit=200, action="导出外部能力包")
    assert entries, "导出能力包没落审计"
    blob = str(entries[0])
    assert "sk-live-AUDIT" not in blob and "客户的内部口径" not in blob

    assert _imp(sa_client, _doc(_item("other"))).status_code == 200
    entries = list_audit_logs(limit=200, action="导入外部能力包")
    assert entries, "导入能力包没落审计"
    assert "sk-live-AUDIT" not in str(entries[0])


def test_test_is_audited_too(sa_client, _harness):
    """试跑是一次**真的出网调用**（数据发给了对方）⇒ 必须留痕，但入参与返回内容不进审计。"""
    from octoever.utils.audit_log import list_audit_logs

    _post(sa_client, args={"text": "客户的机密关键词"})
    entries = list_audit_logs(limit=200, action="试跑外部能力包")
    assert entries, "试跑没落审计"
    assert "legal" in entries[0]["detail"] and "echo" in entries[0]["detail"]
    assert "客户的机密关键词" not in str(entries[0])
