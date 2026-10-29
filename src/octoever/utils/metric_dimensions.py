"""维度时间粒度的**唯一取值域**（`列@粒度`）。

为什么单独一个文件：`api/routes_metrics.py`（执行期渲染 SQL）与
`report/spec.py`（保存期校验计划结构）都要用它。放在任一边都会让另一边
反向依赖（`api` ↔ `report` 循环），各写一份则会**漂**——一处加了 `week`、
另一处不认，结果是"保存时能过、跑起来整份缺数据"。

🔴 这仍然是一个**封闭集合**：⛔ 不接受任意表达式（`DATE_FORMAT(col, '%Y-%m-%d %H:%i')`
这类自由填写一旦开口，表达式白名单、`_literal` 的转义面、sqlglot 的成本闸门
三条同时失效）。

键 → 输出列名与渲染模板的唯一实现在 `routes_metrics._DIM_GRANULARITIES`；
本文件只管**取值域**与对外的中文说明。
"""

from __future__ import annotations

#: 全部合法粒度。⛔ 顺序即报错文案里的展示顺序。
DIM_GRANULARITIES: tuple[str, ...] = ("day", "week", "month", "hour4")

#: 中文说明（报错文案与界面提示共用，⛔ 别在别的文件里另编一套）。
DIM_GRANULARITY_LABELS: dict[str, str] = {
    "day": "按日",
    "week": "按周",
    "month": "按月",
    "hour4": "按四小时时段（00-05/06-11/12-17/18-23）",
}
