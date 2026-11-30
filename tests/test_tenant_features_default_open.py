"""🔴 R7 —— 全案唯一的致命失败模式：**缺键必须 = 开**。

存量租户的 `tenants.features` 读出来是 `{}`（列刚加、值是 NULL）。若判定写成
「缺键 = 关」，升级上线的那一瞬间**所有客户的三个模块会一起消失**，
且没有任何报错 —— 看起来就像系统坏了。

所以这里把「缺」的每一种形态都钉死：NULL / 空 dict / 缺列 / 查库炸 / 未知模块名。
"""

from __future__ import annotations

import pytest

from octoever.cost.store import MODULE_TYPES
from octoever.utils import tenant_features as tf


@pytest.fixture(autouse=True)
def _clear_features_cache():
    """进程内缓存跨测试存活（模块级 dict），不清会让上一个用例的租户状态漏进来。"""
    tf._features_cache.clear()
    yield
    tf._features_cache.clear()


def test_default_features_is_all_open():
    assert set(tf.DEFAULT_FEATURES) == set(MODULE_TYPES)
    assert all(tf.DEFAULT_FEATURES.values())


def test_features_of_none_and_empty_are_all_open():
    for raw in (None, {}, {"unknown_key": True}):
        out = tf.features_of(raw)
        for mod in MODULE_TYPES:
            assert out[mod] is True, f"features_of({raw!r}) 把 {mod} 判成了关"


def test_features_of_partial_dict_only_overrides_given_keys():
    """只关爬虫，另外两个**不受影响** —— A 键的取值不该被 B 键的存在放大。"""
    out = tf.features_of({"crawl": False})
    assert out["crawl"] is False
    assert out["nl2sql"] is True
    assert out["extraction"] is True


def test_features_of_normalizes_truthy_and_unknown_keys():
    out = tf.features_of({"crawl": 0, "nl2sql": 1, "future_module": False})
    assert out["crawl"] is False
    assert out["nl2sql"] is True
    assert out["future_module"] is False  # 未知键原样保留（前向兼容）
    assert out["extraction"] is True      # 没提到的仍然开


def test_is_enabled_unknown_module_falls_open():
    """未知模块名回落「开」：判定不了就不该拦。"""
    assert tf.is_enabled("t_unknown_mod", "no_such_module") is True


def test_report_modules_ok_investigation_only(monkeypatch):
    """只开研判时，报告模板的 nl2sql 依赖视为已满足。"""
    monkeypatch.setattr(tf, "get_features", lambda _t: {
        "agent": False, "investigation": True, "nl2sql": False})
    assert tf.report_modules_ok("t", ("nl2sql",))
    monkeypatch.setattr(tf, "get_features", lambda _t: {
        "agent": False, "investigation": False, "nl2sql": False})
    assert not tf.report_modules_ok("t", ("nl2sql",))


def test_load_failure_falls_open(monkeypatch):
    """查库炸了（缺列/连不上/租户不存在）⇒ 全开，绝不整片关掉客户。

    注意打桩点是**库读取**而不是 `_load_features`：兜底 try/except 在 `_load_features`
    **内部**，把它整个换掉等于绕过了要验的那段。
    """
    import octoever.utils.tenant_store as _ts

    def _boom():
        raise RuntimeError("模拟 meta 库不可用")

    monkeypatch.setattr(_ts, "get_tenant_store", _boom)
    tf.invalidate_features("t_boom")
    try:
        out = tf.get_features("t_boom")
        assert all(out.get(m) is True for m in MODULE_TYPES)
    finally:
        tf.invalidate_features("t_boom")


def test_tenant_store_real_row_without_features(monkeypatch):
    """真走一遍 store：库里的行 features 为空 ⇒ 业务模块全可用（缺键=开）。"""
    from octoever.utils.tenant_store import get_tenant_store

    store = get_tenant_store()
    store.create("t_r7", "R7 空间", "存量租户模拟")
    tf.invalidate_features("t_r7")
    t = store.get("t_r7")
    assert t is not None
    assert tf.features_of(t.features) == {m: True for m in MODULE_TYPES}
    assert all(tf.is_enabled("t_r7", m) for m in MODULE_TYPES)


def test_tenant_store_update_is_keywise_merge():
    """🔴 PUT 是**按键合并**，不是整体替换。

    整体替换 + 缺键=开 会组合出一个极坏的语义：管理员想「关掉爬虫」，
    结果传了 {"crawl": False} 反而把另外两个模块**打开**（因为它们不在 payload 里，
    被当成「没配置」⇒ 回落开）。这条断言就是钉住这个组合。
    """
    from octoever.utils.tenant_store import get_tenant_store

    store = get_tenant_store()
    store.create("t_merge", "合并语义", "")
    store.update("t_merge", features={"extraction": False, "nl2sql": False})
    tf.invalidate_features("t_merge")
    assert tf.get_features("t_merge")["extraction"] is False

    # 只关爬虫 —— 已经关掉的两个**必须保持关着**
    store.update("t_merge", features={"crawl": False})
    tf.invalidate_features("t_merge")
    got = tf.get_features("t_merge")
    assert got["crawl"] is False
    assert got["extraction"] is False, "按键合并被写成了整体替换：extraction 被悄悄打开了"
    assert got["nl2sql"] is False


def test_cache_is_used_then_invalidated():
    """缓存确实生效（热路径不多打 DB），且 invalidate 后立刻读到新值。"""
    from octoever.utils.tenant_store import get_tenant_store

    store = get_tenant_store()
    store.create("t_cache", "缓存", "")
    tf.invalidate_features("t_cache")
    assert tf.is_enabled("t_cache", "crawl") is True

    store.update("t_cache", features={"crawl": False})
    # 不失效：仍读旧值（这是**有意的**，TTL 之前就该是旧值；换副本时正是这个行为）
    assert tf.is_enabled("t_cache", "crawl") is True, "缓存没生效，每个请求都在查库"

    tf.invalidate_features("t_cache")
    assert tf.is_enabled("t_cache", "crawl") is False, "invalidate 之后没读到新值"
