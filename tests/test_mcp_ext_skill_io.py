"""能力包的**试跑**（工作台步 5）—— `POST /api/v1/admin/mcp-ext/skills/test`。

🔄 **2026-10-01（第三十七批）：这个文件的「导出 / 导入」那半整条撤下了。**
同族的 `/skills/export` 与 `/skills/import` 两条路由已删 —— 理由：服务级导出
（`/servers/export`）**已经带着每个服务的 `skills`** ⇒「搬一台设备」被完全覆盖，
而屏幕上留着两节长得几乎一样的「导出 / 导入」只会让人以为要导两次。
⚠️ 文件名里的 `io` 从此是**历史**（⛔ 不改名：三处交叉引用 + git 历史不值当）。
🔴 撤下时**放弃了一格能力**（拍板认了）：能力包导入能往**已存在**的服务里追加包，
而服务级导入是「撞 id 只跳过、绝不覆盖」⇒ 那一格现在没有通道
（要搬就删掉那个服务重导，或在卡里手工建包）。

下面这一组钉的是"写错就是事故"的那个方向：试跑是 `agent/loop.py::_run_one_tool` 的
**管理面副本**。少跑一段闸门（SSRF / 入参规矩 / 出口脱敏）⇒ 它证明不了"生产会通过"
（那是本端点唯一的价值）；多碰一段运营状态（配额 / 熔断 / 指标）⇒ **改配置顺手改了
生产可用性**，而界面上看不出来。⇒ 两张表都要有用例：**哪些必须真跑**
（脱敏、拦下、拨号前的顺序）与**哪些绝不许碰**。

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
# 0. 权限：试跑端点与既有端点同门（超管专属）
# ═══════════════════════════════════════════════════════════

def test_non_super_admin_cannot_touch_the_skill_endpoints(admin_client):
    """`admin` 连试跑都拿不到 —— 它真出网、真花对方资源，看到的是平台级配置。

    变异：本端点漏挂 `_require_super_admin` ⇒ 这条不再是 403 ⇒ 红。
    🔄 2026-10-01：同族的「导出 / 导入」两个端点已整条撤下 ⇒ 这里只剩试跑一条。
    """
    assert admin_client.post("/api/v1/admin/mcp-ext/skills/test",
                             json={"server": _server(), "skill": _skill()}).status_code == 403


def test_skill_actions_have_an_audit_category():
    """🔴 漏进 `CATEGORY_MAP` **不报错**，会静默落「其他」⇒ 这一笔按板块筛不到。

    变异：从 `CATEGORY_MAP` 删掉这一条 ⇒ 红。
    🔄 2026-10-01：「导出外部能力包」/「导入外部能力包」两个**分类项也随功能删掉了**
    （`src/octoever/utils/audit_log.py`）—— 历史库里那两笔仍查得到（落「其他」，
    不会 KeyError；见 `category_for_action`）。
    """
    from octoever.utils.audit_log import CATEGORY_ORDER, category_for_action

    assert category_for_action("试跑外部能力包") in CATEGORY_ORDER
    assert category_for_action("试跑外部能力包") != "其他"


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


def test_test_refuses_a_multi_tool_pack_when_no_target_is_named(sa_client, _harness):
    """🔴 批 15：包草稿可以装 **N 个**工具，而试跑按定义只拨一次号 ⇒ 没点名时**拒收**。

    规则刻意保守：一个工具就直接用它（老前端的载荷不带 `tool` 照旧能用），
    多个而不点名就报错 —— ⛔ **不猜**。猜错的形态是"试跑绿了、保存后按另一个工具跑"，
    两边都看着对（与本仓「两条路径必须发同一份配置」同一族纪律）。

    变异：去掉那个 `len(named) == 1` 判断、恒取第一个 ⇒ 这次真去拨 `echo` ⇒ `dialed` 非空 ⇒ 红。
    """
    out = _post(sa_client, skill=_skill(tools=["echo", "sum"]), args={"text": "x"})
    assert out["ok"] is False
    assert "只能调一个" in out["error"]
    assert "echo" in out["error"] and "sum" in out["error"]     # 说清是哪几个，管理员才知道选谁
    assert _harness.dial_count() == 0


def test_test_dials_the_named_tool_of_a_multi_tool_pack(sa_client, _harness):
    """点名了 ⇒ 就拨**那一个**（⛔ 不是名单里的第一个）。

    变异：`run_skill_once` 忽略形参 `remote`、恒取 `named[0]` ⇒ 拨的是 `echo` ⇒ 红。
    """
    out = _post(sa_client, skill=_skill(tools=["echo", "sum"]), args={"a": 1}, tool="sum")
    assert out["ok"] is True
    assert _harness.dialed == [("sum", {"a": 1})]
    assert out["remote_tool"] == "sum"


def test_test_still_dials_a_single_tool_pack_without_naming_it(sa_client, _harness):
    """兼容面：老载荷（不带 `tool` 键）+ 包里**恰好一个**工具 ⇒ 照旧能跑。

    变异：把"没点名就报错"写成无条件 ⇒ 这条红（而前两条照样绿 ⇒ 只跑那两条是**假绿**）。
    """
    out = _post(sa_client, skill=_skill(), args={"text": "x"})     # 老形状：`tool: "echo"`
    assert out["ok"] is True
    assert _harness.dialed == [("echo", {"text": "x"})]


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


def test_test_is_audited_too(sa_client, _harness):
    """试跑是一次**真的出网调用**（数据发给了对方）⇒ 必须留痕，但入参与返回内容不进审计。"""
    from octoever.utils.audit_log import list_audit_logs

    _post(sa_client, args={"text": "客户的机密关键词"})
    entries = list_audit_logs(limit=200, action="试跑外部能力包")
    assert entries, "试跑没落审计"
    assert "legal" in entries[0]["detail"] and "echo" in entries[0]["detail"]
    assert "客户的机密关键词" not in str(entries[0])


# ── 变异清单（`scripts/mutate.py tests/test_mcp_ext_skill_io.py --only M1`）──────────
#
# 🆕 批 15：本文件此前**没有** `MUTATIONS`（判据都写了"变异：…"却没人跑）——
# 下面这三条是随「包草稿 1:N、试跑只拨一个」一起补的。⛔ 别只加用例不加清单：
# 没有清单的用例是**空用例**（本仓铁律），而它绿着，看起来比没写还好。
MUTATIONS = [
    (("M1  多工具的草稿**不点名也照跑**（恒取第一个 ⇒ 界面盯着第 2 个工具的参数，"
      "跑的却是第 1 个 —— 结果看着是绿的）"),
     "src/octoever/mcp_ext/loader.py", [
        ('    remote = str(remote or "").strip() or (named[0] if len(named) == 1 else "")',
         '    remote = str(remote or "").strip() or named[0]')]),

    ("M2  试跑**忽略点名的那个**（永远拨名单里的第一个）",
     "src/octoever/mcp_ext/loader.py", [
        ('    remote = str(remote or "").strip() or (named[0] if len(named) == 1 else "")',
         '    remote = named[0]')]),

    ("M3  路由**不把点名的 `tool` 传下去**（管理员点了第 2 个，跑的还是第 1 个）",
     "src/octoever/admin/mcp_ext_routes.py", [
        (('    result = await loader.run_skill_once(server, skill, args, tenant_id=tenant_id,\n'
          '                                         remote=tool or "")'),
         '    result = await loader.run_skill_once(server, skill, args, tenant_id=tenant_id)')]),

    ("M4  读侧只认新形状 `tools`（老配置的 `tool: str` 一律当「没有工具」⇒ 老包全废）",
     "src/octoever/mcp_ext/config_store.py", [
        ('        one = raw.get("tool")\n        if not isinstance(one, str):\n            return None\n        src = [one]',
         '        return None')]),
]
