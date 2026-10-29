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

🔄 **2026-10-05：加了「启动预热」（`prewarm`，第三处）。** 原先这里写的是"没有启动预热、
实现时**有意去掉**"，理由是那要求启动时**无条件**向配置里的第三方拨号，而当时**没有
测试期隔离手段** ⇒ 每一次 `TestClient(app)` 进 lifespan 都会真的外呼一次，而配置是全局、
跨测试残留的。**那个前提现在解决了**：`settings.mcp_ext_prewarm` 这个可关开关 + `tests/conftest.py`
的 session 级 fixture 置 `False`（与它重定向 `meta_database_url` 同一个先例）。
而代价那一面也变了：没有预热时，重启后**第一次**打开左栏「外部能力包」，每个包都挂
`orphan_unknown`，界面说"要平台管理员点一次检测"，**几秒后却自己就好** —— 写成了假因果。
⇒ 改为预热（`prewarm()`），并把"撞上了"那一半交给前端有界重读兜底。

## 🔴 三道降级，一层都不能抛

配置读不出 → 未启用；发现失败 → **不用陈旧缓存**、不挂（工具名/schema 变了之后照旧装配
= 调用必然失败，而且失败原因看起来像"工具出错"，比不挂更糟）；
连接失败 → 该工具这一轮失败、其余工具照跑（`_run_one_tool` 的契约）。
**任何情况下 `build_tools` 都必须返回一个可用的列表。**
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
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
    parse_skill_key,
    postproc,
    skill_key,
    tool_name,
    usage,
)
# ⚠️ 这里**不再** import `DATA_EGRESS`（2026-10-01）：全文件唯一的消费者是 `_tool_blockers`
# 里那一支 `egress_unset` 判定，已退役。⛔ 别为了"以后可能用得上"留着 —— 一个没人用的
# 常量 import 会让下一个人以为准入口径还在这里判。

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
    与 `agent_total_timeout` 的关系换过两回：240 时代 SDK 那侧**更大**，2026-09-28 两者
    都调成 300 ⇒ **相等**，🔄 2026-10-02 整轮预算抬到 750 ⇒ SDK 那侧**又变回更小**
    （只占四成）。**但这条提醒一个字没变**：不自建的话，一个挂死的第三方**一次读**
    就能把预算啃掉一大块，用户等到点最后拿到一个"什么都没查到"的答案。
    ⚠️ 读超时的语义是「**每次读**」，不是总耗时 —— 所以"更小"也不等于安全，
    它是**每一轮**都能啃一次。
    ⚠️ 本函数自己给的是 `mcp_ext_read_timeout`（默认 60s），不是 `agent_tool_mcp_timeout`
    （那个是平台工具那一层的档），两者**刻意分开**。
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


def _transport_of(server: dict) -> str:
    """这条服务用哪种传输。**缺键 ⇒ `"http"`**（⛔ 绝不"缺键 ⇒ stdio"）。

    ⚠️ 这是**第二个**判这个键的地方（第一处是 `config_store._norm_server`）：那边管
    "库里的值能不能用"（不认识就丢整条），这边管"运行时按哪条路装配"（不认识当 http）。
    两处都判是**故意**的 —— 少了这边，一个直调 `external_specs`（不经 `_norm_server`）
    的调用方喂进来的裸 dict 会让每条服务都走 stdio 分支。
    """
    t = server.get("transport")
    return t if t in config_store.TRANSPORTS else "http"


def _url_gate(server: dict, allowlist) -> str | None:
    """面 1（SSRF 闸门）的**唯一**收口。返回拒绝理由；通过 ⇒ `None`。

    🔴 **stdio 一律跳过**（直接返回 `None`）。这不是"放宽闸门"，是**这道闸门回答的
    问题对 stdio 不成立**：`check_url` 判的是「**我们**能不能拨这个地址」，而 stdio
    条目的 `url` 恒为空串 ⇒ `check_url("")` 会返回「地址为空」，于是**每一次调用都被拦**，
    而且是"安全策略拒绝"这种吓人的说法。

    子进程**自己**的出站因此**没有闸门**（它看不见 `is_internal_host` 的白名单）
    —— 这是本批**有意接受、并已记账**的缺口（见设计稿缺口清单第 1 条），
    缓解手段是部署侧网络策略。
    ⚠️ 但**入参**那道 `url_fields` pre_check **照旧生效**（它在 `external_specs`
    装配期编译进 `ToolSpec`，与 `server["url"]` 无关）：一个 stdio server 完全可能
    代打内网 HTTP，那正是"模型给的参数指向哪里"该管的事。
    """
    if _transport_of(server) == "stdio":
        return None
    return guard.check_url(server.get("url") or "", allowlist)


def _stdio_home(server: dict, platform_env: dict | None = None) -> str:
    """stdio 子进程的 HOME：平台默认 → 管理员在界面上声明的 `HOME` **覆盖**。

    🔴 `_stdio_params`（真起进程）与 `_stdio_uv_cache`（自愈时清缓存）**必须**共用这一份
    取值顺序。各写一遍的失效形状是「清掉了另一个目录」—— 清完什么都没变、日志全绿。
    """
    env = platform_env
    if env is None:
        env = {k: v for k, v in (getattr(settings, "mcp_ext_stdio_env", None) or {}).items()
               if isinstance(k, str) and isinstance(v, str)}
    home = env.get("HOME") or os.path.join(tempfile.gettempdir(), "octoever-mcp-home")
    admin_home = (server.get("env") or {}).get("HOME")
    if isinstance(admin_home, str) and admin_home.strip():
        home = admin_home
    return home


def _stdio_params(server: dict):
    """把一条 stdio 服务翻成 SDK 的 `StdioServerParameters`。

    ## 🔴 环境变量裁剪（本批最重要的一条控制）

    SDK 内部做的是 `get_default_environment() | (server.env or {})`：POSIX 上那份
    默认表**只有** `HOME / LOGNAME / PATH / SHELL / TERM / USER`，`os.environ`
    **一个字都不进**。这条必须维持 —— 平台自己的 `.env` 里有 `DATABASE_URL`、
    `JWT_SECRET`、`OPENAI_API_KEY`、`SMTP_PASSWORD`，而本仓今天**所有**其它运行期
    子进程（爬虫的 playwright 等）都是继承整份 `os.environ` 的。
    子进程最终能看到的 = SDK 那 6 个 ∪ 平台默认（`mcp_ext_stdio_env`）
    ∪ 管理员在界面上声明的那些。
    ⛔ **永远不要**把 `os.environ` 合并进来"顺手补个 PATH"：PATH SDK 已经给了。

    ## 🔴 HOME 必须由我们注入（踩过形状的坑）

    镜像里 `useradd octoever` **没有 `-m`**（见 Dockerfile）⇒ `USER octoever` 之后
    `HOME` 指向一个不存在/不可写的路径，`npx`/`uvx` 连缓存都建不了，报错长得
    **像网络故障**（`npm ERR! code EACCES` / `ENOENT`，而管理员会去查镜像源）。
    SDK 的默认 HOME 是从 `os.environ` 抄的 ⇒ 容器里多半就是那个坏值。这里覆盖成
    `mcp_ext_stdio_env` 里若给了就用它、否则 `<tempdir>/octoever-mcp-home`，并顺手建出来。
    ⛔ **不在 Dockerfile 里设全局 `ENV HOME`**：那会连带把 HF / sentence-transformers
    的模型缓存目录一起搬走（embedding 模型会重新下载 2GB）。
    """
    from mcp import StdioServerParameters

    env: dict[str, str] = {}
    for k, v in (getattr(settings, "mcp_ext_stdio_env", None) or {}).items():
        if isinstance(k, str) and isinstance(v, str):
            env[k] = v
    home = _stdio_home(server, env)
    if not os.path.isdir(home):
        try:
            os.makedirs(home, exist_ok=True)
        # ⛔ 这里**故意不加** noqa 抑制：BLE001 只管裸 `except Exception`，
        # 挂到 `except OSError` 上就是一条 unused noqa（RUF100 会拦 CI）。
        except OSError as e:  # 建不出来让子进程自己报错（信息更准）
            logger.warning(f"[mcp_ext] 建 stdio 子进程的 HOME 失败（{home}）: {e}")
    env["HOME"] = home
    # 管理员声明的那些**最后**合并 ⇒ 它们能覆盖平台默认（含 HOME）。
    env.update({k: v for k, v in (server.get("env") or {}).items()
                if isinstance(k, str) and isinstance(v, str)})
    cwd = str(server.get("cwd") or "").strip() or None
    return StdioServerParameters(
        command=server["command"],
        args=list(server.get("args") or []),
        env=env,
        cwd=cwd,
    )


# ═══════════════════════════════════════════════════════════
#  stdio 包缓存自愈（2026-10-29）
# ═══════════════════════════════════════════════════════════
#
# 现网三次踩到同一个故障，症状逐字相同：`server=<id> 发现失败: Connection closed`。
# 两次真因在**本机包缓存**（`<stdio HOME>/.cache/uv` 里留下「uv 认为有效、其实缺文件」
# 的 archive ⇒ 子进程 `import` 当场炸 ⇒ 管道先关）、一次在解释器版本
# （见 `errors._describe_connection_closed` 与 tests/test_mcp_ext_stdio.py 的 S14）。
# 缓存这一种的处理一直是**人工**：认日志 → `rm -rf .cache/uv` → 重跑一次。
#
# ⇒ 这里把「认 + 清 + 重试」收进发现路径，但**只认签名**：
#   · 必须先拿到子进程 stderr 且它点名了包缓存装不上（`_stdio_cache_corruption`）；
#   · ⛔ 不做无条件重试 —— 命令写错 / 包名写错也报 `CONNECTION_CLOSED`，
#     那一种清缓存只会白等一次全量重建（几百 MB），而且下次照样坏。
#   · 同一份缓存 `_STDIO_HEAL_COOLDOWN` 秒内只清一次：止住「发现一次清一次」的抖动。
_STDIO_HEAL_COOLDOWN = 300.0
#: 进程内单例（缓存路径 → 上次清理的 monotonic 时间 / 每路径一把锁）。
_STDIO_HEAL_LAST: dict[str, float] = {}
_STDIO_HEAL_LOCKS: dict[str, asyncio.Lock] = {}
#: 子进程 stderr 只留尾部这么多个字节（够看死因，够不着"灌爆内存"）。
_STDIO_ERR_TAIL = 8192


def _stdio_uv_cache(server: dict) -> str:
    """`<stdio HOME>/.cache/uv`。⚠️ 与 `_stdio_params` 同一份 HOME 取值（见 `_stdio_home`）。"""
    return os.path.join(_stdio_home(server), ".cache", "uv")


def _stdio_cache_corruption(text: str) -> bool:
    """子进程 stderr 是否**点名**了「包缓存装不上」。

    判据取 uv 的两条原文（`Failed to install: <wheel>` 是装包那一步、
    `failed to open file …` 是随后读不到文件），再要求路径里出现 uv 缓存目录。
    ⛔ 别放宽成「只要提到 uv」：`uvx` 的网络失败、包名写错也都会提到 uv，
    那些**清缓存无效**，而代价是一次全量重建。
    """
    low = (text or "").lower()
    if "failed to install" not in low and "failed to open file" not in low:
        return False
    return ".cache/uv" in low or "archive-v0" in low


try:  # pragma: no cover - 只有 Windows 会走到 except
    import fcntl as _fcntl
except Exception:  # noqa: BLE001
    _fcntl = None


def _stdio_heal_lock_path(server: dict) -> str:
    """跨进程清理锁的落点：`<HOME>/.cache/uv.heal.lock`。

    🔴 **⛔ 不许放进 `.cache/uv`** —— 那个目录正是马上要被整棵删掉的东西，
    锁文件在里面等于锁随目标一起消失（第二个副本会立刻"拿到锁"）。
    """
    return os.path.join(os.path.dirname(_stdio_uv_cache(server)), "uv.heal.lock")


@contextlib.contextmanager
def _stdio_cross_process_lock(server: dict):
    """多副本共用同一个 HOME 时的互斥（`flock`，非阻塞）。

    拿不到 ⇒ yield `False`，调用方**跳过**这次清理：另一个副本已经在清（清完它会全量
    重建几百 MB），这边再清一遍只会把重建成果也删掉。
    `fcntl` 不可用 ⇒ yield `True`（只剩进程内那把锁，与加这一层之前一模一样）。
    ⚠️ 它只挡「清理与清理」；正在跑的 uv 子进程不受影响 —— 这是与今天相同的残余风险。
    """
    if _fcntl is None:  # pragma: no cover - Windows
        yield True
        return
    path = _stdio_heal_lock_path(server)
    with contextlib.ExitStack() as stack:   # 文件的生命周期跨 `yield`，由 ExitStack 关
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            fh = stack.enter_context(open(path, "a+"))
        except OSError as e:
            logger.warning(f"[mcp_ext] 跨进程清理锁打不开（{path}）: {e}")
            yield True          # 锁本身是优化：打不开就退回进程内互斥，⛔ 别因此放弃自愈
            return
        try:
            _fcntl.flock(fh.fileno(), _fcntl.LOCK_EX | _fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            try:
                _fcntl.flock(fh.fileno(), _fcntl.LOCK_UN)
            except OSError:  # pragma: no cover - 解锁失败只影响下一次，吞掉
                pass


def _stdio_heal_stamp_file(server: dict) -> float:
    """跨进程"上一次清过"的时刻（= 锁文件的 mtime；没清过 = 0.0）。

    🔴 进程内那个 `_STDIO_HEAL_LAST` 只挡得住**自己**。多副本共用一个 HOME 时，
    副本 A 清完、副本 B 又清一遍 ⇒ 两边各自触发一次全量重建（几百 MB × N）。
    文件 mtime 是这里唯一天然共享的状态 —— 所以清完**必须** `utime` 一下。
    """
    try:
        return os.path.getmtime(_stdio_heal_lock_path(server))
    except OSError:
        return 0.0


async def _heal_stdio_uv_cache(server: dict) -> str:
    """清掉这个 HOME 的 uv 缓存。返回**被清掉的路径**；没清返回 `""`。

    🔴 只删 `<HOME>/.cache/uv` 这一层：`HOME` 本身由管理员/平台配置决定，
    路径拼错就变成删别的东西 —— 所以删之前先验「它确实在 HOME 之下」。
    """
    home = os.path.abspath(_stdio_home(server))
    cache = os.path.abspath(_stdio_uv_cache(server))
    if cache == home or not cache.startswith(home + os.sep):
        logger.warning(f"[mcp_ext] 拒绝清理越界路径（HOME={home}, cache={cache}）")
        return ""
    if not os.path.isdir(cache):
        return ""
    last = _STDIO_HEAL_LAST.get(cache)
    if last is not None and time.monotonic() - last < _STDIO_HEAL_COOLDOWN:
        # 清完又坏 ⇒ 不是"一次损坏"，是这个环境反复装不上。再清一次只会再来一轮
        # 全量重建，所以这里**停下并叫人来**（比无声地反复重建诚实）。
        logger.warning(f"[mcp_ext] stdio 包缓存刚清过又报损坏，"
                       f"{int(_STDIO_HEAL_COOLDOWN)}s 内不重复清理：{cache}")
        return ""
    lock = _STDIO_HEAL_LOCKS.setdefault(cache, asyncio.Lock())
    async with lock:
        last = _STDIO_HEAL_LAST.get(cache)   # 双检：等锁期间别的发现可能已经清过
        if last is not None and time.monotonic() - last < _STDIO_HEAL_COOLDOWN:
            return ""
        # ⚠️ 必须在**开锁文件之前**取戳：`open(..., "a+")` 会把不存在的锁文件建出来，
        # 它的 mtime 就成了"刚刚清过"——于是第一次自愈永远被自己挡住。
        stamp_before = _stdio_heal_stamp_file(server)
        with _stdio_cross_process_lock(server) as got:
            if not got:
                logger.info(f"[mcp_ext] 另一个进程正在清理同一个包缓存，本次跳过：{cache}")
                return ""
            # 跨进程冷却：自己没清过 ≠ 别人没清过（多副本共用 HOME）
            aged = time.time() - stamp_before
            if 0 < aged < _STDIO_HEAL_COOLDOWN:
                logger.warning(f"[mcp_ext] stdio 包缓存刚被另一个进程清过，"
                               f"{int(_STDIO_HEAL_COOLDOWN)}s 内不重复清理：{cache}")
                return ""
            try:
                await asyncio.to_thread(shutil.rmtree, cache)
            except OSError as e:
                logger.warning(f"[mcp_ext] 清理 stdio 包缓存失败（{cache}）: {e}")
                return ""
            # 共享冷却戳：让**别的进程**也知道"刚清过"（⛔ 只记进程内那张表）
            try:
                os.utime(_stdio_heal_lock_path(server), None)
            except OSError:  # pragma: no cover - 拿不到 mtime 只影响别的副本的冷却
                pass
            _STDIO_HEAL_LAST[cache] = time.monotonic()
    return cache


def _stdio_heal_stamp(server: dict) -> float:
    """这个 server 的 uv 缓存上一次被**自动清理**的时刻（没清过 = 0.0）。

    `probe` 用它判断"这一次检测里发生过自愈"——只回一个布尔，
    ⛔ 不把路径/时间回给前端（那是运维细节，且会诱使有人照着去删）。
    """
    if _transport_of(server) != "stdio":
        return 0.0
    return _STDIO_HEAL_LAST.get(os.path.abspath(_stdio_uv_cache(server)), 0.0)


def _read_stdio_stderr(sink) -> str:
    """把捕获文件里的**尾部**读成文本。失败一律当空串（诊断不能反过来弄挂发现）。"""
    if sink is None:
        return ""
    try:
        sink.flush()
        sink.seek(0)
        raw = sink.read()
    except (OSError, ValueError):
        return ""
    return raw[-_STDIO_ERR_TAIL:].decode("utf-8", "replace")


def _replay_stdio_stderr(errlog, text: str) -> None:
    """把捕获到的子进程 stderr 回放到调用方给的那一路（管理面 = `sys.stderr`）。

    🔴 仍然**不进**任何响应体：它是不受信文本（能伪造平台格式的日志行）。
    这条只是把管理面原来"实时看见"改成"发现结束后看见" —— 顺序变了，内容没变。
    """
    if not text or errlog is None or errlog is subprocess.DEVNULL:
        return
    try:
        errlog.write(text)
        errlog.flush()
    except (AttributeError, OSError, ValueError):
        pass


@contextlib.asynccontextmanager
async def _transport(server: dict, *, errlog=subprocess.DEVNULL):
    """两种传输的**唯一装配点**。yield `(read, write)`，drop-in 给 `ClientSession`。

    ## 🔴 三个 `from mcp... import` 必须留在**函数体内**

    现有测试靠 `monkeypatch.setattr` 打桩**源模块的属性**
    （`mcp.client.stdio.stdio_client`、`mcp.client.streamable_http.streamable_http_client`）
    来伪造传输 —— 因为这里晚绑定，打桩才生效。提到模块顶层 = 打桩**静默失效**
    ⇒ 上百条用例真的去拨号 / 真去起子进程，而失败看起来像环境问题
    （"全绿但全假"的经典形态，见 `tests/test_mcp_ext_bulkhead.py` 的 `_install`）。

    ⚠️ `errlog` 默认丢进 `DEVNULL`：子进程 stderr 是**不可信文本**（会灌日志、
    能伪造平台格式的日志行、也可能吐出它自己那份 env）。生产路径丢弃是唯一可行的缓解；
    管理面那两条路（`probe` / `run_skill_once`）**特意**改成 `sys.stderr`，
    因为 stdio 的失败十有八九就写在子进程 stderr 里（`npm ERR!`、`MODULE_NOT_FOUND`）。
    ⛔ **绝不要把 stderr 收进 probe 的响应体** —— 那等于把不可信文本送进 SPA、再被粘进对话。
    """
    if _transport_of(server) == "stdio":
        from mcp.client.stdio import stdio_client

        async with stdio_client(_stdio_params(server), errlog=errlog) as (read, write):
            yield read, write
        return
    from mcp.client.streamable_http import streamable_http_client

    # ⚠️ 自己传了 http_client ⇒ **SDK 不管它的生命周期**，所以必须在同一个 `with`
    # 里带着它（写成两个嵌套 `async with` 语义相同，只是会多一条 SIM117）。
    async with build_client(server) as client, \
            streamable_http_client(server["url"], http_client=client) as (read, write):
        yield read, write


def _cap_stdio_result(res) -> None:
    """stdio 侧的出站体积闸门：超上限 ⇒ `errors.ResponseTooLarge`。

    🔴 **与 HTTP 那条 `_CappedTransport` 有语义差，必须说清**：HTTP 那条是在
    **读的过程中**断的（500 MB 的 body 永远不会落地）；这里只能在 SDK **已经解析完
    整行之后**才判 ⇒ 一个恶意/坏掉的服务端仍然能把内存顶到 SDK 缓冲那么大。
    它保护的是**模型上下文与成本**，不是进程内存。真正"在途"的上限要插进 SDK 的读流
    （本批不做，见设计稿缺口清单第 2 条）。

    ⚠️ 判据与 `_format_result` **取同一批字段**（text 块 + `structured_content`），
    否则会出现"算进上限的东西不给模型、给模型的东西不算进上限"。

    🔴 调用点必须在内层 `try` 里、**紧跟 `call_tool`**：放进 `_format_result` 是不行的
    —— 那在 `except BaseException` 之外、`breaker.mark_success` **之后** ⇒ 一次被拒的
    调用会被记成成功、模型还会看到裸异常而不是人话。
    """
    cap = max(1024, int(settings.mcp_ext_output_max_bytes))
    n = 0
    structured = getattr(res, "structured_content", None)
    if structured is not None:
        try:
            n += len(json.dumps(structured, ensure_ascii=False).encode("utf-8"))
        except (TypeError, ValueError):
            pass
    for block in (getattr(res, "content", None) or []):
        if getattr(block, "type", None) == "text":
            text = getattr(block, "text", None)
            if isinstance(text, str):
                n += len(text.encode("utf-8"))
    # 循环里不做提前退出：字节**已经在内存里了**，早退省不下任何东西
    # （这正是上面那条语义差的具体样子，别把这里改成像 HTTP 那样的"边读边断"）。
    if n > cap:
        raise errors.ResponseTooLarge(cap)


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


async def _discover_once(server: dict, *, errlog=subprocess.DEVNULL,
                         _allow_heal: bool = True) -> tuple[list[dict], float]:
    """连一次、列一次工具。返回 `(适配后的工具表, TTL 秒)`。**异常原样上抛**。

    `errlog` 只对 stdio 有意义（HTTP 那个子进程根本不存在）：默认丢 DEVNULL
    （生产路径），管理面探针传 `sys.stderr`。

    ## 🆕 stdio 的子进程 stderr：**先捕获、后回放**（2026-10-29）

    原先这里把调用方给的 `errlog` 直接交给 SDK：生产路径 DEVNULL ⇒ 丢弃，
    管理面 `sys.stderr` ⇒ 实时看见。现在 stdio 一律先落一个临时文件，等这一轮
    结束再**回放**给调用方那一份（内容不变、顺序变成"结束后"），目的只有一个：
    **拿到死因**再决定要不要自愈（`_stdio_cache_corruption`）。缺口⑥说的
    "生产路径只拿得到'管道关了'"在这一层被补上了 —— 但它仍然**不进响应体**
    （不受信文本，见 `_transport`）。

    ⚠️ 测试里那 8 处假 `_discover_once` 的形参**必须是 `(server, **kw)`** ——
    只写 `(server)` 的话探针路径会 TypeError，而它被 `probe` 的 `except Exception`
    吞成"探针失败"，看起来像第三方服务的问题。（本函数的 `_allow_heal` 也是这么传的。）
    """
    from mcp.client.session import ClientSession

    # 生命周期由下面的 `finally` 管：它要跨越整段 `async with`，
    # 写成 `with` 会把异常路径上的「先读后关」拆到两个作用域里。
    sink = tempfile.TemporaryFile() if _transport_of(server) == "stdio" else None  # noqa: SIM115
    consumed = False
    try:
        async with _transport(server, errlog=(sink if sink is not None else errlog)) as (read, write):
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
    except Exception:
        stderr_text = _read_stdio_stderr(sink)
        consumed = True
        _replay_stdio_stderr(errlog, stderr_text)
        # 自愈：**只在 stderr 点名包缓存损坏时**，且每个 HOME 冷却期内只做一次。
        if _allow_heal and _stdio_cache_corruption(stderr_text):
            healed = await _heal_stdio_uv_cache(server)
            if healed:
                logger.warning(f"[mcp_ext] server={server.get('id') or ''} 的 stdio 包缓存损坏，"
                               f"已清掉并重试一次：{healed}")
                return await _discover_once(server, errlog=errlog, _allow_heal=False)
        raise
    finally:
        if sink is not None:
            if not consumed:
                _replay_stdio_stderr(errlog, _read_stdio_stderr(sink))
            sink.close()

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
    # 长度按**最终名字**算。🔴 批 15 起最终名是 `mcp__<sid>__<包id>__<工具名>`，
    # 而**本函数看不到包 id** —— `_adapt_tool` 处理的是"远端发现了什么"（服务层），
    # 包是它上面一层的概念。⇒ 这里用**最短可能的包 id**（1 字符）算一个**下界**：
    # 连下界都超长的，任何包 id 下都超长 ⇒ 先挡掉，且日志指向**服务 id**。
    # ⛔ 权威判定在装配那一层（那里三段齐全）；这里**不许**因为"算不准"就删掉。
    if len(tool_name(server_id, "x", name)) > _NAME_MAX:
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

    真正的风险面是「**把业务数据发给平台外**」，那个由**逐工具的 `enabled` 勾选**管住
    （管理员显式决定"准不准用这个工具"）；`data_egress` 只是同处的一句**声明**
    （🔄 2026-10-01 起：缺键 ⇒ `business`，不参与装配判定）。`readOnlyHint` 管的是另一件事 ——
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

    def usable(self) -> bool:
        """手里这份**能不能拿去装配 / 判孤儿** —— ⛔ 与 `fresh()` 是**两个问题**。

        🔴 `fresh()` 问的是「**要不要再去发现一次**」（有货 **且** 没过期）；
        `usable()` 问的是「**这一轮挂不挂**」（上次**成功**发现的那份还在手里）。
        曾经两者是同一个（拿 `fresh()` 当装配闸门）⇒ TTL（默认 300s）一到，
        那一条在**第一次读**上就被判成"没有"：外部工具**整段消失**，前端表现为
        「可用能力」列表条数跳变、而且**要刷新整页才好**（刷新时后台那轮早跑完了）。
        而条目其实一直躺在 `_CACHE` 里、`tools` 一个都没少 —— 丢弃**成功过**的数据
        从来不是那条纪律要防的事。拆开之后 = 标准的 stale-while-revalidate：
        **先用陈旧的这一份兜住，同时后台再发现一次**。

        ⚠️ **发现失败**不是"陈旧"：`refresh()` 失败时会把条目 pop 掉重写成
        `_Entry(error=err)`（`tools` 默认空）⇒ 那条照样 `usable()` 为假 ⇒
        「失败**绝不**用陈旧缓存装配」一个字都没松（`tests/test_mcp_ext_degrade.py`）。

        🔴 **三个读点必须同判据**（`external_specs` / `configurable_external` /
        `status`）：各判各的话，屏上会出现「左栏说这个包装不上、右栏它就在清单里」
        这种自相矛盾（`_pack_blockers` 的 docstring 钉着这条）。
        """
        return bool(self.tools)

    def fresh(self) -> bool:
        """有货 **且** 没过期 ⇒ 这一轮**不必**再去发现。⛔ 不是装配闸门，见 `usable()`。"""
        return self.usable() and time.monotonic() < self.expire_at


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
        # 🔴 `usable()`，与装配侧同判据：过期但**成功过**的条目照样算"就绪" ——
        # 它这一轮确实挂得上（装配读的就是这份缓存）。⚠️ 原先这里是 `fresh()`，
        # 于是过期窗口里它和下面那行 `discovered`（数的是 `e.tools`，**不看新鲜度**）
        # 会当场打架，屏上是「连通 0 · 工具 12」这种自相矛盾。
        if s["enabled"] and (entries.get(s["id"]) or _Entry()).usable():
            ready += 1
    out = {
        "platform_enabled": cfg["enabled"],
        "servers_configured": len(cfg["servers"]),
        "servers_ready": ready,
        "discovered": sum(len(e.tools) for e in entries.values()),
        "last_error": next((e.error for e in entries.values() if e.error), ""),
        # 🆕 STDIO 能力总闸的**现状**（只读，不触发任何 I/O）。
        # 为什么值得一个键：总闸关掉时，库里那些 stdio 条目会被 `_norm_server` **整条丢掉**
        # ⇒ 界面上"我配的服务不见了"，而 `servers_configured` 只会小一个数
        # （没有任何东西能解释它为什么小）。这一位就是那句解释。
        "stdio_enabled": config_store.stdio_enabled(),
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
            # 🆕 stdio 走 `_url_gate` 直接放行（没有我们拨号的地址）。
            reason = _url_gate(s, cfg["internal_host_allowlist"])
            if reason:
                raise RuntimeError(reason)
            # ⚠️ stdio 的发现**会真的起一次子进程**（每次调用现起现停）。
            # 这条路径由管理面 PUT 触发（有界 await 一次），不在问答热路径上。
            tools, ttl = await _discover_once(s)
            with _lock:
                _CACHE[s["id"]] = _Entry(tools=tools, expire_at=time.monotonic() + ttl)
            logger.info(f"[mcp_ext] server={s['id']} 发现 {len(tools)} 个工具（TTL {ttl:.0f}s）")
            continue
        except Exception as e:  # noqa: BLE001 —— 发现失败只是"这个 server 不可用"
            err = errors.describe_exception(e, f"（连接 {s['id']}）",
                                            transport=_transport_of(s))
            # 🔴 日志打**叶异常**，不是 `{e}`：HTTP 走 SDK 的 TaskGroup ⇒ `{e}` 只有
            # "unhandled errors in a TaskGroup (1 sub-exception)"，真正的死因（ConnectError /
            # 401 / 证书）被埋掉，管理员在这一行上什么都看不到。见 `errors.root_cause`。
            logger.warning(f"[mcp_ext] server={s['id']} 发现失败: {errors.root_cause(e)}")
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


def prewarm() -> None:
    """**启动期**预热发现缓存。后台去发现一次，这一次不等它（同 `_kick_refresh`）。

    🔴 **为什么需要它**：发现缓存是**进程内内存**（`_CACHE`，重启即空），而左栏
    「外部能力包」那一栏（`configurable_external`）是**只读缓存、自己不预热**。于是冷启动
    后的第一次 `GET /agent/tools` 里，同一条响应内：`build_tools` 先把后台发现**丢出去**
    （`_kick_refresh`，不 await），紧接着下面几行的 `configurable_external` 读到的还是
    **那个空缓存** ⇒ 每个能力包都挂 `orphan_unknown`（界面："远端清单未就绪（要平台管理员
    在「外部工具」屏点一次检测）"），**而它几秒后自己就好** —— 用户看到的是假因果。
    在这里预热 = 把那个窗口从「用户第一次打开面板」挪到「服务刚起来、还没人看」。

    ⚠️ 它**不保证**窗口为零：重启后立刻打开那一栏仍可能撞上（这一轮发现还没跑完）。
    前端另有一条**有界**重读兜底（`frontend-agent/src/stores/app.js::scheduleExtRewarm`，
    4s 一次、最多 3 次、只在整表干净时归零）。两处**都保留**：这里治本，那边治"撞上了
    也不留在屏上"。

    🔴 **闸门是 `settings.mcp_ext_prewarm`，默认开、测试期关**（`tests/conftest.py` 的
    session 级 autouse fixture）。这不是洁癖：预热要求启动时向配置里的第三方**无条件**拨号，
    而配置是全局、跨测试残留的 ⇒ 少了这道闸门，每一次 `TestClient(app)` 进 lifespan 都会
    真的外呼一次。**本函数是那个开关唯一的消费点**（`refresh()` 本身不判它 —— 管理面 PUT
    那条路必须照常发现，见模块头部"缓存由两处填"）。

    ⚠️ 发现失败不会冒泡：`refresh()` 逐 server 各自 try，而它唯一在 try 外的
    `config_store.load_config()` 自己就是 fail-safe 的（读不出回 `_EMPTY`，见那边 docstring）
    ⇒ 这里不会往事件循环里丢一个没人取回的 task 异常。
    """
    if not settings.mcp_ext_prewarm:
        return
    _kick_refresh()# ═══════════════════════════════════════════════════════════
#  适配成 ToolSpec（同步、只读缓存、绝不抛）
# ═══════════════════════════════════════════════════════════

def _tool_blockers(tcfg: dict) -> list[str]:
    """工具级准入装不上，是**因为哪一条**。空表 = 通过了。

    🪦 **退役墓志（2026-10-01，用户拍板）**：本函数原来还有**第二支** ——
    `data_egress` 不在 `DATA_EGRESS` 里就追加 `egress_unset`，把"没表态数据出境口径"
    当成一道准入闸门（D9）。现已整体退役：

    - 口径改为 **缺键 ⇒ 视为 `business`（含业务数据），照常装配**（`config_store._norm_tool` 落地）。
    - 连带删净：`egress_unset` 这个码（`BLOCKERS` / `_TOOL_BLOCK_TEXT` / 前端
      `AgentConfigPanel.vue::EXT_BLOCK_TEXT` / `step2b` 的 `WANT`）、以及设计稿
      `mcp-client-design.md` §5.5 与 §12 红线 #10、`mcp-skill-design.md` D9 里那半条。
    - **为什么退**：落地的形状里 `none` 与 `business` **都放行**（这里本来就只判成员资格），
      所以那道闸门拦不住任何东西，唯一的效力是逼管理员逐工具点一下下拉。
    - ⛔ **别把它加回来**：加回来 = 存量里所有"勾了启用、从没表态过"的裸工具**一夜之间
      全部不装配**（而它们此前正是被它挡着的），屏上只会多一行"未声明数据出境口径"，
      管理员得挨个点一遍才恢复。

    ⚠️ 本函数仍是**唯一真身**（`_tool_eligible` 只是它的布尔门面，⛔ 别在门面里另写 `if`）。
    ⚠️ 它可能吃到**未经 `_norm_server` 的原始 dict**（见 `config_store.skills_of` 的 docstring：
    测试夹具与手改过的库值都可能缺键）⇒ 必须按"缺键即通过"读，**⛔ 不许改成 `tcfg["…"]` 直取**。
    """
    out: list[str] = []
    if tcfg.get("enabled") is not True:
        out.append("tool_off")
    return out


def _tool_eligible(tcfg: dict) -> bool:
    """工具级的"显式同意"：**勾上启用即可**（`data_egress` 是声明，不参与判定）。

    🔄 2026-10-01：原来这里要求"还要表态数据出境口径"，已随 `_tool_blockers` 那一支退役。

    ⚠️ 这只是 `_tool_blockers` 的**布尔门面**（`admin/mcp_ext_routes.py` 与试跑那两处
    要的就是一个是非）。判据本身**只有一份**，别在这里另写一遍 `if`。
    """
    return not _tool_blockers(tcfg)


#: `_tool_blockers` 那个码的**人话**（探针的 `reason` 用）。
#: 🔴 它必须说**现在真的缺的那一条**：回一句"需勾选启用"给一个已经勾了启用的人，
#: 他就再也查不下去了（`crawl` 侧 v0.74 同一条教训）。
#: ⚠️ 与前端 `AgentConfigPanel.vue::EXT_BLOCK_TEXT` 不是同一张表：那是**逐能力包**的
#: 阻断码（含 `orphan`/`space_disabled`…），这里是**裸工具**的准入。别合并。
_TOOL_BLOCK_TEXT = {
    "tool_off": "本平台未启用该工具（在本行左侧勾选「启用」）",
    # 🪦 2026-10-01 退役：这里原有 `"egress_unset": "本平台未声明它的数据出境口径
    #    （不表态 = 不允许；在本行右侧选一档）"`。码已不再产生（见 `_tool_blockers` 的墓志），
    #    留一格文案只会让后人以为还有这道闸门。
}


#: 逐能力包的**配置性**阻断码 —— 装配（`external_specs`）与目录（`configurable_external`）
#: **共用同一份判据**。前端的 `AgentConfigPanel.vue::EXT_BLOCK_TEXT` 把它们画成人话；
#: **缺码回落成码本身**（不静默、不留空白）。
#:
#: 🔴 **为什么不给目录另写一份"装配性判据"**：两边各解释一次的失效形态是
#: 「界面说能装、装配说不能，而**两边都没有红灯**」—— `agent/tools.py::space_toggleable`
#: 的 docstring 点名的正是这一族（那里是 `readonly`，这里是准入层）。⇒ 全仓只有这一份。
BLOCKERS: tuple[str, ...] = (
    "tenant_off",       # 本空间未开通外部工具（超管在空间管理里开）
    "platform_off",     # 平台级总开关关着
    "server_off",       # 这个服务没启用
    "orphan_unknown",   # 远端清单不可用（缓存冷 / 过期）⇒ 判不了，**绝不猜**
    "skill_off",        # 平台侧这个能力包自己没启用
    "space_disabled",   # 本空间停用了它 ← **本屏唯一能处置的一条**
    "tool_off",         # 裸工具未勾选启用
    # 🪦 2026-10-01 退役：`egress_unset`（裸工具未声明数据出境口径）—— 口径不再是准入
    #    条件，见 `_tool_blockers` 的墓志。⚠️ 前端 `AgentConfigPanel.vue::EXT_BLOCK_TEXT`
    #    与 `checks/step2b_struct_check.js` 的 `WANT` **必须同步删**，否则码表两边不一致。
    "orphan",           # 远端没有这个工具
    # ⚠️ 下面两个**不由本函数产出**（由 `configurable_external` 直接写）：
    # 它们说的是"平台配置里已经没有这个能力包了"，而上面是"平台有这个包、远端下架了工具"。
    # 两件事的修法完全不同（一个无事可做、一个要去改 `tool` 名）⇒ ⛔ 不许共用 `orphan`
    # （"同一个字两个意思"）。在这里登记是为了让码表**完整**（前端映射表照这份抄）。
    "pack_gone",         # 平台配置里已无此包（陈旧停用键，只能清掉）
    # 🔴 与上面那条**必须分开**：`load_config` 的**读失败与"平台零服务"返回值同形**
    #    ⇒ 一次库抖动会让**每一条**停用记录都变成 `pack_gone`。这条是那句"不敢断言"。
    "pack_gone_unknown",  # 平台配置读不到 ⇒ 判不了它还在不在（行照画，可清掉）
    # 🔴 **批 15 / D4 新增两条**：包里的工具**一部分**坏了、另一部分还好。
    # 为什么不能复用上面那两条（`tool_off` / `orphan`）说这件事：1:1 时代它们的
    # 意思是"**这个包**装不上"，而这里的意思是"这个包**照装**，只是少几个工具" ——
    # 同一个字两个意思，正是 `pack_gone` / `orphan` 那两条刻意分开的理由。
    # ⛔ **码字面量不许带参数**（`tools_partial_orphan:article_parse` 这种）：
    # 前端 `EXT_BLOCK_TEXT` 是**逐字面量**映射，一带参数就掉进"找不到码就原样显示码"
    # 的兜底分支 ⇒ 界面上显示的是码本身。「到底是哪几个」由目录行的 `tools` 数组回答。
    "tools_partial_off",     # 包选的工具里**有若干个**没勾启用
    "tools_partial_orphan",  # 包选的工具里**有若干个**远端已下架
)

#: `BLOCKERS` 里**不致命**的那两条（批 15 / D4）—— 包里有它们**照样装配**，
#: 只是少装掉坏的那些工具。**唯一真身**，`assemblable` 与目录/界面都从这里派生。
#:
#: 🔴 为什么值得一个常量：`blocked_by` 从 1:1 起就有一句全仓在用的口径
#: 「**空表 = 可装配**」（`configurable_external` 的 docstring、前端
#: `AgentConfigPanel.vue` 的两处计数、`test_catalog_matches_assembler` 的反漂移判据）。
#: 加了这两条之后那句口径必须改成「**没有致命码** = 可装配」，而"哪些是致命的"
#: 一旦在两处各写一遍，症状是"装配说这个包挂着、目录说它装不上"，**两边都不报错**。
#: ⚠️ 前端 `AgentConfigPanel.vue` 是**手写镜像**（它 import 不了 Python）⇒ 改动时两边一起改。
PARTIAL_BLOCKERS: tuple[str, ...] = ("tools_partial_off", "tools_partial_orphan")


def _fatal(codes: list[str]) -> list[str]:
    """`BLOCKERS` 里**真会让这个包装不上**的那些（= 去掉 `PARTIAL_BLOCKERS`）。

    🔴 **判据只有一份**：装配闸门（`external_specs`）与目录的 `assemblable` 都调它。
    少调一处、或在这里另写一份"哪些算致命"的后果，是同一条：**部分坏掉的包被判成整包
    装不上** —— 界面显示"装不上"（而它其实挂着几个工具），装配把它整个跳过
    （而它本该挂上好的那些）。两边都不报错，用户会去查一个不存在的故障。
    """
    return [c for c in codes if c not in PARTIAL_BLOCKERS]


def _per_tool_blockers(server: dict, skill: dict, *,
                       by_remote: dict | None, remote_ready: bool) -> list[dict]:
    """包内**逐个工具**的可用性与原因。空表 = 这个包一个工具都没选。

    形状照抄场景的 `catalog`（`agent/skills/prompt.py:420-424`）：
    逐项 `name` / `available` / `blocked_by`（能用时 `blocked_by` 为 `None`）。
    ⛔ **别新造形状**：前端已经有一条读同一形状的现成代码
    （`AgentConfigPanel.vue::goneTools` 的 `filter(t => !t.available).map(t => t.name)`）。

    🔴 **本函数是"到底是哪几个"的唯一真身**：`_pack_blockers` 拿它算包级码、
    目录行拿它填 `tools` 数组。两边各算一次的失效形态正是本模块反复点名的那一族
    「装配与界面说法不一致，而**两边都没有红灯**」——
    这次的具体样子是：码说"部分工具不可用"、数组却把坏的那个标成可用。

    ⚠️ 与 `_pack_blockers` 的**包级**码刻意不同：这里逐工具**不带包级闸门**
    （`tenant_off` / `server_off` / `space_disabled` … 都是"整包装不上"，
    不是"这个工具有问题"）。包级闸门关着时本函数照样照实报工具自身的毛病 ——
    管理员修完包级那层，剩下的正是这张表。
    """
    out: list[dict] = []
    for t in skill.get("tools") or []:
        tcfg = (server.get("tools") or {}).get(t) or {}
        codes = list(_tool_blockers(tcfg))
        # 只有清单可用时才敢说"远端没这个工具"（三态，见 `_pack_blockers` docstring）。
        if remote_ready and t not in (by_remote or {}):
            codes.append("orphan")
        out.append({"name": t, "available": not codes, "blocked_by": codes or None})
    return out


def _pack_blockers(*, tenant_on: bool, cfg_on: bool, server: dict, skill: dict,
                   by_remote: dict | None, space_disabled, remote_ready: bool) -> list[str]:
    """一个能力包装不上，是**因为哪些配置**。空表 = 配置层面可装配。

    返回值按「从最外层往里」排（= 装配闸门的实际顺序，见 `external_specs`），
    🔴 而且**一次报全，不只报第一个** —— 与 `crawl` 侧「自动合规检查改『一次报全 +
    给证据』」是同一个教训：只报首因的话，管理员修完一条才发现下面还有一条。

    ## 🔴 两个调用方各自供什么

    | 参数 | `external_specs` 传 | `configurable_external` 传 |
    |---|---|---|
    | `tenant_on` / `cfg_on` | 恒 `True`（它在进来之前已经 `return []` 过了） | 实读 |
    | `server` | 循环里那个（**已经**过了 `s["enabled"]` 那一关） | 每个服务都传 |
    | `remote_ready` / `by_remote` | 循环里那两项 | 实读发现缓存 |

    ⚠️ **三个「整层」码（`tenant_off` / `platform_off` / `server_off`）在装配路径上
    永远不会出现** —— `external_specs` 在进到逐包循环前已经用同样的判据
    `return` / `continue` 过了。那里**不能**改成调本函数来消掉这份重复：
    `if not s["enabled"]: continue` 排在**发现缓存检查之前**，换顺序会让一个
    **停用服务**的陈旧缓存去 kick 一次后台刷新（行为就变了）。
    ⇒ 本函数照样再判一次，那一次是给**目录**用的；判据内容仍是这一份。

    ## 🔴 `remote_ready=False` 时只报 `orphan_unknown`，**绝不报 `orphan`**

    这是**三态**，照孤儿信号在管理面那条既有口径：**从来没成功发现过**（缓存冷 /
    上一次发现失败）时我们**不知道**远端有没有这个工具。猜成"不是孤儿"（= 可装配）
    会让界面显示一个装不上的包，猜成"是孤儿"会让管理员去删一个**本来就对**的配置。
    🔄 2026-10-01：**"过期"不再算"不知道"** —— 判据由 `fresh()` 改成 `usable()`。
    过期但**成功过**的条目手里就是"最近一次成功的远端清单"，拿它判孤儿与新鲜条目
    是同一个依据（两者都可能在下一秒被对方的改动证伪，而 TTL 内本来就是这样）。
    原先把它归进"不知道"还有第二个代价：装配侧同期也改成了 `usable()`，
    若这里不跟，屏上会出现「左栏说这个包装不上、右栏它就在清单里」的自相矛盾。
    ⚠️ 与 `orphans_by_server` 的判据**刻意不同**（那边是 `entry.error` 为空即报）：
    那边是**给人看的信号**（宁可漏报不可误报），这里是**装配判决**，
    必须与 `external_specs` 的 `entry.usable()` 逐字一致，否则上方那条"唯一判据"就是假的。
    """
    out: list[str] = []
    if not tenant_on:
        out.append("tenant_off")
    if not cfg_on:
        out.append("platform_off")
    if not server.get("enabled"):
        out.append("server_off")
    if not remote_ready:
        out.append("orphan_unknown")
    if not skill.get("enabled"):
        out.append("skill_off")
    if skill_key(server["id"], skill["id"]) in space_disabled:
        out.append("space_disabled")
    # 工具级（`_tool_blockers` = 准入层 D9 的唯一实现，`_tool_eligible` 的门面背后）——
    # 🔄 2026-10-01 起只剩 `tool_off` 一条（口径退役，见那里的墓志）。
    #
    # 🔴 **批 15：逐工具判，分「全坏 / 部分坏 / 全好」三态**（设计稿 D4）。
    # 1:N 之后 `tool_off` / `orphan` 的语义从"整包"退化成"包里的**一部分**工具"，
    # 于是同一个包可以同时有能用的和不能用的工具。三态各自的处置**必须不同**：
    #
    # | 工具情况 | 报什么 | 装配怎么做 |
    # |---|---|---|
    # | 一个都没选（`tools` 空） | 不报 | 装不上（但什么码都不发，见下方 ⚠️） |
    # | **全部**坏 | 逐个码**原样上报**（`tool_off` / `orphan`） | 整包跳过（与 1:1 时代逐字同义） |
    # | **部分**坏 | 追加 `tools_partial_off` / `tools_partial_orphan` | **照装**，坏的那个逐工具跳过 |
    # | 全好 | 不报 | 全装 |
    #
    # 🔴 **为什么"部分"不复用 `tool_off` / `orphan`**：那两条 1:1 时代的意思是
    # 「**这个包**装不上」，而这里的意思是「这个包装得上、只是少几个工具」。
    # 同一个字两个意思 ⇒ 界面会说"装不上"（而它明明挂着工具），
    # 而 `assemblable` 也会跟着判错。这正是 `pack_gone` 与 `orphan` 刻意分开的同一条理由。
    # 🔴 **两条"部分"码不致命**（见 `PARTIAL_BLOCKERS`）：装配闸门与目录的 `assemblable`
    # 都必须走 `_fatal()` 过滤，⛔ 不许直接判"`blocked_by` 空不空"。
    tools = skill.get("tools") or []
    per_tool_codes = [t["blocked_by"] or [] for t in
                      _per_tool_blockers(server, skill, by_remote=by_remote,
                                         remote_ready=remote_ready)]
    if tools and all(per_tool_codes):
        for codes in per_tool_codes:
            for c in codes:
                if c not in out:
                    out.append(c)
    elif any(per_tool_codes):
        # 部分坏：说清**是哪一类**坏（不带名字 —— 名字由目录行的 `tools` 数组回答）。
        if any("tool_off" in c for c in per_tool_codes):
            out.append("tools_partial_off")
        if any("orphan" in c for c in per_tool_codes):
            out.append("tools_partial_orphan")
    return out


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
            # 🔴 装配闸门是 `usable()`（**手里有货就能用**），⛔ **不是** `fresh()`。
            # `fresh()` 是"要不要再去发现一次"，`usable()` 是"这一轮挂不挂" ——
            # 拿 `fresh()` 当闸门 ⇒ TTL（默认 300s）一到，**第一次读**就判成"没有"：
            # 外部工具整段消失（前端：列表条数跳变、要刷新整页才好），
            # 而条目一直躺在 `_CACHE` 里、`tools` 一个都没少。见 `_Entry.usable()`。
            # ⚠️ 发现**失败**走不到这条路：那条会把条目换成 `tools` 为空的 ⇒ `usable()` 假。
            if entry is None or not entry.usable():
                stale = True
                continue
            if not entry.fresh():
                # 陈旧但可用：先用这一份兜住这一轮，末尾再补一次后台刷新
                # （`stale` ⇒ `_kick_refresh`）—— 标准 stale-while-revalidate。
                stale = True
            # 远端发现结果**降为查找表**：装配的驱动是能力包，不是远端工具表。
            # 这不只是"换个顺序"——远端**新增**一个工具不再自动变成可调工具
            # （否则第三方可以自己决定给我们加工具面），而"一个远端工具封装 N 个包"
            # 才成为可能（D1）。
            by_remote = {t["name"]: t for t in entry.tools}
            # 🔴 点用即合成（`skills_of`，不是 `s["skills"]`）：测试夹具与
            # 手改过的库值都可能没有这个键，见 `config_store.skills_of` 的 docstring。
            for sk in config_store.skills_of(s):
                # 🔴 逐能力包 try：一个包配坏了**只少这一个包的工具**。
                # 没有这层的话，`t["schema"]` 这类异常会被最外层 `except` 吞掉 ⇒
                # **一个坏包让这个空间的全部外部工具下线**，而且没有任何线索指向它。
                try:
                    # 🔴 逐包闸门**只有一份实现**（`_pack_blockers`），左栏目录**共用它**
                    # 来标"这个包装不上是因为哪一层"。任何**致命**阻断都跳过 —— 语义与它
                    # 诞生前那串 `continue` **逐条同序同义**（`tenant_on` / `cfg_on` 恒 True：
                    # 上面已经 `return []` 过；`remote_ready` 恒 True：上一行已 `continue`）。
                    # ⛔ 别把**运营性**的闸门（配额 / 熔断 / 发现缓存）搬进去 ——
                    # 它们会自愈，放进目录会让那一栏随跳闸闪烁。
                    # 🔴 **批 15：过 `_fatal()`** —— `_pack_blockers` 现在还会返回
                    # 「部分工具坏了」那两条**不致命**的码，直接拿它当布尔会把
                    # **部分坏掉的包整个跳过**（好的那些工具一起没了），而那正是 1:N 要买的东西。
                    if _fatal(_pack_blockers(
                        tenant_on=True, cfg_on=True, server=s, skill=sk,
                        by_remote=by_remote, space_disabled=space_disabled,
                        remote_ready=True,
                    )):
                        continue
                    # 🔴 **批 15：包里逐个工具装配**（原先恰好一个）。
                    # ⚠️ 逐工具**跳过**而不是整包跳过 —— 一个工具没勾启用，
                    # ⛔ 不该让同包的另外几个也挂不上（那正是 1:N 要买到的东西）。
                    # `_pack_blockers` 已经把"包级闸门"与"**全部**工具都不合格"
                    # 两种情形挡在上面了 ⇒ 走到这里的包**至少有一个**可用工具。
                    for t_name in sk["tools"]:
                        tcfg = (s.get("tools") or {}).get(t_name) or {}
                        # 逐工具的两道闸：没勾启用（`tool_off`）/ 远端清单里没有（`orphan`）。
                        # ⚠️ 口径必须与 `_pack_blockers` 里那份**一致**（那里是"全坏才报码"，
                        # 这里是"逐个跳过"）。漏掉任何一道的症状是查出 `None` 之后
                        # KeyError，被下面的 `except` 吞成"这个包一个工具都没挂"，
                        # 而**没有线索指向是哪个工具**。
                        if _tool_blockers(tcfg) or t_name not in by_remote:
                            continue
                        t = by_remote[t_name]
                        final_name = tool_name(s["id"], sk["id"], t_name)
                        # 🔴 **权威**长度判定（`_adapt_tool` 那处只是"最短包 id"的
                        # **下界**预筛，看不到包 id）。超长 ⇒ **只跳过这一个工具**：
                        # `bind_tools` 拿到超长名会炸，而炸的后果是**整轮问答 500**。
                        if len(final_name) > _NAME_MAX:
                            logger.warning(
                                f"[mcp_ext] 跳过过长的工具名：{s['id']}/{sk['id']}/{t_name}")
                            continue
                        # 🔴 这里**不再**有只读判定（D24）。准入就是上面那几行：
                        # 平台开 + 服务开 + 空间开 + 空间**没停用**这个包 + 工具勾了启用
                        # —— 全是管理员的显式决定。
                        # 🔄 2026-10-01：原来这里还列着「+ 表态了数据出境口径」，已退役
                        # （见 `_tool_blockers` 的墓志）。
                        # `readonly` / `side_effect` 只作为标签往下传。
                        specs.append(ToolSpec(
                            name=final_name,
                            description=_describe(s["id"], t, sk),
                            input_schema=t["schema"],
                            # 如实回显，**不是**装配条件
                            readonly=bool(t.get("readonly")),
                            side_effect=_side_effect(t),
                            handler=_make_handler(s, t_name, allowlist, tenant_id),
                            # 🔴 地板（工具级 url_fields）+ 天花板（本包的 hosts 收窄）。
                            # ⚠️ `url_fields` 刻意留在**工具级**，⛔ 不许搬进包：
                            # 一个工具挂两个包时按包算会让 SSRF 闸门**静默消失**（D5）。
                            pre_check=guard.make_pre_check(
                                s["id"], tcfg.get("url_fields"), allowlist, skill=sk),
                            post_process=postproc.make_post_process(sk),
                            untrusted_output=True,   # 🔴 远端返回不可控 ⇒ 交给循环层统一包不可信块
                            # 🆕 阶段 2：两个旗标从**能力包顶层**取（不是工具级）。
                            # ⚠️ 用 `.get` 且 `is True` 双保险：能力包 dict 的**两个生产者**
                            # （`_norm_skill` / `_skills_from_tools`）都显式写了这两个键，
                            # 但 `tests/test_mcp_ext_adapter.py` 那类夹具会喂**未经归一**的原始
                            # dict 进来 ⇒ 缺键是常态。缺键 = False = fail-closed，与旗标语义一致。
                            # 🔴 批 15：包级旗标**一次管住 N 个工具**（设计稿 D5）——
                            # 一个包标了"需审批"，它的 N 个工具**全部**需审批。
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


def external_replayable(name: str) -> bool | None:
    """外部工具名（`mcp__<sid>__<包id>`）→ 那个能力包顶层的 `replayable`。

    **`None` = 这个名字现在解析不到**（不是外部工具名 / 包被删了 / 改名了 /
    平台配置读不到）—— 调用方（`agent/tools.py::tool_replayable`）一律 fail-closed
    成 `False`。⛔ 这个函数**不替调用方做默认值**：`None` 与 `False` 在这里是
    **两件事**（"不知道" vs "知道它不能重放"），压成一个位就没法在别处改主意了。

    ## 为什么是"枚举比对"而不是"解析名字"

    🔴 `mcp_ext/__init__.py` 明文写着这个工具名**不可反解**（`server_id` 允许 `_`，
    与分隔符 `__` 撞）⇒ 任何 `name.split("__")` 都是在写**第二份**命名实现，
    而它与 `tool_name` 漂移的症状是「查得到 / 查不到」随 id 里有没有下划线而变，
    **不报错**。所以这里是拿唯一的 `tool_name()` 把全部（server × 包）拼一遍再比。

    ⚠️ 与 `external_specs` 的差别是**故意的**：那个函数要过七道装配闸门（配额 /
    熔断 / 发现缓存…），而这里问的是「**这个包的作者声明过它幂等吗**」——
    一个纯粹的配置事实，与它此刻装不装得上**无关**。让确认卡的文案随熔断跳闸
    而变化，等于让用户对着同一张卡看到两套说法。

    ⚠️ 每次调用都读一遍平台配置（`load_config` **没有缓存**）。这**只**发生在
    渲染待决确认卡时（`GET /agent/tasks/{id}`，不是热路径），且 `decrypt=False`
    ⇒ 不解密凭据。⛔ 别为了"省一次"在这里加缓存：配置改完到生效之间多一个窗口，
    而这个窗口的表现是文案说错话。
    """
    if not name.startswith(PREFIX):
        # 内置工具名走 `TOOL_REGISTRY`，不进这一层（少一次配置读）
        return None
    try:
        from .config_store import _norm_skill_tools, load_config

        for s in load_config(decrypt=False)["servers"]:
            for sk in s.get("skills") or []:
                # 🔴 批 15：包里**逐个工具**比（名字现在是三段）。⚠️ 用
                # `_norm_skill_tools` 而不是 `sk.get("tools") or []` —— 这里读的是
                # `load_config` 的**原始** dict（它没经过 `_norm_skill`，那个在
                # `skills_of` 里），手改库值 / 老形状都要认，否则确认卡的文案会说错话
                # （幂等工具被当成不可重放）。
                for _t in _norm_skill_tools(sk) or []:
                    if tool_name(s["id"], sk["id"], _t) == name:
                        return sk.get("replayable") is True
    except Exception as e:  # noqa: BLE001 —— 文案分档失败不该让任务详情 500
        logger.warning(f"[mcp_ext] 解析外部工具的 replayable 失败（按不可重放处理）: {e}")
        return None
    return None


# ═══════════════════════════════════════════════════════════
#  ⑥ 能力包：**不进 `status()`** 的三个信号
# ═══════════════════════════════════════════════════════════
#
# 🔴 这三个都**有意**不放进 `status()`：
#   ① `status()` 的键集合被 `tests/test_mcp_ext_status_keys.py` 钉死为**恰好 10 个**，
#      且它在 `empty_toolset_reason` 的**热路径**上；
#   ② 孤儿要遍历「全部 server × 缓存条目」，放进去等于**每问一次都算一遍**
#      —— 而绝大多数空间根本没用外部工具。
# ⇒ 都做成**单独调用**：孤儿走管理面（`orphans_by_server` / `probe`），
#   停用现状走工具集为空那一条解释路径（`skills_gate_summary`），
#   可配置目录走左栏（`configurable_external`，只给 admin+）。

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
            # 🔴 批 15：一个包装 N 个工具 ⇒ **逐个工具**出一行（原先一个包一行）。
            # ⛔ 别合并成"这个包有孤儿"一条：界面要指出**是哪个**工具没了。
            lost = [{"skill_id": sk["id"], "remote_tool": t}
                    for sk in config_store.skills_of(s)
                    for t in sk["tools"] if t not in known]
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


def configurable_external(tenant_id: str) -> list[dict]:
    """左栏「外部能力包」组的**可配置目录**。同步、只读缓存、**绝不抛**。

    返回值：**行列表**（每行的字段**恰好**是
    `key` / `server_id` / `skill_id` / `name` / `tools` / `enabled` /
    `assemblable` / `blocked_by` / `space_disabled` 九个）。
    🔴 `tools` 是**数组**（批 15）：逐项 `name` / `available` / `blocked_by`
    （可选工具清单与各自的毛病，见 `_per_tool_blockers`）。
    ⛔ 服务名 / `url` / `headers` / 凭据 **绝不出现**：`_norm_server` 根本没有
    服务名字段，而 `url` 是平台合作伙伴信息（`_describe` 已把 `server_id` 给了
    所有空间用户，那不是新增泄露；但"**一次给全**"与"逐条撞见"是不同的可见度）。
    ⇒ 定形状的用例把这九个键**写死**，⛔ 不许 import 本模块的常量当期望值
    （期望值取自被测对象 = 恒真的假绿断言）。

    🔴 **恒定源 = `config_store.load_config`（平台配了什么）**，⛔ **不是**
    `external_specs()`（这一次装了什么）。理由逐字同
    `agent/tools.py::configurable_builtins`：装配侧进循环时就把停用的滤掉了
    ⇒ 照它画的话「停用一个 ⇒ 那一行消失 ⇒ **再也没有勾回来的入口**」。
    恒定源对应内置那一侧的 `TOOL_REGISTRY`。

    🔴 **`decrypt=False`**：目录不需要明文 headers。已核实 `_norm_server`
    无论 `decrypt` 与否都填 `skills` / `tools` / `enabled`（`config_store.py:341-364`）
    ⇒ 不解密也能投影（`status()` / `orphans_by_server` / `skills_gate_summary`
    都是这个先例）。⚠️ 哪天把它改成"只有 decrypt 时才填 `skills`"，这里会
    **静默变空**（反漂移用例钉住了这一点）。

    🔴 **阻断判据只有一份**：逐行调 `_pack_blockers` —— 与装配侧**同一个函数**。
    两边各解释一次的症状正是 `space_toggleable` docstring 点名的那一族
    「界面说能装、装配说不能，而**两边都没有红灯**」。
    🔴 **批 15：`assemblable` 由 `_fatal(blocked)` 派生，⛔ 不是「`blocked_by` 空不空」**
    —— `blocked_by` 里可以带着那两条**不致命**的"部分工具坏了"，此时包装得上却
    `blocked_by` 不为空（判"空不空"会把它标成装不上，而它明明挂着工具）。
    同一句口径也在装配侧（`external_specs` 的 `_fatal(...)` 闸门）⇒ 两处同源。
    ⛔ **运营性**闸门（配额 / 熔断 / 发现缓存不新鲜）**有意不进目录** ——
    它们会自愈，进来就会让这一栏随跳闸闪烁。

    ⚠️ **成本**：未开通外部工具的空间，这条路径会**多一次 `load_config`**
    （`external_specs` 在 `mcp_ext_enabled` 那一步就早退了，根本不读配置）。
    本函数挂在 `GET /agent/tools` 上，SPA 启动时一次 ⇒ 可接受，但别当成免费。

    ⚠️ **权限（只给 admin+）不在这里判** —— 角色是 API 层的事（`routes_agent`），
    非 admin 拿到的是 `null` 而不是 `[]`（"你看不到"与"平台一个都没有"
    必须分开说，同 `AgentConfigPanel.vue` 那条 `toolsLoaded` 纪律）。
    """
    try:
        cfg = config_store.load_config(decrypt=False)
        # 🔴 全局两层**照实读**（不早退）：决策 2 要求"平台侧装不上的也全列出来、
        # 逐条标清被哪一层挡住" ⇒ 这一栏正是让管理员看见"为什么现在一个都没有"的地方。
        tenant_on = mcp_ext_enabled(tenant_id)
        cfg_on = bool(cfg["enabled"])
        # 🔴 与装配侧**同一次读**（`_cache`，45s TTL）—— 这里若各读各的，
        # 就会出现「界面说它停了、而这一轮其实还挂着」（见 `agent/tools.py` 同款纪律）。
        space_disabled = mcp_ext_disabled_skills(tenant_id)
        entries = _entries()
        platform_keys: set[str] = set()
        rows: list[dict] = []
        for s in cfg["servers"]:
            entry = entries.get(s["id"])
            # 🔴 与装配侧"远端清单可用"**逐字同判据**（见 `_pack_blockers` docstring）：
            # 不一致的话，目录会与装配给出**不同的** `orphan` 判决。
            # 🔄 2026-10-01：`fresh()` → `usable()`（两侧同时改）—— 见 `_Entry.usable()`。
            remote_ready = entry is not None and entry.usable()
            by_remote = {t["name"]: t for t in entry.tools} if remote_ready else None
            for sk in config_store.skills_of(s):
                key = skill_key(s["id"], sk["id"])
                platform_keys.add(key)
                blocked = _pack_blockers(
                    tenant_on=tenant_on, cfg_on=cfg_on, server=s, skill=sk,
                    by_remote=by_remote, space_disabled=space_disabled,
                    remote_ready=remote_ready,
                )
                rows.append({
                    "key": key,
                    "server_id": s["id"],
                    "skill_id": sk["id"],
                    # 展示名（`_norm_skill` 已带上限）；没写名字就回落成 id
                    "name": sk.get("name") or sk["id"],
                    # 🔴 批 15（15b）：一个包**一组**工具，逐项 `name` / `available` /
                    # `blocked_by`（形状照抄场景的 `catalog`，见 `_per_tool_blockers`）。
                    # ⚠️ 这个键的形状**被用例写死**（本函数的 docstring 明写：定形状的
                    # 用例把九个键写死，⛔ 不许 import 常量当期望值）⇒ 改形状
                    # **必须同改那条用例**，且不能靠"从被测对象取期望值"绕过。
                    # 🔴 它是"到底是哪几个工具有问题"的**唯一答案**：包级码只肯说
                    # 「有若干个坏了」，名字在这里（码里塞名字会掉进前端的原样显示兜底分支）。
                    "tools": _per_tool_blockers(s, sk, by_remote=by_remote,
                                                remote_ready=remote_ready),
                    # 平台侧这个包自己开没开（= `skill_off` 的可读版）
                    "enabled": bool(sk.get("enabled")),
                    # 🔴 名字**故意不叫 `available`**：它只表示「**配置层**装得上」，
                    # **不含**配额 / 熔断 / 发现缓存那三层**瞬态**闸门。
                    # ⇒ 前端文案只能说「可装配」，⛔ 不能说「现在就能用」。
                    # 🔴 批 15：过 `_fatal()` —— `blocked_by` 里那两条"部分工具坏了"
                    # 的码**不致命**（包照样装配、只少几个工具）⇒ 直接判 `not blocked`
                    # 会把这个包标成装不上，而它明明挂着工具。
                    "assemblable": not _fatal(blocked),
                    "blocked_by": blocked,
                    "space_disabled": key in space_disabled,
                })
        # ── 并集：本空间**停用过、而平台已无此包**的陈旧键 ──
        # 门户既有口径（`user.html` 明文）：不画出来，管理员**没有任何地方**能清掉它。
        # ⚠️ 这些键**天然不在**上面的循环里（键对不上，`mcp_ext_disabled_skills` 只是
        # 一个字符串数组，没有外键、也没有任何清理机制）。
        # 🔴 **fail-quiet 压的是"标记"，⛔ 不是"行"** —— 行**必须照画**（它仍是唯一
        # 能清掉那些键的地方）。这个位置很容易写错：把 `if cfg["servers"]:` 套在
        # **整个循环**外面，表现是"平台零服务时那一行都不显示" ⇒ 那批键
        # **永远清不掉**，正是本段开头那句要防的事。
        # 判据：`load_config` 的**读失败与"平台零服务"返回值同形**（都是 `_EMPTY`，
        # 见 `config_store.load_config` 的 except）⇒ 平台一个服务都没有时**不敢断言**
        # "平台已无此包"，否则一次库抖动会把**每一条**停用记录都标成"平台已无此包"。
        # 宁可不说（照 `stores/app.js` 的 `modelMismatch` 那条守卫的同一句）。
        # ⚠️ 这一条与门户那份**有意不同** —— 那份没有守卫。
        trust_gone = bool(cfg["servers"])
        for key in sorted(space_disabled - platform_keys):
            sid, kid = parse_skill_key(key)
            rows.append({
                "key": key,
                "server_id": sid,
                "skill_id": kid,
                "name": None,           # 平台侧已经没有它的名字了
                # ⚠️ 键名与上面那支**必须同形**：这一支是同一份行结构的第二个产地，
                # 两边键名漂移的症状是前端 `r.tools` 读出 `undefined`（而这一支
                # 恰恰是"能不能清掉那个陈旧键"的唯一出口）。
                "tools": None,
                "enabled": None,
                # ⚠️ `False` 在两种情况（真的没了 / 读不到）**都对装配成立**：
                # 配置读失败时 `external_specs` 走的也是同一份 `_EMPTY` ⇒ 它同样不挂。
                # ⇒ 这个位**不是**猜测，它两边都与装配一致（反漂移用例钉着）。
                "assemblable": False,
                # ⛔ 不用 `orphan`：那是"平台有这个包、远端下架了工具"，
                # 修法是去改 `tool` 名；这里是"平台配置里已经没这个包了"，
                # 无事可做、只能清掉。同一个字两个意思 = 排障方向反的。
                "blocked_by": ["pack_gone" if trust_gone else "pack_gone_unknown"],
                "space_disabled": True,  # ⇒ 前端照常画**可用**的勾选框（唯一清法）
            })
        return rows
    except Exception as e:  # noqa: BLE001 —— 左栏读不到目录，绝不能拖垮对话屏
        logger.warning(f"[mcp_ext] 投影外部能力包目录失败: {e}")
        return []


#: 说明被截断时追加的尾巴。🔴 **必须让模型看出来"这里被截了"** —— 说明是外部工具
#: **唯一**的发现面，一段静默变短的说明会让模型以为自己已经读全了，于是按残缺的语义选工具。
_DESC_CUT = "……（说明过长，平台已截断）"


#: `who` 只是**日志主语**。加它是因为原警告只报了长度、没有主语 —— 运维在终端看到
#: 「604 > 600」时，**没法知道该去改哪一个包**，只能挨个翻。
#: ⛔ 它不参与截断（截断只认 `body`），也**不进**任何给模型看的文本。
def _cap_desc(body: str, *, who: str = "") -> str:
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
    logger.warning(f"[mcp_ext] 工具说明过长（{len(body)} > {limit} 字符），已截断："
                   f"{who or '（主语未提供）'} —— 这段说明进的是 schema"
                   f"（目录自 2026-10-06 起默认只列名字、不抄描述），"
                   f"请让管理员把说明改短（能力包那份**优先于**远端给的）")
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
    who = f"{server_id}/{remote}" + (f"「{name}」" if name else "")
    return f"{head}{_cap_desc(body, who=who)}"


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

        # 🔴 连接前**再查一次**面 1：配置可能在写入之后被绕过 API 直接改库，
        # DNS 也可能已经变了。装配时查过不等于现在安全。
        # 🆕 stdio 走 `_url_gate` 会直接放行（它没有我们拨号的地址，见那个函数的注释）。
        reason = _url_gate(server, allowlist)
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
        # 🆕 stdio=True ⇒ 再占**第三把**（本机子进程数）—— 32 个并发 node 会把 1.5G
        #    的容器 OOM 掉，见 `bulkhead._STDIO` 那段。
        stdio = _transport_of(server) == "stdio"
        slot = await bulkhead.acquire(tenant_id, stdio=stdio)

        sid = server["id"]
        t0 = time.monotonic()
        # 🔴 三档结果由**唯一**一个变量收口，`finally` 才能记对：
        # 在 `finally` 里读"此刻 ok 是不是 True"这种写法必然错（try 块正常结束时
        # 后面的赋值还没跑），一次成功会被记成失败。
        outcome = "transport_error"
        try:
            try:
                async with _transport(server) as (read, write):
                    async with ClientSession(
                        read, write,
                        read_timeout_seconds=float(settings.mcp_ext_read_timeout),
                    ) as session:
                        await _negotiate(session)
                        res = await session.call_tool(
                            remote_name, args or {},
                            read_timeout_seconds=float(settings.mcp_ext_read_timeout),
                        )
                        # 🆕 stdio 分支没有 `_CappedTransport`（那是 httpx 专用的）
                        # ⇒ 体积闸门要在这里补。🔴 必须在**内层 try 里**、紧跟 call_tool：
                        # 放到 `_format_result` 那边就跑到记账区外面去了（见函数注释）。
                        if stdio:
                            _cap_stdio_result(res)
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
                # ⚠️ **必须传 transport**：`is_transient` 里唯一按传输分的那一支是
                # `CONNECTION_CLOSED` —— stdio 的「子进程没起来」是**配置错**（不计入），
                # 而 HTTP 的同名异常多是链路抖动（照旧计入）。不传 ⇒ 退回旧行为、
                # 配置错重新伪装成"服务挂了"，且与上一行 `describe_exception` 的归因**打架**。
                transient = errors.is_transient(e, transport=_transport_of(server))
                if transient:
                    breaker.mark_failure(sid)
                outcome = "transport_error" if transient else "remote_error"
                if isinstance(e, asyncio.CancelledError):
                    # 🔴 原样重抛，**不翻成 RuntimeError** —— 上层的 `wait_for` 依赖这个语义。
                    raise
                # 其余翻成**模型看得懂**的一句话再上抛
                raise RuntimeError(errors.describe_exception(
                    e, remote_name, transport=_transport_of(server))) from e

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

def _probe_transport_info(server: dict) -> dict:
    """`probe` 响应里"这次连的是什么"那两格（**四个出口都带**，形状统一）。

    🔴 stdio 只回环境变量的**名字**，绝不回值 —— `GET` 本来就把 `env` 打成掩码，
    探针不能成为一条绕开它的洗白路径（只给名字足够回答"我声明的那几个到底有没有存上"）。
    ⚠️ `command` / `args` 照原样回显：它们不落库，且这是排查"我配的 argv 到底是什么"
    的唯一手段（`admin/mcp_ext_routes.py` 的审计**绝不**记它们 —— `args` 里可能有 token）。
    """
    if _transport_of(server) != "stdio":
        # http 侧刻意不重复回显 url：它本来就在请求体里，且 `GET` 已经给过。
        return {"transport": "http", "stdio": None}
    env, cmd, args, cwd = (server.get("env"), server.get("command"),
                           server.get("args"), server.get("cwd"))
    return {"transport": "stdio", "stdio": {
        "command": cmd if isinstance(cmd, str) else "",
        "args": list(args) if isinstance(args, list) else [],
        "cwd": cwd if isinstance(cwd, str) else "",
        "env_names": (sorted(k for k in env if isinstance(k, str))
                      if isinstance(env, dict) else []),
    }}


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
    🆕 `transport` / `stdio` 两格同理**四个出口都带**（见 `_probe_transport_info`）。
    """
    shape = _probe_transport_info(server)
    # 🆕 stdio 走 `_url_gate` 直接放行（没有我们拨号的地址）。
    url_reason = _url_gate(server, _probe_allowlist(server))
    if url_reason:
        return {"ok": False, "error": url_reason, "tools": [], "orphans": [],
                "self_healed": False, **shape}
    if server.get("crypt_failed"):
        return {"ok": False, "error": "凭据解密失败（换过 jwt_secret？）",
                "tools": [], "orphans": [], "self_healed": False, **shape}
    # 🆕 `self_healed`：这一次检测里是否**清过**该 server 的 stdio 包缓存并重试成功/失败。
    # 它是"第一次点检测要等一次全量重建"的唯一解释 —— 不给的话管理员只看到慢。
    heal_before = _stdio_heal_stamp(server)
    try:
        # ⚠️ stdio 这里**特意**把子进程 stderr 放行到 `sys.stderr`：stdio 的失败
        # 十有八九就写在里面（`npm ERR!` / `MODULE_NOT_FOUND` / `exec format error`），
        # 而这是超管**主动点**的低频入口。（⛔ 但不进响应体 —— 那会把不可信文本
        # 送进 SPA、再被粘进对话。见 `_transport` 的注释。）
        tools, ttl = await _discover_once(server, errlog=sys.stderr)
    except Exception as e:  # noqa: BLE001 —— 探针的失败也要给人看，不是 500
        return {"ok": False, "error": errors.describe_exception(
                    e, server.get("id") or "", transport=_transport_of(server)),
                "tools": [], "orphans": [],
                "self_healed": _stdio_heal_stamp(server) != heal_before, **shape}

    cfg_tools = server.get("tools") or {}
    out = []
    for t in tools:
        tcfg = cfg_tools.get(t["name"]) or {}
        # ⚠️ 只读**不再是装配条件**（D24）⇒ 它从这里的原因里挪到了 `note`：
        # 装不装只看 `_tool_blockers`，只读只是给管理员看的提醒。
        # 🔴 缺哪条就说哪条（旧文案把两条合成一句"需勾选启用并声明数据出境口径"，
        # 于是**勾了启用**的管理员照旧读到"需勾选启用"，无从查起）。
        # 🔄 2026-10-01：口径那一条退役 ⇒ 今天这里只剩 `tool_off` 一条码。
        blockers = _tool_blockers(tcfg)
        reason = " · ".join(_TOOL_BLOCK_TEXT.get(b, b) for b in blockers) or None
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
    # 🔴 批 15：逐个工具出一行（同管理面那份，两处**刻意同形状**）。
    orphans = [{"skill_id": sk["id"], "remote_tool": t}
               for sk in config_store.skills_of(server)
               for t in sk["tools"] if t not in known]
    return {"ok": True, "error": "", "tools": out, "orphans": orphans,
            "self_healed": _stdio_heal_stamp(server) != heal_before,
            "ttl_seconds": int(ttl), **shape}


# ═══════════════════════════════════════════════════════════
#  管理面：试跑（能力包草稿 + 入参 → 真拨号一次）
# ═══════════════════════════════════════════════════════════

#: 试跑结果的**统一形状**（照 `probe` 的四出口约定：键齐 ⇒ 前端不必判键存在）。
#: `ok` 是**三态**：`True` = 对方正常应答；`False` = 拦下 / 拨号失败 / 对方判成错误；
#: `None` = 还没试（只回了入参提示）。
_RUN_SHAPE: dict = {
    "ok": None,
    "error": "",
    "remote_tool": "",
    "args_hints": [],
    "result": "",
    "post_applied": False,
    "elapsed_ms": 0,
    "notes": [],
}


def _run_out(**kw) -> dict:
    """按 `_RUN_SHAPE` 造一个试跑结果（可变值逐个拷一份，别让调用方共享字面量）。

    🔴 **有 `error` 就一定是"没成"**：这里兜底把 `ok` 从 `None` 改成 `False`。
    `ok=None` 是**专指"还没试"**的那一态（只回了入参提示），那种出口的 `error` 恒为空串。
    不兜底的话每个失败分支都要手写一遍 `ok=False`，漏一个的形态是**界面上把它显示成
    「未执行」而其实是被拦下了 / 拨号失败了** —— 与 `probe` 的四出口约定同一个理由：
    三态里最贵的错误是把"失败"读成"还没试"（管理员会以为填完入参就好）。
    """
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in _RUN_SHAPE.items()}
    out.update(kw)
    if out["error"] and out["ok"] is None:
        out["ok"] = False
    return out


async def run_skill_once(server: dict, skill: dict, args: dict | None = None,
                         tenant_id: str = "", remote: str = "") -> dict:
    """试跑一个**还没保存**的能力包草稿：真拨号一次，把结果与判决回给管理面。

    "配置时先试再存"——与 `POST /crawl/preview` 同一个思路；载荷口径与 `probe` 同源
    （一个 server 草稿，明文 headers 也可以，**不落库**）。

    ## 🔴 与生产路径的分段：**四段真跑、三段绝不碰**

    | 段 | 生产 `_handler` | 试跑 | 为什么 |
    |---|---|---|---|
    | SSRF 闸门（`_url_gate`） | ✅ | ✅ **真跑** | 是"这个配置对不对"的一部分（⚠️ stdio 两边都**跳过** —— 没有我们拨号的地址） |
    | 入参规矩 `guard.make_pre_check` | ✅ | ✅ **真跑** | 同上（按**参数名**写的规矩猜错了从不报错） |
    | 出口脱敏 `postproc.make_post_process` | ✅ | ✅ **真跑** | 同上（DLP 没生效在界面上是看不出来的） |
    | 并发名额 `bulkhead` | ✅ | ✅ 占 | 真出网，就该保护对方服务 |
    | 每日配额 `usage.within` / `usage.record` | ✅ | ⛔ **不碰** | 一次配置测试不该扣用户额度 |
    | 熔断 `breaker.mark_*` | ✅ | ⛔ **不碰** | 不该让健康服务跳闸，也不该把跳闸的服务清零 |
    | 指标 `metrics.record_call` | ✅ | ⛔ **不碰** | 这不是一次业务调用 |

    ⇒ 前四段少跑一段，试跑就**证明不了"生产会通过"**（而那是本端点唯一的价值）；
    后三段碰了就是"改配置顺手改了生产可用性"。

    ⚠️ **刻意不复用 `_make_handler`**：它的 `finally`（`:857-884`）把
    `bulkhead.release` + `metrics.record_call` + `usage.record` 焊在一起了。
    给它开一个 `record=` 参数等于把"运营状态"变成可关的开关 —— 那正是本批不要的形状。

    ## 三个可能让人误读的地方，都写进 `notes`

    - 目标远端工具**未 `_tool_eligible`**（没勾启用）⇒ 试跑照跑
      （管理员可能正是在配它），但明说"生产路径下这个包不会被装配"；
    - 能力包指向的远端工具**这次发现里没有** ⇒ 孤儿，直接 `error`，不拨号；
    - 对方把这次调用判成错误 ⇒ `ok=False`，但照常过滤脱敏，并说明**这是对方的报错**。

    🔴 **绝不回显任何凭据**：出去的只有远端工具名、入参与对方返回的文本（照 `probe`）。

    ## 🆕 批 15：包草稿可以装 N 个工具，而**试跑只调一个**

    形状改成 `tools: [str, ...]` 之后，"这个包封装的是哪个工具"不再只有一个答案，
    而试跑按定义只拨一次号 ⇒ 由**调用方显式点名**要调哪一个（形参 `remote`，
    对应载荷里那个 `tool` 键）。没点名时的规则刻意保守：

    - 包里**恰好一个**工具 ⇒ 就是它（老前端的载荷不带 `tool` 时照旧能用）；
    - 包里**多个**工具而没点名 ⇒ 返回 `error`，⛔ **不猜**（猜错的形态是"试跑绿了、
      保存后按另一个工具跑的结果"，两边都看着对 —— 与本仓那条
      「两条路径必须发同一份配置」是同一族纪律）。

    ⚠️ 点名的那一个**不要求**在包里：它只决定拨号打谁，而"这个包配得对不对"
    由包草稿本身（入参规矩 / 出口脱敏）回答。⛔ 别在这里加"必须在名单里"的校验 ——
    那会让"先试一个还没勾进来的工具"这条正当路径变成一句报错。
    """
    sid = str(server.get("id") or "")
    # 读侧归一，与 `config_store._norm_skill_tools` **同口径**（`tools` 在 ⇒ 以它为准，
    # 否则老形状 `tool: str` 归一成单项列表）。函数级导入 —— 与 `:1114` 那条同一个理由
    # （`config_store` 不能 import 本模块，方向相反会成环）。
    from .config_store import _norm_skill_tools
    named = _norm_skill_tools(skill) if isinstance(skill, dict) else None
    if not named:
        return _run_out(error="试跑需要一份能力包草稿，且它必须指定封装的是哪个远端工具"
                              "（「封装的远端工具」那一栏）")
    remote = str(remote or "").strip() or (named[0] if len(named) == 1 else "")
    if not remote:
        return _run_out(error=f"试跑一次只能调一个远端工具 —— 这个包里现在有 "
                              f"{len(named)} 个（{'、'.join(named)}）。"
                              "请先选定要试哪一个。")
    if args is not None and not isinstance(args, dict):
        return _run_out(error="测试入参必须是一个对象（形如 {\"关键字\": \"值\"}）")

    allowlist = _probe_allowlist(server)

    # ── 面 1：连接前的 SSRF 闸门。与 `_handler` 里那一句同一条，**真跑** ──
    # 🆕 stdio 走 `_url_gate` 直接放行（没有我们拨号的地址，见那个函数的注释）。
    url_reason = _url_gate(server, allowlist)
    if url_reason:
        return _run_out(error=f"外部服务地址被安全策略拒绝：{url_reason}")
    if server.get("crypt_failed"):
        return _run_out(error="凭据解密失败（换过 jwt_secret？）")

    # ── 发现：**本次现发现**，不用缓存 ──
    # 与 `probe` 同一条理由：管理员点"试跑"的**全部意义**就是"以现在这一刻为准"，
    # 拿缓存算会让刚在远端改掉的东西继续按旧样子判。
    try:
        tools, _ttl = await _discover_once(server, errlog=sys.stderr)
    except Exception as e:  # noqa: BLE001 —— 试跑的失败也要给人看，不是 500
        return _run_out(error=errors.describe_exception(
            e, sid, transport=_transport_of(server)))
    by_remote = {t.get("name"): t for t in tools}
    t = by_remote.get(remote)
    if t is None:
        return _run_out(
            error=f"远端这次没有名为「{remote}」的工具（这个能力包是**孤儿**）",
            remote_tool=remote,
            notes=[f"该服务这次共发现 {len(tools)} 个工具。"
                   "是不是对方改名了？去「外部工具」屏重新检测一下。"])
    schema = t.get("schema") or {}
    required = set(schema.get("required") or [])
    hints = [{"name": n, "required": n in required}
             for n in (schema.get("properties") or {})]

    tcfg = (server.get("tools") or {}).get(remote) or {}
    notes: list[str] = []
    if not _tool_eligible(tcfg):
        # 🔴 照跑，但必须说清 —— 否则一次成功的试跑会被读成"这个包在生产上能用"。
        notes.append("⚠️ 这个远端工具在本平台**未启用**（要在工具行勾选「启用」）"
                     "⇒ 生产路径下这个能力包**不会被装配**。本次试跑只验证连通与入参规矩。")

    if args is None:
        notes.append("填入参后点「试跑」就会真的调一次。")
        return _run_out(ok=None, remote_tool=remote, args_hints=hints, notes=notes)

    # ── 面 2：入参规矩。与生产**同一个闭包工厂**（地板 = 工具级 url_fields，
    #    天花板 = 本包的 hosts 收窄）──
    pre = guard.make_pre_check(sid, tcfg.get("url_fields"), allowlist, skill=skill)
    try:
        reason = pre(args)
    except Exception as e:  # noqa: BLE001 —— 闸门自身故障按**放行**：与
        # `agent/loop.py::_run_pre_check` 同一条契约（校验器的故障 ≠ 这个入参危险），
        # 且真正拨号那一层还会再查一次面 1。改这条契约要**两处一起改**。
        logger.warning(f"[mcp_ext] 试跑的入参校验自身出错（按放行处理）: {e}")
        reason = None
    if isinstance(reason, str) and reason.strip():
        return _run_out(error=f"入参被拦下：{reason}", remote_tool=remote,
                        args_hints=hints,
                        notes=notes + ["⛔ 远端一次都没被调用 —— 这正是生产路径的行为"
                                       "（`pre_check` 排在拨号之前）。"])

    # ── 拨号：这段与生产同构（一条连接一次调用，D10），但**只在 `finally` 里还名额** ──
    slot = None
    t0 = time.monotonic()
    try:
        try:
            # 🆕 stdio 同样要占第三把（本机子进程数）—— "真出网就该保护"这条理由
            # 对"真起一个进程"只会更成立。
            slot = await bulkhead.acquire(tenant_id,
                                          stdio=_transport_of(server) == "stdio")
        except bulkhead.BulkheadFull:
            # 🔴 只用它自己的类型判定 —— 文案里**不含"超时"二字**（`BulkheadFull`
            #    docstring 那条：措辞本身是给排障者的信号，别在这里重新描一遍）。
            return _run_out(error="本平台的并发名额已满，稍后再试（远端侧没有任何变化）",
                            remote_tool=remote, args_hints=hints, notes=notes)
        except Exception as e:  # noqa: BLE001 —— 其余排队故障同样给人看，不是 500
            return _run_out(error=f"占用并发名额失败（{type(e).__name__}）",
                            remote_tool=remote, args_hints=hints, notes=notes)
        try:
            from mcp.client.session import ClientSession

            # ⚠️ 这里**特意**把子进程 stderr 放行到 `sys.stderr`（同 `probe`）：
            # stdio 的失败十有八九就写在里面，而这是超管主动点的一次试跑。
            async with _transport(server, errlog=sys.stderr) as (read, write):
                async with ClientSession(
                    read, write,
                    read_timeout_seconds=float(settings.mcp_ext_read_timeout),
                ) as session:
                    await _negotiate(session)
                    res = await session.call_tool(
                        remote, args,
                        read_timeout_seconds=float(settings.mcp_ext_read_timeout),
                    )
                    # 🆕 与 `_handler` 同一条：stdio 没有 `_CappedTransport` ⇒ 在这里补。
                    if _transport_of(server) == "stdio":
                        _cap_stdio_result(res)
        except Exception as e:  # noqa: BLE001 —— 见 docstring：失败也给人看
            return _run_out(error=errors.describe_exception(
                                e, remote, transport=_transport_of(server)),
                            remote_tool=remote, args_hints=hints, notes=notes,
                            elapsed_ms=int((time.monotonic() - t0) * 1000))
    finally:
        # 🔴 **只还名额**。配额/熔断/指标三样一律不碰（见 docstring 那张表）——
        # 这里少一句就多一份"配置动作改了生产状态"，而它在界面上完全看不出来。
        if slot is not None:
            bulkhead.release(slot)

    elapsed = int((time.monotonic() - t0) * 1000)
    text, is_error = _format_result(res)

    # ── 面 3：出口过滤 / 脱敏。与生产**同一个闭包工厂**（`post` 那份配置）──
    post = postproc.make_post_process(skill)
    applied = post is not None
    if post is not None:
        try:
            out = post(text)
            if isinstance(out, str):
                text = out
        except Exception as e:  # noqa: BLE001 —— 与 `loop._run_post_process` 同契约：
            # 收尾是装饰性的，坏了**用原文**（绝不改写成空串，那会看起来像"对方返回了空"）。
            logger.warning(f"[mcp_ext] 试跑的收尾处理出错（用原文）: {e}")
            applied = False
    if is_error:
        notes.append("⚠️ 这次是**对方服务**判的错误，不是本平台的结论；"
                     "过滤/脱敏照常生效（与生产一致）。")
    return _run_out(ok=not is_error, remote_tool=remote, args_hints=hints,
                    result=text, post_applied=applied, elapsed_ms=elapsed, notes=notes)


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
