"""
洞察 Prompt 模板存储 —— 支持 JSON 文件和 MySQL 两种后端。
"""

from __future__ import annotations

import json
import threading
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from ..config import settings
from .prompts import INTERPRET_SYSTEM_PROMPT, FOLLOWUP_SYSTEM_PROMPT

BUILTIN_DEFAULT = "builtin_default"

BUILTIN_TEMPLATES = {
    BUILTIN_DEFAULT: {
        "id": BUILTIN_DEFAULT, "name": "默认通用",
        "description": "适用于所有场景的通用业务洞察风格",
        "insight_system_prompt": INTERPRET_SYSTEM_PROMPT,
        "followup_system_prompt": FOLLOWUP_SYSTEM_PROMPT,
        "is_default": True, "json_format": True,
        "json_template": '{"cards":[{"title":"核心结论","body":"[一句话总结最重要的发现]"},{"title":"关键发现","body":"[列出数据分析中的关键发现, 每条用 - 开头]"},{"title":"数据摘要","body":"[列出统计摘要: 总记录数/时间范围等]"},{"title":"需要关注","body":"[列出需要关注的异常或风险点]"}]}',
    },
    "builtin_finance": {
        "id": "builtin_finance", "name": "财务分析",
        "description": "侧重数字精度、同比环比、成本收益，适合财务/经营分析",
        "insight_system_prompt": (
            "你是一位资深财务分析师。将 SQL 查询结果转化为精确的财务洞察，用中文输出。\n\n"
            "## 准则\n1. **结论先行**：用一句话总结核心财务指标。\n"
            "2. **关键指标**：列出收入、成本、利润、增长率等核心数字，标注同比/环比变化。\n"
            "3. **异常检测**：识别异常波动、超预算项，给出预警。\n"
            "4. **精确到分**：金额保留 2 位小数，百分比保留 1 位。\n"
            "5. **主动洞察**：额外检查成本异常飙升、毛利率骤降、连续亏损等项目，如有发现末尾加 `📌 需要关注` 段落。\n"
            "6. **格式**：使用 markdown，`**粗体**` 标注关键数字，`- ` 列出要点。\n"
        ),
        "followup_system_prompt": FOLLOWUP_SYSTEM_PROMPT,
        "is_default": False, "json_format": True,
        "json_template": '{"cards":[{"title":"核心结论","body":"一句话总结"},{"title":"关键指标","body":"- 收入：xxx\\n- 成本：xxx\\n- 利润：xxx"},{"title":"异常检测","body":"- 异常项"},{"title":"需要关注","body":"- 关注点"}]}',
    },
    "builtin_ops": {
        "id": "builtin_ops", "name": "运营分析",
        "description": "侧重用户行为、转化漏斗、增长趋势，适合产品/运营分析",
        "insight_system_prompt": (
            "你是一位资深运营数据分析师。将 SQL 查询结果转化为可执行的运营洞察，用中文输出。\n\n"
            "## 准则\n1. **结论先行**：用一句话点出核心运营指标表现。\n"
            "2. **用户视角**：从用户行为、留存、转化角度解读数据。\n"
            "3. **趋势判断**：标注上升/下降趋势，给出可能原因。\n"
            "4. **行动建议**：每条发现附带 1 句可执行建议。\n"
            "5. **主动洞察**：额外检查留存骤降、转化漏斗某环节异常、新增用户质量下滑等，如有发现末尾加 `📌 需要关注` 段落。\n"
            "6. **格式**：使用 markdown，`**粗体**` 标注关键数字，`- ` 列出要点。\n"
        ),
        "followup_system_prompt": FOLLOWUP_SYSTEM_PROMPT,
        "is_default": False, "json_format": True,
        "json_template": '{"cards":[{"title":"核心结论","body":"一句话总结"},{"title":"用户洞察","body":"- 用户指标1\\n- 用户指标2"},{"title":"趋势判断","body":"- 趋势1"},{"title":"行动建议","body":"- 建议1"}]}',
    },
    "builtin_brief": {
        "id": "builtin_brief", "name": "简洁摘要",
        "description": "极简风格，只输出结论 + 3 条以内关键数字",
        "insight_system_prompt": (
            "你是一位数据分析助手。用最简洁的语言总结 SQL 查询结果，用中文输出。\n\n"
            "## 准则\n1. 一句话结论。\n2. 不超过 3 条关键数字。\n3. 不输出多余文字，不输出标题。\n"
        ),
        "followup_system_prompt": FOLLOWUP_SYSTEM_PROMPT,
        "is_default": False, "json_format": True,
        "json_template": '{"cards":[{"title":"结论","body":"一句话总结，包含3条以内关键数字"}]}',
    },
}


@dataclass
class InsightTemplate:
    """洞察 Prompt 模板。"""
    id: str
    name: str
    description: str = ""
    insight_system_prompt: str = ""
    followup_system_prompt: str = ""
    is_default: bool = False
    json_format: bool = False
    json_template: str = ""
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "InsightTemplate":
        defaults = {"is_default": False, "json_format": False}
        return cls(**{k: d.get(k, defaults.get(k, ""))
                      for k in cls.__dataclass_fields__.keys()})



class InsightTemplateStore:
    """洞察模板存储（MySQL octoever_meta）。

    内置模板（builtin_*）始终在内存中提供，不持久化到 DB。
    """

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id
        self._lock = threading.Lock()
        self._templates: dict[str, InsightTemplate] = {}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            self._load()
            self._loaded = True

    def _load(self) -> None:
        from ..models.base import get_meta_session
        from ..models.nl2sql import InsightTemplate as ITModel

        session = get_meta_session()
        try:
            rows = session.query(ITModel).filter(
                ITModel.tenant_id == self._tenant_id,
            ).all()
            self._templates = {}
            for r in rows:
                tpl = InsightTemplate(
                    id=r.id, name=r.name or "", description=r.description or "",
                    insight_system_prompt=r.insight_system_prompt or "",
                    followup_system_prompt=r.followup_system_prompt or "",
                    is_default=bool(r.is_default), json_format=bool(r.json_format),
                    json_template=r.json_template or "",
                    created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                    updated_at=r.updated_at.strftime("%Y-%m-%d %H:%M:%S") if r.updated_at else "",
                )
                self._templates[tpl.id] = tpl
        finally:
            session.close()

        # Merge builtins
        for tid, tdata in BUILTIN_TEMPLATES.items():
            if tid not in self._templates:
                self._templates[tid] = InsightTemplate.from_dict(tdata)
            else:
                bt = InsightTemplate.from_dict(tdata)
                self._templates[tid].json_template = bt.json_template
                self._templates[tid].json_format = bt.json_format

    def list_all(self) -> list[InsightTemplate]:
        self._ensure_loaded()
        with self._lock:
            return sorted(self._templates.values(), key=lambda t: (not t.is_default, t.name))

    def get(self, template_id: str) -> InsightTemplate | None:
        self._ensure_loaded()
        with self._lock:
            return self._templates.get(template_id)

    def get_default(self) -> InsightTemplate:
        self._ensure_loaded()
        with self._lock:
            for t in self._templates.values():
                if t.is_default:
                    return t
            return self._templates.get(BUILTIN_DEFAULT,
                                       InsightTemplate.from_dict(BUILTIN_TEMPLATES[BUILTIN_DEFAULT]))

    def create(self, name: str, description: str = "",
               insight_system_prompt: str = "",
               followup_system_prompt: str = "",
               json_format: bool = False,
               json_template: str = "") -> InsightTemplate:
        import time as _time
        from ..models.base import get_meta_session
        from ..models.nl2sql import InsightTemplate as ITModel

        self._ensure_loaded()
        tpl_id = uuid.uuid4().hex[:12]
        now = _time.strftime("%Y-%m-%d %H:%M:%S")

        session = get_meta_session()
        try:
            row = ITModel(
                id=tpl_id, tenant_id=self._tenant_id, name=name,
                description=description, insight_system_prompt=insight_system_prompt,
                followup_system_prompt=followup_system_prompt or FOLLOWUP_SYSTEM_PROMPT,
                is_default=False, json_format=json_format,
                json_template=json_template, created_at=now, updated_at=now,
            )
            session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        tpl = InsightTemplate(
            id=tpl_id, name=name, description=description,
            insight_system_prompt=insight_system_prompt,
            followup_system_prompt=followup_system_prompt or FOLLOWUP_SYSTEM_PROMPT,
            json_format=json_format, json_template=json_template,
            created_at=now, updated_at=now,
        )
        with self._lock:
            self._templates[tpl.id] = tpl
        return tpl

    def update(self, template_id: str, **kwargs) -> InsightTemplate | None:
        import time as _time
        from ..models.base import get_meta_session
        from ..models.nl2sql import InsightTemplate as ITModel

        self._ensure_loaded()
        if template_id.startswith("builtin_"):
            return None

        now = _time.strftime("%Y-%m-%d %H:%M:%S")
        session = get_meta_session()
        try:
            row = session.query(ITModel).filter(
                ITModel.id == template_id,
                ITModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return None
            for k, v in kwargs.items():
                if hasattr(row, k) and v is not None:
                    setattr(row, k, v)
            row.updated_at = now
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            tpl = self._templates.get(template_id)
            if tpl:
                for k, v in kwargs.items():
                    if hasattr(tpl, k) and v is not None:
                        setattr(tpl, k, v)
                tpl.updated_at = now
                return tpl
        return None

    def delete(self, template_id: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.nl2sql import InsightTemplate as ITModel

        if template_id.startswith("builtin_"):
            return False
        self._ensure_loaded()

        session = get_meta_session()
        try:
            row = session.query(ITModel).filter(
                ITModel.id == template_id,
                ITModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return False
            session.delete(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            self._templates.pop(template_id, None)
        return True

    def set_default(self, template_id: str) -> bool:
        import time as _time
        from ..models.base import get_meta_session
        from ..models.nl2sql import InsightTemplate as ITModel

        self._ensure_loaded()
        if template_id not in self._templates:
            return False
        if template_id.startswith("builtin_"):
            # Builtin set_default: memory only, no DB write
            with self._lock:
                for t in self._templates.values():
                    t.is_default = False
                self._templates[template_id].is_default = True
            return True

        session = get_meta_session()
        try:
            session.query(ITModel).filter(
                ITModel.tenant_id == self._tenant_id,
            ).update({"is_default": False})
            row = session.query(ITModel).filter(
                ITModel.id == template_id,
            ).first()
            if row:
                row.is_default = True
                row.updated_at = _time.strftime("%Y-%m-%d %H:%M:%S")
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            for t in self._templates.values():
                t.is_default = False
            self._templates[template_id].is_default = True
        return True


# ── 全局单例 ─────────────────────────────────────────────────────────────

_stores: dict[str, InsightTemplateStore] = {}
_lock = threading.Lock()


def get_insight_template_store(tenant_id: str = "default") -> InsightTemplateStore:
    with _lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = InsightTemplateStore(tenant_id=tenant_id)
        return _stores[tenant_id]
