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

    async def fetch(self, url: str) -> tuple[int, str]:
        if self._render:
            return await self._render_fetch(url)
        return await self._http_fetch(url)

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

    async def _http_fetch(self, url: str) -> tuple[int, str]:
        if self._login and not self._logged_in:
            await self._do_login()
        last_exc: Exception | None = None
        n = len(self._clients)
        for attempt in range(self._retries + 1):
            client = self._clients[self._cursor]
            try:
                resp = await client.get(url, headers=self._request_headers())
                self._cursor = (self._cursor + 1) % n  # 成功 → 下一请求轮询换代理
                # 黑名单覆盖重定向链每一跳的兜底（B10 后主拦截在 event hook，此处防御纵深）：
                # follow_redirects=True 时 resp.history 保留每跳（`.request.url` 为跳转前 URL，
                # resp 的 `.request.url` 为最终 URL）。命中即抛。
                if self._blacklist:
                    for hop in [*resp.history, resp]:
                        h = extract_host(str(hop.request.url))
                        if is_blacklisted_host(h, self._blacklist):
                            raise BlacklistBlocked(h)
                # 解码唯一入口 parser.decode_html（声明→utf-8→gb18030→latin-1 补位），不再本地重复实现
                return resp.status_code, decode_html(resp.content, declared=_charset_of(resp))
            except Exception as e:
                if isinstance(e, BlacklistBlocked):
                    raise  # 黑名单命中是确定性结果：不重试、不切换代理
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

    def _request_headers(self) -> dict[str, str]:
        cookie = "; ".join(x for x in (self._cookie_header, self._session_cookie) if x)
        return {"Cookie": cookie} if cookie else {}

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
                logger.warning(f"登录请求返回 HTTP {resp.status_code}（{url}）——后续抓取可能不带会话")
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
