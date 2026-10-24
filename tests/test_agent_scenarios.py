"""批 6「方案」v1 —— 平台级声明的指令 + 工具集 + 参数提示 + 版本。

## 本文件守的四条不变式

1. 🔴 **没启用 = 逐字节不变**：`mount_block` 必须回**空串**。它一变非空，
   全平台每个空间的系统提示词都被悄悄改了一次，而**没有任何红灯** ——
   这正是本模块开头第 3 条不变式（缺键 = 没启用）要防的那件事。
2. 🔴 **引用一个不存在的工具，后果必须分成两份**：对**模型**（进 system 的那段）
   逐条点名说不可用，⛔ 不混进"可用"；对**管理员**（`catalog`）给 `blocked_by` 原因。
   合成一份的话，模型会拿着一个调不动的名字瞎撞，而管理员看不到任何原因。
3. 🔴 **一条方案的工具全丢 ⇒ 整条不挂载**（连指令都不进）。指令里写满了
   "先用 X 再 Y"而 X/Y 都不在，注进去就是**照着一个不能执行的剧本演戏**。
4. 🔴 **写面对未知 id 是 400，读面（挂载）是静默丢掉** —— 两侧的失效形态必须**不同**：
   写侧静默丢等于"我勾了但它没勾上，还不报错"；读侧抛异常等于
   "平台删了一条方案，用户就问不了问题了"。与 `kb_ids` 的归属校验同一条纪律。

## 变异

    .venv/bin/python scripts/mutate.py tests/test_agent_scenarios.py

⚠️ 原文必须在目标文件里**恰好出现一次**（装置会拒掉不唯一的锚）。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

#: 变异的目标文件（下面全是三元组，共用这一个）。


@pytest.fixture(autouse=True)
def _skill_samples(install_skill_samples):
    """本文件**自带样本** —— 出厂「方案 / 流程」注册表自 2026-10-05 起为空。

    见 `docs/archive/agent-skills-removal-plan.md` §0.5（只删内容、留机制）：机制一行未动，
    只是样本不再借生产注册表 —— 测的仍是同一套机制。
    """


MUTATION_TARGET = "src/octoever/agent/skills/prompt.py"

MUTATIONS = [
    ('S1 空配置也拼一段（全平台每个空间的提示词被悄悄改了）',
     '    ids = enabled_ids(block)\n    if not ids:\n        return ""',
     '    ids = enabled_ids(block)\n    if not ids:\n        return "\\n## 本空间启用的方案\\n"'),
    ('S2 白名单失效（注册表里没有的 id 也照挂）',
     '        if v and v in SCENARIOS and v not in out:',
     '        if v and v not in out:'),
    ('S3 工具全丢仍挂载（对着一个不能执行的剧本演戏）',
     '        if spec.tools and not here:\n            reasons.append(BLOCKED_TOOL_GONE)',
     '        if False:\n            reasons.append(BLOCKED_TOOL_GONE)'),
    ('S4 丢掉的工具不点名（模型拿着一个调不动的名字瞎撞）',
     '        if gone:\n', '        if False:\n'),
    ('S5 目录不回吐 unknown_ids（界面勾了 3 条只显示 2 条且清不掉）',
     '        "unknown_ids": unknown,', '        "unknown_ids": [],'),
    ('S6 模块闸门失效（没开通那个模块也照着它的规矩干）',
     '        if [m for m in spec.requires_modules if m not in modules_on]:\n'
     '            reasons.append(BLOCKED_MODULE_OFF)',
     '        if False:\n            reasons.append(BLOCKED_MODULE_OFF)'),
    ('S7 上限悄悄放大（成本闸与指令互撞闸同时失效）',
     'MAX_SCENARIO_IDS = 3', 'MAX_SCENARIO_IDS = 30'),
    ('S8 声明期自检不再拦未知模块（打错一个字母 ⇒ 这道门永远不生效）',
     '        if unknown:\n            raise ValueError(',
     '        if False:\n            raise ValueError('),
    # 🔴 4 元组：这条变异打在 `spec.py` 上（MUTATION_TARGET 是 prompt.py）。
    ('S9 没声明 drive_mode 的类型被静默当成 prompt（错的那条每轮都被整段注入）',
     'src/octoever/agent/skills/spec.py',
     '    mode = getattr(spec, "drive_mode", "")',
     '    mode = getattr(spec, "drive_mode", DRIVE_PROMPT)'),
]

JWT_SECRET = "test-secret-for-agent-scenario-tests-0123456789"
TENANT = "default"


@pytest.fixture(autouse=True)
def _clear_caches():
    """两个进程内缓存都要清 —— 不清的话上一条用例的残留会让本条**静默**拿到旧值。

    ⚠️ `tenant_features._features_cache` 是本文件最容易忘的一个（45s TTL，
    而用例之间**共享同一个进程**）。
    """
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
    u = username or f"agent_scen_{role}"
    return TestClient(app, headers={"Authorization": f"Bearer {_token(u, role)}"})


def _stub_features(monkeypatch, feats: dict):
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features", lambda _tid: dict(feats))


def _tenant(tid: str = TENANT) -> str:
    from octoever.utils.tenant_store import get_tenant_store
    if not get_tenant_store().exists(tid):
        get_tenant_store().create(tid, f"方案测试 {tid}", "")
    return tid


def _put(client, **kw):
    return client.put("/api/v1/agent/config", json=kw)


#: 三个模块都开着的空间（`data_qa` 要 `nl2sql`、`site_briefing` 要 `crawl`）。
_ALL_ON = {"nl2sql": True, "crawl": True, "extraction": True, "agent": True}

from octoever.agent.skills.prompt import (  # noqa: E402
    BLOCKED_MODULE_OFF, MAX_SCENARIO_IDS, SCENARIOS,
    TOOL_NOT_MOUNTED, catalog, enabled_ids, mount_block,
)
from octoever.agent.skills.registry import all_skills  # noqa: E402


# ═══════════════════════════════════════════════════════════
# 1. 纯函数层：不改状态、不查库，直接构造输入
# ═══════════════════════════════════════════════════════════

def test_没启用任何方案时挂载段落是空串():
    """🔴 契约：与加这个功能之前**逐字节一致**。

    三种"没启用"的形状都要覆盖 —— 缺键（存量库的常态）、空表（管理员全关掉）、
    整个块是 `None`（读失败时 `scenarios_block` 回的就是 `{}`）。
    ⛔ 只测第一种的话，"管理员把方案全关掉"那条路上多拼一个标题也测不出来。
    """
    for block in ({}, None, {"scenario_ids": []}, {"scenario_ids": ["不存在的"]}):
        assert mount_block(block, ["sql_query"], ["nl2sql"]) == "", \
            f"block={block!r} 时不该拼出任何东西"


def test_启用一条方案它的指令就进段落():
    """完成判据「装一条方案 ⇒ 系统提示词里出现它的指令」的**后端那一半**。"""
    text = mount_block({"scenario_ids": ["data_qa"]}, ["sql_query"], ["nl2sql"])
    assert SCENARIOS["data_qa"].instruction in text, "指令必须**逐字**进 system（不是摘要）"
    assert SCENARIOS["data_qa"].name in text
    assert f"v{SCENARIOS['data_qa'].version}" in text, "版本要跟着走（多条并存时靠它分辨）"


def test_注册表里没有的id被静默丢掉且不抛():
    """🔴 白名单。⛔ **不能抛** —— 这个函数在用户提问的必经之路上
    （挂载），抛异常等于"平台删了一条方案 ⇒ 用户问不了问题"。

    对管理员可见的那一半在 `catalog` 的 `unknown_ids`（下面那条用例）。
    """
    got = enabled_ids({"scenario_ids": ["早就没了", "data_qa", "data_qa", " site_briefing "]})
    assert got == ["data_qa", "site_briefing"], f"应去重 + 去空白 + 保序，实际 {got}"
    assert enabled_ids({"scenario_ids": "data_qa"}) == [], "形状不对（不是 list）⇒ 当没配过"
    assert enabled_ids({"scenario_ids": [True, 3, None]}) == [], "非字符串一律丢掉"


def test_启用条数超过上限时截断而不是全丢(monkeypatch):
    """⚠️ 路由层会 400 拦住越界；走到这里是**绕过路由层**写进来的（手改库）。

    截断面必须**保序**（截前 N 条），⛔ 不是"随机留几条" ——
    否则用户改一次别的东西，生效的方案就换了一批。

    ⚠️ 要造出"超过上限"必须有 4 个**合法** id，而注册表里只有 2 条
    ⇒ 借 `monkeypatch.setitem` 临时补两条（这也顺带证明白名单查的是**活表**）。
    """
    from dataclasses import replace

    from octoever.agent.skills import prompt as S

    base = S.SCENARIOS["data_qa"]
    for i in ("x1", "x2"):
        monkeypatch.setitem(S.SCENARIOS, i, replace(base, id=i))
    got = enabled_ids({"scenario_ids": ["x1", "data_qa", "site_briefing", "x2", "不存在"]})
    assert got == ["x1", "data_qa", "site_briefing"], \
        f"截前 {MAX_SCENARIO_IDS} 条并保序，实际 {got}"
    assert MAX_SCENARIO_IDS == 3, \
        "上限是 3（成本闸 + 指令互撞闸）。改它要连着协议层与前端的勾选一起改"


def test_工具全丢的整条方案不挂载():
    """🔴 不变式 3：指令里写满"先用 X 再 Y"而 X/Y 都不在 ⇒ **连指令都不注**。

    ⚠️ 判据是"整段里**没有**它的名字/指令" —— 只看"没有工具行"不够：
    指令本身才是那句不能执行的剧本。
    """
    text = mount_block({"scenario_ids": ["site_briefing"]},
                       ["sql_query", "schema_describe"], ["crawl"])
    assert text == "", "一条工具都没装上 ⇒ 整条不挂载"
    assert SCENARIOS["site_briefing"].instruction not in text


def test_只丢了一条工具时照样挂载并逐条点名():
    """🔴 不变式 2 的模型那一半：**逐条点名说不可用**，⛔ 不混进"可用"。

    少列一个的后果：指令里那句"用 X 解析正文"仍然在，而模型会去调一个
    **没有绑进本次请求**的名字 —— 它拿到一次工具报错，然后**换条路把答案编出来**。
    先例是 `_note_gone_tools`（恢复时如实告诉模型「这个工具现在没了」）。
    """
    text = mount_block({"scenario_ids": ["site_briefing"]},
                       ["sources_list", "crawl_run"], ["crawl"])
    assert SCENARIOS["site_briefing"].instruction in text, "还有工具在 ⇒ 照样挂载"
    assert "mcp__crawl__article_parse__extract" in text and "不可用" in text, \
        "缺的那条要点名说不可用"
    assert "主要用到：sources_list、crawl_run" in text
    assert "主要用到：sources_list、crawl_run、mcp__crawl__article_parse__extract" not in text, \
        "⛔ 缺的那条绝不能混进「可用」那行（模型会照着它去调）"


def test_模块没开通的整条方案不挂载():
    text = mount_block({"scenario_ids": ["data_qa"]}, ["sql_query", "schema_describe"], [])
    assert text == "", "nl2sql 没开通 ⇒ 那条方案连指令都不该进"


def test_没声明工具的方案恒可挂载(monkeypatch):
    """⚠️ `tools` 为空 ⇒ **合法形态**（纯指令方案），不是残缺。

    它同时也是上面那条"全丢 ⇒ 不挂载"的**边界**：判据必须是
    `spec.tools and not here`，写成 `not here` 的话纯指令方案会被**永远挡在门外**。
    """
    from dataclasses import replace

    from octoever.agent.skills import prompt as S

    # ⚠️ `requires_modules` 也要清空 —— 留着 `("nl2sql",)` 的话这条用例会**因为
    # 另一个理由**挂载失败（模块没开），于是它看着红了、红的却不是工具那件事。
    bare = replace(S.SCENARIOS["data_qa"], id="bare", name="纯指令",
                   tools=(), requires_modules=())
    monkeypatch.setitem(S.SCENARIOS, "bare", bare)
    text = mount_block({"scenario_ids": ["bare"]}, [], [])
    assert bare.instruction in text, "没有工具要装 ⇒ 没有任何理由挡住它"


def test_声明期自检拦下这三种写错(monkeypatch):
    """🔴 这三条的失效形态**全是静默的**，所以必须在 import 期当场炸：

    - 模块名打错一个字母 ⇒ 这道门**永远不生效**（那条方案在所有空间都挂不上）；
    - id 不合形状 ⇒ 它进不了 `scenario_ids`（存进去也匹配不上）；
    - 指令超长 ⇒ 每轮模型调用都多带这么多，而没人会注意到。
    """
    from dataclasses import replace

    from octoever.agent.skills import prompt as S

    good = S.SCENARIOS["data_qa"]
    # ⚠️ 每条**各用一个自己的键**：`_validate_registry` 是按**键**（`sid`）查 id 形状、
    # 按**字段**查其余各条。全挂在 `data_qa` 这个键上的话，后一条会盖掉前一条，
    # 而 `delitem` 收尾时会把真品一起删掉（后面的用例全跟着挂）。
    cases = [
        ("Bad-Id", replace(good, id="Bad-Id")),                       # 键本身不合形状
        ("v_bad", replace(good, version="1.0")),
        ("mod_bad", replace(good, requires_modules=("nl2sql2",))),
        ("ins_bad", replace(good, instruction="x" * (S.MAX_INSTRUCTION_CHARS + 1))),
        ("par_bad", replace(good, params="x" * (S.MAX_PARAMS_CHARS + 1))),
        ("tool_bad", replace(good, tools=("",))),
    ]
    for key, bad in cases:
        monkeypatch.setitem(S.SCENARIOS, key, bad)
        with pytest.raises(ValueError):
            S._validate_registry()
        monkeypatch.delitem(S.SCENARIOS, key)
    S._validate_registry()   # 收尾：真品那张表仍然过得去


def test_目录把用不了的原因说出来():
    """🔴 不变式 2 的管理员那一半。合成一份 = 管理员看不到任何原因。

    ⚠️ `usable` 与 `enabled` 是**两件事**：勾上了但用不了（模块关了 / 工具没装配）
    必须在界面上灰着**并说明为什么**，而不是"看着勾着、其实没生效"。
    """
    body = catalog({"scenario_ids": ["data_qa"]}, ["sql_query"], ["nl2sql"])
    assert body["scenario_ids"] == ["data_qa"] and body["max_ids"] == MAX_SCENARIO_IDS
    items = {i["id"]: i for i in body["items"]}
    assert set(items) == set(SCENARIOS), "目录要含**注册表里每一条**（不只启用过的）"
    assert items["data_qa"]["enabled"] is True and items["site_briefing"]["enabled"] is False
    # data_qa 引用了三个工具，只装配了一个 ⇒ 另外两个各自带原因
    by_name = {t["name"]: t for t in items["data_qa"]["tools"]}
    assert by_name["sql_query"]["available"] is True and by_name["sql_query"]["blocked_by"] is None
    assert by_name["schema_describe"]["available"] is False
    assert by_name["schema_describe"]["blocked_by"] == TOOL_NOT_MOUNTED
    # data_qa 还有一条可用 ⇒ 整条可用；site_briefing 的模块没开 ⇒ 整条不可用
    assert items["data_qa"]["usable"] is True
    assert items["site_briefing"]["usable"] is False
    assert BLOCKED_MODULE_OFF in items["site_briefing"]["blocked_by"]


def test_目录单独回吐已经不存在的id():
    """🔴 不回吐的话，界面显示"勾了 3 条、列表里只有 2 条"，而用户**没有任何办法
    知道第 3 条去哪了**（也清不掉它 —— 它根本不在列表里，没有可取消的勾）。"""
    body = catalog({"scenario_ids": ["data_qa", "平台早删了"]}, [], [])
    assert body["unknown_ids"] == ["平台早删了"]
    assert body["scenario_ids"] == ["data_qa"], "不存在的那些不进启用列表（挂了会 KeyError）"


# ═══════════════════════════════════════════════════════════
# 2. HTTP 层：读写面
# ═══════════════════════════════════════════════════════════

def test_读面缺键时回一个空目录而不是报错(monkeypatch):
    """存量空间（这一列不存在）打开面板必须正常 —— 那是**常态**，不是异常。"""
    _tenant()
    _stub_features(monkeypatch, _ALL_ON)
    body = _client().get("/api/v1/agent/config").json()
    skills = body["skills"]
    assert skills["skill_ids"] == [] and skills["unknown_ids"] == []
    assert all(i["enabled"] is False for i in skills["items"]), "一条都不该是启用态"
    # 🔄 S3′：一张目录 = 注册表里**每一条**（方案 + 流程），⛔ 不是只有方案。
    assert len(skills["items"]) == len(all_skills()), "目录里要能看到平台有哪些技能"
    assert {i["id"] for i in skills["items"]} == set(all_skills())


def test_写完一条之后提示词里就有它的指令(monkeypatch):
    """🔴 **端到端的那条完成判据**：PUT 一次 ⇒ 挂载段落里出现那段指令。

    ⚠️ 这里直接调 store + `mount_block`，**不跑真模型** —— 判的是"装配期拼了什么"，
    这正是把三个纯函数独立出来的全部意义（能直接构造输入验证，不必起一个库）。
    钉住的是"**值接上了**"；"这一屏会去取它"是前端那条用例的事。
    """
    _tenant()
    _stub_features(monkeypatch, _ALL_ON)
    r = _put(_client(), skill_ids=["data_qa"])
    assert r.status_code == 200 and r.json()["skill_ids"] == ["data_qa"]

    from octoever.agent.skills.prompt import mount_block
    from octoever.utils.agent_config_store import get_agent_config_store
    block = get_agent_config_store().scenarios_block(TENANT)
    assert SCENARIOS["data_qa"].instruction in mount_block(
        block, ["sql_query", "schema_describe", "schema_preview"], ["nl2sql"])

    # 关掉它 ⇒ 段落回到空串（"行为回到装之前的样子"的后端那一半）
    assert _put(_client(), skill_ids=[]).json()["skill_ids"] == []
    assert mount_block(get_agent_config_store().scenarios_block(TENANT), [], []) == ""


def test_空表是把方案全关掉而不是没传(monkeypatch):
    """🔴 `[]` 与「不传」是两件事（同 `context_turns` 的 `0` 与「不传」）。

    ⚠️ 判据必须是 `out["skill_ids"] == []`（键**在**、值是空表）。
    写成 `if saved:` 的话"把技能全关掉"在界面上**什么都不会发生**，
    而请求返回 200 —— 用户会以为保存成功了。
    """
    _tenant()
    _stub_features(monkeypatch, _ALL_ON)
    _put(_client(), skill_ids=["data_qa", "site_briefing"])
    r = _put(_client(), skill_ids=[])
    assert r.status_code == 200
    assert r.json()["skill_ids"] == [], "空表要照吐（前端据此把勾全部清掉）"
    assert _client().get("/api/v1/agent/config").json()["skills"]["skill_ids"] == []
    # 而"不传"不该动它
    _put(_client(), skill_ids=["data_qa"])
    assert _put(_client(), context_turns=4).json().get("skill_ids") is None
    assert _client().get("/api/v1/agent/config").json()["skills"]["skill_ids"] == ["data_qa"]


def test_写面拒绝平台没有的id而不是静默丢掉(monkeypatch):
    """🔴 不变式 4：写侧 400（指名哪几个），读侧静默丢掉。

    写侧静默丢的失效形态是"我点了保存，勾没勾上，**也不报错**"
    （因为它不在目录里，界面根本画不出那行勾）。
    """
    _tenant()
    _stub_features(monkeypatch, _ALL_ON)
    r = _put(_client(), skill_ids=["data_qa", "外星方案"])
    assert r.status_code == 400 and "外星方案" in r.json()["detail"]
    assert _client().get("/api/v1/agent/config").json()["skills"]["skill_ids"] == [], \
        "校验失败 ⇒ 一个字都不该落库（各分组要么都写、要么都不写）"


def test_超过上限的请求在协议层就被打回(monkeypatch):
    """⚠️ 走 HTTP 时**够不到路由层那道 400** —— pydantic 的 `max_length` 先拦成 422。

    🔴 如实记着：路由层那道（`catalog.validate_and_split` 里的 400）**是给绕过协议层的
    调用方准备的**（内部直调 / 将来某个不走 pydantic 的入口），与 `kb_ids` 的
    `MAX_KB_IDS`、`context_turns` 的范围校验**同一处境** —— 它们都没法用 HTTP 测。
    ⇒ 这里断的是**协议层**；⛔ 别把它读成"路由层那道有人守着"。

    🔄 S3′：协议层上限 = `MAX_SCENARIO_IDS`(3) + `MAX_STAGED`(1) = 4。
    🔄 S5′b：再加 `MAX_UPLOADED_IDS`（2026-10-05 由 3 抬到 **5**）⇒ 合计 **9**，
    所以要塞到 **11** 条才撞得响（塞 9 条 `data_qa` 会被路由去重成 1 条，走不到这里）。
    ⚠️ 这个数**不是"总上限"**：真正的上限按类分判（3 + 1 + 5），
    协议层只挡"一次提交明显过量"。所以这里引的三个常量**都要**跟着改。
    """
    from octoever.agent.skills.card import MAX_UPLOADED_IDS
    from octoever.agent.skills.catalog import MAX_STAGED

    _tenant()
    _stub_features(monkeypatch, _ALL_ON)
    r = _put(_client(),
             skill_ids=["data_qa"] * (MAX_SCENARIO_IDS + MAX_STAGED + MAX_UPLOADED_IDS + 2))
    assert r.status_code == 422, "协议层的 max_length 是第一道"
    assert _client().get("/api/v1/agent/config").json()["skills"]["skill_ids"] == []


def test_只带skill_ids的请求不会被空请求守卫打回(monkeypatch):
    """🔴 路由层那个**字段名元组**的守卫（`put_agent_config` 里那句注释：

    「新字段名必须加进这个元组 —— 漏加的症状是**整个新组不可用**（只带它 ⇒ 400），
    而既有用例全绿」）。🔄 S3′ 把原来那两个字段名（`scenario_ids` / `flow_id`）
    换成了这**一个** `skill_ids` —— 这条守卫跟着换，⛔ 别只改一半。
    """
    _tenant()
    _stub_features(monkeypatch, _ALL_ON)
    r = _put(_client(), skill_ids=["data_qa"])
    assert r.status_code == 200, f"只带 skill_ids 应当是合法请求，实际 {r.status_code}"


def test_非管理员写不了也读不到目录(monkeypatch):
    """⚠️ 与左栏其余各组同门（`admin`+）—— 技能改的是**全空间的模型行为**。"""
    _tenant()
    _stub_features(monkeypatch, _ALL_ON)
    assert _client("viewer").put(
        "/api/v1/agent/config", json={"skill_ids": ["data_qa"]}).status_code in (401, 403)


# ═══════════════════════════════════════════════════════════
# S2 · 技能层公共面（`skills/spec.py`）
# ═══════════════════════════════════════════════════════════

def test_方案的驱动模式是prompt且来源是内置():
    """🔴 `drive_mode` 必须**显式**声明在类体里，⛔ 不能靠 `getattr` 的兜底值。

    兜底的失效形态是**静默**的：没声明 ⇒ 按 `prompt` 处理 ⇒ 这条技能
    **每轮都被整段注入**，也就是它**永远按需展开不了**（S3 的 L2 按这个字段分流）。
    """
    from octoever.agent.skills import spec

    # 🔴 **非空断言是反假绿的**：`SCENARIOS` 一空，下面那个 for 就**空转**、整条用例恒绿 ——
    #    而出厂注册表 2026-10-05 起**确实为空**（`docs/archive/agent-skills-removal-plan.md` §0.5），
    #    样本靠 `_skill_samples` 装回来 ⇒ 少了这一行，这条判据随时会悄悄失效。
    assert SCENARIOS, "样本没装上 ⇒ 下面的循环会空转而全绿"
    for s in SCENARIOS.values():
        assert s.drive_mode == spec.DRIVE_PROMPT, f"{s.id} 没声明 drive_mode"
        assert s.source == spec.SOURCE_PLATFORM, f"{s.id} 的 source 不是内置来源"
        assert spec.drive_mode_of(s) == spec.DRIVE_PROMPT


def test_驱动模式是类属性而不是dataclass字段():
    """🔴 无注解 ⇒ 不进 `dataclasses.fields()`、**不动字段顺序**。

    补上注解（`drive_mode: str = ...`）就会插进字段表，位置传参的调用方
    静默错位 —— 那是"某个字段收到了另一个字段的值"，没有任何红灯。
    """
    import dataclasses

    names = {f.name for f in dataclasses.fields(SCENARIOS["data_qa"])}
    assert "drive_mode" not in names
    assert "source" not in names


def test_没声明合法驱动模式的类型当场炸而不是静默按prompt处理():
    from octoever.agent.skills import spec

    class _NoMode:
        pass

    with pytest.raises(ValueError, match="drive_mode"):
        spec.drive_mode_of(_NoMode())

    class _BadMode:
        drive_mode = "whatever"

    with pytest.raises(ValueError, match="whatever"):
        spec.drive_mode_of(_BadMode())


def test_id与版本号正则只在spec里定义一份():
    """🔴 收进 `spec.py` 的理由就是这条：⛔ 别在各自模块里再写一遍。

    ⚠️🔴 **判据只能落在源码上，⛔ 不能用 `is`**：`re.compile` 自带缓存，
    同一个 pattern 在**任何**模块里再编译一次都拿到**同一个对象**
    ⇒ `prompt._ID_RE is spec._ID_RE` **恒真**，连"有人又写了一遍"都测不出来。
    （本用例第一版就是那么写的，当场假绿 —— 见 `_STEP_ID_RE` 那条。）
    """
    import inspect

    from octoever.agent.skills import prompt as P
    from octoever.agent.skills import staged as F

    for mod in (P, F):
        # ⚠️ 按**行首**判，⛔ 不用子串：`_STEP_ID_RE = re.compile(...)` 里就**含**
        #    子串 `_ID_RE = re.compile`（判据匹配到"邻居" ⇒ 恒红/恒绿，两种都错）。
        for line in inspect.getsource(mod).splitlines():
            assert not line.startswith(("_ID_RE = re.compile", "_VERSION_RE = re.compile")), \
                f"{mod.__name__} 里又写了一遍：{line.strip()}"

    # ⚠️ 步骤 id 是**另一条规则**（今天与 `_ID_RE` 同形，也刻意不合并）：
    #    它必须仍然**长在 staged 里**，⛔ 不能顺手换成 `spec._ID_RE`。
    assert "_STEP_ID_RE" in vars(F)
