"""研判入口 = 行业选择页（2026-11-28，批 A）。

## 判定的是什么

`/investigation`（无 `?pack=`）**先读本空间配置**：

- 空间选过行业（`/entity-graph/pack` 的 `configured` 非空）且该行业可加载 ⇒ 直接进壳；
- 没选行业 / 未登录 / 模块关 / 读失败 ⇒ 画**行业选择页**（这一档 ⛔ 不猜行业）；
- `?pick=1` = **强制**选择页 —— 只给「包不可用」页的「← 返回行业选择」用
  （否则干净入口会按配置直接回到原行业，那个链接等于死链）；
- 壳**「研判总览」顶栏右上角有「← 返回工作台」**（2026-11-30 用户要求；
  顶栏本来就只在总览页显示 ⇒ 其它页不展示这个入口）；
  不再放「切换行业」（行业是空间属性，换行业 = 换空间账号；
  在壳里点「切换」只会回到原行业）。

点「进入」= `/investigation?pack=<id>`，boot.js 动态注入 `packs/<dir>/` 再 init。

## 为什么行业不是页内下拉

行业是**空间属性**（`Tenant.config["entity_graph"]["pack"]` + 数据源 + 语义层）。
页内硬切会出现「界面写着金融、查的却是公安库」而两边都不报错。
⇒ 本批只做入口 + 产品化外壳；别的行业要登录它自己的空间。

## 三条静默失效的口子

1. **把没接真数据的包标成可进入** —— 没接线的包，`data.js` / `views.js` 里是
   原型示例数字，加载出来就是编造数据上屏（横幅却写着「壳内已无演示数字」）。
   公安 / 金融 / 港口三个包各有 `live.js`，五页由它整块替换。
2. **未知 `?pack=` 静默回落公安** —— 地址看着生效了，行业却错了。
3. **名单与后端漂移** —— registry 里写了后端不存在的包，或默认包换了没跟。

变异 M1~M5 见文件尾。
"""

from __future__ import annotations

import re
from pathlib import Path

SHELL = Path("src/octoever/static/investigation-dist")
REGISTRY = SHELL / "packs/registry.js"
BOOT = SHELL / "boot.js"
HTML = SHELL / "index.html"
CSS = SHELL / "launcher.css"
FWJS = SHELL / "framework/framework.js"


def _entries() -> list[dict]:
    """解析 registry.js 的条目（扁平对象，无嵌套 ⇒ 到 `}` 即止）。"""
    src = REGISTRY.read_text(encoding="utf-8")
    out = []
    for block in re.findall(r"\{[^{}]*\}", src):
        if "live:" not in block:
            continue
        out.append({
            "id": re.search(r'id:\s*"([^"]+)"', block).group(1),
            "dir": re.search(r'dir:\s*"([^"]+)"', block).group(1),
            "status": re.search(r'status:\s*"([^"]+)"', block).group(1),
            "live": re.search(r"live:\s*(true|false)", block).group(1) == "true",
            "note": (re.search(r'note:\s*"([^"]*)"', block) or [None, ""])[1],
        })
    return out


# ── 名单 ↔ 后端领域包 ────────────────────────────────────────────────

def test_registry_matches_backend_pack_ids():
    """registry 的 id 必须是后端真实存在的领域包（planned 的除外）。"""
    import octoever.entity_graph  # noqa: F401  —— 触发 finance_pack 登记
    from octoever.entity_graph.domain_pack import pack_ids

    ids = set(pack_ids())
    for e in _entries():
        if e["status"] == "planned":
            assert e["id"] not in ids, (
                f"{e['id']} 已标 planned，后端却已注册 —— 该升级为 space/live")
        else:
            assert e["id"] in ids, f"registry 写了后端不存在的包：{e['id']}"


def test_default_is_backend_default_pack():
    from octoever.entity_graph.domain_pack import DEFAULT_PACK

    m = re.search(r'window\.INDUSTRY_DEFAULT\s*=\s*"([^"]+)"',
                  REGISTRY.read_text(encoding="utf-8"))
    assert m, "registry.js 没有 INDUSTRY_DEFAULT"
    assert m.group(1) == DEFAULT_PACK.pack_id, (
        "静态入口的默认包与后端 DEFAULT_PACK 不一致："
        f"{m.group(1)} != {DEFAULT_PACK.pack_id}")


def test_only_wired_pack_is_live():
    """🔴 只有真正接了真数据的包才能 `live: true` —— 其余的加载出来就是编造数字。"""
    live = [e for e in _entries() if e["live"]]
    assert [e["id"] for e in live] == ["public-security", "finance", "port"], (
        "可加载的行业包必须正好是公安 + 金融 + 港口（各自有 live.js）；"
        "新加的包在 live.js 落地前只能标 space/planned")
    for e in _entries():
        assert e["status"] in ("live", "space", "planned")
        assert e["dir"] and (SHELL / "packs" / e["dir"]).is_dir(), (
            f"{e['id']} 的 dir 指向不存在的目录：{e['dir']}")


# ── boot.js：拒绝加载未接线的包 / 入口页只在干净路径 ──────────────────

def test_boot_refuses_unwired_packs():
    boot = BOOT.read_text(encoding="utf-8")
    assert "if (pick.live !== true)" in boot, (
        "boot.js 不再拦 `live: false` 的包 —— 原型示例数字会被端上屏")
    assert boot.index("if (pick.live !== true)") < boot.index("bootShell(pick)"), (
        "拦条件的顺序不对：拦在 bootShell 之后等于没拦")
    assert "bootShell(pick)" in boot.split("if (pick.live !== true)")[1]


def test_launcher_only_on_clean_path():
    boot = BOOT.read_text(encoding="utf-8")
    assert 'location.pathname.replace(/\\/+$/, "") === "/investigation"' in boot, (
        "入口页判断没按 pathname —— `/static/investigation-dist/` 会被误判成入口页")
    assert "if (clean && !want)" in boot, (
        "带 ?pack= 的地址也会画入口页（应该直接开包）")
    assert "window.__INV_LAUNCHER__ = true" in boot


def test_clean_entry_auto_enters_configured_industry():
    """干净入口按 `configured`（库里**显式**配的行业）自动进壳。

    🔴 判据必须是 `configured`，⛔ 不是生效包：生效包永远有值（平台默认公安），
    拿它判会让所有没选过行业的空间直接进公安壳，人再也找不到选择页。
    """
    boot = BOOT.read_text(encoding="utf-8")
    assert "/api/v1/entity-graph/pack" in boot, "干净入口没读空间配置"
    assert "d.configured" in boot, (
        "自动进入没有读 `configured` —— 只看生效包分不出「没选过」与「显式选了默认包」")
    assert "d.pack.pack_id" not in boot, (
        "自动进入拿了生效包判 —— 没选行业的空间也会被直接带进公安壳，"
        "行业选择页从此不可达")
    assert "if (!p || p.live !== true) { launcher(); return; }" in boot, (
        "配了行业但前端没接线时必须回选择页说明原因，⛔ 不能硬开")
    assert ".catch(function () {\n      if (timer) clearTimeout(timer);\n      launcher();" in boot, (
        "读失败（未登录 401 / 模块关 403 / 超时）没有回落选择页")


def test_shell_returns_to_workbench_from_overview_topbar():
    """壳只回工作台；入口在**总览顶栏右上角**（2026-11-30 用户要求）。

    顶栏整条只在 `overview` 显示 ⇒ 其它页面天然没有返回入口。
    侧栏不再挂返回链接。

    ⛔ 别再放「切换行业」：干净入口会按空间配置直接进壳，点了只会回到原行业。
    """
    fw = FWJS.read_text(encoding="utf-8")
    assert '<a class="side-back" href="/"' not in fw, (
        "侧栏还挂着「← 返回工作台」")
    html = HTML.read_text(encoding="utf-8")
    topbar = html.split('class="topbar"', 1)[1].split("</header>", 1)[0]
    assert '<a class="topbar-back" href="/"' in topbar, (
        "总览顶栏右上角没有「← 返回工作台」")
    assert "返回工作台" in topbar
    assert "industry-switch" not in topbar and "side-back" not in topbar, (
        "顶栏又出现了旧的切换行业 / 侧栏返回链接")
    # 只判**链接正文**：注释里会解释「为什么撤掉切换行业」，不能连注释一起判
    assert "⇄ 切换行业</a>" not in html, (
        "壳顶栏又出现了「切换行业」—— 在已选行业的空间里它只会跳回原行业（死链）")


def test_boot_rejects_space_without_investigation_module():
    """直接开 `/investigation?pack=...` 也要查模块；共享的 /pack 不能替代。"""
    boot = BOOT.read_text(encoding="utf-8")
    assert 'getJSON("/api/v1/auth/me")' in boot
    assert "f.investigation !== false" in boot
    assert "模块未开通：智能研判" in boot
    assert "autoEnterNow()" in boot
    # 两条入口都要经过闸门：干净入口 + 直接 ?pack=
    assert "ensureInvestigationEnabled().then" in boot
    assert boot.count("ensureInvestigationEnabled().then") >= 2


def test_pack_error_page_keeps_picker_escape():
    """「包不可用」页的「← 返回行业选择」必须带 `?pick=1`，否则回到原行业 = 死链。"""
    boot = BOOT.read_text(encoding="utf-8")
    assert 'qs.get("pick")' in boot
    assert "if (forcePick) { launcher(); return; }" in boot
    assert 'header("/investigation?pick=1", "← 返回行业选择", en)' in boot


def test_unknown_pack_never_falls_back():
    """未知 `?pack=` 必须报错，⛔ 静默回落公安（否则地址看着生效、行业却错了）。"""
    boot = BOOT.read_text(encoding="utf-8")
    assert 'unavailable("未知行业：' in boot
    assert "⛔ 不会静默回落到公安" in boot


# ── index.html / CSS ─────────────────────────────────────────────────

def test_index_uses_registry_and_boot():
    html = HTML.read_text(encoding="utf-8")
    assert 'packs/registry.js' in html and '/boot.js' in html
    assert not re.search(r'packs/police/(manifest|data|views|live)\.js', html), (
        "index.html 还写死着公安包 —— 换行业包的入口就没了")
    assert 'launcher.css' in html
    assert '<a class="topbar-back" href="/"' in html, (
        "总览顶栏右上角没有「← 返回工作台」")
    assert '<a class="side-back" href="/"' not in FWJS.read_text(encoding="utf-8"), (
        "侧栏还挂着旧的「返回工作台」")
    # 诚实性属性（pytest 抠文案用）不能删
    assert "data-live-pages=" in html and "data-live-text=" in html


def test_launcher_css_uses_tokens_not_hex():
    css = CSS.read_text(encoding="utf-8")
    assert ".inv-card" in css and ".industry-switch" in css
    # 规则体里不许有裸色值（注释不算：先去掉 /* */）
    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", body), (
        "launcher.css 规则体里写了裸色值 —— 暗色主题会翻不过去")


MUTATIONS = [
    ("M1 金融包被摘掉可加载（入口拒绝进入真数据）",
     "src/octoever/static/investigation-dist/packs/registry.js",
     '    accent: "var(--green)",\n    status: "live",\n    live: true,',
     '    accent: "var(--green)",\n    status: "space",\n    live: false,',
     "tests/test_investigation_industry_entry.py::test_only_wired_pack_is_live"),

    ("M2 静态入口默认包改成 port（后端不存在）",
     "src/octoever/static/investigation-dist/packs/registry.js",
     'window.INDUSTRY_DEFAULT = "public-security";',
     'window.INDUSTRY_DEFAULT = "port";',
     "tests/test_investigation_industry_entry.py::test_default_is_backend_default_pack"),

    ("M3 boot 不再拦未接线包（示例数字端上屏）",
     "src/octoever/static/investigation-dist/boot.js",
     "  if (pick.live !== true) {",
     "  if (false) {",
     "tests/test_investigation_industry_entry.py::test_boot_refuses_unwired_packs"),

    ("M4 index.html 又写死公安包（换行业入口失效）",
     "src/octoever/static/investigation-dist/index.html",
     '<script src="/static/investigation-dist/boot.js"></script>',
     '<script src="/static/investigation-dist/boot.js"></script>\n'
     '<script src="/static/investigation-dist/packs/police/manifest.js"></script>',
     "tests/test_investigation_industry_entry.py::test_index_uses_registry_and_boot"),

    ("M6 返回工作台又排回顶栏（顶栏只在总览页显示 ⇒ 其它页入口消失）",
     "src/octoever/static/investigation-dist/index.html",
     '        <span class="bell"',
     '        <a class="industry-switch" href="/" title="返回工作台">返回工作台</a>\n'
     '        <span class="bell"',
     "tests/test_investigation_industry_entry.py::"
     "test_shell_returns_to_workbench_from_overview_topbar"),

    ("M5 launcher.css 写裸色值（暗色主题翻不过去）",
     "src/octoever/static/investigation-dist/launcher.css",
     ".industry-switch:hover {\n"
     "  color: var(--accent); border-color: var(--accent); background: var(--accent-soft);\n"
     "}",
     ".industry-switch:hover {\n"
     "  color: #c0392b; border-color: #c0392b; background: #fdecea;\n"
     "}",
     "tests/test_investigation_industry_entry.py::test_launcher_css_uses_tokens_not_hex"),
]
