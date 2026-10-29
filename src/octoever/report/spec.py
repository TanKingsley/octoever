"""报告模板的**平台级声明**（代码常量，⛔ 不查库、不读远端、不 import 执行层）。

设计稿：`docs/report-definition-design.md` §3 / §6 / §10。

## 三条不变式

1. **模板 = 对外承诺**：章节集合与顺序、每章的数据槽位由平台写死，
   模型只填文字（B1c）。⇒ 同一模板跑两遍，**章节标题序列逐字一致**（判据 J1）。
2. **字段顺序只许追加**：照 `agent/skills/prompt.py::ScenarioSpec` 的纪律 ——
   新字段一律加在最后，位置传参错位是**静默**的。
3. **模板里永远不许内联表达式**（`expr: sum(case …)`）：那会变成第二个口径真相源，
   而报告上看不出差别。指标槽位只能写 `metric: <id/名字>`（或留空，见 §3.1）。

## 为什么出厂模板的槽位 `metric` 是空的

代码声明的模板**不可能知道每个空间自己的指标 id**。写死一个假 id 只会让每份报告
都标「缺数据」。⇒ 槽位只声明 `label` 与分组/时间口径，**绑定在运行期做**
（显式 `bindings`，或按 `label` 与语义库里的指标**精确同名**匹配）。
⚠️ 只认精确同名 —— 模糊匹配是猜，而猜错的报告比空报告更糟。

## 为什么出厂模板是「总览 / 分项 / 结论」三章

设计稿 §10-① 定的是三章。**结论章是纯叙述章**（零数据槽位）—— 它要看着前两章的数
写，所以只能在叙述合并（B1c §4.1 ④）落地后才加回来：先加章再补叙述，用户拿到的
是一份**带占位符的报告**，比少一章更糟。⇒ B1c 落地时加回，`version` 一并
`1.0.0 → 1.1.0`（版本进证据链，见 §7 R4）。

⚠️ 结论章零槽位是合法的：自检只要求**整份**模板至少一个槽位（`total_slots >= 1`）。

## 为什么分项槽位带 `chart` 却不知道列名

出厂模板的指标是运行期绑定的 ⇒ **声明期不可能知道结果集的列名**，而
`chart_spec.build_option` 要求 `x` / `series` 逐字命中列名。⇒ 这里的 `chart`
只写 `{"type": "bar", "auto": True}`，由 `report/runner.py::render_chart_png`
在**该槽位自己的结果集**上推导轴（判据 J4 不变）。推导规则刻意收得很窄：
恰好一列非数值列当横轴、最多 4 列数值列当序列，**判不出来就报原因**，⛔ 不猜。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from ..cost.store import MODULE_TYPES
from ..utils.doc_export import LAYOUTS
from ..utils.metric_dimensions import DIM_GRANULARITIES

#: 报告 id 的形状。⛔ 别放宽成任意字符串：它会进 URL / 文件名 / 证据链。
_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")

#: 一份报告最多多少个数据槽位。🔴 这是**成本闸**：槽位 = 一次指标执行器调用，
#: 而工具外层只有 `agent_tool_report_timeout` 那一档；无上限的模板会让"多加一章"
#: 变成"多加一分钟、最后顶穿超时拿一句笼统的工具超时"。
MAX_SLOTS_PER_REPORT = 12

#: `narrative_hint` 的长度上限（它是给模型看的写作要求，不是第二段指令）。
MAX_NARRATIVE_HINT = 200

#: 本包支持的导出格式。与 `utils/doc_export.py` 的可写格式取交集 ——
#: 报告是"给人看的文档"，⛔ 不提供 `csv`（那是明细导出，不是报告）。
REPORT_FORMATS: tuple[str, ...] = ("docx", "pdf", "pptx", "md")

#: 版式档。**唯一真相源在文档层**（`utils/doc_export.LAYOUTS`）——
#: 报告侧只是转发它，⛔ 别在这里另抄一份取值域（两边漂了就是"模板认、导出不认"）。
REPORT_LAYOUTS: tuple[str, ...] = LAYOUTS


@dataclass(frozen=True)
class MetricSlot:
    """一个「按指标口径取数」的槽位。

    🔴 `metric` **可以为空**：空 = 这个槽位由运行期绑定一个真实指标
    （显式 `bindings` / 按 `label` 精确同名匹配）。理由见模块 docstring。
    """

    #: 绑定前的指标引用（id 或名字）。空 = 留给运行期绑定。
    metric: str = ""
    #: 文档里的槽位名，**绑定键的一半**（`章节标题.槽位名`）。必须非空。
    label: str = ""
    #: 分组维度（逐字等于列名；与 `metric_query` 的 `dimensions` 同形）。
    dimensions: tuple[str, ...] = ()
    #: 列 → 值数组（与 `metric_query` 的 `filters` 同形）。
    filters: dict = field(default_factory=dict)
    #: 时间范围。"default" = **整个字段不发**（由指标自己的默认过滤决定）；
    #: 非 default 时必须是 `{field, start, end}` 对象（与 `TimeRange` 同形）。
    #: ⚠️ 历史上这里写成字符串 `"default"`，执行器要的是对象 ⇒ 任何非默认字符串
    #: 都会 422。计划级覆写（`apply_override`）会把它校成对象。
    time_range: str | dict = "default"
    #: False ⇒ 缺数据时**整块略过**（不标红）。默认 True = 缺口必须写进报告。
    required: bool = True
    #: `chart_spec` 的 spec（B1c 才消费；本批只透传进证据链）。
    chart: dict = field(default_factory=dict)
    #: 🆕 B1i：**同一个槽位并列的额外指标**（模板声明期用）。
    #: 运行期也认：`bindings` 的值写成 `a,b` 或 `a；b` 会被切开（见
    #: `builder.py::_split_metrics`）。⇒ 一个槽位 = 一张「指标一览」。
    #: ⚠️ 追加在最后（不变式 2），位置传参错位是静默的。
    metrics: tuple[str, ...] = ()
    #: 🆕 码值 → 中文标签，形如 `{"case_type": {"1": "电信网络诈骗", ...}}`。
    #: 🔴 **只做展示层翻译**：SQL 原样取码值（`sql` 证据链里仍是码），取回之后在
    #: `builder._fetch_one` 里把**该列**的码换成标签 —— 表格、图表、叙述看到的都是中文。
    #: 键必须逐字等于 `dimensions` 里的一个裸列名（否则这条映射**静默不生效**，
    #: 自检期直接拒）。码表里的值**必须有出处**（本仓只认数据库列注释
    #: `information_schema.COLUMNS.COLUMN_COMMENT`，⛔ 不替码值编含义）。
    #: 缺映射的码值渲染成 `3（未登记含义）`，⛔ 不猜、不留裸码让人以为是文字。
    #: 🔴 **改码表必须升 `version`**（码表是报告内容的一部分，进证据链）。
    code_map: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ResultSlot:
    """一个「引用本次会话里已经查过的结果」的槽位（B1b，§2.5 / §7 J7）。

    用户原话：「把刚才这些组合成一份报告」。数据来源是 `ToolCtx.query_results`
    （结果登记簿），模型按 `label` 填 `sources: {label: qid}`。

    🔴 **qid 不在登记簿里 ⇒ 缺口**，⛔ 绝不许拿"最近一条"顶替 ——
    顶替出来的报告每一行都是别的查询的数，而文档上完全看不出来。
    """

    #: 文档里的槽位名，也是 `sources` 映射的键。必须非空、模板内唯一。
    label: str = ""
    #: 期望列（用于校验与提示；空 = 不校验）。
    columns: tuple[str, ...] = ()
    #: False ⇒ 缺数据时整块略过（不标红）。
    required: bool = True
    #: `chart_spec` 的 spec（B1c 才消费）。
    chart: dict = field(default_factory=dict)
    #: 文档里最多展示多少行。
    max_rows: int = 50


@dataclass(frozen=True)
class SectionSpec:
    """一章。`heading` 逐字进文档，**运行期不许改写**（判据 J1 靠它）。"""

    heading: str
    metrics: tuple[MetricSlot, ...] = ()
    #: 这一章要不要模型写一段定性叙述（B1c 才消费；本批不调模型）。
    narrative: bool = True
    #: 给模型的写作要求（≤ `MAX_NARRATIVE_HINT` 字）。B1c 才消费。
    narrative_hint: str = ""
    #: 🆕 B1b：引用已有查询结果的槽位。
    #: ⚠️ **追加在最后**是刻意的（模块 docstring 不变式 2）：位置传参的既有调用
    #: 不会因为多加一个字段而整列错位。设计稿 §3 把它画在 `metrics` 之后，
    #: 那是**语义顺序**（文档里先指标后引用），不是构造函数的参数顺序。
    results: tuple[ResultSlot, ...] = ()


@dataclass(frozen=True)
class ReportSpec:
    """一条报告模板的平台级声明。**冻结**：注册表是常量，运行期不改。"""

    id: str
    name: str
    #: 给**模型**看的发现面：什么场景该用它（⛔ 不是界面文案）。
    description: str
    sections: tuple[SectionSpec, ...]
    format: str = "docx"
    #: 标题模板，支持 `{period}`。缺的占位符**原样保留**（⛔ 不抛）。
    title_template: str = ""
    #: 进报告与证据链。**改模板必须升版本**（自检管不了，靠评审，见 §7 R4）。
    version: str = "1.0.0"
    #: 依赖的业务模块（取值域 = `cost.store.MODULE_TYPES`，⛔ 不是 RECORD_TYPES）。
    requires_modules: tuple[str, ...] = ()
    #: 建议的 cron（5 段）；空 = 不给默认（B1d 才消费）。
    periodic_default: str = ""
    #: 版式档（`utils/doc_export.LAYOUTS`）：`plain` 默认 / `brief` / `official`。
    #: 🔴 非 `plain` 只支持 `format="docx"` —— pdf/pptx 是另外两套渲染，公文版式在
    #: 那里**不成立**，自检期就挡住（⛔ 别让界面存成 pdf 还宣称公文版式）。
    layout: str = "plain"
    #: 🆕 视觉档（`utils/doc_theme.THEMES`）：`""` = 无视觉层，输出与加视觉层之前
    #: **逐字节一致**（同 `layout=plain` 的 O-12 纪律）。
    #: 🔴 与 `layout` **正交**：版式管排版（边距/字体/序号/落款）、视觉管颜色
    #: （表格底纹、标题色、图表色板）。公文版式 + 商务配色是合法组合。
    #: ⚠️ 本批覆盖 docx 与 pdf；xlsx/pptx 不受影响（见 `doc_theme` 模块头那张表）。
    visual: str = ""
    #: 🆕 装帧：封面页 + 页眉页脚页码（`doc_export.export(..., cover=...)`）。
    #: 🔴 默认 `False` ⇒ 输出与加装帧之前**逐字节一致**（同 `theme=None` 纪律）。
    #: 只认 `format="docx"`：pdf/pptx 是另外两套渲染，装帧层不在那里
    #: （自检期挡住，⛔ 别让界面存成 pdf 还宣称"有封面"）。
    cover: bool = False
    #: 🆕 S3 ①：**两遍式叙述**。`True` ⇒ 数据章逐章隔离写（payload 互相看不见），
    #: 综合章（`narrative=True` 且**没有数据槽位**的章）单独一遍只看定稿正文；
    #: 同时开启逐章数值核对（`narrative_check`，只告警不阻断）。
    #:
    #: 🔴 默认 `False` ⇒ 存量模板**旧行为逐字节不变**（单遍、一次调用写全篇）。
    #: 这不是保守：单遍式下模型看得见全部章节，逐章核对会大面积误报；
    #: 而两遍式的成本是一次报告 N+1 次模型调用，必须由模板自己声明愿意付。
    enable_two_pass_narrative: bool = False


# ═══════════════════════════════════════════════════════════
#  注册表（平台级声明 —— 加一条模板 = 一次发版）
# ═══════════════════════════════════════════════════════════

#: 🔴 **出厂不为空**：模板表为空 ⇒ `report_generate` 根本不装配（`tools.py::build_tools`），
#: 模型**压根看不见**这个能力 —— 不是"生成得差"，是没有入口（设计稿 §6.2 / §10-①）。
#: ⚠️ 但装配闸门**保留**：将来哪次发版把模板全删了，工具应当安静地消失，
#: 而不是变成一个只能报错的入口。判据 J5 钉这条。
REPORTS: dict[str, ReportSpec] = {
    "data_overview": ReportSpec(
        id="data_overview",
        name="数据概览报告",
        description=(
            "通用数据概览：按一到两个**指标口径**出一份带表与缺口的文档。"
            "用户说「出一份报告」「把这些指标整理成报告」时用。"
            "指标由调用时绑定（bindings），⛔ 模板本身不带任何域专属内容。"
        ),
        visual="business",
        sections=(
            SectionSpec(
                heading="总览",
                metrics=(MetricSlot(label="核心指标"),),
                narrative=True,
                narrative_hint="用一两句话说明总体情况，只做定性描述，⛔ 不要自己算数字",
            ),
            SectionSpec(
                heading="分项",
                metrics=(MetricSlot(label="分项指标", required=False,
                                    # 轴由槽位自己的结果集推导（见模块 docstring 末段）。
                                    chart={"type": "bar", "auto": True}),),
                narrative=True,
                narrative_hint="按维度说明分布或差异，只做定性描述，⛔ 不要自己算数字",
            ),
            SectionSpec(
                # 🆕 B1c：「结论」是**纯叙述章**（零槽位）—— 它要看着前两章的结论写。
                heading="结论",
                narrative=True,
                narrative_hint=("综合前两章写两三句结论与风险提示；数据缺口要如实指出，"
                                "⛔ 不要自己算数字"),
            ),
        ),
        format="docx",
        title_template="数据概览报告（{period}）",
        version="1.1.0",
        # 指标执行器属于问数模块：模块关着的空间即便有模板也取不到数。
        requires_modules=("nl2sql",),
        periodic_default="",
    ),
    # 🆕 第一份**域内**模板（`docs/report-wizard-design.md` §3.7）。
    # 🔴 槽位上的 `dimensions` 是这张表能不能出图的关键：没有维度 ⇒ 执行器回
    # 1 行 1 列 ⇒ `derive_spec` 推不出轴 ⇒ 永远没有图（§1）。
    # `happen_time@month` / `@hour4` 的粒度是**封闭集合**（`routes_metrics`）。
    "case_trend": ReportSpec(
        id="case_trend",
        name="案件趋势报告",
        description=(
            "反诈案件的趋势与结构：总体规模、按月趋势、按办案单位的区域分布、"
            "按四小时时段的高发分布，最后一段结论与建议。"
            "用户说「出一份案件趋势报告」「最近案件情况」时用。"
        ),
        sections=(
            SectionSpec(
                heading="总体情况",
                metrics=(MetricSlot(label="案件总数", metric="案件数量"),),
                narrative=True,
                narrative_hint="用一两句话说明本期案件总量，只复述表里的数，⛔ 不要自己算同环比",
            ),
            SectionSpec(
                heading="案件趋势",
                metrics=(MetricSlot(label="逐月立案数", metric="案件数量",
                                    dimensions=("happen_time@month",),
                                    chart={"type": "line", "auto": True,
                                           "title": "逐月立案数"}),),
                narrative=True,
                narrative_hint="说明走势（上升/下降/持平），只复述表里的数，⛔ 不要推算未来",
            ),
            SectionSpec(
                heading="区域分布",
                metrics=(MetricSlot(label="各办案单位立案数", metric="案件数量",
                                    dimensions=("police_unit",),
                                    chart={"type": "bar", "auto": True,
                                           "title": "各办案单位立案数"}),),
                narrative=True,
                narrative_hint="指出立案数最高的几个单位，只复述表里的数",
            ),
            SectionSpec(
                heading="高发时段",
                metrics=(MetricSlot(label="时段分布", metric="案件数量",
                                    dimensions=("happen_time@hour4",),
                                    chart={"type": "bar", "auto": True,
                                           "title": "案件高发时段"}),),
                narrative=True,
                narrative_hint="指出案件集中的时段，只复述表里的数",
            ),
            SectionSpec(
                heading="结论与建议",
                narrative=True,
                narrative_hint=("综合前四章写两三句结论与下一步建议；"
                                "数据缺口要如实指出，⛔ 不要编数字、⛔ 不要写「总体形势良好」"),
            ),
        ),
        format="docx",
        title_template="案件趋势报告（{period}）",
        version="1.0.0",
        requires_modules=("nl2sql",),
        periodic_default="0 8 * * 1",
        # 这份是**对外报送**的公文 ⇒ 版式由代码保证（序号/表题图题/落款都在渲染层）。
        layout="official",
        cover=True,
        visual="business"
    ),
    # ═══════════════════════════════════════════════════════
    #  🆕 批 6：另外三份域内模板（`docs/report-wizard-design.md` §3.7）
    #
    #  🔴 槽位上的 `code_map` **不是**编出来的：逐条抄自业务库自己的列注释
    #  （`information_schema.COLUMNS.COLUMN_COMMENT`，2026-10-29 实测），
    #  例如 `case_info.case_type` 的注释原文是
    #  「案件类型：1电信网络诈骗 2网络赌博 3刷单诈骗 4贷款诈骗 5冒充客服 6裸聊敲诈 7其他」。
    #  码表**只有这一种合法出处**：谁都可以编一套「1=刷单返利」且看起来完全正常，
    #  那样的报告每一行分类都是假的（设计稿 §3.7 那条红线的正解）。
    #  ⚠️ 注释与数据对不上的地方**如实留着**：`case_account.freeze_status` 的注释只有
    #  0/1/2，而数据里出现了 3 ⇒ 报告上会显示 `3（未登记含义）`。⛔ 别给它补一个猜测。
    # ═══════════════════════════════════════════════════════
    "case_weekly": ReportSpec(
        id="case_weekly",
        name="区域治安周报",
        description=(
            "一周治安情况：本周案件总量与涉案人数、各派出所立案分布、"
            "按案件等级的分布，最后一段下周关注重点。"
            "用户说「出一份治安周报」「本周辖区情况」时用。"
        ),
        sections=(
            SectionSpec(
                heading="本周概况",
                # 🔴 一个槽位并列三个指标 ⇒ 一张「指标一览」（全是单行单列，能并表）。
                metrics=(MetricSlot(label="本周核心指标",
                                    metrics=("案件数量", "涉案受害人数量", "涉案嫌疑人数量")),),
                narrative=True,
                narrative_hint="用一两句话说明本周总量，只复述表里的数，⛔ 不要自己算同比",
            ),
            SectionSpec(
                heading="各派出所立案情况",
                metrics=(MetricSlot(label="各派出所立案数", metric="案件数量",
                                    dimensions=("police_unit",),
                                    chart={"type": "bar", "auto": True,
                                           "title": "各派出所立案数"}),),
                narrative=True,
                narrative_hint="指出立案数最多的几个派出所，只复述表里的数",
            ),
            SectionSpec(
                heading="重点案件",
                metrics=(MetricSlot(label="各等级案件数", metric="案件数量",
                                    dimensions=("case_level",),
                                    code_map={"case_level": {"1": "一般案件",
                                                             "2": "重点案件",
                                                             "3": "上级督办案件"}},
                                    chart={"type": "bar", "auto": True,
                                           "title": "各等级案件数"}),),
                narrative=True,
                narrative_hint="说明重点案件占比，只复述表里的数，⛔ 不要编处置措施",
            ),
            SectionSpec(
                heading="下周关注",
                narrative=True,
                narrative_hint=("结合前几章写两三句下周关注重点；数据缺口要如实指出，"
                                "⛔ 不要编数字、⛔ 不要写「形势总体平稳」"),
            ),
        ),
        format="docx",
        title_template="区域治安周报（{period}）",
        version="1.0.0",
        requires_modules=("nl2sql",),
        periodic_default="0 8 * * 1",
        layout="official",
        cover=True,
        visual="business"
    ),
    "case_type_struct": ReportSpec(
        id="case_type_struct",
        name="案件类型结构分析",
        description=(
            "案件的结构画像：按案件类型、按受害人受害程度、以及类型×办案单位的交叉分布。"
            "用户说「案件类型是怎么分布」「类型结构分析」时用。"
        ),
        sections=(
            SectionSpec(
                heading="总体结构",
                metrics=(MetricSlot(label="各类型案件数", metric="案件数量",
                                    dimensions=("case_type",),
                                    code_map={"case_type": {"1": "电信网络诈骗",
                                                             "2": "网络赌博",
                                                             "3": "刷单诈骗",
                                                             "4": "贷款诈骗",
                                                             "5": "冒充客服",
                                                             "6": "裸聊敲诈",
                                                             "7": "其他"}},
                                    chart={"type": "pie", "auto": True,
                                           "title": "各类型案件数"}),),
                narrative=True,
                narrative_hint="说明占比最高的类型，只复述表里的数",
            ),
            SectionSpec(
                heading="受害程度结构",
                metrics=(MetricSlot(label="各受害程度人数", metric="涉案受害人数量",
                                    dimensions=("harm_level",),
                                    code_map={"harm_level": {"1": "轻微财产损失",
                                                             "2": "大额财产损失",
                                                             "3": "人身精神严重损害"}},
                                    chart={"type": "bar", "auto": True,
                                           "title": "各受害程度人数"}),),
                narrative=True,
                narrative_hint="说明受害程度分布，只复述表里的数，⛔ 不要推算趋势",
            ),
            SectionSpec(
                heading="类型与区域交叉",
                # ⚠️ 两个维度 ⇒ 刻意**不给图**：`derive_spec` 要求恰好一列非数值列当轴，
                # 两个分类列推导不出来，硬给只会得到一条"画不了图"的告警。
                metrics=(MetricSlot(label="类型×派出所案件数", metric="案件数量",
                                    dimensions=("case_type", "police_unit"),
                                    code_map={"case_type": {"1": "电信网络诈骗",
                                                             "2": "网络赌博",
                                                             "3": "刷单诈骗",
                                                             "4": "贷款诈骗",
                                                             "5": "冒充客服",
                                                             "6": "裸聊敲诈",
                                                             "7": "其他"}}),),
                narrative=True,
                narrative_hint="指出集中在哪些类型与区域，只复述表里的数",
            ),
            SectionSpec(
                heading="结论与建议",
                narrative=True,
                narrative_hint=("综合前三章写两三句结论；数据缺口要如实指出，"
                                "⛔ 不要编数字、⛔ 不要给具体侦查措施"),
            ),
        ),
        format="docx",
        title_template="案件类型结构分析（{period}）",
        version="1.0.0",
        requires_modules=("nl2sql",),
        periodic_default="",
        layout="official",
        cover=True,
        visual="business"
    ),
    "case_fund": ReportSpec(
        id="case_fund",
        name="涉案资金分析",
        description=(
            "涉案资金画像：转账总额与笔数、按转账类型的分布、按资金标签的分布。"
            "用户说「资金流向分析」「涉案资金情况」时用。"
        ),
        sections=(
            SectionSpec(
                heading="资金总览",
                # ⚠️ 四个指标来自两张表（`case_fund_flow` 与 `case_account`）——
                # 「指标一览」只并表不合并口径，表头逐字是指标名，读者能分清。
                metrics=(MetricSlot(label="资金总览",
                                    metrics=("转账总额", "转账笔数", "流入总额", "流出总额")),),
                narrative=True,
                narrative_hint="用一两句话说明资金规模，只复述表里的数",
            ),
            SectionSpec(
                heading="转账类型分布",
                metrics=(MetricSlot(label="各类型转账笔数", metric="转账笔数",
                                    dimensions=("transfer_type",),
                                    code_map={"transfer_type": {"1": "银行卡",
                                                                 "2": "微信",
                                                                 "3": "支付宝",
                                                                 "4": "虚拟币",
                                                                 "5": "现金"}},
                                    chart={"type": "pie", "auto": True,
                                           "title": "各类型转账笔数"}),),
                narrative=True,
                narrative_hint="说明占比最高的转账渠道，只复述表里的数",
            ),
            SectionSpec(
                heading="资金标签分布",
                metrics=(MetricSlot(label="各标签转账笔数", metric="转账笔数",
                                    dimensions=("fund_tag",),
                                    code_map={"fund_tag": {"1": "被骗本金",
                                                            "2": "返利",
                                                            "3": "跑分走账",
                                                            "4": "赌资"}},
                                    chart={"type": "bar", "auto": True,
                                           "title": "各标签转账笔数"}),),
                narrative=True,
                narrative_hint=("指出被骗本金与跑分走账的规模，只复述表里的数，"
                                "⛔ 不要推断资金去向"),
            ),
            SectionSpec(
                heading="结论与建议",
                narrative=True,
                narrative_hint=("综合前三章写两三句结论；数据缺口要如实指出，⛔ 不要编数字"),
            ),
        ),
        format="docx",
        title_template="涉案资金分析（{period}）",
        version="1.0.0",
        requires_modules=("nl2sql",),
        periodic_default="",
        layout="official",
        cover=True,
        visual="business"
    ),
    "data_quality": ReportSpec(
        id="data_quality",
        name="数据质量巡检",
        description=(
            "数据质量巡检：各表数据量、关键字段空值率、逻辑删除口径。"
            "用户说「巡检一下数据质量」「各表有多少数据」时用。"
        ),
        sections=(
            SectionSpec(
                heading="各表数据量",
                metrics=(MetricSlot(label="各表行数",
                                    metrics=("案件数量", "涉案受害人数量",
                                             "涉案嫌疑人数量", "转账笔数")),),
                narrative=True,
                narrative_hint="用一两句话说明各表数据量，只复述表里的数",
            ),
            SectionSpec(
                heading="关键字段空值率",
                # 🔴 **绑定前空着**：空值率必须由空间自己的指标写出口径
                # （`SUM(字段 IS NULL)/COUNT(*)`），代码声明期⛔ 不内联表达式（不变式 3）。
                # `required=False` ⇒ 没绑就整块略过，⛔ 不标红 —— 它是"可选补强"，
                # 不是这份报告答应了却没做到的东西。
                metrics=(MetricSlot(label="关键字段空值率", metric="", required=False),),
                narrative=True,
                narrative_hint=("若这一章没有数据，如实写「本次未核对空值率」，"
                                "⛔ 不要写成「空值率为 0」"),
            ),
            SectionSpec(
                heading="逻辑删除口径",
                metrics=(MetricSlot(label="已逻辑删除记录数", metric="", required=False),),
                narrative=True,
                narrative_hint=("若这一章没有数据，如实写「本次未核对逻辑删除」，"
                                "⛔ 不要写成「没有已删除数据」"),
            ),
            SectionSpec(
                heading="巡检结论",
                narrative=True,
                narrative_hint=("综合前三章写两三句结论；未取到的项要如实列出，⛔ 不要编数字"),
            ),
        ),
        format="docx",
        title_template="数据质量巡检（{period}）",
        version="1.0.0",
        requires_modules=("nl2sql",),
        periodic_default="0 9 1 * *",
        # 通用版式：这份是给数据负责人自己看的，不走对外报送那套。
        layout="plain",
        visual="business",
    ),
}


def slot_key(heading: str, label: str) -> str:
    """绑定键 = `章节标题.槽位名`。🔴 章节标题**逐字**参与键（不改写、不归一）。"""
    return f"{heading}.{label}"


def get_report(report_id: str) -> ReportSpec | None:
    return REPORTS.get((report_id or "").strip())


class SpecError(Exception):
    """`resolve_template` 的拒绝（`status` + 给人看的 `detail`）。

    ⚠️ 刻意**不 import fastapi**：定时日报那条路没有请求对象，也要解同一份模板。
    """

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = int(status)
        self.detail = str(detail)


def resolve_template(tenant_id: str, report_id: str) -> ReportSpec:
    """模板 id → 生效模板。**出厂模板**或**本空间的自定义模板**（S4）。

    🔴 404 与 400 必须分开：谁都认不出的 id = 404（"你选的这个东西没有"）；
    自定义模板自己那份结构坏了 = 400（"库里这份东西坏了，换模板修不好它"）。
    混成一档，用户会去换模板，而真正要改的是那份模板。

    🆕 BR-6：本函数是**唯一实现** —— `api/routes_reports.py::_require_spec`
    与定时日报（`utils/email_scheduler.py`）都走这里。两处各写一份时，
    坏模板会在一条路上是 400、另一条路上悄悄变成别的模板或直接 500。
    """
    from .template_store import ReportTemplateStore, TemplateError, materialize

    rid = str(report_id or "").strip()
    builtin = get_report(rid)
    if builtin is not None:
        return builtin
    tpl = ReportTemplateStore(tenant_id).get(rid)
    if tpl is None:
        raise SpecError(404, f"没有 id 为「{report_id}」的报告模板")
    try:
        return materialize(tpl)
    except TemplateError as e:
        raise SpecError(400, f"自定义模板「{tpl.name}」不可用：{e}") from None


def validate_registry(registry: dict[str, ReportSpec] | None = None) -> None:
    """声明期自检，**在 import 时跑**（判据 J6）。

    ⛔ 别改成 `logger.warning`：这里每一条的失效形态都是**静默的**
    （重复 heading ⇒ 证据链按章对不上；槽位 label 重复 ⇒ 绑定键撞车、
    后一个静默顶掉前一个；模块名打错 ⇒ 那道门永远不生效）。
    """
    reg = REPORTS if registry is None else registry

    # 🆕 视觉档：颜色表本身的形状（#RRGGBB、色板够长、字体非空）先自检一遍 ——
    # 一个写错的 hex 在 docx 里会静默变成黑色，报告照常出、只是"看着不对"。
    from ..utils.doc_theme import THEMES as _THEMES
    from ..utils.doc_theme import check_theme as _check_theme

    for _t in _THEMES.values():
        _probs = _check_theme(_t)
        if _probs:
            raise ValueError("视觉主题形状不合：" + "；".join(_probs))
    for key, spec in reg.items():
        if spec.id != key:
            raise ValueError(f"报告模板注册表的键 {key!r} 与 spec.id {spec.id!r} 不一致")
        if not _ID_RE.match(spec.id):
            raise ValueError(f"报告模板 id 不合形状（要 ^[a-z][a-z0-9_-]{{1,63}}$）：{spec.id!r}")
        if not _VERSION_RE.match(spec.version):
            raise ValueError(f"报告模板 {spec.id} 的 version 不合形状（要 1.0.0 这样）：{spec.version!r}")
        if spec.format not in REPORT_FORMATS:
            raise ValueError(
                f"报告模板 {spec.id} 的 format {spec.format!r} 不支持；可用：{list(REPORT_FORMATS)}")
        if spec.layout not in REPORT_LAYOUTS:
            raise ValueError(
                f"报告模板 {spec.id} 的 layout {spec.layout!r} 不支持；"
                f"可用：{list(REPORT_LAYOUTS)}")
        if spec.visual and spec.visual not in _THEMES:
            raise ValueError(
                f"报告模板 {spec.id} 的 visual {spec.visual!r} 不认识；"
                f"可用：{sorted(_THEMES)}（空串 = 不加视觉层）")
        if spec.layout != "plain" and spec.format != "docx":
            # 🔴 公文那套字体/页边距/层级序号只有 docx 那套渲染认。放行 ⇒ 用户按 pdf
            # 存，界面写着"公文版式"，拿到的却是一份通用版式 —— 而报告上**看不出来**。
            raise ValueError(
                f"报告模板 {spec.id} 的 layout={spec.layout} 只支持 format=docx；"
                f"当前是 {spec.format!r}（pdf/pptx 只能走通用版式 layout=plain）")
        if spec.cover and spec.format != "docx":
            # 🔴 装帧只在 docx 那套渲染里有。放行 ⇒ 用户按 pdf 存、界面写着"有封面"，
            # 拿到的是一份没有封面的 pdf —— 而这一点在文件上**看不出来**。
            raise ValueError(
                f"报告模板 {spec.id} 开了 cover 却只支持 format=docx；"
                f"当前是 {spec.format!r}（pdf/pptx 没有装帧层）")
        if not spec.sections:
            raise ValueError(f"报告模板 {spec.id} 一章都没有（整份只有标题 = 不是报告）")

        headings = [s.heading.strip() for s in spec.sections]
        if any(not h for h in headings):
            raise ValueError(f"报告模板 {spec.id} 有空的章节标题")
        dup_h = sorted({h for h in headings if headings.count(h) > 1})
        if dup_h:
            raise ValueError(
                f"报告模板 {spec.id} 有重复章节标题 {dup_h}（证据链按章对不上，也分不清绑哪个）")

        total_slots = 0
        result_labels_seen: dict[str, str] = {}
        for sec in spec.sections:
            if len(sec.narrative_hint) > MAX_NARRATIVE_HINT:
                raise ValueError(
                    f"报告模板 {spec.id} 的章节「{sec.heading}」narrative_hint 有 "
                    f"{len(sec.narrative_hint)} 字，超过上限 {MAX_NARRATIVE_HINT}")
            labels = [m.label.strip() for m in sec.metrics]
            if any(not lb for lb in labels):
                raise ValueError(
                    f"报告模板 {spec.id} 的章节「{sec.heading}」有槽位 label 为空"
                    "（空 metric 的槽位要靠 label 去绑定）")
            dup_l = sorted({lb for lb in labels if labels.count(lb) > 1})
            if dup_l:
                raise ValueError(
                    f"报告模板 {spec.id} 的章节「{sec.heading}」槽位 label 重复 {dup_l}"
                    "（绑定键 `章节.槽位` 会撞车，后一个静默顶掉前一个）")
            # 🆕 码值映射：键必须是本槽位自己的一个维度列 —— 否则这张表**永远不生效**，
            # 而报告上看起来完全正常（只是分类写着 1/2/3）。
            for slot in sec.metrics:
                for col, mapping in (slot.code_map or {}).items():
                    where = f"报告模板 {spec.id} 的章节「{sec.heading}」槽位「{slot.label}」"
                    if str(col) not in slot.dimensions:
                        raise ValueError(
                            f"{where}的码值映射键 {col!r} 不在 dimensions {list(slot.dimensions)} 里"
                            "（键必须逐字等于一个维度列名，否则这条映射静默不生效）")
                    if not isinstance(mapping, dict) or not mapping:
                        raise ValueError(f"{where}的码值映射 {col!r} 必须是非空对象")
                    for k, v in mapping.items():
                        if not isinstance(v, str) or not v.strip():
                            raise ValueError(
                                f"{where}的码值映射 {col!r}[{k!r}] 必须是非空字符串"
                                "（空标签会让那一行分类在文档里变成空白）")
            total_slots += len(sec.metrics)

            # 🆕 B1b：结果槽位。label **模板内唯一**（模型按 label 填 `sources`，
            # 两章同名 ⇒ 模型填对了一个、另一个静默拿同一份数据）。
            for rs in sec.results:
                lb = rs.label.strip()
                if not lb:
                    raise ValueError(
                        f"报告模板 {spec.id} 的章节「{sec.heading}」有结果槽位 label 为空"
                        "（模型靠它填 sources）")
                if lb in result_labels_seen:
                    raise ValueError(
                        f"报告模板 {spec.id} 的结果槽位 label 重复 {lb!r}"
                        f"（已在章节「{result_labels_seen[lb]}」用过；"
                        "模型按 label 填 sources，重名会让两章静默拿同一份数据）")
                result_labels_seen[lb] = sec.heading
            total_slots += len(sec.results)

        if total_slots < 1:
            raise ValueError(
                f"报告模板 {spec.id} 一个数据槽位都没有（只有叙述 = 不是报告，是文章）")
        if total_slots > MAX_SLOTS_PER_REPORT:
            raise ValueError(
                f"报告模板 {spec.id} 有 {total_slots} 个槽位，超过上限 {MAX_SLOTS_PER_REPORT}"
                "（槽位 = 一次指标执行器调用，成本与超时都按它算）")

        unknown = [m for m in spec.requires_modules if m not in MODULE_TYPES]
        if unknown:
            raise ValueError(
                f"报告模板 {spec.id} 的 requires_modules 含未知模块 {unknown}；"
                f"合法取值只有 {list(MODULE_TYPES)}（打错一个字母 ⇒ 这道门永远不生效）")


validate_registry()


def auto_bind_by_label(spec: ReportSpec, metric_names) -> dict[str, str]:
    """按 `label` 与指标名**精确同名**自动绑定，返回 `{绑定键: 指标名}`。

    🔴 **只认精确同名**（去首尾空白后逐字相等），⛔ 不做模糊/别名/包含匹配：
    猜错一个指标 = 一份数字全错的报告，而它在文档上**看不出来**。
    语义库里的别名（`Metric.aliases`）**不参与**这里的匹配 —— 别名是给模型看的召回线索，
    不是"这个名字就是这个指标"的承诺。
    """
    names = {str(n).strip() for n in metric_names if str(n or "").strip()}
    out: dict[str, str] = {}
    for sec in spec.sections:
        for slot in sec.metrics:
            label = slot.label.strip()
            if label and label in names:
                out[slot_key(sec.heading, label)] = label
    return out


# ═══════════════════════════════════════════════════════════
#  自定义结构（B2：计划级覆盖）
# ═══════════════════════════════════════════════════════════
#
# 🔴 与模块头不变式 1 的关系：**内置模板仍然是代码声明、仍然不可变**。这里加的是
# 「一条**计划**可以按自己的结构跑同一份内置模板」—— 覆盖只活在 `report_plans` 那一行上，
# ⛔ 不回写 `REPORTS`，⛔ 不新增第二个模板注册表。
# 为什么不是"租户级自定义模板"：那颗东西立刻要回答"改模板要不要影响历史/正在跑的计划"，
# 而周报与月报本来各是一条计划 ⇒ 把差异放在计划上，问题就不存在了。
#
# 覆盖是**整份替换 sections**（不是补丁）：补丁格式要多写一层合并逻辑，
# 而合并出来的东西没人能一眼看懂 —— 整份替换 + 前端展示当前生效结构，最不容易误会。

#: 覆盖里允许出现的键。⛔ 不认识的键**直接拒**，别静默忽略：
#: 用户以为改生效了、其实被跳过，是最难自查的一类。
_OVERRIDE_KEYS = {"sections", "title_template", "format", "layout",
                  # 🆕 批 A：两遍式叙述开关。它**必须**能经覆盖下发 —— 否则向导里
                  # 那个开关就是个装饰：屏幕上拨了，存进 `spec_override` 反手 400
                  # （或者更糟：被 `unknown` 那一句拒绝），而"新向导默认开"永远做不到。
                  "enable_two_pass_narrative"}

#: 章节标题 / 标题模板的长度上限（进 Markdown 标题与文件名）。
MAX_HEADING_LEN = 40
MAX_TITLE_LEN = 120
#: 一份自定义结构最多几章。
MAX_SECTIONS = 20


class SpecOverrideError(ValueError):
    """自定义结构不合法。**消息是给人看的**（原样回给前端 / 写进计划行的 last_error）。"""


def _slot_specs(raw, what: str) -> list[dict]:
    """覆盖结构里的槽位列表。**兼容两种形状**：

    * `"分项指标"`（字符串，历史形状）⇒ 只给 label，其余属性按 label 继承；
    * `{"label": "分项指标", "dimensions": ["happen_time@month"], "chart": {...}}`
      ⇒ 显式覆写这四个属性（🆕 没有这一条，向导造的新槽位**永远出不了图**：
      它们继承不到基础模板的 `dimensions`，只能拿到一个干净的空槽位）。

    逐项的 `label` 仍是**唯一继承键**（逐字、不模糊匹配）。
    """
    if not isinstance(raw, list):
        raise SpecOverrideError(f"{what}必须是数组")
    out: list[dict] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, str):
            label, extra = item, {}
        elif isinstance(item, dict):
            unknown = set(item) - _SLOT_OVERRIDE_KEYS
            if unknown:
                raise SpecOverrideError(
                    f"{what}里的槽位有不认识的字段：{'、'.join(sorted(unknown))}")
            label = item.get("label")
            extra = {k: v for k, v in item.items() if k != "label"}
        else:
            raise SpecOverrideError(f"{what}里的槽位必须是字符串或对象")
        label = _text(label, f"{what}里的槽位名", MAX_HEADING_LEN)
        if label in seen:
            raise SpecOverrideError(f"{what}里的槽位名重复：{label}")
        seen.add(label)
        norm = _slot_extra(extra, label)
        out.append({"label": label, **norm})
    return out


#: 覆盖结构允许显式指定的槽位属性。⛔ 不含 `metric` / `metrics`：口径由 `bindings`
#: 绑定，让覆盖结构能写指标 = 绕过"同名绑定"的可审计性。
_SLOT_OVERRIDE_KEYS = {"label", "dimensions", "chart", "filters", "time_range"}

#: 维度一项最多多长（`表.列@粒度` 也就几十个字符）。
MAX_DIMENSION_LEN = 96
#: 一个槽位最多几个分组维度。⛔ 再多的图也没法读，且每个维度都进 GROUP BY。
MAX_DIMENSIONS = 4


def _slot_extra(extra: dict, label: str) -> dict:
    """校验并归一槽位的四个可覆写属性。**形状**在这里管，**列是否存在**在执行器管。"""
    out: dict = {}
    if "dimensions" in extra:
        dims = extra["dimensions"]
        if not isinstance(dims, list) or not dims:
            raise SpecOverrideError(f"槽位「{label}」的维度必须是非空数组")
        if len(dims) > MAX_DIMENSIONS:
            raise SpecOverrideError(
                f"槽位「{label}」的维度太多（上限 {MAX_DIMENSIONS} 个）")
        clean: list[str] = []
        for d in dims:
            if not isinstance(d, str) or not d.strip():
                raise SpecOverrideError(f"槽位「{label}」的维度必须是字符串")
            text = d.strip()
            if len(text) > MAX_DIMENSION_LEN:
                raise SpecOverrideError(
                    f"槽位「{label}」的维度太长（上限 {MAX_DIMENSION_LEN} 字）")
            base, sep, gran = text.partition("@")
            if not base.strip():
                raise SpecOverrideError(f"槽位「{label}」的维度缺少列名：{text!r}")
            if sep:
                # 🔴 与执行器同一份封闭集合（`utils/metric_dimensions.py`）。
                # 这里先拦一道：坏粒度**在保存时**就报错，而不是等到周日早上
                # 跑出来一份全缺数据的报告。
                if gran.strip().lower() not in DIM_GRANULARITIES:
                    raise SpecOverrideError(
                        f"槽位「{label}」的维度粒度不支持：{gran!r}"
                        f"（可用：{'/'.join(DIM_GRANULARITIES)}）")
            clean.append(text)
        out["dimensions"] = tuple(clean)
    if "chart" in extra:
        chart = extra["chart"]
        if not isinstance(chart, dict) or len(chart) > 8:
            raise SpecOverrideError(f"槽位「{label}」的图配置必须是小对象")
        out["chart"] = chart
    if "filters" in extra:
        filters = extra["filters"]
        if not isinstance(filters, dict) or len(filters) > 10:
            raise SpecOverrideError(f"槽位「{label}」的过滤条件必须是小对象")
        norm: dict = {}
        for k, v in filters.items():
            if not isinstance(v, list) or not v or len(v) > 10:
                raise SpecOverrideError(
                    f"槽位「{label}」的过滤条件 {k} 必须是非空数组")
            norm[str(k)] = [str(x) for x in v]
        out["filters"] = norm
    if "time_range" in extra:
        tr = extra["time_range"]
        if tr == "default":
            out["time_range"] = "default"
        elif isinstance(tr, dict) and {"field", "start", "end"} <= set(tr):
            out["time_range"] = {k: str(tr[k]) for k in ("field", "start", "end")}
        else:
            raise SpecOverrideError(
                f"槽位「{label}」的时间范围必须是 \"default\" 或 {{field,start,end}}")
    return out


def override_from_spec(spec: ReportSpec) -> dict:
    """把一份 spec 摊成覆盖结构（前端「当前生效结构」/「恢复出厂」用）。

    ⚠️ **只带结构**（章节、标题、槽位 label、是否叙述），⛔ 不带指标口径 ——
    槽位的 `time_range` / `filters` / `chart` 这些**跟着基础模板**走（见 `apply_override`）。
    """
    return {
        "title_template": spec.title_template,
        "format": spec.format,
        "sections": [
            {
                "heading": sec.heading,
                "narrative": bool(sec.narrative),
                "narrative_hint": sec.narrative_hint,
                "slots": [m.label for m in sec.metrics],
                "results": [r.label for r in sec.results],
            }
            for sec in spec.sections
        ],
    }


def _text(value, what: str, limit: int) -> str:
    if not isinstance(value, str):
        raise SpecOverrideError(f"{what}必须是字符串")
    text = value.strip()
    if not text:
        raise SpecOverrideError(f"{what}不能为空")
    if len(text) > limit:
        raise SpecOverrideError(f"{what}太长（上限 {limit} 字）：{text[:12]}…")
    if any(ch in text for ch in "\n\r"):
        raise SpecOverrideError(f"{what}不能换行（它会进文档标题与绑定键）")
    return text


def _labels(raw, what: str) -> list[str]:
    if not isinstance(raw, list):
        raise SpecOverrideError(f"{what}必须是数组")
    out: list[str] = []
    for item in raw:
        label = _text(item, f"{what}里的槽位名", MAX_HEADING_LEN)
        if label in out:
            raise SpecOverrideError(
                f"{what}里的槽位名重复：{label}"   # 绑定键会撞车、后一个静默顶掉前一个
            )
        out.append(label)
    return out


def apply_override(base: ReportSpec, override: dict) -> ReportSpec:
    """按覆盖结构从**基础模板**生成一份新 spec。不合法 ⇒ `SpecOverrideError`。

    🔴 槽位的属性先按 **label 逐字**从基础模板继承；基础模板里没有同名槽位 ⇒
    用一个干净的 `MetricSlot`（无图、必需）。🆕 **槽位项可以写成对象**，
    显式覆写 `dimensions/chart/filters/time_range` —— 否则向导自造的每个新槽位
    都继承不到维度，图永远出不来（`docs/report-wizard-design.md` §1）。
    ⛔ 不做模糊匹配：改个标题就静默换成另一个槽位的口径，是本仓最怕的那类错。
    """
    if not isinstance(override, dict):
        raise SpecOverrideError("自定义结构必须是对象")
    unknown = set(override) - _OVERRIDE_KEYS
    if unknown:
        raise SpecOverrideError(f"不认识的字段：{'、'.join(sorted(unknown))}")

    base_metrics = {m.label.strip(): m for sec in base.sections for m in sec.metrics}
    base_results = {r.label.strip(): r for sec in base.sections for r in sec.results}
    base_sections = {sec.heading.strip(): sec for sec in base.sections}

    raw_sections = override.get("sections")
    if not isinstance(raw_sections, list) or not raw_sections:
        raise SpecOverrideError("至少要有一章")
    if len(raw_sections) > MAX_SECTIONS:
        raise SpecOverrideError(f"章节太多（上限 {MAX_SECTIONS} 章）")

    sections: list[SectionSpec] = []
    seen: set[str] = set()
    for i, raw in enumerate(raw_sections, 1):
        if not isinstance(raw, dict):
            raise SpecOverrideError(f"第 {i} 章必须是对象")
        extra = set(raw) - {"heading", "narrative", "narrative_hint", "slots", "results"}
        if extra:
            raise SpecOverrideError(f"第 {i} 章有不认识的字段：{'、'.join(sorted(extra))}")
        heading = _text(raw.get("heading"), f"第 {i} 章标题", MAX_HEADING_LEN)
        if heading in seen:
            raise SpecOverrideError(f"章节标题重复：{heading}")
        seen.add(heading)
        slots = _slot_specs(raw.get("slots") or [], f"第 {i} 章")
        results = _labels(raw.get("results") or [], f"第 {i} 章")
        # 🆕 B2：`narrative` / `narrative_hint` **没给就按同名章节继承**（与槽位同一条
        # 纪律）。不继承的话，调用方只要不显式带这两个键，「结论」章就从"模型写一段"
        # 静默变成一个空标题 —— 文档上看着像排版坏了。
        src = base_sections.get(heading)
        narrative = (bool(raw["narrative"]) if "narrative" in raw
                     else bool(src.narrative if src else False))
        hint = (raw["narrative_hint"] if "narrative_hint" in raw
                else (src.narrative_hint if src else ""))
        if not isinstance(hint, str):
            raise SpecOverrideError(f"第 {i} 章的叙述要求必须是字符串")
        if len(hint) > MAX_NARRATIVE_HINT:
            raise SpecOverrideError(
                f"第 {i} 章的叙述要求太长（上限 {MAX_NARRATIVE_HINT} 字）")
        def _one(item: dict) -> MetricSlot:
            base_slot = base_metrics.get(item["label"]) or MetricSlot(label=item["label"])
            return replace(base_slot, **item)

        sections.append(SectionSpec(
            heading=heading,
            # 🔴 `replace` 而不是重新构造：没显式覆写的属性（`required` 等）
            # 继续按同名槽位继承，⛔ 别让"改了个维度"把「非必需」变成「必需」。
            metrics=tuple(_one(item) for item in slots),
            results=tuple(base_results.get(label) or ResultSlot(label=label)
                          for label in results),
            narrative=narrative,
            narrative_hint=hint,
        ))

    # 🔴 只认**真布尔**：`"false"` / `0` / `"0"` 都能被 `bool()` 判成 True，
    # 而这里的后果是"存量模板被悄悄切成两遍式"（输出逐字变、成本翻倍）。
    two_pass = base.enable_two_pass_narrative
    if "enable_two_pass_narrative" in override:
        raw_flag = override["enable_two_pass_narrative"]
        if not isinstance(raw_flag, bool):
            raise SpecOverrideError("两遍式叙述开关必须是布尔值（true / false）")
        two_pass = raw_flag

    fmt = override.get("format") or base.format
    if fmt not in REPORT_FORMATS:
        raise SpecOverrideError(f"导出格式不支持：{fmt}（可用：{'/'.join(REPORT_FORMATS)}）")
    title = override.get("title_template") or base.title_template
    title = _text(title, "标题模板", MAX_TITLE_LEN)
    layout = override.get("layout") or base.layout
    if layout not in REPORT_LAYOUTS:
        raise SpecOverrideError(
            f"版式不支持：{layout}（可用：{'/'.join(REPORT_LAYOUTS)}）")
    if layout != "plain" and fmt != "docx":
        # 🔴 必须在 `validate_registry` **之前**报成 `SpecOverrideError`：路由只接这一种
        # （其余 `ValueError` 会冒成 500）。自检期那条同口径的规则是第二道闸。
        raise SpecOverrideError(
            f"版式 {layout} 只支持 docx；当前格式是 {fmt}"
            "（pdf/pptx 是另外两套渲染，只能走通用版式）")

    spec = ReportSpec(
        id=base.id, name=base.name, description=base.description,
        sections=tuple(sections), format=fmt, title_template=title,
        version=base.version, requires_modules=base.requires_modules,
        periodic_default=base.periodic_default, layout=layout,
        # 🔴 `visual` / `cover` 是**模板声明**，与"结构"无关。这里不带上它们，
        # 任何改过章节的计划都会静默丢掉模板的视觉档与封面 ——
        # 而计划上写的是"跟随模板"，屏幕上没有任何东西提示"其实没跟"。
        visual=base.visual, cover=base.cover,
        # 🆕 S3 ①：同为**模板声明**。漏带它 ⇒ 自定义结构的计划静默退回单遍式
        # （两遍式那几章写法变了，而"跟随模板"的屏幕上没有任何提示）。
        # 🆕 批 A：覆盖里显式给了就用它，没给就继承模板（与 `visual`/`cover` 同一条）。
        enable_two_pass_narrative=two_pass,
    )
    # 复用声明期自检（槽位总数上限 / 重复 heading / 版本形状 …）—— ⛔ 别另写一套。
    # 🔴 `validate_registry` 抛的是**普通 `ValueError`**（它是 import 期自检），
    # 而这里的所有调用方（路由 / 调度器 / 另存模板）只接 `SpecOverrideError`。
    # 不归一的话："一章都没有数据槽位"这种**用户输入**会冒成 500 / 让调度任务的
    # 那个 asyncio task 直接炸掉（计划行连 `last_error` 都写不上）。
    try:
        validate_registry({spec.id: spec})
    except ValueError as e:
        raise SpecOverrideError(str(e)) from None
    return spec


def resolve_spec(report_id: str, override: dict | None = None
                 ) -> tuple[ReportSpec | None, str]:
    """`(生效模板, 错误原因)`。`override` 空 ⇒ 内置模板原样。

    🔴 调用方**必须**把 `error` 当真：计划到点跑的时候，结构坏了要么如实失败，
    ⛔ 绝不能悄悄回落到内置结构 —— 那样用户会收到一份"章节不对但没人告诉他"的报告。
    """
    base = get_report(report_id)
    if base is None:
        return None, f"模板不存在：{report_id}"
    if not override:
        return base, ""
    try:
        return apply_override(base, override), ""
    except SpecOverrideError as e:
        return None, f"自定义结构不合法：{e}"


def catalog_text() -> str:
    """模板清单（进 `report_generate` 的发现面）。⛔ 空表时返回空串。"""
    bits = []
    for spec in REPORTS.values():
        total = sum(len(s.metrics) for s in spec.sections)
        line = (f"- `{spec.id}`｜{spec.name}（{len(spec.sections)} 章 / {total} 个数据槽位）："
                f"{spec.description}")
        # 🆕 B1b：结果槽位要**逐个列名**——模型按 label 填 `sources`，
        # 不给名字它就只能猜，猜错就是一份缺数据的报告。
        res = [f"{s.heading}.{rs.label.strip()}"
               for s in spec.sections for rs in s.results if rs.label.strip()]
        if res:
            line += "\n  结果槽位（`sources` 的键，逐字）：" + "、".join(f"`{x}`" for x in res)
        bits.append(line)
    return "\n".join(bits)
