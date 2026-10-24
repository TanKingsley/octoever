#!/usr/bin/env python3
"""通用变异跑法 —— 把「一条变异必须让用例当场红」做成**一份实现**。

## 为什么有这个文件

本仓铁律：**没红的用例是空用例**（`false-green-test-traps`）。
这条纪律原先靠一批放在 `/tmp` 的一次性脚本守 —— **9 个** py 脚本各自实现了**逐字相同**的
装置：备份 → 逐条替换 → 跑 pytest → 期望红 → 立刻还原 → `cmp` 逐字节校验。
`/tmp` 换会话就没了（本仓对 `/tmp` 有两条硬教训：陈旧备份会盖回改动、符号链接叠加层丢过
未提交的 `app.js`）。本文件是那些脚本的**唯一实现**，权威设计稿
`docs/archive/verification-harness-design.md`。

🔴 **它已经真的兑现过一次代价**（2026-09-28）：`src/octoever/mcp_ext/bulkhead.py` 的
`if hit is None:` 在工作区里躺了很久 —— 那正是 `/tmp` 那批 `bh_mutate.py` 的 **M7 变异后的文本**，
还原失败且无人察觉（判据里那条 `test_changing_the_cap_takes_effect_without_a_restart`
一直红着，看起来像「有人改过这行」）。⇒ 还原责任收进本器：
每条**立刻**还原（`finally`）+ 收尾逐字节复校 + 复跑全绿。

## 装置自身修掉的一个缺陷

那些旧脚本都只写 `assert old in orig`，然后 `orig.replace(old, new, 1)` ——
**只保证「找得到」，不保证「只出现一次」**。这正是 `false-green-test-traps` 第 21 条：
变异改到**别处的同一段文本**，红了却被读成本条有效。本器**机械地**要求 `count(old) == 1`，
不满足即整条拒绝、计入失败。

（这不是我臆测的风险：`catalog_mutate.py` 的 B18 上方留着手写注释
「⚠️ 同一行在这份文件里有 4 处 ⇒ 变异串必须带上独一无二的**上文**」——
作者知道，但只能靠人肉守。）

## 用法

    python scripts/mutate.py tests/test_mcp_ext_catalog.py
    python scripts/mutate.py tests/test_agent_config_api.py
    python scripts/mutate.py --list tests/test_mcp_ext_catalog.py
    python scripts/mutate.py --only N19,N26 tests/test_agent_task_notice.py   # 只跑这几条

⚠️ `--only` 是**省时**用的（一次全量几分钟）：token 可以是名字开头的编号（`N19`）、
名字里的任意子串、或 1 起的序号。🔴 **一条都没匹配上 ⇒ 直接报错退出**，⛔ 不是「跑 0 条
然后全绿」——那种绿什么都没证明。⚠️ 被筛掉的那些**这趟没有验证**，输出里会明写，
别把 `--only` 的一趟当成全量结论。

变异清单住在**判据测试文件自己**的模块级 `MUTATIONS` 里（数据挨着判据 ⇒ 不会漂）。
认的形状（**按元素类型分派**，旧的两种一字不改）：

    MUTATION_TARGET = "src/octoever/mcp_ext/loader.py"   # 可选：三元组共用的目标
    MUTATIONS = [
        # ① 4 元组：单编辑
        ("B11 装配侧不再看 space_disabled", "src/…/loader.py", '原文', '改成'),
        # ② 3 元组 + MUTATION_TARGET：单编辑
        ("B12 目录把 blocked_by 恒清空", '原文', '改成'),
        # ③ 3 元组：**同文件多编辑**（原子 —— 一处不算数）
        ("M10 把取名额挪进记账 try", "src/…/loader.py", [('原文甲', '改成甲'), ('原文乙', '改成乙')]),
        # ④ 2 元组：**跨文件复合**
        ("M17 /resume 放行 + 换 CAS", [(REL_A, [('原文甲', '改成甲')]), (REL_B, [('原文乙', '改成乙')])]),
        # ⑤ 5 元组：单编辑 + red
        ("E1 忽略 offset（永远回第一页）", ROUTES, '原文', '改成', "tests/test_crawl_runs.py::TestSnapshotRead::test_分页与列集稳定"),
    ]
    # ⚠️ red 还能加在 ③④ 的末尾（成为 4 元组 / 3 元组），见下。

⛔ **绝不 `git checkout`**（会毁掉未提交的工作）—— 原文读进内存，每条**立刻**写回
（`finally` 里），收尾 `cmp` 逐字节校验。

⛔ **不进 CI**：每条变异是一次完整 pytest 进程。这是**人工**装置，不是闸门。

## 判据一：有没有红

期望红哪条只能靠**变异名字**表达 —— 光看名字，本器只判「跑绿了没有」。
⚠️ **红了也不必然是这条变异有效**：唯一性检查挡的是最常见的假绿，
但它挡不住「删掉 A 之后 B 那条用例恰好也红」。⇒ 逐条看输出里的 `FAILED` 行，别只看总数。

## 判据二：red 字段 —— 红了，还得**是这条**

形状里那个可选的 **red** 字段（一个 pytest node 串，或一串 node）声明
「这条变异**该**让哪条用例红」。给了它，本器就**真的用它判**，于是有三种结局：

    ✅ 红 且 该 node 出现在 FAILED 行里        —— 这条断言确实守着这个行为
    ❌ 没红（或该 node 单独跑是绿的）          —— 这句声明是空的，改断言或改声明
    🔴 红了，但**红的不是这条**                —— 别处有断言也在守它；要么补声明，要么查清是谁

🔴 第三种正是上面「判据一」够不着的那一格。代价如实登记：node 名一旦漂了
（用例改名、挪文件、拆类），**有效**的变异会被报成失败 —— **这是特性不是 bug**，
正是它该报的。⇒ red 字段写的是**逐字的 node**，与 `count(old) == 1` 同理：
声明与代码对不上就该炸，不该静默降级。

⚠️ 给了 red 的变异，跑的是**该 node 所属的整份判据文件**（⛔ 不是只跑那个 node ——
只跑它的话「红的是不是这条」就成了恒真的空话）。没给 red 的老批次照旧跑整份判据文件。
"""

from __future__ import annotations

import argparse
import ast
import os
import pathlib
import subprocess
import sys

_REPO = pathlib.Path(__file__).resolve().parents[1]

#: 判据测试文件里允许出现的模块级名。`MUTATIONS` 必需；`MUTATION_TARGET` 可选。
_KEYS = ("MUTATIONS", "MUTATION_TARGET")

#: 归一化后的一条变异：`(名字, ((目标文件, 原文, 改成), …), (red node, …))`。
Mutation = tuple[str, tuple[tuple[str, str, str], ...], tuple[str, ...]]


class MutationSpecError(Exception):
    """判据文件里的 `MUTATIONS` 本身不合法（形状/取值），不是某条变异没红。"""


def _literal_body(src: str) -> dict[str, object]:
    """按 **AST** 抠出模块级的 `MUTATIONS` / `MUTATION_TARGET` 字面量。

    🔴 **不 import 那个测试文件**。两个理由：① `tests/` 不是包（无 `__init__.py`），
    按路径 import 要自己塞 `sys.path`；② import 一个测试模块会**执行它的模块级代码**
    （fixture、`app` 导入、环境改写）—— 一个只负责「改文件、跑 pytest」的装置
    不该有那种副作用。
    ⇒ 代价：两个常量必须是**字面量**（字符串/元组/列表），⛔ 不能用 f-string 或循环拼。
    这是有意的约束 —— 变异串本来就该是逐字原文。
    ⚠️ 收编旧脚本时这条约束会咬人：那些脚本用 `ROUTES` / `E` 这类**模块级名字**指路径与
    node ⇒ 收编时必须**展平成裸字面量**（`"src/octoever/crawl/routes.py"`、
    `"tests/test_crawl_runs.py::TestSnapshotRead::test_x"`）。
    """
    tree = ast.parse(src)
    out: dict[str, object] = {}
    for node in tree.body:
        target: ast.expr | None = None
        value: ast.expr | None = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target, value = node.target, node.value
        if isinstance(target, ast.Name) and target.id in _KEYS and value is not None:
            out[target.id] = ast.literal_eval(value)
    return out


def _is_pairs(x: object) -> bool:
    """`[(原文, 改成), …]` —— 元素是「两个字符串」的元组/列表。"""
    return (isinstance(x, (list, tuple)) and bool(x)
            and all(isinstance(p, (tuple, list)) and len(p) == 2
                    and all(isinstance(s, str) for s in p) for p in x))


def _is_compound(x: object) -> bool:
    """`[(目标文件, [(原文, 改成), …]), …]` —— 跨文件复合。

    ⚠️ 与 `_is_pairs` 互斥：同一份 `[(a, b)]` 若 `a` 是串、`b` 是对列表，`_is_pairs` 判否
    （`b` 不是 str）⇒ 分派不会含糊。
    """
    return (isinstance(x, (list, tuple)) and bool(x)
            and all(isinstance(p, (tuple, list)) and len(p) == 2
                    and isinstance(p[0], str) and _is_pairs(p[1]) for p in x))


def _flatten_compound(compound: object) -> list[tuple[str, str, str]]:
    """`[(目标文件, [(原文, 改成), …]), …]` ⇒ 展平成 `[(目标文件, 原文, 改成), …]`。

    跨文件复合**只有这一处**实现 —— 二元组 `(名字, 复合)` 与三元组 `(名字, 复合, red)`
    都走它，于是「所有文件都改到」这条性质只有**一个**地方能出错
    （自测里那条 H5 变异因此能一次盖住两种写法）。
    """
    return [(t, o, w) for t, ps in compound for o, w in ps]


def _as_red(x: object, where: str) -> tuple[str, ...]:
    """red 字段归一化成 `tuple[str, ...]`：`None` ⇒ 空；单个串 ⇒ 一元组。"""
    if x is None:
        return ()
    if isinstance(x, str):
        return (x,)
    if isinstance(x, (list, tuple)) and all(isinstance(s, str) for s in x):
        return tuple(x)
    raise MutationSpecError(
        f"{where} 的 red 字段既不是串也不是串的列表/元组（要 pytest node 串）：{x!r}")


def load_spec(test_file: pathlib.Path) -> list[Mutation]:
    """读并校验变异清单，归一化成 `(名字, 编辑列表, red 列表)`。

    认的形状见模块 docstring 的「用法」。**按元素类型分派**，不看元组长度以外的东西 ——
    长度相同的两种形状靠「哪个槽是 list」区分。
    """
    body = _literal_body(test_file.read_text(encoding="utf-8"))
    if "MUTATIONS" not in body:
        raise MutationSpecError(
            f"{test_file} 里没有模块级 `MUTATIONS` —— 本器只跑「判据自带变异清单」的文件")
    raw = body["MUTATIONS"]
    if not isinstance(raw, list) or not raw:
        raise MutationSpecError(f"{test_file} 的 `MUTATIONS` 不是非空列表")

    default_target = body.get("MUTATION_TARGET")
    out: list[Mutation] = []
    for i, item in enumerate(raw):
        if not isinstance(item, tuple):
            raise MutationSpecError(f"{test_file} 的 MUTATIONS[{i}] 不是元组：{item!r}")
        where = f"{test_file} 的 MUTATIONS[{i}]"
        # 归一化成 (名字, 原始编辑列表, red 字段原始值)；下面再逐处校验编辑。
        raw_edits: list[tuple[str, str, str]]
        match item:
            case (str() as name, str() as t, str() as old, str() as new, red):
                raw_edits, redv = [(t, old, new)], red
            case (str() as name, str() as t, pairs, red) if _is_pairs(pairs):
                raw_edits = [(t, o, w) for o, w in pairs]
                redv = red
            case (str() as name, str() as t, str() as old, str() as new):
                raw_edits, redv = [(t, old, new)], None
            case (str() as name, compound, *rest) if _is_compound(compound) and len(rest) <= 1:
                raw_edits = _flatten_compound(compound)
                redv = rest[0] if rest else None
            case (str() as name, str() as t, pairs) if _is_pairs(pairs):
                raw_edits, redv = [(t, o, w) for o, w in pairs], None
            case (str() as _n, str() as old, str() as new) if isinstance(default_target, str):
                raw_edits, redv = [(default_target, old, new)], None
            case (str(), str(), str()) | (str(), str(), str(), str()):
                raise MutationSpecError(
                    f"{where} 是三元组，但文件里没有 `MUTATION_TARGET`")
            case _:
                raise MutationSpecError(
                    f"{where} 形状不对（见 scripts/mutate.py 模块 docstring 的「用法」）：{item!r}")
        name = item[0]
        edits: list[tuple[str, str, str]] = []
        for t, old, new in raw_edits:
            if not old:
                raise MutationSpecError(f"{where} 有一处编辑的原文是空串")
            if old == new:
                raise MutationSpecError(
                    f"{where} 有一处编辑的「原文」与「改成」逐字相同 —— 那是空操作，"
                    "跑了必然绿，别拿它充数")
            edits.append((t, old, new))
        out.append((name, tuple(edits), _as_red(redv, where)))
    return out


def _head_of(name: str) -> str:
    """变异名字里那个**编号**（第一个词），小写。"""
    parts = name.split()
    return parts[0].lower() if parts else ""


def _match_by_name(mutations: list[Mutation], low: str) -> list[Mutation]:
    """按名字选：**编号精确优先**，一条都没精确命中才退回子串。

    🔴 这个优先级不是顺手加的：编号是 `N1` 这种短串，而 `N10`/`N11`…`N29` 的**名字里
    就含 `N1`** ⇒ 只按子串匹配的话 `--only N1` 会一口气捎上十几条，而它只在抬头上说
    「筛掉了几条」—— 你要**点着数**才能发现跑多了。精确优先让「N1 就只是 N1」，
    子串仍然留给「记不住编号、只记得名字里有个词」的场合。
    """
    exact = [m for m in mutations if _head_of(m[0]) == low]
    if exact:
        return exact
    return [m for m in mutations if low in m[0].lower()]


def _select(mutations: list[Mutation], spec: str) -> list[Mutation]:
    """`--only` 的筛选：token 可以是编号（`N19`，取名字的第一个词）、子串、或 1 起的序号。

    🔴 **一个 token 都没匹配上 ⇒ 抛 `MutationSpecError`**。这条不是洁癖：静默筛成空集
    会让本器跑 0 条然后打「✅ 0 条失败」，与「全都红了」在输出上几乎一样 ——
    那正是本仓最怕的那种绿。名字写错（`N91`）必须当场炸，不许当成通过。
    ⚠️ 匹配是**大小写不敏感**的（编号谁记得住是大写小写）。
    """
    toks = [t.strip() for t in spec.split(",") if t.strip()]
    if not toks:
        raise MutationSpecError("--only 给的是空串（要么别给，要么给编号/子串）")
    picked: list[Mutation] = []
    for tok in toks:
        low = tok.lower()
        if tok.isdigit():
            i = int(tok) - 1
            if not 0 <= i < len(mutations):
                raise MutationSpecError(f"--only {tok} 越界（共 {len(mutations)} 条）")
            hit = [mutations[i]]
        else:
            hit = _match_by_name(mutations, low)
        if not hit:
            raise MutationSpecError(
                f"--only {tok!r} 没匹配到任何一条变异（名字/编号看 `--list`）")
        for m in hit:
            if m not in picked:
                picked.append(m)
    return picked


def _skip_note(skipped: int) -> str:
    """`--only` 筛掉了几条 —— **必须打在抬头与结尾**。

    理由就是本仓那条纪律的镜像：一趟筛过的运行**看着像全绿**，而它其实没验那些条目。
    ⛔ 别让这种「局部绿」有机会被读成「全量绿」。
    """
    return f" · ⚠️ --only 筛掉 {skipped} 条（这趟**没验**它们）" if skipped else ""


def _disp(path: pathlib.Path, repo: pathlib.Path) -> str:
    """仓内显相对路径，仓外显绝对路径（`--repo` 指到别处时 `relative_to` 会抛）。"""
    try:
        return str(path.relative_to(repo))
    except ValueError:
        return str(path)


def _judge_file_of(node: str) -> str:
    """从 pytest node 串里取判据文件：`tests/a.py::TestX::test_y` ⇒ `tests/a.py`。"""
    return node.split("::", 1)[0]


def _drop_bytecode(path: pathlib.Path) -> None:
    """删掉该模块的 `__pycache__` 条目（**只删这一个模块**）。

    🔴 **为什么非删不可**（2026-09-28 真踩，反方向都踩到了）：CPython 判一个 `.pyc`
    是否过时，用的是 `(源文件 mtime 的**整秒**, 源文件大小)` —— 而变异串天然**常常同长**
    （`return 1` → `return 2`），「改一下、立刻跑」又往往落在**同一秒**内
    ⇒ 缓存**看起来仍然有效**，那趟读的是**旧字节码**：

      · 跑变异那一趟读到未变异的旧码 ⇒ 报「没红」，把**有效**的变异误判成空用例；
      · 还原之后那一趟读到变异码 ⇒ 还原校验（逐字节）明明过了，复跑却红着报
        `assert 2 == 1` —— 这条正是本器自测里抓出来的。

    ⇒ 每次跑之前把该模块的 pyc 删掉，并整趟带 `PYTHONDONTWRITEBYTECODE=1`（不写新的）。
    删的是 `__pycache__` 里**可再生**的产物，⛔ 一个源文件都不碰。
    """
    cache = path.parent / "__pycache__"
    if not cache.is_dir():
        return
    for stale in cache.glob(f"{path.stem}.*.pyc"):
        stale.unlink(missing_ok=True)


def _pytest(targets: list[str], verbose: bool, repo: pathlib.Path) -> tuple[bool, list[str], str]:
    """跑一次 pytest。返回 `(是否全绿, FAILED/ERROR 行, 一行摘要)`。"""
    argv = [sys.executable, "-m", "pytest", *targets, "-q", "--no-cov"]
    if verbose:
        argv.append("-rf")
    proc = subprocess.run(argv, cwd=repo, capture_output=True, text=True, check=False,
                          # ⚠️ 只**加** PYTHONPATH，⛔ 不整个换掉 env：
                          # 旧脚本写死 `env={"PYTHONPATH": "src", "PATH": …}` ⇒ 把
                          # HOME / 虚拟环境变量全丢了。那是它们各自的隐患，别继承。
                          # 🔴 `PYTHONDONTWRITEBYTECODE` 见 `_drop_bytecode` 的 docstring：
                          # 整趟不写 pyc ⇒ 就不会有「变异那趟写下的 pyc 被还原后那趟读到」。
                          env={**os.environ, "PYTHONPATH": "src", "PYTHONDONTWRITEBYTECODE": "1"})
    text = (proc.stdout + proc.stderr).strip()
    failed = [ln for ln in text.splitlines() if ln.startswith(("FAILED", "ERROR"))]
    tail = failed[0][:110] if failed else (text.splitlines()[-1][:110] if text else "")
    return proc.returncode == 0, failed, tail


def run_judge(test_file: pathlib.Path, verbose: bool, repo: pathlib.Path) -> tuple[bool, str]:
    """跑一次整份判据。返回 `(是否全绿, 一行摘要)`。"""
    green, _failed, tail = _pytest([_disp(test_file, repo)], verbose, repo)
    return green, tail


def _judge(red: tuple[str, ...], default_targets: list[str], verbose: bool,
           repo: pathlib.Path) -> tuple[str, str]:
    """判一条变异。返回 `(结局, 说明)`，结局 ∈ `ok` / `empty` / `wrong` / `broken`。

    🔴 **快慢两条路**（等价，但快的便宜一个量级 —— `test_crawl_runs.py` 整份跑要 ~58s，
    只跑一个 node 是秒级）：

    1. **带 red** ⇒ 先只跑点名的那些 node。**全红** ⇒ 立刻 `ok`：点名的断言确实守着它，
       而它在判据文件里 ⇒ 整份跑也必然红 ⇒ **无需**再跑整份。
    2. 点名的 node 有没红的（或本来就没给 red）⇒ 才退到跑**整份**判据，把
       「到底红了没」与「红的是不是这条」分开 —— 于是三种结局都判得出来。
    """
    targets = list(red) if red else default_targets
    green, failed, detail = _pytest(targets, verbose, repo)
    if red and not green and all(any(n in ln for ln in failed) for n in red):
        return "ok", f"如期红了：{'、'.join(red)}"

    # 慢路径：red 里有点名的 node 没红 ⇒ 跑整份（去重后的）判据，把结局分清楚。
    full = list(dict.fromkeys(_judge_file_of(n) for n in red)) if red else default_targets
    if full != targets:
        green, failed, detail = _pytest(full, verbose, repo)
    if green:
        return "empty", f"**没红**（这条断言是空的）：{detail}"
    # 🔴 第二道闸（对齐 js 侧）：退出码非 0 **且**得有 FAILED 行，否则是**装置/判据自己崩了**，
    # ⛔ 不能记成「红了」—— 崩溃与「变异被抓住」在退出码上长得一样。今天在 js 侧真踩过一次。
    if not failed:
        return "broken", f"退出码非 0 但**一条 FAILED/ERROR 都没有**（像装置或判据自己崩了）：{detail}"
    missed = [n for n in red if not any(n in ln for ln in failed)]
    if missed:
        return "wrong", (f"红了，但**红的不是这条**：{'、'.join(missed)} 没出现在 FAILED 里。"
                         f"实红：{detail}")
    return "ok", (f"如期红了：{'、'.join(red)}" if red else f"红了：{detail}")


#: 结局 ⇒ 打在输出行首的标记 + 是否计入失败。
_VERDICT = {
    "ok": ("✅", False),
    "empty": ("❌", True),
    "wrong": ("🔴", True),
    "broken": ("🔴", True),
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="通用变异跑法（判据自带 MUTATIONS）")
    ap.add_argument("test_file", help="判据测试文件，如 tests/test_mcp_ext_catalog.py")
    ap.add_argument("--list", action="store_true", help="只列变异，不跑")
    ap.add_argument("-v", "--verbose", action="store_true", help="跑 pytest 时带 -rf")
    ap.add_argument("--repo", default=str(_REPO),
                    help="仓根（默认本文件的上上级）。本器**自测**与跑 worktree 时用得上")
    ap.add_argument("--only", default="",
                    help="只跑这几条（逗号分隔：编号 N19 / 名字子串 / 1 起的序号）。"
                         "省时用；一轮全量要几分钟，单条是秒级")
    args = ap.parse_args(argv)

    repo = pathlib.Path(args.repo).resolve()
    test_file = (repo / args.test_file).resolve() if not pathlib.Path(args.test_file).is_absolute() \
        else pathlib.Path(args.test_file).resolve()
    if not test_file.is_file():
        print(f"❌ 判据文件不存在：{test_file}")
        return 1
    try:
        mutations = load_spec(test_file)
        all_mutations = list(mutations)      # ⛔ 筛之前那一份：收尾的还原/复跑要覆盖**全部**判据
        if args.only:
            mutations = _select(mutations, args.only)
    except MutationSpecError as e:
        print(f"❌ {e}")
        return 1
    skipped = len(all_mutations) - len(mutations)

    if args.list:
        total_edits = sum(len(edits) for _n, edits, _r in mutations)
        n_red = sum(1 for _n, _e, red in mutations if red)
        print(f"══ {_disp(test_file, repo)} 的 {len(mutations)} 条变异"
              f"（{total_edits} 处编辑 · {n_red} 条带 red）{_skip_note(skipped)}══")
        for name, edits, red in mutations:
            tgt = " + ".join(t for t, _o, _w in edits)
            print(f"  · {name}   →  {tgt}")
            if red:
                print(f"      应红：{'、'.join(red)}")
        return 0

    # ① 先记下每个被改文件的原文（内存里，不是磁盘副本 —— 磁盘副本正是 /tmp 那条教训）。
    originals: dict[pathlib.Path, str] = {}
    for _name, edits, _red in mutations:
        for target, _old, _new in edits:
            path = repo / target
            if not path.is_file():
                print(f"❌ 变异目标文件不存在：{target}")
                return 1
            originals.setdefault(path, path.read_text(encoding="utf-8"))

    # 收尾复跑要覆盖**所有**被点名的判据文件：带 red 的变异跑的是 node 所属的那一份，
    # 未必是命令行给的那一份（同一个批次的目标可能跨好几份判据）。
    judge_files: list[str] = [args.test_file if not pathlib.Path(args.test_file).is_absolute()
                              else str(test_file)]
    for _name, _edits, red in all_mutations:
        for node in red:
            jf = _judge_file_of(node)
            if jf not in judge_files:
                judge_files.append(jf)

    print(f"══ 变异跑法：{_disp(test_file, repo)} · {len(mutations)} 条{_skip_note(skipped)} ══")
    bad: list[str] = []
    for name, edits, red in mutations:
        # 🔴 唯一性检查是本器存在的**主要理由**（见模块 docstring）。逐处编辑分别做。
        rejected = ""
        for target, old, _new in edits:
            src = originals[repo / target]
            n = src.count(old)
            if n != 1:
                why = "一次都没出现（写了就是空操作）" if n == 0 else f"出现了 {n} 次（改的是哪一处？）"
                rejected = f"{why} —— 锚在 {target} 里"
                break
            # `old == new` 已在 load_spec 拦掉；这里再挡一次「替换后与原文字节相同」。
            if src.replace(old, _new, 1) == src:
                rejected = f"替换后与原文逐字节相同 —— 空操作（锚在 {target}）"
                break
        if rejected:
            print(f"  ❌ {name} —— 原文校验不过：{rejected}")
            bad.append(name)
            continue

        touched = [(repo / t, originals[repo / t]) for t, _o, _w in edits]
        # 🔴 **累加**应用：同一文件的多处编辑要**一处接一处**地改（第二处得看见第一处的结果），
        # ⛔ 不能各写各的 —— 各写各的只有**最后一处**活下来，而唯一性检查照样全过。
        mutated: dict[pathlib.Path, str] = {}
        for target, old, new in edits:
            p = repo / target
            mutated[p] = mutated.get(p, originals[p]).replace(old, new, 1)
        for p, text in mutated.items():
            p.write_text(text, encoding="utf-8")
            _drop_bytecode(p)          # 🔴 否则那趟可能读到旧字节码（见 _drop_bytecode）
        try:
            verdict, detail = _judge(red, [judge_files[0]], args.verbose, repo)
        finally:
            for path, src in touched:
                path.write_text(src, encoding="utf-8")   # 每条**立刻**还原，⛔ 不等收尾
        mark, is_bad = _VERDICT[verdict]
        print(f"  {mark} {name} —— {detail}")
        if is_bad:
            bad.append(name)

    # ② 逐字节校验还原。
    for path, original in originals.items():
        if path.read_text(encoding="utf-8") != original:
            print(f"🔴 还原失败（与原文不等）：{_disp(path, repo)}")
            return 2
        _drop_bytecode(path)           # 🔴 同上：复跑这一趟也不许读到变异那趟的字节码
    print(f"\n✅ {len(originals)} 个被改文件逐字节还原")

    # ③ 还原后复跑全绿 —— 证明这轮没留下任何改动。
    green, _failed, detail = _pytest(judge_files, args.verbose, repo)
    print(f"{'✅' if green else '🔴'} 还原后复跑（{len(judge_files)} 份判据）：{detail}")

    if bad:
        print(f"\n🔴 {len(bad)}/{len(mutations)} 条没达到「必须红」：")
        for name in bad:
            print(f"   · {name}")
    return 0 if (green and not bad) else 1


if __name__ == "__main__":
    sys.exit(main())
