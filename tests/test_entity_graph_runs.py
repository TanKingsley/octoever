"""研判运行台账（E8）：统计口径 / 摘要不夹带证据 / 租户隔离 / 保留期 / 端点。

判据集中在六处**会静默错**的地方：

1. 摘要里混进行样本 / 列名 / 模型原文 ⇒ 台账成了第二份结果库（且没人知道它在泄数据）；
2. `denied`（政策拦截）与 `failed`（SQL 错）混成一档 ⇒ 失败率与归因都失真；
3. `primary_cause = ""` 被补成 "ok" ⇒ "不是失败"变成一个假的失败档；
4. 没有租户也能写 / 跨租户能读 ⇒ 甲空间的问题出现在乙空间；
5. 写台账抛异常穿透 ⇒ 一次 INSERT 把 SSE 流打断（用户拿不到结果）；
6. 保留期清理连**别的租户**一起删。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

JWT_SECRET = "test-secret-for-entity-graph-runs-0123456789"


def _done(*, steps=None, reason="complete", counts=None, primary=""):
    steps = steps if steps is not None else []
    return {
        "termination": {"reason": reason, "message": "结束"},
        "stats": {"nodes": 7, "edges": 6, "steps_used": len(steps),
                  "elapsed_ms": 1234},
        "truncated": False,
        "steps": steps,
        "failure_buckets": {"primary": primary, "counts": counts or {},
                            "total": sum((counts or {}).values()), "items": []},
        "prompt_version": "v1",
        "summary": "不应进台账",
        "brief": "# 取证摘要（不应进台账）",
        "graph": {"nodes": [{"id": "suspect:1", "label": "张三"}], "edges": []},
    }


def _wipe(tenant: str) -> None:
    """删本用例租户的台账行（`purge_expired(days=0)` 是"不清理"，别用它收尾）。"""
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import EntityGraphRun

    s = get_meta_session()
    try:
        s.query(EntityGraphRun).filter(
            EntityGraphRun.tenant_id == tenant).delete(synchronize_session=False)
        s.commit()
    finally:
        s.close()


def _step(sid=1, state="ok", **kw):
    base = {"step_id": sid, "purpose": "查转账", "state": state, "row_count": 3,
            "elapsed_ms": 40, "llm_ms": 900, "truncated": False,
            "sql": "SELECT * FROM transfers WHERE id = 1",
            "columns": ["id", "amount"], "rows": [{"id": 1, "amount": 100}]}
    base.update(kw)
    return base


# ---------------------------------------------------------------- 纯函数口径


def test_摘要不含行样本与列名_SQL默认不落():
    from octoever.utils.entity_graph_run_store import summarize_done

    out = summarize_done(_done(steps=[_step()]))
    steps = json.loads(out["steps_summary"])
    assert steps[0]["state"] == "ok" and steps[0]["row_count"] == 3
    blob = json.dumps(out, ensure_ascii=False)
    for leaked in ("amount", "SELECT", "张三", "取证摘要"):
        assert leaked not in blob, f"台账混进了 {leaked}"
    assert out["nodes"] == 7 and out["elapsed_ms"] == 1234
    assert out["llm_ms"] == 900


def test_打开keep_sql才落SQL原文():
    from octoever.utils.entity_graph_run_store import summarize_done

    out = summarize_done(_done(steps=[_step()]), keep_sql=True)
    assert "SELECT" in out["steps_summary"]


def test_政策拦截与SQL失败分开计数_空结果不是失败():
    from octoever.utils.entity_graph_run_store import summarize_done

    out = summarize_done(_done(steps=[
        _step(1, "ok"), _step(2, "empty"), _step(3, "denied", gate="cost"),
        _step(4, "failed", gate="sql", cause="exec_error")], counts={"exec_error": 1},
        primary="exec_error"))
    assert out["denied_steps"] == 1
    assert out["empty_steps"] == 1
    assert out["failed_steps"] == 1
    assert out["primary_cause"] == "exec_error"


def test_没有失败时主因是空串不是ok():
    from octoever.utils.entity_graph_run_store import summarize_done

    out = summarize_done(_done(steps=[_step()]))
    assert out["primary_cause"] == ""
    assert out["failure_counts"] == "{}"


def test_步骤超上限时如实带回被丢条数():
    from octoever.utils.entity_graph_run_store import (
        MAX_SUMMARY_STEPS, summarize_done)

    steps = [_step(i) for i in range(1, MAX_SUMMARY_STEPS + 5)]
    out = summarize_done(_done(steps=steps))
    assert len(json.loads(out["steps_summary"])) == MAX_SUMMARY_STEPS
    assert out["steps_dropped"] == 4
    assert out["steps_total"] == MAX_SUMMARY_STEPS + 4


# ---------------------------------------------------------------- 落库


def test_写入后能按租户读回_问题文本截断():
    from octoever.utils import entity_graph_run_store as S

    tenant = "egr_roundtrip"
    row = S.record(tenant_id=tenant, username="u1", request_id="req-1",
                   question="x" * 700, pack_id="public-security",
                   done=_done(steps=[_step()]))
    assert row is not None
    page = S.recent(tenant)
    assert page["total"] == 1
    item = page["items"][0]
    assert item["run_id"] == "req-1" and item["username"] == "u1"
    assert len(item["question"]) == 500
    assert item["pack_id"] == "public-security"
    assert item["steps"][0]["purpose"] == "查转账"
    assert "sql" not in item["steps"][0]
    _wipe(tenant)


def test_跨租户隔离():
    from octoever.utils import entity_graph_run_store as S

    a, b = "egr_alpha", "egr_beta"
    S.record(tenant_id=a, question="甲的研判", done=_done())
    assert S.count_for_tenant(a) >= 1
    assert all(x["question"] != "甲的研判" for x in S.recent(b)["items"])
    _wipe(a)


def test_关闭开关或无租户时不写():
    from octoever.config import settings
    from octoever.utils import entity_graph_run_store as S

    tenant = "egr_off"
    old = settings.entity_graph_runs_enabled
    settings.entity_graph_runs_enabled = False
    try:
        assert S.record(tenant_id=tenant, done=_done()) is None
        assert S.count_for_tenant(tenant) == 0
    finally:
        settings.entity_graph_runs_enabled = old
    assert S.record(tenant_id="", done=_done()) is None


def _insert_old(tenant: str, when: datetime, question: str = "旧的") -> None:
    """直接写一条旧行（⚠️ 不能走 `record(created_at=旧)`：写完会**当场**被保留期清掉）。"""
    import uuid

    from octoever.models.base import get_meta_session
    from octoever.models.utilities import EntityGraphRun

    s = get_meta_session()
    try:
        s.add(EntityGraphRun(id=uuid.uuid4().hex[:16], tenant_id=tenant,
                             question=question, created_at=when))
        s.commit()
    finally:
        s.close()


def test_保留期只清本租户过期行():
    from octoever.utils import entity_graph_run_store as S

    old_tenant, fresh_tenant = "egr_old", "egr_fresh"
    long_ago = datetime.now() - timedelta(days=40)
    _insert_old(old_tenant, long_ago)
    _insert_old(fresh_tenant, long_ago)
    # 新写一条（旧租户）⇒ 只清**本租户**过期行
    S.record(tenant_id=old_tenant, done=_done())
    assert S.count_for_tenant(old_tenant) == 1
    assert S.count_for_tenant(fresh_tenant) == 1, "别的租户的过期行不该被顺手删"
    _wipe(old_tenant)
    _wipe(fresh_tenant)


# ---------------------------------------------------------------- 接缝


def test_record_run_对替身ctx不抛且不写():
    from octoever.entity_graph import session

    session._record_run(object(), None, _done())  # 缺 tenant_id ⇒ 静默跳过


def test_record_run_写库异常被吞掉():
    from octoever.entity_graph import session
    from octoever.utils import entity_graph_run_store as S

    ctx = SimpleNamespace(tenant_id="egr_boom", username="u", request_id="r",
                          question="q", datasource_id="ds", db_name="db")

    def _boom(**kw):
        raise RuntimeError("库挂了")

    old = S.record
    S.record = _boom
    try:
        session._record_run(ctx, None, _done())  # ⛔ 不许抛（SSE 流不能断）
    finally:
        S.record = old


# ---------------------------------------------------------------- 端点


def _client(role: str = "analyst", username: str = "egr_user"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    UserStore().create(username, "Dummy@12345", "default", role=role)
    token = create_token(username, "default", role)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def test_端点返回本空间台账与保留口径():
    from octoever.utils import entity_graph_run_store as S

    S.record(tenant_id="default", username="egr_user", question="端到端",
             done=_done(steps=[_step()]))
    client = _client()
    r = client.get("/api/v1/entity-graph/runs", params={"limit": 5})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["retention_days"] >= 0
    assert isinstance(body["items"], list) and body["total"] >= 1
    assert any(x["question"] == "端到端" for x in body["items"])
    # 步骤摘要里默认没有 SQL
    item = next(x for x in body["items"] if x["question"] == "端到端")
    assert "sql" not in item["steps"][0]
    _wipe("default")
