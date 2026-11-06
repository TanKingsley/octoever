"""指标服务 API（批 1-4）—— `POST /api/v1/metrics/query` + API Key 作用域。

对应 `docs/archive/platform-capability-batch1-design.md` §4。四条红线（判据就在这四行）：

1. 🔴 **不新开执行路径**：生成的 SQL 必须过 RLS 注入、由执行器（内含只读校验 +
   成本防护）执行、结果再过出口脱敏（含分级联动）。⇒ `TestEndpoint` 逐个钉住。
2. 🔴 **字段名白名单**：维度 / 过滤列 / 表达式标识符必须落在 schema 上。
3. 🔴 **可见性服务端判，且不可见与不存在回同一个 404**。
4. 🔴 **scope 空 = 不限制**（历史 key 全是 NULL）；非空 = 只能进映射过的路径，
   未映射 = 拒（fail-closed）。

⚠️ 每条用例都标了它的变异；**没红的用例是空用例**（见 `false-green-test-traps`）。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import octoever.api.routes_metrics as rm
import octoever.utils.data_levels as dl
import octoever.utils.data_masking as dm
from octoever.db.executor import ExecuteResult
from octoever.semantic.store import Metric
from octoever.utils.api_scopes import normalize_scopes, scope_for_path
from octoever.utils.data_levels import DataLevelStore, LevelPolicyStore
from octoever.utils.rls_policy import ApplyResult

JWT_SECRET = "test-secret-for-metrics-api-tests-0123456789"
PATH = "/api/v1/metrics/query"


# ---------------------------------------------------------------- 夹具


@pytest.fixture(autouse=True)
def _real_jwt(monkeypatch):
    """🔴 关掉测试旁路、用真密钥 —— 否则 API Key 分支会被上面的旁路吃掉（空用例）。"""
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "jwt_secret", JWT_SECRET, raising=False)
    monkeypatch.setattr(_config.settings, "test_auth_bypass", "", raising=False)
    from octoever.utils import tenant_features as tf
    tf._features_cache.clear()
    yield

    tf._features_cache.clear()


@pytest.fixture
def data_root(tmp_path, monkeypatch):
    """分级 / 脱敏的文件根，全在临时目录 —— 绝不读写仓库里的 `data/`。"""
    monkeypatch.setattr(dl, "settings", SimpleNamespace(project_root=tmp_path))
    monkeypatch.setattr(dm, "settings", SimpleNamespace(project_root=tmp_path))
    monkeypatch.setattr(dl, "_level_stores", {})
    monkeypatch.setattr(dl, "_policy_stores", {})
    monkeypatch.setattr(dm, "_maskers", {})
    return tmp_path


def _table(name="sales", qualified=None, columns=("region", "amount", "order_date", "phone", "salary")):
    return SimpleNamespace(
        name=name, qualified_name=qualified or name,
        columns=[{"name": c, "type": "text", "nullable": True,
                  "primary_key": False, "comment": ""} for c in columns],
    )


def _metric(**kw):
    base = dict(id="m1", name="销售额", expr="SUM(amount)", default_table="sales")
    base.update(kw)
    return Metric(**base)


def _req(**kw):
    base = dict(metric="m1")
    base.update(kw)
    return rm.MetricQueryRequest(**base)


class _FakeConnector:
    def __init__(self, tables):
        self._tables = tables

    def get_all_tables_info(self, use_cache=True):
        return self._tables

    # 真连接器有这个方法（`db/connector.py:218`）：SQL 型指标的解析/校验要按方言走。
    def _get_dialect_name(self):
        return "mysql"


class _FakeExecutor:
    def __init__(self, result):
        self.result = result
        self.calls: list[str] = []
        # 成本闸判形状的那份（🔴 行级权限注入**之前**的原文，见 `_cost_guard`）
        self.guards: list[str | None] = []

    async def execute_async(self, sql, *, guard_sql=None):
        self.calls.append(sql)
        self.guards.append(guard_sql)
        return self.result


class _FakeSemanticStore:
    """替掉真 store 的文件加载；`metrics` 是全部可见性判定的输入。"""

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
    """把连接器 / 执行器 / RLS 注入点换成可观察的假件。返回一个命名空间。"""
    def _install(rows=None, columns=("region", "metric_value"), success=True, error=None,
                 cost_guard=None):
        state = SimpleNamespace(executor=None, rls_calls=[], tables=[_table()])
        result = ExecuteResult(
            success=success, sql="", columns=list(columns),
            rows=list(rows or []), row_count=len(rows or []),
            error=error, cost_guard=cost_guard or {},
        )
        state.executor = _FakeExecutor(result)

        def _rls(**kw):
            state.rls_calls.append(kw)
            return ApplyResult(sql="/*rls*/ " + kw["sql"], applied=1,
                               rule_ids=["r1"],
                               rule_details=[{"rule_id": "r1", "table": "sales",
                                              "column": "region"}])

        monkeypatch.setattr(rm, "get_connector", lambda *a, **k: _FakeConnector(state.tables))
        monkeypatch.setattr(rm, "get_executor", lambda *a, **k: state.executor)
        monkeypatch.setattr(rm, "apply_rls", _rls)
        monkeypatch.setattr(rm, "_METRIC_CALLS", None)
        state.result = result
        return state
    return _install


def _client(username="analyst1", role="analyst", tenant="default"):
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    # get-or-create（仓库里 `test_api_key_middleware._make_user` 同款写法）：
    # `create` 撞 UNIQUE 就整条用例变成「装置错」而不是「被测物错」。
    if UserStore().get(username) is None:
        UserStore().create(username, "Test@12345", tenant, role=role)
    token = create_token(username, tenant, role)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def _key_client(scopes, username="analyst1", role="analyst", tenant="default"):
    """签一把 API key 并以 `X-API-Key` 头调用（顺带钉住这个头真的认）。"""
    from octoever.auth.api_key_store import get_api_key_store
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    UserStore().create(username, "Test@12345", tenant, role=role)
    _row, plaintext = get_api_key_store().generate(
        username=username, tenant_id=tenant, name="t", scopes=scopes)
    client = TestClient(app, headers={"X-API-Key": plaintext})
    # 用量面按 key 记账 ⇒ 用例要能拿到这把 key 的 id（见 TestScopes 的用量用例）。
    client.api_key_id = _row["id"]
    return client


# ---------------------------------------------------------------- SQL 生成（纯函数）


class TestBuildSql:
    def test_full_shape(self):
        """维度 + 指标 + 过滤 + 时间范围 + 行数，全部按声明拼。

        变异：把 `LIMIT {limit}` 删掉 ⇒ 本条红（同时 `test_limit_clamped` 红）。
        """
        tables = [_table()]
        sql = rm.build_metric_sql(_metric(), _req(
            dimensions=["region"],
            filters={"region": ["east", "O'Brien"]},
            time_range=rm.TimeRange(field="order_date", start="2026-01-01", end="2026-01-31"),
            limit=50,
        ), tables)
        assert sql == (
            "SELECT region, SUM(amount) AS metric_value FROM sales "
            "WHERE region IN ('east', 'O''Brien') "
            "AND order_date BETWEEN '2026-01-01' AND '2026-01-31' "
            "GROUP BY region LIMIT 50"
        )

    def test_default_filter_wrapped_in_parens(self):
        """口径自带的过滤要**整体加括号**，否则后接 `AND` 时优先级会变。

        变异：去掉 `({default_filter})` 的外层括号 ⇒ 本条红。
        """
        sql = rm.build_metric_sql(_metric(default_filter="amount > 0 OR amount IS NULL"),
                                  _req(filters={"region": ["east"]}), [_table()])
        assert "WHERE (amount > 0 OR amount IS NULL) AND region IN ('east')" in sql

    @pytest.mark.parametrize("bad", ["no_such_col", "region; DROP TABLE x"])
    def test_unknown_dimension_400(self, bad):
        """🔴 维度必须出现在 schema 上 —— 这是白名单，⛔ 不是「拼进去再让数据库骂」。"""
        with pytest.raises(rm.HTTPException) as e:
            rm.build_metric_sql(_metric(), _req(dimensions=[bad]), [_table()])
        assert e.value.status_code == 400

    @pytest.mark.parametrize("bad", ["no_such_col", "region OR 1=1"])
    def test_unknown_filter_column_400(self, bad):
        """过滤列的**键**同样是白名单（值是字面量、键是标识符，两条路各管各的）。

        变异：把 `col(key, "过滤列")` 改成直接 `key` ⇒ 本条红。
        """
        with pytest.raises(rm.HTTPException) as e:
            rm.build_metric_sql(_metric(), _req(filters={bad: ["x"]}), [_table()])
        assert e.value.status_code == 400

    def test_expr_identifier_outside_table_400(self):
        """🔴 表达式里的标识符也必须落在该表上（v1 单表）。

        变异：删掉 `_check_expr_identifiers` 调用 ⇒ 本条红。
        """
        with pytest.raises(rm.HTTPException) as e:
            rm.build_metric_sql(
                _metric(expr="SUM(secret_column)"), _req(), [_table()])
        assert e.value.status_code == 400
        assert "secret_column" in e.value.detail

    def test_expr_allows_functions_and_literals(self):
        """函数名、关键字、单引号字面量不算越界标识符（否则正常口径全被 400）。"""
        sql = rm.build_metric_sql(
            _metric(expr="SUM(CASE WHEN region = 'east' THEN amount ELSE 0 END)"),
            _req(), [_table()])
        assert "CASE WHEN region = 'east'" in sql

    def test_expr_chinese_identifiers_are_validated_too(self):
        """🔴 中文列名必须**同样**过白名单。

        只认 ASCII 的标识符词法会把中文列名整个漏掉 ⇒ 表达式校验对中文口径形同不存在：
        写错的列名要到执行时才由数据库报错，而不是保存时 400。
        变异：`_BARE_RE` 退回 ASCII-only ⇒ 本条红。
        """
        tbl = _table(columns=("辖区", "金额"))
        sql = rm.build_metric_sql(_metric(expr="SUM(金额)"), _req(), [tbl])
        assert "SUM(金额)" in sql
        with pytest.raises(rm.HTTPException) as e:
            rm.build_metric_sql(
                _metric(expr="SUM(金额) + SUM(不存在的列)"), _req(), [tbl])
        assert e.value.status_code == 400
        assert "不存在的列" in e.value.detail

    @pytest.mark.parametrize("expr", [
        "SUM(amount); DROP TABLE sales",
        "SUM(amount) -- comment",
        "SUM(amount) /* c */",
        "SUM(amount) # c",
    ])
    def test_expr_rejects_separator_or_comment(self, expr):
        with pytest.raises(rm.HTTPException) as e:
            rm.build_metric_sql(_metric(expr=expr), _req(), [_table()])
        assert e.value.status_code == 400

    def test_filter_value_backslash_rejected(self):
        """反斜杠在 MySQL 里是转义符，`''` 不够 —— 直接拒，别赌方言。"""
        with pytest.raises(rm.HTTPException) as e:
            rm.build_metric_sql(_metric(), _req(filters={"region": ["a\\b"]}), [_table()])
        assert e.value.status_code == 400

    def test_filter_value_non_scalar_rejected(self):
        with pytest.raises(rm.HTTPException):
            rm.build_metric_sql(_metric(), _req(filters={"region": [{"x": 1}]}), [_table()])

    def test_limit_clamped(self):
        assert rm.build_metric_sql(_metric(), _req(limit=10**9), [_table()]).endswith(
            f"LIMIT {rm.MAX_LIMIT}")
        assert rm.build_metric_sql(_metric(), _req(limit=-5), [_table()]).endswith("LIMIT 1")

    def test_qualified_table_name_matches(self):
        """`库.表` 写法要能命中；⚠️ 别写成「集合里包含自己」那种恒真判据。"""
        tables = [_table(name="sales", qualified="dw.sales")]
        sql = rm.build_metric_sql(_metric(default_table="dw.sales"), _req(), tables)
        assert sql.startswith("SELECT SUM(amount) AS metric_value FROM dw.sales")

    def test_missing_table_404(self):
        with pytest.raises(rm.HTTPException) as e:
            rm.build_metric_sql(_metric(default_table="nope"), _req(), [_table()])
        assert e.value.status_code == 404

    def test_missing_expr_or_table_400(self):
        with pytest.raises(rm.HTTPException):
            rm.build_metric_sql(_metric(expr=""), _req(), [_table()])
        with pytest.raises(rm.HTTPException):
            rm.build_metric_sql(_metric(default_table=""), _req(), [_table()])

    def test_bad_time_range_400(self):
        with pytest.raises(rm.HTTPException):
            rm.build_metric_sql(_metric(), _req(
                time_range=rm.TimeRange(field="order_date", start="昨天", end="2026-01-31")),
                [_table()])

    def test_time_range_unknown_field_400(self):
        with pytest.raises(rm.HTTPException):
            rm.build_metric_sql(_metric(), _req(
                time_range=rm.TimeRange(field="nope", start="2026-01-01", end="2026-01-31")),
                [_table()])


# ---------------------------------------------------------------- 端点：治理链


class TestEndpoint:
    def test_rls_result_is_what_gets_executed(self, semantic, wiring):
        """🔴 生成的 SQL 必须过 RLS，且**执行的是注入后的那一份**。

        变异：把 `exec_sql = _rls.sql if _rls.applied else sql` 改成永远执行 `sql`
        ⇒ 本条红（这正是「接了过滤却没生效」的经典走法）。
        """
        state = wiring(rows=[["east", 10]])
        semantic(_metric())
        r = _client().post(PATH, json={"metric": "m1"})
        assert r.status_code == 200, r.text
        # 真正的断言点：**执行器收到的是注入后的 SQL**（只看响应里的 sql 字段不够 ——
        # 那样把「回显注入结果、执行原句」这种错法放过去）
        assert len(state.executor.calls) == 1
        assert state.executor.calls[0].startswith("/*rls*/ ")
        assert state.executor.calls[0].endswith("LIMIT 1000")
        # 🔴 成本闸判形状的那份**必须是注入前**的原文：注入版自带 WHERE ⇒ `is_filtered`
        #    恒 True ⇒ 配了行级策略的数据源上成本闸一次都不生效（漏传 = 同一后果）。
        assert state.executor.guards == [state.executor.calls[0].replace("/*rls*/ ", "")], \
            state.executor.guards
        assert "region" not in state.executor.guards[0], "判形状不许看注入的谓词"
        assert r.json()["sql"].startswith("/*rls*/ ")
        assert r.json()["rls_applied"] == 1
        assert r.json()["rls_rules"] == [
            {"rule_id": "r1", "table": "sales", "column": "region"}]

    def test_real_rls_injects_predicate(self, semantic, wiring, monkeypatch, tmp_path):
        """设计稿 §4.6 那条验收：**真**策略文件 ⇒ 真解析 ⇒ 真注入。

        与上一条的区别：上一条钉「注入结果被拿去执行」，这条钉「注入器真的改写
        SQL」——用的是 `rls_policy.apply_rls` 本体（只把 store 指向临时文件），
        ⛔ 不是又写一个假注入函数。

        变异：在路由里绕开 `apply_rls`（直接执行原 SQL）⇒ 本条红。
        """
        import json

        from octoever.utils.rls_policy import RlsPolicyStore, apply_rls as real_apply

        path = tmp_path / "rls_policies.json"
        path.write_text(json.dumps({
            "version": 1, "enabled": True, "admin_bypass_roles": ["super_admin"],
            "rules": [{"id": "r1", "table": "sales", "column": "region", "op": "=",
                       "source": "literal", "values": ["east"], "datasource": "*"}],
        }), encoding="utf-8")
        store = RlsPolicyStore("default", path)
        # ⚠️ 顺序：`wiring()` 自己也会替换 `apply_rls`，所以真注入器必须**最后**装，
        # 否则被假件覆盖 ⇒ 这条用例会「绿着什么都没测」。
        state = wiring(rows=[["east", 10]])
        monkeypatch.setattr(rm, "apply_rls",
                            lambda **kw: real_apply(**{**kw, "store": store}))
        semantic(_metric())
        body = _client().post(PATH, json={"metric": "m1"}).json()
        assert body["rls_applied"] == 1
        assert "east" in state.executor.calls[0]
        assert "region" in state.executor.calls[0]
        assert body["rls_rules"][0]["rule_id"] == "r1"

    def test_rls_blocked_before_execution(self, semantic, wiring, monkeypatch):
        """拒绝必须在执行**之前**：403 时执行器一次都不许被调。

        变异：把 `if _rls.blocked: raise` 删掉 ⇒ 本条红。
        """
        state = wiring(rows=[["east", 10]])
        monkeypatch.setattr(rm, "apply_rls", lambda **kw: ApplyResult(
            sql=kw["sql"], blocked="RLS_MISSING_ATTR:r1", code="RLS_MISSING_ATTR"))
        semantic(_metric())
        r = _client().post(PATH, json={"metric": "m1"})
        assert r.status_code == 403
        assert "RLS_MISSING_ATTR" in r.json()["detail"]
        assert state.executor.calls == []

    def test_cost_guard_result_surfaced(self, semantic, wiring):
        """成本防护拦下时**如实回给调用方**（⛔ 不许把「没执行」写成「查了 0 行」）。

        变异：把 `"executed": False` 改成 `True` ⇒ 本条红。
        """
        wiring(success=False, error="全表扫描被拦截",
               cost_guard={"code": "FULL_SCAN", "table": "sales",
                           "estimated_rows": 10_000_000, "threshold": 1_000_000})
        semantic(_metric())
        body = _client().post(PATH, json={"metric": "m1"}).json()
        assert body["executed"] is False
        assert body["cost_guard"]["code"] == "FULL_SCAN"
        assert body["rows"] == []

    def test_rows_go_through_exit_masking(self, semantic, wiring, data_root):
        """🔴 出口脱敏是这条链的最后一环 —— 少了它，指标服务就是脱敏旁路。

        变异：删掉 `apply_with_report(...)` 那个 if 块 ⇒ 本条红。
        """
        wiring(rows=[["east", "13800138000"]], columns=["region", "phone"])
        dm.get_masker("default").set_config("sales", "phone", "手机号")
        semantic(_metric())
        body = _client().post(PATH, json={"metric": "m1",
                                          "dimensions": ["region"]}).json()
        assert body["rows"] == [["east", "138****8000"]]
        assert body["masked_columns"] == ["phone"]
        assert body["masked_rows"] == 1

    def test_level_policy_reaches_metrics_exit(self, semantic, wiring, data_root):
        """分级联动（批 1-3）在**这个新出口**同样生效（否则它是第二个旁路）。

        变异：把 `role_level=get_role_level(role)` 删掉 ⇒ 本条红。
        """
        wiring(rows=[["east", "9999"]], columns=["region", "salary"])
        DataLevelStore().set_level("sales", "salary", "core")
        LevelPolicyStore().set_policy("core", 100)
        semantic(_metric())
        body = _client(username="viewer1", role="viewer").post(
            PATH, json={"metric": "m1"}).json()
        assert body["rows"] == [["east", dm.LEVEL_GENERIC_MASK]]
        assert body["masked_columns"] == ["salary"]

    def test_audit_recorded(self, semantic, wiring, monkeypatch):
        """每次取数都要留痕（这是 v1 的**计费口径**：审计 + 计数，见模块 docstring）。

        变异：删掉 `audit_action(request, "指标查询", ...)` ⇒ 本条红。
        """
        calls = []
        monkeypatch.setattr(rm, "audit_action", lambda *a: calls.append(a))
        wiring(rows=[["east", 10]])
        semantic(_metric())
        assert _client().post(PATH, json={"metric": "m1"}).status_code == 200
        assert len(calls) == 1 and calls[0][1] == "指标查询"
        assert "销售额" in calls[0][2]

    def test_not_executed_failure_is_not_audited(self, semantic, wiring, monkeypatch):
        """失败（成本防护）⛔ 不写「取数成功」审计 —— 失败要有失败的痕迹，别混。"""
        calls = []
        monkeypatch.setattr(rm, "audit_action", lambda *a: calls.append(a))
        wiring(success=False, error="blocked")
        semantic(_metric())
        _client().post(PATH, json={"metric": "m1"})
        assert calls == []


# ---------------------------------------------------------------- 可见性


class TestVisibility:
    def test_unpublished_metric_404_for_viewer(self, semantic, wiring):
        wiring(rows=[])
        semantic(_metric(published=False))
        assert _client(username="viewer1", role="viewer").post(
            PATH, json={"metric": "m1"}).status_code == 404

    def test_unpublished_metric_ok_for_editor(self, semantic, wiring):
        wiring(rows=[])
        semantic(_metric(published=False))
        assert _client(username="editor1", role="editor").post(
            PATH, json={"metric": "m1"}).status_code == 200

    def test_visible_roles_blocks_missing_role(self, semantic, wiring):
        wiring(rows=[])
        semantic(_metric(visible_roles=["admin"]))
        assert _client(username="analyst1", role="analyst").post(
            PATH, json={"metric": "m1"}).status_code == 404

    def test_not_found_and_invisible_share_one_detail(self, semantic, wiring):
        """🔴 403 会泄露「这个指标存在」⇒ 两种情形必须**逐字相同**。

        变异：把 `or not metric.visible_to(role)` 拆成单独一个 403 分支 ⇒ 本条红。
        """
        wiring(rows=[])
        semantic(_metric(visible_roles=["admin"]))
        c = _client()
        a = c.post(PATH, json={"metric": "m1"})
        b = c.post(PATH, json={"metric": "no_such_metric"})
        assert a.status_code == b.status_code == 404
        assert a.json() == b.json()

    def test_lookup_by_name_is_case_insensitive(self, semantic, wiring):
        wiring(rows=[])
        semantic(_metric(id="m1", name="GMV"))
        assert _client().post(PATH, json={"metric": "gmv"}).status_code == 200


# ---------------------------------------------------------------- API Key 作用域


# ---------------------------------------------------------------- 指标列表（v1.1）


LIST_PATH = "/api/v1/metrics"


class TestMetricList:
    """`GET /api/v1/metrics` —— 机器读契约（SDK / 集成方发现指标）。

    三条判据：
    1. 🔴 可见性在服务端逐条判，不可见 = **不出现**（不是 403 —— 那等于报出「还有哪些指标」）；
    2. ⛔ 不下发 `expr` / `default_filter`（要数就走 `POST /query`，别让调用方自己拼 SQL）；
    3. 🔴 收窄过的 API Key 必须能读列表（路径映射不能死在尾斜杠上）。
    """

    def test_lists_only_visible_metrics(self, semantic):
        """草稿指标对 viewer 不出现；对 admin 出现（同一条 `visible_to` 口径）。

        变异：`if not metric.visible_to(role): continue` → `if False: continue` ⇒ 本条红。
        """
        semantic(_metric(id="m1", name="销售额"),
                 _metric(id="m2", name="草稿指标", published=False))
        body = _client(username="viewer1", role="viewer").get(LIST_PATH).json()
        assert [m["id"] for m in body["metrics"]] == ["m1"]
        assert body["count"] == 1

        admin = _client(username="admin1", role="admin").get(LIST_PATH).json()
        assert {m["id"] for m in admin["metrics"]} == {"m1", "m2"}

    def test_payload_has_no_sql(self, semantic):
        """⛔ 列表只给「人话口径」：`definition` 有，`expr` / `default_filter` 没有。

        变异：`_metric_brief` 改成 `metric.to_dict()` ⇒ 本条红。
        """
        semantic(_metric(definition="已支付订单金额合计"))
        m = _client().get(LIST_PATH).json()["metrics"][0]
        assert m["definition"] == "已支付订单金额合计"
        assert m["default_table"] == "sales"
        assert "expr" not in m and "default_filter" not in m
        assert set(m) == set(rm._LIST_FIELDS)

    def test_search_and_category_filter(self, semantic):
        """`q` 匹配 id/name/aliases（大小写不敏感）；`category` 精确匹配。

        变异：`if needle not in hay.lower(): continue` → `if False: continue` ⇒ 本条红。
        """
        semantic(_metric(id="m1", name="销售额", aliases="GMV", category="销售"),
                 _metric(id="m2", name="毛利率", aliases="毛利", category="财务"))
        c = _client()
        assert [m["id"] for m in c.get(LIST_PATH, params={"q": "gmv"}).json()["metrics"]] == ["m1"]
        assert [m["id"] for m in c.get(LIST_PATH, params={"q": "M1"}).json()["metrics"]] == ["m1"]
        assert [m["id"] for m in c.get(LIST_PATH, params={"category": "财务"}).json()["metrics"]] == ["m2"]

    def test_order_is_stable(self, semantic):
        """固定按 `(category, name, id)` 排序 —— 调用方不该被服务端字典序随机化。

        变异：`out.sort(key=...)` 加 `reverse=True` ⇒ 本条红。
        """
        semantic(_metric(id="m3", name="B", category="b"),
                 _metric(id="m1", name="B", category="a"),
                 _metric(id="m2", name="A", category="a"))
        body = _client().get(LIST_PATH).json()
        assert [m["id"] for m in body["metrics"]] == ["m2", "m1", "m3"]

    def test_key_with_metrics_scope_can_list(self, semantic):
        """只授 `metrics:read` 的 key 能读列表（路径映射覆盖无尾斜杠的集合路径）。

        变异：`_PATH_RULES` 里 `("/api/v1/metrics", ...)` 写回带尾斜杠 ⇒ 本条红
        （中间件判成「未映射路径」⇒ 403）。
        """
        semantic(_metric())
        assert _key_client(["metrics:read"]).get(LIST_PATH).status_code == 200

    def test_key_without_scope_is_denied(self, semantic):
        """缺 `metrics:read` 的 key ⇒ 403。

        ⚠️ 这条是**中间件层**红（`check_request_scope`）。端点里的
        `require_api_scope` 是纵深第二层，单独拆掉它本条仍红 —— 所以不为它
        单列变异（写了也不会红，等于假装置）。
        """
        semantic(_metric())
        r = _key_client(["query"]).get(LIST_PATH)
        assert r.status_code == 403
        assert "metrics:read" in r.json()["detail"]


class TestScopes:
    def test_empty_scopes_mean_unrestricted(self):
        """🔴 历史 key 全是 NULL ⇒ 空必须读成「不限制」，否则升级即断（这是方向题）。

        变异：把 `_key_scopes` 的 `or None` 去掉 ⇒ 所有旧 key 立刻只能调空映射 ⇒ 红。
        """
        assert normalize_scopes(None) is None
        assert normalize_scopes([]) is None

    def test_blank_scope_is_an_error_not_full_access(self):
        """`[""]` 是**写错了**，不是「没填」。静默忽略 ⇒ 一把本想收窄的 key 变成全权限。"""
        with pytest.raises(ValueError):
            normalize_scopes([""])

    def test_normalize_dedupes_and_rejects_unknown(self):
        assert normalize_scopes(["query", "query"]) == ["query"]
        with pytest.raises(ValueError):
            normalize_scopes(["metrics:write"])

    def test_path_mapping(self):
        # 集合路径（列表）和子路径（取数）都必须映射到同一个 scope
        assert scope_for_path("/api/v1/metrics") == "metrics:read"
        assert scope_for_path("/api/v1/metrics/query") == "metrics:read"
        assert scope_for_path("/api/v1/query") == "query"
        assert scope_for_path("/api/v1/admin/catalog/tables") == "assets:read"
        assert scope_for_path("/api/v1/admin/users") is None

    def test_key_without_scopes_can_call_metrics(self, semantic, wiring):
        wiring(rows=[])
        semantic(_metric())
        assert _key_client(None).post(PATH, json={"metric": "m1"}).status_code == 200

    def test_key_with_metrics_scope_ok(self, semantic, wiring):
        wiring(rows=[])
        semantic(_metric())
        assert _key_client(["metrics:read"]).post(
            PATH, json={"metric": "m1"}).status_code == 200

    def test_key_usage_reaches_the_admin_surface(self, semantic, wiring):
        """🔴 采集侧接线：API Key 调指标会落 `api_key_usage`（管理页那一列的数据源）。

        ⚠️ 只测 store 不测接线就是「列加了 ≠ 接线了」—— 必须走**真端点**。
        口径：成功（ok / list）记 `calls`，其余结果码同时记 `failures`。
        变异：`_count()` 里不调 `record_usage` ⇒ 本条红。
        """
        from octoever.auth.api_key_store import get_api_key_store

        c = _key_client(["metrics:read"])
        wiring(rows=[])
        semantic(_metric())
        assert c.post(PATH, json={"metric": "m1"}).status_code == 200
        # 404 = 指标不存在 ⇒ 失败要跟着记（管理页看的正是「这把 key 在报错」）
        assert c.post(PATH, json={"metric": "no_such_metric"}).status_code == 404

        usage = get_api_key_store().usage_summary([c.api_key_id], days=1)
        assert usage[c.api_key_id]["calls"] == 2, usage
        assert usage[c.api_key_id]["failures"] == 1, usage

    def test_key_missing_metrics_scope_403(self, semantic, wiring):
        """`X-API-Key` 头 + 缺作用域 ⇒ 403。

        ⚠️ 这条路径上有**两层**判定（中间件 `check_request_scope` + 端点
        `require_api_scope`），拆掉任意**一层**都仍绿 ⇒ 它的变异靶子要选
        `test_unmapped_path_denied_for_narrowed_key`（那条只有中间件一层）。
        两层都拆 ⇒ 本条红。这是有意的纵深，不是重复。
        """
        wiring(rows=[])
        semantic(_metric())
        r = _key_client(["query"]).post(PATH, json={"metric": "m1"})
        assert r.status_code == 403
        assert "metrics:read" in r.json()["detail"]

    def test_unmapped_path_denied_for_narrowed_key(self):
        """收窄过的 key ⛔ 不能顺手把别的面也带走（fail-closed）。

        变异：把 `_dispatch_apikey` 里的 `if _denied:` 改成 `if False:` ⇒ 本条红
        （⚠️ 别拿 `test_key_missing_metrics_scope_403` 当靶子 —— 它有端点级第二层，
        只拆中间件仍绿）。
        """
        r = _key_client(["metrics:read"]).get("/api/v1/auth/profile")
        assert r.status_code == 403

    def test_mapped_path_allowed_for_matching_scope(self):
        """正向对照：同一个 `/api/v1/schema` 在 `query` 作用域下可进（不是一律 403）。"""
        r = _key_client(["query"]).get("/api/v1/schema")
        assert r.status_code == 200

    def test_jwt_is_not_scope_limited(self, semantic, wiring):
        """作用域只约束 API Key；JWT 调用方不受影响（⛔ 别顺手套到人身上）。"""
        wiring(rows=[])
        semantic(_metric())
        assert _client().get("/api/v1/auth/profile").status_code == 200

    def test_bearer_oct_still_works(self):
        """`Authorization: Bearer oct_...` 是**既有**用法，不能被 X-API-Key 顶掉。"""
        from octoever.auth.api_key_store import get_api_key_store
        from octoever.auth.user_store import UserStore
        from octoever.main import app

        UserStore().create("analyst1", "Test@12345", "default", role="analyst")
        _row, plaintext = get_api_key_store().generate(
            username="analyst1", tenant_id="default")
        c = TestClient(app, headers={"Authorization": f"Bearer {plaintext}"})
        assert c.get("/api/v1/auth/profile").status_code == 200

    def test_random_value_in_x_api_key_does_not_authenticate(self):
        """🔴 非 `oct_` 前缀的头被忽略 ⇒ 401（别让写错的头变成含糊的「invalid token」）。"""
        from octoever.main import app

        c = TestClient(app, headers={"X-API-Key": "not-a-key"})
        assert c.get("/api/v1/auth/profile").status_code == 401


# ---------------------------------------------------------------- OpenAPI


class TestOpenApi:
    def test_security_schemes_declared(self):
        """机器调用方要能从 `/openapi.json` 看出两种凭据怎么带。

        变异：删掉 `app.openapi = _custom_openapi` ⇒ 本条红。
        """
        from octoever.main import app

        schema = TestClient(app).get("/openapi.json").json()
        schemes = schema["components"]["securitySchemes"]
        assert (schemes["HTTPBearer"]["type"], schemes["HTTPBearer"]["scheme"],
                schemes["HTTPBearer"]["bearerFormat"]) == ("http", "bearer", "JWT")
        assert schemes["ApiKeyAuth"]["type"] == "apiKey"
        assert schemes["ApiKeyAuth"]["in"] == "header"
        assert schemes["ApiKeyAuth"]["name"] == "X-API-Key"

    def test_metrics_endpoint_is_documented(self):
        from octoever.main import app

        paths = TestClient(app).get("/openapi.json").json()["paths"]
        assert PATH in paths
        # 列表契约也要在 OpenAPI 里（机器调用方靠它发现，别只写进 README）
        assert LIST_PATH in paths


# ═══════════════════════════════════════════════════════════
# 变异（`scripts/mutate.py` 用 AST 抠，⛔ 不能 f-string/拼接）
# 「指标列表契约（v1.1）」这一批的靶子；本文件此前的 13 处变异是手工跑的，
# 没有 MUTATIONS 表 —— 下次动这个文件时先跑 `--list` 确认覆盖。
# ═══════════════════════════════════════════════════════════

# ---------------------------------------------------------------- 「试跑一次」（SQL 型指标）


class TestSqlPreview:
    """`POST /metrics/sql/preview` —— 保存前试跑。

    判据：①真的执行了、样例行回得来；②走的是**同一份** `build_metric_sql`
    （非法 SQL 当场 400、一句都不执行，⛔ 不是"先跑再说"）；③⛔ 不碰结果缓存。
    """

    PATH = "/api/v1/metrics/sql/preview"
    SQL = "SELECT region, SUM(amount) AS metric_value FROM sales GROUP BY region"

    def test_preview_runs_the_same_gate_and_returns_rows(self, wiring, monkeypatch):
        state = wiring(rows=[["east", 12]], columns=("region", "metric_value"))
        puts: list = []
        monkeypatch.setattr(rm.metric_result_cache, "put", lambda *a, **k: puts.append(a))
        monkeypatch.setattr(rm.metric_result_cache, "get",
                            lambda *a, **k: pytest.fail("试跑不该读缓存"))
        client = _client("sqlprev1", role="admin")
        r = client.post(self.PATH, json={"sql_text": self.SQL, "limit": 50})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["executed"] is True
        assert body["rows"] == [["east", 12]]
        # 执行的是渲染后的语句（补了 LIMIT）；成本闸拿到的仍是**注入前**那句
        # （RLS 注入版自带谓词 ⇒ `is_filtered` 恒 True，见 `_run_readonly`）
        assert state.executor.calls == ["/*rls*/ " + self.SQL + "\nLIMIT 50"]
        assert state.executor.guards == [self.SQL + "\nLIMIT 50"]
        assert puts == [], "⛔ 试跑不能写结果缓存"

    def test_preview_rejects_write_sql_before_execution(self, wiring):
        state = wiring(rows=[["east", 1]])
        client = _client("sqlprev2", role="admin")
        r = client.post(self.PATH, json={"sql_text": "DELETE FROM sales"})
        assert r.status_code == 400
        assert "查询语句" in r.json()["detail"]
        assert state.executor.calls == [], "写语句必须在校验处就停住，一句都不执行"


class TestSqlSuggest:
    """`POST /metrics/sql/suggest` —— 问答里的 SQL 升格成指标前的那句建议。

    判据：①**一句都不执行**（这是纯 AST 分析，不是第二条取数路径）；
    ②把 `{{start}}` / `{{end}}` 的改写摆出来；③方言从数据源取（PG 写法别白丢建议）。
    """

    PATH = "/api/v1/metrics/sql/suggest"
    SQL = "SELECT region, SUM(amount) FROM sales WHERE d BETWEEN '2026-09-01' AND '2026-09-30' GROUP BY region"

    def test_suggest_rewrites_window_and_executes_nothing(self, wiring):
        state = wiring()
        client = _client("sqlsug1", role="admin")
        r = client.post(self.PATH, json={"sql_text": self.SQL})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["windows"] == [{"start": "2026-09-01", "end": "2026-09-30", "expr": "d"}]
        assert "{{start}}" in body["rewritten"] and "{{end}}" in body["rewritten"]
        assert "2026-09-01" not in body["rewritten"]
        assert state.executor.calls == [], "建议端点⛔ 不许执行任何 SQL"

    def test_suggest_uses_the_datasource_dialect(self, wiring, monkeypatch):
        """PG 的 `::date` 按 mysql 解析会直接失败 ⇒ 建议白丢（用户只看到"解析不了"）。"""
        state = wiring()
        conn = _FakeConnector(state.tables)
        monkeypatch.setattr(conn, "_get_dialect_name", lambda: "postgres")
        monkeypatch.setattr(rm, "get_connector", lambda *a, **k: conn)
        client = _client("sqlsug3", role="admin")
        r = client.post(self.PATH, json={"sql_text": (
            "SELECT SUM(amount) FROM sales "
            "WHERE d >= '2026-09-01'::date AND d < '2026-10-01'::date")})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["dialect"] == "postgres"
        assert body["windows"] == [{"start": "2026-09-01", "end": "2026-10-01", "expr": "d"}], body
        assert "{{start}}" in body["rewritten"]

    def test_suggest_400_on_empty_sql(self, wiring):
        wiring()
        client = _client("sqlsug2", role="admin")
        r = client.post(self.PATH, json={"sql_text": "   "})
        assert r.status_code == 400
        assert "SQL 不能为空" in r.json()["detail"]


MUTATIONS = [
    ("P1 试跑绕过统一校验（先执行再说）",
     "src/octoever/api/routes_metrics.py",
     "    sql = build_metric_sql(metric, query, tables, dialect=connector._get_dialect_name())",
     "    sql = req.sql_text",
     "tests/test_metrics_api.py::TestSqlPreview::test_preview_rejects_write_sql_before_execution"),

    ("P2 建议端点忽略数据源方言（PG 写法解析失败 ⇒ 那句建议白丢）",
     "src/octoever/api/routes_metrics.py",
     '        dialect = connector._get_dialect_name() or ""\n',
     '        dialect = ""\n',
     "tests/test_metrics_api.py::TestSqlSuggest::test_suggest_uses_the_datasource_dialect"),

    ("L1 列表不过滤可见性",
     "src/octoever/api/routes_metrics.py",
     "        if not metric.visible_to(role):\n            continue\n",
     "        if False:\n            continue\n",
     "tests/test_metrics_api.py::TestMetricList::test_lists_only_visible_metrics"),

    ("L2 列表下发 SQL 表达式（整份 to_dict）",
     "src/octoever/api/routes_metrics.py",
     "    return {k: getattr(metric, k, \"\") for k in _LIST_FIELDS}\n",
     "    return metric.to_dict()\n",
     "tests/test_metrics_api.py::TestMetricList::test_payload_has_no_sql"),

    ("L3 列表忽略 q 搜索",
     "src/octoever/api/routes_metrics.py",
     "            if needle not in hay.lower():\n                continue\n",
     "            if False:\n                continue\n",
     "tests/test_metrics_api.py::TestMetricList::test_search_and_category_filter"),

    ("L4 列表忽略 category 过滤",
     "src/octoever/api/routes_metrics.py",
     ("        if wanted_cat and (metric.category or \"\").strip() != wanted_cat:\n"
      "            continue\n"),
     "        if False:\n            continue\n",
     "tests/test_metrics_api.py::TestMetricList::test_search_and_category_filter"),

    ("L5 排序反转（顺序不稳定）",
     "src/octoever/api/routes_metrics.py",
     ("    out.sort(key=lambda d: (d.get(\"category\") or \"\", d.get(\"name\") or \"\", "
      "d.get(\"id\") or \"\"))\n"),
     ("    out.sort(key=lambda d: (d.get(\"category\") or \"\", d.get(\"name\") or \"\", "
      "d.get(\"id\") or \"\"), reverse=True)\n"),
     "tests/test_metrics_api.py::TestMetricList::test_order_is_stable"),

    ("L6 作用域映射回到带尾斜杠（列表端点变成未映射）",
     "src/octoever/utils/api_scopes.py",
     "    (\"/api/v1/metrics\", \"metrics:read\"),\n",
     "    (\"/api/v1/metrics/\", \"metrics:read\"),\n",
     "tests/test_metrics_api.py::TestMetricList::test_key_with_metrics_scope_can_list"),

    ("U1 指标调用不落 key 用量（管理页那一列永远是 0）",
     "src/octoever/api/routes_metrics.py",
     "        get_api_key_store().record_usage(key_id, ok=status in _OK_STATUSES)\n",
     "        pass  # 变异：不记账\n",
     "tests/test_metrics_api.py::TestScopes::test_key_usage_reaches_the_admin_surface"),

    ("U2 失败也算成功（失败列永远是 0）",
     "src/octoever/api/routes_metrics.py",
     "        get_api_key_store().record_usage(key_id, ok=status in _OK_STATUSES)\n",
     "        get_api_key_store().record_usage(key_id, ok=True)\n",
     "tests/test_metrics_api.py::TestScopes::test_key_usage_reaches_the_admin_surface"),

    ("E1 表达式标识符词法退回 ASCII-only（中文口径不过白名单）",
     "src/octoever/api/routes_metrics.py",
     r'_BARE_RE = re.compile(r"[A-Za-z_一-鿿][A-Za-z0-9_$一-鿿]*")',
     r'_BARE_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")',
     "tests/test_metrics_api.py::TestBuildSql::test_expr_chinese_identifiers_are_validated_too"),

    ("C1 成本闸判形状用注入版（有 RLS 的数据源上防护永不生效）",
     "src/octoever/api/routes_metrics.py",
     "    result = await executor.execute_async(exec_sql, guard_sql=sql)",
     "    result = await executor.execute_async(exec_sql)",
     "tests/test_metrics_api.py::TestEndpoint::test_rls_result_is_what_gets_executed"),
]
