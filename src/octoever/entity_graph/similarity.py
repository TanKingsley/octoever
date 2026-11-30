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
from typing import Any

from .domain_pack import SimilaritySpec
from .geo import haversine_km
from .similarity_features import bigram_jaccard

__all__ = [
    "DEFAULT_SPEC",
    "DIMENSIONS",
    "DIM_LABELS",
    "actor_score",
    "action_score",
    "case_type_key",
    "dimensions_of",
    "eligible",
    "method_score",
    "normalize_weights",
    "pair_score",
    "space_score",
    "target_score",
    "text_score",
    "time_score",
    "weights_from_pack",
]

DIMENSIONS: tuple[str, ...] = ("time", "space", "method", "text")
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


def method_score(a: dict, b: dict) -> float:
    """手法词 Jaccard；两边都没词时只保留案件类型这层弱证据（同类型=0.5）。"""
    ta = set(a.get("method_tokens") or ())
    tb = set(b.get("method_tokens") or ())
    if ta and tb:
        return len(ta & tb) / len(ta | tb)
    if not ta and not tb:
        return 0.5 if (a.get("case_type") is not None
                       and a.get("case_type") == b.get("case_type")) else 0.0
    return 0.0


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


#: 维度名 → 打分函数（`text` 多回一个模式串；其余返回 `float`，`None` = 该维 absent）。
#: 这是「spec 声明哪些维就能算哪些维」的唯一真值：加维 = 在这里登记一个函数 +
#: 在 spec 里声明，⛔ 改 `DIMENSIONS` 常量。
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
}


def distance_km(a: dict, b: dict) -> float | None:
    """两侧都有合法经纬度才返回球面距离；否则 `None`（调用方降级）。"""
    la, lb = a.get("latitude"), b.get("latitude")
    oa, ob = a.get("longitude"), b.get("longitude")
    if la is None or lb is None or oa is None or ob is None:
        return None
    return haversine_km(float(la), float(oa), float(lb), float(ob))


def case_type_key(case: dict) -> tuple[str, Any]:
    """类型门的 key：有 B1 `type_key` ⇒ 用组；否则原始 `case_type` 精确匹配。

    🔴 `eligible()` 与 `build_candidates()` 的预分组**必须共用这一函数**：
    只改一处 ⇒ 跨子类对子在硬门前/预分组时被静默丢掉。
    """
    key = str(case.get("type_key") or "").strip()
    if key:
        return ("group", key)
    return ("exact", case.get("case_type"))


def eligible(a: dict, b: dict, *, max_days: int = 180,
             max_space_km: float | None = None,
             space_mode: str = "radius") -> bool:
    """硬门：同案件类型（或同一 B1 语义类型组）+ 时间窗内 + 空间邻域。

    - `max_days=0` ⇒ **不限时间**（⛔ 当成「0 天内」把同一天的也挡掉）；
    - `space_mode=off` ⇒ 不做空间门；`district` ⇒ 只按区县；
    - `radius`（默认）⇒ 两侧都有坐标时按 km，缺坐标回落同区县。
    """
    if a.get("case_id") == b.get("case_id"):
        return False
    ka, kb = case_type_key(a), case_type_key(b)
    if ka[1] is None or kb[1] is None or ka != kb:
        return False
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
               dimensions: tuple[str, ...] | None = None) -> dict:
    """一对案件 → `score` + 各维分数 + 加权贡献 + 可解释证据。

    `dimensions` 缺省 = v1 四维（**逐字节与历史一致**）；spec v2 起由领域包声明。

    🔴 **`None` = 该维 absent**（数据缺，⛔ 不是「不相似」）：absent 的维
    权重不计入分母，分在**剩余维**上重新归一。v1 四维没有会缺席的打分函数 ⇒
    这条分支一次都不会走，`score` 逐字节不变。
    """
    dims_order = _resolve_dimensions(dimensions or DIMENSIONS)
    w = normalize_weights(weights, dimensions=dims_order)
    dims: dict[str, float | None] = {}
    x_mode = ""
    for name in dims_order:
        value = _DIM_SCORERS[name](a, b)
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
        "shared_terms": sorted(set(a.get("method_tokens") or ())
                               & set(b.get("method_tokens") or ())),
        "same_street": bool(a.get("street") and a.get("street") == b.get("street")),
        "time_gap_days": gap_days,
        "text_mode": x_mode,
        "distance_km": round(km, 3) if km is not None else None,
        "spatial_mode": "geo" if km is not None else "district",
    }
