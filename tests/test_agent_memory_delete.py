"""长期记忆**删除**（批 4）—— 两个入口一份实现（设计稿 §8.3）。

权威稿：`docs/agent-long-term-memory-design.md` §8.1（只做「清空」·落点在左栏）/
§8.3（删一条对话也连带）/ §3.1 第 3 条（残留态）。

🔴 本批最值钱的三条判据都是**静默**的：

1. **删对话时摘的是"来源"，⛔ 不是"那条记忆"** —— 一条记忆可能同时来自好几条会话
   （v2 判重之后**必然**如此）。做成"删对话就删记忆"会把**别的会话贡献的那部分**
   一起抹掉，而用户看到的是"我删的是那条对话，怎么别处的记忆也没了"。
2. **`_detach_memories("")` 一条都不能删** —— `None`（清空全部）与 `""`（无效输入）
   必须同形。认错一次 = **删一条对话静默清空这个人的全部记忆**。
   （`detach_sources` 自己挡了一道，本文件钉的是**调用点**那道 —— 两处任一处
   有人"顺手"归一成 `None`，这条就该红。）
3. **摘来源失败绝不能让删除本身失败** —— 对话**已经删成功**了，为记忆那一步回滚
   等于"点删除没反应"。残留态是 §3.1 已经预期的「来源已过期」，不是新缺口。

⚠️ 表由 `conftest._meta_db_session` 的 `Base.metadata.create_all` 建出来，
`_clean_meta_db` 每例前清空（同 `test_agent_memory_store.py`）。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.agent.conversation_store import AgentConversationStore
from octoever.agent.memory_store import AgentMemoryStore
from octoever.main import app

TENANT = "default"
USER = "alice"
OTHER = "bob"

CONV_A = "aaaaaaaaaaaa"
CONV_B = "bbbbbbbbbbbb"
CONV_C = "cccccccccccc"


# ═══════════════════════════════════════════════════════════
#  0. 夹具
# ═══════════════════════════════════════════════════════════

@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-agent-memory-del-0123456789"
    yield
    _config.settings.jwt_secret = ""


@pytest.fixture
def _user(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create("alice", "Alice@12345", TENANT, role="analyst")


@pytest.fixture
def _features(monkeypatch):
    """模块得是开的 —— 关着时端点是 403，测不到删除语义。"""
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features", lambda _tid: {"agent": True, "nl2sql": True})


def _client(user: str = USER) -> TestClient:
    from octoever.auth.jwt_handler import create_token
    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, TENANT, 'analyst')}"})


def _conv(user: str = USER, title: str = "") -> str:
    """真建一条会话行 —— `delete()` 要求那一行存在（不存在一律 `None`）。"""
    return AgentConversationStore(TENANT, user).create(title)


def _mem(user: str = USER) -> AgentMemoryStore:
    return AgentMemoryStore(TENANT, user)


def _contents(user: str = USER) -> list[str]:
    return sorted(r["content"] for r in _mem(user).list_for_user())


def _sources(user: str = USER) -> dict[str, list[str]]:
    """内容 → 来源列表（🔴 **保持列的原始顺序，⛔ 别在这里 `sorted`**）。

    ⚠️ 这里踩过一次：`sorted()` 会让来源按 uuid 的**字典序**排 ⇒
    插入顺序是 `[a, b]` 还是 `[b, a]` 变成**逐进程随机**的
    ⇒ 用例约 2/3 的跑法会红，且**只在整文件跑时**红、单跑必绿。
    """
    return {r["content"]: list(r["source_conversation_ids"])
            for r in _mem(user).list_for_user()}


def _seed(content: str, conv: str, user: str = USER) -> None:
    """v1 的常规播种：一条记忆、**一个**来源。"""
    assert _mem(user).add(content, conversation_id=conv), f"播种失败：{content!r} @ {conv}"


def _seed_shared(content: str, *convs: str, user: str = USER) -> None:
    """**一条记忆挂多个来源** —— 直接建行，⛔ 不走 `add()`。

    🔴 为什么必须直建：v1 的 `add()` 判重命中就 `return False`，**不合并来源**
    （合并是 v2 的事，`memory_store.py:172-174` 那段注释明写）。
    ⇒ v1 里每一行**恰好一个**来源，于是"摘来源"与"删条目"这两种实现
    **在 v1 的数据上表现完全一样** —— 一条 seed 若只有单来源，
    ⛔ 根本区分不出 §8.3 点名要挡的那个错（"删对话顺手删光那条记忆"）。
    这个多来源行就是让那条判据**能被证伪**的唯一装置；
    它的形状从第一天起就在 schema 里（`source_conversation_ids` 是列表）。
    """
    import uuid
    from datetime import datetime

    from octoever.agent.memory_store import content_hash
    from octoever.models.agent_memory import AgentMemory as MemModel
    from octoever.models.base import get_meta_session

    text = content.strip()
    now = datetime.now()  # noqa: DTZ005 —— 同 add()，秒级朴素本地时间
    session = get_meta_session()
    try:
        session.add(MemModel(
            id=uuid.uuid4().hex[:12], tenant_id=TENANT, username=user,
            content=text, content_hash=content_hash(text),
            source_conversation_ids=list(convs), source_turn_seq=0,
            created_at=now, updated_at=now,
        ))
        session.commit()
    finally:
        session.close()


# ═══════════════════════════════════════════════════════════
#  1. 删一条对话 ⇒ 连带摘来源（§8.3 前半）
# ═══════════════════════════════════════════════════════════

def test_delete_conversation_detaches_only_its_sources():
    """🔴 本批的核心：删 `CONV_A` ⇒
    只来自 A 的那条**真删**；A+B 共有的那条**活下来、来源只剩 B**。
    变异：把"摘来源"写成"删条目" ⇒ 第二条整条消失 ⇒ 变红。"""
    a, b = _conv(), _conv()
    _seed("只在 A 里说过的事", a)
    _seed_shared("A 和 B 都说过的事", a, b)
    assert _sources()["A 和 B 都说过的事"] == [a, b]

    assert AgentConversationStore(TENANT, USER).delete(a) == 0

    assert _contents() == ["A 和 B 都说过的事"], "只来自 A 的记忆没有被真删"
    assert _sources()["A 和 B 都说过的事"] == [b], \
        "共有的那条被整条删了（或来源没摘干净）—— 别的会话贡献的那部分被一起抹掉了"


def test_delete_conversation_leaves_other_conversations_alone():
    """反面证伪：上面那两条掉得掉得对，不是因为"删对话把记忆全清了"。"""
    a, c = _conv(), _conv()
    _seed("C 的事", c)
    _seed("A 的事", a)
    AgentConversationStore(TENANT, USER).delete(a)
    assert _contents() == ["C 的事"], "删 A 波及了 C 的记忆"


def test_delete_missing_conversation_touches_no_memories():
    """🔴 `delete()` 返回 `None`（不存在 / 不归你）⇒ 记忆**一条都不许动**。
    变异：把 `_detach_memories` 挪到 `if row is None` 的**前面** ⇒ 变红
    —— 那正是"猜一个 id 就能清掉别人记忆来源"的形状。"""
    # ① **来源已过期**（§3.1 第 3 条）：会话行被 TTL 清掉了，记忆还挂着那个 id
    ghost = "deadbeefcafe"
    _seed("A 的事", ghost)
    assert AgentConversationStore(TENANT, USER).delete(ghost) is None
    assert _contents() == ["A 的事"], \
        "会话行都不在了，删它却动了记忆 —— 猜一个 id 就能清掉来源"

    # ② 不存在的 id
    assert AgentConversationStore(TENANT, USER).delete("no-such-conv") is None
    assert _contents() == ["A 的事"]

    # ③ 别人的会话：`theirs` **确实是**别人某条记忆的来源 ⇒ 上面对「不归我」的那道
    #    `row is None` 判断必须真的挡住，否则这里会把别人的来源摘掉
    theirs = _conv(OTHER)
    _seed("别人的事", theirs, user=OTHER)
    assert AgentConversationStore(TENANT, USER).delete(theirs) is None
    assert _contents(OTHER) == ["别人的事"], "删别人的会话摘到了别人的记忆来源"


def test_delete_is_scoped_to_the_caller():
    """作用域 = `(tenant, user)` 双条件：① 删不到别人的会话；
    ② 删自己的会话时，⛔ 动不了别人挂在**同一个 id 串**上的记忆。"""
    mine = _conv(USER)
    _seed("我的事", mine)
    _seed("别人的事", mine, user=OTHER)   # 巧合同一个 id 串（不同租户/用户的行）

    AgentConversationStore(TENANT, USER).delete(mine)
    assert _contents(USER) == []
    assert _contents(OTHER) == ["别人的事"], "删我的会话动到了别人的桶"


# ═══════════════════════════════════════════════════════════
#  2. 🔴 `""` ≠ `None`（调用点那道） / 失败不外抛
# ═══════════════════════════════════════════════════════════

def test_empty_source_id_clears_nothing():
    """🔴🔴 空串是**无效输入**，不是"清空全部"。

    ⚠️ 本条的判据是**复合不变量**（两个入口一起看），它**不单独证明调用点那道守卫**
    —— 见下面 `test_call_site_guards_empty_string` 的说明，那里写清了为什么。
    """
    _seed("A 的事", CONV_A)
    AgentConversationStore(TENANT, USER)._detach_memories("")
    assert _contents() == ["A 的事"], "空串被当成 `None` ⇒ 静默清空了全部记忆"


def test_call_site_guards_empty_string():
    """🔴 调用点那道 `if not conv_id: return` —— **只能用结构判据钉**，且有话直说。

    ⚠️ 为什么不能靠行为判据：把它删掉之后，`detach_sources("")` **自己也有守卫**
    （`memory_store.py` 里那条，"空串 ≠ None"），于是行为**一模一样**
    ——「删了这道守卫，用例照样绿」。那是一条**看起来在守、其实守不住**的用例
    （假绿陷阱 #25 的同族：判据落在了一个它根本碰不到的机制上）。

    所以这里改成读源码：`_detach_memories` 的**函数体里必须有**一条
    以 `conv_id` 的**假值为条件**的提前返回。
    ⇒ 谁把它删了、或写成 `if conv_id is None`（正好反过来）⇒ 这条变红。

    🔴 这道守卫本身**不是冗余**：`detach_sources` 的 `None` = 清空全部，
    而 `delete()` 这一侧一旦有人"顺手"把空串归一成 `None`，
    **删一条对话就会静默清空这个人的全部记忆**。两层都挡，是因为这一刀太贵。
    """
    import ast
    from pathlib import Path

    src = (Path(__file__).resolve().parent.parent
           / "src" / "octoever" / "agent" / "conversation_store.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.walk(ast.parse(src))
              if isinstance(n, ast.FunctionDef) and n.name == "_detach_memories")

    guards = []
    for stmt in fn.body:
        if not isinstance(stmt, ast.If):
            continue
        test = ast.unparse(stmt.test)
        # 提前返回：body 里第一件事就是 `return`
        if stmt.body and isinstance(stmt.body[0], ast.Return) and "conv_id" in test:
            guards.append(test)
    assert guards, (
        "`_detach_memories` 里没有以 `conv_id` 为条件的提前返回 —— "
        "空串会一路递到 `detach_sources`（它把 `None` 当『清空全部』）")
    assert not any("is None" in g for g in guards), (
        f"守卫写反了：{guards} —— `is None` 恰好放行空串、拦住 `None`，语义与红线相反")


def test_detach_failure_does_not_fail_the_delete(monkeypatch):
    """🔴 记忆那一步炸了，对话**必须仍然删掉**（它已经提交了）。

    判据刻意不是"没抛异常"：这里断言**对话真的没了** ——
    即"摘来源跑在 commit 之后"。变异：把 `_detach_memories` 挪进
    `try` 里（提交前）⇒ 异常被 `except` 吞进 rollback 分支 ⇒ 对话还在 ⇒ 变红。
    """
    a = _conv()
    _seed("A 的事", a)

    class _Boom:
        def __init__(self, *_a, **_kw):
            raise RuntimeError("记忆库挂了")

    # `_detach_memories` 内部是**懒导入** ⇒ patch 模块属性即可生效。
    monkeypatch.setattr("octoever.agent.memory_store.AgentMemoryStore", _Boom)

    assert AgentConversationStore(TENANT, USER).delete(a) == 0
    # 对话确实删了（不是"抛出去被上层看见"）
    assert AgentConversationStore(TENANT, USER).delete(a) is None
    # 残留态：记忆还在。这是 §3.1 第 3 条预期的「来源已过期」，不是缺口 ——
    # 它仍能被「清空我的记忆」够到（下面第 3 节）。
    assert _contents() == ["A 的事"]


# ═══════════════════════════════════════════════════════════
#  3. 「清空我的记忆」端点（§8.1 方案 B）
# ═══════════════════════════════════════════════════════════

def test_clear_endpoint_empties_the_bucket(_user, _features):
    _seed("甲", CONV_A)
    _seed("乙", CONV_C)
    _seed_shared("丙", CONV_A, CONV_B)
    r = _client().delete("/api/v1/agent/memories")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["deleted"] == 3, f"清空后回报的真删条数不对：{body}"
    assert body["detached"] == 4, f"摘掉的来源数不对（1+1+2）：{body}"
    assert _contents() == []


def test_clear_endpoint_is_scoped_to_the_caller(_user, _features):
    """🔴「清空**我的**」不是一个可以指定对象的动作 —— 别人的桶必须毫发无伤。"""
    _seed("我的", CONV_A)
    _seed("别人的", CONV_A, user=OTHER)
    assert _client().delete("/api/v1/agent/memories").status_code == 200
    assert _contents() == []
    assert _contents(OTHER) == ["别人的"], "清空波及了别人的记忆"


def test_clear_endpoint_on_empty_bucket_reports_zero(_user, _features):
    """一条都没有时如实回报 `0` —— 前端据此说「本来就没有」而不是「已清空」
    （一律说"已清空"是句没有信息量的假话）。"""
    body = _client().delete("/api/v1/agent/memories").json()
    assert body == {"deleted": 0, "detached": 0}


def test_clear_endpoint_ignores_request_params(_user, _features):
    """🔴 身份只认服务端：query 里塞 `username=别人` 一律不读
    （同 `/cost/my-usage` 的 v0.94 红线）。"""
    _seed("我的", CONV_A)
    _seed("别人的", CONV_A, user=OTHER)
    r = _client().delete("/api/v1/agent/memories",
                         params={"username": OTHER, "tenant": "other"})
    assert r.status_code == 200
    assert _contents() == []
    assert _contents(OTHER) == ["别人的"], "query 里的 username 被读进去了"


def test_clear_endpoint_audits_without_content(_user, _features, monkeypatch):
    """🔴 进审计（用户主动删**长期留存**且不可恢复的数据），
    但 ⛔ **不带任何记忆正文** —— 正文是从问句里提炼的业务口径，
    **审计的可见范围比内容宽**（同删会话不记 `title` 的判例）。

    变异：① 去掉 `audit(...)` ⇒ 变红；② detail 里加上正文 ⇒ 变红。
    """
    _seed("用户的内部口径是 dwd_case_detail", CONV_A)
    import octoever.utils.audit_log as AuditMod

    seen: list[tuple] = []
    monkeypatch.setattr(AuditMod, "audit",
                        lambda user, action, detail, ip="": seen.append((user, action, detail, ip)))

    assert _client().delete("/api/v1/agent/memories").status_code == 200

    assert len(seen) == 1, "清空记忆没进审计"
    user, action, detail, _ip = seen[0]
    assert user == USER
    assert "记忆" in action
    assert "删除条目=1" in detail and "摘掉来源=1" in detail
    assert "dwd_case_detail" not in detail, "审计里带了记忆正文"


def test_clear_endpoint_is_gated_by_the_module(_user, monkeypatch):
    """模块关掉 ⇒ 403（`_GATE` 真的挂在这条新路由上，不是"忘了挂"）。
    变异：去掉 `dependencies=_GATE` ⇒ 变红。"""
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features", lambda _tid: {"agent": False, "nl2sql": True})
    assert _client().delete("/api/v1/agent/memories").status_code == 403
