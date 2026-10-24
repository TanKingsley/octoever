"""批 14 · 闭环（回流）—— **归因键补齐**那一格的判据与变异。

设计稿 ⇒ `docs/archive/agent-closed-loop-design.md`（缺口在 §2.2 · 形状在 §4.1 · 装置在 §6）。

**本文件只钉 14a**：上传技能在 `agent_turns.skill_versions` 上的值 =
`<版本号>+<内容摘要前 8 位>`。⛔ 前后对齐（§4.2）与变更记录表（§9 ⑤）在 14b / 14c。

## 为什么这一格值得一套装置

`SKILL.md` 的 `version` 是**上传者手写**的，而装卸那道"同版号内容必须一致"的闸门
**只在装的那一刻**有效：手工改盘、`restore` 换盘、直接改文件都能绕开它。
于是"改了正文忘了升版本"会让两次回放**看起来是同一版**，而提示词已经不同 ——
评估的归因落在错的键上，**环闭不上**。接上摘要之后，这件事在读侧当场分得开。
"""
from __future__ import annotations

import ast
import io
import os
import re
import zipfile
from pathlib import Path

import pytest

from octoever.agent.skills import uploaded

# 🔴 三态那两条（落库往返）复用既有装置，⛔ 不在这里重写一份
from tests.test_agent_conversation_store import _store

MD_SITE = """---
id: site_brief
name: 站点简报
description: 按站点汇总最近公告的写法
version: 1.0.0
---

先列站点，再按站点归并。"""

_DIGEST8 = re.compile(r"^1\.0\.0\+[0-9a-f]{8}$")


@pytest.fixture(autouse=True)
def _isolated_root(monkeypatch, tmp_path):
    """把 `project_root` 重定向到临时目录，并清掉 `scan()` 的模块级缓存。

    🔴 **不重定向就会往真实的 `data/default/skills/` 里写**（线上数据目录，
    且落在 `/admin/backup` 的作用域里）。同 `tests/test_agent_skill_card.py:64`。

    ⚠️ 本批的 `attributed_version` **只认 `skills_root()` 底下的目录**（它有一条
    "别把整个工作目录 rglob 一遍"的护栏）⇒ 这个 fixture 不只是隔离，还是**让摘要
    有得算**的前提：不重定向的话 `skills_root()` 指向仓根，装进去的技能也在仓根，
    用例测的就是别的东西了。
    """
    import octoever.config as _cfg
    monkeypatch.setattr(_cfg.Settings, "project_root", property(lambda self: tmp_path))
    uploaded._scan_cache = None
    yield tmp_path
    uploaded._scan_cache = None


def _zip(items) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in items:
            if isinstance(data, str):
                data = data.encode("utf-8")
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)
    return buf.getvalue()


def _install(skill_id: str = "site_brief", *, body: str = "先列站点，再按站点归并。") -> Path:
    """装一条技能，返回它**落盘的目录**。"""
    md = MD_SITE.replace("site_brief", skill_id).replace("先列站点，再按站点归并。", body)
    uploaded.install(_zip([("SKILL.md", md)]))
    return uploaded.skills_root() / skill_id


def _on_disk(skill_id: str = "site_brief"):
    """从盘上读回那一条（走真解析，⛔ 不用合成对象）。"""
    uploaded._scan_cache = None
    return uploaded.scan().skills[skill_id]


def _synth(root=None, version: str = "1.0.0"):
    """合成一条（测"算不出摘要"那两条分支用；盘上没有它的目录）。"""
    return uploaded.UploadedSkill(
        id="synth", name="合成", description="", version=version,
        drive_mode="prompt", body="", files=(), requires_modules=(),
        root=root,  # type: ignore[arg-type]
    )


# ═══════════════════════════════════════════════════════════
# V1 · 🔴 归因键这一层**不许产出结论**（`eval_report.py` 的模块级契约）
# ═══════════════════════════════════════════════════════════

#: 一旦在**标识符 / 字面量**里出现，就说明这一层开始判"哪边好"了。
#: ⚠️ **不含 `verdict`**：`verdict_of` 判的是**单条**的成功/失败（批 12 的既有契约），
#: 不是"两次跑之间谁赢了" —— 把它列进来会让这条判据在真代码上恒红。
_FORBIDDEN = ("winner", "胜出", "显著", "significan", "p_value", "effect_size",
              "improve", "lift", "改善", "幅度", "delta")


def _identifiers_and_literals(path: Path) -> set[str]:
    """AST 里的**标识符**与**字面量字符串**（⛔ 不含注释、⛔ 不含 docstring）。

    🔴 **必须走 AST**：这份文件的抬头与 `compare` 的 docstring **逐字**写着
    「⛔ 不算 `delta`、"改善"、"胜出"」—— 按文本 grep 会把**守着这条线的那些话**
    当成违规命中（判据恒红，而红的原因是它自己引用的契约）。注释同理（`#` 里的词
    不进 AST）。⚠️ docstring 与"代码里真的写了 `"胜出"`"在 AST 里都是
    `Constant(str)` ⇒ 必须显式排掉前者：函数/类/模块的**第一条** `Expr` 语句。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            first = body[0] if body else None
            if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)):
                docstrings.add(id(first.value))

    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            out.add(node.id)
        elif isinstance(node, ast.Attribute):
            out.add(node.attr)
        elif isinstance(node, ast.arg):
            out.add(node.arg)
        elif isinstance(node, ast.keyword) and node.arg:
            out.add(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(node.name)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) not in docstrings:
                out.add(node.value)
    return out


def test_v1_the_attribution_layer_never_computes_a_conclusion():
    """🔴 `eval_report.py` 里**没有**任何算"胜出方 / 改善幅度 / 显著性"的东西。

    闭环最容易被顺手做坏的一步：既然已经把两次 run 并排了，"哪边好"看起来只是
    一行代码。但那条线是**模块级契约**（`eval_report.py:1-20`）：平台负责
    **可比、可归因、可追溯**，"哪边好"由人判。

    变异：把 `def compare(` 改名叫 `def compare_winner(` ⇒ 红（标识符命中）。
    """
    src = Path(__file__).resolve().parents[1] / "src" / "octoever" / "agent" / "eval_report.py"
    found = _identifiers_and_literals(src)
    hit = sorted(w for w in _FORBIDDEN if any(w in x for x in found))
    assert not hit, (
        f"`eval_report.py` 里出现了结论性标识符/字面量 {hit} —— "
        "这一层的契约是「只并排事实，⛔ 不判哪边好」（设计稿 §5 第一条接缝）")
    # 阳性对照：判据**看得见**这个文件里的东西（⛔ 不是"一个词都没扫到"式的恒绿）
    assert "compare" in found and "verdict_of" in found, (
        "扫描结果里连 `compare` / `verdict_of` 都没有 ⇒ 判据扫错了对象（恒绿）")


# ═══════════════════════════════════════════════════════════
# V2 · 🔴 摘要位**不许退化**（形状恒定）
# ═══════════════════════════════════════════════════════════

def test_v2_the_digest_slot_is_never_skipped():
    """三种输入**都**带后缀位，⛔ 一种都不许回落成裸版本号。

    🔴 为什么"算不出来"也必须占位：裸的 `1.0.0` 在新读数下**有歧义** ——
    它可能是本批之前落的老行（那时还没有摘要这回事），也可能是本批之后
    一次算不出摘要的新行。两种含义挤在一个串里，读侧只能靠猜，而"猜"正是
    归因键最不能有的东西（同 `models/agent.py` 那三态的立意）。

    变异：`root` 判空那一支改成 `return skill.version` ⇒ 第 2 / 3 段红。
    """
    d = _install()
    real = uploaded.attributed_version(_on_disk())
    assert _DIGEST8.match(real), f"盘上装的这条没有带内容摘要：{real!r}"

    none_root = uploaded.attributed_version(_synth(None))
    outside = uploaded.attributed_version(_synth(Path("/tmp")))     # ⛔ 不在 skills_root 底下
    foreign = uploaded.attributed_version(_synth(d.parent.parent))  # ⛔ 真实目录、但不是技能根

    for got, why in ((none_root, "root 为空"), (outside, "/tmp"), (foreign, "仓根上一层")):
        assert got != "1.0.0", f"{why} ⇒ 回落成了**裸版本号**（形状退化，读侧有歧义）"
        assert got == f"1.0.0+{uploaded.DIGEST_UNKNOWN}", f"{why} ⇒ 占位不是 unknown：{got!r}"


def test_v2b_a_content_change_alone_moves_the_attributed_version():
    """🔴 摘要算的是**内容**，⛔ 不是 mtime —— 改正文但把 mtime 抹回去，值也要变。

    这条直接对着那两种指纹的对照表（`uploaded.py` 里 `_fingerprint` 上面那段）：
    `_fingerprint` 算 `(路径, mtime_ns)`，**改内容不改 mtime 就检测不到**，
    而"改了正文忘升版本"正是它瞎掉的那个形态。所以本用例**刻意**把 mtime 原样写回。

    变异：`dir_digest(root)[:8]` 换成 `str(int(root.stat().st_mtime))[:8]` ⇒ 红
    （mtime 被抹平 ⇒ 两次算出来一模一样）。
    """
    d = _install()
    before = uploaded.attributed_version(_on_disk())
    stamp = d.joinpath("SKILL.md").stat()
    atime_ns, mtime_ns = stamp.st_atime_ns, stamp.st_mtime_ns

    d.joinpath("SKILL.md").write_text(
        MD_SITE.replace("先列站点，再按站点归并。", "换个顺序：先归并，再列站点。"),
        encoding="utf-8")
    os.utime(d.joinpath("SKILL.md"), ns=(atime_ns, mtime_ns))   # 🔴 抹平 mtime（本用例的关键动作）

    after = uploaded.attributed_version(_on_disk())
    assert after != before, (
        "改了正文、只把 mtime 写回原样，归因值居然没变 —— "
        "说明它算的不是内容（`_fingerprint` 那个盲区又回来了）")


# ═══════════════════════════════════════════════════════════
# V6 · 🔴 老行（本批之前落的、没有后缀的值）读得出、且**不被改写**
# ═══════════════════════════════════════════════════════════

def test_v6_old_rows_are_read_verbatim_and_never_rewritten():
    """老形状 `{"id": "1.0.0"}` **逐字**落、**逐字**读：⛔ 不抛、⛔ 不补摘要、⛔ 不猜。

    🔴 "不补摘要"和"算不出摘要就占位"（V2）是**两条不同**的纪律：
    V2 管**写**（这次跑的是哪份正文，必须答得出）；本条管**读**（历史行里
    当时**没有**这个信息，那就让它没有 —— 补一个 `+unknown` 上去等于**编**
    一个"我当时知道"的假象，而两种形状正好在同一个串上撞车）。

    ⚠️ 新旧混在同一行也必须各自逐字保留：升级是**逐轮发生**的，
    "这一行一半老一半新"是必然出现的中间态。

    变异：INSERT 改成 `{k: v if "+" in v else v + "+unknown" ...}`（读侧顺手补摘要）⇒ 红。
    """
    s = _store("alice")
    cid = s.create()
    old = {"site_brief": "1.0.0"}                       # 本批之前落的形状
    new = {"site_brief": "1.0.0+0a1b2c3d"}             # 本批之后
    mixed = {"legacy_one": "2.0.0", "fresh_one": "2.0.0+deadbeef"}

    s.append_turn(cid, question="老", answer="答", scenario_ids=["site_brief"], skill_versions=old)
    s.append_turn(cid, question="新", answer="答", scenario_ids=["site_brief"], skill_versions=new)
    s.append_turn(cid, question="混", answer="答",
                  scenario_ids=["fresh_one", "legacy_one"], skill_versions=mixed)
    s.append_turn(cid, question="空", answer="答", scenario_ids=[], skill_versions={})
    s.append_turn(cid, question="未知", answer="答", scenario_ids=None)

    # 🔴 **直查 ORM 行**（⛔ 不用 `s.turns()`）：`_turn_dict` 里**刻意没有**这一列
    # —— REST 载荷只做采集、读面留给评估侧（那三列的注释写着这条纪律）。
    # 拿 `turns()` 写这条用例会直接 `AttributeError`，而不是测到想测的东西。
    from octoever.models.agent import AgentTurn as TurnModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        rows = (session.query(TurnModel)
                .filter(TurnModel.conversation_id == cid)
                .order_by(TurnModel.seq).all())
        got = [r.skill_versions for r in rows]
    finally:
        session.close()
    assert len(got) == 5, f"落库行数不对（{len(got)}）⇒ 下面的按下标取值会读错行"
    assert got[0] == old, f"老行被改写了（读侧补了摘要？）：{got[0]!r}"
    assert got[1] == new
    assert got[2] == mixed, f"新旧混在一行时被统一成了同一种写法：{got[2]!r}"
    # 三态仍然分得开（`{}` = 知道、一条都没挂 / `None` = 不知道）
    assert got[3] == {} and got[4] is None, f"三态塌了：{got[3]!r} / {got[4]!r}"


# ═══════════════════════════════════════════════════════════
# 变异清单（本仓铁律：**没红的用例是空用例**）
# ═══════════════════════════════════════════════════════════
#
#     .venv/bin/python scripts/mutate.py tests/test_agent_closed_loop.py
#
# ⚠️ 锚点必须在目标文件里**恰好出现一次**。
MUTATIONS = [
    # ① "算不出摘要"那一支回落成裸版本号 ⇒ 形状退化（读侧分不出老行与新行）
    # 🆕 摘要后来从 `attributed_version` 里抽成了独立的 `build_id()`（只回摘要、
    # 不回版本号）⇒ 锚跟着换。变异语义不变：**算不出来时回落裸版本号**。
    ("C1 算不出摘要就回落裸版本", "src/octoever/agent/skills/uploaded.py",
     ('    if root is None or not root.is_dir() or skills_root() not in root.parents:\n'
      '        return DIGEST_UNKNOWN'),
     ('    if root is None or not root.is_dir() or skills_root() not in root.parents:\n'
      '        return skill.version')),

    # ② 摘要改用 mtime 算（= 拿 `_fingerprint` 当版本凭据，设计稿点名的"最贵的一个错"）
    # 🆕 同上：`build_id()` 现在**只回摘要本身**（版本号由 `attributed_version` 拼）。
    ("C2 摘要改用 mtime（改内容不改 mtime 就检测不到）",
     "src/octoever/agent/skills/uploaded.py",
     '        return dir_digest(root)[:8]',
     '        return str(int(root.stat().st_mtime))[:8]'),

    # ③ 归因层开始判"哪边好"（`eval_report.py` 的模块级契约）
    ("C3 归因层产出结论", "src/octoever/agent/eval_report.py",
     'def compare(', 'def compare_winner('),

    # ④ 读侧顺手给老行补摘要（把"当时不知道"编成"当时知道"）
    ("C4 读侧给老行补摘要", "src/octoever/agent/conversation_store.py",
     'skill_versions=None if skill_versions is None else dict(skill_versions),',
     ('skill_versions=None if skill_versions is None else '
      '{k: (v if "+" in v else v + "+unknown") for k, v in dict(skill_versions).items()},')),
]
