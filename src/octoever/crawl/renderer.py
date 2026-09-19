"""可选 JS 渲染后端 —— playwright（P2-② 反爬，默认关闭、懒加载）。

`CrawlFetcher` 配置 `fetch.render="playwright"` 时启用；playwright 未安装（requirements
未声明，需使用者自行 `pip install playwright && playwright install chromium`）→ 构造/首用抛
ImportError，由 fetcher 捕获后 WARN 降级 httpx，采集不中断。

- 浏览器实例跨多次 `fetch` 复用（`async_playwright().start()`，**不用** `async with`，
  否则上下文退出即关）；`close()` 统一释放。
- 取帧时机（v0.37 稳定化）：`goto` 等 `domcontentloaded`（解析完 + 同步脚本跑完），
  随后若 `render_wait>0` 做**有界 networkidle** 等待——页面提前空闲立即返回不空耗，
  长轮询/常驻连接页永不 idle 时预算耗尽静默继续，不打断采集；不做等待选择器/交互。
- **状态码如实回传**（v0.87）：返回**最后一次主文档响应**的 HTTP 状态，不是硬编码 200。
  理由见 `fetch` 里的注释——风控挑战页（瑞数一类）会「412 → 跑挑战 JS → 再请求 400」，
  拿首次响应的状态或干脆写死 200，都会把「被拦下」伪装成「抓到了但没内容」。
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
        # 主文档响应状态（v0.87）。**必须取最后一次**，两个理由：
        #  ① `goto` 返回的是**首次**导航的响应，而重定向链与风控挑战都会再发主文档请求 ——
        #     实测甘肃省公安厅（瑞数动态防护）：412（挑战页）→ 挑战 JS 200 → 再请求 **400**。
        #     拿首次的 412 或写死 200 都不是「最终拿到哪份文档」的真相。
        #  ② 反过来，如果站点是「挑战 → 通过 → 再跳一次真页面」，最后一次就是 200 ——
        #     如实回传才既不会把拦截当成功，也不会把自愈的成功误报成失败。
        # 归一化旧行为：`_browser` 拿不到任何主文档响应时（如 about:blank）回落 goto 的响应，
        # 再没有才用 200，保证「正常页面返回 200」这条与改动前逐字一致。
        doc_status: list[int] = []

        def _on_response(r) -> None:
            try:
                if r.request.resource_type == "document":
                    doc_status.append(r.status)
            except Exception:  # noqa: BLE001 —— 对象可能已随导航销毁；本回调只读状态，绝不冒泡
                return

        try:
            page.on("response", _on_response)  # 注册在 try 内：它若抛错，finally 仍会关掉 page
            resp = await page.goto(url, wait_until="domcontentloaded", timeout=int(timeout * 1000))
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
            if doc_status:
                status = doc_status[-1]
            else:
                status = resp.status if resp is not None else 200
            return status, html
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
