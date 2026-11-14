"""NL2SQL 效果评估的管理面（读取 + 标注 + 发起回放）。

| 端点 | 用途 |
|---|---|
| `GET /nl2sql-eval/sets` | 本空间的评估集 |
| `DELETE /nl2sql-eval/sets/{id}` | 删整套（用例 / 历史批次 / 条目 / 决定一起删；有批次在跑 ⇒ 409） |
| `GET /nl2sql-eval/sets/{id}/cases` | 评估集里的用例 |
| `PUT /nl2sql-eval/sets/{id}/cases/{case_id}` | 改用例（问题 / 标准 SQL / 备注） |
| `DELETE /nl2sql-eval/sets/{id}/cases/{case_id}` | 删用例（那条候选打回标注队列） |
| `POST /nl2sql-eval/runs` | **发起**一批回放（立即返回 run_id） |
| `GET /nl2sql-eval/runs?set_id=` | 回放批次列表（含终局汇总） |
| `GET /nl2sql-eval/runs/{id}` | 单批报告（逐条明细 + 汇总） |
| `POST /nl2sql-eval/runs/{id}/items/{item_id}/rating` | 人工抽验 |
| `GET /nl2sql-eval/candidates` | 标注队列（历史对话里的待确认候选） |
| `GET /nl2sql-eval/review-stats` | 队列徽标（待标注 / 已采纳 / 已放弃） |
| `POST /nl2sql-eval/candidates/adopt` | 认证为标准答案（建用例 + 记决定） |
| `POST /nl2sql-eval/candidates/reject` | 不采纳 |

## 发起回放怎么跑

跑一批要连着调 LLM、跑几十上百条 SQL，是**分钟级**的任务。所以 `POST /runs`
**先建批次行 + 立即返回 run_id**，真正的回放丢给 `asyncio.create_task`；界面拿
run_id 轮询 `GET /runs/{id}` 看 `done_items / total_items`。

🔴 三件必须做到的事（否则会静默留一个永远 `running` 的批次）：
1. **强引用**：`create_task` 的返回对象必须存进模块级 dict，否则可能被 GC 掉；
2. **异常兜底**：任务里 `except` 后调 `mark_run_failed`，把批次收尾成 `failed`；
3. **并发闸**：同一评估集同时只允许一批 —— 进程内字典判 `done()`（快路径），
   **再加一道落库检查**（`ev.active_run`）：CLI 是另一个进程，字典管不到它。

🔴 **重启留下的僵尸批次**：任务随进程消失，批次行留在 `running`。落库闸门若
不判活，这批会把新批卡死 60 分钟以上 —— 所以判据是「`running` **且** 开始于
`STALE_RUN_MINUTES`（60）分钟内」；超龄的在下一次开批时由 `expire_stale_runs`
收成 `failed`（⛔ 不写 summary，全 0 会被读成「全部答错」）。
⛔ 不要为此上分布式锁，也**不要**用 `agent_tasks` 那套六态：语义不同。

## 权限

复用 `routes._require_admin`（`admin` + `super_admin`）。**受众是业务管理员**：
标注是空间内的业务动作，不该要求超管账号。超管用现有的
`POST /auth/switch-tenant` 切到目标空间后，`request.scope["tenant_id"]` 就是目标空间，
本路由**不需要**跨空间参数。**跨空间一律 404**：403 等于承认"这个 id 存在"
（同 `_require_task` 的口径）。

## 标注队列的判据

历史对话只是**候选**：当时生成的 SQL 是模型写的，算法上不能当标准答案。
`adopt` = 人确认（可改写）后建一条 `nl2sql_eval_cases`；`reject` = 只记决定。
待标注列表 = 有 SQL 的对话轮次 − 已决定的 − 问题已在 `cases` 里的。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import nl2sql_eval as ev
from .routes import _require_admin

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/nl2sql-eval", tags=["nl2sql-eval-admin"])

# 🔴 强引用：`asyncio.create_task` 返回的对象没人持有就可能被 GC 掉（任务半路消失）。
# 键 = set_id（顺带当并发闸），值 = 任务本身。
_ACTIVE: dict[str, asyncio.Task] = {}


def _ctx(request: Request) -> tuple[str, str]:
    username, tenant_id, _is_super = _require_admin(request)
    return tenant_id, username


def _audit(request: Request, action: str, detail: str) -> None:
    """评估集的写操作落审计（2026-10-25 补齐）。

    ⚠️ 只记**已经成功**的写：本模块的失败路径都在 raise 之前，不会走到这里。
    detail 只放 id / 计数，⛔ 不放问题原文或标准 SQL（那是业务数据）。
    """
    from ..utils.audit_log import audit
    client = getattr(request, "client", None)   # fake Request（单测）没有 client
    audit(request.scope.get("username", ""), action, detail,
          client.host if client else "")


@router.get("/sets")
def list_sets(request: Request):
    tenant_id, _ = _ctx(request)
    return {"items": [ev.get_set(s["id"], tenant_id) for s in ev.list_sets(tenant_id)]}


@router.get("/sets/{set_id}/cases")
def list_cases(request: Request, set_id: str):
    tenant_id, _ = _ctx(request)
    if ev.get_set(set_id, tenant_id) is None:
        raise HTTPException(status_code=404, detail="评估集不存在")
    return {"items": ev.list_cases(set_id, tenant_id)}


class CaseIn(BaseModel):
    """三字段都可省略：只改其中一处（`None` = 不动）。"""

    question: str | None = None
    expected_sql: str | None = None
    note: str | None = None


@router.put("/sets/{set_id}/cases/{case_id}")
def update_case(request: Request, set_id: str, case_id: str, body: CaseIn):
    tenant_id, _ = _ctx(request)
    try:
        out = ev.update_case(set_id, case_id, tenant_id,
                             question=body.question,
                             expected_sql=body.expected_sql,
                             note=body.note)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    _audit(request, "修改评估用例", f"set={set_id} case={case_id}")
    return out


@router.delete("/sets/{set_id}/cases/{case_id}")
def delete_case(request: Request, set_id: str, case_id: str):
    tenant_id, _ = _ctx(request)
    if not ev.delete_case(set_id, case_id, tenant_id):
        raise HTTPException(status_code=404, detail="用例不存在")
    _audit(request, "删除评估用例", f"set={set_id} case={case_id}")
    return {"ok": True}


@router.delete("/sets/{set_id}")
def delete_set(request: Request, set_id: str):
    """删一整套（用例 / 历史批次 / 条目 / 标注决定一起删，见 `ev.delete_set`）。

    ⚠️ 有批次在跑时拒绝：那边的任务会继续往已删的集里写条目。
    """
    tenant_id, _ = _ctx(request)
    if ev.active_run(set_id, tenant_id) is not None:
        raise HTTPException(status_code=409, detail="该评估集有一批正在跑，等它结束再删")
    if not ev.delete_set(set_id, tenant_id):
        raise HTTPException(status_code=404, detail="评估集不存在")
    _audit(request, "删除评估集", f"set={set_id}")
    return {"ok": True}


class RunIn(BaseModel):
    set_id: str
    label: str = ""
    limit: int | None = None
    # 🔴 本批的实验臂：默认关（= 与历史批次逐字节一致）。会同时落进
    # `config_snapshot`，否则库里分不清这一批是 on 还是 off。
    use_ontology: bool = False
    # 评测可比性：多候选是随机源，同配置重跑会抖几道题。为空 = 用全局配置。
    candidates: int | None = None


@router.post("/runs")
async def start_run(request: Request, body: RunIn):
    """发起一批回放：**立即**返回 run_id，回放在后台跑（界面上轮询 `GET /runs/{id}`）。"""
    tenant_id, username = _ctx(request)
    if ev.get_set(body.set_id, tenant_id) is None:
        raise HTTPException(status_code=404, detail="评估集不存在")

    prev = _ACTIVE.get(body.set_id)
    if prev is not None and not prev.done():
        raise HTTPException(status_code=409, detail="该评估集已有一批正在跑，等它结束")
    _ACTIVE.pop(body.set_id, None)
    # 进程内的 `_ACTIVE` 管不到 CLI；这里再按库查一次，让 409 同步返回
    # （否则要等后台任务抛错，前端只会看到轮询 404）。
    ev.expire_stale_runs(body.set_id, tenant_id)
    busy = ev.active_run(body.set_id, tenant_id)
    if busy is not None:
        raise HTTPException(status_code=409, detail="该评估集已有一批正在跑（命令行那边发起的），等它结束")

    run_id = ev.new_run_id()

    async def _job() -> None:
        try:
            await ev.run_eval(body.set_id, tenant_id, username=username,
                              label=body.label, limit=body.limit, run_id=run_id,
                              use_ontology=body.use_ontology,
                              candidates=body.candidates)
        except Exception as e:  # 后台任务没人接异常，必须自己收尾
            logger.exception(f"NL2SQL 评测批次失败 {run_id}")
            ev.mark_run_failed(run_id, e)
        finally:
            _ACTIVE.pop(body.set_id, None)

    _ACTIVE[body.set_id] = asyncio.create_task(_job())
    _audit(request, "运行效果评估",
           f"set={body.set_id} run={run_id} label={body.label[:40]} limit={body.limit}")
    return {"run_id": run_id, "set_id": body.set_id}


@router.get("/runs")
def list_runs(request: Request, set_id: str = "", limit: int = 50):
    tenant_id, _ = _ctx(request)
    return {"items": ev.list_runs(set_id, tenant_id, limit=max(1, min(limit, 200)))}


@router.get("/runs/{run_id}")
def get_report(request: Request, run_id: str):
    tenant_id, _ = _ctx(request)
    rep = ev.report(run_id, tenant_id)
    if rep is None:
        raise HTTPException(status_code=404, detail="回放批次不存在")
    return rep


class RatingIn(BaseModel):
    rating: str = Field(..., description="good | fair | bad | ''（清除）")


@router.post("/runs/{run_id}/items/{item_id}/rating")
def rate_item(request: Request, run_id: str, item_id: str, body: RatingIn):
    tenant_id, username = _ctx(request)
    rep = ev.get_run(run_id, tenant_id)
    if rep is None:
        raise HTTPException(status_code=404, detail="回放批次不存在")
    try:
        ok = ev.set_item_rating(item_id, body.rating, username, tenant_id, run_id=run_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if not ok:
        raise HTTPException(status_code=404, detail="条目不存在")
    _audit(request, "抽验评估结果",
           f"run={run_id} item={item_id} rating={body.rating or '清除'}")
    return {"ok": True}


@router.get("/candidates")
def list_candidates(request: Request, source: str = "turn", limit: int = 50,
                    offset: int = 0,
                    bucket: Literal["executed", "failed", "unrecorded", "all"] = "executed",
                    include_junk: bool = False):
    """`bucket` 三档 + `all`；`include_junk` 才把压测序号 / 自动生成的问题放进来。"""
    tenant_id, _ = _ctx(request)
    return ev.list_candidates(tenant_id, limit=limit, offset=offset, source=source,
                              bucket=bucket, include_junk=include_junk)


@router.get("/review-stats")
def review_stats(request: Request):
    tenant_id, _ = _ctx(request)
    return ev.annotation_stats(tenant_id)


class AdoptIn(BaseModel):
    source: str = "turn"
    source_id: str
    # 人改写后的标准 SQL。空 = 采纳候选自己的 SQL。
    expected_sql: str = ""
    question: str = ""
    set_id: str | None = None
    # True = 覆盖已有决定（唯一纠错通道；默认幂等不改）。
    overwrite: bool = False
    # 数据源只能由人指定：对话轮次本身没记数据源（`ConversationTurn` 无该列），
    # 不钉住就会回落到默认库 ⇒ 整批复现跑在**错的库**上。只在**首次**建标注集时生效。
    datasource_id: str | None = None
    db_name: str | None = None
    db_names: list[str] | None = None


@router.post("/candidates/adopt")
def adopt_candidate(request: Request, body: AdoptIn):
    tenant_id, username = _ctx(request)
    try:
        out = ev.adopt_candidate(
            tenant_id, source_id=body.source_id, expected_sql=body.expected_sql,
            question=body.question, username=username, set_id=body.set_id,
            source=body.source, overwrite=body.overwrite,
            datasource_id=body.datasource_id, db_name=body.db_name,
            db_names=body.db_names,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    _audit(request, "采纳评估用例",
           f"source={body.source} id={body.source_id} set={body.set_id or '(自动)'}")
    return out


class RejectIn(BaseModel):
    source: str = "turn"
    source_id: str
    note: str = ""


@router.post("/candidates/reject")
def reject_candidate(request: Request, body: RejectIn):
    tenant_id, username = _ctx(request)
    try:
        out = ev.reject_candidate(
            tenant_id, source_id=body.source_id, username=username,
            note=body.note, source=body.source,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    _audit(request, "拒绝评估用例", f"source={body.source} id={body.source_id}")
    return out
