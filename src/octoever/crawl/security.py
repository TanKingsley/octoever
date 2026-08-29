"""采集源 SSRF 防护 —— 拦截指向内网 / 环回 / 保留网段的抓取目标。

对齐 PRD「SSRF 防护」：crawl 引擎在服务端发起请求，仅靠前端校验可被绕过，
此处是权威校验点（routes 新建 / 修改采集目标时调用）。

覆盖：
- IP 字面量：IPv4 私有(10/8、172.16/12、192.168/16)、环回(127/8)、链路本地(169.254/16、
  100.64/10)、保留 0.0.0.0/8、文档/测试网段(192.0.2/24 等)、组播(224/4)；IPv6 环回(::1)、
  ULA(fc00::/7)、链路本地(fe80::/10)、组播(ff00::/8)。
- 主机名模式：localhost、*.local、*.internal、*.intranet、*.lan、*.corp、*.home 等内网惯用后缀。

注意：域名解析后才指向内网（如 public.com → 127.0.0.1）的深度 DNS 校验不在本层，
留待抓取器运行时防护（V2）；本层拦截的是创建/修改时可见的字面目标。
由 CRAWL_ALLOW_INTERNAL_TARGETS 开关控制（默认 False=拦截）；自托管合法内网采集可置 True 放行。
"""

from __future__ import annotations

import ipaddress
import re

# 抓取目标里出现即视为指向内网的主机名（后缀匹配，host 已小写）
_INTERNAL_SUFFIXES = (
    ".local", ".localhost", ".internal", ".intranet", ".lan", ".corp", ".home", ".localdomain",
)

_URL_HOST_RE = re.compile(r"^[a-z][a-z0-9+.-]*://(?:[^/@\s]+@)?(\[[^\]]*\]|[^/:?#\s]+)", re.IGNORECASE)


def extract_host(value: str) -> str | None:
    """从 URL / 裸域名 / host:port 里取出主机名（去 scheme / userinfo / 端口 / IPv6 方括号），小写。"""
    v = (value or "").strip()
    if not v:
        return None
    m = _URL_HOST_RE.match(v)
    host = m.group(1) if m else v.split(":", 1)[0].strip()
    host = host.strip("[]").lower()
    return host or None


def is_internal_host(host: str | None) -> bool:
    """host 指向内网 / 环回 / 保留网段？"""
    if not host:
        return False
    host = host.strip()
    try:
        ip = ipaddress.ip_address(host)
        # is_global=False 覆盖私有/环回/链路本地/保留/共享/广播；组播与未指定地址单独判定
        # （Python 3.11 中组播 is_global=True，但抓取组播目标同样应拦截）
        return ip.is_unspecified or ip.is_multicast or not ip.is_global
    except ValueError:
        pass
    if host == "localhost" or host.endswith(_INTERNAL_SUFFIXES):
        return True
    return False


def find_internal_targets(values) -> list[str]:
    """从一组 URL / 域名中挑出指向内网的项（原样返回，供报错展示）。"""
    out: list[str] = []
    for v in values or []:
        if isinstance(v, str) and is_internal_host(extract_host(v)):
            out.append(v)
    return out
