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

## 🔴 `configurable` 的名单与 `build_tools` 共用 `space_toggleable()`（一条不变式）

⚠️ **写工具批之后那句话的内容变了，关系没变**：以前它等价于 `bool(readonly)`
⇒ 目录里 `readonly` 恒为 `True`、写工具根本不进来；现在是
「只读 **or**（`needs_approval` 且 `write_op ∈ WRITE_OPS`）」
⇒ `schema_reindex` 第一次带着 `readonly=False` 出现在目录里，界面那个
「写操作」标跟着亮起来（前端一个字没改，这正是当初把判据收在一处的收益）。

⛔ **但"两边必须同一条判据"仍然是铁律**：各写一份的失效形态是「界面说能装、
装配说不能」，而两边都没有红灯。`test_configurable_includes_only_tools_that_can_be_assembled`
四档钉死它（未准入的进不来、已准入的必须进得来）。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app


#: 变异的目标文件（下面全是三元组，共用这一个）。
MUTATION_TARGET = "src/octoever/api/routes_agent.py"

# 变异清单（本批 = 写路径 / 读面的目录键）：tests/test_agent_config_api.py
# 跑法：`.venv/bin/python scripts/mutate.py tests/test_agent_config_api.py`
# 🔴 原文必须在目标文件里**恰好出现一次**（`count(old) == 1`）—— 装置会拒掉不唯一的锚。
#    这正是 `false-green-test-traps` 第 21 条：改到别处的同一段文本，红了却被读成本条有效。
MUTATIONS = [
    ('C1 落库后不清缓存（改完要等 45s 才生效）',
     '        invalidate_mcp_ext(tenant_id)',
     '        pass'),
    ('C2 「一次写全」：把另一张表也补齐成**我读到的值**（静默回滚别人）',
     '        patch: dict = {}\n        if names is not None:\n            patch["disabled_tools"] = names\n',
     '        patch: dict = {}\n        if names is not None:\n            patch["disabled_tools"] = names\n            patch["disabled_skills"] = sorted(mcp_ext_disabled_skills(tenant_id))\n'),
    ('C3 只带内置工具那组时把能力包表清空',
     '        patch: dict = {}\n        if names is not None:\n            patch["disabled_tools"] = names\n',
     '        patch: dict = {}\n        patch["disabled_skills"] = []\n        if names is not None:\n            patch["disabled_tools"] = names\n'),
    # ⚠️ 2026-09-28：锚已更新 —— 守卫后来多了一个 `context_turns`（四元组），
    #    原来三元组的锚在源码里**一次都不出现**了。变异**意图未变**（把
    #    `disabled_skills` 从守卫里摘掉 ⇒ 只带它的请求落到 400），只跟住源码。
    #    这正是锚会烂的实证：旧的 9 份装置是 `assert old in orig` ⇒ 会**当场断言崩溃**，
    #    后面的变异一条都不跑；本装置把它报成「这条没红」并继续。
    # ⚠️ 2026-10-02：锚又跟了一次源码 —— 守卫的元组后来多了两个预算字段名
    #    （六元组），四元组那版在源码里**一次都不出现了**。变异**意图未变**
    #    （把 `disabled_skills` 从守卫里摘掉 ⇒ 只带它的请求落到 400），只跟住源码。
    #    这正是"锚会烂"的第二次实证（上一次见 C3 那条注）。
    # ⚠️ 2026-10-02（批 6「方案」）：锚**第三次**跟住源码 —— 守卫的元组又多了一个
    #    字段名（七元组）。变异**意图未变**（把 `disabled_skills` 从守卫里摘掉
    #    ⇒ 只带它的请求落到 400），只跟住源码。三次都是同一件事：**这条锚钉的是
    #    "元组里有没有这个名字"，而元组每加一个字段就得跟一次**。
    #    ⛔ 别改成"匹配元组的一部分"来省事 —— 那会让它再也测不出"名字被摘掉"。
    # ⚠️ 2026-10-02（S3′）：锚**第四次**跟住源码 —— `scenario_ids` + `flow_id`
    #    合并成了 `skill_ids`（8 → 7 个名字）。变异**意图逐字未变**。
    ('C4 空请求守卫漏掉 disabled_skills（只带它就 400）',
     # 🆕 批 9 往元组尾补了 `context_input_max` ⇒ 锚扩到那一行。
     '           for f in ("disabled_tools", "disabled_skills", "kb_ids", "context_turns",\n'
     '                     "max_iters", "total_timeout_s", "skill_ids",\n'
     '                     "context_input_max")):',
     '           for f in ("disabled_tools", "kb_ids", "context_turns",\n'
     '                     "max_iters", "total_timeout_s", "skill_ids",\n'
     '                     "context_input_max")):'),
    ('C5 不校验键形状（废键静默入库）',
     '        skill_keys = _parse_disabled_skills(req.disabled_skills)',
     '        skill_keys = sorted(set(req.disabled_skills))'),
    ('C6 落库做完了但不回显（前端回滚看不到自己刚写的那份）',
     '        if skill_keys is not None:\n            out["disabled_skills"] = skill_keys',
     '        pass'),
    ('C7 读面不回 disabled_skills（前端回滚会拿到 undefined）',
     '        "disabled_skills": sorted(mcp_ext_disabled_skills(tenant_id)),',
     '        "disabled_skills_tmp": sorted(mcp_ext_disabled_skills(tenant_id)),'),
    ('C8 目录键不做角色门（非 admin 也拿到平台侧目录）',
     '    try:\n        _require_admin(request)\n        return True\n    except HTTPException:\n        return False',
     '    return True'),
    ('C9 目录键对非 admin 回 []（把「看不到」与「平台没有」合并）',
     'if _is_admin(request) else None)',
     'if _is_admin(request) else [])'),
    ('C10 审计把两张表合成一句',
     '        bits.append(f"停用外部能力包 {len(out[\'disabled_skills\'])} 个")',
     '        bits.append(f"停用工具 {len(out[\'disabled_skills\'])} 个")'),
    ('C11 三组原子性破坏：能力包那组挪回自己的校验分支（各自落库）',
     '        skill_keys = _parse_disabled_skills(req.disabled_skills)',
     '        skill_keys = _parse_disabled_skills(req.disabled_skills)\n        from ..utils.tenant_store import get_tenant_store as _gs\n        _gs().update(tenant_id, mcp_ext={"disabled_skills": skill_keys})'),

    # ── 🆕 2026-10-02 批：两个预算可配 ──────────────────────────────
    ('B1 读面的 `max_iters` 忽略租户值（改完界面数字不跟着变）',
     # 🆕 读面现在回吐 precomputed 的 `eff_iters`（请求值 → 租户值 → 平台默认的三段回落）
     # ⇒ 锚跟着换。变异仍把它压成平台默认，判据不变。
     '        "max_iters": eff_iters,',
     '        "max_iters": int(settings.agent_max_iters),'),
    ('B2 读面的 `total_timeout_s` 忽略租户值（同一处，另一半）',
     '        "total_timeout_s": budget if budget is not None else float(settings.agent_total_timeout),',
     '        "total_timeout_s": float(settings.agent_total_timeout),'),
    ('B3 「生效的那一对」退化成只看请求体（缺的那半回落平台默认）',
     '        eff_iters = (iters if iters is not None\n'
     '                     else (cur_iters if cur_iters is not None\n'
     '                           else int(settings.agent_max_iters)))\n'
     '        eff_budget = (budget if budget is not None\n'
     '                      else (cur_budget if cur_budget is not None\n'
     '                            else float(settings.agent_total_timeout)))',
     '        eff_iters = iters if iters is not None else int(settings.agent_max_iters)\n'
     '        eff_budget = (budget if budget is not None\n'
     '                      else float(settings.agent_total_timeout))'),
    ('B4 耦合校验整个不执行（写面从此不拦不自洽的一对）',
     '        mismatch = budget_mismatch(eff_iters, eff_budget)\n'
     '        if mismatch:\n'
     '            raise HTTPException(status_code=400, detail=mismatch)',
     '        mismatch = budget_mismatch(eff_iters, eff_budget)\n'
     '        if False:\n'
     '            raise HTTPException(status_code=400, detail=mismatch)'),
    ('B5 空请求守卫漏掉两个新字段名（只带它 ⇒ 400，整个新组不可用）',
     # 🆕 批 9 补了 `context_input_max`：它在，不等于两个预算字段在 —— 变异只摘
     # `max_iters` / `total_timeout_s` / `skill_ids`，`context_input_max` 原样保留。
     '           for f in ("disabled_tools", "disabled_skills", "kb_ids", "context_turns",\n'
     '                     "max_iters", "total_timeout_s", "skill_ids",\n'
     '                     "context_input_max")):',
     '           for f in ("disabled_tools", "disabled_skills", "kb_ids", "context_turns",\n'
     '                     "context_input_max")):'),
    ('B6 两个预算根本没落库（回吐看起来一切正常）',
     '        pair = _agent_cfg_store().set_budgets(\n'
     '            tenant_id, max_iters=iters, total_timeout_s=budget)',
     '        pair = _agent_cfg_store().budgets(tenant_id)'),
    # ⚠️ 这里**刻意没有**"拆成两次写"的变异：试过一版（连调两次
    #    `set_budgets`），它走的是同一个子键级合并 ⇒ **不会红**，是一条假变异。
    #    "两个键一次写"这条不变式的真守卫在 `set_budgets` 的**方法内**
    #    （一把锁 + 一次读-改-写），而不在路由这一行 —— 要变异它得改 store，
    #    那是**另一个** `MUTATION_TARGET` 的事。本文件的 8 条只钉路由。
    #
    # 🔴 B7 是**唯一**一条打到 store 常量上的变异（2026-10-02 抬档时补）：
    #    另 7 条全部钉路由，于是「上限到底是几」这件事**没有任何变异盖着** ——
    #    而它恰好是这次抬档真正改的东西。靶子是 `max_iters_of` 的**上端点**：
    #    常量退回 8 ⇒ 合法的 30 被判成畸形（读面回落平台默认，界面显示 15 而库
    #    里是 30，且没有任何痕迹）。同时也会打红读面那条 `(1, 30)`。
    ('B7 轮次上限常量退回抬档前的 8（合法的 30 被判成畸形 ⇒ 静默回落默认）',
     'src/octoever/utils/agent_config_store.py',
     'MAX_AGENT_ITERS = 30',
     'MAX_AGENT_ITERS = 8',
     'tests/test_agent_config_api.py::test_预算助手_畸形与越界一律当没配过'),
    # 🔴 B8 是同一个洞的另一半（同日四次调档里始终保留）：预算上界退回上一版 900
    #    ⇒ 1200.0 这种**合法值反而被判成畸形**（读面回落平台默认，界面显示 750
    #    而库里是 1200，且没有任何痕迹）。⛔ 别改成"退回 1800"那个方向 —— 那是
    #    "越界被收下"，与这条用例钉的方向相反，打不红。
    #    锚选 `= 1200.0` 全串，⛔ 不选 `1200` —— 后者在文件里出现在别处（下界的注释）。
    ('B8 预算上界常量退回上一版 900（合法的 1200.0 被判成畸形 ⇒ 静默回落默认）',
     'src/octoever/utils/agent_config_store.py',
     'MAX_TOTAL_TIMEOUT_S = 1200.0',
     'MAX_TOTAL_TIMEOUT_S = 900.0',
     'tests/test_agent_config_api.py::test_预算助手_畸形与越界一律当没配过'),

    # ── 🆕 2026-10-02 批：S7′ 协议面收口 ─────────────────────────────
    # 🔴 同 B7/B8，这是**第二条**打到协议/常量定义上的变异（其余都钉路由）。
    #    靶子是**请求模型的字段集合**：旧名字一旦被重新声明成字段，读面就会回吐它。
    #    锚选 `context_turns` 那一行的 `Field(` 开头（在文件里恰好一次），
    #    新文本在它**前面**插一个旧名字 —— ⛔ 别改成"改描述文字"，那打不红。
    ('C12 请求面把已退役的 `scenario_ids` 重新声明成字段（旧线长回来）',
     'src/octoever/api/schemas.py',
     # ⚠️ 这两个串**必须带括号**：本文件存量有 9 条同类 ISC004（相邻字面量隐式拼接），
     #    lint 闸是**按改动文件的增量**拦的（`ci.yml:44`）⇒ 新写的每一处都得自己干净。
     ('    context_turns: int | None = Field(\n        default=None, ge=0, le=30,'),
     ('    scenario_ids: list[str] | None = None\n'
      '    context_turns: int | None = Field(\n        default=None, ge=0, le=30,')),
]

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
    assert body["count"] == len(_names(body)) == 26   # 27 个内置 − 停用的 1 个（🆕 send_notification ⇒ 27）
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
    assert body["count"] == 25     # 27 个内置 − 停用的 2 个（🆕 send_notification ⇒ 27）
    assert len(body["configurable"]) == 29   # 目录**恒定**：平台有什么就是几个（run_python ⇒ 26；run_subagent ⇒ 27；run_subagents ⇒ 28；send_notification ⇒ 29）
    assert body["count"] != len(body["configurable"])


def test_configurable_includes_only_tools_that_can_be_assembled(monkeypatch):
    """🔴 目录的筛子 = `space_toggleable`（**与装配同一份**），四档逐一钉住。

    ⚠️ **本用例的口径在写工具批变过一次**（语义变了，不是断言删了）：
    它原来叫 `test_configurable_excludes_write_tools`，断言「写工具不进这张表」+
    「进来的必然只读」。写工具批把 `space_toggleable` 放宽成
    「只读 **or**（`needs_approval` 且 `write_op ∈ WRITE_OPS`）」⇒ 原来那两句话
    **都不再成立**（名字再留着就是一句假描述）。但它真正要守的东西一个字没变：

    > 目录里的每一条，都是**真装得上**的那种 —— ⛔ 不许出现"画了勾选框、
    > 却永远不装配"的 chip（`space_toggleable` 的 docstring 点名的那类失效）。

    变异：筛子从 `space_toggleable(s)` 改成 `True`（"全都列给管理员看"）⇒ ①②红。
    变异 ②：筛子改成 `s.readonly`（不放宽）⇒ ③红 —— 而**这个方向更危险**：
    一个真的会改东西的工具**没有 chip** ⇒ 管理员无从停用它。
    """
    from octoever.agent.registry import ToolSpec
    from octoever.agent.tools import TOOL_REGISTRY, configurable_builtins

    async def _noop(_args, _ctx):  # pragma: no cover —— 只为满足签名
        return ""

    def _add(name: str, **flags):
        monkeypatch.setitem(TOOL_REGISTRY, name, ToolSpec(
            name=name, description="假的写工具", input_schema={},
            readonly=False, handler=_noop, **flags))

    monkeypatch.setitem(TOOL_REGISTRY, "fake_read_tool", ToolSpec(
        name="fake_read_tool", description="假的读工具", input_schema={},
        readonly=True, handler=_noop))
    _add("fake_ungated_writer")                                        # ① 一把钥匙都没有
    _add("fake_delete_writer", needs_approval=True, write_op="delete")  # ② 类别不在集合里
    _add("fake_gated_writer", needs_approval=True, write_op="create")   # ③ 两条齐了

    rows = configurable_builtins(TENANT)
    got = {r["name"]: r for r in rows}
    assert "fake_read_tool" in got, "只读工具必须能配"
    assert "fake_ungated_writer" not in got, "未准入的写工具混进了目录（画了也装不上）"
    assert "fake_delete_writer" not in got, "「删」进了目录 ⇒ 用户能勾一个永远装不上的东西"
    assert "fake_gated_writer" in got, (
        "已准入的写工具没有 chip ⇒ 管理员**无从停用**一个真会改东西的工具")
    assert got["fake_gated_writer"]["readonly"] is False, (
        "只读标志要如实回传 —— 界面那个「写操作」标就靠它")
    # 平台自己那一个（本批真正落地的那一个）也必须如实标出来
    assert got["schema_reindex"]["readonly"] is False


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


def test_get_config_reports_total_timeout_from_settings(monkeypatch):
    """🆕 `total_timeout_s` = 服务端**真正执行的那个**整轮预算，且**跟着配置走**。

    🔴 变异判据在这里：断言的不是"等于某个数"（那只证明今天恰好是 240），
    而是把 `settings.agent_total_timeout` 改成一个**别处不可能出现的怪值**再看响应 ——
    路由里若写死字面量、或把值缓存在模块级，这条当场红。
    它守的是工作台页脚那句「单轮最长 N 分钟」：那个数字曾经是写死的 `5 分钟`，
    而服务端是 240s ⇒ 界面对用户的承诺**从来就不是真的**，用户也无从知道该信哪个。

    ⚠️ 连**类型**一起钉：前端按**秒**乘 1000 得中止定时器 ⇒ 回 `int`（截断）或回毫秒
    都会让那句提示与中止时点双双算错，而它们都不会让前端报错（只是静默错）。
    ⚠️ 第二个值刻意带上小数：证明路由**没有**在往下发之前做取整 / 归一化
    （`float(...)` 是唯一的加工）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_total_timeout", 137.0)
    got = _client().get("/api/v1/agent/config").json()["total_timeout_s"]
    assert got == 137.0, f"下发的是 {got!r} —— 不是 `settings.agent_total_timeout`（写死了？）"
    assert isinstance(got, float), f"必须是 float（秒），实际 {type(got).__name__}"

    monkeypatch.setattr(settings, "agent_total_timeout", 90.5)
    assert _client().get("/api/v1/agent/config").json()["total_timeout_s"] == 90.5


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


# ═══════════════════════════════════════════════════════════
# 5. 🆕 外部能力包停用表（`disabled_skills`）—— 第二个空间侧停用面
# ═══════════════════════════════════════════════════════════
#
# ⚠️ 这一节与第 2 节（`disabled_tools`）**逐条镜像**，这不是重复：两张表住在
# **同一列**（`tenants.mcp_ext`）里，任何"顺手"（并成一个数组 / 一次写全 /
# 共用 parser）都会在**其中一侧**留下静默回滚，而两侧的失效症状长得一样。
# ⇒ 每条不变式都要**两遍**，各自钉住自己的那一半。

def test_put_disabled_skills_takes_effect_immediately(monkeypatch):
    """🔴 写了能力包停用表 ⇒ **当场**生效（`invalidate_mcp_ext` 那一下不能漏）。

    ⚠️ **必须先预热缓存**，否则这条是**空用例**：缓存本来就是空的，漏掉失效
    也照样读到新值。判据函数就是装配侧自己调的那个（`mcp_ext_disabled_skills`，
    与 `loader.external_specs` **同一次读**）。

    变异：把 `put_agent_config` 里那句 `invalidate_mcp_ext(tenant_id)` 删掉 ⇒ 变红
    （45s TTL 内读到旧值，而界面上勾选框**当场就变了** —— 用户看到"停了但还能调"）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _set_mcp_ext(TENANT, enabled=True)
    from octoever.utils.tenant_mcp_ext import mcp_ext_disabled_skills

    assert mcp_ext_disabled_skills(TENANT) == frozenset()      # ← 预热（不能省）

    r = _client().put("/api/v1/agent/config",
                      json={"disabled_skills": ["legal/law_search"]})
    assert r.status_code == 200, r.text
    assert r.json()["disabled_skills"] == ["legal/law_search"]

    # ① 装配层**当场**看得见
    assert mcp_ext_disabled_skills(TENANT) == frozenset({"legal/law_search"})
    # ② 读面同样当场看得见（前端每次挂载的回读就靠它）
    assert _client().get("/api/v1/agent/config").json()["disabled_skills"] == [
        "legal/law_search"]

    # ③ **空数组 = 全部恢复**（`_parse_disabled_skills` 的唯一"取消"手段）
    r2 = _client().put("/api/v1/agent/config", json={"disabled_skills": []})
    assert r2.status_code == 200, r2.text
    assert r2.json()["disabled_skills"] == []
    assert mcp_ext_disabled_skills(TENANT) == frozenset()


def test_put_skills_preserves_enabled_and_tools(monkeypatch):
    """🔴 只带 `disabled_skills` ⇒ `enabled` 与 `disabled_tools` **原封不动**。

    变异：把落库那一句写成 `mcp_ext={"enabled": True, "disabled_skills": ...}`
    （或整个 dict 替换）⇒ 变红。

    ⚠️ 这是**真的会伤人**的一半：`enabled` 是授权键（"数据能不能出平台"），
    与"空间管理员想让 agent 少一个能力"在语义上毫无关系。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _set_mcp_ext(TENANT, enabled=True, disabled_tools=["kb_list"])

    r = _client().put("/api/v1/agent/config",
                      json={"disabled_skills": ["legal/law_search"]})
    assert r.status_code == 200, r.text

    from octoever.utils.tenant_store import get_tenant_store
    raw = get_tenant_store().get(TENANT).mcp_ext
    assert raw.get("enabled") is True, "顺手把「数据能不能出平台」改了"
    assert raw.get("disabled_tools") == ["kb_list"], "内置工具停用表被抹了"
    assert raw.get("disabled_skills") == ["legal/law_search"]


def test_put_tools_only_preserves_skills(monkeypatch):
    """🔴 反方向：只带 `disabled_tools` ⇒ 能力包停用表**一格不动**。

    变异：把 `patch` 写成"两个子键都放进去"（`patch["disabled_skills"] =
    sorted(mcp_ext_disabled_skills(...))`，即"顺手补齐"）⇒ 变红。

    ⚠️ 那条变异的**失效形态特别隐蔽**：它读到的是"当前值"，所以单跑一次看不出问题，
    只有**两个写面交错**时才丢改动（门户超管刚加了停用、空间管理员随手点一下内置工具
    ⇒ 那次停用被静默回滚）。这正是"一次写全"在本仓被点名的那族坑。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _set_mcp_ext(TENANT, enabled=True, disabled_skills=["legal/law_search"])

    r = _client().put("/api/v1/agent/config", json={"disabled_tools": ["kb_list"]})
    assert r.status_code == 200, r.text

    from octoever.utils.tenant_store import get_tenant_store
    raw = get_tenant_store().get(TENANT).mcp_ext
    assert raw.get("disabled_skills") == ["legal/law_search"], "能力包停用表被静默回滚了"
    # 回显里也**不该**多出这一组（前端据此更新本地态 ⇒ 多回一个键会覆盖本地乐观值）
    assert "disabled_skills" not in r.json()


def test_put_skills_only_preserves_kb_ids(monkeypatch):
    """只带 `disabled_skills` ⇒ 知识库勾选**不动**（三组互不越界）。

    变异：把知识库那一支写成 `set_kb_ids(tenant_id, to_save or [])` ⇒ 变红
    （没带就是这个空间的库全被取消勾选）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _kbs(TENANT, ["kb_s1"])
    from octoever.utils.agent_config_store import get_agent_config_store
    get_agent_config_store().set_kb_ids(TENANT, ["kb_s1"])
    _set_mcp_ext(TENANT, enabled=True)

    assert _client().put("/api/v1/agent/config",
                         json={"disabled_skills": ["legal/a"]}).status_code == 200
    assert get_agent_config_store().kb_ids(TENANT) == ["kb_s1"], "勾选被清空了"
    assert _client().get("/api/v1/agent/config").json()["kb_ids"] == ["kb_s1"]


def test_put_rejects_bad_skill_key_shape(monkeypatch):
    """形状非法（缺 `/` / 多段 / 空白 / 超长 / 空段）⇒ **400**，不是存进去一条废键。

    变异：把 `_parse_disabled_skills` 换成 `list[str]` 不校验 ⇒ 变红。

    🔴 为什么这条值得单写：存进去的废键**永远匹配不上任何能力包**，
    症状是「我明明停用了它却还在」，而库里躺着一条**看着很合理**的值
    —— 排障时没人会怀疑它。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _set_mcp_ext(TENANT, enabled=True)

    for bad in (["no_slash"], ["/leading"], ["trailing/"], ["a/b/c"],
                ["has space/x"], [""], ["x" * 200]):
        r = _client().put("/api/v1/agent/config", json={"disabled_skills": bad})
        assert r.status_code in (400, 422), f"{bad!r} 应被拒，实际 {r.status_code}: {r.text}"

    from octoever.utils.tenant_store import get_tenant_store
    assert "disabled_skills" not in (get_tenant_store().get(TENANT).mcp_ext or {}), \
        "400 之后不该有任何一部分落库"


def test_parse_disabled_skills_rejects_bare_string_directly():
    """🔴 光秃秃的字符串 ⇒ **400**（HTTP 层到不了这条守卫，所以要**直调**钉住）。

    `list[str]` 字段在 pydantic 层就把 `"legal/q"` 拒了 ⇒ 上面那条**测不到**这里。
    但本函数还有**别的调用方**（超管门户那条路 / 内部直调）：字符串是序列，
    `for x in "legal/q"` 会**逐字符迭代** ⇒ 存进去 `{"l","e","g",...}` 七个废键。

    变异：删掉 `or isinstance(raw, str)` ⇒ 变红。
    """
    from fastapi import HTTPException

    from octoever.admin.tenant_routes import _parse_disabled_skills

    with pytest.raises(HTTPException) as ei:
        _parse_disabled_skills("legal/q")
    assert ei.value.status_code == 400
    # ⚠️ 顺带钉住"去重 + 排序"（回显与库里都靠它稳定）
    assert _parse_disabled_skills(["b/y", "a/x", "b/y"]) == ["a/x", "b/y"]


def test_put_accepts_key_for_unknown_pack(monkeypatch):
    """🔴 指向**不存在的能力包**的键 ⇒ **200**（这是清掉陈旧键的唯一路）。

    变异：给它加一道存在性校验（查平台配置里有没有这个包）⇒ 变红。

    ⚠️ 反向的后果比"存了废键"更重：平台删掉一个能力包后，存量空间里那条键
    会让**每一次保存都 400**，而左栏里那行（`blocked_by: ["pack_gone"]`）
    是**唯一**能把它清掉的地方 —— 校验一加，那行就永远点不动了。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _set_mcp_ext(TENANT, enabled=True, disabled_skills=["dead_pack/x"])

    r = _client().put("/api/v1/agent/config",
                      json={"disabled_skills": ["never_existed/y"]})
    assert r.status_code == 200, r.text
    assert r.json()["disabled_skills"] == ["never_existed/y"]
    # 清掉那条陈旧的
    assert _client().put("/api/v1/agent/config",
                         json={"disabled_skills": []}).status_code == 200


def test_put_skills_is_atomic_with_kb_ids(monkeypatch):
    """🔴 三组**要么都写、要么都不写**：`kb_ids` 非法 ⇒ 能力包停用表**也不落库**。

    变异：把 `skill_keys` 的落库挪回它自己的校验分支里（即回到"各自落库"）⇒ 变红。

    ⚠️ 与第 2 节那条同源，但**这一组的后果更重**：`disabled_skills` 是**整表替换**，
    半成功之后前端拿到 400 回读服务端 ⇒ 回读的是"已经改了一半"的那份，
    界面与服务端**当场分叉**，而用户只看到一句"保存失败"。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _kbs(TENANT, ["kb_s1"])
    _set_mcp_ext(TENANT, enabled=True, disabled_skills=["keep/me"])

    r = _client().put("/api/v1/agent/config", json={
        "disabled_skills": ["legal/a"], "kb_ids": ["kb_s1", "kb_foreign"]})
    assert r.status_code == 400, r.text
    assert "kb_foreign" in r.text

    from octoever.utils.tenant_store import get_tenant_store
    raw = get_tenant_store().get(TENANT).mcp_ext
    assert raw.get("disabled_skills") == ["keep/me"], \
        "知识库那组 400 了，能力包停用表却已经落库 —— 半成功状态"
    # 🟢 反过来：合法的那一组**照常**能写
    assert _client().put("/api/v1/agent/config",
                         json={"disabled_skills": ["legal/a"]}).status_code == 200
    assert get_tenant_store().get(TENANT).mcp_ext["disabled_skills"] == ["legal/a"]


def test_get_config_returns_disabled_skills_sorted(monkeypatch):
    """🔴 读面**必须**回这个键 —— 它是前端 `agentCfg.disabledSkills` 的**回滚唯一来源**。

    变异：从 `get_agent_config` 的返回里删掉 `"disabled_skills"` ⇒ 变红。

    ⚠️ 漏掉的后果不是"少显示一行"：`saveAgentConfig` 失败时前端会
    `loadAgentConfig()` 拿服务端值盖回本地 ⇒ `d.disabled_skills` 是 `undefined`
    ⇒ 下一次点任何勾选框时 `new Set(undefined)` **当场抛**，整个左栏点不动。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _set_mcp_ext(TENANT, enabled=True, disabled_skills=["legal/law_search", "crm/b"])

    body = _client().get("/api/v1/agent/config").json()
    assert body["disabled_skills"] == ["crm/b", "legal/law_search"], \
        "必须是排序过的停用表（与 disabled_tools 同口径）"
    # 与内置工具那张表**各回各的键**（⛔ 不许合并成一个数组）
    assert isinstance(body["disabled_tools"], list)
    assert set(body["disabled_skills"]) != set(body["disabled_tools"])


def test_get_tools_catalog_is_admin_only_and_null_not_empty(monkeypatch):
    """🔴 平台侧目录**只给 admin+**，且非 admin 拿到的是 **`null`** 而不是 `[]`。

    变异：把 `if _is_admin(request)` 去掉（回 `[]`）⇒ 变红。
    ⚠️ 两侧都要断言（admin 真、analyst 假）：只判 analyst 拿到 `null` 的话，
    一个**恒 `null`** 的实现也能过 —— 那等于这个特性对谁都没生效。

    🔴 `null` 与 `[]` **必须分开**（用户拍板 3）：`null` = "你看不到这份目录"、
    `[]` = "平台确实一个外部包都没有"。合成一个 ⇒ 非 admin 会看到
    「平台还没有接入任何外部能力包」这句**假话**（同 `AgentConfigPanel.vue`
    那条「『还没拉到』与『确实一个都没有』必须分开说」的纪律）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()

    admin = _client(role="admin").get("/api/v1/agent/tools").json()
    assert "configurable_external" in admin, "键必须**在**（缺键与 null 是两件事）"
    assert isinstance(admin["configurable_external"], list)

    for role in ("analyst", "viewer", "editor"):
        body = _client(role=role).get("/api/v1/agent/tools").json()
        assert body["configurable_external"] is None, f"{role} 不该拿到平台侧目录"
        # 🟢 同屏的 `configurable`（**本空间**的内置工具目录）不受影响 ——
        # 它是空间自己的东西，不需要按角色收（见 `get_agent_config` 的 docstring）
        assert isinstance(body["configurable"], list)


def test_audit_counts_skills_separately_from_tools(monkeypatch):
    """🔴 审计里两张停用表**各列一条**，且数的是**停用表长度**（同口径）。

    变异：把两句合成 `停用工具 N 个`（或数成"启用了几个"）⇒ 变红。

    ⚠️ 数反了事后回看完全误导：这是一张"**列出来才算停用**"的表，
    数成"启用了几个"会让人以为停用表越大、可用能力越多。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _set_mcp_ext(TENANT, enabled=True)

    import octoever.utils.audit_log as al
    seen: list[tuple] = []
    monkeypatch.setattr(al, "audit", lambda *a, **kw: seen.append(a))

    assert _client().put("/api/v1/agent/config",
                         json={"disabled_skills": ["legal/a", "crm/b"]}).status_code == 200
    assert len(seen) == 1, f"应恰好记一条，实际 {len(seen)}"
    detail = seen[0][2]
    assert "停用外部能力包 2 个" in detail, detail
    assert "停用内置工具" not in detail, f"这条请求没带内置工具那组：{detail}"

    # 两组一起带 ⇒ **两条独立的子句**（⛔ 不合并成一句）
    seen.clear()
    assert _client().put("/api/v1/agent/config", json={
        "disabled_tools": ["kb_list"], "disabled_skills": ["legal/a"]}).status_code == 200
    detail = seen[0][2]
    assert "停用内置工具 1 个" in detail and "停用外部能力包 1 个" in detail, detail


def test_put_tools_only_does_not_roll_back_a_newer_skills_change(monkeypatch):
    """🔴 只带内置工具那组的 PUT，**不许回滚**期间新加的能力包停用。

    场景：空间管理员的左栏里 `disabled_skills` 还是上一次读到的值（45s TTL 内），
    期间**另一个写面**（门户超管 / 另一个标签页）给这个空间加了一条停用；
    他随手点了内置工具的一个勾选框 —— 若实现是"顺手把另一张表补齐成**我读到的值**"，
    那次停用就被静默回滚了，而两边都收到 200、界面全绿。

    变异：`patch["disabled_skills"] = sorted(mcp_ext_disabled_skills(tenant_id))`
    （"一次写全"）⇒ 变红。

    🔴 **判别力只来自"先预热、再改库"这个顺序** —— 不预热的话读到的就是最新值、
    写回去等于没写，一条恒真的空用例。所以下面那两行顺序**不能调换**。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _set_mcp_ext(TENANT, enabled=True)
    from octoever.utils.tenant_mcp_ext import mcp_ext_disabled_skills
    from octoever.utils.tenant_store import get_tenant_store

    assert mcp_ext_disabled_skills(TENANT) == frozenset()      # ← ① 预热（不能省）

    # ② 另一个写面**绕过缓存的失效**直接落库（模拟"别的标签页刚存过"）
    get_tenant_store().update(TENANT, mcp_ext={"disabled_skills": ["legal/newer"]})

    r = _client().put("/api/v1/agent/config", json={"disabled_tools": ["kb_list"]})
    assert r.status_code == 200, r.text
    raw = get_tenant_store().get(TENANT).mcp_ext
    assert raw.get("disabled_skills") == ["legal/newer"], \
        "这一次保存把另一处的改动静默回滚了（库里现在是我读到的那份旧值）"
    assert raw.get("disabled_tools") == ["kb_list"]


# ═══════════════════════════════════════════════════════════
# 6. 🆕 两个预算可配（2026-10-02）：轮次上限 / 整轮总预算
# ═══════════════════════════════════════════════════════════
#
# ## 这一组守的三条不变式
#
# 1. 🔴 **生效值优先于平台默认** —— 配过就下发配过的，`*_is_default` 如实说。
#    这条不成立的话症状是"管理员改完、界面数字不跟着变"（他会以为没保存成功，
#    于是反复点 —— 而每一次都真的写进去了）。
# 2. 🔴 **只带半个对子时，另一半取自「生效的那一对」** —— 不是请求体、
#    也不只是平台默认。这是本批唯一一处**必须新写**的判据（`config.py:143-176`
#    那条耦合以前只是一段注释，没有任何东西执行它）。
# 3. 🔴 **两个键一次写** —— 拆成两个 setter 会"同时改两个只生效一个"。

def _put_cfg(payload: dict):
    return _client().put("/api/v1/agent/config", json=payload)


def _get_cfg() -> dict:
    return _client().get("/api/v1/agent/config").json()


def _platform(monkeypatch, iters: int, timeout: float) -> None:
    """把**平台默认**设成别处不可能出现的怪值 —— 判据是"下发的是租户那份"，
    不是"下发的是某个具体数"。写成具体数的话，实现里写死一个巧合的常量也绿。"""
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_max_iters", iters)
    monkeypatch.setattr(settings, "agent_total_timeout", timeout)


def test_预算_写后回吐并且读面优先于平台默认(monkeypatch):
    """配过 ⇒ GET 下发**本空间生效值**，`*_is_default` 为假。

    变异：GET 那两行忽略租户值（`"max_iters": int(settings.agent_max_iters)` /
    `"total_timeout_s": float(settings.agent_total_timeout)`）⇒ 变红。

    ⚠️ 平台默认刻意设成 `7 / 137.0`（不与 6 / 300 撞），否则"忽略租户值"这个
    实现也可能碰巧答对 —— 那种绿是**巧合**，不是判据。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _platform(monkeypatch, 7, 137.0)

    ok = _put_cfg({"max_iters": 6, "total_timeout_s": 300.0})
    assert ok.status_code == 200, ok.text
    assert ok.json()["max_iters"] == 6
    assert ok.json()["total_timeout_s"] == 300.0

    body = _get_cfg()
    assert body["max_iters"] == 6, f"下发的是 {body['max_iters']}（平台默认？租户值没生效）"
    assert body["total_timeout_s"] == 300.0
    assert body["max_iters_is_default"] is False
    assert body["total_timeout_s_is_default"] is False
    # 🔴 秒 + **浮点**：前端 `budgetSec * 1000` 才是中止定时器（`ChatView.vue:322-360`）。
    assert isinstance(body["total_timeout_s"], float)
    # 四件套齐（前端滑块靠这两个数画量程；缺一个 ⇒ 滑块量程写死）。
    assert (body["max_iters_min"], body["max_iters_max"]) == (1, 30)
    assert (body["total_timeout_s_min"], body["total_timeout_s_max"]) == (30.0, 1200.0)


def test_预算_没配过时读面如实报平台默认(monkeypatch):
    """没配过 ⇒ 下发平台默认，且 `*_is_default` 为**真**（界面据此说"跟随平台默认"）。

    变异：`"max_iters_is_default": iters is None` 改成 `False`（把"默认"与"设置过"
    合并）⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _platform(monkeypatch, 7, 137.0)

    body = _get_cfg()
    assert body["max_iters"] == 7
    assert body["total_timeout_s"] == 137.0
    assert body["max_iters_is_default"] is True
    assert body["total_timeout_s_is_default"] is True


def test_预算_只带半个对子时按生效的那一对校验(monkeypatch):
    """🔴 本批最要紧的一条：**耦合校验看的是生效的那一对**。

    场景（真会发生的那个）：空间里已经设了 8 轮 / 300s（自洽）。管理员**只**
    把预算滑块拖到 100s —— 请求体里**没有** `max_iters`。若实现只看请求体里
    出现的那半对（缺的那个回落平台默认 1200s），这次改动会被放行，而服务端
    跑起来时：8 轮 × 25s = 200s > 100s ⇒ 终局从「轮次用尽」变成「整轮超时」，
    界面上那句"预算撑不下轮次"的提示**永远不会出现**。

    变异：`eff_iters` / `eff_budget` 改成只看请求体（缺 ⇒ 回落平台默认）⇒ 变红。
    变异：`mismatch = budget_mismatch(eff_iters, eff_budget)` 改成不校验 ⇒ 变红。
    ⚠️ 平台默认在这条用例里刻意设成 **宽松**的（1 轮 / 1200s，= 上界本身）：这样
    "回落平台默认"的错实现一定会放行（不宽松的话它可能因为平台自己也紧而
    **碰巧**拦住 ⇒ 假绿）。🔄 10-02 上界经 1800 → 900 → 1200 ⇒ 这里始终跟着上界。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _platform(monkeypatch, 1, 1200.0)

    assert _put_cfg({"max_iters": 8, "total_timeout_s": 300.0}).status_code == 200

    # ① 只把预算调小到撑不下库里那 8 轮 ⇒ 必须 400，且是一句人话
    bad = _put_cfg({"total_timeout_s": 100.0})
    assert bad.status_code == 400, \
        f"只改预算这一半时放行了：{bad.status_code} {bad.text[:200]}"
    detail = bad.json()["detail"]
    assert "8" in detail and "100" in detail, detail
    assert "200" in detail, f"没算出需要多少秒：{detail}"

    # ② 校验在动库**之前** ⇒ 库里那一对原封不动（不是"半个成功"）
    body = _get_cfg()
    assert body["max_iters"] == 8 and body["total_timeout_s"] == 300.0, \
        "被拒的那次请求把库里的值改了（半成功）"

    # ③ 反过来：库里预算是 100s 时，只把轮次调到 8 也要拦
    assert _put_cfg({"max_iters": 1, "total_timeout_s": 100.0}).status_code == 200
    bad2 = _put_cfg({"max_iters": 8})
    assert bad2.status_code == 400, \
        f"只改轮次这一半时放行了：{bad2.status_code} {bad2.text[:200]}"
    body2 = _get_cfg()
    assert body2["max_iters"] == 1, "被拒的那次请求把库里的轮次改了（半成功）"

    # ④ 自洽的一对（8 轮 × 25 = 200 ≤ 250）必须放行 —— 否则上面的红可能只是"全都拒"
    assert _put_cfg({"max_iters": 8, "total_timeout_s": 250.0}).status_code == 200


def test_预算_空请求仍报错且新字段名在守卫里(monkeypatch):
    """🆕 两个新字段名必须在**空请求守卫**的元组里。

    🔴 漏加的症状是**整个新组不可用**（只带它 ⇒ 400），而**既有用例全绿** ——
    所以这条用例存在的唯一理由就是钉住那个元组。

    变异：元组里去掉 `"max_iters", "total_timeout_s"` ⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()

    empty = _put_cfg({})
    assert empty.status_code == 400, "空请求应当报错（静默 200 会装成「保存成功」）"

    one = _put_cfg({"max_iters": 3})
    assert one.status_code == 200, f"只带 max_iters 被拒了：{one.text[:200]}"
    assert one.json()["max_iters"] == 3
    assert "total_timeout_s" not in one.json(), "没带的键不该出现在回吐里"

    two = _put_cfg({"total_timeout_s": 120.0})
    assert two.status_code == 200, f"只带 total_timeout_s 被拒了：{two.text[:200]}"
    assert two.json()["total_timeout_s"] == 120.0


def test_预算_两个键一次写住同一个块里(monkeypatch):
    """一次请求改两个 ⇒ 两个都生效（拆成两个 setter 会各读各的旧块互相覆盖）。

    ⚠️ 这条钉的是"别把这个块的**邻居子键**抹了"（`_merge_block` 是读-改-写）：
    `kb_ids` 与两个预算同住 `Tenant.config["agent_config"]` ⇒ 整块替换会静默删掉它。
    🔴 它**没有**对应的红变异 —— "拆成两次写"那版实测不会红（见 MUTATIONS 末尾那条注），
    这条用例是**性质断言**：把 `set_budgets` 换成整块替换才会红，而那要改 store。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _kbs(TENANT, ["kb_b1", "kb_b2"])
    assert _put_cfg({"kb_ids": ["kb_b1"]}).status_code == 200

    r = _put_cfg({"max_iters": 5, "total_timeout_s": 600.0})
    assert r.status_code == 200, r.text
    body = _get_cfg()
    assert body["max_iters"] == 5 and body["total_timeout_s"] == 600.0
    assert body["kb_ids"] == ["kb_b1"], "写预算把那组知识库抹掉了（整块替换）"


# ── 下面两条是**纯函数级**的：范围/畸形拒绝的权威在 store 里 ──
# ⚠️ 为什么不走 HTTP：`schemas.py` 的 `ge/le` 在协议层先拦（回头是 **422**），
#    路由里那道范围检查**根本走不到**。拿 HTTP 去测它等于测 pydantic —— 而真正
#    的判据（`max_iters_of` / `total_timeout_of`）在**读侧**，那才是"库里躺着一个
#    越界值时怎么办"的唯一答案。

def test_预算助手_畸形与越界一律当没配过():
    """`max_iters_of` / `total_timeout_of`：**畸形 / 越界 ⇒ `None`（不夹取）**。

    🔴 越界**刻意不在读侧夹取**：把库里躺着的 `500` 夹成 `30`，界面会显示一个
    看着正常的 30，而**成本已经按真实轮次花掉了**；`None` 至少让界面回到"跟随平台
    默认"并露出 `*_is_default`。变异：任一分支的 `return None` 改成 `return value`
    或 `return MAX_*` ⇒ 变红。
    """
    from octoever.utils.agent_config_store import max_iters_of, total_timeout_of

    assert max_iters_of({"max_iters": 3}) == 3
    # 🔴 两端点**都要能过**（10-02：上限 8 → 30）。上端点尤其要紧：把 MAX 改回 8
    # 而不改别处，这条会红；而下面 `31` 那条反过来钉住"边界不是敞开的"。
    assert max_iters_of({"max_iters": 1}) == 1
    assert max_iters_of({"max_iters": 30}) == 30
    for bad in (None, [], "x", 3, {}, {"max_iters": None}, {"max_iters": True},
                {"max_iters": 3.0}, {"max_iters": "3"},
                {"max_iters": 0}, {"max_iters": 31}, {"max_iters": -1}):
        assert max_iters_of(bad) is None, f"max_iters_of({bad!r}) 应当是 None"

    # ⚠️ `int` 与 `float` **都收**：JSON 往返会把 `300.0` 变成 `300`。
    assert total_timeout_of({"total_timeout_s": 300}) == 300.0
    assert total_timeout_of({"total_timeout_s": 30}) == 30.0
    assert total_timeout_of({"total_timeout_s": 1200.0}) == 1200.0
    for bad in (None, [], "300", {}, {"total_timeout_s": None},
                {"total_timeout_s": True}, {"total_timeout_s": 29.9},
                {"total_timeout_s": 1200.1}, {"total_timeout_s": 0}):
        assert total_timeout_of(bad) is None, f"total_timeout_of({bad!r}) 应当是 None"


def test_预算助手_耦合判据的边界():
    """`budget_mismatch` 是那句"撑不下 N 轮"人话**唯一**的生产者（前端不复制算式）。

    🔴 边界取**闭区间**：`8 轮 × 25s = 200s`，`200s` 本身必须放行 —— 差一个
    `>` / `>=` 会让刚好算对的那一对被拒，而用户按提示"抬到 200s 以上"照做后**还是**
    被拒（他会以为界面坏了）。变异：`>=` 改成 `>` ⇒ 变红。
    """
    from octoever.utils.agent_config_store import MIN_SECONDS_PER_ITER, budget_mismatch

    assert MIN_SECONDS_PER_ITER == 25.0
    assert budget_mismatch(8, 200.0) is None, "刚好撑得住的一对被拒了"
    assert budget_mismatch(1, 30.0) is None

    msg = budget_mismatch(8, 199.0)
    assert msg, "撑不下的一对没被拦"
    for token in ("199", "8", "200"):
        assert token in msg, f"人话里没有 {token}：{msg}"


def test_预算_消费点读的是租户配置(monkeypatch):
    """🔴 `loop.py::_effective_budget` 真的去读了库 —— 否则这一整批只是"写进去了"。

    判据是**先拿平台默认、再写租户值、同一个函数两次调用结果不同**。
    变异：`get_agent_config_store().budgets(tenant_id)` 那行改成 `None, None`
    （永远回落平台）⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    _platform(monkeypatch, 7, 137.0)

    from octoever.agent.loop import _effective_budget

    assert _effective_budget(TENANT) == (7, 137.0)
    assert _put_cfg({"max_iters": 6, "total_timeout_s": 300.0}).status_code == 200
    assert _effective_budget(TENANT) == (6, 300.0), "消费点没读租户配置（改完还是要重启）"


def test_请求面只有一条技能线():
    """🔴 S7′ 的判据：**协议层只有 `skill_ids` 一条技能线**。

    旧的两个键（`scenario_ids` 多选 / `flow_id` 互斥单选）在 S3′ 被 `skill_ids`
    合成一条，而**那两个名字仍然活在另外两处，这是有意的、不是漏改**：
      - **落库**：`agent_config` 里仍是两个子键（单值键让"两条 staged 抢同一轮"
        在**结构上**不可能）；
      - **运行期**：`routes_agent.py` 里那两个名字是 `validate_and_split` 的
        **局部返回值**，不是请求字段。
    ⇒ 本用例钉的是「**只有协议层这一处**不能长出旧名字来」。

    🔴 **为什么必须钉**：`AgentConfigRequest` 没有 `model_config`（= pydantic 默认
    `extra="ignore"`），所以旧客户端发 `{"scenario_ids": [...]}` 今天**既不报错也不生效**
    —— 全链路一片安静。所以危险的形态不是"多发了一个键"，而是**有人把旧名字重新
    声明成字段**：接住它的那一刻，读面就会回吐它、前端就会长出一根能依赖的旧线，
    而落库仍是另一套键 ⇒「我保存了，重启后它按另一种方式生效」。这一步没有任何
    别的用例会红。

    ⚠️ 反过来：加**新**字段（比如第四个配额）会让本用例红，那是**故意的** ——
    读一眼下面的集合再决定，别顺手把它改成子集断言（子集断言对"旧名字长回来"
    完全免疫，正是本条要挡的那件事）。

    ✅ 已有先例（照这条规矩走的）：批 9 加了 `context_input_max`（输入 token 上限）
    —— 它**不是**技能线，加进来是对的；下面那个集合跟着加了它。

    变异：给 `AgentConfigRequest` 加回 `scenario_ids: list[str] | None = None` ⇒ 变红。
    """
    from octoever.api.schemas import AgentConfigRequest

    # 走 `model_json_schema()` 而不是 `model_fields`：前者就是**协议面上真正存在的
    # 键**（pydantic 2.11 起在类上读 `model_fields` 会发 deprecation 警告）。
    assert set(AgentConfigRequest.model_json_schema()["properties"]) == {
        "disabled_tools", "disabled_skills", "kb_ids", "context_turns",
        "max_iters", "total_timeout_s", "skill_ids", "mcp_ext_baseline",
        "context_input_max",
    }, (
        "请求面的字段集合变了。若加回来的正是 `scenario_ids` / `flow_id`"
        "（或 `uploaded_skill_ids`），那是把 S3′ 合成的那条线又劈开 —— "
        "界面上会多出一根可以依赖的旧线，而落库仍是另一套键。"
    )
