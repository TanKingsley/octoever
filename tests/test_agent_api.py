"""阶段 4：`/api/v1/agent` 端点 —— 闸门、SSE 协议、托管白名单。

本文件守的是**模块能不能被关掉**与**流能不能被前端用**：
· 🔴 `agent` 关闭 ⇒ `POST /agent/run` **403**（不是流内 error、不是 200）；
· 🔴 `/agent` 页面壳与 `/agent-dist/*` **匿名可达**（漏一处 = 白屏 401）；
· SSE 的事件形状（`tool_call` / `tool_result` / `done`）与载荷字段；
· 🔴 一次提问**恰好一条**审计。

「归属表声明 == 路由上真的挂了闸」由 `test_module_routes_coverage.py` 覆盖，
这里只补它测不到的**运行时**行为。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

TENANT = "default"


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-agent-api-0123456789"
    yield
    _config.settings.jwt_secret = ""


@pytest.fixture
def _user(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create("agent_user", "Agent@12345", TENANT, role="analyst")


def _client(user: str = "agent_user", role: str = "analyst") -> TestClient:
    from octoever.auth.jwt_handler import create_token
    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, TENANT, role)}"})


def _sse_events(text: str) -> list[dict]:
    """从 SSE 响应体里解出事件列表（跳过 `:ok` 注释行）。"""
    out = []
    for block in text.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                out.append(json.loads(line[6:]))
    return out


def _stub_features(monkeypatch, feats: dict):
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features", lambda _tid: dict(feats))


# ═══════════════════════════════════════════════════════════
# 1. 🔴 闸门（用例 #1）
# ═══════════════════════════════════════════════════════════

def test_agent_run_403_when_module_disabled(_user, monkeypatch):
    """🔴 `agent` 关闭 ⇒ `POST /agent/run` **403**。

    变异：去掉 `dependencies=_GATE` ⇒ 变红（返回 200 并开始推流）。

    这条正是「独立模块 + 自己的端点」这个决定的**兑现处**：复用 `/api/v1/query/stream`
    的话，闸门挂在 `nl2sql` 上，关掉 `agent` 对这条路径**没有任何影响**。
    """
    _stub_features(monkeypatch, {"agent": False})
    r = _client().post("/api/v1/agent/run", json={"question": "你好"})
    assert r.status_code == 403, r.text
    assert "智能调度" in r.text


def test_agent_tools_403_when_module_disabled(_user, monkeypatch):
    """`GET /agent/tools` 同样在闸门之内（不是「只读就放行」）。"""
    _stub_features(monkeypatch, {"agent": False})
    r = _client().get("/api/v1/agent/tools")
    assert r.status_code == 403


def test_agent_endpoints_require_auth(monkeypatch):
    """未登录 ⇒ 401（不是 403）—— 顺序是「先鉴权、后闸门」，两者不能混。"""
    _stub_features(monkeypatch, {"agent": True})
    assert TestClient(app).get("/api/v1/agent/tools").status_code == 401


# ═══════════════════════════════════════════════════════════
# 2. 工具清单（用例 #6 的端点侧）
# ═══════════════════════════════════════════════════════════

def test_tools_endpoint_lists_available(_user, monkeypatch):
    """`nl2sql` 开 ⇒ 三个只读工具；且**只读标志要如实回传**（前端据此提示）。"""
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    body = _client().get("/api/v1/agent/tools").json()
    assert [t["name"] for t in body["tools"]] == ["sql_query", "kb_search", "kb_list"]
    assert body["count"] == 3
    assert all(t["readonly"] for t in body["tools"])
    assert body["note"] == ""


def test_tools_endpoint_says_why_when_empty(_user, monkeypatch):
    """🔴 工具集为空 ⇒ `note` 里**必须给出原因**，不是空数组了事。

    变异：`"note": "" if specs else ...` 改成 `""` ⇒ 变红。
    用户必须能区分「没开通模块」和「模型没选工具」—— 排障路径完全不同。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": False})
    body = _client().get("/api/v1/agent/tools").json()
    assert body["tools"] == [] and body["count"] == 0
    assert body["note"] and "数据问答" in body["note"]


# ═══════════════════════════════════════════════════════════
# 3. SSE 协议（用例 #13 的端点侧）
# ═══════════════════════════════════════════════════════════

@pytest.fixture
def _fake_agent(monkeypatch):
    """把 `run_agent` 换成一个脚本化的假实现（**不打桩 HTTP 与 SSE 本身**）。

    这样能测到真正属于端点的那部分：事件转发、`done` 载荷、审计。
    """
    import octoever.api.routes_agent as RA

    def _install(events: list[dict], result: dict | None = None):
        async def _fake(question, ctx, *, on_event=None):
            for e in events:
                on_event(e)
            return result or {
                "answer": "合成答案", "agent_trace": [], "tools_available": ["sql_query"],
                "note": "", "unfinished": "", "iters": 1, "elapsed_ms": 12,
            }
        monkeypatch.setattr(RA, "run_agent", _fake)

    return _install


def test_run_streams_tool_events_and_done(_user, _fake_agent, monkeypatch):
    """SSE 事件按序送达，`done` 载荷带齐前端要用的字段。

    变异：`done` 里去掉 `unfinished`（或 `agent_trace`）⇒ 变红 ——
    前端要靠它们渲染「未完成」提示与轨迹卡。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([
        {"stage": "llm_delta", "phase": "agent", "step": "0", "cand": 0,
         "reasoning": "", "text": "正在查询…"},
        {"stage": "tool_call", "tool": "sql_query", "args": "question=…", "idx": "0.0"},
        {"stage": "tool_result", "tool": "sql_query", "ok": True, "summary": "3 行",
         "elapsed_ms": 120, "idx": "0.0"},
    ])

    r = _client().post("/api/v1/agent/run", json={"question": "本月案情"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")

    events = _sse_events(r.text)
    assert [e["stage"] for e in events] == ["llm_delta", "tool_call", "tool_result", "done"]
    done = events[-1]
    for key in ("answer", "agent_trace", "tools_available", "note", "unfinished",
                "iters", "total_elapsed_ms"):
        assert key in done, f"done 载荷缺 {key}"
    assert done["answer"] == "合成答案"


def test_run_streams_error_event_on_failure(_user, _fake_agent, monkeypatch):
    """🔴 流已经开始后出错 ⇒ 只能发流内 `error` 事件（状态码改不了），且**不抛 500**。

    变异：去掉 `except Exception` ⇒ 变红（TestClient 里直接冒异常）。
    """
    import octoever.api.routes_agent as RA
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})

    async def _boom(question, ctx, *, on_event=None):
        raise RuntimeError("上游炸了")

    monkeypatch.setattr(RA, "run_agent", _boom)

    r = _client().post("/api/v1/agent/run", json={"question": "x"})
    assert r.status_code == 200, "流已开始，状态码不该变"
    events = _sse_events(r.text)
    assert events[-1]["stage"] == "error"
    assert events[-1]["code"] == "agent_failed"
    # 不把底层异常细节回给客户端
    assert "上游炸了" not in r.text


# ═══════════════════════════════════════════════════════════
# 4. 🔴 恰好一条审计（用例 #8 的端点侧）
# ═══════════════════════════════════════════════════════════

def test_exactly_one_audit_per_request(_user, _fake_agent, monkeypatch):
    """🔴 一次提问写**恰好一条**审计，动作名是「智能调度」。

    变异：去掉 `audit_action(...)` ⇒ 变红（0 条）。
    另一半（工具子查询**不写**审计）由 `record=False` 保证，
    见 tests/test_pipeline_record_flag.py::test_record_false_skips_history_and_audit。
    两条合起来才是「1 条」这个不变量。
    """
    import octoever.api.routes_agent as RA
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})

    written: list[tuple] = []
    monkeypatch.setattr(RA, "audit_action",
                        lambda request, action, detail: written.append((action, detail)))
    _fake_agent([], result={
        "answer": "答", "tools_available": ["sql_query"], "note": "", "unfinished": "",
        "iters": 2, "elapsed_ms": 5,
        "agent_trace": [{"tool": "sql_query", "args": "q", "ok": True,
                         "elapsed_ms": 88, "summary": "s"}],
    })

    _client().post("/api/v1/agent/run", json={"question": "本月案情"})

    assert len(written) == 1, f"写了 {len(written)} 条审计，应为 1 条"
    action, detail = written[0]
    assert action == "智能调度"
    # 轨迹要进 detail —— 事后复盘「模型到底调了什么」全靠它
    assert "sql_query" in detail
    # 问题原文要截断后入档（审计表不是全文存储）
    assert "本月案情" in detail


def test_audit_category_is_registered():
    """审计动作名必须在 `CATEGORY_MAP` 里有归属 —— 否则整批记录落进「其他」。

    变异：从 `audit_log.CATEGORY_MAP` 里删掉 `"智能调度"` ⇒ 变红。
    """
    from octoever.utils.audit_log import CATEGORY_ORDER, category_for_action
    assert category_for_action("智能调度") != "其他"
    assert category_for_action("智能调度") in CATEGORY_ORDER


# ═══════════════════════════════════════════════════════════
# 5. 🔴 托管白名单（用例 #3）
# ═══════════════════════════════════════════════════════════

def test_agent_page_is_anonymous_and_actually_renders():
    """🔴 `/agent` 页面壳**匿名可达**，且真的渲染得出来（200，不是 500）。

    变异：从 `_PUBLIC_EXACT` 删掉 `"/agent"` ⇒ 401 ⇒ 变红。

    为什么页面壳必须公开：模块开关的**空态只能在 SPA 内渲染** ——
    页面壳不带 Authorization（整页导航），壳里也塞不进按租户的信息。
    （`_PUBLIC_EXACT` 里那两行注释写的就是这件事。）

    🔴 断言的是 **200 而不是「非 401」**：产物没入库时这里返回的是 **500**
    （`main.py` 的 `_PAGES` 处理函数直接读文件，读不到就抛），「非 401」会把它放过 ——
    那正是这个端点最可能的故障形态。
    """
    from octoever.middleware.tenant import _PUBLIC_EXACT

    assert "/agent" in _PUBLIC_EXACT

    r = TestClient(app).get("/agent")
    assert r.status_code == 200, (
        f"/agent 返回 {r.status_code} —— 多半是 static/agent-dist/index.html 没入库"
        "（npm run build 的产物要提交）"
    )
    assert "智能调度" in r.text


def test_agent_dist_prefix_is_whitelisted():
    """🔴 `/agent-dist/` 在 `_PUBLIC_PREFIXES` 里，且该前缀下的请求真的不被 401 拦。

    变异：删掉 `_PUBLIC_PREFIXES` 里的 `"/agent-dist/"` ⇒ 变红。

    ⚠️ **诚实说明**：今天构建出来的产物只有 `.js` 与 `.css`，而 tenant 中间件下游还有一条
    「非 `/api/` 且以 `.js/.css/...` 结尾 ⇒ 放行」的兜底 —— 所以**就今天的产物而言**，
    这条白名单与那条兜底是重叠的，删掉它 js 仍能加载。本用例守的是**机制本身**
    （路径前缀的匿名可达性），不是一次现成的白屏；用的是**不带豁免后缀**的路径，
    这样删掉白名单就真的 401，而不是被兜底悄悄救回来（否则就是个空用例）。
    """
    from octoever.middleware.tenant import _PUBLIC_PREFIXES

    assert "/agent-dist/" in _PUBLIC_PREFIXES
    assert TestClient(app).get("/agent-dist/").status_code != 401


def test_agent_dist_assets_are_committed_and_served():
    """产物真的入库、且能被匿名取到 —— 这条同时守住「忘了 `npm run build` 后 `git add`」。

    变异：删掉 `src/octoever/static/agent-dist/js/*.js` ⇒ 变红。
    `main.py` 的 mount 是**有条件**的（`if agent_dist.exists()`，与 crawl/extraction 同形），
    所以产物缺失时不会报错，只会**静默没挂** → 页面 200 但 js 404 → 白屏。
    """
    import octoever

    dist = Path(octoever.__file__).parent / "static" / "agent-dist"
    js = sorted((dist / "js").glob("*.js"))
    assert js, f"{dist}/js 下没有构建产物 —— npm run build 之后请把产物提交上去"

    anon = TestClient(app)
    for f in js:
        assert anon.get(f"/agent-dist/js/{f.name}").status_code == 200


def test_agent_dist_is_mounted_and_whitelisted_together(monkeypatch, tmp_path):
    """防空转：`/agent-dist` 这个前缀**真的**有对应的 static mount。

    变异：删掉 main.py 的 mount 而只留白名单 ⇒ 变红。
    没有这条，白名单里那个字符串就是一条「以为放行了，其实没这条」的死配置
    —— 而它的失败形态正是最难查的那一种：js 404、`index.html` 200、**白屏**。
    """
    from starlette.routing import Mount

    from octoever.main import app as _app

    names = {getattr(r, "name", "") for r in _app.routes if isinstance(r, Mount)}
    assert "agent_dist" in names, (
        "main.py 没挂 /agent-dist —— 白名单放行了却没有这个静态目录，表现为白屏"
    )
