"""部署三键的自洽检查（P0-6）—— `CORS_ORIGINS` / `FORWARDED_ALLOW_IPS` / `MCP_ALLOWED_HOSTS`。

## 为什么是"自洽"而不是"必填"

这三个键单独看都是可选的：本地开发全用默认值就跑得很好。它们**只在"对外用域名访问"
这个组合下**才互相依赖 —— 而那个组合恰恰是生产。于是三种故障都不报错：

| 组合 | 症状 | 为什么难查 |
|---|---|---|
| 有域名 + `FORWARDED_ALLOW_IPS` 空 | 邀请链接生成 `http://0.0.0.0:8000` | 页面打得开，只有分享出去的链接是坏的 |
| 有域名 + 域名不在 `MCP_ALLOWED_HOSTS` | 外部工具**全部 421** | 界面上是一句"连不上"，像第三方挂了 |
| `TEST_AUTH_BYPASS=1` | 任意请求免鉴权 | 功能一切正常，甚至更快 |

🔴 判据是**从 `CORS_ORIGINS` 里推出的"对外来源"**，⛔ 不是新增一个 `DEPLOY_MODE` 开关：
多一个开关就多一个"没人设对"的地方，而这三个键本来就是人必须填的。

## 边界

- `CORS_ORIGINS` 为 `*` 或全是 localhost ⇒ **不说话**：本地开发与"完全放开 CORS"都不该被
  这三条吓到（后者本身是另一个话题）。
- 本模块**只产出结论**（`{key, level, text}`），不写日志也不弹窗 —— 启动检查与就绪度横幅
  共用同一份判据，否则两处迟早各说各的（本仓最反复的一类漂移）。
"""

from __future__ import annotations

from urllib.parse import urlsplit

#: 视为"本机"的 host —— 这些来源不算"对外部署"（`0.0.0.0` 是容器内自报，不是对外域名）。
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0", ""})


def _csv(raw: str) -> list[str]:
    return [x.strip() for x in (raw or "").split(",") if x.strip()]


def public_origins(cors_origins: str) -> list[tuple[str, str]]:
    """`CORS_ORIGINS` → [(scheme, host)]，只留**对外**的来源（去重、保序）。

    `*` 与解析不出 host 的项一律丢弃：拿不到域名就没法判断"漏配了没有"，
    与其猜，不如让这三条保持沉默。
    """
    out: list[tuple[str, str]] = []
    for o in _csv(cors_origins):
        if o == "*":
            continue
        try:
            u = urlsplit(o if "://" in o else "http://" + o)
        except ValueError:
            continue
        host = (u.hostname or "").lower()
        if host and host not in LOCAL_HOSTS and (u.scheme, host) not in out:
            out.append((u.scheme, host))
    return out


def host_allowed(host: str, mcp_allowed_hosts: str) -> bool:
    """域名是否在 MCP 白名单里。SDK 按**逐字**比对 Host 头，⛔ 不支持通配符。

    裸域名与 `域名:端口` 两种写法都算命中：标准 443 的 Host 头不带端口，
    非标准端口才带 —— 部署方两种写法都有人用。
    """
    allowed = {h.lower() for h in _csv(mcp_allowed_hosts)}
    return host in allowed or any(h.split(":")[0] == host for h in allowed)


def check(cors_origins: str, forwarded_allow_ips: str, mcp_allowed_hosts: str,
          test_auth_bypass: str) -> list[dict]:
    """返回问题清单（空 = 自洽）。顺序按"后果严重度"：旁路 > 421 > http 链接。"""
    issues: list[dict] = []
    if str(test_auth_bypass or "").strip() == "1":
        issues.append({
            "key": "deploy_test_bypass",
            "level": "critical",
            "text": "TEST_AUTH_BYPASS=1：任意请求**免鉴权**（JWT 检查整段被跳过）。"
                    "除此之外一切正常，所以它极容易被忘在生产里 —— 请立刻关掉。",
        })
    origins = public_origins(cors_origins)
    if not origins:
        return issues
    names = "、".join(f"{s}://{h}" for s, h in origins)
    missing = [h for _, h in origins if not host_allowed(h, mcp_allowed_hosts)]
    if missing:
        issues.append({
            "key": "deploy_mcp_host",
            "level": "critical",
            "text": f"对外来源 {names} 不在 MCP_ALLOWED_HOSTS 里（缺 {'、'.join(missing)}）⇒ "
                    "外部工具调用会**全部 421**，界面上只表现为「连不上」。"
                    "SDK 按 Host 头逐字比对，写 * 一个都匹配不上。",
        })
    if any(s == "https" for s, _ in origins) and not (forwarded_allow_ips or "").strip():
        issues.append({
            "key": "deploy_forwarded",
            "level": "warn",
            "text": f"对外来源是 {names}，但 FORWARDED_ALLOW_IPS 为空 ⇒ 不信任 "
                    "X-Forwarded-Proto，**邀请链接会生成 http://0.0.0.0:8000**，"
                    "限流也会把所有客户端算成代理那一个 IP。",
        })
    return issues
