"""
用户数据迁移脚本 —— 补齐新字段（幂等，重复执行安全）。

在 FastAPI lifespan 启动时自动调用，确保旧用户数据兼容新 User dataclass 字段。
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)

# User v2 新增字段及默认值
_NEW_FIELDS = {
    "nickname": "",       # 默认用 username 填充
    "email": "",
    "avatar": "",
    "created_at": "",     # 填充为当前时间
    "last_login_at": "",
    "token_version": 1,
    "totp_secret": "",
    "totp_enabled": False,
}


def migrate_users(tenant_id: str = "default") -> int:
    """迁移指定租户的 users.json，补齐新字段。返回修改的用户数。"""
    file_path = settings.project_root / "data" / tenant_id / "users.json"
    if not file_path.exists():
        logger.info(f"[migrate] 租户 '{tenant_id}' 无 users.json，跳过")
        return 0

    import json
    from ..utils.atomic_write import atomic_write_json

    try:
        raw = json.loads(file_path.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning(f"[migrate] 读取 {file_path} 失败: {e}")
        return 0

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
    changed = 0

    for u in raw:
        if not isinstance(u, dict):
            continue
        # 多租户迁移：补齐 tenant_ids 字段
        if "tenant_ids" not in u or not u["tenant_ids"]:
            u["tenant_ids"] = [u.get("tenant_id", "default")]
            changed += 1
        for field, default in _NEW_FIELDS.items():
            if field not in u:
                if field == "nickname":
                    u[field] = u.get("username", "")
                elif field == "created_at":
                    u[field] = now
                else:
                    u[field] = default
                changed += 1

    if changed > 0:
        atomic_write_json(file_path, raw)
        logger.info(f"[migrate] {file_path.name} 迁移完成：{len(raw)} 用户，{changed} 个字段补齐")

    return changed


def migrate_all_tenants() -> dict[str, int]:
    """扫描 data/ 下所有位置并迁移（含根级 users.json + 租户子目录）。"""
    data_dir = settings.project_root / "data"
    if not data_dir.exists():
        return {}

    results = {}

    # 1. 迁移根级 users.json（非租户模式兼容）
    root_file = data_dir / "users.json"
    if root_file.exists():
        n = _migrate_file(root_file)
        if n > 0:
            results["(root)"] = n

    # 2. 遍历所有租户子目录
    for d in sorted(data_dir.iterdir()):
        if d.is_dir() and (d / "users.json").exists():
            n = migrate_users(d.name)
            if n > 0:
                results[d.name] = n

    return results


def _migrate_file(file_path: Path) -> int:
    """迁移单个 users.json 文件并补齐新字段。"""
    import json
    from ..utils.atomic_write import atomic_write_json

    try:
        raw = json.loads(file_path.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning(f"[migrate] 读取 {file_path} 失败: {e}")
        return 0

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
    changed = 0

    for u in raw:
        if not isinstance(u, dict):
            continue
        # 多租户迁移：补齐 tenant_ids 字段
        if "tenant_ids" not in u or not u["tenant_ids"]:
            u["tenant_ids"] = [u.get("tenant_id", "default")]
            changed += 1
        for field, default in _NEW_FIELDS.items():
            if field not in u:
                if field == "nickname":
                    u[field] = u.get("username", "")
                elif field == "created_at":
                    u[field] = now
                else:
                    u[field] = default
                changed += 1

    if changed > 0:
        atomic_write_json(file_path, raw)
        logger.info(f"[migrate] {file_path.name} 迁移完成：{len(raw)} 用户，{changed} 个字段补齐")

    return changed
