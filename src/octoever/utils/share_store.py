"""
分享存储 —— JSON 文件持久化，生成唯一链接。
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
class Share:
    """一条分享。"""
    id: str
    question: str
    sql: str
    insight: str = ""
    columns: list = None
    rows: list = None
    chart_img: str = ""
    created_at: str = ""
    expires_at: str = ""

    def __post_init__(self):
        if self.columns is None: self.columns = []
        if self.rows is None: self.rows = []

    def to_dict(self) -> dict:
        d = asdict(self)
        d["rows"] = d["rows"][:500]  # 最多展示500行
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Share":
        return cls(**{k: d.get(k, "" if k not in ("columns", "rows") else []) for k in cls.__dataclass_fields__.keys()})


class ShareStore:
    """线程安全的分享存储。"""

    def __init__(self, tenant_id: str = "default"):
        base = settings.project_root / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._path = base / "shares.json"
        self._lock = threading.Lock()
        self._items: dict[str, Share] = {}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded: return
        with self._lock:
            if self._loaded: return
            if self._path.exists():
                try:
                    raw = json.loads(self._path.read_text(encoding="utf-8"))
                    self._items = {k: Share.from_dict(v) for k, v in raw.items()}
                    logger.debug(f"🔗 分享数据加载: {len(self._items)} 条, path={self._path}")
                except Exception as e:
                    logger.warning(f"⚠️ 分享配置文件解析失败: {self._path}, error={e}")
                    self._items = {}
            self._loaded = True

    def _save(self) -> None:
        data = {k: v.to_dict() for k, v in self._items.items()}
        from .atomic_write import atomic_write_json
        try:
            atomic_write_json(self._path, data)
        except Exception as e:
            logger.error(f"❌ 分享数据保存失败: {self._path}, error={e}")
            raise

    def create(self, question: str, sql: str, insight: str = "",
               columns: list | None = None, rows: list | None = None,
               chart_img: str = "", expire_days: int = 0) -> Share:
        self._ensure_loaded()
        with self._lock:
            sid = uuid.uuid4().hex[:8]
            expires = ""
            if expire_days > 0:
                expires = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() + expire_days * 86400))
            s = Share(id=sid, question=question, sql=sql, insight=insight,
                      columns=columns or [], rows=rows or [], chart_img=chart_img,
                      created_at=time.strftime("%Y-%m-%d %H:%M:%S"), expires_at=expires)
            self._items[sid] = s
            # 最多100条
            if len(self._items) > 100:
                oldest = sorted(self._items.keys())[:len(self._items) - 100]
                for k in oldest: del self._items[k]
            self._save()
            logger.info(f"🔗 分享创建: id={sid}, question={question[:50]}..., "
                        f"expire_days={expire_days}")
            return s

    def get(self, sid: str) -> Share | None:
        self._ensure_loaded()
        with self._lock:
            s = self._items.get(sid)
            if s and s.expires_at and s.expires_at < time.strftime("%Y-%m-%d %H:%M:%S"):
                logger.debug(f"🔗 分享已过期: id={sid}")
                return None  # 已过期
            return s

    def delete(self, sid: str) -> bool:
        self._ensure_loaded()
        with self._lock:
            if sid in self._items:
                del self._items[sid]
                self._save()
                logger.info(f"🔗 分享删除: id={sid}")
                return True
            logger.debug(f"🔗 分享不存在，无法删除: id={sid}")
            return False


_stores: dict[str, ShareStore] = {}
_lock = threading.Lock()


def get_share_store(tenant_id: str = "default") -> ShareStore:
    with _lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = ShareStore(tenant_id=tenant_id)
        return _stores[tenant_id]
