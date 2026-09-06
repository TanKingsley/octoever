"""可选 JS 渲染后端 —— playwright（P2-② 反爬，默认关闭、懒加载）。

`CrawlFetcher` 配置 `fetch.render="playwright"` 时启用；playwright 未安装（requirements
未声明，需使用者自行 `pip install playwright && playwright install chromium`）→ 构造/首用抛
ImportError，由 fetcher 捕获后 WARN 降级 httpx，采集不中断。

- 浏览器实例跨多次 `fetch` 复用（`async_playwright().start()`，**不用** `async with`，
  否则上下文退出即关）；`close()` 统一释放。
- 取帧时机（v0.37 稳定化）：`goto` 等 `domcontentloaded`（解析完 + 同步脚本跑完），
  随后若 `render_wait>0` 做**有界 networkidle** 等待——页面提前空闲立即返回不空耗，
  长轮询/常驻连接页永不 idle 时预算耗尽静默继续，不打断采集；不做等待选择器/交互。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class PlaywrightRenderer:
    """headless Chromium 渲染抓取器。`fetch(url, *, timeout, render_wait) -> (status, html)`。"""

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

    async def fetch(self, url: str, *, timeout: float = 15.0, render_wait: float = 0.0) -> tuple[int, str]:
        await self._ensure()
        page = await self._browser.new_page()
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=int(timeout * 1000))
            if render_wait and render_wait > 0:
                # JS 异步数据稳定化：等数据灌入 DOM 后再截帧。networkidle 是「无网络连接 ≥500ms」
                # ——异步 XHR/fetch 落地即触发；长轮询/websocket 常驻连接页不会 idle，预算耗尽
                # 静默返回当前 DOM（best-effort），不把「没等满」当失败、也不打断采集。
                try:
                    await page.wait_for_load_state("networkidle", timeout=int(render_wait * 1000))
                except Exception as e:
                    # best-effort：预算耗尽静默截帧继续，但留一行便于诊断「常驻连接页没等满即截」
                    logger.warning("页面 %s 渲染等待 networkidle 未完成（预算 %ss）: %s——按当前 DOM 截帧",
                                   url, render_wait, type(e).__name__)
            html = await page.content()
            return 200, html
        finally:
            try:
                await page.close()
            except Exception as e:
                logger.warning("页面关闭失败（%s）: %s", url, type(e).__name__)

    async def close(self) -> None:
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception as e:
                logger.warning("playwright 浏览器关闭失败: %s", type(e).__name__)
            self._browser = None
        if self._playwright is not None:
            try:
                await self._playwright.stop()
            except Exception as e:
                logger.warning("playwright 进程停止失败: %s", type(e).__name__)
            self._playwright = None
