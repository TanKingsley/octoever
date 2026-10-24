"""爬虫落库 —— 手动「立即抓取」/定时调度的结果直接落库（业务库）+ 版本快照 + NL2SQL 可查性接线。

与 extraction 的 _save_results_to_db 分工：
- extraction 落库 = 抽取任务消费 crawl 源后，把「抽取结果」落库（含 model_name/duration 等元数据）；
- 本模块 = 直接跑 run_crawl 后，把「原始抓取内容」落库
  （url/title/content/source_ref/task_id + 来源列 site_name/site_domain），
  打通验收主链：新建 → 审批 → 手动抓取 → 任务记录 → 版本快照 → NL2SQL。
  来源列按**每行 URL 主机名**归属站点台账（未命中留空），不用源级 data_source_id —— 跨站装配源
  无归属却抓多站，源级取法会让这批整批留空；见 _attribute_site。

目标表列集由快照行键推导（snapshot_columns），`_` 前缀内部键（如 _crawled_at）只进快照展示、
不物化为落库列（与 restore_version / as-of 影子表同构）。
"""

from __future__ import annotations

import logging
import re
from datetime import datetime

from ..utils.generated_data import GENERATED_SENTINEL
from .settings import effective_extraction_link

logger = logging.getLogger(__name__)

_OUTPUT_STRATEGIES = ("skip", "overwrite", "append")
# 产出去向 mode 与读方兜底口径对齐（source_store._normalize_output）：缺省/非法 ⇒ db。
_OUTPUT_MODES = ("db", "none", "file")
_OUTPUT_FILE_FORMATS = ("csv", "xlsx")
# 自定义连接直写（外部交付库）DB 白名单：与 source_store._OUTPUT_CONN_TYPES 同集，此处独立副本保 import 轻量。
_OUTPUT_CONN_TYPES = ("mysql", "postgresql", "sqlite")


def _inline_db_url(conn: dict) -> str | None:
    """output.conn → SQLAlchemy 连接串；db_type 不在白名单 → None（应走平台数据源路径）。

    user/pass 先 URL 转义（口令可能含 @ : / 等保留字符），再复用 utils.db_url.compose_db_url
    （conn 键名 host/port/user/pass/db_name 正好命中 compose 的非 db_ 前缀兼容键集）；
    sqlite 只读 db_name 当文件路径（相对=进程 cwd），compose 原生支持。纯函数，供测试与写引擎共用。
    """
    if not isinstance(conn, dict):
        return None
    db_type = (conn.get("db_type") or "").strip().lower()
    if db_type not in _OUTPUT_CONN_TYPES:
        return None
    from urllib.parse import quote
    from ..utils.db_url import compose_db_url
    parts = dict(conn)
    if db_type != "sqlite":
        parts["user"] = quote(str(conn.get("user") or ""), safe="")
        parts["pass"] = quote(str(conn.get("pass") or ""), safe="")
    return compose_db_url(parts)

# item 结构性键（与 engine._FIELDS_RESERVED 同集，此处独立一份保持 persist import 轻量）。
# _build_rows 按 base 语义取走其中部分，剩余即便平铺在 item 上也不算自定义字段列。
_ROW_RESERVED = frozenset({
    "ref", "content", "url", "title", "source_ref", "task_id", "id", "index",
    "site_name", "site_domain",  # 来源列（按行 URL 主机名归属站点台账）——防同名自定义字段覆盖
    "_title", "_url", "_crawled_at", "created_at",
})

def _field_types_from(source: dict | None) -> dict:
    """从源 parse.fields 推导 {字段名: 类型规范串}（如 "varchar(100)"/"decimal(10,2)"）。

    供建表 DDL 与写入强转；解析失败/无法识别 → 由下游 _coltype_ddl/parse_coltype 回退 text 保底，
    故此处不再白名单过滤。parse 非 dict / fields 非 list / 源为 None（如旧快照 config）→ 空 dict。
    字段名与 engine 取值口径一致取前 40 字符。
    """
    out: dict = {}
    if not isinstance(source, dict):
        return out
    parse = source.get("parse")
    if not isinstance(parse, dict):
        return out
    fields = parse.get("fields")
    if not isinstance(fields, list):
        return out
    for f in fields:
        if not isinstance(f, dict):
            continue
        name = str(f.get("name") or "").strip()[:40]
        if not name:
            continue
        typ = f.get("type")
        out[name] = typ if isinstance(typ, str) and typ.strip() else "text"
    return out


def _crypt_columns_for(source: dict | None) -> frozenset[str]:
    """正文压缩加密作用的列集 = `content` + 声明/回退为 text 型的自定义字段名。

    `content` 在 _ROW_RESERVED、不进 parse.fields → 只能硬编码；自定义字段按声明类型白名单筛：
    只压 text 型（空声明默认 text；varchar/int/date… 结构化字段保持明文、可被 SQL 过滤/排序）。
    """
    from .source_store import parse_coltype  # lazy import 防环（与 _field_types_from 只读源配置一致）

    out = {"content"}
    for name, spec in _field_types_from(source).items():
        try:
            parsed = parse_coltype(spec)  # dict{kind,...} 或 None（非法/空 → 落库按 text 建列）
            kind = None if parsed is None else parsed.get("kind")
        except Exception:  # noqa: BLE001 —— 解析防御，兜底按 text 处理
            kind = None
        if kind is None or kind == "text":
            out.add(name)
    return frozenset(out)


# 宽松日期/时间字面（strict fromisoformat 之外兜底，宁空勿错）：年份必须在前，
# 分隔符支持 - / . 与中文「年月日」（2026年9月6日 / 2026-9-6 / 2026/09/06 / 2026.9.6），
# 可带时间（10:30 / 10:30:00 / 10时30分 / 全角冒号）；纯日期 → 当天 00:00。
# 前缀文本（"发布于：" 等）与月在前格式（MM/DD/YYYY）不认——避免把无关数字误认成日期。
_LOOSE_DT_RE = re.compile(
    r"^(\d{4})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})\s*日?"
    r"(?:[\sT,，]*(?:(\d{1,2})\s*[:：点时]\s*(\d{1,2})\s*分?"
    r"(?:\s*[:：]\s*(\d{1,2})\s*秒?)?))?\s*$"
)


def _loose_parse(s: str):
    """宽松解析 → datetime|None（纯日期给当天 00:00）。month/day/hour/分钟越界 → None。"""
    if not s:
        return None
    m = _LOOSE_DT_RE.match(s)
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if m.group(4) is not None:
        try:
            return datetime(y, mo, d, int(m.group(4)), int(m.group(5)), int(m.group(6) or 0))
        except ValueError:
            return None
    try:
        return datetime(y, mo, d)
    except ValueError:
        return None


# 宽松整数字面：整数部分 + 可选小数 + 可选倍数（万/亿/千）+ 任意非数字尾缀（量词）。
# 数字前后不允许出现任意文本（前缀只放行货币符号），宁空勿错。
_LOOSE_INT_RE = re.compile(r"^([+-]?)(\d+)(?:\.(\d+))?([万亿千]?)([^\d]*)$")


def _loose_int(v):
    """int/bigint 的宽松清洗（strict int() 之外的兜底）：
    - 千分位逗号 / 首部货币符号（¥￥$€£）直接剥离；
    - 尾随量词（人/件/元/次/篇…）剥离只留数字："32件"→32、"3,200"→3200；
    - 带倍数单位换算："3.2万"→32000、"1.2亿元"→120000000（亿量级建议配 bigint）；
    - 小数只在带倍数 / 带单位后缀 / 带货币前缀时允许（四舍五入），裸 "32.5" 不认；
    - 无法识别 / 前缀带杂字（"约32"、英文单位前缀）→ None。
    """
    from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext

    if isinstance(v, bool):
        return int(v)
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v) if v.is_integer() else None
    s = str(v).strip()
    if not s:
        return None
    cur = False
    if s[0] in "¥￥$＄€£":
        cur = True
        s = s[1:].strip()
    s = s.replace(",", "").replace("，", "").replace(" ", "")
    m = _LOOSE_INT_RE.fullmatch(s)
    if not m:
        return None
    sign, ip, fp, mult, suffix = m.groups()
    neg = sign == "-"
    scale = {"万": 10000, "亿": 100000000, "千": 1000}.get(mult or "", 1)
    if fp is None:
        val = int(ip) * scale
        return -val if neg else val
    if not (mult or suffix or cur):
        return None
    try:
        with localcontext() as ctx:
            ctx.prec = 40
            num = Decimal(f"{ip}.{fp}") * scale
            r = int(num.quantize(Decimal(1), rounding=ROUND_HALF_UP))
        return -r if neg else r
    except (InvalidOperation, ValueError):
        return None


def _coerce_value(v, parsed: dict):
    """自定义字段值按解析后的声明类型强制转换；无法解析 → None（该格置空、行保留）。

    text 原样；varchar(n) 截断到 n（不置空不计数）；int/bigint 先 int()（整数字面），不中走
    _loose_int 宽松清洗（量词剥离 / 千分位 / ¥ / 万·亿·千换算），裸小数（无单位无倍数）仍置空；
    float/double 用 float() 宽松转（带杂字置空）；decimal(p,s) 转 Decimal 并按 scale 四舍五入
    （超过精度位数 → 溢出 → None）；date/datetime 先 strict ISO（`YYYY-MM-DD`/`YYYY-MM-DD HH:MM[:SS]`），
    不中再走 _loose_parse 宽松兜底（中文年月日 / 分隔符 / 单数字月日 / 中文时分），仍无法识别 → None。
    """
    if v is None:
        return None
    kind = parsed.get("kind")
    if kind == "varchar":
        n = int(parsed.get("length") or 255)
        s = str(v)
        return s if len(s) <= n else s[:n]
    if kind in ("int", "bigint"):
        if isinstance(v, bool):
            return int(v)
        if isinstance(v, int):
            return v
        if isinstance(v, float):
            return int(v) if v.is_integer() else None
        try:
            return int(v)
        except (TypeError, ValueError):
            return _loose_int(v)  # "32人"/"3,200"/"3.2万"/"¥1,299元" 宽松清洗；仍不行 → None
    if kind in ("float", "double"):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    if kind == "decimal":
        try:
            from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext

            p = int(parsed.get("precision") or 10)
            s = int(parsed.get("scale") or 0)
            with localcontext() as ctx:
                ctx.prec = max(1, p)  # 整数位超 p-s 时 quantize 触发 InvalidOperation → 置空
                d = Decimal(str(v)).quantize(Decimal(1).scaleb(-s), rounding=ROUND_HALF_UP)
            return d
        except (ValueError, InvalidOperation, ArithmeticError):
            return None
    if kind == "date":
        from datetime import date as _date

        s = str(v).strip()
        try:
            return _date.fromisoformat(s)
        except ValueError:
            pass
        try:
            return datetime.fromisoformat(s).date()  # "2026-09-06 10:00:00" 取日期
        except ValueError:
            pass
        r = _loose_parse(s)  # "2026年9月6日" / "2026-9-6 10:30" → 取日期
        return r.date() if isinstance(r, datetime) else None
    if kind == "datetime":
        from datetime import date as _date

        s = str(v).strip()
        if not s:
            return None
        try:
            return datetime.fromisoformat(s)
        except ValueError:
            pass
        try:
            return datetime.combine(_date.fromisoformat(s), datetime.min.time())
        except ValueError:
            pass
        r = _loose_parse(s)  # "2026年9月6日 10:30" / "2026-9-6 10时30分" → datetime
        return r if isinstance(r, datetime) else None
    return v  # text / 未识别


def _coerce_rows(rows: list[dict], coltypes: dict | None) -> tuple[list[dict], int]:
    """对声明类型列做值强转的浅拷贝行集 + 置空计数。不改原 rows（快照留存原始文本值）。

    计数仅统计「原非空却被置空」的格——非法值提示口径（varchar 截断不算）；值本身为空本来就不落，不算。
    """
    from .source_store import parse_coltype

    coltypes = coltypes or {}
    parsed_cols = {k: parse_coltype(spec) for k, spec in coltypes.items() if spec}
    dropped = 0
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        nr = dict(row)
        for k, parsed in parsed_cols.items():
            if parsed is None or parsed.get("kind") == "text" or k not in nr:
                continue
            if nr[k] in (None, ""):
                continue
            coerced = _coerce_value(nr[k], parsed)
            if coerced is None:
                dropped += 1
            nr[k] = coerced
        out.append(nr)
    return out, dropped


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _output_mode(source: dict) -> tuple[str, str]:
    """读源 output 的产出去向：返回 (mode, file_format)。缺省/非法一律回退 db / csv。"""
    output = source.get("output") if isinstance(source.get("output"), dict) else {}
    mode = (output.get("mode") or "db").strip().lower()
    if mode not in _OUTPUT_MODES:
        mode = "db"
    fmt = (output.get("file_format") or "csv").strip().lower()
    if fmt not in _OUTPUT_FILE_FORMATS:
        fmt = "csv"
    return mode, fmt


def _site_index(tenant_id: str) -> list[tuple]:
    """站点台账 → [(授权域名, 站点名, 主域名)]，供按行 URL 主机名归属（整批读一次，非每行一次）。

    读失败 → 空索引（本批 site_* 整体留空）：来源列是锦上添花，绝不让台账异常拖垮落库本身
    （与 access._apply_ledger_rules 同款降级口径）。主域名取授权范围首位——security.
    site_authorized_domains 保证主域名恒在首位，与行命中的具体子域无关（行落在
    news.zj.gov.cn，归属仍是站点 gat.zj.gov.cn，便于按站 group by）。
    """
    from .data_source_store import get_data_source_store
    from .security import site_authorized_domains

    try:
        sites = get_data_source_store().list(tenant_id)
    except Exception as exc:  # noqa: BLE001 台账读失败只降级留空
        logger.warning("[crawl] 落库来源列读站点台账失败（本批 site_* 留空）: tenant=%s err=%s",
                       tenant_id, exc)
        return []
    out: list[tuple] = []
    for ds in sites or []:
        domains = site_authorized_domains(ds)
        if domains:
            out.append((domains, (ds.get("name") or "").strip(), domains[0]))
    return out


def _attribute_site(url: str, sites: list[tuple] | None) -> tuple[str, str]:
    """行 URL → (站点名, 主域名)：按**该行主机名**命中站点台账；未命中一律 ("", "")。

    必须按行算、不能取源上的 data_source_id：跨站装配源 data_source_id 为空却抓多站，
    源级取法会把最需要区分的那批整批留空；按行算才能同时覆盖已归属源与装配源。
    未命中 = 新建源未关联站点 / 命中 URL 不属于任何已登记站（装配源跨到未建站的域）/ 站点已删
    —— 与「没有对应值则字段为空」口径一致。
    """
    if not sites or not url:
        return "", ""
    from .security import extract_host, match_site_domain

    host = extract_host(url)
    if not host:
        return "", ""
    picked, picked_len = ("", ""), -1
    for domains, name, main in sites:
        hit = match_site_domain(host, domains)
        if hit and len(hit) > picked_len:  # 跨站取最具体命中（同站内取长在 match_site_domain 内已定）
            picked, picked_len = (name, main), len(hit)
    return picked


def _build_rows(items: list[dict], task_id: str, sites: list[tuple] | None = None) -> list[dict]:
    """run_crawl items → 落库行。`_` 前缀内部键仅作快照展示，snapshot_columns 跳过不建列。

    来源列 site_name / site_domain：按每行 URL 主机名对站点台账现算（sites 由 _site_index
    预建，整批一次），未命中留空——见 _attribute_site 为何不用源级 data_source_id。
    两列都不带 `_` 前缀 ⟹ 与 url/title 一样物化为落库列、进快照、进导出（存量落库表由
    add_missing_columns 自动补列，老行留空、不回填）。

    自定义字段在 item 上平铺为 `{字段名: 值}`（engine 已剔保留名）→ 一并带进行，
    snapshot_columns 对全行集做行键并集，命中即自动建列，落库端不再丢字段。
    """
    rows = []
    for it in items or []:
        url = it.get("_url", "")
        site_name, site_domain = _attribute_site(url, sites)
        row = {
            "source_ref": it.get("ref", ""),
            "url": url,
            "site_name": site_name,
            "site_domain": site_domain,
            "title": it.get("_title", ""),
            "content": it.get("content", ""),
            "task_id": task_id,
            "created_at": _now_iso(),
            "_crawled_at": it.get("_crawled_at", ""),
        }
        # 自定义字段：非结构性键原样带上（双保险剔保留名 / `_` 前缀内部键）
        for k, v in (it or {}).items():
            if k in _ROW_RESERVED or k.startswith("_"):
                continue
            row[k] = v
        # 附件原件引用 → 可见列「附件文件」（值 = 定位符，不是包内路径）。**必须显式提升**：
        # `_attach` 带 `_` 前缀，上面那个循环**刻意跳过**它，不提升就等于附件信息全丢。
        # 提升放在循环**之后** —— 防用户自定义字段同名把列覆盖掉（引擎侧已进保留名，双保险）。
        att = it.get("_attach")
        if isinstance(att, list) and att:
            from .export import ATTACH_COL  # lazy：避免 persist 模块级依赖 export
            row[ATTACH_COL] = "; ".join(
                str(a.get("path")) for a in att if isinstance(a, dict) and a.get("path"))
        rows.append(row)
    return rows


def write_rows_to_table(engine, target_table: str, rows: list[dict], strategy: str = "skip",
                        emit=None, coltypes: dict | None = None,
                        stats: dict | None = None) -> int:
    """同步写行到业务表：建表/补列 + 按 conflict_strategy 幂等 upsert。返回实际写入行数。

    persist 落库路径与跑后「推送落库」共用同一份写逻辑，杜绝两份建表/写行实现漂移。
    - target_table 须为安全表名（调用方已 safe_table_name）；
    - strategy 白名单外回退 skip；rows 空 → 0（不建表不写）；
    - emit 可选日志回调 (level, msg)；
    - coltypes {列名: 规范串}（如 "varchar(100)"/"decimal(10,2)"/"int"）= 自定义字段声明类型：
      决定建表/补列的 DDL 类型，写入前对声明列做值强转（varchar 超长截断；其余非法置空、行保留、
      置空格数 emit 一次 WARN）；缺省/无法解析 → 全 text 兜底。
      强转作用于浅拷贝，不改原 rows —— 快照留存原始文本值。
    - `stats`：可选**出参**（就地累加 `inserted / updated / skipped`），可跨多次调用复用。
      🔴 **返回值 ≠ 新增数**：`append` 每行都算、`overwrite` 命中已有行走 UPDATE 也算 ⇒
      拿它当"这一趟新增了几条"会让高频全量源**每趟都触发下游提取**。
      联动触发只认 `stats["inserted"]`。
    """
    import sqlalchemy as sa

    from .source_store import parse_coltype
    from .versioning import add_missing_columns, build_typed_table, snapshot_columns

    _emit = emit or (lambda lv, msg: None)
    # 出参先补零键：空产出也返回 0 行，但调用方不该面对"键不存在"与"值是 0"两种形态。
    counters = stats if stats is not None else {}
    for _k in ("inserted", "updated", "skipped"):
        counters.setdefault(_k, 0)
    if not rows:
        return 0
    if (strategy or "").strip().lower() not in _OUTPUT_STRATEGIES:
        strategy = "skip"
    cols = snapshot_columns(rows)  # 跳过 `_` 前缀内部键与 id
    # 仅保留能通过白名单文法的声明（无法解析 → 该列按 text 建/写，与全缺省同口径）
    coltypes = {k: v for k, v in (coltypes or {}).items()
                if k in cols and isinstance(v, str) and parse_coltype(v) is not None}
    inspector = sa.inspect(engine)
    with engine.connect() as conn:
        if target_table not in inspector.get_table_names():
            build_typed_table(target_table, cols, coltypes).create(engine)
            _emit("INFO", f"落库建表: {target_table} ({len(cols)} 列)")
        else:
            missing = add_missing_columns(conn, inspector, target_table, cols, coltypes)
            if missing:
                _emit("INFO", f"落库补列: {target_table} +{','.join(missing)}")

        table = sa.Table(target_table, sa.MetaData(), autoload_with=engine)
        typed_rows, dropped = _coerce_rows(rows, coltypes)
        if dropped:
            _emit("WARN", f"{dropped} 个自定义字段值不符合声明类型已置空（行保留）")
        saved = 0
        for row in typed_rows:
            data = {k: v for k, v in row.items() if k in cols}
            ref = row.get("source_ref", "")
            if strategy == "append":
                conn.execute(table.insert().values(**data))
                saved += 1
                counters["inserted"] += 1
                continue
            existing_row = conn.execute(
                table.select().where(table.c.source_ref == ref)
            ).first()
            if existing_row:
                if strategy == "overwrite":
                    conn.execute(table.update().where(table.c.id == existing_row.id).values(**data))
                    saved += 1
                    counters["updated"] += 1
                else:
                    # skip：已存在则跳过（幂等，重复运行不产生重复行）
                    counters["skipped"] += 1
            else:
                conn.execute(table.insert().values(**data))
                saved += 1
                counters["inserted"] += 1
        conn.commit()
    return saved


def resolve_output_datasource_id(tenant_id: str, output: dict, *,
                                 create: bool = False) -> str | None:
    """把 `output.datasource_id` 解析成**平台数据源 id**（单点规则，读写删三处共用）。

    - 空 / 自定义连接（`output.conn` 外部 sink，只写不查）→ None（= 空间默认库 / 不归属数据源）
    - `GENERATED_SENTINEL` → 该空间的「生成数据专用库」数据源 id（每空间一个）
    - 其他 → 原值

    🔴 `create` 只有**写路径**能传 True：
       - 读路径传 True ⇒ 生成库被删后会被"空库重建"，读出来 0 行且**不报错**；
       - 删路径传 True ⇒ 把「生成库已不存在」这个事实掩盖掉。
    """
    if _inline_db_url(output.get("conn")) is not None:
        return None
    raw = (output.get("datasource_id") or "").strip()
    if not raw:
        return None
    if raw == GENERATED_SENTINEL:
        from ..utils.generated_data import generated_datasource_id

        ds_id = generated_datasource_id(tenant_id, create=create)
        if not ds_id:
            raise ValueError(
                "生成数据专用库尚未创建或已被删除；请重新选择「生成数据专用库」后再运行")
        return ds_id
    return raw


def _resolve_write_engine(tenant_id: str, output: dict, datasource_id: str | None):
    """db 模式写引擎二选一：output.conn 命中白名单 → 内联直写外部库（外部交付 sink，只写不查）；
    否则走平台数据源 get_connector（空 datasource_id = 空间默认库，原行为）。

    ⚠️ `datasource_id` 必须是**已解析**的真实 id（哨兵先过
       `resolve_output_datasource_id`）；本函数不认识 `__generated__`。

    返回 (engine, is_inline)。lazy import 防环（与既有 get_connector 内联 import 同风格）。
    """
    url = _inline_db_url(output.get("conn"))
    if url is not None:
        from ..db.connector import DatabaseConnector
        return DatabaseConnector(database_url=url).engine, True
    from ..db.tenant_connector import get_connector
    return get_connector(tenant_id, datasource_id).engine, False


async def persist_crawl_results(tenant_id: str, source: dict, items: list[dict],
                                *, task_id: str) -> dict:
    """按产出去向 mode 处理 run_crawl 的 items：
    - db    = 现状不变：落业务库（目标表/数据源从 output 解析，空则空间默认库+按源自动建表）
              + 一条具体投放快照（target_table 有值）；空产出仍回填目标表名（兼容旧行为）；
    - none/file = 完全不碰 connector/业务库，产出行留存 meta 快照（target_table="", datasource_id=""）；
      file 额外把产出行写落盘文件（csv/xlsx，artifacts.py 原子写，TTL 30 天调度清理）。

    返回 result.target_table 空串 → finish_run 回填后 run 行「未落库」，UI 落库表列显 —；
    跑后可经 deliver/db 推送落库 / export（?format）从留存快照导出。

    produced/质量/漂移在落库前计算（runner._execute_run），本函数只决定「去向」，不影响抓取成败。
    任一步失败降级 WARN 不冒泡（抓取本身已成功，投放失败不应使任务报错悬挂）。
    """
    from .versioning import record_snapshot, safe_table_name, suggest_table_name

    output = source.get("output") if isinstance(source.get("output"), dict) else {}
    mode, file_format = _output_mode(source)
    sid = source.get("id") or ""
    # 尊重 level：表名回退/快照失败这类 msg 写着 WARN，就别用 INFO 打出去
    # （否则运维按级别筛日志时整条警告都不出现）。
    def emit(level: str, msg: str) -> None:
        log = logger.warning if str(level).upper() == "WARN" else logger.info
        log("[crawl][%s] %s", sid, msg)
    # 来源列（site_name/site_domain）：站点台账整批读一次，按每行 URL 主机名归属，未命中留空。
    # 读失败/无站点 → 空索引，两列整体留空，不影响落库主体（见 _site_index 降级口径）。
    rows = _build_rows(items, task_id, _site_index(tenant_id))
    # content_crypt（v0.41，每源开关默认关）：正文长文本落库前 zlib 压缩 + AES-256-GCM 加密。
    # 只在此变换一次 → db 分支的业务表 + 版本快照同吃 storage_rows（两 sink 都不改入参）；
    # 明文 rows 仍供 file 分支渲染文件产物（下载品明文）。restore/deliver/as-of 从快照读行
    # 已是存储形态，按不透明拷贝、不再过本函数（防双重加密）。
    storage_rows = rows
    if bool(source.get("content_crypt")) and rows:
        cols = _crypt_columns_for(source)
        if cols:
            from .content_crypt import transform_rows_for_storage  # lazy：冷门路径，防加重 persist import

            storage_rows = transform_rows_for_storage(rows, cols)
    result = {
        "saved": 0,
        "rows": len(rows),
        "target_table": "",
        "datasource_id": "",
        "snapshot_id": None,
        "file_format": file_format if mode == "file" else "",
        "error": "",
    }

    # ── db：落业务库（原行为） ──
    if mode == "db":
        # 空表名 = 自动命名 `crawl_<源ID后6位>`（与建源时 `_new_source` 同一口径）。
        # 🔴 按源 ID 现算 ⇒ 同源恒同名；⛔ 别回落到源 id 本身（那是旧口径，会多出一套表名）。
        target_table = (output.get("target_table") or "").strip() or suggest_table_name(source_id=sid)
        raw_datasource_id = (output.get("datasource_id") or "").strip()
        strategy = (output.get("conflict_strategy") or "skip").strip().lower()
        # 表名白名单：非法标识符（注入字符/带点 schema）回退安全默认，防 ALTER 裸拼注入面
        target_table = safe_table_name(target_table, fallback=sid or "crawl_landing", emit=emit)
        result["target_table"] = target_table
        # 自定义连接（外部库）不归属数据源：即使空产出/写失败，run 行也不该回填陈旧 datasource_id
        is_inline_sink = _inline_db_url(output.get("conn")) is not None
        datasource_id = None if is_inline_sink else (raw_datasource_id or None)
        if not is_inline_sink and raw_datasource_id == GENERATED_SENTINEL:
            # 「生成数据专用库」首次使用在这里建库 + 注册数据源（显式选择才走，⛔ 不改存量源默认）。
            # 空产出不建库（跑一趟 0 行就建一个空库没意义）；失败必须中止落库，
            # ⛔ 绝不回落空间默认库 —— 那正是要隔离掉的库。
            if not rows:
                datasource_id = None
            else:
                try:
                    from ..utils.generated_data import ensure_generated_datasource
                    item = ensure_generated_datasource(tenant_id, emit=emit)
                    datasource_id = item["id"] if item else None
                    if datasource_id is None:
                        raise RuntimeError("空间不存在，无法创建生成数据专用库")
                except Exception as e:  # noqa: BLE001 建库失败落成 run 错误并中止（不重抛）
                    result["error"] = f"生成数据专用库创建失败: {type(e).__name__}: {e}"
                    emit("WARN", result["error"])
                    return result
        result["datasource_id"] = (datasource_id or "") if not is_inline_sink else ""
        if not rows:
            return result  # 空产出：回填了目标表名但不建表不写（兼容旧行为）
        try:
            # 写引擎二选一：output.conn（自定义连接，外部交付库）命中白名单 → 内联直写；
            # 否则平台数据源（空 datasource_id = 空间默认库）。外部 sink 只写不查：不归属数据源、
            # 不接 NL2SQL 可查性接线，快照也记空 datasource_id。
            engine, is_inline = _resolve_write_engine(tenant_id, output, datasource_id)
            # 自定义字段声明类型随源 parse.fields 下发：决定建表/补列 DDL 与写入值强转
            # 分桶计数（inserted/updated/skipped）**出参**：`saved` 把 UPDATE 也算进去，
            # 下游联动的触发判据只认 inserted（见 write_rows_to_table 的 docstring）。
            write_stats: dict = {}
            saved = write_rows_to_table(engine, target_table, storage_rows, strategy, emit=emit,
                                        coltypes=_field_types_from(source), stats=write_stats)
            result["saved"] = saved
            result["write_stats"] = write_stats

            # 版本快照（meta 库，本次实际写入的行 + 脱敏源配置；失败仅 WARN）
            try:
                result["snapshot_id"] = record_snapshot(
                    tenant_id, sid, source.get("name", ""),
                    target_table, "" if is_inline else (datasource_id or ""), task_id, storage_rows,
                    config=source,
                )
            except Exception as e:
                emit("WARN", f"版本快照失败: {e}")

            # 任务级血缘（批 1-2）：**落库成功之后**才记，外部 sink（只写不查）不记。
            # 🔴 safe_record_edge 永不抛 ⇒ 血缘坏了也不许让抓取失败；失败已计数。
            if not is_inline:
                try:
                    from ..admin.lineage import (
                        crawl_ref, datasource_asset_ref, safe_record_edge,
                    )

                    safe_record_edge(
                        tenant_id, "crawl_landing",
                        crawl_ref(sid),
                        datasource_asset_ref(tenant_id, datasource_id or "", target_table),
                        task_id=sid, run_id=str(task_id), stage="crawl_landing",
                    )
                except Exception as e:  # noqa: BLE001 导入/拼 ref 失败同样不许阻断落库
                    from ..admin.lineage import count_fail
                    count_fail("crawl_landing")
                    logger.debug("[crawl][%s] 血缘记账失败: %s", sid, e)

            # 「总表」视图刷新：视图的列卡在**建视图那一刻**（`c.*` 也会展开），本趟新增的
            # 自定义字段不刷新就看不到。结果表还没跑过时 refresh 自己会跳过。
            # 失败只 debug：视图是查询便利层，⛔ 不能让爬虫落库为它报错。
            if not is_inline:
                try:
                    from ..extraction.landing_view import refresh_landing_view
                    refresh_landing_view(engine, landing_table=target_table,
                                         result_table=f"{target_table}_ext")
                except Exception as e:  # noqa: BLE001
                    logger.debug("[crawl][%s] 总表视图刷新失败: %s", sid, e)

            # ── 下游联动（爬虫 → 提取）──────────────────────────────────────
            # 顺序**不能倒**：必须落在"落库 + 快照"之后，事件才是"数据已经可读"的事实回执。
            # 外部 sink（自定义连接直写）跳过：只写不查，平台不把它当可消费的落地表。
            if not is_inline:
                try:
                    from .handoff import enqueue_handoffs
                    _n = enqueue_handoffs(
                        tenant_id=tenant_id, source=source, run_id=str(task_id),
                        snapshot_id=result.get("snapshot_id"),
                        target_table=target_table, datasource_id=datasource_id or "",
                        write_stats=write_stats,
                    )
                    if _n:
                        emit("INFO", f"下游联动: 投递 {_n} 个提取任务")
                except Exception as e:  # 投递失败绝不能让抓取失败
                    emit("WARN", f"下游联动投递失败（不影响抓取）: {type(e).__name__}: {e}")

            # NL2SQL 可查性接线（爬虫→抽取引擎闭环联动）：由 crawl_extraction_link 有效值控制
            # （env 默认 + meta 库持久化覆盖），默认关=爬虫板块独立自洽，落库仅写目标库；
            # 开启后无效数据源回退默认库 + 默认库自动注册为数据源 + ensure_schema_indexed。
            # 自定义连接直写的外部 sink 跳过整段（只写不查）。
            if is_inline:
                emit("INFO", f"落库完成（自定义连接直写，只写不查）: table={target_table} saved={saved}/{len(rows)} strategy={strategy}")
            elif effective_extraction_link():
                from ..extraction.engine_persist import _ensure_crawl_landing_queryable
                await _ensure_crawl_landing_queryable(tenant_id, datasource_id, target_table, emit)
                emit("INFO", f"落库完成（闭环联动）: table={target_table} saved={saved}/{len(rows)} strategy={strategy}")
            else:
                emit("INFO", f"落库完成（独立模式，联动关闭）: table={target_table} saved={saved}/{len(rows)} strategy={strategy}")
        except Exception as e:
            logger.warning("[crawl][%s] 落库失败（不影响抓取）: %s: %s", sid, type(e).__name__, str(e)[:200])
            result["error"] = f"{type(e).__name__}: {e}"
        return result

    # ── none / file：不碰业务库，只留存快照 ──
    if not rows:
        return result  # 空产出：无留存可记，run 行保持未落库
    try:
        if mode == "file":
            from .artifacts import attachment_resolver, write_artifact_bytes
            from .export import build_rows_export
            try:
                day = datetime.now().strftime("%Y%m%d")
                # 超长正文（>32767）或**含附件原件**时，表格装不下/要随行交付 → 产物自动改出 zip
                # （表格 + content/*.txt + attachments/*），扩展名随渲染结果走，文件名仍
                # {run_id}_{day}.{ext}，故与 zip 判定保持一致（resolve_run_artifact/delivery 已回退 zip）。
                data, ext = build_rows_export(
                    rows, file_format, attach_resolver=attachment_resolver(tenant_id))
                write_artifact_bytes(tenant_id, int(task_id), ext, day, data)
                emit("INFO", f"文件输出完成: {ext}, rows={len(rows)}")
            except Exception as e:
                logger.warning("[crawl][%s] 文件输出失败（留存快照兜底）: %s: %s", sid, type(e).__name__, str(e)[:200])
                result["error"] = f"{type(e).__name__}: {e}"
        # 留存快照（空 target_table = 未落库，供跑后推送/导出/as-of 数据源）
        try:
            result["snapshot_id"] = record_snapshot(
                tenant_id, sid, source.get("name", ""), "", "", task_id, storage_rows,
                config=source,
            )
        except Exception as e:
            emit("WARN", f"版本快照失败: {e}")
        emit("INFO", f"运行完成（{mode} 模式，未落业务库）: rows={len(rows)}"
                     + (f", artifact={file_format}" if mode == "file" else ""))
    except Exception as e:
        logger.warning("[crawl][%s] %s 模式投放失败（不影响抓取）: %s: %s", sid, mode, type(e).__name__, str(e)[:200])
        result["error"] = f"{type(e).__name__}: {e}"
    return result


def drop_source_target_table(tenant_id: str, source: dict) -> dict:
    """删源联动 DROP 落库目标表（B5-A③，crawl_drop_table_on_source_delete=1 时由删除端点调用）。

    只对产出去向 mode==db 的源动作——none/file 模式不产生业务表（留存 meta 快照 / 落盘文件），
    删源不该碰任何库表。目标表名与写引擎解析和落库路径**完全同源**（_output_mode →
    output target_table / `crawl_<源ID后6位>` → safe_table_name；_resolve_write_engine），
    保证 DROP 的正是该源实际写入的那张表。

    误删护栏（DROP 不可逆，本函数宁可跳过不误删）：
    - 目标表不在该引擎 → 空操作返回 table_not_exists（未落库过 / 已手动删，不报错）；
    - 显式 datasource_id 的平台数据源已被删 → 跳过（datasource_gone）——get_connector 对无效
      ds 会**回退默认库**，默认库同名表可能属另一空间数据，drop 即误删；
    - 引擎解析 / 表检查 / DROP 任一失败仅记录并返回 reason，不冒泡（删除端点主责是删源）。

    注意：多个源共享同一 target_table 时，删其一即清共享表——该行为是全局开关显式开启的
    破坏性选项，调用方（超管/编辑）须知情。返回 {"dropped", "table", "reason"}。
    """
    from .versioning import safe_table_name, suggest_table_name

    output = source.get("output") if isinstance(source.get("output"), dict) else {}
    mode, _fmt = _output_mode(source)
    if mode != "db":
        return {"dropped": False, "table": "", "reason": "mode_not_db"}
    sid = source.get("id") or ""
    # 与落库写路径同一口径：空表名 → `crawl_<源ID后6位>`（⛔ 不是源 id）
    target_table = (output.get("target_table") or "").strip() or suggest_table_name(source_id=sid)
    target_table = safe_table_name(target_table, fallback=sid or "crawl_landing")
    datasource_id = (output.get("datasource_id") or "").strip() or None
    if datasource_id == GENERATED_SENTINEL:
        # 生成库已删/绑定已清 → 不回退默认库 DROP（读路径同理，⛔ 不重建）
        from ..utils.generated_data import generated_datasource_id
        datasource_id = generated_datasource_id(tenant_id)
        if not datasource_id:
            return {"dropped": False, "table": target_table, "reason": "generated_db_gone"}

    # 显式平台数据源已被删 → 不回退默认库 drop（同名表可能属其他数据）
    if datasource_id and _inline_db_url(output.get("conn")) is None:
        try:
            from ..utils.datasource_store import get_datasource_store
            if get_datasource_store().get(tenant_id, datasource_id) is None:
                return {"dropped": False, "table": target_table, "reason": "datasource_gone"}
        except Exception as e:  # noqa: BLE001 读失败按「无法确证目标」跳过 drop
            logger.warning("[crawl][%s] 删源联动校验数据源存在失败（跳过 DROP）: %s", sid, e)
            return {"dropped": False, "table": target_table, "reason": "datasource_check_failed"}

    import sqlalchemy as sa

    try:
        engine, _is_inline = _resolve_write_engine(tenant_id, output, datasource_id)
    except Exception as e:  # noqa: BLE001
        logger.warning("[crawl][%s] 删源联动解析写引擎失败（跳过 DROP）: %s", sid, e)
        return {"dropped": False, "table": target_table, "reason": "resolve_engine_failed"}
    try:
        exists = target_table in sa.inspect(engine).get_table_names()
    except Exception as e:  # noqa: BLE001
        logger.warning("[crawl][%s] 删源联动检查目标表失败（跳过 DROP）: %s", sid, e)
        return {"dropped": False, "table": target_table, "reason": "inspect_failed"}
    if not exists:
        return {"dropped": False, "table": target_table, "reason": "table_not_exists"}
    try:
        with engine.begin() as conn:
            conn.execute(sa.text(f"DROP TABLE IF EXISTS {target_table}"))
        logger.info("[crawl][%s] 删源联动 DROP 落库表: table=%s ds=%s",
                    sid, target_table, datasource_id or "(default)")
        return {"dropped": True, "table": target_table, "reason": ""}
    except Exception as e:  # noqa: BLE001 单表 DROP 失败不阻断删源
        logger.warning("[crawl][%s] 删源联动 DROP 落库表失败: table=%s err=%s", sid, target_table, e)
        return {"dropped": False, "table": target_table, "reason": "drop_failed"}
