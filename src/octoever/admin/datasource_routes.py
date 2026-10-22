"""
数据源管理 API —— 空间级多数据源 CRUD。

数据源列表按空间（租户）隔离，存放在 meta 库 tenants.config["datasources"] JSON。
增删改后定向清理该空间的连接缓存，避免 dispose_all 全局中断在线查询。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from ..db.tenant_connector import dispose_tenant_connections, list_datasource_databases
from ..utils.datasource_store import get_datasource_store, to_public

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
