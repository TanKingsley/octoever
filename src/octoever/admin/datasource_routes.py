"""
数据源管理 API —— 空间级多数据源 CRUD。

数据源列表按空间（租户）隔离，存放在 meta 库 tenants.config["datasources"] JSON。
增删改后定向清理该空间的连接缓存，避免 dispose_all 全局中断在线查询。
"""

from __future__ import annotations

import asyncio
import logging
import time

from fastapi import APIRouter, HTTPException, Request

from ..db.tenant_connector import dispose_tenant_connections, list_datasource_databases
from ..utils.datasource_store import get_datasource_store, to_public
from .asset_catalog import asset_db_key, assets_for_tables, upsert_assets
from .datasource_catalog import (
    MAX_TABLES, collect_refs, is_crawl_landing, refs_for_table,
)

from .routes import _require_admin

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/datasources", tags=["datasources"])

_ALLOWED_DB_TYPES = {"sqlite", "mysql", "postgresql", "oracle", "mssql"}

# 与 extraction/engine_persist._ensure_crawl_landing_queryable 自动注册的名字保持一致。
# 只认这个名字（不认"任意指向业务库的数据源"）：用户自建的同库数据源可能带**不同的写权限凭据**，
# 从落库下拉里藏掉会让人失去唯一可写的连接。改自动注册的名字时必须同步这里。
_SPACE_DEFAULT_DS_NAME = "业务库（空间默认）"


def _require_admin_with_tenant(request: Request) -> str:
    """校验管理员并返回当前空间 id。"""
    _, tenant_id, _ = _require_admin(request)
    return tenant_id


def _validate_item(item: dict) -> None:
    """校验数据源表单字段。"""
    db_type = (item.get("db_type") or "").strip().lower()
    if db_type not in _ALLOWED_DB_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的数据库类型: {db_type or '(空)'}（可选: {', '.join(sorted(_ALLOWED_DB_TYPES))}）",
        )
    if not (item.get("name") or "").strip():
        raise HTTPException(status_code=400, detail="数据源名称不能为空")
    # db_name 允许留空 = 实例级数据源（代表整台服务器，连接后通过「库」下拉选库）


@router.get("")
async def list_datasources(request: Request):
    """列出当前空间的数据源（密码打码）。

    两条**平台自动创建**的数据源带派生标记（只加在响应里，不改存储白名单）：
    - `is_generated=true`：「生成数据专用库」的数据源本体。查询侧是正常可选目标（生成表就在
      里面），但输出配置侧与哨兵 `__generated__` 是同一件事；
    - `is_space_default=true`：业务库（空间默认）的**自动注册行**（按名字 + 库身份认，见常量注释）。
      这一行不能删：**业务表白名单只在有 datasource_id 时生效**，删了业务库就没法配范围。
    crawl 前端据此把两者从**落库下拉**里藏掉，否则同一个库会各出现两次。
    """
    tenant_id = _require_admin_with_tenant(request)
    items = get_datasource_store().list(tenant_id)
    from ..db.tenant_connector import resolve_tenant_database_url
    from ..utils.db_url import parse_db_url
    from ..utils.generated_data import GENERATED_DS_NAME, generated_datasource_id

    gen_id = generated_datasource_id(tenant_id)  # 只读绑定，⛔ 不建库
    # 空间默认库身份：db_name 为空（实例级）永不判是默认库 —— 默认库必有具体库名/文件
    biz = parse_db_url(resolve_tenant_database_url(tenant_id))
    biz_type = (biz.get("db_type") or "").strip().lower()
    biz_name = (biz.get("db_name") or "").strip()

    out = []
    for it in items:
        pub = to_public(it)
        # 绑定能对上 id 即认（数据源被改名也照样认）；绑定丢了则按名称回退（与 ensure 的认领口径一致）
        pub["is_generated"] = (bool(gen_id) and it.get("id") == gen_id) \
            or it.get("name") == GENERATED_DS_NAME
        pub["is_space_default"] = bool(biz_name) \
            and it.get("name") == _SPACE_DEFAULT_DS_NAME \
            and (it.get("db_type") or "").strip().lower() == biz_type \
            and (it.get("db_name") or "").strip() == biz_name
        out.append(pub)
    return out


@router.post("")
async def create_datasource(req: dict, request: Request):
    """新增数据源。"""
    tenant_id = _require_admin_with_tenant(request)
    _validate_item(req)
    item = get_datasource_store().create(tenant_id, req)
    if item is None:
        raise HTTPException(status_code=404, detail="空间不存在")
    dispose_tenant_connections(tenant_id)
    from ..api.deps import reset_schema_index_for_datasource
    reset_schema_index_for_datasource(tenant_id, item["id"])
    return to_public(item)


@router.post("/generated")
async def provision_generated_datasource(request: Request):
    """创建/返回本空间的「生成数据专用库」数据源（幂等）。

    爬虫落库选择「生成数据专用库」时前端调这里，把建库失败（账号无 CREATE DATABASE
    权限等）**在保存前**暴露出来，而不是等第一趟抓取才在 run 里报错。
    """
    tenant_id = _require_admin_with_tenant(request)
    from ..utils.generated_data import ensure_generated_datasource

    try:
        item = ensure_generated_datasource(tenant_id)
    except Exception as e:  # 建库失败/权限不足：原样带回给前端
        raise HTTPException(status_code=400, detail=str(e)[:300]) from e
    if item is None:
        raise HTTPException(status_code=404, detail="空间不存在")
    return to_public(item)


@router.get("/{ds_id}/databases")
async def list_datasource_dbs(ds_id: str, request: Request):
    """列出实例级数据源服务器上的全部业务库名（供「库」下拉）。

    mysql SHOW DATABASES / pg pg_database 过滤系统库；带库名的数据源返回 `[db_name]`；
    连接失败或异常返回空列表（不阻塞查询控件）。
    """
    tenant_id = _require_admin_with_tenant(request)
    store = get_datasource_store()
    if store.get(tenant_id, ds_id) is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    return {"databases": list_datasource_databases(tenant_id, ds_id)}


@router.get("/{ds_id}/table-scope")
async def get_datasource_scope(ds_id: str, request: Request, db_name: str | None = None):
    """读取某库的业务表白名单；tables 为空 = 全部表。"""
    tenant_id = _require_admin_with_tenant(request)
    store = get_datasource_store()
    if store.get(tenant_id, ds_id) is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    scope = store.get_table_scope(tenant_id, ds_id, db_name)
    return {"db_name": db_name or "", "tables": sorted(scope) if scope else [], "limited": scope is not None}


_MULTI_DB_TYPES = {"mysql", "postgresql", "oracle", "mssql"}
_CATALOG_TIMEOUT_S = 90.0


def _introspect_tables(tenant_id: str, ds_id: str, db_name: str, refresh: bool):
    """同步内省（N+1 次查元数据）—— 由 `asyncio.to_thread` 搬到线程池，别堵事件循环。"""
    from ..api.deps import get_connector

    conn = get_connector(tenant_id, ds_id, db_name)
    tables = conn.get_all_tables_info(use_cache=not refresh)
    return list(tables), getattr(conn, "_schema_cache_wall_at", "") or ""


def _cached_tables(tenant_id: str, ds_id: str, db_name: str):
    """刷新前读一次**已经在缓存里**的表清单，⛔ 不触发任何内省。

    🔴 不能改成 `_introspect_tables(..., refresh=False)`：冷缓存下那次读会**自己内省
    一遍并写上时间戳**，拿它当基线 ⇒ 刷新前后是同一份数据却被比成「每张表都是新加的」。
    只有缓存本来就在、且没过期时才算基线；否则返回 None（= 这次没得比）。
    """
    import time

    from ..api.deps import get_connector

    conn = get_connector(tenant_id, ds_id, db_name)
    cache = getattr(conn, "_schema_cache", None)
    at = getattr(conn, "_schema_cache_at", 0.0) or 0.0
    ttl = getattr(conn, "_schema_cache_ttl", 0.0) or 0.0
    if cache is None or time.monotonic() - at >= ttl:
        return None
    return list(cache)


def _schema_diff(before: list, after: list) -> dict | None:
    """刷新前后表/列集合的差（O-10#5）。没有变化 ⇒ None。

    ⚠️ 只报**集合增删**，不报类型/注释变化 —— 后者内省口径不稳定，报出来全是噪音。
    """
    def index(tables):
        out = {}
        for t in tables or ():
            name = str(getattr(t, "name", "") or "").strip().lower()
            if not name:
                continue
            out[name] = {str(c.get("name") or "").strip().lower()
                         for c in (getattr(t, "columns", None) or ())}
        return out

    old, new = index(before), index(after)
    added_tables = sorted(set(new) - set(old))
    removed_tables = sorted(set(old) - set(new))
    added_columns = {k: sorted(new[k] - old[k]) for k in new if k in old and new[k] - old[k]}
    removed_columns = {k: sorted(old[k] - new[k]) for k in old if k in new and old[k] - new[k]}
    if not (added_tables or removed_tables or added_columns or removed_columns):
        return None
    return {"added_tables": added_tables, "removed_tables": removed_tables,
            "added_columns": added_columns, "removed_columns": removed_columns}


@router.get("/{ds_id}/catalog")
async def get_datasource_catalog(ds_id: str, request: Request,
                                 db_name: str | None = None, refresh: int = 0):
    """数据地图：表/列内省 + 仓内引用 + 资产台账（人工登记面）。

    🆕 2026-10-25（批 1）：内省结果会**顺带并进资产台账**（`data_assets`），
    并把人工字段（责任人/描述/标签/状态）并进响应。台账写失败 **fail-soft** ——
    目录页照常返回，只在日志与 `asset_catalog_write_fail_total` 里留痕。
    台账为空时行为与旧版一致（所有表 `asset` 为 null ⇒ 界面"未登记"）。

    红线见 `docs/archive/data-governance-product-design.md` §7.4：
    - 表范围白名单之外的表**不出现**（与问答可见性同一把尺子，⛔ 没有「显示全部」后门）；
    - 引用失败显示「—」（响应里是 null），⛔ 不是 0；
    - 内省默认走连接器缓存，只有 `refresh=1` 穿透（几百张表的 N+1 元数据查询要十几秒）。
    """
    tenant_id = _require_admin_with_tenant(request)
    store = get_datasource_store()
    item = store.get(tenant_id, ds_id)
    if item is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    db = (db_name or item.get("db_name") or "").strip()
    if not db:
        raise HTTPException(status_code=400, detail="实例级数据源请先选择库（db_name）")

    scope = store.get_table_scope(tenant_id, ds_id, db)

    t0 = time.perf_counter()
    # 刷新时先取「刷新前」的快照（走缓存）—— 只有**真的存在缓存**才算基线，
    # 否则首次加载会被读成「所有表都是新加的」。
    baseline = None
    if refresh:
        try:
            baseline = await asyncio.to_thread(_cached_tables, tenant_id, ds_id, db)
        except Exception:  # noqa: BLE001 基线取不到 ⇒ 只影响「这次没得比」，不影响本次内省
            baseline = None
    try:
        tables, cached_at = await asyncio.wait_for(
            asyncio.to_thread(_introspect_tables, tenant_id, ds_id, db, bool(refresh)),
            timeout=_CATALOG_TIMEOUT_S,
        )
    except asyncio.TimeoutError:
        # 线程会继续跑完并填缓存；这里只负责别让界面一直转圈。
        raise HTTPException(status_code=504,
                            detail=f"内省超时（{int(_CATALOG_TIMEOUT_S)} 秒）——表可能很多，可稍后重试")
    except Exception as e:  # noqa: BLE001 连接失败要如实报错，⛔ 不能返回空表格
        raise HTTPException(status_code=400, detail=f"连接或内省失败：{str(e)[:200]}") from e
    elapsed_ms = int((time.perf_counter() - t0) * 1000)

    # 🔴 白名单之外的表不出现（scope=None 才是「不限制」）
    visible = [t for t in tables if scope is None or t.name in scope]
    visible.sort(key=lambda t: (t.name or "").lower())
    total_tables = len(visible)
    truncated = total_tables > MAX_TABLES
    visible = visible[:MAX_TABLES]

    try:
        from ..utils.data_masking import get_masker

        mask_cfg = get_masker(tenant_id).get_config() or {}
    except Exception:  # noqa: BLE001 脱敏面失败不影响地图主体
        mask_cfg = {}
    try:
        from ..utils.data_levels import get_levels_store

        level_cfg: dict | None = get_levels_store(tenant_id).get_levels()
    except Exception:  # noqa: BLE001 读不到分级 ⇒ 未知（None），⛔ 不谎报「未分级」
        level_cfg = None
    try:
        from ..utils.column_annotations import get_annotations_store

        ann_cfg: dict | None = get_annotations_store(tenant_id).get_all()
    except Exception:  # noqa: BLE001 读不到标注 ⇒ 未知（None）；未标注的列是空 dict，两者别混
        ann_cfg = None

    # 引用面要扫语义层/收藏/语料（三处 DB 读），同样搬去线程池
    refs = await asyncio.to_thread(collect_refs, tenant_id)
    db_type = (item.get("db_type") or "").strip().lower()

    # 资产台账（批 1）：本次内省并进台账 + 取回人工字段。
    # 🔴 fail-soft —— 台账写失败不许让目录页打不开；失败会计数 + 日志，⛔ 不静默。
    # ⚠️ 多库类型（MySQL/PG 实例）下每张表有自己的 db_name，按库分组落账；
    #    这里传的是 `visible`（已过滤/截断），所以 **不能标 missing**（默认 False）。
    assets_by_db: dict[str, dict[str, dict]] = {}
    try:
        groups: dict[str, list] = {}
        for t in visible:
            group_db = asset_db_key(db_type, db, t.db_name)
            groups.setdefault(group_db, []).append(t)
        for table_db, group in groups.items():
            await asyncio.to_thread(upsert_assets, tenant_id, ds_id, table_db, group)
            assets_by_db[table_db] = await asyncio.to_thread(
                assets_for_tables, tenant_id, ds_id, table_db)
    except Exception as e:  # noqa: BLE001 台账坏不挡地图
        from .asset_routes import _count_fail

        _count_fail("catalog_view")
        logger.warning(f"资产台账写入/读取失败 ds={ds_id} db={db}: {e}")

    out_tables = []
    out_refs: dict[str, dict] = {}
    for t in visible:
        table_db = asset_db_key(db_type, db, t.db_name)
        rules = mask_cfg.get(t.name) or {}
        out_tables.append({
            "name": t.name,
            "db_name": table_db,
            "qualified_name": f"{table_db}.{t.name}" if table_db else t.name,
            "comment": t.comment or "",
            "is_view": bool(t.is_view),
            "is_crawl_landing": is_crawl_landing(t.name),
            # 台账行：null = 未登记（⛔ 不是读取失败）；字段见 `admin/asset_catalog.py`
            "asset": (assets_by_db.get(table_db) or {}).get(t.name),
            "column_count": len(t.columns or []),
            "columns": [{
                "name": c.get("name", ""),
                "type": c.get("type", ""),
                "nullable": bool(c.get("nullable", True)),
                "primary_key": bool(c.get("primary_key", False)),
                "comment": c.get("comment") or "",
                "mask": rules.get(c.get("name", ""), ""),
                # 空串 = 未分级（独立状态）；None = 分级面读取失败（未知，界面「—」）
                "level": (None if level_cfg is None
                          else (level_cfg.get(t.name) or {}).get(c.get("name", ""), "")),
                # 标注（P0-4）：`{}` = 没标注；None = 标注文件读取失败（未知）
                "annotation": (None if ann_cfg is None
                               else (ann_cfg.get(t.name) or {}).get(c.get("name", ""), {})),
            } for c in (t.columns or [])],
        })
        out_refs[t.name] = refs_for_table(t.name, table_db, refs)

    return {
        "datasource": {"id": item.get("id", ""), "name": item.get("name", ""),
                       "db_type": db_type},
        "db_name": db,
        "cached_at": cached_at,
        "elapsed_ms": elapsed_ms,
        "total_tables": total_tables,
        "truncated": truncated,
        "scope_limited": scope is not None,
        "scope_size": len(scope) if scope is not None else None,
        "tables": out_tables,
        "refs": out_refs,
        # 刷新时的表/列增删（O-10#5）：None = 没刷新 / 没有基线 / 没有变化。
        # ⚠️ 别把 None 说成「没有变化」——前端只在 refresh=1 时读它。
        "schema_changes": (_schema_diff(baseline, tables) if baseline is not None else None),
    }


@router.put("/{ds_id}/table-scope")
async def set_datasource_scope(ds_id: str, req: dict, request: Request):
    """设置某库的业务表白名单；tables 为空 = 全部表（清配置）。保存后重置该库 schema 索引。"""
    tenant_id = _require_admin_with_tenant(request)
    store = get_datasource_store()
    if store.get(tenant_id, ds_id) is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    db_name = (req.get("db_name") or "").strip()
    tables = req.get("tables") or []
    if not isinstance(tables, list):
        raise HTTPException(status_code=400, detail="tables 必须是字符串数组")
    item = store.set_table_scope(tenant_id, ds_id, db_name, tables)
    from ..api.deps import reset_schema_index
    reset_schema_index(tenant_id, ds_id, db_name)
    return {"ok": True, "db_name": db_name, "tables": item.get("table_scope", {}).get(db_name, [])}


@router.get("/{ds_id}/database-selection")
async def get_datasource_db_selection(ds_id: str, request: Request):
    """读取实例级数据源的多库选择（参与问答的库列表）。"""
    tenant_id = _require_admin_with_tenant(request)
    store = get_datasource_store()
    if store.get(tenant_id, ds_id) is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    return {"db_selection": store.get_db_selection(tenant_id, ds_id)}


@router.put("/{ds_id}/database-selection")
async def set_datasource_db_selection(ds_id: str, req: dict, request: Request):
    """设置实例级数据源的多库选择。

    空列表 = 清掉（不预选）；len≥2 仅 MySQL 允许（PG 无法跨库）。保存后重置该数据源 schema 索引。
    """
    tenant_id = _require_admin_with_tenant(request)
    store = get_datasource_store()
    existing = store.get(tenant_id, ds_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    sel = req.get("db_selection") or []
    if not isinstance(sel, list) or not all(isinstance(s, str) for s in sel):
        raise HTTPException(status_code=400, detail="db_selection 必须是字符串数组")
    clean = [s for s in (s.strip() for s in sel) if s]
    if len(clean) >= 2 and (existing.get("db_type") or "").lower() != "mysql":
        raise HTTPException(status_code=400, detail="多库选择仅支持 MySQL（跨库查询）；当前数据源为 "
                                                    f"{existing.get('db_type')}")
    item = store.set_db_selection(tenant_id, ds_id, clean)
    from ..api.deps import reset_schema_index_for_datasource
    reset_schema_index_for_datasource(tenant_id, ds_id)
    return {"ok": True, "db_selection": item.get("db_selection", [])}


@router.put("/{ds_id}")
async def update_datasource(ds_id: str, req: dict, request: Request):
    """更新数据源。pass 为空/缺省表示保留原密码。"""
    tenant_id = _require_admin_with_tenant(request)
    if req.get("db_type") is not None:
        req["db_type"] = req["db_type"].strip().lower()
    store = get_datasource_store()
    existing = store.get(tenant_id, ds_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    # 校验以「更新后的完整形态」为准：合并现有值，避免只传改名字段时误判缺库名
    merged = {**existing, **{k: v for k, v in req.items() if v is not None}}
    _validate_item(merged)
    item = store.update(tenant_id, ds_id, req)
    dispose_tenant_connections(tenant_id)
    from ..api.deps import reset_schema_index_for_datasource
    reset_schema_index_for_datasource(tenant_id, ds_id)
    return to_public(item)


@router.delete("/{ds_id}")
async def delete_datasource(ds_id: str, request: Request):
    """删除数据源。"""
    tenant_id = _require_admin_with_tenant(request)
    ok = get_datasource_store().delete(tenant_id, ds_id)
    if not ok:
        raise HTTPException(status_code=404, detail="数据源不存在")
    # 删的若是「生成数据专用库」→ 清掉绑定（保留绑定会让读路径一直指向一个不存在的源）
    from ..utils.generated_data_store import get_generated_data_store

    rec = get_generated_data_store().get(tenant_id)
    if rec.get("datasource_id") == ds_id:
        get_generated_data_store().clear(tenant_id)
    dispose_tenant_connections(tenant_id)
    from ..api.deps import reset_schema_index_for_datasource
    reset_schema_index_for_datasource(tenant_id, ds_id)
    return {"status": "deleted", "id": ds_id}
