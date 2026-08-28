"""采集源自动合规检查器 —— 提交审核时同步运行（带超时）。

检查项（任一失败 → rejected，带原因与明细供超管审阅）：
1. 结构校验（无网络）：seeds / allowed_domains 非空、seeds 域名 ⊆ allowed_domains、URL 为 http(s)
2. robots.txt：GET {origin}/robots.txt，解析 User-agent 组的 Disallow，按路径前缀匹配检查每个 seed
3. 可达性：GET 每个 seed（前 _MAX_PROBE 个），期望 2xx / 3xx
4. 选择器命中（type=list_page 且 parse.selector 非空）：抓样本页，lxml.cssselect 命中 ≥1

网络请求经 fetcher 注入（默认 httpx），测试可换桩。返回:
{"ok": bool, "items": [{"name", "ok", "detail"}], "reject_reason": str}
"""

from __future__ import annotations

import logging
import urllib.parse

logger = logging.getLogger(__name__)

_MAX_PROBE = 5  # 可达性探测的种子数上限，控制单次提交的等待时间
_UA_DEFAULT = "OctoEverDataBot/1.0"


async def _httpx_fetcher(url: str, *, timeout: float, user_agent: str) -> tuple[int, str]:
    """默认抓取器：httpx 跟随重定向，返回 (status, body)。"""
    import httpx

    async with httpx.AsyncClient(
        follow_redirects=True, timeout=timeout,
        headers={"User-Agent": user_agent, "Accept-Language": "zh-CN,zh;q=0.9"},
    ) as client:
        resp = await client.get(url)
        return resp.status_code, resp.text


def _origin_of(url: str) -> str:
    p = urllib.parse.urlparse(url)
    return f"{p.scheme}://{p.netloc}"


def _domain_of(url: str) -> str:
    return urllib.parse.urlparse(url).netloc.lower().lstrip("www.")


def _parse_robots(text: str) -> dict[str, list[tuple[str, str]]]:
    """解析 robots.txt → {user_agent: [(allow|disallow, path), ...]}（按出现顺序）。"""
    groups: dict[str, list[tuple[str, str]]] = {}
    current: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        field, _, value = line.partition(":")
        field = field.strip().lower()
        value = value.strip()
        if field == "user-agent":
            current = value.lower()
            groups.setdefault(current, [])
        elif current is not None and field in ("allow", "disallow"):
            groups[current].append((field, value))
    return groups


def _robots_allows(path: str, rules: list[tuple[str, str]]) -> bool:
    """按 robots 协议匹配：取最长前缀命中的规则，Allow 覆盖同级 Disallow；无匹配 → 允许。"""
    best: tuple[str, int] | None = None  # ("allow" | "disallow", prefix_len)
    for field, p in rules:
        if not path.startswith(p):
            continue
        if best is None or len(p) >= best[1]:
            best = (field, len(p))
    return best is None or best[0] == "allow"


def _structural_check(source: dict) -> tuple[bool, str]:
    """结构校验（无网络）。返回 (ok, detail)。"""
    name = (source.get("name") or "").strip()
    if not name:
        return False, "名称不能为空"
    seeds = [s for s in source.get("seeds") or [] if s]
    allowed = [str(d).lower().lstrip("www.") for d in source.get("allowed_domains") or [] if d]
    if not seeds:
        return False, "未提供种子 URL（seeds）"
    if not allowed:
        return False, "未填写授权域名（allowed_domains）"
    bad = [s for s in seeds if not s.startswith(("http://", "https://"))]
    if bad:
        return False, f"种子 URL 必须为 http(s): {', '.join(bad[:2])}"
    outside = [s for s in seeds if _domain_of(s) not in allowed]
    if outside:
        return False, f"种子域名不在授权名单内: {', '.join(outside[:2])}"
    return True, "结构校验通过"


async def _robots_check(source: dict, fetcher, timeout: float, ua: str) -> tuple[bool, str]:
    """robots.txt 检查。返回 (ok, detail)。"""
    seeds = [s for s in source.get("seeds") or [] if s]
    origins: dict[str, dict[str, list[tuple[str, str]]]] = {}
    for seed in seeds:
        origin = _origin_of(seed)
        if origin in origins:
            continue
        try:
            status, body = await fetcher(
                origin.rstrip("/") + "/robots.txt", timeout=timeout, user_agent=ua,
            )
        except Exception as e:
            return False, f"无法访问 {origin}/robots.txt（{type(e).__name__}）——无法确认 robots 协议合规"
        if status >= 400:
            # 404/403 → 无 robots 或禁止抓取 robots；403 视为站点禁止爬虫访问，从严拒绝
            if status in (401, 403):
                return False, f"{origin}/robots.txt 返回 {status}，站点可能禁止爬虫访问"
            origins[origin] = {}  # 404 视为无限制
        else:
            origins[origin] = _parse_robots(body)
    for seed in seeds:
        origin = _origin_of(seed)
        rules = origins.get(origin, {})
        # 取 "*" 组；无 "*" 组时若只定义了特定 UA 则视为未覆盖 → 允许
        agent_rules = rules.get("*", [])
        if agent_rules and not _robots_allows(urllib.parse.urlparse(seed).path or "/", agent_rules):
            return False, f"robots.txt 禁止抓取: {seed}"
    return True, "robots.txt 校验通过"


async def _reachability_check(source: dict, fetcher, timeout: float, ua: str) -> tuple[bool, str]:
    """种子可达性。返回 (ok, detail)。"""
    seeds = [s for s in source.get("seeds") or [] if s][:_MAX_PROBE]
    fails: list[str] = []
    for seed in seeds:
        try:
            status, _ = await fetcher(seed, timeout=timeout, user_agent=ua)
            if not (200 <= status < 400):
                fails.append(f"{seed} → HTTP {status}")
        except Exception as e:
            fails.append(f"{seed} → {type(e).__name__}")
    if fails:
        return False, "可达性失败: " + "; ".join(fails[:3])
    return True, f"可达性通过（探测 {len(seeds)} 个种子）"


async def _selector_check(source: dict, fetcher, timeout: float, ua: str) -> tuple[bool, str]:
    """选择器命中检查（list_page + 有 selector 才执行）。返回 (ok, detail)。"""
    selector = (source.get("parse") or {}).get("selector") or ""
    if source.get("type") != "list_page" or not selector:
        return True, "跳过（非列表页或无选择器配置）"
    seeds = [s for s in source.get("seeds") or [] if s][:_MAX_PROBE]
    for seed in seeds:
        try:
            status, body = await fetcher(seed, timeout=timeout, user_agent=ua)
            if status >= 400:
                return False, f"选择器探测页返回 HTTP {status}: {seed}"
            if not body:
                return False, f"选择器探测页为空: {seed}"
            try:
                from lxml import html as _html

                doc = _html.fromstring(body)
                hits = doc.cssselect(selector)
                if hits:
                    return True, f"选择器命中 {len(hits)} 个元素（{seed}）"
                return False, f"选择器 `{selector}` 未命中任何元素（{seed}）——站点可能改版或配置有误"
            except Exception as e:
                return False, f"选择器解析失败 `{selector}`: {type(e).__name__}"
        except Exception as e:
            return False, f"选择器探测页抓取失败: {type(e).__name__}"
    return False, "选择器命中检查未执行（无可用种子）"


async def run_auto_check(source: dict, fetcher=None) -> dict:
    """执行全部合规检查，返回结果 dict。fetcher 默认 httpx，测试可注入桩。

    任何一项失败 → ok=False + reject_reason（首个失败项的原因）。
    """
    fetcher = fetcher or _httpx_fetcher
    fetch_cfg = source.get("fetch") or {}
    timeout = float(fetch_cfg.get("timeout", 15) or 15)
    ua = (source.get("user_agent") or _UA_DEFAULT).strip()

    items: list[dict] = []

    # 1. 结构
    ok, detail = _structural_check(source)
    items.append({"name": "结构校验", "ok": ok, "detail": detail})
    if not ok:
        return {"ok": False, "items": items, "reject_reason": detail}

    # 2. robots
    ok, detail = await _robots_check(source, fetcher, timeout, ua)
    items.append({"name": "robots.txt", "ok": ok, "detail": detail})
    if not ok:
        return {"ok": False, "items": items, "reject_reason": detail}

    # 3. 可达性
    ok, detail = await _reachability_check(source, fetcher, timeout, ua)
    items.append({"name": "种子可达性", "ok": ok, "detail": detail})
    if not ok:
        return {"ok": False, "items": items, "reject_reason": detail}

    # 4. 选择器命中
    ok, detail = await _selector_check(source, fetcher, timeout, ua)
    items.append({"name": "选择器命中", "ok": ok, "detail": detail})
    if not ok:
        return {"ok": False, "items": items, "reject_reason": detail}

    return {"ok": True, "items": items, "reject_reason": ""}
