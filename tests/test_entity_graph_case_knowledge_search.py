"""S8b 案例知识检索 —— scope 固定 / 只回 active / 三态 / 出口。

这一批的四条判据：

1. 🔴 **scope 服务端固定**：检索只用本空间专用 KB，请求体传 `kb_id` 也不认；
2. 🔴 **只回 `active`**：向量库残留的 `draft` / `retired` 文档 id 一律挡掉（R4）；
3. 🔴 **三态分开**：KB 未配 / 检索异常 ⇒ `ok:false + degraded`，⛔ 画成 0 条；
4. 🔴 **关闭态不出现块**：前端先探 404 再隐藏，⛔ 显示空壳。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

LIVE_JS = (Path(__file__).resolve().parent.parent
           / "src/octoever/static/investigation-dist/packs/police/live.js")


@pytest.fixture()
def on(monkeypatch):
    from octoever.config import settings

    monkeypatch.setattr(settings, "entity_graph_case_knowledge", True, raising=False)


class _FakeStore:
    def __init__(self, rows=None) -> None:
        self.rows = rows if rows is not None else []
        self.calls: list[tuple[str, str | None, int | None]] = []

    async def test_retrieve(self, question: str, kb_id: str | None = None,
                            top_k: int | None = None):
        self.calls.append((question, kb_id, top_k))
        return self.rows


@pytest.fixture()
def store(monkeypatch):
    from octoever.entity_graph import case_knowledge as CK

    fake = _FakeStore()
    monkeypatch.setattr(CK, "_doc_store", lambda tenant_id: fake)
    return fake


def _entry(*, doc_id: str, title: str, case_ids: list[str],
           status: str = "active", tags: dict | None = None,
           cluster_id: str = "cluster:01234567"):
    """造一条条目并直接落库到目标状态（绕过审核的 DocStore 写入）。"""
    import json

    from octoever.entity_graph import case_knowledge as CK
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import EntityGraphCaseKnowledge

    draft = CK.draft_from_cluster("default", cluster_id, case_ids, username="alice")
    assert draft and draft["entry"], draft
    eid = draft["entry"]["id"]
    s = get_meta_session()
    try:
        row = s.get(EntityGraphCaseKnowledge, eid)
        row.status = status
        row.doc_id = doc_id
        row.kb_id = CK.find_kb("default") or ""
        row.tags = json.dumps(tags or {}, ensure_ascii=False)
        row.title = title
        s.commit()
    finally:
        s.close()
    return eid


def _search(**kwargs):
    from octoever.entity_graph import case_knowledge as CK

    return asyncio.run(CK.search("default", **kwargs))


def test_检索_只回active_scope固定且拼标签(on, store):
    from octoever.entity_graph import case_knowledge as CK

    kb = CK.ensure_kb("default")
    active_id = _entry(doc_id="doc-1", title="冒充客服串并组",
                       case_ids=["950100", "950101"],
                       tags={"case_l3": "电信网络诈骗"})
    _entry(doc_id="doc-2", title="还是草稿", case_ids=["950102", "950103"],
           status="draft", cluster_id="cluster:89abcdef")
    _entry(doc_id="doc-3", title="已经撤下", case_ids=["950104", "950105"],
           status="retired", cluster_id="cluster:fedcba98")
    store.rows = [
        {"doc_id": "doc-1", "text": "冒充客服 + 屏幕共享", "score": 0.91,
         "source": "vector"},
        {"doc_id": "doc-2", "text": "草稿不该出现", "score": 0.88,
         "source": "vector"},
        {"doc_id": "doc-3", "text": "已撤下不该出现", "score": 0.87,
         "source": "vector"},
        {"source": "info", "text": "检索模式: vector | 返回 3 条", "score": 1.0},
    ]
    out = _search(query="冒充客服", tags={"case_l3": "电信网络诈骗"}, top_k=5)
    assert out["ok"] is True and out["degraded"] is None
    assert [it["entry_id"] for it in out["items"]] == [active_id], \
        "🔴 只回 active：草稿/已撤下即使向量库残留也必须挡掉"
    assert store.calls[0][1] == kb, "🔴 scope 必须是本空间专用 KB"
    assert "案由：电信网络诈骗" in store.calls[0][0], (
        "标签由后端拼进查询")
    item = out["items"][0]
    assert item["source_kind"] == "cluster"
    assert item["source_case_count"] == 2
    assert item["snippet"].startswith("冒充客服")


def test_未配KB_降级且不检索(on, store):
    out = _search(query="冒充客服")
    assert out["ok"] is False and out["items"] == []
    assert out["degraded"]["reason"] == "kb_not_configured"
    assert store.calls == [], "🔴 不允许为检索建库，也不允许退到默认 KB"


def test_检索异常_如实降级(on, store):
    from octoever.entity_graph import case_knowledge as CK

    CK.ensure_kb("default")
    store.rows = [{"error": "chroma down"}]
    out = _search(query="冒充客服")
    assert out["ok"] is False and out["items"] == []
    assert out["degraded"]["reason"] == "retrieve_failed"
    assert "chroma down" in out["degraded"]["message"]


def test_空查询_拒绝且不调store(on, store):
    from octoever.entity_graph import case_knowledge as CK

    CK.ensure_kb("default")
    with pytest.raises(ValueError, match="关键词"):
        _search(query="  ")
    assert store.calls == []


def test_top_k_夹取(on, store):
    from octoever.entity_graph import case_knowledge as CK

    CK.ensure_kb("default")
    for i in range(3):
        _entry(doc_id=f"doc-{i}", title=f"组{i}", case_ids=[f"88{i}0", f"88{i}1"],
               cluster_id=f"cluster:0000000{i}")
    store.rows = [{"doc_id": f"doc-{i}", "text": "x", "score": 0.9 - i / 10,
                   "source": "vector"} for i in range(3)]
    assert len(_search(query="x", top_k=1)["items"]) == 1
    assert store.calls[-1][2] == 1
    _search(query="x", top_k=99)
    assert store.calls[-1][2] == 20, "top_k 夹到 20"


def test_前端_关闭态隐藏且三态分开():
    src = LIVE_JS.read_text("utf-8")
    assert 'id="gpKnowCard" hidden' in src, "关闭态整块隐藏"
    assert "/knowledge/entries?limit=1" in src, "先探开关"
    assert 'card.hidden = true;   // 🔴 关闭态' in src
    assert 'if (k.state === "degraded") {' in src
    assert "0 条是一个结果，不是失败" in src
    # 请求体只有关键词：⛔ 前端指定 kb_id
    assert "{ query: k.query, top_k: 5 }" in src
    assert 'kb_id: k.' not in src


def test_前端_审核入口_只列可操作_丢弃严格():
    """S8b 的审核/列表出口：后端端点早已在，屏上必须够得着。

    三条规则各配一条变异：失效条目不列、丢弃不许把 404 当成功、文档缺失要点名。
    """
    src = LIVE_JS.read_text("utf-8")
    assert 'id="gpKnowList"' in src, "审核/列表容器"
    assert "/knowledge/entries?limit=100" in src, "列表走真实端点"
    for act in ("approve", "retire", "discard", "edit"):
        assert 'data-kact="' + act + '"' in src, "列出动作：" + act
    assert 'x.status !== "retired"' in src, "🔴 失效条目屏上不列（服务端留审计）"
    assert "doc_missing" in src and '"文档缺失"' in src, "🔴 文档缺失必须点名，⛔ 画成已入库"
    assert "window.confirm(" in src, "入库/失效/丢弃都要确认"

    start = src.index("async function deleteKnowledgeEntry")
    end = src.index("async function loadKnowledgeEntries")
    block = src[start:end]
    assert "delSafe" not in block, "🔴 丢弃草稿不能用 delSafe（它把 404 当成功）"
    assert "if (!r.ok) {" in block
    assert "r.status !== 404" not in block, "🔴 404 必须报错，⛔ 静默当成功"

    # 编辑只发三段文字；tags 由后端生成，⛔ 这里给机会改。
    assert 'title: val("#gpKnowTitle"), summary: val("#gpKnowSummary"),' in src
    assert 'playbook: val("#gpKnowPlaybook"),' in src
    edit_start = src.index("async function saveKnowEdit")
    edit_end = src.index("async function knowReviewAction")
    assert "tags:" not in src[edit_start:edit_end]


def test_处置旁路失败_处置仍200(on, monkeypatch):
    """S8a 的旁路是「永不抛」的：草稿写库炸了也必须让处置成功。"""
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.entity_graph import case_knowledge as CK
    from octoever.main import app

    def boom(*args, **kwargs):
        raise RuntimeError("草稿写库炸了")

    monkeypatch.setattr(CK, "on_cluster_confirmed", boom)
    UserStore().create("cl_dec", "Dummy@12345", "default", role="analyst")
    token = create_token("cl_dec", "default", "analyst")
    client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    r = client.post("/api/v1/investigation/clusters/decision",
                    json={"cluster_id": "cluster:01234567",
                          "decision": "confirmed", "members": ["1", "2"]})
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True


def test_端点_关闭404_开启检索且忽略前端kb_id(on, store, monkeypatch):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.config import settings
    from octoever.entity_graph import case_knowledge as CK
    from octoever.main import app

    monkeypatch.setattr(settings, "entity_graph_case_knowledge", False, raising=False)
    UserStore().create("cl_search", "Dummy@12345", "default", role="analyst")
    token = create_token("cl_search", "default", "analyst")
    client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    body = {"query": "冒充客服", "kb_id": "someone-else", "top_k": 3}
    assert client.post("/api/v1/entity-graph/knowledge/search",
                       json=body).status_code == 404

    monkeypatch.setattr(settings, "entity_graph_case_knowledge", True, raising=False)
    kb = CK.ensure_kb("default")
    eid = _entry(doc_id="doc-1", title="冒充客服串并组", case_ids=["950100", "950101"])
    store.rows = [{"doc_id": "doc-1", "text": "冒充客服", "score": 0.9,
                   "source": "vector"}]
    r = client.post("/api/v1/entity-graph/knowledge/search", json=body)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ok"] is True and data["items"][0]["entry_id"] == eid
    assert store.calls[-1][1] == kb, "🔴 前端传的 kb_id 必须被忽略"


MUTATIONS = [
    # 去掉 active 过滤 ⇒ 草稿/已撤下的条目从向量库残留被召回（R4 破）。
    ("S8b-1 草稿也能召回", "src/octoever/entity_graph/case_knowledge.py",
     ("                       .filter(EntityGraphCaseKnowledge.tenant_id == tenant_id,\n"
      "                               EntityGraphCaseKnowledge.status == \"active\",\n"
      "                               EntityGraphCaseKnowledge.doc_id.in_(list(by_doc)))"),
     ("                       .filter(EntityGraphCaseKnowledge.tenant_id == tenant_id,\n"
      "                               EntityGraphCaseKnowledge.doc_id.in_(list(by_doc)))"),
     "tests/test_entity_graph_case_knowledge_search.py::test_检索_只回active_scope固定且拼标签"),
    # 去掉「KB 未配」闸门 ⇒ 退到租户默认知识库检索（可能命中用户自己的资料）。
    ("S8b-2 未配KB也检索", "src/octoever/entity_graph/case_knowledge.py",
     "    if not kb:\n        return {\"ok\": False, \"items\": [], \"degraded\": {",
     "    if False:\n        return {\"ok\": False, \"items\": [], \"degraded\": {",
     "tests/test_entity_graph_case_knowledge_search.py::test_未配KB_降级且不检索"),
    # 检索异常当成 0 条 ⇒ 用户以为「没有参考案例」（未知冒充已知）。
    ("S8b-3 异常画成0条", "src/octoever/entity_graph/case_knowledge.py",
     "    if error:\n        return {\"ok\": False, \"items\": [], \"degraded\": {",
     "    if False:\n        return {\"ok\": False, \"items\": [], \"degraded\": {",
     "tests/test_entity_graph_case_knowledge_search.py::test_检索异常_如实降级"),
    # 前端把 degraded 分支关掉 ⇒ 掉进 0 条文案（未知画成已知）。
    ("S8b-4 前端降级画成0条",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      if (k.state === "degraded") {',
     "      if (false) {",
     "tests/test_entity_graph_case_knowledge_search.py::test_前端_关闭态隐藏且三态分开"),
    # 结果不带来源 ⇒ 用户不知道这条知识从哪来（R3 破）。
    ("S8b-5 命中不带来源", "src/octoever/entity_graph/case_knowledge.py",
     '                "source_kind": entry["source_kind"],',
     '                "source_kind": "",',
     "tests/test_entity_graph_case_knowledge_search.py::test_检索_只回active_scope固定且拼标签"),
    # 旁路失败往上抛 ⇒ 知识条目炸了把「确认并案」也打成 500。
    ("S8b-6 旁路失败拖垮处置", "src/octoever/api/routes_investigation.py",
     ("    except Exception as e:  # noqa: BLE001\n"
      '        logger.warning("案例知识：处置后同步条目失败（处置已生效）：%s", e)'),
     ("    except Exception as e:  # noqa: BLE001\n"
      "        raise"),
     "tests/test_entity_graph_case_knowledge_search.py::test_处置旁路失败_处置仍200"),
    # 列表把 retired 也画出来 ⇒ 用户对已失效条目操作，且以为它还能被检索。
    ("S8b-7 失效条目也列出",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      k.entries = items.filter((x) => x && x.status !== "retired");',
     "      k.entries = items;",
     "tests/test_entity_graph_case_knowledge_search.py::test_前端_审核入口_只列可操作_丢弃严格"),
    # 丢弃把 404 当成功 ⇒ 条目不存在也弹「已丢弃」（delSafe 的老毛病）。
    ("S8b-8 丢弃404当成功",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     ("        if (!r.ok) {\n"
      "          const raw = d && d.detail;"),
     ("        if (!r.ok && r.status !== 404) {\n"
      "          const raw = d && d.detail;"),
     "tests/test_entity_graph_case_knowledge_search.py::test_前端_审核入口_只列可操作_丢弃严格"),
    # 文档缺失当已入库 ⇒ 用户按「已入库」的预期检索，永远查不到却不报错。
    ("S8b-9 文档缺失画成已入库",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '            (missing ? "文档缺失" : "已入库") + "</span>" +',
     '            "已入库" + "</span>" +',
     "tests/test_entity_graph_case_knowledge_search.py::test_前端_审核入口_只列可操作_丢弃严格"),
]
