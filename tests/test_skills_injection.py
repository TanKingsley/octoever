"""技能在流水线里的**注入位形**（`api/pipeline.py` Step 1.6）。

本文件要钉三件事，每一件坏了都是**静默**故障：

1. **在 Schema 之后**（后续加，绝不前置）。前置会复现一个本仓已记载的已知故障：
   口语化的业务说明被模型当成列名，幻觉出 `region`/`inflow`
   （见 `pipeline.py` Step 1.5 那段注释里的反面先例）。
2. **在 `db_profile` 的包裹之外**。`# 本次查询相关表结构` 那个框会把当时已有的
   `schema_prompt` 整体框住 —— 在框内注入的技能会被读成**表结构**。
3. **独立失败域**。技能的一次异常不许连累 `semantic_context`
   （两个互不依赖的子系统不能共用一个 `try`）。

## 关于测试手法的坦白说明

`run_pipeline` 是个 600 行的单体函数，跑通它需要 mock 掉 datasource / 向量索引 /
LLM 三层（本仓现有测试**没有一处**真正调用过它）。为三条位形断言搭那套脚手架，
成本远高于收益，且脚手架本身会先于被测代码腐坏。

所以这里的做法是：

- **运行期**测注入缝本身（`attach_to_schema` / `match_skills`）—— 它们是流水线
  真正调用的函数，行为就是上线行为；
- **AST 静态**测流水线里的**相对位置与 try 边界** —— 这两条是「在哪里」的问题，
  静态判定反而是更精确的判据（运行期只能观察到结果，观察不到「在哪个 try 里」）。

🔴 真正的端到端（起服务、真提问、看进度流里出现「技能：命中…」）由**用户重启后人工冒烟**
覆盖，不在本文件里假装覆盖了。
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from octoever.skills.matcher import MatchResult, attach_to_schema, match_skills
from octoever.skills.manifest import Skill, validate_skill

PIPELINE = Path(__file__).resolve().parent.parent / "src/octoever/api/pipeline.py"


def _skill(name="周报格式", instruction="按部门汇总，输出环比。", triggers=("周报",)) -> Skill:
    return validate_skill(Skill(skill_id="sk_test", name=name,
                                instruction=instruction, triggers=triggers))


# ══ 运行期：注入缝本身 ════════════════════════════════════════════════

def test_skills_are_appended_after_a_real_ddl_prompt():
    """🔴 一段**真实的** DDL（不是玩具串）+ 技能块 ⇒ 技能必须在其后。

    变异：`attach_to_schema` 改成前置 ⇒ 红。
    """
    ddl = ("CREATE TABLE orders (id INT, dept VARCHAR(32), amount DECIMAL(10,2));\n"
           "CREATE TABLE depts (id INT, name VARCHAR(32));")
    out = attach_to_schema(ddl, "## 用户技能\n### 周报格式\n按部门汇总。")
    assert out.index("CREATE TABLE orders") < out.index("## 用户技能")
    assert out.index("CREATE TABLE depts") < out.index("## 用户技能")


def test_skills_come_after_doc_context_when_both_present():
    """文档块已在 `schema_prompt` 里时，技能仍要更靠后（不插队到它前面）。

    两者都是「非表结构的口语背景」，且**都靠自带标题自证身份**；
    顺序反了会让技能落回 DDL 与文档之间，属于位置漂移。
    """
    doc = "## 业务文档背景（仅供参考，非表结构定义）\n文档正文"
    schema = "CREATE TABLE orders (id INT);\n\n" + doc
    out = attach_to_schema(schema, "## 用户技能\n### 周报格式\n按部门汇总。")
    assert out.index("CREATE TABLE orders") < out.index("## 业务文档背景")
    assert out.index("## 业务文档背景") < out.index("## 用户技能")


def test_bare_schema_is_unchanged_when_no_skill_matches():
    """没有命中 ⇒ `schema_prompt` **一字不改**（不留下空的标题骨架）。

    变异：`attach_to_schema` 去掉 `if not block` 早退 ⇒ 提示词里多出一个
    只有标题没有内容的 `## 用户技能` ⇒ 红。空标题会让模型以为「有约定但没写」。
    """
    schema = "CREATE TABLE orders (id INT);"
    assert attach_to_schema(schema, "") == schema
    assert attach_to_schema(schema, match_skills("无关问题", "default").prompt) == schema


# ══ 运行期：失败域隔离的机制 ══════════════════════════════════════════

def test_match_skills_never_raises_even_if_storage_explodes(monkeypatch):
    """🔴 技能读配置炸了 ⇒ 返回**空结果**，绝不抛。

    变异：`match_skills` 去掉最外层 try/except ⇒ 本用例红。
    这是「技能只是增强」这条设计前提的**唯一执行点**：
    它一旦抛，一次正常的查询会因为读不到一段可选的提示词而失败。
    """
    import octoever.utils.tenant_skills as ts

    def _boom(*a, **kw):
        raise RuntimeError("模拟读库失败")

    monkeypatch.setattr(ts, "get_skills", _boom)

    result = match_skills("周报", "default")
    assert isinstance(result, MatchResult)
    assert result.prompt == "" and result.matched == [] and result.skipped == []


def test_a_broken_record_does_not_kill_the_good_ones(monkeypatch):
    """一条脏记录只让它自己失效，其余技能照常命中。"""
    import octoever.utils.tenant_skills as ts

    monkeypatch.setattr(ts, "get_skills", lambda tid: {
        "sk_bad": {"name": "", "instruction": "", "triggers": []},        # 形状坏
        "sk_bad2": "根本不是 dict",
        "sk_ok": {"name": "周报格式", "instruction": "按部门汇总。", "triggers": ["周报"]},
    })

    result = match_skills("帮我写周报", "default")
    assert result.names == ["周报格式"]
    assert "按部门汇总。" in result.prompt


# ══ 静态：流水线里的相对位置与 try 边界 ═══════════════════════════════

def _pipeline_fn() -> ast.AST:
    tree = ast.parse(PIPELINE.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "run_pipeline":
            return node
    raise AssertionError("pipeline.py 里找不到 run_pipeline")


def _call_lines(fn: ast.AST, basename: str) -> list[int]:
    """所有 `xxx` 或 `a.b.xxx` 形式的调用所在行号。"""
    out = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if name == basename:
                out.append(node.lineno)
    return sorted(out)


def _try_containing(fn: ast.AST, lineno: int) -> ast.Try | None:
    """找出包住 `lineno` 的那个 `try`（取最内层）。"""
    hits = [n for n in ast.walk(fn)
            if isinstance(n, ast.Try)
            and n.lineno <= lineno <= max(
                getattr(x, "end_lineno", n.lineno) or n.lineno for x in ast.walk(n))]
    return max(hits, key=lambda n: n.lineno) if hits else None


def test_pipeline_injects_skills_after_semantic_and_after_db_profile():
    """🔴 注入点在**语义注入之后、`db_profile` 包裹之后**（schema 组装的末尾）。

    变异：把 Step 1.6 那段挪到 Step 1 里 `semantic_context` 注入的旁边 ⇒ 红。
    两个理由（`pipeline.py` 那段注释里写着完整的）：
    ① 前置口语内容 ⇒ 复现已验证的列名幻觉；
    ② 在 `db_profile` 的框内 ⇒ 技能被读成表结构。
    """
    fn = _pipeline_fn()
    skills_lines = _call_lines(fn, "attach_to_schema")
    assert len(skills_lines) == 1, f"预期恰好一处 attach_to_schema，实得 {skills_lines}"

    semantic_inject = _call_lines(fn, "resolve")            # SemanticResolver.resolve(...)
    assert semantic_inject, "找不到语义解析调用（pipeline 结构变了？）"

    # `# 本次查询相关表结构` 那个 f-string 所在行
    profile_lines = [n.lineno for n in ast.walk(fn)
                     if isinstance(n, ast.Constant) and isinstance(n.value, str)
                     and "本次查询相关表结构" in n.value]
    assert profile_lines, "找不到 db_profile 包裹（pipeline 结构变了？）"

    assert skills_lines[0] > max(semantic_inject), (
        f"技能注入({skills_lines[0]})不在语义解析({semantic_inject})之后")
    assert skills_lines[0] > max(profile_lines), (
        f"技能注入({skills_lines[0]})落在 db_profile 包裹({profile_lines})之内或之前")


def test_skills_result_is_assigned_back_to_schema_prompt():
    """🔴 注入必须**写回 `schema_prompt`**。

    变异：把 `schema_prompt = attach_to_schema(schema_prompt, skill_context)` 写成
    只调用不赋值（或赋给别的局部名）⇒ 红。
    —— 这是「代码跑了、但提示词没变」这类改动最可能的形态，运行期不报错。
    """
    fn = _pipeline_fn()
    line = _call_lines(fn, "attach_to_schema")[0]

    assigns = [
        n for n in ast.walk(fn)
        if isinstance(n, ast.Assign) and n.lineno == line
        and any(isinstance(t, ast.Name) and t.id == "schema_prompt" for t in n.targets)
    ]
    assert assigns, f"第 {line} 行的 attach_to_schema 结果没有写回 schema_prompt"


def test_skills_injection_has_its_own_try_block():
    """🔴 技能注入必须与语义解析**分属两个 `try`**（失败域隔离）。

    变异：把 Step 1.6 那段合并进 Step 0 语义解析的 try ⇒ 这条红。
    合并之后的故障形态很隐蔽：技能侧一次读库异常会让 `semantic_context` 一起丢，
    表现为「术语突然全不认了」，而日志里只有一条技能相关的 warning。
    """
    fn = _pipeline_fn()
    skills_try = _try_containing(fn, _call_lines(fn, "attach_to_schema")[0])
    assert skills_try is not None, "技能注入没有被任何 try 包住（异常会直接炸掉整次查询）"

    resolver_try = _try_containing(fn, _call_lines(fn, "resolve")[0])
    assert resolver_try is not None
    assert skills_try is not resolver_try, "技能与语义解析共用了同一个 try（失败域被耦合）"

    # 技能那个 try 里不该出现 SemanticResolver
    names_in_skills_try = {
        getattr(n.func, "attr", getattr(n.func, "id", ""))
        for n in ast.walk(skills_try) if isinstance(n, ast.Call)
    }
    assert "SemanticResolver" not in names_in_skills_try


def test_skills_match_uses_the_rewritten_question_not_the_raw_one():
    """🔴 匹配用 `effective_question`（改写后的自包含问题），不是 `req.question`。

    变异：改成 `match_skills(req.question, tenant_id)` ⇒ 红。
    追问场景下 `req.question` 可能是「那上周呢」——触发词在**改写后**才出现，
    用原始问题会让技能在追问上系统性漏触发。
    """
    fn = _pipeline_fn()
    line = _call_lines(fn, "match_skills")
    assert line, "pipeline 里找不到 match_skills 调用"

    call = next(n for n in ast.walk(fn)
                if isinstance(n, ast.Call) and n.lineno == line[0]
                and getattr(n.func, "attr", getattr(n.func, "id", "")) == "match_skills")
    first = call.args[0]
    assert isinstance(first, ast.Name) and first.id == "effective_question", (
        f"match_skills 的第一个参数是 {ast.dump(first)}，应当是 effective_question")


def test_hit_is_announced_in_the_progress_stream():
    """🔴 命中必须在**进度流**里说一声。

    变异：删掉 `_think(f"技能：命中「{names}」", ...)` ⇒ 红。
    技能只活在提示词里、答案里看不见 —— 进度流是用户**唯一**的自查手段，
    少了它，误触发时用户只能感觉到「AI 今天答得怪怪的」，查不出原因。
    """
    fn = _pipeline_fn()
    thinks = [n.lineno for n in ast.walk(fn)
              if isinstance(n, ast.Call)
              and getattr(n.func, "id", "") == "_think"
              and n.args and isinstance(n.args[0], ast.JoinedStr)
              and "技能" in "".join(v.value for v in n.args[0].values
                                    if isinstance(v, ast.Constant))]
    assert thinks, "进度流里没有技能命中提示"
    assert min(thinks) > _call_lines(fn, "attach_to_schema")[0] - 5


# ══ 静态：修复路径的已知限制被写下来了（M1）═══════════════════════════

def test_fix_schema_docstring_documents_the_skill_gap():
    """🔴 `_build_fix_schema` 的 docstring 必须写明「修复路径拿不到技能」。

    变异：删掉那段说明 ⇒ 红。
    这不是功能断言，是**防止下一个人误判**：技能看起来是全局生效的，
    实际上修复循环（正常分支只带 DDL）拿不到它 —— `semantic_context` 同款待遇。
    不写下来，下一个 debug 的人会以为「技能根本没生效」而去改错地方。
    """
    tree = ast.parse(PIPELINE.read_text(encoding="utf-8"))
    fn = next((n for n in ast.walk(tree)
               if isinstance(n, ast.FunctionDef) and n.name == "_build_fix_schema"), None)
    assert fn is not None
    doc = ast.get_docstring(fn) or ""
    assert "技能" in doc, "_build_fix_schema 的 docstring 没提技能在修复路径上的缺口"
    assert "修复" in doc
