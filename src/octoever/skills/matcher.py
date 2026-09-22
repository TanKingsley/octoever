"""技能匹配与渲染 —— 把命中的技能渲染成一段提示词。

**纯内存、纯函数。** 目录在代码里，租户记录走 `utils/tenant_skills` 的 TTL 缓存，
没有网络、没有 DB 往返、没有 LLM 调用 ⇒ **不引入 `asyncio.wait_for`**
（给纯内存函数加超时是伪安全，只会掩盖真正的慢点）。

🔴 **精度优先于召回，且绝不复用 `SemanticResolver._match_any` 的模糊降级。**
（`semantic/resolver.py` 那条链有「字符集合重叠率」兜底，对中文短词几乎必然误报。）
理由是**代价不对称**：

| | 漏匹配 | 误匹配 |
|---|---|---|
| 术语（语义层） | 少一条定义，模型仍能凭 Schema 生成 → **可恢复** | — |
| **技能** | — | 一段规矩塞进**每一个**无关查询，且它**不在答案里** → **静默、不可见** |

所以这里只做**规范化精确匹配**：CJK 走子串，纯 ASCII 走带词边界的正则。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from .manifest import Skill

logger = logging.getLogger(__name__)

#: 单次注入的技能数上限（按优先级取前 N 条）。
MAX_SKILLS = 5

#: 单次注入的指令正文总字符预算。🔴 超预算的技能**整条跳过，绝不截断** ——
#: 截断可能正好丢掉「……的情况除外」这种限定从句，比不注入**更危险**
#: （模型会自信地执行一条残缺规矩）。跳过至少让行为可预测。
MAX_SKILL_CHARS = 4000

#: 什么时候算「中文」。覆盖基本区 + 扩展 A + 兼容区（够用，且不依赖第三方库）。
_CJK_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿]")

_HEADER = (
    "## 用户技能（本租户的输出约定，必须遵守）\n"
    "以下条目定义输出格式与业务口径。其中的词语是业务口语，**不是表名或列名**；\n"
    "表名与列名一律以上方 Schema 为准。\n"
)


@dataclass
class MatchResult:
    """一次匹配的结果。`prompt` 为空串 = 本次没有技能生效。"""
    prompt: str = ""
    matched: list[Skill] = field(default_factory=list)
    #: 命中了但因预算/条数上限被跳过的技能 id（供排查「为什么没生效」）。
    skipped: list[str] = field(default_factory=list)

    @property
    def names(self) -> list[str]:
        return [s.name for s in self.matched]


def _trigger_hits(question_lower: str, trigger: str) -> bool:
    """单个触发词是否命中。`trigger` 已由 `normalize_triggers` 归一成小写。

    - **含 CJK** → 子串匹配（中文没有词边界，`\b` 在这边不成立）。
    - **纯 ASCII/数字** → 必须带词边界，否则触发词 `in` 会命中 `point of sale`、
      `order` 会命中 `reorder`。这是子串匹配唯一必须打的补丁。
    - **混合**（如 `订单amount`）→ 按 CJK 处理（子串）。
    """
    if _CJK_RE.search(trigger):
        return trigger in question_lower
    return re.search(
        rf"(?<![0-9a-z_]){re.escape(trigger)}(?![0-9a-z_])", question_lower
    ) is not None


def _skill_hits(question_lower: str, skill: Skill) -> bool:
    hits = [_trigger_hits(question_lower, t) for t in skill.triggers]
    if not hits:
        return False
    return all(hits) if skill.match_mode == "all" else any(hits)


def select_skills(question: str, skills: list[Skill]) -> tuple[list[Skill], list[str]]:
    """挑出本次生效的技能。返回 `(选中的技能, 因预算被跳过的 id)`。

    - `enabled=False` 的技能**一律不参与**（这是用户「先停掉试试」的唯一开关）。
    - 排序 **`(-priority, skill_id)`** —— 确定性排序，不依赖 dict 插入顺序。
      只依赖插入顺序的话，「目录里换一行位置」就会改变最终提示词，属于隐性回归。
    - 超出条数/字符预算 → 记进 `skipped` 并继续尝试后面**更小**的技能，
      而不是遇到第一个放不下的就整体收摊。
    """
    q = (question or "").lower()
    matched = [s for s in skills if s.enabled and _skill_hits(q, s)]
    matched.sort(key=lambda s: (-s.priority, s.skill_id))

    selected: list[Skill] = []
    skipped: list[str] = []
    budget = 0
    for s in matched:
        need = len(s.instruction)
        if len(selected) >= MAX_SKILLS or budget + need > MAX_SKILL_CHARS:
            skipped.append(s.skill_id)
            continue
        selected.append(s)
        budget += need
    return selected, skipped


def render_block(skills: list[Skill]) -> str:
    """把选中的技能渲染成提示词片段。空列表 → 空串。

    🔴 每段自带 `##` 级标题 + 免责声明。**必须靠自带标题自证身份**：
    这段文本可能紧邻 DDL、或落在 `# 本次查询相关表结构` 的框里，
    没有自己的标题就会被读成表结构（语义上下文用的是同一手法）。
    声明「口语词不是列名」则是照 `pipeline.py` 里业务文档注入那条
    **已验证的反面先例**写的（文档前置曾导致幻觉出 `region`/`inflow` 列）。

    🔴 正文里的 `{` **不做任何转义**：`str.format` 只解析模板串本身，
    不会递归解析被替换进去的值（见 `llm/langchain_agent.py` 的 `.format(**template_vars)`）。
    但也因此 `{question}` 这类变量**不会**被替换 —— 所以 UI 里不宣传模板变量。
    """
    if not skills:
        return ""
    parts = [_HEADER]
    for s in skills:
        parts.append(f"\n### {s.name}\n{s.instruction}\n")
    return "".join(parts)


def attach_to_schema(schema_prompt: str, block: str) -> str:
    """把技能块**追加**到 schema 之后。空块 → 原样返回 `schema_prompt`。

    🔴 **只能追加，绝不能前置 —— 这个函数存在的唯一理由就是让这条规则可测。**
    `pipeline.py` 里业务文档注入那段注释记载了一个**已验证的反面先例**：
    把口语化的业务说明前置到 Schema 前，模型会把口语词（「金额/转入/地区」）
    当成列名，幻觉出 `region`/`inflow`。技能正文同样充满「部门/环比/口径」
    这类口语名词，前置就是在复现同一个已知故障。

    提成具名函数而不是写成流水线里的一个 `+`，是为了让「技能在 Schema 之后」
    这条不变式有一条能变红的用例钉着（内联表达式只能靠读代码保证）。
    """
    if not block:
        return schema_prompt
    return schema_prompt + "\n\n" + block


def match_skills(question: str, tenant_id: str) -> MatchResult:
    """pipeline 的入口：取技能 → 匹配 → 渲染。**永不抛异常**。

    异常一律降级成「本次没有技能生效」，因为技能只是**增强**，
    不该让一次查询因为读配置失败而失败。
    """
    try:
        from ..utils.tenant_skills import get_skills
        from .manifest import skill_from_record

        skills = [
            sk for sk in (skill_from_record(k, v) for k, v in get_skills(tenant_id).items())
            if sk is not None
        ]
        if not skills:
            return MatchResult()
        selected, skipped = select_skills(question, skills)
        return MatchResult(prompt=render_block(selected), matched=selected, skipped=skipped)
    except Exception as e:
        logger.warning(f"⚠️ 技能匹配失败（本次不注入技能）: tenant={tenant_id}, err={e}")
        return MatchResult()
