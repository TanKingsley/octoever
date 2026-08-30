"""数据源（站点资产台账）存储 —— 与采集源/落库数据源并列的空间级业务元数据。

与 CrawlSourceStore 同范式：列表存于 meta 库 tenants.config["data_sources"]（JSON），
零 Alembic 迁移。数据源 = 站点台账（名称/主域名/业务分类/标签/入口链接/备注），
采集源可「归属」一个数据源（source.data_source_id → 1:N）。

注意：此处「数据源」= 站点台账（id 前缀 sds_），与既有 NL2SQL 落库连接
（/api/v1/admin/datasources，id 前缀 ds_，source.output.datasource_id）语义不同，
两者永不合并。为避免循环 import，本模块不 import source_store / crawl.routes，
从同一份 Tenant.config 直接读 crawl_sources 键完成关联计数。

守卫语义（ValueError=业务失败 → 路由层 400）：
- create：主域名 bare_domain 归一化 + 全库去重；tags 走字符串列表清洗；
- update：主域名变更且有关联采集源 → 拒绝（防台账域名与源授权域名脱节）；
- delete：有关联采集源 → 拒绝（删除保护）；
- url：DS 内精确去重；被采集源 seeds 精确引用的入口链接禁止改名/删除（防种子悬空）。
"""

from __future__ import annotations

import copy
import logging
import threading
import uuid
from datetime import datetime

from ..models.base import get_meta_session
from ..models.core import Tenant as TenantModel
from .security import bare_domain

logger = logging.getLogger(__name__)

_CONFIG_KEY = "data_sources"

# 业务分类（前端下拉固定集合）
DS_CATEGORIES = ("新闻", "媒体", "农业", "经济", "金融", "政务", "科技",
                 "教育", "医疗", "行业论坛", "电商", "其他")

# 入口链接类型
URL_TYPES = ("home", "list", "detail", "topic", "api")  # 首页/列表页/详情页/专题页/API

# 创建后允许直接编辑的顶层字段
_EDITABLE_KEYS = ("name", "domain", "category", "tags", "description", "site_remark", "enabled")

# 入口链接可编辑字段
_URL_EDITABLE_KEYS = ("url", "url_desc", "url_type", "enabled")


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _str_list(v) -> list[str]:
    if not isinstance(v, list):
        return []
    return [str(x).strip() for x in v if isinstance(x, str) and str(x).strip()]


def _gen_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _new_data_source(item: dict, created_by: str) -> dict:
    """按默认模板构造新数据源（站点台账，enabled 默认 True）。"""
    now = _now_iso()
    return {
        "id": _gen_id("sds"),
        "name": (item.get("name") or "").strip()[:100],
        "domain": bare_domain(item.get("domain") or ""),
        "category": (item.get("category") or "其他").strip() or "其他",
        "tags": _str_list(item.get("tags")),
        "description": (item.get("description") or "").strip()[:500],
        "site_remark": (item.get("site_remark") or "").strip()[:2000],
        "enabled": bool(item.get("enabled", True)),
        "urls": [],  # 入口链接嵌套在数据源内
        "created_by": created_by,
        "created_at": now,
        "updated_at": now,
    }


def _locked(method):
    """把 store 变更方法串行化：锁覆盖「读→改→写」全段，防并发整包覆盖丢更新。"""
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper


class DataSourceStore:
    """按空间读写数据源列表（Tenant.config JSON）。线程安全。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()

    # ---- 私有（与 CrawlSourceStore 同源深拷贝语义） ----

    def _get_config(self, session, tenant_id: str) -> dict:
        row = session.query(TenantModel).filter(
            TenantModel.tenant_id == tenant_id,
        ).first()
        if row is None:
            return {}
        cfg = row.config or {}
        if not isinstance(cfg, dict):
            cfg = {}
        return copy.deepcopy(cfg)

    def _save_config(self, session, row, cfg: dict) -> None:
        row.config = dict(cfg)
        row.updated_at = datetime.now()
        session.commit()

    def _items(self, cfg: dict) -> list[dict]:
        lst = cfg.get(_CONFIG_KEY) or []
        return [copy.deepcopy(it) for it in lst if isinstance(it, dict)]

    def _items_ref(self, cfg: dict) -> list[dict]:
        """返回原引用列表（内部增删改用，调用方须负责 _save_config）。"""
        lst = cfg.get(_CONFIG_KEY) or []
        return [it for it in lst if isinstance(it, dict)]

    def _find(self, items, ds_id: str) -> dict | None:
        return next((it for it in items if it.get("id") == ds_id), None)

    def _sources(self, cfg: dict) -> list[dict]:
        """同 cfg 的采集源原引用列表（不 import source_store，避免循环依赖）。"""
        lst = cfg.get("crawl_sources") or []
        return [it for it in lst if isinstance(it, dict)]

    def _linked_count(self, cfg: dict, ds_id: str) -> int:
        return sum(1 for s in self._sources(cfg) if (s.get("data_source_id") or "") == ds_id)

    def _url_referenced(self, cfg: dict, ds_id: str, url: str) -> str:
        """某采集源 seeds 精确命中该入口链接 → 返回源名；无人引用返回空串。"""
        u = (url or "").strip()
        if not u:
            return ""
        for s in self._sources(cfg):
            if (s.get("data_source_id") or "") != ds_id:
                continue
            for seed in s.get("seeds") or []:
                if isinstance(seed, str) and seed.strip() == u:
                    return s.get("name") or s.get("id") or ""
        return ""

    def _find_url(self, ds: dict, url_id: str) -> dict | None:
        for u in ds.get("urls") or []:
            if u.get("id") == url_id:
                return u
        return None

    # ---- CRUD ----

    def list(self, tenant_id: str) -> list[dict]:
        """数据源列表（深拷贝，附 url_count / linked_source_count 展示字段）。"""
        session = get_meta_session()
        try:
            cfg = self._get_config(session, tenant_id)
            items = self._items(cfg)
            for it in items:
                it["url_count"] = len(it.get("urls") or [])
                it["linked_source_count"] = self._linked_count(cfg, it["id"])
            return items
        finally:
            session.close()

    def get(self, tenant_id: str, ds_id: str) -> dict | None:
        for it in self.list(tenant_id):
            if it.get("id") == ds_id:
                return it
        return None

    @_locked
    def create(self, tenant_id: str, item: dict, created_by: str) -> dict | None:
        """新增数据源。主域名重复 → ValueError。租户不存在返回 None。"""
        name = (item.get("name") or "").strip()
        if not name:
            raise ValueError("数据源名称不能为空")
        domain = bare_domain(item.get("domain") or "")
        if not domain:
            raise ValueError("主域名不能为空")
        new_item = _new_data_source(item, created_by)
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            if any(bare_domain(x.get("domain") or "") == domain for x in items):
                raise ValueError("主域名已存在")
            items.append(new_item)
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"数据源已创建: tenant={tenant_id}, id={new_item['id']}, name={name}")
            return dict(new_item)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_locked
    def create_batch(self, tenant_id: str, items: list[dict], created_by: str) -> tuple[int, list[dict]]:
        """批量创建数据源：单次 session + 单次配置读改写（O(N)，取代逐条 create 的 O(N²) 深拷贝）。

        `items` 为已通过路由层行级校验（SSRF/黑名单/分类）的候选行；本方法负责主域名去重
        （含批内互相去重，`bare_domain` 同源归一）。返回 (added, errors[{index, reason}])，
        `index` 为 items 下标，路由层映射回原始行号。租户不存在 → ValueError。
        """
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                raise ValueError("空间不存在")
            cfg = self._get_config(session, tenant_id)
            items_ref = self._items_ref(cfg)
            existing = {bare_domain(x.get("domain") or "") for x in items_ref}
            added = 0
            errors: list[dict] = []
            for i, item in enumerate(items):
                domain = bare_domain(item.get("domain") or "")
                if not domain or domain in existing:
                    errors.append({"index": i, "reason": f"主域名已存在: {item.get('domain') or '(空)'}"})
                    continue
                existing.add(domain)
                items_ref.append(_new_data_source(item, created_by))
                added += 1
            if added:
                cfg[_CONFIG_KEY] = items_ref
                self._save_config(session, row, cfg)
                logger.info(f"数据源批量创建: tenant={tenant_id}, added={added}")
            return added, errors
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_locked
    def update(self, tenant_id: str, ds_id: str, patch: dict) -> dict | None:
        """更新数据源可编辑字段。主域名变更 + 有关联源 → ValueError。不存在返回 None。"""
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            target = self._find(items, ds_id)
            if target is None:
                return None
            new_domain = bare_domain(patch.get("domain") or "")
            if "domain" in patch and new_domain and new_domain != bare_domain(target.get("domain") or ""):
                if self._linked_count(cfg, ds_id) > 0:
                    raise ValueError("该数据源存在关联采集源，不能修改主域名")
            for k in _EDITABLE_KEYS:
                if k in patch and patch[k] is not None:
                    if k == "tags":
                        target[k] = _str_list(patch[k])
                    elif k == "domain":
                        target[k] = new_domain
                    elif k == "name":
                        target[k] = str(patch[k]).strip()[:100]
                    elif k in ("description", "site_remark"):
                        target[k] = str(patch[k]).strip()[:2000]
                    else:
                        target[k] = patch[k]
            target["updated_at"] = _now_iso()
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"数据源已更新: tenant={tenant_id}, id={ds_id}")
            return dict(target)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_locked
    def delete(self, tenant_id: str, ds_id: str) -> bool:
        """删除数据源。有关联采集源 → ValueError（删除保护）。"""
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return False
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            if self._find(items, ds_id) is None:
                return False
            if self._linked_count(cfg, ds_id) > 0:
                raise ValueError("该数据源存在关联采集源，请先解除关联或删除采集源")
            new_items = [it for it in items if it.get("id") != ds_id]
            cfg[_CONFIG_KEY] = new_items
            self._save_config(session, row, cfg)
            logger.info(f"数据源已删除: tenant={tenant_id}, id={ds_id}")
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def source_count_for(self, tenant_id: str, ds_id: str) -> int:
        session = get_meta_session()
        try:
            cfg = self._get_config(session, tenant_id)
            return self._linked_count(cfg, ds_id)
        finally:
            session.close()

    # ---- 入口链接（嵌套在数据源内） ----

    def list_urls(self, tenant_id: str, ds_id: str) -> list[dict]:
        ds = self.get(tenant_id, ds_id)
        if ds is None:
            return None  # 数据源不存在
        return [copy.deepcopy(u) for u in (ds.get("urls") or [])]

    @_locked
    def add_url(self, tenant_id: str, ds_id: str, item: dict) -> dict | None:
        """新增入口链接：DS 内 URL 精确去重。数据源不存在返回 None。"""
        url = (item.get("url") or "").strip()
        if not url:
            raise ValueError("入口链接不能为空")
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            target = self._find(items, ds_id)
            if target is None:
                return None
            existing = [u.get("url", "").strip() for u in (target.get("urls") or [])]
            if url in existing:
                raise ValueError(f"入口链接已存在：{url}")
            url_item = {
                "id": _gen_id("su"),
                "url": url,
                "url_desc": (item.get("url_desc") or "").strip()[:200],
                "url_type": (item.get("url_type") or "list").strip() or "list",
                "enabled": bool(item.get("enabled", True)),
                "created_at": _now_iso(),
            }
            target.setdefault("urls", []).append(url_item)
            target["updated_at"] = _now_iso()
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"入口链接已添加: tenant={tenant_id}, ds={ds_id}, url={url}")
            return dict(url_item)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_locked
    def add_url_batch(self, tenant_id: str, ds_id: str, items: list[dict]) -> tuple[int, list[dict]]:
        """批量新增入口链接：单次 session + 单次配置读改写（O(N)，取代逐条 add_url 的 O(N²)）。

        `items` 为已通过路由层行级校验（http(s)/SSRF/黑名单）的候选行；本方法负责 DS 内 URL
        精确去重（含批内互相去重）。返回 (added, errors[{index, reason}])，`index` 为 items 下标。
        数据源不存在 → ValueError。
        """
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                raise ValueError("空间不存在")
            cfg = self._get_config(session, tenant_id)
            items_ref = self._items_ref(cfg)
            target = self._find(items_ref, ds_id)
            if target is None:
                raise ValueError("数据源不存在")
            existing = {u.get("url", "").strip() for u in (target.get("urls") or [])}
            added = 0
            errors: list[dict] = []
            for i, item in enumerate(items):
                url = (item.get("url") or "").strip()
                if not url:
                    errors.append({"index": i, "reason": "入口链接不能为空"})
                    continue
                if url in existing:
                    errors.append({"index": i, "reason": f"入口链接已存在：{url}"})
                    continue
                existing.add(url)
                target.setdefault("urls", []).append({
                    "id": _gen_id("su"),
                    "url": url,
                    "url_desc": (item.get("url_desc") or "").strip()[:200],
                    "url_type": (item.get("url_type") or "list").strip() or "list",
                    "enabled": bool(item.get("enabled", True)),
                    "created_at": _now_iso(),
                })
                added += 1
            if added:
                target["updated_at"] = _now_iso()
                cfg[_CONFIG_KEY] = items_ref
                self._save_config(session, row, cfg)
                logger.info(f"入口链接批量添加: tenant={tenant_id}, ds={ds_id}, added={added}")
            return added, errors
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_locked
    def update_url(self, tenant_id: str, ds_id: str, url_id: str, patch: dict) -> dict | None:
        """更新入口链接。URL 变更：DS 内去重 + 旧 url 被采集源引用 → ValueError。"""
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            target = self._find(items, ds_id)
            if target is None:
                return None
            url_item = self._find_url(target, url_id)
            if url_item is None:
                return None
            new_url = (patch.get("url") or "").strip()
            if "url" in patch and new_url and new_url != (url_item.get("url") or "").strip():
                referenced = self._url_referenced(cfg, ds_id, url_item.get("url") or "")
                if referenced:
                    raise ValueError(f"该入口链接已被采集源引用（{referenced}），请先解除引用")
                existing = [u.get("url", "").strip() for u in (target.get("urls") or [])
                            if u.get("id") != url_id]
                if new_url in existing:
                    raise ValueError(f"入口链接已存在：{new_url}")
            for k in _URL_EDITABLE_KEYS:
                if k in patch and patch[k] is not None:
                    if k == "url":
                        url_item[k] = new_url
                    elif k == "url_desc":
                        url_item[k] = str(patch[k]).strip()[:200]
                    elif k == "url_type":
                        url_item[k] = str(patch[k]).strip() or "list"
                    else:
                        url_item[k] = bool(patch[k])
            target["updated_at"] = _now_iso()
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"入口链接已更新: tenant={tenant_id}, ds={ds_id}, url_id={url_id}")
            return dict(url_item)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_locked
    def remove_url(self, tenant_id: str, ds_id: str, url_id: str) -> bool:
        """删除入口链接。URL 被采集源引用 → ValueError（防种子悬空）。"""
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return False
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            target = self._find(items, ds_id)
            if target is None:
                return False
            url_item = self._find_url(target, url_id)
            if url_item is None:
                return False
            referenced = self._url_referenced(cfg, ds_id, url_item.get("url") or "")
            if referenced:
                raise ValueError(f"该入口链接已被采集源引用（{referenced}），请先解除引用")
            target["urls"] = [u for u in (target.get("urls") or []) if u.get("id") != url_id]
            target["updated_at"] = _now_iso()
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"入口链接已删除: tenant={tenant_id}, ds={ds_id}, url_id={url_id}")
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ---- 关联采集源 ----

    def linked_sources(self, tenant_id: str, ds_id: str) -> list[dict]:
        """归属该数据源的采集源（深拷贝）。数据源不存在返回 None。"""
        session = get_meta_session()
        try:
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            if self._find(items, ds_id) is None:
                return None
            return [copy.deepcopy(s) for s in self._sources(cfg)
                    if (s.get("data_source_id") or "") == ds_id]
        finally:
            session.close()


_store: DataSourceStore | None = None
_store_lock = threading.Lock()


def get_data_source_store() -> DataSourceStore:
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                _store = DataSourceStore()
    return _store
