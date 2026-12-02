"""全库挖掘进度：运行/结束三态与百分比（纯内存，不连库）。"""
from __future__ import annotations

from octoever.utils import mine_progress as P


def test_progress_lifecycle_and_percent() -> None:
    tenant = "t_progress"
    assert P.get(tenant) is None
    P.start(tenant, trigger="manual")
    assert P.get(tenant)["running"] is True
    P.update(tenant, phase="action", message="动作指纹抽取",
             current=5, total=20)
    state = P.get(tenant)
    assert state["phase"] == "action" and state["percent"] == 25
    assert state["current"] == 5 and state["total"] == 20
    P.finish(tenant, status="ok", current=20, total=20)
    done = P.get(tenant)
    assert done["running"] is False and done["status"] == "ok"
    assert done["percent"] == 100 and done["finished_at"]


def test_update_without_start_is_noop_and_zero_total_safe() -> None:
    P.update("t_missing", phase="x", current=1, total=2)
    assert P.get("t_missing") is None
    P.start("t_zero")
    P.update("t_zero", current=1, total=0)
    assert P.get("t_zero")["percent"] is None
