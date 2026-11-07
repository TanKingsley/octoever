"""文件分享（匿名只读链接）—— `utils/file_share_store.py` + 两条公开端点。

设计口径（用户 2026-11-07 拍板）：
- **任何拿到链接的人**都能打开（sid 即凭证，128bit hex）；
- 时长是**预设几档**（1 小时 / 1 天 / 7 天 / 30 天 / 永久）；
- 分享页给**在线预览 + 下载**。

🔴 这里守三件会静默出错的事：
1. `expires_at` 的**三态**：NULL = 永久、未来 = 有效、过去 = 失效 ——
   把 NULL 当过期会让永久链接全打不开；
2. 公开面**不泄漏归属**（tenant / owner / 会话 / 附件 id 都不下发）；
3. **内联白名单**不含 `text/html` / `image/svg+xml`（它们能在本站源里执行脚本）；
   网页演示稿的预览走"取文本 + srcdoc 沙箱"，⛔ 不是让浏览器把响应当文档渲染。

⚠️ `data/` 根一律重定向到 `tmp_path`（同 `test_agent_attachments.py` 的 `sandbox`）。
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from octoever.agent import attachments as A
from octoever.utils import file_share_store as F

TENANT = "t-fs"
USER = "u1"


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "settings", SimpleNamespace(project_root=tmp_path))
    return tmp_path


def _conv() -> str:
    return uuid.uuid4().hex[:12]


def _attachment(conv_id: str, name: str = "报告.pdf", ext: str = "pdf",
                data: bytes = b"%PDF-1.4 hello") -> tuple[A.AgentAttachmentStore, str]:
    st = A.AgentAttachmentStore(TENANT, USER, conv_id)
    att_id = st.store(data=data, filename=name, ext=ext, kind="full",
                      text_chars=10, status="ready", error="")
    assert att_id
    return st, att_id


def _share(conv_id: str, att_id: str, *, name: str = "报告.pdf", ext: str = "pdf",
           hours: int = 24) -> dict:
    return F.create(TENANT, USER, conv_id, att_id, name, ext, 16, expire_hours=hours)


# ═══════════════════════════════════════════════════════════
#  存储层
# ═══════════════════════════════════════════════════════════

def test_created_link_is_readable_and_points_at_the_file(sandbox):
    conv, att = _conv(), None
    _st, att = _attachment(conv)
    rec = _share(conv, att)
    assert len(rec["id"]) == 32
    got = F.get(rec["id"])
    assert got and got["filename"] == "报告.pdf"
    path = F.path_for(got)
    assert path and path.exists() and path.read_bytes().startswith(b"%PDF")


def test_permanent_link_has_null_expiry_and_never_expires(sandbox, monkeypatch):
    """🔴 NULL = 永久。把它当"过期"的话，选「永久」的链接会**当场打不开**。"""
    conv = _conv()
    _st, att = _attachment(conv)
    rec = _share(conv, att, hours=0)
    assert rec["expires_at"] == ""
    monkeypatch.setattr(F, "_now", lambda: F.datetime.now() + timedelta(days=3650))
    assert F.get(rec["id"]) is not None


def test_expired_link_is_gone(sandbox, monkeypatch):
    conv = _conv()
    _st, att = _attachment(conv)
    rec = _share(conv, att, hours=1)
    monkeypatch.setattr(F, "_now", lambda: F.datetime.now() + timedelta(hours=2))
    assert F.get(rec["id"]) is None
    assert F.active_for(TENANT, conv, att) is None


def test_revoke_by_owner_only(sandbox):
    conv = _conv()
    _st, att = _attachment(conv)
    rec = _share(conv, att)
    assert F.revoke(TENANT, conv, att, owner="someone-else") == 0
    assert F.get(rec["id"]) is not None
    assert F.revoke(TENANT, conv, att, owner=USER) == 1
    assert F.get(rec["id"]) is None


def test_newest_active_link_wins(sandbox):
    conv = _conv()
    _st, att = _attachment(conv)
    first = _share(conv, att, hours=1)
    second = _share(conv, att, hours=24)
    got = F.active_for(TENANT, conv, att)
    assert got and got["id"] == second["id"] != first["id"]


def test_public_dict_hides_tenant_owner_and_ids(sandbox):
    conv = _conv()
    _st, att = _attachment(conv)
    pub = F.public_dict(_share(conv, att))
    assert set(pub) == {"id", "filename", "ext", "size_bytes", "content_type",
                        "preview", "inline", "text_preview", "render_pdf",
                        "expires_at"}
    assert not ({"tenant_id", "owner", "conversation_id", "attachment_id"} & set(pub))


def test_office_files_offer_a_text_preview_instead_of_download_only(sandbox):
    """用户 2026-11-07：「分享出去的文件都支持预览」。

    🔴 `preview == "download"` ⛔ **不等于没有预览**：docx 的原字节浏览器读不了，
    但上传时抠出来的全文（`{id}.parsed.txt`）够它显示成文字 ⇒ `text_preview` 必须为真。
    图片没有解析产物（`classify` 不解析图片）⇒ 这一位必须是假，⛔ 别拿空文本冒充。
    """
    conv = _conv()
    st = A.AgentAttachmentStore(TENANT, USER, conv)
    doc = st.store(data=b"PK\x03\x04docx", filename="方案.docx", ext="docx",
                   kind="full", text_chars=5, text="第一段\n第二段", status="ready")
    assert doc
    pub = F.public_dict(_share(conv, doc, name="方案.docx", ext="docx"))
    assert pub["preview"] == "download"
    assert pub["text_preview"] is True

    img = st.store(data=b"\x89PNG\r\n", filename="图.png", ext="png",
                   kind="image", text_chars=0, status="ready")
    assert img
    pub2 = F.public_dict(_share(conv, img, name="图.png", ext="png"))
    assert pub2["preview"] == "image"
    assert pub2["text_preview"] is False


def test_parsed_text_is_read_and_truncation_is_reported(sandbox, monkeypatch):
    """超过上限要**如实说**（`cut=True`），⛔ 静默截断。"""
    conv = _conv()
    st = A.AgentAttachmentStore(TENANT, USER, conv)
    att = st.store(data=b"PK\x03\x04xlsx", filename="表.xlsx", ext="xlsx",
                   kind="full", text_chars=6, text="abcdef", status="ready")
    rec = _share(conv, att, name="表.xlsx", ext="xlsx")
    assert F.parsed_text(rec) == ("abcdef", False)
    monkeypatch.setattr(F, "TEXT_MAX_CHARS", 4)
    assert F.parsed_text(rec) == ("abcd", True)


def test_file_path_rejects_traversal(sandbox):
    """🔴 路径只由记录拼；脏成分一律 `None`（⛔ 不是"试试看能不能读出来"）。"""
    assert A.shared_path(TENANT, "..", "abc", "pdf") is None
    assert A.shared_path(TENANT, "c1", "../etc", "pdf") is None
    assert A.shared_path(TENANT, "c1", "abc", "p/df") is None


def test_inline_whitelist_excludes_executable_types():
    """`text/html` 与 `image/svg+xml` 能在本站源里跑脚本 ⇒ ⛔ 永远只给下载。"""
    assert F.inline_ok("application/pdf")
    assert F.inline_ok("image/png")
    assert F.inline_ok("text/plain")
    assert not F.inline_ok("text/html")
    assert not F.inline_ok("image/svg+xml")
    assert F.preview_kind("演示.html", "html") == "html"


def test_deleting_the_attachment_removes_the_share(sandbox):
    """删文件必须连链接一起作废 —— 否则文件没了，"文件名 + 大小"的名片还挂在网上。"""
    conv = _conv()
    st, att = _attachment(conv)
    rec = _share(conv, att)
    assert F.get(rec["id"]) is not None
    assert st.delete(att) is True
    assert F.get(rec["id"]) is None


def test_clearing_the_conversation_removes_shares(sandbox):
    conv = _conv()
    st, att = _attachment(conv)
    rec = _share(conv, att)
    assert st.delete_all() == 1
    assert F.get(rec["id"]) is None


# ═══════════════════════════════════════════════════════════
#  公开端点（匿名：不带 Authorization）
# ═══════════════════════════════════════════════════════════

def _anon():
    from fastapi.testclient import TestClient
    from octoever.main import app

    return TestClient(app)


def test_public_metadata_and_raw_bytes_need_no_login(sandbox):
    conv = _conv()
    _st, att = _attachment(conv, data=b"%PDF-1.4 shared-bytes")
    sid = _share(conv, att)["id"]
    c = _anon()
    r = c.get(f"/api/v1/file-shares/{sid}")
    assert r.status_code == 200
    d = r.json()
    assert d["filename"] == "报告.pdf" and "tenant_id" not in d
    raw = c.get(f"/api/v1/file-shares/{sid}/raw")
    assert raw.status_code == 200
    assert raw.content == b"%PDF-1.4 shared-bytes"
    assert raw.headers["cache-control"] == "no-store"


def test_html_is_never_inlined(sandbox):
    """`.html` 只能下载；就算调用方传 `inline=1` 也不许内联（源里执行脚本）。"""
    conv = _conv()
    _st, att = _attachment(conv, name="演示.html", ext="html", data=b"<h1>x</h1>")
    sid = _share(conv, att, name="演示.html", ext="html")["id"]
    r = _anon().get(f"/api/v1/file-shares/{sid}/raw?inline=1")
    assert r.status_code == 200
    assert r.headers["content-disposition"].startswith("attachment")


def test_pdf_can_be_inlined(sandbox):
    conv = _conv()
    _st, att = _attachment(conv)
    sid = _share(conv, att)["id"]
    r = _anon().get(f"/api/v1/file-shares/{sid}/raw?inline=1")
    assert r.headers["content-disposition"].startswith("inline")


def test_expired_link_404s(sandbox, monkeypatch):
    conv = _conv()
    _st, att = _attachment(conv)
    sid = _share(conv, att, hours=1)["id"]
    monkeypatch.setattr(F, "_now", lambda: F.datetime.now() + timedelta(hours=2))
    c = _anon()
    assert c.get(f"/api/v1/file-shares/{sid}").status_code == 404
    assert c.get(f"/api/v1/file-shares/{sid}/raw").status_code == 404


def test_missing_file_404s_even_if_the_record_survives(sandbox):
    """行在、文件不在（磁盘被清过）⇒ 404，⛔ 500。"""
    conv = _conv()
    st, att = _attachment(conv)
    sid = _share(conv, att)["id"]
    st.path_of(att, "pdf").unlink()
    r = _anon().get(f"/api/v1/file-shares/{sid}/raw")
    assert r.status_code == 404


def test_office_files_are_readable_as_plain_text(sandbox):
    """`?as=text` 发解析产物 —— 匿名面也能把一个 docx 看成文字。"""
    conv = _conv()
    st = A.AgentAttachmentStore(TENANT, USER, conv)
    att = st.store(data=b"PK\x03\x04docx", filename="方案.docx", ext="docx",
                   kind="full", text_chars=7, text="一\n二\n三", status="ready")
    sid = _share(conv, att, name="方案.docx", ext="docx")["id"]
    r = _anon().get(f"/api/v1/file-shares/{sid}/raw?as=text")
    assert r.status_code == 200
    assert r.text == "一\n二\n三"
    assert r.headers["content-type"].startswith("text/plain")
    assert r.headers["cache-control"] == "no-store"


def test_text_preview_404s_when_the_file_has_no_parsed_text(sandbox):
    """没有产物（图片 / 解析失败）⇒ 404 —— 页面据此说"只能下载"，
    ⛔ 不是把空文本当成"预览成功"。"""
    conv = _conv()
    _st, att = _attachment(conv, name="图.png", ext="png", data=b"\x89PNG\r\n")
    sid = _share(conv, att, name="图.png", ext="png")["id"]
    assert _anon().get(f"/api/v1/file-shares/{sid}/raw?as=text").status_code == 404


def test_pdf_preview_is_refused_for_types_that_cannot_render(sandbox):
    """⛔ 别让调用方拿 `as=pdf` 去烧 soffice 转一份 pdf / 图片。"""
    conv = _conv()
    _st, att = _attachment(conv)
    sid = _share(conv, att)["id"]
    r = _anon().get(f"/api/v1/file-shares/{sid}/raw?as=pdf")
    assert r.status_code == 400


def test_pptx_can_be_served_as_pdf_when_the_engine_is_there(sandbox, monkeypatch):
    """pptx 的**保真**预览走 `?as=pdf`；`/prepare` 先转、页面再挂 iframe。"""
    from octoever.utils import office_render

    conv = _conv()
    st = A.AgentAttachmentStore(TENANT, USER, conv)
    att = st.store(data=b"PK\x03\x04pptx", filename="汇报.pptx", ext="pptx",
                   kind="full", text_chars=2, text="标题", status="ready")
    sid = _share(conv, att, name="汇报.pptx", ext="pptx")["id"]

    def fake_ensure(src, out):
        out.write_bytes(b"%PDF-1.4 rendered")

    monkeypatch.setattr(office_render, "ensure_pdf", fake_ensure)
    monkeypatch.setattr(office_render, "soffice_path", lambda: "/usr/bin/soffice")

    pub = _anon().get(f"/api/v1/file-shares/{sid}").json()
    assert pub["render_pdf"] is True and pub["text_preview"] is True

    assert _anon().get(f"/api/v1/file-shares/{sid}/prepare").json()["ok"] is True
    r = _anon().get(f"/api/v1/file-shares/{sid}/raw?as=pdf")
    assert r.status_code == 200
    assert r.content == b"%PDF-1.4 rendered"
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("inline")


def test_prepare_reports_unsupported_instead_of_500(sandbox):
    """`/prepare` 是 JSON 结论面：转不出来走 **200 + ok:false**（⛔ 5xx）。"""
    conv = _conv()
    _st, att = _attachment(conv)
    sid = _share(conv, att)["id"]
    r = _anon().get(f"/api/v1/file-shares/{sid}/prepare")
    assert r.status_code == 200
    assert r.json()["ok"] is False


def test_share_page_fills_the_viewport_and_keeps_an_honest_fallback():
    """分享页 = 手动写的单文件（无构建）—— 只钉三件会静默退化的形状：

    ① 视口铺满（用户：「预览页面能不能占据屏幕大点」）；
    ② 原字节读不了的档走 `?as=text`，pptX 先问 `/prepare`；
    ③ 文本预览必须**写明版式不保留**（把它说成"预览"就是撒谎）。
    """
    html = (Path(__file__).resolve().parents[1]
            / "src/octoever/static/fileshare.html").read_text()
    assert "100dvh" in html
    assert "max-width:980px" not in html  # 旧版是 980 居中的窄卡片
    assert "?as=text" in html
    assert "'/prepare'" in html
    assert "版式" in html and "没有保留" in html


def test_share_page_renders_markdown_behind_both_xss_passes():
    """用户 2026-11-07：「markdown 分享出去之后还能看到渲染后的效果吗」。

    🔴 渲染面同时是一道 XSS 面（分享链接谁都能开，文件内容来自上传者）：
    ① 源文本的 `<` 必须先转义；② 再用 DOMPurify 净化（拦 `javascript:` 这类
    **不含 `<`** 的 URL 注入）。⛔ 少了任何一道，另一道都拦不全。
    且库只能走仓库自带的（CSP `script-src 'self'`，⛔ CDN）。
    """
    html = (Path(__file__).resolve().parents[1]
            / "src/octoever/static/fileshare.html").read_text()
    assert "/js/lib/marked/marked.min.js" in html
    assert "/js/lib/dompurify/purify.min.js" in html
    assert "replace(/</g, '&lt;')" in html
    assert "DOMPurify.sanitize" in html
    assert "isMarkdown" in html
    # 渲染失败必须退成纯文本，⛔ 白屏
    assert "art.textContent = md.text" in html


def test_share_page_renders_docx_locally_with_vendored_libs():
    """用户分享 `.docx` 后只看到"版式不保留"的文字 ⇒ Word 改成页内真排版。

    🔴 走 **docx-preview**（与「文件」屏同一个库），库必须是**仓库自带**的两份：
    先 jszip、再 docx-preview —— 后者在**加载时**读 `window.JSZip`，顺序反了就
    只会在运行时抛"JSZip is not a constructor"，屏上退成纯文字、看着像"没做"。
    🔴 这条路不依赖服务器装 LibreOffice（生产镜像是没有的）。
    """
    root = Path(__file__).resolve().parents[1]
    html = (root / "src/octoever/static/fileshare.html").read_text()
    jszip = "/js/lib/jszip/jszip.min.js"
    docx = "/js/lib/docx-preview/docx-preview.min.js"
    assert jszip in html and docx in html
    assert html.index(jszip) < html.index(docx)   # 加载顺序是契约
    assert "renderAsync" in html and "useBase64URL: true" in html
    assert (root / "src/octoever/static/js/lib/jszip/jszip.min.js").exists()
    assert (root / "src/octoever/static/js/lib/docx-preview/docx-preview.min.js").exists()


# ═══════════════════════════════════════════════════════════
#  登录面：创建 / 读 / 撤销（`routes_agent.py` 那三条）
# ═══════════════════════════════════════════════════════════

@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-file-share-0123456789"
    yield
    _config.settings.jwt_secret = ""


@pytest.fixture
def _user(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create(USER, "User@12345", TENANT, role="analyst")


def _authed():
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.main import app

    return TestClient(app, headers={
        "Authorization": f"Bearer {create_token(USER, TENANT, 'analyst')}"})


def _stub_agent(monkeypatch):
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features", lambda _tid: {"agent": True})


def _upload_one(c, name: str = "报告.pdf",
                data: bytes = b"%PDF-1.4 endpoint") -> tuple[str, str]:
    """传一份文件 —— ⚠️ 不预设会话：`conversation_id` 留空由服务端懒建
    （先建一个假 id 会被 `owns()` 判 404）。返回 `(conv_id, attachment_id)`。"""
    r = c.post("/api/v1/agent/attachments", data={"conversation_id": ""},
               files=[("files", (name, data, "application/octet-stream"))])
    assert r.status_code == 200, r.text
    body = r.json()
    rows = body["results"]
    assert body.get("conversation_id") and rows and rows[0].get("attachment_id")
    return body["conversation_id"], rows[0]["attachment_id"]


def test_endpoint_creates_reads_and_revokes_the_link(sandbox, _user, monkeypatch):
    """一次完整往返：建（永久）⇒ 匿名打开 ⇒ 撤销 ⇒ 匿名 404。"""
    _stub_agent(monkeypatch)
    c = _authed()
    conv, att = _upload_one(c)
    base = f"/api/v1/agent/attachments/{conv}/{att}/share"

    assert c.get(base).json()["share"] is None
    r = c.post(base, json={"expire_hours": 0})
    assert r.status_code == 200, r.text
    share = r.json()["share"]
    assert share["url"] == f"/fs/{share['id']}"
    assert share["expires_at"] == ""      # 10 = 永久
    assert c.get(base).json()["share"]["id"] == share["id"]

    anon = _anon()
    assert anon.get(f"/api/v1/file-shares/{share['id']}").status_code == 200
    assert c.delete(base).json()["revoked"] == 1
    assert anon.get(f"/api/v1/file-shares/{share['id']}").status_code == 404


def test_endpoint_rejects_bad_durations_and_foreign_conversations(sandbox, _user, monkeypatch):
    _stub_agent(monkeypatch)
    c = _authed()
    conv, att = _upload_one(c)
    base = f"/api/v1/agent/attachments/{conv}/{att}/share"
    assert c.post(base, json={"expire_hours": -1}).status_code == 400
    assert c.post(base, json={"expire_hours": 24 * 400}).status_code == 400
    assert c.post(base, json={"expire_hours": "abc"}).status_code == 400
    # 别人的会话 / 不存在的附件：一律 404（⛔ 403 —— 403 等于承认 id 存在）
    assert c.get(f"/api/v1/agent/attachments/{_conv()}/{att}/share").status_code == 404
    assert c.get(f"/api/v1/agent/attachments/{conv}/nope/share").status_code == 404


def test_creating_a_link_requires_login(sandbox, _user, monkeypatch):
    _stub_agent(monkeypatch)
    c = _authed()
    conv, att = _upload_one(c)
    r = _anon().post(f"/api/v1/agent/attachments/{conv}/{att}/share",
                     json={"expire_hours": 24})
    assert r.status_code in (401, 403)


def test_share_management_lists_and_deletes_file_links(sandbox, _user, monkeypatch):
    """「分享管理」那一屏必须**看得见也删得掉**文件分享（用户 2026-11-07 报的）。
    两类记录的打开地址不同 ⇒ 列表里每条都得带 `url`（⛔ 前端按 id 自己拼）。"""
    _stub_agent(monkeypatch)
    c = _authed()
    conv, att = _upload_one(c)
    base = f"/api/v1/agent/attachments/{conv}/{att}/share"
    sid = c.post(base, json={"expire_hours": 24}).json()["share"]["id"]

    rows = c.get("/api/v1/shares/list").json()
    mine = [r for r in rows if r["id"] == sid]
    assert mine and mine[0]["kind"] == "file"
    assert mine[0]["question"] == "报告.pdf"
    assert mine[0]["url"] == f"/fs/{sid}"

    assert c.delete(f"/api/v1/file-shares/{sid}").status_code == 200
    assert _anon().get(f"/api/v1/file-shares/{sid}").status_code == 404
    assert all(r["id"] != sid for r in c.get("/api/v1/shares/list").json())


def test_share_management_ui_branches_by_kind():
    """门户「分享管理」必须按 `kind` 选**删除端点**与**打开地址**。

    🔴 静默失效：文件分享若被当成卡片，删除打 `/api/v1/shares/{id}` 会 404、而
    `del` 吞掉异常 ⇒ 列表刷新后那条"消失"了，链接**却还能打开**；复制也是把
    `/fs/{sid}` 拼成 `/share/{sid}` ⇒ 收件人打开是 404。
    """
    src = (Path(__file__).resolve().parents[1]
           / "src/octoever/static/js/app.js").read_text()
    assert "s.kind==='file' ? '/api/v1/file-shares/'+s.id" in src
    assert "s.url||'/share/'+s.id" in src
    assert "k==='file'?'文件'" in src


def test_share_management_cannot_delete_another_tenants_link(sandbox, _user, monkeypatch):
    """管理列表按**租户**删：别的空间拿到 sid 也只能 404，链接照旧有效。"""
    _stub_agent(monkeypatch)
    c = _authed()
    conv, att = _upload_one(c)
    sid = c.post(f"/api/v1/agent/attachments/{conv}/{att}/share",
                 json={"expire_hours": 24}).json()["share"]["id"]

    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    UserStore().create("u-other", "User@12345", "t-other", role="analyst")
    other = TestClient(app, headers={
        "Authorization": f"Bearer {create_token('u-other', 't-other', 'analyst')}"})
    assert other.delete(f"/api/v1/file-shares/{sid}").status_code == 404
    assert _anon().get(f"/api/v1/file-shares/{sid}").status_code == 200
