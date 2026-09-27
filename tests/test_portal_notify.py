"""门户通知铃铛 —— **源码级**闸门（门户无构建 ⇒ 只有 AST + 源码断言这一条路）。

## 为什么只能这么测

`static/js/` 与 `static/*.html` 是**手写、无构建**的门户（浏览器直接吃源码）。
所以「构建通过」在这里**不存在**，而它本来也证明不了选择器能匹配 —— 本仓踩过
「`class` 挂错一层 ⇒ 子选择器 `>` 静默不匹配而 build 全绿」。
唯一真的检查是：源码里那几处**互相引用**的地方（类名、变量名、路径、顺序）
必须真的对得上。本文件的每条用例都是一处这样的引用。

⚠️ 与 `tests/test_portal_templates_compile.py` 的分工：那边管「模板能不能编译」
（真 `@vue/compiler-dom`），本文件管「编译过了之后，那堆类名/路径/顺序对不对」。
两者都不覆盖**渲染结果** —— 那是浏览器的事，本仓没有那层（如实登记）。

🔴 本仓铁律：**没红的用例是空用例** —— 每条 docstring 写明变异。
"""

from __future__ import annotations

import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_STATIC = _ROOT / "src" / "octoever" / "static"
_APP_JS = _STATIC / "js" / "app.js"
_INDEX_HTML = _STATIC / "index.html"
_NOTIFY_CSS = _STATIC / "css" / "notify.css"
_APP_CSS = _STATIC / "css" / "app.css"

#: 门户这一半**唯一**的新样式文件。⛔ 不许往 app.css 加（用户红线）。
_CSS_REL = "/css/notify.css"


def _app_js() -> str:
    return _APP_JS.read_text(encoding="utf-8")


def _notify_css() -> str:
    """`notify.css` 的**代码**部分（已剥掉 `/* … */` 注释）。

    🔴 必须剥注释：本文件的头注释里**逐字写着** `var(--text-dim)` 和
    `.notify-badge`（前者是「别用这个变量」的反例，后者是「值照抄、选择器新开」
    的说明）。不剥的话，注释里提一句就等于那条规则/那个变量真的在
    —— 与 `index.html` 那条「`<link>` 不能被注释骗过」是同一个坑。
    （第一版没剥 ⇒ `--text-dim` 那条用例在它**该绿**的时候红了。）
    """
    return re.sub(r"/\*.*?\*/", "", _NOTIFY_CSS.read_text(encoding="utf-8"), flags=re.S)


def _status_bar_slice() -> str:
    """`status-bar` 组件的源码切片（到下一个 `app.component(` 为止）。

    ⚠️ 所有针对「铃铛」的断言都取**这段切片**，不取整个 `app.js`：
    整个文件里还躺着别的 `setInterval`、别的 `fetch`、别的图标 ——
    用全文件正则去断，等于把判据摊薄到一个 3500 行的文件上。
    """
    src = _app_js()
    i = src.index("app.component('status-bar'")
    j = src.index("app.component(", i + 10)
    return src[i:j]


def _notify_template() -> str:
    """`status-bar` 模板串里**铃铛那一段**（从注释头到抽屉收尾）。"""
    from tests.test_portal_templates_compile import _extract

    tpl = _extract("app.js")["status-bar"]
    i = tpl.index("<span class=\"notify-wrap\"")
    j = tpl.index("</span>", tpl.index("notify-empty")) + len("</span>")
    return tpl[i:j]


def _method_body(name: str) -> str:
    """切片里 `name(...) { ... }` **定义**的函数体（按花括号配对，⛔ 不按行）。

    ⚠️ 两点都是踩过才补的：

    ① 用花括号配对而不是「从这一行到那一行」：`app.js` 里方法体是压缩排版的，
       按行切会切出邻居的方法；
    ② 🔴 **必须认「定义」而不是「第一次出现」** —— `refreshUnread` 在 `mounted()`
       里就被调了一次，而 `mounted()` 排在 methods **之前** ⇒ 按第一次出现去找会
       落在那句**调用**上，再从调用点往后找第一个 `{` —— 那已经是**下一个箭头函数**
       的函数体了。判据因此变成「一段与轮询无关的代码里有没有 toast」，永远绿。
       （第一版就是这样：往 `refreshUnread` 里塞 toast 的那个变异**打不红**它。）
       ⇒ 形状必须是 `name(...) {`（`)` 后面紧跟 `{`），调用点（`name(),` / `name();`）
       天然不满足。
    """
    src = _status_bar_slice()
    m = re.search(rf"(?:async\s+)?\b{name}\s*\([^()]*\)\s*\{{", src)
    assert m, f"status-bar 里找不到 {name} 的**定义**（只有调用点不算）"
    i = m.end() - 1                       # 匹配的最后一个字符就是那个 `{`
    depth = 0
    for j in range(i, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
    raise AssertionError(f"{name} 的花括号没配平")


# ═══════════════════════════════════════════════════════════
#  1. 样式表：引了、公开了、没碰红线文件
# ═══════════════════════════════════════════════════════════

def test_the_stylesheet_is_linked_and_the_link_is_not_commented_out():
    """`index.html` 真的 `<link>` 了 `notify.css`，且**不在注释里**。

    ⚠️ 判据必须先剥掉 HTML 注释再找：本仓的门户页里到处是解释性注释，
    注释里提一句路径就算数的话，这条用例会永远绿。
    变异：把那一行 `<link>` 注释掉 ⇒ 本条红。

    🔴 漏引的后果是**静默**的：样式没到 ⇒ 抽屉按块级流铺开、角标没有配色，
    而页面照常渲染、控制台什么都没有。
    """
    html = _INDEX_HTML.read_text(encoding="utf-8")
    # 剥 HTML 注释（门户页里注释往往比代码长，且大量提及路径名）
    stripped = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    assert re.search(rf'<link[^>]+href="{re.escape(_CSS_REL)}', stripped), (
        f"index.html 里没有引 {_CSS_REL}（或者那一行在注释里）")

    # `{{CACHE_VER}}` 由 main.py 的占位符替换（扫 static/js + static/css ⇒ 改 css 自动变）
    line = next(l for l in stripped.splitlines() if _CSS_REL in l)
    assert "{{CACHE_VER}}" in line, f"缓存版本占位符丢了：{line.strip()!r}"

    # 顺序：必须在 app.css **之后**（本文件用的全是它 :root 里的变量）
    i_app = stripped.index("/css/app.css")
    i_notify = stripped.index(_CSS_REL)
    assert i_notify > i_app, "notify.css 排在 app.css 之前 ⇒ 变量还没定义"


def test_the_stylesheet_is_publicly_servable():
    """🔴 `/css/` 必须在 TenantMiddleware 的 `_PUBLIC_PREFIXES` 里。

    对着本仓的**真实事故**写的：`/agent-dist/` 漏加过一次 ⇒ 那个 SPA 的 js/css
    全部 401 ⇒ 页面**白屏**（不是报错，是空白，而且后端日志干净）。
    本批不新增目录（notify.css 落在已有的 `/css/` 下）⇒ 天然公开；
    这条用例是**防止将来有人把样式挪进一个新目录**（比如 `/notify-dist/`）。
    变异：把 css 挪到 `/notify/` 且不给中间件加前缀 ⇒ 本条红。
    """
    from octoever.middleware.tenant import _PUBLIC_PREFIXES

    assert any(_CSS_REL.startswith(p) for p in _PUBLIC_PREFIXES), (
        f"{_CSS_REL} 不在 _PUBLIC_PREFIXES 里 ⇒ 静态资源 401 ⇒ 页面白屏")


def test_no_notify_rules_leak_into_the_red_line_stylesheets():
    """`.notify-` 规则**只**能出现在 `notify.css` 里。

    理由是用户红线：`app.css` / `extraction.css` / `crawl.css` 都不许为本批改动。
    往 app.css 塞一条 `.notify-bell` 能跑，但它把本组件挂在了红线文件上
    —— 下次谁按红线清理 app.css 就会静默打歪铃铛。
    变异：把任意一条 `.notify-*` 规则搬进 app.css ⇒ 本条红。
    """
    for rel in ("css/app.css", "css/extraction.css", "css/crawl.css"):
        p = _STATIC / rel
        if not p.exists():
            continue
        assert ".notify-" not in p.read_text(encoding="utf-8"), (
            f"{rel} 里出现了 .notify- 规则 —— 那是用户红线文件")


# ═══════════════════════════════════════════════════════════
#  2. 类名：模板 ↔ 样式表**双向**对得上
# ═══════════════════════════════════════════════════════════

def _used_classes() -> set[str]:
    return set(re.findall(r"\bnotify-[a-z][a-z-]*\b", _notify_template()))


def _defined_classes() -> set[str]:
    return set(re.findall(r"\.(notify-[a-z][a-z-]*)", _notify_css()))


def test_every_class_the_template_uses_exists_in_the_stylesheet():
    """模板里写的每个 `notify-*` 类，样式表里都得有。

    🔴 这是「选择器静默不匹配」那一族的第一半：类名打错一个字（`notify-item-titl`
    或把 `notify-badge` 写成 `notify-badges`）浏览器**不报错**，只是那条规则不生效。
    变异：模板里把 `notify-item-body` 改成 `notify-item-text`（样式表不动）⇒ 本条红。
    """
    missing = _used_classes() - _defined_classes()
    assert not missing, f"模板用了样式表里没有的类：{sorted(missing)}"


def test_every_rule_in_the_stylesheet_is_actually_used():
    """反向：样式表里也不许有**没人用**的规则。

    第二半 —— 一条写在 css 里、模板里从不出现的规则，是「写了、永不生效」
    （本仓在深色主题上真踩过一次，墓碑在 `tests/test_agent_css_scale.py`）。
    变异：样式表里加一条 `.notify-footer {…}`（模板不引）⇒ 本条红。
    """
    unused = _defined_classes() - _used_classes()
    assert not unused, f"样式表里有模板不用的类（写了、永不生效）：{sorted(unused)}"


def test_the_unread_modifier_is_wired_both_ways():
    """未读行的 `unread` 修饰类：`:class` 绑定与 `.notify-item.unread` 都要在。

    单独一条的原因：它是**唯一**一个不带 `notify-` 前缀的类，
    上面那两条双向闸门**看不见它**（正则只抓 `notify-*`）。
    变异：去掉 `:class="{unread: !n.read_at}"` ⇒ 所有行长得一样、看不出哪条没读 ⇒ 红。
    """
    tpl = _notify_template()
    assert re.search(r'class="notify-item"\s*:class="\{unread:', tpl), (
        "模板里没有把 unread 挂到 .notify-item 上")
    assert ".notify-item.unread" in _notify_css(), (
        "样式表里没有 .notify-item.unread")


# ═══════════════════════════════════════════════════════════
#  3. 🔴 CSS 变量：用到的每一个都必须在 app.css 里**有定义**
# ═══════════════════════════════════════════════════════════

def test_every_css_variable_it_uses_is_defined_in_app_css():
    """`notify.css` 里 `var(--x)` 的每一个 `--x`，app.css 里都必须真的有定义。

    🔴 这条闸门是**用真事故换来的**：本模块设计稿的可用 token 清单里赫然写着
    `--text-dim`，而它在全仓**没有定义** —— `app.js` 里几处内联 `var(--text-dim)`
    全都静默失效、靠继承兜住（肉眼看不出，因为继承值往往恰好也接近）。
    CSS 里一个**拼错的变量名**是完全静默的：规则照样解析、浏览器只是丢掉那一条声明。
    变异：把任意一处 `var(--text-muted)` 改成 `var(--text-dim)` ⇒ 本条红。
    """
    css = _notify_css()
    app_css = _APP_CSS.read_text(encoding="utf-8")

    used = set(re.findall(r"var\((--[a-z0-9-]+)", css))
    defined = set(re.findall(r"(--[a-z0-9-]+)\s*:", app_css))

    assert used, "notify.css 里一个变量都没用 —— 抽取逻辑退化了？"
    missing = used - defined
    assert not missing, (
        f"notify.css 用了 app.css 里**没定义**的变量：{sorted(missing)}"
        f"（它们在浏览器里静默失效）")


def test_the_bell_copies_values_not_the_red_line_selector():
    """角标的数值照抄 `.pending-badge`，但选择器**新开**。

    ⚠️ 这条钉的是一个**刻意的重复**：`.pending-badge` 在 app.css 里（红线文件），
    复用它的名字等于把本组件挂在红线文件上。所以值是抄的、名字是新的 ——
    将来 app.css 改 `.pending-badge` 不会打到铃铛。
    变异：`.notify-badge` 的 `background` 改成硬编码颜色（不跟主题）⇒ 本条红。
    """
    css = _notify_css()
    m = re.search(r"\.notify-badge\s*\{([^}]*)\}", css)
    assert m, "找不到 .notify-badge 规则"
    body = m.group(1)
    assert "var(--danger)" in body, f"角标底色不是主题变量：{body.strip()!r}"
    assert "border-radius: 10px" in body, "圆角值应与 .pending-badge 一致（10px）"


# ═══════════════════════════════════════════════════════════
#  4. 位置与互斥（这两条是**设计决定**，不是实现细节）
# ═══════════════════════════════════════════════════════════

def test_the_bell_sits_between_the_theme_button_and_the_tenant_switcher():
    """铃铛的 DOM 顺序：主题按钮 → 铃铛 → 租户切换器。

    🔴 为什么是决定性的：租户切换器是**条件渲染**的（超管 / 多空间才在），
    铃铛若排在它**之后**，位置就会随角色和空间数左右跳动 ——
    一个入口位置不稳定，用户就找不到它。
    变异：把 `notify-wrap` 那段挪到 `<template v-if="App.role===…">` 之后 ⇒ 本条红。
    """
    from tests.test_portal_templates_compile import _extract

    tpl = _extract("app.js")["status-bar"]
    i_theme = tpl.index("App.toggleTheme()")
    i_bell = tpl.index('class="notify-wrap"')
    i_tenant = tpl.index('class="sb-tenant-switcher"')
    assert i_theme < i_bell < i_tenant, (
        f"顺序不对：主题按钮@{i_theme} 铃铛@{i_bell} 租户切换器@{i_tenant}")


def test_opening_one_menu_closes_the_other():
    """铃铛抽屉与租户菜单**互斥**（开一个就关另一个）。

    两个菜单叠在同一层（z-index 200）且都是 status-bar 的下拉 ⇒ 同时开着会互相压。
    文档级点击（`_onDocClick`）负责「点别处就关」，这一条钉的是**互相**那半。
    变异：去掉租户切换器那句 `notifyOpen=false` ⇒ 本条红。
    """
    tpl = _status_bar_slice()
    assert re.search(r"tenantMenuOpen=!tenantMenuOpen;\s*notifyOpen=false", tpl), (
        "打开租户菜单时没有关掉通知抽屉")
    assert "tenantMenuOpen = false" in _method_body("toggleNotify") or \
           "tenantMenuOpen = false" in _method_body("toggleNotify").replace("this.", ""), (
        "打开通知抽屉时没有关掉租户菜单")


def test_the_bell_is_gated_on_the_agent_feature():
    """铃铛挂在 `App.featureOn('agent')` 上。

    今天唯一的产出方是智能调度任务 ⇒ 模块关掉后一枚永远空着的铃铛是骗人的。
    ⚠️ 用 `featureOn` 而**不是** `features.agent`：前者的语义是「缺键=开」
    （与后端 `features_of()` 同一条不变式）⇒ 首帧/离线/接口失败时铃铛不会消失。
    ⛔ 别改成 `App.roleLevel >= 20` —— 那个值在 `/auth/me` 回来之前是 0，
    会让铃铛先消失再冒出来（闪烁）。
    变异：去掉 `v-if="App.featureOn('agent')"` ⇒ 本条红。
    """
    assert re.search(r'class="notify-wrap"\s+v-if="App\.featureOn\(\'agent\'\)"',
                     _notify_template()), "铃铛没有按模块开关门控"


def test_the_portal_still_reads_the_theme_before_first_paint():
    """`index.html` `<head>` 里那句「首帧前读主题」必须还在。

    这是「深色规则永不生效」那座墓碑的**门户这一半**：门户是对的
    （`<head>` 里同步读 `nl2sql-theme`），坏的是 `agent-dist/index.html`
    硬编码 `data-theme="light"`。
    🔴 而本批的 notify.css **一条 `[data-theme="dark"]` 规则都不需要**（全用变量）
    —— 前提就是这句话还在。
    变异：删掉那句 `<script>` ⇒ 深色用户每次刷新都先闪一帧白 ⇒ 本条红。
    """
    html = _INDEX_HTML.read_text(encoding="utf-8")
    head = html[:html.index("</head>")]
    assert "nl2sql-theme" in head and "data-theme" in head, (
        "<head> 里那句首帧前读主题的脚本不在了")


# ═══════════════════════════════════════════════════════════
#  5. 行为：轮询、URL、时区
# ═══════════════════════════════════════════════════════════

def test_the_unread_count_polls_and_the_timer_is_cleared():
    """未读数按 30s 轮询，且 `beforeUnmount` 里**清掉**它。

    🔴 不清定时器的后果不是「慢」而是「泄漏 + 幽灵请求」：门户是整页导航的
    （切租户会 `location.reload`），反复挂载/卸载会攒下多个定时器，
    每个都在打后端。
    变异：删掉 `clearInterval(this.notifyTimer)` ⇒ 本条红。
    """
    src = _status_bar_slice()
    assert re.search(r"setInterval\(\(\)\s*=>\s*this\.refreshUnread\(\),\s*30000\)", src), (
        "refreshUnread 没有按 30s 轮询")
    assert re.search(r"clearInterval\(this\.notifyTimer\)", src), "定时器没有在卸载时清掉"


def test_every_url_the_bell_calls_is_a_real_registered_route():
    """铃铛打的每个 `/api/v1/notifications*` 路径，后端**真的注册过**。

    对着本仓「值接上了 ≠ 这一屏会去取它」那条陷阱的反面写的：前端写了一个
    后端不存在的路径时，`fetch` 拿到 404 —— 而 `refreshUnread` 对任何非 2xx
    都**静默返回**（见它的注释，那是刻意的）⇒ 表现是「铃铛永远是 0，什么都不报」。
    变异：把 `/unread-count` 改成 `/unread` ⇒ 本条红。
    """
    from octoever.api.routes_notifications import router

    paths = {r.path for r in router.routes}
    # ⚠️ `r.path` **已经含**本 router 自己的 `/notifications` 前缀（实测），
    #    这里补的是父级 `APIRouter(prefix="/api/v1")` 那一层。
    #    第一版补成 `"/api/v1/notifications" + p` ⇒ 拼出 `/notifications/notifications`
    #    这种不存在的路径 ⇒ 用例在它该绿的时候红了。
    full = {"/api/v1" + p for p in paths}
    assert full, "从 router 里读不到任何路径 —— 抽取逻辑退化了？"

    called = set(re.findall(r"'(/api/v1/notifications[^']*)'", _status_bar_slice()))
    called = {c.split("?")[0] for c in called}
    assert called, "铃铛没有调用任何通知端点"
    missing = called - full
    assert not missing, (
        f"铃铛调了后端没注册的路径：{sorted(missing)}；已注册：{sorted(full)}")


def test_timestamps_are_read_back_as_utc():
    """🔴 `fmtNotifyTime` 必须把**没有时区后缀**的时间串当成 UTC。

    后端落的是**朴素 UTC**（`alerts/inbox.py::_now()` 是
    `datetime.now(timezone.utc).replace(tzinfo=None)`）⇒ `isoformat()` 不带后缀。
    而不带后缀的日期时间串会被 JS 按**本地**解释 ⇒ 东八区把「刚刚」显示成
    「8 小时前」，且**不报任何错**。
    变异：把 `s + 'Z'` 那行改成直接 `new Date(s)` ⇒ 本条红。
    """
    body = _method_body("fmtNotifyTime")
    assert "'Z'" in body, f"fmtNotifyTime 没有补 UTC 后缀：{body[:200]!r}"
    assert "isFinite" in body, "没做非法日期的兜底（NaN 会渲染成「NaN 分钟前」）"


def test_a_failed_poll_never_toasts():
    """自动轮询失败**静默**，只有用户主动的动作才弹提示。

    本仓既有口径是「用户据此改变行为才弹」。30s 一次的后台轮询若失败就弹，
    它自己会变成一个刷屏的东西（网络一断就是每 30s 一条，永不停止）。
    ⚠️ 与「静默失败」不同：用户主动点的两件事（`openNotify` / `markAllRead`）
    **要**弹 —— 对应用户刚做了一个动作、且他会据此判断要不要重试。
    变异：往 `refreshUnread` 的失败分支里塞一句 `Q.toast(...)` ⇒ 本条红。

    🔴 **本条第一版是假绿的**：`_method_body` 当时按「第一次出现」找名字，
    于是落在了 `mounted()` 里那句 `this.refreshUnread()` 上，切出来的函数体
    是**紧跟着的那个箭头函数**（`_onDocClick`）—— 一段与轮询无关的代码里当然
    没有 toast。⇒ 现在 `_method_body` 认的是定义形状，且下面先自查切片对不对。
    """
    body = _method_body("refreshUnread")
    # 自查：切出来的必须是**真的那个方法**（里面有 fetch / 端点路径）。
    # ⚠️ 没有这一步的话，抽取一退化，本条就变回永远绿。
    assert "fetch(" in body and "unread-count" in body, (
        f"切出来的不是 refreshUnread 的函数体：{body[:200]!r}")
    assert "toast" not in body, f"轮询路径里出现了提示：{body!r}"
    # 反过来：用户主动的那两条**必须**有失败提示，否则这条用例会退化成
    # 「只要不弹就算对」—— 那会鼓励把失败提示一并删掉。
    assert "toast" in _method_body("openNotify"), "点行失败时没有提示"
    assert "toast" in _method_body("markAllRead"), "全部已读失败时没有提示"
