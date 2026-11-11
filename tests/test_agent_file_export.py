"""导出工具 `file_export`（出方向）—— 档位 / 四句失败话术 / 真写出去再读回来。

设计稿：`docs/archive/agent-attachment-design.md` §9（档位那张表 + "订正"）。

🔴 本文件守的是**三件会静默出错的事**：

1. **档位**：`needs_approval=False` 或 `write_op=""` ⇒ `space_toggleable` 为假
   ⇒ `build_tools` **根本不装配它**，而门户 chip 用同一个函数 ⇒ 界面上连 chip 都
   没有（**全屏零报错**，只是"这个工具就这么没有"）。§9 那条订正就是这么发现的。
2. **失败话术**：本工具**永不抛**。四条失败路径各自必须回一句**模型能照做**的中文，
   而不是让异常冒上去 —— 冒上去的表现是"整个任务终止"，用户看到的是
   「模型调用失败」，与"这次导出没成功"完全不是一回事。
3. **落盘落表**：返回值说 ✅ 而库里没有那一行 = 用户按 ✅ 的话去「文件」里找，
   什么也找不到（而模型会一口咬定"已经生成了"）。

⚠️ `data/` 根一律重定向到 `tmp_path`（同 `test_agent_attachments.py::sandbox`）：
⛔ 绝不让用例往仓库真实的 `data/` 里写东西。
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from octoever.agent import attachments as A

TENANT = "t-export"
USER = "u1"

MD = """# 季度数据报告

本季度整体平稳。

## 数据总览

| 指标 | 本季 |
|---|---|
| 营收 | 1200 |
"""


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """把 `data/` 根改到 `tmp_path`。"""
    monkeypatch.setattr(A, "settings", SimpleNamespace(project_root=tmp_path))
    return tmp_path


@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    """🔴 钉住模块闸门与停用表：不钉的话会去读真租户库，而两条都是 fail-open 的
    ⇒ 用例照样绿，但它走的路与真实环境不是同一条。"""
    import octoever.utils.tenant_features as tf
    import octoever.utils.tenant_mcp_ext as tme
    monkeypatch.setattr(tf, "get_features", lambda _tid: {"agent": True, "nl2sql": False,
                                                          "crawl": False, "extraction": False})
    monkeypatch.setattr(tme, "builtin_tools_off", lambda _tid: frozenset())


def _cid() -> str:
    return uuid.uuid4().hex[:12]


def _ctx(conv: str, **kw):
    from octoever.agent.registry import ToolCtx

    return ToolCtx(tenant_id=TENANT, username=USER, conversation_id=conv, **kw)


def _rows() -> int:
    """直接查表数行 —— ⛔ 不经过被测代码自己的读路径。"""
    from octoever.models.agent_attachment import AgentAttachment
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        return session.query(AgentAttachment).filter(
            AgentAttachment.tenant_id == TENANT).count()
    finally:
        session.close()


def _run(args: dict, conv: str = "") -> str:
    import asyncio

    from octoever.agent.tools import _file_export

    return asyncio.run(_file_export(args, _ctx(conv or _cid())))


# ═══════════════════════════════════════════════════════════
#  一、档位（§9 那张表）
# ═══════════════════════════════════════════════════════════

def test_spec_has_both_keys_of_the_assembly_gate():
    """🔴 四个字段是 §9 那张表**逐字**的取值，⛔ 一个都不能"顺手对齐"成别的。

    ⚠️ `replayable=False` **不是选的**：`tests/test_agent_control.py` 有一条
    性质推导（`write_op == "create"` ⇒ `replayable is False`）会拦下写工具。
    变异：把 `needs_approval` 或 `write_op` 任一去掉 ⇒ `space_toggleable` 变假
    ⇒ 下面那条装配断言变红（这条用例本身还在绿 —— 所以**两条都要有**）。
    """
    from octoever.agent.tools import FILE_EXPORT, TOOL_REGISTRY, space_toggleable

    assert FILE_EXPORT.name == "file_export"
    assert TOOL_REGISTRY["file_export"] is FILE_EXPORT
    assert FILE_EXPORT.readonly is False
    assert FILE_EXPORT.needs_approval is True
    assert FILE_EXPORT.write_op == "create"
    assert FILE_EXPORT.replayable is False
    assert space_toggleable(FILE_EXPORT) is True


def test_tool_is_assembled_in_the_agent_bucket_only():
    """归 `agent` 桶是**结构性**的：它写的是会话附件目录（属于本模块）。

    变异：把 `FILE_EXPORT` 从 `build_tools` 的 `agent` 桶挪进 `nl2sql` 桶 ⇒ 变红
    （"智能调度关掉、问数开着"的空间会拿到一个往没人看的桶里写文件的工具）。
    """
    from octoever.agent.registry import ToolCtx
    from octoever.agent.tools import build_tools

    got = [s.name for s in build_tools(TENANT, ToolCtx(tenant_id=TENANT, username=USER))]
    assert "file_export" in got
    # 🆕 B1a：`report_generate` 追加在它之后（同桶、同"产出用户自己的文件"性质）
    assert got[-2:] == ["file_export", "report_generate"], f"`agent` 桶的顺序变了：{got}"


def test_timeout_registered_under_the_local_work_tier():
    """它不走回环、不查库、不调模型 ⇒ 与 KB 同档（30s），⛔ 不是回环那一档。"""
    from octoever.agent.tools import TOOL_TIMEOUT_SETTING

    assert TOOL_TIMEOUT_SETTING["file_export"] == "agent_tool_kb_timeout"


# ═══════════════════════════════════════════════════════════
#  二、四条失败路径**都不抛**，各回一句模型能照做的话
# ═══════════════════════════════════════════════════════════

def test_empty_content_says_so_and_writes_nothing(sandbox):
    out = _run({"content": "   ", "format": "md"})
    assert "内容" in out and out.startswith("⛔")
    assert _rows() == 0


def test_unknown_format_lists_the_available_ones(sandbox):
    out = _run({"content": MD, "format": "rtf"})
    assert out.startswith("⛔") and "rtf" in out and "docx" in out
    assert _rows() == 0


def test_csv_without_a_table_asks_for_one(sandbox):
    """⚠️ 这条对**模型**最重要：它答错格式时的下一步动作就在这句话里。"""
    out = _run({"content": "只有一段散文。", "format": "csv"})
    assert out.startswith("⛔") and "表格" in out
    assert _rows() == 0


def test_too_long_content_is_refused_before_rendering(sandbox, monkeypatch):
    """🔴 闸门在**排版之前**：超长正文先烧几十秒再顶穿工具超时的话，模型只会看到
    一句笼统的「工具超时」，而它本来完全可以把内容分两次导。

    变异：把 `len(content) > MAX_EXPORT_CHARS` 那句删掉 ⇒ 变红（本用例会真去排版）。
    """
    from octoever.agent import tools as T

    monkeypatch.setattr(T, "MAX_EXPORT_CHARS", 10)
    out = _run({"content": "x" * 11, "format": "md"})
    assert out.startswith("⛔") and "10" in out
    assert _rows() == 0


def test_missing_conversation_context_says_it_was_not_stored(sandbox, monkeypatch):
    """没有会话上下文（评测回放那条路）⇒ **不能**说"文件已经好了"。

    变异：把 `att_id is None` 那一支改成照样回 ✅ ⇒ 变红。
    """
    import asyncio

    from octoever.agent.registry import ToolCtx
    from octoever.agent.tools import _file_export

    out = asyncio.run(_file_export({"content": MD, "format": "md"},
                                   ToolCtx(tenant_id=TENANT, username=USER)))
    assert out.startswith("⛔") and "没能存进本次对话" in out
    assert "✅" not in out                          # ⛔ 别让模型以为文件在
    assert _rows() == 0


def test_storage_failure_is_not_reported_as_success(sandbox, monkeypatch):
    """落库失败（元数据库抖）⇒ 同样不许回 ✅，且**刚写的文件要被回收**。

    ⚠️ 用 `monkeypatch.context()`：那道桩把 `get_meta_session` 打成了抛异常的，
    本用例自己的 `_rows()` 走的是**同一个**函数 —— 不退出 with 的话，
    数行那一步会先炸，于是这条用例测的就不是被测代码了。
    """
    import octoever.models.base as base

    conv = _cid()

    def _boom():
        raise RuntimeError("meta db down")

    with monkeypatch.context() as m:
        m.setattr(base, "get_meta_session", _boom)
        out = _run({"content": MD, "format": "md"}, conv)

    assert out.startswith("⛔") and "没能存进本次对话" in out
    assert _rows() == 0
    # 🔴 磁盘上不留垃圾（`store()` 的 best-effort 回收）
    conv_dir = sandbox / "data" / TENANT / A.SUBDIR / conv
    assert not conv_dir.exists() or list(conv_dir.iterdir()) == []


# ═══════════════════════════════════════════════════════════
#  三、真写出去 —— 返回值说的每一件事都要在盘上/库里成立
# ═══════════════════════════════════════════════════════════

def test_txt_export_lands_on_disk_and_in_the_table(sandbox):
    conv = _cid()
    out = _run({"content": MD, "format": "txt", "title": "季度数据报告"}, conv)
    assert out.startswith("✅") and "季度数据报告.txt" in out

    rows = A.AgentAttachmentStore(TENANT, USER, conv).load()
    assert len(rows) == 1
    row = rows[0]
    assert row["filename"] == "季度数据报告.txt"
    assert row["ext"] == "txt"
    assert row["status"] == "ready"
    assert row["text_chars"] == len(MD.strip()) or row["text_chars"] == len(MD)
    # 盘上真的有那个文件，且字节数 == 返回值里说的那个数
    path = A.AgentAttachmentStore(TENANT, USER, conv).path_of(row["id"], "txt")
    assert path is not None and path.exists()
    assert len(str(path.read_bytes(), "utf-8")) == len(MD)
    assert f"{len(path.read_bytes())} 字节" in out


def test_sidecar_holds_the_source_text_not_a_reparse(sandbox):
    """🔴 旁挂（`{id}.parsed.txt`）里是**模型写的原文**，不是把产物再解析一遍。

    变异：把 `text=content` 改成 `text=_parse_content(...)`（或干脆不传）⇒ 变红。
    理由：源文本是**无损**的（PDF 的文字层会重排、pptx 会丢版式），而且下一轮
    "就着刚导出的文件再问"不必跑一次解析。
    """
    conv = _cid()
    import asyncio

    from octoever.agent.tools import _file_export

    asyncio.run(_file_export({"content": MD, "format": "docx", "title": "报告"},
                             _ctx(conv)))
    store = A.AgentAttachmentStore(TENANT, USER, conv)
    row = store.load()[0]
    tpath = store.text_path_of(row["id"])
    assert tpath is not None and tpath.exists()
    assert tpath.read_text(encoding="utf-8") == MD


CHART_SPEC = '{"type":"bar","x":"month","series":["cases"]}'

CHART_DATA = {
    "columns": ["month", "cases"],
    "rows": [{"month": "2026-06", "cases": 120}, {"month": "2026-07", "cases": 150}],
    "row_count": 2,
}


def test_export_draws_charts_after_the_approval_snapshot_round_trip(sandbox, monkeypatch):
    """🔴🔴 审批 → 快照 → 恢复之后，`file_export` 仍拿得到数据画图。

    `file_export` 是 `needs_approval=True` ⇒ **每一次导出都先暂停**，恢复时 ctx 由
    `loop.ctx_from_snapshot` 重建。2026-11-05 用户实测：两次导出（第二次是"先查再导"）
    都没画出一张图，界面提示「先查询再画图」—— 根因就是快照剔掉了 `last_query`。

    这条走**真实的那条路**：查一次 → 落快照 → 重建 ctx → 调工具，断言交给渲染层的
    dataset 不是空的。⛔ 别简化成"直接往 ctx 塞 last_query"：那样测不到快照那一跳，
    而这正是本次事故的那一跳。
    """
    import asyncio

    from octoever.agent.loop import _snapshot_payload, ctx_from_snapshot
    from octoever.agent.registry import ToolCtx
    from octoever.agent.tools import _file_export, _remember_query
    from octoever.utils import chart_render

    ctx = _ctx(_cid())
    _remember_query(ctx, {"executed": True, **CHART_DATA}, "6 月立案数")
    snap = _snapshot_payload([], [], [], 1, "6 月立案数", ctx)
    restored = ctx_from_snapshot(
        snap, ToolCtx(tenant_id=TENANT, username=USER,
                      conversation_id=ctx.conversation_id))
    assert restored.last_query.get("rows"), (
        "恢复出来的 ctx 没有查询结果 —— 导出只可能把图留在源码里")

    seen: dict = {}

    async def _fake_render_all(content, dataset):
        seen["dataset"] = dataset
        return {}, []

    # `_file_export` 在**调用时**才 import ⇒ patch 模块属性即可
    monkeypatch.setattr(chart_render, "render_all", _fake_render_all)

    out = asyncio.run(_file_export(
        {"content": "## 结论\n\n```chart\n" + CHART_SPEC + "\n```\n",
         "format": "docx", "title": "月报"}, restored))

    assert seen.get("dataset", {}).get("rows") == CHART_DATA["rows"], (
        f"渲染层拿到的是 {seen.get('dataset')!r} —— 数据没跟着恢复走")
    assert "没有画出来" not in out, f"渲染被报成失败：{out}"
    assert "✅ 已生成文件" in out, out


def test_office_formats_ask_for_four_times_the_raster(sandbox, monkeypatch):
    """🔴 docx / pptx 的图会被**拉到纸面宽摆**（6 英寸 / 11.89 英寸），像素不跟着变
    ⇒ 倍率就是 dpi 的分母。2026-11-11 实测 2 倍图：docx 100 dpi、pptx 50 dpi。

    判据是**调用参数**（"谁传了 4 倍"），不是图好不好看 —— 观感那条只能人眼看。
    ⚠️ pdf / html 走 SVG，倍率只影响 `<img>` 的内联尺寸，保持 2 倍不动。
    """
    import asyncio

    from octoever.agent.tools import _file_export
    from octoever.utils import mermaid_render

    seen: list[dict] = []

    async def _fake_render_all(content, **kw):
        seen.append(kw)
        return {}

    # `_file_export` 在**调用时**才 import ⇒ patch 模块属性即可
    monkeypatch.setattr(mermaid_render, "render_all", _fake_render_all)

    md = "```mermaid\nflowchart LR\n  A-->B\n```\n"
    for fmt, want_scale, want_vector in (("docx", 4, False), ("pptx", 4, False),
                                         ("pdf", 2, True), ("html", 2, True)):
        seen.clear()
        asyncio.run(_file_export({"content": md, "format": fmt, "title": "图"},
                                 _ctx(_cid())))
        assert seen, f"{fmt} 根本没走到 Mermaid 渲染 —— 这条用例就没测到东西"
        assert seen[0]["scale"] == want_scale, (fmt, seen[0])
        assert seen[0]["vector"] is want_vector, (fmt, seen[0])


def test_exported_docx_parses_back_with_content(sandbox):
    """导出 → 解析 的回路（附件能力的第二半）。⚠️ 需要 docs extras，CI 里是 skip。"""
    pytest.importorskip("docx")

    import asyncio

    from octoever.agent.tools import _file_export
    from octoever.utils.doc_parser import _parse_content

    conv = _cid()
    asyncio.run(_file_export({"content": MD, "format": "docx", "title": "季度数据报告"},
                             _ctx(conv)))
    store = A.AgentAttachmentStore(TENANT, USER, conv)
    row = store.load()[0]
    raw = store.path_of(row["id"], "docx").read_bytes()
    text = _parse_content("季度数据报告.docx", raw)
    assert "季度数据报告" in text and "营收" in text


def test_exported_file_can_be_uploaded_back(sandbox):
    """导出 → **再上传**（同一套 `classify`）—— 这条回路闭合了才算真的通用导出。"""
    pytest.importorskip("pptx")

    import asyncio

    from octoever.agent.tools import _file_export

    conv = _cid()
    asyncio.run(_file_export({"content": MD, "format": "pptx", "title": "季度数据报告"},
                             _ctx(conv)))
    store = A.AgentAttachmentStore(TENANT, USER, conv)
    row = store.load()[0]
    raw = store.path_of(row["id"], "pptx").read_bytes()

    verdict = A.classify("季度数据报告.pptx", raw)
    assert verdict["status"] == "ready" and "营收" in verdict["text"]


def test_filename_comes_from_title_and_falls_back(sandbox):
    conv = _cid()
    _run({"content": MD, "format": "md", "title": "a/b:c"}, conv)
    assert A.AgentAttachmentStore(TENANT, USER, conv).load()[0]["filename"] == "a_b_c.md"

    conv2 = _cid()
    _run({"content": MD, "format": "md"}, conv2)
    assert A.AgentAttachmentStore(TENANT, USER, conv2).load()[0]["filename"] == "导出文件.md"


def test_disk_name_is_the_id_not_the_filename(sandbox):
    """🔴 磁盘名恒为 `{id}.{ext}` —— 用户给的名字**绝不参与路径**（§5）。

    变异：把 `ext=fmt` 改成 `ext=filename`（或让 `store` 用 filename 拼盘名）⇒ 变红。
    """
    conv = _cid()
    _run({"content": MD, "format": "md", "title": "../../etc/passwd"}, conv)
    store = A.AgentAttachmentStore(TENANT, USER, conv)
    row = store.load()[0]
    path = store.path_of(row["id"], "md")
    assert path is not None
    assert path.parent == sandbox / "data" / TENANT / A.SUBDIR / conv
    assert path.name == f"{row['id']}.md"


# ═══════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_agent_file_export.py`）
# ═══════════════════════════════════════════════════════════
# 🔴 六条全部带 red：**红了还得是这条**。本工具最危险的失败形态是"静默"——
# 少一个旗标就整个工具不存在、少一道闸门就烧掉一次工具超时 —— 两种都不抛异常，
# 只靠"跑绿了没有"根本看不出来。
#
# ⚠️ 一律用 5 元组（目标文件写在条目里）：4 元组**装不下 red**，
# 装置只认「5 元组的第 5 格」和「③④ 末尾那一格」（`scripts/mutate.py:200-220`）。

MUTATIONS = [
    ('F1 少一把钥匙（`needs_approval` 去掉）⇒ `space_toggleable` 假 ⇒ '
     '**任何空间都装配不上**，门户 chip 也一起消失（全屏零报错）',
     "src/octoever/agent/tools.py",
     '    # 且门户 chip 用同一个函数 ⇒ 界面上也**看不见**这个工具，全屏零报错。\n'
     '    needs_approval=True,\n',
     '    # 且门户 chip 用同一个函数 ⇒ 界面上也**看不见**这个工具，全屏零报错。\n'
     '    needs_approval=False,\n',
     "tests/test_agent_file_export.py::test_spec_has_both_keys_of_the_assembly_gate"),

    ('F2 忘了并进桶（`build_tools` 的 agent 分支不再带它）⇒ 工具注册了、'
     '模型永远看不见 —— 这类"加了却用不上"在本仓出现过两次',
     "src/octoever/agent/tools.py",
     '        specs += [NOTIFICATIONS_LIST, LOAD_SKILL, READ_SKILL_FILE, FILE_EXPORT]',
     '        specs += [NOTIFICATIONS_LIST, LOAD_SKILL, READ_SKILL_FILE]',
     "tests/test_agent_file_export.py::test_tool_is_assembled_in_the_agent_bucket_only"),

    ('F3 砍掉超长闸门 ⇒ 20 万字的正文先排版几十秒、再顶穿 30s 工具超时，'
     '模型只看到一句笼统的「工具超时」（它本来可以分两次导）',
     "src/octoever/agent/tools.py",
     '    if len(content) > MAX_EXPORT_CHARS:',
     '    if False:',
     "tests/test_agent_file_export.py::test_too_long_content_is_refused_before_rendering"),

    ('F4 旁挂改成不落原文 ⇒ 下一轮"就着刚导出的文件再问"要么跑一次有损解析、'
     '要么什么都问不到（而本轮的文件本身是好的，没人会发现）',
     "src/octoever/agent/tools.py",
     '        text_chars=len(content),\n        text=content,\n    )',
     '        text_chars=len(content),\n    )',
     "tests/test_agent_file_export.py::test_sidecar_holds_the_source_text_not_a_reparse"),

    ('F5 没入库也照样回「✅ 已生成」⇒ 模型一口咬定文件已经好了，'
     '用户去「文件」里找一个不存在的文件（`store()` 已经 fail-closed，这里再放行就白瞎了）',
     "src/octoever/agent/tools.py",
     '    if att_id is None:',
     '    if False:  # 变异：没入库也照样报成功',
     "tests/test_agent_file_export.py::test_missing_conversation_context_says_it_was_not_stored"),

    ('F6 换一档超时（挪到回环那档）⇒ 这条不是"数值好不好"，是**它到底属不属于那一类**：'
     '本工具不走回环、不查库、不调模型，与 KB 同档',
     "src/octoever/agent/tools.py",
     '    "file_export": "agent_tool_kb_timeout",',
     '    "file_export": "agent_tool_loopback_timeout",',
     "tests/test_agent_file_export.py::test_timeout_registered_under_the_local_work_tier"),

    ('F7 渲染不拿真实结果（`ctx.last_query` 换成空 dict）⇒ 审批恢复后图表永远画不出来：'
     '2026-11-05 用户实测两次导出都只剩源码，界面却只提示「先查询再画图」',
     "src/octoever/agent/tools.py",
     '            chart_images, chart_failures = await render_charts(content, ctx.last_query)',
     '            chart_images, chart_failures = await render_charts(content, {})',
     "tests/test_agent_file_export.py::test_export_draws_charts_after_the_approval_snapshot_round_trip"),
]
