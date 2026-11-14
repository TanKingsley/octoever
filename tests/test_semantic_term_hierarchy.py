"""术语层级（语义层 ③）—— `parent_id` + 环检测 + 父链注入。

本文件钉住五条口径：

1. 🔴 **写入点必须拦环**：`_apply()` 是真正落库的唯一路径（含审核批准），
   `store.update_term` 是直接调用路径 —— 两条都要拦。成环**不报错**，只会让父链走不完。
2. 🔴 **删父 ⇒ 子退回顶层**（⛔ 不级联删子）。悬挂 `parent_id` 会让父链断在半路、lint 报 error。
3. 🔴 **卸载包术语时，挂在它下面的手工术语同样退回顶层**（父子不要求同包）。
4. 🔴 **命中子术语 ⇒ 父链进提示词**；没设上级 ⇒ 提示词**逐字节不变**（无开关）。
5. 🔴 **revisions 白名单必须含 `parent_id`**：漏了 ⇒ 编辑上级"保存成功"但静默丢失。
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

from octoever.semantic import store as S
from octoever.semantic import revisions as R
from octoever.semantic.resolver import SemanticResolver
from octoever.skill_packs import install, uninstall
from octoever.utils.tenant_store import get_tenant_store

_SEQ = iter(range(2000))


@pytest.fixture
def tid(request):
    name = f"t_hc_{next(_SEQ)}_{request.node.name[:24]}".replace("[", "_").replace("]", "_")
    get_tenant_store().create(name, "层级测试空间", "")
    yield name
    S._stores.pop(name, None)


def _store(tid: str) -> S.SemanticStore:
    return S.get_semantic_store(tid)


def _resolver(tid: str) -> SemanticResolver:
    return SemanticResolver(tenant_id=tid, role="admin")


# ══ 1. store：存 / 改 / 环 ═════════════════════════════════════════════

def test_add_term_with_parent_persists(tid):
    st = _store(tid)
    parent = st.add_term("大客户", definition="年采购额 ≥ 100 万的客户")
    child = st.add_term("黄金会员", definition="按会员等级划分", parent_id=parent.id)

    st.reload()
    again = next(t for t in st.terms if t.id == child.id)
    assert again.parent_id == parent.id
    assert again.to_dict()["parent_id"] == parent.id


def test_update_refuses_self_parent(tid):
    st = _store(tid)
    a = st.add_term("甲")
    with pytest.raises(ValueError):
        st.update_term(a.id, parent_id=a.id)
    assert next(t for t in st.terms if t.id == a.id).parent_id == ""


def test_update_refuses_descendant_parent(tid):
    """🔴 去掉 `would_create_cycle` 判断 ⇒ 成环落库、无异常 ⇒ 红。

    用「把祖先挂到后代下面」而不是「自己挂自己」：后者另有 `parent_id == tid` 短路，
    测不出环检测本身。
    """
    st = _store(tid)
    a = st.add_term("甲")
    b = st.add_term("乙", parent_id=a.id)
    c = st.add_term("丙", parent_id=b.id)

    with pytest.raises(ValueError):
        st.update_term(a.id, parent_id=c.id)
    assert next(t for t in st.terms if t.id == a.id).parent_id == ""


def test_clearing_parent_is_allowed(tid):
    """`None` 是**有效值**（清空 = 回到顶层）—— 不能被「只写非空字段」跳过。"""
    st = _store(tid)
    a = st.add_term("甲")
    b = st.add_term("乙", parent_id=a.id)

    st.update_term(b.id, parent_id="")
    assert next(t for t in st.terms if t.id == b.id).parent_id == ""

    st.reload()
    assert next(t for t in st.terms if t.id == b.id).parent_id == ""


def test_delete_parent_returns_children_to_top(tid):
    """🔴 去掉删除前的 `parent_id = NULL` ⇒ 子指向不存在的行 ⇒ 红（内存与库都要查）。"""
    st = _store(tid)
    a = st.add_term("甲")
    b = st.add_term("乙", parent_id=a.id)

    assert st.delete_term(a.id) is True
    assert next(t for t in st.terms if t.id == b.id).parent_id == ""

    st.reload()
    assert next(t for t in st.terms if t.id == b.id).parent_id == ""


def test_submit_delete_cascades_children_and_exclusions(tid):
    """走**真实删除路径**（`revisions._apply`，审核开关关 + 管理员直落）。

    ⚠️ 这条同时守着批 1 的一个真漏洞：`store.delete_term` 的级联只覆盖批量删除，
    单条删除走的是 `_apply` ⇒ 级联必须也在 `_apply` 里。
    """
    st = _store(tid)
    a = st.add_term("甲")
    b = st.add_term("乙", parent_id=a.id)
    c = st.add_term("丙")
    st.add_exclusion(a.id, c.id)

    R.submit_change(st, kind="term", entity_id=a.id, action="delete",
                    payload={}, actor_level=100)

    st.reload()
    assert all(t.id != a.id for t in st.terms)
    assert next(t for t in st.terms if t.id == b.id).parent_id == "", "子没退回顶层"
    assert st.exclusions == [], "互斥行没被带走（悬挂对）"


# ══ 2. 卸载：挂在包术语下面的手工术语 ═══════════════════════════════════

def test_uninstall_returns_children_of_pack_terms_to_top(tid):
    install(tid, "finance")
    st = _store(tid)
    anchor = next(t for t in st.terms if t.name == "活期存款")
    mine = st.add_term("我的子术语", parent_id=anchor.id)

    uninstall(tid, "finance")

    st.reload()
    still = next((t for t in st.terms if t.id == mine.id), None)
    assert still is not None and still.parent_id == "", "子术语还指着已删的包术语"


# ══ 3. resolver：父链进提示词，没有上级则逐字节不变 ═════════════════════

def test_resolver_injects_parent_definition(tid):
    """🔴 去掉 `_build_prompt` 里的 `if chain` ⇒ 第一个断言红（本功能唯一用户可见面）。"""
    st = _store(tid)
    parent = st.add_term("大客户", definition="年采购额 ≥ 100 万的客户")
    st.add_term("黄金会员", definition="按会员等级划分", parent_id=parent.id)

    out = _resolver(tid).resolve("黄金会员有多少")

    assert "上级" in out.prompt_snippet
    assert "大客户" in out.prompt_snippet
    assert "年采购额 ≥ 100 万的客户" in out.prompt_snippet


def test_resolver_prompt_unchanged_without_parent(tid):
    st = _store(tid)
    st.add_term("黄金会员", definition="按会员等级划分")

    out = _resolver(tid).resolve("黄金会员有多少")
    assert "黄金会员" in out.prompt_snippet
    assert "上级" not in out.prompt_snippet


# ══ 4. revisions 白名单 / 迁移腿 ═══════════════════════════════════════

def test_revision_payload_keeps_parent_id():
    """🔴 `_FIELDS["term"]` 漏 `parent_id` ⇒ 草稿、快照、回滚全静默丢层级 ⇒ 红。"""
    payload = R.full_payload("term", {"name": "甲", "parent_id": "abc12345"})
    assert payload["parent_id"] == "abc12345"


def test_ensure_column_leg_is_additive_and_idempotent():
    from octoever.models.semantic import ensure_semantic_term_parent_column

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        eng = create_engine(url)
        try:
            with eng.begin() as conn:
                conn.execute(text("CREATE TABLE semantic_terms (id VARCHAR(8) PRIMARY KEY)"))
            assert ensure_semantic_term_parent_column(eng) == ["semantic_terms.parent_id"]
            assert ensure_semantic_term_parent_column(eng) == [], "二次调用应是 no-op"
            assert "parent_id" in {c["name"] for c in inspect(eng).get_columns("semantic_terms")}
        finally:
            eng.dispose()


def test_migration_adds_column_and_downgrades():
    from alembic.config import Config

    from alembic import command

    root = Path(__file__).resolve().parent.parent
    down_rev, new_rev = "e7a1c3d5f9b2", "f5d8a2c4e6b9"
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        eng = create_engine(url)
        try:
            with eng.begin() as conn:
                conn.execute(text(
                    "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
                ))
                conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                             {"v": down_rev})
                conn.execute(text("CREATE TABLE semantic_terms (id VARCHAR(8) PRIMARY KEY)"))
        finally:
            eng.dispose()

        cfg = Config(str(root / "alembic.ini"))
        cfg.set_main_option("script_location", str(root / "alembic"))
        from octoever.config import settings
        old = settings.meta_database_url
        settings.meta_database_url = url
        try:
            command.upgrade(cfg, new_rev)
            got = {c["name"] for c in inspect(create_engine(url)).get_columns("semantic_terms")}
            assert "parent_id" in got
            command.downgrade(cfg, down_rev)
            got = {c["name"] for c in inspect(create_engine(url)).get_columns("semantic_terms")}
            assert "parent_id" not in got
        finally:
            settings.meta_database_url = old

        # 接在上一任 head 后面 + 全局单 head
        from alembic.script import ScriptDirectory
        script = ScriptDirectory.from_config(cfg)
        assert script.get_revision(new_rev).down_revision == down_rev
        assert len(script.get_heads()) == 1, script.get_heads()


# ══ 5. API：环 409 / 上级不存在 404 / 清空 200 ═════════════════════════

@pytest.fixture
def api():
    from fastapi.testclient import TestClient

    import octoever.config as _config
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    _config.settings.jwt_secret = "test-secret-for-hierarchy-0123456789"
    UserStore().create("hc_admin", "Hc@12345", "default", role="admin")
    st = _store("default")
    st.terms, st.metrics, st.relations, st.exclusions = [], [], [], []
    st.term_folders, st.metric_folders = [], []
    st._loaded = True
    yield TestClient(app, headers={
        "Authorization": f"Bearer {create_token('hc_admin', 'default', 'admin')}"})
    st.terms, st.metrics, st.relations, st.exclusions = [], [], [], []


def test_api_rejects_cycle_and_unknown_parent(api):
    st = _store("default")
    a = st.add_term("甲")
    b = st.add_term("乙", parent_id=a.id)

    # 甲 → 乙 已存在，再把 甲 挂到 乙 下面 = 环
    r = api.put(f"/api/v1/semantic/terms/{a.id}", json={"parent_id": b.id})
    assert r.status_code == 409, r.text

    r = api.put(f"/api/v1/semantic/terms/{a.id}", json={"parent_id": "nope1234"})
    assert r.status_code == 404, r.text

    # 清空上级 = 合法（"" 是有效值，不是「没传」）
    r = api.put(f"/api/v1/semantic/terms/{b.id}", json={"parent_id": ""})
    assert r.status_code == 200, r.text
    assert next(t for t in _store("default").terms if t.id == b.id).parent_id == ""


# ═══════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_semantic_term_hierarchy.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ('H1 store 不拦环 ⇒ 祖先挂到后代下面，父链永远走不完',
     "src/octoever/semantic/store.py",
     "                if self.would_create_cycle(tid, pid):\n"
     "                    raise ValueError(\"上级术语不能是自己或自己的下级（会成环）\")",
     "                if False:  # 变异：不拦环",
     "tests/test_semantic_term_hierarchy.py::test_update_refuses_descendant_parent"),

    ('H2 删除不把子退回顶层 ⇒ 子指向不存在的行（父链断、lint 报 error）',
     "src/octoever/semantic/revisions.py",
     "                session.query(_TermModel).filter(\n"
     "                    _TermModel.tenant_id == tenant_id,\n"
     "                    _TermModel.parent_id == entity_id,\n"
     "                ).update({\"parent_id\": None}, synchronize_session=False)",
     "                pass  # 变异：不把子退回顶层",
     "tests/test_semantic_term_hierarchy.py::test_submit_delete_cascades_children_and_exclusions"),

    ('H3 提示词不写父链 ⇒ 层级功能整体静默失效（唯一用户可见面）',
     "src/octoever/semantic/resolver.py",
     "                if chain:",
     "                if False:  # 变异：不注入父链",
     "tests/test_semantic_term_hierarchy.py::test_resolver_injects_parent_definition"),

    ('H4 revisions 白名单漏 parent_id ⇒ 编辑上级「保存成功」但静默丢失',
     "src/octoever/semantic/revisions.py",
     "             \"parent_id\"),",
     "             ),  # 变异：漏掉 parent_id",
     "tests/test_semantic_term_hierarchy.py::test_revision_payload_keeps_parent_id"),
]
