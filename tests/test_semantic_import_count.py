"""`POST /semantic/import` 的计数口径：`imported` 必须是**真实新增**，不是循环次数。

旧实现循环里无条件 `imported["terms"] += 1`：重名在 `semantic/store.py::add_term`
里被**静默跳过**（`for existing … return existing`），计数器照样 +1 ⇒ 重复导入同一个
文件时一行没进库也回「导入成功」，用户看到「导入成功但列表没变（因为本来就有）」。
与预设包那条路（`/semantic/presets/{name}`，O-7 前修过同一坑）统一口径。

三条判据（各配必红变异，见文件末 `MUTATIONS`）：
① 首次导入 ⇒ `imported` 全中、`skipped` 为 0；
② 同一个文件再导一次 ⇒ `imported` 全 0、`skipped` 全中（⛔ 别退化成"循环次数"）；
③ 懒加载的 store **首次就跳过**时也要判成"跳过" —— 长度增量判据必须先 `ensure_loaded()`，
   否则 `before` 量到的是"还没加载"的空列表，第一次跳过会假报成新增。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

JWT_SECRET = "test-secret-for-semantic-import-count-0123456789"

TERM_HEADER = ["名称", "别名", "定义", "SQL片段", "分组", "标签"]
METRIC_HEADER = ["名称", "别名", "表达式", "默认表", "默认过滤", "格式", "目标值", "分组",
                 "定义", "发布", "可见角色"]


@pytest.fixture
def client():
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore

    UserStore().create("imp_analyst", "Imp@12345", "default", role="analyst")
    tok = create_token("imp_analyst", "default", "analyst")
    return TestClient(app, headers={"Authorization": f"Bearer {tok}"})


@pytest.fixture
def store():
    """default 租户语义层单例：清空内存缓存并**标记已加载**（⛔ 别去读库）。

    标记已加载是为了让 `imported` 的数量在本文件内可预期 —— 库里可能留着别的用例
    写进去的行。判据③ 会临时把它翻回 False 来验懒加载那条。
    """
    from octoever.semantic.store import get_semantic_store

    st = get_semantic_store("default")
    st.terms, st.metrics, st.relations = [], [], []
    st.term_folders, st.metric_folders = [], []
    st._loaded = True
    yield st
    st.terms, st.metrics, st.relations = [], [], []
    st._loaded = True


def _xlsx(terms=(), metrics=()):
    """按导出件的列位造 xlsx（导入按位置回读，⛔ 别改列序）。"""
    import io

    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "术语"
    ws.append(TERM_HEADER)
    for t in terms:
        ws.append(list(t))
    ws2 = wb.create_sheet("指标")
    ws2.append(METRIC_HEADER)
    for m in metrics:
        ws2.append(list(m))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _term(name):
    return (name, "", f"{name} 的定义", "", "", "")


def _metric(name):
    return (name, "", "SUM(total_amount)", "orders", "", "", "", "营收", "", "是", "")


def _post(client, data):
    return client.post(
        "/api/v1/semantic/import",
        files={"file": ("semantic.xlsx", data,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )


def test_first_import_counts_all_as_added(client, store):
    d = _post(client, _xlsx(terms=[_term("订单量"), _term("客单价")],
                            metrics=[_metric("销售额")])).json()
    assert d["imported"] == {"terms": 2, "metrics": 1}
    assert d["skipped"] == {"terms": 0, "metrics": 0}
    assert len(store.terms) == 2 and len(store.metrics) == 1


def test_second_import_reports_skipped_not_added(client, store):
    """🔴 判据②：同一个文件再导一次，一行都进不去 ⇒ `imported` 必须全 0。

    变异：术语/指标任一处退回无条件 `+= 1` ⇒ 本条红。
    """
    data = _xlsx(terms=[_term("订单量"), _term("客单价")], metrics=[_metric("销售额")])
    _post(client, data)
    d = _post(client, data).json()
    assert d["imported"] == {"terms": 0, "metrics": 0}
    assert d["skipped"] == {"terms": 2, "metrics": 1}
    assert len(store.terms) == 2 and len(store.metrics) == 1


def test_lazy_store_does_not_miscount_first_skip_as_added(client, store):
    """🔴 判据③：懒加载的 store，第一次就是"跳过"，⛔ 别算成新增。

    变异：删掉路由里那句 `store.ensure_loaded()` ⇒ `before` 量到空列表 ⇒ 本条红。
    """
    store.add_term("已在库里的术语", definition="x")     # 写穿透到元库
    store._loaded = False                              # 模拟"进程刚起，没人读过"
    store.terms = []

    d = _post(client, _xlsx(terms=[_term("已在库里的术语")])).json()
    assert d["imported"]["terms"] == 0
    assert d["skipped"]["terms"] == 1


# 变异清单（`scripts/mutate.py` 只跑「判据自带 MUTATIONS」的文件）。
MUTATIONS = [
    ("V1 术语计数退回循环次数（重复导入报「已导入」，列表没变）",
     "src/octoever/api/routes_semantic.py",
     "                if len(store.terms) > before:\n"
     "                    imported[\"terms\"] += 1\n"
     "                else:\n"
     "                    skipped[\"terms\"] += 1\n",
     "                imported[\"terms\"] += 1  # 变异：退回循环次数\n",
     "tests/test_semantic_import_count.py::test_second_import_reports_skipped_not_added"),

    ("V2 指标计数退回循环次数",
     "src/octoever/api/routes_semantic.py",
     "                if len(store.metrics) > before:\n"
     "                    imported[\"metrics\"] += 1\n"
     "                else:\n"
     "                    skipped[\"metrics\"] += 1\n",
     "                imported[\"metrics\"] += 1  # 变异：退回循环次数\n",
     "tests/test_semantic_import_count.py::test_second_import_reports_skipped_not_added"),

    ("V3 去掉 ensure_loaded（懒加载时第一次「跳过」被算成新增）",
     "src/octoever/api/routes_semantic.py",
     "    store.ensure_loaded()\n"
     "    imported = {\"terms\": 0, \"metrics\": 0}\n",
     "    pass  # 变异：不预加载\n"
     "    imported = {\"terms\": 0, \"metrics\": 0}\n",
     "tests/test_semantic_import_count.py::test_lazy_store_does_not_miscount_first_skip_as_added"),
]
