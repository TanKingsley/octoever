"""采集源 API 响应脱敏 —— 出给前端的 sources 响应绝不回显明文凭据。

GET /sources 与 GET /sources/{id} 对 viewer（只读）也开放，而采集源配置里可能含明文
凭据：`fetch.cookies`（静态 Cookie）、`fetch.login`（表单登录）、`fetch.proxy` /
`fetch.proxies`（代理地址可内嵌 `user:pass@`）、`fetch.headers`（自定义请求头，可含
Authorization / API Key）。本模块在「API 边界」做一次性脱敏；内部引擎
（engine/compliance/runner/scheduler）仍走 store 直读完整配置（含凭据，爬取必需），
完全不受影响。

与 versioning._sanitize_config（快照脱敏）的区别：
- 快照是「白名单选键 + 剥离凭据」，proxy 保留 host（快照要可读）；
- API 脱敏是「仅剥离凭据、其余配置原样保留」供前端编辑回显，且 proxy/proxies **整体置空**
  ——不能像快照那样留 host：前端编辑表单会把接口回显的值原样回传，若回显
  `http://host:port`（剥掉了 `user:pass@`），保存时就会用这个残缺值把带凭据的原值覆盖掉。
  置空 + 写侧「空值保留」（见 source_store.update 的 _CREDENTIAL_KEYS）才安全。
"""

from __future__ import annotations

import copy

# 自定义请求头中疑似凭据的键（与 versioning._sanitize_config 同源，剔除后其余普通头保留）
_SENSITIVE_HEADER_KEYS = {
    "authorization", "cookie", "set-cookie", "proxy-authorization",
    "x-api-key", "api-key", "x-auth-token", "x-access-token",
}


def redact_source_for_api(source: dict) -> dict:
    """返回采集源的脱敏副本（不改原对象）。

    fetch 凭据字段统一置空：
    - `cookies` / `login` → `{}`（整块凭据，无保留价值）；
    - `proxy` / `proxies` → `""` / `[]`（代理地址可内嵌 user:pass@，见模块 docstring）；
    - `headers` → 逐键剔除敏感头，保留普通头（非凭据，前端可回显）。

    `output.conn`（自定义连接直写，外部交付库）：`pass`（DB 口令）置空，host/port/user/db_name/db_type
    保留供编辑回显——置空 + 写侧「空值保留」（source_store._merge_output）才安全，防回传抹掉存量口令。

    其余字段（seeds/allowed_domains/parse/schedule/output/crawl/drift/alerts/…）
    以及调用方附加的字段（run_state/data_source_name 等）原样保留。
    """
    out = copy.deepcopy(source)
    o = out.get("output")
    if isinstance(o, dict):
        conn = o.get("conn")
        if isinstance(conn, dict):
            o["conn"] = {**conn, "pass": ""}
    fetch = out.get("fetch")
    if not isinstance(fetch, dict):
        return out
    fetch = dict(fetch)
    fetch["cookies"] = {}
    fetch["login"] = {}
    fetch["proxy"] = ""
    fetch["proxies"] = []
    hdrs = fetch.get("headers")
    if isinstance(hdrs, dict):
        fetch["headers"] = {
            k: v for k, v in hdrs.items()
            if str(k).strip().lower() not in _SENSITIVE_HEADER_KEYS
        }
    out["fetch"] = fetch
    return out
