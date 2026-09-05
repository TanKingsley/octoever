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
import threading
import uuid
from datetime import datetime

from ..models.base import get_meta_session
from ..models.core import Tenant as TenantModel
from ..utils.tenant_config_store import TenantConfigStoreMixin, _config_locked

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
_EDITABLE_KEYS = (
    "name", "type", "seeds", "allowed_domains", "data_source_id", "template_id", "respect_robots", "user_agent",
    "fetch", "parse", "schedule", "output", "incremental",
    "raw_retention_days", "enabled",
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
_TRANSPORT_KEYS = ("rate_per_min", "timeout", "retry", "proxy", "proxies", "render")


def _strip_transport(fetch: dict) -> dict:
    """剥离站点权威传输键：已归属源的 fetch 只保留会话凭据子键（cookies/login/headers）。

    返回新 dict 不改入参。幂等（重复剥离无副作用）。绝不碰顶层 user_agent / respect_robots。
    已归属源写 transport 一律不落库（引擎对已归属源读站点档）；unlink 后 transport 落引擎默认
    （原值已随剥离不可恢复——站点是权威，见 docs/crawl-b-access-consolidation-review.md R1/R5）。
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


def _normalize_alerts(value) -> dict:
    """采集任务失败告警配置规范化：enabled 布尔、channels 字符串列表。

    create 与 update 共用同一来源，避免两路径行为不一致。
    """
    alerts = value if isinstance(value, dict) else {}
    return {
        "enabled": bool(alerts.get("enabled", False)),
        "channels": _str_list(alerts.get("channels")),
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
        "rate_per_min": max(0, _int(fetch.get("rate_per_min"), 30)),
        "timeout": max(1, _int(fetch.get("timeout"), 15)),
        "proxy": (fetch.get("proxy") or "").strip(),
        "retry": max(0, _int(fetch.get("retry"), 2)),
        "proxies": _str_list(fetch.get("proxies")),  # P2-② 反爬：代理池
        "cookies": fetch.get("cookies") if isinstance(fetch.get("cookies"), dict) else {},  # 静态 Cookie 注入
        "login": fetch.get("login") if isinstance(fetch.get("login"), dict) else {},  # 表单自动登录
        "render": (fetch.get("render") or "").strip(),  # 可选 JS 渲染后端（playwright，默认关）
        "render_wait": min(_RENDER_WAIT_MAX, max(0, _int(fetch.get("render_wait"), 15))),  # 渲染截帧等数据(秒,0=关)
        "headers": fetch.get("headers") if isinstance(fetch.get("headers"), dict) else {},  # 自定义请求头
    }


# 自定义字段禁止使用的名字：与引擎核心键 / 落库列 / 幂等键撞名（_normalize_fields 剔除，
# engine._FIELDS_RESERVED 双保险）。字段以独立列落库，撞名会覆盖 url/content/title 等语义列。
_FIELD_RESERVED_NAMES = frozenset({
    "ref", "content", "url", "title", "source_ref", "task_id", "id", "index",
    "_title", "_url", "_crawled_at", "created_at",
})
_FIELD_MAX = 24  # 自定义字段条数上限（防配置越界爆列/爆 payload）


def _normalize_fields(value):
    """自定义字段表规范化 → list[dict]{name, selector}。

    create 与 update 共用：每条去空白、name+selector 双非空才保留、名字去重（先到先得）、
    剔除保留列撞名（避免与 url/content/title 等内置语义列冲突）、条数上限 _FIELD_MAX、
    name/selector 截断。非法输入（非 list / 条目非 dict）一律丢弃。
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
        seen.add(name)
        out.append({"name": name, "selector": selector})
        if len(out) >= _FIELD_MAX:
            break
    return out


def _normalize_parse(value) -> dict:
    """解析配置规范化：选择器字符串与 JSON 列表数据路径去空白。

    create 与 update 共用同一来源，避免两路径行为不一致（B8 补 update 侧钳制）。
    data_path / url_field 供 JSON 列表源（列表接口返回条目 JSON）定位条目数组、取条目 URL，
    engine 列表页解析直接读取；缺了它们，非根数组的 JSON 种子会被当根 dict 抽 0 链接。
    title_selector（可选）：标题来源 CSS/XPath 覆盖；fields：自定义字段表（空=维持 title/content 默认）。
    """
    parse = value if isinstance(value, dict) else {}
    return {
        "selector": (parse.get("selector") or "").strip(),
        "content_selector": (parse.get("content_selector") or "").strip(),
        "pagination": (parse.get("pagination") or "").strip(),
        "data_path": (parse.get("data_path") or "").strip(),
        "url_field": (parse.get("url_field") or "").strip(),
        "title_selector": (parse.get("title_selector") or "").strip(),
        "fields": _normalize_fields(parse.get("fields")),
    }


def _normalize_schedule(value) -> dict:
    """调度配置规范化：type 小写（daily/cron/other=manual）、hour 钳制 0-23、cron 字符串。

    create 与 update 共用同一来源，避免两路径行为不一致（B8 补 update 侧钳制）——
    hour 越界（>23 或垃圾串）会在调度器 `int(sched.get("hour"))` 处抛 ValueError 打爆 tick。
    """
    sched = value if isinstance(value, dict) else {}
    return {
        "type": (sched.get("type") or "daily").strip().lower(),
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
    return {
        "id": f"cs_{uuid.uuid4().hex[:12]}",
        "name": (item.get("name") or "").strip()[:100],
        "status": STATUS_DRAFT,
        "reject_reason": "",
        "approved_by": "",
        "approved_at": "",
        "enabled": False,  # 待批准后才允许启用采集
        "incremental": bool(item.get("incremental")),  # 持续增量（v0.34）：列表/sitemap 只抓新 URL
        "type": (item.get("type") or "list_page").strip().lower(),
        "seeds": _str_list(item.get("seeds")),
        "allowed_domains": _str_list(item.get("allowed_domains")),
        "data_source_id": (item.get("data_source_id") or "").strip(),  # 归属数据源（站点台账）sds_*
        "template_id": (item.get("template_id") or "").strip()[:64],  # 来源解析模板血缘（utpl_* 或内置 id，可空）
        "respect_robots": bool(item.get("respect_robots", True)),
        "user_agent": (item.get("user_agent") or "OctoEverDataBot/1.0").strip(),
        "fetch": _normalize_fetch(fetch),
        "parse": _normalize_parse(parse),
        "schedule": _normalize_schedule(sched),
        "output": _normalize_output(output),  # 立即抓取落库目标：datasource_id/target_table/conflict_strategy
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
            target["updated_at"] = _now_iso()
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
