"""空间注销的级联删记忆（2026-10-06，设计稿 §13d）。

权威稿：`docs/archive/agent-long-term-memory-design.md` §13d。本批补的是 v1 留下的一条 **孤儿**：
`tenants` 那一行被删掉之后，`agent_memories` 里属于它的行**原样留着**，全仓没有任何地方删。
危害当初写成"永久垃圾"，加向量之后升级成**串数据** —— 空间 id 一旦被复用
（本仓的空间 id 是管理员自定义的短串，不是不可猜的 uuid），新空间会**召回**上一个空间的记忆。

🔴 这批的判据几乎全是**静默**的，所以用例都盯着"删错了"而不是"删掉了"：

1. **删太宽**（没带 `tenant_id` 条件）⇒ 一次注销抹掉全平台记忆，**没有红灯**；
2. **删太窄**（顺手复用了 `_active`）⇒ v2 那些被替换的行（`superseded_by` 非空）留下来，
   正是"空间没了但记忆还在"；
3. **空 `tenant_id` 不清任何东西** —— `""` 在 `memory_store` 里是一个**真实的桶**
   （同租户所有取不到用户名的调用者共用），把它当"没有作用域"就会**一次删掉共享桶**。
   本仓在这条上栽过一次（`notification_channels` 的 `owner_user_id` **空串非 NULL**）；
4. **空间还在就删** —— 有用户的租户 `delete()` 返回 `False`，而记忆**必须先活下来**；
5. **没接线** —— `purge_*` 写好了、`TenantStore.delete()` 没调它，是最容易发生的一种：
   两个函数都有用例、都绿，级联一次都没跑过。
"""

from __future__ import annotations

import pytest

from octoever.agent.memory_index import COLLECTION_NAME, MemoryIndex, purge_tenant as purge_vectors
from octoever.agent.memory_store import AgentMemoryStore, purge_tenant as purge_rows
from octoever.utils.tenant_store import get_tenant_store

TENANT = "tpurgeme"
OTHER = "tpurgeme2"
USER_A = "alice"
USER_B = "bob"
USER_C = "carol"
CONV = "c0nvc0nvc0nv"


# ── 夹具 ────────────────────────────────────────────────────

def _store(user: str, tenant: str = TENANT) -> AgentMemoryStore:
    return AgentMemoryStore(tenant, user)


def _seed(user: str, *contents, tenant: str = TENANT) -> None:
    s = _store(user, tenant)
    for c in contents:
        assert s.add(c, conversation_id=CONV), f"播种失败：{c!r}"


def _rows(user: str, tenant: str = TENANT) -> list[dict]:
    return _store(user, tenant).list_for_user()


def _raw_rows(tenant: str) -> list:
    """**物理**行（⛔ 不走 `_active`）—— 只有它能证"被替换的行也删了"。"""
    from octoever.models.agent_memory import AgentMemory as MemModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        return session.query(MemModel).filter(MemModel.tenant_id == tenant).all()
    finally:
        session.close()


def _make_collection(user: str, tenant: str = TENANT):
    """跑一次召回 ⇒ 索引被懒建起来（集合是**懒建**的，不召唤它就不存在）。"""
    import asyncio

    rows = _rows(user, tenant)
    return asyncio.run(MemoryIndex(tenant, user).recall("随便问一句", rows, len(rows)))


# ═══════════════════════════════════════════════════════════
#  1. 行：删得干净、且只删这一家
# ═══════════════════════════════════════════════════════════

def test_purge_removes_every_users_rows_in_the_space():
    """🔴 空间注销 = **整个桶没了**，不是"某个人的记忆" ⇒ 名下所有用户一起删。

    ⚠️ 反面断言（别的空间一行不动）与正面同等重要：把 `WHERE tenant_id = ?`
    写成漏条件，正面这条照样绿。
    """
    _seed(USER_A, "事实一", "事实二")
    _seed(USER_B, "事实三")
    _seed(USER_C, "别人的空间", tenant=OTHER)

    assert purge_rows(TENANT) == 3
    assert _rows(USER_A) == [] and _rows(USER_B) == []
    assert _raw_rows(TENANT) == []
    assert len(_rows(USER_C, OTHER)) == 1, "把别的空间的记忆一起删了"


def test_purge_is_not_the_clear_my_memory_action():
    """🔴 级联与「清空我的记忆」**不是同一件事** —— 后者只摘来源、列表空了才删，
    前者是整个桶都不要了（§8.3 那条「删除只有一个底层动作」管的是**用户动作**）。

    ⇒ 级联必须是**硬删**：连 `superseded_by` 非空的行（v2 替换掉的旧说法）一起带走。
    顺手复用 `_active`（"在册"筛）就会把它们留下 —— 而那是**空间已经没了、记忆还在**。
    """
    _seed(USER_A, "事实一")
    from octoever.models.agent_memory import AgentMemory as MemModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        row = session.query(MemModel).filter(MemModel.tenant_id == TENANT).first()
        assert row is not None
        row.superseded_by = "old00000000"   # v2 才会写的形状（v1 恒为 NULL）
        session.commit()
    finally:
        session.close()

    assert _rows(USER_A) == [], "前提没成立：它还是'在册'的 ⇒ 这条分辨不出有没有筛 _active"
    assert purge_rows(TENANT) == 1, "只删了在册行 —— 被替换的行留在了已注销的空间里"
    assert _raw_rows(TENANT) == []


def test_purge_with_empty_tenant_id_deletes_nothing():
    """🔴🔴 `""` 是一个**真实的桶**（同租户所有取不到用户名的调用者共用它）——
    当成"没有作用域"就是**一次注销清空共享桶**。同族事故本仓已经有：
    `notification_channels` 的 `owner_user_id` **空串非 NULL**。
    """
    _seed(USER_A, "正常空间的记忆")
    # 直接建一行共享桶（`add()` 在空作用域下 fail-closed，写不进去 —— 所以只能这么造）
    from octoever.models.agent_memory import AgentMemory as MemModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        session.add(MemModel(id="shared000000", tenant_id="", username="",
                             content="共享桶里的东西", content_hash="h" * 64,
                             source_conversation_ids=[], source_turn_seq=0))
        session.commit()
    finally:
        session.close()

    assert purge_rows("") == 0, "空 tenant_id 居然删了东西"
    assert len(_rows(USER_A)) == 1, "空 tenant_id 却波及了正常空间"


# ═══════════════════════════════════════════════════════════
#  2. 向量集合：两处都得删（§13d 的第二半）
# ═══════════════════════════════════════════════════════════

def test_purge_drops_the_vector_collection(_memory_vector_isolation):
    """表 + 集合**两处**。⚠️ 判据看的是**集合没了**，⛔ 不是"召回不到了"：
    后者被 `recall()` 那道交集兜着 ⇒ 幽灵向量**照样**让这条绿。
    """
    client = _memory_vector_isolation
    _seed(USER_A, "事实一", "事实二")
    _make_collection(USER_A)
    assert f"{TENANT}_{COLLECTION_NAME}" in client.collections, "前置没成立：集合没建起来"

    assert purge_vectors(TENANT) is True
    assert f"{TENANT}_{COLLECTION_NAME}" not in client.collections


def test_purge_vectors_is_idempotent_when_collection_absent(_memory_vector_isolation):
    """从没用过记忆的空间 ⇒ 集合压根不存在。

    ⚠️ 真 chroma 在集合不存在时 `delete_collection` **会抛** ⇒ 先探存在再删不是可选的；
    把它写成"直接删 + 失败就当异常"就会把**最常见的情形**记成 warning（刷屏淹掉真异常），
    而这里返回的 `True` 才是对的：目标已达成。
    """
    assert f"{TENANT}_{COLLECTION_NAME}" not in _memory_vector_isolation.collections
    assert purge_vectors(TENANT) is True


def test_chroma_unavailable_degrades_to_warning(monkeypatch, caplog):
    """🔴 Chroma 不可达 ⇒ **只记 warning、⛔ 不抛**。调用方是空间注销，而它
    **已经成功删掉了 `tenants` 那一行** ⇒ 为一次集合删除失败报失败，等于
    「空间删了但界面说失败」，用户会再删一次（而那时连空间都找不到了）。

    ⚠️ 这一支必须**明说"没删掉"**：桩客户端**有** `delete_collection`（no-op），
    拿 `hasattr(client, "delete_collection")` 当判据会**静默返回成功**。
    """
    import logging

    import octoever.chroma as chroma_mod

    _seed(USER_A, "事实一")
    monkeypatch.setattr(chroma_mod, "get_chroma_client",
                        lambda *a, **kw: chroma_mod._StubClient())
    with caplog.at_level(logging.WARNING):
        assert purge_vectors(TENANT) is False
    assert any("未删掉" in r.getMessage() for r in caplog.records), \
        "Chroma 不可达却一声不吭 —— 表现就是'以为删干净了'"


# ═══════════════════════════════════════════════════════════
#  3. 接线：`TenantStore.delete()` 必须真的调它
# ═══════════════════════════════════════════════════════════

def test_delete_tenant_cascades_to_memory(_memory_vector_isolation):
    """🔴 **本文件最该有的一条**：两个 `purge_*` 各自有用例、各自全绿，
    而 `TenantStore.delete()` 一次都没调 —— 那才是最容易发生的形态
    （写好了、没接线，功能和没写一样，且**没有任何红灯**）。
    """
    store = get_tenant_store()
    store.create(TENANT, "待注销空间", "")
    _seed(USER_A, "事实一", "事实二")
    _make_collection(USER_A)
    assert f"{TENANT}_{COLLECTION_NAME}" in _memory_vector_isolation.collections

    assert store.delete(TENANT) is True
    assert _raw_rows(TENANT) == [], "空间删了，记忆行还在（§13d 的原始问题）"
    assert f"{TENANT}_{COLLECTION_NAME}" not in _memory_vector_isolation.collections, \
        "空间删了，向量集合还在 —— 空间 id 一复用就会召回上一个空间的记忆"


def test_delete_tenant_refuses_with_users_and_memories_survive():
    """🔴 有用户的空间**删不掉**（`delete()` 返回 `False`）⇒ 记忆必须**一起活下来**。
    级联只要挪到"存活校验"之前一步，这里就会变成"空间还在、用户的记忆没了"。
    """
    store = get_tenant_store()
    store.create(TENANT, "有人的空间", "")
    _seed(USER_A, "事实一")

    from octoever.models.base import get_meta_session
    from octoever.models.core import User as UserModel

    session = get_meta_session()
    try:
        session.add(UserModel(username="tpurgeme_user", password_hash="x", tenant_id=TENANT))
        session.commit()
    finally:
        session.close()

    assert store.delete(TENANT) is False
    assert len(_rows(USER_A)) == 1, "空间没删成，记忆却先没了"
    assert store.get(TENANT) is not None


def test_delete_unknown_tenant_purges_nothing():
    """注销一个不存在的空间 ⇒ 返回 `False`，且**别的空间一行不动**。"""
    _seed(USER_A, "事实一")
    assert get_tenant_store().delete("tpurgeme_ghost") is False
    assert len(_rows(USER_A)) == 1


@pytest.mark.parametrize("bad", ["", "default"])
def test_default_space_is_never_purged(bad):
    """默认空间删不得（本仓既有规则）⇒ 它的记忆当然也不许被级联带走。"""
    _seed(USER_A, "事实一")
    assert get_tenant_store().delete(bad) is False
    assert len(_rows(USER_A)) == 1


# ═══════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_agent_memory_tenant_purge.py`）
# ═══════════════════════════════════════════════════════════
# ⚠️ 这四条第一版是**临时脚本跑完就没了**（`scripts/mutate.py` 开头那段讲的就是这个坑）
# ⇒ 补回文件里，判据和装置从此住在一起。

MUTATION_TARGET = "src/octoever/agent/memory_store.py"

MUTATIONS = [
    ('P1 空 `tenant_id` 不再挡（一次注销清空**共享桶** —— 那是 `""` 这个真实存在的桶）',
     '    if not tenant_id:\n'
     '        logger.warning("🧠 记忆未清除：tenant_id 为空（按设计不清任何东西）")\n'
     '        return 0',
     '    if False:\n'
     '        logger.warning("🧠 记忆未清除：tenant_id 为空（按设计不清任何东西）")\n'
     '        return 0'),

    ('P2 空间条件掉了（注销一个空间，把**全平台**的记忆行都删了）',
     '        n = session.query(MemModel).filter(\n'
     '            MemModel.tenant_id == tenant_id,\n'
     '        ).delete(synchronize_session=False)',
     '        n = session.query(MemModel).filter(\n'
     '            MemModel.tenant_id.isnot(None),\n'
     '        ).delete(synchronize_session=False)'),

    ('P3 顺手筛 `_active`（被取代的旧版本行留成**永久垃圾**，且空间都没了）',
     '            MemModel.tenant_id == tenant_id,\n'
     '        ).delete(synchronize_session=False)',
     '            MemModel.tenant_id == tenant_id,\n'
     '            MemModel.superseded_by.is_(None),\n'
     '        ).delete(synchronize_session=False)'),

    ('P4 级联没接线（`delete()` 不再调它 ⇒ 空间没了、记忆全文还在）',
     'src/octoever/utils/tenant_store.py',
     '            _purge_agent_memory(tenant_id)',
     '            pass  # 变异：级联没接线'),

    ('P5 集合不删（表删了、向量全留着 —— 半个级联，最容易被当成"做完了"）',
     'src/octoever/agent/memory_index.py',
     '        client.delete_collection(name)\n',
     '        pass  # 变异：集合不删\n'),
]
