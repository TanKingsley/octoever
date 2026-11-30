"""结构化「人/物/事」指纹 v0 的纯函数用例（⛔ 不加载 BGE、不连库）。"""
from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "eval_script_fingerprint.py"
_spec = importlib.util.spec_from_file_location("_eval_script_fingerprint", SCRIPT)
fp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fp)


def test_sentence_keeps_human_object_event() -> None:
    feats = {
        "script": "冒充客服", "channel": "电话", "tool": "屏幕共享",
        "pressure": "保密恐吓", "target": "企业财务", "rhythm": "一次大额",
    }
    text = fp._fingerprint_sentence(feats, ("客服", "理赔", "转账"))
    for expected in ("冒充客服", "电话", "屏幕共享", "保密恐吓",
                     "企业财务", "一次大额", "客服、理赔、转账"):
        assert expected in text, (expected, text)


def test_fields_are_explicit_and_missing_fields_are_omitted() -> None:
    text = fp._fingerprint_fields(
        {"script": "冒充客服", "channel": "电话"}, ("客服",))
    assert "话术:冒充客服" in text
    assert "渠道:电话" in text
    assert "手法:客服" in text
    assert "工具:" not in text


def test_empty_fingerprint_is_empty_not_a_fake_default() -> None:
    assert fp._fingerprint_sentence({}, ()) == ""
    assert fp._fingerprint_fields({}, ()) == ""
