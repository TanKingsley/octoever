"""
业务看板存储 —— 支持 JSON 文件和 MySQL 两种后端。
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)


@dataclass
class BoardCard:
    """看板卡片。"""
    id: str
    question: str           # 原始问题
    sql: str                # SQL
    chart_type: str = "bar" # bar | line | pie | combo | ...
    x_col: int = 0
    y_col: int = 1
    y2_col: int = 2         # 组合图第二 Y 轴
    width: int = 2          # 卡片宽度 (1-4, 共4列)
    position: int = 0       # 排序位置
    created_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "BoardCard":
        return cls(**{k: d.get(k, 0 if k in ("x_col", "y_col", "width", "position") else "")
                      for k in cls.__dataclass_fields__.keys()})


@dataclass
class Board:
    """一个看板（策展内容：owner / 可见范围 / 发布状态）。"""
    id: str
    name: str
    cards: list[BoardCard] = None
    created_at: str = ""
    updated_at: str = ""
    owner: str = ""                  # 创建人用户名；空 = 历史无主看板（全员可见）
    visibility: str = "team"         # team | role | private
    visible_roles: list = None       # visibility=role 时的角色白名单
    status: str = "published"        # draft | published
    description: str = ""            # 看板描述（画廊展示用）
    sort_order: int = 0              # 画廊手动排序（越小越靠前；新建缺省自动 max+1）

    def __post_init__(self):
        if self.cards is None:
            self.cards = []
        if self.visible_roles is None:
            self.visible_roles = []

    def to_dict(self) -> dict:
        d = asdict(self)
        d["cards"] = [c.to_dict() for c in self.cards]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Board":
        cards = [BoardCard.from_dict(c) for c in d.get("cards", [])]
        return cls(id=d.get("id", ""), name=d.get("name", ""), cards=cards,
                   created_at=d.get("created_at", ""), updated_at=d.get("updated_at", ""),
                   owner=d.get("owner", ""), visibility=d.get("visibility", "team"),
                   visible_roles=d.get("visible_roles") or [], status=d.get("status", "published"),
                   description=d.get("description", ""), sort_order=d.get("sort_order", 0))


def board_can_see(board: Board, username: str, role: str) -> bool:
    """当前用户是否能看到这个看板。

    - admin/super_admin 或 owner 恒可见；
    - 草稿仅数据团队（analyst/editor 及以上）+ owner 可见，业务(viewer)不可见；
    - private 仅 owner；role 按角色白名单；team / 历史无主(owner 空) 全员可见。
    """
    if role in ("admin", "super_admin"):
        return True
    if board.owner and board.owner == username:
        return True
    if board.status == "draft" and role not in ("analyst", "editor"):
        return False
    if board.visibility == "private":
        return bool(board.owner) and board.owner == username
    if board.visibility == "role":
        return role in (board.visible_roles or [])
    return True  # team / 历史无主


def board_can_edit(board: Board, username: str, role: str) -> bool:
    """当前用户能否编辑（改名/改可见性/发布/增删卡片/删除）这个看板。

    - admin/super_admin 恒可；
    - owner 恒可；
    - 历史无主(owner 空)看板：editor+（level>=40）可编辑，兼容现状；
    - 否则不可。
    """
    if role in ("admin", "super_admin"):
        return True
    if board.owner and board.owner == username:
        return True
    if not board.owner:
        from .permissions import get_role_level
        if get_role_level(role) >= 40:
            return True
    return False



class BoardStore:
    """看板存储（MySQL octoever_meta）。

    boards 表 ← FK CASCADE DELETE → board_cards 表
    """

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id

    @staticmethod
    def _orm_to_card(row) -> BoardCard:
        return BoardCard(
            id=row.id,
            question=row.question or "",
            sql=row.sql or "",
            chart_type=row.chart_type or "bar",
            x_col=row.x_col or 0,
            y_col=row.y_col or 0,
            y2_col=row.y2_col or 0,
            width=row.width or 2,
            position=row.position or 0,
            created_at=row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "",
        )

    @staticmethod
    def _orm_to_board(row) -> Board:
        return Board(
            id=row.id,
            name=row.name or "",
            created_at=row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "",
            updated_at=row.updated_at.strftime("%Y-%m-%d %H:%M:%S") if row.updated_at else "",
            owner=row.owner or "",
            visibility=row.visibility or "team",
            visible_roles=list(row.visible_roles or []),
            status=row.status or "published",
            description=row.description or "",
            sort_order=row.sort_order or 0,
            cards=[],  # populated separately
        )

    def list_boards(self, username: str | None = None, role: str | None = None) -> list[Board]:
        """列出看板。

        带 username/role 时按可见性过滤（业务前门用）；无参时返回租户全部看板（向后兼容）。
        """
        from ..models.base import get_meta_session
        from ..models.utilities import Board as BoardModel, BoardCard as CardModel

        session = get_meta_session()
        try:
            board_rows = session.query(BoardModel).filter(
                BoardModel.tenant_id == self._tenant_id,
            ).order_by(BoardModel.sort_order, BoardModel.updated_at.desc()).all()
            result = []
            for br in board_rows:
                board = self._orm_to_board(br)
                if username is not None and role is not None and not board_can_see(board, username, role):
                    continue
                cards = session.query(CardModel).filter(
                    CardModel.board_id == br.id,
                ).order_by(CardModel.position).all()
                board.cards = [self._orm_to_card(c) for c in cards]
                result.append(board)
            return result
        finally:
            session.close()

    def get_board(self, bid: str) -> Board | None:
        from ..models.base import get_meta_session
        from ..models.utilities import Board as BoardModel, BoardCard as CardModel

        session = get_meta_session()
        try:
            br = session.query(BoardModel).filter(
                BoardModel.id == bid,
                BoardModel.tenant_id == self._tenant_id,
            ).first()
            if not br:
                return None
            board = self._orm_to_board(br)
            cards = session.query(CardModel).filter(
                CardModel.board_id == bid,
            ).order_by(CardModel.position).all()
            board.cards = [self._orm_to_card(c) for c in cards]
            return board
        finally:
            session.close()

    def create_board(self, name: str, owner: str = "",
                     visibility: str = "team", visible_roles: list | None = None,
                     status: str = "published",
                     description: str = "", sort_order: int | None = None) -> Board:
        from sqlalchemy import func
        from ..models.base import get_meta_session
        from ..models.utilities import Board as BoardModel

        bid = uuid.uuid4().hex[:8]
        now = datetime.now()
        session = get_meta_session()
        try:
            # 缺省 sort_order 时自动取「当前租户 max+1」，保证唯一，画廊交换排序才有意义
            if sort_order is None:
                max_so = session.query(func.max(BoardModel.sort_order)).filter(
                    BoardModel.tenant_id == self._tenant_id,
                ).scalar()
                sort_order = int(max_so or 0) + 1
            row = BoardModel(
                id=bid,
                tenant_id=self._tenant_id,
                name=name,
                created_at=now,
                updated_at=now,
                owner=owner or None,
                visibility=visibility or "team",
                visible_roles=visible_roles or [],
                status=status or "published",
                description=description or "",
                sort_order=sort_order or 0,
            )
            session.add(row)
            session.commit()
            logger.info(f"📋 看板创建: name={name}, id={bid}, owner={owner or '-'}")
            return self._orm_to_board(row)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def update_board(self, bid: str, **kwargs) -> bool:
        from ..models.base import get_meta_session
        from ..models.utilities import Board as BoardModel

        session = get_meta_session()
        try:
            row = session.query(BoardModel).filter(
                BoardModel.id == bid,
                BoardModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return False
            for k, v in kwargs.items():
                if k == "cards":
                    continue  # cards updated separately
                if hasattr(row, k):
                    setattr(row, k, v)
            row.updated_at = datetime.now()
            session.commit()
            logger.info(f"📋 看板更新: id={bid}, fields={list(kwargs.keys())}")
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def delete_board(self, bid: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.utilities import Board as BoardModel

        session = get_meta_session()
        try:
            row = session.query(BoardModel).filter(
                BoardModel.id == bid,
                BoardModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return False
            session.delete(row)  # CASCADE deletes board_cards
            session.commit()
            logger.info(f"📋 看板删除: id={bid}")
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def add_card(self, bid: str, question: str, sql: str,
                 chart_type: str = "bar", x_col: int = 0, y_col: int = 1) -> BoardCard | None:
        from ..models.base import get_meta_session
        from ..models.utilities import Board as BoardModel, BoardCard as CardModel

        session = get_meta_session()
        try:
            # Verify board exists
            board = session.query(BoardModel).filter(
                BoardModel.id == bid,
                BoardModel.tenant_id == self._tenant_id,
            ).first()
            if not board:
                logger.debug(f"📋 看板不存在，无法添加卡片: bid={bid}")
                return None

            # Get current max position
            max_pos = session.query(CardModel.position).filter(
                CardModel.board_id == bid,
            ).order_by(CardModel.position.desc()).first()
            position = (max_pos[0] + 1) if max_pos and max_pos[0] is not None else 0

            cid = uuid.uuid4().hex[:8]
            now = datetime.now()
            row = CardModel(
                id=cid,
                board_id=bid,
                question=question,
                sql=sql,
                chart_type=chart_type,
                x_col=str(x_col),
                y_col=str(y_col),
                width=2,
                position=position,
                created_at=now,
            )
            session.add(row)
            board.updated_at = now
            session.commit()
            logger.info(f"📋 卡片添加: bid={bid}, cid={cid}, question={question[:50]}...")
            return self._orm_to_card(row)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def update_card(self, bid: str, cid: str, **kwargs) -> bool:
        from ..models.base import get_meta_session
        from ..models.utilities import (
            Board as BoardModel,
            BoardCard as CardModel,
            BoardCardResult as ResultModel,
        )

        session = get_meta_session()
        try:
            row = session.query(CardModel).filter(
                CardModel.id == cid,
                CardModel.board_id == bid,
            ).first()
            if not row:
                return False
            for k, v in kwargs.items():
                if hasattr(row, k):
                    setattr(row, k, v)
            if "sql" in kwargs:
                # SQL 变更 → 旧结果失效，删缓存（看板重开时以最新 SQL 重查）
                session.query(ResultModel).filter(
                    ResultModel.card_id == cid,
                    ResultModel.tenant_id == self._tenant_id,
                ).delete()
            # Touch board updated_at
            session.query(BoardModel).filter(
                BoardModel.id == bid,
            ).update({"updated_at": datetime.now()})
            session.commit()
            logger.debug(f"📋 卡片更新: bid={bid}, cid={cid}, fields={list(kwargs.keys())}")
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def delete_card(self, bid: str, cid: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.utilities import (
            Board as BoardModel,
            BoardCard as CardModel,
            BoardCardResult as ResultModel,
        )

        session = get_meta_session()
        try:
            row = session.query(CardModel).filter(
                CardModel.id == cid,
                CardModel.board_id == bid,
            ).first()
            if not row:
                return False
            # 显式删除结果缓存：兼容无 FK 级联的 SQLite 开发库（MySQL 上有 DB 级 CASCADE 兜底）
            session.query(ResultModel).filter(
                ResultModel.card_id == cid,
                ResultModel.tenant_id == self._tenant_id,
            ).delete()
            session.delete(row)
            # Touch board updated_at
            session.query(BoardModel).filter(
                BoardModel.id == bid,
            ).update({"updated_at": datetime.now()})
            session.commit()
            logger.info(f"📋 卡片删除: bid={bid}, cid={cid}")
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def reorder_cards(self, bid: str, card_ids: list[str]) -> bool:
        from ..models.base import get_meta_session
        from ..models.utilities import Board as BoardModel, BoardCard as CardModel

        session = get_meta_session()
        try:
            for i, cid in enumerate(card_ids):
                session.query(CardModel).filter(
                    CardModel.id == cid,
                    CardModel.board_id == bid,
                ).update({"position": i})
            session.query(BoardModel).filter(
                BoardModel.id == bid,
            ).update({"updated_at": datetime.now()})
            session.commit()
            logger.info(f"📋 卡片排序: bid={bid}, cards={len(card_ids)}")
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ── 卡片结果缓存 ──────────────────────────────────────────────────────

    def get_results_for_cards(self, card_ids: list[str]) -> dict:
        """批量读取卡片结果缓存。返回 {card_id: {columns, rows, updated_at}}。

        一次查询取回看板内所有卡片结果，避免前端 N 次并发请求。
        """
        from ..models.base import get_meta_session
        from ..models.utilities import BoardCardResult as ResultModel

        if not card_ids:
            return {}
        session = get_meta_session()
        try:
            rows = session.query(ResultModel).filter(
                ResultModel.card_id.in_(card_ids),
                ResultModel.tenant_id == self._tenant_id,
            ).all()
            return {
                r.card_id: {
                    "columns": r.columns or [],
                    "rows": r.rows or [],
                    "updated_at": r.updated_at.strftime("%Y-%m-%d %H:%M:%S") if r.updated_at else "",
                }
                for r in rows
            }
        finally:
            session.close()

    def save_result(self, card_id: str, columns: list, rows: list) -> bool:
        """保存卡片结果缓存（upsert，rows 上限 500 行，与分享一致）。"""
        from ..models.base import get_meta_session
        from ..models.utilities import BoardCardResult as ResultModel

        session = get_meta_session()
        try:
            row = session.query(ResultModel).filter(
                ResultModel.card_id == card_id,
                ResultModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                row = ResultModel(card_id=card_id, tenant_id=self._tenant_id)
                session.add(row)
            row.columns = columns or []
            row.rows = (rows or [])[:500]
            row.updated_at = datetime.now()
            session.commit()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def delete_result(self, card_id: str) -> bool:
        """删除某卡片的结果缓存（SQL 变更 / 卡片删除时调用）。"""
        from ..models.base import get_meta_session
        from ..models.utilities import BoardCardResult as ResultModel

        session = get_meta_session()
        try:
            n = session.query(ResultModel).filter(
                ResultModel.card_id == card_id,
                ResultModel.tenant_id == self._tenant_id,
            ).delete()
            session.commit()
            return n > 0
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


# ── 全局单例 ─────────────────────────────────────────────────────────────

_stores: dict[str, BoardStore] = {}
_lock = threading.Lock()


def get_board_store(tenant_id: str = "default") -> BoardStore:
    with _lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = BoardStore(tenant_id=tenant_id)
        return _stores[tenant_id]
