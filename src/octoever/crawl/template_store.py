"""用户解析模板存储 —— 租户级（Tenant.config["crawl_templates"]，admin 维护）。

与代码内置 6 preset（crawl/templates.py，只读）并列：内置模板对全租户共享、不可改删；
用户模板按租户隔离存储（本 store）。对外目录（模板市场）为「内置 + 用户」合并视图，
用户模板打 `builtin:false`（见 catalog()/resolve()）。

安全铁律（与 data_source_store 同 cell 第三键，GET /templates 对 viewer 开放且无脱敏边界）：
- 用户模板**绝不含**明文凭据（fetch.cookies/login/proxy/proxies/敏感 headers 归一化硬剥离，
  复用 redact_source_for_api 的口径——模板本身即安全体，不是「回显时再脱敏」）；
- **绝不含** seeds/allowed_domains/data_source_id/incremental（结构预设 + 落库意图，具体目标站点/落库去向建源时填）；
- source 归一化为与内置 preset 同构的十键形状，`applyTemplate` 深合并安全；
- 删除孤儿守卫：同租户 cfg 内被 cs_*.template_id 或 sds urls[*].template_id 引用 → ValueError → 路由 409。

写路径经 `_config_locked`（与 crawl_sources/data_sources 共用租户锁）+ FOR UPDATE 行锁串行化。
"""

from __future__ import annotations

import copy
import json
import logging
import threading
import uuid
from datetime import datetime

from ..models.base import get_meta_session
from ..models.core import Tenant as TenantModel
from ..utils.settings_store import get_override, set_override
from ..utils.tenant_config_store import TenantConfigStoreMixin, _config_locked
from .data_source_store import _CONFIG_KEY as _DATA_SOURCES_KEY
from .redact import redact_source_for_api
from .source_store import (
    SOURCE_TYPES,
    _int,
    _normalize_alerts,
    _normalize_drift,
    _normalize_fetch,
    _normalize_parse,
    _normalize_schedule,
)
from .source_store import _CONFIG_KEY as _CRAWL_SOURCES_KEY
from .templates import TEMPLATES, get_template
from .ua import DEFAULT_UA  # 默认 UA 唯一事实源（真实浏览器 UA）

logger = logging.getLogger(__name__)

_CONFIG_KEY = "crawl_templates"

# 模板顶层元数据键（展示 + 建源血缘说明，不含结构）
_TEMPLATE_META_KEYS = ("name", "category", "description", "hint")
# 创建/更新允许的输入顶层键（id/created_* 由 store 生成，禁止写入）
_INPUT_TOP_KEYS = _TEMPLATE_META_KEYS + ("source",)
# 模板语义上不允许携带的顶层键（结构预设不得烘焙具体目标/落库去向/运行时开关）
_FORBIDDEN_TOP_KEYS = ("seeds", "allowed_domains", "data_source_id", "incremental")
# 元数据长度上限（参照 _new_source name [:100] 先例，超长静默截断）
_MAX_META_LEN = {"name": 100, "category": 24, "description": 300, "hint": 300}
_DEFAULT_CATEGORY = "自定义"

# ════ 内置 preset 平台级覆盖（超管全局改/删，跨租户持久于 platform_settings） ════
# 存储 JSON：{"items": {<内置id>: {name/category/description/hint/source + 审计}},
#            "hidden": [<内置id>...]}
# 无「恢复默认」UI；恢复 = 清 platform_settings['crawl_templates_global'] 的对应项，
# 或对隐藏中的 id 再 PUT（update_builtin 会取消隐藏）——恢复入口见 update_builtin。
_GLOBAL_KEY = "crawl_templates_global"
_GLOBAL_EMPTY = {"items": {}, "hidden": []}


def _load_global() -> dict:
    """读平台级内置覆盖（损坏/空 → 默认）。"""
    raw = get_override(_GLOBAL_KEY)
    if not raw:
        return copy.deepcopy(_GLOBAL_EMPTY)
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return copy.deepcopy(_GLOBAL_EMPTY)
    if not isinstance(data, dict):
        return copy.deepcopy(_GLOBAL_EMPTY)
    items = data.get("items")
    hidden = data.get("hidden")
    return {
        "items": items if isinstance(items, dict) else {},
        "hidden": [h for h in hidden if isinstance(h, str)] if isinstance(hidden, list) else [],
    }


def _save_global(data: dict) -> None:
    set_override(_GLOBAL_KEY, json.dumps(data, ensure_ascii=False))


def effective_templates() -> list[dict]:
    """市场内置段（全局）：代码预设原序，hidden 跳过、override 替换，附 builtin/overridden。"""
    g = _load_global()
    out: list[dict] = []
    for t in TEMPLATES:
        tid = t.get("id")
        if tid in g["hidden"]:
            continue
        over = g["items"].get(tid)
        item = copy.deepcopy(over if isinstance(over, dict) else t)
        item["id"] = tid
        item["builtin"] = True
        if over is not None:
            item["overridden"] = True
        out.append(item)
    return out


def effective_builtin(template_id: str) -> dict | None:
    """按 id 取有效内置（hidden → None；override/原件附 builtin/overridden）。"""
    g = _load_global()
    if template_id in g["hidden"]:
        return None
    code = get_template(template_id)
    if code is None:
        return None
    over = g["items"].get(template_id)
    item = copy.deepcopy(over if isinstance(over, dict) else code)
    item["id"] = template_id
    item["builtin"] = True
    if over is not None:
        item["overridden"] = True
    return item


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _gen_id() -> str:
    return f"utpl_{uuid.uuid4().hex[:12]}"


def _normalize_template_source(value) -> dict:
    """把模板 source 规整为与内置 preset 同构的十键形状。

    - type 钳 SOURCE_TYPES（非法回退 list_page）；
    - parse/fetch/schedule/drift/alerts 值钳制**复用 source_store 同源 _normalize_\***（勿另写一份）；
    - fetch 再经 redact_source_for_api 剥离凭据（cookies/login→{}、proxy/proxies 置空、
      headers 滤敏感键）——模板必须本身即安全体；
    - output 归一到内置同构：datasource_id/target_table 强清空 + **剥 mode/file_format**
      （模板=结构预设+落库意图；剥 mode 让前端 applyTemplate「无 mode → 强制 db」与内置行为统一）；
    - 丢弃任何位置的 seeds/allowed_domains/data_source_id/incremental（显式重建，不沿拷贝）。
    """
    src = value if isinstance(value, dict) else {}
    src_type = (src.get("type") or "list_page").strip().lower()
    if src_type not in SOURCE_TYPES:
        src_type = "list_page"
    fetch = redact_source_for_api({"fetch": _normalize_fetch(src.get("fetch"))}).get("fetch") or {}
    out_val = src.get("output") if isinstance(src.get("output"), dict) else {}
    strategy = (out_val.get("conflict_strategy") or "skip").strip().lower()
    return {
        "type": src_type,
        "parse": _normalize_parse(src.get("parse")),
        "fetch": fetch,
        "schedule": _normalize_schedule(src.get("schedule")),
        "output": {
            "datasource_id": "",
            "target_table": "",
            "conflict_strategy": strategy if strategy in ("skip", "overwrite", "append") else "skip",
        },
        "respect_robots": bool(src.get("respect_robots", True)),
        "user_agent": (src.get("user_agent") or DEFAULT_UA).strip()[:128],
        "raw_retention_days": max(0, _int(src.get("raw_retention_days"), 7)),
        "drift": _normalize_drift(src.get("drift")),
        "alerts": _normalize_alerts(src.get("alerts")),
    }


def _normalize_template_item(item) -> dict:
    """顶层白名单 + 禁键 + 长度约束 → 归一化元数据与 source（不含 id/审计字段）。

    创建/更新共用；ValueError 由路由层转 400。
    """
    if not isinstance(item, dict):
        raise ValueError("请求体必须是对象")
    for k in item:
        if k not in _INPUT_TOP_KEYS:
            raise ValueError(f"模板不支持字段: {k}")
    for k in _FORBIDDEN_TOP_KEYS:
        if k in item:
            raise ValueError("模板不可包含种子/授权域名/归属站点（建源时按目标站点填写）")
    meta = {}
    for k in _TEMPLATE_META_KEYS:
        v = item.get(k)
        meta[k] = (str(v).strip() if v is not None else "")[:_MAX_META_LEN[k]]
    if not meta["name"]:
        raise ValueError("模板名称不能为空")
    if not meta["category"]:
        meta["category"] = _DEFAULT_CATEGORY
    meta["source"] = _normalize_template_source(item.get("source"))
    return meta


class CrawlTemplateStore(TenantConfigStoreMixin):
    """租户级用户解析模板存储（Tenant.config JSON 第三键，admin 维护）。"""

    _config_key = _CONFIG_KEY

    # ---- 读（无锁） ----

    def list(self, tenant_id: str) -> list[dict]:
        """本租户用户模板列表（深拷贝）。"""
        session = get_meta_session()
        try:
            return self._items(self._get_config(session, tenant_id))
        finally:
            session.close()

    def catalog(self, tenant_id: str) -> list[dict]:
        """模板市场合并目录：内置 6 preset（builtin:true）在前 + 本租户用户模板（builtin:false）。"""
        session = get_meta_session()
        try:
            cfg = self._get_config(session, tenant_id)
        finally:
            session.close()
        merged: list[dict] = []
        for t in effective_templates():
            merged.append(copy.deepcopy(t))
        for it in self._items(cfg):
            item = copy.deepcopy(it)
            item["builtin"] = False
            merged.append(item)
        return merged

    def resolve(self, tenant_id: str, template_id: str) -> dict | None:
        """按 id 解析模板（内置或本租户用户），附 builtin 标志；不存在返回 None。"""
        builtin = effective_builtin(template_id)
        if builtin is not None:
            return builtin
        session = get_meta_session()
        try:
            for it in self._items(self._get_config(session, tenant_id)):
                if it.get("id") == template_id:
                    it["builtin"] = False
                    return it
        finally:
            session.close()
        return None

    # ---- 写（@_config_locked） ----

    @_config_locked
    def create(self, tenant_id: str, item: dict, created_by: str) -> dict | None:
        """新建用户模板。租户不存在返回 None；校验失败抛 ValueError。"""
        meta = _normalize_template_item(item)
        now = _now_iso()
        new_item = {
            "id": _gen_id(),
            **meta,
            "created_by": created_by,
            "created_at": now,
            "updated_at": now,
        }
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            items.append(copy.deepcopy(new_item))
            cfg[self._config_key] = items
            self._save_config(session, row, cfg)
            logger.info(f"解析模板已创建: tenant={tenant_id}, id={new_item['id']}, name={new_item['name']}")
            return copy.deepcopy(new_item)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def update(self, tenant_id: str, template_id: str, patch: dict) -> dict | None:
        """更新用户模板（仅白名单顶层键 + source 归一化全量替换）。不存在返回 None。"""
        if not isinstance(patch, dict):
            raise ValueError("请求体必须是对象")
        for k in patch:
            if k not in _INPUT_TOP_KEYS:
                raise ValueError(f"模板不支持字段: {k}")
        for k in _FORBIDDEN_TOP_KEYS:
            if k in patch:
                raise ValueError("模板不可包含种子/授权域名/归属站点（建源时按目标站点填写）")
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            target = self._find(items, template_id)
            if target is None:
                return None
            # 既有元数据为底，patch 覆盖（支持全量/部分更新）
            cand = {k: target.get(k) for k in _TEMPLATE_META_KEYS}
            cand["source"] = target.get("source") or {}
            for k, v in patch.items():
                cand[k] = v
            meta = _normalize_template_item(cand)
            target.update(meta)
            target["updated_at"] = _now_iso()
            cfg[self._config_key] = items
            self._save_config(session, row, cfg)
            logger.info(f"解析模板已更新: tenant={tenant_id}, id={template_id}")
            return copy.deepcopy(target)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def delete(self, tenant_id: str, template_id: str) -> bool:
        """删除用户模板（孤儿守卫：被同租户源/站点入口引用 → ValueError）。不存在返回 False。"""
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return False
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            target = self._find(items, template_id)
            if target is None:
                return False
            refs = self._referenced_by(cfg, template_id)
            if refs:
                raise ValueError("该模板仍被引用，无法删除：" + "；".join(refs))
            items = [it for it in items if it.get("id") != template_id]
            cfg[self._config_key] = items
            self._save_config(session, row, cfg)
            logger.info(f"解析模板已删除: tenant={tenant_id}, id={template_id}")
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def duplicate(self, tenant_id: str, source_template_id: str, created_by: str) -> dict | None:
        """复制模板（源可为内置或本租户用户模板）。新 id，name 加「（副本）」。不存在返回 None。"""
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            base = self._find(self._items_ref(cfg), source_template_id)
            if base is None:
                base = effective_builtin(source_template_id)  # 内置 preset（含全局覆盖；hidden → None）
            if base is None:
                return None
            now = _now_iso()
            new_item = {
                "id": _gen_id(),
                "name": (str(base.get("name") or "") + "（副本）")[: _MAX_META_LEN["name"]],
                "category": (str(base.get("category") or "") or _DEFAULT_CATEGORY)[:_MAX_META_LEN["category"]],
                "description": (str(base.get("description") or ""))[:_MAX_META_LEN["description"]],
                "hint": (str(base.get("hint") or ""))[:_MAX_META_LEN["hint"]],
                "source": _normalize_template_source(base.get("source")),
                "created_by": created_by,
                "created_at": now,
                "updated_at": now,
            }
            items = self._items_ref(cfg)
            items.append(copy.deepcopy(new_item))
            cfg[self._config_key] = items
            self._save_config(session, row, cfg)
            logger.info(f"解析模板已复制: tenant={tenant_id}, src={source_template_id} -> {new_item['id']}")
            return copy.deepcopy(new_item)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _referenced_by(self, cfg: dict, template_id: str) -> list[str]:
        """孤儿守卫扫描：同 cfg（租户级）内采集源/站点入口对该模板的血缘引用 → 人类可读列表。"""
        refs: list[str] = []
        for s in cfg.get(_CRAWL_SOURCES_KEY) or []:
            if isinstance(s, dict) and (s.get("template_id") or "") == template_id:
                refs.append(f"采集源「{s.get('name') or s.get('id')}」")
        for d in cfg.get(_DATA_SOURCES_KEY) or []:
            if not isinstance(d, dict):
                continue
            for u in d.get("urls") or []:
                if isinstance(u, dict) and (u.get("template_id") or "") == template_id:
                    refs.append(f"站点「{d.get('name') or d.get('id')}」入口链接 {u.get('url', '')}")
        return refs

    # ---- 内置 preset 全局写（超管，平台级；不经租户锁） ----

    def update_builtin(self, template_id: str, patch: dict, updated_by: str) -> dict | None:
        """全局覆盖内置预设：归一化同用户模板（白名单/禁键/source 十键）。
        隐藏中的 id 被 PUT → 视为恢复并应用覆盖（删除的同 id 覆盖会先被清）。代码无此内置 → None。"""
        if get_template(template_id) is None:
            return None
        # 以代码预设为底，patch 覆盖（同用户模板 update 语义：支持全量/部分更新）
        base = get_template(template_id)
        cand = {k: base.get(k) for k in _TEMPLATE_META_KEYS}
        cand["source"] = base.get("source") or {}
        cand.update(patch if isinstance(patch, dict) else {})
        meta = _normalize_template_item(cand)  # 校验失败抛 ValueError → 路由 400
        meta["updated_by"] = updated_by
        meta["updated_at"] = _now_iso()
        g = _load_global()
        g["items"][template_id] = meta
        if template_id in g["hidden"]:
            g["hidden"].remove(template_id)  # 对隐藏中的内置 PUT = 恢复可见（文档化恢复入口）
        _save_global(g)
        logger.info(f"内置模板已全局覆盖: id={template_id} by={updated_by}")
        return {"id": template_id, "builtin": True, "overridden": True, **meta}

    def delete_builtin(self, template_id: str) -> bool:
        """全局隐藏内置预设（超管）：从所有租户市场消失。全租户仍被引用 → ValueError → 409。
        代码无此内置 → False。"""
        if get_template(template_id) is None:
            return False
        refs = self._platform_referenced_by(template_id)
        if refs:
            raise ValueError("该内置模板仍被引用（隐藏后其血缘/再保存将断裂）：" + "；".join(refs))
        g = _load_global()
        g["items"].pop(template_id, None)
        if template_id not in g["hidden"]:
            g["hidden"].append(template_id)
        _save_global(g)
        logger.info(f"内置模板已全局隐藏: id={template_id}")
        return True

    def _platform_referenced_by(self, template_id: str) -> list[str]:
        """孤儿守卫：扫描全部租户 cfg 对该模板 id 的血缘引用（跨租户前缀标注）。"""
        session = get_meta_session()
        try:
            labels: list[str] = []
            for row in session.query(TenantModel).all():
                cfg = row.config or {}
                if not isinstance(cfg, dict):
                    continue
                for ref in self._referenced_by(cfg, template_id):
                    labels.append(f"{row.tenant_id}·{ref}")
            return labels
        finally:
            session.close()


_store: CrawlTemplateStore | None = None
_store_lock = threading.Lock()


def get_crawl_template_store() -> CrawlTemplateStore:
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                _store = CrawlTemplateStore()
    return _store
