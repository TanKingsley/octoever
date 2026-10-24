"""Prompt 模板版本 / 历史 / 回滚（P1-1）。

判据集中在四条纪律上（见 `prompt/history.py` 的 docstring）：

1. **留的是旧值**（保存前先记、回滚前也先记）⇒ 回滚本身可再回滚；
2. **版本号是推出来的**（最大 version + 1），⛔ 主表没有 `version` 列；
3. 只改 `is_default` / 内容没变 ⇒ **不留档、不升版本**；
4. 留档失败**不抛**，但必须出现在响应里（`snapshot_saved`）——
   否则用户以为有回滚点，而它恰好是空的。
"""

import pytest

from octoever.prompt import history as hist
from octoever.prompt.store import PromptTemplateStore

OLD = dict(name="A", description="dA", system_prompt="SYS-A", user_prompt="USR-A")
NEW = dict(name="B", description="dB", system_prompt="SYS-B", user_prompt="USR-B")


@pytest.fixture
def store():
    return PromptTemplateStore(tenant_id="t1")


def _create(store) -> str:
    return store.create(**OLD).id


# ── 保存路径 ────────────────────────────────────────────────

def test_保存前先留旧值且版本加一(store):
    tid = _create(store)

    tpl = store.update(tid, author="alice", system_prompt="SYS-B")

    assert tpl.version == 2
    assert store.last_snapshot_saved is True
    rows = store.history_versions(tid)
    assert [r["version"] for r in rows] == [1]
    assert rows[0]["system_prompt"] == "SYS-A"      # 🔴 留的是**旧值**
    assert rows[0]["author"] == "alice"
    assert store.get(tid).system_prompt == "SYS-B"  # 新值确实写进去了


def test_内容没变不留档也不升版本(store):
    tid = _create(store)

    tpl = store.update(tid, name="A", description="dA",
                       system_prompt="SYS-A", user_prompt="USR-A")

    assert tpl.version == 1
    assert store.history_versions(tid) == []


def test_设为默认不算内容变更(store):
    """`is_default` 不是模板内容 ⇒ 不进历史（否则历史里全是"同一份文本"）。"""
    tid = _create(store)

    assert store.set_default(tid) is True

    assert store.get(tid).is_default is True
    assert store.get(tid).version == 1
    assert store.history_versions(tid) == []


def test_留档失败不拖垮保存但如实上报(store, monkeypatch):
    tid = _create(store)
    monkeypatch.setattr(hist, "record", lambda *a, **k: False)

    tpl = store.update(tid, system_prompt="SYS-B")

    assert tpl is not None and tpl.system_prompt == "SYS-B"   # 保存本身成功
    assert store.last_snapshot_saved is False                 # 🔴 但旧值没留成
    assert store.history_versions(tid) == []


# ── 回滚路径 ────────────────────────────────────────────────

def test_回滚还原整份快照而不是只还原_system_prompt(store):
    tid = _create(store)
    store.update(tid, **NEW)
    assert store.get(tid).version == 2

    tpl = store.rollback(tid, 1, author="bob")

    assert tpl is not None
    assert tpl.version == 3                 # 版本序列只增不减
    # ⚠️ 用**新实例**读：内存镜像也是 `snap.items()` 更新的，拿它验会漏掉"只写了库的一半"。
    got = PromptTemplateStore(tenant_id="t1").get(tid)
    for k, v in OLD.items():                # 四段**一起**回来
        assert getattr(got, k) == v
    # 回滚前的内容也留了档（不是"点了就没退路"）
    rows = store.history_versions(tid)
    assert [r["version"] for r in rows] == [2, 1]
    assert rows[0]["system_prompt"] == "SYS-B"
    assert rows[0]["author"] == "bob"


def test_回滚本身可以再回滚(store):
    tid = _create(store)
    store.update(tid, **NEW)
    store.rollback(tid, 1)                  # 现在内容 = A，版本 3

    tpl = store.rollback(tid, 2)            # 退回到刚才那份 B

    assert tpl.version == 4
    assert store.get(tid).name == "B"


def test_回滚到不存在的版本返回_None_且内容不动(store):
    tid = _create(store)
    store.update(tid, **NEW)

    assert store.rollback(tid, 99) is None
    assert store.get(tid).system_prompt == "SYS-B"


def test_历史按租户隔离(store):
    tid = _create(store)
    store.update(tid, **NEW)
    other = PromptTemplateStore(tenant_id="t2")

    assert other.history_versions(tid) == []
    assert other.rollback(tid, 1) is None


def test_历史快照读取必须三个条件同时过滤(store):
    """🔴 回滚的输入：少一个条件就可能拿到**别的空间**的文本。"""
    tid = _create(store)
    hist.record(tid, "t2", 9, OLD)          # 另一个租户、同一模板 id、版本 9

    assert hist.get(tid, "t1", 9) is None


def test_历史只保留最近_MAX_VERSIONS_条(store, monkeypatch):
    monkeypatch.setattr(hist, "MAX_VERSIONS", 3)
    tid = _create(store)
    for i in range(5):
        store.update(tid, system_prompt=f"S{i}")

    rows = store.history_versions(tid)
    assert [r["version"] for r in rows] == [5, 4, 3]   # 新的在前，旧的被裁
    assert store.get(tid).version == 6                 # 裁历史不影响当前版本号


def test_裁剪按_version_而不是_created_at(store, monkeypatch):
    """`created_at` 是**秒级**：同一秒连存两次时它分不出新旧 ⇒ 排序只认 `version`。

    手工造 5 条，让时间序与版本序**相反**：按版本留 = {3,4,5}，按时间留 = {1,2,3}。
    """
    from datetime import datetime, timedelta

    from octoever.models.base import get_meta_session
    from octoever.models.nl2sql import PromptTemplateHistory as H

    monkeypatch.setattr(hist, "MAX_VERSIONS", 3)
    tid = _create(store)
    base = datetime(2026, 1, 1, 12, 0, 0)

    session = get_meta_session()
    try:
        for v in range(1, 6):
            session.add(H(id=f"h{v}", template_id=tid, tenant_id="t1", version=v,
                          name="A", created_at=base - timedelta(minutes=v)))
        session.commit()
        hist._trim(session, tid, "t1")
    finally:
        session.close()

    session = get_meta_session()
    try:
        left = sorted(r.version for r in session.query(H)
                      .filter(H.template_id == tid, H.tenant_id == "t1").all())
    finally:
        session.close()

    assert left == [3, 4, 5]


def test_历史读面坏库时_fail_open(store, monkeypatch):
    tid = _create(store)

    class _BoomMeta(type):
        def __getattr__(cls, name):
            raise RuntimeError("boom")

    class _Boom(metaclass=_BoomMeta):
        pass

    monkeypatch.setattr(hist, "_model", lambda: _Boom)

    assert store.history_versions(tid) == []
    assert store.current_version(tid) == 1


# ── 路由 ────────────────────────────────────────────────────

@pytest.fixture
def api(monkeypatch):
    """最小 app：只挂 prompt 路由，权限与审计是桩（判据是版本语义，不是鉴权）。"""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from octoever.api import routes_crud_prompts as R

    store = PromptTemplateStore(tenant_id="api_t")
    monkeypatch.setattr(R, "get_prompt_store", lambda tenant_id: store)
    monkeypatch.setattr(R, "get_tenant", lambda request: "api_t")
    monkeypatch.setattr(R, "require_permission", lambda request, perm: None)
    import octoever.utils.audit_log as audit_log
    monkeypatch.setattr(audit_log, "audit", lambda *a, **k: None)

    app = FastAPI()
    app.include_router(R.router, prefix="/api/v1")
    client = TestClient(app)
    return client, store


def _post_tpl(client) -> str:
    resp = client.post("/api/v1/prompts", json={
        "name": "A", "description": "dA",
        "system_prompt": "SYS-A", "user_prompt": "USR-A",
    })
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


def test_路由_保存返回新版本号与留档结果(api):
    client, _ = api
    tid = _post_tpl(client)

    resp = client.put(f"/api/v1/prompts/{tid}", json={"system_prompt": "SYS-B"})

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["version"] == 2
    assert body["snapshot_saved"] is True


def test_路由_留档失败时响应必须为_false(api, monkeypatch):
    client, _ = api
    tid = _post_tpl(client)
    monkeypatch.setattr(hist, "record", lambda *a, **k: False)

    body = client.put(f"/api/v1/prompts/{tid}", json={"system_prompt": "SYS-B"}).json()

    assert body["snapshot_saved"] is False   # 🔴 别吞成"已保存"


def test_路由_历史只给摘要_回滚走服务端快照(api):
    client, _ = api
    tid = _post_tpl(client)
    client.put(f"/api/v1/prompts/{tid}", json={"system_prompt": "SYS-B"})

    resp = client.get(f"/api/v1/prompts/{tid}/history")

    assert resp.status_code == 200
    data = resp.json()
    assert data["current_version"] == 2
    assert data["max_versions"] == hist.MAX_VERSIONS
    assert [v["version"] for v in data["versions"]] == [1]
    assert data["versions"][0]["system_len"] == len("SYS-A")
    assert "system_prompt" not in data["versions"][0]   # 全文不下发


def test_路由_历史摘要截断(api):
    """50 版 × 几 KB 全文会把弹窗拖慢 ⇒ 只回 `_PREVIEW_CHARS` 字的摘要。"""
    client, _ = api
    tid = client.post("/api/v1/prompts", json={
        "name": "长文", "system_prompt": "X" * 400,
    }).json()["id"]
    client.put(f"/api/v1/prompts/{tid}", json={"system_prompt": "Y"})

    v = client.get(f"/api/v1/prompts/{tid}/history").json()["versions"][0]

    assert v["system_len"] == 400
    assert len(v["preview"]) == 300


def test_路由_回滚成功与版本不存在_404(api):
    client, _ = api
    tid = _post_tpl(client)
    client.put(f"/api/v1/prompts/{tid}", json={"system_prompt": "SYS-B"})

    ok = client.post(f"/api/v1/prompts/{tid}/rollback", json={"version": 1})

    assert ok.status_code == 200, ok.text
    assert ok.json()["system_prompt"] == "SYS-A"
    assert ok.json()["version"] == 3

    missing = client.post(f"/api/v1/prompts/{tid}/rollback", json={"version": 99})
    assert missing.status_code == 404


def test_路由_模板不存在时历史_404(api):
    client, _ = api
    assert client.get("/api/v1/prompts/nope/history").status_code == 404


# ═══════════════════════════════════════════════════════════
#  变异清单（`scripts/mutate.py` 按名字逐条跑）
# ═══════════════════════════════════════════════════════════
MUTATIONS = [
    ("V1 拿不到旧值（没有可回滚的旧内容）",
     "src/octoever/prompt/store.py",
     "        if template_id in BUILTIN_PRESETS:\n"
     "            return None\n"
     "\n"
     "        old = self._read_snapshot(template_id)",
     "        if template_id in BUILTIN_PRESETS:\n"
     "            return None\n"
     "\n"
     "        old = None",
     "tests/test_prompt_versions.py::test_保存前先留旧值且版本加一"),

    ("V2 保存后不升版本（连续两次保存共用版本号）",
     "src/octoever/prompt/store.py",
     "            version += 1",
     "            version += 0",
     "tests/test_prompt_versions.py::test_保存前先留旧值且版本加一"),

    ("V3 内容没变也留档（历史里堆满同一份文本）",
     "src/octoever/prompt/store.py",
     "        if changed:\n"
     "            # 🔴 顺序不能反：先留档旧的，再写新的。反过来若写成功而留档失败 ⇒\n"
     "            #    旧值**永久丢失**，而它正是回滚唯一的往返回路。\n"
     "            snapshot_saved = tpl_history.record(",
     "        if True:\n"
     "            # 🔴 顺序不能反：先留档旧的，再写新的。反过来若写成功而留档失败 ⇒\n"
     "            #    旧值**永久丢失**，而它正是回滚唯一的往返回路。\n"
     "            snapshot_saved = tpl_history.record(",
     "tests/test_prompt_versions.py::test_内容没变不留档也不升版本"),

    ("V4 回滚只盖 system_prompt（名称/User Prompt 留在新版）",
     "src/octoever/prompt/store.py",
     "            for k, v in snap.items():\n"
     "                if hasattr(row, k):\n"
     "                    setattr(row, k, v)",
     "            for k in (\"system_prompt\",):\n"
     "                if hasattr(row, k):\n"
     "                    setattr(row, k, snap[k])",
     "tests/test_prompt_versions.py::test_回滚还原整份快照而不是只还原_system_prompt"),

    ("V5 历史读取不按租户过滤（别的空间能回滚我的模板）",
     "src/octoever/prompt/history.py",
     "            .filter(HistModel.template_id == template_id,\n"
     "                    HistModel.tenant_id == tenant_id,\n"
     "                    HistModel.version == int(version))",
     "            .filter(HistModel.template_id == template_id,\n"
     "                    HistModel.version == int(version))",
     "tests/test_prompt_versions.py::test_历史快照读取必须三个条件同时过滤"),

    ("V6 裁剪按 created_at 排（同一秒内连存时删错行）",
     "src/octoever/prompt/history.py",
     "            .order_by(HistModel.version.desc())\n"
     "            .limit(MAX_VERSIONS)",
     "            .order_by(HistModel.created_at.desc())\n"
     "            .limit(MAX_VERSIONS)",
     "tests/test_prompt_versions.py::test_裁剪按_version_而不是_created_at"),

    ("V7 路由吞掉 snapshot_saved（界面当成有回滚点）",
     "src/octoever/api/routes_crud_prompts.py",
     "          f\"更新 Prompt 模板: {tpl.name}（v{tpl.version}）\",\n"
     "          request.client.host if request.client else \"\")\n"
     "    return PromptTemplateUpdateOut(**tpl.to_dict(),\n"
     "                                   snapshot_saved=bool(store.last_snapshot_saved))",
     "          f\"更新 Prompt 模板: {tpl.name}（v{tpl.version}）\",\n"
     "          request.client.host if request.client else \"\")\n"
     "    return PromptTemplateUpdateOut(**tpl.to_dict(), snapshot_saved=True)",
     "tests/test_prompt_versions.py::test_路由_留档失败时响应必须为_false"),

    ("V8 历史接口下发全文（50 版 × 几 KB 整包下发）",
     "src/octoever/api/routes_crud_prompts.py",
     '            "preview": (r["system_prompt"] or "")[:_PREVIEW_CHARS],',
     '            "preview": (r["system_prompt"] or ""),',
     "tests/test_prompt_versions.py::test_路由_历史摘要截断"),
]
