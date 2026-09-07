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
import itertools
import logging
import shutil
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable

from ..config import settings
from . import metrics
from .anticrawl import AntiCrawlBlocked
from .fetcher import CrawlFetcher
from .parser import (api_to_text, extract_field, extract_links, extract_text, extract_title,
                     extract_urls_from_json, parse_sitemap)
from .robots import RobotsChecker
from .security import BlacklistBlocked, extract_host, host_in_allowed, is_blacklisted_host, load_domain_blacklist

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


_UA_DEFAULT = "OctoEverDataBot/1.0 (+contact@octoever.local)"
_MAX_LIST_PAGES = 5      # 单种子分页抓取上限（{n} 占位最多展开到第 5 页）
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


# 自定义字段禁用名：与引擎核心键 / 落库列 / 幂等键撞名（source_store._FIELD_RESERVED_NAMES 同集，
# 此处双保险防裸 dict 源配置直灌）。字段以独立列落库，撞名会覆盖 url/content/title 等语义列。
_FIELDS_RESERVED = frozenset({
    "ref", "content", "url", "title", "source_ref", "task_id", "id", "index",
    "_title", "_url", "_crawled_at", "created_at",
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
    seen_baseline: set[str] | None = None,
    seen_out: list[str] | None = None,
    on_progress: Callable[[dict], Awaitable[None]] | None = None,
    progress_interval: float = 0.5,
) -> list[dict]:
    """执行一次采集，返回 `[{ref, content, _crawled_at, _url, _title}, ...]`。

    - `tenant_id`：**必填**（无默认），决定原始 HTML 落盘目录与指标标签；调用方必须显式传入。
    - `fetcher`：注入抓取器（`fetch(url) -> (status, body)`），测试用桩；默认 httpx。
    - `raw_root`：原始 HTML 根目录；默认 `data/{tenant}/crawl_raw`（测试注入临时目录）。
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
      装载），本轮只对新 detail 发详情请求；成功抓到的新 URL 就地 append 进 `seen_out`
      （runner 收尾持久化）。两参缺省时行为与旧版完全一致；试抓（preview）不套基线。
    - `on_progress`：可选**进度回传**钩子 `async ({fetched, produced}) -> None`——每成功抓到一页
      节流（`progress_interval` 秒）调一次，供任务页/驾驶舱展示实时进度；缺省 None 零开销。
      回传内抛异常会被吞掉（进度显示是尽力而为，绝不中断采集主流程）。
    """
    emit_log = emit_log or _default_emit_log
    if stats is not None:
        for _k in ("list_total", "list_hit", "detail_total", "content_hit"):
            stats.setdefault(_k, 0)
        stats.setdefault("failed_urls", [])  # [{url, reason}] 失败 URL 样本（≤20 条）
        stats.setdefault("seen_skipped", 0)  # 增量：基线已见、本轮跳过（未抓）
        stats.setdefault("seen_new", 0)      # 增量：本轮新抓并记入基线的 detail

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
    # rate_per_min=0 是合法配置（不限速，_RateLimit interval=0）——不能用 `x or 30`（0 会被吞成 30）
    _rpm = fetch_cfg.get("rate_per_min")
    rate = rate_per_min if rate_per_min is not None else (float(_rpm) if _rpm is not None else 30.0)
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
    render_wait = _render_wait_of(fetch_cfg)  # JS 渲染截帧前等数据落地上限（秒，显式 0=关闭）
    headers = fetch_cfg.get("headers") if isinstance(fetch_cfg.get("headers"), dict) else None
    if login:
        emit_log("WARN", "登录态启用：登录凭据以明文存于采集源配置（meta 库），请知悉合规风险")
    if render and render_wait > 0:
        emit_log("INFO", f"浏览器渲染：真实浏览器执行页面 JS 后取帧（等数据稳定，networkidle 上限 {render_wait:g}s）")
    if preview:
        # 预览过程日志打底：任何模式都先给一行「本次怎么抓」，避免空日志无从排查
        mode_txt = "浏览器渲染（playwright）" if render else "静态抓取（httpx，不执行页面 JS）"
        emit_log("INFO", f"试抓预览启动：type={source.get('type')} · {mode_txt}"
                         + (f" · 渲染等待≤{render_wait:g}s" if render and render_wait > 0 else "")
                         + f" · 上限 {limit} 条")

    own_fetcher = fetcher is None
    fetcher = fetcher or CrawlFetcher(user_agent=ua, timeout=timeout, retries=retry, proxy=proxy,
                                      proxies=proxies, cookies=cookies, login=login, render=render,
                                      render_wait=render_wait,
                                      headers=headers, blacklist=blacklist)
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

    def _tally_attempt(outcome: str) -> None:
        """URL 级 outcome 计数并入 stats.outcomes（ok/http_4xx/http_5xx/error，与 crawl_fetches
        标签同口径）。metrics.fetch 是进程内 Counter 重启清零；此计数随 quality_flags 落库后，
        前端从 occurrences 聚合即可得持久化真实成功率（采集源管理卡可 <100%，不再恒 100%）。"""
        if stats is None:
            return
        out = stats.setdefault("outcomes", {})
        out[outcome] = int(out.get(outcome, 0)) + 1

    async def _get(url: str) -> tuple[int, str]:
        await rate_limiter.wait()
        if cancel_event is not None and cancel_event.is_set():
            raise CrawlCancelled()
        if _quota_stopped():
            # 配额跑满：不再发起请求（防御：正常路径循环顶已 break），返回空体
            return 0, ""
        nonlocal budget, consecutive_blocks
        try:
            status, body = await fetcher.fetch(url)
        except BlacklistBlocked as e:
            # 重定向链命中黑名单：请求已发出（预检拦不到跳转后目标），按失败记录、不计重试/配额
            metrics.fetch(source_id, tenant_id, "error")
            _tally_attempt("error")
            emit_log("WARN", f"跳过：重定向链命中全局域名黑名单 {url}（→ {e.host}）")
            if stats is not None:
                stats["blocked"] = stats.get("blocked", 0) + 1
                _record_fail(url, f"全局域名黑名单:{e.host}")
            return 0, ""
        except Exception:
            metrics.fetch(source_id, tenant_id, "error")
            _tally_attempt("error")
            raise
        if budget is not None:
            # 预算扣减与 stats.fetched 同口径（B7）：仅成功返回响应的请求才耗预算——
            # 网络异常/黑名单拦截不扣，消除「失败请求扣预算却不计 fetched」的错位。
            budget -= 1
        outcome = "ok" if status < 400 else ("http_4xx" if status < 500 else "http_5xx")
        metrics.fetch(source_id, tenant_id, outcome)
        _tally_attempt(outcome)
        if stats is not None:
            stats["fetched"] = stats.get("fetched", 0) + 1  # 抓取计数（含列表页与详情页）
        await _report_progress()  # 实时进度：与 stats.fetched 同口径（任何 HTTP 状态都计一页）
        # 反爬自适应（默认关）：403/429 → 退避；连续超阈值 → 抛 AntiCrawlBlocked 终止本轮，
        # 由 runner 落暂停态 + 告警。未达阈值时正常返回（调用方按 HTTP 4xx 记失败继续）。
        if anticrawl and status in (403, 429):
            consecutive_blocks += 1
            if stats is not None:
                stats["anticrawl_blocks"] = consecutive_blocks
            emit_log("WARN", f"疑似反爬拦截 {url}: HTTP {status}（连续 {consecutive_blocks} 次）")
            await asyncio.sleep(ac_backoff)
            if consecutive_blocks >= ac_threshold:
                emit_log("WARN", f"连续 {ac_threshold} 次 403/429，判定反爬拦截，终止本轮抓取")
                raise AntiCrawlBlocked(f"连续 {ac_threshold} 次 403/429（{url}）")
        if preview:
            # 预览过程日志：每页一次 GET 结果（状态码 + 体积，渲染后另有标注）——动态页壳 vs 真实内容最直观的判据
            emit_log("INFO", f"GET {url} → HTTP {status} · {len(body):,} 字节" + ("（浏览器渲染后）" if render else ""))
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

    def _allowed(url: str) -> bool:
        return not allowed or host_in_allowed(extract_host(url), allowed)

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

    try:
        items: list[dict] = []
        seen_urls: set[str] = set()
        seen_content: set[str] = set()
    
        def _emit(url: str, text: str, title: str = "", fields: dict | None = None) -> None:
            text = (text or "").strip()
            if include_content:
                if not text:
                    return
                h = hashlib.sha1(text.encode("utf-8")).hexdigest()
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
            items.append(item)
            metrics.item_produced(source_id, tenant_id)

        _progress_last = [0.0]
        async def _report_progress() -> None:
            """每成功抓取一页后调用：节流把实时进度喂给 on_progress（fetched 页数 / produced 产出条数）。
            内层异常静默吞掉——进度是尽力而为的观测，绝不中断抓取主流程。"""
            if on_progress is None:
                return
            now = time.monotonic()
            if now - _progress_last[0] < progress_interval:
                return
            _progress_last[0] = now
            try:
                await on_progress({
                    "fetched": int(stats.get("fetched") or 0) if stats is not None else 0,
                    "produced": len(items),
                })
            except Exception:
                pass

        # ── 1. 收集详情页 URL ──
        src_type = source.get("type")
        parse_cfg = source.get("parse") or {}
        # 默认抓取开关（v0.40）：标题/正文默认抓；字面 False 才关。旧配置缺键 → True。
        # 正文关 = 每页仍产出一条但正文留空（跳过内容去重，URL 级去重照旧）；标题关 = _title 留空。
        include_content = parse_cfg.get("include_content", True) is not False
        include_title = parse_cfg.get("include_title", True) is not False
        detail_urls: list[str] = []
        # 持续增量（v0.34）：仅「发现新 URL」的列表/站点地图源，且源级开关打开才生效；
        # 试抓/探测（preview）不套基线——展示的是当前页面形态而非增量 diff。
        incremental = (not preview and src_type in _INCREMENTAL_TYPES
                       and bool(source.get("incremental")))
        # 注意不能用 `seen_baseline or set()` 的反面——True 但未传基线（首轮/直接调 engine）
        # 时 seen_baseline 是 None，必须归一为空集（=全量），否则 `u in baseline` 抛 TypeError。
        baseline: set[str] = seen_baseline if (incremental and seen_baseline is not None) else set()
    
        if src_type in ("single_page", "api"):
            detail_urls = [s for s in source.get("seeds") or [] if s]
    
        elif src_type == "list_page":
            selector = (parse_cfg.get("selector") or "").strip()
            pagination = (parse_cfg.get("pagination") or "").strip()
            # JSON 列表模式（列表源为返回条目数组的接口时）：data_path 定位数组，url_field 取条目 URL。
            # 未显式配置 data_path 时按响应体形态自动探测（`{`/`[` 开头即按 JSON 解析）。
            data_path = (parse_cfg.get("data_path") or "").strip()
            url_field = (parse_cfg.get("url_field") or "").strip() or "url"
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
                try:
                    status, body = await _get(lp)
                except AntiCrawlBlocked:
                    raise  # 反爬终止信号：必须穿透（否则被吞成普通连接失败，暂停永不触发）
                except Exception as e:
                    emit_log("WARN", f"列表页抓取失败 {lp}: {type(e).__name__}: {str(e)[:160]}")
                    _record_fail(lp, f"连接失败: {type(e).__name__}: {str(e)[:120]}")
                    continue
                if status >= 400:
                    emit_log("WARN", f"列表页抓取失败 {lp}: HTTP {status}")
                    _record_fail(lp, f"HTTP {status}")
                    continue
                _save_raw(lp, body)
                # 列表源两种形态：HTML（extract_links 按 XPath/CSS 抽 <a href>）或 JSON 接口
                # （extract_urls_from_json 按 data_path/url_field 抽条目 URL）。探测失败（配置 JSON
                # 但返回 HTML / 反之）自然落空，交由下方 parse_fail 信号提示。
                stripped_body = body.lstrip()
                use_json = bool(data_path) or stripped_body.startswith(("{", "["))
                if use_json:
                    urls = extract_urls_from_json(body, data_path=data_path, url_field=url_field, base_url=lp)
                else:
                    urls = extract_links(body, selector, lp)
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
                for u in urls:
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
                    added += 1
                emit_log("INFO", f"列表页 {lp}: 抽到 {len(urls)} 个链接（新增 {added}）")
                if added == 0:
                    break  # 无新链接 → 分页到底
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
                    _record_fail(s, f"连接失败: {type(e).__name__}: {str(e)[:120]}")
                    continue
                if status >= 400:
                    emit_log("WARN", f"sitemap 抓取失败 {s}: HTTP {status}")
                    _record_fail(s, f"HTTP {status}")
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
            queue: deque[tuple[str, int]] = deque()
            for s in source.get("seeds") or []:
                s = (s or "").strip()
                if s and s not in seen_urls:
                    seen_urls.add(s)  # 入队即标记去重，杜绝同一 URL 重复排队
                    queue.append((s, 0))
            pages = 0  # 已抓页数（max_pages 预算，含全部种子与子页）
            emit_log("INFO", f"整站递归启动: 种子 {len(queue)} 个, 深度≤{max_depth}, 页数≤{max_pages}, 最小正文 {min_content_len}")
            while queue:
                if len(items) >= limit:
                    emit_log("INFO", f"整站递归到达产出上限 {limit}，停止扩展")
                    break
                if cancel_event is not None and cancel_event.is_set():
                    raise CrawlCancelled()
                if _quota_stopped():
                    break  # 配额跑满：停止本轮抓取，已抓部分照常产出
                if pages >= max_pages:
                    emit_log("INFO", f"整站递归到达最大页数上限 {max_pages}，停止扩展")
                    break
                url, depth = queue.popleft()
                if not await _may_fetch(url):
                    continue
                try:
                    status, body = await _get(url)
                except AntiCrawlBlocked:
                    raise  # 反爬终止信号：必须穿透
                except Exception as e:
                    emit_log("WARN", f"整站抓取失败 {url}: {type(e).__name__}: {str(e)[:160]}")
                    _record_fail(url, f"连接失败: {type(e).__name__}: {str(e)[:120]}")
                    continue  # 单页失败不中断 BFS，继续扩展其余分支
                pages += 1
                if status >= 400:
                    emit_log("WARN", f"整站抓取失败 {url}: HTTP {status}")
                    _record_fail(url, f"HTTP {status}")
                    continue
                _save_raw(url, body)
                if include_content:
                    text = extract_text(body, content_selector="")  # 整站模式取整页正文
                    is_content = bool((text or "").strip()) and len((text or "").strip()) >= min_content_len
                else:
                    # 正文关：不再按正文长度甄别内容页——每个抓到的站内页（含导航页）都产出一条
                    text = ""
                    is_content = True
                title = extract_title(body, selector=(parse_cfg.get("title_selector") or "")) if include_title else ""
                if stats is not None:
                    stats["list_total"] += 1
                    if is_content:
                        stats["content_hit"] = stats.get("content_hit", 0) + 1
                if is_content:
                    _emit(url, text, title, _fields_from(body, parse_cfg))
                if depth >= max_depth:
                    emit_log("INFO", f"整站 [{pages}/{max_pages}] depth={depth} {url} content={len(text)}")
                    continue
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
            except AntiCrawlBlocked:
                raise  # 反爬终止信号：必须穿透（否则被吞成普通连接失败，暂停永不触发）
            except Exception as e:
                emit_log("WARN", f"详情页抓取失败 {u}: {type(e).__name__}: {str(e)[:160]}")
                _record_fail(u, f"连接失败: {type(e).__name__}: {str(e)[:120]}")
                continue
            if status >= 400:
                emit_log("WARN", f"详情页 {u}: HTTP {status}")
                _record_fail(u, f"HTTP {status}")
                continue
            _save_raw(u, body)
            if incremental and seen_out is not None:
                # 持续增量：成功抓到（HTTP<400）的新 detail 记入基线——失败下轮仍会重试
                seen_out.append(u)
                if stats is not None:
                    stats["seen_new"] += 1
            if include_content:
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
            else:
                # 正文关：整页正文不提取、也不计入 detail/content 命中（内容阶段整个关掉，
                # drift 命中率只反映真实还在工作的列表/URL 发现阶段）；每页照常 _emit 出一行
                text = ""
            title = extract_title(body, selector=(parse_cfg.get("title_selector") or "")) if include_title else ""
            _emit(u, text, title, _fields_from(body, parse_cfg))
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
        return items
    finally:
        if own_fetcher:
            # P3 诊断信号：请求了渲染但实际降级 httpx（预览 0 命中归因 render_degraded 用）
            if render and getattr(fetcher, "render_degraded", False):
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
