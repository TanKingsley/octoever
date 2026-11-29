"""全库串并挖掘（2026-11-29）：配置归一并落 / 快照三态 / 与台账的合并。

判据集中在四处**会静默错**的地方：

1. 坏 cron 落库 ⇒ 挖掘永远不触发，而界面显示「已启用」（`_normalize` 必须回默认）；
2. 执行身份被后一个保存者覆盖 ⇒ 换一个人的列级权限去看同一批案件，簇长得一样；
3. 快照与台账两源不合并 ⇒ 自动挖出来的候选簇串并屏看不见（用户原话：
   「我开关打开了，但是还是看不到数据」）；
4. 快照降级被当成「挖过、0 组」⇒ 把「没算成」画成「确实没有相似案件」。

⚠️ 只跑本文件：`pytest tests/test_investigation_similarity_mine.py --no-cov`
（覆盖率门 45% 是为全量设的）。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from octoever.entity_graph.similarity_mine import (
    DEFAULT_CRON,
    DEFAULT_RECENT_DAYS,
    _normalize,
    clean_mine,
    get_mine_store,
)
from octoever.utils.entity_graph_run_store import latest_similarity, record
from octoever.utils.similarity_snapshot_store import latest_any, save

TENANT = "t_mine"
CONFIG_KEY = "entity_graph_mine"


@pytest.fixture(autouse=True)
def _seed_tenant():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant

    session = get_meta_session()
    try:
        row = session.query(Tenant).filter(Tenant.tenant_id == TENANT).first()
        if row is None:
            session.add(Tenant(tenant_id=TENANT, name=TENANT, database_url=""))
            session.commit()
    finally:
        session.close()
    _wipe()
    yield
    _wipe()


def _wipe() -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    from octoever.models.utilities import (
        EntityGraphRun,
        EntityGraphSimilaritySnapshot,
    )

    session = get_meta_session()
    try:
        row = session.query(Tenant).filter(Tenant.tenant_id == TENANT).first()
        if row is not None:
            cfg = dict(row.config or {})
            cfg.pop(CONFIG_KEY, None)
            row.config = cfg
        (session.query(EntityGraphRun)
         .filter(EntityGraphRun.tenant_id == TENANT).delete())
        (session.query(EntityGraphSimilaritySnapshot)
         .filter(EntityGraphSimilaritySnapshot.tenant_id == TENANT).delete())
        session.commit()
    finally:
        session.close()


def _write_block(block: dict) -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant

    session = get_meta_session()
    try:
        row = session.query(Tenant).filter(Tenant.tenant_id == TENANT).first()
        cfg = dict(row.config or {})
        cfg[CONFIG_KEY] = block
        row.config = cfg
        session.commit()
    finally:
        session.close()


# ---------------------------------------------------------------- 配置归一


def test_clean_mine_defaults_and_validation():
    assert clean_mine({}) == {
        "enabled": False, "cron": DEFAULT_CRON,
        "recent_days": DEFAULT_RECENT_DAYS,
    }
    assert DEFAULT_RECENT_DAYS == 0, "默认必须是「不限（全库）」"
    with pytest.raises(ValueError):
        clean_mine({"cron": "每天早上"})
    assert clean_mine({"recent_days": 99999})["recent_days"] == 3650
    assert clean_mine({"recent_days": -3})["recent_days"] == 0


def test_stored_bad_cron_falls_back_to_default():
    """🔴 坏 cron 如果原样返回 ⇒ 挖掘永不触发，而界面显示「已启用」（零报错）。"""
    _write_block({"enabled": True, "cron": "not-a-cron"})
    cfg = get_mine_store(TENANT).get(TENANT)
    assert cfg["cron"] == DEFAULT_CRON
    assert cfg["enabled"] is True


def test_normalize_tolerates_garbage_block():
    assert _normalize("oops")["enabled"] is False
    assert _normalize({"recent_days": "x"})["recent_days"] == DEFAULT_RECENT_DAYS


def test_creator_is_the_first_person_who_enables_not_the_first_saver():
    """🔴 先存一份「关着」的配置 ⇒ ⛔ 把身份钉给保存者。

    执行身份决定列级权限 / 行级规则：钉错人 = 用别人的可见范围扫全库，
    而且簇长得一样。只有**打开开关**的那次才落身份。
    """
    store = get_mine_store(TENANT)
    store.save(TENANT, {"enabled": False, "cron": DEFAULT_CRON,
                        "recent_days": 0}, username="alice")
    assert store.get(TENANT)["created_by"] == ""
    store.save(TENANT, {"enabled": True, "cron": DEFAULT_CRON,
                        "recent_days": 0}, username="bob")
    assert store.get(TENANT)["created_by"] == "bob"
    # 后来的人改范围 ⛔ 不能改朝换代
    store.save(TENANT, {"enabled": True, "cron": "0 3 * * *",
                        "recent_days": 7}, username="carol")
    assert store.get(TENANT)["created_by"] == "bob"
    assert store.get(TENANT)["recent_days"] == 7


def test_mark_fired_dedupes_same_minute_and_save_keeps_status():
    store = get_mine_store(TENANT)
    store.save(TENANT, {"enabled": True}, username="bob")
    assert store.mark_fired(TENANT, "202611290200") is True
    assert store.mark_fired(TENANT, "202611290200") is False
    store.finish(TENANT, status="ok", cases=37, clusters=3,
                 run_at="2026-11-29T02:00:05")
    # 保存配置 ⛔ 抹掉调度状态（否则界面每次编辑都变回「没跑过」）
    store.save(TENANT, {"enabled": True, "cron": DEFAULT_CRON,
                        "recent_days": 30}, username="bob")
    cfg = store.get(TENANT)
    assert cfg["last_fired_key"] == "202611290200"
    assert cfg["last_status"] == "ok"
    assert cfg["last_cases"] == 37
    assert cfg["last_clusters"] == 3


# ---------------------------------------------------------------- 两源合并


def _sim_payload(cluster_id: str) -> dict:
    return {"clusters": [{"id": cluster_id, "members": ["1", "2"]}],
            "case_count": 2, "text_mode": "bigram", "params": {"eps": 0.7},
            "degraded": None}


def _run_done(cluster_id: str) -> dict:
    return {"termination": {}, "stats": {}, "steps": [], "similarity": {
        "evaluated": True, "case_count": 2, "text_mode": "bigram",
        "params": {"eps": 0.7}, "degraded": None,
        "clusters": [{"id": cluster_id, "size": 2, "confidence": 0.8,
                      "cohesion": 0.5,
                      "members": [{"case_id": 1}, {"case_id": 2}],
                      "evidence": []}]}}


def test_mined_snapshot_reaches_candidates_when_newer(monkeypatch):
    """🔴 自动挖出来的簇必须能被串并屏读到（这是用户最直接的诉求）。"""
    from octoever.config import settings

    monkeypatch.setattr(settings, "entity_graph_run_retention_days", 0)
    record(tenant_id=TENANT, question="研判里顺带算的", done=_run_done("run-old"),
           created_at=datetime(2026, 11, 29, 1, 0, 0))  # noqa: DTZ001
    save(TENANT, evaluated=True, payload=_sim_payload("mine-new"), case_count=2,
         run_by="bob", trigger="mine", at=datetime(2026, 11, 29, 2, 0, 0))  # noqa: DTZ001
    got = latest_similarity(TENANT)
    assert got["evaluated"] is True
    assert got["source"] == "mine"
    assert got["payload"]["clusters"][0]["id"] == "mine-new"


def test_newer_run_still_wins_over_older_snapshot(monkeypatch):
    """反向也成立：人在研判里刚算的那次比昨天的挖掘新 ⇒ 用运行的那份。"""
    from octoever.config import settings

    monkeypatch.setattr(settings, "entity_graph_run_retention_days", 0)
    save(TENANT, evaluated=True, payload=_sim_payload("mine-old"), case_count=2,
         run_by="bob", trigger="mine", at=datetime(2026, 11, 29, 1, 0, 0))  # noqa: DTZ001
    record(tenant_id=TENANT, question="刚刚的研判", done=_run_done("run-new"),
           created_at=datetime(2026, 11, 29, 2, 0, 0))  # noqa: DTZ001
    got = latest_similarity(TENANT)
    assert got["evaluated"] is True
    assert "source" not in got, "运行台账赢的时候载荷形状与接线前逐字节一致"
    assert got["payload"]["clusters"][0]["id"] == "run-new"


def test_degraded_snapshot_is_not_zero_clusters(monkeypatch):
    """🔴 降级 ≠ 0 组：`evaluated=False` + 原因码，⛔ 不补 payload。"""
    from octoever.config import settings

    monkeypatch.setattr(settings, "entity_graph_run_retention_days", 0)
    save(TENANT, evaluated=False, payload=None, degraded="too_many_cases",
         case_count=0, run_by="bob", trigger="mine",
         at=datetime(2026, 11, 29, 2, 0, 0))  # noqa: DTZ001
    got = latest_similarity(TENANT)
    assert got["evaluated"] is False
    assert got["payload"] is None
    assert got["degraded"] == "too_many_cases"
    assert got["source"] == "mine"


def test_old_good_snapshot_survives_a_newer_failure(monkeypatch):
    """最近一次挖失败，⛔ 把上一次的真候选簇一起抹掉（与台账同一规则）。"""
    from octoever.config import settings

    monkeypatch.setattr(settings, "entity_graph_run_retention_days", 0)
    save(TENANT, evaluated=True, payload=_sim_payload("good"), case_count=2,
         run_by="bob", trigger="mine", at=datetime(2026, 11, 29, 1, 0, 0))  # noqa: DTZ001
    save(TENANT, evaluated=False, payload=None, degraded="table_not_visible",
         run_by="bob", trigger="mine", at=datetime(2026, 11, 29, 2, 0, 0))  # noqa: DTZ001
    got = latest_similarity(TENANT)
    assert got["evaluated"] is True
    assert got["payload"]["clusters"][0]["id"] == "good"
    assert latest_any(TENANT)["evaluated"] is False, "最新那条仍是降级行"


# ---------------------------------------------------------------- 接线形状


def test_mining_is_independent_of_the_per_run_similarity_switch():
    """🔴 挖掘**不是**「跑研判时顺带算」：它不许读研判相似度开关。

    读了就会回到用户抱怨的那条链路：开关打开、但没有研判运行 ⇒ 什么都不发生。
    """
    src = Path("src/octoever/entity_graph/similarity_mine.py").read_text(
        encoding="utf-8")
    assert "similarity_run.switch" not in src
    assert "switch(" not in src, "挖掘用自己的 enabled，⛔ 借研判开关"


def test_routes_expose_get_put_and_run_now():
    src = Path("src/octoever/api/routes_investigation.py").read_text(
        encoding="utf-8")
    assert '@router.get("/similarity/mine"' in src
    assert '@router.put("/similarity/mine"' in src
    assert '@router.post("/similarity/mine/run"' in src
    assert "run_mine_now()" in src


def test_enabling_kicks_the_first_run_immediately():
    """🔴 「关 → 开」必须立刻踢一轮：否则开关打开后界面仍说「从没挖过」，
    用户会以为没生效（用户原话：「怎么还是去研判图谱跑一次」）。"""
    src = Path("src/octoever/api/routes_investigation.py").read_text(
        encoding="utf-8")
    block = src[src.index('@router.put("/similarity/mine"'):src.index(
        '@router.post("/similarity/mine/run"')]
    assert "async def put_similarity_mine" in block, (
        "PUT 不是 async —— 没法在同一循环里 create_task")
    assert "before = store.get(tenant_id)" in block, "没读旧状态，分不清「关→开」"
    assert 'if req.enabled and not before.get("enabled"):' in block, (
        "开开关那次没有立刻扫（要等到 cron 才看到结果）")
    assert 'res.get("started")' in block, (
        "把 run_mine_now 返回的 dict 当布尔（非空 dict 恒真）")


MUTATIONS = [
    ("M1 串并屏只认运行台账、不合并挖掘快照（自动挖出来的簇永远看不见）",
     "src/octoever/utils/entity_graph_run_store.py",
     "        if snap_good is not None and (",
     "        if False and (",
     ("tests/test_investigation_similarity_mine.py::"
     "test_mined_snapshot_reaches_candidates_when_newer")),

    ("M2 挖掘降级行被丢掉 ⇒ 画成「从没挖过」而不是「没算成」",
     "src/octoever/utils/entity_graph_run_store.py",
     ('        snap_bad = snap_any if (snap_any is not None\n'
     '                                and snap_any["evaluated"] is False) else None'),
     ('        snap_bad = None if (snap_any is not None\n'
     '                                and snap_any["evaluated"] is False) else None'),
     ("tests/test_investigation_similarity_mine.py::"
      "test_degraded_snapshot_is_not_zero_clusters")),

    ("M3 后一个保存者覆盖执行身份（换别人的列级权限扫全库）",
     "src/octoever/entity_graph/similarity_mine.py",
     '            if not owner and clean["enabled"]:',
     "            if True:",
     ("tests/test_investigation_similarity_mine.py::"
     "test_creator_is_the_first_person_who_enables_not_the_first_saver")),

    ("M4 库里坏 cron 原样返回（永远不触发，界面仍说已启用）",
     "src/octoever/entity_graph/similarity_mine.py",
     '    out["cron"] = cron if is_valid_cron(cron) else DEFAULT_CRON',
     '    out["cron"] = cron',
     ("tests/test_investigation_similarity_mine.py::"
     "test_stored_bad_cron_falls_back_to_default")),

    ("M5 同一分钟重复触发（多实例相位错开 ⇒ 同分钟挖两遍）",
     "src/octoever/entity_graph/similarity_mine.py",
     ('            if block["last_fired_key"] == fired_key:\n'
     '                return False'),
     ('            if False:\n'
     '                return False'),
     ("tests/test_investigation_similarity_mine.py::"
     "test_mark_fired_dedupes_same_minute_and_save_keeps_status")),

    ("M6 保存配置抹掉调度状态（编辑一次就变回「没跑过」）",
     "src/octoever/entity_graph/similarity_mine.py",
     '                "last_status": old["last_status"],\n',
     "",
     ("tests/test_investigation_similarity_mine.py::"
     "test_mark_fired_dedupes_same_minute_and_save_keeps_status")),

    ("M7 数据范围不夹上限（99999 天原样落库）",
     "src/octoever/entity_graph/similarity_mine.py",
     ("    recent = DEFAULT_RECENT_DAYS if recent is None else max(\n"
     "        0, min(MAX_RECENT_DAYS, recent))"),
     "    recent = DEFAULT_RECENT_DAYS if recent is None else recent",
     ("tests/test_investigation_similarity_mine.py::"
     "test_clean_mine_defaults_and_validation")),

    ("M8 挖掘借研判相似度开关（开关开着但没跑研判 ⇒ 永远不动）",
     "src/octoever/entity_graph/similarity_mine.py",
     "    cfg = get_mine_store(tenant_id).get(tenant_id)",
     ("    from .similarity_run import switch\n"
     "    if not switch(tenant_id):\n"
     '        return {"status": "skipped", "error": "", "cases": 0, "clusters": 0}\n'
     "    cfg = get_mine_store(tenant_id).get(tenant_id)"),
     ("tests/test_investigation_similarity_mine.py::"
     "test_mining_is_independent_of_the_per_run_similarity_switch")),

    ("M9 「立即挖掘」端点没了（只有定时，用户没法马上看到结果）",
     "src/octoever/api/routes_investigation.py",
     '@router.post("/similarity/mine/run", dependencies=_GATE)',
     '@router.post("/similarity/mine/run_disabled", dependencies=_GATE)',
     ("tests/test_investigation_similarity_mine.py::"
     "test_routes_expose_get_put_and_run_now")),

    ("M10 打开开关时不立刻扫（界面一直说「从没挖过」，用户以为没生效）",
     "src/octoever/api/routes_investigation.py",
     '    if req.enabled and not before.get("enabled"):',
     "    if False:",
     ("tests/test_investigation_similarity_mine.py::"
      "test_enabling_kicks_the_first_run_immediately")),
]
