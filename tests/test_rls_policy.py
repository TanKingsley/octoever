"""RLS 策略存储 / 解析单测 —— 设计稿 `docs/archive/rls-design.md` §9.2。

判据重点在**失败语义**上：文件不存在 ≠ 文件损坏，取值解析为空 ≠ 全量。
这些区分一旦糊掉，越权是静默的。
"""

from __future__ import annotations

import json
import os
import time

import pytest

from octoever.utils.rls_policy import (
    RLS_MAX_VALUES,
    ApplyResult,
    RlsConfigError,
    RlsPolicy,
    RlsPolicyStore,
    apply_rls,
    resolve,
)


def _policy(**over) -> dict:
    base = {
        "version": 1,
        "enabled": True,
        "admin_bypass_roles": ["super_admin"],
        "user_attrs": {"zhangsan": {"region": ["330100"]}, "lisi": {"region": ["330200"]}},
        "rules": [{
            "id": "r_region", "enabled": True, "datasource": "ds1",
            "db": "", "table": "case_info", "column": "region_code",
            "op": "in", "source": "user_attr", "key": "region", "on_missing": "deny",
        }],
    }
    base.update(over)
    return base


def _store(tmp_path, data=None) -> RlsPolicyStore:
    path = tmp_path / "rls_policies.json"
    if data is not None:
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return RlsPolicyStore(tenant_id="t1", path=path)


def _apply(store, sql="SELECT * FROM case_info", **kw):
    kw.setdefault("username", "zhangsan")
    kw.setdefault("role", "analyst")
    kw.setdefault("datasource_id", "ds1")
    return apply_rls(sql, tenant_id="t1", store=store, **kw)


# ------------------------------------------------------------ 存在性三态


def test_missing_file_is_empty_and_passes_through(tmp_path):
    store = _store(tmp_path)
    policy = store.load()
    assert policy.enabled is False and not policy.is_broken
    res = _apply(store)
    assert res.ok and res.sql == "SELECT * FROM case_info" and res.applied == 0


def test_broken_json_blocks_everything(tmp_path):
    path = tmp_path / "rls_policies.json"
    path.write_text("{not json", encoding="utf-8")
    store = RlsPolicyStore(tenant_id="t1", path=path)
    assert store.load().is_broken
    res = _apply(store)
    assert res.blocked and res.code == "RLS_CONFIG_BROKEN"


def test_disabled_policy_passes_through(tmp_path):
    store = _store(tmp_path, _policy(enabled=False))
    assert _apply(store).sql == "SELECT * FROM case_info"


# ------------------------------------------------------------ 五种 source


@pytest.mark.parametrize("source,expected", [
    ("user", "'zhangsan'"),
    ("role", "'analyst'"),
    ("tenant", "'t1'"),
])
def test_sources_user_role_tenant(tmp_path, source, expected):
    rule = _policy()["rules"][0]
    rule.update({"source": source, "key": ""})
    store = _store(tmp_path, _policy(rules=[rule]))
    res = _apply(store)
    assert res.ok and res.applied == 1, res.blocked
    assert expected in res.sql


def test_source_user_attr(tmp_path):
    store = _store(tmp_path, _policy())
    res = _apply(store)
    assert res.applied == 1 and "'330100'" in res.sql


def test_source_literal(tmp_path):
    rule = _policy()["rules"][0]
    rule.update({"source": "literal", "key": "", "values": ["a", "b"]})
    store = _store(tmp_path, _policy(rules=[rule]))
    res = _apply(store)
    assert res.ok and "'a'" in res.sql and "'b'" in res.sql


# ------------------------------------------------------------ 空值两档


def test_on_missing_deny_blocks(tmp_path):
    store = _store(tmp_path, _policy())
    res = _apply(store, username="wangwu")          # 没有 region 属性
    assert res.blocked
    assert res.code == "RLS_MISSING_ATTR:region"
    assert "region" in res.blocked


def test_on_missing_empty_injects_false(tmp_path):
    rule = _policy()["rules"][0]
    rule["on_missing"] = "empty"
    store = _store(tmp_path, _policy(rules=[rule]))
    res = _apply(store, username="wangwu")
    assert res.ok and res.applied == 1
    assert "FALSE" in res.sql.upper() or "1 = 0" in res.sql


def test_rule_for_absent_table_does_not_block(tmp_path):
    """规则命中的表没被 SQL 引用 ⇒ 不参与，也不因它 on_missing 拒绝。"""
    store = _store(tmp_path, _policy())
    res = _apply(store, sql="SELECT * FROM other", username="wangwu")
    assert res.ok and res.applied == 0 and res.sql == "SELECT * FROM other"


# ------------------------------------------------------------ 数据源 / 角色


def test_datasource_mismatch_skips_rule(tmp_path):
    store = _store(tmp_path, _policy())
    res = _apply(store, datasource_id="ds_other")
    assert res.ok and res.applied == 0 and res.sql == "SELECT * FROM case_info"


def test_wildcard_datasource_applies(tmp_path):
    rule = _policy()["rules"][0]
    rule["datasource"] = "*"
    store = _store(tmp_path, _policy(rules=[rule]))
    assert _apply(store, datasource_id="whatever").applied == 1


def test_admin_bypass_whitelist_only(tmp_path):
    store = _store(tmp_path, _policy())
    res = _apply(store, role="super_admin")
    assert res.ok and res.bypassed and res.applied == 0 and "region_code" not in res.sql
    assert not _apply(store, role="admin").bypassed      # 租户管理员**不**在白名单里


# ------------------------------------------------------------ 解析失败


def test_parse_failure_with_rules_blocks(tmp_path):
    store = _store(tmp_path, _policy())
    res = _apply(store, sql="SELECT * FROM ((( case_info")
    assert res.blocked and res.code == "RLS_PARSE_FAILED"


def test_parse_failure_without_rules_passes(tmp_path):
    store = _store(tmp_path, _policy(enabled=False))
    sql = "SELECT * FROM ((("
    res = _apply(store, sql=sql)
    assert res.ok and res.sql == sql


# ------------------------------------------------------------ 加载校验


@pytest.mark.parametrize("mutate,needle", [
    (lambda p: p["rules"][0].update({"op": "regex"}), "op"),
    (lambda p: p["rules"][0].update({"datasource": ""}), "datasource"),
    (lambda p: p["rules"].append(dict(p["rules"][0])), "重复"),
    (lambda p: p["rules"][0].update({"source": "user_attr", "key": ""}), "key"),
    (lambda p: p["rules"][0].update({"source": "literal", "values": []}), "values"),
    (lambda p: p["rules"][0].update({"values": ["x"] * (RLS_MAX_VALUES + 1)}), str(RLS_MAX_VALUES)),
    (lambda p: p.update({"version": 99}), "version"),
])
def test_invalid_policy_is_broken(tmp_path, mutate, needle):
    data = _policy()
    mutate(data)
    store = _store(tmp_path, data)
    policy = store.load()
    assert policy.is_broken, policy
    assert needle in policy.broken_reason
    assert _apply(store).code == "RLS_CONFIG_BROKEN"


def test_rule_without_id_rejected():
    data = _policy()
    del data["rules"][0]["id"]
    with pytest.raises(RlsConfigError):
        RlsPolicy.from_dict(data)


# ------------------------------------------------------------ 热重载


def test_mtime_reload(tmp_path):
    store = _store(tmp_path, _policy())
    assert _apply(store).applied == 1

    data = _policy()
    data["rules"][0].update({"source": "literal", "key": "", "values": ["999"]})
    store.path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    time.sleep(0.01)
    res = _apply(store)
    assert res.applied == 1 and "'999'" in res.sql


def test_same_size_and_frozen_mtime_still_detected(tmp_path):
    """原子写会换 inode ⇒ 即便「长度相同 + mtime 被按回原值」也要读到新策略。

    只比 `(mtime, size)` 的实现在这个用例上会静默吃旧策略（管理员改了规则却不生效）。
    """
    from octoever.utils.atomic_write import atomic_write_json

    store = _store(tmp_path, _policy())
    assert _apply(store).applied == 1
    before = store.path.stat()

    data = _policy()
    data["user_attrs"]["zhangsan"] = {"region": ["330200"]}     # 等长替换
    assert len(json.dumps(data, ensure_ascii=False)) == len(
        json.dumps(_policy(), ensure_ascii=False))
    atomic_write_json(store.path, data, indent=None)     # 与初始文件同一缩进 ⇒ 长度真相等
    os.utime(store.path, ns=(before.st_atime_ns, before.st_mtime_ns))   # 抹掉 mtime 差异
    after = store.path.stat()
    assert (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns)

    res = _apply(store)
    assert "'330200'" in res.sql
    assert "'330100'" not in res.sql


def test_save_rejects_invalid_and_does_not_write(tmp_path):
    store = _store(tmp_path)
    policy = RlsPolicy.from_dict(_policy())
    policy.rules[0].op = "bogus"
    with pytest.raises(RlsConfigError):
        store.save(policy)
    assert not store.path.exists()


def test_save_then_load_roundtrip(tmp_path):
    store = _store(tmp_path)
    policy = RlsPolicy.from_dict(_policy())
    store.save(policy, by="admin")
    assert store.path.exists()
    reloaded = RlsPolicyStore(tenant_id="t1", path=store.path).load()
    assert reloaded.enabled and reloaded.updated_by == "admin"
    assert reloaded.rules[0].id == "r_region"


# ------------------------------------------------------------ resolve 直测


def test_resolve_returns_apply_result_on_missing():
    policy = RlsPolicy.from_dict(_policy())
    out = resolve(policy, username="wangwu", role="analyst", tenant_id="t1",
                  datasource_id="ds1", refs=[("", "case_info")])
    assert isinstance(out, ApplyResult) and out.code.startswith("RLS_MISSING_ATTR")


def test_get_store_singleton(tmp_path, monkeypatch):
    from octoever.utils import rls_policy as mod

    monkeypatch.setattr(mod, "_stores", {})
    assert mod.get_rls_store("x") is mod.get_rls_store("x")
    assert mod.get_rls_store("x") is not mod.get_rls_store("y")


def test_broken_policy_does_not_leak_old_rules(tmp_path):
    """文件从「好」变「坏」：必须立刻拒绝，⛔ 不是继续吃上一份策略。"""
    store = _store(tmp_path, _policy())
    assert _apply(store).applied == 1
    os.utime(store.path, None)
    store.path.write_text("[]", encoding="utf-8")
    assert _apply(store).code == "RLS_CONFIG_BROKEN"
