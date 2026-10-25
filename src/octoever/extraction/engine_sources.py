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


def _source_connector(tenant_id: str, source: dict):
    """**读取源**所在库的连接器 —— `source.datasource_id` 优先，空 = 空间默认库。

    🔴 两个读点（`_count_source` / `_read_db_field`）必须同源：估算走默认库、读取走指定库
       时，任务列表上的「预估 N 条」与真实读出来的条数会对不上，且**不报错**。
    ⚠️ 落库目标另有一套解析（`engine_persist._resolve_task_datasource`）——别互相替换：
       读源讲的是「数据在哪」，落库讲的是「结果写哪」。
    """
    from ..db.tenant_connector import get_connector

    ds_id = str(source.get("datasource_id") or "").strip()
    return get_connector(tenant_id, ds_id or None)


async def _count_source(source: dict, emit_log: Callable[[str, str], None], tenant_id: str = "default") -> int:
    """快速估算数据源条目数（不加载全部数据）。"""
    src_type = source.get("type", "")
    if src_type == "db_field":
        import sqlalchemy as sa
        connector = _source_connector(tenant_id, source)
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
        ids = _crawl_source_ids(source)
        # 🔴 消费已落库数据与重新抓取是两种语义：landing 的条目数 = 落地表里真有多少行，
        # ⛔ 不是 fetch_limit × 源数（那是"最多可能抓回多少"）。
        if _is_landing(source):
            return _count_landing(source, ids, tenant_id, emit_log)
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
        if _is_landing(source):
            return await _read_landing(source, emit_log, tenant_id)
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

    connector = _source_connector(tenant_id, source)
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


# ── 消费已落库数据（`consume_mode = "landing"`） ──────────────────────────────
# 🔴 与 `_read_crawl` 的根本区别：**不发起任何抓取**。读的是采集侧已经落好库的行，
#    这才让「抓取成功但提取接不上」那条链路缺口有解（提取不再等于"重抓一遍再抽"）。
# ⚠️ 靠 `source.consume_mode` 开关；**存量任务没有这个键 ⇒ 一律 recrawl**（行为逐字节不变）。

#: 落地表整表读的默认上限（手动触发「把已落库的数据提取一遍」才会走整表）。
#: 超过就截断并 WARN —— ⛔ 静默截断比报错更难查。
_LANDING_DEFAULT_LIMIT = 5000


def _crawl_source_ids(source: dict) -> list[str]:
    """采集源 id 归一化：单源 `crawl_source_id` / 多源 `crawl_source_ids` 两形态。"""
    ids = [s for s in (source.get("crawl_source_ids") or []) if s]
    if not ids and (source.get("crawl_source_id") or "").strip():
        ids = [source.get("crawl_source_id").strip()]
    return ids


def _is_landing(source: dict) -> bool:
    """消费方式判据。🔴 **缺键 = recrawl**（默认值与 ① 类"缺键必须开"相反，理由同批 ④：
    让存量任务行为逐字节不变，新能力必须显式打开）。"""
    return str(source.get("consume_mode") or "recrawl").strip().lower() == "landing"


def _landing_target(cfg: dict, tenant_id: str):
    """采集源 → (落地表名, 读引擎)。

    表名回退与 `crawl/persist.py::persist_crawl_results` **同一份规则**
    （`output.target_table` → `crawl_<源ID后6位>`，再过 `safe_table_name`）——
    ⛔ 别在这里另写一份，否则读写两张表且**两边都不报错**。
    """
    from ..crawl.persist import _output_mode, _resolve_write_engine
    from ..crawl.versioning import safe_table_name, suggest_table_name

    mode, _fmt = _output_mode(cfg)
    if mode != "db":
        raise ValueError(
            f"采集源 {cfg.get('id')} 的产出去向是 {mode}（未落业务库），不能按"
            "「消费已落库数据」读取；请把输出改成「数据库」或改用「重新抓取」"
        )
    output = cfg.get("output") if isinstance(cfg.get("output"), dict) else {}
    fallback = cfg.get("id") or "crawl_landing"
    table = safe_table_name((output.get("target_table") or "").strip() or suggest_table_name(source_id=fallback),
                            fallback=fallback)
    datasource_id = _landing_datasource_id(cfg, tenant_id)
    engine, _is_inline = _resolve_write_engine(tenant_id, output, datasource_id)
    return table, engine


def _landing_datasource_id(cfg: dict, tenant_id: str) -> str | None:
    """采集源 → 平台数据源 id（`__generated__` 已解析；外部 sink / 默认库 → None）。

    ⚠️ **读路径刻意不建库**（`create=False`）：生成库被删后这里抛 ValueError，
       由调用方把任务判失败；⛔ 不能空库重建 —— 那会读出 0 行且一句错都不报。
    """
    from ..crawl.persist import resolve_output_datasource_id

    output = cfg.get("output") if isinstance(cfg.get("output"), dict) else {}
    return resolve_output_datasource_id(tenant_id, output, create=False)


def _landing_items(rows: list[dict], emit_log: Callable[[str, str], None]) -> list[dict]:
    """落地行 / 快照行 → 抽取引擎消费的 `[{ref, content}, ...]`（形状对齐 `_read_crawl`）。"""
    items: list[dict] = []
    blank = 0
    for r in rows:
        content = r.get("content")
        text = "" if content is None else str(content)
        if not text.strip():
            blank += 1
            continue
        ref = str(r.get("source_ref") or r.get("ref") or "").strip()
        if not ref:
            # 没有 ref 就无法回写定位（结果表按 source_ref 幂等）⇒ 明确丢弃并计数
            blank += 1
            continue
        item: dict = {"ref": ref, "content": text}
        url = str(r.get("url") or r.get("_url") or "").strip()
        title = str(r.get("title") or r.get("_title") or "").strip()
        if url:
            item["_url"] = url
        if title:
            item["_title"] = title
        items.append(item)
    if blank:
        emit_log("WARN", f"[落库读取] 跳过 {blank} 行（正文为空或无 source_ref）")
    return items


def _landing_rows_from_table(table: str, engine, run_id: str, limit: int,
                             emit_log: Callable[[str, str], None]) -> list[dict]:
    """落地表按 `task_id = run_id` 取行（联动批次用；缺表/缺正文列直接报错）。"""
    import sqlalchemy as sa

    inspector = sa.inspect(engine)
    if table not in inspector.get_table_names():
        raise ValueError(f"落地表 {table} 不存在：采集源还没有成功落库的数据")
    cols = {c["name"] for c in inspector.get_columns(table)}
    if "content" not in cols:
        raise ValueError(
            f"落地表 {table} 没有正文列 content：该采集源的输出未抓取正文，"
            "无法按「消费已落库数据」提取"
        )
    t = sa.Table(table, sa.MetaData(), autoload_with=engine)
    stmt = sa.select(t)
    if run_id and "task_id" in cols:
        stmt = stmt.where(t.c.task_id == run_id)
    if "id" in cols:
        stmt = stmt.order_by(t.c.id)
    stmt = stmt.limit(limit + 1)
    with engine.connect() as conn:
        raw = [dict(r) for r in conn.execute(stmt).mappings().all()]
    if len(raw) > limit:
        raw = raw[:limit]
        emit_log("WARN", f"[落库读取] {table} 命中超过上限 {limit} 行，本次只取前 {limit} 行")
    return raw


def _read_landing_events(events: list[dict], emit_log: Callable[[str, str], None],
                         tenant_id: str, limit: int) -> list[dict]:
    """联动批次：按**回执里的选择器**逐条取数（快照优先，过期则回落落地表按 run）。

    ⛔ 不复用 `_read_landing` 的三档：那一套是"手动把已落库数据提取一遍"的语义，
       这里每一行回执都锁定了自己那一趟/那一轮，范围必须收窄到事件上。
    """
    from ..crawl.source_store import get_crawl_source_store

    store = get_crawl_source_store()
    items: dict[str, dict] = {}          # ref → item（后到者覆盖：同一 URL 以最新一轮为准）
    for ev in events:
        sid = str(ev.get("source_id") or "").strip()
        run_id = str(ev.get("run_id") or "").strip()
        snap_id = ev.get("snapshot_id")
        if not sid:
            raise ValueError("联动回执缺少采集源 id")
        cfg = store.get(tenant_id, sid)
        if cfg is None:
            raise ValueError(f"采集源不存在: {sid}")
        table, engine = _landing_target(cfg, tenant_id)
        rows: list[dict] | None = None
        if snap_id:
            from ..crawl.versioning import all_snapshots_for_task
            snaps = all_snapshots_for_task(tenant_id, run_id)
            snap = next((s for s in snaps if str(s.get("id")) == str(snap_id)), None)
            if snap is not None:
                rows = [dict(r) for r in (snap.get("data") or [])]
                emit_log("INFO", f"[联动读取] 快照 {snap_id} 源={sid} 回执行数={len(rows)}")
            else:
                emit_log(
                    "WARN",
                    f"[联动读取] 快照 {snap_id} 已过期或不存在，改用落地表按 run={run_id} 取数"
                    "（连续任务的 run 是常驻父行 ⇒ 可能带上该源其它轮次的行）",
                )
        if rows is None:
            rows = _landing_rows_from_table(table, engine, run_id, limit, emit_log)
            emit_log("INFO", f"[联动读取] 表={table} 源={sid} run={run_id} 行数={len(rows)}")
        if bool(cfg.get("content_crypt")) and rows:
            from ..crawl.content_crypt import decrypt_rows_human
            rows = decrypt_rows_human(rows)
        for item in _landing_items(rows, emit_log):
            items[item["ref"]] = item
    if not items:
        emit_log("WARN", "[联动读取] 回执对应的数据没有可提取的行（正文为空或缺少 source_ref）")
    return list(items.values())


async def _read_landing(source: dict, emit_log: Callable[[str, str], None], tenant_id: str) -> list[dict]:
    """从**已落库**的采集数据读取。⛔ 不发起任何抓取、不消耗抓取配额。

    选择器三档（优先级从高到低）：

    1. `snapshot_id` + `run_id` → 版本快照里那一份行集。
       🔴 **连续任务只能用这一档**：连续任务的落地行 `task_id` 是**常驻父 run id**，所有轮次
       共用同一个值，单靠 run_id 分不开"这一轮"；快照是每轮一份，天然精确。
       它同时让「重放」不依赖落地表当前内容（快照 TTL 2 天内可重放）。
    2. `run_id` → `WHERE task_id = :run_id`（非连续任务 = 这一趟真正写入的行）。
    3. 都没给 → 读整张落地表（手动触发「把已落库的数据提取一遍」的语义），超上限截断并 WARN。

    ⚠️ 落地表的 `conflict_strategy` 决定第 2 档拿到什么：`skip` 只写首见、老 URL 不被触碰
       ⇒ 恰好是"本趟新行"；`overwrite` 会把 `task_id` 刷成本趟 ⇒ 拿到"本趟新行 + 本趟更新行"。
    """
    import sqlalchemy as sa

    from ..crawl.source_store import get_crawl_source_store

    ids = _crawl_source_ids(source)
    if not ids:
        raise ValueError("公网爬取数据源需指定 crawl_source_id 或 crawl_source_ids")
    limit = int(source.get("fetch_limit") or _LANDING_DEFAULT_LIMIT)
    events = source.get("handoff_events")
    if isinstance(events, list) and events:
        return _read_landing_events(events, emit_log, tenant_id, limit)
    snap_id = str(source.get("snapshot_id") or "").strip()
    run_id = str(source.get("run_id") or "").strip()
    if snap_id and not run_id:
        raise ValueError("按版本快照取数需同时给出 run_id（快照按 run 索引）")
    store = get_crawl_source_store()
    items: list[dict] = []
    seen: set[str] = set()
    for sid in ids:
        cfg = store.get(tenant_id, sid)
        if cfg is None:
            raise ValueError(f"采集源不存在: {sid}")
        table, engine = _landing_target(cfg, tenant_id)
        if snap_id:
            from ..crawl.versioning import all_snapshots_for_task
            snaps = all_snapshots_for_task(tenant_id, run_id)
            snap = next((s for s in snaps if s.get("id") == snap_id), None)
            if snap is None:
                raise ValueError(
                    f"版本快照 {snap_id} 不存在或已过期（默认保留 2 天）："
                    "请改用当前落地表数据，或重新触发采集"
                )
            if str(snap.get("source_id") or "") != sid:
                continue  # 多源批量里每条快照只归属一个源
            rows = [dict(r) for r in (snap.get("data") or [])]
            emit_log("INFO", f"[落库读取] 快照 {snap_id} 源={sid} 行数={len(rows)}")
        else:
            inspector = sa.inspect(engine)
            if table not in inspector.get_table_names():
                raise ValueError(f"落地表 {table} 不存在：采集源 {sid} 还没有成功落库的数据")
            cols = {c["name"] for c in inspector.get_columns(table)}
            if "content" not in cols:
                raise ValueError(
                    f"落地表 {table} 没有正文列 content：该采集源的输出未抓取正文，"
                    "无法按「消费已落库数据」提取"
                )
            t = sa.Table(table, sa.MetaData(), autoload_with=engine)
            stmt = sa.select(t)
            if run_id and "task_id" in cols:
                stmt = stmt.where(t.c.task_id == run_id)
            if "id" in cols:
                stmt = stmt.order_by(t.c.id)
            stmt = stmt.limit(limit + 1)
            with engine.connect() as conn:
                raw = [dict(r) for r in conn.execute(stmt).mappings().all()]
            if len(raw) > limit:
                raw = raw[:limit]
                emit_log(
                    "WARN",
                    f"[落库读取] {table} 命中超过上限 {limit} 行，本次只取前 {limit} 行"
                    "（可提高抓取条数上限或按 run 触发以收窄范围）",
                )
            rows = raw
            emit_log("INFO", f"[落库读取] 表={table} 源={sid} run={run_id or '(整表)'} 行数={len(rows)}")
        if bool(cfg.get("content_crypt")) and rows:
            from ..crawl.content_crypt import decrypt_rows_human
            rows = decrypt_rows_human(rows)
        for item in _landing_items(rows, emit_log):
            if item["ref"] in seen:
                continue
            seen.add(item["ref"])
            items.append(item)
    if not items:
        emit_log("WARN", "[落库读取] 没有可提取的行（检查落地表是否为空、run_id 是否对得上）")
    return items


def _count_landing(source: dict, ids: list[str], tenant_id: str,
                   emit_log: Callable[[str, str], None]) -> int:
    """landing 预估值 = 落地表里真有多少行（快照档 = 快照行数）。

    ⚠️ 只做估算：任何一步失败都降级 0 并 WARN，⛔ 不要让预估值把任务创建搞挂
    （与 `_count_source` 其它分支同口径）。真正的错配在 `_read_landing` 里才报。
    """
    import sqlalchemy as sa

    from ..crawl.source_store import get_crawl_source_store

    events = source.get("handoff_events")
    if isinstance(events, list) and events:
        return sum(int(e.get("rows_new") or 0) for e in events)   # 预估 = 回执报的新增数
    snap_id = str(source.get("snapshot_id") or "").strip()
    run_id = str(source.get("run_id") or "").strip()
    if snap_id and run_id:
        try:
            from ..crawl.versioning import all_snapshots_for_task
            snaps = all_snapshots_for_task(tenant_id, run_id)
            snap = next((s for s in snaps if s.get("id") == snap_id), None)
            return len(snap.get("data") or []) if snap else 0
        except Exception as e:
            emit_log("WARN", f"[预估] 快照读取失败: {type(e).__name__}: {e}")
            return 0
    store = get_crawl_source_store()
    total = 0
    for sid in ids:
        try:
            cfg = store.get(tenant_id, sid)
            if cfg is None:
                continue
            table, engine = _landing_target(cfg, tenant_id)
            inspector = sa.inspect(engine)
            if table not in inspector.get_table_names():
                continue
            cols = {c["name"] for c in inspector.get_columns(table)}
            t = sa.Table(table, sa.MetaData(), autoload_with=engine)
            stmt = sa.select(sa.func.count()).select_from(t)
            if run_id and "task_id" in cols:
                stmt = stmt.where(t.c.task_id == run_id)
            with engine.connect() as conn:
                total += int(conn.execute(stmt).scalar() or 0)
        except Exception as e:
            emit_log("WARN", f"[预估] 落地表计数失败: {sid} {type(e).__name__}: {e}")
    return total
