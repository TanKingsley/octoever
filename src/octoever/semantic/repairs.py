"""已知「出厂语义指标口径写错」的就地修复（幂等）。

🔴 为什么需要这一层：技能包装配器（`skill_packs/installer.py`）按**名字**去重 ——
同名行一律算 `skipped`。所以上一版行业包把口径写错的指标，**重新导入包也修不好**，
而界面上看不出任何区别（指标还在、还能查，只是数一直错）。

这与 `api/deps.py::_LEGACY_SEED_TAGS` 是同一类陷阱：种子化之后改代码默认值，
存量行原地不动且**零报错**。那套用「摘要证明没人编辑过」来判；这里更窄：
**只认逐字等于旧口径的行**（名字 + 表 + 表达式 + 旧过滤串**四条全中**）。
用户自己改过的行（哪怕同名）一个字都不动。

⛔ 不要把它写成"每次启动全量重刷语义库"：那会把用户的编辑冲掉。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

#: 每条 = 一个指标的旧口径 → 新口径。
#:
#: 🔴 形状：`match` **每一列都必须逐字命中**（名字 + 表 + 表达式 + 过滤串），`set` 只写要改的列。
#: 早期只有"改过滤串"一种修法（`old_filter`/`new_filter`），两个坏指标要改的是 `expr` 与
#: `default_table` ⇒ 泛化成 `match`/`set`。**安全性质没变**：`match` 少写一个字段，
#: 就等于放宽到"用户改过的行也会被冲掉"。
KNOWN_FIXES: tuple[dict, ...] = (
    {
        "name": "冻结账户数",
        "match": {
            "default_table": "case_account",
            "expr": "COUNT(*)",
            "default_filter": "freeze_status = '冻结'",
        },
        "set": {"default_filter": "freeze_status = 2"},
        "why": ("freeze_status 是 tinyint（1止付 2冻结 3未登记含义），拿中文字面量比较"
                "恒不成立 ⇒ 该指标一直是 0（真库实测有 46 个冻结账户）"),
    },
    {
        # 2026-11-28 实测：expr 只数 case_status=3，而过滤是 IN (2,3) ⇒ 两者取交集，
        # 结果恒等于「已结案数」（真库 147，真破案应为 158+147=305）。出厂定义是 COUNT(*)。
        "name": "破案数",
        "match": {
            "default_table": "case_info",
            "expr": "SUM(CASE WHEN case_status = 3 THEN 1 ELSE 0 END)",
            "default_filter": "case_status IN (2, 3)",
        },
        "set": {"expr": "COUNT(*)"},
        "why": ("表达式只数 case_status=3 而过滤允许 2 或 3 ⇒ 两条件交集只有 3，"
                "「破案数」与「已结案数」恒同值"),
    },
    {
        # 2026-11-28 实测：default_table 里混进了别名 'case_info i' ⇒ build_metric_sql
        # 直接 400「默认表名不合法」，这个指标**任何屏都取不到数**（模型也会撞）。
        "name": "已结案数",
        "match": {
            "default_table": "case_info i",
            "expr": "SUM(CASE WHEN i.case_status = 3 THEN 1 ELSE 0 END)",
            "default_filter": "case_status = 3",
        },
        "set": {"default_table": "case_info", "expr": "COUNT(*)"},
        "why": ("default_table 把表别名一起写进去了（'case_info i'）⇒ 取数 400；"
                "表达式也退化成 SUM(CASE …)，出厂定义是 COUNT(*) + case_status = 3"),
    },
)

#: `match` / `set` 只许动这三列。导入期对一次账：
#: 写错列名时 `getattr(model, "typo")` **不报错**、比较结果恒假 ⇒ 修复静默不生效。
_REPAIRABLE_COLS = frozenset({"default_table", "expr", "default_filter"})
for _fx in KNOWN_FIXES:  # noqa: S101  —— 约束是代码自带的不变量，不是用户输入
    assert _fx["set"] and set(_fx["set"]) <= _REPAIRABLE_COLS, \
        f"repairs: 非法修复列 {sorted(_fx['set'])}"
    assert _fx["match"] and set(_fx["match"]) <= _REPAIRABLE_COLS, \
        f"repairs: {_fx['name']} 的 match 列不合法 {sorted(_fx['match'])}"


#: 已下线的包 → 并入的包。2026-11-01 用户拍板：「不要既有公安，也有反诈吧。都归档到公安当中」。
LEGACY_PACK_MERGES: dict[str, str] = {"anti-fraud": "public-security"}

#: 合并**之前** `public-security` 的版本。只用于「只装过反诈」的空间：
#: 补一条这个版本的装载记录，chip 才会显示「可更新」，点击才能把缺的公安条目补上。
#: ⛔ 不能直接写新版本：那样界面会说「已是最新」，而它其实一条公安术语都没有。
_MERGE_BASELINE_VERSION = "1.0.0"


def merge_legacy_packs() -> list[dict]:
    """把已下线包的**行**改标到新包，并合并租户的装载记录（幂等）。

    🔴 为什么光改目录不够：存量空间里那些行的 `pack_id` 还是旧 id ——
    包的清单以 `PACK_META` 为准，旧包一删，这些行就**不属于任何包**了：
    界面上看不见来源，卸载也按新 id 删不到它们（永远留在库里）。
    """
    from sqlalchemy import update

    from ..models.base import get_meta_session
    from ..models.semantic import SemanticMetric, SemanticRelation, SemanticTerm

    out: list[dict] = []
    session = get_meta_session()
    try:
        for old, new in LEGACY_PACK_MERGES.items():
            moved = 0
            for model in (SemanticTerm, SemanticMetric, SemanticRelation):
                res = session.execute(
                    update(model).where(model.pack_id == old).values(pack_id=new)
                )
                moved += int(res.rowcount or 0)
            session.commit()
            out.append({"from": old, "to": new, "rows": moved})
            if moved:
                logger.info(f"🔧 技能包合并: {old} → {new}，改标 {moved} 行")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    # 装载记录：删旧键；缺新键就补一条**合并前基线**（见常量注释）。
    try:
        from ..utils.tenant_packs import get_packs, record_install
        from ..utils.tenant_store import get_tenant_store

        store = get_tenant_store()
        for tenant in store.list_all():
            # 逐个空间兜底：某一个空间的记录形状坏掉，不该让后面的空间全部漏合并。
            try:
                packs = get_packs(tenant.id)
                touched = False
                for old, new in LEGACY_PACK_MERGES.items():
                    if old not in packs:
                        continue
                    store.remove_skill_packs(tenant.id, [old])
                    touched = True
                    if new not in packs:
                        record_install(tenant.id, new, _MERGE_BASELINE_VERSION, by="merge")
                if touched:
                    out.append({"tenant": tenant.id, "records": "merged"})
            except Exception as e:  # noqa: BLE001  单个空间失败不连坐其余
                logger.warning(f"⚠️  空间 {tenant.id} 的技能包装载记录合并失败: {e}")
    except Exception as e:  # noqa: BLE001  记录合并失败不该拦住启动
        logger.warning(f"⚠️  技能包装载记录合并失败（行已改标，可手动重装）: {e}")
    return out


def repair_known_metrics() -> list[tuple[str, int]]:
    """把所有租户里**逐字还是旧口令**的指标行改成新口径。

    返回 `[(指标名, 实际改了行数)]`。第二次调用必为 0（幂等）。
    逐条 commit：一条失败不连坐其余条目；失败向上抛，由调用方决定是否致命。
    """
    from sqlalchemy import update

    from ..models.base import get_meta_session
    from ..models.semantic import SemanticMetric

    out: list[tuple[str, int]] = []
    session = get_meta_session()
    try:
        for fx in KNOWN_FIXES:
            conds = [SemanticMetric.name == fx["name"]]
            for col, val in fx["match"].items():
                conds.append(getattr(SemanticMetric, col) == val)
            res = session.execute(
                update(SemanticMetric).where(*conds).values(**fx["set"])
            )
            session.commit()
            n = int(res.rowcount or 0)
            out.append((fx["name"], n))
            if n:
                logger.info(
                    f"🔧 语义指标口径修复: {fx['name']} → {fx['set']!r}（{n} 行）。"
                    f"原因：{fx['why']}"
                )
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    return out
