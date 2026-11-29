"""演示库警情叙述生成：长度 / 确定性 / 类型关键词。

🔴 为什么值得测：`case_report.report_content` 是串并相似度文本的**第一来源**
（`domain_pack.py` 的 `case_text_sql` COALESCE 顺序），生成器改措辞会连带改标题与
聚类口径；「随机数由案件 id 派生」是幂等回填成立的对外承诺，必须钉住。
"""
from __future__ import annotations

import importlib.util
from datetime import datetime
from decimal import Decimal
from pathlib import Path

SEED = Path(__file__).resolve().parent.parent / "scripts" / "seed_demo_case_db.py"
_spec = importlib.util.spec_from_file_location("_seed_demo_case_db", SEED)
seed = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed)

_CASE = {"happen_time": datetime(2026, 3, 5, 22, 10),  # noqa: DTZ001
         "total_loss_money": Decimal("286000"), "police_unit": "西湖区城东派出所"}


def _text(ctype: int, cid: int = 42, victim: str = "王某") -> str:
    return seed.case_narrative(dict(_CASE, case_type=ctype),
                               case_id=cid, victim=victim)


def test_narrative_is_100_to_300_chars_for_every_type() -> None:
    for ctype in range(1, 11):
        for cid in (1, 42, 500):
            text = _text(ctype, cid)
            assert 100 <= len(text) <= 300, (ctype, cid, len(text))


def test_narrative_is_deterministic_per_case_id() -> None:
    assert _text(3, 77) == _text(3, 77)
    assert _text(3, 77) != _text(3, 78)


def test_narrative_carries_the_type_s_method_words() -> None:
    """每种类型至少命中一个手法词 —— 词表见 `similarity_features.METHOD_TERMS`。"""
    words = {
        1: ("刷单", "垫付"), 2: ("客服", "理赔"), 3: ("荐股", "投资"),
        4: ("安全账户", "通缉令"), 5: ("解冻费", "保证金"), 6: ("投资", "结婚"),
        7: ("私下转账", "解冻"), 8: ("跑分",), 9: ("裸聊", "录屏"),
        10: ("私下转账", "解冻"),
    }
    for ctype, expected in words.items():
        for cid in (1, 42, 500):
            text = _text(ctype, cid)
            assert any(word in text for word in expected), (ctype, cid, text)


def test_missing_time_is_not_invented() -> None:
    assert seed._incident_time(None) == "近日"
    assert seed._incident_time("") == "近日"
