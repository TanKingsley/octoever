"""外部工具的平台级配置面（`/api/v1/admin/mcp-ext`）—— ⑤ P0b 的管理侧。

三条线，每条都对应一个"写错就是事故"的方向：

1. **凭据只进不出**：`GET` 只回掩码 + `credentials_set`；探针的失败文本也不带凭据。
2. **写后立即生效**：`PUT` 内部 `save_config` 会失效发现缓存 ⇒ 不用等满 TTL。
3. **mutating 端点写审计，且审计里不含 headers**；动作名必须在 `CATEGORY_MAP` 里有归属
   （漏了**不报错**，它会静默落进「其他」—— 于是"平台的数据发给谁"这条记录在筛选时看不见）。

⚠️ 超管判定复用 `admin/routes._require_super_admin`（本仓有两份副本，本文件不重构它）。
"""

from __future__ import annotations

import json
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

    async def _fake(server, **kw):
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


def test_get_exposes_the_platform_builtin_tool_catalog(sa_client):
    """🆕 门户那组「内置工具·点一下=停用」的 chip 靠这个键画。

    🔴 它**必须在同一个 GET 里回来**（零新端点）：门户已经在读这个端点且是
    fail-soft 的（取不到就画空清单，不弹错）。给 `builtin_tool_catalog` 单开一个
    端点的话，那一档权限与 fail-soft 口径要再写一遍。

    变异：把 `cfg["builtin_tools"] = builtin_tool_catalog()` 那行删掉 ⇒ 变红。
    """
    from octoever.agent.tools import TOOL_REGISTRY

    body = sa_client.get("/api/v1/admin/mcp-ext").json()
    assert [b["name"] for b in body["builtin_tools"]] == list(TOOL_REGISTRY)
    assert all(b["description"] for b in body["builtin_tools"]), "chip 的 title 会是空的"


def test_builtin_tool_catalog_is_not_writable(sa_client):
    """🔴 这个键**只出不进**：`PUT` 不认它（`save_config` 只写自己的白名单）。

    理由不是洁癖，而是 GET→PUT 回环是**门户的标准动作**（改个地址就整份回传）：
    只要 `PUT` 认了它，一次回环就会把「平台工具清单」当成配置写进库里 ——
    而它下次读出来就是**陈旧副本**，加了工具也不出现（正是这个键要防的那件事）。

    变异：在 `save_config` 的 `out` 里加一句 `cfg.get("builtin_tools")` ⇒ 变红。
    """
    view = sa_client.get("/api/v1/admin/mcp-ext").json()
    view["builtin_tools"] = [{"name": "伪造的工具", "description": "x"}]
    assert sa_client.put("/api/v1/admin/mcp-ext", json=view).status_code == 200

    body = sa_client.get("/api/v1/admin/mcp-ext").json()
    assert "伪造的工具" not in [b["name"] for b in body["builtin_tools"]]
    # 库里那一份（JSON 文本）也不许出现它 —— 否则下次读出来就是陈旧副本
    raw = get_override(cs.KEY)
    assert raw is not None, "这次 PUT 应该真的写了库"
    assert "builtin_tools" not in raw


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

    async def _hang(server, **kw):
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


def test_probe_returns_the_input_schema(sa_client):
    """🔴 探针要回**入参 schema**：能力包的「入参规矩」是按**参数名**写的，而参数名
    只有对方知道（`@_fake_discovery` 给的 `echo` 有一个 `text` 入参）。

    这条**不考"页面画得对不对"**，只钉住这个事实：**这个键真的被发出来了**。
    缺了它的症状在管理面**完全不可见** —— 表单照样渲染、保存照样成功，
    只是参数名只能靠猜，猜错时那条规矩**永不生效且不报错**（全屏绿的死规矩）。
    ⇒ 删掉 `loader.probe` 里那行 `input_schema` 本用例必红。
    """
    r = sa_client.post("/api/v1/admin/mcp-ext/probe",
                      json={"id": "legal", "url": "https://mcp.example.com/mcp"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True, body

    echo = next(t for t in body["tools"] if t["name"] == "echo")
    assert echo["input_schema"] == {
        "type": "object", "properties": {"text": {"type": "string"}}}
    # 形状统一：**每一个**工具都带这个键（前端不必判键存在）
    assert all("input_schema" in t for t in body["tools"])


def _probe_with_tools(sa_client, tools: dict) -> dict:
    r = sa_client.post("/api/v1/admin/mcp-ext/probe",
                       json={"id": "legal", "url": "https://mcp.example.com/mcp",
                             "tools": tools})
    assert r.status_code == 200, r.text
    return next(t for t in r.json()["tools"] if t["name"] == "echo")


def test_probe_reason_names_the_gate_that_is_actually_missing(sa_client):
    """🔴 探针的 `reason` 必须说**现在真的缺的那一条**，⛔ 不许提已经不作数的那一条。

    ## 这条用例的两次翻转，都记一下

    ① 最早文案把两条合成一句「本平台未启用该工具（需勾选启用并声明数据出境口径）」：
       管理员**已经勾上启用**、只是没选口径，读到的仍是"需勾选启用" ⇒ 反复去点那个
       本来就勾好的框，查不出来（`crawl` 侧 v0.74 同一条教训：一次报全 + 给证据）。
    ② 🔄 **2026-10-01**：`data_egress` 那道闸门整体退役（见 `_tool_blockers` 的墓志）
       ⇒ 缺键的工具**本来就该 `eligible`**。所以今天的判据是**反面**的：
       reason **一个字都不许再提"数据出境口径"** —— 提了就是在指一条不存在的闸门。

    🔴 第 ① 条断言（缺键 ⇒ 装得上）与第 ② 条（没勾启用 ⇒ 只报启用）**必须成对**：
    只留 ② 的话，一个"仍然按缺键拦住、只是换个说辞"的实现照样绿。

    变异：把 `egress_unset` 那支加回 `_tool_blockers` ⇒ ① 红（catalog 的 B7⁺ 就是这条）。
    """
    # ① 勾了启用、**缺 `data_egress`** ⇒ 装得上，且没有任何理由
    no_egress = _probe_with_tools(sa_client, {"echo": {"enabled": True}})
    assert no_egress["eligible"] is True, no_egress["reason"]
    assert no_egress["reason"] is None, no_egress["reason"]

    # ② 表态了口径、没勾启用 ⇒ 只许说启用那一档，⛔ 且不许再提"数据出境口径"
    only_toggle = _probe_with_tools(sa_client, {"echo": {"enabled": False,
                                                         "data_egress": "none"}})
    assert only_toggle["eligible"] is False
    assert "未启用该工具" in only_toggle["reason"], only_toggle["reason"]
    assert "数据出境口径" not in only_toggle["reason"], \
        f"报了「数据出境口径」—— 那道闸门已经退役了：{only_toggle['reason']}"

    # ③ 两条都齐 ⇒ 与 ① 同结论（`eligible` 与 `reason` 必须同进同退）
    ok = _probe_with_tools(sa_client, {"echo": {"enabled": True, "data_egress": "none"}})
    assert ok["eligible"] is True
    assert ok["reason"] is None, ok["reason"]


# ═══════════════════════════════════════════════════════════
# 3b. ⑥ 能力包：HTTP 面的往返、人话 400、孤儿信号
# ═══════════════════════════════════════════════════════════

def _skill(sid="a", tool="echo", **over):
    sk = {"id": sid, "tool": tool, "enabled": True}
    sk.update(over)
    return sk


def test_skills_round_trip_through_the_admin_api(sa_client):
    """`PUT` → `GET` 往返：能力包**逐字段原样回来**（前端要靠它编辑）。

    变异：`config_for_api` 不回显 `skills`（或 `save_config` 重建时把它丢了）
    ⇒ 变红。症状是"保存成功，但界面上的包全没了"——与 ④/⑤ 同一类失败。
    """
    r = sa_client.put("/api/v1/admin/mcp-ext", json=_payload(servers=[{
        "id": "legal", "url": "https://mcp.example.com/mcp", "enabled": True, "tools": {},
        "skills": [_skill("law_search", name="法规检索",
                          description="查法规原文", rules={"url": {"hosts": ["gov.cn"]}},
                          post={"phone": True, "max_chars": 2000})]}]))
    assert r.status_code == 200, r.text

    sk = sa_client.get("/api/v1/admin/mcp-ext").json()["servers"][0]["skills"][0]
    assert sk["id"] == "law_search" and sk["tools"] == ["echo"] and sk["enabled"] is True
    assert sk["name"] == "法规检索" and sk["description"] == "查法规原文"
    assert sk["rules"] == {"url": {"hosts": ["gov.cn"]}}
    assert sk["post"] == {"phone": True, "max_chars": 2000}


def test_bad_skills_are_400_not_500(sa_client):
    """🔴 能力包写错 ⇒ **400 + 人话**（不是 500，也不是静默丢掉那个包）。

    静默丢的症状最坏：管理员对着屏幕看到包配好了，库里却没有 —— 而工具**照样能调**，
    于是他以为域名收窄生效了。变异：`skills` 的校验抛的不是 `ConfigError` ⇒ 变红。
    """
    cases = [
        ("skills 不是数组", {"skills": {"a": {}}}),
        ("id 撞名", {"skills": [_skill("dup"), _skill("dup")]}),
        ("id 不是合法形状", {"skills": [_skill("有中文")]}),
        ("hosts 是空数组（歧义）", {"skills": [_skill(rules={"url": {"hosts": []}})]}),
        ("rules 里有拼错的键", {"skills": [_skill(rules={"url": {"host": ["gov.cn"]}})]}),
        ("post 里有拼错的键", {"skills": [_skill(post={"mask": True})]}),
    ]
    for why, over in cases:
        payload = _payload(servers=[{"id": "legal", "url": "https://mcp.example.com/mcp",
                                     "enabled": True, "tools": {}, **over}])
        r = sa_client.put("/api/v1/admin/mcp-ext", json=payload)
        assert r.status_code == 400, f"[{why}] 没有 400：{r.status_code} {r.text}"
        assert r.json()["detail"], f"[{why}] 400 但没给原因"
    assert get_override(cs.KEY) is None, "校验失败却写了库"


def test_get_reports_orphan_skills(sa_client):
    """🔴 `orphans` 出现在 `GET` 的**顶层**（D12：不进 `status()`）。

    假发现固定返回 `echo` ⇒ 指向 `gone` 的包就是孤儿，指向 `echo` 的**不是**
    （成对断言：一个恒报全部或恒报空的实现过不了这两半）。

    变异：`get_mcp_ext` 不加 `cfg["orphans"]`（或改成恒 `{}`）⇒ 变红。
    """
    sa_client.put("/api/v1/admin/mcp-ext", json=_payload(servers=[{
        "id": "legal", "url": "https://mcp.example.com/mcp", "enabled": True, "tools": {},
        "skills": [_skill("good", tool="echo"), _skill("lost", tool="gone")]}]))
    body = sa_client.get("/api/v1/admin/mcp-ext").json()
    assert body["orphans"] == {"legal": [{"skill_id": "lost", "remote_tool": "gone"}]}
    # 顺带钉住"孤儿**不是** status 的键"（那个集合被 `test_mcp_ext_status_keys.py`
    # 钉死为恰好 10 个，且它在 `empty_toolset_reason` 的热路径上）
    assert "orphans" not in body["status"]


def test_get_orphans_is_empty_when_every_pack_resolves(sa_client):
    """成对的一半：没有孤儿时那是个**空 dict**（前端 `Object.keys(...).length` 直接可用）。"""
    sa_client.put("/api/v1/admin/mcp-ext", json=_payload(servers=[{
        "id": "legal", "url": "https://mcp.example.com/mcp", "enabled": True, "tools": {},
        "skills": [_skill("good", tool="echo")]}]))
    assert sa_client.get("/api/v1/admin/mcp-ext").json()["orphans"] == {}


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

    for action in ("修改外部工具配置", "检测外部工具服务",
                   "修改外部工具平台开关", "修改外部服务配置"):
        assert category_for_action(action) != "其他", action
        assert category_for_action(action) in CATEGORY_ORDER


def test_probe_is_audited_too(sa_client):
    """探针要连一次第三方（管理员在验证凭据）⇒ 也留痕。"""
    from octoever.utils.audit_log import list_audit_logs

    sa_client.post("/api/v1/admin/mcp-ext/probe",
                   json={"id": "legal", "url": "http://10.0.0.5/mcp", "tools": {}})
    entries = list_audit_logs(limit=200, action="检测外部工具服务")
    assert entries and "legal" in entries[0]["detail"]


# ═══════════════════════════════════════════════════════════
# 5. 🆕 STDIO 传输（2026-09-30）：两个管理入口按传输分岔
# ═══════════════════════════════════════════════════════════

def _stdio_payload(**over):
    srv = {"id": "loc", "transport": "stdio", "command": "npx",
           "args": ["-y", "@modelcontextprotocol/server-everything"], "cwd": "",
           "env": {"OCTOEVER_TOKEN": "t0k3n"}, "enabled": True, "tools": {}}
    srv.update(over)
    return _payload(servers=[srv])


def _capture_discovery(monkeypatch) -> dict:
    """抓住**拨号那一刻**的 server 字典（`_fake_discovery` 只记 id，不够用）。"""
    seen: dict = {}

    async def _cap(server, **kw):
        seen.clear()
        seen.update(server)
        return ([{"name": "echo", "description": "回声", "readonly": True,
                  "schema": {"type": "object"}}], float(loader._DEFAULT_TTL))

    monkeypatch.setattr(loader, "_discover_once", _cap)
    return seen


def test_probe_reports_transport_and_args_but_never_env_values(sa_client, monkeypatch):
    """🔴 **探针不能成为绕开 `GET` 脱敏的那条路**：stdio 只回环境变量的**名字**。

    `command` / `args` 要照原样回（它们不落库，且这是排查"我配的 argv 到底是什么"
    的唯一手段）—— 但 `env` 的值一个字符都不许出现在响应里。
    变异：把 `_probe_transport_info` 的 `env_names` 改成回 `env` ⇒ 红。
    """
    cs.save_config(_stdio_payload())
    _capture_discovery(monkeypatch)

    r = sa_client.post("/api/v1/admin/mcp-ext/probe", json={
        "id": "loc", "transport": "stdio", "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-everything"], "cwd": "", "tools": {}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True, body
    assert body["transport"] == "stdio"
    assert body["stdio"] == {
        "command": "npx", "cwd": "",
        "args": ["-y", "@modelcontextprotocol/server-everything"],
        "env_names": ["OCTOEVER_TOKEN"],
    }
    assert "t0k3n" not in r.text, "探针把环境变量的**值**回显出来了"


def test_probe_stdio_falls_back_to_the_stored_env(sa_client, monkeypatch):
    """草稿没带凭据 ⇒ 用库里那份解密后的（**值真的走到了拨号那一步**）。

    只断言"响应里有名字"是不够的：一个**什么都不回落**的实现照样能让名字出现
    （名字是从草稿算的）。判据是拨号那一刻 `server` 里带的 env。
    症状（若丢了这条）：stdio 工具在管理面看着齐全，一到问答就报 401。
    """
    cs.save_config(_stdio_payload())
    seen = _capture_discovery(monkeypatch)

    sa_client.post("/api/v1/admin/mcp-ext/probe", json={
        "id": "loc", "transport": "stdio", "command": "npx", "args": [], "tools": {}})
    assert seen.get("env") == {"OCTOEVER_TOKEN": "t0k3n"}, seen.get("env")


def test_probe_masked_env_is_treated_as_not_given(sa_client, monkeypatch):
    """🔴 前端把 `GET` 的掩码原样回传时，**掩码不是凭据**。

    不认这一条的话，「检测」会拿着 `********` 去拨号 —— 远端回 401，
    管理员看到"认证失败"而配置其实是对的（查不出来的那种错）。
    （http 的 `headers` 走的是同一条判据，历史行为一并被这条钉住。）
    """
    cs.save_config(_stdio_payload())
    seen = _capture_discovery(monkeypatch)

    sa_client.post("/api/v1/admin/mcp-ext/probe", json={
        "id": "loc", "transport": "stdio", "command": "npx", "args": [], "tools": {},
        "env": {"OCTOEVER_TOKEN": cs._MASK}})
    assert seen.get("env") == {"OCTOEVER_TOKEN": "t0k3n"}, seen.get("env")


def test_probe_without_transport_falls_back_to_the_stored_one(sa_client, monkeypatch):
    """🔴 草稿没带 `transport` ⇒ 回落库里的，**不许**判成 http。

    判成 http 的后果不是"报一句错"那么轻：stdio 服务的 `url` 按定义是空串 ⇒
    报「缺少外部服务地址」，而那一格在界面上**根本不存在** —— 管理员无处可改。
    """
    cs.save_config(_stdio_payload())
    seen = _capture_discovery(monkeypatch)

    r = sa_client.post("/api/v1/admin/mcp-ext/probe",
                       json={"id": "loc", "url": "", "command": "npx", "tools": {}})
    assert r.status_code == 200, r.text
    assert r.json()["transport"] == "stdio"
    assert seen.get("transport") == "stdio"


def test_probe_stdio_without_command_is_a_400(sa_client):
    """stdio 缺启动命令 ⇒ 400 人话（与 http 缺地址那条对称）。"""
    r = sa_client.post("/api/v1/admin/mcp-ext/probe",
                       json={"id": "loc", "transport": "stdio", "url": "", "tools": {}})
    assert r.status_code == 400
    assert "启动命令" in r.json()["detail"]


def test_probe_failure_exits_carry_the_same_shape(sa_client):
    """🔴 **四个出口形状统一**：连形状都没走到的那三个出口也要带 `transport`/`stdio`。

    前端按 `d.transport === 'stdio'` 渲染那一块 ⇒ 缺键的出口会让界面在**失败时**
    表现成另一副样子（而失败正是它最该说清楚的时候）。
    """
    # 失败出口之一：凭据解密失败（`crypt_failed`）—— 形状必须在**它**身上也齐。
    # ⚠️ 刻意不用"地址不合法"来造这个失败：stdio 的 `_url_gate` 本来就**跳过**地址判定
    # （它没有"我们要拨的地址"这一说），拿它当失败源会写出一条假用例。
    r = sa_client.post("/api/v1/admin/mcp-ext/probe",
                       json={"id": "loc", "transport": "stdio", "command": "npx",
                             "crypt_failed": True, "tools": {}})
    body = r.json()
    assert body["ok"] is False, body
    assert body["transport"] == "stdio" and body["stdio"]["command"] == "npx"

    r2 = sa_client.post("/api/v1/admin/mcp-ext/probe",
                        json={"id": "legal", "url": "https://mcp.example.com/mcp"})
    assert r2.json()["transport"] == "http" and r2.json()["stdio"] is None


def test_skill_test_stdio_without_command_is_a_400(sa_client):
    """试跑与探针**共用**那一份连接字段判据（各写一遍的漂移形态是
    "探针连得上、试跑连不上"，而两屏是同一个流程里点的）。"""
    r = sa_client.post("/api/v1/admin/mcp-ext/skills/test", json={
        "server": {"id": "loc", "transport": "stdio", "url": ""},
        "skill": {"id": "s1", "tool": "echo"}})
    assert r.status_code == 400
    assert "启动命令" in r.json()["detail"]


def test_audit_records_the_transport_per_server(sa_client):
    """🔴 审计要记**传输类型**：它决定"这次改的是不是一个会在本机起子进程的口子"。
    ⛔ 但 `command` / `args` **一个字都不许进审计**（`args` 里可能有 token）。"""
    from octoever.utils.audit_log import list_audit_logs

    sa_client.put("/api/v1/admin/mcp-ext", json=_payload(servers=[
        {"id": "legal", "url": "https://mcp.example.com/mcp", "enabled": True, "tools": {}},
        {"id": "loc", "transport": "stdio", "command": "npx",
         "args": ["-y", "--token=secr3t-argv"], "enabled": True, "tools": {}},
    ]))
    e = list_audit_logs(limit=200, action="修改外部工具配置")[0]
    assert "loc(stdio)" in e["detail"] and "legal(http)" in e["detail"], e["detail"]
    assert "secr3t-argv" not in e["detail"], "审计里带了命令行参数"


# ═══════════════════════════════════════════════════════════
# 6. 局部写：一次只写一片（🆕 第六十二批 ——「每张卡片自己那颗保存按钮」）
#
# 🔴 这一节存在的唯一理由是一条**静默清空**：`save_config` 对缺键是**清空**语义
# （`enabled` 缺 ⇒ 关、`internal_host_allowlist` 缺 ⇒ 空、`servers` 缺 ⇒ 全删），
# 而一张卡片的载荷天然只带自己那一格。所以"每张卡一颗保存按钮"必须配只收一片的端点，
# 否则字面上的"只存这一张" = 一保存就把整份配置洗掉、而 HTTP 是 **200**。
# ═══════════════════════════════════════════════════════════

def _raw() -> dict:
    """库里那份的**原始** JSON（凭据仍是密文）。

    🔴 "没碰的那条没被改"只能这样证：`load_config()` 会过 `_norm_server`，
    它对读不出来的条目是"整条丢掉"、对字段是"重建" —— 拿它当尺子量不出"原样"。
    """
    return json.loads(get_override(cs.KEY))


def _plain(item: dict) -> dict:
    """把原始条目里的凭据解回明文。

    ⚠️ 比"没变"时**不能比密文**：`save_config` 每次保存都用新 nonce 重新加密，
    逐字节比对会把"内容一模一样"判成变红了。
    """
    out = dict(item)
    for k in ("headers", "env"):
        if isinstance(out.get(k), dict):
            out[k] = cs._decrypt_secret_map(out[k])[0] or {}
    return out


def _two_servers(**over):
    """两条服务（http 带凭据与能力包 / stdio 带环境变量）+ 一条白名单。

    stdio 那条是**故意**的：`_norm_server` 在 stdio 能力总闸关掉时会把它整条丢掉，
    这正是"底座不能取 `config_for_api()`"那个坑的探针。
    """
    cfg = _payload(servers=[
        {"id": "legal", "url": "https://mcp.example.com/mcp", "enabled": True,
         "headers": {"Authorization": "Bearer s3cr3t"}, "tools": {},
         "skills": [_skill("law_search", name="法规检索")]},
        {"id": "loc", "transport": "stdio", "command": "npx", "args": ["-y", "srv"],
         "env": {"API_KEY": "e3nv"}, "enabled": False, "tools": {}},
    ])
    cfg["internal_host_allowlist"] = ["corp.local"]
    cfg.update(over)
    return cfg


def test_full_put_without_servers_wipes_everything(sa_client):
    """🔴 **这一条是"为什么要有局部端点"的证据**，不是要守住的美德。

    全量 `PUT` 的载荷里没有 `servers` ⇒ `save_config` 读成"服务清空"
    （`cfg.get("servers") or []`），同时 `enabled` 缺键 ⇒ 关、白名单缺键 ⇒ 空。
    三样一起没，而 HTTP 是 **200**。

    ⚠️ 若哪天有人把 `save_config` 改成"缺键 = 保留"，这条会变红 ——
    那时候**别顺手改它**，先回来问 `/platform` 与 `/servers/{sid}` 还有没有必要。
    """
    cs.save_config(_two_servers())
    r = sa_client.put("/api/v1/admin/mcp-ext", json={"enabled": True})
    assert r.status_code == 200, r.text
    after = _raw()
    assert after["servers"] == [], "全量 PUT 的缺键清空语义变了 —— 请回看上面那条注释"
    assert after["internal_host_allowlist"] == []


def test_platform_slice_changes_only_the_two_platform_cells(sa_client):
    """`PUT /platform` 只动总开关与白名单；服务清单**逐字段**原样（含凭据与能力包）。"""
    cs.save_config(_two_servers())
    before = _raw()
    r = sa_client.put("/api/v1/admin/mcp-ext/platform",
                      json={"enabled": False, "internal_host_allowlist": ["a.example.com"]})
    assert r.status_code == 200, r.text
    after = _raw()
    assert after["enabled"] is False
    assert after["internal_host_allowlist"] == ["a.example.com"]
    assert [_plain(s) for s in after["servers"]] == [_plain(s) for s in before["servers"]], \
        "服务清单被动过了"
    assert cs.get_server("legal")["headers"] == {"Authorization": "Bearer s3cr3t"}


def test_platform_slice_never_silently_drops_a_stdio_service(sa_client, monkeypatch):
    """🔴 stdio 能力总闸关着（`MCP_EXT_STDIO_ENABLED=false`）时，库里那条 stdio 服务
    在 `_norm_server` 里会被**整条丢掉**。

    所以局部写的底座**不能**取 `config_for_api()`（它建在 `_norm_server` 上）：
    那样一次"只改总开关"的保存会把那台服务的配置**静默删掉**，而 HTTP 是 **200**。
    逐条透传 ⇒ 撞上 `validate` 那条"平台未开启 STDIO 接入"⇒ **400 且什么都不写**。

    ⚠️ 400 是**有意的**、也是更好的那一个：管理员的配置一个字节没动，
    而且报错里点了名（"保存外部服务 loc"）。⛔ 别为了"保存能成功"把它改成过滤掉那条 ——
    那就变回静默删除了。
    变异：底座换成 `config_store.config_for_api()["servers"]` ⇒ 这条变红
    （200，且清单少一条）。
    """
    cs.save_config(_two_servers())
    before = _raw()
    monkeypatch.setattr(cs, "stdio_enabled", lambda: False)
    r = sa_client.put("/api/v1/admin/mcp-ext/platform", json={"enabled": True})
    assert r.status_code == 400, r.text
    assert "STDIO" in r.json()["detail"], r.json()["detail"]
    assert _raw() == before, "一次被拒的保存改动了库"


def test_server_slice_changes_only_that_one_server(sa_client):
    """`PUT /servers/{sid}` 改一条：另一条**逐字段**不变，平台那两格也不变。"""
    cs.save_config(_two_servers())
    before = _raw()
    r = sa_client.put("/api/v1/admin/mcp-ext/servers/legal",
                      json={"id": "legal", "url": "https://mcp2.example.com/mcp",
                            "enabled": True, "tools": {},
                            "headers": {"Authorization": cs._MASK}})
    assert r.status_code == 200, r.text
    after = _raw()
    legal = cs.get_server("legal")
    assert legal["url"] == "https://mcp2.example.com/mcp"
    # 🔴 掩码回传 ⇒ 凭据**保留**（走 `merge_headers` 的"保留原值"）
    assert legal["headers"] == {"Authorization": "Bearer s3cr3t"}
    # 🔴 载荷里**没带** skills ⇒ 库里那份能力包原样留着（`save_config` 的缺键=保留分支）
    assert [sk["id"] for sk in legal["skills"]] == ["law_search"]
    # 另一条服务：内容一个字段都不该动
    assert _plain(after["servers"][1]) == _plain(before["servers"][1]), \
        "没被编辑的那条服务被动过了"
    # 平台那两格：服务级保存**碰不到**它们
    assert after["enabled"] is True and after["internal_host_allowlist"] == ["corp.local"]


def test_server_slice_keeps_the_order_of_the_list(sa_client):
    """🔴 就地替换，**不是**"删掉再追加"。

    变异：把 `out.append(item)` 挪到循环之后 ⇒ 刚保存的服务跳到清单最后一位。
    症状是"编辑一下顺序就乱"，而这张屏的顺序是用户拖出来的（拖动排序是既有权）
    ⇒ 静默覆盖掉他那次拖动，**没有红灯**。
    """
    cs.save_config(_two_servers())
    r = sa_client.put("/api/v1/admin/mcp-ext/servers/legal",
                      json={"id": "legal", "url": "https://mcp2.example.com/mcp",
                            "enabled": True, "tools": {}})
    assert r.status_code == 200, r.text
    assert [s["id"] for s in _raw()["servers"]] == ["legal", "loc"]


def test_server_slice_keeps_credentials_when_the_payload_omits_them(sa_client):
    """🔴 「只改了地址」必须**真的只改地址**。

    `save_config` 那条路是 `merge_headers(prev, None)` ⇒ `None` ⇒ `_encrypt_headers({})`
    ⇒ **清空**（docstring 里那句"整体不动"到不了库里）。局部写按 `_hydrate_draft`
    那条纪律，把草稿**没说**的格子用库里的掩码补上。
    变异：去掉 `_hydrate_slice(item, prev_item)` 那一行 ⇒ 这条变红。
    """
    cs.save_config(_two_servers())
    r = sa_client.put("/api/v1/admin/mcp-ext/servers/legal",
                      json={"url": "https://mcp2.example.com/mcp", "enabled": True, "tools": {}})
    assert r.status_code == 200, r.text
    assert cs.get_server("legal")["headers"] == {"Authorization": "Bearer s3cr3t"}


def test_server_slice_path_id_wins_over_the_body_id(sa_client):
    """🔴 `{sid}` 路径即真相：body 里写着别的 id 也只认路径。

    变异：改用 `payload["id"]` 而不是路径参数 ⇒ 这条变红。症状是"改 A 却写了 B"，
    而**没有任何红灯**。
    """
    cs.save_config(_two_servers())
    r = sa_client.put("/api/v1/admin/mcp-ext/servers/legal",
                      json={"id": "loc", "url": "https://mcp3.example.com/mcp",
                            "enabled": True, "tools": {}})
    assert r.status_code == 200, r.text
    assert [s["id"] for s in _raw()["servers"]] == ["legal", "loc"]
    assert cs.get_server("legal")["url"] == "https://mcp3.example.com/mcp"


def test_server_slice_adds_a_service_that_is_not_stored_yet(sa_client):
    """库里没有这个 id ⇒ **新增**（新加的服务卡第一次点保存就是这条路），排在末尾。"""
    cs.save_config(_two_servers())
    r = sa_client.put("/api/v1/admin/mcp-ext/servers/fresh",
                      json={"url": "https://new.example.com/mcp", "enabled": True, "tools": {}})
    assert r.status_code == 200, r.text
    assert [s["id"] for s in _raw()["servers"]] == ["legal", "loc", "fresh"]


def test_server_slice_receives_the_same_400_for_a_bad_shape(sa_client):
    """局部写**不是绕过校验的后门**：地址不合法照样 400 + 人话，且库里那份一个字节没变。"""
    cs.save_config(_two_servers())
    before = _raw()
    r = sa_client.put("/api/v1/admin/mcp-ext/servers/legal",
                      json={"url": "ftp://nope", "enabled": True, "tools": {}})
    assert r.status_code == 400, r.text
    assert r.json()["detail"], "400 但没给原因"
    assert _raw() == before, "校验失败却写了库"


@pytest.mark.parametrize("path,body", [
    ("/api/v1/admin/mcp-ext/platform", {"enabled": True}),
    ("/api/v1/admin/mcp-ext/servers/legal", {"url": "https://mcp.example.com/mcp"}),
])
@pytest.mark.parametrize("client_name", ["admin_client", "user_client"])
def test_slice_endpoints_are_super_admin_only(path, body, client_name, request):
    """🔴 未授权必须 **403**，不是 500 —— 权限判定要跑在"读库"**之前**。

    变异：把 `_require_super_admin(request)` 挪到 `_read_sound_doc()` 后面 ⇒ 变红
    （读库那条路先抛 500、403 轮不到，顺带把"库里有没有坏数据"泄漏给未授权者）。
    """
    c = request.getfixturevalue(client_name)
    assert c.put(path, json=body).status_code == 403


def test_slice_refuses_to_write_when_the_stored_doc_is_unreadable(sa_client):
    """🔴 库里那份不是合法 JSON ⇒ **500 拒绝写入**，绝不"当作空配置"然后整份写回。

    变异：`_read_sound_doc` 换成 `config_store.load_config()`（它对任何异常都归一成
    「未启用」、`servers=[]`）⇒ 局部写拿这个空底座整份写回 ⇒ **把坏数据洗成空配置**，
    而 HTTP 是 200。那正是"读失败"与"真的没配"长得一模一样的那类事故。
    """
    from octoever.utils.settings_store import set_override

    cs.save_config(_two_servers())
    set_override(cs.KEY, "{这不是合法 JSON")
    assert sa_client.put("/api/v1/admin/mcp-ext/platform",
                         json={"enabled": True}).status_code == 500
    assert sa_client.put("/api/v1/admin/mcp-ext/servers/legal",
                         json={"url": "https://mcp.example.com/mcp"}).status_code == 500
    assert get_override(cs.KEY) == "{这不是合法 JSON", "局部写把读不出来的那份覆盖掉了"


def test_slice_audit_actions_are_distinct(sa_client):
    """两种局部写各有自己的动作名，都落审计（分类归属见上一节那条用例）。"""
    from octoever.utils.audit_log import list_audit_logs

    cs.save_config(_two_servers())
    sa_client.put("/api/v1/admin/mcp-ext/platform", json={"enabled": True})
    sa_client.put("/api/v1/admin/mcp-ext/servers/legal",
                  json={"url": "https://mcp.example.com/mcp", "enabled": True, "tools": {}})
    assert list_audit_logs(limit=200, action="修改外部工具平台开关")
    assert list_audit_logs(limit=200, action="修改外部服务配置")
