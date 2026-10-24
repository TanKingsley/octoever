"""提示词灰度（P1-2）：平台级可编辑候选正文，按空间白名单在**读时**覆盖内置模板。

判据集中在五条纪律上（见 `utils/prompt_gray.py` 与 `prompt/store.py::_gray_overlay`）：

1. **正文是配置、不是代码**：存 `platform_settings['prompt_gray']`（可在界面编辑），
   ⛔ 不写模板表、不进 P1-1 历史 —— 关闭/移出名单即回退，不需要回滚版本；
2. **读时覆盖、返回副本** ⛔ 不原地改 `_templates`（store 实例有 LRU 缓存，
   原地改会让灰度粘在实例上，下一次保存还会把候选写进库）；
3. **配置坏 = 不灰度**（额外风险开关往保守方向倒，与能力开关"缺键=开"方向相反）——
   包括"老形状只有 template_id/tenant_ids、没有正文"，否则会把空间切成空提示词；
4. **未知占位符必须挡在保存之前**：渲染层 `str.format` 遇未知变量抛 KeyError 后被
   静默回落默认提示词 ⇒ 灰度显示已开启、实际一个字没生效，两端零报错；
5. 写配置**先校验空间存在、再落库**（拼错一个 id 若先存后报错 ⇒ 配置生效了一半）。
"""

from __future__ import annotations

import pytest

from octoever.prompt.store import BUILTIN_PRESETS, PromptTemplateStore
from octoever.utils import prompt_gray

STABLE = BUILTIN_PRESETS["builtin_default"]
CAND_SYS = "CAND-SYS {schema_prompt}\n{question}"
CAND_USR = "CAND-USR {question}"


@pytest.fixture(autouse=True)
def clean_gray():
    """每个用例从"关闭"出发（配置落在共享 meta 库，⛔ 别依赖上一条用例的残留）。"""
    prompt_gray.save("", [])
    yield
    prompt_gray.save("", [])


@pytest.fixture
def store():
    return PromptTemplateStore(tenant_id="t1")


def _save(ids=("t1",), sys_text=CAND_SYS, usr_text=CAND_USR, tid="builtin_default"):
    return prompt_gray.save(tid, list(ids), sys_text, usr_text)


# ── 配置面 ──────────────────────────────────────────────────

# ⚠️ 这条**必须排在文件里所有 `enabled_for` 调用之前**：G8「配置被缓存」是模块级缓存，
# 若先被别的用例读一次，缓存里就存着那条用例的配置，红的是别人（变异装置会判定"红的不是这条"）。
def test_移出名单立即回退_不缓存配置(store):
    """灰度的全部意义是"随时能撤"。读一次库换来"撤了当场生效"，⛔ 别加缓存。"""
    _save(ids=("t1",))
    assert prompt_gray.enabled_for("builtin_default", "t1") is True   # 先把"读过一次"坐实
    assert store.get("builtin_default").system_prompt == CAND_SYS

    _save(ids=("t2",))   # 把 t1 移出名单

    assert prompt_gray.enabled_for("builtin_default", "t1") is False
    assert store.get("builtin_default").system_prompt == STABLE["system_prompt"]


def test_缺配置时完全不灰度(store):
    assert prompt_gray.load() == {
        "template_id": "", "tenant_ids": [], "system_prompt": "", "user_prompt": "",
    }
    assert prompt_gray.enabled_for("builtin_default", "t1") is False
    assert store.get("builtin_default").system_prompt == STABLE["system_prompt"]


def test_保存归一空白与去重():
    cfg = prompt_gray.save("  builtin_default  ", [" t1 ", "t1", "", "t2"], CAND_SYS, CAND_USR)

    assert cfg == {"template_id": "builtin_default", "tenant_ids": ["t1", "t2"],
                   "system_prompt": CAND_SYS, "user_prompt": CAND_USR}
    assert prompt_gray.load() == cfg


def test_只能灰度内置模板():
    """空间自建模板本来就只属于那个空间、选中即生效，⛔ 不需要也不允许走灰度。"""
    with pytest.raises(ValueError, match="不是内置模板"):
        prompt_gray.save("builtin_future", ["t1"], CAND_SYS, CAND_USR)

    assert prompt_gray.load()["template_id"] == ""


def test_开启灰度但名单为空被拒():
    with pytest.raises(ValueError, match="不能为空"):
        prompt_gray.save("builtin_default", [], CAND_SYS, CAND_USR)


def test_名单超过上限被拒(monkeypatch):
    monkeypatch.setattr(prompt_gray, "MAX_TENANTS", 2)

    with pytest.raises(ValueError, match="最多 2 个"):
        prompt_gray.save("builtin_default", ["t1", "t2", "t3"], CAND_SYS, CAND_USR)


@pytest.mark.parametrize("sys_text,usr_text", [
    ("", CAND_USR),
    ("   \n ", CAND_USR),
    (CAND_SYS, ""),
])
def test_正文为空被拒(sys_text, usr_text):
    """空正文 = 把试点空间切成"没有系统提示"，比不开灰度还危险。"""
    with pytest.raises(ValueError, match="不能为空"):
        prompt_gray.save("builtin_default", ["t1"], sys_text, usr_text)

    assert prompt_gray.load()["template_id"] == ""


def test_未知占位符被拒():
    """🔴 写错一个变量名 ⇒ 渲染时 KeyError ⇒ 静默回落默认提示词（界面看不出问题）。"""
    with pytest.raises(ValueError, match="未知占位符"):
        prompt_gray.save("builtin_default", ["t1"], "查 {schem_prompt}", CAND_USR)

    assert prompt_gray.load()["template_id"] == ""


def test_last_sql_是合法占位符():
    """`last_sql` 是渲染层真实提供的变量（`_generate_once` 的 template_vars），
    ⛔ 别因为 `TEMPLATE_VARIABLES` 登记漏了就把它当未知占位符拒掉。"""
    cfg = _save(sys_text="上一条：{last_sql}\n{schema_prompt}")

    assert cfg["template_id"] == "builtin_default"


def test_字面量花括号不算占位符():
    """`{{` / `}}` 是 str.format 的字面量花括号，剥掉后不应误报。"""
    cfg = _save(sys_text="示例：{{not_a_var}} 与 {question}")

    assert cfg["template_id"] == "builtin_default"


def test_正文超长被拒(monkeypatch):
    monkeypatch.setattr(prompt_gray, "MAX_TEXT", 10)

    with pytest.raises(ValueError, match="不能超过"):
        _save(sys_text="x" * 11)


def test_置空模板等于关闭并清空正文():
    _save()
    assert prompt_gray.load()["tenant_ids"] == ["t1"]

    cfg = prompt_gray.save("", ["t1"], CAND_SYS, CAND_USR)   # 关闭时正文/名单必须一起清掉

    assert cfg == {"template_id": "", "tenant_ids": [], "system_prompt": "", "user_prompt": ""}
    assert prompt_gray.load() == cfg


def test_坏配置按不灰度处理():
    from octoever.utils.settings_store import set_override

    set_override(prompt_gray.KEY, "{坏 JSON")
    assert prompt_gray.load() == prompt_gray._empty()

    # 形状不对（名单不是数组）同样回退稳定版，⛔ 别抛
    set_override(prompt_gray.KEY, '{"template_id": "builtin_default", "tenant_ids": "t1"}')
    assert prompt_gray.enabled_for("builtin_default", "t1") is False

    # 🔴 老形状（只有 template_id + tenant_ids、没有正文）必须读成"关闭"：
    #    否则一个没有正文的配置会把试点空间切成空提示词。
    set_override(prompt_gray.KEY,
                 '{"template_id": "builtin_default", "tenant_ids": ["t1"]}')
    assert prompt_gray.enabled_for("builtin_default", "t1") is False


def test_只对白名单内的空间和指定模板生效():
    _save(ids=("t1", "t2"))

    assert prompt_gray.enabled_for("builtin_default", "t1") is True
    assert prompt_gray.enabled_for("builtin_default", "t2") is True
    assert prompt_gray.enabled_for("builtin_default", "t3") is False
    assert prompt_gray.enabled_for("builtin_zh", "t1") is False   # 只有选中的那个模板走候选


# ── 读路径覆盖 ──────────────────────────────────────────────

def test_灰度覆盖三个读入口(store):
    _save()

    one = store.get("builtin_default")
    listed = {t.id: t for t in store.list_all()}["builtin_default"]
    default = store.get_default()

    for t in (one, listed, default):
        assert t.system_prompt == CAND_SYS
        assert t.user_prompt == CAND_USR

    # 🔴 灰度只换正文：名字/描述仍取稳定版（界面靠 name 辨认模板，⛔ 别跟着变）
    assert one.name == STABLE["name"]
    assert one.description == STABLE["description"]


def test_名单外保持稳定文本(store):
    _save(ids=("t2",))   # t1 不在名单

    assert store.get("builtin_default").system_prompt == STABLE["system_prompt"]
    assert store.get_default().system_prompt == STABLE["system_prompt"]


def test_灰度不改内存镜像(store):
    """🔴 覆盖必须是副本：原地改 `_templates` ⇒ 撤灰度后仍看到候选，
    而且下一次保存会把候选文本写进库（灰度变成"静默升级"）。"""
    _save()
    store.get("builtin_default")
    store.list_all()

    mirror = {t.id: t for t in store._templates}["builtin_default"]
    assert mirror.system_prompt == STABLE["system_prompt"]

    prompt_gray.save("", [])
    assert store.get("builtin_default").system_prompt == STABLE["system_prompt"]


def test_空_user_prompt_回落稳定版(store):
    """配置层允许 `user_prompt` 为空（老配置/手写库）⇒ 覆盖时逐段回落，⛔ 别把空串用上去。"""
    import json

    from octoever.utils.settings_store import set_override

    set_override(prompt_gray.KEY, json.dumps({
        "template_id": "builtin_default", "tenant_ids": ["t1"],
        "system_prompt": CAND_SYS, "user_prompt": "",
    }))

    t = store.get("builtin_default")
    assert t.system_prompt == CAND_SYS
    assert t.user_prompt == STABLE["user_prompt"]


def test_自建模板永不受灰度影响(store):
    _save()
    tid = store.create(name="我的", system_prompt="MINE").id

    assert store.get(tid).system_prompt == "MINE"


def test_空间自选默认模板后候选不再覆盖(store):
    """自选默认 = 主动退出灰度（模板 id 与候选 id 不同，覆盖自然不命中）。"""
    tid = store.create(name="我的", system_prompt="MINE").id
    assert store.set_default(tid) is True
    _save()

    assert store.get_default().id == tid
    assert store.get_default().system_prompt == "MINE"


# ── 路由 ────────────────────────────────────────────────────

@pytest.fixture
def api(monkeypatch):
    """最小 app：只挂灰度路由；身份用 scope 注入，走真实的 `_require_super_admin`。"""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import octoever.utils.audit_log as audit_log
    from octoever.admin import prompt_gray_routes as R

    state = {"role": "super_admin"}
    audits: list[tuple] = []
    monkeypatch.setattr(audit_log, "audit", lambda *a, **k: audits.append(a))

    app = FastAPI()

    @app.middleware("http")
    async def _inject_identity(request, call_next):
        request.scope["username"] = "admin"
        request.scope["tenant_id"] = "default"
        request.scope["role"] = state["role"]
        return await call_next(request)

    app.include_router(R.router, prefix="/api/v1/admin")
    return TestClient(app), state, audits


@pytest.fixture
def tenants():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant

    session = get_meta_session()
    try:
        for tid in ("t1", "t2"):
            session.add(Tenant(tenant_id=tid, name=tid.upper()))
        session.commit()
    finally:
        session.close()


def _put(client, **over):
    body = {"template_id": "builtin_default", "tenant_ids": ["t1"],
            "system_prompt": CAND_SYS, "user_prompt": CAND_USR}
    body.update(over)
    return client.put("/api/v1/admin/prompt-gray", json=body)


def test_路由_非超管不能读写灰度(api):
    client, state, _ = api
    state["role"] = "admin"

    assert client.get("/api/v1/admin/prompt-gray").status_code == 403
    assert _put(client).status_code == 403


def test_路由_读取返回配置正文与模板清单(api, tenants):
    client, _, _ = api
    _save()

    data = client.get("/api/v1/admin/prompt-gray").json()

    assert data["template_id"] == "builtin_default"
    assert data["tenant_ids"] == ["t1"]
    assert data["system_prompt"] == CAND_SYS
    assert data["user_prompt"] == CAND_USR
    assert data["max_tenants"] == prompt_gray.MAX_TENANTS
    assert data["max_text"] == prompt_gray.MAX_TEXT
    # 占位符清单由服务端下发（⛔ 前端别写死：写死会和服务端校验漂移）
    assert "last_sql" in data["variables"]
    assert "question" in data["variables"]
    # 模板清单必须带**稳定版正文**（界面「载入稳定版」靠它），否则用户只能从空白写起
    tpl = {t["id"]: t for t in data["templates"]}["builtin_default"]
    assert tpl["system_prompt"] == STABLE["system_prompt"]
    assert tpl["user_prompt"] == STABLE["user_prompt"]


def test_路由_读取滤掉已注销的空间(api, tenants):
    """🔴 注销的空间留在名单里 ⇒ 界面上没有它的复选框，取消不掉、一保存就被 400 拒。"""
    client, _, _ = api
    prompt_gray.save("builtin_default", ["t1", "gone"], CAND_SYS, CAND_USR)

    data = client.get("/api/v1/admin/prompt-gray").json()

    assert data["tenant_ids"] == ["t1"]


def test_路由_保存成功并留痕(api, tenants):
    client, _, audits = api

    resp = _put(client)

    assert resp.status_code == 200, resp.text
    assert prompt_gray.load() == {"template_id": "builtin_default", "tenant_ids": ["t1"],
                                  "system_prompt": CAND_SYS, "user_prompt": CAND_USR}
    assert any("提示词灰度开启" in a[2] for a in audits)

    resp = _put(client, template_id="", tenant_ids=[], system_prompt="", user_prompt="")

    assert resp.status_code == 200, resp.text
    assert prompt_gray.load()["template_id"] == ""
    assert any("提示词灰度关闭" in a[2] for a in audits)


def test_路由_拼错的空间_id不落库(api, tenants):
    """🔴 校验在落库**之前**：先存后报错的形状 = 调用方看到 400，配置却已生效一半。"""
    client, _, _ = api

    resp = _put(client, tenant_ids=["t1", "tpo"])

    assert resp.status_code == 400
    assert "tpo" in resp.json()["detail"]
    assert prompt_gray.load()["template_id"] == ""


def test_路由_未知占位符返回_400_且不落库(api, tenants):
    client, _, _ = api

    resp = _put(client, system_prompt="查 {schem_prompt}")

    assert resp.status_code == 400
    assert "schem_prompt" in resp.json()["detail"]
    assert prompt_gray.load()["template_id"] == ""


def test_路由_非内置模板返回_400(api, tenants):
    client, _, _ = api

    resp = _put(client, template_id="builtin_future")

    assert resp.status_code == 400
    assert prompt_gray.load()["template_id"] == ""


def test_路由_空名单返回_400(api, tenants):
    client, _, _ = api

    resp = _put(client, tenant_ids=[])

    assert resp.status_code == 400


# ═══════════════════════════════════════════════════════════
#  变异清单（`scripts/mutate.py` 按名字逐条跑）
# ═══════════════════════════════════════════════════════════
MUTATIONS = [
    ("G1 灰度只看模板不看空间（所有空间都拿到候选）",
     "src/octoever/prompt/store.py",
     "        if cfg[\"template_id\"] != t.id or self._tenant_id not in cfg[\"tenant_ids\"]:\n"
     "            return t",
     "        if cfg[\"template_id\"] != t.id:\n"
     "            return t",
     "tests/test_prompt_gray.py::test_名单外保持稳定文本"),

    ("G2 灰度只挂在 get/get_default（列表看不到候选）",
     "src/octoever/prompt/store.py",
     "    def list_all(self) -> list[PromptTemplate]:\n"
     "        self._ensure_loaded()\n"
     "        with self._lock:\n"
     "            return [self._gray_overlay(t) for t in self._templates]",
     "    def list_all(self) -> list[PromptTemplate]:\n"
     "        self._ensure_loaded()\n"
     "        with self._lock:\n"
     "            return list(self._templates)",
     "tests/test_prompt_gray.py::test_灰度覆盖三个读入口"),

    ("G3 覆盖时原地改内存镜像（撤灰度后仍是候选，且会写进库）",
     "src/octoever/prompt/store.py",
     "        return replace(\n"
     "            t,\n"
     "            system_prompt=cfg[\"system_prompt\"],\n"
     "            user_prompt=cfg[\"user_prompt\"] or t.user_prompt,\n"
     "        )",
     "        t.system_prompt = cfg[\"system_prompt\"]\n"
     "        t.user_prompt = cfg[\"user_prompt\"] or t.user_prompt\n"
     "        return t",
     "tests/test_prompt_gray.py::test_灰度不改内存镜像"),

    ("G4 覆盖时用稳定版正文（配置里的候选正文不生效）",
     "src/octoever/prompt/store.py",
     "            system_prompt=cfg[\"system_prompt\"],",
     "            system_prompt=t.system_prompt,",
     "tests/test_prompt_gray.py::test_灰度覆盖三个读入口"),

    ("G5 保存不校验未知占位符（渲染时静默回落默认提示词）",
     "src/octoever/utils/prompt_gray.py",
     "        bad = _unknown_placeholders(sys_text) + _unknown_placeholders(usr_text)\n"
     "        if bad:",
     "        bad = _unknown_placeholders(sys_text) + _unknown_placeholders(usr_text)\n"
     "        if False:",
     "tests/test_prompt_gray.py::test_未知占位符被拒"),

    ("G6 保存不校验是否内置模板（可灰一个不存在的模板）",
     "src/octoever/utils/prompt_gray.py",
     "        if tid not in BUILTIN_PRESETS:",
     "        if False:",
     "tests/test_prompt_gray.py::test_只能灰度内置模板"),

    ("G7 保存允许空正文（把试点空间切成空提示词）",
     "src/octoever/utils/prompt_gray.py",
     "        if not sys_text.strip():\n"
     "            raise ValueError(\"候选 System Prompt 不能为空\")",
     "        if False:\n"
     "            raise ValueError(\"候选 System Prompt 不能为空\")",
     "tests/test_prompt_gray.py::test_正文为空被拒"),

    ("G8 配置被缓存（移出名单后仍走候选，回滚要等重启）",
     "src/octoever/utils/prompt_gray.py",
     "    cfg = load()\n"
     "    return bool(cfg[\"template_id\"]) and cfg[\"template_id\"] == template_id \\\n"
     "        and tenant_id in cfg[\"tenant_ids\"]",
     "    global _CFG\n"
     "    try:\n"
     "        cfg = _CFG\n"
     "    except NameError:\n"
     "        cfg = _CFG = load()\n"
     "    return bool(cfg[\"template_id\"]) and cfg[\"template_id\"] == template_id \\\n"
     "        and tenant_id in cfg[\"tenant_ids\"]",
     "tests/test_prompt_gray.py::test_移出名单立即回退_不缓存配置"),

    ("G9 先落库后校验空间存在（部分成功：400 了配置却已生效）",
     "src/octoever/admin/prompt_gray_routes.py",
     "    if isinstance(tenant_ids, list):\n"
     "        unknown = sorted({str(x or \"\").strip() for x in tenant_ids} - _known_tenants())\n"
     "        unknown = [x for x in unknown if x]\n"
     "        if unknown:\n"
     "            raise HTTPException(status_code=400, detail=f\"空间不存在：{', '.join(unknown)}\")\n"
     "    try:\n"
     "        cfg = prompt_gray.save(\n"
     "            payload.get(\"template_id\") or \"\",\n"
     "            tenant_ids,\n"
     "            payload.get(\"system_prompt\") or \"\",\n"
     "            payload.get(\"user_prompt\") or \"\",\n"
     "        )\n"
     "    except ValueError as e:\n"
     "        raise HTTPException(status_code=400, detail=str(e))",
     "    try:\n"
     "        cfg = prompt_gray.save(\n"
     "            payload.get(\"template_id\") or \"\",\n"
     "            tenant_ids,\n"
     "            payload.get(\"system_prompt\") or \"\",\n"
     "            payload.get(\"user_prompt\") or \"\",\n"
     "        )\n"
     "    except ValueError as e:\n"
     "        raise HTTPException(status_code=400, detail=str(e))\n"
     "    if isinstance(tenant_ids, list):\n"
     "        unknown = sorted({str(x or \"\").strip() for x in tenant_ids} - _known_tenants())\n"
     "        unknown = [x for x in unknown if x]\n"
     "        if unknown:\n"
     "            raise HTTPException(status_code=400, detail=f\"空间不存在：{', '.join(unknown)}\")",
     "tests/test_prompt_gray.py::test_路由_拼错的空间_id不落库"),

    ("G10 读取接口不校验超管",
     "src/octoever/admin/prompt_gray_routes.py",
     "    \"\"\"当前灰度配置 + 可灰度的内置模板（含稳定版正文，供界面编辑时载入）。\"\"\"\n"
     "    _require_super_admin(request)",
     "    \"\"\"当前灰度配置 + 可灰度的内置模板（含稳定版正文，供界面编辑时载入）。\"\"\"\n"
     "    pass",
     "tests/test_prompt_gray.py::test_路由_非超管不能读写灰度"),

    ("G11 写入接口不校验超管",
     "src/octoever/admin/prompt_gray_routes.py",
     "    username, _ = _require_super_admin(request)",
     "    username, _ = \"admin\", \"default\"",
     "tests/test_prompt_gray.py::test_路由_非超管不能读写灰度"),

    ("G12 空名单也落库（配了模板却没有任何空间走候选）",
     "src/octoever/utils/prompt_gray.py",
     "        if not ids:\n"
     "            raise ValueError(\"试点空间不能为空（要关闭灰度请把模板置空）\")",
     "        if False:\n"
     "            raise ValueError(\"试点空间不能为空（要关闭灰度请把模板置空）\")",
     "tests/test_prompt_gray.py::test_开启灰度但名单为空被拒"),

    ("G13 读取不滤已注销空间（卡片从此存不了任何改动）",
     "src/octoever/admin/prompt_gray_routes.py",
     "        \"tenant_ids\": tenant_ids,",
     "        \"tenant_ids\": cfg[\"tenant_ids\"],",
     "tests/test_prompt_gray.py::test_路由_读取滤掉已注销的空间"),

    ("G14 老形状无正文的配置也放行（试点空间被切成空提示词）",
     "src/octoever/utils/prompt_gray.py",
     "    if not template_id or not isinstance(raw_ids, list) or not system_prompt.strip():",
     "    if not template_id or not isinstance(raw_ids, list):",
     "tests/test_prompt_gray.py::test_坏配置按不灰度处理"),

    ("G15 可用变量清单漏掉 last_sql（保存时把合法占位符拒掉）",
     "src/octoever/prompt/store.py",
     "    # ⚠️ `last_sql` 是渲染层**真实提供**的变量（`llm/langchain_agent.py::_generate_once`\n"
     "    # 的 template_vars），此前漏登记 ⇒ 灰度保存校验会把它当未知占位符拒掉。\n"
     "    \"last_sql\": \"上一轮生成的 SQL（修正/追问场景使用）\",\n",
     "",
     "tests/test_prompt_gray.py::test_last_sql_是合法占位符"),
]
