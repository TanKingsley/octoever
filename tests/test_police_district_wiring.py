"""研判壳：辖区分布**回到研判总览**（2026-11-29 第三稿）。

## 为什么回来

第二稿的总览是纯运维面，用户否了：「几块区域显示的内容全是和研判密切相关
但是并不重要的信息……辖区警情与重复占比、公安数据源接入比这个要好」。
辖区分布按**案发地**（`source=case`）接入，回答的是「案子发生在哪」——
这是研判的背景态势，不是第一稿那种没有信息量的「案件总数」单值。

## 本文件钉的判据

1. 辖区卡真的接了 `geo?source=case`（⛔ 默认的 `victim`：那是受害人常住地址，
   是另一张图；两边混用不报错，数字会端错）。
2. `days=0`（全部案件）：演示库止于 2026-06 前后，按「今天」往回 N 天会全 0，
   那会被读成「辖区没有警情」。
3. 四态 `ok / disabled / denied / error` 分开画，⛔ 不可用画成 0。
4. 地址未匹配**单列**，⛔ 不分摊到区（分摊会让地图显得「覆盖全市」，是假的）。
5. 横幅⛔ 还说「辖区分布在大屏」—— 它现在就在这一屏。
"""

from __future__ import annotations

import re
from pathlib import Path

SHELL = Path("src/octoever/static/investigation-dist")
LIVE = SHELL / "packs/police/live.js"
HTML = SHELL / "index.html"


def _ov() -> str:
    return LIVE.read_text(encoding="utf-8").split(
        "async function loadOverview(container)", 1)[1].split(
        "function injectOverviewStyle()", 1)[0]


def test_district_card_queries_the_case_source_with_no_window():
    """`source=case` + `days=0`：案发地、全部案件。两种口径⛔ 互为替代。"""
    ov = _ov()
    assert 'fetchSafe("/api/v1/stats/bigscreen/geo?source=case&days=0")' in ov, (
        "辖区卡没按案发地取数（漏了 source=case 会端出「受害人住哪」那张图）")


def test_district_four_states_are_not_painted_as_zero():
    ov = _ov()
    assert 'st = g ? String(g.status || "") : ""' in ov, "没有判 geo 的 status"
    assert '} else if (st !== "ok") {' in ov, (
        "disabled/denied/error 会落进正常分支 ⇒ 被画成 0 起")
    for why in ("这套数据不可用", "权限拒绝", "取数出错"):
        assert why in ov, "四态文案缺了「%s」" % why
    assert "⛔ 不可用不是「0 起」" in ov, "没有写明「不可用 ≠ 0」"


def test_unmatched_addresses_are_listed_separately():
    """地址匹配不上 ⇒ 单列；⛔ 分摊到区（会让分布显得覆盖全市）。"""
    ov = _ov()
    assert "const un = (g.unmatched && Number(g.unmatched.victims)) || 0;" in ov, (
        "没有单列未匹配的地址数")
    assert 'bar("地址未匹配", un, "is-warn"' in ov, "未匹配没有单独一行（或没有独立色档）"
    assert "⛔ 不分摊到区" in ov, "没有写明未匹配不分摊"
    assert "unknown_districts" in ov, "地址不在区县名单时没有如实提示"


def test_banner_no_longer_points_districts_to_the_bigscreen():
    m = re.search(r'data-live-text="([^"]+)"', HTML.read_text(encoding="utf-8"))
    assert m, "首页横幅没有 `data-live-text`"
    banner = m.group(1)
    assert "辖区警情分布" in banner, "横幅没写辖区分布已经接在这一屏"
    assert "案件规模/辖区分布在警情大屏" not in banner, (
        "横幅还说辖区在大屏 ⇒ 读者会以为这一屏的辖区卡是假的")
    assert "辖区" not in banner.split("没有数据来源", 1)[-1], (
        "辖区被列进了「没有数据来源」的名单")


MUTATIONS = [
    ("DW1 辖区卡漏了 `source=case`（端出「受害人住哪」那张图）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     'fetchSafe("/api/v1/stats/bigscreen/geo?source=case&days=0")',
     'fetchSafe("/api/v1/stats/bigscreen/geo?days=0")',
     "tests/test_police_district_wiring.py::"
     "test_district_card_queries_the_case_source_with_no_window"),

    ("DW2 辖区四态不分（不可用被画成 0 起）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '} else if (st !== "ok") {',
     '} else if (false) {',
     "tests/test_police_district_wiring.py::"
     "test_district_four_states_are_not_painted_as_zero"),

    ("DW3 未匹配地址不分摊也不单列（分布显得覆盖全市）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "const un = (g.unmatched && Number(g.unmatched.victims)) || 0;",
     "const un = 0;",
     "tests/test_police_district_wiring.py::"
     "test_unmatched_addresses_are_listed_separately"),

    ("DW4 横幅又说辖区在大屏（读者以为辖区卡是假的）",
     "src/octoever/static/investigation-dist/index.html",
     "辖区警情分布、公安数据源心跳",
     "辖区警情分布（另见警情大屏）、公安数据源心跳。案件规模/辖区分布在警情大屏，不在研判页",
     "tests/test_police_district_wiring.py::"
     "test_banner_no_longer_points_districts_to_the_bigscreen"),
]
