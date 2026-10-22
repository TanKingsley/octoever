"""爬虫历史快照版本 —— 落库记录 + 列表/查看 + 超管恢复（P2-①）。

每次 crawl 落库（`_save_results_to_db`）调用 `record_snapshot` 写一条不可变快照，
记录**本次实际写入的行**（flattened row_data，含 source_ref 血缘键）。之后：
- 版本列表 / 快照查看：回溯「某时刻数据长什么样」；
- 超管恢复：把历史快照 upsert 回落库表 → 现有问答即可对「该时刻数据」提问。

快照表在 meta 库（crawl_versions），与落库目标（分析库）解耦；`data` 行内含
`_crawled_at`（爬取时刻，`_` 前缀内部键，不物化为落库列，仅供展示）。
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from datetime import datetime

from sqlalchemy.orm import defer

from ..models.base import get_meta_session
from ..models.crawl import CrawlVersion

logger = logging.getLogger(__name__)

# 表名标识符白名单：仅字母/数字/下划线。防用户可控 target_table 裸拼进 `ALTER TABLE {name}` 的注入面。
_TABLE_IDENT_RE = re.compile(r"^[A-Za-z0-9_]+$")
# 生成默认表名时的组件清洗：非 ASCII 字母数字下划线一律折叠成 `_`
# （中文在 MySQL 里带反引号是合法的，但本仓表名是**裸拼**进 DDL 的 ⇒ 只放可证明安全的字符）。
_TABLE_COMPONENT_RE = re.compile(r"[^A-Za-z0-9_]+")


def is_valid_table_name(name: str) -> bool:
    """落库表名能否裸拼进 DDL（与 `safe_table_name` 同一白名单）。空串视为"未指定"，由调用方决定默认。"""
    return bool(_TABLE_IDENT_RE.fullmatch((name or "").strip()))


def suggest_table_name(*, source_id: str) -> str:
    """默认落库表名：`crawl_<源ID后6位>`（例 `crawl_def456`）。

    🔴 **只含源 ID**，不含类型/日期（2026-10-22 用户拍板简化：原名 30 字符太长）。
       表名必须**按源稳定**：增量去重（`skip` 依赖表内已有 URL）、下游联动（landing 只读一张表）、
       `_ext` 结果表派生、导出/快照恢复全部按表名定位 —— 名字按"每趟/每天"重算，这些会一起散架。
       类型与建源日仍可在采集源/落库版本里查到，不必塞进表名。
    🔴 只生成 ASCII：表名是裸拼进 `ALTER TABLE {name}` 的（见 `_TABLE_IDENT_RE`）。
    """
    sid = _TABLE_COMPONENT_RE.sub("", str(source_id or ""))[-6:]
    return f"crawl_{sid}"[:64] if sid else "crawl_landing"

# 单条快照 INSERT 的负载上限（v0.84）。为什么要有这道闸：
# MySQL 的 `max_allowed_packet` 常规是 64MB，超了服务端**在收包途中**掐断连接
# （2006 "MySQL server has gone away"），而 `record_snapshot` 按设计把异常降级成一条 WARNING
# 不冒泡 —— 用户看到的是「产出 144 行却没有版本快照」，完全联想不到「正文太大」。
# 实测事故：上海源 144 行 × 每行 20~29 万字乱码正文 = 147,883,459 字符 ≈ 148MB，直接把连接写崩。
# 取 32MB = 64MB 的一半，给 config 字段与语句开销留余量。**宁可如实少一条快照，也不要写崩连接**。
# 服务端若把 `max_allowed_packet` 调得比 64MB 更小，32MB 仍可能超 → 由下面的 except 兜住。
_SNAPSHOT_PAYLOAD_MAX_BYTES = 32 * 1024 * 1024


def safe_table_name(name: str, *, fallback: str = "crawl_landing", emit=None) -> str:
    """表名安全化：非法标识符（含引号/分号/反引号/空格/点号等）回退 fallback 并 WARN。

    persist 落库补列与 version 恢复补列共用同一防线；合法则原样返回。
    """
    name = (name or "").strip()
    if _TABLE_IDENT_RE.fullmatch(name):
        return name
    if emit:
        emit("WARN", f"目标表名非法，已回退 {fallback}: {name!r}")
    return fallback


def _row_to_dict(row: CrawlVersion, *, with_data: bool) -> dict:
    d = {
        "id": row.id,
        "tenant_id": row.tenant_id,
        "source_id": row.source_id,
        "source_name": row.source_name,
        "target_table": row.target_table,
        "datasource_id": row.datasource_id,
        "task_id": row.task_id,
        "snapshot_at": str(row.snapshot_at) if row.snapshot_at else "",
        "row_count": row.row_count,
    }
    if with_data:
        d["data"] = row.data or []
        d["config"] = row.config or {}
    return d


# 配置快照白名单：只保留「配置性」键，剥离运行时状态（status/批准/漂移状态/检查结果/时间戳）。
# （fields/extract_config_id/incremental/to_rag 为历史遗留死键，引擎全链路不读，已从白名单剔除——见 P2-A6/C1）
# C4：补 crawl（整站递归上限，缺失则快照无法还原 whole_site 行为）与 alerts（终局失败告警配置）。
# v0.35：补 template_id（来源解析模板血缘，纯配置性键，随快照保留）。
# v0.41：补 content_crypt（正文压缩加密落库开关，快照 config 保留便于溯源当时是否加密）。
_CONFIG_KEYS = (
    "name", "type", "seeds", "allowed_domains", "respect_robots", "user_agent",
    "fetch", "parse", "schedule", "output", "crawl", "alerts",
    "raw_retention_days", "drift", "template_id", "content_crypt",
)


def _strip_proxy_userinfo(url: str) -> str:
    """剥掉代理 URL 的 userinfo（`user:pass@`）——保留 scheme://host[:port]。

    httpx 代理支持 `http://user:pass@proxy:8080` 内嵌明文凭据，原样进快照会放大面：
    urlparse 解析后重写 netloc 为 host[:port]（`p.hostname` 不含方括号，IPv6 补回）。
    无 scheme / 无 userinfo → 原样返回。
    """
    s = (url or "").strip()
    if not s:
        return s
    from urllib.parse import urlparse, urlunparse
    p = urlparse(s)
    if p.scheme and (p.username or p.password):
        host = p.hostname or ""
        netloc = f"[{host}]" if ":" in host else host
        if p.port:
            netloc = f"{netloc}:{p.port}"
        return urlunparse(p._replace(netloc=netloc))
    return s


def _sanitize_config(source: dict) -> dict:
    """源配置 → 脱敏快照：白名单选键 + 剥离 fetch 内的明文凭据 + output.conn 口令。

    compliance 已提示「登录凭据以明文存于采集源配置（meta 库）」，快照不应再放大该面：
    `fetch.cookies`（静态 Cookie）与 `fetch.login`（表单登录）置空占位，其余保留。
    `output.conn.pass`（自定义连接 DB 口令）同样剥掉——快照可读性只需 host/库名/用户。
    """
    conf = {k: source.get(k) for k in _CONFIG_KEYS if k in source}
    fetch = conf.get("fetch")
    if isinstance(fetch, dict):
        fetch = dict(fetch)
        fetch.pop("cookies", None)
        fetch.pop("login", None)
        fetch["cookies"] = {}
        fetch["login"] = {}
        # 自定义请求头：剥离疑似凭据的键（Authorization/Cookie/API Key 等），保留普通头
        hdrs = fetch.get("headers")
        if isinstance(hdrs, dict):
            _SENSITIVE_HEADER_KEYS = {
                "authorization", "cookie", "set-cookie", "proxy-authorization",
                "x-api-key", "api-key", "x-auth-token", "x-access-token",
            }
            fetch["headers"] = {k: v for k, v in hdrs.items()
                                if str(k).strip().lower() not in _SENSITIVE_HEADER_KEYS}
        # 代理地址可带 userinfo（http://user:pass@host:port）——同样剥离，仅保留 host[:port]
        proxy = fetch.get("proxy")
        if isinstance(proxy, str):
            fetch["proxy"] = _strip_proxy_userinfo(proxy)
        proxies = fetch.get("proxies")
        if isinstance(proxies, list):
            fetch["proxies"] = [_strip_proxy_userinfo(p) for p in proxies if isinstance(p, str)]
        conf["fetch"] = fetch
    outp = conf.get("output")
    if isinstance(outp, dict):
        outp = dict(outp)
        conn = outp.get("conn")
        if isinstance(conn, dict):
            outp["conn"] = {k: v for k, v in conn.items() if k != "pass"}
        conf["output"] = outp
    return conf


def snapshot_columns(rows: list[dict]) -> list[str]:
    """快照行的列集 = 所有行键的并集，跳过 `_` 前缀内部键（如 _crawled_at）与 id。

    恢复建表 / as-of 影子表物化共用，保证与快照行逐列对应。
    """
    cols: list[str] = []
    for row in rows:
        for k in row:
            if k == "id" or k.startswith("_"):
                continue
            if k not in cols:
                cols.append(k)
    return cols


# 自定义字段列类型 → SQLAlchemy 类型 / 补列 DDL（v0.42）。文法单一事实源在 source_store
# （parse_coltype/canon_coltype），此处只做映射；spec 无法解析 → Text/TEXT 兜底。
# 建表走 SA 类型编译、补列走同参 DDL 字符串——两路径用同一解析结果，避免同列两型。


def _parse_spec(spec):
    from .source_store import parse_coltype

    return parse_coltype(spec) if isinstance(spec, str) and spec else None


def _sa_coltype(spec):
    """规范串 → SQLAlchemy 列类型（实例）；无法解析/缺省 → Text。duration 等内置列特判在 build_typed_table。"""
    import sqlalchemy as sa

    p = _parse_spec(spec)
    if p is None:
        return sa.Text()
    kind = p["kind"]
    if kind == "text":
        return sa.Text()
    if kind == "longtext":
        # MySQL 真 LONGTEXT（上限 4GB）；sqlite 无差异，退回 Text（同 REAL/TEXT 亲和）。
        from sqlalchemy.dialects import mysql as _mysql

        return sa.Text().with_variant(_mysql.LONGTEXT(), "mysql")
    if kind == "varchar":
        return sa.String(p.get("length", 255))
    if kind == "int":
        return sa.Integer()
    if kind == "bigint":
        return sa.BigInteger()
    if kind == "float":
        return sa.Float()
    if kind == "double":
        # FLOAT(单精) vs DOUBLE(双精) 在 MySQL 有存储差异；sqlite 无差异（同 REAL 亲和）。
        from sqlalchemy.dialects import mysql as _mysql

        return sa.Float().with_variant(_mysql.DOUBLE(), "mysql")
    if kind == "decimal":
        return sa.DECIMAL(p.get("precision", 10), p.get("scale", 0))
    if kind == "date":
        return sa.Date()
    if kind == "datetime":
        return sa.DateTime()
    return sa.Text()


def _coltype_ddl(spec) -> str:
    """规范串 → 裸拼 `ADD COLUMN` 的 DDL 类型；无法解析 → TEXT。只吃白名单文法（parse 保证），无注入面。

    与 _sa_coltype 同源（同一 parse 结果）：INT 落库关键字惯例写作 INTEGER，
    保证补列路径与整表建表（SA 编译）同列名同类型，不因路径不同产生同列两型。
    """
    p = _parse_spec(spec)
    if p is None:
        return "TEXT"
    kind = p["kind"]
    if kind == "varchar":
        return f"VARCHAR({p.get('length', 255)})"
    if kind == "decimal":
        return f"DECIMAL({p.get('precision', 10)},{p.get('scale', 0)})"
    if kind == "int":
        return "INTEGER"
    return kind.upper()


def build_typed_table(table_name: str, cols: list[str], coltypes: dict | None = None):
    """按快照列集构建带类型的表对象（id 自增主键 + 元数据列类型）。

    duration_ms/confidence_avg → Float，source_ref → String(500)，task_id → String(32)，其余 Text；
    coltypes（{列名: 规范串}）为自定义字段声明类型（如 "varchar(100)"/"decimal(10,2)"/"int"），
    命中该列则覆盖为对应 SQLAlchemy 类型（默认/无法解析 text 与回退一致）。
    与 engine_persist 落库建表类型一致，保证同构可查。
    """
    import sqlalchemy as sa

    coltypes = coltypes or {}
    columns = [sa.Column("id", sa.Integer, primary_key=True, autoincrement=True)]
    for cn in cols:
        if cn in coltypes:
            coltype = _sa_coltype(coltypes.get(cn))
        elif cn in ("duration_ms", "confidence_avg"):
            coltype = sa.Float
        elif cn == "source_ref":
            coltype = sa.String(500)
        elif cn == "task_id":
            coltype = sa.String(32)
        else:
            coltype = sa.Text
        columns.append(sa.Column(cn, coltype))
    return sa.Table(table_name, sa.MetaData(), *columns)


def add_missing_columns(conn, inspector, target_table: str, cols: list[str],
                        coltypes: dict | None = None) -> list[str]:
    """幂等补列：目标表已存在时，把缺的列 `ALTER TABLE ... ADD COLUMN ... <dtype>` 补齐。

    dtype = coltypes.get(列) 规范串的 DDL 类型（_coltype_ddl），未声明/无法解析 → TEXT。
    persist 落库补列（persist_crawl_results）与版本恢复补列（restore_version）共用——
    全仓唯一一份 ADD COLUMN 拼接，杜绝两份 f-string 漂移（D8）。返回本次新增列，
    调用方拿非空列表记日志；无缺失 → 空列表，不拼 SQL 不 commit。
    """
    import sqlalchemy as sa

    coltypes = coltypes or {}
    existing = {c["name"] for c in inspector.get_columns(target_table)}
    missing = [c for c in cols if c not in existing]
    if missing:
        # 标识符经 dialect 引用器加引号：保留字 / 首字符为数字的列名也可安全裸拼（
        # 入参侧仍先过 safe_table_name/调用方白名单，引用是第二道防线）。
        prep = conn.dialect.identifier_preparer
        qt = prep.quote
        for c in missing:
            dtype = _coltype_ddl(coltypes.get(c))
            conn.execute(sa.text(f"ALTER TABLE {qt(target_table)} ADD COLUMN {qt(c)} {dtype}"))
        conn.commit()
    return missing


def _snapshot_payload_bytes(rows: list[dict]) -> int:
    """`rows` 序列化成 JSON 后的**字节数**（快照实际发上 wire 的就是这段文本）。

    **必须与 SQLAlchemy 的序列化口径逐字一致**，否则这颗闸量的和真发出去的对不上：方言的
    `_json_serializer` 是 `None` → 走 stdlib `json.dumps` 默认值，即 `ensure_ascii=True` 且
    **没有 `default=`**。两个后果都是「低估」：
    - `ensure_ascii=True` 把非 ASCII 转成 `\\uXXXX`（6 字符）—— 中文正文比 UTF-8 的 3 字节还大，
      latin-1 乱码（U+0080~U+00FF）更是 6 字符 vs 2 字节，**3 倍**。用 `ensure_ascii=False` 量
      会把 148MB 量成三分之一，闸门形同虚设；
    - 没有 `default=` ⟹ 行里混进 datetime 之类会直接 `TypeError`。那种情况交给
      `record_snapshot` 原有的 except 去报，这里返回 0 = **不拦**（本模块 fail-open 的老口径：
      宁可漏拦一条也不误伤正常写入）。
    """
    try:
        return len(json.dumps(rows).encode("utf-8"))
    except Exception:
        return 0


def record_snapshot(tenant_id: str, source_id: str, source_name: str,
                    target_table: str, datasource_id: str, task_id: str,
                    rows: list[dict], config: dict | None = None) -> int | None:
    """写一条版本快照。异常降级 WARN 不冒泡（版本失败不应阻断爬取落库）。

    `config` 为当时的源配置（可选），落库前经 `_sanitize_config` 脱敏（剥离 cookies/login）。
    """
    if not source_id or not rows:
        return None
    payload = _snapshot_payload_bytes(rows)
    if payload > _SNAPSHOT_PAYLOAD_MAX_BYTES:
        # 见模块头常量注释：先量后写。真发出去就是「连接被服务端掐断」，代价比少一条快照大得多
        # （连接池报废 + 服务端白扛一次 148MB 收包）。这里如实报出体积，调用侧日志能直接看到根因。
        logger.warning(
            "[crawl] 版本快照跳过（负载 %.1fMB 超上限 %.0fMB，写了会把 MySQL 连接撑断）: "
            "tenant=%s, source=%s, rows=%d",
            payload / 1048576, _SNAPSHOT_PAYLOAD_MAX_BYTES / 1048576, tenant_id, source_id, len(rows),
        )
        return None
    session = get_meta_session()
    try:
        ver = CrawlVersion(
            tenant_id=tenant_id,
            source_id=source_id,
            source_name=(source_name or "")[:128],
            target_table=(target_table or "")[:128],
            datasource_id=(datasource_id or "")[:64],
            task_id=(task_id or "")[:32],
            snapshot_at=datetime.now(),  # noqa: DTZ005 库列朴素时间，与 TTL 清理同口径
            row_count=len(rows),
            data=rows,
            config=_sanitize_config(config or {}),
        )
        session.add(ver)
        session.commit()
        session.refresh(ver)
        logger.info(f"[crawl] 版本快照已记录: tenant={tenant_id}, source={source_id}, "
                    f"table={target_table}, rows={len(rows)}, ver_id={ver.id}")
        return ver.id
    except Exception:
        session.rollback()
        logger.warning(f"[crawl] 版本快照记录失败（不影响落库）: tenant={tenant_id}, source={source_id}",
                       exc_info=True)
        return None
    finally:
        session.close()


def list_versions(tenant_id: str, source_id: str | None = None,
                  target_table: str | None = None, limit: int = 50) -> list[dict]:
    """版本列表，snapshot_at 倒序，**不含 data**（列表轻量）。

    可按 source_id 或 target_table 过滤（空 = 不过滤，向后兼容）。
    """
    session = get_meta_session()
    try:
        q = session.query(CrawlVersion).filter(CrawlVersion.tenant_id == tenant_id)
        if source_id:
            q = q.filter(CrawlVersion.source_id == source_id)
        if target_table:
            q = q.filter(CrawlVersion.target_table == target_table)
        # 列表不含 data/config（见 _row_to_dict with_data=False 语义）：defer 掉两个大 JSON
        # blob，SELECT 不拉 data（单格最大 ~382KB）→ 即便 filesort 也不撑爆 sort buffer（MySQL 1038）。
        q = q.options(defer(CrawlVersion.data), defer(CrawlVersion.config))
        rows = q.order_by(CrawlVersion.snapshot_at.desc(), CrawlVersion.id.desc()).limit(
            max(1, min(int(limit), 500))
        ).all()
        return [_row_to_dict(r, with_data=False) for r in rows]
    finally:
        session.close()


def latest_snapshot_before(tenant_id: str, target_table: str, dt: datetime) -> dict | None:
    """目标表在 dt 时刻（含）之前最近的一条版本快照，含 data。

    as-of 时间回溯：`snapshot_at <= dt` 取最新；无则 None。
    """
    session = get_meta_session()
    try:
        row = session.query(CrawlVersion).filter(
            CrawlVersion.tenant_id == tenant_id,
            CrawlVersion.target_table == target_table,
            CrawlVersion.snapshot_at <= dt,
        ).order_by(CrawlVersion.snapshot_at.desc(), CrawlVersion.id.desc()).first()
        return _row_to_dict(row, with_data=True) if row else None
    finally:
        session.close()


def latest_snapshot_for_task(tenant_id: str, task_id: str) -> dict | None:
    """某任务（run_id）最近的一条版本快照，含 data。

    投放可选化：一条 run 可能有两条快照——收尾时的「留存快照」（target_table=""，mode≠db）
    与跑后推送落库时的「具体投放快照」（target_table 有值）。按 snapshot_at/id 倒序取最新，
    两条都返回该 run 的行数据（同为该 run 产出行），供 delivery 元数据 / 推送 / 留存导出。
    """
    session = get_meta_session()
    try:
        row = session.query(CrawlVersion).filter(
            CrawlVersion.tenant_id == tenant_id,
            CrawlVersion.task_id == (task_id or "")[:32],
        ).order_by(CrawlVersion.snapshot_at.desc(), CrawlVersion.id.desc()).first()
        return _row_to_dict(row, with_data=True) if row else None
    finally:
        session.close()


def all_snapshots_for_task(tenant_id: str, task_id: str) -> list[dict]:
    """某任务（run_id）的**全部**版本快照（含 data/config），snapshot_at/id 升序。

    真·单行持续任务父行（continuous=1）每轮留存一条快照、共享同一 task_id=父 run_id ——
    累积导出/推送要把各轮快照合成整份，需要全量（latest_snapshot_for_task 只给最近一轮）。
    """
    session = get_meta_session()
    try:
        rows = session.query(CrawlVersion).filter(
            CrawlVersion.tenant_id == tenant_id,
            CrawlVersion.task_id == (task_id or "")[:32],
        ).order_by(CrawlVersion.snapshot_at.asc(), CrawlVersion.id.asc()).all()
        return [_row_to_dict(r, with_data=True) for r in rows]
    finally:
        session.close()


def merge_rows_by_ref(rows: list[dict]) -> list[dict]:
    """按 source_ref 最新覆盖旧、保首见顺序，把多轮产出行合成整份累积行。

    持续任务各轮快照只含本轮产出行；同一 URL 的 ref（crawl:{url}）跨轮稳定 —— 后轮刷新覆盖
    前轮、首见顺序不变 → 累积 = 曾发现 URL 的最新内容（按首次出现排序）。剥内部键（`_` 前缀）
    与 ref/id，对齐快照列语义，避免渲染/再次落库把内部键当数据列。TTL 已删旧轮不在并集内
    （属预期：导出=现存快照并集）。无 ref 的行退化为整行 JSON 键（内容不同各自保留）。
    """
    by_key: dict[str, int] = {}
    order: list[dict] = []
    for row in rows or []:
        ref = str(row.get("source_ref") or row.get("_url") or row.get("url") or "")
        key = ref or json.dumps(
            {k: v for k, v in row.items() if k not in ("_crawled_at", "created_at")},
            ensure_ascii=False, sort_keys=True)
        if key in by_key:
            order[by_key[key]] = row  # 最新轮覆盖内容，原位替换（保住首见次序）
        else:
            by_key[key] = len(order)
            order.append(row)
    return [
        {k: v for k, v in row.items() if not k.startswith("_") and k not in ("ref", "id")}
        for row in order
    ]


def get_version(tenant_id: str, version_id: int) -> dict | None:
    """版本详情（含 data 快照行）。不存在 / 非本空间返回 None。"""
    session = get_meta_session()
    try:
        row = session.query(CrawlVersion).filter(
            CrawlVersion.tenant_id == tenant_id,
            CrawlVersion.id == version_id,
        ).first()
        return _row_to_dict(row, with_data=True) if row else None
    finally:
        session.close()


def delete_version(tenant_id: str, version_id: int) -> bool:
    """删除版本记录（超管清理）。"""
    session = get_meta_session()
    try:
        row = session.query(CrawlVersion).filter(
            CrawlVersion.tenant_id == tenant_id,
            CrawlVersion.id == version_id,
        ).first()
        if row is None:
            return False
        session.delete(row)
        session.commit()
        return True
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def delete_snapshots_for_runs(tenant_id: str, run_ids) -> int:
    """级联删除这些任务（run_id）产生的全部留存快照，返回删除条数。

    任务删除用：`crawl_versions.task_id` 存的就是 `str(run_id)`（runner/persist 调用口径，
    见 `record_snapshot` 的调用方），与 `crawl_runs.id` 一一对应 —— 故可按任务精确定位。
    与 `delete_version`（超管按版本 id 单删）是同一件事的批量版。

    **不做任何状态校验**（该不该删由调用方 `runs_store.delete_runs` 判定：运行中/在用持续父行
    早已被挡在外面）。失败**不抛**（记警告返 0）：调用方那时 crawl_runs 行已提交删除，留几行
    孤儿快照无害（源档案「版本」仍可见、TTL 到期自清），不能反过来让已完成的删除"看起来失败"。
    """
    ids = [s for s in (str(i).strip() for i in (run_ids or [])) if s.isdigit()]
    if not ids:
        return 0
    session = get_meta_session()
    try:
        rows = session.query(CrawlVersion).filter(
            CrawlVersion.tenant_id == tenant_id,
            CrawlVersion.task_id.in_(ids),
        ).all()
        n = len(rows)
        if n:
            for r in rows:
                session.delete(r)
            session.commit()
            logger.info(f"[crawl] 任务级联删除留存快照: tenant={tenant_id}, "
                        f"runs={len(ids)}, deleted={n}")
        return n
    except Exception:
        session.rollback()
        logger.warning(f"[crawl] 任务留存快照级联删除失败: tenant={tenant_id}, "
                       f"runs={len(ids)}", exc_info=True)
        return 0
    finally:
        session.close()


def restore_version(tenant_id: str, version_id: int,
                    emit_log: Callable[[str, str], None] | None = None) -> dict:
    """超管恢复：把版本快照 upsert 回落库表（按 source_ref，有则 UPDATE、无则 INSERT）。

    目标表不存在 → 自动建表；存在但缺快照列 → 幂等 ALTER ADD。返回恢复统计。
    版本不存在 / 无行 → 抛 ValueError（由路由转 4xx）。
    """
    import sqlalchemy as sa

    from ..db.tenant_connector import get_connector

    _log = emit_log or (lambda lv, msg: None)
    ver = get_version(tenant_id, version_id)
    if ver is None:
        raise ValueError("版本不存在")
    rows = ver.get("data") or []
    if not rows:
        raise ValueError("该版本无数据可恢复")
    if not (ver.get("target_table") or "").strip():
        # 投放可选化：mode=none 的留存快照没有落库目标表，restore 无处可写——
        # 抛错由路由转 4xx（前端对该类快照禁用「恢复」按钮，提示先推送落库）。
        raise ValueError("该版本为保留快照（未落库），请先从任务推送落库后再恢复")

    target_table = safe_table_name(ver["target_table"], emit=_log)
    engine = get_connector(tenant_id, ver.get("datasource_id") or None).engine

    # 列集 = 所有行键的并集，跳过 `_` 前缀内部键（如 _crawled_at）与 id
    cols = snapshot_columns(rows)

    inspector = sa.inspect(engine)
    table_exists = target_table in inspector.get_table_names()
    with engine.connect() as conn:
        if not table_exists:
            tb = build_typed_table(target_table, cols)
            tb.create(engine)
            _log("INFO", f"[crawl] 恢复建表: {target_table} ({len(cols)} 列)")
        else:
            missing = add_missing_columns(conn, inspector, target_table, cols)
            if missing:
                _log("INFO", f"[crawl] 恢复补列: {target_table} +{','.join(missing)}")

        table = sa.Table(target_table, sa.MetaData(), autoload_with=engine)
        restored = 0
        for row in rows:
            data = {k: v for k, v in row.items() if k in cols}
            existing_row = conn.execute(
                table.select().where(table.c.source_ref == row.get("source_ref", ""))
            ).first()
            if existing_row:
                conn.execute(table.update().where(table.c.id == existing_row.id).values(**data))
            else:
                conn.execute(table.insert().values(**data))
            restored += 1
        conn.commit()

    _log("INFO", f"[crawl] 版本恢复完成: table={target_table}, rows={restored}, ver_id={version_id}")
    return {
        "restored": restored,
        "rows": len(rows),
        "target_table": target_table,
        "snapshot_at": ver["snapshot_at"],
        "version_id": version_id,
    }


def cleanup_expired_versions(tenant_id: str, max_age_days: int) -> int:
    """按 TTL 清理超期版本快照（`snapshot_at` 早于 now-max_age_days）。返回删除条数。

    供定时调度器每日调用（crawl_snapshot_ttl_days）。0/负值 = 关闭清理。
    """
    if not max_age_days or max_age_days <= 0:
        return 0
    from datetime import timedelta

    cutoff = datetime.now() - timedelta(days=max_age_days)  # noqa: DTZ005 与 snapshot_at 同朴素口径
    session = get_meta_session()
    try:
        rows = session.query(CrawlVersion).filter(
            CrawlVersion.tenant_id == tenant_id,
            CrawlVersion.snapshot_at < cutoff,
        ).all()
        n = len(rows)
        if n:
            for r in rows:
                session.delete(r)
            session.commit()
            logger.info(f"[crawl] TTL 清理超期快照: tenant={tenant_id}, "
                        f"max_age_days={max_age_days}, deleted={n}")
        return n
    except Exception:
        session.rollback()
        logger.warning(f"[crawl] TTL 快照清理失败: tenant={tenant_id}", exc_info=True)
        return 0
    finally:
        session.close()
