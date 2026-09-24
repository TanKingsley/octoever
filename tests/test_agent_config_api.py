"""工作台左栏的配置面（施工步 2 / 步 3）：`/api/v1/agent/tools` 的 `configurable`
投影、`GET/PUT /api/v1/agent/config`、以及知识库的**上限 + 归属校验**。

## 本文件守的四条不变式

1. 🔴 **`configurable` 必须含「已停用」的工具** —— 它与 `tools`（模型这次能调什么）
   是**两条不同的口径**。判据：停用一个之后，`tools` 少一行、`configurable` 一行不少。
   ⛔ 这条不成立的话，界面上就是「停用 ⇒ 那行消失 ⇒ 再也没有勾回来的入口」，
   而用户以为"平台本来就没这个工具"。
2. 🔴 **写面是 `admin`+**（B8），且**模块闸门**同时成立（403 而不是流内 error）。
3. 🔴 **知识库的归属校验在写入侧拒绝（400）、在读取侧收窄（交集）** ——
   两侧的失效形态必须**不同**：写侧收窄等于"我明明勾上了"，读侧 400 等于
   "别人删了个库我就打不了字"。两个方向都错。
4. 🔴 **写后立即生效** —— `invalidate_mcp_ext` 那一下不能漏（45s TTL）。

## ⚠️ 一条**结构性**事实，不是"今天恰好"

`configurable` 的名单与 `build_tools` 共用 `space_toggleable()`（= `bool(readonly)`）
⇒ 里面 `readonly` **恒为 True**、写工具**根本不进来** ⇒ 界面那个「高危 / 普通」标
**恒读「普通」**。这是如实（写工具的闸门是**装配闸门**，不是这张停用表），
`test_configurable_excludes_write_tools` 把这条钉死 —— 别为了"让橙标出现"放宽它。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

JWT_SECRET = "test-secret-for-agent-config-tests-0123456789"
TENANT = "default"


# ═══════════════════════════════════════════════════════════
# 夹具
# ═══════════════════════════════════════════════════════════

@pytest.fixture(autouse=True)
def _clear_caches():
    """两个进程内缓存都要清 —— 不清的话上一条用例的残留会让本条**静默**拿到旧值。

    ⚠️ `tenant_mcp_ext._cache` 是本文件里最容易忘的一个：它 45s TTL，
    而本文件的用例之间**共享同一个进程**。
    ⚠️ `_TOKENS` 也一起清：`users` 表每条用例前被 `conftest` 清空，
    不跟着清的话下一条用例会拿着一条**已经不存在的人**的 token 去调接口。
    """
    from octoever.utils import tenant_features as tf
    from octoever.utils import tenant_mcp_ext as tme

    tf._features_cache.clear()
    tme._cache.clear()
    _TOKENS.clear()
    yield
    tf._features_cache.clear()
    tme._cache.clear()
    _TOKENS.clear()


#: `(username, role) -> token`。🔴 **必须缓存**：`UserStore.create` 对同一个用户名
#: 第二次就撞 UNIQUE，而本文件的用例会多次取同一角色的客户端（"admin 真、analyst 假"
#: 那种两侧断言）。缓存的是**整个 token**（不是"跳过 create"），因为 JWT 是无状态的，
#: 一条已经签好的 token 在本次用例内一直有效。
_TOKENS: dict[tuple[str, str], str] = {}


def _token(username: str, role: str, tenant_id: str = TENANT) -> str:
    key = (username, role)
    if key in _TOKENS:
        return _TOKENS[key]
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    _TOKENS[key] = create_token(username, tenant_id, role)
    return _TOKENS[key]


def _client(role: str = "admin", username: str | None = None) -> TestClient:
    u = username or f"agent_cfg_{role}"
    return TestClient(app, headers={"Authorization": f"Bearer {_token(u, role)}"})


def _stub_features(monkeypatch, feats: dict):
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features", lambda _tid: dict(feats))


def _tenant(tid: str = TENANT) -> str:
    """建一个空间（`PUT /config` 会写它，行不存在时是 404）。"""
    from octoever.utils.tenant_store import get_tenant_store
    if not get_tenant_store().exists(tid):
        get_tenant_store().create(tid, f"配置面测试 {tid}", "")
    return tid


def _kbs(tid: str, ids: list[str]) -> None:
    """给某空间播几个知识库 —— 归属校验的判据就是这张表。"""
    from datetime import datetime as _dt

    from octoever.models.base import get_meta_session
    from octoever.models.kb import KnowledgeBase

    session = get_meta_session()
    try:
        for i in ids:
            session.add(KnowledgeBase(id=i, tenant_id=tid, name=f"库{i}",
                                      created_at=_dt.utcnow()))
        session.commit()
    finally:
        session.close()


def _set_mcp_ext(tid: str, **kw) -> None:
    """直接写 `tenants.mcp_ext`（绕过超管端点）+ 清缓存。"""
    from octoever.utils.tenant_mcp_ext import invalidate_mcp_ext
    from octoever.utils.tenant_store import get_tenant_store

    get_tenant_store().update(tid, mcp_ext=dict(kw))
    invalidate_mcp_ext(tid)


def _names(body: dict) -> list[str]:
    return [t["name"] for t in body["tools"]]


def _cfg_names(body: dict) -> list[str]:
    return [t["name"] for t in body["configurable"]]


# ═══════════════════════════════════════════════════════════
# 1. 🔴 `configurable` 与 `tools` 是两条口径
# ═══════════════════════════════════════════════════════════

def test_configurable_includes_disabled_tools(monkeypatch):
    """🔴 停用的工具**必须还在 `configurable` 里**，且 `disabled=true`。

    这是整个特性成立的前提：界面照 `tools` 画的话，停用一个 ⇒ 那行消失 ⇒
    **再也没有勾回来的入口**，而用户以为"平台本来就没这个工具"。

    变异：把 `"configurable"` 改成从 `specs`（已滤）取 ⇒ 变红
    （`schema_preview` 从 `configurable` 里消失）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _set_mcp_ext(TENANT, disabled_tools=["schema_preview"])

    body = _client().get("/api/v1/agent/tools").json()

    # ① 装配口径：停用的那个**不在**（build_tools 真的滤了）
    assert "schema_preview" not in _names(body)
    assert body["count"] == len(_names(body)) == 8
    # ② 目录口径：它**在**，且如实标了停用
    assert "schema_preview" in _cfg_names(body)
    row = next(t for t in body["configurable"] if t["name"] == "schema_preview")
    assert row["disabled"] is True
    # ③ 没被停用的那些 `disabled` 是 False（不是"整个字段没给"）
    assert {t["disabled"] for t in body["configurable"] if t["name"] != "schema_preview"} == {False}


def test_configurable_count_is_independent_of_tools_count(monkeypatch):
    """`count` 仍然是 **`tools` 的长度**（"模型能调几个"），不是目录的长度。

    🔴 变异：把 `"count": len(specs)` 改成 `len(configurable_builtins(...))` ⇒ 变红。
    这个数在别处被用来判"工具集是不是空的"（前端要不要挂告警条）——
    换成目录长度的话，一个工具全被停用的空间会显示"有 9 个工具可用"。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _set_mcp_ext(TENANT, disabled_tools=["schema_preview", "kb_list"])

    body = _client().get("/api/v1/agent/tools").json()
    assert body["count"] == 7
    assert len(body["configurable"]) == 9
    assert body["count"] != len(body["configurable"])


def test_configurable_excludes_write_tools(monkeypatch):
    """🔴 写工具**不进** `configurable` —— 它的闸门是**装配闸门**，不是这张停用表。

    变异：把 `configurable_builtins` 的筛子从 `space_toggleable(s)`
    改成 `True`（"全都列出来给管理员看"）⇒ 变红。

    ⚠️ 这条同时钉住一条**结构性**事实：既然进来的都过了 `space_toggleable`
    （= `bool(readonly)`），**`configurable` 里的 `readonly` 恒为 True**
    ⇒ 界面那个「高危 / 普通」标恒读「普通」。
    ⛔ 别为了"让橙标出现"放宽这个筛子：给一个永远不会被装配的工具画勾选框，
    正是 `space_toggleable` 的 docstring 点名要避免的那类「点了没用的 chip」。
    """
    from octoever.agent.registry import ToolSpec
    from octoever.agent.tools import TOOL_REGISTRY, configurable_builtins

    async def _noop(_args, _ctx):  # pragma: no cover —— 只为满足签名
        return ""

    monkeypatch.setitem(TOOL_REGISTRY, "fake_write_tool", ToolSpec(
        name="fake_write_tool", description="假的写工具", input_schema={},
        readonly=False, handler=_noop))
    monkeypatch.setitem(TOOL_REGISTRY, "fake_read_tool", ToolSpec(
        name="fake_read_tool", description="假的读工具", input_schema={},
        readonly=True, handler=_noop))

    rows = configurable_builtins(TENANT)
    names = [r["name"] for r in rows]
    assert "fake_read_tool" in names, "只读工具必须能配"
    assert "fake_write_tool" not in names, "写工具不该进这张表（它由装配闸门管）"
    assert all(r["readonly"] is True for r in rows), (
        "过得了 space_toggleable 的必然只读 ⇒ 高危标在结构上画不出来，这是如实")


# ═══════════════════════════════════════════════════════════
# 2. 写面：`PUT /api/v1/agent/config`
# ═══════════════════════════════════════════════════════════

def test_put_disabled_tools_takes_effect_immediately(monkeypatch):
    """🔴 写完之后**立即**生效 —— `invalidate_mcp_ext` 那一下不能漏。

    ⚠️ **必须先预热缓存**（`builtin_tools_off` 调一次），否则这条用例是**空用例**：
    缓存本来就是空的，漏掉失效也照样读到新值。

    变异：删掉 `put_agent_config` 里的 `invalidate_mcp_ext(...)` ⇒ 变红
    （45s TTL 内读到旧值）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    from octoever.utils.tenant_mcp_ext import builtin_tools_off

    assert builtin_tools_off(TENANT) == frozenset()      # ← 预热（这条不能省）

    r = _client().put("/api/v1/agent/config",
                      json={"disabled_tools": ["schema_preview"]})
    assert r.status_code == 200, r.text
    assert r.json()["disabled_tools"] == ["schema_preview"]

    # ① 装配层**当场**看得见（缓存已失效）
    assert builtin_tools_off(TENANT) == frozenset({"schema_preview"})
    # ② 端点层同样当场看得见
    assert "schema_preview" not in _names(_client().get("/api/v1/agent/tools").json())


def test_put_kb_ids_does_not_touch_mcp_ext(monkeypatch):
    """🔴 只带 `kb_ids` ⇒ `mcp_ext` **整列原封不动**（连一个新子键都不该多出来）。

    变异：让知识库那一支也去写 `mcp_ext`（顺手 `update(..., mcp_ext={...})`）⇒ 变红。

    ⚠️ 与下一条是**两个方向**，缺一不可：这条防「知识库分支越界去改工具配置」，
    下一条防「工具分支整块替换掉授权键」。只写一条的话，另一半的失效没有用例守着。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _kbs(TENANT, ["kb_c1", "kb_c2"])
    _set_mcp_ext(TENANT, enabled=True, disabled_skills=["legal/law_search"])

    r = _client().put("/api/v1/agent/config", json={"kb_ids": ["kb_c1"]})
    assert r.status_code == 200, r.text

    from octoever.utils.tenant_store import get_tenant_store
    raw = get_tenant_store().get(TENANT).mcp_ext
    assert raw.get("enabled") is True, "授权开关被顺手碰了"
    assert raw.get("disabled_skills") == ["legal/law_search"], "能力包停用表被抹了"
    assert "disabled_tools" not in raw, "这次根本没带这个键，不该凭空写一个"


def test_put_disabled_tools_preserves_other_mcp_ext_keys(monkeypatch):
    """🔴 只带 `disabled_tools` ⇒ `enabled` 与 `disabled_skills` **原封不动**。

    变异：把那一句写成 `mcp_ext={"enabled": False, "disabled_tools": names}`
    （或整个 dict 替换）⇒ 变红。

    ⚠️ 这条是**真的会伤人**的那一半：`enabled` 是「允不允许把本空间数据发给平台外的
    第三方」（全案唯一「写错就是安全事故」的一处，见 `utils/tenant_mcp_ext.py`）。
    空间管理员在自己左栏停用一个内置工具，顺手把授权关掉 —— 而两者在语义上
    毫无关系（内置工具是平台自带的，不需要任何授权）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _set_mcp_ext(TENANT, enabled=True, disabled_skills=["legal/law_search"])

    r = _client().put("/api/v1/agent/config", json={"disabled_tools": ["kb_list"]})
    assert r.status_code == 200, r.text

    from octoever.utils.tenant_store import get_tenant_store
    raw = get_tenant_store().get(TENANT).mcp_ext
    assert raw.get("enabled") is True, "顺手把「数据能不能出平台」关掉了"
    assert raw.get("disabled_skills") == ["legal/law_search"], "能力包停用表被抹了"
    assert raw.get("disabled_tools") == ["kb_list"]


def test_put_rejects_empty_body(monkeypatch):
    """空 body ⇒ **400**（不是静默 200）。

    变异：去掉那个 `if ... is None and ... is None` 判断 ⇒ 变红（返回 200 且什么都没做）。
    静默 200 会让"前端漏传字段"这类 bug 表现得像"保存成功但没生效"。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    assert _client().put("/api/v1/agent/config", json={}).status_code == 400


def test_put_rejects_bad_tool_name_shape(monkeypatch):
    """形状非法（带 `/` 的裸名位置）⇒ **400**，而不是存进去一条永不匹配的键。

    变异：把 `_parse_disabled_tools` 换成裸 `list[str]` 不校验 ⇒ 变红。
    ⚠️ 顺带补上 `_parse_disabled_tools` 此前**零 HTTP 覆盖**的缺口 ——
    它此前只有超管门户那条路能走到，而那条路没有一个用例碰过这个分支。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    for bad in (["legal/law_search"], [""], ["has space"], [123]):
        r = _client().put("/api/v1/agent/config", json={"disabled_tools": bad})
        assert r.status_code in (400, 422), f"{bad!r} 应被拒，实际 {r.status_code}: {r.text}"


def test_put_is_atomic_when_one_group_is_invalid(monkeypatch):
    """🔴 两组**要么都写、要么都不写**：`kb_ids` 非法 ⇒ `disabled_tools` **也不落库**。

    前端把两组合在**一个** PUT 里（左栏一次保存两组）。旧写法（各自校验、各自落库）
    会留下**半成功**：工具停用表已经写进去了，而前端收到 400 去回读服务端 ⇒
    界面显示"自动保存失败"、改动却**生效了一半** —— 用户无法解释，也无法预测。

    变异：在验完形状之后、验知识库归属之前就 `update(..., mcp_ext={"disabled_tools": names})`
    （即回到"各自落库"的顺序）⇒ 工具停用表被写进去 ⇒ 本用例变红。

    ⚠️ 两侧都要断言：只判"400"的话，一个**先写后校验**的实现照样 400 通过。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _kbs(TENANT, ["kb_c1"])
    _set_mcp_ext(TENANT, enabled=True)

    r = _client().put("/api/v1/agent/config", json={
        "disabled_tools": ["kb_list"], "kb_ids": ["kb_c1", "kb_foreign"]})
    assert r.status_code == 400, r.text
    assert "kb_foreign" in r.text, "400 要指名那个不属于本空间的库"

    from octoever.utils.tenant_store import get_tenant_store
    raw = get_tenant_store().get(TENANT).mcp_ext
    assert "disabled_tools" not in raw, \
        "知识库那组 400 了，工具停用表却已经落库 —— 半成功状态"
    # 🟢 反过来也要成立：合法的那一组**照常**能写（不是把整个端点变成"一错全废"）。
    r2 = _client().put("/api/v1/agent/config", json={"disabled_tools": ["kb_list"]})
    assert r2.status_code == 200, r2.text
    assert get_tenant_store().get(TENANT).mcp_ext.get("disabled_tools") == ["kb_list"]


# ═══════════════════════════════════════════════════════════
# 3. 两道门：角色（B8）与模块闸门
# ═══════════════════════════════════════════════════════════
def test_put_requires_admin(monkeypatch):
    """🔴 `analyst` / `viewer` 调 `PUT /config` ⇒ **403**（B8：写权限 = `admin`+）。

    变异：把 `_require_admin(request)` 换成"只判登录"（删掉那一行）⇒ 变红。
    ⚠️ 两侧都要断言（analyst 假、admin 真），否则一个"恒 403"的实现也能过。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    for role in ("analyst", "viewer", "editor"):
        r = _client(role=role).put("/api/v1/agent/config",
                                   json={"disabled_tools": ["kb_list"]})
        assert r.status_code == 403, f"{role} 不该能写，实际 {r.status_code}"
    assert _client(role="admin").put(
        "/api/v1/agent/config", json={"disabled_tools": ["kb_list"]}).status_code == 200


def test_put_403_when_module_disabled(monkeypatch):
    """模块关掉 ⇒ **403**（真 403，不是流内 error）。

    变异：漏挂 `dependencies=_GATE` ⇒ 变红（返回 200）。
    ⚠️ 闸门与角色门是**两道独立的门**，都要在 handler 之前生效 ——
    模块关掉时超管也进不来（它管的是"这个空间买没买"，不是"你是谁"）。
    """
    _stub_features(monkeypatch, {"agent": False})
    _tenant()
    assert _client(role="super_admin").put(
        "/api/v1/agent/config", json={"disabled_tools": ["kb_list"]}).status_code == 403
    assert _client(role="super_admin").get("/api/v1/agent/config").status_code == 403


def test_config_endpoints_require_auth(monkeypatch):
    """未登录 ⇒ 401（顺序是「先鉴权、后闸门」）。"""
    _stub_features(monkeypatch, {"agent": True})
    assert TestClient(app).get("/api/v1/agent/config").status_code == 401
    assert TestClient(app).put("/api/v1/agent/config",
                               json={"disabled_tools": []}).status_code == 401


# ═══════════════════════════════════════════════════════════
# 4. 🔴 知识库：上限 + 归属（写侧 400 / 读侧收窄）
# ═══════════════════════════════════════════════════════════

def test_put_kb_ids_rejects_foreign_kb(monkeypatch):
    """🔴 混入**别的空间**的库 ⇒ **400，且指名哪几个**。

    变异：把归属校验去掉（直接落盘）⇒ 变红。
    ⚠️ 400 的 detail 必须**指名**：只说"有不属于本空间的库"，用户得自己一个个试。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _kbs(TENANT, ["kb_mine"])
    _kbs("other_space", ["kb_theirs"])

    r = _client().put("/api/v1/agent/config",
                      json={"kb_ids": ["kb_mine", "kb_theirs"]})
    assert r.status_code == 400, r.text
    assert "kb_theirs" in r.text
    assert "kb_mine" not in r.text      # 只指名违规的那个


def test_put_kb_ids_rejects_ghost_kb(monkeypatch):
    """不存在的库**同样** 400 —— 「不属于我」与「不存在」对写侧是同一件事。

    变异：把校验写成"只查存在性、不查租户" ⇒ 这条仍绿、上面那条红（两条一起才封死）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _kbs(TENANT, ["kb_real"])
    r = _client().put("/api/v1/agent/config",
                      json={"kb_ids": ["kb_real", "kb_ghost"]})
    assert r.status_code == 400 and "kb_ghost" in r.text


def test_put_kb_ids_enforces_cap(monkeypatch):
    """6 个 ⇒ **422**（协议层 `max_length=5`）。上限不是前端的事。

    变异：删掉 `AgentConfigRequest.kb_ids` 的 `max_length=5` ⇒ 变红（200）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    ids = [f"kb_cap_{i}" for i in range(6)]
    _kbs(TENANT, ids)
    assert _client().put("/api/v1/agent/config", json={"kb_ids": ids}).status_code == 422
    # 5 个恰好可以
    assert _client().put("/api/v1/agent/config",
                         json={"kb_ids": ids[:5]}).status_code == 200


def test_kb_ids_roundtrip(monkeypatch):
    """写后立刻 GET ⇒ **读回一致，且保序**（不是 `sorted`）。

    变异：store 没落盘 / `set_kb_ids` 里用 `sorted` ⇒ 变红。
    ⚠️ 保序是**用户可见**的：他先勾的库应当排在前面（`_kb_search` 的 folder 分支本来就保序）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _kbs(TENANT, ["kb_o1", "kb_o2", "kb_o3"])

    r = _client().put("/api/v1/agent/config", json={"kb_ids": ["kb_o3", "kb_o1"]})
    assert r.status_code == 200 and r.json()["kb_ids"] == ["kb_o3", "kb_o1"]
    body = _client().get("/api/v1/agent/config").json()
    assert body["kb_ids"] == ["kb_o3", "kb_o1"]
    assert body["kb_max"] == 5
    assert body["disabled_tools"] == []


# ═══════════════════════════════════════════════════════════
# 5. 🔴 读路径：显式指定 > 左栏勾选，且配置那一档要过归属
# ═══════════════════════════════════════════════════════════

def _resolve(req_kw: dict, tid: str = TENANT):
    from octoever.api.routes_agent import _resolve_kb_ids
    from octoever.api.schemas import AgentRunRequest
    return _resolve_kb_ids(AgentRunRequest(question="q", **req_kw), tid)


def test_resolve_kb_ids_narrows_to_owned(monkeypatch):
    """🔴 配置里的**外空间 / 已删** id ⇒ 检索只收到本空间那几个（**静默收窄**）。

    变异：直接透传 `cfg.kb_ids`（不调 `owned_kb_ids`）⇒ 变红。

    ⚠️ 这条是**读侧**的失效形态：收窄（不是 400）。理由是这份配置是**上一次**写的、
    用户此刻没做错任何事，而库可能是别人删的 —— 报错等于"别人删了个库我就打不了字"。
    与写侧（400）**方向必须相反**，两条用例一起才封死。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _kbs(TENANT, ["kb_ok"])
    _kbs("other_space", ["kb_x"])
    from octoever.utils.agent_config_store import get_agent_config_store
    get_agent_config_store().set_kb_ids(TENANT, ["kb_ok", "kb_x", "kb_deleted"])

    assert _resolve({}) == ["kb_ok"], "外空间 / 已删的 id 必须被收窄掉"
    # 全都不属于本空间 ⇒ 回落 None（走默认库），而不是拿一个**空列表**去检索
    get_agent_config_store().set_kb_ids(TENANT, ["kb_x"])
    assert _resolve({}) is None


def test_resolve_kb_ids_request_beats_config(monkeypatch):
    """🔴 请求显式指定**永远压过**左栏那份空间默认值。

    变异：把 `if req.folder_id or req.kb_id: return req.kb_id` 挪到配置回落之后 ⇒ 变红。
    否则用户选了 A 库、检索却去了 B 库（而且是**静默**的）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _kbs(TENANT, ["kb_cfg"])
    from octoever.utils.agent_config_store import get_agent_config_store
    get_agent_config_store().set_kb_ids(TENANT, ["kb_cfg"])

    assert _resolve({"kb_id": "kb_explicit"}) == "kb_explicit"
    # folder 那条路：kb_id **原样透传**（`_kb_search` 里 `resolve_folder_kb_ids(...) or kb_id`
    # 就靠它做回落 —— 这里若"顺手"返回 None，那个回落会静默消失）
    assert _resolve({"folder_id": "fld_x", "kb_id": "kb_explicit"}) == "kb_explicit"
    assert _resolve({"folder_id": "fld_x"}) is None


def test_resolve_kb_ids_empty_config_means_default_kb(monkeypatch):
    """没配过 ⇒ `None`（= 走租户默认库，与今天**零变化**）。

    变异：把 `if not cfg_ids: return None` 改成 `return []` ⇒ 变红
    —— 空列表在 `_kb_search` 里是"检索了但没命中"，与"没配过"是两件事。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    assert _resolve({}) is None
