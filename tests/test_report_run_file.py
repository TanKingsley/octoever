"""BR-5：`GET /api/v1/reports/runs/{run_id}/file` —— 产物下载的**授权**判据。

钉的是四件事（每件都配一条反例，免得"全绿但其实什么都没拦"）：

1. **创建者**能下载到自己那份（200 + 逐字节相同）。
2. **别人**一律 404，且与"不存在"**同一句** —— 否则 404/403 的差异本身就是探针。
3. **计划收件人**能下载；**裸邮箱**收件人**不能**（他拿的是邮件附件，没有登录身份）。
4. **没有归档文件**时，已授权的人看到的是"没有归档文件"，不是一句干巴巴的 404
   （不然用户会以为链接坏了）。

⚠️ 这套用例**不跑真生成**（那要指标执行器 + 回环令牌）：直接 `record_run` +
`AgentAttachmentStore.store` + `update_run_file`，把端点真正依赖的那三列喂成真值。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

TENANT = "default"
CREATOR = "rf_creator"
OTHER = "rf_other"
ADMIN = "rf_admin"
CONV = "conv-run-file"
FILENAME = "测试报告.docx"
DATA = b"PK\x03\x04fake-docx-bytes"


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config

    _config.settings.jwt_secret = "test-secret-for-run-file-0123456789"
    yield
    _config.settings.jwt_secret = ""


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore

    store = UserStore()
    for name, role in ((CREATOR, "analyst"), (OTHER, "analyst"), (ADMIN, "admin")):
        if store.get(name) is None:
            store.create(name, "Run@File12345", TENANT, role=role)
    yield


@pytest.fixture(autouse=True)
def _gate(monkeypatch):
    """模块闸门开着（关掉的话所有请求先 403，测不到授权那几条）。"""
    import octoever.utils.tenant_features as tf

    monkeypatch.setattr(tf, "get_features", lambda _tid: {"agent": True, "nl2sql": True})


@pytest.fixture
def _cleanup():
    """登记本次造的行/附件，用例结束一并删掉（别把 files 目录留成垃圾）。"""
    runs: list[str] = []
    atts: list[tuple[str, str, str]] = []
    yield runs, atts
    from octoever.models.base import get_meta_session
    from octoever.models.report import ReportRun

    session = get_meta_session()
    try:
        for rid in runs:
            session.query(ReportRun).filter(ReportRun.id == rid).delete()
        session.commit()
    finally:
        session.close()
    from octoever.agent.attachments import AgentAttachmentStore

    for tenant_id, username, att_id in atts:
        AgentAttachmentStore(tenant_id, username, CONV).delete(att_id)


def _client(user: str, role: str = "analyst") -> TestClient:
    from octoever.auth.jwt_handler import create_token

    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, TENANT, role)}"})


def _make_run(_cleanup, *, with_file: bool = True, username: str = CREATOR,
              plan_id: str = "", tenant_id: str = TENANT) -> str:
    from octoever.agent.attachments import KIND_FULL, AgentAttachmentStore
    from octoever.report.store import record_run, update_run_file

    runs, atts = _cleanup
    run_id = record_run(
        tenant_id=tenant_id, report_id="monthly_trend", report_version="1",
        trigger="manual", status="ok", title="测试报告", username=username,
        sections=[], plan_id=plan_id)
    assert run_id, "运行记录没写进去（用例前提不成立）"
    runs.append(run_id)
    if with_file:
        att_id = AgentAttachmentStore(tenant_id, username, CONV).store(
            data=DATA, filename=FILENAME, ext="docx", kind=KIND_FULL,
            text_chars=len(DATA), text="fake")
        assert att_id, "附件没存下（用例前提不成立）"
        atts.append((tenant_id, username, att_id))
        assert update_run_file(tenant_id=tenant_id, run_id=run_id,
                               attachment_id=att_id, conversation_id=CONV)
    return run_id


def _plan(_cleanup, *, recipients: list[str]) -> str:
    from octoever.report.plan_store import get_plan_store

    plan = get_plan_store(TENANT).create(
        report_id="monthly_trend", cron="0 9 * * 1", created_by=CREATOR,
        name="周报", recipients=recipients)
    assert plan is not None
    return plan.id


def test_创建者能下载到自己那一份(_users, _cleanup):
    run_id = _make_run(_cleanup)
    r = _client(CREATOR).get(f"/api/v1/reports/runs/{run_id}/file")
    assert r.status_code == 200, r.text
    assert r.content == DATA, "🔴 下载到的不是那份文件（字节不一致）"
    assert "wordprocessingml.document" in r.headers["content-type"]


def test_别人一律404且与不存在同一句(_users, _cleanup):
    run_id = _make_run(_cleanup)
    mine = _client(OTHER).get(f"/api/v1/reports/runs/{run_id}/file")
    ghost = _client(OTHER).get("/api/v1/reports/runs/does-not-exist-0000/file")
    assert mine.status_code == 404
    assert ghost.status_code == 404
    # 🔴 两句话必须逐字相同：差异本身就是"这个 id 存在吗"的探针
    assert mine.json()["detail"] == ghost.json()["detail"], (
        "🔴 「不是你的」与「不存在」回了不同的话 —— 那就成了一把存在性探针")


def test_管理员能下载别人的(_users, _cleanup):
    run_id = _make_run(_cleanup)
    r = _client(ADMIN, "admin").get(f"/api/v1/reports/runs/{run_id}/file")
    assert r.status_code == 200, r.text
    assert r.content == DATA


def test_计划收件人能下载_裸邮箱不算(_users, _cleanup):
    plan_id = _plan(_cleanup, recipients=[OTHER, "someone@example.com"])
    run_id = _make_run(_cleanup, plan_id=plan_id)

    ok = _client(OTHER).get(f"/api/v1/reports/runs/{run_id}/file")
    assert ok.status_code == 200, ok.text

    # 只有裸邮箱的那个人**没有登录身份** ⇒ 不能拿"邮箱"当用户名比中
    from octoever.auth.user_store import UserStore

    if UserStore().get("someone@example.com") is None:
        r = _client("someone@example.com").get(
            f"/api/v1/reports/runs/{run_id}/file")
        assert r.status_code in (401, 403, 404), "🔴 裸邮箱被当成了登录身份"


def test_没有归档文件时说清原因(_users, _cleanup):
    run_id = _make_run(_cleanup, with_file=False)
    r = _client(CREATOR).get(f"/api/v1/reports/runs/{run_id}/file")
    assert r.status_code == 404
    assert "归档" in r.json()["detail"], (
        "🔴 已授权的人只该看到「没有归档文件」，⛔ 别回落成「没有这条运行记录」")


def test_跨租户查不到(_users, _cleanup):
    """`run_file()` 的 WHERE 恒带 `tenant_id` ⇒ 别的空间那条在这里就是"没有"。"""
    run_id = _make_run(_cleanup, tenant_id="other_space")
    r = _client(CREATOR).get(f"/api/v1/reports/runs/{run_id}/file")
    assert r.status_code == 404


def test_下载写审计(_users, _cleanup, monkeypatch):
    calls: list[tuple] = []

    def _rec(*args, **kwargs):
        calls.append((args, kwargs))

    monkeypatch.setattr("octoever.utils.audit_log.audit", _rec)
    run_id = _make_run(_cleanup)
    r = _client(CREATOR).get(f"/api/v1/reports/runs/{run_id}/file")
    assert r.status_code == 200, r.text
    assert calls, "🔴 下载没有留审计 —— 「谁什么时候把这份数据拿走了」答不出来"
    text = str(calls[0])
    assert "报告下载" in text and run_id in text


def test_文件已被清理时404而不是空响应(_users, _cleanup):
    """`path_of()` 不判存在 ⇒ 端点必须自己 `exists()`，否则回 200 + 空响应体。"""
    from octoever.agent.attachments import AgentAttachmentStore

    run_id = _make_run(_cleanup)
    from octoever.models.base import get_meta_session
    from octoever.models.report import ReportRun

    session = get_meta_session()
    try:
        row = session.query(ReportRun).filter(ReportRun.id == run_id).first()
        att_id, conv_id = row.attachment_id, row.conversation_id
    finally:
        session.close()
    AgentAttachmentStore(TENANT, CREATOR, CONV).delete(att_id)
    assert AgentAttachmentStore(TENANT, CREATOR, CONV).path_of(att_id, "docx") \
        .exists() is False

    r = _client(CREATOR).get(f"/api/v1/reports/runs/{run_id}/file")
    assert r.status_code == 404
    assert r.content and r.json().get("detail"), "🔴 回了 200/空响应体（前端会当成下载成功）"
