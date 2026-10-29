"""采样行治理 —— 批 1-5（`docs/archive/preview-sample-governance-design.md`）。

## 为什么需要这一层

`db/connector.py::get_table_sample*` 直接在**连接层**拼 `SELECT * FROM t LIMIT n`
并复用一份**键只有表名**的空间级缓存（`connector.py:150`、`:431`、`:460`）。
两条后果：

1. 🔴 RLS / 出口脱敏 / 成本闸 **一条都不走** —— 采样 SQL 根本不在执行链上；
2. 🔴🔴 一旦在连接层注入 RLS，那份缓存会把 **A 用户过滤后的行喂给 B 用户**
   —— 看着对、实际越权，比不修更危险。

所以治理放在**调用方这一层**：`db/connector.py` 一个字都不改
（连接层若依赖策略层，`schema/`、`agent/` 会全部被动继承）。

## 🔴 本模块只出 SELECT —— 这不是风格，是给 `agent/` 划的边界

`utils/` 在 `agent/` 的 import 白名单里（`tests/test_agent_tools.py::_ALLOWED_OCTOEVER`）。
若这里提供一个「传入 SQL 就执行」的函数，等于给 agent 开了一条到达**写操作**的合法路径，
而 `agent/tools.py` 开头那条 D10 红线（厚闸门必须走回环）会**看着还是绿的**。

⇒ `fetch_sample()` **只接受表名**，SQL 由本模块自己拼。⛔ 永远不要加 `sql=` 形参。

## 与 `routes_metrics` 的一处刻意不同

`api/routes_metrics.py` 出口脱敏失败时 **fail-soft**（记 warning、返回未脱敏行）。
这里**失败即不给行**：采样数据是「给模型/用户直接看的原值」，
脱敏一旦静默失效就是明文泄露，没有第二种正确处理。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from ..db.tenant_connector import get_connector, get_executor
from ..utils.rls_policy import apply_rls

logger = logging.getLogger(__name__)

#: 单次采样的行数上限（与既有 `get_table_sample(limit=5)` 对齐）
MAX_SAMPLE_ROWS = 50


@dataclass
class SampleResult:
    """采样结果。`blocked` 非空 = **策略层拒绝**，调用方应回 403 / 明确告知模型。"""

    rows: list[list] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    rls_applied: int = 0
    blocked: str = ""
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.blocked and not self.error


_WARNED_RLS_SAMPLES: set[tuple[str, str]] = set()


def rls_restricts_samples(tenant_id: str, datasource_id: str = "") -> bool:
    """本空间的 RLS 是否**覆盖到这个数据源** —— 覆盖了就别把样例行拼进提示词。

    提示词那条路（`schema/retriever.py::retrieve_prompt`）拿不到用户身份，
    没法逐角色注入；而**掩码后的样例对模型失去教学价值**（`***`、`0`），
    逐角色注入又会把提示词前缀按角色劈开（前缀缓存的成本红线）。

    ⇒ 设计稿 §6 选 (a)：**有策略就不带样例**。判据只看「有没有生效规则」，
    ⛔ 不看规则拦住了什么 —— 这里不做授权判断，只做「要不要采样」的开关。

    🔴 **读不出来 = 按有策略处理**（fail-closed）：策略文件损坏时，
    提示词里宁可少两行样例，也不能赌它没规则。
    """
    from .rls_policy import RlsPolicyStore

    try:
        policy = RlsPolicyStore(tenant_id).load()
        if policy.is_broken:
            restricted = True
        else:
            restricted = any(
                (not (getattr(r, "datasource", "") or "").strip()
                 or (getattr(r, "datasource", "") or "").strip() == "*"
                 or (datasource_id and (getattr(r, "datasource", "") or "").strip() == datasource_id))
                for r in policy.active_rules)
    except Exception as e:  # noqa: BLE001
        logger.warning("提示词样例：RLS 策略读取失败，按「有策略」处理: %s", e)
        restricted = True

    if restricted:
        key = (tenant_id, datasource_id or "")
        if key not in _WARNED_RLS_SAMPLES:
            _WARNED_RLS_SAMPLES.add(key)
            logger.info("🛡️ 本空间启用了行级权限 ⇒ schema 提示词不带样例行（%s/%s）", *key)
    return restricted


def _quote_ref(connector, table: str) -> str:
    """按方言 quote 表名（`db.table` 逐段），并把明显不安全的字符挡在执行前。

    这里不是表名白名单 —— 白名单在调用方（`routes_query` 在已算好的表清单里匹配、
    `agent/tools.py` 在同一份清单里匹配）。这是**第二道**，对齐连接器原有的标识符正则
    （`connector.py:437`），因为新路径不再经过连接器那道。
    """
    name = (table or "").strip()
    if not name:
        raise ValueError("表名不能为空")
    for bad in ("\x00", "'", '"', "`", ";", "--", "/*", "*/", "\n", "\r"):
        if bad in name:
            raise ValueError(f"非法表名: {name!r}")
    preparer = connector.engine.dialect.identifier_preparer
    db, _, tbl = name.rpartition(".")
    if db:
        return f"{preparer.quote(db)}.{preparer.quote(tbl)}"
    return preparer.quote(name)


async def fetch_sample(
    *,
    tenant_id: str,
    username: str,
    role: str,
    table: str,
    datasource_id: str = "",
    db_name: str | None = None,
    db_names: list[str] | None = None,
    limit: int = 5,
    audit_ip: str = "",
    visible_columns: list[str] | None = None,
) -> SampleResult:
    """取样例行：`apply_rls` → `executor.execute_async` → 出口脱敏。

    执行链与 `POST /query`、`POST /metrics/query` 同形，一步不少。
    失败语义见模块开头：策略拒绝 ⇒ `blocked`；执行失败 ⇒ `error`；
    **脱敏失败 ⇒ 不给行**（`error`），⛔ 不 fail-soft。

    ⚠️ 成本闸在这里基本不会拦：采样 SQL 的根节点有 `LIMIT`，
    「全表扫 ∧ 超阈值 ∧ 根节点无 WHERE/HAVING/LIMIT」三条不会同时成立。
    走 executor 是为了**只读校验 + 与查询同一条接缝**，别把它当大表防护。
    """
    from .data_masking import get_masker
    from .permissions import get_role_level

    try:
        connector = get_connector(tenant_id, datasource_id, db_name, db_names)
        executor = get_executor(tenant_id, datasource_id, db_name, db_names)
        ref = _quote_ref(connector, table)
    except Exception as e:  # noqa: BLE001 —— 采样失败不该让整个屏白掉
        logger.warning("采样准备失败 table=%s: %s: %s", table, type(e).__name__, e)
        return SampleResult(error=f"采样准备失败：{e}")

    n = max(1, min(int(limit or 5), MAX_SAMPLE_ROWS))
    if visible_columns is None:
        sql = f"SELECT * FROM {ref} LIMIT {n}"
    else:
        # 🔴 列级权限（批 1-6）：只 SELECT 可见列。⛔ 不是 `SELECT *` 取回来再删 ——
        # 那样隐藏列的值已经进过进程与审计链路，「先取后删」不是授权。
        names = [str(c).strip() for c in visible_columns if str(c).strip()]
        if not names:
            # 全列不可见 ⇒ 一行都不取（连 SQL 都不发）
            return SampleResult()
        preparer = connector.engine.dialect.identifier_preparer
        projection = ", ".join(preparer.quote(c) for c in names)
        sql = f"SELECT {projection} FROM {ref} LIMIT {n}"

    try:
        _rls = apply_rls(
            sql=sql,
            tenant_id=tenant_id,
            username=username,
            role=role,
            datasource_id=datasource_id or "",
            db_name=db_name or "",
            audit_ip=audit_ip,
        )
    except Exception as e:  # noqa: BLE001 —— 策略层异常按 fail-closed 处理
        logger.warning("采样 RLS 判定失败 table=%s: %s: %s", table, type(e).__name__, e)
        return SampleResult(blocked=f"行级权限判定失败，已拒绝：{e}")

    if _rls.blocked:
        return SampleResult(blocked=_rls.blocked)

    exec_sql = _rls.sql if _rls.applied else sql
    try:
        # `guard_sql` = 注入前的原文（见 `SQLExecutor.execute` 的说明）
        result = await executor.execute_async(exec_sql, guard_sql=sql)
    except Exception as e:  # noqa: BLE001
        logger.warning("采样执行失败 table=%s: %s: %s", table, type(e).__name__, e)
        return SampleResult(rls_applied=_rls.applied, error=f"采样执行失败：{e}")

    if not result.success:
        logger.warning("采样执行不成功 table=%s: %s", table, result.error)
        return SampleResult(rls_applied=_rls.applied, error=result.error or "采样执行失败")

    columns = list(result.columns)
    rows = [list(r) for r in result.rows]
    if not rows:
        return SampleResult(rows=[], columns=columns, rls_applied=_rls.applied)

    try:
        rows, _report = get_masker(tenant_id).apply_with_report(
            columns, rows, role_level=get_role_level(role))
    except Exception as e:  # noqa: BLE001 —— 🔴 失败即不给行（见模块开头）
        logger.warning("采样出口脱敏失败 table=%s: %s: %s", table, type(e).__name__, e)
        return SampleResult(columns=columns, rls_applied=_rls.applied,
                            error="出口脱敏失败，已隐藏样例数据")

    return SampleResult(rows=rows, columns=columns, rls_applied=_rls.applied)
