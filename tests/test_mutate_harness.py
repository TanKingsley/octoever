"""`scripts/mutate.py`（通用变异跑法）自己的用例。

### 为什么装置也要被验证

本仓铁律是「没红的用例是空用例」。一个**只负责判定别人有没有红**的装置，
如果自己从没被验证过，那它给出的「20/20 全红」就是**没有背书的结论** ——
它可能把「原文没找到」静默当成「红了」，也可能把改了一半的文件留在工作区。
⇒ 本文件用**一个临时仓**（真 `src/` + 真 `tests/`，但都在 `tmp_path` 下）喂它。
⛔ **一条都不碰 `_REPO` 里的真文件** —— 全部改动发生在 `tmp_path`。

### 那个临时仓长什么样

    <tmp>/src/fake.py          ← 被改的目标文件
    <tmp>/tests/test_fake.py   ← 判据（自带 MUTATIONS）

⚠️ **两套夹具**，别混：

| 夹具 | `src/fake.py` | 用在 |
|---|---|---|
| `_FAKE_SRC` | 只有一处 `return 1` | 「真变异要红」「恒绿变异要报空」「找不到锚」等 |
| `_FAKE_SRC_DUP` | **两处逐字相同**的 `return 1` | **只**用在「锚不唯一必须拒绝」那一条 |

🔴 两套必须分开。若「锚不唯一」那条也用了 `_FAKE_SRC`（唯一锚），它就会变成一条
**恒真的空用例** —— 因为锚唯一时「改第一处」恰恰是**正确**行为。

### 变异（每条用例的变异写在各自 docstring 里）

本文件自己带 `MUTATIONS`（目标 = `scripts/mutate.py`），所以可以用装置**验证装置自己的用例**：

    .venv/bin/python scripts/mutate.py tests/test_mutate_harness.py

⚠️ 那是一次**嵌套**跑法（装置跑判据、判据里的用例又去跑装置），比平时慢，属正常。

`H1`~`H7` 依次钉：唯一性检查 · 每条的立即还原 · 「绿=空变异」这个判据本身 ·
多编辑的原子性 · 跨文件复合的原子性 · red 未命中要报第三种结局 · red 命中的那条快路。

🆕 `H8`~`H13`（2026-09-28）钉的是 `--only`：筛子真的生效 · 一个都没匹配上必须**报错**
（⛔ 不是跑 0 条然后全绿）· 「筛掉几条」必须自报 · 序号从 1 起 · 子串形式能选中 ·
**编号精确优先**（`--only N1` ⛔ 不许把 `N10` 捎上）。
⚠️ 这一族**故意靠退出码分辨**（见 `_FAKE_TWO_JUDGE`：一条真变异 + 一条恒绿变异）——
只断言「跑了什么」的话，「筛了」与「没筛」在输出上分不开。

🔴 **`H1`/`H2`/`H3` 的锚会随装置自身重构而漂**（2026-09-28 加形状超集时就漂过一次，
当时三条里两条锚「一次都没出现」）。这不是缺陷：锚漂了装置会**当场拒跑**，
⛔ 不会静默降级成「跳过」—— 正是它该有的行为。改完装置记得重跑本文件的 `MUTATIONS`。

⚠️ **red 字段加不到「3 元组 + `MUTATION_TARGET`」那种写法上**：
`(名字, 原文, 改成, red)` 与 `(名字, 目标, 原文, 改成)` **是同一个四元组形状**，
分不开。⇒ 要 red 就得写**显式目标**（多编辑版四元组 `(名字, 目标, [编辑…], red)`，
或五元组 `(名字, 目标, 原文, 改成, red)`）。这是形状设计的**有意取舍**，不是漏做。
"""

from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[1]
_HARNESS = _REPO / "scripts" / "mutate.py"

#: 三元组共用的目标（本文件的变异全部打在装置自己身上）。
MUTATION_TARGET = "scripts/mutate.py"

MUTATIONS = [
    ("H1 去掉唯一性检查（本器存在的**主要理由**）",
     "            n = src.count(old)\n            if n != 1:\n",
     "            if False:\n"),
    ("H2 去掉每条的立即还原（把改了一半的文件留在工作区）",
     "        finally:\n            for path, src in touched:\n                path.write_text(src, encoding=\"utf-8\")",
     "        finally:\n            pass  # 不等收尾"),
    ("H3 把「绿=无效」反过来（空变异会被报成红）",
     "    if green:\n        return \"empty\", f\"**没红**（这条断言是空的）：{detail}\"",
     "    if green:\n        return \"ok\", f\"**没红**（这条断言是空的）：{detail}\""),
    ("H4 多编辑只改第一处（原子性没了）",
     ("        for target, old, new in edits:\n            p = repo / target\n"
      "            mutated[p] = mutated.get(p, originals[p]).replace(old, new, 1)\n"),
     ("        for target, old, new in edits[:1]:\n            p = repo / target\n"
      "            mutated[p] = mutated.get(p, originals[p]).replace(old, new, 1)\n")),
    ("H5 复合多文件只改第一个文件",
     "    return [(t, o, w) for t, ps in compound for o, w in ps]\n",
     "    return [(compound[0][0], o, w) for o, w in compound[0][1]]\n"),
    ("H6 red 没命中也不报第三种结局（降级成 ok）",
     "    missed = [n for n in red if not any(n in ln for ln in failed)]\n    if missed:\n",
     "    missed = []\n    if missed:\n"),
    ("H7 「red 命中」那一步判成错（快的路那次判定失效）",
     ("    if red and not green and all(any(n in ln for ln in failed) for n in red):\n"
      "        return \"ok\", f\"如期红了：{'、'.join(red)}\"\n"),
     ("    if red and not green and all(any(n in ln for ln in failed) for n in red):\n"
      "        return \"wrong\", f\"如期红了：{'、'.join(red)}\"\n")),
    # ── 🆕 `--only`（2026-09-28 加：反复全量跑把用户耗掉四十分钟）──────────────
    ("H8 `--only` 筛了但不生效（选中的没被筛，等于没有这个参数）",
     "            mutations = _select(mutations, args.only)\n",
     "            mutations = mutations\n"),
    ("H9 `--only` 一个都没匹配上时静默跑 0 条（「跑 0 条」看着像「全绿」）",
     ("        if not hit:\n"
      "            raise MutationSpecError(\n"
      "                f\"--only {tok!r} 没匹配到任何一条变异（名字/编号看 `--list`）\")\n"),
     "        if not hit:\n            continue\n"),
    ("H10 不说「筛掉了几条」（一趟筛过的运行看起来与全量一样）",
     '    return f" · ⚠️ --only 筛掉 {skipped} 条（这趟**没验**它们）" if skipped else ""\n',
     '    return ""\n'),
    ("H11 序号差一位（`--only 1` 选中的是第二条）",
     "            i = int(tok) - 1\n",
     "            i = int(tok)\n"),
    ("H12 `--only` 丢掉子串匹配（只剩编号精确匹配）",
     "    return [m for m in mutations if low in m[0].lower()]\n",
     "    return []\n"),
    ("H13 `--only` 丢掉「编号精确优先」（`N1` 把 `N10` 一起捎上）",
     ("    exact = [m for m in mutations if _head_of(m[0]) == low]\n"
      "    if exact:\n        return exact\n"),
     "    pass\n"),
]

# ── 临时仓的两个文件 ──────────────────────────────────────────────
_FAKE_SRC = textwrap.dedent("""\
    def f():
        return 1
    """)

#: 🔴 两处 `return 1` **逐字相同** —— 「锚不唯一」那条用例的全部机关。只给那一条用。
_FAKE_SRC_DUP = textwrap.dedent("""\
    def f():
        return 1


    def g():
        return 1
    """)

_FAKE_JUDGE = textwrap.dedent("""\
    import fake

    MUTATION_TARGET = "src/fake.py"
    MUTATIONS = [("M 把 f 的返回值改掉", "    return 1", "    return 2")]


    def test_f():
        assert fake.f() == 1
    """)

#: 多编辑那条用例的机关：**单改哪一处都不破，两处一起才破**。
#: ⚠️ 两处锚必须**互不干扰** —— 累加应用时，第二处的锚⛔ 不能是第一处**造出来**的文本
#: （那样第二处会去改第一处刚写下的那行，等于把第一处撤销掉，用例就成了假的）。
_FAKE_PAIR_SRC = textwrap.dedent("""\
    def f():
        return 1


    def g():
        return 22
    """)

_FAKE_PAIR_JUDGE = textwrap.dedent("""\
    import fake

    MUTATIONS = [("M 两处一起改才破", "src/fake.py", [("    return 1", "    return 11"),
                                                    ("    return 22", "    return 2")])]


    def test_pair():
        assert not (fake.f() == 11 and fake.g() == 2)
    """)

#: 跨文件复合那条用例的两个目标文件（同一个「一起改才破」的机关）。
_FAKE_A = "def f():\n    return 11\n"
_FAKE_B = "def g():\n    return 22\n"

_FAKE_COMPOUND_JUDGE = textwrap.dedent("""\
    import fake_a
    import fake_b

    MUTATIONS = [("M 两个文件一起改才破",
                  [("src/fake_a.py", [("    return 11", "    return 1")]),
                   ("src/fake_b.py", [("    return 22", "    return 2")])])]


    def test_pair():
        assert not (fake_a.f() == 1 and fake_b.g() == 2)
    """)


#: `--only` 那几条用例的判据：**三条**变异 —— 第一条真把判据打红，第二、三条**恒绿**。
#: 🔴 判别力**全靠**这个搭配：加上筛子 ⇒ 只跑第一条 ⇒ 退 0；筛子没生效（或选多了）⇒
#: 恒绿那条也被跑 ⇒ 整趟退 1。「有没有真的筛、筛了几条」于是落在**退出码**上，不必猜输出。
#:
#: ⚠️ 第三条的**名字里含 `N1`**（编号 `N10`）是**故意的机关**：只按子串匹配会把它一起
#: 捎上 ⇒ 用它钉「编号精确优先」那条（参见 `_match_by_name` 的 docstring）。
#: ⚠️ 它的名字里**不许出现** `恒绿` 两个字 —— 子串那条用例（`--only 恒绿`）要能**只**命中
#: 一条，否则「选中的是不是它」就分不出来了。
_FAKE_TWO_JUDGE = textwrap.dedent("""\
    import fake

    MUTATIONS = [("N1 真变异（该红）", "src/fake.py", "    return 1", "    return 2"),
                 ("N2 恒绿变异", "src/fake.py", "    return 1", "    return 1  # note"),
                 ("N10 干扰项（名字里含 N1 这个编号，本条也不改行为）",
                  "src/fake.py", "    return 1", "    return 1  # 干扰")]


    def test_f():
        assert fake.f() == 1
    """)

#: 上面那两条变异的**编号**（`--only` 的三种 token 形式都拿这两个当靶子）。
_ONLY_ID = "N1"
_ONLY_SUBSTR = "恒绿"          # 只出现在 N2 的名字里 ⇒ 子串形式必须能选中它


def _red_judge(node: str) -> str:
    """带 red 字段的判据（5 元组 —— ⚠️ red 加不到 3 元组上，见本文件顶部的说明）。"""
    return textwrap.dedent(f"""\
        import fake

        MUTATIONS = [("M 点名的用例该红", "src/fake.py", "    return 1", "    return 2",
                      "{node}")]


        def test_f():
            assert fake.f() == 1


        def test_other():
            assert True
        """)


def _build(tmp: Path, *, src: str = _FAKE_SRC, judge: str = _FAKE_JUDGE,
           extra_src: dict[str, str] | None = None) -> Path:
    (tmp / "src").mkdir(parents=True, exist_ok=True)
    (tmp / "tests").mkdir(parents=True, exist_ok=True)
    (tmp / "src" / "fake.py").write_text(src, encoding="utf-8")
    (tmp / "tests" / "test_fake.py").write_text(judge, encoding="utf-8")
    for name, text in (extra_src or {}).items():
        (tmp / "src" / name).write_text(text, encoding="utf-8")
    return tmp


def _run(tmp: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(_HARNESS), "--repo", str(tmp), "tests/test_fake.py", *extra],
        capture_output=True, text=True, cwd=_REPO, check=False)


# ── 用例 ─────────────────────────────────────────────────────────

def test_a_real_mutation_goes_red_and_the_run_succeeds(tmp_path):
    """一条真把判据打红的变异 ⇒ 退 0、输出「红了」、文件逐字节还原。

    变异：本文件 `MUTATIONS` 的 **H3**（把「绿=无效」反过来）⇒ 这条真变异会被报成
    「没红」并计入失败 ⇒ 退 1 ⇒ 本条红。
    """
    tmp = _build(tmp_path)
    proc = _run(tmp)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "红了" in proc.stdout
    assert "逐字节还原" in proc.stdout
    assert (tmp / "src" / "fake.py").read_text(encoding="utf-8") == _FAKE_SRC


def test_a_mutation_that_stays_green_is_reported_as_empty(tmp_path):
    """恒绿的变异 ⇒ 退 1 且报「没红」；**无效的变异也必须还原干净**。

    ⚠️ 这条变异刻意写成 `return 1  # note`（**合法且不改行为**）而不是把那一行删成
    注释 —— 后者是**语法错**，pytest 会 `ERROR` 退出 ⇒ 装置读到非 0 ⇒ 误判成「红了」，
    这条用例就废了。

    变异：本文件 `MUTATIONS` 的 **H3** ⇒ 恒绿变异不再走 ❌ 分支 ⇒ 输出里没有「没红」⇒ 本条红。
    """
    judge = _FAKE_JUDGE.replace('"    return 2"', '"    return 1  # note"')
    tmp = _build(tmp_path, judge=judge)
    proc = _run(tmp)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "没红" in proc.stdout
    assert "逐字节还原" in proc.stdout
    assert (tmp / "src" / "fake.py").read_text(encoding="utf-8") == _FAKE_SRC


def test_non_unique_anchor_is_refused_and_the_file_is_untouched(tmp_path):
    """🔴 本器存在的**主要理由**：锚出现两次 ⇒ 整条拒绝，⛔ 不许「改第一处算数」。

    变异：本文件 `MUTATIONS` 的 **H1**（去掉 `if n != 1`）⇒ 静默改掉第一处
    `return 1` ⇒ 判据红 ⇒ 装置打印 ✅ 并退 0 ⇒ 本条红。

    ⚠️ 判别力**全靠**这一条用 `_FAKE_SRC_DUP`（两处 `return 1` 逐字相同）。
    """
    tmp = _build(tmp_path, src=_FAKE_SRC_DUP)
    proc = _run(tmp)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "出现了 2 次" in proc.stdout
    assert (tmp / "src" / "fake.py").read_text(encoding="utf-8") == _FAKE_SRC_DUP


def test_a_missing_anchor_is_refused(tmp_path):
    """锚一次都没出现 ⇒ 整条拒绝（写了就是空操作，⛔ 不是「跳过」）。

    变异：本文件 `MUTATIONS` 的 **H1** ⇒ 找不到的锚不再被拦 ⇒ 装置拿原文去 replace
    什么也没改 ⇒ 判据绿 ⇒ 退 0（或打印「红了」）⇒ 本条红。
    """
    judge = _FAKE_JUDGE.replace('"    return 1"', '"    return 999"')
    tmp = _build(tmp_path, judge=judge)
    proc = _run(tmp)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "一次都没出现" in proc.stdout
    assert (tmp / "src" / "fake.py").read_text(encoding="utf-8") == _FAKE_SRC


def test_a_judge_without_mutations_is_refused(tmp_path):
    """判据文件里没有 `MUTATIONS` ⇒ 退 1 并明说（⛔ 不是静默当「没有变异要跑」）。

    变异：`load_spec` 里 `if "MUTATIONS" not in body:` 那个 `raise` 改成 `return []`
    ⇒ 装置会往下走到「0 条变异 ⇒ 复跑绿 ⇒ 退 0」⇒ 本条红的。
    """
    tmp = _build(tmp_path, judge="import fake\n")
    proc = _run(tmp)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "MUTATIONS" in proc.stdout


def test_a_missing_target_file_is_refused_before_touching_anything(tmp_path):
    """变异目标文件不存在 ⇒ 退 1，且**一条变异都没跑**。

    变异：把 `① 先记下每个被改文件的原文` 那个循环里 `if not path.is_file(): ... return 1`
    删掉 ⇒ 写文件时抛 `FileNotFoundError` ⇒ 带栈退出（不是 1）⇒ 本条红。
    """
    judge = _FAKE_JUDGE.replace('"src/fake.py"', '"src/nope.py"')
    tmp = _build(tmp_path, judge=judge)
    proc = _run(tmp)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "不存在" in proc.stdout
    assert "红了" not in proc.stdout


def test_list_does_not_run_anything(tmp_path):
    """`--list` 只列不跑：退 0、列出名字、**判据一次都没跑**。

    变异：把 `if args.list:` 分支里的 `return 0` 删掉 ⇒ `--list` 会继续往下跑
    ⇒ 输出里出现「红了」⇒ 本条红。
    """
    tmp = _build(tmp_path)
    proc = _run(tmp, "--list")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "把 f 的返回值改掉" in proc.stdout
    assert "红了" not in proc.stdout
    assert (tmp / "src" / "fake.py").read_text(encoding="utf-8") == _FAKE_SRC


def test_only_runs_just_the_named_one(tmp_path):
    """`--only N1` ⇒ 只跑 N1（真变异）⇒ 退 0，**且明写「筛掉 2 条」**。

    🔴 判别力三处：① 筛子不生效 ⇒ 两条恒绿的也跑 ⇒ 退 1；② 按子串选（含 `N1` 的
    `N10` 也被捎上）⇒ 同样退 1；③ 那句自报不打 ⇒ 一趟筛过的运行**看起来与全量一样**。

    变异：本文件 `MUTATIONS` 的 **H8**（筛了不生效）· **H10**（不自报筛掉几条）·
    **H13**（丢掉「编号精确优先」）⇒ 本条红。
    """
    tmp = _build(tmp_path, judge=_FAKE_TWO_JUDGE)
    proc = _run(tmp, "--only", _ONLY_ID)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "筛掉 2 条" in proc.stdout
    assert (tmp / "src" / "fake.py").read_text(encoding="utf-8") == _FAKE_SRC


def test_only_accepts_a_one_based_index(tmp_path):
    """`--only 1` ⇒ 选中的是**第一条**（真变异）⇒ 退 0。

    变异：本文件 `MUTATIONS` 的 **H11**（`int(tok) - 1` → `int(tok)`，差一位）⇒
    选中的变成恒绿那条 ⇒ 退 1 ⇒ 本条红。
    """
    tmp = _build(tmp_path, judge=_FAKE_TWO_JUDGE)
    proc = _run(tmp, "--only", "1")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "筛掉 2 条" in proc.stdout


def test_only_accepts_a_substring_and_picks_the_right_one(tmp_path):
    """`--only 恒绿` ⇒ 选中**子串**命中的那一条（N2，恒绿）⇒ 退 1 且是「没红」。

    ⚠️ 必须同时断言**不是**「没匹配到」：子串形式失效时两者都退 1，
    ⛔ 只断言退出码的话这条用例在两边的行为下都绿 —— 那才是空用例。

    变异：本文件 `MUTATIONS` 的 **H12**（`_match_by_name` 丢掉子串那一支）⇒ 变成
    「没匹配到」⇒ 本条红。
    """
    tmp = _build(tmp_path, judge=_FAKE_TWO_JUDGE)
    proc = _run(tmp, "--only", _ONLY_SUBSTR)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "没红" in proc.stdout
    assert "没匹配到" not in proc.stdout


def test_only_with_no_match_is_a_hard_error(tmp_path):
    """🔴 一个 token 都没匹配上 ⇒ **退 1 并明说**，⛔ 不是「跑 0 条然后全绿」。

    静默筛成空集会让输出变成「0 条失败 + 逐字节还原 + 复跑绿」—— 与全量全红**长得一样**。

    变异：本文件 `MUTATIONS` 的 **H9**（把 `raise` 换成 `continue`）⇒ 跑 0 条 ⇒ 退 0 ⇒ 本条红。
    """
    tmp = _build(tmp_path, judge=_FAKE_TWO_JUDGE)
    proc = _run(tmp, "--only", "N99-不存在")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "没匹配到" in proc.stdout
    assert "没有红" not in proc.stdout and "红了" not in proc.stdout


def test_multi_edit_mutation_is_atomic(tmp_path):
    """同一文件的多处编辑**原子** —— 少改一处就不算这条变异跑过。

    ⚠️ 判别力**全靠** `_FAKE_PAIR_JUDGE` 写成「单改哪一处都不破、两处一起才破」：
    否则只改第一处照样红，装置报 ✅，本条就永远是绿的。

    变异：本文件 `MUTATIONS` 的 **H4**（`edits` → `edits[:1]`）⇒ 只改第一处 ⇒ 判据绿
    ⇒ 报「没红」⇒ 退 1 ⇒ 本条红。
    """
    tmp = _build(tmp_path, src=_FAKE_PAIR_SRC, judge=_FAKE_PAIR_JUDGE)
    proc = _run(tmp)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "红了" in proc.stdout
    assert (tmp / "src" / "fake.py").read_text(encoding="utf-8") == _FAKE_PAIR_SRC


def test_compound_mutation_edits_every_file(tmp_path):
    """跨文件复合：**每个**文件都要改到，还原也要覆盖每个文件。

    变异：本文件 `MUTATIONS` 的 **H5**（只取 `compound[0]`）⇒ 第二个文件没改 ⇒ 判据绿
    ⇒ 退 1 ⇒ 本条红。
    """
    tmp = _build(tmp_path, judge=_FAKE_COMPOUND_JUDGE,
                 extra_src={"fake_a.py": _FAKE_A, "fake_b.py": _FAKE_B})
    proc = _run(tmp)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "红了" in proc.stdout
    assert (tmp / "src" / "fake_a.py").read_text(encoding="utf-8") == _FAKE_A
    assert (tmp / "src" / "fake_b.py").read_text(encoding="utf-8") == _FAKE_B


def test_a_red_field_that_is_hit_is_reported_ok(tmp_path):
    """red 点名的 node 如期红了 ⇒ ✅ 退 0。

    变异：本文件 `MUTATIONS` 的 **H7**（把快路那次判定从 `ok` 改成 `wrong`）⇒ 命中也被
    记成失败 ⇒ 退 1 ⇒ 本条红。
    """
    tmp = _build(tmp_path, judge=_red_judge("tests/test_fake.py::test_f"))
    proc = _run(tmp)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "如期红了" in proc.stdout


def test_a_red_field_that_is_missed_is_the_third_outcome(tmp_path):
    """🔴 red 点名的 node **没**红、而同一份判据里别的用例红了 ⇒ 第三种结局，⛔ 不许算 ✅。

    这正是 `scripts/mutate.py` 模块 docstring 里「判据一够不着的那一格」：光看「有没有红」，
    这条会被记成有效变异；点了名才看得出来红的不是它。

    变异：本文件 `MUTATIONS` 的 **H6**（`missed` 恒空 ⇒ 降级成 ok）⇒ 退 0 ⇒ 本条红。
    """
    tmp = _build(tmp_path, judge=_red_judge("tests/test_fake.py::test_other"))
    proc = _run(tmp)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "红的不是这条" in proc.stdout
    assert (tmp / "src" / "fake.py").read_text(encoding="utf-8") == _FAKE_SRC


@pytest.mark.parametrize("spec", [
    "MUTATIONS = 'not a list'\n",
    "MUTATIONS = []\n",
    "MUTATIONS = [('name', 'src/fake.py', 'a')]\n",       # 三元组但没有 MUTATION_TARGET
    "MUTATIONS = [('name', 'src/fake.py', '', 'x')]\n",   # 原文空串
    "MUTATIONS = [('name', 'src/fake.py', 'a', 'a')]\n",  # 原文与改成逐字相同（空操作）
    "MUTATIONS = [('name', 'src/fake.py', 'a', 'b', 42)]\n",  # red 不是串也不是串的列表
])
def test_malformed_specs_are_refused(tmp_path, spec):
    """形状不合法 ⇒ 退 1 并说明（⛔ 不是抛栈回溯，也不是静默跳过）。

    变异：把 `load_spec` 里对应那条 `raise MutationSpecError` 改成 `continue`
    ⇒ 该形状不再被拒 ⇒ 本条对应的那个 param 红。
    """
    tmp = _build(tmp_path, judge="import fake\n" + spec)
    proc = _run(tmp)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "❌" in proc.stdout
