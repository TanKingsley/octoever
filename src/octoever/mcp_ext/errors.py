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


def describe_exception(exc: BaseException, tool_name: str) -> str:
    """把一次连接 / 调用失败翻成一句给模型看的话。

    🔴 **永不抛**（`_run_one_tool` 的契约）—— 这里自己先吞掉一切。
    """
    try:
        return _describe(exc, tool_name)
    except Exception:  # noqa: BLE001 —— 连翻错误都失败，还有一句兜底
        return f"调用外部工具 {tool_name} 失败（无法识别的错误）。"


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
