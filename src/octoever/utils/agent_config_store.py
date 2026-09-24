"""工作台左栏落在 `Tenant.config["agent_config"]` 上的那点配置。

🔴 **只有 `kb_ids` 一个键，而且它刻意住在这里而不是 `mcp_ext`。**
`mcp_ext` 那三张表（`enabled` / `disabled_skills` / `disabled_tools`）全是**授权与裁剪**
（见 `utils/tenant_mcp_ext.py` 的模块 docstring）；「本空间默认检索哪几个库」既不是授权、
也不改变任一工具装不装配，它是**检索口径的默认值**。挤进 `mcp_ext` 只会让
`admin/tenant_routes.py` 的未知键白名单长出一个语义完全不同的成员。

⚠️ 这也是本文件**不扩 `TenantConfigStoreMixin._items` 那一族**的原因：那族方法
（`_items` / `_items_ref` / `_find`）服务的都是**列表**形态的配置
（`datasources` / `sources` / `data_sources`），而这里是**一个 dict**。
复用 `_config_locked` / `_get_config` / `_save_config` 这三件套（跨 store 租户锁 +
`FOR UPDATE` 行锁 + 深拷贝写回）就够，别为了对称硬套列表 API。

## 🔴 一条**已知代价**（不修，但必须写在脸上）

多选进 `kb_ids` 之后，检索侧传的是**列表**，而 `doc_store.get_config(list)`
会**返回整套默认值**（`utils/doc_store.py` 里那句 `if isinstance(kb_id, list): return dict(defaults)`）
⇒ **每个库自己的检索配置被丢掉**。后果**分两级，别混为一谈**：

| 被丢掉的 | 后果 | 级别 |
|---|---|---|
| `embed_model` | **整个库检索不到** —— 见下 | 🔴 漏检 |
| `rerank_enabled` | 库里开了重排，多选时**不重排** | 🟡 质量降级 |
| `min_score` / `hybrid_weight` / `search_method` | 阈值 / 混合权重失效，检索方式回落 `vector` | 🟡 质量降级 |

### 🔴 第一行是**漏检**，不是"降级"，措辞别写轻

写入时集合按**该库自己的** `embed_model` 选（`doc_store.py:585-587`，
`_collection_for(_model_from_cfg(cfg))`）⇒ 用非默认向量模型的库，chunk 落在
**后缀集合** `{tenant}_{COLL}_{slug}` 里。而多选检索时 `_candidates` 用
`_model_for(kb_id)`（`:1025-1026`）→ 列表 → 默认 ⇒ `embed_model=""` ⇒ 只查 **base 集合**。
`_kb_where` 的 `$in` 过滤是在**被查集合内部**按 metadata 过滤的（`:984-992`）——
目标库的块**压根不在那个集合里**，过滤条件帮不上忙。

⇒ 表现是「知识库里没有检索到相关内容」，用户得出"这个库没这份资料"的结论，
**实际是根本没去查它**，且不报错、无日志。
⚠️ 触发条件是**库里配过非默认 `embed_model`** —— 全用默认模型的空间**不受影响**。

### ⚠️ 一条**容易记错**的（我记错过，订正在此）：`top_k` **不在**上面那张表里

`agent/tools.py::_kb_search`（`:219-226`）**总是**显式传 `top_k`
（`_DEFAULT_KB_TOP_K = 8`，夹 1..20），而 `test_retrieve` 是
`tpk = top_k or cfg.get("top_k", ...)`（`doc_store.py:1254`）
⇒ **库自己的 `top_k` 在单选时也没生效**。它不是多选引入的损失，⛔ 别列进"被丢掉的"里。

⇒ **多选只在「用默认向量模型 + 默认检索配置的库」上等价于单选**，
⛔ 别让界面看起来比单选更强 —— 界面文案见 `AgentConfigPanel.vue` 的 `.cfg-note`。

这不是本批引入的：`folder_id` 那条跨库路径**今天就是这样**（`tools.py::_kb_search`
的 folder 分支）。三条修法都要先定「多库时用谁的模型 / 配置」——
① 按库分别查再合并（N 次 query，天然正确、代价是延迟）② 多选时禁止混用不同
`embed_model` 的库 ③ 保持现状但**落一条告警**（至少别静默）。本批明确不改。
"""

from __future__ import annotations

import logging
import threading

from ..models.base import get_meta_session
from ..models.core import Tenant as TenantModel
from .tenant_config_store import TenantConfigStoreMixin, _config_locked

logger = logging.getLogger(__name__)

_CONFIG_KEY = "agent_config"

#: 勾选上限（设计稿 B4）。**前端禁用计数与 pydantic `max_length` 都从这里取口径**，
#: 改一处要同时改 `api/routes_agent.py::AgentConfigRequest.kb_ids` 的字段约束。
MAX_KB_IDS = 5


def kb_ids_of(raw) -> list[str]:
    """把库里读到的原始值归一成 `kb_ids`。**任何畸形 ⇒ 空列表**（= 走租户默认库）。

    ⚠️ 与 `utils/tenant_mcp_ext.py::_stop_list` 逐字同一条纪律：**只认字符串元素**，
    非字符串的忽略而不是整块扔掉。但**方向相反** —— 那边是停用表（脏值 = 少停用一个，
    fail-open），这里是**要检索哪几个库**（脏值 = 少检索一个库）。
    两者的共同点是「一次误写不该静默变成另一件事」，所以都逐元素判。

    ⚠️ `isinstance(table, str)` 必须显式排除：字符串是序列，`for x in "kb1"` 会
    **逐字符迭代** ⇒ 一个手写的 `"kb_1"` 会被读成 `["k", "b", "_", "1"]` 四个"库 id"
    —— 而这里的垃圾**不是无害的**（不像停用表那样匹配不上就没事）：它们会被当成库 id
    传进检索路径。直接拒掉。

    🔴 **本函数不做归属校验**（那是 `doc_store.owned_kb_ids` 的职责，且必须拿**真实租户**
    去查库）。这里只保证形状：一个非空字符串列表。写侧与读侧都要过这一层，因为
    **形状**的失效形态与**归属**的失效形态是两件事（前者 400、后者收窄/400）。
    """
    if not isinstance(raw, dict):
        return []
    table = raw.get("kb_ids")
    if not isinstance(table, list) or isinstance(table, str):
        return []
    return [k for k in table if isinstance(k, str) and k]


def _ordered_unique(kb_ids) -> list[str]:
    """去重但**保序**（不是 `sorted`）—— 勾选顺序对用户有意义，且 folder 分支本来就保序。

    用 `sorted` 会让「我明明把 A 放在前面」变成一个没人能解释的现象。
    """
    seen: set[str] = set()
    out: list[str] = []
    for k in kb_ids or []:
        if isinstance(k, str) and k and k not in seen:
            seen.add(k)
            out.append(k)
    return out


class AgentConfigStore(TenantConfigStoreMixin):
    """按空间读写 `Tenant.config["agent_config"]`。

    写路径经 `_config_locked` 跨 store 共享租户锁 + `FOR UPDATE` 行锁串行化
    （防并发整包覆盖丢 key，见 `utils/tenant_config_store.py`）。
    """

    _config_key = _CONFIG_KEY

    def kb_ids(self, tenant_id: str) -> list[str]:
        """本空间勾选的知识库 id。**没配过 = 空列表**（= 走租户默认库，与今天零变化）。

        🔴 返回的是**库里的原值**，不保证这些库还在、也**不保证它们属于本空间**
        （配置可能比库活得久，也可能被人手改过）。拿去检索**必须**先过
        `doc_store.owned_kb_ids` —— 见 `api/routes_agent.py::_build_ctx`。
        """
        session = get_meta_session()
        try:
            cfg = self._get_config(session, tenant_id) or {}
        finally:
            session.close()
        return kb_ids_of(cfg.get(_CONFIG_KEY))

    @_config_locked
    def set_kb_ids(self, tenant_id: str, kb_ids) -> list[str] | None:
        """整块替换勾选表，返回落库后的值（去重保序）；**租户不存在时返回 `None`**。

        🔴 **整块替换，不做嵌套合并** —— 与 `mcp_ext.disabled_skills` 翻转后的口径一致：
        「从数组里删掉 = 取消勾选」是唯一的恢复手段，合并就永远取消不了。

        ⚠️ 不校验归属、不校验上限：调用方（`PUT /agent/config`）必须做，且它必须在
        **拿到真实 `tenant_id`** 的地方做。本函数只负责落盘。
        """
        clean = _ordered_unique(kb_ids)
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            cfg[_CONFIG_KEY] = {"kb_ids": clean}
            self._save_config(session, row, cfg)
            return clean
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


_store: AgentConfigStore | None = None
_store_lock = threading.Lock()


def get_agent_config_store() -> AgentConfigStore:
    """进程内单例（照 `get_datasource_store` 的写法）。"""
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                _store = AgentConfigStore()
    return _store
