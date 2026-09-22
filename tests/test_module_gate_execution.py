"""执行层能力闸门 —— 本设计**最容易回归**的地方。

闸门的位置比闸门本身重要，放错一格就会出错，而且两种错法都不会报错：

🔴 错法一（放太少）：只在 HTTP 层拦。定时任务根本不经过 HTTP
    （crawl/runner.py 里就是 `asyncio.create_task`）⇒「入口关了但夜里照样在跑」。
🔴 错法二（放太多）：把「已进入系统的工作」也拦掉。三个具体位置：
    · 爬虫 `_tick` 的 `_retry_due_runs`（在源循环**之后**）—— 写成开头 return 就把它一起杀了；
    · 提取的出队回调 `origin="dequeue"`（容量满时落成 pending 行，重启后靠它拉起）；
    · 提取的 `_catch_up`（先建行再 run_task）—— 只拦 run_task 会每次重启堆一条幽灵 pending 行。

不变式：**闸门只挡「新进入系统的工作」，已进入系统的一律走完。**

每组断言都配一个**反向对照组**（features 全开时同一路径必须跑通），
否则把「默认拦」实现成「永远拦」也能骗过测试。
"""

from __future__ import annotations

import asyncio
import types

import pytest

from octoever.cost.store import RECORD_TYPES
from octoever.crawl.scheduler import CrawlScheduler
from octoever.crawl.source_store import STATUS_APPROVED
from octoever.extraction.engine import ExtractionEngine, _RUNNING_TASKS
from octoever.extraction.scheduler import ExtractionScheduler
from octoever.extraction.store import ExtractionTask, get_extraction_store
from octoever.utils import tenant_features as tf

# 复用并发测试里那套「引擎 + 假调度器 + 纯内存 store」的脚手架，
# 它们解决的正是同一类问题（不想碰真实 DB / 真实调度槽位）。
from tests.test_extraction_engine_concurrency import (
    _FakeSched,
    _arm_in_memory_store,
    _patch_schedule,
)

TENANT = "t_gate"


# ═══════════════════════════════════════════════════════════
# 打桩：把某租户的能力开关钉成「全关」/「全开」
# ═══════════════════════════════════════════════════════════

def _stub_features(monkeypatch, enabled: bool):
    """钉住能力开关。

    打在 `tenant_features.get_features` 上而不是各调用点 —— 全仓的
    `is_enabled()` 与 `get_features()` 都汇聚到它，一个打桩点覆盖全部闸门，
    没有「漏打某一个调用点所以测试假过」的可能。
    """
    value = {m: enabled for m in RECORD_TYPES}
    monkeypatch.setattr(tf, "get_features", lambda tenant_id: dict(value))


@pytest.fixture
def _disabled(monkeypatch):
    _stub_features(monkeypatch, False)
    tf._features_cache.clear()


@pytest.fixture
def _enabled(monkeypatch):
    _stub_features(monkeypatch, True)
    tf._features_cache.clear()


# ═══════════════════════════════════════════════════════════
# 爬虫：执行层
# ═══════════════════════════════════════════════════════════

_SRC = {
    "id": "src-1", "name": "测试源", "status": STATUS_APPROVED, "enabled": True,
    "data_source_id": "", "schedule": {"type": "manual"},
}

# 🔴 每个整点都到期。不能用 daily：`_due` 对 daily 要求 `tm_min == 0`
#（见 crawl/scheduler.py:225），非整点跑测试时源根本不 due ⇒
#「模块关闭时源没被触发」会因为**源本来就不该触发**而假过，闸门拆了也是绿的。
_ALWAYS_DUE = {"type": "cron", "cron": "* * * * *"}


def _stub_launch_env(monkeypatch):
    """让 launch_run 走到「配额已用尽」为止 —— 用来证明它**越过了**能力闸门。

    配额耗尽抛的 QuotaExceeded 是 RuntimeError 子类，与能力闸门同一个类型族，
    所以断言必须看**消息**而不是类型。
    """
    monkeypatch.setattr("octoever.crawl.quota.budget", lambda _tid: 0)

    class _Lock:
        async def __aenter__(self):
            return True

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr("octoever.crawl.runner.distributed_lock", lambda *a, **k: _Lock())


@pytest.mark.asyncio
async def test_crawl_launch_run_blocks_new_work(_disabled, monkeypatch):
    """1a. 模块关闭 + 新工作（manual）⇒ RuntimeError 拦截（路由转 409）。"""
    _stub_launch_env(monkeypatch)
    from octoever.crawl.runner import launch_run

    with pytest.raises(RuntimeError) as ei:
        await launch_run(_SRC, TENANT, trigger="manual")
    assert "模块未开通" in str(ei.value)


@pytest.mark.asyncio
async def test_crawl_launch_run_retry_passes_gate(_disabled, monkeypatch):
    """1b. 🔴 D2：模块关闭 + **失败重试**（schedule_retry）⇒ 不被能力闸门拦。

    它会因为别的理由（配额耗尽）失败，但**绝不能**是「模块未开通」。
    这条防的正是「顺手把 schedule_retry 也拦了」——
    那种写法在下游会变成每 5 分钟无限重排（scheduler.py 的 except RuntimeError），
    不报错、不告警、行永远在。
    """
    _stub_launch_env(monkeypatch)
    from octoever.crawl.runner import launch_run

    try:
        await launch_run(_SRC, TENANT, trigger="schedule_retry")
    except Exception as e:  # noqa: BLE001 任何失败都行，只要不是被能力闸门拦的
        assert "模块未开通" not in str(e), f"重试被能力闸门拦了：{e}"


@pytest.mark.asyncio
async def test_crawl_launch_run_control_group(_enabled, monkeypatch):
    """1c. 反向对照组：开关全开时 manual 同样不被拦（防「永远拦」）。"""
    _stub_launch_env(monkeypatch)
    from octoever.crawl.runner import launch_run

    try:
        await launch_run(_SRC, TENANT, trigger="manual")
    except Exception as e:  # noqa: BLE001
        assert "模块未开通" not in str(e)


def _arm_crawl_scheduler(monkeypatch, *, sources, due_retry_rows=None):
    """把 CrawlScheduler._tick 的外部依赖全换成可观测的替身。"""
    import octoever.crawl.scheduler as cs

    class _Lock:
        async def __aenter__(self):
            return True

        async def __aexit__(self, *exc):
            return False

    launched: list[dict] = []
    queue_depth: list[int] = []

    async def _fake_launch_run(source, tenant_id, **kwargs):
        launched.append({"source_id": source.get("id"), **kwargs})
        return {"id": "run-x"}

    class _FakeSourceStore:
        def list(self, _tid):
            return sources

        def get(self, _tid, sid):
            return next((s for s in sources if s["id"] == sid), None)

    class _FakeDsStore:
        def list(self, _tid):
            return []

    monkeypatch.setattr(cs, "distributed_lock", lambda *a, **k: _Lock())
    monkeypatch.setattr(cs, "get_crawl_source_store", lambda: _FakeSourceStore())
    monkeypatch.setattr("octoever.crawl.data_source_store.get_data_source_store", lambda: _FakeDsStore())
    monkeypatch.setattr(cs, "launch_run", _fake_launch_run)
    monkeypatch.setattr(cs, "is_running", lambda _sid: False)
    monkeypatch.setattr(cs, "is_source_paused", lambda _s: False)
    monkeypatch.setattr(cs, "site_health_paused", lambda _h: False)
    monkeypatch.setattr(cs, "list_due_retries", lambda _tid: list(due_retry_rows or []))
    monkeypatch.setattr(cs, "claim_due_retry", lambda _rid: True)
    monkeypatch.setattr(cs, "budget", lambda _tid: None)
    monkeypatch.setattr(cs, "reschedule_retry", lambda *a, **k: None)
    monkeypatch.setattr("octoever.crawl.access.effective_source", lambda s, _tid: s)
    monkeypatch.setattr(
        cs, "metrics",
        types.SimpleNamespace(set_queue_depth=lambda tid, n: queue_depth.append(n),
                              quota_denied=lambda *a: None),
    )
    monkeypatch.setattr(CrawlScheduler, "_maybe_cleanup", lambda self, now: None)
    return launched, queue_depth


@pytest.mark.asyncio
async def test_crawl_tick_blocks_source_but_still_runs_retries(_disabled, monkeypatch):
    """2. 🔴 本设计最容易写错的一条：`_tick` 的闸门**只包源循环**。

    同时断言两件事（缺一不可）：
      · 源**没有**被触发（闸门生效）；
      · 到期重试**照常**被拉起（`_retry_due_runs` 在源循环之后，不能被开头 return 掉）。
    外加监控口径：due_skipped 恒 0（不是「逐源 raise 累加」那种假积压）。
    """
    sources = [{**_SRC, "schedule": _ALWAYS_DUE}]
    due_rows = [{"id": "run-failed-1", "source_id": "src-1", "retry_count": 0, "continuous": 0}]
    launched, queue_depth = _arm_crawl_scheduler(monkeypatch, sources=sources, due_retry_rows=due_rows)

    sched = CrawlScheduler(TENANT)
    sched._last_triggered.clear()
    await sched._tick()

    triggers = [c["trigger"] for c in launched]
    assert "schedule" not in triggers, f"模块已关闭，源仍被定时触发：{launched}"
    assert triggers == ["schedule_retry"], (
        f"到期重试没跑（D2 违规）—— 实际拉起：{launched}。"
        "多半是闸门被写成了 `_tick` 开头 return。"
    )
    assert queue_depth == [0], f"禁用租户不该报队列积压，实际 set_queue_depth={queue_depth}"


@pytest.mark.asyncio
async def test_crawl_tick_control_group(_enabled, monkeypatch):
    """2b. 反向对照组：开关全开时源**会**被触发。"""
    sources = [{**_SRC, "schedule": _ALWAYS_DUE}]
    launched, _ = _arm_crawl_scheduler(monkeypatch, sources=sources, due_retry_rows=[])

    sched = CrawlScheduler(TENANT)
    sched._last_triggered.clear()
    await sched._tick()

    assert [c["trigger"] for c in launched] == ["schedule"], "开关全开时源没被触发"


# ═══════════════════════════════════════════════════════════
# 提取：执行层
# ═══════════════════════════════════════════════════════════

def _arm_engine(monkeypatch, task_id: str):
    """造一个能跑到 `_execute` 的引擎，并把 `_execute` / `_extract_one` 换成记录器。"""
    _RUNNING_TASKS.clear()
    fake = _FakeSched()
    _patch_schedule(monkeypatch, fake)
    store = get_extraction_store(TENANT)
    inject = _arm_in_memory_store(monkeypatch, store)
    task = inject(ExtractionTask(
        id=task_id,
        name="闸门测试",
        source={"type": "db_field", "table_name": "users", "field_name": "name"},
        exec_settings={"concurrency": 1, "save_to_db": False},
        created_by="alice",
    ))
    engine = ExtractionEngine(TENANT)
    calls: list[str] = []

    # 打到类上 ⇒ self 会被绑进来（签名比读源码时看到的多一个 self）。
    # 少写这个 self 不会报「参数不对」，而是 TypeError 被 _run_task_inner 的
    # except Exception 吞掉 —— 于是「拦截」用例会假过（calls 恒空）。
    async def _fake_execute(_self, _task, _on_event, _control):
        calls.append("execute")

    monkeypatch.setattr(ExtractionEngine, "_execute", _fake_execute)
    return engine, store, task, calls


@pytest.mark.asyncio
async def test_extraction_blocks_new_work(_disabled, monkeypatch):
    """7. 模块关闭 + 新工作（默认 origin="manual"）⇒ 不执行。"""
    engine, _store, task, calls = _arm_engine(monkeypatch, "task-blocked")
    await engine.run_task(task.id)
    assert calls == [], "模块已关闭，新任务仍被执行"
    assert task.status != "running", f"被拦的任务不应进入 running，实际={task.status}"


@pytest.mark.asyncio
async def test_extraction_resume_passes(_disabled, monkeypatch):
    """4. 🔴 D2：恢复（origin="resume"）放行 —— 任务行早就存在，不是新工作。"""
    engine, _store, task, calls = _arm_engine(monkeypatch, "task-resume")
    await engine.run_task(task.id, origin="resume")
    assert calls == ["execute"], "恢复路径被拦住了（D2 违规）"


@pytest.mark.asyncio
async def test_extraction_dequeue_passes(_disabled, monkeypatch):
    """5. 🔴 D2：出队（origin="dequeue"）放行。

    设计稿的放行集合只写了 resume/retry —— `retry` 是死值，真正会卡死的是 `dequeue`：
    容量满时任务落成 pending 行，重启后靠出队回调重新拉起。漏了它 ⇒ 这些任务永远卡在 pending。
    """
    engine, _store, task, calls = _arm_engine(monkeypatch, "task-dequeue")
    await engine.run_task(task.id, origin="dequeue")
    assert calls == ["execute"], "出队路径被拦住了 ⇒ 关闭前排队的任务会永远卡 pending"


@pytest.mark.asyncio
async def test_extraction_manual_passes_when_enabled(_enabled, monkeypatch):
    """4b/5b/7b. 反向对照组：开关全开时默认 origin 也照常执行。"""
    engine, _store, task, calls = _arm_engine(monkeypatch, "task-enabled")
    await engine.run_task(task.id)
    assert calls == ["execute"], "开关全开时新任务被拦了（把「默认拦」写成了「永远拦」）"


@pytest.mark.asyncio
async def test_extraction_retry_failed_passes(_disabled, monkeypatch):
    """6. 🔴 D2：失败重试放行。

    `retry_failed` 从不调用 `run_task`，直接走 `_extract_one`，本就在执行层闸门覆盖面外 ——
    这条断言防的是将来有人「顺手」在它前面也加一句判断。
    """
    engine, store, task, _calls = _arm_engine(monkeypatch, "task-retry")
    task.failure_items = [{"index": 0}]
    monkeypatch.setattr(store, "get_results", lambda _tid, status="": [{"id": "r1", "index": 0, "source_content": "x", "source_ref": "u"}])
    monkeypatch.setattr(store, "update_result", lambda *a, **k: None)
    monkeypatch.setattr(ExtractionEngine, "_recalc_stats", lambda *a, **k: None)

    extracted: list[int] = []

    async def _fake_extract_one(_self, _content, _ref, index, *_a, **_k):
        extracted.append(index)
        return {"status": "success"}

    monkeypatch.setattr(ExtractionEngine, "_extract_one", _fake_extract_one)

    n = await engine.retry_failed(task.id)
    assert extracted, "失败重试没跑起来（D2 违规）"
    assert n == 1


def _arm_extraction_scheduler(monkeypatch) -> list[str]:
    """造一个「一定到期」的提取调度器，并把 `_engine.run_task` 换成记录器。

    🔴 两处都必须是**真到期**的，否则这条测试会假过（已用变异测试验过一次）：
    · `_tick` 走 `_should_trigger` —— 用 daily 的话只有恰好在 00:00 跑才为真；
      用 cron `* * * * *` 才与时钟无关。
    · `_catch_up` 的到期判据是 `next_run < now_str`，而真实 `calc_next_run`
      **永远返回未来时刻**（daily/hourly/weekly/cron 四种全都没有「已过」分支）
      ⇒ 该分支实际上打不到。这里直接把 `calc_next_run` 打桩成过去时刻，
      把「建行在闸门之后」这段逻辑逼到活路上。
    """
    created: list[str] = []
    ran: list[str] = []

    class _FakeStore:
        def list_tasks(self, **kwargs):
            return [ExtractionTask(
                id="sched-1", name="定时任务", config_id="", model_id="",
                source={"type": "db_field", "table_name": "users", "field_name": "name"},
                exec_settings={"schedule_type": "cron", "schedule_enabled": True,
                               "schedule_cron": "* * * * *"},
                created_by="alice",
            )]

        def create_task(self, t):
            created.append(t.name)
            return t

        def update_task(self, *a, **k):
            return None

    class _FakeEngine:
        async def run_task(self, task_id, *a, **k):
            ran.append(task_id)

    class _Lock:
        async def __aenter__(self):
            return True

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr("octoever.extraction.scheduler.distributed_lock", lambda *a, **k: _Lock())
    monkeypatch.setattr(ExtractionScheduler, "calc_next_run",
                        lambda self, t: "2000-01-01 00:00")   # 恒「已过」

    sched = ExtractionScheduler(TENANT)
    monkeypatch.setattr(sched, "_store", _FakeStore())
    monkeypatch.setattr(sched, "_engine", _FakeEngine())
    monkeypatch.setattr(sched, "_maybe_cleanup", lambda now: None)
    # 🔴 必须把**武装好的这个实例**交出去：桩打在实例上，测试里再 new 一个
    # 就是全新对象（用真 store / 真 engine），断言会静默地永远为真/为假。
    return sched, created


@pytest.mark.asyncio
async def test_extraction_scheduler_does_not_create_rows_when_disabled(_disabled, monkeypatch):
    """8. 调度器早退兜底：模块关闭时 `_tick` / `_catch_up` 都不得新建任务行。

    `_catch_up` 是「先 create_task 建行、再 run_task」——只在 run_task 拦的话，
    禁用租户**每次应用重启都会新增一条永远 pending 的补齐行**（每个定时任务一条），无人回收。
    """
    sched, created = _arm_extraction_scheduler(monkeypatch)

    await sched._tick()
    await sched._catch_up()

    assert created == [], f"模块关闭时调度器仍新建了任务行：{created}"


@pytest.mark.asyncio
async def test_extraction_scheduler_control_group(_enabled, monkeypatch):
    """8b. 反向对照组 —— 证明上面的夹具**本来真的会建行**。

    没有这条，「禁用时不建行」可能只是因为夹具根本没到期（本文件的第一次实现
    正是这样假过的：daily 调度在非 00:00 时 `_should_trigger` 恒 False）。
    """
    sched, created = _arm_extraction_scheduler(monkeypatch)

    await sched._tick()
    await sched._catch_up()

    assert len(created) == 2, f"开关全开时定时与补齐各应建一行，实际建了：{created}"


# ═══════════════════════════════════════════════════════════
# HTTP 层单独一组
# ═══════════════════════════════════════════════════════════

def test_http_layer_retry_passes_but_reads_blocked():
    """D1 与 D2 的交界处 —— 最容易被「整片前缀挂闸」误伤的一条。

    `POST /api/v1/extraction/tasks/{id}/retry` 必须**不是** 403；
    `GET /api/v1/extraction/tasks` 必须**是** 403。
    """
    from fastapi.testclient import TestClient

    from octoever.main import app
    from octoever.utils.tenant_store import get_tenant_store

    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-module-gate-tests-0123456789"

    store = get_tenant_store()
    store.create("t_http_gate", "HTTP 闸门", "")
    store.update("t_http_gate", features={"extraction": False})
    tf._features_cache.clear()

    from octoever.auth.user_store import UserStore
    UserStore().create("u_http_gate", "Dummy@12345", "t_http_gate", role="admin")
    from octoever.auth.jwt_handler import create_token
    client = TestClient(app, headers={"Authorization": f"Bearer {create_token('u_http_gate', 't_http_gate', 'admin')}"})

    try:
        r = client.post("/api/v1/extraction/tasks/nonexistent/retry")
        assert r.status_code != 403, (
            f"retry 被 403 了（D2 违规）—— 多半是给 /api/v1/extraction 整片前缀挂了闸。实际={r.status_code}"
        )

        r = client.get("/api/v1/extraction/tasks")
        assert r.status_code == 403, f"模块已关闭，读接口仍返回 {r.status_code}（D1 要求全拦）"
    finally:
        tf._features_cache.clear()


def test_query_returns_403_not_500_when_execution_gate_trips(monkeypatch):
    """🔴 `/query` 的执行层闸门必须表现为 **403**，不是 500。

    这里刻意让**两层读到的开关不一致**：HTTP 层的 `require_module` 看 `tf.get_features`
    （= 开），`run_pipeline` 的闸门看 `pipeline.get_features`（= 关）。
    这样才隔离出「执行层抛 HTTPException 之后，调用方有没有把它透传」——
    若只在 HTTP 层验，`except HTTPException: raise` 那行拆掉了也照样是 403，
    这条测试就白写了（路线由 `routes_query.py` 的 except 顺序决定）。

    变异验证：注释掉 routes_query.py 里的 `except HTTPException: raise` ⇒ 本用例变红（500）。
    """
    from fastapi.testclient import TestClient

    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-module-gate-tests-0123456789"

    from octoever.main import app
    from octoever.utils.tenant_store import get_tenant_store

    store = get_tenant_store()
    store.create("t_exec_gate", "执行层闸门", "")
    tf._features_cache.clear()          # 该租户没配 features ⇒ HTTP 层判「开」

    from octoever.auth.user_store import UserStore
    UserStore().create("u_exec_gate", "Dummy@12345", "t_exec_gate", role="admin")
    from octoever.auth.jwt_handler import create_token
    client = TestClient(app, headers={
        "Authorization": f"Bearer {create_token('u_exec_gate', 't_exec_gate', 'admin')}"})

    # 意图分类会走 LLM 兜底 —— 换成纯规则短路，测试不发网络请求
    async def _intent(_q):
        return "sql"

    monkeypatch.setattr("octoever.api.routes_query._classify_intent", _intent)
    # 只让**执行层**看到「已关闭」：
    # · `pipeline.run_pipeline` 是函数内 `from ..utils.tenant_features import get_features`
    #   ⇒ 打在 `tf.get_features` 上即可命中；
    # · `module_gate` 顶层把 `is_enabled` 绑进了自己的命名空间 ⇒ 单独打这个模块属性，
    #   HTTP 闸门放行。两个打桩点合起来 = 「HTTP 层开、执行层关」这个唯一能隔离出
    #   调用方异常处理的分裂状态。
    monkeypatch.setattr("octoever.utils.module_gate.is_enabled", lambda _tid, _mod: True)
    monkeypatch.setattr("octoever.utils.tenant_features.get_features",
                        lambda tid: {"nl2sql": False, "extraction": True, "crawl": True})

    r = client.post("/api/v1/query", json={"question": "上个月各分公司销售额"})
    assert r.status_code == 403, (
        f"执行层闸门被吞成了 {r.status_code}（应为 403）—— 多半是 routes_query.py 里 "
        "少了 `except HTTPException: raise`，HTTPException 被 except Exception 接走转成了 500"
    )
    assert r.json().get("detail") == "模块未开通：数据问答"
