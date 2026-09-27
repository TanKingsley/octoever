"""智能调度的样式**基准**：字号 / 行高 / 间距 / 圆角 / 深色可达性。

### 为什么要有这个文件

2026-09-27 之前 `agent.css` 有 15 档字号，其中 10/10.5、11/11.5、12/12.5、13/13.5
四对只差 0.5px —— 1x 屏上根本分不出来，等于每个新组件都重新决定一次"这里该小一号
还是小半号"。行高 6 档、圆角 7 种写法、间距全是散值，同一个病。**根因不是"不好看"，
是"没有基准"**（`:root` 里有颜色/字号/阴影/字体四组 token，唯独没有 spacing）。

所以这里把基准**写死成断言**：以后新增样式要么从既有档位里挑，要么来改这个文件并说明
理由 —— 而不是又悄悄多出半档。

### 判据为什么是"取值集合 ⊆ 白名单"而不是逐行精确比对

逐行比对会把每一次无害的重排都变成红。真正要防的是**集合变大**（多出一个档位）。
⚠️ 代价：这个形状**挡不住"把一处 11px 改成别的已有档位"**（集合没变）—— 那属于设计
决定，不是漂移，不归闸门管。

### 深色那两条：把"接上"与"接得对"分开测

`[data-theme="dark"]` 有 10 条规则一度**永远不生效**（`agent-dist/index.html` 硬编码
`data-theme="light"`、且不读 `nl2sql-theme`，而门户 9 个 html 都读）。这不报错、不白屏，
只是用户在门户切了深色、进这个模块变白 ⇒ 只有断言能拦。接上之后还有第二层：
深色下不能留"浅底深字"的硬编码（`#a02020` 那类），否则底变深、字还是深红 = 读不见。

本仓铁律：**没红的用例是空用例** —— 每条用例的变异写在 docstring 里，改完按变异跑一遍。
"""

from __future__ import annotations

import re
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
_CSS = _REPO / "src" / "octoever" / "static" / "css" / "agent.css"
_INDEX_SRC = _REPO / "frontend-agent" / "index.html"
_INDEX_DIST = _REPO / "src" / "octoever" / "static" / "agent-dist" / "index.html"
_PORTAL_INDEX = _REPO / "src" / "octoever" / "static" / "index.html"

# 允许的档位。加档位 = 改这里 + 一条理由，别在 CSS 里就地发明。
_FONT_SIZES = {"9px", "11px", "12px", "13px", "15px", "17px", "20px", "22px", "0"}
#                     ↑ 9px 是 `.tp-round>summary::before` 的 ▸ 三角，刻意比同级文字小一档
_LINE_HEIGHTS = {"1", "1.2", "1.4", "1.6", "1.75", "1.9"}
_GAP = {"var(--space-1)", "var(--space-2)", "var(--space-3)",
        "var(--space-4)", "var(--space-5)", "0", "1px"}
#  `0 2px 2px 0` 是侧栏那枚激活竖条的半圆端；`50%` 是头像/圆点
_RADII = {"var(--radius)", "var(--radius-sm)", "var(--radius-xs)",
          "var(--radius-pill)", "var(--radius-code)", "50%", "0 2px 2px 0"}

# 「浅底深字」三兄弟：值只能出现在 token 定义行里
_TEXT_TOKENS = ("--c-warning-text", "--c-success-text", "--c-danger-text")


def _strip_comments(css: str) -> str:
    """抹掉注释，**保留行数**（换行照数补回去）。

    🔴 这一步不是洁癖：`--c-warning-light` 就出现在深色块的一句注释里
    （"原文这里写的是深色下 `--c-warning-light` 没被覆盖…"），于是"块里有没有这个
    token"这种**字符串包含**判据在**声明被删掉之后依然绿** —— 我自己写这条时踩了，
    变异测试当场打红。判据必须是"声明在不在"，而最快的办法是先把注释拿掉。
    """
    return re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), css, flags=re.DOTALL)


def _css() -> str:
    return _strip_comments(_CSS.read_text(encoding="utf-8"))


def _values(css: str, prop: str) -> set[str]:
    """某个属性的**全部取值**（去重）。用 `(?<![-\\w])` 挡掉 `row-gap`/`border-top-radius`。"""
    return set(re.findall(rf"(?<![-\w]){prop}:([^;{{}}]+)", css))


def _dark_block() -> str:
    m = re.search(r'\[data-theme="dark"\]\s*\{(.*?)\}', _css(), re.DOTALL)
    assert m, "深色块没了 —— 要么被删了，要么花括号被打断（那会让这条静默跳过）"
    return m.group(1)


def test_font_size_scale_是闭集():
    """字号只有白名单里那几档。

    变异：把任意一处 `font-size:11px` 改成 `font-size:10.5px`（回到收敛前那半档）⇒ 红。
    """
    bad = _values(_css(), "font-size") - _FONT_SIZES
    assert not bad, f"字号越界（新增档位要改 _FONT_SIZES 并写理由）：{sorted(bad)}"


def test_line_height_是闭集():
    """变异：把任意一处 `line-height:1.75` 改成 `1.72` ⇒ 红。"""
    bad = _values(_css(), "line-height") - _LINE_HEIGHTS
    assert not bad, f"行高越界：{sorted(bad)}"


def test_gap_必须走_spacing_token():
    """间距只有 5 档 token（外加 0/1px）。变异：把任意 `gap:var(--space-3)` 改回 `gap:7px` ⇒ 红。"""
    bad = _values(_css(), "gap") - _GAP
    assert not bad, f"gap 越界（0/1px 之外的间距都要用 --space-N）：{sorted(bad)}"


def test_border_radius_必须走_token():
    """圆角只有 token + 两个形状值。变异：把任意 `border-radius:var(--radius-pill)` 改成 `10px` ⇒ 红。"""
    bad = _values(_css(), "border-radius") - _RADII
    assert not bad, f"圆角越界：{sorted(bad)}"


def test_浅底深字只准出现在_token_定义行():
    """`#a02020` / `#0a7a55` / `#92610a` 这类"浅色底上的深字"，深色下会变成深底上的深字。

    它们必须收在 `--c-*-text` 里（深色块负责给亮值），不能散在规则里 —— 散着写就得
    给每条规则再补一条 `[data-theme="dark"]` 覆盖，而 2026-09-27 之前正是这么干的：
    8 处里补了 3 处、漏了 5 处。

    变异：把任意一处 `color:var(--c-danger-text)` 改回 `color:#a02020` ⇒ 红。
    """
    css = _css()
    offenders = []
    for tok in _TEXT_TOKENS:
        # 浅色块与深色块各有一处定义，两个值都要收着（漏一个就有一半主题没字色）
        hexes = re.findall(rf"{tok}:\s*(#[0-9a-fA-F]{{6}})", css)
        assert hexes, f"{tok} 没了 —— 深色下就没有对应的亮色可切"
        for hexv in hexes:
            for ln in css.splitlines():
                low = ln.lower()
                if hexv.lower() not in low:
                    continue
                # ⚠️ 判据必须是「这一行里 {token}: {值} 紧邻」，**不能**用行首锚 ——
                #    浅色块是 `--c-warning: …; --c-warning-light: …; --c-warning-text: #92610a;`
                #    一整行挤了三个 token，行首锚会把定义行自己判成违规。
                if f"{tok}: {hexv}".lower() in low:
                    continue
                offenders.append(f"{hexv} → {ln.strip()[:64]}")
    assert not offenders, "深色下会变成『深底深字』：" + "；".join(offenders)


def test_深色块覆盖四个浅底_token():
    """`*-light` 在深色下必须都换掉，否则"琥珀底 + 深琥珀字"会变成深色界面里一块近白底。

    变异：删掉深色块里的 `--c-warning-light` 那行 ⇒ 红。
    """
    dark = _dark_block()
    missing = [t for t in ("--c-success-light", "--c-warning-light",
                           "--c-danger-light", "--c-info-light") if t not in dark]
    assert not missing, f"深色下仍是近白底：{missing}"


def test_主题脚本在源与产物里都存在且与门户逐字相同():
    """`agent.css` 只被 `agent-dist/index.html` 一个文档加载。

    那个文档必须**在 JS 起来之前**按门户同一个 localStorage 键设好 `data-theme` ——
    否则深色块是死的（用户在门户切深色、进这里变白），而且晚一步就是"先白后黑"闪一下。

    ⚠️ 同时测**源**与**产物**：产物入库、必须与源码同批重建，只改源不重建 =
    线上还是旧行为（本仓 frontend-*/dist 的既有坑）。

    变异：删掉 dist/index.html 里那行 `setAttribute` ⇒ 红。
    """
    assert _INDEX_DIST.exists(), "产物不存在 —— 忘了 npm run build？"
    lines = []
    for f in (_INDEX_SRC, _INDEX_DIST, _PORTAL_INDEX):
        hits = [ln.strip() for ln in f.read_text(encoding="utf-8").splitlines()
                if "documentElement.setAttribute" in ln and "nl2sql-theme" in ln]
        assert len(hits) == 1, f"{f.name} 里主题脚本有 {len(hits)} 处（应为 1）"
        lines.append(hits[0])
    assert lines[0] == lines[2], "智能调度那份与门户那份不再逐字相同（两处同源，要一起改）"
    assert lines[0] == lines[1], "源与产物不一致 —— 改了 index.html 但没重建 agent-dist"
