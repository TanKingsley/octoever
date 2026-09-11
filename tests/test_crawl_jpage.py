"""Jpage 政务模板内嵌 XML 列表预处理（crawl/jpage.py）单元测试。

重点不在「能解出正常页面」，而在**每一条失败路径都必须 fail-open**（返回 (None, reason) 而非抛错），
以及 `no_xml_script`（正常页面）与 `bad_xml`（真异常）的区分 —— 调用方靠它决定要不要告警。
"""

import pytest

from octoever.crawl.jpage import extract_embedded_list

RECORD_A = '<li class="item"><a href="/zwgk/t1.html">第一条</a></li>'
RECORD_B = '<li class="item"><a href="/zwgk/t2.html">第二条</a></li>'


def _page(xml: str, *, type_: str = "text/xml") -> str:
    return f'<html><body><div class="list"></div><script type="{type_}">{xml}</script></body></html>'


XML_OK = f"<recordset><record><![CDATA[{RECORD_A}]]></record><record><![CDATA[{RECORD_B}]]></record></recordset>"


class TestExtractEmbeddedList:
    def test_basic_cdata_html_preserved(self):
        virtual, info = extract_embedded_list(_page(XML_OK))
        assert info["matched"] is True
        assert info["reason"] == "ok"
        assert info["records"] == 2
        # 片段逐字节保留（CDATA 标记已被 XML 解析器吃掉，留下的是内部 HTML）
        assert RECORD_A in virtual and RECORD_B in virtual

    def test_result_is_parseable_and_links_extractable(self):
        """派生文档必须能被既有选择器引擎直接用 —— 这正是「复用不改引擎」的前提。"""
        from octoever.crawl.parser import extract_links

        virtual, _ = extract_embedded_list(_page(XML_OK))
        assert extract_links(virtual, "li.item a", "http://x/") == [
            "http://x/zwgk/t1.html", "http://x/zwgk/t2.html"]

    @pytest.mark.parametrize("type_", [
        "text/xml", "TEXT/XML", "text/xml; charset=utf-8", "text/xml;charset=utf-8",
        " application/xml ", "application/xml;charset=UTF-8",
    ])
    def test_type_variants_match(self, type_):
        virtual, info = extract_embedded_list(_page(XML_OK, type_=type_))
        assert info["matched"] is True, f"type={type_!r} 应被识别"

    @pytest.mark.parametrize("type_", ["text/javascript", "application/json", "text/html", ""])
    def test_other_script_types_ignored(self, type_):
        """非 XML 的 script（含无 type）不得触发 —— 否则普通页会被误判成 Jpage。"""
        virtual, info = extract_embedded_list(_page(XML_OK, type_=type_))
        assert virtual is None
        assert info["reason"] == "no_xml_script"

    def test_no_script_is_silent_reason(self):
        """普通页面（99% 的情形）：必须给出 no_xml_script，调用方据此**不告警**。"""
        virtual, info = extract_embedded_list('<html><body><ul><li><a href="/a">a</a></li></ul></body></html>')
        assert virtual is None
        assert info["matched"] is False
        assert info["reason"] == "no_xml_script"

    def test_multiple_scripts_picks_xml_one(self):
        body = ('<html><body>'
                '<script type="text/javascript">var a=1;</script>'
                f'<script type="text/xml">{XML_OK}</script>'
                '</body></html>')
        virtual, info = extract_embedded_list(body)
        assert info["matched"] is True and info["records"] == 2

    def test_broken_xml_never_throws_and_never_invents_links(self):
        """有 text/xml 却解不出来 = 真异常 → 调用方 WARN（reason != ok）。

        注意 `recover=True` 会**尽力修**：`<recordset><record>oops</recordset>` 这类轻微破损可能被修成
        一个只有裸文本的 record。这是有意的（政务模板偶有不规范，硬失败会把用户卡死），代价是此时
        `reason` 仍是 ok。契约取严：**无论修不修得动，都不得抛错、也不得凭空造出链接** —— 真破损最终
        表现为 0 链接（与改动前的静默 0 命中同结果，不额外劣化）。
        """
        from octoever.crawl.parser import extract_links

        for bad in ("<recordset><record>oops</recordset>", "<recordset><record><li>x</li>"):
            virtual, info = extract_embedded_list(_page(bad))
            if virtual is None:
                assert info["reason"] in ("bad_xml", "no_records")
            else:
                assert extract_links(virtual, "li.item a", "http://x/") == []

    def test_bad_xml_reason_reachable(self):
        """`bad_xml` 确实可达（空 XML 体）：调用方据此把「有 script 却解不出」判为异常。"""
        virtual, info = extract_embedded_list(_page("   "))
        assert virtual is None
        assert info["reason"] == "bad_xml"

    def test_xml_without_record_reports_no_records(self):
        virtual, info = extract_embedded_list(_page("<root><item>x</item></root>"))
        assert virtual is None
        assert info["reason"] == "no_records"

    def test_empty_body(self):
        for b in ("", "   ", None):
            virtual, info = extract_embedded_list(b or "")
            assert virtual is None and info["reason"] == "empty_body"

    def test_json_body_not_misdetected(self):
        """JSON 接口响应体不得被当作 HTML 页误判（JSON 列表源走自己的分支）。"""
        virtual, info = extract_embedded_list('{"data": [{"url": "/a.html"}]}')
        assert virtual is None
        assert info["reason"] == "no_xml_script"

    def test_absolute_record_path_not_required(self):
        """宽容路径：包裹层数不一的模板（record 直接挂在根下）也要认。"""
        xml = f"<root><record><![CDATA[{RECORD_A}]]></record></root>"
        virtual, info = extract_embedded_list(_page(xml))
        assert info["matched"] is True and info["records"] == 1

    def test_xml_declaration_stripped(self):
        """带 XML 声明（尤其声明了非 utf-8 编码）的模板：声明必须剥掉，否则编码口径打架。"""
        xml = '<?xml version="1.0" encoding="gb2312"?>' + XML_OK
        virtual, info = extract_embedded_list(_page(xml))
        assert info["matched"] is True and info["records"] == 2
        assert "第一条" in virtual

    def test_xxe_entity_not_resolved(self):
        """安全：外部实体绝不解析（resolve_entities=False + no_network=True）。

        两种形态都覆盖：实体引用在 CDATA 内（XML 层本就不展开）与**在 CDATA 外**（若不设防会真去读文件）。
        """
        outside = ('<recordset><record>&xxe;</record></recordset>')
        page = _page('<!DOCTYPE r [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>' + outside)
        virtual, info = extract_embedded_list(page)
        # 要么整体判失败（recover 后无有效 record），要么留下未展开的实体名——绝不能出现 passwd 内容
        if virtual is not None:
            assert "root:" not in virtual and "/bin/" not in virtual

        inside = ('<recordset><record><![CDATA[<li>]]>&xxe;<![CDATA[</li>]]></record></recordset>')
        page2 = _page('<!DOCTYPE r [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>' + inside)
        v2, _ = extract_embedded_list(page2)
        if v2 is not None:
            assert "root:" not in v2

    def test_lxml_missing_is_fail_open(self, monkeypatch):
        """无 lxml 环境：整个特性静默失效，绝不抛错（与 parser 的降级纪律一致）。"""
        import builtins

        real_import = builtins.__import__

        def _blocked(name, *a, **k):
            if name == "lxml" or name.startswith("lxml."):
                raise ImportError("no lxml")
            return real_import(name, *a, **k)

        monkeypatch.setattr(builtins, "__import__", _blocked)
        virtual, info = extract_embedded_list(_page(XML_OK))
        assert virtual is None and info["reason"] == "no_lxml"

    def test_record_without_cdata_falls_back_to_serialization(self):
        """条目是 XML 结构化子节点（非 CDATA HTML）时，序列化该节点而不是丢弃。"""
        xml = '<recordset><record><a href="/x.html">X</a></record></recordset>'
        virtual, info = extract_embedded_list(_page(xml))
        assert info["matched"] is True
        assert "/x.html" in virtual
