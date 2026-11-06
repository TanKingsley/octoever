"""计划绑定的**稳定引用**与**口径漂移**（批 7）。

两件事，都是"无人值守时才炸"的那一类：

## 1. 绑定按名字 → 按 id

`POST /metrics/query` 的解析是 **id 或名字都收**（`api/routes_metrics.py`），
于是"名字"看起来能用，直到有人把指标改名：

* 改名的后果一：定时报告从下一期开始静默变「缺数据」（至少看得见）；
* 后果二（更坏）：有人**新建了一个同名指标** ⇒ 报告照常生成、数字全换了、
  **文档上完全看不出来**。

⇒ 保存计划时把名字解析成 `Metric.id` 后再落库。执行器本来就认 id，运行期一行不用改。
⚠️ 解析不到的**原样保留**（不 400）：计划可以先于指标存在，而"存不下来"比
"绑了一个暂时不存在的名字"更糟。但解析不到的名字**必须回给调用方**
（`unresolved`）并写进审计 —— 静默保住一个错名字，正是这个模块要消灭的东西。

## 2. 口径快照 → 漂移提示

保存计划时留一份 `{slot: {id, name, expr, default_table}}` 快照；每次运行逐槽位比对。
定义被改过 ⇒ 同一份计划两期数字不同，而报告**看起来完全正常**（这不是"哪个数错了"，
是"这一期和上一期不是同一把尺子"）。⇒ 必须写在报告正文第一屏，⛔ 不能只进日志。

⚠️ 快照取代不了 `report_runs` 里逐槽位的 `sql` 证据：那个是**这一次实际跑了什么**，
快照只说**保存时承诺的是什么**。两者互不替代。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

#: 快照里比对的字段。🔴 只比**影响数字**的：口径（`source_kind` + `expr` / `sql_text`）
#: 与取数表（`default_table`）。
#: 别名/分类/描述改了不影响算出来的数，报"口径变更"就是噪音 —— 噪音多了，
#: 真的那次就没人看了。
#: ⚠️ SQL 型指标（`source_kind="sql"`）的 `expr` 恒为空 ⇒ 只比 expr+default_table 等于
#: **这条指标改了 SQL 也永远不报**（两期数字不同、报告看起来完全正常）。
DRIFT_FIELDS = ("source_kind", "expr", "default_table", "sql_text")

#: 漂移判定用的**取值归一**。`source_kind` 在旧快照里没有这个键 —— 直接比会得到
#: `"table" != ""` ⇒ 升级后每一份历史计划都被报成"口径已改"（假警报把真警报淹掉）。
#: 缺键一律读成 `"table"`，与 `semantic/store.py::Metric.from_dict` 同一口径。
_DRIFT_DEFAULTS = {"source_kind": "table"}

#: 反映到报告正文里的漂移条数上限（再多就给一条汇总）。
MAX_DRIFT_LINES = 6


def _norm(name) -> str:
    return str(name or "").strip().casefold()


def _loaded_store(tenant_id: str):
    """语义 store，**并确保已加载**。

    🔴 `ensure_loaded()` 漏了 = `store.metrics` 是**空列表**，而这里不会报错：
    解析结果会变成"一个都解析不到"，快照全是空的 —— 静默、且看起来像"库里本来就没指标"。
    """
    from ..semantic.store import get_semantic_store

    store = get_semantic_store(tenant_id)
    try:
        store.ensure_loaded()
    except Exception as e:  # noqa: BLE001 —— 读不到语义库不该让保存计划失败
        logger.warning(f"[report] 语义库加载失败（绑定解析降级为原样保留）: {e}")
    return store


def _metric_snapshot_one(metric) -> dict:
    return {
        "id": getattr(metric, "id", ""),
        "name": getattr(metric, "name", ""),
        # 口径类型：`"table"`（单表表达式）/ `"sql"`（整条只读 SELECT）
        "source_kind": ((getattr(metric, "source_kind", "") or "").strip().lower()
                        or "table"),
        "expr": (getattr(metric, "expr", "") or "").strip(),
        "default_table": (getattr(metric, "default_table", "") or "").strip(),
        # SQL 型指标的口径正文。表型恒为空串 —— 与 `expr` 对称，互不干扰。
        "sql_text": (getattr(metric, "sql_text", "") or "").strip(),
    }


def _drift_value(field: str, snap: dict) -> str:
    """比对一个字段时的取值（带缺键归一，见 `_DRIFT_DEFAULTS`）。"""
    value = (snap.get(field) or "")
    value = value.strip().lower() if field == "source_kind" else value.strip()
    return value or _DRIFT_DEFAULTS.get(field, "")


def metric_time_columns(tenant_id: str) -> dict[str, str]:
    """`{指标 id: time_column}`（🆕 批 3d：计划统计区间要落到**每个指标自己的**时间列）。

    🔴 空串 = 这个指标**没声明**时间列 ⇒ 区间对它**不生效**（保持它自己的默认口径）。
    给它套一个别的列等于改口径，且报告上看不出来（见 `free_plan.build_spec` 同一条纪律）。
    ⚠️ 与 `resolve_bindings` 共用 `_loaded_store()`：漏 `ensure_loaded()` 时这里会
    返回**空字典**，于是"区间看起来配了、其实一个指标都没收窄"——静默失效。
    """
    store = _loaded_store(tenant_id)
    out: dict[str, str] = {}
    for m in list(getattr(store, "metrics", []) or []):
        mid = str(getattr(m, "id", "") or "")
        if mid:
            out[mid] = (getattr(m, "time_column", "") or "").strip()
    return out


def resolve_bindings(tenant_id: str, bindings: dict | None):
    """把绑定值里的**名字**解析成指标 id，并生成口径快照。

    返回 `(bindings_by_id, unresolved, snapshot)`：

    * `bindings_by_id`：能解析的换 id，解析不到的**原样保留**（形状与旧版一致）；
    * `unresolved`：解析不到的原值（去重、保序）—— 调用方要如实回给用户 / 写审计；
    * `snapshot`：`{slot_key: {id,name,expr,default_table}}`，只含解析到的槽位。

    ⚠️ 已经是合法 id 的值原样保留（向导生成的分项绑定本来就是 id）。
    """
    raw = {str(k): str(v or "").strip() for k, v in (bindings or {}).items()
           if str(v or "").strip()}
    if not raw:
        return {}, [], {}

    store = _loaded_store(tenant_id)
    metrics = list(getattr(store, "metrics", []) or [])
    by_id = {str(getattr(m, "id", "")): m for m in metrics if getattr(m, "id", "")}
    by_name: dict[str, object] = {}
    for m in metrics:
        key = _norm(getattr(m, "name", ""))
        if key and key not in by_name:      # 同名取第一条（`add_metric` 本就同名跳过）
            by_name[key] = m

    out: dict[str, str] = {}
    snapshot: dict = {}
    unresolved: list[str] = []
    for slot, value in raw.items():
        metric = by_id.get(value) or by_name.get(_norm(value))
        if metric is None:
            out[slot] = value
            if value not in unresolved:
                unresolved.append(value)
            continue
        mid = str(getattr(metric, "id", ""))
        out[slot] = mid
        snapshot[slot] = _metric_snapshot_one(metric)
    return out, unresolved, snapshot


def display_bindings(tenant_id: str, bound: dict | None) -> dict:
    """落库形态（指标 id）→ **展示形态（指标名）**，给计划表单的药丸用。

    🔴 不做这一步，界面上就是 `m_7f3a…` 这种 id —— 用户改计划时根本认不出哪颗是什么。
    名字取**当前**的（改名后显示新名，绑定仍然是同一条指标，这才是想要的语义）。
    解析不到的原样返回 id：⛔ 别渲染成空药丸（那会让"这个绑定坏了"看起来像"没绑"）。
    """
    raw = dict(bound or {})
    if not raw:
        return {}
    store = _loaded_store(tenant_id)
    by_id = {str(getattr(m, "id", "")): getattr(m, "name", "")
             for m in (getattr(store, "metrics", []) or []) if getattr(m, "id", "")}
    return {k: (by_id.get(str(v)) or str(v)) for k, v in raw.items()}


def detect_drift(tenant_id: str, snapshot: dict | None) -> list[str]:
    """逐槽位比对**保存计划时**的口径与**现在**的口径，返回人话条目（空 = 没漂）。

    ⚠️ 快照为空（这次改造之前保存的老计划）⇒ 返回空：**没有基线就没有结论**，
    ⛔ 别把它当成"没漂移"写进报告（`未核对` 与 `核对过、没问题` 是两件事）。
    """
    if not snapshot:
        return []
    store = _loaded_store(tenant_id)
    by_id = {str(getattr(m, "id", "")): m for m in (getattr(store, "metrics", []) or [])
             if getattr(m, "id", "")}

    out: list[str] = []
    for slot, saved in snapshot.items():
        if not isinstance(saved, dict):
            continue
        mid = str(saved.get("id") or "")
        name = str(saved.get("name") or mid or "（未命名指标）")
        metric = by_id.get(mid)
        if metric is None:
            # 🔴 指标不在了也是一种漂移：这期必然「缺数据」，而读者需要知道
            # "上一期还有数"这件事，⛔ 别让它看起来像这条口径一直就是空的。
            out.append(f"{slot}（{name}）：指标已不存在")
            continue
        now = _metric_snapshot_one(metric)
        changed = [f for f in DRIFT_FIELDS
                   if _drift_value(f, now) != _drift_value(f, saved)]
        if changed:
            word = "、".join({"expr": "口径表达式", "default_table": "取数表",
                              "source_kind": "口径类型", "sql_text": "SQL 口径"}.get(f, f)
                             for f in changed)
            out.append(f"{slot}（{name}）：{word}已改")
        elif (now.get("name") or "") != (saved.get("name") or ""):
            # 名字变了**不影响数字**（绑定已经是 id）—— 但用户会看见一个新名字，
            # 说一句比不说好；这条**不进**"口径变更"警报（那会让真警报变噪音）。
            logger.info("[report] 指标改名（不影响取数）: %s → %s", saved.get("name"), now.get("name"))
    return out


def drift_block(drift: list[str]) -> str:
    """漂移 → 报告正文**第一屏**那一段。空列表 ⇒ 空串（⛔ 不要写"本期无异常"）。"""
    if not drift:
        return ""
    shown = drift[:MAX_DRIFT_LINES]
    lines = ["⚠️ **口径变更**：本期有几个槽位用的指标定义，与保存这条计划时不同。",
             "本次按**当前**定义计算 —— 两期数字的差异可能来自口径，而不是业务变化。",
             ""]
    lines += [f"- {d}" for d in shown]
    if len(drift) > len(shown):
        lines.append(f"- （另有 {len(drift) - len(shown)} 个槽位同样有变更）")
    return "\n".join(lines) + "\n"


def insert_drift(markdown: str, drift: list[str]) -> str:
    """把漂移块插在**标题行之后、第一章之前**。

    🔴 位置是有理由的：放页脚等于"读完整份才被告知这把尺子换过" ——
    而口径一变，这份报告里**每一个数**都不是上一期那个意思了。
    ⚠️ 只在第一个换行之后插（H1 必须仍是正文第一行：docx 的标题与文件名都取它）。
    """
    block = drift_block(drift)
    if not block:
        return markdown
    head, sep, rest = (markdown or "").partition("\n")
    if not sep:                       # 整份只有一行（没有换行）⇒ 挂在后面即可
        return f"{head}\n\n{block}"
    return f"{head}\n\n{block}\n{rest}"


def binding_signature(report_id: str, version: str, bindings: dict | None) -> str:
    """绑定签名 = 模板 id + 版本 + 绑定哈希（BR-6「上期对比」的唯一前置）。

    ## 为什么必须带绑定哈希

    只看模板 id 会拿「上期绑的是 A 指标」去比「本期绑的是 B 指标」的两列数 ——
    名字对得上、数也能算，而它们根本不是同一件事（同 `detect_drift` 那条：
    两期数字不同时，读者分不清是"数据变了"还是"尺子换了"）。
    模板版本同理：结构改了以后槽位含义可能已经变了。

    ## 形状

    `sha1(模板 id | 版本 | 排序后的绑定)`,小写 40 位。🔴 绑定**先归一**（键值去空白、
    按键排序）再哈希 —— 前端对象顺序不同不该造出两个签名。
    """
    import hashlib
    import json

    items = sorted(
        (str(k).strip(), str(v).strip())
        for k, v in (bindings or {}).items()
        if str(k or "").strip() and str(v or "").strip())
    raw = "|".join((str(report_id or "").strip(), str(version or "").strip(),
                    json.dumps(items, ensure_ascii=False)))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()
