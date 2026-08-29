"""可选 JS 渲染后端 —— playwright（P2-② 反爬，默认关闭、懒加载）。

`CrawlFetcher` 配置 `fetch.render="playwright"` 时启用；playwright 未安装（requirements
未声明，需使用者自行 `pip install playwright && playwright install chromium`）→ 构造/首用抛
ImportError，由 fetcher 捕获后 WARN 降级 httpx，采集不中断。

- 浏览器实例跨多次 `fetch` 复用（`async_playwright().start()`，**不用** `async with`，
  否则上下文退出即关）；`close()` 统一释放。
- 仅抓取 `page.content()`（domcontentloaded 即取），不做等待选择器/交互——保持简单。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class PlaywrightRenderer:
    """headless Chromium 渲染抓取器。`fetch(url, *, timeout) -> (status, html)`。"""

    def __init__(self) -> None:
        self._playwright = None
        self._browser = None

    async def _ensure(self) -> None:
        if self._browser is not None:
            return
        import playwright.async_api as pw  # 未安装 → ImportError，由 fetcher 降级
        self._playwright = await pw.async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=True)
        logger.info("playwright 渲染后端已启动（headless chromium）")

    async def fetch(self, url: str, *, timeout: float = 15.0) -> tuple[int, str]:
        await self._ensure()
        page = await self._browser.new_page()
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=int(timeout * 1000))
            html = await page.content()
            return 200, html
        finally:
            try:
                await page.close()
            except Exception:
                pass

    async def close(self) -> None:
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception:
                pass
            self._browser = None
        if self._playwright is not None:
            try:
                await self._playwright.stop()
            except Exception:
                pass
            self._playwright = None
