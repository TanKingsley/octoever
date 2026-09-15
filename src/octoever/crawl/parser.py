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


# 体检骨架。**不能是空壳**：XPath 的谓词是**逐节点惰性求值**的 —— `//div[contains(@class="X")]`
# 这种参数个数写错的选择器，在「一个 div 都没有」的文档上**压根不会求值**，于是不报错、体检放行，
# 直到真跑在那张页面上才抛（山西站 `//div[contains(@class="TRS_UEDITOR")]` 就是这么漏过去的：
# 保存时绿灯，采集时 0 命中 + 一句 XPathEvalError）。
# 覆盖常见标签即可 —— 谓词只在**轴上选中的标签**上求值，故自定义标签（`//mytag[…]`）里的语法错
# 仍然漏得掉，但真实配置里极少出现。
_PROBE_SKELETON = (
    "<html><head><title>t</title></head><body>"
    "<div class='a'><span class='b'></span><a href='/x'>t</a><p>t</p>"
    "<ul><li class='c'>t</li></ul><table><tr><td>t</td></tr></table>"
    "<h1>t</h1><h2>t</h2><h3>t</h3><article></article><section></section><main></main>"
    "<img src='/i'><script></script></div></body></html>"
)


def _probe_doc():
    """校验用的 lxml 文档（**必须含常见元素**，见 `_PROBE_SKELETON`）；lxml 缺失 → None。"""
    try:
        from lxml import html as _html
    except ImportError:
        return None
    return _html.fromstring(_PROBE_SKELETON)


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


# JSONP 外壳：`callback({"k":"v"})` / `cb({...});` / `a.b({...})`。政务站大量接口是这个形态
# （2026-09-14 吉林省公安厅 `infogate.jl.gov.cn/govsearch/jsonp/…?callback=result`）—— 裸
# `json.loads` 必失败，而响应头常写 `text/html;charset=UTF-8`，从别处看不出它其实是 JSON。
# 判据 = **整个响应体就是一个函数调用**；`(.*)` 用贪婪：内层 JSON 自带的 `)` 会被吞掉再回退到
# 最后一个，正是要剥的那一层。刻意**不做**「找第一个 `{`」那种模糊定位 —— 那会把 HTML 里嵌的
# JSON 误当响应体。⚠️ 回调函数名（`result`）**不是** JSON 字段，别写进 `data_path`。
_JSONP_CALL_RE = re.compile(r"^\s*[A-Za-z_$][\w$.]*\s*\(\s*(.*)\)\s*;?\s*$", re.S)


def _load_json_text(body: str):
    """响应体 → Python 对象；**既非合法 JSON 也非 JSONP 就返回 `None`**（不抛、不日志）。

    两趟：先按裸 JSON 解，失败再剥一层 JSONP 外壳解。剥壳只剥**一层**（真实接口没有
    `a(b({...}))`），且要求壳里是对象/数组 —— `foo(bar)` 那种不算 JSONP。
    """
    text = (body or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = _JSONP_CALL_RE.match(text)
    if not m:
        return None
    inner = m.group(1).strip()
    if not inner.startswith(("{", "[")):
        return None
    try:
        return json.loads(inner)
    except json.JSONDecodeError:
        return None


def looks_like_json(body: str) -> bool:
    """响应体像不像 JSON（**含 JSONP**）—— 全仓唯一的嗅探口径。

    引擎 / compliance / detect 各自写过一份 `lstrip().startswith(("{", "["))`；加 JSONP 必须
    一起改，否则又是「引擎抓得到、审批过不了」（compliance 模块 docstring 记的那类事故）。
    """
    t = (body or "").lstrip()
    if not t:
        return False
    if t.startswith(("{", "[")):
        return True
    m = _JSONP_CALL_RE.match(t)
    return bool(m and m.group(1).lstrip().startswith(("{", "[")))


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

    - `data_path`：点分路径定位「条目数组」；空 = 响应根即数组（`data` / `result.data` 等包裹结构
      用路径）。**JSONP 的回调函数名不算路径**（`callback=result` 是 URL 参数，不是字段）。
    - `url_field`：条目的 URL 字段名，**支持点分路径**（`attrs.zwPDFUrl`，与 `data_path` 同一套
      `_resolve_json_path`）；条目为纯字符串时忽略（字符串本身即 URL）。
    - `base_url`：条目含相对 URL 时的拼接基准；JSON 接口通常返回绝对 URL，可不传。
    无效 JSON（含剥不掉的 JSONP 壳）/ 路径取不到数组 / 条目缺 URL → []（与 extract_links
    空语义一致，调用方按 0 命中处理）。
    """
    if not body or not body.strip():
        return []
    data = _load_json_text(body)
    if data is None:
        logger.warning("JSON 列表源响应既非合法 JSON、也非 `callback({...})` 形态（按 0 URL 处理）")
        return []
    items = _resolve_json_path(data, data_path)
    if not isinstance(items, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for it in items:
        if isinstance(it, dict):
            # url_field **支持点分路径**（v0.82，上海市公安 `attrs.zwPDFUrl` 事故）：原先只做平铺
            # `it.get(url_field)`，配 `attrs.zwPDFUrl` 时恒 None → 每条落进 href 兜底再被 continue 掉
            # → 0 条 → 合规报「路径/字段名可能不匹配」，看着像接口坏了，其实是本层取不到嵌套字段。
            # 复用 `_resolve_json_path`，与 data_path 同一套解析（`$.` 前缀 / 数字段下标同样生效）；
            # 单段字段（`url`/`URL`/`href`）行为与旧 `it.get()` 逐字节等价。
            href = _resolve_json_path(it, url_field) if url_field else None
            if not isinstance(href, str):
                href = it.get("href") or ""  # 显式字段缺位时兜底 href，条目常含 href 全链路
            if not isinstance(href, str):
                continue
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


def extract_link_entries_from_json_html(body: str, *, data_path: str = "", selector: str = "",
                                        base_url: str = "") -> list[tuple[str, str]]:
    """从 JSON 接口抽「HTML 字段内嵌的列表链接**及其锚文本**」——同 `extract_links_from_json_html`
    的落点解析，只是交给 `extract_link_entries` 一并带回锚文本（v0.71，JSON 壳裹 HTML 的异步 CMS
    同样吃「锚文本当标题」这条）。JSONP 壳同样剥（`_load_json_text`）。"""
    if not body or not body.strip():
        return []
    data = _load_json_text(body)
    if data is None:
        logger.warning("JSON 列表源响应既非合法 JSON、也非 `callback({...})` 形态（按 0 URL 处理）")
        return []
    node = _resolve_json_path(data, data_path)
    if not isinstance(node, str):
        return []  # 落点不是 HTML 字符串（数组等）→ 非本模式，交 0 命中语义
    return extract_link_entries(node, selector, base_url)


def extract_links_from_json_html(body: str, *, data_path: str = "", selector: str = "",
                                 base_url: str = "") -> list[str]:
    """从 JSON 接口抽「HTML 字段内嵌的列表链接」——列表源列表体为 JSON 壳裹一段 HTML 的异步 CMS。

    - `data_path`：点分路径定位「HTML 字符串」字段（如 `data.html`）；空 = 响应根即该字符串。
    - `selector`：与 HTML 列表页同语义的条目选择器（CSS/XPath），在该 HTML 片段上抽 <a href>。
    - `base_url`：相对链接拼接基准（通常传列表接口 URL，锚 href 多为站点相对路径 `/col/...`）。
    与 extract_urls_from_json 并列：那个要求落点是「条目数组」、逐对象取 url_field；这里要求落点是
    「HTML 字符串」、按条目选择器二次抽链——二者由引擎 parse.html_under_json 二选一。
    **只取 URL**（由 `extract_link_entries_from_json_html` 派生，不另写一份落点解析）。
    非法 JSON / 落点非 str → []（与 extract_links 空语义一致，调用方按 0 命中处理）。
    """
    return [u for u, _ in extract_link_entries_from_json_html(
        body, data_path=data_path, selector=selector, base_url=base_url)]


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


# 用户自定义链接正则的候选属性：顺序即优先级，**首个命中即胜**。`onclick` 在列是因为
# 「锚点只挂 JS 调用、真 URL 藏在参数里」正是本特性的靶心（上海 `toXxs('<hex>')`）。
_LINK_URL_ATTRS = ("href", "onclick", "data-url")
# 候选属性值截断：用户正则会跑在**对手可控**的页面内容上，先限长再搜（Python `re` 无超时）。
_LINK_URL_VALUE_MAX = 4000


def link_url_verdict(regex: str, template: str) -> tuple[str, str]:
    """判定 `link_url_regex` + `link_url_template` 这一对配置 → `(kind, message)`。

    kind ∈ `empty`（两键都空 = 特性关闭，**可用**）/ `ok` / `unpaired` / `bad_regex` /
    `group_count` / `no_placeholder` / `rel_template`。只有 `empty` 与 `ok` 算通过。

    **这是唯一的判据实现**：运行时（`compile_link_url_regex`）拿它决定要不要启用正则，
    保存闸与前端体检（`link_url_lint.explain_link_url`）拿它出人话 —— 两处各判各的必然分叉
    （本仓 legacy_tls / compliance 漏同步那类静默失败）。**纯函数、零 IO、绝不抛异常。**

    模板为什么必须是绝对地址或根相对：`urljoin` 对**裸相对**模板会替换基准 URL 的最后一段 ——
    `urljoin("…/shga/wzXxfbGj/getList?pa=…", "wzXxfbGj/detail?pa={1}")` 得到
    `…/shga/wzXxfbGj/wzXxfbGj/detail?pa=…`（重复路径段，实测）。绝对地址与 `/` 开头的根相对都不会。
    """
    regex = (regex or "").strip()
    template = (template or "").strip()
    if not regex and not template:
        return "empty", "未配置：条目链接按锚点的 href / data-url 普通抽取。"
    if not regex or not template:
        missing = "正则" if not regex else "URL 模板"
        return "unpaired", (
            f"两个键必须成对：当前只填了{missing}。半配对时引擎不会启用正则"
            "（会静默退回普通抽取、什么都抓不到），请补齐另一个或两个都清空。"
        )
    try:
        rx = re.compile(regex)
    except re.error as e:
        return "bad_regex", f"正则编译失败：{str(e)[:160]}"
    if rx.groups != 1:
        return "group_count", (
            f"正则需要**恰好 1 个捕获组**（当前 {rx.groups} 个）—— 模板里只有 `{{1}}` 这一个占位，"
            "把要取的那段用一对括号括起来。"
        )
    if "{1}" not in template:
        return "no_placeholder", (
            "URL 模板缺少 `{1}` 占位符 —— 没有它，正则捕获到的值无处安放，每条都会拼出同一个地址。"
        )
    # 判据看**占位符之前的那段字面量**（head），不是 `template` 整体：`{1}` 单独成串（捕获组自己
    # 就是一条 `/path`）时 head 为空，urljoin 拼出来是对的，不该拦。真正会拼出重复路径段的只有
    # 「head 以裸相对片段开头」—— 那种 head 会顶掉基准 URL 的最后一段。
    head = template.split("{1}", 1)[0]
    if head and not head.startswith(("http://", "https://", "/")):
        return "rel_template", (
            f"URL 模板里 `{{1}}` 之前那段 `{head[:60]}` 是裸相对路径：`urljoin` 会用它**替换掉**基准 "
            "URL 的最后一段，拼出重复路径（实测 `…/wzXxfbGj/` + `wzXxfbGj/detail` → 两个同名段）。"
            "请在它前面补 `/`（根相对）或写成完整 `https://` 地址。"
        )
    return "ok", "正则与模板可用。"


def compile_link_url_regex(regex: str, template: str = ""):
    """按 `link_url_verdict` 编译链接正则 → `re.Pattern`；不可用 → `None`（回落普通路径）。

    运行时**只认 ok**，其余（含 `empty`）一律当没配：宁可回落也不能让 `m.group(1)` 在
    组数不对时抛 IndexError。不通过时留一条 WARNING —— 保存闸本该已经拦下，能走到这里
    说明是接口直调 / 历史数据，日志是唯一的痕迹。
    """
    kind, message = link_url_verdict(regex, template)
    if kind == "empty":
        return None
    if kind != "ok":
        logger.warning("列表页链接正则不可用（%s），回落普通链接抽取: %s", kind, message[:160])
        return None
    return re.compile((regex or "").strip())


def _regex_link_url(el, rx, template: str) -> str | None:
    """按 `href` → `onclick` → `data-url` 在**锚点属性值**上跑正则，命中 → 填模板返回 URL。

    **只在属性值上搜，不在整页 HTML 上搜** —— 后者正则会跨标签匹配到无关内容。
    未命中 / 候选超长 → `None`（调用方回落普通路径）。"""
    for attr in _LINK_URL_ATTRS:
        raw = el.get(attr)
        if not raw:
            continue
        if len(raw) > _LINK_URL_VALUE_MAX:
            continue
        m = rx.search(raw)
        if m:
            return template.replace("{1}", m.group(1))
    return None


def extract_link_entries(body: str, selector: str, base_url: str,
                         link_url_regex: str = "",
                         link_url_template: str = "",
                         stats_out: dict | None = None) -> list[tuple[str, str]]:
    """抽取详情链接**及其锚文本**，解析相对链接，按 URL 去重保留顺序。selector 空 → []。

    返回 `[(url, text)]`；`text` = 锚点文本（剥脚本、空白压缩），锚点是纯 `<img>` 等无文字时为 `""`。
    同 URL 只留**首次**出现的那条（文本随之）。

    为什么把文本一起带出来（v0.71）：**列表页锚文本要当详情页标题用**。政务站列表里写的是
    「关于印发XX管理办法的通知」，而链接指向的文件名常是 `P0202….pdf` 这种零信息量的串 ——
    标题列与下载文件名都因此变成一个没人看得懂的编号。文本在这一层顺手就有（就在同一个 `<a>`
    元素上），留到下游再取就得把整份 DOM 重新解析一遍。

    **本函数是链接抽取的唯一实现**，`extract_links` 由它派生 —— 与仓库里反复强调的「两处各算
    各的就会分叉」同一条纪律。代价是 `extract_links` 也白算一次 `text_content()`（纯内存、
    相对一次网络抓取可忽略），换的是抽取逻辑不会漂移，值。

    命中元素自身带 href/data-url → 取其链接；命中「条目容器」（如 li，自身无 href）→ 取其内部全部
    详情锚点 `<a href>`（容器选择器与锚点选择器都可配，与合规探测 _select 计元素口径对齐，
    JS 壳/异步列表套 li.cf>a.fl 一类容器时不再莫名抽 0）。容器无锚点 → 不产出。
    XPath 例：`//a[contains(@class,'item')]` / `xpath://h2/a` / `//li[@class='item']` —— `_is_xpath`
    自动识别，与 CSS 一样返回元素后读取 href。

    **`link_url_regex` + `link_url_template`（v0.85，均可选、默认空）**：条目链接由 JS 生成
    （`<a href="javascript:toXxs('1b89…')">`）时普通路径会把整条丢弃 —— 这两个键让用户用一条
    正则从锚点属性值里把真 URL 取出来。**正则优先、未命中回落普通路径**：同一个锚点先按
    `href` → `onclick` → `data-url` 试正则，不中就走上面那条老路。故**两个键都为空时本函数与
    加此特性前逐字节等价**，其余调用方（附件候选 / 下一页跟随 / 整站边界）不受影响。

    `stats_out`（出参，可传 None）：回报 `{configured, matched, by_regex, by_fallback}`，
    合规靠 `matched == 0` 判「正则配了却没用上」。**不改返回类型**。
    """
    # 只有这一对配置**整体可用**（kind == "ok"）才启用；半配对/编译不过/组数不对 → rx 为 None
    # 走老路。判据全在 `link_url_verdict`，保存闸用的是同一份。
    rx = compile_link_url_regex(link_url_regex, link_url_template)
    if stats_out is not None:
        # **先于任何 early return** 落 configured：它是「用户配没配」的事实，与这页抽没抽到无关
        # —— 合规靠「configured 但 matched 恒 0」判「配了却没用上」，configured 不能随返回路径丢。
        stats_out.update({"configured": rx is not None, "matched": 0, "by_regex": 0, "by_fallback": 0})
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
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    matched = 0  # 正则命中次数（**在去重之前**计）—— 答案「正则有没有用上」不能受去重影响
    by_regex = 0  # 最终产出的 URL 中，由正则拼出的条数
    by_fallback = 0  # 最终产出的 URL 中，走普通 href 的条数
    template = (link_url_template or "").strip()

    def _emit(url: str, el, from_regex: bool) -> None:
        nonlocal by_regex, by_fallback
        if not url or url in seen:
            return
        seen.add(url)
        if from_regex:
            by_regex += 1
        else:
            by_fallback += 1
        out.append((url, _scalar_text(el) if el is not None else ""))

    def _push(href: str, el=None) -> None:
        href = (href or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            return
        _emit(urllib.parse.urljoin(base_url, href).split("#")[0], el, False)

    def _push_one(el) -> None:
        """单个锚点：**正则优先**（命中 → 填模板），未命中回落今天那条普通路径。"""
        nonlocal matched
        if rx is not None:
            hit = _regex_link_url(el, rx, template)
            if hit is not None:
                matched += 1
                _emit(urllib.parse.urljoin(base_url, hit).split("#")[0], el, True)
                return
        _push(el.get("href") or el.get("data-url") or "", el)

    for el in hits:
        if not callable(getattr(el, "get", None)):
            continue  # xpath 可能返回字符串/属性等非元素节点 → 跳过
        own = el.get("href") or el.get("data-url") or ""
        # `onclick` 只在启用正则时算「自身带链接」——否则会把容器当成链接元素，行为就变了
        if own.strip() or (rx is not None and el.get("onclick")):
            _push_one(el)  # 命中即链接元素（a / 自带 href / 仅挂 onclick）：取自身
            continue
        # 命中「条目容器」（li 等自身无 href）：取容器内全部详情锚点（容器无锚点 → 不产出）
        # `@onclick` 一档同样只在启用正则时补上，保证默认路径的 XPath 逐字不变
        xp = ".//a[@href] | .//a[@data-url]"
        if rx is not None:
            xp += " | .//a[@onclick]"
        for a in el.xpath(xp):
            _push_one(a)
    if stats_out is not None:
        stats_out.update({"matched": matched, "by_regex": by_regex, "by_fallback": by_fallback})
    return out


def extract_links(body: str, selector: str, base_url: str) -> list[str]:
    """同 `extract_link_entries`，只要 URL（**由它派生**，不另写一份抽取逻辑）。"""
    return [u for u, _ in extract_link_entries(body, selector, base_url)]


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
            parent = tag.getparent()
            if parent is None:
                continue
            # **先把 tail 接走再摘**：lxml 的 `remove()` 连被删节点的 `.tail` 一起丢弃，而 tail 正是
            # 「该标签**之后**、下一个兄弟**之前**」的那段正文（`甲<script>…</script>的通知` 里的
            # 「的通知」）。不接就是在正文中间挖掉一段 —— 静默、无日志。以前只影响自定义字段，
            # v0.71 起锚文本还要当详情页标题与原件名，挖掉的可能是整条标题的后半截。
            # 接到前一个兄弟的 tail 上；没有前兄弟（是父节点首个子节点）就接到父节点的 text 上。
            tail = tag.tail
            if tail:
                prev = tag.getprevious()
                if prev is not None:
                    prev.tail = (prev.tail or "") + tail
                else:
                    parent.text = (parent.text or "") + tail
            parent.remove(tag)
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
    """API 数据源：JSON → 紧凑可读文本；XML → 取文本；其它原样。

    JSONP（`callback({...})`）同样归到 JSON 一支：原样存下去是一段包着函数调用的字符串，
    解出来才是能读的数据。与列表接口路共用 `looks_like_json` / `_load_json_text` 一份口径。
    """
    if not body:
        return ""
    ctype = (content_type or "").lower()
    text = body.strip()
    if "json" in ctype or looks_like_json(text):
        data = _load_json_text(text)
        return json.dumps(data, ensure_ascii=False, indent=2) if data is not None else text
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
