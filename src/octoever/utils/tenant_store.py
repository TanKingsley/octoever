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
    # 「技能」记录 {skill_id: {name, instruction, triggers, ...}}（触发式提示词片段）。
    # 原始值，**可能缺键** —— 🔴 判定一律走 utils/tenant_skills.skills_of，
    # 那里的归一方向与 skill_packs **相同**（缺键 = 空集）、与 features **相反**。
    # ⚠️ 与 skill_packs 只差一个词：前者是**内容包**的装载记录，后者是**提示词片段**。
    skills: dict = field(default_factory=dict)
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
            skills=dict(row.skills) if getattr(row, "skills", None) else {},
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
               skills: dict | None = None) -> Tenant | None:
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
            if skills is not None:
                # 「技能」：同样**按键合并**，方向与 features 相反（多出来的键 = 存了东西）。
                # 整体替换会让「保存技能 B」把「技能 A」的记录抹掉，表现是
                # **另一条技能凭空消失**（用户会以为自己没保存上，反复重试）。
                merged_skills = dict(row.skills) if row.skills else {}
                merged_skills.update(skills)
                row.skills = merged_skills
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

    def remove_skills(self, tenant_id: str, skill_ids: list[str]) -> Tenant | None:
        """从 `tenants.skills` 里**删掉点名的键**（技能删除）。

        🔴 与上面的 `remove_skill_packs` 是同款专用方法，**理由完全相同**：
        `update()` 的语义是按键合并（`merged.update(...)`），只能加键、改值，
        **删不掉键**。把 `{skill_id: None}` 塞进去只会留一个值为 `None` 的键，
        下游 `skills_of` 拿到它仍判定「存在」（键在），
        表现是**删完刷新页面又回来了**。所以删除必须有这个只做 `pop` 的方法。

        （两条方法看着像重复代码 —— 但它们的操作对象是**两个不同且默认值语义
        各自独立**的列，合并成一个共用方法反而会让「改哪一列」这件事变隐晦。）

        不存在的键静默忽略（删除已删的要幂等，不能报错）。租户不存在返回 None。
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
            current = dict(row.skills) if row.skills else {}
            for sid in skill_ids:
                current.pop(sid, None)
            row.skills = current
            row.updated_at = _time.strftime("%Y-%m-%d %H:%M:%S")
            session.commit()
            logger.info(f"空间技能已删除: id={tenant_id}, skills={skill_ids}")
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
