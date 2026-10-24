"""问数 Prompt 模板的版本历史（P1-1）—— 快照 / 版本号 / 回滚。

## 为什么需要它

`PromptTemplateStore.update()` 原来是**直接覆写** `system_prompt` / `user_prompt`。模板文本改坏的
表现不是报错，而是**答非所问**（生成 SQL 的规则变了），用户要过一阵才察觉；那时旧文本已经没了。
⇒ 每次保存先给**被替换掉的旧值**留档，回滚 = 把某一份写回去。

## 🔴 存的是**旧值**（与 `agent/prompt_history.py` 同一条纪律）

| 存法 | 最新一条 | 当前值有没有留档 |
|---|---|---|
| 存新值 | == 当前值（永远重复） | ❌ **没有** |
| **存旧值（本实现）** | 上一版 | ✅ 有 |

要保护的是当前值；所以保存路径「先记旧、再写新」，回滚路径**同样**先记当前值再写
⇒ **回滚本身可撤销**（否则"回滚"会比"保存"更危险：点了就没退路）。

## 🔴 版本号从历史里**推出来**，主表没有 `version` 列

`当前版本 = 本表最大 version + 1`（没有历史 = 1）。理由见 `PromptTemplateHistory` 的
docstring：用户部署是 **create_all 模式**，给已存在的 `prompt_templates` 加列需要另补一条
`ensure_*_column` 兜底腿；而版本号本来就是历史序列的属性，不需要第二个真值源。

## 上限

`MAX_VERSIONS = 50`（每个模板）：提示词是长文本（`Text` 列），无上限 = 一个反复保存的下午
就能把表写成几百 MB。⚠️ **清理在写入时做**（`record` 内），不是定时任务。

## 失败一律 fail-quiet、但调用方必须如实汇报

`record()` 返回 `bool`（照 `AgentConversationStore.append_turn` 的姿势）：留档失败**不该**
让这次保存整体失败，但路由层必须把它写进响应（`snapshot_saved`）。⛔ 别吞成成功 ——
那正是「保存成功了，但历史里没有这条」⇒ 回滚在用户最需要它的时候是空的。
读面（`versions`）同理 fail-open：缺表/坏库时返回空列表，⛔ 不能让"可选功能"挡住编辑当前模板。
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

logger = logging.getLogger(__name__)

#: 每个模板保留多少条历史。见模块 docstring 的"上限"。
MAX_VERSIONS = 50

#: 快照的字段（回滚要**整份**还原：只退 system_prompt 会留下"名称是新的、User Prompt 是新的"）。
SNAPSHOT_FIELDS = ("name", "description", "system_prompt", "user_prompt")


def _model():
    from ..models.nl2sql import PromptTemplateHistory as HistModel

    return HistModel


def current_version(template_id: str, tenant_id: str) -> int:
    """当前版本号 = 历史里最大 version + 1；没有任何历史 ⇒ 1。

    读不到（缺表/坏库）⇒ 也返回 1 —— 版本号只用于展示与"回滚到哪个号"，
    读失败时按"还没存过历史"处理，与本文件其余读面同一条 fail-open 纪律。
    """
    from ..models.base import get_meta_session

    HistModel = _model()
    session = get_meta_session()
    try:
        top = (
            session.query(HistModel.version)
            .filter(HistModel.template_id == template_id, HistModel.tenant_id == tenant_id)
            .order_by(HistModel.version.desc())
            .first()
        )
        return int(top[0] or 0) + 1 if top else 1
    except Exception as e:  # noqa: BLE001 —— 见 docstring：读面 fail-open
        logger.debug(f"[prompt] 版本号读取失败（按 1 处理）：tpl={template_id} err={e}")
        return 1
    finally:
        session.close()


def record(template_id: str, tenant_id: str, version: int,
           snapshot: dict, author: str = "") -> bool:
    """把一份**即将被覆盖**的模板内容落进历史，并按 `MAX_VERSIONS` 裁剪。

    返回 `False` = 没留成（异常）。调用方（`PromptTemplateStore.update/rollback`）会把
    这个结果如实带进响应。

    ⚠️ **按版本号幂等**（同 (模板, 租户, version) 已存在 ⇒ 返回 True 不新增）：
    ⛔ 别改成"内容与最新一条相同就跳过" —— 本表的 `version` 是**推出来的**
    （最大 version + 1），跳过一次写入会让下一次的"当前版本"算回同一个号，
    表现为**两次保存共用一个版本号**，而两边的内容是不同的。
    "连续点两次保存"由调用方拦（内容没变 ⇒ 不调用本函数）。
    """
    from ..models.base import get_meta_session

    HistModel = _model()
    session = get_meta_session()
    try:
        exists = (
            session.query(HistModel.id)
            .filter(HistModel.template_id == template_id,
                    HistModel.tenant_id == tenant_id,
                    HistModel.version == int(version or 1))
            .first()
        )
        if exists:
            return True     # 这个版本号已经写过了（幂等）

        session.add(HistModel(
            id=uuid.uuid4().hex[:12],
            template_id=template_id,
            tenant_id=tenant_id,
            version=int(version or 1),
            name=snapshot.get("name") or "",
            description=snapshot.get("description") or "",
            system_prompt=snapshot.get("system_prompt") or "",
            user_prompt=snapshot.get("user_prompt") or "",
            author=author or "",
            # ⚠️ 朴素时间戳**是故意的**：`models/*` 的时间列全是 naive `DateTime`，
            # 写 tz-aware 会让 MySQL 按会话时区解释同一列 ⇒ 新旧行不可比。
            created_at=datetime.now(),  # noqa: DTZ005
        ))
        session.commit()
        _trim(session, template_id, tenant_id)
        return True
    except Exception as e:  # noqa: BLE001 —— 见 docstring：留档失败不冒泡
        session.rollback()
        logger.warning(f"[prompt] 模板历史留档失败（tpl={template_id}）：{e}")
        return False
    finally:
        session.close()


def _trim(session, template_id: str, tenant_id: str) -> int:
    """只保留最近 `MAX_VERSIONS` 条，返回删掉几条。

    ⚠️ 排序键是 `version` 而不是 `created_at`：后者是**秒级**（本仓全族口径）⇒ 同一秒内
    连存两次时"哪条最旧"没有确定答案。`version` 单调、且是这里唯一的序号真值。
    """
    HistModel = _model()
    keep_ids = [
        r.id for r in (
            session.query(HistModel.id)
            .filter(HistModel.template_id == template_id, HistModel.tenant_id == tenant_id)
            .order_by(HistModel.version.desc())
            .limit(MAX_VERSIONS)
            .all()
        )
    ]
    if not keep_ids:
        return 0
    deleted = (
        session.query(HistModel)
        .filter(HistModel.template_id == template_id, HistModel.tenant_id == tenant_id,
                HistModel.id.notin_(keep_ids))
        .delete(synchronize_session=False)
    )
    if deleted:
        session.commit()
        logger.info(f"[prompt] 模板历史裁剪：tpl={template_id} 删除 {deleted} 条（上限 {MAX_VERSIONS}）")
    return int(deleted or 0)


def versions(template_id: str, tenant_id: str, limit: int = MAX_VERSIONS) -> list[dict]:
    """某模板的历史版本，**新的在前**。取不到/表不存在 ⇒ 空列表（读面 fail-open）。"""
    from ..models.base import get_meta_session

    HistModel = _model()
    session = get_meta_session()
    try:
        rows = (
            session.query(HistModel)
            .filter(HistModel.template_id == template_id, HistModel.tenant_id == tenant_id)
            .order_by(HistModel.version.desc())
            .limit(limit)
            .all()
        )
        return [{
            "version": int(r.version or 0),
            "name": r.name or "",
            "description": r.description or "",
            "system_prompt": r.system_prompt or "",
            "user_prompt": r.user_prompt or "",
            "author": r.author or "",
            "created_at": r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
        } for r in rows]
    except Exception as e:  # noqa: BLE001 —— 读面 fail-open（见 docstring）
        logger.debug(f"[prompt] 模板历史读取失败（按空处理）：tpl={template_id} err={e}")
        return []
    finally:
        session.close()


def get(template_id: str, tenant_id: str, version: int) -> dict | None:
    """取某一版快照。🔴 必须**同时**按 `template_id`、`tenant_id`、`version` 过滤 ——
    这是回滚的输入，少一个条件就可能拿到别的模板/别的空间的文本。"""
    from ..models.base import get_meta_session

    HistModel = _model()
    session = get_meta_session()
    try:
        row = (
            session.query(HistModel)
            .filter(HistModel.template_id == template_id,
                    HistModel.tenant_id == tenant_id,
                    HistModel.version == int(version))
            .first()
        )
        if row is None:
            return None
        return {k: getattr(row, k) or "" for k in SNAPSHOT_FIELDS}
    except Exception as e:  # noqa: BLE001
        logger.debug(f"[prompt] 历史版本读取失败：tpl={template_id} v={version} err={e}")
        return None
    finally:
        session.close()
