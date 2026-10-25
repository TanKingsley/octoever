"""SDK 客户端（`sdk/octoever_sdk`）—— 指标服务入口 + API Key 头。

判据只有三条（其余是推论）：

1. 🔴 `api_key=` 走 `X-API-Key`，`token=` 仍走 `Authorization: Bearer`
   —— 两条凭据在同一份 Session 上不能互相覆盖。
2. 🔴 `metrics.list/query` 的路径与载荷与服务端契约一致
   （列表 = 无尾斜杠的集合路径，取数 = `/query` + `{"metric": ...}`）。
3. ⛔ 指标入口**没有**「传 SQL」的方法 —— 口径由服务端语义层生成，
   开一个 `sql=` 口子等于绕过 RLS / 成本防护 / 出口脱敏三条治理。

⚠️ 本文件用 `Client._s` 的**实例方法替换**造替身，不发任何真实请求。
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

# 仓库根 /sdk 不在安装路径上（CI 只跑 `pytest tests/`），手动挂进去
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sdk"))

from octoever_sdk import Client  # noqa: E402


def _resp(payload):
    return SimpleNamespace(status_code=200, json=lambda: payload)


class _Spy:
    def __init__(self):
        self.gets: list[tuple[str, dict]] = []
        self.posts: list[tuple[str, dict]] = []


@pytest.fixture
def spy(monkeypatch):
    state = _Spy()
    client = Client("http://srv:8000/", api_key="oct_abc")

    def _get(url, **kw):
        state.gets.append((url, kw))
        return _resp({"metrics": [], "count": 0})

    def _post(url, **kw):
        state.posts.append((url, kw))
        return _resp({"executed": True})

    monkeypatch.setattr(client._s, "get", _get)
    monkeypatch.setattr(client._s, "post", _post)
    return client, state


class TestCredentials:
    def test_api_key_goes_to_x_api_key(self):
        """变异：`self._s.headers["X-API-Key"] = api_key` → `["Api-Key"]` ⇒ 本条红。"""
        c = Client("http://srv:8000", api_key="oct_abc")
        assert c._s.headers["X-API-Key"] == "oct_abc"
        assert "Authorization" not in c._s.headers

    def test_token_still_uses_bearer(self):
        """既有用法不能被 API Key 顶掉。"""
        c = Client("http://srv:8000", token="jwt-xyz")
        assert c._s.headers["Authorization"] == "Bearer jwt-xyz"
        assert "X-API-Key" not in c._s.headers

    def test_base_url_trailing_slash_stripped(self, spy):
        c, _ = spy
        assert c.base_url == "http://srv:8000"


class TestMetrics:
    def test_list_hits_collection_path_with_params(self, spy):
        """列表走**无尾斜杠**的集合路径（服务端 scope 映射就按这个前缀匹配）。

        变异：`"/api/v1/metrics"` → `"/api/v1/metric/"` ⇒ 本条红。
        """
        c, state = spy
        body = c.metrics.list(q="gmv", category="销售")
        url, kw = state.gets[0]
        assert url == "http://srv:8000/api/v1/metrics"
        assert kw["params"] == {"q": "gmv", "category": "销售"}
        assert body == {"metrics": [], "count": 0}

    def test_list_omits_empty_params(self, spy):
        """空过滤条件不发（服务端默认返回全量可见）。

        变异：去掉 `if v` 的过滤 ⇒ 本条红。
        """
        c, state = spy
        c.metrics.list()
        assert state.gets[0][1]["params"] == {}

    def test_query_posts_metric_and_kwargs(self, spy):
        """取数载荷 = `{"metric": ..., **kwargs}`（服务端 Pydantic 模型同名）。

        变异：`json={"metric": metric, **kwargs}` → `json=dict(kwargs)` ⇒ 本条红。
        """
        c, state = spy
        c.metrics.query("m1", dimensions=["region"],
                        time_range={"field": "order_date",
                                    "start": "2026-10-01", "end": "2026-10-25"},
                        limit=10)
        url, kw = state.posts[0]
        assert url == "http://srv:8000/api/v1/metrics/query"
        assert kw["json"] == {
            "metric": "m1", "dimensions": ["region"],
            "time_range": {"field": "order_date",
                           "start": "2026-10-01", "end": "2026-10-25"},
            "limit": 10,
        }

    def test_no_sql_entrypoint(self):
        """⛔ 指标入口不提供「传 SQL」的方法（否则三条治理全绕）。

        这是结构判据：只要有人往 `_Metrics` 上挂 `sql=` / `execute=` 就红。
        """
        c = Client("http://srv:8000", api_key="oct_abc")
        assert not hasattr(c.metrics, "sql")
        assert not hasattr(c.metrics, "execute")
        assert not hasattr(c.metrics, "execute_sql")


class TestAssets:
    """资源目录 SDK（批 1-4 v1.2）。⚠️ 服务端那条路径**只认 API Key**。"""

    def test_list_hits_assets_collection_path(self, spy):
        """走**无尾斜杠**的集合路径（服务端 `_PATH_RULES` 就按这个前缀匹配）。

        变异：`"/api/v1/assets"` → `"/api/v1/asset/"` ⇒ 本条红。
        """
        c, state = spy
        c.assets.list(q="orders", status="missing")
        url, kw = state.gets[0]
        assert url == "http://srv:8000/api/v1/assets"
        assert kw["params"] == {"q": "orders", "status": "missing"}

    def test_list_omits_default_limit(self, spy):
        """默认 `limit=200` / `offset=0` 不发 —— 与服务端默认一致，别每次带两个恒定参数。"""
        c, state = spy
        c.assets.list()
        assert state.gets[0][1]["params"] == {}
        c.assets.list(limit=50, offset=10)
        assert state.gets[1][1]["params"] == {"limit": 50, "offset": 10}

    def test_lineage_passes_direction_and_depth(self, spy):
        """血缘必须把 `direction` 传下去 —— 服务端默认 `up`，少了它「下游」永远查不到。

        变异：`params={"direction": direction, ...}` → `params={"depth": depth}` ⇒ 本条红。
        """
        c, state = spy
        c.assets.lineage("a1", direction="down", depth=5)
        url, kw = state.gets[0]
        assert url == "http://srv:8000/api/v1/assets/a1/lineage"
        assert kw["params"] == {"direction": "down", "depth": 5}


# ═══════════════════════════════════════════════════════════
# 变异（`scripts/mutate.py` 用 AST 抠，⛔ 不能 f-string/拼接）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("K1 API Key 头名字写错",
     "sdk/octoever_sdk/client.py",
     "            self._s.headers[\"X-API-Key\"] = api_key\n",
     "            self._s.headers[\"Api-Key\"] = api_key\n",
     "tests/test_sdk_client.py::TestCredentials::test_api_key_goes_to_x_api_key"),

    ("K2 列表路径写错（拼成单数/带尾斜杠）",
     "sdk/octoever_sdk/client.py",
     "        return self._c._get(\"/api/v1/metrics\", params=params).json()\n",
     "        return self._c._get(\"/api/v1/metric/\", params=params).json()\n",
     "tests/test_sdk_client.py::TestMetrics::test_list_hits_collection_path_with_params"),

    ("K3 空过滤条件也发出去",
     "sdk/octoever_sdk/client.py",
     "        params = {k: v for k, v in ((\"q\", q), (\"category\", category)) if v}\n",
     "        params = {k: v for k, v in ((\"q\", q), (\"category\", category))}\n",
     "tests/test_sdk_client.py::TestMetrics::test_list_omits_empty_params"),

    ("K4 取数载荷丢掉指标名",
     "sdk/octoever_sdk/client.py",
     "                             json={\"metric\": metric, **kwargs}).json()\n",
     "                             json=dict(kwargs)).json()\n",
     "tests/test_sdk_client.py::TestMetrics::test_query_posts_metric_and_kwargs"),

    # ── 资源目录（批 1-4 v1.2）──
    ("K5 资产列表路径写错（拼成单数/带尾斜杠）⇒ 服务端 `_PATH_RULES` 前缀匹配不上",
     "sdk/octoever_sdk/client.py",
     '        return self._c._get("/api/v1/assets", params=params).json()\n',
     '        return self._c._get("/api/v1/asset/", params=params).json()\n',
     "tests/test_sdk_client.py::TestAssets::test_list_hits_assets_collection_path"),

    ("K6 默认 limit/offset 也发出去 ⇒ 与服务端默认值重复传，日志里看不出调用方到底改没改",
     "sdk/octoever_sdk/client.py",
     "        if limit != 200:\n",
     "        if True:  # 变异：默认值也发\n",
     "tests/test_sdk_client.py::TestAssets::test_list_omits_default_limit"),

    ("K7 血缘丢掉 `direction` ⇒ 服务端默认 `up`，「下游」永远查不到（看着像没有下游）",
     "sdk/octoever_sdk/client.py",
     '                            params={"direction": direction, "depth": depth}).json()\n',
     '                            params={"depth": depth}).json()\n',
     "tests/test_sdk_client.py::TestAssets::test_lineage_passes_direction_and_depth"),
]
