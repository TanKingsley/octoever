"""技能包装卸（④）—— 安装 / 升级 / 卸载。

本模块**不碰 SQL、不碰 session**：所有库操作都经 `SemanticStore`（内容行）与
`utils.tenant_packs`（装载记录）。这样「谁能装」「怎么鉴权」留在路由层，
「装什么」留在目录层，中间这层只管流程 —— 也让它能在没有 FastAPI 的测试里直接跑。

## 安装 = 升级（同一段代码）

口径取自设计稿 §7.3(a)：**同名跳过、新名插入，最后把记录里的版本改成新版本**。
租户改过的行（哪怕与包里的条目同名）**永远不会被覆盖** —— 它们根本没进 INSERT 分支。

## 🔴 与设计稿 §6.2 的三处偏离（见 skill-pack-design.md 的勘误）

- **M1**：设计稿说幂等键是 `(tenant_id, pack_id, name)`、已存在则 **UPDATE**。**不采用。**
  UPDATE 会把 `pack_id` 写到**用户手工建的同名行**上，卸载时 `DELETE WHERE pack_id=?`
  就把用户数据删了，正面撞 R3/D5。本实现是**撞名只跳过、绝不 UPDATE、绝不打标**。
- **M2**：设计稿说「引用面查不清就宁可不提供卸载」。已实测语义层无硬引用（详见设计稿勘误），
  故提供卸载，**不做孤儿守卫**。
- **M3**：设计稿说「同版本直接返回 `changed:0`，省掉一次写」。**不采用** —— 每次都跑逐行扫描。
  代价极低（7 包 × <100 行），换来的是「重装能修复被手工删掉的包行」。语义仍然是幂等的：
  没有缺失时 `changed == 0`、行数不增长。
"""

from __future__ import annotations

import logging

from .catalog import get_pack, preset_name_for
from .manifest import CONTENT_SECTIONS, SECTION_FIELDS, SkillPack

logger = logging.getLogger(__name__)


def _payload(section: str, row: dict) -> dict:
    """只取白名单字段建 kwargs。

    🔴 **必须过滤，不能 `**row` 直传**：`add_term` 末尾是 `Term(..., **kwargs)`，
    多一个未知键就 `TypeError`；而 `name` 由位置参数传，重复传会 `TypeError: got multiple values`。
    """
    return {k: row[k] for k in SECTION_FIELDS[section] if k in row}


def _existing_keys(store, section: str) -> set:
    """当前 store 里已有的去重键集合（术语/指标按 name，关联按 (from, to)）。"""
    if section == "terms":
        return {t.name for t in store.terms}
    if section == "metrics":
        return {m.name for m in store.metrics}
    return {(r.from_col, r.to_col) for r in store.relations}


def _row_key(section: str, row: dict):
    if section == "relations":
        return (row.get("from_col") or "", row.get("to_col") or "")
    return row.get("name") or ""


def install(tenant_id: str, pack_id: str, by: str = "") -> dict | None:
    """安装或升级一个包。未知 `pack_id` 返回 **None**（由路由层转 404）。

    返回 `{"status","pack_id","name","version","version_before","changed","added","skipped"}`。
    `changed` = 本次真正新增的行数；**第二次装同版本且无缺失时必为 0**（设计稿 §12-2 的断言面）。
    """
    pack: SkillPack | None = get_pack(pack_id)
    if pack is None:
        return None

    from ..semantic.store import get_semantic_store
    from ..utils.tenant_packs import installed_version, record_install

    version_before = installed_version(tenant_id, pack_id)
    store = get_semantic_store(tenant_id)
    store.ensure_loaded()

    # 🔴 先快照「装之前已有什么」，再逐条比对。这是 M1 的实现点：
    # 命中快照 ⇒ 那行是**用户自己的**（或上一次装留下的），跳过且**不打标**。
    before = {s: _existing_keys(store, s) for s in CONTENT_SECTIONS}
    added = {s: 0 for s in CONTENT_SECTIONS}
    skipped = {s: 0 for s in CONTENT_SECTIONS}

    for section in CONTENT_SECTIONS:
        for row in pack.rows(section):
            key = _row_key(section, row)
            if key in before[section]:
                skipped[section] += 1
                continue
            kw = _payload(section, row)
            # 来源列只在**这一条 INSERT** 上出现，且只有 installer 会传
            # （用户可写的 schema 白名单里没有这两个键，见 api/schemas.py）。
            kw["pack_id"] = pack.id
            kw["pack_version"] = pack.version
            if section == "terms":
                store.add_term(key, **kw)
            elif section == "metrics":
                store.add_metric(key, **kw)
            else:
                store.add_relation(key[0], key[1], **kw)
            added[section] += 1

    # ---- 互斥约束（装完术语之后，按名字 → id 解析） ----
    # 🔴 **两端都必须属于这个包**（`pack_id == pack.id`）。撞名跳过的那一头是**用户自己的**
    # 术语，把包里的互斥挂上去，卸载时按 `gone_term_ids` 一删就把用户的约束带走了。
    # 计数单独一个键，**不塞进 `added`**：那条三元组的形状被用例与前端钉着
    # （`changed == added["terms"] + added["metrics"] + added["relations"]`）。
    exclusions_added = 0
    by_name = {t.name: t for t in store.terms if t.pack_id == pack.id}
    for ex in pack.exclusions:
        a = by_name.get(ex.get("a") or "")
        b = by_name.get(ex.get("b") or "")
        if a is None or b is None or a.id == b.id:
            continue                      # 术语没装上（被改名/被跳过）⇒ 这条约束不成立
        before_pair = store.find_exclusion(a.id, b.id)
        store.add_exclusion(a.id, b.id, reason=ex.get("reason") or "",
                            pack_id=pack.id, pack_version=pack.version)
        if before_pair is None:
            exclusions_added += 1

    changed = sum(added.values())
    record = record_install(tenant_id, pack.id, pack.version, by)

    if changed or exclusions_added:
        logger.info(
            f"📦 技能包安装: tenant={tenant_id}, pack={pack.id} v{pack.version}, "
            f"added={added}, skipped={skipped}, exclusions={exclusions_added}"
        )
    else:
        logger.info(f"📦 技能包已是最新（无新增）: tenant={tenant_id}, pack={pack.id} v{pack.version}")

    return {
        "status": "ok",
        "pack_id": pack.id,
        "name": pack.name,
        "version": pack.version,
        "version_before": version_before,
        "changed": changed,
        "added": added,
        "skipped": skipped,
        "exclusions_added": exclusions_added,
        "installed_at": record.get("installed_at", ""),
    }


def uninstall(tenant_id: str, pack_id: str) -> dict:
    """卸载一个包：删掉**它带来的**内容行 + 删掉装载记录。

    - 未知 / 从未装过的 `pack_id`：**不报 404**，返回 removed 全 0（幂等，设计稿 §10）。
      卸载接口报 404 会让「已经卸载干净了，再点一次」变成一个错误弹窗。
    - 手工创建的行（`pack_id IS NULL`）**永不触碰**（R3/D5）。
    - 🔴 `needs_reload` 由 `SemanticStore.delete_by_pack` 内部完成 —— 库删完后内存缓存必须跟着刷，
      否则用户看到的是「点了卸载没反应」（本批最易漏的一处）。
    """
    from ..semantic.store import get_semantic_store
    from ..utils.tenant_store import get_tenant_store

    store = get_semantic_store(tenant_id)
    removed = store.delete_by_pack(pack_id)          # 内含 reload()
    get_tenant_store().remove_skill_packs(tenant_id, [pack_id])

    logger.info(f"📦 技能包卸载: tenant={tenant_id}, pack={pack_id}, removed={removed}")
    return {
        "status": "ok",
        "pack_id": pack_id,
        "preset": preset_name_for(pack_id) or "",
        "removed": removed,
        "removed_total": sum(removed.values()),
    }
