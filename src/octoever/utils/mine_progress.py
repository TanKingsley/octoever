"""全库串并挖掘的**运行进度**（进程内，只读展示）。

## 为什么放进程内

进度是秒级刷新的运行态，不是审计：⛔ 每 1% 写一次 `Tenant.config`。
⚠️ 多 worker 部署时各进程各有一份；读取方可能看到「没有进度」，此时前端
回落到「上次结果 / 正在跑」的静态文案，⛔ 把缺失画成 0%。

## 三态

- `None`：本进程从没跑过；
- `running=True`：正在跑，带 phase/current/total；
- `running=False`：上一次已结束（保留 status/error，直到下次 start 覆盖）。
"""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Any

__all__ = ["finish", "get", "start", "update"]

_LOCK = threading.Lock()
_STATE: dict[str, dict[str, Any]] = {}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")  # noqa: DTZ005


def start(tenant_id: str, *, trigger: str = "manual") -> None:
    with _LOCK:
        _STATE[str(tenant_id)] = {
            "running": True,
            "phase": "starting",
            "message": "准备中",
            "current": 0,
            "total": None,
            "percent": None,
            "started_at": _now(),
            "updated_at": _now(),
            "finished_at": "",
            "status": "",
            "error": "",
            "trigger": str(trigger or ""),
        }


def update(tenant_id: str, *, phase: str = "", message: str = "",
           current: int | None = None, total: int | None = None) -> None:
    key = str(tenant_id)
    with _LOCK:
        state = _STATE.get(key)
        if state is None:
            return
        if phase:
            state["phase"] = str(phase)[:32]
        if message:
            state["message"] = str(message)[:160]
        if current is not None:
            state["current"] = max(0, int(current))
        if total is not None:
            state["total"] = max(0, int(total))
        cur, tot = state.get("current"), state.get("total")
        if total == 0:
            # 0 / 0 = **已知总数为 0 或阶段没有可靠逐项进度** ⇒ 前端走不确定态，
            # ⛔ 画成 0% 或沿用上一阶段的 100%。
            state["percent"] = None
        elif isinstance(cur, int) and isinstance(tot, int) and tot > 0:
            state["percent"] = max(0, min(100, round(cur * 100 / tot)))
        state["updated_at"] = _now()


def finish(tenant_id: str, *, status: str, error: str = "",
           current: int | None = None, total: int | None = None) -> None:
    key = str(tenant_id)
    with _LOCK:
        state = _STATE.get(key)
        if state is None:
            return
        state["running"] = False
        state["phase"] = "done" if status == "ok" else "failed"
        state["message"] = "已完成" if status == "ok" else "未跑成"
        state["status"] = str(status or "")[:16]
        state["error"] = str(error or "")[:300]
        state["finished_at"] = _now()
        state["updated_at"] = state["finished_at"]
        if current is not None:
            state["current"] = max(0, int(current))
        if total is not None:
            state["total"] = max(0, int(total))
        if status == "ok":
            state["percent"] = 100


def get(tenant_id: str) -> dict[str, Any] | None:
    with _LOCK:
        state = _STATE.get(str(tenant_id))
        return dict(state) if state is not None else None
