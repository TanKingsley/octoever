"""实体关系检索 / 研判图谱（P0）。

设计稿：`docs/entity-relation-retrieval-design.md` v0.3
落地清单：`docs/entity-graph-p0-plan.md`

📌 与 `octoever.semantic.graph`（术语关系图）**不是同一个东西**：那个画的是语义层术语，
这里画的是业务库里的实体与关系。
"""

from __future__ import annotations

__all__ = ["step", "vocab"]
