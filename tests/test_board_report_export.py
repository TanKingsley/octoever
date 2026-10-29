"""看板报告导出 → **真** docx/pdf（BR-6）。

## 这个文件守的是什么

前端那两颗按钮原来是**假的**：
· 「PDF」= `window.open(一份 HTML); w.print()` ⇒ 弹打印对话框，**一个字节都没落盘**；
· 「Word」= 把 HTML 存成 `.doc` ⇒ 后缀是 Word，内容是网页。
两个都叫「下载」，所以用户点完只会去下载目录找 —— 找不到，而页面全绿。

现在的分工：前端只负责**画图**（echarts 在浏览器里跑，服务端没有它），
文件由服务端 `doc_export.export()` 出（全仓唯一验过中文/表格/字体的渲染器）。

四条判据打的是四类**静默**失败：
① 出的是不是真文件（魔术字节，⛔ 不看后缀、⛔ 不信 `Content-Type`）；
② 授权**先于**载荷（否则坏载荷 400 vs 正常 404 就是一个存在性探针）；
③ 图表按**魔术字节**认（`data:image/png` 前缀 + 别的字节 ⇒ 一份打开是坏图的文件）；
④ 没带图的占位符**原样留着**（⛔ 悄悄删掉 ⇒ 读者以为本来就没有这张图）。
"""
from __future__ import annotations

import base64
import io
import re
import zipfile

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

USERS = [("admin", "admin"), ("editor1", "editor"), ("viewer1", "viewer")]

#: 1×1 的真 PNG（⛔ 不要用别的后缀/文本冒充 —— 这个文件本身就在钉魔术字节）
_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
_PNG_URI = "data:image/png;base64," + base64.b64encode(_PNG).decode()

_MD = """# 案件趋势

## 总体情况

本月立案 1,204 件。

[图表:c1]
"""


@pytest.fixture
def tokens():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-board-export"
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    for u, role in USERS:
        UserStore().create(u, "Board@12345", "default", role=role)
    return {u: create_token(u, "default", r) for u, r in USERS}


@pytest.fixture
def client(tokens):
    def _c(role: str):
        return TestClient(app, headers={"Authorization": f"Bearer {tokens[role]}"})
    return _c


@pytest.fixture
def team_board(client):
    """editor1 的 team 看板（viewer1 也能看见）。"""
    r = client("editor1").post("/api/v1/boards", json={"name": "导出测试看板"})
    assert r.status_code == 200
    return r.json()["id"]


@pytest.fixture
def private_board(client):
    """admin 的 role 看板：只有 admin 能看。"""
    r = client("admin").post("/api/v1/boards", json={
        "name": "机密看板", "visibility": "role", "visible_roles": ["admin"]})
    assert r.status_code == 200
    return r.json()["id"]


def _export(c, bid: str, **body):
    payload = {"format": "docx", "title": "案件趋势", "markdown": _MD}
    payload.update(body)
    return c.post(f"/api/v1/boards/{bid}/report/export", json=payload)


def _docx_xml(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read("word/document.xml").decode("utf-8", "ignore")


# ═══════════════════════════════════════════════════════════
# ① 出的是**真文件**
# ═══════════════════════════════════════════════════════════
class TestRealFile:
    def test_docx_is_a_real_zip_not_html_renamed(self, client, team_board):
        """`.docx` 必须是 ZIP（`PK\\x03\\x04`），且带 `word/document.xml`。

        🔴 旧实现把 HTML 存成 `.doc` —— 判据若只看后缀或 `Content-Type`，两种都绿。
        """
        r = _export(client("editor1"), team_board)
        assert r.status_code == 200, r.text
        assert r.content[:4] == b"PK\x03\x04", "导出的不是 ZIP —— 又是一份 HTML 改后缀"
        assert b"application/vnd.openxmlformats" in r.headers["content-type"].encode()
        xml = _docx_xml(r.content)
        assert "案件趋势" in xml and "1,204" in xml, "正文的标题/数字没进文档"

    def test_filename_is_rfc5987_encoded(self, client, team_board):
        """中文文件名走 `filename*=UTF-8''…`，且 ASCII 兜底那份⛔ 不许混进中文。"""
        r = _export(client("editor1"), team_board, title="案件趋势报告")
        cd = r.headers["content-disposition"]
        assert "attachment" in cd
        m = re.search(r"filename\*=UTF-8''([^;]+)", cd)
        assert m, "没有 RFC 5987 文件名 ⇒ 中文标题到浏览器就是乱码"
        from urllib.parse import unquote

        assert "案件趋势报告" in unquote(m.group(1))
        plain = re.search(r'filename="([^"]*)"', cd)
        assert plain and plain.group(1).isascii(), "ASCII 兜底那份里有中文（老浏览器会炸）"

    def test_pdf_is_a_real_pdf(self, client, team_board):
        from octoever.utils.doc_export import _missing

        if _missing("pdf"):
            pytest.skip("本机没装 pymupdf（docs extras）")
        r = _export(client("editor1"), team_board, format="pdf")
        assert r.status_code == 200, r.text
        assert r.content[:5] == b"%PDF-", "发出去的不是 PDF 字节流"
        assert r.headers["content-type"] == "application/pdf"


# ═══════════════════════════════════════════════════════════
# ② 授权**先于**载荷
# ═══════════════════════════════════════════════════════════
class TestAuthOrder:
    def test_the_denial_does_not_depend_on_the_payload(self, client, private_board):
        """看不见这份看板时，**坏载荷与好载荷拿到的是同一个码**（本仓口径 = 403）。

        🔴 顺序反了（先验载荷）时：坏载荷 ⇒ 400、好载荷 ⇒ 403 —— 两个码之差
        就是一个"这个 id 背后有没有东西"的探针，"看不见"这件事本身也被说漏了。
        """
        bad = _export(client("viewer1"), private_board, format="nope")
        good = _export(client("viewer1"), private_board)
        assert bad.status_code == good.status_code == 403
        assert bad.status_code != 400, "坏载荷先被校验了 ⇒ 越权者可以用它探存在性"

    def test_a_missing_board_is_404_not_500(self, client):
        assert _export(client("admin"), "does-not-exist").status_code == 404

    def test_a_viewer_of_a_team_board_may_export(self, client, team_board):
        """能看见就能导出：导出不放大任何他屏上已经看得见的东西。"""
        assert _export(client("viewer1"), team_board).status_code == 200


# ═══════════════════════════════════════════════════════════
# ③ 载荷形状
# ═══════════════════════════════════════════════════════════
class TestPayloadGates:
    def test_unsupported_format_is_400_not_a_silent_docx(self, client, team_board):
        r = _export(client("editor1"), team_board, format="exe")
        assert r.status_code == 400
        assert "docx" in r.json()["detail"], "报错里没写可用格式 ⇒ 用户只能猜"

    def test_empty_markdown_is_400(self, client, team_board):
        assert _export(client("editor1"), team_board, markdown="   ").status_code == 400

    def test_too_much_markdown_is_400(self, client, team_board):
        r = _export(client("editor1"), team_board, markdown="字" * 200_001)
        assert r.status_code == 400

    def test_not_png_bytes_are_rejected_by_magic_not_by_prefix(self, client, team_board):
        """`data:image/png;base64,` 前缀 + **别的内容** ⇒ 400（⛔ 放进去等它打开是坏图）。"""
        fake = "data:image/png;base64," + base64.b64encode(b"<html>not a png</html>").decode()
        r = _export(client("editor1"), team_board, images={"c1": fake})
        assert r.status_code == 400
        assert "c1" in r.json()["detail"], "报错没点名是哪张卡 ⇒ 用户不知道换哪一张"

    def test_bad_base64_is_400(self, client, team_board):
        r = _export(client("editor1"), team_board, images={"c1": "data:image/png;base64,@@@@"})
        assert r.status_code == 400

    def test_an_oversized_image_is_400(self, client, team_board):
        big = _PNG + b"\x00" * (4 * 1024 * 1024)
        r = _export(client("editor1"), team_board,
                    images={"c1": "data:image/png;base64," + base64.b64encode(big).decode()})
        assert r.status_code == 400

    def test_too_many_images_is_400(self, client, team_board):
        imgs = {f"c{i}": _PNG_URI for i in range(41)}
        assert _export(client("editor1"), team_board, images=imgs).status_code == 400


# ═══════════════════════════════════════════════════════════
# ④ 图表真正进了文档 / 没图的占位符如实留着
# ═══════════════════════════════════════════════════════════
class TestChartEmbedding:
    def test_the_chart_lands_in_the_document(self, client, team_board):
        r = _export(client("editor1"), team_board, images={"c1": _PNG_URI})
        assert r.status_code == 200, r.text
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            names = z.namelist()
        assert any(n.startswith("word/media/") for n in names), "图没进 docx"
        assert "[图表:c1]" not in _docx_xml(r.content), "占位符还在 ⇒ 图没被替换"

    def test_a_missing_chart_leaves_the_placeholder_instead_of_deleting_it(self, client, team_board):
        """没带图 ⇒ 文档里**留着** `[图表:c1]`。

        🔴 静默删掉会把"这次没画出来"变成"这里本来就没有图" —— 同一份文档，
        两种读法，而读者不会追问。
        """
        r = _export(client("editor1"), team_board)
        assert r.status_code == 200
        assert "[图表:c1]" in _docx_xml(r.content), "占位符被悄悄删了"

    def test_raw_base64_without_the_data_uri_prefix_also_works(self, client, team_board):
        r = _export(client("editor1"), team_board,
                    images={"c1": base64.b64encode(_PNG).decode()})
        assert r.status_code == 200, r.text


MUTATIONS = [
    ("BE1 先验载荷再判授权 ⇒ 越权者能拿 400/404 之差探看板是否存在",
     "src/octoever/api/routes_crud_userdata.py",
     '    # ① 授权先于一切（见 docstring「存在性探针」）',
     '    if str(req.get("format") or "").strip().lower() not in _BOARD_EXPORT_FORMATS:\n'
     '        raise HTTPException(status_code=400, detail="bad format")\n'
     '    # ① 授权先于一切（见 docstring「存在性探针」）',
     "tests/test_board_report_export.py::TestAuthOrder::test_the_denial_does_not_depend_on_the_payload"),

    ("BE2 不按魔术字节认图 ⇒ 伪 PNG 进文档后打开是坏图",
     "src/octoever/api/routes_crud_userdata.py",
     "    if not blob.startswith(_PNG_MAGIC):",
     "    if False:",
     "tests/test_board_report_export.py::TestPayloadGates::test_not_png_bytes_are_rejected_by_magic_not_by_prefix"),

    ("BE3 占位符替换成空串 ⇒ 图没进文档、原位也没了任何痕迹",
     "src/octoever/api/routes_crud_userdata.py",
     '        body = body.replace(f"[图表:{cid}]", f"\\n\\n![]({key})\\n\\n")',
     '        body = body.replace(f"[图表:{cid}]", "")',
     "tests/test_board_report_export.py::TestChartEmbedding::test_the_chart_lands_in_the_document"),

    ("BE7 收尾时把**剩下的**占位符一并抹掉 ⇒ 「这次没画出来」变成「本来就没有」",
     "src/octoever/api/routes_crud_userdata.py",
     "    from ..utils.doc_export import ExportError, export, suggested_name",
     '    import re as _re\n'
     '    body = _re.sub(r"\\[图表:[^\\]]+\\]", "", body)\n'
     "    from ..utils.doc_export import ExportError, export, suggested_name",
     "tests/test_board_report_export.py::TestChartEmbedding::"
     "test_a_missing_chart_leaves_the_placeholder_instead_of_deleting_it"),

    ("BE4 ASCII 兜底文件名带上中文 ⇒ 老浏览器下载时炸（或文件名乱码）",
     "src/octoever/api/routes_crud_userdata.py",
     '                f"attachment; filename=\\"board-report.{fmt}\\"; "',
     '                f"attachment; filename=\\"{filename}.{fmt}\\"; "',
     "tests/test_board_report_export.py::TestRealFile::test_filename_is_rfc5987_encoded"),

    ("BE5 图片上限失真 ⇒ 一张大图能把单次请求撑到几份拷贝",
     "src/octoever/api/routes_crud_userdata.py",
     "    if len(blob) > _BOARD_EXPORT_MAX_IMAGE_BYTES:",
     "    if len(blob) > 10**9:",
     "tests/test_board_report_export.py::TestPayloadGates::test_an_oversized_image_is_400"),

    ("BE6 图表数上限失真 ⇒ 40+ 张卡一起塞进一份文档",
     "src/octoever/api/routes_crud_userdata.py",
     "    if len(raw_images) > _BOARD_EXPORT_MAX_IMAGES:",
     "    if False:",
     "tests/test_board_report_export.py::TestPayloadGates::test_too_many_images_is_400"),
]
