"""对话推送工具 `send_notification` —— 收件人闸 / 三档 `channel` / 配额 / 附件 / 审批谓词。

设计稿：`docs/agent-notify-tool-design.md`（P1 + P3 合并落地）。

🔴 本文件守的是**五件会静默出错的事**：

1. **收件人越权**：`users.tenant_ids` 不含本空间的人**绝不能**收到消息。
   漏了这条的形态是"消息发出去了、没有任何红灯"。
2. **`channel` 被压成一个 `ok`**：2026-10-28 用户看着「已发送 1 位」却一封邮件
   没收到 —— 站内 / 邮件 / 都没走成必须**分开回**。
3. **配额"发一半"**：3 个人里第 3 个超额时，前两个已经收到信了 ⇒ 整次拒绝。
4. **附件跨会话**：附件桶的作用域是 `(tenant, 当前用户, 当前会话)` 三元组，
   查不到就拒，⛔ 不做"存在但不是你的"这种可探针的区分。
5. **审批谓词**：发给自己不等、发给别人必停；且 `approval_if=None` 的工具
   行为必须与加字段之前**逐字节相同**（回归钉）。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from octoever.agent import tools as T

TENANT = "t-notify"
ME = "cq"
OTHER = "bob"


# ── 夹具：把四条腿全部换成假的（⛔ 一个都不许真发）────────────────────


class _FakeInbox:
    """假的站内收件箱：只记录，不回真库。"""

    rows: list = []
    fail = False

    def __init__(self, tenant_id: str, owner: str):
        self.tenant_id, self.owner = tenant_id, owner

    def add(self, item):
        if _FakeInbox.fail:
            return False
        _FakeInbox.rows.append(item)
        return True


class _FakeScheduler:
    """假的邮件腿。`status` 由用例设定（`"ok"` = 成功，其余 = 失败原因）。"""

    status = "ok"
    calls: list = []

    def send_single(self, to, subject, body, attachment=None, *, attachments=None):
        _FakeScheduler.calls.append({"to": to, "subject": subject, "body": body,
                                     "attachments": attachments})
        return _FakeScheduler.status


class _FakeUsers:
    """假用户表：`_USERS[名] = (tenant_ids, email)`。"""

    _USERS: dict[str, tuple[list[str], str]] = {}

    def get(self, name):
        if name not in _FakeUsers._USERS:
            return None
        tids, email = _FakeUsers._USERS[name]
        return SimpleNamespace(username=name, tenant_ids=list(tids), email=email)

    def get_by_email(self, email):
        # 与真 `UserStore.get_by_email` 同一口径：**大小写不敏感**
        want = str(email or "").strip().lower()
        for name, (tids, mail) in _FakeUsers._USERS.items():
            if mail and mail.lower() == want:
                return SimpleNamespace(username=name, tenant_ids=list(tids), email=mail)
        return None


class _FakeQuota:
    """假配额：`allowed=False` 时**一个都不发**，且记下请求的名额数。"""

    allowed = True
    used, cap = 0, 50
    asked: list[int] = []

    def take_notify_quota(self, tenant_id, limit, n=1, **kw):
        _FakeQuota.asked.append(n)
        return (_FakeQuota.allowed, _FakeQuota.used, _FakeQuota.cap)


class _FakeAlertStore:
    """假渠道表：默认**没有任何个人实例**（与今天的真实库一致）。"""

    instances: dict[str, list] = {}

    def __init__(self, tenant_id):
        self.tenant_id = tenant_id

    def resolve_instances(self, channels, **kw):
        out = []
        for t in channels:
            out.extend(_FakeAlertStore.instances.get(t, []))
        return out, []


@pytest.fixture(autouse=True)
def _stub_all(monkeypatch):
    """四条腿 + 配额 + 用户表全部换成假的。⛔ 任何一条漏了都会真发出去。"""
    import octoever.alerts.inbox as inbox_mod
    import octoever.alerts.store as store_mod
    import octoever.auth.user_store as user_mod
    import octoever.utils.agent_config_store as cfg_mod
    import octoever.utils.email_scheduler as mail_mod

    _FakeInbox.rows = []
    _FakeInbox.fail = False
    _FakeScheduler.calls = []
    _FakeScheduler.status = "ok"
    _FakeUsers._USERS = {ME: ([TENANT], "me@example.com"),
                         OTHER: ([TENANT], "bob@example.com")}
    _FakeQuota.allowed, _FakeQuota.used, _FakeQuota.cap, _FakeQuota.asked = True, 0, 50, []
    _FakeAlertStore.instances = {}

    monkeypatch.setattr(inbox_mod, "NotificationInbox", _FakeInbox)
    monkeypatch.setattr(user_mod, "UserStore", _FakeUsers)
    monkeypatch.setattr(mail_mod, "get_email_scheduler", lambda tid: _FakeScheduler())
    monkeypatch.setattr(cfg_mod, "get_agent_config_store", lambda: _FakeQuota())
    monkeypatch.setattr(store_mod, "AlertStore", _FakeAlertStore)


def _ctx(**kw):
    from octoever.agent.registry import ToolCtx

    kw.setdefault("conversation_id", "conv1")
    return ToolCtx(tenant_id=TENANT, username=ME, **kw)


async def _run(args, **kw):
    return await T._send_notification(args, _ctx(**kw))


# ── ① 收件人解析与三档 channel ─────────────────────────────────────


@pytest.mark.asyncio
async def test_self_push_writes_both_inbox_and_email():
    out = await _run({"text": "你好", "title": "测试"})
    assert "✅" in out and "站内通知" in out and "邮件" in out
    assert len(_FakeInbox.rows) == 1 and _FakeInbox.rows[0].owner == ME
    assert _FakeScheduler.calls[0]["to"] == "me@example.com"


@pytest.mark.asyncio
async def test_user_without_email_gets_inbox_only_and_says_so():
    _FakeUsers._USERS[ME] = ([TENANT], "")
    out = await _run({"text": "你好"})
    # 🔴 不许把"只发了站内"说成"已发邮件"：邮件腿一次都不该被调用
    assert _FakeScheduler.calls == []
    assert "没填邮箱" in out and "站内通知" in out


@pytest.mark.asyncio
async def test_other_tenant_user_is_refused_but_others_still_get_it():
    _FakeUsers._USERS[OTHER] = (["another-space"], "bob@example.com")
    out = await _run({"text": "你好", "to": [ME, OTHER]})
    assert "不属于本空间" in out
    assert [r.owner for r in _FakeInbox.rows] == [ME]
    assert [c["to"] for c in _FakeScheduler.calls] == ["me@example.com"]


@pytest.mark.asyncio
async def test_unknown_user_is_refused():
    out = await _run({"text": "你好", "to": ["ghost"]})
    assert "查无此人" in out
    assert _FakeInbox.rows == [] and _FakeScheduler.calls == []
    assert "没有发出任何消息" in out


@pytest.mark.asyncio
async def test_registered_email_is_resolved_to_the_user():
    """邮箱只做**反查**：命中注册用户 ⇒ 按该用户发；⛔ 不把地址直接当外发目标。"""
    out = await _run({"text": "你好", "to": ["bob@example.com"]})
    assert "✅" in out
    assert [r.owner for r in _FakeInbox.rows] == [OTHER]
    assert [c["to"] for c in _FakeScheduler.calls] == ["bob@example.com"]


@pytest.mark.asyncio
async def test_email_lookup_ignores_letter_case():
    """邮箱不是标识符：`Bob@Example.COM` 必须命中小写的注册邮箱（否则报「查无此邮箱」）。"""
    out = await _run({"text": "你好", "to": ["Bob@Example.COM"]})
    assert "✅" in out
    assert [r.owner for r in _FakeInbox.rows] == [OTHER]


@pytest.mark.asyncio
async def test_unknown_email_is_refused_whole_call():
    out = await _run({"text": "你好", "to": ["nobody@example.com"]})
    assert "查无此邮箱" in out
    assert _FakeInbox.rows == [] and _FakeScheduler.calls == []
    assert "没有发出任何消息" in out


@pytest.mark.asyncio
async def test_email_of_other_space_user_is_refused():
    """注册邮箱也过同一条空间闸：查到人 ≠ 能发（⛔ 跨空间外发）。"""
    _FakeUsers._USERS[OTHER] = (["another-space"], "bob@example.com")
    out = await _run({"text": "你好", "to": ["bob@example.com"]})
    assert "不属于本空间" in out
    assert _FakeInbox.rows == [] and _FakeScheduler.calls == []


@pytest.mark.asyncio
async def test_username_and_email_of_same_person_send_once():
    """同时写用户名和邮箱 ⇒ 反查后是同一个人，⛔ 不许发两遍。"""
    await _run({"text": "你好", "to": [OTHER, "bob@example.com"]})
    assert len(_FakeInbox.rows) == 1
    assert len(_FakeScheduler.calls) == 1


@pytest.mark.asyncio
async def test_email_failure_is_reported_not_swallowed():
    _FakeScheduler.status = "535 auth failed"
    out = await _run({"text": "你好"})
    assert "邮件没发出去" in out and "535" in out
    # 站内腿仍然送到了 ⇒ 这条不能算全失败，但也不能说"已发送"
    line = next(ln for ln in out.splitlines() if ln.startswith(("✅", "⚠️", "⛔"))
                and f"`{ME}`" in ln)
    # 🔴 已送达的那几条腿里**不能有「邮件」**（变异 NT1 就在这里变红）
    assert line.split("：", 1)[1].split("（", 1)[0] == "站内通知", line


@pytest.mark.asyncio
async def test_inbox_failure_does_not_block_email():
    _FakeInbox.fail = True
    out = await _run({"text": "你好"})
    assert len(_FakeScheduler.calls) == 1
    # ❌ 不能声称站内也写了（尾部那句纪律文案里含"站内通知"四个字，只查逐人结果行）
    line = next(ln for ln in out.splitlines() if ln.startswith(("✅", "⚠️", "⛔", "📨"))
                and f"`{ME}`" in ln)
    assert "站内通知" not in line and "邮件" in line


# ── ② 配额：全有或全无 ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_quota_is_taken_with_the_recipient_count():
    await _run({"text": "你好", "to": [ME, OTHER]})
    assert _FakeQuota.asked == [2]


@pytest.mark.asyncio
async def test_quota_denied_sends_absolutely_nothing():
    _FakeQuota.allowed, _FakeQuota.used, _FakeQuota.cap = False, 50, 50
    out = await _run({"text": "你好", "to": [ME, OTHER]})
    assert "名额" in out and "一条都没有发" in out
    assert _FakeInbox.rows == [] and _FakeScheduler.calls == []


@pytest.mark.asyncio
async def test_quota_read_failure_is_fail_closed(monkeypatch):
    """配额读不到 ⇒ **不放行**（与 `run_python` 同一条 fail-closed）。"""
    import octoever.utils.agent_config_store as cfg_mod

    def _boom():
        raise RuntimeError("db down")

    monkeypatch.setattr(cfg_mod, "get_agent_config_store", _boom)
    out = await _run({"text": "你好"})
    assert "没有发出任何消息" in out
    assert _FakeInbox.rows == [] and _FakeScheduler.calls == []


# ── ③ 附件：只走邮件，且限本次会话 ─────────────────────────────────


class _FakeAttachments:
    row: dict | None = None
    path = None
    scopes: list = []

    def __init__(self, tenant_id, username, conversation_id):
        _FakeAttachments.scopes.append((tenant_id, username, conversation_id))

    def find(self, att_id):
        return _FakeAttachments.row

    def path_of(self, att_id, ext):
        return _FakeAttachments.path


@pytest.mark.asyncio
async def test_attachment_is_attached_to_the_email(tmp_path, monkeypatch):
    import octoever.agent.attachments as att_mod

    disk = tmp_path / "r.xlsx"
    disk.write_bytes(b"xlsx-bytes")
    _FakeAttachments.row = {"filename": "报表.xlsx", "ext": "xlsx"}
    _FakeAttachments.path = disk
    _FakeAttachments.scopes = []
    monkeypatch.setattr(att_mod, "AgentAttachmentStore", _FakeAttachments)

    out = await _run({"text": "文件给你", "attachment_id": "att1"})
    assert "✅" in out
    sent = _FakeScheduler.calls[0]["attachments"]
    assert sent == [("报表.xlsx", b"xlsx-bytes")]
    # 🔴 作用域必须是 (本租户, 当前用户, 本次会话) 三元组
    assert _FakeAttachments.scopes == [(TENANT, ME, "conv1")]


@pytest.mark.asyncio
async def test_attachment_outside_the_conversation_is_refused(monkeypatch):
    import octoever.agent.attachments as att_mod

    _FakeAttachments.row = None
    _FakeAttachments.scopes = []
    monkeypatch.setattr(att_mod, "AgentAttachmentStore", _FakeAttachments)

    out = await _run({"text": "文件给你", "attachment_id": "attX"})
    assert "不在本次会话里" in out
    assert _FakeScheduler.calls == [] and _FakeInbox.rows == []


@pytest.mark.asyncio
async def test_attachment_without_conversation_is_refused(monkeypatch):
    out = await _run({"text": "文件给你", "attachment_id": "att1"},
                     conversation_id="")
    assert "没有会话上下文" in out
    assert _FakeInbox.rows == [] and _FakeScheduler.calls == []


@pytest.mark.asyncio
async def test_attachment_without_email_leg_is_reported(tmp_path, monkeypatch):
    import octoever.agent.attachments as att_mod

    disk = tmp_path / "a.docx"
    disk.write_bytes(b"docx")
    _FakeAttachments.row = {"filename": "a.docx", "ext": "docx"}
    _FakeAttachments.path = disk
    _FakeUsers._USERS[ME] = ([TENANT], "")
    monkeypatch.setattr(att_mod, "AgentAttachmentStore", _FakeAttachments)

    out = await _run({"text": "文件给你", "attachment_id": "att1"})
    assert "附件只能走邮件" in out


# ── ④ 审批谓词（按入参）与回归钉 ──────────────────────────────────


def test_approval_predicate_self_vs_others():
    ctx = _ctx()
    assert T._notify_needs_approval({"to": [ME]}, ctx) is False
    assert T._notify_needs_approval({"to": ["@self"]}, ctx) is False
    assert T._notify_needs_approval({}, ctx) is False
    assert T._notify_needs_approval({"to": [OTHER]}, ctx) is True
    assert T._notify_needs_approval({"to": [ME, OTHER]}, ctx) is True
    # 认不出当前用户 ⇒ 点了名就审批（fail-closed）
    assert T._notify_needs_approval({"to": [ME]},
                                    SimpleNamespace(username="")) is True


def test_needs_approval_without_predicate_is_unchanged():
    """🔴 回归钉：没传 `approval_if` 的工具，结果必须与加字段之前完全相同。"""
    from octoever.agent.loop import _needs_approval
    from octoever.agent.registry import ToolSpec

    async def _h(args, ctx):
        return "x"

    plain = ToolSpec(name="write_thing", description="", input_schema={},
                     readonly=False, handler=_h, needs_approval=True)
    quiet = ToolSpec(name="read_thing", description="", input_schema={},
                     readonly=True, handler=_h)
    tc = {"name": "write_thing", "args": {}, "id": "1"}
    assert _needs_approval([plain, quiet], tc, _ctx()) is True
    assert _needs_approval([plain, quiet], {"name": "read_thing", "args": {},
                                            "id": "2"}, _ctx()) is False
    assert _needs_approval([plain, quiet], {"name": "nope", "args": {},
                                            "id": "3"}, _ctx()) is False


def test_needs_approval_uses_the_predicate():
    from octoever.agent.loop import _needs_approval

    ctx = _ctx()
    assert _needs_approval([T.SEND_NOTIFICATION],
                           {"name": "send_notification",
                            "args": {"text": "x", "to": ["@self"]}, "id": "1"}, ctx) is False
    assert _needs_approval([T.SEND_NOTIFICATION],
                           {"name": "send_notification",
                            "args": {"text": "x", "to": [OTHER]}, "id": "2"}, ctx) is True


def test_predicate_exception_fails_closed():
    from octoever.agent.loop import _needs_approval
    from octoever.agent.registry import ToolSpec

    async def _h(args, ctx):
        return "x"

    def _boom(args, ctx):
        raise RuntimeError("nope")

    spec = ToolSpec(name="x1", description="", input_schema={}, readonly=False,
                    handler=_h, needs_approval=True, approval_if=_boom)
    assert _needs_approval([spec], {"name": "x1", "args": {}, "id": "1"}, None) is True


def test_spec_flags_block_replay_and_require_approval():
    """装配四道闸 + 重放闸：少一条，工具要么装不上、要么暂停恢复后**重复推送**。

    🔴 恢复时 `replayable=True` 意味着同一个调用会被再执行一遍 —— 收件人手机
    上就会出现第二条一模一样的消息（与设计稿 §九 R4 同一条）。
    `write_op` 不在 `WRITE_OPS` ⇒ `space_toggleable` 为假 ⇒ 工具整个装不上。
    """
    spec = T.SEND_NOTIFICATION
    assert spec.readonly is False
    assert spec.needs_approval is True
    assert spec.replayable is False
    assert spec.write_op == "notify" and spec.write_op in T.WRITE_OPS
    assert spec.approval_if is T._notify_needs_approval


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
# 每条都指向本文件里一条**会红**的判据（没有红节点的变异是空操作）。
MUTATIONS = [
    # 🔴 邮件腿失败（smtplib 535 之类）却仍然往 `legs` 里写「邮件」⇒ 模型会照着
    #    说「已发邮件」。这正是 2026-10-28 那次事故的形态，且**不抛异常**。
    ("NT1 邮件失败仍记成「邮件」成功（模型照说谎）",
     "src/octoever/agent/tools.py",
     '        if email_status == "ok":\n            legs.append("邮件")',
     '        if email:\n            legs.append("邮件")',
     "tests/test_agent_notify.py::test_email_failure_is_reported_not_swallowed"),

    # 🔴 去掉跨空间校验：查得到就发 ⇒ **消息外发到别的空间**，全程无红灯。
    ("NT2 去掉收件人的本空间校验（消息可外发到别的空间）",
     "src/octoever/agent/tools.py",
     "        if tids and ctx.tenant_id not in tids:\n",
     "        if False:\n",
     "tests/test_agent_notify.py::test_other_tenant_user_is_refused_but_others_still_get_it"),

    # 🔴 暂停/恢复时重跑同一次调用 ⇒ 收件人收到第二条一模一样的消息。
    ("NT3 replayable=True（暂停恢复后重复推送）",
     "src/octoever/agent/tools.py",
     "    # `replayable=False` 是**性质**，不是选择。\n    replayable=False,\n",
     "    # `replayable=False` 是**性质**，不是选择。\n    replayable=True,\n",
     "tests/test_agent_notify.py::test_spec_flags_block_replay_and_require_approval"),

    # 🔴 配额闸形同虚设：超额也照发（而且已经发出去了才发现超了）。
    ("NT4 去掉日配额闸（超额照发）",
     "src/octoever/agent/tools.py",
     "    if not allowed:\n        return (f\"⛔ 今天的对话推送名额不够了",
     "    if False:\n        return (f\"⛔ 今天的对话推送名额不够了",
     "tests/test_agent_notify.py::test_quota_denied_sends_absolutely_nothing"),

    # 🔴 审批谓词恒 False ⇒ **发给别人也不停**（跨人外发没有人点头）。
    ("NT5 审批谓词恒 False（发给别人也不暂停）",
     "src/octoever/agent/tools.py",
     "    approval_if=_notify_needs_approval,",
     "    approval_if=lambda a, c: False,",
     "tests/test_agent_notify.py::test_needs_approval_uses_the_predicate"),

    # 🔴 邮箱反查退化成用户名查 ⇒ **注册邮箱永远查不到**（按邮箱发一律「查无此人」，
    #    用户会以为平台不支持；实际上这条腿整条消失，且不报错）。
    ("NT6 邮箱不走反查（按邮箱发给注册用户一律失败）",
     "src/octoever/agent/tools.py",
     "            user = users.get_by_email(raw) if is_email else users.get(raw)",
     "            user = users.get(raw)",
     "tests/test_agent_notify.py::test_registered_email_is_resolved_to_the_user"),
]
