"""配置变更记录（批 14b）—— 写侧 + 读侧，一张表五条纪律。

📐 权威稿：`docs/archive/agent-closed-loop-design.md` §4.5。表形状在
`models/agent_eval.py::AgentConfigChange`（它的 docstring 讲"为什么记这些列"），
**本文讲"怎么写、怎么读、什么时候不该写"**。

## 🔴 三条写侧纪律（逐条照 `agent/prompt_history.py::record` 的先例）

1. **变了才记**（`before == after` ⇒ 不落行、回 `True`）。
   ⛔ 别"反正记一条也没坏处"：这张表的读者是"**这两次回放之间发生了什么**"，
   一次没改动保存 = 时间线上多出一个假事件，而它长得和一个真事件**一模一样**。
   记录条数就是信噪比，这里没有"多记一点更保险"。
2. **记录失败绝不阻断保存**（`record` 回 `bool`、⛔ 不抛）。
   调用点在**保存配置 / 上传技能**这两条主路径上；那里抛异常 =
   "变更日志写不进去"变成"**技能存不上**"。最坏后果应当停在"少一条记录"。
   调用方拿这个 `bool` **如实回吐**进响应（先例：`snapshot_saved`），
   ⛔ **不要静默吞掉** —— 吞掉之后"为什么时间线上少一段"就没有任何答案。
3. **`after` 权威 / `before` 只是观测**（见表 docstring 那段）。

## 🔴 两条读侧纪律

4. **一律按 `tenant_id` 过滤**，并**升序**返回（老的在前）。
   时间线是人从左往右读的，与 `runs_timeline` **同一口顺序**；⛔ 别让界面
   `reverse()` 一遍 —— 那会造出第二份"谁负责顺序"的实现（本仓为这个付过代价）。
5. **升序里同秒的顺序不保证**（`created_at` 是秒级）⇒ 本文的回吐**不带任何
   "谁先谁后"的断言**，界面也不许做。

## ⚠️ 刻意没做的事：裁剪

`agent_prompt_history` 有 `MAX_VERSIONS = 50` 的裁剪，本表**没有**。
不是忘了：设计稿 §4.5 没有给本表定保留口径，而**猜一个**会静默删掉时间线
本该覆盖到的那一段（本表存在的全部意义就是"把缺口补上"）。
⇒ 如实记在这里，等一个**单独定**的口径（同 `models/agent_eval.py` 那五张表
"日后要清理必须单独定口径"那句）。⚠️ 单行很小（几个 id），先按不裁剪跑。
"""

from __future__ import annotations

import contextlib
import logging
import uuid
from datetime import datetime
from typing import Any

logger = logging.getLogger(__name__)

#: 技能正文变了（`target` = 技能 id，值 = **归因值**）。⛔ 正文本身绝不入表。
KIND_SKILL_BODY = "skill_body"

#: 一个空间的技能勾选变了（`target` = `''`，值 = 一份勾选列表）。
KIND_SKILLS_ENABLED = "skills_enabled"

#: 🔴 **平台级作用域的哨兵值**（空串，⛔ 不是 `NULL`）。理由见下面 `record` 的 docstring
#: —— 一条 `skill_body` 变更**不属于任何一个空间**（上传技能是平台面的东西），
#: 但它**影响每一个空间**的回放。⚠️ 空串这个哨兵在本仓有先例
#: （`notification_channels` 的 `owner_user_id`：**空串非 NULL**）。
PLATFORM = ""

#: 读面的默认条数。⚠️ 不是"上限"——`list_changes` 的 `limit` 是查询参数，
#: 与 `runs_timeline` 的 50 同款：时间线一次看那么多段已经够长。
DEFAULT_LIMIT = 200


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def selection_of(block: dict | None) -> list[str]:
    """从一个空间的 `agent_config` **内层块**里取出"技能勾选"这一份（`skills_enabled` 的值）。

    ## 🔴 为什么在这里自己拼一份，⛔ 不调 `skills/*` 那三个 `enabled_*`

    那三个函数都带**注册表白名单**（注册表里没有的 id 一律丢掉）。那是**装配口径**
    ——"这一轮真正会挂上什么"。本要的是**存储口径** ——"库里存着哪些"。两者在
    正常情况下相等，但**注册表一变就分叉**，而分叉的后果是：

    - 平台删掉一条方案后，旧行的 `after` 再读出来会**凭空少一项**
      ⇒ 与新行的 `before` 对不上 ⇒ 时间线上冒出一条**假的"又改了一次"**。
    - 而这条假记录**没有任何红灯**（金额一样的两个列表，只是少了一项）。

    ⇒ 两侧必须用**同一个词汇表**（都是"库里存了什么"），⛔ 不掺注册表。
    这与 `evaluation.runs_timeline` 读快照那三个键的口径**逐字一致**（那边也是
    直接读子键，⛔ 不过 `enabled_*`）。

    ## 顺序 = `PUT /agent/config` 回吐 `skill_ids` 的顺序

    方案 → 流程 → 上传（见 `api/routes_agent.py` 拼 `out["skill_ids"]` 那段）。
    🔴 **必须同序**：`before` 与 `after` 比的是**逐字相等**（纪律 1），
    两处不同序 ⇒ 每次保存都记一条"变了"而其实只换了顺序。

    ⚠️ 缺键 / 形状不对 / 非字符串项 ⇒ 按没有处理（空白项丢掉）。
    历史里这些子键不存在是**常态**（它们分三批才加齐），不是异常。
    """
    cfg = block if isinstance(block, dict) else {}

    def _strs(key: str) -> list[str]:
        raw = cfg.get(key)
        if not isinstance(raw, (list, tuple)):
            return []
        out: list[str] = []
        for v in raw:
            # ⚠️ `bool` 要显式拒：`True` 是 `int` 的子类（同 `prompt.enabled_ids` 那句）。
            if isinstance(v, bool) or not isinstance(v, str) or not v:
                continue
            out.append(v)
        return out

    out = _strs("scenario_ids")
    flow = cfg.get("flow_id")
    # ⚠️ 流程是**单选**（存的是 `str`，⛔ 不是 `list`）—— 存成列表就是悄悄支持了多条，
    # 而那会让两条流程抢同一轮且没有任何红灯（`skills/staged.py` 的模块 docstring）。
    # 这里跟着按 str 判：形状不对 ⇒ 当作没启用，⛔ 不从列表里挑一条。
    if isinstance(flow, str) and flow:
        out.append(flow)
    out.extend(_strs("uploaded_skill_ids"))
    return out


def record(*, tenant_id: str, kind: str, target: str = "",
           before: Any, after: Any) -> bool:
    """记一条变更。**变了才记**；回"这次调用是否成功"（⛔ 不是"有没有新增"）。

    🔴 **绝不抛**（纪律 2）。回 `False` 表示**这条没记下来**，调用方要如实回吐。

    ⚠️ 回 `True` 的两种情形**刻意不区分**（没变 / 记下了）：
    调用方需要的是"日志侧有没有出问题"，而"这次什么都没变"是**正常结局**。
    区分它就得让调用方去读一个三态返回值，而多出来的那一态在界面上**没有消费点**。

    ## 🔴 `tenant_id` 有两种：某个空间 / **平台级**（`PLATFORM` = 空串）

    `skills_enabled` 属于**一个空间**（`PUT /agent/config` 是带租户的）。
    而 `skill_body`（上传 / 卸载技能）**不属于任何一个空间** —— 上传是超管的平台面操作，
    那条路由**根本没有租户上下文**，而它改掉的那份正文**影响每一个空间的回放**。

    ⇒ 两个选择里选了后一个：⛔ 不按"哪个租户上传的"记（那要凭空造一个归属，
    而且会变成"只有那个空间的时间线看得见" —— 与事实相反），
    而是记成 `PLATFORM`，由 `list_changes` **连同本空间的一起回**。
    ⚠️ 代价：平台级那几条会在**每个**空间的评估时间线上出现。那是**对的** ——
    它们确实改变了这个空间的回放条件。

    ⚠️ 时间戳用朴素 `datetime.now()`（⛔ 不带 tzinfo）—— 与 `agent_turns` /
    `agent_eval_*` / `agent_prompt_history` **同一口径**（全仓的秒级 naive DateTime）。
    混一个 aware 进去会让读侧的排序在两种类型间比较时直接抛。
    """
    if before == after:
        # ⚠️ `None == None` 也走这里：调用方两次都观测不到 ⇒ 无从判断变没变
        # ⇒ **不记**（记一条"不知道变成不知道"是纯噪声）。
        return True
    from ..models.agent_eval import AgentConfigChange
    from ..models.base import get_meta_session

    session = None
    try:
        session = get_meta_session()
        session.add(AgentConfigChange(
            id=_new_id(), tenant_id=tenant_id, kind=kind, target=target,
            before=before, after=after,
            # ⚠️ 朴素时间，见 docstring 末段（⛔ 不带 tzinfo）
            created_at=datetime.now(),  # noqa: DTZ005
        ))
        session.commit()
        return True
    except Exception:
        # 纪律 2：任何失败都只降级成"这条没记下"，⛔ 不让它冒到保存那条路径上。
        logger.warning("记录配置变更失败（tenant=%s kind=%s target=%s）—— 保存本身不受影响",
                       tenant_id, kind, target, exc_info=True)
        if session is not None:
            # 🔴 **回滚自己也失败了**不能再抛一次：那会把"没记下"升级成"保存失败"，
            # 正好是纪律 2 要挡的那件事。⇒ 吞掉，但**不静默**（上面那条 warning 已经
            # 带着原始异常打出去了）。
            with contextlib.suppress(Exception):
                session.rollback()
        return False
    finally:
        if session is not None:
            session.close()


def safe_record(**kw: Any) -> bool:
    """`record` 外面再包一层的**最后一道保险**。三个写点都用这一个。

    ## 🔴 `record` 已经"绝不抛"了，为什么还要它

    因为那道保证是 `record` **自己给的**，而本函数要钉的是**调用方**的保证：
    `record` 里**任何未预料的**异常（将来加的一行代码有个 `NameError`、
    `import` 失败、`logger.warning` 自己炸了……）都 ⛔ 不许把**保存**带下去。

    两道防线**不是重复**：
    - `record` 那道 —— 让**正常的失败**（库抖动、表还没建）有日志、有 `False`；
    - `safe_record` 这道 —— 让**意外的异常**不至于把"技能存不上 / 配置保存 500"
      这种后果送给用户。最坏停在"少一条记录"。

    ⚠️ 回 `False` 时调用方**必须如实回吐**进响应（先例 `snapshot_saved`），
    ⛔ 不静默吞：吞掉之后"时间线上为什么少一段"就没有任何答案了。
    """
    try:
        return record(**kw)
    except Exception:
        logger.warning("记录配置变更时抛出未预料的异常 —— 保存本身不受影响",
                       exc_info=True)
        return False


def list_changes(tenant_id: str, *, limit: int = DEFAULT_LIMIT) -> list[dict]:
    """本空间**相关**的变更，**升序**（老的在前）。

    ## 🔴 "相关" ≠ "属于"：平台级那几条**必须**一起回

    过滤条件是 `tenant_id == 本空间` **或** `tenant_id == PLATFORM`。
    ⛔ **别只筛本空间**：`skill_body` 那些行的 `tenant_id` 是空的哨兵，
    只筛本空间 ⇒ 每次换技能正文，**所有**空间的评估时间线上都**看不见** ——
    而那正是这张表存在的唯一理由（"改了正文、还没跑"那一格）。
    ⚠️ 这个 `or` 是本模块最容易漏的一行：漏了之后**没有任何红灯**，
    表现只是"时间线短了一截"，与"确实没改过"长得一模一样。

    🔴 **与 `runs_timeline` 同序**（都是升序、都给"一条从左往右读的时间线"用）。
    ⛔ 别改成降序来"和 `list_runs` 对齐"—— 那两个一个是"挑选用"、一个是"读用"。

    ⚠️ 读失败 ⇒ `[]`，⛔ 不抛：调用点在评估页的读接口上，那里抛异常 =
    "变更表读不出来"变成"评估页打不开"。少一段变更线与打不开整页，后果不对称。
    """
    from ..models.agent_eval import AgentConfigChange
    from ..models.base import get_meta_session

    session = None
    try:
        session = get_meta_session()
        rows = (session.query(AgentConfigChange)
                .filter(AgentConfigChange.tenant_id.in_([tenant_id, PLATFORM]))
                .order_by(AgentConfigChange.created_at.asc(),
                          AgentConfigChange.id.asc())
                .limit(limit).all())
        return [{"id": r.id, "kind": r.kind, "target": r.target,
                 "before": r.before, "after": r.after,
                 "created_at": r.created_at} for r in rows]
    except Exception:
        # 见 docstring 末段：少一段变更线，好过打不开整页。
        logger.warning("读取配置变更失败（tenant=%s），按空处理", tenant_id, exc_info=True)
        return []
    finally:
        if session is not None:
            session.close()
