"""技能的匹配与渲染（`skills/matcher.py` + `skills/manifest.py` 的校验）。

本文件钉死的是**精度**，不是召回 —— 这条取向与语义层**相反**，理由是代价不对称：

| | 漏匹配 | 误匹配 |
|---|---|---|
| 术语（语义层） | 少一条定义，模型仍能凭 Schema 生成 → 可恢复 | — |
| **技能** | — | 一段规矩塞进**每一次**无关查询，且**不在答案里** → 静默、不可见 |

所以下面第 1、3 条（「不命中」）比任何「命中」的用例都重要。
每条 🔴 都注明了**哪个具体变异会把它弄红**（本仓铁律：没红过的用例是空用例）。
"""

from __future__ import annotations

import pytest

from octoever.skills.manifest import (
    MAX_INSTRUCTION_CHARS,
    Skill,
    SkillValidationError,
    validate_skill,
)
from octoever.skills.matcher import (
    MAX_SKILLS,
    attach_to_schema,
    render_block,
    select_skills,
)


def _skill(sid="sk_a", **kw) -> Skill:
    base = dict(
        skill_id=sid, name=kw.pop("name", f"技能{sid}"),
        instruction=kw.pop("instruction", "按部门汇总。"),
        triggers=kw.pop("triggers", ("周报",)), match_mode=kw.pop("match_mode", "any"),
    )
    base.update(kw)
    return validate_skill(Skill(**base))


# ══ 1. 精度：不该命中的绝不命中 ═══════════════════════════════════════

def test_no_fuzzy_fallback_zhoubao_does_not_match_shangzhou():
    """🔴 **本文件最重要的一条。**

    触发词「周报」，问题「上周的订单量」**不能**命中。
    变异：给匹配加上语义层那套「字符集合重叠率」兜底（`resolver.py` 的 `_match_any`）⇒ 红。
    ——「上周的订单量」与「周报」的字符重叠率会逼近阈值，这正是不能复用它原因。
    """
    got, skipped = select_skills("上周的订单量是多少", [_skill(triggers=("周报",))])
    assert got == [], f"「周报」在「上周的订单量」上误触发了：{[s.name for s in got]}"
    assert skipped == []


def test_ascii_trigger_needs_word_boundary():
    """🔴 ASCII 触发词必须带词边界。

    变异：改成裸 `in q`（子串）⇒ `point of sale` 命中 `in` ⇒ 红。
    中文没有词边界问题（`\\b` 在 CJK 上不成立），但触发词可能是英文/缩写，
    这是子串匹配**唯一必须打的补丁**。
    """
    s = [_skill(triggers=("in",))]
    assert select_skills("point of sale", s)[0] == [], "「in」命中了「point」里的 in"
    assert select_skills("orders in 2024", s)[0] != [], "「in」没命中独立的 in"


def test_cjk_trigger_is_substring():
    """中文走子串（不加词边界）——「周报」要能命中「帮我写一份周报」。"""
    assert select_skills("帮我写一份周报", [_skill(triggers=("周报",))])[0] != []


def test_disabled_skill_never_matches():
    """🔴 `enabled=False` 一律不参与 —— 这是用户「先停掉试试」的唯一开关。

    变异：`select_skills` 里去掉 `s.enabled and` ⇒ 红。
    """
    got, _ = select_skills("帮我写周报", [_skill(triggers=("周报",), enabled=False)])
    assert got == [], "停用的技能仍然生效"


def test_empty_question_matches_nothing():
    assert select_skills("", [_skill()])[0] == []
    assert select_skills(None, [_skill()])[0] == []


# ══ 2. match_mode ════════════════════════════════════════════════════

def test_match_mode_all_requires_every_trigger():
    """🔴 `all` 下只命中一个触发词 ⇒ 整体不命中。

    变异：忽略 `match_mode`、恒用 `any` ⇒ 红。
    `all` 是宽泛触发词的逃生门（只能用「部门」「口径」这类词时，要求必须同时出现第二个词）。
    """
    s = [_skill(triggers=("各部门", "汇总"), match_mode="all")]
    assert select_skills("各部门的数据", s)[0] == [], "只命中一个触发词却生效了"
    assert select_skills("各部门的汇总数据", s)[0] != []


def test_match_mode_any_is_default_and_needs_one():
    s = [_skill(triggers=("各部门", "汇总"), match_mode="any")]
    assert select_skills("各部门的数据", s)[0] != []


# ══ 3. 排序与预算 ════════════════════════════════════════════════════

def test_order_is_deterministic_regardless_of_input_order():
    """🔴 排序必须是 `(-priority, skill_id)`，不依赖传入顺序。

    变异：改成只按传入顺序（或只按 dict 插入顺序）⇒ 打乱输入后输出串不同 ⇒ 红。
    只依赖插入顺序的话，「目录里换一行位置」就会改变最终提示词 —— 属于隐性回归。
    """
    skills = [
        _skill("sk_low", priority=10, instruction="低优先。", triggers=("周报",)),
        _skill("sk_high", priority=99, instruction="高优先。", triggers=("周报",)),
        _skill("sk_mid", priority=50, instruction="中优先。", triggers=("周报",)),
    ]
    forward = render_block(select_skills("周报", skills)[0])
    backward = render_block(select_skills("周报", list(reversed(skills)))[0])
    assert forward == backward, "输出随传入顺序变化"
    # 高优先级在前
    assert forward.index("高优先。") < forward.index("中优先。") < forward.index("低优先。")


def test_budget_skips_whole_skill_never_truncates():
    """🔴 超预算的技能**整条跳过**，输出里不能出现半截正文。

    变异：把超预算的正文截断后仍注入 ⇒ 输出里出现 `乙` ⇒ 红。
    截断可能正好丢掉「……的情况除外」这种限定从句，比不注入**更危险**：
    模型会自信地执行一条残缺规矩。
    """
    # ① 先塞一条几乎吃满预算的；② 再来一条 20 字的（放不下）；③ 最后一条 3 字的（放得下）
    big = _skill("sk_big", priority=99, instruction="巨" * (MAX_INSTRUCTION_CHARS - 10),
                 triggers=("周报",))
    mid = _skill("sk_mid", priority=50, instruction="乙" * 20, triggers=("周报",))
    small = _skill("sk_small", priority=1, instruction="小的。", triggers=("周报",))
    got, skipped = select_skills("周报", [big, mid, small])
    text = render_block(got)

    assert skipped == ["sk_mid"], "超预算的技能没有被记进 skipped（排查不了「为什么没生效」）"
    assert [s.skill_id for s in got] == ["sk_big", "sk_small"], "超预算的技能不该被选中"
    assert "乙" not in text, "输出了被截断的正文"
    # 预算不足时**继续尝试后面更小的技能**，而不是遇到第一个放不下的就收摊
    assert "小的。" in text


def test_max_skills_cap():
    """条数上限：按优先级取前 `MAX_SKILLS` 条，其余记进 skipped。"""
    skills = [_skill(f"sk_{i:02d}", priority=i, triggers=("周报",)) for i in range(MAX_SKILLS + 3)]
    got, skipped = select_skills("周报", skills)
    assert len(got) == MAX_SKILLS
    assert sorted(skipped) == ["sk_00", "sk_01", "sk_02"]   # 优先级最低的三条被裁掉
    # 选中的是优先级最高的 5 条，且按 (-priority, id) 降序
    assert [s.skill_id for s in got] == [f"sk_{i:02d}" for i in range(MAX_SKILLS + 2, 2, -1)]


# ══ 4. 渲染 ═════════════════════════════════════════════════════════

def test_render_empty_is_empty_string():
    assert render_block([]) == ""


def test_render_has_own_header_and_disclaimer():
    """🔴 每段必须自带 `##` 级标题 + 免责声明。

    变异：去掉 `## 用户技能` 标题 ⇒ 红。
    这段文本紧邻 DDL（甚至可能落在 db_profile 的 `# 本次查询相关表结构` 框里），
    没有自己的标题就会被读成表结构 —— 语义上下文用的是同一手法。
    """
    text = render_block([_skill(name="周报格式", instruction="按部门汇总。")])
    assert "## 用户技能" in text
    assert "### 周报格式" in text
    assert "不是表名或列名" in text, "缺少「口语词不是列名」的免责声明"


def test_braces_in_instruction_are_not_escaped_or_expanded():
    """🔴 正文里的 `{}` 原样出现，不抛异常、也不被替换。

    变异：渲染时对正文再跑一次 `.format()` ⇒ `KeyError` 抛异常 ⇒ 红。
    （`str.format` 只解析模板串本身，不会递归解析替换进去的值 ——
    所以技能文本是安全的，**但** `{question}` 这类变量也不会被替换，
    这正是 UI 里不能宣传模板变量的原因。）
    """
    text = render_block([_skill(instruction="输出 {question} 与 {未知变量} 的对比。")])
    assert "{question}" in text
    assert "{未知变量}" in text


# ══ 5. attach_to_schema：位置不变式 ═══════════════════════════════════

def test_skills_block_is_appended_after_schema_never_prepended():
    """🔴 **技能必须在 Schema 之后。**

    变异：把 `attach_to_schema` 改成 `block + "\\n\\n" + schema_prompt`（前置）⇒ 红。
    理由见 `pipeline.py` 里业务文档注入那段**已验证的反面先例**：前置口语化的业务说明
    会让模型把口语词当列名，幻觉出 `region`/`inflow`。技能正文同样充满口语名词。
    """
    schema = "CREATE TABLE orders (id INT, dept VARCHAR(32));"
    out = attach_to_schema(schema, "## 用户技能\n### 按部门汇总\n按部门组织。")
    assert out.index("CREATE TABLE") < out.index("## 用户技能"), "技能被前置到 Schema 之前了"
    assert out.startswith(schema), "Schema 必须仍是开头"


def test_attach_empty_block_is_identity():
    schema = "CREATE TABLE t (id INT);"
    assert attach_to_schema(schema, "") == schema


# ══ 6. 校验（写侧）════════════════════════════════════════════════════

@pytest.mark.parametrize("bad", ["周", "a"])
def test_single_char_trigger_is_rejected(bad):
    """🔴 单字触发词写侧就拒。

    变异：去掉 `MIN_TRIGGER_CHARS` 检查 ⇒ 红。
    「周」会在**每一个**含「周」的问题上误激活（上周/本周/周末/一周…），
    而用户看不见提示词，只会觉得「AI 怪怪的」。
    """
    with pytest.raises(SkillValidationError, match="太短"):
        _skill(triggers=(bad,))


def test_empty_trigger_list_is_rejected():
    """触发词列表被 strip 后为空 ⇒ 拒。变异：去掉 `if not triggers` ⇒ 这条技能永不命中却存得进去。"""
    with pytest.raises(SkillValidationError, match="至少要有一个触发词"):
        _skill(triggers=("   ",))


def test_triggers_are_normalized_and_deduped():
    s = _skill(triggers=(" 周报 ", "周报", "WEEKLY", "weekly"))
    assert s.triggers == ("周报", "weekly"), s.triggers


def test_empty_instruction_is_rejected():
    with pytest.raises(SkillValidationError, match="指令正文不能为空"):
        _skill(instruction="   ")


def test_overlong_instruction_is_rejected():
    """🔴 长度上限：技能是**每一次命中查询**的常驻成本。"""
    with pytest.raises(SkillValidationError, match="超过上限"):
        _skill(instruction="x" * (MAX_INSTRUCTION_CHARS + 1))


def test_bad_match_mode_is_rejected():
    with pytest.raises(SkillValidationError, match="match_mode"):
        _skill(match_mode="sometimes")


def test_bad_skill_id_is_rejected():
    """id 进 API 路径与审计文本 ⇒ 限定 ASCII slug。"""
    with pytest.raises(SkillValidationError, match="id"):
        _skill("sk_中文")


def test_builtin_is_derived_from_builtin_id():
    """`builtin` 是派生属性，不单独存 —— 避免两者不一致。"""
    assert _skill(builtin_id="").builtin is False
    assert _skill(builtin_id="yoy-mom").builtin is True
