"""MCP 服务端（③）—— 只读工具集。

**这个模块里所有工具都只做一件事：把参数拼成一次回环 HTTP 调用。**
没有一条业务逻辑住在这里（见 `client.py` 顶部那段承重墙说明）。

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
    """构建并返回配好 11 个只读工具的 MCP 服务端。

    **只在 `main.py` 模块级调用一次** —— `streamable_http_app()` 必须在模块级
    就调过，`session_manager` 才会存在（详见 `main.py` 里的挂载段）。
    """
    mcp = MCPServer(
        name="octoever",
        title="OctoEver 数据平台",
        instructions=(
            "OctoEver 数据平台的外部集成接口（只读）。可用工具覆盖："
            "数据问答（NL2SQL / 知识库问答）、数据表结构与预览、知识库检索、"
            "爬虫采集与智能提取的任务状态查询。\n\n"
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
            "在指定知识库里做一次检索测试，返回召回的文档片段与相似度。"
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
        """知识库检索测试。"""
        resp = await loopback(
            ctx, "POST", f"/api/v1/kb/{kb_id}/test-retrieve",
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
        ],
        "note": "本工具集为只读：不包含发起采集、创建提取任务、执行写操作的工具。",
    })
