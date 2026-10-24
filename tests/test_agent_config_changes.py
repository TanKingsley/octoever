"""批 14b · 变更记录表 —— §6 的 **V8 / V9 / V10 / V11** 四条判据 + 变异。

设计稿 ⇒ `docs/archive/agent-closed-loop-design.md` §4.5（形状与写点）· §6（装置）。

**本文件只钉后端那四条**：V12（归并顺序）在 `frontend-agent/checks/`，
它断的是**前端**那份归并实现，这里是 Python 面，⛔ 测不了它。

## 这张表的读者决定这四条判据

`agent_config_changes` 的读者只有一个问题：**"这两次回放之间改了什么"**。
它补的是时间线的**尾端**（改了、还没跑回放的那一次）。
⇒ 四条判据分别对应它唯一会骗人的四种方式：

| # | 骗法 | 判据 |
|---|---|---|
| V8 | 记一堆**没改的**"变更" ⇒ 真事件淹没在噪声里 | 变了才记 |
| V9 | 记不上就**把保存也搞挂** ⇒ 用户以为配置没保存 | 记录失败不阻断保存 |
| V10 | `NULL`（读不出）与 `[]`（知道、没勾）**混成一句** | 三态分得开 |
| V11 | 把**正文**抄进表 ⇒ 造出第二份真值、且它一定会漂 | 正文不进表 |
"""

from __future__ import annotations

import pytest

from octoever.agent import config_changes
from octoever.models.base import get_meta_session
from tests.test_agent_config_api import JWT_SECRET, _tenant
from tests.test_agent_skill_upload import _zip

# 变异清单（批 14b 后端四条）：tests/test_agent_config_changes.py
# 🔴 原文必须在目标文件里**恰好出现一次**（`count(old) == 1`）—— 装置会拒掉不唯一的锚。
# ⚠️ **五元组** `(名字, 目标文件, 原文, 新文, 钉的用例)`：本文件一条变异打两个目标文件。


@pytest.fixture(autouse=True)
def _skill_samples(install_skill_samples):
    """本文件**自带样本** —— 出厂「方案 / 流程」注册表自 2026-10-05 起为空。

    见 `docs/archive/agent-skills-removal-plan.md` §0.5（只删内容、留机制）：机制一行未动，
    只是样本不再借生产注册表 —— 测的仍是同一套机制。
    """


MUTATIONS = [
    # ══ V8：变了才记 ══
    ('C1 无条件落行（每次保存都写一条"变更"，哪怕一个字节都没变）',
     'src/octoever/agent/config_changes.py',
     ('    if before == after:\n'
      '        # ⚠️ `None == None` 也走这里：调用方两次都观测不到 ⇒ 无从判断变没变\n'
      '        # ⇒ **不记**（记一条"不知道变成不知道"是纯噪声）。\n'
      '        return True\n'),
     '',
     'tests/test_agent_config_changes.py::test_V8_没变就不落行_连点两次只留一行'),
    # ══ V9：记录失败不阻断保存 ══
    ('C2 `safe_record` 不再兜底（`record` 一旦抛，保存跟着 500）',
     'src/octoever/agent/config_changes.py',
     ('    try:\n'
      '        return record(**kw)\n'
      '    except Exception:\n'
      '        logger.warning("记录配置变更时抛出未预料的异常 —— 保存本身不受影响",\n'
      '                       exc_info=True)\n'
      '        return False\n'),
     '    return record(**kw)\n',
     'tests/test_agent_config_changes.py::test_V9_记录炸了保存照样成功'),
    ('C3 写点绕过 `safe_record`，直接调 `record`',
     'src/octoever/api/routes_agent.py',
     '        out["change_logged"] = _changes.safe_record(',
     '        out["change_logged"] = _changes.record(',
     'tests/test_agent_config_changes.py::test_V9_记录炸了保存照样成功'),
    # ══ V10：三态 ══
    ('C4 读侧把"之前没有"归一成空表（`NULL` 与 `[]` 从此分不开）',
     'src/octoever/agent/config_changes.py',
     ('        return [{"id": r.id, "kind": r.kind, "target": r.target,\n'
      '                 "before": r.before, "after": r.after,\n'
      '                 "created_at": r.created_at} for r in rows]'),
     ('        return [{"id": r.id, "kind": r.kind, "target": r.target,\n'
      '                 "before": r.before if r.before is not None else [],\n'
      '                 "after": r.after if r.after is not None else [],\n'
      '                 "created_at": r.created_at} for r in rows]'),
     'tests/test_agent_config_changes.py::test_V10_三态分得开'),
    # ══ V11：正文不进表 ══
    ('C5 写点改记**正文**而不是归因值（造出第二份真值）',
     'src/octoever/admin/agent_skill_routes.py',
     '        target=skill.id, before=before, after=uploaded.attributed_version(skill))',
     '        target=skill.id, before=before, after=skill.body)',
     'tests/test_agent_config_changes.py::test_V11_正文不进表'),
    # ══ 平台级那几条必须一并回（`list_changes` 的 `in_`）══
    ('C6 读侧只筛本空间（平台级的 skill_body 变更从此**在所有空间都看不见**）',
     'src/octoever/agent/config_changes.py',
     '                .filter(AgentConfigChange.tenant_id.in_([tenant_id, PLATFORM]))',
     '                .filter(AgentConfigChange.tenant_id == tenant_id)',
     'tests/test_agent_config_changes.py::test_平台级变更对本空间可见'),
]

BASE = "/api/v1/agent/config"

#: 上传面用的空间（`_skill_client` 的 token 落在 `default` 上）。
_SKILL_TENANT = "default"


# ═══════════════════════════════════════════════════════════
# 装置
# ═══════════════════════════════════════════════════════════

def _rows(tenant_id: str | None = None, *, kind: str | None = None) -> list:
    """直接读表（⛔ 不走被测的那条读面 —— 否则 V8 的"没多一行"会被读面的 bug 一起骗过）。"""
    from octoever.models.agent_eval import AgentConfigChange

    session = get_meta_session()
    try:
        q = session.query(AgentConfigChange)
        if tenant_id is not None:
            q = q.filter(AgentConfigChange.tenant_id == tenant_id)
        if kind is not None:
            q = q.filter(AgentConfigChange.kind == kind)
        return q.all()
    finally:
        session.close()


def _authed(tid: str, user: str, role: str = "admin"):
    """造一个**已鉴权**的客户端，并且**每次都把用户行建出来**。

    🔴 不能借 `test_agent_config_api._token`：它把 token 按 `(用户名, 角色)` **缓存**，
    而 conftest 的 `_clean_meta_db` 是 **autouse、每个用例前清空所有 meta 表**
    ⇒ 第二个用例拿到的是**缓存 token**，而用户行已经被清掉了，鉴权回 **401
    "User no longer exists"** —— 那个 401 会让断言看到的现象**完全不是这条用例要测的东西**
    （我第一版就是这么写的，V9 当场报 401）。
    """
    from fastapi.testclient import TestClient

    import octoever.config as _config
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    _config.settings.jwt_secret = JWT_SECRET
    UserStore().create(user, "Chg@12345", tid, role=role)
    return TestClient(app, headers={
        "Authorization": f"Bearer {create_token(user, tid, role)}"})


@pytest.fixture
def _cfg(tid: str = "chg_tenant"):
    """一个**独立空间**的已鉴权客户端（库是 session 级共享的 ⇒ 必须自己开一个空间，
    ⛔ 不能借 `default` —— 那样"多了一行"会被别的用例写进去的行冲掉）。"""
    _tenant(tid)
    return _authed(tid, f"chg_{tid}")


def _put(c, payload: dict):
    return c.put(BASE, json=payload)


# ═══════════════════════════════════════════════════════════
# V8 · 🔴 变了才记
# ═══════════════════════════════════════════════════════════

def test_V8_没变就不落行_连点两次只留一行(_cfg):
    """`before == after` ⇒ **不落行**；连点两次保存只留一行。

    🔴 判据的两侧都要有（只测"多了一行"那半边的用例，一个**无条件落行**的实现
    也能过）：
    · 后半：真变了一次 ⇒ **必须**多一行（否则整张表恒空，"没变就不记"变成空话）；
    · 前半：再点一次**一模一样**的 ⇒ **一行都不许多**。
    """
    tid = "chg_tenant"
    n0 = len(_rows(tid))
    r = _put(_cfg, {"skill_ids": ["data_qa"]})
    assert r.status_code == 200, r.text
    assert r.json().get("change_logged") is True
    n1 = len(_rows(tid))
    assert n1 == n0 + 1, "真变了一次，必须留下恰好一行"

    # 🔴 一模一样地再点一次 —— 这是管理员最常见的动作（点完不确定就再点一次）
    r2 = _put(_cfg, {"skill_ids": ["data_qa"]})
    assert r2.status_code == 200, r2.text
    assert r2.json().get("change_logged") is True   # "成功且无需新增"，⛔ 不是失败
    assert len(_rows(tid)) == n1, "没变却多记了一行 ⇒ 时间线上出现一个**假事件**"


# ═══════════════════════════════════════════════════════════
# V9 · 🔴 记录失败不阻断保存
# ═══════════════════════════════════════════════════════════

def test_V9_记录炸了保存照样成功(_cfg, monkeypatch):
    """`record` **抛异常**时：配置仍保存成功，且响应**如实**带"没记上"的键。

    🔴 为什么要造一个"抛异常"的 `record`：`record` 自己**绝不抛**是它给的保证，
    而本条钉的是**调用方**的保证 —— `record` 里任何**未预料的**异常
    （将来加的一行有 `NameError` / 库层换了个会抛的驱动）都⛔ 不许把
    "技能存不上 / 配置保存 500"这种后果送给用户。

    ⚠️ **响应键也要检**：只断言 200 的话，一个"记录失败就静默吞掉"的实现全绿 ——
    而吞掉之后"时间线上为什么少一段"就没有任何答案了（先例 `snapshot_saved`）。
    """
    tid = "chg_tenant"
    before_n = len(_rows(tid))

    def _boom(**_kw):
        raise RuntimeError("模拟：记录这一层自己炸了")

    monkeypatch.setattr(config_changes, "record", _boom)

    r = _put(_cfg, {"skill_ids": []})
    assert r.status_code == 200, f"记录失败把保存带下去了：{r.text}"
    assert r.json().get("change_logged") is False, "失败了却回吐成成功"
    # 保存**真的**生效了（⛔ 不是"200 但其实没写"）。
    # ⚠️ 直接读 store，⛔ 不走 `GET /agent/config`：那条读面在模块闸门关掉时
    # 回吐的形状不同（少 `skill_ids`），断言会变成"因为别的原因通过"的空用例。
    from octoever.utils.agent_config_store import get_agent_config_store

    stored = config_changes.selection_of(
        get_agent_config_store().scenarios_block(tid))
    assert stored == [], "保存没生效（记录失败把保存带下去了）"
    # 而变更行**确实**没记上 —— 这一侧也要有，否则"记录"整个不执行也全绿
    assert len(_rows(tid)) == before_n


# ═══════════════════════════════════════════════════════════
# V10 · 三态：`NULL`（观测不到）/ `[]`（知道、没勾）/ 有值
# ═══════════════════════════════════════════════════════════

def test_V10_三态分得开(_cfg):
    """`before` / `after` 的三种形状在读面上**必须分得开**。

    · `NULL` = **之前观测不到**（技能没装过 / 盘上读不出）；
    · `[]` = **知道，而且一条都没勾**；
    · 有值 = 观测到的那份。

    🔴 归一成 `[]` 的后果：一条"**装载了**一条技能"的记录会读成
    "之前勾选是空的" —— 而"没装过"与"装了但没勾"在处置上完全相反
    （一个去查上传记录，一个去查勾选）。
    """
    tid = "chg_tenant"
    # ⚠️ **自己播数据**，⛔ 不能指望 V8 那条用例留下的行：conftest 的 `_clean_meta_db`
    # 是 autouse、**每个用例前清空所有 meta 表**（第一条我这么依赖过，当场空了）。
    assert config_changes.safe_record(
        tenant_id=tid, kind=config_changes.KIND_SKILL_BODY,
        target="chg_three_state", before=None, after="1.0.0+deadbeef") is True
    assert config_changes.safe_record(
        tenant_id=tid, kind=config_changes.KIND_SKILLS_ENABLED,
        target="", before=[], after=["data_qa"]) is True

    got = {c["target"]: c for c in config_changes.list_changes(tid)}
    # 🔴 `is None` 而**不是** `not c["before"]` —— 后者对 `None` 与 `[]` 都为真，
    # 而那正是这条判据要分开的两件事。
    assert got["chg_three_state"]["before"] is None
    assert got["chg_three_state"]["after"] == "1.0.0+deadbeef"
    # 另一半：**空表要照回 `[]`**（⛔ 不许因为"假值"就被写成 `None`）
    empty_before = [c for c in config_changes.list_changes(tid)
                    if c["kind"] == config_changes.KIND_SKILLS_ENABLED
                    and c["before"] == []]
    assert empty_before, "`[]`（知道、一条都没勾）被读没了 —— 三态塌成一态"


# ═══════════════════════════════════════════════════════════
# V11 · 🔴 正文绝不进表
# ═══════════════════════════════════════════════════════════

#: 一段**一眼认得出来**的正文。⚠️ 必须是合法 `SKILL.md` 正文（会被解析、会落盘）。
_SECRET_BODY = "这一段是用来钉「正文不进表」的探针正文 ZZZQ_PROBE_ZZZQ"


@pytest.fixture
def _skill_root(monkeypatch, tmp_path):
    """把上传的落盘根目录重定向到临时目录（同 `test_agent_skill_upload.py`）。

    🔴 **不重定向就会往真实的 `data/default/skills/` 里写**（线上数据目录，
    且落在 `/admin/backup` 的作用域里）。
    """
    import octoever.config as _cfgmod
    from octoever.agent.skills import uploaded

    monkeypatch.setattr(_cfgmod.Settings, "project_root", property(lambda self: tmp_path))
    uploaded._scan_cache = None
    yield tmp_path
    uploaded._scan_cache = None


def _skill_client(user: str = "chg_root"):
    """上传面（`default` 空间、超管）。⚠️ 同 `_authed`：用户行**每次**都要建。"""
    return _authed(_SKILL_TENANT, user, role="super_admin")


def test_V11_正文不进表(_skill_root):
    """🔴 表里**没有**整份正文 —— 只记归因值（`版本号+内容摘要前 8 位`）。

    盘是唯一真值。把几万字抄进库里等于造出**第二份真值**，而它一定会与盘漂开
    （改了盘没记录、`restore` 换了盘没记录）—— 而且**漂了看不出来**。

    ⚠️ **两侧都要有**：只断言"表里没有那段正文"的话，一个**根本不记**的实现也全绿
    ⇒ 必须同时断言"那一行**在**，且它的值短得像一个归因值"。
    """
    c = _skill_client()
    md = (f"---\nid: chg_probe\nname: 探针\ndescription: 钉正文不进表\n"
          f"version: 1.0.0\n---\n\n{_SECRET_BODY}")
    r = c.post("/api/v1/admin/agent/skills/upload",
               files={"file": ("a.zip", _zip([("SKILL.md", md)]))})
    assert r.status_code == 200, r.text
    assert r.json().get("change_logged") is True

    rows = [x for x in _rows(config_changes.PLATFORM,
                             kind=config_changes.KIND_SKILL_BODY)
            if x.target == "chg_probe"]
    assert rows, "上传成功却**一行都没记** —— 那这一侧是空用例"
    assert len(rows) == 1
    after = rows[0].after
    # 形状：`<版本号>+<摘要前 8 位>` ⇒ 远短于正文
    assert isinstance(after, str) and after.startswith("1.0.0+")
    assert len(after) <= 32, f"这个值长得不像归因值：{after!r}"
    # 🔴 正文那两个特征串一个都不许出现（`_SECRET_BODY` + 它的名字）
    assert "ZZZQ_PROBE_ZZZQ" not in (after or "")
    assert _SECRET_BODY not in (after or "")
    # 而它**确实**落了盘（⛔ 不是"正文丢了所以表里没有"）
    from octoever.agent.skills import uploaded as _up

    assert (_up.skills_root() / "chg_probe" / "SKILL.md").read_text(encoding="utf-8")


# ═══════════════════════════════════════════════════════════
# 平台级那几条必须**对本空间可见**（`list_changes` 的 `in_`）
# ═══════════════════════════════════════════════════════════

def test_平台级变更对本空间可见(_cfg):
    """`skill_body` 那些行的 `tenant_id` 是**平台级哨兵**（空串），
    而读面按**本空间**过滤 ⇒ 那一个 `in_` 就是"它到底看不看得见"的全部。

    🔴 漏了它**没有任何红灯**：表现只是"时间线短了一截"，
    与"确实没改过"长得一模一样 —— 而这张表存在的唯一理由就是补那一截。
    """
    tid = "chg_tenant"
    assert config_changes.safe_record(
        tenant_id=config_changes.PLATFORM, kind=config_changes.KIND_SKILL_BODY,
        target="chg_platform_visible", before=None, after="1.0.0+cafebabe") is True

    seen = [c for c in config_changes.list_changes(tid)
            if c["target"] == "chg_platform_visible"]
    assert seen, "平台级的正文变更在本空间的时间线上看不见 —— 那张表就白建了"
    # ⚠️ 而**别的空间的**私有勾选变更**不许**串进来（这个 `in_` 是白名单，不是放开）
    assert config_changes.safe_record(
        tenant_id="chg_other_tenant", kind=config_changes.KIND_SKILLS_ENABLED,
        target="", before=[], after=["data_qa"]) is True
    assert not [c for c in config_changes.list_changes(tid)
                if c["target"] == "chg_other_tenant"]


# ═══════════════════════════════════════════════════════════
# 形状 · 两条腿同构（模型 vs 迁移，⛔ 不跑 alembic 那套重装置）
# ═══════════════════════════════════════════════════════════

def test_变更表的索引写在模型上():
    """🔴 索引必须写在**模型**的 `__table_args__` 里（⛔ 别只写在迁移里）。

    理由与 `ensure_agent_eval_tables` 那段逐字相同：兜底腿走 `__table__.create`
    （自动带索引），而**只写在迁移里**的索引对走兜底的库**永远不存在** ——
    那些库的查询会全表扫，而这件事**没有任何症状**（只是慢）。
    """
    from octoever.models.agent_eval import AgentConfigChange

    names = {i.name for i in AgentConfigChange.__table__.indexes}
    assert "ix_agent_config_changes_tenant_created" in names
    assert AgentConfigChange.__tablename__ == "agent_config_changes"


def test_兜底腿把它算进去了():
    """`ensure_agent_eval_tables` 的 tuple 里**必须有**这张表。

    ⚠️ 判据是**行为**（`created` 列表里出现它的名字），⛔ 不是去 grep 那行源码：
    本表的名字**不带** `agent_eval_` 前缀，所以"照着前缀看对不对"这个直觉在这里
    是错的 —— 而这正是它容易被漏掉的原因。
    """
    from sqlalchemy import create_engine

    from octoever.models.base import Base
    from octoever.models.utilities import ensure_agent_eval_tables

    engine = create_engine("sqlite:///:memory:")
    # ⚠️ 先把**别的**表建出来、独独留下这张 —— 否则 `ensure_*` 会因为
    # "都已经在了"而回一个空列表，断言 `in` 就恒假（那是**反着**的假绿）。
    names = {t.name for t in Base.metadata.sorted_tables}
    assert "agent_config_changes" in names, "模型没进 `Base.metadata`"
    for t in Base.metadata.sorted_tables:
        if t.name != "agent_config_changes":
            t.create(engine)
    created = ensure_agent_eval_tables(engine)
    assert "agent_config_changes" in created
    # 幂等：再跑一次不许重复建（也不许抛）
    assert "agent_config_changes" not in ensure_agent_eval_tables(engine)
    # 🔴 索引也要**真的**建出来（走的是模型那条腿，不是迁移那条）
    from sqlalchemy import inspect as sa_inspect

    idx = {i["name"] for i in sa_inspect(engine).get_indexes("agent_config_changes")}
    assert "ix_agent_config_changes_tenant_created" in idx
