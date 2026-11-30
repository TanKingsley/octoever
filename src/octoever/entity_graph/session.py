"""研判会话的公共装配 —— **HTTP 路由与 agent 工具共用这一份**。

## 为什么抽出来

两个入口今天都要做同一串事：

1. 把 `depth` / `steps` 夹到 `[1, max_*]`；
2. 读三个成本旋钮（Top-K / custom 上限 / 并行步）；
3. 读本空间的语义层表关联；
4. 把模型给的实体归一化成节点 id；
5. 取一次表结构建白名单（**已裁列级权限**）；
6. `set_extra(custom_vocab.load_edges())` 装平台追加的关系词表，跑完复位。

两处各写一遍的失效形态是**静默漂移**：网页上按 5 层跑、对话里按 2 层跑；或者
一边装了自定义关系词表另一边没有（模型永远用不出平台加的那种关系）。两种都
不会报错，只有"同一个问题两处答得不一样"这个症状。

## 错误语义由调用方翻

本模块**从不抛 `HTTPException`**（它不属于 HTTP 层）：形状错误抛 `ValueError`，
数据源取不到由调用方自己兜。路由翻成 400/503，工具翻成**一句给模型看的文字**
（`ToolSpec.handler` 永不抛）。
"""

from __future__ import annotations

import asyncio
import datetime
import logging
from typing import Any

from ..config import settings
from . import custom_vocab, domain_pack, prompt, similarity_run, vocab
from .gates import SchemaSnapshot
from .runner import PARALLEL_HARD_CAP, RunnerContext, run_entity_graph

logger = logging.getLogger(__name__)


def clamp_budget(value: Any, default: int, maximum: int,
                 minimum: int = 1) -> tuple[int, bool]:
    """夹到 `[minimum, maximum]`；返回 `(值, 是否被夹过)`。⛔ 不报错（静默夹）。"""
    clamped = False
    if value is None:
        value = default
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = default
        clamped = True
    if value > maximum:
        value, clamped = maximum, True
    if value < minimum:
        value, clamped = minimum, True
    return value, clamped


def budget_limits() -> dict:
    """两个预算的**默认值与上限**（前端表单展示用）。

    🔴 单一口径：壳里的表单只读这里下发的值，⛔ 自己写死 2 / 8 ——
    平台配置可改（`entity_graph_default_*` / `entity_graph_max_*`），
    写死会让界面显示的默认值与实际执行值悄悄分叉。
    """
    max_depth = max(1, int(getattr(settings, "entity_graph_max_depth", 8)))
    max_steps = max(1, int(getattr(settings, "entity_graph_max_steps", 30)))
    return {
        "depth": min(int(getattr(settings, "entity_graph_default_depth", 5)), max_depth),
        "steps": min(int(getattr(settings, "entity_graph_default_steps", 10)), max_steps),
        "max_depth": max_depth,
        "max_steps": max_steps,
    }


def budgets(depth: Any = None, steps: Any = None) -> tuple[int, int, dict]:
    """两个预算的最终值 + 被夹的痕迹。`default > max` 时**以 max 为准**。"""
    lim = budget_limits()
    d, d_clamped = clamp_budget(depth, lim["depth"], lim["max_depth"])
    s, s_clamped = clamp_budget(steps, lim["steps"], lim["max_steps"])
    return d, s, {"depth": d_clamped, "steps": s_clamped}


def time_range(time_from: Any = None, time_to: Any = None) -> tuple[str, str]:
    """提问时选的时间范围归一成 `YYYY-MM-DD`；空 ⇒ 空串（不限）。

    🔴 只收**日期**（前端 `<input type="date">`）。写错 / 起止颠倒 ⇒ `ValueError`，
    由调用方翻成 400 —— ⛔ 静默丢掉：那样界面显示「按时间段查了」，
    实际一步都没按时间筛，而且两处都不报错。
    """
    def _norm(value: Any, label: str) -> str:
        text = str(value or "").strip()
        if not text:
            return ""
        try:
            return datetime.date.fromisoformat(text).isoformat()
        except ValueError as exc:
            raise ValueError(f"{label}不是合法日期（要 YYYY-MM-DD）") from exc

    start = _norm(time_from, "起始日期")
    end = _norm(time_to, "截止日期")
    if start and end and start > end:
        raise ValueError("起始日期晚于截止日期")
    return start, end


def limits() -> tuple[int, int, int]:
    """P1 的三个成本旋钮：Top-K 只进提示词；custom 上限进结果图；并行步上有硬上限。"""
    top_k = max(1, int(getattr(settings, "entity_graph_top_k", 10)))
    max_custom = max(0, int(getattr(settings, "entity_graph_max_custom_edges", 20)))
    # 0 = 关；平台配置再高也夹到 `PARALLEL_HARD_CAP` —— 提示词与线程上界同一个数。
    max_parallel = min(PARALLEL_HARD_CAP, max(
        0, int(getattr(settings, "entity_graph_max_parallel_steps", 5))))
    return top_k, max_custom, max_parallel


def prompt_version() -> str:
    """本次**真正生效**的提示词版本（E4 灰度）。

    🔴 在**每次请求**读一次配置（`platform-config-registry` 里是热键）；未知值回落 v1。
    调用方把这个返回值原样填进 `RunnerContext.prompt_version`，`done.prompt_version`
    再原样报出去 ⇒ 配置、实际用的、界面看到的，是同一个数。
    """
    return prompt.resolve_version(getattr(settings, "entity_graph_prompt_version", ""))


def relations(tenant_id: str) -> list[dict]:
    """语义层已知的表关联（只读）。

    🔴 这是「类型字典接线」：`case_info.case_type → case_type_dict.type_code` 这类
    码表 JOIN 从列名猜不出来，不提示模型就永远聚不出类型口径。
    ⚠️ 可见性不在本函数判：裁剪要跟着 `SchemaSnapshot`（ACL 后的表/列）走，
    交给 `prompt.relations_block` 过滤；这里只负责取数。
    ⚠️ 读不到（元库抖动 / 空间没装语义包）⇒ 空列表 + warning，⛔ 不拖垮研判。
    """
    try:
        from ..semantic.store import get_semantic_store

        store = get_semantic_store(tenant_id)
        store.ensure_loaded()
        return [{"from_col": r.from_col, "to_col": r.to_col,
                 "description": r.description} for r in store.relations]
    except Exception as e:  # noqa: BLE001 —— 语义层的可用性不该决定研判能不能跑
        logger.warning("研判图谱：读取语义层表关联失败，本次不注入 JOIN 提示: %s", e)
        return []


def labels_enabled() -> bool:
    """标签开关（热键）。缺键 / 读失败 ⇒ **开**（与「缺键必须=开」同一条纪律）。

    ⚠️ 关掉只是不判标签，研判本身照跑 —— 标签是增强面，⛔ 不是取数前提。
    """
    from ..config import settings

    return bool(getattr(settings, "entity_graph_labels", True))


#: 实体归一默认开的规则（与 `config.entity_graph_merge_rules` 同值）。
#: ⚠️ 键缺失 / `None` ⇒ 用这份默认（=开）；**空串才是关**。
DEFAULT_MERGE_RULES = "id_card,phone,name_birth"


def merge_keys() -> tuple[str, ...]:
    """平台键里启用的归一规则 key（逗号分隔）。空串 ⇒ 空元组（=关）。"""
    from ..config import settings

    raw = getattr(settings, "entity_graph_merge_rules", DEFAULT_MERGE_RULES)
    raw = DEFAULT_MERGE_RULES if raw is None else str(raw)
    return tuple(t.strip() for t in raw.split(",") if t.strip())


def merge_rules_for(pack) -> tuple:
    """按**领域包声明顺序**保留已启用的规则（包的顺序就是优先级）。

    🔴 配置只决定"开哪些"，⛔ 不决定顺序 —— 管理员把 `phone,id_card` 写反了，
    证件号仍然先判（否则强规则会被一串弱规则挤到后面，且不报错）。
    """
    keys = set(merge_keys())
    if not keys:
        return ()
    return tuple(r for r in (getattr(pack, "merge_rules", ()) or ())
                 if r.key in keys)


def pack_for(tenant_id: str) -> domain_pack.DomainPack:
    """本空间生效的领域包（租户覆盖 → 平台默认 → 默认包）。

    🔴 一次请求只解析一次，把结果**同时**交给 `normalize_seeds` 与 `iter_events` ——
    两边各解析一次的话，租户配置刚好在这中间被改，就会出现「种子按 A 包校验、
    提示词按 B 包下发」的半截口径（且不报错）。
    """
    return domain_pack.resolve_pack(tenant_id)


def normalize_seeds(seeds: list[dict], pack=None) -> list[dict]:
    """`[{"type","id","label"?}]` ⇒ 归一化节点。**未知类型 / 归一化后为空 ⇒ `ValueError`**。

    重复种子按 `id` 去重（同一实体说两遍不是错，静默收一次）。

    🔴 **空列表是合法的**（返回 `[]`）：网页上「起始实体」本来就可空 ——
    纯条件/统计题（"杭州有多少起杀猪盘"）没有"从哪个实体开始"这回事，
    提示词与画法都有无种子分支（`entity-graph-option.js` 的 `layered`）。
    「至少要一个种子」是 **agent 工具**那条路的约束（模型得给起点），
    写在 `agent/tools.py::_entity_graph` 里 —— ⛔ 别下沉到这个共用函数：
    一下沉，网页那条路就 400，而界面上写的是"可空"（自相矛盾且零报错）。
    """
    token = vocab.set_pack(pack) if pack is not None else None
    try:
        out: list[dict] = []
        seen: set[str] = set()
        for raw in seeds or []:
            if not isinstance(raw, dict):
                # ⚠️ 刻意是 `ValueError` 而不是 ruff 建议的 `TypeError`：两条调用路径
                # （`routes_entity_graph` 400 / agent 工具回话术）都只接 `ValueError`，
                # 换异常类型会让一次坏入参变成 500。
                raise ValueError(  # noqa: TRY004
                    f"种子格式不对：{raw!r}（要 {{\"type\":…,\"id\":…}}）")
            nt = vocab.node_type(raw.get("type") or "")
            if nt is None:
                raise ValueError(
                    f"未知实体类型「{raw.get('type')}」"
                    f"（可用：{'/'.join(sorted(vocab.node_keys()))}）")
            raw_id = str(raw.get("id") or "").strip()
            node_id = vocab.make_node_id(nt.key, raw_id)
            if node_id is None:
                raise ValueError(f"实体「{raw_id}」归一化后为空")
            if node_id in seen:
                continue
            seen.add(node_id)
            label = str(raw.get("label") or raw_id).strip() or raw_id
            out.append({"id": node_id, "type": nt.key, "label": label})
        return out
    finally:
        if token is not None:
            vocab.reset_pack(token)


def snapshot(connector: Any, *, tenant_id: str, role: str,
             datasource_id: str, db_name: str, db_names: list[str]) -> SchemaSnapshot:
    """取一次表结构建白名单。**整体失败 ⇒ 降级**（⛔ 拿空集当「所有表都不存在」）。"""
    try:
        tables = (connector.get_multi_db_tables_info(db_names) if db_names
                  else connector.get_all_tables_info())
        try:
            failures = connector.schema_failures(db_names or None)
        except Exception:  # noqa: BLE001 —— 失败清单取不到就按「没有未知表」走
            failures = []
        return SchemaSnapshot.from_tables(
            tables, tenant_id=tenant_id, role=role, datasource_id=datasource_id,
            db_name=db_name, unknown_tables=failures)
    except Exception as e:  # noqa: BLE001
        logger.warning("研判图谱：读取表结构失败，本次降级（不判表/列）: %s", e)
        return SchemaSnapshot(degraded={"reason": "schema_unavailable",
                                        "tables": [], "error": str(e)[:200]})


def _record_run(ctx: Any, pack: Any, done: dict) -> str:
    """把一次跑完的 `done` 落到运行台账（E8）。返回台账行 id（失败 / 未启用 ⇒ ""）。

    🔴 只从 `iter_events` 写（HTTP 路由与 agent 工具共用的唯一漏斗），
    ⛔ **不从 `runner._done` 写**：那是纯构造函数，单测直接调它，写库会让
    "算一遍图"变成"顺带写一条台账"。测试里的替身 ctx（`object()`）缺租户
    ⇒ 自然跳过，不需要额外的测试开关。
    """
    tenant_id = str(getattr(ctx, "tenant_id", "") or "")
    if not tenant_id:
        return ""
    trigger = str(getattr(ctx, "trigger", "manual") or "manual")
    plan_id = str(getattr(ctx, "plan_id", "") or "")
    ledger_row = None
    try:
        from ..utils.entity_graph_run_store import record

        ledger_row = record(
            tenant_id=tenant_id,
            username=str(getattr(ctx, "username", "") or ""),
            request_id=str(getattr(ctx, "request_id", "") or ""),
            question=str(getattr(ctx, "question", "") or ""),
            datasource_id=str(getattr(ctx, "datasource_id", "") or ""),
            db_name=str(getattr(ctx, "db_name", "") or ""),
            # 🔴 DomainPack 的字段是 `pack_id`，⛔ 不是 `id`。写成 `id` 会静默空串
            #    （`getattr(..., default)` 不报错）⇒ 台账按领域包分组永远分不出来。
            pack_id=str(getattr(pack, "pack_id", "") or ""),
            pack_version=str(getattr(pack, "version", "") or ""),
            # 🆕 A9：来源与计划 —— 驾驶舱把"自动跑的"与"人点的"分开统计。
            # ⚠️ 用 `getattr` 的默认值：测试里的替身 ctx 没有这两个字段，
            #    缺省分别是 "manual" / ""，与 A9 之前的行为逐字节一致。
            trigger=trigger,
            plan_id=plan_id,
            done=done,
        )
    except Exception:  # noqa: BLE001 —— 旁路遥测，⛔ 不许打断 SSE 流
        logger.warning("研判图谱：运行台账写入失败（不影响本次结果）", exc_info=True)

    # 🆕 预警流：同一漏斗写入（实体级去重 ⇒ 重跑只 hits+1）。
    # 🔴 与台账**互不依赖**：台账关掉（`entity_graph_runs_enabled=false`）只影响
    #    「最近一次判没判标签」的说明，⛔ 不该连带让业务预警断流。
    #    `run_id` 用台账行 id（人能从预警跳到那次运行）；台账没写成 ⇒ 空串。
    try:
        from ..utils.inv_alert_store import record_from_done

        record_from_done(
            tenant_id=tenant_id,
            done=done,
            run_id=str((ledger_row or {}).get("id") or ""),
            plan_id=plan_id,
            trigger=trigger,
        )
    except Exception:  # noqa: BLE001 —— 旁路，⛔ 不许打断研判
        logger.warning("研判图谱：预警流写入失败（不影响本次结果）", exc_info=True)

    # 🔴 返回台账行 id：`done.run_id` 带回前端，「简要概括」端点只认它
    #    （⛔ 前端不传统计/文本 —— 见 `entity_graph/narrate.py` 模块注释）。
    return str((ledger_row or {}).get("id") or "")


async def iter_events(ctx: RunnerContext, pack=None):
    """跑一次研判，逐帧产出（调用方决定推给谁）。

    🔴 平台追加的关系词表**按请求**装载（ContextVar）：提示词、图例、合并规则
    三处都读同一份。⚠️ 必须在 `run_entity_graph` 之前 set，finally 复位 ——
    复位漏了的后果是**下一轮**沿用上一轮的关系词表（跨空间串味）。

    `pack` 是本次生效的领域包（`pack_for(tenant_id)`）；⚠️ 两个生产调用点
    （HTTP 路由 / agent 工具）**必须传**。缺省 = 当前上下文里那个包
    （测试与默认包路径逐字节一致），⛔ 不是「按 tenant_id 再查一次」——
    再查一次会让两处解析结果有机会不一致。
    """
    token_pack = vocab.set_pack(pack) if pack is not None else None
    token = vocab.set_extra(custom_vocab.load_edges())
    # 🔴 标签规则**按本次生效的包**填一次（与词表同一个包，⛔ 别再按 tenant_id 查一遍）。
    #    显式给过 `ctx.label_rules` 的调用方（测试）不被覆盖。
    # ⚠️ 用 `hasattr` 而不是直接赋值：单测会用替身 ctx（只要 `gate_context`）。
    if hasattr(ctx, "label_rules"):
        ctx.labels_enabled = labels_enabled()
        if not ctx.label_rules and pack is not None:
            ctx.label_rules = tuple(getattr(pack, "label_rules", ()) or ())
    # 🔴 实体归一同样是**按本次生效的包**填一次：规则与数据源必须来自同一个包，
    #    ⛔ 别按 tenant_id 再解析一遍（半截口径不报错）。显式给过的测试 ctx 不覆盖。
    if hasattr(ctx, "merge_rules"):
        ctx.merges_enabled = bool(merge_keys())
        if not ctx.merge_rules and pack is not None:
            ctx.merge_rules = merge_rules_for(pack)
            ctx.merge_sources = tuple(getattr(pack, "merge_sources", ()) or ())
    agen = run_entity_graph(ctx)
    try:
        async for event in agen:
            # 🆕 E8：跑完落一条台账（统计 + 步骤摘要）。写库是同步的 ⇒ 放线程里，
            #    ⛔ 别让一次 INSERT 卡住 SSE 心跳。失败 fail-soft（`_record_run` 内）。
            if event.get("event") == "done":
                data = event.get("data") or {}
                # 🆕 S5 串并相似度：**在写台账之前**挂上，台账才数得到簇数/降级原因。
                # 🔴 开关关 ⇒ 一个键都不加（关闭态载荷与接线前逐字节一致）；
                #    fail-soft 在 `analyze_for_run` 内部，⛔ 不许打断 done 帧。
                tenant_id = str(getattr(ctx, "tenant_id", "") or "")
                if pack is not None and similarity_run.switch(tenant_id):
                    data["similarity"] = await similarity_run.analyze_for_run(ctx, pack)
                data["run_id"] = await asyncio.to_thread(
                    _record_run, ctx, pack, data)
            yield event
    finally:
        await agen.aclose()
        vocab.reset_extra(token)
        if token_pack is not None:
            vocab.reset_pack(token_pack)
