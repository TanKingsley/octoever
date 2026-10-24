"""会话附件的存储与三条生命周期（A1b，`agent/attachments.py`）。

设计稿：`docs/archive/agent-attachment-design.md` §5（落点）/ §6（存储与生命周期）/ §8（安全）。

🔴 本文件守的是**两件会静默出错的事**：

1. **路径**：`filename` 绝不参与磁盘路径、目录绝**不**落 `data/{tenant}/files/`
   （那里每天被 `background.run_file_cleanup` 按 7 天无差别 `unlink`）；
2. **作用域**：`(tenant, username, conversation_id)` 三个维度缺一不可 ——
   少一个就是"把一份隐私文件喂进别的会话/别人的提示词"。

⚠️ **本文件的 `data/` 根一律重定向到 `tmp_path`**（`sandbox` 夹具把 `attachments.settings`
换成一个只有 `project_root` 的桩）：⛔ 绝不能让用例往仓库真实的 `data/` 里写东西 ——
那个目录里还躺着平台自己的文件，而且它是**未跟踪**的，写进去没人看得出来。

⚠️ 三条级联各自测一遍，因为它们是**三个调用点**（删对话 / 空间注销 / TTL），
其中一个漏掉不会让另外两条变红。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from octoever.agent import attachments as A
from octoever.models.agent_attachment import STATUS_FAILED, STATUS_READY

TENANT = "t-att"
USER = "u1"


# ═══════════════════════════════════════════════════════════
#  夹具 / 辅助
# ═══════════════════════════════════════════════════════════

@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """把 `data/` 根改到 `tmp_path`。返回那个根，方便断言"外面什么都没写"。"""
    monkeypatch.setattr(A, "settings", SimpleNamespace(project_root=tmp_path))
    return tmp_path


def _cid() -> str:
    return uuid.uuid4().hex[:12]


def _store(conv_id: str, *, user: str = USER, tenant: str = TENANT) -> A.AgentAttachmentStore:
    return A.AgentAttachmentStore(tenant, user, conv_id)


def _rows(**kw) -> int:
    """直接查表数行 —— ⛔ 不经过被测代码自己的读路径（那会把"读也坏了"一起掩盖）。"""
    from octoever.models.agent_attachment import AgentAttachment
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        q = session.query(AgentAttachment)
        for k, v in kw.items():
            q = q.filter(getattr(AgentAttachment, k) == v)
        return q.count()
    finally:
        session.close()


def _put(conv_id: str, *, name: str = "报告.pdf", ext: str = "pdf",
         user: str = USER, tenant: str = TENANT, data: bytes = b"%PDF-1.4 hello",
         kind: str = "full", text_chars: int = 1234,
         status: str = STATUS_READY, error: str = "") -> tuple[A.AgentAttachmentStore, str]:
    st = A.AgentAttachmentStore(tenant, user, conv_id)
    att_id = st.store(data=data, filename=name, ext=ext, kind=kind,
                      text_chars=text_chars, status=status, error=error)
    assert att_id, "夹具自己就没存进去"
    return st, att_id


# ═══════════════════════════════════════════════════════════
#  1. 落盘 + 落表 + 读回
# ═══════════════════════════════════════════════════════════

def test_store_then_load_roundtrip(sandbox):
    conv = _cid()
    st, att_id = _put(conv, text_chars=4321)

    disk = st.path_of(att_id, "pdf")
    assert disk is not None and disk.exists(), "落盘那一步没做"
    assert disk.read_bytes() == b"%PDF-1.4 hello"
    # 🔴 磁盘名是**服务端 id**，⛔ 不是用户给的文件名
    assert disk.name == f"{att_id}.pdf"

    got = st.load()
    assert len(got) == 1
    row = got[0]
    assert row["id"] == att_id
    assert row["filename"] == "报告.pdf"
    assert row["ext"] == "pdf"
    assert row["size_bytes"] == len(b"%PDF-1.4 hello")
    # 🔴 `text_chars` 是**解析后字符数**（4321），⛔ 不是 len(data)（14）——
    #    这是 §3 分界线的唯一单位，混成字节数就是那条"单位错"的老坑。
    assert row["text_chars"] == 4321
    assert row["kind"] == "full" and row["status"] == STATUS_READY


def test_load_keeps_failed_attachments(sandbox):
    """🔴 `failed` 也必须读得到 —— 注入方要靠它如实告诉模型"这份没解析出来"。

    变异：在 `load()` 里加 `status == STATUS_READY` ⇒ 本用例变红。
    """
    conv = _cid()
    st, _ = _put(conv, status=STATUS_FAILED, error="不支持的类型", kind="")
    got = st.load()
    assert len(got) == 1 and got[0]["status"] == STATUS_FAILED
    assert got[0]["error"] == "不支持的类型"


def _seed_conv(created_ago: float, updated_ago: float) -> str:
    """落一条会话行，两个时间列**分别**给 —— TTL 只看 `updated_at`（见下面那条用例）。"""
    from octoever.models.agent import AgentConversation
    from octoever.models.base import get_meta_session

    cid = _cid()
    session = get_meta_session()
    try:
        session.add(AgentConversation(
            id=cid, tenant_id=TENANT, username=USER, title="t", seq=1,
            created_at=datetime.now() - timedelta(days=created_ago),  # noqa: DTZ005
            updated_at=datetime.now() - timedelta(days=updated_ago),  # noqa: DTZ005
        ))
        session.commit()
    finally:
        session.close()
    return cid


def _seed_rows(conv_id: str, rows: list[tuple[str, int]]) -> None:
    """直接落行（`rows` = `[(id, 相对当前时间的秒偏移)]`）。

    ⚠️ 绕开 `store()` 是**刻意的**：`created_at` 是**秒级**的，连调三次 `store()`
    可能跨秒、也可能同秒，测出来的顺序**随运气**（第一版就是这么红的）。
    要测 ORDER BY 就得自己把时间摆好。
    """
    from octoever.models.agent_attachment import AgentAttachment
    from octoever.models.base import get_meta_session

    now = datetime.now()  # noqa: DTZ005 —— 列是 naive DateTime，同全仓
    session = get_meta_session()
    try:
        for att_id, offset in rows:
            ts = now + timedelta(seconds=offset)
            session.add(AgentAttachment(
                id=att_id, tenant_id=TENANT, username=USER, conversation_id=conv_id,
                filename=f"{att_id}.txt", ext="txt", size_bytes=1, text_chars=1,
                kind="full", status=STATUS_READY, error="",
                created_at=ts, updated_at=ts))
        session.commit()
    finally:
        session.close()


def test_load_orders_by_upload_time_then_id(sandbox):
    """按上传先后排；`created_at` 是**秒级**，所以同一秒的两条只能靠 `id` 兜底。

    变异：`load()` 里 `order_by` 去掉 `created_at` ⇒ 会按 id 排（本用例第 1、3 条换位）；
    去掉 `id` ⇒ 同一秒那两条的顺序交给数据库，不再确定。
    """
    conv = _cid()
    _seed_rows(conv, [("cccccccccccc", 0), ("bbbbbbbbbbbb", 0), ("aaaaaaaaaaaa", 1)])

    assert [r["id"] for r in _store(conv).load()] == [
        "bbbbbbbbbbbb", "cccccccccccc",  # 同一秒 ⇒ 按 id
        "aaaaaaaaaaaa",                  # 晚一秒 ⇒ 在后
    ]


# ═══════════════════════════════════════════════════════════
#  2. 作用域：三个维度缺一不可（fail-closed）
# ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("tenant,user,conv", [
    ("", USER, "c0ffee"),
    (TENANT, "", "c0ffee"),
    (TENANT, USER, ""),
])
def test_write_is_fail_closed_without_full_scope(sandbox, tenant, user, conv):
    """🔴 空 `username` 不是"没有作用域"而是一个**共享桶**（同记忆那条红线）。

    变异：把 `_scoped` 里任意一项去掉 ⇒ 本用例变红。
    """
    st = A.AgentAttachmentStore(tenant, user, conv)
    assert st.store(data=b"x", filename="a.txt", ext="txt", kind="full") is None
    assert st.load() == []
    # 空 tenant 的那一路也要查一下：写进去的话它落的正是 `tenant_id = ""` 这个共享桶
    assert _rows(tenant_id=tenant) == 0


def test_another_user_cannot_see_or_delete_mine(sandbox):
    """🔴 同一个空间、同一条会话里，B 看不到也删不掉 A 的附件（§8 S4）。

    变异：`_att_query` 里去掉 `username` 那一行 ⇒ 本用例变红。
    """
    conv = _cid()
    st_a, att_id = _put(conv)
    st_b = _store(conv, user="u2")

    assert st_b.load() == [], "B 读到了 A 的附件"
    assert st_b.delete(att_id) is False, "B 删掉了 A 的附件"
    assert st_a.load()[0]["id"] == att_id
    assert st_a.path_of(att_id, "pdf").exists()


def test_another_conversation_cannot_see_mine(sandbox):
    """🔴 **检索作用域**（会话级）—— 与"可见性"是两个量（§4 D3），⛔ 别合并。

    变异：`_att_query` 里去掉 `conversation_id` ⇒ 本用例变红。
    """
    conv1, conv2 = _cid(), _cid()
    _put(conv1)
    assert _store(conv2).load() == []


# ═══════════════════════════════════════════════════════════
#  3. 路径安全
# ═══════════════════════════════════════════════════════════

def test_uploaded_filename_never_reaches_the_disk_path(sandbox):
    """🔴 用户给的名字可以含 `../` —— 磁盘名一律用服务端 id。

    变异：`store()` 里把 `disk` 换成 `conv_dir / filename` ⇒ 本用例变红。
    """
    conv = _cid()
    st, att_id = _put(conv, name="../../../../tmp/pwned.txt", ext="txt")

    disk = st.path_of(att_id, "txt")
    assert disk.parent == A._conversation_dir(TENANT, conv)
    assert "pwned" not in disk.name
    # 真的没在会话目录外面留下东西
    outside = [p for p in (sandbox / "data").rglob("pwned*")]
    assert outside == []
    assert st.load()[0]["filename"] == "../../../../tmp/pwned.txt"  # 展示用的是原名


def test_a_tenant_id_with_a_separator_is_refused(sandbox):
    """🔴 空间 id 是用户可自定义的短串 —— 带分隔符时一律不动手（⛔ 不报错也不越界）。

    变异：`_path_safe` 里去掉 `"/"` 那一项 ⇒ 本用例变红。
    """
    assert A._conversation_dir("a/b", "c") is None
    assert A._conversation_dir("..", "c") is None
    assert A.purge_tenant("a/b") == 0
    assert A.purge_for_conversations("../..", ["c"]) == 0


# ═══════════════════════════════════════════════════════════
#  4. 落盘/落表的**顺序**：失败方向不对称
# ═══════════════════════════════════════════════════════════

def test_a_failed_insert_does_not_leave_a_file_behind(sandbox, monkeypatch):
    """🔴 「先落盘、后落表」⇒ 落表失败必须**回收**刚写的文件。

    反过来的形状（表在、文件不在）是用户可见的下载 404；垃圾文件只是占磁盘。
    变异：删掉 `store()` 里 `disk.unlink(...)` 那一句 ⇒ 本用例变红。
    """
    conv = _cid()
    from octoever.models import base

    def _boom():
        raise RuntimeError("insert 挂了")

    monkeypatch.setattr(base, "get_meta_session", _boom)
    st = _store(conv)
    assert st.store(data=b"x", filename="a.txt", ext="txt", kind="full") is None

    d = A._conversation_dir(TENANT, conv)
    assert not d.exists() or list(d.iterdir()) == [], f"落表失败却留下了文件：{list(d.iterdir())}"


def test_files_survive_when_the_row_delete_fails(sandbox, monkeypatch):
    """🔴 三条级联一律「先表、后文件」⇒ 表没删成时**一个字都不动文件**。

    反过来就是"界面显示已就绪、点下载 404"。
    变异：`purge_for_conversations` 里把 `if rows is None: return 0` 删掉 ⇒ 本用例变红。
    """
    conv = _cid()
    _put(conv)  # ⚠️ 返回值丢弃：本用例要的是"表没删成"那一支，不是 id
    d = A._conversation_dir(TENANT, conv)

    monkeypatch.setattr(A, "_delete_rows", lambda tenant, ids: None)  # 模拟删除失败
    assert A.purge_for_conversations(TENANT, [conv]) == 0

    assert d.exists(), "表没删成却把目录删了"
    assert _rows(tenant_id=TENANT, conversation_id=conv) == 1


# ═══════════════════════════════════════════════════════════
#  5. 单删（文件板块的删除按钮）
# ═══════════════════════════════════════════════════════════

def test_delete_removes_row_and_file(sandbox):
    conv = _cid()
    st, att_id = _put(conv)
    disk = st.path_of(att_id, "pdf")

    assert st.delete(att_id) is True
    assert st.load() == []
    assert not disk.exists()
    assert st.delete(att_id) is False, "第二次删应该是 no-op"


def test_delete_takes_the_parsed_sidecar_too(sandbox):
    """🔴🔴 删一份附件必须**两份文件一起删**（原字节 + `{id}.parsed.txt`）。

    变异：把 `delete()` 里那句 `targets = (disk, self.text_path_of(...))` 改回
    只删 `disk` ⇒ 本用例变红。

    🔴🔴 为什么这条是**安全**问题而不是磁盘卫生：旁挂那份是**这份文档的全文纯文本**。
    只删原字节的话，用户删掉一份敏感 PDF 之后**字节没了、文本还留在盘上** ——
    而界面两处（对话屏 chip 的 `title`、文件板块那一行的删除按钮）都写着
    「文件与解析产物一起删掉」，**两处都在说假话**，且没有任何入口能再删掉它
    （表里的行已经没了，`load()` 列不出来 ⇒ 界面上这份文件**看起来已经消失**）。
    ⚠️ 这不是假设：现场实测过 `data/default/agent_attach/{conv}/` 里躺着
    7 个 `.parsed.txt` 而表里 0 行。"""
    conv = _cid()
    st = _store(conv)
    att_id = st.store(data=b"raw bytes", filename="敏感.pdf", ext="pdf",
                      kind=A.KIND_FULL, text_chars=6, text="这份文档的全文正文")
    assert att_id
    raw, parsed = st.path_of(att_id, "pdf"), st.text_path_of(att_id)
    assert raw.exists() and parsed.exists(), "夹具自己就没铺好两份文件"

    assert st.delete(att_id) is True
    assert not raw.exists(), "原字节还在"
    assert not parsed.exists(), "🔴 解析产物还在（全文正文留在了盘上）"


# ═══════════════════════════════════════════════════════════
#  6. 级联一：删对话
# ═══════════════════════════════════════════════════════════

def test_deleting_a_conversation_takes_its_attachments(sandbox):
    """🔴 级联挂在 **store**（不是路由）—— 入口不止一个。

    变异：删掉 `conversation_store.delete()` 末尾的 `self._purge_attachments(conv_id)`
    ⇒ 本用例变红。
    """
    from octoever.agent.conversation_store import AgentConversationStore

    conv = AgentConversationStore(TENANT, USER).create("标题")
    _put(conv)
    d = A._conversation_dir(TENANT, conv)
    assert d.exists()

    assert AgentConversationStore(TENANT, USER).delete(conv) == 0  # 没有轮次

    assert _rows(tenant_id=TENANT, conversation_id=conv) == 0, "行还在"
    assert not d.exists(), "目录还在"


def test_deleting_someone_elses_conversation_touches_nothing(sandbox):
    """删别人的会话 ⇒ 404，**连带动作也不该发生**。"""
    from octoever.agent.conversation_store import AgentConversationStore

    conv = AgentConversationStore(TENANT, USER).create("标题")
    _put(conv)

    assert AgentConversationStore(TENANT, "u2").delete(conv) is None
    assert _rows(tenant_id=TENANT, conversation_id=conv) == 1


# ═══════════════════════════════════════════════════════════
#  7. 级联二：空间注销
# ═══════════════════════════════════════════════════════════

def test_purging_a_tenant_takes_only_that_tenant(sandbox):
    """🔴 空间注销级联 —— ⛔ 不筛 username、⛔ 不筛 conversation_id（整个空间都没了）。

    变异：`purge_tenant` 里给 `_delete_rows` 传上 `conversation_ids` ⇒ 本用例变红。
    """
    other = "t-other"
    c1, c2 = _cid(), _cid()
    _put(c1)
    _put(c2, user="u2")             # 同空间、**另一个用户**
    _put(_cid(), tenant=other)      # 另一个空间

    assert A.purge_tenant(TENANT) == 2

    assert _rows(tenant_id=TENANT) == 0
    assert _rows(tenant_id=other) == 1, "误伤了别的空间"
    assert not A._tenant_dir(TENANT).exists()
    assert A._tenant_dir(other).exists()


# ═══════════════════════════════════════════════════════════
#  7.5 C 期：三条删除路径**同时**要清掉向量那片（§6.2 第 3 条）
#
#  ⚠️ 上面三节守的是"行 / 文件"，这一节守的是**第三个副本**（向量集合）。
#  它是最容易漏的一个：漏了**没有任何红灯** —— `recall()` 的交集只认表里活着的 id，
#  所以残留向量**召不回**，界面与答案都看不出区别，只是白占磁盘 + 下次重建白算一遍。
#
#  🔴 三条路径**共用** `attachments._purge_vectors`，所以下面三条用例各测一次
#  —— 共用实现不代表共用调用点（漏掉一个调用点不会让另外两条变红）。
# ═══════════════════════════════════════════════════════════

@pytest.fixture
def vector_purges(monkeypatch):
    """记录 `attachment_index` 收到的清除请求（⛔ 本组用例不真连 Chroma）。

    ⚠️ 打的是 `attachment_index` 这个**模块对象**上的属性 —— `_purge_vectors` 里是
    `from . import attachment_index as ai; ai.purge(...)` ⇒ 模块属性访问，
    patch 打得进来（⛔ 若那里写成了 `from .attachment_index import purge`，
    就是个**已绑定的旧函数**，这里怎么打都没用，用例会静默变成空跑）。
    """
    from octoever.agent import attachment_index as ai

    calls: list[tuple] = []
    monkeypatch.setattr(ai, "purge",
                        lambda t, **kw: (calls.append(("purge", t, kw)), True)[1])
    monkeypatch.setattr(ai, "purge_tenant",
                        lambda t: (calls.append(("purge_tenant", t)), True)[1])
    return calls


def test_deleting_one_attachment_also_drops_its_vectors(sandbox, vector_purges):
    """🔴 **先表后集合**：清向量的那一刻，表里那一行**必须已经没了**。

    反过来（先清向量、表删失败）⇒ 留下的是**能召回的真数据**，那是串数据；
    表删了、向量没清 ⇒ 只是召不回的幽灵（占点磁盘）。两个方向不对称，次序不能反。
    """
    conv = _cid()
    st, att_id = _put(conv)

    assert st.delete(att_id) is True

    assert vector_purges, "行和文件都删了，向量那片没清"
    kind, tenant, kw = vector_purges[0]
    assert kind == "purge" and tenant == TENANT
    assert kw == {"username": USER, "conversation_id": conv, "attachment_id": att_id}


# ── 清空**一条对话**的全部（附件条上那颗「清空」）────────────────────────
#
# 🔴 它是 `delete()` 的**批量兄弟**、同属"用户动作"那一个范围 —— ⛔ 不是第四条级联：
# 调用前提是**对话还活着**，作用域照旧 `(tenant, username, conversation_id)`。

def test_clear_all_takes_every_row_and_the_whole_directory(sandbox):
    """🔴 清空 = **行 + 整个目录**，⛔ 不是逐行 `unlink`。

    判据是那具**孤儿**：目录里放一份"没有行"的 `*.parsed.txt` —— 正是单删漏删
    那阵子留下的形状（现场实测过：`data/default/agent_attach/{conv}/` 里躺着 7 个，
    表里 0 行）。实现改成逐行 unlink 的话它会**原封不动留着**，而它是某份文件的**全文本**。
    """
    conv = _cid()
    st, _ = _put(conv, name="a.md", ext="md")
    _put(conv, name="b.md", ext="md")
    d = A._conversation_dir(TENANT, conv)
    (d / "deadbeefcafe.parsed.txt").write_text("没有行的孤儿", encoding="utf-8")

    assert st.delete_all() == 2

    assert _rows(tenant_id=TENANT, conversation_id=conv) == 0, "行还在"
    assert not d.exists(), "目录还在（要么 rmtree 没跑，要么被写成了逐行 unlink）"


def test_clearing_an_empty_conversation_is_zero_not_a_failure(sandbox):
    """🔴 `0` = 删了、但没有行；`None` = **没删成**。两个值必须分开。

    合成一个 `0` 的话，端点会把"清空失败"回成 `{"deleted": 0}` ⇒
    界面说「已清空 0 份」，而用户看着空列表以为成了，**刷新一下文件全回来**。
    """
    assert _store(_cid()).delete_all() == 0


def test_clear_all_drops_the_conversations_vectors_without_an_id(sandbox, vector_purges):
    """🔴 而且 ⛔ **不带 `attachment_id`** —— 这条动作的对象是**整个会话**。

    带了的话只剩最后一份的向量被清掉，其余全成召不回的幽灵：
    `recall()` 的交集只认表里活着的 id ⇒ 它们召不回、**看着一切正常**。
    """
    conv = _cid()
    st, _ = _put(conv)

    assert st.delete_all() == 1

    assert vector_purges, "行删了，向量那片一个字都没清"
    kind, tenant, kw = vector_purges[0]
    assert kind == "purge" and tenant == TENANT
    assert kw == {"username": USER, "conversation_id": conv, "attachment_id": ""}


def test_clear_all_stays_inside_one_conversation_and_one_user(sandbox):
    """🔴 作用域还是**三个维度**：别的会话、同会话里别人传的，都得活着。

    少一维的表现是"我把这次对话的文件清了，顺手把**他**的文件也删了"，
    而界面上没有任何异常（同 `test_another_user_cannot_see_or_delete_mine` 守的那条）。
    """
    mine, theirs = _cid(), _cid()
    _put(mine)
    _put(mine)
    _put(theirs)
    _put(mine, user="u2", name="别人的.md", ext="md")

    assert _store(mine).delete_all() == 2

    assert _rows(tenant_id=TENANT, conversation_id=mine) == 1, "把同会话里别人的那份也删了"
    assert _rows(tenant_id=TENANT, conversation_id=theirs) == 1, "误伤了别的会话"


def test_a_failed_clear_touches_no_files(sandbox, monkeypatch):
    """🔴🔴 表没删成 ⇒ **一个字都不动文件**（同三条级联的不对称推理）。

    反过来会让"行说已就绪、文件已不在"变成用户可见的**下载 404**。
    返回 `None` 是为了让端点回 **500** —— ⛔ 不是假装清了 0 份。
    """
    conv = _cid()
    st, att_id = _put(conv)
    disk = st.path_of(att_id, "pdf")   # ⚠️ 跟 `_put` 的默认 `ext` 一致（不是 "md"）
    assert disk is not None and disk.exists()

    class _Boom:
        def all(self):  # noqa: D102 —— 只为了在 `_att_query(...).all()` 那一刻炸
            raise RuntimeError("数据库没了")

    monkeypatch.setattr(A.AgentAttachmentStore, "_att_query", lambda self, s: _Boom())
    assert st.delete_all() is None
    assert disk.exists(), "删表失败了，文件却没了"
    assert _rows(tenant_id=TENANT, conversation_id=conv) == 1


def test_the_row_is_already_gone_when_the_vectors_are_purged(sandbox, monkeypatch):
    """🔴 次序判据 —— 读数**发生在清除调用的那一刻**（不是在用例末尾回看）。"""
    from octoever.agent import attachment_index as ai

    seen: list[int] = []
    monkeypatch.setattr(ai, "purge",
                        lambda t, **kw: (seen.append(_rows(tenant_id=TENANT)), True)[1])

    conv = _cid()
    st, att_id = _put(conv)
    assert st.delete(att_id) is True

    assert seen == [0], f"清向量的那一刻表里还有 {seen} 行 ⇒ 次序反了（先集合后表）"


def test_a_failed_row_delete_leaves_the_vectors_alone(sandbox, vector_purges, monkeypatch):
    """🔴 与 `test_files_survive_when_the_row_delete_fails` **同一条推理**、第三个副本。

    表没删成 ⇒ 行还是活的 ⇒ 它的向量**必须留着**（否则"表里有、向量没了"：
    下次召回直接落回读全文，**静默降级**，而且没人知道为什么）。
    """
    conv = _cid()
    _put(conv)

    monkeypatch.setattr(A, "_delete_rows", lambda tenant, ids: None)  # 模拟删除失败
    assert A.purge_for_conversations(TENANT, [conv]) == 0

    assert vector_purges == [], "表没删成却把向量清了"


def test_deleting_conversations_purges_each_one_separately(sandbox, vector_purges):
    """🔴 逐会话一条 `where` —— ⛔ 别升格成"删这个空间的所有会话"。

    传进来的本来就是一个**批次**的会话 id；写成空间级的话，删两条对话会顺手清掉
    **同一个用户其它对话**的向量 —— 表现是"另一个会话里刚传的文件忽然搜不到了"。
    """
    c1, c2 = _cid(), _cid()
    _put(c1)
    _put(c2)

    assert A.purge_for_conversations(TENANT, [c1, c2]) == 2

    assert [c[0] for c in vector_purges] == ["purge", "purge"], "不该走空间级那条"
    assert {c[2]["conversation_id"] for c in vector_purges} == {c1, c2}
    # ⚠️ 空串 = **这一维不筛**（不是"筛一个叫空串的"）：会话级删的是这个会话的**全部**
    # 附件。`username` 同样留空 —— 走到这一层时"谁传的"已经不重要了，而且
    # 留空反而更彻底（同会话 id 下若有别的 user 的残留行，一并清掉）。
    assert all(c[2]["attachment_id"] == "" for c in vector_purges)


def test_purging_a_tenant_takes_the_whole_vector_collection(sandbox, vector_purges):
    """空间注销走 `purge_tenant`（删集合本身），⛔ 不是按 `where` 逐条删。

    逐条删在这里**根本枚举不出来** —— 表已经清空了，没有任何东西能告诉你
    "这个空间里曾经有过哪些 (用户, 会话)" ⇒ 残留向量永远清不掉。
    """
    _put(_cid())
    _put(_cid(), user="u2")

    assert A.purge_tenant(TENANT) == 2

    assert vector_purges == [("purge_tenant", TENANT)]


@pytest.mark.asyncio
async def test_the_vectors_are_really_gone_after_deleting_the_attachment(sandbox):
    """🔴 端到端那一条：上面四条都把 `purge` 打了桩 ⇒ 只有这条证明**真的接上了 Chroma**。

    ⛔ 少了它，"调用点写了、但 `_purge_vectors` 里 import 名字写错"这种错会全绿
    （桩函数照样被调到）。
    """
    from octoever.agent.attachment_index import COLLECTION_NAME, AttachmentIndex
    from octoever.chroma import get_chroma_client
    from octoever.models.agent_attachment import KIND_CHUNKED

    conv = _cid()
    st = A.AgentAttachmentStore(TENANT, USER, conv)
    text = "杭州 的重要内容。" * 1200                      # 超过 8000 ⇒ 真的会分片
    att_id = st.store(data=b"x" * 16, filename="长文.txt", ext="txt", kind=KIND_CHUNKED,
                      text_chars=len(text), text=text, status=STATUS_READY)
    assert att_id

    rows = st.load()
    assert await AttachmentIndex(TENANT, USER, conv).recall("杭州 的重要内容", rows)
    coll = get_chroma_client().get_or_create_collection(f"{TENANT}_{COLLECTION_NAME}")
    assert any(i.startswith(f"{att_id}#") for i in coll.rows), "前置条件：向量该已经建出来了"

    assert st.delete(att_id) is True

    assert not [i for i in coll.rows if i.startswith(f"{att_id}#")], (
        "行删了、向量还在（`_purge_vectors` 没真的接上）")


# ═══════════════════════════════════════════════════════════
#  8. 级联三：TTL（`agent/retention.py`）
# ═══════════════════════════════════════════════════════════

def test_retention_takes_attachments_of_expired_conversations_only(sandbox):
    """🔴 TTL 这条腿**绕过 store** 直接 `DELETE FROM agent_conversations`
    ⇒ 只在 `conversation_store` 里挂一次**必然漏掉它**。

    变异：删掉 `cleanup_tenant` 里那段 `if gone: out["attachments"] = ...` ⇒ 本用例变红。
    """
    from octoever.agent import retention

    dead = _seed_conv(40.0, 40.0)     # 建得早、也没人动过 ⇒ 超期
    alive = _seed_conv(0.0, 0.0)      # 还活着
    _put(dead)
    _put(alive)

    out = retention.cleanup_tenant(TENANT, retention_days=30, paused_max_days=0)

    assert out["conversations"] == 1
    assert out["attachments"] == 1, "TTL 删了会话、没删它的附件"
    assert _rows(tenant_id=TENANT, conversation_id=dead) == 0
    assert not A._conversation_dir(TENANT, dead).exists()
    # 🔴 活着那条会话的附件**一个字节都不能动** —— 否则表现成"模型突然看不见
    #    三周前那份文件了"，而没有任何红灯。
    assert _rows(tenant_id=TENANT, conversation_id=alive) == 1
    assert A._conversation_dir(TENANT, alive).exists()


def test_retention_spares_a_recently_active_conversation(sandbox):
    """🔴 `_purge_terminal` 里**取出会话 id 的 SELECT 必须与那条 `DELETE` 用逐字相同的
    谓词**（两条都看 `updated_at`）。差一个字就会把一条"建得早、昨天还在聊"的会话的
    附件删掉，而**会话本身还在** ⇒ 表现成"界面显示已就绪、点下载 404"，没有任何红灯。

    变异：把 `gone_convs` 那句的 `ConvModel.updated_at < cutoff` 改成
    `ConvModel.created_at < cutoff` ⇒ 本用例变红。
    """
    from octoever.agent import retention

    active = _seed_conv(created_ago=40.0, updated_ago=0.0)  # 老会话，昨天还在用
    _put(active)

    out = retention.cleanup_tenant(TENANT, retention_days=30, paused_max_days=0)

    assert out["conversations"] == 0, "夹具前提就不对：这条会话不该被清"
    assert _rows(tenant_id=TENANT, conversation_id=active) == 1, "删了还活着的会话的附件"
    assert A._conversation_dir(TENANT, active).exists()


def test_retention_with_purge_off_touches_no_attachments(sandbox):
    """🔴 两个键各自独立地「关」（`0` 是合法值，⛔ 别写 `days or 30`）。

    ⚠️ 这条同时钉住 `gone` 的声明位置：只开 `do_expire` 不开 `do_purge` 时，
    绑在 `if do_purge:` 里的那个局部变量根本不会跑到 ⇒ `NameError`。
    变异：把 `gone: list = []` 挪进 `if do_purge:` 块 ⇒ 本用例变红。
    """
    from octoever.agent import retention

    conv = _cid()
    _put(conv)
    out = retention.cleanup_tenant(TENANT, retention_days=0, paused_max_days=7)

    assert out["attachments"] == 0
    assert _rows(tenant_id=TENANT, conversation_id=conv) == 1


# ═══════════════════════════════════════════════════════════
#  9. 空串红线
# ═══════════════════════════════════════════════════════════

def test_an_empty_conversation_id_never_widens_the_purge(sandbox):
    """🔴 空串会拼出 `data/{tenant}/agent_attach/` —— 那是**所有会话**的共用目录。

    当成有效 id 就是一次跨会话误伤（`detach_sources` 那条红线同族、方向相反）。
    变异：`_path_safe` 里去掉 `not seg` 那一项（让空串算安全）⇒ 空串会拼出
    `Path(...) / ""`，pathlib 把它**退化父目录** = 所有会话共用的那个目录
    ⇒ 本用例变红。
    ⚠️ **实测过**：只把 `if _path_safe(c)` 改成 `if True`（绕开列表过滤那一道）
    **仍然是绿的** —— 因为往下还有 `_conversation_dir` 那道。别照那个写 docstring。
    """
    keep, drop = _cid(), _cid()
    _put(keep)
    _put(drop)

    assert A.purge_for_conversations(TENANT, [""]) == 0
    assert A._tenant_dir(TENANT).exists(), "空串把整个空间目录端了"

    # 混在一批里：只删有效那个
    assert A.purge_for_conversations(TENANT, ["", drop]) == 1
    assert _rows(tenant_id=TENANT, conversation_id=keep) == 1
    assert _rows(tenant_id=TENANT, conversation_id=drop) == 0


def test_conversation_cascade_with_an_empty_id_touches_nothing(sandbox):
    """🔴 `_purge_attachments("")` 必须是 no-op。

    ⚠️ **如实记一笔：这条红线有两道独立护栏 ⇒ 单拆任何一道都不会变红**
    （实测过，别照着单点变异写 docstring）：

    - 调用点：`_purge_attachments` 的 `if not conv_id: return`；
    - 模块内：`purge_for_conversations` 的 `_path_safe(c)` 过滤。

    所以本用例的变异是**两处同拆**：把调用点那道改成 `if False:`、同时把
    `_path_safe` 里 `not seg` 那一项去掉 ⇒ 空串会拼出 `Path(...) / ""`，
    而 pathlib 会把它**原样退化成父目录** `data/{tenant}/agent_attach/`
    —— 那是**所有会话共用**的那个目录，`rmtree` 下去就是一次跨会话误伤
    ⇒ 本用例变红。⛔ 别写成"删掉 `if not conv_id` 就红"——那是假的，
    实测是绿的（空串仍会被模块内那道挡掉）。
    """
    from octoever.agent.conversation_store import AgentConversationStore

    conv = _cid()
    st, att_id = _put(conv)
    disk = st.path_of(att_id, "pdf")

    AgentConversationStore(TENANT, USER)._purge_attachments("")

    assert _rows(tenant_id=TENANT, conversation_id=conv) == 1
    assert disk.exists(), "空串把文件删了"
    assert A._tenant_dir(TENANT).exists(), "空串把整个空间目录端了"


# ═══════════════════════════════════════════════════════════
#  10. 目录绝不与 `files/` 同处
# ═══════════════════════════════════════════════════════════

def test_the_attachment_dir_is_not_the_files_dir(sandbox):
    """🔴 `data/{tenant}/files/` 每天被 `background.run_file_cleanup` 按 7 天**无差别
    `unlink`**（不判来源、日志只报「删除 N 个过期文件」）—— 附件落进去就是
    "用户三个月后翻记录发现文件没了"，且没有任何红灯。

    变异：把 `SUBDIR` 改成 `"files"`（或把 `_conversation_dir` 的 `SUBDIR` 去掉）
    ⇒ 本用例变红。
    """
    assert A.SUBDIR != "files"

    conv = _cid()
    st, att_id = _put(conv)
    disk = st.path_of(att_id, "pdf")

    # ⚠️ 用 `sandbox` 算那个目录（真实 `settings.project_root` 在夹具里已经被换掉了，
    # 拿它算出来的是仓库根 —— 那条断言会**恒真**，正是本仓最忌讳的那种假绿）。
    files_dir = sandbox / "data" / TENANT / "files"
    assert "files" not in disk.parts
    assert not str(disk).startswith(str(files_dir))
    assert str(disk).startswith(str(sandbox / "data")), "夹具没生效，用例写到了别处"


# ═══════════════════════════════════════════════════════════
#  11. 后缀白名单（§2.2）—— 这是**安全边界**，不是"支持哪些格式"的体验选择
# ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("name, want", [
    ("报告.pdf", "pdf"),
    ("报告.PDF", "pdf"),     # 大小写：解析器也 lower（`doc_parser.py:76`）
    ("data.tar.gz", "gz"),   # 只认最后一段 ⇒ tar.gz 落到 gz，不在白名单 ⇒ 拒
    ("无后缀", ""),
    ("", ""),
    ("a.b.", ""),            # 尾点 ⇒ 空后缀（`rsplit` 的行为，刻意照抄）
    (".bashrc", "bashrc"),   # 隐藏文件：`rsplit` 认它，`Path.suffix` **不认**
])
def test_ext_of_follows_the_parser_rule(name, want):
    """🔴 必须与 `utils/doc_parser._parse_content:76` 那条一行式**同一条规则**。

    ⚠️ 这里**只能**钉住本模块算出来的值 —— 真·parity 得去调解析器内部那一行式，那是把
    别人的实现抄进用例（抄的那一刻就不同步了）。所以：值是从那条规则抄来的，而
    `.bashrc` / `a.b.` 这种边界正是**最可能先分叉**的地方，被特意放进了表里。
    """
    assert A.ext_of(name) == want


@pytest.mark.parametrize("name", [
    "x.bmp", "x.tiff", "x.zip", "x.exe", "x.docx.exe", "README", "x.html",
])
def test_the_whitelist_is_a_closed_set(sandbox, name):
    """🔴 白名单是**封闭集合**（§2.2）：没列的就是不能 —— ⛔ 不是"`doc_parser` 认什么
    就放什么"。⚠️ `bmp`/`tiff` 解析器**认**（`doc_parser.py:99` 走 OCR），这里刻意不收；
    `zip` 留给二期（解压有独立的炸弹风险面）；`x.docx.exe` 钉住"只认最后一段"
    （真实后缀被藏起来的文件一律按外层后缀判）。

    变异：往 `IMAGE_EXTS`/`TEXT_EXTS` 里塞 `bmp`，或把 `ext in ALLOWED_EXTS` 改成
    `not in` ⇒ 本用例变红。
    """
    out = A.classify(name, b"whatever")
    assert out["status"] == STATUS_FAILED
    assert "不支持" in out["error"]
    assert out["text"] == "" and out["text_chars"] == 0


def test_an_image_is_stored_as_an_image_and_never_parsed(sandbox, monkeypatch):
    """🔴 图片是**第三类**（§2）：进上下文的是**原图**的 content block，⛔ 不是 OCR 文本。
    `doc_parser` 对 png/jpg 的路由是 `_parse_image`（RapidOCR，`doc_parser.py:99`）——
    本模块**一旦把图片送进去**，一张截图就退化成"一堆认错的字"，而且 OCR 真的会跑。

    变异：删掉 `if ext in IMAGE_EXTS` 那一支（让图片落进解析路径）⇒ 本用例变红。
    ⚠️ 用**哨兵**而不是"断言 kind == image"：断言返回值只证明结果对，证明不了**没跑副作用**
    —— 而"顺手 OCR 了一遍"恰恰是这里唯一会发生的坏事。
    """
    def _boom(*_a, **_kw):
        raise AssertionError("图片被送进解析器了（它会跑 RapidOCR）")

    monkeypatch.setattr(A, "_parse_content", _boom)
    out = A.classify("截图.PNG", b"\x89PNG\r\n\x1a\n....")
    assert out == {"kind": A.KIND_IMAGE, "text_chars": 0, "text": "",
                   "status": STATUS_READY, "error": ""}


# ═══════════════════════════════════════════════════════════
#  12. 解析与判定（§3 的分界线落在**上传那一步**）
# ═══════════════════════════════════════════════════════════

def test_the_small_big_line_is_inclusive_at_the_decided_value():
    """§3 定稿 8000 字符。⚠️ 边界**包含** 8000（`<=`）—— 特意钉住：`<=` 与 `<` 的差别
    只在恰好 8000 那一份文件上显形，第二次没人会去看。"""
    n = A.SMALL_TEXT_CHARS
    small = A.classify("a.txt", ("字" * n).encode("utf-8"))
    big = A.classify("a.txt", ("字" * (n + 1)).encode("utf-8"))
    assert (small["kind"], small["text_chars"]) == (A.KIND_FULL, n)
    assert (big["kind"], big["text_chars"]) == (A.KIND_CHUNKED, n + 1)


def test_the_line_counts_characters_not_upload_bytes():
    """🔴 §3 那条"单位错"的老坑（拿 KB 当分界，真值差 6.7 倍那次同族）：分界线的单位是
    **解析后的字符数**，⛔ 不是上传字节。

    ⚠️ 这一条**必须**用"字节多于 8000 而字符少于 8000"的文件才判得出区别：纯 ASCII 的
    文件两种口径算出来一模一样（8000 字 = 8000 字节），拿它测等于没测。
    3000 个汉字 = 9000 字节 ⇒ 按字节判会落 `chunked`（错），按字符判是 `full`（对）。
    """
    raw = ("汉" * 3000).encode("utf-8")
    assert len(raw) > A.SMALL_TEXT_CHARS, "夹具没让两种口径分道扬镳，本用例是空的"
    out = A.classify("a.txt", raw)
    assert out["text_chars"] == 3000
    assert out["kind"] == A.KIND_FULL


def test_the_xlsx_failure_marker_is_recognised(sandbox):
    """🔴 一条**跨模块的字符串契约**：`_parse_xlsx` **不抛异常**，它返回一个带方括号的
    失败标记串（`utils/doc_parser.py:168`）。标记串**非空** ⇒ 不认它就会把"解析失败的
    表格"落成 `status=ready`：界面显示"已就绪"，B 期还会把那几行报错文字当成
    **文件内容**喂给模型。

    ⚠️ 两半都要：上半直接问解析器"标记串长什么样"（它一改，这里就红 ——
    而不是静默退回"已就绪"），下半走 `classify` 的完整路径。
    """
    from octoever.utils.doc_parser import _parse_xlsx

    marker = _parse_xlsx(b"definitely not a zip")
    assert marker.startswith(A._PARSE_FAIL_PREFIXES), (
        f"解析器的失败标记变了：{marker!r} —— 同步改 `attachments._PARSE_FAIL_PREFIXES`")

    out = A.classify("坏表.xlsx", b"definitely not a zip")
    assert out["status"] == STATUS_FAILED
    assert out["error"] == A._FAIL_PARSE
    assert out["text"] == ""


def test_whitespace_only_text_is_failed_not_ready():
    """解析出来是空白 ⇒ **failed**，⛔ 不是"ready 但零字符"：那样子 B 期会注入一段空白，
    而界面显示"已就绪" —— 又一个"看起来成功了其实什么都没拿到"。

    ⚠️ 用**空白但非空**的字节：`b""` 在 `store()` 那层就被挡了（"字节为空"），
    根本走不到解析这一步。
    """
    out = A.classify("空白.txt", b"   \n\t  \n")
    assert out["status"] == STATUS_FAILED
    assert out["error"] == A._FAIL_EMPTY


def test_a_parser_exception_becomes_one_user_visible_sentence(monkeypatch):
    """解析器抛异常 ⇒ 落 `failed` + **一句给用户看的话**（`error` 是 `String(255)`，
    会进界面 tooltip）。⚠️ 压成一行：`doc_parser` 的 docx 那条是**多行安装说明**
    （`doc_parser.py:264`）。

    变异：`except Exception` 改成不捕获（异常穿出 `classify`）⇒ 本用例变红。
    """
    def _boom(*_a, **_kw):
        raise RuntimeError("Word 文档解析需要 python-docx：\n    pip install python-docx")

    monkeypatch.setattr(A, "_parse_content", _boom)
    out = A.classify("a.docx", b"whatever")
    assert out["status"] == STATUS_FAILED
    assert out["error"].startswith("解析失败：")
    assert "python-docx" in out["error"]
    assert "\n" not in out["error"]
    assert len(out["error"]) <= 255


def test_classify_hands_store_exactly_what_it_takes(sandbox):
    """`classify(...)` 的返回值就是为 `store(**out)` 而设计的。

    ⚠️ 键集钉死：**多**一个键在调用点 `TypeError`（吵，没事）；**少**一个键会静默用形参
    默认值顶上 —— 少了 `text` ⇒ 旁挂文件不落，而**没有任何人看得出来**。
    """
    body = "# 标题\n正文".encode()
    out = A.classify("说明.md", body)
    assert set(out) == {"kind", "text_chars", "text", "status", "error"}

    conv = _cid()
    st = _store(conv)
    att_id = st.store(data=body, filename="说明.md", ext="md", **out)
    assert att_id
    assert st.text_path_of(att_id).read_text(encoding="utf-8") == out["text"]


# ═══════════════════════════════════════════════════════════
#  13. 旁挂的解析产物（`{id}.parsed.txt`）
# ═══════════════════════════════════════════════════════════

def test_parsed_text_lands_beside_the_raw_bytes(sandbox):
    """解析产物落旁挂文件（⛔ 不落 DB 列）：B 期的全量注入与 C 期的建索引都读它 ——
    没有它，B 就得**每轮重解析**（一个扫描件 PDF 每问一次跑一次 OCR）。"""
    conv = _cid()
    st = _store(conv)
    att_id = st.store(data=b"raw bytes here", filename="a.pdf", ext="pdf",
                      kind=A.KIND_FULL, text_chars=6, text="解析出来的正文")
    assert att_id
    assert st.path_of(att_id, "pdf").read_bytes() == b"raw bytes here"
    assert st.text_path_of(att_id).read_text(encoding="utf-8") == "解析出来的正文"


def test_no_text_means_no_sidecar_file(sandbox):
    """图片与解析失败**没有**文本可存 ⇒ 不落空壳旁挂。

    ⚠️ 空壳比"没有文件"更坏：B 期读它拿到 `""`，会当成"解析出来是空的"，
    而真相是"这类附件压根不解析"。所以"没有文件"这个状态本身是**有信息量**的。
    """
    conv = _cid()
    for kind, status in ((A.KIND_IMAGE, STATUS_READY), ("", STATUS_FAILED)):
        st = _store(conv)
        att_id = st.store(data=b"x", filename="p.png", ext="png",
                          kind=kind, status=status)
        assert att_id and not st.text_path_of(att_id).exists()


def test_the_sidecar_name_cannot_collide_with_the_raw_file(sandbox):
    """🔴 旁挂名与原文名**永不互撞** —— 最容易撞的正是"用户上传的本来就是 `.txt`"：
    原文是 `{id}.txt`、旁挂是 `{id}.parsed.txt`（stem 是 `{id}.parsed`）。

    撞了的表现是"下载回来的文件变成了解析产物"（或反过来），而且**两个断言的写法都会绿**
    —— 因为它们读的是同一个路径。所以本用例**两边都读、并且要求内容不同**。
    """
    conv = _cid()
    st = _store(conv)
    att_id = st.store(data=b"raw!bytes", filename="a.txt", ext="txt",
                      kind=A.KIND_FULL, text_chars=4, text="解析产物")
    raw, parsed = st.path_of(att_id, "txt"), st.text_path_of(att_id)
    assert raw != parsed
    assert raw.read_bytes() == b"raw!bytes"
    assert parsed.read_text(encoding="utf-8") == "解析产物"
    assert len(list(raw.parent.iterdir())) == 2


def test_a_failed_insert_reclaims_the_sidecar_too(sandbox, monkeypatch):
    """落表失败 ⇒ **两个文件一起回收**。

    ⚠️ 只回收原文是把"落表失败"变成"磁盘垃圾少一点"：旁挂那份会永远留在那儿，而且
    **没有任何行指向它** —— 正是模块 docstring 里"不做的第一件事"要处理的那种孤儿。
    能不制造就别制造。
    """
    from octoever.models import base

    conv = _cid()

    def _boom(*_a, **_kw):
        raise RuntimeError("元数据库连不上")

    monkeypatch.setattr(base, "get_meta_session", _boom)
    st = _store(conv)
    att_id = st.store(data=b"raw", filename="a.pdf", ext="pdf",
                      kind=A.KIND_FULL, text_chars=6, text="解析产物")
    assert att_id is None
    conv_dir = A._conversation_dir(TENANT, conv)
    assert conv_dir is not None
    assert not list(conv_dir.glob("*")), "落表失败后目录里还留着文件"


def test_an_overlong_filename_is_truncated_to_the_column_width(sandbox):
    """`filename` 是 `String(255)`，而浏览器给的名字可能更长。

    ⚠️ 不截的话，MySQL 严格模式会直接**插不进去** ⇒ 表现成"这个文件名一传就失败"，
    而 SQLite（用例跑的库）一声不吭 —— 一条**只在生产出现**的形状。
    """
    from octoever.models.agent_attachment import AgentAttachment
    from octoever.models.base import get_meta_session

    conv = _cid()
    st = _store(conv)
    att_id = st.store(data=b"x", filename="长" * 300, ext="txt", kind=A.KIND_FULL)
    assert att_id
    session = get_meta_session()
    try:
        row = session.query(AgentAttachment).filter(AgentAttachment.id == att_id).one()
        assert len(row.filename) == 255
    finally:
        session.close()


# ═══════════════════════════════════════════════════════════
#  14. HTTP 面：上传 / 列 / 下载 / 单删（A2b）
# ═══════════════════════════════════════════════════════════
#
# ⚠️ 这一节走**真的 `TestClient`**（上面各节都是直接调 store）：端点特有的那几种坏法
# —— 闸门、身份、响应头编码、404 与 403 的分界 —— 在 store 那一层**根本不存在**，
# 在那一层测一辈子也测不出来。

_API_TENANT = "default"          # ⚠️ 与本节上面那个 `TENANT` 无关：JWT 里的租户要真实存在
_API_USER = "agent_attach_user"


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-agent-attach-0123456789"
    yield
    _config.settings.jwt_secret = ""


@pytest.fixture
def _user(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create(_API_USER, "Agent@12345", _API_TENANT, role="analyst")


def _client(user: str = _API_USER, role: str = "analyst"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.main import app

    return TestClient(app, headers={
        "Authorization": f"Bearer {create_token(user, _API_TENANT, role)}"})


def _stub_features(monkeypatch, feats: dict):
    """把模块开关钉成确定值 —— ⛔ 不钉会去读真租户库（同 `test_agent_api.py` 的理由）。"""
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features", lambda _tid: dict(feats))


def _post(c, files: list[tuple[str, bytes]], conv_id: str = ""):
    return c.post("/api/v1/agent/attachments",
                  data={"conversation_id": conv_id},
                  files=[("files", (n, b, "application/octet-stream")) for n, b in files])


def _upload(c, files: list[tuple[str, bytes]], conv_id: str = "") -> dict:
    r = _post(c, files, conv_id)
    assert r.status_code == 200, r.text
    return r.json()


def _url(conv: str, att: str = "") -> str:
    return f"/api/v1/agent/attachments/{conv}" + (f"/{att}" if att else "")


def test_upload_list_download_roundtrip(sandbox, _user, monkeypatch):
    """一次完整往返：传上去 ⇒ 列出来 ⇒ 下载回来**字节一样**。

    ⚠️ 下载的那条断言用 `== 原文` 而不是 `len(content) > 0`：附件这个功能的全部承诺就是
    "你传什么、拿回什么"，长度不为零证明不了这件事。
    """
    _stub_features(monkeypatch, {"agent": True})
    c = _client()
    body = "正文内容".encode()

    out = _upload(c, [("说明.md", body)])
    assert out["count"] == 1
    r0 = out["results"][0]
    assert r0["status"] == STATUS_READY and r0["kind"] == A.KIND_FULL
    assert r0["size_bytes"] == len(body), (
        "🔴 上传结果没报这份文件的大小 —— 对话屏那条 chip 与「文件」屏那一行"
        "显示的是同一个数，缺了它界面上就只有文件名、没有大小（用户的原话）")
    conv, att = out["conversation_id"], r0["attachment_id"]
    assert conv and att

    listed = c.get(_url(conv)).json()
    assert [a["filename"] for a in listed["attachments"]] == ["说明.md"]

    got = c.get(_url(conv, att))
    assert got.status_code == 200
    assert got.content == body


def test_upload_rejects_bad_files_without_storing_them(sandbox, _user, monkeypatch):
    """🔴 三种 `rejected` **一条都不落库**（§2.2 / §3）：

    | 原因 | 判据 |
    |---|---|
    | 后缀不在白名单 | `.exe`（能被解析 = 能被注入 ⇒ 白名单是安全边界） |
    | 超过单文件上限 | 20MB + 1 字节（⚠️ 用 `.txt`：换成 `.bin` 会被**白名单**先拒，这一档就测不到） |
    | 空文件 | 0 字节（`store()` 那层也拒，但用户该看到的是"文件是空的"而不是"保存失败"） |

    ⚠️ 三份一起传、**好的那份必须照常成功** —— 一份坏文件不该拖垮整批。
    """
    _stub_features(monkeypatch, {"agent": True})
    c = _client()
    out = _upload(c, [
        ("坏东西.exe", b"MZ"),
        ("空文件.txt", b""),
        ("太大.txt", b"a" * (A.MAX_FILE_BYTES + 1)),
        ("好文件.md", b"ok"),
    ])
    by = {r["filename"]: r for r in out["results"]}
    assert by["坏东西.exe"]["status"] == "rejected"
    assert "不支持" in by["坏东西.exe"]["error"]
    assert by["空文件.txt"]["status"] == "rejected"
    assert "空" in by["空文件.txt"]["error"]
    assert by["太大.txt"]["status"] == "rejected"
    assert "20MB" in by["太大.txt"]["error"]
    assert by["好文件.md"]["status"] == STATUS_READY
    for name in ("坏东西.exe", "空文件.txt", "太大.txt"):
        assert by[name]["attachment_id"] == "", f"{name} 不该有 id"

    assert c.get(_url(out["conversation_id"])).json()["count"] == 1, "被拒的留下了行"

    # 🔴🔴 `size_bytes` 的 **`0` = "不知道"，⛔ 不是"0 字节"**（见
    # `upload_attachments` 的 docstring）：界面上据此**不显示**那一格。
    # ⚠️ 「不支持的文件类型」那一支**刻意在 `read()` 之前就拒掉** —— 读一个 20MB 的
    # 文件只为了说"类型不对"是本仓明令禁止的 ⇒ 它**根本没有字节数可报**。
    # ⇒ 这一条钉的正是"那一支不许瞎填一个数"：填 `len(raw)` 就得先读，填个估摸值
    # 就会让界面上出现一个**看起来很像真的**大小。
    assert by["坏东西.exe"]["size_bytes"] == 0, "后缀被拒的那支不该有字节数"
    # ⚠️ 「太大」这一支**是**读到字节之后才判的 ⇒ 它有（而且只有一个）正确答案：
    # 超限的文件恰恰是用户最需要看到自己传了多大的那种。
    assert by["太大.txt"]["size_bytes"] == A.MAX_FILE_BYTES + 1
    # ⚠️ 「空文件」这一支也是 0，但这里是**真的** 0 字节 —— 两种含义在这里重合了。
    # 可以重合：拒绝原因那句写着"文件是空的"，界面隐藏不隐藏这一格都不产生歧义。
    assert by["空文件.txt"]["size_bytes"] == 0


def test_more_files_than_the_batch_cap_is_400(sandbox, _user, monkeypatch):
    """单批上限（§3 定的 10）走 **400**（整批拒），不是逐份 `rejected`：
    那是"这次请求本身不合法"，与"这一份文件不行"不是同一件事。

    ⚠️ **两侧都要测**：只测 11 份会漏掉 `>` 写成 `>=` 那种错位 —— 那时**正好 10 份**
    也会被拒，而用户完全不知道为什么"传满一批就失败"。上限这种东西的错法**永远在边界上**。
    """
    _stub_features(monkeypatch, {"agent": True})
    c = _client()

    files = [(f"f{i}.md", b"x") for i in range(A.MAX_BATCH_FILES)]
    ok = _post(c, files)
    assert ok.status_code == 200, f"正好 {A.MAX_BATCH_FILES} 份必须收下：{ok.text}"

    r = _post(c, [(f"g{i}.md", b"x") for i in range(A.MAX_BATCH_FILES + 1)])
    assert r.status_code == 400, r.text
    assert str(A.MAX_BATCH_FILES) in r.text


def test_upload_without_a_conversation_creates_one(sandbox, _user, monkeypatch):
    """🔴 用户可能**先拖文件、再提问**，而线程是第一次提问时才懒建的 ⇒ 空
    `conversation_id` 必须走懒建并把新 id 回给前端（⛔ 不是 400）。"""
    _stub_features(monkeypatch, {"agent": True})
    c = _client()

    conv = _upload(c, [("a.md", b"1")])["conversation_id"]
    assert conv

    again = _upload(c, [("b.md", b"2")], conv_id=conv)
    assert again["conversation_id"] == conv, "带 id 再传一次不该又开一条新线程"
    assert c.get(_url(conv)).json()["count"] == 2


def test_someone_elses_conversation_is_404_on_all_four_verbs(sandbox, _user, monkeypatch):
    """🔴 **404 而不是 403**（照 `get_conversation_by_id` 的教义）：403 等于承认
    "这条 id 存在，只是不归你"，拿 id 试一遍就能枚举别人建了哪些线程。

    ⚠️ **四个动词都要挡**：上传 / 列 / 下载 / **清空**是四条各自写了一遍 `owns()` 的路径
    （⛔ 没有共用装饰器），只测其中一条 ⇒ 另外三条漏挂 `owns()` 时本用例全绿。
    附加的「列」与「清空」尤其要紧：前者一次吐出**全部**文件名、后者一次删掉**全部**，
    漏了就是**批量**泄漏 / **批量**破坏。
    """
    _stub_features(monkeypatch, {"agent": True})
    out = _upload(_client(), [("a.md", b"1")])
    mine, att = out["conversation_id"], out["results"][0]["attachment_id"]

    from octoever.auth.user_store import UserStore
    UserStore().create("other_user", "Agent@12345", _API_TENANT, role="analyst")
    intruder = _client(user="other_user")

    assert _post(intruder, [("x.md", b"1")], conv_id=mine).status_code == 404
    assert intruder.get(_url(mine)).status_code == 404
    assert intruder.get(_url(mine, att)).status_code == 404
    assert intruder.delete(_url(mine, att)).status_code == 404
    assert intruder.delete(_url(mine)).status_code == 404

    # ⚠️ 断言**具体是哪一条 404**：下载与删除这两条路上，光去掉 `owns()` 是**杀不掉**的
    # —— 底下 `find()`/`delete()` 都走 `_att_query`，而它按 `username` 过滤，陌生人一样
    #   取不到行 ⇒ 状态码还是 404、只是话不一样（实测：那两条变异全绿）。
    # `owns()` 在这两条路上的**可观测差别就只有这句话**，它撑起的是"会话不存在"与
    # "附件不存在"的区分（前端据此决定是"回列表"还是"重传"）。
    assert intruder.get(_url(mine, att)).json()["detail"] == "会话不存在"
    assert intruder.delete(_url(mine, att)).json()["detail"] == "会话不存在"
    assert intruder.delete(_url(mine)).json()["detail"] == "会话不存在"

    # ⚠️ 阳性对照：**原主**清得掉，且真的删掉了 —— 少了这一条，上面那四句 404
    # 可能只是因为"这个动词压根没实现"，而那样测的是路由表不是作用域。
    assert _client().delete(_url(mine)).json()["deleted"] == 1
    assert _client().get(_url(mine)).json()["count"] == 0


def test_an_attachment_is_unreachable_from_another_conversation(sandbox, _user, monkeypatch):
    """🔴 §4 D3：**检索作用域 = 会话级**。同一个人、同一个空间，换个会话就够不着 ——
    这条边界破了的表现是"某个会话的隐私文件被悄悄喂进另一个会话"，而它在界面上
    **没有任何异常**。下载与删除**两条**都要挡（只挡一条等于只关了一半的门）。"""
    _stub_features(monkeypatch, {"agent": True})
    c = _client()
    a = _upload(c, [("a.md", b"1")])
    b = _upload(c, [("b.md", b"2")])
    assert a["conversation_id"] != b["conversation_id"]

    att = a["results"][0]["attachment_id"]
    other = b["conversation_id"]
    # ⚠️ 断言的是**哪一条 404**：如果只断言 `status == 404`，那么把作用域过滤
    # （`_att_query` 的 `conversation_id`）删掉之后，这里仍会 404 —— 因为磁盘路径
    # 是按**当前会话**的目录拼的，文件自然不在那儿，于是走到"文件已不在"那条分支。
    # ⇒ 状态码一样、文案不一样，只测状态码等于**没测到作用域**。
    assert c.get(_url(other, att)).json()["detail"] == "附件不存在"
    assert c.delete(_url(other, att)).json()["detail"] == "附件不存在"
    # 反过来：原会话里它当然还在（证明上面那两条 404 判的是作用域，不是"文件没了"）
    assert c.get(_url(a["conversation_id"], att)).status_code == 200


def test_a_chinese_filename_does_not_blow_up_the_download_header(sandbox, _user, monkeypatch):
    """🔴 HTTP 头是 **latin-1**：本仓别处那条 `filename="{name}"` 的先例**不能照抄**
    —— 它自己的注释就写着「若文件名的字符集放宽，这一行会变成 500」
    （`admin/agent_skill_routes.py:269`）。而附件名**就是用户起的**，中文是最常见的
    情况 ⇒ 必须走 RFC 5987 的 `filename*=`（百分号编码），另给 ASCII 兜底。

    ⚠️ 断言"头本身仍是纯 ASCII"是这条用例的关键：只断言 200 的话，某些客户端/版本的
    Starlette 会把非 ASCII **悄悄替换掉**，那时测试照样绿、而用户拿到个乱码文件名。
    """
    from urllib.parse import quote

    _stub_features(monkeypatch, {"agent": True})
    c = _client()
    out = _upload(c, [("报告.md", b"body")])
    att = out["results"][0]["attachment_id"]

    got = c.get(_url(out["conversation_id"], att))
    assert got.status_code == 200
    cd = got.headers["content-disposition"]
    assert cd.isascii(), f"响应头里出现了非 ASCII 字符：{cd!r}"
    assert "filename*=UTF-8''" in cd
    assert quote("报告.md", safe="") in cd
    # ASCII 兜底是服务端生成的 `{id}.{ext}`（恒 ASCII），⛔ 不是把中文转拼音或删字符
    assert f'{att}.md' in cd


def test_inline_is_only_honoured_for_pdf(sandbox, _user, monkeypatch):
    """🔴🔴 `?inline=1` 是**只给 PDF 开的一档**，默认（不带这一位）一个字节都不变。

    缘起：真机上「文件」屏右栏的 PDF **渲染不出来**（Chrome：「该内容被屏蔽了。请联系
    网站所有者以解决此问题。」）。根因是那一屏原先把字节取回来变成 **blob** 再挂
    `<iframe>` —— 而 **blob 文档会继承创建它的那个文档的 CSP**，本站 HTML 页的 CSP 里有
    `frame-ancestors 'none'` + `object-src 'none'` ⇒ 那个 PDF 文档自己拒绝被嵌。
    ⇒ 预览改挂这条**同源** URL + `inline`（中间件只给 text/html 加 CSP，所以这个响应
    自己没有任何 CSP 可继承）。本用例钉住这条端点的**服务端那一半**。

    ⚠️ 非 PDF 传了 `inline` ⇒ **静默回落成下载**，⛔ 不是 400：那一侧的失败方向是安全的
    （用户拿到一个下载，而不是"在我们这个源里被渲染的任意用户字节"）。
    ⚠️ 判的是 `Content-Type`（由后缀 guess 出来）而不是后缀本身 —— 但其实两者同源，
    这里只钉住**服务端按类型分档**这件事。
    """
    _stub_features(monkeypatch, {"agent": True})
    c = _client()
    out = _upload(c, [("报告.pdf", b"%PDF-1.4\nfake"), ("笔记.md", b"body")])
    ids = {r["filename"]: r["attachment_id"] for r in out["results"]}
    pdf, md = ids["报告.pdf"], ids["笔记.md"]
    assert pdf and md, out

    # ① 不带 `inline` ⇒ 照旧下载（**默认行为一个字节都没变**）
    plain = c.get(_url(out["conversation_id"], pdf))
    assert plain.status_code == 200
    assert plain.headers["content-disposition"].startswith("attachment;")
    assert plain.content == b"%PDF-1.4\nfake"

    # ② PDF + `inline=1` ⇒ 内联，且回的是**同一份原字节**
    got = c.get(_url(out["conversation_id"], pdf) + "?inline=1")
    assert got.status_code == 200
    assert got.headers["content-disposition"].startswith("inline;")
    assert got.headers["content-type"].startswith("application/pdf")
    assert got.content == plain.content

    # ③ ⛔ 非 PDF **不**内联（静默回落，不是 400）
    other = c.get(_url(out["conversation_id"], md) + "?inline=1")
    assert other.status_code == 200
    assert other.headers["content-disposition"].startswith("attachment;")

    # ④ 归属门照旧（换成别的会话就是 404，与带不带 `inline` 无关）
    assert c.get(_url("nope", pdf) + "?inline=1").status_code == 404


def test_a_file_that_fails_to_parse_is_kept_and_downloadable(sandbox, _user, monkeypatch):
    """🔴 "解析失败的字节**照样落盘**"（模块 docstring 末尾那条）—— 端到端钉住它：
    那正是用户想自己下载回来看个究竟的那份。丢了字节，"解析失败"就变成"文件白传了"。"""
    _stub_features(monkeypatch, {"agent": True})
    c = _client()
    raw = b"definitely not a zip"
    out = _upload(c, [("坏表.xlsx", raw)])
    r0 = out["results"][0]
    assert r0["status"] == STATUS_FAILED and r0["error"]
    assert r0["kind"] == "" and r0["text_chars"] == 0

    got = c.get(_url(out["conversation_id"], r0["attachment_id"]))
    assert got.status_code == 200
    assert got.content == raw


def test_delete_via_http_takes_the_row_and_the_file(sandbox, _user, monkeypatch):
    """删一份：行 + 文件都没了，**而且再删一次是 404**（幂等，⛔ 不是 500）。"""
    _stub_features(monkeypatch, {"agent": True})
    c = _client()
    out = _upload(c, [("a.md", b"1")])
    conv, att = out["conversation_id"], out["results"][0]["attachment_id"]

    st = A.AgentAttachmentStore(_API_TENANT, _API_USER, conv)
    disk = st.path_of(att, "md")
    assert disk is not None and disk.exists()

    assert c.delete(_url(conv, att)).status_code == 200
    assert c.get(_url(conv)).json()["count"] == 0
    assert not disk.exists()
    assert c.delete(_url(conv, att)).status_code == 404


def test_clear_via_http_takes_every_row_and_returns_the_count(sandbox, _user, monkeypatch):
    """清空一条对话：`deleted` 是**真删掉的条数** —— 界面据此说「已清空 N 份」，
    而一条都没有时说「已清空」是句**没有信息量的假话**（同 `clear_my_memories` 那条纪律）。

    🔴 而且**再清一次是 `deleted=0`、⛔ 不是 404**：这不是"删一份"（那一份没了 ⇒ 404），
    是"让这条对话没有附件"—— 已经是你要的状态了，回 404 等于说"你要的状态不存在"。
    """
    _stub_features(monkeypatch, {"agent": True})
    c = _client()
    out = _upload(c, [("a.md", b"1"), ("b.md", b"2")])
    conv = out["conversation_id"]
    d = A._conversation_dir(_API_TENANT, conv)
    assert d is not None and d.exists()

    got = c.delete(_url(conv))
    assert got.status_code == 200
    assert got.json()["deleted"] == 2
    assert c.get(_url(conv)).json()["count"] == 0
    assert not d.exists(), "行没了、目录还在（解析产物与孤儿都留在盘上）"

    again = c.delete(_url(conv))
    assert again.status_code == 200 and again.json()["deleted"] == 0


def test_a_row_whose_file_vanished_says_so_differently(sandbox, _user, monkeypatch):
    """🔴 "附件不存在" 与 "文件已不在" 是**两条不同的 404**，⛔ 不能合成一条。

    三条级联都是**先表后文件**（§6.2）⇒ 后者只可能是上次删文件失败留下的活口子。
    合成一条的话，界面上该显示"已被清理（该重传）"的那份会显示成"没有这份"，
    而这两句话指向的处置完全不同（一个是用户重传，一个是数据事故要查）。
    """
    _stub_features(monkeypatch, {"agent": True})
    c = _client()
    out = _upload(c, [("a.md", b"1")])
    conv, att = out["conversation_id"], out["results"][0]["attachment_id"]

    disk = A.AgentAttachmentStore(_API_TENANT, _API_USER, conv).path_of(att, "md")
    assert disk is not None
    disk.unlink()          # 模拟"行还在、文件已经没了"

    gone = c.get(_url(conv, att))
    assert gone.status_code == 404
    assert "已不在" in gone.json()["detail"]
    assert gone.json()["detail"] != "附件不存在"

    # 而真正不存在的 id 仍然说"附件不存在" —— 两句话必须真的不同
    assert c.get(_url(conv, "nosuchid")).json()["detail"] == "附件不存在"


def test_attachment_endpoints_are_behind_the_module_gate(sandbox, _user, monkeypatch):
    """🔴 关掉 `agent` ⇒ 这四个端点**一个都不能还能用**（照 `/run` 与 `/tools` 的同一条）。

    它们写的是**本模块自己的数据目录** ⇒ 模块关了还让传文件，等于模块关不掉。
    变异：去掉任意一条的 `dependencies=_GATE` ⇒ 本用例变红。
    """
    _stub_features(monkeypatch, {"agent": False})
    c = _client()
    assert _post(c, [("a.md", b"1")]).status_code == 403
    assert c.get(_url("whatever")).status_code == 403
    assert c.get(_url("whatever", "xyz")).status_code == 403
    assert c.delete(_url("whatever", "xyz")).status_code == 403

# ═══════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_agent_attachments.py`）
#
#  ⚠️ 本文件此前**没有**机器可读的清单（上面那些用例只在 docstring 里用散文写了
#  「变异：…」）⇒ 那批判据**没有装置**，红没红全靠人肉。这一批（C 期 · 向量那片）
#  起新加的一律进清单 —— 判据与装置放一起（数据挨着判据 ⇒ 不会漂）。
#  边界到此为止：**不回填**上面那批老用例（那是另一批活）。
#
#  🔴 形状必须写**五元组**（带显式文件路径）。⚠️ 别图省事改成"三元组 + 模块级
#  `MUTATION_TARGET`"：那个形状**没有带 red 的写法** —— 四元组会被装置的
#  `(name, 文件, 原文, 改成)` 那一支**先**接走（`scripts/mutate.py` 的 match 顺序），
#  于是 red 被当成"改成"、跑出来一条**语义完全不同**的变异，而抬头只会写着
#  「0 条带 red」—— 本批第一版就是这么写的，差点收下。
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ('V1 单删时不清向量那片 ⇒ 残留永远召不回（`recall` 的交集只认活着的行）'
     '⇒ 没有红灯、只有白占磁盘 + 下次重建白算一遍',
     "src/octoever/agent/attachments.py",
     "        # 🆕 C 期：向量那片（§6.2 第 3 条，**表→集合→文件**这个次序）。\n"
     "        # 🔴 `purge` 自己不抛、失败只记 warning ⇒ 调用方拿到 `False` 也无事可做\n"
     "        # （行已经没了，残留向量召不回）—— 所以这里不看返回值，只顺序照做。\n"
     "        _purge_vectors(self._tenant_id, username=self._username,\n"
     "                       conversation_id=self._conversation_id,\n"
     "                       attachment_id=attachment_id)\n"
     "        return True\n",
     "        return True  # 变异：不清向量\n",
     "tests/test_agent_attachments.py::test_deleting_one_attachment_also_drops_its_vectors"),

    ('V2 把清向量提到**删表之前**（次序反了）⇒ 表删失败时留下的是'
     '「行还在、向量没了」：下次召回静默落回读全文，没人知道为什么',
     "src/octoever/agent/attachments.py",
     '            ext = row.ext or ""\n            session.delete(row)\n',
     '            ext = row.ext or ""\n'
     '            _purge_vectors(self._tenant_id, username=self._username,\n'
     '                           conversation_id=self._conversation_id,\n'
     '                           attachment_id=attachment_id)\n'
     "            session.delete(row)\n",
     "tests/test_agent_attachments.py::test_the_row_is_already_gone_when_the_vectors_are_purged"),

    ('V3 表没删成也照样清向量 ⇒ 「行在、向量没了」，且**没有任何报错**',
     "src/octoever/agent/attachments.py",
     "    rows = _delete_rows(tenant_id, ids)\n    if rows is None:\n",
     "    rows = _delete_rows(tenant_id, ids)\n    if False:  # 变异：不挡\n",
     "tests/test_agent_attachments.py::test_a_failed_row_delete_leaves_the_vectors_alone"),

    ('V4 删会话的向量升格成"删整个空间"⇒ 顺手清掉**同一个用户其它对话**的向量，'
     '表现是"另一个会话里刚传的文件忽然搜不到了"',
     "src/octoever/agent/attachments.py",
     '        _purge_vectors(tenant_id, username="", conversation_id=conv_id)\n',
     "        _purge_vectors(tenant_id, whole_tenant=True)  # 变异：升格成空间级\n",
     "tests/test_agent_attachments.py::test_deleting_conversations_purges_each_one_separately"),

    ('V5 空间注销不清向量那片 ⇒ 孤儿集合永远留着；而表已清空 ⇒'
     '按 `where` 逐条删**根本枚举不出来**，只能靠删集合',
     "src/octoever/agent/attachments.py",
     "    _purge_vectors(tenant_id, whole_tenant=True)\n",
     "    pass  # 变异：空间注销不清向量\n",
     "tests/test_agent_attachments.py::test_purging_a_tenant_takes_the_whole_vector_collection"),

    # ── 卸下 / 挂回（D1~D7，2026-10-07）──────────────────────────────
    ('D1 `load()` 不滤 `detached_at` ⇒ 用户点完「清空」模型照旧读着那份文件，'
     '而界面上**没有任何东西**能看出这件事（本仓最忌讳的"界面说假话"）',
     "src/octoever/agent/attachments.py",
     "                self._att_query(session)\n"
     "                .filter(AgentAttachment.detached_at.is_(None))\n"
     "                .order_by(AgentAttachment.created_at.asc(), AgentAttachment.id.asc())\n",
     "                self._att_query(session)\n"
     "                .order_by(AgentAttachment.created_at.asc(), AgentAttachment.id.asc())\n",
     "tests/test_agent_attachments.py::test_load_hides_detached_but_deletes_nothing"),

    ('D2 空数组 `[]` 被当成「全部卸下」⇒ 调用方传错**不会有任何红灯**，'
     '而后果是整条会话的注入内容全变（attr 的 `None` 与 `[]` 是两个意图）',
     "src/octoever/agent/attachments.py",
     '                ids = [str(i) for i in attachment_ids if str(i or "").strip()]\n'
     "                if not ids:\n"
     "                    return 0\n"
     "                q = q.filter(AgentAttachment.id.in_(ids))\n",
     '                ids = [str(i) for i in attachment_ids if str(i or "").strip()]\n'
     "                if ids:\n"
     "                    q = q.filter(AgentAttachment.id.in_(ids))\n",
     "tests/test_agent_attachments.py::test_detach_all_is_not_detach_nothing"),

    ('D3 重复点会**重新打戳** ⇒ "用户第一次把它收起来是什么时候"这个事实被改写，'
     '而那一列没有任何别的读面能对回来',
     "src/octoever/agent/attachments.py",
     "            q = self._att_query(session).filter(AgentAttachment.detached_at.is_(None))\n"
     "            if attachment_ids is not None:\n",
     "            q = self._att_query(session)\n"
     "            if attachment_ids is not None:\n",
     "tests/test_agent_attachments.py::test_detaching_twice_keeps_the_first_timestamp"),

    ('D4 `remount_all()` 把本会话所有行都 UPDATE 一遍 ⇒ 返回的 N 变成"一共几份"，'
     '界面那句「已挂回 N 份」当场成了假话',
     "src/octoever/agent/attachments.py",
     "            rows = self._att_query(session).filter(\n"
     "                AgentAttachment.detached_at.isnot(None)).all()\n",
     "            rows = self._att_query(session).all()\n",
     "tests/test_agent_attachments.py::test_remount_counts_only_what_was_detached"),

    ('D5 卸下时**不挡空作用域** ⇒ 会去动 `(租户, "", 会话)` 那个真实存在的桶'
     '（"没有作用域"与"某个用户的空名字桶"在库里长得一样）',
     "src/octoever/agent/attachments.py",
     "        if not self._scoped:\n"
     '            logger.warning("📎 附件未卸下：作用域不完整（storage scope incomplete）")\n'
     "            return None\n",
     "        if False:  # 变异：不挡空作用域\n"
     '            logger.warning("📎 附件未卸下：作用域不完整（storage scope incomplete）")\n'
     "            return None\n",
     "tests/test_agent_attachments.py::test_detach_fails_closed_on_an_incomplete_scope"),

    ('D6 「文件」屏那条读路径也滤 `detached_at` ⇒ 用户点一次「清空」，'
     '文件屏里那份忽然不见了 —— 他会以为**自己的文件被删了**（而它其实好好的）',
     "src/octoever/agent/attachments.py",
     "            session.query(AgentAttachment)\n"
     "            .filter(\n"
     "                AgentAttachment.tenant_id == tenant_id,\n"
     "                AgentAttachment.username == username,\n"
     "            )\n",
     "            session.query(AgentAttachment)\n"
     "            .filter(\n"
     "                AgentAttachment.tenant_id == tenant_id,\n"
     "                AgentAttachment.username == username,\n"
     "                AgentAttachment.detached_at.is_(None),\n"
     "            )\n",
     "tests/test_agent_attachments.py::test_a_detached_file_still_shows_up_in_the_file_screen"),

    ('D7 `_row_dict` 少下发 `detached_at` ⇒ 文件屏**没法**把"这份在该对话里已收起"'
     '标出来（前端拿到 `undefined` 渲染成没这回事，一声不吭）',
     "src/octoever/agent/attachments.py",
     '        "detached_at": r.detached_at,\n'
     '        "created_at": r.created_at,\n',
     '        "created_at": r.created_at,\n',
     "tests/test_agent_attachments.py::test_a_detached_file_still_shows_up_in_the_file_screen"),
]


# ═══════════════════════════════════════════════════════════
#  15. 卸下 / 挂回（2026-10-07 用户报的「清空」把文件删了）
# ═══════════════════════════════════════════════════════════
#
# 🔴 这一节守的是**一句话**：「卸下 ≠ 删除」。
#
# 用户点的是输入框上方那一排 chip 上的「清空」，读到的是"把这些收起来"；而在这批改动
# 之前它调的是 `DELETE /attachments/{conv_id}` ⇒ 行没了、字节被 `rmtree` 了、
# 文件屏里那份也没了，且**不可恢复**（无回收站、备份默认关）。
#
# ⚠️ 所以下面每一条都在同时证**两件事**：**注入面看不见它** ＋ **别处一样都没少**。
# 只证前一半（`load()` 空了）的用例，对"文件其实被删了"**完全不敏感** ——
# 而后者才是这次事故的内容。

def _files(conv: str) -> list[str]:
    """这条会话目录下的文件名（含解析产物）。⛔ 不经过被测代码的读路径。"""
    d = A._conversation_dir(TENANT, conv)
    return sorted(p.name for p in d.iterdir()) if d and d.exists() else []


def _stamp(att_id: str):
    """直接读 `detached_at` 那一列 —— ⛔ 不走 `_row_dict`（它是被测的形状之一）。"""
    from octoever.models.agent_attachment import AgentAttachment
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        r = session.query(AgentAttachment).filter(AgentAttachment.id == att_id).first()
        return None if r is None else r.detached_at
    finally:
        session.close()


def _put_with_text(conv_id: str, *, name: str = "报告.pdf",
                   text: str = "解析产物正文") -> tuple[A.AgentAttachmentStore, str]:
    """落一份**带解析产物**的附件（原字节 + `.parsed.txt` 两份文件）。"""
    st = _store(conv_id)
    att_id = st.store(data=b"%PDF-1.4 hello", filename=name, ext="pdf",
                      kind=A.KIND_FULL, text_chars=len(text), text=text)
    assert att_id, "夹具自己就没存进去"
    return st, att_id


def test_load_hides_detached_but_deletes_nothing(sandbox):
    """🔴 「清空」= 卸下：`load()` 空、注入面看不见它，而**行 / 字节 / 解析产物一样都没少**。

    后一半（三样都在）才是本用例的重点 —— 变异 D1 之外，把 `detach()` 的实现换成
    `delete_all()` 也会让它红，而那正是这次事故原本的形状。
    """
    conv = _cid()
    st, att_id = _put_with_text(conv)
    on_disk = _files(conv)
    assert len(on_disk) == 2, f"原字节 + 解析产物都该在：{on_disk}"

    assert st.detach() == 1, "卸下的份数不对"

    assert st.load() == [], "卸下之后还读得到 ⇒ 模型照旧读着用户以为已经收起的文件"
    assert _rows(id=att_id) == 1, "行被删了 —— 这不是卸下"
    assert _files(conv) == on_disk, "字节 / 解析产物被删了 —— 这不是卸下"
    assert st.find(att_id) is not None, "下载面够不着了：用户再也拿不回自己的文件"
    disk = st.path_of(att_id, "pdf")
    assert disk is not None and disk.exists()


def test_detach_one_leaves_the_others_mounted(sandbox):
    """chip 上的 × 只卸那一份（⛔ 不是「清空」的等价物）。

    变异：去掉 `detach()` 里那句 `q.filter(AgentAttachment.id.in_(ids))`
    ⇒ 传一份 id 也会把整条会话全卸掉 ⇒ 变红。
    """
    conv = _cid()
    st, a1 = _put(conv, name="一.pdf")
    _, a2 = _put(conv, name="二.pdf")

    assert st.detach([a1]) == 1
    assert [r["id"] for r in st.load()] == [a2]
    assert st.detached_ids() == [a1]
    # 顺序按上传先后（`load()` 的排序）—— 挂回之后位置不能变
    assert st.remount_all() == 1
    assert [r["id"] for r in st.load()] == [a1, a2]


def test_detach_all_is_not_detach_nothing(sandbox):
    """🔴 `None`（全部）与 `[]`（一份都不）**必须分得开**。

    合成一个入参，调用方传错不会有任何红灯 —— 而两者的后果差**一整条会话的注入内容**。
    变异：D2（见 `MUTATIONS`）。
    """
    conv = _cid()
    st, _ = _put(conv, name="一.pdf")
    _put(conv, name="二.pdf")

    assert st.detach([]) == 0, "空数组被当成了「全部卸下」"
    assert len(st.load()) == 2 and st.detached_ids() == []
    assert st.detach() == 2, "None 才是「全部」"


def test_detaching_twice_keeps_the_first_timestamp(sandbox):
    """🔴 重复点**不重新打戳**：第二次返回 0，且第一次的时间原样留着。

    为什么这条要紧：`detached_at` 的值就是"用户什么时候把它收起来的"这个事实本身
    （见模型里那段注释），而它没有第二个读面能对回来。
    变异：D3。
    """
    conv = _cid()
    st, a1 = _put(conv)

    assert st.detach([a1]) == 1
    first = _stamp(a1)
    assert first is not None, "没打上戳"

    assert st.detach([a1]) == 0, "已经卸下的又算了一次"
    assert _stamp(a1) == first, "第一次卸下的时间被改写了"
    assert st.detach() == 0, "「全部」也不该把已卸下的再算一遍"


def test_remount_counts_only_what_was_detached(sandbox):
    """🔴 「已挂回 N 份」的 N 必须**真的是这次挂回来的那几份**。

    变异：D4（把本会话所有行都 UPDATE 一遍 ⇒ N 变成"一共几份"）。
    """
    conv = _cid()
    st, a1 = _put(conv, name="一.pdf")
    _put(conv, name="二.pdf")
    _put(conv, name="三.pdf")

    assert st.detach([a1]) == 1
    assert st.remount_all() == 1, "N 不是「这次挂回了几份」"
    assert len(st.load()) == 3 and st.detached_ids() == []
    assert st.remount_all() == 0, "本来就没有卸下的（幂等）"


def test_detach_fails_closed_on_an_incomplete_scope(sandbox):
    """🔴 空作用域一律 fail-closed，且返回 **`None`**（⛔ 不是 `0`）。

    `(租户, "")` 在库里是一个**真实存在的桶**（不是"没有作用域"）；
    而回 `0` 会让端点以为"卸下成功了，只是没有可卸的"。变异：D5。
    """
    conv = _cid()
    st, a1 = _put_with_text(conv)

    assert _store(conv, user="").detach() is None
    assert _store(conv, user="").remount_all() is None
    assert _store("", user=USER).detach() is None
    assert _store("", user=USER).remount_all() is None
    # 🔴 上面四次失败调用**一份都不许动到**（这才是"fail-closed"的实质，
    # 而"返回了 None"只证明它嘴上说没做）
    assert st.load() and _stamp(a1) is None and st.detached_ids() == []


def test_detaching_a_foreign_id_is_silently_ignored(sandbox):
    """别人的附件 id 传进来：**少卸几份**（返回 0），⛔ 不是 400、也不是"卸掉了别人的"。

    归属判断只在 `_att_query` 那一处 —— 变异：把它换成裸 `session.query(AgentAttachment)`
    ⇒ 本条会把另一个用户的附件卸下 ⇒ 变红。
    """
    conv, other = _cid(), _cid()
    st, mine = _put(conv)
    _, theirs = _put(other, user="u2")

    assert st.detach([theirs]) == 0
    assert _stamp(theirs) is None, "把别人的附件动了"
    assert st.detach([mine]) == 1


def test_a_detached_file_still_shows_up_in_the_file_screen(sandbox):
    """🔴 **可见性那个作用域（「文件」屏）不滤 `detached_at`** —— 卸下是"这条对话别再读它"，
    ⛔ 不是"把它藏起来"。

    滤掉的表现：用户点一次「清空」，文件屏里那份忽然不见了 ⇒ 他会以为自己的文件被删了
    （而它其实好好的）。⚠️ 同时钉住**行里带着 `detached_at`**：没有它，文件屏就没法把
    "这份在该对话里已收起"标出来，用户只能看见文件在、不知道它已经不在上下文里。
    变异：D6 / D7。
    """
    conv = _cid()
    st, a1 = _put(conv, name="报告.pdf")
    assert st.detach() == 1

    out = A.list_for_user(TENANT, USER)
    assert [r["id"] for r in out["attachments"]] == [a1], "卸下的文件在文件屏里消失了"
    assert out["attachments"][0]["detached_at"] is not None, (
        "行里没有卸下的痕迹 —— 文件屏没法把它标出来")
    # ⚠️ 而**会话那条读路径**照旧看不见它（两条作用域的分界正在此）
    assert st.load() == []


def test_http_detach_is_not_a_delete(sandbox, _user, monkeypatch):
    """🔴 **本批的核心契约**：附件条那颗「清空」走的端点**什么都不删**。

    ⚠️ 这一段刻意走真 `TestClient`：store 那一层测不出"**哪个端点被接上了**" ——
    而这次事故的全部原因就是那颗按钮接错了端点。

    ⚠️ 判据有两半，缺一不可：`GET` 看不到它（不展示 / 不喂）＋ **下载还回得来**
    （⛔ 不是删除）。只测前一半的用例，在"端点其实还是调 DELETE"时**照样绿**。
    """
    _stub_features(monkeypatch, {"agent": True})
    c = _client()
    body = "正文内容".encode()
    out = _upload(c, [("说明.md", body)])
    conv, att = out["conversation_id"], out["results"][0]["attachment_id"]
    assert c.get(_url(conv)).json()["count"] == 1

    r = c.post(f"/api/v1/agent/attachments/{conv}/detach")
    assert r.status_code == 200, r.text
    assert r.json() == {"detached": 1, "conversation_id": conv}

    listed = c.get(_url(conv)).json()
    assert listed["count"] == 0 and listed["attachments"] == []
    assert listed["detached"] == 1, "附件条要拿它显示「已卸下 N 份 · 挂回」"

    # 🔴 这一半才是"≠ 删除"
    got = c.get(_url(conv, att))
    assert got.status_code == 200 and got.content == body, (
        "卸下之后下载不回来了 —— 那就是把「收起来」做成了「删掉」，正是本次事故")


def test_http_detach_one_then_remount_it_back(sandbox, _user, monkeypatch):
    """带 `{"ids": [...]}` 只卸那一份；`/remount` 挂回来（附件条那一行的入口）。

    变异：把 `remount_attachments` 里的 `remount_all()` 换成 `delete_all()`
    ⇒ 后一半（`count` 回到 2 且**下载仍回得来**）变红。
    """
    _stub_features(monkeypatch, {"agent": True})
    c = _client()
    out = _upload(c, [("一.md", b"a"), ("二.md", b"bb")])
    conv = out["conversation_id"]
    a1, a2 = (r["attachment_id"] for r in out["results"])

    r = c.post(f"/api/v1/agent/attachments/{conv}/detach", json={"ids": [a2]})
    assert r.status_code == 200 and r.json()["detached"] == 1
    assert [a["id"] for a in c.get(_url(conv)).json()["attachments"]] == [a1]

    r = c.post(f"/api/v1/agent/attachments/{conv}/remount")
    assert r.status_code == 200 and r.json() == {"remounted": 1, "conversation_id": conv}
    assert c.get(_url(conv)).json()["count"] == 2
    assert c.get(_url(conv, a2)).content == b"bb", "挂回来的是行、不是文件"
    # 幂等：本来就没有卸下的 ⇒ 0（⛔ 不是 2）
    assert c.post(f"/api/v1/agent/attachments/{conv}/remount").json()["remounted"] == 0


def test_http_detach_rejects_a_malformed_ids(sandbox, _user, monkeypatch):
    """`ids` 形状不对 ⇒ **400**，⛔ 别宽容成 `None`。

    宽容的后果是一次**静默降级**："我只要卸这一份"变成"全收起来"，而用户看到的
    只是文件全从输入框上方消失了 —— 与本次事故的症状**一模一样**。
    变异：删掉端点里那段 `isinstance` 校验 ⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True})
    c = _client()
    out = _upload(c, [("一.md", b"a"), ("二.md", b"bb")])
    conv = out["conversation_id"]

    for bad in ("abc", [1, 2], {"a": 1}):
        r = c.post(f"/api/v1/agent/attachments/{conv}/detach", json={"ids": bad})
        assert r.status_code == 400, f"{bad!r} 没被拒：{r.status_code}"
    # 🔴 三次坏请求之后**一份都没被卸下**（400 不是"拒一半"）
    after = c.get(_url(conv)).json()
    assert after["count"] == 2 and after["detached"] == 0, (
        f"坏请求动到了数据：count={after['count']} detached={after['detached']}")
    # ⚠️ 没有 `ids` 键 / 干脆没有请求体 ⇒ **全部卸下**（那颗「清空」的调法）
    assert c.post(f"/api/v1/agent/attachments/{conv}/detach").json()["detached"] == 2


def test_preview_text_reads_the_sidecar_not_the_bytes(sandbox, _user, monkeypatch):
    """「文件」屏右栏的预览读面：`GET …/{att}/text`（2026-10-07）。

    四条判据，每条都对应一个**会静默出错**的分支：

    | # | 形状 | 出错的样子 |
    |---|---|---|
    | ① | 有旁挂 ⇒ `has_text=true` 且文字**逐字**等于解析产物 | 预览排版对不上原文，而界面看着挺好 |
    | ② | **没有旁挂**（图片 / 扫描件 / 解析失败）⇒ 200 + `has_text=false` | 回 404 的话，界面只能把"这一份没有文字"显示成"文件没了" ⇒ 用户重传一遍 |
    | ③ | 超长 ⇒ `truncated=true` + 总字数，且**只回 `PREVIEW_MAX_CHARS` 那么长** | 静默截断：用户看着一段完整的话，不知道后面还有一半 |
    | ④ | 归属不对（别人的会话）⇒ **404** | 403 等于承认"这个 id 存在、只是不归你" |

    🔴 ① 那句 `==` 是本条的正身：**导出物**落库的 `text` 就是**模型写的那段原文**
    （`tools.py::_file_export`），上传件是解析出来的文字 —— 预览的全部价值就在于
    回吐的是**同一份**文字，⛔ 不是"再解析一遍刚生成的 docx"（那是有损的）。
    """
    _stub_features(monkeypatch, {"agent": True})
    c = _client()

    # ① 有旁挂的一份（`.md` 走文本解析 ⇒ `store()` 同时落 `{id}.parsed.txt`）
    body = "# 标题\n\n正文一段。\n"
    out = _upload(c, [("说明.md", body.encode())])
    conv, att = out["conversation_id"], out["results"][0]["attachment_id"]

    r = c.get(_url(conv, att) + "/text")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["has_text"] is True and d["text"].strip() == body.strip(), (
        f"预览回来的不是这份文件的文字：{d!r}")
    # ⚠️ 与 `body` 比的是 **`.strip()` 之后**：解析器自己会修掉首尾空白（那是它的口径），
    # 这条用例要判的是"回吐的是**同一份文字**"，⛔ 不是"解析器一个字节都不动"。
    assert d["chars"] == len(d["text"]) and d["truncated"] is False, d

    # ② 没有旁挂的一份（图片：`text=""` ⇒ 不落旁挂）
    out2 = _upload(c, [("照片.png", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")])
    att2 = out2["results"][0]["attachment_id"]
    r2 = c.get(_url(out2["conversation_id"], att2) + "/text")
    assert r2.status_code == 200, r2.text
    d2 = r2.json()
    assert d2["has_text"] is False and d2["text"] == "" and d2["chars"] == 0, (
        "「本来就没有文字」必须回 200 + has_text=false —— ⛔ 不是 404："
        f"回 404 界面就会把这一份显示成「文件没了」（实得 {r2.status_code} {d2!r}）")
    assert d2["truncated"] is False, d2

    # ③ 超长那一份：回吐长度必须**恰好**是 `min(总字数, 上限)`
    big = "字" * (A.PREVIEW_MAX_CHARS + 500)
    out3 = _upload(c, [("长文.txt", big.encode())])
    d3 = c.get(_url(out3["conversation_id"], out3["results"][0]["attachment_id"]) + "/text").json()
    assert len(d3["text"]) == min(d3["chars"], A.PREVIEW_MAX_CHARS), (
        f"超长回吐长度不对：chars={d3['chars']} len(text)={len(d3['text'])}")
    assert d3["truncated"] is (d3["chars"] > A.PREVIEW_MAX_CHARS), (
        "「截了」必须说出来 —— 静默截断时用户看着一段完整的话，"
        f"不知道后面还有一半（实得 {d3['truncated']}）")

    # ④ 别人的会话 ⇒ 404（与"附件不存在"同一句话：⛔ 别给 403）
    assert c.get(_url(_cid(), att) + "/text").status_code == 404
    assert c.get(_url(conv, _cid()) + "/text").status_code == 404
