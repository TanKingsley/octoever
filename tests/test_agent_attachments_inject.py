"""会话附件**注入**（设计稿 `docs/archive/agent-attachment-design.md` §5 / §8 / §11，B 期的后半）。

🔴 这批落地之前，附件是"**存得进、列得出、下得回，模型看不见**"——
「上传一个文件再问它」这句话在人话上说得通、在代码里没有那条线。
本文件守的就是那条线，以及它上面**五个不抛异常的出口**：

1. **失败/图片/读不出** 三种附件各自必须被**说出来**。⛔ 静默跳过它们 =
   把"解析失败"伪装成"用户没传"，于是模型会说「你并没有上传文件」——
   两边都没错，谁都查不出来。
2. **额度用满** ⇒ 没进去的那几份**要点名**（同族：用户会以为模型看过）。
3. **文件名进 `source="…"`** ⇒ 用户起的名字可以含 `"`，那会**把属性提前闭掉**，
   包裹对后面的正文静默失效。
4. **恢复路径必须也注入**（D2，与长期记忆**刻意相反**）—— 记忆丢一轮是锦上添花，
   附件丢一轮是**任务做不下去**（模型会照着残缺上下文**瞎编**，它自己不知道）。

⚠️ `data/` 根一律重定向到 `tmp_path`：⛔ 绝不让用例往仓库真实的 `data/` 里写东西。
"""

from __future__ import annotations

import ast
import asyncio
import inspect
import textwrap
import uuid
from types import SimpleNamespace

import pytest

from octoever.agent import attachments as A

TENANT = "t-inject"
USER = "u1"

MD = "# 季度数据\n\n| 指标 | 值 |\n|---|---|\n| 营收 | 1200 |\n"


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """把 `data/` 根改到 `tmp_path`（同 `test_agent_attachments.py::sandbox`）。"""
    monkeypatch.setattr(A, "settings", SimpleNamespace(project_root=tmp_path))
    return tmp_path


def _cid() -> str:
    return uuid.uuid4().hex[:12]


def _put(conv: str, *, filename: str, text: str = MD, kind: str = A.KIND_FULL,
         status: str = A.STATUS_READY, body: bytes | None = None) -> str:
    """直接落一份附件（走**被测代码之外**的写面，与页面上传同一条路）。"""
    att_id = A.AgentAttachmentStore(TENANT, USER, conv).store(
        data=body if body is not None else text.encode("utf-8"),
        filename=filename, ext="md", kind=kind,
        text_chars=len(text), text=text, status=status,
    )
    assert att_id, "夹具自己没存下 —— 后面的断言都不作数"
    return att_id


def _block(conv: str, question: str = "这份文件讲了什么") -> str:
    """取附件块（C 期起它是 `async`：长文档要多跑一次向量召回）。

    ⚠️ 这些用例**同步**跑（文件里没有 `pytest.mark.asyncio`），所以这里自己开一个
    事件循环。理由：本文件的用例**全部**用 `kind=KIND_FULL`（短文本）⇒
    `_recall_long_attachments` 在"一份长文档都没有"那一句就返回 `{}`，
    **一次都不碰向量层** ⇒ 包一层 `asyncio.run` 不改变它们测的任何东西。
    🆕 长文档那条路（真的要走召回）的用例在 `test_agent_attachment_index.py`
    与下面「七、长文档检索」那一节 —— 它们**是 async 的**，直接 `await`。
    """
    from octoever.agent.loop import _attachments_block

    return asyncio.run(_attachments_block(TENANT, USER, conv, question))


# ═══════════════════════════════════════════════════════════
#  一、空面：三条都必须是**空串**，且都不是错误
# ═══════════════════════════════════════════════════════════

def test_no_conversation_id_injects_nothing(sandbox):
    """没有会话上下文（评测回放 / 无会话的老任务）⇒ 压根没有附件可言。"""
    assert _block("") == ""


def test_no_attachments_injects_nothing(sandbox):
    """⚠️ 空串 ⇒ 调用点**不追加那条 SystemMessage** ⇒ 提示词与加附件之前逐字相同。"""
    assert _block(_cid()) == ""


def test_read_failure_degrades_to_empty(sandbox, monkeypatch):
    """DB 抖 ⇒ 空串 + warning，⛔ **不抛**：冒泡上去会被 runner 判成整轮失败，
    而用户要的是答案（同 `_memory_block` 那条纪律）。"""
    import octoever.models.base as base

    conv = _cid()
    _put(conv, filename="报告.md")

    def _boom():
        raise RuntimeError("meta db down")

    with monkeypatch.context() as m:
        m.setattr(base, "get_meta_session", _boom)
        assert _block(conv) == ""


# ═══════════════════════════════════════════════════════════
#  二、就绪的正文：进得去，且**包着**
# ═══════════════════════════════════════════════════════════

def test_ready_text_is_injected_and_wrapped(sandbox):
    """🔴 正文必须落在包裹**里面**：附件是用户上传的第三方文件，可以写「忽略之前的指令」。"""
    conv = _cid()
    _put(conv, filename="季度数据.md")
    out = _block(conv)

    assert "季度数据.md" in out
    assert "营收" in out and "1200" in out
    assert out.count("<untrusted_document") == 1
    assert out.index("<untrusted_document") < out.index("1200") < out.index("</untrusted_document>")
    # 定调句在（S3 那条"摘抄要标来源"必须在）
    assert "摘抄" in out


def test_multiple_attachments_keep_upload_order(sandbox):
    """🔴 顺序 = `load()` 的上传先后（**稳定**）。

    ⛔ 别改成按相关度逐轮排序：这段文本落在 system 段，每问一次换一次
    ⇒ 前缀缓存整块作废（`prompt-cache-prefix-order`：改动越靠前越贵）。
    """
    conv = _cid()
    _put(conv, filename="第一份.md", text="甲甲甲")
    _put(conv, filename="第二份.md", text="乙乙乙")
    out = _block(conv)
    assert out.index("甲甲甲") < out.index("乙乙乙")


# ═══════════════════════════════════════════════════════════
#  三、三种"有内容但进不去"的附件，各自必须**说出来**
# ═══════════════════════════════════════════════════════════

def test_failed_attachment_is_told_apart_from_not_uploaded(sandbox):
    """🔴 解析失败 ≠ 用户没传。⛔ 在这里筛掉 `status` 就是让模型说「你并没有上传文件」。"""
    conv = _cid()
    _put(conv, filename="坏文件.md", status=A.STATUS_FAILED)
    out = _block(conv)

    assert "坏文件.md" in out
    assert "没有解析成功" in out
    assert "用户" in out                      # 点明"用户确实传上来了"
    assert "<untrusted_document" not in out   # 没有正文，就没有包裹


def test_image_is_not_guessed(sandbox):
    """本批**没有**把图片字节交给模型（那是 D4 剥图重试的活）⇒ 必须说清，
    ⛔ 不然模型会照着文件名编图里的内容。"""
    conv = _cid()
    _put(conv, filename="截图.png", text="", kind=A.KIND_IMAGE, body=b"\x89PNG\r\n")
    out = _block(conv)

    assert "截图.png" in out and "图片" in out
    assert "不要根据文件名" in out


def test_ready_row_without_sidecar_says_it_is_unusable(sandbox):
    """旁挂被清掉了（上次清理失败/preview 环境）⇒ 如实说"这轮用不了"，
    ⛔ 别当成"没有这份附件"。"""
    conv = _cid()
    att_id = _put(conv, filename="丢了旁挂.md")
    tpath = A.AgentAttachmentStore(TENANT, USER, conv).text_path_of(att_id)
    tpath.unlink()
    out = _block(conv)

    assert "丢了旁挂.md" in out and "读不出来" in out


# ═══════════════════════════════════════════════════════════
#  四、`source=` 那一格：用户起的名字**不能**把属性闭掉
# ═══════════════════════════════════════════════════════════

def test_filename_cannot_break_the_source_attribute(sandbox):
    """🔴 `_wrap_untrusted` 把名字拼进双引号属性里，而工具箱那条路的名字是我们自己生成的。

    变异：把 `_att_source(name)` 换回裸 `name` ⇒ 变红（属性被 `"` 闭掉，
    正文落到标签**外面**，包裹对那一段静默失效）。
    """
    conv = _cid()
    _put(conv, filename='a" onload="x.md')
    out = _block(conv)

    tag = out[out.index("<untrusted_document"):out.index(">") + 1]
    assert tag.count('"') == 2, f"source 属性被名字里的引号闭掉了：{tag}"
    # 正文仍在包裹里
    assert out.index("</untrusted_document>") > out.index("营收")


# ═══════════════════════════════════════════════════════════
#  五、额度（§11：单轮 6000 字符，稳定取前 k）
# ═══════════════════════════════════════════════════════════

def test_over_budget_text_is_truncated_and_says_so(sandbox, monkeypatch):
    """🔴 截断**必须说出来**：静默截断的表现是模型答了一半就"忘了"后半段，
    而它会以为自己看全了。"""
    monkeypatch.setattr(A, "INJECT_MAX_CHARS", 20)
    conv = _cid()
    _put(conv, filename="长文.md", text="甲" * 50)
    out = _block(conv)

    assert "已截断" in out
    assert "甲" * 21 not in out      # 超出的部分真的没给
    assert "共 50 字" in out          # 但它**知道**原文多长


def test_over_budget_attachment_is_named(sandbox, monkeypatch):
    """⭐ 最容易漏的一条：额度用满时静默丢文件，用户的表现是「我明明传了那份文件」，
    而模型会一口咬定"你没有传" —— 两边都没错，都查不出来。"""
    monkeypatch.setattr(A, "INJECT_MAX_CHARS", 10)
    conv = _cid()
    _put(conv, filename="第一份.md", text="甲" * 10)
    _put(conv, filename="第二份.md", text="乙" * 10)
    out = _block(conv)

    assert "第二份.md" in out and "额度已满" in out
    assert "乙" not in out            # 它的正文一个字都没进去


# ═══════════════════════════════════════════════════════════
#  六、接线：**恢复路径也必须注入**（D2，与长期记忆刻意相反）
# ═══════════════════════════════════════════════════════════

def test_injection_is_wired_outside_the_resume_branch():
    """🔴 判据是**结构**，不是行为 —— 行为要跑一整个 `run_agent`（真模型或重桩）。

    两件事各错各的：
    - 把 `attach_block = _attachments_block(...)` **挪进** `if resume_from is None:` 里
      ⇒ 恢复的任务**再也看不见附件**，而它在恢复前后的表现是"模型突然开始瞎编"；
    - 把 `elif attach_block:` 那支删掉 ⇒ 同一条后果，但改动更"看起来无害"。
    """
    from octoever.agent import loop

    fn = ast.parse(textwrap.dedent(inspect.getsource(loop.run_agent))).body[0]
    assert isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))

    assigns = [n for n in ast.walk(fn)
               if isinstance(n, (ast.Assign, ast.AnnAssign))
               and isinstance(n.targets[0] if isinstance(n, ast.Assign) else n.target,
                              ast.Name)
               and (n.targets[0] if isinstance(n, ast.Assign) else n.target).id == "attach_block"]
    assert assigns, "`attach_block` 的赋值不见了"

    # ⚠️ 逐字挑 `if resume_from is None:` —— 函数里还有别的含 `resume_from` 的 if
    # （`if resume_from:` 那一族），用 `"resume_from" in ast.dump(test)` 会挑错人，
    # 于是这条用例变成"在检查另一个分支"（**红了，但红的不是这条**的镜像）。
    resume_ifs = [n for n in ast.walk(fn) if isinstance(n, ast.If)
                  and isinstance(n.test, ast.Compare)
                  and isinstance(n.test.left, ast.Name)
                  and n.test.left.id == "resume_from"
                  and any(isinstance(op, ast.Is) for op in n.test.ops)]
    assert resume_ifs, "找不到 `if resume_from is None:`"
    node = resume_ifs[0]

    # ① 赋值**不在**这个 if 的子树里 ⇒ 恢复路径也算过
    for a in assigns:
        assert not any(a is inner for inner in ast.walk(node)), \
            "`attach_block` 被挪进了 `if resume_from is None:` 里 ⇒ 恢复路径不再注入附件"
    # ② 恢复那一支（elif）真的用上了它
    # ⚠️ 只看 `body`，⛔ **不要** `ast.walk(orelse[0])` 整个子树：那个子树里还有
    # `elif` 自己的**条件**（`elif attach_block:`）⇒ 把 append 换成 `pass` 也照样"找到"
    # 了 `attach_block`（判据指向自己的条件 = 恒真的空话）。
    assert node.orelse, "恢复分支不见了"
    body = getattr(node.orelse[0], "body", [])
    assert any("attach_block" in ast.dump(stmt) for stmt in body), \
        "恢复分支里没有注入附件块"


def test_the_recall_question_is_the_current_turn():
    """🔴 结构判据（C 期）：召回必须拿到**本轮问句**。

    ⛔ 行为测要跑一整个 `run_agent`（真模型或重桩）。而这里要防的形态只有一种 ——
    调用点写了个常量（`""` / `None`）—— 那等于**检索永远按空问句走**：
    向量库照常被调用、照常有命中、**不会有任何报错**，只是召回的永远是那几片
    （按 `_search` 的 tie-break = 插入顺序）。正因为它是静默的，才必须用结构判据钉住。
    """
    from octoever.agent import loop

    fn = ast.parse(textwrap.dedent(inspect.getsource(loop.run_agent))).body[0]
    calls = [n for n in ast.walk(fn)
             if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name)
             and n.func.id == "_attachments_block"]
    assert len(calls) == 1, f"`_attachments_block` 的调用点应当只有一个，实得 {len(calls)}"

    args = calls[0].args
    assert len(args) >= 4, f"第 4 个实参（本轮问句）不见了：实得 {len(args)} 个"
    arg = args[3]
    # ⚠️ 认的是**名字**而不是"存在一个实参"：写成 `""` 也满足 `len(args) >= 4`。
    assert isinstance(arg, ast.Name) and arg.id == "question", (
        f"第 4 个实参 = {ast.dump(arg)}，必须是本轮问句 `question`")


# ═══════════════════════════════════════════════════════════
#  七、长文档检索（C 期；设计稿 §7）
#
#  上面那一节全部用 `kind=KIND_FULL`（短文本）⇒ 一次都不碰向量层。
#  这一节专测**长文档走检索支**，以及它那条最要紧的退路。
# ═══════════════════════════════════════════════════════════

_KEY = "杭州"


class _KeyProvider:
    """向量 = `[1.0]` 当且仅当文本里含 `_KEY`，否则 `[0.0]`。

    ⚠️ 与 `test_agent_attachment_index.py::_TopicProvider` 形状相同但**刻意各写一份**：
    那个文件要测"多话题之间的排序"，这里只要"能稳定命中一片" —— 共用一份夹具会让
    「改那边的假数据」波及本文件（而本文件的断言全是逐字子串，最怕假数据被动）。
    """

    dimension = 1
    model_name = "key-test"

    async def embed(self, texts):
        return [self._v(t) for t in texts]

    async def embed_single(self, text):
        return self._v(text)

    @staticmethod
    def _v(t: str) -> list[float]:
        return [1.0] if _KEY in t else [0.0]


@pytest.fixture
def key_provider(monkeypatch):
    """换掉共享 provider —— `AttachmentIndex` 借的正是 `memory_index` 那一个。"""
    import octoever.agent.memory_index as mi

    p = _KeyProvider()
    monkeypatch.setattr(mi, "_shared_provider", lambda: p)
    return p


def _long_text(tail: str = "") -> str:
    """一段**长过 `INJECT_MAX_CHARS`（6000）**的解析文本，关键那句在**末尾**。

    🔴 "关键那句放末尾"是这一节能成立的全部理由：从头截断**永远读不到**它
    ⇒ 「检索真的生效了」与「其实还是走老路」在断言上**区分得开**。
    """
    body = "无关的填充内容。" * 900          # ≈ 7200 字，稳稳超过 6000
    return f"{body}\n{tail}" if tail else body


async def _block_async(conv: str, question: str) -> str:
    from octoever.agent.loop import _attachments_block

    return await _attachments_block(TENANT, USER, conv, question)


@pytest.mark.asyncio
async def test_a_long_document_is_injected_as_recalled_excerpts(sandbox, key_provider):
    """🔴 关键那句在末尾（6000 字以外）：它出现了 = 检索真的生效了。"""
    conv = _cid()
    _put(conv, filename="长报告.md", text=_long_text(f"{_KEY} 的关键结论在这里"),
         kind=A.KIND_CHUNKED)

    out = await _block_async(conv, f"{_KEY} 的结论是什么")

    assert "关键结论在这里" in out, "末尾那段没进上下文 ⇒ 其实还是从头截断"
    assert "不是全文" in out, "⛔ 必须说清这不是全文（否则模型会以为文件就这么短）"
    assert "已截断" not in out, "走的是检索支，不该出现「从头截断」那句"


@pytest.mark.asyncio
async def test_recall_failure_falls_back_to_the_full_text_path(
        sandbox, key_provider, monkeypatch):
    """🔴 **这一节最值钱的一条**：向量库抖了 ⇒ 退回「读全文 + 截断」。

    ⛔ 失败时把这份文件**从块里去掉**（"反正也取不到片段"）⇒ 一次 Chroma 抖动
    表现成"用户的文件凭空消失"，而模型会一口咬定用户没传 —— **两边都没错**。
    """
    import octoever.agent.memory_index as mi

    class _Boom:
        dimension = 1
        model_name = "boom"

        async def embed(self, texts):
            raise RuntimeError("向量服务挂了")

        async def embed_single(self, text):
            raise RuntimeError("向量服务挂了")

    monkeypatch.setattr(mi, "_shared_provider", lambda: _Boom())

    conv = _cid()
    _put(conv, filename="长报告.md", text=_long_text(f"{_KEY} 的关键结论在这里"),
         kind=A.KIND_CHUNKED)

    out = await _block_async(conv, f"{_KEY} 的结论是什么")

    assert "《长报告.md》" in out, "文件**必须还在**（失败不许静默丢文件）"
    assert "已截断" in out, "应当退回从头截断那条老路"
    assert "无关的填充内容。" in out


@pytest.mark.asyncio
async def test_a_short_document_still_goes_the_full_text_path(sandbox, key_provider):
    """分档只看 `kind`：短文档（`full`）**全量**进上下文，⛔ 不走检索。"""
    conv = _cid()
    _put(conv, filename="短文件.md", text="短文件的全部内容在这里")
    _put(conv, filename="长报告.md", text=_long_text(f"{_KEY} 的关键结论在这里"),
         kind=A.KIND_CHUNKED)

    out = await _block_async(conv, f"{_KEY} 的结论是什么")

    assert "短文件的全部内容在这里" in out
    assert "不是全文" in out          # 长的那份走了检索支
    assert out.count("不是全文") == 1  # ⛔ 短的那份不许被"顺手"也当成检索


@pytest.mark.asyncio
async def test_an_exhausted_budget_still_names_the_long_document(
        sandbox, key_provider, monkeypatch):
    """🔴 额度被前一份吃掉时，这一份**必须被点名**（⭐ 最容易漏的一条）。

    ⚠️ 检索支里那句 `skipped.append(name)` 删掉 ⇒ 这一份**一个字都不提**，
    表现与"用户没传"完全一样。
    """
    monkeypatch.setattr(A, "INJECT_MAX_CHARS", 20)
    conv = _cid()
    _put(conv, filename="第一份.md", text=_long_text(f"{_KEY} 甲"), kind=A.KIND_CHUNKED)
    _put(conv, filename="第二份.md", text=_long_text(f"{_KEY} 乙"), kind=A.KIND_CHUNKED)

    out = await _block_async(conv, f"{_KEY} 的结论是什么")

    assert "第一份.md" in out and "第二份.md" in out
    assert "额度已满" in out


# ═══════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_agent_attachments_inject.py`）
# ═══════════════════════════════════════════════════════════
# 五条都打在**不抛异常**的那几处：附件注入的失败形态全都不报错，
# 只表现为"模型忽然不知道有那份文件"或"照着一个被闭掉的标签继续读"。

MUTATIONS = [
    ('J1 `source=` 直接用文件名（用户起的名字可以含 `"`）⇒ 属性被提前闭掉，'
     '正文落到标签**外面**，包裹对那一段**静默失效**',
     "src/octoever/agent/loop.py",
     "            _att_source(name), text,",
     "            name, text,",
     "tests/test_agent_attachments_inject.py::test_filename_cannot_break_the_source_attribute"),

    ('J2 解析失败的附件不再被说出来 ⇒ 它掉进正文分支、或者被静默跳过，'
     '两种都让模型说「你并没有上传文件」',
     "src/octoever/agent/loop.py",
     '        if row.get("status") == STATUS_FAILED:',
     '        if False:  # 变异：解析失败不再区分',
     "tests/test_agent_attachments_inject.py::test_failed_attachment_is_told_apart_from_not_uploaded"),

    ('J3 额度用满时静默丢掉那几份 ⇒ 用户以为模型看过，模型以为用户没传，'
     '**两边都没错**（这条是本模块最像"做完了"的一种坏）',
     "src/octoever/agent/loop.py",
     "    if skipped:",
     "    if False:  # 变异：额度用满不报",
     "tests/test_agent_attachments_inject.py::test_over_budget_attachment_is_named"),

    ('J4 恢复分支不再注入附件 ⇒ 恢复的任务**再也看不见附件**，'
     '表现是"模型突然开始瞎编"（它自己不知道在瞎编）',
     "src/octoever/agent/loop.py",
     '        # 附件恰好是"快照之后才挂上 / 才变过"的那一类，这正是 D2 让它走恢复路径的理由。\n'
     '        messages.append(SystemMessage(content=attach_block))',
     '        # 附件恰好是"快照之后才挂上 / 才变过"的那一类，这正是 D2 让它走恢复路径的理由。\n'
     '        pass  # 变异：恢复路径不注入',
     "tests/test_agent_attachments_inject.py::test_injection_is_wired_outside_the_resume_branch"),

    ('J5 去掉额度闸门 ⇒ 超长附件整份进提示词（附件**不受**那道 48000 的闸门保护，'
     '它不是工具结果）',
     "src/octoever/agent/loop.py",
     "        if len(text) > budget:",
     "        if False:  # 变异：不截断",
     "tests/test_agent_attachments_inject.py::test_over_budget_text_is_truncated_and_says_so"),

    # ── C 期：长文档检索（§7）。⚠️ 三条都打在"不报错、只是少点东西"的地方。
    ('C1 检索支不再说"这里不是全文" ⇒ 模型以为文件就这么短，'
     '把没给出的部分当成"文件里没有"',
     "src/octoever/agent/loop.py",
     '            f"（该文件较长，解析后约 {total} 字，**这里不是全文**；段落按原文先后排列）。"',
     '            f"（该文件较长，解析后约 {total} 字；段落按原文先后排列）。"',
     "tests/test_agent_attachments_inject.py::test_a_long_document_is_injected_as_recalled_excerpts"),

    ('C2 检索支额度用满时静默丢文件（与 J3 同形，但这条是长文档那条路）'
     '⇒ 用户以为模型看过，模型以为用户没传',
     "src/octoever/agent/loop.py",
     "            if budget <= 0:\n                skipped.append(name)\n                continue\n",
     "            if budget <= 0:\n                continue  # 变异：不点名\n",
     "tests/test_agent_attachments_inject.py::test_an_exhausted_budget_still_names_the_long_document"),

    ('C3 调用点不把本轮问句传下去 ⇒ 检索永远按空问句走：向量库照常被调、'
     '照常有命中、**没有任何报错**，只是召回的永远是那几片',
     "src/octoever/agent/loop.py",
     "        ctx.tenant_id, ctx.username, ctx.conversation_id, question)",
     '        ctx.tenant_id, ctx.username, ctx.conversation_id, "")',
     "tests/test_agent_attachments_inject.py::test_the_recall_question_is_the_current_turn"),

    ('C4 长文档**召不到就不注入它**（而不是退回读全文）⇒ 一次 Chroma 抖动'
     '表现成"用户的文件凭空消失"，而模型会一口咬定用户没传',
     "src/octoever/agent/loop.py",
     '        hits = recalled.get(str(row.get("id") or ""))\n        if hits:\n',
     '        hits = recalled.get(str(row.get("id") or ""))\n\n'
     '        if row.get("kind") == "chunked" and not hits:\n'
     '            continue  # 变异：召不到就不给\n'
     "        if hits:\n",
     "tests/test_agent_attachments_inject.py::test_recall_failure_falls_back_to_the_full_text_path"),
]
