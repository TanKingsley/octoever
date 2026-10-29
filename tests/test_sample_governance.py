"""采样数据治理（批 1-5）—— `utils/sample_rows.fetch_sample` + `/schema/preview`。

设计稿：`docs/archive/preview-sample-governance-design.md`

三条判据（其余用例都是它们的推论）：

1. 🔴 **执行的是 RLS 注入后的 SQL**（只看响应字段会放过「回显注入结果、执行原句」）。
2. 🔴 **脱敏在返回前、按真实角色档位**；脱敏失败 ⇒ **不给行**（⛔ 不 fail-soft）。
3. 🔴 **跨用户不共享结果**：没有共享缓存 ⇒ 两次调用一定打两次执行器。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import octoever.api.routes_query as rq
import octoever.utils.data_masking as dm
import octoever.utils.sample_rows as sr
from octoever.db.executor import ExecuteResult
from octoever.utils.rls_policy import ApplyResult

JWT_SECRET = "test-secret-for-sample-governance-0123456789"
PATH = "/api/v1/schema/preview/cases"


# ---------------------------------------------------------------- 夹具


class _Preparer:
    def quote(self, ident):
        return f'"{ident}"'


class _FakeConnector:
    def __init__(self):
        self.engine = SimpleNamespace(dialect=SimpleNamespace(identifier_preparer=_Preparer()))
        self.tables = [SimpleNamespace(
            name="cases", qualified_name="cases",
            columns=[{"name": "id", "type": "int", "nullable": False,
                      "primary_key": True, "comment": ""},
                     {"name": "phone", "type": "text", "nullable": True,
                      "primary_key": False, "comment": ""}],
            foreign_keys=[],
        )]

    def get_all_tables_info(self, use_cache=True):
        return self.tables

    def get_multi_db_tables_info(self, db_names):
        return self.tables


class _FakeExecutor:
    def __init__(self, rows=None, success=True, error=None):
        self.result = ExecuteResult(
            success=success, sql="", columns=["id", "phone"],
            rows=list(rows or []), row_count=len(rows or []), error=error)
        self.calls: list[str] = []
        # 成本闸判形状的那份（🔴 注入之前的原文）
        self.guards: list[str | None] = []

    async def execute_async(self, sql, *, guard_sql=None):
        self.calls.append(sql)
        self.guards.append(guard_sql)
        return self.result


class _FakeMasker:
    def __init__(self, boom=False):
        self.boom = boom
        self.roles: list[int] = []

    def apply_with_report(self, columns, rows, *, role_level=None):
        self.roles.append(role_level)
        if self.boom:
            raise RuntimeError("脱敏配置损坏")
        return [[r[0], "138****0000"] for r in rows], SimpleNamespace()

    def get_config(self):
        return {}


@pytest.fixture
def wiring(monkeypatch):
    """替掉连接器 / 执行器 / RLS / 脱敏。返回可改写的状态。"""
    state = SimpleNamespace(executor=_FakeExecutor(rows=[(1, "13800000000")]),
                            masker=_FakeMasker(), rls_calls=[])
    state.connector = _FakeConnector()

    def _rls(**kw):
        state.rls_calls.append(kw)
        return ApplyResult(sql="/*rls*/ " + kw["sql"], applied=1)

    monkeypatch.setattr(sr, "get_connector", lambda *a, **k: state.connector)
    monkeypatch.setattr(sr, "get_executor", lambda *a, **k: state.executor)
    monkeypatch.setattr(sr, "apply_rls", _rls)
    monkeypatch.setattr(dm, "get_masker", lambda *a, **k: state.masker)
    return state


async def _fetch(**kw):
    base = dict(tenant_id="default", username="u1", role="analyst",
                table="cases", datasource_id="", db_name="", db_names=None, limit=5)
    base.update(kw)
    return await sr.fetch_sample(**base)


# ---------------------------------------------------------------- fetch_sample


class TestFetchSample:
    async def test_executes_the_rls_rewritten_sql(self, wiring):
        """🔴 执行器收到的必须是注入后的那句。

        变异：`exec_sql = _rls.sql if _rls.applied else sql` → `exec_sql = sql` ⇒ 本条红。
        """
        out = await _fetch()
        assert out.ok and out.rls_applied == 1
        assert wiring.executor.calls[0].startswith("/*rls*/ "), wiring.executor.calls
        assert wiring.executor.calls[0].endswith('SELECT * FROM "cases" LIMIT 5')
        # 🔴 成本闸判形状**只看注入前的原文**（注入版恒有 WHERE ⇒ 防护静默失效）
        assert wiring.executor.guards == ['SELECT * FROM "cases" LIMIT 5'], \
            wiring.executor.guards

    async def test_sql_shape_is_select_star_with_limit(self, wiring):
        """SQL 由本模块拼：`SELECT * FROM <quoted> LIMIT n` —— 调用方永远给不出 SQL。"""
        wiring.executor = _FakeExecutor(rows=[])
        await _fetch(limit=3)
        assert wiring.executor.calls[-1].endswith('SELECT * FROM "cases" LIMIT 3')

    async def test_blocked_does_not_execute(self, wiring, monkeypatch):
        """策略拒绝 ⇒ `blocked` 非空且**执行器一次都没被调用**。

        变异：删掉 `if _rls.blocked: return` ⇒ 本条红。
        """
        monkeypatch.setattr(sr, "apply_rls", lambda **kw: ApplyResult(
            sql=kw["sql"], applied=0, blocked="无匹配策略，拒绝"))
        out = await _fetch()
        assert out.blocked and not out.rows
        assert wiring.executor.calls == []

    async def test_execution_failure_is_reported_not_raised(self, wiring):
        """采样失败不冒异常（预览失败不该让整屏白掉），但必须如实回 `error`。"""
        wiring.executor = _FakeExecutor(success=False, error="表不存在")
        out = await _fetch()
        assert out.error and "表不存在" in out.error
        assert out.rows == []

    async def test_masking_uses_real_role_level(self, wiring):
        """脱敏按角色档位跑，且返回的是脱敏后的值。

        变异：`role_level=get_role_level(role)` → `role_level=100` ⇒ 本条红。
        """
        from octoever.utils.permissions import get_role_level
        out = await _fetch(role="viewer")
        assert out.rows == [[1, "138****0000"]]
        assert wiring.masker.roles == [get_role_level("viewer")]
        assert get_role_level("viewer") != 100

    async def test_masking_failure_hides_rows(self, wiring):
        """🔴 脱敏失败 ⇒ 不给行（与 `routes_metrics` 的 fail-soft 刻意不同）。

        变异：把 `except` 分支改成 `return SampleResult(rows=rows, ...)` ⇒ 本条红。
        """
        wiring.masker = _FakeMasker(boom=True)
        out = await _fetch()
        assert out.rows == []
        assert "脱敏" in out.error

    async def test_illegal_table_name_rejected_before_execution(self, wiring):
        """第二道表名闸（连接器那道已不在路径上）。

        变异：删掉 `_quote_ref` 里的字符黑名单 ⇒ 本条红。
        """
        out = await _fetch(table="cases; DROP TABLE users")
        assert out.error and wiring.executor.calls == []

    async def test_no_shared_cache_across_calls(self, wiring):
        """🔴 没有缓存 ⇒ 两次调用打两次执行器（跨用户不复用任何结果）。

        变异：给 `fetch_sample` 加一个按表名做键的缓存 ⇒ 本条红。
        """
        await _fetch(username="u1", role="analyst")
        await _fetch(username="u2", role="viewer")
        assert len(wiring.executor.calls) == 2

    async def test_rls_receives_identity_and_scope(self, wiring):
        """策略层拿到的是**调用方的身份与库范围**，不是默认值。"""
        await _fetch(username="alice", role="analyst", datasource_id="ds1", db_name="db1")
        kw = wiring.rls_calls[0]
        assert kw["username"] == "alice" and kw["role"] == "analyst"
        assert kw["datasource_id"] == "ds1" and kw["db_name"] == "db1"


# ---------------------------------------------------------------- 端点


@pytest.fixture
def _real_jwt(monkeypatch):
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "jwt_secret", JWT_SECRET, raising=False)
    monkeypatch.setattr(_config.settings, "test_auth_bypass", "", raising=False)
    from octoever.utils import tenant_features as tf
    tf._features_cache.clear()
    yield
    tf._features_cache.clear()


def _client(role="analyst"):
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    username = f"sample_{role}"
    if UserStore().get(username) is None:
        UserStore().create(username, "Test@12345", "default", role=role)
    return TestClient(app, headers={
        "Authorization": f"Bearer {create_token(username, 'default', role)}"})


class TestPreviewEndpoint:
    @pytest.fixture(autouse=True)
    def _wire(self, monkeypatch, _real_jwt):
        import octoever.api.deps as deps
        monkeypatch.setattr(deps, "get_connector", lambda *a, **k: _FakeConnector())
        monkeypatch.setattr(rq, "get_connector", lambda *a, **k: _FakeConnector())

    def test_returns_governed_sample_rows(self, monkeypatch):
        """端点回的是 `fetch_sample` 的结果，并如实带上 `sample_error` / `rls_applied`。"""
        async def _fake(**kw):
            assert kw["role"] == "analyst" and kw["table"] == "cases"
            return sr.SampleResult(rows=[[1, "138****0000"]], rls_applied=1)

        monkeypatch.setattr(rq, "fetch_sample", _fake)
        r = _client().get(PATH)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["sample_rows"] == [[1, "138****0000"]]
        assert body["sample_count"] == 1
        assert body["rls_applied"] == 1
        assert body["sample_error"] is None

    def test_blocked_maps_to_403(self, monkeypatch):
        """策略拒绝 ⇒ 403（⛔ 不是 200 + 空样例：那会让前端画成「这张表没数据」）。

        变异：把 `if sample.blocked: raise HTTPException(403)` 删掉 ⇒ 本条红。
        """
        async def _fake(**kw):
            return sr.SampleResult(blocked="命中策略拒绝")

        monkeypatch.setattr(rq, "fetch_sample", _fake)
        r = _client().get(PATH)
        assert r.status_code == 403, r.text
        assert "策略" in r.json()["detail"]

    def test_sample_failure_is_not_drawn_as_empty_table(self, monkeypatch):
        """采样失败 ⇒ 200 + `sample_rows=[]` **且** `sample_error` 非空（两者必须分开）。"""
        async def _fake(**kw):
            return sr.SampleResult(error="采样执行失败：timeout")

        monkeypatch.setattr(rq, "fetch_sample", _fake)
        body = _client().get(PATH).json()
        assert body["sample_rows"] == [] and body["sample_error"]


# ---------------------------------------------------------------- 提示词样例（设计稿 §6）


class TestPromptSamplesRestriction:
    """`rls_restricts_samples`：有 RLS 的空间**不把样例行拼进提示词**。

    🔴 判据只有一条：「这个数据源有没有生效策略」。⛔ 不看规则拦住了什么 ——
    这里不做授权判断，只决定「要不要采样」。
    """

    @pytest.fixture(autouse=True)
    def _root(self, tmp_path, monkeypatch):
        # `project_root` 是只读 property ⇒ 换掉 **模块属性** 而不是它上面的字段
        # （`RlsPolicyStore.__init__` 里是 `from ..config import settings`，每次调用重读）。
        import octoever.config as _config
        monkeypatch.setattr(_config, "settings", SimpleNamespace(project_root=tmp_path))
        sr._WARNED_RLS_SAMPLES.clear()
        self.root = tmp_path
        yield
        sr._WARNED_RLS_SAMPLES.clear()

    def _write(self, tenant="t1", **over):
        import json
        d = self.root / "data" / tenant
        d.mkdir(parents=True, exist_ok=True)
        base = {
            "version": 1, "enabled": True, "admin_bypass_roles": ["super_admin"],
            "user_attrs": {}, "rules": [{
                "id": "r1", "enabled": True, "datasource": "ds1", "db": "",
                "table": "cases", "column": "region", "op": "in",
                "source": "user_attr", "key": "region", "on_missing": "deny",
            }],
        }
        base.update(over)
        (d / "rls_policies.json").write_text(json.dumps(base), encoding="utf-8")

    def test_no_file_means_samples_allowed(self):
        assert sr.rls_restricts_samples("t1", "ds1") is False

    def test_rule_covers_its_datasource(self):
        self._write()
        assert sr.rls_restricts_samples("t1", "ds1") is True

    def test_rule_does_not_cover_other_datasource(self):
        """只在 ds1 上有策略 ⇒ ds2 的提示词照常带样例（别一刀切到全空间）。"""
        self._write()
        assert sr.rls_restricts_samples("t1", "ds2") is False

    def test_wildcard_datasource_covers_everything(self):
        self._write(rules=[{
            "id": "r1", "enabled": True, "datasource": "*", "db": "",
            "table": "cases", "column": "region", "op": "in",
            "source": "user_attr", "key": "region", "on_missing": "deny"}])
        assert sr.rls_restricts_samples("t1", "ds9") is True

    def test_disabled_rule_does_not_restrict(self):
        self._write(rules=[{
            "id": "r1", "enabled": False, "datasource": "ds1", "db": "",
            "table": "cases", "column": "region", "op": "in",
            "source": "user_attr", "key": "region", "on_missing": "deny"}])
        assert sr.rls_restricts_samples("t1", "ds1") is False

    def test_broken_policy_is_treated_as_restricted(self):
        """🔴 读不出来 = 按有策略处理（fail-closed）：宁可少两行样例。"""
        d = self.root / "data" / "t1"
        d.mkdir(parents=True)
        (d / "rls_policies.json").write_text("{ 这不是 JSON", encoding="utf-8")
        assert sr.rls_restricts_samples("t1", "ds1") is True


# ═══════════════════════════════════════════════════════════
# 变异（`scripts/mutate.py` 用 AST 抠，⛔ 不能 f-string/拼接）
# ⚠️ 七条各有 red node。**第八条判据（跨用户不共享结果）没有单行变异**：
#    `fetch_sample` 结构上没有任何缓存层，要制造「共享」必须新写一层缓存 ——
#    那一步本身就会让 `test_no_shared_cache_across_calls` 先红。
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("S1 回显注入结果但执行原句",
     "src/octoever/utils/sample_rows.py",
     "    exec_sql = _rls.sql if _rls.applied else sql\n",
     "    exec_sql = sql\n",
     "tests/test_sample_governance.py::TestFetchSample::test_executes_the_rls_rewritten_sql"),

    ("S2 策略拒绝后继续执行",
     "src/octoever/utils/sample_rows.py",
     "    if _rls.blocked:\n        return SampleResult(blocked=_rls.blocked)\n",
     "    if False:\n        return SampleResult(blocked=_rls.blocked)\n",
     "tests/test_sample_governance.py::TestFetchSample::test_blocked_does_not_execute"),

    ("S3 脱敏不看真实角色档位",
     "src/octoever/utils/sample_rows.py",
     "            columns, rows, role_level=get_role_level(role))\n",
     "            columns, rows, role_level=100)\n",
     "tests/test_sample_governance.py::TestFetchSample::test_masking_uses_real_role_level"),

    ("S4 脱敏失败改成 fail-soft（把未脱敏行返回出去）",
     "src/octoever/utils/sample_rows.py",
     ('        return SampleResult(columns=columns, rls_applied=_rls.applied,\n'
      '                            error="出口脱敏失败，已隐藏样例数据")\n'),
     "        return SampleResult(rows=rows, columns=columns, rls_applied=_rls.applied)\n",
     "tests/test_sample_governance.py::TestFetchSample::test_masking_failure_hides_rows"),

    ("S5 去掉表名危险字符黑名单",
     "src/octoever/utils/sample_rows.py",
     "        if bad in name:\n            raise ValueError(f\"非法表名: {name!r}\")\n",
     "        if False:\n            raise ValueError(f\"非法表名: {name!r}\")\n",
     "tests/test_sample_governance.py::TestFetchSample::test_illegal_table_name_rejected_before_execution"),

    ("S6 表名不按方言 quote（直接拼原名）",
     "src/octoever/utils/sample_rows.py",
     "    return preparer.quote(name)\n",
     "    return name\n",
     "tests/test_sample_governance.py::TestFetchSample::test_sql_shape_is_select_star_with_limit"),

    ("S7 端点把策略拒绝画成 200 + 空样例",
     "src/octoever/api/routes_query.py",
     "    if sample.blocked:\n        raise HTTPException(status_code=403, detail=sample.blocked)\n",
     "    if False:\n        raise HTTPException(status_code=403, detail=sample.blocked)\n",
     "tests/test_sample_governance.py::TestPreviewEndpoint::test_blocked_maps_to_403"),

    ("S8 有 RLS 策略时仍把样例行拼进提示词",
     "src/octoever/schema/retriever.py",
     ("        allow_samples = settings.schema_sample_rows > 0\n"
      "        if allow_samples and rls_restricts_samples(self._tenant_id, self._datasource_id):\n"
      "            allow_samples = False\n"),
     "        allow_samples = settings.schema_sample_rows > 0\n",
     "tests/test_schema_retriever.py::TestSchemaRetriever::test_retrieve_prompt_drops_samples_when_rls_active"),

    ("S9 规则的数据源维度被忽略（一刀切到全空间）",
     "src/octoever/utils/sample_rows.py",
     ('                (not (getattr(r, "datasource", "") or "").strip()\n'
      '                 or (getattr(r, "datasource", "") or "").strip() == "*"\n'
      '                 or (datasource_id and (getattr(r, "datasource", "") or "").strip() == datasource_id))\n'),
     "                True\n",
     "tests/test_sample_governance.py::TestPromptSamplesRestriction::test_rule_does_not_cover_other_datasource"),

    ("S10 采样不传判形状的原文（有 RLS 的数据源上防护永不生效）",
     "src/octoever/utils/sample_rows.py",
     "        result = await executor.execute_async(exec_sql, guard_sql=sql)",
     "        result = await executor.execute_async(exec_sql)",
     "tests/test_sample_governance.py::TestFetchSample::test_executes_the_rls_rewritten_sql"),
]
