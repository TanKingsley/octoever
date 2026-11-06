"""`/api/v1/polish-text` 的 `mode` 分派（2026-11-01，自由生成抽屉的两根魔法棒）。

🔴 最要紧的一条**不是**新模式写了什么，而是**不传 `mode` 时逐字节还是原来那句**：
主仓「指标定义 / 表达式」那几颗润色按钮发的请求里没有 `mode`
（`src/octoever/static/js/app.js`），把默认那句顺手改成某个 mode 的版本
⇒ 那些按钮的产出会**静默**变味，而它们一个字都没改。
"""
from __future__ import annotations

import inspect

from octoever.api import routes_query


def test_default_mode_is_byte_identical_to_the_old_prompt():
    assert routes_query._POLISH_SYSTEM_DEFAULT == (
        "你是文本润色助手。优化输入文本为更专业、更清晰的业务语言。"
        "直接输出优化后的文本，不要解释，不要加引号。"
    )
    # 两个新口径都必须与默认那句**不同**（否则「加了 mode」只是看着加了）
    for mode in ("decision", "prompt"):
        assert routes_query._POLISH_SYSTEM[mode] != routes_query._POLISH_SYSTEM_DEFAULT


def test_unknown_mode_falls_back_instead_of_400():
    """未知 / 空 `mode` 一律回落默认：前端的可选参数不该变成一次 400。"""
    assert routes_query._POLISH_SYSTEM.get("", routes_query._POLISH_SYSTEM_DEFAULT) \
        == routes_query._POLISH_SYSTEM_DEFAULT
    assert routes_query._POLISH_SYSTEM.get("nope", routes_query._POLISH_SYSTEM_DEFAULT) \
        == routes_query._POLISH_SYSTEM_DEFAULT


def test_endpoint_dispatches_through_the_table():
    """判据落在**调用形状**上：⛔ 别在端点里另写一个 if/else 分支表。"""
    src = inspect.getsource(routes_query.polish_text)
    assert "_POLISH_SYSTEM.get(mode, _POLISH_SYSTEM_DEFAULT)" in src
    assert 'req.get("mode")' in src
