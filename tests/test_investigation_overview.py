"""研判产品壳（`/api/v1/investigation`）—— 端点归属、三态与领域包口径。

这一批的重点不是"总览页好不好看"，而是**三条缝有没有接上**：

1. 端点只在独立前缀下（`MODULE_ROUTES["agent"]` 登记），闸门是 agent；
2. `pack_id` 读的是 `DomainPack.pack_id`（⛔ 不是 `id`）——
   写错会静默空串，按领域包分组永远分不出来，且零报错；
3. 空台账 ≠ 失败 0 次、未知耗时 ≠ 0（三态口径与 E8 一致）。
"""

from __future__ import annotations

from types import SimpleNamespace


def _done(*, steps=None, primary="", elapsed=1200):
    steps = steps if steps is not None else []
    return {
        "termination": {"reason": "complete", "message": "结束"},
        "stats": {"nodes": 3, "edges": 2, "steps_used": len(steps),
                  "elapsed_ms": elapsed},
        "steps": steps,
        "failure_buckets": {"primary": primary, "counts": {}, "total": 0,
                            "items": []},
        "truncated": False,
        "prompt_version": "v1",
    }


def _wipe(tenant: str) -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import EntityGraphRun

    s = get_meta_session()
    try:
        s.query(EntityGraphRun).filter(
            EntityGraphRun.tenant_id == tenant).delete(synchronize_session=False)
        s.commit()
    finally:
        s.close()


def _client(role: str = "analyst", username: str = "inv_user"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    UserStore().create(username, "Dummy@12345", "default", role=role)
    token = create_token(username, "default", role)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def test_overview_返回生效领域包与台账聚合():
    from octoever.entity_graph.domain_pack import DEFAULT_PACK
    from octoever.utils import entity_graph_run_store as S

    _wipe("default")
    S.record(tenant_id="default", username="inv_user", question="端到端",
             done=_done(steps=[{"step_id": 1, "state": "ok", "row_count": 2,
                                "elapsed_ms": 30, "llm_ms": 300}]))
    r = _client().get("/api/v1/investigation/overview", params={"limit": 5})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pack"]["pack_id"] == DEFAULT_PACK.pack_id
    assert body["pack"]["label"] == DEFAULT_PACK.label
    assert body["stats"]["sample"] >= 1
    assert body["stats"]["failed_runs"] == 0
    assert any(x["question"] == "端到端" for x in body["items"])
    _wipe("default")


def test_overview_空台账时不给假的平均耗时():
    from octoever.utils import entity_graph_run_store as S

    _wipe("default")
    body = _client().get("/api/v1/investigation/overview").json()
    assert body["total"] == 0
    assert body["stats"]["sample"] == 0
    assert body["stats"]["avg_elapsed_ms"] is None, "未知耗时 ⛔ 画成 0"


def test_overview_失败口径只认_primary_cause():
    from octoever.utils import entity_graph_run_store as S

    tenant = "inv_fail"
    S.record(tenant_id=tenant, username="inv_user", question="失败",
             done=_done(primary="sql_error"))
    S.record(tenant_id=tenant, username="inv_user", question="成功",
             done=_done(primary=""))
    rows = S.recent(tenant)["items"]
    assert sum(1 for r in rows if r["primary_cause"]) == 1
    _wipe(tenant)


def test_overview_模块关闭时_403(monkeypatch):
    """研判总览挂在 agent 闸门上：关掉 agent ⇒ 403（不是空数据）。"""
    import octoever.utils.module_gate as gate

    monkeypatch.setattr(gate, "is_enabled",
                        lambda tid, mod: mod != "agent")
    r = _client().get("/api/v1/investigation/overview")
    assert r.status_code == 403
    assert "智能调度" in r.text


def test_overview_未登录_401(monkeypatch):
    from fastapi.testclient import TestClient

    from octoever.main import app

    r = TestClient(app).get("/api/v1/investigation/overview")
    assert r.status_code == 401


def test_record_run_落真实领域包id():
    """🔴 回归：`_record_run` 曾读 `pack.id`，而 `DomainPack` 只有 `pack_id`
    ⇒ 台账这一列**永远空串**，且零报错。这条走真实接缝，⛔ 不绕过它。"""
    from octoever.entity_graph import session
    from octoever.entity_graph.domain_pack import DEFAULT_PACK
    from octoever.utils import entity_graph_run_store as S

    tenant = "inv_pack"
    ctx = SimpleNamespace(tenant_id=tenant, username="u", request_id="r",
                          question="q", datasource_id="ds", db_name="db")
    session._record_run(ctx, DEFAULT_PACK, _done())
    items = S.recent(tenant)["items"]
    assert items and items[0]["pack_id"] == DEFAULT_PACK.pack_id
    _wipe(tenant)
