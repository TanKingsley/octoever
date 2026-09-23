"""外部工具的 SSRF 闸门 —— **两个面**都要查（设计稿 §5.1 / D6 + D20）。

| 面 | 是什么 | 谁去请求 |
|---|---|---|
| **面 1** | 我们要连的地址（MCP server 的 URL） | **我们** |
| **面 2** | **工具参数里的 URL** | **远端** |

## 🔴 面 1：绝不重写判定函数，但**必须两个解析器都问**

判定（"这个 host 算不算内网"）**只 import** `crawl/security.py::is_internal_host` ——
它修过绕过漏洞（判据从正则改成 `socket.inet_aton`，四种非标准 IPv4 写法曾全部绕过），
在 MCP 模块里再写一份 = 必然漂移，且方向是**漏判**。
⚠️ 那次修复明确**只改了 `is_internal_host`** —— 别顺手去改 `extract_host`。

但"从 URL 里取出 host"这件事有**两个**不同的解析器在跑，只看一个就会被**解析器差异**绕过：

| 输入 | `extract_host`（本仓的启发式，为任意文本设计） | `urlsplit().hostname`（URL 规范，**httpx 用的就是它**） |
|---|---|---|
| `http://example.com@127.0.0.1/x` | `127.0.0.1` | `127.0.0.1` |
| **`http://127.0.0.1#@evil.com/`** | **`evil.com`**（公网 ⇒ 放行） | **`127.0.0.1`**（httpx 真的会连它） |

⇒ 判据是 **`_candidate_hosts()`：两个解析器给出的 host 全都要过闸，任一落在内网就拒**。
多拒一个写法，代价是管理员改配置；漏掉一个，代价是内网被穿透。

## 🔴 面 2：为什么"远端去请求，所以我们查了也没用"是错的

政企场景里那个 MCP server **往往就部署在同一内网**（甚至同一个集群）。于是模型生成
`http://127.0.0.1:8000/api/v1/...` ⇒ **远端以它的身份（内网互信 / 无认证）去请求我们的 API**
= **经第三方绕回打自己**。所以入参校验不是"帮远端挡枪"，是保护我们自己。

**哪些参数是 URL：由管理员在配置里写死**（`tools[名].url_fields`）。
⛔ **绝不"正则扫参数里所有像 URL 的串"** —— 既漏（编码/拼接就绕过）又误（正文里的链接被拦），
而且它给出的是**虚假的覆盖感**（同一个教训见设计稿 §5.5）。

## 内网白名单（超管配 host 后缀）

很多企业内部 MCP 就在内网 ⇒ 允许，但走**显式白名单**。
🔴 **白名单只对"已被判为内网"的 host 生效**，绝不扩宽公网侧、
**绝不放宽 `is_internal_host`**。条目 = 精确主机名或域后缀
（`corp.local` ⇒ `*.corp.local` 放行），匹配直接复用 `crawl/security.py::host_in_allowed`。
⚠️ 写 `*.corp.local`（带星）**会被 `config_store` 拒绝** —— `*` 不是通配语法，
条目本身就是含子域语义，带上星会永不命中；写法与归一规则见 `config_store._norm_allow_entry`。
⚠️ **不支持 CIDR** —— 那要新写一段网段匹配 = 又一份判定实现。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from urllib.parse import urlsplit

from ..crawl.security import extract_host, host_in_allowed, is_internal_host

logger = logging.getLogger(__name__)

_ALLOWED_SCHEMES = ("http", "https")


def _scheme_of(url: str) -> str:
    """取 scheme。用 `urlsplit`（URL 规范），不自己找 `://` —— 后者对
    `HTTP://` / 前导空白 / 畸形串的处理与真实解析器不一致。"""
    try:
        return (urlsplit(url).scheme or "").strip().lower()
    except ValueError:
        return ""


def _url_host(url: str) -> str:
    """URL 规范意义上的 host（**httpx 用的就是这个**）。取不到（畸形/无 host）返回空串。

    `urlsplit` 会剥掉 userinfo（`user:pw@`），这正是它与 `extract_host` 的分歧来源。
    `http://[::1` 这类畸形 IPv6 会抛 `ValueError` ⇒ 当"取不到"处理（调用侧会拒）。
    """
    try:
        return urlsplit(url).hostname or ""
    except ValueError:  # pragma: no cover —— 畸形 IPv6 等
        return ""


def _candidate_hosts(value: str) -> list[str]:
    """一个地址串**所有可能的 host 解读**（去重保序）。

    两个解析器都算 —— 见模块 docstring 里那张表：只看一个会被解析器差异绕过
    （`http://127.0.0.1#@evil.com/` 在 `extract_host` 下是 `evil.com`，
    在 httpx 眼里是 `127.0.0.1`）。
    """
    out = [h for h in (_url_host(value), extract_host(value)) if h]
    return list(dict.fromkeys(out))


def host_allowed(host: str | None, allowlist) -> bool:
    """host 能不能连：**公网一律放行；内网要看白名单**。

    这是全模块唯一的"放不放行"判据，面 1 与面 2 共用 —— 两条路径的判定**必须**同源，
    否则"配得进去但调不动"或者反过来的分叉就会出现。
    """
    if not host:
        return False
    if not is_internal_host(host):
        return True
    return host_in_allowed(host, allowlist)


def check_url(url: str, allowlist) -> str | None:
    """面 1：校验一个**要连的地址**。返回 `None` = 放行，否则返回一句人话原因。

    写配置时跑一次（给管理员即时反馈），**发起连接前再跑一次** ——
    DNS 会变、配置也可能被绕过 API 直接改库。
    """
    raw = (url or "").strip()
    if not raw:
        return "地址为空。"
    scheme = _scheme_of(raw)
    if scheme not in _ALLOWED_SCHEMES:
        return f"只支持 http / https 地址（收到 {scheme or '无 scheme'}）。"
    # 🔴 面 1 是**我们**去连，而连它的 httpx 按 URL 规范解析 ⇒ 必须要求
    # `urlsplit` 能取到 host。只看 `extract_host` 的话，`http://` 也算"有 host"（它返回 `http`），
    # 于是配置里一个连不上的垃圾地址会被放行到连接期才炸。
    if not _url_host(raw):
        return "地址里解析不出主机名（请写成像 https://host/path 这样）。"
    for host in _candidate_hosts(raw):
        if not host_allowed(host, allowlist):
            if not allowlist:
                return (f"地址 {host} 指向内网/环回地址，已被拒绝。"
                        "若这是内网服务，请由超级管理员把它的主机名加进「内网地址白名单」。")
            return (f"地址 {host} 指向内网/环回地址，且不在内网白名单内，已被拒绝。"
                    f"当前白名单：{'、'.join(map(str, allowlist))}。")
    return None


def make_pre_check(server_id: str, url_fields, allowlist) -> Callable[[dict], str | None]:
    """面 2：造一个 `ToolSpec.pre_check` 闭包。

    `url_fields` 是管理员为**这个工具**写死的「哪些入参是 URL」的字段名列表。

    🔴 **返回文本 = 拒绝**（那段文本按正常工具结果回喂给模型），返回 `None` = 放行 ——
    与 `_run_one_tool` 的"永不抛"契约一致，模型能看到原因并换个做法（换地址 / 换工具）。
    🔴 拒绝时**远端一次都不会被调用**（调用点在 `_run_one_tool` 里排在 pre_check 之后）。
    """
    fields = [f for f in (url_fields or []) if isinstance(f, str) and f]

    def _pre_check(args: dict) -> str | None:
        for field in fields:
            value = (args or {}).get(field)
            if not isinstance(value, str) or not value.strip():
                continue
            # 🔴 面 2 是**远端**去请求，我们不知道它用哪个解析器 ⇒
            # `_candidate_hosts` 给出的每种解读都要过闸（任一落在内网就拒）。
            hosts = _candidate_hosts(value)
            if not hosts:
                # 连"像 host"的东西都取不出来 ⇒ 放行：让远端去报它自己的参数错误，
                # 我们不在这里做"像不像 URL"的猜测（设计稿 §5.5）。
                continue
            scheme = _scheme_of(value)
            if scheme and scheme not in _ALLOWED_SCHEMES:
                return (f"参数 {field} 只支持 http / https 地址（收到 {scheme}），"
                        f"本次未调用外部服务。请改用其它地址或其它工具。")
            blocked = next((h for h in hosts if not host_allowed(h, allowlist)), "")
            if not blocked:
                continue
            logger.warning(f"[mcp_ext] pre_check 拦下内网入参 server={server_id} "
                           f"field={field} host={blocked} 全部解读={hosts}")
            return (f"参数 {field} 指向内网/环回地址（{blocked}），已被本平台的安全策略拒绝，"
                    f"本次**未调用**外部服务。请不要改用其它写法绕过它；"
                    f"若该地址确实需要访问，应由管理员把它加进内网白名单。"
                    f"你可以换一个公网可达的地址，或改用别的工具。")
        return None

    return _pre_check
