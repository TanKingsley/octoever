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
| `GET  /agent/tasks` | 🆕 阶段 2：**非终态**的任务列表 —— 刷新后据此找回「还在跑的那个」 |
| `GET  /agent/tasks/{id}` | 🆕 单条任务（含待决的人工确认） |
| `POST /agent/tasks/{id}/pause` · `/stop` | 🆕 请求暂停 / 终止（**202，不等执行体**） |
| `POST /agent/tasks/{id}/resume` | 🆕 从断点恢复（幂等：并发只有一次 202，其余 409） |
| `POST /agent/tasks/{id}/decisions/{did}/approve` · `/reject` | 🆕 人工确认（HITL） |

⚠️ `tests/test_module_routes_coverage.py::test_gate_covers_every_module_route`
原本要求每个模块 `n >= 5` 个挂闸端点 —— 那是**按前三个模块的体量标定的经验值**。
本模块端点数按模块声明的表走（见 `MODULE_GATE_FLOOR`），**不为凑数加端点**：
凑出来的端点没有用户，只会变成要维护的面。
🆕 阶段 2 把下限从 4 抬到 11（**不是计划稿写的 10** —— 上面表里数出来是
4 老 + 7 新，按实际个数写，`MODULE_GATE_FLOOR` 里那段注释有完整交代）。

## 🔴 控制类端点一律 **202 + 结果字符串**，绝不阻塞等执行体

暂停 / 终止 / 恢复都不能同步等执行体 —— 不可重放的工具在途时，最坏要等
**那个工具自己的超时上限**（`agent_tool_timeout`，默认 30s 量级），
端点会长时间挂住，用户看到的是「按钮坏了」。所以：写请求 → 立刻 202 →
前端轮询 `GET /agent/tasks/{id}` 看状态（本批明确**不做**订阅式
`GET /tasks/{id}/stream`：它要追加一张事件表，写放大极大）。

⚠️ 202 只代表**请求已被受理**（信号写进 DB 了 / CAS 赢了），
**不代表执行体已经处理完**。这条在 `task_store.request_control` 的 docstring 里也写了 ——
两处必须一致，否则前端会以为 202 就是「已暂停」。

## 🔴 所有权是这些端点的唯一守卫（不是角色）

`require_permission` 在这里用不上（`utils/permissions.py:56` 是普通函数、不是依赖），
而**正当的守卫本来就是所有权**：能暂停「我自己的提问」与「别人的提问」是两件事，
后者属于**跨用户 HITL**，本批明确不做（要做必须新增独立权限 ——
⛔ 绝不复用「能配 MCP」那个：「能配置外部工具」与「能读业务会话」是两件事）。
作用域全部写在 `AgentTaskStore` 的 `WHERE` 里 ⇒ 越权一律 **404**（不是 403）。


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
import uuid
from collections.abc import AsyncGenerator

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from ..agent import runner
from ..agent.conversation_store import AgentConversationStore
from ..agent.registry import ToolCtx
from ..agent.task_store import (
    CONTROL_PAUSE,
    CONTROL_STOP,
    AgentTaskStore,
)
from ..agent.tools import build_tools, empty_toolset_reason

# 🔴 租约由**组装根**注入给执行体（`runner.begin_resume(lock=...)`），原因是
# `agent/` 不许 import `crawl.*`（`tests/test_agent_tools.py` 的 AST 硬闸）——
# 而租约名的折叠函数（`crawl/locks.py::_lock_key`）也必须只有一份。
# ⚠️ 在**本文件**（路由层）模块级 import 是安全的：`crawl/__init__.py` 是一个
# 纯 docstring（95 字节），`crawl/locks.py` 只 import `config` + `sqlalchemy`
# ⇒ 不会把爬虫的整条装配链拖进来（也不会踩 `api/__init__` 那个
# partially-initialized 的坑）。
from ..crawl.locks import distributed_lock
from ..utils.module_gate import require_module
from ..utils.tracing import trace_context
from .deps import get_tenant
from .schemas import AgentRunRequest

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agent")

# 🔴 逐端点挂闸（不能整片 router 挂 —— 整个模块的端点都是业务端点，这里其实可以整片挂，
# 但保持与 routes_query 同一形态，将来加 `/agent/health` 之类的平台端点时不必回头改）。
_GATE = [Depends(require_module("agent"))]

def _terminal_stages() -> tuple[str, ...]:
    """排干循环据此判定「流到此结束」= 执行体自己会发的阶段 **加上** 本文件发的 `error`。

    🔴 **从 `runner.TERMINAL_STAGES` 派生，不要手抄一份**：抄的那份会在
    「执行体新增了一个终止阶段而这里忘了加」时让客户端挂在永不结束的流上
    —— 表现是界面永远转圈，而日志里一切正常。

    ⚠️ 写成**函数**（调用时读）而不是模块级常量：`runner` 自己（间接经
    `agent/loop.py` → `api.pipeline`）会触发 `octoever.api.__init__`，
    于是「先 import `runner`」这条路走到这里时，`runner` 只初始化到一半
    ⇒ 模块级读会 `AttributeError: partially initialized module`（实测）。
    """
    return (*runner.TERMINAL_STAGES, "error")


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
    | `task` | 🆕 阶段 2：**流的第一帧**，`{task_id, task_status, conversation_id}` —— 「调用中暂停/终止」要的就是这个 id，否则前端在模型正跑着的时候无从下手 |
    | `think` | `{text, step}` —— 工具集为空时的原因说明 |
    | `llm_delta` | 与 `/query/stream` **逐字同形**，前端复用同一套渲染 |
    | `tool_call` | `{tool, args, idx}` —— 只推进度，**不推全文** |
    | `tool_result` | `{tool, ok, summary, elapsed_ms, idx}` |
    | `done` | 见下方 payload（含回吐的 `conversation_id`） |
    | `error` | `{error, code}` —— 流已开始，改不了状态码 |
    | `paused` | 🆕 阶段 2：任务被暂停/终止（`{task_id, task_status, text}`）。**不是** `done` —— 没有答案，任务可恢复 |

    🔴 **闸门关闭时不会走到这里** —— `require_module` 是 FastAPI 依赖，
    在 handler 之前执行，返回真正的 **403**（不是流内 error 事件）。

    🔴 **一次流恰好一个终止事件**（`done` / `error` / `paused`）：排干循环读到终止就
    `break`，漏发一个客户端会挂在永不结束的 SSE 上（界面表现是**永远转圈**，
    不是报错）。三个终局由 `agent/runner.py::_emit_terminal` 统一发出，
    本端点只负责把异常翻成 `error`。
    """
    # ── 会话解析：必须在返回 StreamingResponse **之前**做完 ──────────────
    # 流一旦开始就改不了状态码 —— 越权会退化成流内的一条 error 事件（200 + 假成功），
    # 既测不出 404，也让「被拒」和「跑挂了」在前端长得一样。
    store = _store(request)
    # 🆕 任务 store 与上面那个会话 store **同作用域、不同生命周期**：
    # 会话线程长期存在（可续问），任务行只覆盖这一次执行。两者都在这里定死，
    # 因为执行体跑起来之后就没有可信的 `request.scope` 了（见下面 `_drive`）。
    task_store = AgentTaskStore(get_tenant(request), _current_user(request))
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
        # ⚠️ 这里**不要**再取一次调用者标识：阶段 2 起，「谁在问」由 `_current_user`
        # 在 handler 体内定死（`task_store` 就是按它建的），审计也搬进执行体了
        # （`runner._emit_terminal`，那时 `request.scope` 已不再是可靠来源）。
        # 在流里另取一份 = 两处真值，将来「用户名取不到」的判定只会改一处。
        logger.info(f"[{request_id}] 智能调度: {req.question[:100]}")

        queue: asyncio.Queue[dict] = asyncio.Queue()

        def _collect(data: dict) -> None:
            try:
                queue.put_nowait(data)
            except asyncio.QueueFull:  # pragma: no cover —— 无界队列，不会满
                pass

        async def _drive() -> None:
            # 🆕 阶段 2：执行体搬进 `agent/runner.py`（登记任务行 / 心跳 / 控制信道 /
            # 断点 / 终态 CAS 都在那边），本函数只剩「组装输入 + 把异常翻成流内 error」。
            # 🔴 **所有作用域校验都在组装 `Job` 之前**（上面 handler 体内已完成）：
            # 执行体跑在后台 task 里，那时 HTTP 请求可能已经结束，
            # `request.scope` 不再是可靠的真值来源。
            job = runner.Job(
                store=task_store,
                conversation_id=conv_id,
                question=req.question,
                ctx=_build_ctx(req, request),
                history=history,
                conv_store=store,
                request_id=request_id,
                request=request,
            )
            try:
                await runner.start_task(job, _collect)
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
            if ev.get("stage") in _terminal_stages():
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


# ═══════════════════════════════════════════════════════════
#  任务（阶段 2）
# ═══════════════════════════════════════════════════════════

def _task_store(request: Request) -> AgentTaskStore:
    """本请求作用域内的任务 store（租户 + 用户在这里定死）。

    ⚠️ 与 `_store` 是**两个不同作用域的东西**（一个是任务、一个是会话），
    刻意不合并：会话线程的生命周期比任务长得多（见 `runner.Job` 的注释）。
    """
    return AgentTaskStore(get_tenant(request), _current_user(request))


def _require_task(request: Request, task_id: str) -> dict:
    """取一条**属于当前作用域**的任务，取不到一律 404。

    🔴 404 而不是 403 —— 沿用本仓成文教义（`routes_alerts._require_rule_in_scope`）：
    「不存在」与「不归你」在调用方看来必须是同一件事，403 等于承认这条 id 存在、
    可被枚举。作用域写在 `AgentTaskStore._scoped` 的 `WHERE` 里，
    所以别人的行**从来没有被读进过进程**（不是「读进来再比对」）。
    """
    row = _task_store(request).get(task_id)
    if row is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return row


@router.get("/tasks", dependencies=_GATE)
async def list_tasks(request: Request):
    """**非终态**的任务，最近在前 —— 前端刷新后据此找回「还在跑的那个」。

    🔴 **只回非终态**（`active()` 的筛选），这不是省事：终态任务会随着时间无限增长，
    「刷新后找回自己的任务」这个用途只需要那几条还在动的。历史复盘走
    驾驶舱（`/admin` 的 `agent_turns`），那是阶段 1 已经做完的事。

    ⚠️ **没有分页参数**：`MAX_LIST_TASKS`（100）是硬上限，超出就截断。
    在这个量级上「翻页」是没有用户的功能；真到了需要翻页的规模，
    正确的做法是把筛选条件下推到 SQL，而不是加一个 `offset`。
    """
    rows = _task_store(request).active()
    return {"tasks": rows, "count": len(rows)}


@router.get("/tasks/{task_id}", dependencies=_GATE)
async def get_task(task_id: str, request: Request):
    """单条任务 + 它的**待决人工确认**。

    🔴 待决行里的 `grant_id` **必须剥掉**：它是服务端签发的一次性凭证
    （`task_store.add_decision`），客户端批准时用的是 `decision_id`，
    **永远不需要** grant 本身。回吐它 = 把一个可以用来说「我已确认」的
    bearer 值交到客户端手里 —— 而本批的红线正是「绝不让客户端自称已确认」。

    ⚠️ 待决行**只在不含 grant 的前提下**回吐 `args`：入参是给审批人看的
    （`add_decision` 里已经截断过长度），而它的内容是**模型的提议**，
    展示时前端要按不可信文本处理（与工具结果同一个口径）。
    """
    row = _require_task(request, task_id)
    decisions = _task_store(request).pending_decisions(task_id)
    row["pending_decisions"] = [
        {k: v for k, v in d.items() if k != "grant_id"} for d in decisions
    ]
    return row


async def _request_control(request: Request, task_id: str, kind: str) -> dict:
    """暂停 / 终止的公共实现。

    🔴 状态码映射（`task_store.request_control` 的四种返回值）：
    `'not_found'` → **404**（带作用域，与 `get` 同一条教义）；
    `'terminal'` → **409**（终态任务没有执行体可停，这是「状态不允许」不是「没找到」）；
    `'signalled'` / `'stopped'` → **202**。

    ⚠️ `'stopped'`（在 `paused` / `waiting_human` 上直接落终态）也是 **202 而不是
    200**：它虽然当场就改完了状态，但对调用方来说语义与 `'signalled'` 完全一样
    —— 「请求已受理」。让两者状态码不同会诱使前端按状态码分支，
    而那个分支一旦写错，用户看到的就是「点了终止没反应」。
    """
    try:
        outcome = await asyncio.to_thread(
            _task_store(request).request_control, task_id, kind)
    except Exception as e:
        # 写控制信号是**用户动作**（不是执行体的轮询），失败要如实回一个可重试的
        # 状态码而不是 500 —— 500 会被前端渲染成「服务出错」，而这里的事实是
        # 「这一次没写进去，再点一次就好」。
        logger.warning(f"[agent] 写控制信号失败（任务 {task_id}/{kind}）：{e}")
        raise HTTPException(status_code=503, detail="控制请求写入失败，请稍后重试") from e
    if outcome == "not_found":
        raise HTTPException(status_code=404, detail="任务不存在")
    if outcome == "terminal":
        raise HTTPException(status_code=409, detail="任务已结束，无法再控制")
    return {"status": outcome, "task_id": task_id, "control": kind}


@router.post("/tasks/{task_id}/pause", status_code=202, dependencies=_GATE)
async def pause_task(task_id: str, request: Request):
    """请求暂停。执行体在四个边界（K0–K3）轮询到之后挂起、落断点。

    ⚠️ **不可重放的工具在途时，挂起可能要等到它自己返回**（最坏 = 那个工具的
    `agent_tool_timeout`）—— 这是「调用中暂停」这条需求本身的上限，不是实现偷懒：
    取消在途 await 只能救**可重放**的那些（不可重放的调用了就真的发生了，
    假装没发生比等它更危险）。所以端点立刻 202，前端必须有第三态
    （「暂停中…」而不是「已暂停」）。
    """
    return await _request_control(request, task_id, CONTROL_PAUSE)


@router.post("/tasks/{task_id}/stop", status_code=202, dependencies=_GATE)
async def stop_task(task_id: str, request: Request):
    """请求终止。落 `failed` 且**不落断点** —— 没有可恢复的起点（与暂停的区别）。

    ⚠️ 已经是 `paused` / `waiting_human` 的任务会被**当场**改成 `failed`
    （那两个状态下没有执行体在读信号列，写信号等于一条永远没人消费的请求：
    用户看到「点了终止，状态还是暂停」）。
    """
    return await _request_control(request, task_id, CONTROL_STOP)


#: `resume_task` 的 409 文案表（`runner` 的失败返回值 → 人话）。
#: ⚠️ 提在模块层只为一件事：它是**契约的另一半** —— 上面每个键都对应
#: `_claim_and_start` 的某个返回值，加/删返回值时必须回来改这里。
#: ⛔ `_decide` **刻意不用它**：那边「决定已生效但没接上执行体」是一句完全不同的
#: 话（重试没用），套这张表会得到「无法恢复，请重试」那种**误导用户去点第二次**的文案
#: —— 第二次只会拿到 409。见 `_decide` 的 `note`。
_RESUME_DETAIL = {
    "busy": "该任务正在被另一个执行体处理，请稍后重试",
    "conflict": "任务当前状态不允许继续（可能已经被处理过了）",
    "no_checkpoint": "任务没有可用的断点，无法继续",
    "corrupt": "断点快照已损坏，任务已置为失败",
}


def _resume_job(request: Request, row: dict) -> runner.Job:
    """按**本次请求**的认证事实组装恢复用的 `Job`（`resume` 与 `decide` 共用）。

    🔴 **鉴权的两截，顺序不能反**：
    1. 业务口径（数据源 / 库 / 知识库 / 掩码 / 行数上限 / 时点）来自**快照**
       —— 用户在上面看到的那些口径，就是它跑完时的口径；
    2. 认证事实（`tenant_id` / `username` / `role`）**一律来自本次请求**
       —— 从上一次请求的快照里恢复身份，等于让一条旧快照带着旧权限复活。

    所以这里构造的 `Job.ctx` **只填认证事实的那三项**，其余留默认，
    由 `ctx_from_snapshot` 合并（那个函数是唯一的合并点，也是唯一能保证
    「认证事实不被快照覆盖」的地方）。

    🔴 **`emit` 一律传空 lambda**：这两条路径都**没有 SSE 流**
    （它们的 `POST /run` 早就结束了）。本批明确不做订阅式
    `GET /tasks/{id}/stream`，前端轮询 `GET /tasks/{id}` 看状态与终态。
    """
    return runner.Job(
        store=_task_store(request),
        conversation_id=row["conversation_id"],
        # 用**行里**的问题原文，不是任何客户端输入：恢复不是一次新提问，
        # 而快照链（再挂起时会用它重新落盘）必须保持逐字一致。
        question=row["question"],
        ctx=ToolCtx(
            tenant_id=get_tenant(request),
            # ⚠️ 这里用 `_current_user`（取不到就 400），与 `_task_store` 同一口径 ——
            # 两者必须同源，否则会出现「查得到任务行、但恢复时被判成另一个人」。
            username=_current_user(request),
            role=request.scope.get("role", "viewer") or "viewer",
        ),
        conv_store=_store(request),
        request=request,
    )


@router.post("/tasks/{task_id}/resume", status_code=202, dependencies=_GATE)
async def resume_task(task_id: str, request: Request):
    """从断点恢复 + 继续跑完。**幂等**：并发只有一次 202，其余 409。

    🔴 **这是 `paused` 的出口，不是 `waiting_human` 的出口。** 人工确认要用
    `/decisions/{did}/approve`：`runner.begin_resume` 的 CAS 谓词写死
    `status='paused'`，在 `waiting_human` 上必然 `'conflict'` ⇒ 409。
    这条**必须**如此 —— 若能拿恢复端点把一条待决任务放行，
    那次被拦下的高危调用就在**没有人点过批准**的情况下被重放了。

    Job 的组装与两条鉴权的分工见 `_resume_job`。
    """
    row = _require_task(request, task_id)
    outcome = await runner.begin_resume(
        _resume_job(request, row), task_id, lambda _e: None, lock=distributed_lock)
    if outcome == "started":
        return {"status": outcome, "task_id": task_id}
    raise HTTPException(status_code=409,
                        detail=_RESUME_DETAIL.get(outcome, "无法恢复该任务"))


async def _decide(request: Request, task_id: str, decision_id: str, *, approve: bool) -> dict:
    """批准 / 拒绝的公共实现 —— **决定 + 把执行体接回去**。

    ## 🔴 两段，而且只有第一段在这个事务里

    1. **落决定**（`task_store.decide`）：决定行 `pending → approved/rejected`，
       任务行 `waiting_human → running` 且 **`owner_instance` 置空**（见那个方法
       里那段注释）。这一段是 CAS，赢了的调用方才有资格往下走。
    2. **起执行体**（`runner.begin_after_decision`）：用 `claim_after_decision`
       重新认领（谓词 `running AND owner_instance=''`）。

    ⛔ **第二段不能塞进第一段的事务里**：执行体是另一个协程、另一条调用栈，
    SQL 事务里等不了它。所以顺序只能是「先落决定（短事务，立刻可见）→
    再起执行体」，中间那个窗口由 `owner_instance=''` + 对账收敛兜住
    （完整推导在 `task_store.decide` 与 `runner.begin_after_decision`）。

    ## 返回值与状态码

    `'not_found'` → **404**（任务不在作用域内，或这条决定不属于它）；
    `'conflict'` → **409**（存在、但已经不是 `pending`）。
    两者**都不改状态**，404 与 409 的区别只在于给用户的是一句
    「没有这条」还是「已经决过了」。

    🔴 **`decision_id` 必须与 `task_id` 同时匹配**（在 `task_store.decide` 的
    `WHERE` 里）：只按 `decision_id` 找的话，一个拿到了别人决定 id 的调用方
    就能批准另一个任务上的高危调用。

    ## 决定落了、执行体没起来（罕见，但要如实回报）

    返回体里带 `resumed`：`False` 表示决定**已经生效**（不会被回滚，重试批准
    也会是 409），但这一次没能把执行体接回去 —— 任务行停在 `running` + 无主，
    要么等**下次进程启动的对账**收敛成 `paused`，要么由 `begin_after_decision`
    当场落 `failed`（断点快照都不在了的那种）。
    ⚠️ **不能把这种情况做成 5xx**：决定是真的生效了，报错会让用户以为要再点一次，
    而再点一次只会拿到 409「已经决过了」—— 那才是最难查的形态。
    """
    row = _require_task(request, task_id)
    try:
        outcome = await asyncio.to_thread(
            _task_store(request).decide, task_id, decision_id,
            approve=approve, username=_current_user(request))
    except Exception as e:
        logger.warning(f"[agent] 落人工决定失败（任务 {task_id}/{decision_id}）：{e}")
        raise HTTPException(status_code=503, detail="决定写入失败，请稍后重试") from e
    if outcome == "not_found":
        raise HTTPException(status_code=404, detail="待决项不存在")
    if outcome == "conflict":
        raise HTTPException(status_code=409, detail="该待决项已经决过了")

    # 决定已生效 ⇒ 无论接执行体成败，下面都不再改状态码（见 docstring 最后一段）。
    try:
        started = await runner.begin_after_decision(
            _resume_job(request, row), task_id, lambda _e: None,
            lock=distributed_lock)
    except Exception as e:  # noqa: BLE001 —— 决定已经落了，这里只能如实上报「没接上」
        logger.warning(f"[agent] 决定已落但接执行体异常（任务 {task_id}）：{e}")
        started = "error"
    return {
        "status": "approved" if approve else "rejected",
        "task_id": task_id,
        "decision_id": decision_id,
        "resumed": started == "started",
        # ⚠️ `'no_checkpoint'` 在这里是**正常**返回（`begin_after_decision` 已经顺手
        # 把那条行落成 `failed`，见它的 docstring：`running` + 无主是纯粹的谎）。
        # 所以文案说的是「接不回去了」，而**不是** `_RESUME_DETAIL` 里那句
        # 「无法恢复」—— 后者读起来像「用户该重试」，而这里重试是没用的。
        "note": ("" if started == "started"
                 else "决定已生效，但本次未能接回执行体"
                      "（任务已置为失败或等待启动对账收敛）。"),
    }


@router.post("/tasks/{task_id}/decisions/{decision_id}/approve", dependencies=_GATE)
async def approve_decision(task_id: str, decision_id: str, request: Request):
    """批准一个人工确认（HITL）—— 那次被拦下的调用**现在真的会执行**。

    🔴 决定落了之后由本端点把执行体接回去（`runner.begin_after_decision`）；
    执行体在断点里读到 `approved` ⇒ **重放**那一次调用（唯一实现是
    `loop._run_one_tool`，与 `STEP_INTERRUPTED` 那条路径同一份代码）。

    ⚠️ 并发下的语义：`decide` 是 CAS，两次批准只有一次 `'ok'`，另一次 409
    「已经决过了」—— 所以那次高危调用**只会被执行一次**。
    """
    return await _decide(request, task_id, decision_id, approve=True)


@router.post("/tasks/{task_id}/decisions/{decision_id}/reject", dependencies=_GATE)
async def reject_decision(task_id: str, decision_id: str, request: Request):
    """拒绝一个人工确认。

    🔴 **拒绝不是失败**：任务照常继续跑，只是这一步换成一条
    「你被用户拒绝了，别重试」的 `ToolMessage` 喂给模型（`loop._MSG_REJECTED`），
    让它换一条不需要该权限的路。把拒绝做成 `failed` 会白白丢掉整条上下文 ——
    用户拒的是**一次调用**，不是这个问题。
    """
    return await _decide(request, task_id, decision_id, approve=False)
