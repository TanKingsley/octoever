r"""门户提示条（toast）的**单一来源**闸门：配色 token 齐全 + 达 AA + 不许再复制一份。

### 为什么要有这个文件

2026-09-27 用户问「设置→备份/恢复 右上角那个原生提醒叫什么」，排查时发现门户里
同一个东西被**复制了四份**，配色全是硬编码、且都不跟深色主题：

  ① index.html 的 `<toast-container>`（`Q.toast`） —— 右上角，整块内联样式
  ② user.html 自带的 `toast()`                     —— 右下角，页面内联 `<style>`
  ③ spaces.html 自带的 `toast()`                   —— 右下角，页面内联 `<style>`
     （⚠️ 2026-11-08 该孤儿页已删除，`/spaces` 只剩 307 跳 `/user?tab=spaces`）
  ④ board.html 自带的 `toast()`                    —— 右下角，**注释里写着「抄自 spaces.html:51-53」**

所以用户看到的「原生提醒」不是浏览器弹窗（四个前端源码里 `alert`/`confirm`/`prompt`
一个活的都没有），而是**我们自己画的、长得像原生的**一个盒子。

根因不是"不好看"，是**没有单一来源** —— 复制第四遍时没有任何东西会响。所以这里把
「只此一份」写死成断言，而不是只把这次的四份改掉。

### 判据为什么先剥注释（两处，各有一个已验过的场景）

本仓已有前车之鉴（见 `test_agent_css_scale.py::_strip_comments`）：注释里提到过一个
名字，会让「有没有它」这类**字符串包含**判据在声明被删掉之后**依然绿**。

· **CSS 侧**（`_css()`）：`_tokens()` 是正则扫一个块的原文，**注释里的 `--toast-*: <值>`
  会被它当成真声明**（且后出现者覆盖先出现者）。2026-09-27 实测：把深色块的
  `--toast-warn-fg` 声明删掉、只在注释里留一句「原 `--toast-warn-fg: #fde68a`」，
  不剥注释时 `_tokens` 照样吐出一个值（`#fde68a */` 那种脏串），「四档齐全」这条会**静默变绿**。
  ⇒ 剥注释后才如实返回 `None`、红。

· **HTML 侧**（`_page()`）：四个页面的新注释里**都写着 `/css/toast.css` 这个路径**，
  所以「引了 toast.css」的判据必须是**真的 `<link>` 标签**（`<link\b[^>]*href="[^"]*toast\.css`），
  ⛔ 不能是「页面里有没有这个串」。剥 HTML 注释则防住另一半：一枚被 `<!-- -->` 注释掉的
  `<link>` 不该算数。

### 四档配色与 `Q.toast` 的 type 是绑死的

`<toast-container>` 是 `:class="t.type"` 直接透传的 ⇒ **多一个 type 而忘了配色，
那一条提示就会是透明白底**（不报错、不白屏，只是看不见字）。所以有一条用例把
「源码里出现过的 type 集合」与「toast.css 里定义过的类」对齐。

本仓铁律：**没红的用例是空用例** —— 每条用例的变异写在 docstring 里，改完按变异跑一遍。
"""

from __future__ import annotations

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "src" / "octoever" / "static"

#: 引了 toast.css 的页面。新增页面时把它加进来 —— 用例里另有哨兵防"抽取退化"。
#: ⚠️ 2026-11-08：`spaces.html`（无人链接的孤儿页）已删除，`/spaces` 只剩 307 跳
#: 到 `/user?tab=spaces` ⇒ 它不再是被检查的「页面」。新增页面时把它加回来。
_PAGES = ("index.html", "user.html", "board.html")

#: 四档配色。`info` 是 `<toast-container>` 的**基类兜底档**（见 toast.css 里的理由），
#: 所以它没有 `.toast-item.info` 规则，值写在 `.toast-item` 本身上。
_TIERS = ("ok", "err", "warn", "info")

#: `Q.toast(text, type)` 的 type 实参 → 落到哪个类上。`warning` 与 `warn` 同规则。
_TYPE_TO_CLASS = {
    "success": "success",
    "error": "error",
    "warn": "warn",
    "warning": "warn",
    "info": "__BASE__",  # 基类兜底，没有具名规则
}


def _strip_css_comments(css: str) -> str:
    """抹掉 `/* … */`，**保留行数**（换行照数补回去，行号才不漂）。"""
    return re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), css, flags=re.DOTALL)


def _strip_html_comments(html: str) -> str:
    return re.sub(r"<!--.*?-->", lambda m: "\n" * m.group(0).count("\n"), html, flags=re.DOTALL)


def _css() -> str:
    p = STATIC / "css" / "toast.css"
    assert p.exists(), f"toast.css 没了：{p}"
    return _strip_css_comments(p.read_text(encoding="utf-8"))


def _tokens(block: str) -> dict[str, str]:
    """把一个 CSS 块里的 `--x: y;` 收成字典。"""
    return {m.group(1): m.group(2).strip()
            for m in re.finditer(r"(--[\w-]+)\s*:\s*([^;}]+)", block)}


def _root_block() -> dict[str, str]:
    m = re.search(r":root\s*\{(.*?)\}", _css(), re.DOTALL)
    assert m, "`:root` 块没了 —— 要么被删了，要么花括号被打断（那会让下面几条静默跳过）"
    return _tokens(m.group(1))


def _dark_block() -> dict[str, str]:
    m = re.search(r'\[data-theme="dark"\]\s*\{(.*?)\}', _css(), re.DOTALL)
    assert m, '`[data-theme="dark"]` 块没了 —— 门户三个页面都读 nl2sql-theme，深色要靠它'
    return _tokens(m.group(1))


def _expand(hexv: str) -> str:
    return hexv


def _luminance(hexv: str) -> float:
    h = hexv.lstrip("#")
    chan = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    chan = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in chan]
    return 0.2126 * chan[0] + 0.7152 * chan[1] + 0.0722 * chan[2]


def _contrast(fg: str, bg: str) -> float:
    a, b = _luminance(_expand(fg)), _luminance(_expand(bg))
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def _page(name: str) -> str:
    return _strip_html_comments((STATIC / name).read_text(encoding="utf-8"))


# ── ① 单一来源：页面里不许再有本地复制 ───────────────────────────────────────

def test_页面里不许再出现本地复制的_toast_配色():
    """剥注释后，四个页面里不得再出现**本地定义**的 toast 规则。

    🔴 判据刻意选「选择器 + 花括号」而不是裸的名字：`toast-success` 这种名字在
    改完之后的注释里还可能出现（说明历史），但 `.toast-success {` 只可能是**真定义**。

    变异：把 user.html 里那四行内联 toast 规则粘回去 ⇒ 红。
    """
    bad: list[str] = []
    for name in _PAGES:
        src = _page(name)
        for pat in (r"\.toast\s*\{", r"\.toast-success\s*\{", r"\.toast-error\s*\{",
                    r"@keyframes\s+slideUp\s*\{"):
            for m in re.finditer(pat, src):
                bad.append(f"{name}:{src[:m.start()].count(chr(10)) + 1} 本地定义了 {m.group(0)}")
    assert not bad, (
        "页面里又出现了本地复制的 toast 样式 —— 外观只准来自 css/toast.css：\n  "
        + "\n  ".join(bad))


def test_旧的类名拼接方式彻底消失():
    """`'toast toast-' + …` 这种拼接是四份复制留下的印记，别再出现。

    变异：把 board.html 的 `'toast-item corner-br '` 改回 `'toast toast-'` ⇒ 红。
    """
    hits: list[str] = []
    for name in _PAGES:
        src = _page(name)
        for m in re.finditer(r"['\"]toast toast-", src):
            hits.append(f"{name}:{src[:m.start()].count(chr(10)) + 1}")
    assert not hits, f"还有页面在拼旧的 `toast toast-` 类名：{hits}"


def test_会弹提示的页面都引了_toast_css():
    """显示提示条的页面必须引到 toast.css，否则盒子完全没有样式。

    判据：页面里出现 `toast-item`（三个页面自建 DOM 用）**或** `<toast-container>`
    （index.html 的宿主）⇒ 就必须有 toast.css 的 `<link>`。

    🔴 判据必须是**真的 `<link>` 标签**，⛔ 不能用「页面里有没有 `/css/toast.css` 这个串」——
    四个页面的新注释里**都写着这个路径**（「外观已收进 /css/toast.css」）⇒ 那样写的话
    删掉 `<link>` 照样绿。这正是本仓 `false-green-test-traps` 里「字符串包含 ≠ 声明存在」那张脸。

    变异：删掉 board.html 里那枚 `<link … /css/toast.css …>` ⇒ 红。
    （user.html 已不再消费 toast.css，对它做这条变异**不会**红 —— 别照着旧注释试。）
    """
    consumers = [n for n in _PAGES
                 if "toast-item" in _page(n) or "<toast-container>" in _page(n)]
    # 🆕 2026-10-25：user.html 的 `toast()` 改成写页内 `.action-msg`（调用点一处没动、只换实现），
    #    它**不再是** toast.css 的消费页。这里由「数个数 ≥4」改成**按名字钉住**：
    #    数个数换个页面也能凑满 4，钉名字才真能发现「谁又偷偷造了一份 / 谁悄悄退出了」。
    assert set(consumers) == {"index.html", "board.html"}, (
        f"toast.css 的消费页集合变了：{sorted(consumers)} —— "
        "新页面要么引 toast.css 用 `.toast-item`，要么走页内提示（⛔ 别再抄第五份）")
    missing = [n for n in consumers
               if not re.search(r'<link\b[^>]*href="[^"]*toast\.css', _page(n))]
    assert not missing, f"这些页面会弹提示却没引 css/toast.css：{missing}"


# ── ② 四档配色 × 两个主题：齐全、是字面量、达 AA ─────────────────────────────

def test_四档配色在两个主题里都齐全且是字面量十六进制():
    """`ok/err/warn/info` × `bg/fg` × `:root`/`dark` —— 一个都不能缺，且值必须是 6 位 hex。

    🔴 为什么要钉"字面量"：`--toast-info-bg: var(--primary-dark)` 这种写法会在
    **深色块里被 app.css 改掉的值污染**（深色下 `--primary-dark` = `#1E90FF`），
    而且闸门没法直接算对比度（要跨文件解析变量）。字面量让两边都确定。

    变异：删掉深色块里的 `--toast-warn-fg` ⇒ 红；把 `#1870cc` 换成 `var(--primary)` ⇒ 红。
    """
    problems: list[str] = []
    for label, block in ((":root", _root_block()), ('[data-theme="dark"]', _dark_block())):
        for tier in _TIERS:
            for suffix in ("bg", "fg"):
                key = f"--toast-{tier}-{suffix}"
                val = block.get(key)
                if val is None:
                    problems.append(f"{label} 缺 {key}")
                elif not re.fullmatch(r"#[0-9a-fA-F]{6}", val):
                    problems.append(f"{label} 的 {key} = {val!r} 不是 6 位 hex 字面量")
    assert not problems, "\n  ".join(problems)


def test_配色达_AA_两个主题各算一遍():
    """两个主题 × 四档，字色对底色的对比度都必须 ≥ 4.5:1。

    🔴 分母是**自己的 bg**，不是页面底色 —— 提示条是不透明盒子，读的人只看盒子里那对。
    这条同时钉住三处**原本不达标**、本次修掉的配色（数字见各自的变异注释）。

    变异（任一条都会红）：
      · `:root` 的 `--toast-info-bg` 改回 `#1E90FF`（`--primary`）⇒ 3.24:1
      · 深色块的 `--toast-info-bg` 改回 `#4da8ff` ⇒ 2.51:1
      · 三处页面失败底色原本用的 `var(--danger)`=#ef4444 + 白字 ⇒ 3.76:1
    """
    bad: list[str] = []
    for label, block in ((":root", _root_block()), ('[data-theme="dark"]', _dark_block())):
        for tier in _TIERS:
            fg = block.get(f"--toast-{tier}-fg")
            bg = block.get(f"--toast-{tier}-bg")
            if fg is None or bg is None:
                continue  # 由上一條负责报缺失，这里不重复报
            ratio = _contrast(fg, bg)
            if ratio < 4.5:
                bad.append(f"{label} 的 {tier}：{fg} on {bg} 只有 {ratio:.2f}:1 —— AA 要 4.5")
    assert not bad, "\n  ".join(bad)


# ── ③ 源码里出现过的 type 都得有配色（新增 type 忘了配 = 透明盒子）─────────────

def _toast_calls() -> list[str]:
    """抽出 `Q.toast(...)` / `this.toast(...)` 的**整段实参**（按括号配对，不靠正则贪吃）。

    只扫 stores 与 app.js —— 那是门户唯一那份实现。user/spaces/board 的 `toast(msg, ok)`
    是另一套（第二参数是 `'ok'`/`'err'` 哨兵，不是 type），故意不收进来。
    """
    files = sorted((STATIC / "js" / "stores").glob("*.js")) + [STATIC / "js" / "app.js"]
    calls: list[str] = []
    for f in files:
        src = f.read_text(encoding="utf-8")
        for m in re.finditer(r"(?:Q|this)\.toast\(", src):
            i, depth = m.end() - 1, 0
            while i < len(src):
                if src[i] == "(":
                    depth += 1
                elif src[i] == ")":
                    depth -= 1
                    if depth == 0:
                        break
                i += 1
            calls.append(src[m.end():i])
    return calls


def _used_types() -> set[str]:
    """每次调用的 type = 那段实参里的**最后一个字符串字面量**（第三参是数字）。

    `Q.toast('a')` ⇒ 无 ⇒ 落到默认 `info`；`Q.toast('a' + x, 'error')` ⇒ `error`。
    """
    types: set[str] = set()
    for args in _toast_calls():
        lits = re.findall(r"'([a-z_]+)'|\"([a-z_]+)\"", args)
        flat = [a or b for a, b in lits]
        types.add(flat[-1] if flat else "info")
    return types


def test_每个用到的_type_都有对应配色():
    """源码里传过的 type，toast.css 里必须有对应规则（`info` 由基类兜底）。

    🔴 这条防的是「新增一档 type 却忘了配色」—— 那一条提示会是**透明白底**，
    不报错、不白屏，只是读不见。

    变异：把 toast.css 里的 `.toast-item.warn, .toast-item.warning` 那条规则删掉 ⇒ 红
    （源码里 query-history.js 传的就是 `'warn'`）。
    """
    used = _used_types()
    assert used >= {"success", "error", "warn", "info"}, (
        f"只抽出 {sorted(used)} —— 抽取退化了（应该至少含 success/error/warn/info）")

    css = _css()
    missing: list[str] = []
    for t in sorted(used):
        cls = _TYPE_TO_CLASS.get(t)
        if cls is None:
            missing.append(f"type {t!r} 在 _TYPE_TO_CLASS 里没登记")
        elif cls == "__BASE__":
            continue  # 基类兜底
        elif not re.search(rf"\.toast-item\.{cls}\b", css):
            missing.append(f"type {t!r} ⇒ 需要 `.toast-item.{cls}` 规则，toast.css 里没有")
    assert not missing, "\n  ".join(missing)
