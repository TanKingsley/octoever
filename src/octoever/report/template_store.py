"""自定义报告模板的读写 + **材料化**（S4）。

## 「跟随模板」与「fork」是两件不同的事，别混谈

- **模板**（本模块）：本空间把某个出厂模板另存出来的一份结构。它是**活**的 ——
  改它，所有**跟随**它的计划下一期就跟着变。
- **计划**（`plan_store`）：`spec_override` 空 = **跟随模板**；非空 = **fork**
  （计划自己钉住了一份结构，模板怎么改都不影响它）。

🔴 所以 `resolve_for_tenant` 是**唯一**的解析入口：先出厂、后自定义、最后叠计划
覆盖。⛔ 别在调用点各自 `get_report()` + `apply_override()` —— 那样自定义模板
在那条路上就是"不存在"，而界面上明明选得出来。

## 自定义模板存的是**差量**，不是材料化后的整份 spec

见 `models/report_template.py` 的三条。材料化 = `apply_override(出厂, 差量)`，
每读一次现算一次：出厂模板改了依赖模块/视觉档，自定义模板会跟着走，
而**结构**由差量钉死。
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import datetime

logger = logging.getLogger(__name__)

#: 一个空间最多能存多少份自定义模板。
MAX_CUSTOM_TEMPLATES = 20

#: 名字上限（列表里一行放得下；也挡住"整段说明塞进名字"）。
MAX_NAME_LEN = 60

#: 自定义模板 id 的前缀。🔴 它是**判据**：解析顺序"先出厂、后自定义"，
#: 万一同 id，自定义那份永远取不到且**零报错**。
CUSTOM_ID_PREFIX = "tpl_"

_NAME_BAD_RE = re.compile(r"[\x00-\x1f\x7f]")


class TemplateError(ValueError):
    """名字/结构/配额不合规 —— 调用方一律转成 **400**（原因原样给人看）。"""


@dataclass
class CustomTemplate:
    id: str = ""
    tenant_id: str = ""
    name: str = ""
    base_id: str = ""
    structure: dict = None  # type: ignore[assignment]
    created_by: str = ""
    created_at: str = ""
    updated_at: str = ""

    def __post_init__(self):
        if self.structure is None:
            self.structure = {}


def _load_json(text, fallback):
    try:
        value = json.loads(text or "")
    except (TypeError, ValueError):
        return fallback
    return value if isinstance(value, type(fallback)) else fallback


def _row_to_template(row) -> CustomTemplate:
    return CustomTemplate(
        id=row.id,
        tenant_id=row.tenant_id or "",
        name=row.name or "",
        base_id=row.base_id or "",
        structure=_load_json(row.structure_json, {}),
        created_by=row.created_by or "",
        created_at=(row.created_at.strftime("%Y-%m-%d %H:%M:%S")
                    if row.created_at else ""),
        updated_at=(row.updated_at.strftime("%Y-%m-%d %H:%M:%S")
                    if row.updated_at else ""),
    )


# ── 校验 ──────────────────────────────────────────────────────

def clean_name(raw: str, *, tenant_id: str = "", skip_id: str = "") -> str:
    """模板显示名。🔴 与出厂模板**同名**要拒：

    选模板的下拉里两行同名叫「周报」，用户分不出哪一行是会跟着改的那一份 ——
    而选错的后果是"我明明改了模板，报告却没变"（或反过来）。
    """
    name = str(raw or "").strip()
    if not name:
        raise TemplateError("模板名字不能为空")
    if len(name) > MAX_NAME_LEN:
        raise TemplateError(f"模板名字太长（上限 {MAX_NAME_LEN} 字）")
    if _NAME_BAD_RE.search(name):
        raise TemplateError("模板名字里有控制字符")
    from .spec import REPORTS

    for spec in REPORTS.values():
        if spec.name.strip() == name:
            raise TemplateError(f"「{name}」与出厂模板同名，请换一个名字")
    if tenant_id:
        for other in ReportTemplateStore(tenant_id).list():
            if other.id != skip_id and other.name == name:
                raise TemplateError(f"本空间已经有叫「{name}」的自定义模板")
    return name


def check_structure(base, structure) -> dict:
    """结构差量的形状校验 —— 直接借 `apply_override`（**同一个**校验器）。

    🔴 保存时校验一次、材料化时还会再校验一次：出厂模板日后改名会让差量里的
    同名继承落到"没有这个槽位"，那时该**如实失败**，⛔ 不是悄悄给一个空槽位。
    """
    from .spec import SpecOverrideError, apply_override

    if not isinstance(structure, dict) or not structure:
        raise TemplateError("自定义结构必须是非空对象")
    try:
        apply_override(base, structure)
    except SpecOverrideError as e:
        raise TemplateError(f"自定义结构不合法：{e}") from None
    return structure


# ── 材料化 + 解析 ─────────────────────────────────────────────

def materialize(tpl: CustomTemplate):
    """自定义模板 → `ReportSpec`。结构坏了 / 出厂模板没了 ⇒ 抛 `TemplateError`。

    ⚠️ `version` **保持出厂那一版**：`spec._VERSION_RE` 只认 `1.0.0` 这种形状，
    往里拼 `+t3` 会在别处（`validate_registry` 的同族校验）炸；修订痕迹由
    `updated_at` 承担。
    """
    from dataclasses import replace

    from .spec import SpecOverrideError, apply_override, get_report

    base = get_report(tpl.base_id)
    if base is None:
        raise TemplateError(f"基础出厂模板「{tpl.base_id}」已不存在")
    try:
        spec = apply_override(base, tpl.structure or {})
    except SpecOverrideError as e:
        raise TemplateError(f"自定义结构不合法：{e}") from None
    return replace(spec, id=tpl.id, name=tpl.name)


def resolve_for_tenant(tenant_id: str, report_id: str, override: dict | None = None
                       ) -> tuple[object | None, str]:
    """`(生效模板, 错误原因)` —— 全仓报告链路的**唯一**解析入口。

    顺序：**出厂模板 → 本空间自定义模板 → 叠加计划/请求上的结构覆盖**。
    🔴 先出厂再自定义：出厂 id 是常量，自定义 id 带 `tpl_` 前缀，两者理论上不会撞；
    真撞了也必须让出厂那份赢（否则改一次出厂模板会突然"变脸"）。

    ⚠️ 错误原因**必须被调用方当真**：计划到点跑的时候，结构坏了要么如实失败，
    ⛔ 绝不能悄悄回落到出厂结构。
    """
    from .spec import SpecOverrideError, apply_override, get_report

    rid = str(report_id or "").strip()
    spec = get_report(rid)
    if spec is None:
        tpl = ReportTemplateStore(tenant_id).get(rid)
        if tpl is None:
            return None, f"模板不存在：{rid}"
        try:
            spec = materialize(tpl)
        except TemplateError as e:
            return None, f"自定义模板「{tpl.name}」不可用：{e}"
    if not override:
        return spec, ""
    try:
        return apply_override(spec, override), ""
    except SpecOverrideError as e:
        return None, f"自定义结构不合法：{e}"


# ── store ─────────────────────────────────────────────────────

class ReportTemplateStore:
    def __init__(self, tenant_id: str):
        self._tenant_id = tenant_id or ""

    # ── 读 ────────────────────────────────────────────────────

    def list(self) -> list[CustomTemplate]:
        from ..models.base import get_meta_session
        from ..models.report_template import ReportTemplate as Model

        session = get_meta_session()
        try:
            rows = (session.query(Model)
                    .filter(Model.tenant_id == self._tenant_id)
                    .order_by(Model.created_at.asc(), Model.id.asc()).all())
            return [_row_to_template(r) for r in rows]
        except Exception as e:  # noqa: BLE001 —— 读面失败 = 没有自定义模板，不抛
            logger.warning(f"[report] 自定义模板读取失败: {e}")
            return []
        finally:
            session.close()

    def get(self, template_id: str) -> CustomTemplate | None:
        from ..models.base import get_meta_session
        from ..models.report_template import ReportTemplate as Model

        tid = str(template_id or "").strip()
        if not tid:
            return None
        session = get_meta_session()
        try:
            row = (session.query(Model)
                   .filter(Model.id == tid, Model.tenant_id == self._tenant_id)
                   .first())
            return _row_to_template(row) if row else None
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[report] 自定义模板读取失败（id={tid}）: {e}")
            return None
        finally:
            session.close()

    # ── 写 ────────────────────────────────────────────────────

    def create(self, *, base_id: str, name: str, structure: dict,
               created_by: str = "") -> CustomTemplate:
        """另存一份。不合法 ⇒ `TemplateError`（调用方转 400）。"""
        from ..models.base import get_meta_session
        from ..models.report_template import ReportTemplate as Model
        from .spec import get_report

        base = get_report(str(base_id or "").strip())
        if base is None:
            # 🔴 只许从**出厂**模板另存：链式继承答不出「这一份到底继承了什么」。
            raise TemplateError(
                f"「{base_id}」不是出厂模板，不能作为另存的基础（请直接改它本身）")
        clean = clean_name(name, tenant_id=self._tenant_id)
        check_structure(base, structure)
        if len(self.list()) >= MAX_CUSTOM_TEMPLATES:
            raise TemplateError(
                f"自定义模板最多 {MAX_CUSTOM_TEMPLATES} 份，请先删掉不再用的")

        tid = CUSTOM_ID_PREFIX + uuid.uuid4().hex[:12]
        from .spec import REPORTS

        while tid in REPORTS:  # 理论上不可能；真撞了就是"存进去取不到"
            tid = CUSTOM_ID_PREFIX + uuid.uuid4().hex[:12]

        now = datetime.now()
        session = get_meta_session()
        try:
            session.add(Model(
                id=tid, tenant_id=self._tenant_id, name=clean,
                base_id=base.id,
                structure_json=json.dumps(structure, ensure_ascii=False),
                created_by=created_by or "", created_at=now, updated_at=now))
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
        return CustomTemplate(id=tid, tenant_id=self._tenant_id, name=clean,
                              base_id=base.id, structure=structure,
                              created_by=created_by or "",
                              created_at=now.strftime("%Y-%m-%d %H:%M:%S"),
                              updated_at=now.strftime("%Y-%m-%d %H:%M:%S"))

    def update(self, template_id: str, *, name: str | None = None,
               structure: dict | None = None) -> CustomTemplate | None:
        """改名字 / 改结构。不存在 ⇒ `None`；不合法 ⇒ `TemplateError`。

        🔴 改结构**不影响任何已保存的模板字段以外的计划**：跟随态的计划下一期就
        用新结构（这是验收②），fork 态的计划用的是自己的 `spec_override`，不受影响。
        """
        from ..models.base import get_meta_session
        from ..models.report_template import ReportTemplate as Model
        from .spec import get_report

        tpl = self.get(template_id)
        if tpl is None:
            return None
        base = get_report(tpl.base_id)
        if base is None:
            raise TemplateError(
                f"基础出厂模板「{tpl.base_id}」已不存在，请删掉这份自定义模板后重建")
        data: dict = {"updated_at": datetime.now()}
        if name is not None:
            data["name"] = clean_name(name, tenant_id=self._tenant_id,
                                      skip_id=tpl.id)
        if structure is not None:
            check_structure(base, structure)
            data["structure_json"] = json.dumps(structure, ensure_ascii=False)

        session = get_meta_session()
        try:
            row = (session.query(Model)
                   .filter(Model.id == tpl.id, Model.tenant_id == self._tenant_id)
                   .first())
            if row is None:
                return None
            for key, value in data.items():
                setattr(row, key, value)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
        return self.get(tpl.id)

    def delete(self, template_id: str) -> bool:
        """删一份。⛔ 不做级联：**引用了它的计划**由调用方先查再拒。"""
        from ..models.base import get_meta_session
        from ..models.report_template import ReportTemplate as Model

        session = get_meta_session()
        try:
            row = (session.query(Model)
                   .filter(Model.id == str(template_id or "").strip(),
                           Model.tenant_id == self._tenant_id)
                   .first())
            if row is None:
                return False
            session.delete(row)
            session.commit()
            return True
        except Exception as e:  # noqa: BLE001
            session.rollback()
            logger.warning(f"[report] 自定义模板删除失败（id={template_id}）: {e}")
            return False
        finally:
            session.close()


def plans_using(tenant_id: str, template_id: str) -> list[str]:
    """引用了这份自定义模板的计划**名字**（删模板前必须为空）。

    🔴 不拦的后果：模板一删，那些计划每一期都以「模板不存在」失败 —— 而用户是在
    "清理模板列表"，根本没想到会碰到定期报告。
    """
    from .plan_store import get_plan_store

    tid = str(template_id or "").strip()
    return [p.name or p.id for p in get_plan_store(tenant_id).list()
            if (p.report_id or "").strip() == tid]
