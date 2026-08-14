#!/usr/bin/env bash
# ============================================================
# OctoEver 数据备份工具
#
# 备份两部分：
#   1. data/ 目录（历史、标注、对话、任务链、租户数据、ChromaDB 向量索引、模型缓存）
#   2. MySQL 元数据库 octoever_meta（用户账号、权限、审计、成本记录）
#
# 用法：
#   ./scripts/backup_data.sh                # 备份到 ./backup/ 目录
#   ./scripts/backup_data.sh /custom/path   # 备份到指定目录
#
# 可选环境变量：
#   BACKUP_KEEP_DAYS   保留最近 N 份（默认 14，超出的自动清理）
#   MYSQL_PASSWORD     服务端 MySQL 容器 root 密码（不传则跳过元数据库导出，仅打包 data/）
#
# 建议加到 cron 每日执行，例如（每天凌晨 3 点）：
#   0 3 * * * cd /opt/octoever && ./scripts/backup_data.sh >> /opt/octoever-backup/backup.log 2>&1
# ============================================================
set -euo pipefail

# ---------- DEFAULTS ----------
BACKUP_KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
MYSQL_PASSWORD="${MYSQL_PASSWORD:-}"

# 项目根目录（脚本位于 scripts/ 下，向上两级）
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

# ---------- 工具函数 ----------
die() { echo "❌ $*" >&2; exit 1; }

# ---------- 参数 ----------
BACKUP_DIR="${1:-$PROJECT_ROOT/backup}"
mkdir -p "$BACKUP_DIR"

TS="$(date +%Y%m%d_%H%M%S)"
TARBALL="$BACKUP_DIR/octoever-data-$TS.tar.gz"
MYSQL_DUMP="$BACKUP_DIR/octoever-meta-$TS.sql"

echo "🔄 备份开始: $TS"
echo "   备份目录: $BACKUP_DIR"

# ---------- 1. 打包 data/ 目录 ----------
if [ ! -d "$PROJECT_ROOT/data" ]; then
  echo "⚠️  未找到 $PROJECT_ROOT/data，跳过 data/ 打包"
else
  echo "📦 打包 data/ → $TARBALL ..."
  tar czf "$TARBALL" -C "$PROJECT_ROOT" data
  echo "   ✅ data/ 打包完成: $(du -h "$TARBALL" | cut -f1)"
fi

# ---------- 2. 导出 MySQL 元数据库 ----------
if [ -z "$MYSQL_PASSWORD" ]; then
  echo "⚠️  未设置 MYSQL_PASSWORD，跳过元数据库导出（仅打包了 data/）"
  echo "   如需完整备份元数据库，设置环境变量后重跑，例如："
  echo "     MYSQL_PASSWORD='你的密码' ./scripts/backup_data.sh"
else
  if ! docker compose -f "$PROJECT_ROOT/docker-compose.yml" ps mysql >/dev/null 2>&1; then
    echo "⚠️  mysql 容器未运行，跳过元数据库导出"
  else
    echo "🗄️  导出元数据库 octoever_meta → $MYSQL_DUMP ..."
    docker compose -f "$PROJECT_ROOT/docker-compose.yml" exec -T mysql \
      mysqldump -uroot -p"$MYSQL_PASSWORD" --single-transaction octoever_meta > "$MYSQL_DUMP"
    echo "   ✅ 元数据库导出完成: $(du -h "$MYSQL_DUMP" | cut -f1)"
  fi
fi

# ---------- 3. 清理过期备份 ----------
echo "🧹 清理 $BACKUP_KEEP_DAYS 天前的旧备份..."
find "$BACKUP_DIR" -name "octoever-*.tar.gz" -mtime "+$BACKUP_KEEP_DAYS" -delete 2>/dev/null || true
find "$BACKUP_DIR" -name "octoever-*.sql"    -mtime "+$BACKUP_KEEP_DAYS" -delete 2>/dev/null || true

echo "✅ 备份完成"
ls -lh "$BACKUP_DIR"/octoever-* 2>/dev/null || echo "   （本次未生成任何备份文件）"
