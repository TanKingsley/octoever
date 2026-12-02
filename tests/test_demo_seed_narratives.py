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

SIMILARITY_SEED = Path(__file__).resolve().parent.parent / "scripts" / "seed_demo_similarity_cases.py"
_sim_spec = importlib.util.spec_from_file_location(
    "_seed_demo_similarity_cases", SIMILARITY_SEED)
sim = importlib.util.module_from_spec(_sim_spec)
_sim_spec.loader.exec_module(sim)

_CASE = {"happen_time": datetime(2026, 3, 5, 22, 10),  # noqa: DTZ001
         "total_loss_money": Decimal("286000"), "police_unit": "西湖区城东派出所",
         "crime_address": "浙江省杭州市西湖区文三路 88 号",
         "district": "西湖区", "street": "文三路",
         "victim_age": 42, "victim_gender": 2,
         "victim_occupation": "公司职员", "is_alone": 0}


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


def test_narrative_is_not_one_repeated_template() -> None:
    """同一类型的案件也必须有多样开头/中段/结尾，⛔ 全库一篇通稿。"""
    texts = [_text(3, cid) for cid in range(1, 201)]
    assert len(set(texts)) >= 50, "同类型 200 起案件的正文重复过多"
    assert len({t[:40] for t in texts}) >= 30, "开头 40 字几乎一样"


def test_narrative_carries_the_type_s_method_words() -> None:
    """每种类型至少命中一个手法词 —— 词表见 `similarity_features.METHOD_TERMS`。"""
    words = {
        1: ("刷单", "垫付"), 2: ("客服", "理赔"), 3: ("荐股", "投资"),
        4: ("安全账户", "通缉令", "视频笔录"), 5: ("解冻费", "保证金"), 6: ("投资", "结婚"),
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


def test_similarity_narratives_are_100_plus() -> None:
    """🔴 <100 字会被主种子 `_backfill_narratives` 整段重写，正/负样本被抹平。"""
    plan = sim.build_plan()
    assert len(plan["cases"]) == 58
    for case in plan["cases"]:
        assert len(case["narrative"]) >= 100, (
            case["case_id"], len(case["narrative"]), case["narrative"])


def test_similarity_narratives_keep_scenario_specific_terms() -> None:
    """正样本与硬负例必须保留各自场景的词，⛔ 被通用叙述同质化。"""
    by_id = {case["case_id"]: case["narrative"] for case in sim.build_plan()["cases"]}
    assert "刷单" in by_id[950100]
    assert "点赞" in by_id[950130]
    assert "屏幕共享" in by_id[950104]
    assert "短信" in by_id[950134]


def test_similarity_seed_range_matches_the_plan_and_is_protected() -> None:
    """backfill 的保护段必须恰好覆盖这批案件；seed 扩批时用例会先红。"""
    ids = [case["case_id"] for case in sim.build_plan()["cases"]]
    assert min(ids) == seed.SIMILARITY_SEED_RANGE[0]
    assert max(ids) == seed.SIMILARITY_SEED_RANGE[1]
    assert all(seed._is_similarity_seed_case(cid) for cid in ids)
    assert not seed._is_similarity_seed_case(min(ids) - 1)
    assert not seed._is_similarity_seed_case(max(ids) + 1)
