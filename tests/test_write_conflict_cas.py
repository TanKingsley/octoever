"""C 批 #5：`tenants.mcp_ext` 的内容 CAS —— 两个写面改同一列时，输的那边**收到 409**。

### 这一批修的是什么

写这一列的有**两条**代码路径：超管门户 `PUT /api/v1/admin/tenants/{id}` 与
空间工作台 `PUT /api/v1/agent/config`。两边都是「先 GET 存草稿 → 改 → 整份 PUT」，
而 `tenant_store.update` 是**顶层按键合并**（只有那个数组的值是整块替换）
⇒ 输的那一方**不报错**，改动无声消失、保存还是 200 绿。

做法是**内容 CAS**（零 DDL、零迁移）：客户端把"我打开时看到的这一列"随请求回传，
服务端在落库前拿它与**当前值**比。⛔ **不传基线 = 旧行为**（向后兼容，旧脚本一个字不改）。

### 🔴 两条最容易做错、且都不会被"断言 409 存在"发现的

1. **两侧必须过同一套归一函数**（`mcp_ext_on` / `skills_off` / `tools_off`）。拿**原始值**
   比 ⇒ 库里一个未排序 / 手改过的数组与客户端那份已排序的语义相同、字面不同 ⇒
   **假 409**：用户什么都没改错却保存不了。**假 409 比静默覆盖更坏**
   ⇒ `test_dirty_but_equivalent_baseline_is_not_a_conflict` 专门钉这一条。
2. **工作台成功后必须推进基线**，否则连点两下、**第二下是自己的第一发把自己判成冲突**
   ⇒ 前端源级用例钉它。

### 每条用例的变异说明写在 docstring 里 —— 本仓铁律：**没红的用例是空用例**
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from octoever.main import app
from octoever.utils.tenant_mcp_ext import stop_table_conflict

_REPO = Path(__file__).resolve().parents[1]
JWT_SECRET = "test-secret-for-write-conflict-cas-0123456789"
TENANT = "cas_space"

_TOKENS: dict[tuple[str, str], str] = {}


# ═══════════════════════════════════════════════════════════
#  夹具
# ═══════════════════════════════════════════════════════════

@pytest.fixture(autouse=True)
def _clear_caches():
    """两个进程内缓存都要清 —— 残留会让下一条用例**静默**拿到旧值。"""
    from octoever.utils import tenant_features as tf
    from octoever.utils import tenant_mcp_ext as tme

    tf._features_cache.clear()
    tme._cache.clear()
    _TOKENS.clear()
    yield
    tf._features_cache.clear()
    tme._cache.clear()
    _TOKENS.clear()


def _token(username: str, role: str, tenant_id: str = TENANT) -> str:
    key = (username, role)
    if key in _TOKENS:
        return _TOKENS[key]
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    _TOKENS[key] = create_token(username, tenant_id, role)
    return _TOKENS[key]


def _client(role: str = "super_admin", username: str | None = None) -> TestClient:
    u = username or f"cas_{role}"
    return TestClient(app, headers={"Authorization": f"Bearer {_token(u, role)}"})


def _space(tid: str = TENANT) -> str:
    from octoever.utils.tenant_store import get_tenant_store
    if not get_tenant_store().exists(tid):
        get_tenant_store().create(tid, f"CAS 测试 {tid}", "")
    return tid


def _set_mcp_ext(tid: str, **kw) -> None:
    from octoever.utils.tenant_mcp_ext import invalidate_mcp_ext
    from octoever.utils.tenant_store import get_tenant_store
    get_tenant_store().update(tid, mcp_ext=dict(kw))
    invalidate_mcp_ext(tid)


def _raw(tid: str = TENANT) -> dict:
    from octoever.utils.tenant_store import get_tenant_store
    return dict(get_tenant_store().get(tid).mcp_ext or {})


def _echo(tid: str = TENANT) -> dict:
    """库里这一列的**回显形状**（= 客户端拿到的基线该长什么样）。"""
    from octoever.admin.tenant_routes import _mcp_ext_out
    return _mcp_ext_out(_raw(tid))


# ═══════════════════════════════════════════════════════════
#  1. 纯函数：基线比对（不经 HTTP，先把归一那条讲清楚）
# ═══════════════════════════════════════════════════════════

def test_no_baseline_means_no_check():
    """不传基线 ⇒ 不判定（旧调用方行为逐字不变）。

    变异：把 `if not baseline: return None` 删掉 ⇒ KeyError / 误报 ⇒ 本用例红。
    """
    _space()
    _set_mcp_ext(TENANT, enabled=True, disabled_tools=["a"], disabled_skills=["s/x"])
    assert stop_table_conflict(TENANT, None) is None
    assert stop_table_conflict(TENANT, {}) is None


def test_matching_baseline_is_not_a_conflict():
    _space()
    _set_mcp_ext(TENANT, enabled=False, disabled_tools=["b", "a"], disabled_skills=[])

    assert stop_table_conflict(TENANT, _echo()) is None, "原样回传必须放行"


def test_dirty_but_equivalent_baseline_is_not_a_conflict():
    """🔴 头号回归：库里是**未排序 / 有重复 / 含脏元素**的数组，基线语义相同 ⇒ **不 409**。

    两侧都过 `skills_off` / `tools_off`（frozenset 语义）⇒ 顺序与重复无关、
    非字符串元素被忽略。拿原始值比的话这条会造一个**假 409**
    —— 用户什么都没做错，却保存不了（比现在的静默覆盖更坏）。

    变异：把比对换成 `baseline[key] == raw.get(key)` 这种原始值比较 ⇒ 本用例红。
    """
    from octoever.utils.tenant_store import get_tenant_store

    _space()
    # 手改库里那一列（模拟老版本 / 人工 SQL 写进去的脏值）
    get_tenant_store().update(TENANT, mcp_ext={
        "enabled": True, "disabled_tools": ["b", "a", "a", 7],
        "disabled_skills": ["legal/q", None, "legal/q"]})

    dirty_but_same = {"enabled": True, "disabled_tools": ["a", "b"],
                      "disabled_skills": ["legal/q"]}
    assert stop_table_conflict(TENANT, dirty_but_same) is None, \
        "语义相同、只是没排序/有脏元素 ⇒ 不许拦住保存"


def test_stale_baseline_reports_the_key_and_both_values():
    """真冲突 ⇒ 一句话里同时说清**哪个子键**、**你看到的是什么**、**现在是什么**。"""
    _space()
    _set_mcp_ext(TENANT, enabled=True, disabled_tools=["a"], disabled_skills=[])

    reason = stop_table_conflict(TENANT, {"enabled": True, "disabled_tools": ["b"],
                                          "disabled_skills": []})
    assert reason and "disabled_tools" in reason, reason
    assert "b" in reason and "a" in reason, f"两侧的值都要给出来：{reason}"


def test_enabled_flip_is_a_conflict_too():
    """🔴 `enabled` 也在比对里：它是**授权键**（"数据能不能出平台"）。

    只比两张停用表的话，「超管把外部工具关掉」会被一个只改停用表的保存**静默盖回去**。

    变异：把 `enabled` 从 `_CONFLICT_KEYS` 里删掉 ⇒ 本用例红。
    """
    _space()
    _set_mcp_ext(TENANT, enabled=False, disabled_tools=[], disabled_skills=[])

    reason = stop_table_conflict(TENANT, {"enabled": True})
    assert reason and "enabled" in reason, reason


def test_only_keys_present_in_the_baseline_are_compared():
    """基线里**出现过的**子键才比：只带停用表的部分基线是合法的（工作台就这样发）。

    变异：改成"三个键全比"（拿 `raw` 补齐缺失的键）⇒ 本用例红
    （工作台只改停用表时会被 `enabled` 的并发改动拦住，而它根本没碰那一键）。
    """
    _space()
    _set_mcp_ext(TENANT, enabled=True, disabled_tools=["a"], disabled_skills=[])

    # 只声称停用表的基线，且与库一致 ⇒ 放行（哪怕 enabled 的那部分没声称）
    assert stop_table_conflict(TENANT, {"disabled_skills": []}) is None
    # 同一份基线里停用表是旧的 ⇒ 仍然要拦
    assert stop_table_conflict(TENANT, {"disabled_tools": ["z"]}) is not None


def test_unreadable_store_fails_open(monkeypatch):
    """读不到当前值 ⇒ **放行**（与读侧的 fail-closed 方向相反，见函数 docstring）：
    这里是"拦不拦一次写入"，全拦会让一个 DB 抖动窗口里的所有保存都失败、且说不清原因。

    变异：把 `except` 改成 `return "读不到"` ⇒ 本用例红。
    """
    import octoever.utils.tenant_store as ts

    def _boom():
        raise RuntimeError("db down")

    monkeypatch.setattr(ts, "get_tenant_store", _boom)
    assert stop_table_conflict(TENANT, {"enabled": True}) is None


# ═══════════════════════════════════════════════════════════
#  2. 超管门户面：`PUT /api/v1/admin/tenants/{id}`
# ═══════════════════════════════════════════════════════════

def _put_space(client: TestClient, **body):
    return client.put(f"/api/v1/admin/tenants/{TENANT}", json=body)


def test_admin_put_conflict_returns_409_without_writing():
    """基线过期 ⇒ 409，且**库里一个字节都没变**（这才是"不静默覆盖"）。

    变异：删掉路由里那三行比对 ⇒ 返回 200 且库里被改写 ⇒ 本用例红。
    """
    _space()
    _set_mcp_ext(TENANT, enabled=True, disabled_tools=["a"], disabled_skills=[])
    stale = {"enabled": True, "disabled_tools": [], "disabled_skills": []}

    r = _put_space(_client(), mcp_ext={"disabled_tools": ["b"]}, mcp_ext_baseline=stale)
    assert r.status_code == 409, r.text
    assert "disabled_tools" in r.json()["detail"], r.text
    assert _raw(TENANT)["disabled_tools"] == ["a"], "冲突时**不得**落库"


def test_admin_put_matching_baseline_succeeds():
    _space()
    _set_mcp_ext(TENANT, enabled=True, disabled_tools=["a"], disabled_skills=[])

    r = _put_space(_client(), mcp_ext={"disabled_tools": ["b"]},
                   mcp_ext_baseline=_echo())
    assert r.status_code == 200, r.text
    assert _raw(TENANT)["disabled_tools"] == ["b"]


def test_admin_put_without_baseline_behaves_as_before():
    """🔴 向后兼容：不传基线 ⇒ 无条件写（旧脚本 / 旧页面一个字不改）。

    变异：把 `mcp_ext_baseline` 设成必填（Field(...)）⇒ 400/422 ⇒ 本用例红。
    """
    _space()
    _set_mcp_ext(TENANT, enabled=True, disabled_tools=["a"], disabled_skills=[])

    r = _put_space(_client(), mcp_ext={"disabled_tools": ["c"]})
    assert r.status_code == 200, r.text
    assert _raw(TENANT)["disabled_tools"] == ["c"]


def test_admin_rename_with_stale_baseline_is_still_ok():
    """只改名字的请求带了一份过期基线 ⇒ **不得** 409：它结构上碰不到这一列。

    变异：把判定提到 `if mcp_ext is not None` 之外（搬到最后无条件判）⇒ 本用例红。
    """
    _space()
    _set_mcp_ext(TENANT, enabled=True, disabled_tools=["a"], disabled_skills=[])

    r = _put_space(_client(), name="改个名字",
                   mcp_ext_baseline={"enabled": False, "disabled_tools": ["zzz"]})
    assert r.status_code == 200, r.text
    assert _raw(TENANT)["disabled_tools"] == ["a"], "没带 mcp_ext ⇒ 这一列不该被动"


# ═══════════════════════════════════════════════════════════
#  3. 工作台面：`PUT /api/v1/agent/config`
# ═══════════════════════════════════════════════════════════

def _stub_features(monkeypatch, feats: dict):
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features", lambda _tid: dict(feats))


def test_workbench_put_conflict_returns_409(monkeypatch):
    """工作台这一面同样受 CAS 保护（它正是"空间管理员整表替换"那条路）。

    变异：删掉 `put_agent_config` 里那三行 ⇒ 200 ⇒ 本用例红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _space()
    _set_mcp_ext(TENANT, enabled=True, disabled_tools=["a"], disabled_skills=[])

    r = _client("admin", "cas_ws_admin").put("/api/v1/agent/config", json={
        "disabled_tools": ["b"], "mcp_ext_baseline": {"disabled_tools": ["zzz"]}})
    assert r.status_code == 409, r.text
    assert "disabled_tools" in r.json()["detail"], r.text
    assert _raw(TENANT)["disabled_tools"] == ["a"]


def test_workbench_put_matching_baseline_succeeds(monkeypatch):
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _space()
    _set_mcp_ext(TENANT, enabled=True, disabled_tools=["a"], disabled_skills=["legal/q"])

    r = _client("admin", "cas_ws_admin2").put("/api/v1/agent/config", json={
        "disabled_skills": ["legal/q"],
        "mcp_ext_baseline": {"disabled_skills": ["legal/q"]}})
    assert r.status_code == 200, r.text
    assert _raw(TENANT)["disabled_skills"] == ["legal/q"]


def test_workbench_kb_only_save_ignores_mcp_baseline(monkeypatch):
    """只带 `kb_ids` ⇒ 不判定（这一发碰不到两张停用表）。

    变异：把判定条件写成"只要带了基线就比"⇒ 一份陈旧基线会把改知识库的保存卡住 ⇒ 红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _space()
    _set_mcp_ext(TENANT, enabled=True, disabled_tools=["a"], disabled_skills=[])

    r = _client("admin", "cas_ws_admin3").put("/api/v1/agent/config", json={
        "kb_ids": [], "mcp_ext_baseline": {"disabled_tools": ["zzz"]}})
    assert r.status_code == 200, r.text
    assert _raw(TENANT)["disabled_tools"] == ["a"]


# ═══════════════════════════════════════════════════════════
#  4. 前端：基线怎么发、成功后怎么推进
# ═══════════════════════════════════════════════════════════

def _portal() -> str:
    return (_REPO / "src" / "octoever" / "static" / "user.html").read_text(encoding="utf-8")


def test_portal_sends_a_baseline_and_recovers_from_409():
    """门户是**手写无构建页**：「构建通过」证明不了它真发了基线。

    变异：① 删掉 `startEditSpace` 里的 `mcp_ext_baseline` ⇒ 第一句红；
          ② 把 409 分支改成普通 toast（不重取基线）⇒ 第二、三句红
             （用户再点一百次还是 409）。
    """
    html = _portal()
    assert "mcp_ext_baseline: this.spMcpBaseline(t)" in html, \
        "打开编辑面时必须存一份基线"
    assert "spMcpBaseline(t) {" in html, "基线要有唯一产地（两处都用它）"
    assert "r.status === 409" in html, "409 要单独处理"
    # 409 之后必须**重取基线**，否则重试永远失败
    idx = html.index("r.status === 409")
    tail = html[idx:idx + 1200]
    assert "spMcpBaseline(fresh)" in tail, "409 之后要把基线换成服务端真值"
    assert "await this.loadSpaces()" in tail, "409 之后要先回读列表"


def test_portal_空间管理编辑面带上两个空间级开通开关():
    """「代码执行 / 并行子智能体」两列从孤儿页 `spaces.html` 搬进 `/user?tab=spaces`。

    🔴 漏键的症状是**静默不生效**：PUT 的载荷就是整个 `spEditForm`；缺这个键 ⇒
    后端 `TenantUpdateRequest.run_python_on` 收到 `None` ⇒ "这一次不动它" ⇒
    用户勾了、保存成功、列表还是「未开通」。没有任何报错。

    变异见文件末尾 `MUTATIONS`（W1 去掉播种 / W2 勾选框绑错键）。
    """
    html = _portal()
    # ① 表头两列（用户按这两列找开关）
    assert "代码执行" in html, "表头缺「代码执行」列"
    assert "并行子智能体" in html, "表头缺「并行子智能体」列"
    # ② 编辑态的勾选框（v-model 必须绑到 `spEditForm` 的那两个键）
    assert 'v-model="spEditForm.run_python_on"' in html
    assert 'v-model="spEditForm.subagents_parallel_on"' in html
    # ③ 草稿必须**从服务端值播种**（⛔ 写成 false 会把已开通的空间保存成关）
    assert "run_python_on: !!t.run_python_on" in html
    assert "subagents_parallel_on: !!t.subagents_parallel_on" in html
    # ④ 默认值 / 取消编辑两个字面量也要带这两个键（漏一个 ⇒ 下次打开时是 undefined）
    assert html.count("run_python_on:false") == 2
    assert html.count("subagents_parallel_on:false") == 2
    # ⑤ 只读态必须两态可辨（⛔ 不要改成"开通了才画"）
    assert "t.run_python_on ? '已开通' : '未开通'" in html
    assert "t.subagents_parallel_on ? '已开通' : '未开通'" in html


# ── 变异清单（跑法：python scripts/mutate.py tests/test_write_conflict_cas.py --only W1,W2）──

MUTATIONS = [
    ("W1 门户编辑面不再从服务端播种 run_python_on", "src/octoever/static/user.html",
     "run_python_on: !!t.run_python_on,\n        subagents_parallel_on: !!t.subagents_parallel_on }",
     "run_python_on: false,\n        subagents_parallel_on: !!t.subagents_parallel_on }",
     "tests/test_write_conflict_cas.py::test_portal_空间管理编辑面带上两个空间级开通开关"),

    ("W2 代码执行勾选框绑错键（勾它其实改的是名称）", "src/octoever/static/user.html",
     'v-model="spEditForm.run_python_on"',
     'v-model="spEditForm.name"',
     "tests/test_write_conflict_cas.py::test_portal_空间管理编辑面带上两个空间级开通开关"),
]


def test_workbench_pushes_the_baseline_forward_after_success():
    """🔴 工作台：成功后基线必须推进到**刚发出去的那份**。

    不推进的症状是「连点两下，第二下必 409」—— 而两发都是自己发的：第二发拿的是
    上一发的旧基线，自己把自己判成冲突。用户看到的是"自动保存失败"。

    变异：删掉 `_mcpBaseline.disabled_tools = body.disabled_tools` 那一句 ⇒ 本用例红。
    """
    src = (_REPO / "frontend-agent" / "src" / "stores" / "app.js").read_text(encoding="utf-8")
    assert "_mcpBaseline = { disabled_tools:" in src, "回读时必须刷新基线（与界面同一次读）"
    assert "mcp_ext_baseline: baseline" in src, "保存时必须带上基线"
    # 只给本次真会写的那两个键带基线
    assert "if (body.disabled_tools !== undefined) baseline.disabled_tools" in src
    assert "if (body.disabled_skills !== undefined) baseline.disabled_skills" in src
    # 成功后逐键推进
    assert "if (baseline.disabled_tools !== undefined) _mcpBaseline.disabled_tools = body.disabled_tools" in src
    assert "if (baseline.disabled_skills !== undefined) _mcpBaseline.disabled_skills = body.disabled_skills" in src
