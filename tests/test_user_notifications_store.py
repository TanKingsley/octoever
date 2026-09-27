"""站内通知收件箱的表 / 仓库层（`models/notifications.py` + `alerts/inbox.py`）。

本仓铁律：**没红的用例是空用例** —— 每条 docstring 里写明「变异」（改哪一处会让它红）。

四层里的最底层：这里只验「表与仓库」的性质，不碰 agent 的发射点（那在
`tests/test_agent_inbox_notice.py`）、也不碰 HTTP（那在 `tests/test_notifications_api.py`）。
"""

from __future__ import annotations

import pytest

from octoever.alerts.inbox import InboxItem, NotificationInbox, dedupe_key_of


def _item(owner: str = "alice", *, kind: str = "completed", task_id: str = "t1",
          ref_id: str = "", title: str = "任务已完成", body: str = "b",
          dedupe_key: str = "", tenant: str = "default") -> InboxItem:
    return InboxItem(
        tenant_id=tenant, owner=owner, kind=kind, task_id=task_id,
        title=title, body=body, ref_id=ref_id,
        dedupe_key=dedupe_key or dedupe_key_of(kind, task_id, ref_id),
    )


def _rows(*, owner: str = "alice", tenant: str = "default") -> list[dict]:
    return NotificationInbox(tenant, owner).list(page_size=200)["items"]


# ══ 幂等键 ══════════════════════════════════════════════════════

def test_terminal_key_is_the_task():
    """同一任务的终局重放 ⇒ 库里只有 1 行，第二次返回 False。

    变异：去掉 `add()` 里 `except IntegrityError` 的捕获（或把 `dedupe_key` 写成
    随机值）⇒ 出 2 行 ⇒ 本条红。
    """
    box = NotificationInbox("default", "alice")
    assert box.add(_item()) is True
    assert box.add(_item()) is False          # 重放
    assert len(_rows()) == 1


def test_two_approval_requests_make_two_rows():
    """同一任务的**两次**人工确认 ⇒ 必须出 2 行。

    这是本批最容易写错的一条：`loop._stop_for_approval` 的 docstring 明写「拒绝后模型
    若再发起同一次调用，会再撞一次闸门生成一条新的待决行」⇒ 用 `task_id` 去重会把
    第 2 次请求**整个吃掉**（用户永远看不到第二次要点头的事）。

    变异：`dedupe_key_of` 里把 `waiting_human` 那支也返回 `terminal:<task_id>`
    （即只取 task_id）⇒ 只出 1 行 ⇒ 本条红。
    """
    box = NotificationInbox("default", "alice")
    assert box.add(_item(kind="waiting_human", task_id="t1", ref_id="d1")) is True
    assert box.add(_item(kind="waiting_human", task_id="t1", ref_id="d2")) is True
    assert len(_rows()) == 2


def test_the_same_approval_replayed_makes_one_row():
    """**同一次**确认的重放 ⇒ 1 行（与上一条成对：键要含 decision，但不能不含）。

    变异：`dedupe_key_of` 里给 `approval` 支也拌一个随机串 ⇒ 出 2 行 ⇒ 本条红。
    """
    box = NotificationInbox("default", "alice")
    box.add(_item(kind="waiting_human", task_id="t1", ref_id="d1"))
    box.add(_item(kind="waiting_human", task_id="t1", ref_id="d1"))
    assert len(_rows()) == 1


def test_dedupe_key_prefixes_are_distinct():
    """两条键的**形态**断言（钉住前缀，防止将来有人为了「统一」把它们合并）。

    变异：两类都返回 `f"{task_id}"` ⇒ 两者相等 ⇒ 本条红。
    """
    a = dedupe_key_of("completed", "t1", "")
    b = dedupe_key_of("waiting_human", "t1", "d1")
    assert a != b
    assert a == "terminal:t1"
    assert b == "approval:d1"


def test_uniqueness_is_enforced_by_the_database():
    """唯一约束必须在**库**里真的生效，不能只信模型上的声明。

    照 `tests/test_alembic_api_keys_migration.py` 的同款判据：裸 SQL 插第二行同键
    ⇒ 被库拒。（先单独 commit 第一行 —— 否则一个回滚把两行都抹掉，测不出行数。）

    变异：模型上去掉 `UniqueConstraint`（或 `dedupe_key` 改成可空，
    MySQL 唯一索引里 NULL 互不相等）⇒ 裸插成功 ⇒ 本条红。
    """
    from sqlalchemy.exc import IntegrityError

    from octoever.models.base import get_meta_session
    from octoever.models.notifications import UserNotification as Model

    session = get_meta_session()
    try:
        for pk in ("row000000001", "row000000002"):
            session.add(Model(id=pk, tenant_id="default", owner_user_id="alice",
                              kind="completed", task_id="t1", ref_id="",
                              title="x", body="", dedupe_key="terminal:t1",
                              read_at=None, created_at=None))
            session.commit()
        pytest.fail("同键第二行竟然插进去了 —— 唯一约束没生效")
    except IntegrityError:
        session.rollback()
    finally:
        session.close()


# ══ 作用域 ══════════════════════════════════════════════════════

def test_empty_owner_is_refused():
    """空 owner 在**构造层**就被拒（本表不存在租户级行）。

    变异：删掉 `NotificationInbox.__init__` 里那句 `raise ValueError` ⇒ 不抛 ⇒ 本条红。
    """
    with pytest.raises(ValueError):
        NotificationInbox("default", "")


def test_scope_filters_by_both_tenant_and_owner():
    """邻居租户 / 邻居用户的行都读不到。

    变异：`_scoped` 里去掉 `owner_user_id` 那一个条件 ⇒ alice 读到 bob 的行 ⇒ 本条红；
    去掉 `tenant_id` ⇒ 读到别的租户 ⇒ 本条红。
    """
    NotificationInbox("default", "alice").add(_item(owner="alice", task_id="ta"))
    NotificationInbox("default", "bob").add(_item(owner="bob", task_id="tb"))
    NotificationInbox("other", "alice").add(_item(owner="alice", task_id="tc", tenant="other"))

    assert [r["task_id"] for r in _rows(owner="alice")] == ["ta"]
    assert [r["task_id"] for r in _rows(owner="alice", tenant="other")] == ["tc"]


def test_a_mismatched_envelope_is_refused():
    """信封的 (租户, owner) 与收件箱不符 ⇒ **拒写**（返回 False），行不落库。

    这是「读侧一个作用域、写侧另一个作用域」那道漂移的闸：不加它，一个 owner 写错的
    信封会**静默落进别人的收件箱**（越权写，收发双方都看不到异常）。

    变异：删掉 `add()` 里那句作用域比对 ⇒ 返回 True 且 bob 多一行 ⇒ 本条红。
    """
    bob_before = len(_rows(owner="bob"))
    assert NotificationInbox("default", "alice").add(_item(owner="bob", task_id="tb")) is False
    assert len(_rows(owner="bob")) == bob_before
    assert _rows(owner="alice") == []


def test_mark_read_cannot_touch_another_users_row():
    """拿别人的 id 去标已读 ⇒ `updated == 0`，对方的行仍未读。

    变异：`_mark` 里不经过 `_scoped`（直接 `query(Model).filter(Model.id.in_(ids))`）
    ⇒ updated 变 1 ⇒ 本条红。**这是越权写**，比越权读更严重。
    """
    NotificationInbox("default", "bob").add(_item(owner="bob", task_id="tb"))
    bob_row = _rows(owner="bob")[0]

    assert NotificationInbox("default", "alice").mark_read([bob_row["id"]]) == 0
    assert _rows(owner="bob")[0]["read_at"] is None


# ══ 未读 ════════════════════════════════════════════════════════

def test_unread_count_and_mark_read():
    """未读数只数本人未读；标已读之后降下来。

    变异：`unread_count` 去掉 `read_at.is_(None)` 过滤 ⇒ 恒等于总数 ⇒ 本条红。
    """
    box = NotificationInbox("default", "alice")
    box.add(_item(task_id="t1"))
    box.add(_item(task_id="t2"))
    assert box.unread_count() == 2

    box.mark_read([_rows()[0]["id"]])
    assert box.unread_count() == 1


def test_mark_all_read_only_touches_mine():
    """`read-all` 只碰本人的行。

    变异：`_mark` 的 `ids is None` 分支不过 `_scoped` ⇒ 把别人的也标了 ⇒ 本条红。
    """
    NotificationInbox("default", "alice").add(_item(owner="alice", task_id="ta"))
    NotificationInbox("default", "bob").add(_item(owner="bob", task_id="tb"))

    assert NotificationInbox("default", "alice").mark_all_read() == 1
    assert _rows(owner="bob")[0]["read_at"] is None


def test_mark_read_is_idempotent():
    """重复标已读不再计一次（只改 `read_at IS NULL` 的行）。

    变异：`_mark` 去掉 `read_at.is_(None)` 过滤 ⇒ 第二次也返回 1 ⇒ 本条红。
    """
    box = NotificationInbox("default", "alice")
    box.add(_item())
    rid = _rows()[0]["id"]
    assert box.mark_read([rid]) == 1
    assert box.mark_read([rid]) == 0


def test_empty_ids_list_marks_nothing():
    """空 id 列表 ⇒ 0 行（⛔ 绝不能退化成「全部已读」）。

    变异：`_mark` 里把 `if not ids: return 0` 删掉（于是 `Model.id.in_([])` 落进
    「不过滤」的分支）⇒ 全部已读 ⇒ 本条红。
    """
    box = NotificationInbox("default", "alice")
    box.add(_item(task_id="t1"))
    box.add(_item(task_id="t2"))
    assert box.mark_read([]) == 0
    assert box.unread_count() == 2


# ══ 保留上限 ════════════════════════════════════════════════════

def test_retention_keeps_the_newest_n():
    """塞到上限之上 ⇒ 恰好留 200 条，**最老的那条不在**。

    变异：去掉 `add()` 里的 `self._trim()` ⇒ 201 行 ⇒ 本条红。
    """
    from octoever.alerts.inbox import _RETENTION

    box = NotificationInbox("default", "alice")
    for i in range(_RETENTION + 1):
        box.add(_item(task_id=f"t{i}", title=f"第{i}条"))

    items = box.list(page_size=500)["items"]
    assert len(items) == _RETENTION
    assert box.list(page_size=500)["total"] == _RETENTION
    assert "第0条" not in [r["title"] for r in items]


def test_a_failed_trim_does_not_lose_the_row(monkeypatch):
    """裁剪抛异常 ⇒ **那一行仍在**，且 `add()` 不抛。

    🔴 这是「两段事务、插入先 commit」那条硬要求的判据。之所以重要：同一事务的话，
    裁剪的一次失败会把那一行通知一起回滚掉 —— 用户看不见的原因是一个与他无关的删除失败。

    变异：把 `_trim()` 挪回插入那个 session/事务里（或去掉 `add()` 里包着
    `self._trim()` 的 try）⇒ 抛出来 / 行没了 ⇒ 本条红。
    """
    box = NotificationInbox("default", "alice")

    def _boom(self):
        raise RuntimeError("裁剪炸了")

    monkeypatch.setattr(NotificationInbox, "_trim", _boom)
    assert box.add(_item()) is True          # 不抛
    monkeypatch.undo()
    assert len(_rows()) == 1                 # 行还在


def test_retention_is_per_user_and_per_tenant():
    """裁剪只在本 (租户, 用户) 桶内收口 —— 不会把别人的行裁掉。

    变异：`_trim` 里不过 `_scoped`（直接按 created_at 全表裁）⇒ 把 bob 的行也删了 ⇒ 本条红。
    """
    from octoever.alerts.inbox import _RETENTION

    NotificationInbox("default", "bob").add(_item(owner="bob", task_id="bob1"))
    box = NotificationInbox("default", "alice")
    for i in range(_RETENTION + 5):
        box.add(_item(task_id=f"t{i}"))

    assert len(_rows(owner="alice")) == _RETENTION
    assert len(_rows(owner="bob")) == 1


# ══ 读出面的投影 ════════════════════════════════════════════════

def test_list_envelope_and_unread_filter():
    """信封键齐全；`unread_only` 只回未读。

    变异：`list` 的 `unread_only` 分支不过滤 ⇒ 未读数与总数相等 ⇒ 本条红。
    """
    box = NotificationInbox("default", "alice")
    box.add(_item(task_id="t1"))
    box.add(_item(task_id="t2"))
    box.mark_read([_rows()[0]["id"]])

    full = box.list(page_size=10)
    assert set(full) == {"items", "total", "page", "page_size"}
    assert full["total"] == 2

    only = box.list(page_size=10, unread_only=True)
    assert only["total"] == 1


def test_list_paginates():
    """翻页真的换了一批（`offset` 生效）。

    变异：`list` 里忽略 `(page - 1) * page_size` ⇒ 第二页与第一页相同 ⇒ 本条红。
    """
    box = NotificationInbox("default", "alice")
    for i in range(5):
        box.add(_item(task_id=f"t{i}"))

    p1 = box.list(page=1, page_size=2)["items"]
    p2 = box.list(page=2, page_size=2)["items"]
    assert len(p1) == 2 and len(p2) == 2
    assert {r["id"] for r in p1} & {r["id"] for r in p2} == set()


def test_row_projection_hides_scope_and_dedupe():
    """单行载荷**不回吐** `dedupe_key` / `tenant_id` / `owner_user_id`。

    变异：`_row_to_dict` 改成 `{c.name: ... for c in row.__table__.columns}` ⇒ 泄漏 ⇒ 本条红。
    """
    box = NotificationInbox("default", "alice")
    box.add(_item())
    row = _rows()[0]
    assert set(row) == {"id", "kind", "task_id", "ref_id", "title", "body",
                        "read_at", "created_at"}
    assert row["read_at"] is None          # NULL = 未读


def test_ref_id_carries_the_decision_id():
    """`waiting_human` 行的 `ref_id` 必须真的落库（将来要在抽屉里直接批准/拒绝靠它）。

    变异：`add()` 里把 `ref_id=item.ref_id` 写成 `""` ⇒ 本条红。
    """
    box = NotificationInbox("default", "alice")
    box.add(_item(kind="waiting_human", task_id="t1", ref_id="dec000000001"))
    row = _rows()[0]
    assert row["kind"] == "waiting_human"
    assert row["ref_id"] == "dec000000001"
