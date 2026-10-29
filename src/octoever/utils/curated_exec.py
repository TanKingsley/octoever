"""看板卡片的**唯一取数实现** —— HTTP 端点与定时日报共用。

## 🔴 为什么必须只有一份

`/execute-curated`（`api/routes_query.py`）原本是唯一跑卡片 SQL 的地方；
定时日报另写了一句 `get_executor(tenant).execute(card.sql)` —— 那条路径上**没有用户身份**，
于是行级权限、列级权限、脱敏出口、查询成本闸**一条都不走**，界面上被裁掉的行列
在邮件里全在，而且**不报错**。把「解析卡片 → 三个出口闸 → 执行」收进本模块，两边只差调用参数。

⚠️ 以后再有人要在后台跑卡片 SQL（报告、大屏、导出），一律调这里，⛔ 别自己 `get_executor`。

## 口径（与 `/execute-curated` 原注释同源）

本模块**没有数据源上下文**（`get_executor(tenant)` 跑的是空间默认库）⇒ 只有
`datasource="*"` 的行级规则参与匹配；列级权限同理。看板卡片今天也只能跑默认库 ⇒ 两边一致。
🔴 **将来卡片支持多库时，本模块与 `api/pipeline.py` 两条口径必须同时改。**

## 返回值

不用 HTTP 异常（后台路径没有请求作用域）：统一返回 dict，键与 `SQLResult` 对得上，
`status` 给调用方自己决定是抛 403/404 还是记一行失败。
`ok=False` 且 `status=200` 表示"跑完了但结果不可用"（语法不合法 / 执行报错）——
这与端点的既有行为一致（它同样返回 200 + `validation_errors` / `execution_error`）。
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from decimal import Decimal
from typing import Any

logger = logging.getLogger(__name__)


# ── 执行器 / 校验器的接缝 ───────────────────────────────────────
# 🔴 这两个薄包装是**刻意的**：
#   1. 都从 `api/deps.py` 取（与 `/execute` 同一个 seam），本模块是**唯一**跑卡片 SQL 的
#      地方，所以这两个名字在这里也必须是"唯一"的 —— 测试替身只替这一处。
#   2. **必须延迟导入**：`import octoever.utils.curated_exec` 若在顶层导入 `api.deps`，
#      会触发 `api/__init__` → `routes` → `routes_query` → 回头 import 本模块的
#      `clean_execute_rows` —— 那时它还没定义，`ImportError: partially initialized module`
#      （实测：先 import 本模块必炸）。
#   3. 做成模块级函数（而不是在 `run_sql` 里 `from ... import`）是为了**可替换**：
#      函数内导入会把名字绑死在闭包里，`monkeypatch.setattr` 替不到。

def get_executor(tenant_id: str = "default", **kwargs):
    """当前空间的数据执行器（唯一入口；⚠️ 后台路径调用前必须先确认身份）。"""
    from ..api.deps import get_executor as _deps_get_executor
    return _deps_get_executor(tenant_id, **kwargs)


def get_validator():
    """SQL 校验器（与管线同源，`/execute-curated` 与定时日报共用）。"""
    from ..api.deps import get_validator as _deps_get_validator
    return _deps_get_validator()


def clean_execute_rows(result) -> list[list[Any]]:
    """把执行结果的行值清洗成可 JSON 序列化（bytes→utf-8、datetime/date→iso、Decimal→float）。

    `/execute`、`/execute-curated`、指标服务共用：SQLite/MySQL 驱动返回的原始值
    （bytes、datetime、Decimal 等）在响应序列化时会报错，这里统一清洗。
    """
    clean_rows: list[list[Any]] = []
    if result.success:
        for r in result.rows:
            clean_row = []
            for v in r:
                if isinstance(v, (bytes, bytearray)):
                    clean_row.append(v.decode("utf-8", errors="replace"))
                elif isinstance(v, (datetime, date)):
                    clean_row.append(v.isoformat())
                elif isinstance(v, Decimal):
                    clean_row.append(float(v))
                elif v is None:
                    clean_row.append(None)
                else:
                    clean_row.append(v)
            clean_rows.append(clean_row)
    return clean_rows


def _deny(status: int, detail: str, **extra) -> dict:
    out = {"ok": False, "status": status, "detail": detail, "executed": False,
           "question": "", "sql": "", "columns": [], "rows": [], "row_count": 0,
           "truncated": False, "execution_error": None, "validation_errors": [],
           "rls_applied": False, "rls_rule_details": []}
    out.update(extra)
    return out


async def run_sql(tenant_id: str, username: str, role: str, sql: str, *,
                  question: str = "", source_label: str = "",
                  audit_ip: str = "", purpose: str = "点选即查") -> dict:
    """执行一条**已由服务端解析出来**的只读 SQL，并把三个出口闸全部走一遍。

    🔴 身份（`username` / `role`）**必须是真的**：行级规则与列级规则都按它算；
    传空串等于「谁都能看」——后台路径拿不到身份时应当**不发**，⛔ 不是传个默认值继续。
    """
    if not sql or not sql.strip():
        return _deny(400, "该来源无可用 SQL")

    validator = get_validator()
    validation = validator.validate_syntax(sql)
    if not validation.is_valid:
        return {"ok": False, "status": 200, "detail": "SQL 未通过语法校验",
                "executed": False, "question": question, "sql": sql,
                "columns": [], "rows": [], "row_count": 0, "truncated": False,
                "execution_error": None, "validation_errors": list(validation.errors),
                "rls_applied": False, "rls_rule_details": []}

    # ---- 行级权限 ----
    # ⚠️ 没有数据源上下文 ⇒ 只有 `datasource="*"` 的规则参与；`apply_rls` 对
    #    「有规则因缺数据源被跳过」会记一次 warning —— ⛔ 不能静默跳过，那是最容易漏的越权面。
    from ..utils.rls_policy import apply_rls
    _rls = apply_rls(sql=sql, tenant_id=tenant_id, username=username, role=role,
                     datasource_id="", db_name="", audit_ip=audit_ip)
    if _rls.blocked:
        return _deny(403, _rls.blocked, question=question, sql=sql)
    exec_sql = _rls.sql if _rls.applied else sql

    executor = get_executor(tenant_id)
    # 🔴 `guard_sql` = **注入前**的原文：成本闸判「有没有过滤」不能看注入版的 WHERE
    #    （那会把每条带行级权限的查询都判成"有过滤"⇒ 在这种数据源上防护永不生效）
    result = await executor.execute_async(exec_sql, guard_sql=sql)
    clean_rows = clean_execute_rows(result)

    # 🔴 列级权限出口：同 RLS 口径（只有 `datasource="*"` 的规则参与）
    from ..utils.column_acl import (hidden_columns_any_table, trim_columns,
                                    trim_rows)
    _out_cols = result.columns if result.success else []
    _out_rows = clean_rows
    _hidden = hidden_columns_any_table(tenant_id, role=role, datasource_id="", db_name="")
    if _hidden and result.success:
        _out_cols, _keep = trim_columns(_out_cols, _hidden)
        _out_rows = trim_rows(_out_rows, _keep)

    from ..utils.audit_log import audit
    _detail = f"{purpose}: {source_label}（{question[:50]}）"
    if _rls.applied:
        _detail += f"｜行级权限规则 {_rls.rule_ids}"
    audit(username, "SQL执行", _detail, audit_ip)

    return {
        "ok": bool(result.success),
        "status": 200,
        "detail": "" if result.success else (result.error or "执行失败"),
        "question": question,
        "sql": exec_sql,
        "executed": True,
        "columns": _out_cols,
        "rows": _out_rows,
        "row_count": result.row_count if result.success else 0,
        "truncated": result.truncated if result.success else False,
        "execution_error": None if result.success else result.error,
        "validation_errors": [],
        "rls_applied": bool(_rls.applied),
        "rls_rule_details": list(_rls.rule_details or []),
    }


async def run_card(tenant_id: str, username: str, role: str,
                   board_id: str, card_id: str, *,
                   audit_ip: str = "", purpose: str = "点选即查") -> dict:
    """按看板卡片取数（可见性校验 → `run_sql`）。

    🔴 权限校验在**这里**：`board_can_see` 不通过就不执行任何 SQL。
    后台路径（定时日报）也必须过这一关 —— 否则"执行人看不见的看板"照样会把数发出去。
    """
    from ..utils.board_store import board_can_see, get_board_store

    board = get_board_store(tenant_id).get_board(board_id)
    if not board:
        return _deny(404, "看板不存在")
    if not board_can_see(board, username, role):
        return _deny(403, "无权查看该看板")
    card = next((c for c in board.cards if str(c.id) == str(card_id)), None)
    if not card:
        return _deny(404, "看板卡片不存在")

    out = await run_sql(tenant_id, username, role, card.sql,
                        question=card.question or "",
                        source_label=f"看板卡片 id={card_id}（board={board_id}）",
                        audit_ip=audit_ip, purpose=purpose)
    out["board_name"] = board.name or ""
    out["owner"] = board.owner or ""
    return out
