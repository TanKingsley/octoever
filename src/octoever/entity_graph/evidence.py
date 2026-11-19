"""证据包导出：把**一次研判的 `done` 载荷**打成可带走的 zip。

## 为什么不重算

🔴 **包内容必须与屏上口径一致**。`stats` / `graph.counts` / `steps` 一律**照抄载荷**，
程序在这里不重数、不重放、不重新调模型 —— 否则「屏上是 6 点 5 边，包里是别的数」
时，没有任何一处会报错，而这份包是要上会的。

## 脱敏标记（不是脱敏）

包里的实体原始值正是证据本身，改掉一个字就不是同一份证据（语义脱敏还会让
「`6222…` 与 `6222…` 是同一个账户」这种判断失效）。所以本模块**不做内容替换**，
而是在 `manifest.json` 里如实标记「哪些内容未脱敏、为什么」，并把**出口**交给
访问控制与下载审计（`entity_graph.export`）把关。⛔ 别在这里悄悄加一层替换，
那会让 manifest 的这句话变成谎话。

## 无状态

请求体就是 `done` 载荷，服务端**不落库、不缓存**，因此没有「按 request_id 回查导出」
这条路 —— 要再导一次，前端把同一份载荷再发一次即可。
"""

from __future__ import annotations

import csv
import hashlib
import io
import zipfile
from datetime import UTC, datetime
from typing import Any

from .serde import dumps

__all__ = [
    "FORMAT",
    "FORMAT_VERSION",
    "MAX_PAYLOAD_BYTES",
    "build_zip",
    "export_filename",
    "validate_payload",
]

FORMAT = "octoever.entity-graph.evidence"
#: v2（E3）：`steps.csv` 增一列 `intent` —— 负证据要在包里能对回「当时想查什么」。
#: v3（2026-11-19）：manifest 增 `steps_complete` / `steps_missing_reason` ——
#: 回放卡（刷新/切线程后）只有图 + 统计 + 摘要，没有逐步明细，也能导出，但**必须**
#: 在包里声明「缺步骤」；⛔ 不能发一份空 `steps` 让它看起来像"一步都没跑"。
FORMAT_VERSION = 3
#: 请求体上限（原始 JSON 字节数）。一份完整载荷的实测量级是几十 KB；
#: 8 MB 留足余量，同时挡住「把大查询结果反复塞进来」这种把导出当搬运通道的用法。
MAX_PAYLOAD_BYTES = 8 * 1024 * 1024

#: `steps.csv` 的列。**固定顺序**：下游按列名读，不按位置读；
#: 但顺序固定能让两份包用 diff 比较。
_STEP_COLUMNS = (
    "step_id", "state", "gate", "code", "purpose", "intent", "sql",
    "row_count", "elapsed_ms", "llm_ms", "advanced", "advances_depth",
)

_REQUIRED = ("termination", "stats", "graph", "steps")


class PayloadError(ValueError):
    """载荷不合契约。路由把它翻成 400/413，⛔ 别当成 500。"""


def validate_payload(payload: Any) -> dict:
    """校验并返回载荷本身（**不改写**）。

    🔴 只验「形状」不验「内容」：`stats` 与 `graph.counts` 是否对得上**不在这里判** ——
    那是产出侧的事；导出若擅自纠正，包与屏就不一致了。
    """
    if not isinstance(payload, dict):
        raise PayloadError("请求体必须是一个 JSON 对象（研判 done 载荷）")
    missing = [k for k in _REQUIRED if k not in payload]
    if missing:
        raise PayloadError(f"载荷缺少字段：{'、'.join(missing)}")
    if not isinstance(payload["graph"], dict):
        raise PayloadError("payload.graph 必须是对象")
    if not isinstance(payload["steps"], list):
        raise PayloadError("payload.steps 必须是数组")
    # 🔴 缺步骤的包只有**显式声明**这一条路（`steps_missing: true`）：
    #    形状上 `steps: []` 与"真的没跑过任何一步"一模一样，导出侧分不出来 ——
    #    所以这个键只验类型，⛔ 不从 `len(steps) == 0` 反推（那会把一次合法的
    #    「一步没跑」的完整包误标成残缺）。
    if "steps_missing" in payload and not isinstance(payload["steps_missing"], bool):
        raise PayloadError("payload.steps_missing 必须是布尔值")
    if not isinstance(payload["stats"], dict):
        raise PayloadError("payload.stats 必须是对象")
    try:
        raw = dumps(payload)
    except (TypeError, ValueError) as e:
        raise PayloadError(f"载荷无法序列化为 JSON：{e}") from e
    if len(raw.encode("utf-8")) > MAX_PAYLOAD_BYTES:
        raise PayloadError(
            f"载荷超过 {MAX_PAYLOAD_BYTES // (1024 * 1024)} MB 上限，"
            f"请减少一次导出的步数/行数")
    return payload


def export_filename(now: datetime | None = None) -> str:
    """`entity-graph-evidence-YYYYmmdd_HHMM.zip`（纯 ASCII，避免 Content-Disposition 转义）。"""
    ts = (now or datetime.now(UTC)).strftime("%Y%m%d_%H%M")
    return f"entity-graph-evidence-{ts}.zip"


def _csv_bytes(steps: list[dict]) -> bytes:
    """一行一步。单元格里的逗号/换行/引号由 `csv` 自己转义（模型写的 purpose 可能带换行）。"""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(_STEP_COLUMNS)
    for s in steps:
        row = dict(s) if isinstance(s, dict) else {}
        w.writerow([
            row.get("step_id", ""), row.get("state", ""), row.get("gate", ""),
            row.get("code", ""), row.get("purpose", ""), row.get("intent", ""),
            row.get("sql", ""),
            row.get("row_count", ""), row.get("elapsed_ms", ""), row.get("llm_ms", ""),
            row.get("advanced", ""), row.get("advances_depth", ""),
        ])
    # BOM：Excel 直接双击打开时中文表头不乱码（与查询结果导出同一口径）。
    return buf.getvalue().encode("utf-8-sig")


def _brief_text(payload: dict) -> str:
    brief = payload.get("brief")
    if isinstance(brief, str) and brief.strip():
        return brief
    # 🔴 载荷里没有摘要时**如实写没有**，⛔ 不在这里补一份「看着差不多」的摘要 ——
    #    凭空的摘要比没有摘要更危险（它会看起来像模型说过的话）。
    return ("# 研判图谱 · 取证摘要\n\n"
            "（本次载荷未携带取证摘要：`brief` 为空。图谱与步骤见同包其余文件。）\n")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_zip(payload: dict, *, exported_by: str = "", tenant_id: str = "",
              now: datetime | None = None) -> tuple[str, bytes]:
    """把 `done` 载荷打成 zip，返回 `(文件名, 字节)`。

    包内四个文件固定：
    - `brief.md`      取证摘要（照抄 `payload["brief"]`，没有就如实说明）
    - `graph.json`    结果图（`payload["graph"]` 原样 + 一层 meta）
    - `steps.csv`     逐步状态 / 用途 / SQL / 行数
    - `manifest.json` 格式版本、导出人、时间、终止原因、**照抄的** stats、脱敏标记、
                      每个文件的 sha256 与字节数（便于接收方逐字节核对）
    """
    validate_payload(payload)
    moment = now or datetime.now(UTC)
    graph = payload["graph"]
    steps = payload["steps"]
    stats = payload["stats"]
    termination = payload.get("termination") or {}
    # 🔴 只认显式声明（见 `validate_payload` 那段）：`steps` 空 ≠ 缺步骤。
    steps_missing = bool(payload.get("steps_missing"))

    graph_doc = {
        "meta": {
            "format": FORMAT,
            "format_version": FORMAT_VERSION,
            "termination": termination,
            "stats": stats,
            "counts": graph.get("counts"),
            "truncated": graph.get("truncated"),
        },
        "graph": graph,
    }
    files: dict[str, bytes] = {
        "brief.md": _brief_text(payload).encode("utf-8"),
        "graph.json": dumps(graph_doc, indent=2).encode("utf-8"),
        "steps.csv": _csv_bytes(steps),
    }
    scope = payload.get("scope") if isinstance(payload.get("scope"), dict) else None
    manifest = {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "exported_at": moment.isoformat(timespec="seconds"),
        "exported_by": exported_by or "",
        "tenant_id": tenant_id or "",
        # 🔴 照抄载荷，绝不重算（见模块头「为什么不重算」）。
        "termination": termination,
        "stats": stats,
        "counts": graph.get("counts"),
        "truncated": graph.get("truncated"),
        "step_count": len(steps),
        # 🔴 回放卡导出：`steps` 是空的，但**发生过几步**只有 `stats.steps_used` 知道。
        #    ⛔ 别只留 `step_count: 0` —— 那读起来像"一步都没跑"，而 stats 可能写着 5；
        #    这两个数是两个真值源，谁也不能覆盖谁，所以缺步骤必须单独标出来。
        "steps_complete": not steps_missing,
        "steps_missing_reason": (
            "这是刷新/切换线程后从落库记录导出的包：服务端只落了步数"
            f"（stats.steps_used={stats.get('steps_used')}），没有逐步明细"
            "（`agent_turns.graphs` 不存 SQL 与行数）。完整的步骤表请在"
            "「研判图谱」页重跑后导出。"
        ) if steps_missing else "",
        "scope": scope,
        # 脱敏「标记」而不是脱敏：内容与屏上一致是有意为之。
        "masking": {
            "applied": [],
            "not_applied": ["graph.json", "steps.csv", "brief.md"],
            "reason": "证据包必须与屏上口径一致：替换任何值都会让它不再是同一份证据。"
                      "敏感数据由下载审计与访问控制把关。",
        },
        "files": [
            {"name": name, "bytes": len(data), "sha256": _sha256(data)}
            for name, data in files.items()
        ],
    }
    files["manifest.json"] = dumps(
        manifest, indent=2).encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return export_filename(moment), buf.getvalue()
