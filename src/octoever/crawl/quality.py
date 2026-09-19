"""内容质量护栏 —— 空产出 / 全重复 / 低文本 检测 → 告警（不改变成功状态）。

背景：一次「抓了 N 页但产出 0 条」以前会被记为 status=success 静默通过（JS 渲染空壳、
选择器全不中、内容全重复都是这个表现）。本轮加质量信号：

- `evaluate_quality(stats, items, source)`：跑完一次运行后计算质量指标
  - `empty` = fetched>0 且 produced==0（主判定：全空/全失败/全去重）
  - `dedup_ratio` = 本次运行内容 hash 去重率；`dedup_high` = 去重率 > crawl_quality_max_dedup_ratio
  - `low_text` = 产出文本平均长度过短（< crawl_quality_min_text_len）
  - `ratio` = produced/fetched；`ratio_low` = crawl_quality_ratio_enabled 且 ratio < min_ratio
  - `bad` = 任一信号触发（empty/low_text/dedup_high/ratio_low）→ 驱动闩锁与告警（B2 前
    low_text/dedup_high/ratio_low 只进 flags 展示、从不触发，且三个阈值配置键零读取）
- `record_quality(source, stats, quality, ...)`：连续 N 次质量异常（crawl_quality_consecutive，
  对 `bad` 全信号计数）才触发告警（rule_id=crawl_quality），复用 drift 的「triggered 闩锁」
  模式——持续偏低只告警一次，恢复后重置。渠道取源 `alerts`（enabled + channels，
  与任务失败告警同源）；渠道留空 → 只更新连续计数、不发送。

quality_flags 列标注质量详情供 UI。任务行 status 由 [runner._resolve_status](runner.py) 依据本函数
的新字段判定：`no_data` → empty（未采集到）、`partial` → partial（部分采集）、否则 success ——
**empty/partial 只改任务面状态，不进告警与自动重试谓词**（谓词只认 error；quality 告警链路照旧）。
全程防御式：任何异常 WARN，绝不影响爬取主流程。
"""

from __future__ import annotations

import logging

from ..alerts.senders import deliver_alert
from ..alerts.store import get_alert_store
from ..config import settings

logger = logging.getLogger(__name__)


def evaluate_quality(stats: dict | None, items: list | None, source: dict) -> dict:
    """计算一次运行的质量指标（全防御返回，永不抛异常）。

    四信号 + 合并闩锁信号 `bad`（B2 前 low_text/dedup_high/ratio_low 只展示不触发）：
    - `empty`：fetched>0 且 produced==0
    - `low_text`：产出文本平均长度 < crawl_quality_min_text_len（0=不判定）
    - `dedup_high`：内容去重率 > crawl_quality_max_dedup_ratio（死键启用）
    - `ratio_low`：crawl_quality_ratio_enabled 且 produced/fetched < crawl_quality_min_ratio（死键启用）
    `bad` = 任一信号触发 → 驱动 record_quality 的连续闩锁与告警。
    """
    stats = stats or {}
    items = items or []
    fetched = int(stats.get("fetched") or 0)
    produced = len(items)
    dedup_content = int(stats.get("dedup_content") or 0)
    seen_total = dedup_content + produced
    dedup_ratio = round(dedup_content / seen_total, 2) if seen_total > 0 else 0.0
    # 增量空轮豁免（v0.34）：持续增量源一轮全 URL 属「已见基线」被跳过、0 产出是常态，
    # 非抓取失效——不判 empty，防短间隔调度下连续 empty 误告警。
    # v0.38：空轮豁免只在「确实没有新 URL 可尝试」时成立（seen_new==0）。若本轮 seen_new>0
    # 却 0 产出 = 抓到了新页面但没提出内容（常见：content_selector 不匹配详情页/页面结构变了），
    # 属真实异常，应判 empty/bad 暴露，而不是沿用旧口径被误标成「增量全已见」掩盖掉。
    seen_skipped = int(stats.get("seen_skipped") or 0)
    seen_new = int(stats.get("seen_new") or 0)
    all_seen = bool(produced == 0 and seen_skipped > 0 and seen_new == 0)
    empty = bool(fetched > 0 and produced == 0 and not all_seen)
    # 0=关闭低文本判定；None/缺省 → 50。注意不能用 `or 50`（0 会被吞成 50）。
    min_text_len = settings.crawl_quality_min_text_len
    min_text_len = 50 if min_text_len is None else max(0, int(min_text_len))
    # 正文关源（parse.include_content=False）：正文刻意不抓，每行 content 恒空是预期设计——
    # 低文本长度信号对该类源无意义，豁免 low_text（empty/dedup_high/ratio_low 判据照旧）。
    content_off = (source.get("parse") or {}).get("include_content", True) is False
    low_text = False
    avg_text_len = 0
    # 文档页行（详情页自身就是 PDF/Word，v0.69 引擎埋 `_doc_page`）：正文**刻意留空**（内容在
    # 「附件文件」列里），与上面的 `content_off` 同理 —— 把它们算进平均长度会让纯文档源恒判低文本
    # → 进 `bad` → 持续告警 + 布防重试，而它其实一切正常。故平均只在**非文档页行**上算；
    # 全是文档页时直接免判（`avg_text_len` 保持 0）。
    _text_items = [i for i in items if not (isinstance(i, dict) and i.get("_doc_page"))]
    if _text_items and min_text_len > 0 and not content_off:
        lens = [len(str(i.get("content") or "")) for i in _text_items]
        avg_text_len = round(sum(lens) / len(_text_items))
        low_text = avg_text_len < min_text_len
    ratio = round(produced / fetched, 2) if fetched > 0 else 0.0
    # 死配置键启用（B2）：去重率阈值 / 比例口径阈值接入信号，与 config 注释承诺一致
    max_dedup = max(0.0, float(settings.crawl_quality_max_dedup_ratio or 0.0))
    dedup_high = bool(seen_total > 0 and dedup_ratio > max_dedup)
    ratio_enabled = bool(settings.crawl_quality_ratio_enabled)
    min_ratio = max(0.0, float(settings.crawl_quality_min_ratio or 0.0))
    ratio_low = bool(ratio_enabled and fetched > 0 and ratio < min_ratio)
    bad = bool(empty or low_text or dedup_high or ratio_low)
    # ── 任务状态判定用的两个事实字段（2026-09-10，见 runner._resolve_status）──
    # 与 `bad` **刻意解耦**：bad 驱动告警闩锁，partial 只改任务行 status 的展示口径。
    # 把 partial 并进 bad 会让「部分采集」开始告警/布防重试，属行为扩大，故不并。
    #
    # `no_data`：本轮一条都没提出。**不看 fetched** —— 既有 `empty` 要求 fetched>0
    # （保持原样，它服务于告警与展示），但「0 页请求也 0 产出」（全被 robots/黑名单拦）
    # 同样不该在任务历史里显示「完成」，所以单列此键供状态判定。
    no_data = bool(produced == 0 and not all_seen)
    # `miss_detail`：抓到了详情页却没提出正文的页数（`detail_total`/`content_hit` 由引擎在
    # 「有真实选择器信号」时才计数，见 engine.py 详情阶段；无 content_selector 的整页兜底源
    # 两者恒 0 → 不会误判 partial）。max(0,...) 防御计数器错位。
    miss_detail = max(0, int(stats.get("detail_total") or 0) - int(stats.get("content_hit") or 0))
    # `http_bad`：本轮有页面请求失败（4xx/5xx/连接错误）。outcomes 缺失（老版本 run / 零请求）记 0。
    _oc = stats.get("outcomes") or {}
    http_bad = int(_oc.get("http_4xx") or 0) + int(_oc.get("http_5xx") or 0) + int(_oc.get("error") or 0)
    # `partial`：有产出但不完整 —— 有页抓到了却没提出内容，或有页压根没抓到。
    # 用**事实判定**，不引入「命中率 < X%」这类人为阈值。
    partial = bool(produced > 0 and (miss_detail > 0 or http_bad > 0))
    return {
        "empty": empty,
        "all_seen": all_seen,
        "low_text": low_text,
        "dedup_ratio": dedup_ratio,
        "dedup_high": dedup_high,
        "ratio": ratio,
        "ratio_low": ratio_low,
        "avg_text_len": avg_text_len,
        "bad": bad,
        "fetched": fetched,
        "produced": produced,
        # 任务状态判定（runner._resolve_status）：no_data → empty；partial → partial
        "no_data": no_data,
        "partial": partial,
        "miss_detail": miss_detail,
        "http_bad": http_bad,
    }


def _default_state() -> dict:
    return {"consecutive_bad": 0, "last_empty": False, "last_bad": False,
            "last_checked_at": "", "triggered": False}


def _load_state(source: dict) -> dict:
    """读取既有闩锁状态；兼容 B2 泛化前的旧键 `consecutive_empty`（平滑迁移，已触发不重告警）。"""
    raw = source.get("quality_state") or {}
    if not isinstance(raw, dict):
        raw = {}
    return {
        "consecutive_bad": max(0, int(raw.get("consecutive_bad", raw.get("consecutive_empty", 0)) or 0)),
        "last_empty": bool(raw.get("last_empty")),
        "last_bad": bool(raw.get("last_bad")),
        "last_checked_at": str(raw.get("last_checked_at") or ""),
        "triggered": bool(raw.get("triggered")),
    }


def _quality_signals(quality: dict) -> list[str]:
    """本次运行实际触发的质量信号描述（供告警文案逐条列出，区别于仅展示）。"""
    parts = []
    if quality.get("empty"):
        parts.append(f"抓取 {quality.get('fetched', 0)} 页产出 0 条")
    if quality.get("low_text"):
        parts.append(f"产出文本过短（平均 {quality.get('avg_text_len', 0)} 字符"
                     f" < {settings.crawl_quality_min_text_len}）")
    if quality.get("dedup_high"):
        parts.append(f"内容去重率 {quality.get('dedup_ratio', 0):g}"
                     f"（阈值 {settings.crawl_quality_max_dedup_ratio:g}）")
    if quality.get("ratio_low"):
        parts.append(f"产出/抓取比例 {quality.get('ratio', 0):g}"
                     f"（阈值 {settings.crawl_quality_min_ratio:g}）")
    return parts or ["质量信号未知"]


async def record_quality(
    source: dict,
    stats: dict | None,
    quality: dict | None,
    *,
    emit_log=None,
    tenant_id: str,
) -> dict | None:
    """评估一次运行的内容质量并更新闩锁状态。永不抛异常；返回新 quality_state 或 None。

    B2：闩锁由单一 `empty` 泛化为任一质量信号（`quality.bad`）——低文本/高去重率/
    低比例 与全空同等驱动连续计数与告警，恢复（bad=False）即重置解除。
    """
    emit_log = emit_log or (lambda level, msg: None)
    try:
        quality = quality or {}
        consecutive = max(1, int(settings.crawl_quality_consecutive or 3))
        # had_prior_state：恢复（bad→good）时即使回到 0 也必须回写，否则闩锁永不解除
        had_prior_state = bool(source.get("quality_state"))
        state = _load_state(source)
        bad = bool(quality.get("bad"))
        state["last_empty"] = bool(quality.get("empty"))
        state["last_bad"] = bad
        state["last_checked_at"] = _now_iso()

        if bad:
            state["consecutive_bad"] = int(state.get("consecutive_bad", 0)) + 1
        else:
            state["consecutive_bad"] = 0
            state["triggered"] = False

        # 连续质量异常达阈值且未闩锁 → 告警（渠道取 quality 事件规则，规则关/渠道留空只计数不发送）
        if bad and state["consecutive_bad"] >= consecutive and not state.get("triggered"):
            from .alerts_rules import alert_rule_spec
            channels, audience = alert_rule_spec(source, "quality")
            signals = _quality_signals(quality)
            message = (
                f"采集源「{source.get('name', '')}」连续 {state['consecutive_bad']} 次质量异常："
                f"{'；'.join(signals)}。"
                f"可能是 JS 渲染空壳 / 选择器失效 / 内容全重复，请检查源配置或站点是否改版。"
            )
            entries = await deliver_alert(
                get_alert_store(tenant_id), channels, message,
                audience=audience,
                target_type="source", target_id=source.get("id", "") or "",
            )
            # 仅当实际产生发送记录才闩锁：渠道为空/未启用 → 不闩锁，连续次数继续累加
            if entries:
                for entry in entries:
                    entry.rule_id = "crawl_quality"
                    entry.rule_name = "内容质量告警"
                    entry.task_id = source.get("id", "")
                    entry.task_name = source.get("name", "")
                    get_alert_store(tenant_id).add_history(entry)
                state["triggered"] = True
                emit_log("WARN", f"质量告警触发: 源={source.get('id')} 连续{state['consecutive_bad']}次质量异常")
            else:
                emit_log("INFO", f"质量达到阈值但渠道为空/未启用，未推送: 源={source.get('id')}")
        elif state["consecutive_bad"] > 0:
            emit_log(
                "WARN" if state["consecutive_bad"] >= consecutive else "INFO",
                f"质量状态: 源={source.get('id')} 连续质量异常={state['consecutive_bad']}",
            )

        # 只在有质量信号（异常/连续记录/曾有闩锁需解除）时回写，避免每轮都动源配置
        if bad or state["consecutive_bad"] > 0 or had_prior_state:
            from ..crawl.source_store import get_crawl_source_store
            updated = get_crawl_source_store().update_runtime(
                tenant_id, source.get("id", ""), {"quality_state": state},
            )
            if updated is None:
                emit_log("WARN", f"质量状态回写失败（采集源不存在）: {source.get('id')}")
        return state
    except Exception as e:
        emit_log("WARN", f"质量检测异常: {type(e).__name__}: {e}")
        logger.warning("质量检测异常", exc_info=True)
        return None


def _now_iso() -> str:
    from datetime import datetime
    return datetime.now().isoformat(timespec="seconds")
