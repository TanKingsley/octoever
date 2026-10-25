"""落库目标数据源（多库可选）—— 列表端点 + 写入口的 400 闸门。

### 为什么要有这条

提取落库此前**只能落空间默认库**（或联动任务继承落地表所在库）。用户的库变多以后，
任务必须能点名「落到哪个库」。后端一直支持 `exec_settings.datasource_id`，缺的是两件事：

1. **一个 analyst 能读的下拉数据源**。⛔ 不能复用 `/admin/datasources`（那份带凭据、
   且要管理员）⇒ 这里只回 id / 名字 / 库类型 / 库名。
2. **写入口必须挡掉查不到的 id**。否则 `engine_persist` 会在**任务跑起来、结果要落库时**
   才 `get_connector(tenant, id)` 失败 —— 用户看到的是「N 条提取完成但一条没落库」。
   顺带：数据源 store 按租户取 ⇒ 这一挡也把**跨租户的 id** 挡在外面。

### 三条口径（改之前先读）

- **伪数据源 `__generated__` 不进列表**：它不是真实连接，是「首次使用时才建库」的哨兵。
  前端自己加这一项（值就是哨兵），由 `_resolve_task_datasource` 落地时才建。
- **读路径绝不建库**：`generated_datasource_id(tenant_id)` 必须 `create=False`，
  否则点开一次下拉就把删掉的生成库空重建了（本仓 `generated_data.py` 的既有纪律）。
- **哨兵 / 空串在写入口放行**：空 = 自动，哨兵 = 迟建；只有**具体 id 查不到**才是错。

### 变异（没红的用例是空用例）

- ME1 删掉列表端点的 `_require_role(request, "analyst")` ⇒ viewer 用例红
- ME2 `items.append({...})` 改成 `items.append(d)`（凭据泄漏）⇒ 字段/密钥用例红
- ME3 `_validate_target_datasource` 的未知 id 不抛 ⇒ 两条 400 用例红
"""

from __future__ import annotations

import asyncio
import types

import pytest

from octoever.models.base import get_meta_session
from octoever.models.core import Tenant
from octoever.utils.datasource_store import get_datasource_store

_LIST = "/api/v1/extraction/datasources"
_TASKS = "/api/v1/extraction/tasks"

#: 刻意带 host/user/pass —— 用例要证明它们**一个字都没出去**
_DS = {
    "name": "自有业务库",
    "db_type": "mysql",
    "host": "10.0.0.9",
    "port": "3306",
    "user": "root",
    "pass": "SECRET-PW-9f2a",
    "db_name": "biz",
}


@pytest.fixture(autouse=True)
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-target-datasource"


def _seed_tenant(tenant_id: str = "default") -> None:
    """幂等：同一用例里可能被 `_seed_ds` 与 `_mk_task` 各调一次。"""
    session = get_meta_session()
    try:
        if session.query(Tenant).filter_by(tenant_id=tenant_id).first() is None:
            session.add(Tenant(tenant_id=tenant_id, name=tenant_id, database_url=""))
            session.commit()
    finally:
        session.close()


def _seed_ds(tenant_id: str = "default", **over) -> dict:
    _seed_tenant(tenant_id)
    item = dict(_DS)
    item.update(over)
    created = get_datasource_store().create(tenant_id, item)
    assert created is not None
    return created


def _client(user: str, role: str = "analyst"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    UserStore().create(user, "Analyst@12345", "default", role=role)
    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, 'default', role)}"})


def _mk_task(name: str = "落库目标库测试") -> str:
    from octoever.extraction.store import ExtractionTask, get_extraction_store

    _seed_tenant()
    return get_extraction_store("default").create_task(ExtractionTask(name=name)).id


# ---------------------------------------------------------------- 列表


class TestList:
    def test_只回白名单字段_凭据一个字都不出去(self):
        ds = _seed_ds()
        r = _client("ds_lister").get(_LIST)
        assert r.status_code == 200, r.text
        body = r.json()
        item = next(i for i in body["items"] if i["id"] == ds["id"])
        # 🔴 不是"包含这些键"，是**只有**这些键：多一个就等于把连接参数漏给了 analyst
        assert set(item) == {"id", "name", "db_type", "db_name", "is_generated"}
        assert item["name"] == "自有业务库" and item["db_name"] == "biz"
        assert item["is_generated"] is False
        assert "SECRET-PW" not in r.text
        assert "10.0.0.9" not in r.text

    def test_伪数据源不出现在列表里(self):
        _seed_ds()
        body = _client("ds_lister2").get(_LIST).json()
        assert body["generated_sentinel"] == "__generated__"
        assert all(i["id"] != "__generated__" for i in body["items"])

    def test_读一次不建生成库(self):
        from octoever.utils.generated_data import generated_datasource_id

        _seed_ds()
        before = len(get_datasource_store().list("default"))
        _client("ds_lister3").get(_LIST)
        assert generated_datasource_id("default") is None
        assert len(get_datasource_store().list("default")) == before

    def test_观察者看不到(self):
        _seed_ds()
        r = _client("ds_viewer", role="viewer").get(_LIST)
        assert r.status_code == 403, r.text


# ---------------------------------------------------------------- 写入口闸门


class TestWriteGate:
    def test_创建任务时未知数据源_400且点名(self):
        _seed_tenant()
        r = _client("ds_writer").post(_TASKS, json={
            "name": "指向不存在的库",
            "exec_settings": {"datasource_id": "ds_nope"},
        })
        assert r.status_code == 400, r.text
        assert "ds_nope" in r.json()["detail"]

    def test_跨租户的数据源_400(self):
        other = _seed_ds("other", name="别人的库")
        r = _client("ds_writer2").put(f"{_TASKS}/{_mk_task()}", json={
            "exec_settings": {"datasource_id": other["id"]},
        })
        # 本空间查不到 ⇒ 与"不存在"同一条闸门（⛔ 别单独提示"这是别人的"，等于泄露 id 有效性）
        assert r.status_code == 400, r.text

    def test_本空间的数据源可写(self):
        ds = _seed_ds()
        tid = _mk_task()
        r = _client("ds_writer3").put(f"{_TASKS}/{tid}", json={
            "exec_settings": {"datasource_id": ds["id"]},
        })
        assert r.status_code == 200, r.text
        from octoever.extraction.store import get_extraction_store
        assert get_extraction_store("default").get_task(tid).exec_settings["datasource_id"] == ds["id"]

    def test_哨兵与空串都放行(self):
        tid = _mk_task()
        c = _client("ds_writer4")
        for val in ("", "__generated__"):
            r = c.put(f"{_TASKS}/{tid}", json={"exec_settings": {"datasource_id": val}})
            assert r.status_code == 200, (val, r.text)


# ---------------------------------------------------------------- 读取源（source.datasource_id）


class _FakeStore:
    def __init__(self, results, task_id):
        self._results = {task_id: results}
        self.updates = []

    def get_results(self, task_id, status=None, limit=None):
        return [r for r in self._results.get(task_id, [])
                if status is None or r.get("status") == status]

    def update_result(self, task_id, result_id, payload):
        self.updates.append((task_id, result_id, payload))

    def update_task(self, task_id, payload):
        pass


class TestReadSource:
    def test_读源走所选数据源(self, tmp_path, monkeypatch):
        """`source.datasource_id` 必须真的决定「从哪个库读」。

        变异 MR1：`_source_connector` 无视 `datasource_id`（恒 `get_connector(tenant_id)`）
        ⇒ 读到的是另一个库 ⇒ 本用例红。
        """
        import sqlalchemy as sa
        from octoever.extraction.engine_sources import _read_db

        src = sa.create_engine(f"sqlite:///{tmp_path}/src.db")
        other = sa.create_engine(f"sqlite:///{tmp_path}/other.db")
        with src.begin() as c:
            c.execute(sa.text("CREATE TABLE cases (id INTEGER, txt TEXT)"))
            c.execute(sa.text("INSERT INTO cases VALUES (1,'甲'),(2,'乙')"))
        with other.begin() as c:
            c.execute(sa.text("CREATE TABLE cases (id INTEGER, txt TEXT)"))
            c.execute(sa.text("INSERT INTO cases VALUES (9,'别人的')"))

        calls = []

        def fake(tenant_id, datasource_id=None, *a, **k):
            calls.append(datasource_id)
            return types.SimpleNamespace(engine=src if datasource_id == "ds_src" else other)

        monkeypatch.setattr("octoever.db.tenant_connector.get_connector", fake)
        out = asyncio.run(_read_db({"type": "db_field", "datasource_id": "ds_src",
                                    "table_name": "cases", "field_name": "txt",
                                    "pk_field": "id"}, lambda lv, m: None, "default"))
        assert [i["content"] for i in out] == ["甲", "乙"]
        assert "ds_src" in calls

    def test_未指定源时仍走空间默认库(self, monkeypatch):
        """回归：空 `datasource_id` 与改动前逐字节一致（`get_connector(tenant, None)`）。"""
        from octoever.extraction.engine_sources import _source_connector

        calls = []

        def fake(tenant_id, datasource_id=None, *a, **k):
            calls.append((tenant_id, datasource_id))
            return types.SimpleNamespace(engine=None)

        monkeypatch.setattr("octoever.db.tenant_connector.get_connector", fake)
        _source_connector("default", {"type": "db_field"})
        assert calls == [("default", None)]

    def test_回写落在读取源库_不是落库目标库(self, tmp_path, monkeypatch):
        """🔴 源库与目标库都有同名表 `cases`：`extract_id` 只能写回**源库**那张。

        变异 MR2：回写改回 `with engine.connect()`（目标连接）⇒ 目标库那行被写上
        `extract_id`、源库一行都没有 ⇒ 本用例两条断言同时红。
        """
        import sqlalchemy as sa
        from octoever.extraction.engine_persist import _save_results_to_db

        src = sa.create_engine(f"sqlite:///{tmp_path}/wb_src.db")
        tgt = sa.create_engine(f"sqlite:///{tmp_path}/wb_tgt.db")
        for eng in (src, tgt):
            with eng.begin() as c:
                c.execute(sa.text("CREATE TABLE cases (id INTEGER, txt TEXT)"))
                c.execute(sa.text("INSERT INTO cases VALUES (1,'甲'),(2,'乙')"))

        def fake(tenant_id, datasource_id=None, *a, **k):
            return types.SimpleNamespace(engine=src if datasource_id == "ds_src" else tgt)

        monkeypatch.setattr("octoever.db.tenant_connector.get_connector", fake)

        task = types.SimpleNamespace(
            id="task_wb", config_id=None, name="回写口径", created_by="tester",
            source={"type": "db_field", "datasource_id": "ds_src",
                    "table_name": "cases", "field_name": "txt", "pk_field": "id"},
            exec_settings={"datasource_id": "ds_tgt", "target_table": "res_wb"},
        )
        results = [
            {"id": "r1", "source_ref": "db:cases:id:1", "extracted": {"a": "x"},
             "status": "success", "confidence": {}, "created_at": "2026-10-25 00:00:00"},
            {"id": "r2", "source_ref": "db:cases:id:2", "extracted": {"a": "y"},
             "status": "success", "confidence": {}, "created_at": "2026-10-25 00:00:00"},
        ]
        store = _FakeStore(results, "task_wb")
        n = asyncio.run(_save_results_to_db(task, store, lambda lv, m: None, tenant_id="default"))
        assert n == 2

        with src.connect() as c:
            got = c.execute(sa.text("SELECT extract_id FROM cases ORDER BY id")).fetchall()
        assert [g[0] for g in got] == ["task_wb", "task_wb"], "源库必须被回写"

        cols = {col["name"] for col in sa.inspect(tgt).get_columns("cases")}
        assert "extract_id" not in cols, "🔴 目标库的同名表绝不能被碰"

    def test_建任务时读取源不存在_400(self):
        _seed_tenant()
        r = _client("src_writer").post(_TASKS, json={
            "name": "源库不存在",
            "source": {"type": "db_field", "datasource_id": "ds_no_src"},
            "exec_settings": {"schedule_type": "daily"},
        })
        assert r.status_code == 400, r.text
        assert "ds_no_src" in r.json()["detail"]

    def test_读取源不能用生成库哨兵_400(self):
        _seed_tenant()
        r = _client("src_writer2").post(_TASKS, json={
            "name": "哨兵当源",
            "source": {"type": "db_field", "datasource_id": "__generated__"},
            "exec_settings": {"schedule_type": "daily"},
        })
        assert r.status_code == 400, r.text
        assert "__generated__" in r.json()["detail"]

    def test_读取源可以是已存在的生成库(self):
        gen = _seed_ds(name="生成数据（自动创建）", db_name="octoever_generated_default")
        r = _client("src_writer3").post(_TASKS, json={
            "name": "从生成库读",
            "source": {"type": "db_field", "datasource_id": gen["id"]},
            "exec_settings": {"schedule_type": "daily"},
        })
        assert r.status_code == 200, r.text
        from octoever.extraction.store import get_extraction_store
        tid = r.json()["id"]
        assert get_extraction_store("default").get_task(tid).source["datasource_id"] == gen["id"]


# ---------------------------------------------------------------- 自动表名（每任务一张）


class TestAutoTableToken:
    """自动落库表名 = `extract_result_{今天}_{本任务 6 位标记}`。

    🔴 没有标记时**当天所有任务共用一张表**：同 `source_ref` 先到先得、字段合并进同表。
    """

    def test_自动表名带本任务标记(self):
        import time as _t

        from octoever.extraction.engine_persist import _result_table_name
        stamp = _t.strftime("%Y%m%d")
        assert _result_table_name({"result_table_token": "ab12cd"}, {}, "default") == \
            f"extract_result_{stamp}_ab12cd"
        # 缺标记（本次改动之前建的任务）⇒ 逐字节不变
        assert _result_table_name({}, {}, "default") == f"extract_result_{stamp}"
        # 显式 target_table 永远优先
        assert _result_table_name({"target_table": "my_tbl",
                                   "result_table_token": "ab12cd"}, {}, "default") == "my_tbl"

    def test_建任务自动派生标记_且重发不换名(self):
        _seed_tenant()
        body = {"name": "自动表名派生", "exec_settings": {
            "save_to_db": True, "schedule_type": "daily"}}
        c = _client("auto_tbl")
        j1 = c.post(_TASKS, json=body).json()
        assert j1.get("id"), j1
        from octoever.extraction.store import get_extraction_store
        tk = get_extraction_store("default").get_task(j1["id"]).exec_settings["result_table_token"]
        assert len(tk) == 6 and all(ch in "0123456789abcdef" for ch in tk), tk

        # 同一次提交重发 ⇒ 幂等重放，**名字不能变**（标记掺进幂等键就会变成两个任务）
        j2 = c.post(_TASKS, json=body).json()
        assert j2.get("reused") is True, j2
        assert j2["id"] == j1["id"]
        tk2 = get_extraction_store("default").get_task(j2["id"]).exec_settings["result_table_token"]
        assert tk2 == tk

    def test_填了表名就不派生标记(self):
        _seed_tenant()
        j = _client("auto_tbl2").post(_TASKS, json={
            "name": "显式表名", "exec_settings": {
                "save_to_db": True, "schedule_type": "daily", "target_table": "my_tbl"}}).json()
        from octoever.extraction.store import get_extraction_store
        es = get_extraction_store("default").get_task(j["id"]).exec_settings
        assert "result_table_token" not in es and es["target_table"] == "my_tbl"


# ---------------------------------------------------------------- 变异

MUTATIONS = [
    ("ME1 列表端点去掉角色门（viewer 也能读到全空间数据源清单）",
     "src/octoever/api/routes_extraction_task.py",
     '    _require_role(request, "analyst")\n    tenant_id = get_tenant(request)\n    from ..utils.datasource_store import get_datasource_store',
     '    tenant_id = get_tenant(request)\n    from ..utils.datasource_store import get_datasource_store',
     "tests/test_extraction_target_datasource.py::TestList::test_观察者看不到"),

    ("ME2 列表直接回整条数据源（host/user/pass 一起出去）",
     "src/octoever/api/routes_extraction_task.py",
     """        items.append({
            "id": did,
            "name": d.get("name") or "",
            "db_type": d.get("db_type") or "",
            "db_name": d.get("db_name") or "",
            "is_generated": bool(gen_id) and did == gen_id,
        })""",
     "        items.append(d)",
     "tests/test_extraction_target_datasource.py::TestList::test_只回白名单字段_凭据一个字都不出去"),

    ("MR1 读源无视 source.datasource_id（恒读空间默认库）",
     "src/octoever/extraction/engine_sources.py",
     '    ds_id = str(source.get("datasource_id") or "").strip()\n    return get_connector(tenant_id, ds_id or None)',
     '    return get_connector(tenant_id)',
     "tests/test_extraction_target_datasource.py::TestReadSource::test_读源走所选数据源"),

    ("MR2 关联回写用落库目标连接（多库时改到目标库的同名表）",
     "src/octoever/extraction/engine_persist.py",
     "            src_engine = _source_connector(tenant_id, source).engine",
     "            src_engine = engine",
     "tests/test_extraction_target_datasource.py::TestReadSource::test_回写落在读取源库_不是落库目标库"),

    ("MR3 建任务不校验读取源（未知 id 到读源时才 0 条）",
     "src/octoever/api/routes_extraction_task.py",
     "    _validate_source_datasource(request, task.source)\n",
     "",
     "tests/test_extraction_target_datasource.py::TestReadSource::test_建任务时读取源不存在_400"),

    ("MA1 自动表名丢掉本任务标记（回到当天所有任务共用一张表）",
     "src/octoever/extraction/engine_persist.py",
     '    return f"extract_result_{stamp}_{token}" if token else f"extract_result_{stamp}"',
     '    return f"extract_result_{stamp}"',
     "tests/test_extraction_target_datasource.py::TestAutoTableToken::test_自动表名带本任务标记"),

    ("MA2 建任务不派生标记（前端留空 ⇒ 全落当天那张共用表）",
     "src/octoever/api/routes_extraction_task.py",
     '        task.exec_settings["result_table_token"] = hashlib.md5(\n            _dedupe_key.encode()).hexdigest()[:6]',
     '        pass',
     "tests/test_extraction_target_datasource.py::TestAutoTableToken::test_建任务自动派生标记_且重发不换名"),

    ("ME3 写入口不校验目标数据源（未知 id 到落库时才炸）",
     "src/octoever/api/routes_extraction_task.py",
     """    if get_datasource_store().get(get_tenant(request), raw) is None:
        raise HTTPException(
            status_code=400,
            detail=f"数据源 {raw} 不存在（或不属于本空间），无法作为落库目标")""",
     "    return",
     "tests/test_extraction_target_datasource.py::TestWriteGate::test_跨租户的数据源_400"),
]
