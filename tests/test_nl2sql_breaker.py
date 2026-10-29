"""O-15 · NL2SQL 链路熔断（`api/nl2sql_breaker.py` + 管线两处接缝）。

形状照 `mcp_ext/breaker.py`：阈值 + 冷却 + 半开试探 + 指标 + 设置热读。**三处必须不同**：

1. **半开限流而不是全放** —— 查询是并发入口，冷却一到全放＝把恢复瞬间变成一次小型雪崩。
2. **按腿分键**：`llm`（模型调用）与 `execution`（数据库执行）各自计数，互不牵连。
3. **不计 SQL 质量**：只收调用异常 / 执行失败；成本防护拦截、DML 待审批**都不算**。

判据（各配必红变异，见文件末 `MUTATIONS`）：
① 连续失败达阈值 ⇒ 跳闸（`allow` 拒、`is_open` 真、快照可见）；
② 冷却后半开**只放一个**试探；试探成功即复位；
③ 试探失败**立刻**回到跳闸（⛔ 不是重新攒 N 次）；
④ 管线真的接上了：执行连续失败 ⇒ 第二次不再打数据库、给用户人话原因；
   LLM 连续失败 ⇒ 第二次不再调模型（503）；半开许可保证只放一个。
"""

from __future__ import annotations

import types

import pytest
from fastapi import HTTPException

from octoever.config import settings


# ═══════════════════════════════════════════════════════════
# 脚手架：进程内单例 ⇒ 每条用例前后清零；时钟用假的（冷却不用真等）
# ═══════════════════════════════════════════════════════════

@pytest.fixture(autouse=True)
def _reset_breaker():
    from octoever.api import nl2sql_breaker as B

    B.reset()
    yield
    B.reset()


class _Clock:
    def __init__(self, t: float = 1000.0):
        self.t = t

    def monotonic(self) -> float:
        return self.t

    def advance(self, s: float) -> None:
        self.t += s


@pytest.fixture
def clock(monkeypatch):
    """只替换熔断模块自己的 `time` —— 不动全局 `time.monotonic`（别的模块同时在用）。"""
    from octoever.api import nl2sql_breaker as B

    c = _Clock()
    monkeypatch.setattr(B, "time", types.SimpleNamespace(monotonic=c.monotonic))
    return c


def _cfg(monkeypatch, *, enabled=True, failures=3, cooldown=60.0):
    monkeypatch.setattr(settings, "nl2sql_breaker_enabled", enabled)
    monkeypatch.setattr(settings, "nl2sql_breaker_failures", failures)
    monkeypatch.setattr(settings, "nl2sql_breaker_cooldown", cooldown)


# ═══════════════════════════════════════════════════════════
# 1. 状态机
# ═══════════════════════════════════════════════════════════

def test_trips_after_threshold(monkeypatch, clock):
    """判据①：连续 3 次失败 ⇒ 第 3 次才跳闸（前两次仍放行）。"""
    from octoever.api import nl2sql_breaker as B

    _cfg(monkeypatch, failures=3)
    assert B.allow("llm", "t1") is True
    B.mark_failure("llm", "t1")
    B.mark_failure("llm", "t1")
    assert B.allow("llm", "t1") is True, "2 < 3 不该跳闸"
    B.mark_failure("llm", "t1")

    assert B.is_open("llm", "t1") is True
    assert B.allow("llm", "t1") is False
    assert B.retry_after("llm", "t1") == 60
    assert B.snapshot()["open"] == ["llm|t1"]


def test_half_open_allows_exactly_one(monkeypatch, clock):
    """判据②：冷却到了转半开，**只放一个**试探 —— 第二个仍被拒。"""
    from octoever.api import nl2sql_breaker as B

    _cfg(monkeypatch, failures=1, cooldown=30.0)
    B.mark_failure("llm", "t1")
    assert B.allow("llm", "t1") is False

    clock.advance(30.0)
    assert B.allow("llm", "t1") is True, "冷却到期应放一个试探"
    assert B.allow("llm", "t1") is False, "🔴 半开期间限流，不是全放"

    B.mark_success("llm", "t1")
    assert B.allow("llm", "t1") is True, "试探成功 ⇒ 彻底恢复"


def test_probe_failure_reopens_immediately(monkeypatch, clock):
    """判据③：半开试探失败 ⇒ **立刻**回到跳闸，⛔ 不是重新攒满 N 次。"""
    from octoever.api import nl2sql_breaker as B

    _cfg(monkeypatch, failures=3, cooldown=30.0)
    for _ in range(3):
        B.mark_failure("llm", "t1")
    clock.advance(30.0)
    assert B.allow("llm", "t1") is True

    B.mark_failure("llm", "t1")   # 试探失败
    assert B.is_open("llm", "t1") is True, "试探失败必须立刻跳闸"
    assert B.allow("llm", "t1") is False
    assert B.snapshot()["fails"] == {}, "跳闸后计数清零（不该残留 1）"


def test_success_resets_counter(monkeypatch, clock):
    """判据②后半：成功一次 ⇒ 连续计数清零（不是"累计失败次数"）。"""
    from octoever.api import nl2sql_breaker as B

    _cfg(monkeypatch, failures=2)
    B.mark_failure("llm", "t1")
    B.mark_success("llm", "t1")
    B.mark_failure("llm", "t1")
    assert B.allow("llm", "t1") is True, "成功前的失败不该继续累计"
    assert B.is_open("llm", "t1") is False


def test_legs_and_keys_are_isolated(monkeypatch, clock):
    """`llm` 挂了不该停数据库；空间 A 挂了不该停空间 B。"""
    from octoever.api import nl2sql_breaker as B

    _cfg(monkeypatch, failures=1)
    B.mark_failure("llm", "t1")
    assert B.allow("llm", "t1") is False
    assert B.allow("execution", "t1|ds") is True
    assert B.allow("llm", "t2") is True


def test_disabled_never_opens(monkeypatch, clock):
    """总开关关掉 ⇒ 连计数都不攒（线上逃生口）。"""
    from octoever.api import nl2sql_breaker as B

    _cfg(monkeypatch, enabled=False, failures=1)
    for _ in range(10):
        B.mark_failure("llm", "t1")
    assert B.allow("llm", "t1") is True
    assert B.is_open("llm", "t1") is False
    assert B.snapshot() == {"open": [], "fails": {}}


# ═══════════════════════════════════════════════════════════
# 2. 管线接缝（复用 `test_pipeline_record_flag.env` 的全套替身）
# ═══════════════════════════════════════════════════════════

from tests.test_pipeline_record_flag import TENANT, env  # noqa: E402,F401


class _Exec:
    """执行器替身：按 `outcomes` 依次给出成功/失败；记下真正发起了几次。"""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    async def execute_async(self, sql, max_rows=None, **_kw):
        self.calls += 1
        ok = self.outcomes.pop(0) if self.outcomes else True
        if ok:
            return types.SimpleNamespace(
                success=True, columns=["id"], rows=[[1]], row_count=1,
                truncated=False, error=None, cost_guard=None)
        return types.SimpleNamespace(
            success=False, columns=[], rows=[], row_count=0, truncated=False,
            error="connection refused", cost_guard=None)


class _BadEngine:
    model = "bad-model"

    def __init__(self):
        self.calls = 0

    async def generate_sql(self, **_kw):
        self.calls += 1
        raise RuntimeError("provider down")


@pytest.mark.asyncio
async def test_execution_breaker_short_circuits(env, monkeypatch):
    """判据④：执行连续失败 ⇒ 第二次**不再打数据库**，给用户人话原因。"""
    from octoever.api import nl2sql_breaker as B
    from octoever.api import pipeline as P

    _cfg(monkeypatch, failures=1)
    stub = _Exec([False])
    monkeypatch.setattr(P, "get_executor", lambda *a, **k: stub)
    rejected: list[str] = []
    monkeypatch.setattr(P, "_bm_breaker_rejected", lambda leg: rejected.append(leg))

    r1 = await env.run(record=False, question="第一次查询", execute=True)
    assert r1["execution_error"], "第一次应真的执行并报出数据库错误"
    assert "已暂停" not in r1["execution_error"]

    r2 = await env.run(record=False, question="第二次查询", execute=True)
    assert "已暂停" in (r2["execution_error"] or ""), "第二次应被短路并说明原因"
    assert stub.calls == 1, "🔴 熔断后不该再打数据库"
    assert rejected == ["execution"]
    assert r2["row_count"] == 0


@pytest.mark.asyncio
async def test_execution_success_resets(env, monkeypatch):
    """成功执行一次 ⇒ 计数清零；阈值 2 时「失败-成功-失败」不跳闸。"""
    from octoever.api import pipeline as P

    _cfg(monkeypatch, failures=2)
    stub = _Exec([False, True, False, True])
    monkeypatch.setattr(P, "get_executor", lambda *a, **k: stub)

    r1 = await env.run(record=False, question="q1", execute=True)
    assert r1["execution_error"]
    r2 = await env.run(record=False, question="q2", execute=True)
    assert not r2["execution_error"], "成功后应复位"
    r3 = await env.run(record=False, question="q3", execute=True)
    assert r3["execution_error"] and "已暂停" not in r3["execution_error"], (
        "复位后第一次失败不该跳闸（计数从 0 重新开始）")
    assert stub.calls == 3


@pytest.mark.asyncio
async def test_llm_breaker_blocks_generation(env, monkeypatch):
    """判据④（模型腿）：连续失败 ⇒ 第二次不再调模型，抛 503 + 人话原因。"""
    from octoever.api import nl2sql_breaker as B
    from octoever.api import pipeline as P

    _cfg(monkeypatch, failures=1)
    bad = _BadEngine()
    monkeypatch.setattr(P, "get_engine", lambda *a, **k: bad)
    rejected: list[str] = []
    monkeypatch.setattr(P, "_bm_breaker_rejected", lambda leg: rejected.append(leg))

    with pytest.raises(RuntimeError):
        await env.run(record=False, question="模型挂掉的时候")
    # 多候选并行：一次请求会发 `sql_gen_candidates` 路（全失败也只算**一次**熔断失败）
    calls_after_first = bad.calls
    assert calls_after_first >= 1
    assert B.is_open("llm", TENANT) is True

    with pytest.raises(HTTPException) as ei:
        await env.run(record=False, question="再问一次")
    assert ei.value.status_code == 503
    assert "熔断" in ei.value.detail
    assert bad.calls == calls_after_first, "🔴 熔断后不该再调模型"
    assert rejected == ["llm"]


# ═══════════════════════════════════════════════════════════
# 3. 注册表（配置页要能看见并解释这三个旋钮）
# ═══════════════════════════════════════════════════════════

def test_registry_entries_are_complete():
    """新字段必须有 `desc`、可写、`hot`（`_cfg()` 每次现读）。"""
    from octoever.config import Settings
    from octoever import settings_registry as R

    specs = R.build_registry(list(Settings.model_fields))
    for name in ("nl2sql_breaker_enabled", "nl2sql_breaker_failures",
                 "nl2sql_breaker_cooldown"):
        spec = specs[name]
        assert spec.desc, f"{name} 缺 desc"
        assert spec.group == "query" and spec.subgroup == "执行与防护"
        assert spec.writable and spec.apply == "hot"


# 变异清单（`scripts/mutate.py` 只跑「判据自带 MUTATIONS」的文件）。
MUTATIONS = [
    ("V1 半开全放（冷却一过所有并发请求一起砸过去）",
     "src/octoever/api/nl2sql_breaker.py",
     "                if last and (now - last) < lease:\n",
     "                if False:  # 变异：半开全放\n",
     "tests/test_nl2sql_breaker.py::test_half_open_allows_exactly_one"),

    ("V2 试探失败重新攒计数（半开=再白等 N 次）",
     "src/octoever/api/nl2sql_breaker.py",
     "            if k in _half_open:\n                # 🔴 试探失败 ⇒ 立刻回到跳闸，不重新攒计数（否则半开=再白等 N 次）。\n",
     "            if False:  # 变异：试探失败重新攒计数\n                # 🔴 试探失败 ⇒ 立刻回到跳闸，不重新攒计数（否则半开=再白等 N 次）。\n",
     "tests/test_nl2sql_breaker.py::test_probe_failure_reopens_immediately"),

    ("V3 成功不清连续计数（偶发失败会慢慢攒到阈值）",
     "src/octoever/api/nl2sql_breaker.py",
     "            _fails.pop(k, None)\n            _fail_until.pop(k, None)\n",
     "            _fails.get(k, None)\n            _fail_until.pop(k, None)\n",
     "tests/test_nl2sql_breaker.py::test_success_resets_counter"),

    ("V4 执行段不看熔断（照旧每次白等一次超时）",
     "src/octoever/api/pipeline.py",
     "    if (req.execute and gen_result.sql and not validation_errors and not is_dml\n            and not _breaker.allow(\"execution\", _exec_key)):\n",
     "    if (req.execute and gen_result.sql and not validation_errors and not is_dml\n            and False):  # 变异：不看熔断\n",
     "tests/test_nl2sql_breaker.py::test_execution_breaker_short_circuits"),

    ("V5 LLM 失败不记账（模型腿永远不跳闸）",
     "src/octoever/api/pipeline.py",
     "    except Exception:\n        _breaker.mark_failure(\"llm\", tenant_id)\n        raise\n",
     "    except Exception:\n        raise  # 变异：不记失败\n",
     "tests/test_nl2sql_breaker.py::test_llm_breaker_blocks_generation"),

    ("V6 关掉总开关仍攒计数并跳闸（逃生口失效）",
     "src/octoever/api/nl2sql_breaker.py",
     "        enabled, threshold, cooldown = _cfg()\n        if not enabled:\n            return\n",
     "        enabled, threshold, cooldown = _cfg()\n        if False:  # 变异：忽略总开关\n            return\n",
     "tests/test_nl2sql_breaker.py::test_disabled_never_opens"),

    ("V7 新字段没写 desc（配置页解释为空）",
     "src/octoever/settings_registry.py",
     "    \"nl2sql_breaker_cooldown\": \"熔断冷却秒数，到期后半开只放一个试探\",\n",
     "    \"nl2sql_breaker_cooldown\": \"\",\n",
     "tests/test_nl2sql_breaker.py::test_registry_entries_are_complete"),
]
