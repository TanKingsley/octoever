"""工作台左栏落在 `Tenant.config["agent_config"]` 上的那点配置。

🔴 **`kb_ids` 刻意住在这里而不是 `mcp_ext`**（块里另有 `context_turns` 与
`max_iters` / `total_timeout_s` 两组，都是"这个空间怎么跑"的运行参数）。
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
from datetime import datetime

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


#: 记忆轮数的取值范围（含端点）。**与 `api/schemas.py::AgentConfigRequest.context_turns`
#: 的 `ge/le` 和路由层的第二道校验同一条口径**（三处同源，改一处要一起改）。
#: - `0` = **不带上历史**（合法的、有意义的取值：有些问句就该独立回答）
#: - ⛔ 别把下界写成 1：那会让"不要历史"这个正当需求表达不出来，
#:   而它的表现形式会是"我设了 0，它却按 5 轮回答"。
#: 上限 30 是**成本闸**：每多一轮就多一份 `agent_context_answer_max` 长的上下文进
#: 每次模型调用，30 轮 × 长答案已经是单轮 token 的大头。
MIN_CONTEXT_TURNS = 0
MAX_CONTEXT_TURNS = 30

#: 记忆轮数的内层键名。
_CONTEXT_TURNS_SUBKEY = "context_turns"

#: **两个预算**（轮次上限 / 整轮总预算秒）的取值范围（含端点）。
#: **三处同源**：这里、`api/schemas.py::AgentConfigRequest` 的 `ge/le`、
#: 以及 `api/routes_agent.py::put_agent_config` 的第二道校验。改一处要一起改。
#:
#: 🔴 `MAX_AGENT_ITERS` **不是**随手取的：2026-10-02 之前它**等于** `agent.css` 里
#: `.trace-panel .tp-round.rc0~rc7` 的档数（8），理由是"档数 >= 上限 ⇒ 一条任务内
#: 没有两段同色"。**那个理由已被产品决策推翻**（同日：上限抬到 30、色档保持 8），
#: 现在是**接受**第 9 轮起颜色重复。
#: ⇒ 现行不变量只剩一条，也是判据现在钉的那条：**相邻两段必不同色**。
#: 它由 `'rc' + (g.idx % N)` 与 `N >= 2` 直接给出（§`test_轮次色档_相邻不同色且取模数等于档数`）。
#: 为什么不扩到 30 档：色相环 30 等分后相邻两色人眼分不出来，扩档只会让判据变绿，
#: 不会让界面更好读 —— 那是**为了过闸门而改产品**。碰撞仍然存在，只是碰撞间隔 = 8 轮。
#: ⛔ 仍然**必须**：色档数与取模数**永远相等**（`TracePanel.vue` 的取模数与 `agent.css`
#: 的档数不一 ⇒ 最后几档的类名根本没有对应样式，色条会**褪成默认色**）。
#: 钉它的是 `frontend-agent/checks/trace_struct_check.js`。
#:
#: ⚠️ 下界是 **1**（不是 0）：0 轮 = 一次模型调用都不发，那是"关掉这个功能"，
#: 归模块开关管，⛔ 别让它变成一个会 200 的空转配置。
MIN_AGENT_ITERS = 1
MAX_AGENT_ITERS = 30

#: 整轮预算（秒）。下界 30 是"一轮模型调用都跑不完"以下没有意义（实测 ~25s/轮）；
#: 上界 1200（20 分钟）= 平台默认（750s）的 1.6 倍。
#: 🔄 演变：1800 → 900（同日第三次）→ **1200**（同日第四次）。
#: 🔴 **为什么不是 900**：900 恰好 = `MAX_AGENT_ITERS(30) × 每轮典型 25s` 的**天花板**
#: 本身 ⇒ 滑块拉到最右端与停在中段，能跑的时长**没区别**，右端那一段是假的。
#: 1200 才让"连续命中慢工具"（同一轮内多个工具是**串行**的）那种形状有余量。
#: ⛔ 1800 不恢复：它要每轮均值 60s 才够得到，仍是碰不到的安全阀。
#: ⚠️ 它**不是** SSE / 租约的约束（心跳照跳，**判据是心跳不是时长**）—— 纯粹是产品闸。
#: 📌 上界必须 ≥ `MAX_AGENT_ITERS × MIN_SECONDS_PER_ITER`（30 × 25 = 750），否则
#: 「拉到最高轮次」这一档**无论预算怎么填都会 400**（耦合校验用的正是这个乘积）。
#: ✅ 1200 ≥ 750，这条成立，而且留了 450s 余量。
MIN_TOTAL_TIMEOUT_S = 30.0
MAX_TOTAL_TIMEOUT_S = 1200.0

#: 耦合下限：**每多跑一轮，最坏耗时至少多这么多秒**。
#: 来源是 `config.py:143-148` 那次实测（"5 轮 × 那次实测的 ~25s/轮 ≈ 125s"）,
#: 那段注释一直只写在纸上、没有任何函数执行它 —— 这个常量是它第一次可执行。
MIN_SECONDS_PER_ITER = 25.0

#: 两个预算的内层键名。
_MAX_ITERS_SUBKEY = "max_iters"
_TOTAL_TIMEOUT_SUBKEY = "total_timeout_s"

#: 🆕 批 9：**单次 run 内、一次模型调用最多发进去多少 token** 的取值范围（含端点）。
#: **三处同源**（同 `MIN_AGENT_ITERS` 那条）：这里、`api/schemas.py::AgentConfigRequest`
#: 的 `ge/le`、`api/routes_agent.py::put_agent_config` 的第二道校验。改一处要一起改。
#:
#: 🔴 下界 **16000 不是随手取的**：闸门判的是「**输入估算 + 输出预留** ≤ 上限」，
#: 而预留是 `1.5 × llm_max_tokens`（8192）≈ **12288**。下界必须 **> 预留**，否则
#: 这个值一配进去，**任何**输入（哪怕只有系统提示词）都判超限 ⇒ 每一轮都在裁剪，
#: 用户看到的是"这东西疯了"。16000 给 12288 留了约 3.7k 的头寸。
#: ⚠️ 它同时是**成本闸**：上限越大，每轮真发出去的 token 越多（值不值得由空间自己定）。
#:
#: 🔴 上界 1000000（100 万）：够到当前最大窗口的模型，且**不是**"放开"——
#: 放开只能由"这个空间没配过"（库里 `None` ⇒ 回落 `settings.agent_context_input_max`，
#: 见 `config.py` 那段的 `0 ⛔ 不是关闭`）表达。
MIN_CONTEXT_INPUT_MAX = 16000
MAX_CONTEXT_INPUT_MAX = 1000000

#: 输入 token 上限的内层键名。
_CONTEXT_INPUT_MAX_SUBKEY = "context_input_max"

#: 🆕 代码沙箱（`docs/agent-compute-sandbox-design.md` §4.6 / §6.2）的两个内层键。
#:
#: 🔴 `run_python_on` **缺键 = 关**，与模块开关（缺键 = 开）与停用表（缺键 = 全开）
#: **方向都相反**，这是刻意的：它开的是一个**执行面**，不是既有模块的开关。
#: 按常规加进 `build_tools` 会让**所有存量空间**在升级后静默多出一个能跑任意 Python
#: 的工具，只靠审批拦 —— 而审批在"任务行建不出来"的降级路径上**整个不生效**
#: （见 `registry.py::ToolSpec.needs_approval` 那段）。⇒ 必须显式 opt-in。
_RUN_PYTHON_SUBKEY = "run_python_on"
_RUN_PYTHON_DAY_SUBKEY = "run_python_day"
#: 🆕 批 6a：**并行派发**（`run_subagents`）的空间 opt-in。**缺键 = 关**。
#:
#: 🔴 为什么与 `run_subagent`（默认装）方向相反：单发一次是"多看几眼资料"，
#: 而并行 N 个是**同时**起 N 条模型调用 + N 条工具链。本仓的资源预算
#: （2 核 4G，见 `docs/agent-compute-sandbox-design.md` §5.2）撑得住偶发一次单发，
#: 撑不住"每个空间默认就能一次开 8 路"。⇒ 与 `run_python` 同档：**显式开通**。
#: ⚠️ 它只是个**成本/资源**开闸，不是安全边界 —— 子运行仍然只读、仍然有日配额。
_SUBAGENTS_PARALLEL_SUBKEY = "subagents_parallel_on"
#: 🆕 子智能体（阶段 3）的日配额，与 `run_python` **分开记账**：
#: 两者是两种成本（一个是沙箱 CPU，一个是模型调用），合用一个计数器会让
#: "今天跑过 3 次代码"变成"不能再派子智能体"——对用户完全不可解释。
_SUBAGENT_DAY_SUBKEY = "subagent_day"
#: 🆕 对话推送批（`send_notification`）：**当日成功送达人数**，与前两个计数器
#: **分开记账** —— 推送是"对外发消息"，它的滥用形态（刷屏）与沙箱 CPU / 模型调用
#: 都不是一回事，合成一个计数器会让用户看到"今天已经跑过 3 次代码，不能再发消息"。
#: ⚠️ 与另外两个不同，本子键**每次调用可能一次 +N**（N = 收件人数）；
#: 判上限与自增仍在同一把锁里（`_take_daily_quota(..., n=N)`）。
_NOTIFY_DAY_SUBKEY = "notify_day"

#: **输出预留系数**（批 9）：闸门判的是「输入估算 + 预留 ≤ 上限」，⛔ 不是"输入 ≤ 上限"。
#: 发模型的是输入，而回复要占输出额度（`llm_max_tokens` = 8192，且**工具调用的参数
#: 也算输出**）⇒ 预留取它的 **1.5 倍**，给参数留位置。
OUTPUT_RESERVE_FACTOR = 1.5


def output_reserve_tokens(llm_max_tokens: int) -> int:
    """由 `settings.llm_max_tokens` 算出**输出预留**（token）。

    🔴 它是一个**函数**而不是散在各处的一个乘法（同 `budget_mismatch` 的理由）：
    "上限"与"预留"这两处一旦各算各的，漂移的形态是——闸门按 A 判、校验按 B 判，
    而两边都不报错：用户把上限设成刚好够用的值，界面说"设置成功"，
    实际每一轮都在裁剪。⛔ 别在这里夹下限（那是 `MIN_CONTEXT_INPUT_MAX` 的事）。
    """
    return int(llm_max_tokens * OUTPUT_RESERVE_FACTOR)

#: 已启用「方案」的内层键名。
#:
#: 🔴 它是**白名单**：键不在 / 值是空表 = **一条都不启用**。
#: ⛔ 别改成停用表（"默认全开、逐个关"）—— 方案注入的是**指令文本**，
#: 那等于"平台一发版就静默改变所有空间的模型行为"。理由逐字写在
#: `agent/skills/prompt.py` 开头的第 3 条不变式里。
_SCENARIO_IDS_SUBKEY = "scenario_ids"

#: 🆕 批 8 流程：内层块里存**当前启用的那一条**流程的 id。
#: 🔴 与 `_SCENARIO_IDS_SUBKEY` 的差别只有一处，但那一处是**形态级**的：
#: 那边是**列表**（并列多选），这边是**单个字符串**（互斥单选）。
#: ⛔ 别"顺手统一"成列表 —— 两条流程会在同一轮里各说各的，而且**没有任何红灯**
#: （理由写在 `agent/skills/staged.py` 开头）。
#: ⚠️ 三态同 `scenario_ids`：键不在 = 没启用；空串 = 明确关掉；有值 = 启用这一条。
_FLOW_ID_SUBKEY = "flow_id"

#: 🆕 S5′b：内层块里存**本空间勾选的上传技能** id（列表）。
#:
#: 🔴 **它为什么不并进 `scenario_ids`**（这是本批唯一一处存储形状决策）：
#: 上传的 `drive_mode` 也是 `prompt`，看上去"并进去正好"。但两份 id 的**白名单
#: 来源不同**（平台注册表 vs 磁盘名册），而**常驻配额**（`MAX_SCENARIO_IDS` /
#: `MAX_UPLOADED_IDS`）是各自注册表的一部分 ⇒ 并成一个列表之后，"这条算不算数、
#: 由谁截断"必须由**两个模块共同**回答，而它们各自的截断都发生在自己那次
#: 白名单过滤**之后**：`prompt.enabled_ids` 会把不认识的 id 丢掉再数，上传那批
#: 于是既没被它数到、也没被它截到 —— 结果是**两个 3 相加等于 6**，而没有任何一处
#: 报错。这正是本仓反复记账的「一个事实两处回答」。
#: ⇒ 各存各的键，**每份配额在自己的模块里被唯一地执行一次**。
#: ⚠️ 线仍是一条（`skill_ids`），拆分在 `agent/skills/catalog.py::validate_and_split`。
#:
#: ⚠️ 三态同 `scenario_ids`：键不在 = 没勾；空表 = **明确全部取消**；有值 = 勾了这几条。
_UPLOADED_SKILL_IDS_SUBKEY = "uploaded_skill_ids"


def _merge_block(cfg: dict, patch: dict) -> None:
    """把 `patch` 合并进内层 `agent_config` 块 —— **其余子键原封不动**。

    ## 🔴 这个函数存在是因为这里有一个**必踩**的坑（已踩过一次）

    加 `context_turns` 之前，`set_kb_ids` 写的是**整块替换**：
    `cfg[_CONFIG_KEY] = {"kb_ids": clean}`。当时块里只有一个键 ⇒ 看不出问题。
    一旦块里有**第二个**写面（记忆轮数），整块替换的后果是：
    **存知识库选择会抹掉轮数、存轮数会抹掉知识库** —— 而两次保存都会返回 200，
    用户看到的是"我设好的轮数自己变回默认了"，且**没有任何报错**。
    ⇒ 写内层必须**读-改-写**（这里），⛔ 别在任何子键的 setter 里重建整个 dict。

    ## ⚠️ 两个刻意的选择

    1. **不认识的子键保留**（`{**block, **patch}`）——块里可能有过别的写面留下的键
       （例如超管门户 / 将来别的分组的配置），整块重建等于顺手删掉它们。
    2. **畸形块当空块**（不是抛）：块不是 dict 时（手改过库 / 早期版本写坏）
       按"没配过"处理 ⇒ 本次写入之后块变正常，而不是永远写不进去。
       与 `kb_ids_of` 的"任何畸形 ⇒ 走默认"同一条纪律：一次误写不该让功能永久卡死。
    """
    block = cfg.get(_CONFIG_KEY)
    if not isinstance(block, dict):
        block = {}
    cfg[_CONFIG_KEY] = {**block, **patch}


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
        """**整表**替换勾选表（这一个子键），返回落库后的值（去重保序）；租户不存在 ⇒ `None`。

        🔴 「整块替换」的范围是**`kb_ids` 这个子键**，不是整个 `agent_config` 块
        —— 块级的合并由 `_merge_block` 负责（⚠️ 那里写着"整块替换会抹掉别的键"那个坑）。
        `kb_ids` 自身仍是整表语义，与 `mcp_ext.disabled_skills` 翻转后的口径一致：
        「从数组里删掉 = 取消勾选」是唯一的恢复手段，**子键内**合并就永远取消不了。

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
            _merge_block(cfg, {"kb_ids": clean})
            self._save_config(session, row, cfg)
            return clean
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ── 记忆轮数（工作台「记忆轮数」分组） ────────────────────────
    def context_turns(self, tenant_id: str) -> int | None:
        """本空间配置的**记忆轮数**；**没配过 / 值畸形 ⇒ `None`**（= 跟随平台默认）。

        🔴 `None` 与 `0` 是**两件事**，⛔ 别在调用方用 `or` 合并：
        `None` = 这个空间没表过态 ⇒ 回落 `settings.agent_context_turns`（平台默认）；
        `0` = 空间管理员明确要求**不带上历史**。写成 `context_turns(...) or default`
        会让 `0`（合法取值）被静默改成默认值 —— 这正是本仓
        `crawler-p0-hardening` 里记着的那个"`x or 60` 吞掉 0"的老坑。

        ⚠️ **读面 fail-open**：任何异常（缺列/库抖动）都当"没配过"⇒ 回落平台默认。
        历史读不到**不该**让整轮问答崩（消费点在
        `agent/conversation_store.py::history`，那是每次提问的必经之路）。
        """
        session = get_meta_session()
        try:
            cfg = self._get_config(session, tenant_id) or {}
        finally:
            session.close()
        return context_turns_of(cfg.get(_CONFIG_KEY))

    @_config_locked
    def set_context_turns(self, tenant_id: str, turns: int) -> int | None:
        """写记忆轮数（子键级合并，见 `_merge_block`）；租户不存在 ⇒ `None`。

        ⚠️ 范围校验**不在这里**（调用方 `PUT /agent/config` 必须做，且必须在拿到
        真实 `tenant_id` 的地方做）—— 与 `set_kb_ids` 同一条分工。本函数只落盘。
        🔴 但**类型**要归一：传进来的若是 `bool`（`True` 是 `int` 的子类）或字符串，
        落库会变成 `true` / `"5"`，而读侧只认 int ⇒ 表现为"设了但没生效"。
        这里 `int(turns)` + 显式拒 `bool`。
        """
        if isinstance(turns, bool):
            raise TypeError("context_turns 不接受 bool（True/False 是 int 的子类）")
        value = int(turns)
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            _merge_block(cfg, {_CONTEXT_TURNS_SUBKEY: value})
            self._save_config(session, row, cfg)
            return value
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ── 「方案」（工作台「方案」分组） ────────────────────────
    def scenarios_block(self, tenant_id: str) -> dict:
        """取本空间 `agent_config` 的**内层块**（原始 dict），给「方案」的三个纯函数用。

        🔴 为什么**回整块**而不是回一个 `list[str]`：读面有两个消费者，而它们需要
        的东西不一样 —— 装配路径只要"启用了哪些"（`scenarios.enabled_ids` 会做白名单），
        管理面还要知道"库里存着哪些**注册表里已经没有**的 id"（`catalog` 的
        `unknown_ids`，不回吐的话界面会出现"勾了 3 条只显示 2 条且清不掉"）。
        回一个已经过滤过的列表等于把后者**永久丢掉**。

        ⚠️ **读面 fail-open**：任何异常（缺列 / 库抖动 / 租户不存在）都回 `{}`
        ⇒ `enabled_ids({})` = `[]` ⇒ **一条都不挂载**。
        ⚠️ 这条与"缺键=开"的那些**方向相反**，不是笔误：这里读不到的最坏后果是
        "少注一段指令"（功能退回到今天的样子），而不是"给模型一套没人批准的规矩"。
        """
        try:
            session = get_meta_session()
            try:
                cfg = self._get_config(session, tenant_id) or {}
            finally:
                session.close()
            block = cfg.get(_CONFIG_KEY)
            return block if isinstance(block, dict) else {}
        except Exception:
            logger.warning("读取空间「方案」配置失败，按「一条都没启用」处理", exc_info=True)
            return {}

    # ── 「流程」（工作台「流程」分组，批 8） ──────────────────
    def flow_block(self, tenant_id: str) -> dict:
        """取本空间 `agent_config` 的**内层块**（原始 dict），给 `agent/skills/staged.py` 的纯函数用。

        🔴 与 `scenarios_block` **逐字同款**（含 fail-open 的方向），差别只有一处：
        那边回的是"启用了**哪些**"（列表），这边回的是"启用了**哪一条**"（单选）。
        ⚠️ 回整块而不是回一个字符串，理由与那边相同：管理面还要知道
        "库里存着一个**注册表里已经没有的** id"（`catalog` 的 `unknown_id`）——
        回一个已过滤的值等于把后者**永久丢掉**，界面上表现为"勾了却清不掉"。

        ⚠️ **读面 fail-open**：任何异常（缺列 / 库抖动 / 租户不存在）都回 `{}`
        ⇒ `enabled_flow({})` = `None` ⇒ **一条都不挂载**。方向与 `scenarios_block`
        逐字相同（读不到的最坏后果是"少注一段指令"，不是"给模型一套没人批准的规矩"）。
        """
        try:
            session = get_meta_session()
            try:
                cfg = self._get_config(session, tenant_id) or {}
            finally:
                session.close()
            block = cfg.get(_CONFIG_KEY)
            return block if isinstance(block, dict) else {}
        except Exception:
            logger.warning("读取空间「流程」配置失败，按「一条都没启用」处理", exc_info=True)
            return {}

    # ── 「上传技能」（工作台「技能」分组，S5′b） ──────────────
    def uploaded_block(self, tenant_id: str) -> dict:
        """取本空间 `agent_config` 的**内层块**，给 `agent/skills/card.py` 的纯函数用。

        🔴 与 `scenarios_block` / `flow_block` **逐字同款**（含 fail-open 的方向）。
        三个方法内容相同而**刻意不合并成一个**：它们是三个模块各自的读面，
        合起来之后"谁在读这一块"就没有答案了（同 `agent/skills/` 那三条注入路径
        各守一份判据的理由）。

        ⚠️ **读面 fail-open**：任何异常都回 `{}` ⇒ 一条上传技能都不挂名片。
        方向与那两处逐字相同：读不到的最坏后果是"少注一段指令"。
        """
        try:
            session = get_meta_session()
            try:
                cfg = self._get_config(session, tenant_id) or {}
            finally:
                session.close()
            block = cfg.get(_CONFIG_KEY)
            return block if isinstance(block, dict) else {}
        except Exception:
            logger.warning("读取空间「上传技能」配置失败，按「一条都没启用」处理",
                           exc_info=True)
            return {}

    @_config_locked
    def set_uploaded_skill_ids(self, tenant_id: str, ids: list[str]) -> list[str] | None:
        """写本空间勾选的上传技能 id（子键级合并，见 `_merge_block`）。

        🔴 **空表要真的写进去**（= "把全部上传技能都摘掉"），同 `set_scenario_ids`
        里 `[]` 那条：不传 / 空 / 有值是三件不同的事。

        ⚠️ 范围/存在性校验**不在这里**（`PUT /agent/config` 必须做）——
        与 `set_scenario_ids` 同一条分工：名册在 `agent/skills/uploaded.py`（而且是
        **磁盘**），从 `utils` 反向 import 会把「配置存储」与「运行时」搅在一起。
        """
        value = list(dict.fromkeys(
            v.strip() for v in ids
            if not isinstance(v, bool) and isinstance(v, str) and v.strip()))
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            _merge_block(cfg, {_UPLOADED_SKILL_IDS_SUBKEY: value})
            self._save_config(session, row, cfg)
            return value
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def tenants_using_uploaded_skill(self, skill_id: str) -> list[str]:
        """**哪些空间正勾着这条上传技能** —— 只读，给上传那条路的"告知"用。

        🔴 为什么非有不可：覆盖一个**同 id** 的包，改的是**每一个勾着它的空间**的
        系统提示词（内容进的是它们的 `messages[0]`）。此前上传侧完全不知道有几个
        这样的空间 —— `uploaded.uninstall` 刻意不看引用面，而这一面也没有别的读口。
        ⇒ 不报数的话，「我覆盖了一下」与「我改了 N 个空间的模型行为」是同一件事
        的两种说法，而管理员只看到前一种。

        ⚠️ **两种情形共用这一个数**（调用方的文案要同时罩住）：
          · 这条本来就在盘上 ⇒ 那些空间**已经在用**，新内容是**替换**；
          · 这条先前被卸载过、空间侧还留着 id ⇒ 它们**下次提问会直接恢复**挂载
            （白名单是"盘上有没有"，见 `agent/skills/card.py::enabled_uploaded_ids`）
            —— 这一条才是真正没人同意过的那一步。
        ⛔ 别在这里替它们清 id（"重装即恢复"会跟着一起消失，而空间管理员会以为
        "我装回来了怎么不生效"）—— 那条路的取舍写在 `uploaded.uninstall` 的 docstring。

        ⚠️ **只读 + fail-open**：读不出来回空表（同 `uploaded_block`）。这个数只是
        **提示**，算不出来时最坏的后果是"少说一句"，⛔ 绝不能让一次上传失败。
        ⚠️ 全表扫 `tenants.config`：空间数是十位数量级，一次 SELECT 两列足够；
        ⛔ 别为此加 JSON 路径查询 —— SQLite 与 MySQL 的 JSON 语法不同，
        换来的是一处**只在生产库上**才走到的方言分支。
        ⚠️ 返回**排序后**的 id：同一个库状态两次调用要给出同一个答案，
        否则测试与提示都在抖。
        """
        if not isinstance(skill_id, str) or not skill_id:
            return []
        try:
            session = get_meta_session()
            try:
                rows = session.query(TenantModel.tenant_id,
                                     TenantModel.config).all()
            finally:
                session.close()
        except Exception:
            logger.warning("统计「哪些空间勾了这条上传技能」失败，按「没有空间在用」处理",
                           exc_info=True)
            return []
        out: list[str] = []
        for tenant_id, cfg in rows:
            block = (cfg or {}).get(_CONFIG_KEY) if isinstance(cfg, dict) else None
            raw = block.get(_UPLOADED_SKILL_IDS_SUBKEY) if isinstance(block, dict) else None
            if not isinstance(raw, (list, tuple)):
                continue
            for v in raw:
                # ⚠️ `bool` 要显式拒（`True` 是 `int` 的子类）——同 `card.py` 那句。
                if isinstance(v, bool) or not isinstance(v, str):
                    continue
                if v.strip() == skill_id:
                    if isinstance(tenant_id, str) and tenant_id:
                        out.append(tenant_id)
                    break
        return sorted(out)

    @_config_locked
    def set_scenario_ids(self, tenant_id: str, ids: list[str]) -> list[str] | None:
        """写已启用的方案 id（子键级合并，见 `_merge_block`）；租户不存在 ⇒ `None`。

        ⚠️ 范围/存在性校验**不在这里**（调用方 `PUT /agent/config` 必须做）——
        与 `set_kb_ids` / `set_context_turns` 同一条分工。本函数**只落盘**，
        归一也只归**形状**（去空白 / 去重 / 丢非字符串），⛔ 不查注册表：
        注册表在 `agent/skills/prompt.py`，从 `utils` 反向 import `agent` 会把
        「配置存储」和「运行时」搅在一起（且那个 import 只能是惰性的，更难看）。

        🔴 **空表要真的写进去**（⛔ 不是"没传就不动"）：`[]` 的意思是
        **"把全部方案关掉"**，与"这次没提到它"是两件事 ——
        同 `context_turns` 里 `0` 与"不传"那条注释。调用方只在
        `req.scenario_ids is not None` 时进来，所以这里收到的 `[]` 一定是**明确要求**。
        """
        value = list(dict.fromkeys(
            v.strip() for v in ids
            if not isinstance(v, bool) and isinstance(v, str) and v.strip()))
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            _merge_block(cfg, {_SCENARIO_IDS_SUBKEY: value})
            self._save_config(session, row, cfg)
            return value
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def set_flow_id(self, tenant_id: str, flow_id: str) -> str | None:
        """写启用的流程 id（子键级合并，见 `_merge_block`）；租户不存在 ⇒ `None`。

        🔴 **空串 = 明确要求关掉**（⛔ 不是"没传就不动"）：调用方只在
        `req.flow_id is not None` 时进来，所以这里收到的 `""` 一定是**明确要求** ——
        同 `set_scenario_ids` 里 `[]` 那条（两处的三态规则一致：
        **不传 / 空 / 有值**是三件不同的事）。

        ⚠️ 范围/存在性校验**不在这里**（`PUT /agent/config` 必须做）——
        与 `set_scenario_ids` / `set_kb_ids` 同一条分工，理由逐字相同：
        注册表在 `agent/skills/staged.py`，从 `utils` 反向 import `agent` 会把
        「配置存储」和「运行时」搅在一起。本函数**只落盘**，归一也只归**形状**。
        """
        # ⚠️ 判型**必须在 `.strip()` 之前**（`bool` 要先于 `str` 挡：`True` 不是 str，
        # 但写反了会先炸 `AttributeError` —— 形状归一不该让整个请求 500）。
        value = "" if isinstance(flow_id, bool) or not isinstance(flow_id, str) \
            else flow_id.strip()
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            _merge_block(cfg, {_FLOW_ID_SUBKEY: value})
            self._save_config(session, row, cfg)
            return value
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ── 两个预算（工作台「预算」分组） ────────────────────────
    def budgets(self, tenant_id: str) -> tuple[int | None, float | None]:
        """本空间配置的 **(轮次上限, 整轮总预算秒)**；**没配过 / 值畸形 ⇒ `None`**。

        🔴 **两个值一次读出来**，⛔ 别拆成两个方法：它们是一笔账（`budget_mismatch`），
        拆开读既会多付一次库查询，也会让调用方以为"可以只配一个"。

        ⚠️ `None` 与具体值是两件事（同 `context_turns`）：`None` = 这个空间没表态
        ⇒ 消费点回落 `settings`。⛔ 别在调用方用 `or` 合并 —— `0` 不在合法域内，
        但同样的写法在 `context_turns` 那里吞过 0（见那处的注释）。

        ⚠️ **读面 fail-open**：任何异常（缺列 / 库抖动）都当"没配过"⇒ 回落平台默认。
        预算读不到**不该**让整轮问答起不来。
        """
        session = get_meta_session()
        try:
            cfg = self._get_config(session, tenant_id) or {}
        finally:
            session.close()
        raw = cfg.get(_CONFIG_KEY)
        return max_iters_of(raw), total_timeout_of(raw)

    @_config_locked
    def set_budgets(self, tenant_id: str, *, max_iters: int | None = None,
                    total_timeout_s: float | None = None,
                    ) -> tuple[int | None, float | None] | None:
        """写两个预算（**子键级合并**，见 `_merge_block`）；租户不存在 ⇒ `None`。

        🔴 **两个键必须在这一个方法里、这一把锁下写** —— 它们是**一对**：
        耦合校验（`budget_mismatch`）看的是**生效的那一对**，而生效值取决于库里
        已有的一半。拆成两个 setter 的话，两次 `_merge_block` 读-改-写各读各的旧块，
        后写的那次会**用旧的一半覆盖刚写的那一半**（`_merge_block` 是读-改-写，
        不是原子的 merge）⇒ 表现为"同时改轮次和预算，只有一个生效"。

        ⚠️ `None` 的语义是**这一次不动它**（与 `PUT /agent/config` 全端点一致），
        ⛔ 不是"删掉它" —— 本批没有"改回跟随平台默认"的入口（同 `context_turns`）。
        ⚠️ 范围 / 耦合校验**不在这里**（调用方 `PUT /agent/config` 必须做，
        且必须在拿到真实 `tenant_id` 的地方做）—— 与 `set_kb_ids` 同一条分工。
        🔴 但**类型**要归一：`bool` 是 `int` 的子类，落库会变成 `true`，
        而读侧只认 int ⇒ 表现为"设了但没生效"。这里显式拒 `bool`。
        """
        patch: dict[str, int | float] = {}
        if max_iters is not None:
            if isinstance(max_iters, bool):
                raise TypeError("max_iters 不接受 bool（True/False 是 int 的子类）")
            patch[_MAX_ITERS_SUBKEY] = int(max_iters)
        if total_timeout_s is not None:
            if isinstance(total_timeout_s, bool):
                raise TypeError("total_timeout_s 不接受 bool")
            patch[_TOTAL_TIMEOUT_SUBKEY] = float(total_timeout_s)
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            _merge_block(cfg, patch)
            self._save_config(session, row, cfg)
            block = cfg.get(_CONFIG_KEY)
            return max_iters_of(block), total_timeout_of(block)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ── 🆕 批 9：输入 token 上限（工作台「预算」分组） ──────────────
    def context_input_max(self, tenant_id: str) -> int | None:
        """本空间配置的**输入 token 上限**；**没配过 / 值畸形 ⇒ `None`**（= 回落平台默认）。

        ⚠️ **读面 fail-open**：任何异常（缺列 / 库抖动）都当"没配过"⇒ 回落平台默认。
        与 `budgets` 同一条理由：这个闸门是**保护**、不是**准入** ——
        上限读不到**不该**让整轮问答起不来。
        ⛔ `None` 别在调用方用 `or` 合并成平台默认：本值没有合法域内的 0，
        但同样的写法在本文件别处吞过 0（见 `budgets` 那段注释）。
        """
        session = get_meta_session()
        try:
            cfg = self._get_config(session, tenant_id) or {}
        finally:
            session.close()
        return context_input_max_of(cfg.get(_CONFIG_KEY))

    @_config_locked
    def set_context_input_max(self, tenant_id: str, *, value: int) -> int | None:
        """写**输入 token 上限**（**子键级合并**，见 `_merge_block`）；租户不存在 ⇒ `None`。

        ⚠️ `None` 的语义在本端点全体是**这一次不动它**（同 `set_budgets`），
        ⛔ 不是"删掉它" —— 所以本方法**没有**"传 None 就清空"的分支：
        要表达"跟随平台默认"目前**没有入口**（与 `context_turns` / `budgets` 一致）。
        ⇒ 调用方必须先判空再进来。

        ⚠️ 范围校验**不在这里**（调用方 `PUT /agent/config` 必须在拿到真实
        `tenant_id` 的地方做）—— 与 `set_kb_ids` 同一条分工。
        🔴 但**类型**要在这里归一：`bool` 是 `int` 的子类，`True` 落库会变成 `true`，
        而读侧 `context_input_max_of` 只认 int ⇒ 表现为"设了但没生效"。
        """
        if isinstance(value, bool):
            raise TypeError("context_input_max 不接受 bool（True/False 是 int 的子类）")
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            _merge_block(cfg, {_CONTEXT_INPUT_MAX_SUBKEY: int(value)})
            self._save_config(session, row, cfg)
            return context_input_max_of(cfg.get(_CONFIG_KEY))
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ── 🆕 代码沙箱 opt-in 与日配额（`run_python`） ─────────────
    def run_python_on(self, tenant_id: str) -> bool:
        """本空间是否**显式开通**了 `run_python`。**缺键 / 畸形 / 读失败 ⇒ `False`**。

        🔴 这是全文件**唯一的 fail-closed 读面**，与 `context_turns` / `budgets`
        的 fail-open 刻意相反：那两个是保护性上限，读不到就回落平台默认；
        这个开的是**执行面**，读不到就必须当作没开。
        ⚠️ 消费点在 `agent/tools.py::build_tools`（同步、绝不抛）—— 任何异常都必须
        在这里吞掉并返回 `False`，⛔ 不能让一次库抖动把整轮问答打死。
        """
        try:
            session = get_meta_session()
            try:
                cfg = self._get_config(session, tenant_id) or {}
            finally:
                session.close()
            return run_python_on_of(cfg.get(_CONFIG_KEY))
        except Exception as e:  # noqa: BLE001 —— 见 docstring：fail-closed
            logger.warning(f"[agent] 读取 run_python 开关失败（按关闭处理）: {e}")
            return False

    @_config_locked
    def set_run_python_on(self, tenant_id: str, on: bool) -> bool | None:
        """写 `run_python` 开关（**子键级合并**，见 `_merge_block`）；租户不存在 ⇒ `None`。

        ⚠️ 只接受真正的 `bool`：`1` / `"true"` 落进 JSON 后读侧（`run_python_on_of`
        只认 `is True`）读不出来 ⇒ 表现为"设了但没生效"，而写侧已经返回成功。
        """
        if not isinstance(on, bool):
            raise TypeError("run_python_on 只接受 bool")
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            _merge_block(cfg, {_RUN_PYTHON_SUBKEY: on})
            self._save_config(session, row, cfg)
            return on
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ── 🆕 批 6a：并行派发的空间 opt-in（`run_subagents`）────────────
    def subagents_parallel_on(self, tenant_id: str) -> bool:
        """本空间是否**显式开通**了并行派发（`run_subagents`）。

        **缺键 / 畸形 / 读失败 ⇒ `False`**（与 `run_python_on` 同一条 fail-closed）。
        ⚠️ 消费点同样是 `agent/tools.py::build_tools`（同步、绝不抛）⇒ 这里吞异常。
        """
        try:
            session = get_meta_session()
            try:
                cfg = self._get_config(session, tenant_id) or {}
            finally:
                session.close()
            return subagents_parallel_on_of(cfg.get(_CONFIG_KEY))
        except Exception as e:  # noqa: BLE001 —— 见 docstring：fail-closed
            logger.warning(f"[agent] 读取 run_subagents 开关失败（按关闭处理）: {e}")
            return False

    @_config_locked
    def set_subagents_parallel_on(self, tenant_id: str, on: bool) -> bool | None:
        """写并行派发开关（子键级合并）；租户不存在 ⇒ `None`。同 `set_run_python_on`。"""
        if not isinstance(on, bool):
            raise TypeError("subagents_parallel_on 只接受 bool")
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            _merge_block(cfg, {_SUBAGENTS_PARALLEL_SUBKEY: on})
            self._save_config(session, row, cfg)
            return on
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def take_run_python_quota(self, tenant_id: str, limit: int, *,
                              day: str = "") -> tuple[bool, int, int]:
        """尝试占用一次**当日** `run_python` 配额，返回 `(是否放行, 次数, 上限)`。

        🔴 判上限与自增在同一把锁里（见 `_take_daily_quota`，那是唯一实现）：
        分开写会让并发静默超发。

        ⚠️ `day` 参数只为**测试**留缝（不传 = 本地今天）。生产调用方⛔ 不要传。

        ⚠️ 库异常**不吞**（与读面相反）：调用方 `_run_python` 会把它翻成
        「配额读不到，本次不执行」—— 配额是**准入闸**，读不到时放行等于没有配额。
        """
        return self._take_daily_quota(tenant_id, _RUN_PYTHON_DAY_SUBKEY, limit, day)

    @_config_locked
    def take_subagent_quota(self, tenant_id: str, limit: int, *,
                            day: str = "") -> tuple[bool, int, int]:
        """尝试占用一次**当日**子智能体配额，返回 `(是否放行, 次数, 上限)`。

        口径与 `take_run_python_quota` **逐字相同**（同一份 `_take_daily_quota`），
        差别只有**记账用的子键**与**默认上限**：两种成本分开计数，⛔ 不共用计数器。
        """
        return self._take_daily_quota(tenant_id, _SUBAGENT_DAY_SUBKEY, limit, day)

    @_config_locked
    def take_notify_quota(self, tenant_id: str, limit: int, n: int = 1, *,
                          day: str = "") -> tuple[bool, int, int]:
        """尝试占用**当日 N 个**推送名额，返回 `(是否放行, 已用, 上限)`。

        🔴 **全有或全无**：`n` 个名额要么一起占上，要么一个都不占（`used` 原样返回）。
        这正是推送要的语义 —— 一次调用打给 3 个人，第 3 个才发现超额时
        前两个人已经收到信了，那种"发一半"比整次拒绝更糟（用户无法解释给收件人）。

        ⚠️ `n <= 0` 当作 1（调用方已归一化，这里只是防呆）。
        口径与 `take_run_python_quota` 逐字相同，差别只有记账子键与"一次可占多个"。
        """
        return self._take_daily_quota(tenant_id, _NOTIFY_DAY_SUBKEY, limit, day,
                                      n=max(1, int(n)))

    def _take_daily_quota(self, tenant_id: str, subkey: str, limit: int,
                          day: str, n: int = 1) -> tuple[bool, int, int]:
        """**日配额的唯一实现**：读-判-自增-写，全在调用方的租户锁里。

        🔴 判上限与自增**必须在同一把锁里完成**（`_config_locked` + `FOR UPDATE`）：
        分成"先读 used、再写 used+1"两次调用，两个并发 run 会读到同一个 `used`
        ⇒ 上限被**静默突破**（每个并发都以为自己还有名额）。
        🔴 读-改-写走 `_merge_block`：本子键与开关、预算等住在同一个块里，
        整块重建会把别的键抹掉（见那边的坑）。

        ⚠️ **跨日重置**：库里记的日期 ≠ 今天 ⇒ 从 1 重新计。⛔ 别只比 `used`
        —— 那会变成"用到上限就永久拒绝"，而下一天的拒绝文案还会说"今天已用完"。

        ⚠️ 本方法**不加锁**（私有）：调用方必须已经站在 `@_config_locked` 里。
        """
        # ⚠️ 本地日期（⛔ 不是 UTC）：配额按"用户今天用了几次"算，与既有那两个
        # 按本地日历切日的统计口径一致（`noqa: DTZ005` 是刻意的）。
        today = day or datetime.now().strftime("%Y-%m-%d")  # noqa: DTZ005
        cap = max(1, int(limit))
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return False, 0, cap
            cfg = self._get_config(session, tenant_id)
            block = cfg.get(_CONFIG_KEY)
            rec = block.get(subkey) if isinstance(block, dict) else None
            used = 0
            if isinstance(rec, dict) and rec.get("date") == today:
                raw = rec.get("used")
                if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
                    used = raw
            # ⚠️ `n` 在**判上限之前**就并进比较：`used + n > cap` 即整次拒绝，
            # 且**一个都不占**（调用方拿到的是真实的 `used`，可以如实告诉用户还剩几个）。
            want = max(1, int(n))
            if used + want > cap:
                return False, used, cap
            used += want
            _merge_block(cfg, {subkey: {"date": today, "used": used}})
            self._save_config(session, row, cfg)
            return True, used, cap
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


def run_python_on_of(raw) -> bool:
    """把库里读到的原始值归一成开关。**只有字面 `True` 算开**。

    ⚠️ 与 `context_turns_of` 同一条纪律（畸形不对着猜），但方向是 fail-closed：
    `1` / `"true"` / `{"on": true}` 一律当**关**。放宽成"真值即开"的后果是
    一个手改过的库把执行面打开，而唯一能发现它的地方只有"工具突然出现了"。
    """
    if not isinstance(raw, dict):
        return False
    return raw.get(_RUN_PYTHON_SUBKEY) is True


def subagents_parallel_on_of(raw) -> bool:
    """把库里读到的原始值归一成「并行派发开不开」。**只有字面 `True` 算开**。

    与 `run_python_on_of` 同一条 fail-closed 口径（`1` / `"true"` 一律当关）。
    """
    if not isinstance(raw, dict):
        return False
    return raw.get(_SUBAGENTS_PARALLEL_SUBKEY) is True


def context_turns_of(raw) -> int | None:
    """把库里读到的原始值归一成 `int | None`。**畸形 ⇒ `None`**（= 跟随平台默认）。

    🔴 与 `kb_ids_of` 逐字同一条纪律，但**方向相反**：那边畸形 ⇒ 空列表
    （fail-**safe**：少检索一个库），这里畸形 ⇒ `None`（fail-**open**：跟随平台默认）。
    两者的共同点是「一次误写不该静默变成另一件事」—— 这里的具体意思是：
    一个 `"abc"` / `True` / `3.7` 都不该被 `int()` 硬塞成一个看着合理的轮数。

    ⚠️ `bool` 必须显式排掉：`isinstance(True, int)` 为真 ⇒ 不排的话
    `True` 会被读成 **1 轮**（一个没表过态的库突然开始只带 1 轮历史）。
    ⚠️ 越界值（0~30 之外，手改过库）也当畸形 ⇒ `None`：**不在读侧夹取**。
    夹取会让"库里躺着 500"变成一个静默的 30，而对不上的是**用户以为设了什么**。
    """
    if not isinstance(raw, dict):
        return None
    value = raw.get(_CONTEXT_TURNS_SUBKEY)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < MIN_CONTEXT_TURNS or value > MAX_CONTEXT_TURNS:
        return None
    return value


def max_iters_of(raw) -> int | None:
    """把库里读到的原始值归一成轮次上限。**畸形 / 越界 ⇒ `None`**（= 跟随平台默认）。

    ⚠️ 与 `context_turns_of` 逐字同一条纪律（`bool` 显式排掉、越界不夹取）。
    🔴 越界**不在读侧夹取**这一条在这里更要紧：夹取会把库里躺着的 `500`
    变成一个看着正常的 `30`，而**成本已经按 30 轮花掉了** —— 用户以为设了 500、
    实际跑 30，两边的数字都对不上，还没有任何痕迹。
    ⚠️ 上限是 `MAX_AGENT_ITERS`（**曾经**= 前端色档数，10-02 起两者脱钩），
    **不是** `settings.agent_max_iters`：
    平台那个值是"没配过的空间用多少"的**默认值**，与"最多能设多少"是两件事
    （与 `context_turns` 同款：平台默认 3，租户可设到 30）。
    """
    if not isinstance(raw, dict):
        return None
    value = raw.get(_MAX_ITERS_SUBKEY)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < MIN_AGENT_ITERS or value > MAX_AGENT_ITERS:
        return None
    return value


def total_timeout_of(raw) -> float | None:
    """把库里读到的原始值归一成整轮预算（秒）。**畸形 / 越界 ⇒ `None`**。

    ⚠️ `int` 与 `float` **都收**（JSON 往返会把 `300.0` 变成 `300`，那是同一个值）；
    `bool` 与字符串拒掉（同 `context_turns_of`：一个 `"abc"` 不该被 `float()` 硬塞）。
    """
    if not isinstance(raw, dict):
        return None
    value = raw.get(_TOTAL_TIMEOUT_SUBKEY)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    if value < MIN_TOTAL_TIMEOUT_S or value > MAX_TOTAL_TIMEOUT_S:
        return None
    return value


def context_input_max_of(raw) -> int | None:
    """把库里读到的原始值归一成**输入 token 上限**。**畸形 / 越界 ⇒ `None`**。

    ⚠️ 与 `max_iters_of` 逐字同一条纪律：`bool` 显式排掉、**越界不在读侧夹取**。
    这里"不夹取"尤其要紧，理由与那边同源 —— 把库里躺着的 `100` 夹成一个看着
    正常的 `16000`，会让"我明明设了 100"与"它按 16000 在跑"之间**没有任何红灯**。

    🔴 **`None` ≠ `0`**：`None` = 这个空间**没表态** ⇒ 消费点回落
    `settings.agent_context_input_max`；而 `0` 是**畸形值**（在下界以下）⇒ 同样归一成
    `None`。⛔ 别把 `0` 当成"关闭这个闸门" —— 它与 `mcp_ext_description_max` 同形
    （放开就静默花钱），理由写在 `config.py` 那个常量上面那段。
    """
    if not isinstance(raw, dict):
        return None
    value = raw.get(_CONTEXT_INPUT_MAX_SUBKEY)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < MIN_CONTEXT_INPUT_MAX or value > MAX_CONTEXT_INPUT_MAX:
        return None
    return value


def budget_mismatch(max_iters: int, total_timeout_s: float) -> str | None:
    """两个预算**是否自洽**：不自洽 ⇒ 一句人话；自洽 ⇒ `None`。

    ## 为什么必须有一个函数（而不是一句注释）

    `config.py:143-176` 一直写着"加轮次 = 加最坏耗时"和一句逐字算例
    （"5 轮 × 那次实测的 ~25s/轮 ≈ 125s，仍在 240s 内"）—— 但**它只是一段注释**，
    没有任何东西执行它。把两个预算交给界面可配，就等于把这个不等式交给用户去心算，
    而它的失效形态**很隐蔽**：轮次设到 20、预算留在 300s，跑起来每一次都在
    `agent_total_timeout` 那一条上结束 ⇒ 所有任务的终局从「触顶」变成「处理超时」，
    两种终局的**后续处理与文案完全不同**（`agent/stats.py` 的分桶按落库的
    `max_iters`/`total_timeout_ms` 判），而用户在界面上看到的是两个都"设置成功"。

    ⚠️ 它校验的是**生效的那一对**（新值 ∪ 库里已有的 ∪ 平台默认），⛔ 不是请求体里
    出现的那半对 —— 只改预算时，轮次那一半在库里（或平台默认值上）。

    ⚠️ `MIN_SECONDS_PER_ITER` 是个**下界**（实测均值），所以这条判据是"明显撑不下
    才拦"，不是精确预算；比它更严会开始拦掉用户真实的用法（本来就有轮次很轻的任务）。
    """
    need = max_iters * MIN_SECONDS_PER_ITER
    if total_timeout_s >= need:
        return None
    return (f"整轮预算 {total_timeout_s:g}s 撑不下 {max_iters} 轮：每轮最坏至少约 "
            f"{MIN_SECONDS_PER_ITER:g}s ⇒ 至少要 {need:g}s。"
            f"要么把轮次降到 {int(total_timeout_s // MIN_SECONDS_PER_ITER)}，"
            f"要么把预算抬到 {need:g}s 以上。"
            f"（不自洽时跑起来的终局会从「轮次用尽」变成「整轮超时」，两者后续不同）")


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
