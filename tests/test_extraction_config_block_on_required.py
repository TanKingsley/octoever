"""提取配置的 `block_on_required` 往返（前端审计第 ④ 项）。

### 缺陷形状：一个键，两个写面各漏一半

`block_on_required=True` 的语义（`engine_extract.py:293` / `:459`）：必填字段缺失时把结果标
`failed` 并写明「必填字段缺失: …」，而不是降级成 `pending_review`。前端确实有那个控件
（`ConfigsView.vue` 的「必填缺失直接标记失败」勾选框）。

但这条链上有**两处**把它丢了：

1. `POST /configs` 是**逐字段白名单**建 `ExtractionConfig(...)`，没有这个键 ⇒ 永远落 dataclass
   默认值 `False` ⇒ **创建时勾了等于没勾**。
2. `GET /configs/{id}` 的返回里没有这个键 —— 而前端 `configs.js::openEdit` 拿这份载荷
   **直接当编辑表单的初值** ⇒ `<input type="checkbox">` 的 v-model 拿到 `undefined` ⇒ 渲染成
   **未勾选**。于是：值本来是 True 的配置**看起来是关的**，「取消勾选」这个自然动作根本不存在
   （要关得先点开、再点关）。

第 2 处还连带三处用户动作：**复制配置**（GET→POST）、**导出/导入**（GET→文件→POST）都会丢这个
标志。修掉这两处，四条路径一起好。

🔴 **不是「后端存了、前端没读」的单侧问题**：`update_config` 的 `allowed` 集合里**有**
`block_on_required`（`store.py:426-428`）⇒ 两个写面口径不一致，而**update 侧一致、create 侧不一致**
恰恰是最难被发现的那种（编辑一遍就对了，新建的永远不对）。

### 骑手：两个写面的**形状闸门**（体不是 JSON 对象 ⇒ 400）与**类型闸门**（布尔列塞非布尔 ⇒ 400）

都不是本缺陷，但都在同两个端点上、都是「500 冒充服务器故障」：
裸 `request.json()`（C 批给 tasks/results 收了，config 这两条漏在外面）· 裸 `setattr`
（`"yes"` 落在 `Boolean` 列的绑定阶段炸）。⛔ 判据都不许写成单键特例 —— 类型闸门的键集
**从 ORM 表推导**，有用例钉住它等于 ORM 的布尔列。

### 为什么判据是「整行快照 + 内存副本」两份

`store.create_config` 同时写 ORM 行与 `self._configs` 内存副本，`get_config()` 读的是后者
⇒ 只看一处会漏掉「另一处没同步」这一类缺陷（与 `test_extraction_put_whitelist.py` 同一纪律）。

### 变异说明写在每条 docstring 里 —— 本仓铁律：**没红的用例是空用例**
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import pytest
from sqlalchemy import Boolean

from octoever.api.routes_extraction_config import _BOOL_COLUMNS
from octoever.extraction.store import ExtractionConfig as ConfigDC
from octoever.extraction.store import get_extraction_store
from octoever.models.extraction import ExtractionConfig as _ConfigRow

_FE_SRC = Path(__file__).resolve().parents[1] / "frontend-extraction" / "src"

JWT_SECRET = "test-secret-for-config-block-on-required"

#: 本用例扫的两个文件 —— ⛔ **不能扫整个前端**：`ModelsView.vue` / `stores/models.js` 里
#: 也有一个 `store.editing`，那是**模型配置**的另一套字段（`api_key`/`dify_*`…），
#: 混进来会造出与提取配置无关的假红。
_FE_FORM_FILES = ("views/ConfigsView.vue", "stores/configs.js")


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


def _snap_config(cid: str, tenant: str = "default") -> dict:
    """整行所有列的快照（别挑几个字段看 —— 会漏掉「另一处循环没修」）。"""
    from octoever.models.base import get_meta_session
    from octoever.models.extraction import ExtractionConfig as EC

    session = get_meta_session()
    try:
        row = session.query(EC).filter_by(id=cid, tenant_id=tenant).one()
        return {c.name: getattr(row, c.name) for c in EC.__table__.columns}
    finally:
        session.close()


def _create(c, name: str, **extra) -> str:
    r = c.post("/api/v1/extraction/configs", json={"name": name, **extra})
    assert r.status_code == 200, r.text
    return r.json()["id"]


# ═══════════════════════════════════════════════════════════
#  写面 ①：POST /configs 不许丢这个键
# ═══════════════════════════════════════════════════════════

def test_create_persists_block_on_required(_jwt_secret):
    """🔴 头条：创建时带 `True` ⇒ 库里那一行与内存副本都必须是 `True`。

    这条钉的正是「勾了等于没勾」：`POST /configs` 此前用逐字段白名单建 dataclass，
    没有这个键 ⇒ 静默落默认值 `False`。

    变异：① 删掉 `create_config` 里的 `block_on_required=body.get(...)` ⇒ 两处都变
    `False` ⇒ 红；② 只写 ORM 行不写内存副本（把 `store.create_config` 末尾那句
    `self._configs[cfg.id] = cfg` 删掉）⇒ 快照仍是 True 但 `get_config()` 读不到 ⇒ 红。
    """
    cid = _create(_client("cfg_bool"), "必填阻断", block_on_required=True)

    row = _snap_config(cid)
    assert row["block_on_required"] is True, f"整行快照里应为 True，实得 {row['block_on_required']!r}"
    assert get_extraction_store("default").get_config(cid).block_on_required is True, \
        "内存副本也必须带上它（`get_config()` 读的是这一份）"


def test_create_without_the_key_stays_false(_jwt_secret):
    """不带这个键 ⇒ `False`。⛔ 别为了「让勾选框显得有用」把它默认成 `True`：
    `block_on_required` 会让必填缺失的记录**直接失败**，改默认值等于对所有存量调用方
    （DAG / 调度 / 回环工具）收紧语义。

    变异：把 create 里的默认值改成 `body.get("block_on_required", True)` ⇒ 红。
    """
    cid = _create(_client("cfg_bool_def"), "没带这个键")
    assert _snap_config(cid)["block_on_required"] is False
    assert get_extraction_store("default").get_config(cid).block_on_required is False


# ═══════════════════════════════════════════════════════════
#  读面：GET /configs/{id} 必须把它交回给编辑表单
# ═══════════════════════════════════════════════════════════

def test_detail_get_returns_it(_jwt_secret):
    """详情载荷必须带这个键且值正确 —— 编辑表单的初值就是这份载荷。

    少一个键 ≠ 空着：checkbox 的 v-model 拿到 `undefined` 会渲染成**未勾选**
    ⇒ 值本来是 `True` 的配置看起来是关的，用户「取消勾选」这个动作无从下手。

    变异：删掉 `get_config` 返回里的 `"block_on_required": c.block_on_required`
    ⇒ 本用例与下面两条反漂移/往返用例一起红。
    """
    c = _client("cfg_bool_get")
    cid = _create(c, "详情要带回来", block_on_required=True)

    payload = c.get(f"/api/v1/extraction/configs/{cid}").json()
    assert "block_on_required" in payload, f"详情载荷缺这个键：{sorted(payload)}"
    assert payload["block_on_required"] is True


def test_edit_form_bound_keys_are_all_in_the_detail_payload(_jwt_secret):
    """🔴 反漂移：编辑表单绑的**每一个** `store.editing.X` 都必须在详情载荷里。

    这不是「抄一遍前端代码」，是钉「表单能显示真实状态」这件事本身：
    绑了一个载荷里没有的键 ⇒ 那个控件显示的是**错的**（不是空的），而本仓后端用例
    一条都不会红 —— 这才是真正的漂移方向。本次的 `block_on_required` 就是这个形状。

    变异：① 从 `get_config` 的返回里删掉任意一个被绑定的键 ⇒ 红；
    ② 前端新增一个 `store.editing.newField` 绑定而路由不返回 ⇒ 红（**前端先红**）。
    """
    keys = set()
    for rel in _FE_FORM_FILES:
        text = (_FE_SRC / rel).read_text(encoding="utf-8")
        keys |= set(re.findall(r"store\.editing\.([A-Za-z_$][\w$]*)", text))
    assert keys, f"一个绑定都没扫到 ⇒ 正则或路径失效了，这条用例是空用例（{_FE_FORM_FILES}）"

    c = _client("cfg_bool_form")
    cid = _create(c, "表单绑定集")
    payload = c.get(f"/api/v1/extraction/configs/{cid}").json()

    missing = sorted(k for k in keys - set(payload) if k != "id")
    assert not missing, f"表单绑了但详情载荷没有：{missing} ⇒ 那些控件显示的是错的"


def test_copy_and_export_round_trip_keeps_it(_jwt_secret):
    """GET 详情 → 原样 POST 回去（前端「复制配置」与「导出/导入」走的正是这条路）⇒ 标志保住。

    这条是**用户动作级**的判据：它不关心是哪一处漏的，只要两端有一端漏就红。
    ⛔ 与上面两条的区别：上面钉的是两个端点各自的形状，这条钉的是它们**接起来**还成立。

    变异：任一端漏（create 不认 / 详情不返回）⇒ 红。
    """
    c = _client("cfg_bool_copy")
    cid = _create(c, "被复制的老配置", block_on_required=True)

    detail = c.get(f"/api/v1/extraction/configs/{cid}").json()
    for k in ("id", "created_at", "updated_at"):      # 前端 copyConfig 就是这么删的
        detail.pop(k, None)
    detail["name"] = detail["name"] + " (副本)"
    r = c.post("/api/v1/extraction/configs", json=detail)
    assert r.status_code == 200, r.text

    assert _snap_config(r.json()["id"])["block_on_required"] is True, "复制出来的副本把标志丢了"


# ═══════════════════════════════════════════════════════════
#  PUT 的语义：缺键 = 不动它（这条语义是「关不掉」的另一半）
# ═══════════════════════════════════════════════════════════

def test_put_without_the_key_leaves_it_alone(_jwt_secret):
    """PUT 不带这个键 ⇒ 库里那一列**逐字不动**（`store.update_config` 只 setattr 体里**出现**的键）。

    ⚠️ 这条语义是本次缺陷能「悄悄活着」的原因，也是将来最容易被顺手破坏的地方：
    谁在路由里补一句 `body.setdefault("block_on_required", False)`「补个默认值」，
    所有「改个名字」的保存就会**静默关掉**这个标志。

    变异：在 `update_config` 路由里加 `body.setdefault("block_on_required", False)`
    ⇒ 本用例红。
    """
    c = _client("cfg_bool_put")
    cid = _create(c, "改名前", block_on_required=True)

    assert c.put(f"/api/v1/extraction/configs/{cid}", json={"name": "改名后"}).status_code == 200

    row = _snap_config(cid)
    assert row["name"] == "改名后"
    assert row["block_on_required"] is True, "缺键的 PUT 不该动这一列"
    assert get_extraction_store("default").get_config(cid).block_on_required is True


# ═══════════════════════════════════════════════════════════
#  骑手：两个 config 端点的体形状闸门（C 批收口时漏掉的这两条）
# ═══════════════════════════════════════════════════════════

_NOT_AN_OBJECT = [("", "空体"), ("null", "null"), ("[1, 2]", "数组"), ('"abc"', "字符串")]


@pytest.mark.parametrize("raw,what", _NOT_AN_OBJECT, ids=[w for _, w in _NOT_AN_OBJECT])
def test_create_rejects_non_object_body(_jwt_secret, raw, what):
    """`POST /configs` 的体不是 JSON 对象 ⇒ **400 且说人话**（不是 500）。

    此前是裸 `await request.json()`：空体 ⇒ `JSONDecodeError` ⇒ **500**；
    数组/字符串 ⇒ `body.get` 属性错误 ⇒ **500**（调用方以为服务器坏了）。

    变异：把 `read_json_object` 换回 `await request.json()` ⇒ 空体那条变 500 ⇒ 红。
    """
    r = _client("cfg_body_post").post("/api/v1/extraction/configs", content=raw,
                                      headers={"Content-Type": "application/json"})
    assert r.status_code == 400, (what, r.status_code, r.text)
    assert "JSON 对象" in r.json()["detail"], (what, r.json())


@pytest.mark.parametrize("raw,what", _NOT_AN_OBJECT, ids=[w for _, w in _NOT_AN_OBJECT])
def test_update_rejects_non_object_body(_jwt_secret, raw, what):
    """`PUT /configs/{id}` 必须是**同一道**闸门（两个写面两种口径 = 迟早漂移）。

    变异：把这一处换回裸 `await request.json()` ⇒ 红。
    """
    c = _client("cfg_body_put")
    cid = _create(c, "体形状")
    r = c.put(f"/api/v1/extraction/configs/{cid}", content=raw,
              headers={"Content-Type": "application/json"})
    assert r.status_code == 400, (what, r.status_code, r.text)
    assert "JSON 对象" in r.json()["detail"], (what, r.json())


# ═══════════════════════════════════════════════════════════
#  骑手 2：布尔列的**类型**闸门（`"yes"` / `1` / `null` ⇒ 400，不是 500）
# ═══════════════════════════════════════════════════════════

#: 值一律写成**合法 JSON 字面量**再拼进体里 —— ⛔ 别写成裸的 `yes`：那样连 JSON 都不是，
#: 会先被 `read_json_object` 以「必须是一个 JSON 对象」挡掉 ⇒ 测的是另一道闸门（假绿）。
#: 三元组第三项是**用户名后缀**：⛔ 不能从 `raw` 现切（3.11 的 f-string 里不许出现反斜杠，
#: 而且 `{}`/`[]` 切出来是空串 ⇒ 同名用户撞库）。
_NOT_BOOL = [('"yes"', '字符串 yes', "str_yes"), ('"true"', '字符串 true', "str_true"),
             ('"false"', '字符串 false', "str_false"),
             ("1", "数字 1", "int1"), ("0", "数字 0", "int0"),
             ("null", "null", "null"), ("{}", "对象", "dict"), ("[]", "数组", "list")]


def _put_bool(c, cid: str, key: str, raw: str):
    return c.put(f"/api/v1/extraction/configs/{cid}",
                 content=f'{{"{key}": {raw}}}',
                 headers={"Content-Type": "application/json"})


@pytest.mark.parametrize("raw,what,slug", _NOT_BOOL, ids=[w for _, w, _ in _NOT_BOOL])
def test_put_rejects_non_bool_value(_jwt_secret, raw, what, slug):
    """`PUT` 给布尔列塞非布尔 ⇒ **400 且说人话**（此前是 `StatementError` ⇒ 500）。

    实测（SQLite）：`{"block_on_required": "yes"}` ⇒ `StatementError: Not a boolean value: 'yes'`，
    抛在 `session.commit()` 的绑定阶段，路由没人接 ⇒ 500。三种值的理由各不同（见路由的
    `_require_bool_columns` docstring）：字符串是类型错、`1`/`0` 是"数字当布尔"的调用方 bug
    （库里能落成 0/1，但静默收下等于把它存进库）、`null` 会撞 `nullable=False` ⇒ IntegrityError。

    🔴 还要钉住**什么都没发生**：400 那次必须一列都不动 —— 否则修好 500 却换来半截写入，
    比 500 更坏。

    变异：把 `update_config` 里的 `_require_bool_columns(body)` 删掉 ⇒ 这条（8 个参数全）红。
    """
    c = _client(f"cfg_bool_t_{slug}")
    cid = _create(c, "类型闸门", block_on_required=True)
    before = _snap_config(cid)

    r = _put_bool(c, cid, "block_on_required", raw)
    assert r.status_code == 400, (what, r.status_code, r.text)
    detail = r.json()["detail"]
    assert "block_on_required" in detail and "布尔值" in detail, (what, detail)
    assert _snap_config(cid) == before, f"{what}：被拒的那次不该动任何一个格子"


@pytest.mark.parametrize("raw,what,slug", _NOT_BOOL, ids=[w for _, w, _ in _NOT_BOOL])
def test_create_rejects_non_bool_value(_jwt_secret, raw, what, slug):
    """`POST` 是**同一道**闸门（它死在插入绑定阶段，和 PUT 是同一个洞）。

    变异：把 `create_config` 里的那行删掉 ⇒ 红（空体那条仍是 400，但这里是 500）。
    """
    c = _client(f"cfg_bool_c_{slug}")
    r = c.post("/api/v1/extraction/configs", content=f'{{"name": "类型闸门", "block_on_required": {raw}}}',
               headers={"Content-Type": "application/json"})
    assert r.status_code == 400, (what, r.status_code, r.text)
    assert "布尔值" in r.json()["detail"], (what, r.json())


def test_put_rejects_non_bool_enabled_too(_jwt_secret):
    """`enabled` 也在闸门里 ⇒ 证明判据是**列类型**，不是硬编码的 `block_on_required`。

    `enabled` 是另一条用户路径（列表里的启停走 `/toggle`），但它同样是 `Boolean` 列、
    同样能被 `PUT` 直接改 ⇒ 同一个洞。⛔ 这条用例是「别把闸门写成单键特例」的钉子。

    变异：把 `_BOOL_COLUMNS` 写成 `frozenset({"block_on_required"})` ⇒ 红（本用例 + 反漂移那条）。
    """
    c = _client("cfg_bool_enabled")
    cid = _create(c, "启停类型")
    before = _snap_config(cid)

    r = _put_bool(c, cid, "enabled", '"yes"')
    assert r.status_code == 400, (r.status_code, r.text)
    assert "enabled" in r.json()["detail"], r.json()
    assert _snap_config(cid) == before


def test_real_bools_still_pass_both_faces(_jwt_secret):
    """闸门不能把**正常输入**一起挡掉 —— 两个写面 `true`/`false` 都要 200 且落对值。

    这条是上面那批「必须 400」的**反向钉子**：把 `isinstance(v, bool)` 写成恒真
    （或者干脆 `return` 掉整个函数）时，上面全绿而这批用例才是唯一会红的地方。

    变异：`not isinstance(v, bool)` ⇒ `isinstance(v, (bool, int))` ⇒ `1`/`0` 被放行
    （上面的 `数字 1` / `数字 0` 两条红）；把 `raise` 改成 `return` ⇒ 全部红。
    """
    c = _client("cfg_bool_ok")
    cid = _create(c, "真布尔", block_on_required=False)

    assert c.put(f"/api/v1/extraction/configs/{cid}", json={"block_on_required": True}).status_code == 200
    assert _snap_config(cid)["block_on_required"] is True
    assert c.put(f"/api/v1/extraction/configs/{cid}", json={"block_on_required": False}).status_code == 200
    assert _snap_config(cid)["block_on_required"] is False

    r = c.post("/api/v1/extraction/configs", json={"name": "真布尔 2", "block_on_required": True})
    assert r.status_code == 200, r.text
    assert _snap_config(r.json()["id"])["block_on_required"] is True


def test_bool_gate_covers_exactly_the_orm_boolean_columns(_jwt_secret):
    """反漂移：闸门的键集 **=** ORM 的布尔列，且 dataclass 上声明成 `bool` 的字段全在其中。

    两个方向都卡：① 有人把 `_BOOL_COLUMNS` 改回手写清单（漏掉后来的布尔列）⇒ 红；
    ② dataclass 新加一个 `bool` 字段、ORM 那边却不是 `Boolean` 列（或相反）⇒ 那个键的
    **闸门是空的**（值绕过去直接撞 500），⇒ 红。判据取自 ORM 表与 dataclass 本身，⛔ 不抄常量。

    变异：`_BOOL_COLUMNS` 换成手写的 `frozenset({"block_on_required"})` ⇒ 红。
    """
    assert _BOOL_COLUMNS, "闸门键集是空的 ⇒ 这道门根本没在挡（假绿）"

    orm_bool = {c.name for c in _ConfigRow.__table__.columns if isinstance(c.type, Boolean)}
    assert orm_bool == set(_BOOL_COLUMNS), f"闸门键集 {sorted(_BOOL_COLUMNS)} ≠ ORM 布尔列 {sorted(orm_bool)}"

    dc_bool = {f.name for f in dataclasses.fields(ConfigDC) if str(f.type).strip() == "bool"}
    assert dc_bool == orm_bool, f"dataclass 的 bool 字段 {sorted(dc_bool)} ≠ ORM 布尔列 {sorted(orm_bool)}"
