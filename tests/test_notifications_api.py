"""站内通知中心 · **端点层**（`api/routes_notifications.py`）。

四件事在这里被钉住：

1. **作用域**：列出来、改得到的**只有自己的行**（越权读、越权写各一条）；
2. **所有权才是真守卫**：角色门只是最低限度（`viewer`），
   别人的 id 传进来是 `updated == 0` 而**不是** 403 —— 不把「别人的 id」与
   「不存在的 id」区分开（那两件事可被枚举出来）。
3. **`_current_user` 三份逐字相同**（AST 闸门）：本仓既定做法是照抄，
   代价靠这条闸门兜住。
4. **平台面**：`/api/v1/notifications` 在 `NON_MODULE_ROUTES` 里、**不挂模块闸**。
   （双向一致性由 `tests/test_module_routes_coverage.py` 承担；这里只钉**归属意图**，
   让「有人顺手把它挪进 MODULE_ROUTES」当场红在一条说得清的用例上。）

🔴 本仓铁律：**没红的用例是空用例** —— 每条 docstring 里写明变异。

⚠️ 借 `test_agent_await_event.py` 的 `_api` / `_api_user` / `_jwt_secret`（真 TestClient +
真 JWT + 真 meta SQLite）：**不打桩 store**，因为本文件要断言的正是「库里到底有没有
那一行、改没改动它」。
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from octoever.alerts.inbox import InboxItem, NotificationInbox, dedupe_key_of

from tests.test_agent_await_event import (  # noqa: F401  (fixture 也在这个名单里)
    TENANT,
    _api,
    _api_user as _api_user_fixture,
)
from tests.test_agent_await_event import _jwt_secret as _jwt_secret_fixture

_api_user = _api_user_fixture
_jwt_secret = _jwt_secret_fixture

ME = "await_user"          # `_api_user` 建的那个用户 == `_api()` 的默认身份
OTHER = "someone_else"


# ═══════════════════════════════════════════════════════════
#  脚手架
# ═══════════════════════════════════════════════════════════

def _seed(owner: str, *, task_id: str, kind: str = "completed",
          ref: str = "") -> str:
    """往某个人的收件箱真写一行，返回它的 id（读回来拿）。"""
    box = NotificationInbox(TENANT, owner)
    box.add(InboxItem(
        tenant_id=TENANT, owner=owner, kind=kind, task_id=task_id,
        title=f"标题 {task_id}", body="正文", ref_id=ref,
        dedupe_key=dedupe_key_of(kind, task_id, ref),
    ))
    row = box.list(page_size=1)["items"][0]
    return row["id"]


def _unread(owner: str = ME) -> int:
    return NotificationInbox(TENANT, owner).unread_count()


# ═══════════════════════════════════════════════════════════
#  1. 作用域：只看得到 / 只改得动自己的行
# ═══════════════════════════════════════════════════════════

def test_list_returns_only_my_rows(_api_user):
    """列出来的是**我的**行，邻居用户与邻居租户的行都不在里面。

    变异：`_box` 里把 owner 写死（或改成 `""`）⇒ 别人的行进来了 ⇒ 本条红。
    ⚠️ 两个邻居都造：只造同租户的邻居时，「tenant 过滤丢了」这个变异**打不红**。
    """
    _seed(ME, task_id="t_mine")
    _seed(OTHER, task_id="t_other")
    NotificationInbox("other_tenant", ME).add(InboxItem(
        tenant_id="other_tenant", owner=ME, kind="completed", task_id="t_tenant",
        title="x", body="", ref_id="", dedupe_key="terminal:t_tenant"))

    r = _api().get("/api/v1/notifications")

    assert r.status_code == 200, r.text
    body = r.json()
    assert [i["task_id"] for i in body["items"]] == ["t_mine"]
    assert body["total"] == 1
    assert set(body) == {"items", "total", "page", "page_size"}


def test_the_payload_is_a_narrow_projection(_api_user):
    """单行载荷**不回吐** `dedupe_key` / `tenant_id` / `owner_user_id`。

    变异：把 `_row_to_dict` 换成 `{c.name: … for c in row.__table__.columns}`
    ⇒ 泄漏 ⇒ 本条红。（作用域是隐含的；回吐它们等于给前端一个「可以按 owner
    过滤」的错觉。）
    """
    _seed(ME, task_id="t1")
    row = _api().get("/api/v1/notifications").json()["items"][0]

    assert set(row) == {"id", "kind", "task_id", "ref_id", "title", "body",
                        "read_at", "created_at"}
    assert row["read_at"] is None, "NULL = 未读（本仓状态迁移一律用时间戳表达）"


def test_i_cannot_mark_someone_elses_row_read(_api_user):
    """🔴 拿别人的 id 去标已读 ⇒ **`updated == 0`**，且对方那行仍未读。

    ⚠️ 判据是 `updated` 而**不是** 403：两种设计都能"挡住"，但 403 会把
    「这是别人的 id」与「这个 id 不存在」**区分开**（可枚举）。本仓要的是**一律 0**。

    变异：`NotificationInbox._mark` 里去掉 `_scoped`（直接按 id 更新）⇒
    `updated == 1` 且对方那行被标掉 ⇒ 本条红。**这是越权写**，比越权读严重。
    """
    victim_id = _seed(OTHER, task_id="t_victim")

    r = _api().post("/api/v1/notifications/read", json={"ids": [victim_id]})

    assert r.status_code == 200, r.text
    assert r.json()["updated"] == 0, (
        "别人的 id 改动了别人的行 —— 越权写（而且 updated 的值会泄漏它存不存在）")
    assert _unread(OTHER) == 1, "对方那行被标成已读了"


# ═══════════════════════════════════════════════════════════
#  2. 未读数 / 标已读
# ═══════════════════════════════════════════════════════════

def test_unread_count_is_its_own_light_endpoint(_api_user):
    """未读数是**独立端点**且只数本人的（⛔ 不许搭在列表响应里）。

    搭在一起的代价具体：轮询的是未读数（每个标签页每 30s 一次），
    而列表只在抽屉打开时取一次 ⇒ 每 30s 拉 20 行 JSON × 每个标签页。

    变异：`unread_count` 的 `read_at.is_(None)` 过滤去掉 ⇒ 恒等于总行数 ⇒ 红。
    """
    _seed(ME, task_id="t1")
    _seed(ME, task_id="t2")
    _seed(OTHER, task_id="t3")

    assert _api().get("/api/v1/notifications/unread-count").json() == {"count": 2}


def test_mark_read_then_unread_count_drops(_api_user):
    """标一条 ⇒ 未读数降 1；再标同一批 ⇒ `updated == 0`（幂等）。

    变异：`_mark` 去掉 `read_at.is_(None)` 过滤 ⇒ 第二次也回 1 ⇒ 本条红。
    """
    rid = _seed(ME, task_id="t1")
    _seed(ME, task_id="t2")
    api = _api()

    assert api.post("/api/v1/notifications/read", json={"ids": [rid]}).json() == {"updated": 1}
    assert api.get("/api/v1/notifications/unread-count").json() == {"count": 1}
    assert api.post("/api/v1/notifications/read", json={"ids": [rid]}).json() == {"updated": 0}


def test_read_all_only_touches_mine(_api_user):
    """`read-all` 只碰本人的行。

    变异：`_mark` 的 `ids is None` 分支不过 `_scoped` ⇒ 把邻居的也标了 ⇒ 本条红。
    """
    _seed(ME, task_id="t1")
    _seed(ME, task_id="t2")
    _seed(OTHER, task_id="t3")

    assert _api().post("/api/v1/notifications/read-all").json() == {"updated": 2}
    assert _unread(ME) == 0
    assert _unread(OTHER) == 1


def test_an_empty_ids_list_marks_nothing(_api_user):
    """`{"ids": []}` ⇒ `updated == 0`（⛔ 绝不能退化成「全部已读」）。

    ⚠️ 这条走的是**端点**：`mark_read([])` 这一路上有两处可能把它读成「全部」
    （路由的 `ids[:_MAX_IDS]` 与仓库的 `if not ids: return 0`），
    端点版保证两处都还在。变异：删掉仓库里那句提前返回 ⇒ 本条红。
    """
    _seed(ME, task_id="t1")
    _seed(ME, task_id="t2")

    assert _api().post("/api/v1/notifications/read", json={"ids": []}).json() == {"updated": 0}
    assert _unread(ME) == 2


def test_a_bad_body_is_a_400_not_a_500(_api_user):
    """`ids` 不是数组 ⇒ 400（不是 500，也不是静默当成全部）。

    变异：去掉路由里那个 `isinstance(ids, list)` 判断 ⇒ `_mark` 对字符串
    `"abc"` 走 `[str(i) for i in ids]` ⇒ 按字符拆成 `['a','b','c']` ⇒ 200 + 0，本条红。
    """
    r = _api().post("/api/v1/notifications/read", json={"ids": "abc"})
    assert r.status_code == 400, r.text


def test_page_size_is_capped(_api_user):
    """`page_size` 超过 100 ⇒ 422（本表每用户只有 200 条保留上限，见 `_RETENTION`）。

    变异：把 `le=_MAX_PAGE_SIZE` 去掉 ⇒ 200 ⇒ 本条红。
    """
    assert _api().get("/api/v1/notifications?page_size=101").status_code == 422


def test_the_batch_cap_actually_truncates(_api_user, monkeypatch):
    """🔴 批量标已读的 id 列表**真的会被截断**。

    ⚠️ **为什么把上限调到 2**：真值 500 与保留上限 200 的关系决定了它在生产上
    **永远不可能被触发**（一个用户最多 200 行）。所以拿真值写用例只能是空用例；
    把上限临时调到 2，验的是**那行切片在不在**（删掉 `ids[:_MAX_IDS]` ⇒ 3 行全被标
    ⇒ 本条红），而不是验那个数字。数字由 `test_the_batch_cap_is_documented` 单独钉。

    变异：删掉路由里的 `[:_MAX_IDS]` ⇒ `updated == 3` ⇒ 红。
    """
    from octoever.api import routes_notifications as mod

    monkeypatch.setattr(mod, "_MAX_IDS", 2)
    ids = [_seed(ME, task_id=f"t{i}") for i in range(3)]

    assert _api().post("/api/v1/notifications/read", json={"ids": ids}).json() == {"updated": 2}
    assert _unread(ME) == 1, "截断之后应该还剩一条未读"


def test_the_batch_cap_is_documented():
    """批量上限 = 500（与 crawl 的 `ids[:500]` 同口径，⛔ 别各写一个数）。

    ⚠️ 这条只是**钉子**：改这个数是有意的行为变更，改的时候要顺手来改这里
    （以及上面那条用例里那段「为什么在测试里调小」的说明）。
    """
    from octoever.api.routes_notifications import _MAX_IDS, _MAX_PAGE_SIZE

    assert (_MAX_IDS, _MAX_PAGE_SIZE) == (500, 100)


# ═══════════════════════════════════════════════════════════
#  3. 身份与角色
# ═══════════════════════════════════════════════════════════

def test_current_user_never_falls_back_to_the_empty_string():
    """🔴 取不到用户名 ⇒ **400**，绝不回落空串。

    空串在本仓的语义是**租户级**（`models/alerts.py` 的 `AlertChannel`），
    而收件箱不存在租户级行 ⇒ 回落空串会把这四个端点变成 500，
    而真正的原因（没识别出用户）只剩日志里一句。

    变异：`return username` 改成 `return username or ""` ⇒ 本条红。
    """
    from fastapi import HTTPException
    from starlette.requests import Request

    from octoever.api.routes_notifications import _current_user

    bare = Request({"type": "http", "method": "GET", "path": "/",
                    "headers": [], "query_string": b""})
    with pytest.raises(HTTPException) as ei:
        _current_user(bare)
    assert ei.value.status_code == 400


@pytest.mark.parametrize("method,path,body", [
    ("get", "/api/v1/notifications", None),
    ("get", "/api/v1/notifications/unread-count", None),
    ("post", "/api/v1/notifications/read", {"ids": []}),
    ("post", "/api/v1/notifications/read-all", None),
], ids=["list", "unread-count", "read", "read-all"])
def test_a_role_outside_the_table_is_403(_api_user, method, path, body):
    """角色门是 `viewer`（最低档），但**不在档位表里的角色**要被拒。

    平台面没有模块闸 ⇒ 角色门是这里唯一的一道 **HTTP 层**的门
    （真正的守卫是作用域，见文件头）。

    🔴 **四个端点各跑一遍，⛔ 不许只测一个**：`_require_role` 是**逐端点**写的
    （不是 router 级 `dependencies=`），一个端点上漏掉它，另一个端点照样 403 ——
    只测列表那条闸门会**看不见**漏掉的那三个（实测：去掉 `/unread-count` 与
    `/read-all` 上的调用，只测列表的版本全绿）。

    变异：去掉任意一个端点上的 `_require_role(request, "viewer")` ⇒ 对应那一条红。
    """
    _seed(ME, task_id="t1")
    api = _api(user=ME, role="nobody")
    r = (api.get(path) if method == "get" else api.post(path, json=body))
    assert r.status_code == 403, r.text


def test_the_three_current_user_copies_are_verbatim():
    """🔴 `_current_user` 的三份拷贝必须**逐字相同**（AST，不是 grep）。

    本仓既定做法是照抄而不是跨 router 导私有名（那会造出 router→router 耦合）。
    照抄的代价就是漂移 —— 这条闸门把「照抄」变成「不许漂」。

    🔴 **比的是「语句」，不含 docstring** —— 三份的 docstring 是**刻意不同**的
    （每份讲自己那一半的作用域：个人渠道 / agent 会话 / 今天这个收件箱）。
    第一版把整段 `ast.unparse` 拿来比，于是这条用例在**它该绿的时候是红的**
    （三个 docstring 天然不同）—— 一条永远红的闸门和不存在的闸门一样没用。
    判据是「取值 → 判空 → 抛 400 → 返回」这四步，措辞各写各的。

    变异：任意一份里的 `or ''` 换个写法（比如把 `if not username:` 改成
    `if username is None:`）⇒ 三条里有一条不同 ⇒ 红。
    """
    def _body(mod_path: str) -> str:
        tree = ast.parse(Path(mod_path).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "_current_user":
                body = list(node.body)
                if (body and isinstance(body[0], ast.Expr)
                        and isinstance(body[0].value, ast.Constant)
                        and isinstance(body[0].value.value, str)):
                    body = body[1:]          # ← 摘掉 docstring（见 docstring）
                return "\n".join(ast.unparse(s) for s in body)
        raise AssertionError(f"{mod_path} 里没有 _current_user")

    copies = {
        p: _body(p) for p in (
            "src/octoever/api/routes_alerts.py",
            "src/octoever/api/routes_agent.py",
            "src/octoever/api/routes_notifications.py",
        )
    }
    assert len(set(copies.values())) == 1, (
        "三份 `_current_user` 已经漂开了 —— 判据是「取不到必须报错、绝不回落空串」，"
        "三处都要是同一个：\n" + "\n".join(f"{k}:\n{v}\n" for k, v in copies.items()))


# ═══════════════════════════════════════════════════════════
#  4. 平台面归属
# ═══════════════════════════════════════════════════════════

def test_the_inbox_is_a_platform_route_not_an_agent_route():
    """`/api/v1/notifications` 属 `NON_MODULE_ROUTES`（**平台设施**层）。

    归 agent 模块的话，关掉智能调度会顺手 403 掉一条与它无关的读路径 ——
    用户**已经收到**的那条通知会突然看不见。与它的同胞 `/api/v1/alerts`
    （外发告警）同层：一个管发出去了、一个管收到了什么。

    变异：把它挪进 `MODULE_ROUTES["agent"]`（或给端点挂上
    `require_module("agent")`）⇒ 本条红；同时 `test_module_routes_coverage.py`
    的双向一致性也会红（两道闸门指向同一件事是有意的）。
    """
    from octoever.cost.store import MODULE_ROUTES, NON_MODULE_ROUTES, matches_module

    assert matches_module("/api/v1/notifications", NON_MODULE_ROUTES)
    for mod, prefixes in MODULE_ROUTES.items():
        for p in ("/api/v1/notifications", "/api/v1/notifications/unread-count",
                  "/api/v1/notifications/read", "/api/v1/notifications/read-all"):
            assert not matches_module(p, prefixes), f"{p} 被算进了 {mod} 模块"
