"""分页模板**配置期解释**：把 `_expand_page_url` 的运行时判定提前到保存前，给前端做「填完即见」的预览。

为什么要单开一个模块（而不是塞进 `selector_lint.py` 或 `engine.py`）：

- `selector_lint.py` 的 docstring 明确写了 `pagination` 是**模板**（`a.next` · `page/{n}`）、刻意不 lint ——
  判据与入参都不同，混进去会把那个模块「只判选择器语法」的边界搞脏；
- `engine.py` 是热路径，展示/诊断文案不属于那里。

但**展开必须走引擎的同一份实现**（`_expand_page_url` 的 docstring 写着「唯一实现」）——
本模块只做分类与措辞，绝不复制分支规则。故这里 import 引擎私有助手：判据收敛是刻意的，
一旦引擎改了分派，预览会跟着改而不是悄悄漂移。

**本模块零 IO**：不碰网络 / DB / Redis，纯函数。故端点不接预览限流（同 `/validate-selectors`）。

K 的口径（与引擎 `_render_page` 一致，前端文案照这个写）：**种子本身就是第 1 页**，生成页从 `n=2` 起，
第 n 页打印的数字是 `n - K`。故 **K = 2 −（该站第 2 页 URL 里的那个数字）**：

    站点第 2 页 index_2.html → X=2 → K=0 → 写 {n}
    站点第 2 页 index_1.html → X=1 → K=1 → 写 {n-1}   （河南政务站）
    站点第 2 页 index_0.html → X=0 → K=2 → 写 {n-2}
"""
from .engine import (
    _PAGE_PH_RE,
    _expand_page_url,
    _has_page_placeholder,
    _is_paramjson_pagination,
    resolve_list_pages,
)

_SHOWN = 10  # 预览最多展示的生成页条数（响应很小，其余由 total/truncated 交代）

# 「下一页」CSS/XPath 选择器形态（无占位、非 JSON 片段）—— 无法静态展开，如实告知
_URL_PREFIXES = ("http://", "https://")


def _bare_placeholder(template: str) -> bool:
    """模板**仅由**页码占位构成（`{n}` / `{n-1}`）——没有任何可替换落点。

    这类写法会被 `_is_paramjson_pagination`（判据「以 `{` 开头」）当成 JSON 片段，
    `_paramjson_page_url` 解析失败返回 None → **静默不翻页且零提示**。本函数只负责
    **认出来并解释**，不改运行时分派（见工程说明；真要修须同时加护栏，否则会改走
    branch 6 展开成 `…/a/2` 垃圾 URL 并真的去抓）。
    """
    return bool(_PAGE_PH_RE.fullmatch((template or "").strip()))


def _needs_seed(template: str) -> bool:
    """模板是否依赖种子 URL 的 scheme/netloc/路径（整条 http(s) 模板不需要）。"""
    return not (template or "").strip().startswith(_URL_PREFIXES)


def _is_http(seed: str) -> bool:
    return (seed or "").strip().startswith(_URL_PREFIXES)


def _expand_all(seed: str, template: str, max_pages):
    """按引擎口径展开生成页（n=2 起），返回 (pages, limit)。pages = [{n, url}]。"""
    limit = resolve_list_pages({"max_pages": max_pages})
    pages = []
    for n in range(2, limit + 1):
        url = _expand_page_url(seed, template, n)
        if url:
            pages.append({"n": n, "url": url})
    return pages, limit


def _budget_declared(max_pages) -> bool:
    """调用方是否**显式**给了页数预算（区别于回落到全局默认 50）。

    判据与 `resolve_list_pages` 逐字同口径：None/布尔/非法/<=0 都算「未声明」→ 回落默认。

    为什么要单独说这件事：`total` = 「预算 − 1（种子恒算第 1 页）」，它**不是**站点真实页数。
    入口链接层的 `parse_override` 里根本没有 `max_pages` 这个键（该键是源级/站点层的），于是
    这里恒为 False、`total` 恒等于「默认 50 − 1 = 49」—— 一个与归属源真实会抓多少页**无关**的
    常数。前端据此**不展示**该计数，免得被读成「这个站有 49 页」。
    """
    if max_pages is None or isinstance(max_pages, bool):
        return False
    try:
        return int(max_pages) > 0
    except (TypeError, ValueError):
        return False


def _result(kind: str, message: str, *, ok=True, note="", pages=None, total=0,
            truncated=False, skipped=False, budget_declared=False):
    """`skipped` = 有页因 `n-K<1` 被作废 —— 前端据此决定「一行摘要」还是铺开完整清单。

    这是**结构化信号**，不让前端去猜 `note` 的措辞（那等于镜像后端判定）。
    `truncated` 同理：截断与否看 `total` / `truncated`，`note` 里不再重复一句文案
    （摘要形态下「仅显示前 10 条」是错的 —— 前端只显示前 2 条）。
    `budget_declared` 同上：**是否展示页数计数**由后端给信号，前端不自己判（见 `_budget_declared`）。
    默认取 **False**（保守侧）：只有真走过「展开出页」那几条分支才由 `_paginated` 显式传 True，
    其余分支（空模板 / 缺种子 / 参数不合法 / 展开为空）本就没有页数可展示，落 False 既诚实又防漏传。
    """
    return {
        "ok": ok,
        "kind": kind,
        "message": message,
        "note": note,
        "pages": pages or [],
        "total": total,
        "truncated": truncated,
        "skipped": skipped,
        "budget_declared": budget_declared,
    }


def explain_pagination(seed, template, max_pages=None) -> dict:
    """解释一条 `parse.pagination` 模板会怎么翻页（纯函数，零 IO）。

    返回 `{ok, kind, message, note, pages: [{n, url}], total, truncated}`。
    `pages` 是**引擎真会入队**的那些页（受 `resolve_list_pages` 同一钳制），故「所见即预算内会抓的」。
    但注意它是**上界**：真实轮次会在空页 / 404 提前停。
    """
    seed = (seed or "").strip()
    template = (template or "").strip()
    declared = _budget_declared(max_pages)   # 预算是否由本层显式声明（False → 前端不展示页数计数）

    if not template:
        return _result("empty", "分页模板留空 = 只抓种子页（单页），不翻页。")

    if not seed:
        return _result(
            "no_seed", "先填种子 URL 才能预览翻页：种子本身就是第 1 页，模板按它展开后续页。",
            ok=False,
        )

    # 只有占位、没有落点 —— 引擎会当 paramJson 解析失败 → 静默不翻页（本次要暴露的坑）。
    if _bare_placeholder(template):
        return _result(
            "bare_placeholder",
            "模板只有页码占位、没有落点：引擎会把它当成 paramJson JSON 片段解析失败 → "
            "**静默不翻页**。请写成带周围路径或参数的形式，如 index_{n-1}.html / page/{n} / ?page={n}。",
            ok=False,
        )

    if _needs_seed(template) and not _is_http(seed):
        return _result(
            "bad_seed",
            "相对模板需要一个完整 http(s) 种子 URL 才能展开（当前种子不是）。",
            ok=False,
        )

    # paramJson 片段：原位改写种子 query 的 paramJson 参数。
    if _is_paramjson_pagination(template):
        pages, _limit = _expand_all(seed, template, max_pages)
        if not pages:
            return _result(
                "invalid_paramjson",
                "paramJson 片段不是合法 JSON 对象，展开不出任何页（需形如 "
                '{"pageNo":{n},"pageSize":15}）。',
                ok=False,
            )
        return _paginated("paramjson", "按 paramJson 片段原位改写种子 URL 的 query 参数翻页。",
                          pages, template, budget_declared=declared)

    # 编号模板（`{n}` / `{n±K}`）。
    if _has_page_placeholder(template):
        pages, limit = _expand_all(seed, template, max_pages)
        if not pages:
            # 两回事要分开说：预算本来就只有种子页（正常）vs 偏移大到所有页求值 <1（配置错）。
            if limit <= 1:
                return _result("numbered", "「最大抓取列表页」= 1：本轮只有种子页，不会展开任何后续页。")
            return _result(
                "numbered",
                "按此偏移在任何页码上都求值 < 1（页码不存在），实际翻不出任何页 —— 请核对 K。",
                ok=False,
            )
        skipped = pages[0]["n"] > 2
        note = ""
        if skipped:
            note = (f"偏移使 n={2}…{pages[0]['n'] - 1} 求值 < 1 被跳过（该页不存在）；"
                    f"最早可展开的是 n={pages[0]['n']}。")
        return _paginated("numbered", "按编号模板展开：种子是第 1 页，下列为后续页。",
                          pages, template, note=note, skipped=skipped,
                          budget_declared=declared)

    # 其余非空模板：运行时当「下一页」CSS/XPath 选择器，逐页跟随目标链接，无法静态展开。
    return _result(
        "follow",
        "这是「下一页」链接选择器：运行时逐页跟随页面上匹配的链接，没有可按编号展开的 URL，"
        "因此无法预先预览。",
    )


def _paginated(kind: str, message: str, pages: list, template: str, *,
               note: str = "", skipped: bool = False, budget_declared: bool = False) -> dict:
    total = len(pages)
    return _result(kind, message, note=note, pages=pages[:_SHOWN], total=total,
                   truncated=total > _SHOWN, skipped=skipped,
                   budget_declared=budget_declared)
