"""渲染器状态码口径（v0.87）：`PlaywrightRenderer.fetch` 回的必须是**真实**的 HTTP 状态。

**病根**：原实现结尾写死 `return 200, html`。风控挑战页（瑞数 / WAF 一类）的真实序列是
`412`（挑战页）→ 挑战 JS `200` → 脚本再请求一次主文档 `400`（实测甘肃省公安厅 gat.gansu.gov.cn）。
写死 200 会把「被拦下」伪装成「抓到了但这一页没内容」—— 引擎侧 `status < 400` 的成功分支照走，
反爬计数、失败样本、`http_4xx` 指标**整套失败判定全被绕过**，症状是「跑完不报错、产出 0、日志无痕」。

修法：监听 response，取**最后一次主文档响应**的状态。取最后一次而非首次，是因为
「挑战 → 通过 → 再跳一次真页面」的站点最后一次就是 200，如实回传才既不会把拦截当成功，
也不会把自愈的成功误报成失败。

本文件用假 page 单测这条口径 —— 不需要真浏览器，也不联网。
"""

import asyncio

from octoever.crawl.renderer import PlaywrightRenderer


class _Req:
    def __init__(self, resource_type: str) -> None:
        self.resource_type = resource_type


class _Resp:
    def __init__(self, status: int, resource_type: str = "document") -> None:
        self.status = status
        self.request = _Req(resource_type)


class _FakePage:
    """只实现 `fetch` 实际用到的那几口：on / goto / content / close。"""

    def __init__(self, docs, subs=()) -> None:
        self._docs = list(docs)          # 主文档响应状态序列（按发生顺序）
        self._subs = list(subs)          # 子资源响应状态（不该影响结果）
        self._handlers = []
        self.closed = False

    def on(self, event, fn) -> None:
        if event == "response":
            self._handlers.append(fn)

    def _fire(self, r) -> None:
        for fn in self._handlers:
            fn(r)

    async def goto(self, url, **kw):
        for s in self._docs:
            self._fire(_Resp(s))
        for s in self._subs:
            self._fire(_Resp(s, resource_type="script"))
        return _Resp(self._docs[0]) if self._docs else None

    async def content(self) -> str:
        return "<html>rendered</html>"

    async def close(self) -> None:
        self.closed = True


class _FakeBrowser:
    def __init__(self, page: _FakePage) -> None:
        self._page = page

    async def new_page(self) -> _FakePage:
        return self._page


def _render(url: str, page: _FakePage) -> tuple[int, str]:
    """`_browser` 非空 → `_ensure` 直接返回，跳过 playwright 导入（本测试不依赖它）。"""
    r = PlaywrightRenderer()
    r._browser = _FakeBrowser(page)
    try:
        return asyncio.run(r.fetch(url, timeout=5, render_wait=0))
    finally:
        r._browser = None


class TestRenderStatus:
    def test_normal_page_still_returns_200(self):
        """回归：正常页面照旧 200（这条与改动前逐字节一致）。"""
        status, html = _render("https://x.com/", _FakePage([200]))
        assert (status, html) == (200, "<html>rendered</html>")

    def test_challenge_page_returns_final_status_not_200(self):
        """核心回归：瑞数式「412 → 挑战 JS → 再请求 400」必须回 400，而不是写死的 200。"""
        status, _ = _render("https://x.com/", _FakePage([412, 400]))
        assert status == 400

    def test_redirect_chain_returns_last_document_status(self):
        """重定向链同理取最后一跳（301 → 200 要回 200，别把跳转码当最终结果）。"""
        status, _ = _render("https://x.com/", _FakePage([301, 200]))
        assert status == 200

    def test_challenge_then_success_reports_success(self):
        """挑战通过后再跳真页面 → 200：如实回传，不把自愈的成功误报成失败。"""
        status, _ = _render("https://x.com/", _FakePage([412, 200]))
        assert status == 200

    def test_subresource_statuses_are_ignored(self):
        """只有**主文档**算数：页面里 404 的图/挂掉的脚本不能污染这一页的状态。"""
        status, _ = _render("https://x.com/", _FakePage([200], subs=[404, 500, 403]))
        assert status == 200

    def test_no_document_response_falls_back_to_200(self):
        """拿不到任何主文档响应（about:blank 一类）→ 回落 200，保持旧行为不误报失败。"""
        status, _ = _render("https://x.com/", _FakePage([]))
        assert status == 200
