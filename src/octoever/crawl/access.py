"""站点级访问风控（三层契约 B 轮，v0.36）—— 纯核心 + 运行入口合并边界。

B 轮口径（docs/crawl-b-access-consolidation-review.md，2026-09-02 拍板 A/A/a）：
`sds_*` 站点台账新增 `access` 块 = **已归属采集源**（`source.data_source_id` 非空）的
全站访问风控唯一权威。引擎/合规探测/反爬闸对已归属源统一读 `effective_source(source,
tenant_id)` 合并出的「运行源」：
- **上收字段**（传输/出口）：`rate_per_min / timeout / retry / proxy / proxies / render`
  取自站点 `access`（写进运行源 `fetch`），顶层 `user_agent` 也随站点；
- **留源级**（会话凭据）：`cookies / login / headers` 不动（站点清单不含凭据）；
- 反爬 403/429 暂停态上收站点级：已归属源暂停 → 写 `ds.access.health`（整站冷却）；
  无归属源维持源级 `cs.anti_crawl`（现状）。双轨。

键差异说明：站点 `health` 用 `reason`（review 结构定稿），源级 `anti_crawl` 用
`pause_reason`。翻译只在 merge 边界做（`_health_to_anti_crawl`），
`is_source_paused` / `assert_source_active` 对运行源无需任何改动。

**import 纪律（防环）**：本模块模块顶不 import 任何 store ——
`data_source_store` 顶层 import 本模块常量 `DEFAULT_ACCESS`（单向），本模块在函数内
懒 import store / anticrawl。与 source_store 的 `_TRANSPORT_KEYS` 共享同一事实源。
"""

from __future__ import annotations

import copy
import logging
from datetime import datetime, timedelta

from .security import site_authorized_domains  # 站点授权域名范围（主域 + 附加授权域名）
from .source_store import _TRANSPORT_KEYS  # 站点权威传输键唯一事实源（source_store 剥离共用）

logger = logging.getLogger(__name__)

# 站点档默认 UA（与 source_store._new_source / compliance 同值；引擎默认含 contact 字样，
# 但 stored/access 恒带 UA，effective 覆盖优先，engine._UA_DEFAULT 不会触达运行源）
UA_DEFAULT = "OctoEverDataBot/1.0"


def default_health() -> dict:
    """站点级反爬暂停态（health 子块）。键用 `reason`（与源级 anti_crawl 的 pause_reason 不同）。"""
    return {
        "paused": False,
        "paused_at": "",
        "paused_until": "",
        "reason": "",
        "consecutive_blocks": 0,
        "last_blocked_at": "",
    }


def default_access() -> dict:
    """站点 `access` 块全量模板（含 health 子块）。每次返回新对象，调用方随意改。"""
    return {
        "rate_per_min": 30,
        "timeout": 15,
        "retry": 2,
        "proxy": "",
        "proxies": [],
        "render": "",
        "user_agent": UA_DEFAULT,
        "health": default_health(),
        "updated_at": "",
        "updated_by": "",
    }


DEFAULT_ACCESS: dict = default_access()


def _access_of(ds: dict) -> dict:
    """站点 access 块安全读取；存量站点无 access → 默认档（已归属即站点权威，与回填时机无关）。"""
    ac = ds.get("access")
    return ac if isinstance(ac, dict) else default_access()


# ---- 纯判定 ----

def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def site_health_paused(health, now: datetime | None = None) -> bool:
    """站点 health 暂停中且未到 `paused_until` → True（与源级 is_source_paused 同语义，到期放行）。"""
    if not isinstance(health, dict):
        return False
    if not health.get("paused"):
        return False
    until = (health.get("paused_until") or "").strip()
    if not until:
        return False  # 无到期时间 → 防御性放行
    try:
        return (now or datetime.now()) < datetime.fromisoformat(until)
    except Exception:
        return False  # 解析失败不误伤（宁可放行不可错拦）


def assert_site_not_paused(health) -> None:
    """站点级闸（调度器热循环用纯谓词，不走 effective/DB）。暂停中 → SourcePaused。"""
    if site_health_paused(health):
        from .anticrawl import SourcePaused
        until = (health.get("paused_until") or "").strip()
        reason = (health.get("reason") or "连续 403/429").strip()
        raise SourcePaused(
            f"所属站点已因反爬自动暂停（{reason}），冷却至 {until} 后自动恢复，或请超管手动恢复")


def _health_to_anti_crawl(health: dict) -> dict:
    """站点 health → 运行源 `anti_crawl` 形状（键差异翻译，供 is_source_paused/assert 直接消费）。"""
    return {
        "paused": True,
        "paused_at": (health.get("paused_at") or "").strip(),
        "paused_until": (health.get("paused_until") or "").strip(),
        "pause_reason": (health.get("reason") or "站点级反爬暂停").strip(),
        "consecutive_blocks": int(health.get("consecutive_blocks", 0) or 0),
        "last_blocked_at": (health.get("last_blocked_at") or "").strip(),
    }


def effective_source(source: dict, tenant_id: str) -> dict:
    """把「存储源」合并成「运行源」（B 轮唯一 merge 点，幂等）。

    - 无归属（data_source_id 空）→ 深拷贝原样（源级 cs.fetch 现状，部分上收口径）；
    - 已归属 → 传输字段 + user_agent 覆盖自站点 access（缺块 → DEFAULT_ACCESS 默认档），
      allowed_domains 覆盖为站点授权范围（主域名 + 站点附加授权域名，见
      security.site_authorized_domains——存储快照仅为历史，运行期以站点实时范围为权威）；
      会话凭据（cookies/login/headers）保留源级；health.paused 中 → 翻译成
      `out['anti_crawl']`（cs anti_crawl 本身不被改动）。
    - 站点已删除（悬链）→ 原样返回（保守放行，等价无归属）。

    只供「运行/探测/闸」使用；持久化/落库/漂移/告警/快照必须用原存储源
    （否则快照会把站点档烘焙进 cs 配置）。
    """
    out = copy.deepcopy(source)
    dsi = (source.get("data_source_id") or "").strip()
    if not dsi:
        return out
    from .data_source_store import get_data_source_store
    ds = get_data_source_store().get(tenant_id, dsi)
    if ds is None:
        logger.warning("[access] 已归属源指向不存在站点（悬链），按无归属运行: tenant=%s source=%s ds=%s",
                       tenant_id, source.get("id"), dsi)
        return out
    access = _access_of(ds)
    fetch = out.get("fetch")
    if not isinstance(fetch, dict):
        fetch = {}
        out["fetch"] = fetch
    for k in _TRANSPORT_KEYS:
        # 稀疏旧 access cell（缺子键）→ 回退默认档；None 值同样回退（引擎对各键有 or 默认，
        # 但此处直接补齐更干净，杜绝 None 漂进运行源）。
        v = access.get(k)
        fetch[k] = copy.deepcopy(v) if v is not None else copy.deepcopy(DEFAULT_ACCESS.get(k))
    ua = (access.get("user_agent") or "").strip()
    if ua:
        out["user_agent"] = ua  # 站点 UA 随站点（已归属时）
    # 授权域名范围随站点：主域名 + 站点附加授权域名（JS/API 真实请求扩展域）。覆盖存储快照 →
    # 站点在档案编辑页增/减附加域后，存量绑定源运行期即时收放（宽窄都以站点档为准，不逐源改）。
    scope = site_authorized_domains(ds)
    if scope:
        out["allowed_domains"] = scope
    health = access.get("health")
    if isinstance(health, dict) and site_health_paused(health):
        out["anti_crawl"] = _health_to_anti_crawl(health)
    return out


def assert_run_active(source: dict, tenant_id: str) -> dict:
    """公共闸（launch_run / 抽取兜底）：源暂停 **或** 所属站点暂停 → SourcePaused。

    返回合并后的运行源（闸与 run 共用一次 merge；调用方可直接用返回值跑 run_crawl，
    原存储源仍用于持久化/告警）。
    """
    from .anticrawl import assert_source_active
    eff = effective_source(source, tenant_id)
    assert_source_active(eff)
    return eff


# ---- 站点暂停写（双轨：已归属 → health；无归属维持 anticrawl.pause_source） ----

def pause_site(tenant_id: str, ds_id: str, reason: str, cooldown_seconds: int) -> dict | None:
    """站点级反爬暂停：写 ds.access.health（整站冷却）。返回更新后的站点；不存在 → None。

    consecutive_blocks 就地累加（读当前 → 写 patch，store 方法持租户锁整 cell 写回）。
    """
    from .data_source_store import get_data_source_store
    store = get_data_source_store()
    ds = store.get(tenant_id, ds_id)
    if ds is None:
        return None
    health = copy.deepcopy(ds.get("access").get("health")) if isinstance(ds.get("access"), dict) \
        and isinstance(ds.get("access").get("health"), dict) else default_health()
    now = datetime.now()
    cooldown = max(60, int(cooldown_seconds or 1800))
    patch = {
        "paused": True,
        "paused_at": now.isoformat(timespec="seconds"),
        "paused_until": (now + timedelta(seconds=cooldown)).isoformat(timespec="seconds"),
        "reason": (reason or "")[:200],
        "consecutive_blocks": int(health.get("consecutive_blocks", 0) or 0) + 1,
        "last_blocked_at": now.isoformat(timespec="seconds"),
    }
    return store.set_access_health(tenant_id, ds_id, patch)


def resume_site(tenant_id: str, ds_id: str) -> dict | None:
    """站点级手动恢复：清 ds.access.health 暂停态（保留 consecutive_blocks 供观测）。"""
    from .data_source_store import get_data_source_store
    patch = {
        "paused": False,
        "paused_at": "",
        "paused_until": "",
        "reason": "",
        "last_blocked_at": "",
    }
    return get_data_source_store().set_access_health(tenant_id, ds_id, patch)


def lazy_clear_expired_site_health(ds: dict) -> dict | None:
    """过期站点暂停 → 返回清掉 paused 的 health patch（None=无需更新）。调度器每日清扫用。"""
    if not isinstance(ds, dict):
        return None
    ac = ds.get("access")
    if not isinstance(ac, dict):
        return None
    health = ac.get("health")
    if not isinstance(health, dict) or not health.get("paused"):
        return None
    if site_health_paused(health):
        return None  # 仍在冷却期，不清
    return {"paused": False, "paused_at": "", "paused_until": "", "reason": "", "last_blocked_at": ""}


# ---- §4.4 一次性回填取档规则（聚合 active 链接源 → 站点 access） ----

def _as_int(v, default: int) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def aggregate_access(active_sources: list[dict], *, conflicts: list | None = None) -> dict:
    """只聚合「已批准且启用」的链接源（active_sources 须先过滤）生成站点 access。

    规则（review §4.4，拍板默认采纳）：
    - rate_per_min：active 源最小非零；全员 0（不限）才保留 0（min 永不把源提速超自设值）；
    - timeout / retry：取 max（不让依赖更长超时/更多重试的源被站点档砍短）；
    - proxy/proxies：非空优先、只取一份；active 源间代理互不相同 → 冲突（proxy 留空 +
      记入 `conflicts`），交 admin 手择（存量 0 例，此路径默认不触发）；
    - 空源 → DEFAULT_ACCESS 深拷贝。
    """
    access = default_access()
    if not active_sources:
        return access
    rates: list[int] = []
    timeouts: list[int] = []
    retries: list[int] = []
    proxy_vals: list[str | None] = []
    for s in active_sources:
        fc = s.get("fetch") if isinstance(s.get("fetch"), dict) else {}
        rates.append(max(0, _as_int(fc.get("rate_per_min"), 0)))
        timeouts.append(max(1, _as_int(fc.get("timeout"), 15)))
        retries.append(max(0, _as_int(fc.get("retry"), 2)))
        p = (fc.get("proxy") or "").strip()
        pl = [x for x in (fc.get("proxies") or []) if isinstance(x, str) and x.strip()]
        proxy_vals.append(p or (pl[0] if pl else None))
    nonzero = [r for r in rates if r > 0]
    access["rate_per_min"] = min(nonzero) if nonzero else 0
    access["timeout"] = max(timeouts)
    access["retry"] = max(retries)
    distinct = {v for v in proxy_vals if v}
    if len(distinct) == 1:
        access["proxy"] = next(iter(distinct))
    elif len(distinct) > 1:
        if conflicts is not None:
            conflicts.append({"field": "proxy", "values": sorted(distinct)})
        access["proxy"] = ""  # 冲突留空，交 admin 手择（绝不明抢第一份）
    return access
