"""试抓预览 —— 0 命中智能归因（P3 纯函数，无 IO）。

把引擎过程日志 + 命中统计归因成给用户的一句可操作结论。锚点全部取自引擎 `emit_log` 的
稳定 WARN 子串（engine.py，见 `_BLOCK_PAIRS`/`_FAIL_MARKERS`）；统计键取自 `run_crawl`
的 stats 计数（fetched/list_total/list_hit/detail_total/content_hit/render_degraded，
均缺省容忍）。

kind ∈ {blocked, no_content, render_degraded, other}；`suggests_render` 给前端
「尝试浏览器渲染」提示依据。

防误伤要点：
- `blocked`（访问/失败归因）只在 **fetched==0**（一次响应都没拿到）时才按 robots/黑名单/域名/反爬
  判定；HTTP/连接失败单独成支且放在解析归因之后——避免「列表解析正常但某详情 4xx」被误标成整个目标被封。
- 只有「成功抓到且应解析的路径 0 产出」才算 no_content（选择器问题，可能需渲染）。
"""

from __future__ import annotations

import re

from .fetcher import http_status_hint, legacy_tls_hint  # 特征串 + 人话文案的唯一事实源（纯函数，无 IO）

# 站点/访问类拦截锚（子串 → 用户可读原因）。同消息内多个命中取最早出现者。
_BLOCK_PAIRS = (
    ("跳过：robots.txt 禁止", "目标站点 robots.txt 禁止抓取"),
    ("跳过：目标域命中全局域名黑名单", "目标域名命中全局域名黑名单"),
    ("跳过：重定向链命中全局域名黑名单", "目标域名命中全局域名黑名单"),
    ("跳过：不在授权域名内", "目标不在授权域名内（归属站点会强制为站点主域名）"),
    ("疑似反爬拦截", "疑似被站点反爬拦截（HTTP 403/429）"),
)

# 抓取层失败标记（连接错误 / 无响应）
_FAIL_MARKERS = ("抓取失败", "连接失败")

_HTTP_FAIL_RE = re.compile(r"HTTP ([45]\d\d)")


def diagnose_zero_hits(*, stats: dict | None = None, logs: list[str] | None = None,
                       render_requested: bool = False,
                       render_degraded: bool = False) -> dict:
    """0 命中归因。stats=run_crawl 命中统计；logs=引擎 emit 行（含 level 前缀）。"""
    joined = "\n".join(logs or [])
    s = stats or {}
    fetched = int(s.get("fetched") or 0)
    list_total = int(s.get("list_total") or 0)
    list_hit = int(s.get("list_hit") or 0)
    detail_total = int(s.get("detail_total") or 0)
    content_hit = int(s.get("content_hit") or 0)
    render_req = bool(render_requested)
    degraded = bool(render_degraded or s.get("render_degraded"))

    def _out(kind: str, message: str, suggests_render: bool = False) -> dict:
        return {"kind": kind, "message": message, "suggests_render": suggests_render}

    def _block_reason() -> str | None:
        hits = [(joined.find(a), msg) for a, msg in _BLOCK_PAIRS if a in joined]
        if not hits:
            return None
        hits.sort(key=lambda t: t[0])
        return hits[0][1]

    # 1. 请求了渲染但环境实际降级静态 → 环境问题优先说明
    if render_req and degraded:
        return _out("render_degraded",
                    "请求了「浏览器渲染」，但当前环境未装浏览器（已降级为静态抓取）。"
                    "装上 playwright 后重试；也可先按静态路径核对选择器")

    # 2. 一次响应都没拿到（fetched==0）→ 站点/访问拦截优先归因
    if fetched == 0:
        reason = _block_reason()
        if reason is not None:
            return _out("blocked", f"未能抓取到任何页面：{reason}。请核对种子 URL 与站点授权")
        # 老式 TLS 重协商被拒：比「连接错误」更具体，先判（否则会被下面那条泛化文案吃掉）
        tls_hint = legacy_tls_hint(joined)
        if tls_hint:
            return _out("tls_legacy", f"未能抓取到任何页面：{tls_hint}")
        if any(m in joined for m in _FAIL_MARKERS):
            return _out("blocked", "未能抓取到任何页面：目标请求失败（连接错误 / 站点不可达）。请核对种子 URL")
        return _out("blocked", "未能抓取到任何页面。请核对种子 URL 是否可访问、授权域名是否正确")

    # 3. 成功抓到但「应解析」的路径 0 产出 → 选择器 / 渲染归因（先于 HTTP 失败，防误标）
    list_stage = list_total > 0 and list_hit == 0
    content_stage = detail_total > 0 and content_hit == 0
    if list_stage or content_stage:
        stage = "列表" if list_stage else "内容"
        if not render_req:
            return _out("no_content",
                        f"页面已抓取但{stage}选择器未命中（{stage}解析 0 条）。"
                        "可能是选择器不匹配目标页 DOM；若页面由 JS 动态渲染，可切「浏览器渲染」模式重抓",
                        suggests_render=True)
        return _out("no_content",
                    "已按「浏览器渲染」抓取，但选择器仍无命中：请核对选择器是否匹配渲染后 DOM"
                    "（条目 / 内容选择器需对应渲染完成后的结构）")

    # 4. 有抓取但无任何成功解析路径，且出现明确 HTTP 4xx/5xx / 连接失败
    m = _HTTP_FAIL_RE.search(joined)
    if m:
        # 单发出口：这里一次只出一条诊断，放**完整人话**（含排查建议）—— 520~526 这类 CDN 回源码
        # 用户完全无从理解，光印 `HTTP 521` 等于没说（见 fetcher.http_status_hint）。
        # 表里没有的码回落裸码，行为与改动前一致。
        detail = http_status_hint(m.group(1)) or f"HTTP {m.group(1)}"
        return _out("blocked", f"目标页请求失败（{detail}），未能拿到可解析内容。请核对种子 URL")
    if any(mk in joined for mk in _FAIL_MARKERS):
        return _out("blocked", "目标页请求失败（连接错误），未能拿到可解析内容。请核对种子 URL")

    # 5. 兜底
    if not render_req:
        return _out("no_content",
                    "页面已抓取但未产出条目：可能是解析规则不匹配，或页面内容由 JS 动态渲染。"
                    "可核对选择器或切「浏览器渲染」模式重抓",
                    suggests_render=True)
    return _out("other", "页面已抓取但未产出条目：请核对解析规则与渲染后页面结构（条目 / 内容选择器）")
