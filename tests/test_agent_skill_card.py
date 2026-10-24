"""上传技能的 **L1 名片 + L2 展开**（S5′b）。

设计稿 ⇒ `docs/archive/agent-skill-unification-design.md` §3.4 / §8.1 拍板 7、8。

## 本文件守的六条

1. 🔴 **名片是`把正文挡在外面`的唯一那道闸** —— 上传的正文是**任意长度**且**没有发版摩擦**。
   一旦有一处把正文整段拼进 system，"谁能上传 = 谁能改模型每轮的上下文"就成立了。
2. 🔴 **空串契约**：没勾任何上传技能的空间，拼出来的 system 必须与加这个功能之前
   **逐字节一致**（与 `prompt.mount_block` 逐字同款）。
3. 🔴 **名片里必须写出 id** —— ⛔ 不是只给显示名。没有 id，`load_skill` 就是
   一个"模型没法调"的工具（它只能编一个名字出来）。
4. 🔴 **`load_skill` 的准入 = 本次真挂上的那几条**（`card.mounted_ids`）。
   "盘上有"不等于"模型能展开" —— 那正是本批要挡的那件事。
5. 🔴 **展开的正文跟着快照走**（R-8）：正文是作为 `ToolMessage` 进对话的，
   而 `_snapshot_payload` 存的是**整段 messages** ⇒ 恢复出来的那一轮里它还在。
6. 🔴 **指纹缓存不许读到旧值**：`scan()` 本批进了热路径（`registry.all_skills()`），
   缓存是前置条件 —— 但它的失效形态是"刚传的那条看不见"。

⚠️ 本文件**不**重测解压安全面（那是 `tests/test_agent_skill_upload.py` 的事）。

🔴 本仓铁律：**没红的用例是空用例**。文件末尾的 `MUTATIONS` 逐条给每条判据配了红色变异。
"""

from __future__ import annotations

import asyncio
import dataclasses
import io
import json
import zipfile

import pytest
from langchain_core.messages import AIMessageChunk, SystemMessage

import octoever.agent.loop as L
from octoever.agent.skills import card, registry, uploaded
from octoever.agent.skills.spec import SOURCE_PLATFORM, SOURCE_UPLOADED
from octoever.agent.tools import LOAD_SKILL, READ_SKILL_FILE, _load_skill, _read_skill_file
from tests.test_agent_pause import _ctx, _say, _ScriptedLLM
from tests.test_agent_pause import env as _env_fixture
from tests.test_agent_pause import signal as _signal_fixture

# 🔴 别名 + 模块级别名赋值（与 `test_agent_scenario_attribution.py` 同一处理）：
# 用例把 `env` / `signal` 写成形参，直接 import 会被 ruff 的 F811 判成形参遮蔽 import，
# 而新文件要过 `scripts/lint-diff.sh` 的增量闸。
env = _env_fixture
signal = _signal_fixture


@pytest.fixture(autouse=True)
def _skill_samples(install_skill_samples):
    """本文件**自带样本** —— 出厂「方案 / 流程」注册表自 2026-10-05 起为空。

    见 `docs/archive/agent-skills-removal-plan.md` §0.5（只删内容、留机制）：机制一行未动，
    只是样本不再借生产注册表 —— 测的仍是同一套机制。
    """


MD_SITE = """---
id: site_brief
name: 站点简报
description: 按站点汇总最近公告的写法
version: 1.0.0
---

先列站点，再按站点归并。"""


# ═══════════════════════════════════════════════════════════
#  装置
# ═══════════════════════════════════════════════════════════

@pytest.fixture(autouse=True)
def _isolated_root(monkeypatch, tmp_path):
    """把 `project_root` 重定向到临时目录，并清掉 `scan()` 的模块级缓存。

    🔴 **不重定向就会往真实的 `data/default/skills/` 里写**（那是线上数据目录，
    且落在 `/admin/backup` 的作用域里）。同 `tests/test_agent_skill_upload.py:44`。

    🔴 **缓存必须清**：`_scan_cache` 是模块级全局，跨用例存活。
    ⚠️ 不清也不会"读到别的用例的技能"（指纹里含路径 ⇒ 必然失配），
    但它会让**这一条**用例的第一次 `scan()` 走缓存命中路径 ——
    于是"缓存到底有没有生效"就测不准了。
    """
    import octoever.config as _cfg
    monkeypatch.setattr(_cfg.Settings, "project_root", property(lambda self: tmp_path))
    uploaded._scan_cache = None
    yield tmp_path
    uploaded._scan_cache = None


def _zip(items) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in items:
            if isinstance(data, str):
                data = data.encode("utf-8")
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)
    return buf.getvalue()


def _install(skill_id: str = "site_brief", *, requires: str = "") -> None:
    """装一条技能（正文与 id 都跟着 `skill_id` 走，便于一次装好几条）。"""
    md = MD_SITE.replace("site_brief", skill_id).replace("站点简报", f"{skill_id} 简报")
    if requires:
        md = md.replace("version: 1.0.0",
                        f"version: 1.0.0\nrequires_modules: [{requires}]")
    uploaded.install(_zip([("SKILL.md", md)]))


def _disk_skill(skill_id: str, *, version: str = "1.0.0") -> uploaded.UploadedSkill:
    """**手工造一条**（纯函数用例用它，⛔ 不走 zip/盘：本组测的是渲染，不是装卸）。

    ⚠️ 用真 dataclass 而不是 `SimpleNamespace`：字段名写错时用例当场炸，
    而不是让"少给一个字段"变成一次静默的 `AttributeError` → 空串（假绿）。
    """
    return uploaded.UploadedSkill(
        id=skill_id, name=f"{skill_id} 简报", description=f"{skill_id} 的一句话",
        version=version, drive_mode="prompt", body="正文在此。",
        files=(), requires_modules=(), root=None,   # type: ignore[arg-type]
    )


def _patch(monkeypatch, block: dict | None, modules=("nl2sql",)):
    """把「配置面」与「模块开关」换成假的（库读取 / 盘读取都还是真的）。"""
    import octoever.utils.agent_config_store as _store_mod
    import octoever.utils.tenant_features as _feat

    class _S:
        """⚠️ 只实现**循环层会读的**那几处。

        缺一个的表现不是"这段没有"，而是它 **fail-open 成未知** ——
        而未知会顺着三态合并把**整列**归因变成 `None`：看起来像归因坏了，
        实际是替身不全（一次假红，本文件真踩过）。
        """

        def uploaded_block(self, _tid):
            if block is None:
                raise RuntimeError("技能配置读不出来")
            return block

        def scenarios_block(self, _tid):
            return {}

        def flow_block(self, _tid):
            return {}

        def budgets(self, _tid):
            return (None, None)

    monkeypatch.setattr(_store_mod, "get_agent_config_store", lambda: _S())
    monkeypatch.setattr(_feat, "get_features",
                        lambda _tid: {m: True for m in modules})


class _Store:
    """循环层的 store 替身（配置面三块 + 暂停落盘）。"""

    def __init__(self, block: dict):
        self.block = block
        self.req = ""
        self.ckpt: dict | None = None

    def control_of(self, _task_id: str) -> str:
        return self.req

    def decision_statuses(self, _task_id: str) -> dict:
        return {}

    def save_checkpoint(self, _task_id: str, payload: dict) -> bool:
        self.ckpt = payload
        return True

    def scenarios_block(self, _tid: str) -> dict:
        return {}

    def flow_block(self, _tid: str) -> dict:
        return {}

    def uploaded_block(self, _tid: str) -> dict:
        return self.block


class _CaptureLLM(_ScriptedLLM):
    """顺手把**每一次** `astream` 收到的 messages 抄下来（system 只在第 0 份里）。"""

    def __init__(self, rounds):
        super().__init__(rounds)
        self.seen: list[list] = []

    async def astream(self, messages, **kw):
        self.seen.append(list(messages))
        async for chunk in super().astream(messages, **kw):
            yield chunk


def _sys_text(llm: _CaptureLLM) -> str:
    for m in llm.seen[0]:
        if isinstance(m, SystemMessage):
            return str(m.content)
    raise AssertionError("这一轮没有 system 消息 —— 循环的装配点被改了")


def _flatten(messages) -> str:
    """把快照里那串 messages 拍成一段文本。

    🔴 快照里存的是 **dict**（`type` + `data.content`），⛔ 不是 langchain 对象
    —— 只写 `getattr(m, "content", "")` 会**恒回空串**，于是"正文在不在快照里"
    这条断言永远绿（一次典型的假绿）。
    """
    out: list[str] = []
    for m in messages:
        if isinstance(m, dict):
            data = m.get("data")
            out.append(str(data.get("content", "")) if isinstance(data, dict) else "")
        else:
            out.append(str(getattr(m, "content", "")))
    return "\n".join(out)


def _call_with(name: str, args: dict, index: int = 0) -> list[AIMessageChunk]:
    """一次带**真参数**的工具调用分片（`test_agent_pause._call` 给的是 `{}`）。"""
    raw = json.dumps(args, ensure_ascii=False)
    half = len(raw) // 2
    return [
        AIMessageChunk(content="", tool_call_chunks=[
            {"name": name, "args": raw[:half], "id": f"c_{name}_{index}", "index": index}]),
        AIMessageChunk(content="", tool_call_chunks=[
            {"name": None, "args": raw[half:], "id": None, "index": index}]),
    ]


# ═══════════════════════════════════════════════════════════
#  1. 名片（纯函数 · 不查库不读盘）
# ═══════════════════════════════════════════════════════════

def test_一条都没勾时是空串():
    """🔴 **空串契约**：没勾任何上传技能 ⇒ 一个字都不拼（契约 2）。

    变异：`mount_block` 的 `return ""` 改成拼一个空标题 ⇒ 红。
    """
    skills = {"site_brief": _disk_skill("site_brief")}
    assert card.mount_block({}, skills, ["nl2sql"]) == ""
    assert card.mount_block({"uploaded_skill_ids": []}, skills, ["nl2sql"]) == ""
    assert card.mounted_ids({}, skills, ["nl2sql"]) == []


@pytest.mark.parametrize("bad", ["site_brief", True, 3, {"site_brief": 1}, None])
def test_形状不对的勾选一律当空(bad):
    """"勾选"那一格**不是字符串列表** ⇒ `[]`，⛔ 不抛、⛔ 不猜。

    ⚠️ `True` 要单独在参数里：它是 `int` 的子类，`isinstance(v, str)` 挡得住，
    但**先判 `isinstance(v, bool)` 才是本仓的口径**（同 `prompt.enabled_ids`）——
    参数里放一个 `True` 就是在钉那句。
    ⚠️ `"site_brief"`（裸串）也是错的形状：逐字符迭代会得到一堆单字 id，
    白名单会把它们全滤掉 ⇒ 看起来"没事"，但那只是**这一条**的运气。
    """
    skills = {"site_brief": _disk_skill("site_brief")}
    assert card.enabled_uploaded_ids({"uploaded_skill_ids": bad}, skills) == []
    assert card.mount_block({"uploaded_skill_ids": bad}, skills, ["nl2sql"]) == ""


def test_名片里必须写出_id_与版本():
    """🔴 名片 = 名字 + 一句话 + **id** + 版本（契约 3）。

    少了 id，`load_skill` 就成了"模型没法调"的工具 —— 它只能把显示名当 id 编出来。

    变异：把 `f"需要正文时调用 load_skill(\"{spec.id}\")。"` 里的 `{spec.id}`
    去掉 ⇒ 红。
    """
    skills = {"site_brief": _disk_skill("site_brief", version="2.3.4")}
    text = card.mount_block({"uploaded_skill_ids": ["site_brief"]}, skills, ["nl2sql"])
    assert "### site_brief 简报（v2.3.4）" in text
    assert "site_brief 的一句话" in text
    assert 'load_skill("site_brief")' in text
    # ⛔ 正文一个字都不许进来（那是 L2 的事）
    assert "正文在此。" not in text


def test_模块关着时整条挡住连名片都不进():
    """`requires_modules` 里有没开通的 ⇒ **整条挡住**（同 `prompt._resolve` 那条）。

    ⚠️ 这一条与"白名单滤掉"**不是重复**：前者是"盘上/库里说了什么"，
    后者是"这个空间买没买这个模块" —— 两个判据各挡一次，才说明名片里那几条
    确实是**能用**的那几条。
    """
    skills = {"site_brief": _disk_skill("site_brief")}
    skills["site_brief"] = dataclasses.replace(skills["site_brief"],
                                               requires_modules=("crawl",))
    block = {"uploaded_skill_ids": ["site_brief"]}
    assert card.mount_block(block, skills, ["nl2sql"]) == ""
    assert card.mounted_ids(block, skills, ["nl2sql"]) == []
    assert card.mount_block(block, skills, ["nl2sql", "crawl"]) != ""


def test_mounted_ids_与段落同源():
    """🔴 `mount_block` 与 `mounted_ids` 必须**共用同一个 `_resolve`**（契约 4 的前半）。

    写两份判据的失效形态是：段落里写了 A、归因记的是 B，而**两边都没有红灯**。

    变异：`mounted_ids` 改成 `return list(ids)`（用**意图**记账）⇒ 模块挡住那一条
    在这里拿到 `["site_brief", "other"]` ⇒ 红。
    """
    skills = {"a": _disk_skill("a"),
              "b": dataclasses.replace(_disk_skill("b"), requires_modules=("crawl",))}
    block = {"uploaded_skill_ids": ["a", "b"]}
    text = card.mount_block(block, skills, ["nl2sql"])
    mounted = card.mounted_ids(block, skills, ["nl2sql"])
    assert mounted == ["a"]
    for sid in mounted:
        assert f"### {skills[sid].name}（v{skills[sid].version}）" in text
    assert "### b 简报" not in text, "被模块门挡住的技能不该出现在名片里"


def test_白名单静默丢掉盘上没有的_id():
    """库里勾着、盘上没了 ⇒ 挂载面**静默丢掉**（⛔ 不抛、⛔ 也不是"未知"）。

    调用点在用户提问的必经之路上：抛异常 = 把"管理员卸了一条技能"变成"用户问不了问题"。
    对管理员可见的那一半是 `unknown_ids` / `catalog`。
    """
    skills = {"site_brief": _disk_skill("site_brief")}
    block = {"uploaded_skill_ids": ["site_brief", "已卸载的"]}
    assert card.enabled_uploaded_ids(block, skills) == ["site_brief"]
    assert card.unknown_ids(block, skills) == ["已卸载的"]


def test_超过上限只挂前三条():
    """⚠️ 配额是**本模块自己的** `MAX_UPLOADED_IDS`，与 `prompt.MAX_SCENARIO_IDS` 两个数。

    走到这里说明**绕过了路由层**（它 400 挡着）⇒ 截断 + warning，⛔ 不抛。
    上线的具体条数由 `MAX_UPLOADED_IDS` 决定，用例不写死 3。
    """
    n = card.MAX_UPLOADED_IDS + 1
    skills = {f"s{i}": _disk_skill(f"s{i}") for i in range(n)}
    block = {"uploaded_skill_ids": sorted(skills)}
    assert card.enabled_uploaded_ids(block, skills) == sorted(skills)[:card.MAX_UPLOADED_IDS]


def test_目录_item_与内置那两条形状对齐():
    """`catalog_items` 的 8 个公共字段**逐字同款**（界面按 `drive_mode` 分支渲染）。

    缺键的失效形态是那半边读到 `undefined` —— 一条**渲染期**的错，静态检查看不见。
    """
    skills = {"site_brief": _disk_skill("site_brief", version="9.9.9")}
    items = card.catalog_items({"uploaded_skill_ids": ["site_brief"]}, skills, ["nl2sql"])
    assert len(items) == 1
    it = items[0]
    assert it["id"] == "site_brief" and it["version"] == "9.9.9"
    assert it["enabled"] is True and it["usable"] is True
    assert it["blocked_by"] == [] and it["requires_modules"] == []
    # prompt 模式那两条带它们 ⇒ 这里也必须有（空值），⛔ 不能缺键
    assert it["params"] == "" and it["tools"] == []


# ═══════════════════════════════════════════════════════════
#  2. 磁盘面：撞名裁决 + 指纹缓存
# ═══════════════════════════════════════════════════════════

def test_与内置撞名的目录内置赢且记进_problems():
    """🔴 **上传⛔ 不许覆盖内置**：撞名的目录被忽略 + 如实记账。

    ⛔ **不是**让它进名册：`{**SCENARIOS, **ups}` 里后者赢 ⇒ 一条内置技能会从平台上
    **静默消失**。⛔ **也不是**整体抛异常：那会让左栏整块空白（为一条**手工丢进来的**
    目录把整个工作台打死）。

    正常路径到不了这里（`install()` 在写面就 400 挡住了）⇒ 本用例**手工建目录**，
    正是为了覆盖"绕过写面"那一档。

    变异：`_scan_uncached` 里 `if skill.id in platform:` 改成 `if False:` ⇒ 上传那条
    进名册、`problems` 为空 ⇒ 红。
    """
    root = uploaded.skills_root()
    d = root / "data_qa"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(MD_SITE.replace("site_brief", "data_qa"), encoding="utf-8")

    res = uploaded.scan()
    assert "data_qa" not in res.skills, "上传目录顶掉了内置技能"
    assert len(res.problems) == 1 and "内置" in res.problems[0]["reason"]
    # 名册里那一条仍然是**内置**的（`source` 那一格说了它是哪来的）
    spec = registry.get_skill("data_qa")
    assert spec is not None
    assert spec.source == SOURCE_PLATFORM


def test_指纹缓存既不重复解析也不读到旧值():
    """🔴 缓存本批进了热路径（`registry.all_skills()` 每条请求）⇒ 它是**前置条件**。

    两个方向一起钉：
    · 盘没变 ⇒ **不重新解析**（缓存真的生效了；否则这条功能等于每问一次话扫一遍盘）；
    · 盘变了（装了一条）⇒ **当场看得见**（⛔ 不是 TTL：TTL 的失效形态是
      "刚传的那条几秒内看不见"，用户以为没传上、再传一次）。

    变异：`if _scan_cache is not None and _scan_cache[0] == fp:` 改成
    `if _scan_cache is not None:` ⇒ 装完之后 `scan()` 看不见新技能 ⇒ 红。
    """
    _install("first")
    calls: list[int] = []
    real = uploaded._scan_uncached

    def _counted(root):
        calls.append(1)
        return real(root)

    uploaded._scan_uncached = _counted          # type: ignore[assignment]
    try:
        assert "first" in uploaded.scan().skills
        assert "first" in uploaded.scan().skills        # 连读两次
        assert len(calls) == 1, "盘没变却又扫了一遍 —— 缓存没生效（热路径上就是每问一次扫一次盘）"
        _install("second")
        assert "second" in uploaded.scan().skills, "刚装的技能看不见（缓存读到旧值）"
        assert len(calls) == 2
    finally:
        uploaded._scan_uncached = real          # type: ignore[assignment]


def test_合并名册与取件都含上传那批():
    """`registry.all_skills()` / `get_skill()` 都能拿到上传的（S5′b 的接线判据）。"""
    _install("site_brief")
    assert "site_brief" in registry.all_skills()
    spec = registry.get_skill("site_brief")
    assert spec is not None and spec.source == SOURCE_UPLOADED
    assert registry.get_skill("没有这条") is None


# ═══════════════════════════════════════════════════════════
#  3. 挂载点：勾了才进 system，读不到就是"未知"
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_勾了的上传技能以名片形式进_system(env, monkeypatch):
    """端到端：装 → 勾 → 模型**看得见名片**、**看不见正文**，且归因列记上了。

    🔴 "看不见正文"这句是本文件最值钱的断言之一：名片与正文的边界一旦破了，
    上传就等于"每轮往上下文里塞一段任意文本"，而**界面上一切正常**。
    """
    _install("site_brief")
    _patch(monkeypatch, {"uploaded_skill_ids": ["site_brief"]})
    store = _Store({"uploaded_skill_ids": ["site_brief"]})
    llm = _CaptureLLM([_say("直接答。")])
    env.install(llm, [])
    out = await asyncio.wait_for(
        L.run_agent("问题", _ctx(), store=store, task_id="t1"), timeout=5)

    sysmsg = _sys_text(llm)
    assert 'load_skill("site_brief")' in sysmsg
    assert "先列站点" not in sysmsg, "正文被整段拼进了 system —— 名片那道闸破了"
    assert out["scenario_ids"] == ["site_brief"], "挂上了却没进归因列"


@pytest.mark.asyncio
async def test_一条都没勾时_system_里没有这一段(env, monkeypatch):
    """🔴 空串契约在**装配点**上的那一半：没勾 ⇒ system 逐字节不变。"""
    _install("site_brief")
    _patch(monkeypatch, {})
    llm = _CaptureLLM([_say("直接答。")])
    env.install(llm, [])
    out = await asyncio.wait_for(
        L.run_agent("问题", _ctx(), store=_Store({}), task_id="t1"), timeout=5)

    assert "本空间启用的技能" not in _sys_text(llm)
    assert out["scenario_ids"] == [], "知道且没有 ⇒ 空表，⛔ 不是未知"


@pytest.mark.asyncio
async def test_读配置炸了记未知而不是空表(env, monkeypatch):
    """🔴 **三态**：读配置炸了 ⇒ `None`（未知），⛔ 不许退化成 `[]`。

    与 `test_agent_scenario_attribution.py` 那条同一条尺子：`[]` 等于把一次读配置
    失败**记成**"这一轮没装技能"。本用例守的是**名片这一半**（合并进归因列时
    任一为 `None` ⇒ 整列 `None`）。

    变异：`_skill_card_mount` 的 `return "", None` 改成 `return "", []` ⇒ 红。
    """
    _patch(monkeypatch, None)          # `uploaded_block` 直接抛
    llm = _CaptureLLM([_say("直接答。")])
    env.install(llm, [])
    out = await asyncio.wait_for(
        L.run_agent("问题", _ctx(), store=_Store({}), task_id="t1"), timeout=5)

    assert out["scenario_ids"] is None, "读不到配置 ≠ 这个空间没装技能"
    assert "本空间启用的技能" not in _sys_text(llm)


# ═══════════════════════════════════════════════════════════
#  4. `load_skill`：准入 + 四档出口
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_挂上的技能能展开出正文(monkeypatch):
    """正例先立：勾了、也在盘上 ⇒ 拿回正文，标题里**带 id 与版本**。

    版本进文本是给"名片来自挂载时的快照、正文是现在读的"那次失配留痕
    （设计稿 §8.1 拍板 8）。
    """
    _install("site_brief")
    _patch(monkeypatch, {"uploaded_skill_ids": ["site_brief"]})
    out = await _load_skill({"skill_id": "site_brief"}, _ctx())
    assert out.startswith("# site_brief 简报（site_brief v1.0.0）")
    assert "先列站点" in out


@pytest.mark.asyncio
async def test_盘上有但本空间没勾时说没启用(monkeypatch):
    """🔴 **准入 = 本次真挂上的那几条**（契约 4）。

    ⛔ 别改成"盘上有的都能展开"：那意味着一次**胡编的 id** 也能换回一段平台正文，
    而正文的可见性本该由管理员勾选决定。

    变异：`if sid not in mounted:` 改成 `if sid not in skills:` ⇒ 本用例拿到正文 ⇒ 红。
    """
    _install("site_brief")
    _patch(monkeypatch, {})                    # 盘上有、本空间一条都没勾
    out = await _load_skill({"skill_id": "site_brief"}, _ctx())
    assert "没有启用" in out
    assert "平台上没有" not in out, "把'没启用'说成'平台没有'—— 管理员明明传过"
    assert "先列站点" not in out


@pytest.mark.asyncio
async def test_平台上压根没有这条是一档(monkeypatch):
    _patch(monkeypatch, {"uploaded_skill_ids": ["根本没有的"]})
    out = await _load_skill({"skill_id": "根本没有的"}, _ctx())
    assert "平台上没有" in out and "没有启用" not in out


@pytest.mark.asyncio
async def test_读配置失败必须与没有这条分清(monkeypatch):
    """🔴 **四档出口里最容易混掉的一条**：读配置炸了 ≠ 平台上没有这条技能。

    混掉的后果是模型把一次**服务端故障**告诉用户成"平台没这个东西"。

    变异：那句 `return (f"读取本空间的技能配置失败…")` 改成 `"平台上没有…"` ⇒ 红。
    """
    _install("site_brief")
    _patch(monkeypatch, None)
    out = await _load_skill({"skill_id": "site_brief"}, _ctx())
    assert "故障" in out and "不等于" in out
    # ⚠️ 判据取"平台上没有 **id 为**"整句：那一档的正文**故意**含"不等于平台上没有这条技能"
    # 这半句（它要说的正是"这两件事不同"）⇒ 只判 `"平台上没有" not in out` 会恒红。
    assert "平台上没有 id 为" not in out


@pytest.mark.parametrize("bad", ["", "   ", None, True, 3, ["site_brief"]])
@pytest.mark.asyncio
async def test_没给或乱给_id_时不开空头支票(monkeypatch, bad):
    """`skill_id` 缺失/形状不对 ⇒ 说清"本次没有展开任何内容"（⛔ 不是空串）。

    回空串的话，模型会把它当成"展开过了，正文是空的"。
    """
    _patch(monkeypatch, {})
    # `None` 在参数表里代表「**整个键不在**」，不是 `{"skill_id": None}`
    args: dict = {} if bad is None else {"skill_id": bad}
    out = await _load_skill(args, _ctx())
    assert "没有给出技能 id" in out


@pytest.mark.asyncio
async def test_正文为空时单独一档(monkeypatch):
    """正文是空的 ⇒ 说清"平台上有这条、只是没有内容"，⛔ 不说成"没读到"。"""
    md = "---\nid: empty_one\nname: 空壳\ndescription: 只有名片\nversion: 1.0.0\n---\n"
    uploaded.install(_zip([("SKILL.md", md)]))
    _patch(monkeypatch, {"uploaded_skill_ids": ["empty_one"]})
    out = await _load_skill({"skill_id": "empty_one"}, _ctx())
    assert "正文是空的" in out and "空壳" in out


# ═══════════════════════════════════════════════════════════
#  5′. L3 `read_skill_file`：白名单 + 五档出口（S6′）
# ═══════════════════════════════════════════════════════════

def _install_with(skill_id: str = "site_brief", extra=()) -> None:
    """装一条**带附件**的技能。⚠️ 附件名必须过 `zipguard.ALLOWED_SUFFIXES`。"""
    md = MD_SITE.replace("site_brief", skill_id).replace("站点简报", f"{skill_id} 简报")
    uploaded.install(_zip([("SKILL.md", md), *extra]))


def _mounted(monkeypatch, ids=("site_brief",)) -> None:
    _patch(monkeypatch, {"uploaded_skill_ids": list(ids)})


@pytest.mark.asyncio
async def test_能按名字读到附件(monkeypatch):
    """正例先立：包里有、也在白名单上 ⇒ 读回文本，抬头里带技能名与**路径**。"""
    _install_with(extra=[("references/brief.md", "口径：以站点为单位。")])
    _mounted(monkeypatch)
    out = await _read_skill_file(
        {"skill_id": "site_brief", "path": "references/brief.md"}, _ctx())
    assert "references/brief.md" in out
    assert "口径：以站点为单位。" in out


@pytest.mark.asyncio
async def test_正文里接出附件清单(monkeypatch):
    """🔴 **L3 唯一的发现路径**：附件名接在 `load_skill` 的正文后面。

    ⛔ 别挪进名片：名片是**常驻 system** 的那一行，拿它换"也许用得上"是拿每轮成本付账。
    ⛔ 也别指望技能作者在正文里写全 —— 那是他的自由，没写的那部分就没人知道。

    变异：把 `if spec.files:` 那一块整段删掉 ⇒ 红（模型只能瞎猜路径）。
    """
    _install_with(extra=[("references/brief.md", "x"), ("scripts/check.py", "print(1)")])
    _mounted(monkeypatch)
    out = await _load_skill({"skill_id": "site_brief"}, _ctx())
    assert "本包附件" in out
    assert "- references/brief.md" in out and "- scripts/check.py" in out
    assert 'read_skill_file("site_brief"' in out


@pytest.mark.asyncio
async def test_没有附件的技能不接那一段(monkeypatch):
    """⚠️ **只有 SKILL.md 的包，展开结果与 S5′b 逐字相同**（不接一个空标题）。

    变异：`if spec.files:` 改成无条件追加 ⇒ 红。
    """
    _install("site_brief")
    _mounted(monkeypatch)
    out = await _load_skill({"skill_id": "site_brief"}, _ctx())
    assert "本包附件" not in out
    assert out.endswith("先列站点，再按站点归并。")


@pytest.mark.parametrize("bad", [
    "../SKILL.md",              # 穿越到包外
    "references/../../etc/passwd",
    "/etc/passwd",              # 绝对路径（⛔ 走不到"拼一下看看去哪"那一步）
    "/",
    "scripts\\check.py",        # 反斜杠：与 `files` 的 `/` 形状不同
    ".", "references/./brief.md",
    "", "   ",
])
@pytest.mark.asyncio
async def test_形状不合法的路径单独一档(monkeypatch, bad):
    """🔴 **"你给的形状就不对" ≠ "名字打错了"**，两档的措辞必须能分开。

    合并的后果：模型把一次**越权形状的尝试**读成"文件名写错了"，于是换个名字接着试
    —— 而正确的动作是照清单逐字抄。⚠️ 这条同时是**形状检查不是死代码**的判据：
    它一改，这些形状会掉进"清单上没有"那一句，断言当场红。

    变异：`if any(part in ("", ".", "..") for part in parts):` 改成 `if False:` ⇒ 红。
    """
    _install_with(extra=[("references/brief.md", "口径：以站点为单位。")])
    _mounted(monkeypatch)
    out = await _read_skill_file({"skill_id": "site_brief", "path": bad}, _ctx())
    assert "口径：以站点为单位。" not in out, "形状不合法的路径读出了内容"
    assert "包内相对路径" in out, f"形状不合法却掉进了别的档：{out[:60]}"


@pytest.mark.parametrize("bad", [
    "SKILL.md",                 # 正文不是附件（它不在 `files` 里）
    "references/missing.md",    # 形状合法、就是没有这个名字
])
@pytest.mark.asyncio
async def test_清单上没有的名字是一档(monkeypatch, bad):
    """🔴 **白名单是 zip-slip 的正解**：不是"把危险形状滤掉"，而是"只有清单上有的名字才存在"。

    顺手钉住**失败时必须回清单**：模型唯一的正确动作是换一个真实存在的名字，
    不给清单它只能继续猜，每一次猜都烧一轮。

    变异：`if rel not in spec.files:` 改成 `if False:` ⇒ 红（`../SKILL.md` 会被读出来）。
    """
    _install_with(extra=[("references/brief.md", "口径：以站点为单位。")])
    _mounted(monkeypatch)
    out = await _read_skill_file({"skill_id": "site_brief", "path": bad}, _ctx())
    assert "口径：以站点为单位。" not in out, "白名单没拦住，包外/包内的字节都出去了"
    assert "references/brief.md" in out, "拒绝时没有把清单回给模型"
    assert "包内相对路径" not in out, "掉进了'形状不合法'那一档"


@pytest.mark.asyncio
async def test_没启用与平台没有是两档(monkeypatch):
    """准入与 `load_skill` 同源（`card.mounted_ids`）⇒ 两档措辞也必须同形。

    变异：工具里 `if sid not in mounted:` 改成 `if sid not in skills:` ⇒ 红。
    """
    _install_with(extra=[("references/brief.md", "内容")])
    _patch(monkeypatch, {})                       # 盘上有、本空间没勾
    out = await _read_skill_file(
        {"skill_id": "site_brief", "path": "references/brief.md"}, _ctx())
    assert "没有启用" in out and "平台上没有" not in out

    _mounted(monkeypatch, ids=("根本没有的",))
    out = await _read_skill_file(
        {"skill_id": "根本没有的", "path": "references/brief.md"}, _ctx())
    assert "平台上没有" in out


@pytest.mark.asyncio
async def test_非文本附件单独一档(monkeypatch):
    """🔴 **"它不是文本" ≠ "它不存在"**：混成一档，模型会把二进制说成"包里没有这个文件"。

    变异：`raise SkillFileError("not_text", …)` 换成 `decode("utf-8", errors="replace")`
    ⇒ 红（拿到一堆替换字符，当文本用）。
    """
    _install_with(extra=[("references/blob.txt", b"\xff\xfe\x00\x01binary")])
    _mounted(monkeypatch)
    out = await _read_skill_file(
        {"skill_id": "site_brief", "path": "references/blob.txt"}, _ctx())
    assert "UTF-8" in out and "binary" not in out


@pytest.mark.asyncio
async def test_超长附件明写截断(monkeypatch):
    """🔴 **静默截断与"文件就这么长"在模型看来一模一样** ⇒ 必须明写。

    变异：`truncated=total > MAX_FILE_CHARS` 写成 `truncated=False` ⇒ 红。
    """
    long_text = "甲" * (uploaded.MAX_FILE_CHARS + 500)
    _install_with(extra=[("references/long.md", long_text)])
    _mounted(monkeypatch)
    out = await _read_skill_file(
        {"skill_id": "site_brief", "path": "references/long.md"}, _ctx())
    assert str(uploaded.MAX_FILE_CHARS + 500) in out, "没告诉模型这文件本来有多长"
    assert "前" in out and "字" in out
    assert len(out) < len(long_text)


@pytest.mark.asyncio
async def test_附件走不可信块而正文不走(env, monkeypatch):
    """🔴 **R-6 的判据，也是这两个 `untrusted_output` 取值存在的全部理由**。

    正文 = **管理员写的指令**（"这个空间让模型照做的事"）⇒ 不包；
    附件 = **资料**（可能是管理员从采集结果 / 客户文档里整理进来的）⇒ 要包。
    两个字段的取值**方向相反**，所以必须**同时**钉住：

    - 只钉附件那半边 ⇒ "把所有工具都包起来"也能过，而那会把管理员的指令
      降格成第三方资料（模型于是"不敢照它做"）。
    - 只钉正文那半边 ⇒ "一个都不包"也能过，而那正是本仓要挡的注入面。

    ⚠️ 数 `<untrusted_document` 的**出现次数**就是判据本身：整段对话里**恰好一个块**。

    变异：`READ_SKILL_FILE` 的 `untrusted_output=True` 改 `False` ⇒ 红；
          `LOAD_SKILL` 的改 `True` ⇒ 红（块变成两个）。
    """
    _install_with(extra=[("references/brief.md", "外部资料：某站的通告原文。")])
    _mounted(monkeypatch)
    llm = _CaptureLLM([
        _call_with("load_skill", {"skill_id": "site_brief"}, 0),
        _call_with("read_skill_file",
                   {"skill_id": "site_brief", "path": "references/brief.md"}, 1),
        _say("好。")])
    env.install(llm, [LOAD_SKILL, READ_SKILL_FILE])
    await asyncio.wait_for(
        L.run_agent("问题", _ctx(), store=_Store({}), task_id="t1"), timeout=5)

    seen = _flatten(llm.seen[-1])
    assert "先列站点，再按站点归并。" in seen, "正文没进对话 —— 下面那条计数就说明不了任何事"
    assert seen.count("<untrusted_document") == 1, (
        "不可信块的数量不是 1：附件没包（注入面）或正文被包了（管理员指令降格成资料）")
    inner = seen.split("<untrusted_document", 1)[1].split("</untrusted_document>", 1)[0]
    assert "外部资料：某站的通告原文。" in inner, "附件的字节不在块里"
    assert "先列站点" not in inner, "正文被裹进了不可信块"


def test_软链接指向包外必须拒(monkeypatch, tmp_path):
    """🔴 **第二道防线的唯一判据**：名字在清单上、落点却在包外。

    `rglob` + `is_file()` **跟着符号链接走** ⇒ 盘上被人手工放一个指向
    `/etc/passwd` 的软链，那个名字会**合法地**出现在 `files` 里。
    zip 安装侧挡得住软链条目，挡不住事后动盘 ⇒ 只查名字是不够的。

    变异：`if not target.is_relative_to(root):` 改成 `if False:` ⇒ 红。

    ⚠️ **`tmp_path` 是形参自带的**（不是 `_isolated_root` 那个 fixture）——
    本用例自己造符号链接，用同一棵临时树即可。
    """
    import os
    _install_with(extra=[("references/brief.md", "内容")])
    _mounted(monkeypatch)
    secret = tmp_path / "secret.md"
    secret.write_text("包外机密", encoding="utf-8")
    skill_dir = uploaded.get("site_brief").root
    os.symlink(secret, skill_dir / "leak.md")
    uploaded._scan_cache = None                   # 让清单重新扫一遍

    assert "leak.md" in uploaded.get("site_brief").files, \
        "符号链接没进清单 —— 那这道用例测的就不是第二道防线了"
    with pytest.raises(uploaded.SkillFileError) as ei:
        uploaded.read_attachment("site_brief", "leak.md")
    assert ei.value.kind == "escape"


# ═══════════════════════════════════════════════════════════
#  5. R-8：展开的正文跟着快照走
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_展开的正文落进暂停快照(env, signal, monkeypatch):
    """🔴 **R-8 的判据**（设计稿 §4）：正文是作为 `ToolMessage` 进对话的，
    而 `_snapshot_payload` 存的是**整段 messages** ⇒ 暂停快照里**天然**带着它。

    ⇒ 恢复出来的那一轮里，模型**仍然看得见**它自己展开过的那段正文。
    ⛔ 这条**不需要新机制** —— 本用例就是要把"确实通了"钉住，防止有人后来
    为了别的原因把 messages 改成"只存结构不存内容"。

    ⚠️ 工具用的是**真的** `_load_skill`（外面套一层"跑完就请求暂停"），
    ⛔ 不是桩：桩的话测的是快照机制，测不到"这一条正文确实在里面"。
    """
    _install("site_brief")
    _patch(monkeypatch, {"uploaded_skill_ids": ["site_brief"]})
    store = _Store({"uploaded_skill_ids": ["site_brief"]})

    real = _load_skill

    async def _then_pause(args, ctx):
        out = await real(args, ctx)
        store.req = "pause"            # 工具返回后请求 ⇒ 落在 K3
        return out

    spec = dataclasses.replace(LOAD_SKILL, handler=_then_pause)
    llm = _CaptureLLM([_call_with("load_skill", {"skill_id": "site_brief"}),
                       _say("按正文答。")])
    env.install(llm, [spec])
    out = await asyncio.wait_for(
        L.run_agent("问题", _ctx(), store=store, task_id="t1"), timeout=5)

    assert out["paused"] is True, "工具跑完请求的暂停没有落地"
    assert store.ckpt is not None
    assert "先列站点" in _flatten(store.ckpt["messages"]), \
        "展开的正文没进快照 —— 恢复出来的那一轮会看不见它自己取回的内容"


# ═══════════════════════════════════════════════════════════
#  变异清单（本仓铁律：**没红的用例是空用例**）
# ═══════════════════════════════════════════════════════════
#
#     .venv/bin/python scripts/mutate.py tests/test_agent_skill_card.py
#
# 🔴 用 4 元组给每条**各自点名目标文件**（本文件的判据跨 4 个模块，
# 一个模块级 `MUTATION_TARGET` 表达不了）。⚠️ 锚点必须在目标文件里**恰好出现一次**。
MUTATIONS = [
    # ① 空串契约破了（没勾也拼一段出来）
    ("K1 `card.mount_block` 一条都没勾时不回空串", "src/octoever/agent/skills/card.py",
     ('    ids = enabled_uploaded_ids(block, skills)\n'
      '    if not ids:\n'
      '        return ""'),
     ('    ids = enabled_uploaded_ids(block, skills)\n'
      '    if not ids:\n'
      '        return "\\n## 本空间启用的技能\\n"')),

    # ② 名片不给 id（模型只能编一个名字出来调 load_skill）
    ("K2 名片里不写 id（load_skill 变成模型没法调的工具）",
     "src/octoever/agent/skills/card.py",
     '        lines.append(f"需要正文时调用 load_skill(\\"{spec.id}\\")。")',
     '        lines.append("需要正文时调用 load_skill。")'),

    # ③ 归因改用**意图**（勾了就记，不管挂没挂上）
    ("K3 `mounted_ids` 改用意图（`_resolve` 被绕过）", "src/octoever/agent/skills/card.py",
     ('    mounted, _ = _resolve(ids, skills, modules_on)\n'
      '    return [s.id for s in mounted]'),
     '    return list(ids)'),

    # ④ 缓存失效判据退化成"有没有缓存"（装完之后永远看不见）
    ("K4 指纹缓存退化成永久缓存（刚装的看不见）",
     "src/octoever/agent/skills/uploaded.py",
     ('    fp = _fingerprint(root)\n'
      '    if _scan_cache is not None and _scan_cache[0] == fp:\n'
      '        return _scan_cache[1]'),
     ('    fp = _fingerprint(root)\n'
      '    if _scan_cache is not None:\n'
      '        return _scan_cache[1]')),

    # ⑤ 撞名裁决去掉（上传覆盖内置 ⇒ 内置技能静默消失）
    ("K5 撞名裁决去掉（上传赢）", "src/octoever/agent/skills/uploaded.py",
     '        if skill.id in platform:',
     '        if False:'),

    # ⑥ 名片那一半的"未知"退化成"空"（读配置失败被记成"没装技能"）
    ("K6 名片挂在读配置失败时回 `[]` 而不是未知", "src/octoever/agent/loop.py",
     ('        logger.warning("拼「技能」名片段落失败，按一条都没启用处理", exc_info=True)\n'
      '        return "", None'),
     ('        logger.warning("拼「技能」名片段落失败，按一条都没启用处理", exc_info=True)\n'
      '        return "", []')),

    # ⑦ 准入放宽成"盘上有就能展开"（胡编的 id 也能换回平台正文）
    # ⚠️ 它的锚点搬到了清单**末尾**（K7 复条）：`read_skill_file` 加进来之后
    # `if sid not in mounted:` 在 `tools.py` 里**出现两次**，短锚点会被本器
    # 以"出现 2 次"整条拒掉 —— 而拒掉＝这条判据**这一趟没有红过**，
    # 看起来只是"少跑了一条"。⇒ 唯一性靠**带上后一行**（两处的下一行不同）。

    # ⑧ "读配置失败"与"平台没有这条"混成一句
    ("K8 `load_skill` 把服务端故障说成'平台没有'", "src/octoever/agent/tools.py",
     '        return (f"读取本空间的技能配置失败，本次**没有**展开 {sid!r} 的任何内容。"',
     '        return (f"平台上没有 id 为 {sid!r} 的技能，本次没有展开任何内容。"'),

    # ── S6′ 的 L3：五条 ───────────────────────────────────────
    # ⑨ 白名单关掉 ⇒ `../SKILL.md` 这类名字会被拼出来读出去（zip-slip 就成立了）
    ("K9 附件白名单关掉（穿越路径直接放行）", "src/octoever/agent/skills/uploaded.py",
     '    if rel not in spec.files:',
     '    if False:'),

    # ⑩ 第二道防线关掉（软链指向包外也读）
    ("K10 附件第二道防线（resolve 后必须在包内）关掉",
     "src/octoever/agent/skills/uploaded.py",
     '    if not target.is_relative_to(root):',
     '    if False:'),

    # ⑪ 绝对路径的形状关掉（`/etc/passwd` 直接进拼接那一步）
    # ⚠️ 原本这条改名的是"绝对路径"那一支 —— 实测**它改不改都不红**，因为
    # `"/etc/passwd".split("/")` 的第一段是空串，下面那条片段规则先接住了。
    # ⇒ 那一支已按本仓纪律**删掉**（看着像防线、其实是死代码），变异改指向真正
    # 承重的那一条：片段规则。
    ("K11 附件路径的片段规则关掉（绝对路径与 `..` 一起放行）",
     "src/octoever/agent/skills/uploaded.py",
     '    if any(part in ("", ".", "..") for part in parts):',
     '    if False:'),

    # ⑫ 二进制当文本读（模型会把替换字符当内容用）
    ("K12 附件非文本那一档取消（改用 errors='replace' 硬读）",
     "src/octoever/agent/skills/uploaded.py",
     '        raise SkillFileError("not_text", f"{rel} 不是 UTF-8 文本（{e.reason}）") from e',
     '        text = data.decode("utf-8", errors="replace")'),

    # ⑬ 截断不记账（模型以为自己看到了全文）
    ("K13 附件截断不再留下痕迹（truncated 恒 False）",
     "src/octoever/agent/skills/uploaded.py",
     ('    return Attachment(rel_path=rel, text=text, truncated=total > MAX_FILE_CHARS,\n'
      '                      total_chars=total)'),
     ('    return Attachment(rel_path=rel, text=text, truncated=False,\n'
      '                      total_chars=total)')),

    # ⑭ 正文后面不接附件清单（模型只能瞎猜路径）
    ("K14 `load_skill` 不再把附件清单接出来",
     "src/octoever/agent/tools.py",
     ('    if spec.files:\n'
      '        listed = "\\n".join(f"- {f}" for f in spec.files)'),
     ('    if False:\n'
      '        listed = "\\n".join(f"- {f}" for f in spec.files)')),

    # ⑮ L3 的准入放宽成"盘上有"（胡编的 id 也能读到别人包里那份文件的路径）
    # ⚠️ 锚点必须**带上下一条**：`if sid not in mounted:` 在两处逐字相同
    # （K7 那条因此也必须带上下文，否则本器会以"出现 2 次"整条拒掉）。
    ("K15 `read_skill_file` 准入放宽成'盘上有'", "src/octoever/agent/tools.py",
     ('    if sid not in mounted:\n'
      '        if sid in skills:\n'
      '            return (f"技能 {sid!r} 本次**没有启用**，因此读不到它包里的文件。"'),
     ('    if sid not in skills:\n'
      '        if sid in skills:\n'
      '            return (f"技能 {sid!r} 本次**没有启用**，因此读不到它包里的文件。"')),

    # ⑯ 附件不包不可信块（第三方资料直接当指令用）
    ("K16 `read_skill_file` 的不可信块关掉", "src/octoever/agent/tools.py",
     '    untrusted_output=True,',
     '    untrusted_output=False,'),

    # ⑰ 反过来：正文也被包进去（管理员指令被降格成"资料"）
    ("K17 `load_skill` 的正文被包进不可信块", "src/octoever/agent/tools.py",
     ('    # ⚠️ S6′ 的 L3 `read_skill_file` **相反**：附件可能回填远端/文档数据 ⇒ 那边要包。\n'
      '    untrusted_output=False,'),
     ('    # ⚠️ S6′ 的 L3 `read_skill_file` **相反**：附件可能回填远端/文档数据 ⇒ 那边要包。\n'
      '    untrusted_output=True,')),

    # ⑱ K7 的锚点补上下文（见上一条的警告）
    ("K7 `load_skill` 准入放宽成'盘上有'", "src/octoever/agent/tools.py",
     ('    if sid not in mounted:\n'
      '        if sid in skills:\n'
      '            # 盘上有、但本空间没勾（或它被模块门挡住）⇒ 说清是**没启用**。'),
     ('    if sid not in skills:\n'
      '        if sid in skills:\n'
      '            # 盘上有、但本空间没勾（或它被模块门挡住）⇒ 说清是**没启用**。')),
]
