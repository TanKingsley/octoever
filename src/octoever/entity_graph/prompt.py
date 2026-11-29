"""研判图谱的提示词分块：一次请求的**系统提示** + 每一轮的**回执**。

## 🔴 系统提示在一次请求里逐字节不变

这是前缀缓存纪律（见 `prompt-cache-prefix-order`）：预算、已发现的节点、上一步结果
**都不许进 system**。它们全在回执（Human 消息）里 —— 每轮变化的只有尾部，
system + 词表 + 表结构那一大块可以整块命中缓存。

⇒ `system_prompt()` 的参数只在**请求开始时**求值一次（`runner.run_entity_graph`）。
⛔ 不要把 `depth_left` / `steps_left` / 图摘要塞进来。

## 版本（E4 灰度）

`system_prompt(version=...)` 按版本分派到 `_system_prompt_v1/_v2…`；配置键
`entity_graph_prompt_version` 每次请求读一次，**未知值回落 v1**。`done.prompt_version`
带出的是 `resolve_version()` 的结果（真实生效的版本，不是配置里写的那个）。

## 两段「模型看到什么」

- **表结构**：来自 `SchemaSnapshot`（**已经过列级权限裁剪**）。隐藏列不出现在这里，
  模型猜中列名也会在闸门被拒（并且回报的是「不存在」，不确认它存在）。
- **词表**：`vocab.vocab_lines()` —— 只约束「怎么画」，⛔ 不约束 SQL。
"""

from __future__ import annotations

from typing import Any

from . import vocab

__all__ = [
    "PROMPT_VERSION",
    "VERSIONS",
    "bad_output_feedback",
    "batch_rejected_feedback",
    "graph_digest",
    "initial_message",
    "relations_block",
    "resolve_version",
    "schema_block",
    "step_feedback",
    "system_prompt",
]

_MAX_SCHEMA_TABLES = 60
_MAX_SCHEMA_COLS = 40
#: 表关联只做提示（帮模型写 JOIN），⛔ 不据此编造节点/边；条数上限防止提示词膨胀。
_MAX_JOIN_LINES = 40
_MAX_DIGEST_NODES = 40
_MAX_SAMPLE_ROWS = 5
_MAX_CELL = 80


# ---------------------------------------------------------------- 系统提示


def _node_type_lines() -> list[str]:
    return [f"- {t.key}（{t.label}）：id 形如 `{t.id_prefix}<值>`"
            for t in vocab.node_types()]


def schema_block(schema: Any, *, max_tables: int = _MAX_SCHEMA_TABLES,
                 max_cols: int = _MAX_SCHEMA_COLS) -> str:
    """本次可查的表与列（已裁过列级权限）。降级时**如实说明**，⛔ 不假装没有表。"""
    if getattr(schema, "degraded", None):
        why = (schema.degraded or {}).get("reason") or "unknown"
        return (f"⚠️ 本次未能完整读取表结构（{why}）。表名/列名校验已放宽，"
                "请只写你确知的表与列；拿不准就先查 `SELECT ... LIMIT 1`。")
    names = sorted(schema.table_names)
    if not names:
        return "⚠️ 本次没有可查的表。"
    lines: list[str] = []
    for name in names[:max_tables]:
        cols = sorted(schema.columns.get(name.lower(), set()))
        shown = "、".join(cols[:max_cols])
        if len(cols) > max_cols:
            shown += f" …（共 {len(cols)} 列）"
        lines.append(f"- {name}（{shown}）")
    if len(names) > max_tables:
        lines.append(f"- …（另有 {len(names) - max_tables} 张表未列出）")
    return "\n".join(lines)


def _bare_table(name: str) -> str:
    """`octoever_demo.case_info` / `case_info` → `case_info`。

    🔴 必须取裸名：`SchemaSnapshot.table_names` 存的是 `TableInfo.qualified_name`
    （有库名就是 `db.table`），而语义层的关系写的是裸表名。直接比 ⇒ 一条都对不上，
    关联区块**永远为空且不报错**（实测演示库就是这样）。
    """
    return str(name or "").split(".")[-1].strip().lower()


def _col_of(spec: str) -> tuple[str, str] | None:
    """`case_info.case_type` → `("case_info", "case_type")`。

    容忍 `db.table.col`（取最后两段）。⚠️ 不是「两段就收」：一段（没点的裸列）无法判断
    表，宁可丢掉这条关系，⛔ 也不猜表 —— 猜错会静默多出一个错误的 JOIN 提示。
    """
    parts = [p.strip().strip("`") for p in str(spec or "").split(".") if p.strip()]
    if len(parts) < 2:
        return None
    return parts[-2].lower(), parts[-1].lower()


def relations_block(schema: Any, relations: list[Any] | None, *,
                    max_lines: int = _MAX_JOIN_LINES) -> str:
    """语义层已知的表关联（**只用来写 JOIN**）。

    🔴 为什么必须注入：`case_info.case_type → case_type_dict.type_code` 这种码表 JOIN
    从列名猜不出来 —— 不提示，模型就只能给出「刷单返利」的裸中文，聚合永远是 0 行。
    数据源是语义层（`semantic_relations`，平台/技能包维护），⛔ 不在本模块写死任何一张表。

    🔴 可见性跟着 **schema 那份 ACL 后的快照**走：两端表都在可查范围、且两个列都没被裁
    （`schema.columns` 已经是裁过的可见列），才下发。否则就是把被保护的表/列名写进提示词。
    """
    if not relations or getattr(schema, "degraded", None):
        return ""
    visible_tables = {_bare_table(n) for n in (getattr(schema, "table_names", None) or ())}
    visible_cols: dict[str, set[str]] = {}
    for t, cols in (getattr(schema, "columns", None) or {}).items():
        visible_cols.setdefault(_bare_table(t), set()).update(
            str(c).lower() for c in (cols or ()))
    if not visible_tables:
        return ""

    lines: list[str] = []
    seen: set[tuple[str, str]] = set()
    for rel in relations:
        frm = rel.get("from_col", "") if isinstance(rel, dict) else getattr(rel, "from_col", "")
        to = rel.get("to_col", "") if isinstance(rel, dict) else getattr(rel, "to_col", "")
        desc = rel.get("description", "") if isinstance(rel, dict) else getattr(rel, "description", "")
        a, b = _col_of(frm), _col_of(to)
        if a is None or b is None:
            continue
        if a[0] not in visible_tables or b[0] not in visible_tables:
            continue
        if a[1] not in visible_cols.get(a[0], set()) or b[1] not in visible_cols.get(b[0], set()):
            continue
        key = (str(frm), str(to))
        if key in seen:
            continue
        seen.add(key)
        line = f"- {frm} = {to}"
        if desc:
            line += f"（{desc}）"
        lines.append(line)

    if not lines:
        return ""
    if len(lines) > max_lines:
        lines = lines[:max_lines] + [f"- …（另有 {len(lines) - max_lines} 条未列出）"]
    return ("## 已知表关联（只用来写 JOIN；⛔ 它们不是节点/边，别据此编造实体）\n"
            + "\n".join(lines))


def _system_prompt_v1(*, schema: Any, seeds: list[dict], depth: int, steps: int,
                      dialect: str = "", top_k: int = 10,
                      relations: list[Any] | None = None,
                      max_parallel: int = 0,
                      time_from: str = "", time_to: str = "") -> str:
    """一次请求的系统提示。**参数只在请求开始时求值一次**（见模块 docstring）。

    `max_parallel=0`（默认）⇒ 提示词与未引入并行时**逐字节一致**：并行那一段
    整块不出现（前端/模型的缓存前缀不动）。开启后最多一批 N 步。

    `time_from` / `time_to` 是**提问时**选的时间范围（空 = 不限）：给了才多出一块
    「本次时间范围」，两个都空 ⇒ 与没有这个参数时逐字节一致。
    """
    seed_lines = "\n".join(
        f"- {s.get('id')}（{s.get('type')}）" for s in seeds) or "- （无，按问题里的实体自行确定）"
    k = max(1, int(top_k))
    n = max(0, int(max_parallel))
    joins = relations_block(schema, relations)
    # 🔴 提问时没选时间范围 ⇒ 整块不出现（`parts` 序列与未引入时逐字节相同）。
    time_block = ""
    if time_from or time_to:
        span = (time_from or "不限") + " ~ " + (time_to or "不限")
        time_block = (
            "## 本次时间范围\n\n"
            "本次研判只关心 **" + span + "** 之间发生的事（含端点；只给了一端就按那一端）。\n\n"
            "- 凡是**带时间含义**的边（案件发生 / 受理、转账、通话、入住、上网……），"
            "SQL 里都要加时间谓词；边界值写成占位符 `:t_from` / `:t_to`"
            "（`YYYY-MM-DD` 字符串），并**原样**放进 `params`（键集合仍须与占位符完全相等）。\n"
            "- 只给了一端就只写那一端对应的占位符，⛔ 不要自己补另一端。\n"
            "- 表里没有时间列 ⇒ 在这一步的 `purpose` 里写明「该表无时间列，本步未按时间筛」，"
            "⛔ 不要编造时间列，也不要把编号 / 金额当时间。\n"
            "- 一份结果的时间**全部**落在范围外 ⇒ 它不属于本次研判：换条件重查，"
            "⛔ 别把整段画进图。区间跨过边界的可以留，但要在 `purpose` 里说明"
            "「只是区间重叠」。")
    # 🔴 关闭时整块不出现（`parts` 序列与未引入并行时逐字节相同）。
    parallel = ""
    if n > 0:
        parallel = (
            "## 并行独立步（本次最多一批 " + str(n) + " 步）\n\n"
            "若若干步**互不依赖**（每步的 `ref: node` 只指向**本批之前**已有的节点、"
            "且后一步不使用前一步的结果），可以一次输出一个批次：\n\n"
            '{"steps": [<step 对象>, <step 对象>]}\n\n'
            "- 一批最多 " + str(n) + " 步；批内每一步都遵守下面所有硬规则。\n"
            '- ⛔ 批内任何一步的 `source/target` 写成 {"ref": "node", "id": "..."} 时，'
            "那个 id 必须是**本批开始前**就在图上的 —— 指向同批另一步产出的节点，"
            "**整批都会被拒**。\n"
            "- 一批 N 步计入 N 步预算；批内某一步失败/被拒**不影响**其余步。\n"
            "- 互不依赖才并：有先后关系（要先用上一步的结果）就老老实实分两轮输出。\n"
            '其余情况仍按上面的单步格式输出（`{"steps": [...]}` 是唯一的多步形状）。')
    parts = [
        ("你是公安研判图谱的取数编排器。你的每一轮只做一件事：写一条**只读 SQL**，"
         "并声明这份结果应当怎样变成图上的节点与关系。程序会先过安全闸再执行，"
         "然后把结果按你的声明并进结果图。\n"
         "⛔ 你不能编造任何实体或关系：图上只会出现 SQL 结果里真的出现的两端。"),

        "## 起始实体\n" + seed_lines,

        *([time_block] if time_block else []),

        (f"""## 两类问题

- **锚点问题**（给了具体实体：号码 / 账户 / 姓名 / 案件号）：从锚点出发，先查它的直接关系。
- **条件问题**（没有锚点，给的是地区 / 案件类型 / 时间 / 金额）：
  1. **先聚合**：第一步按嫌疑对象（或案件类型）`GROUP BY` 统计，先回答「这类条件摊开了多大」。
     纯统计步的 `produces` 可以留空 —— 它只进执行图，⛔ 不要硬造节点。
  2. **再展开 Top-{k}**：从聚合结果里挑**证据最强**的至多 {k} 个对象作为起点
     （写 `ORDER BY <证据> DESC LIMIT {k}`，证据 = 次数 / 金额 / 共案数），
     后续再沿真实关系取数。⛔ 不要一次把聚合结果全画成节点。
  3. **此后只从图上已有节点继续**：Top-{k} 选定后，每一步的取数条件必须是
     「节点 id = …」或「id IN (回执里列出的 id)」；⛔ 不许再用地区 / 类型 / 金额
     条件从全库重查一批 —— 那会把互不相干的另一群人画进同一张图，结果必然零散。
  4. **收口**：图上出现互不相连的组时，再查**一步**它们的共享实体（同一账户 / 号码 /
     设备 / 案件同时属于多个组），用共享实体当桥把组连起来（`same_case`、
     `shares_account` 等标准边；词表覆盖不到才用 `custom`）。这一步同样只用第 3 条的 id。
     确实没有共享实体 ⇒ 在 `summary` 里如实说明「N 个互不相连的案件/对象」，
     ⛔ 不要为了连图编造边或中间实体。"""),

        # 🔴 类型 / 案件 / 枢纽：实测「近期案发率如何」被画成「类型—受害人」两两连线，
        #    模型把类型名写进了 `case` 节点，图里没有案件枢纽。类型必须是独立节点。
        ("""## 类型 / 案件 / 枢纽

- `case_type`（案件类型）是**独立节点**：类型名只能写进 `case_type` 节点，⛔ 塞进 `case`。
- `case`（案件）的 id 必须是案件号/案件 id，⛔ 拿类型名当案件 id —— 那会把多起案件
  合并成一个**假案件**，图看着正常、语义全错。
- 要让「类型」成为图上的枢纽，必须画三段：`case_of_type`（案件 → 类型）+
  `reports` / `involved_case`（人/账户 → 案件）。SQL 要**同时返回类型列与案件 id**；
  只返回两列 ⇒ 只能画一对边。程序**不会**替你补中间的案件节点（补了就是编造实体）。
- 统计题（案发率 / 类型分布）先聚合；要把类型画成图时，只画类型节点或 Top-K 案件，
  ⛔ 把全部受害人都倒进图里充数。"""),

        f"## 本次可查的表（方言 {dialect or '默认'}）\n" + schema_block(schema),

        # 🔴 只列 ACL 后两端都可见的关系（`relations_block` 自己过滤）。
        # ⚠️ 没有可见关系时**整块不出现**，不是留一个空标题。
        *([joins] if joins else []),

        "## 节点类型\n" + "\n".join(_node_type_lines()),

        "## 关系词表（kind 必须在这里面；覆盖不到才用 custom）\n" + "\n".join(vocab.vocab_lines()),

        (f"## 预算\n"
         f"本次最多 {depth} 跳（`advances_depth=1` 的步数）、{steps} 步（每次输出算一步，"
         f"被拒也算）。预算用尽会自动结束 —— 所以先查最有价值的线索。"),

        """## 输出格式（每次只输出**一个** JSON 对象：不要解释、不要 markdown 围栏）

继续取数：一个 step 对象，**只允许这六个键**（`intent` 可省）：
{"purpose": "这一步要查清什么（中文，≤200字）",
 "sql": "SELECT ...（一条只读语句）",
 "params": {"name": 值},
 "produces": {"nodes": [...], "edges": [...]},
 "advances_depth": 0,
 "intent": "这一步想证明或排除什么（可省，≤120字）"}

结束：{"finished": true, "summary": "一句话结论（图上看到了什么）"}""",

        *([parallel] if parallel else []),

        """## 硬规则

1. `sql` 只能**一条**、只读（SELECT / 带 CTE / UNION 均可）。⛔ 不要写多语句或 DDL/DML。
2. 参数一律写成 `:name` 占位符，`params` 的键集合必须与占位符**完全相等**（多一个少一个都拒）。
   ⛔ 不要把值直接拼进 SQL 字符串。
3. 只能使用上面列出的表与列。写错表名/列名会被拒（并告诉你哪个不对）。
4. `produces` 是「这份结果怎么画」：
   - `nodes[]`：`{"type", "id_col", "label_col"}`（`label_col` 可省）；
   - `edges[]`：`{"kind", "source", "target", "attrs"}`，`attrs` 只能取该 kind 声明过的属性；
   - `attrs` 是**字符串数组**，写属性名本身：`"attrs": ["cnt", "dur"]`。
     ⛔ 不要写成映射（`{"cnt": "sum"}`）或对象数组 —— 合并方式由 kind 预先声明，不用你写；
   - `id_col` / `label_col` / `attrs` 里写的列名**必须真的出现在结果里**（用 `AS` 对齐）。
   ⛔ 没在 `produces` 点名的列不会进图（但你在回执里看得到，可以用来判断下一步）。
5. `edges[].source/target` 二选一：
   - `{"ref": "node", "id": "<已存在的节点 id>"}` —— 只能指向**本步之前**已经出现的节点；
   - `{"type": "...", "id_col": "..."}` —— 指向本步结果里的一列。
6. `advances_depth=1` 表示「这步把分析推进一层」：**新实体必须用边接到已有图**
   （种子或前序步骤的节点）上才算推进。只产出节点、不连边的结果是**叶子**，
   不消耗跳数，也⛔ 不要再从这些孤立实体出发继续查。纯统计、纯回连写 0。
   跳数用尽后只能写 0。
7. 关系类型必须在词表内。词表覆盖不到的才用 `custom`，并给 `label`（≤12 字）与 `meaning`。
   同一种关系不要这一步叫 `custom`、下一步叫标准 kind —— 它们不会合并。
8. 结果为空**不是错误**：换一条 SQL 或换一个思路；被拒的步会告诉你原因，改完再试。
9. `intent` 可省。**写了 `intent` 且本次查出 0 行**的步，会被记为一条「已查无」（负证据）
   —— 它是结论的一部分：你可以在 `summary` 里说「查过了、没有」，而不是「没查」。""",
    ]
    return "\n\n".join(parts)


# ---------------------------------------------------------------- 版本注册表（E4 灰度）

#: 当前默认版本。🔴 **v1 = 今天的提示词，逐字节不变** —— 灰度要有对照，
#: 所以加 v2 时只能**新登记一个 builder**，⛔ 别原地改 v1（那样两版一起变，A/B 失去意义）。
PROMPT_VERSION = "v1"

#: 版本 → builder。加 v2 的步骤：写 `_system_prompt_v2(...)`（同样的关键字参数）
#: 并在这里登记；`done.prompt_version` 会如实带出**真正生效**的版本（见 `resolve_version`）。
_BUILDERS = {"v1": _system_prompt_v1}

#: 可选版本（供配置校验/界面提示；⛔ 顺序 = 展示顺序）。
VERSIONS = tuple(_BUILDERS)


def resolve_version(value: Any) -> str:
    """配置值 → **真正生效**的版本。未知/空 ⇒ v1。

    🔴 不抛错：配置写错不该让研判整个跑不起来（与 `entity_graph_pack` 的回落同一取舍）；
    但 `done.prompt_version` 报的是这里返回的值 ⇒ 界面/评估看到的永远是真实版本，
    不会出现「配置写 v2、跑的其实是 v1、两处都不报错」。
    """
    v = str(value or "").strip().lower()
    return v if v in _BUILDERS else PROMPT_VERSION


def system_prompt(*, schema: Any, seeds: list[dict], depth: int, steps: int,
                  dialect: str = "", top_k: int = 10,
                  relations: list[Any] | None = None,
                  max_parallel: int = 0,
                  time_from: str = "", time_to: str = "",
                  version: str = PROMPT_VERSION) -> str:
    """按 `version` 选 builder（未知 ⇒ v1）。参数与 v1 的签名保持一致。"""
    builder = _BUILDERS[resolve_version(version)]
    return builder(schema=schema, seeds=seeds, depth=depth, steps=steps,
                   dialect=dialect, top_k=top_k, relations=relations,
                   max_parallel=max_parallel, time_from=time_from, time_to=time_to)


def initial_message(*, question: str) -> str:
    return f"## 研判问题\n{question}"


# ---------------------------------------------------------------- 回执


def _cell(value: Any) -> str:
    if value is None:
        return "NULL"
    text = str(value)
    return text if len(text) <= _MAX_CELL else text[: _MAX_CELL - 1] + "…"


def graph_digest(graph: Any, *, max_nodes: int = _MAX_DIGEST_NODES) -> str:
    """当前结果图的一行摘要 + 节点 id 清单（只含**已经画出来的**）。"""
    data = graph.to_dict()
    counts = data["counts"]
    by_type: dict[str, int] = {}
    for node in data["nodes"]:
        by_type[node["type"]] = by_type.get(node["type"], 0) + 1
    type_text = " / ".join(f"{k} {v}" for k, v in sorted(by_type.items())) or "无"
    kinds: dict[str, int] = {}
    for edge in data["edges"] + data["custom_edges"]:
        kinds[edge["kind"]] = kinds.get(edge["kind"], 0) + 1
    kind_text = " / ".join(f"{k} {v}" for k, v in sorted(kinds.items())) or "无"
    # 🔴 0 度节点是**叶子**：它没接回主图，⛔ 不要邀请模型从它继续展开。
    #    种子即使暂时 0 度也仍是起点（第一步还没连边时很常见），单列在可展开里。
    def _is_seed(n: dict) -> bool:
        return any(int(p.get("step_id") or 0) == 0 for p in (n.get("provenance") or []))

    linked = [n["id"] for n in data["nodes"] if n.get("degree") or _is_seed(n)]
    leaves = [n["id"] for n in data["nodes"] if not n.get("degree") and not _is_seed(n)]
    ids = linked[:max_nodes]
    more = "" if len(linked) <= max_nodes else f" …（共 {len(linked)} 个）"
    custom_text = f" + 自定义 {counts['custom_edges']}" if counts["custom_edges"] else ""
    why = "、".join(data["truncated"]["why"])
    lines = [
        (f"节点 {counts['nodes']}（{type_text}）；关系 {counts['edges']}{custom_text}"
         f"（{kind_text}）；待补端点 {counts['unresolved']}"),
        "可继续展开的节点 id：" + ("、".join(ids) + more if ids else "无"),
    ]
    if leaves:
        lines.append("孤立节点（没有边接回主图，只是线索，⛔ 不要再以它们为起点）："
                     + "、".join(leaves[:max_nodes]))
    if why:
        lines.append(f"⚠️ 图已截断（{why}），后续新增可能被丢弃")
    return "\n".join(lines)


def _has_seed_nodes(graph: Any) -> bool:
    """图上有没有**种子**（`step_id == 0`）。

    🔴 没有种子 = 条件问题（地区/类型这类没有锚点的问法）。条件问题在 Top-K 之后
    必须只从已画出的 id 继续；锚点问题没有这个约束，别每轮都念一遍。
    """
    for node in (getattr(graph, "nodes", None) or {}).values():
        if any(int(p.get("step_id") or 0) == 0
               for p in (node.get("provenance") or [])):
            return True
    return False


def _sample_rows(outcome: dict) -> str:
    rows = outcome.get("rows") or []
    if not rows:
        return ""
    cols = outcome.get("columns") or list(rows[0])
    lines = ["结果列：" + "、".join(cols)]
    for row in rows[:_MAX_SAMPLE_ROWS]:
        lines.append("  " + " | ".join(_cell(row.get(c)) for c in cols))
    if len(rows) > _MAX_SAMPLE_ROWS:
        lines.append(f"  …（共 {len(rows)} 行，只展示前 {_MAX_SAMPLE_ROWS} 行）")
    return "\n".join(lines)


def _delta_line(delta: dict | None) -> str:
    if not delta:
        return "图未变化。"
    added = delta.get("added_nodes") or []
    merged = delta.get("merged_nodes") or []
    parts = []
    if added:
        parts.append(f"新增节点 {len(added)} 个：" + "、".join(added[:12])
                     + (" …" if len(added) > 12 else ""))
    if merged:
        parts.append(f"命中已有节点 {len(merged)} 个")
    if delta.get("added_edges"):
        parts.append(f"新增关系 {len(delta['added_edges'])} 条")
    if delta.get("merged_edges"):
        parts.append(f"合并关系 {len(delta['merged_edges'])} 条")
    if delta.get("pending_edges"):
        parts.append(f"待补端点 {len(delta['pending_edges'])} 条（端点补上后自动连）")
    if delta.get("dropped_edges"):
        parts.append(f"⚠️ 超上限丢弃 {len(delta['dropped_edges'])} 条")
    return "；".join(parts) if parts else "图未变化。"


def step_feedback(*, step_id: int, outcome: dict, delta: dict | None,
                  graph: Any, depth_left: int, steps_left: int) -> str:
    """一步之后的回执（进 Human 消息）。七档状态各有**不同**的下文。"""
    state = outcome.get("state")
    head = f"## 第 {step_id} 步结果：{state}"
    if outcome.get("truncated"):
        head += "（结果被截断，只拿到前若干行）"
    lines = [head]
    if state == "denied":
        lines.append(f"闸门 {outcome.get('gate')} · {outcome.get('code')}：{outcome.get('message')}")
        hints = outcome.get("hints") or []
        if hints:
            lines.append("提示：" + "；".join(hints))
        lines.append("这一步**已计入步数预算**。改 SQL / 映射后重试。")
    elif state == "failed":
        lines.append(f"数据库报错：{outcome.get('message')}")
        lines.append("可以修正 SQL 再试；同一个错误连续出现就先换一条线索。")
    else:
        rc = outcome.get("row_count") or 0
        if state == "empty":
            lines.append("返回 0 行 —— **不是错误**，是这条线索没有数据。换 SQL 或换线索。")
        else:
            lines.append(f"返回 {rc} 行。")
            sample = _sample_rows(outcome)
            if sample:
                lines.append(sample)
        lines.append(_delta_line(delta))
        if outcome.get("advances_depth") and not outcome.get("advanced"):
            lines.append("本步声明了 `advances_depth=1`，但新实体**没有通过边接到已有图上** "
                         "⇒ 未消耗跳数。这些孤立实体是叶子：⛔ 不要再以它们为起点继续展开。")
    lines.append("## 当前结果图\n" + graph_digest(graph))
    # 🔴 条件问题（无种子）在**每一轮**都把「只按已有 id 展开」再说一次：
    #    实测模型会在 Top-K 之后按地区条件重查全量，把另一群互不相干的人画进图里。
    if (getattr(graph, "nodes", None) or {}) and not _has_seed_nodes(graph):
        lines.append(
            "⚠️ 条件问题：Top-K 选定后，后续每一步**只能从上面列出的节点 id 出发展开**"
            "（`= :id` 或 `id IN (...)`），⛔ 不要再用地区/类型/金额条件从全库重查一批；"
            "图上有互不相连的组时，先查一步共享实体（同一账户/号码/设备/案件）把它们接起来；"
            "确实没有共享实体就如实结束，⛔ 不要编造边或中间实体。")
    lines.append(f"## 剩余预算\n跳数 {depth_left} 步 · 步数 {steps_left} 步。"
                 + ("已经不能再推进跳数（`advances_depth` 只能写 0）。"
                    if depth_left <= 0 else ""))
    lines.append("下一步：继续输出一个 step，或输出 {\"finished\": true, \"summary\": \"…\"} 结束。")
    return "\n".join(lines)


def bad_output_feedback(*, step_id: int, message: str, steps_left: int) -> str:
    """模型输出不是合法 JSON / 不是已知形状时的回执。"""
    return (f"## 第 {step_id} 步结果：bad_output\n{message}\n"
            "只输出一个 JSON 对象（step 或 {\"finished\": true, ...}），不要任何解释或围栏。\n"
            f"剩余步数 {steps_left} 步。")


def batch_rejected_feedback(*, step_id: int, message: str, steps_left: int) -> str:
    """整批被拒（形状 / 独立性 / 预算）的回执。

    🔴 整批**一步都不执行**：批内后一步可能引用前一步的结果，执行一半会让
    「结果图里到底有什么」变成不可解释的状态。整轮只计 1 步（那次模型调用）。
    """
    return (f"## 第 {step_id} 轮结果：batch_rejected\n{message}\n"
            "整批**一步都没有执行**（批内任何一步不合契约都会整批拒绝）。\n"
            "拆小、去掉批内依赖，或改回单步格式再试。\n"
            f"剩余步数 {steps_left} 步。")
