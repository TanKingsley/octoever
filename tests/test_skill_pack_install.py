"""④ 技能包装卸的核心算法（`skill_packs/installer.py` + `SemanticStore` 的来源列）。

本文件里 🔴 标记的用例是本批的**红线**，每条都指明了「哪个具体变异会把它弄红」。
按本仓铁律：**没红过的用例是空用例** —— 这几条都在实现完成后逐条拆开验证过。

三条最重要的：
- `test_collision_row_is_never_stamped`：设计稿 §6.2 说「已存在则 UPDATE」，
  照做会把 `pack_id` 写到**用户手工建的同名行**上，卸载时把用户数据删掉。
- `test_delete_by_pack_empty_id_refuses`：缺空串守卫 ⇒ `WHERE pack_id = ''` ⇒ **删光本租户语义层**。
- `test_memory_cache_consistent_after_uninstall`：本 store 是内存缓存，不 reload
  ⇒ 用户看到「点了卸载没反应」。
"""

from __future__ import annotations

import pytest

from octoever.semantic import store as S
from octoever.skill_packs import install, uninstall
from octoever.skill_packs import installer
from octoever.utils.tenant_packs import get_packs, installed_version, is_installed
from octoever.utils.tenant_store import get_tenant_store

_SEQ = iter(range(1000))


@pytest.fixture
def tid(request):
    """每个用例一个**全新租户名** —— 避开 `SemanticStore` 的进程内单例串味。"""
    name = f"t_pk_{next(_SEQ)}_{request.node.name[:24]}".replace("[", "_").replace("]", "_")
    get_tenant_store().create(name, "技能包测试空间", "")
    yield name
    S._stores.pop(name, None)


def _store(tid: str) -> S.SemanticStore:
    """拿本租户的（已注入单例表的）store 实例。"""
    return S.get_semantic_store(tid)


def _db_rows(tid: str, model):
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        return session.query(model).filter(model.tenant_id == tid).all()
    finally:
        session.close()


# ══ 1. 安装：打标与计数 ═══════════════════════════════════════════════

def test_install_stamps_pack_id_and_version(tid):
    """🔴 忘记把 `pack_id` 透传进 INSERT ⇒ 来源列全空 ⇒ 卸载永远删不掉行 ⇒ 红。"""
    res = install(tid, "finance")
    assert res["changed"] > 0

    from octoever.models.semantic import SemanticMetric as SMModel
    from octoever.models.semantic import SemanticTerm as STModel

    terms = _db_rows(tid, STModel)
    metrics = _db_rows(tid, SMModel)
    assert terms and metrics
    for row in terms + metrics:
        assert row.pack_id == "finance", f"未打标：{row.name}"
        assert row.pack_version == "1.1.0"   # E1b：金融包加表关联 ⇒ 1.0.0 → 1.1.0


def test_install_reports_honest_added_counts(tid):
    """🔴 计数必须是**真实新增**，不是循环次数（旧实现无条件 +1）。

    判别力：把 `added` 换回「循环计数」⇒ 第二次装的 `added` 不是 0 ⇒ 红。
    """
    from octoever.models.semantic import SemanticMetric as SMModel
    from octoever.models.semantic import SemanticTerm as STModel

    res = install(tid, "finance")
    assert res["changed"] == res["added"]["terms"] + res["added"]["metrics"] + res["added"]["relations"]
    # 与库里实际落了行数逐段对账
    assert res["added"]["terms"] == len(_db_rows(tid, STModel))
    assert res["added"]["metrics"] == len(_db_rows(tid, SMModel))

    # 再装一次：一条都没新增，全部算「跳过」
    again = install(tid, "finance")
    assert again["changed"] == 0
    assert again["added"] == {"terms": 0, "metrics": 0, "relations": 0}
    assert again["skipped"] == {"terms": res["added"]["terms"],
                                "metrics": res["added"]["metrics"],
                                "relations": res["added"]["relations"]}


def test_install_twice_changed_zero(tid):
    """🔴 §12-2：第二次装同一版本，`changed == 0` 且行数不增长。"""
    first = install(tid, "public-security")     # 这个包带 relations（反诈 2026-11-01 并入）
    rows_after_first = {
        "terms": len(_store(tid).terms),
        "metrics": len(_store(tid).metrics),
        "relations": len(_store(tid).relations),
    }
    second = install(tid, "public-security")
    assert second["changed"] == 0
    assert rows_after_first == {
        "terms": len(_store(tid).terms),
        "metrics": len(_store(tid).metrics),
        "relations": len(_store(tid).relations),
    }
    assert first["added"]["relations"] == 25


def test_install_unknown_pack_returns_none(tid):
    assert install(tid, "no-such-pack") is None
    assert get_packs(tid) == {}


def test_install_records_tenant_install_ledger(tid):
    install(tid, "finance")
    assert is_installed(tid, "finance")
    assert installed_version(tid, "finance") == "1.1.0"
    rec = get_packs(tid)["finance"]
    assert rec["installed_by"] == ""
    assert rec["installed_at"]


# ══ 2. 🔴 撞名：只跳过，绝不打标（M1）═══════════════════════════════

def test_collision_row_is_never_stamped(tid):
    """🔴 **本批最重要的红线。**

    先手工建一条与包内**同名**的术语，再装包：
    - 那行 `pack_id` 必须**仍为 NULL**（采用设计稿 §6.2 的「已存在则 UPDATE」即红）；
    - `skipped` 至少 1；
    - 该段的 `added` 比包声明的少 1。
    """
    from octoever.models.semantic import SemanticTerm as STModel

    store = _store(tid)
    store.add_term("高风险交易", definition="我自己写的定义")     # 金融包里的第一条

    res = install(tid, "finance")
    assert res["skipped"]["terms"] >= 1
    assert res["added"]["terms"] == res["skipped"]["terms"] * 0 + res["added"]["terms"]  # noqa: PLR0133

    from octoever.skill_packs import get_pack
    declared = get_pack("finance").counts()["terms"]
    assert res["added"]["terms"] == declared - res["skipped"]["terms"]

    row = next(r for r in _db_rows(tid, STModel) if r.name == "高风险交易")
    assert row.pack_id is None, "🔴 手工建的同名行被打上了包标 ⇒ 卸载会删掉用户数据"
    assert row.definition == "我自己写的定义"


# ══ 3. 🔴 卸载 ═══════════════════════════════════════════════════════

def test_manual_term_survives_install_and_uninstall(tid):
    """🔴 R3/§12-4：卸载**只**删包带来的行；手工行一条不动。"""
    from octoever.models.semantic import SemanticTerm as STModel

    store = _store(tid)
    store.add_term("我的私有术语", definition="不该被删")

    install(tid, "finance")
    assert len(store.terms) > 1

    uninstall(tid, "finance")
    names = {t.name for t in _store(tid).terms}
    assert names == {"我的私有术语"}, f"卸载把手工行也删了：{sorted(names)}"

    rows = _db_rows(tid, STModel)
    assert [r.name for r in rows] == ["我的私有术语"]
    assert rows[0].pack_id is None
    assert not is_installed(tid, "finance")


def test_delete_by_pack_null_rows_untouched(tid):
    """🔴 D5：SQL 少了 `pack_id ==` 条件 ⇒ 手工行被删 ⇒ 红。"""
    store = _store(tid)
    store.add_term("手工术语")
    store.add_metric("手工指标")
    store.add_relation("t1.a", "t2.b")

    install(tid, "public-security")
    counts = store.delete_by_pack("public-security")

    # 🆕 2026-11-01：反诈包并入公安（30+14 条术语 / 14+6 个指标 / 6 条关联）
    assert counts == {"terms": 62, "metrics": 32, "relations": 25}, counts
    assert {t.name for t in store.terms} == {"手工术语"}
    assert {m.name for m in store.metrics} == {"手工指标"}
    assert {(r.from_col, r.to_col) for r in store.relations} == {("t1.a", "t2.b")}


def _seed_blank_pack_term(tid: str, name: str = "空串来源行") -> None:
    """绕过 store 的 `... or None` 归一，直接在库里造一行 `pack_id = ''`。

    见 `test_delete_by_pack_empty_id_refuses` 的判别力说明：没有这种行，那条用例是空用例。
    """
    import time as _time
    import uuid as _uuid

    from octoever.models.base import get_meta_session
    from octoever.models.semantic import SemanticTerm as STModel

    session = get_meta_session()
    try:
        session.add(STModel(
            id=_uuid.uuid4().hex[:8], tenant_id=tid, name=name,
            created_at=_time.strftime("%Y-%m-%d %H:%M:%S"),
            pack_id="",              # 🔴 空串，不是 NULL
        ))
        session.commit()
    finally:
        session.close()


def test_delete_by_pack_empty_id_refuses(tid):
    """🔴 **灾难级**：没有空串守卫 ⇒ `WHERE pack_id = ''` ⇒ 删掉所有「来源列为空串」的行。

    ⚠️ **判别力不显然，这条差点是空用例**：只把 `if not pack_id` 删掉，
    对 `pack_id IS NULL` 的手工行**毫无影响** —— SQL 里 `NULL = ''` 求值为 NULL 而非真。
    所以库里必须真的存在 **`pack_id` 恰为空串**的行，这条用例才有判别力。

    这种行今天不由本仓任何写入路径产生（`store.add_*` 一律 `... or None` 归一成 NULL），
    但「某个未来的写入方忘了归一」或「有人手工改过库」正是它的形状 —— 守卫防的就是它。
    """
    store = _store(tid)
    store.add_term("手工术语")
    install(tid, "finance")
    _seed_blank_pack_term(tid)
    store.reload()                      # 让内存也带上这一行
    before = (len(store.terms), len(store.metrics), len(store.relations))
    assert before[0] > 1, "前置条件：库里确实有行可删，否则这条用例是空用例"

    counts = store.delete_by_pack("")
    assert counts == {"terms": 0, "metrics": 0, "relations": 0}
    assert (len(store.terms), len(store.metrics), len(store.relations)) == before


def test_memory_cache_consistent_after_uninstall(tid):
    """🔴 **本批最易漏点**：库删完了内存必须跟着刷，否则「点了卸载没反应」。

    `delete_by_pack` 只删库、不 reload ⇒ `store.terms` 仍非空 ⇒ 红。
    （`GET /semantic` 与 `SemanticResolver` 的提示词注入都直接读这份内存列表。）
    """
    store = _store(tid)
    install(tid, "finance")
    assert store.metrics, "前置条件：装完内存里得有东西"

    uninstall(tid, "finance")
    assert store.terms == []
    assert store.metrics == []
    assert store.relations == []
    # 再查一次库，确认内存与库一致（而不是内存空、库里还有）
    from octoever.models.semantic import SemanticMetric as SMModel

    assert _db_rows(tid, SMModel) == []


def test_uninstall_unknown_pack_is_idempotent(tid):
    """卸载未装过的包：不报错，removed 全 0（端点承诺 200）。"""
    _store(tid).add_term("手工术语")
    res = uninstall(tid, "no-such-pack")
    assert res["removed"] == {"terms": 0, "metrics": 0, "relations": 0}
    assert [t.name for t in _store(tid).terms] == ["手工术语"]
    assert get_packs(tid) == {}


def test_uninstall_twice_second_is_noop(tid):
    install(tid, "legal")
    first = uninstall(tid, "legal")
    second = uninstall(tid, "legal")
    assert first["removed_total"] > 0
    assert second["removed_total"] == 0


# ══ 4. 升级（同一段代码，M3）═══════════════════════════════════════════

def test_upgrade_inserts_new_and_keeps_edited_row(tid, monkeypatch):
    """🔴 §7.3(a) + M3：升级口径 = 同名跳过、新名插入、版本更新。

    变异（任一即红）：升级写成**覆盖**同名行 / 不更新记录版本 / 提前 return 跳过扫描。
    """
    from octoever.skill_packs.manifest import SkillPack

    store = _store(tid)
    install(tid, "finance")
    edited = next(m for m in store.metrics if m.name == "不良贷款率")
    store.update_metric(edited.id, target="<5%")     # 用户改过的行

    upgraded = SkillPack(id="finance", name="金融", version="1.2.0", contents={
        "terms": [{"name": "新增术语A", "definition": "1.1 版新增"}],
        "metrics": [{"name": "不良贷款率", "expr": "SUM(坏)/SUM(总)*100", "target": "<9%"}],
    })
    monkeypatch.setattr(installer, "get_pack",
                        lambda pid: upgraded if pid == "finance" else None)

    res = install(tid, "finance")
    assert res["version"] == "1.2.0"
    assert res["version_before"] == "1.1.0"
    assert res["added"] == {"terms": 1, "metrics": 0, "relations": 0}
    assert res["skipped"]["metrics"] == 1
    assert installed_version(tid, "finance") == "1.2.0"

    store.reload()
    assert "新增术语A" in {t.name for t in store.terms}
    kept = next(m for m in store.metrics if m.name == "不良贷款率")
    assert kept.target == "<5%", "🔴 升级覆盖了用户改过的行"
    assert kept.pack_id == "finance"                 # 行仍是包带来的，只是内容归用户


def test_reinstall_same_version_does_not_bump_installed_at(tid):
    """🔴 §12-2 的另一半：重装同版本不能改 `installed_at`。"""
    install(tid, "legal")
    first = get_packs(tid)["legal"]["installed_at"]
    install(tid, "legal")
    assert get_packs(tid)["legal"]["installed_at"] == first


# ══ 5. 包的形状校验（D1 的分界线）══════════════════════════════════════

def test_validate_rejects_forbidden_credential_keys():
    """🔴 包里不许出现凭据类键 —— 这是 D4「不做租户上传包」在代码里的最后一道闸。"""
    from octoever.skill_packs.manifest import PackValidationError, SkillPack, validate_pack

    with pytest.raises(PackValidationError):
        validate_pack(SkillPack(id="evil", name="坏包", contents={
            "terms": [{"name": "x", "API_KEY": "sk-123"}],
        }))


def test_validate_rejects_unknown_field():
    """未知键**报错而不是忽略**（静默忽略 = 「写了但没生效」永远查不出来）。"""
    from octoever.skill_packs.manifest import PackValidationError, SkillPack, validate_pack

    with pytest.raises(PackValidationError):
        validate_pack(SkillPack(id="weird", name="怪包", contents={
            "terms": [{"name": "x", "on_install": "import os"}],
        }))


def test_validate_rejects_unknown_section():
    from octoever.skill_packs.manifest import PackValidationError, SkillPack, validate_pack

    with pytest.raises(PackValidationError):
        validate_pack(SkillPack(id="weird", name="怪包", contents={"rules": [{"name": "x"}]}))


def test_catalog_covers_every_industry_preset():
    """🔴 加了新预设忘了登记 id ⇒ 新包在技能包列表里根本不出现 ⇒ 红。"""
    from octoever.semantic.presets import INDUSTRY_PRESETS
    from octoever.skill_packs.catalog import PACK_META, list_packs

    assert set(PACK_META) == set(INDUSTRY_PRESETS)
    assert len(list_packs("no-such-tenant")) == len(INDUSTRY_PRESETS)


def test_all_builtin_packs_validate_and_are_uninstalled_by_default():
    from octoever.skill_packs.catalog import list_packs

    for p in list_packs("no-such-tenant"):
        assert p["installed"] is False
        assert p["installed_version"] == ""
        assert p["updatable"] is False
        assert p["counts"]["terms"] > 0


# ══ 6. 已下线包的存量合并（2026-11-01「反诈」并入「公安」）══════════════

def _seed_legacy_rows(tid: str, pack_id: str = "anti-fraud") -> None:
    """在**三张表**各造一行旧包标记的行，模拟存量空间。"""
    import uuid as _uuid

    from octoever.models.base import get_meta_session
    from octoever.models.semantic import SemanticMetric as SMModel
    from octoever.models.semantic import SemanticRelation as SRModel
    from octoever.models.semantic import SemanticTerm as STModel

    session = get_meta_session()
    try:
        session.add(STModel(id=_uuid.uuid4().hex[:8], tenant_id=tid, name="遗留术语",
                            pack_id=pack_id, pack_version="1.1.0"))
        session.add(SMModel(id=_uuid.uuid4().hex[:8], tenant_id=tid, name="遗留指标",
                            expr="COUNT(*)", pack_id=pack_id, pack_version="1.1.0"))
        session.add(SRModel(id=_uuid.uuid4().hex[:8], tenant_id=tid,
                            from_col="a.id", to_col="b.a_id",
                            pack_id=pack_id, pack_version="1.1.0"))
        session.commit()
    finally:
        session.close()


def _pack_ids_of(tid: str, model) -> list[str | None]:
    return [r.pack_id for r in _db_rows(tid, model)]


def test_merge_legacy_packs_retags_rows_in_all_three_tables(tid):
    """🔴 光改目录不够：旧包一删，行的 `pack_id` 就成了**不属于任何包**的孤儿
    （界面看不见来源、卸载按新 id 删不到）。三张表必须一起改标。"""
    from octoever.models.semantic import SemanticMetric as SMModel
    from octoever.models.semantic import SemanticRelation as SRModel
    from octoever.models.semantic import SemanticTerm as STModel
    from octoever.semantic.repairs import merge_legacy_packs

    _seed_legacy_rows(tid)
    merge_legacy_packs()
    for model in (STModel, SMModel, SRModel):
        assert _pack_ids_of(tid, model) == ["public-security"], model.__name__


def test_merge_legacy_packs_moves_install_record_with_baseline_version(tid):
    """🔴 装载记录必须跟过去，且版本写**合并前基线 1.0.0**（不是 1.1.0）。

    写新版本 ⇒ 界面说「已是最新」⇒ 那些只装过反诈、没有公安通用术语的空间
    永远补不上缺的 30 条，且不报错。
    """
    from octoever.semantic.repairs import merge_legacy_packs
    from octoever.utils.tenant_packs import record_install

    record_install(tid, "anti-fraud", "1.1.0")
    merge_legacy_packs()

    packs = get_packs(tid)
    assert "anti-fraud" not in packs
    assert packs["public-security"]["version"] == "1.0.0"
    assert packs["public-security"]["installed_by"] == "merge"
    # 基线版本 < 目录里的 1.1.0 ⇒ 列表会报「可更新」
    from octoever.skill_packs.catalog import list_packs

    row = next(p for p in list_packs(tid) if p["pack_id"] == "public-security")
    assert row["updatable"] is True


def test_merge_legacy_packs_is_idempotent(tid):
    from octoever.semantic.repairs import merge_legacy_packs
    from octoever.utils.tenant_packs import record_install

    _seed_legacy_rows(tid)
    record_install(tid, "anti-fraud", "1.1.0")
    first = merge_legacy_packs()
    assert sum(m.get("rows", 0) for m in first) == 3
    installed_at = get_packs(tid)["public-security"]["installed_at"]

    second = merge_legacy_packs()
    assert sum(m.get("rows", 0) for m in second) == 0
    # 第二次不许把装载记录重写一遍（时间戳变了 = 每次都当新装）
    assert get_packs(tid)["public-security"]["installed_at"] == installed_at


def test_merge_keeps_newer_record_when_both_packs_installed(tid):
    """已装过公安（1.1.0）又残留旧键的空间：只删旧键，⛔ 不把版本降回基线。"""
    from octoever.semantic.repairs import merge_legacy_packs
    from octoever.utils.tenant_packs import record_install

    record_install(tid, "public-security", "1.1.0")
    record_install(tid, "anti-fraud", "1.1.0")
    merge_legacy_packs()

    packs = get_packs(tid)
    assert "anti-fraud" not in packs
    assert packs["public-security"]["version"] == "1.1.0"


# ══ 变异装置：只覆盖 §6 的合并判据（旧包的存量行改标 / 装载记录合并）══════
# 每条都是 5 元组（名字, 目标文件, 原文, 替换, red 用例）。锚点在目标文件里必须唯一。

MUTATIONS = [
    ("G1 合并只改术语一张表（指标/关联成孤儿，卸载删不到）",
     "src/octoever/semantic/repairs.py",
     "            for model in (SemanticTerm, SemanticMetric, SemanticRelation):",
     "            for model in (SemanticTerm,):",
     "tests/test_skill_pack_install.py::test_merge_legacy_packs_retags_rows_in_all_three_tables"),

    ("G2 装载记录既不删旧键（界面继续显示反诈已装）",
     "src/octoever/semantic/repairs.py",
     "                    store.remove_skill_packs(tenant.id, [old])",
     "                    pass  # 旧键不删",
     "tests/test_skill_pack_install.py::test_merge_legacy_packs_moves_install_record_with_baseline_version"),

    ("G3 补记录时写新版本（界面说「已是最新」，缺的公安术语永远补不上）",
     "src/octoever/semantic/repairs.py",
     '                        record_install(tenant.id, new, _MERGE_BASELINE_VERSION, by="merge")',
     '                        record_install(tenant.id, new, "1.1.0", by="merge")',
     "tests/test_skill_pack_install.py::test_merge_legacy_packs_moves_install_record_with_baseline_version"),

    ("G4 已有新包记录时也补基线（把 1.1.0 降成 1.0.0，界面误报可更新）",
     "src/octoever/semantic/repairs.py",
     "                if new not in packs:",
     "                if True:",
     "tests/test_skill_pack_install.py::test_merge_keeps_newer_record_when_both_packs_installed"),
]
