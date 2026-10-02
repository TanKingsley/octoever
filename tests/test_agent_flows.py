"""批 8「流程」v1 —— 平台级声明的**有序步骤** + 轮间驱动点。

## 本文件守的五条不变式

1. 🔴 **没启用 = 逐字节不变**：`mount_block` 必须回**空串**、`_drive_flow` 必须**一个字都不改**
   `messages`。任一条破了，全平台每个空间的系统提示词都被悄悄改了一次，而**没有红灯**
   （批 7 的钩子层就是死在这条上：它没有消费者，删掉时逐字节等价 —— 那是**病征**，不是优点）。
2. 🔴 **"这次真渲染了没有"只有一个判据**：`mounted()`。`enabled_flow()`（库里写了什么）
   在「`requires_modules` 里有模块没开通」时**仍然给出 id**，拿它去建运行态就会得到
   「`injected=[0]` 但其实一个字都没注入」⇒ 驱动点**从第 1 步开始追加**，整条流程少一步
   且**无处报错**。⇒ `mount_block`（文本）与 `mounted`（运行态）必须共用它。
3. 🔴 **驱动点可重入**：`_Paused` 恢复会把同一轮重放一遍 ⇒ `flow["injected"]` 是防
   "同一步的指令追加两次"的唯一闸门。少了它，system 里会有两份"第 1 步"，
   而模型会更卖力地做同一件事 —— 看起来完全正常。
4. 🔴 **推进一步看的是"尝试过"，不是"成功了"**：判断成功要一套失败语义（重试/熔断），
   那是批 10 的事。在这里先实现一遍 = 批 10 落地时两处重试语义打架。
5. 🔴 **快照三态不许合并**：`None`（未知）/ 挂着但没走 / 挂着且在第 N 步——
   读出来必须**互不相同**，否则"恢复不重算第几步"那条纪律就没有载体。

## 变异

    .venv/bin/python scripts/mutate.py tests/test_agent_flows.py
    .venv/bin/python scripts/mutate.py --only F4 tests/test_agent_flows.py

⚠️ 原文必须在目标文件里**恰好出现一次**（装置会拒掉不唯一的锚）。
"""

from __future__ import annotations

import dataclasses

import pytest
from langchain_core.messages import SystemMessage

from fastapi.testclient import TestClient

from octoever.agent import flows as F
from octoever.agent import loop as L
from octoever.agent.registry import ToolCtx
from octoever.main import app

MUTATION_TARGET = "src/octoever/agent/flows.py"

MUTATIONS = [
    ('F1 空配置也拼一段（全平台每个空间的提示词被悄悄改了）',
     '    spec = mounted(block, available_tools, modules_on)\n    if spec is None:\n        return ""',
     '    spec = mounted(block, available_tools, modules_on)\n'
     '    if spec is None:\n        return "\\n## 本空间启用的流程\\n"'),
    ('F2 白名单失效（注册表里没有的 id 也照挂）',
     '    return v if v and v in FLOWS else None',
     '    return v if v else None'),
    ('F3 模块闸门失效（没开通那个模块也照着它的规矩干）',
     '    if [m for m in spec.requires_modules if m not in set(modules_on)]:\n'
     '        return None, [BLOCKED_MODULE_OFF]',
     '    if False:\n        return None, [BLOCKED_MODULE_OFF]'),
    ('F4 挂载判据绕过模块闸门（段落里没第 0 步、运行态却以为注过了）',
     '    spec, _reasons = _resolve(enabled_flow(block), available_tools, modules_on)\n'
     '    return spec',
     '    return FLOWS.get(enabled_flow(block) or "")'),
    ('F5 丢掉的工具不点名（模型拿着一个调不动的名字瞎撞）',
     '        if gone:\n', '        if False:\n'),
    ('F6 不看"尝试过"就推进（模型一步没做，流程自己往前跑）',
     '    if any(t in set(attempted_tools) for t in st.tools):',
     '    if False:'),
    ('F7 步数上限悄悄放大（流程永远走不完，表现为"做了一半就没了"）',
     'MAX_FLOW_STEPS = 5', 'MAX_FLOW_STEPS = 50'),
    ('F8 声明期自检不再拦未知模块（打错一个字母 ⇒ 这道门永远不生效）',
     '        if unknown:\n            raise ValueError(',
     '        if False:\n            raise ValueError('),
    ('F9 驱动点不挡重复注入（恢复重放后 system 里有两份"第 1 步"）',
     'src/octoever/agent/loop.py',
     '        if k >= len(spec.steps) or k in flow["injected"]:',
     '        if k >= len(spec.steps):'),
    ('F10 没挂流程也追加（空配置不再逐字节等价）',
     'src/octoever/agent/loop.py',
     '    spec = flow.get("spec")\n    if spec is None:\n        return',
     '    spec = flow.get("spec")\n'
     '    if spec is None:\n'
     '        spec = _flow_mounted({"flow_id": "data_qa_steps"}, [], ["nl2sql"])'),
    ('F11 快照不存流程（恢复必然从头再推一遍）',
     'src/octoever/agent/loop.py',
     '        "flow": flow,', '        "flow": None,'),
    ('F12 恢复路径绕过模块闸门（暂停期间模块被关掉，指令照旧往下发）',
     'src/octoever/agent/loop.py',
     '        return _flow_mounted({"flow_id": flow_id}, tool_names, mods)',
     '        return _flow_mounted({"flow_id": flow_id}, tool_names, [])'),
    ('F13 空请求守卫漏掉 flow_id（只带它 ⇒ 400，整个新组不可用）',
     'src/octoever/api/routes_agent.py',
     '"max_iters", "total_timeout_s", "scenario_ids", "flow_id")):',
     '"max_iters", "total_timeout_s", "scenario_ids")):'),
    ('F14 写侧未知 id 静默丢掉（我点了保存、勾没勾上、也不报错）',
     'src/octoever/api/routes_agent.py',
     '        if wanted_flow and wanted_flow not in FLOWS:\n'
     '            raise HTTPException(\n'
     '                status_code=400,\n'
     '                detail=f"平台没有这条「流程」：{wanted_flow}")',
     '        if False:\n'
     '            raise HTTPException(\n'
     '                status_code=400,\n'
     '                detail=f"平台没有这条「流程」：{wanted_flow}")'),
    ('F15 空串被当成"没传"（把流程关掉在界面上什么都不会发生）',
     'src/octoever/api/routes_agent.py',
     '        flow_id = wanted_flow', '        flow_id = wanted_flow or None'),
    ('F16 读面不回吐流程（改完界面不跟着变）',
     'src/octoever/api/routes_agent.py',
     '        "flow": flow_cat,', '        "flow": None,'),
]

ALL_ON = ["qa", "nl2sql", "extraction", "crawl", "schedule"]
FLOW_ID = "data_qa_steps"
TOOLS = ["schema_describe", "sql_query"]

# ── HTTP 面（写面 / 读面）：与 `test_agent_scenarios.py` 同款脚手架 ──────────
JWT_SECRET = "test-secret-for-agent-flow-tests-0123456789"
TENANT = "default"
_ALL_ON = {"nl2sql": True, "crawl": True, "extraction": True, "agent": True}


@pytest.fixture(autouse=True)
def _clear_caches():
    """两个进程内缓存都要清 —— 不清的话上一条用例的残留会让本条**静默**拿到旧值。"""
    from octoever.utils import tenant_features as tf

    tf._features_cache.clear()
    _TOKENS.clear()
    yield
    tf._features_cache.clear()
    _TOKENS.clear()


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
    u = username or f"agent_flow_{role}"
    return TestClient(app, headers={"Authorization": f"Bearer {_token(u, role)}"})


def _stub_features(monkeypatch, feats: dict):
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features", lambda _tid: dict(feats))


def _tenant(tid: str = TENANT) -> str:
    from octoever.utils.tenant_store import get_tenant_store
    if not get_tenant_store().exists(tid):
        get_tenant_store().create(tid, f"流程测试 {tid}", "")
    return tid


def _put(client, **kw):
    return client.put("/api/v1/agent/config", json=kw)


def _ctx():
    return ToolCtx(tenant_id="t_flow", username="alice")


def _msgs(*, text: str = "SYS"):
    return [SystemMessage(content=text)]


def _flow(*, step: int = 0, injected=(0,), spec=None, spec_unset=False):
    return {"spec": F.FLOWS[FLOW_ID] if spec is None and not spec_unset else spec,
            "flow_id": FLOW_ID if not spec_unset else None,
            "step": step,
            "injected": list(injected)}


# ═══════════════════════════════════════════════════════════
#  挂载：没启用 / 挂不上 ⇒ 空串（不变式 1）
# ═══════════════════════════════════════════════════════════

def test_没启用流程时挂载段落是空串():
    assert F.mount_block({}, TOOLS, ALL_ON) == ""
    assert F.mount_block(None, TOOLS, ALL_ON) == ""
    # 库里存着一个注册表里没有的 id ⇒ 静默丢掉（对管理员可见的那一半在 `catalog`）
    assert F.mount_block({"flow_id": "no_such_flow"}, TOOLS, ALL_ON) == ""


def test_启用一条流程首步就进段落且mounted给出同一份():
    text = F.mount_block({"flow_id": FLOW_ID}, TOOLS, ALL_ON)
    assert text
    assert "schema_describe" in text
    assert "第 1 步" in text
    # 🔴 **只有首步**：后续步骤由轮间驱动点追加，不在挂载时就全塞进去
    assert "第 2 步" not in text
    assert F.mounted({"flow_id": FLOW_ID}, TOOLS, ALL_ON) is F.FLOWS[FLOW_ID]


def test_模块没开通时整条不挂载且mounted也不给():
    """🔴 不变式 2：文本与运行态**必须**在"模块没开通"这条上给出同一个答案。

    两处若不一致（文本空串、运行态非 None），驱动点会以 `injected=[0]` 起手，
    而 system 里根本没有第 0 步 ⇒ **整条流程少一步**，且**没有任何红灯**。
    """
    assert F.mount_block({"flow_id": FLOW_ID}, TOOLS, []) == ""
    assert F.mounted({"flow_id": FLOW_ID}, TOOLS, []) is None


def test_缺工具在段落里被逐条点名():
    text = F.mount_block({"flow_id": FLOW_ID}, [], ALL_ON)
    assert "schema_describe" in text          # 指令里那句"用 X"仍在
    assert "不可用" in text                    # 但**逐条点名**它这次没有
    assert "不要用别的方式拼凑" in text        # 且不许拿别的路数糊一个答案


def test_步骤里的工具都可用时不出现不可用那句():
    assert "不可用" not in F.mount_block({"flow_id": FLOW_ID}, TOOLS, ALL_ON)


# ═══════════════════════════════════════════════════════════
#  驱动点：按步推进 + 可重入 + 没挂就零改动（不变式 1 / 3 / 4）
# ═══════════════════════════════════════════════════════════

def test_驱动点按步推进下一轮的指令进messages0():
    msgs, flow = _msgs(), _flow()
    before = len(msgs[0].content)
    L._drive_flow(flow, msgs, [{"tool": "schema_describe"}], TOOLS)
    assert flow["step"] == 1
    assert flow["injected"] == [0, 1]
    assert len(msgs[0].content) > before
    assert "第 2 步" in msgs[0].content
    assert msgs[0].content.startswith("SYS")   # 🔴 是**追加**，不是替换


def test_本步的工具没被尝试过就不推进():
    """🔴 不变式 4：看的是"尝试过"，不是"成功了"。"""
    msgs, flow = _msgs(), _flow()
    L._drive_flow(flow, msgs, [{"tool": "something_else"}], TOOLS)
    assert flow["step"] == 0
    assert flow["injected"] == [0]
    assert msgs[0].content == "SYS"


def test_驱动点可重入同一步只追加一次():
    """🔴 不变式 3：恢复重放会把同一轮再走一遍。"""
    msgs, flow = _msgs(), _flow()
    L._drive_flow(flow, msgs, [{"tool": "schema_describe"}], TOOLS)
    first = msgs[0].content
    L._drive_flow(flow, msgs, [{"tool": "schema_describe"}], TOOLS)
    assert msgs[0].content == first
    assert flow["injected"] == [0, 1]


def test_没挂流程时驱动点一个字节都不动():
    """🔴 不变式 1 的另一半：`spec is None` ⇒ 零开销、零改动。"""
    msgs = _msgs()
    flow = {"spec": None, "flow_id": None, "step": 0, "injected": []}
    L._drive_flow(flow, msgs, [{"tool": "schema_describe"}], TOOLS)
    assert msgs[0].content == "SYS"
    assert flow == {"spec": None, "flow_id": None, "step": 0, "injected": []}


def test_末步之后不再往system里追加():
    msgs, flow = _msgs(), _flow(step=2, injected=(0, 1, 2))
    L._drive_flow(flow, msgs, [{"tool": "schema_describe"}], TOOLS)
    assert flow["step"] == 3
    assert msgs[0].content == "SYS"


# ═══════════════════════════════════════════════════════════
#  声明期自检（错必须是静态的 ⇒ import 时炸）
# ═══════════════════════════════════════════════════════════

def test_步数超过轮数预算在声明期就炸(monkeypatch):
    """🔴 **写死 6 步**，⛔ 不用 `MAX_FLOW_STEPS + 1` 去构造。

    用常量去构造，这条用例就变成"上限相对它自己"的同义反复：把上限从 5 改成 50，
    用例照样绿（6 步那个数跟着变成 51）—— 而那正是**要拦的那个改动**。
    6 步已经超过默认轮数预算（`agent_max_iters` 默认 8）里留给流程的余量 ⇒
    "流程永远走不完"表现为「任务做了一半就没了」，**没有任何红灯**。
    """
    base = F.FLOWS[FLOW_ID]
    many = dataclasses.replace(
        base, id="too_long",
        steps=tuple(dataclasses.replace(base.steps[0], id=f"s{i}") for i in range(6)))
    monkeypatch.setitem(F.FLOWS, "too_long", many)
    with pytest.raises(ValueError, match="超过上限"):
        F._validate_registry()


def test_声明期自检拦下这三种写错(monkeypatch):
    """id 形状 / 超长指令 / 未知模块 —— 三种都是**静默**失效，必须当场炸。

    ⚠️ 查的是**字典键**（`FLOWS` 由 `{f.id: f}` 建成 ⇒ 键与 `id` 恒等），
    所以这里连键一起改 —— 只改 `spec.id` 的话自检根本看不到（它是按 `items()` 走的）。
    """
    base = F.FLOWS[FLOW_ID]
    bad_ones = {
        "BAD-ID": {},
        "long_step": {"steps": (dataclasses.replace(
            base.steps[0], instruction="x" * (F.MAX_STEP_CHARS + 1)),)},
        "bad_mod": {"requires_modules": ("nl2sq1",)},
    }
    for fid, kw in bad_ones.items():
        monkeypatch.setitem(F.FLOWS, fid, dataclasses.replace(base, id=fid, **kw))
        with pytest.raises(ValueError):
            F._validate_registry()
        monkeypatch.delitem(F.FLOWS, fid)
    F._validate_registry()   # 收尾：真品那张表仍然过得去


def test_启用值按白名单过滤且列表一律按未启用():
    """🔴 `enabled_flow` 是**公开**判据（`catalog` 也用它），白名单必须在它身上生效。

    ⚠️ 光靠 `mount_block` 那条测不出来：`_resolve` 里还有一次 `FLOWS.get`，
    两层白名单**互相掩盖** ⇒ 拆掉 `enabled_flow` 这层，挂载结果**逐字节不变**
    （等价变异）。⇒ 这条必须**直接**问它。
    """
    assert F.enabled_flow({"flow_id": FLOW_ID}) == FLOW_ID
    assert F.enabled_flow({"flow_id": "no_such_flow"}) is None
    # ⛔ 不接受 list：存成列表等于悄悄支持"多条流程"，而两条流程会抢同一轮且无红灯
    assert F.enabled_flow({"flow_id": [FLOW_ID]}) is None
    assert F.enabled_flow({"flow_id": True}) is None
    assert F.enabled_flow({}) is None
    assert F.enabled_flow(None) is None


def test_注册表里那一条示例流程是合法且非空的():
    """🔴 空表 ⇒ 又是一层"逐字节等价"的死代码（删钩子的同一个理由）。"""
    assert FLOW_ID in F.FLOWS
    spec = F.FLOWS[FLOW_ID]
    assert 2 <= len(spec.steps) <= F.MAX_FLOW_STEPS
    assert spec.requires_modules          # 有模块闸门，才谈得上"没开通就不给挂"
    assert [s.tools for s in spec.steps].count(()) <= 1   # ⛔ 不是一串纯指令步


# ═══════════════════════════════════════════════════════════
#  快照三态（不变式 5）+ 恢复不重算
# ═══════════════════════════════════════════════════════════

def _payload(flow):
    return L._snapshot_payload(_msgs(), [], TOOLS, 1, "q", _ctx(), [], None, flow)


def test_快照里的流程三态互不相同():
    """`None` = 未知（旧快照 / 读配置炸了）；挂空 = 知道、没挂；挂上 = 知道、在第 N 步。"""
    unknown = _payload(None)["flow"]
    assert unknown is None
    off = _payload({"spec": None, "flow_id": None, "step": 0, "injected": []})["flow"]
    assert off == {"spec": None, "flow_id": None, "step": 0, "injected": []}
    on = _payload(_flow(step=2, injected=(0, 1, 2)))["flow"]
    assert on["flow_id"] == FLOW_ID
    assert on["step"] == 2 and on["injected"] == [0, 1, 2]
    assert unknown != off != on


def test_恢复时按id现查且模块关掉就不驱动(monkeypatch):
    """🔴 恢复路径**共用挂载那一个判据**（`mounted`），只有"启用态从哪来"不同。"""
    from octoever.utils import tenant_features as tf

    monkeypatch.setattr(tf, "get_features", lambda _t: {"nl2sql": True})
    assert L._flow_spec_on_resume(FLOW_ID, "t_flow", TOOLS) is F.FLOWS[FLOW_ID]

    monkeypatch.setattr(tf, "get_features", lambda _t: {})
    assert L._flow_spec_on_resume(FLOW_ID, "t_flow", TOOLS) is None

    # 平台在暂停期间删了这条流程 ⇒ 不驱动（system 里那几步是快照的一部分，照旧留着）
    monkeypatch.setattr(tf, "get_features", lambda _t: {"nl2sql": True})
    assert L._flow_spec_on_resume("no_such_flow", "t_flow", TOOLS) is None
    assert L._flow_spec_on_resume(None, "t_flow", TOOLS) is None


# ═══════════════════════════════════════════════════════════
#  写面 / 读面：没有它，上面整层在生产上**开不了**（只能看测试跑）
# ═══════════════════════════════════════════════════════════

def test_写面能开一条流程读完能看见(monkeypatch):
    """🔴 写→读闭环：`GET` 回吐的 `flow.flow_id` 就是**服务端真正会执行**的那一条。"""
    _stub_features(monkeypatch, _ALL_ON)
    _tenant()
    c = _client("admin")
    r = _put(c, flow_id=FLOW_ID)
    assert r.status_code == 200, r.text
    assert r.json()["flow_id"] == FLOW_ID

    got = c.get("/api/v1/agent/config").json()["flow"]
    assert got["flow_id"] == FLOW_ID
    assert [i["id"] for i in got["items"] if i["enabled"]] == [FLOW_ID]
    assert got["unknown_id"] is None
    # 目录里那条**这次真能挂**（模块开着、工具在）
    item = next(i for i in got["items"] if i["id"] == FLOW_ID)
    assert item["usable"] is True and item["blocked_by"] == []


def test_只带flow_id的请求不会被空请求守卫打回(monkeypatch):
    """🔴 新字段名漏加进那个元组的症状 = **整个新组不可用**，而既有用例全绿。"""
    _stub_features(monkeypatch, _ALL_ON)
    _tenant()
    assert _put(_client("admin"), flow_id=FLOW_ID).status_code == 200


def test_写面拒绝平台没有的流程而不是静默丢掉(monkeypatch):
    _stub_features(monkeypatch, _ALL_ON)
    _tenant()
    r = _put(_client("admin"), flow_id="no_such_flow")
    assert r.status_code == 400, r.text
    assert "平台没有这条「流程」" in r.json()["detail"]


def test_空串是把流程关掉而不是没传(monkeypatch):
    """🔴 三态：不传 / 空串 / 有值 —— 空串是**明确要求**，写面必须落库并如实回吐。

    ⚠️ **读面（`GET`）会把空串压成 `None`，这是有意的、与「方案」那边同款**：
    `catalog` 报的是"**这次会挂哪一条**"，而空串与缺键在这件事上是同一个答案
    （一条都不挂）。⛔ 别为了"保住三态"去改读面 —— 要先改就两边一起改，
    否则前端会拿到一个 `""` 而永远等不到 `None`（单选件的初值就错了）。
    """
    _stub_features(monkeypatch, _ALL_ON)
    _tenant()
    c = _client("admin")
    assert _put(c, flow_id=FLOW_ID).status_code == 200
    r = _put(c, flow_id="")
    assert r.status_code == 200, r.text
    assert r.json()["flow_id"] == ""          # ⛔ 不是 None、也不是"这次没提到它"
    assert c.get("/api/v1/agent/config").json()["flow"]["flow_id"] is None


def test_流程写面不认列表(monkeypatch):
    """🔴 互斥单选：⛔ 收列表 = 悄悄支持"多条流程"（两条会抢同一轮且无红灯）。"""
    _stub_features(monkeypatch, _ALL_ON)
    _tenant()
    assert _put(_client("admin"), flow_id=[FLOW_ID]).status_code == 422


def test_模块没开通时目录如实说不能挂(monkeypatch):
    _stub_features(monkeypatch, {"nl2sql": False})
    _tenant()
    c = _client("admin")
    assert _put(c, flow_id=FLOW_ID).status_code == 200
    item = next(i for i in c.get("/api/v1/agent/config").json()["flow"]["items"]
                if i["id"] == FLOW_ID)
    assert item["usable"] is False
    assert F.BLOCKED_MODULE_OFF in item["blocked_by"]
