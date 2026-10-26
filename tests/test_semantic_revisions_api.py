"""语义层审核的 **HTTP 面**（批 B）：提交 / 待审 / 驳回 / 回滚 / 导入批号。

设计：`docs/semantic-change-review-design.md`。批 A 的纯函数判据在
`tests/test_semantic_revisions.py`；这里只守**接线**（路由、权限门、响应形状、审计）。

判据：
- ⑤ 驳回：`note` 空 ⇒ 400；正式表不变；记录保留可查；
- ⑨ 导入 `batch_id`：一批 pending 共用一个 id，**冲突行不生成 revision**；
- ⑩ 新建条目 id 在**提交时**固定，落地后与正式行相同；
- 权限：提交=`semantic`(60)，审=`semantic_review`(100) —— analyst 看不到待审列表；
- 审计：更新记录里带**改前 → 改后**（O-8 的那条缺口）；
- 开关写入口：门同 `semantic_review`、**读-改-写**不抹别的子键、关掉**不清** pending。

⚠️ review 开关**缺键 = 关**：不写这个键的用例就是在验证「今天的行为」。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

JWT_SECRET = "test-secret-for-semantic-revisions-api-0123456789"
BASE = "/api/v1"


@pytest.fixture
def analyst_client():
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore

    UserStore().create("rev_analyst", "Rev@12345", "default", role="analyst")
    tok = create_token("rev_analyst", "default", "analyst")
    return TestClient(app, headers={"Authorization": f"Bearer {tok}"})


@pytest.fixture
def admin_client():
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore

    UserStore().create("rev_admin", "Rev@12345", "default", role="admin")
    tok = create_token("rev_admin", "default", "admin")
    return TestClient(app, headers={"Authorization": f"Bearer {tok}"})


def _set_review(on: bool) -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant

    session = get_meta_session()
    try:
        row = session.query(Tenant).filter(Tenant.tenant_id == "default").first()
        if row is None:
            row = Tenant(tenant_id="default", name="默认空间", config={})
            session.add(row)
        cfg = dict(row.config or {})
        cfg["semantic_review"] = on
        row.config = cfg
        session.commit()
    finally:
        session.close()


def _create_term(client, name, aliases="", definition="") -> dict:
    r = client.post(f"{BASE}/semantic/terms",
                    json={"name": name, "aliases": aliases, "definition": definition})
    assert r.status_code == 200, r.text
    return r.json()


# ---- ⑤ 驳回（HTTP） ----


def test_reject_needs_a_note_and_keeps_the_record(analyst_client, admin_client):
    _set_review(True)
    created = _create_term(analyst_client, "订单号", aliases="订单", definition="旧定义")
    assert created["pending"] is True                 # review 开 ⇒ 正式表没写
    tid = created["id"]

    # 正式表里确实没有它（判据①在 HTTP 层的对应面）
    listed = analyst_client.get(f"{BASE}/semantic").json()["terms"]
    assert all(t["id"] != tid for t in listed)

    # 提交者（analyst）**看不到**待审列表：那是审核权限
    assert analyst_client.get(f"{BASE}/semantic/revisions/pending").status_code == 403

    pend = admin_client.get(f"{BASE}/semantic/revisions/pending").json()
    assert pend["total"] == 1
    item = pend["items"][0]
    assert item["entity_id"] == tid and item["action"] == "create"
    assert item["current"] is None                    # 正式表当前不存在

    rid = item["id"]
    # 提交者不能自己批（审核门下不来）
    assert analyst_client.post(f"{BASE}/semantic/revisions/{rid}/approve").status_code == 403
    assert admin_client.post(f"{BASE}/semantic/revisions/{rid}/reject",
                             json={"note": "   "}).status_code == 400

    ok = admin_client.post(f"{BASE}/semantic/revisions/{rid}/reject",
                           json={"note": "口径不对"})
    assert ok.status_code == 200
    assert ok.json()["revision"]["status"] == "rejected"

    revs = analyst_client.get(f"{BASE}/semantic/revisions",
                              params={"kind": "term", "entity_id": tid}).json()
    assert revs["total"] == 1 and revs["items"][0]["status"] == "rejected"
    assert revs["items"][0]["review_note"] == "口径不对"
    # 正式表仍然没有
    listed = analyst_client.get(f"{BASE}/semantic").json()["terms"]
    assert all(t["id"] != tid for t in listed)


def test_approve_endpoint_applies_the_change(analyst_client, admin_client):
    _set_review(True)
    created = _create_term(analyst_client, "客户数", definition="旧定义")
    tid = created["id"]
    rid = admin_client.get(f"{BASE}/semantic/revisions/pending").json()["items"][0]["id"]

    ok = admin_client.post(f"{BASE}/semantic/revisions/{rid}/approve")
    assert ok.status_code == 200 and ok.json()["revision"]["status"] == "approved"

    listed = analyst_client.get(f"{BASE}/semantic").json()["terms"]
    assert any(t["id"] == tid and t["definition"] == "旧定义" for t in listed)


# ---- ⑩ 新建 id 提交时固定 ----


def test_created_id_is_the_same_after_landing(analyst_client):
    _set_review(False)                                # 缺键/关闭 = 今天的行为
    created = _create_term(analyst_client, "地区", definition="华北华东")
    eid = created["id"]
    assert len(eid) == 8 and created["pending"] is False

    listed = analyst_client.get(f"{BASE}/semantic").json()["terms"]
    assert any(t["id"] == eid for t in listed)

    revs = analyst_client.get(f"{BASE}/semantic/revisions",
                              params={"kind": "term", "entity_id": eid}).json()
    assert revs["items"][0]["entity_id"] == eid
    assert revs["items"][0]["status"] == "approved"


# ---- 前端两个判据：GET /semantic 必须下发审核开关与待审数 ----


def test_semantic_payload_carries_review_flags(analyst_client):
    """前端「提交审核」按钮与「待审核 N」全读这两个键；缺了 ⇒ 按钮永远写「保存」、面板永远不可发现。"""
    _set_review(False)
    body = analyst_client.get(f"{BASE}/semantic").json()
    assert body["review_enabled"] is False and body["pending_count"] == 0

    _set_review(True)
    created = _create_term(analyst_client, "待审词", definition="x")
    assert created["pending"] is True
    body = analyst_client.get(f"{BASE}/semantic").json()
    assert body["review_enabled"] is True and body["pending_count"] == 1

    # 关掉审核后**存量待审仍在**（提交时是开着的）⇒ 计数照报。
    # 按开关清零会把那条待审变成没人找得到的孤儿。
    _set_review(False)
    body = analyst_client.get(f"{BASE}/semantic").json()
    assert body["review_enabled"] is False and body["pending_count"] == 1


# ---- ⑨ 导入 batch_id ----


def _xlsx(terms):
    import io

    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "术语"
    ws.append(["名称", "别名", "定义", "SQL片段", "分组", "标签"])
    for t in terms:
        ws.append(list(t))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_import_rows_share_one_batch_and_conflicts_make_no_revision(
        analyst_client, admin_client, monkeypatch):
    import octoever.semantic.dangling as D

    monkeypatch.setattr(D, "collect_schema", lambda tenant: ({"orders": {"id"}}, []))

    # 先在 review 关下建一条，供导入撞别名
    _set_review(False)
    _create_term(analyst_client, "收入", aliases="营业额")
    _set_review(True)

    data = _xlsx([
        ("新词甲", "", "甲", "", "", ""),
        ("新词乙", "", "乙", "", "", ""),
        ("净收入", "营业额", "撞别名", "", "", ""),      # ← 冲突行
    ])
    r = analyst_client.post(f"{BASE}/semantic/import",
                            files={"file": ("s.xlsx", data, "application/vnd.ms-excel")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pending"] == 2                      # 冲突行不算
    assert len(body["conflicts"]) == 1

    pend = admin_client.get(f"{BASE}/semantic/revisions/pending").json()
    assert pend["total"] == 2
    batch_ids = {x["batch_id"] for x in pend["items"]}
    assert batch_ids == {body["batch_id"]}
    names = {x["payload"]["name"] for x in pend["items"]}
    assert names == {"新词甲", "新词乙"}             # ⛔ 冲突行没有 revision


# ---- 审计带改前改后 ----


def test_update_audit_records_before_and_after(analyst_client):
    from octoever.utils.audit_log import list_audit_logs

    _set_review(False)
    created = _create_term(analyst_client, "客单价", definition="旧定义")
    r = analyst_client.put(f"{BASE}/semantic/terms/{created['id']}",
                           json={"definition": "新定义"})
    assert r.status_code == 200

    logs = list_audit_logs(limit=50, all_tenants=True)
    hit = [x for x in logs if "更新术语" in (x.get("detail") or "")]
    assert hit, logs[:5]
    assert "定义: 旧定义 → 新定义" in hit[0]["detail"]


# ---- 审核开关的写入口（界面那颗开关） ----


def test_review_switch_endpoint_writes_and_keeps_other_config(analyst_client, admin_client):
    """门 = `semantic_review`；写 `Tenant.config` 是**读-改-写**（⛔ 整块替换会抹掉别人的子键）；
    关掉审核后**存量 pending 照报**（清零 = 那条待审成了没人找得到的孤儿）。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant

    def _cfg() -> dict:
        s = get_meta_session()
        try:
            row = s.query(Tenant).filter(Tenant.tenant_id == "default").first()
            return dict(row.config or {})
        finally:
            s.close()

    _set_review(False)
    # 预置另一个功能的子键：`tenants.config` 是多个 store 共用的一个大 JSON
    s = get_meta_session()
    try:
        row = s.query(Tenant).filter(Tenant.tenant_id == "default").first()
        cfg = dict(row.config or {})
        cfg["agent_config"] = {"context_turns": 3}
        row.config = cfg
        s.commit()
    finally:
        s.close()

    # 提交者（analyst）改不了开关：那是审核权限
    assert analyst_client.post(f"{BASE}/semantic/review", json={"enabled": True}).status_code == 403
    # 字段漏传 = 422（⛔ 别给 `enabled` 默认值：静默关掉会比报错贵得多）
    assert admin_client.post(f"{BASE}/semantic/review", json={}).status_code == 422

    r = admin_client.post(f"{BASE}/semantic/review", json={"enabled": True})
    assert r.status_code == 200, r.text
    assert r.json()["review_enabled"] is True
    assert analyst_client.get(f"{BASE}/semantic").json()["review_enabled"] is True

    cfg = _cfg()
    assert cfg.get("semantic_review") is True
    assert cfg.get("agent_config") == {"context_turns": 3}   # ⛔ 没被整块替换抹掉

    # review 开时 analyst 提交 ⇒ 进待审
    assert _create_term(analyst_client, "开关验证词", definition="x")["pending"] is True
    pend_before = admin_client.get(f"{BASE}/semantic").json()["pending_count"]
    assert pend_before >= 1

    r = admin_client.post(f"{BASE}/semantic/review", json={"enabled": False})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["review_enabled"] is False
    assert body["pending_count"] == pend_before        # 关掉也不清零
    assert _cfg().get("agent_config") == {"context_turns": 3}


MUTATIONS = [
    ("B1 待审列表不收审核门（analyst 能看到/处理待审）",
     "src/octoever/api/routes_semantic.py",
     '    require_permission(request, "semantic_review")\n'
     '    from ..semantic import revisions as R\n\n'
     '    tenant = get_tenant(request)\n'
     '    rows = R.pending_revisions(tenant)\n',
     '    require_permission(request, "semantic")\n'
     '    from ..semantic import revisions as R\n\n'
     '    tenant = get_tenant(request)\n'
     '    rows = R.pending_revisions(tenant)\n',
     "tests/test_semantic_revisions_api.py::test_reject_needs_a_note_and_keeps_the_record"),

    ("B2 无理由驳回不报 400（提交者不知道为什么被拒）",
     "src/octoever/api/routes_semantic.py",
     '    if isinstance(e, R.RevisionNoteRequired):\n'
     '        raise HTTPException(status_code=400, detail=str(e)) from e\n',
     '    if False:  # 变异：理由必填这条不生效\n'
     '        raise HTTPException(status_code=400, detail=str(e)) from e\n',
     "tests/test_semantic_revisions_api.py::test_reject_needs_a_note_and_keeps_the_record"),

    ("B3 导入不共用 batch_id（一批行散成 N 条互不相关）",
     "src/octoever/api/routes_semantic.py",
     '            source="import", note="导入", batch_id=batch_id,\n',
     '            source="import", note="导入", batch_id=None,\n',
     "tests/test_semantic_revisions_api.py::test_import_rows_share_one_batch_and_conflicts_make_no_revision"),

    ("B4 审计不带改前改后（O-8 的缺口又回来了）",
     "src/octoever/api/routes_semantic.py",
     '                 f"{R.diff_summary(\'term\', rev.get(\'before\'), payload)}")\n',
     '                 "")  # 变异：审计里没有改前改后\n',
     "tests/test_semantic_revisions_api.py::test_update_audit_records_before_and_after"),

    ("B5 通过端点降到提交权限（谁提交谁批）",
     "src/octoever/api/routes_semantic.py",
     'async def approve_semantic_revision(rev_id: int, request: Request):\n'
     '    require_permission(request, "semantic_review")\n',
     'async def approve_semantic_revision(rev_id: int, request: Request):\n'
     '    require_permission(request, "semantic")\n',
     "tests/test_semantic_revisions_api.py::test_reject_needs_a_note_and_keeps_the_record"),

    ("C1 待审数恒为 0（「待审核 N」永远不出现，审核面不可发现）",
     "src/octoever/api/routes_semantic.py",
     '        "pending_count": R.pending_count(tenant),\n',
     '        "pending_count": 0,  # 变异：恒为 0\n',
     "tests/test_semantic_revisions_api.py::test_semantic_payload_carries_review_flags"),

    ("C2 审核开关恒为开（按钮写「提交审核」但保存其实直接生效）",
     "src/octoever/api/routes_semantic.py",
     '        "review_enabled": R.review_enabled(tenant),\n',
     '        "review_enabled": True,  # 变异：恒为开\n',
     "tests/test_semantic_revisions_api.py::test_semantic_payload_carries_review_flags"),

    ("D1 开关整块替换 config（把爬虫/数据源/智能调度的子键一起抹掉）",
     "src/octoever/semantic/revisions.py",
     '            cfg = copy.deepcopy(row.config or {})\n'
     '            if not isinstance(cfg, dict):\n'
     '                cfg = {}\n',
     '            cfg = {}  # 变异：整块替换\n',
     "tests/test_semantic_revisions_api.py::test_review_switch_endpoint_writes_and_keeps_other_config"),

    ("D2 开关端点不落库（界面说开了，保存其实仍直接生效）",
     "src/octoever/api/routes_semantic.py",
     '    enabled = R.set_review_enabled(tenant, req.enabled)\n',
     '    enabled = bool(req.enabled)  # 变异：不落库\n',
     "tests/test_semantic_revisions_api.py::test_review_switch_endpoint_writes_and_keeps_other_config"),

    ("D3 关掉审核就把待审计数清零（那条待审再也没人找得到）",
     "src/octoever/api/routes_semantic.py",
     '    return {"review_enabled": enabled, "pending_count": R.pending_count(tenant)}\n',
     '    return {"review_enabled": enabled, "pending_count": 0}  # 变异：清零\n',
     "tests/test_semantic_revisions_api.py::test_review_switch_endpoint_writes_and_keeps_other_config"),
]
