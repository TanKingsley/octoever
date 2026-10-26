"""语义层「表面形式」冲突（O-10#2）。

**病**：术语和指标都靠 `name` + `aliases`（逗号串）让模型认词。两条都说自己叫「收入」，
模型不会报错，只会挑一个看起来像的 —— 返回一个「看起来对」的数。以前**零检查**。

**口径**（最小版，完整闸门是 O-7）：名字 + 每个别名 = 一个「词」，跨**术语/指标**唯一；
保存时拦**新**冲突（409 并说出撞的是谁），体检报告列**存量**冲突。

判据：
① 新建撞名 ⇒ 409，detail 说清撞的是哪条；新建不撞 ⇒ 正常创建；
② **跨实体**也拦（术语与指标共用一张占用表）；
③ 更新只改分类/定义（payload 不含 name/aliases）⇒ **不检查**，不被存量冲突卡住；
④ 更新自己的名字/别名 ⇒ 自己不算冲突（`exclude_id`）；
⑤ 体检把存量重复列成 `dup_surface`；干净时一条都没有；
⑥ `find_dup_codes` 在模型没有 `standard_code` 时恒空（字段加上后自动生效）。
"""

from __future__ import annotations

import types

import pytest
from fastapi.testclient import TestClient

from octoever.main import app
from octoever.semantic.conflicts import (
    conflict_message,
    find_all_conflicts,
    find_conflicts,
    find_dup_codes,
    split_aliases,
    surface_forms,
)

JWT_SECRET = "test-secret-for-semantic-conflicts-0123456789"
TENANT = "t-sconflict"


# ═══════════════════════════════════════════════════════════
# 纯函数
# ═══════════════════════════════════════════════════════════

def test_split_and_surface_forms():
    assert split_aliases("GMV, 成交额 ,,") == ["GMV", "成交额"]
    assert split_aliases("") == [] and split_aliases(None) == []
    # 名字与别名合并、大小写去重、保留首次出现的写法
    assert surface_forms("GMV", "gmv,成交额") == ["GMV", "成交额"]


def _fake_store(terms=(), metrics=()):
    def rows(items):
        return [types.SimpleNamespace(id=i, name=n, aliases=a) for i, n, a in items]
    return types.SimpleNamespace(terms=rows(terms), metrics=rows(metrics))


def test_find_conflicts_unit():
    st = _fake_store(terms=[("t1", "收入", "营收")], metrics=[("m1", "GMV", "成交额")])
    hits = find_conflicts(st, "销售额", "营收")
    assert [(h["form"], h["kind"], h["name"]) for h in hits] == [("营收", "term", "收入")]
    assert find_conflicts(st, "销售额", ["x"][0]) == []
    # 自己不算（更新自己的时候）
    assert find_conflicts(st, "收入", "营收", exclude_id="t1") == []
    assert "收入" in conflict_message(hits)


def test_find_all_conflicts_unit():
    st = _fake_store(terms=[("t1", "收入", "营收"), ("t2", "流水", "营收")])
    groups = find_all_conflicts(st)
    assert len(groups) == 1 and groups[0]["form"] == "营收"
    assert {e["id"] for e in groups[0]["entries"]} == {"t1", "t2"}
    assert find_all_conflicts(_fake_store(terms=[("t1", "收入", "")])) == []


def test_find_dup_codes_no_field_is_empty():
    """⑥ v1 没有 standard_code 列 ⇒ 恒空；字段加上就自动生效（用假对象验这条路径）。"""
    st = _fake_store(metrics=[("m1", "GMV", ""), ("m2", "成交额", "")])
    assert find_dup_codes(st) == []
    for m, code in zip(st.metrics, ["S01", "S01"]):
        m.standard_code = code
    groups = find_dup_codes(st)
    assert len(groups) == 1 and groups[0]["code"] == "S01"


# ═══════════════════════════════════════════════════════════
# API（保存时拦）
# ═══════════════════════════════════════════════════════════

@pytest.fixture
def client():
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore

    UserStore().create("sconf_analyst", "SConf@12345", TENANT, role="analyst")
    tok = create_token("sconf_analyst", TENANT, "analyst")
    return TestClient(app, headers={"Authorization": f"Bearer {tok}"})


@pytest.fixture
def store(client):  # noqa: ARG001 —— 先建用户，再清语义层
    from octoever.semantic.store import get_semantic_store

    st = get_semantic_store(TENANT)
    st.terms, st.metrics, st.relations = [], [], []
    st.term_folders, st.metric_folders = [], []
    st._loaded = True
    yield st
    st.terms, st.metrics, st.relations = [], [], []
    st._loaded = True


def test_create_conflict_409(client):
    assert client.post("/api/v1/semantic/terms", json={"name": "收入", "aliases": "营收"}).status_code == 200

    r = client.post("/api/v1/semantic/terms", json={"name": "流水", "aliases": "营收"})
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert "营收" in detail and "收入" in detail and "术语" in detail

    # 跨实体（②）：指标叫「收入」也不行
    r = client.post("/api/v1/semantic/metrics", json={"name": "收入", "expr": "SUM(a)"})
    assert r.status_code == 409 and "术语" in r.json()["detail"]

    # 不撞 ⇒ 正常
    assert client.post("/api/v1/semantic/terms", json={"name": "客单价"}).status_code == 200


def test_update_own_alias_ok_and_untouched_payload_skips_check(client, store):
    assert client.post("/api/v1/semantic/terms",
                       json={"name": "收入", "aliases": "营收"}).status_code == 200
    tid = store.terms[0].id

    # ④ 更新自己（名字/别名原样提交）⇒ 不算冲突
    r = client.put(f"/api/v1/semantic/terms/{tid}", json={"name": "收入", "aliases": "营收"})
    assert r.status_code == 200

    # ③ 存量冲突（绕开 API 直接写，模拟老数据）
    store.add_term("流水", aliases="营收")
    legacy = [t for t in store.terms if t.name == "流水"][0]
    # 只改分类（前端「批量移动」走的这条）⇒ 不该被历史冲突卡住
    r = client.put(f"/api/v1/semantic/terms/{legacy.id}", json={"category": "资金"})
    assert r.status_code == 200, r.text
    # 一旦动到别名 ⇒ 才拦
    r = client.put(f"/api/v1/semantic/terms/{legacy.id}", json={"aliases": "营收,流水"})
    assert r.status_code == 409


def test_lint_reports_existing_duplicates(client, store):
    store.add_term("收入", aliases="营收")
    store.add_metric("流水", expr="SUM(x)", aliases="营收", published=True)
    store._loaded = True

    r = client.get("/api/v1/semantic/lint")
    assert r.status_code == 200
    dups = [i for i in r.json()["items"] if i["code"] == "dup_surface"]
    assert len(dups) == 1
    assert "营收" in dups[0]["message"] and "收入" in dups[0]["message"]
    assert dups[0]["level"] == "warn", "体检只报告，⛔ 不许升级成 error"


# ═══════════════════════════════════════════════════════════
# 变异清单
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("B1 保存时不查冲突（撞名照进库，模型无法分辨该用哪个口径）",
     "src/octoever/api/routes_semantic.py",
     "    _reject_conflict(_store, req.name, req.aliases)\n"
     "    t = _store.add_term(",
     "    pass  # 变异：不查冲突\n"
     "    t = _store.add_term(",
     "tests/test_semantic_conflicts.py::test_create_conflict_409"),

    ("B2 更新时也不看改的是哪个字段（批量移动分类被历史冲突卡死）",
     "src/octoever/api/routes_semantic.py",
     "    if \"name\" in _payload or \"aliases\" in _payload:\n"
     "        # 只改了一半也要拿两边的值拼出最终形状再判（PUT 里 name 缺省 = 沿用旧的）\n",
     "    if True:  # 变异：任何更新都查\n"
     "        # 只改了一半也要拿两边的值拼出最终形状再判（PUT 里 name 缺省 = 沿用旧的）\n",
     "tests/test_semantic_conflicts.py::test_update_own_alias_ok_and_untouched_payload_skips_check"),

    ("B3 体检不报存量重复（新冲突拦住了，老数据永远没人知道）",
     "src/octoever/api/routes_semantic.py",
     "    for group in find_all_conflicts(store):\n",
     "    for group in []:  # 变异：不报存量\n",
     "tests/test_semantic_conflicts.py::test_lint_reports_existing_duplicates"),
]
