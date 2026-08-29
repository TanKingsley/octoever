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
import logging
import shutil
import time
from datetime import datetime
from pathlib import Path

from ..config import settings
from . import metrics
from .fetcher import CrawlFetcher
from .parser import api_to_text, extract_links, extract_text, extract_title, parse_sitemap
from .robots import RobotsChecker, domain_of
from .security import extract_host, host_in_allowed, is_blacklisted_host, load_domain_blacklist

logger = logging.getLogger(__name__)


class CrawlCancelled(Exception):
    """手动终止任务：stop 端点置位 cancel_event，run_crawl 在抓取边界检查并抛出。

    与普通抓取失败区分 —— runner 捕获后按 status=cancelled 回写，而非 error。
    """


_UA_DEFAULT = "OctoEverDataBot/1.0 (+contact@octoever.local)"
_MAX_LIST_PAGES = 5      # 单种子分页抓取上限
_MAX_DETAILS = 200       # 单次运行详情页抓取上限（fetch_limit 默认值）
_RAW_MAX_BYTES = 2 * 1024 * 1024  # 原始 HTML 单文件上限 2MB


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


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
    fetch_limit: int | None = None,
    rate_per_min: float | None = None,
    stats: dict | None = None,
    preview: bool = False,
    cancel_event: asyncio.Event | None = None,
    fetch_budget: int | None = None,
) -> list[dict]:
    """执行一次采集，返回 `[{ref, content, _crawled_at, _url, _title}, ...]`。

    - `tenant_id`：**必填**（无默认），决定原始 HTML 落盘目录与指标标签；调用方必须显式传入。
    - `fetcher`：注入抓取器（`fetch(url) -> (status, body)`），测试用桩；默认 httpx。
    - `raw_root`：原始 HTML 根目录；默认 `data/{tenant}/crawl_raw`（测试注入临时目录）。
    - `fetch_limit`：详情页抓取上限；`rate_per_min`：覆盖源的限速（测试设 0 免等）。
    - `stats`：可选 dict，就地填充命中统计 `{list_total, list_hit, detail_total, content_hit}`，
      供漂移检测（drift.record_run）消费；不传则跳过统计。
    - `preview`：试抓预览 —— 跳过「已批准且启用」门槛、不写原始 HTML，其余抓取/解析逻辑完全一致。
    - `cancel_event`：可选终止信号（手动终止任务）。置位后 run_crawl 在抓取边界抛出
      `CrawlCancelled`，runner 捕获后按 status=cancelled 回写。
    """
    emit_log = emit_log or (lambda level, msg: None)
    if stats is not None:
        for _k in ("list_total", "list_hit", "detail_total", "content_hit"):
            stats.setdefault(_k, 0)
        stats.setdefault("failed_urls", [])  # [{url, reason}] 失败 URL 样本（≤20 条）

    def _record_fail(url: str, reason: str) -> None:
        """失败 URL 样本收集：仅统计抓取层面的失败（连接错误/HTTP 错误），跳过类不算。"""
        if stats is None:
            return
        arr = stats["failed_urls"]
        if len(arr) < 20:
            arr.append({"url": url, "reason": reason})

    status = source.get("status")
    if not preview and (status != "approved" or not source.get("enabled")):
        raise ValueError(f"采集源未启用或未批准（status={status}, enabled={source.get('enabled')}）")

    source_id = source.get("id") or "cs_unknown"

    fetch_cfg = source.get("fetch") or {}
    ua = (source.get("user_agent") or _UA_DEFAULT).strip()
    timeout = float(fetch_cfg.get("timeout", 15) or 15)
    retry = int(fetch_cfg.get("retry", 2) or 2)
    proxy = (fetch_cfg.get("proxy") or "").strip()
    rate = rate_per_min if rate_per_min is not None else float(fetch_cfg.get("rate_per_min", 30) or 30)
    limit = max(1, int(fetch_limit or _MAX_DETAILS))
    allowed = [d for d in source.get("allowed_domains") or [] if d]
    blacklist = load_domain_blacklist()  # 全局域名黑名单：任何源、任何 URL 都不可越界
    # 每日抓取配额预算：None=不限；>0=当日剩余可抓页数（_get 每次扣减，跑满优雅停止）
    budget = fetch_budget if fetch_budget is None else max(0, int(fetch_budget))

    # P2-② 反爬（全部可配置、默认关闭）：代理池 / 静态 Cookie / 表单自动登录 / 可选 JS 渲染
    proxies = [p for p in (fetch_cfg.get("proxies") or []) if isinstance(p, str) and p.strip()]
    if not proxies and proxy:
        proxies = [proxy]
    cookies = fetch_cfg.get("cookies") if isinstance(fetch_cfg.get("cookies"), dict) else None
    login = fetch_cfg.get("login") if isinstance(fetch_cfg.get("login"), dict) else None
    render = (fetch_cfg.get("render") or "").strip()
    headers = fetch_cfg.get("headers") if isinstance(fetch_cfg.get("headers"), dict) else None
    if login:
        emit_log("WARN", "登录态启用：登录凭据以明文存于采集源配置（meta 库），请知悉合规风险")

    own_fetcher = fetcher is None
    fetcher = fetcher or CrawlFetcher(user_agent=ua, timeout=timeout, retries=retry, proxy=proxy,
                                      proxies=proxies, cookies=cookies, login=login, render=render,
                                      headers=headers)
    checker = None
    if source.get("respect_robots", True):
        checker = RobotsChecker(fetcher=fetcher, user_agent=ua, timeout=timeout)
    raw_dir = Path(raw_root or _default_raw_root(tenant_id)) / source_id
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

    async def _get(url: str) -> tuple[int, str]:
        await rate_limiter.wait()
        if cancel_event is not None and cancel_event.is_set():
            raise CrawlCancelled()
        if _quota_stopped():
            # 配额跑满：不再发起请求（防御：正常路径循环顶已 break），返回空体
            return 0, ""
        nonlocal budget
        if budget is not None:
            budget -= 1
        try:
            status, body = await fetcher.fetch(url)
        except Exception:
            metrics.fetch(source_id, tenant_id, "error")
            raise
        outcome = "ok" if status < 400 else ("http_4xx" if status < 500 else "http_5xx")
        metrics.fetch(source_id, tenant_id, outcome)
        if stats is not None:
            stats["fetched"] = stats.get("fetched", 0) + 1  # 抓取计数（含列表页与详情页）
        return status, body

    def _save_raw(url: str, body: str) -> None:
        if preview:
            return  # 试抓预览不写原始 HTML
        try:
            day = raw_dir / datetime.now().strftime("%Y-%m-%d")
            day.mkdir(parents=True, exist_ok=True)
            (day / f"{_url_hash(url)}.html").write_text(body[:_RAW_MAX_BYTES], encoding="utf-8")
        except Exception as e:
            emit_log("WARN", f"原始 HTML 保存失败 {url}: {e}")

    def _allowed(url: str) -> bool:
        return not allowed or host_in_allowed(domain_of(url), allowed)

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

    items: list[dict] = []
    seen_urls: set[str] = set()
    seen_content: set[str] = set()

    def _emit(url: str, text: str, title: str = "") -> None:
        text = (text or "").strip()
        if not text:
            return
        h = hashlib.sha1(text.encode("utf-8")).hexdigest()
        if h in seen_content:
            metrics.dedup_skip(source_id, tenant_id, "content")
            emit_log("INFO", f"内容去重跳过 {url}")
            return
        seen_content.add(h)
        items.append({
            "ref": f"crawl:{url}",
            "content": text,
            "_crawled_at": _now_iso(),
            "_url": url,
            "_title": title,
        })
        metrics.item_produced(source_id, tenant_id)

    # ── 1. 收集详情页 URL ──
    src_type = source.get("type")
    parse_cfg = source.get("parse") or {}
    detail_urls: list[str] = []

    if src_type in ("single_page", "api"):
        detail_urls = [s for s in source.get("seeds") or [] if s]

    elif src_type == "list_page":
        selector = (parse_cfg.get("selector") or "").strip()
        pagination = (parse_cfg.get("pagination") or "").strip()
        seeds = [s for s in source.get("seeds") or [] if s]
        list_pages: list[str] = list(seeds)
        if pagination and "{n}" in pagination:
            for s in seeds:
                for n in range(2, _MAX_LIST_PAGES + 1):
                    if pagination.startswith(("http://", "https://")):
                        list_pages.append(pagination.replace("{n}", str(n)))
                    else:
                        list_pages.append(s.rstrip("/") + pagination.replace("{n}", str(n)))

        collected: list[str] = []
        seen: set[str] = set()
        first_list_parsed = False  # 只计首个成功抓取页：首屏选择器全不中=改版强信号（分页末尾空页是正常终止）
        for lp in list_pages:
            if len(collected) >= limit:
                break
            if cancel_event is not None and cancel_event.is_set():
                raise CrawlCancelled()
            if _quota_stopped():
                break  # 配额跑满：停止本轮抓取，已抓部分照常产出
            if not await _may_fetch(lp):
                continue
            status, body = await _get(lp)
            if status >= 400:
                emit_log("WARN", f"列表页抓取失败 {lp}: HTTP {status}")
                _record_fail(lp, f"HTTP {status}")
                continue
            _save_raw(lp, body)
            urls = extract_links(body, selector, lp)
            if not first_list_parsed:
                first_list_parsed = True
                if selector and not urls:
                    metrics.parse_fail(source_id, tenant_id, "list")
            if stats is not None:
                stats["list_total"] += 1
                if urls:
                    stats["list_hit"] += 1
            added = 0
            for u in urls:
                if u in seen:
                    continue
                seen.add(u)
                if len(collected) >= limit:
                    break
                collected.append(u)
                added += 1
            emit_log("INFO", f"列表页 {lp}: 抽到 {len(urls)} 个链接（新增 {added}）")
            if added == 0:
                break  # 无新链接 → 分页到底
        detail_urls = collected

    elif src_type == "sitemap":
        for s in source.get("seeds") or []:
            if not await _may_fetch(s):
                continue
            status, body = await _get(s)
            if status >= 400:
                emit_log("WARN", f"sitemap 抓取失败 {s}: HTTP {status}")
                _record_fail(s, f"HTTP {status}")
                continue
            _save_raw(s, body)
            detail_urls = [u for u in parse_sitemap(body)]
            if not detail_urls:
                metrics.parse_fail(source_id, tenant_id, "sitemap")
            if stats is not None:
                stats["list_total"] += 1
                if detail_urls:
                    stats["list_hit"] += 1
            break  # 只解析第一个 sitemap 种子

    else:
        raise ValueError(f"不支持的采集源类型: {src_type}")

    # ── 2. 抓取详情页 → 提取文本 ──
    content_selector = (parse_cfg.get("content_selector") or "").strip()
    # 详情阶段是否计入命中统计：仅当有真实选择器信号（content_selector 或 api）。
    # 空 content_selector 的 list_page/single_page 整页兜底恒非空 → 不计，否则会掩蔽列表选择器漂移。
    count_content = bool(content_selector) or src_type == "api"
    processed = 0
    for u in detail_urls:
        if processed >= limit:
            break
        if cancel_event is not None and cancel_event.is_set():
            raise CrawlCancelled()
        if _quota_stopped():
            break  # 配额跑满：停止抓取，已抓部分照常产出
        if u in seen_urls:
            metrics.dedup_skip(source_id, tenant_id, "url")
            continue
        seen_urls.add(u)
        if not await _may_fetch(u):
            continue
        try:
            status, body = await _get(u)
        except CrawlCancelled:
            raise
        except Exception as e:
            emit_log("WARN", f"详情页抓取失败 {u}: {type(e).__name__}")
            _record_fail(u, f"连接失败: {type(e).__name__}")
            continue
        if status >= 400:
            emit_log("WARN", f"详情页 {u}: HTTP {status}")
            _record_fail(u, f"HTTP {status}")
            continue
        _save_raw(u, body)
        if src_type == "api":
            text = api_to_text(body)
        else:
            text = extract_text(body, content_selector=content_selector)
        if count_content and not (text or "").strip():
            metrics.parse_fail(source_id, tenant_id, "detail")
        if stats is not None and count_content:
            stats["detail_total"] += 1
            if (text or "").strip():
                stats["content_hit"] += 1
        title = extract_title(body)
        _emit(u, text, title)
        processed += 1
        emit_log("INFO", f"详情 {processed}/{len(detail_urls)}: {u} content={len(text)}")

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
    if own_fetcher:
        close = getattr(fetcher, "close", None)
        if close is not None:
            try:
                await close()
            except Exception as e:
                emit_log("WARN", f"抓取器关闭失败: {type(e).__name__}")
    return items
