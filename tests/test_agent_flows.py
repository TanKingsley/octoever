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
4. 🔴 **推进一步看的是"成没成"，不是"试没试过"**（⚠️ **8b 起改了**：8a 写的是"尝试过"，
   那句**已被这里推翻**，别再照它写代码）。成败只读工具层**已有的** `ok` 一档，
   ⛔ 不引入重试/熔断（那是批 10 且是另一件东西），所以这里只有"成 / 没成 / 还没轮到"三态。
   ⚠️ **"没成"判得刻意保守**：声明的工具**全都试过、一个都没成**才算失败 ——
   见 `flows.verdict` 的 docstring（判早了会在模型正要改 SQL 重试时把它打断，
   而现象是"有时走第三步、有时走第二步"，看不出原因）。
5. 🔴 **快照三态不许合并**：`None`（未知）/ 挂着但没走 / 挂着且在第 N 步——
   读出来必须**互不相同**，否则"恢复不重算第几步"那条纪律就没有载体。
6. 🔴 **谓词优先于失败策略**：`next_if` 命中就按它走，**⛔ 不看成败**。倒过来先判
   `verdict` 的话，作者显式写的失败分支（`tool_failed`）**永远不可达** ——
   失败会先被 `on_fail` 吃掉，而现象是"我写了失败分支却按 `on_fail` 停了"。
7. 🔴 **被分支跳过的步不进 system**：推进时**只注入目标那一步**，⛔ 不按 `range` 补 ——
   补的话被跳过那步的指令照样下发，模型会先做第 2 步再做第 3 步，**分支等于没生效**，
   而 `step` 与 `injected` 两处都是对的（**没有任何红灯**）。
8. 🔴 **被放弃时必须给模型一句话**（`notice_block`）：`stopped` / `skipped` 与"走完"
   落在同一个下标上，不给话的话模型不知道自己被放弃了，会一直重试到 `max_iters`，
   用户拿到半截答案且**没有任何解释**。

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

from octoever.agent.skills import staged as F
from octoever.agent import loop as L
from octoever.agent.registry import ToolCtx
from octoever.main import app


@pytest.fixture(autouse=True)
def _skill_samples(install_skill_samples):
    """本文件**自带样本** —— 出厂「方案 / 流程」注册表自 2026-10-05 起为空。

    见 `docs/archive/agent-skills-removal-plan.md` §0.5（只删内容、留机制）：机制一行未动，
    只是样本不再借生产注册表 —— 测的仍是同一套机制。
    """


MUTATION_TARGET = "src/octoever/agent/skills/staged.py"

MUTATIONS = [
    ('F1 空配置也拼一段（全平台每个空间的提示词被悄悄改了）',
     '    spec = mounted(block, available_tools, modules_on, max_iters)\n    if spec is None:\n        return ""',
     '    spec = mounted(block, available_tools, modules_on, max_iters)\n'
     '    if spec is None:\n        return "\\n## 本空间启用的流程\\n"'),
    ('F2 白名单失效（注册表里没有的 id 也照挂）',
     '    return v if v and v in FLOWS else None',
     '    return v if v else None'),
    ('F3 模块闸门失效（没开通那个模块也照着它的规矩干）',
     '    if [m for m in spec.requires_modules if m not in set(modules_on)]:\n'
     '        return None, [BLOCKED_MODULE_OFF]',
     '    if False:\n        return None, [BLOCKED_MODULE_OFF]'),
    ('F4 挂载判据绕过模块闸门（段落里没第 0 步、运行态却以为注过了）',
     '    spec, _reasons = _resolve(enabled_flow(block), available_tools, modules_on, max_iters)\n'
     '    return spec',
     '    return FLOWS.get(enabled_flow(block) or "")'),
    ('F5 丢掉的工具不点名（模型拿着一个调不动的名字瞎撞）',
     '        if gone:\n', '        if False:\n'),
    ('F6 失败判早了（模型正要改 SQL 重试，流程把它打断）',
     '    if any(outcomes.get(t) for t in st.tools):\n        return "ok"\n'
     '    if all(t in outcomes for t in st.tools):\n        return "failed"',
     '    if any(outcomes.get(t) for t in st.tools):\n        return "ok"\n'
     '    if any(t in outcomes for t in st.tools):\n        return "failed"'),
    ('F7 步数上限悄悄放大（流程永远走不完，表现为"做了一半就没了"）',
     'MAX_FLOW_STEPS = 5', 'MAX_FLOW_STEPS = 50'),
    ('F8 声明期自检不再拦未知模块（打错一个字母 ⇒ 这道门永远不生效）',
     '        if unknown:\n            raise ValueError(',
     '        if False:\n            raise ValueError('),
    ('F9 驱动点不挡重复注入（恢复重放后 system 里有两份"第 1 步"）',
     'src/octoever/agent/loop.py',
     '    if new < len(spec.steps) and new not in flow["injected"]:\n'
     '        text = _flow_step_block(spec, new, tool_names)',
     '    if new < len(spec.steps):\n'
     '        text = _flow_step_block(spec, new, tool_names)'),
    ('F10 没挂流程也追加（空配置不再逐字节等价）',
     'src/octoever/agent/loop.py',
     # 🔴 末尾必须带 `\n`：`step_block` 里那段是 `return None`，不带换行的话
     #    这条锚会**同时命中两处**（`return` 是 `return None` 的前缀）。这是本仓
     #    变异装置"锚必须唯一"那条检查真正拦下来的形状。
     '    spec = flow.get("spec")\n    if spec is None:\n        return\n',
     '    spec = flow.get("spec")\n'
     '    if spec is None:\n'
     '        spec = _flow_mounted({"flow_id": "data_qa_steps"}, [], ["nl2sql"], 99)\n'),
    ('F11 快照不存流程（恢复必然从头再推一遍）',
     'src/octoever/agent/loop.py',
     '        "flow": flow,', '        "flow": None,'),
    ('F12 恢复路径绕过模块闸门（暂停期间模块被关掉，指令照旧往下发）',
     'src/octoever/agent/loop.py',
     '        return _flow_mounted({"flow_id": flow_id}, tool_names, mods, max_iters)',
     '        return _flow_mounted({"flow_id": flow_id}, tool_names, [], max_iters)'),
    ('F13 空请求守卫漏掉 skill_ids（只带它 ⇒ 400，整个新组不可用）',
     'src/octoever/api/routes_agent.py',
     # 🆕 元组尾后来补了 `context_input_max`（批 9），锚扩到它那一行；
     # 变异只摘 `skill_ids`，其余字段原样保留。
     '"max_iters", "total_timeout_s", "skill_ids",\n'
     '                     "context_input_max")):',
     '"max_iters", "total_timeout_s",\n'
     '                     "context_input_max")):'),
    ('F14 写侧未知 id 静默丢掉（我点了保存、勾没勾上、也不报错）',
     'src/octoever/agent/skills/catalog.py',
     '        raise ValueError(f"平台没有这些「技能」：{\'、\'.join(unknown)}")',
     '        pass'),
    ('F15 互斥单选不再拦（两条流程抢同一轮，各说各的且无红灯）',
     'src/octoever/agent/skills/catalog.py',
     '    if len(staged_ids) > MAX_STAGED:', '    if False:'),
    ('F16 读面不回吐技能（改完界面不跟着变）',
     'src/octoever/api/routes_agent.py',
     '        "skills": skills_cat,', '        "skills": None,'),
    ('F25 回吐漏掉流程那条（前端保存后勾自己跳掉，而库里是好的）',
     'src/octoever/api/routes_agent.py',
     # 🆕 上传那一批把回吐扩成三段（方案 / 流程 / 上传）⇒ 锚跟着换。
     # 变异仍只摘「流程那条」，判据不变。
     '        out["skill_ids"] = (list(saved_scen)\n'
     '                            + ([saved_flow] if saved_flow else [])\n'
     '                            + list(saved_ups))',
     '        out["skill_ids"] = (list(saved_scen)\n'
     '                            + list(saved_ups))'),
    ('F26 目录并表时不带 drive_mode（前端分不出哪条是流程 ⇒ 回退成"两块"）',
     'src/octoever/agent/skills/catalog.py',
     '        items.append({**it, "drive_mode": drive_mode_of(spec), "source": spec.source})',
     '        items.append({**it})'),
    ('F27 两张表的 id 撞车不再当场炸（后一张表静默赢，另一条从平台消失）',
     'src/octoever/agent/skills/registry.py',
     '    if clash:', '    if False:'),
    # ── 8b：分支 + 失败策略 ──────────────────────────────────────────────
    ('F17 按区间补注入（被分支跳过的那一步也下发，分支等于没生效）',
     'src/octoever/agent/loop.py',
     '    if new < len(spec.steps) and new not in flow["injected"]:\n'
     '        text = _flow_step_block(spec, new, tool_names)\n'
     '        if text and messages and isinstance(messages[0], SystemMessage):\n'
     '            messages[0] = SystemMessage(content=str(messages[0].content or "") + text)\n'
     '        flow["injected"].append(new)',
     '    for k in range(old, new + 1):\n'
     '        if k >= len(spec.steps) or k in flow["injected"]:\n'
     '            continue\n'
     '        text = _flow_step_block(spec, k, tool_names)\n'
     '        if text and messages and isinstance(messages[0], SystemMessage):\n'
     '            messages[0] = SystemMessage(content=str(messages[0].content or "") + text)\n'
     '        flow["injected"].append(k)'),
    ('F18 先判成败再看谓词（作者写的失败分支永远不可达）',
     'src/octoever/agent/skills/staged.py',
     '    for p in st.next_if:\n'
     '        if not _pred_hit(p, outcomes):\n'
     '            continue\n'
     '        # ⚠️ 目标不存在 / 越界在声明期就炸过；这里仍按"找不到就顺序下一步"兜底，\n'
     '        # ⛔ 不抛 —— 驱动点在每轮必经之路上，抛异常 = 整轮任务 500。\n'
     '        for i, s in enumerate(spec.steps):\n'
     '            if s.id == p.to:\n'
     '                return i, ""\n'
     '        break   # 谓词命中了但目标不在注册表里 ⇒ 落到下面的顺序逻辑，不静默停在原地\n'
     '    v = verdict(spec, step, outcomes)\n',
     '    v = verdict(spec, step, outcomes)\n'),
    ('F19 没试过的工具也算"失败"（谓词提前命中，流程跳到收尾步）',
     '    if p.kind == PRED_TOOL_FAILED:\n'
     '        return p.tool in outcomes and not outcomes[p.tool]',
     '    if p.kind == PRED_TOOL_FAILED:\n'
     '        return not outcomes.get(p.tool)'),
    ('F20 失败策略两档对调（该停的跳了、该跳的停了）',
     '        if st.on_fail == ON_FAIL_STOP:\n'
     '            return len(spec.steps), "stopped"\n'
     '        return step + 1, "skipped"',
     '        if st.on_fail == ON_FAIL_STOP:\n'
     '            return step + 1, "skipped"\n'
     '        return len(spec.steps), "stopped"'),
    ('F21 被放弃时不告诉模型（它会一直重试到 max_iters，用户拿到半截答案）',
     'src/octoever/agent/loop.py',
     '    if reason:\n        text = _flow_notice_block(spec, old, reason)',
     '    if False:\n        text = _flow_notice_block(spec, old, reason)'),
    ('F22 声明期不校验 on_fail（打错一个字母 ⇒ "跳过"那一档静默失效）',
     '            if st.on_fail not in ON_FAIL_VALUES:',
     '            if False and st.on_fail not in ON_FAIL_VALUES:'),
    ('F23 声明期不校验分支目标存在（`to` 写错 ⇒ 流程静默按顺序走）',
     '                if p.to not in step_ids:',
     '                if False and p.to not in step_ids:'),
    ('F24 声明期允许回跳（指令反复注入且 system 不回滚）',
     '                if step_ids.index(p.to) <= i:',
     '                if False and step_ids.index(p.to) <= i:'),
    ('F28 预算闸门失效（步数超过租户轮数预算也照挂 ⇒ 结构上走不完且无红灯）',
     'src/octoever/agent/skills/staged.py',
     '    if max_iters is not None and len(spec.steps) > max_iters:\n'
     '        return None, [BLOCKED_BUDGET_TOO_SMALL]',
     '    if False:\n'
     '        return None, [BLOCKED_BUDGET_TOO_SMALL]'),
    ('F29 预算判据写成 `>=`（3 步的流程配 3 轮被误挡，而界面上它整个不见了）',
     'src/octoever/agent/skills/staged.py',
     '    if max_iters is not None and len(spec.steps) > max_iters:',
     '    if max_iters is not None and len(spec.steps) >= max_iters:'),
]

ALL_ON = ["qa", "nl2sql", "extraction", "crawl", "schedule"]
FLOW_ID = "data_qa_steps"
TOOLS = ["schema_describe", "sql_query"]
#: 🔴 绝大多数用例**故意**给一个宽裕的预算（> 任何一条流程的步数）：本文件要守的是
#: 挂载/驱动那几条不变式，⛔ 不是预算闸门 —— 让预算在这里顺手挡掉流程，那些用例
#: 会**静默变成空用例**（挂载恒为空串，断言恰好都还成立）。预算那条闸门自己的
#: 用例在文件末尾，用的是**故意小**的数。
BUDGET = 99
#: 故意**小**的预算（小于 `data_qa_steps` 的 3 步）—— 预算那条闸门自己的用例用它。
TIGHT = 2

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


def _done(tool: str, ok: bool = True) -> dict:
    """一行**已经跑完**的调用记录。

    🔴 驱动点只认 `state == done` 的行（`loop.STEP_DONE`）：本轮刚登记、还没发出去的
    `pending` 行不算"试过" —— 算进去的话，模型刚开口要调 `sql_query`（一次都还没跑）
    就会被判成"没成"，流程当场跳到收尾步。⚠️ 所以这里的 `state` 不是装饰。
    """
    return {"tool": tool, "state": L.STEP_DONE, "ok": ok}


# ═══════════════════════════════════════════════════════════
#  挂载：没启用 / 挂不上 ⇒ 空串（不变式 1）
# ═══════════════════════════════════════════════════════════

def test_没启用流程时挂载段落是空串():
    assert F.mount_block({}, TOOLS, ALL_ON, BUDGET) == ""
    assert F.mount_block(None, TOOLS, ALL_ON, BUDGET) == ""
    # 库里存着一个注册表里没有的 id ⇒ 静默丢掉（对管理员可见的那一半在 `catalog`）
    assert F.mount_block({"flow_id": "no_such_flow"}, TOOLS, ALL_ON, BUDGET) == ""


def test_启用一条流程首步就进段落且mounted给出同一份():
    text = F.mount_block({"flow_id": FLOW_ID}, TOOLS, ALL_ON, BUDGET)
    assert text
    assert "schema_describe" in text
    assert "第 1 步" in text
    # 🔴 **只有首步**：后续步骤由轮间驱动点追加，不在挂载时就全塞进去
    assert "第 2 步" not in text
    assert F.mounted({"flow_id": FLOW_ID}, TOOLS, ALL_ON, BUDGET) is F.FLOWS[FLOW_ID]


def test_模块没开通时整条不挂载且mounted也不给():
    """🔴 不变式 2：文本与运行态**必须**在"模块没开通"这条上给出同一个答案。

    两处若不一致（文本空串、运行态非 None），驱动点会以 `injected=[0]` 起手，
    而 system 里根本没有第 0 步 ⇒ **整条流程少一步**，且**没有任何红灯**。
    """
    assert F.mount_block({"flow_id": FLOW_ID}, TOOLS, [], BUDGET) == ""
    assert F.mounted({"flow_id": FLOW_ID}, TOOLS, [], BUDGET) is None


def test_预算比步数少时整条不挂载():
    """🆕 2026-10-02：租户的轮次预算 **小于** 流程步数 ⇒ 整条不挂载。

    🔴 为什么不是"照挂、走到哪算哪"：`max_iters` 是 `for i in range(...)` 的上界，
    步数超过它时流程**在结构上就走不完**，而现象是「任务做了一半就没了」——
    用户以为模型偷懒、管理员以为流程没生效，**两边都没有红灯**。

    ⚠️ 与模块那条一样，**文本与运行态必须同时**给出"没挂"（不变式 2）：只挡一边的话，
    驱动点会拿着一个非 None 的 spec 往下推，而 system 里一个字都没注入。
    """
    assert F.mount_block({"flow_id": FLOW_ID}, TOOLS, ALL_ON, TIGHT) == ""
    assert F.mounted({"flow_id": FLOW_ID}, TOOLS, ALL_ON, TIGHT) is None


def test_预算刚好等于步数时照挂():
    """🔴 **边界**：判据是"步数 **>** 预算"，⛔ 不是 `>=`。

    3 步的流程配 3 轮预算是**走得完的**（每轮推进一步，第 3 轮收尾）——
    写成 `>=` 会把它误挡，而现象是"管理员把预算调到 3、流程反而整个不见了"，
    且没有任何地方说为什么。这条用例就是为 `>=` 那个变异存在。
    """
    steps = len(F.FLOWS[FLOW_ID].steps)
    assert steps == 3, "这条用例把 3 当已知数写死了；流程改了步数这里要跟着改"
    assert F.mount_block({"flow_id": FLOW_ID}, TOOLS, ALL_ON, steps)
    assert F.mounted({"flow_id": FLOW_ID}, TOOLS, ALL_ON, steps) is F.FLOWS[FLOW_ID]


def test_预算未知时不挡failopen():
    """🔴 `None` = **未知** ⇒ 照挂（fail-open），方向与模块那条**刻意相反**。

    挡掉 = **不给模型**那段指令 ⇒ 一个配了流程的空间**悄悄退回没有流程**。
    宁可挂上去走不完（用户看得见"做到一半"），也不要静默地少一套规矩。
    （同 `mount_block` / `_scenario_mount` 那条：注入的是指令文本，猜错方向就是
    给模型一套没人批准的规矩 —— 这里"没人批准"的那一套恰好是"没有流程"。）
    """
    assert F.mount_block({"flow_id": FLOW_ID}, TOOLS, ALL_ON, None)
    assert F.mounted({"flow_id": FLOW_ID}, TOOLS, ALL_ON, None) is F.FLOWS[FLOW_ID]


def test_模块没开通优先于预算太小():
    """两条同时命中 ⇒ 报 `module_off`（更根本、也更可操作：开通模块它就自动可用了）。"""
    _spec, reasons = F._resolve(FLOW_ID, TOOLS, [], TIGHT)
    assert reasons == [F.BLOCKED_MODULE_OFF]


def test_目录把预算这条原因如实交出去():
    """管理面要**说出来**（与装配面的 fail-quiet 分工，同 `requires_modules` 那条）。"""
    cat = F.catalog({"flow_id": FLOW_ID}, TOOLS, ALL_ON, TIGHT)
    item = cat["items"][0]
    assert item["blocked_by"] == [F.BLOCKED_BUDGET_TOO_SMALL]
    assert item["usable"] is False
    # ⛔ 别顺手回吐 `max_iters`：界面要显示的那个数顶层 `/agent/config` 已经给了
    # （`agentCfg.maxIters`），两个来源迟早对不上。
    assert "max_iters" not in cat


def test_恢复路径也按预算挡(monkeypatch):
    """🔴 恢复路径共用同一个判据（`_flow_spec_on_resume` ⇒ `mounted`），只换输入来源。

    ⚠️ 用的是**当前**的租户预算（⛔ 不是"暂停那一刻"那个数）：两道门都在恢复路径上
    重判一次，"暂停期间配置变了的空间按新配置跑"。副作用是**已注入**的那几步不回收
    （它们在快照里），所以现象是"停在原处"，不是"少了几段指令"。
    """
    from octoever.utils import tenant_features as tf

    monkeypatch.setattr(tf, "get_features", lambda _t: {"nl2sql": True})
    assert L._flow_spec_on_resume(FLOW_ID, "t_flow", TOOLS, BUDGET) is F.FLOWS[FLOW_ID]
    assert L._flow_spec_on_resume(FLOW_ID, "t_flow", TOOLS, TIGHT) is None


def test_缺工具在段落里被逐条点名():
    text = F.mount_block({"flow_id": FLOW_ID}, [], ALL_ON, BUDGET)
    assert "schema_describe" in text          # 指令里那句"用 X"仍在
    assert "不可用" in text                    # 但**逐条点名**它这次没有
    assert "不要用别的方式拼凑" in text        # 且不许拿别的路数糊一个答案


def test_步骤里的工具都可用时不出现不可用那句():
    assert "不可用" not in F.mount_block({"flow_id": FLOW_ID}, TOOLS, ALL_ON, BUDGET)


# ═══════════════════════════════════════════════════════════
#  驱动点：按步推进 + 可重入 + 没挂就零改动（不变式 1 / 3 / 4）
# ═══════════════════════════════════════════════════════════

def test_驱动点按步推进下一轮的指令进messages0():
    msgs, flow = _msgs(), _flow()
    before = len(msgs[0].content)
    L._drive_flow(flow, msgs, [_done("schema_describe")], TOOLS)
    assert flow["step"] == 1
    assert flow["injected"] == [0, 1]
    assert len(msgs[0].content) > before
    assert "第 2 步" in msgs[0].content
    assert msgs[0].content.startswith("SYS")   # 🔴 是**追加**，不是替换


def test_本步没做成之前不推进():
    """🔴 不变式 4（8b 版）：三态 —— 没轮到 / 没成 / 成了 ⇒ 只往前挪一格。

    ⚠️ 这条用例**必须**同时钉住"没轮到"那一格：只看"没成也会推进"的话，
    把 `verdict` 写成"有 `outcomes` 就算失败"（即 `p.tool in outcomes` 那个退化版）
    照样绿 —— 而那个退化版会在**模型第一轮还没动手**时就把流程推到收尾步。
    """
    # ① 还没轮到：模型这轮调的是别的工具 ⇒ 原地不动，一个字都不追加
    msgs, flow = _msgs(), _flow()
    L._drive_flow(flow, msgs, [{"tool": "something_else", "state": L.STEP_DONE, "ok": True}],
                  TOOLS)
    assert flow["step"] == 0
    assert flow["injected"] == [0]
    assert msgs[0].content == "SYS"
    # ② 登记了但**还没发出去**（pending）⇒ 同样不算试过
    msgs, flow = _msgs(), _flow()
    L._drive_flow(flow, msgs, [{"tool": "schema_describe", "state": L.STEP_PENDING}], TOOLS)
    assert flow["step"] == 0
    assert msgs[0].content == "SYS"
    # ③ 成了 ⇒ 正常推进一格（这一支由上面那条用例覆盖，这里只钉"与①②不同"）
    msgs, flow = _msgs(), _flow()
    L._drive_flow(flow, msgs, [_done("schema_describe")], TOOLS)
    assert flow["step"] == 1


def test_驱动点可重入同一步只追加一次():
    """🔴 不变式 3：恢复重放会把同一轮再走一遍。"""
    msgs, flow = _msgs(), _flow()
    L._drive_flow(flow, msgs, [_done("schema_describe")], TOOLS)
    first = msgs[0].content
    L._drive_flow(flow, msgs, [_done("schema_describe")], TOOLS)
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


# 🆕 2026-10-05：此处原有 `test_注册表里那一条示例流程是合法且非空的`，**已撤**。
# 出厂注册表清空之后它失去了**被测对象**（`docs/archive/agent-skills-removal-plan.md` §0.5：
# 只删内容、留机制）。撤它的理由不是"懒得改"，而是：本文件靠 `_skill_samples` 把样本
# 装回注册表，它就会转去断言**本文件的样本** —— 而名字与 docstring 仍在宣称守
# "平台出厂的那条流程" ⇒ 那是**假绿**。
# ⚠️ 将来若把出厂内容加回来，这条要**连同样本一起**加回来。


# ═══════════════════════════════════════════════════════════
#  快照三态（不变式 5）+ 恢复不重算
# ═══════════════════════════════════════════════════════════

def _payload(flow):
    # 🔴 尾部三个**用关键字传**（2026-10-04，批 13 加 `skill_versions` 时踩的）：
    # 它们是"逐笔追加"的列，位置传参意味着**任何一次往中间插参数**都会把后一个
    # 静默挤到下一位 —— 而这次的现场是 `flow` 的值被当成 `skill_versions` 收下，
    # 断言红在一个与本批**毫无关系**的用例上（`test_快照里的流程三态互不相同`）。
    # ⛔ 别改回位置传参。
    return L._snapshot_payload(_msgs(), [], TOOLS, 1, "q", _ctx(), [],
                               scenario_ids=None, skill_versions=None, flow=flow)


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
    assert L._flow_spec_on_resume(FLOW_ID, "t_flow", TOOLS, BUDGET) is F.FLOWS[FLOW_ID]

    monkeypatch.setattr(tf, "get_features", lambda _t: {})
    assert L._flow_spec_on_resume(FLOW_ID, "t_flow", TOOLS, BUDGET) is None

    # 平台在暂停期间删了这条流程 ⇒ 不驱动（system 里那几步是快照的一部分，照旧留着）
    monkeypatch.setattr(tf, "get_features", lambda _t: {"nl2sql": True})
    assert L._flow_spec_on_resume("no_such_flow", "t_flow", TOOLS, BUDGET) is None
    assert L._flow_spec_on_resume(None, "t_flow", TOOLS, BUDGET) is None


# ═══════════════════════════════════════════════════════════
#  写面 / 读面：没有它，上面整层在生产上**开不了**（只能看测试跑）
# ═══════════════════════════════════════════════════════════

def test_写面能开一条流程读完能看见(monkeypatch):
    """🔴 写→读闭环：`GET` 回吐的 `skills.skill_ids` 里那条流程就是**服务端真正会执行**的。"""
    _stub_features(monkeypatch, _ALL_ON)
    _tenant()
    c = _client("admin")
    r = _put(c, skill_ids=[FLOW_ID])
    assert r.status_code == 200, r.text
    assert r.json()["skill_ids"] == [FLOW_ID]

    got = c.get("/api/v1/agent/config").json()["skills"]
    assert got["skill_ids"] == [FLOW_ID]
    assert [i["id"] for i in got["items"] if i["enabled"]] == [FLOW_ID]
    assert got["unknown_ids"] == []
    # 目录里那条**这次真能挂**（模块开着、工具在）
    item = next(i for i in got["items"] if i["id"] == FLOW_ID)
    assert item["usable"] is True and item["blocked_by"] == []
    assert item["drive_mode"] == "staged" and item["source"] == "platform"


def test_只带skill_ids的请求不会被空请求守卫打回(monkeypatch):
    """🔴 新字段名漏加进那个元组的症状 = **整个新组不可用**，而既有用例全绿。"""
    _stub_features(monkeypatch, _ALL_ON)
    _tenant()
    assert _put(_client("admin"), skill_ids=[FLOW_ID]).status_code == 200


def test_写面拒绝平台没有的流程而不是静默丢掉(monkeypatch):
    _stub_features(monkeypatch, _ALL_ON)
    _tenant()
    r = _put(_client("admin"), skill_ids=["no_such_flow"])
    assert r.status_code == 400, r.text
    assert "平台没有这些「技能」" in r.json()["detail"]


def test_空表是把流程关掉而不是没传(monkeypatch):
    """🔴 三态：不传 / 空表 / 有值 —— 空表是**明确要求**，写面必须落库并如实回吐。

    ⚠️ **读面（`GET`）会把"没挂流程"压成不在 `skill_ids` 里**，这是有意的：
    `catalog` 报的是"**这次会挂哪几条**"，而"空串/缺键"在这件事上是同一个答案
    （一条流程都不挂）。⛔ 别为了"保住三态"去改读面 —— 要先改就两边一起改。

    🔄 S3′：写面的键从 `flow_id`（字符串）换成 `skill_ids`（列表），
    但**落库仍是 `flow_id` 单值**：`set_flow_id` 那条三态规则一个字没改。
    """
    _stub_features(monkeypatch, _ALL_ON)
    _tenant()
    c = _client("admin")
    assert _put(c, skill_ids=[FLOW_ID]).status_code == 200
    r = _put(c, skill_ids=[])
    assert r.status_code == 200, r.text
    assert r.json()["skill_ids"] == []        # ⛔ 不是 None、也不是"这次没提到它"
    assert c.get("/api/v1/agent/config").json()["skills"]["skill_ids"] == []
    # 🔴 落库那半边：真的是**空串**（明确关掉），⛔ 不是整块没写
    from octoever.utils.agent_config_store import get_agent_config_store
    assert get_agent_config_store().flow_block(TENANT).get("flow_id") == ""


def test_两条流程在同一条线上当场被拒(monkeypatch):
    """🔴 互斥单选的**守卫换了位置**：以前 `flow_id` 收列表 ⇒ 协议层 422。

    现在线是一条列表，**形状检查再也拦不住"两条流程"了**（两条 staged 的 id
    塞进同一个列表是合法形状）—— 改由 `validate_and_split` 按 `drive_mode`
    数出来。⇒ 这条测的必须是**路由层那道 400**：⛔ 写成 422 就是在测一个
    已经不存在的守卫（假绿：装置换了、断言还指着旧地方）。
    """
    _stub_features(monkeypatch, _ALL_ON)
    _tenant()
    # 先造第二条流程 —— 注册表里今天只有一条，现场加一条临时的（用例自己清理）。
    second = F.FlowSpec(id="t_second", name="第二条", description="互斥用例临时流程",
                        steps=F.FLOWS[FLOW_ID].steps, requires_modules=("nl2sql",))
    F.FLOWS["t_second"] = second
    try:
        r = _put(_client("admin"), skill_ids=[FLOW_ID, "t_second"])
        assert r.status_code == 400, r.text
        assert "互斥单选" in r.json()["detail"]
    finally:
        F.FLOWS.pop("t_second", None)
    # 形状不对（不是列表）仍在协议层被打回 422
    assert _put(_client("admin"), skill_ids=FLOW_ID).status_code == 422


def test_方案与流程在同一条线上_两种模式一起存(monkeypatch):
    """🔴 **S3′ 的核心判据**：一条线装着两种模式，落库仍**按模式拆回两个键**。

    失效形态（这条用例存在的理由）：只把线换成列表、落库却按"第一个键"塞全部，
    表现为**流程那条存进了 `scenario_ids`** —— 运行期 `enabled_flow` 读不到它，
    于是"界面上勾着、跑起来没生效"，且没有任何红灯。
    """
    _stub_features(monkeypatch, _ALL_ON)
    _tenant()
    c = _client("admin")
    r = _put(c, skill_ids=["data_qa", FLOW_ID])
    assert r.status_code == 200, r.text
    # ⚠️ 顺序 = 目录顺序（方案那批在前），与 `catalog()` 回吐的**同序**
    assert r.json()["skill_ids"] == ["data_qa", FLOW_ID]

    from octoever.utils.agent_config_store import get_agent_config_store
    store = get_agent_config_store()
    assert store.scenarios_block(TENANT).get("scenario_ids") == ["data_qa"], \
        "方案没落在 scenario_ids 上"
    assert store.flow_block(TENANT).get("flow_id") == FLOW_ID, \
        "流程没落在 flow_id 上（落错了键 ⇒ 运行期读不到它，且无红灯）"

    got = c.get("/api/v1/agent/config").json()["skills"]
    assert got["skill_ids"] == ["data_qa", FLOW_ID]
    assert {i["id"] for i in got["items"] if i["enabled"]} == {"data_qa", FLOW_ID}


# ═══════════════════════════════════════════════════════════
#  S3′ · 合并注册表与统一目录（`skills/registry.py` / `skills/catalog.py`）
# ═══════════════════════════════════════════════════════════

def test_id撞车在import时当场炸():
    """🔴 `{**SCENARIOS, **FLOWS}` 会让**后写的那张表静默赢**。

    失效形态：给一条流程起一个已经存在的方案 id ⇒ **那条方案从平台上消失**
    （挂载路径按 id 查 `SCENARIOS` 还在、但目录里它已经被流程顶掉），
    而发版、起服务、收用例**全都不报错**。

    ⚠️ 这条**只能直接调** `_assert_disjoint()`：真品两张表是静态的、不撞车，
    所以"import 时炸"这件事在真品上**永远不会发生** ⇒ 不直接调的话，
    这个守卫是一段没有任何用例看着的代码（删掉它全绿）。
    """
    from octoever.agent.skills import registry as R

    R._assert_disjoint()          # 真品：不炸
    R.FLOWS["data_qa"] = R.FLOWS[FLOW_ID]     # 现场造一次撞车
    try:
        with pytest.raises(ValueError, match="撞车"):
            R._assert_disjoint()
    finally:
        R.FLOWS.pop("data_qa", None)
    R._assert_disjoint()          # 收尾：恢复后仍然不炸


def test_统一目录里两个模式的item带同样的八个字段():
    """🔴 前端要**一张表**渲染两种模式 ⇒ item 的公共字段必须逐字同名。

    失效形态（这条用例存在的理由）：某一侧悄悄改了个字段名（比如 `usable` →
    `available`），前端按同一个名字读两条 ⇒ 那种模式的行**整列显示成空**，
    而两侧的单测各自全绿（谁都没写"两边要对齐"）。
    """
    from octoever.agent.skills.catalog import catalog

    items = catalog({"scenario_ids": ["data_qa"]}, {"flow_id": FLOW_ID}, {},
                    TOOLS, ALL_ON, BUDGET)["items"]
    by_id = {i["id"]: i for i in items}
    common = {"id", "name", "description", "version", "enabled", "usable",
              "blocked_by", "requires_modules"}
    assert common <= set(by_id["data_qa"]), "方案那条缺公共字段"
    assert common <= set(by_id[FLOW_ID]), "流程那条缺公共字段"
    assert by_id["data_qa"]["drive_mode"] == "prompt"
    assert by_id[FLOW_ID]["drive_mode"] == "staged"
    # ⚠️ 各自的专有字段**不许混**：并成一张表不等于把两套形状也并了
    assert "tools" in by_id["data_qa"] and "steps" not in by_id["data_qa"]
    assert "steps" in by_id[FLOW_ID] and "tools" not in by_id[FLOW_ID]


def test_统一目录的unknown_ids是两张表合起来的一条列表():
    """🔄 S3′：原来是 `flow` 那边的单值 `unknown_id` —— 装不下两条以上。

    失效形态：线上勾的一批里有两个都不认识 ⇒ 列表只回一个 ⇒ 界面上少一行，
    而用户没有任何办法知道另一个去哪了（它根本不在列表里，没有可取消的勾）。
    """
    from octoever.agent.skills.catalog import catalog

    # 🔄 S5′b：第三个 block 是上传那批（键 `uploaded_skill_ids`）——
    # 它同样必须进 `unknown_ids`，否则卸载一条技能之后界面上那个勾就**没有解释了**
    # （一行都不出现，也清不掉）。
    body = catalog({"scenario_ids": ["平台删了的方案"]}, {"flow_id": "平台删了的流程"},
                   {"uploaded_skill_ids": ["卸掉的上传技能"]}, TOOLS, ALL_ON, BUDGET)
    assert body["unknown_ids"] == ["平台删了的方案", "平台删了的流程", "卸掉的上传技能"]
    assert body["skill_ids"] == [], "不存在的那些一条都不该进启用列表"


def test_模块没开通时目录如实说不能挂(monkeypatch):
    _stub_features(monkeypatch, {"nl2sql": False})
    _tenant()
    c = _client("admin")
    assert _put(c, skill_ids=[FLOW_ID]).status_code == 200
    item = next(i for i in c.get("/api/v1/agent/config").json()["skills"]["items"]
                if i["id"] == FLOW_ID)
    assert item["usable"] is False
    assert F.BLOCKED_MODULE_OFF in item["blocked_by"]


# ═══════════════════════════════════════════════════════════
#  8b：分支谓词 + 失败策略（不变式 6 / 7 / 8）
# ═══════════════════════════════════════════════════════════

def _spec(*steps):
    """拼一条**临时流程**（用例自己声明"哪一步带哪个工具、谓词指向谁"）。

    ⚠️ id 走 `t_*` 且**不注册进 `FLOWS`** —— 本文件其它用例用的是真品那张表，
    这里要的是"随便造形状"，所以只走纯函数（`advance` / `notice_block`）。
    """
    return F.FlowSpec(id="t_x", name="临时", description="用例临时流程",
                      steps=tuple(steps))


def _step(sid, tools=(), *, on_fail=F.ON_FAIL_STOP, next_if=(), instruction="做这件事"):
    return F.StepSpec(id=sid, summary=f"第 {sid} 步", tools=tuple(tools),
                      instruction=instruction, next_if=tuple(next_if),
                      on_fail=on_fail)


def test_没做成的判据是全都试过且一个都没成():
    """🔴 `verdict` 三态 —— **判早了会在模型正要改 SQL 重试时把它打断**。

    同一轮里模型只试了第一次失败、正准备改一次再试 ⇒ 那时**不能**算"没成"。
    """
    s = _spec(_step("a", ("t1", "t2")))
    assert F.verdict(s, 0, {}) == "pending"                    # 一个都没试
    assert F.verdict(s, 0, {"t1": False}) == "pending"         # 试了一个、还有一个没试
    assert F.verdict(s, 0, {"t1": False, "t2": False}) == "failed"   # 全试过、全没成
    assert F.verdict(s, 0, {"t1": False, "t2": True}) == "ok"       # 有一个成了就算成
    assert F.verdict(s, 0, {"t1": True}) == "ok"
    # 纯指令步没有"等模型动手"这回事 ⇒ 恒 ok（否则末步永远 pending、流程走不完）
    assert F.verdict(_spec(_step("z")), 0, {}) == "ok"


def test_失败策略两档一个停一个跳():
    """`on_fail` 只有两档：`stop` ⇒ 流程就此结束；`skip` ⇒ 直接进下一步。"""
    out = {"t1": False, "t2": False}
    stop = _spec(_step("a", ("t1",)), _step("b"), _step("c"))
    assert F.advance(stop, 0, out) == (3, "stopped")
    skip = _spec(_step("a", ("t1",), on_fail=F.ON_FAIL_SKIP), _step("b"), _step("c"))
    assert F.advance(skip, 0, out) == (1, "skipped")
    # 都没成但还没到"全试过" ⇒ 原地（靠 max_iters 兜底，⛔ 不在这里加终止）
    assert F.advance(stop, 0, {}) == (0, "")


def test_被放弃时要给模型一句话():
    """🔴 不变式 8：不给话，模型会一直重试到 `max_iters`，用户拿到半截答案且没有解释。

    ⚠️ `stopped` 与"走完"落**同一个下标**（`len(spec.steps)`）⇒ 那个原因串是**唯一**
    能区分两者的东西，所以它必须一路传到注入点。
    """
    s = _spec(_step("a", ("t1",)), _step("b"))
    assert F.notice_block(s, 0, "stopped")
    assert "没有做成" in F.notice_block(s, 0, "stopped")
    assert "如实" in F.notice_block(s, 0, "stopped")
    assert F.notice_block(s, 0, "skipped")
    # 正常走完 / 原地不动 ⇒ 一个字都不追加（否则每轮都在 system 里堆废话）
    assert F.notice_block(s, 0, "") == ""
    assert F.notice_block(s, 0, "pending") == ""


def test_谓词优先于失败策略(monkeypatch):
    """🔴 不变式 6：作者显式写了失败分支就该生效，⛔ 别让 `on_fail` 把它吃掉。

    ⚠️ 这条用例**必须**用同一个 `outcomes` 同时喂两种实现才判得出来：先判 `verdict`
    的实现会走到 `on_fail`（`stopped`），谓词优先的实现走到分支目标（`c`）。
    """
    s = _spec(_step("a", ("t1",),
                    next_if=(F.Predicate(F.PRED_TOOL_FAILED, to="c", tool="t1"),)),
              _step("b"), _step("c"))
    assert F.advance(s, 0, {"t1": False}) == (2, "")     # 走分支，⛔ 不是 (3, "stopped")
    # 谓词没命中 ⇒ 才轮到失败策略
    assert F.advance(s, 0, {"t1": True}) == (1, "")


def test_谓词第一条命中者胜():
    """有序：第一条命中的决定去向，**⛔ 不是"最后一条"**（写出后者多半是手滑）。"""
    s = _spec(_step("a", ("t1",), next_if=(
        F.Predicate(F.PRED_TOOL_FAILED, to="c", tool="t1"),
        F.Predicate(F.PRED_TOOL_CALLED, to="b", tool="t1"),
        F.Predicate(F.PRED_ALWAYS, to="c"),
    )), _step("b"), _step("c"))
    assert F.advance(s, 0, {"t1": False}) == (2, "")   # 第一条命中 ⇒ c
    assert F.advance(s, 0, {"t1": True}) == (1, "")    # 第二条命中 ⇒ b（⛔ 不是 always 那条）
    assert F.advance(s, 0, {}) == (2, "")              # 前两条都不中 ⇒ 落到 always

    # `tool_called` 看的是"调过没有"（有 key），⛔ 不是"成了没有"
    called = _spec(_step("a", ("t1",), next_if=(
        F.Predicate(F.PRED_TOOL_CALLED, to="b", tool="t1"),)), _step("b"), _step("c"))
    assert F.advance(called, 0, {}) == (0, "")                 # 没调过 ⇒ 不命中
    assert F.advance(called, 0, {"t1": False}) == (1, "")      # 调过但没成 ⇒ 命中
    ok_only = _spec(_step("a", ("t1",), next_if=(
        F.Predicate(F.PRED_TOOL_OK, to="b", tool="t1"),)), _step("b"), _step("c"))
    # `tool_ok` 要真的成：没成 ⇒ 谓词不中 ⇒ 才轮到失败策略（`on_fail` 默认 stop）
    assert F.advance(ok_only, 0, {"t1": False}) == (3, "stopped")
    assert F.advance(ok_only, 0, {"t1": True}) == (1, "")

    # `always` 单用 = 无条件跳转（声明期允许，但要真生效）
    only = _spec(_step("a", next_if=(F.Predicate(F.PRED_ALWAYS, to="b"),)),
                 _step("b"))
    assert F.advance(only, 0, {}) == (1, "")


def test_分支跳过的步不进system():
    """🔴 不变式 7：只注入**目标**那一步 —— 按区间补 = 被跳过的指令照样下发。

    真品流程：第 1 步的工具没成 ⇒ 直接去第 3 步（跳过第 2 步）。
    按区间补的话 `messages[0]` 里会出现第 2 步的指令，模型于是先做第 2 步再做第 3 步：
    分支等于没生效，而 `step` 与 `injected` **两处都是对的**（没有任何红灯）。
    """
    msgs, flow = _msgs(), _flow()
    L._drive_flow(flow, msgs, [_done("schema_describe", ok=False)], TOOLS)
    assert flow["step"] == 2                    # 0 = inspect → 2 = review
    assert flow["injected"] == [0, 2]           # ⛔ 不是 [0, 1, 2]
    assert "第 3 步" in msgs[0].content
    assert "第 2 步" not in msgs[0].content     # 🔴 被跳过那步一个字都不许进 system
    assert "sql_query" not in msgs[0].content


def test_失败停住时注入一句话且只注入一次():
    """真品流程：第 2 步（取数）没成 ⇒ 停住 + 给模型一句话。"""
    msgs, flow = _msgs(), _flow(step=1, injected=(0, 1))
    L._drive_flow(flow, msgs, [_done("sql_query", ok=False)], TOOLS)
    assert flow["step"] == 3                    # = len(spec.steps)，流程到此为止
    assert "流程到此为止" in msgs[0].content
    # 重放同一轮（`_Paused` 恢复）⇒ 起点已经是"注定"的下标 ⇒ 算不出原因 ⇒ 不重复追加
    first = msgs[0].content
    L._drive_flow(flow, msgs, [_done("sql_query", ok=False)], TOOLS)
    assert msgs[0].content == first
    assert flow["injected"] == [0, 1]


def test_目录把分支与失败策略如实交出去(monkeypatch):
    """读面少给一个字段 ⇒ 前端界面上那条流程看起来是"直线"（而它是分支的）。"""
    cat = F.catalog({"flow_id": FLOW_ID}, TOOLS, ALL_ON, BUDGET)
    step0 = cat["items"][0]["steps"][0]
    assert step0["on_fail"] == F.ON_FAIL_STOP
    assert step0["next_if"] == [{"kind": F.PRED_TOOL_FAILED, "tool": "schema_describe",
                                 "to": "review"}]
    # 没有谓词的步如实给空表（⛔ 不是缺键 —— 前端会 `Object.keys` 一个 undefined）
    assert cat["items"][0]["steps"][1]["next_if"] == []


def _patch_step(base, idx: int, **kw):
    """只改**第 idx 步**的字段，其余步骤原样保留。

    🔴 **必须保留其余步骤**（这条踩过一次）：早先写成 `steps=(改过的那一步,)`，
    于是 `inspect` 的 `next_if` 指向的 `review` **不存在** ⇒ 每一条都先撞上
    「分支目标不存在」而抛出 ⇒ 想测的那条判据（`on_fail` 取值域、谓词 kind、回跳…）
    **一次都没被走到**，装置只报"变异后仍然全绿"。遮住它的正是**隔壁那条**判据。
    """
    steps = list(base.steps)
    steps[idx] = dataclasses.replace(steps[idx], **kw)
    return dataclasses.replace(base, steps=tuple(steps))


def test_声明期自检拦下新加的四类写错(monkeypatch):
    """`on_fail` 取值域 / 谓词 kind / `to` 不存在 / 回跳 —— **全是静态错，别留给运行期**。

    🔴 最贵的是「`to` 写错一个字母」：运行期 `advance` 找不到目标 ⇒ 兜底按顺序下一步，
    而作者以为自己写了分支 —— 走的路是错的，`step` 与 `injected` 却都是对的。

    🔴 **每条都按消息断言，⛔ 不是光 `pytest.raises(ValueError)`**：不指定消息的话，
    隔壁那条判据会替它抛（"`to` 不存在"那条拆掉后，`step_ids.index()` 自己抛 `ValueError`，
    消息是 `'no_such_step' is not in list`）⇒ 用例照样绿，而**要测的那条一次都没走到**
    —— 装置会报"变异后仍然全绿"，看着像用例不够，其实是**判据互相遮罩**。
    """
    base = F.FLOWS[FLOW_ID]
    bad_ones = {
        # on_fail 打错一个字母 ⇒ 永远等于 stop（"跳过"这一档静默失效）
        "bad_onfail": (_patch_step(base, 0, on_fail="continue"), "on_fail"),
        # 谓词 kind 不认识 ⇒ `_pred_hit` 恒 False ⇒ 那条分支静默失效
        "bad_kind": (_patch_step(
            base, 0, next_if=(F.Predicate("if_result_looks_odd", to="review"),)), "kind"),
        # `to` 指到不存在的步 ⇒ 静默回落到顺序下一步
        "bad_to": (_patch_step(
            base, 0, next_if=(F.Predicate(F.PRED_ALWAYS, to="no_such_step"),)), "不存在的步骤"),
        # 回跳 ⇒ 同一段指令反复注入，而 system 不回滚（提示词无界增长 + 绕圈）
        "back": (_patch_step(base, 1, next_if=(F.Predicate(F.PRED_ALWAYS, to="inspect"),)),
                 "回跳"),
        # always 带工具名 / 非 always 不带工具名 —— 两种都是写错了意图
        "always_tool": (_patch_step(
            base, 0, next_if=(F.Predicate(F.PRED_ALWAYS, to="review",
                                          tool="schema_describe"),)), "always"),
        "no_tool": (_patch_step(
            base, 0, next_if=(F.Predicate(F.PRED_TOOL_FAILED, to="review"),)), "没有工具名"),
    }
    for fid, (spec, msg) in bad_ones.items():
        monkeypatch.setitem(F.FLOWS, fid, dataclasses.replace(spec, id=fid))
        with pytest.raises(ValueError, match=msg):
            F._validate_registry()
        monkeypatch.delitem(F.FLOWS, fid)
    F._validate_registry()   # 收尾：真品那张表仍然过得去


# ═══════════════════════════════════════════════════════════
# S2 · 技能层公共面（`skills/spec.py`）
# ═══════════════════════════════════════════════════════════

def test_流程的驱动模式是staged且来源是内置():
    """🔴 两条 staged 会**抢同一轮**（互斥单选），prompt 可叠加 ——
    这个字段是两种模式的**唯一**分叉点，S3 的 L2 按它分流。
    """
    from octoever.agent.skills import spec

    # 🔴 **非空断言是反假绿的**：`FLOWS` 一空，下面那个 for 就**空转**、整条用例恒绿 ——
    #    而出厂注册表 2026-10-05 起**确实为空**（`docs/archive/agent-skills-removal-plan.md` §0.5），
    #    样本靠 `_skill_samples` 装回来 ⇒ 少了这一行，这条判据随时会悄悄失效。
    assert F.FLOWS, "样本没装上 ⇒ 下面的循环会空转而全绿"
    for f in F.FLOWS.values():
        assert f.drive_mode == spec.DRIVE_STAGED, f"{f.id} 没声明 drive_mode"
        assert f.source == spec.SOURCE_PLATFORM, f"{f.id} 的 source 不是内置来源"
        assert spec.drive_mode_of(f) == spec.DRIVE_STAGED


def test_流程的驱动模式是类属性而不是dataclass字段():
    """🔴 `Predicate` 是全仓**唯一**按位置构造的类型（`Predicate(kind, to=…, tool=…)`）——
    字段顺序一动就是静默错位。`FlowSpec` 同理：⛔ 别给这两个类属性补注解。
    """
    names = {f.name for f in dataclasses.fields(F.FlowSpec)}
    assert "drive_mode" not in names
    assert "source" not in names
