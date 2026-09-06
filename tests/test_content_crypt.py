"""采集正文「压缩 + AES-256-GCM 加密」落库（content_crypt，v0.41）单元测试。

覆盖 content_crypt.py：值级加密/解密（roundtrip / legacy 直通 / 错钥 WARN 返原密文 / 压缩变小 /
`oc1:` 前缀自标识 / 守卫回退）、行级变换（只动指定列 / 浅拷不改原 / decrypt_rows_human 全叶子）。
集成（persist 接缝 / 版本快照 / 导出 / 路由）见 test_crawl_runs.py / test_crawl_versioning.py 增补。

对称前提：加解密同进程取同一 settings → roundtrip 与具体密钥无关；需验证密钥语义处显式设键。
"""

from octoever.config import settings
from octoever.crawl import content_crypt as cc


def _set_key(monkeypatch, key="crawl-独立正文密钥-0123456789abcdef"):
    monkeypatch.setattr(settings, "crawl_content_encryption_key", key)


# ───────────────────────── 值级：encrypt_text / decrypt_text ─────────────────────────

class TestValueRoundtrip:
    def test_none_and_non_str_passthrough(self, monkeypatch):
        _set_key(monkeypatch)
        for v in (None, 42, 3.14, True, ["a"]):
            assert cc.encrypt_text(v) is v
            assert cc.decrypt_text(v) is v

    def test_empty_string_passthrough(self, monkeypatch):
        _set_key(monkeypatch)
        assert cc.encrypt_text("") == ""
        assert cc.decrypt_text("") == ""

    def test_ascii_and_emoji_roundtrip(self, monkeypatch):
        _set_key(monkeypatch)
        for text in ("内容甲", "ASCII body text", "表情符号：🚀🀄✨ end",
                     "混合 Mixed 中英 123，标点！？"):
            enc = cc.encrypt_text(text)
            assert enc.startswith(cc.PREFIX)
            assert cc.decrypt_text(enc) == text

    def test_long_chinese_compresses_smaller(self, monkeypatch):
        """正文长中文重复度高 → 信封（ASCII 1 字节/字）远小于明文 utf8 字节数。"""
        _set_key(monkeypatch)
        text = "中华人民共和国政务公开新闻发布。" * 300  # 3000 字 ≈ 9000+ 字节 utf8
        enc = cc.encrypt_text(text)
        assert len(enc) < 800  # zlib 压掉重复 → base64 信封很小
        assert cc.decrypt_text(enc) == text

    def test_envelope_prefixed_and_hides_plaintext(self, monkeypatch):
        """库内落的是 `oc1:` 信封：含前缀、不含明文字符（压缩后密文，无明文子串泄露）。"""
        _set_key(monkeypatch)
        text = "机密正文内容-SECRET-MARKER"
        enc = cc.encrypt_text(text)
        assert enc.startswith("oc1:")
        assert text not in enc
        assert "SECRET-MARKER" not in enc

    def test_nonce_randomness_two_envelopes_differ(self, monkeypatch):
        """同一正文两次加密信封不同（随机 nonce），但都可解回原文。"""
        _set_key(monkeypatch)
        e1, e2 = cc.encrypt_text("同文"), cc.encrypt_text("同文")
        assert e1 != e2
        assert cc.decrypt_text(e1) == cc.decrypt_text(e2) == "同文"

    def test_legacy_plaintext_passthrough(self, monkeypatch):
        """非 `oc1:` 前缀原样直通（存量明文 / 未加密源 / 其它列）——读侧无需源配置。"""
        _set_key(monkeypatch)
        assert cc.decrypt_text("内容甲明文") == "内容甲明文"
        assert cc.decrypt_text("oc1x:开头但不是合法信封") == "oc1x:开头但不是合法信封"

    def test_wrong_key_returns_envelope_not_blank(self, monkeypatch):
        """换钥/错钥 → WARN 并返回原密文串，绝不静默置空（正文不无声消失）。"""
        _set_key(monkeypatch, key="AAAAAA-key-for-encrypt-111111")
        enc = cc.encrypt_text("换钥后应保留密文")
        _set_key(monkeypatch, key="BBBBBB-key-for-decrypt-222222")  # 换钥
        assert cc.decrypt_text(enc) == enc  # 返原密文
        assert cc.decrypt_text(enc) != "换钥后应保留密文"

    def test_corrupt_envelope_returns_envelope(self, monkeypatch):
        """信封截断/篡改 → 同样返原密文串。"""
        _set_key(monkeypatch)
        enc = cc.encrypt_text("正文内容")
        # 篡改 base64 内容尾字符：nonce/密文改变 → GCM 校验失败
        body = enc[len(cc.PREFIX):]
        flipped = ("A" if body[-1] != "A" else "B") + body[1:]
        corrupt = cc.PREFIX + flipped
        assert cc.decrypt_text(corrupt) == corrupt


class TestKeySemantics:
    def test_independent_key_overrides_jwt(self, monkeypatch):
        """显式配置键优先：换 jwt_secret 不影响（正文密钥与 JWT 解耦）。"""
        _set_key(monkeypatch, key="standalone-content-key-独立")
        monkeypatch.setattr(settings, "jwt_secret", "jwt-A")
        enc = cc.encrypt_text("解耦正文")
        monkeypatch.setattr(settings, "jwt_secret", "jwt-B-改")  # 换 JWT
        assert cc.decrypt_text(enc) == "解耦正文"

    def test_jwt_fallback_derived(self, monkeypatch):
        """空配置键 → 目的盐 + jwt_secret 派生：同 JWT 可解、换 JWT 不可解。"""
        _set_key(monkeypatch, key="")
        monkeypatch.setattr(settings, "jwt_secret", "crawl-jwt-fallback-1")
        enc = cc.encrypt_text("jwt 派生正文")
        assert cc.decrypt_text(enc) == "jwt 派生正文"
        monkeypatch.setattr(settings, "jwt_secret", "crawl-jwt-fallback-2-改")  # 换 JWT
        assert cc.decrypt_text(enc) == enc  # 派生钥变了 → 解不开返原密文


# ───────────────────────── 行级：transform_rows_for_storage / decrypt_rows_human ─────────────────────────

class TestTransformRows:
    def test_encrypts_only_named_columns(self, monkeypatch):
        """只变换 cols 内列；非密列（int/日期/其它）保持原样；原 rows 不被就地改动。"""
        _set_key(monkeypatch)
        rows = [
            {"source_ref": "crawl:https://a", "content": "正文甲",
             "detail": "长文细节", "views": 42, "title": "标题"},
        ]
        out = cc.transform_rows_for_storage(rows, frozenset({"content", "detail"}))
        assert rows[0]["content"] == "正文甲" and rows[0]["detail"] == "长文细节"  # 浅拷不改原
        r = out[0]
        assert r["content"].startswith(cc.PREFIX)
        assert r["detail"].startswith(cc.PREFIX)
        assert r["views"] == 42          # int 不动
        assert r["title"] == "标题"       # 非密列不动
        assert r["source_ref"] == "crawl:https://a"

    def test_empty_content_not_enveloped(self, monkeypatch):
        _set_key(monkeypatch)
        rows = [{"source_ref": "crawl:https://a", "content": "", "title": "t"}]
        r = cc.transform_rows_for_storage(rows, frozenset({"content"}))[0]
        assert r["content"] == ""  # 空正文不产出信封

    def test_envelope_guard_fallback_plaintext(self, monkeypatch):
        """信封超 TEXT 上限守卫（模块常量收紧模拟）→ 该格回退明文并继续（不整行丢弃）。"""
        _set_key(monkeypatch)
        monkeypatch.setattr(cc, "_MAX_STORED_ENVELOPE_CHARS", 40)  # 正常正文信封必超
        rows = [{"content": "正文很长超过四十字符测试……" * 3, "views": 7}]
        out = cc.transform_rows_for_storage(rows, frozenset({"content"}))
        assert out[0]["content"] == rows[0]["content"]  # 回退原文
        assert out[0]["views"] == 7

    def test_decrypt_rows_human_every_str_leaf(self, monkeypatch):
        """读侧解密每 str 叶子：content 密文→明文；明文/数值/日期直通。"""
        _set_key(monkeypatch)
        rows = [
            {"content": cc.encrypt_text("密文正文"), "views": 3,
             "title": "明文标题", "published_at": "2026-09-01"},
        ]
        out = cc.decrypt_rows_human(rows)
        assert out[0]["content"] == "密文正文"
        assert out[0]["views"] == 3
        assert out[0]["title"] == "明文标题"
        assert out[0]["published_at"] == "2026-09-01"

    def test_decrypt_rows_human_empty_returns_as_is(self, monkeypatch):
        _set_key(monkeypatch)
        assert cc.decrypt_rows_human([]) == []
        assert cc.decrypt_rows_human(None) is None
