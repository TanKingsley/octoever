"""CrawlSource 采集源存储 —— 空间级采集源管理 + 两级审批状态机。

与 DatasourceStore 并列，采集源列表存于 meta 库 tenants.config["crawl_sources"]（JSON），
避免新增表 / 写 Alembic migration。多用户共享空间内全部采集源（同数据源语义）。

生命周期：draft → auto_check → pending_approval → approved / rejected
- 用户创建后为 draft，可编辑、可删除；
- submit() 置为 auto_check，由路由层跑完合规检查后调 finish_check()：
  通过 → pending_approval，未通过 → rejected（带 reject_reason + last_check 明细）；
- 超级管理员 approve() → approved（记 approved_by/at，落审计）；reject() → rejected（记原因）；
- approved 后可 enabled=True 参与采集；再次编辑需超管（防绕过审批）。

采集源 item 结构见 _new_source() 的默认模板。
"""

from __future__ import annotations

import copy
import logging
import re
import threading
import uuid
from datetime import datetime

from ..config import settings
from ..models.base import get_meta_session
from ..models.core import Tenant as TenantModel
from ..utils.tenant_config_store import TenantConfigStoreMixin, _config_locked
from .rate_default import rate_default  # 限速默认值唯一事实源（0=不限速，勿 or 吞 0）
from .security import bare_domain  # 域归一到可匹配形态（parse_rules.domains 与授权域同口径）
from .ua import DEFAULT_UA  # 默认 UA 唯一事实源（真实浏览器 UA）

logger = logging.getLogger(__name__)

_CONFIG_KEY = "crawl_sources"

# 状态常量
STATUS_DRAFT = "draft"
STATUS_AUTO_CHECK = "auto_check"
STATUS_PENDING_APPROVAL = "pending_approval"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"

# 可编辑状态：非 approved（已批准需超管改，防绕过审批）
_EDITABLE_STATUSES = (STATUS_DRAFT, STATUS_PENDING_APPROVAL, STATUS_REJECTED)

# 采集源类型
SOURCE_TYPES = ("list_page", "single_page", "sitemap", "api", "whole_site")

# 创建后允许直接编辑的顶层字段
# （fields/extract_config_id/to_rag 为历史遗留死键，引擎全链路不读，已删——见 P2-A6/C1。
# incremental 曾同为死键，v0.34 复用为持续增量真实开关；存量孤儿值已由迁移 c4d5e6f7a8b9 全量剔除）
# content_crypt（v0.41）= 正文压缩加密落库开关，纯配置性布尔，非敏感不触发重审批。
# parse_from_ledger（v0.54）= 无归属 list_page 源是否按种子域名自动接管站点台账解析。
#   仅「装配」（跨站拼装）源应为 true，由前端装配屏置位/回填脚本打标；手配源缺省 false
#   = 台账完全不参与（v0.49.1 的域名命中即接管语义已废除，见 crawl/access.py effective_source）。
_EDITABLE_KEYS = (
    "name", "type", "seeds", "allowed_domains", "data_source_id", "template_id", "respect_robots", "user_agent",
    "fetch", "parse", "parse_rules", "schedule", "output", "incremental", "content_crypt", "fetch_limit",
    "raw_retention_days", "enabled",
    "parse_from_ledger",
    "drift", "crawl", "alerts",
)

# 运行时内部字段（漂移检测/反爬暂停/内容质量等引擎写、用户不可编辑；经 update_runtime 持久化）
_RUNTIME_KEYS = ("drift_state", "anti_crawl", "quality_state")

# fetch 凭据子键：API 响应已对它们脱敏（空值回显，见 crawl/redact.py）。update 合并时若前端
# 把空值原样回传，须跳过赋值以保留存量——否则「脱敏 → 回填 → 保存」会把已存凭据整块抹掉。
# headers 也入列：仅含敏感头的源回显为空对象，按普通 merge 会把存量敏感头抹掉。
_CREDENTIAL_KEYS = ("cookies", "login", "proxy", "proxies", "headers")

# 站点权威传输键（B 轮上收：sds.access 全站唯一权威的子集）。crawl/access.py 反向 import 此常量，
# effective_source 用同一清单把站点档覆盖回运行源 → 剥离与覆盖共享单点事实源，杜绝两处字面量漂移。
# 注意 user_agent 是顶层键不在 fetch 内；render 虽非凭据但属传输/渲染策略一并上收。
# render_scope（渲染范围 all|list_only）与 render 同族，必须同在上收清单里 —— 站点档权威决定
# 「渲染开关」，却把"渲染到哪些页"留给源级各自为政，就会出现同一站点一部分源渲染一部分不渲染。
_TRANSPORT_KEYS = ("rate_per_min", "timeout", "retry", "proxy", "proxies", "render",
                   "render_scope", "legacy_tls")


def norm_render_scope(value) -> str:
    """渲染范围归一 → `"all"` | `"list_only"`。**只有显式 list_only 才非默认**。

    与 `as_bool` 同族（都在归一入口处做），source_store / data_source_store 共用：
    站点档与源级各写一份字面量必然漂移，而漂移的后果是"站点说只渲染列表页、源级却渲染详情"。
    """
    return "list_only" if str(value or "").strip().lower() == "list_only" else "all"


def as_bool(value, default: bool = False) -> bool:
    """宽松布尔归一 —— 别用裸 `bool(x)`：站点档案经 CSV 导入时传进来的是**字符串**，
    `bool("false")` 恒为 True（把「关」读成「开」）。布尔原样；字符串按 1/true/yes/on/是 判真
    （`"0"` / `"false"` / `"否"` / `""` → False）；None → default。source_store / data_source_store 共用。
    """
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on", "是")
    return bool(value)


def _strip_transport(fetch: dict) -> dict:
    """剥离站点权威传输键：已归属源的 fetch 只保留会话凭据子键（cookies/login/headers）。

    返回新 dict 不改入参。幂等（重复剥离无副作用）。绝不碰顶层 user_agent / respect_robots。
    已归属源写 transport 一律不落库（引擎对已归属源读站点档）；unlink 后 transport 落引擎默认
    （原值已随剥离不可恢复——站点是权威，见 docs/archive/crawl-b-access-consolidation-review.md R1/R5）。
    """
    base = dict(fetch or {})
    for k in _TRANSPORT_KEYS:
        base.pop(k, None)
    return base


def _empty_credential(v) -> bool:
    """凭据字段「空值 = 未改动」：空串 / 空对象 / 空列表 / None 均视为未改动。"""
    if v is None:
        return True
    if isinstance(v, str):
        return not v.strip()
    if isinstance(v, (list, tuple, dict)):
        return len(v) == 0
    return False


def _merge_fetch(base: dict, patch_fetch: dict) -> None:
    """fetch 子键合并（update 专用）：凭据空值保留存量；请求头逐键合并。

    - 凭据子键（cookies/login/proxy/proxies/headers）空值 = 未改动，跳过赋值，
      防「API 脱敏回显 → 前端原样回传」把已存凭据整块抹掉（A1 写侧闭环）；
    - headers 是嵌套 dict 且前端只回显非敏感子集 → 逐键合并，未回传的存量敏感头保留
      （整体替换会把仅含敏感头的源在例行保存时抹空）。
    """
    for kk, vv in patch_fetch.items():
        if vv is None:
            continue
        if kk in _CREDENTIAL_KEYS and _empty_credential(vv):
            continue  # 凭据空值 = 未改动，保留存量
        if kk == "headers" and isinstance(vv, dict):
            hbase = base.get("headers")
            if not isinstance(hbase, dict):
                hbase = {}
                base["headers"] = hbase
            for hk, hv in vv.items():
                if hv is not None:
                    hbase[hk] = str(hv).strip() if isinstance(hv, str) else hv
            continue
        base[kk] = str(vv).strip() if isinstance(vv, str) else vv


def _merge_output(base: dict, patch_output: dict) -> None:
    """output 顶层键 + conn 子配置合并（update 专用，对标 _merge_fetch）。

    - conn 子配置不能走通用浅合并（整体替换会把「API 脱敏回显 → 原样回传」的存量明文口令抹掉，
      也会让切换「平台/自定义」时残留的 conn 字段静默存回）；
    - conn.pass 空值（`_empty_credential`）= 未改动，保留存量（A1 写侧闭环同 fetch 凭据）；
    - patch.conn.db_type 不在白名单/为空 → 清空 base.conn（显式「无自定义连接」），
      防陈旧 conn 在 mode=db 时抢在 datasource_id 前按内联路由；
    - 🔴 `target_table` 空串 = **改回自动命名**（2026-10-22 用户反馈）：必须真落空，
      否则界面写着「留空则自动命名」却永远清不掉旧表名。落库/联动/DROP 都按
      `suggest_table_name` 现算（按源稳定，同源恒同名），不靠存量值。
    """
    for kk, vv in patch_output.items():
        if vv is None:
            continue
        if kk == "conn":
            if not isinstance(vv, dict):
                continue
            bconn = base.get("conn")
            if not isinstance(bconn, dict):
                bconn = {}
                base["conn"] = bconn
            if (vv.get("db_type") or "").strip().lower() not in _OUTPUT_CONN_TYPES:
                base["conn"] = {}  # 显式无自定义连接
                continue
            for fk, fv in vv.items():
                if fv is None:
                    continue
                if fk == "pass" and _empty_credential(fv):
                    continue  # 脱敏空值 = 未改动，保留存量
                bconn[fk] = str(fv).strip() if isinstance(fv, str) else fv
            continue
        base[kk] = str(vv).strip() if isinstance(vv, str) else vv


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _str_list(v) -> list[str]:
    if not isinstance(v, list):
        return []
    return [str(x).strip() for x in v if isinstance(x, str) and str(x).strip()]


def _int(v, default: int) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _fetch_limit_value(raw) -> int:
    """单轮抓取条数归一（create/update 落库前）：默认取配置默认、钳到配置上限。

    与 engine.resolve_fetch_limit 同源口径（默认=settings.crawl_fetch_limit_default、
    上限=settings.crawl_fetch_limit_ceiling，均配置文件/环境变量可改）；None/非法回退默认。
    """
    ceiling = max(1, int(settings.crawl_fetch_limit_ceiling or 0) or 2000)
    default = max(1, int(settings.crawl_fetch_limit_default or 0) or 2000)
    value = _int(raw, default)
    if value <= 0:  # 0/空 = 未设 → 回全局默认
        value = default
    return max(1, min(ceiling, value))


def _list_pages_value(raw) -> int:
    """list_page 单轮最多抓取列表页数归一（含种子页，整轮预算）。

    与 engine.resolve_list_pages 同源口径（默认=settings.crawl_list_pages_default、
    上限=settings.crawl_list_pages_ceiling，均配置文件/环境变量可改）；None/非法/≤0 回默认。
    """
    ceiling = max(1, int(settings.crawl_list_pages_ceiling or 0) or 200)
    default = max(1, int(settings.crawl_list_pages_default or 0) or 50)
    value = _int(raw, default)
    if value <= 0:  # 0/空 = 未设 → 回全局默认
        value = default
    return max(1, min(ceiling, value))


_ALERT_EVENT_TYPES = ("task_failed", "anticrawl_pause", "quality")


def _normalize_alert_rules(raw) -> list[dict]:
    """事件告警规则规范化：仅认白名单 event、每 event 去重留首条、enabled 布尔、channels 字符串列表。

    rules 空 / 非 list → []（= 回退旧 alerts.enabled/channels 语义，见 crawl/alerts_rules.py）。
    """
    if not isinstance(raw, list):
        return []
    seen: set[str] = set()
    out = []
    for row in raw:
        if not isinstance(row, dict):
            continue
        event = str(row.get("event") or "").strip()
        if event not in _ALERT_EVENT_TYPES or event in seen:
            continue
        seen.add(event)
        out.append({
            "id": (str(row.get("id") or f"alert_{event}").strip()[:64] or f"alert_{event}"),
            "event": event,
            "enabled": bool(row.get("enabled", False)),
            "channels": _str_list(row.get("channels")),
            # 受众闸门：'tenant' = 只发租户级渠道；'user' = 租户级 + 订阅该源的个人的渠道。
            # 🔴 漏掉这一行 = 用户存的受众被**静默丢弃**、保存后悄悄回落到 'user'（白名单是唯一闸门）。
            "audience": _audience(row.get("audience")),
        })
    return out


def _audience(value) -> str:
    """受众归一 —— 复用 alerts.store 的唯一实现，不在 crawl 侧重写一份。"""
    from ..alerts.store import normalize_audience
    return normalize_audience(value)


def _normalize_alerts(value) -> dict:
    """采集源事件告警规则规范化：enabled 布尔、channels 列表 + rules 事件规则表。

    enabled/channels 为存量统一开关（旧源回退用）；rules 非空时按事件各自独立判定
    （见 crawl/alerts_rules.py）。create 与 update 共用同一来源，避免两路径行为不一致。
    """
    alerts = value if isinstance(value, dict) else {}
    return {
        "enabled": bool(alerts.get("enabled", False)),
        "channels": _str_list(alerts.get("channels")),
        "audience": _audience(alerts.get("audience")),
        "rules": _normalize_alert_rules(alerts.get("rules")),
    }


def _normalize_drift(value) -> dict:
    """漂移告警配置规范化：enabled 布尔、threshold 钳制 0-100、consecutive 至少 1、channels 字符串列表。

    create 与 update 共用同一来源，避免两路径行为不一致。
    """
    drift = value if isinstance(value, dict) else {}
    return {
        "enabled": bool(drift.get("enabled", False)),
        "threshold": min(100, max(0, _int(drift.get("threshold"), 50))),
        "consecutive": max(1, _int(drift.get("consecutive"), 3)),
        "channels": _str_list(drift.get("channels")),
        "audience": _audience(drift.get("audience")),
    }


# 整站递归硬顶（引擎侧同源钳制，杜绝配置越界打爆站点/配额）
_WS_MAX_DEPTH_CEIL = 8
_WS_MAX_PAGES_CEIL = 2000


def _normalize_crawl(value) -> dict:
    """整站递归配置规范化：max_depth 1..8、max_pages 1..2000、min_content_len ≥1。

    create 与 update 共用同一来源，避免两路径行为不一致。
    """
    crawl = value if isinstance(value, dict) else {}
    return {
        "max_depth": min(_WS_MAX_DEPTH_CEIL, max(1, _int(crawl.get("max_depth"), 4))),
        "max_pages": min(_WS_MAX_PAGES_CEIL, max(1, _int(crawl.get("max_pages"), 500))),
        "min_content_len": max(1, _int(crawl.get("min_content_len"), 300)),
    }


# 落库冲突策略：skip=source_ref 已存在则跳过（幂等）/ overwrite=按 source_ref 覆盖 / append=全量追加
_OUTPUT_CONFLICT_STRATEGIES = ("skip", "overwrite", "append")

# 产出去向 mode：db=落库（原默认）/ none=不落库（留存 meta 快照，可跑后推送）/ file=写 csv/xlsx 文件
_OUTPUT_MODES = ("db", "none", "file")
_OUTPUT_FILE_FORMATS = ("csv", "xlsx")
# 自定义连接直写（外部交付库，只写不查）支持的 DB 类型；conn.db_type 落此白名单才按内联直写路由，
# 否则 output.conn 一律视为空（回平台数据源 datasource_id / 空间默认库原逻辑）。
_OUTPUT_CONN_TYPES = ("mysql", "postgresql", "sqlite")
# conn 各键：字符串。pass 为明文口令（API 脱敏 / 快照剥离，见 redact.py、versioning._sanitize_config）；
# 其余 host/port/user/db_name 供前端编辑回显。sqlite 只读 db_name（文件路径），compose 忽略其余。
_OUTPUT_CONN_KEYS = ("db_type", "host", "port", "user", "pass", "db_name")


def _normalize_output_conn(c) -> dict:
    """自定义连接规范化：db_type 不在白名单/空/非 dict → {}（=无自定义连接）；
    白名单内 → 6 字符串键 trim，db_type 落小写。仅做形态钳制，不做连通性校验（连接失败留运行时兜底）。"""
    if not isinstance(c, dict):
        return {}
    db_type = (c.get("db_type") or "").strip().lower()
    if db_type not in _OUTPUT_CONN_TYPES:
        return {}
    out = {k: str(c.get(k) or "").strip() for k in _OUTPUT_CONN_KEYS}
    out["db_type"] = db_type
    return out


def _normalize_output(value) -> dict:
    """落库输出配置规范化：datasource_id / target_table 字符串、conflict_strategy 白名单钳制、
    mode（db/none/file）缺省回退 db、file_format 仅 file 时有义（非 file 一律置空）。

    create 与 update 共用同一来源，避免两路径行为不一致。
    **兼容铁律**：mode 缺省/非法 ⇒ "db"——旧 API/存量源/存量测试零扰动；
    「新源默认不落库」由前端新建时显式发 mode:"none"，后端不改默认。
    """
    out = value if isinstance(value, dict) else {}
    strategy = (out.get("conflict_strategy") or "skip").strip().lower()
    mode = (out.get("mode") or "db").strip().lower()
    fmt = (out.get("file_format") or "").strip().lower()
    return {
        "datasource_id": (out.get("datasource_id") or "").strip(),
        "target_table": (out.get("target_table") or "").strip(),
        "conflict_strategy": strategy if strategy in _OUTPUT_CONFLICT_STRATEGIES else "skip",
        "mode": mode if mode in _OUTPUT_MODES else "db",
        "file_format": fmt if (mode == "file" and fmt in _OUTPUT_FILE_FORMATS) else "",
        "conn": _normalize_output_conn(out.get("conn")),  # 自定义连接直写（外部交付库），空 = 走 datasource_id
    }


# JS 渲染取帧稳定化（v0.37）：fetch.render_wait 源级钳制硬顶（整秒）。非 transport 键——
# 站点档只管 render 开关，等待秒数留源级自配（归属源 effective_source 不覆盖）。
# 缺失回退默认 15（与引擎 settings.crawl_render_wait_default 兜底一致，2026-09-03 v0.37.2 由 5 上调）；显式 0=关闭稳定化。
_RENDER_WAIT_MAX = 30


def _normalize_fetch(value) -> dict:
    """抓取配置规范化：数值字段 _int 非负钳制、字符串去空白、凭据保持 dict/list 结构。

    create 直接用；update 在 `_merge_fetch`（凭据空值保留）之后复用同一来源做钳制（B8）——
    防 PUT 把 rate_per_min/timeout/retry 写成垃圾/越界值打爆引擎限速与重试。
    """
    fetch = value if isinstance(value, dict) else {}
    return {
        "rate_per_min": max(0, _int(fetch.get("rate_per_min"), int(rate_default()))),  # 默认走 config 键（120）
        "timeout": max(1, _int(fetch.get("timeout"), 15)),
        "proxy": (fetch.get("proxy") or "").strip(),
        "retry": max(0, _int(fetch.get("retry"), 2)),
        "proxies": _str_list(fetch.get("proxies")),  # P2-② 反爬：代理池
        "cookies": fetch.get("cookies") if isinstance(fetch.get("cookies"), dict) else {},  # 静态 Cookie 注入
        "login": fetch.get("login") if isinstance(fetch.get("login"), dict) else {},  # 表单自动登录
        "render": (fetch.get("render") or "").strip(),  # 可选 JS 渲染后端（playwright，默认关）
        # 渲染范围（v0.60）：all（默认）= 列表页与详情页都渲染（存量源逐字节不变）；
        # list_only = 只渲染列表/栏目页，详情页回落静态。缺键/非法值一律落 all，零迁移。
        "render_scope": norm_render_scope(fetch.get("render_scope")),
        "render_wait": min(_RENDER_WAIT_MAX, max(0, _int(fetch.get("render_wait"), 15))),  # 渲染截帧等数据(秒,0=关)
        "headers": fetch.get("headers") if isinstance(fetch.get("headers"), dict) else {},  # 自定义请求头
        # 兼容老式 TLS 服务端（不支持 RFC 5746 重协商，如老 IIS）。默认 False=行为零变化。
        "legacy_tls": as_bool(fetch.get("legacy_tls")),
    }


# 自定义字段禁止使用的名字：与引擎核心键 / 落库列 / 幂等键撞名（_normalize_fields 剔除，
# engine._FIELDS_RESERVED 双保险）。字段以独立列落库，撞名会覆盖 url/content/title 等语义列。
_FIELD_RESERVED_NAMES = frozenset({
    "ref", "content", "url", "title", "source_ref", "task_id", "id", "index",
    "site_name", "site_domain",  # 落库来源列（persist 按行 URL 归属站点台账写入）
    "附件文件",  # 附件原件列（persist._build_rows 从 `_attach` 提升，见 export.ATTACH_COL）
    "_title", "_url", "_crawled_at", "created_at",
})
_FIELD_MAX = 24  # 自定义字段条数上限（防配置越界爆列/爆 payload）
# 自定义字段落库列类型（v0.42 放开为常用 SQL 类型，单一事实源）：
# 存储/下发形态 = 单键规范串（如 "varchar(100)" / "decimal(10,2)" / "int" / "text"），存 JSON 零迁移；
# 版本化解析见 parse_coltype/canon_coltype。类型只影响「新列的 DDL + 该列的值强转」，已有 TEXT 列不自动改型。
# 向后兼容：旧四 token text/int/float/datetime 都是新文法里的合法无参形式。
# 🆕 `longtext`（2026-10-22）：正文类字段超 64KB 时，未声明类型的列落 MySQL `TEXT` 会
# INSERT 抛错并被收成一条 WARN ⇒ **整行静默丢**。想存长正文必须能声明 `longtext`。
# ⛔ 不要用"截断正文"绕过：截断无人知道，比丢行更难查。
_FIELD_COLTYPE_KINDS = frozenset({
    "text", "longtext", "varchar", "int", "bigint", "float", "double", "decimal",
    "date", "datetime",
})
# 参数钳制范围（缺省值兜底）：越界一律按 [min,max] 钳，保证 DDL 安全。
_FIELD_COLTYPE_RANGES = {
    "varchar": {"length": (1, 1000, 255)},
    "decimal": {"precision": (1, 65, 10), "scale": (0, 30, 0)},
}
# 规范串文法：`kind` 或 `kind(p)` 或 `kind(p,s)`；只吃小写字母/数字/逗号，杜绝注入字符进 DDL。
_COLTYPE_RE = re.compile(r"^([a-z]+)(?:\((\d+)(?:,\s*(\d+))?\))?$")


def parse_coltype(spec) -> dict | None:
    """规范串 → {kind, length?/precision?/scale?}；越界钳制；无法解析 → None（消费方回退 text）。

    兼容 bare kind（varchar/decimal 无括号 → 无参，canon 时补默认）与带参两种给法；
    参数化类型只在 grammar 允许时带参，无参 kind 若误带括号（如 int(11)）视为非法 → None。
    """
    if not isinstance(spec, str):
        return None
    m = _COLTYPE_RE.fullmatch(spec.strip().lower())
    if not m:
        return None
    kind, a, b = m.group(1), m.group(2), m.group(3)
    if kind not in _FIELD_COLTYPE_KINDS:
        return None
    out: dict = {"kind": kind}
    if kind == "varchar":
        if a is not None:
            out["length"] = int(a)
    elif kind == "decimal":
        if a is not None:
            out["precision"] = int(a)
        if b is not None:
            out["scale"] = int(b)
    elif a is not None:
        return None  # 无参 kind 带括号 → 非法
    return out


def canon_coltype(parsed: dict | None) -> str:
    """解析结果 → 规范串（小写、参数钳制补默认）。非法/None → "text"。

    varchar 缺省长度 255（钳 1..1000）；decimal 缺省 (10,0)，精度 1..65、小数 0..30 且 ≤精度。
    归一后字符串即持久化形态，也是 DDL 的上屏底本（versioning 按 kind 映射 SA 类型/裸拼补列）。
    """
    if not isinstance(parsed, dict):
        return "text"
    kind = str(parsed.get("kind") or "").strip().lower()
    if kind not in _FIELD_COLTYPE_KINDS:
        return "text"
    if kind == "varchar":
        try:
            n = int(parsed.get("length")) if parsed.get("length") is not None else None
        except (TypeError, ValueError):
            n = None
        lo, hi, default = _FIELD_COLTYPE_RANGES["varchar"]["length"]
        n = default if n is None else max(lo, min(hi, n))
        return f"varchar({n})"
    if kind == "decimal":
        try:
            p = int(parsed.get("precision")) if parsed.get("precision") is not None else None
        except (TypeError, ValueError):
            p = None
        try:
            s = int(parsed.get("scale")) if parsed.get("scale") is not None else None
        except (TypeError, ValueError):
            s = None
        lo, hi, default = _FIELD_COLTYPE_RANGES["decimal"]["precision"]
        p = default if p is None else max(lo, min(hi, p))
        s_lo, s_hi, s_default = _FIELD_COLTYPE_RANGES["decimal"]["scale"]
        s = s_default if s is None else max(s_lo, min(s_hi, s))
        s = min(s, p)
        return f"decimal({p},{s})"
    return kind  # text/int/bigint/float/double/date/datetime 无参


def _field_type_of(f: dict) -> str:
    """把单条字段的 type（+ 可选 length/precision/scale 键）归一为规范串。

    type 兼容两种给法：完整规范串（"varchar(100)"）或 bare kind + 同条 length/precision/scale 数值键
    （front compose 走前者，防御后端裸灌时兜后者）。bare varchar/decimal 无参解析成功但缺参时，
    用同条数值键补参；其余无法解析/缺省一律回退 "text"。
    """
    typ = f.get("type")
    if isinstance(typ, str):
        parsed = parse_coltype(typ)
        if parsed is not None:
            # bare 参数化 kind（无括号）→ 缺的参从同条 length/precision/scale 数值键补
            if parsed["kind"] == "varchar" and "length" not in parsed and f.get("length") is not None:
                parsed["length"] = f.get("length")
            elif parsed["kind"] == "decimal":
                if "precision" not in parsed and f.get("precision") is not None:
                    parsed["precision"] = f.get("precision")
                if "scale" not in parsed and f.get("scale") is not None:
                    parsed["scale"] = f.get("scale")
            return canon_coltype(parsed)
    return "text"


def _normalize_fields(value):
    """自定义字段表规范化 → list[dict]{name, selector, type}。

    create 与 update 共用：每条去空白、name+selector 双非空才保留、名字去重（先到先得）、
    剔除保留列撞名（避免与 url/content/title 等内置语义列冲突）、条数上限 _FIELD_MAX、
    name/selector 截断。type 归一为规范串（_field_type_of，非法/缺省 text，参数钳制）。
    非法输入（非 list / 条目非 dict）一律丢弃。
    """
    if not isinstance(value, list):
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for f in value:
        if not isinstance(f, dict):
            continue
        name = str(f.get("name") or "").strip()[:40]
        selector = str(f.get("selector") or "").strip()[:300]
        if not name or not selector or name in seen or name in _FIELD_RESERVED_NAMES:
            continue
        typ = _field_type_of(f)
        seen.add(name)
        out.append({"name": name, "selector": selector, "type": typ})
        if len(out) >= _FIELD_MAX:
            break
    return out


# ---- 站点级解析默认（parse_default / parse_override）白名单 ----
# 台账层运行时解析键（v0.49.1+ 全量）= 结构性键 + 抓取行为键：
# - 结构性键（内容侧 content_selector/title_selector/fields + 列表侧 selector/pagination/data_path/
#   url_field/html_under_json）：站点同族页面几乎铁定统一，单站归属源空键自动继承、装配源按 URL 归属逐链应用；
# - 抓取行为键 max_pages/include_title/include_content（v0.50 起下沉）：之前顾虑「站级粒度一刀切会盖掉
#   单源对单栏的翻页/开关定制」——如今有**入口链接级 parse_override** 的单 URL 粒度兜底，台账层可安全承载，
#   单栏想特殊 = 配那条入口的覆盖。声明式语义：未声明键 = 不覆盖（源级照旧）；声明键对归属源无条件权威。
_SITE_PARSE_KEYS = (
    "content_selector", "title_selector", "fields",
    "selector", "pagination", "data_path", "url_field", "html_under_json",
    # attachment_selector（v0.63 附件正文）：详情页上指向附件 <a> 的选择器。**结构性** ——
    # 同栏目同构，站点层配一次即全归属源继承（河南「规范性文件」栏即此形态）。
    # 另外两个附件键是**行为**键，见下 _RUNTIME_ONLY_PARSE_KEYS。
    "attachment_selector",
    # link_url_regex / link_url_template（v0.85 列表页链接由 JS 生成）：条目链接的锚点没有可用
    # href（`javascript:toXxs('…')`）时，用一条正则从**锚点属性值**里取真 URL，再按模板拼出来。
    # **结构性**、与 data_path/url_field 同族 —— 都在回答「怎么从这个列表拿到条目 URL」，
    # 同栏目同构，站点层配一次即全归属源继承。合法性（编译/捕获组数/占位符/相对路径）由
    # link_url_lint + compliance._config_check 把关，**不在这里静默丢弃**。
    "link_url_regex", "link_url_template",
)
# 仅运行时台账层（parse_default / parse_override）可带的键；**不进跨站规则快照**（域名规则）。
#
# 两类成员，**不进快照的理由不同，别一律当成「行为键」**：
# - **抓取行为键** max_pages / include_title / include_content / attachment_mode /
#   attachment_min_chars：装配引擎对它们读 base parse（多站路径本就无效），进快照等于发出一条
#   看着生效、实则被忽略的规则；
# - **请求形态键** request_method / request_body（v0.67 直连 POST 列表接口）：语义上是**结构性**的
#   （它决定「怎么取这个列表」，与 selector/data_path 同族），只因**请求体可能带 token** 而刻意
#   不进快照 —— 快照会把 body 复制进同域每条装配源的配置，`routes._SENSITIVE_FIELDS` 覆盖不到
#   `parse_rules`，等于凭据复制且零脱敏。
#
# ⚠️ 三层继承的实际覆盖面（已核 access.effective_source）：**源级**恒可带；**已归属源**的站点
# `parse_default` 可以（那一支把 parse_default 逐键**直接并进 out["parse"]**，不走下面的剥键）；
# **入口链接 `parse_override`** 可以（发的是 URL 规则，只对域名规则剥键）。**只有装配源
# （parse_from_ledger）用不上** —— 它的站点规则走域名规则，被 `_normalize_parse_rules` /
# `_apply_ledger_rules` 剥掉。这与 max_pages/attachment_mode 今天的处境相同。
_RUNTIME_ONLY_PARSE_KEYS = ("max_pages", "include_title", "include_content",
                            "attachment_mode", "attachment_min_chars",
                            "request_method", "request_body")
_RUNTIME_PARSE_KEYS = _SITE_PARSE_KEYS + _RUNTIME_ONLY_PARSE_KEYS


def _max_pages_declared(raw) -> int | None:
    """台账层 max_pages 声明式归一：可解析为正整数（≥1）→ 钳到全局 ceiling；否则 None = 不声明。

    与源级 _list_pages_value 区别：源级 0/空回全局默认 50（源级 parse 恒带该键）；台账层声明式
    语义要求「空/非法 = 不落键（随源级）」，故非法直接 None 而非回默认。
    """
    if isinstance(raw, bool):
        return None
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    if value < 1:
        return None
    ceiling = max(1, int(settings.crawl_list_pages_ceiling or 0) or 200)
    return min(value, ceiling)


def _attachment_mode_value(raw) -> str:
    """附件取材模式归一：只认 `fallback` / `append` / `file_only`，其余（含缺键、垃圾串、None）→ `fallback`。

    非法值**不原样入库**：`attachment_mode` 会被引擎直接比较 `== "append"` / `== "file_only"`，
    存进来的垃圾串会让模式静默退化成 fallback —— 用户以为自己配了 append。归一在写侧收口，
    读侧才敢只看这几个字面量。
    """
    s = str(raw or "").strip().lower()
    return s if s in ("fallback", "append", "file_only") else "fallback"


ATTACHMENT_MIN_CHARS_DEFAULT = 200


def _attachment_min_chars_value(raw) -> int:
    """附件 fallback 阈值归一：**非负整数**（`0` = 合法值「正文多长都用附件」），负数/非法回 200。

    不得写 `x or 200` —— 那会把 0 吞成 200（同 `rate_per_min = 0` 的 0 家族坑；本项目已栽过多次）。
    """
    if isinstance(raw, bool):
        return ATTACHMENT_MIN_CHARS_DEFAULT
    try:
        v = int(str(raw).strip())
    except (TypeError, ValueError):
        return ATTACHMENT_MIN_CHARS_DEFAULT
    return v if v >= 0 else ATTACHMENT_MIN_CHARS_DEFAULT


def _request_method_value(raw, body=None) -> str:
    """列表接口请求方法归一（源级）：只认 `POST`，其余（缺键/`GET`/垃圾串/None）→ `GET`。

    与 `_attachment_mode_value` 同法在**写侧收口**：引擎只比较 `== "POST"`，存进来的垃圾串会
    静默退化成 GET（用户以为配了 POST，实际发的是 GET）。**大小写不敏感** —— 用户填 `post`
    是常态，按字面比会把声明悄悄丢掉。

    `body` 非空时才承认 POST（v0.67 收口）：`resolve_post_request` 要求两者成对，只存 method
    会让引擎判「未声明」→ 静默退回 GET。半个声明在这里就折叠成 `GET`（= 存储层的「没声明」），
    前端另有 `lpIssues` 提前红字拦下，两条路都不给「配了却不生效且不报错」留缝。
    """
    if str(raw or "").strip().upper() != "POST":
        return "GET"
    return "POST" if _request_body_value(body) else "GET"


def _request_body_value(raw) -> str:
    """列表接口请求体归一（源级）：只收**非空字符串**原样，其余 → `""`（= 无请求体）。

    刻意不 `str(v or "")`：那会把 dict/list 变成 Python repr（单引号、`True`/`None`）—— **不是
    合法 JSON**，POST 出去必被接口拒。前端送来的一律是文本域里的字符串；到这里还不是字符串，
    说明是接口直调或 CSV 导入，宁可当没声明，也不要把一段必然被拒的伪 JSON 发出去。
    """
    return raw if isinstance(raw, str) and raw.strip() else ""


def _normalize_site_parse(value) -> dict:
    """台账层解析规范化（parse_default 与 parse_override 共用）：空输入/全空 → {}。

    create 与 update 共用同一来源，避免两路径漂移。{} 语义 = 该层不参与解析覆盖（源级照旧），
    存量站点零影响。字符串键 trim；html_under_json 只收真布尔；fields 复用 _normalize_fields
    （列类型同源钳制）；max_pages 声明式正整数（_max_pages_declared）；include_title/include_content
    只收**真布尔**（True/False 都收，Absent 即不声明——与源级 `is not False` 缺省存 true 不同，
    台账层刻意不把"没点过"默认成 true 去强制盖源）。
    装配规则快照不走本函数的运行时键（_normalize_parse_rules 归一后再剥 _RUNTIME_ONLY_PARSE_KEYS）。
    """
    parse = value if isinstance(value, dict) else {}
    out: dict = {}
    for k in _RUNTIME_PARSE_KEYS:
        v = parse.get(k)
        if k == "fields":
            f = _normalize_fields(v)
            if f:
                out[k] = f
        elif k == "html_under_json":
            if v is True:
                out[k] = True
        elif k == "max_pages":
            p = _max_pages_declared(v)
            if p is not None:
                out[k] = p
        elif k in ("include_title", "include_content"):
            if isinstance(v, bool):
                out[k] = v
        elif k == "attachment_mode":
            # 声明式：只认三个字面量才算「本层声明」；缺键/垃圾值 = 不声明（随源级），
            # 不能落默认值 —— 落了就等于无条件盖掉归属源的模式
            m = str(v or "").strip().lower()
            if m in ("fallback", "append", "file_only"):
                out[k] = m
        elif k == "attachment_min_chars":
            # 同上：**必须是显式非负整数**才算声明（0 也合法），缺键/空/负数/垃圾 = 不声明。
            # 否则落进下面那条 str() 通吃分支 → 存成字符串 "200"，运行时 int() 才炸。
            # ⚠️ 判空**不能**写 `str(v or "")` —— `0 or ""` 得 `""`，合法的 0 会被当成「没声明」丢掉
            # （本仓 `x or 60` 家族老坑；这里 0 = 恒用附件，正是用户会填的值）。
            if not isinstance(v, bool) and v is not None and str(v).strip():
                try:
                    iv = int(str(v).strip())
                except (TypeError, ValueError):
                    iv = -1
                if iv >= 0:
                    out[k] = iv
        elif k == "request_method":
            # v0.67 直连 POST 列表接口：**只认 "POST" 才算本层声明**。GET/空/垃圾值一律不落键
            # —— 与 attachment_mode 同口径（声明式：不落键 = 随下一层，不是「显式声明成默认」）。
            # 显式关掉下层声明的 POST 不在本次范围（要的是「多一层能不能打这个接口」，
            # 不是「能不能把它按回去」），真需要时再加哨兵值。
            # 同样要求本层**也**给了请求体（半声明不落键，同源级那个收口）。
            if str(v or "").strip().upper() == "POST":
                rb = parse.get("request_body")
                if isinstance(rb, str) and rb.strip():
                    out[k] = "POST"
        elif k == "request_body":
            # 请求体：非空字符串原样保留（**不 trim 内部**，JSON 缩进/换行是用户自己的事），
            # 空串/非字符串 = 不声明。**不能**走下面 `str(v or "")` 那条：它会 trim 且把
            # 非字符串（dict/list）`str()` 成 Python repr —— 那是**非法 JSON**，发出去必被拒。
            # 与 request_method 对称：**两键要么成对落地，要么都不落**。只落 body 而本层没有
            # POST，等于在下层做一次「把源级 POST 打成 GET 的覆盖」—— 用户本意绝不会是这个。
            if isinstance(v, str) and v.strip() and str(parse.get("request_method") or "").strip().upper() == "POST":
                out[k] = v
        else:
            s = str(v or "").strip()
            if s:
                out[k] = s
    return out


def _normalize_parse_rules(value) -> list[dict]:
    """按 URL 归属的解析规则表规范化 → list[dict]{urls|domains, parse[, origin]}。

    两类规则（v0.58 入口链接级真分流）：
    - **域名规则** `{domains, parse}`：站点解析默认快照，按 `host_in_allowed` 命中。domains =
      该站主域 + 附加授权域（bare_domain 归一去重非空），parse 只带**结构键**（_normalize_site_parse
      归一后再剥 _RUNTIME_ONLY_PARSE_KEYS：max_pages/include_* 不进规则 —— 多站路径行为键读 base parse，
      fields 装配侧一贯剥离）。存量装配源语义逐字节不变。
    - **URL 规则** `{urls, parse}`：单条入口链接的独立解析（站点 urls[].parse_override），按 URL
      **精确相等**（trim 后）命中。parse **保留行为键** —— 天然单 URL、无跨站冲突，这就是「行为键随
      override」的落点（见 _RUNTIME_ONLY_PARSE_KEYS 上方注释）。
    引擎匹配 URL 规则**恒优先**于域名规则（engine._match_rule_for 两趟判定）。两类都带时以 urls 为准
    （domains 丢弃，避免一条规则两种覆盖面产生歧义）。非法输入/空规则 → []（无覆盖面或空 parse 无
    下沉价值，丢弃）。
    """
    if not isinstance(value, list):
        return []
    out: list[dict] = []
    for rule in value:
        if not isinstance(rule, dict):
            continue
        raw_urls = rule.get("urls")
        urls: list[str] = []
        seen_urls: set[str] = set()
        if isinstance(raw_urls, list):
            for u in raw_urls:
                s = str(u or "").strip()
                if s and s not in seen_urls:
                    seen_urls.add(s)
                    urls.append(s)
        if urls:
            parse = _normalize_site_parse(rule.get("parse"))
            if not parse:
                continue
            item: dict = {"urls": urls, "parse": parse}
        else:
            raw_domains = rule.get("domains")
            domains: list[str] = []
            seen: set[str] = set()
            if isinstance(raw_domains, list):
                for d in raw_domains:
                    b = bare_domain(str(d))
                    if b and b not in seen:
                        seen.add(b)
                        domains.append(b)
            if not domains:
                continue
            parse = _normalize_site_parse(rule.get("parse"))
            for k in _RUNTIME_ONLY_PARSE_KEYS:
                parse.pop(k, None)  # 域名规则只带结构键（防 parse_default 带上后意外进规则）
            if not parse:
                continue
            item = {"domains": domains, "parse": parse}
        origin = rule.get("origin")
        if isinstance(origin, dict) and origin:
            item["origin"] = origin  # 出处痕迹（台账层来源），供试抓预览 _note_parse_used 回传
        out.append(item)
    return out


def _link_url_pair(parse: dict) -> tuple[str, str]:
    """`(link_url_regex, link_url_template)` 归一：只收**非空字符串**原样 trim，其余 → `""`。

    刻意**不在这里判合法性、也不丢弃非法值** —— 保存下来的非法配置必须能被看见（合规配置自检
    会带着证据驳回），静默丢掉用户刚写的正则是本仓点名过的失败形态。这里只做类型收口：
    非字符串（接口直调 / CSV 导入）走 `_request_body_value` 同款判据 → 当没配，
    免得把 dict 的 Python repr 当成正则存进去。
    """
    def _one(raw) -> str:
        return raw.strip() if isinstance(raw, str) else ""
    return _one(parse.get("link_url_regex")), _one(parse.get("link_url_template"))


def _normalize_parse(value) -> dict:
    """解析配置规范化：选择器字符串与 JSON 列表数据路径去空白。

    create 与 update 共用同一来源，避免两路径行为不一致（B8 补 update 侧钳制）。
    data_path / url_field 供 JSON 列表源（列表接口返回条目 JSON）定位条目数组、取条目 URL，
    engine 列表页解析直接读取；缺了它们，非根数组的 JSON 种子会被当根 dict 抽 0 链接。
    title_selector（可选）：标题来源 CSS/XPath 覆盖；fields：自定义字段表（空=按默认开关抓 title/content）。
    include_title / include_content（默认 True）：每页默认抓取的标题/正文开关——关掉即不再抓该字段
    （正文关 = 每页仍产出一条、正文留空；整站关正文 = 不再按正文甄别内容页）。旧配置缺键 → True。
    max_pages（v0.48）：list_page 单轮最多抓取的列表页数（含种子页，整轮预算）——`{n}` 展开与
    「下一页」CSS 跟随共用；引擎 resolve_list_pages 同源口径，0/空回全局默认 50。
    attachment_selector / attachment_mode / attachment_min_chars（v0.63）：正文以附件（PDF 等）
    发布时的兜底——选择器留空即整条特性关闭（默认，零存量影响）；mode 只认
    fallback/append/file_only；min_chars 非负（0 = 恒用附件，file_only 档不判阈值）。
    **v0.70 起与 include_content 解绑**：正文关只表示「没有正文字段可供合成」，原件照下照落盘
    （不解析）——上面那句「正文关 = 每页仍产出一条、正文留空」讲的是**行**，从来不是「附件也不下」。
    """
    parse = value if isinstance(value, dict) else {}
    # link_url_regex / link_url_template（v0.85 列表页链接由 JS 生成）：两键**要么都填要么都空**。
    # 引擎侧 `rx` 只在两键都非空时才启用，半配对 = 静默退回普通路径 —— 故 compliance 的配置自检
    # 把「只填一个」当阻断项报出来；这里不做配对折叠（折叠 = 把用户写的正则悄悄删掉）。
    lk_regex, lk_template = _link_url_pair(parse)
    return {
        "selector": (parse.get("selector") or "").strip(),
        "content_selector": (parse.get("content_selector") or "").strip(),
        "pagination": (parse.get("pagination") or "").strip(),
        "data_path": (parse.get("data_path") or "").strip(),
        "url_field": (parse.get("url_field") or "").strip(),
        # html_under_json（异步 CMS 列表源）：data_path 落点是 HTML 字符串（非条目数组）——引擎/合规
        # 按「该 HTML + 条目选择器 selector」二次抽链；与 data_path+url_field 数组模式由 mode 判定互斥。
        "html_under_json": parse.get("html_under_json") is True,
        # embedded_list（Jpage 政务模板）：列表数据在 <script type="text/xml"> 的内嵌 XML 里，
        # 静态模式下先派生虚拟列表文档再交给条目选择器。**auto（默认）= 特征匹配自动**；
        # 只有显式 "off" 才关（自动误判时用户的唯一自救手段）。与 html_under_json 同层，
        # 故同样随 _resolve_parse_for 获得「入口链接 > 站点 > 源级」优先级。
        "embedded_list": "off" if parse.get("embedded_list") == "off" else "auto",
        "title_selector": (parse.get("title_selector") or "").strip(),
        # 附件正文（v0.63）：详情页正文以 PDF/Word 附件发布时，下载附件抽文本并入正文。
        # 三者缺一即关（默认 `attachment_selector` 为空 → 零存量影响）：选择器指向附件 <a>，
        # mode 决定「正文过短才用」(fallback) /「正文后追加」(append) /「只收原件」(file_only, v0.66
        # 落盘但不并入正文、连解析都不做)，
        # min_chars 是 fallback 的「过短」阈值（**0 = 恒用附件**，勿 `or` 吞 0；file_only 档不判阈值）。
        "attachment_selector": (parse.get("attachment_selector") or "").strip(),
        "attachment_mode": _attachment_mode_value(parse.get("attachment_mode")),
        "attachment_min_chars": _attachment_min_chars_value(parse.get("attachment_min_chars")),
        "max_pages": _list_pages_value(parse.get("max_pages")),
        # 直连 POST 列表接口（v0.67）：种子 URL 就是接口地址，请求方法/请求体在 parse 层声明
        # （与 data_path/url_field 同族 —— 都在回答「怎么从这个列表拿条目」）。method 空 = GET
        # 默认、零存量影响；body 可含 `{n}` 页码占位，此时 body 自己就是翻页驱动（URL 恒定）。
        # ⚠️ 与 render=playwright 互斥：renderer 只会 page.goto（GET），引擎侧 POST 优先并显式让位。
        # ⚠️ **没有请求体的 POST 不算 POST**：`resolve_post_request` 要求 method+body 成对，只落
        # method 会让引擎判「未声明」→ 静默退回 GET（用户以为配了 POST）。前端已拦，这里是给
        # 接口直调 / CSV 导入 / 绕前端走的后端收口 —— 落 `GET` 是「没声明」的**存储形态**，可见。
        "request_body": _request_body_value(parse.get("request_body")),
        "request_method": _request_method_value(parse.get("request_method"), parse.get("request_body")),
        "link_url_regex": lk_regex,
        "link_url_template": lk_template,
        # 默认抓取开关：字面 False 才关；缺键/True/其余 → True（存真布尔，引擎读同一口径）
        "include_title": parse.get("include_title", True) is not False,
        "include_content": parse.get("include_content", True) is not False,
        "fields": _normalize_fields(parse.get("fields")),
    }


def _normalize_schedule(value) -> dict:
    """调度配置规范化：type 小写（daily/cron/other=manual）、hour 钳制 0-23、cron 字符串。
    缺省 type → manual（仅手动）：新建源默认不自动定时采集，用户显式选 daily/cron 才排程。

    create 与 update 共用同一来源，避免两路径行为不一致（B8 补 update 侧钳制）——
    hour 越界（>23 或垃圾串）会在调度器 `int(sched.get("hour"))` 处抛 ValueError 打爆 tick。
    """
    sched = value if isinstance(value, dict) else {}
    return {
        "type": (sched.get("type") or "manual").strip().lower(),
        "cron": (sched.get("cron") or "").strip(),
        "hour": min(23, max(0, _int(sched.get("hour"), 8))),
    }


def _new_source(item: dict, created_by: str) -> dict:
    """按默认模板构造新采集源（draft 状态）。"""
    now = _now_iso()
    fetch = item.get("fetch") if isinstance(item.get("fetch"), dict) else {}
    parse = item.get("parse") if isinstance(item.get("parse"), dict) else {}
    sched = item.get("schedule") if isinstance(item.get("schedule"), dict) else {}
    drift = item.get("drift") if isinstance(item.get("drift"), dict) else {}
    output = item.get("output") if isinstance(item.get("output"), dict) else {}
    crawl = item.get("crawl") if isinstance(item.get("crawl"), dict) else {}
    sid = f"cs_{uuid.uuid4().hex[:12]}"
    out = _normalize_output(output)
    # 新源落库且没填表名 ⇒ 生成稳定的默认名（`crawl_<源ID后6位>`）。
    # 表名按源稳定（增量去重 / 下游联动 / `_ext` 结果表都按它定位）：落库/DROP/读取三处
    # 对空表名都用**同一个** `suggest_table_name` 现算，同源恒同名；存量源空表名同样走这里。
    if str(out.get("mode") or "db") == "db" and not out.get("target_table"):
        from .versioning import suggest_table_name
        out["target_table"] = suggest_table_name(source_id=sid)
    return {
        "id": sid,
        "name": (item.get("name") or "").strip()[:100],
        "status": STATUS_DRAFT,
        "reject_reason": "",
        "approved_by": "",
        "approved_at": "",
        "enabled": False,  # 待批准后才允许启用采集
        "incremental": bool(item.get("incremental")),  # 持续增量（v0.34）：列表/sitemap 只抓新 URL
        "content_crypt": bool(item.get("content_crypt")),  # 正文压缩加密落库（v0.41）：content/text 字段落库前 zlib+AES-GCM
        "parse_from_ledger": bool(item.get("parse_from_ledger")),  # v0.54：无归属源是否按种子域名接管站点台账解析（仅装配源应 true）
        "fetch_limit": _fetch_limit_value(item.get("fetch_limit")),  # 单轮抓取条数（列表/站点地图逐源可设；默认/上限走配置）
        "type": (item.get("type") or "list_page").strip().lower(),
        "seeds": _str_list(item.get("seeds")),
        "allowed_domains": _str_list(item.get("allowed_domains")),
        "data_source_id": (item.get("data_source_id") or "").strip(),  # 归属数据源（站点台账）sds_*
        "template_id": (item.get("template_id") or "").strip()[:64],  # 来源解析模板血缘（utpl_* 或内置 id，可空）
        "respect_robots": bool(item.get("respect_robots", True)),
        "user_agent": (item.get("user_agent") or DEFAULT_UA).strip(),
        "fetch": _normalize_fetch(fetch),
        "parse": _normalize_parse(parse),
        "parse_rules": _normalize_parse_rules(item.get("parse_rules")),  # 跨站源按 URL 归属的解析快照（空=无规则）
        "schedule": _normalize_schedule(sched),
        "output": out,  # 立即抓取落库目标：datasource_id/target_table/conflict_strategy（空表名已填默认）
        "raw_retention_days": _int(item.get("raw_retention_days"), 7),
        "drift": _normalize_drift(drift),
        "crawl": _normalize_crawl(crawl),  # 整站递归安全上限（max_depth/max_pages/min_content_len）
        "alerts": _normalize_alerts(item.get("alerts")),  # 采集任务终局失败告警（enabled/channels）
        "drift_state": {"consecutive_low": 0, "last_rate": 100.0, "last_checked_at": "", "triggered": False},
        "anti_crawl": {"paused": False, "paused_at": "", "paused_until": "", "pause_reason": "",
                       "consecutive_blocks": 0, "last_blocked_at": ""},
        "last_check": {"status": "", "checked_at": "", "items": []},
        "created_at": now,
        "created_by": created_by,
        "updated_at": now,
    }


class CrawlSourceStore(TenantConfigStoreMixin):
    """按空间读写采集源列表（Tenant.config JSON）。

    写路径经 `_config_locked` 跨 store 共享租户锁 + FOR UPDATE 行锁串行化
    （防并发整包覆盖丢 key，见 utils/tenant_config_store）。
    """

    _config_key = _CONFIG_KEY

    # ---- CRUD ----

    def list(self, tenant_id: str) -> list[dict]:
        session = get_meta_session()
        try:
            return self._items(self._get_config(session, tenant_id))
        finally:
            session.close()

    def get(self, tenant_id: str, source_id: str) -> dict | None:
        for it in self.list(tenant_id):
            if it.get("id") == source_id:
                return it
        return None

    @_config_locked
    def create(self, tenant_id: str, item: dict, created_by: str) -> dict | None:
        """新增采集源（draft）。返回完整 item；租户不存在返回 None。"""
        new_item = _new_source(item, created_by)
        if not new_item["name"]:
            return None
        if new_item.get("data_source_id"):
            # B 轮：已归属源 → fetch 传输字段不落库（站点 access 是权威），只存会话凭据。
            # 剥离在 create 落库前做，防「提交归属 → 引擎已归属仍读 cs transport」错位。
            new_item["fetch"] = _strip_transport(new_item["fetch"])
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            items.append(new_item)
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"采集源已创建: tenant={tenant_id}, id={new_item['id']}, name={new_item['name']}")
            return dict(new_item)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def update(self, tenant_id: str, source_id: str, patch: dict) -> dict | None:
        """更新采集源可编辑字段。返回更新后的 item；不存在返回 None。

        调用方须先校验状态（_EDITABLE_STATUSES / 超管）；本方法不强改状态，
        但允许 patch 显式翻转 enabled（由路由层判定是否允许）。
        """
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            target = self._find(items, source_id)
            if target is None:
                return None
            for k in _EDITABLE_KEYS:
                if k in patch and patch[k] is not None:
                    if k == "seeds" or k == "allowed_domains":
                        target[k] = _str_list(patch[k])
                    elif k in ("fetch", "parse", "schedule", "drift", "output", "crawl", "alerts"):
                        if isinstance(patch[k], dict):
                            base = target.get(k)
                            if not isinstance(base, dict):  # 旧源缺该键 → 补齐再合并
                                base = {}
                                target[k] = base
                            if k == "fetch":
                                # 凭据空值保留 + 请求头逐键合并（A1 写侧闭环），合并后同源钳制
                                _merge_fetch(base, patch[k])
                                target[k] = _normalize_fetch(base)
                            elif k == "output":
                                # conn 子配置合并（pass 空值保留 + 显式切回平台清空），随后同源钳制
                                _merge_output(base, patch[k])
                            else:
                                for kk, vv in patch[k].items():
                                    if vv is not None:
                                        base[kk] = str(vv).strip() if isinstance(vv, str) else vv
                            if k == "parse":  # B8：与 create 同源钳制（选择器字符串）
                                target[k] = _normalize_parse(base)
                            if k == "schedule":  # B8：type 小写 + hour 钳制 0-23
                                target[k] = _normalize_schedule(base)
                            if k == "drift":  # 与 create 同源钳制，杜绝 PUT 写入越界值
                                target[k] = _normalize_drift(base)
                            if k == "output":  # 同源钳制：conflict_strategy 白名单
                                target[k] = _normalize_output(base)
                            if k == "crawl":  # 同源钳制：整站递归上限 1..8 / 1..2000 / ≥1
                                target[k] = _normalize_crawl(base)
                            if k == "alerts":  # 同源钳制：enabled 布尔 + channels 字符串列表
                                target[k] = _normalize_alerts(base)
                    elif k == "data_source_id":
                        target[k] = str(patch[k] or "").strip()
                    elif k == "template_id":
                        target[k] = str(patch[k] or "").strip()[:64]  # 纯血缘引用（不触发重审批）
                    elif k == "content_crypt":  # v0.41：布尔化，防 PUT 灌字符串 "false" 恒真（create 同口径）
                        target[k] = bool(patch[k])
                    elif k == "parse_from_ledger":  # v0.54：同上，布尔化（null/0/"" 归 False，防真值漂进配置）
                        target[k] = bool(patch[k])
                    elif k == "fetch_limit":  # 单轮抓取条数：整型归一 + 钳制（运行时引擎再同源口径钳一遍）
                        target[k] = _fetch_limit_value(patch[k])
                    elif k == "parse_rules":  # 与 create 同源钳制：domains bare 归一去重 + parse 白名单
                        target[k] = _normalize_parse_rules(patch[k])
                    else:
                        target[k] = patch[k]
            # B 轮：整个 _EDITABLE_KEYS 循环之后再剥离（此时最终 data_source_id 已知）——
            # link / unlink / re-link 单 PUT 幂等兜底：无论 fetch 分支先于还是后于 data_source_id
            # 分支被写，只要终态已归属，transport 就不落库。已归属源写 transport 绝不重加。
            if (target.get("data_source_id") or "").strip():
                target["fetch"] = _strip_transport(target.get("fetch"))
            target["updated_at"] = _now_iso()
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"采集源已更新: tenant={tenant_id}, id={source_id}")
            return dict(target)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def update_runtime(self, tenant_id: str, source_id: str, patch: dict) -> dict | None:
        """写运行时内部字段（drift_state 等），不暴露给用户编辑。

        供漂移检测等引擎侧持久化运行状态用；源不存在返回 None。
        """
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            target = self._find(items, source_id)
            if target is None:
                return None
            for k in _RUNTIME_KEYS:
                if k in patch and patch[k] is not None:
                    target[k] = copy.deepcopy(patch[k])
            # ⚠️ 这里**刻意不刷 `updated_at`**（v0.86）：该字段的语义是「最后一次**用户**写入」，
            # 前端两类列表按它倒序排（新建/编辑过的浮到最前）。而本方法是**运行态回写** ——
            # 漂移检测每轮跑完都会无条件调它（drift.py）、质量检测/反爬暂停/调度器清扫也都走它；
            # 刷了就等于把列表变成「最近被爬过的排前面」，不是用户要的「最近操作」。
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"采集源运行状态已更新: tenant={tenant_id}, id={source_id}, keys={list(patch.keys())}")
            return dict(target)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def delete(self, tenant_id: str, source_id: str) -> bool:
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return False
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            new_items = [it for it in items if it.get("id") != source_id]
            if len(new_items) == len(items):
                return False
            cfg[_CONFIG_KEY] = new_items
            self._save_config(session, row, cfg)
            logger.info(f"采集源已删除: tenant={tenant_id}, id={source_id}")
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ---- 两级审批状态机 ----

    @_config_locked
    def _transition(self, tenant_id: str, source_id: str, expected: tuple[str, ...], patch: dict) -> dict | None:
        """状态机原子推进：status ∈ expected 时合并 patch 并返回更新后的 item。"""
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            target = self._find(items, source_id)
            if target is None:
                return None
            if target.get("status") not in expected:
                return None
            target.update(patch)
            target["updated_at"] = _now_iso()
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            return dict(target)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def submit(self, tenant_id: str, source_id: str) -> dict | None:
        """提交审核：draft/rejected → auto_check（合规检查由路由层执行后调 finish_check）。"""
        return self._transition(
            tenant_id, source_id,
            (STATUS_DRAFT, STATUS_REJECTED),
            {"status": STATUS_AUTO_CHECK, "reject_reason": ""},
        )

    def submit_reapproval(self, tenant_id: str, source_id: str) -> dict | None:
        """已批准源被敏感字段编辑 → 回到 auto_check 重新审批：停用并清空审批痕迹。"""
        return self._transition(
            tenant_id, source_id,
            (STATUS_APPROVED,),
            {"status": STATUS_AUTO_CHECK, "enabled": False, "approved_by": "",
             "approved_at": "", "reject_reason": ""},
        )

    def finish_check(self, tenant_id: str, source_id: str, result: dict) -> dict | None:
        """合规检查收尾：auto_check → pending_approval（通过）或 rejected（未通过，记原因与明细）。"""
        ok = bool(result.get("ok"))
        patch = {
            "last_check": {
                "status": "ok" if ok else "fail",
                "checked_at": _now_iso(),
                "items": result.get("items") or [],
            }
        }
        if ok:
            patch["status"] = STATUS_PENDING_APPROVAL
        else:
            patch["status"] = STATUS_REJECTED
            patch["reject_reason"] = (result.get("reject_reason") or "自动合规检查未通过")[:200]
        return self._transition(tenant_id, source_id, (STATUS_AUTO_CHECK,), patch)

    def approve(self, tenant_id: str, source_id: str, by: str) -> dict | None:
        """超管批准并启用：pending_approval → approved，记录审批人/时间。

        批准即启用（enabled=True，设计拍板「人工批准才可启用」）——
        否则引擎（engine_sources 要求 approved+enabled）与抽取任务向导
        （approved+enabled 过滤）都无法使用该源。
        """
        return self._transition(
            tenant_id, source_id,
            (STATUS_PENDING_APPROVAL,),
            {"status": STATUS_APPROVED, "approved_by": by, "approved_at": _now_iso(),
             "enabled": True},
        )

    def reject(self, tenant_id: str, source_id: str, by: str, reason: str) -> dict | None:
        """超管拒绝：pending_approval → rejected，记录审批人/时间/原因。"""
        return self._transition(
            tenant_id, source_id,
            (STATUS_PENDING_APPROVAL,),
            {
                "status": STATUS_REJECTED,
                "approved_by": by,
                "approved_at": _now_iso(),
                "reject_reason": (reason or "被管理员拒绝")[:200],
            },
        )

    def list_pending(self, tenant_id: str) -> list[dict]:
        """超管审批队列：pending_approval 的采集源（带检查明细供审阅）。"""
        return [it for it in self.list(tenant_id) if it.get("status") == STATUS_PENDING_APPROVAL]


_store: CrawlSourceStore | None = None
_store_lock = threading.Lock()


def get_crawl_source_store() -> CrawlSourceStore:
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                _store = CrawlSourceStore()
    return _store
