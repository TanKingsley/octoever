"""采集源自动合规检查器 —— 提交审核时同步运行（带超时）。

检查项（任一失败 → rejected，带原因与明细供超管审阅）：
（整体超时由调用方 `asyncio.wait_for(..., timeout=crawl_auto_check_timeout_seconds)` 兜底，
超时按「检查未通过」拒审——站点慢/挂起时不让提交请求无限悬挂。）
1. 结构校验（无网络）：seeds 非空且 http(s)；allowed_domains 可留空（=不限域名），非空时 seeds 域名 ⊆ allowed_domains
2. robots.txt：GET {origin}/robots.txt，解析 User-agent 组的 Disallow，按路径前缀匹配检查每个 seed
3. 可达性：GET 每个 seed（前 _MAX_PROBE 个），期望 2xx / 3xx
4. 选择器命中（type=list_page 且 parse.selector 非空）：抓样本页，lxml.cssselect 命中 ≥1

网络请求经 fetcher 注入（默认 httpx），测试可换桩。返回:
{"ok": bool, "items": [{"name", "ok", "detail"}], "reject_reason": str}
"""

from __future__ import annotations

import logging
import urllib.parse

from .robots import origin_of, parse_robots, robots_allows
from .security import extract_host, find_blacklisted, host_in_allowed
from .ua import DEFAULT_UA  # 默认 UA 唯一事实源（真实浏览器 UA）

logger = logging.getLogger(__name__)

_MAX_PROBE = 5  # 可达性探测的种子数上限，控制单次提交的等待时间
_UA_DEFAULT = DEFAULT_UA  # 探测默认 = 真实浏览器 UA（ua.py）


async def _httpx_fetcher(url: str, *, timeout: float, user_agent: str,
                         proxy: str = "", cookies: dict | None = None,
                         headers: dict | None = None) -> tuple[int, str]:
    """默认抓取器：httpx 跟随重定向，返回 (status, body)。

    proxy/cookies/headers 从采集源 fetch 配置透传（P2-② 反爬 + 1.1 请求头）：
    需代理/Cookie/自定义头才可达的源，自动合规检查与运行时抓取走同一通道，
    避免「检查拒掉但运行能通」的自相矛盾。
    """
    import httpx

    async with httpx.AsyncClient(
        follow_redirects=True, timeout=timeout,
        headers={"User-Agent": user_agent, "Accept-Language": "zh-CN,zh;q=0.9"},
        proxy=proxy or None,
    ) as client:
        req_headers: dict[str, str] = {}
        cookie = "; ".join(f"{k}={v}" for k, v in (cookies or {}).items() if v is not None)
        if cookie:
            req_headers["Cookie"] = cookie
        for k, v in (headers or {}).items():
            if v is not None:
                req_headers[k] = str(v)
        resp = await client.get(url, headers=req_headers)
        return resp.status_code, resp.text


def _structural_check(source: dict) -> tuple[bool, str]:
    """结构校验（无网络）。返回 (ok, detail)。"""
    name = (source.get("name") or "").strip()
    if not name:
        return False, "名称不能为空"
    seeds = [s for s in source.get("seeds") or [] if s]
    allowed = [d for d in source.get("allowed_domains") or [] if str(d).strip()]
    if not seeds:
        return False, "未提供种子 URL（seeds）"
    bad = [s for s in seeds if not s.startswith(("http://", "https://"))]
    if bad:
        return False, f"种子 URL 必须为 http(s): {', '.join(bad[:2])}"
    # 授权域名留空 = 不限制域名；非空时种子域名 ⊆ 授权域名（子域同判 + 支持填完整 URL 归一化裸域名）
    if allowed:
        outside = [s for s in seeds if not host_in_allowed(extract_host(s), allowed)]
        if outside:
            return False, f"种子域名不在授权名单内: {', '.join(outside[:2])}"
    return True, "结构校验通过"


async def _robots_check(source: dict, fetcher, timeout: float, ua: str) -> tuple[bool, str]:
    """robots.txt 检查。返回 (ok, detail)。"""
    seeds = [s for s in source.get("seeds") or [] if s]
    origins: dict[str, dict[str, list[tuple[str, str]]]] = {}
    for seed in seeds:
        origin = origin_of(seed)
        if origin in origins:
            continue
        try:
            status, body = await fetcher(
                origin.rstrip("/") + "/robots.txt", timeout=timeout, user_agent=ua,
            )
        except Exception as e:
            return False, f"无法访问 {origin}/robots.txt（{type(e).__name__}）——无法确认 robots 协议合规"
        if status >= 400:
            # 404/403 → 无 robots 或禁止抓取 robots；403 视为站点禁止爬虫访问，从严拒绝
            if status in (401, 403):
                return False, f"{origin}/robots.txt 返回 {status}，站点可能禁止爬虫访问"
            origins[origin] = {}  # 404 视为无限制
        else:
            origins[origin] = parse_robots(body)
    for seed in seeds:
        origin = origin_of(seed)
        rules = origins.get(origin, {})
        # 取 "*" 组；无 "*" 组时若只定义了特定 UA 则视为未覆盖 → 允许
        agent_rules = rules.get("*", [])
        if agent_rules and not robots_allows(urllib.parse.urlparse(seed).path or "/", agent_rules):
            return False, f"robots.txt 禁止抓取: {seed}"
    return True, "robots.txt 校验通过"


async def _reachability_check(source: dict, fetcher, timeout: float, ua: str) -> tuple[bool, str]:
    """种子可达性。返回 (ok, detail)。"""
    seeds = [s for s in source.get("seeds") or [] if s][:_MAX_PROBE]
    fails: list[str] = []
    for seed in seeds:
        try:
            status, _ = await fetcher(seed, timeout=timeout, user_agent=ua)
            if not (200 <= status < 400):
                fails.append(f"{seed} → HTTP {status}")
        except Exception as e:
            fails.append(f"{seed} → {type(e).__name__}")
    if fails:
        return False, "可达性失败: " + "; ".join(fails[:3])
    return True, f"可达性通过（探测 {len(seeds)} 个种子）"


async def _selector_check(source: dict, fetcher, timeout: float, ua: str) -> tuple[bool, str]:
    """选择器命中检查（list_page + 配了条目选择器或 JSON 列表 data_path 才执行）。返回 (ok, detail)。

    与运行时同口径：列表源为 HTML 时按条目选择器 (CSS/XPath) 验命中；为 JSON 接口时按
    data_path/url_field 验能否抽到条目 URL（B5：探测侧不渲染、仅 http 级——JS 渲染源此检查从窄）。
    """
    parse_cfg = source.get("parse") or {}
    selector = (parse_cfg.get("selector") or "").strip()
    data_path = (parse_cfg.get("data_path") or "").strip()
    url_field = (parse_cfg.get("url_field") or "").strip() or "url"
    html_under_json = parse_cfg.get("html_under_json") is True  # data_path 落点是 HTML 字符串 → selector 二次抽链
    # 跨站规则源（v0.49）：列表选择器/JSON 路径落在各归属站的 parse_default，base parse 常空或只对应
    # 单站 —— 用单一 base 对全部种子采样必把异构站判 0 命中误拒。有真实规则条目 → 跳过此 per-site
    # 判段（结构/robots/可达性等安全检查照常），命中改由引擎运行时按 URL 归属验证。
    rules = source.get("parse_rules")
    if isinstance(rules, list) and any(
            isinstance(r, dict) and r.get("domains") and isinstance(r.get("parse"), dict) for r in rules):
        return True, "跳过（跨站规则源：列表解析在各站点默认中，运行时按 URL 归属逐站命中）"
    if source.get("type") != "list_page" or not (selector or data_path):
        return True, "跳过（非列表页或无选择器/JSON 路径配置）"
    seeds = [s for s in source.get("seeds") or [] if s][:_MAX_PROBE]
    for seed in seeds:
        try:
            status, body = await fetcher(seed, timeout=timeout, user_agent=ua)
            if status >= 400:
                return False, f"选择器探测页返回 HTTP {status}: {seed}"
            if not body:
                return False, f"选择器探测页为空: {seed}"
            use_json = bool(data_path) or body.lstrip().startswith(("{", "["))
            if use_json:
                if html_under_json and data_path:
                    # JSON 壳裹 HTML（异步 CMS 列表）：与运行时同口径——data_path 字段作 HTML、selector 二次抽链
                    from .parser import extract_links_from_json_html

                    urls = extract_links_from_json_html(body, data_path=data_path, selector=selector)
                    if urls:
                        return True, f"列表接口命中 {len(urls)} 个条目（{seed}）"
                    what = f"data_path=`{data_path}` selector=`{selector or '（未填）'}`（html_under_json：该字段应为 HTML 片段）"
                    return False, f"列表接口 `{seed}` 未抽到条目（{what}）——路径/选择器可能不匹配或接口结构变动"
                from .parser import extract_urls_from_json  # 与运行时同口径（JSON 列表抽条目 URL）

                urls = extract_urls_from_json(body, data_path=data_path, url_field=url_field)
                if urls:
                    return True, f"列表接口命中 {len(urls)} 个条目（{seed}）"
                what = f"data_path=`{data_path or '根（响应须为数组）'}` url_field=`{url_field}`"
                return False, f"列表接口 `{seed}` 未返回可用条目（{what}）——路径/字段名可能不匹配或接口结构变动"
            from lxml import html as _html

            from .parser import _select  # B5：复用运行时选择器口径（CSS / XPath 同判）

            doc = _html.fromstring(body)
            hits = _select(doc, selector)  # _select 内部兜底异常返回 []（与运行时同语义）
            if hits:
                return True, f"选择器命中 {len(hits)} 个元素（{seed}）"
            return False, f"选择器 `{selector}` 未命中任何元素（{seed}）——站点可能改版或配置有误"
        except Exception as e:
            return False, f"选择器探测页抓取失败: {type(e).__name__}"
    return False, "选择器命中检查未执行（无可用种子）"


async def run_auto_check(source: dict, fetcher=None) -> dict:
    """执行全部合规检查，返回结果 dict。fetcher 默认 httpx，测试可注入桩。

    任何一项失败 → ok=False + reject_reason（首个失败项的原因）。
    """
    fetch_cfg = source.get("fetch") or {}
    timeout = float(fetch_cfg.get("timeout", 15) or 15)
    ua = (source.get("user_agent") or _UA_DEFAULT).strip()
    # 全局域名黑名单：目标命中黑名单 → 直接拒绝（探测都不发，避免对黑名单域产生任何请求）
    bad = find_blacklisted(source.get("seeds")) + find_blacklisted(source.get("allowed_domains"))
    if bad:
        reason = "采集目标命中全局域名黑名单：" + "、".join(bad[:3])
        return {"ok": False, "items": [{"name": "全局域名黑名单", "ok": False, "detail": reason}],
                "reject_reason": reason}
    # P2-② 反爬 + 1.1 请求头：探测与运行时同通道（代理池首项 + 静态 Cookie + 自定义头）；render 源探测仍 http 级
    probe_proxies = [p for p in (fetch_cfg.get("proxies") or []) if isinstance(p, str) and p.strip()]
    probe_proxy = (fetch_cfg.get("proxy") or "").strip() or (probe_proxies[0] if probe_proxies else "")
    probe_cookies = fetch_cfg.get("cookies") if isinstance(fetch_cfg.get("cookies"), dict) else None
    probe_headers = fetch_cfg.get("headers") if isinstance(fetch_cfg.get("headers"), dict) else None
    if fetcher is None:
        fetcher = lambda url, *, timeout, user_agent: _httpx_fetcher(  # noqa: E731
            url, timeout=timeout, user_agent=user_agent, proxy=probe_proxy,
            cookies=probe_cookies, headers=probe_headers)

    items: list[dict] = []

    # 1. 结构
    ok, detail = _structural_check(source)
    items.append({"name": "结构校验", "ok": ok, "detail": detail})
    if not ok:
        return {"ok": False, "items": items, "reject_reason": detail}

    # 2. robots
    ok, detail = await _robots_check(source, fetcher, timeout, ua)
    items.append({"name": "robots.txt", "ok": ok, "detail": detail})
    if not ok:
        return {"ok": False, "items": items, "reject_reason": detail}

    # 3. 可达性
    ok, detail = await _reachability_check(source, fetcher, timeout, ua)
    items.append({"name": "种子可达性", "ok": ok, "detail": detail})
    if not ok:
        return {"ok": False, "items": items, "reject_reason": detail}

    # 4. 选择器命中
    ok, detail = await _selector_check(source, fetcher, timeout, ua)
    items.append({"name": "选择器命中", "ok": ok, "detail": detail})
    if not ok:
        return {"ok": False, "items": items, "reject_reason": detail}

    return {"ok": True, "items": items, "reject_reason": ""}
