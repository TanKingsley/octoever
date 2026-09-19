"""采集源自动合规检查器 —— 提交审核时同步运行（带超时）。

检查项（任一失败 → rejected，带原因与明细供超管审阅）：
（整体超时由调用方 `asyncio.wait_for(..., timeout=crawl_auto_check_timeout_seconds)` 兜底，
超时按「检查未通过」拒审——站点慢/挂起时不让提交请求无限悬挂。）
1. 结构校验（无网络）：seeds 非空且 http(s)；allowed_domains 可留空（=不限域名），非空时 seeds 域名 ⊆ allowed_domains
2. 配置自检（无网络）：把**纯配置就能判定的静默坑**提前到提交时暴露 —— 分页模板展开不出页
   （复用 `pagination_lint.explain_pagination`，唯一实现）、`fetch.render` 拼写错、`render_scope` 悬空
3. robots.txt：GET {origin}/robots.txt，解析 User-agent 组的 Disallow，按路径前缀匹配检查每个 seed；
   `respect_robots` 为假时**整项跳过**（提交人显式关闭 —— 与运行时 engine 同一个开关，两处口径必须一致）
4. 可达性：GET 每个 seed（前 _MAX_PROBE 个），期望 2xx / 3xx
5. 选择器命中（type=list_page 且 parse.selector 非空）：抓样本页，lxml.cssselect 命中 ≥1

**不只报第一个错**（2026-09-14）：1、2 是硬闸（无网/无种子则后续无从谈起），其余三项**全部执行**后
把失败项汇总进 `reject_reason`（`共 N 项未通过：…`）—— 一次提交把所有该修的都修完，不必「改一条、
重提一次、再被下一个拒」。唯一的例外：种子**全部**不可达时跳过选择器探测（站点整体不通，再烧
N 次超时只是重复同一个结论），该项记「跳过（种子全不可达）」。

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


def _config_check(source: dict) -> tuple[bool, str]:
    """配置自检（**零 IO**）：纯配置就能判定必然出问题的几处，提前到提交时暴露。

    这里收的都是**已经能确定**的配置错误（不是猜测），三类各有一个真实事故背景：

    1. **分页模板展开不出页** —— `{n}` 单独成串会被引擎当 paramJson 解析失败 → **静默不翻页**
       （只抓种子页且零提示）。判据走 `pagination_lint.explain_pagination`（引擎展开的唯一解释器），
       **逐种子取生效解析**（`_resolve_parse_for`：入口链接 override > 域名规则 > 源级），
       与运行时同一分层 —— 自己拼一份合并逻辑就会漂移。
       注意 `ok=True` 的那几种「正常情况」（模板留空 = 单页、预算=1、follow 选择器）不拦。
    2. **`fetch.render` 拼写错** —— 写侧**没有白名单**（只 strip），引擎判据是 `bool(render)`（非空即真）、
       而试抓预览是 `== "playwright"` 精确比对。于是 `palywright` 会「真开浏览器渲染、预览却不渲染」，
       症状是「预览 0 命中、实跑有产出」——两个都静默，只能在这里点破。
    3. **`render_scope` 悬空** —— 设了 `list_only` 却没开渲染：没开渲染就不会渲染任何页，
       该设置纯属无效。用户以为「只渲染列表页」，实际是「什么都不渲染」。
    4. **链接正则配置不可用**（v0.85 `link_url_regex` + `link_url_template`）—— 半配对 / 编译不过 /
       捕获组数不对 / 模板缺 `{1}` / 模板是裸相对，五种都会让引擎**静默退回普通抽取**。判据走
       `parser.link_url_verdict`，与运行时同一份实现；**「配了但一个都没命中」不在这里判** ——
       那要真页面，见 `_selector_check`。

    均无网络请求，故它对「站点挂了」的源同样给得出结论（不会被下游掩盖）。
    """
    issues: list[str] = []
    fetch_cfg = source.get("fetch") or {}
    render = str(fetch_cfg.get("render") or "").strip()
    render_scope = str(fetch_cfg.get("render_scope") or "").strip()

    if render and render != "playwright":
        issues.append(
            f"`fetch.render` 的值 `{render}` 不是受支持的后端（只有 `playwright`）："
            f"引擎按「非空即真」判定 → **会真去开浏览器渲染**；而试抓预览按精确串比对 → **不渲染**。"
            f"症状是「预览 0 命中、实跑却有产出」。请改成 `playwright` 或清空"
        )
    if render_scope == "list_only" and not render:
        issues.append(
            "`render_scope=list_only` 但未开渲染 —— 该设置不会生效（没开渲染就不渲染任何页）。"
            "要么把 `fetch.render` 打开，要么把渲染范围清回默认"
        )

    if (source.get("type") or "") == "list_page":
        from .engine import _resolve_parse_for
        from .pagination_lint import explain_pagination
        from .parser import link_url_verdict

        parse_cfg = source.get("parse") or {}
        raw_rules = source.get("parse_rules")
        rules = raw_rules if isinstance(raw_rules, list) else []
        # 按 (模板, 结论) 归并：同一份坏模板常被全部种子共用，逐种子列出来只会把文案撑爆
        # （5 个种子 = 同一段 200 字重复 5 遍），而用户要修的只有那一处模板。
        grouped: dict[tuple[str, str], list[str]] = {}
        link_grouped: dict[tuple[str, str, str], list[str]] = {}
        for seed in [s for s in source.get("seeds") or [] if s][:_MAX_PROBE]:
            eff = _resolve_parse_for(seed, parse_cfg, rules)
            template = (eff.get("pagination") or "").strip()
            if template:
                info = explain_pagination(seed, template, eff.get("max_pages"))
                if info.get("ok") is False:
                    grouped.setdefault((template, str(info.get("message") or "")), []).append(seed)
            # 4. **链接正则配置不可用**（v0.85）—— 判据走 `parser.link_url_verdict`，与运行时
            #    `compile_link_url_regex` **同一份实现**（自己再判一遍必然分叉）。半配对 / 编译不过 /
            #    捕获组数不对 / 模板缺 `{1}` / 模板是裸相对 —— 五种都会让引擎**静默退回普通抽取**，
            #    症状是「配了正则却一条都没多出来」，或更糟「看着通过、抓的全是导航链」。
            lr = (eff.get("link_url_regex") or "").strip()
            lt = (eff.get("link_url_template") or "").strip()
            kind, message = link_url_verdict(lr, lt)
            if kind not in ("empty", "ok"):
                link_grouped.setdefault((lr, lt, message), []).append(seed)
        for (template, message), seeds_hit in grouped.items():
            where = (seeds_hit[0] if len(seeds_hit) == 1
                     else f"{len(seeds_hit)} 个种子（如 {seeds_hit[0]}）")
            issues.append(f"分页模板 `{template}`（{where}）：{message}")
        for (lr, lt, message), seeds_hit in link_grouped.items():
            where = (seeds_hit[0] if len(seeds_hit) == 1
                     else f"{len(seeds_hit)} 个种子（如 {seeds_hit[0]}）")
            issues.append(f"链接正则 `{lr}` / URL 模板 `{lt}`（{where}）：{message}")

    if not issues:
        return True, "配置自检通过"
    # **不带「配置自检未通过：」前缀** —— 明细在 UI 里永远紧挨着「配置自检」这个项名显示
    # （卡片/审批队列/明细弹窗都渲染 items[].name），前缀只会变成「配置自检 —— 配置自检未通过：…」。
    return False, "；".join(issues[:3])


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


async def _reachability_probe(source: dict, fetcher, timeout: float, ua: str) -> tuple[list[str], int]:
    """逐种子探测，返回 `(失败明细, 探测种子数)`。

    拆成 `probe` + `_reach_detail` 两层是为了让调用方能拿到**失败比例**：`run_auto_check` 要靠
    「是否**全部**种子都不可达」决定跳过选择器探测（站点整体不通时再烧 N 次超时只是重复同一结论），
    而那个判断不该靠解析 detail 文案。对外仍以 `_reachability_check` 为准（签名不变）。
    """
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
    return fails, len(seeds)


def _reach_detail(fails: list[str], total: int) -> tuple[bool, str]:
    """可达性明细 → `(ok, detail)`。带上 **失败比例**：`1/5` 与 `5/5` 是两种完全不同的处境。"""
    if fails:
        return False, f"可达性失败（{len(fails)}/{total} 个种子）: " + "; ".join(fails[:3])
    return True, f"可达性通过（探测 {total} 个种子）"


async def _reachability_check(source: dict, fetcher, timeout: float, ua: str) -> tuple[bool, str]:
    """种子可达性。返回 (ok, detail)。"""
    fails, total = await _reachability_probe(source, fetcher, timeout, ua)
    return _reach_detail(fails, total)


def _zero_hit_detail(body: str, selector: str, seed: str, render: str) -> str:
    """列表选择器 0 命中时的**证据**（2026-09-14：不给「站点可能改版或配置有误」这种猜测）。

    样本页 body 已在手上，本函数**零额外请求**。原本文案是两个猜测（改版？配错？），用户既没法
    据此行动、也无法分辨哪一个是；现在改成报**页面上实际有什么**，并优先点破两种最容易被误判的情形：

    - **渲染源**：探测侧走 http 级、从不渲染（`_selector_check` 里 `render` 只用来跳过 Jpage 派生），
      所以必须渲染才有 DOM 的站，这个 0 命中**根本不能作为拒审依据** —— 不说明白就是个假拒绝；
    - 页面上**一个 `<a>` 都没有**：列表多半是运行时生成的（该开渲染）或地址在接口里（该配 data_path）。
    """
    parts = [f"选择器 `{selector}` 未命中任何元素（{seed}）"]
    if render:
        parts.append(
            f"⚠️ 该源开了浏览器渲染（`fetch.render={render}`），但**本检查走 http 级、从不渲染**"
            f"——这个 0 命中**不能证明实跑也 0 命中**，请以试抓预览（会渲染）为准"
        )
    try:
        from lxml import html as _html

        from .engine import _ATTACHMENT_DOC_EXTS, _url_ext, extract_embedded_media

        doc = _html.fromstring(body or "")
        hrefs = [h for h in (a.get("href") or "" for a in doc.xpath("//a")) if h]
        docs = [h for h in hrefs if _url_ext(h) in _ATTACHMENT_DOC_EXTS]
        parts.append(f"样本页实况：{len(doc.xpath('//a'))} 个 `<a>`，其中 {len(docs)} 个指向可解析文档")
        if not hrefs:
            parts.append(
                "页面上一个链接都没有 —— 列表若靠 JS 运行时生成请开渲染；"
                "若地址来自异步接口请改配 `data_path`/`url_field`（选择器在这里用不上）"
            )
        media = extract_embedded_media(body, seed)
        if media:
            parts.append(
                f"另有 {len(media)} 个文档链接只写在页面 JS 的内嵌媒体数组里（附件链路会照收，"
                f"但**列表条目**仍要靠选择器命中）"
            )
    except Exception as e:  # 证据是尽力而为的附加信息，取不到不能反过来把检查搞崩
        parts.append(f"（样本页实况未能统计：{type(e).__name__}）")
    return "；".join(parts)


def _link_url_miss_detail(body: str, selector: str, regex: str) -> str:
    """链接正则 **0 命中** 时的样本证据：选择器命中的元素上真正挂着的那几段属性值。

    只报事实、不猜「正则可能写错了」—— 用户要改的是正则，而「锚点上到底挂着什么」只有页面知道。
    上海政策解读那条：报告 `href=javascript:toXxs('1b89…')` 才是能直接改对正则的证据。
    """
    try:
        from lxml import html as _html

        from .parser import _LINK_URL_ATTRS, _select

        doc = _html.fromstring(body or "")
        vals: list[str] = []
        for el in _select(doc, selector):
            if not callable(getattr(el, "get", None)):
                continue
            for attr in _LINK_URL_ATTRS:
                v = (el.get(attr) or "").strip()
                if v:
                    vals.append(f"{attr}=`{v[:80]}`")
                    break
            if len(vals) >= 3:
                break
        if not vals:
            return "选择器命中的元素上没有任何 href / onclick / data-url 属性（正则无从下手）"
        return ("选择器命中的元素上挂的是 " + "、".join(vals)
                + " —— 正则要能在这几段里搜到，且**恰好用一对括号**把要替换进 URL 的那段括起来")
    except Exception as e:  # 证据是尽力而为的附加信息，取不到不能反过来把检查搞崩
        return f"（样本属性未能统计：{type(e).__name__}）"


def _json_vs_selector_hint(data_path: str, selector: str) -> str:
    """响应是接口数据、源里却只配了列表选择器时的点破文案（广西/吉林那类第一次就能报出来）。"""
    if data_path or not selector:
        return ""
    return (f"；⚠️ 该响应是 JSON/JSONP 接口数据，而源里配的是列表选择器 `{selector}`"
            f"——列表在接口里，应改配 `data_path`/`url_field`（选择器在这条路径上用不上）")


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
    if not seeds:
        return False, "选择器命中检查未执行（无可用种子）"
    from .engine import _resolve_parse_for  # 懒导入（避免与 engine 的导入环）

    # **逐种子收敛成清单，不在第一个坏种子上收摊**（2026-09-14）：多种子源的种子是并列的采样点，
    # 第一个 500 就 return 会让「其余 4 个其实都命中」这条关键信息永远读不到。命中任一即通过
    # （种子健康度由「种子可达性」独立把关，这里只验**配置**能不能用）；全不命中时把每条原因都列出来。
    probed = 0
    fails: list[str] = []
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
                fails.append(f"探测页返回 {http_status_label(status)}（{seed}）")
                continue
            if not body:
                fails.append(f"探测页为空（{seed}）")
                continue
            from .parser import looks_like_json  # 嗅探口径全仓唯一（含 JSONP 壳）

            use_json = bool(data_path) or looks_like_json(body)
            if use_json:
                # 诊断**分档**（2026-09-14 吉林事故）：把「响应根本不是 JSON/JSONP」「data_path 没落到
                # 数组」「数组里没有 url_field」三件事分开讲。折成同一句时用户只能看见「路径/字段名
                # 可能不匹配」，而真正的病因（接口是 JSONP、回调名被当成了字段名）一句都读不到。
                from .parser import _load_json_text, _resolve_json_path

                data = _load_json_text(body)
                if data is None:
                    head = body.lstrip()[:40].replace("\n", " ")
                    fails.append(f"列表接口 `{seed}` 的响应既不是 JSON、也不是 JSONP"
                                 f"（`callback({{...}})`）形态（开头 `{head}`）"
                                 f"——确认填的是接口地址而不是页面地址")
                    continue
                if html_under_json and data_path:
                    # JSON 壳裹 HTML（异步 CMS 列表）：与运行时同口径——data_path 字段作 HTML、selector 二次抽链
                    from .parser import extract_links_from_json_html

                    urls = extract_links_from_json_html(body, data_path=data_path, selector=selector)
                    if urls:
                        return True, f"列表接口命中 {len(urls)} 个条目（{seed}）"
                    what = f"data_path=`{data_path}` selector=`{selector or '（未填）'}`（html_under_json：该字段应为 HTML 片段）"
                    fails.append(f"列表接口 `{seed}` 未抽到条目（{what}）——路径/选择器可能不匹配或接口结构变动")
                    continue
                from .parser import extract_urls_from_json  # 与运行时同口径（JSON 列表抽条目 URL）

                urls = extract_urls_from_json(body, data_path=data_path, url_field=url_field)
                if urls:
                    return True, f"列表接口命中 {len(urls)} 个条目（{seed}）"
                node = _resolve_json_path(data, data_path)
                if not isinstance(node, list):
                    keys = ("、".join(str(k) for k in list(data)[:6]) if isinstance(data, dict)
                            else type(data).__name__)
                    fails.append(f"列表接口 `{seed}` 的 data_path=`{data_path or '（空 = 根）'}` 没落到数组"
                                 f"（落到 {type(node).__name__}）；响应顶层键是 {keys}"
                                 f"——⚠️ JSONP 的回调函数名（如 `result`）是 URL 参数、**不算路径**"
                                 + _json_vs_selector_hint(data_path, selector))
                    continue
                what = f"data_path=`{data_path or '根（响应须为数组）'}` url_field=`{url_field}`"
                fails.append(f"列表接口 `{seed}` 未返回可用条目（{what}）"
                             f"——路径/字段名可能不匹配或接口结构变动"
                             + _json_vs_selector_hint(data_path, selector))
                continue
            from lxml import html as _html

            from .parser import _select, link_url_verdict  # B5：复用运行时选择器口径（CSS / XPath 同判）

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
                # v0.85 链接正则落地检查：**只看「选择器命中 N 个元素」会通过，而引擎实跑静默产出 0 条**
                # —— 上海政策解读实测就是 选择器 15 命中 / extract_links 返回 []（javascript: href 被
                # 丢弃）。这正是本特性要防的「审批通过、产出 0」，所以判据必须与抽取改动同版本上线。
                # 判据用**正则命中数**（去重之前），不受「命中的 URL 恰好与回落路径重复」影响。
                lr = (eff.get("link_url_regex") or "").strip()
                lt = (eff.get("link_url_template") or "").strip()
                lkind, _lmsg = link_url_verdict(lr, lt)
                if lkind == "ok":
                    from .parser import extract_link_entries  # 与运行时同口径（唯一实现）

                    lstats: dict = {}
                    extract_link_entries(probe_body, selector, seed,
                                         link_url_regex=lr, link_url_template=lt, stats_out=lstats)
                    if not lstats.get("matched"):
                        fails.append(f"链接正则一处也没命中（{seed}）："
                                     + _link_url_miss_detail(probe_body, selector, lr))
                        continue
                    extra = (f"，另有 {lstats.get('by_fallback')} 条来自普通 href"
                             if lstats.get("by_fallback") else "")
                    return True, (f"选择器命中 {len(hits)} 个元素{jp}，"
                                  f"链接正则抽出 {lstats['matched']} 条{extra}（{seed}）")
                return True, f"选择器命中 {len(hits)} 个元素{jp}（{seed}）"
            # 0 命中 → 报**样本页实况**（不再给「可能改版或配置有误」这种无从下手的猜测）
            detail = _zero_hit_detail(body, selector, seed, render)
            if probe_body is not body:
                detail += "；（已先按 Jpage 内嵌 XML 列表派生虚拟文档试过，仍未命中）"
            fails.append(detail)
        except Exception as e:
            fails.append(f"探测页抓取失败（{seed}）: {type(e).__name__}")
    # 走到这里说明每条种子都无列表解析判据（probed==0）—— 同旧「无选择器/JSON 路径」豁免
    if not fails:
        return True, "跳过（非列表页或无选择器/JSON 路径配置）"
    if len(fails) == 1:
        return False, fails[0]
    return False, f"{probed} 个种子中 {len(fails)} 个未命中：" + "；".join(fails)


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

    def _verdict() -> dict:
        """汇总所有失败项 —— **不短路**（2026-09-14）。

        原实现每阶段一失败就 return，于是「改一条、重提一次、再被下一个拒」；现在一次报全。
        单条失败时 `reject_reason` 就是那条的原文（与旧行为逐字一致，前端与既有断言不受影响）；
        多条才折成「共 N 项未通过：…」。
        """
        fails = [i for i in items if not i["ok"]]
        if not fails:
            return {"ok": True, "items": items, "reject_reason": ""}
        if len(fails) == 1:
            reason = fails[0]["detail"]
        else:
            reason = f"共 {len(fails)} 项未通过：" + "；".join(
                f"{i['name']} —— {i['detail']}" for i in fails)
        return {"ok": False, "items": items, "reject_reason": reason}

    # 1. 结构：**硬闸** —— 种子无效则后续全是无意义的网络请求
    ok, detail = _structural_check(source)
    items.append({"name": "结构校验", "ok": ok, "detail": detail})
    if not ok:
        return _verdict()

    # 2. 配置自检（零 IO）：排在网络检查**之前**且不短路 —— 站点挂了也不该掩盖配置里的错
    ok, detail = _config_check(source)
    items.append({"name": "配置自检", "ok": ok, "detail": detail})

    # 3. robots：提交人**显式关闭**「遵守 robots.txt」→ 整项跳过（2026-09-18）。
    #    这是同一个开关的审批侧：engine.py 关掉时连 `RobotsChecker` 都不建，运行时本就不按 robots 拦，
    #    审批侧却仍无条件跑 `_robots_check` —— 于是「关了也过不了审批，过了运行时也不拦」，两头不一致
    #    （实测：重庆 gaj.cq.gov.cn 的 WAF 对 /robots.txt 返 403、正文页 200，被这条硬拒）。
    #    detail 必须写明白**跳过了什么、谁关的**，而不是一个沉默的绿勾 —— 超管审批队列里看到的就是这句。
    if source.get("respect_robots", True):
        ok, detail = await _robots_check(source, fetcher, timeout, ua)
    else:
        ok, detail = True, "跳过（提交人已关闭「遵守 robots.txt」，运行时也不会按 robots 拦截）"
    items.append({"name": "robots.txt", "ok": ok, "detail": detail})

    # 4. 可达性：用 probe 形态拿失败**比例**，供下一步决定要不要跳过选择器探测
    reach_fails, reach_total = await _reachability_probe(source, fetcher, timeout, ua)
    ok, detail = _reach_detail(reach_fails, reach_total)
    items.append({"name": "种子可达性", "ok": ok, "detail": detail})

    # 5. 选择器命中：种子**全**不可达时跳过 —— 站点整体不通，再烧 N 次超时只是重复同一个结论
    if reach_total and len(reach_fails) == reach_total:
        items.append({"name": "选择器命中", "ok": True,
                      "detail": f"跳过（{reach_total} 个种子全不可达：站点整体不通，重复探测只会再超时 {reach_total} 次）"})
    else:
        ok, detail = await _selector_check(source, fetcher, timeout, ua)
        items.append({"name": "选择器命中", "ok": ok, "detail": detail})

    return _verdict()
