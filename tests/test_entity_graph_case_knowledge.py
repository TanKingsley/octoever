"""S8a 案例知识条目 —— 摄取 / 审核 / 失效。

这一批钉死的判据：

1. **去重键 = 成员集合哈希**：同一组案件换了簇 id 再确认 ⇒ 不重复建；
2. **开关关 = 零写入**：关闭态连草稿行都不建（与 S5 同：关掉的模块不开新面）；
3. **未审不入检索面**：`draft` 不算 `active`；审核才写 KB 文档；
4. **正文无案件 id**：渲染的 Markdown 里⛔ 出现成员案件号（R5）；
5. **失效 = retired + 删文档**，且**幂等**（找不到条目 = 0，⛔ 报错）。

⚠️ 本文件用**假 DocStore**（`CK._doc_store` 测试缝）：真实 `add` 会起后台解析线程。
「审核后能在 KB 检索到」的端到端验证归 S8b（检索端点）。
"""

from __future__ import annotations

import pytest

CK_MOD = "octoever.entity_graph.case_knowledge"
CID_A = "cluster:01234567"
CID_B = "cluster:89abcdef"
MEMBERS = ["950100", "950101"]


class _FakeDoc:
    def __init__(self, doc_id: str) -> None:
        self.id = doc_id


class _FakeStore:
    def __init__(self, doc_id: str = "doc-1") -> None:
        self.doc_id = doc_id
        self.added: list[tuple[str, str, str]] = []
        self.removed: list[str] = []

    async def add(self, filename: str, content: str, kb_id: str | None = None):
        self.added.append((filename, content, kb_id or ""))
        return _FakeDoc(self.doc_id)

    def remove(self, doc_id: str) -> bool:
        self.removed.append(doc_id)
        return True


@pytest.fixture()
def on(monkeypatch):
    from octoever.config import settings

    monkeypatch.setattr(settings, "entity_graph_case_knowledge", True, raising=False)


@pytest.fixture()
def store(monkeypatch):
    from octoever.entity_graph import case_knowledge as CK

    fake = _FakeStore()
    monkeypatch.setattr(CK, "_doc_store", lambda tenant_id: fake)
    return fake


def _rows(tenant: str = "default"):
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import EntityGraphCaseKnowledge

    s = get_meta_session()
    try:
        return (s.query(EntityGraphCaseKnowledge)
                .filter(EntityGraphCaseKnowledge.tenant_id == tenant).all())
    finally:
        s.close()


def test_去重键_成员顺序无关():
    from octoever.entity_graph import case_knowledge as CK

    assert CK.dedupe_key(["b", "a"]) == CK.dedupe_key(["a", "b"])


def test_草稿_同组成员换簇id不重复建(on):
    from octoever.entity_graph import case_knowledge as CK

    a = CK.draft_from_cluster("default", CID_A, MEMBERS, username="alice")
    b = CK.draft_from_cluster("default", CID_B, MEMBERS, username="bob")
    assert a["created"] is True
    assert b["created"] is False and b["reason"] == "exists"
    assert len(_rows()) == 1, "去重键必须是成员集合，⛔ cluster_id"
    assert b["entry"]["id"] == a["entry"]["id"]


def test_草稿_开关关零写入(monkeypatch):
    from octoever.config import settings
    from octoever.entity_graph import case_knowledge as CK

    monkeypatch.setattr(settings, "entity_graph_case_knowledge", False, raising=False)
    assert CK.on_cluster_confirmed("default", CID_A, MEMBERS, username="alice") is None
    assert _rows() == [], "关闭态⛔ 建草稿行"
    assert CK.on_cluster_retired("default", CID_A) == 0


def test_审核入库_写文档且正文无案件id(on, store):
    from octoever.entity_graph import case_knowledge as CK

    draft = CK.draft_from_cluster("default", CID_A, MEMBERS, username="alice")
    assert draft["entry"]["status"] == "draft"
    assert CK.list_entries("default", status="active") == [], "未审⛔ 算入库"

    item = __import__("asyncio").run(
        CK.approve_entry("default", draft["entry"]["id"], username="reviewer"))
    assert item["status"] == "active"
    assert item["doc_id"] == "doc-1"
    assert item["reviewed_by"] == "reviewer"
    assert len(store.added) == 1
    filename, content, kb_id = store.added[0]
    assert filename.endswith(".md") and kb_id
    assert item["title"] in content
    for cid in MEMBERS:
        assert cid not in content, "🔴 案件 id ⛔ 进可检索文本"
    # 假 store 不会建 KB 文档行；补一行模拟真实 `DocStore.add` 已落库。
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import DocEntry

    s = get_meta_session()
    try:
        s.add(DocEntry(id="doc-1", tenant_id="default", filename=filename,
                       status="ready"))
        s.commit()
    finally:
        s.close()
    assert CK.list_entries("default", status="active")[0]["doc_missing"] is False


def test_改判失效_删文档且幂等(on, store):
    from octoever.entity_graph import case_knowledge as CK
    import asyncio

    draft = CK.draft_from_cluster("default", CID_A, MEMBERS, username="alice")
    asyncio.run(CK.approve_entry("default", draft["entry"]["id"]))
    assert CK.on_cluster_retired("default", CID_A) == 1
    assert store.removed == ["doc-1"], "失效必须删 KB 文档（连带向量）"
    assert CK.list_entries("default", status="active") == []
    assert CK.on_cluster_retired("default", CID_A) == 0, "失效必须幂等"
    assert CK.on_cluster_retired("default", "cluster:deadbeef") == 0, "找不到 = 0"


def test_只有草稿能改_已入库拒绝(on, store):
    from octoever.entity_graph import case_knowledge as CK
    import asyncio

    draft = CK.draft_from_cluster("default", CID_A, MEMBERS, username="alice")
    eid = draft["entry"]["id"]
    assert CK.update_entry("default", eid, summary="改过的摘要")["summary"] == "改过的摘要"
    asyncio.run(CK.approve_entry("default", eid))
    with pytest.raises(ValueError, match="草稿"):
        CK.update_entry("default", eid, summary="再改")
    with pytest.raises(ValueError, match="草稿"):
        CK.discard_entry("default", eid)


def test_丢弃草稿_物理删行(on):
    from octoever.entity_graph import case_knowledge as CK

    draft = CK.draft_from_cluster("default", CID_A, MEMBERS)
    eid = draft["entry"]["id"]
    assert CK.discard_entry("default", eid) is True
    assert CK.get_entry("default", eid) is None
    assert CK.discard_entry("default", eid) is False


def test_标签_枚举外拒绝(on):
    from octoever.entity_graph import case_knowledge as CK

    assert CK.clean_tags({"case_l3": "电信网络诈骗"}) == {
        "case_l3": "电信网络诈骗"}
    with pytest.raises(ValueError):
        CK.clean_tags({"no_such_dim": "x"})
    with pytest.raises(ValueError):
        CK.clean_tags({"case_l3": "不存在的枚举值"})


def test_租户隔离(on):
    from octoever.entity_graph import case_knowledge as CK

    CK.draft_from_cluster("default", CID_A, MEMBERS)
    assert CK.list_entries("other") == []
    assert len(CK.list_entries("default")) == 1


def test_端点_关闭态404_开启态可列可审(monkeypatch, store):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.config import settings
    from octoever.entity_graph import case_knowledge as CK
    from octoever.main import app

    monkeypatch.setattr(settings, "entity_graph_case_knowledge", False, raising=False)
    UserStore().create("cl_know", "Dummy@12345", "default", role="analyst")
    token = create_token("cl_know", "default", "analyst")
    client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    assert client.get("/api/v1/entity-graph/knowledge/entries").status_code == 404

    monkeypatch.setattr(settings, "entity_graph_case_knowledge", True, raising=False)
    draft = CK.draft_from_cluster("default", CID_A, MEMBERS, username="cl_know")
    listed = client.get("/api/v1/entity-graph/knowledge/entries").json()
    assert [it["id"] for it in listed["items"]] == [draft["entry"]["id"]]
    approved = client.post(
        f"/api/v1/entity-graph/knowledge/entries/{draft['entry']['id']}/approve")
    assert approved.status_code == 200, approved.text
    assert approved.json()["item"]["status"] == "active"
    assert client.post(
        f"/api/v1/entity-graph/knowledge/entries/{draft['entry']['id']}/retire"
    ).json()["item"]["status"] == "retired"


MUTATIONS = [
    # 去重键退回按簇 id ⇒ 同一组成员换簇 id 再确认会重复入库。
    ("S8-1 去重键用 cluster_id", "src/octoever/entity_graph/case_knowledge.py",
     "    key = dedupe_key(case_ids)",
     "    key = dedupe_key([cid])",
     "tests/test_entity_graph_case_knowledge.py::test_草稿_同组成员换簇id不重复建"),
    # 开关判据拿掉 ⇒ 关闭态也建草稿行（关闭态不再逐字节不变）。
    ("S8-2 开关关也写草稿", "src/octoever/entity_graph/case_knowledge.py",
     "    if not switch(tenant_id):\n        return None",
     "    if False:\n        return None",
     "tests/test_entity_graph_case_knowledge.py::test_草稿_开关关零写入"),
    # 失效不删 KB 文档 ⇒ 条目退了但向量还在，检索仍能召回（R4 破）。
    ("S8-3 失效不删向量", "src/octoever/entity_graph/case_knowledge.py",
     "            removed = bool(_doc_store(row.tenant_id).remove(row.doc_id))",
     "            removed = False",
     "tests/test_entity_graph_case_knowledge.py::test_改判失效_删文档且幂等"),
    # 失效找不到条目就报错 ⇒ 老数据/重复转待核把处置路径炸成 500（必须幂等）。
    ("S8-4 失效不幂等", "src/octoever/entity_graph/case_knowledge.py",
     "        for row in hit:\n            _retire_row(row, username)",
     "        if not hit:\n            raise ValueError(\"没有条目\")\n"
     "        for row in hit:\n            _retire_row(row, username)",
     "tests/test_entity_graph_case_knowledge.py::test_改判失效_删文档且幂等"),
]
