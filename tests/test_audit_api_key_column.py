"""② P1 审计 `api_key_id` 列 —— 补列幂等 + **contextvar 真的流进去了**。

本文件的存在理由（设计稿 §8.1）：P0 把 key 名写在 `detail` 自由文本里，SQL 答不出
「哪个集成方调了多少」。「能按 key 聚合」才是审计对集成方有意义的形态。

🔴 **必须跑在真 `jwt_secret` 下**（`_real_jwt` fixture）：`TenantMiddleware` 的
test-bypass 分支在 API-Key 分支**之上**（见 `middleware/tenant.py`），`jwt_secret ==
"test-bypass"` 时任何 `oct_` key 都被那层绕过 —— 那样本文件的 key 用例**全绿但什么都没测**。
（同型坑 `test_api_key_middleware.py` 的模块 docstring 已记过一次。）

🔴 **探针端点故意用「无 request 的 `audit()`」**：全仓几十处 `audit(...)` 调用点大多
手里没有 request（后台任务 / 调度器 / 库函数）。测「从一个有 request 的端点里把 id 传下去」
证明不了这些调用点 —— 而它们正是选择 contextvar 而不是加签名参数的**全部理由**。
所以这里注册的探针路由**不碰 request**，只调 `audit(...)`，与服务端那几十处同构。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.responses import JSONResponse
from starlette.routing import Route

from octoever.auth.api_key_store import get_api_key_store
from octoever.auth.user_store import UserStore
from octoever.main import app

JWT_SECRET = "test-secret-for-audit-column-tests-0123456789"

_PROBE_PATH = "/api/v1/__audit_probe__"


@pytest.fixture(autouse=True)
def _real_jwt(monkeypatch):
    """🔴 关掉测试旁路、用真密钥 —— 否则 key 那几条变成空用例（见模块 docstring）。"""
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "jwt_secret", JWT_SECRET, raising=False)
    monkeypatch.setattr(_config.settings, "test_auth_bypass", "", raising=False)


@pytest.fixture
def probe():
    """注册（并在结束时摘掉）探针路由，返回一个「发一次请求」的调用器。

    🔴 **插在 routes 首位**：app 末尾挂着 SPA 静态目录的 catch-all Mount，追加在末尾的
    路由永远匹配不到（会被静态目录先吃掉，表现为 404 —— 一个看着像「鉴权坏了」的假象）。
    路径带 `__` 前缀，不会与任何真实路由冲突。

    用完**必须摘掉**：`app` 是模块级单例，残留的路由会污染同进程里其它测试文件。
    """
    from octoever.utils.audit_log import audit as _audit

    async def _endpoint(request):
        # ⚠️ 这里**故意不读 request**（除了 tag）—— 见模块 docstring 的第 2 个 🔴。
        tag = request.headers.get("X-Probe-Tag", "t")
        _audit("probe_user", "查询", f"审计列用例:{tag}")
        return JSONResponse({"ok": True})

    route = Route(_PROBE_PATH, _endpoint, methods=["GET"])
    app.router.routes.insert(0, route)
    try:
        def _hit(headers: dict) -> None:
            r = TestClient(app, headers=headers).get(_PROBE_PATH)
            assert r.status_code == 200, f"探针端点应可访问，实得 {r.status_code}: {r.text}"

        yield _hit
    finally:
        try:
            app.router.routes.remove(route)
        except ValueError:
            pass


def _ensure_user(username: str, role: str = "analyst") -> None:
    if UserStore().get(username) is None:
        UserStore().create(username, "Dummy@12345", "default", role=role)


def _issue(username: str, name: str = "审计用例") -> tuple[str, str]:
    """签发一把 key，返回 `(key_id, 明文)`。"""
    row, plain = get_api_key_store().generate(
        username=username, tenant_id="default", name=name)
    return row["id"], plain


def _jwt_for(username: str, role: str = "analyst") -> str:
    from octoever.auth.jwt_handler import create_token
    return create_token(username, "default", role)


def _row_for(tag: str):
    """按唯一 tag 取刚写下的那行审计（避免同秒多条时的排序歧义）。"""
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import AuditLogEntry as AuditModel
    session = get_meta_session()
    try:
        return (session.query(AuditModel)
                .filter(AuditModel.detail == f"审计列用例:{tag}")
                .order_by(AuditModel.id.desc()).first())
    finally:
        session.close()


# ══════════════════════════════════════════════════════════════════
# 一、补列（模型列 / 运行期 ensure / 幂等）
# ══════════════════════════════════════════════════════════════════

def test_model_column_exists_on_live_meta_db():
    """`create_all` / `init_meta_db` 跑完后，真元数据库的 audit_log 带上该列。

    这条同时守着一个**静默**的失败模式：`AuditLog.log()` 无条件写这一列，而调用方
    `audit()` 把异常全吞（审计不能影响业务）⇒ 缺列的现场**不报错**，只是审计少行。
    """
    from sqlalchemy import inspect as sa_inspect

    from octoever.models.base import get_meta_engine
    cols = {c["name"] for c in sa_inspect(get_meta_engine()).get_columns("audit_log")}
    assert "api_key_id" in cols


def _bare_engine(tmp_path):
    """一个只含「旧版」audit_log（没有 api_key_id）的独立 SQLite。

    不复用元数据库：那里 `create_all` 已经按新模型建好带列的表，`ensure_*` 必然返回 `[]`，
    测不到「真的加上了」这条路径 —— 那种用例在功能坏掉时**照样绿**。
    """
    from sqlalchemy import create_engine, text
    eng = create_engine(f"sqlite:///{tmp_path}/bare_audit.db")
    with eng.connect() as c:
        c.execute(text(
            "CREATE TABLE audit_log ("
            "id VARCHAR(8) PRIMARY KEY, tenant_id VARCHAR(64) NOT NULL, "
            "timestamp DATETIME, user VARCHAR(64), action VARCHAR(32), "
            "detail TEXT, ip VARCHAR(45))"))
        c.commit()
    return eng


def _cols(engine, table: str) -> set[str]:
    from sqlalchemy import inspect as sa_inspect
    return {c["name"] for c in sa_inspect(engine).get_columns(table)}


def test_ensure_adds_column_then_is_noop(tmp_path):
    """补列 → 报出加上的列名；再调 → `[]`（幂等，不撞 duplicate column）。"""
    from octoever.models.utilities import ensure_audit_log_api_key_column

    eng = _bare_engine(tmp_path)
    try:
        assert "api_key_id" not in _cols(eng, "audit_log")
        assert ensure_audit_log_api_key_column(eng) == ["api_key_id"]
        assert "api_key_id" in _cols(eng, "audit_log")
        # 第二次必须是 no-op —— 这就是「重启新代码但迁移没跑」与「两者都跑」的共同路径
        assert ensure_audit_log_api_key_column(eng) == []
    finally:
        eng.dispose()


# ══════════════════════════════════════════════════════════════════
# 二、contextvar 真的流进了落库的行（本文件的核心）
# ══════════════════════════════════════════════════════════════════

def test_api_key_request_records_key_id(probe):
    """🔴 带 key 的请求 ⇒ 审计行的 `api_key_id` == **那把 key 的 id**。

    这条同时**端到端**证明了 `TenantMiddleware` 真的把 key id 写进了 scope
    （并经由 `set_api_key_context` 传给了这次请求的上下文）—— 少了这条链路的
    任何一环，这里都会是空串，而页面上看不出任何异样。
    """
    _ensure_user("audit_key")
    key_id, plain = _issue("audit_key")
    probe({"Authorization": f"Bearer {plain}", "X-Probe-Tag": "key"})

    row = _row_for("key")
    assert row is not None, "探针的审计行没写进去"
    assert row.api_key_id == key_id, (
        f"审计行的 api_key_id 应为 {key_id}，实得 {row.api_key_id!r}"
    )


def test_jwt_request_records_empty(probe):
    """JWT（真人浏览器）请求 ⇒ `api_key_id == ''`。

    🔴 空串**不是缺失数据**，而是「这次操作不是某个集成方发起的」这个事实本身。
    """
    _ensure_user("audit_jwt")
    probe({"Authorization": f"Bearer {_jwt_for('audit_jwt')}", "X-Probe-Tag": "jwt"})

    row = _row_for("jwt")
    assert row is not None
    assert row.api_key_id == "", (
        f"JWT 请求不该带 key id，实得 {row.api_key_id!r}"
    )


def test_key_then_jwt_sequential_each_correct(probe):
    """连着发「带 key」与「JWT」两次 ⇒ 各记各的（空串那侧不能被上一把 key 染上）。

    ⚠️ **这条本身抓不住「`finally` 忘了重置」**（实测确认过，别信直觉）：
    anyio 给**每个请求任务复制**一份上下文，所以在一个请求的 `dispatch` 里 set 的值
    根本回不到下一个请求的任务里 —— 拆掉重置这行，它照样绿。

    真正能判别重置的是下面 `test_dispatch_resets_key_contextvar`（同一上下文里 await）。
    留着这条是因为它钉的是**外部可见契约**：两条相邻请求的落库值必须各自正确。
    """
    _ensure_user("audit_mix")
    key_id, plain = _issue("audit_mix")

    probe({"Authorization": f"Bearer {plain}", "X-Probe-Tag": "mix_key"})
    probe({"Authorization": f"Bearer {_jwt_for('audit_mix')}", "X-Probe-Tag": "mix_jwt"})

    assert _row_for("mix_key").api_key_id == key_id
    assert _row_for("mix_jwt").api_key_id == ""


async def _await_dispatch(api_key_id: str) -> str | None:
    """在同一上下文里 `await` 一次 `_dispatch_with_tenant`，返回它**之后**的上下文值。

    🔴 关键在 `await`：它**共享调用方的上下文**（只有 `create_task` / `ensure_future`
    才复制）。所以这里能看见 dispatch 里 set 的值有没有被 `finally` 清掉 ——
    而 HTTP 路径看不见（anyio 每个请求一个任务，见上一条的说明）。
    """
    from octoever.middleware.tenant import TenantMiddleware

    class _Req:  # `_dispatch_with_tenant` 只读 `request.scope`，不需要真 Request
        scope = {"tenant_id": "default", "api_key_id": api_key_id}

    async def _next(_r):
        return "ok"

    mw = TenantMiddleware(lambda s, r, se: None)  # app 只是占位，不跑
    await mw._dispatch_with_tenant(_Req(), _next)
    import octoever.utils.audit_log as al
    return al._current_api_key.get()


def test_dispatch_resets_key_contextvar():
    """🔴 **唯一能判别 `finally` 里那次重置的用例**（变异：拆掉它 → 本用例红）。

    为什么值得单列：`_current_api_key` 会**被同任务派生的子任务继承** ——
    比如请求处理期间 `asyncio.create_task(deliver_alert(...))` 起的后台告警，
    它带着这一份上下文继续跑，之后若写审计就会记上一个与它无关的 key id。

    （`_current_tenant` 早就是同一个形状，这里只是把新变量对齐到同一纪律。）
    """
    import asyncio
    assert asyncio.run(_await_dispatch("abcdef123456")) is None, (
        "dispatch 结束后 contextvar 没被重置 —— 同任务派生的子任务会继承它"
    )
    # 反向对照：值在 dispatch **期间**确实是被设上的（否则上一条会因为「压根没设」而假绿）
    assert asyncio.run(_value_inside_dispatch("abcdef123456")) == "abcdef123456"


async def _value_inside_dispatch(api_key_id: str) -> str | None:
    """`call_next` 执行**期间**读一次上下文 —— 证明确实设上去了。"""
    from octoever.middleware.tenant import TenantMiddleware

    class _Req:
        scope = {"tenant_id": "default", "api_key_id": api_key_id}

    seen: list[str | None] = []

    async def _next(_r):
        import octoever.utils.audit_log as al
        seen.append(al._current_api_key.get())
        return "ok"

    mw = TenantMiddleware(lambda s, r, se: None)
    await mw._dispatch_with_tenant(_Req(), _next)
    return seen[0]


def test_two_keys_record_their_own_ids(probe):
    """两把 key 各自的请求 ⇒ 各记各的 id（不能都落成同一个）。"""
    _ensure_user("audit_two")
    id_a, plain_a = _issue("audit_two", name="集成A")
    id_b, plain_b = _issue("audit_two", name="集成B")
    assert id_a != id_b

    probe({"Authorization": f"Bearer {plain_a}", "X-Probe-Tag": "two_a"})
    probe({"Authorization": f"Bearer {plain_b}", "X-Probe-Tag": "two_b"})

    assert _row_for("two_a").api_key_id == id_a
    assert _row_for("two_b").api_key_id == id_b


def test_audit_entry_exposes_api_key_id(probe):
    """`AuditEntry`（列表 API 的返回形状）也带上该字段。

    只落库不回显的话，前端与管理面永远看不到它 —— 而设计稿 §8.1 的下游
    （「哪个集成调了多少」）正是靠这个字段聚合的。
    """
    from octoever.utils.audit_log import get_audit_log

    _ensure_user("audit_entry")
    key_id, plain = _issue("audit_entry")
    probe({"Authorization": f"Bearer {plain}", "X-Probe-Tag": "entry"})

    entries = get_audit_log().list(limit=200)
    hit = [e for e in entries if e.detail == "审计列用例:entry"]
    assert hit, "列表接口没返回探针写下的那行"
    assert hit[0].api_key_id == key_id
