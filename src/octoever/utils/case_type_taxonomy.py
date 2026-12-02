"""警情类型主数据（四级 taxonomy）—— 解析 / 归一 / 版本指纹。

输入形状（用户提供的 `警情类型数据.txt`）：

```json
{"case_mapping_dict": {
  "刑事类警情": {
    "侵犯财产权利": {
      "电信网络诈骗": ["刷单返利", "冒充电商物流客服", ...]
    }
  }
}}
```

输出是**扁平节点表**：每个中文路径都成为节点；叶节点可再往下没有列表。

可选别名表（清洗重复/错字，⛔ 事后改库）：

```json
{"case_mapping_dict": {...}, "aliases": {"行政类警情": "行政（治安）类警情"}}
```

三条口径：

1. **node_id 稳定**：由完整中文 path 哈希得到，⛔ 不依赖数据库自增 id；
2. **behavior_key 是硬门主轴**：刑事/行政同叶名（如“盗窃”）得到同一个 key；
3. **linkable**：交通/纠纷/咨询/投诉/求助/社会联动等默认不进 S 线；
   名称以“其他/未分类/未知”开头的节点也不作为可合并叶节点。

⚠️ 本模块只做纯函数解析；持久化 / 租户映射 / 硬门接线在后续批次。
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import Any

__all__ = [
    "DEFAULT_PATH",
    "Taxonomy",
    "default_path",
    "get_taxonomy",
    "load_file",
    "node",
    "parse",
]

#: 主数据默认落点（仓库内 JSON 为源；表/启动同步是后续批次）。
DEFAULT_PATH = Path("data") / "taxonomy" / "case_type_taxonomy.json"

#: 这些顶层是“可串并”的业务域；其余默认只做统计，不进 S 线。
_LINKABLE_TOP = frozenset({"刑事类警情", "行政（治安）类警情"})
#: 这些前缀是“无行为含义”的聚合节点，不参与 behavior_key 合并。
_NON_BEHAVIOR_PREFIX = ("其他", "未分类", "未知", "其它")


def _clean(value: Any) -> str:
    text = str(value or "").replace("﻿", "")
    return re.sub(r"\s+", " ", text).strip()


def _hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def _behavior_name(name: str) -> str:
    name = _clean(name)
    for prefix in _NON_BEHAVIOR_PREFIX:
        if name.startswith(prefix):
            return ""
    return name


def _node_id(path: tuple[str, ...]) -> str:
    return "ct_" + _hash("/".join(path))


class Taxonomy:
    """解析后的扁平节点表 + 层级树。"""

    def __init__(self, nodes: dict[str, dict], version: str):
        self.nodes = nodes
        self.version = version

    def get(self, node_id: str) -> dict | None:
        return self.nodes.get(node_id)

    def children(self, parent_id: str) -> list[dict]:
        out = [n for n in self.nodes.values() if n.get("parent_id") == parent_id]
        return sorted(out, key=lambda n: (int(n.get("level") or 0),
                                          str(n.get("name") or "")))

    def tree(self) -> list[dict]:
        roots = [n for n in self.nodes.values() if not n.get("parent_id")]
        roots.sort(key=lambda n: (int(n.get("level") or 0), n.get("name") or ""))
        for node in self.nodes.values():
            node["children"] = self.children(node["node_id"])
        return roots


def _make_node(path: tuple[str, ...], *, domain: str, parent_id: str | None,
               name: str) -> dict:
    level = len(path)
    node_id = _node_id(path)
    behavior = ""
    if _behavior_name(name):
        # 父级 + 叶名：刑事/行政同叶名共享同一个 behavior_key。
        parent_name = _clean(path[-2]) if len(path) >= 2 else ""
        behavior = "behavior:" + "/".join(x for x in (parent_name, name) if x)
    linkable = domain in _LINKABLE_TOP and bool(_behavior_name(name))
    return {
        "node_id": node_id,
        "parent_id": parent_id,
        "path": "/".join(path),
        "path_label": "/".join(path),
        "level": level,
        "name": name,
        "domain": domain,
        "behavior_key": behavior,
        "linkable": linkable,
    }


def _canonical(name: str, aliases: dict[str, str]) -> str:
    """别名归一（支持链式）；环引用在重复项处截断，⛔ 死循环。"""
    current = _clean(name)
    seen: set[str] = set()
    while current in aliases and current not in seen:
        seen.add(current)
        current = aliases[current]
    return current


def _walk_value(value: Any, path: tuple[str, ...], domain: str,
                out: dict[str, dict], parent_id: str | None,
                aliases: dict[str, str]) -> None:
    """递归展开 `{名称: 子字典}` 或 `{名称: [叶名, ...]}`。"""
    if isinstance(value, dict):
        for raw_name, child in value.items():
            name = _canonical(raw_name, aliases)
            if not name:
                continue
            node = _make_node(path + (name,), domain=domain,
                              parent_id=parent_id, name=name)
            out[node["node_id"]] = node
            _walk_value(child, path + (name,), domain, out, node["node_id"],
                        aliases)
        return
    if isinstance(value, (list, tuple)):
        for raw_name in value:
            name = _canonical(raw_name, aliases)
            if not name:
                continue
            node = _make_node(path + (name,), domain=domain,
                              parent_id=parent_id, name=name)
            out[node["node_id"]] = node
        return
    # 标量（不应该出现）⇒ 忽略，⛔ 把字符串当节点名之外的输入猜结构。


def parse(raw: Any) -> Taxonomy:
    """把 JSON 对象解析为 `Taxonomy`。⛔ 不读库、⛔ 不写库。"""
    if isinstance(raw, dict) and "case_mapping_dict" in raw:
        block = raw["case_mapping_dict"]
    else:
        # 兼容直接把映射对象当根传入；但 key 存在而值非法 ⇒ 空树，
        # ⛔ 不要拿整个包装对象当节点树（会造出一个假的 `case_mapping_dict` 根节点）。
        block = raw if isinstance(raw, dict) else {}
    if not isinstance(block, dict):
        block = {}
    aliases: dict[str, str] = {}
    if isinstance(raw, dict) and isinstance(raw.get("aliases"), dict):
        for old, new in raw["aliases"].items():
            src, dst = _clean(old), _clean(new)
            if src and dst and src != dst:
                aliases[src] = dst
    out: dict[str, dict] = {}
    for raw_top, categories in block.items():
        top = _canonical(raw_top, aliases)
        if not top:
            continue
        domain = top
        root = _make_node((top,), domain=domain, parent_id=None, name=top)
        out[root["node_id"]] = root
        _walk_value(categories, (top,), domain, out, root["node_id"], aliases)
    fingerprint = hashlib.sha1(
        "\n".join(sorted(
            "|".join([n["node_id"], n["parent_id"] or "", n["path_label"],
                      n["behavior_key"], str(bool(n["linkable"]))])
            for n in out.values())).encode("utf-8")).hexdigest()[:16]
    return Taxonomy(out, fingerprint)


def default_path() -> Path:
    """默认主数据路径（相对仓库根，而不是进程 CWD）。"""
    from ..config import settings

    return Path(settings.project_root) / DEFAULT_PATH


def _json_text(text: str) -> str:
    """把从办公软件/聊天窗口粘出来的 Unicode 空白折成 JSON 认的普通空格。

    🔴 这类文件最常见的坏法不是缺括号，而是缩进里混了 **NBSP（U+00A0）**：
    `json.loads` 在第 2 行第 1 列报「Expecting property name」，看起来像结构坏了。
    """
    text = text.replace("﻿", "")
    for ch in (" ", " ", " ", "　"):
        text = text.replace(ch, " ")
    return text


def load_file(path: str | Path | None = None) -> Taxonomy:
    """读 JSON 文件；文件不存在 ⇒ 返回空 taxonomy（调用方如实显示“未导入”）。"""
    p = Path(path) if path is not None else default_path()
    if not p.exists():
        return Taxonomy({}, "")
    return parse(json.loads(_json_text(p.read_text(encoding="utf-8-sig"))))


@lru_cache(maxsize=1)
def get_taxonomy() -> Taxonomy:
    """进程级只读主数据。文件不存在 ⇒ 空树；⛔ 不在这里写库。"""
    return load_file()


def node(node_id: str) -> dict | None:
    return get_taxonomy().get(str(node_id or ""))
