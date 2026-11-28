"""研判壳「研判驾驶舱」（2026-11-28，从智能调度搬进来的第 1 页）。

## 为什么钉这几条

1. **导航项 / 页面 / 加载器三处必须同时加**。`framework.js::switch()` 第一句是
   `if (!P.pages[name]) name = P.home;` —— 只加导航项 ⇒ 点进去**静默回首页**，
   没有任何报错（「列加了」≠「接线了」的又一个实例）。
2. **0 样本 ⛔ 画成一排 0 的砖**。窗口内 0 条运行 = 没有样本；把 p50 画成 0ms、
   把失败画成 0 次，是把「不知道」说成「测过了，很好」。
3. **截断必须说出口**。台账每页 5000 条，超了只统计前 5000 —— ⛔ 说成全窗口。
4. **台账关闭 ≠ 没跑过**。`enabled=false` 是「以后不记了」，历史行照常统计。
5. **ESM 没有语法闸**。`node --check` 对 `export` 直接 `SyntaxError`；
   `test_police_sources_runs_wiring.py:243` 也写了「别 rglob」。
   ⇒ 拷成 `.mjs` 再 `--check`（本文件顺带把 `entity-graph-option.js` 也补上）。
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

SHELL = Path("src/octoever/static/investigation-dist")
LIVE = SHELL / "packs/police/live.js"
VIEWS = SHELL / "packs/police/views.js"
MANIFEST = SHELL / "packs/police/manifest.js"
INDEX = SHELL / "index.html"
OPS = SHELL / "framework/inv-ops.js"


def _src(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _nav_ids() -> list[str]:
    src = _src(MANIFEST)
    block = src.split("nav: [", 1)[1].split("]", 1)[0]
    return re.findall(r'id:\s*"([a-z_]+)"', block)


def _page_ids() -> list[str]:
    src = _src(VIEWS)
    block = src.split("window.PACK.pages = {", 1)[1].split(
        "window.PACK.afterRender", 1)[0]
    return re.findall(r"^  ([a-z_]+)\(", block, re.M)


def _loader_ids() -> list[str]:
    src = _src(LIVE)
    block = src.split("const LOADERS = {", 1)[1].split("};", 1)[0]
    return re.findall(r"([a-z_]+):\s*load", block)


def test_cockpit_page_is_wired_in_all_three_places():
    """少了任何一处都不报错：page 少 ⇒ 点进去回首页；loader 少 ⇒ 骨架永远不重画。"""
    assert "cockpit" in _nav_ids(), "导航里没有研判驾驶舱"
    assert "cockpit" in _page_ids(), (
        "`views.js` 没有 cockpit 页 —— `FW.switch` 会静默回首页")
    assert "cockpit" in _loader_ids(), (
        "`LOADERS` 没有 cockpit —— 点进去只会停在「正在载入…」")
    assert "cockpit" in _src(INDEX).split("data-live-pages=", 1)[1][:120], (
        "index.html 的 data-live-pages 没列 cockpit（横幅会把它当成演示页）")


def test_every_nav_item_has_a_page():
    """nav ⊆ pages：`FW.switch` 只认 `PACK.pages`。"""
    missing = [i for i in _nav_ids() if i not in _page_ids()]
    assert not missing, "导航项在 views.js 里没有对应页（点了会静默回首页）：%s" % missing
    assert not [i for i in _loader_ids() if i not in _nav_ids()], (
        "LOADERS 里有导航不存在的页")


def test_cockpit_reads_the_cockpit_endpoint_and_keeps_three_denominators():
    src = _src(OPS)
    assert '"/api/v1/investigation/cockpit?days=" + opsDays' in src
    # 三个分母：运行次数 / 失败 run / 失败步 —— 文案必须分开说。
    assert '"失败运行"' in src
    assert "同一轮可跨多档，不能与上面的次数相加" in src
    assert "政策拦截不是失败" in src


def test_zero_sample_is_not_a_row_of_zeros():
    src = _src(OPS)
    zero = src.split("if (sample === 0) {", 1)[1].split("var tiles =", 1)[0]
    assert "这是「没有样本」" in zero
    assert "opsGoRun" in zero, "空样本时没有给出去处（工作台）"
    assert "tileHTML(" not in zero, "0 样本仍然画了砖"
    assert "return;" in zero, "0 样本分支没有提前返回"


def test_truncated_sample_is_said_out_loud():
    src = _src(OPS)
    assert "if (truncated) {" in src
    assert "只统计了前 " in src and "部分样本" in src
    assert "win.total" in src, "截断时没有说出窗口内总数"


def test_null_percentile_is_a_dash_not_zero_ms():
    src = _src(OPS)
    assert ('if (ms === null || ms === undefined || !Number.isFinite(n)) return "—";'
            in src), "null 分位没有显示「—」（会被画成 0ms）"
    assert 'fmtMs(sum.p50_elapsed_ms)' in src
    assert 'fmtMs(sum.p90_elapsed_ms)' in src


def test_ledger_disabled_is_not_no_runs():
    src = _src(OPS)
    assert "data.enabled === false" in src
    assert "运行台账已关闭" in src
    assert "历史行照常统计" in src, "关闭台账时没有说历史仍在"


def test_stale_request_cannot_overwrite_newer_one():
    """连点 7/30 天：晚回来的旧请求不许盖掉新结果（切视图请求竞态）。"""
    src = _src(OPS)
    assert "var token = ++opsSeq;" in src
    assert "if (token !== opsSeq) return;" in src


def test_page_skeleton_has_no_demo_numbers():
    page = _src(VIEWS).split("cockpit() {", 1)[1].split("},", 1)[0]
    assert "正在载入" in page
    assert not re.search(r"\d", page.replace("载入", "")), (
        "骨架页里出现了数字（会被当成真实统计读）")


def test_esm_modules_parse():
    """ESM 语法闸：拷成 `.mjs` 再 `node --check`（`--check` 不认 `export`）。"""
    import tempfile

    node = shutil.which("node")
    if not node:
        pytest.skip("没有 node，无法做语法闸门")
    for path in (OPS, SHELL / "framework/entity-graph-option.js"):
        assert path.exists(), "%s 不存在" % path
        with tempfile.TemporaryDirectory() as d:
            copy = Path(d) / (path.stem + ".mjs")
            copy.write_text(_src(path), encoding="utf-8")
            r = subprocess.run([node, "--check", str(copy)],
                               capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, "%s 解析失败：\n%s" % (path, r.stderr)


MUTATIONS = [
    ("C1 导航加了驾驶舱、页面没加（点进去静默回首页）",
     "src/octoever/static/investigation-dist/packs/police/views.js",
     "  cockpit() {\n    return '<div class=\"empty\">研判驾驶舱：正在载入…</div>';\n  },\n",
     "",
     "tests/test_investigation_shell_cockpit.py::"
     "test_cockpit_page_is_wired_in_all_three_places"),

    ("C2 0 样本照样画一排 0 的砖",
     "src/octoever/static/investigation-dist/framework/inv-ops.js",
     "  if (sample === 0) {",
     "  if (false) {",
     "tests/test_investigation_shell_cockpit.py::"
     "test_zero_sample_is_not_a_row_of_zeros"),

    ("C3 截断不说出口（部分样本说成全部）",
     "src/octoever/static/investigation-dist/framework/inv-ops.js",
     "  if (truncated) {",
     "  if (false) {",
     "tests/test_investigation_shell_cockpit.py::"
     "test_truncated_sample_is_said_out_loud"),

    ("C4 空分位画成 0ms",
     "src/octoever/static/investigation-dist/framework/inv-ops.js",
     'if (ms === null || ms === undefined || !Number.isFinite(n)) return "—";',
     'if (ms === null || ms === undefined || !Number.isFinite(n)) return "0ms";',
     "tests/test_investigation_shell_cockpit.py::"
     "test_null_percentile_is_a_dash_not_zero_ms"),

    ("C5 加载器注册丢了（骨架永远不重画）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "    cockpit: loadCockpit,",
     "",
     "tests/test_investigation_shell_cockpit.py::"
     "test_cockpit_page_is_wired_in_all_three_places"),
]
