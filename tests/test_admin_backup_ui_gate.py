"""D 条：门户的「备份 / 恢复」按钮必须与后端**同档**（超管专属）。

### 为什么门要收两边

后端两个端点 2026-09-26 收成 `_require_super_admin`（见 `admin/routes.py` 的「备份恢复」
段头注释）。但门**只收一半比不收更坏**：租户 admin 在设置弹窗里照样看得见按钮、点得动，
后端 403 ⇒ 界面报「备份失败」⇒ 用户眼里的"平台坏了"，而不是"我没这个权限"。

### 为什么不能只 grep 字符串

`v-if="isSA"` 在 `app.js` 里出现 7 次（本页还有 tab 条、页脚、若干 SA 专属控件）。
「文件里有这几个字符」在一个**把门挂错元素**的实现上照样绿 —— 而挂错元素正是本仓
犯过的错（见 `app.js` 里 `canChannels` 那段「门必须跟着搬」的注释）。
所以这里：**用 `@vue/compiler-dom` 真编模板**（防注释里的反引号把模板串提前闭合 ——
写这一批时我真的犯过一次，`node --check` 与真编都当场打红）+ **走 AST 把断言钉在那两个
button 节点上**。

本仓铁律：**没红的用例是空用例** —— 每条用例的变异写在 docstring 里。
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[1]
_APP_JS = _REPO / "src" / "octoever" / "static" / "js" / "app.js"
_COMPILER = _REPO / "frontend-agent" / "node_modules" / "@vue" / "compiler-dom"

# 唯一标记：settings-modal 那个弹窗壳（`template: \`...` 的起点往前后各取一步）
_MODAL_ANCHOR = 'class="modal-box settings-box"'


def _settings_modal_template() -> str:
    """切出 settings-modal 的模板串。

    ⚠️ 切完必须**自证切全了**：模板串以 `</div></div>` 收尾，切短了（比如踩到内层某个
    反引号）这里就该报，而不是让后面的 AST 断言在一个残缺模板上跑出假结论。
    """
    html = _APP_JS.read_text(encoding="utf-8")
    i = html.index(_MODAL_ANCHOR)
    start = html.rindex("template: `", 0, i) + len("template: `")
    end = html.index("`", start)
    tpl = html[start:end]
    assert '@click="backupAll()"' in tpl and '@click="restoreAll()"' in tpl, "切歪了：不是设置弹窗"
    assert tpl.rstrip().endswith("</div></div>"), f"模板被切短了：…{tpl[-40:]!r}"
    return tpl


def _node_compiler() -> str:
    node = shutil.which("node")
    if not node or not _COMPILER.exists():
        pytest.skip("本机没有 node 或 @vue/compiler-dom，跳过模板闸门")
    return node


# 走 AST 把两个 button 节点连同它的**前一个元素兄弟**取出来。
# ⚠️ 遍历器写成「一个都不匹配也算失败」（Python 侧断言 `len(found) == 2`），
#    免得 Vue 版本换了 AST 形状后这里静默变绿。
_WALKER = """
const { parse } = require(process.argv[1]);
const src = require('fs').readFileSync(process.argv[2], 'utf8');
const root = parse(src);

function props(el) {
  const r = { onClick: null, vIf: null, cls: '' };
  for (const p of (el.props || [])) {
    if (p.type === 7) {                                     // 7 = DIRECTIVE（v-if / v-on:click）
      if (p.name === 'if') r.vIf = (p.exp && p.exp.content) || '';
      if (p.name === 'on' && p.arg && p.arg.content === 'click') {
        r.onClick = (p.exp && p.exp.content) || '';
      }
    } else if (p.type === 6 && p.name === 'class') {        // 6 = ATTRIBUTE
      r.cls = (p.value && p.value.content) || '';
    }
  }
  return r;
}

const out = [];
function walk(node) {
  let prev = null;                                          // 同一层的**前一个元素兄弟**（记录，不是裸 AST 节点）
  for (const c of (node.children || [])) {
    if (c.type !== 1) continue;                             // 只看元素（注释/文本跳过）
    const p = props(c);
    const rec = { tag: c.tag, onClick: p.onClick, vIf: p.vIf, cls: p.cls,
                  prevTag: prev ? prev.tag : null,
                  prevCls: prev ? prev.cls : null,
                  prevVIf: prev ? prev.vIf : null };
    out.push(rec);
    walk(c);
    prev = rec;                                             // ⚠️ 必须存**记录**：裸节点没有 .cls/.vIf，
  }                                                         //    `prev && prev.cls` 会得到 undefined 而被
}                                                           //    JSON.stringify 整键丢掉（本用例真踩过）
walk(root);
console.log(JSON.stringify(out));
"""


def _ast_nodes(tmp_path: Path) -> list[dict]:
    script = _WALKER
    tpl_file = tmp_path / "settings_modal.html"
    tpl_file.write_text(_settings_modal_template(), encoding="utf-8")
    out = subprocess.run([_node_compiler(), "-e", script, str(_COMPILER), str(tpl_file)],
                         capture_output=True, text=True, check=False)
    assert out.returncode == 0, f"AST 遍历崩了：\n{out.stderr[-800:]}"
    return json.loads(out.stdout)


def _gated_buttons(nodes: list[dict]) -> dict:
    """`{'backupAll()': 节点, 'restoreAll()': 节点}` —— 少一个就红（防空跑）。"""
    found = {n["onClick"]: n for n in nodes
             if n["tag"] == "button" and n["onClick"] in ("backupAll()", "restoreAll()")}
    assert set(found) == {"backupAll()", "restoreAll()"}, f"只找到 {sorted(found)} —— 遍历器失效了"
    return found


def test_settings_modal_template_really_compiles(tmp_path):
    """真编一遍设置弹窗模板（本页无构建 ⇒ 结构错不会被 `node --check` 拦下，直接白屏）。

    ⚠️ 这条闸门在写这一批时**真的抓到过一次**：我在模板里的 HTML 注释中写了反引号
    （`` `_require_super_admin` ``），把 JS 模板串提前闭合 ⇒ `node --check` 直接报
    SyntaxError、真编也过不去。所以**注释改写也要过这道闸**。

    变异：在模板注释里塞一个反引号 ⇒ 这里红。
    """
    script = (
        "const { compile } = require(process.argv[1]);\n"
        "const tpl = require('fs').readFileSync(process.argv[2], 'utf8');\n"
        "compile(tpl, { onError: e => { throw e; }, onWarn: () => {} });\n"
        "console.log('compiled');\n"
    )
    tpl_file = tmp_path / "settings_modal.html"
    tpl_file.write_text(_settings_modal_template(), encoding="utf-8")
    out = subprocess.run([_node_compiler(), "-e", script, str(_COMPILER), str(tpl_file)],
                         capture_output=True, text=True, check=False)

    assert out.returncode == 0 and "compiled" in out.stdout, (
        f"设置弹窗模板编译失败（页面会白屏）：\n{out.stderr[-800:]}")


def test_backup_and_restore_buttons_are_super_admin_only(tmp_path):
    """两个按钮各自挂 `v-if="isSA"`，且**不是**挂着别的档（如 `App.can('system_config')`）。

    🔴 断言钉在**节点**上而不是文件里那串字符上 —— 后者在挂错元素的实现上照样绿。
    收门前这两个按钮在 `v-if="isSA"` 的页脚**之外**，租户 admin 两次点击就能点到。

    变异：① 去掉「备份」按钮的 `v-if` ⇒ 红；② 把门换成 `App.can('system_config')`
    （admin 也过）⇒ 红；③ 把 `v-if` 挪到旁边的「快捷键」按钮上 ⇒ 红。
    """
    nodes = _ast_nodes(tmp_path)
    found = _gated_buttons(nodes)

    for handler, node in found.items():
        assert node["vIf"] == "isSA", f"{handler} 的门是 {node['vIf']!r}，应为 'isSA'"


def test_toolbar_separator_before_backup_is_gated_too(tmp_path):
    """「备份」前面那根分隔符**也要一起门** —— 否则 admin 那里留一根悬空竖线。

    变异：把分隔符的 `v-if` 去掉 ⇒ `prevVIf` 变 None ⇒ 红。
    """
    nodes = _ast_nodes(tmp_path)
    backup = _gated_buttons(nodes)["backupAll()"]

    assert "set-toolbar-sep" in (backup["prevCls"] or ""), backup
    assert backup["prevVIf"] == "isSA", f"分隔符没门：{backup}"


def _backup_all_body() -> str:
    """`backupAll` 的方法体（单行方法 ⇒ 切到行尾）。

    ⚠️ 源级断言**收在方法体内**：全文件里有别的合法 `.blob()`/`fetch`
    （C 批刚踩过全文件级断言被合法拼接假红的坑）。切完自证没切空。
    """
    html = _APP_JS.read_text(encoding="utf-8")
    i = html.index("async backupAll() {")
    body = html[i:html.index("\n", i)]
    assert ".blob()" in body and "createObjectURL" in body, f"切歪了或方法被重写：{body[:120]!r}"
    return body


def test_backup_all_never_downloads_an_error_body():
    """非 2xx 时**不许**把响应体当 zip 下载（这是收门后的**必经**路径）。

    `backupAll` 此前是 `const blob = await r.blob()` 一路到底 ⇒ 403 的错误 JSON 会被存成
    `nl2sql_backup_*.zip`。门一收，这条路就成了 admin 的常态。

    🔴 成功提示于 2026-09-27 去掉（见下一条用例）之后，这条断言**比以往更要紧**：
    以前假成功至少还会弹一句「备份已下载」，现在下载一个坏 zip 是**完全静默**的。

    变异：删掉 `r.ok` 那段 ⇒ 这里红。
    """
    body = _backup_all_body()

    assert "r.ok" in body, "backupAll 没判 r.ok"
    assert body.index("r.ok") < body.index(".blob()"), "判完 r.ok 之前就已经在下载了"
    assert "return" in body, "非 2xx 分支必须早返回，别继续下载"


def test_backup_success_shows_no_toast():
    """成功路径**不许**再弹提示（2026-09-27 用户拍板去掉）。

    🔴 这条钉的是「别顺手加回来」。`Q.toast('备份已下载','success')` 看着贴心，实际
    断言了一件 JS 不知道的事 —— 代码能确认的只到 `a.click()` 被触发为止，「下载真的
    落地了」只有浏览器知道，而**它自己的下载条/气泡就在那儿**。旁边的 `restoreAll`
    那条提示留着，是因为它带了「N 个文件」+「请重启服务」，用户要**据此改变行为**；
    单纯"成功了"不改变任何行为。一个留一个去，差别不在成功/失败，在这一点。

    ⚠️ 计数断言是有意钉死的：**两条失败提示一条都不许少**（非 2xx 那条 + `catch` 那条）。
    真把它们重构成一个 helper 时这里会红，那是提醒你顺手把这条用例改对，不是叫你放宽它。

    变异：① 加回 `Q.toast('备份已下载','success')` ⇒ 红；② 删掉任一条失败提示 ⇒ 红。
    """
    body = _backup_all_body()

    assert "'success'" not in body, f"成功路径又弹出提示了：{body}"
    assert body.count("Q.toast(") == 2, f"失败提示应恰好两条（非 2xx + catch）：{body}"
    assert body.count("'error'") == 2, f"两条失败提示都必须是 error 档：{body}"


def test_backup_blob_url_is_revoked_lazily():
    """`createObjectURL` 建的 blob URL 必须回收，且必须是**延迟**回收。

    不回收 ⇒ 每点一次 `备份` 就在文档里攒一份 blob，直到刷新页面才释放。
    🔴 但绝不能紧跟 `a.click()` 同步 revoke —— 某些浏览器会把还没接手的下载掐掉；
    推到下一个任务（`setTimeout(…, 0)`）就足够安全，而包里只有 ~100K。

    变异：① 删掉 `revokeObjectURL` ⇒ 红；② 去掉 `setTimeout` 包裹改同步 ⇒ 红。
    """
    body = _backup_all_body()

    assert "revokeObjectURL" in body, "blob URL 没回收"
    assert re.search(r"setTimeout\(\s*\(\s*\)\s*=>\s*URL\.revokeObjectURL\(\s*url\s*\)", body), (
        f"必须是延迟回收 —— 同步 revoke 可能掐掉正在进行的下载：{body}")
