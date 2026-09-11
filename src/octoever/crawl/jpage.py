"""Jpage 政务模板的**内嵌 XML 列表**预处理（纯函数，零 IO）。

问题：山东/江苏公安厅这类 Jpage 模板的栏目页，原始 HTML 里**没有可见的列表 DOM**——
列表数据塞在 `<script type="text/xml">` 的一段 XML 字符串里，每条 `<record>` 的内容是 CDATA
包裹的 HTML 片段，浏览器端 JS 在内存里把 `li` 拼出来。用户照 F12 抄的 XPath/CSS 在静态模式下
**永远 0 命中**（与 2026-09-11 湖北事故同一个「静默 0 命中」形状），只能被迫开 Playwright。

正解不是上渲染：数据**随首屏 HTML 一起下发**，不需要逆向 JS、不需要额外请求。故在静态模式下
把这层 XML 抽出来、拼成一份**虚拟列表文档**，喂给既有选择器引擎即可。

**fail-open 是本模块的第一纪律**：任何一步失败都返回 `(None, info)`，调用方原样用原始 body。
绝不抛错、绝不把"没识别出来"变成采集失败。注意 `no_xml_script`（页面上压根没有 xml script）
是 99% 页面的**正常**情形，调用方对此**不得告警**；只有 `bad_xml` / `no_records`（有 script 却
解不出来）才是真异常。

安全：站点内容不可信，XML 解析器必须开 `resolve_entities=False` + `no_network=True`（防 XXE /
外部实体 / 网外取数）。
"""

from __future__ import annotations

import re

# 被当作「内嵌列表 XML」的 script type（取分号前主类型、小写比较——真实页面常写
# `text/xml;charset=utf-8`，也有 `application/xml`）
_XML_TYPES = frozenset({"text/xml", "application/xml"})

# 一个 record 节点没取到 CDATA 正文时的兜底：把它自身序列化（XML 结构化条目，非 CDATA HTML）
_XML_DECL_RE = re.compile(r"^\s*<\?xml[^>]*\?>", re.IGNORECASE)

_REASON_NO_BODY = "empty_body"
_REASON_NO_SCRIPT = "no_xml_script"
_REASON_BAD_XML = "bad_xml"
_REASON_NO_RECORDS = "no_records"
_REASON_NO_LXML = "no_lxml"
_REASON_OK = "ok"


def _info(matched: bool, reason: str, records: int = 0, size: int = 0) -> dict:
    return {"matched": matched, "reason": reason, "records": records, "bytes": size}


def _is_xml_script(script) -> bool:
    """script 的 type 主类型是否属于 XML 家族（大小写/参数不敏感）。"""
    t = (script.get("type") or "").split(";")[0].strip().lower()
    return t in _XML_TYPES


def extract_embedded_list(body: str) -> tuple[str | None, dict]:
    """内嵌 XML 列表 → 虚拟列表文档。→ (virtual_html, info)。

    `virtual_html is None` = 未识别或降级，**调用方原样使用原始 body**（fail-open）。
    `info` = `{"matched": bool, "reason": str, "records": int, "bytes": int}`，
    reason ∈ empty_body | no_lxml | no_xml_script | bad_xml | no_records | ok。
    """
    if not body or not body.strip():
        return None, _info(False, _REASON_NO_BODY)
    try:
        from lxml import etree, html as _html
    except ImportError:  # 无 lxml：整个特性静默失效（与 parser 的降级纪律一致，不抛错）
        return None, _info(False, _REASON_NO_LXML)

    try:
        doc = _html.fromstring(body)
    except Exception:
        return None, _info(False, _REASON_NO_BODY)

    # 逐个取 xml script，任一解出 record 即用（页面通常只有一枚）
    fail_info = _info(False, _REASON_NO_SCRIPT)
    for script in doc.xpath("//script"):
        if not _is_xml_script(script):
            continue
        virtual, info = _from_xml_text(script.text or "", etree, _html)
        if virtual is not None:
            return virtual, info
        fail_info = info
    return None, fail_info


def _from_xml_text(text: str, etree, _html) -> tuple[str | None, dict]:
    """解析一段 XML 文本 → (虚拟列表文档, info)；失败时文档为 None、info.reason 说明原因。"""
    # 声明里的 encoding 与已解码的 str 会打架（body 已由 parser.decode_html 解成 str）→ 先剥声明
    xml = _XML_DECL_RE.sub("", text, count=1)
    if not xml.strip():
        return None, _info(False, _REASON_BAD_XML)
    try:
        root = etree.fromstring(
            xml.encode("utf-8"),
            parser=etree.XMLParser(recover=True, resolve_entities=False, no_network=True),
        )
    except Exception:
        return None, _info(False, _REASON_BAD_XML)
    if root is None:
        return None, _info(False, _REASON_BAD_XML)
    # 宽容路径：不写死 //recordset/record —— 模板间的包裹层数不一
    records = root.xpath("//record")
    if not records:
        return None, _info(False, _REASON_NO_RECORDS)

    frags: list[str] = []
    for rec in records:
        # CDATA 段的内容落在 .text；条目标是 XML 结构化子节点时才回退序列化
        if rec.text and rec.text.strip():
            frags.append(rec.text)
        elif len(rec):
            frags.append(etree.tostring(rec, encoding="unicode"))
    if not frags:
        return None, _info(False, _REASON_NO_RECORDS)

    # 片段**原样拼接**，不自造 <ul> 包裹：片段里通常自带 li/div，自造包裹反而会破坏用户
    # 按 F12 抄下来的结构（如 `.list li` 里的 .list 就在片段内）
    virtual = "<!DOCTYPE html><html><body>" + "\n".join(frags) + "</body></html>"
    try:
        _html.fromstring(virtual)  # 复验：拼出来的文档必须可解析，否则视为失败
    except Exception:
        return None, _info(False, _REASON_BAD_XML)
    return virtual, _info(True, _REASON_OK, records=len(records), size=len(virtual))
