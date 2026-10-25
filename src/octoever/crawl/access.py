"""站点级访问风控（三层契约 B 轮，v0.36）—— 纯核心 + 运行入口合并边界。

B 轮口径（docs/archive/crawl-b-access-consolidation-review.md，2026-09-02 拍板 A/A/a）：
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

from .rate_default import rate_default  # 限速默认值唯一事实源（config leaf，无 store 依赖，0=不限速）
from .security import extract_host, host_in_allowed  # 域归属判定（与引擎/授权域同口径）
from .security import site_authorized_domains  # 站点归属域名集：台账规则匹配 / 解析规则，与抓取范围正交
from .security import site_fetch_scope  # 站点抓取授权范围（受「不限制域名」开关影响）
from .source_store import _RUNTIME_ONLY_PARSE_KEYS  # 台账行为键（不进跨站规则快照的唯一事实源）
from .source_store import _TRANSPORT_KEYS  # 站点权威传输键唯一事实源（source_store 剥离共用）
from .ua import DEFAULT_UA  # 默认 UA 唯一事实源（真实浏览器 UA）

logger = logging.getLogger(__name__)

# 站点档默认 UA = 真实浏览器 UA（唯一事实源 ua.py）。stored/access 恒带 UA，
# effective 覆盖优先——已归属运行源不会触达引擎兜底默认。
UA_DEFAULT = DEFAULT_UA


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
    """站点 `access` 块全量模板（含 health 子块）。每次返回新对象，调用方随意改。

    限速默认走 config 键 crawl_rate_per_min_default（rate_default()，默认 120）——
    call-time 读 settings，测试可 monkeypatch；DEFAULT_ACCESS 是 import 时快照（只受 env 一次影响）。
    """
    return {
        "rate_per_min": int(rate_default()),
        "timeout": 15,
        "retry": 2,
        "proxy": "",
        "proxies": [],
        "render": "",
        "render_scope": "all",  # 渲染范围：all=列表+详情都渲染（默认）；list_only=只渲染列表页
        "legacy_tls": False,  # 兼容老式 TLS 服务端（不支持 RFC 5746 重协商）；默认关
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


# 站点档「可对外回显」的传输键子集 —— 供 API 只读展示已归属源的真实生效值（前端「随站点」限速）。
# **刻意不含 proxy/proxies**：站点级代理地址可内嵌 user:pass@，属凭据，与 redact.py 对源级
# fetch 的处置同口径（API 边界不回流凭据）。故本站点回显块 ≠ 运行期合并口径，运行期
# effective_source 仍按键全量覆盖（含代理）。
SITE_DISPLAY_KEYS = ("rate_per_min", "timeout", "retry", "render", "render_scope", "legacy_tls")


def site_transport_display(ds: dict) -> dict:
    """站点 access 的**脱敏**传输子集（rate_per_min/timeout/retry/render）。

    仅用于 API 只读回显：已归属源的传输配置在写入时就被 `source_store._strip_transport`
    剥离，源级 fetch 里**根本没有** rate_per_min 键 —— 前端若按 `fetch.rate_per_min || 0`
    兜底会把「无此键」显示成 `0 次/分`，而 0 是合法的「不限速」值，语义被混淆。缺子键/
    None → 回退默认档（与 effective_source 同口径，杜绝 None 漂进回显）。
    """
    ac = _access_of(ds if isinstance(ds, dict) else {})
    out: dict = {}
    for k in SITE_DISPLAY_KEYS:
        v = ac.get(k)
        out[k] = copy.deepcopy(DEFAULT_ACCESS.get(k) if v is None else v)
    return out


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


def _url_override_rules(ds: dict, seeds: list) -> list[dict]:
    """入口链接级解析覆盖（urls[].parse_override）→ **URL 规则**列表（每条命中种子一条）。

    对每个种子在站点 urls[] 里找 url **精确相等**的行（trim 后，同 store._url_refs 口径）：
    该行有非空 parse_override **或** fetch_override（v0.88 渲染覆盖）→ 发一条
    `{urls: [seed], parse, fetch?, origin}`；两者都没有 → 不发（该种子落站点解析默认 / 源级兜底）。
    `fetch` 只可能带 render / render_scope 两键（写入侧白名单），引擎按 URL 精确命中后整轮优先。

    v0.58 之前这里是「整源摊平一份 override」+ 多 seed 不同 → 歧义回退：存储是 URL 精确粒度、
    解析却是整源粒度，粒度错配。后果 = 一条 JSON 栏目的 override 套到同源其余 HTML 种子上
    （湖北 `gat.hubei.gov.cn` 事故：`data_path=data`/`url_field=URL` 泄漏到两条 HTML 种子 → 合规
    检查拿 HTML 当 JSON 解析 → 0 条）。改为逐 URL 发规则后**歧义路径自然消失** —— 每条 override
    各有其 URL 键，引擎按 URL 精确命中，同源多栏各按各的模板解析。
    """
    site_name = ds.get("name") or ds.get("id") or ""
    rules: list[dict] = []
    for seed in seeds:
        su = (seed or "").strip() if isinstance(seed, str) else ""
        if not su:
            continue
        for row in ds.get("urls") or []:
            if (row.get("url") or "").strip() != su:
                continue
            po = row.get("parse_override")
            po = copy.deepcopy(po) if isinstance(po, dict) and po else {}
            # 渲染覆盖（v0.88）：白名单已在写入侧收窄（data_source_store._normalize_url_fetch），
            # 这里原样带出。只有解析覆盖的链接也照样出规则 —— `fetch` 缺键 = 不改渲染。
            fo = row.get("fetch_override")
            fo = copy.deepcopy(fo) if isinstance(fo, dict) and fo else {}
            if po or fo:
                rule = {
                    "urls": [su],
                    "parse": po,
                    # 出处痕迹（供 engine._note_parse_used 回传试抓面板）：本层恒为「入口链接独立解析」
                    "origin": {"site": site_name, "kind": "override"},
                }
                if fo:
                    rule["fetch"] = fo
                rules.append(rule)
            break  # 该种子只判一次（DS 内 url 精确去重）
    return rules


def _apply_ledger_rules(source: dict, tenant_id: str) -> None:
    """无归属 list_page 源（跨站装配）：按种子域名命中站点，用**当前**站点台账重算 parse_rules 就地覆盖。

    装配源落库的 parse_rules 是「装配那一刻」的站点台账快照，站点后来改了「解析默认 / 入口链接
    独立解析」不会跟进——引擎刻意不回查库（见 engine._rules_of：运行确定性 + 试抓/预览自包含）。
    本函数把这一步补在**唯一 merge 点**：站点台账是解析的唯一事实源，运行/探测/闸（runner /
    compliance / preview / scheduler / 抽取联动）拿到的都是按当下台账算出的规则，无需任何手动
    「刷新」。重算口径（v0.58 起两类规则）：
    - **URL 规则**（该站被命中种子的入口链接 override）：逐条命中种子一条，按 URL 精确命中、
      **保留行为键**（天然单 URL）；
    - **域名规则**（该站 parse_default）：站在该站全部种子的兜底，只带结构键
      （_RUNTIME_ONLY_PARSE_KEYS 剥除，行为键在引擎多站路径读 base parse）。
    引擎按「base ∪ 域名规则 ∪ URL 规则」合并（engine._resolve_parse_for 两趟），故入口覆盖
    仍盖过该站解析默认 —— 与归属源的「入口 > 站点默认 > 源级」同序。
    重算产出为空（命中站点都没配解析）→ **保留存储快照**，不静默清空既有规则。
    只改运行源（本函数入参已是 effective_source 的 deepcopy），持久化仍写存储源。
    """
    if (source.get("type") or "") != "list_page":
        return
    seeds = [s.strip() for s in (source.get("seeds") or []) if isinstance(s, str) and s.strip()]
    if not seeds:
        return
    from .data_source_store import get_data_source_store
    try:
        sites = get_data_source_store().list(tenant_id)
    except Exception as exc:  # 台账读失败不阻断运行：退回存储快照（等价 v0.49 行为）
        logger.warning("[access] 装配源台账规则重算读站点失败，回退存储快照: tenant=%s source=%s err=%s",
                       tenant_id, source.get("id"), exc)
        return
    rules: list[dict] = []
    for ds in sites:
        domains = site_authorized_domains(ds)
        if not domains:
            continue
        hit = [u for u in seeds if host_in_allowed(extract_host(u), domains)]
        if not hit:
            continue
        # URL 规则（入口链接独立解析）：逐条命中种子一条，按 URL 精确命中、保留行为键。
        rules.extend(_url_override_rules(ds, hit))
        # 域名规则（站点解析默认）：该站全部种子的兜底，只带结构键（行为键多站路径读 base parse）。
        parse_default = ds.get("parse_default")
        merged = copy.deepcopy(parse_default) if isinstance(parse_default, dict) and parse_default else {}
        for k in _RUNTIME_ONLY_PARSE_KEYS:
            merged.pop(k, None)
        if merged:
            rules.append({"domains": domains, "parse": merged})
    if rules:
        source["parse_rules"] = rules


def effective_source(source: dict, tenant_id: str) -> dict:
    """把「存储源」合并成「运行源」（B 轮唯一 merge 点，幂等）。

    - 无归属（data_source_id 空）→ 传输/凭据全部深拷贝原样（源级 cs.fetch 现状，部分上收口径）；
      **台账接管是显式标记专属（v0.54）**：仅 `parse_from_ledger=true` 的跨站装配源（list_page）
      才按种子域名用当前站点台账实时重算 parse_rules（见 _apply_ledger_rules）；手配源
      （标记缺省/false）台账完全不参与，parse_rules 运行期恒为 []（**含清空存量域名命中快照**）；
    - 已归属 → 传输字段 + user_agent 覆盖自站点 access（缺块 → DEFAULT_ACCESS 默认档），
      allowed_domains 覆盖为站点抓取授权范围（见 security.site_fetch_scope——存储快照仅为历史，
      运行期以站点实时范围为权威；站点开「不限制域名」→ 显式清空为空列表 = 引擎全放行）；
      会话凭据（cookies/login/headers）保留源级；health.paused 中 → 翻译成
      `out['anti_crawl']`（cs anti_crawl 本身不被改动）；
      **parse 解析默认：台账 > 源级**（v0.49.1 定稿顺序，取代 v0.49 的「空值填充」）——按键**无条件**
      覆盖：入口链接 override（该 url 作为源种子且行带 parse_override，最高）> 站点 parse_default >
      采集源 parse（最低，只在某键台账两层都没声明时保留源值）。台账层声明式：结构键
      （正文/标题/列表）+ 抓取行为键（max_pages 正整数 / include_title·include_content 真布尔，
      v0.50 起可声明，absent=不覆盖）都按此合并；站点配一次解析默认，归属源全部接管，源级不再能
      压制台账；单栏想特殊 = 配那条入口的 override。fields 例外：源级自写 fields 不被台账整表覆盖
      （台账 fields 仅在源级 fields 为空时补入——源级自写的以源为准，不整表强盖）。多 seed 命中
      >1 种不同 override → WARN 回退站点默认。只作用于运行源，持久化仍是存储源 parse。
    - 站点已删除（悬链）→ 原样返回（保守放行，等价无归属）。

    只供「运行/探测/闸」使用；持久化/落库/漂移/告警/快照必须用原存储源
    （否则快照会把站点档烘焙进 cs 配置）。
    """
    out = copy.deepcopy(source)
    dsi = (source.get("data_source_id") or "").strip()
    if not dsi:
        # 无归属源分两类（v0.54：接管的触发条件从「种子域名命中」改为**显式标记**）：
        #   - parse_from_ledger=true（装配源，仅装配屏/回填脚本置位）→ 按种子域名实时烘 parse_rules，
        #     站点台账是解析唯一事实源，站点改了即时生效（无需手动刷新/重建源）；
        #   - 缺省/false（手配源）→ 台账**完全不参与**。必须显式清空 parse_rules 而非只跳过重算：
        #     engine._rules_of 与 compliance._check_selector 都直读该键（前者合并、后者据此跳过
        #     per-site 选择器采样），存量库里可能残留旧的域名命中快照——留着会出现「合规按快照跳过
        #     探测、运行时却已不合并」的口径打架。在唯一 merge 点统一决定，六条路径自动一致。
        if out.get("parse_from_ledger"):
            _apply_ledger_rules(out, tenant_id)
        else:
            out["parse_rules"] = []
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
    #
    # ⚠️ 开了「不限制域名」必须**显式清空**，不能靠 `if scope:` 跳过：存储快照是开关之前那次
    # 提交强置的收紧值（routes._resolve_data_source_link），跳过就等于继续拿旧快照当权威 ——
    # 开关只对新源生效、对已审批的存量源无声失效，正是最难查的半生效。空列表 = 引擎
    # `_allowed` 全放行（见 security.scope_allows 的口径说明）。
    if (ds or {}).get("unrestricted_domains"):
        out["allowed_domains"] = []
    else:
        scope = site_fetch_scope(ds)
        if scope:
            out["allowed_domains"] = scope
    # 「自动识别附件」（站点级布尔，默认关）：**必须在这里显式拷到运行源上** —— 本函数的
    # 自动合并只有 _TRANSPORT_KEYS / user_agent / allowed_domains / parse / parse_rules / anti_crawl，
    # 别的一律不流动。漏了这一句，开关存了、UI 显示了、引擎读到的永远是 None = **开关全程空转**
    # （同 unrestricted_domains 上方那段注释的教训，是本次头号静默半失效）。
    if (ds or {}).get("auto_attachment"):
        out["auto_attachment"] = True
    # 站点/入口链接级解析，按键**无条件**覆盖源级（v0.49.1 语义倒置：台账 > 源级）。
    # 优先级：url override（该入口链接自带的独立解析）> 站点 parse_default > 采集源 parse。
    # v0.58 起两级**分开落地**（此前 override 也摊平进 parse → 粒度错配，见 _url_override_rules）：
    #   - 站点 parse_default：摊平进 out["parse"]（它本就是「本站全部种子的兜底」），逐键记 _parse_from；
    #   - 入口链接 override：发 **URL 规则**进 out["parse_rules"]，只作用于**那条种子及其详情页**
    #     （引擎按 URL 精确命中；详情页继承发现它的种子，见 engine detail_parse）。
    #   fields 例外：台账的 fields 只在源级 fields 为空时补入，不整表覆盖（源级自写优先）。
    #   行为键同结构键并入：max_pages/include_title/include_content 一经台账声明（max_pages int、
    #   include 真布尔），源级同键被接管——台账层不声明（absent）的键源级照旧，声明式不强制。
    # 归属判定 = 源 seeds 与 ds.urls[].url 精确相等（trim 后，同 _url_refs 口径）。
    # 覆盖面只在此运行产物，快照/持久化仍写存储源 parse（不把站点档烘焙进 cs 配置）。
    parse_default = ds.get("parse_default")
    merged = copy.deepcopy(parse_default) if isinstance(parse_default, dict) and parse_default else {}
    seeds = [s for s in (source.get("seeds") or []) if isinstance(s, str) and s.strip()]
    url_rules = _url_override_rules(ds, seeds)
    if merged:
        parse = out.get("parse")
        if not isinstance(parse, dict):
            parse = {}
            out["parse"] = parse
        # 出处痕迹（v0.54）：本分支把站点默认静默并进 out["parse"]，引擎看到的 rules 是空的 →
        # 诊断面板会把台账来的值错标成「源级配置」。逐键记下真出处供 engine._note_parse_used 用。
        prov_keys: dict[str, str] = {}
        for k, dv in merged.items():
            if k == "fields" and isinstance(parse.get("fields"), list) and parse["fields"]:
                continue  # fields 源级已自写 → 不被台账整表覆盖（见上注释）
            parse[k] = copy.deepcopy(dv)
            prov_keys[k] = "site"
        if prov_keys:
            out["_parse_from"] = {"site": ds.get("name") or ds.get("id") or "", "keys": prov_keys}
    # URL 规则在域名规则之前（引擎两趟匹配本就不看次序，此处仅为可读性）。归属源的 URL 规则**恒由
    # 台账实时重算**，故存量里的 URL 规则一律丢弃（否则对已生效源再调一次 effective_source 会叠加
    # 重复规则 → 非幂等，见 test_idempotent_with_override）；存量**域名规则**保留（理论上是装配源
    # 产物，对本源通常无意义，但不静默丢弃 —— 只有它域名命中另一站时才可能生效）。
    _stored = out.get("parse_rules")
    if url_rules or isinstance(_stored, list):
        # 源级本就无 parse_rules 键且本分支也没产出 URL 规则 → 不凭空补键（保持「无该键」的事实）
        _keep = ([r for r in _stored if isinstance(r, dict) and r.get("domains")]
                 if isinstance(_stored, list) else [])
        out["parse_rules"] = url_rules + _keep
    health = access.get("health")
    if isinstance(health, dict) and site_health_paused(health):
        out["anti_crawl"] = _health_to_anti_crawl(health)
    return out


def _list_pages_default() -> int:
    """全局列表页预算默认值（源级未设 max_pages 时的生效值）。

    函数内 import engine：engine 顶层反向 import 本模块（effective_source），模块顶 import 会成环
    —— 与既有 `get_data_source_store()` 惰性 import 同法。
    """
    from .engine import resolve_list_pages
    return resolve_list_pages({})


def runtime_parse_display(source: dict, tenant_id: str) -> dict:
    """采集源详情只读回显：这个源**运行时实际用**的解析配置 + 逐键出处。

    不是新口径 —— 内部直接调 effective_source（唯一 merge 点）再投影，保证与 runner / preview /
    compliance / 抽取联动看到的完全一致；本函数只读，不落库不回写（存储源 parse 仍是快照事实源，
    与 site_transport_display 的定位一致）。

    返回 `mode` 三态（前端据此分支渲染）：
    - `"site"`   归属源且站点在册：`parse` = 站点 parse_default ∪ 源级（按键覆盖源级）；
      `from` 逐键给 `"site"`（**空字典是完全合法的常态** —— 该站点没配解析默认 → 生效值就是源级），
      不可据 `from` 空反推「非归属源」；另有 `url_rules` = 该源各入口链接的**独立解析覆盖**
      （v0.58 起不再摊平进 `parse`，而是按 URL 精确作用于那一条种子及其同站详情页）；
    - `"ledger"` 跨站装配源（parse_from_ledger）：`rules` = 按当下台账重算的按域名规则（重算为空时即
      装配时落库的快照，两种情况都是真正生效的；只含结构键，行为键被 _apply_ledger_rules 剥除）；
    - `"source"` 手配源 / **悬链源**（站点已删，运行期按无归属放行）。

    **mode 不按 `_parse_from` 判**：该痕迹只在台账真声明了键时才写（effective_source 内 prov_keys 空则
    不写），归属源 + 站点未配解析时它同样缺席 —— 那种情形仍是 site 分支（要提示「站点未声明，按源级
    生效」），而不是被误标成手配源。故改用「data_source_id 非空 + 站点查得到」。

    另带 `list_pages_default`：max_pages 的全局默认取自 settings（crawl_list_pages_default，可配），
    前端不该镜像常量（会漂），由后端下发供其判断「源级 max_pages 是否只是默认值」。
    """
    eff = effective_source(source, tenant_id)
    lpd = _list_pages_default()
    dsi = (source.get("data_source_id") or "").strip()
    if dsi:
        from .data_source_store import get_data_source_store
        ds = get_data_source_store().get(tenant_id, dsi)
        if ds is not None:
            return {
                "mode": "site",
                "site": ds.get("name") or ds.get("id") or "",
                "parse": eff.get("parse") or {},
                "from": (eff.get("_parse_from") or {}).get("keys") or {},
                # v0.58：入口链接独立解析（URL 规则）不再摊平进 parse，单独回传 —— 详情页解析卡按
                # 「入口链接」分组展示，与运行时（引擎按 URL 精确命中）同口径。
                "url_rules": [r for r in (eff.get("parse_rules") or [])
                              if isinstance(r, dict) and r.get("urls")],
                "list_pages_default": lpd,
            }
        # 悬链：站点已删 → 与 effective_source 的保守放行一致，按源级展示
    if source.get("parse_from_ledger"):
        return {"mode": "ledger", "rules": eff.get("parse_rules") or [], "list_pages_default": lpd}
    return {"mode": "source", "parse": eff.get("parse") or {}, "list_pages_default": lpd}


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
