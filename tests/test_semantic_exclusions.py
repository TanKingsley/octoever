"""术语互斥约束（语义层 ②）—— store / installer / manifest / resolver。

核心口径（本文件钉住的四条）：

1. **成对只存一行**：`(A,B)` 与 `(B,A)` 必须落到同一行（`_pair` 归一 + 唯一索引）。
   两行并存的后果不是报错，而是提示词里说两遍、删一条还剩一条 ⇒ 用户看到「删了没反应」。
2. **自反必须拒**：`A × A` 不是约束，是脏数据；它会让 `resolve()` 把一条术语同时算作两端。
3. **删术语/卸包必须级联**：悬挂对在列表页看不出来，`resolve()` 也永远匹配不上 ——
   它只会变成 lint 里一条没人看的 error。
4. **只提示不拒答**：两端都命中才注入提示词；空数据时提示词**逐字节不变**（不需要开关）。
"""

from __future__ import annotations

import pytest

from octoever.semantic import store as S
from octoever.semantic.resolver import SemanticResolver
from octoever.skill_packs import install, uninstall
from octoever.skill_packs.catalog import build_pack
from octoever.skill_packs.manifest import PackValidationError, SkillPack, validate_pack
from octoever.utils.tenant_store import get_tenant_store

_SEQ = iter(range(1000))


@pytest.fixture
def tid(request):
    name = f"t_xc_{next(_SEQ)}_{request.node.name[:24]}".replace("[", "_").replace("]", "_")
    get_tenant_store().create(name, "互斥测试空间", "")
    yield name
    S._stores.pop(name, None)


def _store(tid: str) -> S.SemanticStore:
    return S.get_semantic_store(tid)


# ══ 1. store：归一 / 查重 / 自反 ═══════════════════════════════════════

def test_pair_is_stored_once_regardless_of_order(tid):
    """🔴 去掉 `_pair` 归一并去掉查重 ⇒ (A,B) 与 (B,A) 两行并存 ⇒ 红。

    判别力：只查内存条数还不够 —— 唯一索引在**(小,大)**这一组上，
    若写入侧不归一，第二行会撞唯一索引抛异常（那也是红，但红的是另一种错）。
    """
    st = _store(tid)
    a = st.add_term("流入")
    b = st.add_term("流出")

    first = st.add_exclusion(a.id, b.id, reason="方向相反")
    second = st.add_exclusion(b.id, a.id, reason="方向相反")   # 顺序反着再来一次

    assert first is not None and second is not None
    assert first.id == second.id, "同一对存了两行"
    assert (first.a_term_id, first.b_term_id) == tuple(sorted((a.id, b.id)))
    assert len(st.exclusions) == 1


def test_self_exclusion_is_refused(tid):
    """🔴 去掉 `a_term_id == b_term_id` 守卫 ⇒ 返回一行自反约束 ⇒ 红。"""
    st = _store(tid)
    a = st.add_term("流入")
    assert st.add_exclusion(a.id, a.id) is None
    assert st.exclusions == []


def test_unknown_or_empty_term_is_refused(tid):
    st = _store(tid)
    a = st.add_term("流入")
    assert st.add_exclusion(a.id, "") is None
    assert st.add_exclusion("", a.id) is None


def test_delete_exclusion_only_touches_its_own_tenant(tid):
    st = _store(tid)
    a = st.add_term("流入")
    b = st.add_term("流出")
    x = st.add_exclusion(a.id, b.id)
    assert st.delete_exclusion("no-such-id") is False
    assert st.delete_exclusion(x.id) is True
    assert st.exclusions == []


# ══ 2. 级联：删术语必须带走约束 ═══════════════════════════════════════

def test_delete_term_cascades_exclusion(tid):
    """🔴 删掉 `delete_term` 里的级联 DELETE ⇒ 库里留下悬挂对（`lint` 报 error）⇒ 红。

    内存侧同样要清（第二个断言）：`resolve()` 读的是内存 list。
    """
    st = _store(tid)
    a = st.add_term("流入")
    b = st.add_term("流出")
    st.add_exclusion(a.id, b.id, reason="方向相反")

    assert st.delete_term(a.id) is True

    assert st.exclusions == [], "内存里还留着悬挂约束"
    st.reload()
    assert st.exclusions == [], "库里还留着悬挂约束"


# ══ 3. 出厂默认：随包装、随包卸 ═══════════════════════════════════════

def test_install_brings_default_exclusions(tid):
    """公安包自带「流入 × 流出」「嫌疑人 × 受害人」两对。"""
    res = install(tid, "public-security")
    assert res["exclusions_added"] == 2, res

    st = _store(tid)
    names = {t.id: t.name for t in st.terms}
    pairs = {frozenset((names[x.a_term_id], names[x.b_term_id])) for x in st.exclusions}
    assert pairs == {frozenset(("流入", "流出")), frozenset(("嫌疑人", "受害人"))}
    # 来源列必须打上，否则卸载删不到（与本批 D5 同一条纪律）
    assert all(x.pack_id == "public-security" for x in st.exclusions)


def test_install_twice_does_not_duplicate_exclusions(tid):
    install(tid, "finance")
    again = install(tid, "finance")
    assert again["exclusions_added"] == 0
    assert len(_store(tid).exclusions) == 3     # 活期/定期、对公/零售、不良/关注


def test_uninstall_removes_pack_exclusions(tid):
    """🔴 `delete_by_pack` 不删互斥行 ⇒ 卸载后 `store.exclusions` 里躺着指向已删术语的对 ⇒ 红。"""
    install(tid, "finance")
    st = _store(tid)
    assert st.exclusions, "前置条件：装完得有互斥行"

    uninstall(tid, "finance")

    assert st.terms == [] and st.metrics == []
    assert st.exclusions == [], "卸载后还留着包的互斥行"


def test_uninstall_removes_manual_exclusion_whose_term_came_from_pack(tid):
    """用户手工把两条**包术语**绑成互斥（`pack_id` 为空）⇒ 卸载时也必须跟着走。

    这与「手工约束永不被删」不矛盾：保护的是**行**，不是指向已不存在对象的悬挂引用。
    """
    install(tid, "finance")
    st = _store(tid)
    names = {t.name: t for t in st.terms}
    # 包外的另一对（「理财产品 × 活期存款」不是出厂约束），手工创建 ⇒ `pack_id` 为空
    x = st.add_exclusion(names["理财产品"].id, names["活期存款"].id, reason="手工")
    assert x is not None and x.pack_id == ""

    uninstall(tid, "finance")
    assert st.exclusions == []


# ══ 4. 出厂包的形状校验 ═══════════════════════════════════════════════

def _pack(**kw) -> SkillPack:
    base = dict(id="t", name="测试", version="1.0.0",
                contents={"terms": [{"name": "甲"}, {"name": "乙"}],
                          "metrics": [], "relations": []})
    base.update(kw)
    return SkillPack(**base)


def test_manifest_accepts_valid_exclusions():
    validate_pack(_pack(exclusions=({"a": "甲", "b": "乙", "reason": "口径不同"},)))


@pytest.mark.parametrize("bad", [
    ({"a": "甲", "b": "甲"}, "自反"),
    ({"a": "甲", "b": "丙"}, "包外名字"),
    ({"a": "甲", "b": "乙", "why": "x"}, "未知键"),
    ({"a": "", "b": "乙"}, "空端"),
])
def test_manifest_rejects_bad_exclusions(bad):
    with pytest.raises(PackValidationError):
        validate_pack(_pack(exclusions=(bad,)))


def test_manifest_rejects_duplicate_pairs_in_any_order():
    with pytest.raises(PackValidationError):
        validate_pack(_pack(exclusions=({"a": "甲", "b": "乙"}, {"a": "乙", "b": "甲"})))


def test_all_builtin_packs_pass_validation():
    """🔴 六个出厂包逐个建一遍：`build_pack` 内部会 `validate_pack`。
    包里的互斥引用了不存在的术语 ⇒ 这里红（否则装完静默 0 条）。"""
    from octoever.skill_packs.catalog import PACK_META

    for preset in PACK_META:
        build_pack(preset)


# ══ 5. resolver：两端都命中才提示，且不拒答 ═══════════════════════════

def _resolver(tid: str) -> SemanticResolver:
    return SemanticResolver(tenant_id=tid, role="admin")


def test_resolver_injects_conflict_only_when_both_ends_matched(tid):
    """🔴 去掉 `_build_prompt` 里的互斥块 ⇒ 第一个断言红（这是本功能的唯一用户可见面）。"""
    install(tid, "public-security")
    r = _resolver(tid)

    both = r.resolve("流入和流出各是多少")
    assert both.conflicts and both.conflicts[0]["a"] in ("流入", "流出")
    assert "互斥约束" in both.prompt_snippet
    assert "方向相反" in both.prompt_snippet

    # 只命中一端 ⇒ 不注入（否则每条含「流入」的问题都多一块无用的约束）
    one = r.resolve("流入是多少")
    assert one.conflicts == []
    assert "互斥约束" not in one.prompt_snippet


def test_resolver_prompt_unchanged_without_exclusions(tid):
    """空数据兼容判据：没有互斥行时，提示词里必须连「互斥」两个字都没有。"""
    st = _store(tid)
    st.add_term("流入", definition="资金进入账户")
    st.add_term("流出", definition="资金离开账户")
    out = _resolver(tid).resolve("流入和流出各是多少")
    assert "互斥" not in out.prompt_snippet
    assert out.conflicts == []


def test_resolver_conflict_reason_dropped_when_referencing_hidden_column(tid):
    """`reason` 是自由文本 ⇒ 与 `sql_fragment` 同档过列级权限扫。

    这里直接把 `_hidden_any_table` 打成返回一个集合（不建 ACL 规则），
    只验证「扫中就丢解释、保留约束本体」这一分支。
    """
    st = _store(tid)
    a = st.add_term("流入")
    b = st.add_term("流出")
    st.add_exclusion(a.id, b.id, reason="看 case_account.total_in_flow 与 total_out_flow")

    r = _resolver(tid)
    r._hidden_any_table = lambda: {"total_in_flow"}       # type: ignore[method-assign]
    out = r.resolve("流入和流出各是多少")

    assert out.conflicts, "约束本体不该被整条丢掉"
    assert out.conflicts[0]["reason"] == "", "隐藏列名仍然进了提示词"
    assert "total_in_flow" not in out.prompt_snippet
    assert "互斥约束" in out.prompt_snippet


# ══ 6. 端点：GET 下发 / POST 建 / DELETE 删 ═══════════════════════════

@pytest.fixture
def api():
    """default 租户的 TestClient（与 `test_skill_packs_api.py` 同一套做法）。"""
    from fastapi.testclient import TestClient

    import octoever.config as _config
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    _config.settings.jwt_secret = "test-secret-for-exclusions-0123456789"
    UserStore().create("xc_admin", "Xc@12345", "default", role="admin")
    st = _store("default")
    st.terms, st.metrics, st.relations, st.exclusions = [], [], [], []
    st.term_folders, st.metric_folders = [], []
    st._loaded = True
    yield TestClient(app, headers={
        "Authorization": f"Bearer {create_token('xc_admin', 'default', 'admin')}"})
    st.terms, st.metrics, st.relations, st.exclusions = [], [], [], []


def test_api_create_list_delete_exclusion(api):
    st = _store("default")
    a = st.add_term("流入")
    b = st.add_term("流出")

    r = api.post("/api/v1/semantic/exclusions",
                 json={"a_term_id": a.id, "b_term_id": b.id, "reason": "方向相反"})
    assert r.status_code == 200, r.text
    xid = r.json()["item"]["id"]

    listed = api.get("/api/v1/semantic").json()["exclusions"]
    # ⚠️ 两端顺序按 **id 字典序**归一，不是按提交顺序 ⇒ 只能按无序对比较
    assert [frozenset((x["a_name"], x["b_name"])) for x in listed] == [frozenset(("流入", "流出"))]
    assert listed[0]["reason"] == "方向相反"

    # 重复（顺序反着）⇒ 409，不是静默 200
    dup = api.post("/api/v1/semantic/exclusions",
                   json={"a_term_id": b.id, "b_term_id": a.id})
    assert dup.status_code == 409

    assert api.delete(f"/api/v1/semantic/exclusions/{xid}").status_code == 200
    assert api.delete(f"/api/v1/semantic/exclusions/{xid}").status_code == 404
    assert api.get("/api/v1/semantic").json()["exclusions"] == []


def test_api_rejects_bad_exclusion_input(api):
    st = _store("default")
    a = st.add_term("流入")
    assert api.post("/api/v1/semantic/exclusions", json={}).status_code == 400
    assert api.post("/api/v1/semantic/exclusions",
                    json={"a_term_id": a.id, "b_term_id": a.id}).status_code == 400
    assert api.post("/api/v1/semantic/exclusions",
                    json={"a_term_id": a.id, "b_term_id": "nope"}).status_code == 404


def test_api_lint_reports_dangling_exclusion(api):
    """悬挂对必须被 lint 报成 error —— 它在普通列表里长得完全正常。"""
    st = _store("default")
    a = st.add_term("流入")
    b = st.add_term("流出")
    st.add_exclusion(a.id, b.id)
    st.terms = [t for t in st.terms if t.id != a.id]      # 只从内存拿掉，模拟库被手工改过

    items = api.get("/api/v1/semantic/lint").json()["items"]
    dangling = [i for i in items if i["code"] == "exclusion_dangling"]
    assert len(dangling) == 1 and dangling[0]["level"] == "error"


# ═══════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_semantic_exclusions.py`）
# ═══════════════════════════════════════════════════════════
# 三条都打在**不抛异常**的失败形态上：互斥的坏法全是「静默不生效 / 悄悄多说一遍」。

MUTATIONS = [
    ('X1 不归一 (A,B)/(B,A) ⇒ 同一对存两行（提示词说两遍、删一条还剩一条，'
     '用户看到的是「删了没反应」）',
     "src/octoever/semantic/store.py",
     "        return (a, b) if a <= b else (b, a)",
     "        return (a, b)  # 变异：不归一",
     "tests/test_semantic_exclusions.py::test_pair_is_stored_once_regardless_of_order"),

    ('X2 不拦自反 ⇒ `A × A` 落库，resolve 把一条术语同时算作两端',
     "src/octoever/semantic/store.py",
     "        if not a_term_id or not b_term_id or a_term_id == b_term_id:\n            return None",
     "        if not a_term_id or not b_term_id:\n            return None  # 变异：不拦自反",
     "tests/test_semantic_exclusions.py::test_self_exclusion_is_refused"),

    ('X3 删术语不级联 ⇒ 库里留下悬挂对（lint 报 error、resolve 永远匹配不上），'
     '而列表页看不出来',
     "src/octoever/semantic/store.py",
     "            session.query(SEModel).filter(\n"
     "                SEModel.tenant_id == self._tenant_id,\n"
     "                or_(SEModel.a_term_id == tid, SEModel.b_term_id == tid),\n"
     "            ).delete(synchronize_session=False)",
     "            pass  # 变异：不级联",
     "tests/test_semantic_exclusions.py::test_delete_term_cascades_exclusion"),

    ('X4 提示词里不写互斥块 ⇒ 功能整体静默失效（本功能唯一的用户可见面）',
     "src/octoever/semantic/resolver.py",
     "        if result.conflicts:",
     "        if False:  # 变异：不注入互斥",
     "tests/test_semantic_exclusions.py::test_resolver_injects_conflict_only_when_both_ends_matched"),
]
