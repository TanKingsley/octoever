"""RLS × 读入口收口（设计稿 §6.2 / §6.3 / §8 / §9.4）。

`run_pipeline` 之外的三个读入口各自直接跑 SQL，**都不经过 Step 6.9**：

| 端点 | 判据 |
|---|---|
| `POST /execute` | 注入 → 执行注入后的 SQL；缺属性 ⇒ 403；响应 `sql` 是**真正执行**的那份 |
| `POST /execute-curated` | 没有数据源上下文 ⇒ 只有 `datasource="*"` 的规则参与，**且不能静默** |
| `GET /schema/profile` | `COUNT(*)` / `COUNT(DISTINCT)` 泄露「看不见的行的统计」⇒ 同样要注入 |

调用方式：直接 await 路由函数（构造一个只有 scope 的 Starlette `Request`），
不走 HTTP 栈 —— 这组用例测的是**接没接**，不是鉴权中间件。
"""

from __future__ import annotations

import json
import types

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from octoever.api import routes_query as RQ
from octoever.api.schemas import ExecuteCuratedRequest, ExecuteSQLRequest

TENANT = "t_rls_api"
USER_SQL = "SELECT * FROM users"


def _req(username: str = "alice", role: str = "analyst") -> Request:
    return Request({
        "type": "http", "method": "POST", "path": "/", "headers": [],
        "query_string": b"", "client": ("127.0.0.1", 1234),
        "server": ("test", 80), "scheme": "http", "root_path": "",
        "username": username, "role": role, "tenant_id": TENANT,
    })


class _Exec:
    """执行器替身：记下**真正执行**的 SQL，以及成本闸判形状用的那份（`guard_sql`）。"""

    def __init__(self, success: bool = True):
        self.sqls: list[str] = []
        self.guards: list[str | None] = []
        self.success = success

    def _res(self):
        # 行宽按 `/schema/profile` 的聚合形状给足（2 列 ⇒ COUNT + 2×(null, distinct)），
        # 否则画像里取列会 IndexError，被内层 `except` 吞成「列全空」而用例照绿。
        return types.SimpleNamespace(
            success=self.success, columns=["id"], rows=[(1, 0, 1, 0, 1)],
            row_count=1 if self.success else 0, truncated=False,
            error=None if self.success else "boom")

    async def execute_async(self, sql, **_kw):
        self.sqls.append(sql)
        self.guards.append(_kw.get("guard_sql"))
        return self._res()

    def execute(self, sql, **_kw):
        self.sqls.append(sql)
        self.guards.append(_kw.get("guard_sql"))
        return self._res()


class _Connector:
    def __init__(self):
        self.columns = [{"name": "id", "type": "INTEGER", "primary_key": True},
                        {"name": "name", "type": "TEXT", "primary_key": False}]

    def get_table_info(self, _table):
        return types.SimpleNamespace(columns=self.columns, name="users")


def _policy(rule: dict | None = None) -> dict:
    return {
        "version": 1, "enabled": True,
        "admin_bypass_roles": ["super_admin"],
        "user_attrs": {"alice": {"uid": ["1"]}},
        "rules": [rule or {
            "id": "r_user_scope", "datasource": "*", "db": "",
            "table": "users", "column": "id", "op": "in",
            "source": "user_attr", "key": "uid", "on_missing": "deny",
        }],
    }


@pytest.fixture
def api(tmp_path, monkeypatch):
    from octoever.utils import rls_policy as RP

    path = tmp_path / "rls_policies.json"
    path.write_text(json.dumps(_policy(), ensure_ascii=False), encoding="utf-8")
    store = RP.RlsPolicyStore(tenant_id=TENANT, path=path)
    monkeypatch.setattr(RP, "get_rls_store", lambda tenant_id="default": store)
    monkeypatch.setattr(RQ, "get_tenant", lambda request: TENANT)

    ex = _Exec()
    # `/execute` 从 `routes_query` 取执行器；`/execute-curated` 的唯一取数实现在
    # `utils/curated_exec.py`（定时日报同源）⇒ 两处都要替。
    monkeypatch.setattr(RQ, "get_executor", lambda *a, **k: ex)
    monkeypatch.setattr("octoever.utils.curated_exec.get_executor", lambda *a, **k: ex)
    monkeypatch.setattr(RQ, "get_connector", lambda *a, **k: _Connector())

    audits: list[tuple] = []
    monkeypatch.setattr("octoever.utils.audit_log.audit", lambda *a, **k: audits.append(a))

    return types.SimpleNamespace(store=store, path=path, ex=ex, audits=audits)


# ═══════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_execute_injects_and_returns_executed_sql(api):
    out = await RQ.execute_sql(ExecuteSQLRequest(sql=USER_SQL), _req())
    assert api.ex.sqls == ["SELECT * FROM users WHERE users.id = '1'"]
    assert out.sql == api.ex.sqls[0]          # 响应展示的就是真正执行的那份
    # 🔴 成本闸判形状那份 = **用户原文**：注入版自带 WHERE ⇒ `is_filtered` 恒 True
    #    ⇒ 有行级策略的数据源上防护一次都不生效（漏传 = 同一后果）
    assert api.ex.guards == [USER_SQL], api.ex.guards
    assert out.rls_applied is True
    assert out.rls_rules[0]["rule_id"] == "r_user_scope"
    # 审计里带规则 id（不留痕的过滤 = 事后无法解释「为什么少了行」）
    assert "r_user_scope" in api.audits[0][2]


@pytest.mark.asyncio
async def test_execute_denies_without_attr(api):
    with pytest.raises(HTTPException) as ei:
        await RQ.execute_sql(ExecuteSQLRequest(sql=USER_SQL), _req(username="bob"))
    assert ei.value.status_code == 403 and "RLS_MISSING_ATTR:uid" in ei.value.detail
    assert api.ex.sqls == []                  # 一条都没执行


@pytest.mark.asyncio
async def test_execute_admin_bypass(api):
    out = await RQ.execute_sql(ExecuteSQLRequest(sql=USER_SQL), _req(role="super_admin"))
    assert api.ex.sqls == [USER_SQL] and out.rls_applied is False


@pytest.mark.asyncio
async def test_execute_curated_uses_apply_rls(api, monkeypatch):
    """点选即查没有数据源上下文 ⇒ 仍要过过滤器（规则写 `*` 时应当生效）。"""
    import octoever.utils.favorites_store as FS
    import octoever.utils.permissions as PERM

    fav = types.SimpleNamespace(sql=USER_SQL, question="查询所有用户", name="", published=True)
    monkeypatch.setattr(FS, "get_favorites_store",
                        lambda tenant: types.SimpleNamespace(get=lambda _id: fav))
    monkeypatch.setattr(PERM, "require_permission", lambda request, perm: "alice")

    out = await RQ.execute_curated(
        ExecuteCuratedRequest(source_type="favorite", favorite_id="f1"), _req())
    assert "id = '1'" in api.ex.sqls[0] and out.rls_applied is True


@pytest.mark.asyncio
async def test_curated_without_datasource_warns_once(api, monkeypatch):
    """规则绑在具名数据源上 + 本端点没有数据源上下文 ⇒ **必须吼一声**，⛔ 不能静默跳过。"""
    from octoever.utils import rls_policy as RP

    api.path.write_text(json.dumps(
        _policy({**_policy()["rules"][0], "datasource": "ds_named"}), ensure_ascii=False),
        encoding="utf-8")
    api.store.invalidate()

    import octoever.utils.favorites_store as FS
    import octoever.utils.permissions as PERM

    fav = types.SimpleNamespace(sql=USER_SQL, question="q", name="", published=True)
    monkeypatch.setattr(FS, "get_favorites_store",
                        lambda tenant: types.SimpleNamespace(get=lambda _id: fav))
    monkeypatch.setattr(PERM, "require_permission", lambda request, perm: "alice")

    logged: list[str] = []
    monkeypatch.setattr(RP.logger, "warning", lambda msg, *a, **k: logged.append(str(msg)))

    await RQ.execute_curated(
        ExecuteCuratedRequest(source_type="favorite", favorite_id="f1"), _req())
    assert any("未参与" in m and "ds_named" in m for m in logged), logged
    # 第二条查询不再刷日志
    logged.clear()
    await RQ.execute_curated(
        ExecuteCuratedRequest(source_type="favorite", favorite_id="f1"), _req())
    assert logged == []


@pytest.mark.asyncio
async def test_schema_profile_count_is_filtered(api):
    """画像的行数/去重数必须按同一套谓词统计，否则「看不见的行」被 COUNT 泄露。"""
    out = await RQ.get_schema_profile(_req(), table="users")
    executed = api.ex.sqls[-1]
    assert "id = '1'" in executed
    assert "FROM users" in executed or "FROM \"users\"" in executed
    # 成本闸判形状的那份是**注入前**的聚合语句（画像本身带 COUNT ⇒ 与执行版不同）
    assert api.ex.guards[-1] and "id = '1'" not in api.ex.guards[-1], api.ex.guards[-1]
    # ⚠️ 画像内层 `except` 会把执行异常吞成「列全空 ⇒ 200」⇒ 必须验列真的算出来了
    assert out["tables"][0]["name"] == "users"
    assert len(out["tables"][0]["columns"]) == 2


@pytest.mark.asyncio
async def test_schema_profile_denies_without_attr(api):
    with pytest.raises(HTTPException) as ei:
        await RQ.get_schema_profile(_req(username="bob"), table="users")
    assert ei.value.status_code == 403
    assert api.ex.sqls == []


@pytest.mark.asyncio
async def test_no_policy_means_no_change(api, tmp_path, monkeypatch):
    from octoever.utils import rls_policy as RP

    monkeypatch.setattr(RP, "get_rls_store", lambda tenant_id="default":
                        RP.RlsPolicyStore(tenant_id=TENANT, path=tmp_path / "none.json"))
    out = await RQ.execute_sql(ExecuteSQLRequest(sql=USER_SQL), _req())
    assert api.ex.sqls == [USER_SQL] and out.sql == USER_SQL and out.rls_applied is False


# ═══════════════════ R4：配置接口 + 预览 + 审计 ═══════════════════


@pytest.fixture
def cfg(api, monkeypatch):
    """配置端点用：`require_permission` / `audit_action` 都是**模块级 import**，
    必须打在 `routes_rls` 命名空间上（打源模块无效）。"""
    from octoever.api import routes_rls as RR

    monkeypatch.setattr(RR, "get_tenant", lambda request: TENANT)
    # ⚠️ `routes_rls` 是**模块级** `from ... import get_rls_store` ⇒ 打 `RP.get_rls_store` 无效，
    # 不换掉这个引用就会写到真实的 `data/{tenant}/rls_policies.json`。
    monkeypatch.setattr(RR, "get_rls_store", lambda tenant_id="default": api.store)
    monkeypatch.setattr(RR, "require_permission", lambda request, perm: "alice")
    actions: list[tuple] = []
    monkeypatch.setattr(RR, "audit_action",
                        lambda request, action, detail: actions.append((action, detail)))
    api.actions = actions
    return api


@pytest.mark.asyncio
async def test_get_policies_shape_and_stats(cfg):
    from octoever.api import routes_rls as RR

    out = await RR.get_rls_policies(_req())
    assert out["enabled"] is True and out["exists"] is True and out["broken"] is False
    assert out["stats"] == {"rules": 1, "enabled_rules": 1, "users": 1}


@pytest.mark.asyncio
async def test_get_policies_reports_broken_not_500(cfg):
    """配置坏了界面必须能显示「为什么坏」—— ⛔ 不能只给一个加载失败。"""
    from octoever.api import routes_rls as RR

    cfg.path.write_text("{not json", encoding="utf-8")
    cfg.store.invalidate()
    out = await RR.get_rls_policies(_req())
    assert out["broken"] is True and out["broken_reason"]
    assert out["stats"]["rules"] == 0


@pytest.mark.asyncio
async def test_put_missing_rules_key_is_400_and_untouched(cfg):
    """🔴 整份覆盖写：少了 `rules` 键 ⇒ 400。否则少传一个键就把全空间规则清空。"""
    from octoever.api import routes_rls as RR

    before = cfg.path.read_text(encoding="utf-8")

    class _Req:
        scope = _req().scope

        async def json(self):
            return {"enabled": True}

    with pytest.raises(HTTPException) as ei:
        await RR.put_rls_policies(_Req())
    assert ei.value.status_code == 400 and "rules" in ei.value.detail
    assert cfg.path.read_text(encoding="utf-8") == before
    assert cfg.actions == []


@pytest.mark.asyncio
async def test_put_invalid_rule_is_400_and_untouched(cfg):
    from octoever.api import routes_rls as RR

    before = cfg.path.read_text(encoding="utf-8")
    bad = _policy({**_policy()["rules"][0]})
    bad["rules"][0].pop("datasource")          # 规则缺数据源 ⇒ 必须报错，⛔ 不猜 "*"

    class _Req:
        scope = _req().scope

        async def json(self):
            return bad

    with pytest.raises(HTTPException) as ei:
        await RR.put_rls_policies(_Req())
    assert ei.value.status_code == 400 and "datasource" in ei.value.detail
    assert cfg.path.read_text(encoding="utf-8") == before   # 坏策略绝不落盘


@pytest.mark.asyncio
async def test_put_saves_and_audits_diff(cfg):
    from octoever.api import routes_rls as RR

    body = _policy()
    body["rules"].append({"id": "r_new", "datasource": "ds_a", "db": "", "table": "orders",
                          "column": "uid", "op": "=", "source": "user", "on_missing": "deny"})
    body["rules"][0]["enabled"] = False       # 旧规则留着但停用 ⇒ 既不算 added 也不算 removed

    class _Req:
        scope = _req().scope

        async def json(self):
            return body

    out = await RR.put_rls_policies(_Req())
    assert out["stats"]["rules"] == 2 and out["stats"]["enabled_rules"] == 1
    assert out["updated_by"] == "alice" and out["updated_at"]

    action, detail = cfg.actions[0]
    assert action == "行级权限配置"
    payload = json.loads(detail)
    assert payload["added"] == ["r_new"] and payload["removed"] == [] and payload["enabled"] is True

    # 落盘后新 store 立刻读到（不是只改了内存）
    from octoever.utils.rls_policy import RlsPolicyStore
    assert {r.id for r in RlsPolicyStore(TENANT, cfg.path).load().rules} == {
        "r_user_scope", "r_new"}


@pytest.mark.asyncio
async def test_put_recovers_from_broken_file(cfg):
    """配置损坏时 PUT 是唯一的恢复路径 —— ⛔ 不能因为旧文件坏就拒绝写。"""
    from octoever.api import routes_rls as RR

    cfg.path.write_text("{broken", encoding="utf-8")
    cfg.store.invalidate()

    class _Req:
        scope = _req().scope

        async def json(self):
            return _policy()

    out = await RR.put_rls_policies(_Req())
    assert out["broken"] is False and out["stats"]["rules"] == 1
    assert json.loads(cfg.path.read_text(encoding="utf-8"))["enabled"] is True


@pytest.mark.asyncio
async def test_preview_is_dry_run(cfg):
    """预览只回答「会变成什么 SQL」，⛔ 结构上没有执行器可用。"""
    from octoever.api import routes_rls as RR

    class _Req:
        scope = _req().scope

        async def json(self):
            return {"sql": USER_SQL, "username": "alice"}

    out = await RR.preview_rls(_Req())
    assert out["ok"] is True and out["changed"] is True
    assert "id = '1'" in out["sql"] and out["rule_ids"] == ["r_user_scope"]
    assert out["applied"] == 1
    # 结构保证：本模块连执行器都没导入
    assert not any("executor" in k.lower() for k in vars(RR))
    assert cfg.ex.sqls == []


@pytest.mark.asyncio
async def test_preview_reports_blocked_without_auditing(cfg):
    from octoever.api import routes_rls as RR

    class _Req:
        scope = _req().scope

        async def json(self):
            return {"sql": USER_SQL, "username": "bob"}

    out = await RR.preview_rls(_Req())
    assert out["ok"] is False and "RLS_MISSING_ATTR" in out["code"]
    assert cfg.audits == [] and cfg.actions == []   # dry-run 不制造安全事件噪音


@pytest.mark.asyncio
async def test_bypass_audits_what_would_have_been_filtered(api):
    """管理员绕过要记「本来会命中哪几条」，否则审计答不了「他绕过了什么」。"""
    await RQ.execute_sql(ExecuteSQLRequest(sql=USER_SQL), _req(role="super_admin"))
    rls_rows = [a for a in api.audits if a[1] == "行级权限"]
    assert rls_rows, api.audits
    payload = json.loads(rls_rows[0][2])
    assert payload["bypass"] is True and payload["rules"] == ["r_user_scope"]


@pytest.mark.asyncio
async def test_bypass_without_matching_rule_is_not_audited(api):
    """放过也无所谓的查询不该进审计表 —— 否则审计被淹没，真事件看不见。"""
    await RQ.execute_sql(ExecuteSQLRequest(sql="SELECT * FROM other"),
                         _req(role="super_admin"))
    assert [a for a in api.audits if a[1] == "行级权限"] == []


@pytest.mark.asyncio
async def test_deny_is_audited_once(api):
    with pytest.raises(HTTPException):
        await RQ.execute_sql(ExecuteSQLRequest(sql=USER_SQL), _req(username="bob"))
    rls_rows = [a for a in api.audits if a[1] == "行级权限"]
    assert len(rls_rows) == 1
    payload = json.loads(rls_rows[0][2])
    assert payload["blocked"] == "RLS_MISSING_ATTR:uid"
    assert payload["rules"] == ["r_user_scope"]


# ═══════════════════════════════════════════════════════════
# 变异装置（R5）—— `python scripts/mutate.py tests/test_rls_api.py`
#
# 设计稿 §9.5 的 7 条。每条都声明了 red node：红了**还得是这条**，
# 否则「删掉 A 之后 B 恰好也红」会被读成这条有效。
#
# ⚠️ 这里的 MUTATIONS 是**字面量**（`scripts/mutate.py` 用 AST 抠，⛔ 不能 f-string/拼接）。
# ⚠️ red node 指向别的判据文件时，装置会去跑**那份文件**（不是本文件）——这是设计行为。
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("R1 管线注入了但不用（执行未过滤的 SQL）",
     "src/octoever/api/pipeline.py",
     "        if _rls.applied:\n            rls_exec_sql = _rls.sql\n",
     "        if False:\n            rls_exec_sql = _rls.sql\n",
     "tests/test_rls_pipeline.py::test_injects_at_execution_but_never_caches_predicate"),

    ("R2 缺值 deny 改成放行（继续走、不生成谓词 ⇒ 看见全量）",
     "src/octoever/utils/rls_policy.py",
     ('            else:\n'
      '                msg = f"未配置数据范围（{rule.key or rule.source}），请联系管理员"\n'
      '                return _blocked(f"RLS_MISSING_ATTR:{rule.key or rule.source}", msg, "")\n'),
     ('            else:\n'
      '                continue\n'),
     "tests/test_rls_policy.py::test_on_missing_deny_blocks"),

    ("R3 只往根 Select 注入（子查询里的受保护表漏掉）",
     "src/octoever/validator/rls_injector.py",
     "    for node in tree.walk():\n        if not isinstance(node, exp.Select):\n            continue\n",
     "    for node in [tree]:\n        if not isinstance(node, exp.Select):\n            continue\n",
     "tests/test_rls_injector.py::test_shape_4_subquery_filtered_inside_not_outside"),

    ("R4 去掉覆盖率校验（逃出识别的表静默不过滤）",
     "src/octoever/validator/rls_injector.py",
     "            missed.append(table.name)\n",
     "            pass\n",
     "tests/test_rls_injector.py::test_coverage_scan_rejects_table_that_escaped_injection"),

    ("R5 缓存里落注入后的 SQL（A 的辖区条件进了共享库）",
     "src/octoever/api/pipeline.py",
     "            await cache.store(effective_question, gen_result.sql)\n",
     "            await cache.store(effective_question, rls_exec_sql)\n",
     "tests/test_rls_pipeline.py::test_injects_at_execution_but_never_caches_predicate"),

    ("R6 解析失败回落成「不过滤」",
     "src/octoever/utils/rls_policy.py",
     '        return _blocked(ERR_PARSE, f"SQL 无法解析，无法确认是否引用受保护表: {err}", sql)\n',
     "        return ApplyResult(sql=sql)\n",
     "tests/test_rls_policy.py::test_parse_failure_with_rules_blocks"),

    ("R8 /execute 不传判形状的原文（判成假「有过滤」⇒ 防护永不生效）",
     "src/octoever/api/routes_query.py",
     "    result = await executor.execute_async(exec_sql, guard_sql=req.sql)",
     "    result = await executor.execute_async(exec_sql)",
     "tests/test_rls_api.py::test_execute_injects_and_returns_executed_sql"),

    ("R9 /schema/profile 不传判形状的原文（同上）",
     "src/octoever/api/routes_query.py",
     "        agg_res = executor.execute(agg_sql, guard_sql=_agg_sql_shape)",
     "        agg_res = executor.execute(agg_sql)",
     "tests/test_rls_api.py::test_schema_profile_count_is_filtered"),

    ("R7 /execute 少接一处（跑原始 SQL）",
     "src/octoever/api/routes_query.py",
     "    exec_sql = _rls.sql if _rls.applied else req.sql\n",
     "    exec_sql = req.sql\n",
     "tests/test_rls_api.py::test_execute_injects_and_returns_executed_sql"),
]
