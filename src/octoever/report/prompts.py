"""报告叙述的**文风层**（②）与一次性口味（③）—— ① 合规红线**不在**这里。

设计：`docs/report-wizard-design.md` §3.5。三层按"谁能改、改多久"分开：

| 层 | 内容 | 在哪 | 谁能改 |
|---|---|---|---|
| ① 合规红线 | 只复述数字 / 不改标题 / 缺口如实 / 不写"情况良好" | **代码**（`narrative.py::REDLINE`），永远**追加在用户提示词之后** | 平台发版 |
| ② 文风与侧重 | 公文/简报/三句话；术语偏好 | 这张表（`prompt_templates`，`kind=report_narrative`） | **任何登录用户**建自己的 |
| ③ 一句话口味 | 「这份给局长看，短一点」 | **不落库**，只随这一次调用 | 任何人 |

🔴 **① 永远不放开**：报告里"数字只能复述"这条如果可被提示词覆盖，等于把 BR-2 刚
补上的诚实性又拆了。它是**追加**（不是合并、不是替换），所以用户把提示词写成
"随便编"也越不过它。

🔴 **② 的存放复用 `PromptTemplateStore`**（版本 / 回滚 / 留档现成）而不是新造一张表；
新增的 `kind` 列是两个列表互不串味的唯一保障（见 `prompt/store.py::visible`）。
⚠️ 版本号来自 `prompt_template_history`（主表**没有** version 列，理由见
`models/nl2sql.py::PromptTemplateHistory` 的 docstring）。

## 计划钉版本的口径

计划存 `prompt_id + prompt_version`（保存时那一版）。**运行时用当前版本**
（编辑立刻生效），两者不一致时回执里写一行「叙述提示词已从 v3 更新到 v5」：
- ⛔ 不做"运行绝不用新版"⇒ 用户改完永远看不到效果、也永远收不到报错；
- ⛔ 不做"悄悄用新版"⇒ 历史报告的数与文风对不上，而证据链里没有任何痕迹。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

#: 这条链的模板标记（`prompt_templates.kind`）。⛔ 别与问数的 `nl2sql` 混用。
NARRATIVE_KIND = "report_narrative"

#: 文风提示词的长度上限。⚠️ 它是**每份报告**都要进 system 的一次性文本，
#: 上不封顶等于给每份报告加一段任意长的前缀（费用按份数线性涨）。
MAX_STYLE_CHARS = 2000

#: ③ 一句话口味的长度上限（临时、不落库）。
MAX_TONE_CHARS = 200


class PromptScopeError(ValueError):
    """想动别人的模板 / 想改空间公共而权限不够。路由据此回 **403**。"""


def _store(tenant_id: str):
    from ..prompt.store import PromptTemplateStore

    return PromptTemplateStore(tenant_id=tenant_id)


def _shape(tpl, *, viewer: str) -> dict:
    """一条模板的对外形状（**不含 `system_prompt` 全文**，列表页不背这个体积）。

    `can_edit` 是**服务端**算的：个人模板只有建它的人能改；空间公共的只有管理员能改
    （路由再判一次角色）。⛔ 别让前端自己按 owner 猜。
    """
    mine = bool(viewer) and tpl.owner == viewer
    return {
        "id": tpl.id,
        "name": tpl.name,
        "description": tpl.description,
        "owner": tpl.owner,
        "scope": tpl.scope or "tenant",
        "mine": mine,
        "version": tpl.version,
        "updated_at": tpl.updated_at,
        "preview": (tpl.system_prompt or "")[:80],
    }


def list_prompts(tenant_id: str, username: str,
                 is_admin: bool = False) -> list[dict]:
    """当前用户**看得见**的文风模板（空间公共 + 自己建的）。

    `is_admin=True` 时还能看见别人的个人模板 —— **只为**「共享到空间」那一步
    （见 `PromptTemplateStore.visible` 的 docstring：不这样这条推广没人走得通）。
    """
    store = _store(tenant_id)
    return [_shape(t, viewer=username)
            for t in store.visible(owner=username, kind=NARRATIVE_KIND,
                                   is_admin=is_admin)]


def get_prompt(tenant_id: str, username: str, prompt_id: str,
               is_admin: bool = False) -> dict | None:
    """一条模板的**全文**（编辑用）。看不见 / 不存在 ⇒ `None`（路由回同一个 404）。"""
    from ..prompt.store import PromptTemplate

    tpl = _store(tenant_id).get_visible(prompt_id, owner=username,
                                        kind=NARRATIVE_KIND, is_admin=is_admin)
    if tpl is None:
        return None
    data = _shape(tpl, viewer=username)
    data["system_prompt"] = tpl.system_prompt
    return data


def create_prompt(tenant_id: str, *, username: str, name: str,
                  system_prompt: str, description: str = "",
                  is_admin: bool = False) -> dict:
    """建一条文风模板。

    🔴 **任何登录用户都能建**（用户原话：「提示词应该任何一个用户都可以自行创建」）：
    默认落成**个人**模板（`scope=personal`, `owner=username`）。
    只有管理员能直接建空间公共的（否则谁都能把一段烂提示词推给全空间）。
    """
    from ..prompt.store import PromptTemplateStore

    style = (system_prompt or "").strip()
    if not style:
        raise ValueError("文风提示词不能为空")
    if len(style) > MAX_STYLE_CHARS:
        raise ValueError(f"文风提示词太长（上限 {MAX_STYLE_CHARS} 字）")
    scope = "tenant" if is_admin else "personal"
    store = _store(tenant_id)
    tpl = store.create(
        name=(name or "").strip()[:64] or "未命名文风",
        system_prompt=style,
        user_prompt="",                      # 叙述链只用 system 那条
        description=(description or "").strip()[:200],
        is_default=False,                    # 🔴 个人模板不参与 is_default
        owner="" if scope == "tenant" else username,
        scope=scope, kind=NARRATIVE_KIND,
    )
    return _shape(tpl, viewer=username)


def update_prompt(tenant_id: str, *, username: str, prompt_id: str,
                  is_admin: bool, name: str | None = None,
                  system_prompt: str | None = None,
                  description: str | None = None) -> dict | None:
    """改自己的模板；空间公共的只有管理员能改（否则 **403**）。

    改内容**会升版本**（`PromptTemplateStore.update` 先留档旧的）—— 这正是计划
    能显示"已从 v3 更新到 v5"的依据。
    """
    tpl = _store(tenant_id).get_visible(prompt_id, owner=username,
                                        kind=NARRATIVE_KIND, is_admin=is_admin)
    if tpl is None:
        return None
    if not _can_edit(tpl, username, is_admin):
        raise PromptScopeError("这是别人 / 空间的模板，只有创建者或管理员能改")
    patch: dict = {}
    if system_prompt is not None:
        style = system_prompt.strip()
        if not style:
            raise ValueError("文风提示词不能为空")
        if len(style) > MAX_STYLE_CHARS:
            raise ValueError(f"文风提示词太长（上限 {MAX_STYLE_CHARS} 字）")
        patch["system_prompt"] = style
    if name is not None:
        patch["name"] = (name or "").strip()[:64] or "未命名文风"
    if description is not None:
        patch["description"] = (description or "").strip()[:200]
    if not patch:
        return get_prompt(tenant_id, username, prompt_id, is_admin=is_admin)
    store = _store(tenant_id)
    store.update(prompt_id, author=username, **patch)
    return get_prompt(tenant_id, username, prompt_id, is_admin=is_admin)


def delete_prompt(tenant_id: str, *, username: str, prompt_id: str,
                  is_admin: bool) -> bool:
    """删自己的；空间公共的只有管理员能删。不存在 ⇒ `False`（路由回 404）。"""
    tpl = _store(tenant_id).get_visible(prompt_id, owner=username,
                                        kind=NARRATIVE_KIND, is_admin=is_admin)
    if tpl is None:
        return False
    if not _can_edit(tpl, username, is_admin):
        raise PromptScopeError("这是别人 / 空间的模板，只有创建者或管理员能删")
    return _store(tenant_id).delete(prompt_id)


def share_prompt(tenant_id: str, *, username: str, prompt_id: str,
                 is_admin: bool) -> dict | None:
    """把一条**个人**模板共享到空间（`scope: personal → tenant`，`owner` 记为作者）。

    管理员可以推广**别人**的个人模板（作者本人没有这道权限）。

    🔴 这一步**要管理员**：共享出去的模板全空间可见、可被任何计划选中 ——
    谁都能推，等于把"口径怎么写"这件事交给运气。
    """
    if not is_admin:
        raise PromptScopeError("共享到空间需要管理员")
    # ⚠️ 这里**必须**带 `is_admin`：管理员要推广的恰好是**别人**的个人模板
    #（作者不是管理员，他自己共享不了）。不带的话这条路径永远是 404。
    tpl = _store(tenant_id).get_visible(prompt_id, owner=username,
                                        kind=NARRATIVE_KIND, is_admin=is_admin)
    if tpl is None:
        return None
    if (tpl.scope or "tenant") == "tenant":
        return _shape(tpl, viewer=username)          # 已经是公共的 ⇒ 幂等
    _store(tenant_id).update(
        prompt_id, author=username, scope="tenant",
        # 作者留在 `owner` 里不是权限，是"谁写的"——共享后 owner 不再是可见性判据，
        # 但列表里还要能说出这句文风是谁的。
        owner=tpl.owner or username)
    return get_prompt(tenant_id, username, prompt_id, is_admin=is_admin)


def _can_edit(tpl, username: str, is_admin: bool) -> bool:
    if (tpl.scope or "tenant") == "personal":
        return bool(username) and tpl.owner == username
    return bool(is_admin)


def resolve_for_run(tenant_id: str, username: str, prompt_id: str,
                    pinned_version: int = 0) -> tuple[str, dict]:
    """运行时取文风：`(style_system_prompt, info)`。**永远不抛**。

    `info` 里给三类事实（都进回执 / 运行记录，⛔ 不静默）：
    - `prompt_id` / `prompt_name` / `prompt_version`：这次**实际**用的是哪条、哪版；
    - `pinned_version`：计划保存时那一版；
    - `note`：漂移或缺口的人话（"已从 v3 更新到 v5" / "模板不存在或不可见…"）。

    空 `prompt_id` ⇒ 不套文风（只走 ① 红线），`info` 全空。
    """
    info = {"prompt_id": "", "prompt_name": "", "prompt_version": 0,
            "pinned_version": int(pinned_version or 0), "note": "",
            #: 这次**真的**取到模板了没有。调用方靠它决定是"照跑"还是"当 400 拦下"。
            "found": False}
    pid = (prompt_id or "").strip()
    if not pid:
        return "", info
    try:
        tpl = _store(tenant_id).get_visible(pid, owner=username,
                                            kind=NARRATIVE_KIND)
    except Exception as e:      # noqa: BLE001 —— 读模板失败⛔ 不许拖垮整份报告
        logger.warning("[report] 文风提示词读取失败（%s）：%s", pid, e)
        info.update(note="叙述提示词读取失败，本次只用平台合规红线生成")
        return "", info
    if tpl is None:
        # 🔴 删了 / 转成别人的了：**不回落成"没有文风"而不说** —— 用户会以为文风还在。
        info.update(prompt_id=pid,
                    note="叙述提示词不存在或你已无权使用，本次只用平台合规红线生成")
        return "", info
    version = int(getattr(tpl, "version", 1) or 1)
    info.update(prompt_id=tpl.id, prompt_name=tpl.name, prompt_version=version,
                found=True,
                note=(f"叙述提示词已从 v{pinned_version} 更新到 v{version}"
                      if pinned_version and version != int(pinned_version) else ""))
    return tpl.system_prompt or "", info
