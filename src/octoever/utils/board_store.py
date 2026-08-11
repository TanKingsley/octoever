"""
业务看板存储 —— JSON 文件持久化，支持多看板。
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import asdict, dataclass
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
    """一个看板。"""
    id: str
    name: str
    cards: list[BoardCard] = None
    created_at: str = ""
    updated_at: str = ""

    def __post_init__(self):
        if self.cards is None:
            self.cards = []

    def to_dict(self) -> dict:
        d = asdict(self)
        d["cards"] = [c.to_dict() for c in self.cards]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Board":
        cards = [BoardCard.from_dict(c) for c in d.get("cards", [])]
        return cls(id=d.get("id", ""), name=d.get("name", ""), cards=cards,
                   created_at=d.get("created_at", ""), updated_at=d.get("updated_at", ""))


class BoardStore:
    """线程安全的看板存储。"""

    def __init__(self, tenant_id: str = "default"):
        base = settings.project_root / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._path = base / "boards.json"
        self._lock = threading.Lock()
        self._boards: list[Board] = []
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            if self._path.exists():
                try:
                    raw = json.loads(self._path.read_text(encoding="utf-8"))
                    self._boards = [Board.from_dict(b) for b in raw]
                    total_cards = sum(len(b.cards) for b in self._boards)
                    logger.debug(f"📋 看板数据加载: {len(self._boards)} 看板, {total_cards} 卡片, path={self._path}")
                except (json.JSONDecodeError, KeyError) as e:
                    logger.warning(f"⚠️ 看板配置文件解析失败: {self._path}, error={e}")
                    self._boards = []
            self._loaded = True

    def _save(self) -> None:
        data = [b.to_dict() for b in self._boards]
        try:
            self._path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            logger.debug(f"💾 看板数据保存: {len(self._boards)} 看板")
        except Exception as e:
            logger.error(f"❌ 看板数据保存失败: {self._path}, error={e}")
            raise

    def list_boards(self) -> list[Board]:
        self._ensure_loaded()
        with self._lock:
            return list(self._boards)

    def get_board(self, bid: str) -> Board | None:
        self._ensure_loaded()
        with self._lock:
            for b in self._boards:
                if b.id == bid:
                    return b
            return None

    def create_board(self, name: str) -> Board:
        self._ensure_loaded()
        with self._lock:
            b = Board(id=uuid.uuid4().hex[:8], name=name,
                      created_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                      updated_at=time.strftime("%Y-%m-%d %H:%M:%S"))
            self._boards.append(b)
            self._save()
            logger.info(f"📋 看板创建: name={name}, id={b.id}")
            return b

    def update_board(self, bid: str, **kwargs) -> bool:
        self._ensure_loaded()
        with self._lock:
            for b in self._boards:
                if b.id == bid:
                    for k, v in kwargs.items():
                        if hasattr(b, k):
                            setattr(b, k, v)
                    self._save()
                    logger.info(f"📋 看板更新: id={bid}, fields={list(kwargs.keys())}")
                    return True
            logger.debug(f"📋 看板不存在，无法更新: id={bid}")
        return False

    def delete_board(self, bid: str) -> bool:
        self._ensure_loaded()
        with self._lock:
            before = len(self._boards)
            self._boards = [b for b in self._boards if b.id != bid]
            if len(self._boards) < before:
                self._save()
                logger.info(f"📋 看板删除: id={bid}")
                return True
            logger.debug(f"📋 看板不存在，无法删除: id={bid}")
            return False

    def add_card(self, bid: str, question: str, sql: str,
                 chart_type: str = "bar", x_col: int = 0, y_col: int = 1) -> BoardCard | None:
        self._ensure_loaded()
        with self._lock:
            board = None
            for b in self._boards:
                if b.id == bid:
                    board = b
                    break
            if not board:
                logger.debug(f"📋 看板不存在，无法添加卡片: bid={bid}")
                return None
            card = BoardCard(id=uuid.uuid4().hex[:8], question=question, sql=sql,
                             chart_type=chart_type, x_col=x_col, y_col=y_col,
                             position=len(board.cards), width=2,
                             created_at=time.strftime("%Y-%m-%d %H:%M:%S"))
            board.cards.append(card)
            board.updated_at = time.strftime("%Y-%m-%d %H:%M:%S")
            self._save()
            logger.info(f"📋 卡片添加: bid={bid}, cid={card.id}, question={question[:50]}...")
            return card

    def update_card(self, bid: str, cid: str, **kwargs) -> bool:
        """更新卡片字段（question, chart_type, x_col, y_col 等）。"""
        self._ensure_loaded()
        with self._lock:
            for b in self._boards:
                if b.id == bid:
                    for c in b.cards:
                        if c.id == cid:
                            for k, v in kwargs.items():
                                if hasattr(c, k):
                                    setattr(c, k, v)
                            self._save()
                            logger.debug(f"📋 卡片更新: bid={bid}, cid={cid}, fields={list(kwargs.keys())}")
                            return True
            logger.debug(f"📋 卡片不存在，无法更新: bid={bid}, cid={cid}")
        return False

    def delete_card(self, bid: str, cid: str) -> bool:
        self._ensure_loaded()
        with self._lock:
            board = None
            for b in self._boards:
                if b.id == bid:
                    board = b
                    break
            if not board:
                logger.debug(f"📋 看板不存在，无法删除卡片: bid={bid}, cid={cid}")
                return False
            before = len(board.cards)
            board.cards = [c for c in board.cards if c.id != cid]
            if len(board.cards) < before:
                board.updated_at = time.strftime("%Y-%m-%d %H:%M:%S")
                self._save()
                logger.info(f"📋 卡片删除: bid={bid}, cid={cid}")
                return True
            logger.debug(f"📋 卡片不存在，无法删除: bid={bid}, cid={cid}")
            return False

    def reorder_cards(self, bid: str, card_ids: list[str]) -> bool:
        """重新排序卡片。"""
        self._ensure_loaded()
        with self._lock:
            board = None
            for b in self._boards:
                if b.id == bid:
                    board = b
                    break
            if not board:
                logger.debug(f"📋 看板不存在，无法排序卡片: bid={bid}")
                return False
            id_map = {c.id: c for c in board.cards}
            reordered = []
            for cid in card_ids:
                if cid in id_map:
                    reordered.append(id_map[cid])
                    id_map[cid].position = len(reordered)
            board.cards = reordered
            board.updated_at = time.strftime("%Y-%m-%d %H:%M:%S")
            self._save()
            logger.info(f"📋 卡片排序: bid={bid}, cards={len(reordered)}")
            return True


_stores: dict[str, BoardStore] = {}
_lock = threading.Lock()


def get_board_store(tenant_id: str = "default") -> BoardStore:
    with _lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = BoardStore(tenant_id=tenant_id)
        return _stores[tenant_id]
