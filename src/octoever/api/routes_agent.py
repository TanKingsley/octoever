"""智能调度的 HTTP 面 —— **第 4 个模块自己的**端点。

## 🔴 为什么必须有自己的端点，而不是复用 `/api/v1/query/stream`

初版方案让 agent 挂在数据问答的路径下加个模式按钮。那条路径在
`cost/store.py` 的 `MODULE_ROUTES` 里**已经归 `nl2sql`**，而
`tests/test_module_routes_coverage.py` 断言**任意两个模块的路径集合无交集**
⇒ agent 会变成一个**没有任何属于自己的端点、因而关不掉的模块** ——
正是那个测试专门防的「静默漏门」。有了 `/api/v1/agent/*`，
`require_module("agent")` 才第一次有地方可挂。

## 端点

| 端点 | 用途 |
|---|---|
| `POST /agent/run` | 一次提问（SSE 流式），可续在既有会话线程上 |
| `GET  /agent/tools` | 本空间**实际可用**的工具清单（含「为空时的原因」） |
| `GET  /agent/conversation` | 当前会话线程 + 轮次 —— 供前端**刷新恢复** |
| `POST /agent/conversation` | 新建一条空线程 —— 「新对话」调它 |

⚠️ `tests/test_module_routes_coverage.py::test_gate_covers_every_module_route`
原本要求每个模块 `n >= 5` 个挂闸端点 —— 那是**按前三个模块的体量标定的经验值**。
本模块端点数按模块声明的表走（见 `MODULE_GATE_FLOOR`），**不为凑数加端点**：
凑出来的端点没有用户，只会变成要维护的面。

## 🔴 会话归属与 404（见 `agent/conversation_store.py`）

`conversation_id` 从**客户端**来，所以作用域校验必须发生在**查库的 WHERE 里**，
不符一律 **404**（不是 403 —— 403 等于承认「这条 id 存在」，可被枚举）。
这一点由 `AgentConversationStore` 内置承担，端点层只把 `None` 翻译成 404。

⚠️ 校验**必须在 handler 体内、`return StreamingResponse` 之前**完成 ——
流一旦开始就改不了状态码，越权会退化成流内的一条 `error` 事件（200 + 假成功）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import AsyncGenerator

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from ..agent.conversation_store import AgentConversationStore
from ..agent.loop import run_agent
from ..agent.registry import ToolCtx
from ..agent.tools import build_tools, empty_toolset_reason
from ..utils.module_gate import require_module
from ..utils.tracing import trace_context
from .deps import audit_action, get_tenant
from .schemas import AgentRunRequest

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agent")

# 🔴 逐端点挂闸（不能整片 router 挂 —— 整个模块的端点都是业务端点，这里其实可以整片挂，
# 但保持与 routes_query 同一形态，将来加 `/agent/health` 之类的平台端点时不必回头改）。
_GATE = [Depends(require_module("agent"))]


def _current_user(request: Request) -> str:
    """当前登录用户名 —— agent 会话的归属维度。

    🔴 取不到时**必须报错**，绝不能回落空串。照抄 `api/routes_alerts.py:_current_user`
    的同一条判例：agent 线程按 `(tenant_id, username)` 存，空串在唯一性上**是一个桶**，
    静默回落会让同租户所有无用户名的调用者**共用一条线程** —— A 的问答被 B 看到。

    ⚠️ 本模块其余地方（`_build_ctx` / `list_tools`）仍用 `scope.get("username", "")`，
    那是**工具侧**的调用者标识（空串只会让计费归属变粗，不会串数据），与本函数用途不同。
    """
    username = (request.scope.get("username") or "").strip()
    if not username:
        raise HTTPException(status_code=400, detail="无法识别当前用户")
    return username


def _store(request: Request) -> AgentConversationStore:
    """本请求作用域内的会话 store —— 租户 + 用户都在这里定死。"""
    return AgentConversationStore(get_tenant(request), _current_user(request))


def _build_ctx(req: AgentRunRequest, request: Request) -> ToolCtx:
    """从**请求上下文**派生 `ToolCtx` —— 工具能用的每个能力口径都在这里定死。

    🔴 这个函数是「模型碰不到服务端口径」那条红线的**唯一注入点**：
    `tenant_id` / `username` / `role` 来自认证中间件（不是请求体），
    `enable_masking` / `max_rows` 来自显式入参，工具 schema 里一个都没有。
    """
    return ToolCtx(
        tenant_id=get_tenant(request),
        username=request.scope.get("username", "") or "",
        role=request.scope.get("role", "viewer") or "viewer",
        datasource_id=req.datasource_id,
        db_name=req.db_name,
        db_names=req.db_names,
        kb_id=req.kb_id,
        folder_id=req.folder_id,
        enable_masking=req.enable_masking,
        max_rows=req.max_rows,
        as_of=req.as_of,
    )


@router.get("/tools", dependencies=_GATE)
async def list_tools(request: Request):
    """本空间**实际可用**的工具清单。

    🔴 工具集为空时**必须给出原因**（`note`），不能返回一个空数组了事 ——
    「没开通模块」和「模型没选工具」的排障路径完全不同，
    混在一起用户只会看到 agent「答非所问」（见 `agent/tools.py`）。
    """
    # 这里的 ctx 只为装配用（`build_tools` 只读 tenant_id），字段留空即可 ——
    # 工具清单不该因为「这次没选数据源」而变。
    ctx = ToolCtx(tenant_id=get_tenant(request),
                  username=request.scope.get("username", "") or "",
                  role=request.scope.get("role", "viewer") or "viewer")
    specs = build_tools(ctx.tenant_id, ctx)
    return {
        "tools": [
            {"name": s.name, "description": s.description,
             "readonly": s.readonly, "side_effect": s.side_effect}
            for s in specs
        ],
        "count": len(specs),
        "note": "" if specs else empty_toolset_reason(ctx.tenant_id),
        # 🔴 这里**故意不再回** `can_configure_external_tools`。
        # 它是**平台级**能力旗标，而本端点挂着 `require_module("agent")`：
        # 「智能调度」一关，整个端点 403 ⇒ 旗标在最需要它的场景（超管进未开通空间）
        # 恰恰取不到。它现在由 `GET /api/v1/auth/me` 下发（平台级旗标挂平台级端点），
        # 那边**没挂模块闸**。别为了"方便"在这里补一份 —— 两处并存 = 两份真值。
    }


@router.post("/run", dependencies=_GATE)
async def agent_run(req: AgentRunRequest, request: Request):
    """一次提问：模型自主决定调哪些工具、调几次，最后合成一个答案。

    SSE 事件（`data: {...}\\n\\n`）：
    | stage | 载荷 |
    |---|---|
    | `think` | `{text, step}` —— 工具集为空时的原因说明 |
    | `llm_delta` | 与 `/query/stream` **逐字同形**，前端复用同一套渲染 |
    | `tool_call` | `{tool, args, idx}` —— 只推进度，**不推全文** |
    | `tool_result` | `{tool, ok, summary, elapsed_ms, idx}` |
    | `done` | 见下方 payload（含回吐的 `conversation_id`） |
    | `error` | `{error, code}` —— 流已开始，改不了状态码 |

    🔴 **闸门关闭时不会走到这里** —— `require_module` 是 FastAPI 依赖，
    在 handler 之前执行，返回真正的 **403**（不是流内 error 事件）。
    """
    # ── 会话解析：必须在返回 StreamingResponse **之前**做完 ──────────────
    # 流一旦开始就改不了状态码 —— 越权会退化成流内的一条 error 事件（200 + 假成功），
    # 既测不出 404，也让「被拒」和「跑挂了」在前端长得一样。
    store = _store(request)
    conv_id = req.conversation_id or ""
    if conv_id:
        if not store.owns(conv_id):
            # 🔴 404 而不是 403：403 等于承认「这条 id 存在，只是不归你」（照
            # `routes_alerts._require_rule_in_scope` 的成文教义）。响应体里**不含**
            # 那条线程的任何内容。
            raise HTTPException(status_code=404, detail="会话不存在")
    else:
        # 懒建：客户端第一次提问（或没调过 POST /conversation）时开一条新线程
        conv_id = store.create()
    # 取历史也在这里做：DB 读放在 handler 里，流里只剩推理与落库
    history = store.history(conv_id)

    async def event_stream() -> AsyncGenerator[str, None]:
        request_id = uuid.uuid4().hex[:8]
        username = request.scope.get("username", "") or ""
        logger.info(f"[{request_id}] 智能调度: {req.question[:100]}")

        queue: asyncio.Queue[dict] = asyncio.Queue()

        def _collect(data: dict) -> None:
            try:
                queue.put_nowait(data)
            except asyncio.QueueFull:  # pragma: no cover —— 无界队列，不会满
                pass

        async def _drive() -> None:
            t0 = time.perf_counter()
            try:
                out = await run_agent(req.question, _build_ctx(req, request),
                                      history=history, on_event=_collect)
                # 🔴 **恰好一条**审计：工具内部的 `run_pipeline` 走 `record=False`
                # 不写审计（见 api/pipeline.py 的 `record` docstring），所以这次提问
                # 在审计里只有这一行。轨迹进 detail，便于事后复盘模型调了什么。
                _trace = "；".join(
                    f"{t['tool']}({'成功' if t['ok'] else '失败'},{t['elapsed_ms']}ms)"
                    for t in out["agent_trace"]
                )
                audit_action(
                    request, "智能调度",
                    f"提问: {req.question[:80]}"
                    + (f" | 工具: {_trace}" if _trace else " | 未调用工具")
                    + (f" | 未完成: {out['unfinished']}" if out["unfinished"] else ""),
                )
                # 🔴 落库**先于** `done`，且**不在**下面那个裸 except 的射程内：
                #   · 先于 done —— 客户端中途断开时 task 会被取消，落库得抢在取消之前；
                #   · 不受裸 except 波及 —— 那段会把流降级成 error 事件，
                #     DB 抖一下就等于让用户**丢掉一个已经生成好的答案**。
                # `append_turn` 自己吞异常只记日志并返回 bool，这里再包一层是防它
                # 之外的意外（如 import 失败）把正常流程带崩。
                try:
                    _ok = store.append_turn(
                        conv_id,
                        question=req.question,
                        answer=out["answer"],
                        trace=out["agent_trace"],
                        unfinished=out["unfinished"],
                        iters=out["iters"],
                        elapsed_ms=round((time.perf_counter() - t0) * 1000),
                    )
                    if not _ok:
                        logger.warning(f"[{request_id}] 会话 {conv_id} 轮次未落库")
                except Exception:  # noqa: BLE001 —— 见上：落库失败不许连累答案
                    logger.exception(f"[{request_id}] 落库抛出未预期异常")

                await queue.put({
                    "stage": "done",
                    "conversation_id": conv_id,
                    "answer": out["answer"],
                    "agent_trace": out["agent_trace"],
                    "tools_available": out["tools_available"],
                    "note": out["note"],
                    "unfinished": out["unfinished"],
                    "iters": out["iters"],
                    "total_elapsed_ms": round((time.perf_counter() - t0) * 1000),
                })
            except Exception:
                # 裸 except 是**有意**的：流已经开始，状态码改不了，任何异常都只能
                # 降级成流内的一条 error 事件。
                # 这里**不加** `noqa: BLE001` —— 下面调了 `logger.exception`，ruff 对
                # 「记了堆栈的裸 except」本就放行；加了反而会被 RUF100 报成无用指令。
                logger.exception(f"[{request_id}] 智能调度失败")
                await queue.put({
                    "stage": "error",
                    "error": "智能调度处理失败，请检查服务日志",
                    "code": "agent_failed",
                })

        # B6：create_task 在本 context 内 ⇒ 后台任务继承 trace_id（照抄 /query/stream）
        with trace_context(f"agent-{request_id}"):
            task = asyncio.create_task(_drive())

        # 首条 SSE 注释：强制 flush，防止 iOS Safari 缓冲（照抄 /query/stream）
        yield ":ok\n\n"

        while True:
            ev = await queue.get()
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
            if ev.get("stage") in ("done", "error"):
                break

        await task

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/conversation", dependencies=_GATE)
async def get_conversation(request: Request):
    """当前会话线程 + 它的轮次 —— 供前端**刷新恢复**。

    🔴 **没有 `conversation_id` 入参**：这是「当前线程」而不是「某条线程」，
    所以这条路径**天然没有可枚举的面**（真正的注入点在 `POST /agent/run` 收的
    `conversation_id`，那里才需要作用域校验）。「当前」= `updated_at` 最新的一条。

    ⚠️ **无线程时返回 `{conversation_id: "", turns: []}`，不是 404** ——
    新用户首屏就是这个状态，写成 404 会让前端首次进入就报错。

    ⚠️ 刻意**不回吐** `tools_available` / `note`：那只依赖租户、与会话无关，
    已有 `GET /agent/tools` 负责。塞进来等于把 `build_tools` 的装配规则复制到第二个
    端点，将来改装配口径时两处必然漂移。
    """
    conv_id, turns = _store(request).current()
    return {"conversation_id": conv_id, "turns": turns, "count": len(turns)}


@router.post("/conversation", dependencies=_GATE)
async def new_conversation(request: Request):
    """新建一条**空**线程并返回 id —— 「新对话」按钮调它。

    🔴 **这个端点是必要的，不是多出来的一个口。** 若「新对话」只在前端清空本地状态、
    等下次 run 时靠 `conversation_id=null` 懒建，那么用户**点完「新对话」没提问就刷新**，
    `GET /agent/conversation` 仍会按 `updated_at` 返回**数据库里最新那条旧线程** ——
    「新对话」静默失效。所以「新对话」必须是**服务端动作**。

    🔴 轮转语义（D1）：**总是**新建，不复用当前线程、也不删旧的。
    旧线程仍在库里（为将来做会话列表预留），但本批没有任何 UI 能走到它。
    """
    return {"conversation_id": _store(request).create()}
