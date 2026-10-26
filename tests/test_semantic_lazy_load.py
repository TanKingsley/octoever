"""语义层 store 的**懒加载**面：只创建、未加载的实例不许被当成「没有数据」。

背景（用户报的现场）：admin 打开「语义层配置」，语义包显示已装（公安），
但下方**分组目录一片空白**，也没有任何报错。根因是 `get_semantic_store()` 只创建/取缓存
实例，而 `SemanticStore.terms` 是普通属性、不是 property ⇒ 不显式 `ensure_loaded()`
就原样返回 `[]`。**"有时候"的来源**：`GET /skill-packs` 里的 `count_by_pack()` 会顺带把
同一个实例加载好 ⇒ 首开空、再开有。

判据（各配一条必红变异）：
- `GET /semantic` 在**冷缓存**（`_stores` 清空）下必须带回库里的术语与分类；
- `GET /semantic/export` 在冷缓存下必须导出**有行**的工作簿（⛔ 不是只有表头、还 200）。
"""

from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

JWT_SECRET = "test-secret-for-semantic-lazy-load-0123456789"
BASE = "/api/v1"


@pytest.fixture
def client():
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore

    UserStore().create("lazy_analyst", "Lazy@12345", "default", role="analyst")
    tok = create_token("lazy_analyst", "default", "analyst")
    return TestClient(app, headers={"Authorization": f"Bearer {tok}"})


def _cold() -> None:
    """清掉进程内 store 缓存 = 模拟「进程刚起来 / 这个空间还没人碰过语义层」。"""
    from octoever.semantic.store import _stores

    _stores.clear()


def _seed_term(client, name: str, category: str) -> None:
    # review 开关不写键 = 关（默认）⇒ 保存直接落正式表
    r = client.post(f"{BASE}/semantic/terms", json={"name": name, "category": category})
    assert r.status_code == 200, r.text


def test_get_semantic_loads_a_cold_store(client):
    _seed_term(client, "懒加载探针", "探针分组")
    _cold()

    d = client.get(f"{BASE}/semantic").json()
    names = {t["name"] for t in d["terms"]}
    assert "懒加载探针" in names, "GET /semantic 没 ensure_loaded ⇒ 界面分组目录/术语全空，且零报错"
    assert "探针分组" in {t.get("category") for t in d["terms"]}


def test_semantic_export_loads_a_cold_store(client):
    import openpyxl

    _seed_term(client, "导出探针", "探针分组")
    _cold()

    r = client.get(f"{BASE}/semantic/export")
    assert r.status_code == 200, r.text
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    rows = [row for row in wb["术语"].iter_rows(values_only=True) if any(v for v in row)]
    assert len(rows) >= 2, "冷缓存下导出只剩表头 ⇒ 用户拿到的是一份『空』工作簿（还 200）"


MUTATIONS = [
    ("E1 GET /semantic 不加载懒加载 store（首开弹层：分组目录 blank、0 条术语）",
     "src/octoever/api/routes_semantic.py",
     '    store.ensure_loaded()\n'
     '    return {\n'
     '        "terms": [t.to_dict() for t in store.terms],\n',
     '    return {\n'
     '        "terms": [t.to_dict() for t in store.terms],\n',
     "tests/test_semantic_lazy_load.py::test_get_semantic_loads_a_cold_store"),

    ("E2 导出不加载懒加载 store（导出一份只有表头的空工作簿，照样 200）",
     "src/octoever/api/routes_semantic.py",
     '    store.ensure_loaded()   # 漏了 ⇒ 导出一份「只有表头」的空工作簿，且照样 200\n',
     '',
     "tests/test_semantic_lazy_load.py::test_semantic_export_loads_a_cold_store"),
]
