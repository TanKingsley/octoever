"""爬取引擎 —— 采集源配置 → [{ref, content, _crawled_at, ...}]。

接入点：`run_crawl(source, ...)` 接收完整采集源配置（store 里的 item），
按类型执行抓取/解析/去重，输出抽取引擎消费的 `[{ref, content}]` 列表：

- `ref = crawl:{url}`：稳定键（不带时间戳），`conflict_strategy=overwrite` 按它增量覆盖
- `_crawled_at` / `_url` / `_title` 透传元数据，抽取引擎忽略、落库时可用
- 运行时合规红线强制生效：allowed_domains 硬校验 + robots.txt 尊重 + rate_per_min 限速
- 原始 HTML 落 `{raw_root}/{source_id}/{yyyy-mm-dd}/{url_hash}.html`，默认留 7 天，每次运行后清理超期

类型：
- single_page / api：seeds 即目标页
- list_page：抓列表页（含可选分页 `parse.pagination` 的 `{n}` 模板）→ selector 抽详情链接
- sitemap：解析 `<loc>` 列表
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import itertools
import json
import logging
import re
import shutil
import time
import urllib.parse
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable

from ..config import settings
from . import metrics
from .anticrawl import AntiCrawlBlocked
from .rate_default import rate_default  # 限速默认值唯一事实源（0=不限速，勿 or 吞 0）
from .fetcher import AttachmentTooLarge, CrawlFetcher, http_status_label, legacy_tls_hint
from .jpage import extract_embedded_list
from .parser import (api_to_text, extract_field, extract_link_entries,
                     extract_link_entries_from_json_html, extract_links, extract_text,
                     extract_title_ex, extract_urls_from_json, looks_like_json, parse_sitemap)
from .robots import RobotsChecker
from .security import (BlacklistBlocked, extract_host, host_in_allowed,  # host_in_allowed 仅剩域名规则匹配处（:316）
                       is_blacklisted_host, load_domain_blacklist, scope_allows)
from .ua import DEFAULT_UA  # 默认 UA 唯一事实源（真实浏览器 UA）

logger = logging.getLogger(__name__)

# emit_log 缺省兜底的级别映射：SUCCESS 归 INFO，WARN/WARNING 归 WARNING，其余照日志级
_EMIT_LOG_LEVELS = {"DEBUG": logging.DEBUG, "INFO": logging.INFO, "SUCCESS": logging.INFO,
                    "WARN": logging.WARNING, "WARNING": logging.WARNING, "ERROR": logging.ERROR}


def _default_emit_log(level: str, msg: str) -> None:
    """无 emit_log 回调时的兜底：按级别落模块 logger（原先缺省完全静默 → 问题不可见）。"""
    lv = str(level or "").upper() or "INFO"
    logger.log(_EMIT_LOG_LEVELS.get(lv, logging.INFO), "[emit][%s] %s", lv, msg)


class CrawlCancelled(Exception):
    """手动终止任务：stop 端点置位 cancel_event，run_crawl 在抓取边界检查并抛出。

    与普通抓取失败区分 —— runner 捕获后按 status=cancelled 回写，而非 error。
    """


_UA_DEFAULT = DEFAULT_UA  # 兜底默认 = 真实浏览器 UA（ua.py；站点/源显式 UA 覆盖优先）
_RAW_MAX_BYTES = 2 * 1024 * 1024  # 原始 HTML 单文件上限 2MB

# 持续增量（v0.34）生效的源类型：仅「发现新 URL」的列表/站点地图。single_page/api 种子即
# 内容页无新发现；whole_site URL-only 语义弱（漏已抓页改版、新页依赖种子每轮重抓）留内容指纹
# 轮。engine/runner/routes 用同一常量判定（source.incremental 顶层布尔 + 本判定）。
_INCREMENTAL_TYPES = ("list_page", "sitemap")

# 整站递归（whole_site）硬顶：源配置 / env 默认值都先钳到这两档，杜绝配置越界打爆站点
_WS_MAX_DEPTH_CEIL = 8
_WS_MAX_PAGES_CEIL = 2000

# 整站递归跳过静态资源链接（跟随这类 URL 纯属浪费配额，且大概率 403/重复 404）
_WS_ASSET_EXTENSIONS = frozenset((
    "jpg", "jpeg", "png", "gif", "webp", "svg", "ico", "bmp", "avif",
    "css", "js", "mjs", "map", "json",
    "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "csv", "zip", "rar", "7z", "gz", "tar",
    "mp3", "mp4", "avi", "mov", "mkv", "webm", "wav", "ogg", "flv", "woff", "woff2", "ttf", "otf",
    "exe", "apk", "dmg", "iso",
))


def _is_asset_url(url: str) -> bool:
    """命中静态资源扩展名（含查询串）。非 http(s) 协议、无扩展名路径一律 False（交给其它过滤）。"""
    if not url.startswith(("http://", "https://")):
        return False
    path = url.split("?", 1)[0].split("#", 1)[0].rstrip("/")
    if not path:
        return False
    dot = path.rfind(".")
    if dot < 0 or "/" in path[dot:]:
        return False  # 无扩展名，或点在路径段里（如 /a.b/c）
    return path[dot + 1:].lower() in _WS_ASSET_EXTENSIONS


def _conn_fail_reason(e: Exception) -> str:
    """连接层失败的 `failed_urls[].reason`（落 run 记录、详情页直接展示）。

    老式 TLS 重协商失败时**换成人话**：原始串是
    `连接失败: ConnectError: [SSL: UNSAFE_LEGACY_RENEGOTIATION_DISABLED] unsafe legacy…`，
    既不可读、又会被 [:120] 截断掉关键信息，用户无从知道该开哪个开关（见 fetcher.legacy_tls_hint）。
    其余错误保持原口径不变；原始异常始终照常进 WARN 日志，排查不丢信息。
    """
    raw = f"连接失败: {type(e).__name__}: {str(e)[:120]}"
    hint = legacy_tls_hint(str(e))
    return f"连接失败（TLS）：{hint}" if hint else raw


def _parse_fail_reason(e: Exception) -> str:
    """消费/解析阶段异常的 `failed_urls[].reason`（与 `_conn_fail_reason` 同族，但归**提取槽**）。

    给用户看的失败样本，`类型 + 摘要` 足够定位原因；完整异常照常进 WARN 日志，排查不丢信息。
    归提取槽（`extract=True`）是因为「页面抓到了、解析炸了」与「HTTP 4xx/抓取连接失败」排查方向
    完全不同，混进一个槽会把 HTTP 失败样本挤掉（见 `_record_fail` 的分槽说明）。
    """
    return f"页面解析失败: {type(e).__name__}: {str(e)[:80]}"


# ── 附件正文（v0.63）────────────────────────────────────────────────────────
# 详情页正文以附件（PDF/Word）发布的栏目（河南公安厅「规范性文件」即此形态：`.content` 里只有
# 一个 <a href="…pdf">，抓到的「正文」= 文件名）。由 parse.attachment_selector 显式开启，默认关。
# 解析复用 `utils/doc_parser`（PDF 文本层 / docx / xlsx / CSV / 图片 OCR），不新写解析器。

# 可直接按扩展名分派的文档类型 = **doc_parser 真正有分派分支的那几种**。刻意不含 rtf/ppt/ofd：
# `_parse_content` 对没有分支的后缀会落到末尾 `raw.decode("utf-8", errors="replace")` —— 二进制
# 解成乱码却当成正文入库，比「不支持的附件类型」坏得多。宁缺毋滥。
_ATTACHMENT_DOC_EXTS = frozenset(("pdf", "doc", "docx", "xls", "xlsx", "csv", "md", "txt"))
# 明确的**非文档**后缀，不进候选、不浪费请求：
# - 网页：选择器一放宽就会抽到「在线预览」「相关政策」这类链接，而 `doc_parser._parse_content`
#   在按扩展名分派**之前**先嗅探 HTML → 一个预览页会被解析成平台壳的正文，静默返回一段看起来
#   像正文的垃圾（比失败更坏：用户以为抓到了）。**带查询串的除外**（`download.php?id=7` 那类
#   后缀不预示内容，交给魔数定夺）。
# - 图片 / 压缩包 / 音视频 / 可执行文件：doc_parser 里要么是另一条 OCR 重活（扫描件正文是独立的
#   需求），要么根本不支持；本期只服务「正文以文档附件发布」这一形态。
_ATTACHMENT_SKIP_EXTS = frozenset((
    "html", "htm", "shtml", "xhtml", "jsp", "asp", "aspx", "php", "do", "action",
    "jpg", "jpeg", "png", "gif", "bmp", "webp", "svg", "ico", "avif", "tiff", "tif",
    "zip", "rar", "7z", "gz", "tar", "bz2",
    "mp3", "mp4", "avi", "mov", "mkv", "webm", "wav", "ogg", "flv",
    "exe", "apk", "dmg", "iso",
))
# 二进制魔数 → 等效扩展名（URL 无扩展名 / 后缀不可信时的兜底：`/download?id=7` 这类）。
# ZIP 容器（docx/xlsx/pptx 同一族）与 OLE 复合文档（旧版 doc/xls/ppt 同一族）只能定到「族」，
# 落到 `parse_attachment_text` 里再逐一试解析，第一个出文本的胜出。
_ATTACHMENT_MAGIC = (
    (b"%PDF-", "pdf"),
    (b"PK\x03\x04", "zip"),
    (b"\xd0\xcf\x11\xe0", "ole"),
)
# `_decoded_looks_like_document` 专用的 **ASCII 子集**（v0.84）：只保留解码链下逐字节可靠的魔数。
# `\xd0\xcf\x11\xe0`（OLE）**不在内** —— 抓取器按 `declared → utf-8 → gb18030 → latin-1` 解码，
# 这串非 ASCII 字节经 gb18030 会变成别的字符，拿它比对只会误判。认不出就 fail-open 当 HTML。
_ASCII_DOC_MAGIC = (b"%PDF-", b"PK\x03\x04")

# 单页最多尝试几个候选（保序取前 N）：选择器写宽时页面上可能挂着几十个链接，
# 每个都是一次真实请求 + 一个预算单位，不设闸就是「一条详情页烧掉整轮预算」。
_ATTACHMENT_MAX_TRIES = 3

# ── 内嵌 JS 媒体数组（v0.72）────────────────────────────────────────────────
# TRS / 汇岚政务模板的「附件」区块：真实地址只写在 <script> 的 JS 对象字面量里，页面上那个
# `<a href="…docx">` 是 `document.write` 在浏览器里**现拼**的 —— 静态抓取时那段 DOM 压根不存在。
# 实测（2026-09-14 辽宁省公安厅 gat.ln.gov.cn）：原始 HTML 里指向 .docx/.pdf 的 `<a>` **0 个**，
# 而页面里有 `attachHuilanMediaArray.push({'src':'/gat/…/2024062515061587390.docx',
# 'title':'辽公通［2020］191号 …通知.docx','type':'ATTACHMENT'})`。
#
# 与 jpage 的**内嵌 XML 列表**是同一族做法：数据随首屏 HTML 一起下发 —— 不需要 Playwright、
# 不需要逆向 JS、不需要额外请求（渲染那条路的代价是整轮串行 + 每页起一次浏览器）。
#
# 判据是**双闸**（键名像地址 + 值后缀是已知文档类型），不是保守而是必需：JS 里到处是
# `'/static/app.js'` 这类字符串字面量，只按「不是网页后缀」放行的话候选队列会被噪声占满 ——
# 每个候选都是一次真实请求 + 一个抓取预算单位，而候选上限只有 `_ATTACHMENT_MAX_TRIES` 个。
_SCRIPT_BODY_RE = re.compile(r"<script\b[^>]*>(.*?)</script\s*>", re.S | re.I)
# 一层对象字面量（真实模板没有嵌套对象）；上限 2000 字防意外跑飞。
_JS_OBJ_RE = re.compile(r"\{([^{}]{0,2000})\}", re.S)
# `key: 'value'` / `"key":"value"`；值允许 `\'` 这类转义。**值前的引号是必须的** ——
# 少了它，`'http://x.pdf'` 里那个 `http:` 也会被认成一个键。
_JS_KV_RE = re.compile(r"""['"]?([A-Za-z_$][\w$]*)['"]?\s*:\s*(['"])((?:[^\\]|\\.)*?)\2""", re.S)
# 哪些键名算「这是个地址」（小写比较）。**用 tuple 不用 set**：命中顺序必须可复现
# （set 的迭代顺序随 PYTHONHASHSEED 变，同一页两次跑会给出不同的 URL/名字）。
_JS_URL_KEYS = ("src", "url", "href", "file", "fileurl", "filepath", "path",
                "downloadurl", "attachurl", "attachpath", "docurl")
# 哪些键名算「这是给用户看的名字」，**按优先级**排列（`title` 是模板里明确的文档名，最可信）。
# 取到的名字直接喂 v0.71 的命名 —— `_attachment_stem` 会剥掉与真实格式同名的那个后缀
# （模板里的 title 通常自带 `.docx`），故这里**不要**自己先剥一遍。
_JS_TITLE_KEYS = ("title", "filename", "filetitle", "name", "origname", "originalname")


def extract_embedded_media(body: str, base_url: str) -> list[tuple[str, str]]:
    """HTML 的 `<script>` 里**内嵌 JS 媒体数组**中的文档条目 → `[(绝对 URL, 名字)]`（保序、去重）。

    `name` 取自 JS 的 `title` 一类字段（可能为空串）；URL 相对 JS 里的写法（多为 `/gat/…`
    绝对路径）经 `urljoin(base_url, …)` 归一。

    **fail-open 是第一纪律**（同 `jpage.extract_embedded_list`）：认不出就是 `[]`，不抛错、
    不告警 —— 99% 的页面本来就没有这种东西，把它当异常是自找噪声。
    """
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for sm in _SCRIPT_BODY_RE.finditer(body or ""):
        for om in _JS_OBJ_RE.finditer(sm.group(1)):
            kv = {k.lower(): v for k, _q, v in _JS_KV_RE.findall(om.group(1))}
            rel = ""
            for k in _JS_URL_KEYS:
                val = (kv.get(k) or "").strip()
                if val and _url_ext(val) in _ATTACHMENT_DOC_EXTS:
                    rel = val
                    break
            if not rel:
                continue
            url = urllib.parse.urljoin(base_url, rel)
            if url in seen:
                continue
            seen.add(url)
            name = next((kv[k].strip() for k in _JS_TITLE_KEYS if (kv.get(k) or "").strip()), "")
            out.append((url, name))
    return out


def attachment_candidates(body: str, selector: str, base_url: str) -> list[tuple[str, str]]:
    """详情页 HTML → **像文档的**附件候选 `[(URL, 名字)]`（保序：已知文档扩展名的在前，未知的在后）。

    两个来源**并列**（不是「选择器找不到才兜底」—— 辽宁站两种形态同时存在，兜底会漏掉一半）：

    ① 选择器命中的链接。名字**留空**：正文容器里的锚文本常是「下载」「点击下载」，拿它当文件名
       会得到一堆 `下载.pdf`；这类条目的名字由调用方按页面标题兜（`_attachment_stem`）。
    ② 内嵌 JS 媒体数组（`extract_embedded_media`）。名字取自 JS 的 `title` 字段 ——
       那是**文档自己的名字**，比页面标题更准，也正是用户在目录页上看到的那个。

    为什么不能直接取 `extract_links(...)[0]`：选择器命中什么就是什么，一个 `div.content a`
    会把「在线预览」「相关政策」这类网页也算进来，而它们被 doc_parser 解析出的东西看着像正文、
    实则平台壳 —— 静默的错数据。故先按扩展名筛：文档后缀入选、网页后缀排除、判不出来的
    （无扩展名 / `/download?id=7`）留在队尾靠**下载后魔数**定夺（见 `attachment_ext_effective`）。
    """
    urls: list[tuple[str, str]] = []
    if (selector or "").strip():
        urls = [(u, "") for u in extract_links(body, selector, base_url)]
    urls += extract_embedded_media(body, base_url)
    docs: list[tuple[str, str]] = []
    unknown: list[tuple[str, str]] = []
    seen: set[str] = set()
    for u, name in urls:
        if u in seen:
            continue  # 同一份文档被两条来源同时点到（选择器 + JS 数组）→ 只下一次
        seen.add(u)
        ext = _url_ext(u)
        if ext in _ATTACHMENT_DOC_EXTS:
            docs.append((u, name))
        elif ext in _ATTACHMENT_SKIP_EXTS and "?" not in u:
            continue  # 静态非文档（`x.html` / `x.zip` / `x.jpg`）→ 不是附件
        elif not ext and u.split("?", 1)[0].endswith("/"):
            continue  # 目录式路径（`/list/`）→ 列表页，不是附件
        else:
            # 无扩展名 / 不认识的后缀 → 魔数定夺（含带查询串的动态下载端点 `download.php?id=7`）
            unknown.append((u, name))
    return docs + unknown


def _url_ext(url: str) -> str:
    """URL 路径段里的扩展名（小写，不含点）；判不出返回空串。

    只看最后一个路径段且要求点不在目录名里 —— 与 `_is_asset_url` 同口径（`/a.b/c` 不算扩展名）。
    """
    path = (url or "").split("?", 1)[0].split("#", 1)[0].rstrip("/")
    seg = path.rsplit("/", 1)[-1]
    dot = seg.rfind(".")
    return seg[dot + 1:].lower() if dot > 0 else ""


def _is_document_url(url: str) -> bool:
    """详情页**自身**就是一份文档（`…/xx.pdf`）—— 与「页面里挂着附件链接」是两回事（v0.69）。

    两档判据，都零请求零开销：

    ① **路径后缀**（v0.69 原口径）：`/a/b.pdf`。
    ② **查询串参数值**（v0.84，上海市公安 `…/gwk/resource/file?pathname=…/xx.pdf&filename=yy.pdf`
       事故）：政务站的下载端点常把真名放在查询串里，路径末段只是个无后缀的动作名（`file` /
       `download`）。只看①时这类地址判成 HTML 页 → 抓回的是 PDF 字节，却被 `decode_html`
       解成一整页乱码当正文落库 —— 一百多行 × 每行几十万字，快照负载直接冲到 148MB 撞穿
       MySQL `max_allowed_packet`，快照写不进去而**行数看着是对的**（run 210）。

    ② 的**误报面（如实记，别再想当然）**：少数站点的「在线预览」壳页也长成
    `/view?file=x.pdf`（返回 HTML 而非 PDF）。这类地址会被当成文档页 → 走 `_detail_consume`
    的文档分支 → **不出行 + 一条 WARN**，而不是像今天那样正常抽正文。两道防线各挡一半，
    都很有限：`_ATTACHMENT_SKIP_EXTS` 只挡得住路径末段**明写** `.php` / `.aspx` 的那种；
    `_decoded_looks_like_document` **帮不上忙** —— 那个兜底只在**反方向**做工（URL 像 HTML、
    实际是文档），URL 已经判成文档的这半边它压根轮不到执行。实测爆炸半径：拿库里 2430 条
    历史快照 URL 跑新旧判据对比，**差异 0 条**；但这不是安全证明，只说明本部署的存量源里
    没有这种形态。
    """
    ext = _url_ext(url)
    if ext in _ATTACHMENT_DOC_EXTS:
        return True
    if ext in _ATTACHMENT_SKIP_EXTS:
        return False  # 路径末段明写网页/脚本后缀：查询串说什么都不算文档（`view.php?file=x.pdf`）
    query = urllib.parse.urlsplit(url or "").query
    if not query:
        return False
    for _key, val in urllib.parse.parse_qsl(query, keep_blank_values=False):
        # 参数值可能是路径（`pathname=2/0001/…/x.pdf`）或纯文件名（`filename=关于印发….pdf`），
        # `_url_ext` 两种都取得到末段后缀 —— 别再发明一套「怎么从参数值里取后缀」。
        if _url_ext(val) in _ATTACHMENT_DOC_EXTS:
            return True
    return False


def _decoded_looks_like_document(body) -> bool:
    """抓回来的这份 body **其实是一份文档的原始字节**（v0.84，兜底判据）。

    给 `_is_document_url` 兜底：URL 一点线索都没有的地址（`/detail?id=7` 直接吐 PDF）它判不出来，
    而文本路径已经花过一次请求 + 一次解码，只剩「解码后的头几个字符」这个证据可用。走 ASCII 魔数，
    因为 `decode_html` 的解码链是 `declared → utf-8 → gb18030 → latin-1`：ASCII 字节在任何一档
    下都逐字节还原，非 ASCII 魔数（OLE 的 `\\xd0\\xcf`）经 gb18030 会变成别的东西。
    **认不出来就返回 False（fail-open）** —— 这条路径的默认行为是「当 HTML 处理」，猜错没有代价。

    `bytes` 入参恒返回 False：`body` 是 bytes 只发生在 `doc_raw` 为真的文档页上，而那一路
    本来就是 `is_doc`，不需要兜底。
    """
    if not isinstance(body, str) or not body:
        return False
    head = body[:8].encode("latin-1", errors="ignore")
    return any(head.startswith(magic) for magic in _ASCII_DOC_MAGIC)


def _doc_title_from_url(url: str) -> str:
    """文档页的标题 = URL 末段文件名（URL 解码、去后缀）。

    这类页没有 HTML，`title_selector` 无从执行，文件名是**唯一**可用的来源，也正是用户
    在目录页上点进来时看到的那个名字。取法与 `_save_attachment` 的 stem 同口径
    （`seg.rpartition(".")[0]`）—— 别在这里另发明一套「怎么从 URL 取名字」。
    """
    seg = (url or "").split("?", 1)[0].split("#", 1)[0].rstrip("/").rsplit("/", 1)[-1]
    seg = urllib.parse.unquote(seg)
    return seg.rpartition(".")[0] if "." in seg else seg


def attachment_ext_effective(name: str, raw: bytes) -> str:
    """附件**实际**格式：优先 URL 扩展名，判不出来（或不可信）时看魔数 → 返回等效扩展名。

    返回空串 = 认不出来（既无扩展名又无已知魔数）→ 调用方按「不支持的附件类型」跳过。
    这是防「把二进制当 utf-8 解码成乱码」的唯一闸门：`doc_parser._parse_content` 对空扩展名的
    兜底就是 `raw.decode("utf-8", errors="replace")`。
    """
    ext = _url_ext(name)
    if ext in _ATTACHMENT_DOC_EXTS:
        return ext  # 已知文档后缀直接采信（docx 容器/旧版 OLE 由 doc_parser 内部分派）
    head = raw[:8]
    for magic, mapped in _ATTACHMENT_MAGIC:
        if head.startswith(magic):
            return mapped  # 认不出的后缀（或没有后缀）→ 以**内容**为准
    return ""


def parse_attachment_text(name: str, raw: bytes, *, ocr: bool = False) -> str:
    """附件字节 → 文本。**同步重活**：调用方必须丢进工作线程（见 `_detail_consume` 的 to_thread）。

    - `pdf`：默认**只抽文本层**（`_parse_pdf_text`）—— 用户已拍板默认不 OCR（慢、吃内存，
      doc_parser 自陈 512M 容器会 OOM）；无文字层的扫描件**如实返回空串**，由调用方记可见失败。
      只有显式开了 `crawl_attachment_ocr` 才走 `_parse_pdf`（文本层优先、无层降级 OCR）。
    - `zip` / `ole` 族（后缀认不出、只定到容器族）：按 docx → xlsx / doc 依次试，第一个出文本的胜出。
    - 认不出格式（`attachment_ext_effective` 返回空）或不在支持集 → 空串 = 「不支持的附件类型」。
    """
    from ..utils import doc_parser  # 懒导入：doc_parser 拖 pymupdf/python-docx 等重依赖
    ext = attachment_ext_effective(name, raw)
    if ext == "pdf":
        return doc_parser._parse_pdf(raw) if ocr else doc_parser._parse_pdf_text(raw)
    if ext == "zip":
        for probe in ("x.docx", "x.xlsx"):  # 同一容器族，逐个试到出文本为止
            try:
                text = doc_parser._parse_content(probe, raw)
            except Exception:
                continue
            if (text or "").strip():
                return text
        return ""
    if ext == "ole":
        return doc_parser._parse_content("x.doc", raw)  # 旧版二进制 Office → docx 失败后走 LibreOffice
    if ext in _ATTACHMENT_DOC_EXTS:
        return doc_parser._parse_content(f"x.{ext}", raw)
    return ""


def attachment_merge_text(text: str, att_text: str, mode: str) -> str:
    """正文与附件文本合成（纯函数，单测入口）。

    - `append`：正文后追加（正文为空时不留前导空行）
    - `fallback`（默认）：**替换** —— 只会在正文确实过短时走到这里（调用方已判阈值），
      故「替换」不会丢掉真正文；反过来若在长正文上误用替换，是配置意图而非代码缺陷。
    """
    if mode == "append" and (text or "").strip():
        return f"{text}\n\n{att_text}"
    return att_text


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _int(v, default: int) -> int:
    """宽松整型解析：None/非法输入回退默认值。whole_site 上限钳制共用。"""
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def resolve_fetch_limit(source: dict, override: int | None = None) -> int:
    """list_page/sitemap 单轮抓取详情条数（& 整站产出闸）的最终值。

    优先级：运行时显式 override > 源级配置 `source.fetch_limit`（前端表单逐源可设）>
    全局默认 `settings.crawl_fetch_limit_default`；再钳到配置上限
    `settings.crawl_fetch_limit_ceiling`（默认 2000）。None/非法输入回退默认。
    """
    ceiling = max(1, int(settings.crawl_fetch_limit_ceiling or 0) or 2000)
    default = max(1, int(settings.crawl_fetch_limit_default or 0) or 2000)
    raw = override if override is not None else source.get("fetch_limit")
    try:
        value = int(raw) if raw is not None else default
    except (TypeError, ValueError):
        value = default
    if value <= 0:  # 0/空 = 未设 → 回全局默认（沿用旧 `fetch_limit or 默认` 语义）
        value = default
    return max(1, min(ceiling, value))


def resolve_list_pages(parse_cfg) -> int:
    """list_page 单轮最多抓取的列表页数（含种子页，整轮预算）的最终值。

    优先级：源级 `parse.max_pages`（前端「最大抓取列表页」逐源可设）> 全局默认
    `settings.crawl_list_pages_default`（默认 50）；再钳到配置上限
    `settings.crawl_list_pages_ceiling`（默认 200）。0/空/非法回退默认。
    `{n}` 编号展开与「下一页」CSS 跟随共用该预算（source_store._list_pages_value 同源口径）。
    """
    ceiling = max(1, int(settings.crawl_list_pages_ceiling or 0) or 200)
    default = max(1, int(settings.crawl_list_pages_default or 0) or 50)
    raw = (parse_cfg or {}).get("max_pages")
    try:
        value = int(raw) if raw is not None else default
    except (TypeError, ValueError):
        value = default
    if value <= 0:  # 0/空 = 未设 → 回全局默认
        value = default
    return max(1, min(ceiling, value))


# 页码占位：`{n}` / `{n-1}` / `{n+1}`（花括号内 n 后可带带符号整数偏移）。
# 只看占位形态，不做任何站别/扩展名嗅探。
_PAGE_PH_RE = re.compile(r"\{n([+-]\d+)?\}")


def _has_page_placeholder(s: str) -> bool:
    """模板是否含页码占位 `{n}`/`{n±K}` —— **判据唯一来源**。

    引擎里「编号翻页 vs「下一页」CSS 选择器」的分流全部走这里（原先散在四处
    各自写 `"{n}" in pag`）。`{n-1}` 的 `"{n}" in pag` 是 False，漏改一处就会被
    当成 CSS 选择器静默匹配 0 个链接，所以判据必须收敛。
    """
    return bool(_PAGE_PH_RE.search(s or ""))


def _render_page(template: str, n: int) -> str:
    """把 `{n}`/`{n±K}` 按偏移求值。结果 < 1 时返回 ""（调用方跳过该页）。

    设计上 n 的语义不变：种子 = 第 1 页，生成页从 n=2 起；`{n-1}` 是站点侧的
    编号修正（如河南「第 N 页 = index_{N-1}.html」），不是改页码语义。
    """
    bad = False

    def _sub(m: re.Match) -> str:
        nonlocal bad
        v = n + int(m.group(1) or 0)
        if v < 1:  # 求值出 <=0 的页码（如 n=2 的 `{n-5}`）→ 该页不存在，作废
            bad = True
        return str(v)

    rendered = _PAGE_PH_RE.sub(_sub, template or "")
    return "" if bad else rendered


def _render_body_page(template: str, n: int) -> str:
    """请求体模板的页码求值：与 `_render_page` 同口径，**但允许求值出 0**（v0.67）。

    差别只在那条 `< 1` 护栏，而它是必须差的：
    - **URL 模板**里护栏必要 —— `index_{n-5}.html` 在 n<5 时是个**不存在的路径**，必须作废；
    - **请求体**里 0 是**合法页码** —— 0-based 接口的标准写法就是 `{"pageNo":{n-1}}`，第 1 页
      求值出 0。照搬 URL 那条护栏会把这类接口的**第 1 页直接作废**（`_render_page` 返回空串），
      且是静默的：整列一条都抓不到，日志里只有一句「无新链接」。
    负数仍作废（`{n-5}` 在 n=1 时得 -4，不是页码）。
    """
    bad = False

    def _sub(m: re.Match) -> str:
        nonlocal bad
        v = n + int(m.group(1) or 0)
        if v < 0:
            bad = True
        return str(v)

    rendered = _PAGE_PH_RE.sub(_sub, template or "")
    return "" if bad else rendered


def resolve_post_request(eff) -> tuple[str, str] | None:
    """解析配置 → POST 直连请求形态 `("POST", 请求体模板)`；未声明 → None（v0.67）。

    **唯一判据来源**：引擎列表分支、合规探针、试抓诊断都读它，避免三处各写一份 `== "POST"`
    然后漂移（本仓「漏一处静默失效」是反复栽的坑，见 legacy_tls / Jpage 那几条）。

    **两个键必须同时声明**才算数：只给 `request_body` 不给 method → 引擎照旧发 GET、body 被
    丢弃（用户以为配好了）；只给 method 不给 body → 发一个空 body 的 POST，接口多半 400。
    两种半声明都判「未声明」，走既有 GET 路径 —— 与 `_normalize_site_parse` 的「声明式」语义
    一致：不声明 = 不改变现状，而不是「用默认值去覆盖」。
    """
    eff = eff or {}
    method = str(eff.get("request_method") or "").strip().upper()
    body = eff.get("request_body")
    if method != "POST" or not isinstance(body, str) or not body.strip():
        return None
    return "POST", body


def _is_paramjson_pagination(pagination: str) -> bool:
    """{n} 翻页是否为「paramJson 片段」形态：用户填 JSON 片段（而非整段 URL 模板或 URL 后缀），
    引擎据此**原位改写**种子 query 里的 `paramJson` 参数翻页（Jpaas 类 CMS unit 接口的翻页形态）。

    片段以 `{` 或 `paramJson` 键开头（如 `{"pageNo":{n},"pageSize":15}` 或
    `"paramJson":{"pageNo":{n},"pageSize":15}`）；URL 模板以 http 开头、后缀以 ?/& 等开头，不冲突。
    """
    s = (pagination or "").strip()
    return s.startswith(("{", "paramJson", '"paramJson"'))


def _paramjson_page_url(seed: str, template: str, n: int) -> str:
    """把种子（page1）URL query 里的 `paramJson` 参数改写为第 n 页，返回完整 URL。

    - `template` = `{"pageNo":{n},"pageSize":15}`：paramJson 整值即该 JSON（参数名缺省 paramJson）；
    - 也可显式写参数名：`"paramJson":{"pageNo":{n},"pageSize":15}`。
    新 paramJson = 原 paramJson(JSON 字典) ∪ 模板键（模板键覆盖，如 pageNo）；其余 query 参数原样保留；
    种子无 paramJson → 以模板为值新增。模板非法 / 替换后非 JSON 对象 → None（该页作废跳过，不误抓）。

    占位一律走 `_render_page`：`{n}` 两边等价，`{n-1}` 这类偏移若仍按老写法（`"{n}" in frag` 为假）
    会落到下面的裸 `n` 正则上、既不匹配又过不了 `json.loads` → 静默零页。
    """
    try:
        frag = (template or "").strip()
        if _has_page_placeholder(frag):
            frag = _render_page(frag, n)
            if not frag:
                return None
        else:
            # 容忍「裸 n」占位（用户常把 pageNo:n 写成不带花括号）：仅替换 JSON 值位上的独立 n 记号
            frag = re.sub(r"(?<=[:,])\s*n\s*(?=[,}])", str(n), frag)
        s = frag.strip()
        if s.startswith("{"):
            name, body = "paramJson", s  # 纯 JSON 片段 → 参数名缺省 paramJson
        else:
            name, _, body = s.partition(":")
            name = name.strip().strip('"').strip()
        patch = json.loads(body)
        if not isinstance(patch, dict):
            return None
    except (json.JSONDecodeError, ValueError, AttributeError):
        return None
    parts = urllib.parse.urlsplit(seed)
    merged: dict | None = None
    kept: list[tuple[str, str]] = []
    for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True):
        if k == name:
            try:
                prev = json.loads(urllib.parse.unquote(v))
                merged = dict(prev) if isinstance(prev, dict) else {}
            except Exception:
                merged = {}
        else:
            kept.append((k, v))
    base = merged if merged is not None else {}
    base.update(patch)
    kept.append((name, json.dumps(base, ensure_ascii=False)))
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(kept)))


def _expand_page_url(seed: str, template: str, n: int) -> str | None:
    """分页模板 → 第 n 页 URL。**唯一实现**（有规则分支的 lazy 链 / 无规则分支的 eager 生成共用）。

    返回 None = 该页作废（页码求值 < 1、paramJson 非法），调用方跳过、不误抓。

    分派顺序（前两条与旧行为逐字等价）：

    1. paramJson 片段（`_is_paramjson_pagination`）→ `_paramjson_page_url`（原位改写种子 query）。
       它排在最前：`{"pageNo":n}` 这种**裸 n** 写法不含 `{n}` 占位，放到占位判据后面会被误杀；
    2. 模板以 `http://`/`https://` 开头 → 整条替换；
    3. 模板以 `?`/`&` 开头 → **追加**到种子 URL 末尾；
    4. 种子 path 为空或以 `/` 结尾（目录种子）→ **追加**；
    5. 模板以 `/` 开头 → **根相对**：`{scheme}://{netloc}{模板}`；
    6. 其余 → **替换种子的最后一段路径**（如种子 `/a/index.html` + `index_{n-1}.html`
       → `/a/index_1.html`）；替换时**丢弃种子的 query/fragment**（模板即完整新路径）。

    第 3~6 条只对「含页码占位」的模板生效（`_has_page_placeholder`）—— 否则 `#next` 这类
    CSS id 选择器会被误当相对模板，`#` 也因此**不进第 3 条的追加前缀**。
    第 6 条刻意不用 `urljoin`：urljoin 会把 `&page={n}` 这种 query 片段按路径规则吃掉，
    静默弄坏存量配置。
    """
    if _is_paramjson_pagination(template):
        return _paramjson_page_url(seed, template, n)
    if not _has_page_placeholder(template):
        return None
    rendered = _render_page(template, n)
    if not rendered:
        return None
    if template.startswith(("http://", "https://")):
        return rendered
    if template.startswith(("?", "&")):
        return seed + rendered
    parts = urllib.parse.urlsplit(seed)
    path = parts.path or ""
    if not path or path.endswith("/"):
        return seed + rendered
    if rendered.startswith("/"):
        return urllib.parse.urlunsplit((parts.scheme, parts.netloc, rendered, "", ""))
    dirname = path.rsplit("/", 1)[0]  # 种子目录：| /a/index.html | /a | ；| index.html | "" |
    return urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, f"{dirname}/{rendered}", "", "")
    )


# 自定义字段禁用名：与引擎核心键 / 落库列 / 幂等键撞名（source_store._FIELD_RESERVED_NAMES 同集，
# 此处双保险防裸 dict 源配置直灌）。字段以独立列落库，撞名会覆盖 url/content/title 等语义列。
# "附件文件" = export.ATTACH_COL（引擎侧不导入 export，只随本文件既有惯例重复字面量），
# 由 `_build_rows` 从 `_attach` 提升而来 —— 撞名会让用户字段把附件列静默覆盖掉。
_FIELDS_RESERVED = frozenset({
    "ref", "content", "url", "title", "source_ref", "task_id", "id", "index",
    "_title", "_url", "_crawled_at", "created_at", "附件文件",
})


def _fields_from(body: str, parse_cfg) -> dict:
    """按解析配置的自定义字段表逐条取值 → {字段名: 值}。全程防御，取值异常置空。

    兼容归一化（[{name, selector}]）与前端裸 dict 直灌（preview 走 run_crawl 前未归一）。
    """
    if not body:
        return {}
    fields = parse_cfg.get("fields") if isinstance(parse_cfg, dict) else None
    if not isinstance(fields, list):
        return {}
    out: dict = {}
    for f in fields:
        if not isinstance(f, dict):
            continue
        name = str(f.get("name") or "").strip()[:40]
        sel = str(f.get("selector") or "").strip()[:300]
        if not name or not sel or name in out or name in _FIELDS_RESERVED:
            continue
        try:
            out[name] = extract_field(body, sel)
        except Exception:
            out[name] = ""
    return {k: v for k, v in out.items() if v}  # 命中非空才带上


def _rules_of(source) -> list[dict]:
    """采集源 `parse_rules` 的运行时清单：只收合法条目（**domains 或 urls** 非空列表 + parse dict）。

    两种规则都要收 —— **域名规则** `{domains, parse}`（站点解析默认快照）与 **URL 规则**
    `{urls, parse}`（入口链接级独立解析，v0.58）。只认域名规则会让 URL 规则被静默滤掉 →
    `list_page and rules` 分支根本不进 → per-link 分流整条失效（湖北修复点即在此）。
    空=无规则：无 parse_rules / 非法结构 → []，引擎各分支据此回退「无规则」既有路径（逐字节不变）。
    规则由装配/多站源在创建时按各站 parse_default 与站内 urls[].parse_override 快照生成
    （source_store._normalize_parse_rules），引擎**不反向查库**——运行确定性 + 试抓/预览自包含。
    """
    rules = source.get("parse_rules")
    if not isinstance(rules, list):
        return []
    out: list[dict] = []
    for r in rules:
        # v0.88：只带 `fetch`（渲染覆盖）的规则**必须**收 —— 否则「只改渲染、不改解析」的
        # 入口链接规则会被静默滤掉，界面存了、引擎看不到，正是设计稿点名的漏改形状。
        if not (isinstance(r, dict)
                and (isinstance(r.get("parse"), dict) or isinstance(r.get("fetch"), dict))):
            continue
        if _nonempty_list(r.get("domains")) or _nonempty_list(r.get("urls")):
            out.append(r)
    return out


def _nonempty_list(v) -> bool:
    return isinstance(v, list) and any(str(x or "").strip() for x in v)


def _match_url_rule(url: str, rules: list[dict]) -> dict | None:
    """**URL 规则**（`{urls, parse}`）精确命中：trim 后与 urls[] 逐项相等（口径同 access._url_override_rules）。

    入口链接级独立解析（站点 urls[].parse_override）走这条 —— 不依赖 host，故同域名的多条栏目种子
    各按各的模板解析（湖北 `gat.hubei.gov.cn` 事故的修复点：JSON 栏目与 HTML 栏目同域名）。
    """
    u = (url or "").strip()
    if not u:
        return None
    for rule in rules:
        urls = rule.get("urls")
        if not isinstance(urls, list):
            continue
        for ru in urls:
            if (ru or "").strip() == u:
                return rule
    return None


def _match_domain_rule(url: str, rules: list[dict]) -> dict | None:
    """**域名规则**（`{domains, parse}`）命中：`host_in_allowed(extract_host(url), domains)`。

    规则 domains 在落库时已 bare_domain 归一去重；URL 取不到 host → None。
    """
    host = extract_host(url)
    if not host:
        return None
    for rule in rules:
        if host_in_allowed(host, rule.get("domains") or []):
            return rule
    return None


def _match_rule_for(url: str, rules: list[dict]) -> dict | None:
    """URL 命中的那条解析规则（**最具体者**）—— `_resolve_parse_for` 的**选择步骤**单拎出来。

    - rules 空 / 无规则命中 → None（调用方一律落回 base_parse）；
    - 命中 → 该条规则 dict。**URL 规则优先于域名规则**（入口链接级 > 站点级），
      与 `_resolve_parse_for` 的合并次序严格一致。

    单拎的理由：试抓预览要把「实际生效值来自哪一层」回传给面板（_note_parse_used），而合并后的
    eff 已经看不出命中与否。调用方一般是 `_match_rule_for` + `_resolve_parse_for` 各调一次 ——
    rules 只有个位数、对比一次网络抓取可忽略，换的是合并逻辑单点不重复。
    """
    if not rules:
        return None
    return _match_url_rule(url, rules) or _match_domain_rule(url, rules)


def _resolve_parse_for(url: str, base_parse: dict, rules: list[dict]) -> dict:
    """按 URL 归属选规则 → 有效解析配置：`base ∪ 域名规则 ∪ URL 规则`（后者覆盖前者）。

    优先级与归属源一致：**入口链接级 > 站点级 > 源级**。
    - 无规则（rules 空）→ 恒返回 base_parse（快路径，逐 URL 零开销，既有源行为不变）；
    - 仅域名规则命中 → base ∪ 域名规则（= v0.49 装配源行为逐字节不变）；
    - URL 规则命中 → 在域名规则之上再叠（同域名多栏目各按各的模板）。

    返回新 dict，不改 base/rule 入参（无命中时返回 base 本身，调用方可据 `is` 判快路径）。
    """
    dom = _match_domain_rule(url, rules) if rules else None
    u = _match_url_rule(url, rules) if rules else None
    if dom is None and u is None:
        return base_parse
    merged = dict(base_parse)
    if dom is not None:
        merged.update(dom.get("parse") or {})  # 站点解析默认覆盖源级同键
    if u is not None:
        merged.update(u.get("parse") or {})  # 入口链接独立解析恒最优先
    return merged


def _has_fetch_override(rules: list[dict]) -> bool:
    """源里有没有任何一条 URL 规则声明了渲染覆盖（`fetch` 非空）。

    判据只用来决定「要不要进逐 URL 渲染路径」：为假时引擎**一个字节都不变**（连 `render_of`
    都不传，`_get` 继续走原来的单参调用）—— 存量源零风险，这是本批的保守边界。
    """
    return any(isinstance(r, dict) and isinstance(r.get("fetch"), dict) and r["fetch"]
               for r in (rules or []))


def _resolve_fetch_for(url: str, fetch_cfg: dict, rules: list[dict]) -> tuple[str, str]:
    """按 URL 归属解析**渲染**：返回 `(render, render_scope)`，URL 规则恒优先。

    与 `_resolve_parse_for` 同形，但只认 `render` / `render_scope` 两个键 —— 其余传输键
    （rate_per_min / timeout / retry / proxy / legacy_tls）是站点风控，入口链接声明了也**不收**
    （写入侧 `data_source_store._normalize_url_fetch` 已拦，这里再兜一层：规则可能来自旧的装配快照）。

    - 未命中 URL 规则 / 规则没带 `fetch` → 逐字节沿用 `fetch_cfg`（含缺键默认）；
    - `render` 的**空串是显式关闭**（覆盖站点档的 `"playwright"`），不是"未声明" ——
      `"render" in f` 判的是键在不在，`or` 会把空串吞成站点值，这正是要防的静默回退。
    """
    base_render = str((fetch_cfg or {}).get("render") or "").strip()
    base_scope = str((fetch_cfg or {}).get("render_scope") or "all").strip().lower()
    rule = _match_url_rule(url, rules) if rules else None
    f = rule.get("fetch") if isinstance(rule, dict) else None
    if not isinstance(f, dict) or not f:
        return base_render, base_scope
    render = str(f.get("render") or "").strip() if "render" in f else base_render
    scope = (str(f.get("render_scope") or "all").strip().lower()
             if "render_scope" in f else base_scope)
    return render, scope


_PARSE_USED_MAX = 20  # 试抓预览诊断 stats["parse_used"] 上限；预览本就是小样本，纯防超大源膨胀


def _rule_source_label(rule: dict | None) -> str:
    """规则出处标签（试抓面板用）：URL 规则 → `link:<url>`；域名规则 → `site:<域>·<域>`；无规则 → `source`。

    URL 规则（入口链接独立解析）优先于域名规则（见 _match_rule_for），故命中 URL 规则时标签只报该链接，
    面板据此显示「入口链接独立解析」而非泛泛的「站点规则」。
    """
    if not rule:
        return "source"
    urls = rule.get("urls")
    if isinstance(urls, list) and urls:
        return "link:" + str(urls[0])
    doms = [str(d) for d in (rule.get("domains") or [])]
    return ("site:" + "·".join(doms)) if doms else "source"


def _note_parse_used(stats, url: str, stage: str, base: dict, eff: dict, rule: dict | None,
                     prov: dict | None = None) -> None:
    """试抓预览诊断：记账「该 URL 实际生效的解析」+ 出处，供面板与用户草稿并排对照。

    只记四条选择器（正文/标题/条目/附件）—— 面板正是拿它们跟草稿比「为什么抽不出正文」；分页/数据路径/
    URL 字段不影响该判断，不记以免噪声。`source` 是 `site:<域>·<域>` 或 `source`（落回源级）。

    `overridden` 只列**值真的不同**的键：站点规则声明了但与源级同值 → 不算「被盖掉」，不制造惊吓。

    `prov`（v0.54，归属源专用）= access.effective_source 记的 `_parse_from` 出处痕迹：归属源的台账值
    是被**静默并进 base parse** 的（引擎看到的 rules 恒空）——不传它，面板会把站点来的值标成「源级配置」。
    形如 `{"site": "<站名>", "keys": {"content_selector": "site"|"override"}}`；`keys` 为空则不落该字段
    （无归属装配源没有它，出处由上面的 `source` 表达）。

    **调用方须自行 `if preview` 把关**：正式 run 的 stats 会被 runner 拿去落 `quality_flags`
    （见 runner._finalize_quality），诊断字段不能混进落库口径。
    """
    if not isinstance(stats, dict):
        return
    used = stats.get("parse_used")
    if not isinstance(used, list):
        used = []
        stats["parse_used"] = used
    if len(used) >= _PARSE_USED_MAX:
        return
    rp = (rule or {}).get("parse") or {}
    overridden: list[str] = []
    if rule is not None:
        for k in ("content_selector", "title_selector", "selector", "attachment_selector"):
            # 规则确实带了这个键、且与源级取值不同才算「盖掉」（规则未声明该键时根本不参与覆盖）
            if k in rp and str(base.get(k) or "").strip() != str(rp.get(k) or "").strip():
                overridden.append(k)
        if rp.get("html_under_json") is True and base.get("html_under_json") is not True:
            overridden.append("html_under_json")
    row = {
        "url": url,
        "stage": stage,
        "source": _rule_source_label(rule),
        "content_selector": str(eff.get("content_selector") or "").strip(),
        "title_selector": str(eff.get("title_selector") or "").strip(),
        "selector": str(eff.get("selector") or "").strip(),
        # 附件选择器（v0.63）：与正文同列展示 —— 面板正是拿它跟草稿比「为什么这次没走附件」
        "attachment_selector": str(eff.get("attachment_selector") or "").strip(),
        "overridden": overridden,
    }
    # 出处（v0.54 归属源 / v0.58 入口链接规则）：`_parse_from` 记的站点默认逐键 + 规则的 origin
    # （URL 规则恒为 entry-link override）叠加 —— 面板 parseUsedLabel 期望 {site, keys:{键:"site"|"override"}}。
    ledger_keys: dict[str, str] = {}
    ledger_site = ""
    if isinstance(prov, dict):
        if isinstance(prov.get("keys"), dict):
            ledger_keys.update(prov["keys"])
        ledger_site = str(prov.get("site") or "")
    origin = (rule or {}).get("origin")
    if isinstance(origin, dict) and origin:
        ledger_site = str(origin.get("site") or "") or ledger_site
        kind = str(origin.get("kind") or "site")
        for k in rp:
            ledger_keys[k] = kind
    if ledger_keys:
        row["ledger"] = {"site": ledger_site, "keys": ledger_keys}
    used.append(row)


# JS 渲染取帧稳定化（v0.37）：fetch.render_wait 硬顶 30s；fetch_cfg 缺失该键时兜底全局默认
# settings.crawl_render_wait_default（≈15s，2026-09-03 v0.37.2 由 5s 上调：坏网络/慢接口页首屏
# XHR 落地常在 5~15s，5s 提前截帧拿不到数据）。显式 0 = 关闭稳定化（保持 domcontentloaded 即取）。
_RENDER_WAIT_MAX_SECONDS = 30.0


def _render_wait_of(fetch_cfg: dict) -> float:
    """解析渲染等待秒数（宽松 float，越界/垃圾回退默认）——不能用 `x or N`（0 会被吞成默认）。

    默认值在调用时读 settings（非 import 缓存），便于测试 monkeypatch 与热配置。
    """
    fallback = float(getattr(settings, "crawl_render_wait_default", 15.0) or 15.0)
    raw = (fetch_cfg or {}).get("render_wait")
    if raw in (None, ""):
        return fallback
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return fallback
    return min(_RENDER_WAIT_MAX_SECONDS, max(0.0, v))


def _url_hash(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]


def _default_raw_root(tenant_id: str) -> Path:
    """默认原始 HTML 根目录：data/{tenant}/crawl_raw。"""
    return Path(settings.project_root) / "data" / tenant_id / "crawl_raw"


async def cleanup_expired_raw(raw_dir: Path, retention_days: int = 7) -> int:
    """删除早于 retention 天的日期子目录（raw_dir 应为某 source 的目录）。返回清理数。"""
    if not raw_dir.exists():
        return 0
    cutoff = time.time() - max(1, int(retention_days)) * 86400
    removed = 0
    for day in raw_dir.iterdir():
        if not day.is_dir():
            continue
        try:
            if day.stat().st_mtime < cutoff:
                shutil.rmtree(day, ignore_errors=True)
                removed += 1
        except Exception:
            continue
    return removed


def _default_attach_root(tenant_id: str) -> Path:
    """默认附件原件根目录：data/{tenant}/crawl_attach（读侧 artifacts.attach_root 同址）。"""
    return Path(settings.project_root) / "data" / tenant_id / "crawl_attach"


def _safe_filename(name: str) -> str:
    """落盘文件名里的一段：只留 `\\w`（Unicode 字母数字，含中文），其余换 `_`；空 → "file"。

    与 export._safe_part 同口径（不为此从 export 引模块）；附件原名常含空格/书名号/百分号转义，
    直接当文件名既会撞路径分隔符也不好用。注意 `.` 也在被替换之列 → 本函数**从不返回带点的串**。
    """
    return re.sub(r"[^\w]+", "_", str(name or "")).strip("_") or "file"


# 单个路径分量的字节上限是 255（APFS / ext4 同），中文一字 3 字节 → 长标题不截断就会
# `open()` 抛 OSError。取 170 给 `{16 位哈希}_{名字}.{后缀}` 的其余部分留足余量。
_MAX_STEM_BYTES = 170


def _clip_bytes(s: str, limit: int) -> str:
    """按 **UTF-8 字节**截断（文件名上限是字节不是字符）；截完为空 → "file"。"""
    b = s.encode("utf-8")
    if len(b) <= limit:
        return s
    return b[:limit].decode("utf-8", "ignore").strip("_") or "file"


def _attachment_stem(url: str, name_hint: str, ext: str) -> str:
    """原件落盘名的「名字段」：优先 `name_hint`（该行标题），空/不可用则回落 URL 末段文件名。

    `name_hint` = 页面标题（v0.71）—— 政务站的文件名常是 `P0202….pdf` 这种零信息量编号，而标题
    写的是「关于印发XX管理办法的通知」，用它命名才认得出来。

    三条规整缺一不可（任一漏掉都会让落盘**静默失败**，见 `_save_attachment` 的 except）：
    - **先剥同名后缀**：标题本身常就带后缀（列表锚文本「关于印发甲的通知.pdf」），且必须在下
      一行 `_safe_filename` **之前**剥 —— 它把 `.` 一并换成 `_`，剥晚了就认不出后缀了；
    - `_safe_filename`：标题含空格/书名号/斜杠/换行，斜杠会被**当成路径分隔符**；
    - **按字节截断**（`_clip_bytes`）。
    """
    hint = (name_hint or "").strip()
    if hint and ext and hint.lower().endswith("." + ext.lower()):
        # 只剥与**真实格式相同**的尾巴：标题里「2024.1号」这类点号很常见，见点就切会拦腰砍断标题。
        hint = hint[: -len(ext) - 1]
    stem = _safe_filename(hint) if hint.strip() else ""
    if not stem or stem == "file":
        seg = url.split("?", 1)[0].split("#", 1)[0].rstrip("/").rsplit("/", 1)[-1]
        stem_raw = seg.rpartition(".")[0] if "." in seg else seg
        stem = _safe_filename(urllib.parse.unquote(stem_raw))
    return _clip_bytes(stem, _MAX_STEM_BYTES)


async def cleanup_expired_attach(attach_dir: Path, retention_days: int = 0) -> int:
    """删除早于 retention 天的日期子目录（attach_dir 应为某 source 的目录）。返回清理数。

    **0/负 = 关闭清理**（合法值，与 cleanup_expired_export 同口径，调用方不得用 `or 7` 吞掉 0）。
    """
    if not retention_days or retention_days <= 0:
        return 0
    if not attach_dir.exists():
        return 0
    cutoff = time.time() - max(1, int(retention_days)) * 86400
    removed = 0
    for day in attach_dir.iterdir():
        if not day.is_dir():
            continue
        try:
            if day.stat().st_mtime < cutoff:
                shutil.rmtree(day, ignore_errors=True)
                removed += 1
        except Exception:
            continue
    return removed


class _RateLimit:
    """每源全局限速：两次 fetch 间隔 ≥ 60/rate_per_min 秒。rate<=0 时不限速。"""

    def __init__(self, per_min: float):
        self._interval = (60.0 / per_min) if per_min and per_min > 0 else 0.0
        self._last: float | None = None
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        if not self._interval:
            return
        async with self._lock:
            now = time.monotonic()
            if self._last is None:
                self._last = now
                return
            gap = self._interval - (now - self._last)
            if gap > 0:
                await asyncio.sleep(gap)
                now = time.monotonic()
            self._last = now


async def run_crawl(
    source: dict,
    *,
    fetcher=None,
    emit_log=None,
    tenant_id: str,
    raw_root: Path | str | None = None,
    attach_root: Path | str | None = None,
    fetch_limit: int | None = None,
    rate_per_min: float | None = None,
    stats: dict | None = None,
    preview: bool = False,
    cancel_event: asyncio.Event | None = None,
    fetch_budget: int | None = None,
    seen_baseline: set[str] | None = None,
    seen_out: list[str] | None = None,
    on_progress: Callable[[dict], Awaitable[None]] | None = None,
    progress_interval: float = 0.5,
) -> list[dict]:
    """执行一次采集，返回 `[{ref, content, _crawled_at, _url, _title}, ...]`。

    - `tenant_id`：**必填**（无默认），决定原始 HTML 落盘目录与指标标签；调用方必须显式传入。
    - `fetcher`：注入抓取器（`fetch(url) -> (status, body)`），测试用桩；默认 httpx。
    - `raw_root`：原始 HTML 根目录；默认 `data/{tenant}/crawl_raw`（测试注入临时目录）。
    - `attach_root`：附件**原件**根目录；默认 `data/{tenant}/crawl_attach`（测试注入临时目录）。
      与 `raw_root` 同形但寿命口径不同：原件跨 run/跨源共享，**只吃 TTL、不随删任务级联**。
    - `fetch_limit`：本轮详情/产出条数上限；缺省 → 源级 `source.fetch_limit` → 全局默认
      `settings.crawl_fetch_limit_default`（resolve_fetch_limit，均钳到配置上限）。`rate_per_min`：
      覆盖源的限速（测试设 0 免等）。
    - `stats`：可选 dict，就地填充命中统计 `{list_total, list_hit, detail_total, content_hit}`，
      供漂移检测（drift.record_run）消费；不传则跳过统计。
    - `preview`：试抓预览 —— 跳过「已批准且启用」门槛、不写原始 HTML，其余抓取/解析逻辑完全一致。
    - `cancel_event`：可选终止信号（手动终止任务）。置位后 run_crawl 在抓取边界抛出
      `CrawlCancelled`，runner 捕获后按 status=cancelled 回写。
    - `seen_baseline` / `seen_out`：持续增量（v0.34）——`source.incremental` 开且类型为
      list_page/sitemap 时，`seen_baseline` 为源级「已见 URL」整集（由 runner 从 crawl_seen
      装载），本轮只对新 detail 发详情请求；**抓取与提取都成功**的新 URL 才 append 进
      `seen_out`（runner 收尾持久化）—— 正文选择器 0 命中（产出 0 条）的页不入基线，下轮重抓
      （2026-09-10；否则选择器写坏会让这批 URL 被永久跳过且永不自愈）。两参缺省时行为与旧版
      完全一致；试抓（preview）不套基线。
    - `on_progress`：可选**进度回传**钩子，每成功抓到一页节流（`progress_interval` 秒）调一次，
      供任务页/驾驶舱/智能调度展示实时进度；缺省 None 零开销。
      回传内抛异常会被吞掉（进度显示是尽力而为，绝不中断采集主流程）。载荷四个键：

      | 键 | 口径 |
      |---|---|
      | `fetched` | 抓到**页数**（含列表页与详情页，任何 HTTP 状态都算一页） |
      | `produced` | 产出条数（`items` 的长度，单调增） |
      | `detail_total` | 详情阶段的**分母** = `len(detail_urls)`；**0 = 还没有分母** |
      | `detail_started` | 详情阶段**已投递发起**的页数（见 `_detail_prog` 的口径注释） |

      ⚠️ 前两个是**累加值**、给不出百分比：`fetched` 混着列表页、`produced` 是产出不是进度。
      `detail_*` 这一对是 2026-09-28 为「等待采集完成」那条百分比进度条加的 —— 它才带分母。
    """
    emit_log = emit_log or _default_emit_log
    if stats is not None:
        for _k in ("list_total", "list_hit", "detail_total", "content_hit"):
            stats.setdefault(_k, 0)
        stats.setdefault("failed_urls", [])  # [{url, reason, extract?}] 失败 URL 样本（≤20 条，抓取/提取两类各≤10）
        stats.setdefault("seen_skipped", 0)  # 增量：基线已见、本轮跳过（未抓）
        stats.setdefault("seen_new", 0)      # 增量：本轮新抓并记入基线的 detail

    def _record_fail(url: str, reason: str, extract: bool = False) -> None:
        """失败 URL 样本收集 `[{url, reason}]`。

        `extract=True` = **提取层面**失败（页面抓到了、选择器 0 命中），与抓取层面（连接错误 /
        HTTP 错误 / 黑名单跳过）同列展示但**分槽计数**：两类各留 10 个名额。不这样分，
        「正文未提取到」这种同因高频会在前 20 页内一次占满整列，把 HTTP 失败样本整批挤掉 ——
        而两者排查方向完全不同（改选择器 vs 查站点可用性），样本里缺哪一类都误导。
        """
        if stats is None:
            return
        arr = stats["failed_urls"]
        if len(arr) >= 20:
            return
        if sum(1 for x in arr if bool(x.get("extract")) == extract) >= 10:
            return
        item = {"url": url, "reason": reason}
        if extract:
            item["extract"] = True
        arr.append(item)

    status = source.get("status")
    if not preview and (status != "approved" or not source.get("enabled")):
        raise ValueError(f"采集源未启用或未批准（status={status}, enabled={source.get('enabled')}）")

    source_id = source.get("id") or "cs_unknown"

    fetch_cfg = source.get("fetch") or {}
    ua = (source.get("user_agent") or _UA_DEFAULT).strip()
    timeout = float(fetch_cfg.get("timeout", 15) or 15)
    retry = int(fetch_cfg.get("retry", 2) or 2)
    proxy = (fetch_cfg.get("proxy") or "").strip()
    # rate_per_min=0 是合法配置（不限速，_RateLimit interval=0）——不能用 `x or 30`（0 会被吞成 30）。
    # 兜底默认走 config 键 crawl_rate_per_min_default（rate_default()，默认 120，所有默认档同源）。
    _rpm = fetch_cfg.get("rate_per_min")
    rate = rate_per_min if rate_per_min is not None else (float(_rpm) if _rpm is not None else rate_default())
    limit = resolve_fetch_limit(source, fetch_limit)
    allowed = [d for d in source.get("allowed_domains") or [] if d]
    blacklist = load_domain_blacklist()  # 全局域名黑名单：任何源、任何 URL 都不可越界
    # 每日抓取配额预算：None=不限；>0=当日剩余可抓页数（_get 每次扣减，跑满优雅停止）
    budget = fetch_budget if fetch_budget is None else max(0, int(fetch_budget))

    # 反爬自适应（P1 #6，默认关）：403/429 → 退避，连续超阈值 → 抛 AntiCrawlBlocked 交 runner 落暂停。
    # 固定退避时长（fetcher 只回 (status,body) 不带 headers，429 Retry-After 不消费，v1 可扩展点）。
    anticrawl = bool(settings.crawl_anticrawl_enabled)
    ac_threshold = max(1, int(settings.crawl_anticrawl_pause_threshold or 5))
    # backoff=0 是合法配置（立即重试）——不能用 `x or 60`（0 会被吞成 60，403 一次就睡 60s）
    _bck = settings.crawl_anticrawl_backoff_seconds
    ac_backoff = max(0.0, float(_bck)) if _bck is not None else 60.0
    consecutive_blocks = 0

    # P2-② 反爬（全部可配置、默认关闭）：代理池 / 静态 Cookie / 表单自动登录 / 可选 JS 渲染
    proxies = [p for p in (fetch_cfg.get("proxies") or []) if isinstance(p, str) and p.strip()]
    if not proxies and proxy:
        proxies = [proxy]
    cookies = fetch_cfg.get("cookies") if isinstance(fetch_cfg.get("cookies"), dict) else None
    login = fetch_cfg.get("login") if isinstance(fetch_cfg.get("login"), dict) else None
    render = (fetch_cfg.get("render") or "").strip()
    # 渲染范围（v0.60）：all（默认）= 列表页与详情页都渲染，行为与历史逐字节一致；
    # list_only = 只有列表/栏目页走浏览器，详情页回落静态 httpx。
    # 政务站常态是「列表由 JS 发 POST 取数渲染、详情页是静态文章页」——详情页跟着渲染纯属浪费，
    # 且 render 开着时整轮被强制串行（见下方 window_n），而详情页量级是列表页的百倍。
    # 缺省/非法值一律落 "all"：存量源零变化。
    render_scope = str(fetch_cfg.get("render_scope") or "all").strip().lower()
    detail_render = bool(render) and render_scope != "list_only"
    # 详情阶段的**逐次渲染覆盖**：只有"确实要关"才非 None。其余（含 all/缺键）一律 None = 不传 kwarg
    # → 默认路径与历史逐字节一致，注入的 `fetch(url)` 单参桩也不会被打挂。
    detail_render_override = False if (render and not detail_render) else None
    # 入口链接级渲染覆盖（v0.88）：早于 `rules` 赋值算一次，供 finally 的降级诊断与预览日志用
    # —— finally 可能在任何异常后执行，那时 `fetch_overridden`（1700+ 行才赋值）可能还不存在。
    _fetch_override_declared = _has_fetch_override(_rules_of(source))
    render_wait = _render_wait_of(fetch_cfg)  # JS 渲染截帧前等数据落地上限（秒，显式 0=关闭）
    headers = fetch_cfg.get("headers") if isinstance(fetch_cfg.get("headers"), dict) else None
    # 兼容老式 TLS 服务端（不支持 RFC 5746 重协商，如老 IIS）。默认关；归属源由站点档覆盖回本键。
    legacy_tls = bool(fetch_cfg.get("legacy_tls"))
    if login:
        emit_log("WARN", "登录态启用：登录凭据以明文存于采集源配置（meta 库），请知悉合规风险")
    if legacy_tls:
        emit_log("WARN", "已开启『兼容旧版 TLS 重协商』：为老式服务端放宽首次握手，证书与域名校验不变")
    if render and render_wait > 0:
        emit_log("INFO", f"浏览器渲染：真实浏览器执行页面 JS 后取帧（等数据稳定，networkidle 上限 {render_wait:g}s）")
    if preview:
        # 预览过程日志打底：任何模式都先给一行「本次怎么抓」，避免空日志无从排查
        mode_txt = "浏览器渲染（playwright）" if render else "静态抓取（httpx，不执行页面 JS）"
        if _fetch_override_declared:
            mode_txt += " · 入口链接级渲染覆盖逐 URL 生效"
        emit_log("INFO", f"试抓预览启动：type={source.get('type')} · {mode_txt}"
                         + (f" · 渲染等待≤{render_wait:g}s" if render and render_wait > 0 else "")
                         + f" · 上限 {limit} 条")

    own_fetcher = fetcher is None
    fetcher = fetcher or CrawlFetcher(user_agent=ua, timeout=timeout, retries=retry, proxy=proxy,
                                      proxies=proxies, cookies=cookies, login=login, render=render,
                                      render_wait=render_wait,
                                      headers=headers, blacklist=blacklist, legacy_tls=legacy_tls)
    checker = None
    if source.get("respect_robots", True):
        checker = RobotsChecker(fetcher=fetcher, user_agent=ua, timeout=timeout)
    raw_dir = Path(raw_root or _default_raw_root(tenant_id)) / source_id
    attach_dir = Path(attach_root or _default_attach_root(tenant_id)) / source_id
    # 本轮已落盘的附件：sha1[:16] → 定位符。同内容只写一次（跨轮/跨日的重复由「目标已存在则跳过」兜）。
    _attach_seen: dict[str, str] = {}
    rate_limiter = _RateLimit(rate)

    def _budget_exhausted() -> bool:
        return budget is not None and budget <= 0

    def _quota_stopped() -> bool:
        """配额跑满：置 quota_hit 标记并指示调用方停止本轮抓取（已抓部分照常产出）。"""
        if not _budget_exhausted():
            return False
        if stats is not None:
            stats["quota_hit"] = True
        return True

    def _tally_attempt(outcome: str) -> None:
        """URL 级 outcome 计数并入 stats.outcomes（ok/http_4xx/http_5xx/error，与 crawl_fetches
        标签同口径）。metrics.fetch 是进程内 Counter 重启清零；此计数随 quality_flags 落库后，
        前端从 occurrences 聚合即可得持久化真实成功率（采集源管理卡可 <100%，不再恒 100%）。"""
        if stats is None:
            return
        out = stats.setdefault("outcomes", {})
        out[outcome] = int(out.get(outcome, 0)) + 1

    def _tally_attachment(stats_obj: dict, key: str) -> None:
        """附件独立计数（downloaded / parsed / failed / skipped_scope）。

        附件请求是真实请求，照吃 budget 与限速，但**不进 `stats["fetched"]`** —— 那个数的语义是
        「抓了多少**页**」，试抓面板与任务进度 UI 都吃它（附件混进去，「32 页」会显示成「71 页」）。
        """
        att = stats_obj.setdefault("attachments", {})
        att[key] = int(att.get(key, 0)) + 1

    # 「POST 种子 + 站点开着渲染」的 WARN 去重（v0.67）。这条提示**必须**发（否则用户以为渲染
    # 生效了，实际被强制静态），但**每页一条就是刷屏**（POST 源一列几十页）→ 逐 URL 只发一次。
    _post_render_warned: set[str] = set()

    async def _get(url: str, *, render: bool | None = None, raw: bool = False,
                   request: tuple[str, str] | None = None,
                   as_page: bool = False) -> tuple[int, str | bytes]:
        """取页（速率/配额/取消/反爬的唯一前门）。`render` 透传给 fetcher：
        None=用实例配置；False=本次强制静态（「仅列表页渲染」时详情阶段走这条）。

        `request`（v0.67 直连 POST 列表接口）= `(method, body)` 或 None。**只有声明了 POST 的
        列表种子**才会非 None（旁挂表由列表阶段逐 URL 建，见各列表分支），其余阶段/其余 URL
        恒 None。None 时走**原样的单参调用**（见下），故默认路径逐字节不变。

        `raw=True` = 取**附件原始字节**（`fetcher.fetch_bytes`），用于详情页正文是 PDF 等文档的场景。
        附件请求**同样吃限速/配额/取消/预算**（它是真实请求），但有两处口径按需分开，都有硬理由：
        - **不碰 `consecutive_blocks`**：该累加器的语义是「**主页面**连续 403/429 → 站点在拦我们 →
          终止整轮」。附件常挂在另一个域的 CDN/OSS 上（CDN 冷链防护给 403 是常态），照加会让
          「配了附件功能后任务天天中断」而主站其实完全正常。
        - **不增 `stats["fetched"]`、不推进页码进度**：那是「抓了多少**页**」的口径，试抓面板与
          进度 UI 都吃它；附件混进去会让「32 页」显示成「71 页」，用户无从对账。改记
          `stats["attachments"]`。

        `as_page=True`（v0.69，**只在 `raw` 同时为真时有意义**）= 这次 raw 取的不是「页面里挂的
        附件」，而是**详情页本身**。上面两条豁免对它都不成立 —— 它就是主页面：CDN 那条理由不适用
        （同域），而页数/进度当然要算它一份。实现上把两条口径统一挂到 `page_like = not raw or
        as_page`，附件计数**照记**（它确实是一次附件下载，对账口径不变）。
        """
        await rate_limiter.wait()
        if cancel_event is not None and cancel_event.is_set():
            raise CrawlCancelled()
        if _quota_stopped():
            # 配额跑满：不再发起请求（防御：正常路径循环顶已 break），返回空体
            return 0, "" if not raw else b""
        nonlocal budget, consecutive_blocks
        try:
            if raw:
                # 附件路径：`fetch_bytes` 是**兄弟方法**（不改 fetch 签名 —— 注入桩普遍是
                # `fetch(url)`，加 kwarg 会把它们全打挂）。桩没有它就降级关闭附件功能。
                fetch_bytes = getattr(fetcher, "fetch_bytes", None)
                _max_mb = int(getattr(settings, "crawl_attachment_max_mb", 20) or 0)
                if fetch_bytes is None or _max_mb <= 0:
                    if fetch_bytes is None:
                        emit_log("WARN", f"抓取器不支持附件下载（无 fetch_bytes），跳过附件 {url}")
                    else:
                        emit_log("WARN", f"附件下载已禁用（crawl_attachment_max_mb=0），跳过 {url}")
                    return 0, b""
                # 变量名沿用 `body`：raw 分支返回的是 bytes（非 str），函数末尾统一 `return status, body`
                # —— 曾用 `raw_body` 分名，末尾那句就 UnboundLocalError，把附件页整页吞掉。
                status, body = await fetch_bytes(url, max_bytes=_max_mb * 1024 * 1024)
            # render=None（绝大多数阶段）走**原样的单参调用**：注入的抓取器桩与自定义 fetcher
            # 签名多为 `fetch(url)`，无条件带 kwarg 会把它们全打挂，也让默认路径不再逐字节等价。
            # 只有"本阶段显式关闭渲染"才多传这一个 kwarg。
            elif request is not None:
                # POST 直连（v0.67）：**只有声明 POST 的种子**走这里。render 一并显式让位 ——
                # renderer 只会 page.goto（GET），带着渲染去取一个只答 POST 的接口，必然抓回空壳。
                if bool(getattr(fetcher, "_render", "")) and url not in _post_render_warned:
                    _post_render_warned.add(url)
                    emit_log("WARN", f"该种子声明了 POST 直连，渲染对其无效（已强制静态）——{url}")
                status, body = await fetcher.fetch(url, render=False,
                                                    method=request[0], body=request[1])
            elif render is None:
                status, body = await fetcher.fetch(url)
            else:
                status, body = await fetcher.fetch(url, render=render)
        except BlacklistBlocked as e:
            # 重定向链命中黑名单：请求已发出（预检拦不到跳转后目标），按失败记录、不计重试/配额
            metrics.fetch(source_id, tenant_id, "error")
            _tally_attempt("error")
            emit_log("WARN", f"跳过：重定向链命中全局域名黑名单 {url}（→ {e.host}）")
            if stats is not None:
                stats["blocked"] = stats.get("blocked", 0) + 1
                _record_fail(url, f"全局域名黑名单:{e.host}")
            return 0, "" if not raw else b""
        except AttachmentTooLarge as e:
            # 附件超上限是**确定性事实**，不是网络错误：就地消化（形状同上面的黑名单兜底），
            # 绝不落进下面那个 `except Exception` —— 那里会 `raise` 出去，被 `_fetch_window`
            # 记成「抓取失败」进网络失败清单，把「文件太大」说成「网络问题」还诱导用户去查网络。
            metrics.fetch(source_id, tenant_id, "error")
            _tally_attempt("error")
            emit_log("WARN", f"附件超上限，跳过 {url}：{e}")
            if stats is not None:
                # **不在这里记 failed**：附件请求的成败一律由唯一的 raw 调用方
                # （`_attachment_text_for`）按返回值记一次 —— 两边都记就是同一件事数两次。
                _record_fail(url, f"附件超上限（{e}）")
            return 0, b""
        except Exception:
            metrics.fetch(source_id, tenant_id, "error")
            _tally_attempt("error")
            raise
        if budget is not None:
            # 预算扣减与 stats.fetched 同口径（B7）：仅成功返回响应的请求才耗预算——
            # 网络异常/黑名单拦截不扣，消除「失败请求扣预算却不计 fetched」的错位。
            # 附件**照扣**（它确实花了一次请求的额度），但下面不计进 fetched 页数。
            budget -= 1
        outcome = "ok" if status < 400 else ("http_4xx" if status < 500 else "http_5xx")
        metrics.fetch(source_id, tenant_id, outcome)
        _tally_attempt(outcome)
        # 口径分界（见 docstring）：`page_like` = 「这一份产出该算作一页」。纯附件（页面里挂的
        # 链接）不算页；文档详情页（raw + as_page）与所有文本请求都算。
        page_like = (not raw) or as_page
        if stats is not None:
            if raw and status < 400:
                # 附件计数（口径见 docstring）：只计**成功拿到响应体**的 —— 4xx/5xx 由调用方记 failed，
                # 两边不重不漏（不像 `fetched` 那样「任何 HTTP 状态都算一页」，附件这个数要能当对账数用）。
                # 文档详情页**照记**：它确实是一次附件下载，这一格是对账数，不因来源不同而少一笔。
                _tally_attachment(stats, "downloaded")
            if page_like:
                stats["fetched"] = stats.get("fetched", 0) + 1  # 抓取计数（含列表页与详情页）
        if page_like:
            await _report_progress()  # 实时进度：与 stats.fetched 同口径（任何 HTTP 状态都计一页）
        # 反爬自适应（默认关）：403/429 → 退避；连续超阈值 → 抛 AntiCrawlBlocked 终止本轮，
        # 由 runner 落暂停态 + 告警。未达阈值时正常返回（调用方按 HTTP 4xx 记失败继续）。
        # **附件请求（raw）豁免累加器**：理由见函数 docstring（CDN 的 403 不代表主站在拦我们）。
        # `as_page` 的文档详情页是同域的**主页面**，那条理由不成立 → 与文本请求同口径计入。
        if anticrawl and status in (403, 429):
            if raw and not as_page:
                # 只说话不记账（同上：附件成败由调用方记唯一一次），这里要点明的是**豁免**本身
                emit_log("WARN", f"附件被拒 {url}: {http_status_label(status)}（不计入反爬判定）")
            else:
                consecutive_blocks += 1
                if stats is not None:
                    stats["anticrawl_blocks"] = consecutive_blocks
                emit_log("WARN", f"疑似反爬拦截 {url}: {http_status_label(status)}（连续 {consecutive_blocks} 次）")
                await asyncio.sleep(ac_backoff)
                if consecutive_blocks >= ac_threshold:
                    emit_log("WARN", f"连续 {ac_threshold} 次 403/429，判定反爬拦截，终止本轮抓取")
                    raise AntiCrawlBlocked(f"连续 {ac_threshold} 次 403/429（{url}）")
        if preview:
            # 预览过程日志：每页一次请求结果（状态码 + 体积，渲染后另有标注）——动态页壳 vs 真实内容最直观的判据。
            # 方法名**读实际用的那个**（v0.67）：写死 "GET" 时 POST 直连种子会记成「GET …/irs/front/list →
            # HTTP 200」，用户照这句去浏览器手敲 GET 只会拿到「Request method 'GET' not supported」，
            # 与日志对着干 —— 排错时最有误导性的一类信号。
            emit_log("INFO", f"{(request[0] if request else 'GET')} {url} → {http_status_label(status)}"
                             f" · {len(body):,} 字节"
                             + ("（浏览器渲染后）" if render else ""))
        return status, body

    def _save_raw(url: str, body: str) -> None:
        # 试抓预览：仅内存回传首页原始 HTML（调试面板 iframe 渲染 + 选择器高亮），
        # 不落盘、不写库。捕获=首个成功抓取页（与引擎解析同一份字节 → 高亮与命中严格对应）。
        # 仅 preview 捕获——正式运行（runner 也传 stats）不保留，避免整轮滞留 up to 2MB 冗余。
        if preview and stats is not None and "first_html" not in stats and body:
            stats["first_html"] = body[:_RAW_MAX_BYTES]
            stats["first_url"] = url
        if preview:
            return  # 试抓预览不写原始 HTML
        try:
            day = raw_dir / datetime.now().strftime("%Y-%m-%d")
            day.mkdir(parents=True, exist_ok=True)
            (day / f"{_url_hash(url)}.html").write_text(body[:_RAW_MAX_BYTES], encoding="utf-8")
        except Exception as e:
            emit_log("WARN", f"原始 HTML 保存失败 {url}: {e}")

    def _save_attachment(url: str, raw: bytes, name_hint: str = "") -> dict | None:
        """附件**原件**落盘 → 引用 dict（`{path,name,url,size,sha1}`）；失败只 WARN 返回 None。

        布局 `{source_id}/{YYYY-MM-DD}/{sha1[:16]}_{安全名}.{ext}`：同文件只存一份 —— 同轮由
        `_attach_seen` 复用，跨轮/跨日按 `{key}_*` 找回已有那份（见下）。
        文件名带哈希前缀是**承重设计**（不是美观）：落库列只有一个字符串（定位符），导出时得靠
        它还原对外文件名（`artifacts._display_name` 反过来剥前缀）。

        `name_hint`（v0.71）= 该行标题：政务站原件名常是 `P0202….pdf` 这类编号，用标题命名才认得出
        是哪个文。空则回落 URL 末段文件名。三条规整见 `_attachment_stem`，**漏一条就是落盘失败**。
        注意同内容命中 `_attach_seen` 时**首个名字胜出**（第二轮起的 hint 不同也不改名）——
        内容哈希是我们唯一的跨行去重键，按名分叉会存出多份同样的字节。

        **磁盘异常绝不冒出去** —— 附件落盘是尽力而为，不该让整轮爬虫失败（同 `_save_raw` 纪律）。
        """
        try:
            ext = attachment_ext_effective(url, raw) or "bin"
            key = hashlib.sha1(raw).hexdigest()[:16]
            cached = _attach_seen.get(key)
            if cached:
                return cached
            stem = _attachment_stem(url, name_hint, ext)
            day = datetime.now().strftime("%Y-%m-%d")
            target = attach_dir / day / f"{key}_{stem}.{ext}"
            # 跨轮/跨日去重**按内容哈希**，与名字无关（v0.71 起名字换成标题，名字不再稳定 —— 同一个
            # 文件在 A 页叫「关于印发甲的通知」、在 B 页叫「甲通知（附件）」，只按名字判会存成两份）。
            # 今天这条线本来靠「URL 末段同名 + 内容同哈希」偶然成立，换成标题后**必须显式查**。
            # 只在本轮目标不存在时才扫（`_attach_seen` 已挡掉同轮重复），扫的是本租户本源的目录。
            if not target.exists():
                older = sorted(attach_dir.glob(f"*/{key}_*"))
                if older:  # 命中即复用**先存的那份**名与路径（同 `_attach_seen` 的首个胜出语义）
                    target = older[0]
            ref = {
                "path": f"{source_id}/{target.parent.name}/{target.name}",
                # 对外名 = 落盘名剥掉哈希前缀（同 `artifacts._display_name` 的反向口径）。
                # 按**首个**下划线切：`{16 位哈希}_{stem}` 里的 stem 出自 `_safe_filename`（`:\\w+`、
                # 首尾无下划线），故不可能切错，也就不必把那个正则再抄一份过来。
                "name": target.name.split("_", 1)[-1],
                "url": url,
                "size": len(raw),
                "sha1": key,
            }
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp = target.with_name(target.name + ".tmp")
                tmp.write_bytes(raw)
                tmp.replace(target)  # 原子换名：读方永远看不到半截文件
            _attach_seen[key] = ref
            return ref
        except Exception as e:
            emit_log("WARN", f"附件原件保存失败 {url}: {e}")
            return None

    def _capture_detail_sample(url: str, body: str) -> None:
        """试抓预览：留**首个详情页**字节（供 routes 在页面旁标出标题/正文选择器的真实命中数）。

        与 `_save_raw` 的 `first_html` 同纪律：仅 preview、仅内存、不落盘。
        **不能塞进 `_save_raw`** —— 它也为列表页调用（见其 4 个调用点），那些 body 已经是 `first_html`，
        混在一起会让"列表页样本"被当成"详情页样本"，标题/正文的命中数就数在错的页面上（恒 0）。
        故由两个**详情消费**函数各自显式调用（详情页 / 整站递归页）。

        `not in stats` 守卫下不会竞态：**按发起顺序逐个消费**（`_fetch_window` 的并发在回调之外，
        `_detail_consume` 纵使为 async —— v0.63 附件下载要 await —— 也只在该序列里被逐个 await）；
        即便极端下被覆盖两次，也只是换一个同样合法的样本页。
        """
        if preview and stats is not None and "detail_html" not in stats and body:
            stats["detail_html"] = body[:_RAW_MAX_BYTES]
            stats["detail_url"] = url

    _jpage_warned: dict[str, bool] = {}  # 每轮只告警/只记一次（"bad" / "hit" 两个槽）

    def _once(kind: str) -> bool:
        if _jpage_warned.get(kind):
            return False
        _jpage_warned[kind] = True
        return True

    def _list_extract_body(body: str, eff: dict, page_url: str) -> str:
        """列表页**条目抽取**用的 body：Jpage 内嵌 XML → 派生虚拟列表文档；否则原样返回（fail-open）。

        两个必须守住的边界：
        - **只喂条目抽取**。翻页（`extract_links(body, css_pagination, …)`）与 `_save_raw` 的原始快照
          继续用**原始 body** —— Jpage 栏目页常是「列表体在 XML 里、下一页是静态 <a>」，整份替换会让
          翻页静默 0 命中（只抓第一页且不报错）；归档也必须留真·原始 HTML。
        - **仅静态模式**。`render` 已在函数上方解析过（试抓的 force_render 由 routes 写进 fetch.render），
          故这里判 `not render` 即等价于「effective 合并 + force_render 之后仍是静态」。

        日志纪律（识别率能否长期可信的关键）：页面上没有 xml script 是**正常**情形，静默；
        有 script 却解不出来才是真异常，WARN 一次；识别成功 INFO 一次。
        预览：派生成功时捕获首个样本到 stats["list_parse_html"]，供 routes 数条目选择器命中
        （数在原始 first_html 上会显示 0 命中，而引擎其实抽到了 N 条）。
        """
        if render or not body:
            return body
        if str(eff.get("embedded_list") or "auto").strip().lower() == "off":
            return body
        virtual, info = extract_embedded_list(body)
        if not virtual:
            if info.get("reason") not in ("no_xml_script", "empty_body", "no_lxml"):
                # 有 text/xml script 却解不出 → 真异常（模板变了 / XML 损坏），值得一眼看到
                if _once("bad"):
                    emit_log("WARN", f"Jpage 内嵌列表解析失败（{info.get('reason')}）：{page_url} —— 本页按原始 HTML 解析")
            return body
        if preview and stats is not None and "list_parse_html" not in stats:
            stats["list_parse_html"] = virtual[:_RAW_MAX_BYTES]
            stats["list_parse_url"] = page_url
            stats["list_parse_records"] = int(info.get("records") or 0)
        if _once("hit"):
            emit_log("INFO", f"识别 Jpage 内嵌列表模板：{info.get('records')} 条记录（{page_url}）")
        return virtual

    def _allowed(url: str) -> bool:
        # 空 allowed = 不限（引擎的既定语义）；判定统一走 security.scope_allows，与站点
        # 「不限制域名」开关写出的空范围同源 —— 那里返回的 [] 就是靠这条才等于全放行
        return scope_allows(extract_host(url), allowed)

    def _note_title_miss(eff_parse: dict, url: str) -> None:
        """标题选择器配了却没命中（标题已回退 <title>/h1）：计数 + 整轮只告警一次。

        未配选择器时回退是预期行为，不计不报。这是最难自查的配置错误——页面看着有标题，
        其实是 <title> 兜底值（`<title>` 为面包屑/导航拼接的站点尤其明显），既不报错也不为空。
        告警经 emit_log 落进试抓预览的「过程日志」，配置时一眼可见（parser 侧另有按选择器去重的
        进程日志，覆盖非预览的定时/手动运行）。
        """
        if not (eff_parse.get("title_selector") or "").strip():
            return
        # 同样进 URL 样本：标题 miss 比正文 miss 更难自查（页面看着有标题，其实是 <title> 兜底），
        # 计数之外还要能定位到具体页面。
        _record_fail(url, "标题选择器未命中（已回退 <title>/h1）", extract=True)
        if stats is not None:
            stats["title_selector_miss"] = stats.get("title_selector_miss", 0) + 1
            if stats["title_selector_miss"] == 1:
                emit_log("WARN", f"标题选择器未命中（标题已回退 <title>/h1），首个页面: {url}"
                                 " —— 请核对标题选择器是否匹配当前 DOM")

    async def _may_fetch(url: str) -> bool:
        if not _allowed(url):
            emit_log("WARN", f"跳过：不在授权域名内 {url}")
            return False
        if blacklist and is_blacklisted_host(extract_host(url), blacklist):
            emit_log("WARN", f"跳过：目标域命中全局域名黑名单 {url}")
            if stats is not None:
                stats["blocked"] = stats.get("blocked", 0) + 1
                _record_fail(url, "全局域名黑名单")
            return False
        if checker is not None and not await checker.allow(url):
            emit_log("WARN", f"跳过：robots.txt 禁止 {url}")
            return False
        return True

    # items 提到 try 外初始化：终止/报错挂接异常须在 except 里读它（异常来自阶段时已填充；
    # 若建抓取器等早期就抛，此处保证它恒绑定为空列表，except 引用不 UnboundLocalError）。
    items: list[dict] = []
    try:
        seen_urls: set[str] = set()
        seen_content: set[str] = set()
    
        def _emit(url: str, text: str, title: str = "", fields: dict | None = None,
                  content_on: bool | None = None, attach: dict | None = None,
                  doc_page: bool = False) -> None:
            # content_on（v0.58）：该页 eff 的 include_content（行为键随解析）。None = 用源级 base
            # （无 URL 规则的源走这条 → 与旧行为逐字节一致）。详情页正文关掉时也要照常产出空正文行，
            # 故不能只靠外面 eff 判 —— 这里的分支决定了「空正文行是产出还是丢弃」。
            # doc_page（v0.69）：这一行来自「详情页本身就是文档」。只用来给质量判定留一个标记
            # （正文留空是**设计**而非提取失败，见 quality.evaluate_quality 的 low_text 豁免）。
            text = (text or "").strip()
            if content_on is None:
                content_on = include_content
            if content_on:
                if not text and not attach and not doc_page:
                    # 无正文且无原件 → 依旧丢（与旧行为一致）。`doc_page` 是唯一的例外：那一行的
                    # 空正文是**设计**（内容在「附件文件」列），预览时没有原件引用也照样要出行 ——
                    # 不然试抓面板显示 0 条，用户会以为配置坏了。正式 run 的「开关关着」不出行
                    # 是在调用处判的（那里根本没调 `_emit`），不靠这里兜。
                    return
                if text:
                    # 带原件的行为什么不能只按正文去重：v0.66「只收原件」档正文原样保留（= HTML 抽取
                    # 结果），两页正文可能完全相同，按正文哈希会把第二页连同它的原件一起丢掉（用户要的
                    # 文件没了）。把原件定位符并入键 —— 原件不同即不同行。
                    # **对 fallback/append 是无变化的细化**：那两档同附件必然同正文、不同附件正文早已
                    # 不同，键的相等关系与今天完全一致。无附件的行哈希输入是 text + "\x00"，仍只由 text
                    # 决定（同文本同键），去重行为逐字不变 —— 摘要值本身只当集合键用，无外部含义。
                    h = hashlib.sha1(
                        f"{text}\x00{(attach or {}).get('path') or ''}".encode("utf-8")
                    ).hexdigest()
                else:
                    # 无正文但有原件：正文不可作键（空），退化为按原件定位符去重（同轮同一份原件只出一行）。
                    # 预览的文档页两者皆无（不落盘 → 没有定位符）→ 退到 URL：否则每一行都哈希成同一个
                    # 空键，第二页起全被当重复丢掉，预览面板显示的条数就少得莫名其妙。
                    h = hashlib.sha1(
                        f"\x00{(attach or {}).get('path') or url}".encode("utf-8")
                    ).hexdigest()
                if h in seen_content:
                    metrics.dedup_skip(source_id, tenant_id, "content")
                    if stats is not None:
                        stats["dedup_content"] = stats.get("dedup_content", 0) + 1
                    emit_log("INFO", f"内容去重跳过 {url}")
                    return
                seen_content.add(h)
            else:
                # 正文关：无正文可去重（空正文不可 sha 去重，否则同轮每页坍缩成 1 条）——
                # URL 级去重由 seen_urls 完成，每抓一页即产出一条、content 留空
                text = ""
            item = {
                "ref": f"crawl:{url}",
                "content": text,
                "_crawled_at": _now_iso(),
                "_url": url,
                "_title": title,
            }
            # 自定义字段：命中非空 → 平铺进 item（落库端自动补列）；撞保留名丢弃双保险
            for k, v in (fields or {}).items():
                if v and k not in _FIELDS_RESERVED:
                    item[k] = v
            if attach:
                # 附件原件引用：`_` 前缀 → snapshot_columns 跳过、不进业务表列；由
                # persist._build_rows 提升成「附件文件」列。**放在自定义字段循环之后** ——
                # 那个循环不滤 `_` 前缀，摆在前面会被同名用户字段盖掉。
                item["_attach"] = [attach]
            if doc_page:
                # `_` 前缀 → persist.write_rows_to_table 与 versioning.snapshot_columns 都跳过它，
                # 不会变成业务表列；只活到 runner._finalize_quality 那一程。
                item["_doc_page"] = True
            items.append(item)
            metrics.item_produced(source_id, tenant_id)

        _progress_last = [0.0]
        # 🆕 详情阶段进度（2026-09-28）：`{total, started}`——`total` = `len(detail_urls)`（详情阶段
        # 开始时一次定死），`started` = **已投递发起**的详情页数。有了这一对，界面上那条「等待采集
        # 完成」才给得出百分比；在此之前回调里只有两个累加值（fetched 含列表页、produced 是产出），
        # **没有分母**，界面只能转圈。
        #
        # 🔴 **必须是可变容器，⛔ 不能是两个普通局部名**：`_report_progress` 定义在这里，而详情阶段
        # 的计数器要到下面（`:2400` 一带）才绑 —— 列表阶段就会调到本函数，那一刻普通名还没绑 =
        # `NameError`（抓取主流程当场挂掉）。`_progress_last = [0.0]` 就是这个形状的先例。
        #
        # ⚠️ 分子**刻意用「已投递」而不是「已消费」**：`_detail_consume` 只覆盖真正进了在飞窗口的页
        # ——被去重跳过、被 robots 前门挡下的页**根本不经过它**，拿它当分子会在有这类页时永远到不了
        # 100%（和引擎自己那行 `详情 n/m` 是同一个毛病）。投递数最多**领先**在飞窗口那几页
        # （默认串行 = 1 页），方向是「宁可先到 100% 也不卡在 96%」。
        _detail_prog = {"total": 0, "started": 0}
        async def _report_progress() -> None:
            """每成功抓取一页后调用：节流把实时进度喂给 on_progress。
            载荷 `{fetched, produced, detail_total, detail_started}`（见函数上方的口径注释）。
            内层异常静默吞掉——进度是尽力而为的观测，绝不中断抓取主流程。"""
            if on_progress is None:
                return
            now = time.monotonic()
            if now - _progress_last[0] < progress_interval:
                return
            _progress_last[0] = now
            # ✅ 详情阶段的分母。`total == 0` ⟺ **还没有分母**（枚举/准备阶段，或本源详情链接为空）
            # —— 界面据此显示不定条，⛔ 别把它当成 0/0 的 100%。
            d_total = int(_detail_prog["total"])
            try:
                await on_progress({
                    "fetched": int(stats.get("fetched") or 0) if stats is not None else 0,
                    "produced": len(items),
                    "detail_total": d_total,
                    "detail_started": int(_detail_prog["started"]) if d_total else 0,
                })
            except Exception:
                pass

        # ── 源内并发（v0.49）──
        # 配置 crawl_concurrency（0/1 = 串行）；fetch.render（playwright）配置时强制串行：
        # renderer 惰性初始化有竞态 + 全局并发 cap=5，渲染页不进并发窗口（并发会开多个浏览器）。
        _conc_cfg = int(getattr(settings, "crawl_concurrency", 0) or 0)

        def _window_for(use_render: bool) -> int:
            """该阶段的在飞窗口。渲染阶段恒 1；非渲染阶段才吃 crawl_concurrency。

            分阶段（v0.60）：`render_scope="list_only"` 时详情页不渲染，就该拿回并发 ——
            否则"只关掉详情渲染"仍被渲染的串行约束拖着，收益只剩一半。
            """
            return 1 if (use_render or _conc_cfg < 2) else _conc_cfg

        window_n = _window_for(bool(render))  # 列表/整站阶段的窗口（渲染开则恒 1）

        async def _fetch_window(tag, try_feed, consume, can_launch, *, render=None, window=None,
                                request_of=None, render_of=None):
            """有序 in-flight 窗口（源内并发唯一驱动，v0.49）。

            - `try_feed()`: 异步拉取下一「已过前门（去重/robots/预算）」候选，返回 (url, meta)；
              **队列暂时为空 → None**（不结束——在飞页消费后可能补给子链，见 whole_site/CSS 跟随）。
            - `can_launch(pending)`: 是否还能发起。False = 阶段预算到顶（配额/页数/条数），照常
              消费在飞产出后结束；可 raise CrawlCancelled（手动终止）。
            - `consume(url, meta, status, body)`: **严格按发起顺序消费**，是唯一副作用写者
              （seen/items/stats/_save_raw/emit/子链发现），与串行字节级等价；返回 False = 本阶段终止。
            - `render` / `window`: 本阶段的渲染开关与在飞窗口。缺省（None）沿用实例级 render 与
              `window_n` —— 列表页/整站递归即如此；详情阶段在「仅列表页渲染」时显式传 False + 并发窗口。
            - `request_of(url, meta)`: 逐 URL 返回 `(method, body)` 或 None（v0.67 POST 直连）。
              **只有列表阶段传**（种子 → 请求形态的旁挂表）；缺省 None → 每个 URL 都走默认单参调用。
            - `render_of(url, meta)`: 逐 URL 的**生效渲染**（v0.88 入口链接级覆盖）。缺省 None =
              沿用 `render` 阶段口径。**只有源里真的存在 fetch 覆盖时调用方才传** —— 存量源连
              这个分支都不进，注入的单参 `fetch(url)` 桩也不会被打挂。

            发起 ≤window 个在飞 _get（共享每源 rate 限速/配额/指标/反爬）；worker 网络异常在
            此统一记失败（消息带 tag 前缀，与串行同口径）；CrawlCancelled/AntiCrawlBlocked 透传
            （finally 取消其余在飞）。预算门 pending<budget → 配额跨边界超抓 = 0（不空打）。
            结束判据：feed 返回 None **且** 无在飞——在飞是子链的唯一补给源，两者皆空即真到底。
            """
            win = window_n if window is None else int(window)
            in_fly: deque[tuple[str, object, asyncio.Task]] = deque()
            try:
                while True:
                    # 1) 有容量且阶段未终止 → 持续从 feed 拉候选发起（feed None = 队列暂时空）
                    while len(in_fly) < win and can_launch(len(in_fly)):
                        nxt = await try_feed()
                        if nxt is None:
                            break
                        url, meta = nxt
                        # v0.67：`request_of` 只由列表阶段传入（逐 URL 查 POST 旁挂表）；
                        # 其余三阶段不传 → 恒 None → `_get` 走原样的单参调用。
                        req = request_of(url, meta) if request_of else None
                        # v0.69：详情页本身是文档时取**原始字节**（见 `_detail_feed` 的 doc_raw）。
                        # 只有详情阶段会产出带该键的 meta，其余三阶段（列表/整站/CSS）传的 meta 里
                        # 没有它 → raw 恒 False → 走原样的单参调用，与历史逐字节一致。
                        raw = bool(isinstance(meta, dict) and meta.get("doc_raw"))
                        use_render = render_of(url, meta) if render_of is not None else render
                        # 试抓面板「本次实际有没有渲染」：只记**真的要渲染**的页（含被 URL 覆盖
                        # 打开的）。降级另由 stats.render_degraded 记（fetcher 未装 playwright）。
                        if use_render and stats is not None:
                            stats["render_used"] = True
                        in_fly.append((url, meta,
                                       asyncio.create_task(_get(url, render=use_render, request=req,
                                                               raw=raw, as_page=raw))))
                    # 2) 无在飞且拉不到候选 → 真到底（在飞消费后可能补给，故必须同时空才结束）
                    if not in_fly:
                        return
                    # 3) 按发起顺序消费最早发起的在飞
                    url, meta, task = in_fly.popleft()
                    try:
                        status, body = await task
                    except CrawlCancelled:
                        raise
                    except AntiCrawlBlocked:
                        raise
                    except Exception as e:
                        emit_log("WARN", f"{tag}抓取失败 {url}: {type(e).__name__}: {str(e)[:160]}")
                        _record_fail(url, _conn_fail_reason(e))
                        continue
                    # 消费侧（解析/提取/落库）与抓取同属一条页生命周期：消费抛错**只该让这一页失败**。
                    # 关键：`consume` 不在上面那个 try 内（那里只包 `await task` = 抓取本身），漏掉
                    # 这一层，任何消费异常都会顺着消费链冒出去终止整轮 —— run 落 status=error，
                    # 错误摘要就是原始异常串（2026-09-11 `extract_text` 空体 ParserError 即此）。
                    # 取消/反爬是控制流不是错误，照旧穿透；CancelledError 属 BaseException 不受影响。
                    try:
                        res = consume(url, meta, status, body)
                        # 消费侧可以是**同步或协程**（v0.63 起详情页消费改 async：附件下载要 await）。
                        # 按返回值判定，而不是把三个 consumer 全改 async —— 列表页 / 整站两条路径
                        # 与本改动无关，保持同步 = 爆炸半径最小。await 只推迟下一次 launch，
                        # 在飞任务照跑，「严格按发起顺序消费」的语义不变。
                        if inspect.isawaitable(res):
                            res = await res
                        if not res:
                            return
                    except CrawlCancelled:
                        raise
                    except AntiCrawlBlocked:
                        raise
                    except Exception as e:
                        emit_log("WARN", f"{tag}解析失败 {url}: {type(e).__name__}: {str(e)[:160]}")
                        _record_fail(url, _parse_fail_reason(e), extract=True)
                        continue
            finally:
                # 收尾：取消未完成 + 取回全部在飞任务的异常（含已完成未消费的，
                # 防 "Task exception was never retrieved"——并发下多任务同时抛反爬/取消属预期）
                for _u, _m, t in in_fly:
                    if not t.done():
                        t.cancel()
                if in_fly:
                    await asyncio.gather(*(t for _u, _m, t in in_fly), return_exceptions=True)

        # ── 1. 收集详情页 URL ──
        src_type = source.get("type")
        parse_cfg = source.get("parse") or {}
        # 跨站源按 URL 归属的解析规则（v0.49）：parse_rules 非空才有「按 URL/种子选站点解析」语义；
        # 空 → 以下列表/详情路径全部沿用 parse_cfg 单一配置（既有行为逐字节不变）。站点解析默认的
        # 单站源运行时继承在 effective_source（access.py）完成，到本处已是含默认的合并结果。
        rules = _rules_of(source)
        # ── 入口链接级渲染覆盖（v0.88）──
        # `fetch_overridden` 为假 ⇒ 以下所有逐 URL 分支都不启用，引擎行为与 v0.87 逐字节一致。
        # 保守窗口：本批**不做按链分组**（设计稿 §4.4-a 留二期）—— 只要有一条链要渲染，
        # 该阶段就整段串行（沿用「渲染页不进并发窗口」这条既有硬不变量）。
        # 代价是「同站一条链渲染」会拖慢其余静态链；收益是浏览器池/限速/反爬/去重全部沿用
        # 既有单窗口语义，不需要重推跨组共享状态。
        fetch_overridden = _has_fetch_override(rules)
        _seeds = [s.strip() for s in (source.get("seeds") or [])
                  if isinstance(s, str) and s.strip()]

        def _list_render_of(u: str, meta=None) -> bool:
            return bool(_resolve_fetch_for(u, fetch_cfg, rules)[0])

        # 详情页渲染按**种子 host** 继承（与 detail_parse 同边界：不做跨 host）。
        # 同 host 多条种子取 OR：详情 URL 发现后分辨不出来自哪个栏目（现有 detail_parse 也只在
        # 同 host 内继承），只要该 host 有一条链要渲染详情页，就按渲染抓 —— 宁可多渲染，
        # 也不要把该渲染的页当静态抓回空壳（那是零产出的静默失败）。
        _detail_render_hosts: dict[str, bool] = {}
        for _s in _seeds:
            _h = extract_host(_s)
            if not _h:
                continue
            _r, _sc = _resolve_fetch_for(_s, fetch_cfg, rules)
            _detail_render_hosts[_h] = (
                _detail_render_hosts.get(_h, False) or (bool(_r) and _sc != "list_only"))

        def _detail_render_of(u: str, meta=None) -> bool:
            # 先按**URL 精确**命中（single_page/api 的种子本身就在详情阶段取；详情阶段的 URL
            # 也可能恰好是某条入口链接）。命中就用那条的声明，不再走 host 继承 —— host 继承是
            # 给「运行时发现的详情页」用的，它分辨不出栏目。
            if _match_url_rule(u, rules) is not None:
                _r, _sc = _resolve_fetch_for(u, fetch_cfg, rules)
                return bool(_r) and _sc != "list_only"
            return _detail_render_hosts.get(extract_host(u), detail_render)

        _list_any_render = bool(render) or any(_list_render_of(s) for s in _seeds)
        _detail_any_render = any(_detail_render_hosts.values())
        # v0.54：归属源的台账值被 effective_source **静默并进 parse**（见 access.effective_source）
        # → 引擎看到的 rules 恒空，试抓面板会把站点来的值当「源级配置」。取运行源上的出处痕迹补正。
        parse_prov = source.get("_parse_from")
        # 默认抓取开关（v0.40）：标题/正文默认抓；字面 False 才关。旧配置缺键 → True。
        # 正文关 = 每页仍产出一条但正文留空（跳过内容去重，URL 级去重照旧）；标题关 = _title 留空。
        include_content = parse_cfg.get("include_content", True) is not False
        include_title = parse_cfg.get("include_title", True) is not False
        detail_urls: list[str] = []
        # 详情页的**来源解析**（v0.58）：URL → 发现它的那条种子的 eff。详情阶段原来按详情 URL 自己的
        # host 重新解析（_resolve_parse_for），同域名多栏目种子分辨不了 —— 湖北事故里 JSON 栏目发现的
        # 详情页会被 HTML 的 host 规则接走。收集时登记「谁发现的它」，消费时优先取用（缺省回落 host 解析，
        # 故无 URL 规则的源行为逐字节不变）。detail_urls 保持 list[str] 不动（计数/进度等消费方不受影响）。
        detail_parse: dict[str, dict] = {}
        # 详情页的**锚文本**（v0.71）：URL → 列表页那条链接上写的字。用途只有一个 —— 当文件名。
        # 政务站原件的 URL 名常是 `P020240101….pdf` 这类零信息量编号，而列表里写的是「关于印发XX
        # 管理办法的通知」，后者才认得出来。故它同时供给两处：文档页的标题（没有 DOM，锚文本是最高
        # 质量来源）与附件落盘的 `name_hint`。
        # **纯增益，缺席不报错**：single_page/api/sitemap 这类没有列表页的来源天然没有锚文本，
        # 各处一律 `detail_titles.get(u) or 回落`，缺了就回到 v0.70 的行为。
        # 同名同 URL 重复出现时**首个胜出**（`setdefault`）：与 `_list_extract` 的 URL 去重同序。
        detail_titles: dict[str, str] = {}
        # 链接正则的落地情况（v0.85 `link_url_regex`/`link_url_template`）：跨列表页累计，
        # 只用于**试抓预览**回传「配了正则到底用上没有」（正式 run 不写 stats）。
        # 两条列表路径（`_links_from` 规则路 / `_list_extract` 无规则路）都往这里折 —— 与那两个
        # 函数本身「必须保持一致」是同一条纪律，漏一处就是「规则源预览正常、普通源看着 0 命中」。
        link_stats: dict = {"configured": False, "matched": 0, "by_regex": 0, "by_fallback": 0}

        def _note_link_stats(page: dict) -> None:
            """累计单页的链接正则计数；试抓预览时同步挂到 `stats` 供 routes 回传。"""
            if page.get("configured"):
                link_stats["configured"] = True
            for _k in ("matched", "by_regex", "by_fallback"):
                link_stats[_k] += int(page.get(_k) or 0)
            # 仅在**真配了**正则时才挂（与 routes._preview_link_url 的「没配 → None」对齐）：
            # 没配的源整个键缺席，前端零感知，不用去猜「configured:false 是什么意思」
            if preview and stats is not None and link_stats["configured"]:
                stats["link_url_stats"] = dict(link_stats)

        # 持续增量（v0.34）：仅「发现新 URL」的列表/站点地图源，且源级开关打开才生效；
        # 试抓/探测（preview）不套基线——展示的是当前页面形态而非增量 diff。
        incremental = (not preview and src_type in _INCREMENTAL_TYPES
                       and bool(source.get("incremental")))
        # 注意不能用 `seen_baseline or set()` 的反面——True 但未传基线（首轮/直接调 engine）
        # 时 seen_baseline 是 None，必须归一为空集（=全量），否则 `u in baseline` 抛 TypeError。
        baseline: set[str] = seen_baseline if (incremental and seen_baseline is not None) else set()
    
        if src_type in ("single_page", "api"):
            detail_urls = [s for s in source.get("seeds") or [] if s]
            # 种子即详情页：逐条按其 URL 解析（URL 规则可命中），详情阶段直接取用。
            for _s in detail_urls:
                _e = _resolve_parse_for(_s, parse_cfg, rules)
                if _e is not parse_cfg:
                    detail_parse[_s] = _e
    
        elif src_type == "list_page" and rules:
            # parse_rules 路径（v0.49）：种子/列表页按 URL 归属站点选解析 —— 装配源跨异构 CMS 时各站
            # 列表结构不同（选择器/data_path/html_under_json/分页模板都可能是该站独有），必须逐种子用
            # 该站规则抽链。逐链**串行**消费（{n}/CSS 续链天然串行：下一页是否该抓依赖前页自然末信号
            # ——404/410 或 added==0；并发会越过末尾空打整个窗口，与无规则 {n} 分支同护栏）。整轮列表
            # 页预算/产出上限/配额/取消判据与无规则路径同口径，跨种子详情去重共享同一 seen 账。
            rules_seeds = [s for s in source.get("seeds") or [] if s]
            rules_seed_set: set[str] = set(rules_seeds)
            rules_list_limit = resolve_list_pages(parse_cfg)
            collected_r: list[str] = []
            seen_r: set[str] = set()
            seen_pages_r: set[str] = set()  # 已处理列表页 URL（续链防环/去重，跨种子共享）
            list_attempts_r = 0  # 整轮列表页预算计数（镜像无规则 fetched_pages：发起即 +1）
            first_parsed_r = False

            def _links_from(lp: str, body: str, eff) -> list[tuple[str, str]]:
                """按归属解析 eff 抽详情链 `[(url, 锚文本)]`：三选一（HTML 选择器 / JSON 数组 / JSON
                壳裹 HTML）同无规则口径。形态与 `_list_extract` **必须一致**（见那里的告诫）。

                只有 HTML 两路有锚文本可带（v0.71）；JSON 数组路只有 URL 字段 → 文本恒空串，回落
                `_doc_title_from_url`。"""
                sel = (eff.get("selector") or "").strip()
                dp = (eff.get("data_path") or "").strip()
                uf = (eff.get("url_field") or "").strip() or "url"
                if eff.get("html_under_json") is True and dp:
                    return extract_link_entries_from_json_html(body, data_path=dp, selector=sel, base_url=lp)
                if bool(dp) or looks_like_json(body):
                    return [(u, "") for u in extract_urls_from_json(body, data_path=dp, url_field=uf, base_url=lp)]
                # Jpage 内嵌 XML：条目抽取走派生虚拟列表文档（翻页/归档仍用原始 body，见 _list_extract_body）
                # 链接正则（v0.85）：与 `_list_extract` 同参 —— 两处形态必须一致（见那里的告诫）。
                _page_stats: dict = {}
                out = extract_link_entries(_list_extract_body(body, eff, lp), sel, lp,
                                           link_url_regex=(eff.get("link_url_regex") or "").strip(),
                                           link_url_template=(eff.get("link_url_template") or "").strip(),
                                           stats_out=_page_stats)
                _note_link_stats(_page_stats)
                return out

            for seed in rules_seeds:
                if len(collected_r) >= limit or list_attempts_r >= rules_list_limit:
                    break
                if cancel_event is not None and cancel_event.is_set():
                    raise CrawlCancelled()
                if _quota_stopped():
                    break
                eff = _resolve_parse_for(seed, parse_cfg, rules)
                # v0.88：本条种子的生效渲染（URL 规则恒优先于站点档）。本分支串行，
                # 无需重推窗口 —— 整条链逐页带着同一个 render 走。
                _seed_render = bool(_resolve_fetch_for(seed, fetch_cfg, rules)[0])
                if preview:  # 试抓诊断：本条种子的解析来自站点规则还是源级（正式 run 不记）
                    _note_parse_used(stats, seed, "list", parse_cfg, eff, _match_rule_for(seed, rules), parse_prov)
                # 列表页预算**随本条种子的解析**（v0.58，行为键随 override）：入口链接 override 声明的
                # max_pages 只压该链接这一链；未声明时 eff 继承 base → 与整轮预算同值（旧行为不变）。
                # 整轮 rules_list_limit 仍作全局护栏，故取两者较小。
                seed_limit = min(rules_list_limit, resolve_list_pages(eff))
                seed_pages = 0
                _seed_host = extract_host(seed)  # 详情继承的「同站」判据（见下 detail_parse 登记）
                pag = (eff.get("pagination") or "").strip()
                is_frag = _is_paramjson_pagination(pag)
                # 编号链判据收敛到 _has_page_placeholder（`{n-1}` 的 `"{n}" in pag` 是 False）；
                # is_frag 单独带上是为「裸 n」paramJson 写法——它不含花括号占位。
                numbered = _has_page_placeholder(pag) or is_frag
                # 直连 POST 列表接口（v0.67）：与无规则分支同形 —— 请求体带 `{n}` 时它自己就是
                # 翻页驱动（URL 恒定），必须走串行（本分支本就串行）。**逐种子**解析：同源不同
                # 入口链接可以一个打接口、一个照常抓 HTML（这正是 v0.58 URL 级分流的价值）。
                post_req = resolve_post_request(eff)
                body_tpl = post_req[1] if post_req else ""
                body_pag = bool(body_tpl) and _has_page_placeholder(body_tpl)
                css_sel = (pag if (pag and not numbered and not is_frag and not body_pag) else "")
                page: str | None = seed
                next_n = 2  # 编号链下一页号（懒生成：仅自然续链时算，越末不空打）
                while page is not None:
                    if (len(collected_r) >= limit or list_attempts_r >= rules_list_limit
                            or seed_pages >= seed_limit):
                        break
                    if cancel_event is not None and cancel_event.is_set():
                        raise CrawlCancelled()
                    if _quota_stopped():
                        break
                    if body_pag:
                        # body 驱动翻页下 URL 恒定、会被反复入队 → 不能拿「URL 已见」判重
                        # （那会在第 2 页掐断整条链，静默只抓首页）。防重复由上面那三道上限把守。
                        pass
                    elif page in seen_pages_r:
                        break  # 续链已见过 → 本链到尾（防环）
                    seen_pages_r.add(page)
                    if not await _may_fetch(page):
                        break  # 该种子归属域 robots/授权前门不过 → 本链到底，下一种子另起链
                    list_attempts_r += 1
                    seed_pages += 1  # 本链已抓页数（对 seed_limit 即该种子的 max_pages 生效）
                    req: tuple[str, str] | None = None
                    if body_pag:
                        rendered = _render_body_page(body_tpl, seed_pages)  # seed_pages 已 +1 = 本次页码
                        if not rendered:
                            break
                        req = ("POST", rendered)
                    elif post_req is not None:
                        req = post_req  # 无 {n} 占位的 POST 接口：整条链都是同一个请求体
                    try:
                        # v0.88：入口链接级渲染覆盖 —— 本条种子的整条链（含续链页）用同一
                        # 生效 render。未声明覆盖的源 `fetch_overridden` 为假 → 不传 kwarg，
                        # 与历史逐字节一致（注入的单参 fetch 桩也不会被打挂）。
                        status, body = await _get(
                            page, request=req,
                            render=_seed_render if fetch_overridden else None)
                    except AntiCrawlBlocked:
                        raise
                    except Exception as e:
                        emit_log("WARN", f"列表页抓取失败 {page}: {type(e).__name__}: {str(e)[:160]}")
                        _record_fail(page, _conn_fail_reason(e))
                        break  # 网络失败 → 本链中断（已收详情保留，下一种子另起链）
                    if status in (404, 410) and page not in rules_seed_set:
                        # 非种子页 404/410 = 越过列表末尾 → 自然到底、不计失败。编号链后续页号必然
                        # 同样 404 → 本链终止；CSS 跟随 → 仅本链到尾，其它种子/链照常消费。
                        emit_log("INFO", f"列表页 {page}: {http_status_label(status)} —— 到达列表末尾，终止翻页")
                        break
                    if status >= 400:
                        emit_log("WARN", f"列表页抓取失败 {page}: {http_status_label(status)}")
                        _record_fail(page, http_status_label(status))
                        break
                    _save_raw(page, body)
                    urls = _links_from(page, body, eff)
                    if not first_parsed_r:
                        first_parsed_r = True
                        dp = (eff.get("data_path") or "").strip()
                        use_json = bool(dp) or looks_like_json(body)
                        if not urls and (use_json or (eff.get("selector") or "").strip()):
                            metrics.parse_fail(source_id, tenant_id, "list")
                    if stats is not None:
                        stats["list_total"] += 1
                        if urls:
                            stats["list_hit"] += 1
                    added = 0
                    for u, _txt in urls:
                        if u in seen_r:
                            continue
                        seen_r.add(u)
                        if incremental and u in baseline:
                            if stats is not None:
                                stats["seen_skipped"] += 1
                            continue
                        if len(collected_r) >= limit:
                            break
                        collected_r.append(u)
                        # 锚文本只在**真正收下**这一条时登记（跳过基线的那些不占名），且首个胜出
                        if (_txt or "").strip():
                            detail_titles.setdefault(u, _txt.strip())
                        # 详情页归属「发现它的这条种子」的解析（v0.58）——**仅同站**（同 host）才继承：
                        # 本循环每种子算一次 eff。同域名多栏目种子各按各的模板（湖北修复点）。
                        # **跨站链接不继承**（A 列表里指向 B 站的详情页仍按 B 的域名规则解析）——
                        # 否则会改变 v0.49 装配源既有语义（异站 CMS 各按各的站规则）。
                        # 无 URL 规则时 eff is parse_cfg → 不登记，详情阶段回落 host 解析 = 旧行为。
                        if eff is not parse_cfg and extract_host(u) == _seed_host:
                            detail_parse[u] = eff
                        added += 1
                    emit_log("INFO", f"列表页 {page}: 抽到 {len(urls)} 个链接（新增 {added}）")
                    # 续链判定（本链自然末信号：added==0 → 编号链到底；CSS 无下一链 → 本链到尾）
                    nxt: str | None = None
                    if body_pag:
                        # URL 恒定、页码在请求体里 → 无新条目即到底（无 total 的接口只能靠这个信号），
                        # 否则同 URL 再跑一轮（下一轮 seed_pages 已 +1 = 页码递增）。
                        if added == 0:
                            break
                        nxt = seed
                    elif numbered:
                        if added == 0:
                            break
                        u2 = _expand_page_url(seed, pag, next_n)
                        next_n += 1
                        if u2 and u2 not in seen_pages_r:
                            nxt = u2
                    elif (css_sel and body and list_attempts_r < rules_list_limit
                          and seed_pages < seed_limit and len(collected_r) < limit):
                        nxt = next((u for u in extract_links(body, css_sel, page) if u not in seen_pages_r), None)
                    page = nxt
            detail_urls = collected_r

        elif src_type == "list_page":
            selector = (parse_cfg.get("selector") or "").strip()
            pagination = (parse_cfg.get("pagination") or "").strip()
            # JSON 列表模式（列表源为返回条目数组的接口时）：data_path 定位数组，url_field 取条目 URL。
            # 未显式配置 data_path 时按响应体形态自动探测（`{`/`[` 开头即按 JSON 解析）。
            data_path = (parse_cfg.get("data_path") or "").strip()
            url_field = (parse_cfg.get("url_field") or "").strip() or "url"
            # html_under_json（异步 CMS 列表）：data_path 落点是「HTML 字符串」而非条目数组——引擎把该
            # 字段内容当 HTML，用条目选择器 selector 二次抽 <a href>（url_field 忽略）。仅 list_page 有效。
            html_under_json = parse_cfg.get("html_under_json") is True
            # link_url_regex / link_url_template（v0.85）：条目链接由 JS 生成（锚点只挂
            # `javascript:toXxs('…')`）时，用一条正则从**锚点属性值**取真 URL、按模板拼出来。
            # 两键都空 = 特性关闭（默认，零存量影响）；判据与编译在 parser.link_url_verdict。
            link_url_regex = (parse_cfg.get("link_url_regex") or "").strip()
            link_url_template = (parse_cfg.get("link_url_template") or "").strip()
            seeds = [s for s in source.get("seeds") or [] if s]
            seed_set: set[str] = set(seeds)
            # v0.48：单轮最多抓取的列表页数（含种子页，整轮预算）。逐源 parse.max_pages 可配，
            # 缺省回全局默认、钳上限（见 resolve_list_pages）；{n} 编号展开与「下一页」CSS 跟随共用。
            list_limit = resolve_list_pages(parse_cfg)
            is_paramjson_frag = _is_paramjson_pagination(pagination)  # paramJson 片段翻页（Jpaas 类 CMS unit 接口）
            # {n} URL 模板编号翻页；paramJson 片段也按编号翻页处理（下方分支逐页改写种子 query 的 paramJson）
            # 判据同源：`{n-1}` 这类偏移必须被认成编号翻页，否则会掉进 CSS 选择器分支静默 0 命中
            is_url_pagination = _has_page_placeholder(pagination) or is_paramjson_frag
            # 直连 POST 列表接口（v0.67）：种子 URL 就是接口地址，请求方法/请求体在 parse 层。
            # 请求体含 `{n}` 时它**自己就是翻页驱动** —— URL 恒定、页码在 body 里，故：
            # - `_expand_page_url` 不参与（URL 不变，展开等于原地打转）；
            # - 必须走**串行**分支（与 {n} URL 编号链同形：第 k 页该不该抓依赖前页的 added==0，
            #   并发会越过末尾把整个窗口空打完）；
            # - `css_pagination` 恒空（同一份 pagination 不该在 body 驱动下再当选择器用一次）。
            post_req = resolve_post_request(parse_cfg)
            body_tpl = post_req[1] if post_req else ""
            body_pagination = bool(body_tpl) and _has_page_placeholder(body_tpl)
            # 「下一页」选择器（CSS/XPath）：paramJson JSON 片段不是选择器 → 不给 CSS 跟随
            css_pagination = (pagination if (pagination and not is_url_pagination
                                             and not is_paramjson_frag
                                             and not body_pagination) else "")
            list_pages: list[str] = list(seeds)
            if is_url_pagination:
                for s in seeds:
                    for n in range(2, list_limit + 1):
                        if len(list_pages) >= list_limit:
                            break
                        u = _expand_page_url(s, pagination, n)
                        if u and u not in list_pages:
                            list_pages.append(u)
                    if len(list_pages) >= list_limit:
                        break
    
            collected: list[str] = []
            seen: set[str] = set()
            seen_pages: set[str] = set()  # 已处理列表页 URL（下一页链接防环 / 去重）
            fetched_pages = 0  # 整轮列表页预算计数（含种子页，成功发起抓取才 +1）
            first_list_parsed = False  # 只计首个成功抓取页：首屏选择器全不中=改版强信号（分页末尾空页是正常终止）

            def _list_extract(body: str, lp: str) -> tuple[list[tuple[str, str]], bool]:
                """列表页条目抽取的**三形态分派** → `(entries, use_json)`，entries 是 `[(url, 锚文本)]`。

                **串行（{n}）与并发（CSS 跟随/多种子）共用同一份**：这段分派此前在两处逐字重复，
                加 Jpage 时得改两遍 —— 漏一处就是「串行能抓、并发抓不到」（与 legacy_tls /
                compliance 那类漏同步同族的静默失败）。三形态：JSON 壳裹 HTML（data_path 落点是
                HTML 串）/ JSON 接口 / HTML（含 Jpage 派生虚拟列表文档）。
                `use_json` 回传给调用方，复用「首屏无产出」信号判据。

                **锚文本（v0.71）**：HTML 两路带得出，JSON 接口路只有 URL 字段 → 恒空串（调用方回落
                URL 末段）。为此**不能**再用 `extract_links` 的薄封装 —— 那条路把文本丢在函数内部了。

                **有规则**分支的同一分派在同文件的 `_links_from(lp, body, eff)` —— 两处形态必须
                一致（差别只在 eff 取自站点规则还是源级）。改这里记得连带看一眼那边。
                """
                use_json = bool(data_path) or looks_like_json(body)
                if html_under_json and data_path:
                    # JSON 壳裹 HTML（异步 CMS 列表）：data_path 落点是 HTML 字符串 → 条目选择器二次抽链
                    entries = extract_link_entries_from_json_html(body, data_path=data_path,
                                                                  selector=selector, base_url=lp)
                elif use_json:
                    entries = [(u, "") for u in extract_urls_from_json(body, data_path=data_path,
                                                                       url_field=url_field, base_url=lp)]
                else:
                    # Jpage 内嵌 XML：条目抽取走派生虚拟列表文档（翻页/归档仍用原始 body）
                    # 链接正则（v0.85）：只走 HTML 这一路 —— JSON 两形态的 URL 来自 JSON 字段，
                    # 不是锚点属性，正则在那里无从下手（`_links_from` 同口径）。
                    _page_stats: dict = {}
                    entries = extract_link_entries(_list_extract_body(body, parse_cfg, lp), selector, lp,
                                                   link_url_regex=link_url_regex,
                                                   link_url_template=link_url_template,
                                                   stats_out=_page_stats)
                    _note_link_stats(_page_stats)
                return entries, use_json

            if is_url_pagination or body_pagination:
                # {n} URL 编号翻页：**保留串行**（v0.49 用户拍板）——第 k 页是否该抓依赖前页的自然末信号
                # （非种子 404/410、added==0），并发越过末尾会空打整窗口 404，正撞 v0.48「404 到底不多打」
                # 护栏。此分支与 v0.48 逐字节等价（{n} 时 css_pagination 恒空，下方 CSS 续链分支永不触发）。
                # v0.67：**body 的 {n} 翻页共用本分支**（同形：URL 恒定 + 依赖前页自然末信号）。
                idx = 0
                page_no = 0  # body 翻页的页码（1-based）。非 body 模式恒 0、不参与任何判定
                while idx < len(list_pages):
                    if len(collected) >= limit or fetched_pages >= list_limit:
                        break  # 详情产出上限或列表页预算到顶 → 优雅截断
                    if cancel_event is not None and cancel_event.is_set():
                        raise CrawlCancelled()
                    if _quota_stopped():
                        break  # 配额跑满：停止本轮抓取，已抓部分照常产出
                    lp = list_pages[idx]
                    idx += 1
                    if body_pagination:
                        # body 翻页下**同一个 URL 会被重复入队**（页码在请求体里），故不能拿
                        # 「URL 已见」判重 —— 那会在第 2 页就把整条链掐断（静默只抓首页）。
                        # 防重复由 fetched_pages/list_limit 预算门负责。
                        page_no += 1
                    elif lp in seen_pages:
                        continue
                    seen_pages.add(lp)
                    if not await _may_fetch(lp):
                        continue
                    fetched_pages += 1
                    # 逐页的请求体：第 n 页 = 模板里的 `{n}` 求值（`{n-K}` 偏移同 URL 模板口径）。
                    # 求值出空串（如 `{n-5}` 在第 2 页）→ 该页不存在，跳过；不空发一个错页号的请求。
                    req: tuple[str, str] | None = None
                    if body_pagination:
                        rendered = _render_body_page(body_tpl, page_no)
                        if not rendered:
                            break
                        req = ("POST", rendered)
                    elif post_req is not None and lp in seed_set:
                        # 无 body 占位的 POST 源（接口一次返回全部条目）：只有种子本身发 POST。
                        req = post_req
                    try:
                        status, body = await _get(lp, request=req)
                    except AntiCrawlBlocked:
                        raise  # 反爬终止信号：必须穿透（否则被吞成普通连接失败，暂停永不触发）
                    except Exception as e:
                        emit_log("WARN", f"列表页抓取失败 {lp}: {type(e).__name__}: {str(e)[:160]}")
                        _record_fail(lp, _conn_fail_reason(e))
                        continue
                    if status in (404, 410) and lp not in seed_set:
                        # 非种子页 404/410 = 越过列表末尾 → 自然到底、不计失败。编号翻页此后页号必然
                        # 同样 404 → 整链终止；CSS 跟随 → 仅本链到尾，其它 seed/链照常消费。
                        emit_log("INFO", f"列表页 {lp}: {http_status_label(status)} —— 到达列表末尾，终止翻页")
                        if is_url_pagination:
                            break
                        continue
                    if status >= 400:
                        emit_log("WARN", f"列表页抓取失败 {lp}: {http_status_label(status)}")
                        _record_fail(lp, http_status_label(status))
                        continue
                    # 解析/提取异常只让**本页**失败（`continue` 跳过），绝不放它冒出去把整轮 run
                    # 打成 error —— 与 `_fetch_window` 的消费兜底同口径，此处更早、消息更具体。
                    try:
                        _save_raw(lp, body)
                        urls, use_json = _list_extract(body, lp)
                    except Exception as e:
                        emit_log("WARN", f"列表页解析失败 {lp}: {type(e).__name__}: {str(e)[:160]}")
                        _record_fail(lp, _parse_fail_reason(e), extract=True)
                        continue
                    if not first_list_parsed:
                        first_list_parsed = True
                        # 首屏无产出信号：JSON 模式认任何形态（显式路径或探测到 JSON 体），HTML 模式沿用旧口径（仅显式 selector）
                        if not urls and (use_json or selector):
                            metrics.parse_fail(source_id, tenant_id, "list")
                    if stats is not None:
                        stats["list_total"] += 1
                        if urls:
                            stats["list_hit"] += 1
                    added = 0
                    for u, _txt in urls:
                        if u in seen:
                            continue
                        seen.add(u)
                        if incremental and u in baseline:
                            # 持续增量：该 detail 上一轮已抓过 → 本轮跳过（不占抓取/配额预算）
                            if stats is not None:
                                stats["seen_skipped"] += 1
                            continue
                        if len(collected) >= limit:
                            break
                        collected.append(u)
                        # 锚文本只在**真正收下**这一条时登记（跳过基线的那些不占名），且首个胜出
                        if (_txt or "").strip():
                            detail_titles.setdefault(u, _txt.strip())
                        added += 1
                    emit_log("INFO", f"列表页 {lp}: 抽到 {len(urls)} 个链接（新增 {added}）")
                    if body_pagination:
                        if added == 0:
                            break  # 无新链接 → 翻到底（无 total 的接口只能靠这个自然末信号）
                        # 同 URL 再入队一页：URL 恒定，页码在请求体里（下一轮 page_no += 1）。
                        # 预算门（fetched_pages < list_limit / collected < limit）在循环顶统一把守。
                        list_pages.append(lp)
                    elif is_url_pagination:
                        if added == 0:
                            break  # 无新链接 → 编号分页到底
                    elif css_pagination and body and fetched_pages < list_limit and len(collected) < limit:
                        # 「下一页」CSS 跟随：取本页第一个未处理过的 next 链接续链（追加队尾由 while 消费）。
                        # 中途页可能全是已见条目 → 不因 added==0 断链；无 next / 已处理 / 预算或产出到顶 → 本链自然结束。
                        nxt = next((u for u in extract_links(body, css_pagination, lp) if u not in seen_pages), None)
                        if nxt is not None and nxt not in list_pages:
                            list_pages.append(nxt)
            else:
                # CSS「下一页」跟随 / 静态多种子：窗口并发（除 {n} 外唯一合法列表形态）。
                # 单链 CSS 并发≈1（next 须本页消费后才知，天然串行）；多种子/静态页才出现 N 重叠。
                # 复用上方声明的 collected/seen/seen_pages/first_list_parsed —— 仅此形态走并发，
                # CSS next 由 consume（有序消费）补给 work，feed 每次 pop 队列当前候选，无死局。
                work: deque[str] = deque(list_pages)  # 此刻 list_pages = seeds（非 {n} 不做编号展开）
                planned: set[str] = set(list_pages)   # 已入队防重复（seen_pages 只记「已抓」，入队去重须另账）
                _lp_attempts = 0  # 整轮列表页发起预算（镜像串行 fetched_pages：发起即 +1，含会 404 的越末页）

                async def _lp_feed():
                    nonlocal _lp_attempts
                    while work:
                        lp = work.popleft()
                        if lp in seen_pages:
                            continue
                        seen_pages.add(lp)
                        if not await _may_fetch(lp):
                            continue
                        _lp_attempts += 1
                        return lp, None
                    return None

                def _lp_can_launch(pending: int) -> bool:
                    if cancel_event is not None and cancel_event.is_set():
                        raise CrawlCancelled()
                    if _quota_stopped():
                        return False
                    if budget is not None and pending >= budget:
                        return False  # 预算门：在飞页每页耗 1 配额，先让它们落定再放新页
                    return _lp_attempts < list_limit and len(collected) < limit

                def _lp_consume(lp, meta, status, body):
                    nonlocal first_list_parsed
                    if status == 0:
                        return False  # 配额哨兵（防御：预算门已挡超抓，仅并发边界可能触发）
                    if status in (404, 410) and lp not in seed_set:
                        # 非种子页 404/410 = 越过列表末尾 → 自然到底、不计失败、不断其它链。
                        emit_log("INFO", f"列表页 {lp}: {http_status_label(status)} —— 到达列表末尾，终止翻页")
                        return True
                    if status >= 400:
                        emit_log("WARN", f"列表页抓取失败 {lp}: {http_status_label(status)}")
                        _record_fail(lp, http_status_label(status))
                        return True
                    # 同串行路径：解析/提取异常只让本页失败并 `return True`（继续消费其余在飞页），
                    # 不放它冒出去把整轮 run 打成 error。
                    try:
                        _save_raw(lp, body)
                        urls, use_json = _list_extract(body, lp)
                    except Exception as e:
                        emit_log("WARN", f"列表页解析失败 {lp}: {type(e).__name__}: {str(e)[:160]}")
                        _record_fail(lp, _parse_fail_reason(e), extract=True)
                        return True
                    if not first_list_parsed:
                        first_list_parsed = True
                        if not urls and (use_json or selector):
                            metrics.parse_fail(source_id, tenant_id, "list")
                    if stats is not None:
                        stats["list_total"] += 1
                        if urls:
                            stats["list_hit"] += 1
                    added = 0
                    for u, _txt in urls:
                        if u in seen:
                            continue
                        seen.add(u)
                        if incremental and u in baseline:
                            if stats is not None:
                                stats["seen_skipped"] += 1
                            continue
                        if len(collected) >= limit:
                            break
                        collected.append(u)
                        # 锚文本只在**真正收下**这一条时登记（跳过基线的那些不占名），且首个胜出
                        if (_txt or "").strip():
                            detail_titles.setdefault(u, _txt.strip())
                        added += 1
                    emit_log("INFO", f"列表页 {lp}: 抽到 {len(urls)} 个链接（新增 {added}）")
                    if css_pagination and body and _lp_attempts < list_limit and len(collected) < limit:
                        # 「下一页」CSS 跟随：取本页第一个未处理过的 next 链接续链。中途页可能全是
                        # 已见条目 → 不因 added==0 断链；无 next / 已处理 / 预算或产出到顶 → 本链自然结束。
                        nxt = next((u for u in extract_links(body, css_pagination, lp) if u not in seen_pages), None)
                        if nxt is not None and nxt not in planned:
                            planned.add(nxt)
                            work.append(nxt)
                    return len(collected) < limit

                # POST 直连但请求体**无** `{n}`（接口一次返回全部条目）→ 走并发分支，请求形态由
                # 旁挂表逐 URL 给（只有种子是 POST，后续 CSS 跟随发现的页仍走默认 GET）。
                def _lp_request_of(u, _meta):
                    return post_req if (post_req is not None and u in seed_set) else None

                await _fetch_window("列表页", _lp_feed, _lp_consume, _lp_can_launch,
                                    request_of=_lp_request_of if post_req else None,
                                    render_of=_list_render_of if fetch_overridden else None,
                                    window=_window_for(_list_any_render) if fetch_overridden else None)
            detail_urls = collected
    
        elif src_type == "sitemap":
            for s in source.get("seeds") or []:
                if not await _may_fetch(s):
                    continue
                try:
                    status, body = await _get(s)
                except AntiCrawlBlocked:
                    raise  # 反爬终止信号：必须穿透
                except Exception as e:
                    emit_log("WARN", f"sitemap 抓取失败 {s}: {type(e).__name__}: {str(e)[:160]}")
                    _record_fail(s, _conn_fail_reason(e))
                    continue
                if status >= 400:
                    emit_log("WARN", f"sitemap 抓取失败 {s}: {http_status_label(status)}")
                    _record_fail(s, http_status_label(status))
                    continue
                _save_raw(s, body)
                # parse_sitemap 是惰性生成器：`if urls:` 恒真，须 peek 判「首个有 URL 的 seed」胜出。
                # islice 只物化 ≤limit 条（详情循环的上限），不落全量 URL 列表——超大 sitemap 内存有界。
                it = parse_sitemap(body)
                first = next(it, None)
                if first is None:
                    metrics.parse_fail(source_id, tenant_id, "sitemap")
                    if stats is not None:
                        stats["list_total"] += 1  # 已解析但无 URL，计一次「列表页解析」供漂移口径
                    continue  # 该 seed 无 URL → 试下一个 seed
                if stats is not None:
                    stats["list_total"] += 1
                    stats["list_hit"] += 1
                # 增量：边迭代边过滤已见 URL——若前 limit 条全已见，仍能取到后续新条目
                # （旧实现 islice(limit) 先物化前 N 条再让 detail 循环过滤，会永远够不到）。
                # 非增量保持「取满 limit 条」语义不变；_sm_seen 做 run 内去重（防重复排队）。
                detail_urls = []
                _sm_seen: set[str] = set()
                for u in itertools.chain([first], it):
                    if u in _sm_seen:
                        continue
                    _sm_seen.add(u)
                    if incremental and u in baseline:
                        if stats is not None:
                            stats["seen_skipped"] += 1
                        continue
                    detail_urls.append(u)
                    if len(detail_urls) >= limit:
                        break
                break  # 首个有 URL 的 sitemap 种子胜出
    
        elif src_type == "whole_site":
            # 整站递归：从种子主域 BFS 跟随站内链接，受 max_depth / max_pages / min_content_len 三重上限约束。
            # 产出=内容达阈值的页面；薄页面不产出但仍跟随其链接。
            crawl_cfg = source.get("crawl") if isinstance(source.get("crawl"), dict) else {}
            max_depth = min(_WS_MAX_DEPTH_CEIL,
                            max(1, _int(crawl_cfg.get("max_depth"), settings.crawl_whole_site_max_depth)))
            max_pages = min(_WS_MAX_PAGES_CEIL,
                            max(1, _int(crawl_cfg.get("max_pages"), settings.crawl_whole_site_max_pages)))
            min_content_len = max(1, _int(crawl_cfg.get("min_content_len"), settings.crawl_whole_site_min_content_len))
            # 解析（v0.58）：整站是「同域 BFS、不区分列表/详情」，逐页归属到某条种子需要为每个 URL 记
            # 根种子的 eff。多数整站源只有 1 条种子 → 直接用它的 eff（URL 规则可命中）。多种子且 eff
            # 不一致 → BFS 分不清页属哪条种子，保持 base 并 WARN（建议各栏目拆源），不做逐页归属。
            ws_eff = parse_cfg
            _seed_effs = [_resolve_parse_for(s.strip(), parse_cfg, rules)
                          for s in (source.get("seeds") or []) if (s or "").strip()]
            _distinct = [e for e in _seed_effs if e is not parse_cfg]
            if _distinct:
                if all(e is _distinct[0] or e == _distinct[0] for e in _distinct):
                    ws_eff = _distinct[0]
                else:
                    emit_log("WARN", "整站递归的多种子解析配置不同，无法逐页归属 → 本轮统一按源级解析"
                                     "（建议把不同栏目的整站拆成各自的源）")
            queue: deque[tuple[str, int]] = deque()
            for s in source.get("seeds") or []:
                s = (s or "").strip()
                if s and s not in seen_urls:
                    seen_urls.add(s)  # 入队即标记去重，杜绝同一 URL 重复排队
                    queue.append((s, 0))
            pages = 0  # 已抓页数（max_pages 预算，含全部种子与子页）
            emit_log("INFO", f"整站递归启动: 种子 {len(queue)} 个, 深度≤{max_depth}, 页数≤{max_pages}, 最小正文 {min_content_len}")

            async def _ws_feed():
                # BFS 队首弹取（种子/子链入队时已 seen_urls 去重）；robots/授权前门在此串行
                # （_may_fetch）——禁抓 URL 不进 fetcher.calls，且 robots.txt 不会重复首触。
                while queue:
                    url, depth = queue.popleft()
                    if not await _may_fetch(url):
                        continue
                    return url, depth
                return None

            def _ws_can_launch(pending: int) -> bool:
                if cancel_event is not None and cancel_event.is_set():
                    raise CrawlCancelled()
                if _quota_stopped():
                    return False
                if budget is not None and pending >= budget:
                    return False  # 预算门：在飞页每页耗 1 配额，先落定再放新页（配额超抓 = 0）
                # 产出上限（items 只被 consume 增）与页数预算（pages 只被 consume 增，在飞各 +1）
                return len(items) < limit and pages + pending < max_pages

            def _ws_consume(url, meta, status, body):
                nonlocal pages
                depth = meta
                if status == 0:
                    return False  # 配额哨兵（防御：预算门已挡超抓，仅并发边界可能触发）
                pages += 1  # 任何响应（含 4xx/5xx）都计一页；网络异常不进（driver 层已记失败）
                if status >= 400:
                    emit_log("WARN", f"整站抓取失败 {url}: {http_status_label(status)}")
                    _record_fail(url, http_status_label(status))
                    return True
                _save_raw(url, body)
                _capture_detail_sample(url, body)
                # 行为键随解析（v0.58，ws_eff = 种子 eff；无 URL 规则时 is parse_cfg → 逐字节同旧）
                ws_inc_content = ws_eff.get("include_content", True) is not False
                ws_inc_title = ws_eff.get("include_title", True) is not False
                if ws_inc_content:
                    text = extract_text(body, content_selector="")  # 整站模式取整页正文
                    is_content = bool((text or "").strip()) and len((text or "").strip()) >= min_content_len
                else:
                    # 正文关：不再按正文长度甄别内容页——每个抓到的站内页（含导航页）都产出一条
                    text = ""
                    is_content = True
                title = ""
                if ws_inc_title:
                    title, _tsrc = extract_title_ex(body, selector=(ws_eff.get("title_selector") or ""))
                    if _tsrc != "selector":
                        _note_title_miss(ws_eff, url)  # 选择器 0 命中 → 静默回退，显式告警
                if stats is not None:
                    stats["list_total"] += 1
                    if is_content:
                        stats["content_hit"] = stats.get("content_hit", 0) + 1
                if is_content:
                    _emit(url, text, title, _fields_from(body, ws_eff), content_on=ws_inc_content)
                if len(items) >= limit:
                    return False  # 产出上限到顶：停止扩展（在飞余量由 driver 取消）
                if depth >= max_depth:
                    emit_log("INFO", f"整站 [{pages}/{max_pages}] depth={depth} {url} content={len(text)}")
                    return True
                discovered = 0
                for link in extract_links(body, "a[href]", url):
                    if _is_asset_url(link):
                        continue  # 静态资源链接（jpg/css/pdf…）不跟随
                    if not _allowed(link):
                        continue  # 不越出授权域名（子域同判）
                    if blacklist and is_blacklisted_host(extract_host(link), blacklist):
                        continue  # 全局黑名单不跟随
                    if link in seen_urls:
                        continue
                    seen_urls.add(link)
                    queue.append((link, depth + 1))
                    discovered += 1
                # 命中率互斥：正文页只计 content_hit，薄页只按出链计 list_hit ——
                # 不再一页同时 +2（旧逻辑 list_total+1 且两处各 +1，整站命中率可 >100%）
                if stats is not None and not is_content:
                    stats["list_hit"] += 1 if discovered else 0
                emit_log("INFO", f"整站 [{pages}/{max_pages}] depth={depth} {url} content={len(text)} 发现链接 {discovered}")
                return True

            await _fetch_window("整站", _ws_feed, _ws_consume, _ws_can_launch,
                                render_of=_list_render_of if fetch_overridden else None,
                                window=_window_for(_list_any_render) if fetch_overridden else None)
    
        else:
            raise ValueError(f"不支持的采集源类型: {src_type}")
    
        # ── 2. 抓取详情页 → 提取文本 ──
        content_selector = (parse_cfg.get("content_selector") or "").strip()
        # 详情阶段是否计入命中统计：仅当有真实选择器信号（content_selector 或 api）。
        # 空 content_selector 的 list_page/single_page 整页兜底恒非空 → 不计，否则会掩蔽列表选择器漂移。
        count_content = bool(content_selector) or src_type == "api"
        processed = 0
        # 详情阶段并发：detail_urls 来自 single_page/api 种子 / list_page 收集 / sitemap。
        # 有序消费——seen_urls 去重、增量基线、parse_fail/detail_total/content_hit、_emit、processed
        # 全在 consume（发起顺序）执行，与串行字节级等价；失败（连接/HTTP≥400）不占 processed →
        # 与串行「试到 limit 条成功为止」一致、不超产。_get 内 cancel/quota/预算共享给全部在飞。
        _detail_idx = 0

        def _eff_of(u: str) -> dict:
            """详情页解析（按 URL 归属站点选）：`_detail_feed` 与 `_detail_consume` **共用同一判据**。

            两处各算各的就会分叉：feed 决定「要不要下载原件字节」，consume 决定「怎么写这一行」。
            v0.69 起正文开关不再参与**下载**与否（v0.70 与附件彻底解绑），但 `_eff_of` 的共用纪律
            仍要守 —— 文档页的 `include_title`/`include_content` 照样是两者（出不出行、落不落盘）
            都吃的键，各算各的迟早会分叉出一类「配了却不生效」的静默半失效。
            """
            return detail_parse.get(u) or _resolve_parse_for(u, parse_cfg, rules)

        def _can_fetch_doc_bytes() -> bool:
            """文档详情页能否走**原始字节**通道（v0.69）。三条同时满足才算能：

            - 站点开了「自动识别附件」—— 用户已定：**下载落盘由这个开关决定**，关着时只做到
              「不解码、不出乱码」，不产生任何下载；
            - 抓取器有 `fetch_bytes`（注入桩常没有 → 与附件功能的既有降级口径一致）；
            - `crawl_attachment_max_mb > 0`（**0 = 不允许下载附件**，是合法立场，不得 `or` 吞成 20）。

            **必须在这里判掉，不能让 `_get(raw=True)` 自己去撞**：那三条不满足时它返回 `(0, b"")`，
            而 `_detail_consume` 里 `status == 0` 是**配额哨兵 = 终止本阶段**的意思 —— 一份超限的
            PDF 会把后面几百页一起带走。这里判成 False → 该页照旧走文本路径（产物不再被使用）。
            """
            return (bool(source.get("auto_attachment"))
                    and getattr(fetcher, "fetch_bytes", None) is not None
                    and int(getattr(settings, "crawl_attachment_max_mb", 20) or 0) > 0)

        async def _detail_feed():
            # 候选按 detail_urls 原序：URL 去重 → seen_urls 登记 → robots/授权前门（镜像串行判定序）。
            nonlocal _detail_idx
            while _detail_idx < len(detail_urls):
                u = detail_urls[_detail_idx]
                _detail_idx += 1
                # 🆕 进度镜像（2026-09-28）：`_detail_idx` 是详情阶段的**唯一**投递计数，
                # 而 `_report_progress` 在**它被绑之前**就定义好了（见 `_detail_prog` 的注释）
                # ⇒ 每自增一次就同步进那个可变容器。⚠️ 全仓只有这一处 `_detail_idx += 1`，
                # 所以镜像点也只有一个，不会漂。
                _detail_prog["started"] = _detail_idx
                if u in seen_urls:
                    metrics.dedup_skip(source_id, tenant_id, "url")
                    continue
                seen_urls.add(u)
                if not await _may_fetch(u):
                    continue
                if _is_document_url(u):
                    # 详情页**自身**就是文档（v0.69）。两个键分工：
                    # `doc_page` 恒置 —— 消费侧据此不走任何 HTML 链路（解码只会得到乱码）；
                    # `doc_raw` 只在**真能取且真该取**字节时才置：判据全在 `_can_fetch_doc_bytes`
                    # （站点「自动识别附件」+ 抓取器能给字节 + 上限非 0）。**v0.70 起不再看正文开关**
                    # —— 附件与正文解绑，正文关只意味着「没有正文字段可合成」，不等于不要原件。
                    doc_raw = _can_fetch_doc_bytes()
                    return u, {"doc_page": True, "doc_raw": doc_raw}
                return u, None
            return None

        def _detail_can_launch(pending: int) -> bool:
            if processed + pending >= limit:
                return False  # 试到 limit 条成功即收（镜像串行循环顶 break，失败不占 processed）
            if cancel_event is not None and cancel_event.is_set():
                raise CrawlCancelled()
            if _quota_stopped():
                return False
            if budget is not None and pending >= budget:
                return False  # 预算门：在飞页每页耗 1 配额，先落定再放新页（配额超抓 = 0）
            return True

        async def _attachment_text_for(page_url: str, body: str, eff: dict,
                                       text: str, *, content_on: bool = True,
                                       name_hint: str = "") -> tuple[str, dict | None]:
            """正文以附件发布时：下载附件、抽文本、按 mode 合成，返回 `(新正文, 附件引用|None)`（v0.63）。

            **v0.70 起与正文开关解绑**（此前只在 `include_content` 分支内被调用）：下载/落盘由附件
            自己的开关决定（`attachment_selector` / 站点「自动识别附件」/ `attachment_mode`），
            `content_on=False` 只表示「没有正文字段可供合成」→ 归一成 `file_only`（照样下载落盘、
            零解析）。注意**没配任何附件开关的源仍然什么都不下**（`sel` 为空即早退）—— 解绑不会让
            谁莫名其妙开始下载。

            `name_hint`（v0.71）= **本页标题**，只用于给落盘原件起名（见 `_attachment_stem`）。调用方
            必须传，否则原件名回落成 URL 里的 `P0202….pdf` 这种编号。多个候选时同一个 hint 发给每一份
            （标题是页面的，不是某个候选的）。

            任何一环失败都**原样返回入参 text**（降级不中断：用户至少拿到标题+日期+文件名），
            但失败**不静默**：原因进 URL 样本（`_record_fail` 提取槽）+ `stats["attachments"]` 计数。

            第二个返回值 = 落盘原件的引用（`_save_attachment`），供 `_emit` 挂到 `_attach`、进而由
            `persist._build_rows` 提升成「附件文件」列。**下载成功即落盘**（哪怕文本抽不出 —— 扫描件
            正是这种），每页至多一个（合并正文的那个，否则首个下载成功的候选）。
            mode="file_only"（v0.66 只收原件）：落盘后**立即返回**，不解析、不并正文。
            试抓预览（preview）**不落盘**，但仍照常合成正文（file_only 档除外 —— 它本就不合成）。
            """
            sel = (eff.get("attachment_selector") or "").strip()
            if not sel and source.get("auto_attachment"):
                # 站点级「自动识别附件」：只认**正文容器**（复用 content_selector）。未配正文选择器
                # 则不生效 —— 用户已明确不要整页兜底（短页面/错误页里一个文档链接就会误判）。
                # 显式 attachment_selector 恒优先（上面那行命中则不落到这里）。
                sel = (eff.get("content_selector") or "").strip()
            if not sel:
                return text, None
            mode = eff.get("attachment_mode") or "fallback"
            if not content_on:
                # 正文关（v0.70）：不是「关掉附件特性」，而是「没有正文字段可供合成」—— 原件照下
                # 照落盘，只是不解析、不合并。归一成 file_only 档复用同一段下载逻辑（它本就不合成），
                # 于是不存在第二条「只下不并」的路径要各自维护。
                mode = "file_only"
            mc = eff.get("attachment_min_chars")
            # 归一层已保证 int；此处再兜一次（规则/装配等旁路来源不保证过归一化），**不当 0 处理**
            min_chars = mc if isinstance(mc, int) and not isinstance(mc, bool) and mc >= 0 else 200
            # 阈值 0 = 「恒用附件」（合法立场，前端下拉即此文案）：`len(x) < 0` 恒假，故 0 必须
            # **显式短路** —— 少了这一句，用户填 0 得到的是「永不触发」，与配置语义正好相反。
            short = min_chars == 0 or len((text or "").strip()) < min_chars
            # 只有 fallback（正文过短才用）会因正文够长而整体跳过；append 与 file_only（只收原件）
            # 恒进候选下载。**白名单式放宽**（列出「恒进」的档）而非写 `mode == "fallback"`：后者会让
            # 任何未知值从「按 fallback 跳过」变成「恒下载」，等于顺手改了一个没人要求的行为。
            if mode not in ("append", "file_only") and not short:
                return text, None  # fallback 且正文够长 → 连候选都不抽（零成本，且不动用户真正文）
            cands = attachment_candidates(body, sel, page_url)
            if not cands:
                # 两个来源都空才叫「未命中」：选择器命不中、内嵌 JS 数组里也没有（文案里点明
                # 第二来源，否则用户照日志去改选择器，改到天亮也没用 —— 链接压根不在 DOM 里）。
                emit_log("WARN", f"附件选择器未命中可解析的文档链接（内嵌 JS 数组里也没有）：{sel}（{page_url}）")
                if stats is not None:
                    _tally_attachment(stats, "failed")
                _record_fail(page_url, "附件选择器未命中可解析的文档链接", extract=True)
                return text, None
            ocr = bool(getattr(settings, "crawl_attachment_ocr", False))
            saved_ref: dict | None = None
            for att_url, att_name in cands[:_ATTACHMENT_MAX_TRIES]:
                # 授权域自己判（`_may_fetch` 里那句「跳过：不在授权域名内」太泛，用户联想不到
                # 是附件的问题）：附件常挂在**另一个域**的 CDN/OSS 上（河南的 PDF 在
                # oss.henan.gov.cn，主站在 hnga.henan.gov.cn），这是预期内最可能踩的一条。
                if not _allowed(att_url):
                    emit_log("WARN", f"附件不在授权域名内，跳过 {att_url} —— 如需下载，请把该域加入"
                                     f"本站「附加授权域」（{page_url}）")
                    if stats is not None:
                        _tally_attachment(stats, "skipped_scope")
                    _record_fail(page_url, "附件不在授权域名内", extract=True)
                    continue
                if not await _may_fetch(att_url):
                    # 黑名单 / robots：`_may_fetch` 已各自打日志与样本，这里只记账
                    if stats is not None:
                        _tally_attachment(stats, "failed")
                    continue
                status, raw = await _get(att_url, raw=True)
                if status == 0:
                    # 不可用/超限/配额/桩无 fetch_bytes：原因都在 `_get` 里已说明，这里不再重复刷屏
                    if stats is not None:
                        _tally_attachment(stats, "failed")
                    continue
                if status >= 400:
                    emit_log("WARN", f"附件抓取失败 {att_url}: {http_status_label(status)}")
                    if stats is not None:
                        _tally_attachment(stats, "failed")
                    _record_fail(page_url, f"附件 {http_status_label(status)}", extract=True)
                    continue
                ext = attachment_ext_effective(att_url, raw or b"")
                if not ext:
                    emit_log("WARN", f"附件类型无法识别（既无文档后缀也无已知魔数），跳过 {att_url}")
                    if stats is not None:
                        _tally_attachment(stats, "failed")
                    _record_fail(page_url, "附件类型无法识别", extract=True)
                    continue
                if saved_ref is None and not preview:
                    # 下载成功即落盘（与「文本能否抽出」无关）：扫描件抽不出文字，但原件本身对
                    # 用户仍有价值，导出时随表交付。preview 不落盘（同 `_save_raw` 的早退纪律）。
                    # 名字优先级（v0.72）：JS 数组给的**文档自己的名字** > 调用方给的页面标题。
                    # 选择器来的候选 `att_name` 恒空（锚文本是「下载」那类，见 attachment_candidates）。
                    saved_ref = _save_attachment(att_url, raw or b"", att_name or name_hint)
                if mode == "file_only":
                    # 只收原件（v0.66）：这一档用户明确不要附件文本，故**连解析都不做** —— 解析是纯
                    # 开销（开了 OCR 的站点单份可到 45 秒），而它的产物在这里没人要。原件已在上一行
                    # 落盘，正文原样返回（= HTML 抽取结果，用户要的「正文不动」）。
                    # preview 不落盘（saved_ref 恒 None），此处照常早退 —— 表现为「正文没被替换」。
                    emit_log("INFO", f"只收原件（不并入正文）：{att_url}")
                    return text, saved_ref
                try:
                    # ⚠️ 必须走工作线程：doc_parser 是同步重活（PyMuPDF 最多翻 50 页、`.doc` 会
                    # 起 LibreOffice 子进程、OCR 纯 CPU）——直接在协程里调会把整个事件循环堵死，
                    # `_fetch_window` 里在飞的请求、限速器、取消检查会一起停摆（用户按「终止」没反应）。
                    att_text = await asyncio.to_thread(parse_attachment_text, att_url, raw, ocr=ocr)
                except Exception as e:
                    emit_log("WARN", f"附件解析失败 {att_url}: {type(e).__name__}: {str(e)[:120]}")
                    if stats is not None:
                        _tally_attachment(stats, "failed")
                    _record_fail(page_url, f"附件解析失败:{type(e).__name__}", extract=True)
                    continue
                if not (att_text or "").strip():
                    hint = "（PDF 无文字层，扫描件需开 OCR）" if ext == "pdf" else ""
                    emit_log("WARN", f"附件未提取到文本{hint}，跳过 {att_url}")
                    if stats is not None:
                        _tally_attachment(stats, "failed")
                    _record_fail(page_url, f"附件未提取到文本{hint}", extract=True)
                    continue
                if stats is not None:
                    _tally_attachment(stats, "parsed")
                why = ("按 append 模式" if mode == "append"
                       else f"正文过短（{len((text or '').strip())} 字 < 阈值 {min_chars}）" if min_chars
                       else "阈值 0（恒用附件）")
                emit_log("INFO", f"{why}，并入附件正文：{att_url}")
                return attachment_merge_text(text, att_text, mode), saved_ref
            # 候选都走完了仍没文本：原件若已落盘（扫描件）照常返回引用 —— 导出的「附件文件」
            # 列仍有值，正文回落 HTML 抽取结果（用户至少拿到标题+日期+文件名）。
            _record_fail(page_url, "附件正文未提取到（候选均不可用）", extract=True)
            return text, saved_ref

        async def _detail_consume(u, meta, status, body):
            nonlocal processed
            # v0.69：本页 URL **自身**就是一份文档（由 `_detail_feed` 标注）。`doc_raw` 为真时
            # `body` 是原始 bytes —— 走 raw 通道，压根没解码过，故不存在乱码。
            # v0.84 兜底：URL 判不出来（`/detail?id=7` 直接吐 PDF）时，靠解码后头几个字节的魔数
            # 收口 —— 否则这页会被当成 HTML，把整份 PDF 的乱码当正文落库（run 210 的 148MB 快照）。
            # 兜底命中时 `meta` 仍是 None ⟹ `doc_raw` 为假 ⟹ body 是 str ⟹ 走「未下载原件」那支，
            # 产出 0 行 + 一条 WARN，与「开关关着」的既有语义逐字一致。
            is_doc = (bool(isinstance(meta, dict) and meta.get("doc_page"))
                      or _decoded_looks_like_document(body))
            if status == 0:
                if is_doc and not _quota_stopped():
                    # 文档页取不到原件字节（超限 / 黑名单 / 下载被禁）：**跳过这一页继续**，
                    # 不沿用下面那句「终止本阶段」—— 那会让一份 30MB 的 PDF 把它后面几百份
                    # 一起带走（HTML 页维持原语义，那条路径没有这种单文件风险）。
                    # 配额跑满仍返回 False：循环顶本来就不再发起，终止语义与历史一致。
                    emit_log("WARN", f"详情页为文档，原件未取到（超限/被拦/不可用），跳过 {u}")
                    _record_fail(u, "详情页为文档，原件未取到", extract=True)
                    return True
                return False  # 配额哨兵（防御：预算门已挡超抓，仅并发边界可能触发）
            if processed >= limit:
                return False  # 在飞余量不超发
            if status >= 400:
                emit_log("WARN", f"详情页 {u}: {http_status_label(status)}")
                _record_fail(u, http_status_label(status))
                return True
            if is_doc:
                # ── 详情页**自身**就是文档（v0.69）──
                # 这一页没有任何 HTML 可解析，解码只会得到一段乱码。故整条 HTML 链路**一概不走**：
                # 不存原始 HTML（乱码没有回放价值）、不取详情样本、不抽正文、不跑标题选择器与自定义
                # 字段（没有 DOM 可取）。原件按附件落盘 —— 正文列**刻意留空**（这页本来就没有网页
                # 正文），由 `_emit` 把 `_attach` 提升成「附件文件」列，随导出交付。
                eff_doc = _eff_of(u)
                if preview:
                    _note_parse_used(stats, u, "detail", parse_cfg, eff_doc,
                                     _match_rule_for(u, rules), parse_prov)
                extract_miss = False
                content_on = eff_doc.get("include_content", True) is not False
                # 标题先算（v0.71）：它既是这一行的标题，又是落盘原件的名字（name_hint）。没有 DOM，
                # 故有三档来源，**由具体到泛化**：
                #   1. `detail_titles`（v0.71）= 列表页那条链接的**锚文本** —— 最常见也最有用的一档，
                #      政务列表写的是「关于印发XX管理办法的通知」，而内容协商来的文件名是 `P0202….pdf`；
                #   2. `_doc_title_from_url` = URL 末段文件名（去掉后缀）；
                #   3. 空 —— `include_title` 关掉时（与 HTML 页同口径：关掉标题就整段不取）。
                title = ""
                if eff_doc.get("include_title", True) is not False:
                    title = (detail_titles.get(u) or "").strip() or _doc_title_from_url(u)
                attach = None
                # v0.70：下载/落盘**不再看正文开关**（附件与正文解绑）—— 唯一的判据是
                # `_detail_feed` 的 doc_raw。正文关时下面照常收原件，只是没有正文字段可合成。
                # `isinstance(body, bytes)` 就是「这次真的走了 raw 通道」的地面真值
                # （`doc_raw` 已把「不下载」的三种情形挡在前面）。
                if isinstance(body, bytes):
                    # 预览**不落盘**：`_save_attachment` 自己没有 preview 判断，
                    # 闸门一律在调用方（同 `_raw` / `_attachment_text_for` 的早退纪律）。
                    if preview:
                        emit_log("INFO", f"详情页为文档（预览不落盘）：{title or _doc_title_from_url(u)}")
                    else:
                        # hint 传计算好的 title，**不是** `_doc_title_from_url(u)`：列表锚文本才是用户
                        # 认得出的名字。`include_title=False` 时 title 为空 → `_save_attachment` 自己
                        # 回落 URL 末段（落盘名不该被「要不要标题列」这个展示开关左右）。
                        attach = _save_attachment(u, body, title)
                        if attach is not None:
                            emit_log("INFO", f"详情页为文档，已收原件：{attach['name']}")
                        else:
                            # 落盘失败只由 `_save_attachment` 内部 WARN 过；这里补记账 +
                            # 不入基线（下轮重抓，与正文提取失败同口径）
                            _record_fail(u, "详情页为文档，原件落盘失败", extract=True)
                            extract_miss = True
                else:
                    # doc_raw 为假：没开「自动识别附件」/ crawl_attachment_max_mb=0 / 抓取器无
                    # fetch_bytes。**不下载**（下载落盘由那个开关决定），但仍要
                    # 留下痕迹解释「这一页为什么没有产出」——否则用户只看到行数对不上。
                    emit_log("WARN", f"详情页为文档，未下载原件"
                                     f"（未开「自动识别附件」或附件下载被禁）：{u}")
                    _record_fail(u, "详情页为文档，原件未下载", extract=True)
                    extract_miss = True
                # **不计** detail_total / content_hit：正文留空是设计而非提取失败（没有选择器该
                # 背这个锅），也不该白送命中率。`miss_detail = detail_total - content_hit` 因此
                # 不受污染，run 的 partial 判定不变。
                #
                # 出不出行：正文关 → 照常出一行空正文（与 HTML 页逐字同；原件此时**照收**，见上）；
                # 预览 → 出行（只是不落盘，不出的话试抓面板显示 0 条，用户会以为配坏了）；
                # 正式 run + 没原件 = 「附件开关关着 / 下载被禁」→ **不出行**（用户已定）。
                if content_on is False or attach is not None or preview:
                    _emit(u, "", title, None, content_on=content_on, attach=attach, doc_page=True)
                processed += 1
                if incremental and seen_out is not None and not extract_miss:
                    seen_out.append(u)
                    if stats is not None:
                        stats["seen_new"] += 1
                emit_log("INFO", f"详情 {processed}/{len(detail_urls)}: {u} 文档页"
                                 + (f" 原件={attach['name']}" if attach else " 无原件"))
                return True
            _save_raw(u, body)
            _capture_detail_sample(u, body)
            # 持续增量基线**改到本函数末尾**才写（2026-09-10）：只有「抓取 + 提取都成功」的 URL
            # 才配入基线。此前抓到（HTTP<400）即入基线，于是正文选择器写坏时 —— 页抓到了、正文 0
            # 命中 → _emit 丢弃该行（产出 0 条）→ 但 URL 已入基线 → **下轮永久跳过，再不自愈**，
            # 用户只看到状态变 partial/empty 却不知道这批 URL 已被判死刑。抓取层失败（上面
            # status>=400 / 连接异常）本来就在 return 前不入基线，故不受影响、下轮照常重试。
            # 代价：选择器坏掉期间每轮都会重抓这批 URL（这正是期望行为 —— 改好选择器即自动补齐）。
            extract_miss = False
            # v0.49：详情按 URL 归属站点选解析（parse_rules 命中 → base ∪ rule；无规则 → eff==parse_cfg，
            # 下述正文/标题/字段行为与单一全局配置逐字节一致）。正文/标题/自定义字段随归属站点解析走。
            # 优先用**发现它的那条种子**的解析（detail_parse，v0.58；规则分支的详情页在此继承列表侧
            # 的 eff）；未登记（无 URL 规则的源）→ 回落按详情 URL host 解析 = 既有行为逐字节不变。
            eff = detail_parse.get(u) or _resolve_parse_for(u, parse_cfg, rules)
            if preview:  # 试抓诊断：本详情页的正文/标题来自站点规则还是源级（正式 run 不记）
                _note_parse_used(stats, u, "detail", parse_cfg, eff, _match_rule_for(u, rules), parse_prov)
            eff_cs = (eff.get("content_selector") or "").strip()
            # 行为键随解析（v0.58）：该页 eff 没声明 include_* 时回退 True（与源级缺省 `is not False` 同义）；
            # 无 URL 规则时 eff is parse_cfg → 与旧行为逐字节一致。
            content_on = eff.get("include_content", True) is not False
            if content_on:
                if src_type == "api":
                    text = api_to_text(body)
                else:
                    text = extract_text(body, content_selector=eff_cs)
            else:
                # 正文关：整页正文不提取、也不计入 detail/content 命中（内容阶段整个关掉，
                # drift 命中率只反映真实还在工作的列表/URL 发现阶段）；每页照常 _emit 出一行
                text = ""
            # 附件（v0.63；**v0.70 起移出 `include_content` 分支**）：本页正文以 PDF 等附件发布时
            # 下载附件、抽文本并入。解绑的理由：附件与正文本是两件事 —— 「取材」档明写「只下载原件，
            # 不并入正文」，可正文勾一取消却连原件都不下，两个方向相反的操作通向同一结果，用户没法
            # 理解。现在下载/落盘只由附件自己的开关决定，`content_on=False` 只让 `_attachment_text_for`
            # 归一成「只下不并」（没有正文字段可供合成）。**没配任何附件开关的源仍然什么都不下**
            # （选择器为空即早退）—— 解绑不会让谁莫名其妙开始下载。
            # 标题**提前到附件之前**（v0.71）：它现在还是落盘原件的名字（name_hint），附件下载在下一行
            # 就要用。以前放后面只是读取顺序，没有依赖；挪到前面行为不变（`_fields_from` / `_emit` 都还在
            # 它之后）。注意仍按**该页 eff** 取（行为键随解析，v0.58），与正文同一口径。
            title = ""
            if eff.get("include_title", True) is not False:
                title, _tsrc = extract_title_ex(body, selector=(eff.get("title_selector") or ""))
                if _tsrc != "selector":
                    _note_title_miss(eff, u)  # 选择器 0 命中 → 静默回退，显式告警（按归属站点口径 eff）
            text, _attach = await _attachment_text_for(u, body, eff, text, content_on=content_on,
                                                       name_hint=title)
            if content_on:
                # 详情命中统计口径：base 有真实信号（content_selector/api）恒计；否则仅当该页归属规则
                # 命中非空正文选择器才算 —— 空选择器整页兜底恒非空 → 不计，防掩蔽列表选择器漂移。
                count_this = count_content or bool(eff_cs)
                if count_this and not (text or "").strip():
                    metrics.parse_fail(source_id, tenant_id, "detail")
                    # 提取失败也进 URL 样本：否则「部分采集 / 部分页面未提取到内容」在 UI 上
                    # 只有 `miss_detail` 计数、没有清单，用户无从知道是哪几条（此前只有抓取
                    # 层面的失败才有 URL 可看）。`count_this` 为假（正文开关关掉）时不记。
                    _record_fail(u, "正文未提取到（内容选择器未命中）", extract=True)
                    extract_miss = True  # 该行会被 _emit 丢弃（正文空 → 产出 0 条）→ 本轮不入增量基线
                if stats is not None and count_this:
                    stats["detail_total"] += 1
                    if (text or "").strip():
                        stats["content_hit"] += 1
            # content_on 随该页 eff（行为键随解析）：eff 关正文时仍产出空正文行，不在 _emit 里被丢弃
            _emit(u, text, title, _fields_from(body, eff),
                  content_on=content_on, attach=_attach)
            processed += 1
            # 增量基线写点（见函数开头）：提取层 miss 的 URL 不入基线 → 下轮重抓
            if incremental and seen_out is not None and not extract_miss:
                seen_out.append(u)
                if stats is not None:
                    stats["seen_new"] += 1
            emit_log("INFO", f"详情 {processed}/{len(detail_urls)}: {u} content={len(text)}")
            return True

        # 🆕 进度分母（2026-09-28）：**详情阶段开始的这一刻**才定得下来 —— 在此之前
        # `detail_urls` 还在被枚举追加（列表页翻页 / sitemap / 整站递归的 `while queue`），
        # 那一刻给出的「百分比」会因为分母增长而**倒退**。定在这里之后它不再变：
        # 详情阶段自己不会往 `detail_urls` 里追加（全仓 `detail_urls.append` 只出现在上面
        # 那几个枚举分支里）。⚠️ 若为空列表 → `total` 保持 0 → 界面显示不定条（如实）。
        _detail_prog["total"] = len(detail_urls)
        # 详情阶段：「仅列表页渲染」时强制静态 + 拿回并发窗口（见 _window_for）。
        # 默认（render_scope="all"）两者恒等于实例口径 → 行为与历史逐字节一致。
        await _fetch_window("详情页", _detail_feed, _detail_consume, _detail_can_launch,
                            render=detail_render_override,
                            window=_window_for(_detail_any_render if fetch_overridden
                                               else detail_render),
                            render_of=_detail_render_of if fetch_overridden else None)
    
        emit_log("INFO", f"爬取完成: 源={source.get('id')} 产出 {len(items)} 条")
        if stats is not None and stats.get("quota_hit"):
            emit_log("WARN", "每日抓取配额已用尽，本轮在配额边界提前停止")
        if items:
            metrics.mark_success(source_id, tenant_id)  # 数据新鲜度：只有产出才刷新时间戳
        try:
            removed = await cleanup_expired_raw(raw_dir, retention_days=int(source.get("raw_retention_days") or 7))
            if removed:
                emit_log("INFO", f"原始 HTML 清理: 移除 {removed} 个超期日期目录")
        except Exception as e:
            emit_log("WARN", f"原始 HTML 清理失败: {e}")
        try:
            # 附件原件 TTL：与原始 HTML 同口径（只吃 TTL、不随删任务级联 —— 附件跨 run/跨源共享）。
            # **显式读** crawl_attach_ttl_days，**不得 `or 7`** —— 0 是合法值「不清理」。
            removed = await cleanup_expired_attach(
                attach_dir, retention_days=int(getattr(settings, "crawl_attach_ttl_days", 7)))
            if removed:
                emit_log("INFO", f"附件原件清理: 移除 {removed} 个超期日期目录")
        except Exception as e:
            emit_log("WARN", f"附件原件清理失败: {e}")
        return items
    except CrawlCancelled as e:
        # v0.50 手动终止保留部分：终止前已 _emit 的 items 挂到异常上由 runner 落库，
        # 让「中途终结的任务也能看到已成功的部分」。只在抓取阶段后抛（items 必已绑定）。
        e.items = items
        raise
    except Exception as e:
        # v0.50 中途报错同理：阶段抓取异常抛上来时 items 已含已抓部分 → 挂上由 runner 落库；
        # 若为空（建抓取器早期异常/未抓到任何页），runner 侧同样保底不落空库。
        e.items = items
        raise
    finally:
        if own_fetcher:
            # P3 诊断信号：请求了渲染但实际降级 httpx（预览 0 命中归因 render_degraded 用）
            # v0.88：实例级 render 关、但入口链接覆盖打开了渲染时，也得记 —— 判据改成
            # 「实例要渲染 **或** 本次真的发起过渲染页」（stats.render_used 在发起处置位）。
            if (render or (stats or {}).get("render_used")
                    or _fetch_override_declared) and getattr(fetcher, "render_degraded", False):
                if stats is not None:
                    stats["render_degraded"] = True
                # 补一条过程日志（此前只在 python logger 打 WARN，预览面板看不到）：
                # 环境未装 playwright → 本次退回静态，动态页只会抓到空壳源码
                emit_log("WARN", "浏览器渲染降级：playwright 不可用，已退回静态抓取（JS 动态页将只拿到空壳源码，选择器必 0 命中）")
            close = getattr(fetcher, "close", None)
            if close is not None:
                try:
                    await close()
                except Exception as e:
                    emit_log("WARN", f"抓取器关闭失败: {type(e).__name__}: {str(e)[:160]}")
