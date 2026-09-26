"""工作台「提示词」分组：`GET / PUT / POST rollback /agent/prompt` + 记忆轮数配置。

## 本文件守的不变式（每条都点名了"变异成什么会变红"）

1. 🔴 **历史里存的是「被替换掉的旧值」**，不是新值 —— 反过来的话"最新一条"与
   "当前值"永远重复，而**当前值反而没有留档**（它才是回滚要保护的那个）。
2. 🔴 **回滚本身也留档** ⇒ 回滚可撤销（人点回滚的时机恰恰是"我慌了"）。
3. 🔴 **GET 绝不回吐工具清单** —— 清单是每轮运行时拼的（按空间开关 + 外部能力包现算），
   回显它会让用户一保存就把一份**会过期的清单**冻进提示词。
4. 🔴 **空提示词两侧都 400**（PUT 与回滚）：存进去会被 `get_aux_prompt` 的
   `if tpl and tpl.system_prompt` **静默回落**内置种子 ⇒ "我改了但看起来没变"。
5. 🔴 **两个内层子键互不抹除**（存知识库不抹轮数、存轮数不抹知识库）——
   `_merge_block` 那个坑（见 `utils/agent_config_store.py`）。
6. 🔴 **`0` 与「没配过」是两件事**：`0` = 不带历史（合法），`None` = 跟随平台默认。

## ⚠️ 每个用例前必须清 `_get_prompt_store_cached` 的 lru_cache

`PromptTemplateStore` 是**每租户一个进程内单例**（`api/deps.py` 的 `lru_cache`），
它自己带一份内存模板列表。不清的话上一条用例写进去的提示词会在下一条里**照样生效**
（表现为"新库读到了旧内容"），而症状看起来像磁盘没落库。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

JWT_SECRET = "test-secret-for-agent-prompt-tests-0123456789"
TENANT = "default"

_TOKENS: dict[tuple[str, str], str] = {}


# ═══════════════════════════════════════════════════════════
# 夹具
# ═══════════════════════════════════════════════════════════

@pytest.fixture(autouse=True)
def _clear_caches():
    from octoever.api import deps as _deps
    from octoever.utils import tenant_features as tf
    from octoever.utils import tenant_mcp_ext as tme

    def _clear():
        tf._features_cache.clear()
        tme._cache.clear()
        # 🔴 见模块 docstring：不清这条，上一条用例写的提示词会在本条里生效。
        _deps._get_prompt_store_cached.cache_clear()
        _TOKENS.clear()

    _clear()
    yield
    _clear()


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


def _client(role: str = "admin", username: str | None = None) -> TestClient:
    u = username or f"agent_prompt_{role}"
    return TestClient(app, headers={"Authorization": f"Bearer {_token(u, role)}"})


def _stub_features(monkeypatch, feats: dict):
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features", lambda _tid: dict(feats))


def _tenant(tid: str = TENANT) -> str:
    from octoever.utils.tenant_store import get_tenant_store
    if not get_tenant_store().exists(tid):
        get_tenant_store().create(tid, f"提示词面测试 {tid}", "")
    return tid


def _seed() -> str:
    """内置种子原文（面板的"恢复内置原文"就是把它存回去）。"""
    from octoever.agent.loop import agent_default_prompt
    return agent_default_prompt()


def _put(client, text: str):
    return client.put("/api/v1/agent/prompt", json={"system_prompt": text})


def _versions(client) -> list[dict]:
    return client.get("/api/v1/agent/prompt").json()["versions"]


def _block(tid: str = TENANT) -> dict:
    """直接读 ORM 行上的 `config["agent_config"]` 块。

    ⚠️ **不能用 `TenantStore.get()`**：它回的是一个**投影过的** `Tenant` 值对象
    （`_row_to_tenant` 只挑 id/name/features/skill_packs/mcp_ext…，**没有 `config`**）
    ⇒ `store.get(tid).config` 是 `AttributeError`。要看存档就用 ORM 或 store 自己的读方法。
    """
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant as TenantModel

    session = get_meta_session()
    try:
        row = session.query(TenantModel).filter(TenantModel.tenant_id == tid).first()
        cfg = (row.config or {}) if row is not None else {}
        return dict(cfg.get("agent_config") or {})
    finally:
        session.close()


def _seed_block(tid: str, block: dict) -> None:
    """直接把内层块写进 `tenants.config`（模拟"别的写面留下的键"）。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant as TenantModel

    session = get_meta_session()
    try:
        row = session.query(TenantModel).filter(TenantModel.tenant_id == tid).first()
        row.config = {"agent_config": dict(block)}
        session.commit()
    finally:
        session.close()


# ═══════════════════════════════════════════════════════════
# 1. 读面
# ═══════════════════════════════════════════════════════════

def test_fresh_space_reads_the_seeded_prompt_not_an_empty_string(monkeypatch):
    """🔴 没配过的空间读到的是**内置原文**（模型真正收到的那段），不是空白。

    变异：把 `_read_effective_prompt` 换成 `store.get(tpl_id)` 直接取行 ⇒ 变红
    （模板还没种子化 ⇒ 面板空白 ⇒ 用户以为提示词是空的，而模型其实收到了完整原文）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    body = _client().get("/api/v1/agent/prompt").json()

    assert body["system_prompt"] == _seed()
    assert body["default_system_prompt"] == _seed()
    assert body["is_seed_prompt"] is True
    assert body["versions"] == []
    assert body["max_versions"] >= 1
    assert body["tpl_id"].startswith("agent_default_")


def test_get_never_echoes_the_runtime_tool_catalog(monkeypatch):
    """🔴 工具清单是**每轮现拼**的（`loop.py::_tool_catalog(specs)`），不许进响应。

    为什么这条重要：清单随空间开关 / 外部能力包现算，一旦被用户保存进模板，
    它会**冻住** ⇒ 表现是「我在左栏关掉了某个工具，模型却还在调它」（清单里还写着）。

    变异：在 `_prompt_payload` 里把 `_tool_catalog(specs) + current` 拼进
    `system_prompt` ⇒ 变红。
    ⚠️ 用一个**不可能出现在提示词里**的哨兵串，而不是断言"没有 tools 字样"——
    提示词本身就可能提到"工具"这个词。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    sentinel = "【运行时工具清单-哨兵-9f3a】"

    import octoever.agent.loop as loop_mod
    monkeypatch.setattr(loop_mod, "_tool_catalog", lambda _specs: sentinel)

    r = _client().get("/api/v1/agent/prompt")
    assert r.status_code == 200
    assert sentinel not in r.text, "工具清单被回吐进提示词面板了 —— 用户一保存就会把它冻住"


def test_get_never_echoes_the_round_narration(monkeypatch):
    """🆕 上一条的同族：那句行为指示 `_ROUND_NARRATION` 也是**每轮现拼**的，同样不许进响应。

    形状与上一条**故意一样**（哨兵替换 + 断言不在响应里），理由也一样：它是运行时
    追加项、**不在**存储的模板里；一旦哪天有人把"实际用的 system"整体回吐给面板，
    用户按一次保存就把它冻进模板 ⇒ 之后改这句话对**存量空间**永远不再生效
    （而它正是"工具轮有没有正文"的唯一开关）。

    ⚠️ 这条是**绊线**、不是活检查：今天的 `_prompt_payload` 根本没有引用 loop.py 的
    任何东西，所以它是为"将来有人接上去"而立的 —— 判别力来自那个假想的改动，不是今天
    的代码路径。如实写在这里，免得后人以为它在保护什么正在运行的行为。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    sentinel = "【运行时行为指示-哨兵-4c1e】"

    import octoever.agent.loop as loop_mod
    monkeypatch.setattr(loop_mod, "_ROUND_NARRATION", sentinel)

    r = _client().get("/api/v1/agent/prompt")
    assert r.status_code == 200
    assert sentinel not in r.text, "运行时拼的那句指示被回吐进提示词面板了 —— 一保存就冻住"


# ═══════════════════════════════════════════════════════════
# 2. 保存：历史里是**旧值**
# ═══════════════════════════════════════════════════════════

def test_save_records_the_replaced_value_not_the_new_one(monkeypatch):
    """🔴 保存后：当前 = 新值，历史里那一条 = **旧值**。

    变异：`record(..., new_prompt, ...)`（存新值）⇒ 变红 —— 而那是**更坏**的实现：
    最新一条与当前值永远重复，**当前值反而没有留档**（回滚要保护的就是它）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    old = _seed()
    new = old + "\n\n补充口径：回答必须先给结论。"

    r = _put(_client(), new)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["changed"] is True and body["snapshot_saved"] is True

    assert body["system_prompt"] == new, "响应里的当前值就该是新值（前端直接覆盖本地状态）"
    assert len(body["versions"]) == 1
    assert body["versions"][0]["system_prompt"] == old, "历史里必须是**被替换掉的旧值**"
    assert body["versions"][0]["author"] == "agent_prompt_admin"
    assert body["versions"][0]["preview"].startswith(old[:20].replace("\n", " "))

    # 重新 GET 一次也要一致（不是只有写端点自己算对了）
    assert _client().get("/api/v1/agent/prompt").json()["system_prompt"] == new


def test_saving_the_same_text_does_not_grow_history(monkeypatch):
    """逐字没变 ⇒ 不写也不留档，但**必须如实回 `changed=False`**（不是静默 200）。

    变异：去掉 `new_prompt == current` 那个短路 ⇒ 历史里多一条与当前值相同的记录 ⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    text = _seed()

    body = _put(_client(), text).json()
    assert body["changed"] is False
    assert "相同" in body["message"], "要给人话，别让用户以为保存没反应"
    assert body["versions"] == []


def test_consecutive_identical_saves_are_deduplicated(monkeypatch):
    """连点两次保存（同样的新值）⇒ 历史只多一条。

    ⚠️ **这条走的是路由层那道短路**（`new_prompt == current` ⇒ 直接 `changed=False` 返回、
    **根本不调 `record`**），⛔ 它**证明不了** store 里那段值去重 —— 见下面那两条。
    保留它是因为它钉的是另一件事，而且同样是用户能看到的行为：
    **连点保存不会让历史长高**（无论靠哪一层挡住的）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    c = _client()
    for _ in range(3):
        assert _put(c, "第一版").status_code == 200
    assert len(_versions(c)) == 1


def test_record_dedupes_against_the_latest_row_at_the_store_level(monkeypatch):
    """🔴 值去重住在 **store 里**（`prompt_history.record` 比对最新一条）⇒
    必须有一条**直接打 store** 的用例。

    ⚠️ 为什么不能只靠上面那条 HTTP 用例：路由层的 `new_prompt == current` 短路**先**把
    "同样的值存在同一处"挡掉了，请求**根本到不了 `record`**（本仓记过这条：
    HTTP 用例打不红 store 里那道判断 ⇒ store 那道必须单独有用例）。
    `record` 真正会被"同一个值连着调两次"的场合是**写腿失败**那条路 —— 下一条用例走它。

    变异：去掉 `record` 里那段值去重 ⇒ 变红（3 条而不是 2 条）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    from octoever.agent import prompt_history as ph

    tpl = "unit_dedupe_tpl_a1"     # 独立 id ⇒ 与别的用例的历史互不干扰
    assert ph.record(tpl, TENANT, "同一段文本", "u") is True
    assert ph.record(tpl, TENANT, "同一段文本", "u") is True, "重复**不是错误**（成功且无需新增）"
    assert len(ph.versions(tpl)) == 1, "同一个值连着留档两次 ⇒ 历史里不该出现两行"

    assert ph.record(tpl, TENANT, "换一段文本", "u") is True
    assert len(ph.versions(tpl)) == 2, "换了个值就该真的新增（别把去重写成「一旦有历史就不再写」）"


def test_a_failed_write_does_not_duplicate_history_when_the_user_retries(monkeypatch):
    """🔴 **真实的重复来源**：留档成功、**写入失败**（模板行没了 ⇒ 404），用户重试同一个值。

    路由顺序是"先给旧值留档、再写新值"（有意为之，见 `put_agent_prompt` 里那段）⇒
    写腿失败时历史里已经多了一条**与当前值逐字相同**的记录，而**当前值没变**
    ⇒ 用户重试时又会拿同一个值去留档。`record` 的值去重就是为这条路径存在的。
    ⛔ 没有它的话：用户被同一堵墙连挡三次 ⇒ 历史里三行一样的文本，把 50 条上限吃掉，
    而**真正想回滚到的那一版被裁掉** —— 失败的是最需要回滚能力的那一刻。

    变异：去掉 `record` 里那段值去重 ⇒ 变红（第三次 PUT 后是 3 条）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    c = _client()

    assert _put(c, "第一版").status_code == 200
    assert len(_versions(c)) == 1, "夹具自证：一次成功保存 ⇒ 种子被留档一条"

    # 🔴 只把**写入腿**打瘸（`get_aux_prompt` 走的是 `.get`，不受影响 ⇒ 当前值读得出来）。
    from octoever.api import deps as _deps
    store = _deps.get_prompt_store(TENANT)
    monkeypatch.setattr(store, "update", lambda *a, **k: None)

    assert _put(c, "第二版").status_code == 404, "写入腿没了 ⇒ 必须报错，⛔ 不能装作存上了"
    assert len(_versions(c)) == 2, "失败前已经给「第一版」留了一条档"

    assert _put(c, "第二版").status_code == 404
    assert len(_versions(c)) == 2, "重试不许再留一条一模一样的（当前值自始至终没变）"


def test_history_is_capped_and_keeps_the_newest(monkeypatch):
    """历史条数有上限，且**留新的、删旧的**。

    变异：`_trim` 里 `order_by(...asc())`（删最新的）⇒ 变红 —— 那会把"最近这次改动前
    的那一版"删掉，也就是**用户最想回滚到的那一版**。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})

    import octoever.agent.prompt_history as ph
    monkeypatch.setattr(ph, "MAX_VERSIONS", 3)

    c = _client()
    for i in range(5):          # 每次保存都会给"上一版"留档
        assert _put(c, f"第 {i} 版").status_code == 200

    body = c.get("/api/v1/agent/prompt").json()
    assert len(body["versions"]) == 3, "上限没生效（或裁剪删错了方向）"
    assert body["versions"][0]["system_prompt"] == "第 3 版", "最新的那条必须还在"
    assert all(v["system_prompt"] != _seed() for v in body["versions"]), \
        "最旧的那条（种子原文）应该已经被裁掉"


def test_put_rejects_an_empty_prompt(monkeypatch):
    """🔴 空（含纯空白）⇒ 400，不落库。

    变异：去掉 `if not new_prompt.strip()` ⇒ 存成空 ⇒ 读侧静默回落种子 ⇒
    用户"清空保存"后看到的还是老提示词（还以为是缓存）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    c = _client()
    before = c.get("/api/v1/agent/prompt").json()["system_prompt"]

    # `""` 被协议层的 `min_length=1` 拒（422）；纯空白长度 ≥1 ⇒ 协议层放行、
    # **路由层**再拦一次（400）—— 两道都要在，缺任何一道都是"能存进空提示词"。
    assert c.put("/api/v1/agent/prompt", json={"system_prompt": ""}).status_code == 422
    for bad in ("   ", "\n\t ", " \n "):
        r = c.put("/api/v1/agent/prompt", json={"system_prompt": bad})
        assert r.status_code == 400, f"{bad!r} 应被路由层拒，实际 {r.status_code}"

    assert c.get("/api/v1/agent/prompt").json()["system_prompt"] == before


# ═══════════════════════════════════════════════════════════
# 3. 回滚
# ═══════════════════════════════════════════════════════════

def test_rollback_restores_the_version_and_is_itself_reversible(monkeypatch):
    """🔴 回滚把选中那一版写回，**且回滚前的当前值也进了历史**（回滚可撤销）。

    变异：回滚路径去掉 `record(...)` ⇒ 变红（"回滚"变成一个比"保存"更危险的操作：
    点错了没有往返回路，而人点回滚的时机恰恰是"我慌了"）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    c = _client()
    seed = _seed()
    v2 = "第二版：回答必须附数据来源。"
    assert _put(c, v2).status_code == 200
    assert _put(c, "第三版：先给结论。").status_code == 200

    versions = _versions(c)
    target = next(v for v in versions if v["system_prompt"] == seed)

    r = c.post("/api/v1/agent/prompt/rollback", json={"version_id": target["id"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["changed"] is True
    assert body["system_prompt"] == seed

    after = _versions(c)
    assert len(after) == len(versions) + 1, "回滚没留档 ⇒ 这次回滚本身不可撤销"
    assert after[0]["system_prompt"] == "第三版：先给结论。", \
        "留档的应当是**回滚前**的当前值"


def test_rollback_to_the_current_version_is_a_noop(monkeypatch):
    """回滚到"就是当前这一版" ⇒ 不写不留档，但如实回 `changed=False`。

    变异：去掉那个短路 ⇒ 每点一次都塞一条重复历史 ⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    c = _client()
    seed = _seed()
    assert _put(c, "第二版").status_code == 200      # 历史： [种子]
    assert _put(c, seed).status_code == 200          # 当前值回到种子；历史：[第二版, 种子]

    versions = _versions(c)
    target = next(v for v in versions if v["system_prompt"] == seed)
    n = len(versions)
    assert c.get("/api/v1/agent/prompt").json()["system_prompt"] == seed, \
        "自检：这一步的前提是「当前值 == 目标版本」"

    body = c.post("/api/v1/agent/prompt/rollback",
                  json={"version_id": target["id"]}).json()
    assert body["changed"] is False
    assert "已是这一版" in body["message"]
    assert len(_versions(c)) == n


def test_rollback_rejects_an_unknown_version(monkeypatch):
    """不存在的版本 id ⇒ 404。"""
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    r = _client().post("/api/v1/agent/prompt/rollback", json={"version_id": "nope12345678"})
    assert r.status_code == 404


def test_rollback_cannot_reach_another_spaces_history(monkeypatch):
    """🔴 历史行必须**同时**匹配 `tpl_id` —— 只按版本 id 查就是越权写。

    id 是 12 位随机 hex（难猜），但**"难猜"不是访问控制**：拿到一条别的空间的历史行
    = 用自己的空间覆盖成**别人的提示词**。取不到一律 404（沿用"不存在与不归你必须是
    同一件事"的教义）。

    变异：`get_version` 的 filter 去掉 `HistModel.tpl_id == tpl_id` ⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    c = _client()
    assert _put(c, "本空间的第二版").status_code == 200

    # 直接播一条**别的空间**的历史行（同租户名、不同 tpl_id）
    from datetime import datetime

    from octoever.models.base import get_meta_session
    from octoever.models.nl2sql import AgentPromptHistory

    session = get_meta_session()
    try:
        session.add(AgentPromptHistory(id="foreignver01", tpl_id="agent_default_zzzzzz",
                                       tenant_id="other", system_prompt="别人空间的旧提示词",
                                       author="eve",
                                       created_at=datetime.now()))  # noqa: DTZ005
        session.commit()
    finally:
        session.close()

    r = c.post("/api/v1/agent/prompt/rollback", json={"version_id": "foreignver01"})
    assert r.status_code == 404, "别的空间的历史行被本空间回滚成功了"
    assert c.get("/api/v1/agent/prompt").json()["system_prompt"] != "别人空间的旧提示词"


def test_rollback_refuses_an_empty_version(monkeypatch):
    """🔴 空内容的历史版本**不能回滚**（与 PUT 同一条护栏）。

    变异：去掉 `if not target.strip()` ⇒ 写进去空串 ⇒ `get_aux_prompt` 静默回落种子
    ⇒ 用户看到"回滚成功了但内容没变"。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    from datetime import datetime

    from octoever.api.routes_agent import _agent_tpl_id
    from octoever.models.base import get_meta_session
    from octoever.models.nl2sql import AgentPromptHistory

    tpl_id = _agent_tpl_id(TENANT)
    session = get_meta_session()
    try:
        session.add(AgentPromptHistory(id="emptyver0001", tpl_id=tpl_id, tenant_id=TENANT,
                                       system_prompt="", author="admin",
                                       created_at=datetime.now()))  # noqa: DTZ005
        session.commit()
    finally:
        session.close()

    r = _client().post("/api/v1/agent/prompt/rollback", json={"version_id": "emptyver0001"})
    assert r.status_code == 400
    assert _client().get("/api/v1/agent/prompt").json()["system_prompt"] == _seed()


# ═══════════════════════════════════════════════════════════
# 4. 两道门（角色 / 模块）+ 审计
# ═══════════════════════════════════════════════════════════

def test_writes_require_admin_and_read_does_not(monkeypatch):
    """写面 `admin`+、读面不判角色（与 `GET /config` 同一条理由）。

    变异：写面删掉 `_require_admin` ⇒ ①②红；读面加上角色门 ⇒ ③红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    for role in ("analyst", "viewer", "editor"):
        c = _client(role=role)
        assert _put(c, "x").status_code == 403, f"{role} 不该能改提示词"
        assert c.post("/api/v1/agent/prompt/rollback",
                      json={"version_id": "nope12345678"}).status_code == 403
        # ③ 读面照常
        assert c.get("/api/v1/agent/prompt").status_code == 200
    assert _put(_client(role="admin"), "管理员改的").status_code == 200


def test_prompt_endpoints_403_when_module_disabled(monkeypatch):
    """模块关掉 ⇒ 三个端点都 403（真 403，不是流内 error）。

    变异：漏挂 `dependencies=_GATE` ⇒ 变红（返回 200）。
    """
    _stub_features(monkeypatch, {"agent": False})
    c = _client(role="super_admin")
    assert c.get("/api/v1/agent/prompt").status_code == 403
    assert _put(c, "x").status_code == 403
    assert c.post("/api/v1/agent/prompt/rollback",
                  json={"version_id": "nope12345678"}).status_code == 403


def test_audit_records_the_length_but_not_the_body(monkeypatch):
    """🔴 审计只记**长度与是否留档**，⛔ 不记提示词正文。

    理由：提示词里可能写着内部表名 / 业务口径，而审计的可见范围比"能改提示词"宽
    （见 `utils/audit_log.py`）。这条是**防泄漏**，不是风格问题。
    变异：把 `len(new_prompt)` 改成 `new_prompt[:200]` ⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()

    import octoever.utils.audit_log as al
    seen: list[tuple] = []
    monkeypatch.setattr(al, "audit", lambda *a, **kw: seen.append(a))

    secret = "内部表名 secret_table_xyz 的口径：先按 dept 聚合。"
    assert _put(_client(), secret).status_code == 200

    assert len(seen) == 1, f"应恰好记一条，实际 {len(seen)}"
    action, detail = seen[0][1], seen[0][2]
    assert action == "修改智能调度提示词"
    assert "secret_table_xyz" not in detail, f"审计里出现了提示词正文：{detail}"
    assert f"长度={len(secret)}" in detail, detail
    assert "留档=是" in detail, detail


# ═══════════════════════════════════════════════════════════
# 5. 记忆轮数：写入、读取、以及**两个子键互不抹除**
# ═══════════════════════════════════════════════════════════

def test_context_turns_roundtrip_and_default_reporting(monkeypatch):
    """未配置 ⇒ 回**平台默认值** + `is_default=True`；写了之后回写的那个数。

    变异：把回吐写成 `"context_turns": turns`（未配置时 `null`）⇒ 变红 ——
    前端滑块只能表示一个数，回 `null` 会逼它自己复制一份"默认是多少"的逻辑，
    而两份默认值的漂移形态是"界面显示 5、实际按 3 跑"。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()

    from octoever.config import settings
    body = _client().get("/api/v1/agent/config").json()
    assert body["context_turns"] == int(settings.agent_context_turns)
    assert body["context_turns_is_default"] is True
    assert body["context_turns_min"] == 0 and body["context_turns_max"] == 30

    r = _client().put("/api/v1/agent/config", json={"context_turns": 7})
    assert r.status_code == 200 and r.json()["context_turns"] == 7
    body2 = _client().get("/api/v1/agent/config").json()
    assert body2["context_turns"] == 7 and body2["context_turns_is_default"] is False


def test_context_turns_zero_is_not_treated_as_unset(monkeypatch):
    """🔴 `0`（不带上历史）是**合法值**，且读回来必须是 `0`，不是 `None`/默认值。

    变异：`context_turns()` 里写成 `configured or int(settings...)` ⇒ 变红
    （`0` 被 `or` 吞掉 ⇒ 用户"关掉记忆"后系统仍按默认轮数回灌，而他以为关上了）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()

    assert _client().put("/api/v1/agent/config",
                         json={"context_turns": 0}).status_code == 200
    body = _client().get("/api/v1/agent/config").json()
    assert body["context_turns"] == 0
    assert body["context_turns_is_default"] is False, "0 是**明确设置过的值**，不是默认"

    from octoever.utils.agent_config_store import get_agent_config_store
    assert get_agent_config_store().context_turns(TENANT) == 0


def test_context_turns_out_of_range_is_rejected(monkeypatch):
    """越界 ⇒ 400/422，且**不落库**（两次都被拒时库里仍是默认）。"""
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    for bad in (-1, 31, 1000):
        r = _client().put("/api/v1/agent/config", json={"context_turns": bad})
        assert r.status_code in (400, 422), f"{bad} 应被拒，实际 {r.status_code}"

    from octoever.utils.agent_config_store import get_agent_config_store
    assert get_agent_config_store().context_turns(TENANT) is None


def test_saving_context_turns_does_not_wipe_kb_ids_and_vice_versa(monkeypatch):
    """🔴🔴 **内层两个子键互不抹除** —— 这是本批最容易踩、且**完全静默**的坑。

    `agent_config` 块里原来只有 `kb_ids` 一个键，那时的写法是整块替换
    （`cfg[_CONFIG_KEY] = {"kb_ids": clean}`）—— 加第二个键之后，
    整块替换会让"存知识库选择"**抹掉轮数**、"存轮数"**抹掉知识库**，
    而两次保存都回 200、没有任何报错。用户看到的是"我设好的值自己变回默认了"。

    变异：`set_kb_ids` / `set_context_turns` 里用回整块替换
    （`cfg[_CONFIG_KEY] = {"kb_ids": clean}`）⇒ ①②③任一步变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()

    from datetime import datetime as _dt

    from octoever.models.base import get_meta_session
    from octoever.models.kb import KnowledgeBase
    from octoever.utils.agent_config_store import get_agent_config_store

    session = get_meta_session()
    try:
        session.add(KnowledgeBase(id="kb_p1", tenant_id=TENANT, name="库p1",
                                  created_at=_dt.now()))  # noqa: DTZ005
        session.commit()
    finally:
        session.close()

    c = _client()
    # ① 先存知识库，再存轮数 ⇒ 知识库必须还在
    assert c.put("/api/v1/agent/config", json={"kb_ids": ["kb_p1"]}).status_code == 200
    assert c.put("/api/v1/agent/config", json={"context_turns": 9}).status_code == 200
    assert get_agent_config_store().kb_ids(TENANT) == ["kb_p1"], \
        "存轮数把知识库勾选抹掉了（整块替换）"

    # ② 再存一次知识库 ⇒ 轮数必须还在
    assert c.put("/api/v1/agent/config", json={"kb_ids": ["kb_p1"]}).status_code == 200
    assert get_agent_config_store().context_turns(TENANT) == 9, \
        "存知识库把记忆轮数抹掉了（整块替换）"

    # ③ 一次带上两组 ⇒ 都生效
    assert c.put("/api/v1/agent/config",
                 json={"kb_ids": ["kb_p1"], "context_turns": 4}).status_code == 200
    assert _block() == {"kb_ids": ["kb_p1"], "context_turns": 4}, _block()


def test_unknown_subkeys_in_the_block_are_preserved(monkeypatch):
    """块里**不认识的**子键不被写面顺手删掉。

    变异：`_merge_block` 写成 `cfg[_CONFIG_KEY] = dict(patch)` ⇒ 变红。
    ⚠️ 这是"多写面改同一列"的通用防线（超管门户 / 将来别的分组也可能往这里塞键），
    与上面那条**不重复**：上面钉的是"本批两个键"，这条钉的是"别人的键"。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    tid = _tenant()
    _seed_block(tid, {"someone_elses_key": "keep-me"})

    assert _client().put("/api/v1/agent/config",
                         json={"context_turns": 3}).status_code == 200
    block = _block(tid)
    assert block.get("someone_elses_key") == "keep-me", f"别人写在这个块里的键被抹了：{block}"
    assert block.get("context_turns") == 3


# ═══════════════════════════════════════════════════════════
# 6. 消费点：`AgentConversationStore.history()`
# ═══════════════════════════════════════════════════════════

def _conv_with_turns(n: int):
    from octoever.agent.conversation_store import AgentConversationStore

    store = AgentConversationStore(TENANT, "hist_user")
    conv_id = store.create("测试线程")
    for i in range(n):
        assert store.append_turn(conv_id, question=f"问{i}", answer=f"答{i}")
    return store, conv_id


def test_history_uses_the_tenant_configured_turns(monkeypatch):
    """🔴 租户配置的记忆轮数真的被 `history()` 用上（写 → 消费的闭环）。

    变异：`history()` 里仍写死 `settings.agent_context_turns` ⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_context_turns", 10, raising=False)
    _tenant()
    store, conv_id = _conv_with_turns(6)

    assert len(store.history(conv_id)) == 6, "默认下应全带上（10 > 6）"

    assert _client().put("/api/v1/agent/config", json={"context_turns": 2}).status_code == 200
    got = store.history(conv_id)
    assert [q for q, _ in got] == ["问4", "问5"], f"租户配置没生效：{got}"


def test_context_turns_zero_really_disables_history(monkeypatch):
    """🔴 `0` 一路走到**消费点**：关掉记忆之后 `history()` 必须回空。

    ⚠️ 这条与 `test_context_turns_zero_is_not_treated_as_unset` **不是重复**，而是
    **两点之间的那一段**：那条钉"读回来的值确实是 `0`"（API/store 那一层的合成），
    这条钉"那个 `0` 真的改变了行为"。
    只留前一条的话，`conversation_store._context_turns()` 里写成
    `configured or int(settings.agent_context_turns)` 是**全绿**的 —— `0` 被 `or` 吞掉、
    回落到进程默认轮数，而"读回来的值确实是 `0`"这句话**仍然成立**。
    这正是本仓记过的那类假绿：用例打不红它真正想守的那一段。

    ⚠️ 先把进程默认值抬到 10，并**断言它真的生效**（6 轮全带上）——
    不这么做的话，进程默认值恰好是 0 时这条会**假绿**（两条路回的都是空）。
    变异：`_context_turns` 里写成 `configured or int(settings...)` ⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_context_turns", 10, raising=False)
    _tenant()
    store, conv_id = _conv_with_turns(6)

    assert len(store.history(conv_id)) == 6, "自证：进程默认值 10 时历史是带上的"

    assert _client().put("/api/v1/agent/config",
                         json={"context_turns": 0}).status_code == 200
    assert store.history(conv_id) == [], "0 = 不带历史；回了内容就是被 `or` 吞掉、回落了进程默认值"


def test_history_explicit_limit_beats_the_tenant_config(monkeypatch):
    """形参 `limit` **最高优先**（既有调用方/用例靠它精确控制取几轮）。

    变异：把 `limit` 判断删掉（一律读配置）⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _tenant()
    store, conv_id = _conv_with_turns(6)
    assert _client().put("/api/v1/agent/config", json={"context_turns": 5}).status_code == 200

    assert len(store.history(conv_id, limit=1)) == 1
    assert len(store.history(conv_id, limit=3)) == 3


def test_history_falls_back_when_the_config_read_fails(monkeypatch):
    """🔴 读配置**抛异常** ⇒ 回落进程默认值，**不是**让整轮问答 500。

    理由：这条路径每次提问都要走，而"多带/少带几轮历史"是质量差异，
    拿一个必需功能去赌一个可选配置的可读性不划算。

    变异：`_context_turns` 里去掉 `try/except` ⇒ 变红（异常冒泡）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    from octoever.config import settings
    from octoever.utils.agent_config_store import get_agent_config_store

    monkeypatch.setattr(settings, "agent_context_turns", 4, raising=False)
    store, conv_id = _conv_with_turns(6)

    def _boom(_tid):
        raise RuntimeError("库抖动")

    monkeypatch.setattr(get_agent_config_store(), "context_turns", _boom)
    assert len(store.history(conv_id)) == 4, "读配置失败必须回落默认值"


def test_history_reading_a_malformed_value_falls_back(monkeypatch):
    """库里的畸形值（手改过）⇒ 回落默认，⛔ 不做 `int()` 硬塞 / 读侧夹取。

    变异：`context_turns_of` 里去掉 `isinstance(value, int)` 那层 ⇒
    `"abc"` 走 `int()` ⇒ 变红（抛异常或回落到意外值）。
    ⚠️ `True` 是 `int` 的子类 ⇒ 不显式排掉的话，一个"没表过态"的库会被读成 **1 轮**。
    """
    from octoever.utils.agent_config_store import context_turns_of

    assert context_turns_of({"context_turns": "abc"}) is None
    assert context_turns_of({"context_turns": True}) is None
    assert context_turns_of({"context_turns": 3.7}) is None
    assert context_turns_of({"context_turns": 500}) is None
    assert context_turns_of({"context_turns": -1}) is None
    assert context_turns_of({"kb_ids": ["k"]}) is None
    assert context_turns_of("not-a-dict") is None
    # 合法值照常读出（含 0 与上界）
    assert context_turns_of({"context_turns": 0}) == 0
    assert context_turns_of({"context_turns": 30}) == 30
