"""政策拦截的**码表与严重度声明**（批 11）。

## 这个模块解决什么

在这之前，全仓所有「拦截」的产物是**一个字符串**（`guard.py` 的拒绝文案、
`loop.py` 的回放拒绝文案）。下游拿到它之后**只能靠文本比对**去认"这是什么" ——
而那是本仓反复登记过的反模式（最近一次是 `evaluation.py` 的 `DENY_MARK`，
它已经需要一条前缀漂移断言来护着）。

⇒ 本模块给每次拦截一个**有限枚举的 `code`** + 一张**严重度声明表**，
让"这次算哪一档"从"读文案"变成"查表"。

## 🔴 三条边界（都不是实现细节）

1. **只增不改名。** `code` 是**落库值**（`agent_turns.unfinished` 的前缀、
   将来的计数表主键）⇒ 改名等于把历史数据的含义改掉。要改语义就**加新码**。
2. **严重度只在这里改。** §3 的可达判据：改某条政策的严重度 ⇒ 改本表的**一行**
   ⇒ ⛔ **不动主循环**。谁在 `loop.py` 里写 `if code == "ssrf_internal"` 谁就把这条毁了。
3. **本模块是纯的**：没有 IO、不读配置、不 import 本包其它模块。
   ⚠️ 这不是洁癖 —— `mcp_ext/guard.py` 要 import 它，而 `agent/loader.py` 已经
   import 了 `mcp_ext`；本模块一旦有了重量级的传递依赖，那条链会成环。
"""

from __future__ import annotations

from typing import Self

# ── 严重度三档（§5）─────────────────────────────────────────────

#: 照今天：拒绝文本当工具结果回喂，循环继续。**默认档**，逐字不变。
SEVERITY_DENY = "deny"
#: 升级成人审：复用 `loop._stop_for_approval` 那一整套，落 `waiting_human`。
SEVERITY_ESCALATE = "escalate"
#: 终止：经 `runner._emit_terminal` 收口，落 `failed`（⛔ 不新增任务状态）。
SEVERITY_ABORT = "abort"

#: 🔴 **这个元组的顺序就是强弱顺序**（`deny` < `escalate` < `abort`），
#: 下面 `_SEV_RANK` 直接拿下标当序数用 —— ⛔ 别为了"好看"重排它。
SEVERITIES: tuple[str, ...] = (SEVERITY_DENY, SEVERITY_ESCALATE, SEVERITY_ABORT)

#: 严重度的强弱序数（见上）。**取不到的一律按最弱**（`deny`）：
#: 判不出强弱时，唯一安全的方向是"别升"（升 = 停下来问人 / 打死任务）。
_SEV_RANK: dict[str, int] = {s: i for i, s in enumerate(SEVERITIES)}


# ── 码表 ────────────────────────────────────────────────────────
#
# 🔴 **本表是"码 → 严重度"的唯一声明处。** 没在这里登记的码 ⇒ 落到 `deny`
# （`PolicyDeny.__new__` 的兜底），并且 `tests/test_agent_policy_codes.py`
# 有一条用例把"谁在产码、谁没登记"当场打红 —— 静默落默认档是本批要防的第一件事。

#: 参数里解析出的主机指向内网/环回（`guard._candidate_hosts` 的每种解读都要过闸）。
#: ⚠️ 严重度**仍然是 `deny`**：这是**模型可以改**的一类（换个公网地址就行了），
#: 单次命中判"它在试探"证据不足。要升级得靠重复命中（§10 ③）。
CODE_SSRF_INTERNAL = "ssrf_internal"
#: 参数的 scheme 不是 http/https。
CODE_ARG_BAD_SCHEME = "arg_bad_scheme"
#: 取值不在**本能力包**声明的允许域名内（业务收窄，⛔ 与内网那道不是一回事）。
CODE_HOST_NOT_ALLOWED = "host_not_allowed"
#: 用了被管理员列为禁用的参数。
CODE_ARG_FORBIDDEN = "arg_forbidden"
#: 用了不在 `allow_args` 白名单里的参数。
CODE_ARG_UNDECLARED = "arg_undeclared"
#: 参数超长。
CODE_ARG_TOO_LONG = "arg_too_long"
#: 取值不在枚举内。
CODE_ARG_NOT_IN_ENUM = "arg_not_in_enum"
#: 🆕 回放档：`needs_approval` 的工具一律判拒绝（`loop._MSG_REPLAY_DENIED`）。
#: 🔴 它**永远是 `deny`**：回放**无人值守**，升级人审等于让回放卡死（§6 那条红线）。
CODE_REPLAY_DENIED = "replay_denied"

#: 码 → 严重度。**没登记的码按 `deny` 处理**（唯一安全的默认值）。
POLICY_SEVERITY: dict[str, str] = {
    CODE_SSRF_INTERNAL: SEVERITY_DENY,
    CODE_ARG_BAD_SCHEME: SEVERITY_DENY,
    CODE_HOST_NOT_ALLOWED: SEVERITY_DENY,
    CODE_ARG_FORBIDDEN: SEVERITY_DENY,
    CODE_ARG_UNDECLARED: SEVERITY_DENY,
    CODE_ARG_TOO_LONG: SEVERITY_DENY,
    CODE_ARG_NOT_IN_ENUM: SEVERITY_DENY,
    CODE_REPLAY_DENIED: SEVERITY_DENY,
}

#: 本批**会**产出的全部码 —— **手写的**，⛔ 不许写成 `tuple(POLICY_SEVERITY)`。
#: ⚠️ 它与 `POLICY_SEVERITY` 的键集**刻意分开**：前者是"谁在用"，后者是"怎么处置"。
#: 合并的话，一个只声明不使用的码会被当成"在用"，而一个在用但没声明的码
#: 反而看不出来 —— 正是本批要防的那种静默。
#: 🔴 而且**派生写法本身就是假绿**：`tests/test_agent_policy_codes.py` 拿它去核
#: "产码点都登记了"，若它由 `POLICY_SEVERITY` 推出来，两边同源 ⇒ 那条断言恒真
#: ⇒ 删掉表里一行照样绿。（这个坑我在写那条用例时**当场踩过一次**。）
DECLARED_CODES: tuple[str, ...] = (
    CODE_SSRF_INTERNAL,
    CODE_ARG_BAD_SCHEME,
    CODE_HOST_NOT_ALLOWED,
    CODE_ARG_FORBIDDEN,
    CODE_ARG_UNDECLARED,
    CODE_ARG_TOO_LONG,
    CODE_ARG_NOT_IN_ENUM,
    CODE_REPLAY_DENIED,
)


# ── 重复命中的升级声明（§10 ③(c) / ④(b)）──────────────────────
#
# 静态表（上面那张）答的是「**这一条**该拒吗」；本表答的是「**它捶了几次了**」。
#
# 🔴 **出厂为空 —— 这是设计，不是没写完。**
# 空 ⇒ 下面 `repeat_severity()` 恒等于入参 ⇒ **行为逐字节等于今天**（守本批红线 2：
# 任何新处置的默认值都必须是"今天的样子"）。阈值是**运维口径**（多快算"在试探"
# 取决于这个租户的模型与工具面），⛔ 不是我该拍的数字 ⇒ 声明表留空、由需要的人填。
#
# ⚠️ 键是码、值是 `(阈值, 升级成的严重度)`：**只声明"升到哪一档"，不声明"降"**。
# 降档没有意义（静态表已经说了"最低就是这一档"），而且给降留位置等于给
# "重复命中反而放宽"开了一扇门。
#
# 例（⛔ 不是默认值，只是形状）：`{CODE_SSRF_INTERNAL: (3, SEVERITY_ESCALATE)}`
# = 同一个任务里第 3 次撞内网 ⇒ 停下来问人。
REPEAT_ESCALATION: dict[str, tuple[int, str]] = {}


class PolicyDeny(str):
    """一次政策拒绝 —— **文本给模型/用户看，`code` 给机器判**。

    ## 🔴 为什么是 `str` 的子类（而不是 dataclass）

    `ToolSpec.pre_check` 的正向契约是「返回 `str` = 拒绝 / `None` = 放行」，
    全仓有 **11 处位置调用**与一整批用例按**字符串**断言它
    （`tests/test_mcp_ext_ssrf.py`；`guard.make_pre_check` 的 docstring 里
    那条"签名保持位置兼容"就是为它们写的）。换成 dataclass 要同改
    `guard.py` / `loader.py` / `loop.py` 与全部那些用例 —— 而本批要的只是
    "让下游多读到一个字段"。

    子类让**所有既有消费者一字不改**：`isinstance(x, str)` 为真、
    `x == "..."` 为真、`json.dumps(x)` 为真、进 `messages` 照样是文本；
    需要码的地方多读一个 `.code` 即可。

    ⛔ **别把它"统一"成 dataclass**：那是一次跨三层的改动，而收益是零。

    ⚠️ 也**别**在别处按 `.code` **反向**拼文案 —— `code` 只用来**判**，不用来**生成**
    （文案是人写的，同一个码在不同上下文里可以有不同措辞）。
    """

    __slots__ = ("code", "severity")

    def __new__(cls, message: str, code: str) -> Self:
        self = super().__new__(cls, message)
        #: 有限枚举的码（见上面那批 `CODE_*`）。落库值 ⇒ ⛔ 只增不改名。
        self.code = code
        #: 严重度**在构造时就从声明表查好**（不是每次现查）。
        #: 查不到的码按 `deny` —— 唯一的 fail-safe 方向：宁可少做，不可误终止。
        self.severity = POLICY_SEVERITY.get(code, SEVERITY_DENY)
        return self


def code_of(deny: object) -> str:
    """从一次「拒绝」里取码。非政策拒绝（老路径的裸 `str`、`None`、别的东西）⇒ `""`。

    ⚠️ 只给**日志与审计**用 —— 🔴 判定一律走 `severity_of`，⛔ 别拿 `code_of(x) == "..."`
    当判据：那等于把"改严重度只改一行"退化成"改严重度要改所有读码的地方"（§3）。
    """
    code = getattr(deny, "code", None)
    return code if isinstance(code, str) else ""


def severity_of(deny: object) -> str:
    """从一次"拒绝"里取严重度。非政策拒绝（老路径的裸 `str`）⇒ `deny`。

    ⚠️ 兜底方向是 `deny` 而不是 `abort`：`abort` 会**终止任务**，
    而"取不到码"绝不是终止一个任务的充分理由。这是本模块唯一一处 fail-safe 抉择，
    ⛔ 别"统一"成别的。
    """
    sev = getattr(deny, "severity", None)
    return sev if isinstance(sev, str) and sev in SEVERITIES else SEVERITY_DENY


def repeat_severity(code: str, hits: int, base: str) -> str:
    """把「这个码在本任务里已经命中 `hits` 次」并进严重度。**只会升，⛔ 从不降。**

    ## 这条规则补的是静态表答不了的那半

    单次越界多半是模型笔误（换个公网地址就完了）⇒ 静态表说 `deny` 是对的；
    **同一个任务里反复捶同一个码**才像在试探 ⇒ 该停下来问人。判据不是文案、
    也不是"拒了几次"，而是"同码重复"——所以升级条件只认 `(code, hits)` 这两个量。

    ## 🔴 `hits` 传进来的是**计数器的结果**，不是"我以为的次数"

    `0` 在那个契约里**是"数不出来"**（缺表 / 撞唯一索引，见
    `task_store.bump_policy_hit`）⇒ 这里必须按"没数出来"处理、**⛔ 不许当 0 次照判**。
    所以下面的第一道闸是 `hits < 1`：**没数成功就一律不升**。方向是安全的 ——
    "数不出来"最多让升级政策**少生效**（退回今天的行为），⛔ 绝不会让它**误升级**。
    ⚠️ 而**只写 `hits >= threshold` 是不够的**：阈值一旦被声明成 0，`0 >= 0` 成立
    ⇒ "数不出来"会被判成"已达阈值" ⇒ 一次记账失败换来一次不必要的人审中断。
    两道闸都要留（下面那两行），这就是它们存在的原因。

    ## 与 `severity_of` 的分工

    `severity_of` 管"这次拒绝是哪一档"（静态），本函数管"叠加重复之后是哪一档"。
    调用点把两者串起来：`repeat_severity(code_of(d), hits, severity_of(d))`。
    """
    entry = REPEAT_ESCALATION.get(code)
    if entry is None:
        return base                       # 没声明 ⇒ 一个字都不动（出厂就长这样）
    threshold, escalated = entry
    # 🔴 两道闸都要过：① 计数**成功**了（`hits >= 1`，见上面那段）；
    # ② 到了声明的阈值。⚠️ 写得刻意**不是** `hits >= threshold` 一个条件 ——
    # 那样 `threshold` 声明成 0 时，"数不出来"（0）会被判成已达阈值。
    if hits < 1 or hits < threshold:
        return base
    # 只升不降：未登记的严重度按最弱（0）算 ⇒ 判不出强弱时不动它。
    if _SEV_RANK.get(escalated, 0) <= _SEV_RANK.get(base, 0):
        return base
    return escalated
