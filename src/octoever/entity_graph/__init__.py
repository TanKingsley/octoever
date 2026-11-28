"""实体关系检索 / 研判图谱（P0）。

设计稿：`docs/entity-relation-retrieval-design.md` v0.3
落地清单：`docs/entity-graph-p0-plan.md`

📌 与 `octoever.semantic.graph`（术语关系图）**不是同一个东西**：那个画的是语义层术语，
这里画的是业务库里的实体与关系。
"""

from __future__ import annotations

#: 内置领域包在这里登记（E1b）。
#
# 🔴 **⛔ 把这两行搬进 `domain_pack.py`**：`finance_pack` 要从 `domain_pack` 取
# `DomainPack/NodeType/EdgeKind`，两边互 import 之后，「谁先被 import」决定成不成环
# —— 直接 `import octoever.entity_graph.finance_pack` 那条路会拿到半初始化的模块。
# 包 `__init__` 一定先跑完，这里是唯一与导入顺序无关的位置。
from . import domain_pack as _domain_pack
from . import finance_pack as _finance_pack
from . import port_pack as _port_pack

_domain_pack.register_pack(_finance_pack.FINANCE_PACK)
_domain_pack.register_pack(_port_pack.PORT_PACK)

__all__ = ["step", "vocab"]
