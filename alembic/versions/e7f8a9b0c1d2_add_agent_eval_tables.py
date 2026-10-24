"""效果评估（批 12）：建 agent_eval_sets / _cases / _runs / _items 四张表

📐 权威稿：`docs/archive/agent-effect-evaluation-design.md`（§3.1 / §4.2 定形状）。

## 🔴🔴 为什么另立四张表，⛔ 绝不进 `agent_turns`

`agent_turns` 是**线上统计的分母**（`agent/stats.py:155-170`）。回放样本混进去，
完成率 / 分桶 / 覆盖率 / 按空间**全部口径被污染**；且回放是**成批**产出的
（`MAX_CASES 20 × 2 组 × R 次`），足以**淹没**真实流量（本机真实数据只有 133 条）。

⚠️ **别改成「给 `agent_turns` 加一列 `origin` 再过滤」**：那会让**每一个既有读方**
（stats / TTL / 会话 JOIN / `_turn_dict`）都必须记得加 `WHERE origin='live'`，
**漏一处就是静默污染**，而"漏没漏"没有任何闸门能查。独立表是**结构性**的，
过滤是**纪律性**的 —— 本仓一贯选前者。

**第二条独立成立的理由是 TTL**：`agent_turns` 在 30 天保留口径内
（`agent/retention.py` 第 ③ 条），而评估集是**长期资产** ⇒ 被清理等于评估体系归零。
🔴 **本迁移建的四张表全部不入 TTL**，与 `agent_tasks` 同款（`retention.py:35` 的先例）；
日后要清理必须**单独定口径**。

## 🔴 幂等守卫：`ensure_agent_eval_tables` 可能已经建过

运行期 `init_meta_db()` **无条件**跑那条兜底腿（「重启了新代码但没跑迁移」是常态），
那时这次 upgrade 必须**静默跳过**，否则 `op.create_table` 直接撞 "table already exists"。
⇒ **逐表**守卫（不是整批一个 `return`）：四张表之间**没有外键**，
所以不存在"父表在、子表不在"之外的半成品形状，但仍按表各自判，
让"手动删过一张表"的库也能被这次迁移补回来。

⚠️ **没有 FK / 没有 CASCADE**，理由与 `models/agent.py` 顶部**逐字相同**：
`ensure_*` 兜底是逐表 `__table__.create`，父表不存在时 MySQL 上 FK 直接报错；
且 SQLite 默认 `PRAGMA foreign_keys=OFF` ⇒ 依赖级联的用例是**空用例**。

MySQL / SQLite 均可跑。

Revision ID: e7f8a9b0c1d2
Revises: d2e3f4a5b6c7
Create Date: 2026-10-04 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e7f8a9b0c1d2'
down_revision: Union[str, Sequence[str], None] = 'd2e3f4a5b6c7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SET = "agent_eval_sets"
_CASE = "agent_eval_cases"
_RUN = "agent_eval_runs"
_ITEM = "agent_eval_items"

# 🔴 索引名**逐字**取自模型的 `index=True` / `__table_args__`：
# 兜底腿走 `__table__.create`（自动建同名索引），这条腿手工建 ⇒ 两条腿必须同构。
_IDX = {
    _SET: ["ix_agent_eval_sets_tenant_id",
           "ix_agent_eval_sets_tenant_created"],
    _CASE: ["ix_agent_eval_cases_tenant_id",
            "ix_agent_eval_cases_set_id",
            "ix_agent_eval_cases_set_seq"],
    _RUN: ["ix_agent_eval_runs_set_id",
           "ix_agent_eval_runs_tenant_id",
           "ix_agent_eval_runs_status",
           "ix_agent_eval_runs_set_created"],
    _ITEM: ["ix_agent_eval_items_run_id",
            "ix_agent_eval_items_tenant_id",
            "ix_agent_eval_items_case_id",
            "ix_agent_eval_items_run_case_rep"],
}

_MYSQL_KW = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _index_names(table: str) -> set:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def _create_index(table: str, name: str, cols: list) -> None:
    """幂等建索引。⚠️ 表已存在但索引缺（早期版本建的）时这条腿要能补上。"""
    if name in _index_names(table):
        return
    op.create_index(name, table, cols)


def upgrade() -> None:
    if not _has_table(_SET):
        op.create_table(
            _SET,
            sa.Column("id", sa.String(12), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("note", sa.Text()),
            sa.Column("created_by", sa.String(64)),
            sa.Column("created_at", sa.DateTime()),
            **_MYSQL_KW,
        )
    _create_index(_SET, "ix_agent_eval_sets_tenant_id", ["tenant_id"])
    _create_index(_SET, "ix_agent_eval_sets_tenant_created",
                  ["tenant_id", "created_at"])

    if not _has_table(_CASE):
        op.create_table(
            _CASE,
            sa.Column("id", sa.String(12), primary_key=True),
            # ⚠️ `tenant_id` 冗余（能从 `set_id` 推出）—— 留着让**每条查询都能直接按租户
            # 过滤**，⛔ 不必先 JOIN 一遍父集。🔴 代价：必须与父集始终一致，
            # 写入由同一处赋值（⛔ 别让调用方各填各的）。
            sa.Column("tenant_id", sa.String(64), nullable=False),
            sa.Column("set_id", sa.String(12), nullable=False),
            # 🔴 排序的**唯一**依据（`created_at` 是秒级，同秒并列顺序不确定，
            # 而用例顺序决定配对样本的对应关系，见设计稿 §5.3）。
            sa.Column("seq", sa.Integer(), nullable=False),
            sa.Column("question", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime()),
            **_MYSQL_KW,
        )
    _create_index(_CASE, "ix_agent_eval_cases_tenant_id", ["tenant_id"])
    _create_index(_CASE, "ix_agent_eval_cases_set_id", ["set_id"])
    _create_index(_CASE, "ix_agent_eval_cases_set_seq", ["set_id", "seq"])

    if not _has_table(_RUN):
        op.create_table(
            _RUN,
            sa.Column("id", sa.String(12), primary_key=True),
            sa.Column("set_id", sa.String(12), nullable=False),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            # 🔴 执行身份。回放**没有 HTTP 请求** ⇒ 没有 `Job` 那个鉴权时刻
            # （`agent/runner.py:119-122`）⇒ 身份存进这里，⛔ 不执行时去读。
            sa.Column("username", sa.String(64)),
            sa.Column("label", sa.String(128)),
            # 🔴 **配置快照 = 对照组的定义**（设计稿 §4.3）。必须落库，
            # ⛔ 不读"此刻的配置"：那是读时解析 ⇒ 改一次勾选就给过去的回放编造归因。
            sa.Column("config_snapshot", sa.JSON()),
            # R 次重复。v1 恒为 1，列照留（加列要三腿同构，⛔ 别等到要用时再改 schema）。
            sa.Column("repeat", sa.Integer(), nullable=False),
            # running / done / cancelled / failed。⛔ 与 `agent_tasks` 六态无关：
            # 回放无暂停/恢复/挂起（设计稿 §4.5：后台串行批跑 + 可中止）。
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("done_items", sa.Integer(), nullable=False),
            sa.Column("total_items", sa.Integer(), nullable=False),
            # 🔴 中止信号走 **DB 列 + 执行体边界轮询**（同 `agent_tasks.control_req`）：
            # ⛔ 别用进程内 `asyncio.Event`，多副本下拿不到（`crawl/runner.py` 那个 409 是反例）。
            sa.Column("control_req", sa.String(16)),
            sa.Column("created_at", sa.DateTime()),
            sa.Column("finished_at", sa.DateTime()),
            **_MYSQL_KW,
        )
    _create_index(_RUN, "ix_agent_eval_runs_set_id", ["set_id"])
    _create_index(_RUN, "ix_agent_eval_runs_tenant_id", ["tenant_id"])
    _create_index(_RUN, "ix_agent_eval_runs_status", ["status"])
    _create_index(_RUN, "ix_agent_eval_runs_set_created", ["set_id", "created_at"])

    if not _has_table(_ITEM):
        op.create_table(
            _ITEM,
            sa.Column("id", sa.String(12), primary_key=True),
            sa.Column("run_id", sa.String(12), nullable=False),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            sa.Column("case_id", sa.String(12), nullable=False),
            sa.Column("repeat_idx", sa.Integer(), nullable=False),
            # —— 以下七列**逐字对齐 `agent_turns` 同名列**（形状/单位都不许改）——
            # 分开建表是**分母不同**，⛔ 不是"形状不一样"。
            sa.Column("unfinished", sa.String(512)),
            sa.Column("iters", sa.Integer()),
            sa.Column("elapsed_ms", sa.Integer()),
            sa.Column("rounds", sa.JSON()),
            sa.Column("trace", sa.JSON()),
            sa.Column("answer", sa.Text()),
            sa.Column("skill_versions", sa.JSON()),
            # 执行期**自己累积**的真实用量 ⇒ 回放侧没有线上那个"成本对不上"的洞
            # （设计稿 §4.4）。⚠️ 键可缺：`cached` 缺 = 没这个数；`cost` 缺 = 算不出钱。
            sa.Column("usage", sa.JSON()),
            # 🔴 回放中被判"拒绝"的工具名单（`needs_approval=True`，设计稿 §4.5 已拍板）。
            # ⛔ 别并进 `error` —— 那不是错误，混进去会让"回放失败率"凭空变高。
            sa.Column("denied_tools", sa.JSON()),
            # 执行期异常（截 512）。⚠️ 与 `unfinished` 不是一回事：那个是循环自己判的
            # "为什么没出答案"，这个是**回放这条链自己抛了**。两条都留。
            sa.Column("error", sa.String(512)),
            sa.Column("created_at", sa.DateTime()),
            **_MYSQL_KW,
        )
    _create_index(_ITEM, "ix_agent_eval_items_run_id", ["run_id"])
    _create_index(_ITEM, "ix_agent_eval_items_tenant_id", ["tenant_id"])
    _create_index(_ITEM, "ix_agent_eval_items_case_id", ["case_id"])
    # 🔴 **配对样本的键**：设计稿 §5.3 的口径是「逐条配对，⛔ 不是两组均值」，
    # 这个索引就是配对 JOIN 的落点。
    _create_index(_ITEM, "ix_agent_eval_items_run_case_rep",
                  ["run_id", "case_id", "repeat_idx"])


def downgrade() -> None:
    # 先子后父（没有 FK，纯粹是阅读顺序上的习惯）。
    for t in (_ITEM, _RUN, _CASE, _SET):
        if _has_table(t):
            op.drop_table(t)
