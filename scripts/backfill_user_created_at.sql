-- ============================================================
-- 回填历史用户的注册时间（created_at）
--
-- 背景：JSON 存储时代（v0.12 之前）创建的老用户没有 created_at 字段，
--       迁移到 MySQL 后为 NULL，前端成员管理显示"注册时间为空"。
--
-- 规则：
--   1. 有审计记录的用户 → 用其最早审计时间作为注册时间的下界（近似）
--   2. 无审计记录的用户 → 用全库最早审计时间近似
--
-- 用法：
--   本地:   mysql -uroot -p octoever_meta < scripts/backfill_user_created_at.sql
--   服务器: docker compose exec -T -e MYSQL_PWD=<root密码> mysql \
--             mysql -uroot octoever_meta < scripts/backfill_user_created_at.sql
--   幂等，可重复执行（只更新 created_at IS NULL 的行）。
-- ============================================================

UPDATE users AS u
LEFT JOIN (
    SELECT user AS uname, MIN(timestamp) AS earliest
    FROM audit_log
    WHERE user IS NOT NULL AND user <> ''
    GROUP BY user
) AS a ON a.uname = u.username
SET u.created_at = COALESCE(
    a.earliest,
    (SELECT MIN(timestamp) FROM audit_log)
)
WHERE u.created_at IS NULL;
