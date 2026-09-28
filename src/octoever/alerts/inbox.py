"""站内通知收件箱的读写（`user_notifications` 表的**唯一**查询处）。

## 🔴 它和外发告警是两个东西

`alerts/store.py` 管的是**发送流水**（`alert_history`：一行 = 一次投递尝试，
行上**没有 owner 列**）。本模块管的是**收件箱**（一行 = 一条发给某个人的通知，
**有 owner、有已读**）。⛔ 两者不合并、不互相回落 —— 合并会立刻造出
「同一行既是别人的投递记录又是我的未读」这种行。

## 🔴 本模块的中心不变式：**结构上够不到在场值、也不值不值得说**（判在调用方）

⚠️ **原话曾是「永远写、绝不判在场」，2026-09-28 当天被用户推翻**：站内行现在**只在**
「值得说（`_worth_telling`）**且**用户不在场（`_stale`）」时写，与站外推送同源、
要么都有要么都没有。理由见 `task_notice.py::_worth_telling` 与设计稿 §9.12 ④。

🔴 但**那一半仍然是**：两道判定都在 **`task_notice.py::deliver_task_notice`**，
本模块**结构上够不到它们** —— 写入信封 `InboxItem` 没有 `last_viewed_at` 字段，
`add()` 只收它一个。谁想在这里加一句「用户在看着就不写」，会先撞上
「那个值根本拿不到」，而不是撞上一句评审意见。
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError

logger = logging.getLogger(__name__)

#: 每个 (租户, 用户) 保留的**总**行数上限。⚠️ **裁剪不区分已读** —— 超出上限的未读行
#: 会被一起删掉（有意的：「什么时候发生的」比「读没读」更决定一条通知还有没有用，
#: 而更早的那些早已由**站外推送**承担过时效）。
#: 取 200（而不是 `alert_history` 的 1000）：收件箱只承载**发起人自己的**任务事件，
#: 重度用户一天几条 ⇒ 200 行足够覆盖「出差一周回来翻一遍」，而更小的表让
#: 「未读不单建索引」成立（见 `models/notifications.py` 的 `ix_..._owner_created`）。
_RETENTION = 200

#: 幂等键的两类前缀。**格式归本模块所有**（`ref_id` 才是领域引用）。
_KEY_TERMINAL = "terminal"
_KEY_APPROVAL = "approval"


def dedupe_key_of(kind: str, task_id: str, ref_id: str) -> str:
    """算一条通知的幂等键。

    🔴 **两类前缀是必须的，不是装饰**：

    · `terminal:<task_id>` —— 终局对一条任务**至多一次**（终态无出口）⇒ 重放必须不出第二行；
    · `approval:<decision_id>` —— 同一任务**可以多次**请求人工确认（`loop._stop_for_approval`
      的 docstring：「拒绝后模型若再发起同一次调用，会**再撞一次闸门**生成一条新的待决行」）
      ⇒ 用 `task_id` 去重会把第 2 次请求**整个吃掉**（用户永远看不到第二次要点头的事）。

    ⛔ 别只取 `task_id`：那正是上面那条静默缺口。
    """
    if kind == "waiting_human":
        return f"{_KEY_APPROVAL}:{ref_id or task_id}"
    return f"{_KEY_TERMINAL}:{task_id}"


@dataclass(frozen=True)
class InboxItem:
    """要写进收件箱的一行。

    🔴 **它结构上没有在场字段** —— 不是「省字段」，是让「判在场」在**类型上不可能**。
    本类没有 `last_viewed_at`，`NotificationInbox.add(item)` 的形参也只有它一个。
    谁想在这里加一句 `if _stale(...)`，会先撞上「拿不到那个值」，
    而不是撞上一句评审意见。

    ⚠️ 但这**不是**「本行永远写」：写不写由调用方 `task_notice.deliver_task_notice`
    决定（值得说 + 不在场两道闸，与站外推送同源）。本类只负责「决定要写了，就写对」。
    """

    tenant_id: str
    owner: str
    kind: str
    task_id: str
    title: str
    body: str
    ref_id: str
    dedupe_key: str


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _row_to_dict(row) -> dict:
    """窄投影：⛔ **不回吐** `dedupe_key` / `tenant_id` / `owner_user_id`。

    作用域是隐含的（订阅者恒为当前用户）；回吐它们等于给前端一个「可以按 owner 过滤」
    的错觉。与 `agent/task_store.py::notice_row` 的「七字段窄投影」同一纪律。
    """
    return {
        "id": row.id,
        "kind": row.kind,
        "task_id": row.task_id or "",
        "ref_id": row.ref_id or "",
        "title": row.title or "",
        "body": row.body or "",
        "read_at": row.read_at.isoformat() if row.read_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


class NotificationInbox:
    """一个 (租户, 用户) 的收件箱。**所有**查询都带这两个 WHERE。"""

    def __init__(self, tenant_id: str, owner: str):
        if not owner:
            # 🔴 这个 ValueError 是**刻意的**：`owner_user_id` 的空串在本仓的语义是
            # 「租户级」（见 `models/alerts.py` 的 `AlertChannel`），而收件箱**绝不允许**
            # 租户级行 —— 让它在构造时就炸，而不是让一条私信落进一个人人可见的桶。
            # 调用方（`task_notice.py::_write_inbox`）把它兜成「不写行 + warning」。
            raise ValueError("收件箱必须绑定到具体用户（空 owner = 租户级，本表不存在这种行）")
        self._tenant_id = tenant_id
        self._owner = owner

    # ── 内部：带作用域的基础查询 ────────────────────────────────
    def _scoped(self, session):
        """**所有**查询都从这里出发 —— 作用域只在这一处定义。"""
        from ..models.notifications import UserNotification as Model

        return session.query(Model).filter(
            Model.tenant_id == self._tenant_id,
            Model.owner_user_id == self._owner,
        )

    # ══ 写 ══════════════════════════════════════════════════════
    def add(self, item: InboxItem) -> bool:
        """写一行。**重放返回 `False`**（不是异常），任何失败都不抛。

        ## 🔴 两段事务，顺序不能换

        1. **插入并 commit**；
        2. **另起一个事务**裁剪到 `_RETENTION` 条。

        ⚠️ 与 `alerts/store.py::add_history` **刻意不同**（那边裁剪与插入同一事务）：
        同一事务的话，裁剪的一次失败会把**那一行通知**一起回滚掉 —— 而用户看不见的原因，
        是一个与他无关的删除失败。代价方向不同（`add_history` 丢一行是可再生的投递流水，
        收件箱丢一行是**用户永远看不到那条通知**）⇒ 这里插入优先、裁剪 best-effort。

        ⚠️ 幂等靠**唯一约束**而不是「先 SELECT 再 INSERT」（后者是 TOCTOU：两个执行体
        可能同时写同一条终局）。撞约束 ⇒ `IntegrityError` ⇒ 回滚 + 返回 `False`。
        """
        from ..models.base import get_meta_session
        from ..models.notifications import UserNotification as Model

        # 🔴 写侧也认**本对象**的作用域，而不是信封上那两份。
        #    不加这道闸，读侧（`_scoped`）与写侧的作用域就有**两个来源** ⇒
        #    一个租户/owner 写错的信封会**静默落进别人的收件箱**（越权写，且收件人
        #    与发件人都不会看到任何异常）。今天唯一的调用方取自同一个 notice，撞不上；
        #    这道闸存在是为了让将来那个「写错了」的调用方**响亮地**失败。
        if item.tenant_id != self._tenant_id or item.owner != self._owner:
            logger.warning(
                f"[通知] 信封作用域与收件箱不符，拒写（这本来会是一条**越权写**）："
                f"信封={item.tenant_id}/{item.owner} 收件箱={self._tenant_id}/{self._owner}")
            return False

        session = get_meta_session()
        try:
            session.add(Model(
                id=uuid.uuid4().hex[:12],
                tenant_id=item.tenant_id,
                owner_user_id=item.owner,
                kind=item.kind,
                task_id=item.task_id or "",
                ref_id=item.ref_id or "",
                title=(item.title or "")[:256],
                body=item.body or "",
                dedupe_key=item.dedupe_key,
                read_at=None,          # NULL = 未读（见模型列注释）
                created_at=_now(),
            ))
            session.commit()
        except IntegrityError:
            session.rollback()
            logger.info(f"[通知] 站内行已存在（重放），跳过：{item.dedupe_key}")
            return False
        except Exception as e:  # noqa: BLE001 —— 见模块 docstring：支线绝不带崩主线
            session.rollback()
            logger.warning(f"[通知] 写站内收件箱失败（{item.dedupe_key}）：{e}")
            return False
        finally:
            session.close()

        # ⚠️ 裁剪**再包一层**：`_trim` 内部已经吞了自己的异常，但它的 `finally: close()`
        # 之类仍可能抛 —— 而「写侧永不抛」这条不变式不该依赖另一个函数的内部正确性。
        try:
            self._trim()
        except Exception as e:  # noqa: BLE001 —— 见上：插入已提交，裁剪只是收口
            logger.warning(f"[通知] 裁剪站内收件箱抛出未预期异常（已在库的那条无损）：{e}")
        return True

    def _trim(self) -> None:
        """裁到最近 `_RETENTION` 条。**best-effort**：失败只记 warning。

        ⚠️ 必须在 `add()` 的插入**已经 commit 之后**单独调（见 `add` 的两段说明）。
        """
        from ..models.base import get_meta_session
        from ..models.notifications import UserNotification as Model

        session = get_meta_session()
        try:
            with session.no_autoflush:
                ids = [r[0] for r in self._scoped(session).with_entities(Model.id)
                       .order_by(Model.created_at.desc()).all()]
            if len(ids) > _RETENTION:
                for old_id in ids[_RETENTION:]:
                    session.query(Model).filter(Model.id == old_id).delete()
                session.commit()
        except Exception as e:  # noqa: BLE001 —— 裁剪失败不许连累已经插进去的那一行
            session.rollback()
            logger.warning(f"[通知] 裁剪站内收件箱失败（不影响已写入的那条）：{e}")
        finally:
            session.close()

    # ══ 读 ══════════════════════════════════════════════════════
    def unread_count(self) -> int:
        """未读数（`read_at IS NULL`）。**失败返回 0**（铃铛显示 0 好过整页 500）。"""
        from ..models.base import get_meta_session
        from ..models.notifications import UserNotification as Model

        session = get_meta_session()
        try:
            return int(self._scoped(session).filter(Model.read_at.is_(None)).count())
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[通知] 读未读数失败（按 0 处理）：{e}")
            return 0
        finally:
            session.close()

    def list(self, *, page: int = 1, page_size: int = 20,
             unread_only: bool = False) -> dict:
        """分页列一行。返回 `{items, total, page, page_size}`（与 crawl 的列表信封同形）。"""
        from ..models.base import get_meta_session
        from ..models.notifications import UserNotification as Model

        page = max(1, int(page))
        page_size = max(1, int(page_size))

        session = get_meta_session()
        try:
            q = self._scoped(session)
            if unread_only:
                q = q.filter(Model.read_at.is_(None))
            total = int(q.count())
            rows = (q.order_by(Model.created_at.desc())
                    .offset((page - 1) * page_size).limit(page_size).all())
            return {"items": [_row_to_dict(r) for r in rows],
                    "total": total, "page": page, "page_size": page_size}
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[通知] 读站内收件箱失败：{e}")
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
        finally:
            session.close()

    # ══ 标已读 ══════════════════════════════════════════════════
    def mark_read(self, ids: list[str]) -> int:
        """把**本人作用域内**的这些 id 标为已读，返回改动行数。

        🔴 越权在这里是**天然**被挡住的：`_scoped` 已经把 `owner_user_id` 写进 WHERE，
        别人 id 传进来 `updated == 0`。⛔ 不要「先查一遍 id 存不存在再更新」——
        那既多一次往返，又会把「别人的 id」与「不存在的 id」区分开（可被枚举）。
        """
        return self._mark(ids=ids)

    def mark_all_read(self) -> int:
        """把本人**全部未读**标为已读，返回改动行数。"""
        return self._mark(ids=None)

    def _mark(self, ids: list[str] | None) -> int:
        from ..models.base import get_meta_session
        from ..models.notifications import UserNotification as Model

        if ids is not None:
            ids = [str(i) for i in ids if str(i or "").strip()]
            if not ids:
                return 0

        session = get_meta_session()
        try:
            q = self._scoped(session).filter(Model.read_at.is_(None))
            if ids is not None:
                q = q.filter(Model.id.in_(ids))
            updated = int(q.update({Model.read_at: _now()}, synchronize_session=False))
            session.commit()
            return updated
        except Exception as e:  # noqa: BLE001
            session.rollback()
            logger.warning(f"[通知] 标已读失败：{e}")
            return 0
        finally:
            session.close()
