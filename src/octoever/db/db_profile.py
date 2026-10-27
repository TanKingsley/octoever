"""数据库表概览（db_profile）。

表加载后先对当前库做一次中文「表概览」理解（每张表用途 + 字段含义），
按 schema 指纹（md5 表名/列/注释）缓存并按指纹自动刷新，注入：
- meta 表结构问答提示词（routes_query._build_meta_result）
- SQL 生成 schema 提示词（pipeline Step 1）

纯自动：无人工校正 UI；LLM 失败时降级为表/列注释拼接，永不为空。

🔴 **按数据源分开**（2026-10-27）：缓存的键与文件都含数据源 id。以前只按租户一份，
生成时又只连空间默认库 ⇒ 接第二个数据源后，注入的是**另一个库**的表概览，
而 schema 摘要是对的 —— 答案"看着正常"，描述的是别的表。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import threading
from pathlib import Path

from ..config import settings
from .connector import TableInfo

logger = logging.getLogger(__name__)

_PROFILE_FILENAME = "db_profile.json"

#: 每批交给模型的表数（批太大 = 大库照样超上下文，批太小 = 调用次数与指令开销翻倍）
_PROFILE_BATCH_TABLES = 5
#: 同时在飞的批次上限（再高容易被模型侧限流，且对总耗时收益递减）
_PROFILE_CONCURRENCY = 5

# 进程内 memo：{(tenant_id, datasource_id): (fingerprint, text)}，避免同一进程重复读盘
_memo: dict[tuple[str, str], tuple[str, str]] = {}
_memo_lock = threading.Lock()

_PROFILE_LLM_PROMPT = """你是数据库建模助手。以下是当前数据库每张表的表名、表注释、字段注释与外键关系。
请整理成一份中文「表概览」，供后续问题回答与 SQL 生成理解业务含义。

要求：
- 每张表输出如下格式（三个部分）：
  ## <表名> <表注释（若有）>
  用途：一句话说明该表记录什么（10~20字，仅基于表注释与字段注释推断）
  - <字段名>: <字段注释（若无则写「未注明」）>
  关联：<本表字段> -> <关联表>.<关联字段>（若无外键则省略该行）
- 只改写/整理提供的注释，严禁编造表、字段或业务规则。
- 全部用中文；不要使用代码块围栏。

数据库表结构：
{schema}"""


def _schema_fingerprint(tables) -> str:
    """对表结构做稳定指纹：表名 + 排序后的(列名/类型/可空/主键/注释) + FK。"""
    parts: list[str] = []
    for t in sorted(tables, key=lambda x: x.name):
        cols = sorted(
            (c.get("name", ""), str(c.get("type", "")), bool(c.get("nullable", True)),
             bool(c.get("primary_key")), c.get("comment") or "")
            for c in t.columns
        )
        fks = sorted(
            (fk.get("column", ""), fk.get("referred_table", ""), fk.get("referred_column", ""))
            for fk in t.foreign_keys
        )
        parts.append(f"{t.name}:{getattr(t, 'comment', '') or ''}:{cols}:{fks}")
    return hashlib.md5("\n".join(parts).encode()).hexdigest()


def _table_block(t: TableInfo) -> str:
    """单张表的注释块（降级文本与分批生成共用同一份形状）。"""
    lines = [f"## {t.name}" + (f" {t.comment}" if getattr(t, "comment", "") else "")]
    for c in t.columns:
        lines.append(f"- {c['name']}: {c.get('comment') or '未注明'}")
    for fk in t.foreign_keys:
        lines.append(f"关联：{fk['column']} -> {fk['referred_table']}.{fk['referred_column']}")
    return "\n".join(lines)


def _build_comment_text(tables, header: bool = True) -> str:
    """降级路径：纯表/列注释拼接，无需 LLM（保证概览永不为空）。"""
    tables = list(tables or [])
    blocks = [_table_block(t) for t in tables]
    if not header:
        return "\n".join(blocks)
    return "\n".join([f"# 数据库表概览（共 {len(tables)} 张表，自动整理）"] + blocks)


def _profile_path(tenant_id: str, persist_dir: str | None = None,
                  datasource_id: str = "") -> Path:
    """表概览缓存文件。

    🔴 **按数据源分开存**（2026-10-27）：以前只有 `data/{租户}/db_profile.json` 一份，
    而生成时连的是**空间默认库** ⇒ 在第二个数据源上提问，注入的却是默认库的表概览，
    而 schema 摘要是对的 —— 两半打架，答案"看起来正常"但描述的是另一个库。
    默认数据源沿用原文件名（存量缓存不失效）；其余用 `db_profile@<ds>.json`。
    """
    base = Path(persist_dir) if persist_dir else Path(settings.project_root) / "data" / tenant_id
    name = _PROFILE_FILENAME
    if datasource_id:
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", datasource_id)
        name = f"db_profile@{safe}.json"
    return base / name


async def _generate_profile(tenant_id: str, tables) -> str:
    """用轻量 LLM（role=dbprofile）生成中文表概览。

    🔴 **分批 + 并发**（2026-10-27）：以前是"全库一次性塞给模型"。几张表没问题，
    几百张表的三方库里这一步会超上下文/超时，而且**一失败就整库退回纯注释拼接**。
    现在每 `_PROFILE_BATCH_TABLES` 张一批、最多 `_PROFILE_CONCURRENCY` 批同时在飞：
    - 单批失败只降级**那一批**（其余批次照用模型结果）；
    - 结果按**原始表顺序**拼回，批次划分不影响最终文本的逐字节形状；
    - ≤ 一批的库仍然只发 1 次调用 ⇒ 小库的行为与分批之前完全一致。
    """
    from ..interpreter import _get_light_llm
    from langchain_core.messages import HumanMessage

    tables = list(tables or [])
    if not tables:
        return ""
    chunks = [tables[i:i + _PROFILE_BATCH_TABLES]
              for i in range(0, len(tables), _PROFILE_BATCH_TABLES)]
    llm = _get_light_llm("dbprofile")
    sem = asyncio.Semaphore(_PROFILE_CONCURRENCY)

    async def _one(chunk):
        async with sem:
            try:
                prompt = _PROFILE_LLM_PROMPT.format(schema=_build_comment_text(chunk, header=False))
                resp = await llm.ainvoke([HumanMessage(content=prompt)])
                text = (resp.content if hasattr(resp, "content") else str(resp)).strip()
                return text or _build_comment_text(chunk, header=False)
            except Exception as e:  # noqa: BLE001 单批失败⛔ 不许拖垮整库
                logger.warning(f"表概览第 {len(chunk)} 张表的一批生成失败，这批降级为注释拼接: {e}")
                return _build_comment_text(chunk, header=False)

    # gather 保序：结果按 chunks 顺序拼回 ⇒ 与"一次性生成"的表序一致
    blocks = await asyncio.gather(*[_one(c) for c in chunks])
    return "\n".join(blocks)


async def get_db_profile(tenant_id: str, *, datasource_id: str = "",
                         persist_dir: str | None = None) -> str:
    """返回缓存的全库中文表概览；指纹变化/文件缺失 → LLM 重新生成并落盘。

    `datasource_id` 为空 = 空间默认库；非空 = 该数据源，**缓存键与文件都按数据源分开**。
    LLM 失败 → 降级为表/列注释拼接（非空）。表为空返回 ""。
    """
    from .tenant_connector import get_connector
    ds = datasource_id or ""
    tables = get_connector(tenant_id, ds or None).get_all_tables_info()
    if not tables:
        return ""
    fp = _schema_fingerprint(tables)
    key = (tenant_id, ds)

    with _memo_lock:
        cached = _memo.get(key)
        if cached and cached[0] == fp:
            return cached[1]

    path = _profile_path(tenant_id, persist_dir, ds)
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("fingerprint") == fp and data.get("text"):
                text = data["text"]
                with _memo_lock:
                    _memo[key] = (fp, text)
                return text
        except Exception:
            pass  # 文件损坏 → 重新生成

    try:
        text = await _generate_profile(tenant_id, tables)
    except Exception as e:
        logger.warning(f"表概览 LLM 生成失败，降级为注释拼接（tenant={tenant_id}, ds={ds}）: {e}")
        text = _build_comment_text(tables)

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"fingerprint": fp, "text": text}, ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, path)  # 原子替换，避免多 worker 并发读到半截文件
    except Exception as e:
        logger.warning(f"表概览落盘失败（非致命，tenant={tenant_id}, ds={ds}）: {e}")

    with _memo_lock:
        _memo[key] = (fp, text)
    return text


def get_db_profile_sync(tenant_id: str, *, datasource_id: str = "") -> str:
    """只读缓存查询（不发 LLM、不内省），供同步兜底；无缓存返回 ""。"""
    ds = datasource_id or ""
    with _memo_lock:
        cached = _memo.get((tenant_id, ds))
        if cached:
            return cached[1]
    path = _profile_path(tenant_id, None, ds)
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            return data.get("text", "")
    except Exception:
        pass
    return ""
