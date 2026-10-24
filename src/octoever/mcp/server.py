"""MCP 服务端（③）—— 11 个只读工具 + 2 个写工具。

**这个模块里所有工具都只做一件事：把参数拼成一次回环 HTTP 调用。**
没有一条业务逻辑住在这里（见 `client.py` 顶部那段承重墙说明）。

## 🔴 为什么写工具只有两个（`octoever_extraction_run` 仍缺席）

P0b 原本是三个写工具。**实测（R5）后砍掉了一个**：`POST /extraction/tasks` 当时**完全没有幂等**
（[routes_extraction_task.py:101](../api/routes_extraction_task.py#L101) 每次调用都 `create_task()`
造新行），而提取那套 DB 乐观锁锁的是「同一个任务行的执行权」（`ET.id == task_id`），
**拦不住重复提交**。规范移除 SSE 续传之后，「客户端断线换新 request id 重发」是**规范假定会发生的事**
—— 直接上就是 N 倍 LLM token。

✅ **2026-09-26：R5 已修** —— 提交端点改为按**请求身份指纹**做幂等重放
（[`docs/archive/extraction-submit-idempotency-design.md`](../../../docs/archive/extraction-submit-idempotency-design.md)）。
⚠️ **但工具仍未发**：**修好阻塞项 ≠ 到了发的时候**，那个工具本身还要过 §6 那张表
（annotations / description / 确认口径 / 角色门）。
⇒ ⛔ **别把这一段读成"可以顺手补上第三个"**；本组仍是两个。

`octoever_crawl_run` 从没有这个问题：`launch_run` 本来就带同源并发守卫（409，是**拒绝**而非
"返回同一个 run"），`octoever_schema_reindex` 重复调只是白重建一次索引。
**这就是为什么写组从来只有两个。**

## 三条必须守住的纪律

1. 🔴 **绝不 import 业务内部**（`crawl` / `extraction` / `api.pipeline` / `llm` /
   `db` / `models`）。`tests/test_mcp_import_boundary.py` 用 AST 钉死了这一点 ——
   违反了 ① 的模块闸门与 ② 的密钥校验会**双双静默失效**，而那是最不报错的坏法。

2. 🔴 **不在 MCP 层写审计**。回环调用已经在**真端点**上审计过一次（带绑定用户名
   + 后来加上的 key 名），MCP 层再记一条「某工具被调用」没有任何新信息量，却要为
   它 import `utils.audit_log`、破坏第 1 条。工具名通过 `X-Octoever-Mcp-Tool`
   请求头流到内层端点，需要那一维时在 ② 的审计 `detail` 里加即可。

3. 🔴 **§6.6 变化传播**：`description` 是**发现面**，不是文档 ——
   * **会变的集合不许写成 `enum`**（`kb_id` / `datasource_id` / `source_id` /
     `prompt_template_id` / `qa_mode` 一律自由字符串）。写成枚举就等于把「今天的
     租户数据」冻进工具的输入契约，明天新建一个知识库模型就报参数非法。
   * **描述只讲能力形状，绝不含租户内容**（不许出现真实库名、表名、知识库名）。
   * 403 要描述成「当前空间未开通该模块」，好让模型**停止重试**。
"""

from __future__ import annotations

import json
import logging
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.context import Context
from mcp_types import ToolAnnotations

from . import errors
from .client import loopback, loopback_stream

logger = logging.getLogger(__name__)

#: 回环响应转成文本时的上限（字符）。模型上下文不是垃圾桶：一次 `/schema` 或
#: 一次 `/query` 都可能几万字，超限截断并**明说被截断**（静默截断会让模型以为
#: 数据就这么多，进而给出错误结论）。
_MAX_TEXT = 60_000

#: 11 个只读工具共用的注解。
#:
#: 🔴 `destructive_hint` **必须显式 False** —— 它在 MCP 规范里默认是 `true`
#: （语义是「只在 read_only_hint == false 时有意义」），省略它会让客户端给
#: 每一次无害查询弹一个确认框。`open_world_hint=False` 是 ③ 设计稿漏掉的一条
#: （E13）：这些工具读的是**本平台自己的数据**，不是开放互联网。
_READ_ONLY = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)

#: `octoever_crawl_run` 的注解 —— 🔴 **全工具集里唯一 `destructive_hint=True` 的那个**。
#:
#: 为什么它算「破坏性」而 `schema_reindex` 不算：它**真实打第三方站点**、并且
#: **不可撤销地烧掉当日抓取配额**（`crawl/quota` 的 used 只增不减）。这两条都
#: 没有撤销操作 —— 与「重建一个可以从数据源再算出来的索引」完全不是一回事。
#:
#: `idempotent_hint=False` —— 🔴 **这是一个刻意的更正**（E22），别改回 True。
#: 设计稿 §3.3/§7.3 说「爬虫的幂等性已经存在」，只对了一半：`launch_run` 的同源
#: 守卫（`runner.py:205-216` 的进程内快检 + `_RunLease` 租约）只在**那一轮真的还在跑**
#: 时把重发挡成 409，且是**拒绝**而不是「返回同一个 run」（`find_active_run` 的命中
#: 被当成崩溃残留**接管**，不是复用，`runner.py:222-229`）。
#: ⇒ 连发两次（第一次已跑完）**会真的起第二轮采集**，也就真的再烧一次配额。
#: 规范对 `idempotentHint` 的定义是「重复调用不会产生额外效果」，所以**不成立**。
#: 对客户端的实际影响很小（`destructive_hint=True` 已经让它每次先问用户），
#: 但注解写错会让「断线重发」被客户端当成安全操作 —— 而那正是 §7.3 要防的事。
#: `open_world_hint=True`：它确实与开放互联网交互 —— 与只读工具那批
#: 「读的是本平台自己的数据」相反（E13 那条的镜像）。
_WRITE_CRAWL = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=True,
    idempotent_hint=False,
    open_world_hint=True,
)

#: `octoever_schema_reindex` 的注解。
#:
#: `destructive_hint=False` 是**判断的结果**而不是偷懒：它重建的是向量索引
#: （从数据源重新算出来的派生数据），既不改业务数据也不删任何东西，重复调
#: 得到的终态一样。所以「非破坏 + 幂等 + 封闭世界」三条全部成立。
#: ⚠️ 不写 `destructive_hint=False` 会被规范当成 `true` ⇒ 每次重建都弹确认框。
_WRITE_INDEX = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)

#: 🔴 **只给 `octoever_crawl_run` 用**：Anthropic 专有扩展，让 Claude Code
#: **每次调用都强制弹确认框**，不给 agent 自主循环的可乘之机（设计稿 §6.2）。
#:
#: 为什么它不能靠标准注解表达：MCP 的 `ToolAnnotations` 四个位里**没有**「必须人工
#: 确认」这一维 —— `destructive_hint` 只说「会不会造成破坏」，客户端**可以**据此
#: 直接跳过确认，也可以只是弹个不同的框。而爬虫要的是**无条件的人类在场**。
#: 所以这条必须走 `_meta`（`MCPServer.tool(meta=...)`，线上序列化成 `_meta`）。
#:
#: ⚠️ 它是**厂商扩展**：需 Claude Code v2.1.199+，其他客户端会把它当未知键忽略。
#: 与 §6.2 的结论一致 —— **真正鉴权在服务端**（`require_permission` + 模块门控），
#: 这条只是给支持它的客户端加一道人工闸。
#:
#: 不挂给 `schema_reindex`：它非破坏且幂等，加上只会训练用户「闭眼点确认」。
_REQUIRES_CONFIRMATION: dict[str, Any] = {"anthropic/requiresUserInteraction": True}


def _text(resp, tool: str) -> str:
    """把回环响应转成给模型看的文本：2xx 给正文，其余给中文解释。"""
    if resp.status_code >= 400:
        return errors.map_status(resp.status_code, resp.text, tool)
    body = resp.text or ""
    if len(body) > _MAX_TEXT:
        return body[:_MAX_TEXT] + (
            f"\n\n[已截断：原始响应 {len(body)} 字符，仅显示前 {_MAX_TEXT} 字符。"
            f"请收窄查询范围后重试。]"
        )
    # 空 2xx 正文（204 之类）也要给句话，返回空串在客户端看着像工具坏了
    return body or "（接口返回空响应）"


def _dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)


#: SSE 阶段 → (进度值, 给模型/人看的中文)。顺序即 `_STAGE_TOTAL` 的分子。
#:
#: 🔴 **只转发阶段切换，不转发 `llm_delta` 与 `think`。** 这两者是逐 token /
#: 逐片段的，转发它们会把进度通知变成刷屏；而它们在 HTTP 层的作用（把连接焐热、
#: 让读超时不断重置）**不需要被转发**就已经生效了。
#: 「为什么要流式」与「转发什么」是两件事，别混为一谈 —— 前者是必需的，后者是
#: 为了让人看见进展。
#:
#: 这些键取自 `pipeline._emit()` 的真实取值。**没有的键不报错、只是不显示进度**：
#: pipeline 将来加一个阶段，这里不跟也不会把查询弄坏（只少一格进度条）。
_STAGE_PROGRESS: dict[str, tuple[int, str]] = {
    "schema":     (1, "解析数据表结构"),
    "fewshot":    (2, "检索相似问法示例"),
    "cache":      (3, "检查语义缓存"),
    "rag":        (4, "检索知识库"),
    "llm":        (4, "生成 SQL"),
    "validation": (5, "校验 SQL"),
    "execution":  (6, "执行查询"),
    "insight":    (7, "生成结果解读"),
    "confidence": (8, "评估置信度"),
}
_STAGE_TOTAL = 8


def build_mcp_server() -> MCPServer:
    """构建并返回配好 11 个只读工具 + 2 个写工具的 MCP 服务端。

    **只在 `main.py` 模块级调用一次** —— `streamable_http_app()` 必须在模块级
    就调过，`session_manager` 才会存在（详见 `main.py` 里的挂载段）。
    """
    mcp = MCPServer(
        name="octoever",
        title="OctoEver 数据平台",
        instructions=(
            "OctoEver 数据平台的外部集成接口。可用工具覆盖："
            "数据问答（NL2SQL / 知识库问答）、数据表结构与预览、知识库检索、"
            "爬虫采集与智能提取的任务状态查询。\n\n"
            "绝大多数工具是**只读**的；少数几个会改数据或产生外部副作用，"
            "它们的 description 以「【写操作】」开头，调用前请先向用户确认。\n\n"
            "建议先调用 octoever_describe_capabilities 了解当前空间开通了哪些模块 ——"
            "未开通的模块调用会返回 403 且重试无用。"
        ),
    )

    # ══ 数据问答（nl2sql 模块）══════════════════════════════════════════

    @mcp.tool(
        annotations=_READ_ONLY,
        description=(
            "用自然语言提问，平台会生成 SQL 并（可选）执行，返回结果集与解释。\n"
            "qa_mode='sql' 走数据问答管线（默认）；qa_mode='rag' 直接基于知识库回答，"
            "此时用 kb_id 指定知识库，留空则用空间默认知识库。\n"
            "execute 默认为 false —— 只生成并返回 SQL、不返回数据行；"
            "需要真正的答案时传 execute=true。\n"
            "⚠️ 该接口依赖当前空间的「数据问答」模块，未开通会返回 403。"
        ),
    )
    async def octoever_query(
        question: str,
        ctx: Context,
        qa_mode: str = "sql",
        execute: bool = False,
        kb_id: str = "",
        datasource_id: str = "",
        db_name: str = "",
        include_explanation: bool = True,
        include_insight: bool = False,
    ) -> str:
        """自然语言问数。"""
        payload: dict[str, Any] = {
            "question": question,
            "qa_mode": qa_mode,
            "execute": execute,
            "include_explanation": include_explanation,
            "include_insight": include_insight,
        }
        # 🔴 空串一律**整个字段不发**：这几个字段后端是 `str | None`，
        # 传空串会落到「指定了一个空 id」的路径上（找不到知识库 → 404），
        # 而不是「用默认」。
        if kb_id:
            payload["kb_id"] = kb_id
        if datasource_id:
            payload["datasource_id"] = datasource_id
        if db_name:
            payload["db_name"] = db_name

        async def _report(ev: dict) -> None:
            step = _STAGE_PROGRESS.get(ev.get("stage") or "")
            if step:
                # 调用方没带 progressToken 时这是**静默 no-op**（SDK 保证），
                # 所以无条件调，不需要先探测。
                await ctx.report_progress(progress=step[0], total=_STAGE_TOTAL,
                                          message=step[1])

        # 🔴 走 `/query/stream` 而不是 `/query`：非流式那条要整条流水线跑完才吐
        # 第一个字节，会把 httpx 的读超时直接顶穿（分钟级的流水线 vs 秒级的超时）。
        # 详见 `client.loopback_stream` 的说明。
        resp = await loopback_stream(ctx, "POST", "/api/v1/query/stream",
                                     json=payload, tool="octoever_query",
                                     on_event=_report)
        return _text(resp, "octoever_query")

    @mcp.tool(
        annotations=_READ_ONLY,
        description=(
            "列出当前空间可查询的数据表（含库名、列数、中文说明与关联关系）。"
            "用于在提问前确认有哪些表可用。"
        ),
    )
    async def octoever_schema_describe(ctx: Context) -> str:
        """全库表清单与结构概览。"""
        resp = await loopback(ctx, "GET", "/api/v1/schema",
                              tool="octoever_schema_describe")
        return _text(resp, "octoever_schema_describe")

    @mcp.tool(
        annotations=_READ_ONLY,
        description=(
            "查看单张表的字段明细（字段名、类型、注释）与样例行。"
            "table_name 用 octoever_schema_describe 返回的限定名（如 db.table）。"
        ),
    )
    async def octoever_schema_preview(table_name: str, ctx: Context) -> str:
        """单表结构与样例行。"""
        resp = await loopback(ctx, "GET", f"/api/v1/schema/preview/{table_name}",
                              tool="octoever_schema_preview")
        return _text(resp, "octoever_schema_preview")

    # ══ 知识库 ═════════════════════════════════════════════════════════

    @mcp.tool(
        annotations=_READ_ONLY,
        description=(
            "列出当前空间的知识库（含所属文件夹）。"
            "返回的 id 用于 octoever_kb_search 或 octoever_query 的 kb_id。"
        ),
    )
    async def octoever_kb_list(ctx: Context) -> str:
        """知识库列表。"""
        resp = await loopback(ctx, "GET", "/api/v1/kb/list", tool="octoever_kb_list")
        return _text(resp, "octoever_kb_list")

    @mcp.tool(
        annotations=_READ_ONLY,
        description=(
            "在指定知识库里检索，返回召回的文档片段与相似度。"
            "kb_id 取自 octoever_kb_list；top_k 控制召回条数。"
            "**只读检索，不会写入或修改知识库。**"
        ),
    )
    async def octoever_kb_search(
        kb_id: str,
        question: str,
        ctx: Context,
        top_k: int = 5,
        rerank: bool = True,
    ) -> str:
        """知识库检索。"""
        # 🔴 打的是**正式端点** `/{kb_id}/retrieve`，不是 `/{kb_id}/test-retrieve`。
        # 后者是「试检索」调试面板的端点（名字里带 test-），按 §6.5 它**不承诺语义
        # 稳定** —— 调试面板要改它的返回结构随时可以改。本工具是对外契约，不能建在
        # 一个没有承诺的端点上。两者当前同实现，是有意的「同实现、两承诺」。
        resp = await loopback(
            ctx, "POST", f"/api/v1/kb/{kb_id}/retrieve",
            json={"question": question, "top_k": top_k, "rerank": rerank},
            tool="octoever_kb_search",
        )
        return _text(resp, "octoever_kb_search")

    # ══ 爬虫采集（crawl 模块）══════════════════════════════════════════

    @mcp.tool(
        annotations=_READ_ONLY,
        description=(
            "列出当前空间的采集源（站点）。返回 id 用于查询采集任务与配额。"
            "⚠️ 依赖「爬虫采集」模块，未开通返回 403。"
        ),
    )
    async def octoever_sources_list(ctx: Context) -> str:
        """采集源列表。"""
        resp = await loopback(ctx, "GET", "/api/v1/crawl/sources",
                              tool="octoever_sources_list")
        return _text(resp, "octoever_sources_list")

    @mcp.tool(
        annotations=_READ_ONLY,
        description=(
            "查询一次采集运行（run）的状态与产出统计。"
            "run_id 取自采集任务列表；本工具**只查询状态，不会发起采集**。"
        ),
    )
    async def octoever_crawl_status(run_id: str, ctx: Context) -> str:
        """采集运行状态。"""
        resp = await loopback(ctx, "GET", f"/api/v1/crawl/tasks/{run_id}",
                              tool="octoever_crawl_status")
        return _text(resp, "octoever_crawl_status")

    @mcp.tool(
        annotations=_READ_ONLY,
        description=(
            "查询当前空间的采集配额用量（今日已用页数、上限、剩余）。"
            "配额用尽时新的采集会返回 429。"
        ),
    )
    async def octoever_crawl_quota(ctx: Context) -> str:
        """采集配额用量。"""
        resp = await loopback(ctx, "GET", "/api/v1/crawl/quota",
                              tool="octoever_crawl_quota")
        return _text(resp, "octoever_crawl_quota")

    # ══ 智能提取（extraction 模块）═════════════════════════════════════

    @mcp.tool(
        annotations=_READ_ONLY,
        description=(
            "列出当前空间的智能提取配置（抽取任务模板）。"
            "⚠️ 依赖「智能提取」模块，未开通返回 403。"
        ),
    )
    async def octoever_extraction_configs_list(ctx: Context) -> str:
        """提取配置列表。"""
        resp = await loopback(ctx, "GET", "/api/v1/extraction/configs",
                              tool="octoever_extraction_configs_list")
        return _text(resp, "octoever_extraction_configs_list")

    @mcp.tool(
        annotations=_READ_ONLY,
        description=(
            "查询一个智能提取任务的状态、进度与结果概要。"
            "task_id 取自提取任务列表；本工具**只查询，不会创建或启动任务**。"
        ),
    )
    async def octoever_extraction_status(task_id: str, ctx: Context) -> str:
        """提取任务状态。"""
        resp = await loopback(ctx, "GET", f"/api/v1/extraction/tasks/{task_id}",
                              tool="octoever_extraction_status")
        return _text(resp, "octoever_extraction_status")

    # ══ 写工具（P0b）═══════════════════════════════════════════════════
    # ⚠️ **写组只有两个**：`octoever_extraction_run` **仍缺席** —— R5（提取侧无幂等）已于
    # 2026-09-26 修好，但**修好阻塞项 ≠ 到了发的时候**，那个工具还要过 §6 那张表。
    # 理由见模块顶部那段。⛔ 别照设计稿 §6.1 的表把第三个补上。

    @mcp.tool(
        annotations=_WRITE_CRAWL,
        meta=_REQUIRES_CONFIRMATION,
        description=(
            "【写操作】立刻对指定采集源跑一轮采集，**后台执行、立即返回 run_id**，"
            "不等抓完。用 octoever_crawl_status(run_id) 查询进度与产出。\n"
            "source_id 取自 octoever_sources_list。fetch_limit 留空则沿用该采集源的"
            "自身配置（推荐留空）；仅在想临时覆盖单轮抓取条数时才传正数。\n"
            "⚠️ 会真实访问第三方站点并消耗当日采集配额，**配额不可撤销**。\n"
            "仅「已批准且启用」的采集源可跑；同一采集源已有任务在跑时返回 409，"
            "**此时不要重试**，改用 octoever_crawl_status 查看那次进度。\n"
            "⚠️ 需要 editor 及以上角色；模块未开通返回 403。"
        ),
    )
    async def octoever_crawl_run(
        source_id: str,
        ctx: Context,
        fetch_limit: int = 0,
    ) -> str:
        """立即触发一轮采集（后台跑，秒回 run_id）。"""
        params: dict[str, Any] = {}
        # 🔴 **0 是「未指定」而不是「抓 0 条」**：端点的 `fetch_limit: int | None = None`
        # 区分得了「没传」（→ 回退到**源级配置**）和「传了 0」（→ 直接回全局默认，
        # **跳过源级配置**）。所以这里宁可少发一个参数，也不要把 0 发出去 ——
        # 发出去就等于悄悄替用户忽略了他在源上设的单轮条数。
        # 这正是本仓记过档的 `x or 60` 吞 0 那一类坑的镜像写法。
        if fetch_limit > 0:
            params["fetch_limit"] = fetch_limit

        resp = await loopback(ctx, "POST", f"/api/v1/crawl/sources/{source_id}/run",
                              tool="octoever_crawl_run", params=params or None)
        return _text(resp, "octoever_crawl_run")

    @mcp.tool(
        annotations=_WRITE_INDEX,
        description=(
            "【写操作】重建数据表的 schema 向量索引（供问数时做表/列召回）。"
            "索引是**从数据源重新算出来的派生数据**：不改业务数据、不删任何东西，"
            "重复调用终态相同。\n"
            "新建数据源、或在数据库侧增删了表之后调一次，让新结构进入召回范围。\n"
            "参数全部留空 = 重建当前空间默认库；datasource_id 取自数据源列表，"
            "db_names 为逗号分隔的多库（传 ≥2 个库触发跨库重建）。"
        ),
    )
    async def octoever_schema_reindex(
        ctx: Context,
        datasource_id: str = "",
        db_name: str = "",
        db_names: str = "",
    ) -> str:
        """重建 schema 向量索引。"""
        # 与 `octoever_query` 同一条纪律：空串一律**整个字段不发** ——
        # 这几个字段后端是 `str | None`，传空串会落到「指定了一个空库名」的路径上，
        # 而不是「用默认」。
        params: dict[str, Any] = {}
        if datasource_id:
            params["datasource_id"] = datasource_id
        if db_name:
            params["db_name"] = db_name
        if db_names:
            params["db_names"] = db_names

        resp = await loopback(ctx, "POST", "/api/v1/schema/index",
                              tool="octoever_schema_reindex", params=params or None)
        return _text(resp, "octoever_schema_reindex")

    # ══ 能力发现 ═══════════════════════════════════════════════════════

    @mcp.tool(
        annotations=_READ_ONLY,
        description=(
            "探测当前**这把密钥所属空间**开通了哪些模块、已安装哪些行业语义包，并列出可用工具。"
            "建议在会话开始时先调一次：未开通的模块调用只会拿到 403，重试无用。"
        ),
    )
    async def octoever_describe_capabilities(ctx: Context) -> str:
        """能力发现（按真闸门裁剪，而非按角色名猜）。"""
        return await _describe_capabilities(ctx)

    return mcp


#: 模块 → 探针端点。**每条都是一个真被 `require_module(...)` 挂在路由上的端点** ——
#: 于是「这个空间开没开这个模块」由**闸门本身**回答，MCP 层不需要（也绝不允许）
#: 在第二处镜像一份角色/能力表。这正是 ③ 设计稿 §6.6 的意图（E12）。
_PROBES = (
    ("nl2sql", "数据问答", "GET", "/api/v1/schema"),
    ("crawl", "爬虫采集", "GET", "/api/v1/crawl/quota"),
    ("extraction", "智能提取", "GET", "/api/v1/extraction/configs"),
)


async def _describe_capabilities(ctx: Context) -> str:
    """逐个探针端点打一次，用**返回码**判断模块可用性。

    `200` → 已开通；`403` → 该空间未开通该模块（闸门拦下）；其余 → 状态未知，
    如实说明而不是猜。**绝不因为探测失败就谎报「未开通」** —— 那会让模型
    平白放弃一个其实可用的能力。
    """
    modules: dict[str, str] = {}
    for key, label, method, path in _PROBES:
        try:
            resp = await loopback(ctx, method, path,
                                  tool="octoever_describe_capabilities")
        except Exception as e:  # noqa: BLE001  探测失败不该让整个工具炸掉
            logger.warning("MCP 能力探测失败 %s: %s", path, e)
            modules[key] = f"{label}：状态未知（探测请求失败）"
            continue
        if resp.status_code == 200:
            modules[key] = f"{label}：已开通"
        elif resp.status_code == 403:
            modules[key] = f"{label}：未开通（调用相关工具会返回 403，重试无用）"
        else:
            modules[key] = f"{label}：状态未知（探测返回 {resp.status_code}）"

    # ── ④ 技能包：单独一段探针，**刻意不并入 `_PROBES`** ──
    # `_PROBES` 那三条语义是「**模块闸门**开没开」（200 / 403 两种确定态），
    # 这里问的是「装了哪些**内容包**」—— 一个包都没装是完全正常的 200，
    # 混进同一张表会让两边都读不懂。
    #
    # 🔴 **失败 / 非 200 一律「状态未知」，绝不写成「未安装」**（③ §6.6 的谎报红线）。
    # 「未装任何包」和「没探到」对模型是两件事：前者可以直接干活，后者要重试或换问法。
    # 把后者写成前者，会让模型认定这个空间没有行业术语可用而放弃 —— 正是 ③ 禁止的。
    skill_packs: dict[str, Any]
    try:
        resp = await loopback(ctx, "GET", "/api/v1/skill-packs",
                              tool="octoever_describe_capabilities")
    except Exception as e:  # noqa: BLE001  探针失败不该让整个工具炸掉
        logger.warning("MCP 技能包探测失败: %s", e)
        skill_packs = {"status": "unknown", "installed": None,
                       "note": "状态未知（探测请求失败），不代表未安装"}
    else:
        if resp.status_code != 200:
            skill_packs = {"status": "unknown", "installed": None,
                           "note": f"状态未知（探测返回 {resp.status_code}），不代表未安装"}
        else:
            try:
                # 🔴 只 `json.loads` 响应文本，绝不 import `octoever.skill_packs` ——
                # 本模块的 import 边界由 tests/test_mcp_import_boundary.py 用 AST 钉死，
                # 破了第 1 条纪律会让模块闸门与密钥校验**双双静默失效**。
                data = json.loads(resp.text)
                rows = data.get("packs") or []
                installed = [
                    {
                        "pack_id": p.get("pack_id"),
                        "name": p.get("name"),
                        "version": p.get("installed_version") or p.get("version"),
                        "updatable": bool(p.get("updatable")),
                    }
                    for p in rows if isinstance(p, dict) and p.get("installed")
                ]
                skill_packs = {
                    "status": "ok",
                    "installed": installed,
                    "note": ("已安装的行业语义包（术语/指标/表关联）。"
                             "未列出的包表示本空间未安装，可按需向管理员申请。"
                             if installed else
                             "本空间尚未安装任何行业语义包。"),
                }
            except Exception as e:  # noqa: BLE001
                logger.warning("MCP 技能包响应解析失败: %s", e)
                skill_packs = {"status": "unknown", "installed": None,
                               "note": "状态未知（响应无法解析），不代表未安装"}

    return _dump({
        "modules": modules,
        "skill_packs": skill_packs,
        # 🔴 这份清单是**能力形状**，不是租户数据 ⇒ **不按调用者角色裁剪**
        # （§10.2：`tools/list` 对所有人逐字节相同，这里同理）。哪些工具**调得动**
        # 由内层端点的 `require_permission` 说了算，探针（`_PROBES`）探的是模块闸门。
        #
        # `write` 标记照 §6.2「如实写」：它是给模型看的**行为提示**（写操作要先问用户），
        # 不是安全边界 —— 安全边界在服务端的角色校验里，这里写错只会让模型少问一句。
        "tools": [
            {"name": "octoever_query",
             "summary": "自然语言问数（NL2SQL / 知识库问答）"},
            {"name": "octoever_schema_describe", "summary": "列出可查询的数据表"},
            {"name": "octoever_schema_preview", "summary": "查看单表结构与样例行"},
            {"name": "octoever_kb_list", "summary": "列出知识库"},
            {"name": "octoever_kb_search", "summary": "在知识库中检索片段"},
            {"name": "octoever_sources_list", "summary": "列出采集源"},
            {"name": "octoever_crawl_status", "summary": "查询采集运行状态"},
            {"name": "octoever_crawl_quota", "summary": "查询采集配额用量"},
            {"name": "octoever_extraction_configs_list", "summary": "列出提取配置"},
            {"name": "octoever_extraction_status", "summary": "查询提取任务状态"},
            {"name": "octoever_crawl_run", "write": True,
             "summary": "【写】立即触发一轮采集（消耗配额、真实访问第三方站点）"},
            {"name": "octoever_schema_reindex", "write": True,
             "summary": "【写】重建 schema 向量索引（不改业务数据）"},
        ],
        "note": (
            "除标注 write 的两个外，其余工具均为只读。本工具集**不包含**创建/删除提取任务、"
            "修改采集源配置、执行任意 SQL 的工具。"
        ),
    })
