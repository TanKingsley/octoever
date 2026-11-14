"""语义层变更记录：草稿 / 审核 / 快照 / 回滚（O-7 后半 + O-8，批 A）。

设计：`docs/semantic-change-review-design.md`。

## 这些用例守的是什么

- ① review 开：提交后**正式表一个字都不变**，只多一条 pending；
- ② pending **不进提示词**（喂**真 resolver** 比 `prompt_snippet` 逐字节，⛔ 不是「表里没多行」）；
- ③ 通过后落地值 = `payload` **全量**（含把 owner 清成 NULL、把 definition 清成空串）；
- ④ review 关：行为与今天逐字节一致，但多一条 approved；
- ⑤ 驳回：正式表不动、记录保留、没理由不批；
- ⑥ 回滚 = **追加**一条新 revision，旧行仍在；
- ⑦ 同一实体第二次提交 ⇒ 前一条 pending 变 superseded；
- ⑧ 并发：`before` 与当前正式值不一致 ⇒ 拒绝落地；
- ⑩ 新建条目 `entity_id` 提交时固定，落地后与正式行 id 相同。

🔴 **「表在 `Base.metadata.tables` 里」也钉一条**：漏 import 的症状是服务器
（create_all 模式）一保存就 500，而本地 alembic 会**掩盖**（设计稿 §6.5）。

⚠️ 审核开关**缺键 = 关**：判据④用的就是「没写过这个键」的默认状态。
"""

from __future__ import annotations

import pytest

from octoever.models.base import Base, get_meta_session
from octoever.models.core import Tenant
from octoever.models.semantic import SemanticRevision
from octoever.semantic import revisions as R
from octoever.semantic.resolver import SemanticResolver
from octoever.semantic.store import get_semantic_store

TENANT = "default"


@pytest.fixture
def store():
    st = get_semantic_store(TENANT)
    st.terms, st.metrics, st.relations = [], [], []
    st.term_folders, st.metric_folders = [], []
    st._loaded = True
    yield st
    st.terms, st.metrics, st.relations = [], [], []
    st._loaded = True


def _set_review(on: bool) -> None:
    session = get_meta_session()
    try:
        row = session.query(Tenant).filter(Tenant.tenant_id == TENANT).first()
        if row is None:
            row = Tenant(tenant_id=TENANT, name="默认空间", config={})
            session.add(row)
        cfg = dict(row.config or {})
        cfg["semantic_review"] = on
        row.config = cfg
        session.commit()
    finally:
        session.close()


def _update(store, kind: str, entity_id: str, **changes) -> dict:
    payload = dict(R.current_snapshot(kind, entity_id, TENANT) or {})
    payload.update(changes)
    return R.submit_change(
        store, kind=kind, entity_id=entity_id, action="update", payload=payload,
        actor="analyst", actor_level=60,
    )


def _add_term(store, name="订单号", **kw):
    return store.add_term(name, **kw)


# ---- 表注册（create_all 那条腿） ----


def test_revision_table_is_registered_with_metadata():
    """服务器（create_all 模式）靠这条建表；漏 import ⇒ 一保存就 500 且本地 alembic 掩盖。"""
    assert SemanticRevision.__tablename__ == "semantic_revisions"
    cols = set(Base.metadata.tables["semantic_revisions"].columns.keys())
    assert {"payload", "before", "status", "entity_kind", "entity_id", "batch_id"} <= cols


# ---- ① review 开：正式表不动，只多一条 pending ----


def test_review_on_leaves_formal_tables_untouched(store):
    t = _add_term(store, definition="旧定义")
    _set_review(True)

    rev = _update(store, "term", t.id, definition="新定义")

    assert rev["status"] == R.PENDING
    assert R.current_snapshot("term", t.id, TENANT)["definition"] == "旧定义"
    pend = R.pending_revisions(TENANT)
    assert len(pend) == 1 and pend[0]["id"] == rev["id"]
    assert pend[0]["before"]["definition"] == "旧定义"
    assert pend[0]["payload"]["definition"] == "新定义"


# ---- ② pending 不进提示词（喂真 resolver） ----


def test_pending_never_reaches_the_prompt(store):
    t = _add_term(store, definition="旧定义")
    resolver = SemanticResolver(store=store, tenant_id=TENANT, role="analyst")
    before = resolver.resolve("订单号").prompt_snippet
    assert "旧定义" in before

    _set_review(True)
    _update(store, "term", t.id, definition="待审核的定义")

    after = resolver.resolve("订单号").prompt_snippet
    assert after == before
    assert "待审核的定义" not in after
    # 存储层也看一眼：待审内容不该混进内存缓存
    assert all(x.definition != "待审核的定义" for x in store.terms)


# ---- ③ 通过后落地 = payload 全量（含清空字段） ----


def test_approve_applies_full_payload_including_emptied_fields(store):
    m = store.add_metric("销售额", expr="SUM(orders.total)", default_table="orders",
                         definition="旧定义", owner="alice")
    _set_review(True)

    cur = R.current_snapshot("metric", m.id, TENANT)
    rev = R.submit_change(
        store, kind="metric", entity_id=m.id, action="update",
        payload={**cur, "owner": None, "definition": ""},
        actor="analyst", actor_level=60,
    )
    R.approve(store, rev["id"], reviewer="boss")

    now = R.current_snapshot("metric", m.id, TENANT)
    assert now["owner"] is None          # ⛔ 只改非空字段的实现在这里红
    assert now["definition"] == ""
    # 内存缓存里 NULL 会被 dataclass 归一成空串（`Metric.owner: str = ""`），
    # **库里的值**才是判据（上面那条 `current_snapshot` 读的就是库）。
    assert store.metrics[0].definition == ""


# ---- ④ review 关：今天的行为不变 + 多一条 approved ----


def test_review_off_writes_formal_and_keeps_history(store):
    t = _add_term(store, definition="旧定义")

    rev = _update(store, "term", t.id, definition="新定义")

    assert rev["status"] == R.APPROVED
    assert R.current_snapshot("term", t.id, TENANT)["definition"] == "新定义"
    approved = [x for x in R.list_revisions(TENANT, "term", t.id) if x["status"] == R.APPROVED]
    assert len(approved) == 1
    assert approved[0]["before"]["definition"] == "旧定义"


# ---- ⑤ 驳回 ----


def test_reject_requires_a_reason_and_keeps_the_record(store):
    t = _add_term(store, definition="旧定义")
    _set_review(True)
    rev = _update(store, "term", t.id, definition="新定义")

    with pytest.raises(R.RevisionNoteRequired):
        R.reject(rev["id"], reviewer="boss", note="   ", tenant_id=TENANT)

    out = R.reject(rev["id"], reviewer="boss", note="口径不对", tenant_id=TENANT)
    assert out["status"] == R.REJECTED and out["review_note"] == "口径不对"
    assert R.current_snapshot("term", t.id, TENANT)["definition"] == "旧定义"
    assert any(x["id"] == rev["id"] and x["status"] == R.REJECTED
               for x in R.list_revisions(TENANT, "term", t.id))


# ---- ⑥ 回滚 = 追加 ----


def test_rollback_appends_a_new_revision_and_keeps_the_old_one(store):
    t = _add_term(store, definition="v1")
    r1 = _update(store, "term", t.id, definition="v2")
    r2 = _update(store, "term", t.id, definition="v3")

    new = R.rollback_to(store, r1["id"], actor="analyst", actor_level=60)

    assert new["id"] not in (r1["id"], r2["id"]) and new["id"] > r2["id"]
    assert new["action"] == "update" and new["source"] == "rollback"
    assert new["note"] == "回滚到 r1"
    assert R.current_snapshot("term", t.id, TENANT)["definition"] == "v2"
    statuses = {x["id"]: x["status"] for x in R.list_revisions(TENANT, "term", t.id)}
    assert statuses[r1["id"]] == R.APPROVED and statuses[r2["id"]] == R.APPROVED
    assert len(statuses) == 3


def test_rollback_to_a_delete_restores_the_content_before_it(store):
    t = _add_term(store, definition="删前定义")
    br = R.current_snapshot("term", t.id, TENANT)
    dele = R.submit_change(store, kind="term", entity_id=t.id, action="delete",
                           payload={}, actor="analyst", actor_level=60)
    assert R.current_snapshot("term", t.id, TENANT) is None
    assert dele["before"]["definition"] == "删前定义"

    new = R.rollback_to(store, dele["id"], actor="analyst", actor_level=60)

    assert new["action"] == "create"
    assert R.current_snapshot("term", t.id, TENANT)["definition"] == "删前定义"
    assert R.current_snapshot("term", t.id, TENANT) == br


# ---- ⑦ 旧待审让位 ----


def test_second_submission_supersedes_the_first_pending(store):
    t = _add_term(store, definition="旧定义")
    _set_review(True)
    first = _update(store, "term", t.id, definition="v2")
    second = _update(store, "term", t.id, definition="v3")

    allrevs = {x["id"]: x["status"] for x in R.list_revisions(TENANT, "term", t.id)}
    assert allrevs[first["id"]] == R.SUPERSEDED
    assert allrevs[second["id"]] == R.PENDING
    assert R.pending_count(TENANT) == 1


# ---- ⑧ 并发 CAS ----


def test_approve_refuses_when_formal_value_changed_after_submission(store):
    t = _add_term(store, definition="旧定义")
    _set_review(True)
    rev = _update(store, "term", t.id, definition="审核版")

    store.update_term(t.id, definition="别人改的")   # 绕过审核路径的另一处修改

    with pytest.raises(R.RevisionStale):
        R.approve(store, rev["id"], reviewer="boss")
    assert R.current_snapshot("term", t.id, TENANT)["definition"] == "别人改的"


# ---- ⑩ 新建时先占 id ----


def test_new_entity_id_is_fixed_at_submission_time(store):
    entity_id = R.new_entity_id()
    payload = {k: R._norm("term", k, None) for k in R._FIELDS["term"]}
    payload["name"] = "新术语"
    payload["definition"] = "定义"

    rev = R.submit_change(store, kind="term", entity_id=entity_id, action="create",
                          payload=payload, actor="analyst", actor_level=60)

    assert rev["entity_id"] == entity_id
    assert R.current_snapshot("term", entity_id, TENANT)["name"] == "新术语"


# ---- ⑪ 保留窗口：只留最近 8 版，待审那一条永不剪 ----


def test_history_keeps_only_latest_eight_and_never_prunes_pending(store):
    """用户 2026-11-15 拍板：最多保存 8 版，更久远的不必留。

    ⚠️ 断言用 `R.MAX_KEPT` 而不是字面量 8 —— 改窗口只改一处。
    🔴 待审那条即使掉出窗口也**不许删**：它是那条改动唯一的一份存档。
    """
    t = _add_term(store, definition="v0")
    for i in range(1, 11):          # 新建 1 条 + 修改 10 条 = 11 次提交
        _update(store, "term", t.id, definition=f"v{i}")

    rows = R.list_revisions(TENANT, "term", t.id)
    assert len(rows) == R.MAX_KEPT
    assert rows[0]["payload"]["definition"] == "v10"     # 最新的在最前（id 倒序）
    assert all(x["status"] == R.APPROVED for x in rows)

    # 待审落在窗口内：照常保留，总数仍被压到 8
    _set_review(True)
    pend = _update(store, "term", t.id, definition="待审中")
    assert pend["status"] == R.PENDING
    assert len(R.list_revisions(TENANT, "term", t.id)) == R.MAX_KEPT

    # 之后 admin 直接落地的 8 条把待审挤出窗口 ⇒ 仍不许删它（8 + 1）
    for i in range(8):
        payload = dict(R.current_snapshot("term", t.id, TENANT))
        payload["definition"] = f"a{i}"
        R.submit_change(store, kind="term", entity_id=t.id, action="update",
                        payload=payload, actor="admin", actor_level=100)
    rows = R.list_revisions(TENANT, "term", t.id)
    assert pend["id"] in [x["id"] for x in rows]
    assert len(rows) == R.MAX_KEPT + 1


MUTATIONS = [
    ("A1 review 开也直接写正式表（草稿进了线上）",
     "src/octoever/semantic/revisions.py",
     "    if needs_review(tenant_id, actor_level):\n",
     "    if False:  # 变异：无视审核开关，直接落地\n",
     "tests/test_semantic_revisions.py::test_review_on_leaves_formal_tables_untouched"),

    ("A2 永远不走审核（pending 内容被并进正式表 ⇒ 进了提示词）",
     "src/octoever/semantic/revisions.py",
     "    return review_enabled(tenant_id) and actor_level < 100\n",
     "    return False  # 变异：永远直接落地\n",
     "tests/test_semantic_revisions.py::test_pending_never_reaches_the_prompt"),

    ("A3 落地只改非空字段（清空负责人/定义永远落不了地）",
     "src/octoever/semantic/revisions.py",
     "        if k in (payload or {}):\n            setattr(row, k, _norm(kind, k, payload[k]))\n",
     "        if (payload or {}).get(k):  # 变异：只写非空\n            setattr(row, k, _norm(kind, k, payload[k]))\n",
     "tests/test_semantic_revisions.py::test_approve_applies_full_payload_including_emptied_fields"),

    ("A4 review 关也走待审（所有人的保存突然变草稿）",
     "src/octoever/semantic/revisions.py",
     "    return review_enabled(tenant_id) and actor_level < 100\n",
     "    return True  # 变异：无条件走审核\n",
     "tests/test_semantic_revisions.py::test_review_off_writes_formal_and_keeps_history"),

    ("A5 允许无理由驳回",
     "src/octoever/semantic/revisions.py",
     '    if not (note or "").strip():\n        raise RevisionNoteRequired("驳回必须填写理由")\n',
     '    if False:  # 变异：不校验理由\n        raise RevisionNoteRequired("驳回必须填写理由")\n',
     "tests/test_semantic_revisions.py::test_reject_requires_a_reason_and_keeps_the_record"),

    ("A6 回滚不追加新记录（历史被原地改写）",
     "src/octoever/semantic/revisions.py",
     "    return submit_change(\n        store, kind=kind, entity_id=entity_id, action=action, payload=payload,\n",
     "    return _row_to_dict(target)  # 变异：回滚 = 直接返回旧版本\n    return submit_change(\n        store, kind=kind, entity_id=entity_id, action=action, payload=payload,\n",
     "tests/test_semantic_revisions.py::test_rollback_appends_a_new_revision_and_keeps_the_old_one"),

    ("A7 不 supersede 旧待审（两条 pending 并存）",
     "src/octoever/semantic/revisions.py",
     "            _supersede_pending(session, tenant_id, kind, entity_id)\n",
     "            pass  # 变异：不让旧待审让位\n",
     "tests/test_semantic_revisions.py::test_second_submission_supersedes_the_first_pending"),

    ("A8 通过前不比较 before（静默覆盖别人的修改）",
     "src/octoever/semantic/revisions.py",
     "        if not _same(kind, row.before, now_snap):\n",
     "        if False:  # 变异：不做并发 CAS\n",
     "tests/test_semantic_revisions.py::test_approve_refuses_when_formal_value_changed_after_submission"),

    ("A9 落地时重新生成 id（待审条目与正式行对不上）",
     "src/octoever/semantic/revisions.py",
     "        row = _MODELS[kind](id=entity_id, tenant_id=tenant_id, created_at=datetime.now())\n",
     "        row = _MODELS[kind](id=new_entity_id(), tenant_id=tenant_id, created_at=datetime.now())\n",
     "tests/test_semantic_revisions.py::test_new_entity_id_is_fixed_at_submission_time"),

    ("A10 剪枝连待审一起删（提交过的改动没人找得到）",
     "src/octoever/semantic/revisions.py",
     "    gone = [rid for rid, st in rows[MAX_KEPT:] if st != PENDING]\n",
     "    gone = [rid for rid, st in rows[MAX_KEPT:]]  # 变异：连 pending 一起剪\n",
     "tests/test_semantic_revisions.py::test_history_keeps_only_latest_eight_and_never_prunes_pending"),

    # ⚠️ 锚点**必须带上一行**：两处 `_prune_safely(...)` 只差 4 个空格缩进，
    # 用「8 空格 + 调用 + commit」当锚点会从 12 空格那条的**中间**匹配上（换错分支还照样红/绿）。
    ("A11 落地后不剪枝（历史无限增长）",
     "src/octoever/semantic/revisions.py",
     "        row.reviewed_at = row.submitted_at\n        _prune_safely(session, tenant_id, kind, entity_id)\n",
     "        row.reviewed_at = row.submitted_at\n",
     "tests/test_semantic_revisions.py::test_history_keeps_only_latest_eight_and_never_prunes_pending"),
]
