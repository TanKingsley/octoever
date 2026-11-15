"""研判图谱自定义关系词表的 HTTP 面（`/api/v1/admin/entity-graph-vocab`）。

只要三条：

1. **超管门**：非超管 403（这是平台级词表，⛔ 不能按空间各自一套）。
2. **严格校验**：坏配置 400，且落库函数没被调用。
3. **GET 给全编辑所需元数据**：节点类型 / 可用色 / 聚合方式 / 标准 key 清单。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.entity_graph import custom_vocab
from octoever.main import app

JWT_SECRET = "test-secret-for-entity-graph-vocab-0123456789"


@pytest.fixture(autouse=True)
def _jwt(monkeypatch):
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "jwt_secret", JWT_SECRET)


def _token(role: str = "super_admin") -> str:
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore

    username = f"egv_{role}"
    UserStore().create(username, "Dummy@12345", "default", role=role)
    return create_token(username, "default", role)


def _client(token: str) -> TestClient:
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def _spec(**over) -> dict:
    base = {"key": "co_offender", "label": "同案犯", "sources": ["suspect"],
            "targets": ["suspect"], "directed": False,
            "attrs": {"cnt": "sum"}, "token": "amber"}
    base.update(over)
    return base


def test_非超管被拒():
    r = _client(_token("analyst")).get("/api/v1/admin/entity-graph-vocab")
    assert r.status_code == 403


def test_GET_下发编辑元数据(monkeypatch):
    monkeypatch.setattr(custom_vocab, "load", lambda: [_spec()])
    r = _client(_token()).get("/api/v1/admin/entity-graph-vocab")
    assert r.status_code == 200
    body = r.json()
    assert body["kinds"] == [_spec()]
    assert "suspect" in {n["key"] for n in body["node_types"]}
    assert "amber" in body["tokens"]
    assert "sum" in body["attr_modes"]
    assert "calls" in body["standard_keys"] and "custom" not in body["standard_keys"]


def _validating_save(calls: list):
    def _save(payload):
        kinds = custom_vocab.normalize(payload)   # 先校验；不合法 ⇒ 抛 ValueError
        calls.append(payload)                       # 只有校验通过才算「要落库」
        return kinds
    return _save


def test_PUT_坏配置400且不落库(monkeypatch):
    calls: list = []
    monkeypatch.setattr(custom_vocab, "save", _validating_save(calls))

    r = _client(_token()).put("/api/v1/admin/entity-graph-vocab",
                              json={"kinds": [_spec(key="calls")]})
    assert r.status_code == 400
    assert "标准关系重名" in r.json()["detail"]
    assert calls == []


def test_PUT_合法配置落库并回归一结果(monkeypatch):
    saved: list = []
    monkeypatch.setattr(custom_vocab, "save", _validating_save(saved))
    r = _client(_token()).put("/api/v1/admin/entity-graph-vocab",
                              json={"kinds": [_spec()]})
    assert r.status_code == 200
    assert r.json()["kinds"] == [_spec()]
    assert saved and saved[0]["kinds"] == [_spec()]
