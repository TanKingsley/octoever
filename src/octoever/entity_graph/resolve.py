"""实体归一（E7）：在**结果图**里找「两个节点其实是同一个人」的候选对。

## 判据（v1，刻意保守）

| 规则 | 判等 | 为什么 |
|---|---|---|
| `id_card` | 两侧证件号归一后完全一致 | 最强身份键 |
| `phone` | 两侧手机号**有交集** | 号码列是逗号拼接的多值；🔴 两侧证件号都存在且不同 ⇒ **否决**（一家人共用号码比"同一人"常见） |
| `name_birth` | 姓名 + 出生日期都一致 | 证件号缺失时的兜底 |

三条共同的硬闸：
- **空 vs 空永不算命中**——演示库里大量空证件号，按"相等"处理会把半张图连成一个人；
- **证件号冲突否决一切**（除 `id_card` 规则本身）——一侧是 `110…`、另一侧是 `330…`，
  即使号码相同也不报"同一人"（可能只是共用号码）；
- **只出候选**：⛔ 不合并节点、不改图、不改计数 —— 归一错了比不做更糟，
  必须人工确认（确认/驳回的留痕在 `entity_graph_merges`）。

## 三条红线

1. **只读**：取数走 `gates.run_step`（单语句 + 只读 + ACL 列检查 + 成本闸 + RLS + 出口裁列），
   ⛔ 不是自己 `executor.execute`。
2. **确定性**：给定图 + 库，候选一定一样；⛔ 不调模型、不猜。
3. **三态**：`evaluated=false`（没跑：开关关/被闸门拒/无数据源）≠「跑了但 0 个候选」。

## 隐私

候选里**只有字段名与规则**，⛔ 不下发任何证件号/号码原文 —— 界面上"证件号相同"
就够人工判断了，把原文回传只会多一处泄露面。
"""

from __future__ import annotations

import hashlib
import logging
import re
from typing import Any

from .domain_pack import MergeRule, MergeSource

logger = logging.getLogger(__name__)

__all__ = [
    "CHUNK",
    "candidate_id",
    "MAX_CANDIDATES",
    "MAX_CHUNKS",
    "definitions",
    "evaluate",
    "id_card_conflict",
    "judge",
    "match",
    "match_rows",
    "not_evaluated",
    "render_sql",
    "same_field",
]

#: 一次最多查多少个节点 id（分批），以及最多几批。🔴 超出**如实上报**，⛔ 静默截断。
CHUNK = 200
MAX_CHUNKS = 8

#: 一次最多报多少个候选对（阅读与人工确认的上限）。超出的记 `truncated`。
MAX_CANDIDATES = 50

#: 号码列可能用的多值分隔符（演示库是逗号；真实库见过斜杠与顿号）。
_PHONE_SPLIT = re.compile(r"[,，;；、/\s]+")

#: 出生日期只取日期部分（`datetime` / 字符串都可能带时间）。
_DATE_HEAD = re.compile(r"^(\d{4}-\d{1,2}-\d{1,2})")


def _text(value: Any) -> str:
    """空值统一成空串（`None` / `NaN` / 空白都算没有）。"""
    if value is None:
        return ""
    s = str(value).strip()
    return "" if s.lower() in ("nan", "none", "null") else s


def _norm_id_card(value: Any) -> str:
    return re.sub(r"[\s\-]", "", _text(value)).upper()


def _norm_name(value: Any) -> str:
    return re.sub(r"[\s　]", "", _text(value))


def _norm_birth(value: Any) -> str:
    s = _text(value).replace("/", "-")
    m = _DATE_HEAD.match(s)
    if not m:
        return s
    parts = m.group(1).split("-")
    return "-".join([parts[0], parts[1].zfill(2), parts[2].zfill(2)])


def _norm_phone_set(value: Any) -> set[str]:
    """拆多值号码并归一（去 `+86` / `0086` / 分隔符）。空值 ⇒ 空集合。"""
    from .vocab import normalize_id

    out: set[str] = set()
    for part in _PHONE_SPLIT.split(_text(value)):
        if not part:
            continue
        v = normalize_id("phone", part)
        if v:
            out.add(v)
    return out


def _norm(field: str, value: Any) -> Any:
    if field == "id_card":
        return _norm_id_card(value)
    if field == "phone":
        return _norm_phone_set(value)
    if field == "name":
        return _norm_name(value)
    if field == "birth":
        return _norm_birth(value)
    return _text(value)


def same_field(field: str, a: Any, b: Any) -> bool:
    """单字段判等。🔴 任一侧为空 ⇒ `False`（空 vs 空不算命中）。"""
    va, vb = _norm(field, a), _norm(field, b)
    if field == "phone":
        return bool(va) and bool(vb) and bool(set(va) & set(vb))
    return bool(va) and bool(vb) and va == vb


def id_card_conflict(row_a: dict, row_b: dict) -> bool:
    """两侧证件号都存在且不同 ⇒ `True`（号码/姓名命中的否决闸）。"""
    a, b = _norm_id_card(row_a.get("id_card")), _norm_id_card(row_b.get("id_card"))
    return bool(a) and bool(b) and a != b


def match(rule: MergeRule, row_a: dict, row_b: dict, *,
          fields: tuple[str, ...] = ()) -> str:
    """判一条规则：`match` / `no` / `na`（字段不全，不适用） / `conflict`（被证件号否决）。

    `fields` 是数据来源实际有的字段；缺任何一个 ⇒ `na` —— 不适用 ≠ 不相等。
    """
    if fields and not all(f in fields for f in rule.fields):
        return "na"
    if rule.key == "id_card":
        return "match" if all(same_field(f, row_a.get(f), row_b.get(f))
                              for f in rule.fields) else "no"
    hit = all(same_field(f, row_a.get(f), row_b.get(f)) for f in rule.fields)
    if not hit:
        return "no"
    return "conflict" if id_card_conflict(row_a, row_b) else "match"


def judge(rule: MergeRule, row_a: dict, row_b: dict, *,
          fields: tuple[str, ...] = ()) -> bool:
    """只关心"是不是候选"的便捷入口（`conflict` / `na` 都算否）。"""
    return match(rule, row_a, row_b, fields=fields) == "match"


def render_sql(source: MergeSource, ids: list[int]) -> str:
    """渲染取数 SQL。🔴 id 只接受纯整数 —— 不是数字的节点 id 根本查不到东西，跳过。"""
    literal = ", ".join(str(int(i)) for i in ids)
    return source.sql.format(ids=literal)


def definitions(rules: tuple[MergeRule, ...]) -> list[dict]:
    """给界面用的规则口径（⛔ 不下发 SQL / 表名：那是平台口径）。"""
    return [{"key": r.key, "label": r.label, "fields": list(r.fields),
             "note": r.note} for r in rules]


def not_evaluated(reason: str) -> dict:
    """没判时的空结果。🔴 `evaluated=false` 与「判了 0 个候选」形状同、语义反。"""
    return {"defs": [], "candidates": [], "evaluated": False,
            "skipped": [{"key": "", "reason": reason}], "guards": [],
            "truncated": 0}


def _ok(state: str) -> bool:
    return state in ("ok", "empty", "truncated")


def candidate_id(node_ids: list[str], rule_key: str) -> str:
    """候选对 + 规则的稳定 id（服务端重算 ⇒ 前端伪造的 id 对不上）。"""
    digest = hashlib.sha1(
        ("|".join(sorted(node_ids)) + "#" + rule_key).encode()).hexdigest()[:8]
    return f"merge:{digest}"


def _row_id(node_id: str) -> int | None:
    """`suspect:123` → `123`。非数字（模型自己编的 id）⇒ `None`。"""
    tail = node_id.split(":", 1)[1] if ":" in node_id else node_id
    try:
        return int(float(tail))
    except (TypeError, ValueError):
        return None


def evaluate(rules: tuple[MergeRule, ...], sources: tuple[MergeSource, ...],
             nodes: list[dict], *, gate_ctx: Any) -> dict:
    """返回 `{"defs", "candidates", "evaluated", "skipped", "guards", "truncated"}`。

    - `candidates`：`[{id, node_ids, type, rule, label, fields, note}]`，按规则优先级排序；
    - `skipped`：分批超限 / 闸门拒 / 非数字节点 id 的**如实说明**；
    - `guards`：被"证件号冲突"否决掉的命中数（按规则汇总）——
      🔴 否决 ≠ 没判：界面要能说"号码相同但证件号不同，已降级"。
    """
    out: dict = {"defs": definitions(rules), "candidates": [], "evaluated": False,
                 "skipped": [], "guards": [], "truncated": 0}
    if not rules:
        out["skipped"].append({"key": "", "reason": "本领域包没有归一规则"})
        return out
    if not sources:
        out["skipped"].append({"key": "", "reason": "本领域包没有归一数据源"})
        return out
    executor = getattr(gate_ctx, "executor", None) if gate_ctx is not None else None
    if executor is None:
        out["skipped"].append({"key": "", "reason": "执行器未配置，本次未判实体归一"})
        return out

    by_type: dict[str, list[str]] = {}
    for n in nodes:
        by_type.setdefault(str(n.get("type") or ""), []).append(str(n.get("id") or ""))

    from .gates import run_step
    from .step import Step

    rows_by_type: dict[str, dict[str, dict]] = {}
    fields_by_type: dict[str, set[str]] = {}
    ran = False
    for idx, source in enumerate(sources):
        node_ids = sorted({i for i in by_type.get(source.node_type, []) if i})
        if not node_ids:
            continue
        # 🔴 每个节点 id 的后半段必须是整数；不是的**不可能**是库里的行，跳过并上报。
        id_map: dict[int, list[str]] = {}
        for nid in node_ids:
            row_id = _row_id(nid)
            if row_id is None:
                out["skipped"].append({
                    "key": source.node_type,
                    "reason": f"节点 id 不是数据库主键（{nid[:40]}），未查",
                })
                continue
            id_map.setdefault(row_id, []).append(nid)
        ids = sorted(id_map)
        if not ids:
            continue
        chunks = [ids[i:i + CHUNK] for i in range(0, len(ids), CHUNK)]
        if len(chunks) > MAX_CHUNKS:
            out["skipped"].append({
                "key": source.node_type,
                "reason": f"本次图里有 {len(ids)} 个{source.node_type}节点，"
                          f"只查了前 {CHUNK * MAX_CHUNKS} 个",
            })
            chunks = chunks[:MAX_CHUNKS]
        for chunk in chunks:
            sql = render_sql(source, chunk)
            outcome = run_step(
                # 🔴 step_id 用另一段负数：标签用 -1-index，这里不能撞（同一次运行都跑）。
                Step(purpose=f"归一·{source.node_type}", sql=sql, params={}),
                gate_ctx, step_id=-100 - idx)
            if not _ok(outcome.state):
                out["skipped"].append({
                    "key": source.node_type,
                    "reason": f"取身份字段失败：{outcome.message or outcome.state}",
                    "code": outcome.code or outcome.state,
                })
                break
            ran = True
            bucket = rows_by_type.setdefault(source.node_type, {})
            for row in outcome.rows:
                rid = _row_id(str(row.get("node_id") or ""))
                if rid is None:
                    continue
                row_data = {f: row.get(f) for f in source.fields}
                for nid in id_map.get(rid, ()):
                    bucket[nid] = row_data
            fields_by_type.setdefault(source.node_type, set()).update(source.fields)

    out["evaluated"] = ran
    if not ran:
        return out

    judged = match_rows(rules, rows_by_type, fields_by_type=fields_by_type)
    out["candidates"] = judged["candidates"]
    out["guards"] = judged["guards"]
    out["truncated"] = judged["truncated"]
    if out["truncated"]:
        out["skipped"].append({
            "key": "", "reason": f"候选超过 {MAX_CANDIDATES} 对，只报了前 "
                                 f"{MAX_CANDIDATES} 对（另有 {out['truncated']} 对未报）",
        })
    return out


def match_rows(rules: tuple[MergeRule, ...],
               rows_by_type: dict[str, dict[str, dict]], *,
               fields_by_type: dict[str, set[str]] | None = None) -> dict:
    """纯函数：在一批已取回的行上比对。**生产与 `--verify` 共用这一份**。

    `rows_by_type`：`{node_type: {node_id: row}}`（row 的键是字段名）。
    🔴 **每对最多一个候选**，规则按声明顺序取第一条命中的（证件号 > 号码 > 姓名+生日）；
    没有任何规则命中、但有规则因证件号冲突被否决 ⇒ 记一条 `guards`（否决 ≠ 没判）。
    这样同一对不会因为"三条都相等"报三次，人工确认列表也不会重复。
    """
    order = {r.key: i for i, r in enumerate(rules)}
    candidates: list[dict] = []
    guards: dict[str, int] = {}
    truncated = 0
    for ntype, bucket in rows_by_type.items():
        fields = tuple(sorted((fields_by_type or {}).get(ntype, ())))
        ids = sorted(bucket)
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                hit: MergeRule | None = None
                veto: str = ""
                for rule in rules:
                    status = match(rule, bucket[a], bucket[b], fields=fields)
                    if status == "match":
                        hit = rule
                        break
                    if status == "conflict" and not veto:
                        veto = rule.key
                if hit is None:
                    if veto:
                        guards[veto] = guards.get(veto, 0) + 1
                    continue
                if len(candidates) >= MAX_CANDIDATES:
                    truncated += 1
                    continue
                pair = sorted([a, b])
                candidates.append({
                    "id": candidate_id(pair, hit.key),
                    "node_ids": pair,
                    "type": pair[0].split(":", 1)[0] if ":" in pair[0] else "",
                    "rule": hit.key, "label": hit.label,
                    "fields": list(hit.fields), "note": hit.note,
                })
    candidates.sort(key=lambda c: (order.get(c["rule"], 99), c["node_ids"]))
    by_key = {r.key: r for r in rules}
    return {
        "candidates": candidates,
        "guards": [{"key": k, "label": by_key[k].label, "count": n,
                    "reason": "两侧证件号都存在且不同，降级为关联（不报同一人）"}
                   for k, n in sorted(guards.items(), key=lambda kv: order.get(kv[0], 99))],
        "truncated": truncated,
    }
