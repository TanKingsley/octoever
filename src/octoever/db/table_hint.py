"""业务说法 → 表：用**库里真实注释**做确定性认表（meta 问答用）。

背景（2026-10-27 报障）：用户问「我想看下受害人里面主要有什么字段」，
系统答的是**嫌疑人**的表。业务说法（受害人 / 嫌疑人 / 涉案银行卡）不是表名，
Python 认不出，只能靠模型从"表概览"里猜；猜错时用户没有任何申诉渠道。

这里的做法不改任何配置、不要求用户维护术语表 —— 注释本来就在库里：
- 词表 = 每张表的表注释 + 每个字段注释里的 2~4 字中文子串；
- 问句里按**最长优先、不重叠**匹配；
- 打分：表注释命中 +3，字段注释每条 +1；**按词的稀有度加权**；
- 只有"最高分 ≥ 阈值 且 领先第二名 ≥ 余量"才定表，否则判不出（交回模型）。

🔴 三条刻在骨子里的纪律：
1. **泛词只降权、不丢弃**。第一版按"出现在 ≥3 张表就丢弃"实现，结果
   「嫌疑人」（4 张表）「受害人」（3 张表）恰好被丢掉 —— 正是最需要的两个词，
   而且失效时安安静静（2026-10-27 离线试算：11/14，失败的三条全是这两类）。
2. **判不出来就返回空**，⛔ 不许"矮子里拔将军"。错一张表比回一屏清单糟得多。
3. **只在这批 tables 里认**（调用方已过列级权限）⇒ 不可见的表既不可能被选中，
   也不可能经由"依据"文案泄出去。
"""

from __future__ import annotations

import re

_CJK_RUN = re.compile(r"[一-龥]+")

#: 词长范围：2 字以下全是噪音（「表」「的」），4 字以上几乎不可能出现在问句里
_MIN_LEN, _MAX_LEN = 2, 4

#: 稀有度权重：出现表越少越可信。
#: ⚠️ 别改成"超过 N 张表就丢弃"—— 见模块头第 1 条。
_W_RARE, _W_MID, _W_COMMON = 1.0, 0.5, 0.25
_RARE_MAX, _MID_MAX = 2, 4

#: 表注释命中 / 每个字段注释命中的分值
_W_TABLE_COMMENT, _W_COLUMN_COMMENT = 3.0, 1.0

#: 定表门槛：最高分与"领先第二名"的余量。两者**同时**满足才定表。
#: 值来自 2026-10-27 离线试算（16/16，含两条反例），问句面变宽后需重新标定。
_MIN_SCORE, _MIN_MARGIN = 3.0, 2.0


def _runs(text: str) -> list[str]:
    return _CJK_RUN.findall(text or "")


def _build_vocab(tables) -> dict[str, set[str]]:
    """{中文片段: {表名}}，只含出现在任意注释里的 2~4 字片段。"""
    vocab: dict[str, set[str]] = {}
    for t in tables:
        texts = [getattr(t, "comment", "") or ""]
        texts += [(c.get("comment") or "") for c in (t.columns or [])]
        for txt in texts:
            for run in _runs(txt):
                for n in range(_MIN_LEN, _MAX_LEN + 1):
                    for i in range(len(run) - n + 1):
                        vocab.setdefault(run[i:i + n], set()).add(t.name)
    return vocab


def _weight(df: int) -> float:
    if df <= _RARE_MAX:
        return _W_RARE
    return _W_MID if df <= _MID_MAX else _W_COMMON


def _match(question: str, vocab: dict[str, set[str]]) -> dict[str, set[str]]:
    """在问句里找词表里的词：**长的优先**，命中后把那段挖掉 ⇒ 不重叠、
    也就不会出现「受害人」命中后「受害」再计一次分。"""
    q = question or ""
    hits: dict[str, set[str]] = {}
    for term in sorted(vocab, key=len, reverse=True):
        if term not in q:
            continue
        start = q.find(term)
        while start >= 0:
            hits.setdefault(term, set()).update(vocab[term])
            q = q[:start] + "\x00" * len(term) + q[start + len(term):]
            start = q.find(term)
    return hits


def resolve_table_by_comment(question: str, tables) -> tuple[str, str]:
    """按库里的注释认表。返回 `(表名, 依据)`；判不出时返回 `("", "")`。"""
    tables = list(tables or [])
    q = question or ""
    if not tables or not _runs(q):
        return "", ""
    vocab = _build_vocab(tables)
    if not vocab:
        return "", ""      # 这个库没写注释 ⇒ 什么都不猜（⛔ 不是"回退到第一张表"）

    hits = _match(q, vocab)
    scores: dict[str, float] = {}
    why: dict[str, list[str]] = {}
    for term, owners in hits.items():
        w = _weight(len(owners))
        for t in tables:
            if t.name not in owners:
                continue
            pts, reasons = 0.0, []
            if term in (getattr(t, "comment", "") or ""):
                pts += _W_TABLE_COMMENT
                reasons.append(f"表注释「{t.comment}」")
            for c in (t.columns or []):
                if term in (c.get("comment") or ""):
                    pts += _W_COLUMN_COMMENT
                    reasons.append(f"字段 {c.get('name')}")
            if pts:
                scores[t.name] = scores.get(t.name, 0.0) + pts * w
                why.setdefault(t.name, []).append(f"「{term}」命中 {', '.join(reasons)}")

    if not scores:
        return "", ""
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    top_name, top_score = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0.0
    if top_score < _MIN_SCORE or top_score - second < _MIN_MARGIN:
        return "", ""
    basis = "；".join(why[top_name])
    return top_name, f"注释认表：{basis}（{top_score:.1f} 分，领先 {top_score - second:.1f}）"
