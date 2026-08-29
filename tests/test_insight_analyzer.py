"""
洞察分析器 —— JSON 输出指令多位置强化测试。

回归背景：默认洞察模板 json_format=True 要求输出 {"cards":[...]} JSON，但模板 system
prompt 内「用 markdown 风格输出 / 末尾加 📌 段落」等散文要求与「必须只输出 JSON」自相矛盾。
强指令跟随模型（deepseek 低温）能扛住矛盾，PA 平台（temperature 被适配器丢弃 + 平台人格）
直接崩向散文。修复：仅 json_format=True 分支把 JSON 指令同时 ①前置到 system（既有）
②追加到 system 末尾 ③前置到用户消息；文本模式 json_format=False 零改动。
"""

import asyncio

from octoever.interpreter.insight_analyzer import InsightAnalyzer
from octoever.interpreter.template_store import InsightTemplate


class _RecordingLLM:
    """记录传入 messages 的假 LLM，返回「带 ```json 围栏 + 数组 body」的洞察。

    模拟 PA 等模型的典型输出：包一层 ```json 围栏、要点列表输出成数组——
    直接 json.loads 会因围栏失败，数组 body 也会让前端 .trim() 抛错。
    """

    def __init__(self):
        self.calls = []

    async def ainvoke(self, messages):
        self.calls.append(messages)
        return type("_R", (), {"content": '```json\n{"cards":[{"title":"t","body":["- a","- b"]}]}\n```'})


def _analyze(an, template_id=None):
    return asyncio.run(an.analyze(
        question="本月各品类销量如何",
        sql="SELECT category, SUM(amount) FROM orders GROUP BY category",
        columns=["category", "amount"],
        rows=[["A", "100"], ["B", "50"]],
        row_count=2,
        template_id=template_id,
    ))


def test_json_format_strengthened_on_system_and_user():
    """默认模板 json_format=True：JSON 指令前置+追加到 system，并前置到用户消息。"""
    an = InsightAnalyzer()
    fake = _RecordingLLM()
    an._llm = fake
    res = _analyze(an)

    assert fake.calls, "应调用 LLM"
    sys_prompt = fake.calls[0][0].content
    usr_prompt = fake.calls[0][1].content

    # ① system 前置（既有行为保留）
    assert sys_prompt.startswith("## 输出格式要求\n必须只输出 JSON 格式")
    # ② system 末尾强化：压过模板散文要求
    assert "## 最终输出格式（最高优先级）" in sys_prompt
    assert "合法 JSON" in sys_prompt
    assert sys_prompt.index("## 最终输出格式") > sys_prompt.index("## 输出格式要求")
    # ③ 用户消息前置（最后一条消息，位置最强）
    assert usr_prompt.startswith("## 输出格式要求\n必须只输出 JSON 格式")
    assert "请直接输出结果" in usr_prompt
    # ④ 输出已归一化：去掉 ```json 围栏 + 数组 body 拼成多行字符串
    import json as _json
    assert res.insight_text.startswith('{"cards"')
    parsed = _json.loads(res.insight_text)
    assert parsed["cards"][0]["body"] == "- a\n- b"


def test_text_mode_unaffected(monkeypatch):
    """json_format=False 模板：system 不带 JSON 指令，用户消息不前置，散文原文案不变。"""
    fake_tpl = InsightTemplate(
        id="txt-mode", name="纯文本",
        insight_system_prompt="你是一位资深分析师，请用中文散文输出洞察。",
        followup_system_prompt="", json_format=False, json_template="",
    )
    from octoever.interpreter.template_store import get_insight_template_store
    monkeypatch.setattr(get_insight_template_store("default"), "get_default", lambda: fake_tpl)

    an = InsightAnalyzer()
    fake = _RecordingLLM()
    an._llm = fake
    _analyze(an)

    sys_prompt = fake.calls[0][0].content
    usr_prompt = fake.calls[0][1].content
    assert "必须只输出 JSON 格式" not in sys_prompt
    assert "最终输出格式" not in sys_prompt
    # 用户消息就是原文案，无 JSON 前置
    assert usr_prompt.startswith("## 用户问题")
    assert "请直接输出结果" not in usr_prompt
