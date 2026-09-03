"""
数据源读取 —— DB 字段、文件上传、服务器目录、已有文件集。
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Callable

from ..config import settings
from .store import ExtractionTask, ModelConfig

logger = logging.getLogger(__name__)

# 合法 SQL 标识符：表名/字段名（允许 schema.table、table.column 等）
_IDENT_RE = re.compile(r"^[A-Za-z0-9_.$]+$")


def _valid_ident(name: str) -> bool:
    """校验 SQL 标识符，拒绝注入字符（空格/分号/引号/注释等）。"""
    return bool(name) and bool(_IDENT_RE.match(name.strip()))


def _validate_read_sql(engine, sql: str) -> None:
    """用 AST 校验器确认 SQL 为只读，拦截 WHERE 子句注入 / DML。"""
    from ..db.executor import SQLExecutor
    ok, err = SQLExecutor(engine).validate(sql)
    if not ok:
        raise ValueError(f"非法 SQL: {err}")


def _resolve_server_dir(dir_path: str) -> Path:
    """将 server_dir 数据源限制在配置的根目录内，阻止路径穿越 / 任意文件读取。"""
    root = (settings.server_dir_root or "").strip()
    if not root:
        raise ValueError("server_dir 数据源未启用：请先在配置中设置 server_dir_root")
    base = Path(root).expanduser().resolve()
    p = (base / dir_path).resolve()
    if p != base and not p.is_relative_to(base):
        raise ValueError("目录路径越界")
    return p


async def _count_source(source: dict, emit_log: Callable[[str, str], None], tenant_id: str = "default") -> int:
    """快速估算数据源条目数（不加载全部数据）。"""
    src_type = source.get("type", "")
    if src_type == "db_field":
        from ..db.tenant_connector import get_connector
        import sqlalchemy as sa
        connector = get_connector(tenant_id)
        table = source.get("table_name", "")
        field = source.get("field_name", "")
        where = source.get("where_clause", "")
        if not table or not field:
            return 0
        if not (_valid_ident(table) and _valid_ident(field)):
            return 0
        sql = f"SELECT COUNT(*) FROM {table}"
        if where:
            sql += f" WHERE {where}"
        try:
            _validate_read_sql(connector.engine, sql)
            with connector.engine.connect() as conn:
                result = conn.execute(sa.text(sql))
                return result.scalar() or 0
        except Exception:
            return 0
    elif src_type in ("file_upload", "existing_files"):
        file_ids = source.get("file_ids", [])
        if not file_ids:
            return 0
        from ..utils.doc_store import get_doc_store
        ds = get_doc_store(tenant_id)
        count = 0
        table_types = ("xlsx", "xls", "csv")
        for fid in file_ids:
            entry = ds.get(fid)
            if not entry:
                continue
            if entry.file_type in table_types:
                # Excel/CSV: 直接读文件，取第一个 sheet 的数据行数（去掉表头）
                try:
                    ext = entry.filename.rsplit(".", 1)[-1].lower() if "." in entry.filename else ""
                    fp = ds._files_dir / f"{fid}.{ext}"
                    emit_log("INFO", f"[预估] 表格文件: {entry.filename} ext={ext} fp={fp.exists()}")
                    if ext in ("xlsx", "xls") and fp.exists():
                        from io import BytesIO
                        import openpyxl
                        wb = openpyxl.load_workbook(BytesIO(fp.read_bytes()))
                        ws = wb.worksheets[0]
                        rows = list(ws.iter_rows(values_only=True))
                        # 过滤全空行
                        valid_rows = [r for r in rows if any(v is not None for v in r)]
                        row_count = max(0, len(valid_rows) - 1)
                        emit_log("INFO", f"[预估] Excel: {entry.filename} sheet={ws.title} total_rows={len(rows)} valid_rows={len(valid_rows)} estimated={row_count}")
                        count += row_count
                        wb.close()
                    elif ext == "csv" and fp.exists():
                        text = fp.read_text(encoding="utf-8", errors="replace")
                        lines = [l for l in text.strip().split("\n") if l.strip()]
                        count += max(0, len(lines) - 1)
                        emit_log("INFO", f"[预估] CSV: {entry.filename} lines={len(lines)} estimated={max(0, len(lines) - 1)}")
                    else:
                        emit_log("WARN", f"[预估] 文件不存在或格式不匹配: {entry.filename} ext={ext} exists={fp.exists()}")
                        count += 1
                except Exception as e:
                    emit_log("WARN", f"[预估] 表格计数失败: {entry.filename} error={e}")
                    count += 1
            else:
                count += 1
        return count
    elif src_type == "server_dir":
        try:
            p = _resolve_server_dir(source.get("dir_path", ""))
        except ValueError:
            return 0
        pattern = source.get("file_pattern", "*")
        recursive = source.get("recursive", False)
        if not p.exists():
            return 0
        files = list(p.rglob(pattern)) if recursive else list(p.glob(pattern))
        return len([f for f in files if f.is_file()][:1000])
    elif src_type == "crawl":
        # 公网爬取：按 fetch_limit × 源数估算上限（不实际抓取）；兼容单源 crawl_source_id
        ids = [s for s in (source.get("crawl_source_ids") or []) if s]
        if not ids and (source.get("crawl_source_id") or "").strip():
            ids = [source.get("crawl_source_id")]
        return len(ids) * int(source.get("fetch_limit") or 200)
    return 0


async def _read_source(source: dict, store, current_model: ModelConfig | None,
                       emit_log: Callable[[str, str], None], tenant_id: str) -> list[dict]:
    """读取数据源，返回 [{ref, content}, ...]。`tenant_id` 必填（无默认）。"""
    src_type = source.get("type", "")

    if src_type == "db_field":
        return await _read_db(source, emit_log, tenant_id)
    elif src_type == "file_upload":
        return await _read_files(source, store, current_model, emit_log, tenant_id)
    elif src_type == "server_dir":
        return await _read_dir(source, emit_log)
    elif src_type == "existing_files":
        return await _read_existing_files(source, store, current_model, emit_log, tenant_id)
    elif src_type == "crawl":
        return await _read_crawl(source, emit_log, tenant_id)
    else:
        raise ValueError(f"不支持的数据源类型: {src_type}")


async def _read_db(source: dict, emit_log: Callable[[str, str], None], tenant_id: str) -> list[dict]:
    """从数据库字段读取数据。`tenant_id` 必填（无默认）。"""
    table = source.get("table_name", "")
    field = source.get("field_name", "")
    where = source.get("where_clause", "")
    batch_size = source.get("batch_size", 100)
    pk = source.get("pk_field", "id")

    if not table or not field:
        raise ValueError("数据库字段数据源需指定 table_name 和 field_name")
    if not (_valid_ident(table) and _valid_ident(field) and _valid_ident(pk)):
        raise ValueError("table_name/field_name/pk_field 包含非法字符")

    from ..db.tenant_connector import get_connector
    connector = get_connector(tenant_id)
    engine = connector.engine

    limit = source.get("batch_size", 0)
    sql = f"SELECT {pk}, {field} FROM {table}"
    if where:
        sql += f" WHERE {where}"
    if limit and int(limit) > 0:
        sql += f" LIMIT {int(limit)}"

    _validate_read_sql(engine, sql)

    emit_log("INFO", f"[DB读取] SQL: {sql}")
    import sqlalchemy as sa
    try:
        with engine.connect() as conn:
            result = conn.execute(sa.text(sql))
            rows = result.fetchall()
            items = []
            for row in rows:
                pk_val = str(row[0]) if row[0] is not None else ""
                content = str(row[1]) if row[1] is not None else ""
                if content.strip():
                    items.append({"ref": f"db:{table}:{pk}:{pk_val}", "content": content})
            emit_log("INFO", f"[DB读取] 返回 {len(items)} 条数据")
            return items
    except Exception as e:
        emit_log("ERROR", f"[DB读取] 失败: SQL={sql} error={e}")
        raise RuntimeError(f"数据库读取失败: {e}") from e


async def _read_files(source: dict, store, current_model: ModelConfig | None,
                      emit_log: Callable[[str, str], None], tenant_id: str) -> list[dict]:
    """从文件上传数据源读取（复用 DocStore）。

    Excel/CSV：按行分条，每行一条提取任务。
    PDF/DOCX/TXT 等：按整文件分条，一条就是整个文档内容。
    """
    file_ids = source.get("file_ids", [])
    if not file_ids:
        return []

    from ..utils.doc_store import get_doc_store
    ds = get_doc_store(tenant_id)
    items = []
    table_types = ("xlsx", "xls", "csv")
    parse_mode = source.get("parse_mode", "local")

    for fid in file_ids:
        entry = ds.get(fid)
        if not entry:
            continue

        # FastGPT 不支持云端文件上传 → 强制走本地解析
        if parse_mode == "cloud" and current_model and current_model.mode in ("fastgpt", "dify"):
            emit_log("WARN", f"{current_model.mode} 不支持云端解析，自动切换为本地解析模式")
            parse_mode = "local"
        # 云端模式：仍然本地解析文本（用于结果回溯），同时传文件路径供 PA 平台处理
        if parse_mode == "cloud":
            fp = None
            # 尝试多种扩展名查找文件
            for ext in [entry.file_type] + ["pdf", "docx", "doc", "txt", "md", "xlsx", "xls", "csv"]:
                if not ext:
                    continue
                candidate = ds._files_dir / f"{fid}.{ext}"
                if candidate.exists():
                    fp = candidate
                    break

            if not fp or not fp.exists():
                emit_log("WARN", f"[文件读取-云端] {entry.filename}: 文件未找到! fid={fid}")
                items.append({"ref": f"file:{entry.filename}", "content": f"[文件不存在] {entry.filename}"})
                continue

            # 尝试本地解析文本，用于 source_content 回溯
            local_content = ""
            try:
                local_content = ds.get_content(fid) or ""
            except Exception as e:
                emit_log("WARN", f"[文件读取-云端] {entry.filename}: 本地解析失败（不影响云端提取）: {e}")

            # 注：云端模式下所有文件类型均按整文件一条处理（PA 平台负责解析文件）
            # Excel/CSV 也不按行分条，避免同一文件被重复上传 N 次
            content = local_content or f"[云端解析] 文件: {entry.filename}"
            items.append({
                "ref": f"file:{entry.filename}",
                "content": content,
                "_cloud_file": True,
                "_file_path": str(fp),
                "_filename": entry.filename,
            })
            emit_log("INFO", f"[文件读取-云端] {entry.filename}: 本地解析{len(local_content)}字符（用于回溯），文件路径: {fp}")
            continue

        try:
            content = ds.get_content(fid)
        except Exception as e:
            emit_log("ERROR", f"[文件读取] 文件解析失败: {entry.filename}: {e}")
            # 添加一条占位结果，标记为解析失败（不送 LLM）
            items.append({"ref": f"file:{entry.filename}", "content": f"[文件解析失败] {entry.filename}: {str(e)[:200]}"})
            continue
        if not content or not content.strip():
            continue
        if entry.file_type in table_types:
            # Excel/CSV: 按行分条
            chunks = ds.get_chunks(fid)
            if chunks:
                for i, ch in enumerate(chunks):
                    text = ch.get("full", ch.get("text", ""))
                    if text.strip():
                        items.append({"ref": f"file:{entry.filename}:row{i}", "content": text})
            else:
                items.append({"ref": f"file:{entry.filename}", "content": content})
        else:
            # PDF/DOCX/TXT 等：整文件一条
            items.append({"ref": f"file:{entry.filename}", "content": content})
            emit_log("INFO", f"[文件读取] {entry.filename}: 整文件作为1条，{len(content)}字符")
    emit_log("INFO", f"[文件读取] 共 {len(file_ids)} 个文件，产出 {len(items)} 条提取任务")
    return items


async def _read_dir(source: dict, emit_log: Callable[[str, str], None]) -> list[dict]:
    """从服务器目录读取文件。"""
    dir_path = source.get("dir_path", "")
    pattern = source.get("file_pattern", "*")
    recursive = source.get("recursive", False)

    if not dir_path:
        raise ValueError("服务器目录数据源需指定 dir_path")

    p = _resolve_server_dir(dir_path)
    if not p.exists():
        raise ValueError(f"目录不存在: {dir_path}")

    from ..utils.doc_parser import _parse_content
    import fnmatch

    items = []
    if recursive:
        files = list(p.rglob(pattern))
    else:
        files = list(p.glob(pattern))

    for fp in files[:1000]:  # 上限 1000 个文件
        if fp.is_file():
            try:
                raw = fp.read_bytes()
                text = _parse_content(fp.name, raw)
                if text.strip():
                    items.append({"ref": f"dir:{fp.relative_to(p)}", "content": text})
            except Exception as e:
                emit_log("WARN", f"读取文件失败: {fp}, {e}")
    return items


async def _read_existing_files(source: dict, store, current_model: ModelConfig | None,
                               emit_log: Callable[[str, str], None], tenant_id: str) -> list[dict]:
    """从已有文件集读取（知识库已上传文件）。`tenant_id` 必填（无默认）。"""
    file_ids = source.get("file_ids", [])
    if not file_ids:
        return []
    return await _read_files({"file_ids": file_ids}, store, current_model, emit_log, tenant_id)


async def _read_crawl(source: dict, emit_log: Callable[[str, str], None], tenant_id: str) -> list[dict]:
    """从公网采集源读取。source 支持两种形态：

    - `tenant_id` **必填**（无默认），决定采集源配置加载与 run_crawl 落盘/指标归属。
    - 单源：`{"type": "crawl", "crawl_source_id": "cs_xxx", "fetch_limit": 500}`
    - 多源：`{"type": "crawl", "crawl_source_ids": ["cs_a", "cs_b"], "concurrency": 2, "fetch_limit": 500}`

    加载已批准并启用的 CrawlSource 配置，走爬取引擎产出 `[{ref: "crawl:{url}", content}]`；
    多源在并发上限内同时跑（各源仍守自己的限速/robots/反爬），跨源按 ref 去重合并。
    """
    ids = [s for s in (source.get("crawl_source_ids") or []) if s]
    if not ids and (source.get("crawl_source_id") or "").strip():
        ids = [source.get("crawl_source_id").strip()]
    if not ids:
        raise ValueError("公网爬取数据源需指定 crawl_source_id 或 crawl_source_ids")
    from ..crawl.source_store import get_crawl_source_store
    from ..crawl.access import assert_run_active, effective_source
    store = get_crawl_source_store()
    cfgs = []
    for sid in ids:
        cfg = store.get(tenant_id, sid)
        if cfg is None:
            raise ValueError(f"采集源不存在: {sid}")
        # 反爬暂停冷却期（源级或所属站点级，B 轮双轨）→ 提取侧兜底拦截
        assert_run_active(cfg, tenant_id)  # SourcePaused → 上层当该源失败隔离
        cfgs.append(cfg)
    fetch_limit = int(source.get("fetch_limit") or 200)
    # 每日抓取配额门槛：配额启用且当日剩余 ≤ 0 → 拒绝启动（与手动端点 launch_run 同语义）。
    # 否则把剩余预算透传给引擎（单源/每源都被钳到当日剩余），配额不再只对手动路径生效。
    from ..crawl.quota import QuotaExceeded, budget as crawl_budget
    crawl_budget_remaining = crawl_budget(tenant_id)
    if crawl_budget_remaining is not None and crawl_budget_remaining <= 0:
        raise QuotaExceeded("每日抓取配额已用尽，请明日再试或调整配额")
    if len(cfgs) == 1:
        # 单源：走原路径（日志/漂移/去重语义一字不改）
        from ..crawl.engine import run_crawl
        cfg = cfgs[0]
        emit_log("INFO", f"[爬取] 采集源: {cfg.get('name')} id={cfg.get('id')} type={cfg.get('type')}")
        stats: dict = {}
        # B 轮：单源探测/运行同走 effective（已归属源读站点 access 档）；record_run 仍用原 cfg
        items = await run_crawl(
            effective_source(cfg, tenant_id),
            emit_log=emit_log,
            tenant_id=tenant_id,
            fetch_limit=fetch_limit,
            fetch_budget=crawl_budget_remaining,
            stats=stats,
        )
        # 漂移告警：选择器命中率连续低 → 触发 alerts（record_run 自身吞异常，这里兜底）
        try:
            from ..crawl.drift import record_run
            await record_run(cfg, stats, emit_log=emit_log, tenant_id=tenant_id)
        except Exception as e:
            emit_log("WARN", f"漂移告警评估失败: {type(e).__name__}")
        emit_log("INFO", f"[爬取] 产出 {len(items)} 条（去重后）")
        return items
    # 多源并发批量编排
    from ..crawl.orchestrator import run_crawl_batch
    return await run_crawl_batch(
        cfgs,
        concurrency=int(source.get("concurrency") or 1),
        emit_log=emit_log,
        tenant_id=tenant_id,
        fetch_limit=fetch_limit,
        fetch_budget=crawl_budget_remaining,
    )
