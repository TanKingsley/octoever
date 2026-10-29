"""报告定义（B1）：**平台声明模板，平台写骨架，模型只填叙述**。

设计与理由见 `docs/report-definition-design.md`。分两批落地：

* **B1a**：`ReportSpec` + 声明期自检 + 指标槽位 + 槽位绑定 + 骨架组装 +
  缺口标记 + `report_generate` 工具 + `report_runs` 证据链。
* **B1b（本批）**：`ResultSlot` + `ToolCtx.query_results` 结果登记簿 +
  `sources` 映射（组合本次会话里已经查过的结果，判据 J7）。
* **B1c / B1d**：图表与叙述、定期执行。

⛔ 本包只管"报告长什么样"；取数、权限、导出**全部复用既有实现**
（指标执行器 / `doc_export` + `AgentAttachmentStore`），⛔ 不要在这里另开一条读库路径。
"""

from .builder import build_report
from .spec import REPORTS, ReportSpec, MetricSlot, ResultSlot, SectionSpec, get_report

__all__ = [
    "REPORTS",
    "ReportSpec",
    "MetricSlot",
    "ResultSlot",
    "SectionSpec",
    "get_report",
    "build_report",
]
