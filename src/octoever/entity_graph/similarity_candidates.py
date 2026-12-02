"""串并案 S2：相似度 → 候选图 → 簇 → 契约对象。

## 顺序（与 S4 一致）

1. 硬门：同案件类型 + 时间窗 + 空间邻域（`similarity.eligible`；有坐标时按
   `max_space_km` 球面半径，缺坐标降级回同区县）；
2. 四维打分，低于 `eps` 的边不进图；
3. 每案保留至多 `max_pairs_per_case` 条最强边（对端选中可能多出，故意不硬砍，
   否则会把「只有 A 认为像 B」的弱边全丢掉，召回更差）；
4. 稀疏 DBSCAN 找连通分量（`dbscan.py`）；
5. 每簇按 §7 契约出 `confidence / sim_confidence / min_edge / cohesion /
   member_count / verdict_coverage / evidence`。

## 不做的事

- ⛔ 不写决策表、⛔ 不合并 `cluster:<id>` 之外的实体、⛔ 不把噪声强行并簇。
- ⛔ 不在这里读库 / 调 LLM；S2 是纯函数对照组。
- `verdict_coverage` 在 S2 固定 0.0：还没有任何人工判定，不能写成 1.0 冒充「都审过」。
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter, deque
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from .cluster import cluster_id
from .dbscan import dbscan
from .domain_pack import SimilaritySpec
from .similarity import (
    DIM_LABELS,
    DIMENSIONS,
    case_type_key,
    dimensions_of,
    eligible,
    normalize_weights,
    pair_score,
)
from .similarity_features import (
    GENERIC_METHOD_TERMS,
    time_bucket as _time_bucket,
)

__all__ = ["MAX_CLUSTERS", "build_candidates", "candidate_edges", "cluster_from_edges"]

logger = logging.getLogger(__name__)

#: 纯函数默认上限（生产由 `similarity_run.max_clusters()` 读平台配置）。
#: ⚠️ `0` = 不限；⛔ 不是「返回 0 个」。
MAX_CLUSTERS = 100
#: 缺省参数从领域包规格取，⛔ 别在这里另写一套数字（两处默认值不同 ⇒ 静默漂移）。
_SPEC = SimilaritySpec()
#: 无共同手法词时，按「顶层实际量到的维」说一句**不撒谎**的标题。
#: ⛔ 兜底成「时空高度重合」：金额维当顶层时那句话是假的。
_TITLE_FALLBACK = {
    "text": "陈述高度相似·手法待核",
    "time": "时空高度重合·手法待核",
    "space": "时空高度重合·手法待核",
    "amount": "涉案金额相近·手法待核",
    # 🆕 v3：画像两子维也可能成为实际量到的顶层维
    "target": "对象特征相近·手法待核",
    "actor": "人员特征相近·手法待核",
    # 🆕 v5：动作序列成为实际量到的顶层维
    "action": "动作序列相似·手法待核",
    # 🆕 v7 五槽位：旧键不会出现在 v7 结果里，缺了就会落到最后兜底
    "spacetime": "时空高度重合·手法待核",
    "property": "财物特征相近·手法待核",
    # 🆕 v7 手法槽存在、但没有共同短语/非泛词 ⇒ 明确说“手法相近”，
    #     ⛔ 再落到「相似依据待核」这种没信息量的文案。
    "method": "手法相近·待核",
}
#: v7 人员槽改用个体/结构特征后，标题⛔ 再说「团伙结构」。
_V7_TITLE_FALLBACK = {"actor": "人员特征相近·手法待核"}


def _sort_key(value: Any):
    return (type(value).__name__, value)


def _node(case_id: Any) -> str:
    return f"case:{case_id}"


#: 明细表「概要」列的字符上限。只从**原文**里抽句，⛔ 用词表拼。
#: 42 字太短 ⇒ 模板化报案的开头几乎一样；80 字能保留「手法/金额/渠道」差异。
#: 概要目标长度：60~120 字（产品口径）。短于 60 的原文不硬凑；
#: 超过 120 的长文压到 120，前端两行截断 + 悬浮看全文。
SUMMARY_MIN = 60
SUMMARY_MAX = 120
#: 报案套话前缀：`报案人袁伟称：` / `被害人王某报警称，`。
#: 后面紧跟的时间在剥完前缀后再剥一次（时间列已经单独有）。
_REPORTER_HEAD = re.compile(
    r"^\s*(?:报案人|被害人|事主|受害人|报警人)"
    r"[^，。；！？：:,]{0,6}?(?:称|报警|陈述)[：:，,]?\s*")
#: 开头的时间套话（时间列已经单独有）。⚠️ 必须**跟着标点**才剥：
#: 原文「3月5日22时许被害人王某在…」没有逗号时整句都是内容，剥掉就等于丢事实。
_TIME_HEAD = re.compile(
    r"^\s*(?:\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?"
    r"|\d{1,2}月\d{1,2}日|近日|当日|当晚)"
    r"[^，。；！？,;!?]{0,24}[，。；！？,;!?]\s*")
_SUMMARY_BREAK = frozenset("，。；！？,.;!?")


def _summary_tail(text: str) -> str:
    """截断处收尾：句末标点**留着**（「…共享屏幕。」读着像一句），
    逗号/顿号丢掉（「…下载软件，」吊在半句上）。"""
    out = text.strip()
    while out and out[-1] in "，、；,;":
        out = out[:-1].rstrip()
    return out


#: 概要优先抽「有信息量」的句子：金额 / 渠道 / 手法 / 动作。只做**选句**，
#: 不生成、不改写；选不中时仍回退原文首句。
_SUMMARY_HINTS = (
    "转账", "金额", "元", "下载", "APP", "app", "平台", "链接", "客服",
    "刷单", "垫付", "返利", "贷款", "保证金", "解冻", "投资", "充值",
    "冒充", "安全账户", "银行卡", "账户", "屏幕共享", "扫码", "被骗",
)
_SUMMARY_AMOUNT = re.compile(r"\d+(?:\.\d+)?\s*(?:万|千|百)?\s*元")
_SUMMARY_BANKS = ("银行", "支付宝", "微信", "农商", "微众")


def _summary_sentence_score(sentence: str) -> int:
    """选句分数：金额/数字/银行是**案件独有**事实，权重高于通用手法词。"""
    score = sum(2 if hint in sentence else 0 for hint in _SUMMARY_HINTS)
    if re.search(r"\d", sentence):
        score += 4
    if _SUMMARY_AMOUNT.search(sentence):
        score += 6
    if any(bank in sentence for bank in _SUMMARY_BANKS):
        score += 2
    if sentence.startswith(("案发地", "涉案金额")):
        score += 3
    return score


def _is_lead_sentence(sentence: str) -> bool:
    return sentence.startswith(("案发地", "涉案金额"))


def _has_unique_facts(sentence: str) -> bool:
    """数字/金额/银行/笔数才是**案件独有**事实；通用手法句不算。"""
    return bool(re.search(r"\d", sentence)
                or _SUMMARY_AMOUNT.search(sentence)
                or any(bank in sentence for bank in _SUMMARY_BANKS))


def _compose_summary(body: str, limit: int = SUMMARY_MAX) -> str:
    """长文概要：首句保上下文 + 按分数补事实/手法句，拼到 limit。

    🔴 只截原文、不生成；首句放不下第二句时回退「最高分单句」。
    """
    parts = [p.strip() for p in re.split(r"(?<=[。；！？!?])\s*", body)
             if p.strip()]
    if len(parts) <= 1:
        return body
    scored = sorted(((_summary_sentence_score(p), -i, i) for i, p in enumerate(parts)),
                    reverse=True)
    chosen = [0]
    used = len(parts[0])
    for _score, _neg, idx in scored:
        if idx == 0 or idx in chosen:
            continue
        if used + len(parts[idx]) <= limit:
            chosen.append(idx)
            used += len(parts[idx])
    if len(chosen) == 1:
        return _pick_summary_sentence(body, limit)
    return "".join(parts[idx] for idx in sorted(chosen))


def _pick_summary_sentence(body: str, limit: int = SUMMARY_MAX) -> str:
    """从原文里挑信息量最高的句子；⛔ 模型总结，⛔ 词表拼句。

    🔴 案件独有事实（金额/地点）与通用手法句各挑一句拼起来：只留手法句会让
    同类型案件大段雷同（3.14 实测重复率 58.3%）。
    """
    parts = [p.strip() for p in re.split(r"(?<=[。；！？!?])\s*", body)
             if p.strip()]
    if len(parts) <= 1:
        return body
    scored = [(_summary_sentence_score(p), -i, p) for i, p in enumerate(parts)]
    if max(score for score, _neg, _p in scored) <= 0:
        return parts[0]
    ranked = sorted(scored, reverse=True)
    best = ranked[0][2]
    if not _is_lead_sentence(best):
        return best
    # 事实句 + 手法句；优先带数字/银行的那句（簇内同类型时只有它还能区分案件）。
    rest = [sentence for _score, _neg, sentence in ranked[1:]
            if sentence != best and not _is_lead_sentence(sentence)]
    factual = [s for s in rest if _has_unique_facts(s)]
    for sentence in factual:
        combined = best + sentence
        if len(combined) <= limit:
            return combined
    if factual:
        # 🔴 事实句拼不下时**单独用它**；⛔ 退通用手法句（同簇会大段雷同）。
        for sentence in factual:
            if len(sentence) <= limit:
                return sentence
        return best
    for sentence in rest:
        combined = best + sentence
        if len(combined) <= limit:
            return combined
    return best


def _case_summary(text: Any, limit: int = SUMMARY_MAX) -> str:
    """成员案件的一句话概要：**原文抽句**（用户：「这一列改为概要更好，
    而不都是手法关联到的」）。

    - 剥掉开头的时间/报案人套话（时间列已有；没有标点就不剥，⛔ 吃正文）；
    - 多句时优先挑包含金额/渠道/手法/动作的句子；选不中才用首句；
    - 超长往回退到最近一个标点，⛔ 硬切在第 N 个字上（会切出半截词）；
    - 缺原文 ⇒ 空串，前端画「—」，⛔ 编一句。
    """
    body = " ".join(str(text or "").split())
    # 「报案人袁伟称：」既占位置又不带信息；名字也不该在概要里重复出现
    body = _REPORTER_HEAD.sub("", body, count=1)
    body = _TIME_HEAD.sub("", body, count=1)
    if len(body) <= limit:
        return body
    body = _compose_summary(body, limit)
    if len(body) <= limit:
        return _summary_tail(body)
    for i in range(limit, limit // 2, -1):
        if body[i - 1] in _SUMMARY_BREAK:
            return _summary_tail(body[:i])
    return _summary_tail(body[:limit])


def _member_brief(case: dict) -> dict:
    """成员案件的「基本情况」一行：时间 / 地点 / 概要 / 手法关键词。

    给串并屏右栏的明细表用。只用**已经算出来的结构化字段**：
    ⛔ 再读一次库（挖掘为这几行字多扫一遍全表不值得）、⛔ 调模型。
    缺字段留空串，前端画「—」——⛔ 在这里编默认值。

    `summary` 是表格里给用户看的那一列；`method` 保留给旧快照/其它消费方
    （表格不再画它：一簇共用同一批手法词，一行行重复没有信息量）。
    """
    happen = case.get("happen_time")
    time_text = happen.strftime("%Y-%m-%d %H:%M") if hasattr(happen, "strftime") else ""
    place = "".join(str(case.get(k) or "")
                    for k in ("city", "district", "street"))
    tokens = [str(t) for t in (case.get("method_tokens") or []) if str(t).strip()]
    # 🔴 来源是 `case_summary` = 同类型一句模板 ⇒ 不作为这一起案件的概要；
    #    前端画「—」，⛔ 让一整簇成员显示同一句类型话术。
    source = str(case.get("text_source") or "")
    if source == "case_summary":
        summary = ""
    else:
        # 模型兜底成功时优先用它；失败/未启用 ⇒ 规则抽句。
        summary = (str(case.get("summary_text") or "").strip()
                   or _case_summary(case.get("text")))
    return {
        "time": time_text,
        "place": place,
        "method": "、".join(tokens[:4]),
        "summary": summary,
    }


#: 标题短语的上限（用户口径：「8～15 个字符才合理」）。只用来**截原句**，
#: ⛔ 不到 8 个字就编话补足 —— 宁短勿假。
TITLE_MAX = 15
_BREAK_CHARS = frozenset("，。；、！？,.;:!?·…— \n\t\r（）()【】[]“”\"'")
#: 扩窗时的「可断开」位置：标点 + 常见虚词/连接词。
#: 🔴 仓里没有分词器 ⇒ 不去猜词边界，只保证**不从一个词的半截开始**
#:    （旧实现固定左扩 6 字，截出过「务并支付少量佣金」——「任务」被劈开）。
_SNAP_CHARS = _BREAK_CHARS | frozenset(
    "并后即又再可就则而要需向于以对为其是和与及从由被让给使称")
#: 句首的主语/套话：标题要的是**手法**，不带头。剥完仍短于 6 字就留着（别剥成残句）。
_PHRASE_PREFIXES = ("犯罪嫌疑人", "嫌疑人", "被害人", "事主", "报案人",
                    "经查", "当日", "当晚", "近日")
#: 标题尾部不收的残片（切在虚词上会读成半句）。
_TAIL_NOISE = "的了等和与及并或以为、"
#: 超长时必须截断时可以「切在它后面」的字（标点 + 常见动词后缀）。
_CLIP_CHARS = _BREAK_CHARS | frozenset("了着过")


def _clip_phrase(phrase: str) -> str:
    """超 15 字 ⇒ 退到最近一个可切点（⛔ 硬切在第 15 个字上，会切出半截词）。"""
    if len(phrase) <= TITLE_MAX:
        return phrase
    for i in range(TITLE_MAX, 7, -1):
        if phrase[i - 1] in _CLIP_CHARS:
            return phrase[:i].rstrip(_TAIL_NOISE)
    return phrase[:TITLE_MAX].rstrip(_TAIL_NOISE)


def _candidate_phrase(body: str, pos: int, tok_len: int) -> str:
    """以 `pos` 处的手法词为中心，向左找最近的断点、向右扩到下一个断点。

    🔴 **找不到断点就不硬切**：左⇒从手法词本身开始；右⇒不扩。宁可短，也
    ⛔ 截出「务并支付少量佣金」这类半截词（没有分词器就别假装知道词边界）。
    """
    start = pos
    limit = max(0, pos - 6)
    probe = pos
    while probe > limit and body[probe - 1] not in _SNAP_CHARS:
        probe -= 1
    if probe > limit:          # 6 字内找到了可断点 ⇒ 从它后面开始
        start = probe
    end = pos + tok_len
    limit_end = min(len(body), pos + 14)
    probe = end
    while probe < limit_end and body[probe] not in _SNAP_CHARS:
        probe += 1
    if probe >= len(body) or body[probe] in _SNAP_CHARS:
        end = probe
    return body[start:end].strip("".join(_BREAK_CHARS))


def _method_phrase(text: Any, tokens: list[str]) -> str:
    """从案件原文里按共同手法词截一段 8~15 字的短语作卡片标题。

    ⛔ 这不是模型总结（S2 是纯函数对照组，模型只在 S4 精判里用）：只是
    「定位手法词 → 左右各扩一点、遇可断点停」。在每个手法词各截一段后，
    **挑 8~15 字里最长的那段**（都不够 8 字才用 `·` 接其余手法词），
    ⛔ 补形容词/编主语。
    """
    body = " ".join(str(text or "").split())
    if not body or not tokens:
        return ""
    candidates: list[str] = []
    for tok in sorted({str(t) for t in tokens if t}, key=len, reverse=True):
        pos = body.find(tok)
        if pos < 0:
            continue
        phrase = _candidate_phrase(body, pos, len(tok))
        if phrase:
            candidates.append(phrase)
    if not candidates:
        return ""
    in_range = [p for p in candidates if 8 <= len(p) <= TITLE_MAX]
    # 14~15 字的多半是「差一点就切在标点上」的残段 ⇒ 有 8~13 字的就先不用它们。
    preferred = [p for p in in_range if len(p) <= 13] or in_range
    # 再偏好「含 ≥2 个共同手法词」的那段（更像手法而不是事件），最后才比长度。
    two_plus = [p for p in preferred
                if sum(1 for t in tokens if str(t) and str(t) in p) >= 2]
    phrase = max(two_plus or preferred or candidates, key=len)
    stripped = True
    while stripped:
        stripped = False
        for prefix in sorted(_PHRASE_PREFIXES, key=len, reverse=True):
            if phrase.startswith(prefix) and len(phrase) - len(prefix) >= 6:
                phrase = phrase[len(prefix):].strip()
                stripped = True
                break
    phrase = _clip_phrase(phrase.rstrip(_TAIL_NOISE))
    for tok in tokens:
        if len(phrase) >= 10:
            break
        tok = str(tok or "")
        if tok and tok not in phrase and len(phrase) + 1 + len(tok) <= TITLE_MAX:
            phrase += "·" + tok
    return phrase


def _case_sort(case: dict):
    ht = case.get("happen_time")
    # datetime.min 只是「无时间」的排序哨兵，不参与时间计算（naive 是本模块约定）。
    return (ht is None, ht or datetime.min, _sort_key(case.get("case_id")))  # noqa: DTZ901


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _dim_mean(values: list[float | None]) -> tuple[float | None, float]:
    """可缺席维度的均值 ⇒ `(均值, 覆盖率)`；全缺 ⇒ `(None, 0.0)`。

    🔴 **`None` 不是 0 分**：金额没录 ≠ 金额不相似。全缺返回 `None`，前端画
    「缺数据」而不是一根 0% 的条；部分缺只对**有数据的边**求均值，并把覆盖率
    一起给出去（10 对里只有 1 对可比时不假装这是全簇结论）。
    """
    present = [float(v) for v in values if v is not None]
    if not present:
        return None, 0.0
    return sum(present) / len(present), len(present) / len(values)


def _std(values: list[float]) -> float:
    if not values:
        return 0.0
    m = _mean(values)
    return math.sqrt(sum((v - m) ** 2 for v in values) / len(values))


#: 🆕 v7 输出侧簇凝聚校验（冷启动口径；标定后改这里必须升版本）。
CLUSTER_MIN_AVG = 0.60
CLUSTER_MAX_CHAIN = 3


def longest_chain(members: Iterable[Any], edges: Iterable[dict]) -> int:
    """簇内最长跳数（图直径）。仅用于标记，⛔ 反过来改聚类。"""
    member_set = set(members)
    adjacency: dict[Any, set[Any]] = {cid: set() for cid in member_set}
    for edge in edges:
        lo, hi = edge.get("from"), edge.get("to")
        if lo in member_set and hi in member_set:
            adjacency[lo].add(hi)
            adjacency[hi].add(lo)
    best = 0
    for start in adjacency:
        dist = {start: 0}
        queue = deque([start])
        while queue:
            current = queue.popleft()
            for neighbor in adjacency[current]:
                if neighbor not in dist:
                    dist[neighbor] = dist[current] + 1
                    queue.append(neighbor)
        if dist:
            best = max(best, max(dist.values()))
    return best


def _dedupe(cases: Iterable[dict]) -> list[dict]:
    out: list[dict] = []
    seen: set[Any] = set()
    for case in cases:
        cid = case.get("case_id")
        if cid is None:
            raise ValueError("build_candidates 的每起案件都需要 case_id")
        if cid in seen:
            raise ValueError(f"build_candidates 收到重复 case_id：{cid}")
        seen.add(cid)
        out.append(case)
    return out


def _shared_escape(a: dict, b: dict,
                   mapping: dict[str, str] | None) -> list[str]:
    """共享的强标识 kind；只认映射里声明的 kind，⛔ 任意共享字段都放行。"""
    if not mapping:
        return []
    ia = a.get("identifiers") or {}
    ib = b.get("identifiers") or {}
    shared = []
    for kind in mapping:
        left = {str(x) for x in (ia.get(kind) or ()) if str(x)}
        right = {str(x) for x in (ib.get(kind) or ()) if str(x)}
        if left & right:
            shared.append(str(kind))
    return shared


def build_candidates(
    cases: Iterable[dict],
    *,
    weights: dict[str, float] | None = None,
    eps: float = _SPEC.eps,
    min_pts: int = _SPEC.min_pts,
    max_days: int = _SPEC.max_days,
    max_space_km: float | None = _SPEC.max_space_km,
    space_mode: str = "radius",
    type_gate_mode: str = "same_raw",
    transitions: dict[str, Any] | None = None,
    enforce_min_coverage: bool = False,
    escape_enabled: bool = False,
    escape_identifiers: dict[str, str] | None = None,
    max_pairs_per_case: int | None = _SPEC.max_pairs_per_case,
    max_clusters: int | None = MAX_CLUSTERS,
    dimensions: tuple[str, ...] | None = None,
    edges_override: Iterable[dict] | None = None,
    text_guard: bool = False,
    text_guard_min: float = 0.55,
    edges_only: bool = False,
) -> dict:
    """纯函数入口。`cases` 是 `similarity_features.extract_features()` 的输出。

    `dimensions`：由领域包 spec 声明的维度（缺省 = `v1` 四维，**逐字节与历史一致**）。
    `edges_override`：给一批**已判定/已筛过**的边（每项至少含
    `from/to/score/dims`），跳过打分与 `eps` 过滤，直接聚簇。
    S4 精判后的重聚类走这里，⛔ 另写一套聚簇逻辑（两份必然漂移）。
    """
    dims = dimensions_of(dimensions) if dimensions else DIMENSIONS
    w = normalize_weights(weights or _SPEC.weights, dimensions=dims)
    if not (0.0 <= eps <= 1.0):
        raise ValueError("eps 必须在 [0,1]")
    if min_pts < 1:
        raise ValueError("min_pts 必须 >= 1")
    if max_pairs_per_case is not None and max_pairs_per_case < 1:
        raise ValueError("max_pairs_per_case 必须 >= 1 或 None")
    items = _dedupe(cases)

    by_id: dict[Any, dict] = {c["case_id"]: c for c in items}
    escaped_edges = 0
    escape_kind_counts: Counter[str] = Counter()
    if edges_override is not None:
        edges: dict[tuple, dict] = {}
        for edge in edges_override:
            lo, hi = sorted((edge["from"], edge["to"]), key=_sort_key)
            item = dict(edge)
            # 覆盖边可能只带最小字段（from/to/score/dims）；下游聚合要共享词与文本模式。
            item.setdefault("dims", {})
            item.setdefault("shared_terms", [])
            item.setdefault("text_mode", "")
            edges[(lo, hi)] = item
    else:
        groups: dict[tuple, list[dict]] = {}
        for case in items:
            # 🔴 开启空间门时**不能先按区县分组**：坐标允许跨区县（相邻辖区 3 km 内），
            # 分组会在 `eligible()` 之前就把这种对子丢掉。无空间门时才按区县收敛。
            # 🔴 B1：类型 key 必须与 `eligible()` 共用 `case_type_key`；只改一处
            #    ⇒ 跨子类对子在预分组阶段就被静默丢掉。
            tkey = case_type_key(case, type_gate_mode)
            # 🔴 只有 `district` 模式能先按区县收敛；`off`/`radius` 都不能
            #    （radius 允许跨区县 3km；off 根本不看空间）。
            # 🔴 逃生通道开启时⛔ 按区县/时间提前收敛：共享标识可能跨辖区，
            #    预分组/break 会把它们静默丢掉，`eligible(escaped=True)` 永远走不到。
            if escape_enabled or str(space_mode or "radius") != "district":
                key = (tkey,)
            else:
                key = (tkey, case.get("district") or "")
            groups.setdefault(key, []).append(case)

        edges = {}
        for group_cases in groups.values():
            ordered = sorted(group_cases, key=_case_sort)
            for i, a in enumerate(ordered):
                for b in ordered[i + 1:]:
                    ha, hb = a.get("happen_time"), b.get("happen_time")
                    # 🔴 `max_days=0` = 不限：不能 break，否则同一批案件被当成
                    #    「超过 0 天」全部跳过（0 是合法值，不是「没配」）。
                    if (not escape_enabled and max_days
                            and ha is not None and hb is not None
                            and abs((hb - ha).total_seconds()) > max_days * 86400):
                        break
                    shared_escape = (_shared_escape(
                        a, b, escape_identifiers) if escape_enabled else [])
                    escaped = bool(shared_escape)
                    if not eligible(a, b, max_days=max_days,
                                    max_space_km=max_space_km,
                                    space_mode=space_mode,
                                    type_gate_mode=type_gate_mode,
                                    transitions=transitions,
                                    escaped=escaped):
                        continue
                    # 🔴 当前打分维**不消费** phone/account/card/device：
                    #    actor 是角色集合、property 是金额量级。此时把映射槽位
                    #    归零不会消除双计，只会无故删掉无关证据 ⇒ 先不归零。
                    #    等以后有真正的“账号/卡号维”再启用。
                    zeroed: tuple[str, ...] = ()
                    scored = pair_score(
                        a, b, weights=w, dimensions=dims,
                        enforce_min_coverage=enforce_min_coverage,
                        zero_dimensions=zeroed,
                        text_guard=text_guard,
                        text_guard_min=text_guard_min)
                    # 🆕 v7：参与维不足门槛 ⇒ 不可比，⛔ 靠重归一硬凑一条边。
                    if not scored["comparable"]:
                        continue
                    if scored["score"] < eps:
                        continue
                    lo, hi = sorted((a["case_id"], b["case_id"]), key=_sort_key)
                    edges[(lo, hi)] = {
                        "from": lo, "to": hi,
                        "score": scored["score"],
                        "dims": scored["dims"],
                        "contribution": scored["contribution"],
                        # 🆕 v2：这条边哪些维没算（缺数据）、归一后实际用掉的权重。
                        "absent": scored["absent"],
                        "weight_used": scored["weight_used"],
                        "shared_terms": scored["shared_terms"],
                        "same_street": scored["same_street"],
                        "time_gap_days": scored["time_gap_days"],
                        "text_mode": scored["text_mode"],
                        "text_guard_ok": scored["text_guard_ok"],
                        "text_guard_score": scored["text_guard_score"],
                        "distance_km": scored["distance_km"],
                        "spatial_mode": scored["spatial_mode"],
                        # 🆕 逃生通道：命中的标识只回**类型**，⛔ 原号码/卡号。
                        "escaped": escaped,
                        "escape_kinds": list(shared_escape),
                        "zeroed_dimensions": list(zeroed),
                    }
                    if escaped:
                        escaped_edges += 1
                        escape_kind_counts.update(shared_escape)

        if max_pairs_per_case is not None:
            per_node: dict[Any, list[tuple[Any, float]]] = {}
            for (lo, hi), edge in edges.items():
                per_node.setdefault(lo, []).append((hi, edge["score"]))
                per_node.setdefault(hi, []).append((lo, edge["score"]))
            keep: set[tuple] = set()
            for node, nbrs in per_node.items():
                nbrs.sort(key=lambda pair: (-pair[1], _sort_key(pair[0])))
                for other, _score in nbrs[:max_pairs_per_case]:
                    keep.add(tuple(sorted((node, other), key=_sort_key)))
            edges = {key: edges[key] for key in edges if key in keep}

    if edges_only:
        # 🆕 S4 兜底：第一遍只拿边（含 eps 附近），精判后再用 edges_override 聚簇。
        return {
            "edges": sorted(edges.values(),
                            key=lambda e: (_sort_key(e["from"]),
                                           _sort_key(e["to"]))),
            "case_count": len(items), "edge_count": len(edges),
        }

    adjacency: dict[Any, set[Any]] = {cid: set() for cid in by_id}
    for lo, hi in edges:
        adjacency.setdefault(lo, set()).add(hi)
        adjacency.setdefault(hi, set()).add(lo)
    result = dbscan(adjacency, min_pts=min_pts)

    clusters: list[dict] = []
    for members in result.clusters:
        member_set = set(members)
        internal = [edge for edge in edges.values()
                    if edge["from"] in member_set and edge["to"] in member_set]
        scores = [edge["score"] for edge in internal]
        confidence = _mean(scores)
        std = _std(scores)
        cohesion = max(0.0, min(1.0, 1.0 - (std / confidence))) if confidence > 0 else 0.0
        chain = longest_chain(members, internal)
        cohesion_ok = (confidence >= CLUSTER_MIN_AVG
                       and chain <= CLUSTER_MAX_CHAIN)

        incident: dict[Any, float] = {cid: 0.0 for cid in members}
        for edge in internal:
            incident[edge["from"]] += edge["score"]
            incident[edge["to"]] += edge["score"]
        center = min(members, key=lambda cid: (-incident.get(cid, 0.0),
                                               _sort_key(cid)))
        center_edges = {}
        # 🆕 簇内最强边：成员可能只通过其他成员连进簇，和簇心没有直连边；
        #    界面「相似度」列改为显示它与簇内**任意成员**的最高分，避免整列「—」。
        best_edges: dict[Any, float] = {cid: 0.0 for cid in members}
        for edge in internal:
            if edge["from"] == center:
                center_edges[edge["to"]] = edge["score"]
            elif edge["to"] == center:
                center_edges[edge["from"]] = edge["score"]
            best_edges[edge["from"]] = max(
                best_edges.get(edge["from"], 0.0), edge["score"])
            best_edges[edge["to"]] = max(
                best_edges.get(edge["to"], 0.0), edge["score"])

        # 🔴 `dims[d]` 可能是 `None`（缺数据）⇒ 只对有值的边求均值，并把覆盖率留档。
        # `edges_override` 传进来的旧边没有这一维的键 ⇒ 同样算 absent（没有分就是没有分）。
        dim_stats = {d: _dim_mean([edge["dims"].get(d) for edge in internal])
                     for d in dims}
        dim_means = {d: value for d, (value, _cov) in dim_stats.items()}
        # 卡片标题用「至少两起共有」的手法词（单案里的孤立词不算共同手法）；
        # 时间跨度与辖区同样只从已算好的结构化字段取，⛔ 再扫库。
        token_counts: Counter[str] = Counter()
        phrase_counts: Counter[str] = Counter()
        district_counts: Counter[str] = Counter()
        street_counts: Counter[str] = Counter()
        bucket_counts: Counter[str] = Counter()
        # 案件类型：硬门要求同一类型 ⇒ 通常只有一种；仍按多数取，⛔ 假设「一定唯一」。
        type_counts: Counter[int] = Counter()
        group_counts: Counter[str] = Counter()
        times: list[datetime] = []
        for cid in members:
            case = by_id.get(cid) or {}
            try:
                ctype = int(case.get("case_type") or 0)
            except (TypeError, ValueError):
                ctype = 0
            if ctype > 0:
                type_counts[ctype] += 1
            glabel = str(case.get("type_group_label") or "").strip()
            if glabel:
                group_counts[glabel] += 1
            token_counts.update(
                str(t).strip() for t in (case.get("method_tokens") or ())
                if str(t).strip())
            phrase_counts.update(
                str(p).strip() for p in (case.get("method_phrases") or ())
                if str(p).strip())
            district = str(case.get("district") or "").strip()
            if district:
                district_counts[district] += 1
            street = str(case.get("street") or "").strip()
            if street:
                street_counts[street] += 1
            # `extract_features` 的输出自带 time_bucket；`edges_override` 的调用方
            # 若传了原始案件（只有 happen_time），按同一函数补算，⛔ 自己另写分档。
            bucket = str(case.get("time_bucket") or "").strip()
            if not bucket and case.get("happen_time") is not None:
                bucket = _time_bucket(case["happen_time"])
            if bucket and bucket != "未知":
                bucket_counts[bucket] += 1
            if case.get("happen_time") is not None:
                times.append(case["happen_time"])
        # 🔴 标题只认**至少两起共有**的证据，且排除「银行卡/客服」这类泛词：
        #    泛词会截出「前两次小额充值均有盈利」这种像句子、实则没有共性的标题。
        methods = [term for term, cnt in token_counts.most_common(12)
                   if cnt >= 2 and term not in GENERIC_METHOD_TERMS][:3]
        shared_phrases = [phrase for phrase, cnt in phrase_counts.most_common(4)
                          if cnt >= 2][:2]
        title = " · ".join(shared_phrases)[:24] if shared_phrases else ""
        if not title and methods:
            # 有共同的非泛词：**至少两个**才从簇心原文截短语；只有一个词时
            # 直接列词，⛔ 用一个词去原文截「前两次小额充值均有盈利」这种句子。
            if len(methods) >= 2:
                for cid in [center] + [m for m in sorted(members, key=_sort_key)
                                       if m != center]:
                    title = _method_phrase(
                        (by_id.get(cid) or {}).get("text"), methods)
                    if title:
                        break
            if not title:
                title = " · ".join(methods[:2])
        if not title and len(group_counts) == 1 \
                and sum(group_counts.values()) == len(members):
            # 没有共同短语/手法词 ⇒ 用簇内统一的类型组名，仍比「依据待核」可读。
            title = str(next(iter(group_counts))).strip()[:24]
        if not title:
            # 最后只声明**实际量到的顶层维**；⛔ 再出现「相似依据待核」。
            present = [d for d in dims if dim_means[d] is not None and w[d] > 0]
            top = max(present, key=lambda d: w[d] * dim_means[d]) if present else ""
            fallback = _TITLE_FALLBACK
            if "spacetime" in dims or "property" in dims:
                fallback = {**_TITLE_FALLBACK, **_V7_TITLE_FALLBACK}
            title = fallback.get(top, "同类型案件")
        v7_dims = "spacetime" in dims or "property" in dims
        nodes = [_node(cid) for cid in sorted(members, key=_sort_key)]
        evidence = [
            {
                "key": d,
                "label": (("人员特征" if d == "actor" else "对象")
                          if v7_dims and d in ("actor", "target")
                          else DIM_LABELS.get(d, d)),
                "weight": w[d],
                # 🔴 absent ⇒ `score`/`contribution` 都是 `None`（JSON null），
                # ⛔ 0：前端画「缺数据」，不是一根 0% 的条。
                "score": dim_means[d],
                "contribution": (None if dim_means[d] is None
                                 else w[d] * dim_means[d]),
                "absent": dim_means[d] is None,
                "coverage": round(dim_stats[d][1], 2),
            }
            for d in dims
        ]
        # 🔴 类型纯度：`same_raw` 下簇里出现多个 case_type 说明门/预分组已经漏了，
        #    这是硬缺陷，必须留痕（先标记，⛔ 静默当正常混合簇）。
        type_purity = not (str(type_gate_mode) == "same_raw"
                           and len(type_counts) > 1)
        if not type_purity:
            logger.warning(
                "串并簇类型纯度异常：same_raw 下出现 %s 种 case_type（簇 %s）",
                sorted(type_counts), cluster_id(nodes))
        top_edges = sorted(internal, key=lambda e: (-e["score"],
                                                    _sort_key(e["from"]),
                                                    _sort_key(e["to"])))[:3]
        clusters.append({
            "id": cluster_id(nodes),
            "label": f"手法相似 · {len(members)} 起案件",
            "type": "feature_similar",
            "nodes": nodes,
            "cases": nodes,
            "size": len(members),
            # 案件类型码（前端按 `case_type_dict` 口径翻译；字典没登记就如实写码）。
            "case_type": type_counts.most_common(1)[0][0] if type_counts else 0,
            # 🆕 B1：簇的语义类型组。只有一个组且**全员都有组**才写组名；
            #    多组写「混合类型」，部分缺组留空 —— ⛔ 拿多数码冒充整簇类型。
            "case_types": sorted(type_counts),
            # 🆕 类型纯度检查：same_raw 下必须为 True；False = 门/预分组漏了。
            "type_purity": type_purity,
            "case_type_group": (
                group_counts.most_common(1)[0][0]
                if len(group_counts) == 1
                and sum(group_counts.values()) == len(members)
                else "混合类型" if len(group_counts) > 1 else ""
            ),
            "confidence": confidence,
            "sim_confidence": confidence,
            "min_edge": min(scores) if scores else 0.0,
            "max_edge": max(scores) if scores else 0.0,
            "cohesion": cohesion,
            # 🆕 v7：输出侧校验只**标记**；低凝聚/长链不静默拆簇（拆簇策略待标定）。
            "cohesion_ok": cohesion_ok,
            "longest_chain": chain,
            "member_count": len(members),
            "verdict_coverage": 0.0,
            "members": [
                {
                    "case_id": cid, "node": _node(cid),
                    "edge_to_center": 1.0 if cid == center else center_edges.get(cid, 0.0),
                    # 🆕 与簇内任意成员的最高相似度；界面默认显示这个。
                    "edge_to_cluster": best_edges.get(cid, 0.0),
                    "brief": _member_brief(by_id.get(cid) or {}),
                }
                for cid in sorted(members, key=_sort_key)
            ],
            "center": center,
            "title": title,
            "methods": methods,
            # 🆕 至少两起共有的短语级手法（动词+对象）；卡片标签用。
            "shared_phrases": shared_phrases,
            "districts": [d for d, _cnt in district_counts.most_common(2)],
            "streets": [{"name": d, "count": cnt}
                        for d, cnt in street_counts.most_common(2)],
            "street_count": len(street_counts),
            "time_buckets": [{"name": d, "count": cnt}
                             for d, cnt in bucket_counts.most_common(2)],
            "time_bucket_count": len(bucket_counts),
            "time_from": min(times).strftime("%Y-%m-%d %H:%M") if times else "",
            "time_to": max(times).strftime("%Y-%m-%d %H:%M") if times else "",
            "evidence": evidence,
            "top_edges": [
                {"from": e["from"], "to": e["to"], "score": e["score"],
                 "dims": e["dims"], "shared_terms": e["shared_terms"]}
                for e in top_edges
            ],
            "text_modes": sorted({e["text_mode"] for e in internal}),
        })

    clustered = {cid for members in result.clusters for cid in members}
    clusters.sort(key=lambda c: (-c["size"], c["id"]))
    total_clusters = len(clusters)
    if max_clusters is not None and max_clusters > 0:
        clusters = clusters[:max_clusters]
    truncated = max(0, total_clusters - len(clusters))

    noise = sorted((cid for cid in by_id if cid not in clustered), key=_sort_key)
    # 本次**每一对都缺**的维（如案件表根本没有金额列）：整维没参与打分。前端/台账
    # 要能说「金额维未参与」，⛔ 把它画成一根 0% 的条（未知 ≠ 不相似）。
    # 没有任何边时不下结论（空集上的 `all` 恒真，会谎报「全都缺」）。
    absent_dims = ([d for d in dims
                    if all(d in (edge.get("absent") or ()) for edge in edges.values())]
                   if edges else [])
    return {
        "clusters": clusters,
        "noise": noise,
        "edges": sorted(edges.values(), key=lambda e: (_sort_key(e["from"]),
                                                       _sort_key(e["to"]))),
        "case_count": len(items),
        "edge_count": len(edges),
        "truncated": truncated,
        "escape": {
            "enabled": escape_enabled,
            "escaped_edges": escaped_edges,
            "kinds": dict(escape_kind_counts),
        },
        "params": {
            # 🆕 口径指纹：簇是**在哪个维度集合、哪组权重下**算出来的。
            # 前端/台账只看 `evidence` 画条，改口径时靠这两项区分「簇变了」与「口径变了」。
            "dimensions": list(dims),
            "absent_dims": absent_dims,
            "weights": w, "eps": eps, "min_pts": min_pts, "max_days": max_days,
            "max_space_km": max_space_km, "space_mode": space_mode,
            "enforce_min_coverage": enforce_min_coverage,
            "text_guard": bool(text_guard),
            "text_guard_min": float(text_guard_min),
            "escape_enabled": escape_enabled,
            "cluster_min_avg": CLUSTER_MIN_AVG,
            "cluster_max_chain": CLUSTER_MAX_CHAIN,
            "max_pairs_per_case": max_pairs_per_case,
            "max_clusters": max_clusters,
        },
    }


def cluster_from_edges(cases: Iterable[dict], edges: Iterable[dict], *,
                       weights: dict[str, float] | None = None,
                       dimensions: tuple[str, ...] | None = None,
                       min_pts: int = _SPEC.min_pts,
                       max_clusters: int | None = MAX_CLUSTERS) -> dict:
    """拿一批**已判定**的边重新聚簇（S4 → DBSCAN 的接缝）。

    ⚠️ 聚簇入口与 `build_candidates` 共用同一段代码，⛔ 在调用方另算连通分量 ——
    否则 S2 基线与 S4 路线的簇口径会静默不同。`uncertain` 边由调用方剔除后再传；
    本函数只负责「给定边 → 簇/噪声」。
    """
    return build_candidates(cases, weights=weights, dimensions=dimensions,
                            min_pts=min_pts, max_clusters=max_clusters,
                            max_pairs_per_case=None, edges_override=edges)


def candidate_edges(cases: Iterable[dict], *, top_n: int | None = 5,
                    weights: dict[str, float] | None = None,
                    dimensions: tuple[str, ...] | None = None,
                    max_days: int = _SPEC.max_days,
                    max_space_km: float | None = _SPEC.max_space_km) -> dict:
    """高召回候选边（S4 的输入）：**不套用聚簇 eps**，每案只留分数最高的 N 对。

    为什么不用 `eps`：v2 演示集的跨阶段对是 0.63~0.67，低于聚簇阈值 0.70；
    若候选取同一阈值，LLM 永远看不到这些对 ⇒ 增量恒为 0。`eps` 只属于 S2 对照组。
    """
    if top_n is not None and top_n < 1:
        raise ValueError("top_n 必须 >= 1 或 None")
    out = build_candidates(cases, weights=weights, dimensions=dimensions,
                           eps=0.0, max_days=max_days,
                           max_space_km=max_space_km, max_pairs_per_case=top_n)
    return {"edges": out["edges"], "case_count": out["case_count"],
            "edge_count": out["edge_count"],
            "params": {"top_n": top_n, "max_days": max_days,
                       "max_space_km": max_space_km,
                       "weights": out["params"]["weights"]}}
