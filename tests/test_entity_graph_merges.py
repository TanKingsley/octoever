"""实体归一留痕（E7）：确认 / 驳回 / 撤消 / 防伪造。

判据集中在五处**会静默错**的地方：
1. 同一候选判两次变成两行 ⇒ "最新判断"要靠猜；
2. 撤消写成 `undone` 状态 ⇒ 界面分不清"没判"和"判过又撤"；
3. 前端伪造 `candidate_id` 不被发现 ⇒ 库里的节点对和 id 对不上；
4. 未知规则 / 非法节点 id 落库 ⇒ 换个领域包就读出一堆孤儿判断；
5. 跨租户串数据 ⇒ 甲空间的判断出现在乙空间。
"""

from __future__ import annotations

import uuid

import pytest

from octoever.entity_graph import resolve

JWT_SECRET = "test-secret-for-entity-graph-merges-0123456789"


def _cid(a: str, b: str, rule: str = "id_card") -> str:
    return resolve.candidate_id(sorted([a, b]), rule)


def _pair() -> tuple[str, str]:
    n = uuid.uuid4().int % 900000 + 100000  # 每个用例一对新的节点 id
    return f"suspect:{n}", f"suspect:{n + 1}"


def _client(role: str = "analyst", username: str | None = None):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    name = username or f"egm_{role}"
    UserStore().create(name, "Dummy@12345", "default", role=role)
    token = create_token(name, "default", role)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def _store_count(tenant_id: str, candidate_id: str) -> int:
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import EntityGraphMerge

    s = get_meta_session()
    try:
        return s.query(EntityGraphMerge).filter(
            EntityGraphMerge.tenant_id == tenant_id,
            EntityGraphMerge.candidate_id == candidate_id).count()
    finally:
        s.close()


def test_候选id稳定且与顺序无关():
    a, b = "suspect:1", "suspect:2"
    assert _cid(a, b) == _cid(b, a)
    assert _cid(a, b) != resolve.candidate_id([a, b], "phone")
    assert _cid(a, b).startswith("merge:")


def test_确认后能读回_再判覆盖成一行():
    from octoever.utils import entity_graph_merge_store as S

    a, b = _pair()
    cid = _cid(a, b)
    S.decide("default", "u1", candidate_id=cid, rule="id_card",
             node_ids=[a, b], decision="confirmed")
    S.decide("default", "u2", candidate_id=cid, rule="id_card",
             node_ids=[a, b], decision="rejected", note="看错了")
    assert _store_count("default", cid) == 1
    got = S.for_candidates("default", [cid])[cid]
    assert got["decision"] == "rejected" and got["username"] == "u2"
    assert got["node_ids"] == [a, b]


def test_撤消就是删行_缺席等于没判():
    from octoever.utils import entity_graph_merge_store as S

    a, b = _pair()
    cid = _cid(a, b)
    S.decide("default", "u1", candidate_id=cid, rule="phone",
             node_ids=[a, b], decision="confirmed")
    assert S.undo("default", cid) is True
    assert S.for_candidates("default", [cid]) == {}
    assert S.undo("default", cid) is False


def test_跨租户隔离():
    from octoever.utils import entity_graph_merge_store as S

    a, b = _pair()
    cid = _cid(a, b)
    S.decide("tenant_alpha", "u", candidate_id=cid, rule="id_card",
             node_ids=[a, b], decision="confirmed")
    assert cid not in S.for_candidates("tenant_beta", [cid])
    S.undo("tenant_alpha", cid)


def test_端点确认_读回_撤消():
    a, b = _pair()
    cid = _cid(a, b)
    client = _client()
    r = client.post("/api/v1/entity-graph/merges", json={
        "candidate_id": cid, "rule": "id_card", "node_ids": [b, a],
        "decision": "confirmed", "note": "同一人"})
    assert r.status_code == 200, r.text
    assert r.json()["item"]["node_ids"] == sorted([a, b])

    r = client.get("/api/v1/entity-graph/merges", params={"candidate_ids": cid})
    assert r.status_code == 200
    assert r.json()["items"][cid]["decision"] == "confirmed"

    r = client.delete(f"/api/v1/entity-graph/merges/{cid}")
    assert r.status_code == 200, r.text
    r = client.get("/api/v1/entity-graph/merges", params={"candidate_ids": cid})
    assert cid not in r.json()["items"]
    assert client.delete(f"/api/v1/entity-graph/merges/{cid}").status_code == 404


def test_伪造候选id被拒且不落库():
    a, b = _pair()
    client = _client()
    r = client.post("/api/v1/entity-graph/merges", json={
        "candidate_id": "merge:deadbeef", "rule": "id_card",
        "node_ids": [a, b], "decision": "confirmed"})
    assert r.status_code == 400
    assert "不匹配" in r.json()["detail"]
    assert _store_count("default", "merge:deadbeef") == 0


def test_未知规则与非整数节点被拒():
    client = _client()
    a, b = _pair()
    r = client.post("/api/v1/entity-graph/merges", json={
        "candidate_id": _cid(a, b, "birthmark"), "rule": "birthmark",
        "node_ids": [a, b], "decision": "confirmed"})
    assert r.status_code == 400
    r = client.post("/api/v1/entity-graph/merges", json={
        "candidate_id": _cid("suspect:abc", b), "rule": "id_card",
        "node_ids": ["suspect:abc", b], "decision": "confirmed"})
    assert r.status_code == 400


def test_非法decision被拒():
    from octoever.utils import entity_graph_merge_store as S

    a, b = _pair()
    with pytest.raises(ValueError):
        S.decide("default", "u", candidate_id=_cid(a, b), rule="id_card",
                 node_ids=[a, b], decision="maybe")


def test_最近判断清单按更新时间倒序包含本批():
    a, b = _pair()
    cid = _cid(a, b)
    client = _client()
    client.post("/api/v1/entity-graph/merges", json={
        "candidate_id": cid, "rule": "id_card", "node_ids": [a, b],
        "decision": "rejected"})
    r = client.get("/api/v1/entity-graph/merges")
    assert r.status_code == 200
    ids = [x["candidate_id"] for x in r.json()["recent"]]
    assert cid in ids
    client.delete(f"/api/v1/entity-graph/merges/{cid}")
