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

import json
import re
from dataclasses import dataclass, field, replace

from ..cost.store import MODULE_TYPES
from ..utils.doc_export import LAYOUTS
from ..utils.chart_spec import KINDS as CHART_KINDS, is_map_key, parse_spec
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
#: 🆕 `html` = **网页演示稿**（一页一张幻灯片，浏览器直接放）；与 pptx 同一套分页/主题，
#: 但导出后**不需要任何转换引擎**，文件屏可以直接预览（见 `doc_export._write_html_deck`）。
REPORT_FORMATS: tuple[str, ...] = ("docx", "pdf", "pptx", "html", "md", "png")

#: 版式档。**唯一真相源在文档层**（`utils/doc_export.LAYOUTS`）——
#: 报告侧只是转发它，⛔ 别在这里另抄一份取值域（两边漂了就是"模板认、导出不认"）。
REPORT_LAYOUTS: tuple[str, ...] = LAYOUTS

#: 🆕 2026-10-31（用户：「默认模板太少了，只适用于公安行业」）：模板的**业务域**，
#: 左栏按它分组。🔴 **封闭集合**：自由文本三家能写出「金融」「金融业」「finance」
#: 三个组，左栏就开始各说各的。加一个域 = 改这里 + 发版（与 `MODULE_TYPES` 同纪律）。
#: 顺序**决定左栏分组顺序**（`通用` 一定在前）。
DOMAINS: tuple[str, ...] = ("通用", "公共安全", "金融", "航运物流")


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
    #: 🆕 批 3：**输出形式**。`""` = 跟随（等价 `both`，与历史逐字一致）·
    #: `both` = 表 + 图 · `chart` = 只出图（画不出来时**回落表格**并写明原因）·
    #: `table` = 只出表（即使声明了 `chart` 也不画）。
    #: ⚠️ 与 `chart` 正交：`chart` 决定"画什么"，它决定"要不要画 / 要不要表"。
    #: ⚠️ 追加在最后（不变式 2），位置传参错位是静默的。
    output: str = ""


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
    #: 🆕 2026-11-04：这一章**允许模型在叙述里画一张示意图**（Mermaid）。
    #: 🔴 与 `narrative` 是两个开关：没勾「让模型写一段」就没有地方画图 ⇒
    #: 运行期只看 `narrative and diagram`。图只画结构/流程/分类，⛔ 不画数字，
    #: 数字仍然只走槽位表格（红线 2 不变）。
    #: ⚠️ 追加在最后（模块 docstring 不变式 2）。
    diagram: bool = False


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
    #: ⚠️ 覆盖 docx / pdf / pptx / html / xlsx（🆕 2026-11-08 起 xlsx 也换肤；
    #: 见 `doc_theme` 模块头那张表）。
    #: 🔴 pptx/html 上 `""` **不等于"无色"**：演示稿没有可交付的默认观感，导出层用
    #: `doc_theme.DEFAULT_THEME` 兜底（`_write_pptx` / `_write_html_deck` 的 docstring 写了理由）。
    visual: str = ""
    #: 🆕 装帧：封面页 + 页眉页脚页码（`doc_export.export(..., cover=...)`）。
    #: 🔴 默认 `False` ⇒ 输出与加装帧之前**逐字节一致**（同 `theme=None` 纪律）。
    #: 只认 `format="docx"` / `"pdf"`：pdf 是出完之后由 `doc_export._stamp_pdf`
    #: 统一盖一层（两条渲染路径共用）；pptx/html/png 没有装帧层
    #: （自检期挡住，⛔ 别让界面存成 pptx 还宣称"有封面"）。
    cover: bool = False
    #: 🆕 S3 ①：**两遍式叙述**。`True` ⇒ 数据章逐章隔离写（payload 互相看不见），
    #: 综合章（`narrative=True` 且**没有数据槽位**的章）单独一遍只看定稿正文；
    #: 同时开启逐章数值核对（`narrative_check`，只告警不阻断）。
    #:
    #: 🔴 默认 `False` ⇒ 存量模板**旧行为逐字节不变**（单遍、一次调用写全篇）。
    #: 这不是保守：单遍式下模型看得见全部章节，逐章核对会大面积误报；
    #: 而两遍式的成本是一次报告 N+1 次模型调用，必须由模板自己声明愿意付。
    enable_two_pass_narrative: bool = False
    #: 🆕 2026-10-31：业务域（左栏分组用；取值域 = `DOMAINS`）。
    #: 🔴 追加在**最后**（不变式 2）：位置传参的既有构造不会因此错位。
    #: ⚠️ 自定义模板不单独存它 —— `materialize` 继承基础模板的域；从零建的归「我的模板」。
    domain: str = ""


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
        domain="通用",
        name="数据概览报告",
        description=(
            "通用数据概览：按一到两个指标口径出一份带表与缺口的文档。"
            "用户说「出一份报告」「把这些指标整理成报告」时用。"
            "指标由调用时绑定（bindings），模板本身不带任何域专属内容。"
        ),
        visual="business",
        sections=(
            SectionSpec(
                heading="总览",
                metrics=(MetricSlot(label="核心指标"),),
                narrative=True,
                narrative_hint="先一句话说清本期总体情况（升、降或持平），再引 2 到 3 个关键数支撑；不解释原因，不推算趋势。",
            ),
            SectionSpec(
                heading="分项",
                metrics=(MetricSlot(label="分项指标", required=False,
                                    # 轴由槽位自己的结果集推导（见模块 docstring 末段）。
                                    chart={"type": "bar", "auto": True}),),
                narrative=True,
                narrative_hint="先指出差异最大的分项，再引对应的数说明差距；不推测原因，不判断优劣。",
            ),
            SectionSpec(
                # 🆕 B1c：「结论」是**纯叙述章**（零槽位）—— 它要看着前两章的结论写。
                heading="结论",
                narrative=True,
                narrative_hint="综合前两章写两三句：一句总体判断、一句主要依据、一句风险或数据缺口；建议只写关注方向，不写具体措施。",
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
        domain="公共安全",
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
                narrative_hint="先一句话给出本期案件总量的判断（升、降或持平），再引总数与关键对比数；不自己算同环比，不解释原因。",
            ),
            SectionSpec(
                heading="案件趋势",
                metrics=(MetricSlot(label="逐月立案数", metric="案件数量",
                                    dimensions=("happen_time@month",),
                                    chart={"type": "line", "auto": True,
                                           "title": "逐月立案数"}),),
                narrative=True,
                narrative_hint="说明逐月走势的形状（连续上升、下降或波动，拐点在哪个时段），只用给出的数，不推算下月。",
            ),
            SectionSpec(
                heading="区域分布",
                metrics=(MetricSlot(label="各办案单位立案数", metric="案件数量",
                                    dimensions=("police_unit",),
                                    chart={"type": "bar", "auto": True,
                                           "title": "各办案单位立案数"}),),
                narrative=True,
                narrative_hint="指出立案最多的几个单位及其大致占比，说明是否集中在少数单位；不评价单位工作。",
            ),
            SectionSpec(
                heading="高发时段",
                metrics=(MetricSlot(label="时段分布", metric="案件数量",
                                    dimensions=("happen_time@hour4",),
                                    chart={"type": "bar", "auto": True,
                                           "title": "案件高发时段"}),),
                narrative=True,
                narrative_hint="指出案件最集中的时段及其占比，说明时段特征；不推测作案规律。",
            ),
            SectionSpec(
                heading="结论与建议",
                narrative=True,
                narrative_hint="综合前四章写两三句：总体判断、主要风险点、下一步关注方向；不编数字，不写「形势良好」，不给具体侦查措施。",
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
        domain="公共安全",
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
                narrative_hint="先一句话说清本周总量与变化方向，再引总数与关键数；不自己算同比，不解释原因。",
            ),
            SectionSpec(
                heading="各派出所立案情况",
                metrics=(MetricSlot(label="各派出所立案数", metric="案件数量",
                                    dimensions=("police_unit",),
                                    chart={"type": "bar", "auto": True,
                                           "title": "各派出所立案数"}),),
                narrative=True,
                narrative_hint="指出立案最多的几个派出所及大致占比，说明集中程度；不评价工作成效。",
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
                narrative_hint="说明重点案件在总量中的占比与主要类型；不编处置措施，不推测原因。",
            ),
            SectionSpec(
                heading="下周关注",
                narrative=True,
                narrative_hint="结合前几章写两三句关注重点：一句态势判断、一两句需要盯的方面；不编数字，不写「形势总体平稳」。",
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
        domain="公共安全",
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
                narrative_hint="说明占比最高的类型及其占比，并指出前几类合起来占多少；不推测原因。",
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
                narrative_hint="说明受害程度各档的分布与高发档位；不推算趋势，不评价处置。",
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
                narrative_hint="指出集中在哪些类型与区域，以及集中程度；只复述给出的数，不推测成因。",
            ),
            SectionSpec(
                heading="结论与建议",
                narrative=True,
                narrative_hint="综合前三章写两三句：结构特征、主要风险点、关注方向；不编数字，不给具体侦查措施。",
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
        domain="公共安全",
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
                narrative_hint="先一句话说明资金规模与量级，再引 2 到 3 个关键数；不自己算人均，不解释原因。",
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
                narrative_hint="说明占比最高的转账渠道及其占比，指出渠道集中程度；不推测资金流向。",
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
                narrative_hint="指出被骗本金与跑分走账各自的规模与占比；不推断资金去向。",
            ),
            SectionSpec(
                heading="结论与建议",
                narrative=True,
                narrative_hint="综合前三章写两三句：资金特征、主要风险点、关注方向；不编数字，不给具体处置措施。",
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
    # ═══════════════════════════════════════════════════════
    #  🆕 2026-10-31：涉案账户风险分析（民警视角「断卡/账户治理」这条线的固定件）
    #
    #  🔴 码表照样只抄列注释（`case_account`）：
    #     `account_type`  1银行卡 2微信 3支付宝 4抖音 5虚拟币钱包
    #     `risk_level`    1低 2中 3高危卡农
    #     `freeze_status` 1止付 2冻结（注释里还有 0未冻结；**真库出现过 3**）
    #  ⚠️ `freeze_status` 在真库有 **3**（4 个账户），注释只登记到 2 ⇒ 落进维度时
    #     会渲染成「3（未登记含义）」。本模板只拿它做**过滤**（止付=1 / 冻结=2），
    #     ⛔ 不做分布维度，免得把未登记码值当成一类摆进饼图。
    #  ⚠️ 报告里**没有一个字段是受害人身份信息**（姓名/身份证/手机号/卡号全不取），
    #     所以这份可以对外送银行或上级 —— 这是它排在第一位落地的原因。
    # ═══════════════════════════════════════════════════════
    "case_account_risk": ReportSpec(
        id="case_account_risk",
        domain="公共安全",
        name="涉案账户风险分析",
        description=(
            "涉案账户与资金的画像：账户规模与流入流出、按开户银行分布、"
            "按风险等级的分布，以及止付/冻结情况。不涉及受害人身份信息。"
            "用户说「账户风险分析」「涉案账户情况」「止付冻结情况」时用。"
        ),
        sections=(
            SectionSpec(
                heading="账户与资金总览",
                # 三个单行单列指标并成一张「指标一览」。`涉案账户数` 是**全量**账户数，
                # 与下面按银行/风险等级分组的数同源（同一张 `case_account`）。
                metrics=(MetricSlot(label="账户与资金总览",
                                    metrics=("涉案账户数", "流入总额", "流出总额")),),
                narrative=True,
                narrative_hint="先一句话说明账户规模与资金体量，再引关键数；不自己算人均，不解释原因。",
            ),
            SectionSpec(
                heading="开户银行分布",
                metrics=(MetricSlot(label="各开户银行涉案账户数", metric="涉案账户数",
                                    dimensions=("bank_name",),
                                    chart={"type": "bar", "auto": True,
                                           "title": "各开户银行涉案账户数"}),),
                narrative=True,
                narrative_hint="指出账户最集中的几家银行及大致占比；不推断银行责任。",
            ),
            SectionSpec(
                heading="风险等级分布",
                metrics=(MetricSlot(label="各风险等级账户数", metric="涉案账户数",
                                    dimensions=("risk_level",),
                                    code_map={"risk_level": {"1": "低风险",
                                                             "2": "中风险",
                                                             "3": "高危卡农"}},
                                    chart={"type": "pie", "auto": True,
                                           "title": "各风险等级账户数"}),),
                narrative=True,
                narrative_hint="说明高危与卡农账户的占比及数量；不编处置建议。",
            ),
            SectionSpec(
                heading="止付与冻结",
                # 🔴 「止付」与「冻结」是**两回事**（列注释 1止付 2冻结），合起来报会让
                # 只止付未冻结的账户在文档里消失。两个口径都摆出来。
                metrics=(MetricSlot(label="止付与冻结账户数",
                                    metrics=("止付账户数", "冻结账户数")),),
                narrative=True,
                narrative_hint="分别说明已止付与已冻结的账户数及金额；不要把冻结金额写成「挽损金额」，冻结不等于追回。",
            ),
            SectionSpec(
                heading="结论与建议",
                narrative=True,
                narrative_hint="综合前四章写两三句：总体判断、主要风险点、下一步关注；不编数字，不写「形势总体平稳」。",
            ),
        ),
        format="docx",
        title_template="涉案账户风险分析（{period}）",
        version="1.0.0",
        requires_modules=("nl2sql",),
        periodic_default="0 9 1 * *",
        layout="official",
        cover=True,
        visual="business"
    ),
    "data_quality": ReportSpec(
        id="data_quality",
        domain="公共安全",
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
                narrative_hint="先一句话说明各表数据量的总体情况，再引最大与最小的表；只复述给出的数。",
            ),
            SectionSpec(
                heading="关键字段空值率",
                # 🔴 **绑定前空着**：空值率必须由空间自己的指标写出口径
                # （`SUM(字段 IS NULL)/COUNT(*)`），代码声明期⛔ 不内联表达式（不变式 3）。
                # `required=False` ⇒ 没绑就整块略过，⛔ 不标红 —— 它是"可选补强"，
                # 不是这份报告答应了却没做到的东西。
                metrics=(MetricSlot(label="关键字段空值率", metric="", required=False),),
                narrative=True,
                narrative_hint="若这一章没有数据，如实写「本次未核对空值率」，不要写成「空值率为 0」；有数据时指出空值率最高的字段。",
            ),
            SectionSpec(
                heading="逻辑删除口径",
                metrics=(MetricSlot(label="已逻辑删除记录数", metric="", required=False),),
                narrative=True,
                narrative_hint="若这一章没有数据，如实写「本次未核对逻辑删除」，不要写成「没有已删除数据」；有数据时指出存在逻辑删除的表。",
            ),
            SectionSpec(
                heading="巡检结论",
                narrative=True,
                narrative_hint="综合前三章写两三句：数据可用性判断、主要问题、建议核对方向；未取到的项要如实列出，不编数字。",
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
    # ── 🆕 2026-10-31：跨行业模板（用户：「默认模板太少了，只适用于公安行业」）──
    # 🔴 这三份**一个指标名都不写死**（`metric=""`）：非公安空间没有本仓那套反诈
    # 指标字典，写死名字 ⇒ 每一格都「缺数据」，等于发了一份空壳。槽位留给运行期
    # 按 label 绑定/同名匹配；`required=False` 的分项是"可选补强"，没绑就整块略过。
    # ✅ 行业模板交付的是**结构与写作要求**（章节 / 图表 / 叙述口径 / 版式），
    # 指标本身由各空间自己绑 —— 这才是能跨租户分发的那部分。
    "ops_weekly": ReportSpec(
        id="ops_weekly",
        domain="通用",
        name="经营周报",
        description=(
            "通用的经营周报：本期核心指标、分项走势、重点变化与问题建议。"
            "用户说「出一份周报」「本周经营情况」时用；指标由调用时绑定，"
            "模板本身不带任何行业专属口径。"
        ),
        sections=(
            SectionSpec(
                heading="本期概览",
                metrics=(MetricSlot(label="核心指标"),),
                narrative=True,
                narrative_hint="先一句话说清本期总体表现（好于、持平或弱于预期），再引 2 到 3 个关键数；不解释原因。",
            ),
            SectionSpec(
                heading="分项走势",
                metrics=(MetricSlot(label="分项指标", required=False,
                                    chart={"type": "line", "auto": True}),),
                narrative=True,
                narrative_hint="先指出走势差异最大的分项，再引对应的数说明变化；不推测原因，不预测下期。",
            ),
            SectionSpec(
                heading="重点变化",
                metrics=(MetricSlot(label="变化指标", required=False),),
                narrative=True,
                narrative_hint="说明本期值得关注的变化及其幅度（用给出的数）；没有取到就如实写缺口。",
            ),
            SectionSpec(
                heading="问题与建议",
                narrative=True,
                narrative_hint="综合前几章写两三句：主要问题、依据、建议关注方向；不编数字，不写空泛表态。",
            ),
        ),
        format="docx",
        title_template="经营周报（{period}）",
        version="1.0.0",
        requires_modules=("nl2sql",),
        periodic_default="0 8 * * 1",
        layout="brief",
        visual="business",
    ),
    "finance_risk_monthly": ReportSpec(
        id="finance_risk_monthly",
        domain="金融",
        name="金融风控月报",
        description=(
            "金融风控月报：风险总量与结构、处置进展、下月关注点。"
            "用户说「出一份风控月报」「这个月风险情况」时用。"
        ),
        sections=(
            SectionSpec(
                heading="风险总览",
                metrics=(MetricSlot(label="核心指标"),),
                narrative=True,
                narrative_hint="先一句话给出本期风险总量的判断，再引总量与结构上的关键数；不自己算比例，不解释原因。",
            ),
            SectionSpec(
                heading="风险结构",
                metrics=(MetricSlot(label="分项指标", required=False,
                                    chart={"type": "bar", "auto": True}),),
                narrative=True,
                narrative_hint="说明风险在各维度上的分布与集中度，指出占比最高的两类；不推测成因。",
            ),
            SectionSpec(
                heading="处置进展",
                metrics=(MetricSlot(label="处置指标", required=False),),
                narrative=True,
                narrative_hint="说明处置进展的关键数；没有取到就如实写「本期未核对」，不要写成 0。",
            ),
            SectionSpec(
                heading="结论与建议",
                narrative=True,
                narrative_hint="综合前几章写两三句：风险判断、主要关注点、下一步方向；不编数字，不写套话。",
            ),
        ),
        format="docx",
        title_template="金融风控月报（{period}）",
        version="1.0.0",
        requires_modules=("nl2sql",),
        periodic_default="0 9 1 * *",
        layout="official",
        visual="business",
        cover=True,
    ),
    "shipping_ops_weekly": ReportSpec(
        id="shipping_ops_weekly",
        domain="航运物流",
        name="航运运营周报",
        description=(
            "航运运营周报：运量与准班总览、航线与港口分布、延误与异常、结论建议。"
            "用户说「出一份航运周报」「本周运营情况」时用。"
        ),
        sections=(
            SectionSpec(
                heading="运营总览",
                metrics=(MetricSlot(label="核心指标"),),
                narrative=True,
                narrative_hint="先一句话说清本期运量与准班情况，再引关键数；不解释原因。",
            ),
            SectionSpec(
                heading="航线与港口分布",
                metrics=(MetricSlot(label="分项指标", required=False,
                                    chart={"type": "bar", "auto": True}),),
                narrative=True,
                narrative_hint="说明运量在航线或港口上的分布与集中度，指出占比最高的两处；不推测成因。",
            ),
            SectionSpec(
                heading="准点与延误",
                metrics=(MetricSlot(label="准点指标", required=False),),
                narrative=True,
                narrative_hint="说明准点与延误的关键数及延误集中的环节；没有取到就如实写「本期未核对」。",
            ),
            SectionSpec(
                heading="结论与建议",
                narrative=True,
                narrative_hint="综合前几章写两三句：运营判断、主要关注点、建议方向；不编数字，不写空泛表态。",
            ),
        ),
        format="docx",
        title_template="航运运营周报（{period}）",
        version="1.0.0",
        requires_modules=("nl2sql",),
        periodic_default="0 8 * * 1",
        layout="brief",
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
        # 🆕 2026-10-31：分组键。**出厂注册表**必须声明（`reg is REPORTS`）；
        # 其它注册表（用例里的临时 spec / free_plan 这类合成 spec）可以留空 ——
        # 空 = 不归类，不是错。写了一个不认识的值才是错（那会落进「其它」而没人发现）。
        if spec.domain and spec.domain not in DOMAINS:
            raise ValueError(
                f"报告模板 {spec.id} 的 domain {spec.domain!r} 不在 DOMAINS 里；"
                f"可用：{list(DOMAINS)}（分组键写错 ⇒ 模板落进「其它」而没人发现）")
        if not spec.domain and reg is REPORTS:
            raise ValueError(
                f"出厂模板 {spec.id} 没声明 domain（左栏分组无家可归 ⇒ "
                f"它会被塞进「我的模板」，用户翻行业时永远看不到它）")
        if spec.visual and spec.visual not in _THEMES:
            raise ValueError(
                f"报告模板 {spec.id} 的 visual {spec.visual!r} 不认识；"
                f"可用：{sorted(_THEMES)}（空串 = 不加视觉层）")
        if spec.layout != "plain" and spec.format != "docx":
            # 🔴 公文那套字体/页边距/层级序号只有 docx 那套渲染认。放行 ⇒ 用户按 pdf
            # 存，界面写着"公文版式"，拿到的却是一份通用版式 —— 而报告上**看不出来**。
            raise ValueError(
                f"报告模板 {spec.id} 的 layout={spec.layout} 只支持 format=docx；"
                f"当前是 {spec.format!r}（pdf/pptx/html/png 只能走通用版式 layout=plain）")
        if spec.cover and spec.format not in ("docx", "pdf"):
            # 🔴 装帧只在 docx 与 pdf 两套出口里有（pdf 由 `_stamp_pdf` 盖）。
            # 放行 ⇒ 用户按 pptx 存、界面写着"有封面"，拿到的是一份没有封面的文件
            # —— 而这一点在文件上**看不出来**。
            raise ValueError(
                f"报告模板 {spec.id} 开了 cover 却只支持 format=docx/pdf；"
                f"当前是 {spec.format!r}（pptx/html/png 没有装帧层）")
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
                  "enable_two_pass_narrative",
                  # 🆕 批 3b：**只改输出形式**的局部覆盖（`{"章.槽位": "chart"}`）。
                  # 🔴 它不带 `sections` ⇒ 结构仍跟随模板（⛔ 不固化）；
                  # 出厂模板上也能配「只出图 / 只出表」的唯一入口。
                  "slot_outputs",
                  # 🆕 2026-11-04：**只改图型**的局部覆盖（`{"章.槽位": "pie"}`）。
                  # 与 `slot_outputs` 同形：不带 `sections` ⇒ 结构仍跟随模板。
                  # 没有它，想换图型只能「改成自定义结构」⇒ 计划被固化、不再跟模板。
                  "slot_charts",
                  # 🆕 2026-11-04：**只在哪些章允许画示意图**（`["处置流程"]`）。
                  # 与上面两个局部覆盖同一条纪律：不带 `sections` ⇒ 结构跟随模板。
                  # 出厂模板是只读的，没有它就只能「改成自定义结构」才能勾示意图。
                  "diagram_sections",
                  # 🆕 2026-11-05：**只改分组维度**（`{"章.槽位": ["区域"]}`）。
                  # 用户原话：「这个 sql 没有选择着色的列…前端是不是应该让其选择好呢」。
                  # 🔴 与上面三个同形：不带 `sections` ⇒ 结构仍跟随模板。
                  # 没有它，想加一列分组只能「改成自定义结构」⇒ 计划被固化、不再跟模板。
                  "slot_dims"}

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
_SLOT_OVERRIDE_KEYS = {"label", "dimensions", "chart", "filters", "time_range", "output"}

#: 🆕 批 3：槽位输出形式（`""` = 跟随/默认）。⛔ 不扩成自由文本：写错一个词
#: 就等于「整份报告少了图」或「只出图、画不出来时只剩一行说明」。
SLOT_OUTPUTS = ("both", "chart", "table")

#: 维度一项最多多长（`表.列@粒度` 也就几十个字符）。
MAX_DIMENSION_LEN = 96
#: 一个槽位最多几个分组维度。⛔ 再多的图也没法读，且每个维度都进 GROUP BY。
MAX_DIMENSIONS = 4

#: 槽位图配置允许的键。🔴 `x` / `group` / `series` = **显式列映射**：
#: 用户在预览里看过真实结果集后自己指定画哪一列，运行时⛔ 不再调 `derive_spec` 猜。
#: ⚠️ `time_axis` / `additive` 是向导写进来的**挑图型提示**（`wizard.py:590-597`），
#: ⛔ 不能当成"不认识的键"拒掉 —— 那会让存量计划一保存就 400。
_CHART_KEYS = {"type", "map", "x", "group", "series", "auto",
               "title", "unit", "time_axis", "additive"}


def _clean_slot_chart(chart, label: str) -> dict:
    """校验并归一一个**槽位图配置**（模板结构 / 计划覆盖共用）。

    🔴 显式列映射必须在**保存时**校验形状：等出报告才发现「地图只能有 1 根数值列」
    = 用户已经等完一轮取数（用户原话：「不能说是生成报告之后再去暴露问题」）。
    """
    if not isinstance(chart, dict) or len(chart) > len(_CHART_KEYS):
        raise SpecOverrideError(f"槽位「{label}」的图配置必须是小对象")
    unknown = sorted(set(chart) - _CHART_KEYS)
    if unknown:
        raise SpecOverrideError(
            f"槽位「{label}」的图配置里有不认识的键：" + "、".join(unknown))
    kind = str(chart.get("type") or "").strip().lower()
    if kind and kind != "auto" and kind not in CHART_KINDS:
        raise SpecOverrideError(
            f"槽位「{label}」的图型不支持：{kind!r}"
            f"（可用：auto / {' / '.join(CHART_KINDS)}）")
    out = dict(chart)
    if kind == "map":
        map_key = str(out.get("map") or "").strip()
        if not is_map_key(map_key):
            raise SpecOverrideError(
                f"槽位「{label}」选了地图，但没有指定地图包"
                "（例如 3301 是杭州市；可用包见 /api/v1/maps）")
        out["map"] = map_key
    else:
        # 切回非地图图型时**丢掉**旧包键（与前端 `slotKindChart` 同一条形状）。
        out.pop("map", None)

    x = out.get("x")
    has_x = isinstance(x, str) and bool(x.strip())
    series = out.get("series")
    has_series = isinstance(series, list) and any(str(s).strip() for s in series)
    if not has_x and not has_series:
        # `auto: false` 不带列 ⇒ 运行时既不推导、又缺 `x`/`series`（`build_option`
        # 直接抛）。这种形状只可能是界面漏发了列，保存时就拦下。
        if out.get("auto") is False:
            raise SpecOverrideError(
                f"槽位「{label}」关掉了自动选轴，但没有指定画图用的列"
                "（`x` 与 `series`）")
        return out
    if not has_x or not has_series:
        raise SpecOverrideError(
            f"槽位「{label}」的列映射必须**同时**给 `x` 与 `series`")
    if not kind or kind == "auto":
        raise SpecOverrideError(
            f"槽位「{label}」指定了画图用的列，但没有指定具体图型（`type`）")
    probe = {"type": kind, "x": x, "group": out.get("group") or "",
             "series": series, "map": out.get("map") or ""}
    norm, why = parse_spec(json.dumps(probe, ensure_ascii=False))
    if norm is None:
        raise SpecOverrideError(f"槽位「{label}」的列映射不成立：{why}")
    out["x"] = norm["x"]
    out["series"] = list(norm["series"])
    if norm.get("group"):
        out["group"] = norm["group"]
    else:
        out.pop("group", None)
    # 🔴 有显式列 ⇒ 运行时⛔ 不许再调 `derive_spec`（否则用户选的列被静默丢掉）。
    out["auto"] = False
    return out


def _clean_dimensions(dims, label: str) -> tuple[str, ...]:
    """校验并归一槽位的分组维度（`列` / `列@粒度`）。

    🔴 单独抽出来给**两处**用：结构里的槽位对象（`_slot_extra`）与计划级
    `slot_dims` 覆盖。各写一份必然漂 —— 一处认 `hour4`、另一处不认，结果就是
    "保存时能过、跑起来整份缺数据"。
    """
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
    return tuple(clean)


def _slot_extra(extra: dict, label: str) -> dict:
    """校验并归一槽位的四个可覆写属性。**形状**在这里管，**列是否存在**在执行器管。"""
    out: dict = {}
    if "dimensions" in extra:
        out["dimensions"] = _clean_dimensions(extra["dimensions"], label)
    if "chart" in extra:
        # 图型是封闭集合；`auto` / 空串 = 按数据形状挑（`runner.render_chart_png`）。
        # 显式列映射（`x` / `series`）也必须在这里过一遍 —— 用户原话：
        # 「不能说是生成报告之后再去暴露问题」。
        out["chart"] = _clean_slot_chart(extra["chart"], label)
    if "output" in extra:
        val = str(extra["output"] or "").strip().lower()
        # 空串 = 跟随（与"没写这个键"等价）。显式写别的词 ⇒ 保存时就 400。
        if val and val not in SLOT_OUTPUTS:
            raise SpecOverrideError(
                f"槽位「{label}」的输出形式不支持：{val!r}"
                f"（可用：{' / '.join(SLOT_OUTPUTS)}）")
        if val:
            out["output"] = val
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
                "diagram": bool(sec.diagram),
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


def _apply_slot_outputs(sections: list[SectionSpec], raw) -> list[SectionSpec]:
    """按 `章节.槽位` 覆盖输出形式。**只认已存在的槽位** —— 写错一个名字就 400：
    静默忽略会让人以为"只出图"生效了，而报告照旧带着表。"""
    if not isinstance(raw, dict):
        raise SpecOverrideError("slot_outputs 必须是对象（槽位键 → 输出形式）")
    wanted: dict[str, str] = {}
    for key, value in raw.items():
        label = str(key or "").strip()
        if not label:
            raise SpecOverrideError("slot_outputs 里的槽位键不能为空")
        val = str(value or "").strip().lower()
        if not val or val not in SLOT_OUTPUTS:
            raise SpecOverrideError(
                f"槽位「{label}」的输出形式不支持：{val or '（空）'!r}"
                f"（可用：{' / '.join(SLOT_OUTPUTS)}）")
        wanted[label] = val
    known = {slot_key(sec.heading, m.label): m
             for sec in sections for m in sec.metrics}
    unknown = sorted(set(wanted) - set(known))
    if unknown:
        raise SpecOverrideError(
            "slot_outputs 里的槽位不存在：" + "、".join(unknown[:5]))
    out: list[SectionSpec] = []
    for sec in sections:
        metrics = tuple(
            replace(m, output=wanted[slot_key(sec.heading, m.label)])
            if slot_key(sec.heading, m.label) in wanted else m
            for m in sec.metrics
        )
        out.append(replace(sec, metrics=metrics) if metrics != sec.metrics else sec)
    return out


def _chart_with_kind(chart, kind: str) -> dict:
    """把槽位图型换成 `kind`。🔴 与前端 `slotKindChart` 同一条形状：

    * `auto` ⇒ **删掉** `type`（不是写 `type="auto"`：`derive_spec` 只认没 type）；
    * 具体图型 ⇒ `type=<kind>`；
    * 两种都置 `auto=True` ⇒ 由数据形状定轴，选形状不选轴。

    🔴 **换图型一律丢掉显式列映射**（`x` / `group` / `series`）：柱状图用的
    「地区 / 金额」直接拿去画地图必错，留着就是"用户以为换掉了、其实还在"。
    """
    out = dict(chart or {})
    if kind == "auto":
        out.pop("type", None)
    else:
        out["type"] = kind
    if kind != "map":
        # 🔴 换离地图必须**丢掉包键**（与前端 `slotKindChart` 同一条形状）：
        # 留着它，下次切回地图会静默复活上一座城市。
        out.pop("map", None)
    for stale in ("x", "group", "series"):
        out.pop(stale, None)
    out["auto"] = True
    return out


def _apply_slot_charts(sections: list[SectionSpec], raw) -> list[SectionSpec]:
    """按 `章节.槽位` 覆盖图型 / 列映射。**只认已存在的槽位** —— 写错一个名字就 400：
    静默忽略会让人以为换了图型，而报告照旧画柱状图。"""
    if not isinstance(raw, dict):
        raise SpecOverrideError("slot_charts 必须是对象（槽位键 → 图型）")
    # 值可以是图型字符串（`bar` / `auto` / …），也可以是
    # `{"type": "map", "map": "3301"}` —— 地图必须带包键，没有第二份地方能放它；
    # 再进一步可以是 `{"type": "bar", "x": "地区", "series": ["金额"], "auto": false}`
    # —— 用户在预览里看过真实结果集后**指定**画图用哪几列。
    wanted: dict[str, dict] = {}
    for key, value in raw.items():
        label = str(key or "").strip()
        if not label:
            raise SpecOverrideError("slot_charts 里的槽位键不能为空")
        if isinstance(value, dict):
            cfg = _clean_slot_chart(value, label)
        else:
            val = str(value or "").strip().lower()
            if val != "auto" and val not in CHART_KINDS:
                raise SpecOverrideError(
                    f"槽位「{label}」的图型不支持：{val or '（空）'!r}"
                    f"（可用：auto / {' / '.join(CHART_KINDS)}）")
            cfg = {"type": val}
        wanted[label] = cfg
    known = {slot_key(sec.heading, m.label): m
             for sec in sections for m in sec.metrics}
    unknown = sorted(set(wanted) - set(known))
    if unknown:
        raise SpecOverrideError(
            "slot_charts 里的槽位不存在：" + "、".join(unknown[:5]))

    def _with_slot_chart(m, cfg: dict) -> dict:
        kind = str(cfg.get("type") or "auto").strip().lower()
        chart = _chart_with_kind(m.chart, kind)
        if cfg.get("map"):
            chart["map"] = cfg["map"]
        for k in ("x", "group", "series", "auto", "title", "unit",
                  "time_axis", "additive"):
            if k in cfg:
                chart[k] = cfg[k]
        return chart

    out: list[SectionSpec] = []
    for sec in sections:
        metrics = tuple(
            replace(m, chart=_with_slot_chart(
                m, wanted[slot_key(sec.heading, m.label)]))
            if slot_key(sec.heading, m.label) in wanted else m
            for m in sec.metrics
        )
        out.append(replace(sec, metrics=metrics) if metrics != sec.metrics else sec)
    return out


def _apply_slot_dims(sections: list[SectionSpec], raw) -> list[SectionSpec]:
    """按 `章节.槽位` 覆盖**分组维度**。**只认已存在的槽位** —— 写错一个名字就 400：
    静默忽略会让人以为"加了分组"，而报告照旧只有一个数、图照旧画不出来。

    值 = 维度数组（`["区域"]` / `["happen_time@month"]`），与结构里槽位对象的
    `dimensions` 同一份校验（`_clean_dimensions`）。
    """
    if not isinstance(raw, dict):
        raise SpecOverrideError("slot_dims 必须是对象（槽位键 → 维度数组）")
    wanted: dict[str, tuple[str, ...]] = {}
    for key, value in raw.items():
        label = str(key or "").strip()
        if not label:
            raise SpecOverrideError("slot_dims 里的槽位键不能为空")
        wanted[label] = _clean_dimensions(value, label)
    known = {slot_key(sec.heading, m.label) for sec in sections for m in sec.metrics}
    unknown = sorted(set(wanted) - known)
    if unknown:
        raise SpecOverrideError(
            "slot_dims 里的槽位不存在：" + "、".join(unknown[:5]))
    out: list[SectionSpec] = []
    for sec in sections:
        metrics = tuple(
            replace(m, dimensions=wanted[slot_key(sec.heading, m.label)])
            if slot_key(sec.heading, m.label) in wanted else m
            for m in sec.metrics
        )
        out.append(replace(sec, metrics=metrics) if metrics != sec.metrics else sec)
    return out


def _apply_diagram_sections(sections: list[SectionSpec], raw) -> list[SectionSpec]:
    """按章节标题显式给出「允许画示意图」的集合。

    🔴 **给了就是完整集合**：没列出的章节一律关（包括模板自己声明开的）——
    否则用户取消勾选之后它又"跟随模板"变回来，而屏上没有任何东西提示。
    🔴 标题写错 ⇒ 400：静默忽略会让人以为示意图开了，导出件里却一张都没有。
    """
    if not isinstance(raw, list):
        raise SpecOverrideError("diagram_sections 必须是章节标题数组")
    wanted: set[str] = set()
    for item in raw:
        heading = _text(item, "diagram_sections 里的章节标题", MAX_HEADING_LEN)
        wanted.add(heading)
    known = {sec.heading.strip() for sec in sections}
    unknown = sorted(wanted - known)
    if unknown:
        raise SpecOverrideError(
            "diagram_sections 里的章节不存在：" + "、".join(unknown[:5]))
    return [replace(sec, diagram=sec.heading.strip() in wanted)
            for sec in sections]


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
    if raw_sections is None and ("slot_outputs" in override or "slot_charts" in override
                                 or "diagram_sections" in override
                                 or "slot_dims" in override):
        # 🆕 批 3b：**只改输出**。用基础章节合成一份**恒等结构**再走下面同一套
        # 校验/继承 —— 这样槽位属性一个字节都不变，计划也**没有** `sections` 键
        # ⇒ 模板以后改章节，这条计划仍然跟着变（⛔ 不固化）。
        raw_sections = [
            {"heading": sec.heading, "narrative": sec.narrative,
             "narrative_hint": sec.narrative_hint,
             "slots": [{"label": m.label} for m in sec.metrics],
             "results": [r.label for r in sec.results]}
            for sec in base.sections
        ]
    if not isinstance(raw_sections, list) or not raw_sections:
        raise SpecOverrideError("至少要有一章")
    if len(raw_sections) > MAX_SECTIONS:
        raise SpecOverrideError(f"章节太多（上限 {MAX_SECTIONS} 章）")

    sections: list[SectionSpec] = []
    seen: set[str] = set()
    for i, raw in enumerate(raw_sections, 1):
        if not isinstance(raw, dict):
            raise SpecOverrideError(f"第 {i} 章必须是对象")
        extra = set(raw) - {"heading", "narrative", "narrative_hint", "diagram",
                            "slots", "results"}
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
        # 🆕 2026-11-04：与 `narrative` 同一条继承纪律。🔴 只认**真布尔**：
        # `"false"` 用 `bool()` 会判成 True ⇒ 这一章悄悄多画一张图，而屏上勾选是空的。
        diagram = (raw["diagram"] if "diagram" in raw
                   else bool(src.diagram if src else False))
        if not isinstance(diagram, bool):
            raise SpecOverrideError(f"第 {i} 章的「允许画示意图」必须是布尔值")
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
            diagram=diagram,
        ))

    if "slot_outputs" in override:
        sections = _apply_slot_outputs(sections, override["slot_outputs"])
    if "slot_charts" in override:
        sections = _apply_slot_charts(sections, override["slot_charts"])
    if "slot_dims" in override:
        sections = _apply_slot_dims(sections, override["slot_dims"])
    if "diagram_sections" in override:
        sections = _apply_diagram_sections(sections, override["diagram_sections"])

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
            "（pdf/pptx/html 是另外几套渲染，只能走通用版式）")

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
        # 🆕 2026-10-31：**分组键也是模板声明**，与结构无关 ⇒ 必须继承。
        # 漏带它 ⇒ 任何改过章节的自定义模板 domain 变成 ""，左栏落进「我的模板」，
        # 而屏上只会觉得"这些模板被放错组了"（不报错）。
        domain=base.domain,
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
