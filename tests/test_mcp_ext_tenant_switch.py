"""租户级「外部工具」开关（⑤ P0b）—— **全案唯一「写错就是安全事故」的一处**。

## 🔴 本文件的全部重量压在一条不变式上：**缺键 = 关**

`utils/tenant_features.py` 的不变式是「缺键 = 开」（缺键是升级前的历史行，
多给一个模块最多是"多给了"）。本开关的语义完全不同：它管的是
**「允不允许把本租户数据发给平台外的第三方」**。写成 `feats.get("mcp_ext", True)`
= **给所有存量空间静默开通一个第三方工具面**，没有任何人点过同意。

⇒ 判据只能来自**显式写过**的那一列。本文件用三种输入钉它：

1. **列是 NULL**（存量行升级后的真实形态）⇒ 关；
2. **列是 `{}` / 脏值**（`{"enabled": "yes"}`）⇒ 关；
3. **模块能力全开**（`nl2sql` / `crawl` / `extraction` / `agent` 全 True）**但没开这个** ⇒ 关。

第 3 条是本文件的核心：它正面排除「把两个开关合并成一个 dict / 共用一个默认值」这个错法。

⚠️ 另一条同样重要：**它必须是**独立的一列，不能塞进 `features`。
`test_switch_is_not_inside_features` 盯这条 —— 塞进去的第一个后果就是默认值方向打架。

## ⑥ / 本批起这一列多了**两张停用表**，**与总开关方向相反**

`{"enabled": bool, "disabled_skills": ["<服务id>/<能力包id>", ...],
   "disabled_tools": ["<内置工具裸名>", ...]}`。
两张表都不是新列（所以 ⑥ 与本批都是零迁移），而且与总开关**共用同一次读、同一条缓存**。

🔴 **`disabled_tools` 与「外部工具」毫无关系** —— 内置工具是平台自带的，不需要任何授权，
借这一列纯粹为零迁移。判据是「这个空间想不想要平台自带的能力」，不是「数据出不出平台」。
（用例见 `test_agent_tools.py::test_builtin_tools_survive_without_mcp_ext`。）

🔴 **三个子键缺省方向不一致，这是本文件第二半的全部重量**：
`enabled` 缺键 = **关**（**授权**：允不允许把数据发给平台外）；
两张 `disabled_*` 缺键 = **全开**（**运营裁剪**：本空间不想要哪个）。
授权必须先给过，裁剪才有意义 ⇒ 方向不同不是笔误。见
`utils/tenant_mcp_ext` 的模块 docstring（那里还写死了"函数名一律带 `off`/`disabled`"的纪律
—— 旧名 `skills_on` / `mcp_ext_skills` 留着的话，照名字读代码的人会把它改成 `not in`，
**静默全关**，而不会有任何用例变红）。

⚠️ 新语义下「空停用表」与「什么配置都没写」是**同一件事**（都 = 全开）⇒ 本文件的
端到端用例**必须**同时断言"停用了一个包时其余包还在"，否则「一个元素就全灭」
也能过（那正是把停用表读回成白名单的症状）。

## 🔴 fail-closed 现在**完全依赖两个值同源同败**

`_snapshot` 读库失败回落 `_FAIL_CLOSED = (False, frozenset(), frozenset())`。
翻转后"空集 = 全开" ⇒ 单独看后两个值是**最宽松**的。三者必须来自同一个 `try`、同一个 `raw`。
`test_read_failure_falls_back_to_off` 用**端到端**（`external_specs == []`）钉这件事 ——
只断言 `mcp_ext_enabled is False` 是不够的（那钉不住后两元）。
"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from octoever.agent.registry import ToolCtx
from octoever.cost.store import RECORD_TYPES
from octoever.main import app
from octoever.mcp_ext import config_store as cs
from octoever.mcp_ext import loader
from octoever.utils import tenant_features as tf
from octoever.utils import tenant_mcp_ext as tme
from octoever.utils.tenant_store import get_tenant_store

JWT_SECRET = "test-secret-for-mcp-ext-tenant-tests-0123456789"


@pytest.fixture(autouse=True)
def _clear_caches():
    tf._features_cache.clear()
    tme._cache.clear()
    loader.invalidate()
    loader._refresh_task = None
    yield
    tf._features_cache.clear()
    tme._cache.clear()
    loader.invalidate()
    loader._refresh_task = None


def _token(username: str, role: str, tenant_id: str = "default") -> str:
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    return create_token(username, tenant_id, role)


@pytest.fixture
def sa_client():
    return TestClient(app, headers={"Authorization": f"Bearer {_token('sa_ext', 'super_admin')}"})


@pytest.fixture
def admin_client():
    return TestClient(app, headers={"Authorization": f"Bearer {_token('admin_ext', 'admin')}"})


def _tenant(tid: str) -> str:
    """建一个空间并把那一列**清成 NULL** —— 即「升级前就存在的行」的真实形态。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant as TenantModel

    get_tenant_store().create(tid, f"外部工具测试 {tid}", "")
    session = get_meta_session()
    try:
        session.query(TenantModel).filter(TenantModel.tenant_id == tid).update({"mcp_ext": None})
        session.commit()
    finally:
        session.close()
    tme.invalidate_mcp_ext(tid)
    return tid


def _ext(**kw) -> dict:
    """`GET/PUT` 回显里那一列的**完整**形状。

    🔴 抽成一处是**有意的**：本批之前，每一处断言都手写
    `{"enabled": …, "disabled_skills": …}`，加第三个子键时**六处全红** ——
    而红的原因是"形状变了"，不是"语义变了"，逐处去改等于把同一个形状抄六遍。
    ⇒ 每加/改一个子键**只改这里**（写侧的 `_mcp_ext_out` 是它的镜像）。
    """
    d = {"enabled": False, "disabled_skills": [], "disabled_tools": []}
    d.update(kw)
    return d


# ═══════════════════════════════════════════════════════════
# 1. 归一函数：只认显式的 {"enabled": True}
# ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("raw,expected", [
    (None, False),                       # 列是 NULL —— **存量行的真实形态**
    ({}, False),                         # 空对象
    ({"enabled": False}, False),
    ({"enabled": True}, True),
    ({"enabled": "yes"}, False),         # 字符串不是真值（宽容解读的方向是"把数据发出去"）
    ({"enabled": 1}, False),
    ({"enabled": True, "foo": 1}, True),  # 多余键不影响
    ("true", False),                     # 脏 JSON（不是 dict）
    ([], False),
])
def test_mcp_ext_on_only_accepts_explicit_true(raw, expected):
    """🔴 **缺键 / 非 dict / 值畸形 ⇒ 关**（fail-closed）。

    变异：把 `raw.get("enabled") is True` 改成 `raw.get("enabled", True)`（或去掉 `is True`）
    ⇒ 前四行立刻变红 —— 那就是「给所有存量空间静默开通第三方工具面」。
    """
    assert tme.mcp_ext_on(raw) is expected


@pytest.mark.parametrize("raw,expected", [
    (None, set()),                                        # 列是 NULL —— **存量行的真实形态**
    ({}, set()),                                          # 空对象
    ({"disabled_skills": []}, set()),                     # 空停用表 —— 与缺键同义（没有三态）
    ({"disabled_skills": ["a/b"]}, {"a/b"}),
    ({"disabled_skills": ["a/b", "c/d"]}, {"a/b", "c/d"}),
    ({"disabled_skills": "a/b"}, set()),                  # 🔴 字符串不是数组（逐字符迭代的坑）
    ({"disabled_skills": {"a/b": True}}, set()),          # 🔴 遗留的**白名单**形状
    ({"disabled_skills": [1, {}]}, set()),                # 全是脏元素
    ({"disabled_skills": ["a/b", 1, None]}, {"a/b"}),     # 🔴 脏元素被忽略，**其余照常生效**
    ({"disabled_skills": ["a/b"], "enabled": True}, {"a/b"}),   # 与总开关互不影响
    ("a/b", set()),                                       # 脏 JSON（整个不是 dict）
])
def test_skills_off_reads_only_string_elements(raw, expected):
    """🔴 停用表：**只认字符串元素**，缺键 / 非数组 / 脏元素一律忽略。

    ⚠️ 这一条测的是**读侧**（`skills_off`），与写侧的
    `test_put_rejects_non_list_or_non_string_elements` **不是同一条** ——
    写侧只保证"我们写进去的是干净的"，而库里还躺着**手工改的 / 老版本写的**值
    （这正是 `mcp_ext_on` 那条同款用例存在的理由）。

    🔴 尤其注意 `["a/b", 1, None]` 那一行：**一个脏元素不能把整张表扔掉** ——
    扔掉的话，一次误写就**静默恢复全部包**（停用表被清空 = 全开），
    而症状是"我明明停用了它却还在"、且库里那条畸形值还留着。

    🔴 `"a/b"`（光秃秃一个字符串）那一行：字符串是序列，`for x in "a/b"` 会逐字符迭代
    ⇒ 读侧会得到 `{"a", "/", "b"}` 这样的垃圾键。垃圾键**匹配不上任何真实包**
    ⇒ 碰巧无害 ⇒ **没有任何断言会因此变红**。所以必须直接钉 `skills_off` 的返回值，
    不能指望端到端用例发现它。

    变异：把 `if isinstance(k, str)` 去掉 ⇒ 最后两行红；把整表判空改成 `return set()`
    ⇒ `["a/b", 1, None]` 那行红。
    """
    assert tme.skills_off(raw) == frozenset(expected)


@pytest.mark.parametrize("raw,expected", [
    (None, set()),                                    # 列是 NULL —— 存量行的真实形态
    ({}, set()),
    ({"disabled_tools": []}, set()),                  # 空停用表 —— 与缺键同义（**全开**）
    ({"disabled_tools": ["sql_query"]}, {"sql_query"}),
    ({"disabled_tools": ["sql_query", "kb_list"]}, {"sql_query", "kb_list"}),
    ({"disabled_tools": "sql_query"}, set()),         # 🔴 字符串不是数组（逐字符迭代的坑）
    ({"disabled_tools": ["sql_query", 1, None]}, {"sql_query"}),  # 脏元素被忽略，其余照常生效
    # 🔴 与另两个子键**互不影响**：三张表住在同一个 dict 里，读侧必须是三个独立函数
    ({"enabled": True, "disabled_tools": ["kb_list"]}, {"kb_list"}),
    ({"disabled_skills": ["srv/a"], "disabled_tools": ["kb_list"]}, {"kb_list"}),
    ("sql_query", set()),
])
def test_tools_off_reads_only_string_elements(raw, expected):
    """🔴 **内置工具**的停用表：与 `skills_off` 同一条实现（`_stop_list`），缺键 = 全开。

    ⚠️ 与 `skills_off` **必须**是两份独立读取：合并成一张表的症状是
    「停用 `sql_query`」与「停用某个恰好叫 `sql_query` 的能力包」变成同一句话 ——
    而前者根本不需要任何授权（内置工具是平台自带的）。

    变异：把 `_stop_list(raw, "disabled_tools")` 的键名改成 `"disabled_skills"`
    ⇒ 中间几行红（读的是另一张表）。
    """
    assert tme.tools_off(raw) == frozenset(expected)


def test_builtin_tools_off_never_consults_enabled():
    """🔴🔴 **本批最容易犯、症状最像"没配好"的一个错的判决用例。**

    `builtin_tools_off` 与 `mcp_ext_enabled` 住在同一个模块、读同一次库、共用同一条缓存
    ⇒ 下一个人**极容易**顺手写成「开通了外部工具才谈得上停用内置工具」。
    写错的后果：**所有没开通外部工具的空间连 `sql_query` 一起丢**，
    整个「智能调度」退化成普通聊天，而界面上没有任何红灯。

    变异：`builtin_tools_off` 里加一句 `if not mcp_ext_enabled(tid): return frozenset()`
    ⇒ 本用例红。**注意 `_FAIL_CLOSED` 那一半也要一起看**：读库失败时两个值同时回落，
    所以"enabled=False 但停用表仍被读到"这个组合**只能**由这条用例覆盖。
    """
    tid = _tenant("t_ext_tools_off")
    # 列是 NULL ⇒ enabled=False，但停用表**照样读得到**（缺键 = 空集 = 全开）
    assert tme.mcp_ext_enabled(tid) is False
    assert tme.builtin_tools_off(tid) == frozenset()
    # 写进一个停用项，**总开关仍然关着** —— 读侧必须原样读出来
    get_tenant_store().update(tid, mcp_ext={"disabled_tools": ["kb_list"]})
    tme.invalidate_mcp_ext(tid)
    assert tme.mcp_ext_enabled(tid) is False, "这条用例的前提：总开关是关的"
    assert tme.builtin_tools_off(tid) == frozenset({"kb_list"}), \
        "总开关关着时内置工具停用表读不到了 —— 这会连 sql_query 一起丢"


# ═══════════════════════════════════════════════════════════
# 2. 与「能力模块」是两个独立开关，**默认值方向相反**
# ═══════════════════════════════════════════════════════════

def test_module_features_full_does_not_turn_it_on():
    """🔴 核心用例：**模块能力全开 ≠ 外部工具开通**。

    这一条正面排除「把 mcp_ext 塞进 `features` 那个 dict / 共用一个默认值」这个错法：
    存量空间的 `features` 是「缺键 = 开」，如果本开关跟着那个默认值走，
    这里每个模块都是 True，本断言必然红。

    变异：`mcp_ext_enabled` 改成读 `get_features(tenant_id).get("mcp_ext", True)` ⇒ 变红。
    """
    tid = _tenant("t_ext_default")
    feats = tf.get_features(tid)
    assert set(feats) == set(RECORD_TYPES) and all(feats.values()), feats   # 能力全开
    assert tme.mcp_ext_enabled(tid) is False, "模块全开就把外部工具也开通了"


def test_switch_is_not_inside_features():
    """本开关**不属于** `RECORD_TYPES`（它是横切的准入开关，不是第 5 个模块）。"""
    assert "mcp_ext" not in RECORD_TYPES


# ═══════════════════════════════════════════════════════════
# 3. 端到端：开关真的决定「挂不挂外部工具」
# ═══════════════════════════════════════════════════════════

def _warm_platform_config_and_cache():
    """平台侧配好一台 server（**两个能力包**）并塞一份**新鲜**的发现缓存（不产生任何外呼）。

    🔴 **两个包是必须的**，不是铺张：只配一个包的话，「停用表被读成了白名单」
    （即"表里有一个键 ⇒ 其余全灭"）也能让所有断言通过。
    两个包才能把「**逐个**停用」与「一个元素就全灭」区分开。
    """
    cs.save_config({"enabled": True, "internal_host_allowlist": [], "servers": [
        {"id": "legal", "url": "https://mcp.example.com/mcp", "enabled": True, "headers": {},
         "tools": {"q": {"enabled": True, "data_egress": "none"},
                   "r": {"enabled": True, "data_egress": "none"}},
         "skills": [{"id": "q", "tool": "q", "enabled": True},
                    {"id": "r", "tool": "r", "enabled": True}]},
    ]})
    loader._CACHE["legal"] = loader._Entry(
        tools=[{"name": "q", "description": "查法条", "schema": {"type": "object"},
                "readonly": True},
               {"name": "r", "description": "查判例", "schema": {"type": "object"},
                "readonly": True}],
        expire_at=time.monotonic() + 300)


def _ctx(tid: str) -> ToolCtx:
    return ToolCtx(tenant_id=tid, username="alice")


def test_loader_gates_on_tenant_switch_end_to_end():
    """🔴 端到端：同一份平台配置 + 同一份缓存，**只改租户开关** ⇒ 装配结果随之翻转。

    这样一条用例能同时证明三件事：开关真的读得到、真的在装配路径上、
    关掉之后**不是"少挂一个工具"而是"一个都不挂"**。

    🔴 第二段是 ⑥ 翻转（白名单 → 停用表）的核心：**存量行直接拿到全部包**。
    `{"enabled": True}` 就是升级那一刻的真实形态（库里**零行**有 `disabled_skills`），
    缺键 = 全开。谁把它改回"缺键 = 关"，这一段立刻变红 —— 那正是**升级悬崖**。
    """
    tid = _tenant("t_ext_live")
    _warm_platform_config_and_cache()

    assert [s.name for s in loader.external_specs(tid, _ctx(tid))] == [], \
        "租户没开通，外部工具却挂上了"

    store = get_tenant_store()
    # ⚠️ 这就是升级那一刻的存量行：`enabled` 开着、**没有 disabled_skills 键**。
    store.update(tid, mcp_ext={"enabled": True})
    tme.invalidate_mcp_ext(tid)          # 写侧必须主动失效，否则要等满 TTL
    assert sorted(s.name for s in loader.external_specs(tid, _ctx(tid))) == \
        ["mcp__legal__q__q", "mcp__legal__r__r"], \
        "开了外部工具、也没停用任何包，却一个都没挂上（这就是升级悬崖）"

    # 只停用 q ⇒ **q 消失、r 还在**。这一条同时排除"一个元素就全灭"（白名单读法）
    # 与"停用表被忽略"（闸门被摘）两种错法。
    store.update(tid, mcp_ext={"enabled": True, "disabled_skills": ["legal/q"]})
    tme.invalidate_mcp_ext(tid)
    assert [s.name for s in loader.external_specs(tid, _ctx(tid))] == ["mcp__legal__r__r"], \
        "停用表没被当成逐个停用（要么没生效，要么一停就全灭）"

    # 全部停用 ⇒ 一个都不挂（这才是 `empty_toolset_reason` 第三支唯一能触发的方式）。
    store.update(tid, mcp_ext={"enabled": True, "disabled_skills": ["legal/q", "legal/r"]})
    tme.invalidate_mcp_ext(tid)
    assert loader.external_specs(tid, _ctx(tid)) == []

    # 总开关关掉 ⇒ 停用表写什么都没用。
    store.update(tid, mcp_ext={"enabled": False, "disabled_skills": []})
    tme.invalidate_mcp_ext(tid)
    assert loader.external_specs(tid, _ctx(tid)) == []


def test_tenant_cache_is_actually_used():
    """进程内 TTL 缓存确实生效（它在**每一次问答**的装配路径上，不缓存 = 每轮多查一次库）。

    ⚠️ ⑥ 起缓存值是 **3 元组**、本批扩成 **4 元组**
    `(到期, 开关, 停用的能力包, 停用的内置工具)` —— 这里的构造跟着改，
    用例意图不变（「写进缓存的值被直接读到，且失效后回落查库」）。
    """
    tid = _tenant("t_ext_cache")
    assert tme.mcp_ext_enabled(tid) is False
    tme._cache[tid] = (time.monotonic() + 45, True,
                       frozenset({"srv/a"}), frozenset({"kb_list"}))
    assert tme.mcp_ext_enabled(tid) is True
    assert tme.mcp_ext_disabled_skills(tid) == frozenset({"srv/a"})
    assert tme.builtin_tools_off(tid) == frozenset({"kb_list"})
    tme.invalidate_mcp_ext(tid)
    assert tme.mcp_ext_enabled(tid) is False
    assert tme.mcp_ext_disabled_skills(tid) == frozenset()
    assert tme.builtin_tools_off(tid) == frozenset()


def test_skills_gate_summary_subtracts_not_intersects():
    """🔴 `skills_gate_summary` **自己的算术**：第二个返回值是 `avail - 停用集`。

    ⚠️ 这条必须单独存在，因为 `test_agent_tools.py` 里那一整组用例**把整个函数打桩了**
    —— 拿交集写、拿 `avail` 原样返回、甚至返回常数，那一组全都照绿。
    本用例是唯一真正跑这段算术的地方。

    🔴 判别力全在**陈旧键**上：停用表里留着一个指向**已删除的能力包**的键
    （`gone/x` 不在 `avail` 里）。此时
    · 正确（差集）⇒ `usable == 2`：那两个包照常可用；
    · 错误（交集）⇒ `usable == 0` ⇒ 触发「把全部能力包都停用了」那一支
      **而实际一个都没停** —— 管理员被劝去做一件已经做完的事。
    没有这个陈旧键的话，差集与交集在这两个元素的集合上**恰好同值**（都是 1），
    用例会变成空用例。

    变异：`len(avail - ...)` 改成 `len(... & avail)` ⇒ 本用例红。
    """
    tid = _tenant("t_ext_summary")
    cs.save_config({"enabled": True, "internal_host_allowlist": [], "servers": [
        {"id": "srv", "url": "https://mcp.example.com/mcp", "enabled": True, "headers": {},
         "tools": {"q": {"enabled": True, "data_egress": "none"},
                   "r": {"enabled": True, "data_egress": "none"}},
         "skills": [{"id": "a", "tool": "q", "enabled": True},
                    {"id": "b", "tool": "r", "enabled": True}]},
    ]})

    # 没停用任何包 ⇒ 两个都可用。
    assert loader.skills_gate_summary(tid) == (2, 2)

    # 停用一个**真实存在**的包 ⇒ 只剩一个可用。
    get_tenant_store().update(tid, mcp_ext={"enabled": True, "disabled_skills": ["srv/a"]})
    tme.invalidate_mcp_ext(tid)
    assert loader.skills_gate_summary(tid) == (2, 1)

    # 🔴 停用表里**只有一个陈旧键** ⇒ 两个包都还可装（不是 0）。
    get_tenant_store().update(tid, mcp_ext={"enabled": True, "disabled_skills": ["gone/x"]})
    tme.invalidate_mcp_ext(tid)
    assert loader.skills_gate_summary(tid) == (2, 2), \
        "陈旧停用键被算成了「停用了别的包」（把差集写成交集了）"

    # 全部停用 ⇒ 0（这才是 `empty_toolset_reason` 第三支唯一能触发的方式）。
    get_tenant_store().update(
        tid, mcp_ext={"enabled": True, "disabled_skills": ["srv/a", "srv/b"]})
    tme.invalidate_mcp_ext(tid)
    assert loader.skills_gate_summary(tid) == (2, 0)


def test_read_failure_falls_back_to_off(monkeypatch):
    """🔴 读库失败 ⇒ **两个值一起**回落成 `_FAIL_CLOSED = (False, 空停用集)`。

    与 `tenant_features` 的回落方向相反，且必须相反：读不到 ≠ 已开通；
    多发数据给第三方比少发严重。

    🔴 **最后那条端到端断言才是本用例的重量所在**：翻转后「空停用集」单独看
    **等于全开**（最宽松），安全性完全依赖它与 `False` 来自**同一次失败**。
    只断言 `mcp_ext_enabled is False` 钉不住这件事 —— 把 `_FAIL_CLOSED` 改成
    `(True, frozenset())` 时前两条会红，但真出事的是第三条。
    """
    from octoever.mcp_ext import config_store as _cs
    _cs.save_config({"enabled": True, "internal_host_allowlist": [], "servers": [
        {"id": "legal", "url": "https://mcp.example.com/mcp", "enabled": True, "headers": {},
         "tools": {"q": {"enabled": True, "data_egress": "none"}}},
    ]})
    loader._CACHE["legal"] = loader._Entry(
        tools=[{"name": "q", "description": "查法条", "schema": {"type": "object"},
                "readonly": True}],
        expire_at=time.monotonic() + 300)

    monkeypatch.setattr(tme, "_cache", {})
    import octoever.utils.tenant_store as ts
    monkeypatch.setattr(ts, "get_tenant_store",
                        lambda: (_ for _ in ()).throw(RuntimeError("db down")))
    assert tme.mcp_ext_enabled("t_ext_boom") is False
    assert tme.mcp_ext_disabled_skills("t_ext_boom") == frozenset()
    assert loader.external_specs("t_ext_boom", _ctx("t_ext_boom")) == [], \
        "读库失败却挂上了外部工具 —— 两个回落值没有同源同败"


# ═══════════════════════════════════════════════════════════
# 4. 写侧 API（PUT /api/v1/admin/tenants/{id}）
# ═══════════════════════════════════════════════════════════

def test_put_enables_and_reads_back(sa_client):
    tid = _tenant("t_ext_api")
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabled": True}})
    assert r.status_code == 200, r.text
    assert r.json()["mcp_ext"] == _ext(enabled=True)
    assert tme.mcp_ext_enabled(tid) is True, "PUT 之后没清缓存，开关要等 TTL 才生效"

    r = sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabled": False}})
    assert r.json()["mcp_ext"] == _ext()
    assert tme.mcp_ext_enabled(tid) is False


def test_disabled_skills_round_trip(sa_client):
    """🔴 ⑥：空间侧**停用**的能力包要能**写进去、读回来**，并且立刻在装配闸门上生效。

    变异：`_mcp_ext_out` 去掉 `disabled_skills` 那半 ⇒ 本用例第一处断言红；
    `invalidate_mcp_ext` 从 `mcp_ext is not None` 那支里摘掉 ⇒ 最后一处红（要等满 TTL）。
    """
    tid = _tenant("t_ext_api_skills")
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}",
                      json={"mcp_ext": {"enabled": True,
                                        "disabled_skills": ["legal/q", "srv/two"]}})
    assert r.status_code == 200, r.text
    assert r.json()["mcp_ext"]["disabled_skills"] == ["legal/q", "srv/two"]
    assert tme.mcp_ext_disabled_skills(tid) == frozenset({"legal/q", "srv/two"})

    # 取消停用 = **从数组里删掉它**（没有"写 false"这条路了）。
    # 🔴 这一条同时钉住 `store.update` 的**整块替换**：嵌套合并的话这一项永远删不掉。
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}",
                      json={"mcp_ext": {"enabled": True, "disabled_skills": ["srv/two"]}})
    assert r.json()["mcp_ext"]["disabled_skills"] == ["srv/two"]
    assert tme.mcp_ext_disabled_skills(tid) == frozenset({"srv/two"}), \
        "恢复启用没生效（多半是 store.update 变成了嵌套合并）"

    # 空数组 ⇒ 全开（**没有三态**：空数组与缺键同义）。
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}",
                      json={"mcp_ext": {"enabled": True, "disabled_skills": []}})
    assert r.json()["mcp_ext"]["disabled_skills"] == []
    assert tme.mcp_ext_disabled_skills(tid) == frozenset()


def test_disabled_skills_are_deduped_and_sorted(sa_client):
    """重复项去重、顺序稳定 —— 回显不稳定的话前端 diff 与用例都变成随机。"""
    tid = _tenant("t_ext_api_dedupe")
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}",
                      json={"mcp_ext": {"enabled": True,
                                        "disabled_skills": ["srv/two", "legal/q", "srv/two"]}})
    assert r.status_code == 200, r.text
    assert r.json()["mcp_ext"]["disabled_skills"] == ["legal/q", "srv/two"]


@pytest.mark.parametrize("bad", [
    ["legal/q", 1],               # 元素不是字符串
    ["legal/q", {}],              # 旧「技能」功能在孤儿列里写过的形状
    ["legal/q", None],
    [""],                         # 空串：形状校验会挡（没有分隔符）
    "legal/q",                    # 🔴 **整个传一个字符串** —— 逐字符迭代的那个经典坑
    True,                         # bool 不是 list
    {"legal/q": True},            # 旧的白名单形状：值不再是布尔，而是"整个形状换了"
])
def test_put_rejects_non_list_or_non_string_elements(sa_client, bad):
    """🔴 `disabled_skills` 必须是**字符串数组**，否则 400。

    与 `test_mcp_ext_on_only_accepts_explicit_true` 是同一条不变式的**写侧**。

    🔴 **`"legal/q"`（光秃秃一个字符串）是这里最要紧的一行**：字符串是序列，
    宽容处理的话 `for x in "legal/q"` 会**逐字符迭代** ⇒ 入库 `{"l","e","g","a","/","q"}`
    —— 读侧全是匹配不上的垃圾键 ⇒ **等于没停用**，表现为"我明明停用了它却还在"，
    而库里躺着一条畸形值。`isinstance(raw, list)` 单独写是**挡不住**它的。
    """
    tid = _tenant("t_ext_api_bad")
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}",
                      json={"mcp_ext": {"enabled": True, "disabled_skills": bad}})
    assert r.status_code == 400, r.text
    assert tme.mcp_ext_disabled_skills(tid) == frozenset(), "非法 payload 不得改动库里的值"


@pytest.mark.parametrize("bad", [
    ["legal"],                    # 少了 `/`（真值源是 skill_key，不是这里的猜测）
    ["/q"],
    ["legal/"],
    ["legal/a/b"],
    ["legal/a b"],
    ["l" * 200 + "/q"],
])
def test_put_rejects_malformed_skill_keys(sa_client, bad):
    """键形状 = `<服务id>/<能力包id>`。**宽松**校验（长度/分隔/空白），不做字符集白名单 ——
    字符集真值在 `mcp_ext/config_store`，在这里再写一份就是**第二份实现**，
    漂移的症状是"平台配得出来、空间却停用不掉"，而且不报错。

    🔴 payload 是**数组**（不是 `{"legal": True}` 那种旧形状）：写成旧形状的话，
    外层「必须是数组」那一关会先命中，**下面这一整组键形状分支一次都走不到**
    —— 用例照绿，测的东西却一个都没测。
    """
    tid = _tenant("t_ext_api_key_shape")
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}",
                      json={"mcp_ext": {"enabled": True, "disabled_skills": bad}})
    assert r.status_code == 400, r.text


def test_list_always_carries_the_flag(sa_client):
    """🔴 列表**必须**下发这个键 —— 缺了前端只能把勾选框画成"未知"，
    而"未知"在页面上长得和"已开通"一样（空间编辑弹窗就是靠它回显的）。

    （没有详情 GET 路由：本模块只有 `GET ""` / `POST ""` / `PUT|DELETE /{id}`。）
    """
    tid = _tenant("t_ext_list")
    rows = sa_client.get("/api/v1/admin/tenants").json()
    row = next(r for r in rows if r["id"] == tid)
    assert row["mcp_ext"] == _ext()


def test_put_without_the_key_leaves_it_untouched(sa_client):
    """🔴 只改名字 ⇒ 开关**和停用表**原样不动（PUT 是**按键合并**，不是整体替换）。

    🔴 后半段是本用例的真正重量所在：`mcp_ext` 里**没有** `disabled_skills` 键时，
    路由**绝不能**给它补一个默认 `[]` —— `store.update` 的合并是**顶层按键**的，
    补了就等于整块替换 ⇒ 管理员改一次空间名字，这个空间的停用表**整个消失**。
    ⚠️ 翻转后这一条的**方向**与旧版一致（都是"别抹掉用户的选择"），但后果变了：
    旧版抹掉的是"勾选"（fail-closed，少挂工具）；新版抹掉的是"停用"
    （**fail-open，多挂工具**）—— 一个被停用的包会悄悄回来。
    """
    tid = _tenant("t_ext_keep")
    sa_client.put(f"/api/v1/admin/tenants/{tid}",
                  json={"mcp_ext": {"enabled": True, "disabled_skills": ["legal/q"]}})
    # 完整回传（UI 的正常行为）：改名字 + 原样的停用表。
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}",
                      json={"name": "改个名字",
                            "mcp_ext": {"enabled": True, "disabled_skills": ["legal/q"]}})
    assert r.status_code == 200, r.text
    assert r.json()["mcp_ext"] == _ext(enabled=True, disabled_skills=["legal/q"])
    assert r.json()["name"] == "改个名字"

    # 只改名字、**一个字都不提 mcp_ext** ⇒ 两者都不许动。
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"name": "再改一次"})
    assert r.json()["mcp_ext"] == _ext(enabled=True, disabled_skills=["legal/q"]), \
        "改名字把外部工具开关/停用表带走了"


def test_two_switches_do_not_cross_write(sa_client):
    """🔴 两个开关**互不干扰**：改能力不能动外部工具，反之亦然。

    （这正是"绝不能合并成一个 dict"的可执行版本 —— 合并后任何一次写都会带上另一边。）
    """
    tid = _tenant("t_ext_cross")
    sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabled": True}})
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"features": {"crawl": False}})
    assert r.json()["mcp_ext"] == _ext(enabled=True), \
        "改能力把外部工具开关带走了"
    assert r.json()["features"]["crawl"] is False

    r = sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabled": False}})
    assert tf.is_enabled(tid, "crawl") is False, "改外部工具把能力开关带走了"


def test_put_rejects_unknown_key(sa_client):
    """未知键 400 —— 本开关**比能力开关更要紧**：

    静默忽略一个拼错的键 ⇒ 管理员以为开通了（或以为关掉了），而实际相反。
    """
    tid = _tenant("t_ext_bad")
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabld": True}})
    assert r.status_code == 400, r.text
    assert "未知的外部工具键" in r.json()["detail"]
    assert tme.mcp_ext_enabled(tid) is False, "非法 payload 不得改动库里的值"


@pytest.mark.parametrize("legacy", [
    {"skills": {"legal/q": True}},                                  # 本批之前门户页发的完整形状
    {"skills": {}},                                                 # 老页面**一个 chip 都没点**时发的
    {"enabled": True, "skills": {"legal/q": False}},
])
def test_put_rejects_the_legacy_whitelist_key(sa_client, legacy):
    """🔴 **遗留的 `skills` 白名单键 ⇒ 400**（未知键那一条的同一个闸门，单独钉一次）。

    本批把空间侧的载体从白名单 `skills: {<键>: true}` 换成了停用表
    `disabled_skills: ["<键>"]`。老门户页（已经部署在别人浏览器里的那一份）发的还是旧形状
    —— 而新读侧**不认** `skills`。

    ⇒ 收下它 = 用户看到"保存成功"，实际停用表被静默清空/无效化 ⇒ **静默全开**。
    400 是**结构性**的（`skills` 不在白名单里），不需要特判 `true`。
    ⚠️ 第二行尤其重要：`{"skills": {}}` 是**老页面没点任何 chip**时发的，
    特判 `{"键": true}` 的方案**挡不住它** —— 而白名单方案天然挡住。

    变异：把 `"skills"` 加回未知键白名单（或把 `disabled_skills` 从白名单里去掉）⇒ 红。
    """
    tid = _tenant("t_ext_legacy")
    sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabled": True}})
    r = sa_client.put(f"/api/v1/admin/tenants/{tid}",
                      json={"mcp_ext": {"enabled": True, **legacy}})
    assert r.status_code == 400, r.text
    assert "未知的外部工具键" in r.json()["detail"]
    assert tme.mcp_ext_disabled_skills(tid) == frozenset(), "非法 payload 不得改动库里的值"


def test_non_super_admin_is_rejected(admin_client):
    """admin（非超管）改不了 —— 这是"数据能不能出平台"的开关，只有超管能碰。"""
    tid = _tenant("t_ext_perm")
    r = admin_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabled": True}})
    assert r.status_code == 403
    assert tme.mcp_ext_enabled(tid) is False


def test_switch_change_is_audited(sa_client):
    """🔴 这一笔审计比能力开关那笔重要：它是「数据可以出平台」这件事的**唯一记录**。

    所以详情里必须写清**开还是关**，而不是只记一个 dict（回看时 dict 还得人脑解释）。
    """
    from octoever.utils.audit_log import category_for_action, list_audit_logs

    tid = _tenant("t_ext_audit")
    sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabled": True}})
    sa_client.put(f"/api/v1/admin/tenants/{tid}", json={"mcp_ext": {"enabled": False}})

    assert category_for_action("修改租户外部工具开关") == "系统配置"
    entries = list_audit_logs(limit=200, action="修改租户外部工具开关")
    assert entries, "改外部工具开关没有落审计日志"
    mine = [e for e in entries if tid in e.get("detail", "")]
    assert any("已开通" in e["detail"] for e in mine), mine
    assert any("已关闭" in e["detail"] for e in mine), mine
