"""`agent_prompt_history` 的读写 —— 智能调度系统提示词的**快照 / 回滚**。

## 为什么需要它

系统提示词是**每个空间一份**、**改了立刻对全空间生效**的中文长文（工具使用纪律、
回答口径都在里面）。在加这条路径之前，`PromptTemplateStore.update()` 是**直接覆写**
`system_prompt`——改坏了没有任何退路，而这类文本的"改坏"往往不是报错，是**答非所问**，
用户要过一阵才察觉。⇒ 每次保存先给**被替换掉的那份旧值**留档，回滚 = 把某一条写回去。

## 🔴 存的是**旧值**，不是新值（⛔ 别改成"存新值"）

| 存法 | "最新一条" | 当前值有没有留档 |
|---|---|---|
| 存新值 | == 当前值（永远重复一条） | ❌ **没有** |
| **存旧值（本实现）** | 上一版 | ✅ 有 |

要保护的是**当前值**（它就是下一次"改坏了"要回滚到的东西），所以留档留的是它。
⇒ 保存路径的职责是「**先记下旧的，再写新的**」，回滚路径**同样**先记下当前值再写
⇒ **回滚本身可撤销**（否则"回滚"会成为一个比"保存"更危险的操作：点了就没退路）。

## 🔴 查询一律**按 `tpl_id`**，且回滚**必须同时用 id 与 tpl_id** 过滤

`tpl_id` 里含租户哈希 ⇒ 它天然把历史分到各空间的命名空间里，跨租户取不到。
回滚是"用历史行覆盖当前值"的写操作，只按主键 id 查会让**拿到别人空间的历史行**成为
可能（id 是 12 位 hex，虽然难猜，但"难猜"不是访问控制）⇒ `get_version` 两个条件都要。

## 上限

`MAX_VERSIONS = 50`：提示词是长文本（`Text` 列），无上限 = 一个反复保存的下午就能
把这张表写成几百 MB。⚠️ **清理在写入时做**（`record` 内），不是定时任务 —— 本仓没有
后台清理器，而"将来加一个"意味着在此之前表是无界长的。
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

logger = logging.getLogger(__name__)

#: 每个模板保留多少条历史（**含即将被覆盖的那一份**）。见模块 docstring 的"上限"。
MAX_VERSIONS = 50


def record(tpl_id: str, tenant_id: str, system_prompt: str, author: str) -> bool:
    """把一份**即将被覆盖**的提示词落进历史，并按 `MAX_VERSIONS` 裁剪。

    🔴 **返回 `bool` 而不是抛异常**（照 `AgentConversationStore.append_turn` 的姿势）：
    调用方在保存路径上，留档失败**不该**让用户这次保存整体失败 —— 但调用方**必须**
    把这个 `False` 如实告诉用户（见 `routes_agent.py::put_agent_prompt` 的响应体
    `snapshot_saved`）。⛔ 别把它吞掉当成成功：那正是本仓最怕的那类失败
    ——「保存成功了但历史里没有这条」⇒ 回滚在用户最需要它的时候是空的。

    空串**也记**：`""` 是一个真实存在过的状态（模板刚建、还没写内容），
    回滚到它等价于"清空"，而"我不想改了，回到初始"正是回滚的常见用途。
    ⚠️ 但**不记**完全相同于上一条的重复值（连续点两次保存 = 一次留档）——
    去重放在这里而不是调用方，是为了让"连点"这一种最常见的误操作不占额度。
    """
    from ..models.base import get_meta_session
    from ..models.nl2sql import AgentPromptHistory as HistModel

    session = get_meta_session()
    try:
        last = (
            session.query(HistModel)
            .filter(HistModel.tpl_id == tpl_id)
            .order_by(HistModel.created_at.desc(), HistModel.id.desc())
            .first()
        )
        if last is not None and (last.system_prompt or "") == (system_prompt or ""):
            return True     # 与上一条逐字相同 ⇒ 已经在历史里了，"成功且无需新增"

        session.add(HistModel(
            id=uuid.uuid4().hex[:12],
            tpl_id=tpl_id,
            tenant_id=tenant_id,
            system_prompt=system_prompt or "",
            author=author or "",
            # ⚠️ 朴素时间戳**是故意的**（同 `task_store._now()` 的理由）：`models/*` 的
            # 时间列全是 naive `DateTime`，写 tz-aware 会让 MySQL 按会话时区解释同一列
            # ⇒ 新旧行不可比。本文件只有这一处，就地豁免。
            created_at=datetime.now(),  # noqa: DTZ005
        ))
        session.commit()
        _trim(session, tpl_id)
        return True
    except Exception as e:  # noqa: BLE001 —— 见 docstring：留档失败不冒泡
        session.rollback()
        logger.warning(f"[agent] 提示词留档失败（tpl={tpl_id}）：{e}")
        return False
    finally:
        session.close()


def _trim(session, tpl_id: str) -> int:
    """只保留最近 `MAX_VERSIONS` 条，返回删掉几条。**删最旧的**（排序键见下）。

    ⚠️ 排序键是 `(created_at, id)` 而不是只有 `created_at`：后者是**秒级**
    （本仓全族的既有口径）⇒ 同一秒内连存两次时"哪条最旧"没有确定答案，
    表现为"清理偶尔删掉刚存的那条"。`id` 是随机 hex，仅作**决胜**用（不保证时间序，
    但保证**确定性**：同一批行每次排出来的顺序一致，不会删错一条又留一条）。
    """
    from ..models.nl2sql import AgentPromptHistory as HistModel

    keep_ids = [
        r.id for r in (
            session.query(HistModel.id)
            .filter(HistModel.tpl_id == tpl_id)
            .order_by(HistModel.created_at.desc(), HistModel.id.desc())
            .limit(MAX_VERSIONS)
            .all()
        )
    ]
    if not keep_ids:
        return 0
    deleted = (
        session.query(HistModel)
        .filter(HistModel.tpl_id == tpl_id, HistModel.id.notin_(keep_ids))
        .delete(synchronize_session=False)
    )
    if deleted:
        session.commit()
        logger.info(f"[agent] 提示词历史裁剪：tpl={tpl_id} 删除 {deleted} 条（上限 {MAX_VERSIONS}）")
    return int(deleted or 0)


def versions(tpl_id: str, limit: int = MAX_VERSIONS) -> list[dict]:
    """某模板的历史版本，**新的在前**。取不到/表不存在 ⇒ 空列表（读面 fail-open）。

    🔴 **读面绝不抛**：这张表是"锦上添花"（有它才能回滚），而端点是工作台左栏的
    一部分 —— 为一个空表/缺表的库让**整个提示词面板打不开**，等于用一个可选功能
    挡住了一个必需功能（编辑当前提示词）。
    """
    from ..models.base import get_meta_session
    from ..models.nl2sql import AgentPromptHistory as HistModel

    session = get_meta_session()
    try:
        rows = (
            session.query(HistModel)
            .filter(HistModel.tpl_id == tpl_id)
            .order_by(HistModel.created_at.desc(), HistModel.id.desc())
            .limit(max(1, int(limit)))
            .all()
        )
        return [_to_dict(r) for r in rows]
    except Exception as e:  # noqa: BLE001 —— 见 docstring
        logger.warning(f"[agent] 读提示词历史失败（tpl={tpl_id}）：{e}")
        return []
    finally:
        session.close()


def get_version(tpl_id: str, version_id: str) -> dict | None:
    """取单条历史（**必须同时匹配 `tpl_id`** —— 见模块 docstring 的越权说明）。"""
    from ..models.base import get_meta_session
    from ..models.nl2sql import AgentPromptHistory as HistModel

    session = get_meta_session()
    try:
        row = (
            session.query(HistModel)
            .filter(HistModel.id == version_id, HistModel.tpl_id == tpl_id)
            .first()
        )
        return _to_dict(row) if row is not None else None
    finally:
        session.close()


def _to_dict(row) -> dict:
    """🔴 `system_prompt` **原样回吐**（不截断）：它是回滚的**唯一载荷**，
    而面板的"预览"需要全文。截断会让"预览看着没问题、回滚进去是半截"。
    """
    return {
        "id": row.id,
        "tenant_id": row.tenant_id or "",
        "author": row.author or "",
        "system_prompt": row.system_prompt or "",
        "created_at": row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "",
    }
