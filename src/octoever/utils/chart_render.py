"""ECharts option → PNG —— 数据图表在**导出件**里的落法。

与 `mermaid_render.py` 同构（同样懒加载、单图预算、失败降级、⛔ 永不抛），
两点不同：

1. 🔴 **共用同一个 chromium 实例**：浏览器从 `mermaid_render.ensure_browser()` 借，
   ⛔ 不自己 `async_playwright().start()`（那是第二个 chromium 进程，见那边的 docstring）。
2. 🔴 **option 是平台拼的，不是模型给的**：入口 `chart_spec.build_option()`。
   本模块只负责"把这个 dict 画出来"，不解析任何模型输出。

## 两条渲染纪律

- **`animation: False`**（在 `chart_spec` 里就置死了）：`el.screenshot()` 是抓当前帧，
  动画没结束就可能抓到柱子长到一半 —— 那图看着像"真数据"，其实是个中间态。
- **脚本从 vendored 文件挂**（`static/js/lib/echarts/echarts.min.js`），⛔ 不走 CDN：
  离线部署取不到，而且等于把"加载哪个 JS"交给外部（同 `mermaid_render` 红线 1）。
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

from .chart_spec import MAX_POINTS, build_option, extract_specs, parse_spec
from .doc_export import chart_key

logger = logging.getLogger(__name__)

#: vendored 的 echarts（与 mermaid 同一套做法：离线可用、进仓库）。
CHART_JS = Path(__file__).resolve().parent.parent / "static" / "js" / "lib" / "echarts" / "echarts.min.js"

#: 单张图的渲染预算。超过就降级成源码 —— 一张画不出来不该让整次导出失败。
RENDER_TIMEOUT = 6.0

#: 一次导出的**总**预算。⚠️ `file_export` 的工具超时是 30s，而 Mermaid 那条自己就要
#: 20s ⇒ 这里给 10s，两条加起来正好压在 30s 上。真实耗时远小于此（单图约 0.3~0.5s）。
TOTAL_BUDGET = 10.0

#: 画布尺寸。导出件按 900px 宽排版，2 倍图（`device_scale_factor=2`）足够清晰。
_WIDE = (900, 480)
_SQUARE = (640, 520)

#: 小于这个字节数基本就是空白图（900×480 的纯白 PNG 约 3~4KB，有内容通常 >15KB）。
_MIN_PNG_BYTES = 4000

_PAGE = (
    "<html><head><meta charset='utf-8'><style>"
    "html,body{margin:0;padding:0;background:#fff}"
    "#c{background:#fff}"
    "</style></head><body><div id='c'></div></body></html>"
)

_lock: asyncio.Lock | None = None


def available() -> bool:
    """粗判能不能渲图（与 `mermaid_render.available()` 同一套口径）。"""
    if not CHART_JS.is_file():
        return False
    try:
        import playwright.async_api  # noqa: F401
    except ImportError:
        return False
    return True


async def _render_one(browser, option: dict) -> bytes | None:
    w, h = _SQUARE if option.get("series", [{}])[0].get("type") == "pie" else _WIDE
    page = await browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=2)
    try:
        await page.set_content(_PAGE)
        await page.add_script_tag(path=str(CHART_JS))
        await page.evaluate(
            """([option, w, h]) => {
                const el = document.getElementById('c');
                el.style.width = w + 'px';
                el.style.height = h + 'px';
                const ch = echarts.init(el, null, {renderer: 'canvas'});
                ch.setOption(option);
                window.__ch = ch;
            }""",
            [option, w, h],
        )
        # canvas 渲染器是同步画的，但等两帧更稳（字体加载、布局）
        await page.evaluate(
            "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
        )
        el = await page.query_selector("#c")
        if el is None:
            return None
        png = await el.screenshot()
        if not png or len(png) < _MIN_PNG_BYTES:
            # 高度可疑：多半是空白画布（option 里没有可画的点）
            logger.warning("chart 渲染出的图疑似空白（%d 字节）", len(png or b""))
            return None
        return png
    finally:
        try:
            await page.close()
        except Exception as e:      # noqa: BLE001 —— 关页失败不该影响导出
            logger.warning("chart 页面关闭失败：%s", type(e).__name__)


async def render_option(option: dict) -> tuple[bytes | None, str]:
    """**单个已构造好的 option** → `(PNG, 降级原因)`。永不抛。

    🆕 报告（B1c）要的是"每个槽位一张图"，而 `render_all` 的入口是**正文里的围栏**
    （它自己 `extract_specs`）。报告不走围栏（§2.4：报告里⛔ 不留源码），
    ⇒ 这里只做 `render_all` 里"拿浏览器 + 超时 + 串行"那一段，**同一套常量与锁**。

    ⚠️ 与 `render_all` 共用 `_lock`：两处同时开页会让 chromium 更容易崩。
    """
    if not available():
        return None, "当前部署未启用图形渲染"
    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    async with _lock:
        try:
            from .mermaid_render import ensure_browser

            browser = await ensure_browser()
        except Exception as e:              # noqa: BLE001 —— 没装 chromium / 启动失败
            logger.warning("chart 渲染后端不可用（%s: %s）", type(e).__name__, str(e)[:160])
            return None, "图形渲染后端不可用"
        try:
            png = await asyncio.wait_for(_render_one(browser, option), timeout=RENDER_TIMEOUT)
        except asyncio.TimeoutError:
            return None, "图表渲染超时"
        except Exception as e:              # noqa: BLE001
            logger.warning("图表渲染失败（%s）", type(e).__name__)
            return None, f"图表渲染失败（{type(e).__name__}）"
    if not png:
        return None, "图表渲染结果是空图"
    return png, ""


async def render_all(content: str, dataset: dict) -> tuple[dict[str, bytes], list[str]]:
    """正文里所有 chart 围栏 → `({chart_key(源码): PNG}, [降级原因…])`。

    **永不抛**：不可用 / 数据对不上 / 单图失败 / 超时 ⇒ 该图不进 `images`，
    调用方按 `chart_key` 查不到就原样保留源码（`doc_export._blocks` 的分支）。
    返回的第二个值**必须**透给模型：它是「为什么这张图没出来」的唯一解释。
    """
    sources = extract_specs(content)
    if not sources:
        return {}, []
    if not available():
        return {}, [f"当前部署未启用图形渲染，{len(sources)} 张数据图表按源码保留"]

    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    out: dict[str, bytes] = {}
    failures: list[str] = []
    async with _lock:                       # 串行：一个浏览器开的页越多越容易崩
        try:
            from .mermaid_render import ensure_browser

            browser = await ensure_browser()
        except Exception as e:              # noqa: BLE001 —— 没装 chromium / 启动失败
            logger.warning("chart 渲染后端不可用（%s: %s）——数据图表将保留为代码块",
                           type(e).__name__, str(e)[:160])
            return {}, ["图形渲染后端不可用，数据图表按源码保留"]

        started = time.monotonic()
        for source in sources:
            spec, why = parse_spec(source)
            if spec is None:
                failures.append(why)
                continue
            option, why = build_option(spec, dataset)
            if option is None:
                failures.append(why)
                continue

            if time.monotonic() - started > TOTAL_BUDGET:
                logger.warning("chart 渲染总预算 %ss 耗尽，剩余图降级为代码块", TOTAL_BUDGET)
                failures.append("图形渲染超时，部分图表按源码保留")
                break
            try:
                png = await asyncio.wait_for(_render_one(browser, option), timeout=RENDER_TIMEOUT)
            except asyncio.TimeoutError:
                logger.warning("chart 渲染超时（%ss），该图降级为代码块", RENDER_TIMEOUT)
                failures.append("图表渲染超时")
                continue
            except Exception as e:          # noqa: BLE001
                logger.warning("chart 渲染失败（%s），该图降级为代码块", type(e).__name__)
                failures.append(f"图表渲染失败（{type(e).__name__}）")
                continue
            if png:
                out[chart_key(source)] = png
            else:
                failures.append("图表画出来是空白的，已按源码保留")
    return out, failures


__all__ = ["available", "render_all", "render_option", "CHART_JS", "MAX_POINTS"]
