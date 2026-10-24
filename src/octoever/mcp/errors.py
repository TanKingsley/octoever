"""回环调用的状态码 → 给模型看的中文解释。

**为什么值得单独一个模块**：MCP 工具返回的字符串是**模型读的**，不是人读的。
一个裸的 `{"detail": "Forbidden"}` 会让模型继续换参数重试；而「当前空间未开通
『爬虫采集』模块，重试无用」能让它当场停下来告诉用户。所以这里的分支不是
为了好看，是为了**终止无意义的重试循环**。

🔴 这里**只做翻译，不做判定**。任何「该不该放行」的判断都已经在真端点的那道
闸门里做过了（`require_module` / `require_permission`），这里再去推断一遍就是
在第二处镜像授权逻辑 —— 正是本设计反复禁止的事。
"""

from __future__ import annotations

import json


def _detail_of(body: str) -> str:
    """尽力从响应体里取出 `detail` 字段。

    取不到就返回空串 —— **绝不把原始 body 整个抛给模型**：它可能是一整页
    HTML 错误页（nginx 502 那种），塞进上下文纯属烧 token。
    """
    if not body:
        return ""
    try:
        data = json.loads(body)
    except (ValueError, TypeError):
        return ""
    if isinstance(data, dict):
        d = data.get("detail")
        if isinstance(d, str):
            return d
    return ""


#: `(工具, 状态码)` → 追加在通用文案后的**下一步动作**。
#:
#: 🔴 这一层**只加动作引导，不改判定** —— 谁该放行仍由真端点的闸门决定。
#: 它存在的理由很具体：通用文案里 `429` 的兜底是「请稍后重试」，而这句话对写工具
#: 恰恰是**错的指令**。对同源并发守卫（409）来说重试**永远不会成功**，
#: 正确动作是去看那一次进行中的 run；配额（429）也一样，重试只会白烧请求。
#: 模型读到一个「说了等于没说」的兜底就会开始换参数重试 —— §7.3 要治的就是这个。
_NEXT_STEP: dict[tuple[str, int], str] = {
    ("octoever_crawl_run", 409): (
        "该采集源已有一轮采集正在进行中（同源并发守卫）。"
        "**不要重试**。要查那一轮的进度，先 octoever_sources_list 找到该源 —— "
        "它带回的 run_state.run_id 就是正在跑的那一轮（`crawl/runner.py:250`），"
        "再拿这个 id 调 octoever_crawl_status(run_id)。"
        # 🔴 2026-09-25 更正（`docs/archive/agent-crawl-run-tool-design.md` §11.1）：
        # 这里原来写的是「响应体里会带 run_id，直接用它」—— **假的**。
        # `crawl/routes.py:919-922` 抛的是 `HTTPException(409, detail=str(e))`，
        # 响应体只有 `{"detail": …}`，**没有任何 run_id**（活动 run 的 id 在
        # **另一个进程**的 `_run_state` 里，这一侧根本不知道）
        # ⇒ 那句文案在教模型去一个不存在的字段里找东西（本仓点名的"假描述陷阱"）。
        # ⚠️ `octoever_crawl_status` 的 run_id 是**必填位置参数**（`server.py:332`），
        # 所以"不带 run_id 直接查"这条路**不存在** —— 改这句时必须走 sources_list 中转。
    ),
    ("octoever_crawl_run", 429): (
        "今日采集配额已用尽，**重试无用**。可用 octoever_crawl_quota 查看用量，"
        "或请管理员提高配额、或等次日配额重置。"
    ),
}


def map_status(status: int, body: str, tool: str) -> str:
    """把 HTTP 状态码翻译成一句给模型看的话。"""
    detail = _detail_of(body)
    nxt = _NEXT_STEP.get((tool, status))

    if status == 401:
        # 走到这里说明 key 本身有问题（无效 / 已吊销 / 已过期 / 绑定用户已删）。
        # 🔴 明确说「重试无用」：换参数、换工具都不会改变这个结果。
        return (
            f"调用失败：API 密钥无效或已被吊销（401）。请让管理员在「用户中心 → API 密钥」"
            f"检查这把密钥的状态；重试无用。{(' 详情：' + detail) if detail else ''}"
        )

    if status == 403:
        # 403 有两个来源，而**区分它们只能靠 API 自己给的 detail**：
        #  - 模块闸门（①）：该空间没买这个模块 → 换参数也没用
        #  - 权限闸门：这个用户的角色不够 → 换个用户才行
        # 不在这里猜，直接把 detail 带出去，但补一句「别重试」的引导。
        extra = detail or "该身份无权访问此接口"
        return (
            f"调用失败：无权访问（403）。{extra}。"
            f"若是「模块未开通」，需管理员在空间管理里为该空间开通对应模块；"
            f"若是「权限不足」，需更换一个权限更高的用户。重试无用。"
        )

    if status == 400:
        # 🔴 2026-09-25 新增（`docs/archive/agent-crawl-run-tool-design.md` §11.2）：
        # 少了这一支，400 会落到最后那句「返回了**意外的**状态码 400」——
        # 而「源未批准/未启用」是一次**完全正常**的业务拒绝，说成"意外"会把
        # 用户引去查平台故障（方向完全错）。
        # ⚠️ **不带"重试无用"**：400 有两个来源 —— 「参数不合法」（改参数就能过）
        # 与「当前状态不允许」（改了也没用），**API 的 detail 分得清、这一层分不清**
        # ⇒ 与 403 那条同一条纪律：不在这里猜，把 detail 原样带出去。
        return (f"调用失败：请求被拒绝（400）。"
                f"{detail or '参数或当前状态不允许这次调用'}。")
    if status == 404:
        return f"调用失败：目标不存在（404）。{detail or '请检查传入的 ID 是否正确'}。"
    if status == 409:
        base = f"调用失败：状态冲突（409）。{detail or '该对象当前处于不允许此操作的状态'}。"
        return f"{base} {nxt}" if nxt else base
    if status == 422:
        return f"调用失败：参数不合法（422）。{detail or '请检查参数类型与取值范围'}。"
    if status == 429:
        base = f"调用失败：请求过于频繁或已达配额（429）。{detail or '请稍后重试'}。"
        return f"{base} {nxt}" if nxt else base
    if 500 <= status:
        # 服务端错误是**唯一**值得重试的一类：明确说出来，否则模型会一律放弃。
        return f"调用失败：服务端错误（{status}）。{detail or '这是平台内部问题，可稍后重试'}。"
    return f"调用失败：{tool} 返回了意外的状态码 {status}。{detail or ''}".rstrip()
