"""智能调度**长期记忆**的持久化 —— 读写的**唯一入口**（设计稿 §4/§7/§8）。

## 🔴 作用域内置在这个类里，不在调用方

构造时就收 `tenant_id` + `username`，**每个查询自带这两个条件** —— 与
`AgentConversationStore` 逐字同款（那是本仓安全边界的成文姿势，不是风格）。
所有方法都只在「这个租户 + 这个人」的桶里查，取不到返回空。

## 🔴 空 `username` 一律 **fail-closed**（与「缺键=开」相反，且是刻意的）

`(tenant_id, "")` 在库里是一个**真实的桶**，不是"没有作用域"：同租户所有取不到
用户名的调用者会共用它 —— A 的个人事实进 B 的提示词。所以本类不回落、不兜底：
作用域不全 ⇒ **写**直接不写（`False`）、**读**直接返回空。

⚠️ 这与①「租户能力门控」的**缺键=开**方向相反，不是笔误：那一条是**功能开关**
（关掉等于用户白白失去能力），这一条是**安全边界**（开掉等于串号）。
本仓一贯的判据是「**为空必须给原因**」，这里是给不起的那一种。

## 🔴 删除**只有一个**底层动作（§8.3）

「清空我的记忆」与「删了一条对话」**必须是同一段代码**，⛔ 别写两个删除函数 ——
分开写迟早只改一个，而用户学到的规则会变成"删除有时候管用"。
所以本类只有一个 `detach_sources()`：传入会话 id 就摘那一条来源，
传 `None` 就摘**全部**（= 清空）。**列表空了才真删条目**（§4.4）——
一条记忆可能同时来自好几条会话，⛔ 直接删会把别人贡献的那部分一起抹掉。

## 🔴 v1 去重 = 归一化哈希（§7）

命中「在册条目（`superseded_by IS NULL`）里已有同一哈希」⇒ **不写**，返回 `False`。
v2 要改成"让模型判新增还是替换第 K 条"，那时被替换的行**保留**、由 `superseded_by`
指向新行 ⇒ 所以这一列**不能**加唯一约束、去重也**不能**靠数据库（见 `models/agent_memory.py`）。
⚠️ 并发窗口：两条对话同时结束、同时抽到同一句话，两边都可能通过检查 ⇒ 写下**两条**。
**刻意不修**：代价是一条重复记忆（无害、可被清空带走），
而修它要引入跨进程锁 —— 为一件无害的事付多副本的复杂度，不划算。

## 与 `AgentTurn` 那套的关系

复用的是**姿势**：`get_meta_session()` + `try/finally close`、`uuid4().hex[:12]` 主键、
`datetime.now()` 秒级时间戳。**不**复用它的失败约定 —— 见 `add()` 里那条分界。
"""

from __future__ import annotations

import hashlib
import logging
import re
import uuid
from datetime import datetime

logger = logging.getLogger(__name__)

#: 注入进提示词的**条数**上限（防提示词膨胀；§3.1 第 4 条要的是"有量上限"）。
#: ⚠️ **截断是静默的**，所以调用方要能发现：`count()` 是同一个桶的**全量**，
#: `len(list_for_user()) < count()` 即"这一次有记忆没进提示词" ⇒ **要记 warning**。
MAX_INJECT_MEMORIES = 50

#: 召回时**参与排序**的范围上限 —— 即"看得多深"，与上面那个"注入几条"是**两个量**。
#:
#: 🔴 **为什么必须拆开（2026-10-06 第二续）**：两个量曾共用一个常量 ⇒ 相关度排序被迫
#: 发生在**截断之后**（"先砍到最新 50，再在 50 条里按相关排"）⇒ 第 51 条不管多相关都
#: 进不来，用户的表现是「我明明早跟它说过」；而 `_sync()` 的 `stale = got - want` 会把
#: 窗口外的向量**删掉** ⇒ 索引其实只是"最新 50 条的索引"，**两张表里那张索引是残缺的**。
#: 现在的形状是「**先在全量里按相关排 → 取前 `MAX_INJECT_MEMORIES` 条**」。
#:
#: ⚠️ **注入体积与每轮 token 完全没变**（仍然是 ≤ `MAX_INJECT_MEMORIES` 条）——
#: 池只管"能参与排序的范围"，不管"最终塞几条进提示词"。
#: ⚠️ 向量层不可用（`recall()` 返回 `None`）时**回落到时间序的前 N 条**，
#: 与加向量之前逐字一致 —— 池再大也不会把降级路径注入撑爆（`loop._memory_block` 里那道切片）。
MEMORY_POOL_SIZE = 500

_WS = re.compile(r"\s+")


def normalize_content(text: str) -> str:
    """去重用的归一化：折叠空白 + 统一大小写。

    🔴 **只做这两件，别顺手加**。尤其**别去标点**：`「非法集资类」` 与
    `「非法集资类。」` 差一个句号就合并，看着合理，但同一个口子会顺手把
    `「不是非法集资」` 与 `「是非法集资」` 之外的更多对子也并掉 ——
    而**误合并是静默的**（少了一条事实，没有任何红灯），
    误**不**合只是多一条重复（可见、可清空带走）。
    两种代价不对称 ⇒ v1 一律**偏保守**。
    """
    return _WS.sub(" ", (text or "").strip()).casefold()


def content_hash(text: str) -> str:
    """归一化后的 sha256（64 位十六进制，对齐 `AgentMemory.content_hash` 的 `String(64)`）。"""
    return hashlib.sha256(normalize_content(text).encode("utf-8")).hexdigest()


class AgentMemoryStore:
    """一个 (租户, 用户) 桶内的长期记忆读写。"""

    def __init__(self, tenant_id: str, username: str):
        self._tenant_id = tenant_id
        self._username = username

    # ── 内部 ──────────────────────────────────────────────────
    @property
    def _scoped(self) -> bool:
        """作用域是否可用。⚠️ 空 `username` **不是**"没有作用域"而是一个**共享桶**
        —— 见模块 docstring 顶部那条 fail-closed。"""
        return bool(self._tenant_id and self._username)

    def _mem_query(self, session):
        """**所有**记忆查询都从这里出发 —— 作用域只在这一处定义，别在调用方再写一遍。"""
        from ..models.agent_memory import AgentMemory as MemModel

        return session.query(MemModel).filter(
            MemModel.tenant_id == self._tenant_id,
            MemModel.username == self._username,
        )

    @staticmethod
    def _active(query):
        """**在册**条目 = 没有被 `superseded_by` 取代的。v1 恒为全表（该列恒 NULL），
        但过滤条件现在就写上：v2 落地时**读侧一个字都不用改**。"""
        from ..models.agent_memory import AgentMemory as MemModel

        return query.filter(MemModel.superseded_by.is_(None))

    # ── 写 ────────────────────────────────────────────────────
    def add(
        self,
        content: str,
        *,
        conversation_id: str,
        turn_seq: int = 0,
        replaces_id: str | None = None,
    ) -> bool:
        """写一条记忆。返回 `False` = **没有新增条目**（作用域不全 / 内容空 / 没有来源 /
        去重命中 / 写库失败）。

        🆕 **v2：`replaces_id` = 「这条新说法取代了那一条」**（§7）。传了就：
        新行照常插入、**旧行保留**并把 `superseded_by` 指向新行（读侧只看在册 ⇒
        旧说法立刻不再注入，但行还在，改口这件事有据可查）。

        🔴 **新行继承旧行的全部来源**（顺序去重后接了本次会话）。⛔ 别想成"只挂本次"：
        旧来源正是"这条事实还被别的会话证过"的唯一痕迹，不继承 ⇒ **删掉本次会话
        会把整条事实带走**，而它明明在 B、C 两条会话里也说过 —— 那正是 §13e 修掉的病。

        🔴 **越权/失效的 `replaces_id` 一律降级成"新增"**，⛔ 不是报错、⛔ 也不是静默忽略：
        判据是它**必须**落在本人的**在册**记忆里（`_mem_query` 带 tenant+username）
        ⇒ 模型编一个 id、或指向别人的行、或指向一条已经被取代的行，都查不到。
        ⚠️ 与 `MemoryIndex.recall()` 那道 `known` 交集同一条纪律：**安全边界是"查不到"，
        不是"不会有人传错"**。
        ⚠️ hash 判重**先于**替换判断：内容与某条在册记忆逐字相同 ⇒ 走上面那条合并来源
        的分支，此时 `replaces_id` **作废**（没有新东西可写，也就无所谓取代）。

        🆕 2026-10-06：`False` **不等于"什么都没发生"** —— 判重命中但这次来源是**新的**时，
        本函数会把 `conversation_id` **合并进那一行的来源列表**（见下方"判重命中"那段）。
        ⇒ 调用方（`memory_extract`）用它数"这次新写了几条"是对的，⛔ 但别拿它当
        "这次有没有改动库" —— 那是两件事。

        🔴 **与 `append_turn` 的分界（刻意不同，别"修"成一样）**：
        `append_turn` 对**逻辑**失败返回 `False`、对**写库异常**照抛
        （理由「DB 抖动不该连累一个已经生成好的答案」，由调用方兜）。
        记忆这里**连异常也吞掉**、一律 `False` —— 因为记忆**没有任何用户可见的失败面**：
        没写成功 = 这个人少一条记忆，没有任何人当场需要知道。
        把一条后台抽取的 DB 异常捅进答案路径，收益为零、风险是整轮作答。

        ⚠️ 代价：`False` 是**多义的**（"重复了"和"库挂了"同形）。
        ⇒ 补偿手段是**日志，而且三者的待遇刻意不同**：

        | 情形 | 日志 |
        |---|---|
        | 判重命中、**来源也已存在** | **一句都不记**（常态：同一句话反复被抽到正是 v1 要挡的东西，记 warning 等于刷屏、把真正的异常淹掉） |
        | 判重命中、**来源是新的**（合并） | `INFO`（"记忆来源已合并"）—— 这是真的改了库，要留痕 |
        | 写库失败 | `WARNING` |

        所以"没有 warning" ≠ "写成功了" —— 分辨率只能靠 `caplog` 看**有没有**那条文案，
        ⛔ 别指望从返回值上分辨。

        🔴 `conversation_id` **必填**：没有来源的记忆，两个删除入口**都够不着它**
        （§8 的隐私承诺要求"用户要能删"）⇒ 那不是"少一个字段"，是**一条删不掉的记忆**。
        """
        text = (content or "").strip()
        if not self._scoped:
            logger.warning(
                "🧠 记忆未写入：作用域不完整（tenant_id=%r, username=%r）—— "
                "空 username 是一个**共享桶**，绝不回落",
                self._tenant_id, self._username)
            return False
        if not text:
            logger.warning("🧠 记忆未写入：内容为空")
            return False
        if not conversation_id:
            logger.warning(
                "🧠 记忆未写入：没有来源会话 id —— 那样的条目两个删除入口都够不着（§8.3）")
            return False

        from ..models.agent_memory import AgentMemory as MemModel
        from ..models.base import get_meta_session

        digest = content_hash(text)
        session = get_meta_session()
        try:
            dup = self._active(self._mem_query(session)).filter(
                MemModel.content_hash == digest,
            ).first()
            if dup is not None:
                # 🆕 2026-10-06：判重命中时**合并来源**，⛔ 不再把这次的
                # `conversation_id` 直接丢掉（设计稿 §13e 的修正）。
                # 🔴 丢掉它是有代价的：同一条事实在 A、B 两条会话都说过时只记 A ⇒
                # **删 A 会把 B 也证过的那条一起删掉**（B 留下的唯一痕迹被 A 的删除带走）。
                # 这正是 `source_conversation_ids` 必须是**列表**的全部理由 ——
                # v1 现在就用上它，不再"只为 v2 预留"。
                ids = list(dup.source_conversation_ids or [])
                if conversation_id in ids:
                    return False        # 同一条会话重复抽到 ⇒ 真的什么都没变
                dup.source_conversation_ids = ids + [conversation_id]
                dup.updated_at = datetime.now()  # noqa: DTZ005 —— 同下，秒级朴素本地时间
                session.commit()
                logger.info("🧠 记忆来源已合并：%s += 会话 %s", dup.id, conversation_id)
                return False
            # 朴素本地时间（⛔ 不带 tzinfo）—— 与 `agent_turns` / `agent_conversations`
            # 的秒级口径逐字一致（`agent/evaluation.py:118` 那条注释同一决定）。
            now = datetime.now()  # noqa: DTZ005
            new_id = uuid.uuid4().hex[:12]

            # ── v2：这一条新说法取代了哪一条？（见 docstring 那段）──────────
            target = None
            if replaces_id:
                target = self._active(self._mem_query(session)).filter(
                    MemModel.id == replaces_id,
                ).first()
                if target is None:
                    # ⚠️ 记 warning 而不是静默：这一支**在正常数据下也能发生**
                    # （模型给了个过期/编造的编号）⇒ 不留痕就查不出"判重根本没生效"。
                    logger.warning(
                        "🧠 记忆替换未生效（目标不在本人的在册记忆里，按新增处理）: %s",
                        replaces_id)

            sources = [conversation_id]
            if target is not None:
                # 🔴 继承旧来源（⛔ 别只挂本次）—— 见 docstring；`dict.fromkeys` 是
                # "保序去重"，本次会话已经在旧来源里时不会重复出现。
                sources = list(dict.fromkeys(
                    list(target.source_conversation_ids or []) + [conversation_id]))

            session.add(MemModel(
                id=new_id,
                tenant_id=self._tenant_id,
                username=self._username,
                content=text,
                content_hash=digest,
                # 🔴 **列表**：v1 建的条目只有一个来源，但这个列从第一天起就是列表
                # —— v2 判重合并之后一条记忆会同时来自好几条会话（§4.4）。
                source_conversation_ids=sources,
                source_turn_seq=int(turn_seq or 0),
                created_at=now,
                updated_at=now,
            ))
            if target is not None:
                # 🔴 旧行**保留**（⛔ 不删）：它记着"用户以前是这么说的"，
                # 而 v2 的全部意义就是让改口这件事**有据可查**。
                # ⚠️ 用 `now` 而不是 `created_at`：`updated_at` 的语义是"最后一次用户写入"
                # （与 `crawl` 那边收窄过的口径一致）。
                target.superseded_by = new_id
                target.updated_at = now
            session.commit()
            if target is not None:
                logger.info("🧠 记忆替换：%s 被 %s 取代（旧行保留，来源 %d 条继承）",
                            target.id, new_id, len(sources))
        except Exception as e:  # noqa: BLE001 —— 见上面那段"连异常也吞掉"的分界
            session.rollback()
            logger.warning(
                "🧠 记忆未写入：**写库失败**（与「去重命中」不是一回事，"
                "见 add() 的 docstring）: %s", e)
            return False
        finally:
            session.close()
        return True

    # ── 读 ────────────────────────────────────────────────────
    def list_for_user(self, limit: int = MEMORY_POOL_SIZE) -> list[dict]:
        """召回层用：这个人的在册记忆，**最新在前**，最多 `limit` 条。

        🔴 **默认是"池"（`MEMORY_POOL_SIZE`），⛔ 不是"注入条数"**（2026-10-06 第二续）。
        本方法是全仓**唯一**读路径（注入 + 判重候选池两处），返回的是**候选全集**；
        "最终塞几条进提示词"由调用方在**排完相关度之后**决定（`loop._memory_block`
        传 `MAX_INJECT_MEMORIES` 给 `recall()`，再切片）。⛔ 别把默认值改回 50 ——
        那等于让**相关性排序发生在截断之后**，第 51 条起不管多相关都永远进不来。
        ⚠️ 判重那边（`memory_extract._candidates`）要的是**全量**，同一个默认值即正确。

        ℹ️ 返回**原始 `content`** —— 包 `<untrusted_document>` 是**注入层**的责任
        （§5.2：记忆跨会话永久存活 ⇒ 与历史问句**刻意相反**的处置）。
        ⛔ 别在这一层包：那样"包没包"就散在两层里，谁也说不清。

        ⚠️ 排序 `created_at DESC, id DESC`：`created_at` 是**秒级**的 ⇒ 同一秒落的
        两条并列时顺序不确定，`id` 只是**兜底让顺序稳定**（它是 uuid，不含时间语义）。
        记忆是**一组事实**、不是时序流，所以顺序本身不重要 —— 但**稳定**很重要：
        截断掉了哪几条必须每次都一样，否则"某条记忆时有时无"会变成一个查不出的现象。
        """
        if not self._scoped:
            return []
        from ..models.agent_memory import AgentMemory as MemModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            rows = (
                self._active(self._mem_query(session))
                .order_by(MemModel.created_at.desc(), MemModel.id.desc())
                .limit(int(limit or 0) or MEMORY_POOL_SIZE)
                .all()
            )
            return [
                {
                    "id": r.id,
                    "content": r.content or "",
                    # ⚠️ 源行可能已经被 TTL 删掉（§3.1 第 3 条）⇒ 这里的 id
                    # **只是标识、不是活指针**，读面要能显示「来源已过期」。
                    "source_conversation_ids": list(r.source_conversation_ids or []),
                    "source_turn_seq": int(r.source_turn_seq or 0),
                    "created_at": r.created_at,
                }
                for r in rows
            ]
        finally:
            session.close()

    def count(self) -> int:
        """这个人的**在册**记忆总数 —— 与 `list_for_user()` 的分母。

        🔴 存在的理由只有一个：**让"截断"看得见**。
        `len(list_for_user()) < count()` ⇒ 这一次有记忆没进提示词，调用方**要记 warning**。
        ⛔ 别拿它当"配额"判据（v1 没有条目总数配额，只有每次抽取的上限 N）。
        """
        if not self._scoped:
            return 0
        from sqlalchemy import func as sa_func

        from ..models.agent_memory import AgentMemory as MemModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            return int(
                self._active(self._mem_query(session))
                .with_entities(sa_func.count(MemModel.id))
                .scalar() or 0
            )
        finally:
            session.close()

    # ── 删 ────────────────────────────────────────────────────
    def detach_sources(self, conversation_id: str | None = None) -> tuple[int, int]:
        """把来源从记忆上摘掉，**列表因此空掉的条目真删**。
        返回 `(摘掉的来源数, 删掉的条目数)`。

        🔴 **这是唯一的删除实现**（§8.3，⛔ 别为「清空」再写第二个函数）：

        - `conversation_id="c0ffee..."` ⇒ 摘掉这一条来源（删一条对话的连带动作）；
        - `conversation_id=None` ⇒ 摘光**全部**来源 = **「清空我的记忆」**。

        🆕 **v2 起够得着「被取代的旧版本行」**（⛔ 不再筛 `_active`，用户 2026-10-06 拍板）：
        隐私动作必须覆盖**这个桶里的每一行**。⚠️ 代价写在下面对 `_mem_query` 的注释里。

        🔴🔴 **`None` 与 `""` 是两件事，⛔ 绝不能同形**：`None` = 清空全部，
        `""` = **无效输入**（返回 `(0, 0)` 并记 warning）。
        把空串当 `None` 认，等于「一个传错参数的调用方**静默清空用户全部记忆**」——
        本仓已经在这条上栽过一次（`notification_channels` 的 `owner_user_id` **空串非 NULL**），
        所以这里把它写成显式分支，并用例钉住。

        ⚠️ 匹配**按值取交集**，⛔ **不 JOIN `agent_conversations`**（§4.4）：
        源行被 TTL 删掉之后 JOIN 会凭空少行 ⇒ 那条记忆**再也删不掉**。
        ⚠️ 代价：把这个人**全部**在册条目读进内存再筛（不能下推到 SQL ——
        JSON 数组的包含判断跨 SQLite/MySQL 不一致，本仓不引入方言分支）。
        规模由 §3.1 的"每次最多 N 条"兜着，够用；⛔ 别为它去建一张来源关联表。
        """
        if not self._scoped:
            logger.warning("🧠 记忆未删除：作用域不完整（storage scope incomplete）")
            return (0, 0)
        if conversation_id == "":
            logger.warning(
                "🧠 记忆未删除：来源 id 是**空串**（≠ None）。空串是无效输入、"
                "**按设计不清空任何东西** —— 把它当 None 会静默清空用户全部记忆")
            return (0, 0)

        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            # 🔴🆕 **不筛 `_active`**（v2，2026-10-06 用户拍板"够得着"）——
            # 被取代的旧版本行**也在这次遍历里**。理由：删除是**隐私动作**，
            # 只清一半 = 用户以为清干净了、库里还留着他历次改口的旧说法。
            # ⛔ 别"顺手"把 `_active` 加回来：那会让「清空我的记忆」静默漏掉旧版本行，
            # 而唯一的可见表现是"用户说清空了、其实没清空"。
            # ⚠️ 代价：「保留被替换的行以便考证」只在**来源还活着**的期间成立
            # —— 来源被摘空的行一样会被真删。这是刻意的取舍。
            rows = self._mem_query(session).all()
            detached = 0
            deleted = 0
            now = datetime.now()  # noqa: DTZ005 —— 同 `add()`，秒级朴素本地时间
            for row in rows:
                ids = list(row.source_conversation_ids or [])
                if conversation_id is None:
                    if not ids:
                        # ⚠️ 理论上不可达（add() 强制要求至少一个来源），
                        # 但**别**在这里顺手删掉它：那是一条**没有来源**的记忆，
                        # 删它的判断依据不在本函数的职责里（见 add() 那条说明）。
                        continue
                    rest: list = []
                else:
                    if conversation_id not in ids:
                        continue
                    rest = [i for i in ids if i != conversation_id]
                detached += len(ids) - len(rest)
                if rest:
                    row.source_conversation_ids = rest
                    row.updated_at = now
                else:
                    session.delete(row)
                    deleted += 1
            session.commit()
        except Exception as e:  # noqa: BLE001 —— 与 add() 同一条：后台动作不外抛
            session.rollback()
            logger.warning("🧠 记忆未删除：写库失败: %s", e)
            return (0, 0)
        finally:
            session.close()

        if detached or deleted:
            logger.info(
                "🧠 记忆删除：来源 %s → 摘掉 %d 个来源、真删 %d 条",
                "（全部=清空）" if conversation_id is None else conversation_id,
                detached, deleted)
        return (detached, deleted)


# ── 空间注销的级联（设计稿 §13d）────────────────────────────────

def purge_tenant(tenant_id: str) -> int:
    """🔴 空间被注销时，把它名下**所有**记忆行删光（不分用户），返回删掉的行数。

    ⛔ **这不是 `detach_sources()` 的第二个删除函数**，那条「删除只有一个底层动作」
    （§8.3）管的是**用户动作**：清空 / 删对话都作用在"一个人的桶"里、都要讲来源语义。
    这一条是**租户生命周期**的级联 —— 整个空间都没了，桶、来源、在册与否全都没意义
    ⇒ 硬删 `WHERE tenant_id = ?`，**⛔ 不筛 `superseded_by`、⛔ 不摘来源**。

    🔴 为什么必须连表一起删（§13d）：孤儿行按 `tenant_id` 归属，只要空间 id 不复用就
    永不召回，但它是**永久垃圾**；而一旦 id 被复用（本仓的空间 id 是可自定义的短串）
    ⇒ 新空间会读到上一个空间的记忆 —— 那是**串数据**，不是垃圾。

    ⚠️ 只允许在 `TenantStore.delete()` **提交之后**调用（见那里的注释）。本函数
    **不做任何存活校验** —— 时机错了就是"把一个还活着的空间的记忆删了"，
    所以那一道判断留在调用方，且只有一处。
    """
    if not tenant_id:
        logger.warning("🧠 记忆未清除：tenant_id 为空（按设计不清任何东西）")
        return 0

    from ..models.agent_memory import AgentMemory as MemModel
    from ..models.base import get_meta_session

    session = get_meta_session()
    try:
        n = session.query(MemModel).filter(
            MemModel.tenant_id == tenant_id,
        ).delete(synchronize_session=False)
        session.commit()
    except Exception as e:  # noqa: BLE001 —— 同 detach_sources：后台动作不外抛
        session.rollback()
        logger.warning("🧠 记忆未清除（空间 %s 已注销，记忆行残留）: %s", tenant_id, e)
        return 0
    finally:
        session.close()

    if n:
        logger.info("🧠 空间注销：清除 %d 条记忆行（space=%s）", n, tenant_id)
    return int(n or 0)
