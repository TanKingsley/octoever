"""
数据迁移：将链任务 / DAG 策略从旧存储迁入 ChainStore。

- 从 extraction_tasks.json 找出含 policy_id 的任务 → chain_tasks.json
- 从 schedule_policies.json 找出 policy_type="task_chain" → chain_policies.json
- 从原文件删除已迁移数据，重新持久化
- 幂等：写入 .chain_migration_done 标记文件，启动时检查
- 迁移前自动备份到 .pre_chain_migration_backup/

用法:
    from octoever.chain.migrate import migrate_extraction_to_chain
    result = migrate_extraction_to_chain("default")
"""

from __future__ import annotations

import json
import logging
import shutil
import time as _time
from pathlib import Path

from ..config import settings
from .store import ChainTask, DAGPolicy, _now

logger = logging.getLogger(__name__)


def migrate_extraction_to_chain(tenant_id: str = "default") -> dict:
    """执行一次性迁移，幂等。

    Returns:
        {"tasks_migrated": N, "policies_migrated": N, "skipped": bool}
    """
    base = Path(settings.project_root) / "data" / tenant_id
    base.mkdir(parents=True, exist_ok=True)

    marker = base / ".chain_migration_done"

    if marker.exists():
        return {"tasks_migrated": 0, "policies_migrated": 0, "skipped": True}

    old_tasks_path = base / "extraction_tasks.json"
    old_policies_path = base / "schedule_policies.json"
    new_tasks_path = base / "chain_tasks.json"
    new_policies_path = base / "chain_policies.json"

    # ── 前置检查：没有待迁移的旧文件，直接跳过 ──
    # 避免把 Docker 数据卷目录（mysql/chroma_server/huggingface 等）误当租户，
    # 也避免在无写权限的目录上创建备份目录导致 Permission denied。
    if not old_tasks_path.exists() and not old_policies_path.exists():
        return {"tasks_migrated": 0, "policies_migrated": 0, "skipped": True}

    # ── 迁移前备份 ──
    backup_dir = base / ".pre_chain_migration_backup"
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = _time.strftime("%Y%m%d_%H%M%S")

    for src_path in [old_tasks_path, old_policies_path]:
        if src_path.exists():
            dst = backup_dir / f"{src_path.name}.{ts}.bak"
            try:
                shutil.copy2(src_path, dst)
            except Exception as e:
                logger.warning(f"[ChainMigration] 备份失败 {src_path.name}: {e}")

    tasks_migrated = 0
    policies_migrated = 0

    # ── 1. 迁移链任务 ──
    if old_tasks_path.exists():
        try:
            all_tasks = json.loads(old_tasks_path.read_text())
            chain_tasks = [t for t in all_tasks if t.get("exec_settings", {}).get("policy_id")]
            normal_tasks = [t for t in all_tasks if not t.get("exec_settings", {}).get("policy_id")]

            if chain_tasks:
                # Consistently set task_type-like info
                chain_data = []
                for t in chain_tasks:
                    ct = {
                        "id": t.get("id", ""),
                        "name": t.get("name", ""),
                        "config_id": t.get("config_id", ""),
                        "model_id": t.get("model_id", ""),
                        "source": t.get("source", {}),
                        "exec_settings": t.get("exec_settings", {}),
                        "status": t.get("status", "pending"),
                        "total_count": t.get("total_count", 0),
                        "success_count": t.get("success_count", 0),
                        "failed_count": t.get("failed_count", 0),
                        "pending_count": t.get("pending_count", 0),
                        "progress_pct": t.get("progress_pct", 0),
                        "started_at": t.get("started_at", ""),
                        "finished_at": t.get("finished_at", ""),
                        "total_duration_ms": t.get("total_duration_ms", 0),
                        "avg_duration_ms": t.get("avg_duration_ms", 0),
                        "model_avg_ms": t.get("model_avg_ms", 0),
                        "error": t.get("error", ""),
                        "logs": t.get("logs", []),
                        "failure_items": t.get("failure_items", []),
                        "cursor": t.get("cursor", {}),
                        "policy_id": t.get("exec_settings", {}).get("policy_id", ""),
                        "schedule_history": t.get("schedule_history", []),
                        "created_at": t.get("created_at", ""),
                        "created_by": t.get("created_by", ""),
                        "actual_concurrency": t.get("actual_concurrency", 0),
                    }
                    chain_data.append(ct)
                    tasks_migrated += 1

                new_tasks_path.write_text(
                    json.dumps(chain_data, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                # Rewrite extraction_tasks.json without chain tasks
                old_tasks_path.write_text(
                    json.dumps(normal_tasks, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                logger.info(f"[ChainMigration] 迁移 {tasks_migrated} 个链任务 → chain_tasks.json")

        except Exception as e:
            logger.error(f"[ChainMigration] 链任务迁移失败: {e}")

    # ── 2. 迁移 DAG 策略 ──
    if old_policies_path.exists():
        try:
            all_policies = json.loads(old_policies_path.read_text())
            dag_policies = [p for p in all_policies if p.get("policy_type") == "task_chain"]
            other_policies = [p for p in all_policies if p.get("policy_type") != "task_chain"]

            if dag_policies:
                dag_data = []
                for p in dag_policies:
                    dp = {
                        "id": p.get("id", ""),
                        "name": p.get("name", ""),
                        "enabled": p.get("enabled", True),
                        "policy_type": "task_chain",
                        "scope_type": p.get("scope_type", "all"),
                        "scope_ids": p.get("scope_ids", []),
                        "config": p.get("config", {}),
                        "sort_order": p.get("sort_order", 0),
                        "version": p.get("version", 1),
                        "created_at": p.get("created_at", ""),
                        "updated_at": p.get("updated_at", ""),
                    }
                    dag_data.append(dp)
                    policies_migrated += 1

                new_policies_path.write_text(
                    json.dumps(dag_data, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                # Rewrite schedule_policies.json without DAG policies
                old_policies_path.write_text(
                    json.dumps(other_policies, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                logger.info(f"[ChainMigration] 迁移 {policies_migrated} 个 DAG 策略 → chain_policies.json")

        except Exception as e:
            logger.error(f"[ChainMigration] DAG 策略迁移失败: {e}")

    # ── 3. 迁移结果文件 ──
    old_results_dir = base / "extraction_results"
    new_results_dir = base / "chain_results"
    new_results_dir.mkdir(parents=True, exist_ok=True)

    if old_results_dir.exists():
        # Tasks that were migrated
        for m in old_results_dir.iterdir():
            if m.suffix != ".json":
                continue
            task_id = m.stem
            # Check if this task was migrated (has policy_id in old tasks)
            # Since we can't easily check, just copy if it exists in chain_tasks
            if new_tasks_path.exists():
                try:
                    chain_data = json.loads(new_tasks_path.read_text())
                    if any(t.get("id") == task_id for t in chain_data):
                        dst = new_results_dir / f"{task_id}.json"
                        if not dst.exists():
                            shutil.copy2(m, dst)
                            logger.info(f"[ChainMigration] 迁移结果文件: {task_id}")
                except Exception:
                    pass

    # ── 4. 写入标记 ──
    marker.write_text(f"migrated_at={_now()}\ntasks={tasks_migrated}\npolicies={policies_migrated}\n")

    logger.info(
        f"[ChainMigration] ✅ 迁移完成: {tasks_migrated} tasks, "
        f"{policies_migrated} policies → chain_*.json"
    )
    return {"tasks_migrated": tasks_migrated, "policies_migrated": policies_migrated, "skipped": False}
