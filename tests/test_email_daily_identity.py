"""BR-1：定时日报的**执行身份**。

后台没有请求作用域 ⇒ 身份是日报这条路径上行级权限 / 列级权限 / 脱敏 / 成本闸的
**唯一来源**。原先这里是 `get_executor(tenant).execute(card.sql)` —— 没有用户，
于是界面上被裁掉的行列在邮件里全在、且不报错。

这组用例盯的是**后果**，不是实现：
- 身份解不出 ⇒ 一条 SQL 都不许执行（fail-closed），⛔ 不回落系统/`default` 身份；
- 客户端塞 `saved_by` ⇒ 必须被丢掉（否则任何人都能把日报改成「以 admin 取数」）；
- 取数必须走 `run_card`（= 与 `/execute-curated` 同一份实现）。
"""

from __future__ import annotations

import asyncio
import inspect

import pytest

import octoever.config as _cfg
from octoever.utils.board_store import Board, BoardCard
from octoever.utils.email_scheduler import EmailScheduler


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    """隔离 project_root（配置落盘）+ 清单例缓存，避免污染真实 data/。"""
    monkeypatch.setattr(_cfg.Settings, "project_root", property(lambda self: tmp_path))
    import octoever.utils.email_scheduler as es

    with es._schedulers_lock:
        es._schedulers.clear()
    yield


class _FakeUser:
    def __init__(self, username: str, role: str = "viewer", tenant_ids=None):
        self.username = username
        self.role = role
        self.tenant_ids = ["default"] if tenant_ids is None else tenant_ids
        self.email = ""


class _FakeUserStore:
    def __init__(self, users):
        self._users = list(users)

    def get(self, name):
        return next((u for u in self._users if u.username == name), None)

    def list_by_tenant(self, tenant_id):
        return [u for u in self._users
                if not (u.tenant_ids or []) or tenant_id in u.tenant_ids]


@pytest.fixture
def users(monkeypatch):
    """装一套假用户表（`_resolve_identity` / 通知管理员都从这里读）。"""
    people = [_FakeUser("alice", role="analyst"), _FakeUser("bob"),
              _FakeUser("root", role="admin")]
    import octoever.auth.user_store as us

    monkeypatch.setattr(us, "UserStore", lambda: _FakeUserStore(people))
    return {u.username: u for u in people}


def _board(owner: str = "", n_cards: int = 1, name: str = "周报看板") -> Board:
    return Board(id="b1", name=name, owner=owner, cards=[
        BoardCard(id=f"c{i}", question=f"问题{i}", sql=f"SELECT {i}")
        for i in range(n_cards)
    ])


def _sched_with_board(monkeypatch, board) -> EmailScheduler:
    import octoever.utils.board_store as bs

    class _Store:
        def get_board(self, bid):
            return board if bid == "b1" else None

    monkeypatch.setattr(bs, "get_board_store", lambda tenant_id: _Store())
    sched = EmailScheduler(tenant_id="default")
    sched.set_config(board_id="b1", to="r@example.com")
    return sched


def _patch_run_card(monkeypatch, behaviour=None):
    """替换 `run_card`，记录调用参数（用来断言"以谁的身份、跑没跑"）。"""
    import octoever.utils.curated_exec as ce

    calls: list[tuple] = []

    async def _fake(tenant_id, username, role, board_id, card_id, **kw):
        calls.append((tenant_id, username, role, board_id, card_id))
        if behaviour is not None:
            return behaviour(card_id)
        return {"ok": True, "status": 200, "detail": "", "question": "", "sql": "",
                "executed": True, "columns": ["列"], "rows": [["值"]], "row_count": 1,
                "truncated": False, "execution_error": None, "validation_errors": [],
                "rls_applied": False, "rls_rule_details": []}

    monkeypatch.setattr(ce, "run_card", _fake)
    return calls


def _capture_mail(sched: EmailScheduler) -> list[str]:
    sent: list[str] = []
    sched._send_email = lambda body: (sent.append(body), "邮件发送成功")[1]
    return sent


def test_tenant_id_is_stored():
    """🔴 回归：`__init__` 存了 tenant_id 之后日报才可能读得到看板。

    原先只拿它拼路径、没留字段 ⇒ `get_board_store(self._tenant_id)` 抛 AttributeError，
    被 `except` 吞成一句「看板数据加载失败」⇒ **每天的日报都没有卡片数据，且不报错**。
    """
    assert EmailScheduler(tenant_id="t9")._tenant_id == "t9"


# ═══ 身份写入：客户端不许指定 ═══

def test_set_config_drops_client_saved_by():
    """`saved_by` 不在白名单 ⇒ 请求体里的值进不来（身份只能由服务端 `set_identity` 写）。"""
    sched = EmailScheduler(tenant_id="default")
    sched.set_config(**{"board_id": "b1", "saved_by": "admin"})
    assert not sched.get_config().get("saved_by"), "客户端不得指定日报执行身份"


def test_set_identity_records_server_username():
    sched = EmailScheduler(tenant_id="default")
    sched.set_identity("alice")
    assert sched.get_config().get("saved_by") == "alice"


# ═══ 身份解析 ═══

def test_identity_prefers_board_owner(users):
    sched = EmailScheduler(tenant_id="default")
    sched.set_identity("bob")
    assert sched._resolve_identity(_board(owner="alice")) == "alice"


def test_identity_falls_back_to_saved_by(users):
    sched = EmailScheduler(tenant_id="default")
    sched.set_identity("bob")
    assert sched._resolve_identity(_board(owner="")) == "bob"


def test_identity_skips_unknown_owner(users):
    """策展人已不存在 ⇒ 用配置保存人（日志有 warning，邮件脚注会写明按谁统计）。"""
    sched = EmailScheduler(tenant_id="default")
    sched.set_identity("bob")
    assert sched._resolve_identity(_board(owner="ghost")) == "bob"


def test_identity_empty_when_nobody_available(users):
    """🔴 一个都没有 ⇒ 返回空串，**绝不**回落 `default`/系统身份。"""
    sched = EmailScheduler(tenant_id="default")
    assert sched._resolve_identity(_board(owner="")) == ""


# ═══ 日报：fail-closed ═══

def test_daily_report_fail_closed_without_identity(monkeypatch, users):
    """解不出身份 ⇒ 一条 SQL 都不跑，且**留痕**（审计 + 管理员收件箱）。"""
    sched = _sched_with_board(monkeypatch, _board(owner="", n_cards=2))
    calls = _patch_run_card(monkeypatch)
    sent = _capture_mail(sched)

    audited: list[tuple] = []
    import octoever.utils.audit_log as al
    monkeypatch.setattr(al, "audit", lambda *a, **kw: audited.append(a))

    inbox: list[tuple] = []
    import octoever.alerts.inbox as ib

    class _Inbox:
        def __init__(self, tenant_id, owner):
            self.owner = owner

        def add(self, item):
            inbox.append((self.owner, item.title))
            return True

    monkeypatch.setattr(ib, "NotificationInbox", _Inbox)

    result = asyncio.run(sched.send_daily_report())

    assert calls == [], "身份解不出时不许执行任何卡片 SQL"
    assert sent == [], "身份解不出时不发邮件"
    assert "无法确定执行身份" in result
    assert audited, "必须留审计（否则这条路径静默消失）"
    assert any(owner == "root" for owner, _ in inbox), "必须通知空间管理员"


# ═══ 日报 = 正式报告 + 附件（BR-6） ═══

def _daily_spec(label: str = "问题0", with_slots: bool = True):
    from octoever.report.spec import ReportSpec, ResultSlot, SectionSpec

    sec = SectionSpec(heading="总览",
                      results=(ResultSlot(label=label),) if with_slots else (),
                      narrative=False)
    return ReportSpec(id="t_daily", name="日报模板", description="",
                      sections=(sec,), format="docx",
                      title_template="日报（{period}）", version="1.0.0",
                      requires_modules=(), periodic_default="", layout="plain")


def _patch_report(monkeypatch, spec=None, out=None) -> dict:
    """替换模板解析与 `generate_report`，记录**喂给生成器**的关键参数。"""
    import octoever.report.runner as rn
    import octoever.report.spec as sp

    seen: dict = {}
    monkeypatch.setattr(sp, "resolve_template",
                        lambda tenant_id, rid: spec if spec is not None else _daily_spec())
    payload = {"ok": True, "status": "ok", "title": "日报",
               "filename": "报告.docx", "bytes": b"PK-docx", "gaps": [],
               "run_id": "run1", "error": ""}
    payload.update(out or {})

    async def _fake(_spec, **kw):
        seen.update(kw)
        seen["spec"] = _spec
        return dict(payload)

    monkeypatch.setattr(rn, "generate_report", _fake)
    return seen


def _capture_send(sched: EmailScheduler) -> list[tuple]:
    """替换 `send_single`（发信口）—— 记录 (收件人, 主题, 正文, 附件)。"""
    sent: list[tuple] = []

    def _fake(to, subject, body, attachment=None):
        sent.append((to, subject, body, attachment))
        return "ok"

    sched.send_single = _fake
    return sent


class _Markers(list):
    """管理员收件箱里看到的那些正文（就地追加，⛔ 别返回快照 —— 空列表快照会让断言永远红）。"""

    def __init__(self):
        super().__init__()
        self.audited: list[tuple] = []


def _capture_admin_notices(monkeypatch) -> _Markers:
    """管理员收件箱 + 审计留痕（每条 fail-closed 都必须留）。"""
    markers = _Markers()

    import octoever.alerts.inbox as ib
    import octoever.utils.audit_log as al

    class _Inbox:
        def __init__(self, tenant_id, owner):
            self.owner = owner

        def add(self, item):
            markers.append((self.owner, item.body))
            return True

    monkeypatch.setattr(ib, "NotificationInbox", _Inbox)
    monkeypatch.setattr(al, "audit", lambda *a, **kw: markers.audited.append(a))
    return markers


def test_daily_report_sends_a_formal_report_attachment(monkeypatch, users):
    """🆕 BR-6：日报发的是**正式报告**（docx 附件），不是 HTML 表格快照。

    🔴 四条一起钉：① 按看板策展人的身份取数；② 角色取自该用户；
    ③ 邮件真的**带着文件**；④ 正文写明按谁的数据权限统计。
    """
    sched = _sched_with_board(monkeypatch, _board(owner="alice", n_cards=1))
    sched.set_config(report_id="t_daily")
    calls = _patch_run_card(monkeypatch)
    seen = _patch_report(monkeypatch)
    sent = _capture_send(sched)

    asyncio.run(sched.send_daily_report())

    assert calls and calls[0][1] == "alice", "必须按看板策展人的身份取数"
    assert calls[0][2] == users["alice"].role, "角色必须取自该用户（决定草稿/私有看板可见性）"
    assert seen.get("username") == "alice"
    assert len(sent) == 1
    to, _subject, body, attachment = sent[0]
    assert to == "r@example.com"
    assert attachment == ("报告.docx", b"PK-docx"), "必须把报告文件真的附上"
    assert "alice" in body and "数据权限" in body, "正文必须写明按谁的数据权限统计"


def test_daily_report_refuses_when_no_template_selected(monkeypatch, users):
    """没选模板 ⇒ 不发一封"空日报"，但必须**留痕**（审计 + 管理员收件箱）。"""
    sched = _sched_with_board(monkeypatch, _board(owner="alice", n_cards=1))
    calls = _patch_run_card(monkeypatch)
    sent = _capture_send(sched)
    markers = _capture_admin_notices(monkeypatch)

    result = asyncio.run(sched.send_daily_report())

    assert calls == [], "没有模板就没有槽位 ⇒ 一张卡都不该跑"
    assert sent == [], "不许发一封没有内容的日报"
    assert "报告模板" in result
    assert any("报告模板" in body for _owner, body in markers), "必须通知管理员"
    assert markers.audited, "必须留审计"


def test_daily_report_refuses_template_without_result_slots(monkeypatch, users):
    """卡片只能填**结果槽位**；模板一个结果槽位都没有 ⇒ 不发，并说清为什么。"""
    sched = _sched_with_board(monkeypatch, _board(owner="alice", n_cards=1))
    sched.set_config(report_id="t_daily")
    calls = _patch_run_card(monkeypatch)
    _patch_report(monkeypatch, spec=_daily_spec(with_slots=False))
    sent = _capture_send(sched)
    markers = _capture_admin_notices(monkeypatch)

    result = asyncio.run(sched.send_daily_report())

    assert calls == []
    assert sent == []
    assert "结果槽位" in result
    assert any("结果槽位" in body for _owner, body in markers)


def test_daily_report_rejects_the_whole_run_when_a_card_is_forbidden(monkeypatch, users):
    """单卡 403 ⇒ **整单打回**（⛔ 不跳过这张继续生成 —— 那会交出一份少一章的报告）。"""
    sched = _sched_with_board(monkeypatch, _board(owner="alice", n_cards=2))
    sched.set_config(report_id="t_daily")

    def _behaviour(card_id):
        if card_id == "c0":
            return {"ok": False, "status": 403, "detail": "无权查看该看板", "executed": False,
                    "question": "", "sql": "", "columns": [], "rows": [], "row_count": 0,
                    "truncated": False, "execution_error": None, "validation_errors": [],
                    "rls_applied": False, "rls_rule_details": []}
        return {"ok": True, "status": 200, "detail": "", "question": "", "sql": "",
                "executed": True, "columns": ["列"], "rows": [["值"]], "row_count": 1,
                "truncated": False, "execution_error": None, "validation_errors": [],
                "rls_applied": False, "rls_rule_details": []}

    _patch_run_card(monkeypatch, _behaviour)
    seen = _patch_report(monkeypatch)
    sent = _capture_send(sched)
    markers = _capture_admin_notices(monkeypatch)

    result = asyncio.run(sched.send_daily_report())

    assert "spec" not in seen, "有一张卡越权 ⇒ 整份报告都不生成"
    assert sent == []
    assert "无权查看该看板" in result
    assert any("无权查看该看板" in body for _owner, body in markers)


def test_send_daily_report_is_async():
    """调度循环是 async：改回同步 ⇒ `await` 会炸 / 身份解析被同步阻塞。"""
    assert inspect.iscoroutinefunction(EmailScheduler.send_daily_report)


# ══════════════════════════════════════════════════════════════════════
# 变异清单（`python scripts/mutate.py tests/test_email_daily_identity.py`）
# ⚠️ `scripts/mutate.py` 用 `ast.literal_eval` 读这份清单 ⇒ 只能是**字面量**，
#    ⛔ 变量/拼接/f-string 都不行。
# ══════════════════════════════════════════════════════════════════════

MUTATIONS = [
    (
        'E1 身份解不出也照发（去掉 fail-closed）',
        "src/octoever/utils/email_scheduler.py",
        '        if not identity:\n            return await self._abort_no_identity(bid)',
        '        if False:\n            return await self._abort_no_identity(bid)',
        'tests/test_email_daily_identity.py::test_daily_report_fail_closed_without_identity',
    ),
    (
        'E2 客户端可以把 saved_by 塞进配置（解开白名单）',
        "src/octoever/utils/email_scheduler.py",
        '_ALLOWED_EMAIL_KEYS = {\n    "enabled", "to", "subject",',
        '_ALLOWED_EMAIL_KEYS = {\n    "saved_by", "enabled", "to", "subject",',
        'tests/test_email_daily_identity.py::test_set_config_drops_client_saved_by',
    ),
    (
        'E3 身份落空时回落 default（无人身份取数）',
        "src/octoever/utils/email_scheduler.py",
        '            if name != candidates[0]:\n                logger.warning(f"📧 日报执行身份回落为 {name}（首选 {candidates[0]} 不可用）")\n            return name\n        return ""',
        '            if name != candidates[0]:\n                logger.warning(f"📧 日报执行身份回落为 {name}（首选 {candidates[0]} 不可用）")\n            return name\n        return "default"',
        'tests/test_email_daily_identity.py::test_identity_empty_when_nobody_available',
    ),
    (
        'E4 日报正文不留身份说明（收件人不知道按谁的权限）',
        "src/octoever/utils/email_scheduler.py",
        '            f"本报告按「{identity}」的数据权限取数 —— 同一个人以外看到的行/列可能不同。",',
        '            "",',
        'tests/test_email_daily_identity.py::test_daily_report_sends_a_formal_report_attachment',
    ),
    (
        'E5 日报丢掉用户角色（一律按 viewer 取数）',
        "src/octoever/utils/email_scheduler.py",
        '                role=role or "viewer", board=board,',
        '                role="viewer", board=board,',
        'tests/test_email_daily_identity.py::test_daily_report_sends_a_formal_report_attachment',
    ),
    (
        'E6 不带附件（正文说"报告已生成"而邮件里没有文件）',
        "src/octoever/utils/email_scheduler.py",
        '            attachment=(str(out.get("filename") or "report.docx"),\n                        bytes(out.get("bytes") or b"")),',
        '            attachment=None,',
        'tests/test_email_daily_identity.py::test_daily_report_sends_a_formal_report_attachment',
    ),
    (
        'E7 没选模板也硬发（卡片没有槽位可填）',
        "src/octoever/utils/email_scheduler.py",
        '        if not rid:\n            return await self._abort_daily(',
        '        if False:\n            return await self._abort_daily(',
        'tests/test_email_daily_identity.py::test_daily_report_refuses_when_no_template_selected',
    ),
    (
        'E8 模板没有结果槽位也硬发（卡片接不进去）',
        # 这道闸在**共享服务**里（`from_board.py`）—— 调度器只判"选没选模板"，
        # 两处各判一遍时漂掉的那份不会报错，只会让这句理由消失。
        "src/octoever/report/from_board.py",
        "    slots = result_slots(spec)\n    if not slots:\n        raise FromBoardError(",
        "    slots = result_slots(spec)\n    if False:\n        raise FromBoardError(",
        'tests/test_email_daily_identity.py::test_daily_report_refuses_template_without_result_slots',
    ),
]
