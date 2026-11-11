"""Mermaid 源码 → 图片（PNG 或 SVG）—— 报告出图的**可选**后端。

## 为什么有两个产物（🆕 2026-11-11）

用户报「PDF 里那张 Mermaid 图特别模糊」。根因不是倍率写小了，是**栅格进了 PDF**：
`_render_one` 的 PNG 是 CSS 盒子的 2 倍图，而 PDF 把它按 480 CSS px（≈127mm）摆，
小图被**放大**到 1.6 倍 ⇒ 实际只有 ~120 dpi，一放大就糊。

⇒ `vector=True` 时改出 **SVG**：`<img src="data:image/svg+xml;…">` 交给 chromium
打印，出来的是**矢量**（实测：PDF 里 `get_images()==0`、`get_drawings()==20`，
中文标签还能被选中复制）。代价见 `_render_one` 那条 `htmlLabels` 注释。

⛔ **不能一律换 SVG**：docx（python-docx）、pptx（python-pptx）、xlsx（openpyxl）
都只收位图 ⇒ 那几个格式继续用 PNG，由调用方按目标格式选（见 `render_all` 的
`vector` 形参）。

## 为什么复用 playwright，而不是装 mermaid-cli

`@mermaid-js/mermaid-cli` 自带一份 puppeteer 的 chromium（约 170MB），和爬虫
`crawl/renderer.py` 那份**完全重复**。而本仓已经有一个可选开关管着后者：
`ENABLE_PLAYWRIGHT=1` 构建时装 playwright + chromium。所以这里**挂在同一条依赖上** ——
一份成本同时买到「爬虫 JS 渲染」和「报告出图」。

⇒ 没装 / 没开时 `available()` 为 `False`，导出侧把 Mermaid **原样保留成代码块**
（⛔ 不丢、不报错、不静默），这在 `doc_export._blocks()` 里落地。

## 三条红线

1. 🔴 **不走网络**：`mermaid.min.js` 是 vendored 静态资源（`static/js/lib/mermaid/`），
   ⛔ 不从 CDN 取 —— 离线部署取不到，而且正文是模型写的，让它决定加载哪个 JS
   等于把脚本注入的入口开在"导出一份文件"上。
2. 🔴 **`securityLevel: 'strict'`**：Mermaid 的 `loose` 模式会渲染 HTML 标签。
   源码来自模型，必须按不可信输入处理。
3. 🔴 **源码走 `textContent`，不走 HTML 拼接**：`set_content` 里拼接源码会被 HTML 解析
   （`<script>` 会被当标签）。先给空 div，再 `evaluate` 赋 `textContent`。

## 生命周期

浏览器实例**跨调用复用**（`async_playwright().start()`，⛔ 不用 `async with`，
退出即关）。进程退出时由 playwright 的 node 驱动清理；`close()` 留给需要显式
释放的调用方（当前没有，和 `PlaywrightRenderer` 同一套形状）。
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from pathlib import Path

from .doc_export import mermaid_key

logger = logging.getLogger(__name__)

#: vendored 的 mermaid（与 `static/js/lib/echarts/` 同一种做法：离线可用、进仓库）。
MERMAID_JS = Path(__file__).resolve().parent.parent / "static" / "js" / "lib" / "mermaid" / "mermaid.min.js"

#: 围栏块：```` ```mermaid ```` … ```` ``` ````（只认这一种，其余围栏归 doc_export 的代码块）。
_MERMAID_RE = re.compile(r"^[ \t]*(```+)[ \t]*mermaid[ \t]*\n(.*?)^[ \t]*\1[ \t]*$", re.S | re.M)

#: 单张图的渲染预算。超过就降级成代码块 —— 一张图画不出来，不该让整次导出失败。
RENDER_TIMEOUT = 8.0

#: 位图倍率（`device_scale_factor`）。**默认 2**：屏上看 / 长图那条都够。
DEFAULT_SCALE = 2

#: docx / pptx 用 4 倍。这两个出口把图**拉到纸面/版心宽度**摆（docx 6 英寸、
#: pptx 11.89 英寸），像素不会跟着变 ⇒ 倍率直接就是 dpi 的分母。2026-11-11 实测
#: 一张 600×60 px 的流程图：2 倍时 docx 只有 **100 dpi**、pptx 只有 **50 dpi**
#: （投屏 / 打印都糊）。4 倍 ⇒ 200 / 100 dpi，成本只是这几张图的字节数。
#: ⚠️ 长图（png）与 xlsx 不用这个值：前者是**屏上看**的，翻倍只让文件变大；
#: 后者不插图。
OFFICE_SCALE = 4


def scale_for(fmt: str) -> int:
    """目标格式 → 位图倍率。唯一一处判"谁该用 4 倍"，⛔ 别在调用点各写一遍。"""
    return OFFICE_SCALE if (fmt or "").strip().lower().lstrip(".") in ("docx", "pptx") \
        else DEFAULT_SCALE

#: 一次导出的**总**渲染预算。🔴 `file_export` 的工具超时是 30s（`agent_tool_kb_timeout`），
#: 渲染是串行的 ⇒ 没有这条闸门，第 4 张图起就可能把整次导出撞成「工具超时」，
#: 而那正是 `MAX_EXPORT_CHARS` 那段注释要防的"白跑一趟"：模型只看到一句超时，
#: 不知道是自己图写多了。超预算的图一律降级成源码。
TOTAL_BUDGET = 20.0

#: 页面模板。**空 div** 是刻意的（见模块头第 3 条红线）。
_PAGE = ("<html><head><meta charset='utf-8'><style>"
         "body{margin:0;padding:8px;background:#fff}"
         "#m{background:#fff;display:inline-block}"
         "</style></head><body><div id='m' class='mermaid'></div></body></html>")

_lock: asyncio.Lock | None = None
_browser = None
_playwright = None


def available() -> bool:
    """当前部署**看起来**能不能渲图。

    ⚠️ 只能粗判：playwright 可导入 ≠ chromium 已下载。真正的失败在 `render_all()`
    里逐图吞掉并降级 —— 这个函数只用来决定"要不要走这条路"。
    """
    if not MERMAID_JS.is_file():
        return False
    try:
        import playwright.async_api  # noqa: F401
    except ImportError:
        return False
    return True


def extract_sources(content: str) -> list[str]:
    """正文里所有 Mermaid 源码（去重，保持首次出现顺序）。"""
    seen: set[str] = set()
    out: list[str] = []
    for m in _MERMAID_RE.finditer(content or ""):
        src = m.group(2).strip("\n")
        if src.strip() and src not in seen:
            seen.add(src)
            out.append(src)
    return out


async def ensure_browser():
    """**全仓共用一个** chromium 实例（`chart_render` 也走这里）。

    🔴 别在 `chart_render` 里再 `async_playwright().start()` —— 那是**第二个 chromium
    进程**（RSS 约 +100MB），而本仓的服务器规格是 2 核 4G、常驻已占 ~2G
    （memory `user-server-profile`）。出两张图的收益撑不起这个代价。
    """
    global _browser, _playwright
    if _browser is not None:
        if _is_alive(_browser):
            return _browser
        # 🔴 之前只判 `is not None` ⇒ chromium 崩了/被 OOM 杀掉之后，这个死句柄会
        # 一直返回来，之后每次 `new_page()` 都卡到超时，**看起来像"图太重"**。
        logger.warning("chromium 连接已断开，重建渲染后端")
        if _playwright is not None:
            try:
                await _playwright.stop()
            except Exception as e:      # noqa: BLE001 —— 停旧实例失败也要继续重建
                logger.warning("旧渲染进程停止失败：%s", type(e).__name__)
            _playwright = None
        _browser = None
    return await _launch()


def _is_alive(browser) -> bool:
    """连接还在不在。`is_connected()` 本身也可能抛（句柄已失效）⇒ 一律当死。"""
    try:
        return bool(browser.is_connected())
    except Exception:       # noqa: BLE001
        return False


async def _launch():
    """真的起一个 chromium（单独抽出来，便于用例替换掉）。"""
    global _browser, _playwright
    import playwright.async_api as pw

    _playwright = await pw.async_playwright().start()
    _browser = await _playwright.chromium.launch(headless=True)
    logger.info("mermaid 渲染后端已启动（headless chromium）")
    return _browser


async def _render_one(browser, source: str, *, vector: bool = False,
                      scale: int = DEFAULT_SCALE) -> bytes | None:
    page = await browser.new_page(viewport={"width": 1280, "height": 900},
                                  device_scale_factor=scale)   # 位图倍率见 `OFFICE_SCALE`
    try:
        await page.set_content(_PAGE)
        await page.add_script_tag(path=str(MERMAID_JS))
        # 源码按**纯文本**灌进去，⛔ 不经过 HTML 解析
        await page.evaluate("src => { document.getElementById('m').textContent = src; }", source)
        await page.evaluate(
            """async () => {
                mermaid.initialize({startOnLoad: false, theme: 'default',
                                    securityLevel: 'strict',
                                    // 🔴 只在 SVG 那条路上起作用，但**必须写根级**：
                                    // 默认 `htmlLabels:true` 把节点文字塞进
                                    // `<foreignObject>`（真 HTML）。PNG 那条是**截图**，
                                    // foreignObject 照得下来；而 SVG 一旦被当成
                                    // `<img>` 塞进 PDF，foreignObject 里的字在打印时
                                    // **整块消失**（画布会被判跨源，chromium 干脆不画）。
                                    // ⇒ 与前端 `lib/mermaid.js` 的下载按钮同一条坑。
                                    htmlLabels: false,
                                    flowchart: {htmlLabels: false},
                                    class: {htmlLabels: false}});
                await mermaid.run({nodes: [document.getElementById('m')]});
            }"""
        )
        el = await page.query_selector("#m svg")
        if el is None:
            # 语法错误时 mermaid 会在 div 里插一段 error 文本、不产 svg
            logger.warning("mermaid 未产出 svg（源码可能有语法错误）：%s", source[:120])
            return None
        if not vector:
            return await el.screenshot()
        # 🔴 SVG 的根是 `width="100%"`（mermaid 的默认）—— 当成 `<img>` 时没有父容器可依，
        # 内联尺寸会退回 300×150 再把整张图**裁掉**。⇒ 必须把 CSS 盒子的实际尺寸
        # 写死成 `width`/`height` 属性（与前端 `toBlobUrl` 同一个理由、同一套写法）。
        # ⚠️ 乘 `scale` 是为了和 PNG 那条的**观感尺寸**对齐：截图是 scale 倍图，`<img>`
        # 按像素尺寸摆 ⇒ 一张 300 CSS px 宽的图在 deck / 长图里显示成 600px（scale=2）。
        # SVG 若写 300，同一个位置会**突然变成一半大**（html 演示稿尤其明显）。
        svg = await page.evaluate(
            """scale => {
                const el = document.querySelector('#m svg');
                const r = el.getBoundingClientRect();
                const c = el.cloneNode(true);
                c.setAttribute('width', String(Math.ceil(r.width) * scale));
                c.setAttribute('height', String(Math.ceil(r.height) * scale));
                return c.outerHTML;
            }""", scale
        )
        return svg.encode("utf-8") if svg else None
    finally:
        try:
            await page.close()
        except Exception as e:      # noqa: BLE001 —— 关页失败不该影响导出
            logger.warning("mermaid 页面关闭失败：%s", type(e).__name__)


async def render_all(content: str, *, timeout: float = RENDER_TIMEOUT,
                     vector: bool = False,
                     scale: int = DEFAULT_SCALE) -> dict[str, bytes]:
    """正文里所有 Mermaid 块 → `{mermaid_key(源码): PNG 或 SVG 字节}`。

    `vector=True` ⇒ 出 **SVG**（只有 pdf / html 该用：那两个出口是浏览器排版，
    `<img>` 里的 SVG 会被打成矢量，放大不糊）；默认出 PNG（docx / pptx / xlsx /
    长图只能收位图，见模块头）。`scale` 是位图倍率，按目标格式用 `scale_for(fmt)`
    取（docx/pptx = 4，其余 = 2），⛔ 别在调用点写字面量。
    ⚠️ 键不变（`mermaid_key(源码)`）⇒ 两个产物可以用同一份 `images` 字典互不干扰地覆盖。

    **永不抛**：不可用 / 单图失败 / 超时 ⇒ 该图不进结果，调用方原样保留源码。
    这是"工具永不抛、把原因写成句子"那条约定在渲染层的落法。
    """
    sources = extract_sources(content)
    if not sources or not available():
        return {}

    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    out: dict[str, bytes] = {}
    async with _lock:                       # 串行：一个浏览器开的页越多越容易崩
        try:
            browser = await ensure_browser()
        except Exception as e:              # noqa: BLE001 —— 没装 chromium / 启动失败
            logger.warning("mermaid 渲染后端不可用（%s: %s）——Mermaid 将保留为代码块",
                           type(e).__name__, str(e)[:160])
            return {}
        started = time.monotonic()
        for idx, src in enumerate(sources):
            if time.monotonic() - started > TOTAL_BUDGET:
                logger.warning("mermaid 渲染总预算 %ss 耗尽，剩余 %d 张图降级为代码块",
                               TOTAL_BUDGET, len(sources) - idx)
                break
            try:
                png = await asyncio.wait_for(
                    _render_one(browser, src, vector=vector, scale=scale),
                    timeout=timeout)
            except asyncio.TimeoutError:
                logger.warning("mermaid 渲染超时（%ss），该图降级为代码块：%s",
                               timeout, src[:80])
                continue
            except Exception as e:          # noqa: BLE001
                logger.warning("mermaid 渲染失败（%s），该图降级为代码块：%s",
                               type(e).__name__, src[:80])
                continue
            if png:
                out[mermaid_key(src)] = png
    return out


async def close() -> None:
    """显式释放（当前没有调用方；形状与 `PlaywrightRenderer.close()` 一致）。"""
    global _browser, _playwright
    if _browser is not None:
        try:
            await _browser.close()
        except Exception as e:              # noqa: BLE001
            logger.warning("mermaid 浏览器关闭失败：%s", type(e).__name__)
        _browser = None
    if _playwright is not None:
        try:
            await _playwright.stop()
        except Exception as e:              # noqa: BLE001
            logger.warning("mermaid 渲染进程停止失败：%s", type(e).__name__)
        _playwright = None
