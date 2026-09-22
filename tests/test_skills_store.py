"""技能的存储与缓存（`utils/tenant_skills.py` + `utils/tenant_store.py` 的写侧 + `skills/store.py`）。

本文件守的是**默认值方向**与**写侧闭环**这两件事 —— 这两处都不是靠读代码能保证的：

1. **默认值方向（R1）**：`skills` 缺键 = **空集**（与 `features` 相反）。
   写反了的表现是「升级即给所有租户灌入一段指令」，而它**不在答案里** ⇒ 静默故障。
2. **写侧闭环**：写库 → 缓存失效 → 立刻读得到；键是**真删**而不是留个 `None` 占位。
   这两条坏了的表现都是「点了保存没反应 / 点了删除又回来了」，用户会反复重试。
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from octoever.skills import store as skill_store
from octoever.utils import tenant_skills as ts
from octoever.utils.tenant_features import features_of
from octoever.utils.tenant_packs import packs_of
from octoever.utils.tenant_store import get_tenant_store

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _clear_skills_cache():
    """每个用例前后清缓存 —— 用例之间不共享进程内状态。"""
    ts._skills_cache.clear()
    yield
    ts._skills_cache.clear()


@pytest.fixture
def tenant():
    store = get_tenant_store()
    store.create("t_sk", "技能测试空间")
    ts.invalidate_skills("t_sk")
    return "t_sk"


def _raw_skills(tenant_id: str):
    """**绕过缓存**直接读库，用来验证写侧真的落盘了（而不是只改了缓存）。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant as TenantModel

    session = get_meta_session()
    try:
        row = session.query(TenantModel).filter(TenantModel.tenant_id == tenant_id).first()
        return None if row is None else row.skills
    finally:
        session.close()


def _set_raw_skills(tenant_id: str, value) -> None:
    """直接写库（绕过 `skills_of` 的归一），用来模拟历史脏数据。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant as TenantModel

    session = get_meta_session()
    try:
        row = session.query(TenantModel).filter(TenantModel.tenant_id == tenant_id).first()
        row.skills = value
        session.commit()
    finally:
        session.close()


# ══ 9. 默认值方向：缺键 = 空集（R1）═══════════════════════════════════

def test_missing_null_and_dirty_all_mean_empty(tenant):
    """🔴 **缺键 / NULL / 脏 JSON 一律空集，绝不是「全开」。**

    变异：把 `skills_of` 写成 `features_of` 的调用（缺键 → 填充默认）⇒ 红。
    —— 这是本功能唯一致命失败模式：升级后每个租户都凭空多出一段指令，
    而它只活在提示词里，用户在答案里看不出来。

    三种形态都要过：**缺键**（老行刚加列）、**NULL**（显式空）、**脏 JSON**
    （手工改坏 / 老版本写进去的非 dict）。
    """
    assert ts.get_skills(tenant) == {}, "新租户缺键却没给空集"

    for dirty in (None, "垃圾字符串", [], {"sk_x": "不是 dict"}):
        _set_raw_skills(tenant, dirty)
        ts.invalidate_skills(tenant)
        got = ts.get_skills(tenant)
        assert isinstance(got, dict)
        # 脏值里的 "sk_x" 对应一个非 dict 记录 ⇒ `skill_from_record` 返回 None ⇒ 列表里没有它
        assert skill_store.list_skills(tenant) == [], f"脏值 {dirty!r} 被当成了有效技能"


def test_skills_direction_is_opposite_of_features_and_same_as_packs():
    """🔴 三个同形函数的默认值方向**并排摆在同一断言里**。

    变异：让 `skills_of` 与 `features_of` 任一方向互换 ⇒ 红。
    并排写是为了让下一个人改其中一个时，**立刻看到另外两个的期望值**
    （分开写的话，改成一致方向时两条用例会「同时看起来都合理」）。
    """
    # 缺键：features 全开；packs / skills 空集
    assert features_of(None) != {}, "features 的缺键语义变了"
    assert all(features_of(None).values()), "features 缺键应当是**开**"
    assert packs_of(None) == {}
    assert ts.skills_of(None) == {}

    # 显式空 dict 与 NULL 同义（三者一致）
    assert ts.skills_of({}) == {} and ts.skills_of(None) == {}


def test_tenant_skills_does_not_import_tenant_features():
    """🔴 AST 级断言：本模块**不得** import `tenant_features`。

    变异：`from .tenant_features import features_of` ⇒ 红。
    只靠「现在没写」是不够的 —— 两套默认值一旦被复用，方向就会随调用方漂移。
    """
    src = (REPO / "src/octoever/utils/tenant_skills.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
            imported.update(f"{node.module or ''}.{a.name}" for a in node.names)
    offenders = sorted(m for m in imported if "tenant_features" in m)
    assert not offenders, f"`tenant_skills` 依赖了 `tenant_features`：{offenders}"


def test_get_skills_returns_a_copy_not_the_cached_object(tenant):
    """🔴 返回浅拷贝：调用方就地改它**不能**污染缓存。

    变异：把命中分支写成 `return hit[1]`（直接返回缓存对象）⇒ 红。
    否则一次「顺手在调用方把停用的技能删掉」就会让缓存里也少一条，
    表现为「重启后技能又回来了」。

    ⚠️ **必须先调一次把缓存热起来，再取第二次来改** ——
    冷缓存走的是 miss 分支（它本来就返回拷贝），只改第一次的话，
    变异打在 hit 分支上而用例根本没碰到那里 ⇒ **空用例**（本仓铁律要抓的正是这个，
    这条最初就是被变异验证抓出来的）。
    """
    skill_store.create_skill(tenant, name="甲", instruction="甲的正文。", triggers=["周报"])
    ts.get_skills(tenant)                          # ← 冷：miss，写入缓存
    first = ts.get_skills(tenant)                  # ← 热：hit（变异影响的正是这条路径）
    first.clear()                                  # 调用方乱改
    assert ts.get_skills(tenant) != {}, "调用方改了返回值，缓存被污染了"


# ══ 10. 合并写入 / 真删除 ═════════════════════════════════════════════

def test_update_merges_keywise_and_remove_really_deletes(tenant):
    """🔴 先写 A 再写 B ⇒ A 不丢；`remove_skills` 后**键真的消失**。

    变异：把 `remove_skills` 改成 `row.skills[id] = None`（借道合并语义）⇒ 红。
    `updates()` 是按键**合并**，删不掉键 —— 塞个 None 只会留下一个值为 None 的键，
    `skills_of` 拿到它仍判定「存在」，表现是**删完刷新又回来了**。
    """
    skill_store.create_skill(tenant, name="甲", instruction="甲的正文。", triggers=["周报"])
    skill_store.create_skill(tenant, name="乙", instruction="乙的正文。", triggers=["月报"])
    assert len(skill_store.list_skills(tenant)) == 2, "第二次写入覆盖了第一条（没走按键合并）"

    ids = [s.skill_id for s in skill_store.list_skills(tenant)]
    assert skill_store.delete_skill(tenant, ids[0]) is True
    assert ids[0] not in ts.get_skills(tenant), "删完键还在（合并语义删不掉键）"
    assert len(skill_store.list_skills(tenant)) == 1

    # 幂等：再删一次返回 False，不抛
    assert skill_store.delete_skill(tenant, ids[0]) is False


def test_remove_skills_leaves_other_keys_and_the_raw_column_consistent(tenant):
    """删一条不影响另一条，且库里那一列真的少了这个键（不是只改了缓存）。"""
    a = skill_store.create_skill(tenant, name="甲", instruction="甲的正文。", triggers=["周报"])
    b = skill_store.create_skill(tenant, name="乙", instruction="乙的正文。", triggers=["月报"])
    skill_store.delete_skill(tenant, a.skill_id)

    raw = _raw_skills(tenant) or {}
    assert a.skill_id not in raw, "缓存清了但库里没删"
    assert b.skill_id in raw


# ══ 11. 租户行不存在时补行（④ 踩过的坑）══════════════════════════════

def test_create_skill_creates_missing_tenant_row():
    """🔴 **租户行不存在时必须补一行，不能静默不写。**

    变异：去掉 `save_skill_record` 里的 `store.create(...)` 那一段 ⇒ 红。
    `TenantStore.update()` 在租户行缺失时**静默返回 None**（不抛、不写），
    表现是「接口 200、刷新后技能不见了」——用户在列表里看不到自己刚存的东西。
    触发条件是常态：`UserStore.create(..., tenant_id)` **不建租户行**。

    ⚠️ 这里**故意不用 `tenant` fixture** —— 它已经建好行了，那样就测不到这条路径。
    """
    tid = "t_no_row"
    ts.invalidate_skills(tid)
    assert get_tenant_store().get(tid) is None, "前提不成立：租户行本该不存在"

    s = skill_store.create_skill(tid, name="甲", instruction="甲的正文。", triggers=["周报"])

    assert get_tenant_store().get(tid) is not None, "没有补出租户行"
    assert ts.get_skills(tid)[s.skill_id]["name"] == "甲", "写入被静默丢弃了"
    assert [x.skill_id for x in skill_store.list_skills(tid)] == [s.skill_id]


# ══ 12. 写后立即读（缓存失效）════════════════════════════════════════

def test_write_is_visible_immediately_without_waiting_ttl(tenant):
    """🔴 写完**立即**读得到，不许睡满 TTL。

    变异：`save_skill_record` 去掉 `invalidate_skills(tenant_id)` ⇒ 红。
    注意**必须先读一次把缓存热起来**，否则这条用例是空的 —— 冷缓存下读路径
    本来就会去查库，即便不失效也能读到新值（这正是这类用例最容易假绿的地方）。
    """
    assert ts.get_skills(tenant) == {}          # ← 热缓存（空值）
    s = skill_store.create_skill(tenant, name="甲", instruction="甲的正文。", triggers=["周报"])
    assert s.skill_id in ts.get_skills(tenant), "写侧没清缓存，要等 45 秒才生效"


def test_delete_is_visible_immediately_without_waiting_ttl(tenant):
    """同上，删除侧。变异：`remove_skill_record` 去掉 `invalidate_skills` ⇒ 红。"""
    s = skill_store.create_skill(tenant, name="甲", instruction="甲的正文。", triggers=["周报"])
    assert s.skill_id in ts.get_skills(tenant)  # ← 热缓存（有值）
    skill_store.delete_skill(tenant, s.skill_id)
    assert s.skill_id not in ts.get_skills(tenant), "删除没清缓存，删完还在"


def test_explicit_invalidate_forces_a_reload(tenant):
    """显式失效真的会重新查库（而不是只把 TTL 重置）。

    ⚠️ 顺序很关键：必须先读一次把缓存**热起来**，再绕过写侧改库 ——
    否则冷缓存下 `get_skills` 本来就会查库，断言恒绿（空用例）。
    """
    s = skill_store.create_skill(tenant, name="甲", instruction="甲的正文。", triggers=["周报"])
    assert s.skill_id in ts.get_skills(tenant)   # ← 热缓存（有值）

    _set_raw_skills(tenant, {})                  # 绕过写侧直接改库，缓存仍是旧的
    assert s.skill_id in ts.get_skills(tenant), "缓存没有真的生效（本用例的前提）"

    ts.invalidate_skills(tenant)
    assert ts.get_skills(tenant) == {}, "显式失效后没有重新查库"


# ══ 内置种子播种（store 层）═══════════════════════════════════════════

def test_add_builtin_copies_catalog_fields_and_marks_source(tenant):
    """播种 = **拷贝**目录条目，并记下来源 id；此后与目录再无关联。"""
    from octoever.skills.catalog import BUILTIN_SKILLS

    s = skill_store.add_builtin(tenant, "yoy-mom", by="alice")
    assert s.builtin is True and s.builtin_id == "yoy-mom"
    assert s.name == BUILTIN_SKILLS["yoy-mom"]["name"]
    assert s.instruction == BUILTIN_SKILLS["yoy-mom"]["instruction"]
    assert list(s.triggers) == BUILTIN_SKILLS["yoy-mom"]["triggers"]
    assert s.updated_by == "alice"

    # 拷贝后改它不影响目录（目录里的原文不动）
    skill_store.update_skill(tenant, s.skill_id, instruction="改过的。")
    from octoever.skills.catalog import get_builtin
    assert get_builtin("yoy-mom")["instruction"] == BUILTIN_SKILLS["yoy-mom"]["instruction"]


def test_add_same_builtin_twice_is_rejected(tenant):
    """🔴 同一颗种子只能加一次。

    变异：去掉 `add_builtin` 里的重复检查 ⇒ 红。
    否则列表里会出现两条同名同触发词的技能（用户分不清该改哪条），
    而匹配侧两条都会命中 ⇒ 同一段规矩被注入两遍。
    """
    skill_store.add_builtin(tenant, "yoy-mom")
    with pytest.raises(skill_store.SkillAlreadyAdded):
        skill_store.add_builtin(tenant, "yoy-mom")
    assert len(skill_store.list_skills(tenant)) == 1


def test_add_unknown_builtin_returns_none(tenant):
    assert skill_store.add_builtin(tenant, "does-not-exist") is None


def test_update_cannot_change_source_marker_or_created_at(tenant):
    """🔴 `builtin_id` / `created_at` 不可改（不在 `update_skill` 的参数表里）。

    变异：给 `update_skill` 加一个 `builtin_id=None` 参数并透传 ⇒ 这条用例要改写才过，
    但当前形态下「参数表里没有」这件事本身就是断言 —— 用 `inspect` 钉死。
    """
    import inspect

    params = set(inspect.signature(skill_store.update_skill).parameters)
    assert not ({"builtin_id", "version", "created_at"} & params), (
        f"update_skill 暴露了只读字段：{sorted({'builtin_id', 'version', 'created_at'} & params)}"
    )

    s = skill_store.add_builtin(tenant, "yoy-mom")
    changed = skill_store.update_skill(tenant, s.skill_id, name="换个名字")
    assert changed.builtin_id == "yoy-mom", "来源标记被改掉了"
    assert changed.created_at == s.created_at, "创建时间被改掉了"
    assert changed.name == "换个名字"


def test_update_unknown_skill_returns_none(tenant):
    assert skill_store.update_skill(tenant, "sk_nope", name="x") is None


def test_list_skills_includes_disabled_and_is_sorted(tenant):
    """列表**含停用的**（设置界面要能重新启用），且按 `(-priority, skill_id)`。"""
    a = skill_store.create_skill(tenant, name="低", instruction="低。", triggers=["周报"], priority=10)
    b = skill_store.create_skill(tenant, name="高", instruction="高。", triggers=["周报"], priority=99)
    skill_store.update_skill(tenant, a.skill_id, enabled=False)

    got = skill_store.list_skills(tenant)
    assert [s.skill_id for s in got] == [b.skill_id, a.skill_id]
    assert got[1].enabled is False, "停用的技能从列表里消失了（用户没法重新启用它）"


def test_malformed_record_does_not_break_the_list(tenant):
    """🔴 一条脏记录只让**它自己**失效，不该让整个列表 500。

    变异：`list_skills` 里让 `skill_from_record` 的异常冒泡 ⇒ 红。
    库里可能有历史形状或手工改坏的记录（读路径必须宽容）。
    """
    good = skill_store.create_skill(tenant, name="甲", instruction="甲的正文。", triggers=["周报"])
    raw = _raw_skills(tenant) or {}                 # 保留好记录，**再**掺进三种坏形状
    raw["sk_none"] = None                           # 值为 null
    raw["sk_partial"] = {"name": "缺正文"}           # 缺 instruction
    raw["sk_notdict"] = "根本不是 dict"
    _set_raw_skills(tenant, raw)
    ts.invalidate_skills(tenant)

    got = skill_store.list_skills(tenant)
    assert [s.skill_id for s in got] == [good.skill_id], "坏记录把列表整个弄挂了"
