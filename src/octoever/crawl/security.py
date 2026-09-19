"""采集源 SSRF 防护 —— 拦截指向内网 / 环回 / 保留网段的抓取目标。

对齐 PRD「SSRF 防护」：crawl 引擎在服务端发起请求，仅靠前端校验可被绕过，
此处是权威校验点（routes 新建 / 修改采集目标时调用）。

覆盖：
- IP 字面量：IPv4 私有(10/8、172.16/12、192.168/16)、环回(127/8)、链路本地(169.254/16、
  100.64/10)、保留 0.0.0.0/8、文档/测试网段(192.0.2/24 等)、组播(224/4)；IPv6 环回(::1)、
  ULA(fc00::/7)、链路本地(fe80::/10)、组播(ff00::/8)。
- **非标准 IPv4 写法**：十进制整数(`2130706433`)、十六进制(`0x7f000001`)、八进制(`0177.0.0.1`)、
  短式(`127.1`、`0177.1`)—— BSD `inet_aton` 的遗产，`ipaddress` 不认但**操作系统照样解析成
  真实地址**，故必须一并拦（见 `_parse_legacy_ipv4`）。
- 主机名模式：localhost、*.local、*.internal、*.intranet、*.lan、*.corp、*.home 等内网惯用后缀。

注意：域名解析后才指向内网（如 public.com → 127.0.0.1）的深度 DNS 校验不在本层，
留待抓取器运行时防护（V2）；本层拦截的是创建/修改时可见的字面目标。
由 CRAWL_ALLOW_INTERNAL_TARGETS 开关控制（默认 False=拦截）；自托管合法内网采集可置 True 放行。
"""

from __future__ import annotations

import ipaddress
import re
import socket

# 抓取目标里出现即视为指向内网的主机名（后缀匹配，host 已小写）
_INTERNAL_SUFFIXES = (
    ".local", ".localhost", ".internal", ".intranet", ".lan", ".corp", ".home", ".localdomain",
)

_URL_HOST_RE = re.compile(r"^[a-z][a-z0-9+.-]*://(?:[^/@\s]+@)?(\[[^\]]*\]|[^/:?#\s]+)", re.IGNORECASE)


def extract_host(value: str) -> str | None:
    """从 URL / 裸域名 / host:port 里取出主机名（去 scheme / userinfo / 端口 / IPv6 方括号 / 尾点），小写。"""
    v = (value or "").strip()
    if not v:
        return None
    # userinfo（user:pass@）先剥掉再匹配：`http://user:pass@::1/` 这类「裸 IPv6 + 账号密码」会
    # 让 host 组 `[^/:?#\s]+` 把 "user" 误当 host（正则只锚开头不锚结尾），从而漏判内网 IPv6。
    if "@" in v:
        scheme, sep, rest = v.partition("://")
        if sep and "@" in rest:
            rest = rest.rsplit("@", 1)[1]
            v = f"{scheme}://{rest}"
    m = _URL_HOST_RE.match(v)
    if m:
        host = m.group(1)
    else:
        # 正则覆盖不到的形态：裸 host:port / 裸 IPv6（`http://::1/`、`::ffff:127.0.0.1` 无方括号）。
        # 此时 `v.split(":", 1)[0]` 会拿到 scheme（如 "http"）→ 漏判 —— 取 `://` 后首个 `/` 前的段，
        # 若含 ≥2 个冒号按裸 IPv6 整段当 host（含 ::ffff:x.x.x.x 与内嵌内网 IPv4）。
        seg = v.split("://", 1)[1] if "://" in v else v
        seg = seg.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
        if "@" in seg:
            seg = seg.rsplit("@", 1)[1]
        host = seg if seg.count(":") >= 2 else v.split(":", 1)[0].strip()
    host = host.strip("[]").lower().rstrip(".")  # 尾点域名（example.com.）与 IPv6 方括号一并剥掉
    return host or None


def _parse_legacy_ipv4(host: str) -> ipaddress.IPv4Address | None:
    """解析 `2130706433` / `0x7f000001` / `0177.0.0.1` / `127.1` 这类**非标准 IPv4 写法**。

    `ipaddress` 只认点分四段十进制，但这些写法是 BSD `inet_aton` 的遗产 —— 浏览器、curl、
    以及 httpx 真正建连时走的 `getaddrinfo` **照样把它们解析成真实地址**。不认它们，
    SSRF 闸门就是纸糊的：`http://2130706433/` 会被当成一个普通主机名放行，然后由内核连到 127.0.0.1。

    用 `socket.inet_aton` 而不是手写解析：它与 `getaddrinfo` 用的是**同一套规则**，
    自己写一遍必然与之漂移（少认一种写法 = 又留一个绕过）。解析不出（普通域名、空串、
    段数越界如 `1.2.3.4.5`）返回 None，由调用方继续走主机名分支。

    ⚠️ `inet_aton` 对超 32 位的数字是**取模**而非报错（`99999999999` → `72.118.231.255`），
    这与内核行为一致，照单全收即可。
    """
    try:
        return ipaddress.IPv4Address(socket.inet_aton(host))
    except (OSError, ipaddress.AddressValueError, ValueError):
        return None


def is_internal_host(host: str | None) -> bool:
    """host 指向内网 / 环回 / 保留网段？"""
    if not host:
        return False
    host = host.strip().rstrip(".")
    try:
        ip = ipaddress.ip_address(host)
        # IPv4-compatible IPv6（::a.b.c.d，高 96 位全 0）：取其内嵌 IPv4 再判内网，
        # 否则 `::10.0.0.1` 这类在 Python 中 is_global=True 的地址会漏判内网网段。
        # 合法全局 IPv6（低 32 位恰似内网 IPv4）高 96 位非 0 → 不受影响。
        if ip.version == 6 and ip.packed[:12] == b"\0" * 12:
            try:
                v4 = ipaddress.IPv4Address(ip.packed[12:])
                return v4.is_unspecified or v4.is_multicast or not v4.is_global
            except (ipaddress.AddressValueError, TypeError):
                pass
        # is_global=False 覆盖私有/环回/链路本地/保留/共享/广播；组播与未指定地址单独判定
        # （Python 3.11 中组播 is_global=True，但抓取组播目标同样应拦截）
        return ip.is_unspecified or ip.is_multicast or not ip.is_global
    except ValueError:
        pass
    # 非标准 IPv4 写法（十进制/十六进制/八进制/短式）—— `ipaddress` 在上面就抛了 ValueError，
    # 落到这里。判据与上面**逐字一致**，只是换了个解析器，不新造口径。
    # 标准点分四段在上面已 return，走不到这里，无重复。
    v4 = _parse_legacy_ipv4(host)
    if v4 is not None:
        return v4.is_unspecified or v4.is_multicast or not v4.is_global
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


# ───────────────────────── 全局域名黑名单 ─────────────────────────

def _normalize_domain(d: str) -> str:
    """域名条目归一化：小写、去 `*.` 前缀 / 开头点 / `www.` / 尾点 / 空白。"""
    d = (d or "").strip().lower()
    d = d.lstrip("*.").lstrip(".")
    if d.startswith("www."):
        d = d[4:]
    return d.rstrip(".")  # 尾点域名（evil.com.）与裸域同判


def normalize_blacklist(entries) -> list[str]:
    """黑名单条目列表 → 归一化去重（去空项、非法项）。"""
    out: list[str] = []
    for e in entries or []:
        if not isinstance(e, str):
            continue
        n = _normalize_domain(e)
        if n and n not in out:
            out.append(n)
    return out


def load_domain_blacklist() -> list[str]:
    """从配置读取全局域名黑名单（CRAWL_DOMAIN_BLACKLIST，逗号分隔；容忍中文逗号）。"""
    from ..config import settings

    raw = (settings.crawl_domain_blacklist or "").replace("，", ",")
    return normalize_blacklist(raw.split(","))


class BlacklistBlocked(Exception):
    """抓取目标（含重定向链上任意一跳）命中全局域名黑名单 —— fetcher 抛出、engine 捕获。

    与 `_may_fetch` 的抓前预检互补：预检拦的是种子/入链 URL 本身，这里拦的是跟随重定向后
    落到黑名单域的情况。黑名单判定确定性，无需跨代理/退避重试。
    """

    def __init__(self, host: str):
        super().__init__(f"目标域名命中全局域名黑名单: {host}")
        self.host = host


def is_blacklisted_host(host: str | None, blacklist: list[str] | None = None) -> bool:
    """host 是否命中黑名单：等于某条目或是其子域（example.com 封 sub.example.com）。
    黑名单为空 → False；host 缺失/非法 → False。host 应来自 extract_host（已小写）。"""
    if not host:
        return False
    host = host.strip().lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    bl = blacklist if blacklist is not None else load_domain_blacklist()
    for entry in bl:
        if host == entry or host.endswith("." + entry):
            return True
    return False


def find_blacklisted(values, blacklist: list[str] | None = None) -> list[str]:
    """从一组 URL / 域名中挑出命中黑名单的项（原样返回，供报错展示）。"""
    bl = blacklist if blacklist is not None else load_domain_blacklist()
    out: list[str] = []
    for v in values or []:
        if isinstance(v, str) and is_blacklisted_host(extract_host(v), bl):
            out.append(v)
    return out


def bare_domain(value: str) -> str:
    """把「授权域名」输入归一化成裸域名（netloc，含端口）：去掉 scheme://、userinfo@、
    路径/查询/片段，再去掉 www. 前缀。

    `https://news.baidu.com/` → `news.baidu.com`；`https://www.baidu.com/x?y` → `baidu.com`；
    `127.0.0.1:8765` 原样保留（本地冒烟源含端口）。授权域名只填域名也可直接通过。
    """
    v = (value or "").strip()
    if not v:
        return ""
    if "://" in v:
        v = v.split("://", 1)[1]
    if "@" in v:
        v = v.rsplit("@", 1)[1]
    v = v.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    return v.lower().removeprefix("www.").rstrip(".")


def _host_key(value: str) -> str:
    """授权匹配主机键：去 scheme/userinfo/端口/www/尾点，小写。子域同判基准。

    B4 口径统一：host_in_allowed 两侧都经本函数归一，调用方传完整 URL / 裸域名 /
    host:port 任意形态都得到同一结果——端口源（`127.0.0.1:8765`）不再因
    extract_host（去端口）/ domain_of（留端口）口径不同而在 create 放行、compliance
    拒绝、运行时拦截之间行为分裂。
    """
    h = extract_host(value) or ""
    return h.removeprefix("www.")


def host_in_allowed(host: str | None, allowed) -> bool:
    """host 是否落在授权域名内：等于某条目或是其子域（`baidu.com` 授权 → `news.baidu.com` 放行）。

    与 is_blacklisted_host 的「子域同判」语义一致。host 与授权条目都经 `_host_key` 归一化
    （去 scheme/userinfo/端口/www/尾点），因此完整 URL（如 `https://news.baidu.com/`）等价
    裸域名；`example.com:8080` 授权与 `http://example.com:8080/x` 按无端口主机同判。
    """
    h = _host_key(host)
    if not h:
        return False
    for d in allowed or []:
        d = _host_key(d)
        if not d:
            continue
        if h == d or h.endswith("." + d):
            return True
    return False


def match_site_domain(host: str, domains) -> str | None:
    """host 命中 domains 中的哪一条：返回**最具体**的命中域名（已归一），无命中 → None。

    归一口径与 hosts 同源（`_host_key`：去 scheme/userinfo/端口/www/尾点），子域同判语义与
    `host_in_allowed` 完全一致——端口源（`127.0.0.1:8765`）与 `http://127.0.0.1:8765/x` 同判。
    多条命中（站点主域 `zj.gov.cn` 与另一站附加域 `gat.zj.gov.cn` 同时覆盖该 host）→ 取最长者：
    更具体的声明更可能是有意归属，也避免主域站点无差别吞掉子域站点的数据。

    用途：按 URL 主机名把落库/快照行归属到站点台账（persist 的 site_name/site_domain 来源列）。
    仅判归属，不改变任何授权/拦截结论——那仍由 host_in_allowed（布尔）单独决定。
    """
    h = _host_key(host)
    if not h:
        return None
    best: str | None = None
    for d in domains or []:
        dk = _host_key(d)
        if not dk:
            continue
        if (h == dk or h.endswith("." + dk)) and (best is None or len(dk) > len(best)):
            best = dk
    return best


def site_authorized_domains(ds: dict) -> list[str]:
    """站点授权域名范围 = [主域名] + 附加授权域名（`extra_domains`，JS/API 真实请求扩展域）。

    已归属采集源的 `allowed_domains` 以此为准（提交强置 / 存储快照 / 运行合并三个入口共用，
    单点事实源防口径漂移）：主域名恒在首位，附加域逐一 `bare_domain` 归一，剔空/剔重复/剔与
    主域相同项；无附加域 → 退化为 [主域名]，与旧强制口径完全一致（存量行为零变化）。

    ⚠️ 本函数回答的是「这个 URL 算哪个站点的」（归属），**不受「不限制域名」开关影响**：
    `persist._site_index` 靠它填 site_name/site_domain 归属列、`access._apply_ledger_rules`
    靠它做种子的域名规则匹配、落库快照归属也走它——这些与「能不能抓」正交，一旦让开关
    把它们清空，不限制站点落库行的归属列会集体变空、解析规则也不再匹配。
    「能不能抓」请用 site_fetch_scope()。
    """
    main = bare_domain(str((ds or {}).get("domain") or ""))
    out: list[str] = []
    seen: set[str] = set()
    for raw in [main] + list((ds or {}).get("extra_domains") or []):
        b = bare_domain(str(raw))
        if b and b not in seen:
            seen.add(b)
            out.append(b)
    return out


def site_fetch_scope(ds: dict) -> list[str]:
    """站点对归属采集源的**抓取授权范围**：开了「不限制域名」→ []，否则 = site_authorized_domains(ds)。

    空列表在库里原本有两种读法（`engine._allowed` 空=全放行 / `host_in_allowed` 空=全拒），
    本函数把它收敛成一条：**返回空列表就是「不限」**。所以凡拿它的返回值做判断的地方，
    一律走 scope_allows() —— 直接喂 host_in_allowed 会把「不限」读成「一个都不放行」。

    与 site_authorized_domains 的分工见后者 docstring（归属 vs 抓取）：
    只有「能不能抓」的闸门该用本函数，归属列 / 解析规则匹配仍走 site_authorized_domains。
    """
    if (ds or {}).get("unrestricted_domains"):
        return []
    return site_authorized_domains(ds)


def scope_allows(host: str | None, scope) -> bool:
    """抓取范围判定的**唯一入口**：空 scope = 不限（不拦），否则交给 host_in_allowed。

    存在的理由：`host_in_allowed` 的空=全拒 语义是它自己的既定前提（种子校验、越域改写拦截、
    归属匹配都依赖），不能改；而 scope 一旦承载「不限」就必然出现空值，两种语义直接对撞。
    这里用一层薄封装把差异显式化，调用方读一眼就知道空 scope 是什么结果。
    """
    return not scope or host_in_allowed(host, scope)
