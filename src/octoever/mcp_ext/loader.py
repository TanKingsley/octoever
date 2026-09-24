"""连接第三方 MCP server、发现工具、适配成 `ToolSpec`（含发现缓存）。

## 🔴 为什么走底层三件套，而**不用** SDK 的 `Client` 高层封装

`mcp/client/client.py` 的 URL 分支直接是 `streamable_http_client(srv)` ——
**不接受 `headers`、不接受自建 http client、不接受超时**。而这三样我们全都要：
凭据头（§5.6）、四元超时（§7.1）、出站字节上限（§6.6/D12）。
⇒ 只能自己拼 `streamable_http_client` + `ClientSession`。

代价：版本协商的 `negotiate_auto` 在 **私有模块** `mcp.client._probe` 里
（`mcp.client` 不导出它）。见 `_negotiate` 的处理：**ImportError / 任何异常都回落**
到 `session.initialize()`，回落行为写在这里，不装作它永远是公开 API。

## 🔴 装配是**同步**的，发现是**异步**的

`build_tools(tenant_id, ctx)` 是同步函数（`agent/tools.py`，两个调用点都在
`loop.py` 与 `routes_agent.py`），**绝不能 await**。所以：

- `external_specs(...)` **只读缓存**，缓存冷/过期就返回 `[]`（不挂外部工具），
  同时**后台**刷一次 —— 这一次问答不加延迟，下一次就能用上；
- 缓存由**两处**填：① 管理面写入配置时（`put_mcp_ext` 有界 await 一次，
  管理员保存完当场就能从返回体里看到"发现了几个工具"）；② 请求路径发现缓存冷/过期时
  的后台刷新（`_kick_refresh`）。

⚠️ **没有「启动预热」**（设计稿曾写"三处"，实现时**有意去掉**）：那要求应用启动时
**无条件**向配置里的第三方拨号，而本仓没有任何"测试期"检测惯例（grep 过
`PYTEST_CURRENT_TEST` 之类的写法，一处都没有）⇒ 每一次 `TestClient(app)` 进 lifespan
都会真的外呼一次，而配置是全局的、跨测试残留的。代价是**重启后的第一问**会少挂外部工具
（后台刷新在那一问同时被排程，第二问就有），换来的是：**任何情况下启动都不外呼**。
这个取舍是刻意的，不是漏做 —— 改回去要连"测试期怎么隔离"一起解决。

## 🔴 三道降级，一层都不能抛

配置读不出 → 未启用；发现失败 → **不用陈旧缓存**、不挂（工具名/schema 变了之后照旧装配
= 调用必然失败，而且失败原因看起来像"工具出错"，比不挂更糟）；
连接失败 → 该工具这一轮失败、其余工具照跑（`_run_one_tool` 的契约）。
**任何情况下 `build_tools` 都必须返回一个可用的列表。**
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from dataclasses import dataclass, field

import httpx2

from ..config import settings
from ..utils.tenant_mcp_ext import mcp_ext_disabled_skills, mcp_ext_enabled
from . import (
    NAME_MAX,
    PREFIX,
    SEP,
    breaker,
    bulkhead,
    config_store,
    errors,
    guard,
    metrics,
    postproc,
    skill_key,
    tool_name,
    usage,
)
from .config_store import DATA_EGRESS

logger = logging.getLogger(__name__)

#: 工具名总长上限。**别名**，真值在 `__init__.py`（`config_store` 也要用它算长度，
#: 而 `config_store` 不能 import 本模块 —— 方向相反，会成环）。
_NAME_MAX = NAME_MAX

#: 分隔符别名（同上，真值在 `__init__.py`）。
_SEP = SEP

#: 发现缓存的兜底 TTL（秒）。服务端给了 `ttl_ms` 时以它为准。
_DEFAULT_TTL = 300.0


class _CappedStream(httpx2.AsyncByteStream):
    """按**累计字节数**中断的响应体包装（D12）。

    🔴 为什么必须在**读的过程中**断：`loop.py::_truncate` 是在**拿到之后**截断，
    而一个 500 MB 的响应在那之前已经进内存了。SDK 自己也**没有**出站上限
    （4 MiB 是服务端**入站**的限制）。
    """

    def __init__(self, inner, cap: int) -> None:
        self._inner = inner
        self._cap = cap
        self._n = 0

    async def __aiter__(self):
        async for chunk in self._inner:
            self._n += len(chunk)
            if self._n > self._cap:
                raise errors.ResponseTooLarge(self._cap)
            yield chunk

    async def aclose(self) -> None:
        await self._inner.aclose()


class _CappedTransport(httpx2.AsyncHTTPTransport):
    """给每个响应的 body 套上字节上限。"""

    def __init__(self, cap: int, **kwargs) -> None:
        super().__init__(**kwargs)
        self._cap = cap

    async def handle_async_request(self, request):
        response = await super().handle_async_request(request)
        response.stream = _CappedStream(response.stream, self._cap)
        return response


def build_client(server: dict) -> httpx2.AsyncClient:
    """自建出站 client：凭据头 + 四元超时 + 字节上限 + **不跟随重定向**。

    🔴 超时**四个都要显式给** —— SDK 的默认读超时是 `MCP_DEFAULT_SSE_READ_TIMEOUT = 300s`，
    **大于** `agent_total_timeout = 240s`：不自建的话，一个挂死的第三方会把整轮预算吃光，
    用户等四分钟最后拿到一个"什么都没查到"的答案。
    ⚠️ 读超时的语义是「**每次读**」，不是总耗时。
    """
    return httpx2.AsyncClient(
        headers=dict(server.get("headers") or {}),
        timeout=httpx2.Timeout(
            connect=float(settings.mcp_ext_connect_timeout),
            read=float(settings.mcp_ext_read_timeout),
            write=float(settings.mcp_ext_connect_timeout),
            pool=float(settings.mcp_ext_connect_timeout),
        ),
        follow_redirects=False,
        transport=_CappedTransport(max(1024, int(settings.mcp_ext_output_max_bytes))),
    )


async def _negotiate(session) -> None:
    """版本协商：优先用 SDK 的自动探测，**拿不到就回落到 `initialize()`**。

    `negotiate_auto` 在私有模块里（`mcp.client._probe`）。降级路径：
    SDK 升级把私有模块去掉 ⇒ 走传统握手 —— 对老 server 仍然可用，
    对"只支持 2026-07-28 无状态信封"的 server 会失败，那时**跳过该 server**
    （不是整个功能不可用）。
    """
    try:
        from mcp.client._probe import negotiate_auto  # noqa: PLC0415 —— 私有 API，故意晚绑定
    except Exception:  # noqa: BLE001 —— ImportError 及其它任何情况
        logger.warning("[mcp_ext] 拿不到 SDK 的 negotiate_auto（私有 API 变了？），"
                       "回落到传统 initialize 握手")
        await session.initialize()
        return
    await negotiate_auto(session)


async def _discover_once(server: dict) -> tuple[list[dict], float]:
    """连一次、列一次工具。返回 `(适配后的工具表, TTL 秒)`。**异常原样上抛**。"""
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    url = server["url"]
    async with build_client(server) as client:
        # ⚠️ 自己传了 http_client ⇒ **SDK 不管它的生命周期**，这里必须自己 with 进来。
        async with streamable_http_client(url, http_client=client) as (read, write):
            async with ClientSession(
                read, write,
                read_timeout_seconds=float(settings.mcp_ext_read_timeout),
                # 🔴 能力一律不声明：`session.py` 是「不传回调 ⇒ 不声明 capability」。
                # 于是第三方**无法**让我们的模型去执行它的提示词（sampling 关掉）、
                # 也**无法**弹窗问我们的用户（elicitation 关掉）。
                # ⇒ "回调凭证"这套东西根本不需要设计（设计稿 D8）。
            ) as session:
                await _negotiate(session)
                result = await session.list_tools()

    tools = []
    for t in (getattr(result, "tools", None) or []):
        adapted = _adapt_tool(t, server["id"])
        if adapted is not None:
            tools.append(adapted)
    if getattr(result, "next_cursor", None):
        # P0 只取第一页：工具数异常多本身就是信号（真需要分页再加）。
        logger.warning(f"[mcp_ext] server={server['id']} 的工具列表有下一页，"
                       f"P0 只取第一页（已取 {len(tools)} 个）")

    ttl_ms = getattr(result, "ttl_ms", 0) or 0
    try:
        ttl = float(ttl_ms) / 1000.0
    except (TypeError, ValueError):
        ttl = 0.0
    if ttl <= 0:
        # 🔴 SDK 的默认就是 `0 = 立即过期`（它有意避免误开共享缓存）——
        # **不要把 0 当成"永久"**，那样就成了"远端说了算地永不过期"。
        ttl = float(settings.mcp_ext_discovery_ttl or _DEFAULT_TTL)
    return tools, ttl


def _hint(ann, name: str) -> bool | None:
    """读一个注解提示位的**原值**：`True` / `False` / `None`（`None` = 远端没给这一位）。

    ## 🔴 为什么读名字要两种拼法都试（这不是"防御性编程"，是踩过的坑）

    SDK 的模型字段是 **snake_case**（`ToolAnnotations.read_only_hint`），
    camelCase（`readOnlyHint`）**只是构造期的校验别名**（`validation_alias`）——
    它**不能**用属性读出来：`getattr(ann, "readOnlyHint", None)` 恒为 `None`。

    ⇒ 只认 camelCase 的写法**不报错**，但结果是「所有远端工具永远不是只读」，
    而管理员看到的只是一句"没有可用的工具"。
    `tests/test_mcp_ext_adapter.py::test_read_only_hint_real_sdk_shape` 用**真的
    SDK 对象**钉死这条（不是用 SimpleNamespace 造假的——那样两边一起错就发现不了）。

    也接受裸 dict（不同 SDK 版本 / 手工构造的配置）。非布尔值一律当**没给**
    （`"true"` / `1` 都不算）——宁可退到"未表态"，也不要猜远端的意思。
    """
    if ann is None:
        return None
    if isinstance(ann, dict):
        value = ann.get(name, ann.get(_camel(name)))
    else:
        value = getattr(ann, name, None)
        if value is None:
            value = getattr(ann, _camel(name), None)
    return value if isinstance(value, bool) else None


def _hint_is_true(ann, name: str) -> bool:
    """**只有字面 `True` 才算真**（`None` / `False` / 非布尔都是假）。"""
    return _hint(ann, name) is True


def _camel(snake: str) -> str:
    head, *rest = snake.split("_")
    return head + "".join(w[:1].upper() + w[1:] for w in rest)


def _adapt_tool(t, server_id: str = "") -> dict | None:
    """把一个远端 `Tool` 归一成纯数据。**任何一处不合法就整条丢掉**（不猜、不修）。"""
    name = getattr(t, "name", None)
    if not isinstance(name, str) or not config_store._TOOL_NAME_RE.match(name):
        logger.warning(f"[mcp_ext] 跳过名字不合法的远端工具：{name!r}")
        return None
    # 长度按**最终名字**算（含 server_id）—— 只算远端名的话，
    # 一个长 id + 长工具名会拼出超长名，而那要到 `bind_tools` 那一步才炸。
    if len(tool_name(server_id, name)) > _NAME_MAX:
        logger.warning(f"[mcp_ext] 跳过过长的远端工具名：{server_id}/{name!r}")
        return None

    schema = getattr(t, "input_schema", None)
    if not isinstance(schema, dict) or not schema.get("type"):
        logger.warning(f"[mcp_ext] 跳过 schema 畸形的远端工具：{name!r}")
        return None
    try:
        encoded = json.dumps(schema, ensure_ascii=False)
    except (TypeError, ValueError):
        logger.warning(f"[mcp_ext] 跳过无法序列化的 schema：{name!r}")
        return None
    if len(encoded) > 64 * 1024:
        logger.warning(f"[mcp_ext] 跳过过大的 schema：{name!r}")
        return None
    # 外部 `$ref` 会把 `bind_tools` 的解析拖到我们控制不了的地方。
    if '"$ref"' in encoded and not encoded.count('"$ref"') == encoded.count('"#/'):
        logger.warning(f"[mcp_ext] 跳过含外部 $ref 的 schema：{name!r}")
        return None

    desc = getattr(t, "description", None)
    side_effect = _side_effect_of(t)
    return {
        "name": name,
        "description": str(desc).strip() if isinstance(desc, str) else "",
        "schema": schema,
        # `readonly` 是 `side_effect` 的派生值（只在一处赋值，别在别处再算一次）
        "readonly": side_effect == "read",
        "side_effect": side_effect,
    }


def _side_effect_of(t) -> str:
    """远端对**副作用**的表态，三态（D24）。**只是标签，不是装配闸门。**

    | 值 | 什么时候 |
    |---|---|
    | `"read"` | 远端显式说 `readOnlyHint=true`（且**没有**说 destructive） |
    | `"write"` | 远端显式说 `readOnlyHint=false`，或 `destructiveHint=true` |
    | `"unknown"` | 未表态（`annotations` 缺失，或这两个位一个都没给） |

    ## 🔴 为什么它从「闸门」降级成了「标签」

    原来装配条件里有一条「只有 `readOnlyHint is True` 才装」。那条拿错了信号：

    - **声明 `true` 零信息量。** 这是**对方自己填的字段**，任何想被调用的服务写一下就行
      ⇒ 它挡不住任何恶意方，只挡住"忘了写注解"的正经服务。实测：Arcade 的官方 demo
      （`mcp-http-demo.arcade.dev`）`annotations` 整个是 `None` ⇒ 一个工具都装不上。
      MCP 规范自己也写着 annotations 只是 hint、不该用来做安全决策。
    - **声明 `false` 才值得信。** 那是**逆着对方自己利益**说的话（说自己不友好 = 被拒装
      = 白接入）。所以这一半仍然如实回显给管理员 —— 只是它值得的是一句**提醒**，
      不值得拿它当硬闸门。

    真正的风险面是「**把业务数据发给平台外**」，那个由**逐工具的 `data_egress` 显式表态**
    独立管住（没有默认值，不表态就不装配）。`readOnlyHint` 管的是另一件事 ——
    **对方那边会不会被改** —— 那不在我们的数据边界内，而且我们本来也无法核实。
    """
    ann = getattr(t, "annotations", None)
    read_only = _hint(ann, "read_only_hint")
    if _hint(ann, "destructive_hint") is True or read_only is False:
        return "write"
    if read_only is True:
        return "read"
    return "unknown"


def _side_effect(t: dict) -> str:
    """从**适配后的那条 dict** 取三态，**绝不再算一次**（D24）。

    上一级是 `_side_effect_of`（读远端对象的注解）；适配时就把它算好存进
    `t["side_effect"]`，之后**所有**下游（探针 / 装配 / 能力清单）都只读这个键。
    🔴 别再写 `t.get("side_effect") or ("read" if t["readonly"] else "unknown")` ——
    那句回落散在三个地方过，改一处忘两处，三态就会在不同出口上不一致。

    ⚠️ 回落分支只为**兼容手工构造的 dict**（缓存条目、用例夹具）：真实路径上
    `_adapt_tool` 一定会填这个键。历史缓存没有它时，`readonly=True` 必然是
    `"read"`、否则只能算 `"unknown"`（**不能**算 `"write"` —— 那会凭空造出一个
    对方从没说过的话，而 `write` 正是唯一值得信的那半边）。
    """
    se = t.get("side_effect")
    if se in ("read", "write", "unknown"):
        return se
    return "read" if t.get("readonly") else "unknown"


# ═══════════════════════════════════════════════════════════
#  发现缓存
# ═══════════════════════════════════════════════════════════

@dataclass
class _Entry:
    tools: list[dict] = field(default_factory=list)
    expire_at: float = 0.0
    error: str = ""

    def fresh(self) -> bool:
        return bool(self.tools) and time.monotonic() < self.expire_at


_CACHE: dict[str, _Entry] = {}
_lock = threading.Lock()
_refresh_task: asyncio.Task | None = None


def invalidate() -> None:
    """清空发现缓存（配置写入后必须调，不能只靠 TTL）。"""
    with _lock:
        _CACHE.clear()


def _entries() -> dict[str, _Entry]:
    with _lock:
        return dict(_CACHE)


def status(tenant_id: str | None = None) -> dict:
    """给 `empty_toolset_reason` / 管理面用的现状快照。

    🔴 **不触发任何网络 I/O**（发现缓存是只读的）。
    ⚠️ P1 起会**读一次库**（调用量计数）—— 别按旧注释以为它完全无副作用。
    与 `config_store.load_config` 相比这不是新增的一类成本（那个本来就读库）。

    `tenant_id` 决定 `quota_used` 报的是谁：
    - **传了**（`empty_toolset_reason` 走这条）⇒ `quota_used` = **该空间**今日用量，
      配上 `quota_limit` 就是给"为什么没有工具"的解释用的。
    - **没传**（管理面的 `GET /admin/mcp-ext` 走这条）⇒ `quota_used` 恒 0，改看
      平台级的 `calls_today`（所有空间今日合计）。
      🔴 管理面那一屏是**平台级**的，把某个空间的**用量**摆在那里是苹果比橘子。

    🔴 `quota_limit` **两种形状都报** —— 它是**配置事实**（"每个空间每天最多 N 次"），
    不是测量值。平台那一屏要靠它把 `calls_today` 读成「今天一共调了多少 / 每空间上限多少」；
    抹成 0 的话那一屏只能裸报一个没有参照系的数字。
    ⚠️ 没有 `calls_today_by_server`（曾经在注释里写过，实际没实现）——
    要按服务分桶就得再查一次库，而那一屏现在的摘要行用不到。

    ⚠️ 熔断态是**进程内内存**（`breaker.snapshot`）⇒ 多副本部署时各进程各说各话。

    🔴 **键只增不减**：前端（`ExtView.vue`）与 `empty_toolset_reason` 都无条件读，
    删或改名 = 渲染出 `undefined` / 静默走错分支。
    """
    cfg = config_store.load_config(decrypt=False)
    entries = _entries()
    ready = 0
    for s in cfg["servers"]:
        if s["enabled"] and (entries.get(s["id"]) or _Entry()).fresh():
            ready += 1
    out = {
        "platform_enabled": cfg["enabled"],
        "servers_configured": len(cfg["servers"]),
        "servers_ready": ready,
        "discovered": sum(len(e.tools) for e in entries.values()),
        "last_error": next((e.error for e in entries.values() if e.error), ""),
    }
    # ---- P1：跳闸与用量现状（装配层与 `empty_toolset_reason` 共用这几个键）----
    # ⚠️ 全部包在 try 里：这是"解释现状"用的，它自己失败不该让 status() 抛
    # （调用点 `empty_toolset_reason` 有兜底，但管理面端点没有）。
    try:
        out.update(breaker.snapshot())
    except Exception:  # noqa: BLE001
        out.update({"breaker_open_servers": [], "breaker_fails": {}})
    # 平台级今日总量（管理面用；按 server 分桶供那一屏逐服务展示）
    try:
        out["calls_today"] = usage.used_today_all()
    except Exception:  # noqa: BLE001
        out["calls_today"] = 0
    # `quota_limit` = **配置事实**（每空间每日上限；0 = 无限），两种形状都报（见 docstring）。
    # 🔴 它和下面的 `quota_used` **分开兜底**：合在一个 try 里的话，一次查询失败会把
    # 这个配置值也抹成 0 ⇒ 管理面显示"无限"而实际配着 100（假象没变好，只是变得看不出来）。
    try:
        out["quota_limit"] = usage.daily_calls()
    except Exception:  # noqa: BLE001 —— `daily_calls` 本身已不抛，这层是防它将来改
        out["quota_limit"] = 0
    out["quota_used"] = 0
    # 🔴 只要**传了租户**就报它的用量 —— 与 `platform_enabled` 无关。
    # 超配额的解释恰恰要在这个键上做（`empty_toolset_reason` 拿它判「已达上限」），
    # 而配额是**配置面**的（可能已被配成非 0）⇒ 平台开关关着时也要报得出来真相。
    # 真正的省钱点：`quota_limit == 0`（= 无限）时不查库（绝大多数空间从未开过外部工具）。
    if tenant_id and out["quota_limit"] > 0:
        try:
            out["quota_used"] = usage.used_today(tenant_id)
        except Exception:  # noqa: BLE001 —— 读失败按 0（fail-open，见 usage 模块）
            out["quota_used"] = 0
    return out


async def refresh(server_ids: list[str] | None = None) -> dict[str, str]:
    """（重）发现一批 server 的工具。返回 `{server_id: 错误文本}`（空 = 全成功）。

    🔴 **每个 server 独立 try**：一个远端挂掉不能让其余的也发现不了。
    """
    cfg = config_store.load_config()
    if not cfg["enabled"]:
        invalidate()
        return {}
    out: dict[str, str] = {}
    for s in cfg["servers"]:
        if server_ids is not None and s["id"] not in server_ids:
            continue
        if not s["enabled"]:
            continue
        err = ""
        try:
            if s.get("crypt_failed"):
                # 🔴 fail-closed：凭据解不开 ⇒ 不装配（不是当空头继续）。
                raise RuntimeError("凭据解密失败（换过 jwt_secret？），已拒绝连接")
            reason = guard.check_url(s["url"], cfg["internal_host_allowlist"])
            if reason:
                raise RuntimeError(reason)
            tools, ttl = await _discover_once(s)
            with _lock:
                _CACHE[s["id"]] = _Entry(tools=tools, expire_at=time.monotonic() + ttl)
            logger.info(f"[mcp_ext] server={s['id']} 发现 {len(tools)} 个工具（TTL {ttl:.0f}s）")
            continue
        except Exception as e:  # noqa: BLE001 —— 发现失败只是"这个 server 不可用"
            err = errors.describe_exception(e, f"（连接 {s['id']}）")
            logger.warning(f"[mcp_ext] server={s['id']} 发现失败: {e}")
        # 🔴 失败 ⇒ **不用陈旧缓存**（工具名/schema 变了之后照旧装配，调用必然失败，
        # 而且失败原因看起来像"工具出错"）。清掉，让它这一轮干脆不挂。
        with _lock:
            _CACHE.pop(s["id"], None)
            _CACHE[s["id"]] = _Entry(error=err)
        out[s["id"]] = err
    return out


def _kick_refresh() -> None:
    """请求路径上发现缓存冷/过期 ⇒ **后台**刷一次，这一次问答不等它。

    🔴 绝不在这里 await：`build_tools` 是同步的，且为一个第三方等几十秒
    会把「用户等一个答案」变成「用户等一个握手失败」。
    """
    global _refresh_task
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return  # 同步上下文（启动期、脚本）：留给调用方显式 refresh()
    if _refresh_task is not None and not _refresh_task.done():
        return
    try:
        _refresh_task = loop.create_task(refresh())
    except RuntimeError:  # pragma: no cover —— loop 正在关闭
        return


# ═══════════════════════════════════════════════════════════
#  适配成 ToolSpec（同步、只读缓存、绝不抛）
# ═══════════════════════════════════════════════════════════

def _tool_eligible(tcfg: dict) -> bool:
    """工具级的"显式同意"：**要勾上启用，还要表态数据出境口径**（不表态不装配）。"""
    if tcfg.get("enabled") is not True:
        return False
    return tcfg.get("data_egress") in DATA_EGRESS


def external_specs(tenant_id: str, ctx=None) -> list:
    """本租户这一轮可用的**外部**工具。🔴 同步、只读缓存、**绝不抛**。

    它是 `build_tools` 的一部分，所以这里任何异常都等于"整轮 agent 500"——
    而这恰恰是本方案明确不允许的（外部工具只是**增强**，不是唯一路径）。
    """
    from ..agent.registry import ToolSpec

    specs: list = []
    try:
        # 🔴 顺序有意：**先**查租户开关。它是进程内 TTL 缓存（`utils/tenant_mcp_ext.py`），
        # 而 `load_config` 每次都要查一次库。绝大多数租户没开通外部工具，
        # 先问它 ⇒ 热路径上一个多余查询都不产生。
        # 平台级开关与租户级开关是**两道**：平台开了不等于给每个空间开通。
        # 租户开关的默认值是「关」（缺键 = 未开通），见 utils/tenant_mcp_ext.py。
        if not mcp_ext_enabled(tenant_id):
            return []
        cfg = config_store.load_config()
        if not cfg["enabled"]:
            return []
        # 🔴 P1 硬配额（按空间）：今日额度用尽 ⇒ 一个外部工具都不挂。
        # 形状与"没开通"完全一致（都是 `return []`），所以 `empty_toolset_reason`
        # 必须能分辨这两者 —— 否则管理员看到的是"没开通"而真相是"超额了"。
        # ⚠️ fail-open（读库失败按有额度处理），见 `usage` 模块 docstring。
        if not usage.within(tenant_id):
            metrics.record_quota_denied(tenant_id)
            return []
        entries = _entries()
        allowlist = cfg["internal_host_allowlist"]
        # 🔴 空间侧按能力包的闸门（D11）：**循环外读一次**（有 45s TTL 缓存，
        # 但没必要每个包读一次）。`skill_key` 与写入侧**同一个实现** ——
        # 一边拼 `/`、另一边拼别的分隔符的症状是「永远停用不掉、且不报错」。
        # ⚠️ 这是**停用表**（列出来的不挂，没列出来的全挂），**不是白名单** ——
        # 变量名带 `disabled`，别照 `skills` 的老读法把它改成 `not in`（静默全关）。
        space_disabled = mcp_ext_disabled_skills(tenant_id)
        stale = False
        for s in cfg["servers"]:
            if not s["enabled"]:
                continue
            # 🔴 P1 熔断：该 server 正在跳闸 ⇒ 这一轮不挂它（**其余 server 不受影响**）
            if breaker.is_open(s["id"]):
                continue
            # 🔴 P1 per-server 配额：同样只停**这一个**（防一个坏 server 吃光整个空间的额度）
            if not usage.server_within(tenant_id, s["id"]):
                continue
            entry = entries.get(s["id"])
            if entry is None or not entry.fresh():
                stale = True
                continue
            # 远端发现结果**降为查找表**：装配的驱动是能力包，不是远端工具表。
            # 这不只是"换个顺序"——远端**新增**一个工具不再自动变成可调工具
            # （否则第三方可以自己决定给我们加工具面），而"一个远端工具封装 N 个包"
            # 才成为可能（D1）。
            by_remote = {t["name"]: t for t in entry.tools}
            # 🔴 点用即合成（`skills_of`，不是 `s["skills"]`）：测试夹具与
            # 手改过的库值都可能没有这个键，见 `config_store.skills_of` 的 docstring。
            for sk in config_store.skills_of(s):
                # 🔴 逐能力包 try：一个包配坏了**只少这一个工具**。
                # 没有这层的话，`t["schema"]` 这类异常会被最外层 `except` 吞掉 ⇒
                # **一个坏包让这个空间的全部外部工具下线**，而且没有任何线索指向它。
                try:
                    if not sk["enabled"]:
                        continue
                    if skill_key(s["id"], sk["id"]) in space_disabled:
                        continue        # 本空间**停用了**这个能力包（默认是全开）
                    tcfg = (s.get("tools") or {}).get(sk["tool"]) or {}
                    if not _tool_eligible(tcfg):
                        continue        # 🔴 准入层（D9）—— 一个字不改
                    t = by_remote.get(sk["tool"])
                    if t is None:
                        # 远端没有这个工具 ⇒ 不挂（**孤儿**）。
                        # 信号在管理面（`orphans_by_server` / `probe`），不在问答路径上。
                        continue
                    # 🔴 这里**不再**有只读判定（D24）。准入就是上面那几行：
                    # 平台开 + 服务开 + 空间开 + 空间**没停用**这个包 + 工具勾了启用
                    # + 表态了数据出境口径 —— 全是管理员的显式决定。
                    # `readonly` / `side_effect` 只作为标签往下传。
                    specs.append(ToolSpec(
                        name=tool_name(s["id"], sk["id"]),
                        description=_describe(s["id"], t, sk),
                        input_schema=t["schema"],
                        # 如实回显，**不是**装配条件
                        readonly=bool(t.get("readonly")),
                        side_effect=_side_effect(t),
                        handler=_make_handler(s, sk["tool"], allowlist, tenant_id),
                        # 🔴 地板（工具级 url_fields）+ 天花板（本包的 hosts 收窄）
                        pre_check=guard.make_pre_check(
                            s["id"], tcfg.get("url_fields"), allowlist, skill=sk),
                        post_process=postproc.make_post_process(sk),
                        untrusted_output=True,   # 🔴 远端返回不可控 ⇒ 交给循环层统一包不可信块
                        # 🆕 阶段 2：两个旗标从**能力包顶层**取（不是工具级）。
                        # ⚠️ 用 `.get` 且 `is True` 双保险：能力包 dict 的**两个生产者**
                        # （`_norm_skill` / `_skills_from_tools`）都显式写了这两个键，
                        # 但 `tests/test_mcp_ext_adapter.py` 那类夹具会喂**未经归一**的原始
                        # dict 进来 ⇒ 缺键是常态。缺键 = False = fail-closed，与旗标语义一致。
                        replayable=(sk.get("replayable") is True),
                        needs_approval=(sk.get("needs_approval") is True),
                    ))
                except Exception as e:  # noqa: BLE001 —— 只跳过这一个能力包
                    logger.warning(f"[mcp_ext] 跳过能力包 {s['id']}/{sk.get('id')}: {e}")
        if stale:
            _kick_refresh()
    except Exception as e:  # noqa: BLE001 —— 绝不因为外部工具让整轮 agent 失败
        logger.warning(f"[mcp_ext] 装配外部工具失败（本轮不挂外部工具）: {e}")
        return []
    return specs


# ═══════════════════════════════════════════════════════════
#  ⑥ 能力包：**不进 `status()`** 的两个信号
# ═══════════════════════════════════════════════════════════
#
# 🔴 这两个都**有意**不放进 `status()`：
#   ① `status()` 的键集合被 `tests/test_mcp_ext_status_keys.py` 钉死为**恰好 10 个**，
#      且它在 `empty_toolset_reason` 的**热路径**上；
#   ② 孤儿要遍历「全部 server × 缓存条目」，放进去等于**每问一次都算一遍**
#      —— 而绝大多数空间根本没用外部工具。
# ⇒ 都做成**单独调用**：孤儿走管理面（`orphans_by_server` / `probe`），
#   停用现状走工具集为空那一条解释路径（`skills_gate_summary`）。

def orphans_by_server() -> dict[str, list[dict]]:
    """`{server_id: [{skill_id, remote_tool}, ...]}` —— **孤儿能力包**。只列非空的。

    孤儿 = 能力包指向的远端工具在**最近一次成功的发现结果**里找不到。
    最常见的成因是对方把工具下架/改名了；另一个是管理员把 `tool` 写错了。

    🔴 **判据 = `entry is not None and not entry.error`，不是 `entry.fresh()`**：
    发现**失败**时 `refresh()` 会 `_CACHE.pop(sid)` 后写 `_Entry(error=err)`（`tools` 默认空）
    ⇒ 「发现失败不报孤儿」是**结构性的**，不需要额外判断。
    而 `fresh()` 要求 `bool(tools) and now < expire_at` ⇒ **陈旧但成功的条目恒为 False**
    ⇒ 拿它当闸门会让这个信号**几乎永远不出现**（管理员打开那一屏就是为了看它）。

    ⚠️ **已知副作用（接受）**：远端把工具**全删了** ⇒ `fresh()` 为假、而 `error` 为空 ⇒
    这里**照报**（`not entry.error` 成立，`tools` 是空表 ⇒ 所有包都是孤儿）。
    保守方向正确：宁可漏报，也不能把「远端挂了」误报成「你的工具被下架了」
    （管理员会去删一个本来正确的配置）。

    ⚠️ 只看 `enabled` 的服务：关掉的服务本来就不装配，报它的孤儿是噪声。
    🔴 **绝不抛**（管理面端点与 `probe` 都会调它）。
    """
    out: dict[str, list[dict]] = {}
    try:
        cfg = config_store.load_config(decrypt=False)
        entries = _entries()
        for s in cfg["servers"]:
            if not s.get("enabled"):
                continue
            entry = entries.get(s["id"])
            # 见 docstring：没有条目（冷缓存）/ 条目带错（发现失败）⇒ 不说话。
            if entry is None or entry.error:
                continue
            known = {t.get("name") for t in entry.tools}
            lost = [{"skill_id": sk["id"], "remote_tool": sk["tool"]}
                    for sk in config_store.skills_of(s) if sk["tool"] not in known]
            if lost:
                out[s["id"]] = lost
    except Exception as e:  # noqa: BLE001 —— 这是"锦上添花"的信号，绝不致命
        logger.warning(f"[mcp_ext] 统计孤儿能力包失败: {e}")
        return {}
    return out


def skills_gate_summary(tenant_id: str) -> tuple[int, int]:
    """`(平台可用的能力包数, 本空间实际还装得上的包数)`。**绝不抛**（失败返回 `(0, 0)`）。

    给 `empty_toolset_reason` 的**全部停用**那一支用：⑥ 的闸门是**停用表**
    （`mcp_ext.disabled_skills`，缺键 = 全开），所以这一支**只有一种触发方式** ——
    管理员把平台当前可用的包**一个不剩地全停用了**，表现为"什么都没有"
    （与"没开通""发现失败"完全同形 ⇒ 必须有一支专门说人话）。

    🔴 **"还装得上"要取差集**，不是数一数平台有几个包减去空间里存了几个键：
    停用表里可能留着**指向已删除能力包**的陈旧键（那样算出来偏小，于是这一支不触发，
    而实际一个包都装不上 —— 用户看到的还是"什么都没有"）。差集才是**真的装得上几个**。
    ⚠️ 那批陈旧键在这里**天然无害**：`skill_key` 不在 `avail` 里 ⇒ 减法对它无操作，
    不需要额外过滤（也别"顺手"给停用表做一次存在性清洗 —— 那只会在平台侧包被临时
    关掉时把用户的选择删掉）。

    ⚠️ 只统计**启用中**的服务与**启用中**的包：关掉的不可能被装配，
    把它们算进"平台现有 N 个可用"会让上面的文案承诺一个不存在的选项。
    返回 `(0, 0)` 时调用方**不触发**那一支（而不是说"平台配了 0 个包，你全停了"
    —— 那种情况落到底部的兜底文案才是对的）。
    """
    try:
        cfg = config_store.load_config(decrypt=False)
        avail = set()
        for s in cfg["servers"]:
            if not s.get("enabled"):
                continue
            for sk in config_store.skills_of(s):
                if sk.get("enabled"):
                    avail.add(skill_key(s["id"], sk["id"]))
        return len(avail), len(avail - mcp_ext_disabled_skills(tenant_id))
    except Exception as e:  # noqa: BLE001 —— 解释现状失败不该让问答失败
        logger.warning(f"[mcp_ext] 统计能力包开通现状失败: {e}")
        return 0, 0


#: 说明被截断时追加的尾巴。🔴 **必须让模型看出来"这里被截了"** —— 说明是外部工具
#: **唯一**的发现面，一段静默变短的说明会让模型以为自己已经读全了，于是按残缺的语义选工具。
_DESC_CUT = "……（说明过长，平台已截断）"


def _cap_desc(body: str) -> str:
    """说明的字符上限，见 `config.py::mcp_ext_description_max`（那里有完整的成本账）。

    🔴 **只截 body，绝不截 head**（调用方负责拼 head）：头部回显的是
    `server_id / 远端工具名`，⑥ 起工具名已经是能力包 id、远端名不再出现在名字里
    ⇒ 头部是排障时**唯一**能把"模型调的是哪个包"对上远端日志的线索。
    ⇒ head 本身超限（极端：远端工具名极长）时结果会略超上限，这是**有意**的取舍。

    ⚠️ 下限 80 字符是防呆：配置写成 0/负数时**不是**"不限"，而是"最短可用的说明"
    （见 config.py 里那条 ⛔ 注释）—— 这个口子放开是静默的成本泄漏，不许用 0 关闸。
    """
    limit = max(80, int(settings.mcp_ext_description_max or 0))
    body = str(body or "")
    if len(body) <= limit:
        return body
    logger.warning(f"[mcp_ext] 工具说明过长（{len(body)} > {limit} 字符），已截断 —— "
                   f"说明同时进 schema 与目录、每个字付两次，请让管理员把说明改短")
    return body[:limit] + _DESC_CUT


def _describe(server_id: str, tool: dict, skill: dict | None = None) -> str:
    """给模型的描述。⚠️ **不含任何租户内容**（同 ③ §6.6 那条）。

    `description` 是外部工具**唯一的发现面**（`registry.py` 的注释：模型完全据此
    决定用不用、用哪个）⇒ 要写"什么时候该用我"，不是写实现。

    🔴 ⑥ 起**远端工具名不再出现在工具名里**（名字是能力包 id）⇒ 排障必须能在
    描述里看到它到底封装的是哪个远端工具，所以头部带上 `server_id / 远端名`。

    说明文字的优先级：**能力包写的 > 远端给的**。
    ⚠️ 能力包没写说明时**回落远端**、而不是拒绝装配 —— 拿"管理员有没有写文案"
    当准入门槛是错的（D24 那条教训：只读标记也不该当准入条件）。

    🆕 **两个来源都受 `mcp_ext_description_max` 约束**（不区别对待）：远端那份我们控制不了，
    能力包那份是管理员在 textarea 里写的 —— 后者同样没有天然上限，不夹住等于把每轮成本
    交给一个输入框。截断只作用于 body，head 永不截（见 `_cap_desc`）。
    """
    remote = tool.get("name") or ""
    head = f"【外部工具：{server_id} / {remote}】"
    name = (skill or {}).get("name") or ""
    if name:
        head += f"「{name}」"
    body = (skill or {}).get("description") or tool.get("description") or ""
    if not body:
        body = f"平台外接入的工具 {remote}（对方未提供说明，谨慎使用）。"
    return f"{head}{_cap_desc(body)}"


def _make_handler(server: dict, remote_name: str, allowlist, tenant_id: str):
    """造这个工具的执行闭包。🔴 每次调用**新建一条连接**（D10）。

    「一次工具调用一个连接」是有意的：进程级长驻连接池会带来
    ① 跨租户复用（越权面）② 对一个长期持有凭据 ③ 半死连接的状态管理。
    这次调用一条连接之后，**"不同租户不能共用同一个 MCP 会话"这条约束不需要实现 —— 没有那个对象**。

    🔴 **`tenant_id` 靠闭包捕获**（不是从 `ctx` 读）：调用配额是**按空间**的，
    而 `ctx` 是工具层的通用上下文，没必要让记账依赖它的形状。
    这也让"这个工具属于哪个空间"在装配那一刻就钉死 —— 与 `ToolSpec` 本来就是
    per-tenant 构造的事实一致。

    ## 🔴 记账的两处结构性约束（P1）

    1. **`except BaseException`，不是 `except Exception`。**
       `agent/loop.py:367` 用 `asyncio.wait_for(..., agent_tool_mcp_timeout)` 包着本次调用，
       30s 一到**本函数内部收到的是 `CancelledError`（BaseException）** ——
       `except Exception` 接不住 ⇒ 超时这一最常见的故障**永远不跳闸**。
       ⚠️ **只有熔断漏**：`finally` 在取消传播时**照样执行**，所以配额仍然记（`ok=False`）。
       实测过（本仓铁律：变异验证）——别把这条读成"两个都漏"。
       ⚠️ 且 `CancelledError` 必须**原样重抛**（不能翻成 RuntimeError），
       否则 `wait_for` 的取消语义被破坏。
    2. **`usage.record` 放 `finally`、熔断判定放 `except`。**
       配额是「调用量」口径 ⇒ 成功失败都记；熔断是「要不要暂停它」⇒ **只记暂时性故障**
       （`errors.is_transient`）。
    """
    async def _handler(args: dict, ctx) -> str:
        from mcp.client.session import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        # 🔴 连接前**再查一次**面 1：配置可能在写入之后被绕过 API 直接改库，
        # DNS 也可能已经变了。装配时查过不等于现在安全。
        reason = guard.check_url(server["url"], allowlist)
        if reason:
            logger.warning(f"[mcp_ext] 连接前拦截 server={server['id']}: {reason}")
            # 🔴 这一支**在记账区之外**：压根没拨号出去 ⇒ 不计熔断、不计配额。
            # 记了就成"安全闸门在吃配额"—— 管理员会发现额度被一堆从未发生的调用耗尽。
            raise RuntimeError(f"外部服务地址被安全策略拒绝：{reason}")

        # 🆕 并发隔离（D14 / §7.2）：占一个名额，拿不到就抛 `BulkheadFull`。
        # 🔴 **必须在下面 `try` 之外**（与上面那条 guard 同一口径）—— 排队失败时
        #    **对方从未收到请求** ⇒ 不进记账区：不计熔断、不计配额、`elapsed` 也不含排队时间。
        #    挪进 `try` 里的症状是「本平台主动拒绝」被记成「外部服务失败」，
        #    攒够阈值就把一个完全健康的 server 熔断掉（而熔断波及整个空间）。
        # ⚠️ 它也是**唯一**可能在 `t0` 之前抛的一行，所以 `slot` 一旦绑定，
        #    下面那个 `finally` 必然已经可达（不存在"没拿到名额却要还"的路径）。
        slot = await bulkhead.acquire(tenant_id)

        sid = server["id"]
        t0 = time.monotonic()
        # 🔴 三档结果由**唯一**一个变量收口，`finally` 才能记对：
        # 在 `finally` 里读"此刻 ok 是不是 True"这种写法必然错（try 块正常结束时
        # 后面的赋值还没跑），一次成功会被记成失败。
        outcome = "transport_error"
        try:
            try:
                async with build_client(server) as client:
                    async with streamable_http_client(server["url"], http_client=client) as (read, write):
                        async with ClientSession(
                            read, write,
                            read_timeout_seconds=float(settings.mcp_ext_read_timeout),
                        ) as session:
                            await _negotiate(session)
                            res = await session.call_tool(
                                remote_name, args or {},
                                read_timeout_seconds=float(settings.mcp_ext_read_timeout),
                            )
            except BaseException as e:  # noqa: BLE001 —— 🔴 BaseException：见 docstring 第 1 条
                # 🆕 阶段 2 暂停旁路：**平台主动中断不是外部服务的故障**。
                # 🔴 必须排在下面 `is_transient` 之前 —— 那一条认 `CancelledError`
                # 为「暂时性故障」（为了超时能跳闸），于是用户每点一次「暂停」都会
                # 给这个外部服务记一次失败（攒够阈值就熔断，而熔断**波及整个空间**），
                # 同时在 `finally` 里被扣一次配额。见 `agent/control.py` 文件头。
                # ⚠️ 判据取 `.hit`（引用共享对象的属性）而不是「装没装信号」：
                # 后者为真时**真故障的取消**也会被误放过去。
                if isinstance(e, asyncio.CancelledError) and _pause_hit():
                    outcome = "paused"
                    raise       # 原样重抛（下面是同一个语义），只是不再走记账
                # 🔴 **只把暂时性故障计进熔断**。确定性失败（401/403、响应过大、
                # 配置错）计进去会让"凭据过期"伪装成"服务挂了"，把管理员引向第三方的日志。
                transient = errors.is_transient(e)
                if transient:
                    breaker.mark_failure(sid)
                outcome = "transport_error" if transient else "remote_error"
                if isinstance(e, asyncio.CancelledError):
                    # 🔴 原样重抛，**不翻成 RuntimeError** —— 上层的 `wait_for` 依赖这个语义。
                    raise
                # 其余翻成**模型看得懂**的一句话再上抛
                raise RuntimeError(errors.describe_exception(e, remote_name)) from e

            # 走到这里 = 传输通了 ⇒ 熔断清零。
            # ⚠️ 在 `is_error` 判定**之前**：业务错误也是"对方正常应答"，
            # 不该让一个老是返回业务错的工具把服务判成挂了（见 `errors.is_transient`）。
            breaker.mark_success(sid)

            text, is_error = _format_result(res)
            if is_error:
                # 🔴 必须**显式读 `is_error`**，不能"有 content 就算成功"。
                # ⚠️ 业务错误**不跳闸**，但**照常计入调用配额**（配额是调用量口径）。
                outcome = "remote_error"
                return (f"外部工具 {remote_name} 返回了错误：\n{text}\n"
                        "⚠️ 这是**对方服务**的报错，不是本平台数据的结论。")
            outcome = "ok"
            return text
        finally:
            # 🆕 还名额 —— 🔴 **必须是 `finally` 的第一句**，两个理由：
            # ① 放进下面 `if outcome != "paused":` 里 ⇒ **暂停路径漏还**
            #    （暂停恰恰是最容易连续发生的操作，点几次就把上限吃光了）；
            # ② 放到那两个 `record` 之后 ⇒ 它们虽然契约"绝不抛"，但 `usage.record`
            #    是在异步函数里做**同步 DB 提交**，万一抛了名额就**永久**丢一个。
            # ⛔ 仍然绝不加 `return`（见下面对 `paused` 的明文禁令）。
            bulkhead.release(slot)
            # 🔴 成功失败都记（配额是「调用量」口径，不是「成功率」口径）。
            # 两个 record 都**自己绝不抛** —— 记账失败绝不能让调用结果丢失。
            # 🆕 唯一的例外：`paused`（平台主动中断，上面那条旁路设的）。
            # 一次**从未跑完**的调用不该计入调用量 —— 否则「用户点暂停」这种行为
            # 会变成一种消耗额度的方式。它也不算失败（不计熔断，上面已分流）。
            # 🔴 **这里绝不能写成 `if outcome == "paused": return`** ——
            # `finally` 里的 `return` 会把正在往上走的 `raise CancelledError`
            # **整个吞掉**：暂停变成了「静默成功」，而上面那句「原样重抛」失效。
            # 条件是**反向**的，为的就是不改变控制流。
            if outcome != "paused":
                elapsed = time.monotonic() - t0
                metrics.record_call(tenant_id, sid, outcome, elapsed)
                # ⚠️ **1:N 的已知缺口（留给 P1，本批不动表）**：这里记的是 `remote_name`
                # （远端工具名），而 ⑥ 起一个远端工具可以被**多个能力包**封装 ⇒ 用量行
                # **分不清是哪个包调的**。挂上来的工具名是 `skill_id`，两者不同名。
                # 归因要靠表上加一列（`mcp_ext_calls` 加 `skill_id`）才有落点，
                # 而本批的配额/熔断口径全都按 **server** 聚合（`usage`/`breaker` 的键都是 sid）
                # ⇒ 加这一列**不改任何判定**，纯粹是记账精度 ⇒ 排到 P1 与表结构一起做。
                usage.record(tenant_id, sid, remote_name, ok=(outcome == "ok"),
                             elapsed_ms=int(elapsed * 1000))

    return _handler


def _pause_hit() -> bool:
    """这次取消是不是**平台主动暂停/终止**发起的（见 `_handler` 的暂停旁路）。

    🔴 **必须函数内懒导入**（与 `external_specs` 里那行
    `from ..agent.registry import ToolSpec` 同一先例）：模块顶层 import
    `agent.control` 会引入 `agent ↔ mcp_ext` 的 import 环。

    ⚠️ **任何异常都返回 `False`（= 当成真故障处理）**：这里是故障判定路径，
    认不出来就必须按原来的口径走（记熔断、扣配额）—— 反过来会把真故障静默吞掉。
    """
    try:
        from ..agent.control import pause_hit

        return pause_hit()
    except Exception:  # noqa: BLE001 —— 见 docstring
        return False


def _format_result(res) -> tuple[str, bool]:
    """`CallToolResult` → 给模型看的文本。

    🔴 **只有 `TextContent` 进模型上下文。** `Image` / `Audio` / `EmbeddedResource` /
    `ResourceLink` 含**二进制**：塞进 prompt 既爆上下文又是注入面 ⇒
    只回一句"该工具返回了一份<类型>内容，未纳入上下文"。
    """
    # 🔴 `call_tool` 的返回类型是联合体，还可能是 `InputRequiredResult`
    # （远端要"问你一个问题"才肯继续 —— 新一代协议把它做成了正常返回，不是错误）。
    # 本平台**不声明 elicitation 能力**（不传回调），所以无法应答。
    # 不处理它的话，下面按 CallToolResult 读会得到"没有可读文本内容 + is_error=False"
    # ⇒ 模型会以为"这个工具成功返回了空结果"，而事实是它**从未执行**。
    if getattr(res, "input_requests", None) is not None or \
            getattr(res, "result_type", None) == "input_required":
        return ("该外部工具要求先回答它的问题才肯执行，而本平台不支持这种交互式工具，"
                "本次**未产生任何结果**。请改用别的工具，或如实告知用户该能力不可用。", True)

    is_error = getattr(res, "is_error", False) is True
    parts: list[str] = []
    skipped: list[str] = []

    structured = getattr(res, "structured_content", None)
    if structured is not None:
        try:
            parts.append(json.dumps(structured, ensure_ascii=False))
        except (TypeError, ValueError):
            skipped.append("结构化内容（无法序列化）")

    for block in (getattr(res, "content", None) or []):
        btype = getattr(block, "type", None) or type(block).__name__
        if btype == "text":
            text = getattr(block, "text", None)
            if isinstance(text, str) and text:
                parts.append(text)
        else:
            skipped.append(str(btype))

    if not parts:
        body = "（该工具没有返回可读文本内容）"
    else:
        body = "\n\n".join(parts)
    if skipped:
        body += ("\n\n（该工具还返回了 " + "、".join(sorted(set(skipped))) +
                 " 类型的内容，含二进制，**未纳入上下文**。）")
    return body, is_error


# ═══════════════════════════════════════════════════════════
#  管理面：探针（配完就能看到"到底有哪些工具、为什么不能用"）
# ═══════════════════════════════════════════════════════════

async def probe(server: dict) -> dict:
    """连一次并给出**逐个工具的可用性判决**（不回显任何凭据）。

    这是"配了但用不了"时唯一能自助排障的入口 —— 否则管理员看到的永远是
    「没有可用的工具」（设计稿 §7.5 同一条）。

    🔴 ⑥ 起多回一个 `orphans`（`[{skill_id, remote_tool}]`）：**"我的能力包怎么不见了"
    只有在这一屏能自助查到**。它**用本次发现的结果**算，不是查缓存 ——
    管理员点"重新检测"的**全部意义**就是"以现在这一刻为准"，
    拿缓存算会让刚修好的孤儿继续显示为孤儿（"我明明刚检测过"）。
    ⚠️ **四个出口都带这个键**（三个失败出口给 `[]`）：形状统一，前端不必判键存在。
    `tools` 数组**一个字不动**（既有探针用例与那一屏的渲染都靠它）。
    """
    url_reason = guard.check_url(server.get("url") or "", _probe_allowlist(server))
    if url_reason:
        return {"ok": False, "error": url_reason, "tools": [], "orphans": []}
    if server.get("crypt_failed"):
        return {"ok": False, "error": "凭据解密失败（换过 jwt_secret？）",
                "tools": [], "orphans": []}
    try:
        tools, ttl = await _discover_once(server)
    except Exception as e:  # noqa: BLE001 —— 探针的失败也要给人看，不是 500
        return {"ok": False, "error": errors.describe_exception(e, server.get("id") or ""),
                "tools": [], "orphans": []}

    cfg_tools = server.get("tools") or {}
    out = []
    for t in tools:
        tcfg = cfg_tools.get(t["name"]) or {}
        # ⚠️ 只读**不再是装配条件**（D24）⇒ 它从这里的原因里挪到了 `note`：
        # 装不装只看 `_tool_eligible`，只读只是给管理员看的提醒。
        reason = None
        if not _tool_eligible(tcfg):
            reason = "本平台未启用该工具（需勾选启用并声明数据出境口径）"
        out.append({
            "name": t["name"],
            "description": t["description"],
            "readonly": t["readonly"],
            "side_effect": _side_effect(t),
            "eligible": reason is None,
            "reason": reason,
            "note": _side_effect_note(t),
            # 🔴 ⑥：把这个远端工具的**入参 schema** 一并回给管理面 —— 能力包的「入参规矩」
            # 是按**参数名**写的，而参数名只有对方知道。不给的话管理员只能靠猜，
            # 猜错的症状是**那条规矩永远不生效**（`guard` 里 `rules` 的键对不上任何入参），
            # 且不报错、不记日志：全屏都是绿的，规矩却是死的。
            # ⚠️ **只做提示、不做闸门**：这屏拿到的 schema 是**这一刻**的快照，
            # 对方随时会改；而规则也可能是在**没检测过**的服务上写的（或包指向的是孤儿工具）
            # ⇒ 前端只能拿它做「这个参数名不在对方的清单里」的提醒，
            # 绝不据此拒绝保存（D24 的教训：拿对方的表达意愿当准入门槛是错的）。
            "input_schema": t.get("schema") or {},
        })
    # 孤儿：用**本次**发现的结果算（见 docstring）。`skills_of` 是"点用即合成"的纯函数，
    # 所以老形状的服务（只有 `tools` 没有 `skills`）在这一屏同样能算出孤儿 ——
    # 而老形状的合成包**不可能**是孤儿（id 就是远端工具名，合成源就是远端工具表）。
    known = {t.get("name") for t in tools}
    orphans = [{"skill_id": sk["id"], "remote_tool": sk["tool"]}
               for sk in config_store.skills_of(server) if sk["tool"] not in known]
    return {"ok": True, "error": "", "tools": out, "orphans": orphans,
            "ttl_seconds": int(ttl)}


def _side_effect_note(t: dict) -> str:
    """给管理员的一句副作用提醒。**空串 = 无需提醒。**

    🔴 **只有 `write` 才给句子**（`read` / `unknown` 都返回空）：
    这是三态里唯一**值得信**的那一个 —— 它是逆着对方自己利益说出来的话
    （说自己不友好 = 被拒装 = 白接入），所以值得单独提一句。
    而 `unknown` 只是"对方什么都没说"，标签栏已经如实写了「未声明」，
    再在**每一条**工具上都刷一句警告，只会把上面那句真警告淹掉。
    """
    if _side_effect(t) == "write":
        return "⚠️ 对方自己把这个工具标为非只读/破坏性 —— 调用它可能在对方系统里产生副作用。"
    return ""


def _probe_allowlist(server: dict) -> list[str]:
    """探针没带白名单时，从库里读一次（探针只做校验提示，不改变已存配置）。"""
    allow = server.get("internal_host_allowlist")
    if isinstance(allow, list):
        return allow
    return config_store.load_config(decrypt=False)["internal_host_allowlist"]
