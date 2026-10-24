"""`scenario_ids` **归因列** —— 这一轮**模型实际看见**了哪几条「方案」。

## 为什么这一列必须有

`scenario_ids` 在此之前只活在**租户配置**里，而那是**读时解析**的（`loop.py` 每轮现读）。
⇒ 管理员改一次勾选，**所有历史任务都会被按新配置解释** —— 等于给过去编一个归因。
没有这一列，「这条方案到底好不好用」是**答不出来**的：不是评估口径没写，
而是**分组的键不存在**（统计面只给得出全平台平均）。

## 本文件守的四条

1. 🔴 **记的是「挂上了哪几条」，⛔ 不是「管理员勾了哪几条」** —— 被模块开关、
   或"它引用的工具一个都没装配"整条挡掉的方案，指令**一个字都没进提示词**。
   拿意图去归因，会把"它**根本没生效**"记成"它生效了但没用"，
   而这两者的处置方向**相反**（一个去查装配，一个去改指令）。
2. 🔴 **三态**：`NULL`（未知）≠ `[]`（知道、且一条都没挂上）。读配置那一步炸了 ⇒ `NULL`，
   ⛔ 不许退化成 `[]` —— 那等于把一次读配置失败**记成**"这一轮没装方案"。
3. 🔴 **恢复时从快照接过原值、⛔ 不重读配置**：管理员在暂停期间改了勾选，
   重读会把「当时挂的是 A」记成「现在启用了 B」，而且**没有任何红灯**。
4. **老快照没有这个键 = 正常**（未知），⛔ 不是损坏 —— 与 `rounds` 同一条尺子。

落库与三态的透传在 `tests/test_agent_conversation_store.py`；
三腿同构（模型 / `ensure_*` / 迁移）由
`tests/test_alembic_agent_tasks_migration.py::test_both_legs_produce_the_same_schema` 钉住
（它升到 `head`，所以这条迁移一落地就在它的覆盖里）。

⚠️ 本文件**全程跑真装配**（`_scenario_mount` → `mount_block` / `mounted_marks`），
只把**最外层的数据源**（配置 store 与模块开关）换成假的 —— ⛔ 不要图省事去 patch
`L._scenario_mount` 自己：那样"段落里写了 A、记下来的是 B"这种分歧**测不出来**，
而它正是这一列最不能有的错。
"""

from __future__ import annotations

import asyncio

import pytest

import octoever.agent.loop as L
from tests.test_agent_pause import Tools, _calls, _ctx, _run, _say, _ScriptedLLM
from tests.test_agent_pause import env as _env_fixture
from tests.test_agent_pause import signal as _signal_fixture

# 🔴 别名 import + 模块级别名赋值（与 `test_agent_rounds.py` 同一处理）：
# 用例把 `env` / `signal` 写成形参，直接 `from … import env` 会被 ruff 的 F811
# 判成"形参遮蔽同名 import"，而新文件要过 `scripts/lint-diff.sh` 的增量闸。
env = _env_fixture
signal = _signal_fixture

#: `data_qa` 这条方案：引用的工具是 `sql_query`、要求的模块是 `nl2sql`
#: （取值直接取自注册表，别在这里手抄一份 —— 抄的那份会随注册表漂）。


@pytest.fixture(autouse=True)
def _skill_samples(install_skill_samples):
    """本文件**自带样本** —— 出厂「方案 / 流程」注册表自 2026-10-05 起为空。

    见 `docs/archive/agent-skills-removal-plan.md` §0.5（只删内容、留机制）：机制一行未动，
    只是样本不再借生产注册表 —— 测的仍是同一套机制。
    """


_QA = "data_qa"


class _Store:
    """`agent_config_store` 的最小替身：循环层只碰 `scenarios_block` 这一个方法。

    ⚠️ 刻意不回 `{}` 之类的"兜底值" —— 真 store 的 fail-open 是它自己的事，
    本文件要的是"配置里到底写着什么"这个**确定**输入。
    """

    def __init__(self, ids: list[str]):
        self.ids = list(ids)
        self.calls = 0

    def scenarios_block(self, _tenant_id: str) -> dict:
        self.calls += 1
        return {"scenario_ids": list(self.ids)}

    def uploaded_block(self, _tenant_id: str) -> dict:
        """🆕 S5′b：归因列现在**两段合并**（方案 + 上传名片）⇒ 循环层也会读这一块。

        ⚠️ 本文件不测上传那批（那是 `test_agent_skill_card.py` 的事），
        这里回"一条都没勾"就够 —— 但**必须回这个方法**：缺了它
        `_skill_card_mount` 撞 `AttributeError` ⇒ 整列变 `None`（未知），
        而那会让本文件**每一条**用例都以"归因变未知"的方式红 ——
        看起来像归因坏了，实际是替身不全（一次假红）。
        """
        return {}


def _patch_config(monkeypatch, ids: list[str], modules: dict | None = None) -> _Store:
    """把「配置面」换掉；返回那个替身（恢复用例要靠 `calls` 证明**没被读**）。"""
    store = _Store(ids)
    monkeypatch.setattr("octoever.utils.agent_config_store.get_agent_config_store",
                        lambda: store)
    monkeypatch.setattr("octoever.utils.tenant_features.get_features",
                        lambda _tid: dict(modules if modules is not None else {"nl2sql": True}))
    return store


# ═══════════════════════════════════════════════════════════
# 1. 记的是「挂上的」，不是「勾的」
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_挂上的方案被记进这一轮(env, monkeypatch):
    """挂得上 ⇒ 记下来（`["data_qa"]`）。

    变异：`_scenario_mount` 的第二个返回值改成 `[]`（只拼段落、不记账）⇒
    这一行的断言拿到 `[]` ⇒ 红。
    """
    _patch_config(monkeypatch, [_QA])
    t = Tools(_NoStore(), names=("sql_query",))
    out = await _run(env, _NoStore(), [_say("直接答。")], [t.spec("sql_query")])
    assert out["scenario_ids"] == [_QA]


@pytest.mark.asyncio
async def test_勾了但工具一个都没装配时记的是空表不是它(env, monkeypatch):
    """🔴 **本文件最值钱的一条**：`data_qa` 勾着，但本次工具集里没有 `sql_query`
    ⇒ `_resolve` 把**整条**挡掉（指令一个字都没进提示词）⇒ 记 `[]`。

    记成 `["data_qa"]` 的后果是**方向相反**的两个结论被压成一个：
    管理员会以为"这条方案试过了、没用"，而真相是它**根本没上场**（该去查装配）。

    变异：第二个返回值改成 `enabled_ids(block)`（记账改用**意图**）⇒
    这里拿到 `["data_qa"]` ⇒ 红。
    """
    _patch_config(monkeypatch, [_QA])
    out = await _run(env, _NoStore(), [_say("直接答。")], [])
    assert out["scenario_ids"] == [], "被挡掉的方案不该被记成'生效过'"


@pytest.mark.asyncio
async def test_模块关着时同样记不上(env, monkeypatch):
    """同一条判据的另一半：工具在、但 `nl2sql` 模块关着 ⇒ 整条挡掉。

    ⚠️ 它与上一条**不是重复**：`_resolve` 里那是两个独立的 `blocked_by` 分支
    （`BLOCKED_MODULE_OFF` / `BLOCKED_TOOL_GONE`），各挡一次才说明"记的是挂上的"
    这句话对两个分支都成立。
    """
    _patch_config(monkeypatch, [_QA], modules={"nl2sql": False})
    t = Tools(_NoStore(), names=("sql_query",))
    out = await _run(env, _NoStore(), [_say("直接答。")], [t.spec("sql_query")])
    assert out["scenario_ids"] == []


@pytest.mark.asyncio
async def test_一条都没启用时是空表不是未知(env, monkeypatch):
    """配置读到了、里面就是空的 ⇒ `[]`（**知道**且没有），⛔ 不是 `None`。

    这条与下一条一起把三态钉死：`[]` 与 `None` 在这里必须**分得开**。
    """
    _patch_config(monkeypatch, [])
    out = await _run(env, _NoStore(), [_say("直接答。")], [])
    assert out["scenario_ids"] == []


# ═══════════════════════════════════════════════════════════
# 2. 三态：`None` = 未知
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_读配置炸了记未知而不是空表(env, monkeypatch):
    """🔴 组装那一步抛异常 ⇒ `None`（未知），⛔ **不是** `[]`。

    这一档存进库是 `NULL`，读侧要把它**排除**在分组之外；写成 `[]` 就等于
    把一次读配置失败混进"没装方案"那一桶 —— 而那正是这一列要消灭的错结论
    （同 `max_iters = 0` 那条「未知 ≠ 零」）。

    变异：`except` 分支的返回值从 `"", None` 改成 `"", []` ⇒ 红。
    """
    def _boom(_tid):
        raise RuntimeError("开关表读不出来")

    monkeypatch.setattr("octoever.utils.agent_config_store.get_agent_config_store",
                        lambda: _Store([_QA]))
    monkeypatch.setattr("octoever.utils.tenant_features.get_features", _boom)
    out = await _run(env, _NoStore(), [_say("直接答。")], [])
    assert out["scenario_ids"] is None, "读不到配置 ≠ 这个空间没配方案"


# ═══════════════════════════════════════════════════════════
# 3. 恢复：接过快照里的原值，⛔ 不重读配置
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_暂停时写进快照(env, signal, monkeypatch):
    """暂停落断点 ⇒ `scenario_ids` **跟着快照走**（它是恢复路径上的唯一来源）。

    变异：`_snapshot_payload` 去掉这个键 ⇒ 下面直取 `store.ckpt["scenario_ids"]`
    ⇒ KeyError ⇒ 红。
    """
    _patch_config(monkeypatch, [_QA])
    t = Tools(_ResumeStore(), pause_after={"sql_query"}, names=("sql_query",))
    out = await _run(env, t.store, [_say("先查一下。") + _calls("sql_query")],
                     [t.spec("sql_query")])
    assert out["paused"] is True
    assert t.store.ckpt["scenario_ids"] == [_QA]


@pytest.mark.asyncio
async def test_恢复时用的是旧值而不是当前配置(env, signal, monkeypatch):
    """🔴 **本文件的第二条命门**：暂停期间管理员把方案关了（配置换成 `[]`），
    恢复出来的那一轮**仍然记 `["data_qa"]`** —— 因为 system 整份来自快照，
    模型看见的**确实还是**那一段指令。

    重读配置的后果是**编造**：把「当时挂的是 A」记成「现在启用了 B」，
    而历史行看起来仍然精确 ⇒ 没有任何红灯。

    变异：恢复分支改成 `_scenario_mount(...)`（重读）⇒ 断言拿到 `[]` ⇒ 红；
    ⚠️ 同时用 `cfg.calls == 0` 钉住"一次都没读"。
    """
    _patch_config(monkeypatch, [_QA])          # 暂停**那一刻**：方案开着
    store = _ResumeStore()
    t = Tools(store, pause_after={"sql_query"}, names=("sql_query",))
    await _run(env, store, [_say("先查一下。") + _calls("sql_query")],
               [t.spec("sql_query")])
    assert store.ckpt["scenario_ids"] == [_QA]

    # 暂停期间：管理员把方案关了
    cfg = _patch_config(monkeypatch, [])
    store.req = ""                       # 见 `test_agent_rounds.py`：恢复前清控制面
    t2 = Tools(store, names=("sql_query",))
    env.install(_ScriptedLLM([_say("答案在这里。")]), [t2.spec("sql_query")])
    out = await asyncio.wait_for(
        L.run_agent("问题", _ctx(), store=store, task_id="t1",
                    resume_from=store.ckpt),
        timeout=5)

    assert out["paused"] is False
    assert out["scenario_ids"] == [_QA], "恢复时重读了配置 ⇒ 把过去归到了新勾选上"
    assert cfg.calls == 0, "恢复路径**不该**去碰配置（system 整份来自快照）"


@pytest.mark.asyncio
async def test_老快照没有这个键时记未知且照常恢复(env, signal, monkeypatch):
    """加这一列**之前**落的快照没有这个键 ⇒ 照常恢复，记 `None`（未知）。

    ⛔ 判 `SnapshotCorrupt` 是错的：这一列错了最坏只是归因少一行，
    而 fail-closed 会让用户**丢掉**一次本来能恢复的暂停（同 `rounds` 那条尺子）。
    ⛔ 退化成 `[]` 也是错的：那等于**编造**一个"这次没装方案"的事实。

    变异：恢复分支写成 `scenario_ids = resume_from["scenario_ids"]`（直取）⇒
    KeyError ⇒ 任务失败 ⇒ 红；写成 `or []` ⇒ 拿到 `[]` ⇒ 红。
    """
    store = _ResumeStore()
    t = Tools(store, pause_after={"sql_query"}, names=("sql_query",))
    await _run(env, store, [_say("先查一下。") + _calls("sql_query")],
               [t.spec("sql_query")])

    payload = dict(store.ckpt)
    payload.pop("scenario_ids")           # 模拟加这一列之前落的快照
    _patch_config(monkeypatch, [])
    store.req = ""
    t2 = Tools(store, names=("sql_query",))
    env.install(_ScriptedLLM([_say("答案在这里。")]), [t2.spec("sql_query")])
    out = await asyncio.wait_for(
        L.run_agent("问题", _ctx(), store=store, task_id="t1", resume_from=payload),
        timeout=5)

    assert out["paused"] is False
    assert out["answer"] == "答案在这里。"
    assert out["scenario_ids"] is None


@pytest.mark.asyncio
async def test_快照里的形状不对时记未知而不是让恢复失败(env, signal, monkeypatch):
    """快照里的 `scenario_ids` 被人手改成非 list ⇒ 记未知、**照常恢复**。

    变异：恢复分支去掉 `isinstance(raw_scen, list)` 判型 ⇒ 对 dict 走
    `[v for v in {...}]` 得到键组成的列表（json 里是 str）⇒ 断言拿到 `["a"]` 之类
    ⇒ 红（⚠️ 这正是**为什么**要判型，而不是图省事 `list(... or [])`）。
    """
    store = _ResumeStore()
    t = Tools(store, pause_after={"sql_query"}, names=("sql_query",))
    await _run(env, store, [_say("先查一下。") + _calls("sql_query")],
               [t.spec("sql_query")])

    payload = dict(store.ckpt)
    payload["scenario_ids"] = {"data_qa": True}      # 手改坏了的形状
    _patch_config(monkeypatch, [])
    store.req = ""
    t2 = Tools(store, names=("sql_query",))
    env.install(_ScriptedLLM([_say("答案在这里。")]), [t2.spec("sql_query")])
    out = await asyncio.wait_for(
        L.run_agent("问题", _ctx(), store=store, task_id="t1", resume_from=payload),
        timeout=5)

    assert out["paused"] is False
    assert out["answer"] == "答案在这里。", "形状不对的 scenario_ids 把整次恢复带崩了"
    assert out["scenario_ids"] is None


# ═══════════════════════════════════════════════════════════
# 5. 🆕 批 13 · `skill_versions` —— 这一轮用的**是哪一版**
# ═══════════════════════════════════════════════════════════
#
# 为什么非要有这一列：`scenario_ids` 只答得出"用了哪条方案"，答不出"用的是哪一版"。
# 管理员把 `data_qa` 的指令从 v1 改到 v2 之后，两批历史行在这一列上**长得一模一样**
# —— 拿它们去比"这条方案好不好用"，等于把两套不同的提示词当成同一套，
# 而**没有任何红灯**（本批要消的正是这个）。
#
# 🔴 本节守的**唯一**一条：版本与 id 出自**同一个 `_resolve`、同一个 spec 对象**。
# 判据不是"版本号写对了"，而是"它不可能与写进 system 的那段文本对不上"。


def _v(sid: str) -> str:
    """从**注册表现取**版本（⛔ 别在这里手抄一份：抄的那份会随注册表漂）。"""
    from octoever.agent.skills.prompt import SCENARIOS

    return SCENARIOS[sid].version


@pytest.mark.asyncio
async def test_挂上的方案连版本一起记下(env, monkeypatch):
    """同一次装配 ⇒ id 与版本**成对**记下。

    变异：`mounted_marks` 改成用**意图**（`[(i, "") for i in ids]`）⇒ 拿 `""` ⇒ 红；
    拆成"id 一个函数、版本另查一次"⇒ 版本仍对，但那条纪律在结构上失守
    （见 `prompt.mounted_marks` docstring 的历史注）。
    """
    _patch_config(monkeypatch, [_QA])
    t = Tools(_NoStore(), names=("sql_query",))
    out = await _run(env, _NoStore(), [_say("直接答。")], [t.spec("sql_query")])

    assert out["scenario_ids"] == [_QA]
    assert out["skill_versions"] == {_QA: _v(_QA)}


@pytest.mark.asyncio
async def test_被挡掉的方案两列一起空(env, monkeypatch):
    """🔴 与上文 `..._记的是空表不是它` **逐字同源**：`data_qa` 勾着、工具没装配
    ⇒ 整条不挂载 ⇒ **两列同时**是"空的"。

    只清 id 不清版本（或反之）会造出一个**自相矛盾**的行：读侧按 id 列分组时，
    版本列里躺着一个没上场的方案的版本 —— 而两列是同一行的，下游只能二选一去信一个。
    """
    _patch_config(monkeypatch, [_QA])
    t = Tools(_NoStore(), names=("别的工具",))
    out = await _run(env, _NoStore(), [_say("直接答。")], [t.spec("别的工具")])

    assert out["scenario_ids"] == []
    assert out["skill_versions"] == {}, "没挂上的方案不该在版本列里留下痕迹"


@pytest.mark.asyncio
async def test_读配置炸了两列的三态一起塌成未知(env, monkeypatch):
    """🔴 两列三态**同生共死**：读配置那步炸了 ⇒ **都是** `None`。

    分开判的失败形态很安静：id 列是 `NULL`（未知）、版本列却是 `{}`（知道且为空）
    —— 一行里两个互相打架的事实，**两条用例各自的断言都过**
    （改 id 那条不看版本，改版本那条不看 id）。
    """
    def _boom(_tid):
        raise RuntimeError("开关表读不出来")

    monkeypatch.setattr("octoever.utils.agent_config_store.get_agent_config_store",
                        lambda: _Store([_QA]))
    monkeypatch.setattr("octoever.utils.tenant_features.get_features", _boom)
    out = await _run(env, _NoStore(), [_say("直接答。")], [])

    assert out["scenario_ids"] is None
    assert out["skill_versions"] is None, "两列的三态必须一起成立（⛔ 不各判各的）"


class _BoomScenarios(_Store):
    """只有**方案**那一段读不出来 —— 名片那一段正常（用来单独钉合并规则）。"""

    def scenarios_block(self, _tenant_id: str) -> dict:
        raise RuntimeError("方案配置读不出来")


@pytest.mark.asyncio
async def test_只有一段读炸了时整行仍然是未知(env, monkeypatch):
    """🔴 **合并规则**：两段里**任意一段**读失败 ⇒ 整行、两列**都是**未知。

    为什么非要有这一条（实测得来的，不是推的）：上一档两条一起炸时，
    名片那一段照样回 `None`，合并规则又把它盖回 `None` —— 于是
    `_scenario_mount` 的 `except` 分支返回值写成 `[], {}` **一条用例都打不红**，
    变异静默存活。让**只有方案这一段**炸，"单段自己得回 `None`"才单独暴露。

    变异（= A3）：`_scenario_mount` 的 `except` 回 `"", [], {}` ⇒ 合并时两段都不是
    `None` ⇒ 断言拿到 `[]` / `{}` ⇒ 红。
    """
    monkeypatch.setattr("octoever.utils.agent_config_store.get_agent_config_store",
                        lambda: _BoomScenarios([_QA]))
    monkeypatch.setattr("octoever.utils.tenant_features.get_features",
                        lambda _tid: {"nl2sql": True})
    out = await _run(env, _NoStore(), [_say("直接答。")], [])

    assert out["scenario_ids"] is None, "一段读失败 ≠ 这一轮没装方案"
    assert out["skill_versions"] is None, "版本列不许在 id 列是未知时单独说'空'"


@pytest.mark.asyncio
async def test_暂停时版本跟着快照走(env, signal, monkeypatch):
    """版本进快照 —— 它是恢复路径上的**唯一**来源。

    变异：`_snapshot_payload` 写成 `"skill_versions": {}` ⇒ 下面直取拿到 `{}` ⇒ 红；
    去掉整个键 ⇒ KeyError ⇒ 红。
    """
    _patch_config(monkeypatch, [_QA])
    t = Tools(_ResumeStore(), pause_after={"sql_query"}, names=("sql_query",))
    out = await _run(env, t.store, [_say("先查一下。") + _calls("sql_query")],
                     [t.spec("sql_query")])

    assert out["paused"] is True
    assert t.store.ckpt["skill_versions"] == {_QA: _v(_QA)}


@pytest.mark.asyncio
async def test_恢复时用的是快照里的旧版本而不是当前注册表(env, signal, monkeypatch):
    """🔴 **本节的命门**：快照里写的是 `0.0.1`（一个注册表里**不存在**的版本号），
    恢复出来的那一轮必须**逐字**记 `0.0.1`。

    为什么这条比"版本号写对了"有判别力：注册表现在是 `_v(_QA)`，所以任何
    "恢复时现查一次版本"的实现都会给出 `_v(_QA)` —— 断言**只认快照里那个假值**
    才分得开"接过原值"与"重算一遍"。在途任务的 system 整份来自快照，
    重算就是**给过去编一个新版本**，而历史行看起来仍然精确。

    变异：恢复分支改成 `skill_versions = {i: _v(i) for i in scenario_ids}`（重算）
    ⇒ 断言拿到注册表版本 ⇒ 红；`cfg.calls == 0` 同时钉住配置面一次都没被读。
    """
    _patch_config(monkeypatch, [_QA])
    store = _ResumeStore()
    t = Tools(store, pause_after={"sql_query"}, names=("sql_query",))
    await _run(env, store, [_say("先查一下。") + _calls("sql_query")],
               [t.spec("sql_query")])

    payload = dict(store.ckpt)
    payload["skill_versions"] = {_QA: "0.0.1"}      # 注册表里查不到这个版本
    cfg = _patch_config(monkeypatch, [])
    store.req = ""
    t2 = Tools(store, names=("sql_query",))
    env.install(_ScriptedLLM([_say("答案在这里。")]), [t2.spec("sql_query")])
    out = await asyncio.wait_for(
        L.run_agent("问题", _ctx(), store=store, task_id="t1", resume_from=payload),
        timeout=5)

    assert out["paused"] is False
    assert out["skill_versions"] == {_QA: "0.0.1"}, (
        "恢复时重算了版本 ⇒ 给过去编了一个它当时没用过的版本")
    assert cfg.calls == 0


@pytest.mark.asyncio
async def test_老快照没有这个键时两列一起未知(env, signal, monkeypatch):
    """加这两列**之前**落的快照 ⇒ 照常恢复，**两列都是** `None`。

    ⛔ 判 `SnapshotCorrupt` 是错的（fail-closed 会让用户丢掉一次本来能恢复的暂停）；
    ⛔ 退化成 `{}` 也是错的（那是**编造**一个"这一轮没装技能"的事实）。
    """
    store = _ResumeStore()
    t = Tools(store, pause_after={"sql_query"}, names=("sql_query",))
    await _run(env, store, [_say("先查一下。") + _calls("sql_query")],
               [t.spec("sql_query")])

    payload = dict(store.ckpt)
    payload.pop("scenario_ids")
    payload.pop("skill_versions")
    _patch_config(monkeypatch, [])
    store.req = ""
    t2 = Tools(store, names=("sql_query",))
    env.install(_ScriptedLLM([_say("答案在这里。")]), [t2.spec("sql_query")])
    out = await asyncio.wait_for(
        L.run_agent("问题", _ctx(), store=store, task_id="t1", resume_from=payload),
        timeout=5)

    assert out["paused"] is False
    assert out["answer"] == "答案在这里。"
    assert out["scenario_ids"] is None
    assert out["skill_versions"] is None


@pytest.mark.asyncio
async def test_版本列形状不对时记未知而不是让恢复失败(env, signal, monkeypatch):
    """快照里的 `skill_versions` 被人手改成非 dict ⇒ 记未知、**照常恢复**。

    变异：恢复分支去掉 `isinstance(raw_ver, dict)` 判型、直接 `dict(raw_ver)` ⇒
    对**列表**形状抛异常 ⇒ 整次恢复失败 ⇒ 红（"形状坏了最坏只是归因少一行，
    ⛔ 不能赔上一次能恢复的暂停"—— 同 `scenario_ids` 那条尺子）。
    """
    store = _ResumeStore()
    t = Tools(store, pause_after={"sql_query"}, names=("sql_query",))
    await _run(env, store, [_say("先查一下。") + _calls("sql_query")],
               [t.spec("sql_query")])

    payload = dict(store.ckpt)
    payload["skill_versions"] = [[_QA, "1.0.0"]]      # 手改坏了的形状（列表不是 map）
    _patch_config(monkeypatch, [])
    store.req = ""
    t2 = Tools(store, names=("sql_query",))
    env.install(_ScriptedLLM([_say("答案在这里。")]), [t2.spec("sql_query")])
    out = await asyncio.wait_for(
        L.run_agent("问题", _ctx(), store=store, task_id="t1", resume_from=payload),
        timeout=5)

    assert out["paused"] is False
    assert out["answer"] == "答案在这里。", "形状不对的 skill_versions 把整次恢复带崩了"
    assert out["skill_versions"] is None


class _NoStore:
    """不需要任务行时的空 store（`run_agent` 的 `controllable` 判据会把它当降级路径）。"""

    def control_of(self, _task_id: str) -> str:
        return ""

    def decision_statuses(self, _task_id: str) -> dict:
        return {}


class _ResumeStore(_NoStore):
    """恢复路径要读人工决定；顺便把落下来的断点收在自己身上。"""

    def __init__(self):
        self.req = ""
        self.ckpt: dict = {}

    def save_checkpoint(self, _task_id: str, payload: dict) -> None:
        self.ckpt = payload

    def control_of(self, _task_id: str) -> str:
        return self.req


# ═══════════════════════════════════════════════════════════
# 变异清单（本仓铁律：**没红的用例是空用例**）
# ═══════════════════════════════════════════════════════════
#
#     .venv/bin/python scripts/mutate.py tests/test_agent_scenario_attribution.py
#
# 🔴 用 4 元组给每条**各自点名目标文件**（本文件的判据跨 `loop.py` 与 `scenarios.py`，
# 一个模块级 `MUTATION_TARGET` 表达不了）。⚠️ 锚点必须在目标文件里**恰好出现一次**。
MUTATIONS = [
    # ① 只拼段落、不记账（两列恒空）
    # ⚠️ 锚必须**带上 `mounted_marks` 那一行**：两句返回值在 `_skill_card_mount` 里
    # 长得**逐字一样**（那里是 `card.mounted_marks`），只锚返回值会撞"出现 2 次"。
    ("A1 `_scenario_mount` 只回段落不回 id/版本", "src/octoever/agent/loop.py",
     ('        return (mount_block(block, tool_names, mods),\n'
      '                [i for i, _v in marks],\n'
      '                {i: v for i, v in marks},\n'
      '                forced)'),
     ('        return (mount_block(block, tool_names, mods),\n'
      '                [],\n'
      '                {},\n'
      '                forced)')),

    # ② 记账改用**意图**（勾了就记，不管挂没挂上）—— id 与版本**两列同时**被污染
    #    （这正是"两列必须同源"那条纪律的红色证据：一个变异同时打红两列）
    ("A2 归因改用 enabled_ids（把'没生效'记成'生效了'）",
     "src/octoever/agent/skills/prompt.py",
     '    return [(spec.id, spec.version) for spec, _here, _gone in mounted]',
     '    return [(i, "") for i in ids]'),

    # ③ 读配置炸了记空值（把失败编成"没装方案"）—— 两列的三态**一起**塌
    ("A3 读配置失败回空值而不是未知", "src/octoever/agent/loop.py",
     # ⚠️ 锚**只取那一行 return**：warning 与它之间隔着四条注释（批 17 加的），
     #    连起来写会"一次都没出现"（= 空操作，装置当场拦下）。
     '        return "", None, None, None',
     '        return "", [], {}, {}'),

    # ④ 恢复时重读配置（把过去归到新勾选上）
    ("A4 恢复时重读配置而不是接快照", "src/octoever/agent/loop.py",
     ('        raw_scen = resume_from.get("scenario_ids")\n'
     '        scenario_ids = ([v for v in raw_scen if isinstance(v, str)]\n'
     '                        if isinstance(raw_scen, list) else None)'),
     '        scenario_ids = _scenario_mount(ctx.tenant_id, tool_names)[1]'),

    # ⑤ 老快照缺键直取（KeyError ⇒ 用户丢掉一次能恢复的暂停）
    ("A5 老快照缺键时直取", "src/octoever/agent/loop.py",
     '        raw_scen = resume_from.get("scenario_ids")',
     '        raw_scen = resume_from["scenario_ids"]'),

    # ⑥ 快照里不落这个键（恢复路径失去唯一来源）
    ("A6 快照不写 scenario_ids", "src/octoever/agent/loop.py",
     '        "scenario_ids": None if scenario_ids is None else list(scenario_ids),',
     '        "scenario_ids": [],'),

    # ⑦ 快照里不落版本（恢复路径失去唯一来源）—— A6 的版本侧孪生
    ("A7 快照不写 skill_versions", "src/octoever/agent/loop.py",
     '        "skill_versions": None if skill_versions is None else dict(skill_versions),',
     '        "skill_versions": {},'),

    # ⑧ 恢复时不判型（形状坏掉从"少一行归因"升级成"丢掉一次能恢复的暂停"）
    ("A8 恢复时对 skill_versions 不判型", "src/octoever/agent/loop.py",
     '        elif isinstance(raw_ver, dict):',
     '        elif True:'),

    # ⑨ 两列三态**各判各的**（造出"id 列未知、版本列空表"这种自相矛盾的行）
    ("A9 版本列的三态与 id 列分开判", "src/octoever/agent/loop.py",
     ('        if scenario_ids is None or skill_card_ids is None:\n'
      '            scenario_ids = None\n'
      '            skill_versions = None'),
     ('        if scenario_ids is None or skill_card_ids is None:\n'
      '            scenario_ids = None\n'
      '            skill_versions = {}')),
]
