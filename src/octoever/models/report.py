"""报告运行记录 `report_runs` —— **证据链**（B1a）。

一次生成一行；`sections_json` 是 §5.1 那个数组：每章、每个槽位的
`{kind,label,ok,metric,sql,columns,row_count,rls_applied,masked_columns,reason}`。

## 为什么是新表，⛔ 不塞附件旁挂

附件旁挂（`{id}.parsed.txt`）是文本：不可查询、不可比对两次 run，
满足不了"每个数字回指一个来源"（设计稿 §5.2）。

## 两条腿（缺一条就有一种部署永远是坏的）

- 本地元库是 **alembic 托管**（有 `alembic_version` ⇒ `create_all` 被跳过）
  ⇒ `alembic/versions/e4b6c8d0f2a4_add_report_runs.py` 建表；
- 用户服务器是 **create_all 模式** ⇒ 由 `models/__init__.py` 的
  `from . import report` 带进 `Base.metadata`；**已存在的库**还要靠
  `ensure_report_runs_table()` 兜底（`models/base.py::init_meta_db`）。

## 不入 TTL

与 `nl2sql_eval_*` 同一条理由：报告的可信度来自"这个数当时是从哪来的"，
被 30 天口径清理掉等于证据链归零。要清理必须单独定口径。
"""

from datetime import datetime

from sqlalchemy import DateTime, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

_MYSQL = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


class ReportRun(Base):
    """一行 = 一次报告生成（chat 即时 / schedule 定期）。"""

    __tablename__ = "report_runs"
    __table_args__ = (
        Index("ix_report_runs_tenant_created", "tenant_id", "created_at"),
        Index("ix_report_runs_tenant_report", "tenant_id", "report_id"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    report_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    report_version: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    #: `chat` | `schedule`
    trigger: Mapped[str] = mapped_column(String(16), nullable=False, default="chat")
    #: `ok`（全部槽位取到）| `partial`（有缺口）| `failed`（一个都没取到）
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    username: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    #: §5.1 证据数组的 JSON 文本（⛔ 不建 JSON 列：老 MySQL 的 JSON 列在
    #: create_all 模式下会带上方言差异，而这里只做写入后整体回读，不需要查询内部键）。
    sections_json: Mapped[str] = mapped_column(Text, nullable=True)
    error: Mapped[str] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    #: 🆕 S1：期次三列。🔴 **必须三列一起** —— 只存标签时「这一期覆盖哪段」仍然不可比
    #: （「2026年第43周」要人去换算），而只存起止时日志里那行认不出是哪一期的报告。
    #: 空串 = 没推出来（`report/period.UNKNOWN_TEXT`），⛔ 不是 NULL：
    #: `NULL` 与 `""` 在界面上是同一句话，在 SQL 里却是两种状态（见 [[cost-cache-token-display-b]]）。
    period_label: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    period_start: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    period_end: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    #: 🆕 批 A：审计三列（「审计详情」弹窗要看的另三块）。同样存 JSON 文本、同样
    #: ⛔ 不建 JSON 列 —— 理由与 `sections_json` 一致（只整体回读，不查内部键）。
    #: 🔴 `NULL` = **这一版代码之前跑的**（那时没有这一列）；`""` = 跑了但**没采到**
    #: （例如预览/失败路径）。两者在界面上是两句话，⛔ 不许都渲染成"没有记录"：
    #: 前者是"当初就没记"，后者是"记了、空"。
    gaps_json: Mapped[str] = mapped_column(Text, nullable=True)
    llm_calls_json: Mapped[str] = mapped_column(Text, nullable=True)
    spec_snapshot_json: Mapped[str] = mapped_column(Text, nullable=True)
    #: 🆕 BR-5：产物的归档位置（`AgentAttachmentStore` 的附件 id 与会话 id）。
    #: 🔴 这里**只有两种状态**：`''` = 没有可下载的文件（归档失败，或这一版之前跑的）·
    #: 非空 = 那份文件。⛔ 不照抄审计三列的 NULL 三态 —— 归档是**成功才写**的一次性
    #: 动作，不存在"采了但空"，多造一个 NULL 只会让判据多一条永远不成立的分支。
    attachment_id: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    conversation_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: 🆕 BR-5：这条是**哪个计划**跑出来的（`''` = 人点的 / 对话里的）。
    #: 🔴 下载授权要认"计划收件人"，而本表只有**模板** id（`report_id`）没有计划 id ——
    #: 不收这一列就只能靠"模板 + 时间"去猜计划，那是错的。
    plan_id: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    #: 🆕 BR-6「上期对比」：绑定签名（模板 id + 版本 + 绑定哈希，见
    #: `report/bindings.py::binding_signature`）。签名相同才允许把两次运行放在
    #: 一起比 —— 只按模板 id 找上一份，会比出"上一期绑的是另一个指标"的假对比。
    #: 🔴 空串 = 这一版之前跑的（那时没有这一列）⇒ **不参与**对比，⛔ 不许当成
    #: "绑了空"再去撞签名（空签名会把任意旧报告都配成上期）。
    binding_sig: Mapped[str] = mapped_column(String(40), nullable=False, default="")


def ensure_report_runs_columns(engine) -> list[str]:
    """老库补 S1 的期次三列（幂等；`create_all` 不会给**已存在**的表加列）。

    🔴 两条腿各走各的：本地元库由 alembic 迁移加列，服务器是 `create_all` 模式
    （`ensure_report_runs_table` 见表已存在就直接返回）⇒ 不在**这里**补，
    服务器上升级完只会得到「列不存在」的 500，而本地全绿。
    """
    from .utilities import _ensure_columns

    return _ensure_columns(engine, "report_runs", [
        ("period_label", "VARCHAR(64) NOT NULL DEFAULT ''"),
        ("period_start", "VARCHAR(10) NOT NULL DEFAULT ''"),
        ("period_end", "VARCHAR(10) NOT NULL DEFAULT ''"),
        # 🆕 批 A：审计三列。⚠️ **可空**（与上面三列刻意不同）：这三列要区分
        # "这一版之前跑的（NULL）" 与 "跑了但没采到（''）"，NOT NULL DEFAULT ''
        # 会把前者抹成后者，界面上就成了"记了、空"——一句谎。
        ("gaps_json", "TEXT"),
        ("llm_calls_json", "TEXT"),
        ("spec_snapshot_json", "TEXT"),
        # 🆕 BR-5：产物位置（下载端点要读这三列）。NOT NULL DEFAULT '' —— 见模型注释。
        ("attachment_id", "VARCHAR(32) NOT NULL DEFAULT ''"),
        ("conversation_id", "VARCHAR(64) NOT NULL DEFAULT ''"),
        ("plan_id", "VARCHAR(32) NOT NULL DEFAULT ''"),
        # 🆕 BR-6：绑定签名（上期对比的唯一钥匙）。
        ("binding_sig", "VARCHAR(40) NOT NULL DEFAULT ''"),
    ])


def ensure_report_runs_table(engine) -> list[str]:
    """缺 `report_runs` 时按模型建表（幂等，跨 SQLite/MySQL）。

    🔴 缺表的失败形态是**读空、写炸**：报告照样生成、文件照样落盘，
    只有证据链那一行写不进去（`report/store.py` 把它降级成一条 warning
    —— 报告是主产物，⛔ 不能因为证据链写不进去就不给用户文件）。
    ⇒ 「报告能用、但审核方查不到这些数从哪来」是最难被发现的一档。
    """
    from sqlalchemy import inspect as sa_inspect

    created: list[str] = []
    inspector = sa_inspect(engine)
    if ReportRun.__tablename__ in set(inspector.get_table_names()):
        return created
    ReportRun.__table__.create(engine)  # type: ignore[attr-defined]
    created.append(ReportRun.__tablename__)
    return created
