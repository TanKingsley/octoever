"""辅助提示词的种子化（2026-10-27）。

🔴 实测出来的静默故障：`get_aux_prompt` 第一次把内置默认**抄进 DB** 之后，
代码里再怎么改默认值，已有租户读到的都是那张旧快照 —— 没有报错、没有日志、
界面上也看不出来（default 租户的 meta / rag 两行当时都是旧版）。
这里判的就是"改得动了"：未编辑过的种子自动刷新，编辑过的**一个字都不动**。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from octoever.api import deps


class _FakeStore:
    """只实现 `get_aux_prompt` 用到的三个方法。"""

    def __init__(self, tpl=None, update_returns=None):
        self.tpl = tpl
        self.created: list[dict] = []
        self.updates: list[dict] = []
        self.update_returns = update_returns

    def get(self, tpl_id):
        return self.tpl

    def create_with_id(self, tpl_id, name, system_prompt, description="", is_default=False):
        self.created.append({"id": tpl_id, "system_prompt": system_prompt,
                             "description": description})
        return SimpleNamespace(id=tpl_id)

    def update(self, tpl_id, *, author="", **kwargs):
        self.updates.append({"id": tpl_id, "author": author, **kwargs})
        return self.update_returns


def _row(text: str, description: str = "", user_prompt: str = ""):
    return SimpleNamespace(id="meta_default_x", system_prompt=text,
                           description=description, user_prompt=user_prompt)


@pytest.fixture(autouse=True)
def _reset_warned():
    deps._seed_warned.clear()
    yield
    deps._seed_warned.clear()


def test_seed_writes_a_fingerprint(monkeypatch):
    """种下去时要带摘要，否则下次没法判断"有没有人改过"。"""
    store = _FakeStore(tpl=None)
    monkeypatch.setattr(deps, "get_prompt_store", lambda *a, **k: store)
    assert deps.get_aux_prompt("t", "meta_default", "新版提示词") == "新版提示词"
    assert store.created[0]["description"].endswith(deps._seed_tag("新版提示词"))


def test_untouched_seed_is_refreshed(monkeypatch):
    """库里是没人动过的旧种子 ⇒ 自动刷成新默认（旧值进版本历史，可回滚）。"""
    old = "旧版提示词"
    store = _FakeStore(tpl=_row(old, deps._seed_description(old)))
    monkeypatch.setattr(deps, "get_prompt_store", lambda *a, **k: store)

    assert deps.get_aux_prompt("t", "meta_default", "新版提示词") == "新版提示词"
    assert store.updates[0]["system_prompt"] == "新版提示词"
    assert store.updates[0]["description"].endswith(deps._seed_tag("新版提示词"))


def test_edited_seed_is_never_touched(monkeypatch):
    """摘要对不上 = 用户编辑过 ⇒ 一个字都不许动（这是"自动刷新"唯一的安全边界）。"""
    store = _FakeStore(tpl=_row("用户自己改过的", deps._seed_description("别的文本")))
    monkeypatch.setattr(deps, "get_prompt_store", lambda *a, **k: store)

    assert deps.get_aux_prompt("t", "meta_default", "新版提示词") == "用户自己改过的"
    assert store.updates == []


def test_legacy_seed_by_known_hash_is_refreshed(monkeypatch):
    """机制上线前的旧种子（没有摘要）靠**已知旧默认的 sha1** 认出来，同样自动刷新。

    这就是 default 租户那两行（meta / rag）的处境 —— 不认出来它们会一直用旧版。
    """
    old_hash = next(iter(deps._LEGACY_SEED_TAGS["meta_default"]))
    store = _FakeStore(tpl=_row("某份历史默认值", description=deps._SEED_DESC))
    monkeypatch.setattr(deps, "_seed_tag", lambda text: old_hash)
    monkeypatch.setattr(deps, "get_prompt_store", lambda *a, **k: store)

    assert deps.get_aux_prompt("t", "meta_default", "新版提示词") == "新版提示词"
    assert store.updates and store.updates[0]["system_prompt"] == "新版提示词"


def test_unknown_old_version_is_kept_and_warned(monkeypatch, caplog):
    """既没摘要、也不在已知名单里 ⇒ **保持现状**，但必须**说出来**（⛔ 别再静默）。"""
    store = _FakeStore(tpl=_row("来路不明的旧版", description=deps._SEED_DESC))
    monkeypatch.setattr(deps, "get_prompt_store", lambda *a, **k: store)

    with caplog.at_level("WARNING"):
        assert deps.get_aux_prompt("t", "meta_default", "新版提示词") == "来路不明的旧版"
    assert store.updates == []
    assert any("无法判定" in r.message for r in caplog.records)

    # 同一 (租户, 键) 只告警一次：⛔ 别每问一句刷一行日志
    caplog.clear()
    with caplog.at_level("WARNING"):
        deps.get_aux_prompt("t", "meta_default", "新版提示词")
    assert not caplog.records


def test_refresh_failure_keeps_the_old_prompt(monkeypatch):
    """刷新写不进去（DB 故障）⇒ 继续用旧版，⛔ 不许因此让问答挂掉。"""
    old = "旧版提示词"
    store = _FakeStore(tpl=_row(old, deps._seed_description(old)))

    def _boom(*a, **k):
        raise RuntimeError("db down")

    store.update = _boom
    monkeypatch.setattr(deps, "get_prompt_store", lambda *a, **k: store)
    assert deps.get_aux_prompt("t", "meta_default", "新版提示词") == old


def test_in_sync_prompt_is_returned_as_is(monkeypatch):
    """内容本来就一致 ⇒ 不写库（免得每次请求都产生一条版本记录）。"""
    store = _FakeStore(tpl=_row("同一份", description=""))
    monkeypatch.setattr(deps, "get_prompt_store", lambda *a, **k: store)
    assert deps.get_aux_prompt("t", "meta_default", "同一份") == "同一份"
    assert store.updates == []


# ═══════════════════════════════════════════════════════════
# 变异装置（`python scripts/mutate.py tests/test_aux_prompt_seed.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    # 退回"有 system_prompt 就直接返回"⇒ 所有提示词改动重新变成静默空转
    ("S1 读到就返回（不判断是否旧种子）", "src/octoever/api/deps.py",
     "            if _is_untouched_seed(tpl, key):\n",
     "            if False:\n",
     "tests/test_aux_prompt_seed.py::test_untouched_seed_is_refreshed"),

    # 把摘要比对写松（只要 description 里有 seed 标记就刷新）⇒ 用户编辑过的会被覆盖
    ("S2 不比对摘要就刷新（覆盖用户编辑）", "src/octoever/api/deps.py",
     "        return m.group(1) == _seed_tag(tpl.system_prompt)\n",
     "        return True\n",
     "tests/test_aux_prompt_seed.py::test_edited_seed_is_never_touched"),

    # 不认历史默认值 ⇒ default 租户那两行旧种子永远刷不过来
    ("S3 不认历史旧种子", "src/octoever/api/deps.py",
     '    return _seed_tag(tpl.system_prompt) in _LEGACY_SEED_TAGS.get(key, frozenset())\n',
     "    return False\n",
     "tests/test_aux_prompt_seed.py::test_legacy_seed_by_known_hash_is_refreshed"),

    # 种子不带摘要 ⇒ 下次再也判不出"有没有被编辑过"。
    # ⚠️ 锚必须带上上一行：`description=_seed_description(fallback),` 在刷新分支里也有一份，
    #    只锚那一行会命中两处（缩进更深的那个包含更浅的 29 个空格子串）。
    ("S4 种子不写摘要", "src/octoever/api/deps.py",
     "                             system_prompt=fallback,\n"
     "                             description=_seed_description(fallback),\n",
     "                             system_prompt=fallback,\n"
     "                             description=_SEED_DESC,\n",
     "tests/test_aux_prompt_seed.py::test_seed_writes_a_fingerprint"),
]
