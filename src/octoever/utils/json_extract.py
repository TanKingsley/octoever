"""LLM 输出的 JSON 鲁棒提取与规整。

应对模型输出带 ```json 围栏、围栏未闭合、JSON 尾随解释文字，以及数组型卡片 body
（模型常把「要点列表」输出成数组，前端 renderCardBody 对数组调用 .trim() 会抛错）。
json.loads 直接成功即回序列化；失败时若安装了 json_repair 则用其修复，否则保留原文
交给下游降级（insight_to_text / 前端文字模式）。
"""

from __future__ import annotations

import json
import logging
import re

logger = logging.getLogger(__name__)


def extract_json_object(text: str) -> str | None:
    """从 LLM 输出中提取候选 JSON 对象字符串（不保证可解析）。

    - 剥掉 ```json ... ``` 代码围栏（容忍围栏带语言标识或未闭合）
    - 忽略对象前后的杂文本，按平衡花括号截取首个 `{...}` 完整对象
    - 未找到 `{` 视为无 JSON 输出，返回 None
    """
    if not text:
        return None
    text = text.strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.DOTALL)
    candidate = m.group(1).strip() if m else text
    start = candidate.find("{")
    if start < 0:
        return None

    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(candidate)):
        c = candidate[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return candidate[start : i + 1]
    # 花括号未闭合 → 返回 { 到末尾，交给 json_repair / 容错解析
    return candidate[start:]


def _coerce_card_bodies(obj):
    """卡片 body 若是数组（模型把要点列表输出成数组），归一为多行字符串。"""
    cards = obj.get("cards") if isinstance(obj, dict) else None
    if isinstance(cards, list):
        for c in cards:
            if isinstance(c, dict) and isinstance(c.get("body"), list):
                lines = []
                for x in c["body"]:
                    s = str(x).strip()
                    lines.append(s if s.startswith("-") else f"- {s}")
                c["body"] = "\n".join(lines)
    return obj


def normalize_insight_json(insight: str) -> str:
    """将 LLM 原始洞察输出规整为可解析的标准 JSON 字符串。

    - json.loads 直接成功 → 回序列化（去围栏/杂文本/多余空白，卡片数组 body 归一为字符串）
    - 失败且安装了 json_repair → 用其修复后同样规整
    - 否则原样返回，由下游降级处理
    """
    if not insight or not insight.strip():
        return insight
    obj = extract_json_object(insight)
    if obj is None:
        return insight
    try:
        parsed = json.loads(obj)
        _coerce_card_bodies(parsed)
        return json.dumps(parsed, ensure_ascii=False)
    except json.JSONDecodeError:
        try:
            from json_repair import loads as repair_loads
            fixed = repair_loads(obj)
            _coerce_card_bodies(fixed)
            return json.dumps(fixed, ensure_ascii=False)
        except Exception:
            logger.debug("json_repair 不可用或修复失败，保留原始洞察输出")
    return insight
