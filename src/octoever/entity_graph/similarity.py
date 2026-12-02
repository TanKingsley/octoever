"""串并案 S2：多维度相似度与可解释贡献。纯函数，不读库、不调模型。

🆕 2026-11-30（B0.5）：维度由 **spec 声明**（`SimilaritySpec.version/dimensions`），
`DIMENSIONS` 四维只是 `v1` 的缺省 —— 加维不再需要改这个常量。**`v1` 口径逐字节不变。**

口径见 `docs/investigation-engine-backend-design.md` §4.2：

    S = w_t·S_time + w_s·S_space + w_m·S_method + w_x·S_text

- 硬约束（同类型 / 同区县 / 时间窗）**不是维度**，由 `eligible()` 先判；
  ⛔ 把硬约束塞进权重 —— 调权重会静默放宽召回。
- `S_time` 是「时间接近 × 时段接近」；空间硬门在两侧都有经纬度时用球面半径
  （S7），否则降级回同区县 —— 仍不是真正的 ST-DBSCAN（无密度+时空联合）。
- `S_space` 打分只认区县（1/0.5/0）；同街道只进 `evidence`，⛔ 不参与加权。
- `S_method` 是手法词 Jaccard；S3 之后可换成 LLM 隐性特征，接口不变。
- `S_text` 优先 embedding 余弦；没有向量时**显式**降级到 bigram，并在
  `text_mode` 里标出来。
"""

from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any

from .domain_pack import SimilaritySpec
from .similarity_features import GENERIC_METHOD_TERMS
from .geo import haversine_km
from .similarity_features import bigram_jaccard

__all__ = [
    "DEFAULT_SPEC",
    "DIMENSIONS",
    "ACTOR_SLOT_WEIGHTS",
    "METHOD_SLOT_WEIGHTS",
    "DIM_LABELS",
    "actor_score",
    "actor_slot_score",
    "action_score",
    "case_type_key",
    "dimensions_of",
    "eligible",
    "implicit_similarity",
    "method_score",
    "method_slot_score",
    "min_coverage_for",
    "normalize_weights",
    "pair_score",
    "property_slot_score",
    "spacetime_score",
    "target_slot_score",
    "space_score",
    "target_score",
    "text_score",
    "time_score",
    "V7_DIMENSIONS",
    "weights_from_pack",
]

DIMENSIONS: tuple[str, ...] = ("time", "space", "method", "text")
#: 🆕 v7 五槽位（输出轴）：手法 / 时空 / 对象 / 人员 / 财物。
#: `text` / `action` / `script` 是**特征来源**，不再单独成维；
#: 由下面各槽位的子信号聚合进来。
V7_DIMENSIONS: tuple[str, ...] = ("method", "spacetime", "target",
                                  "actor", "property")
DIM_LABELS: dict[str, str] = {
    "time": "案发时间",
    "space": "辖区地点",
    "method": "作案手段",
    "text": "报案陈述",
    # 🆕 v2：金额档（软证据，不是硬门 —— 跨档同手法的真串并不该被挡）
    "amount": "涉案金额",
    # 🆕 v3（B1b）：画像拆两个子维 —— 受害人「被选中」/ 涉案人员结构
    "target": "受害人画像",
    "actor": "团伙结构",
    # 🆕 v5：动作指纹（骗子要求受害人做的有序动作）
    "action": "动作序列",
    # 🆕 v7 五槽位（`method/target/actor` 标签复用原维）
    "spacetime": "时空",
    "property": "财物",
}
DEFAULT_SPEC = SimilaritySpec()

#: 时间衰减半尺度（天）：6 天 ≈ 0.65，30 天 ≈ 0.12。跨月要明显低。
TIME_SCALE_DAYS = 14.0
#: 时段衰减尺度（小时）：差 6 小时 ≈ 0.37。
TIME_TOD_SCALE_HOURS = 6.0


def normalize_weights(weights: dict[str, float] | None = None,
                      *, dimensions: tuple[str, ...] = DIMENSIONS) -> dict[str, float]:
    """按 **spec 声明的维度**校验并归一权重；缺键/多键/负数/全零 ⇒ `ValueError`。

    ⚠️ 传入的维度必须都有打分函数（`DIM_SCORERS`），否则这里就报错 ——
    ⛔ 让一个没人会算的维度混进权重，到 `pair_score` 才炸。
    """
    dims = _resolve_dimensions(dimensions)
    raw = dict(weights or DEFAULT_SPEC.weights)
    missing = [d for d in dims if d not in raw]
    extra = [k for k in raw if k not in dims]
    if missing or extra:
        raise ValueError(f"相似度权重必须恰好是 {dims}；缺 {missing}，多 {extra}")
    values = {}
    for key in dims:
        value = float(raw[key])
        if value < 0:
            raise ValueError(f"相似度权重不能为负：{key}={value}")
        values[key] = value
    total = sum(values.values())
    if total <= 0:
        raise ValueError("相似度权重之和必须 > 0")
    return {key: values[key] / total for key in dims}


def dimensions_of(spec: Any) -> tuple[str, ...]:
    """spec **或维度元组** → 校验过的维度；`None` / 老 spec（无 `dimensions`）⇒ v1 四维。"""
    if isinstance(spec, (tuple, list)):
        dims = spec
    else:
        dims = getattr(spec, "dimensions", None) or DIMENSIONS
    return _resolve_dimensions(tuple(dims))


def _resolve_dimensions(dimensions: tuple[str, ...]) -> tuple[str, ...]:
    dims = tuple(dimensions or DIMENSIONS)
    unknown = [d for d in dims if d not in _DIM_SCORERS]
    if unknown:
        raise ValueError(f"未知的相似度维度：{unknown}（已实现：{tuple(_DIM_SCORERS)}）")
    if not dims:
        raise ValueError("相似度维度不能为空")
    # 🔴 v7 五槽位是输出轴：⛔ 与 v6 的 text/action 等旧维混用
    #    （混用会让 `_scorers_for` 选错打分表，数值静默漂移）。
    if "spacetime" in dims or "property" in dims:
        extra = [d for d in dims if d not in V7_DIMENSIONS]
        if extra:
            raise ValueError(f"v7 五槽位不能与旧维度混用：{extra}")
    return dims


def weights_from_pack(pack: Any) -> dict[str, float]:
    """领域包 → 归一权重；`pack.similarity is None` ⇒ 用平台默认 spec。"""
    spec = getattr(pack, "similarity", None) or DEFAULT_SPEC
    return normalize_weights(spec.weights, dimensions=dimensions_of(spec))


def time_score(a: dict, b: dict) -> float:
    """时间接近 × 时段接近；任一侧时间未知 ⇒ 0（未知 ≠ 同一天）。"""
    ta, tb = a.get("happen_time"), b.get("happen_time")
    if ta is None or tb is None:
        return 0.0
    days = abs((ta - tb).total_seconds()) / 86400.0
    decay = math.exp(-days / TIME_SCALE_DAYS)
    ha = ta.hour + ta.minute / 60.0
    hb = tb.hour + tb.minute / 60.0
    diff = abs(ha - hb)
    diff = min(diff, 24.0 - diff)
    tod = math.exp(-((diff / TIME_TOD_SCALE_HOURS) ** 2))
    return max(0.0, min(1.0, 0.6 * decay + 0.4 * tod))


def space_score(a: dict, b: dict) -> float:
    """同区县=1，同市=0.5，否则 0；空值一律 0。"""
    da, db = a.get("district") or "", b.get("district") or ""
    if da and da == db:
        return 1.0
    ca, cb = a.get("city") or "", b.get("city") or ""
    if ca and ca == cb:
        return 0.5
    return 0.0


#: 隐性特征在手法分里的权重。🔴 只对**双方都有值**的 key 计算；
#: 一侧缺失的 key 直接跳过，⛔ 按 0 分惩罚。用户口径：隐性更重要。
IMPLICIT_WEIGHT = 0.7


def _implicit_values(value: Any) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, (list, tuple, set)):
        return {str(v).strip() for v in value if str(v).strip()}
    text = str(value).strip()
    return {text} if text else set()


def implicit_similarity(a: dict, b: dict) -> tuple[float | None, float]:
    """隐性特征分：只比较双方都有值的 key；无共同 key ⇒ 不上权。

    返回 `(score, coverage)`；`coverage` 仅用于展示，⛔ 不做硬门槛。
    """
    ia = a.get("implicit_features") or {}
    ib = b.get("implicit_features") or {}
    if not isinstance(ia, dict) or not isinstance(ib, dict):
        return None, 0.0
    scores: list[float] = []
    common = 0
    for key in set(ia) & set(ib):
        va, vb = _implicit_values(ia.get(key)), _implicit_values(ib.get(key))
        if not va or not vb:
            continue
        common += 1
        scores.append(len(va & vb) / len(va | vb))
    if not scores:
        return None, 0.0
    union = len(set(ia) | set(ib))
    return sum(scores) / len(scores), (common / union if union else 0.0)


def _structured_method_score(a: dict, b: dict) -> float:
    """结构化手法词 Jaccard；两边都没词时只保留同类型这层弱证据（0.5）。"""
    ta = set(a.get("method_tokens") or ())
    tb = set(b.get("method_tokens") or ())
    if ta and tb:
        return len(ta & tb) / len(ta | tb)
    if not ta and not tb:
        return 0.5 if (a.get("case_type") is not None
                       and a.get("case_type") == b.get("case_type")) else 0.0
    return 0.0


def phrase_similarity(a: dict, b: dict) -> float | None:
    """短语级手法 Jaccard；任一侧没有短语 ⇒ `None`（⛔ 0 分）。"""
    pa = {str(p) for p in (a.get("method_phrases") or ()) if str(p).strip()}
    pb = {str(p) for p in (b.get("method_phrases") or ()) if str(p).strip()}
    if not pa or not pb:
        return None
    return len(pa & pb) / len(pa | pb)


def method_score(a: dict, b: dict) -> float:
    """手法分：结构化手法词 + 隐性特征分开算，再按 0.3/0.7 合并。

    - 一侧没有隐性特征 ⇒ 只用结构化分（⛔ 不上权、⛔ 扣 0 分）；
    - 两边都没有结构化词 ⇒ 隐性分兜底；
    - 否则 `0.3 * structured + 0.7 * implicit`。
    """
    structured = _structured_method_score(a, b)
    implicit, _coverage = implicit_similarity(a, b)
    if implicit is None:
        return structured
    ta = set(a.get("method_tokens") or ())
    tb = set(b.get("method_tokens") or ())
    if not ta and not tb:
        return implicit
    return (1.0 - IMPLICIT_WEIGHT) * structured + IMPLICIT_WEIGHT * implicit


def _cosine(va: list[float], vb: list[float]) -> float:
    if not va or not vb or len(va) != len(vb):
        return 0.0
    dot = sum(x * y for x, y in zip(va, vb))
    na = math.sqrt(sum(x * x for x in va))
    nb = math.sqrt(sum(y * y for y in vb))
    if na <= 0 or nb <= 0:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


def text_score(a: dict, b: dict) -> tuple[float, str]:
    """返回 `(分数, 模式)`；模式 = `embedding` / `bigram`，供结果如实标注。"""
    va, vb = a.get("text_vector"), b.get("text_vector")
    if va and vb:
        return _cosine(va, vb), "embedding"
    return bigram_jaccard(a.get("text"), b.get("text")), "bigram"


def _scored_text(a: dict, b: dict) -> tuple[float, str]:
    return text_score(a, b)


#: 金额衰减尺度（十进制数量级）。差一个数量级（10 倍）⇒ `exp(-1) ≈ 0.37`；
#: 差一倍（2 倍）⇒ `exp(-0.301) ≈ 0.74`。⛔ 线性：金额分布是长尾，线性差两千和差两万
#: 在真实案件里不是同一个量级的差别。
AMOUNT_SCALE = 1.0


def amount_score(a: dict, b: dict) -> float | None:
    """涉案金额接近度：`exp(-|log10(a/b)| / AMOUNT_SCALE)`。

    🔴 任一缺失 / 非正数 ⇒ `None`（**absent**，⛔ 0 分）：未知金额不是「金额不相似」，
    给它 0 分等于凭空扣掉一维，会把「金额没录」的案件永远压到阈值以下。
    """
    va, vb = a.get("amount"), b.get("amount")
    try:
        fa, fb = float(va), float(vb)
    except (TypeError, ValueError):
        return None
    if fa <= 0 or fb <= 0:
        return None
    return math.exp(-abs(math.log10(fa / fb)) / AMOUNT_SCALE)


# ---------------------------------------------------------------- 画像维（B1b）
#
# 拆成两个**子维**（各自是 spec 里的一个维度，权重来自 spec）：
#   `target` = 受害人「被选中」特征：年龄段 / 性别 / 人数档
#   `actor`  = 涉案人员**结构**：角色集合 Jaccard / 人数档
#
# 🔴 三条不做（见 `docs/case-similarity-model-layers.md` §B1b）：
#   ① ⛔ 把「同一嫌疑人」算相似（那是 E6 身份簇）；
#   ② ⛔ 嫌疑人人口学相似（年龄 / 性别 / 户籍 —— 假并 + 偏见）；
#   ③ ⛔ 重复计金额（`amount` 维）/ 地址（`space`）/ 时间（`time`）。
#
# 聚合规则：每个特征带**可用性掩码**，子维分 = 可用特征的加权平均；
# 覆盖率 < `PROFILE_MIN_COVERAGE` ⇒ 子维 `absent`（⛔ 0 分）。
# 🔴 硬护栏：画像两维权重之和 = 0.20 ⇒ 其它维全 0、画像满分也只有 0.20 < eps(0.70)。
#    补数据时⛔ 把画像权重抬到能单独过阈值 —— 「专挑老人」不是并案理由。

#: 子维内特征权重（顺序无关；分母只算可用特征）。
TARGET_FEATURE_WEIGHTS: dict[str, float] = {
    "age": 0.5, "gender": 0.3, "victim_count": 0.2,
}
#: `roles` 权重 > `suspect_count` ⇒ 角色表被 ACL 裁掉时覆盖率只有 0.4 < 0.5，
#: `actor` 整维 absent（与设计稿「ACL 裁表 ⇒ actor absent」一致）。
ACTOR_FEATURE_WEIGHTS: dict[str, float] = {
    "roles": 0.6, "suspect_count": 0.4,
}
#: v7 人员槽：单案可算的嫌疑人个体/结构特征。与 v6 的 `ACTOR_FEATURE_WEIGHTS`
#: 分开 —— v6 仍是角色集合 + 人数，**结果逐字节不变**；v7 才用这一组。
#: 🔴 角色构成是输出侧解释，⛔ 再进 v7 输入；权重封顶后仍不足以单独撑过 eps。
ACTOR_SLOT_WEIGHTS: dict[str, float] = {
    "age": 0.15,
    "gender": 0.10,
    "suspect_count": 0.10,
    "prior_record": 0.20,
    "native_place": 0.10,
    "occupation": 0.15,
    "industry": 0.10,
    "work_status": 0.05,
    "family": 0.05,
}
#: 子维最低覆盖率：低于它 ⇒ absent（⛔ 用 1~2 个特征假装画像可比）。
PROFILE_MIN_COVERAGE = 0.5
#: 年龄差衰减尺度（岁）：差 5 岁 ≈ 0.53，差 10 岁 ≈ 0.29。⛔ 精确年龄相等才算同。
AGE_SCALE_YEARS = 8.0


def _feature_mean(scores: dict[str, float | None],
                  weights: dict[str, float]) -> float | None:
    """可用特征的加权平均；覆盖率不足 ⇒ `None`（absent）。"""
    used = {k: v for k, v in scores.items() if v is not None}
    total = sum(weights.values())
    coverage = sum(weights[k] for k in used) / total if total > 0 else 0.0
    if coverage < PROFILE_MIN_COVERAGE:
        return None
    denominator = sum(weights[k] for k in used)
    if denominator <= 0:
        return None
    return sum(weights[k] * used[k] for k in used) / denominator


def _victim_count_band(value: int | None) -> str | None:
    """受害人人数分档：单人 / 多人（真实案件里 2 人以上就要分别立案口径）。"""
    if value is None:
        return None
    return "single" if int(value) <= 1 else "multi"


def _suspect_count_band(value: int | None) -> str | None:
    """涉案人数分档：单人 / 2~3 / 4+（团伙结构的粗粒度信号）。"""
    if value is None:
        return None
    number = int(value)
    return "one" if number <= 1 else ("small" if number <= 3 else "group")


def target_score(a: dict, b: dict) -> float | None:
    """受害人画像相似：年龄段衰减 + 性别离散 + 受害人数分档。

    三个特征都有可用性掩码；只拿得到 1 个弱特征（覆盖率 < 50%）⇒ `None`。
    """
    age_a, age_b = a.get("victim_age"), b.get("victim_age")
    age = (math.exp(-abs(int(age_a) - int(age_b)) / AGE_SCALE_YEARS)
           if age_a is not None and age_b is not None else None)
    gender_a, gender_b = a.get("victim_gender"), b.get("victim_gender")
    gender: float | None = None
    if gender_a is not None and gender_b is not None:
        gender = 1.0 if int(gender_a) == int(gender_b) else 0.0
    band_a = _victim_count_band(a.get("victim_count"))
    band_b = _victim_count_band(b.get("victim_count"))
    count: float | None = None
    if band_a is not None and band_b is not None:
        count = 1.0 if band_a == band_b else 0.0
    return _feature_mean({"age": age, "gender": gender, "victim_count": count},
                         TARGET_FEATURE_WEIGHTS)


def actor_score(a: dict, b: dict) -> float | None:
    """涉案人员**结构**相似：角色集合 Jaccard + 涉案人数分档。

    🔴 角色集合为空 / 取不到 ⇒ 该特征不可用（⛔ 拿空集和别人比出 0 分）；
    只剩人数特征时覆盖率 0.4 < 0.5 ⇒ 整维 `absent`（角色表被裁的正确表现）。
    """
    roles_a, roles_b = a.get("suspect_roles"), b.get("suspect_roles")
    roles: float | None = None
    if roles_a is not None and roles_b is not None:
        set_a, set_b = set(roles_a), set(roles_b)
        if set_a and set_b:
            roles = len(set_a & set_b) / len(set_a | set_b)
    band_a = _suspect_count_band(a.get("suspect_count"))
    band_b = _suspect_count_band(b.get("suspect_count"))
    count: float | None = None
    if band_a is not None and band_b is not None:
        count = 1.0 if band_a == band_b else 0.0
    return _feature_mean({"roles": roles, "suspect_count": count},
                         ACTOR_FEATURE_WEIGHTS)


def _suspect_profile(case: dict, key: str) -> tuple:
    block = case.get("suspect_profile")
    if not isinstance(block, dict):
        return ()
    values = block.get(key)
    if isinstance(values, (str, bytes)):
        values = (values,)
    return tuple(values) if values else ()


def _birth_year(value: Any) -> int | None:
    if isinstance(value, datetime):
        return value.year
    if isinstance(value, date):
        return value.year
    text = str(value or "").strip()
    if len(text) >= 4 and text[:4].isdigit():
        return int(text[:4])
    return None


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _value_jaccard(a: tuple, b: tuple) -> float | None:
    if not a or not b:
        return None
    set_a = {str(v).strip() for v in a if str(v).strip()}
    set_b = {str(v).strip() for v in b if str(v).strip()}
    if not set_a or not set_b:
        return None
    return len(set_a & set_b) / len(set_a | set_b)


def _province(value: Any) -> str:
    text = str(value or "").strip()
    for suffix in ("自治区", "省", "市"):
        index = text.find(suffix)
        if index > 0:
            return text[:index + len(suffix)]
    return text


def actor_slot_score(a: dict, b: dict) -> float | None:
    """v7 人员槽：嫌疑人个体/结构特征的可用子信号加权平均。

    只算**单案可算**的特征，⛔ 不做跨案身份匹配（那是 E6 身份簇）：
    年龄段、性别比、人数档、前科、籍贯省市、职业/行业/工作状态/家庭状态。
    每个子信号任一侧缺失 ⇒ 该子信号 absent；总覆盖率 < 50% ⇒ 整槽 absent。
    """
    years_a = [y for y in (_birth_year(v) for v in _suspect_profile(a, "birth")) if y]
    years_b = [y for y in (_birth_year(v) for v in _suspect_profile(b, "birth")) if y]
    age = (math.exp(-abs(_mean(years_a) - _mean(years_b)) / AGE_SCALE_YEARS)
           if years_a and years_b else None)

    genders_a = [int(v) for v in _suspect_profile(a, "gender")
                 if str(v).strip() in ("1", "2")]
    genders_b = [int(v) for v in _suspect_profile(b, "gender")
                 if str(v).strip() in ("1", "2")]
    gender = None
    if genders_a and genders_b:
        female_a = sum(1 for v in genders_a if v == 2) / len(genders_a)
        female_b = sum(1 for v in genders_b if v == 2) / len(genders_b)
        gender = 1.0 - abs(female_a - female_b)

    band_a = _suspect_count_band(a.get("suspect_count"))
    band_b = _suspect_count_band(b.get("suspect_count"))
    count = ((1.0 if band_a == band_b else 0.0)
             if band_a is not None and band_b is not None else None)

    priors_a = [int(v) for v in _suspect_profile(a, "prior_record")
                if str(v).strip() in ("0", "1")]
    priors_b = [int(v) for v in _suspect_profile(b, "prior_record")
                if str(v).strip() in ("0", "1")]
    prior = None
    if priors_a and priors_b:
        rate_a = sum(1 for v in priors_a if v == 1) / len(priors_a)
        rate_b = sum(1 for v in priors_b if v == 1) / len(priors_b)
        prior = 1.0 - abs(rate_a - rate_b)

    native = _value_jaccard(
        tuple(_province(v) for v in _suspect_profile(a, "native_place")),
        tuple(_province(v) for v in _suspect_profile(b, "native_place")))
    occupation = _value_jaccard(_suspect_profile(a, "occupation"),
                                _suspect_profile(b, "occupation"))
    industry = _value_jaccard(_suspect_profile(a, "industry"),
                              _suspect_profile(b, "industry"))
    work_status = _value_jaccard(_suspect_profile(a, "work_status"),
                                 _suspect_profile(b, "work_status"))
    family = _value_jaccard(_suspect_profile(a, "family_status"),
                            _suspect_profile(b, "family_status"))
    return _feature_mean({
        "age": age, "gender": gender, "suspect_count": count,
        "prior_record": prior, "native_place": native,
        "occupation": occupation, "industry": industry,
        "work_status": work_status, "family": family,
    }, ACTOR_SLOT_WEIGHTS)


def _levenshtein(a: list[str], b: list[str]) -> int:
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(cur[-1] + 1, prev[j] + 1,
                           prev[j - 1] + (0 if x == y else 1)))
        prev = cur
    return prev[-1]


def _set_jaccard(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa and not sb:
        return 1.0
    return len(sa & sb) / len(sa | sb)


def action_score(a: dict, b: dict) -> float | None:
    """动作指纹：动作码集合 .65 + 有序序列编辑距离 .35；任一侧无动作 ⇒ absent。

    🔴 evidence / phrases 只做展示，⛔ 不参与打分（通用短语会把同家族硬负例抬高）。
    """
    codes_a = list(a.get("action_codes") or ())
    codes_b = list(b.get("action_codes") or ())
    if not codes_a or not codes_b:
        return None
    set_j = _set_jaccard(codes_a, codes_b)
    edit = 1.0 - (_levenshtein(codes_a, codes_b)
                  / max(len(codes_a), len(codes_b)))
    return max(0.0, min(1.0, 0.65 * set_j + 0.35 * max(0.0, edit)))


#: v7 子信号权重（槽位内部；缺失子信号从分母剔除，⛔ 补 0）。
#: 未标定前用等权是最保守的假设；标定后改这里**必须升 spec 版本**。
#: v7 手法槽子信号权重：短语（动词+对象）> 隐性 > 动作 > 单词 tokens。
#: 缺失子信号从分母剔除，⛔ 补 0；泛词-only 时 tokens 不进分母。
METHOD_SLOT_WEIGHTS: dict[str, float] = {
    "tokens": 0.15, "phrases": 0.30, "implicit": 0.30, "action": 0.25,
}
SPACETIME_SIGNAL_WEIGHTS: dict[str, float] = {"time": 0.5, "space": 0.5}
TARGET_SIGNAL_WEIGHTS: dict[str, float] = {"profile": 0.5, "preference": 0.5}
PROPERTY_SIGNAL_WEIGHTS: dict[str, float] = {"amount": 0.5, "rhythm": 0.5}


def _sub_signal_mean(scores: dict[str, float | None],
                     weights: dict[str, float]) -> float | None:
    """槽位内可用子信号的加权平均；一个都没有 ⇒ `None`（整槽 absent）。"""
    used = {k: v for k, v in scores.items() if v is not None}
    denominator = sum(weights[k] for k in used)
    if denominator <= 0:
        return None
    return sum(weights[k] * used[k] for k in used) / denominator


def method_slot_score(a: dict, b: dict) -> float | None:
    """v7 手法槽：短语（动词+对象）> 隐性 > 动作 > 单词 tokens。

    🔴 **泛词防误并**：两侧共享的单词如果全是「银行卡/客服/充值…」，
    结构化 tokens **整项剔除**，不参与分母；只要有短语/隐性/动作就能算，
    三者都没有 ⇒ 手法槽 absent（⛔ 用泛词 1.0 顶上）。
    """
    ta = set(a.get("method_tokens") or ())
    tb = set(b.get("method_tokens") or ())
    shared = ta & tb
    structured: float | None = None
    if ta or tb:
        if not (shared and not (shared - GENERIC_METHOD_TERMS)):
            structured = _structured_method_score(a, b)
    implicit, _ = implicit_similarity(a, b)
    return _sub_signal_mean({
        "tokens": structured,
        "phrases": phrase_similarity(a, b),
        "implicit": implicit,
        "action": action_score(a, b),
    }, METHOD_SLOT_WEIGHTS)


def spacetime_score(a: dict, b: dict) -> float | None:
    """时空槽：时间接近 + 空间接近；子信号缺失各自 absent（⛔ 当 0 分）。"""
    time_known = a.get("happen_time") is not None and b.get("happen_time") is not None
    space_known = (bool(a.get("district") or b.get("district")
                        or a.get("city") or b.get("city"))
                   or (a.get("latitude") is not None and a.get("longitude") is not None
                       and b.get("latitude") is not None
                       and b.get("longitude") is not None))
    return _sub_signal_mean(
        {"time": time_score(a, b) if time_known else None,
         "space": space_score(a, b) if space_known else None},
        SPACETIME_SIGNAL_WEIGHTS)


def _implicit_value(case: dict, key: str) -> str:
    return str((case.get("implicit_features") or {}).get(key) or "")


def _enum_match(a: dict, b: dict, key: str) -> float | None:
    """单案抽取的封闭枚举是否相同；任一侧没抽到 ⇒ `None`（⛔ 0 分）。"""
    va, vb = _implicit_value(a, key), _implicit_value(b, key)
    if not va or not vb:
        return None
    return 1.0 if va == vb else 0.0


def target_slot_score(a: dict, b: dict) -> float | None:
    """对象槽：受害人画像 + 模型抽到的「目标偏好」（v7）。"""
    return _sub_signal_mean(
        {"profile": target_score(a, b),
         "preference": _enum_match(a, b, "target")},
        TARGET_SIGNAL_WEIGHTS)


def property_slot_score(a: dict, b: dict) -> float | None:
    """财物槽：金额接近 + 模型抽到的「金额节奏」（v7）。"""
    return _sub_signal_mean(
        {"amount": amount_score(a, b),
         "rhythm": _enum_match(a, b, "rhythm")},
        PROPERTY_SIGNAL_WEIGHTS)


#: v7 五槽位 → 子信号聚合函数；文本/动作⛔ 不再是独立维。
_V7_SCORERS: dict[str, Any] = {
    "method": method_slot_score,
    "spacetime": spacetime_score,
    "target": target_slot_score,
    # v7 人员槽用个体/结构特征；v6 仍走 `actor_score` 的角色集合（逐字节不变）。
    "actor": actor_slot_score,
    "property": property_slot_score,
}


def _is_v7_dimensions(dimensions: tuple[str, ...]) -> bool:
    """含 v7 专有槽位 ⇒ 走槽位聚合；否则沿用 v6 每维独立打分。"""
    return "spacetime" in dimensions or "property" in dimensions


def _scorers_for(dimensions: tuple[str, ...]) -> dict[str, Any]:
    return _V7_SCORERS if _is_v7_dimensions(dimensions) else _DIM_SCORERS


def min_coverage_for(dimensions: tuple[str, ...]) -> float:
    """全局最低参与比例：≥5 维 ⇒ 0.6（至少 3 维）；<5 维 ⇒ 0.5（至少 2 维）。"""
    return 0.6 if len(dimensions) >= 5 else 0.5


#: 维度名 → 打分函数（`text` 多回一个模式串；其余返回 `float`，`None` = 该维 absent）。
#: 这是「spec 声明哪些维就能算哪些维」的唯一真值：加维 = 在这里登记一个函数 +
#: 在 spec 里声明，⛔ 改 `DIMENSIONS` 常量。
#: v7 槽位也在这里登记**只为通过权重校验**；真正打分走 `_V7_SCORERS`。
_DIM_SCORERS: dict[str, Any] = {
    "time": time_score,
    "space": space_score,
    "method": method_score,
    "text": _scored_text,
    "amount": amount_score,
    # 🆕 v3（B1b）：画像两子维（缺关键特征 ⇒ `None` = absent，见各函数抬头）
    "target": target_score,
    "actor": actor_score,
    # 🆕 v5：动作指纹（缺动作 ⇒ absent，权重在剩余维重新归一）
    "action": action_score,
    # 🆕 v7 槽位（校验用；`_scorers_for()` 会切到聚合函数）
    "spacetime": spacetime_score,
    "property": property_slot_score,
}


def distance_km(a: dict, b: dict) -> float | None:
    """两侧都有合法经纬度才返回球面距离；否则 `None`（调用方降级）。"""
    la, lb = a.get("latitude"), b.get("latitude")
    oa, ob = a.get("longitude"), b.get("longitude")
    if la is None or lb is None or oa is None or ob is None:
        return None
    return haversine_km(float(la), float(oa), float(lb), float(ob))


TYPE_GATE_MODES = ("same_raw", "same_leaf", "same_subcategory",
                   "same_category", "same_domain", "any", "transition")


def _taxonomy_prefix(case: dict, depth: int) -> tuple[str, ...] | None:
    path = str(case.get("taxonomy_path") or "").strip()
    parts = tuple(p for p in path.split("/") if p)
    return parts[:depth] if len(parts) >= depth else None


def case_type_key(case: dict, mode: str = "same_raw") -> tuple[str, Any]:
    """类型门的 key。

    默认 `same_raw` 与历史完全一致：有 B1 `type_key` 用组，否则原始 `case_type`。
    新分层模式只认**已批准的 taxonomy 映射**；缺映射 ⇒ 回退 exact，⛔ 猜父节点。

    🔴 `eligible()` 与 `build_candidates()` 的预分组**必须共用这一函数**：
    只改一处 ⇒ 跨子类对子在硬门前/预分组时被静默丢掉。
    """
    mode = str(mode or "same_raw")
    if mode not in TYPE_GATE_MODES:
        mode = "same_raw"
    if mode == "any":
        return ("any", "*")
    if mode == "transition":
        # 有向关系不是等价关系，没法压缩成单 key；全部进一个候选池，
        # 由 `eligible()` 按 `transitions` + 时间先后逐对判。
        return ("transition", "*")
    if mode == "same_leaf":
        behavior = str(case.get("behavior_key") or "").strip()
        if behavior:
            return ("leaf", behavior)
    elif mode == "same_subcategory":
        prefix = _taxonomy_prefix(case, 3)
        if prefix:
            return ("subcategory", prefix)
    elif mode == "same_category":
        prefix = _taxonomy_prefix(case, 2)
        if prefix:
            return ("category", prefix)
    elif mode == "same_domain":
        prefix = _taxonomy_prefix(case, 1)
        if prefix:
            return ("domain", prefix)
    # 🔴 非 `same_raw` 模式：缺 taxonomy 字段 ⇒ **原始类型精确匹配**，
    #    ⛔ 回落 B1 语义组 —— 设计明确「未映射不参与语义合并」，否则分层门
    #    会借旧快照把未治理的码悄悄并到一起。
    if mode == "same_raw":
        # 🔴 单案人工覆盖优先：一个 raw_code 里混了不同案件时，覆盖必须能把
        #    这一起从原码的候选池里拆出去；否则「纠正」只影响显示，不影响门。
        override = str(case.get("type_override_key") or "").strip()
        if override:
            return ("override", override)
        key = str(case.get("type_key") or "").strip()
        if key:
            return ("group", key)
    return ("exact", case.get("case_type"))


def _transition_ok(a: dict, b: dict,
                   transitions: dict[str, Any] | None) -> bool:
    """有向转换：按**时间先后**取 from→to（早 → 晚）。

    - 同 behavior_key ⇒ 允许（同叶本身不需要转换）；
    - 任一侧缺 behavior_key ⇒ 回退原始 `case_type` 精确匹配；
    - 两侧都有但不同 ⇒ 只有 `transitions[from]` 含 `to` 才放行，
      ⛔ 反向自动放行 —— 方向由配置决定。
    """
    ba = str(a.get("behavior_key") or "").strip()
    bb = str(b.get("behavior_key") or "").strip()
    if not ba or not bb:
        raw_a, raw_b = a.get("case_type"), b.get("case_type")
        return raw_a is not None and raw_a == raw_b
    if ba == bb:
        return True
    ha, hb = a.get("happen_time"), b.get("happen_time")
    if ha is None or hb is None:
        return False
    earlier, later = (a, b) if ha <= hb else (b, a)
    key = str(earlier.get("behavior_key") or "").strip()
    target = str(later.get("behavior_key") or "").strip()
    table = transitions or {}
    allowed = table.get(key) or ()
    return target in allowed


def eligible(a: dict, b: dict, *, max_days: int = 180,
             max_space_km: float | None = None,
             space_mode: str = "radius",
             type_gate_mode: str = "same_raw",
             transitions: dict[str, Any] | None = None,
             escaped: bool = False) -> bool:
    """硬门：类型门（可分层/有向转换）+ 时间窗内 + 空间邻域。

    - `type_gate_mode`：见 `TYPE_GATE_MODES`；缺映射回退 exact；
    - `transitions`：仅 `transition` 模式使用，`{from_behavior: [to_behavior]}`；
    - `escaped=True`：共享强标识命中 ⇒ 只豁免时间/空间，**类型门仍保留**；
    - `linkable=false` 的案件不进入 S 线（任一側 false 即拒绝）；
    - `max_days=0` ⇒ **不限时间**；`space_mode=off` ⇒ 不做空间门。
    """
    if a.get("case_id") == b.get("case_id"):
        return False
    if a.get("linkable") is False or b.get("linkable") is False:
        return False
    if type_gate_mode != "transition":
        ka, kb = case_type_key(a, type_gate_mode), case_type_key(b, type_gate_mode)
        if ka[1] is None or kb[1] is None or ka != kb:
            return False
    # 类型门（含 transition 的有向关系）**永远保留**；逃生只豁免一级门。
    if type_gate_mode == "transition" and not _transition_ok(a, b, transitions):
        return False
    if escaped:
        return True
    ha, hb = a.get("happen_time"), b.get("happen_time")
    if ha is None or hb is None:
        return False
    if max_days and abs((ha - hb).total_seconds()) > max_days * 86400:
        return False
    mode = str(space_mode or "radius")
    if mode == "off":
        return True
    da, db = a.get("district") or "", b.get("district") or ""
    if mode == "district":
        return bool(da) and da == db
    if max_space_km is not None:
        km = distance_km(a, b)
        if km is not None:
            return km <= max_space_km
    return bool(da) and da == db


def pair_score(a: dict, b: dict, *, weights: dict[str, float] | None = None,
               dimensions: tuple[str, ...] | None = None,
               enforce_min_coverage: bool = False,
               zero_dimensions: tuple[str, ...] = (),
               text_guard: bool = False,
               text_guard_min: float = 0.55) -> dict:
    """一对案件 → `score` + 各维分数 + 加权贡献 + 可解释证据。

    `dimensions` 缺省 = v1 四维（**逐字节与历史一致**）；spec v2 起由领域包声明。
    含 `spacetime` / `property` 的维度集合走 v7 五槽位聚合（`_V7_SCORERS`）。

    🔴 **`None` = 该维 absent**（数据缺，⛔ 不是「不相似」）：absent 的维
    权重不计入分母，分在**剩余维**上重新归一。v1 四维没有会缺席的打分函数 ⇒
    这条分支一次都不会走，`score` 逐字节不变。

    🆕 v7 `enforce_min_coverage`：参与维 / 总维低于门槛 ⇒ `comparable=False`，
    候选边生成器必须跳过（⛔ 靠重归一硬凑）。默认关 ⇒ v6 行为不变。
    `zero_dimensions`：逃生通道防双计，指定维权重归零后其余维重归一。
    """
    dims_order = _resolve_dimensions(dimensions or DIMENSIONS)
    w = normalize_weights(weights, dimensions=dims_order)
    if zero_dimensions:
        # 🔴 逃生通道防双计：共享标识所属维**权重归零**，其余维按原比例重分配。
        zero = set(zero_dimensions)
        w = {key: (0.0 if key in zero else value)
             for key, value in w.items()}
        total = sum(w.values())
        if total <= 0:
            raise ValueError("zero_dimensions 把所有维度权重都归零了")
        w = {key: value / total for key, value in w.items()}
    scorers = _scorers_for(dims_order)
    dims: dict[str, float | None] = {}
    x_mode = ""
    for name in dims_order:
        value = scorers[name](a, b)
        if name == "text":
            value, x_mode = value
        dims[name] = None if value is None else float(value)
    absent = [key for key in dims_order if dims[key] is None]
    contribution = {key: (0.0 if dims[key] is None else w[key] * dims[key])
                    for key in dims_order}
    raw = sum(contribution.values())
    if absent:
        # 只剩「有数据」的维：分母 = 这些维的权重和（归一前原样留档）。
        weight_used = sum(w[key] for key in dims_order if dims[key] is not None)
        score = (raw / weight_used) if weight_used > 0 else 0.0
    else:
        weight_used = sum(w[key] for key in dims_order)
        score = raw
    coverage = ((len(dims_order) - len(absent)) / len(dims_order)
                if dims_order else 0.0)
    min_coverage = min_coverage_for(dims_order)
    comparable = (coverage >= min_coverage) if enforce_min_coverage else True
    # 🆕 v7 文本否决（非维度）：五槽位里没有 text，但两段正文明显不同时，
    # 不能只靠剩下几维把对子顶过 eps。只在两侧都有文本时生效；缺文本 ⇒ 不否决。
    text_guard_ok: bool | None = None
    text_guard_score: float | None = None
    text_guard_mode = ""
    if text_guard and "text" not in dims_order:
        ta = str(a.get("text") or "").strip()
        tb = str(b.get("text") or "").strip()
        if ta and tb:
            text_guard_score, text_guard_mode = text_score(a, b)
            text_guard_ok = text_guard_score >= float(text_guard_min)
            if not text_guard_ok:
                comparable = False
    _implicit, implicit_coverage = implicit_similarity(a, b)
    ha, hb = a.get("happen_time"), b.get("happen_time")
    gap_days = (abs((ha - hb).total_seconds()) / 86400.0
                if ha is not None and hb is not None else None)
    km = distance_km(a, b)
    return {
        "score": max(0.0, min(1.0, score)),
        "dims": dims,
        "contribution": contribution,
        # 🆕 v2 审计面：哪些维因缺数据没算、归一后实际用掉的权重是多少。
        # v1 恒为 `[]` / `1.0` ⇒ 旧载荷只多两个常量键，不改变任何数值。
        "absent": absent,
        "weight_used": weight_used,
        # 🆕 v7 可比性：覆盖率与门槛；`enforce=False` 时恒 True（v6 不变）。
        "coverage": coverage,
        "min_coverage": min_coverage,
        "comparable": comparable,
        "shared_terms": sorted(set(a.get("method_tokens") or ())
                               & set(b.get("method_tokens") or ())),
        "shared_phrases": sorted(set(a.get("method_phrases") or ())
                                 & set(b.get("method_phrases") or ())),
        "same_street": bool(a.get("street") and a.get("street") == b.get("street")),
        "time_gap_days": gap_days,
        "text_mode": x_mode,
        # 🆕 隐性特征覆盖只作展示：低覆盖不代表 0 分。
        "implicit_coverage": implicit_coverage,
        # 🆕 v7 文本否决的审计面；`None` = 不适用/一侧没文本（⛔ 当失败）。
        "text_guard_ok": text_guard_ok,
        "text_guard_score": (None if text_guard_score is None
                             else round(text_guard_score, 4)),
        "text_guard_mode": text_guard_mode,
        "distance_km": round(km, 3) if km is not None else None,
        "spatial_mode": "geo" if km is not None else "district",
    }
