"""采集源事件告警规则解析 —— `alerts.rules` 非空按事件独立判定，缺省回退旧 alerts.enabled/channels。

runner（任务终局失败 → task_failed / 反爬自动暂停 → anticrawl_pause）与 quality（内容质量 → quality）
共用同一渠道门控，保证各处触发点同口径。

语义（与 source_store._normalize_alerts 的 rules 白名单配套）：
- `alerts.rules` 非空 → 权威：命中 event 的规则 enabled 才取其 channels；未列该 event = 该告警关闭；
- `alerts.rules` 空 / 缺失（存量源）→ 完全回退旧 `alerts.{enabled,channels}`，行为逐字节不变。

rule_id/rule_name 历史打标签常量在各触发点保持字面（crawl_failure/crawl_anticrawl_pause/crawl_quality +
其中文名），不随规则化改名，防 alert_history 断言破坏。
"""

from __future__ import annotations


def _alerts_of(source: dict) -> dict:
    return source.get("alerts") if isinstance(source.get("alerts"), dict) else {}


def has_rules(source: dict) -> bool:
    """源是否已落 rules 规则表（非空列表即权威规则模式；空/缺失 = 旧语义回退）。"""
    rules = _alerts_of(source).get("rules")
    return isinstance(rules, list) and len(rules) > 0


def rule_for(source: dict, event: str) -> dict | None:
    """命中 event 的规则行（不分 enabled）；rules 空/缺失 → None（由调用方回退旧语义）。"""
    rules = _alerts_of(source).get("rules")
    if not isinstance(rules, list) or not rules:
        return None
    for row in rules:
        if isinstance(row, dict) and row.get("event") == event:
            return row
    return None


def alert_rule_spec(source: dict, event: str) -> tuple[list[str], str]:
    """事件当前生效的 `(渠道列表, 受众)` —— 发送侧要用的完整闸门。

    渠道部分**直接复用 `alert_channels`**：门控语义（rules 权威 / 未列该 event = 关 /
    存量源回退 alerts.enabled）只有那一份实现，这里只是多读一个 `audience` 键。
    复制一份判定逻辑迟早会让两者漂移 —— 那正是「抓得到但批不下来」那类事故的成因。

    受众取值：rules 模式下取命中规则的 `audience`（**不再回落** alerts.audience ——
    rules 非空即权威，与渠道同一口径）；存量源取 `alerts.audience`。
    两者都缺 → 'user'（零订阅时与 'tenant' 等价，见设计 §3.2）。
    """
    from ..alerts.store import normalize_audience

    channels = alert_channels(source, event)
    alerts = _alerts_of(source)
    row = rule_for(source, event)
    if isinstance(row, dict):
        raw = row.get("audience")
    else:
        raw = alerts.get("audience")
    return channels, normalize_audience(raw)


def alert_channels(source: dict, event: str) -> list[str]:
    """事件当前生效渠道：rules 非空（权威）→ 命中事件规则 enabled 才取其 channels，未列该 event = 关 → []；
    rules 空/缺失 → 回退 alerts.enabled ? alerts.channels : []。alerts 缺失也安全（→ []）。"""
    alerts = _alerts_of(source)
    rules = alerts.get("rules")
    if isinstance(rules, list) and rules:
        for row in rules:
            if isinstance(row, dict) and row.get("event") == event:
                if row.get("enabled"):
                    return [str(c) for c in (row.get("channels") or []) if str(c).strip()]
                return []
        return []
    if alerts.get("enabled"):
        return [str(c) for c in (alerts.get("channels") or []) if str(c).strip()]
    return []
