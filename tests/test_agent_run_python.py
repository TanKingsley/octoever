"""`run_python`（代码沙箱工具）的判据 —— 设计稿 `docs/agent-compute-sandbox-design.md` §4.2 / §4.6。

## 本文件守的四条不变式（每条都会**静默**出错）

1. 🔴 **空间 opt-in 缺键 = 关**。按常规加工具（只靠 `space_toggleable`）会让
   **所有存量空间**在升级后多出一个能跑任意 Python 的工具，且界面上没有任何红灯。
2. 🔴 **装配与执行是两道闸**。`build_tools` 不装 ≠ 执行路径也会拒绝 —— 审批恢复、
   评测回放等路径可能拿到一个不在本轮工具集里的 `ToolSpec`。
3. 🔴 **日配额判上限与自增必须在同一把锁里**，且**跨日要重置**。分开写 ⇒ 并发
   静默超发；不重置 ⇒ 第二天仍然说"今天已用完"。
4. 🔴 **沙箱的任何失败都不许变成"假设已经跑过"**。未就绪 / 忙 / 超时各回一句
   **模型能照做**的中文，⛔ 不是抛异常，也不是含糊的"工具失败"。

⚠️ 附件根一律重定向到 `tmp_path`（同 `test_agent_file_export.py`）：
⛔ 绝不让用例往仓库真实的 `data/` 里写东西。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from octoever.agent import attachments as A
from octoever.agent import sandbox as S
from octoever.agent import tools as T
from octoever.agent.registry import ToolCtx

TENANT = "t-runpy"
USER = "u-runpy"
CONV = "c-runpy-1"


# ── 夹具 ──────────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    """钉住模块闸门与停用表：不钉会去读真租户库，而两条都是 fail-open 的
    ⇒ 用例照样绿，走的却不是真实环境那条路。"""
    import octoever.utils.tenant_features as tf
    import octoever.utils.tenant_mcp_ext as tme

    monkeypatch.setattr(tf, "get_features",
                        lambda _tid: {"agent": True, "nl2sql": False,
                                      "crawl": False, "extraction": False})
    monkeypatch.setattr(tme, "builtin_tools_off", lambda _tid: frozenset())


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """把附件的 `data/` 根改到 `tmp_path`。"""
    monkeypatch.setattr(A, "settings", SimpleNamespace(project_root=tmp_path))
    return tmp_path


@pytest.fixture
def tenant():
    """建一个空间，并把它拨到**关**（每个用例从同一个起点出发）。"""
    from octoever.utils.agent_config_store import get_agent_config_store
    from octoever.utils.tenant_store import get_tenant_store

    store = get_tenant_store()
    if not store.exists(TENANT):
        store.create(TENANT, "代码执行测试", "")
    get_agent_config_store().set_run_python_on(TENANT, False)
    return TENANT


@pytest.fixture
def opt_in(tenant):
    from octoever.utils.agent_config_store import get_agent_config_store

    get_agent_config_store().set_run_python_on(tenant, True)
    return tenant


def _ctx(rows: list[dict] | None = None, **kw) -> ToolCtx:
    return ToolCtx(tenant_id=TENANT, username=USER, conversation_id=CONV,
                   query_results=list(rows or []), **kw)


OK = {"ok": True, "run_id": "r-test", "exit_code": 0, "duration_ms": 3,
      "timeout_s": 10, "stdout": "hello\n", "stderr": "",
      "stdout_truncated": False, "stderr_truncated": False,
      "timed_out": False, "files": [], "skipped": []}


def _fake_run(monkeypatch, result=None, calls=None):
    async def _run(code, datasets=None, timeout_s=None):
        if calls is not None:
            calls.append({"code": code, "datasets": datasets, "timeout_s": timeout_s})
        return dict(result if result is not None else OK)

    monkeypatch.setattr(S, "run_code", _run)


def _run(args: dict, ctx: ToolCtx) -> str:
    return asyncio.run(T._run_python(args, ctx))


# ── 开关：缺键即关 ────────────────────────────────────────────────────────────

def test_开关只认字面_True():
    """`1` / `"true"` 都不算开 —— 放宽成"真值即开"会让手改过的库静默打开执行面。"""
    from octoever.utils.agent_config_store import run_python_on_of

    assert run_python_on_of({}) is False
    assert run_python_on_of(None) is False
    assert run_python_on_of({"run_python_on": 1}) is False
    assert run_python_on_of({"run_python_on": "true"}) is False
    assert run_python_on_of({"run_python_on": True}) is True


def test_build_tools_默认不装_run_python(tenant):
    names = [s.name for s in T.build_tools(TENANT, _ctx())]
    assert "run_python" not in names
    # 其它 agent 桶工具照旧 —— 这不是"整桶没装"
    assert "file_export" in names and "dataset_filter" in names


def test_开通后才装配且仍在_file_export_之前(opt_in):
    names = [s.name for s in T.build_tools(TENANT, _ctx())]
    assert "run_python" in names
    assert names.index("run_python") < names.index("file_export")
    assert names[-2:] == ["file_export", "report_generate"]


def test_未开通时_handler_拒绝且不调沙箱(tenant, monkeypatch):
    calls: list[dict] = []
    _fake_run(monkeypatch, calls=calls)
    out = _run({"code": "print(1)"}, _ctx())
    assert "没有开通" in out
    assert calls == [], "开关关着却把代码送进了沙箱"


# ── 配额 ──────────────────────────────────────────────────────────────────────

def test_配额用尽后拒绝且不再调沙箱(opt_in, monkeypatch):
    import octoever.config as cfg

    monkeypatch.setattr(cfg.settings, "agent_run_python_daily_limit", 1)
    # 把记录拨到"昨天"，保证今天从 0 开始（元库在每个用例前清空，这里只是显式声明）
    from octoever.utils.agent_config_store import get_agent_config_store

    get_agent_config_store().take_run_python_quota(TENANT, 10 ** 9, day="1970-01-01")
    calls: list[dict] = []
    _fake_run(monkeypatch, calls=calls)

    first = _run({"code": "print(1)"}, _ctx())
    second = _run({"code": "print(2)"}, _ctx())
    assert "hello" in first
    assert "已用完（1/1）" in second
    assert len(calls) == 1, "配额用尽之后又把代码送进了沙箱"


def test_配额跨日重置(tenant):
    from octoever.utils.agent_config_store import get_agent_config_store

    store = get_agent_config_store()
    assert store.take_run_python_quota(TENANT, 1, day="2026-11-07") == (True, 1, 1)
    assert store.take_run_python_quota(TENANT, 1, day="2026-11-07") == (False, 1, 1)
    # 🔴 第二天必须重新放行 —— 不是"用到上限就永久拒绝"
    assert store.take_run_python_quota(TENANT, 1, day="2026-11-08") == (True, 1, 1)


# ── 数据注入与失败话术 ────────────────────────────────────────────────────────

def test_qid_不存在时给可操作错误(opt_in, monkeypatch):
    calls: list[dict] = []
    _fake_run(monkeypatch, calls=calls)
    out = _run({"code": "print(1)", "datasets": ["q9"]}, _ctx())
    assert "没有结果编号 q9" in out
    assert calls == []


def test_登记簿注入为_csv_数据且单元格_json_化(opt_in, monkeypatch):
    calls: list[dict] = []
    _fake_run(monkeypatch, calls=calls)
    rows = [{"qid": "q1", "columns": ["区域", "金额"],
             "rows": [["华东", 10], ["华南", object()]]}]
    _run({"code": "print(1)", "datasets": ["q1"]}, _ctx(rows))
    ds = calls[0]["datasets"]
    assert ds["q1"]["columns"] == ["区域", "金额"]
    assert ds["q1"]["rows"][0] == ["华东", 10]
    # ⚠️ Decimal / datetime 之类直接 json.dumps 会抛 ⇒ 必须转成字符串
    assert isinstance(ds["q1"]["rows"][1][1], str)


def test_产物落进会话附件并如实回报(opt_in, sandbox, monkeypatch):
    _fake_run(monkeypatch, result={**OK, "files": [
        {"name": "sub/result.csv", "size": 8, "data": b"a,b\n1,2\n"},
    ]})
    out = _run({"code": "print(1)"}, _ctx())
    assert "已作为文件放进本次对话" in out
    assert "result.csv" in out
    loaded = A.AgentAttachmentStore(TENANT, USER, CONV).load()
    assert [r["filename"] for r in loaded] == ["result.csv"]


def test_沙箱未就绪不假设已经执行(opt_in, monkeypatch):
    _fake_run(monkeypatch, result={"ok": False, "error_kind": "not_ready",
                                   "error": "sandbox socket missing"})
    out = _run({"code": "print(1)"}, _ctx())
    assert "没有启动" in out
    assert "不要反复重试" in out


def test_沙箱忙不假设已经执行(opt_in, monkeypatch):
    _fake_run(monkeypatch, result={"ok": False, "error_kind": "busy",
                                   "error": "locked"})
    out = _run({"code": "print(1)"}, _ctx())
    assert "正忙" in out and "没有执行" in out


def test_超时结果如实标注不完整(opt_in, monkeypatch):
    _fake_run(monkeypatch, result={**OK, "timed_out": True, "exit_code": -9,
                                   "stdout": "partial"})
    out = _run({"code": "print(1)"}, _ctx())
    assert "执行超时" in out and "结果**不完整**" in out


# ── 超管开关：只改名字不许关掉它 ──────────────────────────────────────────────

def test_超管只改名字不会关掉开关(opt_in):
    """`None` = 这一次不动它。写成 `bool(req.run_python_on)` 会把"没表态"变成关。"""
    import octoever.config as cfg
    from fastapi.testclient import TestClient
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app
    from octoever.utils.agent_config_store import get_agent_config_store

    cfg.settings.jwt_secret = "test-secret-for-run-python-tests-0123456789"
    UserStore().create("runpy_super", "Dummy@12345", TENANT, role="super_admin")
    token = create_token("runpy_super", TENANT, "super_admin")
    client = TestClient(app, headers={"Authorization": f"Bearer {token}"})

    r = client.put(f"/api/v1/admin/tenants/{TENANT}", json={"name": "改个名字"})
    assert r.status_code == 200, r.text
    assert r.json()["run_python_on"] is True
    assert get_agent_config_store().run_python_on(TENANT) is True

    r = client.put(f"/api/v1/admin/tenants/{TENANT}", json={"run_python_on": False})
    assert r.status_code == 200, r.text
    assert r.json()["run_python_on"] is False
    assert get_agent_config_store().run_python_on(TENANT) is False


# ── 变异清单（跑法：.venv/bin/python scripts/mutate.py tests/test_agent_run_python.py） ──

MUTATIONS = [
    ("RP-1 开关缺键被当成开（新工具默认出现在所有空间）",
     "src/octoever/utils/agent_config_store.py",
     "    return raw.get(_RUN_PYTHON_SUBKEY) is True\n",
     "    return True\n",
     "tests/test_agent_run_python.py::test_开关只认字面_True"),

    ("RP-2 装配层不再判 opt-in（默认就给所有人装）",
     "src/octoever/agent/tools.py",
     "        if _run_python_on(tenant_id):\n            specs += [RUN_PYTHON]\n",
     "        if True:\n            specs += [RUN_PYTHON]\n",
     "tests/test_agent_run_python.py::test_build_tools_默认不装_run_python"),

    ("RP-3 执行层不再复验 opt-in（装配关了仍能执行）",
     "src/octoever/agent/tools.py",
     "    if not store.run_python_on(ctx.tenant_id):\n",
     "    if False:\n",
     "tests/test_agent_run_python.py::test_未开通时_handler_拒绝且不调沙箱"),

    ("RP-4 配额上限不再拦（无限次执行）",
     "src/octoever/utils/agent_config_store.py",
     "            if used >= cap:\n",
     "            if False:\n",
     "tests/test_agent_run_python.py::test_配额用尽后拒绝且不再调沙箱"),

    ("RP-5 配额不跨日重置（第二天仍说今天已用完）",
     "src/octoever/utils/agent_config_store.py",
     '            if isinstance(rec, dict) and rec.get("date") == today:\n',
     "            if isinstance(rec, dict):\n",
     "tests/test_agent_run_python.py::test_配额跨日重置"),

    ("RP-6 超管更新把 None 当成关闭（改名字顺手关掉执行面）",
     "src/octoever/admin/tenant_routes.py",
     "    if req.run_python_on is not None:\n",
     "    if True:\n",
     "tests/test_agent_run_python.py::test_超管只改名字不会关掉开关"),
]
