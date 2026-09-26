"""C 批 #1 / #1b：两个「把 body 里**每个**键无条件 `setattr` 到 ORM 行」的端点。

### 这两条债修的是什么

`PUT /extraction/tasks/{id}` 与 `POST /extraction/tasks/{id}/results/{rid}` 此前把
请求体整份转给 store，store 里两处循环只过滤 `hasattr(row, k) and not k.startswith("_")`
⇒ 调用方可以写 **`status`** 与 **`tenant_id`**：

- 写 `status` = 把一条已终结的任务改回 `pending` ⇒ **重跑已终结任务**（`claim_task`
  的乐观锁前提正是 `WHERE status IN ('pending','paused','failed','partial')`）。
- 写 `tenant_id` = **把任务/结果迁到别的租户**。

修法：store 的这两个方法加 `allowed_fields`（默认 `None` = 内部行为逐字不变），
**白名单落在路由层**（内部调用者要写十余个字段，写进 store 默认值就打断引擎）。
未知键 ⇒ **400 且点名**（⛔ 不静默丢弃 —— 静默丢弃的症状是"看着成功、其实没生效"）。

### 本文件的判据为什么是"整行快照"而不是"看 status 变了没"

挑几个字段看会漏掉"另一处循环没修"这一类缺陷（本方法有**两处**循环：ORM 行 + 内存副本，
只修一处就是"库里改了、界面还是旧的"）。所以一律比**整行所有列**，并**同时**读
`store.get_task()`（它读的正是内存副本）。

### 变异说明写在每条 docstring 里 —— 本仓铁律：**没红的用例是空用例**
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from octoever.extraction.store import (
    PUT_EDITABLE_FIELDS,
    RESULT_EDITABLE_FIELDS,
    ExtractionTask,
    get_extraction_store,
)

_FE_SRC = Path(__file__).resolve().parents[1] / "frontend-extraction" / "src"

JWT_SECRET = "test-secret-for-put-whitelist-0123456789"


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET


def _client(user: str, role: str = "analyst"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    UserStore().create(user, "Analyst@12345", "default", role=role)
    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, 'default', role)}"})


# ── 整行快照（所有列）────────────────────────────────────────

def _snapshot(model, **filters) -> dict:
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        row = session.query(model).filter_by(**filters).one()
        return {c.name: getattr(row, c.name) for c in model.__table__.columns}
    finally:
        session.close()


def _snap_task(task_id: str, tenant: str = "default") -> dict:
    from octoever.models.extraction import ExtractionTask as ET
    return _snapshot(ET, id=task_id, tenant_id=tenant)


def _snap_result(result_id: str, tenant: str = "default") -> dict:
    from octoever.models.extraction import ExtractionResult as ER
    return _snapshot(ER, id=result_id, tenant_id=tenant)


def _mk_task(name: str = "已终结任务", status: str = "completed") -> tuple:
    """建一条任务行（**落库**，同 `store._tasks` 副本）。返回 (store, task)。"""
    store = get_extraction_store("default")
    t = store.create_task(ExtractionTask(name=name, status=status))
    return store, t


def _mk_result(task_id: str, rid: str = "res_1") -> None:
    get_extraction_store("default").append_result(
        task_id, {"id": rid, "status": "success", "extracted": {"a": 1}, "index": 0})


# ═══════════════════════════════════════════════════════════
#  #1  PUT /extraction/tasks/{id}
# ═══════════════════════════════════════════════════════════

def test_status_cannot_be_edited_through_the_api(_jwt_secret):
    """🔴 头条：改 `status` ⇒ **400 且点名**，库里那一行**逐列**未动。

    这条直接对应"重跑已终结任务"：`claim_task` 只认 `pending/paused/failed/partial`，
    把 `completed` 改回 `pending` 就等于给它开了重跑的门。

    变异：① 删掉路由里的 `unknown` 判断 ⇒ 200 ⇒ 红；② 把 `status` 加进
    `PUT_EDITABLE_FIELDS` ⇒ 200 ⇒ 红；③ 只修 ORM 那处循环、不修内存副本
    ⇒ 快照相等但 `get_task().status` 变了 ⇒ 红。
    """
    store, t = _mk_task()
    before = _snap_task(t.id)

    r = _client("wl_status").put(f"/api/v1/extraction/tasks/{t.id}", json={"status": "pending"})

    assert r.status_code == 400, r.text
    assert "status" in r.json()["detail"], r.json()      # 点名，别只说"不支持"
    assert _snap_task(t.id) == before, "整行不许有任何一个列被改动"
    assert store.get_task(t.id).status == "completed", "内存副本也必须没被动过"


def test_tenant_id_cannot_be_edited_through_the_api(_jwt_secret):
    """迁租户这条路必须封死（与改 `status` 同一处缺口，但后果是**跨租户**）。

    变异：同 `test_status_cannot_be_edited_through_the_api`（任一处放宽即红）。
    """
    _, t = _mk_task(name="不该被迁走")
    before = _snap_task(t.id)

    r = _client("wl_tenant").put(f"/api/v1/extraction/tasks/{t.id}",
                                 json={"tenant_id": "someone_else"})

    assert r.status_code == 400, r.text
    assert "tenant_id" in r.json()["detail"], r.json()
    assert _snap_task(t.id) == before
    # 🔴 原租户还在：别只看"新租户里没有" —— 那在"行被删了"时也成立
    assert _snap_task(t.id)["tenant_id"] == "default"


def test_name_and_exec_settings_still_apply(_jwt_secret):
    """白名单里的两个键**必须照样能改**（否则本批就是"把端点关掉"而不是"收窄"）。

    变异：把白名单写窄（只留 `name`）⇒ `exec_settings` 那半边 400 ⇒ 红。
    """
    store, t = _mk_task(name="改名前")
    c = _client("wl_edit")

    assert c.put(f"/api/v1/extraction/tasks/{t.id}", json={"name": "改名后"}).status_code == 200
    r = c.put(f"/api/v1/extraction/tasks/{t.id}",
              json={"exec_settings": {"conflict_strategy": "overwrite"}})
    assert r.status_code == 200, r.text

    row = _snap_task(t.id)
    assert row["name"] == "改名后"
    assert row["exec_settings"]["conflict_strategy"] == "overwrite"
    assert store.get_task(t.id).name == "改名后"      # 内存副本同步了


#: 四种"不是 JSON 对象"的体。⚠️ **空体那一格是本批顺手补的**：
#: 此前 `PUT` 不带 body ⇒ `await request.json()` 抛 `JSONDecodeError` ⇒ **500**。
_NOT_AN_OBJECT = [
    ("", "空体"), ("null", "null"), ("[1, 2]", "数组"), ('"abc"', "字符串"),
]


@pytest.mark.parametrize("raw,what", _NOT_AN_OBJECT, ids=[w for _, w in _NOT_AN_OBJECT])
def test_non_object_body_is_rejected(_jwt_secret, raw, what):
    """请求体不是对象 ⇒ **400 且说的是"必须是 JSON 对象"**。

    ⚠️ 判据必须带上**那句话**，不能只看状态码：
    - `null`：少了 `isinstance(body, dict)` ⇒ `set(None)` ⇒ **500**；
    - 数组 / 字符串：`set([1,2])`＝`{1,2}`、`set("abc")`＝`{'a','b','c'}`
      会被当成**键集**，报出「不支持更新这些字段：[1, 2]」—— 状态码是 400，
      但**调用方照着这条改也改不对**（那根本不是键）；
    - 空体：`await request.json()` 抛 `JSONDecodeError` ⇒ **500**
      （用一个 500 回答"你没发 body"是最坏的一种错：日志里一条 traceback，
      调用方以为服务器坏了）。

    变异：① 删掉 `isinstance(body, dict)` 那一句 ⇒ `null` 变 500 ⇒ 红；
    ② 删掉 `read_json_object` 里的 `try/except` ⇒ 空体变 500 ⇒ 红。
    """
    _, t = _mk_task(name="体形状")
    r = _client("wl_body").put(f"/api/v1/extraction/tasks/{t.id}", content=raw,
                               headers={"Content-Type": "application/json"})
    assert r.status_code == 400, (what, r.status_code, r.text)
    assert "JSON 对象" in r.json()["detail"], (what, r.json())


@pytest.mark.parametrize("raw,what", _NOT_AN_OBJECT, ids=[w for _, w in _NOT_AN_OBJECT])
def test_non_object_body_is_rejected_on_the_result_route(_jwt_secret, raw, what):
    """结果那个端点必须是**同一道**形状闸门（两个端点两种口径 = 迟早漂移）。

    变异：把结果路由改回裸 `await request.json()` ⇒ 空体那条变 500 ⇒ 红。
    """
    _, t = _mk_task(name="体形状结果")
    r = _client("wl_body_res").post(f"/api/v1/extraction/tasks/{t.id}/results/res_x",
                                    content=raw,
                                    headers={"Content-Type": "application/json"})
    assert r.status_code == 400, (what, r.status_code, r.text)
    assert "JSON 对象" in r.json()["detail"], (what, r.json())


def test_missing_task_is_still_404(_jwt_secret):
    """合法键 + 不存在的 id 仍是 404（别让 400 吃掉它 —— 那是**两种**不同的错）。

    变异：把 404 挪到白名单校验**之前**、或对未知 id 也返回 400 ⇒ 红。
    """
    r = _client("wl_404").put("/api/v1/extraction/tasks/no_such_task_id",
                              json={"name": "x"})
    assert r.status_code == 404, r.text


def test_store_guard_holds_even_when_the_route_is_bypassed(_jwt_secret):
    """🔴 store 里那道判断**必须独立成立**（路由的 400 只是第一道）。

    为什么 HTTP 用例打不红它：非法请求在路由层就被 400 挡住了，**根本到不了 store**
    ⇒ 删掉 store 里那句 `if allowed_fields is not None and k not in allowed_fields`
    时，上面所有 HTTP 用例**全绿**。而 store 那道是唯一能挡住"另一个调用方
    （新端点 / 脚本 / DAG）自己把 body 拼宽"的地方 —— 所以单独钉一遍。

    变异：删掉 `update_task` 里那处判断 ⇒ `status` 被写进去 ⇒ 红。
    """
    _, t = _mk_task(name="绕过路由", status="completed")
    store = get_extraction_store("default")

    before = _snap_task(t.id)
    assert store.update_task(t.id, {"status": "pending", "tenant_id": "x"},
                             allowed_fields=PUT_EDITABLE_FIELDS) is not None
    assert _snap_task(t.id) == before
    assert store.get_task(t.id).status == "completed"      # 内存副本那道也一样


def test_whitelist_does_not_leak_into_internal_callers(_jwt_secret):
    """🔴 白名单**只在路由层**：不带 `allowed_fields` 的内部调用（引擎/调度器/重放）
    必须仍能写 `status` —— 把它写进 store 的默认值就打断十余处内部调用。

    变异：把 `allowed_fields` 的默认值改成 `PUT_EDITABLE_FIELDS`（而不是 `None`）
    ⇒ 本用例红（同时那是"修一个洞、砸十几处"的典型）。
    """
    store, t = _mk_task(name="内部改状态", status="running")

    got = store.update_task(t.id, {"status": "cancelled", "progress_pct": 42.0})

    assert got is not None
    row = _snap_task(t.id)
    assert row["status"] == "cancelled" and row["progress_pct"] == 42.0
    assert store.get_task(t.id).status == "cancelled"


# ═══════════════════════════════════════════════════════════
#  #1b  POST /extraction/tasks/{id}/results/{rid}
# ═══════════════════════════════════════════════════════════

def test_result_id_and_tenant_id_cannot_be_edited(_jwt_secret):
    """结果行的主键与租户列同样封死（与 #1 同一缺口、同一后果）。

    变异：删掉 `routes_extraction_result` 里的 `unknown` 判断 / 放宽
    `RESULT_EDITABLE_FIELDS` ⇒ 红。
    """
    _, t = _mk_task(name="结果白名单")
    _mk_result(t.id, "res_w")
    before = _snap_result("res_w")
    c = _client("wl_res")

    for payload in ({"id": "res_hijacked"}, {"tenant_id": "someone_else"},
                    {"task_id": "other_task"}):
        r = c.post(f"/api/v1/extraction/tasks/{t.id}/results/res_w", json=payload)
        assert r.status_code == 400, (payload, r.text)
        assert next(iter(payload)) in r.json()["detail"], r.json()
        assert _snap_result("res_w") == before, payload
        assert _snap_result("res_w")["tenant_id"] == "default"


def test_result_status_is_editable(_jwt_secret):
    """⚠️ 与 #1 的关键差别：**结果的 `status` 是人工修正正当要写的**
    （前端"保存修改"就是把这条标成 success）⇒ 它**必须**在白名单里。

    变异：照搬 #1 的白名单（不含 `status`）⇒ 人工修正 400 ⇒ 红。
    """
    _, t = _mk_task(name="人工修正")
    _mk_result(t.id, "res_e")

    r = _client("wl_res_ok").post(
        f"/api/v1/extraction/tasks/{t.id}/results/res_e",
        json={"status": "success", "extracted": {"b": 2}, "saved_to_db": True})

    assert r.status_code == 200, r.text
    row = _snap_result("res_e")
    assert row["status"] == "success" and row["extracted"] == {"b": 2}
    assert row["saved_to_db"] is True


def test_result_store_guard_holds_even_when_the_route_is_bypassed(_jwt_secret):
    """同上（结果那一侧）：store 那道判断独立成立。

    变异：删掉 `update_result` 里那处 `allowed_fields` 判断 ⇒ `id`/`tenant_id`
    被写进去 ⇒ 红（⚠️ 同样：光靠 HTTP 用例打不红）。
    """
    store = get_extraction_store("default")
    _, t = _mk_task(name="结果绕过路由")
    _mk_result(t.id, "res_g")

    before = _snap_result("res_g")
    assert store.update_result(t.id, "res_g", {"tenant_id": "x", "task_id": "y"},
                               allowed_fields=RESULT_EDITABLE_FIELDS) is True
    assert _snap_result("res_g") == before


def test_result_whitelist_does_not_leak_into_internal_callers(_jwt_secret):
    """同上：内部调用（引擎重跑回写、审核放行）仍能写白名单外的列。

    变异：把 `allowed_fields` 默认值改成 `RESULT_EDITABLE_FIELDS` ⇒ 红。
    """
    store = get_extraction_store("default")
    _, t = _mk_task(name="内部回写")
    _mk_result(t.id, "res_i")

    assert store.update_result(t.id, "res_i", {"error": "重跑失败", "review_reason": "x"}) is True
    row = _snap_result("res_i")
    assert row["error"] == "重跑失败" and row["review_reason"] == "x"


def test_result_missing_is_still_404(_jwt_secret):
    """合法键 + 不存在的结果 ⇒ 404（与 #1 同一条纪律）。"""
    _, t = _mk_task(name="结果404")
    r = _client("wl_res_404").post(
        f"/api/v1/extraction/tasks/{t.id}/results/no_such_result", json={"status": "success"})
    assert r.status_code == 404, r.text


# ═══════════════════════════════════════════════════════════
#  反漂移：前端真实发的键集必须**落在**白名单内
# ═══════════════════════════════════════════════════════════
#
# 这两条不是"抄一遍前端代码"：它们钉的是**收窄过的端点还能不能被前端用**。
# 白名单写窄了、或前端新增了一个字段 ⇒ 用户在界面上点保存会静默 400，
# 而本仓的用例（后端直发白名单里的键）一条都不会红 —— 那才是真正的漂移。

def _fe_sources() -> dict[str, str]:
    out = {}
    for p in sorted(_FE_SRC.rglob("*")):
        if p.suffix in (".vue", ".js") and p.is_file():
            out[str(p.relative_to(_FE_SRC))] = p.read_text(encoding="utf-8")
    assert out, f"没扫到前端源码：{_FE_SRC}"
    return out


def _write_bodies(text: str, url_needle: str, method: str) -> list[tuple[str, set]]:
    """扫出「URL 里含 `url_needle` 的那次 `<method>` 调用」的 body 键集。

    ⚠️ 只认**字面量键**（`body:{name: ...}`）。算出键名的写法（`body:obj`）扫不出来 ——
    那种情况返回一条"键集未知"，由调用方决定要不要容忍；本批前端全是字面量。
    """
    pat = (r"['\"][^'\"]*" + re.escape(url_needle) + r"[^'\"]*['\"]"
           r"[^)]*?method:\s*['\"]" + method + r"['\"][^}]*?body:\s*\{([^}]*)\}")
    found = []
    for m in re.finditer(pat, text):
        found.append((m.group(1), set(re.findall(r"([A-Za-z_$][\w$]*)\s*:", m.group(1)))))
    # 也可能出现 `body:someExpr`（非字面量）：单独标出来，别当"没调过"
    obj_pat = (r"['\"][^'\"]*" + re.escape(url_needle) + r"[^'\"]*['\"]"
               r"[^)]*?method:\s*['\"]" + method + r"['\"][^}]*?body:\s*(?!\{)")
    if re.search(obj_pat, text):
        found.append(("(非字面量 body)", set()))
    return found


def test_frontend_task_puts_stay_inside_the_whitelist():
    """`frontend-extraction` 对 `PUT /extraction/tasks/{id}` 发的键必须 ⊆ 白名单。

    变异：把某处前端调用改成 `body:{name:..., status:'pending'}` ⇒ 这里红
    （**前端先红**，比等用户在界面上撞 400 好得多）。
    """
    sites = [(f, s) for f, t in _fe_sources().items()
             for s in _write_bodies(t, "/api/v1/extraction/tasks/", "PUT")]
    assert sites, "一条都没扫到 ⇒ 正则失效了，这条用例是空用例"
    for where, (raw, keys) in sites:
        assert keys, f"{where}: body 不是字面量（{raw}）—— 无法判定键集，请改成字面量或补这里"
        assert keys <= PUT_EDITABLE_FIELDS, \
            f"{where}: 发了白名单外的键 {sorted(keys - PUT_EDITABLE_FIELDS)} ⇒ 界面上会静默 400"


def test_frontend_result_posts_stay_inside_the_whitelist():
    """同上，`POST .../results/{rid}` 的键必须 ⊆ `RESULT_EDITABLE_FIELDS`。

    变异：前端加一个 `tenant_id` 进 body ⇒ 红。
    """
    sites = [(f, s) for f, t in _fe_sources().items()
             for s in _write_bodies(t, "/results/", "POST")]
    assert sites, "一条都没扫到 ⇒ 正则失效了，这条用例是空用例"
    for where, (raw, keys) in sites:
        assert keys, f"{where}: body 不是字面量（{raw}）—— 无法判定键集"
        assert keys <= RESULT_EDITABLE_FIELDS, \
            f"{where}: 发了白名单外的键 {sorted(keys - RESULT_EDITABLE_FIELDS)}"
