"""外部服务的**检测回执**（🆕 2026-09-30）—— 让「外部工具」屏的状态胶囊
在刷新页面 / 换个管理员 / 换台机器之后**还在**。

翻案记录：2026-09-30 那批（PRD §8 第 ⑦ 条）拍的是「用**会话态**，后端不存它」；
用户当天翻案（原话「状态胶囊没有持久化啊，还是需要持久化吧」）⇒ 本模块。
定的是**两件事**：① 存哪 = 进程内记忆（不是配置行）；② 多久算过期 = 24h 后降级成灰字。

## 🔴 为什么是「进程内」而不是写进配置行（这是纪律，不是图省事）

`probe` 的响应里有 `stdio.args` —— **argv 里可能有 token**，`loader._probe_transport_info`
的 docstring 与 `admin/mcp_ext_routes.py` 的审计注释都逐字写了「**绝不**记它们」。
回执要能重建探针那句话，就必须带上同一份 argv ⇒ 它**只能待在和 `/probe` 响应同一个
生命周期里**：

- **不落盘**（重启即忘）、**不进审计**、**不进 `GET` 以外的任何出口**；
- 暴露面 = `/probe` 响应本身（同一个端点、同一道 `_require_super_admin`）。
  写进配置行则相反：那个列**会被导出**（服务级导出 `servers/export` 连 `tools` 都带），
  等于把 argv 从"点一次看一次"变成"长期躺在库里"。

⚠️ 别用它做"把配置离线化"的底座 —— 它只存**判决与回执**，⛔ 不存 `tools` 清单
（那是**发现结果**，有它自己的 TTL 通道；见 `loader.status` 与「可用能力」屏那条
「'没显示' = 读的时机」）。

## 为什么必须有「指纹」

前端探的是**当前草稿**（含还没保存的改动）⇒ 不比对的话，「改了地址 / 换了 token、
还没保存、点过一次检测」会留下一条对**旧配置**说的「连接正常」，而它看起来和一个
真的回执**完全一样**。所以每条回执记下**探测那一刻连接面的哈希**，`GET` 时与
**库里那份**比对，不符就不下发。

由此得到的两条行为（有意，别当成 bug 改掉）：

| 动作 | 刷新之后 |
|---|---|
| 改完 → 检测 → **保存**（最常见那条路） | 还在 ✅（存的就是新草稿的 fp，保存后库里那份正是它） |
| 检测但**没保存** | 回「未检测」—— 回执说的是**库里那份**，而库里那份没被测过 |

## 与 `breaker.py` 的两处关键差别（照抄会写错）

1. **用 `time.time()`（墙钟），⛔ 不是 `time.monotonic()`** —— 回执要发给前端显示
   「昨天 14:20」，而 `monotonic` **没有绝对时刻**（它的原点随进程启动变）⇒ 前端只能
   自己瞎算。代价是系统时钟被往后调会让结果显示为过期，这是**有意**选的（显示优先）。
2. **过期不删**：`breaker` 的冷却到期就该重新放行（丢的是"提前恢复"）；回执过期只是
   "这句话不该再当结论"，那个**时刻**本身仍是给管理员的信息（"上次是什么时候看的"）
   ⇒ 保留条目、只翻一个 `stale` 旗。

⚠️ 线程安全同 `breaker.py`（模块级 dict + `threading.Lock`）。
内存是 **O(服务数)**：键是 `server_id`，每条服务最多一条回执（新检测覆盖旧的），
被删掉的服务由 `PUT` 收口（`retain`）。
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time

logger = logging.getLogger(__name__)

#: 回执的有效期（秒）。超过 ⇒ `for_api` 把它标成 `stale`，前端画中性档
#: （「⏱ 上次检测 …」），⛔ 不再显示绿 / 红。
TTL = 24 * 3600

#: `server_id -> {"fp", "at", "ok", "error", "transport", "stdio", "tool_count"}`
_state: dict[str, dict] = {}
_lock = threading.Lock()


def _transport(server: dict) -> str:
    """复用 `loader._transport_of`（**只在读路径上**，`loader` 不 import 本模块 ⇒ 无环）。

    本地再写一份判据的漂移形态：探针按 A 判、`GET` 按 B 判 ⇒ 一条 stdio 服务的回执
    永远对不上（表现为"检测过、刷新就没了"，且**没有任何报错**）。
    """
    from .loader import _transport_of

    return _transport_of(server)


def _secrets(server: dict) -> dict:
    """这次连接**真正会带出去**的那张凭据表（http = `headers` / stdio = `env`）。

    ⚠️ 只取与本条传输对应的那一张：`_norm_server` 会把另一张补成空表，但
    `/probe` 的草稿是**前端直接发上来的**（新服务没走归一）—— 两边都读"同一张"才等价。
    """
    m = server.get("env") if _transport(server) == "stdio" else server.get("headers")
    if not isinstance(m, dict):
        return {}
    return {str(k): ("" if v is None else str(v)) for k, v in m.items()}


def fingerprint(server: dict) -> str:
    """连接面的哈希（16 位十六进制）。**⛔ 不下发、不入审计、不落盘。**

    吃进去的只有「连哪儿 + 用什么凭据」，**刻意不吃** `tools` / `data_egress` /
    `enabled` / `skills`：那些改了并不改变"连不连得上"，把它们混进来只会让
    管理员改一个出境口径就看见胶囊退回「未检测」（一句**假的**"要重新检测"）。

    归一化与 `config_store._norm_server` **同口径**（stdio 侧 `strip`、`args` 只留字符串，
    http 侧 `url` 按原样）—— 两边差一个字符就是"永远对不上"。
    """
    if _transport(server) == "stdio":
        args = server.get("args")
        cwd = server.get("cwd")
        cmd = server.get("command")
        face = {
            "t": "stdio",
            "command": cmd.strip() if isinstance(cmd, str) else "",
            "args": [a for a in (args if isinstance(args, list) else []) if isinstance(a, str)],
            "cwd": cwd.strip() if isinstance(cwd, str) else "",
            "sec": sorted(_secrets(server).items()),
        }
    else:
        url = server.get("url")
        face = {
            "t": "http",
            "url": url if isinstance(url, str) else "",
            "sec": sorted(_secrets(server).items()),
        }
    blob = json.dumps(face, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def record(server: dict, result: dict) -> None:
    """记下**这一次**检测的回执。`server` = 探针实际用的那份（已 hydrate 的草稿）。

    ⚠️ 只从 `result` 里取**四个出口都有**的键（`ok` / `error` / `transport` / `stdio`
    见 `loader.probe`）—— `tools` 只取**个数**（清单本身是发现结果，见模块 docstring）。
    """
    sid = server.get("id")
    if not isinstance(sid, str) or not sid.strip():
        return
    ok = result.get("ok") is True
    entry = {
        "fp": fingerprint(server),
        "at": time.time(),
        "ok": ok,
        "error": "" if ok else str(result.get("error") or ""),
        "transport": result.get("transport") or "http",
        "stdio": result.get("stdio") if isinstance(result.get("stdio"), dict) else None,
        "tool_count": len(result.get("tools") or []),
    }
    with _lock:
        _state[sid.strip()] = entry


def for_api(servers) -> dict[str, dict]:
    """按 `server_id` 下发**与库里那份对得上**的回执。

    `servers` 必须是 **`load_config(decrypt=True)["servers"]`**：指纹两侧都要吃**真实**
    凭据（草稿侧 `_hydrate_draft` 已经补成真值），拿掩码算出来的哈希是**另一把尺子**，
    对不上且**静默**。

    ⛔ 别在这里按 `enabled` 过滤：停用一个服务不该抹掉它上次的检测结果 ——
    管理员停用前想看的恰恰是"它到底通不通"。
    """
    ts = time.time()
    with _lock:
        snapshot = {k: dict(v) for k, v in _state.items()}
    out: dict[str, dict] = {}
    for s in servers or []:
        if not isinstance(s, dict):
            continue
        sid = s.get("id")
        entry = snapshot.get(sid) if isinstance(sid, str) else None
        if not entry:
            continue
        if entry.get("fp") != fingerprint(s):
            continue                    # 库里那份**不是**被测过的那份 ⇒ 回执不成立
        out[sid] = {
            "ok": entry.get("ok") is True,
            "at": entry.get("at") or 0,
            "stale": (ts - (entry.get("at") or 0)) > TTL,
            "error": entry.get("error") or "",
            "transport": entry.get("transport") or "http",
            "stdio": entry.get("stdio"),
            "tool_count": int(entry.get("tool_count") or 0),
        }
    return out


def retain(server_ids) -> None:
    """只留这些服务 id 的回执（`PUT` 之后调用，回收被删服务的条目）。

    ⚠️ **不是为了正确性**：被删服务的回执本来就下发不了（`for_api` 按库里那份遍历）。
    这里纯粹是别让一个长跑行程攒下无限个死键 —— 所以它**绝不能**因为它以为的
    "改了就清空"被误用：改了连接面的服务**必须**留着旧回执，否则"改完 → 检测 →
    保存"这条最常见的路上，`GET` 会在保存的瞬间把刚记下的那条抹掉。
    """
    keep = {x for x in (server_ids or []) if isinstance(x, str)}
    with _lock:
        for sid in [k for k in _state if k not in keep]:
            _state.pop(sid, None)


def reset() -> None:
    """清空（测试用；生产路径没有调用方）。"""
    with _lock:
        _state.clear()
