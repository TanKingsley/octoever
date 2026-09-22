"""③ 的 `octoever_describe_capabilities` 报不报「装了哪些技能包」（④ 对接）。

三条纪律，每条都对应一个真会犯的错：

1. **不追加这一节探针 ⇒ 模型永远不知道有包可用**（红）。
2. **把整个目录都列出来（含未装的）⇒ 误导**：模型会去用本空间根本没有的术语，
   而它拿到的每一个术语解释都来自另一个行业的想象（红）。
3. 🔴 **探针失败 / 非 200 一律「状态未知」，绝不写成「未安装」**。
   这是 ③ §6.6 的谎报红线：「没探到」与「确实没有」对模型是两件事。

本文件 monkeypatch 掉 `loopback`，所以**不发真实 HTTP**，也不碰任何业务模块
（`server.py` 的 import 边界由 `tests/test_mcp_import_boundary.py` 用 AST 钉死）。
"""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path

import pytest

from octoever.mcp import server as mcp_server

SERVER_PY = Path(__file__).resolve().parent.parent / "src" / "octoever" / "mcp" / "server.py"

#: 三个模块闸门探针在假回环里一律「已开通」——本文件只关心技能包那一节。
_MODULE_OK = {
    "/api/v1/schema": 200,
    "/api/v1/crawl/quota": 200,
    "/api/v1/extraction/configs": 200,
}

_INSTALLED_BODY = json.dumps({
    "packs": [
        {"pack_id": "finance", "name": "金融", "version": "1.0.0",
         "installed_version": "1.0.0", "installed": True, "updatable": False},
        {"pack_id": "legal", "name": "法律", "version": "1.2.0",
         "installed_version": "1.0.0", "installed": True, "updatable": True},
        {"pack_id": "anti-fraud", "name": "反诈", "version": "1.0.0",
         "installed_version": "", "installed": False, "updatable": False},
    ],
    "installed": {"finance": {"version": "1.0.0"}, "legal": {"version": "1.0.0"}},
}, ensure_ascii=False)


class _Resp:
    def __init__(self, status_code: int, text: str):
        self.status_code = status_code
        self.text = text


class _Ctx:
    """`_describe_capabilities` 只把 ctx 透传给 loopback —— 桩只需要是个对象。"""


def _install(monkeypatch, packs_status: int = 200, packs_text: str = _INSTALLED_BODY,
             packs_raises: bool = False):
    calls: list[str] = []

    async def _fake(ctx, method, path, **kw):
        calls.append(path)
        if path == "/api/v1/skill-packs":
            if packs_raises:
                raise RuntimeError("connection refused")
            return _Resp(packs_status, packs_text)
        return _Resp(_MODULE_OK[path], "{}")

    monkeypatch.setattr(mcp_server, "loopback", _fake)
    return calls


def _describe() -> dict:
    return json.loads(asyncio.run(mcp_server._describe_capabilities(_Ctx())))


# ══ 1. 已装的包要出现 ═════════════════════════════════════════════════

def test_installed_packs_are_reported(monkeypatch):
    """不追加探针 / 不解析响应 ⇒ 这一节缺失或为空 ⇒ 红。"""
    calls = _install(monkeypatch)
    out = _describe()

    assert "/api/v1/skill-packs" in calls, "没有探技能包端点"
    sec = out["skill_packs"]
    assert sec["status"] == "ok"
    got = {p["pack_id"]: p for p in sec["installed"]}
    assert set(got) == {"finance", "legal"}
    assert got["finance"]["name"] == "金融"
    assert got["finance"]["version"] == "1.0.0"
    assert got["legal"]["updatable"] is True


def test_uninstalled_packs_are_not_listed(monkeypatch):
    """🔴 把整个目录都列出来（含未装的）⇒ 模型会去用本空间没有的术语 ⇒ 红。"""
    _install(monkeypatch)
    sec = _describe()["skill_packs"]

    assert "anti-fraud" not in {p["pack_id"] for p in sec["installed"]}
    assert "反诈" not in json.dumps(sec, ensure_ascii=False)


def test_no_installed_pack_says_so_instead_of_listing_catalog(monkeypatch):
    _install(monkeypatch, packs_text=json.dumps(
        {"packs": [{"pack_id": "finance", "name": "金融", "installed": False,
                    "installed_version": ""}], "installed": {}}, ensure_ascii=False))
    sec = _describe()["skill_packs"]

    assert sec["status"] == "ok"
    assert sec["installed"] == []
    assert "尚未安装" in sec["note"]


def test_module_section_still_intact(monkeypatch):
    """追加技能包一节不能动 `modules`（那是三条闸门探针的产物，语义不同）。"""
    _install(monkeypatch)
    out = _describe()
    assert set(out["modules"]) == {"nl2sql", "crawl", "extraction"}
    assert all("已开通" in v for v in out["modules"].values())


# ══ 2. 🔴 探测失败绝不谎报「未安装」═══════════════════════════════════

def test_probe_exception_is_unknown_not_uninstalled(monkeypatch):
    """🔴 写成「未安装」即红 —— 那会让模型认定本空间没有行业术语可用而放弃。"""
    _install(monkeypatch, packs_raises=True)
    sec = _describe()["skill_packs"]

    assert sec["status"] == "unknown"
    # 🔴 判据是**结构**而不只是措辞：真答「未安装」时 `installed` 是空列表 `[]`；
    #    「没探到」必须是 `None`（未知）。两者的区别就在这里，与文案无关。
    assert sec["installed"] is None, "🔴 探测失败给了空列表 ⇒ 模型读到的是「确实没装」"
    assert "状态未知" in sec["note"]
    assert "尚未安装" not in sec["note"], "🔴 把探测失败谎报成「未安装」"


@pytest.mark.parametrize("status", [403, 404, 500])
def test_probe_non_200_is_unknown_not_uninstalled(monkeypatch, status):
    _install(monkeypatch, packs_status=status)
    sec = _describe()["skill_packs"]

    assert sec["status"] == "unknown"
    assert sec["installed"] is None
    assert "状态未知" in sec["note"]
    assert "尚未安装" not in sec["note"]


def test_unparseable_body_is_unknown_not_uninstalled(monkeypatch):
    _install(monkeypatch, packs_text="<html>gateway error</html>")
    sec = _describe()["skill_packs"]

    assert sec["status"] == "unknown"
    assert sec["installed"] is None
    assert "尚未安装" not in sec["note"]


def test_probe_failure_does_not_break_the_whole_tool(monkeypatch):
    """探针炸了也不该让 `describe_capabilities` 整个失败（模型至少还能看到模块清单）。"""
    _install(monkeypatch, packs_raises=True)
    out = _describe()
    assert out["modules"] and out["tools"]


# ══ 3. _PROBES 不被污染 + import 边界 ═════════════════════════════════

def test_probes_table_is_unchanged():
    """🔴 `_PROBES` 那三条是**模块闸门**探针（200/403 两种确定态）。

    技能包是 **200 + 空列表也正常** 的另一类语义，混进去会让两边都读不懂。
    """
    assert [p[0] for p in mcp_server._PROBES] == ["nl2sql", "crawl", "extraction"]
    assert all("/skill-packs" not in p[3] for p in mcp_server._PROBES)


def test_describe_capabilities_does_not_import_business_modules():
    """🔴 只 `json.loads` 响应文本，绝不 import `skill_packs` / `semantic`。

    破了这条，① 的模块闸门与 ② 的密钥校验会**双双静默失效**。
    """
    tree = ast.parse(SERVER_PY.read_text(encoding="utf-8"))
    mods: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            mods.append(node.module or "")
        elif isinstance(node, ast.Import):
            mods.extend(a.name for a in node.names)
    bad = [m for m in mods if "skill_packs" in m or "semantic" in m]
    assert not bad, f"server.py 引了业务模块：{bad}"
