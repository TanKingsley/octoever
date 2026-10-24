"""P1-3 数据源心跳 —— 探测 / 状态落库 / 告警去重。

三条口径（与 `utils/datasource_heartbeat.py` 的 docstring 同源）：

1. 🔴 **探测不经过查询执行链路** —— 心跳的 `SELECT 1` 会把慢查询的 P50 拉下来。
   这条在结构上由「`probe()` 自己建短连接」保证，用例钉的是它**能独立跑通**。
2. 🔴 **失败才告警，且当天只发一次**；`_send_patrol_alert` 没真发出去（没配渠道/规则停用）
   ⇒ **不写去重键**，下一轮还能补发 —— 否则管理员当天配好渠道却收不到。
3. 🔴 **数据源心跳不是爬虫**：消息标题前缀来自 `PATROL_KINDS[...].prefix`，
   数据源那条是空串（`【数据源连接异常】`），其余三条仍是 `【爬虫…】`。
"""

from __future__ import annotations

import asyncio

import pytest

from octoever.alerts.patrol import PATROL_KINDS
from octoever.config import settings
from octoever.models.base import get_meta_session
from octoever.models.core import Tenant
from octoever.utils import datasource_heartbeat as hb
from octoever.utils.datasource_store import get_datasource_store

TENANT = "hb_tenant"


@pytest.fixture(autouse=True)
def _reset_alert_store():
    """🔴 `AlertStore` 是**进程内单例 + 内存镜像**，元库每个用例都会清空。

    不清理的话镜像里留着上一条用例的规则（库里的行已经没了）⇒ `update_rule` 找不到行、
    静默不动镜像，下一条用例读到的是**上一条用例的渠道**（本文件就是这么红过一次）。
    """
    from octoever.alerts import store as _astore

    _astore._stores.clear()
    yield
    _astore._stores.clear()


@pytest.fixture(autouse=True)
def _tenant():
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=TENANT, name=TENANT, database_url=""))
        session.commit()
    finally:
        session.close()


def _sqlite_item(tmp_path, name="ok"):
    path = tmp_path / f"{name}.db"
    return {"id": f"ds_hb_{name}", "name": name, "db_type": "sqlite",
            "host": "", "port": "", "user": "", "pass": "", "db_name": str(path)}


# ---- 探测 ----

def test_探测成功_真连一个_sqlite(tmp_path):
    h = hb.probe(_sqlite_item(tmp_path))
    assert h["ok"] is True
    assert h["error"] == ""
    assert h["latency_ms"] >= 0
    assert h["checked_at"].endswith("+00:00"), "必须是带时区的 UTC，别写本地裸时间"


def test_探测失败不抛_返回_ok_false(tmp_path):
    item = _sqlite_item(tmp_path)
    item["db_name"] = str(tmp_path / "no_such_dir" / "x.db")  # 父目录不存在 ⇒ 打不开
    h = hb.probe(item)
    assert h["ok"] is False
    assert h["error"]


def test_连接串不完整时给出人话而不是空错误():
    """⚠️ 不能只看拼好的 URL：`compose_db_url({})` 兜底成 `sqlite:///data/dev.db`，
    拿它判空永远不空 ⇒ 一条空记录会去探本机开发库然后报「连接正常」。"""
    h = hb.probe({})
    assert h["ok"] is False
    assert "连接串不完整" in h["error"]


# ---- 状态落库 ----

def test_心跳状态落库且编辑数据源不会抹掉它(tmp_path):
    store = get_datasource_store()
    item = store.create(TENANT, {"name": "库A", "db_type": "sqlite",
                                 "db_name": str(tmp_path / "a.db")})
    assert item is not None
    assert store.set_health(TENANT, item["id"], {
        "ok": False, "checked_at": "2026-10-24T00:00:00+00:00",
        "latency_ms": 12, "error": "boom",
    }) is True

    got = store.get(TENANT, item["id"])
    assert got["health"]["ok"] is False and got["health"]["error"] == "boom"

    # 🔴 用户改个名字不能把心跳结果抹掉（`update()` 只动白名单里的连接字段）
    store.update(TENANT, item["id"], {"name": "库A-改名"})
    again = store.get(TENANT, item["id"])
    assert again["name"] == "库A-改名"
    assert again["health"]["ok"] is False


def test_set_health_对不存在的数据源返回_False():
    assert get_datasource_store().set_health(TENANT, "ds_nope", {"ok": True}) is False


# ---- 一轮巡检 ----

def _run_once(monkeypatch, probe_result, sent_results):
    from octoever import background as bg
    from octoever import tenant as _tenant_mod

    calls: list[tuple] = []

    class _Reg:
        def iter_active(self):
            return [TENANT]

    monkeypatch.setattr(_tenant_mod, "get_tenant_registry", lambda: _Reg())
    monkeypatch.setattr(hb, "probe", lambda item: dict(probe_result, checked_at="t0"))
    sent_iter = iter(sent_results)

    async def fake_send(kind, tid, message):
        calls.append((kind, tid, message))
        return next(sent_iter)

    monkeypatch.setattr(bg, "_send_patrol_alert", fake_send)
    asyncio.run(bg._datasource_heartbeat_once())
    return calls


def test_健康时不告警但落状态(monkeypatch, tmp_path):
    from octoever.utils.settings_store import ledger_key

    store = get_datasource_store()
    item = store.create(TENANT, {"name": "好库", "db_type": "sqlite",
                                 "db_name": str(tmp_path / "good.db")})
    calls = _run_once(monkeypatch, {"ok": True, "latency_ms": 3, "error": ""}, [])
    assert calls == []
    assert store.get(TENANT, item["id"])["health"]["ok"] is True
    from octoever.utils.settings_store import is_marked
    assert not is_marked(ledger_key(f"datasource_down:{item['id']}", TENANT, "2026-10-24"))


def test_失败当天只告警一次(monkeypatch, tmp_path):
    store = get_datasource_store()
    item = store.create(TENANT, {"name": "坏库", "db_type": "sqlite",
                                 "db_name": str(tmp_path / "bad.db")})
    bad = {"ok": False, "latency_ms": 5, "error": "连接被拒绝"}
    calls = _run_once(monkeypatch, bad, [True])
    assert len(calls) == 1 and calls[0][0] == "datasource"
    assert "坏库" in calls[0][2] and "连接被拒绝" in calls[0][2]
    # 第二轮：账本已置位 ⇒ 不再打扰（备着一次发送许可，没有去重时就会真发出去 ⇒ 断言红）
    calls2 = _run_once(monkeypatch, bad, [True])
    assert calls2 == []


def test_没发出去不置位账本_下一轮还能补发(monkeypatch, tmp_path):
    """规则停用 / 没配渠道 ⇒ 发送返 False。若这时也置位，管理员当天补好渠道会**收不到**。"""
    get_datasource_store().create(TENANT, {"name": "坏库2", "db_type": "sqlite",
                                           "db_name": str(tmp_path / "bad2.db")})
    bad = {"ok": False, "latency_ms": 5, "error": "超时"}
    assert len(_run_once(monkeypatch, bad, [False])) == 1
    assert len(_run_once(monkeypatch, bad, [True])) == 1, "上一轮没发成功，这一轮必须再试"


# ---- kind 表 / 目标屏 / 标题前缀 ----

def test_数据源巡检是租户级的第4种_kind():
    spec = PATROL_KINDS["datasource"]
    assert spec.tenant_level is True, "每个空间连自己的库 —— 平台级会把 A 空间的库挂了发进 B 空间的群"
    assert spec.rule_id == "datasource_down"
    assert spec.prefix == "", "它不是爬虫巡检"
    assert PATROL_KINDS["quota"].prefix == "爬虫", "其余三条的标题必须逐字节不变"


def test_数据源告警标题不带爬虫二字(monkeypatch):
    from octoever.alerts import senders
    from octoever.alerts.store import get_alert_store
    from octoever import background as bg

    seen: list[str] = []

    async def fake_deliver(store, channels, message, **kw):
        seen.append(message)
        return []

    monkeypatch.setattr(senders, "deliver_alert", fake_deliver)
    store = get_alert_store(TENANT)
    rule = store.ensure_patrol_rule("datasource")
    store.update_rule(rule.id, {"channels": ["email"]})

    asyncio.run(bg._send_patrol_alert("datasource", TENANT, "库 A 连不上"))
    assert seen and "爬虫" not in seen[0]
    assert "【数据源连接异常】" in seen[0]


def test_目标屏遍历_kind_表_不写死元组(monkeypatch):
    """加一条巡检就必须在「为什么发给我」这一屏上有一行 —— 写死元组正是这个文件成立的理由。"""
    from octoever.api.routes_alerts import _patrol_targets
    from octoever.alerts.store import get_alert_store

    monkeypatch.setattr(settings, "crawl_patrol_channels", "webhook")
    store = get_alert_store(TENANT)
    rule = store.ensure_patrol_rule("datasource")
    store.update_rule(rule.id, {"channels": ["webhook"]})
    rows = _patrol_targets(store, "webhook")
    assert "datasource" in [r["event"] for r in rows]


# 变异清单（`scripts/mutate.py` 只跑「判据自带 MUTATIONS」的文件）。
MUTATIONS = [
    ("H1 发送没成功也置位账本（当天补好渠道也收不到）",
     "src/octoever/background.py",
     "            if sent:\n                mark(key)",
     "            mark(key)",
     "tests/test_datasource_heartbeat.py::test_没发出去不置位账本_下一轮还能补发"),

    ("H2 去掉当日去重（每 15 分钟一条，第二天就没人看）",
     "src/octoever/background.py",
     '            key = ledger_key(f"datasource_down:{ds_id}", tenant_id, today)\n'
     "            if is_marked(key):\n                continue",
     '            key = ledger_key(f"datasource_down:{ds_id}", tenant_id, today)\n'
     "            if False:\n                continue",
     "tests/test_datasource_heartbeat.py::test_失败当天只告警一次"),

    ("H3 标题前缀写死「爬虫」（数据源告警被读成采集模块的）",
     "src/octoever/background.py",
     '            store, channels, f"【{spec.prefix}{rule_name}】\\n{message}",',
     '            store, channels, f"【爬虫{rule_name}】\\n{message}",',
     "tests/test_datasource_heartbeat.py::test_数据源告警标题不带爬虫二字"),

    ("H4 探测结果不落库（界面永远看不到状态）",
     "src/octoever/background.py",
     "                store.set_health(tenant_id, ds_id, health)",
     "                pass",
     "tests/test_datasource_heartbeat.py::test_健康时不告警但落状态"),

    ("H5 健康也告警（运维每天收到一堆『一切正常』）",
     "src/octoever/background.py",
     '            if health.get("ok"):\n                continue',
     '            if False:\n                continue',
     "tests/test_datasource_heartbeat.py::test_健康时不告警但落状态"),

    ("H6 目标屏写死三个 kind（新巡检在屏上不存在）",
     "src/octoever/api/routes_alerts.py",
     "    for kind in PATROL_KINDS:",
     '    for kind in ("quota", "mcp_quota", "disk"):',
     "tests/test_datasource_heartbeat.py::test_目标屏遍历_kind_表_不写死元组"),

    ("H7 探测异常当成成功（坏库显示『连接正常』）",
     "src/octoever/utils/datasource_heartbeat.py",
     '        err = f"{type(e).__name__}: {e}"',
     '        ok, err = True, ""',
     "tests/test_datasource_heartbeat.py::test_探测失败不抛_返回_ok_false"),

    ("H8 只判拼好的 URL（空记录去探本机开发库，报『连接正常』）",
     "src/octoever/utils/datasource_heartbeat.py",
     '        if not db_type or not (item.get("db_name") or "").strip():',
     "        if False:",
     "tests/test_datasource_heartbeat.py::test_连接串不完整时给出人话而不是空错误"),
]
