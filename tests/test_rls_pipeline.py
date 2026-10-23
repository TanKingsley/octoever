"""RLS × 管线接缝（设计稿 §6.1 / §9.3）。

这组用例测的不是注入算法（`tests/test_rls_injector.py` 已覆盖），而是**接缝位置**：

| 判据 | 打错位置会怎样 |
|---|---|
| 缓存里只存**未注入**的 SQL | 注入后移 ⇒ A 的辖区条件被存进共享缓存，B 命中后**看见 A 的数据** |
| 缓存命中路径**仍然**被过滤 | 只在 LLM 分支注入 ⇒ 命中缓存直接执行原 SQL，越权且不报错 |
| 403 发生在留痕之前 | 先写历史再拒绝 ⇒ 用户看到「查询过」但没结果，且缓存被污染 |
| 评估回放固定身份 | 回放按批次创建人的辖区过滤 ⇒ 两批数字不可比 |

复用 `test_pipeline_record_flag.py` 的脚手架（它已把 engine/executor/schema/cache/audit
全换成可观测替身），只额外把策略 store 指到 `tmp_path` —— ⛔ 绝不能让它读写真仓的 `data/`。
"""

from __future__ import annotations

import json
import types

import pytest
from fastapi import HTTPException

from tests.test_api import MOCK_SQL
from tests.test_pipeline_record_flag import TENANT, env  # noqa: F401  （fixture 复用）


def _policy() -> dict:
    return {
        "version": 1,
        "enabled": True,
        "admin_bypass_roles": ["super_admin"],
        "user_attrs": {"alice": {"uid": ["1"]}},
        "rules": [{
            "id": "r_user_scope", "datasource": "*", "db": "",
            "table": "users", "column": "id", "op": "in",
            "source": "user_attr", "key": "uid", "on_missing": "deny",
        }],
    }


@pytest.fixture
def rls(tmp_path, monkeypatch, env):  # noqa: F811
    """策略落临时目录，并让 `apply_rls` 从那里读。"""
    from octoever.utils import rls_policy as RP

    path = tmp_path / "rls_policies.json"
    path.write_text(json.dumps(_policy(), ensure_ascii=False), encoding="utf-8")
    store = RP.RlsPolicyStore(tenant_id=TENANT, path=path)
    monkeypatch.setattr(RP, "get_rls_store", lambda tenant_id="default": store)
    return types.SimpleNamespace(store=store, path=path, env=env)


async def _run(username: str, *, execute: bool = True, eval_mode: bool = False):
    from octoever.api import pipeline as P
    from octoever.api.schemas import NLQueryRequest

    return await P.run_pipeline(
        NLQueryRequest(question="查询所有用户", execute=execute), "rid-rls",
        tenant_id=TENANT, username=username, role="analyst", eval_mode=eval_mode,
    )


# ═══════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_injects_at_execution_but_never_caches_predicate(rls):
    """🔴 本批最核心的一条：**执行的 SQL ≠ 留痕的 SQL**。

    变异：把 `apply_rls` 挪到 Step 6 缓存写入之前（或把 `_rls.sql` 塞回
    `gen_result.sql`）⇒ 缓存里出现谓词，本用例红。
    """
    res = await _run("alice")

    assert res["rls_applied"] is True
    assert res["rls_rules"] == [{"rule_id": "r_user_scope", "table": "users", "column": "id"}]
    # 执行的（= 回给用户的）那份带谓词
    assert "id = '1'" in res["sql"] and res["sql"] != MOCK_SQL

    # 缓存：只许存原始 SQL
    assert len(rls.env.cache.stored) == 1, "对照组：缓存必须写了（否则这条是空断言）"
    cached_sql = rls.env.cache.stored[0][1]
    assert cached_sql == MOCK_SQL
    assert "id = '1'" not in cached_sql

    # 历史：同样只存原始 SQL
    rows = rls.env.history.list_all()
    assert len(rows) == 1, "对照组：历史必须写了"
    assert rows[0].sql == MOCK_SQL


@pytest.mark.asyncio
async def test_cached_sql_still_filtered_for_second_user(rls, monkeypatch):
    """A 先问、B 后问命中 A 的缓存 ⇒ B 的 SQL 仍必须带 **B 自己的** 谓词。

    变异：只在「LLM 生成」分支注入（`if not from_cache:` 里）⇒ 本用例红。
    """
    from octoever.api import pipeline as P

    class _HitCache:
        async def lookup(self, question):
            return types.SimpleNamespace(source="cache_direct", sql=MOCK_SQL)

        async def store(self, question, sql):  # pragma: no cover - 命中不写
            raise AssertionError("缓存命中路径不该再写缓存")

    monkeypatch.setattr(P, "get_cache", lambda *a, **k: _HitCache())

    res = await _run("alice")
    assert res["from_cache"] is True
    assert res["rls_applied"] is True
    assert "id = '1'" in res["sql"]


@pytest.mark.asyncio
async def test_missing_attr_403_before_any_trace(rls):
    """没有数据范围（`on_missing=deny`）⇒ 403，且**什么都没写**。

    变异：把 403 换成「给空结果」或把抛点挪到 Step 8 之后 ⇒ 本用例红。
    """
    with pytest.raises(HTTPException) as ei:
        await _run("bob")
    assert ei.value.status_code == 403
    assert "RLS_MISSING_ATTR:uid" in ei.value.detail

    assert rls.env.cache.stored == []
    assert rls.env.history.list_all() == []
    assert rls.env.conv.list_all() == []


@pytest.mark.asyncio
async def test_broken_policy_blocks(rls):
    rls.path.write_text("{oops", encoding="utf-8")
    rls.store.invalidate()
    with pytest.raises(HTTPException) as ei:
        await _run("alice")
    assert ei.value.status_code == 403
    assert "RLS_CONFIG_BROKEN" in ei.value.detail


@pytest.mark.asyncio
async def test_eval_mode_uses_fixed_identity(rls):
    """评估回放走 `super_admin` 固定身份 ⇒ 不过滤（否则两批数字不可比）。"""
    res = await _run("alice", eval_mode=True)
    assert res["rls_applied"] is False
    assert res["sql"] == MOCK_SQL


@pytest.mark.asyncio
async def test_no_policy_leaves_everything_alone(tmp_path, monkeypatch, env):  # noqa: F811
    """文件不存在（升级前的存量状态）⇒ 行为与今天逐字节一致。"""
    from octoever.utils import rls_policy as RP

    store = RP.RlsPolicyStore(tenant_id=TENANT, path=tmp_path / "nope.json")
    monkeypatch.setattr(RP, "get_rls_store", lambda tenant_id="default": store)

    res = await _run("alice")
    assert res["rls_applied"] is False and res["sql"] == MOCK_SQL
    assert "rls_rules" in res
