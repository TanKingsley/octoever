#!/usr/bin/env bash
# ============================================================
# OctoEver 业务库迁移工具
#
# 把「本地 MySQL 里的业务库」迁移到「服务端 Docker 的 MySQL 容器」里。
# 本质是 mysqldump 导出 + docker compose 导入，帮你省掉手敲一堆命令。
#
# 三种模式：
#   dump   本地导出：  ./scripts/migrate_business_db.sh dump <源库名> [输出文件.sql]
#   load   服务端导入：./scripts/migrate_business_db.sh load <目标库名> <dump文件.sql>
#   push   一键迁移：  ./scripts/migrate_business_db.sh push <源库名> <目标库名>
#
# 连接信息通过环境变量传入（可在脚本顶部 DEFAULTS 区改默认值）：
#   SRC_MYSQL_HOST / SRC_MYSQL_PORT / SRC_MYSQL_USER / SRC_MYSQL_PASSWORD   # 本地源库
#   DST_MYSQL_PASSWORD                                                      # 服务端 MySQL 容器 root 密码
#   SSH_HOST / SSH_USER / REMOTE_DIR                                        # push 模式用：服务器连接 + compose 项目路径
#
# 说明：密码通过 MYSQL_PWD 环境变量传递，不写进命令行，避免泄露到进程列表。
# ============================================================
set -euo pipefail

# ---------- DEFAULTS（按你的环境改这里） ----------
SRC_MYSQL_HOST="${SRC_MYSQL_HOST:-127.0.0.1}"
SRC_MYSQL_PORT="${SRC_MYSQL_PORT:-3306}"
SRC_MYSQL_USER="${SRC_MYSQL_USER:-root}"
SRC_MYSQL_PASSWORD="${SRC_MYSQL_PASSWORD:-}"

DST_MYSQL_PASSWORD="${DST_MYSQL_PASSWORD:-}"

# push 模式：服务器 SSH 连接 + compose 项目目录
SSH_HOST="${SSH_HOST:-}"
SSH_USER="${SSH_USER:-root}"
REMOTE_DIR="${REMOTE_DIR:-/opt/octoever}"

# ---------- 工具函数 ----------
die() { echo "❌ $*" >&2; exit 1; }

usage() {
  awk 'NR>1 { if ($0 ~ /^set -euo/) exit; sub(/^# ?/, ""); print }' "$0"
  exit 0
}

# ---------- 子命令 ----------
cmd="${1:-}"
case "$cmd" in
  dump)
    src_db="${2:-}"; out_file="${3:-${src_db}_$(date +%Y%m%d_%H%M%S).sql}"
    [ -n "$src_db" ] || die "用法: $0 dump <源库名> [输出文件.sql]"
    [ -n "$SRC_MYSQL_PASSWORD" ] || die "请先设置 SRC_MYSQL_PASSWORD（本地 MySQL 密码）"
    echo "📦 导出本地库 [$src_db] → $out_file"
    MYSQL_PWD="$SRC_MYSQL_PASSWORD" mysqldump \
      -h"$SRC_MYSQL_HOST" -P"$SRC_MYSQL_PORT" -u"$SRC_MYSQL_USER" \
      --single-transaction --routines --triggers --events \
      --default-character-set=utf8mb4 --set-gtid-purged=OFF \
      "$src_db" > "$out_file"
    echo "✅ 导出完成: $out_file ($(du -h "$out_file" | cut -f1))"
    echo "   下一步: 把文件传到服务器 → scp $out_file $SSH_USER@$SSH_HOST:$REMOTE_DIR/"
    ;;

  load)
    dst_db="${2:-}"; dump_file="${3:-}"
    [ -n "$dst_db" ] && [ -n "$dump_file" ] || die "用法: $0 load <目标库名> <dump文件.sql>"
    [ -f "$dump_file" ] || die "找不到文件: $dump_file"
    [ -n "$DST_MYSQL_PASSWORD" ] || die "请先设置 DST_MYSQL_PASSWORD（服务端 MySQL 容器 root 密码）"
    [ -f docker-compose.yml ] || die "请在 compose 项目根目录（有 docker-compose.yml 的地方）执行 load"
    echo "📥 导入 [$dump_file] → 目标库 [$dst_db]"
    # ① 建库（幂等）
    docker compose exec -T -e MYSQL_PWD="$DST_MYSQL_PASSWORD" mysql \
      mysql -uroot -e "CREATE DATABASE IF NOT EXISTS \`$dst_db\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
    # ② 导入数据
    docker compose exec -T -e MYSQL_PWD="$DST_MYSQL_PASSWORD" mysql \
      mysql -uroot "$dst_db" < "$dump_file"
    echo "✅ 导入完成，库 [$dst_db] 已就绪"
    ;;

  push)
    src_db="${2:-}"; dst_db="${3:-$src_db}"
    [ -n "$src_db" ] || die "用法: $0 push <源库名> [目标库名]"
    [ -n "$SSH_HOST" ] || die "请先设置 SSH_HOST（服务器 IP）"
    [ -n "$SRC_MYSQL_PASSWORD" ] || die "请先设置 SRC_MYSQL_PASSWORD"
    [ -n "$DST_MYSQL_PASSWORD" ] || die "请先设置 DST_MYSQL_PASSWORD"
    tmp="/tmp/${src_db}_$(date +%Y%m%d_%H%M%S).sql"

    echo "🚀 一键迁移 [$src_db] → $SSH_HOST 的 MySQL 容器 [$dst_db]"
    echo "   ① 本地导出..."
    MYSQL_PWD="$SRC_MYSQL_PASSWORD" mysqldump \
      -h"$SRC_MYSQL_HOST" -P"$SRC_MYSQL_PORT" -u"$SRC_MYSQL_USER" \
      --single-transaction --routines --triggers --events \
      --default-character-set=utf8mb4 --set-gtid-purged=OFF \
      "$src_db" > "$tmp"

    echo "   ② 上传到服务器..."
    scp "$tmp" "$SSH_USER@$SSH_HOST:$tmp"

    echo "   ③ 服务器端导入..."
    ssh "$SSH_USER@$SSH_HOST" "cd $REMOTE_DIR && \
      docker compose exec -T -e MYSQL_PWD='$DST_MYSQL_PASSWORD' mysql mysql -uroot \
        -e \"CREATE DATABASE IF NOT EXISTS \`$dst_db\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;\" && \
      docker compose exec -T -e MYSQL_PWD='$DST_MYSQL_PASSWORD' mysql mysql -uroot '$dst_db'" < "$tmp"

    rm -f "$tmp"
    ssh "$SSH_USER@$SSH_HOST" "rm -f $tmp"
    echo "✅ 迁移完成"
    ;;

  -h|--help|help|"")
    usage
    ;;

  *)
    die "未知子命令: $cmd（可用: dump / load / push，或用 --help 查看帮助）"
    ;;
esac
