"""数据库表概览（db_profile）。

表加载后先对当前库做一次中文「表概览」理解（每张表用途 + 字段含义），
按 schema 指纹（md5 表名/列/注释）缓存并按指纹自动刷新，注入：
- meta 表结构问答提示词（routes_query._build_meta_result）
- SQL 生成 schema 提示词（pipeline Step 1）

纯自动：无人工校正 UI；LLM 失败时降级为表/列注释拼接，永不为空。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)

_PROFILE_FILENAME = "db_profile.json"

# 进程内 memo：{tenant_id: (fingerprint, text)}，避免同一进程重复读盘
_memo: dict[str, tuple[str, str]] = {}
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


def _build_comment_text(tables) -> str:
    """降级路径：纯表/列注释拼接，无需 LLM（保证概览永不为空）。"""
    lines = [f"# 数据库表概览（共 {len(tables)} 张表，自动整理）"]
    for t in tables:
        head = f"## {t.name}" + (f" {t.comment}" if getattr(t, "comment", "") else "")
        lines.append(head)
        for c in t.columns:
            cm = c.get("comment") or "未注明"
            lines.append(f"- {c['name']}: {cm}")
        for fk in t.foreign_keys:
            lines.append(f"关联：{fk['column']} -> {fk['referred_table']}.{fk['referred_column']}")
    return "\n".join(lines)


def _profile_path(tenant_id: str, persist_dir: str | None = None) -> Path:
    if persist_dir:
        return Path(persist_dir) / _PROFILE_FILENAME
    return Path(settings.project_root) / "data" / tenant_id / _PROFILE_FILENAME


async def _generate_profile(tenant_id: str, tables) -> str:
    """用轻量 LLM（role=dbprofile，成本标签自动挂）生成中文表概览。"""
    from ..interpreter import _get_light_llm
    from langchain_core.messages import HumanMessage
    llm = _get_light_llm("dbprofile")
    prompt = _PROFILE_LLM_PROMPT.format(schema=_build_comment_text(tables))
    resp = await llm.ainvoke([HumanMessage(content=prompt)])
    text = (resp.content if hasattr(resp, "content") else str(resp)).strip()
    return text or _build_comment_text(tables)


async def get_db_profile(tenant_id: str, *, persist_dir: str | None = None) -> str:
    """返回缓存的全库中文表概览；指纹变化/文件缺失 → LLM 重新生成并落盘。

    LLM 失败 → 降级为表/列注释拼接（非空）。表为空返回 ""。
    """
    from .tenant_connector import get_connector
    tables = get_connector(tenant_id).get_all_tables_info()
    if not tables:
        return ""
    fp = _schema_fingerprint(tables)

    with _memo_lock:
        cached = _memo.get(tenant_id)
        if cached and cached[0] == fp:
            return cached[1]

    path = _profile_path(tenant_id, persist_dir)
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("fingerprint") == fp and data.get("text"):
                text = data["text"]
                with _memo_lock:
                    _memo[tenant_id] = (fp, text)
                return text
        except Exception:
            pass  # 文件损坏 → 重新生成

    try:
        text = await _generate_profile(tenant_id, tables)
    except Exception as e:
        logger.warning(f"表概览 LLM 生成失败，降级为注释拼接（tenant={tenant_id}）: {e}")
        text = _build_comment_text(tables)

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"fingerprint": fp, "text": text}, ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, path)  # 原子替换，避免多 worker 并发读到半截文件
    except Exception as e:
        logger.warning(f"表概览落盘失败（非致命，tenant={tenant_id}）: {e}")

    with _memo_lock:
        _memo[tenant_id] = (fp, text)
    return text


def get_db_profile_sync(tenant_id: str) -> str:
    """只读缓存查询（不发 LLM、不内省），供同步兜底；无缓存返回 ""。"""
    with _memo_lock:
        cached = _memo.get(tenant_id)
        if cached:
            return cached[1]
    path = _profile_path(tenant_id)
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            return data.get("text", "")
    except Exception:
        pass
    return ""
