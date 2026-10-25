"""任务级血缘（批 1-2）—— 「这张表的数据从哪来、到哪去」。

📐 设计稿：`docs/archive/platform-capability-batch1-design.md` §2。

四条红线（改动前先读）：

1. 🔴 **只在真正写出成功后记边**。请求失败、被拦截、目标表没建成，都不许留边 ——
   与「心跳真发出才置位账本」同一条纪律，否则图里会长出根本不存在的链路。
2. 🔴 **v1 不做 SQL 解析**。从 SQL 文本推断 source→target 误报率高，污染一次就没人再信这张图。
3. 🔴 **边不做物理删除**：上游消失时标 `stale`，历史链路本身就是要保留的信息。
4. 🔴 **写入失败不得阻断落库**，但必须计数（`lineage_write_fail_total`）——
   fail-soft 不等于静默。

引用格式：`crawl:<source_id>` / `asset:<datasource_id>:<db>.<table>` / `file:<file_id>`。
`asset:` 的部分由 `asset_ref()` 生成，**必须**和资产台账用同一套写法，否则图 join 不上。
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime

from sqlalchemy import or_

from ..models.base import get_meta_session
from ..models.catalog import DataAsset, DataLineageEdge
from .asset_catalog import asset_db_key, asset_ref

logger = logging.getLogger(__name__)

#: 边类型白名单
EDGE_KINDS = ("crawl_landing", "extraction", "manual")

#: 遍历深度上限（BFS 在应用层做，⛔ 不用递归 CTE：老 MySQL / SQLite 支持不一致）
MAX_DEPTH = 5
#: 单层最多取多少条边 —— 超过就截断并如实说 truncated
MAX_EDGES = 500

#: 写失败计数。fail-soft 不等于静默：没有任何计数时，"到底写没写"只能猜。
try:  # pragma: no cover —— 依赖缺失降级 no-op
    from prometheus_client import Counter

    _WRITE_FAIL = Counter(
        "lineage_write_fail_total",
        "血缘边写入失败次数（fail-soft：失败不阻断落库）",
        ["stage"],
    )
except Exception:  # pragma: no cover
    _WRITE_FAIL = None


def count_fail(stage: str) -> None:
    if _WRITE_FAIL is not None:
        try:
            _WRITE_FAIL.labels(stage=stage).inc()
        except Exception:  # pragma: no cover
            pass


def crawl_ref(source_id: str) -> str:
    return f"crawl:{source_id}"


def file_ref(file_id: str) -> str:
    return f"file:{file_id}"


def datasource_asset_ref(tenant_id: str, datasource_id: str, table_name: str) -> str:
    """`asset:` 引用 —— 台账口径（单库类型 `db_name` 为空串），与目录页逐字一致。"""
    db_name, db_type = "", ""
    try:
        from ..utils.datasource_store import get_datasource_store

        item = get_datasource_store().get(tenant_id, datasource_id) if datasource_id else None
        if item:
            db_name = (item.get("db_name") or "").strip()
            db_type = (item.get("db_type") or "").strip().lower()
    except Exception as e:  # noqa: BLE001 查不到数据源 ⇒ 按空间默认库记账，⛔ 不是失败
        logger.debug("血缘：读取数据源 %s 失败（按默认库记账）: %s", datasource_id, e)
    return asset_ref(datasource_id, asset_db_key(db_type, db_name), table_name)


# ---------------------------------------------------------------- 写

#: 拼身份字符串的分隔符。⛔ 别用 `:` 或 `|` —— `from_ref` 自己就带 `:`
#: （`crawl:` / `asset:`），任一分隔符撞上正文都会让两组不同身份算出同一个键。
_KEY_SEP = "\x1f"


def lineage_ref_key(tenant_id: str, edge_kind: str, from_ref: str,
                    to_ref: str, task_id: str) -> str:
    """边的身份哈希 —— 唯一索引 `ux_data_lineage_identity` 建在它上面。

    🔴 **为什么不直接对五列建唯一索引**：MySQL/utf8mb4 下那两个 VARCHAR(512)
    加起来就 4096 字节，超过 InnoDB 的 3072 上限（`ERROR 1071`），索引建不出来；
    而 SQLite 不限制 ⇒ 测试全绿、线上静默缺索引。定长哈希在两种库上都成立。

    ⚠️ 这份算法有**两处代码**：这里（写入口 + `models/utilities.py` 的兜底回填都
    调它）和迁移 `d2e3f4a5b6c8` 里那份**冻结副本**。改了这里而不动迁移 ⇒ 存量行
    回填出的键与新增行对不上 ⇒ 唯一索引形同虚设、同一身份落两行。
    判据：`tests/test_alembic_lineage_ref_key_migration.py::test_live_algorithm_matches_frozen_copy`。
    """
    raw = _KEY_SEP.join([
        (tenant_id or "").strip(), (edge_kind or "").strip(),
        (from_ref or "").strip(), (to_ref or "").strip(), (task_id or "").strip(),
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def record_edge(tenant_id: str, edge_kind: str, from_ref: str, to_ref: str, *,
                task_id: str = "", run_id: str = "", column_map: dict | None = None) -> bool:
    """记一条边。唯一键 `(tenant, kind, from, to, task)` 命中时只刷新时间。

    ⛔ 调用点必须是"落库已经成功"之后；失败由调用方兜（见 `safe_record_edge`）。
    """
    if edge_kind not in EDGE_KINDS:
        raise ValueError(f"非法边类型: {edge_kind}（可选: {', '.join(EDGE_KINDS)}）")
    from_ref = (from_ref or "").strip()
    to_ref = (to_ref or "").strip()
    if not from_ref or not to_ref:
        raise ValueError("血缘边两端都不能为空")
    task_id = (task_id or "").strip()
    run_id = (run_id or "").strip()
    ref_key = lineage_ref_key(tenant_id, edge_kind, from_ref, to_ref, task_id)

    now = datetime.now()
    session = get_meta_session()
    try:
        row = (session.query(DataLineageEdge)
               .filter_by(tenant_id=tenant_id, edge_kind=edge_kind,
                          from_ref=from_ref, to_ref=to_ref, task_id=task_id)
               .one_or_none())
        if row is None:
            session.add(DataLineageEdge(
                id=uuid.uuid4().hex,
                tenant_id=tenant_id,
                edge_kind=edge_kind,
                from_ref=from_ref,
                to_ref=to_ref,
                task_id=task_id,
                ref_key=ref_key,
                run_id=run_id,
                column_map=json.dumps(column_map, ensure_ascii=False) if column_map else "",
                status="active",
                created_at=now,
                updated_at=now,
            ))
        else:
            # 顺手治好回填前的旧行（ref_key 为空 ⇒ 唯一索引管不住它）
            row.ref_key = ref_key
            row.run_id = run_id or row.run_id
            row.updated_at = now
            # 再次声明 = 这条链路又被验证了一次 ⇒ 从 stale 回到 active
            row.status = "active"
        session.commit()
        return True
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def safe_record_edge(tenant_id: str, edge_kind: str, from_ref: str, to_ref: str, *,
                     task_id: str = "", run_id: str = "", stage: str = "write") -> bool:
    """写边**永不让落库失败**：异常 → 计数 + 日志 → 返回 False。"""
    try:
        return record_edge(tenant_id, edge_kind, from_ref, to_ref,
                           task_id=task_id, run_id=run_id)
    except Exception as e:  # noqa: BLE001
        count_fail(stage)
        logger.warning("血缘边写入失败 %s -> %s: %s: %s",
                       from_ref, to_ref, type(e).__name__, str(e)[:200])
        return False


def mark_stale_for_missing_assets(tenant_id: str, datasource_id: str | None = None) -> int:
    """把 `status=missing` 的资产相关边标 `stale`（🔴 只改状态，⛔ 不删行）。

    由「同步资产」在标完 missing 之后调用。返回被标记的边数。
    """
    session = get_meta_session()
    try:
        assets = (session.query(DataAsset)
                  .filter(DataAsset.tenant_id == tenant_id, DataAsset.status == "missing"))
        if datasource_id is not None:
            assets = assets.filter(DataAsset.datasource_id == datasource_id)
        refs = {asset_ref(a.datasource_id, a.db_name, a.table_name) for a in assets.all()}
        if not refs:
            return 0
        rows = (session.query(DataLineageEdge)
                .filter(DataLineageEdge.tenant_id == tenant_id,
                        DataLineageEdge.status == "active",
                        or_(DataLineageEdge.from_ref.in_(refs),
                            DataLineageEdge.to_ref.in_(refs)))
                .all())
        now = datetime.now()
        for row in rows:
            row.status = "stale"
            row.updated_at = now
        session.commit()
        return len(rows)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# ---------------------------------------------------------------- 读


def _to_edge_dict(row: DataLineageEdge) -> dict:
    return {
        "id": row.id,
        "edge_kind": row.edge_kind,
        "from_ref": row.from_ref,
        "to_ref": row.to_ref,
        "task_id": row.task_id,
        "run_id": row.run_id,
        "status": row.status,
        "updated_at": row.updated_at.isoformat(timespec="seconds") if row.updated_at else "",
    }


def lineage_graph(tenant_id: str, asset_id: str, *,
                  direction: str = "up", depth: int = 3) -> dict | None:
    """从某个资产出发的上下游图（应用层 BFS，深度上限 `MAX_DEPTH`）。

    `direction`：`up` = 数据从哪来（沿 `to_ref` 回溯）· `down` = 流向哪（沿 `from_ref` 前进）。
    返回 `None` = 资产不存在（调用方据此 404）。
    """
    from .asset_catalog import get_asset

    asset = get_asset(tenant_id, asset_id)
    if asset is None:
        return None

    if direction not in ("up", "down"):
        raise ValueError("direction 只能是 up / down")
    depth = max(1, min(int(depth or 3), MAX_DEPTH))

    start = asset["ref"]
    nodes: dict[str, dict] = {start: {"ref": start, "depth": 0, "asset": asset}}
    edges: dict[str, dict] = {}
    frontier = [start]
    visited = {start}
    truncated = False

    session = get_meta_session()
    try:
        for level in range(1, depth + 1):
            if not frontier:
                break
            key = DataLineageEdge.to_ref if direction == "up" else DataLineageEdge.from_ref
            rows = (session.query(DataLineageEdge)
                    .filter(DataLineageEdge.tenant_id == tenant_id,
                            key.in_(frontier))
                    .limit(MAX_EDGES + 1).all())
            if len(rows) > MAX_EDGES:
                rows = rows[:MAX_EDGES]
                truncated = True
            next_frontier = []
            for row in rows:
                edges[row.id] = {**_to_edge_dict(row), "depth": level}
                # up = 沿上游走 ⇒ 下一个节点是 `from_ref`；down 反之
                ref = getattr(row, "from_ref" if direction == "up" else "to_ref")
                if ref in visited:
                    continue
                visited.add(ref)
                nodes[ref] = {"ref": ref, "depth": level, "asset": None}
                next_frontier.append(ref)
            frontier = next_frontier
            if len(rows) >= MAX_EDGES:
                truncated = True
    finally:
        session.close()

    # 非资产节点尽量补上台账信息（一次查询，只查本图里出现的）
    missing = [ref for ref, n in nodes.items() if n["asset"] is None and _is_asset(ref)]
    if missing:
        try:
            from ..models.base import get_meta_session as _sess

            s = _sess()
            try:
                rows = (s.query(DataAsset)
                        .filter(DataAsset.tenant_id == tenant_id,
                                DataAsset.table_name.in_(
                                    {ref.rsplit(".", 1)[-1] for ref in missing}))
                        .all())
                by_ref = {asset_ref(r.datasource_id, r.db_name, r.table_name): r
                          for r in rows}
                from .asset_catalog import _to_dict

                for ref in missing:
                    if ref in by_ref:
                        nodes[ref]["asset"] = _to_dict(by_ref[ref])
            finally:
                s.close()
        except Exception as e:  # noqa: BLE001 补详情失败不影响图本身
            logger.debug("血缘：节点台账补全失败: %s", e)

    return {"root": start, "direction": direction, "depth": depth,
            "nodes": sorted(nodes.values(), key=lambda n: (n["depth"], n["ref"])),
            "edges": sorted(edges.values(), key=lambda e: (e["depth"], e["id"])),
            "truncated": truncated}


def _is_asset(ref: str) -> bool:
    return ref.startswith("asset:")


# ---------------------------------------------------------------- 影响面（删除/停用前的决策点）

#: `asset:<ds_id>:<db>.<table>` 前缀里的引用种类（与 `asset_ref()` 同源）
_ASSET_PREFIX = "asset:"


def asset_owner_of(ref: str) -> str:
    """`asset:<ds_id>:<db>.<table>` → `<ds_id>`；非 `asset:` 引用 → 空串。

    ⚠️ 空串有两种来源，**必须区分**：`asset:space:...`（空间生成库，`datasource_id` 为空）
       与 `crawl:` / `file:`（根本不归属数据源）。前者要进影响面口径，后者不进 ——
       所以调用方先看 `_is_asset()`，再取这里的结果。
    """
    if not _is_asset(ref):
        return ""
    parts = ref.split(":", 2)
    return parts[1] if len(parts) == 3 else ""


def lineage_impact(tenant_id: str) -> dict:
    """按数据源聚合血缘影响面 —— **「这个库能不能删/停」当场该看的那个数**。

    这是血缘 v1 唯一的**决策点**（在此之前血缘只"能查"，没有任何地方因它改变一个动作）。
    入口两处，都在前端：
      · 数据源管理 → 删除按钮武装态（`:2943`）显示「下游 N 条边」
      · 资产详情 → 状态改「停用」时自动展开下游（`:3978`）

    返回 `by_datasource[<ds_id>]`：
      `out_edges` / `out_tables` —— 该库的表**作为上游**被消费（删了断下游）
      `in_edges` / `in_tables`  —— 有作业**往里写**（删了断生产）
      `tasks` / `stale`          —— 涉及的作业数 / 其中已失效的边数

    ⚠️ 口径：只统计**两端里属于数据源的那一侧**；一条边两端同属一个库（库内派生）时，
       两侧都计、但 `stale` 只计一次。
    ⚠️ 实现是"把本租户的边拉回应用层解析"。边数级 ≈ 成功作业数，当前量级够用；
       真到万级时改成前缀查询（`from_ref LIKE 'asset:<id>:%'`），接口形状不用变。
    """
    stats: dict[str, dict] = {}

    def _b(ds_id: str) -> dict:
        return stats.setdefault(ds_id, {
            "out_edges": 0, "out_tables": set(),
            "in_edges": 0, "in_tables": set(),
            "tasks": set(), "stale": 0,
        })

    session = get_meta_session()
    try:
        rows = (session.query(DataLineageEdge.id, DataLineageEdge.from_ref,
                              DataLineageEdge.to_ref, DataLineageEdge.task_id,
                              DataLineageEdge.status)
                .filter(DataLineageEdge.tenant_id == tenant_id,
                        or_(DataLineageEdge.from_ref.like(_ASSET_PREFIX + "%"),
                            DataLineageEdge.to_ref.like(_ASSET_PREFIX + "%")))
                .all())
    finally:
        session.close()

    for edge_id, from_ref, to_ref, task_id, status in rows:
        src = asset_owner_of(from_ref)
        dst = asset_owner_of(to_ref)
        sides = []
        if src:
            b = _b(src)
            b["out_edges"] += 1
            b["out_tables"].add(to_ref)
            sides.append(b)
        if dst:
            b = _b(dst)
            b["in_edges"] += 1
            b["in_tables"].add(from_ref)
            if src != dst:
                sides.append(b)
        for b in sides:
            if task_id:
                b["tasks"].add(task_id)
            if status == "stale":
                b["stale"] += 1

    return {
        "by_datasource": {
            ds: {
                "out_edges": b["out_edges"], "out_tables": len(b["out_tables"]),
                "in_edges": b["in_edges"], "in_tables": len(b["in_tables"]),
                "tasks": len(b["tasks"]), "stale": b["stale"],
            }
            for ds, b in stats.items()
        },
        "scanned_edges": len(rows),
    }
