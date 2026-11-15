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
| `POST /agent/tasks/{id}/viewed` | 🆕 挂起唤醒批：对话屏的「在场」心跳（**唯一**写 `last_viewed_at` 的地方） |
| `POST /agent/tasks/{id}/skip-wait` | 🆕 挂起唤醒批：「跳过等待，继续」（复用唤醒路径，结果记「未知」） |
| `POST /agent/tasks/{id}/decisions/{did}/approve` · `/reject` | 🆕 人工确认（HITL） |
| `GET  /agent/config` | 🆕 工作台左栏的配置读面（勾选的知识库 + 工具停用表 + 记忆轮数） |
| `PUT  /agent/config` | 🆕 工作台左栏的配置写面（**`admin`+**，B8） |
| `GET  /agent/prompt` | 🆕 提示词面板读面：当前生效的提示词 + 内置原文 + 历史版本 |
| `PUT  /agent/prompt` | 🆕 保存提示词（**`admin`+**，先给旧值留档） |
| `POST /agent/prompt/rollback` | 🆕 回滚到某个历史版本（**`admin`+**，回滚本身也留档） |
| `POST /agent/attachments` | 🆕 会话附件：上传一批（`conversation_id` 可空 ⇒ 懒建一条线程） |
| `GET  /agent/attachments` | 🆕 **文件板块**：我在**全部会话**里的附件（**可见性**作用域，最新在前） |
| `GET  /agent/attachments/{conv_id}` | 🆕 列出这次对话挂着的附件（**检索**作用域，上传先后；**含解析失败的**） |
| `GET  /agent/attachments/{conv_id}/{id}` | 🆕 下载原字节（RFC 5987 文件名，见 `_content_disposition`）；`?inline=1` 且类型是 PDF ⇒ 内联（「文件」屏右栏的 `<iframe>` 走这条） |
| `GET  /agent/attachments/{conv_id}/{id}/text` | 🆕 **预览**读**解析产物**（「文件」屏右栏；`has_text=false` = 本来就没有，⛔ 不是 404） |
| `GET  /agent/attachments/{conv_id}/{id}/render` | 🆕 **准备渲染预览**：`.pptx` 转 PDF（缓存 `{id}.render.pdf`）；`ok:false` 走 200，`reason` 分三档 |
| `GET  /agent/attachments/{conv_id}/{id}/render.pdf` | 🆕 转换产物本身（`application/pdf`，内联）—— 只给 `<iframe>` 用，先调上一条 |
| `PUT  /agent/attachments/{conv_id}/{id}/content` | 🆕 就地改写 `.md` / `.txt` **原文件**（解析产物就是原文的那两类） |
| `PUT  /agent/attachments/{conv_id}/{id}/cell` | 🆕 就地改写 `.xlsx` **一个格子**（只补丁 `sheetN.xml`，图表/图片不动） |
| `DELETE /agent/attachments/{conv_id}/{id}` | 🆕 删一份（**刻意不进审计**，理由在 handler 里） |
| `DELETE /agent/attachments/{conv_id}` | 🆕 **清空这次对话的全部附件**（附件条上那颗「清空」；⛔ 不是第三条级联） |

⚠️ `tests/test_module_routes_coverage.py::test_gate_covers_every_module_route`
原本要求每个模块 `n >= 5` 个挂闸端点 —— 那是**按前三个模块的体量标定的经验值**。
本模块端点数按模块声明的表走（见 `MODULE_GATE_FLOOR`），**不为凑数加端点**：
凑出来的端点没有用户，只会变成要维护的面。
🆕 阶段 2 把下限从 4 抬到 11（**不是计划稿写的 10** —— 上面表里数出来是
4 老 + 7 新，按实际个数写，`MODULE_GATE_FLOOR` 里那段注释有完整交代）；
🆕 工作台步 2/步 3 再加两个 ⇒ 13；🆕 提示词面板再加三个 ⇒ 16；
🆕 会话附件再加四个；🆕 记忆清空 / 任务 trace / 挂起终止 / 两个人工确认各一个。

🔴 **2026-10-06 核算**：上面这条链条此前只推到 16，而**实际挂闸端点是 29 个**
（`dependencies=_GATE` 逐个数的，不是估的）⇒ `MODULE_GATE_FLOOR["agent"]` 一并从 19
抬到 **29**。⚠️ 它是**棘轮**：只写下限而不跟着端点长，那么"新端点**忘了挂闸**"
这件事恰恰**不会让它响**（19 那个数已经比实际少了 6）⇒ 加端点时两处都要动。
🆕 本轮这 4 个新端点**全部挂了闸**，理由与 `/tools` / `/run` 同源：关掉 `agent`
模块之后它们**一个都不能还能用**——它们写的是本模块自己的数据目录。
🆕 **2026-10-28 重数 ⇒ 55**（含报告前缀 `/api/v1/reports/*` 下挂同一道闸的 18 个：
批 3 的文风提示词六个 + 批 4 的向导三个）。
🆕 批 5 再加 `POST /reports/wizard/confirm` ⇒ **56**。
🆕 研判图谱（实体关系检索）独立前缀 `/api/v1/entity-graph` 加 1 个 ⇒ **57**。
`MODULE_GATE_FLOOR["agent"]` 已同步抬到 57。

🔴 **`GET /config` 与 `PUT /config` 的准入不同**（读面不判角色、写面判 `admin`+）——
理由写在各自 handler 的 docstring 里，⛔ 不要为了"对齐"给读面也加一道角色门。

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
import mimetypes
import uuid
from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import Response, StreamingResponse

from ..agent import runner
from ..agent.attachments import (
    ALLOWED_EXTS,
    CELL_EXTS,
    MAX_BATCH_FILES,
    MAX_FILE_BYTES,
    PREVIEW_MAX_CHARS,
    REWRITABLE_EXTS,
    AgentAttachmentStore,
    classify,
    ext_of,
    list_for_user,
)
from ..agent.conversation_store import AgentConversationStore
from ..agent.events import STAGE_ERROR
from ..agent.events import stamp as _stamp_event
from ..agent.registry import ToolCtx
from ..agent.task_store import (
    AWAIT_KIND_CRAWL_RUN,
    CONTROL_PAUSE,
    CONTROL_STOP,
    STATUS_WAITING_EVENT,
    AgentTaskStore,
)
from ..agent.tools import (
    build_tools,
    configurable_builtins,
    configurable_external_catalog,
    disabled_builtins,
    empty_toolset_reason,
    external_tools_note,
    tool_replayable,
)

# 🔴 租约由**组装根**注入给执行体（`runner.begin_resume(lock=...)`），原因是
# `agent/` 不许 import `crawl.*`（`tests/test_agent_tools.py` 的 AST 硬闸）——
# 而租约名的折叠函数（`crawl/locks.py::_lock_key`）也必须只有一份。
# ⚠️ 在**本文件**（路由层）模块级 import 是安全的：`crawl/__init__.py` 是一个
# 纯 docstring（95 字节），`crawl/locks.py` 只 import `config` + `sqlalchemy`
# ⇒ 不会把爬虫的整条装配链拖进来（也不会踩 `api/__init__` 那个
# partially-initialized 的坑）。
from ..crawl.locks import distributed_lock

# 🆕 实时采集进度 + 终止采集（2026-09-28）：「等待采集完成」的任务卡上那条百分比
# 进度条，以及它旁边那个「终止采集」按钮。
# ⚠️ 这一条比上面的 `distributed_lock` **重**（`crawl/runner.py` 会拖进 `.engine`）。
# 仍然放在模块级，理由同样是「不会成环」——现查：`crawl.runner` 的传递闭包里
# `octoever.api.*` 一个都没有（`api/routes_crawl.py` 早就把这条链拉起来了，
# 本文件再 import 一次不新增任何加载成本）。
from ..crawl.runner import get_run_progress, request_signal

# 🔴 按租户取那条 run（⛔ 别绕过它直接按 id 调 `request_signal`）：`run_id` 是
# **全局自增**的，不校验归属则本空间一个低权限用户就能停掉别的空间正在跑的采集
# —— 这正是 `crawl/routes.py::stop_crawl_task` 那句 docstring 立下的纪律。
from ..crawl.runs_store import get_run as _get_crawl_run
from ..utils import office_render
from ..utils.module_gate import require_module
from ..utils.tracing import trace_context
from ..utils.xlsx_patch import MAX_CELL_CHARS

# 语音转发的**唯一**实现（与平台级 `/api/v1/asr` 共用）—— 见 `asr_proxy` 抬头。
from .asr_proxy import forward_asr
from .deps import get_tenant

# 🔴 与采集屏同一个角色门（`editor`）：这是**同一件事**（停掉一条 crawl run），
# 两处门不一样 = 同一动作有两个口径，而其中一个必然先漂。
from .routes_extraction_utils import _require_role
from .schemas import (
    AgentConfigRequest,
    AgentConversationRenameRequest,
    AgentPromptRequest,
    AgentPromptRollbackRequest,
    AgentRunRequest,
)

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


def _resolve_kb_ids(req: AgentRunRequest, tenant_id: str) -> str | list[str] | None:
    """`ToolCtx.kb_id` 的取值 —— **请求显式指定 > 左栏勾选 > 空（默认库）**。

    🔴 **请求级永远压过配置级**：左栏那份是**空间默认值**，而 `POST /agent/run` 的
    `kb_id` / `folder_id` 是**这一次提问的显式指定**（还有调用方可能根本不用工作台，
    比如 MCP 工具的那个回环）。默认值盖掉显式指定 = 用户选了 A 库、检索却去了 B 库。

    | 优先级 | 条件 | 传下去的东西 |
    |---|---|---|
    | 1 | `req.folder_id` **或** `req.kb_id` 非空 | `req.kb_id` **原样**（展开文件夹的活儿在 `_kb_search`） |
    | 2 | 两者都为空，且配置里有 | `Tenant.config["agent_config"].kb_ids` 的**归属过滤后**列表 |
    | 3 | 都没有 / 过滤后为空 | `None` ⇒ 走租户默认库（与今天零变化） |

    ## 🔴 第 3 档必须过归属校验，而 1/2 档**今天还不是**

    `doc_store.get_config(外来 id)` **不报错** —— 查不到就静默回落默认值
    （`utils/doc_store.py::get_config` 的三段回退）。所以「这个库不属于我」与
    「这个库不存在」在返回值上长得一模一样，**调用方从结果里发现不了越权**。
    设计稿 §4.3 明写这一点：「必须确认列表里每个库都属于本租户，**别靠"查不到就返回空"**」。

    配置里的 id 被删 / 被移走 ⇒ 这里**静默收窄**（取交集），绝不 500、
    也绝不把外空间的 id 传进检索路径。收窄而不是 400：这份配置是**上一次**写的，
    用户没做错任何事，而库可能是别人删的。

    ⚠️ **1/2 档的越权面今天仍然敞着**（`req.kb_id` 直接透传），本批**没动它**：
    那两条路径的入参校验属于 `AgentRunRequest` 的既有口径，改动会同时影响
    `/query` 系列（同一个 `kb_id` 语义）。本批只把**新引入**的第 3 档做对，
    并把这个缺口如实记在 `docs/archive/agent-workbench-design.md` 里 —— 别在这里
    顺手"统一"了，那是一个跨模块的行为变更。
    """
    # 🔴 `req.kb_id` **原样透传**（即使同时给了 folder_id）—— `_kb_search` 里那句
    # `resolve_folder_kb_ids(...) or kb_id` 就是它的用处：文件夹解析为空时回落它。
    # 这里若"顺手"返回 None，那个回落就静默没了（表现：配了 A 库 + 一个空文件夹 ⇒
    # 检索去了默认库），而这条路径本批**一个字都不该改**。
    if req.folder_id or req.kb_id:
        return req.kb_id

    cfg_ids = _agent_cfg_store().kb_ids(tenant_id)
    if not cfg_ids:
        return None
    from ..utils.doc_store import owned_kb_ids

    owned = owned_kb_ids(tenant_id, cfg_ids)
    if not owned:
        # 配过的库全没了（被删/被移走）⇒ 回落默认库，而不是拿一个空列表去检索
        # （空列表在 `_kb_search` 里是"检索了但没命中"，与"没配过"是两件事）。
        return None
    return owned


def _build_ctx(req: AgentRunRequest, request: Request, conversation_id: str) -> ToolCtx:
    """从**请求上下文**派生 `ToolCtx` —— 工具能用的每个能力口径都在这里定死。

    🔴 这个函数是「模型碰不到服务端口径」那条红线的**唯一注入点**：
    `tenant_id` / `username` / `role` 来自认证中间件（不是请求体），
    `enable_masking` / `max_rows` 来自显式入参，工具 schema 里一个都没有。

    ⚠️ `conversation_id` 是**位置必填**（不是关键字默认值）：它的真值在 handler
    里已经解析完（懒建也跑过了，`:1289-1298`），而这里是**唯一**能让工具用到它的
    地方。给它一个默认值 ⇒ 将来新调用点忘了传，症状是导出工具说"存不进去"，
    而没有任何地方报错。⛔ 别为了方便改成默认 `""`。
    """
    tenant_id = get_tenant(request)
    return ToolCtx(
        tenant_id=tenant_id,
        username=request.scope.get("username", "") or "",
        role=request.scope.get("role", "viewer") or "viewer",
        datasource_id=req.datasource_id,
        db_name=req.db_name,
        db_names=req.db_names,
        kb_id=_resolve_kb_ids(req, tenant_id),
        folder_id=req.folder_id,
        enable_masking=req.enable_masking,
        max_rows=req.max_rows,
        as_of=req.as_of,
        # 🆕 导出批：`file_export` 落盘要用（`data/{tenant}/agent_attach/{conv}/`）。
        conversation_id=conversation_id,
    )


def _is_admin(request: Request) -> bool:
    """本请求是不是 `admin`+。**非抛出版**的 `_require_admin`（读面用它挑要不要下发字段）。

    🔴 判据**只有一份** —— 这里靠**引用**复用 `api/routes_crud_stats.py::_require_admin`
    （吞掉它的 403），⛔ 不新写一份 `role not in ("admin", "super_admin")`：
    与 `_require_admin` 自己那段 docstring 是同一条纪律，只是那边要「拦住」、
    这边只要「知道」。两份判等的漂移形态是"某个读面悄悄放宽了角色"。
    """
    try:
        _require_admin(request)
        return True
    except HTTPException:
        return False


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
             "readonly": s.readonly, "side_effect": s.side_effect,
             # 🆕 **入参**（2026-09-29，「可用能力」右栏的「入参」段用）。
             # 🔴 只发**业务入参**：`ToolCtx` 那 12 个字段（tenant_id / username /
             # role / datasource_id / db_name / db_names / kb_id / folder_id /
             # enable_masking / max_rows / as_of / conversation_id）**永远不在**
             # `input_schema` 里
             # —— 那是 `agent/registry.py::ToolCtx` 头部写死的一条红线（模型若能填
             # 这几个键，它就能自己决定以谁的身份、在哪个空间、按不按脱敏去查）。
             # 界面拿它做**提示**、不做闸门 —— 与 `/admin/mcp-ext/probe`
             # （`mcp_ext/loader.py`）同一口径，那边也是 `t.get("schema") or {}`。
             # ⚠️ 畸形/过大的 schema 在本端点**无从出现**：外部工具在装载期就被
             #    `_normalize_tool` 卡过（必须是带 type 的 dict、≤64KB、$ref 只许内部
             #    `#/`，不合规的整个工具被跳过），内置那些是平台自己的字面量。
             "input_schema": s.input_schema}
            for s in specs
        ],
        "count": len(specs),
        # 🔴 两支（判据 = "工具集空不空"），与 `agent/loop.py::run_agent` 那处**同改**：
        # 空 ⇒ `empty_toolset_reason`；非空 ⇒ `external_tools_note`（内置还在时，
        # "外部工具整批没挂上"原先在这一屏也零痕迹）。⛔ 别只改一处。
        "note": (empty_toolset_reason(ctx.tenant_id) if not specs
                 else external_tools_note(ctx.tenant_id, specs)),
        # 🆕 **可配置目录**（工作台左栏「技能」组用）—— 与上面 `tools` 是**两条不同的口径**：
        # `tools` = 「模型这次能调什么」（**已滤掉停用的**），本键 = 「平台有什么、各自停没停」
        # （**含已停用的**）。🔴 界面必须照本键画 —— 照 `tools` 画的话，
        # 停用一个工具 ⇒ 那一行从界面上消失 ⇒ **再也没有勾回来的入口**
        # （完整理由见 `agent/tools.py::configurable_builtins`）。
        # ⚠️ `count` 仍然是 `tools` 的长度（"模型能调几个"），**别把它改成 configurable 的长度**
        # —— 那个数在别处被用来判"工具集是不是空的"。
        "configurable": configurable_builtins(ctx.tenant_id),
        # 🆕 **外部能力包目录**（左栏「外部能力包」组用）—— 与 `configurable` 同性质、
        # **不是** `tools` 的副本：它列 `config_store.load_config` 里的恒定源
        # （**含已停用的、含平台侧装不上的、含平台已无此包的陈旧停用键**），
        # 逐行标 `blocked_by` 说明被哪一层挡住。见 `mcp_ext/loader.py::configurable_external`。
        # 🔴 **只给 `admin`+**（用户拍板 3）：这不是新泄露（`_describe` 早把 `server_id`
        # 给了所有空间用户），但目录是**一次给全**（含未启用的服务），可见度不同。
        # ⇒ 非 admin 回 **`null`**，⛔ **不是 `[]`** —— 与 `configurable` 那条
        # "「还没拉到」与「确实一个都没有」必须分开说"（本文件 :249-255）同一条纪律，
        # 这里是它的第二张脸：「你看不到」与「平台一个都没有」也必须分开说，
        # 否则非 admin 会读到一句假话。
        # ⚠️ `configurable` 那条**不加**角色门，别顺手对齐（`builtinCatalog` 是
        # 内置工具的目录，左栏那组今天就是所有能进本屏的人都能看到的）。
        "configurable_external": (configurable_external_catalog(ctx.tenant_id)
                                  if _is_admin(request) else None),
        # 🔴 这里**故意不再回** `can_configure_external_tools`。
        # 它是**平台级**能力旗标，而本端点挂着 `require_module("agent")`：
        # 「智能调度」一关，整个端点 403 ⇒ 旗标在最需要它的场景（超管进未开通空间）
        # 恰恰取不到。它现在由 `GET /api/v1/auth/me` 下发（平台级旗标挂平台级端点），
        # 那边**没挂模块闸**。别为了"方便"在这里补一份 —— 两处并存 = 两份真值。
    }


# ═══════════════════════════════════════════════════════════
#  左栏配置（工作台步 2 / 步 3）
# ═══════════════════════════════════════════════════════════

def _agent_cfg_store():
    """`Tenant.config["agent_config"]` 的 store（函数级取，沿用本文件的懒取惯例）。"""
    from ..utils.agent_config_store import get_agent_config_store

    return get_agent_config_store()


def _require_admin(request: Request) -> str:
    """**空间管理员（`admin`+）**才能过 —— 设计稿 B8。返回操作人用户名（给审计用）。

    ## 为什么是复用 `api/routes_crud_stats.py::_require_admin` 而不是自己判一次

    那个函数就是"admin / super_admin 二选一、否则 403"这件事的**唯一实现**
    （`role not in ("admin", "super_admin")` ⇒ 403）。本仓**没有** `Depends()` 形式的
    角色门（唯一的 `Depends` 是 `require_module`），所以这里按**引用**复用，
    ⛔ 不新写一份判等 —— 两份的漂移形态是"某个端点悄悄放宽了角色"，
    而那正是 `utils/permissions.py` 存在的意义。

    🔴 **`level` 口径与前端同源**：`admin` = 100（`utils/permissions.py`），
    而前端 `App.vue::canConfigAgent` 判的就是 `app.level >= 100`。两边写的**不是**
    同一个东西（一边角色名、一边级别数），但 `_require_admin` 的角色名集合
    与级别 100 在 `PERMISSIONS` 里是对齐的。⚠️ 真要收紧到"级别 ≥ N"时**改这里**，
    别去动那个共享函数（它同时还守着邮件配置与审计日志两个端点）。

    ## ⚠️ 函数级 import 是**必须**的，不是风格

    `admin/tenant_routes.py` 在**模块头** import 了 `..api.schemas`，而
    `api/routes.py` ↔ `admin/routes.py` 之间本来就有一个已知的环
    （`admin/routes.py` 自己就是用函数级 import 躲开的）。放在模块头 = 走一遍那个环，
    零收益。
    """
    from .routes_crud_stats import _require_admin as _impl

    username, _tenant, _is_sa = _impl(request)
    return username


@router.get("/config", dependencies=_GATE)
async def get_agent_config(request: Request):
    """工作台左栏的**读面** —— 一次给全左栏要的**四组**配置态。

    回 `{kb_ids, kb_max, disabled_tools, disabled_skills, context_turns,
    context_turns_is_default, context_turns_min, context_turns_max, total_timeout_s}`：

    - `kb_ids` 是**归属过滤后**的值（不是库里那份原值）。理由与读路径同源：
      一个已被删除 / 被移走的库在界面上没有任何对应的勾选框，把它回吐出来
      只会让"界面上有 N 个勾、但列表里只有 N-1 行"变成一个无法解释的现象。
      ⚠️ 这**不会**让陈旧配置"消失得无声无息"—— 它本来就在检索时静默收窄（见
      `_resolve_kb_ids`），这里只是让界面说同一件事。
    - `kb_max` = 上限（`utils/agent_config_store.py::MAX_KB_IDS`）。**从后端下发而不是
      前端写死 5**：两处写死的话，后端调上限时前端会继续在 5 个上禁用未勾选项，
      表现是"我明明能选 10 个，第 6 个点不动"。
    - `disabled_tools` / `disabled_skills` 各是**停用表本身**（列出来的 = 停用），
      不是"启用清单"。⛔ 别在响应里翻成布尔 `enabled` —— 那个名字会让下一个读它的人
      按"缺键 = 关"去理解，而这两张表的缺键语义恰好相反（见 `utils/tenant_mcp_ext.py`）。
      🔴 两张表**各回各的键，⛔ 别合并成一个数组**：键形状不同（一张裸名、一张含 `/`）、
      授权含义也不同，合并的那一刻"这条停用到底针对谁"就没有唯一答案了。
      ⚠️ `disabled_skills` 是前端 `agentCfg.disabledSkills` 的**回滚唯一来源**
      （`saveAgentConfig` 失败时 `loadAgentConfig()` 拿它盖回去）⇒ 漏回这个键
      的后果不是"少显示一行"，是**回滚把状态写成 `undefined`**、下一步点勾当场抛。
    - 🆕 `context_turns`：**没配过的空间回的是平台默认值**（不是 `null`）+ 一个
      `context_turns_is_default` 布尔。理由见下面那段（两份默认值会漂移）。
      `context_turns_min` / `context_turns_max` 同理下发 —— 前端的滑块上下界
      **不从后端取就会写死**，而后端改范围时前端会继续夹在旧范围上。
    - 🆕 `total_timeout_s` = **一轮对话的服务端总预算**（秒）。
      🔴 2026-10-02 起它**不再是平台设置本身**，而是**本空间生效的那个值**
      （本空间配过就用它，没配过回落 `settings.agent_total_timeout`）—— 因为服务端
      真正执行的就是这个值（`agent/loop.py::_effective_budget` 按租户取）。
      ⛔ 回吐平台值会让页脚那句承诺与实际执行对不上，而那正是这一条要修的毛病。
      🆕 同批补上两个预算的**可配**读面：`max_iters` / `max_iters_is_default` /
      `max_iters_min` / `max_iters_max`，以及 `total_timeout_s_is_default` /
      `total_timeout_s_min` / `total_timeout_s_max`（口径与 `context_turns` 那四件套
      **逐字相同**：没配过的空间回**平台默认值**而不是 `null`，另给一个布尔说明
      这是不是默认 —— 前端滑块只能表示一个数，回 `null` 它就得自己决定显示什么）。
      还是同一条理由，但这一处是**已经踩过**的那个：工作台页脚曾经写死
      「最多 5 分钟」，而服务端当时是 240s ⇒ 那个数字**从来就不是真的**，
      用户看着它以为"整个流程有五分钟"，实际 4 分钟就降级了，而且他无从判断该信哪个。
      ⇒ 界面上任何承诺给用户的数字，来源只能是**真正执行它的那一处配置**。
      ✅ 2026-09-28 补充：服务端现在**恰好是 300s**（见 `config.py` 那段），
      也就是那句"最多 5 分钟"**今天是对的** —— ⛔ 但这不是"写死也能对"的证据，
      是巧合；下次调这个预算，写死的那个数会**再一次**变成假话。
      ⚠️ 它同时是前端中止定时器的基准（前端 = 本值 + 60s 缓冲）。缓冲的方向是
      **让服务端先到点**：服务端超时是**体面降级**（交出已完成部分 + 说明），
      客户端先超时则是用户看到「已取消」而后端还在算 —— 那一轮的钱白花。
      ⚠️ 单位是**秒**（`float`），⛔ 不是毫秒：`agent_total_timeout` 本身就是秒，
      这里换个单位只会凭空多出一处换算错的机会。

    ## 为什么读面**不判角色**（写面判）

    它回的东西全都是本空间自己的、不敏感的（库里那两张停用表 + 勾选的库 id），
    与 `GET /agent/tools` 同级。加一道角色门只会多一个失败模式
    （左栏是 admin+ 才渲染的，一个 analyst 拿不到这些也没有任何界面会去拿）。
    ⇒ 「谁能改」由写面把关，读面与模块闸门对齐。
    ⚠️ 与 `GET /agent/tools` 上的 `configurable_external` **刻意不同**：那个是
    **平台侧**目录（一次给全、含未启用的服务），按用户拍板 3 收在 admin+；
    本端点的两张停用表是**本空间自己的**，两者不是一回事，⛔ 别为"对齐"给它加门。
    """
    tenant_id = get_tenant(request)
    from ..config import settings
    from ..utils.agent_config_store import (
        MAX_AGENT_ITERS,
        MAX_CONTEXT_INPUT_MAX,
        MAX_CONTEXT_TURNS,
        MAX_KB_IDS,
        MAX_TOTAL_TIMEOUT_S,
        MIN_AGENT_ITERS,
        MIN_CONTEXT_INPUT_MAX,
        MIN_CONTEXT_TURNS,
        MIN_TOTAL_TIMEOUT_S,
    )
    from ..utils.doc_store import owned_kb_ids

    # 🔴 直接调 `mcp_ext_disabled_skills` 就**已经是"同一次读"** ——
    # 它正是 `loader.external_specs` 自己调的那个函数（同一个 45s TTL 缓存），
    # ⇒ 不需要像 `disabled_builtins` 那样再包一层别名（那个别名存在是因为
    # 装配侧的 `_tools_off` 是**私有**的、且外面裹着 fail-open 兜底）。
    # ⛔ 别在这里改读别的来源（例如从目录里数 `space_disabled`）——
    # 那会让"界面画的"与"这一轮挂的"变成两次读。
    from ..utils.tenant_mcp_ext import mcp_ext_disabled_skills

    raw = _agent_cfg_store().kb_ids(tenant_id)
    # 记忆轮数：`None` = 本空间没配过 ⇒ 回吐**平台默认值**（而不是 `null`），
    # 并另给一个布尔说明这是不是默认。
    turns = _agent_cfg_store().context_turns(tenant_id)
    # 🆕 两个预算：同款口径（`None` = 没配过 ⇒ 回吐平台默认值 + `_is_default` 布尔）。
    # ⚠️ **一次读出来**（`budgets` 一次库查询给两个值）—— 它们是一笔账，见 store 那处。
    iters, budget = _agent_cfg_store().budgets(tenant_id)
    # 🆕 批 9：**输入 token 上限**（同款口径：`None` = 没配过 ⇒ 回吐平台默认值 + 布尔）。
    # ⚠️ 它**不进** `budgets()` 那个元组：那一对是"一笔账"（`budget_mismatch` 判的是
    # 它俩的关系），而本值与它们的关系是**另一条**（见下），合在一起会让
    # `budgets()` 的返回形状为一个不相干的键而变 —— 已经有三个调用点按 2 元组解包。
    input_max = _agent_cfg_store().context_input_max(tenant_id)
    # 🆕 2026-10-02：本空间**生效的**轮次上限（配过就用租户的，否则平台默认）。
    # 🔴 先落成局部变量是因为它有**两个**消费者，而它们必须是**同一个数**：
    # ① 下面回吐给前端的 `max_iters`；② `skills.catalog` 的流程闸门
    # （`staged._resolve` 的「步数 > 轮数预算 ⇒ 整条不挂载」）。
    # 写成两句一样的表达式 ⇒ 界面显示 "15 轮" 而那一条流程按别的数判"用不了"，
    # 管理员看到的是一句**自相矛盾**的说明，且两边都不报错。
    # ⚠️ 口径与运行时**逐字一致**：`agent/loop.py::_effective_budget` 的
    # `int(iters) if iters is not None else max(1, int(settings.agent_max_iters))`
    # （只差那个 `max(1, …)` —— 平台默认值不可能 < 1，见 `config.py` 的注释）。
    eff_iters = iters if iters is not None else int(settings.agent_max_iters)
    # 🆕 批 6「方案」：装配口径**与运行时共用一份** —— `build_tools` 正是
    # `loop.py` 每轮调的那个（模块闸门 ∧ 空间停用表 ∧ 外部能力包装配）。
    # 🔴 为什么不在这里自己拼一份"这个工具装没装"：那会造出**第二份判据**，
    # 而它的失效形态是「界面说有、这一轮没挂」且**两边都没有红灯**
    # （同 `mcp_ext/loader.py::BLOCKERS` 头注释记的那条，那边已经为此吃过一次亏）。
    # ⚠️ 代价 = 这一次 GET 会做一遍工具装配（模块开关与外部清单各走 45s 进程内缓存）。
    # 面板挂载时只调这一次，可接受；⛔ 别把它挪进每轮循环。
    from ..agent.registry import ToolCtx
    from ..agent.skills.catalog import catalog as skills_catalog
    from ..agent.tools import build_tools
    from ..utils.tenant_features import get_features

    feats = get_features(tenant_id)
    # ⚠️ 装配一次、两个目录共用：`build_tools` 是**真装配**（不是查缓存），
    # 各写一遍就是白跑一遍装配（而且两遍之间外部清单可能变，两个目录会自相矛盾）。
    tool_names = [s.name for s in build_tools(tenant_id, ToolCtx(tenant_id=tenant_id))]
    mods = [k for k, on in feats.items() if on]
    # 🆕 S3′：**一个目录**（`skills.catalog.catalog` 内部仍分别调子目录，再把
    # 结果并成一张表 + 打上 `drive_mode`/`source`）。🔴 存储仍是**三个键**
    # （`scenario_ids` 列表 / `flow_id` 单值 / 🆕 `uploaded_skill_ids` 列表），
    # 分开读、分开传 —— 这里只做并表。
    # ⚠️ 上传那一批的 `items` 里会多一条 `source=uploaded`，界面据此画徽标（S5′c）。
    skills_cat = skills_catalog(
        _agent_cfg_store().scenarios_block(tenant_id),
        _agent_cfg_store().flow_block(tenant_id),
        _agent_cfg_store().uploaded_block(tenant_id), tool_names, mods, eff_iters)
    return {
        "kb_ids": owned_kb_ids(tenant_id, raw),
        "kb_max": MAX_KB_IDS,
        "disabled_tools": sorted(disabled_builtins(tenant_id)),
        "disabled_skills": sorted(mcp_ext_disabled_skills(tenant_id)),
        "context_turns": turns if turns is not None else int(settings.agent_context_turns),
        # 🔴 为什么要多这一个布尔而不是回吐 `null`：前端滑块只能表示**一个数**，
        # 回 `null` 时它得自己决定显示什么（= 要在前端复制一份"默认是多少"的逻辑），
        # 而两份默认值的漂移形态是"界面显示 5、实际按 3 跑"。⇒ 默认值由后端下发，
        # 布尔只用于在界面上标注「跟随平台默认」这句话。
        "context_turns_is_default": turns is None,
        "context_turns_min": MIN_CONTEXT_TURNS,
        "context_turns_max": MAX_CONTEXT_TURNS,
        # 🆕 整轮总预算（秒）。**下发而不是让前端写死** —— 理由与 `kb_max` 同源，
        # 但这一处那个写死的值（「最多 5 分钟」）已经骗过用户一次，见 docstring 那条。
        # ⚠️ 取的是 `settings` 的**实时值**（不缓存）：运维改完重启界面跟着变，
        # 这正是下发它的全部意义 —— 缓存的话只是把"写死"从前端搬到了这里。
        # 🔴 2026-10-02：回吐的是**本空间生效值**（配过就用租户的）——
        # 服务端真正执行的就是这个值（见 docstring 那条）。
        "total_timeout_s": budget if budget is not None else float(settings.agent_total_timeout),
        "total_timeout_s_is_default": budget is None,
        "total_timeout_s_min": MIN_TOTAL_TIMEOUT_S,
        "total_timeout_s_max": MAX_TOTAL_TIMEOUT_S,
        # 🆕 轮次上限。**以前连读面都没有**（前端只能显示"不知道"）——
        # 现在它可配了，读面必须一起给，否则"改完界面不跟着变"。
        "max_iters": eff_iters,
        "max_iters_is_default": iters is None,
        "max_iters_min": MIN_AGENT_ITERS,
        "max_iters_max": MAX_AGENT_ITERS,
        # 🆕 批 9：输入 token 上限。四件套与上面三个同款（生效值 + 是不是默认 + 范围）——
        # ⛔ 少了下发默认值，前端就得自己复制一份"默认是多少"，而两份默认值的漂移形态
        # 正是上面 `context_turns_is_default` 那段写的"界面显示 5、实际按 3 跑"。
        "context_input_max": (input_max if input_max is not None
                              else int(settings.agent_context_input_max)),
        "context_input_max_is_default": input_max is None,
        "context_input_max_min": MIN_CONTEXT_INPUT_MAX,
        "context_input_max_max": MAX_CONTEXT_INPUT_MAX,
        # 🆕 S3′ **统一技能目录**。一次库读，三种呈现：
        # `skills.skill_ids` = 本空间**勾上的**（白名单过滤后）——「方案」那批 + 「流程」那条；
        # `skills.items` = 注册表里**每一条**（含没启用的）+ `drive_mode`/`source` + 为什么用不了；
        # `skills.unknown_ids` = 存着但注册表里没有的（**列表**，原来流程那边是单值）。
        # 🔴 **缺键 = 一条都不启用**，⛔ 不回落任何平台默认 —— 这一处与上面那几个
        # `_is_default` 的方向**正好相反**，不是笔误（理由逐字写在
        # `agent/skills/prompt.py` 开头的第 3 条不变式里）。
        # ⛔ 别在这里另给一个扁平的 `scenario_ids` / `flow_id`：一个数据两个键，
        # 就会有人只更新一个（这条警告现在是**结构上做到**的：那两个键在这里
        # 已经不存在了，线上只有 `skill_ids`）。
        "skills": skills_cat,
    }


@router.put("/config", dependencies=_GATE)
async def put_agent_config(req: AgentConfigRequest, request: Request):
    """工作台左栏的**写面**（B8：`admin`+）。一个面板一次保存**各组**，**只在带了才写**。

    ## 🔴 与 `/admin/tenants/{id}` 是两个面改同一列 —— 有意为之，别合并

    | 面 | 归谁 | 管什么 |
    |---|---|---|
    | `PUT /admin/tenants/{id}` | **超管** | 跨空间，`mcp_ext` **全量**（`enabled` + **两张**停用表） |
    | `PUT /agent/config`（本端点） | **空间管理员** | 只在自己空间里，**两张停用表 + 知识库**，⛔ 碰不到 `enabled` |

    各组写的是**同一列**（`tenants.mcp_ext` / `tenants.config.agent_config`），
    与超管那个面互为镜像 —— 用户在设计稿里已认可（§10.3）。方向上也安全：
    停用表是**运营裁剪**，空间管理员只能在自己的空间上做减法，**构不成越权**
    （他改不动 `enabled`，那是"数据能不能出平台"，只有超管能碰）。

    ## 🔴 `disabled_skills` 与本端点的权限论证（为什么空间管理员能关外部包）

    三条，缺一不可：
    ① **只做减法，且减不到 `enabled`** —— `enabled` 是**授权键**（"允不允许把本空间
       数据发给平台外"），落库时是**另一个子键**，顶层按键合并（`utils/tenant_store.py`
       `update`）⇒ 空间管理员**结构上碰不到它**。而停用表只能**减少**工具面
       ⇒ 不可能开出新的数据出境面。这是最硬的一条。
    ② **作用域自限**：`tenant_id` 来自 `get_tenant(request)`（认证中间件），
       他改不动别的空间。
    ③ **越权不成立**：平台侧（服务 / 工具 / 能力包本身）的写面是
       `_require_super_admin`，他一个都改不了。

    ⚠️ **但它比 `disabled_tools` 多一层后果**：`disabled_tools` 减的是**平台自带**
    （对每个空间都一样）；`disabled_skills` 减的可能是**超管为这个空间专门配的**
    能力包（如法务空间的「法条检索」）⇒ 空间管理员能让 agent **静默失去一个
    平台已配好的第三方能力**，而超管那一屏只看得到一个计数。
    缓解：本屏如实标出「已停用 N 个」、审计**单列一条**、⑥ 那支文案改指向左栏
    （`agent/tools.py::empty_toolset_reason`）—— 见 `docs/archive/agent-workbench-design.md` §13。

    ## 🔴 三个写面改同一列 ⇒ **谁最后保存谁赢，输的那边不报错**

    门户（超管，读改写：`startEditSpace` 快照 → `doUpdateSpace` 整份 PUT）
    + 本端点（空间管理员，**整表替换**）+ 平台侧（改的是"能不能装"）。
    两个方向都会丢：① 超管在门户里开着陈旧草稿保存 ⇒ 盖掉空间管理员刚做的停用；
    ② 空间管理员下一次**任意**点击发的是**整表**（他手里那份来自上次 `GET`）
    ⇒ 盖掉超管期间的改动。**已有的三层缓解**：面板每次挂载回读（窗口天然变窄）
    + 两侧都写审计（事后能对出"谁最后写的"）+ 本段登记。
    🆕 **C 批补上第四层：内容 CAS**（见下）—— 输的那一边现在会收到 409 而不是静默丢弃。
    ⛔ **仍然不做**「版本号 / 新列」那类乐观锁：内容 CAS 零 DDL，且**不传基线 = 旧行为**，
    代价与收益才对得上。要真做版本列时，这里的两处 409 就是现成的挂点。

    ## 🔴 两张停用表走 `tenant_store.update` 的**顶层按键合并**

    传 `mcp_ext={"disabled_skills": [...]}` ⇒ **只替换这一个子键**，
    `enabled` 与 `disabled_tools` **原封不动**；反之亦然。
    这是 `Tenant.config` 那族坑的同一形状（整体替换 = 顺手抹掉别的键），
    由 `utils/tenant_store.py::update` 的合并语义兜住 ——
    ⛔ 别为了"一次写全"把两个数组合并成一个（那里有明文告诫）。

    ## 各分组**要么都写、要么都不写**（校验全部前置）

    前端把各组拼在**一个** PUT 里（左栏一次保存）。所以这里先把各组都验完，
    再依次落库 —— 一组非法 ⇒ 其余组也**不写**，整体 400。

    🔴 刻意**不做**"一组非法、另一组照写"：那会留下半成功状态（工具那半边真生效了，
    而前端收到 400 去回读服务端 ⇒ 界面显示"自动保存失败"、改动却生效了一半），
    用户无法解释也无法预测。原子失败更可预测 —— 前端拿到 400 后整体回滚到服务端真值，
    界面与服务端始终一致。

    ⚠️ 唯一的残余例外是**空间在两次写之间被删**（`update` 成功、`set_kb_ids` 返回 `None`）
    —— 那是个竞态，不为此加事务。
    """
    username = _require_admin(request)
    tenant_id = get_tenant(request)

    if all(getattr(req, f) is None
           for f in ("disabled_tools", "disabled_skills", "kb_ids", "context_turns",
                     "max_iters", "total_timeout_s", "skill_ids",
                     "context_input_max")):
        # 🔴 空请求**报错而不是"什么也不做"**：`PUT` 一个什么都没带的 body 意味着
        # 调用方以为自己在保存，而实际上什么都没发生 —— 静默 200 会让这类
        # 前端 bug（漏传字段）表现得像"保存成功但没生效"。
        # ⚠️ 判据写成**遍历字段名**而不是 `a is None and b is None and ...`：
        # 形状不用随字段数变，但**新字段名必须加进这个元组** —— 漏加的症状是
        # **整个新组不可用**（只带它 ⇒ 400），而既有用例全绿。
        raise HTTPException(
            status_code=400,
            detail="至少要带 disabled_tools、disabled_skills、kb_ids、context_turns、"
                   "max_iters、total_timeout_s、context_input_max 或 skill_ids 之一")

    # ══ ① 先把**各组都验完**，再动库 ══════════════════════════════════════
    # 🔴 顺序是**有意的**，别把校验挪回各分支里：那样工具停用表会先落库，
    # 之后知识库那组 400 ⇒ 留下一个**半成功**状态 —— 前端收到失败、去回读服务端，
    # 于是界面显示"自动保存失败"但工具那半边**确实生效了**。用户无法解释。
    names: list[str] | None = None
    skill_keys: list[str] | None = None
    to_save: list[str] | None = None
    turns: int | None = None
    iters: int | None = None
    budget: float | None = None
    input_max: int | None = None
    scenario_ids: list[str] | None = None
    flow_id: str | None = None
    if req.disabled_tools is not None:
        # 形状校验**复用超管那个写面的实现**（裸名、显式拒 `/`、去重 + 排序）。
        # ⚠️ 跨包引用一个私有函数是**有意的**：这族校验（`_parse_disabled_skills` /
        # `_parse_disabled_tools`）一旦有两份，漂移的形态是"两条路的形状口径不同"，
        # 而后果是**一条带 `/` 的键存进停用表** —— 它永远匹配不上任何内置工具
        # （表现为"我明明停用了它却还在"，而库里躺着一条看着很合理的值）。
        # 同 `admin/mcp_ext_routes.py` 引用 `_require_super_admin` 的先例。
        from ..admin.tenant_routes import _parse_disabled_tools
        names = _parse_disabled_tools(req.disabled_tools)

    if req.disabled_skills is not None:
        # 形状校验**同样复用超管那个写面的实现**（键 `<服务id>/<能力包id>`、
        # 拒空 / 拒多段 / 拒空白 / 长度上限、去重 + 排序）—— 理由与上面那条**逐字相同**，
        # 只是后果更狠：漂移出一条不合形状的键，它永远匹配不上任何能力包，
        # 表现为「我明明停用了它却还在」，而库里躺着一条看着很合理的值。
        # 🔴 两张表**各用各的 parser**：键形状不同（这张含 `/`、那张裸名且显式拒 `/`），
        # ⛔ 别合并成一个函数 —— 合并的那一刻"哪张表允许斜杠"就没有唯一答案了。
        # ⚠️ **不做存在性校验**（`_parse_disabled_skills` 已有理由）：平台删包后
        # 存量键不许让人出错，且并发删包会让保存莫名 400。清理陈旧键的本事
        # 恰恰是用户要的那条路（"平台已无此包"的行只能靠它清）。
        from ..admin.tenant_routes import _parse_disabled_skills
        skill_keys = _parse_disabled_skills(req.disabled_skills)

    if req.kb_ids is not None:
        from ..utils.agent_config_store import MAX_KB_IDS
        from ..utils.doc_store import owned_kb_ids

        wanted = list(dict.fromkeys(k for k in req.kb_ids if isinstance(k, str) and k))
        # pydantic 的 `max_length=5` 已经在协议层拦过一次；这里是**第二道**，
        # 防的是绕过协议层的调用方（内部直调 / 将来某个不走 pydantic 的入口）。
        if len(wanted) > MAX_KB_IDS:
            raise HTTPException(
                status_code=400, detail=f"最多只能勾选 {MAX_KB_IDS} 个知识库")
        owned = owned_kb_ids(tenant_id, wanted)
        owned_set = set(owned)
        foreign = [k for k in wanted if k not in owned_set]
        if foreign:
            # 🔴 **400 而不是静默过滤**：写侧与读侧的失效形态**必须不同**。
            # 读侧收窄是因为那份配置是**上一次**写的、用户此刻没做错事；
            # 而写侧是他**现在**提交的 —— 悄悄丢掉一个库，他会以为勾上了。
            # 收 400 并**指名哪几个**，他当场知道要改什么。
            raise HTTPException(
                status_code=400,
                detail=f"以下知识库不属于本空间：{'、'.join(foreign)}")
        to_save = owned

    if req.context_turns is not None:
        # pydantic 的 `ge=0, le=30` 已经在协议层拦过一次；这里是**第二道**，
        # 防的是绕过协议层的调用方（内部直调 / 将来某个不走 pydantic 的入口）。
        # ⚠️ 与 `kb_ids` 那条**逐字同源**（范围常量取自 store）——
        # 三处（协议层 / 这里 / 前端滑块）同一条口径，改一处要一起改。
        from ..utils.agent_config_store import MAX_CONTEXT_TURNS, MIN_CONTEXT_TURNS

        if not (MIN_CONTEXT_TURNS <= req.context_turns <= MAX_CONTEXT_TURNS):
            raise HTTPException(
                status_code=400,
                detail=f"记忆轮数必须在 {MIN_CONTEXT_TURNS}~{MAX_CONTEXT_TURNS} 之间")
        turns = int(req.context_turns)

    if req.context_input_max is not None:
        # 🆕 批 9。第二道（理由同上：防绕过协议层的调用方 —— 内部直调 /
        # 将来某个不走 pydantic 的入口）。
        # ⚠️ 与 `context_turns` 那条**逐字同源**（范围常量取自 store）——
        # 三处（协议层 `ge/le` / 这里 / 前端输入框）同一条口径，改一处要一起改。
        from ..config import settings as _settings
        from ..utils.agent_config_store import (
            MAX_CONTEXT_INPUT_MAX,
            MIN_CONTEXT_INPUT_MAX,
            output_reserve_tokens,
        )

        if not (MIN_CONTEXT_INPUT_MAX <= req.context_input_max <= MAX_CONTEXT_INPUT_MAX):
            raise HTTPException(
                status_code=400,
                detail=f"输入上限必须 {MIN_CONTEXT_INPUT_MAX}~{MAX_CONTEXT_INPUT_MAX} token 之间")
        # 🔴 **与输出预留的耦合**（批 9 设计稿 §4.5）：闸门判的是
        # 「输入估算 + 预留 ≤ 上限」⇒ 上限必须**严格大于**预留。否则这个值一配进去，
        # **任何**输入（哪怕只有系统提示词）都判超限 ⇒ 每一轮都在裁剪，
        # 用户看到的是"这东西疯了"，而且没有任何红灯说是因为上限配小了。
        # ⚠️ 下界 16000 已经盖住了当前的 `llm_max_tokens`(8192 ⇒ 预留 12288)
        # ⇒ 正常走不到这条。它存在是因为**将来有人把 `llm_max_tokens` 调大**时，
        # 那两处**没有任何联动** —— 这条就是那个联动。
        _reserve = output_reserve_tokens(int(_settings.llm_max_tokens))
        if req.context_input_max <= _reserve:
            raise HTTPException(
                status_code=400,
                detail=f"输入上限必须大于输出预留（{_reserve} token = 1.5 × "
                       f"llm_max_tokens），否则每次调用都会被判超限")
        input_max = int(req.context_input_max)

    if req.skill_ids is not None:
        # 🔄 S3′：一条线进来，**在同一处**校验 + 按 `drive_mode` 拆回两个存储键。
        from ..agent.skills.catalog import validate_and_split

        # pydantic 的 `max_length` 已经在协议层拦过一次；这里是**第二道**，
        # 防的是绕过协议层的调用方（内部直调 / 将来某个不走 pydantic 的入口）。
        # ⚠️ 与 `kb_ids` / `context_turns` 那两条**逐字同源**（上限常量取自
        # `agent/skills/catalog.py`）—— 三处（协议层 / 这里 / 前端勾选）同一条口径。
        wanted = list(dict.fromkeys(
            v.strip() for v in req.skill_ids if isinstance(v, str) and v.strip()))
        # 🔴 **校验与拆分在同一个函数里**（`validate_and_split`），⛔ 别在这里再判一遍
        # "哪些是流程"：拆分的依据（`drive_mode`）与校验的依据是**同一个**，
        # 两处各写一遍的失效形态是"路由按旧规则放行、那边按新规则拆"。
        # 🔴 **400 而不是静默过滤**：写侧与读侧的失效形态**必须不同**。
        # 读侧（挂载）把注册表里没有的 id 丢掉是因为那份配置是**上一次**写的、
        # 用户此刻没做错事；而写侧是他**现在**提交的 —— 悄悄丢掉一个，
        # 他会以为勾上了，而界面上那个勾**不会**出现（因为它不在目录里），
        # 于是现象是"我点了保存，勾没勾上，也不报错"。
        # ⚠️ **空表不在这里被拦**：`[]` 是"把全部技能关掉"，是明确要求
        # （`validate_and_split([])` 回 `([], "", [])`），与"这次没提到它"是两件事。
        # 🔄 S5′b：返回从 2 元组变成 **3 元组**（多一个 `uploaded_skill_ids`）——
        # 上传那批与「方案」是**两份配额、两个存储键**，理由见 `catalog.py` 那段。
        try:
            scenario_ids, flow_id, uploaded_ids = validate_and_split(wanted)
        except ValueError as exc:
            # ⚠️ **照原样透传那句 message**：它是在"知道自己在说什么"的那一层写的
            # （哪个 id 不认识 / 超的是哪一类上限），这里再包一层就丢了上下文。
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    if req.max_iters is not None or req.total_timeout_s is not None:
        # pydantic 的 `ge/le` 已经在协议层拦过一次；这里是**第二道**，
        # 防的是绕过协议层的调用方（内部直调 / 将来某个不走 pydantic 的入口）。
        # ⚠️ 与 `kb_ids` / `context_turns` 那两条**逐字同源**（范围常量取自 store）——
        # 三处（协议层 / 这里 / 前端滑块）同一条口径，改一处要一起改。
        from ..config import settings
        from ..utils.agent_config_store import (
            MAX_AGENT_ITERS,
            MAX_TOTAL_TIMEOUT_S,
            MIN_AGENT_ITERS,
            MIN_TOTAL_TIMEOUT_S,
            budget_mismatch,
        )

        if req.max_iters is not None and not (
                MIN_AGENT_ITERS <= req.max_iters <= MAX_AGENT_ITERS):
            raise HTTPException(
                status_code=400,
                detail=f"轮次上限必须在 {MIN_AGENT_ITERS}~{MAX_AGENT_ITERS} 之间")
        if req.total_timeout_s is not None and not (
                MIN_TOTAL_TIMEOUT_S <= req.total_timeout_s <= MAX_TOTAL_TIMEOUT_S):
            raise HTTPException(
                status_code=400,
                detail=f"整轮预算必须在 {MIN_TOTAL_TIMEOUT_S:g}~{MAX_TOTAL_TIMEOUT_S:g} 秒之间")
        iters = int(req.max_iters) if req.max_iters is not None else None
        budget = float(req.total_timeout_s) if req.total_timeout_s is not None else None

        # 🔴 **耦合校验看的是「生效的那一对」，不是请求里出现的那半对。**
        # 只改其中一半时，另一半在库里（或平台默认值上）—— 只拿请求体里那两个值
        # 去算，会在"只把预算调小"时**看不见**库里那个大轮次，于是这次改动被放行，
        # 而跑起来的终局从「轮次用尽」变成「整轮超时」。
        cur_iters, cur_budget = _agent_cfg_store().budgets(tenant_id)
        eff_iters = (iters if iters is not None
                     else (cur_iters if cur_iters is not None
                           else int(settings.agent_max_iters)))
        eff_budget = (budget if budget is not None
                      else (cur_budget if cur_budget is not None
                            else float(settings.agent_total_timeout)))
        mismatch = budget_mismatch(eff_iters, eff_budget)
        if mismatch:
            raise HTTPException(status_code=400, detail=mismatch)

    # ── 内容 CAS：这两张停用表在编辑期间被别人改过 ⇒ 409，不静默覆盖 ──
    # 🔴 这是本端点 docstring 里那句「谁最后保存谁赢」的收敛：面板挂载时回读一份草稿，
    # 用户在面板上点勾选的每一发都是**整表替换** ⇒ 期间别处（超管门户 / 另一个标签页）
    # 的改动会被无声盖掉。基线只覆盖**本次真会写**的那两张表。
    # ⚠️ 判定放在**各组都验完之后**（同 400 的顺序理由：可自己改的先说）。
    if req.disabled_tools is not None or req.disabled_skills is not None:
        from ..utils.tenant_mcp_ext import stop_table_conflict

        reason = stop_table_conflict(tenant_id, req.mcp_ext_baseline)
        if reason:
            raise HTTPException(status_code=409, detail=reason)

    # ══ ② 各组都合法，这才开始写 ══════════════════════════════════════════
    out: dict = {}

    if names is not None or skill_keys is not None:
        from ..utils.tenant_mcp_ext import invalidate_mcp_ext
        from ..utils.tenant_store import get_tenant_store

        # 🔴 只把**带了的那一个**子键放进 `mcp_ext`。`update` 是**顶层按键合并**
        # ⇒ 没带的子键原封不动。⛔ 别写成"一次写全两个数组"：那会把本次请求
        # 没提到的另一张表覆盖成它当前读到的值（多写面下 = 静默回滚别人的改动）。
        patch: dict = {}
        if names is not None:
            patch["disabled_tools"] = names
        if skill_keys is not None:
            patch["disabled_skills"] = skill_keys
        t = get_tenant_store().update(tenant_id, mcp_ext=patch)
        if t is None:
            raise HTTPException(status_code=404, detail=f"空间 '{tenant_id}' 不存在")
        # 🔴 **必须清缓存**（`utils/tenant_mcp_ext` 的 45s TTL）。不调的话：改完要等
        # 最长 45 秒才生效，而界面上勾选框**当场就变了**（前端是乐观更新）——
        # 用户看到"停了但还能调"，再点一次又好了，这是最难复现的一类报告。
        # ⚠️ 两张表**共用同一个缓存**（`_cache` 一个键存一个空间的整份状态）
        # ⇒ 一次调用就够，⛔ 别为两个子键清两次。
        invalidate_mcp_ext(tenant_id)
        if names is not None:
            out["disabled_tools"] = names
        if skill_keys is not None:
            out["disabled_skills"] = skill_keys

    if to_save is not None:
        saved = _agent_cfg_store().set_kb_ids(tenant_id, to_save)
        if saved is None:
            raise HTTPException(status_code=404, detail=f"空间 '{tenant_id}' 不存在")
        # 🔴 回吐的是**落库后的值**（去重保序后的），不是请求里的原值 ——
        # 前端据此覆盖本地状态，回吐原值会让"我传了 [A,A]"在界面上留两个勾。
        out["kb_ids"] = saved

    if turns is not None:
        saved_turns = _agent_cfg_store().set_context_turns(tenant_id, turns)
        if saved_turns is None:
            raise HTTPException(status_code=404, detail=f"空间 '{tenant_id}' 不存在")
        out["context_turns"] = saved_turns

    if scenario_ids is not None:
        # 🔴 存储仍是**多个键、多次写**（⛔ 不合成一个：见 `skills/catalog.py` 开头
        # 那条"互斥性要**结构上**不可能，⛔ 不是靠校验拦住"；上传那批另立一个键的
        # 理由见 `agent_config_store._UPLOADED_SKILL_IDS_SUBKEY`）。
        # 读侧仍按这些键读 —— 所以这次写完之后，`GET` 回吐的那一条 `skill_ids`
        # 与"服务端真正会执行的那几条"是**同一个来源**。
        # 🆕 批 14b（变更记录表的**写点 W1**）：**在写之前**把旧的一份观测下来。
        #
        # 🔴 三个 setter 各自 `@_config_locked`（三次独立加锁）⇒ 这一读在**锁外**，
        # 并发保存会让两条记录的 `before` 相同。**那是已知且接受的** ——
        # 本表把 `before` 如实记成**平台观测到的事实**，⛔ 别为此把三个 setter 收成
        # 一次锁（那是改既有写侧，代价远大于这一栏的精度）。
        #
        # ⚠️ 只读 `scenarios_block` 一处就够：三个块方法**回的是同一份内层块**
        # （`agent_config[_CONFIG_KEY]`）。它们刻意不合并是"谁在读这一块"的可追责性
        # （见 store 里那三段 docstring），⛔ 不是三份不同的数据。
        from ..agent import config_changes as _changes

        _before_sel = _changes.selection_of(
            _agent_cfg_store().scenarios_block(tenant_id))
        saved_scen = _agent_cfg_store().set_scenario_ids(tenant_id, scenario_ids)
        if saved_scen is None:
            raise HTTPException(status_code=404, detail=f"空间 '{tenant_id}' 不存在")
        saved_flow = _agent_cfg_store().set_flow_id(tenant_id, flow_id)
        if saved_flow is None:
            raise HTTPException(status_code=404, detail=f"空间 '{tenant_id}' 不存在")
        saved_ups = _agent_cfg_store().set_uploaded_skill_ids(tenant_id, uploaded_ids)
        if saved_ups is None:
            raise HTTPException(status_code=404, detail=f"空间 '{tenant_id}' 不存在")
        # ⚠️ 回吐**落库后的那份**（去过空白 / 去过重），与 `kb_ids` 同理。
        # 🔴 **空表要照吐**（`out["skill_ids"] = []`）—— 前端据此把勾全部清掉；
        # 写成 `if saved_scen:` 的话"把技能全关掉"在界面上**什么都不会发生**。
        # ⚠️ 拼接顺序 = 目录里的顺序（方案那批在前、流程那条其后、上传那批最后），
        # 与 `catalog.catalog()` 回吐的 `skill_ids` **同序** —— 两处不同序的话，
        # 前端"回读覆盖"会让勾选的**显示顺序**在保存前后跳一下。
        out["skill_ids"] = (list(saved_scen)
                            + ([saved_flow] if saved_flow else [])
                            + list(saved_ups))
        # 🆕 批 14b：记一条。`after` = **刚落库的那一份**（`out["skill_ids"]`，
        # 去过空白 / 去过重后的），⛔ 不是请求里的原值 —— 与 `before` 必须同一词汇表，
        # 否则"我传了 [A,A]"会被记成一次真变更。
        # 🔴 **记录失败绝不阻断保存**：`record` 回 `bool` 且⛔ 不抛；这里把它
        # **如实回吐**进响应（先例 `snapshot_saved`），⛔ 不静默吞 ——
        # 吞掉之后"时间线上为什么少一段"就没有任何答案了。
        out["change_logged"] = _changes.safe_record(
            tenant_id=tenant_id, kind=_changes.KIND_SKILLS_ENABLED,
            before=_before_sel, after=list(out["skill_ids"]))

    if iters is not None or budget is not None:
        # 🔴 **两个键一次写**（`set_budgets` 一次读-改-写）—— 拆成两次 setter 的话，
        # 后写的那次会拿它读到的旧块覆盖刚写的那半，表现为"同时改两个只生效一个"。
        # 理由在 `AgentConfigStore::set_budgets` 的 docstring 里。
        pair = _agent_cfg_store().set_budgets(
            tenant_id, max_iters=iters, total_timeout_s=budget)
        if pair is None:
            raise HTTPException(status_code=404, detail=f"空间 '{tenant_id}' 不存在")
        # ⚠️ 回吐**这次写进去的值**，不是 `pair` 里读回来的那两个 —— 与 `kb_ids`
        # 那条"回吐落库后的值"**不矛盾**：`kb_ids` 要回吐是因为落盘会去重 / 保序
        # （写进去的 ≠ 存下来的），而这两个是**标量**，`int()` / `float()` 之后
        # 原样往返。`pair` 那半是给"只写了一个"时要看另一半的人准备的，这里不用。
        if iters is not None:
            out["max_iters"] = iters
        if budget is not None:
            out["total_timeout_s"] = budget

    if input_max is not None:
        # 🆕 批 9：**单独一个 setter**，⛔ 不并进上面那组 —— `set_budgets` 一次写两个
        # 是因为它俩是**一笔账**（`budget_mismatch` 判的正是它俩的关系）；本值与它们
        # 的关系是**另一条**（与输出预留比），并在里面会让 `budgets()` 的 2 元组返回
        # 形状跟着变，而它已经有三个调用点按 2 元组解包。
        # ⚠️ 它同样是**子键级合并**（`_merge_block` 读-改-写）⇒ 与上面那组互不覆盖。
        saved_in = _agent_cfg_store().set_context_input_max(tenant_id, value=input_max)
        if saved_in is None:
            raise HTTPException(status_code=404, detail=f"空间 '{tenant_id}' 不存在")
        # ⚠️ 回吐**落库后读回来的那个**（`saved_in`）：`int()` 往返虽然等价，
        # 但读回来的那份是**归一器认过的**（`context_input_max_of`）——
        # 回吐一个归一器会判成畸形的值，等于让界面显示一个服务端其实不会用的数。
        out["context_input_max"] = saved_in

    from ..utils.audit_log import audit

    # 🔴 审计里数的是**停用表长度**，与超管那条同口径（`admin/tenant_routes.py`）。
    # 数反了（写成"启用了几个"）事后回看完全误导：这是一张"列出来才算停用"的表。
    bits = []
    if "disabled_tools" in out:
        bits.append(f"停用内置工具 {len(out['disabled_tools'])} 个")
    if "disabled_skills" in out:
        # 🔴 **单列一条，不与上面那句合并**：两者是两件事（一个是平台自带的工具、
        # 一个是超管配给这个空间的第三方能力包），合成一句会让事后看审计的人
        # 以为"外部工具出问题了"。数的是**停用表长度**（同口径）。
        bits.append(f"停用外部能力包 {len(out['disabled_skills'])} 个")
    if "kb_ids" in out:
        bits.append(f"勾选知识库 {len(out['kb_ids'])} 个")
    if "context_turns" in out:
        # 🔴 数的是**轮数本身**（不是长度）。⚠️ `0` 会走到这里（`"context_turns" in out`
        # 判的是键在不在，不是值真不真）—— 若写成 `if out.get("context_turns")`，
        # "把记忆关掉"这个**最该留痕**的操作会不进审计。
        bits.append(f"记忆轮数={out['context_turns']}")
    if "max_iters" in out:
        bits.append(f"轮次上限={out['max_iters']}")
    if "total_timeout_s" in out:
        # ⚠️ `:g` 去掉 `300.0` 那个没意义的小数尾巴（审计是给人读的）。
        bits.append(f"整轮预算={out['total_timeout_s']:g}s")
    if "context_input_max" in out:
        # 🆕 批 9。⚠️ 与上面那三条**同一口径**（只记**真写了**的组，⛔ 不记默认值）——
        # 记默认值的话，审计里会出现"输入上限=48000"这么一条**没人做过**的改动。
        bits.append(f"输入上限={out['context_input_max']}token")
    if "skill_ids" in out:
        # 🔴 数的是**条数**，但**把 id 也写进去** —— 只记"启用技能 2 条"的话，
        # 事后回看根本不知道是哪两条，而"平台发版删掉一条技能"这类事只能靠审计对出来。
        # ⚠️ `0` 会走到这里（判的是键在不在，不是值真不真）：**"把技能全关掉"
        # 是最该留痕的那个操作**，用 `if out.get(...)` 会把它漏掉 ——
        # 与上面 `context_turns` 那条是同一个坑，⛔ 别"顺手简化"。
        # 🔄 S3′：方案与流程**合成一行**（线上已是同一条列表，审计再分两行
        # 就会出现"库里一条、日志两条"的错位）。
        which = "、".join(out["skill_ids"]) or "无"
        bits.append(f"启用技能 {len(out['skill_ids'])} 条（{which}）")
    audit(username, "修改智能调度配置",
          f"空间={tenant_id} {'、'.join(bits) or '无变化'}",
          request.client.host if request.client else "")
    return out


# ═══════════════════════════════════════════════════════════
#  系统提示词（工作台「提示词」分组：预览 / 编辑 / 快照回滚）
# ═══════════════════════════════════════════════════════════

def _agent_tpl_id(tenant_id: str) -> str:
    """当前空间那条 agent 系统提示词模板的 id。

    🔴 **不许在本文件重算一遍 id 公式**（`{key}_{md5(tenant)[:6]}`）——
    读侧（`agent/loop.py::_agent_sys_prompt` → `deps.get_aux_prompt`）用的是
    `deps.aux_template_id`，写侧若各算一份，漂移的形态是**"保存成功了但不生效"**
    （写进 tpl A、每轮读的是 tpl B，两边都成功、没有报错）。⇒ 唯一实现，从那里取。
    """
    from ..agent.loop import AGENT_SYS_PROMPT_KEY
    from .deps import aux_template_id

    return aux_template_id(AGENT_SYS_PROMPT_KEY, tenant_id)


def _read_effective_prompt(tenant_id: str) -> str:
    """**当前生效**的提示词 —— 走 `agent/loop.py` 每轮自己那条读路径。

    ⚠️ 刻意调 `get_aux_prompt`（它顺带做惰性种子化）而不是 `store.get(tpl_id)`：
    后者在模板还没种子化的空间上会回一个"空提示词"，而**模型实际用的是内置原文**
    ⇒ 面板会显示成空白，用户以为提示词是空的。前者回的就是**模型真正收到的那段**。

    🔴 **这里拿到的绝不含工具清单**：`_tool_catalog(specs)` 是 `loop.py:1099` 每轮
    现拼上去的（按空间开关 + 外部能力包现算），**不在模板里**。⛔ 本文件任何地方都
    不许把清单拼进来回吐 —— 那会让用户一保存就把一份**会过期的清单**冻进提示词，
    表现为"我在左栏关掉了某个工具，模型却还在调它"（清单里还写着它能用）。
    """
    from ..agent.loop import AGENT_SYS_PROMPT_KEY, agent_default_prompt
    from .deps import get_aux_prompt

    return get_aux_prompt(tenant_id, AGENT_SYS_PROMPT_KEY, agent_default_prompt())


def _prompt_preview(text: str, n: int = 200) -> str:
    """历史列表里的一行摘要。**换行折成空格**：JSON 里留着 `\\n` 会让前端列表项
    高度不受控（一段提示词的换行数不可控）。

    ⚠️ 这只是**列表用**的摘要；`system_prompt` 全文字段**同时**在响应里（见
    `_prompt_payload`）⇒ 前端点开"预览"用的是全文，不是这段摘要。
    """
    flat = " ".join((text or "").split())
    return flat[:n] + ("…" if len(flat) > n else "")


def _prompt_payload(tenant_id: str, *, message: str = "",
                    snapshot_saved: bool = True, changed: bool = True) -> dict:
    """提示词面板的**唯一**响应形状 —— GET / PUT / 回滚**三个端点共用**。

    🔴 三个端点回同一个形状是**有意的**：前端在保存/回滚成功后直接用响应覆盖本地状态
    （照 `saveAgentConfig` 的乐观更新姿势）。若写端点回的形状与读端点不同，
    前端就得"保存完再 GET 一次"——而"忘记再 GET"的表现是**面板显示旧内容**
    （用户刚改完，界面上是自己改之前的样子），极难自查。
    """
    from ..agent import prompt_history

    tpl_id = _agent_tpl_id(tenant_id)
    current = _read_effective_prompt(tenant_id)
    from ..agent.loop import agent_default_prompt
    from ..utils.agent_config_store import (
        MAX_CONTEXT_TURNS,
        MIN_CONTEXT_TURNS,
    )

    seed = agent_default_prompt()
    return {
        "tpl_id": tpl_id,
        "system_prompt": current,
        # 内置种子的**原文** —— 面板的"恢复内置原文"按钮把它填进编辑框，
        # 用户确认后走同一条 `PUT`（⛔ 不做一个"恢复默认"的专用写端点：
        # 那条路会绕过留档，于是恢复默认本身变得不可撤销）。
        "default_system_prompt": seed,
        # ⚠️ 这是**逐字比较**得到的提示，不是存储里的一个标记位（没有那个位）。
        # 名字里的 `is_seed` 就是让它别被读成"用户从没改过"——用户完全可能
        # 改完之后又手动敲回一模一样的文本。
        "is_seed_prompt": current.strip() == seed.strip(),
        "versions": [
            {**v, "preview": _prompt_preview(v["system_prompt"])}
            for v in prompt_history.versions(tpl_id)
        ],
        "max_versions": prompt_history.MAX_VERSIONS,
        # 本轮这次操作的结果（GET 时恒为"无操作"，见默认值）
        "changed": changed,
        # 🔴 留档失败**必须**让用户看见（`record` 返回 `False` 时不抛）——
        # 静默吞掉的表现是"保存成功了但历史里没有这条"，而回滚功能正是为此存在。
        "snapshot_saved": snapshot_saved,
        "message": message,
        "context_turns_min": MIN_CONTEXT_TURNS,
        "context_turns_max": MAX_CONTEXT_TURNS,
    }


@router.get("/prompt", dependencies=_GATE)
async def get_agent_prompt(request: Request):
    """提示词面板的**读面**：当前生效的提示词 + 内置原文 + 历史版本列表。

    ## 为什么读面**不判角色**（与 `GET /config` 同一条理由）

    它回的是**本空间自己的**一段提示词文本（是给模型看的说明，不是任何凭据/数据）
    + 它的历史。写面（`PUT` / 回滚）判 `admin`+ ⇒ 「谁能改」由写面把关。
    ⛔ 别为了"对齐"给读面也加一道角色门：那只会多一个失败模式（左栏本来就是
    admin+ 才渲染的）。

    ## 🔴 不回吐工具清单

    见 `_read_effective_prompt` 的红线。这段文本**就是存储里的那一份**，
    模型收到的"模板 + 清单"是运行时拼的，两者不是一回事。
    """
    tenant_id = get_tenant(request)
    return _prompt_payload(tenant_id)


@router.put("/prompt", dependencies=_GATE)
async def put_agent_prompt(req: AgentPromptRequest, request: Request):
    """保存提示词（`admin`+）。**先给旧值留档，再写新值**。

    ## 🔴 空提示词 ⇒ 400（不能存）

    存成空串会让 `deps.get_aux_prompt` 的 `if tpl and tpl.system_prompt` **静默回落**
    内置种子 ⇒ 用户清空保存后看到的仍是老提示词（还以为是缓存）——
    **"我做了什么"与"实际生效什么"不一致**正是本仓最排斥的那类失败。
    要恢复内置原文，请显式把 `default_system_prompt` 存回来（那样历史里也有痕）。

    ## 🔴 留档失败不抛，但**如实上报**

    见 `agent/prompt_history.py::record` 的 docstring：响应里的 `snapshot_saved`
    为 `False` 时这次保存**内容生效了、但没留档** ⇒ 前端必须提示用户
    （否则"回滚"在用户最需要它的时候是空的：他以为有历史，其实没有）。
    """
    username = _require_admin(request)
    tenant_id = get_tenant(request)

    new_prompt = req.system_prompt
    if not new_prompt.strip():
        raise HTTPException(status_code=400, detail="系统提示词不能为空（要恢复内置原文请显式保存它）")

    from ..agent import prompt_history

    tpl_id = _agent_tpl_id(tenant_id)
    current = _read_effective_prompt(tenant_id)

    if new_prompt == current:
        # 逐字没变 ⇒ **不写也不留档**（写了只是把当前值复制进历史，破坏
        # "历史里只有被替换过的值"这条不变式）。⚠️ 但**别静默 200**：
        # `changed=False` + 一句人话，让"我点了保存怎么没反应"有答案。
        return _prompt_payload(tenant_id, changed=False,
                               message="内容与当前值相同，未做改动。")

    # 🔴 顺序：**先留档旧值，再写新值**。反过来的话写成功而留档失败 ⇒ 旧值**永久丢失**，
    # 而"旧值"正是回滚唯一的往返回路。反过来失败（留档成功、写入失败）最坏是
    # 历史里多一条与当前值相同的记录 —— `record` 的值去重会让下一次保存不再重复。
    snapshot_ok = prompt_history.record(tpl_id, tenant_id, current, username)

    from .deps import get_prompt_store

    store = get_prompt_store(tenant_id)
    if store is None or store.update(tpl_id, system_prompt=new_prompt) is None:
        # 模板行没了 / id 落在 `BUILTIN_PRESETS`（不该发生）。⚠️ **不吞**：
        # 用户以为保存了、实际没生效，比报错坏得多。
        raise HTTPException(status_code=404, detail="提示词模板不存在（请刷新后重试）")

    from ..utils.audit_log import audit

    # 🔴 审计**只记长度与是否留档，不记正文**：提示词可能含业务口径/内部表名，
    # 而审计日志是给更广的角色看的（见 `utils/audit_log.py` 的可见范围）。
    audit(username, "修改智能调度提示词",
          f"空间={tenant_id} 长度={len(new_prompt)} 留档={'是' if snapshot_ok else '否'}",
          request.client.host if request.client else "")
    return _prompt_payload(tenant_id, snapshot_saved=snapshot_ok, changed=True,
                           message="已保存。" if snapshot_ok else
                                   "已保存，但旧版本**没有留档成功**（本次无法回滚到它）。")


@router.post("/prompt/rollback", dependencies=_GATE)
async def rollback_agent_prompt(req: AgentPromptRollbackRequest, request: Request):
    """把某个历史版本写回当前值（`admin`+）。**回滚本身也先留档当前值** ⇒ 可撤销。

    ## 🔴 为什么是 `POST` 而不是 `GET` / 不是一个"撤销"按钮

    回滚是**写操作**，语义是"用这一版覆盖当前值"。它**不是** `PUT` 的别名：载荷是
    **版本 id** 而不是正文（正文在库里，前端不必来回搬运 4KB 文本）。
    🔴 且它**必须**留档当前值 —— 否则"回滚"会成为一个比"保存"更危险的操作
    （点错了没有往返回路），而人点回滚的时机恰恰是"我慌了"。

    ## 🔴 覆盖不了"本空间的模板"

    `get_version(tpl_id, version_id)` **两个条件都要**（见 `prompt_history.py`）：
    只按版本 id 查等于把"拿到别人空间的历史行"留成一个可能 —— id 虽难猜，
    但"难猜"不是访问控制。取不到一律 **404**（沿用"不存在与不归你必须是同一件事"）。
    """
    username = _require_admin(request)
    tenant_id = get_tenant(request)

    from ..agent import prompt_history

    tpl_id = _agent_tpl_id(tenant_id)
    version = prompt_history.get_version(tpl_id, req.version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="该历史版本不存在")

    target = version["system_prompt"]
    if not target.strip():
        # 与 `PUT` 同一条护栏：空提示词存进去会被 `get_aux_prompt` 静默回落成内置种子
        # ⇒ "回滚成功了但看起来没变"。⛔ 别为了"能清空"放行。
        raise HTTPException(status_code=400, detail="该版本内容为空，无法回滚（空提示词会被静默回落）")

    current = _read_effective_prompt(tenant_id)
    if target == current:
        # 已经是这一版 ⇒ 不写、不留档（否则每点一次都塞一条重复历史）。
        return _prompt_payload(tenant_id, changed=False,
                               message="当前已是这一版，未做改动。")

    snapshot_ok = prompt_history.record(tpl_id, tenant_id, current, username)

    from .deps import get_prompt_store

    store = get_prompt_store(tenant_id)
    if store is None or store.update(tpl_id, system_prompt=target) is None:
        raise HTTPException(status_code=404, detail="提示词模板不存在（请刷新后重试）")

    from ..utils.audit_log import audit

    audit(username, "回滚智能调度提示词",
          f"空间={tenant_id} 版本={req.version_id}（{version['created_at']}）"
          f" 留档={'是' if snapshot_ok else '否'}",
          request.client.host if request.client else "")
    return _prompt_payload(tenant_id, snapshot_saved=snapshot_ok, changed=True,
                           message=f"已回滚到 {version['created_at']} 的版本。" if snapshot_ok
                                   else f"已回滚到 {version['created_at']} 的版本，"
                                        f"但回滚前的值**没有留档成功**。")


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
                ctx=_build_ctx(req, request, conv_id),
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
                    "stage": STAGE_ERROR,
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
            # 🔴 这是**所有**帧的必经之路（含 `error` 那一帧 —— 它是直接 `queue.put`
            # 的，不走 `emit`）⇒ 契约版本在这里盖，而不是在每个 emit 点各写一遍：
            # 十来个调用点漏一个，症状是"某一类帧没有版本"，而前端只会把它当成
            # 旧服务端**静默**走兼容分支。见 `agent/events.py::stamp`。
            yield f"data: {json.dumps(_stamp_event(ev), ensure_ascii=False)}\n\n"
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
#  会话列表（看 / 切 / 改名 / 删）
# ═══════════════════════════════════════════════════════════

# ⚠️ 这组路径与上面两个**只差一个 `s`**：`/conversation`（单数）= **当前**线程，
# `/conversations`（复数）= **列/操作某条**线程。FastAPI 里是两个不同的字面量路径、
# 不冲突，但对人是个坑 ⇒ 两种语义在 URL 上就分开，⛔ 别给单数那条加 `?id=`
# （那条 docstring 明写「没有 `conversation_id` 入参」，加进去等于把两种语义揉成一个端点）。


@router.get("/conversations", dependencies=_GATE)
async def list_conversations(request: Request):
    """本用户可见的**线程列表** —— 供「历史对话」浮层。

    🔴 **只列有轮次的线程**，且筛选在 SQL 里、在 `LIMIT` 之前
    （见 `AgentConversationStore.list_threads` 的 docstring：先截断再筛会**静默返回 0 条**）。

    ⚠️ **上限 100、无 `offset`**：口径照 `list_tasks`（`:1457-1458`）
    「真到了需要翻页的规模，正确的做法是把筛选条件下推到 SQL，而不是加一个 `offset`」。

    🔴 **界面上 ⛔ 不能承诺"全部历史"**：`agent_conversations` 受 30 天 TTL 管
    （`retention.py` 按 `updated_at` 判超期）⇒ 这个列表**天然只覆盖 30 天**。
    """
    rows = _store(request).list_threads()
    return {"conversations": rows, "count": len(rows)}


@router.get("/conversations/{conv_id}", dependencies=_GATE)
async def get_conversation_by_id(request: Request, conv_id: str):
    """取**某一条**线程的轮次 —— 点列表里的一行就调它。

    🔴 404 而不是 403，走 `owns()` 的作用域校验（详见 `conversation_store.py:12-14`：
    403 等于承认「这条 id 存在，只是不归你」，拿 id 试一遍就能枚举别人建了哪些线程）。

    🆕 **`first_seq`** = 首条轮次的 `seq`，**不是 1 就说明"更早的看不到了"**
    （会话按 `updated_at` 判超期、轮次按 `created_at`，两者不同步 ⇒
    "还活着但很老"的线程，早期轮次可能已被 TTL 删掉）。
    数据是现成的 —— `turns()` 的 `_turn_dict` 本就有 `seq`，取首条即可，**不多一次查询**。

    🔴 **判断在后端、前端只表述**（`ExtView.vue` 那段 `probedAt` 的注释立的分工）：
    前端**不按 `seq` 缺口自己推**，否则"什么算被清理"就有两份定义。
    ⚠️ 一个数同时盖两种原因（TTL 删了一半 / 轮次超过 `MAX_RESTORE_TURNS` 被截断），
    这是**有意的** —— 拆开就得在屏上解释内部概念，而它对用户没有意义。
    """
    store = _store(request)
    if not store.owns(conv_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    turns = store.turns(conv_id)
    first_seq = int(turns[0]["seq"]) if turns else 0
    return {"conversation_id": conv_id, "turns": turns,
            "first_seq": first_seq, "count": len(turns)}


@router.patch("/conversations/{conv_id}", dependencies=_GATE)
async def rename_conversation(request: Request, conv_id: str,
                              req: AgentConversationRenameRequest):
    """给一条线程**改名**。

    🔴 **为什么值得做**：自动标题取自**第一个问题的前 40 字**
    （`conversation_store.py:202-203`）⇒ 「帮我看看这个」这类开场，标题**等于没有**。
    而列表一长，标题就是**唯一的识别手段**。

    🔴🔴 **这里必须先判「trim 后为空」⇒ 400**（`min_length=1` 拦不住 `"   "`）。
    允许存进空串的话，下一轮提问会被 `append_turn:202` 的
    `if not conv.title or conv.title == "新对话"` 当成"还没起过名"直接覆盖
    ⇒ 用户看到**「我改的名字自己变回去了」**，而且**不报错**。
    焊死之后不变式只有一句话：**非空 title 永不被自动覆盖**。

    ⚠️ **不进审计**：改名是纯标签操作，进审计只是噪声
    （对照：`DELETE` 那条**要**进 —— 见那里的理由）。

    🔴 **不 bump `updated_at`**（`AgentConversationStore.rename` 的 docstring 详述），
    ⇒ 改完名字那一行**不会当着用户的面跳走**。
    """
    title = (req.title or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="标题不能为空")
    if not _store(request).rename(conv_id, title):
        raise HTTPException(status_code=404, detail="会话不存在")
    return {"conversation_id": conv_id, "title": title}


@router.delete("/conversations/{conv_id}", dependencies=_GATE)
async def delete_conversation(request: Request, conv_id: str):
    """删掉一条线程**连同它所有的轮次**（同一个事务）。

    ✅ **删「当前」那条不需要任何特殊逻辑**：`GET /agent/conversation` 在无线程时
    返回 `{conversation_id: "", turns: []}`（`:1358` 明写**「不是 404」**），
    前端的空串态本来就有，下一次提问走 `:1269` 的懒建 ⇒ **服务端零特殊分支**。
    ⚠️ 但**前端必须把 `conversationId` 与 `messages` 一起清**（与「切换」同一条纪律）。

    🔴 **要进审计**（10-05 拍板），依据是**一致性**：TTL 清理**已经**审计了「删会话」
    （`retention.py:64` 的 `agent.retention`，detail 里就是「删会话 N 条」）。
    用户主动删却不记 ⇒ 审计表里这一类事件**只有系统那一半**，
    事后回看会得到「没人删过」的错误印象。

    🔴🔴 **⛔ 不记 `title`**：`title = question[:40]`，**它就是用户的原始问题**，
    可能含业务口径 / 内部表名。先例见本文件 `:1160-1161`（提示词那条）
    「审计**只记长度与是否留档，不记正文**」—— 理由同源：**审计的可见范围比内容宽**。
    轮次数从 `delete()` 顺手拿（删完再数就只会数到 0）。
    """
    store = _store(request)
    n = store.delete(conv_id)
    if n is None:
        raise HTTPException(status_code=404, detail="会话不存在")

    from ..utils.audit_log import audit

    audit(_current_user(request), "删除智能调度会话",
          f"空间={get_tenant(request)} 会话={conv_id} 轮次={n}",
          request.client.host if request.client else "")
    return {"deleted": True, "conversation_id": conv_id, "turns": n}


# ═══════════════════════════════════════════════════════════
#  会话附件（设计稿 `docs/archive/agent-attachment-design.md` §5 的上传 / 下载面）
# ═══════════════════════════════════════════════════════════

def _att_store(request: Request, conv_id: str) -> AgentAttachmentStore:
    """本请求作用域内的附件 store —— `(租户, 用户, 会话)` **三维都在这里定死**（§4 D3）。"""
    return AgentAttachmentStore(get_tenant(request), _current_user(request), conv_id)


def _content_disposition(filename: str, fallback: str,
                         disposition: str = "attachment") -> str:
    """附件的下载头。⛔ **不能照抄本仓别处的 `filename="{name}"`**。

    那条先例自己的注释就写着「若哪天把 `version` 放宽到允许中文，这一行会变成 500
    （HTTP 头是 latin-1）」（`admin/agent_skill_routes.py:269`）—— 而**附件名就是用户起的**，
    中文是最常见的情况（`报告.pdf`）⇒ 直接插值 = 用户传个中文名，下载就 500。
    ⇒ `filename*=` 走 RFC 5987 的百分号编码，另给一个纯 ASCII 的 `filename=` 兜底
    （老客户端挑它）。⚠️ 兜底用 `fallback`（服务端生成的 `{id}.{ext}`，恒 ASCII），
    ⛔ 不是把中文转拼音或删字符 —— 那会让下载下来的名字"看着像、其实不对"。

    🔴 `disposition` 只有两档，且 `inline` 只有 `download_attachment` 在**媒体类型是
    `application/pdf`** 时才传（理由写在那个 handler 里）—— 它是**白名单式**的一档，
    ⛔ 不是"调用方想内联就内联"的开关：本仓上传件带用户内容，浏览器在我们这个源里
    渲染任意字节是另一件事。

    🆕 2026-11-07 文件分享的公开下载也要同一个头 ⇒ 实现搬到
    `utils/file_share_store.content_disposition`（**只有那一份**），这里只做委托。
    """
    from ..utils.file_share_store import content_disposition

    return content_disposition(filename, fallback, disposition)


@router.post("/attachments", dependencies=_GATE)
async def upload_attachments(request: Request,
                             files: Annotated[list[UploadFile], File()]):
    """上传一批附件到某条会话（表单里的 `conversation_id` **可以为空**）。

    🔴 **会话可以还没建**：用户完全可能**先把文件拖进来、再提问**，而线程是第一次提问
    时才懒建的（`POST /agent/run` 那条）：⇒ 这里照同一条懒建走，并把**新建出来的 id
    回给前端**由它采纳。⛔ 别在这里拒绝空 id —— 那等于把"先传文件"这条最自然的顺序堵死。

    🔴 **逐文件的 `status` 就是 §10.2 那四态的来源**：`ready` / `failed` /
    `rejected`（不支持的类型 / 超过 20MB / 空文件）。⚠️ 三种 `rejected` **都不落库**
    —— "不支持的类型"在界面上是一个**响应态、不是一条记录**（它没有 id 可点、也不该占
    TTL 与磁盘）。另有一个 `error`（第五态）：**存不下**（磁盘或元数据库坏了），
    它不是 §10.2 的显示态，是**传输层的失败**，前端应当按调用点失败提示处理。

    🔴 **白名单在这里判一次、`classify` 里再判一次**（顺序：这里判是为了**先拒后读**，
    别把 20MB 读进内存再拒）。⛔ 别删任何一处，理由写在 `classify` 的 docstring 里。

    🔴 **每条结果**都带**同一套七个键**（`filename / attachment_id / status / kind /
    text_chars / error / size_bytes`），`rejected` 的那三种也一样（值留空）。⛔ 别为了"省两个字段"
    让它们少键：§10.2 要界面把**已就绪 / 解析失败 / 不支持的类型**渲染成**同一张列表**，
    少键就等于逼前端按 `status` 分叉去猜"这个状态下有没有 `kind`"——
    而那种分叉写错了**不会报错**，只会安静地显示空白。

    ⚠️ `size_bytes` 的 **`0` = 不知道**（界面据此**不显示**这一格），⛔ 别读成"这个文件
    是 0 字节"：「不支持的文件类型」那一支**刻意在 `read()` 之前就拒掉**（见上），所以
    那一支**根本没有字节数可报**；真实大小只在**读到字节之后**的那几支上有
    （超限 / 就绪 / 解析失败）。
    """
    conv_store = _store(request)
    form = await request.form()
    conv_id = str(form.get("conversation_id") or "").strip()
    if conv_id:
        if not conv_store.owns(conv_id):
            raise HTTPException(status_code=404, detail="会话不存在")
    else:
        conv_id = conv_store.create()

    if len(files) > MAX_BATCH_FILES:
        raise HTTPException(status_code=400, detail=f"单次最多 {MAX_BATCH_FILES} 个文件")

    st = AgentAttachmentStore(get_tenant(request), _current_user(request), conv_id)

    def _rejected(name: str, why: str, size: int = 0) -> dict:
        return {"filename": name, "attachment_id": "", "status": "rejected",
                "kind": "", "text_chars": 0, "error": why,
                "size_bytes": int(size or 0)}

    results = []
    for f in files:
        name = f.filename or "untitled"
        ext = ext_of(name)
        if ext not in ALLOWED_EXTS:
            results.append(_rejected(
                name, "不支持的文件类型"
                      f"：{('.' + ext) if ext else '（没有后缀）'}"))
            continue
        raw = await f.read()
        if not raw:
            results.append(_rejected(name, "文件是空的"))
            continue
        if len(raw) > MAX_FILE_BYTES:
            results.append(_rejected(
                name, f"超过 {MAX_FILE_BYTES // (1024 * 1024)}MB 限制", len(raw)))
            continue

        verdict = classify(name, raw)
        att_id = st.store(data=raw, filename=name, ext=ext, **verdict)
        results.append({
            "filename": name,
            "attachment_id": att_id or "",
            "status": verdict["status"] if att_id else "error",
            "kind": verdict["kind"],
            "text_chars": verdict["text_chars"],
            "error": verdict["error"] if att_id else "保存失败（磁盘或数据库不可写）",
            "size_bytes": len(raw),
        })
    logger.info("📎 附件上传：会话=%s 收 %d 份、其中就绪 %d 份",
                conv_id, len(files), sum(1 for r in results if r["status"] == "ready"))
    return {"conversation_id": conv_id, "results": results, "count": len(results)}


@router.post("/asr", dependencies=_GATE)
async def transcribe(request: Request, audio: Annotated[UploadFile, File()]):
    """语音输入转写：把浏览器录的一段 WAV **原样转发**给 ASR 侧车（`asr_service.py`）。

    §为什么要有这一跳（⛔ 别把它当成"多此一举的中转"）
    -------------------------------------------------
    侧车绑 `127.0.0.1:8003` 且**没有任何鉴权**，浏览器**结构上够不着它**：
      · 原生部署：页面在 :8000、侧车在 :8003 ⇒ 跨源；侧车没有 CORS 中间件，
        `Content-Type: audio/wav` 又不属于 CORS 安全列表 ⇒ 一定触发预检、一定失败。
      · 容器部署：compose 里那一块**刻意不 publish 端口**（见 docker-compose.yml 的注释）
        ⇒ 浏览器连"有个 8003"都不知道。
    ⇒ 侧车只能由**服务端**调用，这一跳是设计的一部分，不是绕路。

    §转发而不是"解析后再发"（🔴 判据：格式只能有**一个**裁判）
    -----------------------------------------------------------
    请求体**逐字节**转发，本函数**不做任何**解码/重采样/格式嗅探。侧车的 `/asr`
    刻意是"格式不对就 400 + 人话"的硬闸门（见 `asr_service.py` 的 §音频格式）；
    这一层若自作主张宽容一次，那道闸门就变成"有时候管用"——等于没有。

    §状态码原样透传（⚠️ 前端要能分清"服务没起"和"录音格式不对"）
    ------------------------------------------------------------
    侧车的 503（模型未就绪）与 400（格式不对）**码不变、`detail` 用侧车自己那句**。
    ⛔ 别统一兜成 500：前端对这两种的处置**方向相反**——一个是"稍后再试/去看侧车日志"，
    另一个是"录音端产出的格式不对"，糊成一个码就只能显示一句没用的"失败了"。
    侧车连不上（没起）是第三种，本层自己判、给 503。

    §实现已抽出（2026-10-25）
    ------------------------
    转发体的**唯一**实现在 `api/asr_proxy.py::forward_asr` —— 门户（数据问答 / RAG）
    也要语音输入，而它们不能走这条（挂 `_GATE`，只开数据问答的租户会 403）⇒
    另有一条平台级 `POST /api/v1/asr`。上面三段理由**仍然以这里为准**，
    实现在那一份，⛔ 别在这里再写一份转发。
    """
    return await forward_asr(await audio.read())


@router.get("/attachments", dependencies=_GATE)
async def list_my_attachments(request: Request):
    """**文件板块**：我在**全部会话**里的附件，最新在前（§10 的**可见性**作用域）。

    🔴 **与紧跟着的那条不是同一条读路径，⛔ 别合并成一个端点**（§4 D3 的两个量）：
    - 这一条按 `(空间, 用户)` 取 —— 回答「**我能看见什么**」；
    - `/attachments/{conv_id}` 按会话取 —— 回答「**这次对话挂着什么**」。
    两者的**顺序也不同**（这里最新在前、那里上传先后）：前者给人看，后者给注入用。

    🔴 **每条都带 `conversation_id`**：下载与单删两条端点都是会话级路径
    （`/attachments/{conv_id}/{id}`），少了它这一页的文件**没有 URL 可点**。

    ⚠️ **已经被删掉的那条会话的残留行也在这里列出来**（三条级联失败时会留下）：
    它们照样列得出、也下载得回 —— 这比"列表里忽然少一条"要好，后者用户只会以为
    自己的文件丢了。⛔ 别在这里 join `agent_conversations` 把残留行滤掉。

    ⚠️ **`ok=false` 是"读失败"，⛔ 不是"没有文件"**：界面必须分开说
    （一个该说「读取失败，请重试」，另一个该说「还没有文件」）。把两者合成一个空列表，
    数据库一抖界面就会说「你还没有文件」—— 用户据此以为自己传丢了。

    ⚠️ 只读、无参数：作用域**从请求身份取死**（同 `clear_my_memories`）。
    ⛔ 别加 `?username=` 之类的入参 —— 「看**我的**文件」不是一个可以指定对象的动作。
    """
    return list_for_user(get_tenant(request), _current_user(request))


@router.get("/attachments/{conv_id}", dependencies=_GATE)
async def list_attachments(request: Request, conv_id: str):
    """这次对话**还挂着**的附件（含解析失败的）—— 对话屏附件条读它。

    🔴 **不筛 `status`**（同 `AgentAttachmentStore.load` 的理由）：界面要能如实显示
    "这份解析失败了"，筛掉就等于把"解析失败"显示成"用户没传"。
    🔴🆕 **但筛「卸下」**（`detached_at` 非空的不出现）：卸下的定义就是"不展示在输入上方
    （也不喂给模型）"，而这一条正是那个展示面 —— 判据写在 `load()` 里，⛔ 别在这层再写一份。

    🆕 `detached` = **这次对话被卸下的份数**，附件条据此显示
    「已卸下 N 份 · 挂回」（`remount` 那条端点的入口）。⚠️ 它与 `count` **不是一回事**：
    `count` 是"现在读得到的"、`detached` 是"收起来了的"，两者相加才是这条对话传过的总数。
    ⛔ 别让界面把 `detached` 那几份渲染成"不见了" —— 它们在「文件」屏里**照样列、照样下载**。

    ⚠️ 作用域是**会话级**（§4 D3 的检索作用域）；**用户级**的文件板块（可见性）是另一个
    读路径（`GET /attachments`），⛔ 别在这里加"传空 conv 就列全部"那种开关
    —— 那会让"检索作用域"与"可见性"两个量悄悄合并，正是 §4 D3 点名要避免的。
    """
    if not _store(request).owns(conv_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    st = _att_store(request, conv_id)
    rows = st.load()
    return {"conversation_id": conv_id, "attachments": rows,
            "count": len(rows), "detached": len(st.detached_ids())}


@router.post("/attachments/{conv_id}/detach", dependencies=_GATE)
async def detach_attachments(request: Request, conv_id: str):
    """把这次对话的附件**卸下**（不带请求体 = 全部；带 `{"ids": [...]}` = 只卸那几份）。

    ## 🔴 这条端点为什么存在（用户 2026-10-07 报的那件事）

    附件条上那颗「清空」**原来调的是 `DELETE /attachments/{conv_id}`** —— 一点下去
    行没了、字节被 `rmtree` 了、「文件」屏里那份也跟着没了。而那个位置（每轮重画的一排
    chip）在用户读来是"把这些收起来，别再占着输入框"，⛔ **不是**"永久删除"。

    现在这一颗走**卸下**：行、字节、解析产物、向量一概不动，只是**这一条对话**
    不再把它喂给模型、也不再显示在输入框上方。真正的删除留在「文件」屏（逐份、带确认）。

    ## 语义边界（三句话）

    - **卸下**：不展示、不喂、**什么都还在**（本端点）；
    - **删除**：`DELETE /attachments/{conv_id}/{attachment_id}` —— 行 + 文件 + 向量，
      文件屏那一条（带二次确认）；
    - **清空**：`DELETE /attachments/{conv_id}` —— 整条对话的真删。
      ⚠️ **界面已不再调它**（原来那颗「清空」改走本端点），留着是给 API 调用方用的，
      见那条端点自己的 docstring。

    ## 入参

    请求体**可选**：没有请求体 / 不是合法 JSON / 没有 `ids` 键 ⇒ **全部卸下**。
    ⚠️ `ids` 给了就**只认它**，但**空数组 `[]` = 一份都不卸**（返回 `0`），
    ⛔ 不是"全部" —— 两个意图必须分得开（同 `AgentAttachmentStore.detach` 的 docstring）。
    ⚠️ 传了 `ids` 时，**不在这条会话作用域里的 id 会被静默忽略**（少卸几份，⛔ 不是报错）：
    归属判断只有 `_att_query` 那一处，⛔ 别在这层另写一份。

    ## 幂等与 `500`

    🔴 **重复点不会重复打戳**（只动 `detached_at IS NULL` 的行）⇒ 已经卸下的再点一次
    返回 `0`，而**不会**把"第一次卸下的时间"改掉。
    🔴 `None`（没卸成）⇒ **500**，⛔ 不是 `{"detached": 0}`：合成 0 会让界面说
    「已卸下 0 份」，而用户看着文件还在、只能反复点（同 `clear_attachments` 那条）。
    """
    if not _store(request).owns(conv_id):
        raise HTTPException(status_code=404, detail="会话不存在")

    ids: list[str] | None = None
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001 —— 没有请求体 / 不是 JSON ⇒ 按"全部"处理
        body = None
    if isinstance(body, dict) and "ids" in body:
        raw = body.get("ids")
        # ⚠️ 形状不对就 **400**，⛔ 别宽容成 None（那会静默变成"全部卸下"——
        # 一个把"我只要卸这一份"变成"全收起来"的静默降级）。
        if not isinstance(raw, list) or any(not isinstance(i, str) for i in raw):
            raise HTTPException(
                status_code=400,
                detail="ids 必须是字符串数组（要卸下全部就不要传这个键）")
        ids = raw

    n = _att_store(request, conv_id).detach(ids)
    if n is None:
        raise HTTPException(status_code=500, detail="卸下失败：这些记录没能改过来")
    return {"detached": n, "conversation_id": conv_id}


@router.post("/attachments/{conv_id}/remount", dependencies=_GATE)
async def remount_attachments(request: Request, conv_id: str):
    """把这次对话**卸下的全部挂回来**（`detached_at` 置回 `NULL`），返回挂回几份。

    🔴 与 `detach` 是**同一条用户动作的反向**，入射口是附件条下方那一行
    「已卸下 N 份 · 挂回」。⛔ **没有"只挂回某一份"**：卸下之后那些 chip 已经不显示了，
    做逐份挂回就得先做一个"已卸下的清单"—— 而那份清单在产品上就是「文件」屏，
    它的动作是**删除**（同 `AgentAttachmentStore.remount_all` 的 docstring）。

    🔴 **幂等**：只动 `detached_at` 非空的行 ⇒ 返回的 `N` 是"**这次**挂回了几份"，
    而不是"这条对话一共几份"。⛔ 别把判据改成"本会话所有行都 UPDATE 一遍"：
    界面要显示「已挂回 N 份」，那样就成了"一共几份"——一句多出来的假话。
    `0` = 本来就没有卸下的（正常）。
    🔴 `None` ⇒ **500**（同 `detach`）：⛔ 别回 `{"remounted": 0}`。
    """
    if not _store(request).owns(conv_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    n = _att_store(request, conv_id).remount_all()
    if n is None:
        raise HTTPException(status_code=500, detail="挂回失败：这些记录没能改过来")
    return {"remounted": n, "conversation_id": conv_id}


@router.get("/attachments/{conv_id}/{attachment_id}", dependencies=_GATE)
async def download_attachment(request: Request, conv_id: str, attachment_id: str,
                              inline: int = 0):
    """下载**一份**附件（**原字节**，⛔ 不是解析产物 —— 下载回来必须和传上去的一样）。

    🔴 404 而不是 403，且**先判会话归属、再判附件**（照 `get_conversation_by_id` 的教义：
    403 等于承认"这条 id 存在，只是不归你"，拿 id 试一遍就能枚举别人传过什么）。

    🔴 **"行在、文件不在"要单独说出来**：三条级联都是**先表后文件**（§6.2），所以这
    只可能是上次删文件失败留下的活口子。⛔ 别和"附件不存在"合成同一个 404 ——
    界面上一个该显示"已被清理"、另一个该显示"没有这份"，而用户看到的都是"点了没反应"。

    🔴🔴 **`?inline=1`：为什么 PDF 非要走这条同源 URL，而不能用 blob** —— 「文件」屏
    右栏原先是把字节取回来 `URL.createObjectURL` 再挂 `<iframe>`，**真机上被浏览器
    拒绝渲染**（Chrome：「该内容被屏蔽了。请联系网站所有者以解决此问题。」）。根因不在
    这条端点上：**blob 文档会继承创建它的那个文档的 CSP**（本地 scheme 的策略容器继承），
    而本站 HTML 页的 CSP 里同时有 `frame-ancestors 'none'` 与 `object-src 'none'`
    （`middleware/security.py`）⇒ 那个 PDF 文档**自己拒绝被嵌、也拒绝起阅读器插件**。
    ⚠️ 症状极难自查：代码看着全对（blob 造出来了、`<iframe>` 也挂上了），只有"那一片
    什么都不显示"。
    ⇒ 内联读一条**同源、非 text/html** 的 URL 就绕开两条：父页 `default-src 'self'`
    允许嵌同源（`frame-src` 回落），而中间件**只给 text/html 加 CSP** ⇒ 这个响应自己
    没有任何 CSP 可继承。

    ⚠️ `inline` 只对 **`application/pdf`** 生效（别的一律回落成下载）：浏览器的 PDF
    阅读器就是我们要的那一档，而"在我们这个源里内联渲染任意用户字节"是另一件事
    （SVG 之类能在本源里执行脚本）。认不出的类型本来就回 `application/octet-stream`。
    ⚠️ 传了 `inline` 但类型不在白名单里 ⇒ **静默回落成下载**，⛔ 不 400：那一侧的失败
    方向是安全的（用户拿到的是一个下载，而不是一段被渲染的字节）。
    """
    if not _store(request).owns(conv_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    st = _att_store(request, conv_id)
    row = st.find(attachment_id)
    if row is None:
        raise HTTPException(status_code=404, detail="附件不存在")
    disk = st.path_of(attachment_id, row["ext"])
    if disk is None or not disk.exists():
        raise HTTPException(status_code=404, detail="附件的文件已不在（可能已被清理）")
    # `mimetypes` 而不是自己列一张表：表会随着白名单变而腐烂，而这里要的只是"给个像样的
    # Content-Type"（认不出来 ⇒ 二进制流，照样下载得下来）。
    media = mimetypes.guess_type(row["filename"] or disk.name)[0] or "application/octet-stream"
    # 🔴 内联白名单**只有 PDF**（见 docstring 最后两段）。判 `media` 而不是判后缀：
    # 后缀是用户能随便起的，而浏览器按 `Content-Type` 决定渲不渲染。
    disposition = "inline" if (inline and media == "application/pdf") else "attachment"
    return Response(
        content=disk.read_bytes(),
        media_type=media,
        headers={"Content-Disposition":
                 _content_disposition(row["filename"], f"{attachment_id}.{row['ext']}",
                                      disposition)},
    )


async def _ensure_rendered(request: Request, conv_id: str, attachment_id: str):
    """把一份附件转成 PDF（命中缓存则直接返回）。共用给下面两条端点。

    返回 `(row, pdf_path)`；**任何不满足的形态都当"转不出来"处理**，由调用点决定
    怎么说（JSON 那条回 `ok:false`，字节那条直接 404/503 —— 它只在 prepare 之后被请求）。

    🔴 404 而不是 403，且**先判会话归属**（同下载那条：403 等于承认 id 存在）。
    """
    if not _store(request).owns(conv_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    st = _att_store(request, conv_id)
    row = st.find(attachment_id)
    if row is None:
        raise HTTPException(status_code=404, detail="附件不存在")
    # 🔴 与 prepare 那条**同一个白名单**：不挡的话，直接打 `…/render.pdf` 会让 soffice
    # 去转一份 pdf / 图片（白烧一次子进程），而 prepare 那边明明说了「这一类不支持」。
    if str(row.get("ext") or "").lower() not in office_render.RENDERABLE_EXTS:
        raise HTTPException(status_code=400, detail="这一类文件不在可渲染预览的范围内。")
    src = st.path_of(attachment_id, row["ext"])
    if src is None or not src.exists():
        raise HTTPException(status_code=404, detail="附件的文件已不在（可能已被清理）")
    out = st.render_pdf_path_of(attachment_id)
    if out is None:
        raise HTTPException(status_code=400, detail="附件的路径不合法")
    # 🔴 转换是**同步阻塞**的 CPU/子进程活：直接在 handler 里跑会把事件循环堵死
    # （整个进程的 SSE、问答全部停摆），实测过的同类坑见 `crawl/engine.py:2670`。
    try:
        await asyncio.to_thread(office_render.ensure_pdf, src, out)
    except office_render.RenderError as e:
        # 正常路径是 prepare 已经把它挡下了；直接打这条（iframe 被刷新/重放）也要
        # 给一个**能读的**结论，⛔ 不能 500。
        raise HTTPException(status_code=503, detail=e.message) from e
    return row, out


@router.get("/attachments/{conv_id}/{attachment_id}/render", dependencies=_GATE)
async def prepare_attachment_render(request: Request, conv_id: str, attachment_id: str):
    """把一份 `.pptx` **转成 PDF**（首次要等 1~3s，之后命中缓存）。

    🆕 2026-11-07 用户问「目前生成的 ppt 可以渲染之后预览吗」—— 之前它落在通用分支，
    看到的是 `_parse_pptx` 抠出来的文字（版式 / 位置 / 图片全丢）。

    🔴 **为什么拆成"先 prepare、再拿字节"两条**（同 `?inline=1` 那一档的形态）：
    `<iframe>` 自己没法知道服务端转失败还是转得慢 —— 转不出来时它只会显示浏览器
    阅读器自己的错误页（"文件已损坏"），而真相是"服务器没装转换引擎"。这一条先
    把结论**用 JSON 说清楚**，前端才分得出三种话：转好了 / 没装引擎 / 转不出来。

    🔴 **`ok:false` 走 200**（同 `.parsed.txt` 那条 `has_text=false` 的纪律）：
    "这份转不出预览"是**这份文件的一种正常结论**，⛔ 不是接口故障；用 5xx 会让
    前端那条通用 catch 说成"读取失败"，用户只会去重传一份好的。
    """
    conv = _store(request)
    if not conv.owns(conv_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    st = _att_store(request, conv_id)
    att = st.find(attachment_id)
    if att is None:
        raise HTTPException(status_code=404, detail="附件不存在")
    ext = str(att.get("ext") or "").lower()
    if ext not in office_render.RENDERABLE_EXTS:
        return {"ok": False, "reason": "unsupported",
                "message": "这一类文件不在可渲染预览的范围内。"}
    src = st.path_of(attachment_id, att["ext"])
    if src is None or not src.exists():
        raise HTTPException(status_code=404, detail="附件的文件已不在（可能已被清理）")
    out = st.render_pdf_path_of(attachment_id)
    if out is None:
        return {"ok": False, "reason": "failed", "message": "附件的路径不合法。"}
    try:
        await asyncio.to_thread(office_render.ensure_pdf, src, out)
    except office_render.RenderError as e:
        # ⚠️ 原话照搬给前端（三档文案由 `reason` 决定，`message` 是给用户看的兜底）。
        return {"ok": False, "reason": e.code, "message": e.message}
    except Exception as e:  # noqa: BLE001 —— 转换层任何异常都不该 500 掉整条预览
        logger.warning("📎 附件转 PDF 未预期失败（%s）: %s", attachment_id, e)
        return {"ok": False, "reason": "failed", "message": "转换时出现未预期的错误。"}
    return {"ok": True}


@router.get("/attachments/{conv_id}/{attachment_id}/render.pdf", dependencies=_GATE)
async def attachment_render_pdf(request: Request, conv_id: str, attachment_id: str):
    """转换产物（**只给 `<iframe>` 用**；先调 `/render` 再挂这条）。

    ⚠️ 走**同源 URL**、⛔ 不用 blob：blob 文档继承父页的 CSP（`frame-ancestors 'none'`
    + `object-src 'none'`）⇒ 阅读器自己拒绝被嵌。完整交代见 `download_attachment`
    的 docstring（那条是把这份 pdf 原样发出去的那条路）。
    """
    row, out = await _ensure_rendered(request, conv_id, attachment_id)
    return Response(
        content=out.read_bytes(),
        media_type="application/pdf",
        headers={"Content-Disposition":
                 _content_disposition(f"{attachment_id}.pdf", f"{attachment_id}.pdf",
                                      "inline")},
    )


@router.get("/attachments/{conv_id}/{attachment_id}/text", dependencies=_GATE)
async def attachment_text(request: Request, conv_id: str, attachment_id: str):
    """一份附件的**解析产物文字**（`{id}.parsed.txt`）—— 「文件」屏右栏的预览读它。

    🔴 **它与下载是两条读面**（同 `find()` 里那段"别把两件事合成一个返回码"）：
    下载回**原字节**（带 `Content-Disposition: attachment`），这里回**能排版的文字**。
    对导出物来说这份文字就是**模型写的那段原文**（无损 —— `tools.py::_file_export`
    存进 `store(text=…)` 的就是 `content`），对上传件是解析出来的文本（有损）。
    ⇒ ⛔ 别想着"预览就解析一遍原字节"：那正是导出物**故意**不做的有损那一步。

    🔴 `has_text=false` 是**正常状态**、回 200，⛔ **不是 404**：图片 / 扫描件 /
    解析失败本来就没有这份旁挂（`store()` 只在 `text` 非空时写它）。回成 404，
    界面就只能把"这一份没有文字"显示成"文件没了" —— 用户会去重传一遍。

    🔴 而"旁挂不在"与"读盘失败"**必须分开**：后者回 500（同 `detach`/`remount` 那条
    "读不出来就说读不出来"的口径），⛔ 别让它也落进 `has_text=false` 那一支 ——
    合成一支的表现是"服务端抖了一下，界面说这份文件是空的"。

    ⚠️ 404 而不是 403，且**先判会话归属、再判附件**（照 `download_attachment`）。

    ⚠️ 超长如实回 `truncated` + 总字数（`PREVIEW_MAX_CHARS`），⛔ 不静默截断。
    """
    if not _store(request).owns(conv_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    st = _att_store(request, conv_id)
    row = st.find(attachment_id)
    if row is None:
        raise HTTPException(status_code=404, detail="附件不存在")
    path = st.text_path_of(attachment_id)
    if path is None or not path.exists():
        return {"attachment_id": attachment_id, "has_text": False,
                "text": "", "chars": 0, "truncated": False}
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        # 🔴 与"本来就没有"分开（见 docstring 第三条）。
        logger.warning("📎 解析产物读取失败（附件=%s）: %s", attachment_id, e)
        raise HTTPException(status_code=500, detail="读不出这份文件的内容（解析产物读取失败）")
    chars = len(text)
    return {"attachment_id": attachment_id, "has_text": True,
            "text": text[:PREVIEW_MAX_CHARS], "chars": chars,
            "truncated": chars > PREVIEW_MAX_CHARS}


@router.put("/attachments/{conv_id}/{attachment_id}/content", dependencies=_GATE)
async def replace_attachment_content(request: Request, conv_id: str,
                                     attachment_id: str):
    """**页内就地改写**一份 `.md` / `.txt` 的原文件（「文件」屏右栏的编辑器）。

    ## 🔴 只有这两类能改，而且这不是"先做一部分"

    判据是**解析产物就是原文**（见 `attachments.REWRITABLE_EXTS`）。别的类型走这条路
    会静默毁文件：`csv` 的解析产物**只取前 51 行**，docx/xlsx/pdf 的解析产物是
    有损提取 ⇒ 用户改完保存，下载回来的是一份"文字对得上、版式全没了"的新文件，
    而界面上写着"已保存"。所以这里**按后缀拒**（400），⛔ 不是"先允许再提示"。

    ## 🔴 改完必须让模型也看到新内容

    重算 `.parsed.txt` 由 `replace_text()` 负责（附件是**每轮重新注入**的）。
    ⛔ 别在这里再写一份 —— 两个写入点迟早只改一个，而表现是"界面新、模型旧"。

    ## 入参

    `{"text": "…", "base_updated_at": "2026-11-07T15:20:31.123456"}`

    🔴 `base_updated_at` **必填**（⛔ 不给"不传就不校验"的分支）：覆盖是不可逆的，
    两个标签页同时改同一份时，后写的那一次必须被挡住并告诉用户，⛔ 不能静默覆盖。
    值取**进入编辑态那一刻**行上的 `updated_at`（列表 / 详情接口都已下发）。

    ## 状态码

    - `404` 会话 / 附件不在作用域里；
    - `400` 形状不对 · 内容是空的 · 超过 `PREVIEW_MAX_CHARS` · 后缀不可改写；
    - `409` 这份在别处被改过（`base_updated_at` 对不上）；
    - `500` 写回失败（`replace_text` 已把磁盘回滚到改之前）。
    """
    if not _store(request).owns(conv_id):
        raise HTTPException(status_code=404, detail="会话不存在")

    try:
        body = await request.json()
    except Exception:  # noqa: BLE001 —— 没有请求体 / 不是 JSON
        body = None
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    text = body.get("text")
    if not isinstance(text, str):
        raise HTTPException(status_code=400, detail="text 必须是字符串")
    base = body.get("base_updated_at")
    if not isinstance(base, str) or not base.strip():
        raise HTTPException(status_code=400, detail="缺少 base_updated_at")

    if not text.strip():
        # ⚠️ 与 `replace_text` 里那道**都在**：这里是为了给一句能懂的话
        # （"清空这份文件"有明确的入口：逐份删除），那里是"谁也绕不过"。
        raise HTTPException(status_code=400,
                            detail="内容不能为空；要删掉这份文件请用下面的「删除」")
    if len(text) > PREVIEW_MAX_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"内容超过 {PREVIEW_MAX_CHARS} 字符，页内编辑不支持这么长的文件")

    st = _att_store(request, conv_id)
    row = st.find(attachment_id)
    if row is None:
        raise HTTPException(status_code=404, detail="附件不存在")
    ext = str(row.get("ext") or "")
    if ext not in REWRITABLE_EXTS:
        raise HTTPException(
            status_code=400,
            detail="这一类文件不支持页内改写（只有 .md / .txt 的解析产物就是原文）")
    if int(row.get("text_chars") or 0) > PREVIEW_MAX_CHARS:
        # 进入编辑态时前端就拦了；这里是"谁也绕不过"的那一道。
        raise HTTPException(
            status_code=400,
            detail="这份文件太长，预览与编辑都只覆盖前 20 万字符 ⇒ 不允许保存")

    cur = row.get("updated_at")
    cur_iso = cur.isoformat() if hasattr(cur, "isoformat") else str(cur or "")
    if base.strip() != cur_iso:
        raise HTTPException(
            status_code=409,
            detail="这份文件在别处被改过了，请刷新后重试（未保存你的修改）")

    data = text.encode("utf-8")
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"超过 {MAX_FILE_BYTES // (1024 * 1024)}MB 限制")

    code, out = st.replace_text(attachment_id, data)
    if code == "missing":
        raise HTTPException(status_code=404, detail="附件不存在")
    if code == "not_text":
        raise HTTPException(status_code=400,
                            detail="这一类文件不支持页内改写")
    if code != "ok" or out is None:
        raise HTTPException(status_code=500, detail="保存失败：没能写回这份文件")
    return {"conversation_id": conv_id, "attachment": out}


@router.put("/attachments/{conv_id}/{attachment_id}/cell", dependencies=_GATE)
async def replace_attachment_cell(request: Request, conv_id: str,
                                 attachment_id: str):
    """**页内就地改写**一份 `.xlsx` 里的**一个格子**（「文件」屏右栏的表格）。

    ## 🔴 为什么是"改一格"而不是"整份提交"

    前端拿到的是 SheetJS 解析出来的**有损视图**：它认得出值和公式，但样式、
    图表锚点、切片器它不建模。把整份视图写回去 = 把这些全丢掉，而界面上写着
    "已保存"。⇒ 前端只回传**真正被改过的那一格**（`{sheet, cell, value}`），
    后端只补丁 `sheetN.xml` 里那一个 `<c>`，其余字节原样照抄
    （`utils/xlsx_patch.patch_cell`）。

    ## 🔴 改完必须让模型也看到新值

    重算 `.parsed.txt` 由 `replace_cell()` 负责（附件是**每轮重新注入**的）。
    ⛔ 别在这里再写一份 —— 两个写入点迟早只改一个，表现是"界面新、模型旧"。

    ## 入参

    `{"sheet": "Sheet1", "cell": "B12", "value": "新的", "base_updated_at": "…"}`

    - `value` 是**字符串**，空串 = 清空这一格（⛔ 别传 `null`，那和"没传"分不开）；
    - 🔴 `base_updated_at` **必填**，理由同 `PUT …/content`：覆盖不可逆，
      两个标签页同时改时必须挡住后写的那一次。

    ## 状态码

    - `404` 会话 / 附件不在作用域里；
    - `400` 形状不对 · 后缀不是 `.xlsx` · 工作表名或坐标对不上 · 单格超过
      `MAX_CELL_CHARS` · 文件不是标准工作簿；
    - `409` 这份在别处被改过（`base_updated_at` 对不上）；
    - `500` 写回失败（`replace_cell` 已把磁盘回滚到改之前）。
    """
    if not _store(request).owns(conv_id):
        raise HTTPException(status_code=404, detail="会话不存在")

    try:
        body = await request.json()
    except Exception:  # noqa: BLE001 —— 没有请求体 / 不是 JSON
        body = None
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    sheet = body.get("sheet")
    cell = body.get("cell")
    value = body.get("value")
    base = body.get("base_updated_at")
    if not isinstance(sheet, str) or not sheet.strip():
        raise HTTPException(status_code=400, detail="缺少 sheet（工作表名）")
    if not isinstance(cell, str) or not cell.strip():
        raise HTTPException(status_code=400, detail="缺少 cell（单元格坐标，如 B12）")
    if not isinstance(value, str):
        # ⚠️ `null` 在这里**不是**"清空"：清空是空串。两者混在一起的话，
        # 前端少传一个字段就会把用户的格子清掉，且不会有任何报错。
        raise HTTPException(status_code=400, detail="value 必须是字符串（清空请传空串）")
    if not isinstance(base, str) or not base.strip():
        raise HTTPException(status_code=400, detail="缺少 base_updated_at")
    if len(value) > MAX_CELL_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"这一格超过 {MAX_CELL_CHARS} 字符（Excel 单格上限）")

    st = _att_store(request, conv_id)
    row = st.find(attachment_id)
    if row is None:
        raise HTTPException(status_code=404, detail="附件不存在")
    ext = str(row.get("ext") or "")
    if ext not in CELL_EXTS:
        raise HTTPException(
            status_code=400, detail="这一类文件不支持按格子改（目前只有 .xlsx）")

    cur = row.get("updated_at")
    cur_iso = cur.isoformat() if hasattr(cur, "isoformat") else str(cur or "")
    if base.strip() != cur_iso:
        raise HTTPException(
            status_code=409,
            detail="这份文件在别处被改过了，请刷新后重试（未保存你的修改）")

    code, out = st.replace_cell(attachment_id, sheet, cell, value)
    if code == "missing":
        raise HTTPException(status_code=404, detail="附件不存在")
    if code == "not_cell":
        raise HTTPException(status_code=400,
                            detail="这一类文件不支持按格子改（目前只有 .xlsx）")
    if code == "bad_ref":
        # ⚠️ **别把异常原文透出去**：`patch_cell` 的话是给日志看的，混着 part 路径。
        # 这里只给用户能动手的那一种（工作表名 / 坐标）。
        raise HTTPException(
            status_code=400,
            detail="这张工作表或这个单元格找不到 —— 请确认表名与坐标（如 B12）")
    if code != "ok" or out is None:
        raise HTTPException(status_code=500, detail="保存失败：没能写回这份文件")
    return {"conversation_id": conv_id, "attachment": out}


def _share_view(rec: dict | None) -> dict | None:
    """分享记录 → 文件屏用的形状（**多一个 `url`**，公开面那份见 `public_dict`）。

    ⚠️ `url` 是相对路径：部署在子路径 / 反代后面时，前端自己拼 origin；
    服务端写死绝对地址会把 `http://127.0.0.1:8000` 印给外部收件人。
    """
    if not rec:
        return None
    return {
        "id": rec["id"],
        "url": f"/fs/{rec['id']}",
        "filename": rec["filename"],
        "expires_at": rec["expires_at"],
        "created_at": rec["created_at"],
    }


@router.get("/attachments/{conv_id}/{attachment_id}/share", dependencies=_GATE)
async def get_attachment_share(request: Request, conv_id: str, attachment_id: str):
    """这份文件**当前有效**的分享链接（没有 / 已过期 ⇒ `share: null`）。

    与创建/撤销同一条作用域：先 `owns()` 判会话、再 `find()` 判附件 —— 别人的会话
    一律 404（⛔ 403：403 等于承认 id 存在）。
    """
    if not _store(request).owns(conv_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    if _att_store(request, conv_id).find(attachment_id) is None:
        raise HTTPException(status_code=404, detail="附件不存在")
    from ..utils import file_share_store

    rec = file_share_store.active_for(get_tenant(request), conv_id, attachment_id)
    return {"share": _share_view(rec)}


@router.post("/attachments/{conv_id}/{attachment_id}/share", dependencies=_GATE)
async def create_attachment_share(request: Request, conv_id: str, attachment_id: str,
                                  req: dict):
    """给一份文件建**匿名只读链接**。`expire_hours=0` ⇒ 永久（服务端上限一年）。

    🔴 **链接就是凭证**（sid = 128bit hex）：拿到链接的人不需要账号、不需要属于本空间，
    能预览 + 下载这一份文件。分享页只回这一份，不列目录、不回别的文件。
    🔴 撤销只认**建链接的人**（`owner`）；管理员级撤销走后台那条另算。
    """
    if not _store(request).owns(conv_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    row = _att_store(request, conv_id).find(attachment_id)
    if row is None:
        raise HTTPException(status_code=404, detail="附件不存在")
    try:
        hours = int(req.get("expire_hours", 24))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="分享时长必须是整数小时")
    if hours < 0 or hours > 24 * 366:
        raise HTTPException(status_code=400, detail="分享时长超出范围（0=永久，最长 366 天）")

    from ..utils import file_share_store
    from ..utils.audit_log import audit

    rec = file_share_store.create(
        get_tenant(request), _current_user(request), conv_id, attachment_id,
        row.get("filename", "") or "", row.get("ext", "") or "",
        int(row.get("size_bytes") or 0), expire_hours=hours,
    )
    audit(_current_user(request), "分享管理",
          f"分享文件: id={rec['id']}, {row.get('filename', '')[:60]}, "
          f"expire_hours={hours}",
          request.client.host if request.client else "")
    return {"share": _share_view(rec)}


@router.delete("/attachments/{conv_id}/{attachment_id}/share", dependencies=_GATE)
async def revoke_attachment_share(request: Request, conv_id: str, attachment_id: str):
    """作废这份文件的分享链接（**撤销后链接立刻 404**）。

    ⚠️ 只删当前用户建的（`owner` 过滤）。别人建的链接不归你管 —— 但文件屏只列
    自己的文件，所以正常路径只有自己的那一条。
    """
    if not _store(request).owns(conv_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    if _att_store(request, conv_id).find(attachment_id) is None:
        raise HTTPException(status_code=404, detail="附件不存在")
    from ..utils import file_share_store
    from ..utils.audit_log import audit

    n = file_share_store.revoke(get_tenant(request), conv_id, attachment_id,
                                owner=_current_user(request))
    if n:
        audit(_current_user(request), "分享管理",
              f"撤销文件分享: attachment={attachment_id}, n={n}",
              request.client.host if request.client else "")
    return {"revoked": n}


@router.delete("/attachments/{conv_id}/{attachment_id}", dependencies=_GATE)
async def delete_attachment(request: Request, conv_id: str, attachment_id: str):
    """删**一份**附件（行 + 文件）。

    🔴 **刻意不进审计**（与上面删会话、清记忆那两条**方向相反**，理由不是"不重要"）：
    知识库删文档那条**也没有**审计（`routes_kb.py` 全文零 `audit`）—— 本仓对
    **文件级**的增删就是这个口径：附件是"用户刚传的东西"，一次问答可能挂十份、
    传了又删是常态。每份都记一遍只会把审计表淹掉，而**它淹掉的正是"删会话"
    那类真正需要事后回看的事件**。

    ⚠️ 删除是**幂等**的：不在这条会话里、或已经删过 ⇒ 404（与 `load`/`find` 同一套
    作用域校验，⛔ 不另写一份）。
    """
    if not _store(request).owns(conv_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    if not _att_store(request, conv_id).delete(attachment_id):
        raise HTTPException(status_code=404, detail="附件不存在")
    return {"deleted": True, "conversation_id": conv_id, "attachment_id": attachment_id}


@router.delete("/attachments/{conv_id}", dependencies=_GATE)
async def clear_attachments(request: Request, conv_id: str):
    """**真删掉这次对话挂着的全部附件**（行 + 目录 + 向量），返回删掉的行数。

    ## 🔴🔴 界面⛔ 不要再把这条接到"看起来像清理列表"的按钮上

    这就是用户 2026-10-07 报的那件事的**工具本身**：附件条上那颗「清空」原来调它，
    而用户在那一排 chip 上读到的是"把这些收起来"，⛔ 不是"永久删除" ——
    于是点一下，行、字节、解析产物**全没了**，且**不可恢复**（无回收站、备份默认关）。

    ⇒ 那颗按钮**已改走 `POST /attachments/{conv_id}/detach`**（卸下：什么都不删）。
    这条端点**留着**，只给 API 调用方 / 运维用：它确实表达了一个合法意图
    （"这条对话的文件我确定不要了"），而 `delete_all()` 也不是别处会调的代码。
    ⚠️ **谁要给它做界面，必须配二次确认**（照「文件」屏逐份删除那条的做法），
    并且文案要写"**删除**"、⛔ 不能写"清空/收起/移除" —— 用户对后三个词的理解
    就是本事件的原因。

    背景（当初为什么加它）：附件条**不设上限**，而导出工具每跑一次就落**一份新行**
    （`store()` 每次 `uuid4()`，⛔ 不去重）⇒ 一条常聊的对话里文件会一直涨。
    此前唯一的删除入口是 `DELETE …/{id}`，**一次一份** —— 三十份就是三十次点击。

    ⚠️ 作用域是**会话级**（同上面那条单删）：`owns()` 判会话归属，行由
    `_att_query` 按 `(tenant, username, conversation_id)` 圈住。
    ⛔ 别在这里加"传空 conv 就清全部"那种开关 —— 那会顺手把**别的对话**的文件也删了
    （同 `list_attachments` 那条 docstring 点名的「两个量被悄悄合并」）。

    ⚠️ **刻意不进审计**：与单删同源（理由在 `delete_attachment` 的 docstring 里）——
    这是**文件级**的增删，不是"删会话"那种要事后回看的事件。

    🔴 **`500` 而不是"假装清空了 0 份"**：`delete_all()` 用 `None` 区分"没删成"与
    "本来就没有"。把前者也回成 `{"deleted": 0}` 的话，界面会说「已清空 0 份」——
    而用户看到的是一份**看起来成功、刷新后文件全回来**的假话。
    """
    if not _store(request).owns(conv_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    n = _att_store(request, conv_id).delete_all()
    if n is None:
        raise HTTPException(status_code=500, detail="清空失败：这些记录没能删掉")
    return {"deleted": n, "conversation_id": conv_id}


# ═══════════════════════════════════════════════════════════
#  长期记忆（用户 2026-10-05 拍板方案 B：**只做「清空」，不做列表**）
# ═══════════════════════════════════════════════════════════

@router.delete("/memories", dependencies=_GATE)
async def clear_my_memories(request: Request):
    """**清空我的记忆** —— 把当前用户**全部**长期记忆的来源摘光，列表空掉的条目真删。

    🔴 **作用域就是调用者自己**：`(tenant, username)` 从请求身份取死，
    请求里塞什么参数都不读 —— 「清空**我的**」不是一个可以指定对象的动作。
    空 `username` 会被 `AgentMemoryStore` 判成**共享桶**并 fail-closed（一条都不删），
    ⛔ 别在这里"兜底"成某个默认用户。

    🔴 **为什么只有「清空」没有列表/逐条删**（设计稿 §8.1，用户拍的方案 B）：
    决策理由是**知情差** —— 源轮次 30 天 TTL、而记忆**不进 TTL**，
    「记录过一阵就没了」这个预期被长期记忆打破，用户却完全看不到。
    「清空」解决的是**知道 + 能删**；完整列表（方案 C）v1 没必要。

    🔴 **要进审计**，依据与上面那条删会话**同源**（一致性）：这是用户主动删除
    **长期留存**的数据，且**不可恢复**。⚠️ **只记条数、⛔ 不记任何正文**
    —— 记忆正文是从用户问句里提炼出来的业务口径，审计的可见范围比内容宽
    （同 `delete_conversation` 不记 `title` 的理由）。

    ⚠️ **返回的是真删掉的条数**（`deleted`），前端据此说「已清空 N 条」而不是
    一律说「已清空」—— 一条都没有时说「已清空」是句**没有信息量的假话**。
    """
    from ..utils.audit_log import audit

    detached, deleted = _memory_store(request).detach_sources(None)
    audit(_current_user(request), "清空智能调度长期记忆",
          f"空间={get_tenant(request)} 摘掉来源={detached} 删除条目={deleted}",
          request.client.host if request.client else "")
    return {"deleted": deleted, "detached": detached}


def _memory_store(request: Request):
    """本请求作用域内的记忆 store（租户 + 用户在这里定死）。

    ⚠️ 与 `_store`（会话）/`_task_store`（任务）刻意不合并 —— 三者作用域同形但
    生命周期不同：记忆**比会话活得久**（会话删了它还在，见 §8.3）。
    """
    from ..agent.memory_store import AgentMemoryStore

    return AgentMemoryStore(get_tenant(request), _current_user(request))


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


def _with_await_progress(row: dict) -> dict:
    """给「在等采集」的任务行附上那条 run 的**实时**进度（2026-09-28）。

    🔴 **读时现算、不入库**，与 `replayable`（`:1109` 那段）同一纪律：这一位只决定卡片上
    那条进度条，`agent_tasks` 没有对应的列，为它加一列 + 一次迁移不值得；更要紧的是它是
    **本进程**的实况（`crawl/runner._run_state`），落库只会造出一个会过期的假事实。

    ⚠️ **只有「在等采集」这一档会拿到这个键** —— 其余行是**没有这个键**（不是 `None`），
    前端据此区分「这张卡压根不该画进度条」。

    🔴 三个落点分得很开，前端三档文案，⛔ 别合并：
      · **没有这个键** —— 不是等待期 / 不在等采集 / 拿不到实况；
      · `{"total": 0, "started": 0}` —— run 确实在跑，但**还没进详情阶段**（枚举/准备）：
        如实说「还没有分母」⇒ 不定条。⛔ 别算成 0/0 = 100%，也别算成 0%；
      · `total > 0` —— 真百分比。

    ⛔ 拿不到实况时（采集已收尾 / 这条 run 由**另一个副本**执行 ⇒ `get_run_progress` 回
    `None`）**什么都不加**：宁可退回不定条，也不要凭空造一个 0%（那会在界面上写出一句
    「刚开始抓」的假话，而事实是「本地根本不知道」）。
    """
    if str(row.get("status") or "") != STATUS_WAITING_EVENT:
        return row
    if str(row.get("await_kind") or "") != AWAIT_KIND_CRAWL_RUN:
        return row
    ref = str(row.get("await_ref") or "")
    # `await_ref` 是 crawl run_id 的十进制串。存量行/被写坏的行认不出来就什么都不加 ——
    # fail-quiet：进度条不是这张卡的必需内容，为它抛 500 才是真的伤。
    if not ref.isdigit():
        return row
    p = get_run_progress(int(ref))
    if not p:
        return row
    total = int(p.get("detail_total") or 0)
    row["await_progress"] = {"total": total,
                             "started": int(p.get("detail_started") or 0) if total > 0 else 0}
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
    rows = [_with_await_progress(r) for r in _task_store(request).active()]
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

    ## 🆕 `replayable`：卡片文案分两档（`agent-crawl-run-tool-design.md` §11.3）

    🔴 **逐条现算，不入库**。`AgentTaskDecision` **没有**可用的剩余列
    （`models/agent.py:342-353`）⇒ 想把它落成事实就得**加一列 + 一次迁移**，
    而这一位**只**决定卡片上那句话，不值得。⚠️ 也**绝不**塞进 `args`：
    那一列是**模型的提议**、前端按不可信文本渲染（见上一段），
    往里面混一个服务端事实是在信任边界上开口子。
    ⇒ 读的时候用 `tool_replayable` 反查（内置走 `TOOL_REGISTRY`，外部走能力包配置），
    **认不出来一律 `False`** = 说更重的那一档。

    ⚠️ 因此它与**创建待决行那一刻**的真相可能有偏差（包在等待期间被删/改名）
    —— 方向是 fail-closed（说"不可撤销"），⛔ 别为了消除这个偏差去加列。
    """
    row = _require_task(request, task_id)
    store = _task_store(request)
    decisions = store.pending_decisions(task_id)
    # 🆕 2026-11-06：本轮这个工具**已经批准过几次**。审批卡据此说清
    # 「这次会再生成一份（之前的不覆盖）」—— 与 `replayable` 同属读时现算的派生位，
    # ⛔ 不入库、⛔ 不混进 `args`（那是模型的提议，见上面那段）。
    approved = store.approved_tool_counts(task_id)
    row["pending_decisions"] = [
        {**{k: v for k, v in d.items() if k != "grant_id"},
         "replayable": tool_replayable(str(d.get("tool") or "")),
         "prior_approved": approved.get(str(d.get("tool") or ""), 0)}
        for d in decisions
    ]
    # 🆕 等待期的实时采集进度（见 `_with_await_progress`）。与 `replayable` 同属
    # 「读时现算的派生位」，故摆在同一个收尾位置。
    return _with_await_progress(row)


@router.get("/tasks/{task_id}/trace", dependencies=_GATE)
async def get_task_trace(task_id: str, request: Request):
    """按**任务**维度回放轨迹 —— 两段**互补**的数据，分别标注。

    ```
    {"task_id": "…",
     "turns": [ {seq, question, answer, trace, rounds, unfinished, iters,
                 elapsed_ms, created_at}, … ],       # 按时间正序
     "interrupted_snapshot": null | {steps, iters, created_at}}
    ```

    ## 🔴 为什么是两段、而不是拼成一条「完整轨迹」

    两处落库各有一段**互补**的覆盖（`docs/archive/agent-task-trace-replay-design.md` §0.4）：

    - `agent_turns.trace` = **成功返回的工具调用**，按轮记 —— 但 `runner.py` 的
      `if not signal.hit` 让**被中断的那一轮不落轮次**（设计稿 §4-1 已登记）
      ⇒ 已终止 / 触顶 / 模型失败的任务，`turns` 可能是空的。
    - `agent_task_checkpoints.payload.steps` = **中断那一刻**的步级状态（含未完成的调用）
      —— 但它**只有最新一份**（唯一索引 + 覆盖写），且**中断任务才有**。

    ⇒ 合成一个数组的代价是前端会把它画成一条时间线，而一个「暂停过 → 恢复 → 跑完」的
    任务，库里那行快照是**恢复前的旧 payload** ⇒ 那段旧状态会被画在**新轮次之后**。
    所以键名刻意长（`interrupted_snapshot`，⛔ 不叫 `snapshot` / `steps`），
    前端也必须**另起一段**渲染。

    ## 另两条不显然的

    - **作用域**：`_require_task` 先钉任务归属（404 口径与既有端点逐字一致），
      而 `turns_by_task` 内部**再**按 `JOIN agent_conversations + username` 收一次
      —— 两道判据不保证同源，且代价只是一次 JOIN。
    - **⛔ 不回 `messages` / `ctx` / `tool_names`**（快照里最重的三块，且是恢复用的内部形状）：
      窄投影在 `AgentTaskStore.checkpoint_for_trace`，那里也解释了为什么不复用
      `load_checkpoint`。
    - **不分页**：一个任务的轮次量级是个位数（一个会话里被 `if not signal.hit`
      挡过的那几轮），上限沿用 `MAX_RESTORE_TURNS`，⛔ 不新造一个数。
    """
    _require_task(request, task_id)
    return {
        "task_id": task_id,
        "turns": _store(request).turns_by_task(task_id),
        "interrupted_snapshot": _task_store(request).checkpoint_for_trace(task_id),
    }


def _audit_control(request: Request, action: str, detail: str) -> None:
    """任务控制动作的审计（P1-9）—— ⛔ 只记**已经生效**的动作。

    失败路径（404 / 409 / 503）不记：那些请求什么都没改，记进去等于把审计日志
    变成"点过什么"的流水，而它要回答的是"发生过什么"。
    `audit()` 自身吞异常（写审计失败不该让控制动作失败），这里不重复兜。
    """
    from ..utils.audit_log import audit
    audit(_current_user(request), action, f"空间={get_tenant(request)} {detail}",
          request.client.host if request.client else "")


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
    _audit_control(request,
                   "暂停智能调度任务" if kind == CONTROL_PAUSE else "终止智能调度任务",
                   f"任务={task_id} 结果={outcome}")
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

    ⚠️ 已经是 `paused` / `waiting_human` / `waiting_event` 的任务会被**当场**改成
    `failed`（那三个状态下没有执行体在读信号列，写信号等于一条永远没人消费的请求：
    用户看到「点了终止，状态还是暂停」/「点了终止，还在等采集」）。
    """
    return await _request_control(request, task_id, CONTROL_STOP)


@router.post("/tasks/{task_id}/viewed", dependencies=_GATE)
async def mark_viewed(task_id: str, request: Request):
    """「有人正看着这条任务」的心跳（对话屏在任务非终态期间每 15s 打一次）。

    🔴 **这个端点存在的唯一理由**：服务端从 SSE 那侧**永远查不到**「连接还在不在」
    —— uvicorn 的 `send()` 遇到断连是**静默丢弃**、断连也**不取消**任务，所以生成器
    继续往虚空里 `emit` 而毫不知情。⇒ 「用户在场」必须由**客户端主动落库**。
    它是终局通知判据（`alerts/task_notice.py::_stale`）的**唯一**输入，
    没有它，判据恒为「不在场」⇒ **每个任务完成都会推一条**。

    ## 🔴 为什么是 POST，而不是让 `GET /tasks/{id}` 顺手写

    本仓有前科并已定成纪律：`GET /progress` 曾因写副作用出过 bug、被改成纯只读
    （见 `agent-crawl-run-design.md` 附近那条）。同一个 GET 会被轮询、被预取、
    被缓存层重放 —— 让读顺手写时间戳，等于**用一个不可控的频率伪造在场事实**，
    而这一列的整个价值就在于它反映的是「真人还在看」。

    ## 作用域：先 `_require_task` 再写

    `touch_viewed` 只按 `tenant_id` 收窄（照 `touch_heartbeat`，见它的 docstring）。
    所以**这一步的作用域校验不能省** —— 少了它，一个已登录用户能拿着别人的
    `task_id` 把那条任务的在场时间戳刷成「刚刚有人看」，
    而被刷的任务**恰恰会因此收不到通知**（判据被外部输入操纵）。

    ⚠️ 任务不存在 ⇒ 404（与其余任务端点同一条教义，⛔ 不要为了"心跳失败无所谓"
    就吞掉它：前端要靠这个 404 把本地那条已经不存在的任务清掉）。

    ⚠️ 写失败**仍然回 200**：这一列丢一次只会让通知更容易被推出去
    （fail-open 方向），不值得让前端为一个纯旁路动作显示错误。
    """
    _require_task(request, task_id)
    try:
        await asyncio.to_thread(_task_store(request).touch_viewed, task_id)
    except Exception as e:  # noqa: BLE001 —— 见 docstring：在场是旁路事实
        logger.warning(f"[agent] 写在场心跳失败（任务 {task_id}）：{e}")
    return {"status": "ok", "task_id": task_id}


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

    ## 🆕 `waiting_event` 上会得到一句**指名道姓**的 409

    那条任务等的是采集跑完（`runner.begin_resume` 的 CAS 谓词写死 `status='paused'`
    ⇒ 它必然 `'conflict'`）。**放行必须是做不到的**：采集还没跑完就继续，
    模型会拿到一个不存在的「采集结果」—— 比现状（诚实地没等）更坏，因为那是**编**。
    所以这里只是**把 409 说得像人话**，⛔ 不是给它开一条路；
    真要现在继续，走下面的 `/skip-wait`（结果如实记为「状态未知」）。
    """
    row = _require_task(request, task_id)
    if row.get("status") == STATUS_WAITING_EVENT:
        raise HTTPException(
            status_code=409,
            detail="任务正在等待采集完成，采集结束后会自动继续；"
                   "也可以点「跳过等待，继续」立刻接着跑（采集状态会记为未知）。")
    outcome = await runner.begin_resume(
        _resume_job(request, row), task_id, lambda _e: None, lock=distributed_lock)
    if outcome == "started":
        _audit_control(request, "恢复智能调度任务", f"任务={task_id}")
        return {"status": outcome, "task_id": task_id}
    raise HTTPException(status_code=409,
                        detail=_RESUME_DETAIL.get(outcome, "无法恢复该任务"))


@router.post("/tasks/{task_id}/skip-wait", status_code=202, dependencies=_GATE)
async def skip_wait(task_id: str, request: Request):
    """「跳过等待，继续」—— 把一条 `waiting_event` 的任务**立刻**放行。

    ## 🔴 走的是**同一条唤醒路径**，不是另造一条

    复用 `runner.begin_awaited`：**同一把 `claim_awaited` CAS、同一个恢复入口**，
    与收敛器扫到终局时走的那条**逐字相同**（`agent/awaiter.py::sweep_awaited` 里
    那个 `wake_fn` 就是它）。⇒ 「用户点的不等」与「事件真结束了」在状态机上
    是一件事，唯一的差别是注入给模型的那段正文（`outcome`）。
    ⛔ 另造一条放行路径 = 两套并发语义、两处要各自防重，而它们必然漂开。

    ⇒ 于是并发也免费正确：用户点「跳过等待，继续」的同一瞬间采集刚好跑完、收敛器也醒了它
    —— `claim_awaited` 只有一个赢家，输的那个什么都不做（前端拿到 409，
    而任务已经在跑了，刷新即可）。

    ## 🔴 注入的正文是**「状态未知」**，⛔ 不是「已完成」

    `reason="user_skip"` ⇒ `loop._note_awaited` 走 `unknown` 那档，措辞是
    「在你等待的时限内没有结束，它现在的状态未知（用户选择了不再等待）」，
    并且明确要求模型**既不假定它已完成、也不假定它没发生**
    （`interrupted_unknown` 那条既有纪律：不可知的事就说不可知）。

    ## ⛔ 两条明确不做

    1. **不取消那条 crawl run**：它该跑完就跑完，采到的数据落在采集侧，用户去
       「爬虫采集」照样看得见。取消它 = 因为用户不想等就把他的数据删了。
    2. **不替模型补一次采集状态查询**：那是替模型做主张（§4.2）。
       收敛器将来扫到那条 run 的终局也没关系 —— 那时任务已经不在
       `waiting_event`，`claim_awaited` 的谓词天然取不到。

    ## 状态码

    `'not_found'` → **404**（任务不在作用域内）；
    其余未起来的原因 → **409**（照 `_RESUME_DETAIL`：最可能是任务已经不处于
    `waiting_event` —— 它自己醒了、或用户刚点过终止）。
    """
    row = _require_task(request, task_id)
    # 这两项只为「告诉模型它在等的是哪条 run」，取自**行里**（⛔ 不许任何客户端输入）：
    # 与 `_resume_job` 用行里的 question 是同一条纪律 —— 这不是一次新提问。
    outcome_payload = {
        "kind": str(row.get("await_kind") or ""),
        "ref": str(row.get("await_ref") or ""),
        "outcome": "unknown",
        # 🔴 这个字面量与 `loop._note_awaited` 里那个 `reason == "user_skip"` 配对，
        # 两处**必须同时改**（改一处 = 通知正文悄悄变成「已超过等待时限」，
        # 而用户明明是自己点的按钮）。
        "reason": "user_skip",
        "detail": {},
    }
    try:
        outcome = await runner.begin_awaited(
            _resume_job(request, row), task_id, lambda _e: None,
            outcome=outcome_payload, lock=distributed_lock)
    # ⚠️ 这里**刻意不加 BLE001 的抑制注释**：ruff 对「handler 里 re-raise」的
    # `except Exception` 本就不报 BLE001（与上面 `_request_control` 同一形状），
    # 加了会变成一条 RUF100 未使用抑制。
    # ⛔ 也**别把这句原样写成那个抑制标记**：ruff 是在整行里认标记的，
    # 注释正文里出现它会被判成「无效抑制标记」而报警告（本行就是这么踩的）。
    except Exception as e:
        logger.warning(f"[agent] 「跳过等待，继续」接执行体异常（任务 {task_id}）：{e}")
        raise HTTPException(status_code=503, detail="继续失败，请稍后重试") from e
    if outcome == "started":
        _audit_control(request, "跳过等待继续智能调度任务",
                       f"任务={task_id}（采集状态记为未知）")
        return {"status": outcome, "task_id": task_id}
    raise HTTPException(status_code=409,
                        detail=_RESUME_DETAIL.get(outcome, "任务已不在等待中"))


@router.post("/tasks/{task_id}/await-stop", status_code=202, dependencies=_GATE)
async def await_stop(task_id: str, request: Request):
    """「终止采集」—— 把这张卡正在等的那条 crawl run 收手（2026-09-28 用户报障）。

    ## 为什么会有这个端点（上一批刻意没做，这版改了主意）

    「跳过等待，继续」与「终止」都**只动这条对话**：前者让它带着「状态未知」继续，后者直接
    结束它。两者都不碰采集 —— 于是界面上唯一的停采集入口在**采集屏**，而卡片上那句
    「要停它请到『爬虫采集』→ 任务历史…」长得让用户读不下去（用户原话：
    「挤压在一坨不够直观」）。上一批不做的理由是「`agent/` 够不着 crawl」（AST 闸门），
    **那条理由只对 `agent/` 成立**：闸门管的是 `src/octoever/agent/*.py`，而本文件
    （路由层）早就在 import crawl 了。所以真身只是**没接线**，不是接不上。

    ## 🔴 为什么只有「终止」、没有「暂停」

    采集侧的 `paused` **刻意不是终局**（`agent/awaiter.py::_CRAWL_TERMINAL` 逐字写着
    「爬虫的『任务暂停』可再继续 ⇒ 不是终局，由 deadline 兜底」）。⇒ 若在这张卡上给
    一个「暂停采集」，用户点完会看到采集停了、对话**还在「等待采集完成」**，一直耗到
    15 分钟超期（`agent_await_deadline_s`）。那比不给按钮更坏。
    `cancelled` 是终局 ⇒ 收手的同时对话立刻被唤醒，拿到的 outcome 是「已被终止」，
    模型据此如实往下说。**两件事在同一个动作里收口，这才是这张卡该给的键。**

    ## 用的是采集侧**同一套机制**，⛔ 不是另造一条

    `request_signal(run_id, "stop")` = 采集屏那个终止按钮调的函数（协作式收手 →
    页边界 `CrawlCancelled` → `_persist_partial` 保住已抓部分 → 终局 `cancelled`）。
    没有第二条路径，也就没有第二套并发语义。

    ## 状态码

    404 —— 任务不在作用域内 / 那条 run 不在本空间；
    409 —— 任务已不在等采集（自己醒了、或用户刚点过「跳过等待，继续」）/ 那条 run 不在本进程
    （多副本或崩溃残留行，文案逐字沿用采集侧那句）。
    """
    _require_role(request, "editor")
    row = _require_task(request, task_id)
    # ⚠️ 两个条件都要判：`await_kind` 可以不是 `crawl_run`（将来会有别的等待对象，
    # 那时「终止采集」就是个假按钮）。`await_ref` 同样只许取自**行里**。
    if (str(row.get("status") or "") != STATUS_WAITING_EVENT
            or str(row.get("await_kind") or "") != AWAIT_KIND_CRAWL_RUN):
        raise HTTPException(status_code=409, detail="任务当前不在等采集")
    ref = str(row.get("await_ref") or "")
    if not ref.isdigit():
        # 存量行 / 被写坏的行。**不猜**：猜错就是停掉别人一条无关的采集。
        raise HTTPException(status_code=409, detail="这条任务没记下它在等哪个采集任务")
    run_id = int(ref)

    run = _get_crawl_run(get_tenant(request), run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="那条采集任务不在本空间或已不存在")

    if not await request_signal(run_id, "stop"):
        # 逐字沿用采集侧 `_request_signal_or_409` 的两档判据：行是 running 但本进程
        # 没信号 = 由**其它实例**在跑（跨进程收手暂不支持）；否则就是它其实没在跑。
        if (run.get("status") or "") == "running":
            raise HTTPException(
                status_code=409,
                detail="该采集任务正由其它服务实例执行，当前实例无法终止"
                       "（多副本部署暂不支持跨进程收手）；请到任务所在实例操作，或等本轮跑完")
        raise HTTPException(status_code=409, detail="那条采集任务已不在运行中")

    logger.info(f"[agent] 用户终止了任务 {task_id} 正在等的采集 run_id={run_id}")
    _audit_control(request, "终止智能调度正在等待的采集",
                   f"任务={task_id} 采集={run_id}")
    # 返回 "stopping"（⛔ 不是 "stopped"）：与采集侧同口径 —— 信号已受理，引擎在
    # 下一个页边界才收手。任务卡的状态由外层轮询回读，⛔ 前端不许本地推断成已终止。
    return {"status": "stopping", "run_id": run_id, "task_id": task_id}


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
    _audit_control(request, "批准智能调度人工确认" if approve else "拒绝智能调度人工确认",
                   f"任务={task_id} 决定={decision_id} 接回执行体="
                   f"{'是' if started == 'started' else '否'}")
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
