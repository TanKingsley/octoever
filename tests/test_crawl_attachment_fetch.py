"""`CrawlFetcher.fetch_bytes`（附件字节通道，v0.63）测试：流式 + 超限即抛。

为什么单独一条通道：`fetch` 的 body 固定走 `decode_html` → PDF 二进制进去必成乱码。附件要的是
**原始字节**。做成与 `fetch` 并列的兄弟方法而非给它加参数 —— `fetch(url)` 的单参调用形态是引擎
`_get` 与各处注入桩的生命线（加 kwarg 会把桩全打挂）。

`AttachmentTooLarge` 是**哨兵异常，不是抓取错误**：体积是确定性事实，重试与换代理只会把同一份
超大文件再下一遍。故它必须**穿透** fetcher 的重试循环直达调用方（引擎 `_get` 就地消化成空体），
本文件守住的就是这条。
"""

import asyncio

import httpx
import pytest

from octoever.crawl.fetcher import AttachmentTooLarge, CrawlFetcher


def _fetcher(handler, *, retries=0):
    """CrawlFetcher + httpx MockTransport（构造器本身零 IO，替换 `_clients` 即可）。"""
    f = CrawlFetcher(retries=retries)
    f._clients = [httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)]
    f._cursor = 0
    return f


def test_fetch_bytes_returns_raw_bytes():
    def h(req):
        return httpx.Response(200, content=b"%PDF-1.7 \x00\x01\x02",
                              headers={"content-type": "application/pdf"})

    status, body = asyncio.run(_fetcher(h).fetch_bytes("https://x/a.pdf"))
    assert status == 200
    assert body == b"%PDF-1.7 \x00\x01\x02"          # 原样字节，没被 decode_html 当文本处理


def test_fetch_bytes_rejects_over_declared_content_length():
    """声明了 Content-Length 且超限 → **不读字节**直接抛（不先把整个大文件收进内存）。"""
    hits = []

    def h(req):
        hits.append(req.url)
        return httpx.Response(200, content=b"x" * 100, headers={"content-length": "100"})

    f = _fetcher(h, retries=2)
    with pytest.raises(AttachmentTooLarge):
        asyncio.run(f.fetch_bytes("https://x/big.bin", max_bytes=10))
    assert len(hits) == 1        # 确定性事实：**绝不重试**（重试只是再下一遍同一份大文件）


def test_fetch_bytes_rejects_over_streamed_body_without_content_length():
    """无 Content-Length（分块响应）→ 靠边下边累加兜住，同样不重试。"""
    hits = []

    async def _chunks():
        # 异步迭代体：AsyncClient 的分块响应必须是 AsyncByteStream（同步 iter 会被 httpx 拒掉）
        yield b"y" * 40
        yield b"y" * 40

    def h(req):
        hits.append(req.url)
        return httpx.Response(200, content=_chunks())

    f = _fetcher(h, retries=2)
    with pytest.raises(AttachmentTooLarge):
        asyncio.run(f.fetch_bytes("https://x/chunked.bin", max_bytes=50))
    assert len(hits) == 1


def test_fetch_bytes_within_limit_returns_everything():
    def h(req):
        return httpx.Response(200, content=b"z" * 50)

    status, body = asyncio.run(_fetcher(h).fetch_bytes("https://x/ok.pdf", max_bytes=50))
    assert status == 200 and len(body) == 50


def test_fetch_bytes_error_status_still_returns_bytes():
    """4xx/5xx 不抛：与 `fetch` 同口径返回 `(status, body)`，由调用方按状态码记失败。"""
    def h(req):
        return httpx.Response(404, content=b"not found")

    status, body = asyncio.run(_fetcher(h).fetch_bytes("https://x/gone.pdf"))
    assert status == 404 and body == b"not found"


def test_fetch_bytes_without_limit_is_still_bytes():
    """`max_bytes` 缺省 ≠ 文本路径（哨兵 `_TEXT_PATH` 的全部用意）：

    `fetch_bytes(url)` 漏传上限若被当成「走文本路径」，返回的是 `decode_html` 洗过的 **str** ——
    调用方以为拿到原始字节，实际是被当文本解过一遍的东西（GB18030 站尤其明显）。
    """
    def h(req):
        return httpx.Response(200, content="<html>中文</html>".encode("gb18030"),
                              headers={"content-type": "text/html; charset=gb18030"})

    status, body = asyncio.run(_fetcher(h).fetch_bytes("https://x/raw.bin"))
    assert status == 200
    assert isinstance(body, bytes) and body.startswith(b"<html>")


def test_fetch_text_path_unchanged():
    """回归：`max_bytes is None` 的既有文本路径逐字节不变（返回 str，仍走编码嗅探）。"""
    def h(req):
        return httpx.Response(200, content="<html>中文</html>".encode("gb18030"),
                              headers={"content-type": "text/html; charset=gb18030"})

    status, body = asyncio.run(_fetcher(h).fetch("https://x/page.html"))
    assert status == 200
    assert isinstance(body, str) and "中文" in body
