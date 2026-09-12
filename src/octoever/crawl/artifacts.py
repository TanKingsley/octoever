"""爬虫文件输出产物 —— output.mode=file 每跑自动落盘的任务导出文件。

- 产物目录：`crawl_export_dir` 非空 → {dir}/{tenant_id}；空 → {project_root}/data/{tenant_id}/crawl_export；
- 文件名：`{run_id}_{yyyymmdd}.{csv|xlsx}`（run_id 全局唯一，天然不撞）；
- `write_artifact_bytes` 原子写（同目录 .tmp → os.replace），防半截文件被读；
- `cleanup_expired_export` 仿 engine.cleanup_expired_raw 按文件 mtime 过期清理（TTL 日粒度）；
- `remove_run_artifacts` 按 run_id 精确删除（任务删除级联用，与 TTL 无关）。
"""

from __future__ import annotations

import logging
import os
import re
import time
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)


def export_root(tenant_id: str) -> Path:
    """产物根目录（tenant 隔离）。自定义 dir 下也加 {tenant_id} 子目录——调度清理按租户 glob，
    共享目录不隔离会跨租户误删；默认路径本就是 {project_root}/data/{tenant_id}/crawl_export。"""
    base = (settings.crawl_export_dir or "").strip()
    if base:
        p = Path(base) if os.path.isabs(base) else Path(settings.project_root) / base
        return p / tenant_id
    return Path(settings.project_root) / "data" / tenant_id / "crawl_export"


def artifact_path(tenant_id: str, run_id, fmt: str, day: str) -> Path:
    """产物文件路径：{run_id}_{yyyymmdd}.{fmt}。fmt 已白名单（csv/xlsx），调用方负责钳制。"""
    return export_root(tenant_id) / f"{int(run_id)}_{day}.{fmt}"


def resolve_run_artifact(tenant_id: str, run_id, fmt: str) -> Path | None:
    """跨日定位某 run 的既有产物：按 {run_id}_*.{fmt} glob，取最新（mtime）。

    供导出端点「artifact 命中先取」：mode=file 跑完已落盘，导出同格式直接读文件，
    不必再从留存快照 JSON 重新生成。无匹配 → None（调用方走快照生成）。
    """
    root = export_root(tenant_id)
    if not root.exists():
        return None
    best: Path | None = None
    best_mtime = -1.0
    for p in root.glob(f"{int(run_id)}_*.{fmt}"):
        if not p.is_file():
            continue
        try:
            m = p.stat().st_mtime
        except OSError:
            continue
        if m > best_mtime:
            best, best_mtime = p, m
    return best


def write_artifact_bytes(tenant_id: str, run_id, fmt: str, day: str, data: bytes) -> Path:
    """原子写产物：先落 .tmp 再 os.replace，杜绝读方拿到半截文件。返回最终路径。"""
    root = export_root(tenant_id)
    root.mkdir(parents=True, exist_ok=True)
    final = artifact_path(tenant_id, run_id, fmt, day)
    tmp = final.with_name(final.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, final)
    logger.info("[crawl] 文件输出产物已写入: %s (%d bytes)", final, len(data))
    return final


def remove_run_artifacts(tenant_id: str, run_ids) -> int:
    """删除这些 run 的导出产物文件（`{run_id}_*`，含 .tmp），返回删除数。

    任务删除级联用：产物文件名前缀即 run_id（全局唯一，见 artifact_path），天然可按任务精确
    归属 —— 比快照更干净。目录不存在 → 0；单个文件 OSError 只记警告跳过（删任务不该被磁盘
    状态挡住）；无匹配文件也返回 0（mode≠file 的任务本就没有产物）。
    """
    root = export_root(tenant_id)
    if not root.exists():
        return 0
    removed = 0
    for rid in (run_ids or []):
        try:
            key = int(rid)
        except (TypeError, ValueError):
            continue
        for p in root.glob(f"{key}_*"):
            if not p.is_file():
                continue
            try:
                p.unlink()
                removed += 1
            except OSError:
                logger.warning("[crawl] 导出产物删除失败: %s", p, exc_info=True)
    if removed:
        logger.info("[crawl] 任务级联删除导出产物: tenant=%s, files=%d", tenant_id, removed)
    return removed


# ── 附件原件（读侧）──────────────────────────────────────────────────────────
# 写侧在 engine._save_attachment（按 {源}/{日期} 落盘，TTL 走 cleanup_expired_attach 的目录 mtime
# 口径，与 cleanup_expired_raw 同源）；读侧在这里（按租户定位，供导出端点 / persist 把原件打进 zip）。
# 刻意的不对称：**写按源、读按租户** —— 源是采集的单位，租户是定位的单位；两侧共用同一 root，
# 故 root 的求法与 crawl_export_dir 同形，集中在本文件免得两处漂移。
# 附件原件**不随删任务级联**（与原始 HTML 同口径，只吃 TTL）：附件跨 run/跨源共享，
# 按 run 归属会误删别的轮次仍引用的原件，故 remove_run_artifacts 刻意不覆盖这里。
_ATTACH_HASH_RE = re.compile(r"^[0-9a-f]{16}_(.+)$")


def attach_root(tenant_id: str) -> Path:
    """附件原件根目录（tenant 隔离）。与 export_root 同形：自定义 dir 下也加 {tenant_id} 子目录。"""
    base = (settings.crawl_attach_dir or "").strip()
    if base:
        p = Path(base) if os.path.isabs(base) else Path(settings.project_root) / base
        return p / tenant_id
    return Path(settings.project_root) / "data" / tenant_id / "crawl_attach"


def _display_name(filename: str) -> str:
    """落盘名 `{sha1[:16]}_{原名}.{ext}` → 对外显示名（剥哈希前缀）。"""
    m = _ATTACH_HASH_RE.match(filename)
    return m.group(1) if m else filename


def resolve_attachment(tenant_id: str, locator: str) -> tuple[str, bytes] | None:
    """定位符（相对 attach_root）→ `(原文件名, 原件字节)`；**越界 / 不存在 / 读失败一律 None**。

    调用方（导出）据此降级：原件已被 TTL 清理时不报错、表格照常导出，只在 README 记一笔。
    定位符来自落库列的字符串 —— 属于**外部输入**，故必须前置路径逃逸护栏（绝对路径 / `..` /
    normpath 越出 root），不能直接 root/locator 拼。
    """
    loc = (locator or "").strip()
    if not loc:
        return None
    if loc.startswith(("/", "\\")) or ".." in Path(loc).parts:
        return None
    try:
        root = attach_root(tenant_id).resolve()
        p = (root / loc).resolve()
    except OSError:
        return None
    if root not in p.parents:  # normpath 后仍须落在 root 内（resolve 已消解 .. 与符号链接）
        return None
    try:
        data = p.read_bytes()
    except OSError:
        return None
    return _display_name(p.name), data


def attachment_resolver(tenant_id: str):
    """导出侧注入用的解析闭包：`locator -> (名, 字节) | None`。租户只绑一次（每请求/每轮）。"""
    def _resolve(locator: str):
        return resolve_attachment(tenant_id, locator)
    return _resolve


def cleanup_expired_export(tenant_id: str, ttl_days: int = 0) -> int:
    """按 TTL 清理超期导出文件（产物目录下直接平铺，按 mtime 判定）。返回删除数。

    0/负值 = 关闭清理。mtime 口径与 engine.cleanup_expired_raw 一致（目录级按 mtime）。
    """
    if not ttl_days or ttl_days <= 0:
        return 0
    root = export_root(tenant_id)
    if not root.exists():
        return 0
    cutoff = time.time() - max(1, int(ttl_days)) * 86400
    removed = 0
    for p in root.iterdir():
        if not p.is_file() or p.name.endswith(".tmp"):
            continue
        try:
            if p.stat().st_mtime < cutoff:
                p.unlink(missing_ok=True)
                removed += 1
        except Exception:
            continue
    if removed:
        logger.info("[crawl] 导出产物 TTL 清理: tenant=%s, days=%s, deleted=%s", tenant_id, ttl_days, removed)
    return removed
