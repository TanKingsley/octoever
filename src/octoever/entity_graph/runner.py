"""研判图谱的取数循环：模型写一步 → 程序过闸执行 → 结果并图 → 回执给模型。

## 一轮的形状

```
step_started → (step_sql) → (step_verdict) → step_result → (graph_delta) → 回执
```

模型自己决定何时结束（输出 `{"finished": true, "summary": ...}`）；程序只负责
**预算**（跳数 / 步数 / 时间）与**闸门**。预算用尽就停，并把真实原因写进
`done.termination.reason`（`complete / depth / steps / nodes / time / model_error /
cancelled`）—— ⛔ 不许一律写 `depth`（K12）。

## 🔴 三条口算

1. **被拒的步也计入步数预算**：否则模型可以无限重试被拒的形状，成本只挂在 LLM 上。
2. **一次流恰好一个 `done`**：所有终止路径都从同一处出口 yield，⛔ 别在分支里各发一份。
3. **`empty` 不终止**：没数据是线索断了，不是错误；由预算兜底。

## 与 agent 循环的区别

agent 的 `_stream_round` 拿不到 `emit`（`agent/loop.py:272`），本模块**自己就是
async generator**，事件直接 yield —— 不存在「拿不到 emit」这个坑。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any

from . import attribution
from . import brief as brief_mod
from . import cluster as cluster_mod
from . import prompt as prompt_mod
from . import vocab
from .gates import GateContext, SchemaSnapshot, StepOutcome, run_step
from . import labels as labels_mod
from . import resolve as resolve_mod
from .graph import ResultGraph, merge_step
from .step import Step, StepError, parse_step

logger = logging.getLogger(__name__)

__all__ = ["FINISH_KEYS", "PARALLEL_HARD_CAP", "RunnerContext", "run_entity_graph"]

#: 结束消息只允许这两个键（多一个都当坏输出，⛔ 别让模型在结束消息里夹带 step）。
FINISH_KEYS = frozenset({"finished", "summary"})

#: 并行批次的硬上限。平台配置再高也夹到这里：批内 SQL 是**同时**打到业务库的，
#: 演示库/生产都是 2 核，3 条已经是「一条慢查询拖住全部」的合理上界。
#: ⚠️ 它同时是「一批最多几步」与「同时最多几个线程」，两件事故意共用一个数。
#: 2026-11-30：上限 3 → 20（用户拍板；平台配置默认 5）。这是**压测上限**，
#: 不是建议默认 —— 20 路 SQL 同时打 2C4G/MySQL 连接池要额外压测。
PARALLEL_HARD_CAP = 20

#: 单次请求的时间预算。跳数/步数已经各自有闸，这一条兜的是「模型很慢」——
#: 30 步 × 每步 ~5s 生成 + ~1s SQL ≈ 3 分钟；240s 留一点余量给最后一步。
#: 🆕 2026-11-29 步数上限 20→30 时同步（180s 会在第 30 步前先报「时间预算用尽」）。
DEFAULT_TIME_BUDGET = 240.0

#: 抽屉里展示的前 N 行（⛔ 不是全量：全量在图里，这里只是让用户能核对）。
_MAX_DRAWER_ROWS = 20

_FENCE_HEAD = re.compile(r"^```[a-zA-Z]*\s*")
_FENCE_TAIL = re.compile(r"\s*```$")


@dataclass
class RunnerContext:
    """一次研判请求的全部输入。`llm` / `executor` / `validator` 可注入（单测）。"""

    tenant_id: str = "default"
    username: str = ""
    role: str = ""
    datasource_id: str = ""
    db_name: str = ""
    db_names: list[str] = field(default_factory=list)
    dialect: str | None = None
    schema: SchemaSnapshot = field(default_factory=SchemaSnapshot)
    validator: Any = None
    executor: Any = None
    question: str = ""
    #: `[{"id": "phone:136...", "type": "phone", "label": "..."}]`（已归一化）
    seeds: list[dict] = field(default_factory=list)
    depth: int = 2
    steps: int = 8
    #: 提问时选的时间范围（`YYYY-MM-DD`，空 = 不限）。只进提示词与 `query_started`
    #: 回显；⛔ 不在这里替模型补 SQL 条件 —— 哪张表有时间列由模型按表结构判断。
    time_from: str = ""
    time_to: str = ""
    #: 条件研判：聚合后最多展开几个对象（只进提示词，⛔ 不截断聚合统计）。
    top_k: int = 10
    #: 自定义关系上限（标准关系不占这个额度）。
    max_custom_edges: int = 20
    #: 并行独立步：一批最多几步（0 = 关，逐字节走单步路径）。路由已夹过一次，
    #: 循环里再夹到 `PARALLEL_HARD_CAP` —— 提示词与线程上界必须是同一个数。
    max_parallel_steps: int = 0
    #: 语义层的表关联（`semantic_relations`，已由路由按租户读出）。只用于提示模型写 JOIN，
    #: 可见性过滤在 `prompt.relations_block` 里跟 schema 的 ACL 结果走。
    relations: list[dict] = field(default_factory=list)
    time_budget: float = DEFAULT_TIME_BUDGET
    max_rows: int = 500
    audit_enabled: bool = True
    breaker_enabled: bool = True
    audit_ip: str = ""
    request_id: str = ""
    #: 🆕 A9：这次运行从哪来（`manual` = 人点的 / `schedule` = 定时计划）。
    #: 🔴 只进台账，⛔ 不进提示词 —— 模型不需要知道自己是人叫醒的还是闹钟叫醒的。
    trigger: str = "manual"
    #: 🆕 A9：定时计划 id（手工运行 = 空串）。台账按它对「这条计划今天跑了几次」。
    plan_id: str = ""
    #: 🆕 全库挖掘进度回调：`(phase, message, current, total) -> None`。
    #: 研判图谱运行留 `None`（不需要进度条）；⛔ 在提示词里读它。
    progress: Any = None
    #: 提示词版本（E4 灰度）。路由/工具在**每次请求**读配置后填进来；
    #: ⛔ 别在这里默认读 settings —— 单测与恢复路径拿不到租户上下文。
    prompt_version: str = prompt_mod.PROMPT_VERSION
    #: 本领域包的标签规则（E5）。由 `session.iter_events` 按**本次生效的包**填一次；
    #: 空 ⇒ 不判（`done.labels.evaluated=false`）。
    label_rules: tuple = ()
    #: 租户/平台开关。关 ⇒ 不跑规则，`done.labels` 如实写「标签未启用」。
    labels_enabled: bool = True
    #: 实体归一（E7）：同样由 `session.iter_events` 按本次生效的包填一次。
    #: 规则顺序 = 优先级（证件号 > 号码 > 姓名+生日）；空 ⇒ 不判。
    merge_rules: tuple = ()
    merge_sources: tuple = ()
    merges_enabled: bool = True
    llm: Any = None
    cancel: Callable[[], bool] | None = None

    def gate_context(self) -> GateContext:
        return GateContext(
            tenant_id=self.tenant_id, username=self.username, role=self.role,
            datasource_id=self.datasource_id, db_name=self.db_name,
            dialect=self.dialect, schema=self.schema, validator=self.validator,
            executor=self.executor, max_rows=self.max_rows,
            audit_enabled=self.audit_enabled, breaker_enabled=self.breaker_enabled,
            audit_ip=self.audit_ip,
        )


# ---------------------------------------------------------------- 解析模型输出


def _extract_json(text: str) -> Any:
    """从模型输出里取出一个 JSON 对象；取不到 ⇒ `None`。

    模型经常包一层 markdown 围栏或前后各一句说明 —— 容忍这两种，其它一律当坏输出。
    """
    s = (text or "").strip()
    if not s:
        return None
    if s.startswith("```"):
        s = _FENCE_TAIL.sub("", _FENCE_HEAD.sub("", s)).strip()
    try:
        return json.loads(s)
    except Exception:  # noqa: BLE001 —— 解析失败是预期分支，下面还有一次机会
        logger.debug("研判图谱：整体 JSON 解析失败，尝试截取花括号到花括号")
    start, end = s.find("{"), s.rfind("}")
    if 0 <= start < end:
        try:
            return json.loads(s[start:end + 1])
        except Exception:  # noqa: BLE001 —— 截取后仍不是 JSON ⇒ 当坏输出
            return None
    return None


def _finish_of(raw: dict) -> tuple[str | None, str | None]:
    """是结束消息 ⇒ `(summary, None)`；键集合不对 ⇒ `(None, 错误说明)`。"""
    extra = set(raw) - FINISH_KEYS
    if extra:
        return None, f"结束消息只能有 finished / summary 两个键（多出：{'、'.join(sorted(extra))}）"
    return str(raw.get("summary") or "").strip(), None


def _is_finish(raw: Any) -> bool:
    return isinstance(raw, dict) and raw.get("finished") is True


def _denied_dict(step_id: int, raw: dict, err: StepError) -> dict:
    return {
        "step_id": step_id, "purpose": str(raw.get("purpose") or "")[:200],
        "sql": str(raw.get("sql") or ""), "state": "denied", "gate": "shape",
        "code": err.code, "message": err.message, "hints": list(err.hints),
        "columns": [], "rows": [], "row_count": 0, "truncated": False,
        "trimmed_count": 0, "rls": {}, "cost_guard": {}, "degraded": None,
        "elapsed_ms": 0,
    }


def _outcome_dict(out: StepOutcome, elapsed_ms: int, *, with_rows: bool = True) -> dict:
    data = out.to_dict()
    data["elapsed_ms"] = elapsed_ms
    if with_rows:
        data["columns"] = list(out.columns)
        data["rows"] = [dict(r) for r in out.rows[:_MAX_DRAWER_ROWS]]
    else:
        data.pop("columns", None)
        data["rows"] = []
    return data


def _note_negative(negatives: list[dict], step_id: int, step: Step,
                   outcome: StepOutcome, data: dict) -> None:
    """带 `intent` 的步：把意图记进步骤行；**0 行** ⇒ 记一条负证据。

    🔴 只有写出了意图的步才算负证据：没有意图的 0 行只说明「这条 SQL 没查到」，
    说明不了「这件事查过了没有」——把两者混在一起会让摘要凭空多出结论。
    """
    if not step.intent:
        return
    data["intent"] = step.intent
    if outcome.state == "empty":
        negatives.append({
            "step_id": step_id, "intent": step.intent,
            "sql": step.sql, "row_count": 0,
        })


def _content_text(result: Any) -> str:
    content = getattr(result, "content", result)
    if isinstance(content, list):
        return "".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in content)
    return str(content or "")


def _default_llm(ctx: RunnerContext) -> Any:
    from ..cost.store import RECORD_TYPE_AGENT, RECORD_TYPE_INVESTIGATION
    from ..llm.langchain_agent import _build_llm
    from ..utils.tenant_features import is_enabled

    record_type = (RECORD_TYPE_INVESTIGATION
                   if is_enabled(ctx.tenant_id, "investigation")
                   and not is_enabled(ctx.tenant_id, "agent")
                   else RECORD_TYPE_AGENT)
    return _build_llm(temperature=0.0, cost_label="entity_graph",
                      cost_username=ctx.username, record_type=record_type)


def _ev(event: str, data: dict) -> dict:
    return {"event": event, "data": data}


def _crossed_frontier(graph: ResultGraph, step_id: int, before_ids: set[str]) -> bool:
    """这一步有没有把**新实体用边接到已有图**上（= 真的推进了一层）。

    🔴 只认「跨越边界」的边：一端是本步之前就存在的节点（含种子），另一端是本步新产出的
    节点。仅仅产出节点、或在新节点之间连一条孤立的边，都不算推进 —— 那样会把跳数预算
    花在一堆与主图无关的叶子上（界面表现为"很多单独的分支"）。
    """
    new_ids = graph.node_ids() - before_ids
    if not new_ids:
        return False
    for book in (graph.edges, graph.custom_edges):
        for edge in book.values():
            if step_id not in {p.get("step_id") for p in edge.provenance}:
                continue
            ends = {edge.source, edge.target}
            if (ends & before_ids) and (ends & new_ids):
                return True
    return False


def _stopped_step_result(data: dict) -> dict:
    """没走到执行的步（坏输出 / 形状被拒 / 跳数被拒）也要有一行 `step_result`。

    前端时间线按 `step_result` 建行（`state` 七档）；只发 `step_verdict` 会让这一步
    在界面上**消失**，而它明明消耗了步数与模型调用。
    """
    return _ev("step_result", {
        "step_id": data["step_id"], "state": data.get("state") or "denied",
        "row_count": 0, "elapsed_ms": data.get("elapsed_ms", 0),
        "llm_ms": data.get("llm_ms", 0), "truncated": False, "trimmed_count": 0,
        "columns": [], "rows": [], "rls": {}, "cost_guard": {}, "degraded": None,
    })


# ---------------------------------------------------------------- 并行批次


def _is_batch(raw: Any) -> bool:
    return isinstance(raw, dict) and "steps" in raw


def _batch_denied(step_id: int, *, gate: str, code: str, message: str,
                  hints: list[str] | None = None, llm_ms: int = 0) -> dict:
    """整批被拒时的**一行**记录（整轮只计 1 步：那次模型调用）。"""
    return {
        "step_id": step_id, "purpose": "", "sql": "", "state": "denied",
        "gate": gate, "code": code, "message": message,
        "hints": list(hints or []), "columns": [], "rows": [], "row_count": 0,
        "truncated": False, "trimmed_count": 0, "rls": {}, "cost_guard": {},
        "degraded": None, "elapsed_ms": llm_ms, "llm_ms": llm_ms,
    }


def _parse_batch(raw: dict, *, known_node_ids: set[str],
                 max_n: int) -> tuple[list[Any], str | None]:
    """解析 `{"steps": [...]}`；任何一步不合契约 ⇒ **整批拒绝**。

    🔴 独立性判据就是 `known_node_ids`：**所有**步骤都用**批前**的节点 id 集合校验。
    批内后一步引用前一步产出的节点 ⇒ 解析直接失败 ⇒ 整批不执行。
    这样「独立」不是模型的自述，而是程序可判的事实；也不需要合并后回滚。
    """
    extra = set(raw) - {"steps"}
    if extra:
        return [], f"批次只能有 steps 一个键（多出：{'、'.join(sorted(extra))}）"
    items = raw.get("steps")
    if not isinstance(items, list):
        return [], "steps 必须是数组（每项是一个完整的 step 对象）"
    if not items:
        return [], "steps 不能是空数组"
    if len(items) > max_n:
        return [], f"一批最多 {max_n} 步（收到 {len(items)} 步）"
    parsed: list[Any] = []
    for idx, item in enumerate(items, 1):
        try:
            parsed.append(parse_step(item, known_node_ids=known_node_ids))
        except StepError as e:
            return [], f"第 {idx} 步不合契约（{e.code}）：{e.message}"
    return parsed, None


def _execute_step(step: Any, gate_ctx: GateContext, step_id: int
                  ) -> tuple[StepOutcome, int]:
    """在线程里跑 `run_step`（同步），异常兜成 `failed`。返回 `(结果, 耗时毫秒)`。

    🔴 只碰 `gate_ctx` 里的**只读**输入：executor 每次调用自建连接、审计每次新开
    Session（`get_meta_session`）、熔断器内部有锁 ⇒ 多条 SQL 并发是安全的。
    """
    t0 = time.perf_counter()
    try:
        outcome = run_step(step, gate_ctx, step_id=step_id)
    except Exception as e:  # 单步炸掉不影响同批其它步
        logger.exception("研判图谱：第 %d 步内部异常", step_id)
        outcome = StepOutcome(step_id=step_id, purpose=step.purpose, sql=step.sql)
        outcome.state = "failed"
        outcome.gate = "internal"
        outcome.code = "internal_error"
        outcome.message = str(e)[:300]
    return outcome, int((time.perf_counter() - t0) * 1000)


# ---------------------------------------------------------------- 主循环


async def run_entity_graph(ctx: RunnerContext) -> AsyncIterator[dict]:
    """跑完一次研判，yield SSE 事件（最后一条必是 `done`）。"""
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

    started = time.perf_counter()
    graph = ResultGraph(max_custom=ctx.max_custom_edges)
    for seed in ctx.seeds:
        graph.add_node(seed["id"], node_type=seed["type"],
                       label=seed.get("label"), step_id=0, row_ref="seed")

    gate_ctx = ctx.gate_context()
    steps: list[dict] = []
    #: 负证据（「已查无」）：带 intent 且 0 行的步。进 `done.negatives` 与摘要。
    negatives: list[dict] = []
    reason = "steps"
    message = ""
    summary = ""
    step_id = 0
    depth_left = max(0, int(ctx.depth))
    steps_left = max(1, int(ctx.steps))

    scope = {
        "tables": len(ctx.schema.table_names),
        "degraded": ctx.schema.degraded,
        "seeds": len(ctx.seeds),
    }
    yield _ev("query_started", {
        "request_id": ctx.request_id,
        "depth": depth_left, "steps": steps_left,
        # 提问时选的时间范围（空 = 不限）：界面按**真正生效的**这份高亮，
        # ⛔ 不回读输入框 —— 回读会让「框里改了但没重跑」的旧图按新框变暗。
        "time_from": ctx.time_from, "time_to": ctx.time_to,
        "scope": scope,
        # 🔴 图例（节点类型 / 边 kind）由**后端词表**下发，⛔ 前端别抄第二份清单：
        #    抄了之后加一条 kind，界面图例永远少一行而**没有任何报错**。
        "legend": vocab.legend(),
    })

    def _elapsed_ms() -> int:
        return int((time.perf_counter() - started) * 1000)

    try:
        llm = ctx.llm or _default_llm(ctx)
    except Exception as e:
        logger.exception("研判图谱：模型初始化失败")
        yield _done(reason="model_error", message=f"模型初始化失败：{str(e)[:200]}",
                    graph=graph, steps=steps, step_id=step_id, elapsed=_elapsed_ms(),
                    summary=summary, ctx=ctx, scope=scope)
        return

    # 🔴 0 ⇒ 提示词整块不出现（与未引入并行时逐字节一致）；上限同时管线程数。
    max_parallel = min(PARALLEL_HARD_CAP, max(0, int(ctx.max_parallel_steps)))

    messages = [
        SystemMessage(content=prompt_mod.system_prompt(
            schema=ctx.schema, seeds=ctx.seeds, depth=depth_left,
            steps=steps_left, dialect=ctx.dialect or "", top_k=ctx.top_k,
            relations=ctx.relations, max_parallel=max_parallel,
            time_from=ctx.time_from, time_to=ctx.time_to,
            version=ctx.prompt_version)),
        HumanMessage(content=prompt_mod.initial_message(question=ctx.question)),
    ]
    breaker_key = f"{ctx.tenant_id}|{ctx.datasource_id}"

    while True:
        # ---- 预算检查（都在**模型调用之前**，所以退出很快）----
        if ctx.cancel is not None and ctx.cancel():
            reason, message = "cancelled", "调用方已断开"
            break
        if time.perf_counter() - started > ctx.time_budget:
            reason, message = "time", f"超过时间预算 {int(ctx.time_budget)} 秒"
            break
        if steps_left <= 0:
            reason, message = "steps", "步数预算用尽"
            break

        step_id += 1
        steps_left -= 1
        yield _ev("step_started", {
            "step_id": step_id, "purpose": "",
            "budget": {"steps_left": steps_left, "depth_left": depth_left},
        })

        # ---- 模型（熔断走 llm 腿）----
        if ctx.breaker_enabled:
            from ..api import nl2sql_breaker as breaker
            if not breaker.allow("llm", breaker_key):
                reason = "model_error"
                message = breaker.open_message("llm", breaker.retry_after("llm", breaker_key))
                break
        else:
            breaker = None

        t_llm = time.perf_counter()
        try:
            result = await llm.ainvoke(messages)
        except Exception as e:
            if breaker is not None:
                breaker.mark_failure("llm", breaker_key)
            logger.exception("研判图谱：模型调用失败")
            reason, message = "model_error", f"模型调用失败：{str(e)[:200]}"
            break
        if breaker is not None:
            breaker.mark_success("llm", breaker_key)
        llm_ms = int((time.perf_counter() - t_llm) * 1000)
        text = _content_text(result)[:8000]

        raw = _extract_json(text)
        if not isinstance(raw, dict):
            bad = prompt_mod.bad_output_feedback(
                step_id=step_id, message="输出不是合法的 JSON 对象。", steps_left=steps_left)
            steps.append({"step_id": step_id, "state": "denied", "gate": "shape",
                          "code": "bad_json", "message": "输出不是合法的 JSON 对象",
                          "purpose": "", "sql": "", "hints": [], "row_count": 0,
                          "elapsed_ms": llm_ms, "llm_ms": llm_ms})
            yield _ev("step_verdict", {"step_id": step_id, "gate": "shape",
                                       "code": "bad_json", "message": "输出不是合法的 JSON 对象",
                                       "hints": []})
            yield _stopped_step_result(steps[-1])
            messages.extend([AIMessage(content=text), HumanMessage(content=bad)])
            continue

        # ---- 模型自报结束 ----
        if _is_finish(raw):
            summary, err = _finish_of(raw)
            if err is None:
                reason, message = "complete", "模型自报完成"
                break
            messages.extend([AIMessage(content=text), HumanMessage(
                content=prompt_mod.bad_output_feedback(
                    step_id=step_id, message=err, steps_left=steps_left))])
            steps.append({"step_id": step_id, "state": "denied", "gate": "shape",
                          "code": "bad_finish", "message": err, "purpose": "",
                          "sql": "", "hints": [], "row_count": 0,
                          "elapsed_ms": llm_ms, "llm_ms": llm_ms})
            yield _ev("step_verdict", {"step_id": step_id, "gate": "shape",
                                       "code": "bad_finish", "message": err, "hints": []})
            yield _stopped_step_result(steps[-1])
            continue

        # ---- 并行批次（只在平台开启时认这个形状）----
        if _is_batch(raw):
            if max_parallel <= 0:
                msg = "并行批次未开启，请一次只输出一个 step 对象。"
                denied = _batch_denied(step_id, gate="shape", code="parallel_disabled",
                                       message=msg, llm_ms=llm_ms)
                steps.append(denied)
                yield _ev("step_verdict", {"step_id": step_id, "gate": "shape",
                                           "code": "parallel_disabled", "message": msg,
                                           "hints": []})
                yield _stopped_step_result(denied)
                messages.extend([AIMessage(content=text), HumanMessage(
                    content=prompt_mod.bad_output_feedback(
                        step_id=step_id, message=msg, steps_left=steps_left))])
                continue

            # 🔴 独立性判据用**批前**的节点 id 集合：批内互相引用 ⇒ 整批拒绝。
            batch_steps, err = _parse_batch(
                raw, known_node_ids=graph.node_ids(), max_n=max_parallel)
            n = len(batch_steps)
            if err is None and n > steps_left + 1:
                err = f"这批 {n} 步，但剩余步数只有 {steps_left + 1} 步"
                batch_steps = []
            # 跳数在批前**预留**：批内任何一步都不能指望同批另一步入图后再接边。
            advancing = sum(1 for s in batch_steps if s.advances_depth)
            depth_exhausted = False
            if err is None and advancing > depth_left:
                depth_exhausted = True
                if depth_left > 0:
                    err = (f"本批声明推进 {advancing} 跳，剩余跳数只有 {depth_left} 跳"
                           "；拆成更小的批，或把不推进的步改成 advances_depth=0")
                else:
                    err = "跳数预算已用尽，advances_depth 只能写 0"
            if err is not None:
                gate = "depth" if depth_exhausted else "shape"
                code = "depth_exhausted" if depth_exhausted else "bad_batch"
                denied = _batch_denied(
                    step_id, gate=gate, code=code, message=err, llm_ms=llm_ms,
                    hints=["拆小批次 / 去掉批内依赖 / 改回单步格式"])
                steps.append(denied)
                yield _ev("step_verdict", {"step_id": step_id, "gate": gate,
                                           "code": code, "message": err,
                                           "hints": denied["hints"]})
                yield _stopped_step_result(denied)
                if depth_exhausted and depth_left <= 0:
                    # 与单步路径同一口径：跳数归零还声明推进 ⇒ 终止，⛔ 拿步数试错。
                    reason, message = "depth", "跳数预算用尽"
                    break
                messages.extend([AIMessage(content=text), HumanMessage(
                    content=prompt_mod.batch_rejected_feedback(
                        step_id=step_id, message=err, steps_left=steps_left))])
                continue

            # 整批计入步数预算：N 步算 N 步（已在进循环时扣了 1）。
            steps_left -= (n - 1)
            ids = [step_id + i for i in range(n)]
            step_id = ids[-1]
            # 🔴 第一行在进循环时**已经发过**（那时还不知道是批次）。只补其余 id：
            #    前端 `ensureRow` 按 step_id 去重，但事件流里同一行发两次仍然会
            #    让录制/断言看到重复帧。第一个 id 的 purpose 由下面的 `step_sql` 填。
            for sid, step in zip(ids[1:], batch_steps[1:]):
                yield _ev("step_started", {
                    "step_id": sid, "purpose": step.purpose,
                    "budget": {"steps_left": steps_left, "depth_left": depth_left},
                })
            for sid, step in zip(ids, batch_steps):
                yield _ev("step_sql", {
                    "step_id": sid, "purpose": step.purpose,
                    "sql": step.sql, "params": dict(step.params),
                })

            # 🔴 有界并发：批大小 <= max_parallel <= `PARALLEL_HARD_CAP`，
            #    gather 最多开这么多个线程。步与步之间不共享可变状态。
            results = await asyncio.gather(*(
                asyncio.to_thread(_execute_step, step, gate_ctx, sid)
                for sid, step in zip(ids, batch_steps)))

            # 🔴 按**声明顺序**合并与发事件：完成顺序取决于数据库，不可复现；
            #    图/溯源/时间线必须是声明顺序（同一请求两次跑出同一张图）。
            feedbacks: list[str] = []
            for sid, step, (outcome, elapsed_ms) in zip(ids, batch_steps, results):
                data = _outcome_dict(outcome, elapsed_ms)
                data["llm_ms"] = llm_ms  # 整批共用同一次模型调用
                steps.append(data)
                if outcome.state in ("denied", "failed"):
                    yield _ev("step_verdict", {
                        "step_id": sid, "gate": outcome.gate, "code": outcome.code,
                        "message": outcome.message, "hints": list(outcome.hints)})

                delta = None
                before_ids = graph.node_ids()
                if outcome.state in ("ok", "truncated") and outcome.rows:
                    delta = merge_step(graph, step, outcome.rows, step_id=sid)
                advanced = _crossed_frontier(graph, sid, before_ids)
                data["advances_depth"] = bool(step.advances_depth)
                data["advanced"] = advanced
                _note_negative(negatives, sid, step, outcome, data)

                yield _ev("step_result", {
                    "step_id": sid, "state": outcome.state,
                    "row_count": outcome.row_count,
                    "elapsed_ms": elapsed_ms, "llm_ms": llm_ms,
                    "truncated": outcome.truncated,
                    "trimmed_count": len(outcome.trimmed_columns),
                    "columns": list(outcome.columns),
                    "rows": [dict(r) for r in outcome.rows[:_MAX_DRAWER_ROWS]],
                    "rls": dict(outcome.rls), "cost_guard": dict(outcome.cost_guard),
                    "degraded": outcome.degraded,
                })
                if delta and any(delta.get(k) for k in (
                        "added_nodes", "merged_nodes", "added_edges",
                        "merged_edges", "pending_edges", "dropped_edges")):
                    yield _ev("graph_delta", delta)

                if step.advances_depth and outcome.state in ("ok", "truncated") and advanced:
                    depth_left = max(0, depth_left - 1)
                feedbacks.append(prompt_mod.step_feedback(
                    step_id=sid, outcome=data, delta=delta, graph=graph,
                    depth_left=depth_left, steps_left=steps_left))

            messages.extend([AIMessage(content=text),
                             HumanMessage(content="\n\n".join(feedbacks))])
            if graph.dropped_nodes:
                reason, message = "nodes", "结果图节点数已达上限"
                break
            if depth_left <= 0:
                reason, message = "depth", "跳数预算用尽"
                break
            continue

        # ---- 形状与契约（shape 闸）----
        t_step = time.perf_counter()
        try:
            step = parse_step(raw, known_node_ids=graph.node_ids())
        except StepError as e:
            denied = _denied_dict(step_id, raw, e)
            denied["llm_ms"] = llm_ms
            denied["elapsed_ms"] = int((time.perf_counter() - t_step) * 1000)
            steps.append(denied)
            yield _ev("step_sql", {"step_id": step_id, "sql": denied["sql"],
                                   "params": raw.get("params") or {}})
            yield _ev("step_verdict", {"step_id": step_id, "gate": "shape",
                                       "code": e.code, "message": e.message,
                                       "hints": e.hints})
            yield _stopped_step_result(denied)
            feedback = prompt_mod.step_feedback(
                step_id=step_id, outcome=denied, delta=None, graph=graph,
                depth_left=depth_left, steps_left=steps_left)
            messages.extend([AIMessage(content=text), HumanMessage(content=feedback)])
            continue

        yield _ev("step_sql", {
            "step_id": step_id, "purpose": step.purpose,
            "sql": step.sql, "params": dict(step.params),
        })

        # ---- 跳数闸（在执行之前；被拒 ⇒ 不执行）----
        if step.advances_depth and depth_left <= 0:
            denied = {
                "step_id": step_id, "purpose": step.purpose, "sql": step.sql,
                "state": "denied", "gate": "depth", "code": "depth_exhausted",
                "message": "跳数预算已用尽，advances_depth 只能写 0",
                "hints": ["改用 advances_depth=0 做回连，或输出 finished 结束"],
                "columns": [], "rows": [], "row_count": 0, "truncated": False,
                "trimmed_count": 0, "rls": {}, "cost_guard": {}, "degraded": None,
                "elapsed_ms": 0, "llm_ms": llm_ms,
            }
            steps.append(denied)
            yield _ev("step_verdict", {"step_id": step_id, "gate": "depth",
                                       "code": "depth_exhausted",
                                       "message": denied["message"],
                                       "hints": denied["hints"]})
            yield _stopped_step_result(denied)
            # 🔴 跳数用尽 ⇒ **终止**，⛔ 不是"让它再试一步"。留着这一步只会把
            #    步数预算烧在一串必然被拒的推进步上（正常路径上走不到这里：
            #    成功推进耗尽跳数时下面就 break 了；这是 `depth=0` 的防御）。
            reason, message = "depth", "跳数预算用尽"
            break

        # ---- 闸门 + 执行（任何异常都不能炸掉整条流）----
        try:
            outcome = run_step(step, gate_ctx, step_id=step_id)
        except Exception as e:
            logger.exception("研判图谱：第 %d 步内部异常", step_id)
            outcome = StepOutcome(step_id=step_id, purpose=step.purpose, sql=step.sql)
            outcome.state = "failed"
            outcome.gate = "internal"
            outcome.code = "internal_error"
            outcome.message = str(e)[:300]
        elapsed_ms = int((time.perf_counter() - t_step) * 1000)

        data = _outcome_dict(outcome, elapsed_ms)
        data["llm_ms"] = llm_ms
        steps.append(data)
        if outcome.state in ("denied", "failed"):
            yield _ev("step_verdict", {
                "step_id": step_id, "gate": outcome.gate, "code": outcome.code,
                "message": outcome.message, "hints": list(outcome.hints)})

        delta = None
        before_ids = graph.node_ids()
        if outcome.state in ("ok", "truncated") and outcome.rows:
            delta = merge_step(graph, step, outcome.rows, step_id=step_id)
        advanced = _crossed_frontier(graph, step_id, before_ids)
        # `advances_depth` 是**模型的声明**；真正推进与否由图的连通性说了算。
        # 两者不一致时按「未推进」记账，并在回执里告诉它（见 `step_feedback`）。
        data["advances_depth"] = bool(step.advances_depth)
        data["advanced"] = advanced
        _note_negative(negatives, step_id, step, outcome, data)

        yield _ev("step_result", {
            "step_id": step_id, "state": outcome.state, "row_count": outcome.row_count,
            "elapsed_ms": elapsed_ms, "llm_ms": llm_ms, "truncated": outcome.truncated,
            "trimmed_count": len(outcome.trimmed_columns),
            "columns": list(outcome.columns),
            "rows": [dict(r) for r in outcome.rows[:_MAX_DRAWER_ROWS]],
            "rls": dict(outcome.rls), "cost_guard": dict(outcome.cost_guard),
            "degraded": outcome.degraded,
        })
        if delta and any(delta.get(k) for k in (
                "added_nodes", "merged_nodes", "added_edges",
                "merged_edges", "pending_edges", "dropped_edges")):
            yield _ev("graph_delta", delta)

        feedback = prompt_mod.step_feedback(
            step_id=step_id, outcome=data, delta=delta, graph=graph,
            depth_left=depth_left, steps_left=steps_left)
        messages.extend([AIMessage(content=text), HumanMessage(content=feedback)])

        # ---- 预算推进与终止判据 ----
        if step.advances_depth and outcome.state in ("ok", "truncated") and advanced:
            depth_left = max(0, depth_left - 1)
        if graph.dropped_nodes:
            reason, message = "nodes", "结果图节点数已达上限"
            break
        if depth_left <= 0:
            reason, message = "depth", "跳数预算用尽"
            break

    # 🔴 标签是**确定性**的逐节点判定（不调模型）；执行走 `gates.run_step` 那套闸，
    #    所以放到线程里跑（executor 是同步阻塞的）。没规则 / 开关关 ⇒ 不跑但要如实上报。
    if not ctx.labels_enabled:
        labels_out = labels_mod.not_evaluated("标签未启用")
    elif not ctx.label_rules:
        labels_out = labels_mod.not_evaluated("本领域包没有标签规则")
    else:
        labels_out = await asyncio.to_thread(
            labels_mod.evaluate, ctx.label_rules, list(graph.nodes.values()),
            gate_ctx=ctx.gate_context())

    # 🔴 归一候选同样是**确定性**的：只读本次图里的节点（IN 分批），走同一套闸；
    #    只出候选，⛔ 不改图（合并/驳回由人工在 `entity_graph_merges` 留痕）。
    if not ctx.merges_enabled:
        merge_out = resolve_mod.not_evaluated("实体归一未启用")
    elif not ctx.merge_rules:
        merge_out = resolve_mod.not_evaluated("本领域包没有归一规则或已全部停用")
    elif not ctx.merge_sources:
        merge_out = resolve_mod.not_evaluated("本领域包没有归一数据源")
    else:
        merge_out = await asyncio.to_thread(
            resolve_mod.evaluate, ctx.merge_rules, ctx.merge_sources,
            list(graph.nodes.values()), gate_ctx=ctx.gate_context())

    yield _done(reason=reason, message=message, graph=graph, steps=steps,
                step_id=step_id, elapsed=_elapsed_ms(), summary=summary,
                ctx=ctx, scope=scope, negatives=negatives, labels=labels_out,
                merges=merge_out)


def _done(*, reason: str, message: str, graph: ResultGraph, steps: list[dict],
          step_id: int, elapsed: int, summary: str,
          ctx: RunnerContext | None = None, scope: dict | None = None,
          negatives: list[dict] | None = None, labels: dict | None = None,
          merges: dict | None = None) -> dict:
    data = graph.to_dict()
    # 节点带 `labels`（键列表，界面画徽标 / 筛选用）；汇总块 `labels` 带值、阈值、口径。
    # 🔴 节点上加键而不是覆盖 `label`：`label` 是「这条数据的主称呼」，与标签无关。
    label_block = labels or labels_mod.not_evaluated("本次未判标签")
    by_node: dict[str, list[str]] = {}
    for hit in label_block.get("hits") or []:
        by_node.setdefault(hit["node_id"], []).append(hit["key"])
    for node in data["nodes"]:
        keys = by_node.get(node["id"])
        if keys:
            node["labels"] = keys
    counts = data["counts"]
    stats = {
        "nodes": counts["nodes"], "edges": counts["edges"],
        "custom_edges": counts["custom_edges"],
        "unresolved": counts["unresolved"],
        "steps_used": step_id, "elapsed_ms": elapsed,
    }
    # 🔴 取证摘要 = 确定性 Markdown（不调模型、不重放）；模型没给结论就如实写没给。
    brief = ""
    schema_degraded = False
    version = prompt_mod.PROMPT_VERSION
    if ctx is not None:
        schema_degraded = bool(getattr(ctx.schema, "degraded", None))
        version = prompt_mod.resolve_version(ctx.prompt_version)
        brief = brief_mod.brief_markdown(
            question=ctx.question, seeds=ctx.seeds, reason=reason, message=message,
            summary=summary, stats=stats, steps=steps, graph=data, scope=scope,
            negatives=negatives or [])
    # 串并案分组：纯图算法（无 SQL、无模型），空图 ⇒ 空列表。
    cluster_out = cluster_mod.find(graph) if graph.nodes else {"clusters": [],
                                                                "truncated": 0}
    # 🔴 归因同样是**确定性**的：只看步骤里的 gate/code/state，不重放、不调模型。
    #    失败步各带 `cause`；整轮一条 `failure_buckets`（单主因，见 attribution）。
    buckets = attribution.summarize(
        steps, reason=reason, message=message, schema_degraded=schema_degraded)
    return _ev("done", {
        "termination": {"reason": reason, "message": message},
        "summary": summary,
        "stats": stats,
        "truncated": data["truncated"],
        "graph": data,
        # 每步追加 `cause` / `cause_detail`（成功步为空串）；原键一个不动。
        "steps": attribution.attach(steps, schema_degraded=schema_degraded),
        # 🔴 本轮失败的**单主因**分布：评估/排期靠它定下一批修哪一档。
        #    没有失败 ⇒ `primary: ""`、`total: 0`（⛔ 别补一个"正常"档）。
        "failure_buckets": buckets,
        # 真实生效的提示词版本（配置写错 ⇒ 回落 v1，这里也报 v1）。
        "prompt_version": version,
        # 🔴 标签三态：`evaluated=false` ≠ 0 命中。`skipped` 说明为什么没判，
        #    `defs` 是口径（阈值/单位），`hits` 带每节点的实测值（可溯源）。
        "labels": label_block,
        # 🔴 负证据单独一块：界面把它画成「已查无」，⛔ 别只埋在步骤表里
        #    （"查过了没有"和"没查"是两种结论）。
        "negatives": list(negatives or []),
        # 🔴 串并案候选分组（E6）：只读结果图、确定性；节点可同属多组 ⇒ 分组只在这里下发，
        #    ⛔ 不往节点上塞"所属组"（那会替前端挑一个，且合并顺序会改变归属）。
        "clusters": cluster_out,
        # 🔴 实体归一候选（E7）：只是候选对，⛔ 不改节点 id / 不合并 / 不改计数。
        #    三态：`evaluated=false`（没跑）≠ 0 个候选；`guards` 是"号码相同但证件号
        #    不同"被否决的次数（否决 ≠ 没判）。
        "merges": merges or resolve_mod.not_evaluated("本次未判实体归一"),
        "brief": brief,
    })
