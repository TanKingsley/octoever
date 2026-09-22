"""② 的存储层：签发 / 查 / 吊销 / 节流。

重点钉死三件事：
1. **明文只在返回值里存在一次**，库里任何列都不许出现它；
2. `revoke` 幂等（二次返回 False，且**不覆盖**原吊销人/时间）；
3. `list` 永不返回 `key_hash`。
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta

import pytest

from octoever.auth.api_key_store import (
    API_KEY_PREFIX,
    TOUCH_INTERVAL,
    get_api_key_store,
)


@pytest.fixture
def store():
    return get_api_key_store()


def _mk(store, **kw):
    kw.setdefault("username", "ak_user")
    kw.setdefault("tenant_id", "default")
    kw.setdefault("name", "测试密钥")
    return store.generate(**kw)


def test_plaintext_shape_and_hash(store):
    """明文以 oct_ 开头；库里存的是它的 sha256；key_prefix 是前 12 位。"""
    row, plain = _mk(store)
    assert plain.startswith(API_KEY_PREFIX), f"前缀不对：{plain[:8]}"
    assert row["key_hash"] == hashlib.sha256(plain.encode()).hexdigest()
    assert row["key_prefix"] == plain[:12]
    assert row["id"] and len(row["id"]) == 12


def test_plaintext_is_random_and_long_enough(store):
    """🔴 明文必须是**真随机**，这正是不用 bcrypt 的全部理由。

    `auth/api_key_store.py` 的选型论证是「输入是 32 字节 CSPRNG，无字典可猜，所以
    sha256 够用、bcrypt 的慢是纯开销」。这句论证**只在明文确实随机时成立** ——
    一旦退化成固定串或短随机（比如漏改的 `token_urlsafe(4)`），所有 key 就变成可枚举的，
    而 sha256 是不可逆的慢哈希**不**提供的保护。

    这条测试是那句论证的唯一守卫：它不测实现，测的是**论证的前提**。
    """
    plains = {_mk(store)[1] for _ in range(20)}
    assert len(plains) == 20, f"20 次签发里有重复明文的 —— 明文不再是随机的：{len(plains)} 个不同值"

    one = next(iter(plains))
    # token_urlsafe(32) 的 32 字节熵 → 约 43 个 URL-safe 字符
    assert len(one) >= 40, f"明文太短（{len(one)} 字符），熵不足：{one[:12]}..."


def test_plaintext_never_stored_in_any_column(store):
    """🔴 明文不得出现在行字典的任何值里（除了返回值那一次）。"""
    row, plain = _mk(store)
    for k, v in row.items():
        assert plain not in str(v), f"明文泄漏进了列 {k}"


def test_get_by_hash_roundtrip(store):
    row, plain = _mk(store, name="往返")
    h = hashlib.sha256(plain.encode()).hexdigest()
    got = store.get_by_hash(h)
    assert got is not None
    assert got["id"] == row["id"]
    assert got["name"] == "往返"


def test_get_by_hash_missing_returns_none(store):
    assert store.get_by_hash("0" * 64) is None


def test_list_strips_key_hash(store):
    """🔴 列表接口永不返回 key_hash —— 那等于把爆破靶子递出去。"""
    _mk(store, tenant_id="t_strip")
    rows = store.list("t_strip")
    assert rows, "应至少有一条"
    for r in rows:
        assert "key_hash" not in r, "list() 泄漏了 key_hash"


def test_list_filters_by_tenant(store):
    _mk(store, tenant_id="t_a", name="A")
    _mk(store, tenant_id="t_b", name="B")
    names_a = {r["name"] for r in store.list("t_a")}
    names_b = {r["name"] for r in store.list("t_b")}
    assert "A" in names_a and "B" not in names_a
    assert "B" in names_b and "A" not in names_b


def test_revoke_is_idempotent_and_preserves_first_revoker(store):
    """二次吊销返回 False，且**不覆盖**第一次的吊销人与时间。"""
    row, _ = _mk(store)
    assert store.revoke(row["id"], revoked_by="alice") is True
    first = store.get(row["id"])
    assert first["revoked_at"] is not None
    assert first["revoked_by"] == "alice"

    assert store.revoke(row["id"], revoked_by="bob") is False
    again = store.get(row["id"])
    assert again["revoked_by"] == "alice", "二次吊销覆盖了原吊销人"
    assert again["revoked_at"] == first["revoked_at"]


def test_revoke_missing_returns_false(store):
    assert store.revoke("nosuchid0000", revoked_by="x") is False


def test_revoke_all_for_user_counts_correctly(store):
    _mk(store, tenant_id="t_all", username="u1", name="1")
    _mk(store, tenant_id="t_all", username="u1", name="2")
    _mk(store, tenant_id="t_all", username="u2", name="3")
    _mk(store, tenant_id="t_other", username="u1", name="4")

    n = store.revoke_all_for_user("t_all", "u1", revoked_by="admin")
    assert n == 2, f"只应吊销本租户本人的 2 把，实得 {n}"

    # 幂等：再调一次 0 条
    assert store.revoke_all_for_user("t_all", "u1", revoked_by="admin") == 0
    # u2 与别的租户不受影响
    assert all(r["revoked_at"] is None for r in store.list("t_all") if r["username"] == "u2")
    assert all(r["revoked_at"] is None for r in store.list("t_other"))


def test_touch_only_updates_last_used_at(store):
    row, _ = _mk(store)
    before = store.get(row["id"])
    assert before["last_used_at"] is None

    ts = datetime.now()
    store.touch(row["id"], now=ts)
    after = store.get(row["id"])
    assert after["last_used_at"] is not None
    # 其余字段一动不动
    for k in ("name", "username", "tenant_id", "key_hash", "key_prefix",
              "created_at", "expires_at", "revoked_at", "revoked_by"):
        assert after[k] == before[k], f"touch 改动了 {k}"


def test_touch_swallows_failure(store, monkeypatch):
    """用量时间戳写失败**不该让请求 500** —— 它是观测数据，不是授权依据。"""
    def boom(*a, **kw):
        raise RuntimeError("模拟写库失败")

    monkeypatch.setattr("octoever.models.base.get_meta_session", boom)
    # 不抛异常即通过
    store.touch("whatever0000")


def test_touch_interval_is_five_minutes():
    """节流窗口是 5 分钟（中间件据此决定要不要写库）。"""
    assert TOUCH_INTERVAL == timedelta(minutes=5)


def test_expires_at_persisted(store):
    exp = datetime.now() + timedelta(days=30)
    row, _ = _mk(store, expires_at=exp)
    got = store.get(row["id"])
    assert got["expires_at"] is not None
    assert got["expires_at"].replace(microsecond=0) == exp.replace(microsecond=0)
