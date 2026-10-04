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

from ..agent import policy
from ..agent.policy import PolicyDeny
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


def make_pre_check(server_id: str, url_fields=None, allowlist=(),
                   *, skill: dict | None = None) -> Callable[[dict], str | None]:
    """面 2：造一个 `ToolSpec.pre_check` 闭包。

    ## 两道判据，**地板 + 天花板**（⑥ 起；两者取并集，都只能收紧）

    | | 来源 | 粒度 | 语义 |
    |---|---|---|---|
    | **地板** | `url_fields`（**工具级**） | 一个远端工具一次 | 这些入参是 URL ⇒ 逐个跑内网闸门 |
    | **天花板** | `skill.rules.<arg>.hosts`（能力包级） | 每个能力包各自 | 这些域名之外**一律拒**（业务收窄） |

    🔴 **地板为什么不搬进能力包**（设计稿 §3.1 曾说要搬）：内网闸门是**安全**声明，
    粒度必须是"一个远端工具一次"。搬进 skill 之后，管理员给同一个远端工具新建**第二个**
    能力包时，只要"URL 类入参"那组表单没填，`rules` 就是空的 ⇒ **这道 SSRF 闸门静默消失**
    —— 而"一个远端工具封装 N 个包"正是本层的核心动机，新增路径天然更容易漏。
    收窄（域名白名单）才是 1:N 的动机，那一半放能力包里是对的。

    🔴 **签名保持位置兼容**（`url_fields` / `allowlist` 仍是位置参数）：`tests/test_mcp_ext_ssrf.py`
    有 11 处位置调用，改成 `(server_id, skill, allowlist)` 只会让它们全红而收益为零。
    新增的 `skill` 走 **keyword-only**。

    🔴 **返回文本 = 拒绝**（那段文本按正常工具结果回喂给模型），返回 `None` = 放行 ——
    与 `_run_one_tool` 的"永不抛"契约一致，模型能看到原因并换个做法（换地址 / 换工具）。
    🔴 拒绝时**远端一次都不会被调用**（调用点在 `_run_one_tool` 里排在 pre_check 之后）。

    🆕 **批次 11：拒绝时返回的是 `policy.PolicyDeny`（`str` 的子类）**，
    除了那段文本还带一个 `.code`（有限枚举，见 `agent/policy.py` 那张码表）。
    🔴 既有的**每一个**消费者都不用改：它 `isinstance(..., str)` 为真、比较为真、
    `json.dumps` 为真 —— 那段文本也**逐字没变**（⛔ 文案是契约，别顺手统一措辞）。
    加 `code` 是为了让下游"认得出来这是政策拦截"，⛔ 不是靠比对文本认的。
    """
    fields = [f for f in (url_fields or []) if isinstance(f, str) and f]

    # ── 编译（装配时一次，不是每次调用现算）──────────────────────────
    # 🔴 现算意味着归一/校验代码在**闭包体内**跑，而 `_run_pre_check` 的固有契约是
    # 「闸门自己出错 = **放行**」⇒ 一条畸形的规则 = **这道闸门静默消失**，方向恰好是穿透。
    # 编译放在这里，错误落在装配那一步，且只影响这一个能力包。
    host_rules: dict[str, tuple[str, ...]] = {}
    deny: frozenset[str] = frozenset()
    allow: frozenset[str] = frozenset()
    max_lens: tuple[tuple[str, int], ...] = ()
    one_ofs: tuple[tuple[str, frozenset[str]], ...] = ()
    if isinstance(skill, dict):
        rules = skill.get("rules")
        if isinstance(rules, dict):
            for arg, spec in rules.items():
                if not isinstance(arg, str) or not isinstance(spec, dict):
                    continue
                hosts = spec.get("hosts")
                if isinstance(hosts, list) and hosts:
                    host_rules[arg] = tuple(str(h) for h in hosts if isinstance(h, str) and h)
                ml = spec.get("max_len")
                if isinstance(ml, int) and not isinstance(ml, bool) and ml > 0:
                    max_lens += ((arg, ml),)
                oo = spec.get("one_of")
                if isinstance(oo, list) and oo:
                    one_ofs += ((arg, frozenset(str(v) for v in oo if isinstance(v, str))),)
        deny = frozenset(a for a in (skill.get("deny_args") or []) if isinstance(a, str) and a)
        allow = frozenset(a for a in (skill.get("allow_args") or []) if isinstance(a, str) and a)

    # 内网闸门的字段集 = `url_fields` **并上**"声明了域名收窄的参数"。
    # 一个参数只要有 `hosts`，它就**按 URL 对待**（声明了域名白名单却说它不是 URL，
    # 说不通）⇒ 内网那道判据也必须跑在它上面。
    gate_fields = list(fields) + [a for a in host_rules if a not in fields]

    def _pre_check(args: dict) -> str | None:
        a = args if isinstance(args, dict) else {}
        for field in gate_fields:
            value = a.get(field)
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
                return PolicyDeny(
                    f"参数 {field} 只支持 http / https 地址（收到 {scheme}），"
                    f"本次未调用外部服务。请改用其它地址或其它工具。",
                    policy.CODE_ARG_BAD_SCHEME)
            blocked = next((h for h in hosts if not host_allowed(h, allowlist)), "")
            if not blocked:
                continue
            logger.warning(f"[mcp_ext] pre_check 拦下内网入参 server={server_id} "
                           f"field={field} host={blocked} 全部解读={hosts}")
            return PolicyDeny(
                f"参数 {field} 指向内网/环回地址（{blocked}），已被本平台的安全策略拒绝，"
                f"本次**未调用**外部服务。请不要改用其它写法绕过它；"
                f"若该地址确实需要访问，应由管理员把它加进内网白名单。"
                f"你可以换一个公网可达的地址，或改用别的工具。",
                policy.CODE_SSRF_INTERNAL)

        # ── 天花板：本能力包声明的允许域名 ──────────────────────────
        for field, allowed_hosts in host_rules.items():
            value = a.get(field)
            if not isinstance(value, str) or not value.strip():
                continue
            # 🔴 与内网那道**有意不同**：这里取不出 host 也**拒**。
            # 内网闸门放行是为了"让远端报它自己的参数错误"（漏判方向是内网穿透，
            # 但那种值压根不指向任何内网）；而 `hosts` 是**业务收窄**，
            # "说不清要去哪" 在一个允许清单的语义下就等于**不在清单里**。
            # ⚠️ 这条差异必须被用例钉住 —— 将来有人"统一"两处行为就把收窄悄悄拿掉了。
            cands = _candidate_hosts(value) or [value.strip()]
            bad = next((h for h in cands if not host_in_allowed(h, allowed_hosts)), "")
            if not bad:
                continue
            logger.warning(f"[mcp_ext] pre_check 拦下越界域名 server={server_id} "
                           f"field={field} host={bad} 允许={allowed_hosts}")
            # 🔴 文案**必须**与内网那句分得开（两句里不能出现对方的特征词）：
            # 混了的话，管理员会去改**内网白名单**（改错地方，且改完还是不生效）。
            # 内网那句的特征词是「内网白名单」⇒ 这句一个都不许出现。
            return PolicyDeny(
                f"参数 {field} 的取值不在**本工具**允许的域名列表里（{bad}），"
                f"本次**未调用**外部服务。本工具只允许访问："
                f"{'、'.join(allowed_hosts)}。请改用允许范围内的地址。",
                policy.CODE_HOST_NOT_ALLOWED)

        # ── 参数规矩（整调用谓词，与具体是不是 URL 无关）──────────────
        if deny:
            hit = next((k for k in deny if k in a), "")
            if hit:
                logger.warning(f"[mcp_ext] pre_check 拦下禁用参数 server={server_id} arg={hit}")
                return PolicyDeny(
                    f"本工具不接受参数 {hit}（它被管理员列为禁用），"
                    f"本次**未调用**外部服务。请去掉这个参数后重试。",
                    policy.CODE_ARG_FORBIDDEN)
        if allow:
            extra = next((k for k in a if k not in allow), "")
            if extra:
                logger.warning(f"[mcp_ext] pre_check 拦下未声明参数 server={server_id} arg={extra}")
                return PolicyDeny(
                    f"本工具只接受这些参数：{'、'.join(sorted(allow))}，"
                    f"收到的 {extra} 不在其中，本次**未调用**外部服务。",
                    policy.CODE_ARG_UNDECLARED)

        for arg, limit in max_lens:
            value = a.get(arg)
            if isinstance(value, str) and len(value) > limit:
                return PolicyDeny(
                    f"参数 {arg} 过长（{len(value)} 字，本工具上限 {limit} 字），"
                    f"本次**未调用**外部服务。请缩短后重试。",
                    policy.CODE_ARG_TOO_LONG)
        for arg, options in one_ofs:
            if arg not in a:
                continue
            value = a.get(arg)
            if isinstance(value, str) and value not in options:
                return PolicyDeny(
                    f"参数 {arg} 只能是这些取值之一：{'、'.join(sorted(options))}"
                    f"（收到 {value!r}），本次**未调用**外部服务。",
                    policy.CODE_ARG_NOT_IN_ENUM)
        return None

    return _pre_check
