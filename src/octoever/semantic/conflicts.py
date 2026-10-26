"""语义层的「表面形式」冲突检测（账本 O-10#2）。

## 为什么需要

术语 / 指标都有 `name` + `aliases`（逗号串）。这些串是**模型认词的唯一依据**：
提示词里同时出现两条都说自己叫「收入」的条目，模型就无法判断该用哪个口径 ——
而它不会报错，只会挑一个看起来像的，返回一个「看起来对」的数。

以前**零检查**：两个条目可以共用同一个别名、术语和指标可以同名，谁都不拦。

## 口径（刻意最小，别扩成 O-7 的完整闸门）

- **表面形式 = 名字 + 每个别名**；比较时**小写 + 去空白**，回显保留原文。
- **跨实体唯一**：术语与指标共用同一张「已占用」表 —— 术语「收入」与指标「收入」
  对模型是同一个词，撞了就是真的会互相干扰。
- 别名切分**与检索端同一套**（[`resolver.py:120`](resolver.py) 的 `aliases.split(",")`）：
  这里多认一种分隔符，就会拦下一个检索端根本不会匹配的「冲突」。
- 空串 / 纯空白不算占位（⛔ 别让「没填别名」互相撞）。

## 什么时候拦

- **新建**：名字或别名撞了别人的 ⇒ 409，把撞的是谁说出来。
- **更新**：只有 payload **改到了 name / aliases** 才检查。改分类、改发布状态这些
  不碰表面形式的编辑不该被历史冲突卡住（批量移动分类就是走这条 PUT）。
- 存量冲突不回溯阻断（那是 O-7 的导入闸门 + 体检报告的事）：`/semantic/lint` 会把
  已有的重复列出来，人自己决定留哪个。
"""

from __future__ import annotations

from typing import Any, Iterable

#: 别名分隔符 —— 🔴 必须与 `resolver.py` 的 `aliases.split(",")` 一致（见模块 docstring）。
ALIAS_SEP = ","

KIND_LABELS = {"term": "术语", "metric": "指标"}


def split_aliases(aliases: Any) -> list[str]:
    """`"GMV, 成交额"` → `["GMV", "成交额"]`（去空白、丢空串）。"""
    if not aliases:
        return []
    return [part.strip() for part in str(aliases).split(ALIAS_SEP) if part.strip()]


def surface_forms(name: Any, aliases: Any) -> list[str]:
    """一条语义条目占用的所有「词」：名字 + 别名，按小写去重，保留首次出现的写法。"""
    seen: set[str] = set()
    out: list[str] = []
    candidates = []
    if isinstance(name, str) and name.strip():
        candidates.append(name.strip())
    candidates.extend(split_aliases(aliases))
    for form in candidates:
        key = form.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(form)
    return out


def _iter_objects(store) -> Iterable[tuple[str, Any]]:
    """`(kind, 条目对象)` —— 需要读 `standard_code` 这类属性时用。"""
    for term in getattr(store, "terms", None) or ():
        yield "term", term
    for metric in getattr(store, "metrics", None) or ():
        yield "metric", metric


def iter_entries(store) -> Iterable[tuple[str, str, str, str]]:
    """`(kind, id, name, aliases)` —— 术语在前、指标在后（报错时优先报术语）。"""
    for term in getattr(store, "terms", None) or ():
        yield "term", str(getattr(term, "id", "") or ""), str(getattr(term, "name", "") or ""), \
            str(getattr(term, "aliases", "") or "")
    for metric in getattr(store, "metrics", None) or ():
        yield "metric", str(getattr(metric, "id", "") or ""), str(getattr(metric, "name", "") or ""), \
            str(getattr(metric, "aliases", "") or "")


def find_conflicts(store, name: Any, aliases: Any, exclude_id: str | None = None) -> list[dict]:
    """`name` / `aliases` 与库里其它条目撞了哪些词。自带的那条（`exclude_id`）不算。"""
    mine = {form.lower(): form for form in surface_forms(name, aliases)}
    if not mine:
        return []
    conflicts: list[dict] = []
    for kind, oid, oname, oaliases in iter_entries(store):
        if exclude_id and oid == exclude_id:
            continue
        for form in surface_forms(oname, oaliases):
            if form.lower() in mine:
                conflicts.append({"form": form, "kind": kind, "id": oid, "name": oname})
    return conflicts


def conflict_message(conflicts: list[dict]) -> str:
    """给用户看的一句话：撞的是谁、哪个词。⛔ 别只说「有冲突」——他不知道去哪改。"""
    first = conflicts[0]
    label = KIND_LABELS.get(first["kind"], first["kind"])
    msg = f"「{first['form']}」已经被{label}「{first['name']}」占用"
    if len(conflicts) > 1:
        msg += f"（另有 {len(conflicts) - 1} 处冲突）"
    msg += "。同一个词只能指向一个口径，请改名或换个别名。"
    return msg


def find_all_conflicts(store) -> list[dict]:
    """存量体检：把库里「两个及以上条目共用同一个词」的组全部列出来。

    返回 `[{form, entries: [{kind, id, name}, …]}]`，按首次出现顺序。
    ⚠️ 保存时拦的是**新**冲突；这里负责**已有**的 —— 两条都在库里的历史数据，
    不列出来就永远没人知道。
    """
    owners: dict[str, dict] = {}
    for kind, oid, oname, oaliases in iter_entries(store):
        for form in surface_forms(oname, oaliases):
            key = form.lower()
            group = owners.setdefault(key, {"form": form, "entries": []})
            group["entries"].append({"kind": kind, "id": oid, "name": oname})
    return [g for g in owners.values() if len(g["entries"]) > 1]


def find_dup_codes(store, attr: str = "standard_code") -> list[dict]:
    """编号（值域编码）重复：`[{code, entries:[{kind,id,name}]}]`。

    v1 模型**没有** `standard_code` 列 ⇒ `getattr` 一律为空 ⇒ 恒返回 `[]`。
    这样写的用意：字段哪天真加上，这段自动开始工作 —— ⛔ 别再留
    `if hasattr(...): pass` 那种「看着有、实际没有」的死分支。
    """
    owners: dict[str, dict] = {}
    for kind, obj in _iter_objects(store):
        code = str(getattr(obj, attr, "") or "").strip()
        if not code:
            continue
        owners.setdefault(code, {"code": code, "entries": []})["entries"].append(
            {"kind": kind, "id": str(getattr(obj, "id", "") or ""),
             "name": str(getattr(obj, "name", "") or "")})
    return [g for g in owners.values() if len(g["entries"]) > 1]
