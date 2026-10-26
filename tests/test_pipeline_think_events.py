"""「思考过程」面板的两个后端事件 —— `prompt` 与 `validation.sql_before/sql_after`。

这两个事件是 2026-10-26 两个提交（`5e0b7042` / `e7a44ab9`）加的，当时**没有判据也没有
变异装置**（提交说明里如实标了「未做」）。本文件补上。

**问题形状**（为什么值得单独守）：

1. `prompt` 事件把「本次真正发给模型的 system / user 全文」下发到面板第 5 组。它靠的是
   `engine.generate_sql(on_prompt=...)` 这个回调 —— 多候选择优时**同一份 prompt 会被
   回调 N 次**（N 个温度各调一次模型），逐次下发会让面板里堆 N 份一模一样的全文。
   ⇒ 有两件事必须同时成立：①回调真的交到了模型（漏传 ⇒ 面板永远空、且**全绿**）；
   ②整次请求**最多发一次**。
2. `sql_before` / `sql_after` 只在**修复真的改动了 SQL** 时才出现。正常路径逐字节不变 ——
   否则前端会把「没修复过」画成「修复过」，而且既有的事件断言会被打破。
   取「修复前」的时机也在最微妙的地方：多候选择优会把 `gen_result` **换成另一条候选**，
   所以必须在**选中之后**取，⛔ 不能沿用进 Step 6 之前那份。

判据（各配必红变异，见文件末 `MUTATIONS`）：
① 多候选各回调一次 ⇒ `prompt` 事件**恰好一条**，且 system/user 与模型给的**逐字节相同**；
② 模型不回调（缓存命中 / 指标优先 / 替身）⇒ **没有** `prompt` 事件（⛔ 不造空串事件）；
③ 正常路径 ⇒ `validation` 事件里**没有** `sql_before` / `sql_after` 这两个键；
④ 真修复 ⇒ 两个键都在，前=**选中候选**的原句、后=修复后的句子。
"""

from __future__ import annotations

import pytest

from tests.test_pipeline_record_flag import TENANT, env  # noqa: F401

SYSTEM_TEXT = "你是 SQL 生成器。\nDDL: CREATE TABLE users(id, name, email);"
USER_TEXT = "订单有多少？\n-- 这是用户问题原文（含换行，用来验证没有被截断/改写）"


class _PromptEngine:
    """真模型的替身：**每次** `generate_sql` 都把拼好的完整 Prompt 回调出去。

    多候选择优会并发调用 N 次 ⇒ 正好用来验证「管线只发一次」。
    """

    mode = "direct"
    model = "prompt-engine"
    sql = "SELECT * FROM users"

    def __init__(self):
        self.calls = 0

    async def generate_sql(self, **kw):
        from octoever.llm.base import GenerationResult
        self.calls += 1
        cb = kw.get("on_prompt")
        if cb is not None:
            cb(SYSTEM_TEXT, USER_TEXT)
        return GenerationResult(sql=self.sql, explanation="", raw_response=self.sql,
                                tokens_used=1, model=self.model)

    async def fix_sql(self, sql, error_message, schema_prompt, on_chunk=None):
        from octoever.llm.base import GenerationResult
        return GenerationResult(sql=sql, tokens_used=1, model=self.model)

    async def explain_sql(self, sql, schema_prompt):  # pragma: no cover - 不触发
        return ""


class _FixEngine(_PromptEngine):
    """首先生成**幻觉字段** SQL，修复时给出正确 SQL ⇒ 覆盖「真修复」路径。"""

    bad = "SELECT nope FROM users"
    good = "SELECT * FROM users"

    async def generate_sql(self, **kw):
        self.sql = self.bad
        return await super().generate_sql(**kw)

    async def fix_sql(self, sql, error_message, schema_prompt, on_chunk=None):
        from octoever.llm.base import GenerationResult
        return GenerationResult(sql=self.good, tokens_used=1, model=self.model)


async def _run(question="列出所有用户"):
    from octoever.api import pipeline as P
    from octoever.api.schemas import NLQueryRequest

    events: list[dict] = []
    data = await P.run_pipeline(
        NLQueryRequest(question=question, execute=False), "rid-think",
        tenant_id=TENANT, username="alice", record=False,
        on_event=events.append)
    return data, events


# ═══════════════════════════════════════════════════════════
# ① ② prompt 事件
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_prompt_event_once_with_full_text(env, monkeypatch):  # noqa: F811
    """判据①②：多候选各回调一次 ⇒ 事件恰好一条，且文本逐字节透传。"""
    from octoever.api import pipeline as P

    eng = _PromptEngine()
    monkeypatch.setattr(P, "get_engine", lambda *a, **k: eng)
    monkeypatch.setattr(P.settings, "sql_gen_candidates", 3)

    _, events = await _run()
    assert eng.calls == 3, f"前提不成立：多候选应有 3 次生成，实际 {eng.calls}"

    pr = [e for e in events if e.get("stage") == "prompt"]
    assert len(pr) == 1, f"整次请求只该发一条 prompt 事件，实际 {len(pr)} 条"
    assert pr[0]["system"] == SYSTEM_TEXT, "system 必须逐字节透传（面板第 5 组要能复现 badcase）"
    assert pr[0]["user"] == USER_TEXT, "user 必须逐字节透传（⛔ 别截断、别改写）"


@pytest.mark.asyncio
async def test_prompt_event_absent_when_engine_silent(env):  # noqa: F811
    """判据②：模型不回调 ⇒ 没有事件（缓存/指标优先路径同形状）。

    `env` 注入的 `MockEngine` 就是不回调的那种替身。这里守的是「管线别自己造一条
    空串事件」—— 前端靠**缺键**显示「本次没有」，空串会被画成「有，但是空的」。
    """
    _, events = await _run()
    assert not [e for e in events if e.get("stage") == "prompt"], \
        "没有任何 Prompt 时不许下发空事件"


# ═══════════════════════════════════════════════════════════
# ③ ④ 修复前后 SQL
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_validation_has_no_sql_before_after_on_normal_path(env):  # noqa: F811
    """判据③：没修复过 ⇒ 两个键都不存在（正常路径事件逐字节不变）。"""
    data, events = await _run()
    assert data["sql"].strip()
    val = [e for e in events if e.get("stage") == "validation"]
    assert val, "正常路径也该有 validation 事件"
    assert "sql_before" not in val[-1], "没被修复过就不许带 sql_before"
    assert "sql_after" not in val[-1], "没被修复过就不许带 sql_after"


@pytest.mark.asyncio
async def test_validation_reports_sql_before_after_when_fixed(env, monkeypatch):  # noqa: F811
    """判据④：真修复 ⇒ 前=**选中候选**的原句，后=修复后的句子。"""
    from octoever.api import pipeline as P

    monkeypatch.setattr(P, "get_engine", lambda *a, **k: _FixEngine())
    monkeypatch.setattr(P.settings, "sql_gen_candidates", 1)

    data, events = await _run()
    assert data["sql"].strip() == _FixEngine.good, "前提：修复后应产出正确 SQL"

    val = [e for e in events if e.get("stage") == "validation"]
    assert val, "该有 validation 事件"
    ev = val[-1]
    assert ev.get("sql_before") == _FixEngine.bad, \
        "sql_before 必须是**修复前**那句（幻觉字段原样保留）"
    assert ev.get("sql_after") == _FixEngine.good, "sql_after 必须是修复后真正执行的 SQL"


# ═══════════════════════════════════════════════════════════
# 变异清单（`scripts/mutate.py` 只跑「判据自带 MUTATIONS」的文件）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("P1 主路径不把 on_prompt 交给模型（面板第 5 组永远空、全绿）",
     "src/octoever/api/pipeline.py",
     "                    on_chunk=_mk_llm_delta_cb(\"generate\", \"5\", i),\n"
     "                    on_prompt=_on_prompt)\n",
     "                    on_chunk=_mk_llm_delta_cb(\"generate\", \"5\", i),\n"
     "                    )\n",
     "tests/test_pipeline_think_events.py::test_prompt_event_once_with_full_text"),

    ("P2 去掉「只发一次」的闸（多候选堆 N 份同样的全文）",
     "src/octoever/api/pipeline.py",
     "        if _prompt_sent[\"done\"]:\n            return\n",
     "        if False:  # 变异：每次都发\n            return\n",
     "tests/test_pipeline_think_events.py::test_prompt_event_once_with_full_text"),

    ("P3 没被替换也当修复过（正常路径凭空多两个键）",
     "src/octoever/api/pipeline.py",
     "    if _sql_before_fix.strip() and _sql_before_fix.strip() != (gen_result.sql or \"\").strip():\n",
     "    if _sql_before_fix.strip():  # 变异：不比较新旧\n",
     "tests/test_pipeline_think_events.py::"
     "test_validation_has_no_sql_before_after_on_normal_path"),

    ("P4 sql_after 写成修复前（面板把「修复前」显示成「修复后」）",
     "src/octoever/api/pipeline.py",
     "        _val_evt[\"sql_after\"] = gen_result.sql\n",
     "        _val_evt[\"sql_after\"] = _sql_before_fix\n",
     "tests/test_pipeline_think_events.py::"
     "test_validation_reports_sql_before_after_when_fixed"),
]
