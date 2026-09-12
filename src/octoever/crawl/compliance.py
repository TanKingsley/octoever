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

from .fetcher import http_status_label
from .robots import origin_of, parse_robots, robots_allows
from .security import extract_host, find_blacklisted, host_in_allowed
from .ua import DEFAULT_UA  # 默认 UA 唯一事实源（真实浏览器 UA）

logger = logging.getLogger(__name__)

_MAX_PROBE = 5  # 可达性探测的种子数上限，控制单次提交的等待时间
_UA_DEFAULT = DEFAULT_UA  # 探测默认 = 真实浏览器 UA（ua.py）


async def _httpx_fetcher(url: str, *, timeout: float, user_agent: str,
                         proxy: str = "", cookies: dict | None = None,
                         headers: dict | None = None,
                         legacy_tls: bool = False,
                         method: str = "GET", body: str | None = None) -> tuple[int, str]:
    """默认抓取器：httpx 跟随重定向，返回 (status, body)。

    proxy/cookies/headers/legacy_tls 从采集源 fetch 配置透传（P2-② 反爬 + 1.1 请求头）：
    需代理/Cookie/自定义头/TLS 兼容才可达的源，自动合规检查与运行时抓取走同一通道，
    避免「检查拒掉但运行能通」的自相矛盾 —— legacy_tls 尤其如此：不同步的话，
    开了开关的源仍会在自动检查被判不可达，**批不下来，开关等于白开**。

    `method` / `body`（v0.67 直连 POST 列表接口）同理：**只答 POST 的接口被 GET 探 → 405/404
    → 判不可达 → 源批不下来**，与 legacy_tls 完全同形。形参带默认值，故既有桩与调用零改动。
    Content-Type 的默认与覆盖规则与 `fetcher._http_fetch` 同口径（用户声明优先）。
    """
    import httpx

    from .fetcher import _POST_CONTENT_TYPE, _legacy_tls_context
    tls_kw = {"verify": _legacy_tls_context()} if legacy_tls else {}
    if method.upper() == "POST" and not any(str(k).lower() == "content-type" for k in (headers or {})):
        request_ct = _POST_CONTENT_TYPE
    else:
        request_ct = ""
    async with httpx.AsyncClient(
        follow_redirects=True, timeout=timeout,
        headers={"User-Agent": user_agent, "Accept-Language": "zh-CN,zh;q=0.9"},
        proxy=proxy or None,
        **tls_kw,
    ) as client:
        req_headers: dict[str, str] = {}
        cookie = "; ".join(f"{k}={v}" for k, v in (cookies or {}).items() if v is not None)
        if cookie:
            req_headers["Cookie"] = cookie
        for k, v in (headers or {}).items():
            if v is not None:
                req_headers[k] = str(v)
        if request_ct:
            req_headers.setdefault("Content-Type", request_ct)
        if method.upper() == "POST":
            resp = await client.post(url, headers=req_headers, content=(body or "").encode("utf-8"))
        else:
            resp = await client.get(url, headers=req_headers)
        return resp.status_code, resp.text


def _post_probe_of(source: dict, seed: str) -> tuple[str, str] | None:
    """该种子是否声明了 POST 直连 → `("POST", 第 1 页请求体)`；否则 None（v0.67）。

    与运行时**同一判据**（`engine.resolve_post_request`）+ **同一解析分层**（`_resolve_parse_for`：
    入口链接 override > 站点默认 > 源级）—— 探针自己拼一份就会漂移，而漂移的后果正是
    「引擎抓得到、审批永远过不了」。页码取第 1 页：可达性与选择器探测都只需要一个能返回数据的样本。
    """
    if (source.get("type") or "") != "list_page":
        return None
    from .engine import (_has_page_placeholder, _render_body_page,
                         _resolve_parse_for, resolve_post_request)
    raw_rules = source.get("parse_rules")
    rules = raw_rules if isinstance(raw_rules, list) else []
    eff = _resolve_parse_for(seed, source.get("parse") or {}, rules)
    req = resolve_post_request(eff)
    if req is None:
        return None
    _method, body_tpl = req
    if not _has_page_placeholder(body_tpl):
        return req
    # 用 body 版求值（允许 0）：0-based 接口的 `{n-1}` 在第 1 页求值出 0，用 _render_page 会返回
    # 空串 → 探针判「未声明」→ 退回 GET 探 → 判不可达 → **又批不下来**（本函数就是为了防这个）。
    rendered = _render_body_page(body_tpl, 1)
    return ("POST", rendered) if rendered else None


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
            post = _post_probe_of(source, seed)
            if post is None:
                status, _ = await fetcher(seed, timeout=timeout, user_agent=ua)
            else:
                # 只答 POST 的接口必须用 POST 探：GET 探恒 405/404 → 判不可达 → 批不下来
                status, _ = await fetcher(seed, timeout=timeout, user_agent=ua,
                                          method=post[0], body=post[1])
            if not (200 <= status < 400):
                fails.append(f"{seed} → {http_status_label(status)}")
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
    # 渲染方式（与引擎同源）：浏览器渲染源本检查就从窄（探测侧不渲染），Jpage 派生同样不适用
    render = str((source.get("fetch") or {}).get("render") or "").strip()
    raw_rules = source.get("parse_rules")
    rules = raw_rules if isinstance(raw_rules, list) else []
    url_rules = [r for r in rules if isinstance(r, dict) and r.get("urls")]
    domain_rules = [r for r in rules if isinstance(r, dict) and r.get("domains")]
    # 跨站规则源（v0.49）：列表选择器/JSON 路径落在各归属站的 parse_default，base parse 常空或只对应
    # 单站 —— 用单一 base 对全部种子采样必把异构站判 0 命中误拒。**纯域名规则**源维持跳过此 per-site
    # 判段（结构/robots/可达性等安全检查照常），命中改由引擎运行时按 URL 归属验证。
    # 但含 **URL 规则**（v0.58 入口链接独立解析）时不能跳 —— 那恰恰是「同域名不同栏目各按各的模板」
    # 唯一能验的判据（湖北 gat.hubei.gov.cn：JSON 栏目 + HTML 栏目同域名），跳过即失明。
    if domain_rules and not url_rules:
        return True, "跳过（跨站规则源：列表解析在各站点默认中，运行时按 URL 归属逐站命中）"
    if source.get("type") != "list_page":
        return True, "跳过（非列表页或无选择器/JSON 路径配置）"
    seeds = [s for s in source.get("seeds") or [] if s][:_MAX_PROBE]
    from .engine import _resolve_parse_for  # 懒导入（避免与 engine 的导入环）

    probed = 0
    for seed in seeds:
        # 逐种子取**该条 URL 的**生效解析（URL 规则 > 域名规则 > 源级）：不再拿单一 base 采样全部种子
        eff = _resolve_parse_for(seed, parse_cfg, rules)
        selector = (eff.get("selector") or "").strip()
        data_path = (eff.get("data_path") or "").strip()
        url_field = (eff.get("url_field") or "").strip() or "url"
        html_under_json = eff.get("html_under_json") is True  # data_path 落点是 HTML 字符串 → selector 二次抽链
        if not (selector or data_path):
            continue  # 该种子未配列表解析 → 无判据（同旧「无选择器/JSON 路径」豁免）
        probed += 1
        try:
            post = _post_probe_of(source, seed)
            if post is None:
                status, body = await fetcher(seed, timeout=timeout, user_agent=ua)
            else:
                # 同可达性：POST-only 接口用 GET 探必空手 → 「选择器未命中任何元素」误拒
                status, body = await fetcher(seed, timeout=timeout, user_agent=ua,
                                             method=post[0], body=post[1])
            if status >= 400:
                return False, f"选择器探测页返回 {http_status_label(status)}: {seed}"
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

            # Jpage 内嵌 XML 列表：必须与引擎同口径先派生虚拟列表文档，否则「引擎抓得到、
            # 审批永远过不了」（Jpage 栏目页原 HTML 里没有列表 DOM → 选择器恒 0 命中 → rejected）。
            # 条件与引擎 _list_extract_body 严格一致：仅静态、仅非 off。
            probe_body = body
            if not render and str(eff.get("embedded_list") or "auto").strip().lower() != "off":
                from .jpage import extract_embedded_list

                virtual, _jinfo = extract_embedded_list(body)
                if virtual:
                    probe_body = virtual
            doc = _html.fromstring(probe_body)
            hits = _select(doc, selector)  # _select 内部兜底异常返回 []（与运行时同语义）
            if hits:
                jp = "（Jpage 内嵌列表派生文档）" if probe_body is not body else ""
                return True, f"选择器命中 {len(hits)} 个元素{jp}（{seed}）"
            return False, f"选择器 `{selector}` 未命中任何元素（{seed}）——站点可能改版或配置有误"
        except Exception as e:
            return False, f"选择器探测页抓取失败: {type(e).__name__}"
    if not seeds:
        return False, "选择器命中检查未执行（无可用种子）"
    # 走到这里说明每条种子都无列表解析判据（probed==0）—— 同旧「无选择器/JSON 路径」豁免
    return True, "跳过（非列表页或无选择器/JSON 路径配置）"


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
    probe_legacy_tls = bool(fetch_cfg.get("legacy_tls"))
    if fetcher is None:
        # `method`/`body` 必须透传（v0.67）：POST 直连种子会带这对 kwarg 调进来，不收就是
        # **TypeError → 探测直接炸**。这正是「只在显式非默认路径多传 kwarg」纪律的另一面 ——
        # 判据在 `_post_probe_of`（未声明 POST 时一个 kwarg 都不多传），所以注入桩不受影响。
        fetcher = lambda url, *, timeout, user_agent, method="GET", body=None: _httpx_fetcher(  # noqa: E731
            url, timeout=timeout, user_agent=user_agent, proxy=probe_proxy,
            cookies=probe_cookies, headers=probe_headers, legacy_tls=probe_legacy_tls,
            method=method, body=body)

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
