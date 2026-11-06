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

#: 单张图的渲染预算（**上限**，见下）。超过就降级成源码 —— 一张画不出来不该让整次导出失败。
#:
#: 🔴 2026-11-05 由 6.0 抬到 10.0（用户：「RENDER_TIMEOUT 要不调大点」）。6s 是按
#: "单图 0.3~0.5s" 定的，但现实是：一张地图要 parse 4.6MB 边界 + 建 193 个多边形
#: + 每块标名，实测 0.8~2.2s（机器忙时还要翻倍）⇒ 只比预算小一点，最容易撞线。
#: ⛔ **不能**再往上抬到 15~20：`file_export` 的工具超时是 30s，Mermaid 那条自己就要
#: 20s，抬超单图预算等于把"降级成代码块"换成"整次导出被工具超时杀掉"—— 更糟。
RENDER_TIMEOUT = 10.0

#: 一次导出的**总**预算。⚠️ 与上面是同一个约束：图 ≤ 10s + Mermaid ≤ 20s = 30s，
#: 正好压在 `file_export` 的工具超时上（`agent_tool_kb_timeout`）。真实耗时远小于此
#: （单图约 0.3~2.2s）。
TOTAL_BUDGET = 10.0


def render_timeout() -> float:
    """单图预算：平台配置 › 智能调度 › 报告链（**调用时现读** ⇒ 改完即生效）。

    上面的常量只是默认档/兜底：`Settings` 缺字段（测试里的极简 settings、老配置）
    或被写成 ≤0 时回落到它，⛔ 不抛。
    """
    from ..config import settings

    try:
        value = float(settings.agent_chart_render_timeout)
    except Exception:  # noqa: BLE001 —— 读配置不该让一次导出失败
        return RENDER_TIMEOUT
    return value if value > 0 else RENDER_TIMEOUT


def total_budget() -> float:
    """一次导出的总预算（所有图合计）：同上，调用时现读。"""
    from ..config import settings

    try:
        value = float(settings.agent_chart_render_total_budget)
    except Exception:  # noqa: BLE001
        return TOTAL_BUDGET
    return value if value > 0 else TOTAL_BUDGET


#: 画布尺寸。导出件按 900px 宽排版，2 倍图（`device_scale_factor=2`）足够清晰。
_WIDE = (900, 480)
_SQUARE = (640, 520)

#: 小于这个字节数基本就是空白图（900×480 的纯白 PNG 约 3~4KB，有内容通常 >15KB）。
_MIN_PNG_BYTES = 4000

#: 关页预算。⛔ 关得慢不该把**已经画好的图**丢掉（超时那一刻图往往已经在手上）。
_CLOSE_TIMEOUT = 1.0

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


def _shape_of(option: dict) -> str:
    """日志里带上的「图型(点数)」。排查超时只看一句「超时了」什么也判不出来 ——
    得先知道是图本身太重（几百个点 / 地图片）还是浏览器卡住了。"""
    series = option.get("series") if isinstance(option, dict) else None
    if not isinstance(series, list) or not series:
        return "?"
    kinds = "/".join(str(s.get("type") or "?") for s in series[:3] if isinstance(s, dict))
    points = sum(len(s["data"]) for s in series
                 if isinstance(s, dict) and isinstance(s.get("data"), list))
    return f"{kinds}({points} 点)"


def _fmt_phases(phases: list[tuple[str, float]]) -> str:
    return " ".join(f"{name}={cost:.2f}s" for name, cost in phases)


async def _close_quietly(page) -> None:
    t0 = time.perf_counter()
    try:
        await asyncio.wait_for(page.close(), timeout=_CLOSE_TIMEOUT)
    except asyncio.TimeoutError:
        # 图已经画好了，关得慢就放弃等待（⛔ 不能因为关页把结果丢掉）
        logger.warning("chart 页面关闭超过 %.1fs，已放弃等待", _CLOSE_TIMEOUT)
    except Exception as e:      # noqa: BLE001 —— 关页失败不该影响导出
        logger.warning("chart 页面关闭失败：%s", type(e).__name__)
    else:
        cost = time.perf_counter() - t0
        if cost > 0.5:
            logger.info("chart 页面关闭 %.2fs（偏慢）", cost)


async def _close_page(page) -> None:
    """关页 —— **被取消之后也必须跑到完**。

    🔴 超时那一页带着 1800×960 的 canvas 和已注册的 4.6MB 地图。`wait_for` 取消的
    只是**等待**，页面本身还开在 chromium 里 —— 漏几张之后整个浏览器越来越慢，
    最后连正常大小的图也撞超时（用户：「五次就成功了一次」）。⇒ 关页放进独立 task，
    取消只中断等待、不中断关闭。
    """
    task = asyncio.ensure_future(_close_quietly(page))
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        pass                    # 关闭已在后台跑，⛔ 不再 await（否则又把它打断一次）


async def _render_one(browser, option: dict) -> bytes | None:
    # 🔴 `_octoMap` 是给前端/本函数看的**渲染说明**，不是 ECharts 配置。
    # 先摘掉再交给 setOption（ECharts 对未知顶层键不报错，但没必要把说明塞给它）。
    meta = option.get("_octoMap") if isinstance(option, dict) else None
    payload = option
    if isinstance(meta, dict):
        payload = {k: v for k, v in option.items() if not str(k).startswith("_octo")}
    w, h = _SQUARE if payload.get("series", [{}])[0].get("type") == "pie" else _WIDE

    # 🆕 逐阶段计时：超时那条日志里必须带着"卡在哪一步"。没有它，用户贴一行
    # 「超时（6.0s）」我们只能猜（2026-11-05，用户第二次报障时的实际处境）。
    phases: list[tuple[str, float]] = []
    started = time.perf_counter()
    last = [started]

    def mark(name: str) -> None:
        now = time.perf_counter()
        phases.append((name, now - last[0]))
        last[0] = now

    page = None
    try:
        page = await browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=2)
        mark("new_page")
        await page.set_content(_PAGE)
        mark("set_content")
        await page.add_script_tag(path=str(CHART_JS))
        mark("echarts_js")
        if isinstance(meta, dict) and meta.get("pack"):
            # 地图边界不入 option（几 MB），导出时按包键取后注册。
            from .map_registry import get_pack_json

            # 🔴🔴 **必须是已序列化的 JSON 字符串，⛔ 不能是对象**（2026-11-05 实测）：
            # 4.6MB 的 GeoJSON 当对象过 CDP，Playwright 要逐层序列化几万个嵌套数组，
            # `registerMap` 量到 **2.7s + 1.5s**（M 系列 Mac 上！），整张地图 4.5~5.4s，
            # 而单图预算是 6s ⇒ 服务器上几乎每张都超时（用户：「五次就成功了一次」）。
            # 同一个包改传 `JSON.stringify` 后的字符串：**0.23s + 0.09s**，整图 0.9s。
            # ECharts 自己认字符串（内部 JSON.parse），画出来的图逐字节相同。
            # 序列化本身按包键缓存（一次导出里可能有好几张地图片），见 `get_pack_json`。
            bounds = get_pack_json(str(meta.get("pack") or ""))
            mark("map_json")
            if bounds is None:
                logger.warning("导出地图图失败：地图包 %s 未安装", meta.get("pack"))
                return None
            await page.evaluate(
                """([town, district, tfc, dfc]) => {
                    echarts.registerMap(town, tfc);
                    echarts.registerMap(district, dfc);
                }""",
                [meta.get("townMap"), meta.get("districtMap"), bounds[0], bounds[1]],
            )
            mark("registerMap")
        await page.evaluate(
            """([option, w, h]) => {
                const el = document.getElementById('c');
                el.style.width = w + 'px';
                el.style.height = h + 'px';
                const ch = echarts.init(el, null, {renderer: 'canvas'});
                ch.setOption(option);
                window.__ch = ch;
            }""",
            [payload, w, h],
        )
        mark("setOption")
        # canvas 渲染器是同步画的，但等两帧更稳（字体加载、布局）
        await page.evaluate(
            "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
        )
        mark("raf")
        el = await page.query_selector("#c")
        if el is None:
            return None
        png = await el.screenshot()
        mark("screenshot")
        if not png or len(png) < _MIN_PNG_BYTES:
            # 高度可疑：多半是空白画布（option 里没有可画的点）
            logger.warning("chart 渲染出的图疑似空白（%d 字节）", len(png or b""))
            return None
        logger.info("chart 渲染完成 %s 用时 %.2fs（%s）",
                    _shape_of(option), time.perf_counter() - started, _fmt_phases(phases))
        return png
    except asyncio.CancelledError:
        # 走到这里基本就是撞了单图预算（实际值由调用方给，可能被总预算压小）——
        # 把"卡在哪一步"留在日志里再抛
        logger.warning("chart 渲染被取消（撞了单图预算）：%s 已完成 %s",
                       _shape_of(option), _fmt_phases(phases))
        raise
    finally:
        if page is not None:
            await _close_page(page)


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
            png = await asyncio.wait_for(_render_one(browser, option),
                                         timeout=render_timeout())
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
        total = total_budget()
        single = render_timeout()
        for source in sources:
            spec, why = parse_spec(source)
            if spec is None:
                failures.append(why)
                continue
            option, why = build_option(spec, dataset)
            if option is None:
                failures.append(why)
                continue

            # 🔴 单图预算还得**受剩下的总预算封顶**：否则最后一张图可以从第 9.9s 开始
            # 再跑满 10s ⇒ 整个导出越过 `file_export` 的 30s 工具超时，结果是
            # "整个文件没导出来"，比"这张图降级"糟得多。
            left = total - (time.monotonic() - started)
            if left <= 0:
                logger.warning("chart 渲染总预算 %ss 耗尽，剩余图降级为代码块", total)
                failures.append("图形渲染超时，部分图表按源码保留")
                break
            budget = min(single, left)
            try:
                png = await asyncio.wait_for(_render_one(browser, option), timeout=budget)
            except asyncio.TimeoutError:
                logger.warning("chart 渲染超时（%.1fs），该图降级为代码块：%s",
                               budget, _shape_of(option))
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
