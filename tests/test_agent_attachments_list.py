"""会话附件的**可见性**读路径 —— 文件板块（`attachments.list_for_user`）。

设计稿：`docs/archive/agent-attachment-design.md` §4 D3 / §10。

🔴 本文件守的是一条**很容易被"顺手合并"掉的边界**：
`conversation_id`（**检索**作用域）与 `username`（**可见性**作用域）是**两个量**。
合并的表现有两个方向，都很安静：

- 松了：`(tenant, "")` 被当成"没有作用域" ⇒ 列出**别人**桶里的文件；
- 紧了：文件板块跟着某条对话走 ⇒ 用户在别处传过的文件**再也找不到**。

⚠️ **本文件刻意不调 `store()`**：`list_for_user` 是纯 DB 读，一行盘都不碰 ⇒
不需要 `sandbox` 夹具，也就**不可能**往仓库真实的 `data/` 里写东西
（那个目录还是未跟踪的，写进去没人看得出来）。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from octoever.agent import attachments as A
from octoever.models.agent_attachment import STATUS_FAILED, STATUS_READY

TENANT = "t-list"
USER = "u1"


def _cid() -> str:
    return uuid.uuid4().hex[:12]


def _seed(conv_id: str, *, name: str = "报告.pdf", ext: str = "pdf",
          user: str = USER, tenant: str = TENANT,
          created_at: datetime | None = None,
          status: str = STATUS_READY, kind: str = "full") -> str:
    """直接落一行 —— ⛔ 不经过 `store()`（它要落盘，而本文件一行盘都不该碰）。

    ⚠️ `created_at` 可指定：顺序类用例必须**自己钉死时间**，靠两次 `datetime.now()`
    之间的微秒差是撞运气（同微秒时排序会掉到 `id`，而 `id` 是随机 hex）。
    """
    from octoever.models.agent_attachment import AgentAttachment
    from octoever.models.base import get_meta_session

    att_id = uuid.uuid4().hex[:12]
    ts = created_at or datetime(2026, 1, 1, 10, 0, 0)
    session = get_meta_session()
    try:
        session.add(AgentAttachment(
            id=att_id, tenant_id=tenant, username=user, conversation_id=conv_id,
            filename=name, ext=ext, size_bytes=10, text_chars=100,
            kind=kind, status=status, error="",
            created_at=ts, updated_at=ts,
        ))
        session.commit()
    finally:
        session.close()
    return att_id


# ═══════════════════════════════════════════════════════════
#  一、跨会话、最新在前
# ═══════════════════════════════════════════════════════════

def test_lists_across_conversations_newest_first():
    """🔴 文件板块跨**全部**会话（否则它就不该叫"文件"），且最新在前。

    ⚠️ 顺序与 `load()` 的**上传先后刻意不同**：这一条给人看，那一条给注入用
    （注入必须逐轮稳定，否则前缀缓存整块作废）。
    变异：`.desc()` 改 `.asc()` ⇒ 本用例变红。
    """
    c1, c2 = _cid(), _cid()
    t0 = datetime(2026, 1, 1, 10, 0, 0)
    _seed(c1, name="旧的.md", ext="md", created_at=t0)
    _seed(c2, name="新的.md", ext="md", created_at=t0 + timedelta(minutes=5))

    out = A.list_for_user(TENANT, USER)
    assert out["ok"] is True
    assert [r["filename"] for r in out["attachments"]] == ["新的.md", "旧的.md"]
    assert {r["conversation_id"] for r in out["attachments"]} == {c1, c2}
    assert out["count"] == 2 and out["truncated"] is False


def test_keeps_failed_attachments():
    """🔴 不筛 `status`（同 `load()`）：筛掉 = 把"解析失败"显示成"用户没传"。"""
    _seed(_cid(), name="坏文件.md", status=STATUS_FAILED)
    out = A.list_for_user(TENANT, USER)
    assert out["count"] == 1 and out["attachments"][0]["status"] == STATUS_FAILED


# ═══════════════════════════════════════════════════════════
#  二、作用域：只看得见**我的**
# ═══════════════════════════════════════════════════════════

def test_scoped_to_me_across_both_dimensions():
    """🔴 同空间的**另一个用户**、以及**另一个空间**，一条都不能露出来。

    变异：去掉 `AgentAttachment.username == username` 那道过滤 ⇒ 本用例变红
    （界面表现是把别人传的文件列在你名下，而且**点得进去**）。
    """
    mine = _cid()
    _seed(mine, name="我的.md", ext="md")
    _seed(_cid(), name="同事的.md", ext="md", user="u2")          # 同空间、另一个用户
    _seed(_cid(), name="别空间的.md", ext="md", tenant="t-other")  # 另一个空间

    out = A.list_for_user(TENANT, USER)
    assert out["count"] == 1
    assert out["attachments"][0]["filename"] == "我的.md"
    assert out["attachments"][0]["conversation_id"] == mine


def test_fail_closed_without_full_scope():
    """🔴 空 `tenant_id` / 空 `username` **不是"没有作用域"**，是一个真实的桶。

    回落进去就是串号（同 `AgentMemoryStore`；与①「租户能力门控」的**缺键=开**
    方向相反，⛔ 不是笔误：那一条是功能开关，这一条是安全边界）。
    变异：`if not (tenant_id and username):` 改 `if False:` ⇒ 本用例变红。
    ⚠️ 红的是 `ok is False` 那半句 —— 空空间本来就查不出行，光断言"列表是空的"
    **在变异下照样绿**。
    """
    _seed(_cid())
    for kw in ({"tenant_id": "", "username": USER},
               {"tenant_id": TENANT, "username": ""},
               {"tenant_id": "", "username": ""}):
        out = A.list_for_user(**kw)
        assert out["attachments"] == []
        assert out["ok"] is False, f"作用域不完整却当成了一次成功的查询：{kw}"


# ═══════════════════════════════════════════════════════════
#  三、每条都带 `conversation_id` —— 否则列表里的文件**没有 URL 可点**
# ═══════════════════════════════════════════════════════════

def test_every_row_carries_the_conversation_id():
    """🔴 下载与单删两条端点都是**会话级**路径（`/attachments/{conv_id}/{id}`）。

    少了这个键，文件板块会渲染出一份**点不动**的文件 —— 而它看上去完全正常。
    变异：`{**_row_dict(r), "conversation_id": r.conversation_id}` 只留 `_row_dict(r)`
    ⇒ 本用例变红。
    """
    conv = _cid()
    _seed(conv, name="季度数据.md", ext="md")

    row = A.list_for_user(TENANT, USER)["attachments"][0]
    assert row["conversation_id"] == conv
    # 顺带钉住对照面的形状：`load()` 的返回里**没有**这个键
    # —— 会话是它的入参，不是它的返回值。两条路各答各的问题（§4 D3）。
    assert "conversation_id" not in A.AgentAttachmentStore(TENANT, USER, conv).load()[0]


# ═══════════════════════════════════════════════════════════
#  四、截断必须说出来
# ═══════════════════════════════════════════════════════════

def _three() -> None:
    base = datetime(2026, 1, 1, 10, 0, 0)
    for i in range(3):
        _seed(_cid(), name=f"{i}.md", ext="md",
              created_at=base + timedelta(minutes=i))


def test_truncation_is_reported():
    """🔴 静默截断的表现是「我明明有三个文件，列表里只有两个」，界面**毫无异常**。

    ⚠️ 留下的是**最新**的那两条（截断截的是尾巴），⛔ 不是随机的两条。
    变异：`.limit(limit + 1)` 改 `.limit(limit)` ⇒ 本用例变红。
    """
    _three()
    out = A.list_for_user(TENANT, USER, limit=2)
    assert out["count"] == 2 and out["limit"] == 2
    assert out["truncated"] is True
    assert [r["filename"] for r in out["attachments"]] == ["2.md", "1.md"]


def test_exactly_at_the_limit_is_not_truncated():
    """⚠️ 这条单拎出来，因为它钉的是 `>` 与 `>=` 那一格的差别。

    写反了的表现是：刚好装满额度时界面多挂一句「只显示最近 N 条」，
    而**后面根本没有更多文件** —— 一句没人会去质疑的假话。
    """
    base = datetime(2026, 1, 1, 10, 0, 0)
    for i in range(2):
        _seed(_cid(), name=f"{i}.md", ext="md",
              created_at=base + timedelta(minutes=i))
    out = A.list_for_user(TENANT, USER, limit=2)
    assert out["count"] == 2 and out["truncated"] is False


# ═══════════════════════════════════════════════════════════
#  五、读失败 ≠ 没有文件
# ═══════════════════════════════════════════════════════════

def test_db_failure_is_not_an_empty_list(monkeypatch):
    """🔴 合成一个空列表，界面就会说「你还没有文件」—— 那是句**假话**，
    用户据此以为自己传丢了（同族：注入那边把"解析失败"当成"没传"）。

    ⚠️ 空列表本身是对的（fail-quiet 不外抛），错的是**没有 `ok` 这一位**
    把这句假话说圆了。
    """
    import octoever.models.base as base

    def _boom():
        raise RuntimeError("meta db down")

    with monkeypatch.context() as m:
        m.setattr(base, "get_meta_session", _boom)
        out = A.list_for_user(TENANT, USER)

    assert out["attachments"] == []
    assert out["ok"] is False


# ═══════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_agent_attachments_list.py`）
# ═══════════════════════════════════════════════════════════
# 五条都打在**"合并两个作用域"或"静默"的那几处**：这一层的失败形态全都不报错，
# 只表现为"列表里多出一条不属于你的"或"少了一条你确实传过的"。

MUTATIONS = [
    ('L1 去掉 `username` 过滤 ⇒ 文件板块列出**同空间别人**传的文件，'
     '而且点得进去（下载/单删本来是会话级，跨用户就不该通）',
     "src/octoever/agent/attachments.py",
     "                AgentAttachment.tenant_id == tenant_id,\n"
     "                AgentAttachment.username == username,\n",
     "                AgentAttachment.tenant_id == tenant_id,\n",
     "tests/test_agent_attachments_list.py::test_scoped_to_me_across_both_dimensions"),

    ('L2 `.limit(limit + 1)` 改 `.limit(limit)` ⇒ 截断**永远报不出来**'
     '（多取的那一条正是判据），界面安静地少几个文件',
     "src/octoever/agent/attachments.py",
     "            .limit(limit + 1)",
     "            .limit(limit)  # 变异：不探下一条",
     "tests/test_agent_attachments_list.py::test_truncation_is_reported"),

    ('L3 行里不带 `conversation_id` ⇒ 文件板块渲染出一份**点不动**的文件，'
     '而它看上去完全正常（下载/单删都是会话级路径）',
     "src/octoever/agent/attachments.py",
     '        "attachments": [{**_row_dict(r), "conversation_id": r.conversation_id}',
     '        "attachments": [{**_row_dict(r)}',
     "tests/test_agent_attachments_list.py::test_every_row_carries_the_conversation_id"),

    ('L4 顺序翻正 ⇒ 文件板块把**最早**传的顶在最上面（顺序本身不报错，'
     '只是"刚传的文件找不到了"）',
     "src/octoever/agent/attachments.py",
     "            .order_by(AgentAttachment.created_at.desc(), AgentAttachment.id.desc())",
     "            .order_by(AgentAttachment.created_at.asc(), AgentAttachment.id.asc())",
     "tests/test_agent_attachments_list.py::test_lists_across_conversations_newest_first"),

    ('L5 作用域不完整时照样查 ⇒ 空 `username` 落进库里那个**真实的空串桶**，'
     '列出的东西不属于任何人（与①「缺键=开」方向相反，那条是功能开关）',
     "src/octoever/agent/attachments.py",
     "    if not (tenant_id and username):",
     "    if False:  # 变异：不判作用域",
     "tests/test_agent_attachments_list.py::test_fail_closed_without_full_scope"),
]
