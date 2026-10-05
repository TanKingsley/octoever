"""启动预热（`mcp_ext/loader.py::prewarm`）的闸门与形态。

🔴 **这个文件存在的理由**：预热是"启动时向**配置里的第三方**无条件拨号"，
而配置是全局、跨测试残留的 —— 闸门一旦失效，**每一次 `TestClient(app)` 进 lifespan
都会真的外呼一次**（实测 `TestClient(` 出现在 86 个测试文件里）。
那种失效的症状是"测试变慢 / 偶发超时 / 依赖网络"，**⛔ 不是红灯** ⇒ 必须有一条断言当场钉住它。

⚠️ 与前端那条兜底（`stores/app.js::scheduleExtRewarm`）是**两半**：这里管"启动排不排程"，
那边管"撞上了也不留在屏上"。本文件**不测**前端。
"""

from __future__ import annotations

import asyncio

import pytest

from octoever.config import settings
from octoever.mcp_ext import loader


def test_默认开() -> None:
    """默认必须是 `True` —— 关掉的话，重启后第一次打开左栏「外部能力包」满屏
    `orphan_unknown`（"远端清单未就绪（要平台管理员点一次检测）"），几秒后自己就好。"""
    assert settings.__class__.model_fields["mcp_ext_prewarm"].default is True


def test_测试期被_conftest_关掉() -> None:
    """🔴🔴 **本文件最重要的一条**：`tests/conftest.py` 的 session 级 autouse fixture
    必须把开关置 `False`。

    少了它，`main.py::_app_lifespan` 那条 `_mcp_loader.prewarm()` 会在**每个**
    建 `TestClient(app)` 的测试里向"上一个测试残留的配置"里的第三方拨号。
    ⛔ 别因为"本地跑着没问题"就删 —— 它只在**别人的机器上、有真实配置的那一天**才现形。
    """
    assert settings.mcp_ext_prewarm is False, (
        "测试期必须关掉启动预热（conftest.py 的 _meta_db_session）—— 不关就会真外呼")


def test_关掉时是空操作(monkeypatch: pytest.MonkeyPatch) -> None:
    """开关关掉 ⇒ `_kick_refresh` **一次都不许被走到**（⛔ 不是"走了但里面判一下"）。"""
    fired: list[int] = []
    monkeypatch.setattr(loader, "_kick_refresh", lambda: fired.append(1))
    monkeypatch.setattr(settings, "mcp_ext_prewarm", False)

    loader.prewarm()
    asyncio.run(_call_in_loop(loader.prewarm))

    assert fired == [], "关掉开关后仍然排了程"


async def _call_in_loop(fn) -> None:
    """在**真正的事件循环里**调一次（`_kick_refresh` 靠 `get_running_loop` 判上下文，
    同步调它只会静默早退 —— 那样这条用例就是**空用例**）。"""
    fn()


def test_打开时排一次程(monkeypatch: pytest.MonkeyPatch) -> None:
    """开关打开 + 有事件循环 ⇒ 恰好排一次（去重由 `_kick_refresh` 自己做）。"""
    fired: list[int] = []
    monkeypatch.setattr(loader, "_kick_refresh", lambda: fired.append(1))
    monkeypatch.setattr(settings, "mcp_ext_prewarm", True)

    asyncio.run(_call_in_loop(loader.prewarm))

    assert fired == [1]


def test_无事件循环时安静返回(monkeypatch: pytest.MonkeyPatch) -> None:
    """同步上下文（脚本 / 启动早期）⇒ 不抛、不建 task。

    🔴 走的是**真身** `_kick_refresh`（不打桩）—— 打桩的话这条测的是桩，
    而真身里那个 `except RuntimeError: return` 一个字都没被验证。
    """
    monkeypatch.setattr(settings, "mcp_ext_prewarm", True)
    before = loader._refresh_task

    loader.prewarm()

    assert loader._refresh_task is before


def test_发现失败不冒泡() -> None:
    """`refresh()` 唯一在 try 外的 `config_store.load_config()` 自己 fail-safe
    （读不出回 `_EMPTY`）⇒ 预热不会往事件循环里丢一个没人取回的 task 异常。

    ⛔ 这条**不**去构造一个真的坏库：它钉的是那个前提本身（`load_config` 不抛）。
    """
    from octoever.mcp_ext import config_store

    cfg = config_store.load_config(decrypt=False)

    assert isinstance(cfg, dict)
    assert "servers" in cfg and "enabled" in cfg
