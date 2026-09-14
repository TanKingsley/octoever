"""URL 自动识别（简单模式）—— 粘 URL → 识别类型/标题 → 推荐模板（E3，gaps doc A+B）。

只读探测：抓一次目标页小样本，分析返回：
- `title`：页面标题（命名采集源用）；
- `type`：`list_page` / `single_page` / `sitemap` / `api`（整站递归 / 单页 / 站点地图 / 接口）；
- `template_id`：按域名 + 内容启发式推荐模板（无匹配返回 None）。

不落库、不写原始 HTML、不触发漂移、不消费配额。SSRF / 全局域名黑名单拦截由路由层先做
（与 preview / 新建同口径），重定向链黑名单由 CrawlFetcher 的 event hook 兜底。
"""

from __future__ import annotations

import logging
import re
from urllib.parse import urljoin

from .security import extract_host

logger = logging.getLogger(__name__)

# 同域链接 ≥ 该阈值判列表页（导航/页脚同域链接通常个位数，栏目列表则成规模）
_LIST_LINK_THRESHOLD = 8

# 首页常见「新闻/资讯/动态」栏目词 → 新闻模板（gov 域名优先政务模板，先判 gov）
_NEWS_KEYWORDS = re.compile(r"新闻|资讯|动态|快讯|news|newsroom", re.IGNORECASE)


def recommend_template(domain: str, type_: str, title: str) -> str | None:
    """按域名 + 类型 + 标题启发式推荐模板 id（无匹配返回 None）。

    - `.gov.cn` / `.gov.` 结尾 → 政务「通知公告」模板（政务站列表页语义最贴）；
    - 其余列表页且标题/域名含新闻栏目词 → 「新闻资讯」模板；
    - 其余类型（single_page/sitemap/api）不硬套模板 —— 结构差异大，让用户走空白向导。
    """
    d = (domain or "").lower()
    if d.endswith((".gov.cn", ".gov")):
        return "gov_notice"
    if type_ == "list_page" and _NEWS_KEYWORDS.search(f"{title} {d}"):
        return "news"
    return None


def analyze(url: str, status: int, body: str, content_type: str = "") -> dict:
    """分析一次抓取结果 → `{domain, title, type, stats}`。"""
    domain = extract_host(url) or ""
    title, type_, stats = _detect(url, body, content_type)
    return {
        "domain": domain,
        "title": title,
        "type": type_,
        "stats": stats,
    }


def _detect(url: str, body: str, content_type: str) -> tuple[str, str, dict]:
    text = body or ""
    head = text.lstrip()[:2000]
    stats: dict = {}

    # 接口（JSON）：Content-Type 声明或首字符为 { / [ —— 无标题，类型直接 api
    if _looks_json(head, content_type):
        return "", "api", {**stats, "format": "json"}

    # 站点地图（XML）：`<urlset` / `<sitemapindex` 前缀
    if head.startswith("<") and re.search(r"<(?:\?xml\s+)?(?:urlset|sitemapindex)\b", head[:600]):
        return url, "sitemap", {**stats, "format": "xml"}

    # HTML：取 <title>（空则取 h1 纯文本），按同域链接规模分列表页 / 单页
    m = re.search(r"<title[^>]*>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
    title = re.sub(r"\s+", " ", m.group(1)).strip()[:120] if m else ""
    if not title:
        m2 = re.search(r"<h1[^>]*>(.*?)</h1>", text, re.IGNORECASE | re.DOTALL)
        title = re.sub(r"<[^>]+>", " ", m2.group(1)) if m2 else ""
        title = re.sub(r"\s+", " ", title).strip()[:120]
    links = _same_host_links(url, text)
    stats["links"] = len(links)
    stats["format"] = "html"
    type_ = "list_page" if len(links) >= _LIST_LINK_THRESHOLD else "single_page"
    return title, type_, stats


def _looks_json(head: str, content_type: str) -> bool:
    """像不像 JSON（**含 JSONP**）—— 判据走 `parser.looks_like_json`（全仓唯一口径）。

    原先这里自己写了一份 `startswith(("{", "["))`：JSONP（`callback({...})`，响应头还常写
    text/html）会被判成普通 HTML 页 → 自动识别给出「列表页」而不是「接口」，与用户实际要配的
    解析方式相反（吉林省公安厅 `infogate.jl.gov.cn/govsearch/jsonp/…` 正是这个形态）。
    """
    if "json" in (content_type or "").lower():
        return True
    from .parser import looks_like_json  # 懒导入：detect 是轻量探测模块，不在顶层拖 lxml 链

    return looks_like_json(head)


def _same_host_links(url: str, body: str) -> list[str]:
    """页面内与目标同域的去重绝对链接（列表页判据）。

    只统计 http(s) 同域链接，丢弃锚点 / javascript: / mailto: / 异域外链，
    避免页脚导航、外链广告扭曲「栏目列表」规模。
    """
    host = (extract_host(url) or "").lower()
    found: set[str] = set()
    for m in re.finditer(r"""<a\s+[^>]*?href\s*=\s*["']([^"']+)["']""", body, re.IGNORECASE):
        href = m.group(1).strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        resolved = urljoin(url, href)
        h = extract_host(resolved)
        if h and h.lower() == host:
            found.add(resolved)
    return sorted(found)
