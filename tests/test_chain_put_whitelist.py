"""B 批 #1（链侧）：两个「把 body 里**每个**键无条件 `setattr` 到 ORM 行」的端点。

### 这两条债修的是什么

`PUT /chains/{task_id}` 与 `POST /chains/{task_id}/results/{rid}` 此前把请求体整份转给
`chain/store.py`，store 里两处循环只过滤 `hasattr(row, k) and not k.startswith("_")`
⇒ 调用方可以写 **`status`** / **`tenant_id`** / **`cursor`**：

- 写 `status` = 把一条已终结的链改回 `pending` ⇒ **重跑已终结的任务链**
  （`claim_task` 的乐观锁前提正是 `WHERE status IN ('pending','paused','failed','partial')`，
  重跑整条 DAG = N 倍 LLM token）。
- 写 `tenant_id` = **把链迁到别的租户**。
- 写 `cursor` = **改增量续跑位置** ⇒ 重抽或漏抽，且两种都不报错。

修法与提取侧（C 批 #1 / #1b，`test_extraction_put_whitelist.py`）**逐字同构**：
store 的两个方法加 `allowed_fields`（默认 `None` = 内部行为逐字不变），
**白名单落在路由层**；未知键 ⇒ **400 且点名**（⛔ 不静默丢弃）。

🔴 **为什么链侧的默认值必须留在 `None`**（比提取侧更容易踩）：链任务**由提取引擎驱动**——
`extraction/engine.py:785` 是 `self._active_store.update_task(task.id, data)`，
`_active_store` 在链任务上就是 `ChainStore` ⇒ 引擎写的正是 `status` / `progress_pct` /
`cursor` / `actual_concurrency`。把白名单写进 store 默认值 = **静默打断链的执行**。

### 本文件的判据为什么是"整行快照"而不是"看 status 变了没"

`ChainStore.update_task` 有**两处**循环（ORM 行 + 内存副本 `self._tasks`），
只修一处就是"库里改了、界面还是旧的"。所以一律比**整行所有列**，
并**同时**读 `store.get_task()`（它读的正是内存副本）。

### 变异说明写在每条 docstring 里 —— 本仓铁律：**没红的用例是空用例**
"""

from __future__ import annotations

import pytest

from octoever.chain.store import (
    CHAIN_RESULT_EDITABLE_FIELDS,
    CHAIN_TASK_EDITABLE_FIELDS,
    ChainTask,
    get_chain_store,
)

JWT_SECRET = "test-secret-for-chain-put-whitelist-0123456789"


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
    from octoever.models.chain import ChainTask as CT
    return _snapshot(CT, id=task_id, tenant_id=tenant)


def _snap_result(result_id: str, tenant: str = "default") -> dict:
    from octoever.models.extraction import ExtractionResult as ER
    return _snapshot(ER, id=result_id, tenant_id=tenant)


def _mk_task(name: str, status: str = "completed", tid: str = "") -> tuple:
    """建一条链任务行（**落库**，同 `store._tasks` 副本）。返回 (store, task)。

    ⚠️ `id` 一律显式给：`ChainStore.create_task` 无 id 时取
    `_hash_id(name + _now())`，而 `_now()` 只到**秒** —— 同名任务在同一秒内建两条
    会撞主键（既有行为，与本批无关）。
    """
    store = get_chain_store("default")
    t = store.create_task(ChainTask(id=tid or ("ch" + name[:10]), name=name, status=status))
    return store, t


def _mk_result(task_id: str, rid: str) -> None:
    get_chain_store("default").append_result(
        task_id, {"id": rid, "status": "success", "extracted": {"a": 1}, "index": 0})


# ═══════════════════════════════════════════════════════════
#  #1  PUT /chains/{task_id}
# ═══════════════════════════════════════════════════════════

def test_status_cannot_be_edited_through_the_api(_jwt_secret):
    """🔴 头条：改 `status` ⇒ **400 且点名**，库里那一行**逐列**未动。

    直接对应"重跑已终结的链"：`claim_task` 只认 `pending/paused/failed/partial`，
    把 `completed` 改回 `pending` 就等于给整条 DAG 开了重跑的门。

    变异：① 删掉路由里的 `unknown` 判断 ⇒ 200 ⇒ 红；② 把 `status` 加进
    `CHAIN_TASK_EDITABLE_FIELDS` ⇒ 200 ⇒ 红；③ 只修 ORM 那处循环、不修内存副本
    ⇒ 快照相等但 `get_task().status` 变了 ⇒ 红。
    """
    store, t = _mk_task("已终结链", tid="chstatus0001")
    before = _snap_task(t.id)

    r = _client("ch_wl_status").put(f"/api/v1/chains/{t.id}", json={"status": "pending"})

    assert r.status_code == 400, r.text
    assert "status" in r.json()["detail"], r.json()
    assert _snap_task(t.id) == before, "整行不许有任何一个列被改动"
    assert store.get_task(t.id).status == "completed", "内存副本也必须没被动过"


def test_tenant_id_cannot_be_edited_through_the_api(_jwt_secret):
    """迁租户这条路必须封死（与改 `status` 同一处缺口，但后果是**跨租户**）。

    变异：同 `test_status_cannot_be_edited_through_the_api`（任一处放宽即红）。
    """
    _, t = _mk_task("不该被迁走", tid="chtenant0001")
    before = _snap_task(t.id)

    r = _client("ch_wl_tenant").put(f"/api/v1/chains/{t.id}",
                                    json={"tenant_id": "someone_else"})

    assert r.status_code == 400, r.text
    assert "tenant_id" in r.json()["detail"], r.json()
    assert _snap_task(t.id) == before
    # 🔴 原租户还在：别只看"新租户里没有" —— 那在"行被删了"时也成立
    assert _snap_task(t.id)["tenant_id"] == "default"


def test_cursor_cannot_be_edited_through_the_api(_jwt_secret):
    """🔴 `cursor` 是**增量续跑位置**：改它 = 重抽或漏抽，而两种都不会报错。

    它比 `status` 隐蔽得多（改完任务照样跑、界面照样绿），所以单独钉一条。

    变异：把 `cursor` 加进 `CHAIN_TASK_EDITABLE_FIELDS` ⇒ 200 ⇒ 红。
    """
    _, t = _mk_task("续跑游标", tid="chcursor0001")
    before = _snap_task(t.id)

    r = _client("ch_wl_cursor").put(f"/api/v1/chains/{t.id}",
                                    json={"cursor": {"last_index": 9999}})

    assert r.status_code == 400, r.text
    assert "cursor" in r.json()["detail"], r.json()
    assert _snap_task(t.id) == before
    assert _snap_task(t.id)["cursor"] != {"last_index": 9999}


def test_engine_counters_cannot_be_edited_through_the_api(_jwt_secret):
    """`total_count` / `progress_pct` 等计数器也在名单外（人改 = 进度与结果对不上）。

    变异：把 `progress_pct` 加进白名单 ⇒ 400 变 200 ⇒ 红。
    """
    _, t = _mk_task("计数器", tid="chcounter001")
    before = _snap_task(t.id)
    c = _client("ch_wl_ctr")

    for payload in ({"progress_pct": 99.9}, {"total_count": 12345},
                    {"error": "伪造的失败"}, {"logs": [{"x": 1}]}):
        r = c.put(f"/api/v1/chains/{t.id}", json=payload)
        assert r.status_code == 400, (payload, r.text)
        assert next(iter(payload)) in r.json()["detail"], r.json()
        assert _snap_task(t.id) == before, payload


def test_name_and_exec_settings_still_apply(_jwt_secret):
    """白名单里的两个键**必须照样能改**（否则本批就是"把端点关掉"而不是"收窄"）。

    变异：把白名单写窄（只留 `name`）⇒ `exec_settings` 那半边 400 ⇒ 红。
    """
    store, t = _mk_task("改名前", tid="chrename00001")
    c = _client("ch_wl_edit")

    assert c.put(f"/api/v1/chains/{t.id}", json={"name": "改名后"}).status_code == 200
    r = c.put(f"/api/v1/chains/{t.id}",
              json={"exec_settings": {"priority": 7, "concurrency": 4}})
    assert r.status_code == 200, r.text

    row = _snap_task(t.id)
    assert row["name"] == "改名后"
    assert row["exec_settings"]["priority"] == 7
    assert store.get_task(t.id).name == "改名后"      # 内存副本同步了


#: 四种"不是 JSON 对象"的体。⚠️ **空体那一格是有用的**：
#: 修复前 `PUT` 不带 body ⇒ `await request.json()` 抛 `JSONDecodeError` ⇒ **500**。
_NOT_AN_OBJECT = [
    ("", "空体"), ("null", "null"), ("[1, 2]", "数组"), ('"abc"', "字符串"),
]


@pytest.mark.parametrize("raw,what", _NOT_AN_OBJECT, ids=[w for _, w in _NOT_AN_OBJECT])
def test_non_object_body_is_rejected(_jwt_secret, raw, what):
    """请求体不是对象 ⇒ **400 且说的是"必须是 JSON 对象"**。

    ⚠️ 判据必须带上**那句话**，不能只看状态码：`null` → `set(None)` ⇒ 500；
    数组 / 字符串会被当成**键集**（`set([1,2])` = `{1,2}`）报出「不支持更新这些字段：[1, 2]」
    —— 状态码对，但调用方照着改也改不对。

    变异：① 把路由改回裸 `await request.json()` ⇒ 空体变 500 ⇒ 红。
    """
    _, t = _mk_task("体形状", tid="chbody000001")
    r = _client("ch_wl_body").put(f"/api/v1/chains/{t.id}", content=raw,
                                  headers={"Content-Type": "application/json"})
    assert r.status_code == 400, (what, r.status_code, r.text)
    assert "JSON 对象" in r.json()["detail"], (what, r.json())


@pytest.mark.parametrize("raw,what", _NOT_AN_OBJECT, ids=[w for _, w in _NOT_AN_OBJECT])
def test_non_object_body_is_rejected_on_the_result_route(_jwt_secret, raw, what):
    """结果那个端点必须是**同一道**形状闸门（两个端点两种口径 = 迟早漂移）。

    变异：把结果路由改回裸 `await request.json()` ⇒ 空体那条变 500 ⇒ 红。
    """
    _, t = _mk_task("体形状结果", tid="chbodyres0001")
    r = _client("ch_wl_body_res").post(f"/api/v1/chains/{t.id}/results/chres_x",
                                       content=raw,
                                       headers={"Content-Type": "application/json"})
    assert r.status_code == 400, (what, r.status_code, r.text)
    assert "JSON 对象" in r.json()["detail"], (what, r.json())


def test_missing_task_is_still_404(_jwt_secret):
    """合法键 + 不存在的 id 仍是 404（别让 400 吃掉它 —— 那是**两种**不同的错）。

    🔴 **同时钉住两道闸门的先后**：非法键 + 不存在的 id ⇒ **400**（而不是 404）。
    白名单是**请求形状**的问题，不碰数据就能判；反过来写成"先探存在性"，
    调用方就再也分不出"任务不存在"和"这个字段不允许改"
    （拿不到 400 那句点名，只能去猜）。

    变异：把 404 挪到白名单校验**之前**（先 `get_task` 探存在）⇒ 第二段变 404 ⇒ 红。
    """
    c = _client("ch_wl_404")
    r = c.put("/api/v1/chains/no_such_task_id", json={"name": "x"})
    assert r.status_code == 404, r.text

    # ⚠️ 非法键优先于存在性判定
    r2 = c.put("/api/v1/chains/no_such_task_id", json={"status": "pending"})
    assert r2.status_code == 400, r2.text
    assert "status" in r2.json()["detail"], r2.json()


def test_store_guard_holds_even_when_the_route_is_bypassed(_jwt_secret):
    """🔴 store 里那道判断**必须独立成立**（路由的 400 只是第一道）。

    为什么 HTTP 用例打不红它：非法请求在路由层就被 400 挡住了，**根本到不了 store**
    ⇒ 删掉 store 里那句 `if allowed_fields is not None and k not in allowed_fields`
    时，上面所有 HTTP 用例**全绿**。而 store 那道是唯一能挡住"另一个调用方
    自己把 body 拼宽"的地方 —— 所以单独钉一遍。

    变异：删掉 `update_task` 里**两处**判断中的任意一处 ⇒ 红
    （只删 ORM 那处 ⇒ 内存副本仍被改 ⇒ `get_task().status` 断言红）。
    """
    _, t = _mk_task("绕过路由", status="completed", tid="chbypass0001")
    store = get_chain_store("default")

    before = _snap_task(t.id)
    assert store.update_task(t.id, {"status": "pending", "tenant_id": "x"},
                             allowed_fields=CHAIN_TASK_EDITABLE_FIELDS) is not None
    assert _snap_task(t.id) == before
    assert store.get_task(t.id).status == "completed"      # 内存副本那道也一样


def test_whitelist_does_not_leak_into_internal_callers(_jwt_secret):
    """🔴 白名单**只在路由层**：不带 `allowed_fields` 的内部调用必须仍能写 `status`。

    🔴 链侧这条比提取侧更要紧：**提取引擎驱动链任务**，走的就是
    `self._active_store.update_task(task.id, data)`（`extraction/engine.py:785`），
    写的正是 `status` / `progress_pct` / `cursor`。把白名单写进 store 默认值
    = 修一个洞、静默打断整条链的执行。

    变异：把 `allowed_fields` 的默认值改成 `CHAIN_TASK_EDITABLE_FIELDS`
    ⇒ 本用例红（同时那是"修一个洞、砸十几处"的典型）。
    """
    store, t = _mk_task("内部改状态", status="running", tid="chinternal001")

    got = store.update_task(t.id, {"status": "cancelled", "progress_pct": 42.0,
                                   "cursor": {"last_index": 3}})

    assert got is not None
    row = _snap_task(t.id)
    assert row["status"] == "cancelled" and row["progress_pct"] == 42.0
    assert row["cursor"] == {"last_index": 3}
    assert store.get_task(t.id).status == "cancelled"


# ═══════════════════════════════════════════════════════════
#  #1b  POST /chains/{task_id}/results/{rid}
# ═══════════════════════════════════════════════════════════

def test_result_id_and_tenant_id_cannot_be_edited(_jwt_secret):
    """结果行的主键与租户列同样封死。

    🔴 链结果与提取结果**是同一张表** `ExtractionResult` ⇒ 改 `tenant_id` 与提取侧
    #1b 是**完全同一件事**。

    变异：删掉结果路由里的 `unknown` 判断 / 放宽 `CHAIN_RESULT_EDITABLE_FIELDS` ⇒ 红。
    """
    _, t = _mk_task("结果白名单", tid="chreswl00001")
    _mk_result(t.id, "chres_w")
    before = _snap_result("chres_w")
    c = _client("ch_wl_res")

    for payload in ({"id": "chres_hijacked"}, {"tenant_id": "someone_else"},
                    {"task_id": "other_task"}):
        r = c.post(f"/api/v1/chains/{t.id}/results/chres_w", json=payload)
        assert r.status_code == 400, (payload, r.text)
        assert next(iter(payload)) in r.json()["detail"], r.json()
        assert _snap_result("chres_w") == before, payload
        assert _snap_result("chres_w")["tenant_id"] == "default"


def test_result_status_is_editable(_jwt_secret):
    """⚠️ 与任务侧的关键差别：**结果的 `status` 是人工修正正当要写的**
    （修正完要把该条标成 success）⇒ 它**必须**在白名单里。

    变异：照抄任务侧的白名单（不含 `status`）⇒ 人工修正 400 ⇒ 红。
    """
    _, t = _mk_task("人工修正", tid="chresfix0001")
    _mk_result(t.id, "chres_e")

    r = _client("ch_wl_res_ok").post(
        f"/api/v1/chains/{t.id}/results/chres_e",
        json={"status": "success", "extracted": {"b": 2}, "saved_to_db": True})

    assert r.status_code == 200, r.text
    row = _snap_result("chres_e")
    assert row["status"] == "success" and row["extracted"] == {"b": 2}
    assert row["saved_to_db"] is True


def test_result_store_guard_holds_even_when_the_route_is_bypassed(_jwt_secret):
    """同上（结果那一侧）：store 那道判断独立成立。

    变异：删掉 `update_result` 里那处 `allowed_fields` 判断 ⇒ `id`/`tenant_id`
    被写进去 ⇒ 红（⚠️ 同样：光靠 HTTP 用例打不红）。
    """
    store = get_chain_store("default")
    _, t = _mk_task("结果绕过路由", tid="chresbypass1")
    _mk_result(t.id, "chres_g")

    before = _snap_result("chres_g")
    assert store.update_result(t.id, "chres_g", {"tenant_id": "x", "task_id": "y"},
                               allowed_fields=CHAIN_RESULT_EDITABLE_FIELDS) is True
    assert _snap_result("chres_g") == before


def test_result_whitelist_does_not_leak_into_internal_callers(_jwt_secret):
    """同上：内部调用（引擎重跑回写、落库标记）仍能写白名单外的列。

    变异：把 `allowed_fields` 默认值改成 `CHAIN_RESULT_EDITABLE_FIELDS` ⇒ 红。
    """
    store = get_chain_store("default")
    _, t = _mk_task("内部回写", tid="chresinternal")
    _mk_result(t.id, "chres_i")

    assert store.update_result(t.id, "chres_i",
                               {"error": "重跑失败", "duration_ms": 1234.0}) is True
    row = _snap_result("chres_i")
    assert row["error"] == "重跑失败" and row["duration_ms"] == 1234.0


def test_result_missing_is_still_404(_jwt_secret):
    """合法键 + 不存在的结果 ⇒ 404（与任务侧同一条纪律）。"""
    _, t = _mk_task("结果404", tid="chres4040001")
    r = _client("ch_wl_res_404").post(
        f"/api/v1/chains/{t.id}/results/no_such_result", json={"status": "success"})
    assert r.status_code == 404, r.text


# ═══════════════════════════════════════════════════════════
#  跨端点一致性：链侧与提取侧的名单**不许漂移**
# ═══════════════════════════════════════════════════════════

def test_chain_result_whitelist_matches_extraction_side():
    """🔴 **结果**侧的常量必须与提取侧逐字一致 —— 这是**真耦合**，不是巧合。

    理由：`ExtractionResult` 是**同一张表**，链结果与提取结果只是 `task_type` 不同
    ⇒ 两个端点对"什么键能改"给出不同答案，用户就得记两套规则，
    而任一侧加键时另一侧**不会报错**（静默漂移）。

    变异：给任一侧多/少一个键 ⇒ 红。

    ⚠️ **任务侧特意不钉这条**：`chain_tasks` 与 `extraction_tasks` 是**两张表**，
    两个白名单的**依据**也不同（提取侧取自实测的前端调用面，链侧取自"与提取侧同构的
    最小集" —— 前端零调用方）。它们今天取值相同是**结果**，不是不变式；
    钉成相等会挡住将来一侧正当的独立变更，或者逼着另一侧跟着改（那才是真的漂移）。
    """
    from octoever.extraction.store import RESULT_EDITABLE_FIELDS

    assert CHAIN_RESULT_EDITABLE_FIELDS == RESULT_EDITABLE_FIELDS


def test_status_is_not_in_the_task_whitelist_but_is_in_the_result_one():
    """把上面那条"有意为之"的差别钉死：别有人"顺手统一"成一样。

    变异：把 `status` 加进任务侧白名单（或从结果侧删掉）⇒ 红。
    """
    assert "status" not in CHAIN_TASK_EDITABLE_FIELDS
    assert "status" in CHAIN_RESULT_EDITABLE_FIELDS
