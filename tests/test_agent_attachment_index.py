"""会话附件的**向量索引 / 大文件检索**（C 期；设计稿 `docs/archive/agent-attachment-design.md` §7）。

权威稿：§7（三条纪律逐条照抄 `memory_index`）/ §4 D1（每问一次召回）/ §6.2 第 3 条
（**先表后集合**）/ §11（选择按相关度、呈现按原文序）。

🔴 本文件要钉住的四条**都是静默的**（✅ = 已钉 / ⚠️ = 记下"这条打不红什么"）：

1. ✅ **索引坏了必须退化成"原来的路"，⛔ 不是"这些附件没有内容"** —— 写成后者的话，
   一次 Chroma 抖动就会让**所有用户**的长文档内容凭空消失，而日志里只有一条 warning。
   `recall()` 的 `None` 与 `[]` 是两个意思，这里钉 `None` 这一侧。
2. ✅ **桶的粒度是"会话"（与 `MemoryIndex` 的刻意不同）** —— `_sync` 的 `got` 少了
   `conversation_id` ⇒ 一次 `_sync` 把**同一用户其它会话**的向量全清掉，
   而表现是"另一个会话里刚传的文件忽然搜不到了"，**没有任何报错**。
3. ✅ **空桶也必须 `_sync`** —— "把删掉的那份大附件的向量清掉"只靠 `stale` 那一支。
4. ⚠️ **交集那道越权防线**：`_sync` 本身也会把幽灵清掉 ⇒ **删掉交集那一行，
   前三条会照绿**（正常数据下根本走不到它）。所以第 7 条用例**刻意把 `_sync` 打成
   no-op** 来单独守它 —— ⛔ 别把那条删了，也别以为别的用例在守它。

⚠️ 假 provider / 假 Chroma 见 `conftest._memory_vector_isolation`（autouse）。
`AttachmentIndex` 借的正是 `memory_index._shared_provider`，所以那条 patch 对它**自动生效**
（这是 `attachment_index._shared_provider` 那段 docstring 里写死的设计，⛔ 别改成直接 import）。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import text as sql_text

import octoever.agent.attachments as A
from octoever.agent.attachment_index import (
    CHUNK_CHARS,
    COLLECTION_NAME,
    AttachmentIndex,
    _chunk,
    purge,
    purge_tenant,
)
from octoever.agent.attachments import AgentAttachmentStore
from octoever.models.agent_attachment import KIND_CHUNKED, KIND_FULL, STATUS_READY

TENANT = "aidx"
USER = "alice"
CONV = "c0nvc0nvc0nv"
CONV2 = "c1nvc1nvc1nv"

#: 假 provider 认得的话题词。**有序** —— 下标就是它在向量里的那一维。
_TOPICS = ("杭州", "北京", "天气")


class _TopicProvider:
    """按**话题关键词**给向量的假 provider —— 让"相关性"在用例里可控且确定。

    🔴 为什么不用现成的 `MockEmbeddingProvider`：它是 md5 铺出来的**准随机**向量
    （相似度与语义无关）⇒ 拿它测"按相关度取前 k"等于没测，谁排第一全看运气。
    ⚠️ 与 `test_agent_memory_vector_recall.py` 里那个是**同一个形状**，两份各自一份
    是有意的：共享一个 conftest 夹具会让"改这边的假数据"波及那边。
    """

    def __init__(self, boom: bool = False):
        self._boom = boom
        self.calls: list[list[str]] = []

    async def embed(self, texts):
        if self._boom:
            raise RuntimeError("向量服务挂了")
        self.calls.append(list(texts))
        return [self._vec(t) for t in texts]

    async def embed_single(self, text):
        return (await self.embed([text]))[0]

    @staticmethod
    def _vec(t: str) -> list[float]:
        v = [0.0] * len(_TOPICS)
        for i, topic in enumerate(_TOPICS):
            if topic in t:
                v[i] = 1.0
        if not any(v):
            # 与谁都不同话题 ⇒ 给一个**与所有话题都低相似**的向量（⛔ 别用全 0，
            # 那是余弦的未定义点，排序会退化成"看插入顺序"）。
            v = [0.01] * len(_TOPICS)
        return v

    @property
    def dimension(self) -> int:
        return len(_TOPICS)

    @property
    def model_name(self) -> str:
        return "topic-test"


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """把 `data/` 根改到 `tmp_path`（同 `test_agent_attachments.py` 的做法）。

    ⛔ 绝不能让用例往仓库真实的 `data/` 里写东西 —— 而且这一条在本文件里更硬：
    `_read_parsed()` 读的就是那个目录，不隔离的话"用例读到了上一次跑剩的文件"
    会让判据变成**看运气**。
    """
    monkeypatch.setattr(A, "settings", SimpleNamespace(project_root=tmp_path))
    return tmp_path


@pytest.fixture
def provider(monkeypatch):
    """换掉那个共享 provider；断言 `embed` 调用次数用它。"""
    import octoever.agent.memory_index as mi

    p = _TopicProvider()
    monkeypatch.setattr(mi, "_shared_provider", lambda: p)
    return p


def _store(conv: str = CONV) -> AgentAttachmentStore:
    return AgentAttachmentStore(TENANT, USER, conv)


def _put(store: AgentAttachmentStore, name: str, text: str, *, kind: str = KIND_CHUNKED) -> str:
    """落一份附件（`kind` 决定它走不走检索）。返回附件 id。"""
    att_id = store.store(data=b"x" * 16, filename=name, ext="txt", kind=kind,
                         text_chars=len(text), text=text, status=STATUS_READY)
    assert att_id, "落附件失败（用例自己的前置条件没成立）"
    return att_id


def _index(conv: str = CONV) -> AttachmentIndex:
    return AttachmentIndex(TENANT, USER, conv)


def _line(topic: str, n: int = 700) -> str:
    """一行**接近单片上限**的文本（`CHUNK_CHARS`=800）。

    🔴 为什么必须这么长：`_chunk` 是**按行贪心装箱**的 ⇒ 短行会被装进**同一片**。
    拿几句短文本测"按相关度挑选"，两个话题就会落在同一个 `chunk_idx` 上
    ⇒ 那条断言测的其实是"只有一片"，**照着绿**却什么都没测。
    """
    # ⚠️ 填充词里**不能**出现 `_TOPICS` 里的任何一个词 —— 否则每一行都会命中多个话题，
    # 相关度排序变成"谁碰巧命中得多"，这条用例就不再只测它要测的那件事。
    unit = f"{topic} 的相关情况说明文字。"
    return (unit * (n // len(unit) + 1))[:n]


def _collection(tenant: str = TENANT):
    """直接拿到假集合（造幽灵 / 看里面还剩什么）。"""
    from octoever.chroma import get_chroma_client

    return get_chroma_client().get_or_create_collection(f"{tenant}_{COLLECTION_NAME}")


# ── 1. 索引坏了 ⇒ None（⛔ 不是"没有内容"）──────────────────────────

@pytest.mark.asyncio
async def test_a_broken_vector_layer_returns_none_not_an_empty_list(sandbox, monkeypatch):
    """🔴 本文件最值钱的一条：`None` = "走原来的路"，`[]` = "文件里没这段"。

    写成 `[]` 的表现是：Chroma 抖一下，**所有用户**的长文档内容从上下文里消失，
    而模型会一口咬定"这份文件里没有相关内容"—— 日志里只有一条 warning。
    """
    import octoever.agent.memory_index as mi

    _put(_store(), "报告.txt", "杭州 的天气很好。" * 5)
    monkeypatch.setattr(mi, "_shared_provider", lambda: _TopicProvider(boom=True))

    rows = _store().load()
    assert await _index().recall("杭州怎么样", rows) is None


@pytest.mark.asyncio
async def test_a_disabled_scope_never_touches_the_vector_layer(provider):
    """作用域不全 ⇒ 直接 `None`，⛔ **别去连 Chroma**（那是越权面的第一道闸）。"""
    for args in ((TENANT, USER, ""), ("", USER, CONV), (TENANT, "", CONV)):
        assert await AttachmentIndex(*args).recall("问", [{"id": "x", "kind": KIND_CHUNKED,
                                                          "status": STATUS_READY}]) is None
    assert provider.calls == []


# ── 2. 召回的是**哪一片**（不是"调到了"）────────────────────────────

@pytest.mark.asyncio
async def test_it_recalls_the_chunk_that_matches_the_question(sandbox, provider):
    store = _store()
    _put(store, "两地对比.txt", "\n".join([
        _line("杭州"),          # 片 0
        _line("北京"),          # 片 1（一行就顶满一片，装不进上面那片）
        _line("某地", 300),     # 片 2：与问题无关的填充
    ]))
    rows = store.load()

    hits = await _index().recall("北京 怎么样", rows)
    assert hits, "应当召回到片段"
    assert any("北京" in h["text"] for h in hits), "召回的片段里必须真的有关键词"
    assert all(h["attachment_id"] == rows[0]["id"] for h in hits)


@pytest.mark.asyncio
async def test_selection_is_by_relevance_but_presentation_is_by_document_order(sandbox, provider):
    """🔴 两种序**故意不同**：选择看相关度，呈现看原文先后。

    ① 模型按原文顺序读，不容易把"第 3 段"和"第 12 段"接错；
    ② 拼出来的文本越稳定，前缀缓存赔得越少（`prompt-cache-prefix-order`）。
    ⛔ 别"顺手"把返回按距离排 —— 那样同一个问题的**先后**都变，缓存全赔。
    """
    store = _store()
    # 8 片、上限 5（`RECALL_TOP_K`）：目标片**故意放在第 5 片**（0 起算），
    # 前面 5 片全是无关内容 —— 靠"位置"是选不中它的，只有靠相关度才行。
    lines = [_line("某地") for _ in range(5)]
    lines.append(_line("杭州"))
    lines += [_line("某地") for _ in range(2)]
    _put(store, "长报告.txt", "\n".join(lines))
    rows = store.load()

    hits = await _index().recall("杭州 怎么样", rows)
    idxs = [h["chunk_idx"] for h in hits]
    assert len(idxs) == 5, f"上限 5 片，实得 {idxs}"
    assert 5 in idxs, f"最相关的那片（第 5 片）必须被**选进来**，实得 {idxs}"
    assert idxs == sorted(idxs), (
        f"呈现必须按原文序（⛔ 不是按相关度），实得 {idxs}")
    assert all(h["attachment_id"] == rows[0]["id"] for h in hits)


# ── 3. 桶的粒度 = 会话（与记忆的刻意不同）──────────────────────────

@pytest.mark.asyncio
async def test_syncing_one_conversation_leaves_another_conversation_alone(sandbox, provider):
    """🔴🔴 这条钉的是 `_sync` 里那个 `where={username, conversation_id}`。

    ⛔ 少写 `conversation_id`（照抄 `memory_index` 只按 username 取 `got` 的那种写法）
    ⇒ 对会话 A 的一次 `_sync` 会把**会话 B 的向量全判成 stale 删掉**，
    而表现是"另一个会话里刚传的文件忽然搜不到了"——**没有任何报错**。
    """
    a, b = _store(CONV), _store(CONV2)
    _put(a, "甲.txt", "杭州 的天气。" * 10)
    _put(b, "乙.txt", "北京 的天气。" * 10)

    await _index(CONV).recall("杭州", a.load())
    await _index(CONV2).recall("北京", b.load())
    assert len(_collection().rows) > 1, "两个会话都该有向量"

    before = set(_collection().rows)
    # 对 A 再来一次（这次 B 的向量必须**原样活着**）
    await _index(CONV).recall("杭州", a.load())
    assert set(_collection().rows) == before, (
        "对 A 的 _sync 动了 B 的向量 —— `_sync` 的 `where` 少了 `conversation_id`")


# ── 4. 空桶也必须 `_sync`（幽灵只靠它清）────────────────────────────

@pytest.mark.asyncio
async def test_sync_runs_even_when_no_chunked_attachment_is_left(sandbox, provider):
    """🔴 「把删掉的那份大附件的向量清掉」只靠 `stale` 那一支。

    ⛔ 把 `if not wanted: return None` 提前到 `_sync` 之前（最自然的那种写法）⇒
    幽灵向量**永远留着**：表里一份大附件都没有、集合里还挂着几千片，**没有任何红灯**。
    """
    store = _store()
    _put(store, "小文件.txt", "很短。", kind=KIND_FULL)      # ⇒ wanted 为空
    rows = store.load()

    _collection().upsert(
        ids=["ghost#0"], embeddings=[[1.0, 0.0, 0.0]], documents=["幽灵内容"],
        metadatas=[{"username": USER, "conversation_id": CONV,
                    "attachment_id": "ghost", "chunk_idx": 0}],
    )
    assert "ghost#0" in _collection().rows

    assert await _index().recall("随便问问", rows) is None    # 没有大附件 ⇒ 无片段可给
    assert "ghost#0" not in _collection().rows, (
        "空桶那一趟没跑 `_sync` ⇒ 幽灵留下来了")


@pytest.mark.asyncio
async def test_a_transient_read_failure_does_not_wipe_the_index(sandbox, provider, monkeypatch):
    """🔴 读盘偶发失败 ⇒ **保住已有向量**，⛔ 不是"当成这份被删了"。

    两者混起来的后果：一次 IO 抖动把所有向量清空，下一轮**重新付一遍 embedding 的钱**
    （真金白银），而日志里只有一条 warning。
    """
    store = _store()
    att = _put(store, "长文.txt", "杭州 的天气。" * 10)
    rows = store.load()
    await _index().recall("杭州", rows)
    before = set(_collection().rows)
    assert before

    monkeypatch.setattr(AttachmentIndex, "_read_parsed", lambda self, aid: None)
    hits = await _index().recall("杭州", rows)
    assert set(_collection().rows) == before, "读盘失败把索引清空了"
    assert hits, "索引还在 ⇒ 这一轮**照常召回到**（清空的话就再也搜不到了）"


# ── 5. 懒回填：第一次建、第二次不再算向量 ───────────────────────────

@pytest.mark.asyncio
async def test_the_second_recall_does_not_recompute_vectors(sandbox, provider):
    store = _store()
    _put(store, "长文.txt", _line("杭州"))
    rows = store.load()

    # ⚠️ 数**编码过的文本条数**（⛔ 别数调用次数：一次召回 = 两次 `embed`
    # ——① `_sync` 补齐缺的片 ② `_search` 编码问句 —— 而两次都可能只有一条文本，
    # 按"批大小 > 1"去认"这是文档那批"在单片文件上会**认不出来**）。
    q = "杭州 怎么样"
    await _index().recall(q, rows)
    first = len(provider.calls)
    assert [t for c in provider.calls for t in c] == [_line("杭州"), q], (
        "第一次 = 文档那一片 + 问句，各一次")

    await _index().recall(q, rows)
    assert provider.calls[first:] == [[q]], "第二次应当只编码问句"
    assert [t for c in provider.calls for t in c] == [_line("杭州"), q, q], (
        "文档向量被重新算了一遍 —— 懒回填没生效")


# ── 6. 越权防线（白盒：单独守交集那一行）────────────────────────────

@pytest.mark.asyncio
async def test_the_intersection_line_still_holds_when_sync_cannot_clean(sandbox, provider,
                                                                       monkeypatch):
    """🔴 **这条是白盒的，专门守 `recall()` 里那句交集。**

    ⚠️ 按理说 `_sync` 自己就会把幽灵清掉 ⇒ **删掉交集那一行，前面几条会照绿**
    （正常数据下根本走不到它）。所以这里**刻意把 `_sync` 打成 no-op**，
    制造出"幽灵活得比 `_sync` 还久"的那种状态，再要求它**不许被返回**。

    `where` 在这个假客户端上足够好（metadata 对得上就命中），所以它**看起来**已经
    安全了 —— 这正是那道交集存在的理由：`where` 是过滤，⛔ 不是授权。
    """
    store = _store()
    _put(store, "真文件.txt", "杭州 的天气。" * 10)
    rows = store.load()
    await _index().recall("杭州", rows)                       # 先正常建一遍索引

    # ⚠️ 签名要跟上 `_sync`（`keep` 是 2026-10-07「卸下」那批加的）：写成 `(self, wanted)`
    # 时 `recall()` 会**抛 TypeError** ⇒ 被它自己的 fail-quiet 吞掉、整条召回退化成
    # "走原来那条路" ⇒ 本用例变成"召回返回 None"，**红得莫名其妙**（实测过）。
    # ⛔ 别改成 `*a, **kw` 那种万能签名：那就再也拦不住"`_sync` 的入参变了"这件事了。
    async def _noop(self, wanted, keep=()):
        return None
    monkeypatch.setattr(AttachmentIndex, "_sync", _noop)

    _collection().upsert(
        ids=["deadbeef#0"], embeddings=[[1.0, 0.0, 0.0]],
        documents=["这是别的会话/已删附件的内容，绝不该进这个会话的上下文"],
        metadatas=[{"username": USER, "conversation_id": CONV,
                    "attachment_id": "deadbeef", "chunk_idx": 0}],
    )
    hits = await _index().recall("杭州", rows)
    assert hits, "真文件那一片应当还被召回到"
    assert all(h["attachment_id"] != "deadbeef" for h in hits), (
        "`where` 命中了不属于本次会话表里的片 —— 交集那道防线没了")


# ── 7. 删除面（三条入口共用）───────────────────────────────────────

@pytest.mark.asyncio
async def test_purge_refuses_an_empty_condition(sandbox, provider):
    """⛔ 条件为空**不是"删一点"，是"删这个空间的全部"** —— 必须拒绝。

    少了这道闸，将来某个调用方漏传一个参数就**静默清空整个租户的附件索引**。
    """
    store = _store()
    _put(store, "长文.txt", "杭州 的天气。" * 10)
    await _index().recall("杭州", store.load())
    before = set(_collection().rows)
    assert before

    assert purge(TENANT) is False
    assert purge("") is False
    assert set(_collection().rows) == before


@pytest.mark.asyncio
async def test_purge_removes_only_the_named_attachment(sandbox, provider):
    store = _store()
    keep = _put(store, "留着.txt", "杭州 的天气。" * 10)
    drop = _put(store, "删掉.txt", "北京 的天气。" * 10)
    await _index().recall("杭州", store.load())

    assert purge(TENANT, username=USER, conversation_id=CONV, attachment_id=drop) is True
    left = {i.rsplit("#", 1)[0] for i in _collection().rows}
    assert left == {keep}, f"应当只剩留着的那个，实得 {left}"


@pytest.mark.asyncio
async def test_purge_tenant_takes_the_whole_collection(sandbox, provider):
    from octoever.chroma import get_chroma_client

    store = _store()
    _put(store, "长文.txt", _line("杭州"))
    await _index().recall("杭州", store.load())

    name = f"{TENANT}_{COLLECTION_NAME}"
    assert name in get_chroma_client().collections, "前置条件：集合该已经建出来了"

    assert purge_tenant(TENANT) is True
    assert name not in get_chroma_client().collections, "集合该被整个删掉"
    assert purge_tenant(TENANT) is True, "本来就没有 ⇒ 目标已达成，也是 True"
    assert purge_tenant("") is False


# ── 8. 分片 ────────────────────────────────────────────────────────

def test_chunking_keeps_every_line_and_respects_the_cap():
    lines = [f"第{i}行的一些内容" * 4 for i in range(60)]
    pieces = _chunk("\n".join(lines))
    assert pieces, "不该是一片都没有"
    assert all(len(p) <= CHUNK_CHARS for p in pieces), "有片超了 CHUNK_CHARS"
    joined = "\n".join(pieces)
    for line in lines:
        assert line in joined, "分片把某一行弄丢了"


def test_a_single_line_longer_than_the_cap_is_hard_split():
    """⚠️ 一份没有换行的 txt ⇒ 不硬切就会出现"一片 20 万字"，直接顶穿注入额度。"""
    pieces = _chunk("甲" * (CHUNK_CHARS * 3 + 7))
    assert len(pieces) == 4
    assert all(len(p) <= CHUNK_CHARS for p in pieces)
    assert "".join(pieces) == "甲" * (CHUNK_CHARS * 3 + 7)


def test_chunking_an_empty_text_is_an_empty_list():
    assert _chunk("") == []
    assert _chunk("   \n\n  ") == []


# ── 9. 磁盘上的前置条件（防止上面几条因为"根本没落盘"而假绿）────────

def test_the_sidecar_really_lands_on_disk(sandbox):
    """⚠️ 本文件所有召回用例都依赖"解析产物真的在盘上"。

    少了这条，`_read_parsed()` 恒 `None` ⇒ 索引恒空 ⇒ **第 2/3/4 条的 `assert hits`
    会红**（不会假绿），但第 4/5 条会以另一种理由通过 ⇒ 报告里读起来像"过了"。
    这一条把前置条件**单独钉住**，红的时候一眼看得出是哪坏了。
    """
    store = _store()
    att = _put(store, "长文.txt", "杭州 的天气。" * 10)
    p = store.text_path_of(att)
    assert p is not None and p.exists(), "解析产物没落盘"
    assert "杭州" in p.read_text(encoding="utf-8")


def test_sqlite_backed_rows_survive_a_round_trip(sandbox):
    """⚠️ 同上的"前置条件"哨兵：`load()` 拿得到 `kind`，否则分档判据全是空的。"""
    from octoever.models.base import get_meta_session

    store = _store()
    _put(store, "长文.txt", "杭州 的天气。" * 10)
    rows = store.load()
    assert rows and rows[0]["kind"] == KIND_CHUNKED and rows[0]["status"] == STATUS_READY

    n = get_meta_session().execute(
        sql_text("SELECT COUNT(*) FROM agent_attachments")).scalar()
    assert n == 1


# ── 9. 🆕 卸下（2026-10-07）：它的向量**一片都不许少** ────────────────
#
# 🔴 背景：`rows` 是 `load()` 的产物，而 `load()` **已经滤掉了卸下的那几份**
# （那是「卸下」的定义：不展示也不喂）。而 `_sync` 的清理判据是
# "集合里有、`wanted` 里没有 ⇒ 已删 ⇒ 删向量" ⇒ 不告诉它一声，
# 用户点一次「清空」就等于把那份长文档几千片向量一起删掉，
# **挂回时要重新付一遍 embedding 的钱**（真金白银 + 那一次问答明显变慢）。
# 而 detach 对用户的承诺是「只是不看它，什么都没删」。

async def test_detaching_a_long_document_keeps_its_vectors(sandbox, provider):
    """🔴 卸下一份长文档 ⇒ 它的片**一片都不许少**（`keep_ids` 存在的全部理由）。

    ⚠️ 两半都要钉：
    - 片**还在**（`keep_ids` 挡住了 stale 那一支）；
    - 但它们**也召不回**（`keep_ids` 只影响清理，⛔ 不参与召回 ——
      召回只认 `rows`，还有那道 `known` 交集）——
      只钉前一半的话，"卸下了还在喂"这条也可能绿。

    ⚠️ 必须有**第二份还挂着的长文档**：一份都没有时 `loop` 那层根本不会调
    `recall()`，`_sync` 也就不跑 ⇒ 向量自然"还在"，用例会**因为没测到**而假绿。

    变异：把 `recall()` 里那句 `keep=keep_ids or ()` 改成 `keep=()`
    ⇒ 卸下之后那些片被当"已删"清掉 ⇒ 本条变红。
    """
    store = _store()
    gone = _put(store, "要卸的.txt", _line("杭州"))
    stay = _put(store, "留着的.txt", _line("北京"))
    assert await _index().recall("杭州", store.load(), keep_ids=[]), "前置条件：索引先建起来"

    def _chunks_of(att: str) -> list[str]:
        got = _collection().get(
            where={"username": USER, "conversation_id": CONV}).get("ids") or []
        return sorted(i for i in got if i.startswith(f"{att}#"))

    before = _chunks_of(gone)
    assert before, "索引里没有它的片 ⇒ 这条用例根本测不到清理那一步"

    assert store.detach([gone]) == 1
    mounted = store.load()
    assert [r["id"] for r in mounted] == [stay], "前置条件：卸下的那份不在注入面里了"

    hits = await _index().recall("杭州", mounted, keep_ids=store.detached_ids())

    assert _chunks_of(gone) == before, (
        "卸下把它的向量清掉了 —— 那不是「只是不看它」，是把挂回的成本悄悄转嫁给用户")
    assert all(h["attachment_id"] != gone for h in (hits or [])), (
        "卸下的文件被召回了 —— 那就是「卸下了还在喂」")
