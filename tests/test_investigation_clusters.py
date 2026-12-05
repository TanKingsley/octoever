"""串并案处置（`/api/v1/investigation/clusters*`）—— 只落决策、不落图。

这一批的四条判据：

1. **同簇覆盖**：再判一次不追加历史行（唯一键 `(tenant_id, cluster_id)`）；
2. **转待核 = 删行**：缺席就是「待确认」，⛔ 不写 `pending`；
3. **租户隔离**：A 空间的处置在 B 空间读不到；
4. **簇 id 只挡形状**：`cluster:<8 hex>` 以外的值 ⇒ 400（服务端没有图，重算不了）。
"""

from __future__ import annotations

CID = "cluster:01234567"
CID2 = "cluster:89abcdef"


def _wipe(tenant: str = "default") -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import EntityGraphClusterDecision

    s = get_meta_session()
    try:
        s.query(EntityGraphClusterDecision).filter(
            EntityGraphClusterDecision.tenant_id == tenant).delete(
                synchronize_session=False)
        s.commit()
    finally:
        s.close()


def _client(role: str = "analyst", username: str = "cl_user"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    UserStore().create(username, "Dummy@12345", "default", role=role)
    token = create_token(username, "default", role)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def test_决定_同簇覆盖且转待核删行():
    from octoever.utils import entity_graph_cluster_store as S

    _wipe()
    a = S.decide("default", "alice", cluster_id=CID, decision="confirmed", note="并案")
    assert a["decision"] == "confirmed"
    b = S.decide("default", "bob", cluster_id=CID, decision="excluded", note="排除")
    assert b["decision"] == "excluded"
    rows = S.for_clusters("default", [CID])
    assert len(rows) == 1, "同簇只能有一行（覆盖，⛔ 追加历史）"
    assert rows[0]["username"] == "bob"
    assert S.clear("default", CID) is True
    assert S.for_clusters("default", [CID]) == []
    assert S.clear("default", CID) is False, "没判过的簇转待核 ⇒ False（404）"
    _wipe()


def test_决定_租户隔离():
    from octoever.utils import entity_graph_cluster_store as S

    _wipe("default")
    _wipe("other")
    S.decide("default", "alice", cluster_id=CID, decision="confirmed")
    assert S.for_clusters("other", [CID]) == []
    assert len(S.for_clusters("default", [CID])) == 1
    _wipe("default")
    _wipe("other")


def test_决定_非法簇id_写路径_400_读路径跳过():
    from octoever.utils import entity_graph_cluster_store as S

    _wipe()
    try:
        S.decide("default", "alice", cluster_id="cluster:xyz", decision="confirmed")
        raise AssertionError("非法簇 id 必须 ValueError")
    except ValueError:
        pass
    try:
        S.decide("default", "alice", cluster_id=CID, decision="pending")
        raise AssertionError("pending 不是合法 decision（转待核走 DELETE）")
    except ValueError:
        pass
    # 读路径不炸：非法 id 静默跳过
    assert S.for_clusters("default", ["nope", CID]) == []
    _wipe()


def test_端点_待处置角标只数当前候选里没处置的(monkeypatch):
    """角标口径：当前候选簇 − 已确认/已排除；缺席 = 待处置。"""
    from octoever.utils import entity_graph_cluster_store as CS
    from octoever.utils import entity_graph_run_store as RS

    _wipe()
    monkeypatch.setattr(RS, "latest_similarity", lambda _tenant: {
        "evaluated": True,
        "payload": {"clusters": [{"id": CID}, {"id": CID2}, {"id": CID}]},
    })
    CS.decide("default", "alice", cluster_id=CID, decision="confirmed")
    c = _client()
    r = c.get("/api/v1/investigation/clusters/pending")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["total"] == 2, "同一簇重复出现不能重复计数"
    assert data["pending"] == 1, "已确认的簇不该算待处置"
    _wipe()


def test_端点_走真实接缝_写入读出撤消():
    _wipe()
    c = _client()
    r = c.post("/api/v1/investigation/clusters/decision",
               json={"cluster_id": CID, "decision": "confirmed", "note": "并案"})
    assert r.status_code == 200, r.text
    assert r.json()["item"]["decision"] == "confirmed"

    r = c.get("/api/v1/investigation/clusters/decisions",
              params={"cluster_ids": f"{CID},{CID2}"})
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [x["cluster_id"] for x in items] == [CID]
    # 🔴 缺席（CID2）= 还没判：⛔ 别补一条 decision="" 冒充"已判"
    assert all(x["cluster_id"] != CID2 for x in items)

    r = c.delete(f"/api/v1/investigation/clusters/decisions/{CID}")
    assert r.status_code == 200, r.text
    r = c.delete(f"/api/v1/investigation/clusters/decisions/{CID}")
    assert r.status_code == 404, "没判过的簇撤消 ⇒ 404（⛔ 静默成功）"

    r = c.post("/api/v1/investigation/clusters/decision",
               json={"cluster_id": "bad-id", "decision": "confirmed"})
    assert r.status_code == 400, r.text
    _wipe()
