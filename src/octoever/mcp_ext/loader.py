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
from ..utils.tenant_mcp_ext import mcp_ext_enabled
from . import PREFIX, config_store, errors, guard
from .config_store import DATA_EGRESS

logger = logging.getLogger(__name__)

#: 工具名总长上限。模型侧的 tool name 有长度限制，且超长名会让模型更难选对。
_NAME_MAX = 64

#: server_id 与远端工具名之间的分隔符。
#: ⚠️ 不是 `PREFIX`（`PREFIX` 已经自带尾部的 `__`，那个是给**判定前缀**用的）
#: —— 拼错的表现是 `mcp__srvmcp__q` 这种名字，能跑但难看且与前缀判定语义纠缠。
_SEP = "__"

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


def tool_name(server_id: str, remote_name: str) -> str:
    """拼最终工具名：`mcp__<server_id>__<remote_name>`。**唯一实现**（别在别处再拼一次）。"""
    return f"{PREFIX}{server_id}{_SEP}{remote_name}"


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


def status() -> dict:
    """给 `empty_toolset_reason` / 管理面用的现状快照（只读缓存，不触发任何 I/O）。"""
    cfg = config_store.load_config(decrypt=False)
    entries = _entries()
    ready = 0
    for s in cfg["servers"]:
        if s["enabled"] and (entries.get(s["id"]) or _Entry()).fresh():
            ready += 1
    return {
        "platform_enabled": cfg["enabled"],
        "servers_configured": len(cfg["servers"]),
        "servers_ready": ready,
        "discovered": sum(len(e.tools) for e in entries.values()),
        "last_error": next((e.error for e in entries.values() if e.error), ""),
    }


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
        entries = _entries()
        allowlist = cfg["internal_host_allowlist"]
        stale = False
        for s in cfg["servers"]:
            if not s["enabled"]:
                continue
            entry = entries.get(s["id"])
            if entry is None or not entry.fresh():
                stale = True
                continue
            for t in entry.tools:
                tcfg = (s.get("tools") or {}).get(t["name"]) or {}
                if not _tool_eligible(tcfg):
                    continue
                # 🔴 这里**不再**有只读判定（D24）。准入就上面这一行：
                # 平台开 + 服务开 + 空间开 + 工具勾了启用 + 表态了数据出境口径 ——
                # 五条全是管理员的显式决定。`readonly` / `side_effect` 只作为标签
                # 往下传（管理面用它提醒"这个对方自己标成了写操作"）。
                specs.append(ToolSpec(
                    name=tool_name(s["id"], t["name"]),
                    description=_describe(s["id"], t),
                    input_schema=t["schema"],
                    # 如实回显，**不是**装配条件
                    readonly=bool(t.get("readonly")),
                    side_effect=_side_effect(t),
                    handler=_make_handler(s, t["name"], allowlist),
                    pre_check=guard.make_pre_check(
                        s["id"], tcfg.get("url_fields"), allowlist),
                    untrusted_output=True,   # 🔴 远端返回不可控 ⇒ 交给循环层统一包不可信块
                ))
        if stale:
            _kick_refresh()
    except Exception as e:  # noqa: BLE001 —— 绝不因为外部工具让整轮 agent 失败
        logger.warning(f"[mcp_ext] 装配外部工具失败（本轮不挂外部工具）: {e}")
        return []
    return specs


def _describe(server_id: str, tool: dict) -> str:
    """给模型的描述。⚠️ **不含任何租户内容**（同 ③ §6.6 那条）。

    `description` 是外部工具**唯一的发现面**（`registry.py` 的注释：模型完全据此
    决定用不用、用哪个）⇒ 要写"什么时候该用我"，不是写实现。
    """
    head = f"【外部工具：{server_id}】"
    body = tool.get("description") or ""
    if not body:
        body = f"平台外接入的工具 {tool['name']}（对方未提供说明，谨慎使用）。"
    return f"{head}{body}"


def _make_handler(server: dict, remote_name: str, allowlist):
    """造这个工具的执行闭包。🔴 每次调用**新建一条连接**（D10）。

    「一次工具调用一个连接」是有意的：进程级长驻连接池会带来
    ① 跨租户复用（越权面）② 对一个第三方长期持有凭据 ③ 半死连接的状态管理。
    这次调用一条连接之后，**"不同租户不能共用同一个 MCP 会话"这条约束不需要实现 —— 没有那个对象**。
    """
    async def _handler(args: dict, ctx) -> str:
        from mcp.client.session import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        # 🔴 连接前**再查一次**面 1：配置可能在写入之后被绕过 API 直接改库，
        # DNS 也可能已经变了。装配时查过不等于现在安全。
        reason = guard.check_url(server["url"], allowlist)
        if reason:
            logger.warning(f"[mcp_ext] 连接前拦截 server={server['id']}: {reason}")
            raise RuntimeError(f"外部服务地址被安全策略拒绝：{reason}")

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
        except Exception as e:  # noqa: BLE001 —— 翻成**模型看得懂**的一句话再上抛
            raise RuntimeError(errors.describe_exception(e, remote_name)) from e

        text, is_error = _format_result(res)
        if is_error:
            # 🔴 必须**显式读 `is_error`**，不能"有 content 就算成功"。
            return (f"外部工具 {remote_name} 返回了错误：\n{text}\n"
                    "⚠️ 这是**对方服务**的报错，不是本平台数据的结论。")
        return text

    return _handler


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
    """
    url_reason = guard.check_url(server.get("url") or "", _probe_allowlist(server))
    if url_reason:
        return {"ok": False, "error": url_reason, "tools": []}
    if server.get("crypt_failed"):
        return {"ok": False, "error": "凭据解密失败（换过 jwt_secret？）", "tools": []}
    try:
        tools, ttl = await _discover_once(server)
    except Exception as e:  # noqa: BLE001 —— 探针的失败也要给人看，不是 500
        return {"ok": False, "error": errors.describe_exception(e, server.get("id") or ""),
                "tools": []}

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
        })
    return {"ok": True, "error": "", "tools": out, "ttl_seconds": int(ttl)}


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
