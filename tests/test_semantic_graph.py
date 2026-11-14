"""术语图谱（语义层 ③）—— `GET /semantic/graph`。

口径（本文件钉住的三条）：

1. 🔴 **边只在两端都存在时下发**：悬挂父/悬挂互斥由 lint 报 error，⛔ 不在图上画一条指向空气的线
   —— 前端按名字连边，凭空一条线会让 ECharts 静默丢边或报 console 错，而计数说"有"。
2. 🔴 **节点只下发画图字段**（名字/别名/分组/来源），⛔ 不下发 `definition` / `sql_fragment`：
   图谱是「另一个读面」，口径文本在这屏没有列级权限扫描。
3. 🔴 **计数 = 实际画出来的边数**（与 nodes 同一份数据算），不是库里的行数。
"""
from __future__ import annotations

import pytest

from octoever.semantic import store as S
from octoever.utils.tenant_store import get_tenant_store

_SEQ = iter(range(3000))


@pytest.fixture
def api():
    from fastapi.testclient import TestClient

    import octoever.config as _config
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    _config.settings.jwt_secret = "test-secret-for-graph-0123456789"
    UserStore().create("gr_admin", "Gr@12345", "default", role="admin")
    st = S.get_semantic_store("default")
    st.terms, st.metrics, st.relations, st.exclusions = [], [], [], []
    st.term_folders, st.metric_folders = [], []
    st._loaded = True
    yield TestClient(app, headers={
        "Authorization": f"Bearer {create_token('gr_admin', 'default', 'admin')}"})
    st.terms, st.metrics, st.relations, st.exclusions = [], [], [], []


def _store():
    return S.get_semantic_store("default")


def test_empty_graph_shape(api):
    d = api.get("/api/v1/semantic/graph").json()
    assert d == {"nodes": [], "edges": [],
                 "counts": {"terms": 0, "parent_edges": 0, "exclusion_edges": 0}}


def test_graph_nodes_edges_counts_and_privacy(api):
    st = _store()
    a = st.add_term("甲", category="客户")
    b = st.add_term("乙", category="客户", parent_id=a.id)
    c = st.add_term("丙")
    st.add_exclusion(a.id, c.id, reason="口径不同")
    d = st.add_term("丁")
    d.parent_id = "gone1234"          # 模拟手工改库造出的悬挂父（只改内存，端点读内存）

    payload = api.get("/api/v1/semantic/graph").json()
    by_name = {n["name"]: n for n in payload["nodes"]}

    # 悬挂父在节点上归一为空（它现在就是顶层），边也不画
    assert by_name["丁"]["parent_id"] == ""
    assert by_name["乙"]["parent_id"] == a.id

    edges = {(e["source"], e["target"], e["kind"]) for e in payload["edges"]}
    assert (a.id, b.id, "parent") in edges
    assert ("gone1234", d.id, "parent") not in edges, "悬挂父被画成了一条指向空气的边"

    ex = [e for e in payload["edges"] if e["kind"] == "exclusion"]
    assert len(ex) == 1
    assert {ex[0]["source"], ex[0]["target"]} == {a.id, c.id}
    assert ex[0]["reason"] == "口径不同"

    # 计数 = 画出来的边数（不是库里的行数：悬挂那条不算）
    assert payload["counts"] == {"terms": 4, "parent_edges": 1, "exclusion_edges": 1}

    # 🔴 只下发画图字段：口径文本（definition / sql_fragment）不得出现在这个读面
    assert set(payload["nodes"][0]) == {
        "id", "name", "aliases", "category", "pack_id", "parent_id"}


def test_self_exclusion_is_not_drawn_as_an_edge(api):
    """正常写入路径拦自反；这条防的是手工改库 —— 自环在力导向图里是一颗看不出问题的节点。"""
    st = _store()
    a = st.add_term("甲")

    class _X:  # 直接塞进内存，绕过 add_exclusion 的自反守卫
        id, a_term_id, b_term_id, reason = "x1", a.id, a.id, ""

    st.exclusions.append(_X())

    payload = api.get("/api/v1/semantic/graph").json()
    assert payload["edges"] == []
    assert payload["counts"]["exclusion_edges"] == 0


# ═══════════════════════════════════════════════════════════
#  子图聚焦（?focus=&depth=）—— 与全量图**同一份**画边逻辑
# ═══════════════════════════════════════════════════════════

def test_focus_returns_neighborhood_only(api):
    """focus=b&depth=1 ⇒ 只回 b 及其一跳邻居；⛔ 不得把子图外的边画进来。"""
    st = _store()
    a = st.add_term("甲")
    b = st.add_term("乙", parent_id=a.id)
    c = st.add_term("丙", parent_id=b.id)
    d = st.add_term("丁")
    st.add_exclusion(a.id, d.id)

    payload = api.get(f"/api/v1/semantic/graph?focus={b.id}&depth=1").json()

    assert {n["name"] for n in payload["nodes"]} == {"甲", "乙", "丙"}
    edges = {(e["source"], e["target"], e["kind"]) for e in payload["edges"]}
    assert (a.id, b.id, "parent") in edges
    assert (b.id, c.id, "parent") in edges
    assert all(e["kind"] == "parent" for e in payload["edges"]), "子图里混进了互斥边"
    assert payload["counts"] == {"terms": 3, "parent_edges": 2, "exclusion_edges": 0}


def test_focus_depth_zero_is_seed_only(api):
    st = _store()
    a = st.add_term("甲")
    b = st.add_term("乙", parent_id=a.id)

    payload = api.get(f"/api/v1/semantic/graph?focus={a.id}&depth=0").json()
    assert [n["id"] for n in payload["nodes"]] == [a.id]
    assert payload["edges"] == []


def test_focus_unknown_id_is_empty_not_full_graph(api):
    """聚焦不存在的术语 ⇒ 空图（⛔ 退回全量会让「聚焦」看起来没生效）。"""
    st = _store()
    st.add_term("甲")

    payload = api.get("/api/v1/semantic/graph?focus=gone9999").json()
    assert payload["nodes"] == [] and payload["edges"] == []
    assert payload["counts"]["terms"] == 0


# ═══════════════════════════════════════════════════════════
#  默认视图：只画有关系的术语（?include_isolated=0）
# ═══════════════════════════════════════════════════════════

def test_include_isolated_false_hides_orphans(api):
    """默认视图（前端用 `include_isolated=0`）只留**有边**的节点；计数=过滤后的。

    ⛔ 不带参数时仍是全量图（历史契约逐字节不变，其它调用方不受影响）。
    """
    st = _store()
    a = st.add_term("甲")
    b = st.add_term("乙", parent_id=a.id)
    st.add_term("丙")                       # 一条边都没有

    payload = api.get("/api/v1/semantic/graph?include_isolated=0").json()
    assert {n["name"] for n in payload["nodes"]} == {"甲", "乙"}
    edges = {(e["source"], e["target"], e["kind"]) for e in payload["edges"]}
    assert edges == {(a.id, b.id, "parent")}
    assert payload["counts"] == {"terms": 2, "parent_edges": 1, "exclusion_edges": 0}

    full = api.get("/api/v1/semantic/graph").json()
    assert {n["name"] for n in full["nodes"]} == {"甲", "乙", "丙"}, "默认参数改变了历史行为"


def test_focus_keeps_isolated_seed(api):
    """聚焦一个没有边的术语 ⇒ 仍然要看到它。

    🔴 `include_isolated` **不能**作用在 focus 路径上：种子自己没边，先过滤会连种子一起删
    ⇒ 界面表现是「搜了术语，图却是空的」。
    """
    st = _store()
    st.add_term("甲")
    c = st.add_term("丙")

    payload = api.get(
        f"/api/v1/semantic/graph?focus={c.id}&depth=1&include_isolated=0").json()
    assert [n["id"] for n in payload["nodes"]] == [c.id]
    assert payload["edges"] == []


# ═══════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_semantic_graph.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ('G1 悬挂父照样连边 ⇒ 图上一条指向空气的线（力导向图里表现为节点漂移/丢边），而计数说有',
     "src/octoever/semantic/graph.py",
     "        if t.parent_id and t.parent_id in known:\n"
     "            edges.append({\"source\": t.parent_id, \"target\": t.id, \"kind\": \"parent\"})",
     "        if t.parent_id:\n"
     "            edges.append({\"source\": t.parent_id, \"target\": t.id, \"kind\": \"parent\"})",
     "tests/test_semantic_graph.py::test_graph_nodes_edges_counts_and_privacy"),

    ('G2 互斥原因不下发 ⇒ 前端悬停只能看到「互斥」两个字，用户不知道为什么',
     "src/octoever/semantic/graph.py",
     "                          \"kind\": \"exclusion\", \"reason\": x.reason or \"\"})",
     "                          \"kind\": \"exclusion\", \"reason\": \"\"})",
     "tests/test_semantic_graph.py::test_graph_nodes_edges_counts_and_privacy"),

    ('G3 子图保留「只有一端在子图里」的边 ⇒ 画一条指向子图外空气的线',
     "src/octoever/semantic/graph.py",
     "    edges = [e for e in edges_all if e[\"source\"] in keep and e[\"target\"] in keep]",
     "    edges = [e for e in edges_all if e[\"source\"] in keep or e[\"target\"] in keep]",
     "tests/test_semantic_graph.py::test_focus_returns_neighborhood_only"),

    ('G4 悬挂父不归一 ⇒ 节点带着一个不存在的 parent_id，前端按 id 连边时连到空气',
     "src/octoever/semantic/graph.py",
     "        \"parent_id\": (t.parent_id if t.parent_id in known else \"\"),",
     "        \"parent_id\": t.parent_id,",
     "tests/test_semantic_graph.py::test_graph_nodes_edges_counts_and_privacy"),

    ('G5 默认视图不滤孤立术语 ⇒ 画布上几十个点一条线都没有（用户以为图坏了）',
     "src/octoever/semantic/graph.py",
     "    kept = [n for n in nodes if n[\"id\"] in linked]",
     "    kept = [n for n in nodes]",
     "tests/test_semantic_graph.py::test_include_isolated_false_hides_orphans"),

    ('G6 focus 路径也滤孤立 ⇒ 聚焦一个没有关系的术语时返回空图（「搜了却什么都没有」）',
     "src/octoever/api/routes_semantic.py",
     "    if focus:\n"
     "        return subgraph(graph, [focus], depth=max(0, min(int(depth), 3)))",
     "    if focus:\n"
     "        return drop_isolated(subgraph(graph, [focus], depth=max(0, min(int(depth), 3))))",
     "tests/test_semantic_graph.py::test_focus_keeps_isolated_seed"),
]
