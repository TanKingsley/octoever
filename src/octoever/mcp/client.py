"""MCP 工具唯一的出站通道 —— 打到本进程 HTTP 端口的回环客户端。

🔴 **这是整个 ③ 设计的承重墙，动它之前先读完这段。**

MCP 工具**不 import 任何业务内部实现**（`crawl` / `extraction` / `api.pipeline` /
`llm` / `db` / `models` 全在禁止名单里，见 `tests/test_mcp_import_boundary.py`）。
每一个工具都走真 TCP 打回 `127.0.0.1:{api_port}` 的 `/api/v1/...`，于是：

1. **② 的密钥校验真的跑了一遍** —— key 的吊销 / 过期 / 租户归属都由
   `TenantMiddleware` 在真实请求上判，不是 MCP 层自己推的。
2. **① 的模块闸门真的跑了一遍** —— `require_module("crawl")` 挂在 crawl router
   上，MCP 层一行代码都不用写就自动叠加。
3. **`require_permission` 与审计真的跑了一遍** —— 这是**第二道**授权校验，
   不是跨信任域借用凭据：令牌是我们自己签的、资源是我们自己的。

⚠️ **必须是真的 `httpx` + 真 TCP，不许图快换成 `httpx.ASGITransport`**。
那样第一能跑、测试也是绿的，但上面三条会**静默失效**；而且将来把 MCP 拆成
独立进程时，代码会「看起来还能用」直到线上才炸。宁可现在就要求有个端口在监听。
"""

from __future__ import annotations

import json
import logging

import httpx

from ..config import settings

logger = logging.getLogger(__name__)

#: `json` 模块的别名。`loopback_stream` 的签名里有个 `json=` 形参（照 httpx 的
#: 写法，调用方就是那么传的），**在函数体内会把模块名整个遮住** —— 那种错误
#: 只在运行到那一行时才炸，静态检查看不见。所以流式那个函数改用这个别名。
_json = json

#: **非流式**回环调用的超时（秒）。只给元数据类端点用（列表 / 状态 / 结构 / 检索）。
#:
#: httpx 的读超时是**每次读**的超时，而这类端点都是「算完才吐第一个字节」，
#: 所以这个值直接等于它们允许的总耗时上限。30 秒对元数据查询绰绰有余。
LOOPBACK_TIMEOUT = 30.0

#: **流式**回环调用的读超时（秒）—— 覆盖**两个 SSE 事件之间的最大间隔**，
#: 不是总耗时。取 120 的依据（都是本仓自己配得出的上界，不是拍的）：
#:   * 最长的静默操作是 SQL 执行（`sql_timeout=30`）
#:   * 其次是 LLM 修复重试（`sql_fix_timeout=45`）
#:   * SQL 生成阶段逐 token 推 `llm_delta`，根本不会静默
#: 120 秒给最慢的那个留了 2.5 倍余量。
LOOPBACK_STREAM_READ_TIMEOUT = 120.0

#: SSE 里的终态事件名。收到任一即可停止读流。
_TERMINAL_STAGES = ("done", "error")


def caller_token(ctx) -> str:
    """取本次 MCP 调用携带的**原始** API Key 明文。

    🔴 **只从 HTTP 请求头取，永不从工具参数取。** 工具有一个 `token` 参数，
    模型就能自己填一把别人的 key —— 那就等于把身份选择权交给了不可信的输入。
    4.7 的测试用 AST 钉死了这件事（所有工具的 schema 里都不许有 key/token 字段）。

    `ctx.headers` 是 SDK v2 的官方 API（`mcpserver/context.py`），它从
    `request_context.request.headers` 取 —— 也就是**从请求数据上读**，
    对任何 task/context 拓扑都免疫，不需要 contextvar 兜底。

    走到这里若是空的，说明 `TenantMiddleware` 没拦住 `/mcp`（它本该拦住并 401）。
    那是配置错误而不是调用错误，所以抛异常而不是返回空串。
    """
    headers = getattr(ctx, "headers", None)
    if not headers:
        raise RuntimeError(
            "MCP 调用缺少 HTTP 请求头（TenantMiddleware 未覆盖 /mcp？）"
        )
    # HTTP 头名大小写不敏感，但不同实现返回的大小写不同，两种都查。
    auth = headers.get("authorization") or headers.get("Authorization") or ""
    # 🔴 末尾的空判断不是多余的：`"Bearer "` 能过前缀检查却只能剥出空串，
    # 而空串正是这个函数最该避免的返回值（下游会把它解释成「凭据无效」，
    # 于是把「中间件没覆盖 /mcp」这个真因盖掉）。要空就**在这里**响亮地空。
    if not auth.startswith("Bearer ") or not auth[7:].strip():
        raise RuntimeError(
            "MCP 调用缺少 Authorization: Bearer <API Key>（本应被 TenantMiddleware 拦下）"
        )
    return auth[7:]


async def loopback(
    ctx,
    method: str,
    path: str,
    *,
    tool: str,
    json=None,
    params=None,
) -> httpx.Response:
    """以调用者的身份回环打一次本平台的 API。返回原始 `httpx.Response`。

    `tool` 是调用方工具名，**必填而不是从 `ctx` 上取** —— `Context` 是 SDK 的
    对象，往它身上挂自定义属性在 SDK 换实现时会静默丢掉（拿到空串，不报错），
    而这条头本来就是可选的观测数据，坏了也不会有测试变红。

    **每次调用新建 client**：模块级 `AsyncClient` 会把连接池绑在创建它的那
    个事件循环上，而本仓「每个测试一个 loop」的模式下那会出问题。这里要的不是
    吞吐，是一个能一直对的形状。
    """
    url = settings.mcp_loopback_url + path
    # 🔴 `trust_env=False`：与 `agent/loopback.py::fetch_json` 同一条理由 —— 目标是
    # `settings.mcp_loopback_url`（**本进程**），系统代理会把"打自己"的请求送出去、
    # 换回一个 502 空体。同一台机器不开代理就跑得通 ⇒ 这个坑只在用户开了代理软件时
    # 现身（2026-10-05 实测），而它在服务端不留任何痕迹。
    async with httpx.AsyncClient(timeout=LOOPBACK_TIMEOUT,
                                 trust_env=False) as client:
        return await client.request(method, url, json=json, params=params,
                                    headers=_request_headers(ctx, tool))


def _request_headers(ctx, tool: str) -> dict[str, str]:
    """流式与非流式**共用**的请求头。

    抽出来不是为了少写两行 —— 是保证 `X-Octoever-Mcp-Tool` 这条审计维度不会
    在新增一条调用路径时被漏掉（漏了不报错，只是审计里少一列，没人会发现）。
    """
    return {
        "Authorization": f"Bearer {caller_token(ctx)}",
        # 这个额外头把「哪个 MCP 工具发起的」带进内层端点的 request.scope，
        # 于是 MCP 层**不必 import utils.audit_log** 就能让审计带上工具名
        # （见 server.py 顶部关于「不在 MCP 层加审计」的说明）。
        "X-Octoever-Mcp-Tool": tool,
    }


class StreamedResponse:
    """`loopback_stream` 的返回值 —— 故意**只实现 `_text()` 会读的那两个属性**。

    这样 `server._text()` 对非流式的 `httpx.Response` 与流式的结果走**完全相同
    的一段代码**：4xx 的中文映射、超长截断、空响应兜底全部自动复用。否则流式这
    条新路径上会长出一份平行的错误处理，而它迟早跟主路径走散（走散的形态是
    「403 在流式工具上变成一句看不懂的英文」，只有真去调才发现）。
    """

    __slots__ = ("status_code", "text")

    def __init__(self, status_code: int, text: str) -> None:
        self.status_code = status_code
        self.text = text


def _sse_event(line: str) -> dict | None:
    """把一行 SSE 解析成事件字典；不是数据行 / 不是合法 JSON 就返回 None。

    `None` 是**正常**返回值而不是异常：SSE 流天然含注释行（本仓首条是 `:ok`，
    用来强制 flush 防 iOS Safari 缓冲）与空行，把它们当错误会让每一次查询都失败。
    """
    if not line.startswith("data:"):
        return None
    raw = line[5:].strip()
    if not raw:
        return None
    try:
        ev = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return ev if isinstance(ev, dict) else None


async def loopback_stream(
    ctx,
    method: str,
    path: str,
    *,
    tool: str,
    json=None,
    params=None,
    on_event=None,
) -> StreamedResponse:
    """流式回环：消费一条 SSE，把途中的阶段事件交给 `on_event`，返回终态文本。

    🔴 **`/query` 必须走这条，不能走 `loopback()`。** 理由不是「流式更快」——
    总耗时一模一样 —— 而是 httpx 的读超时是**每次读**的超时：

    * 非流式 `/query` **整条流水线跑完才吐第一个字节** ⇒ 超时必须 ≥ 总耗时，
      那是分钟级，而且随模型与数据规模无上限地涨（本轮就是这么炸的）。
    * 流式 `/query/stream` 每个阶段都推事件（SQL 生成阶段逐 token 推
      `llm_delta`）⇒ 超时只需 ≥ **最大事件间隔**，而那个上界由平台自己的
      配置（`sql_timeout` / `sql_fix_timeout`）决定，是个看得见摸得着的数。

    也就是说：这条路径把「一个必须跟着流水线膨胀的数」换成了「一个有上界的数」。

    `status_code` 一律是 200，**除了**流开始之前就被拦下的情况：依赖级的模块闸门
    （`require_module`，挂在 router 上）在 `StreamingResponse` 开始之前就抛了
    HTTPException，所以那种拒绝拿到的仍是**真 HTTP 状态码**，能走 `_text()` 的
    403 中文映射。流**内**的 `error` 事件（响应头早已发出、改不了状态码）则是
    由本函数自己翻译成文本的。
    """
    url = settings.mcp_loopback_url + path
    # 单独一个读超时：连接仍然要快（10s），只有「等下一个事件」允许慢。
    timeout = httpx.Timeout(LOOPBACK_STREAM_READ_TIMEOUT, connect=10.0)
    final: dict | None = None

    async with (
        # `trust_env=False` —— 同上（流式版，绕开系统代理）。
        httpx.AsyncClient(timeout=timeout, trust_env=False) as client,
        client.stream(method, url, json=json, params=params,
                      headers=_request_headers(ctx, tool)) as resp,
    ):
        if resp.status_code >= 400:
            body = (await resp.aread()).decode(resp.encoding or "utf-8", errors="replace")
            return StreamedResponse(resp.status_code, body)

        async for line in resp.aiter_lines():
            ev = _sse_event(line)
            if ev is None:
                continue
            if ev.get("stage") in _TERMINAL_STAGES:
                final = ev
                break
            if on_event is not None:
                try:
                    await on_event(ev)
                except Exception as e:  # noqa: BLE001
                    # 🔴 转发进度失败**绝不能**让查询失败：进度是锦上添花，
                    # 结果是必需品。而且进度通知的失败往往是客户端侧的问题
                    # （比如它没带 progressToken），跟这次查询能不能成功无关。
                    logger.warning("MCP 进度转发失败（不影响查询结果）: %s", e)

    if final is None:
        return StreamedResponse(200, _json.dumps(
            {"error": "查询流在返回终态前中断（未收到 done/error 事件），结果不可用"},
            ensure_ascii=False))

    if final.get("stage") == "error":
        return StreamedResponse(200, _json.dumps(
            {"error": final.get("error") or "查询失败",
             "code": final.get("code") or ""},
            ensure_ascii=False))

    # 终态 `done`：`stage` 是传输层的字段，对模型没有意义，剥掉再给。
    return StreamedResponse(200, _json.dumps(
        {k: v for k, v in final.items() if k != "stage"}, ensure_ascii=False))
