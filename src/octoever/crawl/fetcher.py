"""抓取器 —— httpx 异步 + 重试退避 + 超时 + 代理池/UA + 登录态 + 可选 JS 渲染（P2-② 反爬）。

- `CrawlFetcher`：`fetch(url) -> (status, body)`；
  - 代理池：`proxies=[...]` 每代理一个 AsyncClient，轮询 + 连接失败故障切换；旧 `proxy` 单值兼容（=单元素池）；
  - 登录态：`cookies={name:value}` 静态注入 Cookie 头；`login={url, form}` 首次 fetch 前 POST 表单登录，
    捕获 Set-Cookie 拼进 Cookie 头（跨代理共享会话），失败 WARN 不阻断；
  - JS 渲染：`render="playwright"` 走懒加载 `PlaywrightRenderer`，未安装 → WARN 降级 httpx（默认关闭）。
"""

from __future__ import annotations

import asyncio
import logging
import re
import ssl

from .parser import decode_html
from .security import BlacklistBlocked, extract_host, is_blacklisted_host
from .ua import DEFAULT_UA  # 默认 UA 唯一事实源（真实浏览器 UA）

logger = logging.getLogger(__name__)

_UA_DEFAULT = DEFAULT_UA  # 真实请求头兜底 = 真实浏览器 UA（源 UA 空时；ua.py 唯一事实源）

# ── 老式 TLS 服务端兼容（legacy_tls）─────────────────────────────────────────
# 老 IIS/Windows 服务端不支持 RFC 5746 安全重协商；OpenSSL 3.0 起把
# SSL_OP_LEGACY_SERVER_CONNECT 移出默认选项集 → 首次握手直接被拒，报
# `SSLError: [SSL: UNSAFE_LEGACY_RENEGOTIATION_DISABLED]`（用户 2026-09-11 报的江西省厅即此）。
# 置回该位即可放行 —— **只放宽「首次握手」**：证书链与 hostname 校验全程不变（≠ verify=False）。
# 只需 0x4，**不要**升级到 ALLOW_UNSAFE_LEGACY_RENEGOTIATION(0x40000)（那是允许真的重协商，面更大）。
# Python 3.12 才有 ssl.OP_LEGACY_SERVER_CONNECT 这个名字，本仓 3.11 走字面量。
_OP_LEGACY_SERVER_CONNECT = getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4)
# 失败特征串唯一事实源：detect / 试抓诊断 / 正式 run 失败原因三处共用（勿各写一份字面量）
LEGACY_TLS_ERR = "UNSAFE_LEGACY_RENEGOTIATION_DISABLED"


def _legacy_tls_context() -> ssl.SSLContext:
    """放行老式重协商的 SSL 上下文（其余一切照 create_default_context：证书链 + hostname 照验）。"""
    ctx = ssl.create_default_context()
    ctx.options |= _OP_LEGACY_SERVER_CONNECT
    return ctx


class AttachmentTooLarge(Exception):
    """附件体积超上限（`fetch_bytes(max_bytes=...)`）。

    **哨兵异常，不是抓取错误**：体积是确定性事实，重试与换代理只会把同一份超大文件再下一遍。
    引擎 `_get` 就地捕获它并返回空体（形状同 `BlacklistBlocked`），**不得**让它冒到
    `_fetch_window` 的通用 `except` —— 那会把「文件太大」记成「网络失败」，语义全错。
    """



def legacy_tls_hint(text: str) -> str:
    """命中「老式 TLS 重协商被拒」→ 返回人话指引；不是这个错则返回空串。

    纯函数（无 IO），供 `/detect` 兜底文案、试抓 0 命中诊断、正式 run 失败原因共用 ——
    用户看到的是 `ConnectError: [SSL: UNSAFE_LEGACY_RENEGOTIATION_DISABLED]` 这行完全不可读的
    文本，得有人告诉他「该开哪个开关」。
    """
    if not text or LEGACY_TLS_ERR not in str(text):
        return ""
    return ("该站是老式 TLS 服务端（不支持 RFC 5746 安全重协商），当前 OpenSSL 已拒绝握手。"
            "开启『兼容旧版 TLS 重协商』即可采集：已关联站点的源在站点档案「访问配置」，"
            "独立源在采集源表单的传输配置。（仅放宽首次握手，证书与域名校验不变）")


# ── HTTP 状态码 → 人话（与 legacy_tls_hint 同角色：网络层原始码/串 → 用户可读文案）──────
# 动因（2026-09-11 用户报）：失败样本与日志只印 `HTTP 521`，用户拿到一个没人认识的数字。
# 520–526 尤其反直觉 —— 它们**不是 RFC 状态码**，是 Cloudflare 体系（阿里云 ESA、部分国产 CDN
# 兼容）的自定义码，共同语义是「CDN 边缘节点已收到请求，但在**回源访问源站**阶段出错」，
# 即故障在对方站点侧，不在我们这边。
#
# 两条纪律：
# 1. **纯展示**。引擎对 404/410（翻页到底、不计失败）与 403/429（反爬计数）的既有判定一律不动；
#    表里的「建议重试 / 不要重试」是**给人看的文案**，不参与任何分支、不改重试行为。
# 2. **未知码回落**。查不到就回落裸码，绝不出现空文案（新增/私有码不会因不在表里变成空白）。
#
# 码 → (短标签, 排查建议)。短标签进高频出口（日志/失败样本，一页一行，长度敏感）；
# 建议进单发出口（预览诊断 / 试抓单页 / 合规拒绝，每条只出现一次）。
_STATUS_TABLE: dict[int, tuple[str, str]] = {
    # —— CDN 回源类 520–526（非标；故障在对方站点侧）——
    520: ("源站返回了无法识别的响应",
          "CDN 已连上源站，但源站回的报文非法（空响应 / 非标准 HTTP）。可有限重试 2~3 次并拉长间隔；"
          "持续失败按站点异常处理"),
    521: ("源站 Web 服务未启动（连接被拒）",
          "CDN 连不上源站的 TCP 端口：源站服务没起 / 端口没监听 / 防火墙拒了 CDN 回源 IP。"
          "重试无用，优先联系站点方，或改用直连源站地址"),
    522: ("回源连接超时",
          "CDN 与源站的 TCP 握手超时（链路不通 / 路由 / 防火墙拦截）。长间隔重试；"
          "多次失败可判站点不可达"),
    523: ("源站域名解析不了",
          "CDN 解析不到源站域名或路由不可达。属 DNS / 路由类问题，重试意义不大"),
    524: ("源站处理超时（迟迟不响应）",
          "TCP 已通但源站长时间不返回 HTTP 响应（源服务卡死 / 页面处理慢）。"
          "可调大本源的『超时』并有限重试；高频采集容易触发"),
    525: ("源站 TLS 握手失败",
          "CDN 与源站之间的 TLS 握手失败（证书过期 / 域名不匹配 / 协议版本或加密套件不兼容）。"
          "属永久性配置错误，重试无用"),
    526: ("源站 SSL 证书无效",
          "CDN 校验证书失败（自签名 / 已吊销 / 不被信任）。属永久性配置错误，重试无用"),
    # —— 标准 4xx ——
    400: ("请求不合法", "服务端认为请求本身非法，多半是参数 / 编码问题，可核对种子 URL 与自定义请求头"),
    401: ("需要登录", "该地址要求身份认证 —— 检查该源的账号密码 / cookies 配置"),
    403: ("站点拒绝访问", "最常见的反爬拦截 —— 换更真实的 UA、降速，必要时开启浏览器渲染"),
    404: ("页面不存在", "翻页过程中通常表示已到列表末尾（引擎已特判，不计失败）"),
    405: ("该地址不接受 GET", "站点只接受其他方法 —— 列表数据可能是页面用 POST 取的"),
    406: ("站点按 Accept 挑客户端", "少见，多半伴随 WAF；可尝试调整请求头"),
    408: ("服务端等请求超时", "网络慢，可重试"),
    409: ("请求冲突", "少见；Cloudflare 用这个码包装源站配置类错误（真实原因在响应正文的 1XXX 码里）"),
    410: ("页面已永久删除", "同 404 的翻页语义：通常表示已到列表末尾"),
    412: ("站点要求先过反爬挑战",
          ("被站点的动态防护（瑞数 / WAF 一类）拦下 —— 返回的是 JS 挑战页而非真实内容，政务站常见。"
           "普通抓取拿不到数据；浏览器渲染也常被识别为自动化。需换数据出口或联系站点方")),
    413: ("请求体过大", "请求内容超出站点限制"),
    414: ("URL 过长", "地址超出站点限制"),
    418: ("I'm a teapot（非标）", "恶搞码 —— 部分 WAF 拿它嘲讽爬虫，本质仍是拦截"),
    429: ("请求过于频繁", "触发限速 —— 降速、拉长间隔（引擎会按反爬累计并自动暂停该源）"),
    451: ("因法律原因不可用", "地域 / 合规封禁，重试无用"),
    # —— 标准 5xx ——
    500: ("源站内部错误", "源站自己出错，可重试"),
    501: ("源站未实现该方法", "源站不支持该请求方法"),
    502: ("网关拿到源站的非法响应", "源站挂了 / 重启中，通常可重试"),
    503: ("源站服务不可用", "源站过载或维护中 —— 长间隔重试；高频采集容易触发"),
    504: ("网关等源站超时", "同 524：重试但要拉长间隔"),
    505: ("HTTP 版本不受支持", "协议版本不兼容"),
    507: ("源站存储不足", "源站磁盘满了"),
    508: ("检测到回源死循环", "源站资源配置成环"),
    510: ("Not Extended", "少见"),
    511: ("需要先过网络认证", "要先通过网关认证（门户 WiFi / 上网认证）"),
    # —— 其他非标 ——
    444: ("nginx：不应答直接掐连接", "nginx 收到请求后不回任何响应直接断开，常见于封 IP"),
    449: ("IIS：要求换方式重试", "服务端要求改用其他方式重试"),
    499: ("nginx：客户端先断开", "通常是**我方超时主动断开** —— 可调大本源的『超时』"),
    509: ("超出带宽配额", "带宽超限（cPanel / 部分 CDN）"),
    530: ("Cloudflare：回源 DNS 错误", "CDN 解析不到源站域名 —— 真实原因在响应正文的 1XXX 错误码里"
          "（1016 = 回源域名解析失败）"),
    596: ("CDN 边缘运行时保留码", "阿里云边缘函数（ER）保留码，按「CDN 边缘自身出问题」处理，重试通常有效"),
    597: ("CDN 边缘运行时保留码", "阿里云边缘函数（ER）保留码，按「CDN 边缘自身出问题」处理，重试通常有效"),
    598: ("CDN 边缘限流 / 过载",
          "阿里云边缘函数（ER）因并发过高或节点过载无法执行。按「CDN 边缘自身出问题」处理，"
          "降速后重试通常有效"),
    599: ("CDN 边缘执行被禁止",
          "阿里云边缘函数（ER）被禁止执行或处理请求时发生未捕获异常。按「CDN 边缘自身出问题」处理，"
          "重试通常有效"),
}


def http_status_text(status) -> str:
    """状态码 → 短标签；未知码 / 非法入参 → `""`（调用方自行回落原文）。"""
    try:
        return _STATUS_TABLE.get(int(status), ("", ""))[0]
    except (TypeError, ValueError):
        return ""


def http_status_label(status) -> str:
    """`HTTP 521 · 源站 Web 服务未启动（连接被拒）` —— **高频出口**统一用它。

    分隔符用 ` · ` 而非括号包住标签：日志里本就有 `GET … → HTTP 200 · 1,234 字节` 的写法，
    统一后标签自身可以带一对括号（如 521 的「（连接被拒）」），不会套娃成
    `HTTP 521（源站 Web 服务未启动（连接被拒））`。

    未知码 / 非法入参 → 回落裸 `HTTP {status}`，行为与改动前逐字节一致。
    """
    text = http_status_text(status)
    return f"HTTP {status} · {text}" if text else f"HTTP {status}"


def http_status_hint(status) -> str:
    """**单发出口**的完整人话：短标签 + 排查建议；未知码 / 非法入参 → `""`。

    只用在「每条消息只出现一次」的位置（预览零命中诊断 / 试抓单页回执 / 合规拒绝原因）——
    高频出口（日志、失败样本）用 :func:`http_status_label`，否则同一段长文案会刷屏。
    """
    try:
        row = _STATUS_TABLE.get(int(status))
    except (TypeError, ValueError):
        return ""
    if not row:
        return ""
    text, advice = row
    return f"HTTP {status} · {text} —— {advice}"


def _exc_tail(exc: Exception, limit: int = 200) -> str:
    """异常原因摘要（截断根因，避免超长/多行消息刷屏）。"""
    s = str(exc).strip() or exc.__class__.__name__
    return s if len(s) <= limit else s[:limit] + "…"


# 浏览器渲染并发上限（P3 护栏）：同一事件循环内并发 playwright 渲染 ≤ 5（无实例池时的软池化）。
# 按 running loop 懒建 Semaphore → 生产单 uvicorn loop = 进程级；TestClient 每次新 loop 各自
# 计 ≤5（避免 Semaphore 跨 loop 复用的 "different loop" 崩溃），测试也互不干扰。
RENDER_CONCURRENCY_CAP = 5
_render_sems: dict[asyncio.AbstractEventLoop, asyncio.Semaphore] = {}


def _get_render_sem() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    sem = _render_sems.get(loop)
    if sem is None:
        sem = asyncio.Semaphore(RENDER_CONCURRENCY_CAP)
        _render_sems[loop] = sem
    return sem


def _charset_of(resp) -> str:
    """从 Content-Type 头提取声明编码（`text/html; charset=gb18030` → gb18030），无声明返回空串。"""
    ct = resp.headers.get("content-type", "")
    m = re.search(r"charset=([\w-]+)", ct, re.IGNORECASE)
    return m.group(1) if m else ""


# `_http_fetch` 的「走文本路径」哨兵（见其 docstring：不用 None，避免与「不设上限」混淆）
_TEXT_PATH = object()

# POST 直连列表接口（v0.67）的默认 Content-Type。站点可在 `fetch.headers` 里覆盖
# （表单式接口填 application/x-www-form-urlencoded —— 见 `_request_headers` 的判据）。
_POST_CONTENT_TYPE = "application/json; charset=utf-8"


class CrawlFetcher:
    """httpx 抓取器。fetch() 返回 (status, body)；失败重试后抛最后异常。

    - `proxies`：代理池（每项一个 httpx.AsyncClient）；`proxy` 单值兼容（有值时并入池）。
    - `cookies`：静态注入的 Cookie（{name: value}），以 Cookie 头发送（不依赖 httpx cookie jar，
      保证代理池轮换时会话不丢）。
    - `login`：自动表单登录 `{url, form}`——首次 fetch 前 POST，把 Set-Cookie 拼进 Cookie 头。
    - `render`：可选 JS 渲染后端（"playwright"），懒加载；未安装 playwright 自动降级 httpx。
    - `legacy_tls`：兼容老式 TLS 服务端（不支持 RFC 5746 重协商，见模块顶注释）。**默认关**，
      只换 httpx 的 SSL 上下文，**不是** verify=False（证书链与 hostname 照验）。
    """

    def __init__(self, *, user_agent: str = _UA_DEFAULT, timeout: float = 15.0,
                 retries: int = 2, proxy: str = "", headers: dict | None = None,
                 proxies: list[str] | None = None, cookies: dict | None = None,
                 login: dict | None = None, render: str = "", render_wait: float = 0.0,
                 blacklist: list[str] | None = None, legacy_tls: bool = False):
        import httpx
        hdrs = dict(headers or {})
        # 静态 Cookie → 单独存 Cookie 头，避免与 httpx jar 语义纠缠（跨代理可共享）
        static_cookie = hdrs.pop("Cookie", "") or ""
        if cookies:
            pairs = [f"{k}={v}" for k, v in cookies.items() if v is not None]
            static_cookie = "; ".join(x for x in (static_cookie, "; ".join(pairs)) if x)
        self._cookie_header = static_cookie
        self._session_cookie = ""

        if proxy:
            proxies = list(proxies or []) + [proxy]
        self._proxies = [p for p in (proxies or []) if isinstance(p, str) and p.strip()]
        base = {"User-Agent": user_agent, "Accept-Language": "zh-CN,zh;q=0.9", **hdrs}
        # POST 分支判「用户有没有自己声明 Content-Type」（见 _request_headers）。**大小写不敏感**：
        # fetch.headers 是用户手填的，写 `Content-Type` / `content-type` 都算声明，按字面比较会
        # 判漏 → 逐请求头再补一条 → httpx 发出重复头，部分站点直接 400。
        self._has_content_type = any(str(k).lower() == "content-type" for k in base)
        # legacy_tls 关（默认）→ **不传 verify**，与历史行为逐字节一致（httpx 默认上下文）；
        # 开 → 只换 SSL 上下文，证书校验照常（见 _legacy_tls_context）。
        self._legacy_tls = bool(legacy_tls)
        tls_kw = self._tls_kw = {"verify": _legacy_tls_context()} if self._legacy_tls else {}
        if self._proxies:
            self._clients = [
                httpx.AsyncClient(follow_redirects=True, timeout=httpx.Timeout(timeout),
                                  headers=base, proxy=p,
                                  event_hooks={"response": [self._hook_response]}, **tls_kw)
                for p in self._proxies
            ]
        else:
            self._clients = [
                httpx.AsyncClient(follow_redirects=True, timeout=httpx.Timeout(timeout), headers=base,
                                  event_hooks={"response": [self._hook_response]}, **tls_kw)
            ]
        self._cursor = 0
        self._retries = max(0, int(retries))
        self._timeout = timeout
        self._ua = user_agent
        self._login = login if isinstance(login, dict) else None
        self._logged_in = False
        self._render = (render or "").strip()
        self._render_wait = float(render_wait or 0.0)  # JS 渲染取帧前等数据落地上限（秒，0=不等）
        self._renderer = None
        # P3 诊断信号：本次曾请求渲染但降级 httpx（engine 收尾读入 stats.render_degraded）
        self.render_degraded = False
        # 全局域名黑名单（已归一化条目）：请求发起后遍历重定向链每一跳 host，命中即抛 BlacklistBlocked
        self._blacklist = blacklist or []

    async def fetch(self, url: str, *, render: bool | None = None,
                    method: str = "GET", body: str | None = None) -> tuple[int, str]:
        """取页。`render` 为 None → 用实例配置；显式 `False` → 本次强制静态 httpx。

        逐次覆盖是为「仅列表页渲染」（`fetch.render_scope="list_only"`）：同一次 run 里
        列表/栏目页走浏览器、详情页回落 httpx，而 `render` 是实例级配置，无法按 URL 分派。
        v0.88 起入口链接级渲染覆盖会显式传 `True`（站点档关、单链接开）—— `bool(render)`
        的判定本来就支持，只是调用方现在真会这么用：`None`=实例配置, `True`=本次渲染,
        `False`=本次静态。代价是静态源上首次出现渲染链接时 renderer 才惰性初始化（按需）。

        `method` / `body`（v0.67 直连 POST 列表接口）：默认 `"GET"` / `None` —— 形参带默认值，
        故 `fetch(url)` 的**调用形态与字节行为逐字不变**（引擎 `_get` 与各注入桩的契约）。
        只在**显式声明**的种子上才会出现 `method="POST"`（引擎列表阶段按逐 URL 旁挂表传入），
        其余三阶段（整站/详情/sitemap）永不传。

        POST 与 `render` 互斥：`renderer` 只会 `page.goto`（GET），走了渲染就拿不到 POST 的
        body。故 **POST 优先、本次强制静态**（`render` 让位）——引擎侧已在声明 POST 的种子上
        显式传 `render=False` 并 emit WARN，此处再兜一道，防其它调用方误组合出「渲染一个
        POST 接口」这种必然抓回空壳的形态。
        """
        if method and method.upper() == "POST":
            return await self._http_fetch(url, method="POST", body=body)  # type: ignore[return-value]
        use_render = bool(self._render) if render is None else bool(render)
        if use_render:
            return await self._render_fetch(url)
        return await self._http_fetch(url)  # type: ignore[return-value]

    async def fetch_bytes(self, url: str, *, max_bytes: int | None = None) -> tuple[int, bytes]:
        """取**原始字节**（附件用）：不解码、不渲染。

        刻意做成与 `fetch` 并列的**兄弟方法**而非给它加参数 —— `fetch(url)` 的单参调用形态是
        引擎 `_get` 与各测试注入桩的契约（见 `engine._get` 里那段注释），加 kwarg 会把既有桩全打挂。
        附件不渲染：PDF/压缩包没有 DOM 可渲染，走浏览器纯属浪费。

        `max_bytes` 给定即走**流式**（边下边累加、超限当即抛 `AttachmentTooLarge`）：
        不先把整个响应收进内存再判超限 —— 上限 20MB 的语义在「坏站点回一份 2GB」时就是一次 OOM。
        """
        return await self._http_fetch(url, max_bytes=max_bytes)  # type: ignore[return-value]

    # ── 重定向链黑名单事前拦：每跳响应回来先判 Location，命中即不跟随 ──

    async def _hook_response(self, response) -> None:
        """重定向链「事前拦」（B10）：每跳响应先看 `Location` 目标主机是否命中黑名单。

        httpx 在跟随下一跳之前先调用本 hook（`_send_handling_redirects` 里 hooks
        先于 `_build_redirect_request` / `aread()` 执行）——命中即抛 BlacklistBlocked，
        目标域名**一个请求都不会发出去**（区别于仅靠 post-hoc `resp.history` 的「抓后拦」：
        先抓了黑名单域内容再抛异常）。相对跳转用 `response.url.join()` 解析成绝对 URL，
        同域相对跳转目标主机 = 当前主机，精确判定。最终响应（无 Location）直接放行，
        落到 fetch() 里的 post-hoc 兜底检查。httpx 捕获 hook 异常后会自行 `response.aclose()`。
        """
        if not self._blacklist:
            return
        if not getattr(response, "has_redirect_location", False):
            return
        location = response.headers.get("location", "")
        target = response.url.join(location) if location else None
        host = extract_host(str(target)) if target is not None else None
        if is_blacklisted_host(host, self._blacklist):
            raise BlacklistBlocked(host)

    # ── 代理池：轮询 + 故障切换 ──

    def _raise_on_blacklist(self, resp) -> None:
        """兜底：遍历重定向链每一跳 host，命中全局黑名单即抛（B10 后主拦截在 event hook，此处防御纵深）。

        `follow_redirects=True` 时 `resp.history` 保留每跳（`.request.url` 为跳转前 URL，
        `resp` 的 `.request.url` 为最终 URL）。**流式路径必须在读 body 之前调本函数** ——
        跳转目标只有拿到响应头才可见，先收字节就等于先把黑名单域的内容下了一轮。
        """
        if not self._blacklist:
            return
        for hop in [*resp.history, resp]:
            h = extract_host(str(hop.request.url))
            if is_blacklisted_host(h, self._blacklist):
                raise BlacklistBlocked(h)

    async def _http_fetch(self, url: str, *, max_bytes=_TEXT_PATH,
                          method: str = "GET", body: str | None = None):
        """`max_bytes` 未传（= `_TEXT_PATH` 哨兵）→ 文本路径（`(status, str)`，与历史行为逐字节一致）。

        显式传入 `max_bytes` → 字节路径（`(status, bytes)`，流式 + 超限即抛 `AttachmentTooLarge`）；
        `max_bytes=None` 是**合法的「不设上限」**，此时只流式收全、不做任何截断。

        为什么不用 `None` 当「文本路径」的哨兵：`fetch_bytes(url)` 漏传 `max_bytes` 会静默走文本
        路径、把 `decode_html` 出来的 **str** 标成 bytes 返回（签名写的可是 bytes）—— 调用方拿到的是
        被当文本洗过一遍的乱码。哨兵把「走哪条路」与「上限多少」拆成两个互不干扰的决定。

        `method="POST"` + `body`（v0.67 直连 POST 列表接口）：**只在文本路径**有意义（附件字节
        路径不接受 POST —— `fetch_bytes` 不传这两个参数，PDF/压缩包也没有「用 POST 取」的场景）。
        POST 与 GET 共用这下面**同一套**重试 / 代理池轮询故障切换 / 302 黑名单事前拦 / 解码链路，
        刻意不另起一条裸请求 —— 另起就等于把反爬与代理池对这条通道整体旁路。
        """
        if self._login and not self._logged_in:
            await self._do_login()
        last_exc: Exception | None = None
        n = len(self._clients)
        for attempt in range(self._retries + 1):
            client = self._clients[self._cursor]
            try:
                if max_bytes is _TEXT_PATH:
                    if (method or "").upper() == "POST":
                        resp = await client.post(url, headers=self._request_headers(post=True),
                                                 content=(body or "").encode("utf-8"))
                    else:
                        resp = await client.get(url, headers=self._request_headers())
                    self._cursor = (self._cursor + 1) % n  # 成功 → 下一请求轮询换代理
                    self._raise_on_blacklist(resp)
                    # 解码唯一入口 parser.decode_html（声明→utf-8→gb18030→latin-1 补位），不再本地重复实现
                    return resp.status_code, decode_html(resp.content, declared=_charset_of(resp))
                # 附件：流式。httpx 的 response hook 在 `_send_single_request` 之后、读 body
                # 与跟随重定向**之前**执行（见 Client._send_handling_redirects），故上面那个
                # `_hook_response` 的事前拦在流式下照常生效；下面再补一道显式兜底。
                async with client.stream("GET", url, headers=self._request_headers()) as resp:
                    self._cursor = (self._cursor + 1) % n
                    # 顺序要紧：先黑名单（不读字节），再 Content-Length（不读字节），最后才收。
                    self._raise_on_blacklist(resp)
                    declared = (resp.headers.get("content-length") or "").strip()
                    if max_bytes is not None and declared.isdigit() and int(declared) > max_bytes:
                        raise AttachmentTooLarge(f"Content-Length {int(declared)} 字节 > 上限 {max_bytes}")
                    buf = bytearray()
                    async for chunk in resp.aiter_bytes():
                        buf.extend(chunk)
                        if max_bytes is not None and len(buf) > max_bytes:
                            # 声明缺/撒谎时的兜底闸；边下边判，不会先收满整个响应
                            raise AttachmentTooLarge(f"已接收 {len(buf)} 字节 > 上限 {max_bytes}")
                    return resp.status_code, bytes(buf)
            except Exception as e:
                if isinstance(e, BlacklistBlocked):
                    raise  # 黑名单命中是确定性结果：不重试、不切换代理
                if isinstance(e, AttachmentTooLarge):
                    raise  # 体积是确定性事实：重试/换代理只会把同一份超大文件再下一遍
                last_exc = e
                self._cursor = (self._cursor + 1) % n   # 失败 → 故障切换到下一代理
                if attempt < self._retries:
                    backoff = 0.5 * (2 ** attempt)  # 指数退避
                    logger.info(
                        "抓取失败→退避重试: url=%s 第 %d/%d 次 %s（剩 %d 次, 退避 %.1fs）%s",
                        url, attempt + 1, self._retries + 1, type(e).__name__,
                        self._retries - attempt, backoff, _exc_tail(e),
                    )
                    await asyncio.sleep(backoff)
                else:
                    logger.warning("抓取失败且无重试余量: url=%s %s: %s", url,
                                   type(e).__name__, _exc_tail(e))
        raise last_exc  # type: ignore[misc]

    def _request_headers(self, post: bool = False) -> dict[str, str]:
        """逐请求头（客户端 base 之外的那几个）。`post=True` 时补默认 `Content-Type`。

        只在**用户没自己声明**时才补：`fetch.headers` 里写的 Content-Type 已在 client base 上，
        逐请求头会**盖过**它 —— 表单式（`application/x-www-form-urlencoded`）接口就靠这个覆盖，
        无条件补等于把那些站点悄悄改成发 JSON。
        """
        h: dict[str, str] = {}
        cookie = "; ".join(x for x in (self._cookie_header, self._session_cookie) if x)
        if cookie:
            h["Cookie"] = cookie
        if post and not self._has_content_type:
            h["Content-Type"] = _POST_CONTENT_TYPE
        return h

    # ── 登录态：表单登录一次，捕获会话 Cookie ──

    async def _do_login(self) -> None:
        self._logged_in = True  # 只试一次，失败不重试
        url = (self._login or {}).get("url") or ""
        form = (self._login or {}).get("form")
        if not url or not isinstance(form, dict):
            return
        # 登录 URL 同样过黑名单：命中则跳过登录（不发请求、不带会话），后续抓取照常进行
        if self._blacklist and is_blacklisted_host(extract_host(url), self._blacklist):
            logger.warning(f"登录 URL 命中全局域名黑名单，跳过登录（{url}）")
            return
        import httpx
        try:
            async with httpx.AsyncClient(
                follow_redirects=True, timeout=self._timeout,
                headers={"User-Agent": self._ua or _UA_DEFAULT,
                         "Accept-Language": "zh-CN,zh;q=0.9"},
                **self._tls_kw,  # 登录 POST 打的是同一台主机，必须同一套 TLS 口径
            ) as c:
                resp = await c.post(url, data=form)
            if resp.status_code >= 400:
                logger.warning(f"登录请求返回 {http_status_label(resp.status_code)}"
                               f"（{url}）——后续抓取可能不带会话")
            else:
                pairs = [f"{k}={v}" for k, v in resp.cookies.items()]
                if pairs:
                    self._session_cookie = "; ".join(pairs)
                    logger.info(f"登录成功：捕获 {len(pairs)} 个会话 Cookie（{url}）")
        except Exception as e:
            logger.warning(f"登录请求失败 {url}: {type(e).__name__}——继续抓取（可能无会话）")

    # ── JS 渲染：懒加载 playwright，未装降级 ──

    async def _render_fetch(self, url: str) -> tuple[int, str]:
        if self._renderer is None:
            from .renderer import PlaywrightRenderer
            self._renderer = PlaywrightRenderer()
        # P3 渲染并发上限：async with 内抛错也会自动释放信号量（ImportError 降级路径同）
        async with _get_render_sem():
            try:
                # render_wait：等 JS 异步数据落地（有界 networkidle）后再截帧，0=保持 domcontentloaded 即取
                return await self._renderer.fetch(url, timeout=self._timeout, render_wait=self._render_wait)
            except ImportError:
                # playwright 未安装 → 本次及后续降级 httpx，不打断采集
                self.render_degraded = True
                logger.warning("playwright 未安装（需 `pip install playwright && playwright install chromium` 启用 JS 渲染）——降级为 httpx 抓取")
                self._render = ""
                self._renderer = None
                return await self._http_fetch(url)

    async def close(self) -> None:
        for client in self._clients:
            try:
                await client.aclose()
            except Exception:
                pass
        if self._renderer is not None:
            try:
                await self._renderer.close()
            except Exception:
                pass
