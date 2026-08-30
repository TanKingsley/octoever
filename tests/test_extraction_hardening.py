"""抽取引擎 ④-4 定向冒烟：DB 级任务乐观锁 + _build_model_llm 不再改写全局配置。

- 乐观锁：同一 pending 任务并发认领只有一个成功（多 worker 防双执行/双倍成本）
- _build_model_llm：自定义 base_url 模型显式传参，不再临时改 settings.openai_*
  （并发下多模型互改全局造成互相污染的根因）
"""

from __future__ import annotations

import asyncio
import types

from octoever.extraction.engine import ExtractionEngine, _RUNNING_TASKS
from octoever.extraction.store import ModelConfig, ExtractionTask, get_extraction_store


class _FakeSched:
    """最小 ScheduleEngine 替身：enqueue 恒返回 running，槽位记录可查。"""

    def __init__(self):
        self._executor = None
        self._queue = types.SimpleNamespace(qsize=lambda: 0)
        self._running: dict = {}

    def set_executor(self, fn):
        self._executor = fn

    async def enqueue(self, task_id, *args, **kwargs):
        self._running[task_id] = types.SimpleNamespace(degraded=False)
        return "running"

    def task_done(self, task_id):
        self._running.pop(task_id, None)


def _patch_schedule(monkeypatch, fake: _FakeSched):
    async def _fake_get_schedule_engine(_tenant_id, _fake=fake):
        return _fake

    monkeypatch.setattr("octoever.schedule.engine.get_schedule_engine", _fake_get_schedule_engine)
    monkeypatch.setattr("octoever.extraction.engine._trigger_review", _noop_async)
    monkeypatch.setattr("octoever.alerts.trigger.check_and_trigger", _noop_async)


async def _noop_async(*args, **kwargs):
    return None


# ═══ DB 级乐观锁 ═══

def test_claim_task_single_winner(monkeypatch):
    """同一 pending 任务第一次认领成功、第二次失败（跨进程防双执行）。"""
    tenant = "t_lock"
    store = get_extraction_store(tenant)
    task = store.create_task(ExtractionTask(
        id="task-lock", name="锁测试",
        source={"type": "db_field", "table_name": "users", "field_name": "name"},
        exec_settings={"concurrency": 1}, created_by="alice",
    ))

    assert store.claim_task(task.id) is True, "pending 任务首次认领应成功"
    assert store.claim_task(task.id) is False, "已被置 running，二次认领必须失败"
    assert store.get_task(task.id).status == "running", "认领后状态应为 running（内存缓存同步）"


def test_claim_task_terminal_status_not_claimable(monkeypatch):
    """终结态任务不可认领；paused/failed/partial 可认领（对应恢复语义）。"""
    tenant = "t_lock2"
    store = get_extraction_store(tenant)

    for status in ("completed", "cancelled"):
        task = store.create_task(ExtractionTask(
            id=f"task-{status}", name=status,
            source={"type": "db_field", "table_name": "users", "field_name": "name"},
            status=status, exec_settings={}, created_by="alice",
        ))
        assert store.claim_task(task.id) is False, f"{status} 终结态不可认领"

    for status in ("pending", "paused", "failed", "partial"):
        task = store.create_task(ExtractionTask(
            id=f"task-{status}", name=status,
            source={"type": "db_field", "table_name": "users", "field_name": "name"},
            status=status, exec_settings={}, created_by="alice",
        ))
        assert store.claim_task(task.id) is True, f"{status} 可执行态应可认领"


def test_claim_task_cross_tenant_isolated(monkeypatch):
    """认领严格限定租户：B 的任务 A 不可认领（跨租户不可越权抢占）。"""
    store_a = get_extraction_store("t_a")
    store_b = get_extraction_store("t_b")
    task_b = store_b.create_task(ExtractionTask(
        id="task-b-own", name="B 的任务",
        source={"type": "db_field", "table_name": "users", "field_name": "name"},
        exec_settings={}, created_by="alice",
    ))
    assert store_a.claim_task(task_b.id) is False, "A 认领 B 的任务必须失败（WHERE tenant_id）"
    assert store_b.claim_task(task_b.id) is True, "B 认领自己的任务应成功"
    assert store_a.claim_task(task_b.id) is False, "B 认领置 running 后 A 仍不可认领"


def test_run_task_db_claim_releases_when_lost(monkeypatch):
    """DB 认领失败（另一 worker 已跑）→ 引擎释放进程内登记并让出，不执行。"""
    _RUNNING_TASKS.clear()
    tenant = "t_lost"
    fake = _FakeSched()
    _patch_schedule(monkeypatch, fake)

    store = get_extraction_store(tenant)
    task = store.create_task(ExtractionTask(
        id="task-lost", name="认领失败让出",
        source={"type": "db_field", "table_name": "users", "field_name": "name"},
        exec_settings={"concurrency": 1, "save_to_db": False}, created_by="alice",
    ))

    engine = ExtractionEngine(tenant)
    ran = []

    # 认领桩：进程内认领成功后，DB 认领失败 → 模拟另一 worker 已持有
    def _losing_claim(task_id):
        assert task_id == task.id
        return False

    engine._claim_db = _losing_claim

    async def _execute_never(*args, **kwargs):
        ran.append(1)

    engine._execute = _execute_never

    asyncio.get_event_loop_policy().get_event_loop().run_until_complete(engine.run_task(task.id))

    assert ran == [], "DB 认领失败必须让出，不得执行"
    assert task.id not in _RUNNING_TASKS.get(tenant, {}), "让出时必须释放进程内登记"
    assert not fake._running, "让出时调度槽必须归还"


# ═══ _build_model_llm 全局配置不再被改写 ═══

def test_build_model_llm_does_not_mutate_global_settings():
    """自定义 base_url 模型构建 LLM 后，settings.openai_* 必须原样。"""
    from octoever.config import settings
    from octoever.extraction.engine_extract import _build_model_llm

    orig_base = settings.openai_base_url
    orig_key = settings.openai_api_key

    model = ModelConfig(
        mode="public",
        base_url="https://custom.example/v1",
        api_key="sk-custom-key",
        model_name="custom-model",
    )
    llm = _build_model_llm(model)

    assert settings.openai_base_url == orig_base, "base_url 不得残留全局污染"
    assert settings.openai_api_key == orig_key, "api_key 不得残留全局污染"

    # 返回的 LLM 绑定模型自己的 base_url（CostTrackingLLM 内部是 ChatOpenAI）
    assert llm is not None
    inner = getattr(llm, "_llm", llm)
    assert getattr(inner, "openai_api_base", None) == "https://custom.example/v1"
    # openai_api_key 是 Pydantic SecretStr，比须取明文值
    assert _key(inner) == "sk-custom-key", "应绑定模型自己的 api_key"
    # api_key 缺省时回退全局 key
    model2 = ModelConfig(mode="public", base_url="https://custom2.example/v1", model_name="m2")
    llm2 = _build_model_llm(model2)
    inner2 = getattr(llm2, "_llm", llm2)
    assert _key(inner2) == _key(_make_default_llm())


def _key(llm) -> str:
    """取 ChatOpenAI 实例的明文 api_key（兼容 SecretStr）。"""
    v = getattr(llm, "openai_api_key", None)
    return v.get_secret_value() if hasattr(v, "get_secret_value") else (v or "")


def _make_default_llm():
    """按 _build_model_llm 默认分支等价方式构建一个实例，取全局 key。"""
    from octoever.llm.langchain_agent import _build_llm

    return _build_llm(model=None, temperature=0.1)
