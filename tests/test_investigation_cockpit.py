"""研判驾驶舱（`/api/v1/investigation/cockpit`）—— 四块聚合的口径与三态。

这一批钉的不是"图好不好看"，而是四个**会静默说谎**的地方：

1. 未计时的老行（`elapsed_ms = 0`）混进分位 ⇒ p50 被 0 拉低（未知当 0）；
2. `primary_cause = ""` 混进归因分布 ⇒ 每个成功 run 都被算成「归不了因」；
3. 0 条样本给一个假的 p50/p90 ⇒ 未知当 0；
4. 台账跨租户读 ⇒ 把别的空间的失败率画成本空间的。
"""

from __future__ import annotations

from datetime import datetime, timedelta

from octoever.api.routes_investigation import _cockpit, _pct


def _row(*, cause="", elapsed=0, denied=0, empty=0, pack_id="", pack_version="",
         counts=None, created_at=None):
    return {
        "primary_cause": cause,
        "elapsed_ms": elapsed,
        "denied_steps": denied,
        "empty_steps": empty,
        "pack_id": pack_id,
        "pack_version": pack_version,
        "failure_counts": counts or {},
        "created_at": (created_at or datetime.now()).isoformat(),
    }


def test_percentile_excludes_zero_samples_at_the_caller():
    """`_pct` 自己不做 0 过滤 —— 口径在调用方（⛔ 别把两处都写一份）。"""
    assert _pct([], 0.5) is None
    assert _pct([100, 200, 300], 0.5) == 200
    assert _pct([100, 200, 300], 0.9) == 300
    assert _pct([50], 0.9) == 50


def test_cockpit_分位不把未计时行当0():
    rows = [_row(elapsed=1000), _row(elapsed=0), _row(elapsed=2000)]
    out = _cockpit(rows, days=7)
    assert out["summary"]["elapsed_sample"] == 2
    assert out["summary"]["p50_elapsed_ms"] == 1000
    assert out["summary"]["p90_elapsed_ms"] == 2000


def test_cockpit_空样本时分位是_None():
    out = _cockpit([_row(elapsed=0)], days=7)
    assert out["summary"]["runs"] == 1
    assert out["summary"]["p50_elapsed_ms"] is None
    assert out["summary"]["p90_elapsed_ms"] is None


def test_cockpit_归因分布不收空串_且_run与step两个分母():
    rows = [
        _row(cause=""),                                  # 成功 ⇒ 不进 by_run
        _row(cause="exec_error", counts={"exec_error": 2, "unknown": 1}),
        _row(cause="unknown", counts={"unknown": 1}),
    ]
    out = _cockpit(rows, days=7)
    assert out["summary"]["failed_runs"] == 2
    assert out["causes"]["by_run"] == {"exec_error": 1, "unknown": 1}
    assert out["causes"]["by_step"] == {"exec_error": 2, "unknown": 2}
    assert "" not in out["causes"]["by_run"]


def test_cockpit_趋势画满窗口且空白日是0():
    today = datetime.now()
    rows = [_row(created_at=today), _row(created_at=today - timedelta(days=1),
                                         cause="budget")]
    out = _cockpit(rows, days=7)
    assert len(out["trend"]) == 7
    assert out["trend"][-1]["runs"] == 1 and out["trend"][-1]["failed"] == 0
    assert out["trend"][-2]["runs"] == 1 and out["trend"][-2]["failed"] == 1
    assert out["trend"][0]["runs"] == 0


def test_cockpit_领域包按版本分组():
    rows = [_row(pack_id="police", pack_version="1.2.0", elapsed=1000),
            _row(pack_id="police", pack_version="1.2.0", cause="drift", elapsed=3000),
            _row(pack_id="police", pack_version="1.3.0", elapsed=2000)]
    out = _cockpit(rows, days=30)
    packs = {(p["pack_id"], p["version"]): p for p in out["packs"]}
    assert packs[("police", "1.2.0")]["runs"] == 2
    assert packs[("police", "1.2.0")]["failed"] == 1
    assert packs[("police", "1.2.0")]["p50_elapsed_ms"] == 1000
    assert packs[("police", "1.3.0")]["runs"] == 1
    assert out["packs"][0]["version"] == "1.2.0", "次数多的包应排在前面"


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


def _client(role: str = "analyst", username: str = "ck_user"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    UserStore().create(username, "Dummy@12345", "default", role=role)
    token = create_token(username, "default", role)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def _done(*, primary="", elapsed=1200):
    return {
        "termination": {"reason": "complete", "message": ""},
        "stats": {"nodes": 1, "edges": 0, "steps_used": 1, "elapsed_ms": elapsed},
        "steps": [],
        "failure_buckets": {"primary": primary, "counts": {}, "total": 0, "items": []},
        "truncated": False,
        "prompt_version": "v1",
    }


def test_cockpit_端点空台账不给假分位_且窗口按天数():
    from octoever.utils import entity_graph_run_store as S

    _wipe("default")
    body = _client().get("/api/v1/investigation/cockpit", params={"days": 7}).json()
    assert body["window"]["sample"] == 0
    assert body["summary"]["p50_elapsed_ms"] is None
    assert body["summary"]["p90_elapsed_ms"] is None
    assert len(body["trend"]) == 7
    assert all(d["runs"] == 0 for d in body["trend"])
    _wipe("default")


def test_cockpit_端点只读本空间台账():
    from octoever.utils import entity_graph_run_store as S

    _wipe("default")
    _wipe("ck_other")
    S.record(tenant_id="default", username="u", question="mine",
             done=_done(primary="drift"))
    S.record(tenant_id="ck_other", username="u", question="theirs",
             done=_done(primary="drift"))
    body = _client().get("/api/v1/investigation/cockpit",
                         params={"days": 30}).json()
    assert body["window"]["sample"] == 1, "跨租户读到别人的台账"
    assert body["summary"]["failed_runs"] == 1
    _wipe("default")
    _wipe("ck_other")


def test_cockpit_窗口外老行不计入():
    from octoever.utils import entity_graph_run_store as S

    _wipe("default")
    S.record(tenant_id="default", username="u", question="old",
             done=_done(), created_at=datetime.now() - timedelta(days=40))
    body = _client().get("/api/v1/investigation/cockpit",
                         params={"days": 7}).json()
    assert body["window"]["sample"] == 0
    _wipe("default")


def test_record_run_把领域包版本一起落库():
    """🔴 走真实接缝：版本读错字段 ⇒ 驾驶舱的「按版本分组」永远只有一档空版本。"""
    from types import SimpleNamespace

    from octoever.entity_graph import session
    from octoever.entity_graph.domain_pack import DEFAULT_PACK
    from octoever.utils import entity_graph_run_store as S

    tenant = "ck_packver"
    _wipe(tenant)
    ctx = SimpleNamespace(tenant_id=tenant, username="u", request_id="r",
                          question="q", datasource_id="ds", db_name="db")
    session._record_run(ctx, DEFAULT_PACK, _done())
    items = S.recent(tenant)["items"]
    assert items and items[0]["pack_version"] == (DEFAULT_PACK.version or "")
    _wipe(tenant)
