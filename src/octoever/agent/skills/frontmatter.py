"""`SKILL.md` 的 frontmatter **窄解析器**。

## 🔴 为什么不用 PyYAML（这一条是本模块存在的全部理由）

1. **它不在依赖里。** `pyproject.toml` 的 `dependencies` 里**没有** `pyyaml`
   —— 本机装着它只是因为某个传递依赖顺手带进来的。用它 = 依赖一个**没声明**的包，
   换一次 lock 文件就可能消失，而症状是"上传功能在某台机器上 ImportError"。
2. **YAML 对不可信输入是有面的**：锚点 / 别名可以构造出指数级展开
   （billion laughs），而本仓对不可信输入的口径是**根本不喂给它**
   （同 `skill_packs/manifest.py` 那条"不等价于 SQL 也不算新能力面"的克制）。
3. **它比需求宽得多。** 技能包的 frontmatter **只有标量和小列表**，
   ⛔ 没有嵌套、没有多行块、没有类型推导 —— 用 YAML = 为了用不上的表达力，
   引进一整套解析语义（以及"`no` 会被解析成 False"这类**静默**的类型陷阱）。

⇒ 只认两种形状：`key: 标量` 与 `key: [a, b, c]`。**其余一律报错**。

## 🔴 未知键由**调用方**拒（本模块不管键名）

本模块只回答"这段文本的 frontmatter 长什么样"，⛔ 不知道哪些键合法 ——
那是 `uploaded.ALLOWED_KEYS` 的事。分成两层是因为**合法键集是会变的**
（`requires_modules` 之后还会有别人），而解析语法不该跟着改。

⚠️ 但**语法上的意外一律当场报错**，不"尽力解析"：`skill_packs/manifest.py`
的 `SECTION_FIELDS` 写着同一条纪律 —— **未知的东西报错而不是忽略**，
因为静默忽略的表现是"包里写了、但没生效"，而用户看到的是"装成功了"。
"""

from __future__ import annotations

import re
from typing import NoReturn

#: frontmatter 的定界行。
_DELIM = "---"

#: 只认 `key: value`，键名窄字符集。🔴 不允许空格 / 引号 / 点号 ——
#: 那些是 YAML 的语法，而本解析器**不实现**它们。
_KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):(?:[ \t]+(.*))?$")

#: 允许出现的最多前导空行（真实 md 文件常以空行开头）。
_MAX_LEADING_BLANKS = 20


class FrontmatterError(ValueError):
    """frontmatter 形状不合法。**装载前**抛出，不允许"尽力解析"。"""


def _fail(reason: str) -> NoReturn:
    """🔴 返回类型**必须**是 `NoReturn`，⛔ 不是 `None`：下面几处都是
    「`if 不合法: _fail(...)`」然后**接着用**那个已经被证明非空的值
    （`end` / `m`）。写成 `-> None` 时 type checker 认为控制流还会往下走
    —— 它没错，只是漏了"这个函数必然抛" ⇒ 四个 `arg-type` / `union-attr` /
    `operator` 假报警，而它们会**淹没**真正的问题。"""
    raise FrontmatterError(reason)


def as_scalar(raw: str) -> str:
    """把一个值当**标量**读。成对的引号会被剥掉，其余原样。

    ⚠️ ⛔ 不做类型推导：`true` / `no` / `1.0` 全部是**字符串**。推导出来的
    布尔与字符串在下一层（`uploaded`）比 `==` 时"看起来一样、行为不同"，
    而那是最难查的一类错（`"no"` 与 `False` 都不等于 `DRIVE_PROMPT`，
    但报错信息会让人以为是拼写问题）。
    """
    v = raw.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1].strip()
    return v


def as_list(raw: str) -> list[str]:
    """把一个值当**列表**读：`[a, b]` ⇒ `["a", "b"]`；别的形状 ⇒ 单元素列表。

    ⚠️ 单个值也回列表（而不是报错）是**故意**的：`requires_modules` 只有一项时，
    写 `requires_modules: nl2sql` 与写 `[nl2sql]` 是同一件事，为这个差异报错
    只会教用户去记一条没意义的规则。⛔ 反过来（列表形状给标量字段）**要报错**，
    那不是宽容，是把 `["a","b"]` 塞进 `id` 然后一路静默到写目录时。
    """
    v = raw.strip()
    if not (v.startswith("[") and v.endswith("]")):
        return [as_scalar(raw)] if v else []
    inner = v[1:-1].strip()
    if not inner:
        return []
    return [as_scalar(p) for p in inner.split(",")]


def split(text: str) -> tuple[dict[str, str], str]:
    """把 `SKILL.md` 拆成 `(frontmatter 原始键值, body)`。

    - 值一律是**原始字符串**（列表也原样留着 `[...]`），由调用方决定怎么解释
      （`as_list` / `as_scalar`）—— 本模块不认识哪个键是列表。
    - body 是**闭合行之后**的全部内容，只掐掉紧跟其后的那**一个**换行
      （否则每个 body 都平白多一行空行，而它会进系统提示词）。
    - 缺 frontmatter / 不闭合 / 行形状不认识 ⇒ `FrontmatterError`。
    """
    text = text.removeprefix("﻿")
    lines = text.split("\n")

    i = 0
    blanks = 0
    while i < len(lines) and lines[i].strip() == "":
        blanks += 1
        if blanks > _MAX_LEADING_BLANKS:
            _fail("文件开头空行过多，找不到 frontmatter")
        i += 1
    if i >= len(lines) or lines[i].strip() != _DELIM:
        _fail(f"文件必须以一行 `{_DELIM}` 开头（frontmatter 定界）")

    start = i + 1
    end = None
    for j in range(start, len(lines)):
        if lines[j].strip() == _DELIM:
            end = j
            break
    if end is None:
        _fail(f"frontmatter 没有闭合（找不到第二行 `{_DELIM}`）")

    fields: dict[str, str] = {}
    for k in range(start, end):
        line = lines[k]
        if line.strip() == "":
            continue
        m = _KEY_RE.match(line)
        if not m:
            # 🔴 这里挡的正是 YAML 的那套语法（嵌套 / 多行块 / 列表项 `- x`）：
            # 它们看起来"像那么回事"，而本解析器**不实现**它们 ⇒ 静默当成
            # 字符串会把一整段结构变成一个乱串，最后表现成"装上了但配置不对"。
            _fail(f"frontmatter 第 {k + 1} 行不是 `键: 值` 的形状：{line!r}"
                  f"（⛔ 不支持嵌套 / 多行块 / `- ` 列表项）")
        key = m.group(1)
        raw = m.group(2) or ""
        if key in fields:
            _fail(f"frontmatter 里 `{key}` 出现了两次")
        if raw.strip() == "":
            _fail(f"frontmatter 里 `{key}` 是空值（⛔ 不支持多行取值）")
        fields[key] = raw

    if not fields:
        _fail("frontmatter 是空的")

    body = "\n".join(lines[end + 1:])
    body = body.removeprefix("\n")
    return fields, body
