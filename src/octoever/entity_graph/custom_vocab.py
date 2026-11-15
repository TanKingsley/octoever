"""平台追加的关系词表（P1）——「只增改 custom，标准 14 种仍代码内置」。

## 存哪、谁读

- 存 `platform_settings['entity_graph_custom_kinds']`（JSON；零新表，与
  `prompt_gray` / `mcp_ext` 同一种落法）。
- **每个研判请求读一次**，经 `vocab.set_extra()` 装进 ContextVar；请求结束复位。
  ⇒ 管理员改完下一次请求即生效，且两个空间并发时各拿各的副本。

## 三条口径

1. 🔴 **词表仍只约束「怎么画」**，⛔ 不生成 SQL；这里新增的 kind 不会扩大可查范围。
2. 🔴 **标准 14 种不可改**：key 与标准冲突 / 与 `custom` 冲突 ⇒ 整份配置不生效
   （只记 warning，按「没有追加」跑）。部分生效会让图例与实际合并规则对不上。
3. 🔴 **颜色只收语义 token**（`blue` / `violet` …），⛔ 不收 hex —— 深色模式下
   hex 会变成「底没变、字变了」那类混白（见 `dark-mode-adaptation-gaps`）。
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from . import vocab

logger = logging.getLogger(__name__)

__all__ = [
    "KEY",
    "MAX_KINDS",
    "SPEC_KEYS",
    "load",
    "load_edges",
    "normalize",
    "save",
]

#: `platform_settings` 的键。改名 = 数据迁移，⛔ 别改。
KEY = "entity_graph_custom_kinds"

#: 上限：再多就不是「补充几条」，而是把词表当地图编辑了。
MAX_KINDS = 50

#: 一条自定义关系允许的键（多一个都拒 —— 拼错的键静默无效最难查）。
SPEC_KEYS = frozenset({"key", "label", "sources", "targets", "directed", "attrs", "token"})

_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
_ATTR_RE = re.compile(r"^[a-z][a-z0-9_]{0,15}$")
_MAX_LABEL = 12
_MAX_ATTRS = 8


def _bad(msg: str) -> ValueError:
    return ValueError(msg)


def _str_list(value: Any, where: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise _bad(f"{where} 必须是非空数组")
    out: list[str] = []
    for item in value:
        s = str(item or "").strip().lower()
        if s not in vocab.NODE_KEYS:
            raise _bad(f"{where} 里有未知节点类型 '{item}'"
                       f"（可用：{'/'.join(sorted(vocab.NODE_KEYS))}）")
        if s not in out:
            out.append(s)
    return out


def _one(raw: Any, idx: int, seen: set[str]) -> dict:
    where = f"第 {idx + 1} 条"
    if not isinstance(raw, dict):
        raise _bad(f"{where}必须是对象")
    extra = set(raw) - SPEC_KEYS
    if extra:
        raise _bad(f"{where}有多余键：{'、'.join(sorted(extra))}")
    key = str(raw.get("key") or "").strip().lower()
    if not _KEY_RE.match(key):
        raise _bad(f"{where}的 key 必须是小写字母开头的 2~32 位（字母/数字/下划线），"
                   f"收到 '{key}'")
    if key in vocab.EDGE_KIND_KEYS or key == vocab.CUSTOM_KIND:
        raise _bad(f"{where}的 key '{key}' 与标准关系重名（标准关系不可改）")
    if key in seen:
        raise _bad(f"{where}的 key '{key}' 重复")
    seen.add(key)

    label = str(raw.get("label") or "").strip()
    if not label:
        raise _bad(f"{where}的 label 不能为空")
    if len(label) > _MAX_LABEL:
        raise _bad(f"{where}的 label 超过 {_MAX_LABEL} 字")

    sources = _str_list(raw.get("sources"), f"{where}的 sources")
    targets = _str_list(raw.get("targets"), f"{where}的 targets")

    directed = raw.get("directed", True)
    if not isinstance(directed, bool):
        raise _bad(f"{where}的 directed 必须是布尔")

    token = str(raw.get("token") or "slate").strip().lower()
    if token not in vocab.TOKENS:
        raise _bad(f"{where}的 token '{token}' 不在可选色里"
                   f"（{'/'.join(sorted(vocab.TOKENS))}）")

    attrs_raw = raw.get("attrs") or {}
    if not isinstance(attrs_raw, dict):
        raise _bad(f"{where}的 attrs 必须是对象（属性名 → 聚合方式）")
    attrs: dict[str, str] = {}
    for name, mode in attrs_raw.items():
        an = str(name or "").strip().lower()
        if not _ATTR_RE.match(an):
            raise _bad(f"{where}的属性名 '{name}' 不合法（小写字母开头，≤16 位）")
        am = str(mode or "").strip().lower()
        if am not in vocab.ATTR_MODES:
            raise _bad(f"{where}的属性 '{an}' 聚合方式 '{mode}' 不在可选值里"
                       f"（{'/'.join(sorted(vocab.ATTR_MODES))}）")
        if an in attrs:
            raise _bad(f"{where}的属性 '{an}' 重复")
        attrs[an] = am
    if len(attrs) > _MAX_ATTRS:
        raise _bad(f"{where}的属性超过 {_MAX_ATTRS} 个")

    return {"key": key, "label": label, "sources": sources, "targets": targets,
            "directed": directed, "attrs": attrs, "token": token}


def normalize(raw: Any) -> list[dict]:
    """严格校验并归一。任何一条不合法 ⇒ 抛 `ValueError`（整份不生效）。"""
    if raw is None:
        return []
    items = raw.get("kinds") if isinstance(raw, dict) else raw
    if items is None:
        return []
    if not isinstance(items, list):
        raise _bad("自定义关系必须是一个数组")
    if len(items) > MAX_KINDS:
        raise _bad(f"自定义关系最多 {MAX_KINDS} 条（收到 {len(items)} 条）")
    seen: set[str] = set()
    return [_one(item, idx, seen) for idx, item in enumerate(items)]


def load() -> list[dict]:
    """读当前配置。坏值/读库失败 ⇒ `[]` + warning（按「没有追加」跑，不炸取数）。"""
    from ..utils.settings_store import get_override

    raw = get_override(KEY)
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return normalize(data)
    except Exception as e:  # noqa: BLE001 —— 配置坏了也要能继续研判
        logger.warning("研判图谱：自定义关系配置无效，本次按「没有追加」处理：%s", e)
        return []


def load_edges() -> tuple[vocab.EdgeKind, ...]:
    """给 `vocab.set_extra()` 用：把配置变成词表条目。"""
    out = []
    for spec in load():
        out.append(vocab.custom_edge(
            key=spec["key"], label=spec["label"], sources=spec["sources"],
            targets=spec["targets"], attrs=spec["attrs"],
            directed=spec["directed"], token=spec["token"]))
    return tuple(out)


def save(raw: Any) -> list[dict]:
    """严格校验后落库，返回归一后的清单。不合法 ⇒ `ValueError`，库不动。"""
    from ..utils.settings_store import set_override

    kinds = normalize(raw)
    set_override(KEY, json.dumps({"kinds": kinds}, ensure_ascii=False))
    return kinds
