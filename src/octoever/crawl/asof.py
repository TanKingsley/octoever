"""NL2SQL as-of 时间回溯 —— executor SQL 改写（Phase 3 最后一项）。

用户显式指定回溯点（crawl 版本 id 或某时刻），NL2SQL 执行时把目标爬虫表的
FROM 改写指向该版本快照物化的影子表，**不动现网表**——任何能问数的人都能自助
回溯某时刻数据（无需超管先恢复，也不污染现网表）。

约定：
- **只做显式 as-of**：调用方明确传 `as_of` 才改写。不做 NL 时间表达式自动映射
  （「最近7天」通常是现网过滤而非历史时刻，自动映射易误伤）。
- **多源表按版本语义**：物化的是所选版本那一次 run 的行（与 restore 一致），
  不做跨版本重建「全表某时刻状态」。
- **影子表一次性**：每请求 建→查→drop；崩溃残留由下次 `DROP TABLE IF EXISTS`
  自愈；不进 schema 索引。

改写发生在 pipeline Step 7b 执行前：`apply_asof(sql, as_of=..., engine=...)`
返回 (改写后 SQL, 影子表名列表, 警告列表)。缓存/历史/训练库仍存原始 SQL。
"""

from __future__ import annotations

import logging
from datetime import datetime

logger = logging.getLogger(__name__)


def _parse_dt(s: str) -> datetime | None:
    """宽松解析时间串 → datetime。支持 date-only / 空格或 T 分隔 / 带微秒时区。"""
    s = str(s).strip()
    if not s:
        return None
    try:
        v = datetime.fromisoformat(s)
        return v
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _resolve_version(tenant_id: str, as_of: str, table_name: str):
    """按 as_of 解析目标表在该回溯点的版本快照（含 data）。

    返回 (version_dict | None, warn: str)。version_dict 含 data 行。
    - as_of 为整数串 → 精确取该版本，校验其 target_table 与查询表一致；
    - as_of 为时间串 → 取 target_table 在 dt 之前最近一条快照（大小写兜底扫描）。
    """
    from .versioning import get_version, latest_snapshot_before, list_versions

    s = str(as_of or "").strip()
    if not s:
        return None, "as_of 为空"
    if s.isdigit():
        ver = get_version(tenant_id, int(s))
        if ver is None:
            return None, f"版本 #{s} 不存在"
        if (ver.get("target_table") or "").lower() != table_name.lower():
            return None, f"版本 #{s} 属于表 {ver.get('target_table')}，与查询表 {table_name} 不一致"
        return ver, ""
    dt = _parse_dt(s)
    if dt is None:
        return None, f"无法解析 as_of 时间: {s}"
    ver = latest_snapshot_before(tenant_id, table_name, dt)
    if ver is None:
        # 表名大小写兜底：扫描列表（不含 data，轻量），再取命中版本详情
        for v in list_versions(tenant_id, limit=500):
            if (v.get("target_table") or "").lower() == table_name.lower() and v.get("snapshot_at"):
                vdt = _parse_dt(v["snapshot_at"])
                if vdt is not None and vdt <= dt:
                    ver = get_version(tenant_id, v["id"])
                    if ver:
                        break
    if ver is None:
        return None, f"表 {table_name} 在 {s} 之前无快照"
    return ver, ""


def materialize_snapshot(engine, rows: list[dict], shadow_table: str, live_table: str | None = None) -> None:
    """把快照行物化为影子表。

    - 现网表存在 → 镜像其 schema（`tometadata` 克隆列与类型，跨方言安全），
      快照行填充交集列，其余列留默认——LLM 校验基于现网 schema，影子同构才能跑通；
    - 现网表不存在（已删）→ 回退快照行推导（versioning.build_typed_table）。
    - 先 `DROP TABLE IF EXISTS` 幂等自愈残留；`_` 前缀内部键 / id 不写入。
    """
    import sqlalchemy as sa

    from .versioning import build_typed_table, snapshot_columns

    cols = snapshot_columns(rows)
    with engine.begin() as conn:
        conn.execute(sa.text(f"DROP TABLE IF EXISTS {shadow_table}"))
        if live_table and live_table in sa.inspect(engine).get_table_names():
            live = sa.Table(live_table, sa.MetaData(), autoload_with=engine)
            shadow = live.to_metadata(sa.MetaData())
            shadow.name = shadow_table
            shadow.create(bind=conn)
            shadow_cols = {c.name for c in shadow.columns}
        else:
            shadow = build_typed_table(shadow_table, cols)
            shadow.create(bind=conn)
            shadow_cols = set(cols)
        ins = [c for c in cols if c in shadow_cols]
        if not ins:
            return
        for row in rows:
            data = {c: row.get(c, "") for c in ins}
            conn.execute(shadow.insert().values(**data))


def apply_asof(sql: str, *, as_of, engine, tenant_id: str, dialect: str | None = None,
               request_token: str = ""):
    """NL2SQL as-of 改写：把 SQL 中命中爬虫快照的目标表 FROM 改指影子表。

    返回 (rewritten_sql, shadows: list[str], warns: list[str])。
    - 无 as_of / SQL 解析失败 / 无目标表命中 → 原 SQL 原样返回；
    - 命中多表（JOIN/CTE/子查询内的全部引用）逐表物化与改写；
    - 单表物化失败不影响其它表（WARN 说明）；
    - `request_token`：并发请求下影子表名含唯一 token（`__asof_{ver}_{token}`），
      多用户同时回溯同一版本不再互踩同名影子表（DROP/CREATE 交错即坏）。
    """
    import sqlglot
    from sqlglot import exp

    from ..validator.sql_validator import SQLValidator
    _DIALECT_MAP = SQLValidator._DIALECT_MAP

    as_of_s = str(as_of or "").strip()
    if not as_of_s or not sql or not sql.strip():
        return sql, [], []
    read = _DIALECT_MAP.get((dialect or "sql").strip().lower(), None)
    try:
        parsed = sqlglot.parse(sql, read=read)
        stmt = parsed[0] if parsed else None
        if stmt is None:
            return sql, [], ["SQL 无法解析，跳过 as-of"]
        table_nodes = list(stmt.find_all(exp.Table))
    except Exception as e:
        return sql, [], [f"as-of 解析失败: {type(e).__name__}: {e}"]

    by_name: dict[str, list] = {}
    for n in table_nodes:
        nm = (n.name or "").lower()
        if nm:
            by_name.setdefault(nm, []).append(n)

    shadows: list[str] = []
    warns: list[str] = []
    for nm, nodes in by_name.items():
        ver, warn = _resolve_version(tenant_id, as_of_s, nm)
        if ver is None:
            if warn:
                warns.append(warn)
            continue
        # 影子表名唯一化：同名表并发物化/清理会互踩，token 让每请求独享一张
        shadow = f"__asof_{ver['id']}_{request_token}" if request_token else f"__asof_{ver['id']}"
        try:
            materialize_snapshot(engine, ver.get("data") or [], shadow, live_table=ver.get("target_table"))
            shadows.append(shadow)
        except Exception as e:
            warns.append(f"物化版本 #{ver['id']} 失败: {type(e).__name__}: {e}")
            continue
        for n in nodes:
            n.set("this", exp.to_identifier(shadow))

    if not shadows:
        return sql, [], warns
    try:
        rewritten = stmt.sql(dialect=read or None)
    except Exception as e:
        return sql, [], warns + [f"as-of 重序列化失败: {type(e).__name__}: {e}"]
    return rewritten, shadows, warns


def drop_shadow_tables(engine, shadows: list[str]) -> None:
    """清理影子表（try/except 吞异常，不打断主流程）。"""
    if not shadows:
        return
    import sqlalchemy as sa

    try:
        with engine.begin() as conn:
            for t in shadows:
                conn.execute(sa.text(f"DROP TABLE IF EXISTS {t}"))
    except Exception as e:
        logger.warning(f"[asof] 影子表清理失败: {type(e).__name__}: {e}")
