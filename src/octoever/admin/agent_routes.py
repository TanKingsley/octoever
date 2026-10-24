"""智能调度的**平台级**管理面 —— 仅 `super_admin`。两块：

| 段 | 端点 | 用途 |
|---|---|---|
| 统计（阶段 1） | `GET /admin/agent/stats` | 窗口内的执行统计：做不完的比例、分桶原因、工具失败率、失败后是否换招 |
| 效果评估（批 12） | `GET·POST /admin/agent/eval/…` | 评估集 / 回放 / 逐条配对对比 |

设计分别见 `docs/archive/agent-cockpit-plan.md`（阶段 1 §1.3）与
`docs/archive/agent-effect-evaluation-design.md`（§4 执行 · §5 口径 · §6 界面）。

## 🔴 本文件必须守住的线

1. **`/stats` 是只读、零副作用的。** 那是"看别人业务数据"的面，给它加写操作会让审计
   边界变模糊。（**不提供**"看别人的会话内容"的端点 —— 那需要独立权限 + 新的作用域
   读路径，见计划 §1.0④ 与阶段 2 评审项 6。）
   ⚠️ **效果评估那一段刻意不是只读的**（它真的跑模型、烧配额、可能触发工具副作用），
   ⇒ 它另外守一条：**只在调用者自己的空间里跑**，见下面 `_eval_tenant` 的注释。
   两段的权限门相同（超管），**能力边界不同** —— 别把这段的写权限读成"整个文件可以写"。
2. **超管判定复用 `routes._require_super_admin`**（照 `datasource_routes.py` 的做法）。
   ⚠️ 本仓那份判定有**两份副本**（`routes.py` / `tenant_routes.py`），
   **不重构共享依赖** —— 那动的是全仓管理面，得单独拍板。
3. **不在本端点算工具集大小** —— 它是装配期属性（唯一真值是 `GET /api/v1/agent/tools`，
   且要连第三方做发现）。理由写在 `agent/stats.py` 的模块抬头。

⚠️ **统计那段是同步 `def`，不是 `async def`，这是有意的**：`overview()` 要扫窗口内的
轮次并在 Python 侧聚合 `trace` JSON（跨库都没法在 SQL 里聚合），数据一多就是几百毫秒到
数秒的**阻塞**工作。写成 `async def` 会把整个事件循环卡住（连健康检查都停）；
写成 `def` 则 FastAPI 自动丢进线程池。**别为了跟隔壁文件"风格一致"改成 async。**
（⚠️ 效果评估的**读面**照此办理；**发起回放**那条必须 `async def`，理由在
`eval_start_run` 那一段抬头 —— 两条规则方向相反，别互相同化。）
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..agent import eval_report, stats
from ..agent.evaluation import (
    MAX_CASES,
    MAX_REPEAT,
    STATUS_RUNNING,
    EvalStore,
    start_replay,
)
from .routes import _require_super_admin

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agent", tags=["agent-admin"])


@router.get("/stats")
def agent_stats(request: Request,
                days: int = stats.DEFAULT_WINDOW_DAYS,
                tenant_id: str = ""):
    """窗口内的执行统计（**全平台**，或按 `tenant_id` 下钻）。

    - `days`：回看窗口，默认 30，会被 `agent/stats.py` 夹到 `[1, 365]`。
    - `tenant_id`：留空 = 全平台。⚠️ **不取调用者自己的租户** —— 超管看的是
      "全平台到底有多严重"，取自己的租户会让这个数字静默变成"我一个人的用量"。

    响应形状（要点见 `agent/stats.py::overview` 的返回）：`coverage` 里有
    `turns_with_iter` —— **跨轮/分组口径只覆盖这个数**（`iter` 是阶段 1 才加进
    `trace` 的），另有 `truncated` 表示采样被行数上限截断。
    """
    _require_super_admin(request)
    return stats.overview(tenant_id=tenant_id or None, days=days)


# ═══════════════════════════════════════════════════════════
#  效果评估（批 12）—— 评估集 / 回放 / 对比
# ═══════════════════════════════════════════════════════════
#
# 📐 权威稿：`docs/archive/agent-effect-evaluation-design.md`（§4 执行 · §5 口径 · §6 界面）。
#
# 🔴 与上面 `/stats` **两条相反的纪律**，都是刻意的：
#
# 1. **`/stats` 跨空间（`tenant_id` 留空 = 全平台），本组端点⛔ 不跨空间。**
#    回放要**真的跑**：烧模型配额、按调用者身份读业务数据、还可能触发工具副作用。
#    ⇒ 租户与身份取**调用者认证结果**（`_require_super_admin` 的返回值），
#    ⛔ 不接受请求体里传一个 `tenant_id` 去别人空间跑。设计稿 §4.1 写的就是这条：
#    "回放任务**继承**发起者当时的租户与身份，**存进回放记录里**"。
#    ⚠️ 要开"超管替别人空间跑"是**另一个产品决定**（得多一套越权审计），
#    ⛔ 别顺手加个参数就当实现了。
# 2. **发起回放那条是 `async def`**（本文件其余读面是同步 `def`，理由见抬头）。
#    同步 `def` 会被 FastAPI 丢进**线程池**，而那里**没有运行中的事件循环**
#    ⇒ `evaluation.start_replay` 里的 `asyncio.ensure_future` 当场
#    `RuntimeError: no running event loop`。而这条路径**不阻塞**
#    （建一行 + 起一个后台 task，立刻返回），所以 `async def` 在这里是对的，
#    ⛔ 不是"跟隔壁风格不一致"。


class EvalSetCreate(BaseModel):
    """建评估集。`questions` 可留空（先建集、之后再从历史挑）。"""

    name: str = Field(default="", max_length=128)
    note: str = Field(default="", max_length=2000)
    questions: list[str] = Field(default_factory=list)


class EvalCasesAdd(BaseModel):
    questions: list[str] = Field(default_factory=list)


class EvalReplayStart(BaseModel):
    """发起一次回放。

    🔴 **没有 `repeat` 字段**：v1 的 R 恒为 1（`evaluation.MAX_REPEAT`）。
    收一个会被静默忽略的入参比不收更坏 —— 界面会让管理员以为"我跑了 3 次"，
    而库里只有 1 次的样本。等 R 真的可配了再开这个口。

    `enable_masking` / `max_rows` / `as_of`：**必须在这里定死并落进快照**。
    它们决定工具拿到什么口径的数据 ⇒ 两组跑在不同口径上，"哪边好"里就混进了
    一个与技能无关的变量，而报告上完全看不出来（`evaluation.build_ctx` 那段注释）。
    """

    label: str = Field(default="", max_length=128)
    enable_masking: bool = False
    max_rows: int | None = Field(default=None, ge=1, le=5000)
    as_of: str | None = None


class EvalItemRating(BaseModel):
    """人工评分。`rating=""` = **清除**；三档见 `eval_report.RATINGS`。

    ⚠️ **可选**：不强制评完才允许看对比 —— 界面显示「已评 n / 总数」，
    统计只覆盖已评的那些。强制会让一次 40 格的对照变成必须点 40 下的表单。
    """

    rating: str = Field(default="", max_length=8)


def _eval_tenant(request: Request) -> tuple[str, str]:
    """超管门 + 本组端点的 (tenant_id, username)。**见上面第 1 条纪律。**"""
    username, tenant_id = _require_super_admin(request)
    return tenant_id, username


def _set_or_404(store: EvalStore, set_id: str, tenant_id: str) -> dict:
    """取评估集，**并校验它属于调用者的空间**。

    ⚠️ 跨空间时回 404 而**不是** 403：403 等于承认"这个 id 存在"
    （同 `_require_task` 那条既有口径）。
    """
    row = store.get_set(set_id)
    if row is None or row.get("tenant_id") != tenant_id:
        raise HTTPException(status_code=404, detail="评估集不存在")
    return row


def _run_or_404(store: EvalStore, run_id: str, tenant_id: str) -> dict:
    row = store.get_run(run_id)
    if row is None or row.get("tenant_id") != tenant_id:
        raise HTTPException(status_code=404, detail="回放不存在")
    return row


def _snapshot_for(tenant_id: str, req: EvalReplayStart) -> dict:
    """把「这一组配置到底是什麼」落成快照（设计稿 §4.3）。

    🔴 **快照必须落库，⛔ 不读"此刻"的配置**：配置是读时解析的 ⇒ 管理员改一次勾选，
    所有历史回放都会被按新配置解释，等于给过去**编造**归因（同
    `agent_turns.scenario_ids` 那条）。

    ⚠️ 这里**存整个 `agent_config` 内层块**，⛔ 不挑几个键：挑键的话，"下一批新加的
    那个配置项"会静默不进快照，而"两组到底跑在什么配置上"正是这份快照的**全部意义**。
    `scenarios_block()` 的名字叫方案，但它回的就是**整个内层块**（那处 docstring 明写）。

    ⚠️ `budgets` 取 `_effective_budget` / `_effective_context_input_max`
    （空间配置优先 → 回落平台设置）—— 就是 `run_agent` 这次真正会用的那几个数。
    报告侧拿 `max_iters` 做 `cross_check`：
    ⛔ 不能写"读报告那一刻的配置"，那会让历史回放的触顶判定跟着配置漂移。

    🆕 批 9：**`context_input_max` 必须进来**。它不进的话，两次回放可以一组跑在
    48000、另一组跑在 16000 上，而对比页**一个字都不会说** —— 读到的是
    「同一个问题，第二次回答差很多」，真凶却是"第二次装不下、丢了三条早期结果"。
    ⇒ 同一批把它并进 `budgets_differ`（那处只比 `max_iters`，漏了它等于没进）。

    ⚠️ **`skill_versions` 刻意不放进快照**：`run_agent` 每次自己算它、`add_item`
    **逐条**落库（比 run 级快照更精确，且那是"这次真的用了什么"）。
    再在快照里放一份 = 第二份真值，两者不一致时没人知道该信谁。
    """
    from ..agent.loop import _effective_budget, _effective_context_input_max
    from ..utils.agent_config_store import get_agent_config_store

    block: dict = {}
    try:
        block = get_agent_config_store().scenarios_block(tenant_id)
    except Exception:
        # 读不到 ≠ 没有。但这里**只能**落一个空块 —— 快照的定义就是"读那一刻的值"，
        # 补一个"未知"标记会让它变成一个三态形状，而下游（报告）只需要能显示。
        logger.warning("建回放快照时读空间 agent_config 失败，按空块记", exc_info=True)
    max_iters, total_timeout = _effective_budget(tenant_id)
    return {
        "agent_config": block,
        "budgets": {"max_iters": int(max_iters), "total_timeout": float(total_timeout),
                    "context_input_max": int(_effective_context_input_max(tenant_id))},
        "ctx": {"enable_masking": bool(req.enable_masking),
                "max_rows": req.max_rows, "as_of": req.as_of},
    }


@router.get("/eval/questions")
def eval_recent_questions(request: Request, limit: int = 50, days: int = 30):
    """本空间最近被问过的问题 —— 「从历史挑」的取源（设计稿 §3.2 的 v1 主路）。

    🔴 **它天生只覆盖「出过答案」的那些**（设计稿 §3.2 洞①）：`agent_turns` 的行由
    `runner._finish_after_answer` 写，那条路**只在有答案时**才走 ⇒
    **一条从头到尾没出答案的提问，在这张表里根本不存在**。
    界面上必须把这件事说出来 —— 不说的话管理员会把"这条没出现在列表里"读成
    "最近没人问过这类问题"，而真相是"问了、答不出来、所以没进这张表"。（后者恰恰是
    最该被放进评估集的一类。）

    ⚠️ **只回本空间**（与 `/stats` 的跨空间口径相反，理由见本段抬头第 1 条）：
    问题正文是业务数据，不因为调用者是超管就变成可以跨空间捞的东西。

    ⚠️ 按问题正文**去重**（同一句话问过 5 次只出一条，取最新那次）：
    评估集是一条 case 跑一遍，重复的同一句话只会浪费配额并把分桶灌水。
    保留的 `unfinished` 是**最新那次**的 —— 让人一眼看出"这条当初是做不完的"。
    """
    from ..models.agent import AgentTurn
    from ..models.base import get_meta_session

    tenant_id, _ = _eval_tenant(request)
    days = max(1, min(int(30 if days is None else days), stats.MAX_WINDOW_DAYS))
    limit = max(1, min(int(50 if limit is None else limit), 200))
    # ⚠️ **⛔ 别写成 `days or 30`**：那会**吞掉 0**（0 是合法入参，语义是"夹到 1 天"）
    # —— 本仓老坑，`agent/stats.py:148` 那段注释写的就是这条。用 `is None` 判缺失。
    # 🔴 naive 时间：本表的时间列全是**本地自然日**口径（照 `agent/stats.py:151`、
    # `agent/evaluation.py::_now()`），带 tz 会让同一份数据在两个口径下差几小时。
    cutoff = datetime.now() - timedelta(days=days)  # noqa: DTZ005

    session = get_meta_session()
    try:
        rows = (session.query(AgentTurn.question, AgentTurn.created_at,
                              AgentTurn.unfinished)
                # 🔴 下钻条件必须在 `limit` **之前**（SQLAlchemy 2.x 的契约，同
                # `stats.overview` 那段注释），否则直接抛 InvalidRequestError。
                .filter(AgentTurn.tenant_id == tenant_id,
                        AgentTurn.created_at.isnot(None),
                        AgentTurn.created_at >= cutoff)
                .order_by(AgentTurn.created_at.desc())
                # 去重要在 Python 侧做 ⇒ 得**多取一些**再剪：只取 `limit` 行的话，
                # 前面几句重复的话会把后面的真新问题挤掉，列表看起来"就这几条"。
                .limit(limit * 4).all())
    finally:
        session.close()

    seen: set[str] = set()
    out: list[dict] = []
    for q, at, unfinished in rows:
        text = (q or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append({"question": text,
                    "asked_at": at.isoformat(sep=" ", timespec="seconds") if at else "",
                    # ⚠️ 原样透出（空串 = 那次答完了）—— ⛔ 别在这里 `or "答完了"`：
                    # 那会让"没采到"与"真的没出问题"长得一样（本仓的老坑）。
                    "unfinished": unfinished or ""})
        if len(out) >= limit:
            break
    return {"questions": out, "days": days,
            # 🔴 把那个洞**随数据一起发出去**，⛔ 不让前端自己编一句：
            # 口径的唯一真值在服务端（与 `stats.overview` 的 `note` 同一条纪律）。
            "note": "只列出「出过答案」的提问 —— 一条从头到尾没出答案的提问不会出现在这里"
                    "（agent_turns 的行只在有答案时写入）。没出现在列表里 ≠ 没人问过。"}


@router.get("/eval/sets")
def eval_list_sets(request: Request):
    """本空间的评估集列表（不含用例正文 —— 列表页不需要）。"""
    tenant_id, _ = _eval_tenant(request)
    return {"sets": EvalStore().list_sets(tenant_id)}


@router.post("/eval/sets")
def eval_create_set(req: EvalSetCreate, request: Request):
    """新建评估集，可同时塞入初始用例。"""
    tenant_id, username = _eval_tenant(request)
    questions = [q for q in (req.questions or []) if (q or "").strip()]
    if len(questions) > MAX_CASES:
        raise HTTPException(status_code=400,
                            detail=f"一个评估集最多 {MAX_CASES} 条用例（收到 {len(questions)} 条）")
    store = EvalStore()
    set_id = store.create_set(tenant_id, req.name, note=req.note, created_by=username)
    ids = store.add_cases(tenant_id, set_id, questions) if questions else []
    return {"set_id": set_id, "case_ids": ids, "max_cases": MAX_CASES}


@router.get("/eval/sets/{set_id}")
def eval_get_set(set_id: str, request: Request):
    """评估集详情 + 用例（按 `seq`）。"""
    tenant_id, _ = _eval_tenant(request)
    store = EvalStore()
    row = _set_or_404(store, set_id, tenant_id)
    return {"set": row, "cases": store.cases_of(set_id), "max_cases": MAX_CASES}


@router.post("/eval/sets/{set_id}/cases")
def eval_add_cases(set_id: str, req: EvalCasesAdd, request: Request):
    """给评估集追加用例。

    🔴 **上限在这里就拦**（`start_replay` 也会拦一次，但那太晚了）：先把 30 条录进去、
    点发起时才被告知"超了 20"，而此时 10 条正文已经躺在库里了 —— 用户得自己回去删。
    """
    tenant_id, _ = _eval_tenant(request)
    store = EvalStore()
    _set_or_404(store, set_id, tenant_id)
    have = len(store.cases_of(set_id))
    incoming = [q for q in (req.questions or []) if (q or "").strip()]
    if have + len(incoming) > MAX_CASES:
        raise HTTPException(
            status_code=400,
            detail=f"一个评估集最多 {MAX_CASES} 条用例（现有 {have} 条，本次追加 {len(incoming)} 条）")
    return {"case_ids": store.add_cases(tenant_id, set_id, incoming),
            "total": have + len(incoming), "max_cases": MAX_CASES}


@router.get("/eval/sets/{set_id}/runs")
def eval_list_runs(set_id: str, request: Request):
    """这个评估集上的历次回放（对比视图的选源）＋**一条时间线**（批 14 §4.2）。

    ## 两个列表为什么都在这里

    - `runs`：**降序**（最近的在最前）—— 给"挑两次来对比"用，`EvalView` 那两个
      选择框就是它的消费者，顺序**不能动**；
    - 🆕 `timeline`：**升序**，且每一段多带三样当时的事实（那一跑用过的正文指纹 /
      勾了哪几条 / 流程 id）—— 给"**这两次之间发生了什么**"用。
    - 🆕 批 14b `changes`：**平级**的变更数组（也是升序）—— 时间线的**尾端**。

    🔴 **两个顺序是刻意的，⛔ 不是重复**：让界面自己 `reverse()` 一遍，
    就多出一份"谁负责顺序"的实现 —— 而本仓为"同一件事两处实现"付过代价。
    两条各自的顺序写在各自那一段上，谁也不用猜对方。

    ## 🆕 `changes` 为什么是**平级**的第二个数组，⛔ 不是并进 `timeline`

    两者**不是同一种东西**：`timeline` 的每一条是**一次回放**（有 id、有状态、
    有进度），`changes` 的每一条是一次**配置迁移**（没有 run、没有状态）。
    并进一个数组就得给每一段补一堆"这一条没有那两个字段"的空值，
    而读侧从此分不清"字段为空"与"这条本就没有这个字段" ——
    ⚠️ 本仓为这一条已经吃过一次亏（`enabled_*` 的三态就是这么来的）。

    代价是**归并顺序落到前端**（谁先谁后由 `created_at` 决定）。
    🔴 那份归并实现必须配一条变异（`checks/` 里的 V12），否则"变更全排到末尾"
    这种错会**静默通过** —— 而它与 M7（时间线被 `reverse()`）是同一类假绿。
    """
    tenant_id, _ = _eval_tenant(request)
    store = EvalStore()
    _set_or_404(store, set_id, tenant_id)
    from ..agent.config_changes import list_changes

    return {"runs": store.list_runs(set_id),
            "timeline": store.runs_timeline(set_id),
            # ⚠️ `tenant_id` 是**本空间**的（`_eval_tenant` 已钉死）——
            # 平台级那几条由 `list_changes` 内部一并回，⛔ 别在这里再拼一次。
            "changes": list_changes(tenant_id),
            "repeat": MAX_REPEAT}


@router.post("/eval/sets/{set_id}/runs")
async def eval_start_run(set_id: str, req: EvalReplayStart, request: Request):
    """发起一次回放（后台串行跑，立刻返回）。**`async def` 的理由见本段抬头第 2 条。**

    ⚠️ 回放**不走 SSE**（没有前端在等它），进度靠轮询本组的读面。
    """
    tenant_id, username = _eval_tenant(request)
    store = EvalStore()
    _set_or_404(store, set_id, tenant_id)
    role = request.scope.get("role", "viewer") or "viewer"
    try:
        out = start_replay(set_id=set_id, tenant_id=tenant_id, username=username,
                           role=role, label=req.label,
                           config_snapshot=_snapshot_for(tenant_id, req), store=store)
    except ValueError as e:
        # `start_replay` 用 ValueError 表达"这个集合没法跑"（空集 / 超上限）。
        # ⛔ 别 catch 成 500：那是用户输入问题，不是服务端故障。
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {**out, "repeat": MAX_REPEAT, "status": STATUS_RUNNING}


@router.get("/eval/runs/{run_id}")
def eval_get_run(run_id: str, request: Request):
    """回放进度（`done_items` / `total_items` / 四态状态 + 快照摘要）。

    ⚠️ `done_items` 的推进点是**每条跑完之后**（`evaluation._drive`）⇒ 读取方
    **别指望它实时**：一条十几秒，中途那一条算不进去。
    """
    tenant_id, _ = _eval_tenant(request)
    row = _run_or_404(EvalStore(), run_id, tenant_id)
    snap = row.get("config_snapshot") or {}
    return {"run": {**row,
                    # 快照**整块**不发（含整个 agent_config，可能很大且与"这次跑得怎么样"
                    # 无关）。发报告真正要用的那两小块。
                    "config_snapshot": None,
                    "budgets": (snap.get("budgets") or {}),
                    "ctx": (snap.get("ctx") or {}),
                    "agent_config": (snap.get("agent_config") or {})},
            "repeat": MAX_REPEAT}


@router.post("/eval/runs/{run_id}/stop")
def eval_stop_run(run_id: str, request: Request):
    """请求中止一次进行中的回放。

    🔴 **写 DB 列、由执行体在边界轮询**（同 `agent_tasks.control_req`），
    ⛔ 不是进程内信号 —— 多副本下写请求的进程与跑回放的进程可能不是同一个
    （`evaluation.request_stop` 那段注释）。⇒ 本端点可能返回 `stopped=False`
    而**那条回放明明在跑**：它在**另一个副本**上，那个副本读得到这一列，
    而本进程的 `_REPLAY_TASKS` 里没有它。⛔ 别把这个 False 当成"没在跑"。

    ⚠️ 中止的**粒度是一条 case**（`run_agent` 不带 store 时没有 K 点，
    跑到一半那条收不住）⇒ 点完可能还要等十几秒才转 `cancelled`。
    """
    tenant_id, _ = _eval_tenant(request)
    store = EvalStore()
    _run_or_404(store, run_id, tenant_id)
    return {"stopped": store.request_stop(run_id)}


@router.delete("/eval/runs/{run_id}")
def eval_delete_run(run_id: str, request: Request):
    """删掉一次回放**连同它的全部条目**（条目上的人评分一并消失）。

    🔴 **进行中的回放删不掉**（409）：执行体还在写条目，删完会留下挂在不存在的
    run 上的孤儿行（`evaluation.delete_run` 那段注释）。先「停止」，等它转终局。
    ⛔ **只删这次回放**：评估集、用例、`agent_config_changes` 都不动 —— 前两者不是
    回放的私有物，后者记的是平台状态迁移（回放只是它的读者）。
    """
    tenant_id, username = _eval_tenant(request)
    try:
        n = EvalStore().delete_run(run_id, tenant_id=tenant_id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    if n is None:
        # 跨空间也回 404（同 `_set_or_404` 的口径）。
        raise HTTPException(status_code=404, detail="回放不存在")
    from ..utils.audit_log import audit
    audit(username, "删除效果评估回放",
          f"空间={tenant_id} 回放={run_id} 条目={n}",
          request.client.host if request.client else "")
    return {"deleted": True, "run_id": run_id, "items": n}


@router.get("/eval/runs/{run_id}/report")
def eval_report_of_run(run_id: str, request: Request):
    """一次回放的**单组**成效收口（分桶 / 三态 / 数值并列）。

    🔴 `max_iters` 取的是**这次回放自己的**预算（快照里的），⛔ 不是"此刻的配置"：
    用它去解释历史回放的 `iters == max_iters` 等于给过去**编造**归因。
    """
    tenant_id, _ = _eval_tenant(request)
    store = EvalStore()
    row = _run_or_404(store, run_id, tenant_id)
    snap = row.get("config_snapshot") or {}
    max_iters = (snap.get("budgets") or {}).get("max_iters")
    items = store.items_of(run_id)
    return {"run": {k: row[k] for k in
                    ("id", "set_id", "label", "status", "done_items",
                     "total_items", "created_at", "finished_at")},
            "repeat": MAX_REPEAT,
            "max_iters": max_iters,
            "min_cases": eval_report.MIN_CASES,
            "summary": eval_report.summarize(items, max_iters=max_iters)}


@router.get("/eval/compare")
def eval_compare(a: str, b: str, request: Request):
    """两次回放**逐条配对**（设计稿 §5.3 / §5.4）。

    - `a` / `b`：两个 `run_id`。**必须同属一个评估集** —— 配对的分组键是
      `case_id`，两个集合的 case 是两批不同的问题，配出来的表是**假的对应关系**。

    🔴 返回里**没有** `winner` / `delta` / "改善"：这是**配对观察**，不是随机实验
    （模型有随机性、两组之间还有时间差）。"哪边好"由人看 —— 见 `eval_report.py` 抬头。
    """
    tenant_id, _ = _eval_tenant(request)
    store = EvalStore()
    if a == b:
        raise HTTPException(status_code=400, detail="两次回放不能是同一次")
    run_a = _run_or_404(store, a, tenant_id)
    run_b = _run_or_404(store, b, tenant_id)
    if run_a.get("set_id") != run_b.get("set_id"):
        raise HTTPException(status_code=400, detail="两次回放不属于同一个评估集，无法逐条配对")

    def _budget(row: dict):
        return (row.get("config_snapshot") or {}).get("budgets") or {}

    items_a = store.items_of(a)
    items_b = store.items_of(b)
    ba, bb = _budget(run_a), _budget(run_b)
    # ⚠️ **两组预算不同时要说出来**：那时两侧的 `iters == max_iters` 是两个不同的数，
    # 数值并列会出现"看起来 A 触顶更多"的假象。⛔ 不在这里拦（配置对比正是本功能
    # 的用途之一），只如实上报，让读的人知道该不该看那一列。
    return {
        "a": {"id": run_a["id"], "label": run_a["label"], "status": run_a["status"],
              "created_at": run_a["created_at"], "finished_at": run_a["finished_at"],
              "max_iters": ba.get("max_iters"), "total_timeout": ba.get("total_timeout"),
              "context_input_max": ba.get("context_input_max")},
        "b": {"id": run_b["id"], "label": run_b["label"], "status": run_b["status"],
              "created_at": run_b["created_at"], "finished_at": run_b["finished_at"],
              "max_iters": bb.get("max_iters"), "total_timeout": bb.get("total_timeout"),
              "context_input_max": bb.get("context_input_max")},
        # 🆕 批 9：**三个都要比**。⚠️ 只比 `max_iters` 是这条断言原来唯一守着的东西，
        # 而它当时是对的（那时只有一对预算）；现在预算不止一对 ⇒ 漏比的后果是
        # "两组跑在不同上下文上限上，对比页一声不响"（见上面快照那处 docstring）。
        # ⚠️ 缺键走 `None`：老快照**没有** `context_input_max`（批 9 之前的回放）
        # ⇒ 两边都是 `None` ⇒ `!=` 为假 ⇒ 如实报"没差异"。
        # ⛔ 别为了"更稳"塞一个默认值（例如拿平台默认兜底）：那会把"两边都未知"
        # 画成"两边都是 48000"，而它们可能真的跑在不同的数上。
        "budgets_differ": (ba.get("max_iters") != bb.get("max_iters")
                           or ba.get("total_timeout") != bb.get("total_timeout")
                           or ba.get("context_input_max") != bb.get("context_input_max")),
        "summary_a": eval_report.summarize(items_a, max_iters=ba.get("max_iters")),
        "summary_b": eval_report.summarize(items_b, max_iters=bb.get("max_iters")),
        "compare": eval_report.compare(items_a, items_b, store.cases_of(run_a["set_id"])),
        "min_cases": eval_report.MIN_CASES,
        "repeat": MAX_REPEAT,
    }


@router.post("/eval/items/{item_id}/rating")
def eval_rate_item(item_id: str, req: EvalItemRating, request: Request):
    """给**一条回放答案**打人评分（好 / 一般 / 差 / 清除），仅超管、仅本空间。

    🔴 这是设计稿 §5.4「哪边好由人看」的**唯一落点**：平台只**存人的判断并计数**，
    ⛔ 不据此算胜出方 / 综合分 / 改善幅度 —— 那会把一份配对观察包装成一次随机实验
    （`eval_report.py` 抬头那段）。评分落在 **item** 上（⛔ 不是配对），
    所以同一条答案在任意两次对比里看到时，人给的判断是同一份。

    ⚠️ 评分**可选**：`summary.human` 同时回三档计数与 `rated/unrated` 覆盖度。
    """
    tenant_id, username = _eval_tenant(request)
    rating = (req.rating or "").strip()
    if rating and rating not in eval_report.RATINGS:
        raise HTTPException(
            status_code=400,
            detail=f"评分只能是 {'/'.join(eval_report.RATINGS)} 或空串（清除）")
    out = EvalStore().rate_item(item_id=item_id, tenant_id=tenant_id,
                                rating=rating, username=username)
    if out is None:
        # 跨空间也回 404（同 `_set_or_404` 的口径：403 等于承认这个 id 存在）。
        raise HTTPException(status_code=404, detail="回放条目不存在")
    return out
