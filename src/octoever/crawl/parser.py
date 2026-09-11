"""HTML 解析 —— 文本提取 / CSS 选择器 / 编码修复 / 链接抽取。

- `extract_text(body, content_selector="")`：按 content_selector 取元素文本，否则整页去标签
- `extract_links(body, selector, base_url)`：cssselect 抽 <a href>，解析相对链接并去重
- `extract_title(body)`：<title> 文本
- `decode_html(raw)`：按 meta charset / 声明修复编码
- `api_to_text(body, content_type)`：JSON/XML → 可读文本（API 数据源）
- `parse_sitemap(body)`：<urlset><url><loc> → URL 列表（sitemap 数据源）

文本化：保留链接为 markdown 风格 `[标题](url)`、段落/标题保留换行，剔除 script/style/nav。
"""

from __future__ import annotations

import html as _htmlmod
import json
import logging
import re
import urllib.parse

logger = logging.getLogger(__name__)

# lxml 缺失 = 环境级故障（文本/链接/字段/标题全退化），只 WARN 一次避免整站逐页刷屏
_lxml_missing_warned = False


def _warn_lxml_missing() -> None:
    global _lxml_missing_warned
    if _lxml_missing_warned:
        return
    _lxml_missing_warned = True
    logger.warning("lxml 未安装——文本/链接/字段/标题提取退化为正则或空结果，CSS/XPath 选择器不可用"
                   "（`pip install lxml` 后重启生效）")

_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_STYLE_RE = re.compile(r"<(script|style|noscript|iframe|svg)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_WHITESPACE_RE = re.compile(r"[ \t\r\f\v]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


def decode_html(raw: bytes | str, *, declared: str = "") -> str:
    """按声明（meta charset / Content-Type）修复编码；探测失败兜底 utf-8 + 替换符。"""
    if isinstance(raw, str):
        return raw
    for enc in (declared, "utf-8", "gb18030", "latin-1"):
        if not enc:
            continue
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def _is_xpath(sel: str) -> bool:
    """选择器是否 XPath：`xpath:` 前缀或 `/`、`(//`、`./` 开头（CSS 无这些起始形态）。

    **单斜杠开头 = 绝对路径 XPath**（浏览器 DevTools「Copy full XPath」的直接产物，如
    `/html/body/div[1]/div[2]`；`/` 开头同时覆盖 `//`）。CSS 里 `/` 不是合法起始字符
    （cssselect 直接抛 SelectorSyntaxError），故此处收窄到 XPath 不会误伤 CSS。
    漏判此形态的代价很大：选择器明明是有效的绝对路径，却被丢给 cssselect 解析失败 →
    0 命中 → 标题/内容**静默回退**（标题回退 <title>），用户只看到"抽取不出来"而无任何报错。
    """
    s = sel.strip()
    return s.startswith(("xpath:", "/", "(//", "./"))


def _strip_selector_prefix(sel: str) -> str:
    """去 `xpath:` 前缀（其余原样）。"""
    s = sel.strip()
    return s[6:].strip() if s.startswith("xpath:") else s


def _select(doc, sel: str):
    """按选择器取元素：XPath（// 等开头）走 `xpath()`，否则 CSS `cssselect()`。

    两种选择器在 extract_links/extract_text 中统一返回 lxml 元素列表，
    供后续共享的 href 抽取 / 文本化逻辑复用。无效/解析失败 → []。
    """
    s = _strip_selector_prefix(sel or "")
    if not s:
        return []
    try:
        if _is_xpath(s):
            return doc.xpath(s)
        return doc.cssselect(s)
    except Exception as e:
        # 选择器语法无效 = 配置错误 → WARN；「选择器合法但页面无命中」不抛错、走正常空返回
        logger.warning("选择器无效/解析失败（按空命中处理，请检查采集源选择器配置）: %r: %s: %s",
                       (s[:80] + "…") if len(s) > 80 else s, type(e).__name__, str(e)[:160])
        return []


def _probe_doc():
    """校验用的最小 lxml 文档（语法与文档内容无关，故空骨架足够）；lxml 缺失 → None。"""
    try:
        from lxml import html as _html
    except ImportError:
        return None
    return _html.fromstring("<html><body></body></html>")


def probe_selector(sel: str) -> str:
    """选择器**语法**探测：可解析 → `""`；否则返回 `"异常名: 说明"`。

    与 `_select` **同分派**（`_is_xpath` → `xpath()`，否则 `cssselect()`）、同异常面，
    故判定 == 运行时契约——区别只在 `_select` 把异常吞成 0 命中，这里把异常取出来给人看。
    空选择器 / lxml 缺失 → `""`（**缺依赖不拦配置**）。
    """
    s = _strip_selector_prefix(sel or "")
    if not s:
        return ""
    doc = _probe_doc()
    if doc is None:
        return ""
    try:
        doc.xpath(s) if _is_xpath(s) else doc.cssselect(s)
    except Exception as e:
        return f"{type(e).__name__}: {str(e)[:160]}"
    return ""


def count_matches(body: str, sel: str) -> tuple[int | None, str]:
    """在 `body` 上按 `_select` 同口径数命中 → `(命中数, 错误文案)`。

    - 命中数 `None` = 选择器无效（**刻意不记 0** —— 否则"配置写错"会显示成"页面里没有"，
      正是这次要根治的静默路径）；
    - 空选择器 / 空 body / lxml 缺失 → `(0, "")`；
    - 选择器返回标量（如 `count(...)`）→ 真值记 1、否则 0。
    """
    s = _strip_selector_prefix(sel or "")
    if not s or not (body or "").strip():
        return 0, ""
    err = probe_selector(s)
    if err:
        return None, err
    try:
        from lxml import html as _html
    except ImportError:  # 与 probe 一致：缺依赖不拦，按 0 报
        return 0, ""
    try:
        doc = _html.fromstring(body)
        hits = doc.xpath(s) if _is_xpath(s) else doc.cssselect(s)
    except Exception as e:
        # 语法已过 probe，此处多为该页特有求值错误（仍属配置/页面问题，如实报出）
        return None, f"{type(e).__name__}: {str(e)[:160]}"
    if isinstance(hits, list):
        return len(hits), ""
    return (1 if hits else 0), ""


def _resolve_json_path(data, data_path: str):
    """点分路径取 JSON 子值：`result.data` / `$.result.data` / 空=根。取不到 → None。

    顶层 list / dict 逐点下行 / 数字段按下标取数组元素；不支持 `a.b[0]` 括号语法（够用）。
    """
    cur = data
    path = (data_path or "").strip()
    path = path[2:].strip() if path.startswith("$.") else path
    for part in (p for p in path.split(".") if p.strip()):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit():
            cur = cur[int(part)]
        else:
            return None
        if cur is None:
            return None
    return cur


def extract_urls_from_json(body: str, *, data_path: str = "", url_field: str = "url",
                           base_url: str = "") -> list[str]:
    """从 JSON 列表接口抽详情 URL（列表页的列表源为 JSON 数组时使用，替代 extract_links）。

    - `data_path`：点分路径定位「条目数组」；空 = 响应根即数组（`result.data` 等包裹结构用路径）。
    - `url_field`：条目的 URL 字段名；条目为纯字符串时忽略（字符串本身即 URL）。
    - `base_url`：条目含相对 URL 时的拼接基准；JSON 接口通常返回绝对 URL，可不传。
    无效 JSON / 路径取不到数组 / 条目缺 URL → []（与 extract_links 空语义一致，调用方按 0 命中处理）。
    """
    if not body or not body.strip():
        return []
    try:
        data = json.loads(body)
    except json.JSONDecodeError as e:
        logger.warning("JSON 列表源响应非法 JSON（按 0 URL 处理）: %s", str(e)[:160])
        return []
    items = _resolve_json_path(data, data_path)
    if not isinstance(items, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for it in items:
        if isinstance(it, dict):
            raw = it.get(url_field)
            if not isinstance(raw, str):
                raw = it.get("href") or ""  # 显式字段缺位时兜底 href，条目常含 href 全链路
            if not isinstance(raw, str):
                continue
            href = raw
        elif isinstance(it, str):
            href = it  # 纯字符串数组：元素即 URL
        else:
            continue
        href = href.strip()
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        url = urllib.parse.urljoin(base_url, href) if base_url else href
        url = url.split("#")[0]
        if url in seen:
            continue
        seen.add(url)
        out.append(url)
    return out


def extract_links_from_json_html(body: str, *, data_path: str = "", selector: str = "",
                                 base_url: str = "") -> list[str]:
    """从 JSON 接口抽「HTML 字段内嵌的列表链接」——列表源列表体为 JSON 壳裹一段 HTML 的异步 CMS。

    - `data_path`：点分路径定位「HTML 字符串」字段（如 `data.html`）；空 = 响应根即该字符串。
    - `selector`：与 HTML 列表页同语义的条目选择器（CSS/XPath），在该 HTML 片段上抽 <a href>。
    - `base_url`：相对链接拼接基准（通常传列表接口 URL，锚 href 多为站点相对路径 `/col/...`）。
    与 extract_urls_from_json 并列：那个要求落点是「条目数组」、逐对象取 url_field；这里要求落点是
    「HTML 字符串」、按条目选择器二次抽链——二者由引擎 parse.html_under_json 二选一。复用 extract_links
    （lxml fromstring 自动把多根片段包成 html 文档，CSS/XPath 均可用）。非法 JSON / 落点非 str → []
    （与 extract_links 空语义一致，调用方按 0 命中处理）。
    """
    if not body or not body.strip():
        return []
    try:
        data = json.loads(body)
    except json.JSONDecodeError as e:
        logger.warning("JSON 列表源响应非法 JSON（按 0 URL 处理）: %s", str(e)[:160])
        return []
    node = _resolve_json_path(data, data_path)
    if not isinstance(node, str):
        return []  # 落点不是 HTML 字符串（数组等）→ 非本模式，交 0 命中语义
    return extract_links(node, selector, base_url)


def extract_text(body: str, *, content_selector: str = "", base_url: str = "") -> str:
    """HTML → 可读文本。content_selector 非空时只取该元素子树；否则整页去标签。

    选择器支持 CSS 或 XPath（`//` 开头自动识别）。

    **空 body / 解析异常一律返回 `""`，绝不抛** —— 本函数是引擎直接调用的正文出口
    （详情页 engine.py:1586 / 整站 engine.py:1468），而这两处的 `consume()` 调用
    **不在 `_fetch_window` 的 try 内**：一旦抛错会顺着消费链冒出去，把整轮 run 打成 error。
    实测形态：详情页 HTTP 200 但正文为空（JS 空壳 / CDN 回空体）时，
    `lxml.html.fromstring("")` 抛 `ParserError: Document is empty`。
    守卫口径与同族的 extract_links / extract_field / extract_title_ex / api_to_text 保持一致。
    """
    if not (body or "").strip():
        return ""  # 空体直接按空文本：fromstring("") 会抛 ParserError（见上）
    try:
        from lxml import html as _html
    except ImportError:  # 无 lxml 时退化为正则去标签（不抛错；环境级故障 WARN 一次）
        _warn_lxml_missing()
        return _strip_tags_fallback(body, content_selector)
    try:
        doc = _html.fromstring(body)
    except Exception as e:
        logger.warning("正文 HTML 解析失败（正文按空）: %s: %s", type(e).__name__, str(e)[:120])
        return ""
    node = doc
    if content_selector:
        hits = _select(doc, content_selector)
        if not hits:
            return ""
        node = hits[0]
    return _node_to_text(node, base_url=base_url)


def _node_to_text(node, *, base_url: str = "") -> str:
    """把 lxml 元素转成可读文本：标题/段落换行、链接变 [文本](url)、剔除脚本/导航。"""
    for tag in node.xpath("//script | //style | //noscript | //iframe | //svg"):
        tag.getparent().remove(tag)

    def _walk(el, out: list[str]) -> None:
        # lxml 真实元素 tag 为 str；注释/处理指令是 callable → 跳过
        if not isinstance(getattr(el, "tag", None), str):
            return
        if el.tag in ("br", "p", "h1", "h2", "h3", "h4", "li", "div", "tr", "table", "ul", "ol", "blockquote"):
            out.append("\n")
        text = (el.text or "").strip()
        if text:
            out.append(text)
            out.append(" ")
        for child in el:
            _walk(child, out)
        tail = (el.tail or "").strip()
        if tail:
            out.append(tail)
            out.append(" ")
        if el.tag in ("a", "p", "h1", "h2", "h3", "h4", "li", "tr", "blockquote"):
            out.append("\n")

    out: list[str] = []
    _walk(node, out)
    text = "".join(out)
    text = _WHITESPACE_RE.sub(" ", text)
    text = _MULTI_NEWLINE_RE.sub("\n\n", text)
    return text.strip()


def _strip_tags_fallback(body: str, content_selector: str = "") -> str:
    """lxml 缺失时的正则兜底（不做选择器定位）。"""
    if content_selector:
        return ""
    text = _SCRIPT_STYLE_RE.sub("", body)
    text = _TAG_RE.sub("\n", text)
    text = _htmlmod.unescape(text)
    text = _WHITESPACE_RE.sub(" ", text)
    return text.strip()


def extract_links(body: str, selector: str, base_url: str) -> list[str]:
    """抽取详情链接（CSS 或 XPath 选择器），解析相对链接，去重保留顺序。selector 空 → []。

    命中元素自身带 href/data-url → 取其链接；命中「条目容器」（如 li，自身无 href）→ 取其内部全部
    详情锚点 `<a href>`（容器选择器与锚点选择器都可配，与合规探测 _select 计元素口径对齐，
    JS 壳/异步列表套 li.cf>a.fl 一类容器时不再莫名抽 0）。容器无锚点 → 不产出。
    XPath 例：`//a[contains(@class,'item')]` / `xpath://h2/a` / `//li[@class='item']` —— `_is_xpath`
    自动识别，与 CSS 一样返回元素后读取 href。
    """
    if not selector or not selector.strip():
        return []
    try:
        from lxml import html as _html
    except ImportError:
        _warn_lxml_missing()
        return []
    if not body or not body.strip():
        return []
    try:
        doc = _html.fromstring(body)
        hits = _select(doc, selector)
    except Exception as e:
        logger.warning("列表页 HTML 解析失败，链接按空抽取: %s: %s", type(e).__name__, str(e)[:120])
        return []
    out: list[str] = []
    seen: set[str] = set()

    def _push(href: str) -> None:
        href = (href or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            return
        url = urllib.parse.urljoin(base_url, href)
        url = url.split("#")[0]
        if url not in seen:
            seen.add(url)
            out.append(url)

    for el in hits:
        if not callable(getattr(el, "get", None)):
            continue  # xpath 可能返回字符串/属性等非元素节点 → 跳过
        own = el.get("href") or el.get("data-url") or ""
        if own.strip():
            _push(own)  # 命中即链接元素（a / 自带 href）：取自身
            continue
        # 命中「条目容器」（li 等自身无 href）：取容器内全部详情锚点（容器无锚点 → 不产出）
        for a in el.xpath(".//a[@href] | .//a[@data-url]"):
            _push(a.get("href") or a.get("data-url") or "")
    return out


def _scalar_text(el_or_str) -> str:
    """把 `_select` 的首个结果归一为标量文本：XPath @attr/text() 的字符串 → strip；
    lxml 元素 → 剥脚本后 text_content 白空压缩；数字/布尔/其它 → str。异常 → ""。"""
    try:
        if isinstance(el_or_str, str):
            return _WHITESPACE_RE.sub(" ", el_or_str).strip()
        if isinstance(el_or_str, (int, float)):
            return str(el_or_str)
        if not isinstance(getattr(el_or_str, "tag", None), str):  # 注释/处理指令等非元素
            return ""
        for tag in el_or_str.xpath(".//script | .//style | .//noscript | .//iframe | .//svg"):
            tag.getparent().remove(tag)
        raw = el_or_str.text_content() or ""
        return _WHITESPACE_RE.sub(" ", raw).strip()
    except Exception as e:
        logger.warning("字段标量化失败（按空取值）: %s: %s", type(e).__name__, str(e)[:120])
        return ""


def extract_field(body: str, selector: str = "") -> str:
    """自定义字段取值：按 CSS/XPath 取**首个**命中归一为标量文本（≤1000 字符）。

    - XPath 命中 `@href` / `text()` 等返回字符串 → 直接去空白；
    - 命中元素 → 剥脚本/导航后取 text_content（单行压缩）；
    - 空选择器 / 无命中 / 解析异常 / lxml 缺失 → ""（全程防御，绝不抛）。
    复用 _select 的 XPath/CSS 自动识别，与 extract_text 同一套选择器语义。
    """
    sel = (selector or "").strip()
    if not body or not sel:
        return ""
    try:
        from lxml import html as _html
        doc = _html.fromstring(body)
    except ImportError:
        _warn_lxml_missing()
        return ""
    except Exception as e:
        logger.warning("字段取值 HTML 解析失败（字段按空取值）: %s: %s", type(e).__name__, str(e)[:120])
        return ""
    hits = _select(doc, sel)
    if not hits:
        return ""
    return _scalar_text(hits[0])[:1000]


# 标题选择器 0 命中告警的进程内去重（按选择器文本）。这是**配置问题**不是分布问题：一个选择器
# 写错，整轮几百页都会错 —— 逐页告警会把日志刷爆，说一次就够。条目数上界 = 配过的选择器数。
_title_miss_warned: set[str] = set()


def _warn_title_selector_miss(selector: str) -> None:
    """标题选择器未命中（即将回退 <title>）：按选择器去重告警一次，提示这是静默回退。"""
    if selector in _title_miss_warned:
        return
    _title_miss_warned.add(selector)
    logger.warning(
        "标题选择器未命中，已回退 <title>/h1：%r —— 请核对该选择器是否匹配当前页面 DOM"
        "（绝对路径 /html/... 与相对 //... 均支持；class 精确等值 [@class=\"a\"] 对多 class 不命中，"
        "建议 contains(@class,'a')）", selector[:120])


def extract_title_ex(body: str, *, selector: str = "") -> tuple[str, str]:
    """取页面标题 + **标题来源**，单一实现（extract_title 是本函数的薄包装，两处不漂移）。

    来源 ∈ `selector`（用户选择器命中）/ `title`（回退 `<title>`）/ `h1`（回退首个 h1）/ ""
    （body 空或解析异常，标题按空）。调用方拿来源判断"配了选择器却 0 命中、静默回退了"
    —— 这是最难自查的一类配置错误：页面看着有标题，其实是 `<title>` 兜底值（常见于
    `<title>` 是面包屑/导航拼接的站点），不报错、不为空，用户无从判断选择器没生效。
    """
    s = (selector or "").strip()
    if s:
        t = extract_field(body, s)
        if t:
            return t[:200], "selector"
        _warn_title_selector_miss(s)
    try:
        from lxml import html as _html
        if not body or not body.strip():
            return "", ""
        doc = _html.fromstring(body)
        t = (doc.findtext(".//title") or "").strip()
        if t:
            return t[:200], "title"
    except ImportError:
        _warn_lxml_missing()
        return extract_field(body, "//h1")[:200], "h1"
    except Exception as e:
        logger.warning("标题解析失败（title/h1 均按空）: %s: %s", type(e).__name__, str(e)[:120])
        return "", ""
    return extract_field(body, "//h1")[:200], "h1"


def extract_title(body: str, *, selector: str = "") -> str:
    """取页面标题（≤200 字符），回退链：**可选标题选择器** → `<title>` → 首个 `h1` → ""。

    默认参数保持旧签名（现有调用方只传 body 语义不变）；无 `<title>` 页面（动态壳页/框架页）
    由 h1 兜底，避免整列标题空白。selector 命中但非空优先返回。
    需要知道"标题到底来自选择器还是回退"时用 extract_title_ex。
    """
    return extract_title_ex(body, selector=selector)[0]


def api_to_text(body: str, content_type: str = "") -> str:
    """API 数据源：JSON → 紧凑可读文本；XML → 取文本；其它原样。"""
    if not body:
        return ""
    ctype = (content_type or "").lower()
    text = body.strip()
    if "json" in ctype or text.startswith(("{", "[")):
        try:
            data = json.loads(text)
            return json.dumps(data, ensure_ascii=False, indent=2)
        except json.JSONDecodeError:
            return text
    if text.lstrip().startswith("<"):
        return _TAG_RE.sub("\n", text)
    return text


def parse_sitemap(body: str):
    """sitemap：<urlset><url><loc> 与 <sitemapindex><sitemap><loc> 均支持（惰性生成器）。

    用 lxml iterparse 事件流边解析边 yield + `el.clear()` 释放节点——不物化完整 DOM / URL 列表，
    超大 sitemap（数万 URL）内存 O(1)。解析失败（非 XML / 乱码）→ 空迭代（与旧 list 语义一致）。

    注意：生成器上 `if urls:` 恒真，调用方须用 `next(it, None)` peek 判空。
    """
    import io

    from lxml import etree
    try:
        # iterparse 不接受原始字符串（bytes 会被当文件名），须包 BytesIO
        context = etree.iterparse(io.BytesIO(body.encode("utf-8", errors="replace")), events=("end",))
    except Exception as e:
        logger.warning("sitemap 非 XML / 解析器无法启动（按空 URL）: %s: %s", type(e).__name__, str(e)[:160])
        return iter(())
    try:
        for _event, el in context:
            try:
                if etree.QName(el).localname == "loc":
                    u = (el.text or "").strip()
                    if u.startswith(("http://", "https://")):
                        yield u
            finally:
                try:
                    el.clear()
                except Exception:
                    pass
    except Exception as e:
        logger.warning("sitemap 中途解析中断（截断/乱码，已收 URL 保留）: %s: %s",
                       type(e).__name__, str(e)[:160])
        return
