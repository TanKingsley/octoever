"""robots.txt 解析与尊重 —— 合规检查与运行时抓取共用。

- `parse_robots(text)`：robots.txt → {user_agent: [(allow|disallow, path), ...]}
- `robots_allows(path, rules)`：按最长前缀命中规则判定（Allow 覆盖同级 Disallow；无匹配 → 允许）
- `RobotsChecker`：按 origin 缓存解析结果，供运行时逐 URL 判定；fetcher 可注入（测试用桩）
"""

from __future__ import annotations

import logging
import urllib.parse

from .ua import DEFAULT_UA  # 默认 UA 唯一事实源（真实浏览器 UA）

logger = logging.getLogger(__name__)

_UA_DEFAULT = DEFAULT_UA


def parse_robots(text: str) -> dict[str, list[tuple[str, str]]]:
    """解析 robots.txt → {user_agent: [(allow|disallow, path), ...]}（按出现顺序）。"""
    groups: dict[str, list[tuple[str, str]]] = {}
    current: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        field, _, value = line.partition(":")
        field = field.strip().lower()
        value = value.strip()
        if field == "user-agent":
            current = value.lower()
            groups.setdefault(current, [])
        elif current is not None and field in ("allow", "disallow"):
            groups[current].append((field, value))
    return groups


def robots_allows(path: str, rules: list[tuple[str, str]]) -> bool:
    """按 robots 协议匹配：取最长前缀命中的规则，Allow 覆盖同级 Disallow；无匹配 → 允许。"""
    best: tuple[str, int] | None = None  # ("allow" | "disallow", prefix_len)
    for field, p in rules:
        if not path.startswith(p):
            continue
        if best is None or len(p) >= best[1]:
            best = (field, len(p))
    return best is None or best[0] == "allow"


def origin_of(url: str) -> str:
    p = urllib.parse.urlparse(url)
    return f"{p.scheme}://{p.netloc}"


def domain_of(url: str) -> str:
    return urllib.parse.urlparse(url).netloc.lower().lstrip("www.").rstrip(".")  # 尾点域名归一


class RobotsChecker:
    """运行时 robots 尊重：按 origin 缓存解析结果，逐 URL 判定是否允许抓取。

    - robots.txt 404 → 无限制；401/403 → 视为禁止（从严）；网络错误 → 保守拒绝
      （与 compliance._robots_check 同口径，B3）。
    - 判定仅取 `*` 组规则（通用组：默认 UA 是真实浏览器令牌，站点一般不会对某具体
      浏览器 UA 显式建组，`*` 即对该 UA 生效的规则）。
    """

    def __init__(self, fetcher=None, user_agent: str = _UA_DEFAULT, timeout: float = 15.0):
        self._fetcher = fetcher
        self._user_agent = user_agent
        self._timeout = timeout
        self._origins: dict[str, dict[str, list[tuple[str, str]]]] = {}

    async def _load(self, origin: str) -> dict[str, list[tuple[str, str]]]:
        if origin in self._origins:
            return self._origins[origin]
        if self._fetcher is None:
            from .fetcher import CrawlFetcher
            self._fetcher = CrawlFetcher(user_agent=self._user_agent, timeout=self._timeout)
        try:
            status, body = await self._fetcher.fetch(origin.rstrip("/") + "/robots.txt")
            text = body if isinstance(body, str) else ""
        except Exception as e:
            logger.warning(f"robots.txt 抓取失败 {origin}: {type(e).__name__}")
            self._origins[origin] = None  # 网络失败=无法确认协议 → 保守拒绝（与 compliance 同口径）
            return None
        if status in (401, 403):
            rules: dict[str, list[tuple[str, str]]] = {"*": [("disallow", "/")]}
        elif status >= 400:
            rules = {}  # 404 等 → 无限制
        else:
            rules = parse_robots(text)
        self._origins[origin] = rules
        return rules

    async def allow(self, url: str) -> bool:
        """判定 URL 是否允许抓取（respect_robots 语义）。"""
        origin = origin_of(url)
        rules = await self._load(origin)
        if rules is None:
            return False  # 网络失败 → 保守拒绝，不抓（B3：不再对空规则误判为放行）
        agent_rules = rules.get("*", [])
        if not agent_rules:
            return True
        path = urllib.parse.urlparse(url).path or "/"
        return robots_allows(path, agent_rules)
