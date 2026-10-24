"""v2 判重：**用户改口了，新说法取代旧说法**（2026-10-06，设计稿 §7）。

权威稿：`docs/archive/agent-long-term-memory-design.md` §7。表里那列 `superseded_by` 从 v1 第一天
就留着（`models/agent_memory.py:91`，恒 NULL），这批把它用起来：

- **写**：抽取时把「这个人已记住的 K 条」塞进**同一次**模型调用，让模型对每条新信息标
  `replaces: K`（§7 原话「抽取时让模型**同时判**」）；
- **落库**：新行照插、**旧行保留**并把 `superseded_by` 指向新行 ⇒ 读侧一个字不用改
  （`_active` 早就写着 `superseded_by IS NULL`）。

🔴 这批的判据几乎全是**静默**的，用例盯的都是"写错了会怎样"：

1. **旧行被删掉**（而不是标记）⇒ 改口这件事就没据可查了 —— 而界面上**看起来完全正常**；
2. **新行不继承旧来源** ⇒ 删掉本次会话 = 一条事实凭空消失，而它在别的会话里也被证过
   （§13e 修掉的正是同一个病，只是这次换了个入口）；
3. **`replaces` 是 `true`/`"1"`/越界** 被判成编号 ⇒ **静默替换掉清单里的第一条**，
   把一条毫不相干的记忆标成过时；
4. **越权 id** 能被取代 ⇒ 别人的记忆被标过时（`add()` 那道作用域查询是唯一防线）；
5. **删除够不着旧版本行** ⇒ 用户点了「清空我的记忆」，库里还留着历次改口的旧说法
   （2026-10-06 用户拍板"够得着"）。
"""

from __future__ import annotations

import asyncio

import pytest

from octoever.agent import memory_extract as mx
from octoever.agent.memory_store import AgentMemoryStore

TENANT = "tsupersede"
USER = "alice"
OTHER = "bob"
CONV_A = "c0nvA0000000"
CONV_B = "c0nvB0000000"


# ── 夹具 ────────────────────────────────────────────────────

def _store(user: str = USER, tenant: str = TENANT) -> AgentMemoryStore:
    return AgentMemoryStore(tenant, user)


def _add(content, *, user=USER, conv=CONV_A, replaces=None) -> bool:
    return _store(user).add(content, conversation_id=conv, replaces_id=replaces)


def _rows(user: str = USER) -> list[dict]:
    return _store(user).list_for_user()


def _raw(user: str = USER) -> list:
    """**物理**行（含被取代的）—— 判"旧行保留了没有"只能看它。"""
    from octoever.models.agent_memory import AgentMemory as MemModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        return session.query(MemModel).filter(
            MemModel.tenant_id == TENANT, MemModel.username == user).all()
    finally:
        session.close()


def _by_content(text: str, user: str = USER):
    return next((r for r in _raw(user) if r.content == text), None)


def _extract(items, *, monkeypatch, q="问题", a="答案", user=USER, conv=CONV_A):
    """把 `_ask_model` 换成假货，其余（候选召回、落库）**全走真代码**。"""
    decisions = [i if isinstance(i, dict) else {"content": i, "replaces": None}
                 for i in items]

    async def _fake(_q, _a, **_kw):
        return decisions

    monkeypatch.setattr(mx, "_ask_model", _fake)
    return asyncio.run(mx.extract_memories(
        q, a, tenant_id=TENANT, username=user, conversation_id=conv))


# ═══════════════════════════════════════════════════════════
#  1. 存储层：取代 = 新行 + 旧行标记（⛔ 不是删）
# ═══════════════════════════════════════════════════════════

def test_replace_keeps_old_row_and_points_it_at_the_new_one():
    """🔴 旧行**保留**、由 `superseded_by` 指向新行，读面只看在册。

    ⚠️ 两个方向都要钉：**读面看不到旧的** 与 **物理上旧的还在**。
    只钉前者的话，"直接删掉旧行"也能绿 —— 而那就把 v2 的全部意义（有据可查）丢了。
    """
    assert _add("用户的岗位是初审岗")
    old_id = _rows()[0]["id"]

    assert _add("用户的岗位是复核岗", replaces=old_id) is True

    assert [r["content"] for r in _rows()] == ["用户的岗位是复核岗"], "旧说法还在被注入"
    assert _by_content("用户的岗位是初审岗") is not None, "旧行被删了（应该只标记）"
    new_id = _rows()[0]["id"]
    assert _by_content("用户的岗位是初审岗").superseded_by == new_id
    assert _by_content("用户的岗位是复核岗").superseded_by is None
    assert _store().count() == 1, "在册的只该有一条"


def test_replace_inherits_the_old_sources():
    """🔴 **新行继承旧行的全部来源**（并接上本次会话，顺序去重）。

    ⛔ 别写成"只挂本次会话"：旧来源正是"这条事实还被别的会话证过"的唯一痕迹，
    不继承 ⇒ **删掉本次会话会把整条事实带走**，而它在 B 那里也说过 ——
    与 §13e 修掉的是同一个病。
    """
    assert _add("用户负责的案件类型是非法集资类", conv=CONV_B)
    old_id = _rows()[0]["id"]

    assert _add("用户负责的案件类型是集资诈骗类", conv=CONV_A, replaces=old_id)

    srcs = _rows()[0]["source_conversation_ids"]
    assert srcs == [CONV_B, CONV_A], f"来源没有继承或顺序不对：{srcs}"

    # 后果面（这才是继承的意义）：删掉本次会话，这条事实**还在**
    _store().detach_sources(CONV_A)
    assert [r["content"] for r in _rows()] == ["用户负责的案件类型是集资诈骗类"], \
        "删掉本次会话把整条事实带走了 —— 它明明在 CONV_B 也被证过"


def test_replace_source_already_in_old_list_is_not_duplicated():
    """同一会话里改口（旧来源 == 本次会话）⇒ 来源列**不许出现两遍**。"""
    assert _add("用户偏好中文", conv=CONV_A)
    old_id = _rows()[0]["id"]
    assert _add("用户偏好英文", conv=CONV_A, replaces=old_id)
    assert _rows()[0]["source_conversation_ids"] == [CONV_A]


# ═══════════════════════════════════════════════════════════
#  2. 🔴 无效 / 越权的 replace 目标一律降级成"新增"
# ═══════════════════════════════════════════════════════════

def test_replace_target_of_another_user_is_refused(caplog):
    """🔴🔴 **越权防线**：目标 id 必须落在**本人的**桶里。

    `add()` 里那道查询同时带 `tenant_id` + `username`（`_mem_query`）⇒ 别人的行
    **查不到**，于是降级成新增。⛔ 别把那道作用域查询换成"按 id 查全表再校验用户"
    —— 那多一次往返，且校验漏写时**没有任何红灯**（正常数据下查得到）。
    """
    assert _add("别人的秘密", user=OTHER)
    other_id = _rows(OTHER)[0]["id"]

    with caplog.at_level("WARNING"):
        assert _add("我的话", replaces=other_id) is True   # 降级成新增，不是失败

    assert _by_content("别人的秘密", OTHER).superseded_by is None, "把别人的记忆标成过时了"
    assert [r["content"] for r in _rows(OTHER)] == ["别人的秘密"]
    assert any("替换未生效" in r.getMessage() for r in caplog.records), \
        "降级了却一声不吭 —— 表现就是'模型判重根本没生效'而没人知道"


def test_replace_target_already_superseded_is_refused():
    """目标必须是**在册**的：指向一条已经被取代的行 ⇒ 降级成新增。

    （链式取代由"每次都针对在册行"自然成立，⛔ 不需要专门允许。）
    """
    assert _add("说法一")
    first = _rows()[0]["id"]
    assert _add("说法二", replaces=first)

    assert _add("说法三", replaces=first) is True      # first 已不在册 ⇒ 降级
    assert _by_content("说法二").superseded_by is None, "把在册的那条又标了一次"
    assert {r["content"] for r in _rows()} == {"说法二", "说法三"}


def test_unknown_replace_target_is_refused():
    assert _add("一条事实", replaces="n0tsuchid00") is True
    assert len(_rows()) == 1


# ═══════════════════════════════════════════════════════════
#  3. hash 判重**优先于**替换判断
# ═══════════════════════════════════════════════════════════

def test_hash_dup_wins_over_replace():
    """内容与在册行**归一化后相同** ⇒ 走 v1 的"合并来源"，`replaces` **作废**。

    ⚠️ 顺序反了（先判替换）会写下两条哈希相同的在册行，而 v1 的判重从此
    **再也挡不住**它们（`_active` 里两条同哈希 ⇒ `first()` 拿到哪条看运气）。

    ⚠️ 差异只取**空白**：`_norm` 是 `_WS.sub(" ", strip()).casefold()`
    （`memory_store.py:70`）—— 它**不动标点**，拿"同一句话。"当同一条是错的。
    """
    assert _add("同一句话", conv=CONV_A)
    row_id = _rows()[0]["id"]

    assert _add(" 同一句话 ", conv=CONV_B, replaces=row_id) is False   # 归一化后同哈希
    assert len(_rows()) == 1, "写下了两条在册的同哈希行"
    assert _rows()[0]["source_conversation_ids"] == [CONV_A, CONV_B]
    # ⚠️ `list_for_user()` 的字典里**没有** `superseded_by`（读面本来就把非 NULL 的全滤了）
    # ⇒ 判"没有被取代"只能走物理行，⛔ 别在读面的 dict 上取这个键。
    assert _by_content("同一句话").superseded_by is None, "同哈希那支不该产生取代关系"
    assert len(_raw()) == 1, "物理上多出了一行"


# ═══════════════════════════════════════════════════════════
#  4. 🔴 解析：编号必须是**真的正整数**
# ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("raw", [
    "true",        # 🔴 `isinstance(True, int)` 为真 ⇒ 不挡的话会变成编号 1
    "false",
    '"1"',         # 字符串不认（模型有时给带引号的）
    "1.5",
    "0",           # 编号是 **1 起**的，0 不是合法编号
    "-1",
    "null",
    "[1]",
])
def test_non_integer_replace_index_is_ignored(raw):
    """🔴🔴 **本文件最阴的一条**：`"replaces": true`（模型常见的"是的，要替换"）
    若被当成 `int` ⇒ 变成编号 1 ⇒ **静默替换掉清单里的第一条**，
    把一条毫不相干的记忆标成过时，且**没有任何报错**。

    ⇒ `null` / 非正整数 / 非 `int` 一律不认（= 按新增处理）。
    """
    # ⚠️ 这里喂的是**逐字的 JSON 文本**（不是 Python 值的 repr）：`repr(None)` 是
    # `None`，而 JSON 里那是 `null` —— 用 repr 拼出来的串根本解析不了，
    # 用例会红在"解析失败"上，看着像判据没过，其实测的完全是另一件事（假绿陷阱 33）。
    got = mx.parse_decisions('[{"content": "一条", "replaces": %s}]' % raw)
    assert got == [{"content": "一条", "replaces": None}], f"{raw} 被当成了编号"


@pytest.mark.parametrize("raw,n", [(1, 1), (3, 3)])
def test_valid_integer_replace_index_is_kept(raw, n):
    """反面：真的正整数要留着（否则上面那条会把功能整个钉死成"永不替换"）。"""
    got = mx.parse_decisions('[{"content": "一条", "replaces": %d}]' % raw)
    assert got == [{"content": "一条", "replaces": n}]


def test_plain_string_items_are_still_accepted():
    """🔴 v2 的**向后兼容**：模型回 v1 的纯字符串数组 ⇒ 全部当**新增**，
    ⛔ 不是"这一轮一条都不抽"。收它不算"猜形状"（那是上一版的**正式契约**）。"""
    assert mx.parse_decisions('["A", "B"]') == [
        {"content": "A", "replaces": None}, {"content": "B", "replaces": None}]


# ═══════════════════════════════════════════════════════════
#  5. 候选清单：编号 ↔ id 的映射
# ═══════════════════════════════════════════════════════════

def test_candidate_block_is_always_emitted_even_when_empty():
    """🔴 清单为空时**照样发这一段**（写"暂无"）—— 两条提示词分叉的话，
    v2 出问题时会有一条路径**永远不被覆盖**，而那是最容易漏测的形态。"""
    assert mx._render_candidates([]) == (
        mx._CAND_HEADER + mx._CAND_EMPTY + mx._CAND_FOOTER)
    got = mx._render_candidates([{"content": "甲"}, {"content": "乙"}])
    assert "1. 甲" in got and "2. 乙" in got, f"编号不是 1 起的：{got!r}"


def test_extract_maps_the_index_onto_the_real_row(monkeypatch):
    """🔴 端到端：模型说的"第 1 条"必须落在**候选清单的第 1 条**上。

    ⚠️ 装置里候选只有一条（单条桶 ⇒ 召回顺序无歧义）—— 不这么设的话，
    "编号对上了"这句话本身依赖假 provider 的排序，判据就不成立了。
    """
    assert _add("用户的岗位是初审岗")
    assert _extract([{"content": "用户的岗位是复核岗", "replaces": 1}],
                    monkeypatch=monkeypatch) == 1
    assert [r["content"] for r in _rows()] == ["用户的岗位是复核岗"]
    assert _by_content("用户的岗位是初审岗").superseded_by is not None


def test_extract_ignores_out_of_range_index(monkeypatch):
    """编号越界（模型数错了）⇒ 当成新增，⛔ 不能让它去索引一个不存在的位置。"""
    assert _add("一条老记忆")
    assert _extract([{"content": "一条新记忆", "replaces": 9}],
                    monkeypatch=monkeypatch) == 1
    assert _by_content("一条老记忆").superseded_by is None
    assert len(_rows()) == 2


def test_extract_still_works_when_candidates_are_unavailable(monkeypatch):
    """🔴 候选取不到（库抖了 / 向量层+时间序都拿不到）⇒ **空清单**，本轮退化成 v1。

    ⛔ 绝不因为它把整轮抽取废掉：抽取本身还有 hash 去重兜着，
    而"少抽一条"是没有任何用户可见信号的。
    """
    import octoever.agent.memory_store as ms

    def _boom(*_a, **_kw):
        raise RuntimeError("库抖了")

    # ⚠️ 只打断**候选池**这一步（`_candidates` 里的 `list_for_user`），不打断 `add()`：
    # 整块 `AgentMemoryStore` 换掉的话，`extract_memories` 里**之后**那句
    # `store = AgentMemoryStore(...)` 会直接把异常抛出去 —— 那是另一条路径，
    # 测出来的是"构造失败"，不是"候选取不到"。
    monkeypatch.setattr(ms.AgentMemoryStore, "list_for_user", _boom)
    assert _extract(["仍然要写进去"], monkeypatch=monkeypatch) == 1


# ═══════════════════════════════════════════════════════════
#  6. 🔴 删除必须够得着旧版本行（用户 2026-10-06 拍板"够得着"）
# ═══════════════════════════════════════════════════════════

def test_clear_my_memory_also_removes_superseded_rows():
    """🔴🔴 「清空我的记忆」**必须连被取代的旧版本行一起删**。

    ⛔ 别"顺手"把 `_active` 加回 `detach_sources` 的查询里：那样旧版本行**永远删不掉**，
    而唯一的可见表现是"用户点了清空、库里还留着他历次改口的旧说法"。
    """
    assert _add("用户的岗位是初审岗")
    old_id = _rows()[0]["id"]
    assert _add("用户的岗位是复核岗", replaces=old_id)

    _store().detach_sources(None)          # 「清空我的记忆」
    assert _raw() == [], "清空之后库里还留着旧版本行"


def test_removing_a_conversation_reaches_superseded_rows():
    """删一条对话也要**够得着**旧版本行 —— 那行挂着 B 的来源。

    ⛔ 够不着的话它永远摘不空 ⇒ 永久残留（而它是"已经被取代"的，界面上压根看不见）。
    """
    assert _add("用户的岗位是初审岗", conv=CONV_B)
    old_id = _rows()[0]["id"]
    assert _add("用户的岗位是复核岗", conv=CONV_A, replaces=old_id)

    _store().detach_sources(CONV_B)
    # 新行继承了 B 的来源 ⇒ 摘掉 B 之后它挂着 A，仍在册
    assert [r["content"] for r in _rows()] == ["用户的岗位是复核岗"]
    # 旧行只挂着 B ⇒ 摘空了 ⇒ 真删
    assert _by_content("用户的岗位是初审岗") is None, \
        "旧版本行摘空了来源却没被删（永久残留）"


# ═══════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_agent_memory_supersede.py`）
# ═══════════════════════════════════════════════════════════
# ⚠️ 每条都问过一句"**它红了，红的是我这条判据吗**"：期望红写的是**具体用例名**，
# 不是"这个文件变红了"（假绿陷阱 33：期望红串照自己的话写 = 装置报"红了但不是这条"）。

MUTATION_TARGET = "src/octoever/agent/memory_store.py"

MUTATIONS = [
    # ── 存储层 ───────────────────────────────────────────────
    ('M1 取代时不标记旧行（读面两条说法同时在册，模型被同时喂进去）',
     '                target.superseded_by = new_id\n'
     '                target.updated_at = now',
     '                target.superseded_by = None\n'
     '                target.updated_at = now'),

    ('M2 取代目标不再按「本人」作用域找（能把别人的记忆标成过时）',
     '                target = self._active(self._mem_query(session)).filter(\n'
     '                    MemModel.id == replaces_id,\n'
     '                ).first()',
     '                target = self._active(session.query(MemModel)).filter(\n'
     '                    MemModel.id == replaces_id,\n'
     '                ).first()'),

    ('M3 新行不继承旧来源（删掉本次会话 ⇒ 别处也证过的事实凭空消失）',
     '                sources = list(dict.fromkeys(\n'
     '                    list(target.source_conversation_ids or []) + [conversation_id]))',
     '                sources = [conversation_id]'),

    ('M5 删除又只筛在册行（清空后库里还留着历次改口的旧说法）',
     '            rows = self._mem_query(session).all()',
     '            rows = self._active(self._mem_query(session)).all()'),

    # ── 解析层（`replaces` 编号的形状闸）────────────────────
    ('M4 `bool` 不再挡（模型回 `"replaces": true` ⇒ 静默替换掉清单第 1 条）',
     'src/octoever/agent/memory_extract.py',
     '    if raw is None or isinstance(raw, bool):',
     '    if raw is None:'),

    ('M8 编号下界不再夹（`0` / `-1` 也当成合法编号去索引）',
     'src/octoever/agent/memory_extract.py',
     '    if isinstance(raw, int):\n        return raw if raw >= 1 else None',
     '    if isinstance(raw, int):\n        return raw'),

    ('M9 编号上界不再夹（模型数错到第 9 条 ⇒ 索引到一个不存在的位置）',
     'src/octoever/agent/memory_extract.py',
     '                      if isinstance(idx, int) and 1 <= idx <= len(cands) else None)',
     '                      if isinstance(idx, int) else None)'),

    # ── 候选清单 ─────────────────────────────────────────────
    ('M6 编号改成 0 起（模型说的"第 K 条"整体错位一格）',
     'src/octoever/agent/memory_extract.py',
     '    lines = [f"{i}. {c.get(\'content\') or \'\'}" for i, c in enumerate(cands, 1)]',
     '    lines = [f"{i}. {c.get(\'content\') or \'\'}" for i, c in enumerate(cands)]'),

    ('M7 候选取不到就往外抛（一次库抖动 ⇒ 整轮记忆一条都不抽）',
     'src/octoever/agent/memory_extract.py',
     '    except Exception as e:  # noqa: BLE001 —— 见上面那段"空清单"\n'
     '        logger.warning("🧠 记忆判重候选取不到（本轮按 v1 判重，不影响抽取）: %s", e)\n'
     '        return []',
     '    except ZeroDivisionError as e:  # noqa: BLE001 —— 见上面那段"空清单"\n'
     '        logger.warning("🧠 记忆判重候选取不到（本轮按 v1 判重，不影响抽取）: %s", e)\n'
     '        return []'),
]
