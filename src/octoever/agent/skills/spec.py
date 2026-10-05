"""技能层的**公共面** —— 两种驱动模式共享的常量、形状与读取口。

## 🔴 为什么是"公共面"，而**不是**一个统一的 `SkillSpec` 类

两种模式的字段**顺序不同**：

- `prompt.ScenarioSpec`：`id, name, description, `**`instruction`**`, tools, params, version, requires_modules`
- `staged.FlowSpec`：`id, name, description, `**`steps`**`, version, requires_modules`

合成一个 dataclass ⇒ 必然要动某一方的字段位置。而本仓对这件事的纪律是
**「位置传参并非不可能，插在中间会让某个调用方静默错位」**
（`registry.ToolSpec` 与 `prompt.ScenarioSpec` 两处 docstring 逐字写着）⇒
那么做是**明知故犯**（用例里 `F.Predicate(PRED_TOOL_FAILED, to=…, tool=…)` 就是位置传的）。

⇒ 统一的载体不是**一个类**，而是**一层公共面**：

| 载体 | 内容 |
|---|---|
| 本模块的常量 | `DRIVE_*` / `SOURCE_*` / 公共正则 |
| 每个 dataclass 的**类属性** | `drive_mode` / `source` —— ⚠️ **无注解 ⇒ 不是 dataclass 字段**，不进构造器、不动字段顺序 |
| `drive_mode_of()` | 唯一的读取口（顺带校验取值域） |

## ⚠️ 本批（S2）刻意**不做**的事

- ⛔ **不加 `get_skill()` / `SKILLS` 合并视图** —— 它们的生产消费者在 S3
  （`load_skill` 要按 id 找到**任意**一条）。现在加 = 死代码，正是本仓最忌讳的
  "空表逐字节等价"。
- ⛔ **不动任何 `catalog()` / `mount_block()` 的形状与返回值语义** ——
  对外契约一个字不改，判据与 S1 同：**行为逐字节不变**。
"""

from __future__ import annotations

import re

# ═══════════════════════════════════════════════════════════
#  驱动模式 —— 同一个技能层的两种走法
# ═══════════════════════════════════════════════════════════

#: 装配时**一次性**拼进 `messages[0]`，此后每轮都在（常驻）。进度由模型自律。
DRIVE_PROMPT = "prompt"

#: 建立时注入第 0 步，此后**逐轮**追加目标步。进度由**平台持有**。
DRIVE_STAGED = "staged"

DRIVE_VALUES = (DRIVE_PROMPT, DRIVE_STAGED)

#: 🔴 驱动模式**互斥**的说法只对 `staged` 成立：`prompt` 可多选叠加、
#: `staged` 互斥单选（两条 staged 会**抢同一轮**且**无红灯**）。
#: ⇒ 这一条**不能**塞进本模块当公共规则 —— 它是模式特有的，留在各自模块里。

# ═══════════════════════════════════════════════════════════
#  来源 —— 谁写的这条技能
# ═══════════════════════════════════════════════════════════

#: 代码里声明（发版才变）。加一条 = 一次发版，这是**故意**的摩擦。
SOURCE_PLATFORM = "platform"

#: ✅ **已实现**（上传面 S5′a · L2 按需展开 S5′b）—— ⚠️ **这句原写「⏸ 尚未实现（S4）」，
#: 是 S4 规划期的旧注释，2026-10-04 订正**：上传端点已落
#: （`admin/agent_skill_routes.py:74` `POST /agent/skills/upload`），展开端也已落
#: （`tools.py:2222` `_load_skill`，自述「L2，S5′b」）。⚠️ 曾有人据这句旧注释
#: 把上传当成未完项 —— ⛔ 别再用注释当完成度判据，去 `grep` 实现。
#: 设计上它只能靠 L2 按需展开，所以上传**确实**排在 L2（S3）之后 —— 这一句仍然成立。
#: 🔴 它打破 `platform` 那条不变式（"⛔ 不执行任何字符串"），代价是
#: **"谁能上传" = "谁能改模型行为"** ⇒ 权限口径必须显式拍（设计稿 §8 拍板 3：超管）。
SOURCE_UPLOADED = "uploaded"

SOURCE_VALUES = (SOURCE_PLATFORM, SOURCE_UPLOADED)

# ═══════════════════════════════════════════════════════════
#  公共形状
# ═══════════════════════════════════════════════════════════

#: 技能 id 的字符集。⛔ 刻意窄：它要进 `agent_config` 的键、要出现在 `blocked_by`
#: 串里、将来还要进 URL。带 `/` 或空格会让上面每一处各写一遍转义，
#: 而漏掉一处就是"存进去了但匹配不上"。
_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")

#: 版本号形状（`1.0.0`）。与语义包 `SkillPack.version` 同形，便于将来一起搬。
#: ⚠️ 只管**写了版本号**的那一档 —— 上传的技能**可以不写**（见 `version_label`）。
_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")


def version_label(version: str | None) -> str:
    """给人 / 给模型看的**那一截版本串**。🔴 **唯一读口**，⛔ 别自己拼 `v{version}`。

    「未版本化」是一条**合法状态**（2026-10-05 拍板：`SKILL.md` 可以不写 `version`，
    因为生态里流通的技能包普遍只有 `name` + `description`）⇒ `version` 是 `None`。

    这么做是为了**堵住 `None` 漏出去**：它一漏，就会变成名片里那句
    「### 某某（vNone）」（而名片是**常驻系统提示词**，模型每轮都读得到）、
    L2 展开出的正文抬头、以及界面上的版本那一格。三个地方各写一遍判空，
    迟早有一处漏 —— 所以收成这一个函数。
    """
    return f"v{version}" if version else "未版本化"


def drive_mode_of(spec) -> str:
    """读出这条技能是哪种驱动模式。**唯一的读取口**。

    🔴 取值不来自实例字段，而来自**类属性**（`ScenarioSpec.drive_mode` /
    `FlowSpec.drive_mode`）。这么设计是为了让"加一个新模式"时**必须**显式声明它 ——
    忘了声明 ⇒ 这里当场炸，而不是静默按 `prompt` 处理
    （静默的后果是"这条技能每轮都被整段注入"，也就是它**永远按需展开不了**）。
    """
    mode = getattr(spec, "drive_mode", "")
    if mode not in DRIVE_VALUES:
        raise ValueError(
            f"{type(spec).__name__} 没有声明合法的 drive_mode（拿到 {mode!r}）；"
            f"合法取值只有 {list(DRIVE_VALUES)} —— 在类体里加一行 "
            "`drive_mode = DRIVE_*`（⚠️ **无注解**，否则会变成 dataclass 字段）")
    return mode
