"""S2 四维相似度：边界、权重、硬门、包权重。纯函数，不连库。"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from octoever.entity_graph import domain_pack
from octoever.entity_graph.similarity import (
    eligible,
    method_score,
    normalize_weights,
    pair_score,
    space_score,
    text_score,
    time_score,
    weights_from_pack,
)
from octoever.entity_graph.similarity_features import (
    amount_bucket,
    district_of,
    extract_features,
    method_tokens,
    street_of,
    time_bucket,
)


def _case(**kw):
    base = {
        "case_id": 1, "case_type": 1, "district": "西湖区", "city": "杭州市",
        "street": "文一西路", "happen_time": datetime(2026, 3, 1, 22, 0),  # noqa: DTZ001
        "amount": 28000, "method_tokens": ("刷单", "垫付"),
        "text": "刷单垫付",
    }
    base.update(kw)
    return base


def test_weights_are_validated_and_normalized() -> None:
    w = normalize_weights({"time": 1, "space": 1, "method": 1, "text": 1})
    assert w == {"time": 0.25, "space": 0.25, "method": 0.25, "text": 0.25}
    with pytest.raises(ValueError):
        normalize_weights({"time": 1})
    with pytest.raises(ValueError):
        normalize_weights({"time": 1, "space": 1, "method": 1, "text": 1, "x": 1})
    with pytest.raises(ValueError):
        normalize_weights({"time": -1, "space": 1, "method": 1, "text": 1})
    with pytest.raises(ValueError):
        normalize_weights({"time": 0, "space": 0, "method": 0, "text": 0})


def test_time_score_hits_one_and_decays() -> None:
    a = _case()
    assert time_score(a, _case()) == 1.0
    near = _case(happen_time=a["happen_time"] + timedelta(days=2))
    far = _case(happen_time=a["happen_time"] + timedelta(days=30))
    assert 0 < time_score(a, far) < time_score(a, near) < 1
    assert time_score(a, _case(happen_time=None)) == 0.0


def test_space_score_district_city_empty() -> None:
    a = _case()
    assert space_score(a, _case()) == 1.0
    assert space_score(a, _case(district="上城区")) == 0.5
    assert space_score(a, _case(district="上城区", city="")) == 0.0
    assert space_score(a, _case(district="", city="")) == 0.0


def test_method_score_jaccard_and_empty_cases() -> None:
    assert method_score(_case(), _case()) == 1.0
    assert method_score(_case(), _case(method_tokens=("客服",))) == 0.0
    assert method_score(_case(method_tokens=()), _case(method_tokens=())) == 0.5
    assert method_score(_case(method_tokens=()), _case()) == 0.0


def test_text_score_embedding_and_explicit_bigram_fallback() -> None:
    a = _case(text_vector=[1.0, 0.0])
    assert text_score(a, _case(text_vector=[1.0, 0.0])) == (1.0, "embedding")
    assert text_score(a, _case(text_vector=[0.0, 1.0])) == (0.0, "embedding")
    score, mode = text_score(_case(), _case())
    assert mode == "bigram"
    assert 0.0 <= score <= 1.0


def test_pair_score_is_bounded_and_contributions_sum() -> None:
    a = _case(text_vector=[1.0, 1.0])
    b = _case(case_id=2, text_vector=[1.0, 1.0],
              happen_time=a["happen_time"] + timedelta(days=1))
    out = pair_score(a, b)
    assert 0.0 <= out["score"] <= 1.0
    assert abs(sum(out["contribution"].values()) - out["score"]) < 1e-9
    assert set(out["dims"]) == {"time", "space", "method", "text"}
    assert out["same_street"] is True
    assert out["shared_terms"] == ["刷单", "垫付"]
    assert out["text_mode"] == "embedding"


def test_eligible_hard_gate() -> None:
    a = _case()
    assert eligible(a, _case(case_id=2)) is True
    assert eligible(a, _case(case_id=2, case_type=2)) is False
    assert eligible(a, _case(case_id=2, district="上城区")) is False
    assert eligible(a, _case(case_id=2,
                             happen_time=a["happen_time"] + timedelta(days=181))) is False
    assert eligible(a, _case(case_id=2, happen_time=None)) is False
    assert eligible(a, _case(case_id=1)) is False


def test_weights_come_from_domain_pack() -> None:
    pack = domain_pack.get_pack("public-security")
    spec = pack.similarity
    # 🔴 权重必须按 **spec 声明的维度**校验（v2 起五键）：默认四维会直接报「多」。
    assert weights_from_pack(pack) == normalize_weights(
        spec.weights, dimensions=spec.dimensions)
    custom = domain_pack.DomainPack(
        pack_id="custom", label="自定义", version="0",
        nodes=domain_pack.DEFAULT_PACK.nodes,
        edges=domain_pack.DEFAULT_PACK.edges,
        similarity=domain_pack.SimilaritySpec(
            weights={"time": 1, "space": 0, "method": 0, "text": 0}),
    )
    assert weights_from_pack(custom) == {"time": 1.0, "space": 0.0,
                                         "method": 0.0, "text": 0.0}


def test_feature_extraction_parses_address_time_amount_terms() -> None:
    row = {
        "case_id": "950100", "case_type": 1,
        "crime_address": "浙江省杭州市西湖区文一西路12号",
        "happen_time": "2026-03-02 22:10:00",
        "total_loss_money": 28000,
        "report_content": "刷单任务APP垫付后提现失败",
    }
    f = extract_features(row)
    assert f["case_id"] == 950100
    assert f["district"] == "西湖区"
    assert f["street"] == "文一西路"
    assert f["city"] == "杭州市"
    assert f["time_bucket"] == "深夜"
    assert f["amount_bucket"] == "1-5万"
    assert set(f["method_tokens"]) >= {"刷单", "任务APP", "垫付", "提现失败"}
    assert district_of("浙江省杭州市上城区延安路1号") == "上城区"
    assert street_of("浙江省杭州市西湖区文一西路12号", "西湖区") == "文一西路"
    assert amount_bucket(5000) == "1万以下"
    assert amount_bucket(250000) == "20万以上"
    assert time_bucket(None) == "未知"
    assert method_tokens("") == ()


def test_cluster_members_carry_a_brief_for_the_detail_panel() -> None:
    """串并屏右栏画「时间 / 地点 / 手法」⇒ 明细必须在聚类时就带出来：
    ⛔ 前端拿成员 id 去猜，也⛔ 为这几行字再扫一遍全库。
    """
    from octoever.entity_graph.similarity_candidates import build_candidates

    a = _case(case_id=1)
    b = _case(case_id=2, happen_time=datetime(2026, 3, 2, 23, 0))  # noqa: DTZ001
    out = build_candidates([a, b], eps=0.3)
    assert out["clusters"], "同区同街同手法、相隔一天应能聚出簇"
    members = {m["case_id"]: m for m in out["clusters"][0]["members"]}
    assert set(members) == {1, 2}
    brief = members[1]["brief"]
    assert brief["time"] == "2026-03-01 22:00"
    assert brief["place"] == "杭州市西湖区文一西路"
    assert brief["method"] == "刷单、垫付"
    # 表格「概要」列是**原文**，⛔ 手法词拼接（用户：「手法这一列改为概要更好」）
    assert brief["summary"] == "刷单垫付"


def test_cluster_carries_title_methods_districts_and_time_span() -> None:
    """卡片要「实质标题 + 概况」：共同手法词 / 辖区 / 案发时间跨度都由挖掘时算好，
    ⛔ 前端拿成员编号拼标题，也⛔ 为这几行字再读一次库。
    """
    from octoever.entity_graph.similarity_candidates import build_candidates

    a = _case(case_id=1)
    b = _case(case_id=2, happen_time=datetime(2026, 3, 2, 23, 0))  # noqa: DTZ001
    c = build_candidates([a, b], eps=0.3)["clusters"][0]
    assert c["methods"] == ["刷单", "垫付"]
    assert c["title"] == "刷单垫付", "标题应从原文截（这里是原文整句）"
    assert c["districts"] == ["西湖区"]
    # 「重点」标签要的数据：街道集中度 + 时段规律（全簇成员统计，服务端算好）
    assert c["streets"] == [{"name": "文一西路", "count": 2}]
    assert c["street_count"] == 1
    assert c["time_buckets"] == [{"name": "深夜", "count": 2}]
    assert c["time_bucket_count"] == 1
    assert c["time_from"] == "2026-03-01 22:00"
    assert c["time_to"] == "2026-03-02 23:00"


def test_cluster_title_is_a_phrase_from_the_case_text() -> None:
    """标题 = 簇心案件**原文**里围绕共同手法词的一段短语，⛔ 词表拼接、⛔ 模型总结。

    用户口径：「比如手法相似，那么究竟是什么手法呢」「8～15 个字符才合理」。
    """
    from octoever.entity_graph.similarity_candidates import build_candidates

    narrative = "嫌疑人破坏U型锁入室盗窃，盗走现金5000元"
    a = _case(case_id=1, text=narrative,
              method_tokens=("破坏U型锁", "入室盗窃"))
    b = _case(case_id=2, happen_time=datetime(2026, 3, 2, 23, 0),  # noqa: DTZ001
              text=narrative, method_tokens=("破坏U型锁", "入室盗窃"))
    c = build_candidates([a, b], eps=0.3)["clusters"][0]
    assert c["title"] == "破坏U型锁入室盗窃"
    assert 8 <= len(c["title"]) <= 15
    # 主语/套话不进标题
    assert "嫌疑人" not in c["title"]


def test_cluster_title_does_not_start_mid_word() -> None:
    """没有分词器 ⇒ 左边界只退到**可断点**；⛔ 硬扩 6 字（旧实现截出过「务并支付少量佣金」）。"""
    from octoever.entity_graph.similarity_candidates import _method_phrase

    text = "对方先让其做点赞、关注等简单任务并支付少量佣金，后对方将其拉黑。"
    title = _method_phrase(text, ["佣金", "关注", "垫付"])
    assert 8 <= len(title) <= 15
    assert "务并支付" not in title
    assert "佣金" in title or "关注" in title


def test_cluster_title_falls_back_to_a_measured_dimension_without_tokens() -> None:
    """一条共同手法词都没有时，标题说**量到的那一维**，⛔ 回落「手法相似」。"""
    from octoever.entity_graph.similarity_candidates import build_candidates

    a = _case(case_id=1, method_tokens=(), text="描述相同的两起警情")
    b = _case(case_id=2, method_tokens=(), text="描述相同的两起警情",
              happen_time=datetime(2026, 3, 2, 23, 0))  # noqa: DTZ001
    c = build_candidates([a, b], eps=0.3)["clusters"][0]
    assert c["methods"] == []
    assert c["title"] in ("陈述高度相似·手法待核", "时空高度重合·手法待核")
    assert "手法相似" not in c["title"]


def test_cluster_title_never_invents_words_when_text_is_missing() -> None:
    """没有原文 ⇒ 标题留空由前端回落共同手法词，⛔ 编一句像样的话。"""
    from octoever.entity_graph.similarity_candidates import _method_phrase

    assert _method_phrase("", ["刷单"]) == ""
    assert _method_phrase("与手法无关的一句话", ["刷单"]) == ""


def test_cluster_methods_only_keep_terms_shared_by_two_cases() -> None:
    """只有一起案件提到的手法词**不是共同手法** ⇒ ⛔ 进标题（否则标题串味）。"""
    from octoever.entity_graph.similarity_candidates import build_candidates

    a = _case(case_id=1)
    b = _case(case_id=2, happen_time=datetime(2026, 3, 2, 23, 0),  # noqa: DTZ001
              method_tokens=("刷单", "垫付", "客服"))
    c = build_candidates([a, b], eps=0.3)["clusters"][0]
    assert c["methods"] == ["刷单", "垫付"]
    assert "客服" not in c["methods"]


def test_member_brief_is_empty_not_invented_when_fields_are_missing() -> None:
    from octoever.entity_graph.similarity_candidates import _member_brief

    brief = _member_brief({"case_id": 9})
    assert brief == {"time": "", "place": "", "method": "", "summary": ""}


def test_member_brief_does_not_use_type_template_as_case_summary() -> None:
    """来源是 `case_summary`（同类型一句模板）⇒ 概要留空，前端画「—」。"""
    from octoever.entity_graph.similarity_candidates import _member_brief

    brief = _member_brief({
        "case_id": 9,
        "text": "冒充电商客服；受害人多次转账后对方失联。",
        "text_source": "case_summary",
    })
    assert brief["summary"] == ""
    real = _member_brief({
        "case_id": 10,
        "text": "对方要求其下载APP并转账3万元。",
        "text_source": "report",
    })
    assert real["summary"] == "对方要求其下载APP并转账3万元。"


def test_case_summary_strips_the_time_clause_but_only_with_punctuation() -> None:
    """「概要」= 原文截句：剥掉开头的时间套话（时间列已有）。

    🔴 只有**跟着标点**才剥：没有逗号时整句都是内容，剥了就是丢事实。
    """
    from octoever.entity_graph.similarity_candidates import _case_summary

    assert _case_summary("3月5日22时许，被害人在刷单群接到任务。") == (
        "被害人在刷单群接到任务。")
    # 「报案人X称：」也不占概要（名字/时间列里都有，概要只留经过）
    assert _case_summary("报案人袁伟称：6月12日16时许，其通过闲鱼购买相机。") == (
        "其通过闲鱼购买相机。")
    assert _case_summary("3月5日22时许被害人在刷单群接到任务") == (
        "3月5日22时许被害人在刷单群接到任务")
    assert _case_summary("") == ""
    assert _case_summary(None) == ""
    # 超长 ⇒ 先挑有信息量的句子，再退到最近标点；上限 80 字
    long = "嫌疑人以理赔为由要求被害人下载会议软件并共享屏幕。" * 3
    out = _case_summary(long)
    assert 0 < len(out) <= 80
    assert out.endswith("。")


def test_case_summary_prefers_the_informative_sentence_not_the_first() -> None:
    """模板化报案的开头常是套话；概要要挑带金额/渠道/动作的那句，⛔ 固定首句。"""
    from octoever.entity_graph.similarity_candidates import _case_summary

    filler = ("其接到陌生电话，对方先寒暄并核对了一些无关信息，双方沟通了较长时间。"
              * 2)
    text = (filler + "对方要求其下载APP并转账3万元到指定账户，随后失联。"
            + "其发现被骗后到派出所报案。")
    out = _case_summary(text)
    assert "下载APP" in out and "转账" in out, out
