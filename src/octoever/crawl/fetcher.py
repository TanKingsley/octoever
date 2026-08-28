"""抓取器 —— httpx 异步 + 重试退避 + 超时 + 代理/UA。

- `CrawlFetcher`：持有一个 httpx.AsyncClient，`fetch(url) -> (status, body)`；
  重试 `retries` 次，指数退避；跟随重定向；返回最终状态码与文本（编码按响应声明解码）。
- `_httpx_probe(url, *, timeout, user_agent) -> (status, body)`：一次性探测（合规检查复用）。
"""

from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger(__name__)

_UA_DEFAULT = "OctoEverDataBot/1.0 (+contact@octoever.local)"


def _decode_response(resp) -> str:
    """按响应声明解码；失败兜底 utf-8 替换符。"""
    ct = resp.headers.get("content-type", "")
    import re
    m = re.search(r"charset=([\w-]+)", ct)
    declared = m.group(1) if m else ""
    raw = resp.content
    for enc in (declared, "utf-8", "gb18030"):
        if not enc:
            continue
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


class CrawlFetcher:
    """httpx 抓取器。fetch() 返回 (status, body)；失败重试后抛最后异常。"""

    def __init__(self, *, user_agent: str = _UA_DEFAULT, timeout: float = 15.0,
                 retries: int = 2, proxy: str = "", headers: dict | None = None):
        import httpx
        self._client = httpx.AsyncClient(
            follow_redirects=True,
            timeout=httpx.Timeout(timeout),
            headers={"User-Agent": user_agent, "Accept-Language": "zh-CN,zh;q=0.9",
                     **(headers or {})},
            proxy=proxy or None,
        )
        self._retries = max(0, int(retries))
        self._timeout = timeout

    async def fetch(self, url: str) -> tuple[int, str]:
        last_exc: Exception | None = None
        for attempt in range(self._retries + 1):
            try:
                resp = await self._client.get(url)
                return resp.status_code, _decode_response(resp)
            except Exception as e:
                last_exc = e
                if attempt < self._retries:
                    await asyncio.sleep(0.5 * (2 ** attempt))  # 指数退避
        raise last_exc  # type: ignore[misc]

    async def close(self) -> None:
        await self._client.aclose()


async def _httpx_probe(url: str, *, timeout: float, user_agent: str) -> tuple[int, str]:
    """一次性探测（合规检查/可达性用），用完即关。"""
    import httpx
    async with httpx.AsyncClient(
        follow_redirects=True, timeout=timeout,
        headers={"User-Agent": user_agent, "Accept-Language": "zh-CN,zh;q=0.9"},
    ) as client:
        resp = await client.get(url)
        return resp.status_code, resp.text
