"""对话屏「在场」心跳的判据闸门（挂起唤醒批 · 2026-09-28 收紧）。

### 为什么要有这个文件

`agent_tasks.last_viewed_at` 是**终局通知该不该推**的**唯一**输入：平台认为
「人还在看」就不推完成提醒。而它的唯一写入口是对话屏那条 15s 心跳。

2026-09-28 用户报障：**人不在那块屏前，服务端仍报「发起人还在场
（last_viewed_at=01:19:34）⇒ 不推送」，非要关掉页面才判离场**。
根因是那条心跳只认「组件还挂载着」，而 `setInterval` 在**页开着但没人看**
（另一块显示器 / 窗口被盖住）时照跳 —— 浏览器只在标签切到后台时降频，
而且降到 ~1 次/分**恰好压在**服务端 60s 窗口上。

修法 = 判据补两条代理量（切后台 + 本机 60s 无输入）。**这两条都是"更容易
判你离场 ⇒ 更容易推"的方向**，所以任何一条被悄悄删掉都不会报错、不会白屏，
只会让用户重新回到「盯着屏幕却收不到提醒 / 没盯着却永远收不到」的静默态
—— 只有断言能拦。

### 判据为什么落在**函数切片**里，不是「字符串在文件里存在」

本仓前科（`false-green-test-traps` 第 21 条）：变异可能改到**别处**的同一段文本，
而「文件里有这句话」那条尺子量不出来 ⇒ 每条断言先切出它那个函数的函数体，
并在切片前断言函数头**唯一**。

### 逐条变异（没红的用例是空用例 —— 改完按这里的写法各跑一遍）

* `pingPresence` 去掉 `presenceAllowed()` 那一行 ⇒ `test_心跳必须先过在场判据` 红；
* `presenceAllowed` 去掉 `visibilityState` 那一句、或去掉 `IDLE_MS` 那一句 ⇒
  `test_两条代理量都在_在场判据里` 红；
* `ensurePresence` 去掉 `lastActiveAt = Date.now()` ⇒
  `test_起心跳的第一跳不许被自己拦下` 红（现场表现 = 那个「立刻打一次」静默不发）；
* `noteActivity` 去掉 `if (!presenceOn) pingPresence()` ⇒
  `test_从离场回到在场要立刻补一跳` 红；
* `stopActivityWatch` 里 `{ capture: true }` 去掉 ⇒
  `test_监听的挂与摘必须逐条对齐` 红（监听静默留着）；
* `stopPresence` 去掉 `stopActivityWatch()` ⇒ `test_卸载要摘掉输入监听` 红；
* 在任务列表屏也打一次心跳 ⇒ `test_全_agent_前端只有一处写在场` 红；
* 改了源码不重新构建（`index.html` 还指着改动前那版产物）⇒
  `test_构建产物里带着这次的改动` 红（已实跑：把 src 指回 HEAD 里那版 bundle）；
* 把 `config.py` 的 `agent_presence_window_s` 调到小于心跳间隔 ⇒
  `test_心跳间隔与服务端窗口成对` 红。
"""

from __future__ import annotations

import re
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
_FE = _REPO / "frontend-agent" / "src"
_CHAT = _FE / "views" / "ChatView.vue"
_CONFIG = _REPO / "src" / "octoever" / "config.py"
_DIST_INDEX = _REPO / "src" / "octoever" / "static" / "agent-dist" / "index.html"


def _src() -> str:
    return _CHAT.read_text(encoding="utf-8")


def _strip_comments(js: str) -> str:
    """去掉注释后返回（行数不变）。

    🔴 断言必须看**代码**：注释里提到某个标识符**不算「它存在」**
    （本仓那条「字符串包含 ≠ 声明存在」）。这里的函数体注释里恰好写满了
    `presenceAllowed()` / `noteActivity` 这类标识符 —— 不剥掉的话，
    把上面那行判据**整行删掉**、只要注释里还留着这个名字，闸门就照旧绿。
    """
    js = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), js, flags=re.DOTALL)
    return "\n".join("" if ln.strip().startswith("//") else ln for ln in js.splitlines())


def _fn_body(src: str, name: str) -> str:
    """切出 `function <name>(...) { ... }` 的**函数体**（含花括号，已剥注释）。

    🔴 先断言函数头唯一：切片必须**相对**这个头，否则「文件里另有同名串」时
    切出来的可能是别处那一段（第 21 条陷阱）。
    """
    head = f"function {name}("
    assert src.count(head) == 1, f"`{head}` 应当只出现一次，实际 {src.count(head)} 次"
    start = src.index("{", src.index(head))
    depth = 0
    for i in range(start, len(src)):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                return _strip_comments(src[start:i + 1])
    raise AssertionError(f"`{name}` 的花括号不配对 —— 切片本身不可信")


# ── 心跳的判据 ──────────────────────────────────────────────────────────────

def test_心跳必须先过在场判据():
    """`pingPresence` 里**先判后发**，且那个判据的失败分支是 `return`。

    ⚠️ 变异：删掉 `if (!presenceAllowed()) { presenceOn = false; return }` 那一行
    ⇒ 本条红（那正是"页开着就一直算在场"的原状）。
    """
    body = _fn_body(_src(), "pingPresence")
    assert "presenceAllowed()" in body, "心跳没有过在场判据"
    guard = [ln for ln in body.splitlines()
             if "!presenceAllowed()" in ln and "return" in ln]
    assert guard, "在场判据必须有一个早退分支（否则只是「顺便调用一次」）"
    assert body.index("presenceAllowed()") < body.index("app.markViewed"), \
        "判据必须在写之前 —— 写在后面等于没判"


def test_两条代理量都在_在场判据里():
    """`presenceAllowed` = ①页不在后台 ②本机近 60s 有输入（外加 `disposed` 守卫）。

    ⚠️ 变异：删 `visibilityState` 那句 ⇒ 红；删 `lastActiveAt`/`IDLE_MS` 那句 ⇒ 红；
    删 `disposed` 那句 ⇒ 红（卸载后仍会打）。
    """
    body = _fn_body(_src(), "presenceAllowed")
    assert "disposed" in body, "少了卸载守卫"
    assert "visibilityState" in body and "hidden" in body, "少了「切到后台」这条"
    assert "lastActiveAt" in body and "IDLE_MS" in body, "少了「本机无输入」这条"
    # 默认放行：判据是"排除了才不发"，⛔ 不是"证明了才发" —— 方向搞反的后果是
    # 通知静默不发（这一列存在的理由就是它）。
    assert re.search(r"return\s+Date\.now\(\)\s*-\s*lastActiveAt\s*<\s*IDLE_MS", body), \
        "最后那条判据应当以「默认在场」的形式返回"


def test_起心跳的第一跳不许被自己拦下():
    """`ensurePresence` 里 `lastActiveAt` 的初值必须在**打第一跳之前**补上。

    ⚠️ 变异：删掉 `lastActiveAt = Date.now()` ⇒ 本条红。
    现场表现**静默**：`presenceAllowed()` 恒假 ⇒ 「一登记就立刻打一次」变成不发，
    而它与「压根没接线」长得一模一样（那些短于 15s 就跑完的任务必然被判成
    「用户不在」而多推一条）。
    """
    body = _fn_body(_src(), "ensurePresence")
    assert "presenceAllowed()" not in body, \
        "起心跳时不该再判一次在场（人在不在由记时间戳的那一步表达）"
    assert "lastActiveAt = Date.now()" in body, "第一跳之前必须补在场时间戳"
    assert body.index("lastActiveAt = Date.now()") < body.index("pingPresence()"), \
        "顺序反了 ⇒ 第一跳照样被拦下"
    assert "startActivityWatch()" in body, "起心跳必须同时挂上输入监听"
    assert "setInterval(pingPresence, PRESENCE_MS)" in body


def test_从离场回到在场要立刻补一跳():
    """`noteActivity`：更新在场时间戳；**只有**从「判成离场」回来时才补一跳。

    🔴 两头都要钉住：少补那一跳 ⇒ 人刚回来、任务恰好跑完会被判成不在场而多推；
    每次都补 ⇒ `mousemove` 每秒一个 POST。

    ⚠️ 变异：`if (!presenceOn) pingPresence()` → `if (false) pingPresence()` ⇒ 红。
    """
    body = _fn_body(_src(), "noteActivity")
    assert "lastActiveAt = Date.now()" in body, "有输入却不记在场时间戳"
    assert re.search(r"if\s*\(\s*!\s*presenceOn\s*\)\s*pingPresence\(\)", body), \
        "少了「从离场回到在场」的补跳；或把它写成了无条件的（POST 风暴）"


def test_监听的挂与摘必须逐条对齐():
    """输入监听的**挂**与**摘**必须同一份清单、同一套选项。

    ⚠️ 变异：`stopActivityWatch` 里去掉 `{ capture: true }` ⇒ 本条红。
    漏了它监听**静默留着**：这一屏卸载后每次 `mousemove` 还在跑一遍 `noteActivity`。
    """
    src = _src()
    events = re.search(r"const ACTIVITY_EVENTS = \[([^\]]*)\]", src)
    assert events, "找不到输入事件清单"
    names = re.findall(r"'([a-z]+)'", events.group(1))
    assert len(names) >= 5, f"输入事件太少，覆盖不到「人在这台机器前」：{names}"

    start = _fn_body(src, "startActivityWatch")
    stop = _fn_body(src, "stopActivityWatch")
    assert "ACTIVITY_EVENTS" in start and "ACTIVITY_EVENTS" in stop, \
        "挂与摘必须遍历同一份清单（手抄一份必然漂移）"
    assert "{ passive: true, capture: true }" in start, "挂的时候应当 passive + capture"
    assert "{ capture: true }" in stop, (
        "摘的时候 capture 必须跟着带上（passive 不参与匹配，但 capture 参与）"
        "—— 漏了它监听会静默留着"
    )
    for body, verb in ((start, "add"), (stop, "remove")):
        assert f"window.{verb}EventListener(ev, noteActivity" in body, f"{verb} 没走清单"
        assert "visibilitychange" in body, f"{verb} 少了 visibilitychange"
    # ⛔ 刻意不听 `blur`：焦点去别的窗口不等于人走了（两块屏是常态）。
    assert "blur" not in start and "blur" not in stop, \
        "`blur` 会把「焦点在另一个窗口」判成离场 —— 那是刻意不用的判据"


def test_卸载要摘掉输入监听():
    """`stopPresence` 除了清定时器，还要摘监听。

    ⚠️ 变异：删掉 `stopActivityWatch()` ⇒ 红。
    """
    body = _fn_body(_src(), "stopPresence")
    assert "clearInterval(presenceTimer)" in body, "没清心跳定时器"
    assert "stopActivityWatch()" in body, "没摘输入监听（卸载后还在跑）"


def test_全_agent_前端只有一处写在场():
    """「在场」只能由**对话屏里那一条心跳**写，且只写一次。

    🔴 在任务**列表屏**也打一次 = 把在场的定义悄悄放宽成「打开过这个页面」，
    而终局通知就再也不会发出去了（设计稿 §9-9 登记的另一面）。

    ⚠️ 变异：在别处再加一次 `app.markViewed(...)` ⇒ 本条红。
    """
    hits: list[str] = []
    for path in sorted(_FE.rglob("*.js")) + sorted(_FE.rglob("*.vue")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "app.markViewed(" in line:
                hits.append(f"{path.relative_to(_REPO)}:{n}")
    assert len(hits) == 1, f"写在场的地方应当只有心跳那一处，实际：{hits}"
    assert "views/ChatView.vue" in hits[0], f"唯一的写点跑到了对话屏之外：{hits}"


# ── 两个数是一对不变式 ─────────────────────────────────────────────────────

def test_心跳间隔与服务端窗口成对():
    """前端 15s 心跳 vs 服务端 60s 在场窗口：前者必须显著小于后者。

    ⚠️ 变异：把 `config.py` 的 `agent_presence_window_s` 改成 10 ⇒ 本条红
    （症状 = 还在看着屏幕的人被推一条）。反向（把心跳调大）同样红。
    """
    src = _src()
    beat = int(re.search(r"const PRESENCE_MS = (\d+) \* 1000", src).group(1))
    idle = int(re.search(r"const IDLE_MS = (\d+) \* 1000", src).group(1))
    window = int(re.search(
        r"agent_presence_window_s:\s*int\s*=\s*(\d+)",
        _CONFIG.read_text(encoding="utf-8")).group(1))
    assert beat * 4 <= window, f"心跳 {beat}s 相对窗口 {window}s 太稀疏（要 4 倍余量）"
    assert idle > beat, (
        f"空闲阈值 {idle}s 不大于心跳 {beat}s ⇒ 正常读屏时会反复在在场/离场之间抖动"
    )
    assert idle <= window * 2, f"空闲阈值 {idle}s 相对窗口 {window}s 太钝（判离场会拖很久）"


def test_构建产物里带着这次的改动():
    """`agent-dist` 里那个**真的被加载的** js 必须含这次的判据。

    🔴 本仓纪律：`frontend-*` 的 dist 必须与源码同批提交。构建产物陈旧时，
    上面所有断言照旧全绿，而线上跑的还是「页开着就算在场」的旧行为。

    🪤 **标记只能挑字符串字面量**：`pingPresence` / `ensurePresence` /
    `presenceAllowed` / `ACTIVITY_EVENTS` 这些**函数名与变量名全被压缩器改名了**
    （现查旧 bundle：`pingPresence` 0 次、`ensurePresence` 0 次），
    拿它们当标记会让这条断言**永远红**，而"永远红"的下场通常是被顺手删掉。
    ⇒ 用两个**这次新引进的事件名**（它们必然是字面量，压缩改不掉）：
    `visibilitychange` / `touchstart` —— 并已现查旧 bundle 里两者**都是 0 次**，
    所以这条断言真的能区分新旧产物。

    ⚠️ **能测到什么、测不到什么（如实登记）**：它能测「产物还是**改动前那一版**」
    （= 改了源码没构建，那正是本仓那条纪律要防的），**测不到**「源码被改坏、
    而标记串恰好在别处还留着一份」这种部分漂移 —— 本仓没有"产物与源码逐字节对得上"
    的判据（构建不在测试里跑）。所以上面那 8 条源码级断言才是主判据，这条只是兜底。

    ⚠️ 变异（已实跑）：把 `index.html` 指到 HEAD 里那版 `index.FiF1X1PP.js`
    （= 改动前的产物）⇒ 红。
    """
    html = _DIST_INDEX.read_text(encoding="utf-8")
    srcs = re.findall(r'src="([^"]*index\.[^"]*\.js)"', html)
    assert len(srcs) == 1, f"应当只有一个入口 bundle，实际 {srcs}"
    # `index.html` 里那个 `src` 是**站内绝对路径**（`/agent-dist/js/…`），
    # 相对的是 `static/`（= `agent-dist` 的上一级）。
    bundle = _DIST_INDEX.parents[1] / srcs[0].lstrip("/")
    assert bundle.is_file(), f"index.html 指向的 bundle 不存在：{bundle}"
    js = bundle.read_text(encoding="utf-8")
    for marker in ("visibilitychange", "touchstart"):
        assert marker in js, f"构建产物里没有 `{marker}` ⇒ dist 是旧的（重新构建）"
