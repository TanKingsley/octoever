"""金融行业包接真数据（2026-11-28，批 B）。

## 判定的是什么

`packs/finance/live.js` 把五个页从 `data.js` 的原型数字换成**本空间业务库**
（`demo_finance` 的 `fin_*` 表）的真数据：

- 总览 / 工作台 / 资金链路 / 重点账户 —— `POST /api/v1/execute` 只读查询；
- 报告库 —— `GET /api/v1/reports/runs` 运行台账；
- 页脚 —— `/api/v1/investigation/datasources` 心跳 + `/api/v1/entity-graph/pack` 核对。

## 四条不许回退

1. **不回落 mock**：`live.js` 不许出现编造的定性结论（「高度疑似」「置信度 0.85」）
   或 `alert(...)` 演示按钮；读取失败必须显示原因。
2. **只碰 `fin_*` 表**：金融空间挂的是演示库，SQL 里出现别的业务表就是串库。
3. **页脚不写死数字**：`manifest.js` 的 `foot` 只能是 `#srcHealth` 占位，
   ⛔ 再写「数据源 5/6 在线」。
4. **不裸色值**：`live.js` / `views.js` 的规则体用 token，暗色主题才翻得过去。

变异 F1~F5 见文件尾。
"""

from __future__ import annotations

import re
from pathlib import Path

SHELL = Path("src/octoever/static/investigation-dist")
LIVE = SHELL / "packs/finance/live.js"
MANIFEST = SHELL / "packs/finance/manifest.js"
VIEWS = SHELL / "packs/finance/views.js"


def _code(path: Path) -> str:
    """去掉 `/* */` 与 `//` 注释 —— 注释里可以讲「5/6 在线」为什么不行。"""
    src = path.read_text(encoding="utf-8")
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", src)


def test_live_wires_all_five_pages():
    src = LIVE.read_text(encoding="utf-8")
    m = re.search(r"const LOADERS = \{(.*?)\};", src, re.S)
    assert m, "live.js 没有 LOADERS"
    keys = re.findall(r"(\w+):\s*load", m.group(1))
    assert keys == ["overview", "workbench", "chains", "accounts", "reports"], (
        "五个页必须全部接管；少了哪页，那页就还是 data.js 的演示数字")


def test_live_uses_real_endpoints():
    src = LIVE.read_text(encoding="utf-8")
    for url in (
        "/api/v1/execute",
        "/api/v1/reports/runs",
        "/api/v1/investigation/datasources",
        "/api/v1/entity-graph/pack",
        "/api/v1/auth/me",
    ):
        assert ('"' + url) in src or ("'" + url) in src, f"live.js 没有接 {url}"
    assert "/api/v1/entity-graph/query" not in src, (
        "金融工作台本批只做确定性 SQL 展开，⛔ 不该悄悄改成模型研判")


def test_live_sql_only_touches_fin_tables():
    code = _code(LIVE)
    names = set(re.findall(r"\b(?:FROM|JOIN)\s+([A-Za-z_][A-Za-z0-9_]*)", code))
    assert names, "没扫到任何 FROM/JOIN —— 判据本身失效了"
    bad = sorted(n for n in names if not n.startswith("fin_"))
    assert not bad, f"金融包的 SQL 访问了非 fin_* 表：{bad}（会串到别的业务库）"


def test_live_has_no_fabricated_conclusions_or_mock_actions():
    code = _code(LIVE)
    for word in ("高度疑似", "洗钱过渡", "置信度 0.", "alert("):
        assert word not in code, f"live.js 还有演示结论/演示动作：{word}"


def test_live_and_views_use_tokens_not_bare_hex():
    for path in (LIVE, VIEWS):
        code = _code(path)
        hit = re.search(r"#[0-9a-fA-F]{3,8}\b", code)
        assert not hit, f"{path.name} 规则体里有裸色值：{hit.group(0)}"


def test_execute_error_is_not_treated_as_empty():
    """🔴 `/execute` 在数据库报错时仍回 200 + `executed=true` + 空 rows。

    只看 `executed` 会把「SQL 写错」画成「本空间没有数据」（零报错、结论反了）。
    """
    code = _code(LIVE)
    assert "r.execution_error" in code, (
        "runSQL 没检查 execution_error —— 数据库报错会被画成空数据")


def test_manifest_footer_is_real_health_placeholder():
    src = MANIFEST.read_text(encoding="utf-8")
    assert 'id="srcHealth"' in src, "页脚没有数据源心跳占位（live.js 无处可写）"
    assert 'id="sideUser"' in src, "页脚用户块没有 id（/auth/me 填不进去）"
    assert src.index('id="sideUser"') < src.index('id="srcHealth"'), (
        "账号块没有排在状态行前面（2026-11-29 用户：「信息这么多」）")
    assert 'id="packIdentity"' not in src, "领域包名/版本号又回到页脚"
    live = _code(LIVE)
    assert 'id="packIdentity"' not in live, "领域包身份又从 JS 写进侧栏"
    assert 'short = "数据源 " + s.online + "/" + s.probed' in live, (
        "页脚又糊回整句 —— 短标签在前、全句进 `title`")
    assert "line.title = txt;" in live, "完整口径没落到 title"
    code = _code(MANIFEST)
    assert "5/6" not in code and "在线</" not in code, (
        "页脚又写死了「数据源 5/6 在线」—— 那是编的，必须由心跳填")


def test_manifest_pack_id_matches_backend():
    import octoever.entity_graph  # noqa: F401  —— 触发 finance_pack 登记
    from octoever.entity_graph.domain_pack import pack_ids

    src = MANIFEST.read_text(encoding="utf-8")
    m = re.search(r'pack:\s*\{\s*id:\s*"([^"]+)"', src)
    assert m, "manifest 没有 PACK.pack（开屏无法核对领域包）"
    assert m.group(1) in set(pack_ids()), (
        f"PACK.pack.id={m.group(1)} 不是后端已注册的领域包")


def test_nav_uses_the_merged_graph_name():
    """2026-11-29 公安包「研判工作台」并入「研判图谱」；本包只有一屏图谱，
    显示名同步 —— ⛔ 再出现「研判工作台」就是两个入口名指同一件事。
    （id 仍是 workbench：LOADERS/测试按它接线，只有显示名变了。）"""
    man = _code(MANIFEST)
    assert 'label: "研判图谱"' in man
    assert 'label: "研判工作台"' not in man


MUTATIONS = [
    ("F9 导航又挂回「研判工作台」（公安包已并入图谱）",
     "src/octoever/static/investigation-dist/packs/finance/manifest.js",
     '{ id: "workbench", icon: "◈", label: "研判图谱" },',
     '{ id: "workbench", icon: "◈", label: "研判工作台" },',
     "tests/test_finance_pack_live.py::test_nav_uses_the_merged_graph_name"),

    ("F1 报告库不再接管（退回演示报告）",
     "src/octoever/static/investigation-dist/packs/finance/live.js",
     "    reports: loadReports,\n",
     "",
     "tests/test_finance_pack_live.py::test_live_wires_all_five_pages"),

    ("F2 页脚又写死「数据源 5/6 在线」",
     "src/octoever/static/investigation-dist/packs/finance/manifest.js",
     '<div class="src-status" id="srcHealth" title="数据源健康：读取中…"><span class="dot" style="background:var(--dot-idle)"></span> 数据源读取中…</div>',
     '<div class="src-status"><span class="dot dot-ok"></span> 数据源 5/6 在线</div>',
     "tests/test_finance_pack_live.py::test_manifest_footer_is_real_health_placeholder"),

    ("F3 live.js 写裸色值（暗色主题翻不过去）",
     "src/octoever/static/investigation-dist/packs/finance/live.js",
     '".fin-note{font-size:12px;color:var(--ink-3);line-height:1.75;margin-top:10px}" +',
     '".fin-note{font-size:12px;color:#8a8378;line-height:1.75;margin-top:10px}" +',
     "tests/test_finance_pack_live.py::test_live_and_views_use_tokens_not_bare_hex"),

    ("F4 金融 SQL 读到公安表（串库）",
     "src/octoever/static/investigation-dist/packs/finance/live.js",
     '"FROM fin_risk_event e LEFT JOIN fin_customer c ON c.customer_id = e.customer_id " +',
     '"FROM case_info e LEFT JOIN fin_customer c ON c.customer_id = e.customer_id " +',
     "tests/test_finance_pack_live.py::test_live_sql_only_touches_fin_tables"),

    ("F6 数据库报错被当成空数据（只看 executed）",
     "src/octoever/static/investigation-dist/packs/finance/live.js",
     "    if (!r.executed || r.execution_error) {",
     "    if (!r.executed) {",
     "tests/test_finance_pack_live.py::test_execute_error_is_not_treated_as_empty"),

    ("F5 manifest 的领域包 id 写成后端不存在的包（开屏核对失效）",
     "src/octoever/static/investigation-dist/packs/finance/manifest.js",
     'pack: { id: "finance", version: "1.1.0" },',
     'pack: { id: "finance-v2", version: "1.1.0" },',
     "tests/test_finance_pack_live.py::test_manifest_pack_id_matches_backend"),

    ("F8 领域包名/版本号又回到页脚（2026-11-29 用户：「这个没必要的，删掉吧」）",
     "src/octoever/static/investigation-dist/packs/finance/manifest.js",
     '    <div class="user" id="sideUser"><div class="avatar">?</div>',
     '    <div class="src-status" id="packIdentity">金融 · v1.1.0</div>\n'
     '    <div class="user" id="sideUser"><div class="avatar">?</div>',
     "tests/test_finance_pack_live.py::test_manifest_footer_is_real_health_placeholder"),

    ("F7 页脚把数据源整句糊回来（短标签变长句）",
     "src/octoever/static/investigation-dist/packs/finance/live.js",
     'short = "数据源 " + s.online + "/" + s.probed;',
     'short = "数据源健康：在线 " + s.online + " / 已探测 " + s.probed;',
     "tests/test_finance_pack_live.py::test_manifest_footer_is_real_health_placeholder"),
]
