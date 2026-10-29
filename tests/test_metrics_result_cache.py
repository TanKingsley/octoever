"""指标结果缓存（批 1-4 延后项 ①）—— 键的构成、失效路径、如实回执。

对应 `docs/pending-worklist.md`「⏳ 仍延后一项：① 结果缓存 —— 键必须含策略指纹 + 角色 +
数据源，否则重演 `_sample_cache`『A 的行喂给 B』；还要连两条失效路径一起设计」。

🔴 这一份守的**每一件**都是"删了也不报错"的事：
拿掉 `username`/`role` ⇒ 屏幕上一切正常，只是**别人问过的结果被端给你**；
不写审计 ⇒ 少一次执行、顺带少一条"谁问过什么"；
指纹读不出来时回落旧值 ⇒ 策略损坏被静默成"查询成功"。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import octoever.api.routes_metrics as rm
from octoever.db.executor import ExecuteResult
from octoever.semantic.store import Metric
from octoever.utils import metric_result_cache as mrc
from octoever.utils.rls_policy import ApplyResult

JWT_SECRET = "test-secret-for-metric-cache-tests-0123456789"
PATH = "/api/v1/metrics/query"

#: ⚠️ 在 autouse fixture 动手**之前**抓住真身（`test_unreadable_policy_disables_cache` 要用）
_REAL_POLICY_FP = mrc.policy_fingerprint


@pytest.fixture(autouse=True)
def _real_jwt(monkeypatch):
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "jwt_secret", JWT_SECRET, raising=False)
    monkeypatch.setattr(_config.settings, "test_auth_bypass", "", raising=False)
    from octoever.utils import tenant_features as tf
    tf._features_cache.clear()
    yield
    tf._features_cache.clear()


@pytest.fixture(autouse=True)
def _stable_policy(monkeypatch):
    """把策略指纹钉成常量 —— 否则每个用例都会去读 `data/<tenant>/` 的真实策略文件。

    ⚠️ 指纹**参与键**这件事由 `test_policy_fingerprint_participates` 单独验（那里拨它）。
    """
    monkeypatch.setattr(mrc, "policy_fingerprint", lambda tenant_id: "fp-const")


# ---------------------------------------------------------------- 假件（与 test_metrics_api 同形）


def _table():
    return SimpleNamespace(
        name="sales", qualified_name="sales",
        columns=[{"name": c, "type": "text", "nullable": True, "primary_key": False,
                  "comment": ""} for c in ("region", "amount", "order_date")],
    )


def _metric(**kw):
    base = dict(id="m1", name="销售额", expr="SUM(amount)", default_table="sales")
    base.update(kw)
    return Metric(**base)


class _FakeConnector:
    def __init__(self, tables):
        self._tables = tables

    def get_all_tables_info(self, use_cache=True):
        return self._tables


class _FakeExecutor:
    def __init__(self, result):
        self.result = result
        self.calls: list[str] = []

    async def execute_async(self, sql, **_kw):
        self.calls.append(sql)
        return self.result


class _FakeSemanticStore:
    metrics: list[Metric] = []

    def __init__(self, tenant_id="default"):
        self.tenant_id = tenant_id

    def ensure_loaded(self):
        return None


@pytest.fixture
def semantic(monkeypatch):
    def _install(*metrics: Metric):
        cls = type("_Store", (_FakeSemanticStore,), {"metrics": list(metrics)})
        monkeypatch.setattr("octoever.semantic.store.SemanticStore", cls)
        return cls
    return _install


@pytest.fixture
def wiring(monkeypatch):
    def _install(rows=None, columns=("region", "metric_value"), success=True, error=None,
                 spy_counts=True):
        state = SimpleNamespace(executor=None, audits=[], counts=[])
        result = ExecuteResult(
            success=success, sql="", columns=list(columns), rows=list(rows or []),
            row_count=len(rows or []), error=error, cost_guard={},
        )
        state.executor = _FakeExecutor(result)

        def _rls(**kw):
            return ApplyResult(sql="/*rls*/ " + kw["sql"], applied=1, rule_ids=["r1"],
                               rule_details=[{"rule_id": "r1", "table": "sales",
                                              "column": "region"}])

        monkeypatch.setattr(rm, "get_connector", lambda *a, **k: _FakeConnector([_table()]))
        monkeypatch.setattr(rm, "get_executor", lambda *a, **k: state.executor)
        monkeypatch.setattr(rm, "apply_rls", _rls)
        monkeypatch.setattr(rm, "_METRIC_CALLS", None)
        monkeypatch.setattr(rm, "audit_action", lambda *a: state.audits.append(a))
        if spy_counts:
            # ⚠️ 换成 spy 后**真记账不跑了** ⇒ 要验 API Key 用量那条 (`spy_counts=False`)
            monkeypatch.setattr(rm, "_count",
                                lambda tenant, status, req: state.counts.append(status))
        state.result = result
        return state
    return _install


def _client(username="analyst1", role="analyst", tenant="default"):
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    if UserStore().get(username) is None:
        UserStore().create(username, "Test@12345", tenant, role=role)
    token = create_token(username, tenant, role)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def _key_client(scopes, username="key_user", role="analyst", tenant="default"):
    from octoever.auth.api_key_store import get_api_key_store
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    if UserStore().get(username) is None:
        UserStore().create(username, "Test@12345", tenant, role=role)
    _row, plaintext = get_api_key_store().generate(
        username=username, tenant_id=tenant, name="cache-t", scopes=scopes)
    client = TestClient(app, headers={"X-API-Key": plaintext})
    client.api_key_id = _row["id"]
    return client


# ---------------------------------------------------------------- 键的构成


class TestKeyParts:
    def test_second_identical_query_does_not_re_execute(self, semantic, wiring):
        """同一个人、同一份 SQL、策略没变 ⇒ 第二次不执行（`cached` 如实两态）。"""
        state = wiring(rows=[["east", 10]])
        semantic(_metric())
        c = _client()
        first = c.post(PATH, json={"metric": "m1"}).json()
        second = c.post(PATH, json={"metric": "m1"}).json()
        assert len(state.executor.calls) == 1
        assert (first["cached"], second["cached"]) == (False, True)
        assert second["rows"] == first["rows"]
        assert second["sql"] == first["sql"]

    def test_different_username_does_not_share(self, semantic, wiring):
        """🔴 行级权限按 `username` 解析属性 ⇒ 键里没有用户名就是「A 的行喂给 B」。"""
        state = wiring(rows=[["east", 10]])
        semantic(_metric())
        _client("cache_a").post(PATH, json={"metric": "m1"})
        _client("cache_b").post(PATH, json={"metric": "m1"})
        assert len(state.executor.calls) == 2

    def test_different_role_does_not_share(self, semantic, wiring):
        """🔴 出口脱敏看 `role_level` ⇒ 键里没有角色就是「脱敏过的行发给没权限的人」。"""
        state = wiring(rows=[["east", 10]])
        semantic(_metric())
        _client("cache_u", role="analyst").post(PATH, json={"metric": "m1"})
        _client("cache_u", role="editor").post(PATH, json={"metric": "m1"})
        assert len(state.executor.calls) == 2

    def test_different_datasource_does_not_share(self, semantic, wiring):
        state = wiring(rows=[["east", 10]])
        semantic(_metric())
        c = _client()
        c.post(PATH, json={"metric": "m1", "datasource_id": "ds_a"})
        c.post(PATH, json={"metric": "m1", "datasource_id": "ds_b"})
        assert len(state.executor.calls) == 2

    def test_different_query_does_not_share(self, semantic, wiring):
        """口径落在 SQL 文本里 ⇒ 换了过滤条件/时间范围就是另一份数。"""
        state = wiring(rows=[["east", 10]])
        semantic(_metric())
        c = _client()
        c.post(PATH, json={"metric": "m1", "filters": {"region": ["east"]}})
        c.post(PATH, json={"metric": "m1", "filters": {"region": ["west"]}})
        assert len(state.executor.calls) == 2

    def test_policy_fingerprint_participates(self, semantic, wiring, monkeypatch):
        """🔴 策略指纹变了 ⇒ 立刻不命中（⛔ 别做成"启动时算一次"）。"""
        state = wiring(rows=[["east", 10]])
        semantic(_metric())
        c = _client()
        fp = {"v": "fp-1"}
        monkeypatch.setattr(mrc, "policy_fingerprint", lambda tenant_id: fp["v"])
        c.post(PATH, json={"metric": "m1"})
        fp["v"] = "fp-2"
        c.post(PATH, json={"metric": "m1"})
        assert len(state.executor.calls) == 2


# ---------------------------------------------------------------- 如实与失效


class TestHonesty:
    def test_cache_hit_still_audits_and_counts(self, semantic, wiring):
        """少一次执行，⛔ 不少一条"谁问了什么"。"""
        state = wiring(rows=[["east", 10]])
        semantic(_metric())
        c = _client()
        c.post(PATH, json={"metric": "m1"})
        c.post(PATH, json={"metric": "m1"})
        assert len(state.audits) == 2
        assert state.counts == ["ok", "cache_hit"]
        assert "缓存命中" in state.audits[1][2]

    def test_cache_hit_counts_as_success_for_api_key_usage(self, semantic, wiring):
        """命中要记 `ok`（管理页那一列看的是失败率，⛔ 把命中也算失败）。"""
        from octoever.auth.api_key_store import get_api_key_store

        wiring(rows=[["east", 10]], spy_counts=False)
        semantic(_metric())
        c = _key_client(["metrics:read"])
        assert c.post(PATH, json={"metric": "m1"}).status_code == 200
        assert c.post(PATH, json={"metric": "m1"}).status_code == 200
        usage = get_api_key_store().usage_summary([c.api_key_id], days=1)
        assert usage[c.api_key_id]["calls"] == 2, usage
        assert usage[c.api_key_id]["failures"] == 0, usage

    def test_failure_is_not_cached(self, semantic, wiring):
        """成本防护拦下的查询 ⛔ 不许缓存 60s —— 改小查询的人会撞一堵假墙。"""
        state = wiring(rows=[], success=False, error="FULL_SCAN")
        semantic(_metric())
        c = _client()
        c.post(PATH, json={"metric": "m1"})
        c.post(PATH, json={"metric": "m1"})
        assert len(state.executor.calls) == 2

    def test_ttl_expiry_re_executes(self, semantic, wiring, monkeypatch):
        """TTL 是「最多能看到多旧的数」的唯一界 ⇒ 过期必须重取。"""
        state = wiring(rows=[["east", 10]])
        semantic(_metric())
        monkeypatch.setattr(mrc, "TTL_SECONDS", 0.0)
        c = _client()
        c.post(PATH, json={"metric": "m1"})
        c.post(PATH, json={"metric": "m1"})
        assert len(state.executor.calls) == 2

    def test_huge_result_is_not_cached(self, semantic, wiring, monkeypatch):
        monkeypatch.setattr(mrc, "MAX_ROWS_TO_CACHE", 1)
        state = wiring(rows=[["east", 10], ["west", 20]])
        semantic(_metric())
        c = _client()
        c.post(PATH, json={"metric": "m1"})
        c.post(PATH, json={"metric": "m1"})
        assert len(state.executor.calls) == 2

    def test_hit_returns_a_copy_not_the_stored_object(self, monkeypatch):
        """命中返回的是**副本** —— 调用方往里加字段 ⛔ 不许改到缓存里那份。

        ⚠️ 别写成"走端点发两次、改第一次的响应"：HTTP 一来一回已经重新序列化过，
        那种写法在 `get()` 退化成 `return value` 时**照样绿**（第 11 条陷阱）。
        """
        monkeypatch.setattr(mrc, "policy_fingerprint", lambda t: "fp")
        key = mrc.make_key(tenant_id="t", username="u", role="r", sql="S")
        mrc.put(key, {"row_count": 1, "rows": [["east", 10]]})
        first = mrc.get(key)
        first["rows"].append(["污染", 0])
        assert mrc.get(key)["rows"] == [["east", 10]]


class TestFingerprint:
    def test_unreadable_policy_disables_cache(self, monkeypatch):
        """🔴 指纹算不出来 ⇒ 每次不同的串（等价禁用）。⛔ 别回落成"只算其他几份"。"""
        import octoever.utils.column_acl as ca

        # ⚠️ 上面那个 autouse fixture 已经把 `policy_fingerprint` 换成常量了
        # ⇒ 这里**先换回真身**，否则验的是替身（假绿）。
        monkeypatch.setattr(mrc, "policy_fingerprint", _REAL_POLICY_FP)

        def boom(tenant_id):
            raise RuntimeError("策略读不出来")

        monkeypatch.setattr(ca, "get_acl_store", boom)
        assert mrc.policy_fingerprint("default") != mrc.policy_fingerprint("default")

    def test_clear_only_touches_one_tenant(self, monkeypatch):
        monkeypatch.setattr(mrc, "policy_fingerprint", lambda t: "fp")
        k1 = mrc.make_key(tenant_id="t1", username="u", role="r", sql="S")
        k2 = mrc.make_key(tenant_id="t2", username="u", role="r", sql="S")
        mrc.put(k1, {"row_count": 1})
        mrc.put(k2, {"row_count": 1})
        mrc.clear("t1")
        assert mrc.get(k1) is None
        assert mrc.get(k2) == {"row_count": 1}


# ═══════════════════════════════════════════════════════════
# 变异（`scripts/mutate.py` 用 AST 抠，⛔ 不能 f-string/拼接）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("C1 键里去掉用户名（A 的行喂给 B）",
     "src/octoever/utils/metric_result_cache.py",
     "        username or \"\",\n",
     "        \"\",\n",
     "tests/test_metrics_result_cache.py::TestKeyParts::test_different_username_does_not_share"),

    ("C2 键里去掉角色（脱敏过的行发给别人）",
     "src/octoever/utils/metric_result_cache.py",
     "        role or \"\",\n",
     "        \"\",\n",
     "tests/test_metrics_result_cache.py::TestKeyParts::test_different_role_does_not_share"),

    ("C3 键里去掉数据源",
     "src/octoever/utils/metric_result_cache.py",
     "        datasource_id or \"\",\n",
     "        \"\",\n",
     "tests/test_metrics_result_cache.py::TestKeyParts::test_different_datasource_does_not_share"),

    ("C4 键里去掉 SQL（换了过滤条件复用旧数）",
     "src/octoever/utils/metric_result_cache.py",
     "        sql or \"\",\n",
     "        \"\",\n",
     "tests/test_metrics_result_cache.py::TestKeyParts::test_different_query_does_not_share"),

    ("C5 键里去掉策略指纹（策略改了还吐旧数）",
     "src/octoever/utils/metric_result_cache.py",
     "        policy_fingerprint(tenant_id),\n",
     "        \"fp-const\",\n",
     "tests/test_metrics_result_cache.py::TestKeyParts::test_policy_fingerprint_participates"),

    ("C6 命中不写审计（谁问过什么少一条）",
     "src/octoever/api/routes_metrics.py",
     "        audit_action(request, \"指标查询\", detail)\n        _count(tenant_id, \"cache_hit\", request)\n",
     "        pass\n",
     "tests/test_metrics_result_cache.py::TestHonesty::test_cache_hit_still_audits_and_counts"),

    ("C7 命中按失败记账（管理页失败率被抬高）",
     "src/octoever/api/routes_metrics.py",
     "_OK_STATUSES = (\"ok\", \"list\", \"cache_hit\")",
     "_OK_STATUSES = (\"ok\", \"list\")",
     "tests/test_metrics_result_cache.py::TestHonesty::test_cache_hit_counts_as_success_for_api_key_usage"),

    ("C8 TTL 不再生效（缓存永不过期）",
     "src/octoever/utils/metric_result_cache.py",
     "        if expires <= now:\n",
     "        if False:\n",
     "tests/test_metrics_result_cache.py::TestHonesty::test_ttl_expiry_re_executes"),

    ("C9 大结果也进缓存",
     "src/octoever/utils/metric_result_cache.py",
     "        if int(value.get(\"row_count\") or 0) > MAX_ROWS_TO_CACHE:\n",
     "        if False:\n",
     "tests/test_metrics_result_cache.py::TestHonesty::test_huge_result_is_not_cached"),

    ("C10 命中返回缓存里那份本体（调用方改一下，下一人就拿到脏行）",
     "src/octoever/utils/metric_result_cache.py",
     "        return copy.deepcopy(value)\n",
     "        return value\n",
     "tests/test_metrics_result_cache.py::TestHonesty::test_hit_returns_a_copy_not_the_stored_object"),

    ("C11 指纹算不出来时回落常量（策略损坏被静默成可用）",
     "src/octoever/utils/metric_result_cache.py",
     "        return f\"unavailable:{time.time_ns()}\"\n",
     "        return \"unavailable\"\n",
     "tests/test_metrics_result_cache.py::TestFingerprint::test_unreadable_policy_disables_cache"),

    ("C12 `clear(tenant)` 清成全部（别的租户的缓存被无辜清掉）",
     "src/octoever/utils/metric_result_cache.py",
     "        for k in [k for k in _cache if len(k) > 1 and k[1] == tenant_id]:\n",
     "        for k in list(_cache):\n",
     "tests/test_metrics_result_cache.py::TestFingerprint::test_clear_only_touches_one_tenant"),
]
