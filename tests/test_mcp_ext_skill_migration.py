"""⑥ 的形状兼容：**老配置（⑤ 的 `tools` 形状）零改动照跑**，且工具名逐字不变。

老配置长这样，没有 `skills` 这个键：

```json
{"servers": [{"id": "srv", "url": "...", "enabled": true,
              "tools": {"q": {"enabled": true, "data_egress": "none", "url_fields": ["url"]}}}]}
```

⑥ 起它被**读时归一**成能力包（`config_store.skills_of` 的合成分支）——
**不做数据迁移**（不批量改库），而是"读的时候合成，写的时候才落新形状"。

## 🔴 本文件守的两条不变式

① **合成包的 `id` 等于远端工具名**（🔴 批 15 起承重面变了，见那条用例的 docstring）：
   ⑤/⑥ 年代它保证"最终名字仍是 `mcp__<sid>__<远端名>`"（缓存键 / 审计文本 / 成本
   `label` / 超时判据四处共用那个串）；批 15 起名字统一变三段，**逐字相同这条不再成立**，
   留下的是它更底层的用法 —— D9 兼容映射**只**在"第 2 段 == 第 3 段"时可解。
② **合成必须在"点用即调"的纯函数里**，不能只在 `_norm_server` 里落键。
   `tests/test_mcp_ext_adapter.py` / `test_mcp_ext_degrade.py` 直接把**原始 dict**
   喂进 `external_specs`（不走 `_norm_server`）—— 实测过：只在归一里合成的实现，
   对这些调用方**不可见**，症状是"老配置一个工具都不挂，而全部用例照旧绿"。

## 🔴 合成**不**产出 `{"hosts": []}`

设计稿 §3.2 初稿要求把 `url_fields` 合成为 `{"字段": {"hosts": []}}` 并额外规定
"这里的空 = 不限制"。而 D6 规定 `hosts: []` 在写入侧 **400**（它有两种都说得通的解释，
猜错的方向是**静默放开**）。两者撞车 ⇒ 合成产出**空的 `{}`**（= 键不存在 = 不限制），
`[]` 恒为 400。**URL 声明留在工具级 `url_fields`**（M1：它是内网闸门的地板，
一个远端工具声明一次；搬进能力包后新建第二个包时一漏填，这道 SSRF 闸门就静默消失）。
"""

from __future__ import annotations

import json

import pytest

from octoever.mcp_ext import config_store as cs

_OK = {"enabled": True, "data_egress": "none"}


@pytest.fixture
def store(monkeypatch):
    """把配置落到内存里（不碰真库），并返回读写两个口。"""
    box: dict[str, str] = {}
    monkeypatch.setattr(cs, "get_override", lambda key: box.get(key))
    monkeypatch.setattr(cs, "set_override", lambda key, val: box.__setitem__(key, val))
    # ⚠️ 打桩 `octoever.mcp_ext.loader`（不是 `cs.loader`）：`save_config` 里那句
    # `from . import loader` 是**函数内**的，既拿不到也覆盖不了模块属性。
    from octoever.mcp_ext import loader as _loader
    monkeypatch.setattr(_loader, "invalidate", lambda: None)

    def _put(cfg):
        cs.save_config(cfg)

    def _raw():
        return json.loads(box[cs.KEY] or "{}")

    return _put, _raw


def _old(tools=None, *, sid="srv"):
    return {"enabled": True, "internal_host_allowlist": [],
            "servers": [{"id": sid, "url": "https://mcp.example.com/mcp",
                         "enabled": True, "headers": {},
                         "tools": tools if tools is not None else {"q": _OK}}]}


def _server(cfg=None, sid="srv"):
    return next(s for s in cs.load_config(decrypt=False)["servers"] if s["id"] == sid)


# ═══════════════════════════════════════════════════════════
# 1. 合成：老形状 ⇒ 一个工具一个包，**名字逐字不变**
# ═══════════════════════════════════════════════════════════

def test_old_shape_synthesizes_packs(store):
    """老形状读出来就**有**能力包了（不用管理员动任何东西）。"""
    store[0](_old())
    sks = _server()["skills"]
    assert [sk["id"] for sk in sks] == ["q"]
    assert sks[0]["tools"] == ["q"]      # 🔴 批 15：合成的包**天然是 1:1**，恒单项
    assert sks[0]["enabled"] is True


def test_synthesized_pack_id_is_the_remote_tool_name(store):
    """🔴 合成包的 id = 远端工具名 —— 这条承重墙**改承重面了**，理由要读全。

    ⑤ 年代它守的是「最终工具名与 ⑤ 逐字相同」（名字是缓存键 / 审计文本 / 成本 `label` /
    超时判据四处共用的串）。🔴 **批 15 主动放弃了那条** —— 所有外部工具名一次性
    从 `mcp__<sid>__<包>` 变成 `mcp__<sid>__<包>__<工具>`（D1），
    没有一个合成包还能与 ⑤ 逐字相同。

    但"合成包的 id = 远端工具名"这**一条性质**必须留下，因为 D9 的兼容映射
    （`rename_prior_tools`）**只**在"旧名 + `__` 恰好匹配到一个本次装配名"时可解：
    旧名 `mcp__srv__fetch_page` ⇒ 新名 `mcp__srv__fetch_page__fetch_page`
    之所以能对上，正是因为**第 2 段（包 id）逐字等于第 3 段（远端工具名）**。

    ⛔ 把 `id` 换成别的（加前缀 / 用 `name` 字段 / 用序号）⇒ 合成包前缀对不上别的名字
    ⇒ 映射落空 ⇒ 系统对**跨越这次升级的在途暂停任务**断言"这些工具已不可用"，
    而它们一个都没少（只是换了名），并且主动让模型放弃一个其实能调的工具。
    变异：合成的 `id` 换成别的 ⇒ 本断言红（映射结果等于原样返回）。
    """
    from octoever.mcp_ext import rename_prior_tools, tool_name

    store[0](_old({"fetch_page": _OK}))
    sk = _server()["skills"][0]
    assert sk["id"] == "fetch_page"
    live = [tool_name("srv", sk["id"], sk["tools"][0])]
    assert live == ["mcp__srv__fetch_page__fetch_page"]      # 钉住新名字的形状
    assert rename_prior_tools(["mcp__srv__fetch_page"], live) == live


def test_only_enabled_tools_are_synthesized(store):
    """只合成 `enabled is True` 的项。

    ⚠️ ⑤ 里没勾启用的工具**本来就不装配**；这里若也给它合成一个 `enabled: True` 的包，
    界面上会凭空多出一个"启用的"能力包 —— 管理员看不到它为什么在那儿
    （工具行写着未启用，能力包行写着启用）。
    """
    store[0](_old({"q": _OK, "r": {"enabled": False, "data_egress": "none"},
                   # 🔴 `s` **缺 `data_egress`** 而照样进名单 —— 2026-10-01 起口径
                   # 不再是准入条件（合成只看 `enabled`），这半句是那条口径的正身。
                   "s": {"enabled": True}}))
    assert [sk["id"] for sk in _server()["skills"]] == ["q", "s"]


def test_synthesized_rules_are_empty_not_hosts_empty(store):
    """🔴 合成的 `rules` 是**空对象**，**不是** `{"url": {"hosts": []}}`。

    变异：把合成改成产出 `{"字段": {"hosts": []}}` ⇒ 本断言红。
    这条不是格式洁癖：同一个 `[]` 若在一处是 400（D6）、在另一处是"不限制"，
    正是 D6 要消灭的那种歧义 —— 管理员看到空列表，猜"什么都不许"还是"不限制"？
    （猜错的方向是**静默放开域名**。）
    """
    store[0](_old({"q": {**_OK, "url_fields": ["url", "target"]}}))
    assert _server()["skills"][0]["rules"] == {}

    # 而写入侧 `[]` 恒为 400 —— 两处口径因此不冲突。
    cfg = _old({"q": _OK})
    cfg["servers"][0]["skills"] = [
        {"id": "a", "tool": "q", "rules": {"url": {"hosts": []}}}]
    with pytest.raises(cs.ConfigError) as e:
        cs.save_config(cfg)
    assert "hosts" in str(e.value)


def test_url_fields_stay_on_the_tool(store):
    """🔴 M1：`url_fields` **留在工具行**（内网闸门的地板），合成**不搬**它。

    搬进能力包 ⇒ 给同一个远端工具新建**第二个**包时只要没填那组表单，
    这道 SSRF 闸门就**静默消失**（而 1:N 正是本层的核心动机 ⇒ 新增路径天然容易漏）。
    变异：合成时把 `url_fields` 搬进 `rules` 并清空工具级的 ⇒ 红（地板没了）。
    """
    store[0](_old({"q": {**_OK, "url_fields": ["url"]}}))
    assert _server()["tools"]["q"]["url_fields"] == ["url"]
    assert _server()["skills"][0]["rules"] == {}


# ═══════════════════════════════════════════════════════════
# 2. 显式 `skills` **以它为准**（哪怕空数组）
# ═══════════════════════════════════════════════════════════

def test_explicit_empty_skills_disables_synthesis(store):
    """🔴 键**存在**（哪怕 `[]`）⇒ 以它为准 ⇒ 合成停用。

    判据是**键存在**而不是"非空"：管理员把能力包**删光**之后，老配置
    **不许**又自己长回来（那等于"删除"按钮失效，且多出来的工具带的是**没有收窄**的合成包）。
    变异：`skills_of` 里把 `isinstance(raw, list)` 改成 `if raw:` ⇒ 红。
    """
    cfg = _old()
    cfg["servers"][0]["skills"] = []
    store[0](cfg)
    assert _server()["skills"] == []


def test_explicit_skills_win_over_tools(store):
    """服务里既有 `skills` 又有 `tools` ⇒ `tools` **只当准入声明**，不再产出包。"""
    cfg = _old({"q": _OK, "r": _OK})
    cfg["servers"][0]["skills"] = [{"id": "only", "tool": "q", "enabled": True}]
    store[0](cfg)
    assert [sk["id"] for sk in _server()["skills"]] == ["only"]


# ═══════════════════════════════════════════════════════════
# 3. 写：**不主动迁移**，但 GET→PUT 回环会把老配置迁成新形状
# ═══════════════════════════════════════════════════════════

def test_old_shape_write_does_not_migrate(store):
    """老形状 PUT 上来（载荷里没 `skills` 键，库里也没有）⇒ 库里**仍然没有**那个键。

    ⚠️ 这里最容易写出的错是"顺手补个默认空数组"：那样老配置第一次被 PUT 之后
    `skills` 键存在且为空 ⇒ `skills_of` 走"以它为准"⇒ **合成永久停用**
    ⇒ 全部外部工具下线，而探针照旧绿、发现缓存照旧有工具，只有问答时"什么都没有"。
    变异：`save_config` 里改成无条件写 `s.get("skills") or []` ⇒ 红。
    """
    store[0](_old())
    assert "skills" not in store[1]()["servers"][0]
    # 而读出来**照旧**有合成的包（键不存在 ≠ 没有能力包）
    assert [sk["id"] for sk in _server()["skills"]] == ["q"]


def test_get_put_round_trip_migrates(store):
    """`GET`（`config_for_api`）回的是**归一后**的形状 ⇒ 原样 PUT 回去即完成迁移。

    这就是 §3.2「读时归一、写时只写新形状」的机制：没有一次性数据迁移脚本，
    管理员**下一次保存**就把它带上去了。⚠️ 也因此 `config_for_api` **必须**回显
    `skills` —— 不回的话 SPA 拿不到，下一次保存发回 `skills: []`
    ⇒ 撞上"空键 = 合成永久停用 = 外部工具全下线"。
    """
    store[0](_old())
    api = cs.config_for_api()
    assert [sk["id"] for sk in api["servers"][0]["skills"]] == ["q"]

    cs.save_config({"enabled": api["enabled"],
                    "internal_host_allowlist": api["internal_host_allowlist"],
                    "servers": api["servers"]})
    assert "skills" in store[1]()["servers"][0], "GET→PUT 回环没有把老配置迁过来"
    # 迁移**不改变装配结果**（名字、包数、规则都一样）
    assert [sk["id"] for sk in _server()["skills"]] == ["q"]


def test_round_trip_is_idempotent(store):
    """来回两次与来回一次**逐字节相同**（第二次不该再多出/少掉任何东西）。"""
    store[0](_old({"q": _OK, "r": _OK}))
    first = cs.config_for_api()
    cs.save_config({"enabled": first["enabled"],
                    "internal_host_allowlist": first["internal_host_allowlist"],
                    "servers": first["servers"]})
    once = store[1]()          # ⚠️ 忘了这层括号 ⇒ 比的是函数对象自己，恒真（假绿）
    second = cs.config_for_api()
    cs.save_config({"enabled": second["enabled"],
                    "internal_host_allowlist": second["internal_host_allowlist"],
                    "servers": second["servers"]})
    assert store[1]() == once


def test_payload_without_skills_keeps_the_stored_ones(store):
    """🔴 库里已经是**新形状**，而载荷**没带** `skills` ⇒ 库里那份**原样保留**。

    变异：把 `else:` 那一支（带过库里已有的 `skills`）删掉 ⇒ 本用例红。
    这条堵的是一条 **fail-open** 路径：键被丢掉 ⇒ 读侧退回**合成** ⇒
    管理员当初删掉的"一个远端工具一个包、**没有任何域名收窄**"的合成包会自己长回来，
    而它在界面上**看不见**（等于凭空多了一个不受收窄约束的工具）。
    保留键的方向恰好相反：少一个包 = 少一个工具（可见、fail-closed）。
    """
    cfg = _old({"q": _OK, "r": _OK})
    cfg["servers"][0]["skills"] = [{"id": "narrow", "tool": "q", "enabled": True}]
    store[0](cfg)
    assert [sk["id"] for sk in _server()["skills"]] == ["narrow"]

    # 载荷只改地址、不提 skills（老客户端 / 手工构造的 payload）
    cs.save_config({"enabled": True, "internal_host_allowlist": [],
                    "servers": [{"id": "srv", "url": "https://mcp.example.com/mcp2",
                                 "enabled": True, "headers": {},
                                 "tools": {"q": _OK, "r": _OK}}]})
    assert [sk["id"] for sk in _server()["skills"]] == ["narrow"], \
        "载荷没带 skills，库里那份被丢了 —— 合成包会自己长回来（fail-open）"
    assert _server()["url"].endswith("/mcp2")
