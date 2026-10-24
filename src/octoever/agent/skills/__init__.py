"""「技能」—— 平台可维护、可版本化、可逐条开关的**能力封装**。

## 一个实体，两种驱动模式

| 模式 | 模块 | 注入方式 | 进度 | 选择 |
|---|---|---|---|---|
| `prompt` | 本包的 `prompt.py` | 装配时**一次性**拼进 `messages[0]` | **无**（模型自律） | 可多选叠加 |
| `staged` | 本包的 `staged.py` | 建立时注入第 0 步，此后**逐轮**追加目标步 | **平台持有** | 互斥单选 |

🔴 **两者是同一个技能层的两种模式，⛔ 不是两个产品概念** ——
这一条是 `docs/archive/agent-skill-unification-design.md` 的结论，也是本包存在的原因。
合并后 `drive_mode` **表达**这个差异，⛔ **不是把两种统一成一种**：
统一会让"两条 staged 抢同一轮"这类问题重新出现且**无红灯**。

## 目录现状

| 文件 | 是什么 | 历史 |
|---|---|---|
| `spec.py` | **公共面**：`DRIVE_*` / `SOURCE_*` / 公共正则 / `drive_mode_of()` | S2 新建 |
| `prompt.py` | `prompt` 模式（「方案」，`ScenarioSpec`） | S1 从 `agent/scenarios.py` 搬来 |
| `staged.py` | `staged` 模式（「流程」，`FlowSpec` / `StepSpec` / `Predicate`） | S1 从 `agent/flows.py` 搬来 |
| `registry.py` | **合并注册表**：`SKILLS` / `get_skill()` / `drive_mode_of` 的调用面 | S3′ 新建 |
| `catalog.py` | **统一目录 + 统一选择面**：`catalog()` / `validate_and_split()` | S3′ 新建 |
| `zipguard.py` | zip 的形状与解压安全（R-2 全套，**唯一实现**） | S5′a 新建 |
| `frontmatter.py` | `SKILL.md` 的**窄** frontmatter 解析（⛔ 不用 PyYAML） | S5′a 新建 |
| `uploaded.py` | `source=uploaded` 的登记 / 读取 / 装卸（磁盘是唯一真值） | S5′a 新建 |
| `card.py` | 上传技能的 **L1 名片**（挂进 system 的只有名片，正文按需展开） | S5′b 新建 |

🔴 **`registry.py` / `catalog.py` 是"界面那一块"，⛔ 不是注入路径**（S3′）：
它们只回答"这个 id 是哪条技能"与"管理员勾了哪几条"，**一行挂载逻辑都没有**。
注入仍然走上面那两条**刻意分开**的路（`prompt.mount_block` 装配期一次性 /
`staged.mount_block` 逐轮追加）—— 合成一条会让"平台持有进度"这个保证消失。

🔴 **存储仍是两个键**（`agent_config["scenario_ids"]` 列表 /
`agent_config["flow_id"]` 单值）：合并的是**实体 / 目录 / 线 / UI**。
单值键让"两条 staged 抢同一轮"**结构上不可能**（⛔ 不是靠校验拦住）。

⚠️ **两个模块里仍各有一套同名私有件**（`_resolve` / `_validate_registry` /
`mount_block` / `catalog` / `BLOCKED_*` 等）—— 这正是**没有**把它们并成单个文件的
理由：并了就得改私有名 ⇒ 碰测试 ⇒ 不再是"纯搬家"。**S2 也没有并**：
公共面只收**真正共用的常量与形状**，两套 catalog / mount_block 的**形状与语义
一个字没动**（判据：行为逐字节不变）。

🔴 **`_ID_RE` / `_VERSION_RE` 是唯一的例外** —— 它们从两个模块**收进 `spec.py`**
（各留一行指针注释）。收它们是因为"同一条规则写两遍"的失效形态是
**静默**的（改了一处、另一处照旧）。⚠️ 但 `staged.py` 的 `_STEP_ID_RE` **留在原地**：
它与 `_ID_RE` 今天同形，却是**另一条规则**（步骤 id ≠ 技能 id），⛔ 别顺手合并。

🔴 **本包不从这里 re-export**：无人使用的转出面 = 一层"逐字节等价"的死代码。
消费方直接 `from .skills.prompt import ...` / `from .skills.staged import ...`，
路径本身就说明了**是哪种模式**。⚠️ `spec.py` 里的东西该走 `from .spec import ...`，
⛔ 别加一句 `from .prompt import *` 把它变相转出来。

## 红线（改这个包之前先读）

1. **`scripts/` 绝不执行** —— 技能只**引用**已注册的工具名，⛔ 不携带可执行体。
2. **工具集不收窄** —— 挂上一条技能**不会**让别的工具消失。
3. **缺键 = 关**（白名单）。⛔ 绝不用停用表 —— 技能注入的是**指令文本**，
   自动发版注入 = **静默改变模型行为**。
4. **⛔ 不做自然语言条件**（`staged` 的谓词必须**窄到可判定**）。
"""
