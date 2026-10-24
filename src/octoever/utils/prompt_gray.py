"""平台级「提示词灰度」配置（P1-2）—— 存 `platform_settings['prompt_gray']`，零新表。

## 形态

```json
{"template_id": "builtin_zh", "tenant_ids": ["t1", "t2"],
 "system_prompt": "……候选正文……", "user_prompt": "问题：{question}……"}
```

- `template_id` 为空 ⇒ **关闭**（正文一并视为不存在）。⛔ 不另加 `enabled` 布尔：
  两个真值源一旦不一致，就会出现"开关写着开、正文却是空的"这种谁也说不清的状态。
- `template_id` 只能指向**内置模板**（`prompt/store.py::BUILTIN_PRESETS`）。灰度是
  「平台要改内置模板」的试验通道；空间自建模板不需要灰度 —— 它本来就只属于那个空间、
  选中即生效。
- 正文**存在配置里、可在界面上编辑**（本批从"代码常量"改过来）：调提示词是文字实验，
  要反复改很多版；若每版都要求改 Python 并发版，这个功能实际上没人会用。
- 🔴 **读不出来 = 不灰度**（回退稳定版）。灰度是额外风险开关，配置坏了必须往保守方向倒
  （与 [[tenant-capability-switch-design]] 的缺键=开相反：那边缺键=放行，这边缺键=不使用候选）。
- ⚠️ **故意不缓存**：读路径是每问一次的 `get_default()`，但只是一次主键查询
  （`platform_settings` 的 PK）。缓存省不了多少，却会让"移出白名单"延迟生效 ——
  而**回滚必须立刻看得见**，这正是灰度的全部意义。

## 占位符校验（唯一的"静默失效"入口）

模板渲染是 `text.format(**vars)`：**未知占位符会抛 KeyError，然后被渲染层静默回落成
默认提示词**（`llm/langchain_agent.py`）。也就是说候选里写错一个 `{schem_prompt}`，
结果是"灰度显示已开启、实际一个字都没生效"，两端零报错。⇒ 保存时必须把
未知占位符挡在门外（400）。反向**不**校验"必须包含 schema_prompt"：渲染层会自动补齐，
缺它不是错误。

## 归属

本配置是**平台级**的（没有 tenant_id 维度）；只有超管能读写（`admin/prompt_gray_routes.py`）。
空间自己换默认模板仍走原路径（`is_default`），本模块不覆盖"空间已自选默认"的情形 ——
候选只对那些还在用内置默认模板的空间生效，这是刻意的：自选过默认 = 已经主动退出灰度。
"""

from __future__ import annotations

import json
import logging
import re

logger = logging.getLogger(__name__)

#: `platform_settings` 的键。改名 = 数据迁移，⛔ 别改。
KEY = "prompt_gray"

#: 试点空间上限（防一次勾几千个把灰度变成全量；超出请发版）。
MAX_TENANTS = 200

#: 正文长度上限（内置模板本文只有几 KB；这个上限只防误粘贴整篇文档）。
MAX_TEXT = 20000

#: 形如 `{schema_prompt}` 的占位符。`{{` / `}}` 是字面量花括号，先剥掉再匹配。
_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _empty() -> dict:
    return {"template_id": "", "tenant_ids": [], "system_prompt": "", "user_prompt": ""}


def load() -> dict:
    """读当前灰度配置。坏值/缺键/读库失败 ⇒ `_empty()`（不灰度）。"""
    from .settings_store import get_override

    raw = get_override(KEY)
    if not raw:
        return _empty()
    try:
        data = json.loads(raw)
    except Exception as e:  # noqa: BLE001 —— 见模块 docstring：坏配置回退稳定版
        logger.warning(f"prompt_gray 配置不是合法 JSON（按「不灰度」处理）：{e}")
        return _empty()
    if not isinstance(data, dict):
        return _empty()
    template_id = str(data.get("template_id") or "").strip()
    raw_ids = data.get("tenant_ids")
    system_prompt = str(data.get("system_prompt") or "")
    user_prompt = str(data.get("user_prompt") or "")
    # 缺正文视为未开启：老形状（只有 template_id + tenant_ids）读出来也必须是"关闭"，
    # ⛔ 别让一份没有正文的配置把某个空间切成空提示词。
    if not template_id or not isinstance(raw_ids, list) or not system_prompt.strip():
        return _empty()
    tenant_ids = []
    for x in raw_ids:
        s = str(x or "").strip()
        if s and s not in tenant_ids:
            tenant_ids.append(s)
    return {"template_id": template_id, "tenant_ids": tenant_ids,
            "system_prompt": system_prompt, "user_prompt": user_prompt}


def _unknown_placeholders(text: str) -> list[str]:
    """列出模板里**渲染层不认识**的占位符（它们会让整段候选被静默丢弃）。"""
    from ..prompt.store import TEMPLATE_VARIABLES

    cleaned = text.replace("{{", "").replace("}}", "")
    return sorted(set(_PLACEHOLDER_RE.findall(cleaned)) - set(TEMPLATE_VARIABLES))


def save(template_id: str, tenant_ids: list, system_prompt: str = "",
         user_prompt: str = "") -> dict:
    """校验并落库。`template_id` 为空 = 关闭（正文与名单一并清空）。

    抛 `ValueError` 的是**调用方传错**（模板不存在 / 正文为空 / 占位符未知 /
    名单为空 / 超上限），路由转 400。⛔ 别在这里静默纠正：配置写错了要当场说，
    而不是存进去再"看着没反应"。
    """
    from ..prompt.store import BUILTIN_PRESETS
    from .settings_store import set_override

    tid = str(template_id or "").strip()
    if not tid:
        payload = _empty()
    else:
        if tid not in BUILTIN_PRESETS:
            raise ValueError(f"只能灰度内置模板：{tid} 不是内置模板（空间自建模板本来就按空间生效）")
        if not isinstance(tenant_ids, list):
            raise ValueError("tenant_ids 必须是数组")
        ids = []
        for x in tenant_ids:
            s = str(x or "").strip()
            if s and s not in ids:
                ids.append(s)
        if not ids:
            raise ValueError("试点空间不能为空（要关闭灰度请把模板置空）")
        if len(ids) > MAX_TENANTS:
            raise ValueError(f"试点空间最多 {MAX_TENANTS} 个")
        sys_text = str(system_prompt or "")
        usr_text = str(user_prompt or "")
        if not sys_text.strip():
            raise ValueError("候选 System Prompt 不能为空")
        if not usr_text.strip():
            raise ValueError("候选 User Prompt 不能为空")
        if len(sys_text) > MAX_TEXT or len(usr_text) > MAX_TEXT:
            raise ValueError(f"候选正文不能超过 {MAX_TEXT} 字")
        bad = _unknown_placeholders(sys_text) + _unknown_placeholders(usr_text)
        if bad:
            # 🔴 这条不是"格式洁癖"：未知占位符 ⇒ 渲染时 KeyError ⇒ 静默回落默认提示词，
            #    界面显示灰度已开启而实际没生效，两端都不报错。
            raise ValueError(
                f"未知占位符：{', '.join('{' + b + '}' for b in sorted(set(bad)))}"
                "（渲染时会被静默丢弃；可用变量见模板说明）"
            )
        payload = {"template_id": tid, "tenant_ids": ids,
                   "system_prompt": sys_text, "user_prompt": usr_text}

    set_override(KEY, json.dumps(payload, ensure_ascii=False))
    return payload


def enabled_for(template_id: str, tenant_id: str) -> bool:
    """这个空间现在是否走候选。⚠️ 每次调用都读一次库（见模块 docstring：回滚要立刻生效）。"""
    cfg = load()
    return bool(cfg["template_id"]) and cfg["template_id"] == template_id \
        and tenant_id in cfg["tenant_ids"]
