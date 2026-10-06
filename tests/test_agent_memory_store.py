"""智能调度长期记忆 store —— 🔴 **本批唯一的安全面** + 三条破坏性护栏。

守三件事，缺一不可：

1. **隔离**：每个查询必须自带 `(tenant_id, username)`。漏了 = 猜一个用户名就能读到
   别人的个人事实，而它会被**注入模型并合成进你的答案** —— 比直接回显更隐蔽。
2. 🔴🔴 **空 `username` 是 fail-closed**：它是一个**共享桶**，不是"没有作用域"。
   写进去 = 同租户所有人共用一份记忆；读出来 = 把别人的事实当成自己的。
3. 🔴🔴 **`detach_sources("")` 一条都不能删**：`None`（清空全部）与 `""`（无效输入）
   必须同形。认错一次 = **静默清空用户全部记忆**。

⚠️ 本文件**不整链重放**（那也是 alembic 用例的事）—— 表由 `conftest._meta_db_session`
的 `Base.metadata.create_all` 建出来，`_clean_meta_db` 每例前清空。

🔴 每条标了「变异」的用例都做过变异验证 —— 本仓铁律：**没红的用例是空用例**。
"""

from __future__ import annotations

from octoever.agent.memory_store import (
    MAX_INJECT_MEMORIES,
    MEMORY_POOL_SIZE,
    AgentMemoryStore,
    content_hash,
    normalize_content,
)

TENANT = "default"
CONV_A = "aaaaaaaaaaaa"
CONV_B = "bbbbbbbbbbbb"


def _store(user: str = "alice", tenant: str = TENANT) -> AgentMemoryStore:
    return AgentMemoryStore(tenant, user)


def _snap(user: str = "alice", tenant: str = TENANT) -> list[dict]:
    """当前桶的行快照。

    ⚠️ 必须在会话**还开着**的时候把值读成普通 dict：`commit()` 会 expire 实例，
    关上会话之后再读属性就是 `DetachedInstanceError`（空指针不存在，是"炸"）。
    """
    from octoever.models.agent_memory import AgentMemory as MemModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        rows = session.query(MemModel).filter(
            MemModel.tenant_id == tenant, MemModel.username == user).all()
        return [
            {
                "id": r.id,
                "content": r.content,
                "content_hash": r.content_hash,
                "source_conversation_ids": list(r.source_conversation_ids or []),
                "source_turn_seq": int(r.source_turn_seq or 0),
                "superseded_by": r.superseded_by,
            }
            for r in rows
        ]
    finally:
        session.close()


def _mark_superseded(mem_id: str, by: str = "zzzzzzzzzzzz") -> None:
    """直接改库把一行标成"已被取代" —— 模拟 v2 落地后的形状（v1 自己永远不写这一列）。"""
    from octoever.models.agent_memory import AgentMemory as MemModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        session.query(MemModel).filter(MemModel.id == mem_id).update(
            {MemModel.superseded_by: by})
        session.commit()
    finally:
        session.close()


# ═══════════════════════════════════════════════════════════
# 0. 归一化与哈希（去重的判据本体）
# ═══════════════════════════════════════════════════════════

def test_normalize_collapses_whitespace_and_case():
    assert normalize_content("  用户  负责 \n Python  ") == "用户 负责 python"


def test_normalize_does_not_touch_punctuation():
    """🔴 **刻意不去的**那一处：误合并是**静默**的（少一条事实，没有红灯），
    误不合只是多一条重复（可见、可清空带走）⇒ 两种代价不对称，v1 一律偏保守。

    变异：`normalize_content` 加一句去尾部标点 ⇒ 本用例变红。
    """
    assert normalize_content("用户是abc") != normalize_content("用户是abc。")


def test_hash_is_stable_and_64_hex():
    h = content_hash("用户负责非法集资类案件")
    assert h == content_hash("  用户负责非法集资类案件  ")  # 归一化后同源
    assert len(h) == 64 and all(c in "0123456789abcdef" for c in h)


# ═══════════════════════════════════════════════════════════
# 1. 🔴 隔离（本批唯一的安全面）
# ═══════════════════════════════════════════════════════════

def test_another_user_cannot_read_memories():
    """🔴 变异：`_mem_query` 去掉 `username` 条件 ⇒ 变红。"""
    _store("alice").add("alice 的个人事实", conversation_id=CONV_A)
    assert _store("bob").list_for_user() == []
    assert _store("bob").count() == 0


def test_cross_tenant_isolation():
    """🔴 变异：`_mem_query` 去掉 `tenant_id` 条件 ⇒ 变红。"""
    _store("alice", TENANT).add("默认租户的事实", conversation_id=CONV_A)
    assert _store("alice", "other-tenant").list_for_user() == []
    assert _store("alice", "other-tenant").count() == 0


def test_detach_never_touches_another_user():
    """🔴 删除**也**走 `_mem_query` ⇒ 作用域漏了的话，一次"清空我的记忆"会连带
    清掉**别人**的记忆（比读泄漏更响，但同样是从这一处漏的）。

    变异：`_mem_query` 去掉 `username` 条件 ⇒ 变红。
    """
    _store("alice").add("alice 的事实", conversation_id=CONV_A)
    _store("bob").add("bob 的事实", conversation_id=CONV_A)

    assert _store("bob").detach_sources(None) == (1, 1)
    assert _store("alice").count() == 1, "bob 的清空动到了 alice 的记忆 —— 隔离破了"


# ═══════════════════════════════════════════════════════════
# 2. 🔴🔴 空 username = fail-closed（写与读**两侧**都要）
# ═══════════════════════════════════════════════════════════

def test_empty_username_never_writes():
    """🔴 写侧：作用域不全 ⇒ 一行都不写进那个**共享桶**。

    变异：`add()` 去掉 `_scoped` 判断 ⇒ 库里出现 `username=""` 的行 ⇒ 变红。
    """
    assert _store("alice", TENANT).add("x", conversation_id=CONV_A) is True  # 对照
    assert AgentMemoryStore(TENANT, "").add("混进共享桶", conversation_id=CONV_A) is False
    assert AgentMemoryStore("", "alice").add("没有租户", conversation_id=CONV_A) is False

    assert len(_snap()) == 1, "空作用域的写落库了 —— 同租户所有人会共用它"


def test_empty_username_never_reads():
    """🔴 读侧：**共享桶里已经有行**时，空 username 的 store 也必须读不到。

    ⚠️ 这条**必须**先手工造一行在 `username=""` 桶里 —— 否则"读不到"是**必然**的
    （那个桶本来就空），用例是空的（本仓第 25 条假绿陷阱那一族：断言命中的是"本来就成立"）。

    变异：`list_for_user` / `count` 去掉 `_scoped` 判断 ⇒ 变红。
    """
    _bucket_row("混进共享桶的话")

    assert len(_snap(user="")) == 1, "夹具没造出来"
    assert AgentMemoryStore(TENANT, "").list_for_user() == []
    assert AgentMemoryStore(TENANT, "").count() == 0


def _bucket_row(content: str, user: str = "") -> None:
    """直接往 `(TENANT, user)` 桶里塞一行 —— 模拟"别人已经写进去了"。"""
    import uuid
    from datetime import datetime

    from octoever.models.agent_memory import AgentMemory as MemModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        now = datetime.now()  # noqa: DTZ005 —— 与 store 同口径（朴素本地时间）
        session.add(MemModel(
            id=uuid.uuid4().hex[:12], tenant_id=TENANT, username=user,
            content=content, content_hash=content_hash(content),
            source_conversation_ids=[CONV_A], source_turn_seq=0,
            created_at=now, updated_at=now))
        session.commit()
    finally:
        session.close()


# ═══════════════════════════════════════════════════════════
# 3. 来源必填（否则两个删除入口都够不着它）
# ═══════════════════════════════════════════════════════════

def test_add_without_source_is_rejected():
    """🔴 没有来源的记忆**删不掉**（§8.3 两个入口都靠来源列表找它）⇒ 那不是
    "少一个字段"，是一条**删不掉的记忆**，违反 §8 的隐私承诺。

    变异：`add()` 去掉 `conversation_id` 判断 ⇒ 变红。
    """
    assert _store("alice").add("没来源", conversation_id="") is False
    assert _snap() == []


def test_add_rejects_blank_content():
    assert _store("alice").add("   \n  ", conversation_id=CONV_A) is False
    assert _snap() == []


# ═══════════════════════════════════════════════════════════
# 4. 去重（§7 v1：归一化哈希）
# ═══════════════════════════════════════════════════════════

def test_duplicate_content_is_not_written():
    """🔴 变异：`add()` 去掉 `dup` 那段 ⇒ 同一个桶里出现两行同 hash ⇒ 变红。"""
    s = _store("alice")
    assert s.add("用户负责非法集资类案件", conversation_id=CONV_A) is True
    assert s.add("用户负责非法集资类案件", conversation_id=CONV_B) is False
    assert s.count() == 1


def test_dedupe_ignores_whitespace_and_case():
    s = _store("alice")
    assert s.add("用户 负责 Python", conversation_id=CONV_A) is True
    assert s.add("  用户   负责   python  ", conversation_id=CONV_B) is False
    assert s.count() == 1


def test_dedupe_keeps_near_identical_with_different_punctuation():
    """🔴 与上面那条**成对**：归一化只管空白与大小写，**不管标点**
    ⇒ 这两条**都要留下**（见 `normalize_content` 那条"两种代价不对称"）。

    变异：`normalize_content` 去尾部标点 ⇒ 变红。
    """
    s = _store("alice")
    assert s.add("用户是abc", conversation_id=CONV_A) is True
    assert s.add("用户是abc。", conversation_id=CONV_B) is True
    assert s.count() == 2


def test_dedupe_only_considers_active_rows():
    """🔴 **v1 不能把 v2 的路堵死**（§7）：被取代的行**保留**，
    所以新条目与它有**同一哈希** ⇒ 去重**必须**只看"在册"那部分，
    ⛔ 别写成"这个桶里有没有这个哈希"。

    变异：`_active()` 去掉 `superseded_by IS NULL` 过滤 ⇒ 第二次写入返回 False ⇒ 变红。
    """
    s = _store("alice")
    assert s.add("用户改口之前说的事实", conversation_id=CONV_A) is True
    _mark_superseded(_snap()[0]["id"])

    assert s.add("用户改口之前说的事实", conversation_id=CONV_A) is True, (
        "被取代的行把新条目挡在门外 —— v2 上来第一件事就得改这里")
    assert len(_snap()) == 2, "被取代的行不该被删（`superseded_by` 的语义是保留）"
    assert s.count() == 1, "在册的只该有一条"


# ═══════════════════════════════════════════════════════════
# 5. 🔴🔴 删除只有一个入口，且 `None` ≠ `""`
# ═══════════════════════════════════════════════════════════

def test_empty_string_source_id_deletes_nothing():
    """🔴🔴 **本文件最该守住的一条**：`""` 是无效输入，**按设计不清空任何东西**。

    把空串当 `None` 认（比如写成 `if not conversation_id:`）= 一个传错参数的调用方
    **静默清空用户全部记忆**。本仓在"空串非 NULL"这条上已经栽过一次
    （`notification_channels` 的 `owner_user_id`）。

    变异：`detach_sources` 里 `== ""` 那条分支改成 `is None` 判断（即 `if not conversation_id`）
    ⇒ 变红。
    """
    s = _store("alice")
    s.add("第一条", conversation_id=CONV_A)
    s.add("第二条", conversation_id=CONV_B)

    assert s.detach_sources("") == (0, 0)
    assert s.count() == 2, "空串把记忆清空了 —— 这是最坏的静默破坏"


def test_detach_keeps_the_entry_while_other_sources_remain():
    """🔴 §4.4：删一条对话**只摘来源**，⛔ 别"删对话就删光那条记忆" ——
    一条记忆可能同时来自好几条会话，直接删会把**别的会话贡献的那部分**一起抹掉。

    变异：`detach_sources` 命中来源就 `session.delete(row)` ⇒ 变红。
    """
    s = _store("alice")
    s.add("一条来自两个会话的话", conversation_id=CONV_A)
    _share_source(_snap()[0]["id"], [CONV_A, CONV_B])

    assert s.detach_sources(CONV_A) == (1, 0)
    snap = _snap()
    assert len(snap) == 1 and snap[0]["source_conversation_ids"] == [CONV_B]


def test_entry_is_deleted_when_its_last_source_goes():
    """反过来那一半：来源**空了**才真删条目。"""
    s = _store("alice")
    s.add("只有一个来源的话", conversation_id=CONV_A)

    assert s.detach_sources(CONV_A) == (1, 1)
    assert _snap() == []


def test_detach_ignores_unknown_conversation_id():
    """删一条与这些记忆**无关**的对话 ⇒ 什么都不动（不是"没找到就删光"）。"""
    s = _store("alice")
    s.add("与那条对话无关的话", conversation_id=CONV_A)

    assert s.detach_sources("cccccccccccc") == (0, 0)
    assert s.count() == 1


def test_clear_all_is_detach_with_none():
    """🔴 §8.3：「清空我的记忆」**就是** `detach_sources(None)` ——
    两个删除入口是**同一段代码**，⛔ 别为它再写第二个函数。

    变异：`None` 分支改成"什么都不做" ⇒ 变红。
    """
    s = _store("alice")
    s.add("第一条", conversation_id=CONV_A)
    s.add("第二条", conversation_id=CONV_A)
    s.add("第三条", conversation_id=CONV_B)

    assert s.detach_sources(None) == (3, 3)
    assert _snap() == []
    assert s.count() == 0


def _share_source(mem_id: str, sources: list[str]) -> None:
    """直接改库把一行的来源改成多值 —— 模拟 v2 判重合并之后的形状。"""
    from octoever.models.agent_memory import AgentMemory as MemModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        session.query(MemModel).filter(MemModel.id == mem_id).update(
            {MemModel.source_conversation_ids: sources})
        session.commit()
    finally:
        session.close()


# ═══════════════════════════════════════════════════════════
# 6. 读面：截断必须**看得见**
# ═══════════════════════════════════════════════════════════

def test_truncation_is_visible_via_count():
    """🔴 `list_for_user` 的截断是**静默**的 ⇒ 调用方唯一的发现手段是
    `len(rows) < count()`。这条用例存在的意义就是**证明那对数字确实分得开**
    （否则注入层那条 warning 永远不触发，也没人会发现）。

    🔴 **条数必须真的超过"默认上限"**，否则本用例是空的：一个把 `count()` 写成
    `len(self.list_for_user())` 的实现在 3 条时**照样返回 3**（没截到），用例照绿
    —— 只有超限才分得开。
    ⚠️ **2026-10-06 第二续后"默认上限"变成了池**（`MEMORY_POOL_SIZE`=500，⛔ 不再是 50）
    ⇒ 播种量跟着抬到 501。这不是为了测池，而是**让 `count()` 那条变异继续可杀**：
    只播 51 条的话 `len(list_for_user())` 也是 51 ⇒ 变异体照绿（装置悄悄失效）。
    注入那一道（池 → 前 `MAX_INJECT_MEMORIES` 条）不在这里测，它在
    `test_agent_memory_vector_recall.py`（要带向量层才分得出"排过序"）。
    """
    s = _store("alice")
    total = MEMORY_POOL_SIZE + 1
    for i in range(total):
        assert s.add(f"第 {i} 条事实", conversation_id=CONV_A) is True

    assert len(s.list_for_user()) == MEMORY_POOL_SIZE, "池上限本身没生效"
    assert s.count() == total, "分母被池截断污染了 —— 注入层再也发现不了'有记忆没进提示词'"
    # 显式 limit 仍然收得住（判重那边就是靠它把提示词钉在 5 条）
    assert len(s.list_for_user(limit=MAX_INJECT_MEMORIES)) == MAX_INJECT_MEMORIES


def test_list_for_user_carries_source_and_turn():
    s = _store("alice")
    s.add("带来源的事实", conversation_id=CONV_A, turn_seq=7)

    row = s.list_for_user()[0]
    assert row["source_conversation_ids"] == [CONV_A]
    assert row["source_turn_seq"] == 7
    assert row["content"] == "带来源的事实"  # ⚠️ 原始文本，⛔ 未包 untrusted_document（§5.2 是注入层的事）


# ═══════════════════════════════════════════════════════════
# 7. 失败面：不抛、但要留痕
# ═══════════════════════════════════════════════════════════

def test_db_failure_returns_false_and_logs(monkeypatch, caplog):
    """🔴 记忆**连异常也吞掉**（与 `append_turn` 刻意不同，见 `add()` 那条分界）：
    它没有任何用户可见的失败面，把后台抽取的 DB 异常捅进答案路径收益为零。

    🔴 但"吞"不等于"不留痕"：**写库失败**必须有一条 WARNING，
    而**去重命中**按设计**一条日志都不记**（那是常态，记了会刷屏、把真异常淹掉）。
    ⇒ 返回值分辨不出这两档，本用例用 `caplog` 钉住它们确实分得开。

    变异：`add()` 的 `except` 改成 `raise` ⇒ 变红。
    """
    import octoever.models.base as mb

    class _Boom:
        def query(self, *a, **k):
            raise RuntimeError("db down")

        def rollback(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(mb, "get_meta_session", lambda: _Boom())

    with caplog.at_level("WARNING"):
        assert _store("alice").add("写不进去的事实", conversation_id=CONV_A) is False

    assert any("写库失败" in r.message for r in caplog.records), (
        "吞掉了异常却不留痕 —— 生产上再也查不出记忆为什么一条都没攒下")


def test_duplicate_hit_logs_nothing(caplog):
    """与上一条**成对**：去重命中是**常态**（v1 要挡的就是它），
    ⛔ 不能记 WARNING —— 那会把真正的"写库失败"淹在刷屏里。

    变异：去重分支加一句 `logger.warning(...)` 且文案里带"写库失败" ⇒ 上一条用例变红
    （两条用例从两侧夹住同一件事）。
    """
    s = _store("alice")
    s.add("同一句话", conversation_id=CONV_A)
    with caplog.at_level("WARNING"):
        assert s.add("同一句话", conversation_id=CONV_B) is False
    assert caplog.records == []


# ═══════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_agent_memory_store.py`）
# ═══════════════════════════════════════════════════════════
# ⚠️ **装置债**：本文件上面几条用例的 docstring 里一直写着「变异：… ⇒ 变红」，
# 而 `MUTATIONS` **一条都没有**（临时脚本跑完就没了）—— 那正是
# 「判据写了 ≠ 装置接上了」。补回来，判据和装置从此住在一起。

MUTATION_TARGET = "src/octoever/agent/memory_store.py"

MUTATIONS = [
    ('S1 池塌回注入上限（读面只看得见最新 50 条 —— 相关度排序被迫发生在截断之后）',
     '    def list_for_user(self, limit: int = MEMORY_POOL_SIZE) -> list[dict]:',
     '    def list_for_user(self, limit: int = MAX_INJECT_MEMORIES) -> list[dict]:'),

    ('S2 `count()` 拿被截断的读数当分母（`loop` 那条"有记忆没进提示词"的 warning 永远不触发）',
     '            return int(\n'
     '                self._active(self._mem_query(session))\n'
     '                .with_entities(sa_func.count(MemModel.id))\n'
     '                .scalar() or 0\n'
     '            )\n',
     '            return len(self.list_for_user())  # 变异：分母被池截断污染\n'),

    ('S3 显式 `limit` 不再生效（判重那份 5 条候选清单会涨成整个池）',
     '                .limit(int(limit or 0) or MEMORY_POOL_SIZE)',
     '                .limit(0)'),
]
