"""选择器配置的**语法**体检（纯函数，零 IO）。

为什么需要它：运行时 `parser._select` 把选择器异常**吞成 0 命中**（只写 module logger），
用户只看到「抽不出来」而没有任何报错。2026-09-11 湖北 `gat.hubei.gov.cn` 事故就是这么静默的——
入口链接里配的 `//div[@class="content"]//h2 ｜//div[@class="article"]//h2` 中 `｜` 是**全角**，
XPath 并集须用半角 `|` → 整条表达式非法 → 0 命中 → 引擎静默回退 `<title>`。
本模块把那一刻的错误**提前到配置时**。

**判定顺序（不要调换）**：先语法探测，探测失败**才**扫全角字符做归因。
理由：字符串字面量里的全角是合法的（`contains(text(),"（一）")`），把全角扫描做成独立闸门会误杀；
做成「探测失败的归因」则**零误报**。

边界：只 lint **选择器**键 —— `selector` / `title_selector` / `content_selector` / `fields[].selector`。
`pagination` 是模板（`a.next` · `page/{n}`）、`data_path` / `url_field` 是 JSON 路径，一律不 lint
（误 lint 会把合法配置判死）。

只做**语法**判定。语法合法但匹配不上的（如 `@class="content"` 撞真实 class `content mt20`）
只能拿真实页面判 —— 那是 `parser.count_matches` + 试抓预览的职责。
"""

from __future__ import annotations

from .parser import probe_selector

# 全角 / 异体字符 → (半角替代, 码位)。仅在**引号外**且**语法探测已失败**时才报。
_FULLWIDTH: dict[str, tuple[str, str]] = {
    "｜": ("|", "U+FF5C"), "（": ("(", "U+FF08"), "）": (")", "U+FF09"),
    "［": ("[", "U+FF3B"), "］": ("]", "U+FF3D"), "｛": ("{", "U+FF5B"), "｝": ("}", "U+FF5D"),
    "／": ("/", "U+FF0F"), "＼": ("\\", "U+FF3C"), "＂": ('"', "U+FF02"), "＇": ("'", "U+FF07"),
    "＠": ("@", "U+FF20"), "＝": ("=", "U+FF1D"), "．": (".", "U+FF0E"), "，": (",", "U+FF0C"),
    "：": (":", "U+FF1A"), "；": (";", "U+FF1B"), "！": ("!", "U+FF01"), "＃": ("#", "U+FF03"),
    "＄": ("$", "U+FF04"), "％": ("%", "U+FF05"), "＆": ("&", "U+FF06"), "＊": ("*", "U+FF0A"),
    "＋": ("+", "U+FF0B"), "－": ("-", "U+FF0D"), "＜": ("<", "U+FF1C"), "＞": (">", "U+FF1E"),
    "？": ("?", "U+FF1F"),
    "、": (",", "U+3001"), "。": (".", "U+3002"), "【": ("[", "U+3010"), "】": ("]", "U+3011"),
    "“": ('"', "U+201C"), "”": ('"', "U+201D"), "‘": ("'", "U+2018"), "’": ("'", "U+2019"),
    "\u3000": (" ", "U+3000"), "\u00a0": (" ", "U+00A0"),
    "\u200b": ("", "U+200B"), "\ufeff": ("", "U+FEFF"),
}

# 一个 parse 字典里的选择器键（**键集固定**，且刻意不含 pagination / data_path / url_field）
_SELECTOR_KEYS: tuple[tuple[str, str], ...] = (
    ("selector", "条目选择器"),
    ("title_selector", "标题选择器"),
    ("content_selector", "正文选择器"),
    ("attachment_selector", "附件选择器"),  # v0.63：附件链接选择器，同样只做语法体检
)


def _lxml_available() -> bool:
    try:
        import lxml.html  # noqa: F401
        return True
    except ImportError:
        return False


def _first_fullwidth(sel: str) -> tuple[str, str, str] | None:
    """引号**外**的首个全角字符 → `(字符, 半角建议, 码位)`；没有 → `None`。

    引号状态机只认成对 `'` / `"`（不处理 `\\` 转义）。失败方向是安全的：漏闭合只会**少报**，
    而语法探测本身已给出结论，不会因此放过一个错选择器；过报才是必须避免的。
    """
    quote = ""
    for ch in sel:
        if quote:
            if ch == quote:
                quote = ""
            continue
        if ch in ("'", '"'):
            quote = ch
            continue
        hit = _FULLWIDTH.get(ch)
        if hit:
            return ch, hit[0], hit[1]
    return None


def lint_selector(sel) -> dict:
    """单个选择器的语法体检。

    → `{"ok", "kind", "message", "char", "code", "suggest"}`
    `kind` ∈ `empty` | `ok` | `unavailable` | `fullwidth` | `syntax`；
    其中 `empty` / `ok` / `unavailable` 一律 `ok=True` —— 空值、正常、缺 lxml **都不拦**。
    """
    out = {"ok": True, "kind": "empty", "message": "", "char": "", "code": "", "suggest": ""}
    raw = str(sel).strip() if sel is not None else ""
    if not raw:
        return out
    if not _lxml_available():
        return {**out, "kind": "unavailable"}

    def _fw(hit: tuple[str, str, str], *, blocks: bool) -> dict:
        ch, suggest, code = hit
        fix = f"，应改成半角 {suggest}" if suggest else "（不可见字符，建议删掉）"
        tail = ("它会让整条表达式非法、被静默当成 0 命中" if blocks
                else "语法虽能通过，但它只会被当成普通字符 → 实际命中 0")
        return {"ok": not blocks, "kind": "fullwidth" if blocks else "fullwidth_warn",
                "char": ch, "code": code, "suggest": suggest,
                "message": f"选择器里有全角字符「{ch}」({code}){fix} —— {tail}"}

    err = probe_selector(raw)
    hit = _first_fullwidth(raw)
    if err:
        if hit:  # 归因：整条表达式非法多半就是这个全角字符造成的
            return _fw(hit, blocks=True)
        return {
            "ok": False, "kind": "syntax", "char": "", "code": "", "suggest": "",
            "message": f"选择器语法无效：{err}。请检查括号 / 引号 / 属性写法",
        }
    if hit:
        # 语法能过但含全角：**不阻断**，只提示。CSS 里全角会被当成普通标识符
        # （`｜` / `div ｜ p` 都能解析、恒 0 命中），与事故同一类静默陷阱，只是换了个语法面。
        return _fw(hit, blocks=False)
    return {**out, "kind": "ok"}


def lint_parse_selectors(parse, *, where: str = "") -> list[str]:
    """一个 parse 字典里的**全部**选择器语法问题文案（`[]` = 通过）。

    `where` 用于点明出处（如「站点解析默认」「入口链接独立解析」）。
    """
    out: list[str] = []
    if not isinstance(parse, dict):
        return out

    def _wrap(label: str, msg: str) -> str:
        return f"{where}{label}：{msg}" if where else f"{label}：{msg}"

    for key, label in _SELECTOR_KEYS:
        res = lint_selector(parse.get(key))
        if not res["ok"]:
            out.append(_wrap(label, res["message"]))

    fields = parse.get("fields")
    if isinstance(fields, list):
        for i, f in enumerate(fields, 1):
            if not isinstance(f, dict):
                continue
            res = lint_selector(f.get("selector"))
            if not res["ok"]:
                nm = str(f.get("name") or "").strip() or f"#{i}"
                out.append(_wrap(f"自定义字段「{nm}」", res["message"]))
    return out


def lint_selectors(items) -> dict[str, dict]:
    """批量体检：仅对**非空**值出结果（空值省略，前端无需渲染）。"""
    out: dict[str, dict] = {}
    if not isinstance(items, dict):
        return out
    for k, v in items.items():
        if v is None or not str(v).strip():
            continue
        out[str(k)] = lint_selector(v)
    return out
