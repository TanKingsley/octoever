"""`chart_render._render_one` 的地图注册：GeoJSON **必须以 JSON 字符串**过 CDP。

🔴 这条判据的来历（2026-11-05，用户报障：「为啥一直超时啊，五次就成功了一次」）：

地图包是 3.2MB（乡镇）+ 1.35MB（区县）的 GeoJSON。把它**当对象**交给
`page.evaluate` 时，Playwright 要逐层序列化几万个嵌套数组 —— 实测（M 系列 Mac）
`registerMap` 单独就要 2.7s + 1.5s，整张地图 4.5~5.4s；而单图预算是 6s，
服务器（2 核）上几乎每张都撞线。改传 `JSON.stringify` 后的字符串后
**0.23s + 0.09s**，整图 0.9s，画出来的 PNG 与改前**逐字节相同**（md5 一致）。

⚠️ 真浏览器不在 CI 里，所以这里用假 page 把"过了 CDP 的是什么类型"钉住 ——
这是那条性能差异的唯一成因，也正好是"改回对象"时唯一会变的东西。
"""

from __future__ import annotations

import asyncio
import json

import pytest

from octoever.utils import chart_render, map_registry

_TOWNS = {
    "type": "FeatureCollection",
    "features": [{
        "type": "Feature",
        "properties": {"name": "甲街道"},
        "geometry": {"type": "Polygon",
                     "coordinates": [[[120.1, 30.2], [120.2, 30.2],
                                      [120.2, 30.3], [120.1, 30.2]]]},
    }],
}
_DISTRICTS = {"type": "FeatureCollection", "features": []}


class _FakeEl:
    async def screenshot(self) -> bytes:
        return b"x" * 5000          # 必须 > `_MIN_PNG_BYTES`，否则被当成空白图


class _FakePage:
    def __init__(self, calls: list) -> None:
        self.calls = calls

    async def set_content(self, html: str) -> None:
        return None

    async def add_script_tag(self, **_kw) -> None:
        return None

    async def evaluate(self, script: str, arg=None):
        self.calls.append((script, arg))
        return None

    async def query_selector(self, _sel: str):
        return _FakeEl()

    async def close(self) -> None:
        return None


class _FakeBrowser:
    def __init__(self, calls: list) -> None:
        self.calls = calls

    async def new_page(self, **_kw) -> _FakePage:
        return _FakePage(self.calls)


def _map_option() -> dict:
    return {
        "xAxis": {"type": "category", "data": ["甲街道"]},
        "yAxis": {"type": "value"},
        "series": [{"type": "map", "data": [{"name": "甲街道", "value": 3}]}],
        "_octoMap": {"pack": "3301", "townMap": "octo-map-town:3301",
                     "districtMap": "octo-map-district:3301"},
    }


def test_map_geojson_crosses_cdp_as_a_json_string(monkeypatch):
    """🔴 传对象 ⇒ 单图 4~5s（服务器上必超时）；传字符串 ⇒ 0.9s。图逐字节相同。"""
    map_registry.clear_cache()      # 别让本机真地图包（`data/maps/`）污染这条判据
    monkeypatch.setattr(map_registry, "get_pack",
                        lambda key: {"towns": _TOWNS, "districts": _DISTRICTS})
    calls: list = []
    png = asyncio.run(chart_render._render_one(_FakeBrowser(calls), _map_option()))
    assert png, "假 page 应当画出一张非空图"

    reg = next(arg for script, arg in calls if "registerMap" in script)
    assert isinstance(reg[2], str) and isinstance(reg[3], str), (
        "地图边界必须序列化成 JSON 字符串再过 CDP —— 传对象时 Playwright 逐层"
        "序列化几万个嵌套数组，实测把单张地图从 0.9s 拖到 4.5s+，必撞 6s 预算")
    # 序列化不能改变内容（⛔ 不是 `str(obj)`，那会得到 Python repr、ECharts 解析不了）。
    assert json.loads(reg[2]) == _TOWNS
    assert json.loads(reg[3]) == _DISTRICTS
    # 包键取自 `_octoMap`，不是地图包自己报的名字。
    assert reg[0] == "octo-map-town:3301" and reg[1] == "octo-map-district:3301"


class _HangingEl:
    async def screenshot(self) -> bytes:
        await asyncio.sleep(3600)       # 永远画不完 —— 模拟撞 RENDER_TIMEOUT


class _SlowClosingPage:
    """页面开着（大 canvas + 已注册的地图），关起来要 0.2s。"""

    def __init__(self) -> None:
        self.closed = False

    async def set_content(self, html: str) -> None:
        return None

    async def add_script_tag(self, **_kw) -> None:
        return None

    async def evaluate(self, script: str, arg=None):
        return None

    async def query_selector(self, _sel: str):
        return _HangingEl()

    async def close(self) -> None:
        await asyncio.sleep(0.2)
        self.closed = True


class _OnePageBrowser:
    def __init__(self, page) -> None:
        self.page = page

    async def new_page(self, **_kw):
        return self.page


def test_timeout_does_not_leak_the_page():
    """🔴 被取消（超时）之后页面必须**在后台关掉**。

    漏一页就是漏一个 1800×960 的 canvas + 已注册的 4.6MB 地图；漏几张之后
    chromium 越来越慢，'偶尔成功一次'就是这么来的（2026-11-05 用户报障）。
    """
    page = _SlowClosingPage()
    option = {"xAxis": {"type": "category", "data": ["a"]}, "yAxis": {"type": "value"},
              "series": [{"type": "bar", "data": [1]}]}

    async def scenario():
        task = asyncio.ensure_future(
            chart_render._render_one(_OnePageBrowser(page), option))
        await asyncio.sleep(0.05)          # 让它走到 screenshot 那一步卡住
        task.cancel()                      # 第一次：就是 `wait_for` 超时那一下
        await asyncio.sleep(0.01)          # 此时已在 finally 里等关闭
        task.cancel()                      # 第二次：真实场景里 wait_for / 收尾还会再取消一次
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0.5)           # 关闭在后台跑，不该被这些取消一起打断

    asyncio.run(scenario())
    assert page.closed, "超时被取消后页面必须在后台关掉，否则每超时一次就漏一页"


class _DeadBrowser:
    def is_connected(self) -> bool:
        return False


class _LiveBrowser:
    def is_connected(self) -> bool:
        return True


def _mermaid():
    from octoever.utils import mermaid_render as mr
    return mr


def test_ensure_browser_rebuilds_after_the_browser_died(monkeypatch):
    """🔴 死句柄（chromium 崩了 / 被 OOM 杀了）必须重建 —— 不能一直返回它。

    以前只判 `is not None`：之后每次 `new_page()` 都卡到超时，界面上看起来像
    "这张图太重了"，日志里也只有一句「渲染超时」。
    """
    mr = _mermaid()
    dead = _DeadBrowser()
    monkeypatch.setattr(mr, "_browser", dead)
    monkeypatch.setattr(mr, "_playwright", None)
    launched = []

    async def fake_launch():
        launched.append(1)
        mr._browser = _LiveBrowser()
        return mr._browser

    monkeypatch.setattr(mr, "_launch", fake_launch)
    got = asyncio.run(mr.ensure_browser())
    assert launched == [1], "连接已断开时必须重新起一个 chromium"
    assert got is not dead and got is mr._browser


def test_ensure_browser_reuses_a_live_browser(monkeypatch):
    mr = _mermaid()
    live = _LiveBrowser()
    monkeypatch.setattr(mr, "_browser", live)

    async def boom():
        raise AssertionError("连接还在就⛔ 不该重建 chromium")

    monkeypatch.setattr(mr, "_launch", boom)
    assert asyncio.run(mr.ensure_browser()) is live


def test_one_slow_chart_cannot_eat_more_than_the_total_budget(monkeypatch):
    """🔴 单图预算必须被「剩下的总预算」封顶。

    否则最后一张图可以从第 9.9s 开始再跑满 10s ⇒ 整个导出越过 `file_export` 的
    30s 工具超时 ⇒ **整个文件都没导出来**，比这张图降级糟得多。
    """
    spec = json.dumps({"type": "bar", "title": "%s", "x": "month", "series": ["cases"]},
                      ensure_ascii=False)
    content = "".join(f"```chart\n{spec % t}\n```\n" for t in ("甲", "乙"))
    dataset = {"columns": ["month", "cases"],
               "rows": [{"month": "2026-06", "cases": 1}, {"month": "2026-07", "cases": 2}]}
    calls = []

    async def fake_render(browser, option):
        calls.append(1)
        await asyncio.sleep(0.4)        # 慢图：远超被压小的预算
        return b"x" * 5000

    async def fake_browser():
        return object()

    monkeypatch.setattr(chart_render, "available", lambda: True)
    monkeypatch.setattr(chart_render, "_render_one", fake_render)
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_chart_render_timeout", 5.0)
    monkeypatch.setattr(settings, "agent_chart_render_total_budget", 0.05)
    monkeypatch.setattr(_mermaid(), "ensure_browser", fake_browser)

    images, failures = asyncio.run(chart_render.render_all(content, dataset))
    assert images == {}, "单图不许越过总预算把图渲染出来（那会让整次导出被工具超时杀掉）"
    assert "图表渲染超时" in failures
    assert len(calls) == 1, "总预算被吃掉之后就⛔ 不该再开下一张"


def test_pack_json_is_cached_and_cleared_with_the_pack(monkeypatch):
    """一次导出里五六张地图片，序列化只算一次；换包后必须跟着失效。"""
    map_registry.clear_cache()
    monkeypatch.setattr(map_registry, "get_pack",
                        lambda key: {"towns": _TOWNS, "districts": _DISTRICTS})
    first = map_registry.get_pack_json("3301")
    assert isinstance(first, tuple) and len(first) == 2
    assert first is map_registry.get_pack_json("3301"), "同一包必须复用已序列化的结果"
    map_registry.clear_cache()
    second = map_registry.get_pack_json("3301")
    assert second == first and second is not first, "清缓存后必须重新序列化（拿到的是新元组）"
    # 没装的包 ⇒ None（调用方按「没有地图」降级，⛔ 不是空字符串）
    monkeypatch.setattr(map_registry, "get_pack", lambda key: None)
    assert map_registry.get_pack_json("9999") is None


def test_render_budgets_come_from_platform_settings(monkeypatch):
    """两档预算都从平台配置现读；脏值（≤0）回落默认档，⛔ 不许变成零预算。

    🔴 零预算的失效形态是**每一张图都 "超时" 降级** —— 看起来像渲染后端坏了，
    实际是配置被写成 0；所以「≤0 ⇒ 回落」必须钉住。
    """
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_chart_render_timeout", 3.5)
    monkeypatch.setattr(settings, "agent_chart_render_total_budget", 7.5)
    assert chart_render.render_timeout() == 3.5
    assert chart_render.total_budget() == 7.5

    monkeypatch.setattr(settings, "agent_chart_render_timeout", 0)
    monkeypatch.setattr(settings, "agent_chart_render_total_budget", -1)
    assert chart_render.render_timeout() == chart_render.RENDER_TIMEOUT
    assert chart_render.total_budget() == chart_render.TOTAL_BUDGET


MUTATIONS = [
    ("CR1 地图边界又当对象过 CDP（单图 4.5s+ ⇒ 服务器上几乎每张都超时降级）",
     "src/octoever/utils/map_registry.py",
     '    out = (json.dumps(pack.get("towns") or {"type": "FeatureCollection", "features": []},\n'
     '                      ensure_ascii=False),\n'
     '           json.dumps(pack.get("districts") or {"type": "FeatureCollection", "features": []},\n'
     '                      ensure_ascii=False))\n',
     '    out = ((pack.get("towns") or {"type": "FeatureCollection", "features": []}),\n'
     '           (pack.get("districts") or {"type": "FeatureCollection", "features": []}))\n',
     "tests/test_chart_render.py::test_map_geojson_crosses_cdp_as_a_json_string"),
    ("CR2 序列化缓存不跟 `clear_cache()` 一起失效（换了包还画旧边界，且不报错）",
     "src/octoever/utils/map_registry.py",
     "        _CACHE.clear()\n        _JSON_CACHE.clear()\n",
     "        _CACHE.clear()\n",
     "tests/test_chart_render.py::test_pack_json_is_cached_and_cleared_with_the_pack"),
    ("CR3 超时取消时直接把关闭 await 掉（取消会连带打断关闭 ⇒ 每超时一次漏一页）",
     "src/octoever/utils/chart_render.py",
     "    task = asyncio.ensure_future(_close_quietly(page))\n"
     "    try:\n"
     "        await asyncio.shield(task)\n"
     "    except asyncio.CancelledError:\n"
     "        pass                    # 关闭已在后台跑，⛔ 不再 await（否则又把它打断一次）\n",
     "    task = asyncio.ensure_future(_close_quietly(page))\n"
     "    await task\n",
     "tests/test_chart_render.py::test_timeout_does_not_leak_the_page"),
    ("CR5 单图预算不再受总预算封顶（最后一张图能把整次导出拖过 30s 工具超时）",
     "src/octoever/utils/chart_render.py",
     "            budget = min(RENDER_TIMEOUT, left)\n",
     "            budget = RENDER_TIMEOUT\n",
     "tests/test_chart_render.py::test_one_slow_chart_cannot_eat_more_than_the_total_budget"),
    ("CR4 `ensure_browser` 又只判 `is not None`（死句柄一直返回 ⇒ 之后每张图都卡到超时）",
     "src/octoever/utils/mermaid_render.py",
     "    if _browser is not None:\n        if _is_alive(_browser):\n            return _browser\n",
     "    if _browser is not None:\n        return _browser\n",
     "tests/test_chart_render.py::test_ensure_browser_rebuilds_after_the_browser_died"),

    ("CR6 单图预算无视平台配置（界面改了，渲染仍按写死的 10s）",
     "src/octoever/utils/chart_render.py",
     "    return value if value > 0 else RENDER_TIMEOUT\n",
     "    return RENDER_TIMEOUT\n",
     "tests/test_chart_render.py::test_render_budgets_come_from_platform_settings"),

    ("CR7 总预算无视平台配置（多图导出仍按写死的 10s 截断）",
     "src/octoever/utils/chart_render.py",
     "    return value if value > 0 else TOTAL_BUDGET\n",
     "    return TOTAL_BUDGET\n",
     "tests/test_chart_render.py::test_render_budgets_come_from_platform_settings"),
]
