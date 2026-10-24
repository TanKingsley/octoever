"""会话附件的**向量索引**（大文件检索；设计稿 `docs/archive/agent-attachment-design.md` §7）。

形状**逐条照抄** `agent/memory_index.py` —— 那份 docstring 里的三条纪律在这里一字不改
地成立，⛔ 别以为"附件更简单"就能省掉任何一条：

1. 🔴 **`where` 不是安全边界** —— 它是过滤，不是授权。强制边界是 `recall()` 里把命中
   与**本人表**（`AgentAttachmentStore.load()` 的产物）取交集那一步。
   ⚠️ **删掉它，在正常数据下不会有任何红灯**（越权与"不存在"的返回值长得一样）。
2. 🔴 **两张不平级**：MySQL 表是真值、向量集合**可丢可重建** ⇒ `recall()`
   **任何失败一律 `None`**，⛔ **不是 `[]`**。`[]` 的语义是"检索了，没有相关的"
   —— 那会把"索引挂了"谎报成"文件里没这段"，而调用方据此会把大文件的内容整块丢掉。
3. 🔴 **懒回填即全部**，且**空桶也必须 `_sync`** —— 「把集合补到与表一致」和「把已删
   附件的幽灵向量清掉」是**同一次 `_sync` 的两支**，⛔ 别把"没有 `chunked` 附件"
   提前到 `_sync` 之前返回（那正是幽灵永远留着的那种写法）。

## 与 `MemoryIndex` 的**一处刻意不同**（⛔ 别照抄记忆那份）

**桶的粒度是"会话"，不是"用户"。** 记忆的桶是 `(租户, 用户)`，它的 `_sync` 按
`username` 取 `got`；附件的**检索作用域是会话级**（§4 D3）⇒ 这里的 `got` 必须按
`(username, conversation_id)` 取。⚠️ 少写 `conversation_id` 的后果是：一次 `_sync`
会把**同一个用户其它会话**的向量全判成 stale 删掉，而表现是"聊着聊着，另一个会话里
刚传的文件忽然搜不到了"——**没有任何报错**。

（集合本身仍是**一租户一集合**，与记忆同惯例；`where` 负责把范围收到会话。这正是
上面第 1 条说"`where` 不是安全边界"的地方 —— 收到会话只是**性能与正确性**，
真正的越权防线仍然是"与表取交集"那一步。）

## 分片

按**行**贪心装箱到 `CHUNK_CHARS`，⛔ 不按固定长度硬切 —— 硬切会把一句话劈成两半，
检索回来的片段读起来是断的。片与片**不重叠**：注入时是"取前 k 片"，重叠会让同一段
文字在上下文里出现两次，白花预算。⚠️ 单行本身就超长（一份没有换行的 txt）⇒ 那一行
**自己再硬切**，否则会出现"一片 20 万字"直接把注入额度顶穿。

## 成本（诚实记账）

每次 `_sync` 都要把本会话**每一份大附件**的解析产物从磁盘读一遍、重新装箱 ——
**但向量只补缺的那些**。换来的是"不用在表里加一列 `n_chunks`、也不用处理崩溃留下的
半截索引"。⚠️ 量级：50 万字的文档 ≈ 一次 500KB 读 + 一次 O(n) 装箱，**毫秒级**，
且只在这个会话真的挂了 `chunked` 附件时发生。

## 写侧没有钩子（与记忆**相同**，这是有意的）

索引只在 `recall()` 的 `_sync` 里建 —— 上传端点**一个字都不用改**。⚠️ 代价：
新传的大文件要等到**第一次提问**才被索引（那一轮会慢一点）。⛔ 别顺手在
`routes_agent.py` 的上传里加一次 `await index.ensure()`：那会让"索引坏了"从
"一次召回退化成原文开头"变成"**上传直接失败**"，而后者是用户可见的故障。
"""

from __future__ import annotations

import logging
from typing import Any, Iterable

from ..models.agent_attachment import KIND_CHUNKED, STATUS_READY

logger = logging.getLogger(__name__)

#: 集合名后缀。完整名 = `f"{tenant_id}_{COLLECTION_NAME}"`（本仓惯例，同 `fewshot` / `agent_memory`）。
COLLECTION_NAME = "agent_attach"

#: 向量 metadata 上的四个键。前两个是 `where` 的过滤面（收租户内的会话），
#: `attachment_id` 用于**回指原文**与取交集，`chunk_idx` 是呈现时的排序锚。
_USER_KEY = "username"
_CONV_KEY = "conversation_id"
_ATT_KEY = "attachment_id"
_CHUNK_KEY = "chunk_idx"

#: 每片的目标字符数。⚠️ 与 `INJECT_MAX_CHARS`（6000）是**两个量**：那个是"一轮总共
#: 给附件多少"，这个是"一片多大"。5 片 × 800 字 ≈ 4000 字 ⇒ 一次大文件召回
#: 大约吃掉注入额度的三分之二，其余附件还有位置。
CHUNK_CHARS = 800

#: 单次召回取几片。⚠️ ⛔ **别引"k 拐点=5"那条结论** —— 那是**工具裁剪**实验的
#: （见 `agent-tool-pruning-design.md`），不是附件检索的。这个 5 是**建议值，待实测**。
RECALL_TOP_K = 5


class _Unavailable(RuntimeError):
    """向量层此刻不可用（Chroma 降级成桩 / 集合打不开）。**内部信号，不外抛。**"""


# ── 分片 ─────────────────────────────────────────────────────────────

def _chunk(text: str) -> list[str]:
    """把解析出来的长文本按行装箱成若干片。⛔ 不抛异常（空文本 ⇒ `[]`）。"""
    pieces: list[str] = []
    buf = ""
    for line in (text or "").split("\n"):
        line = line.strip()
        if not line:
            continue
        if len(line) > CHUNK_CHARS:
            # 单行超长 ⇒ 它自己硬切。⚠️ 必须先 flush：混进 buf 会把两行焊在一起。
            if buf:
                pieces.append(buf)
                buf = ""
            for i in range(0, len(line), CHUNK_CHARS):
                pieces.append(line[i:i + CHUNK_CHARS])
            continue
        if buf and len(buf) + 1 + len(line) > CHUNK_CHARS:
            pieces.append(buf)
            buf = line
        else:
            buf = f"{buf}\n{line}" if buf else line
    if buf:
        pieces.append(buf)
    return pieces


#: 🔴 片 id 的形状 = `f"{附件id}#{序号}"`，**只有这一处定义** —— 解析那一侧同理。
#: ⚠️ 附件 id 是 `uuid4().hex[:12]`（`attachments.py::store`）⇒ **纯十六进制、不含 `#`**
#: ⇒ `rsplit("#", 1)` 一定能切开。⛔ 若将来改了 id 生成规则，这条前提就没了。
def _chunk_id(attachment_id: str, idx: int) -> str:
    return f"{attachment_id}#{idx}"


def _att_of(chunk_id: str) -> str:
    return chunk_id.rsplit("#", 1)[0]


# ── 主类 ─────────────────────────────────────────────────────────────

class AttachmentIndex:
    """一个 `(租户, 用户, 会话)` 三元组的大文件索引。**短命对象** —— 每次召回 new 一个。"""

    def __init__(self, tenant_id: str, username: str, conversation_id: str):
        self._tenant_id = tenant_id
        self._username = username
        self._conversation_id = conversation_id
        self._client: Any = None
        self._collection: Any = None

    @property
    def scoped(self) -> bool:
        """与 `AgentAttachmentStore._scoped` **同一条口径**（三个维度缺一不可）。"""
        return bool(self._tenant_id and self._username and self._conversation_id)

    # ── 唯一入口 ──────────────────────────────────────────────

    async def recall(
        self, question: str, rows: list[dict], limit: int = RECALL_TOP_K,
        keep_ids: list[str] | None = None,
    ) -> list[dict] | None:
        """按**相关性**挑出长文档里最相关的几片；**任何失败一律 `None`**。

        `None` 的语义 = **"走原来的那条路"**（调用方落回"读全文截断"），
        ⛔ 不是"这些附件没有内容"。这个区别是本模块最重要的一条。

        Args:
            question: 本轮用户问句（检索的 query）。
            rows: **本会话的全部附件**（`AgentAttachmentStore.load()` 的产物，上传先后）。
            limit: 最多返回几片。`<= 0` ⇒ 直接 `None`。

        🔴 返回的每一项都**必定**属于 `rows` 里某一份 `chunked` 附件（交集那道校验）；
        顺序**不是**相关度序 —— 选择按相关度，**呈现按原文序**（见下面那段注释）。

        🆕 `keep_ids` = **要把向量保住的那几份**（当前实现里就是「被用户卸下的」，
        `AgentAttachmentStore.detached_ids()` 的产物）。它**只影响清理、不影响召回**：
        没有它，`rows` 里少掉的每一份都会被 `_sync` 当成"已删"而删掉向量 ——
        而"卸下"对用户的承诺是"只是不看它，什么都没删"（`detach()` 的 docstring）。
        ⛔ 别拿它当"这些文件也要能召回"：召回面**只认 `rows`**，卸下的文件
        即使向量还在也召不回（下面那道 `known` 交集）。
        """
        if not self.scoped or limit <= 0 or not (question or "").strip():
            return None
        if not rows:
            return None
        wanted = [r for r in rows
                  if r.get("kind") == KIND_CHUNKED and r.get("status") == STATUS_READY]
        try:
            self._ensure_init()
            # 🔴 **空桶也必须 `_sync`**（同 `memory_index`）：`wanted` 为空**照样要跑** ——
            # 「把这一份大附件删掉之后它的向量还在」这种情况，`stale` 那一支是唯一的清理者。
            # ⛔ 把 `if not wanted: return None` 提前到这里（最自然的那种写法）⇒
            # 幽灵向量**永远留着**：表里一份大附件都没有、集合里还挂着几千片，
            # **没有任何红灯**（`recall()` 的交集只认表里活着的 id，所以也召不回 ——
            # 危害是"占磁盘 + 下次重建时白算一遍"，不是串数据）。
            # ⚠️ 代价可接受：空桶这一次 `missing` 为空 ⇒ **不会算任何向量**，
            # 只多一次 `get()` 往返（与记忆为每个用户做的那次同量级）。
            await self._sync(wanted, keep=keep_ids or ())
            if not wanted:
                return None
            hits = await self._search(question, limit)
        except Exception as e:  # noqa: BLE001 —— 见模块 docstring 第 2 条
            logger.warning("📎 附件向量召回不可用（本轮按原文开头注入）: %s", e)
            return None

        # 🔴 **唯一的越权防线**：`where` 不是安全边界 ⇒ 拿回来的片必须真的属于这次
        # 会话表里还活着的那几份。⛔ 别删这一步（删了在正常数据下不会有任何红灯）。
        known = {r["id"] for r in wanted}
        order = {r["id"]: i for i, r in enumerate(rows)}
        picked = [h for h in hits if h["attachment_id"] in known]
        if not picked:
            # 命中全被交集滤掉了 ⇒ 与"没召回"同一种处置：落回原来那条路。
            return None
        # 选择按相关度、**呈现按原文序**。两条理由：① 模型按原文顺序读更不容易
        # 把"第 3 段"和"第 12 段"接错；② 拼出来的文本越稳定，前缀缓存赔得越少
        # （`prompt-cache-prefix-order`：改动越靠后越便宜，而这段落在消息区末尾）。
        picked.sort(key=lambda h: (order.get(h["attachment_id"], 0), h["chunk_idx"]))
        return picked

    # ── 内部 ──────────────────────────────────────────────────

    def _ensure_init(self) -> None:
        from ..chroma import get_chroma_client, is_stub_client

        if self._client is None:
            self._client = get_chroma_client()
        # 🔴 桩客户端必须**在 embedding 之前**挡住（同 `memory_index`）：桩的 `upsert`
        # 是 no-op，但它上游那次 `embed()` 是**真花钱真耗时**的 ⇒ 不挡的话，
        # Chroma 一挂，每次召回都白算一遍全量。
        if is_stub_client(self._client):
            raise _Unavailable("Chroma 已降级为桩（不可达）")
        if self._collection is None:
            self._open_collection()

    def _open_collection(self) -> None:
        """打开集合并打 `embed_model` 标记；模型变了就**删集合重建**（表一个字都不动）。"""
        from ..embedding.marker import collection_model_mismatch, stamp_collection

        name = f"{self._tenant_id}_{COLLECTION_NAME}"
        self._collection = self._client.get_or_create_collection(
            name=name, metadata={"hnsw:space": "cosine"},
        )
        provider = _shared_provider()
        if collection_model_mismatch(self._collection, provider):
            logger.warning(
                "📎 附件索引的 embedding 模型已变更（现 %s / %d 维）⇒ 删集合重建；"
                "**附件行一条都没动**，下次召回按新模型重新回填",
                provider.model_name, provider.dimension,
            )
            try:
                self._client.delete_collection(name)
            except Exception:  # noqa: BLE001,S110  集合可能已被外部删掉
                pass
            self._collection = self._client.get_or_create_collection(
                name=name, metadata={"hnsw:space": "cosine"},
            )
        stamp_collection(self._collection, provider)

    async def _sync(self, wanted: list[dict], keep: Iterable[str] = ()) -> None:
        """把集合补齐到与**表**一致：缺的补上、多出来的（已删附件）删掉。

        ⚠️ `get(where=...)` 只取 id/metadata、不取向量 ⇒ 每次召回多一次很轻的往返。

        ⚠️ `keep` = **本轮不算"已删"** 的那几份（卸下的，见 `recall` 的 docstring）。
        它只**收窄**清理范围，⛔ 绝不参与"要不要索引"：`wanted` 仍是唯一依据。
        """
        keep_set = {str(i) for i in (keep or ())}
        want: dict[str, str] = {}
        #: 读不到解析产物的那几份。🔴 **必须单独记着** —— 它们这一轮没进 `want`，
        #: 若不加区分就会被下面那句 stale 删掉；而"读盘偶发失败"与"用户删了文件"
        #: 是两件事：前者重建一次索引要重新付 embedding 的钱，后者才该清。
        protected: set[str] = set()
        for r in wanted:
            att = r["id"]
            text = self._read_parsed(att)
            if text is None:
                protected.add(att)
                continue
            for i, piece in enumerate(_chunk(text)):
                want[_chunk_id(att, i)] = piece

        got = list(self._collection.get(
            where={_USER_KEY: self._username, _CONV_KEY: self._conversation_id},
        ).get("ids") or [])
        got_set = set(got)

        # ⚠️ 判据必须是 `not in want and 不属于 protected and 不属于 keep`：只写前半句，
        # 上面那次"读盘失败"就会把好好的索引清掉，而**日志里只有一条 warning**；
        # 少了 `keep` 那一项，"用户卸下一份长文档"会把它几千片向量当垃圾删掉
        # （挂回时重新付一遍 embedding 的钱），而**同样只有一条 debug 日志**。
        # 🔴 `keep` 与 `protected` 是**两个不同的理由**（一个"这轮读不到"、一个"用户
        # 明说不看"），这里合并成同一个判据，⛔ 别把两个集合在赋值处合成一个 ——
        # 那样将来谁想改其中一个的理由，就会顺手改掉另一个的行为。
        stale = [i for i in got
                 if i not in want and _att_of(i) not in protected
                 and _att_of(i) not in keep_set]
        if stale:
            self._collection.delete(ids=sorted(stale))

        missing = [i for i in want if i not in got_set]
        if not missing:
            return
        docs = [want[i] for i in missing]
        embs = await _shared_provider().embed(docs)
        self._collection.upsert(
            ids=missing,
            embeddings=embs,
            documents=docs,
            metadatas=[{
                _USER_KEY: self._username,
                _CONV_KEY: self._conversation_id,
                _ATT_KEY: _att_of(i),
                _CHUNK_KEY: int(i.rsplit("#", 1)[1]),
            } for i in missing],
        )
        logger.debug("📎 附件索引回填：%d 片", len(missing))

    def _read_parsed(self, attachment_id: str) -> str | None:
        """读这份附件的**解析产物**；读不到 / 没有 ⇒ `None`（⛔ 不是空串）。

        ⚠️ `None` 与 `""` 必须分开：`classify()` 只给**真有文本**的附件落旁挂，
        「没有这个文件」是**正常情形**而不是"文件是空的"；而上游 `_sync` 对
        `None` 的处置是"保住已有向量"，对空串的处置是"一份都没有"。
        """
        from .attachments import AgentAttachmentStore

        p = AgentAttachmentStore(
            self._tenant_id, self._username, self._conversation_id,
        ).text_path_of(attachment_id)
        if p is None:
            return None
        try:
            return p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            logger.warning("📎 附件解析产物读取失败（这份这轮不索引）: %s err=%s", p, e)
            return None

    async def _search(self, question: str, limit: int) -> list[dict]:
        emb = await _shared_provider().embed_single(question)
        res = self._collection.query(
            query_embeddings=[emb],
            n_results=int(limit),
            where={_USER_KEY: self._username, _CONV_KEY: self._conversation_id},
        ) or {}
        ids = (res.get("ids") or [[]])[0] or []
        docs = (res.get("documents") or [[]])[0] or []
        out: list[dict] = []
        for cid, doc in zip(ids, docs):
            try:
                idx = int(str(cid).rsplit("#", 1)[1])
            except (IndexError, ValueError):
                # 不是本模块写进去的形状（换了 id 生成规则 / 集合被别的代码写过）
                # ⇒ 丢掉它，⛔ 别让它把整次召回炸掉（那会退化成"按原文开头注入"）。
                continue
            out.append({"attachment_id": _att_of(str(cid)),
                        "chunk_idx": idx, "text": doc or ""})
        return out


# ── provider（与记忆**共用同一个单例**）──────────────────────────────

def _shared_provider():
    """进程级单例 —— **直接借用 `memory_index` 的那一个**，⛔ 不自己再建一份。

    🔴 三条理由，每条单独成立：
    1. `SentenceTransformerProvider` 是**首次 `embed()` 才懒加载模型**的 ⇒ 两个模块
       各持一份 = 可能把同一个模型加载两遍（内存翻倍）。
    2. **两次调用的向量必须同一个空间** —— 编码器/维度一旦不一致，余弦相似度就没有
       意义，而表现是"排序看起来有点怪"，**不会有任何报错**。
    3. 借用它，测试里那条 `monkeypatch` （`conftest._memory_vector_isolation` patch 的
       正是 `memory_index._shared_provider`）对**本模块自动生效** —— ⛔ 别改成
       `from .memory_index import _shared_provider`（那样拿到的是**已绑定的旧函数**，
       patch 打不进来，用例会去碰真 Chroma）。
    """
    from . import memory_index

    return memory_index._shared_provider()


# ── 删除面（三条入口共用；设计稿 §6.2 第 3 条）──────────────────────

def purge(tenant_id: str, *, username: str = "", conversation_id: str = "",
          attachment_id: str = "") -> bool:
    """按 `where` 删掉这个空间集合里的**一部分**向量。

    🔴 **调用方必须"先表后集合"**（设计稿 §6.2 第 3 条）：失败后果**不对称** ——
    表删了、集合没删 ⇒ 残留的是"指向已不存在行的幽灵向量"，而它们**再也召不回**
    （`recall()` 那道交集只认表里还活着的 id）⇒ 危害降级成"占一点磁盘"；
    反过来先删集合、表删失败 ⇒ 留下的是**能召回的真数据** ⇒ 那才是串数据。

    ⚠️ 任何失败**只记 warning、不抛**：调用方是用户动作或生命周期级联，
    这里抛出去只会把"文件已经删了"变成界面上的一个 500。

    ⛔ **条件为空一律拒绝**：那不是"删一点"，那是"删这个空间的全部" ——
    整空间的那条走 `purge_tenant()`（它删的是集合本身）。少了这道闸，将来某个
    调用方漏传一个参数就会**静默清空整个租户的附件索引**。
    """
    cond: dict[str, str] = {}
    if username:
        cond[_USER_KEY] = username
    if conversation_id:
        cond[_CONV_KEY] = conversation_id
    if attachment_id:
        cond[_ATT_KEY] = attachment_id
    if not tenant_id or not cond:
        logger.warning("📎 附件向量未删除：条件不完整（整空间请走 purge_tenant）")
        return False

    from ..chroma import get_chroma_client

    name = f"{tenant_id}_{COLLECTION_NAME}"
    try:
        client = get_chroma_client()
        if not hasattr(client, "list_collections"):
            # ⚠️ ⛔ 别用 `is_stub_client()` 当判据：桩**有** `delete_collection`（no-op），
            # 拿它判会**静默返回成功**（同 `memory_index.purge_tenant` 那段）。
            logger.warning("📎 Chroma 不可达（无 list_collections）⇒ 附件向量未删：%s", name)
            return False
        if name not in [_collection_name(c) for c in client.list_collections()]:
            return True                     # 本来就没有 ⇒ 目标已达成
        client.get_collection(name).delete(where=cond)
    except Exception as e:  # noqa: BLE001 —— 见上面那段"只记 warning"
        logger.warning("📎 附件向量未删除（行那份已删）: %s err=%s", name, e)
        return False
    logger.info("📎 已删附件向量 %s where=%s", name, cond)
    return True


def purge_tenant(tenant_id: str) -> bool:
    """删掉这个空间的**整个附件向量集合**；表那一份由 `attachments.purge_tenant()` 负责。

    🔴 **顺序固定：先表、后集合**（调用方在 `TenantStore.delete()` 里就是这个次序）。
    理由与 `purge()` 那段**逐字相同**。
    """
    if not tenant_id:
        return False

    from ..chroma import get_chroma_client

    name = f"{tenant_id}_{COLLECTION_NAME}"
    try:
        client = get_chroma_client()
        if not hasattr(client, "list_collections"):
            logger.warning(
                "📎 空间注销：Chroma 不可达（无 list_collections）⇒ 附件向量集合 %s "
                "**未删掉**；表那份已删，残留向量不会被召回", name)
            return False
        if name not in [_collection_name(c) for c in client.list_collections()]:
            return True                     # 本来就没有 ⇒ 目标已达成
        client.delete_collection(name)
    except Exception as e:  # noqa: BLE001
        logger.warning("📎 空间注销：附件向量集合未删掉（表那份已删）: %s err=%s", name, e)
        return False
    logger.info("📎 空间注销：已删附件向量集合 %s", name)
    return True


def _collection_name(c) -> str:
    """chroma 0.6.x 返回 `CollectionName(str)`、1.5+ 返回 Collection 对象 —— 版本容错取 name。
    （同 `memory_index._collection_name` / `retention._collection_name`，本仓已有三处转写。）"""
    if isinstance(c, str):
        return c
    return getattr(c, "name", None) or str(c)
