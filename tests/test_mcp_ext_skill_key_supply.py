"""C 批 #2：能力包键 `<服务id>/<能力包id>` **由后端下发**，门户只搬运。

### 这一批修的是什么

`mcp_ext.skill_key()` 是全仓唯一的键实现，但它的**产地**有两个：`frontend-agent`
走 `loader.configurable_external`（后端逐行带 `key`，走了正确那条路），而
**门户 `static/user.html` 是手写无构建页、import 不了 Python** ⇒ 它此前自己
`s.id + '/' + sk.id` 拼了**第二份实现**，连 title 和失效键分支都是第三次、第四次拼。

#### 🔴 为什么这值得单独一批

两份实现的漂移**没有任何红灯**：键对不上 ⇒ 那个包**永远勾不上也停用不掉**，
而保存是成功的、界面是绿的。所以本文件的核心不是"`key` 这个字段在不在"
（那是断言不出东西的），而是**让门户的真身在 node 里跑一遍、拿它产出的键集与后端逐字比**。

### 每条用例的变异说明写在 docstring 里 —— 本仓铁律：**没红的用例是空用例**

🆕 2026-09-29 追加：**装配名**是同一件事的第二根线（消费者换成了
`frontend-agent` 那条路）。`key` 解决"空间侧授权勾不上"，装配名解决
"工具行认不回它的包" —— 两者都是「后端算好下发、前端只搬运」，也就都住在本文件。
🔴 批 15 起它的键名是 `tool_names`（**数组**：一个包一个工具 → 一个包 N 个工具），
⛔ 前端从此更不能自己拼 —— 一个包要认回 N 条工具行。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from octoever.mcp_ext import config_store as cs
from octoever.mcp_ext import skill_key, tool_name

_REPO = Path(__file__).resolve().parents[1]
_USER_HTML = _REPO / "src" / "octoever" / "static" / "user.html"


def _payload(**over):
    cfg = {"enabled": True, "internal_host_allowlist": [],
           "servers": [{"id": "legal", "url": "https://mcp.example.com/mcp",
                        "enabled": True, "tools": {}}]}
    cfg.update(over)
    return cfg


def _servers_with_skills():
    return [{
        "id": "legal", "url": "https://mcp.example.com/mcp", "enabled": True, "tools": {},
        "skills": [
            {"id": "law_search", "tool": "echo", "enabled": True, "name": "法规检索"},
            {"id": "case_lookup", "tool": "echo", "enabled": False},
        ]}]


def _code_lines(html: str) -> str:
    """只留**可执行行**（剥掉 `//` 注释整行）。

    ⚠️ 必须剥：本批的解释性注释里**逐字**提到了那些被删掉的写法
    （"⛔ 门户不许自己拼 `s.id + '/' + sk.id`"）—— 不剥的话源级断言会被
    自己的注释打红，而那是这个仓库最爱犯的一类假红。
    """
    return "\n".join(l for l in html.splitlines() if not l.lstrip().startswith("//"))


# ═══════════════════════════════════════════════════════════
#  后端：`key` 由唯一实现算好下发
# ═══════════════════════════════════════════════════════════

def test_config_for_api_ships_the_computed_key():
    """`GET /admin/mcp-ext` 的每个能力包都带 `key`，且**逐字**等于 `skill_key(...)`。

    变异：删掉 `config_for_api` 里那个 `"key": skill_key(...)` ⇒ `KeyError: 'key'` ⇒ 红。
    """
    cs.save_config(_payload(servers=_servers_with_skills()))
    skills = cs.config_for_api()["servers"][0]["skills"]

    assert [s["key"] for s in skills] == ["legal/law_search", "legal/case_lookup"], skills
    # ⛔ 不是"看起来像"：与唯一实现逐字一致（换分隔符 / 换顺序都会在这里红）
    assert all(s["key"] == skill_key("legal", s["id"]) for s in skills), skills


def test_shipped_key_survives_the_get_put_round_trip():
    """🔴 多出来的 `key` **不进库**（`_norm_skill` 是显式构造 ⇒ 未知键直接丢）。

    这条钉的是"加字段会不会破坏 GET→PUT 回环"：`save_config` 见不到 `key`，
    所以 `frontend-agent` 的回环（它**只回传自己认得的键**）与门户的整份 PUT 都不会
    把它写成一列垃圾。变异：让 `_norm_skill` 原样透传未知键 ⇒ 本用例红。
    """
    cs.save_config(_payload(servers=_servers_with_skills()))
    view = cs.config_for_api()
    assert "key" in view["servers"][0]["skills"][0]          # ← 下发里有

    cs.save_config(view)                                     # ← 原样 PUT 回去
    stored = cs.get_server("legal")["skills"]
    assert [s["id"] for s in stored] == ["law_search", "case_lookup"], stored
    assert all("key" not in s for s in stored), f"`key` 被写进库了：{stored}"


# ═══════════════════════════════════════════════════════════
#  🆕 装配名 `tool_names`：同一件事的**第二根线**（`frontend-agent` 那条路）
# ═══════════════════════════════════════════════════════════

def test_config_for_api_ships_the_computed_tool_names():
    """每个能力包都带 `tool_names`（= **装配之后模型看到的那些工具名**，🔴 批 15 起是数组），
    且**逐个逐字**等于 `tool_name(...)`。

    为什么必须由后端下发：`GET /agent/tools` 只给最终名字，而「可用能力」屏要把列表里
    那条 `mcp__…` 工具行认回**它的能力包**（同一个包只许出现一次 = 去重）。
    名字**不可反解**（`mcp__a__b__c` 的边界有歧义，见 `mcp_ext/__init__.py` 的 `SEP`）
    ⇒ 前端自己拼就是**第二个实现**，而拼错了**没有任何红灯**：症状是同一个包在屏上
    出现两遍（对不上 ⇒ 被当成"没装配"补一行），或一次都不出现。

    变异：删掉 `config_for_api` 里那个 `"tool_names": [...]` ⇒ `KeyError` ⇒ 红。
    """
    cs.save_config(_payload(servers=_servers_with_skills()))
    skills = cs.config_for_api()["servers"][0]["skills"]

    assert [s["tool_names"] for s in skills] == [["mcp__legal__law_search__echo"],
                                                ["mcp__legal__case_lookup__echo"]], skills
    # ⛔ 不是"看起来像"：与唯一实现逐字一致（换前缀 / 换分隔符都会在这里红）
    assert all(s["tool_names"] == [tool_name("legal", s["id"], t) for t in s["tools"]]
               for s in skills), skills
    # 🔴 别与同级的 `tools` 混：那是**远端**工具名 —— 两个包可以指向同一个远端工具
    # （本 fixture 就是），而装配名必须互不相同（第 3 段相同、靠第 2 段分开）。
    assert all(n != t for s in skills for n in s["tool_names"] for t in s["tools"]), skills
    assert len({n for s in skills for n in s["tool_names"]}) == 2, skills


def test_shipped_tool_names_survive_the_get_put_round_trip():
    """🔴 多出来的 `tool_names` 同样**不进库**（`_norm_skill` 显式构造 ⇒ 未知键直接丢）。

    这条与 `key` 那条守的是同一件事：加了字段会不会破坏 GET→PUT 回环。
    变异：让 `_norm_skill` 原样透传未知键 ⇒ 本用例红。
    """
    cs.save_config(_payload(servers=_servers_with_skills()))
    view = cs.config_for_api()
    assert "tool_names" in view["servers"][0]["skills"][0]   # ← 下发里有

    cs.save_config(view)                                     # ← 原样 PUT 回去
    stored = cs.get_server("legal")["skills"]
    assert [s["id"] for s in stored] == ["law_search", "case_lookup"], stored
    assert all("tool_names" not in s for s in stored), f"`tool_names` 被写进库了：{stored}"


# ═══════════════════════════════════════════════════════════
#  门户：真身在 node 里跑，产出的键集必须与后端一致
# ═══════════════════════════════════════════════════════════

def _backend_flat_skills() -> tuple[list[dict], list[dict]]:
    """喂给门户的 `mcpExtSkills` —— **键只从后端下发的那份取**，摊平方式与
    `loadSkillCatalog` 同形（⚠️ 只断言"文件里有 `sk.key` 这几个字符"是不够的：
    那种断言在一个 `key: sk.id` 的实现上照样绿）。"""
    cs.save_config(_payload(servers=_servers_with_skills()))
    servers = cs.config_for_api()["servers"]
    assert servers[0]["skills"][0]["key"] == "legal/law_search"      # 后端真的发了
    flat = [{"key": sk["key"], "label": sk.get("name") or sk["id"],
             "tool": "、".join(sk.get("tools") or []),
             "enabled": sk.get("enabled") is not False}
            for s in servers for sk in (s.get("skills") or [])]
    return flat, servers[0]["skills"]


def _run_portal_chips(flat: list[dict], mcp_ext: dict | None = None) -> list[dict]:
    """把 `spSkillChips` + `spDisabledKeys` 的**真身**抽出来在 node 里跑，回它画的 chip。

    这是本文件唯一能**真正证伪**"门户没在搬运键"的手段：源级断言只能证明
    "那串字符不在文件里"，证明不了"跑起来产出的键是对的"。
    """
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("本机没有 node，跳过行为级的断言")

    html = _USER_HTML.read_text(encoding="utf-8")
    script = (
        "const p = JSON.parse(require('fs').readFileSync(process.argv[1], 'utf8'));\n"
        f"const o = {{ {_extract_method(html, 'spSkillChips(t) {')},"
        f" {_extract_method(html, 'spDisabledKeys(t) {')} }};\n"
        "o.mcpExtSkills = p.flat;\n"
        "console.log(JSON.stringify(o.spSkillChips.call(o, p.row)));\n"
    )
    tmp = _write_tmp(json.dumps({"flat": flat, "row": {"mcp_ext": mcp_ext or {}}}))
    out = subprocess.run([node, "-e", script, str(tmp)], capture_output=True,
                       text=True, check=False)
    assert out.returncode == 0, out.stderr[-800:]
    return json.loads(out.stdout)


def test_portal_chips_use_exactly_the_backend_keys():
    """node 里真跑一遍门户 → 它画出的 chip 键集**逐字等于**后端下发的那份。

    变异：把 `spSkillChips` 里的 `...s` 覆盖成别的键（如 `key: s.label`）⇒ 键集不等 ⇒ 红。
    """
    flat, backend_skills = _backend_flat_skills()
    chips = _run_portal_chips(flat)

    assert [c["key"] for c in chips] == ["legal/law_search", "legal/case_lookup"]
    # 与后端逐字一致（"看起来像"不算：换分隔符 / 换前缀都该在这里红）
    assert [c["key"] for c in chips] == [sk["key"] for sk in backend_skills]
    # ⚠️ 顺带钉住 title 也来自同一份键（title 自己拼一份就是第二个漂移点）
    assert chips[0]["title"].startswith("legal/law_search"), chips[0]


def test_portal_can_clear_a_dead_stop_entry():
    """🔴 失效键那一支仍要把 chip 画出来，且它的键**原样来自本空间停用表**。

    这一支是"平台上已经没有这个包了，但库里还挂着一条停用记录"的唯一出口 ——
    chip 不画，那条记录**永远清不掉**（界面看着是空的、库里却挂着）。
    ⚠️ 光断言源码里有 `stale: true` 这几个字符是**空用例**：把整个 push 删掉
    那串字符还在。所以这条必须走 node。

    变异：删掉失效键那个 `chips.push(...)` ⇒ chips 只剩 2 个 ⇒ 红。
    """
    flat, _ = _backend_flat_skills()
    chips = _run_portal_chips(flat, {"disabled_skills": ["legal/gone_pack"]})

    assert [c["key"] for c in chips] == ["legal/law_search", "legal/case_lookup",
                                         "legal/gone_pack"]
    dead = chips[-1]
    assert dead["stale"] is True, dead
    assert dead["key"] == "legal/gone_pack", dead        # 键必须与停用表里的**逐字相同**
    assert dead["key"] == dead["label"], dead            # 后端发不出它 ⇒ 只能画键本身
    assert dead["tool"] == "" and dead["enabled"] is False, dead


def _extract_method(html: str, start_needle: str) -> str:
    start = html.index(start_needle)
    end = html.index("\n    },", start) + len("\n    }")
    return html[start:end]


def _write_tmp(text: str) -> Path:
    import tempfile
    f = Path(tempfile.mkdtemp()) / "payload.json"
    f.write_text(text, encoding="utf-8")
    return f


def test_portal_does_not_re_implement_skill_key():
    """源级闸：**只有这两个函数的真身**里不许出现拼/拆这个键的写法。

    ⚠️ 断言**收在这两个函数的体内**（而不是全文件）有两层原因：
    ① 全文件里 `+ '/'` 是**合法且常见**的（六处 URL 拼接，如
       `'/api/v1/cost/models/' + ident + '/records'`）⇒ 全文件级断言会假红；
    ② 键的产地**只有这两处**（摊平处 + 失效分支）⇒ 收在这里既够又准。
    同时用正则认 `+ '/'` 的**任意引号写法**：把 `'/'` 改成 `"/"` 的变异不该逃掉。

    变异：摊平处改回 `s.id + '/' + sk.id` 或 `sk.id`；失效分支改回
    `key.split('/')` ⇒ 各红一条。
    """
    html = _USER_HTML.read_text(encoding="utf-8")
    catalog = _code_lines(_extract_method(html, "loadSkillCatalog() {"))
    chips = _code_lines(_extract_method(html, "spSkillChips(t) {"))

    for body, where in ((catalog, "loadSkillCatalog（摊平）"), (chips, "spSkillChips（画 chip）")):
        assert not re.search(r"\+\s*['\"]/['\"]", body), f"{where} 又在拼 '/' 了 —— 键只许搬运"
        assert not re.search(r"['\"]/['\"]\s*\+", body), f"{where} 又在拼 '/' 了 —— 键只许搬运"
        assert not re.search(r"\bsplit\s*\(", body), f"{where} 又在拆键了"

    assert "key: sk.key" in catalog, "摊平时键要**只**来自后端下发的那份"
    assert "s.key + (s.tool" in chips, "title 也必须用后端下发的那份 key"
