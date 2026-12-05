"""超管门户（`static/user.html`，无构建）的空间配置面：**默认配色**那一列。

为什么门户要自己抄一份配色名单：下拉必须能把每套名字渲染出来。抄的代价是
**第五处 id 名单**（其余四处：CSS / `FW.palettes` / 引导脚本 / 后端 `PALETTES`）——
漂移的症状是"超管选了「政务蓝白」保存成功，壳里却静默回落档案台"，两处都不报错。
⇒ 这里直接与后端 `PALETTES` 逐字比对。

模板结构本身的编译由 `tests/test_portal_templates_compile.py` 兜（`@vue/compiler-dom`），
本文件只判"这一列接没接上"。
"""

from __future__ import annotations

import re
from pathlib import Path

USER_HTML = Path("src/octoever/static/user.html")


def _src() -> str:
    return USER_HTML.read_text(encoding="utf-8")


def test_palette_ids_match_backend():
    """门户下拉的每一项与后端白名单逐字一致（变异 UT1：删掉 plain ⇒ 红）。"""
    from octoever.utils.investigation_config import PALETTES

    src = _src()
    m = re.search(r"spPalettes:\s*\[(.*?)\],", src, re.S)
    assert m, "门户没有 `spPalettes` 名单"
    ids = re.findall(r"id:\s*'([\w-]+)'", m.group(1))
    assert ids == list(PALETTES), (
        f"门户名单 {ids} 与后端 {list(PALETTES)} 不一致 —— 选了保存成功、壳里静默不生效")


def test_select_is_bound_to_the_form_and_sent():
    """下拉必须绑在 `spEditForm.investigation.palette` 上，且草稿从服务端值初始化。

    变异 UT2：把 `v-model` 绑错路径 ⇒ 红（保存发出去的仍是 archive）。
    """
    src = _src()
    assert 'v-model="spEditForm.investigation.palette"' in src, (
        "下拉没绑在 `spEditForm.investigation.palette` 上 —— 改了也发不出去")
    assert "palette: (t.investigation && t.investigation.palette) || 'archive'" in src, (
        "编辑草稿没有从服务端下发的 `investigation.palette` 初始化")
    assert 'v-model="spEditForm.investigation.personnel_identifiers_default_raw"' not in src, (
        "人员详情已固定明文，空间不应再有脱敏开关")
    assert 'v-model="spEditForm.investigation.personnel_victim_identifiers_default_raw"' in src, (
        "受害人明文独立开关没有绑到空间编辑草稿")
    assert "investigation=_investigation_out" in Path(
        "src/octoever/admin/tenant_routes.py").read_text(encoding="utf-8"), (
        "服务端不再下发 investigation ⇒ 门户草稿永远从 archive 开始")
    # `doUpdateSpace` 发的是整个 `spEditForm` ⇒ 上面绑对就够；这里钉住这个前提，
    # 防止将来有人改成只挑几个字段发（那时新字段会被静默漏掉）。
    assert "JSON.stringify(this.spEditForm)" in src


def test_invalid_value_is_visible():
    """库里存了白名单外的值 ⇒ 列表要写「原值无效」（⛔ 只画档案台 = 与没配过同形）。"""
    src = _src()
    assert "spPaletteLabel(t)" in src, "列表没走 `spPaletteLabel`（invalid 态会被吞掉）"
    assert "（原值无效）" in src, "无效值没有可读文案"
    assert "investigation.source === 'invalid'" in src, "无效态没有视觉区分"


MUTATIONS = [
    ("UT1 门户配色名单少一套（选了保存成功、壳里不生效）",
     "src/octoever/static/user.html",
     "{ id:'plain', label:'素白' } ],",
     "{ id:'plainx', label:'素白' } ],",
     "tests/test_user_html_space_palette.py::test_palette_ids_match_backend"),

    ("UT2 下拉绑错字段（保存发出去的永远是 archive）",
     "src/octoever/static/user.html",
     'v-model="spEditForm.investigation.palette"',
     'v-model="spEditForm.palette"',
     "tests/test_user_html_space_palette.py::test_select_is_bound_to_the_form_and_sent"),
]
