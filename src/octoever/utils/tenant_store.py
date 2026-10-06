"""
空间（租户）存储 —— 支持 JSON 文件和 MySQL 两种后端。

数据位置: data/tenants.json（JSON）| octoever_meta.tenants（MySQL）
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from pathlib import Path

from ..config import settings

logger = __import__("logging").getLogger(__name__)


@dataclass
class Tenant:
    """空间记录。"""
    id: str
    name: str
    description: str = ""
    database_url: str = ""
    # 按租户能力开关（商业分层）。原始值，**可能缺键**——判定一律走
    # utils/tenant_features.get_features()，那里才有「缺键 = 开」的归一。
    features: dict = field(default_factory=dict)
    # 已安装的技能包记录 {pack_id: {version, ...}}（④）。原始值，**可能缺键**——
    # 🔴 判定一律走 utils/tenant_packs.packs_of，那里的归一方向与 features **相反**：
    # features 缺键 = **开**；skill_packs 缺键 = **未安装**（空集）。
    # 两者**绝不能合并成一个 dict**，见 packs_of 的 docstring（R1/R2）。
    skill_packs: dict = field(default_factory=dict)
    # 「外部工具」（⑤ 外部 MCP 客户端 / ⑥ 能力包 / 🆕 内置工具停用表）
    # `{"enabled": bool, "disabled_skills": [...], "disabled_tools": [...]}`。
    # 原始值，可能缺键。🔴 **三个子键的归一方向不一致**（见 tenant_mcp_ext.py 的对照表）：
    # `enabled` 缺键 = **关**（判定走 mcp_ext_enabled，写反 = 静默把数据开给第三方）；
    # 两张 `disabled_*` 缺键 = **全开**（判定走 mcp_ext_disabled_skills /
    # `builtin_tools_off`，那是停用表）。
    # ⚠️ `disabled_tools` 是**内置**工具的停用表，与外部工具无关（借这一列只为零迁移）
    # —— 别因为它住在这里就以为它受 `enabled` 管。
    # 三个 dict（features / skill_packs / mcp_ext）都**绝不合并**。
    mcp_ext: dict = field(default_factory=dict)
    created_at: str = ""
    user_count: int = 0

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "created_at": self.created_at,
        }


class TenantStore:
    """空间存储（MySQL octoever_meta）。"""

    def _row_to_tenant(self, row) -> Tenant:
        return Tenant(
            id=row.tenant_id,
            name=row.name,
            description=row.description or "",
            database_url=row.database_url or "",
            features=dict(row.features) if getattr(row, "features", None) else {},
            skill_packs=dict(row.skill_packs) if getattr(row, "skill_packs", None) else {},
            mcp_ext=dict(row.mcp_ext) if getattr(row, "mcp_ext", None) else {},
            created_at=row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "",
        )

    def _refresh_user_counts(self, tenants: list[Tenant]) -> None:
        """从 MySQL users 表统计各空间用户数（MySQL 后端也查询 DB）。"""
        try:
            from ..models.base import get_meta_session
            from ..models.core import User as UserModel
            session = get_meta_session()
            try:
                all_users = session.query(UserModel).all()
                counts: dict[str, int] = {}
                for u in all_users:
                    tids = u.tenant_ids if u.tenant_ids else [u.tenant_id or "default"]
                    for tid in tids:
                        counts[tid] = counts.get(tid, 0) + 1
                for t in tenants:
                    t.user_count = counts.get(t.id, 0)
            finally:
                session.close()
        except Exception:
            pass

    def list_all(self) -> list[Tenant]:
        from ..models.base import get_meta_session
        from ..models.core import Tenant as TenantModel
        import time as _time

        session = get_meta_session()
        try:
            rows = session.query(TenantModel).all()
            if not rows:
                # 确保默认空间存在
                default_row = TenantModel(
                    tenant_id="default",
                    name="默认空间",
                    description="系统默认空间",
                    created_at=_time.strftime("%Y-%m-%d %H:%M:%S"),
                )
                session.add(default_row)
                session.commit()
                rows = [default_row]
            tenants = [self._row_to_tenant(r) for r in rows]
        finally:
            session.close()

        self._refresh_user_counts(tenants)
        return sorted(tenants, key=lambda t: (t.id != "default", t.name))

    def get(self, tenant_id: str) -> Tenant | None:
        from ..models.base import get_meta_session
        from ..models.core import Tenant as TenantModel

        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            return self._row_to_tenant(row) if row else None
        finally:
            session.close()

    def exists(self, tenant_id: str) -> bool:
        return self.get(tenant_id) is not None

    def create(self, tenant_id: str, name: str, description: str = "", database_url: str = "") -> Tenant | None:
        import time as _time
        from ..models.base import get_meta_session
        from ..models.core import Tenant as TenantModel

        session = get_meta_session()
        try:
            existing = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if existing:
                return None
            row = TenantModel(
                tenant_id=tenant_id,
                name=name,
                description=description,
                database_url=database_url,
                created_at=_time.strftime("%Y-%m-%d %H:%M:%S"),
            )
            session.add(row)
            session.commit()
            logger.info(f"空间已创建: id={tenant_id}, name={name}")
            return self._row_to_tenant(row)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def update(self, tenant_id: str, name: str | None = None,
               description: str | None = None, database_url: str | None = None,
               features: dict | None = None,
               skill_packs: dict | None = None,
               mcp_ext: dict | None = None) -> Tenant | None:
        import time as _time
        from ..models.base import get_meta_session
        from ..models.core import Tenant as TenantModel

        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            if name is not None:
                row.name = name
            if description is not None:
                row.description = description
            if database_url is not None:
                row.database_url = database_url
            if features is not None:
                # 🔴 **按键合并，不是整体替换**（设计稿 §8.2.1）。
                # 整体替换 = 前端只传 {crawl: false} 就把另外两个键抹掉；
                # 而「抹掉」在读取侧 = 缺键 = **开** ⇒ 用户想关爬虫，结果把
                # 数据问答和智能提取一起"打开"了。同一族坑在 alert_channels 出现过一次。
                merged = dict(row.features) if row.features else {}
                merged.update(features)
                row.features = merged
            if skill_packs is not None:
                # ④ 技能包：同样**按键合并**。注意方向与 features 相反——这里多出来的键是
                # 「装了东西」，少键 = 没装。整体替换会让「装 A 包」把「已装 B 包」的记录抹掉，
                # 表现是**另一个包凭空变成未安装**（内容行还在库里，但列表里查不到、也卸不掉）。
                merged_packs = dict(row.skill_packs) if row.skill_packs else {}
                merged_packs.update(skill_packs)
                row.skill_packs = merged_packs
            if mcp_ext is not None:
                # ⑤ 外部工具开关：同样**按键合并**（缺键 = 关）。
                # ⚠️ 本键与另两个不同的一点：它的"整体替换"不会造成静默开通，
                # 但会**静默关掉**（替换成 {} ⇒ 缺键 ⇒ 关）—— 表现为"管理员改了别的空间，
                # 这个空间的外部工具莫名其妙没了"。所以照样合并。
                # 🔴 **本条的"缺键 = 关"只适用于 `enabled`**：两个子键 `disabled_skills` /
                # `disabled_tools` 都是**停用表**（缺键 = 开），合并语义对它们没有
                # "保守方向"可言，但它们与 enabled 同进同出（调用方要么都发、要么都不发）。
                # ⚠️ 合并是**顶层按键**的 ⇒ 传了某张停用表就是**整块替换**，
                # 而"从数组里删掉一项"正是取消停用的唯一手段（见 tenant_routes 的注释）。
                # 🔴 两张停用表**各管各的整块替换**：只传 `disabled_skills` 的调用方
                # 不该动到 `disabled_tools`（反之亦然）—— 这是顶层合并自动给的，
                # 别为了"一次写全"把两个数组合并成一个。
                merged_ext = dict(row.mcp_ext) if row.mcp_ext else {}
                merged_ext.update(mcp_ext)
                row.mcp_ext = merged_ext
            row.updated_at = _time.strftime("%Y-%m-%d %H:%M:%S")
            session.commit()
            logger.info(f"空间已更新: id={tenant_id}")
            return self._row_to_tenant(row)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def remove_skill_packs(self, tenant_id: str, pack_ids: list[str]) -> Tenant | None:
        """从 `tenants.skill_packs` 里**删掉点名的键**（④ 技能包卸载）。

        🔴 为什么卸载不能走 `update()`：那个方法的语义是**按键合并**（`merged.update(...)`），
        只能加键、改值，**删不掉键**。把 `{pack_id: None}` 塞进去只会留一个值为 None 的键，
        下游 `packs_of` 拿到它仍判定「装了」（键存在），表现是**卸载后刷新页面又变回已安装**。
        所以卸载必须有这个只做 `pop` 的专用方法。

        不存在的键静默忽略（卸载未装过的包要幂等，不能报错）。
        租户不存在返回 None。
        """
        import time as _time
        from ..models.base import get_meta_session
        from ..models.core import Tenant as TenantModel

        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            current = dict(row.skill_packs) if row.skill_packs else {}
            for pid in pack_ids:
                current.pop(pid, None)
            row.skill_packs = current
            row.updated_at = _time.strftime("%Y-%m-%d %H:%M:%S")
            session.commit()
            logger.info(f"空间技能包已卸载: id={tenant_id}, packs={pack_ids}")
            return self._row_to_tenant(row)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def delete(self, tenant_id: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.core import Tenant as TenantModel

        if tenant_id == "default":
            return False

        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return False
            # 检查是否有用户
            from ..models.core import User as UserModel
            user_count = session.query(UserModel).filter(
                UserModel.tenant_id == tenant_id,
            ).count()
            if user_count > 0:
                return False
            session.delete(row)
            session.commit()
            logger.info(f"空间已删除: id={tenant_id}")
            _purge_agent_memory(tenant_id)
            _purge_agent_attachments(tenant_id)
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def user_count(self, tenant_id: str) -> int:
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel

        session = get_meta_session()
        try:
            return session.query(UserModel).filter(
                UserModel.tenant_id == tenant_id,
            ).count()
        finally:
            session.close()


# ── 空间注销的级联（设计稿 §13d）─────────────────────────────────────

def _purge_agent_memory(tenant_id: str) -> None:
    """空间注销后清掉它的长期记忆：**表 + 向量集合两处**，缺一处都是坑（§13d）。

    🔴 **为什么挂在这里而不是路由里**：与 `conversation_store.delete()` 同一条理由
    ——**入口不止一个**，放路由 ⇒ 第二个入口（脚本 / 将来的批量注销）必然漏掉，
    而漏掉的表现是「空间已经不存在了，它的记忆还在库里等着 id 被复用」。

    🔴 **只在这个空间的那一行 `tenants` 真删掉（commit 之后）才调**：本函数不做存活
    校验，调用时机就是唯一那道判断。⚠️ 也别挪到 `session.delete(row)` 之前 ——
    中间任何一步失败都会变成"空间还在、记忆没了"。

    ⚠️ **整个函数绝不外抛**（两个被调方各自也吞异常，这里是第二道）：调用方已经把
    空间删成功了，为一次清理失败抛出去 ⇒ 界面报失败而空间其实没了。
    """
    try:
        # 懒 import：`utils` 是底层，⛔ 别在模块顶部把 agent 那一坨拖进来
        # （同本文件其它方法里 `from ..models.core import ...` 的姿势）。
        from ..agent.memory_index import purge_tenant as purge_vectors
        from ..agent.memory_store import purge_tenant as purge_rows

        rows = purge_rows(tenant_id)
        # 🔴 顺序固定：**先表、后集合**。反过来的失败后果不对称，见 `memory_index.purge_tenant`。
        vectors = purge_vectors(tenant_id)
        logger.info("空间注销级联：记忆行 %d 条、向量集合 %s（space=%s）",
                    rows, "已删" if vectors else "未删/不存在", tenant_id)
    except Exception as e:  # noqa: BLE001
        logger.warning("空间注销级联失败（记忆残留，space=%s）: %s", tenant_id, e)


def _purge_agent_attachments(tenant_id: str) -> None:
    """空间注销后清掉它的**会话附件**：表 + `data/{tenant}/agent_attach/` **两处**。

    🔴 **为什么是独立的一个函数、⛔ 不并进上面那条记忆的**：记忆与附件的生命周期
    规则**不同**（附件随对话与 TTL 走，记忆是长期资产），错误也在两处 `purge_tenant`
    里各自处理。合并成一个 `_purge_agent_data` 会让"给附件加一条清理规则"看起来像
    在改记忆的逻辑 —— 而这两样东西的失败后果差别很大（记忆残留是串数据，
    附件残留主要是垃圾 + 磁盘占用）。**共用的是时机与纪律，不是范围。**

    🔴 **时机与记忆逐字相同**：只在 `tenants` 那一行真删掉（`commit()` 之后）才调、
    本函数不存活校验、绝不外抛（调用方已经把空间删成功了，抛出去 ⇒ 界面报失败
    而空间其实没了）。

    🔴 **顺序**：被调方内部是**先表、后文件**（`attachments.purge_tenant`），
    ⛔ 别在这里调换成先删目录 —— 表在文件不在会让"界面显示已就绪、下载 404"。
    """
    try:
        # 懒 import：`utils` 是底层，⛔ 别在模块顶部把 agent 那一坨拖进来。
        from ..agent.attachments import purge_tenant as purge_files

        rows = purge_files(tenant_id)
        logger.info("空间注销级联：附件行 %d 条（space=%s）", rows, tenant_id)
    except Exception as e:  # noqa: BLE001
        logger.warning("空间注销级联失败（附件残留，space=%s）: %s", tenant_id, e)


# ── 全局单例 ─────────────────────────────────────────────────────────────

_store: TenantStore | None = None
_lock = threading.Lock()


def get_tenant_store() -> TenantStore:
    global _store
    with _lock:
        if _store is None:
            _store = TenantStore()
        return _store


def tenant_ids_with_names(tenant_ids: list[str]) -> list[dict]:
    """把租户 id 列表转成 [{id, name}]，供前端空间切换器显示名称。

    name 来自 tenants 表；查不到时回退用 id（default 回退为「默认空间」）。
    """
    store = get_tenant_store()
    out = []
    for tid in tenant_ids:
        t = store.get(tid)
        name = t.name if (t and t.name) else ("默认空间" if tid == "default" else tid)
        out.append({"id": tid, "name": name})
    return out
