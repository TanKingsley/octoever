"""智能调度 → **平台自己的 REST** 的回环通道（`docs/archive/agent-tools-design.md` §5.5 / §6）。

## 为什么是回环，而不是「直接 import 那些内部函数」

有七个候选能力的实现住在 `crawl.*` / `extraction.*`，而 `agent/` 有一条 **AST 静态红线**
禁入这两个包（`tests/test_agent_tools.py::test_no_write_capable_imports`）。
绕过它去直调，就得把**路由里的那道闸门栈**在 agent 侧重写一遍 ——
模块闸门、角色、**凭据脱敏**、审计。实测其中三项**漏了不报错**，其中一项是
**真实凭据进模型上下文**（`crawl/redact.py` 的脱敏唯一实现在路由里，
`source_store.list()` 返回的 dict 里带 `cookies` / `login` / `proxy` / `output.conn.pass`）。

⇒ 回环打真端点，**闸门栈保持一份实现**：脱敏、审计、模块闸门、角色校验全都自动跑。
代价是这里的一个**内部窄令牌**（`auth/jwt_handler.py::create_task_token`）。

## 🔴 三条纪律

1. **身份只从 `ctx` 来**（它由任务行 / 入站请求派生，全程服务端）。⛔ 绝不从工具入参取
   `tenant_id` / `username` —— 与 `mcp/client.py::caller_token`「只读 headers、绝不读工具入参」
   是同一条红线。模型若能填身份，它就能自己决定以谁的权限回环。
2. **本模块的函数永不抛**（工具 handler 的契约，`loop.py::_run_one_tool` 的 docstring）：
   任何失败都转成一句模型读得懂的中文。抛异常 = 整轮 agent 500，
   而「这次读不到」本身是个正常结果。
3. **不做任何放行判定**（与 `mcp/errors.py` 同一条纪律）：谁该放行由真端点的闸门决定，
   第二次推断就是第二处镜像授权逻辑。

## ⚠️ 与 MCP 回环的区别（别把两者当同一个东西）

| | MCP（`mcp/client.py`） | 本模块 |
|---|---|---|
| 身份 | **转发调用者入站请求头里的 API Key** | **自签内部窄令牌**（没有入站请求可借，见下） |
| 何时可用 | 只在一次真正的 MCP 调用里 | 任意时刻，**含脱离请求存活的后台任务** |

后者是必需的：阶段 2 让任务**脱离请求**存活（暂停 / 恢复 / 多副本），
恢复路径上**没有任何入站令牌**。一个机制不能只在一条路径上成立。
"""

from __future__ import annotations

import json
import logging

import httpx

from ..config import settings
from .registry import ToolCtx

logger = logging.getLogger(__name__)

#: 给内层端点看的工具名头。与 MCP 的 `X-Octoever-Mcp-Tool` **刻意用不同的名字**：
#: 审计里一眼能分出「这行是外部 MCP 客户端打进来的」还是「这是智能调度自己调自己」，
#: 而两者在链路上的位置完全不同（前者是跨信任域，后者是同源）。
#:
#: ⚠️ 本批**没有**消费方：`crawl` 的 `_log(request, …)` 读的是它自己的请求上下文。
#: 留着它的理由与 MCP 侧那条一样 —— 新增调用路径时**漏掉头部不报错**，
#: 只是审计里少一列，而"事后发现少了一列"的成本远高于现在就带上。
AGENT_TOOL_HEADER = "X-Octoever-Agent-Tool"

#: 🆕 逐工具的**内层**读超时档（存**键名**不存值 —— 理由同
#: `tools.py::TOOL_TIMEOUT_SETTING`：`settings` 是可 monkeypatch 的，存值会在
#: import 那一刻固化住配置）。
#:
#: 🔴 **默认不在表里 = 用 `agent_tool_loopback_timeout` 的 30s**，那对「算完才吐
#: 第一个字节」的元数据查询绰绰有余。**只有真的慢的端点才进这张表**，
#: 而进表的同时必须在 `config.py` 写清"为什么它特殊" —— 否则下一个人看到的
#: 就是一个没有理由的例外。
#:
#: ⚠️ 这张表只管**内层**。外层那一档在 `tools.py::TOOL_TIMEOUT_SETTING`，
#: 两处分开是**故意的**（内层是"我最多等多久"，外层是"先报哪句话"），
#: 而 `tests/test_agent_loopback.py` 拿这里的值去比外层 —— 那正是
#: `inner_timeout()` 存在的理由。
_INNER_TIMEOUT_SETTING: dict[str, str] = {
    # 同步阻塞重建索引（每张表 embed 一遍），见 config.py 该档的注释
    "schema_reindex": "agent_tool_schema_index_timeout",
}


def inner_timeout(tool: str) -> float:
    """本工具的**内层**读超时（秒）。**唯一实现**，`fetch_json` 与不变式用例共用。

    🔴 抽出来不是为了少写一行：用例若自己写死 `settings.agent_tool_loopback_timeout`
    去比外层，那么给 `schema_reindex` 新加一档之后**那条用例仍然全绿**
    —— 它在拿一个与新工具无关的值做比较，而真正该被断言的那件事
    （外层 150s 真的大于内层 120s 吗？）**没有任何地方在看**。
    ⇒ 用例必须调这个函数，才能"表里加一条"就自动被覆盖到。
    """
    key = _INNER_TIMEOUT_SETTING.get(tool)
    return float(getattr(settings, key)) if key else settings.agent_tool_loopback_timeout


async def fetch_json(ctx: ToolCtx, method: str, path: str, *,
                     tool: str, params: dict | None = None,
                     json_body: dict | None = None) -> tuple[bool, object]:
    """以**提问者本人的身份**回环打一次本平台的 REST。

    返回 `(ok, payload)`：

    * `ok=True` ⇒ `payload` 是解析后的 JSON；响应体不是 JSON 时是**原始文本**
      （调用方必须对两种形状都做防御 —— `_text_or_json` 已经把常见的几个做掉了）。
    * `ok=False` ⇒ `payload` 是**一句给模型看的中文**，直接当工具结果回喂即可。

    🔴 **令牌在每次调用时新签**（TTL 见 `settings.agent_loopback_token_ttl`）。
    不缓存的理由不是省事：缓存就得有个"什么时候扔"的判断，而**过期的令牌
    换来的 401 会被翻译成"你无权访问"** —— 一个纯粹的时序问题伪装成权限问题，
    排障时方向完全错。
    """
    try:
        token = _mint(ctx)
    except Exception as e:  # noqa: BLE001 —— 永不抛，见模块 docstring 纪律 2
        # 🔴 签不出来**不是**"你没权限"：是用户被删 / 被移出该空间 / 已被降权到不存在的角色。
        # 说清楚，模型才不会去换个问题重试（重试永远无用）。
        logger.warning(f"[agent] 回环令牌签发失败（工具 {tool}）: {e}")
        return False, ("无法以你当前的身份访问平台内部接口（身份已失效或不再属于本空间）。"
                       "本次无法读取该类信息，请如实告知用户需要重新登录后再试。")

    url = settings.mcp_loopback_url + path
    try:
        # 🔴 `trust_env=False`：**必须**。httpx 默认 `trust_env=True`，会去读**系统代理**
        # （macOS 上连 `HTTP_PROXY` 环境变量都不用有 —— `scutil --proxy` 里开着就生效）。
        # 2026-10-05 实测中招：代理开着时这条回环被送进代理，代理连不上本机
        # `127.0.0.1:8000` ⇒ 回一个 **502 空体**（无 body、无 content-type），
        # `_explain` 把它翻成「服务端错误（502）」，于是 13 个 `fetch_json` 工具
        # （`sources_list` / `crawl_run` / `crawl_quota` …）**集体变哑**，而服务端
        # **一行日志都没有** —— 请求根本没到（同一个 URL 用 `curl` 打是 200）。
        # 症状看起来像"平台挂了"，排障方向完全错。
        # 打的就是我们自己的进程 ⇒ 任何代理都是错的。同一课本仓已学过三次：
        # `admin/routes.py`「禁用系统代理（避免 macOS 失效代理导致 SSL 失败）」、
        # `llm/langchain_agent.py`、`api/routes_extraction_model.py`。
        async with httpx.AsyncClient(timeout=inner_timeout(tool),
                                     trust_env=False) as client:
            resp = await client.request(
                method, url, params=params, json=json_body,
                headers={"Authorization": f"Bearer {token}", AGENT_TOOL_HEADER: tool})
    except Exception as e:  # noqa: BLE001
        # 连接被拒 / 超时 / 本进程 HTTP 栈在忙 —— 都属于「平台内部接口暂时不可用」。
        # ⚠️ 这里**必须**给模型一句能转述的话：默认行为（抛异常）会让整轮问答 500，
        # 而"这次读不到"是个正常结果，模型该有机会换个做法或如实说明。
        logger.warning(f"[agent] 回环调用失败（工具 {tool}, {method} {path}）: {e}")
        return False, "平台内部接口调用失败（网络或超时），本次工具不可用，请如实告知用户。"

    if resp.status_code >= 400:
        return False, _explain(resp.status_code, resp.text, tool)
    return True, _parse(resp.text)


def _mint(ctx: ToolCtx) -> str:
    """唯一签发点。见 `auth/jwt_handler.py::create_task_token` 的 docstring。

    🔴 **身份只从 `ctx` 取**（纪律 1）。`ctx.username` 在调用链上由任务行 / 入站请求写入，
    全程服务端；模型没有任何路径能改它。
    """
    from ..auth.jwt_handler import create_task_token

    return create_task_token(ctx.username, ctx.tenant_id,
                             ttl_seconds=settings.agent_loopback_token_ttl)


def _parse(body: str) -> object:
    """尽力解析 JSON；不是 JSON 就原样返回文本（**绝不因此报错**）。"""
    if not body:
        return ""
    try:
        return json.loads(body)
    except (ValueError, TypeError):
        return body


def _explain(status: int, body: str, tool: str) -> str:
    """状态码 → 给模型看的中文。

    🔴 **401 / 403 在这一层是自写的，不复用 `mcp/errors.py::map_status`** ——
    不是懒得复用，是**同一句话在两个场景里是错的**：MCP 侧的 401 是
    「**API 密钥**无效或已被吊销，请让管理员去用户中心检查」，
    而这里的 401 是「**内部窄令牌**没被接受」（TTL 到点 / 用户被删 / 改过密码）。
    照抄那句会让模型把用户引到"用户中心 → API 密钥"去查一把**根本不存在**的密钥。

    其余状态码照常复用 MCP 那份 —— 它们与身份模型无关（404 就是 404），
    而且**多一份就是第二处翻译**（`mcp/errors.py` 的模块 docstring 已写明这件事）。
    """
    detail = _detail(body)
    if status == 401:
        return ("调用失败：内部身份校验未通过（401）。这通常是**临时**的"
                "（内部凭据过期或用户信息刚变更）。请如实告知用户本次无法读取该项，"
                "**不要**反复重试同一调用。"
                + (f" 详情：{detail}" if detail else ""))
    if status == 403:
        return ("调用失败：无权访问（403）。本次调用是以**提问者本人**的身份发出的，"
                "所以这通常意味着**该空间未开通对应模块**，或**提问者的角色不够**。"
                "重试无用 —— 请如实告知用户，并说明需要管理员开通模块或换一个有权限的账号。"
                + (f" 详情：{detail}" if detail else ""))

    from ..mcp.errors import map_status

    return map_status(status, body, tool)


def _detail(body: str) -> str:
    """从响应体里取 `detail` 字段（取不到返回空串）。

    ⚠️ 与 `mcp/errors.py::_detail_of` 是**同一段逻辑的第二份** —— 那一个是私有函数，
    而它在那边有一整段"绝不把原始 body 整个抛给模型"的论证（HTML 错误页烧 token）。
    这里保持同样的口径；真要合并，应该把它提成 `mcp/errors` 的公开函数再共用，
    而不是让 `agent/` 去 import 一个下划线开头的名字。
    """
    data = _parse(body)
    if isinstance(data, dict):
        d = data.get("detail")
        if isinstance(d, str):
            return d
    return ""


def rows_of(data: object, *keys: str) -> list:
    """从回环响应里取出列表本体，兼容三种真实形状。

    🔴 这个函数是**必要的**，不是防御性编程：本仓的列表端点三种形状都有过 ——
    裸数组（`/crawl/sources`）、`{"items": [...]}`、`{"tasks": [...]}` ——
    而**猜错形状的症状是"该项 0 条"**，与"这个空间确实还没建过采集源"
    **完全同形**。模型会据此告诉用户"你还没有采集源"，而那是错的。
    ⇒ 认不出来时返回 `None`（**不是空列表**），让调用方有机会说"格式无法识别"。
    """
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in keys:
            v = data.get(k)
            if isinstance(v, list):
                return v
    return None
