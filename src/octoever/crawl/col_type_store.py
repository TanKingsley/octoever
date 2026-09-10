"""栏目类型词表（col_type_suggest）存储 —— 每租户的「栏目类型」建议词库。

入口链接 `col_type`（v0.47）是自由文本打标；词表是**建议/策展层**：
- 打标 datalist / 跨站装配建议读它（有序列表即建议顺序）；
- 在链接上自填新值 → URL 写路由成功后 `ingest` 自动并入；
- 管理员在「站点档案 → 栏目词表」集中 增 / 改名 / 删 / 排序（PUT 整表 / rename）。

与 data_source_store 同范式：列表存于 meta 库 `tenants.config["col_type_suggest"]`
（JSON 顶层键），零 Alembic 迁移；写路径走 `TenantConfigStoreMixin` 共享租户锁 +
`with_for_update` 行锁（跨 store/进程串行化）。

语义：
- 词条 = 建议词字符串（trim、≤50、case-insensitive 去重）；空串不算词条。
- **缺键 = 返回默认种子**（DEFAULT_COL_TYPES，与旧前端常量同款）；**键存在（含 []）= 权威态**
  （管理员删空后不回默认）。ingest/rename 首次落盘会先铺默认种子再改，保证与缺键语义连续。
- **rename(old→new)**：词表里替换/合并词条，并同步把兄弟列表 `data_sources[].urls[]`
  中 `col_type` 与 old 匹配（ci）的行改写 new —— 同一次整包写入、原子。
  schema 认知（ds 列表项含 `urls`、行含 `col_type`）仅此处需要，属有意的窄耦合，
  `_DATA_SOURCES_KEY` 从 data_source_store 单点 import 防键名漂移。
- **删除词条不改已打标链接**（打标保留字面值，仍可筛/可装配）——由 replace 整表覆盖体现。
"""

from __future__ import annotations

import copy
import logging
import threading

from ..models.base import get_meta_session
from ..models.core import Tenant as TenantModel
from ..utils.tenant_config_store import TenantConfigStoreMixin, _config_locked
from .data_source_store import _CONFIG_KEY as _DATA_SOURCES_KEY  # 兄弟列表键名单点（rename 需改它）

logger = logging.getLogger(__name__)

_CONFIG_KEY = "col_type_suggest"

# 默认种子：与旧前端常量 COLUMN_TYPE_SUGGEST 同款（缺键首见零变化）
DEFAULT_COL_TYPES = ["时政", "经济", "民生", "社会", "文化", "政策文件",
                     "通知公告", "数据公开", "公示公告", "招标采购", "人事任免", "互动交流"]

_MAX = 50  # col_type 字面上限（与 url 行落库同源语义）


def _clean(values) -> list[str]:
    """清洗建议词：str/trim/≤50/case-insensitive 去重（保留首见大小写与顺序）。"""
    out: list[str] = []
    seen: set[str] = set()
    for raw in values or []:
        v = str(raw or "").strip()[: _MAX]
        if not v:
            continue
        key = v.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(v)
    return out


def _ci_index(items: list[str], value: str) -> int | None:
    low = value.lower()
    for i, it in enumerate(items):
        if str(it).lower() == low:
            return i
    return None


class ColTypeStore(TenantConfigStoreMixin):
    """「栏目类型」建议词库 store。写路径方法签名 = (tenant_id, ...)（锁装饰器按 args[0] 取租户）。"""

    _config_key = _CONFIG_KEY

    def _read(self, tenant_id: str):
        """返回 (session, row, cfg)：调用方负责 finally session.close()。"""
        session = get_meta_session()
        row = session.query(TenantModel).filter(TenantModel.tenant_id == tenant_id).first()
        cfg = self._get_config(session, tenant_id) if row is not None else {}
        return session, row, cfg

    # ---- 读 ----

    def list_suggestions(self, tenant_id: str) -> list[str]:
        """当前词表（深拷贝）。缺键 → 默认种子；键存在（含 []）→ 权威态清洗结果。"""
        session = get_meta_session()
        try:
            cfg = self._get_config(session, tenant_id)
            if self._config_key not in cfg:
                return list(DEFAULT_COL_TYPES)
            raw = cfg.get(self._config_key) or []
            return _clean(raw)
        finally:
            session.close()

    # ---- 写 ----

    @_config_locked
    def replace(self, tenant_id: str, words) -> list[str]:
        """整表替换（管理员保存：增 / 删 / 排序归口）。返回落库后的清洗词表。"""
        items = _clean(words)
        session, row, cfg = self._read(tenant_id)
        try:
            if row is None:
                raise ValueError("租户不存在")
            cfg[self._config_key] = items
            self._save_config(session, row, cfg)
            return list(items)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def ingest(self, tenant_id: str, values) -> int:
        """把新打标值并入词表（ci 缺则 append）。URL 写成功后调；失败由路由层吞掉（非致命）。
        缺键首见 → 先铺默认种子再补（与 list_suggestions 缺键语义连续）。返回新增条数。"""
        add = _clean(values)
        if not add:
            return 0
        session, row, cfg = self._read(tenant_id)
        try:
            if row is None:
                return 0
            if self._config_key not in cfg:
                vocab = list(DEFAULT_COL_TYPES)
            else:
                vocab = _clean(cfg.get(self._config_key) or [])
            seen = {v.lower() for v in vocab}
            added = 0
            for v in add:
                if v.lower() in seen:
                    continue
                vocab.append(v)
                seen.add(v.lower())
                added += 1
            if added:
                cfg[self._config_key] = vocab
                self._save_config(session, row, cfg)
            return added
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def rename(self, tenant_id: str, old: str, new: str) -> int:
        """改名（管理员）：词表里替换/合并词条 + 兄弟列表入口链接同步改写打标 → 单次整包写。

        - new 清洗后为空或超长 → ValueError（路由层 400）；
        - 链接匹配按 ci（与装配/筛选用字面 col_type ci 匹配同口径），old 无匹配则不改；
        - 词表：old 词条移除；new 不在词表则插回 old 原槽（若 new 已是别的词条 → 合并不插）；
          缺键先铺默认种子。返回被改写打标的入口链接条数。
        """
        new_clean = _clean([new])
        if not new_clean:
            raise ValueError("改名后的栏目类型不能为空")
        new_val = new_clean[0]
        session, row, cfg = self._read(tenant_id)
        try:
            if row is None:
                raise ValueError("租户不存在")
            old_low = (old or "").strip().lower()

            # 1) 兄弟列表：改写已打标入口链接（schema 认知见模块 docstring）
            renamed = 0
            ds_list = cfg.get(_DATA_SOURCES_KEY)
            if isinstance(ds_list, list):
                for ds in ds_list:
                    if not isinstance(ds, dict):
                        continue
                    urls = ds.get("urls")
                    if not isinstance(urls, list):
                        continue
                    for u in urls:
                        if not isinstance(u, dict):
                            continue
                        cur = (u.get("col_type") or "").strip()
                        if cur and cur.lower() == old_low:
                            u["col_type"] = new_val
                            renamed += 1

            # 2) 词表：替换/合并 old 词条
            if self._config_key not in cfg:
                vocab = list(DEFAULT_COL_TYPES)
            else:
                vocab = _clean(cfg.get(self._config_key) or [])
            old_i = _ci_index(vocab, old or "")
            if old_i is not None:
                vocab.pop(old_i)
            if _ci_index(vocab, new_val) is None:
                vocab.insert(old_i if old_i is not None else len(vocab), new_val)
            cfg[self._config_key] = vocab

            self._save_config(session, row, cfg)
            logger.info(f"栏目词表改名: tenant={tenant_id} {old or ''}→{new_val} 同步 {renamed} 条打标")
            return renamed
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


_store: ColTypeStore | None = None
_store_lock = threading.Lock()


def get_col_type_store() -> ColTypeStore:
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                _store = ColTypeStore()
    return _store
