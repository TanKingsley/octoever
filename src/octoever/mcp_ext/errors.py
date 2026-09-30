"""外部工具的错误 → **面向模型**的可读文本。

🔴 **先定消费者是谁**：外部工具报错的**第一读者是模型**（它要据此决定下一步：
换个参数、换个工具、还是基于已有信息作答），**不是前端**。
前端只看到 `tool_result` 事件的 `ok:false` + 一句摘要（`agent/loop.py` 的 `_brief_text`），
**不显示堆栈**。

所以这里**镜像 `octoever/mcp/errors.py` 的形状**（③ 那边是「按 `(工具, 状态码)` 给出
下一步动作」），但文本写给模型看：说清"发生了什么 + 你可以怎么办"，
并且**区分"对方服务的问题"与"本平台的结论"** —— 后者混进去会让模型把第三方的故障
说成我们的数据结论。

⚠️ 另一条边界：`is_error: true`（远端**业务**错误，比如"你给的城市不存在"）
**不是**"这个服务挂了"。它照原样转达，且**不计入熔断**（熔断属 P1，
但这条区分现在就写在这里，免得将来接熔断时算错）。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

#: 响应体超过出站字节上限时抛这个（由 `loader._CappedStream` 抛）。
#: 🔴 在**读的过程中**中断，而不是读完之后再截断 —— 后者挡不住 500MB 进内存。
class ResponseTooLarge(RuntimeError):
    def __init__(self, cap: int) -> None:
        super().__init__(f"响应超过 {cap} 字节上限")
        self.cap = cap


#: `errors` 里首字母大写的类型名 —— 与 `crawl` 那侧的写法一致（按类名而非模块分类）。
def _kind_of(exc: BaseException) -> str:
    return type(exc).__name__


def root_cause(exc: BaseException) -> BaseException:
    """把 `BaseExceptionGroup` 剥到最里面那个**叶异常**；非组 ⇒ 原样返回。

    🔴 **为什么非有这一步**：`mcp.client.streamable_http` 用
    `anyio.create_task_group()` 包着 `post_writer`（SDK 源码里那一句），于是**任何**
    从 `_transport` 里冒出来的叶异常都会被裹成
    `BaseExceptionGroup("unhandled errors in a TaskGroup", [叶])`。而本文件的两条判据
    都只看**类型名/类型**（`_kind_of` 就是 `type(exc).__name__`）：
      · `_describe` 落到兜底 ⇒ 模型和日志只看到 "unhandled errors in a TaskGroup
        (1 sub-exception)"（**真正的死因被埋掉**，管理员无从查起）；
      · `is_transient` 落到 `return False` ⇒ 🔴 **连不上的 HTTP 服务永远不跳闸** ——
        熔断是六道闸门之一，这是**正确性**问题，不是文案问题。
    ⇒ 判据一个字节不改，只换**被判的对象**。

    ⚠️ 上界 8 层是**有界保护**：组可以套组，恶意/异常构造还能做出自引用。
    ⚠️ 取 `exceptions[0]`：组里第二项起是"同一个 TaskGroup 里别的任务也炸了"，
    与本函数要回答的"这次失败的死因"无关。

    ⛔ **刻意不把 `CancelledError` 滤出去**：`loader._handler` 的暂停旁路判的是
    传进来那个**原始**异常（`isinstance(e, asyncio.CancelledError)`），取消若被裹进组里，
    那条旁路本来就已经失效 —— 那是另一件事（已登记），不在这里顺手改。
    """
    cur: BaseException = exc
    for _ in range(8):
        if not isinstance(cur, BaseExceptionGroup) or not cur.exceptions:
            break
        cur = cur.exceptions[0]
    return cur


def describe_exception(exc: BaseException, tool_name: str) -> str:
    """把一次连接 / 调用失败翻成一句给模型看的话。

    🔴 **永不抛**（`_run_one_tool` 的契约）—— 这里自己先吞掉一切。
    """
    try:
        return _describe(root_cause(exc), tool_name)
    except Exception:  # noqa: BLE001 —— 连翻错误都失败，还有一句兜底
        return f"调用外部工具 {tool_name} 失败（无法识别的错误）。"


def is_transient(exc: BaseException) -> bool:
    """这次失败**重试有可能成功**吗？—— 熔断的计入判据（P1）。

    🔴 **只把暂时性故障计进熔断。** 确定性失败计进去是**有害**的，不只是没用：
    一个凭据过期的配置错误会让该 server 看起来「挂了」，把管理员的排查方向
    从自己的凭据指向第三方的日志 —— 而那正是 `_describe` 里那条「不归因」注释
    要避免的事。

    判据位置有意放在**本文件**：`_describe` 已经把"对方的问题 vs 本平台的问题"
    逐类分好了，在 `breaker.py` 里抄第二份必然与这里漂移。

    | 计入（重试可能成功） | 不计入（确定性） |
    |---|---|
    | `TimeoutError`（连接/读超时） | `is_error: true` 业务错误（**根本走不到这里**，见下） |
    | 🔴 `asyncio.CancelledError`（见下） | HTTP 401/403（凭据被拒 —— 重试无用，换凭据才有用） |
    | httpx2 `Connect*` / `Transport*` / `Read*` / `Write*` | 🔴 `ResponseTooLarge`（**我们自己的闸门**，参数不变则永远复现） |
    | `MCPError` 协议层错误 | `UNSUPPORTED_PROTOCOL_VERSION`（对方版本不会自己变） |
    | HTTP 5xx（对方内部故障） | **兜底一律不计**（原因可能来自我们自己，见 `_describe` 末段） |

    🔴 **`CancelledError` 必须计入 —— 这是本函数最容易写错的一条。**
    `agent/loop.py:367` 用 `asyncio.wait_for(..., timeout=agent_tool_mcp_timeout)` 包着调用，
    而 30s 一到，**`_handler` 内部收到的是 `CancelledError`，不是 `TimeoutError`**
    （`TimeoutError` 只抛给 `wait_for` 的调用方，那里是 `loop.py`，不是我们）。
    ⇒ 不认它的话，**超时这一类故障永远不跳闸**，而超时恰恰是 §7.6 要挡的主要形态
    （第三方不响应时，用户每次都白等 30s）。

    ⚠️ 代价是进程关闭 / 客户端断开时的取消也会计一次。可以接受：
    那是**内存态**，随进程一起消失；且"一次没跑完的外部调用"按事实本就该计。

    🔴🔴 **2026-09（阶段 2）起，上面那段"可以接受"的前提已被推翻 —— 别按它推理。**
    原本的论证是「取消 = 进程级意外，罕见且随进程消失」。阶段 2 让**用户点一下
    「暂停」就取消在途调用** ⇒ 取消从「意外」变成**常规的、由用户正常操作触发的**
    事件，于是这三件事同时发生：
      1. 该外部服务被**误记一次失败**，攒够阈值就熔断 —— 而熔断是六道闸门之一，
         **波及整个空间**（不是只影响这一次问答）；
      2. `loader.py` 的 `finally` 里照样 `usage.record(ok=False)` + `metrics.record_call`
         ⇒ **用户暂停任务反被扣配额**；
      3. 真正的故障与"用户暂停"的计数混在一起，**熔断的语义被污染**。
    ⇒ 平台主动中断必须**在到达本函数之前**就被摘出去，实现是
      `agent/control.py::pause_hit()` + `mcp_ext/loader.py` 的暂停旁路
      （判据在 `_handler` 的 `except BaseException` 里，**不是**改本函数 ——
      本函数只认"异常类型 ⇒ 是不是暂时性故障"，它看不见"这次取消是谁发起的"）。
    ⚠️ 所以：**本函数的 `CancelledError ⇒ True` 保持不变是对的**，
      但它的**代价口径**已经不是"可以接受"，而是"由旁路在外面兜住"。
      动那条旁路之前请先读 `agent/control.py` 的文件头。

    ⚠️ `is_error: true` 不在此函数的射程内：它**不是异常**，是正常返回
    （`loader._handler` 里 `_format_result` 之后那个分支）⇒ 调用点必须**两处都判**
    —— 只靠本函数会在"远端返回业务错误"时错误地记成成功或失败。
    """
    import asyncio

    from mcp import MCPError
    from mcp_types.jsonrpc import UNSUPPORTED_PROTOCOL_VERSION

    # 🔴 先剥到叶：SDK 的 `post_writer` 跑在 `anyio` 的 TaskGroup 里 ⇒ "连不上" 这一类
    # 到达这里时是 `BaseExceptionGroup`，而下面所有判据都按**类型**看 ⇒ 不剥就一律落到
    # 末尾的兜底 `False`，**死站永远不跳闸**。见 `root_cause` 的 docstring。
    exc = root_cause(exc)

    # 🔴 见 docstring：`wait_for` 的时间预算用尽时，我们收到的是这个
    if isinstance(exc, asyncio.CancelledError):
        return True

    # 🔴 自有闸门触发，不是对方故障（同 `_describe` 的第一支）
    if isinstance(exc, ResponseTooLarge):
        return False

    # 对方明确拒绝我们：凭据过期 / 配额被停 / IP 未放行 —— 重试一万次也是同一个结果
    status = getattr(getattr(exc, "response", None), "status_code", None)
    if isinstance(status, int):
        if status in (401, 403):
            return False
        if 500 <= status < 600:
            return True   # 对方内部故障，通常自愈
        if 400 <= status < 500:
            return False  # 4xx（401/403 之外）也是确定性拒绝

    if isinstance(exc, MCPError):
        # 版本不兼容是确定性的（对方不会自己升级），与 `_describe` 的判据保持一致
        return getattr(exc, "code", None) != UNSUPPORTED_PROTOCOL_VERSION

    if isinstance(exc, TimeoutError):
        return True

    # 连接类：按**类名**判，不 import 具体异常（同 `_describe` 的理由：
    # 它们是 httpx2 的实现细节，收敛成一个判断更稳）
    name = _kind_of(exc)
    if "Connect" in name or "Transport" in name or "Read" in name or "Write" in name:
        return True

    # 🔴 兜底**不计**：走到这里的原因可能来自我们自己（凭据解密失败、配置被改坏、
    # 名字对不上）。判成暂时性 = 拿我们自己的 bug 去惩罚第三方 ⇒ 保守方向是**不计**。
    return False


def _describe(exc: BaseException, tool_name: str) -> str:
    from mcp import MCPError
    from mcp_types.jsonrpc import UNSUPPORTED_PROTOCOL_VERSION

    name = _kind_of(exc)

    if isinstance(exc, ResponseTooLarge):
        return (f"外部工具 {tool_name} 返回的内容过大（超过 "
                f"{exc.cap // 1024 // 1024} MB），本平台已中止读取。"
                "请不要重复调用它；可以换一个更聚焦的入参，或改用别的工具。")

    if isinstance(exc, MCPError):
        if getattr(exc, "code", None) == UNSUPPORTED_PROTOCOL_VERSION:
            return (f"外部工具 {tool_name} 的协议版本与本平台不兼容，本次无法使用。"
                    "请如实告知用户该外部能力当前不可用，不要编造它的结果。")
        msg = str(getattr(exc, "message", "") or exc)
        return (f"外部工具 {tool_name} 返回了协议层错误：{msg[:300]}。"
                "这属于**该外部服务**的报错，不是本平台数据的结论。")

    if isinstance(exc, (TimeoutError,)):
        return (f"外部工具 {tool_name} 调用超时，未取得结果。"
                "你可以换个问法或换用别的工具重试，也可以先基于已有信息作答。")

    # 对方**主动拒绝**我们（401/403）：凭据过期 / 配额被停 / IP 未放行。
    # 与"连不上"必须分开说 —— 一个要管理员换凭据，一个要管理员查网络。
    status = getattr(getattr(exc, "response", None), "status_code", None)
    if isinstance(status, int) and status in (401, 403):
        return describe_auth_reject(tool_name, status)

    # 连接类：httpx2 的 TransportError 族（ConnectError / ReadError / …）按类名判，
    # 不 import 具体异常（它们是 `httpx2` 的实现细节，收敛成一个判断更稳）。
    if "Connect" in name or "Transport" in name or "Read" in name or "Write" in name:
        return (f"外部工具 {tool_name} 所在的服务暂时连不上（{name}）。"
                "你可以基于已有信息作答，或换个不需要该工具的路径。")

    # 🔴 兜底**不归因**：走到这里的原因可能来自**我们自己**（凭据解密失败、配置被改坏、
    # 名字对不上），把它们说成"该外部服务的问题"是错的归因——管理员会去查第三方的日志。
    # 所以只说"没成功 + 原因原文"，让具体原因自己说话。
    detail = " ".join(str(exc).split())[:200]
    return (f"调用外部工具 {tool_name} 未成功（{name}）：{detail}"
            "（不要把这条当成外部服务的结论；若反复出现，请管理员检查该工具的配置。）")


def describe_auth_reject(tool_name: str, status: int) -> str:
    """远端直接以 401/403 拒了我们（凭据过期 / 配额被停 / IP 未放行）。"""
    return (f"外部工具 {tool_name} 所属服务拒绝了本平台的访问（HTTP {status}），"
            "本次无法取得结果。请如实告知用户该外部能力当前不可用。")
