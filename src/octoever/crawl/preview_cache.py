"""试抓预览 —— Redis 快照缓存 key + 薄包（P3 护栏之一，C2 空置基建消费）。

**缓存语义**：同一「租户 + 用户 + 抓取/解析配置」组合 5min 内命中直接复用上次 ok 结果，
避免反复打目标站点（debug 高频重抓）。key 只对**影响抓取结果**的字段规范化取 sha1，
把无关字段（name/备注/输出目标…）排除，减少无谓缓存 miss。

**字段纪律**：
- 必须入 key 才能保证「快照内容 = 本次会抓到的内容」：种子/授权域名/类型/UA/robots/fetch
  （含代理/会话凭据 cookies·login·headers，两用户同 URL 会话不同 → 各自 key）/parse 规则/
  whole_site 爬取上限/实际渲染方式（`render_mode` 取 effective 合并 + force_render 之后的值）。
- `username` 必入：编辑器带各自会话抓到的 HTML 可能不同，跨用户复用会把 A 的会话快照给 B。
- 只缓存 `ok` 结果（路由层约束）；值含 html 最大 ~2MB，Redis 可承载。

redis_client 未配/连不上自动 no-op（缓存是优化，不是正确性）。路由从本模块 import 薄包符号
`preview_cache_get/set` —— 测试 monkeypatch `routes.preview_cache_*`，不碰 redis_client 全局。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

PREFIX = "crawl:preview:v1:"


def _norm(v: Any) -> Any:
    """递归规范化：str 去空白、None 与空容器剔除、dict/list 逐项，返回 JSON-safe 值。"""
    if v is None:
        return None
    if isinstance(v, dict):
        out: dict[str, Any] = {}
        for k, val in v.items():
            nv = _norm(val)
            if nv is None:
                continue
            out[str(k)] = nv
        return out or None
    if isinstance(v, (list, tuple)):
        out = []
        for x in v:
            nx = _norm(x)
            if nx is None:
                continue
            out.append(nx)
        return out or None
    if isinstance(v, str):
        return v.strip()
    return v


def _sorted_strs(v: Any) -> list[str]:
    return sorted({str(x).strip() for x in (v or ()) if str(x).strip()})


def _stable_config(tenant_id: str, username: str, req: dict,
                   fetch_limit: int | None, render_mode: str) -> dict:
    """抽出影响抓取结果的规范化字段（排序稳定 → 同配置恒同 key）。"""
    src_type = str((req.get("type") or "")).strip().lower()
    cfg: dict[str, Any] = {
        "tenant": str(tenant_id or ""),
        "user": str(username or ""),
        "fetch_limit": int(fetch_limit or 0),
        "render_mode": str(render_mode or "").strip(),
        "type": src_type,
        "seeds": _sorted_strs(req.get("seeds")),
        "allowed_domains": sorted({str(x).strip().lower() for x in (req.get("allowed_domains") or [])
                                   if str(x).strip()}),
        "user_agent": str((req.get("user_agent") or "")).strip(),
        "respect_robots": bool(req.get("respect_robots", True)),
        "fetch": _norm(req.get("fetch")),
        "parse": _norm(req.get("parse")),
    }
    # 仅 whole_site 的爬取上限影响结果（其余类型这些键不读）
    if src_type == "whole_site":
        crawl = req.get("crawl") or {}
        cfg["crawl"] = {
            "max_depth": int(crawl.get("max_depth") or 0),
            "max_pages": int(crawl.get("max_pages") or 0),
            "min_content_len": int(crawl.get("min_content_len") or 0),
        }
    return {k: v for k, v in cfg.items() if v is not None}


def cache_key(tenant_id: str, username: str, req: dict,
              fetch_limit: int | None, render_mode: str) -> str:
    """稳定 key：规范化字段 canonical JSON → sha1。`render_mode` 应为最终生效值。"""
    cfg = _stable_config(tenant_id, username, req, fetch_limit, render_mode)
    raw = json.dumps(cfg, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return PREFIX + hashlib.sha1(raw.encode("utf-8")).hexdigest()


def preview_cache_get(key: str) -> Any | None:
    """命中返回上次缓存值（dict），未命中 / Redis 不可用返回 None。"""
    from ..utils.redis_client import cache_get
    return cache_get(key)


def preview_cache_set(key: str, value: Any, ttl: int | None = None) -> bool:
    """写缓存（ttl 缺省用 settings.redis_snapshot_cache_ttl=300s）；不可用 no-op 返回 False。"""
    from ..utils.redis_client import cache_set
    return cache_set(key, value, ttl=ttl)
