"""R5 —— 提取任务提交端点的幂等（`create_task(dedupe_key=...)`）。

症状（修之前）：`POST /extraction/tasks` 的 id 是 `_hash_id(name + _now())`，而 `_now()` **秒级**
⇒ 重发**跨秒就建两行**（两次独立 `run_task` ⇒ **N 倍 LLM token**）、**同一秒就撞主键 ⇒ 500**。

修法：提交端点传「请求身份指纹」当 `dedupe_key` ⇒ id 由指纹派生 ⇒ 撞上已有行时按状态分流：
  - 非终态（`pending`/`running`/`paused`）⇒ **幂等重放**（返回已有行，`reused=True`，🔴 只读不写）
  - 终态（`completed`/`failed`/`partial`/`cancelled`）⇒ **不去重**，换唯一 id 建新行

⚠️ 本文件里 `run_task` 的调用次数是**头条判据** —— 它才是直接对应"N 倍 token"的那一条。
   断言"只建了一行"是间接的（可以在别处补一行）。
"""

from __future__ import annotations

import pytest

from octoever.extraction.engine import ExtractionEngine
from octoever.extraction.store import (
    _DEDUPE_ACTIVE_STATUSES,
    TASK_STATUSES,
    ExtractionTask,
    _hash_id,
    dedupe_key_for,
    get_extraction_store,
)


def _key(tenant, *, created_by="alice", name="同一份配置", source=None,
         exec_settings=None, config_id="cfg1", model_id="mdl1"):
    return dedupe_key_for(
        tenant_id=tenant, created_by=created_by, name=name,
        config_id=config_id, model_id=model_id,
        source=source if source is not None else {"type": "db_field", "table_name": "t"},
        exec_settings=exec_settings if exec_settings is not None else {"concurrency": 2},
    )


def _task(name="同一份配置", **kw):
    return ExtractionTask(name=name, config_id="cfg1", model_id="mdl1",
                          source={"type": "db_field", "table_name": "t"},
                          exec_settings={"concurrency": 2}, created_by="alice", **kw)


def _snapshot(task_id: str, tenant: str) -> dict:
    """整行快照（**所有列**）—— 「重放不写」要按整行判，⛔ 不是挑几个字段看。"""
    from octoever.models.base import get_meta_session
    from octoever.models.extraction import ExtractionTask as ET

    session = get_meta_session()
    try:
        row = session.query(ET).filter(ET.id == task_id, ET.tenant_id == tenant).one()
        return {c.name: getattr(row, c.name) for c in ET.__table__.columns}
    finally:
        session.close()


# ═══════════════ 结构护栏 ═══════════════

def test_dedupe_active_statuses_are_real_statuses():
    """重放判据用的状态词必须真在词表里 —— 拼错一个（如 `success` vs `completed`）会静默不去重。"""
    assert set(_DEDUPE_ACTIVE_STATUSES) <= set(TASK_STATUSES)
    # ⚠️ 终态必须**不在**重放集合里：在的话"重跑"会被静默吞掉。
    assert not ({"completed", "failed", "partial", "cancelled"} & set(_DEDUPE_ACTIVE_STATUSES))


# ═══════════════ 指纹稳定性 ═══════════════

def test_fingerprint_is_order_insensitive():
    """🔴 `exec_settings` 键序不同、内容相同 ⇒ **同一个指纹**（否则去重静默失效）。"""
    a = _key("t_fp", exec_settings={"a": 1, "b": 2})
    b = _key("t_fp", exec_settings={"b": 2, "a": 1})
    assert a == b


def test_fingerprint_includes_created_by():
    assert _key("t_fp", created_by="alice") != _key("t_fp", created_by="bob")


def test_fingerprint_includes_tenant():
    assert _key("t_fp_a") != _key("t_fp_b")


@pytest.mark.parametrize("mutate", [
    lambda: _key("t_fp", name="另一个名字"),
    lambda: _key("t_fp", config_id="cfg2"),
    lambda: _key("t_fp", model_id="mdl2"),
    lambda: _key("t_fp", source={"type": "db_field", "table_name": "t", "nested": {"x": 1}}),
    lambda: _key("t_fp", exec_settings={"concurrency": 3}),
])
def test_fingerprint_changes_when_payload_changes(mutate):
    """内容变了一个字段就必须换指纹 —— 否则两个不同的任务会被静默合并。"""
    assert mutate() != _key("t_fp")


# ═══════════════ 重放 ═══════════════

def test_same_payload_twice_creates_one_row_and_replays():
    tenant = "t_replay_1"
    store = get_extraction_store(tenant)
    key = _key(tenant)

    first = store.create_task(_task(), dedupe_key=key)
    second = store.create_task(_task(), dedupe_key=key)

    assert second.id == first.id
    assert second.reused is True
    assert first.reused is False
    assert len([t for t in store.list_tasks() if t.name == first.name]) == 1


def test_replay_writes_nothing_to_the_existing_row():
    """🔴 重放分支**只读** —— 整行逐列比对，一个字段都不许变。

    撞上的那一行可能是别人的真实任务（id 只是 48 bit 哈希），写它就是改别人的数据。
    红线出处：`docs/archive/skill-pack-design.md` §78「撞名只跳过，绝不 UPDATE」。
    """
    tenant = "t_replay_2"
    store = get_extraction_store(tenant)
    key = _key(tenant)

    first = store.create_task(_task(), dedupe_key=key)
    # 先往这一行里塞可辨认的状态（模拟"正在跑、已经有进度"）
    store.update_task(first.id, {"status": "running", "total_count": 7,
                                 "success_count": 3, "progress_pct": 42.5})
    before = _snapshot(first.id, tenant)

    replayed = store.create_task(_task(), dedupe_key=key)

    assert replayed.reused is True
    assert replayed.id == first.id
    assert _snapshot(first.id, tenant) == before, "重放动了既有行 —— 违反只读红线"


def test_replay_returns_cached_progress_not_a_stale_row():
    """重放返回的是**内存里那份**（引擎的进度先落内存）—— 别把旧行盖回去。"""
    tenant = "t_replay_3"
    store = get_extraction_store(tenant)
    key = _key(tenant)

    first = store.create_task(_task(), dedupe_key=key)
    store.update_task(first.id, {"status": "running", "total_count": 99})

    replayed = store.create_task(_task(), dedupe_key=key)
    assert replayed.total_count == 99
    assert replayed.status == "running"


def test_terminal_row_is_not_deduped():
    """🔴 终态**不去重** —— 「同一份配置再跑一遍」是合法意图（调度器每次触发都在做）。

    变异：把判据写成"永久去重"（忽略状态）⇒ 本用例当场红。
    """
    tenant = "t_terminal"
    store = get_extraction_store(tenant)
    key = _key(tenant)

    first = store.create_task(_task(), dedupe_key=key)
    store.update_task(first.id, {"status": "completed"})

    again = store.create_task(_task(), dedupe_key=key)
    assert again.id != first.id
    assert again.reused is False


@pytest.mark.parametrize("terminal", ["completed", "failed", "partial", "cancelled"])
def test_every_terminal_status_allows_a_new_row(terminal):
    """四种终态都要能重跑（⛔ 别只覆盖 `completed`）。"""
    tenant = f"t_terminal_{terminal}"
    store = get_extraction_store(tenant)
    key = _key(tenant)

    first = store.create_task(_task(), dedupe_key=key)
    store.update_task(first.id, {"status": terminal})
    assert store.create_task(_task(), dedupe_key=key).id != first.id


def test_paused_is_still_deduped():
    """`paused` 是"停着等恢复" ⇒ 还是同一次提交，要重放。"""
    tenant = "t_paused"
    store = get_extraction_store(tenant)
    key = _key(tenant)

    first = store.create_task(_task(), dedupe_key=key)
    store.update_task(first.id, {"status": "paused"})
    replayed = store.create_task(_task(), dedupe_key=key)
    assert replayed.reused is True
    assert replayed.id == first.id


def test_different_payload_is_not_merged():
    tenant = "t_diff"
    store = get_extraction_store(tenant)
    a = store.create_task(_task(name="任务A"), dedupe_key=_key(tenant, name="任务A"))
    b = store.create_task(_task(name="任务B"), dedupe_key=_key(tenant, name="任务B"))
    assert a.id != b.id and b.reused is False


def test_different_creator_is_not_merged():
    """甲的重发不能吞掉乙的新建。"""
    tenant = "t_creator"
    store = get_extraction_store(tenant)
    a = store.create_task(_task(), dedupe_key=_key(tenant, created_by="alice"))
    b = store.create_task(_task(), dedupe_key=_key(tenant, created_by="bob"))
    assert a.id != b.id


def test_second_submit_in_the_same_second_does_not_500():
    """🔴 修之前**同一秒同名**会撞主键 ⇒ `rollback; raise` ⇒ 500。现在必须变成重放。

    变异：退回 `task.id = _hash_id(task.name + _now())` ⇒ 本用例红（抛 `IntegrityError`）。
    """
    tenant = "t_samesec"
    store = get_extraction_store(tenant)
    key = _key(tenant)

    first = store.create_task(_task(), dedupe_key=key)
    second = store.create_task(_task(), dedupe_key=key)  # 同一秒，无 sleep
    assert second.reused is True and second.id == first.id


# ═══════════════ 并发 / 窄捕获 ═══════════════

def test_cross_tenant_pk_clash_is_raised_not_swallowed():
    """🔴 分流逻辑**只**认「同一租户的幂等重放」。

    人为让两个租户算出同一个 id（真发生就是 48 bit 哈希撞车）：
    另一个租户查不到自己的行 ⇒ 必须**原样抛** IntegrityError。
    变异：改成"撞主键就返回已有行"（不按租户查）⇒ 本用例红（异常被吞 ⇒ 静默丢任务）。
    """
    key = _key("t_collide_a")
    get_extraction_store("t_collide_a").create_task(_task(), dedupe_key=key)

    with pytest.raises(Exception) as ei:
        get_extraction_store("t_collide_b").create_task(_task(), dedupe_key=key)
    assert "nique" in str(ei.value) or "ntegrity" in repr(ei.value)


def test_reused_flag_is_not_persisted():
    """`reused` 是**读时标记**，⛔ 不落库（`ExtractionTask` ORM 上没有这一列）。"""
    from octoever.models.extraction import ExtractionTask as ET

    assert "reused" not in ET.__table__.columns


# ═══════════════ 调度器 / 链任务路径不受影响 ═══════════════

def test_default_path_derivation_is_byte_identical(monkeypatch):
    """🔴 不传 `dedupe_key` ⇒ id 派生**逐字未变**。

    调度器**刻意**每次新建一行（那是它记 `schedule_history` 的方式）⇒ 一旦把新派生做成默认值，
    第二次触发就会撞上第一次的 id，表现是「**定时任务静默不再运行**」。
    变异：把 `_hash_id(dedupe_key)` 或随机派生写成默认 ⇒ 本用例红。
    """
    monkeypatch.setattr("octoever.extraction.store._now", lambda: "2026-01-01 00:00:00")
    store = get_extraction_store("t_sched")
    t = store.create_task(ExtractionTask(name="定时任务"))
    assert t.id == _hash_id("定时任务2026-01-01 00:00:00")
    assert t.reused is False


def test_same_name_without_dedupe_key_still_creates_new_rows(monkeypatch):
    """调度器两次触发（同秒同名、都不传 dedupe_key）⇒ 两行 —— 这是**要**的行为，别顺手改掉。"""
    monkeypatch.setattr("octoever.extraction.store._now", lambda: "2026-01-01 00:00:00")
    store = get_extraction_store("t_sched2")
    a = store.create_task(ExtractionTask(name="定时任务"))
    b = store.create_task(ExtractionTask(id=_hash_id("另一次触发"), name="定时任务"))
    assert a.id != b.id


# ═══════════════ 端点：run_task 调用次数（头条） ═══════════════

@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-idem"


def _client(_jwt_secret, user="idem_analyst", role="analyst"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    UserStore().create(user, "Analyst@12345", "default", role=role)
    token = create_token(user, "default", role)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def test_duplicate_submit_runs_the_task_exactly_once(monkeypatch, _jwt_secret):
    """🔴🔴 头条：同一份内容连提交 2 次 ⇒ `run_task` 只被调用 **1** 次。

    这是唯一直接对应「N 倍 LLM token」的断言。用 `call_mode: "sync"` 让 `run_task` 在响应
    返回前就跑到 ⇒ 计数确定，不依赖 `asyncio.create_task` 的调度时机。
    """
    calls: list[str] = []

    async def _fake_run_task(self, task_id, *a, **kw):
        calls.append(task_id)

    monkeypatch.setattr(ExtractionEngine, "run_task", _fake_run_task)

    body = {"name": "幂等头条", "config_id": "", "model_id": "", "source": {},
            "exec_settings": {"call_mode": "sync"}}
    c = _client(_jwt_secret)

    r1 = c.post("/api/v1/extraction/tasks", json=body)
    assert r1.status_code == 200, r1.text
    assert r1.json()["reused"] is False

    r2 = c.post("/api/v1/extraction/tasks", json=body)
    assert r2.status_code == 200, r2.text
    assert r2.json()["reused"] is True
    assert r2.json()["id"] == r1.json()["id"]

    assert calls == [r1.json()["id"]], f"run_task 被调了 {len(calls)} 次（期望 1）"


def test_replay_response_marks_reused(monkeypatch, _jwt_secret):
    """重放要能被调用方看见（`reused: true`）—— ⛔ 不能静默合并。"""
    async def _fake_run_task(self, task_id, *a, **kw):
        return None

    monkeypatch.setattr(ExtractionEngine, "run_task", _fake_run_task)
    body = {"name": "标记可见", "config_id": "", "model_id": "", "source": {},
            "exec_settings": {"call_mode": "sync"}}
    c = _client(_jwt_secret, user="idem_analyst2")

    assert c.post("/api/v1/extraction/tasks", json=body).json()["reused"] is False
    r2 = c.post("/api/v1/extraction/tasks", json=body)
    assert r2.json()["reused"] is True
    assert r2.json()["status"] == "ok"          # 🔴 200 语义，⛔ 不是 409


def test_replay_schedules_no_run_on_the_default_async_path(monkeypatch, _jwt_secret):
    """🔴 上面那条用的是 `call_mode: sync`；**真正的默认是 async**
    （`asyncio.create_task(engine.run_task(...))`）⇒ 默认路径必须单独钉一遍。

    判据取**派发次数**（`asyncio.create_task` 被调几次），因为 async 分支下 `run_task` 的
    执行时机不确定，数"跑了几次"会假绿。
    ⚠️ 替换的是**本模块的 `asyncio` 绑定**（`monkeypatch.setattr` 到模块属性），
    不是全局 `asyncio.create_task` —— 后者会波及整个测试进程。
    """
    import types as _types

    import octoever.api.routes_extraction_task as _mod

    dispatched: list = []
    monkeypatch.setattr(_mod, "asyncio", _types.SimpleNamespace(
        create_task=lambda coro: dispatched.append(coro) or coro.close()))

    body = {"name": "默认异步路径", "config_id": "", "model_id": "", "source": {},
            "exec_settings": {}}                       # ⛔ 不传 call_mode ⇒ 走 async
    c = _client(_jwt_secret, user="idem_analyst4")

    assert c.post("/api/v1/extraction/tasks", json=body).json()["reused"] is False
    assert len(dispatched) == 1, "第一次提交应当派发一次 run"

    r2 = c.post("/api/v1/extraction/tasks", json=body)
    assert r2.json()["reused"] is True
    assert len(dispatched) == 1, "重放**不许**再派发一次 run（N 倍 token 的来源）"


def test_replay_does_not_write_counts_onto_the_running_row(monkeypatch, _jwt_secret):
    """🔴 重放必须**在建行之后立刻返回** —— 不然端点那句
    `update_task(total_count/pending_count)` 会把**正在跑的行**的进度抹掉。"""
    async def _fake_run_task(self, task_id, *a, **kw):
        return None

    monkeypatch.setattr(ExtractionEngine, "run_task", _fake_run_task)
    body = {"name": "进度别被抹", "config_id": "", "model_id": "", "source": {},
            "exec_settings": {"call_mode": "sync"}}
    c = _client(_jwt_secret, user="idem_analyst3")

    tid = c.post("/api/v1/extraction/tasks", json=body).json()["id"]
    store = get_extraction_store("default")
    store.update_task(tid, {"status": "running", "total_count": 55})
    before = _snapshot(tid, "default")

    assert c.post("/api/v1/extraction/tasks", json=body).json()["reused"] is True
    assert _snapshot(tid, "default") == before
