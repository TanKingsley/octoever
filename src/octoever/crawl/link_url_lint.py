"""`link_url_regex` + `link_url_template` **配置期解释**：填完即见 + 保存前就报错。

为什么要单开一个模块（而不是塞进 `selector_lint.py` 或 `parser.py`）：

- `selector_lint.py` 的边界是「只判选择器语法」，而这两个键是**正则 + URL 模板**，
  判据与入参都不同 —— 混进去会把那个模块的边界搞脏（同 `pagination_lint` 的理由）；
- `parser.py` 是抽取热路径，展示/诊断文案不属于那里。

但**判据必须走 parser 的同一份实现**（`link_url_verdict` 的 docstring 写着「唯一的判据实现」）——
本模块只做分类与措辞、外加在样本上试跑，绝不复制分支规则。一旦判定改了，预览会跟着改
而不是悄悄漂移（仓库纪律，见 legacy_tls / compliance 那类漏同步的静默失败）。

**本模块零 IO**：不碰网络 / DB / Redis，纯函数。故端点不接预览限流（同 `/validate-selectors`
与 `/preview-pagination`）。样本由调用方传入 —— 本模块自己不抓页面。

一个刻意不做的判定：**「正则配了但页面上一处也没命中」不在这里判**。那需要真实页面（IO），
归属 `compliance._selector_check`（网络阶段）；这里只在调用方**主动给了样本**时顺便试跑一下，
给前端一个「你贴的这几条到底能不能中」的即时反馈。
"""
import re

from .parser import _LINK_URL_VALUE_MAX, _LINK_URL_ATTRS, link_url_verdict

_SHOWN = 5  # 预览最多回显的命中条数


def _try_samples(regex: str, template: str, samples: list[str]) -> list[dict]:
    """在给定样本串上试跑正则 → `[{attr, value, url}]`（最多 `_SHOWN` 条）。

    样本按 `_LINK_URL_ATTRS` 的语义理解为**锚点属性值**（调用方给的通常是一串 href）。
    超长样本按运行时同一上限丢弃（`_LINK_URL_VALUE_MAX`）—— 判据与引擎逐字一致，
    否则会出现「体检说能中、实跑中不了」。
    """
    rx = re.compile(regex)
    out: list[dict] = []
    for raw in samples:
        s = (raw or "").strip()
        if not s or len(s) > _LINK_URL_VALUE_MAX:
            continue
        m = rx.search(s)
        if m:
            out.append({"value": s[:120], "url": template.replace("{1}", m.group(1))})
        if len(out) >= _SHOWN:
            break
    return out


def explain_link_url(regex: str, template: str, samples: list[str] | None = None) -> dict:
    """解释这一对配置能不能用（纯函数，零 IO）。

    返回 `{ok, kind, message, note, attr_order, results, tested}`：

    - `attr_order` = 运行时逐个尝试的属性名顺序（**前端照它写提示，不自己镜像**）；
    - `results` = 样本上真跑出来的 `[{value, url}]`（最多 5 条）；没给样本时为 `[]`；
    - `tested` = 是否真跑了样本（区分「没试」与「试了 0 命中」——前端据此决定要不要说
      「一条都没中」，不让前端去猜 `results` 空是为啥）。

    `kind` 沿用 `link_url_verdict` 的分类（empty/ok/unpaired/bad_regex/group_count/
    no_placeholder/rel_template），外加本模块独有的 `no_match`（给了样本、一个都没中）。
    """
    kind, message = link_url_verdict(regex, template)
    ok = kind in ("empty", "ok")
    tested = False
    results: list[dict] = []
    note = ""

    if ok and kind == "ok" and samples:
        tested = True
        try:
            results = _try_samples((regex or "").strip(), (template or "").strip(), samples)
        except Exception as e:  # 判据已过，这里只可能是样本侧异常 —— 如实报，不冒泡
            note = f"样本试跑失败：{type(e).__name__}: {str(e)[:120]}"
            results = []
        # 给过样本却一条不中：配置**语法**没问题，但在这批样本上没落地。这是最危险的形态
        # （看着通过、实则产出 0），故也判不通过 —— 与 compliance._selector_check 同一判据。
        if not results and not note:
            kind, ok = "no_match", False
            message = (
                "正则在这批样本上一条都没命中 —— 骨架看着对，但真正跑起来会静默产出 0 条。"
                "对着页面源码核一遍：捕获的那段是否真是要在 URL 里替换的值。"
            )
        elif results:
            note = f"命中 {len(results)} 条（最多回显 {_SHOWN} 条）。"

    return {
        "ok": ok,
        "kind": kind,
        "message": message,
        "note": note,
        "attr_order": list(_LINK_URL_ATTRS),
        "results": results,
        "tested": tested,
    }
