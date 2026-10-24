"""效果评估（批 12）—— 回放执行器 + 四张表的读写。

📐 权威稿：`docs/archive/agent-effect-evaluation-design.md`（§3 评估集 / §4 回放执行 / §5 口径）。

## 🔴 回放**不是** `POST /agent/run`

执行链确实共用 `run_agent`，但**入口完全不同**：

| | 线上一次提问 | 一次回放 |
|---|---|---|
| 触发 | HTTP + SSE | 后台批跑（**没有前端在等**） |
| 鉴权时刻 | 组装 `Job` 之前（`runner.py:119-122`） | **发起回放的那一刻**（超管），身份**存进 `agent_eval_runs`** |
| 任务行 | `agent_tasks` 六态 + CAS + 租约 | ⛔ 一个都不建 |
| 结果落哪 | `agent_turns` + `cost_records` | **只有 `agent_eval_items`** |
| `needs_approval` | 停下来等人点头 | 🔴 **直接判拒绝**（见下） |

🔴 **绝不建 `agent_tasks` 行**：那是线上任务的面板/统计/对账的数据源，回放混进去
与"回放混进 `agent_turns`"是**同一个错**（设计稿 §4.2），只是换了一张表。

## 🔴 `deny_approval=True` 是**安全开关**，⛔ 不是"顺手加的严格模式"

人工确认闸门 K1′ 整段挂在 `if controllable:` 里面，而
`controllable = bool(task_id and store is not None)`。回放**不带 store**（没有 HTTP
请求 ⇒ 没有那个鉴权时刻）⇒ **不带它的时候 K1′ 根本不存在**，`needs_approval`
的工具会**真的执行**：一次回放就会真去跑 `crawl_run`（不可撤销、烧当日配额），
而且"其中一组真跑了采集"会把两组的对比彻底污染。

⇒ **回放调 `run_agent` 必须传 `deny_approval=True`**。被拒的工具走 `pre_check`
同一个出口（文本回喂给模型，模型看得见），并由 `parse_denied_tools` 落进
`agent_eval_items.denied_tools`。
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime

logger = logging.getLogger(__name__)

#: 一个评估集的用例上限。⚠️ 单条 case 一次 run 的实测均值 **16.4s**
#: （设计稿 §1 表）⇒ 20 条 × 2 组 × R 次；⛔ 不是拍脑袋，调大要重算这条账。
MAX_CASES = 20

#: 每条的重复次数。**v1 恒为 1**（§8 已拍板）。⚠️ 列 `repeat` 照留在表里 ——
#: 加列要三腿同构，⛔ 别等到真要做重复跑时再改 schema。
MAX_REPEAT = 1

#: 🔴 `_MSG_REPLAY_DENIED` 的**机器判据前缀**（⛔ 别改，改了 `denied_tools` 静默变空）。
DENY_MARK = "[回放-拒绝]"

#: 回放的终局状态。⛔ 与 `agent_tasks` 六态**无关**：回放没有暂停/恢复/挂起。
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_CANCELLED = "cancelled"
STATUS_FAILED = "failed"

#: 中止请求的取值（写在 `agent_eval_runs.control_req`）。
CONTROL_STOP = "stop"


def _assert_deny_mark_in_sync() -> None:
    """🔴 在**导入期**钉住「文案前缀」与「判据前缀」是同一件事。

    `denied_tools` 是从 `agent_trace[].summary` **按前缀认**出来的（见
    `parse_denied_tools`）。前缀对不上时**不会报错**：它只会让每一行回放的
    `denied_tools` 变成 `[]` —— 而 `[]` 的正常含义是"知道且一次都没被拒"
    ⇒ 于是"回放绕过了人工确认闸门"这件事会被**读成"没有工具需要确认"**。
    那正是本模块存在的理由所依赖的那个事实。

    ⇒ 与其等人在报告里对着一个空列表发愣，不如在这里直接炸（导入期，最响）。
    """
    from .loop import _MSG_REPLAY_DENIED

    if not _MSG_REPLAY_DENIED.startswith(DENY_MARK):
        raise RuntimeError(
            f"回放拒绝文案的前缀漂了：找的是 {DENY_MARK!r}，而 "
            f"`loop._MSG_REPLAY_DENIED` 开头是 {_MSG_REPLAY_DENIED[:20]!r} —— "
            "两者一旦不一致，`agent_eval_items.denied_tools` 会**静默全空**，"
            "而空列表的语义是「没有工具需要人工确认」。⛔ 别只改一边。")


_assert_deny_mark_in_sync()


def parse_denied_tools(trace: list | None) -> list[str]:
    """从 `agent_trace` 里挑出**被回放判拒**的工具名（去重，保持首次出现顺序）。

    🔴 **认的是 `summary` 的前缀**，不是 `ok is False`：`ok=False` 还有一大堆正常
    形态（工具报错、超时、入参被闸门拦下），把那些一起算进来会让
    `denied_tools` 变成"失败工具列表"，而它的语义是**唯一**的：
    「因为回放没有人在旁边点头而被拦下」。

    ⚠️ `summary` 在落 trace 时**截断**（`loop._append_trace`）⇒ 前缀必须在最前面 ——
    `_MSG_REPLAY_DENIED` 的第一个字符就是它，这是刻意的。
    """
    out: list[str] = []
    for row in trace or []:
        if not isinstance(row, dict):
            continue
        if not str(row.get("summary") or "").startswith(DENY_MARK):
            continue
        name = str(row.get("tool") or "")
        if name and name not in out:
            out.append(name)
    return out


def _now() -> datetime:
    """本地 naive 时间。口径与 `task_store._now()` / `retention._now()` **逐字一致**。

    ⚠️ ruff 的 `DTZ005` 在这一处豁免（本仓既有姿势，见那两个同名函数）：
    `agent_eval_*` 的列都是 **naive `DateTime`**，写一个 tz-aware 的值会让 MySQL
    按会话时区解释同一个列 ⇒ **新旧行不可比**，而那正是"某个时间点之前/之后"这类
    查询会静默出错的地方。⛔ 别在调用方自己写 `datetime.now()`。
    """
    return datetime.now()  # noqa: DTZ005 本地自然日口径，与 agent 其余表逐字一致


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


class EvalStore:
    """`agent_eval_*` 四张表的读写。

    ⚠️ 每个方法自己开关 session（照 `AgentConversationStore` 的既有姿势）——
    ⛔ 不持有一个长活 session：回放是**长跑**（20 条 × 十几秒），持着会把连接占满。
    """

    # ── 评估集 ────────────────────────────────────────────────
    def create_set(self, tenant_id: str, name: str, *, note: str = "",
                   created_by: str = "") -> str:
        from ..models.agent_eval import AgentEvalSet
        from ..models.base import get_meta_session

        sid = _new_id()
        session = get_meta_session()
        try:
            session.add(AgentEvalSet(id=sid, tenant_id=tenant_id, name=name or "",
                                     note=note or "", created_by=created_by or "",
                                     created_at=_now()))
            session.commit()
        finally:
            session.close()
        return sid

    def add_cases(self, tenant_id: str, set_id: str,
                  questions: list[str]) -> list[str]:
        """给评估集追加用例，**接着现有 `seq` 往下排**。

        🔴 `seq` 是**排序的唯一依据**（`created_at` 是秒级，同秒并列顺序不确定），
        而用例顺序决定配对样本的对应关系（设计稿 §5.3）⇒ 必须显式续号，
        ⛔ 别用"当前条数"当起点（删过一条之后就会撞号）。
        """
        from ..models.agent_eval import AgentEvalCase
        from ..models.base import get_meta_session

        rows = [q for q in (questions or []) if (q or "").strip()]
        if not rows:
            return []
        session = get_meta_session()
        try:
            cur = session.query(AgentEvalCase).filter(
                AgentEvalCase.set_id == set_id).all()
            nxt = max([int(c.seq or 0) for c in cur], default=0)
            ids: list[str] = []
            now = _now()
            for q in rows:
                nxt += 1
                cid = _new_id()
                ids.append(cid)
                # ⚠️ `tenant_id` 从**入参**来、不从这里再推一次 —— 但调用方
                # 必须与父集用同一个值（列上那条注释说了：写入由同一处赋值）。
                session.add(AgentEvalCase(id=cid, tenant_id=tenant_id, set_id=set_id,
                                          seq=nxt, question=q.strip(), created_at=now))
            session.commit()
        finally:
            session.close()
        return ids

    def get_set(self, set_id: str) -> dict | None:
        from ..models.agent_eval import AgentEvalSet
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            r = session.get(AgentEvalSet, set_id)
            return None if r is None else {
                "id": r.id, "tenant_id": r.tenant_id, "name": r.name,
                "note": r.note, "created_by": r.created_by, "created_at": r.created_at}
        finally:
            session.close()

    def cases_of(self, set_id: str) -> list[dict]:
        """按 `seq` 升序（🔴 排序依据是 `seq`，⛔ 不是 `created_at`）。"""
        from ..models.agent_eval import AgentEvalCase
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            rows = (session.query(AgentEvalCase)
                    .filter(AgentEvalCase.set_id == set_id)
                    .order_by(AgentEvalCase.seq, AgentEvalCase.id).all())
            return [{"id": r.id, "seq": int(r.seq or 0), "question": r.question}
                    for r in rows]
        finally:
            session.close()

    def list_sets(self, tenant_id: str, *, limit: int = 50) -> list[dict]:
        from ..models.agent_eval import AgentEvalSet
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            rows = (session.query(AgentEvalSet)
                    .filter(AgentEvalSet.tenant_id == tenant_id)
                    .order_by(AgentEvalSet.created_at.desc(), AgentEvalSet.id.desc())
                    .limit(limit).all())
            return [{"id": r.id, "name": r.name, "note": r.note,
                     "created_by": r.created_by, "created_at": r.created_at}
                    for r in rows]
        finally:
            session.close()

    # ── 回放运行 ──────────────────────────────────────────────
    def create_run(self, *, set_id: str, tenant_id: str, username: str, label: str,
                   config_snapshot: dict, total_items: int,
                   repeat: int = MAX_REPEAT) -> str:
        from ..models.agent_eval import AgentEvalRun
        from ..models.base import get_meta_session

        rid = _new_id()
        session = get_meta_session()
        try:
            session.add(AgentEvalRun(
                id=rid, set_id=set_id, tenant_id=tenant_id, username=username or "",
                label=label or "", config_snapshot=dict(config_snapshot or {}),
                repeat=int(repeat), status=STATUS_RUNNING, done_items=0,
                total_items=int(total_items), control_req="",
                created_at=_now(), finished_at=None))
            session.commit()
        finally:
            session.close()
        return rid

    def get_run(self, run_id: str) -> dict | None:
        from ..models.agent_eval import AgentEvalRun
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            r = session.get(AgentEvalRun, run_id)
            return None if r is None else {
                "id": r.id, "set_id": r.set_id, "tenant_id": r.tenant_id,
                "username": r.username, "label": r.label,
                "config_snapshot": r.config_snapshot or {}, "repeat": int(r.repeat or 1),
                "status": r.status, "done_items": int(r.done_items or 0),
                "total_items": int(r.total_items or 0),
                "control_req": r.control_req or "",
                "created_at": r.created_at, "finished_at": r.finished_at}
        finally:
            session.close()

    def list_runs(self, set_id: str, *, limit: int = 50) -> list[dict]:
        from ..models.agent_eval import AgentEvalRun
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            rows = (session.query(AgentEvalRun)
                    .filter(AgentEvalRun.set_id == set_id)
                    .order_by(AgentEvalRun.created_at.desc(), AgentEvalRun.id.desc())
                    .limit(limit).all())
            return [{"id": r.id, "label": r.label, "status": r.status,
                     "done_items": int(r.done_items or 0),
                     "total_items": int(r.total_items or 0),
                     "created_at": r.created_at, "finished_at": r.finished_at}
                    for r in rows]
        finally:
            session.close()

    def runs_timeline(self, set_id: str, *, limit: int = 50) -> list[dict]:
        """`list_runs` ＋ **那一次跑的时候用的是哪份正文、勾了什么**（批 14 §4.2）。

        ## 为什么要有它

        "改完之后到底变好没有"要答得出来，光把两次 run 并排（`compare`）**不够**：
        还得知道**这两次之间发生了什么**。而两次回放之间能变的东西只有两样 ——
        技能正文（内容摘要）与勾选 —— 它们分别落在下面两个位置：
        - **正文**：`agent_eval_items.skill_versions` 的**值**（批 14 起带内容摘要，
          见 `skills/uploaded.py::attributed_version`）⇒ 逐条去重就是"这一跑用的那几份"；
        - **勾选**：run 行上的 `config_snapshot.agent_config`（**发起时**落的那一份），
          ⛔ 不是"此刻"的配置 —— 读时解析会让历史回放被按新配置解释（那正是
          快照存在的理由，见 `admin/agent_routes.py::_snapshot_for`）。

        ## 两个形状上的决定

        - 🔴 **顺序是 `created_at` 升序**（老的在前），与 `list_runs` 的**降序相反**：
          那一条是给"选两次来对比"的挑选用（最近的在最前），这一条是给**一条时间线**
          读的（人从左往右读）。⛔ 别让界面自己去 `reverse()` —— 两次实现必然漂。
        - 🔴 **`enabled_*` 三态**：快照里**没有**这个键 ⇒ `None`（未知，
          本批之前的旧 run 就是这种），键在且是空表 ⇒ `[]`（知道、一条都没勾）。
          ⛔ 不许用 `or []` 兜底 —— 那会把"当时不知道"读成"当时没勾"。

        🔴 **三个键的**出参名**都走读侧词表**（`enabled_scenarios` / `enabled_uploaded` /
        `enabled_flow`），⛔ 与存储子键同名（`scenario_ids` / `uploaded_skill_ids` /
        `flow_id`）—— 这一条是**被闸门逼出来的，但方向是对的**：
        `step2b_struct_check.js` 有一条**整套产物级**的负断言，禁止 `scenario_ids` /
        `flow_id` 这两个串出现在前端 bundle 里（它们是 S3′ 撤掉的**实发键**，
        留着 = "改了一半、服务端静默忽略"）。出参若叫 `flow_id`，EvalView 一读它
        就会把那个串重新带进 bundle ⇒ 那条闸门红，而它**挡的是一个真问题**
        （⛔ 别为了这里去放宽它）。读侧本来也不该复用存储键名：快照里存的是**内层块**，
        形状归存储，名字归读面。
        """
        from ..models.agent_eval import AgentEvalItem, AgentEvalRun
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            rows = (session.query(AgentEvalRun)
                    .filter(AgentEvalRun.set_id == set_id)
                    .order_by(AgentEvalRun.created_at.asc(), AgentEvalRun.id.asc())
                    .limit(limit).all())
            ids = [r.id for r in rows]
            # 🔴 **一次查询取全部条目**，⛔ 不是每个 run 各查一次：时间线一次要 50 条 run，
            # 逐条查就是 50 次往返（而这里只要它们的 `skill_versions` 那一个键）。
            seen: dict[str, set[str]] = {i: set() for i in ids}
            if ids:
                for it in (session.query(AgentEvalItem)
                           .filter(AgentEvalItem.run_id.in_(ids))
                           .with_entities(AgentEvalItem.run_id,
                                          AgentEvalItem.skill_versions)
                           .all()):
                    seen.setdefault(it.run_id, set()).update(
                        str(v) for v in (it.skill_versions or {}).values())

            out: list[dict] = []
            for r in rows:
                snap = r.config_snapshot if isinstance(r.config_snapshot, dict) else None
                cfg = (snap or {}).get("agent_config") if snap is not None else None
                cfg = cfg if isinstance(cfg, dict) else None

                # `_cfg=cfg` 那个默认参数**不是**装饰：它在**定义**时就把这一圈的 `cfg`
                # 绑死，⛔ 不让函数体去读循环变量（ruff 的 B023；本仓 lint 闸只拦**新增**错误）。
                def _ids(key: str, _cfg=cfg):
                    """快照里没有这个键 ⇒ `None`（未知）；有 ⇒ 那个列表（可能是空表）。"""
                    if _cfg is None or key not in _cfg:
                        return None
                    v = _cfg.get(key)
                    return [str(x) for x in v] if isinstance(v, (list, tuple)) else None

                out.append({
                    "id": r.id, "label": r.label, "status": r.status,
                    "done_items": int(r.done_items or 0),
                    "total_items": int(r.total_items or 0),
                    "created_at": r.created_at, "finished_at": r.finished_at,
                    # 这一跑**实际用过**的技能正文指纹（去重后排序，⇒ 可比、可展示）
                    "versions": sorted(seen.get(r.id, set())),
                    "enabled_scenarios": _ids("scenario_ids"),
                    "enabled_uploaded": _ids("uploaded_skill_ids"),
                    # ⚠️ 右边那个 `"flow_id"` 是**存储子键**（快照里就是这么存的），
                    # ⛔ 别因为出参改了名就把这里也改掉 —— 见 docstring 末段。
                    "enabled_flow": (cfg.get("flow_id") if (cfg is not None
                                                            and "flow_id" in cfg) else None),
                })
            return out
        finally:
            session.close()

    def request_stop(self, run_id: str) -> bool:
        """写中止请求。**返回 False = 这条回放已经不在跑了**（终局或不存在）。

        🔴 中止走 **DB 列 + 执行体边界轮询**（同 `agent_tasks.control_req`），
        ⛔ 不用进程内 `asyncio.Event`：多副本下写请求的那个进程与跑回放的
        那个进程**可能不是同一个**，进程内信号会让「点停止没反应」，
        而 `crawl/runner.py` 那个 409 就是这条路上的前车之鉴。
        """
        from ..models.agent_eval import AgentEvalRun
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            r = session.get(AgentEvalRun, run_id)
            if r is None or r.status != STATUS_RUNNING:
                return False
            r.control_req = CONTROL_STOP
            session.commit()
            return True
        finally:
            session.close()

    def _bump_done(self, run_id: str, done: int) -> None:
        from ..models.agent_eval import AgentEvalRun
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            r = session.get(AgentEvalRun, run_id)
            if r is not None:
                r.done_items = int(done)
                session.commit()
        finally:
            session.close()

    def delete_run(self, run_id: str, *, tenant_id: str) -> int | None:
        """删掉一次回放**连同它的全部条目**。返回删掉的条目数；`None` = 不存在 / 不属本空间。

        🔴 **进行中的回放不许删**（抛 `ValueError`，路由层回 409）：执行体还在往
        `agent_eval_items` 里写，删完那几行会变成**挂在一个不存在的 run 上**的孤儿 ——
        界面上它们永远不会出现，却一直占着库，而且没有任何读路径会因此报错。
        ⇒ 先「停止」，等它转成终局再删。

        🔴 **没有外键、没有 CASCADE**（`models/agent_eval.py` 抬头第 1 条）⇒ 子表必须
        **显式删**，且与父行**同一个事务**：分两次提交的话，中间失败会留下一批没有 run
        的条目（孤儿），而"删除失败了"这件事根本看不出来。

        ⛔ **不删 `agent_config_changes`**：它记的是平台状态迁移，不是这次回放的私有物
        （回放只是它的读者）。

        ⚠️ 条目上的人评分跟着条目一起走（三列就在 `agent_eval_items` 里）—— 这正是
        "评一条答案"的语义：答案没了，对它的人工判断也没有承载物。
        """
        from ..models.agent_eval import AgentEvalItem, AgentEvalRun
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            r = session.get(AgentEvalRun, run_id)
            if r is None or r.tenant_id != tenant_id:
                return None
            if r.status == STATUS_RUNNING:
                raise ValueError("这次回放还在跑，先「停止」它、等它结束后再删除")
            n = (session.query(AgentEvalItem)
                 .filter(AgentEvalItem.run_id == run_id)
                 .delete(synchronize_session=False))
            session.delete(r)
            session.commit()
            return int(n or 0)
        finally:
            session.close()

    def finish_run(self, run_id: str, status: str) -> None:
        from ..models.agent_eval import AgentEvalRun
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            r = session.get(AgentEvalRun, run_id)
            if r is not None:
                r.status = status
                r.control_req = ""
                r.finished_at = _now()
                session.commit()
        finally:
            session.close()

    # ── 回放条目 ──────────────────────────────────────────────
    def add_item(self, *, run_id: str, tenant_id: str, case_id: str,
                 repeat_idx: int, out: dict | None, error: str = "",
                 elapsed_ms: int | None = None) -> str:
        """落一条回放**条目**。

        🔴 **无论成败都要落一行**（`out=None` + `error` 也要落）—— 这是回放侧
        「分母 = 跑过的 case」的全部依据（设计稿 §4.4 洞①）。⛔ 别在异常路径上
        `continue` 掉：那会**静默**把失败样本从分母里剔除，得到一份只统计成功样本的
        好看报告 —— 而它恰恰是最需要看见失败的场合。
        """
        from ..models.agent_eval import AgentEvalItem
        from ..models.base import get_meta_session

        o = out or {}
        trace = o.get("agent_trace") or []
        iid = _new_id()
        session = get_meta_session()
        try:
            session.add(AgentEvalItem(
                id=iid, run_id=run_id, tenant_id=tenant_id, case_id=case_id,
                repeat_idx=int(repeat_idx),
                unfinished=str(o.get("unfinished") or "")[:512],
                iters=int(o.get("iters") or 0),
                elapsed_ms=int(elapsed_ms if elapsed_ms is not None
                               else (o.get("elapsed_ms") or 0)),
                rounds=o.get("rounds") or [],
                trace=trace,
                answer=str(o.get("answer") or ""),
                # ⚠️ 逐条记 `skill_versions`（来自本次运行），⛔ 不用 run 级的快照顶上：
                # 那条快照是**发起时**的配置，而这里要的是**这次真的用了什么**。
                skill_versions=o.get("skill_versions") or {},
                usage=o.get("usage") or {},
                denied_tools=parse_denied_tools(trace),
                error=str(error or "")[:512],
                created_at=_now()))
            session.commit()
        finally:
            session.close()
        return iid

    def items_of(self, run_id: str) -> list[dict]:
        """按 `(case_id, repeat_idx)` 取（**配对 JOIN 的落点**，见设计稿 §5.3）。

        ⚠️ **不按 `created_at` 排**：它是秒级，而同一次回放的 20 条几乎必然落在
        同一秒里（串行 + 每条十几秒，但落库那一下是紧挨着的）⇒ 排序不确定。
        用 `case_id` + `repeat_idx` 让两侧（两组配置）的读序**逐条对齐**。
        """
        from ..models.agent_eval import AgentEvalItem
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            rows = (session.query(AgentEvalItem)
                    .filter(AgentEvalItem.run_id == run_id)
                    .order_by(AgentEvalItem.case_id, AgentEvalItem.repeat_idx,
                              AgentEvalItem.id).all())
            return [{"id": r.id, "case_id": r.case_id,
                     "repeat_idx": int(r.repeat_idx or 0),
                     "unfinished": r.unfinished, "iters": int(r.iters or 0),
                     "elapsed_ms": int(r.elapsed_ms or 0),
                     "rounds": r.rounds or [], "trace": r.trace or [],
                     "answer": r.answer, "skill_versions": r.skill_versions or {},
                     "usage": r.usage or {},
                     # 🔴 **三态，⛔ 不许 `or []`**：`NULL` = 「不知道有没有被拒」
                     # （旧写入方 / 本列之前落的行），`[]` = 「知道、一次都没被拒」。
                     # 塌成 `[]` 会把"没采集到"读成"没有工具需要人工确认" ——
                     # 而后者正是本模块存在的理由所依赖的那个事实（见模块 docstring）。
                     "denied_tools": r.denied_tools,
                     "error": r.error,
                     # 人工评分（`""` = 还没评）。⚠️ 三档由 `eval_report.RATINGS` 定，
                     # ⛔ 别在这里写死第二份。
                     "rating": r.rating or "",
                     "rated_by": r.rated_by or "",
                     "rated_at": (r.rated_at.isoformat() if r.rated_at else None)}
                    for r in rows]
        finally:
            session.close()

    def rate_item(self, *, item_id: str, tenant_id: str, rating: str,
                  username: str) -> dict | None:
        """给**一条回放答案**打人评分（三档），或清除。

        🔴 评分落在 **item** 上，⛔ **不落配对**：同一条答案换一个比对对象时，
        人给的判断不该变；配对级评分会让"哪边好"随"跟谁比"漂 —— 而那一栏正是
        本模块刻意不产出的东西（`eval_report.py` 抬头 §5.4）。

        `rating=""` = **清除**（回到"还没评"）。返回 `None` = 条目不存在**或不属于
        这个空间**（调用方统一回 404：403 等于承认这个 id 存在，同 `_set_or_404`）。

        ⚠️ 本方法**只存人的判断**，⛔ 不据此算胜出方 / 综合分 / 改善幅度。
        """
        from ..models.agent_eval import AgentEvalItem
        from ..models.base import get_meta_session

        rating = (rating or "").strip()
        from .eval_report import RATINGS
        if rating and rating not in RATINGS:
            raise ValueError(f"评分只能是 {'/'.join(RATINGS)} 或空串（清除）")
        session = get_meta_session()
        try:
            row = (session.query(AgentEvalItem)
                   .filter(AgentEvalItem.id == item_id,
                           AgentEvalItem.tenant_id == tenant_id).first())
            if row is None:
                return None
            # 三列**同进同退**：清除时把"谁、什么时候"也一并清掉，
            # 否则会留下一条"有评分人但没有评分"的幽灵记录。
            row.rating = rating
            row.rated_by = (username or "") if rating else ""
            row.rated_at = _now() if rating else None
            session.commit()
            return {"item_id": row.id, "rating": row.rating,
                    "rated_by": row.rated_by,
                    "rated_at": (row.rated_at.isoformat() if row.rated_at else None)}
        finally:
            session.close()


#: 🔴 进程内只留**引用**，⛔ 不是控制通道（控制走 `control_req` 那一列）。
#: 留着是为了让进程关闭时能收掉，以及让同进程内的重复发起被挡住。
_REPLAY_TASKS: dict[str, asyncio.Task] = {}


def build_ctx(snapshot: dict, *, tenant_id: str, username: str, role: str):
    """从**落库的配置快照**拼 `ToolCtx`（⛔ 不读"此刻"的设置）。

    与 `agent_turns.scenario_ids` 那条同源：配置是**读时解析**的 ⇒ 拿"此刻"的值
    去解释一次历史回放，等于给过去**编造**归因。

    ⚠️ `enable_masking` / `max_rows` / `as_of` 必须来自快照：两组对比**跑在不同的
    脱敏口径上**的话，"哪边好"里混进了一个与技能无关的变量，而报告上完全看不出来。
    """
    from .registry import ToolCtx

    ctxcfg = (snapshot or {}).get("ctx") or {}
    if not isinstance(ctxcfg, dict):
        ctxcfg = {}
    return ToolCtx(
        tenant_id=tenant_id, username=username, role=role or "viewer",
        enable_masking=bool(ctxcfg.get("enable_masking", False)),
        max_rows=ctxcfg.get("max_rows"),
        as_of=ctxcfg.get("as_of"),
    )


async def _drive(store: EvalStore, run_id: str, ctx, cases: list[dict],
                 repeat: int) -> None:
    """串行跑完一次回放。**永不抛**（终局必须落进那一行，否则界面永远转圈）。

    🔴 **串行，⛔ 不并发**：理由与批 13 的多选导出同源 —— 同源并发会互相顶掉
    （`agent-version-distribution-design.md` §8.3）。这里还多一条：回放的每条 case
    都会往同一个模型池发请求，并发会把两组的**排队延迟**混进耗时对比里。

    🔴 **中止的粒度 = 一条 case**：`run_agent` 在不带 store 时没有 K 点
    （K0~K3 全部挂在 `if controllable:` 上）⇒ **跑到一半的那条收不住**。
    这是刻意的、也是如实的：⛔ 别为了"停得更快"给回放塞一个假 store ——
    那会把任务行写进 `agent_tasks`，是设计稿 §4.2 明令禁止的污染。
    ⚠️ 因此 `done_items` 的推进点是**每条跑完之后**，读取方别指望它实时。
    """
    from .loop import run_agent

    done = 0
    status = STATUS_DONE
    try:
        for case in cases:
            for rep in range(max(1, int(repeat))):
                # 一次读，判两件事：行没了（被人删了）⇒ 停；有中止请求 ⇒ 停。
                row = store.get_run(run_id)
                if row is None:
                    status = STATUS_FAILED
                    return
                if str(row.get("control_req") or "") == CONTROL_STOP:
                    status = STATUS_CANCELLED
                    return

                out, err = None, ""
                try:
                    out = await run_agent(case["question"], ctx, on_event=None,
                                          deny_approval=True)
                except Exception as e:  # noqa: BLE001 —— 单条炸掉不该拖垮整批
                    err = f"{type(e).__name__}: {e}"
                    logger.warning(f"[agent-eval] 回放 {run_id} 的第 {case['id']} 条失败: {e}")
                try:
                    store.add_item(run_id=run_id, tenant_id=ctx.tenant_id,
                                   case_id=case["id"], repeat_idx=rep,
                                   out=out, error=err)
                except Exception as e:  # noqa: BLE001 —— 落库失败要如实记，但别中断
                    logger.error(f"[agent-eval] 回放 {run_id} 落条目失败: {e}")
                done += 1
                store._bump_done(run_id, done)
    except asyncio.CancelledError:
        # 真取消（关机排干）。**落 cancelled**：与 `runner._execute` 那条
        # "不落终态交给对账"不同 —— 回放**没有对账**（没有任务行、没有租约），
        # 不落就意味着这一行永远停在 `running`，而它不会被任何人收拾。
        status = STATUS_CANCELLED
        raise
    except Exception:
        status = STATUS_FAILED
        logger.exception(f"[agent-eval] 回放 {run_id} 整体失败")
    finally:
        try:
            store.finish_run(run_id, status)
        except Exception:
            logger.exception(f"[agent-eval] 回放 {run_id} 终局写入失败（状态会停在 running）")
        _REPLAY_TASKS.pop(run_id, None)


def start_replay(*, set_id: str, tenant_id: str, username: str, role: str,
                 label: str, config_snapshot: dict,
                 store: EvalStore | None = None) -> dict:
    """发起一次回放：建 run 行 → 起后台 task。**立刻返回**（⛔ 不 await 跑完）。

    返回 `{"run_id": …, "total_items": …}`。

    🔴 **鉴权时刻就在这里**：调用方（路由层）必须先做完超管判定 —— 回放跑在一个
    后台 task 里，那时 HTTP 请求已经结束了，`Request` 的 scope 不再是可靠的真值来源
    （同 `runner.Job` 那条 docstring）。⇒ `tenant_id` / `username` / `role` 由调用方
    从**认证结果**传进来，并**落进 run 行**。
    """
    st = store or EvalStore()
    cases = st.cases_of(set_id)
    if not cases:
        raise ValueError("这个评估集里一条用例都没有")
    if len(cases) > MAX_CASES:
        raise ValueError(f"评估集超过上限 {MAX_CASES} 条（现有 {len(cases)} 条）")
    repeat = MAX_REPEAT
    total = len(cases) * repeat
    run_id = st.create_run(set_id=set_id, tenant_id=tenant_id, username=username,
                           label=label, config_snapshot=config_snapshot,
                           total_items=total, repeat=repeat)
    ctx = build_ctx(config_snapshot, tenant_id=tenant_id, username=username, role=role)
    task = asyncio.ensure_future(_drive(st, run_id, ctx, cases, repeat))
    _REPLAY_TASKS[run_id] = task
    # 🔴 引用留住，否则 CPython 会在下一条语句之后回收它（本仓既有教训：
    # `runner._HEARTBEATS` 那段 —— 表现是"跑着跑着没了"，而界面上一切正常）。
    task.add_done_callback(lambda _t: _REPLAY_TASKS.pop(run_id, None))
    return {"run_id": run_id, "total_items": total}
