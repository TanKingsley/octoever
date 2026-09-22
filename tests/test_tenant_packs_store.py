"""④ 技能包的读取层与装载记录（`utils/tenant_packs.py` + `TenantStore`）。

本文件钉死的是**默认值方向**：`packs_of` 缺键 = **未安装**，
与 `tenant_features.features_of` 的「缺键 = **开**」**相反**（设计稿 R1/R2）。

为什么两处必须相反（后果不对称）：
- `features` 写反 ⇒ 升级瞬间所有租户的三个模块一起关掉 —— **立刻被发现**。
- `skill_packs` 写反 ⇒ 升级瞬间给所有租户灌入**全部行业术语**，静默污染语义层，
  可能几周后才有人发现某个查询被错误的术语映射带偏。

所以这里的第一条用例（`packs_of(None) == {}`）是**整批测试里判别力最强的一条** ——
把 `packs_of` 改成 `features_of` 的调用、或给它填一份「默认全装」，它当场变红。
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from octoever.utils.tenant_packs import (
    get_packs,
    installed_version,
    is_installed,
    packs_of,
    record_install,
)
from octoever.utils.tenant_features import features_of
from octoever.utils.tenant_store import get_tenant_store

PACKS_PY = Path(__file__).resolve().parent.parent / "src" / "octoever" / "utils" / "tenant_packs.py"


# ══ 1. 默认值方向 ═════════════════════════════════════════════════════

def test_packs_of_missing_keys_means_not_installed():
    """🔴 缺键 = 未安装（空集）。写成「缺键 = 装」或复用 features_of 的默认即红。"""
    assert packs_of(None) == {}
    assert packs_of({}) == {}


def test_packs_of_and_features_of_point_in_opposite_directions():
    """🔴 同一次调用里把两者的默认值摆在一起 —— 方向相反必须是**显式**的。

    这是本仓唯一一处「空输入 ⇒ 全开」与「空输入 ⇒ 全空」并存的地方。把任何一个改成
    另一个的行为，这条都会红，且红的原因直接写在断言里（不用再去翻设计稿）。
    """
    assert packs_of(None) == {}, "技能包空输入必须是「未安装」"
    feats = features_of(None)
    assert feats and all(feats.values()), "能力开关空输入必须是「全开」"
    assert set(feats) != set(packs_of(None) or {}), "两者不能塌成同一个 dict"


def test_packs_of_does_not_import_tenant_features():
    """🔴 R2：`packs_of` 绝不能写成 `features_of` 的调用（AST 判据，抗注释干扰）。

    用源码字符串匹配会被本模块 docstring 里对 `features_of` 的**指名引用**判红，
    所以查的是 import 图。
    """
    tree = ast.parse(PACKS_PY.read_text(encoding="utf-8"))
    mods: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            mods.append(node.module or "")
        elif isinstance(node, ast.Import):
            mods.extend(a.name for a in node.names)
    assert not [m for m in mods if m.endswith("tenant_features")], (
        f"tenant_packs 引了 tenant_features —— 两套默认值合并的入口：{mods}"
    )


@pytest.mark.parametrize("raw", ["finance", 123, [], ["finance"], object()])
def test_packs_of_non_dict_is_empty(raw):
    """读到脏数据（字符串 / 列表 / 裸值）时当**空集**：读不懂 ≠ 装了东西。"""
    assert packs_of(raw) == {}


# ══ 2. 查库 ═══════════════════════════════════════════════════════════

def test_get_packs_unknown_tenant_is_empty_not_raise():
    assert get_packs("no-such-tenant-xyz") == {}
    assert is_installed("no-such-tenant-xyz", "finance") is False
    assert installed_version("no-such-tenant-xyz", "finance") == ""


def test_installed_version_tolerates_bare_string_record():
    """老式/手写的裸值记录（`{"finance": "1.0.0"}`）宽容地当版本串读，不当成未安装。"""
    store = get_tenant_store()
    store.create("t_packs_bare", "裸值空间", "")
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant as TenantModel

    session = get_meta_session()
    try:
        row = session.query(TenantModel).filter(TenantModel.tenant_id == "t_packs_bare").first()
        row.skill_packs = {"finance": "0.9.0"}
        session.commit()
    finally:
        session.close()

    assert is_installed("t_packs_bare", "finance") is True
    assert installed_version("t_packs_bare", "finance") == "0.9.0"


# ══ 3. 写侧：合并语义 ═════════════════════════════════════════════════

def test_update_merges_skill_packs_keywise():
    """🔴 装 B 包不能把 A 包的记录抹掉（整体替换 ⇒ 已装的包凭空变未安装）。"""
    store = get_tenant_store()
    store.create("t_packs_merge", "合并空间", "")
    store.update("t_packs_merge", skill_packs={"finance": {"version": "1.0.0"}})
    store.update("t_packs_merge", skill_packs={"legal": {"version": "1.0.0"}})

    got = get_packs("t_packs_merge")
    assert set(got) == {"finance", "legal"}, got


def test_update_does_not_touch_features_when_only_packs_given():
    """两列同表但互不影响：只传 skill_packs 时 features 原样。"""
    store = get_tenant_store()
    store.create("t_packs_iso", "隔离空间", "")
    store.update("t_packs_iso", features={"crawl": False})
    store.update("t_packs_iso", skill_packs={"legal": {"version": "1.0.0"}})

    t = store.get("t_packs_iso")
    assert t.features == {"crawl": False}
    assert set(t.skill_packs) == {"legal"}


def test_remove_skill_packs_deletes_only_named_keys():
    """🔴 卸载必须能**删键** —— 合并语义（`merged.update`）删不掉键。"""
    store = get_tenant_store()
    store.create("t_packs_rm", "卸载空间", "")
    store.update("t_packs_rm", skill_packs={"a": {"version": "1"}, "b": {"version": "1"},
                                            "c": {"version": "1"}})
    store.remove_skill_packs("t_packs_rm", ["b"])

    assert set(get_packs("t_packs_rm")) == {"a", "c"}


def test_remove_skill_packs_unknown_key_is_idempotent():
    """卸载未装过的包不报错（端点对这条的承诺是 200 + removed 全 0）。"""
    store = get_tenant_store()
    store.create("t_packs_rm2", "卸载空间2", "")
    store.update("t_packs_rm2", skill_packs={"a": {"version": "1"}})
    assert store.remove_skill_packs("t_packs_rm2", ["nope"]) is not None
    assert set(get_packs("t_packs_rm2")) == {"a"}


def test_remove_skill_packs_unknown_tenant_returns_none():
    assert get_tenant_store().remove_skill_packs("no-such-tenant-xyz", ["a"]) is None


# ══ 4. 安装记录 ═══════════════════════════════════════════════════════

def test_record_install_sets_version_and_author():
    store = get_tenant_store()
    store.create("t_packs_rec", "记录空间", "")
    rec = record_install("t_packs_rec", "finance", "1.0.0", by="alice")

    assert rec["version"] == "1.0.0"
    assert rec["installed_by"] == "alice"
    assert rec["installed_at"]
    assert installed_version("t_packs_rec", "finance") == "1.0.0"


def _force_installed_at(tenant_id: str, pack_id: str, stamp: str) -> None:
    """把记录里的安装时间直接改写成哨兵值。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant as TenantModel

    session = get_meta_session()
    try:
        row = session.query(TenantModel).filter(TenantModel.tenant_id == tenant_id).first()
        packs = dict(row.skill_packs or {})
        rec = dict(packs.get(pack_id) or {})
        rec["installed_at"] = stamp
        packs[pack_id] = rec
        row.skill_packs = packs
        session.commit()
    finally:
        session.close()


def test_record_install_preserves_installed_at_across_upgrade():
    """🔴 升级**保留**首次安装时间（它是「什么时候开始用这个包」的审计事实）。

    ⚠️ **判别力不显然，这条差点是空用例**：不能拿「第一次调用与第二次调用时间戳不同」
    来判 —— `strftime("%Y-%m-%d %H:%M:%S")` 只有**秒级**精度，同一秒内的两次调用天然相等，
    那种写法**永远是绿的**（实测：把 `prev.get("installed_at") or` 删掉，断言照样通过）。
    所以这里先把记录里的时间改写成 `strftime` **不可能产出**的哨兵值，再看它是否幸存。
    """
    store = get_tenant_store()
    store.create("t_packs_rec2", "记录空间2", "")
    record_install("t_packs_rec2", "finance", "1.0.0", by="alice")
    _force_installed_at("t_packs_rec2", "finance", "2001-02-03 04:05:06")

    second = record_install("t_packs_rec2", "finance", "1.1.0", by="bob")

    assert second["version"] == "1.1.0"
    assert second["installed_at"] == "2001-02-03 04:05:06"
    assert second["installed_by"] == "bob"
