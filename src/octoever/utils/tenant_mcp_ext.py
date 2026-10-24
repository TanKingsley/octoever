"""按租户开通「外部工具」—— 读取、归一与缓存（外部 MCP 客户端 P0b）。

🔴 **本模块是 `utils/tenant_features.py` / `utils/tenant_packs.py` 之后的第三个成员。
它上面挂着两个键，默认值方向**正好相反** —— 这不是笔误，是两件不同的事。**

| 键 | 归一函数 | 缺键含义 | 读不到时回落 | 管的是 |
|---|---|---|---|---|
| `mcp_ext.enabled` | `mcp_ext_on` | **关** | 关 | **授权**：允不允许把本空间数据发给平台外的第三方 |
| `mcp_ext.disabled_skills` | `skills_off` | **全开** | 空集 | **运营裁剪**：平台已决定要用的那批包，本空间不想要哪个 |
| `mcp_ext.disabled_tools` | `tools_off` | **全开** | 空集 | **运营裁剪**：本空间**不想要哪个内置工具**（裸名） |

**为什么同一个 dict 里三个键方向可以相反**：`enabled` 的键是「**允不允许把数据发给平台外的
第三方**」—— 默认给全 = **给所有存量空间静默开通一个第三方工具面**，没有任何人点过同意
（设计稿 R4：这是全案唯一「写错就变成安全事故」的地方）⇒ 必须**缺键 = 关**。
而两个 `disabled_*` 的前提（授权 / 平台自带）**都不需要空间点头**，它们只是做裁剪 ⇒
缺键 = 全开，空间自动跟随平台新增的包与工具。

🔴🔴 **`disabled_tools` 骑在这一列上，但它跟「外部工具」毫无关系。** 内置工具
（`sql_query` / `kb_search` / …）是**平台自带**的，不需要任何授权 —— 借 `mcp_ext` 这一列
只是**零迁移**（`api/schemas.py` 的 `mcp_ext` 是无类型 `dict`，多一个子键不触发任何校验）。
⇒ **内置工具的读函数绝不碰 `enabled`**：`build_tools` 若顺手看一眼 `mcp_ext_enabled()`，
则**所有没开通外部工具的空间会连 `sql_query` 一起丢**（模块静默退化成普通聊天）。
那座悬崖在 ⑥ 刚出现过一次（`v0.116.0` → `v0.116.1`），别再挖一遍。

⇒ 🚨 **绝不能把 `enabled` 塞进 `features` 那个 dict、也绝不能写成 `feats.get("mcp_ext", True)`。
`features` 与本键默认值方向相反，合并 = 必然有一边写错。**

🔴 **命名纪律：本模块的函数名一律带 `off` / `disabled`。**
`disabled_skills` 是**停用表**（列出来的才算停用），所以归一函数叫 `skills_off`、
对外读取叫 `mcp_ext_disabled_skills`。**本模块不允许再出现 `skills_on` 这个反义名** ——
留着它的话，读 `loader.py` 里 `in space_disabled` 那一行的人会照名字理解，
把它「修」成 `not in`（静默全关）、写侧同理（静默全开），而两次都不会有任何用例变红。
`disabled_tools` / `tools_off` / `builtin_tools_off` 同一纪律。
"""

from __future__ import annotations

import logging
import threading
import time

logger = logging.getLogger(__name__)


def mcp_ext_on(raw: dict | None) -> bool:
    """把库里读到的原始值归一成开关。**缺键 / 非 dict / 值畸形 ⇒ 关**（fail-closed）。

    只认显式的真值：`{"enabled": true}`。其余一切（NULL / `{}` / 脏 JSON / `{"enabled": "yes"}`）
    都当未开通 —— 这里没有"宽容解读"的余地，宽容的方向是**把数据发给第三方**。
    """
    if not isinstance(raw, dict):
        return False
    return raw.get("enabled") is True


def skills_off(raw: dict | None) -> frozenset[str]:
    """这个空间**停用了**哪些能力包（⑥）。键形状 `<server_id>/<skill_id>`。

    🔴 **这是停用表，不是白名单**：列出来的算停用，**没列出来的一律可用**。
    缺键 / 空数组 / 非数组 / 脏元素 ⇒ 空集 ⇒ **全开**（空间自动跟随平台新增的包）。

    与 `mcp_ext_on` 的严格口径一致：只认字符串元素。但**方向相反** ——
    这里的宽容解读是**多挂一个包**（fail-open），而 `mcp_ext_on` 那边是**静默开通第三方面**。
    方向相反的理由见模块 docstring（授权 vs 运营裁剪）。

    ⚠️ **`isinstance(raw, str)` 必须显式排除**：字符串是序列，`for x in "a/b"` 会**逐字符迭代**
    ⇒ 一个手写的 `"legal/q"` 会被读成 `{"l", "e", "g", ...}`，全是垃圾键。垃圾键在这里是**无害的**
    （匹配不上任何真实包 ⇒ 等于没停用），但那是**碰巧**无害，不是设计意图，所以直接拒掉。

    ⚠️ 只认**字符串元素**（不是"只认恰好 `True`"）：`["a/b", 1, null]` 里非字符串的元素被忽略，
    其余照常生效 —— 不因为一个脏元素就把整张表扔掉（那会让**一次误写静默恢复全部**）。
    """
    return _stop_list(raw, "disabled_skills")


def tools_off(raw: dict | None) -> frozenset[str]:
    """这个空间**停用了**哪些**内置**工具。键形状 = 裸工具名（如 `schema_preview`）。

    🔴 **这是停用表，不是白名单**：列出来的算停用，**没列出来的一律可用**（缺键 = 全开）。
    与 `skills_off` **逐字同一条实现**（`_stop_list`）—— 唯一的差别是键名与「键里有没有 `/`」，
    而那个差别属于**写侧的形状校验**（`admin/tenant_routes.py::_parse_disabled_tools`），
    不属于读侧：读侧多一条 `"/" not in k` 只会让「形状漂移」这类故障**静默**变成「停用失效」。

    ⚠️ 内置工具名**不含 `/`**（`registry.py:55` 的命名约束），能力包键**一律含 `/`**
    ⇒ 两张表天然不撞，**不需要前缀**（D7）。但两张表**也不能合并**：合并后
    「管理员想停用 `sql_query`」与「想停用某个叫 `sql_query` 的包」是同一句话，
    而它们的授权含义完全不同（前者不需要任何授权）。

    前向兼容：塞一个**不存在**的工具名 ⇒ 匹配不上任何东西 ⇒ 不报错、不影响其他工具。
    这是**有意的**（与 `skills_off` 一样）：平台删掉一个工具后，存量空间里那条键
    不该让任何人出错。
    """
    return _stop_list(raw, "disabled_tools")


def _stop_list(raw: dict | None, key: str) -> frozenset[str]:
    """停用表的共同实现：取 `raw[key]`，只认**字符串元素**，其余形状 ⇒ 空集（全开）。

    🔴 **抽出来不是为了少写两行** —— 三张表（能力包 / 内置工具 / 将来可能还有别的）
    如果各写一份，漂移的形态是「其中一张表对脏值的宽容度不同」，而两张表**都是 fail-open**，
    所以漂移**永远不会被任何用例发现**（两边都"不报错"）。一个实现 = 一个口径。

    ⚠️ **`not isinstance(table, list)` 这一句必须留着**：字符串是序列，
    `for x in "a/b"` 会**逐字符迭代** ⇒ 一个手写的 `"legal/q"` 会被读成
    `{"l", "e", "g", ...}`，全是垃圾键。垃圾键在这里是**碰巧无害的**
    （匹配不上任何真实项 ⇒ 等于没停用），但那是碰巧，不是设计意图，所以直接拒掉。
    ⚠️ 只认**字符串元素**（不是"只认恰好 `True`"）：`["a", 1, null]` 里非字符串的元素被忽略，
    其余照常生效 —— 不因为一个脏元素就把整张表扔掉（那会让**一次误写静默恢复全部**）。
    """
    if not isinstance(raw, dict):
        return frozenset()
    table = raw.get(key)
    if not isinstance(table, list):
        return frozenset()
    return frozenset(k for k in table if isinstance(k, str))


# ── 写侧内容 CAS（两个写面共用）─────────────────────────────────────────

#: 回显子键（`admin/tenant_routes.py::_mcp_ext_out` 就回这三个）。
#: 🔴 三个都要比：只比停用表的话，「超管把 `enabled` 关掉」这件事会被一个
#: 只改停用表的空间管理员静默盖回去（那是**授权键**，见模块 docstring）。
_CONFLICT_KEYS: tuple[str, ...] = ("enabled", "disabled_skills", "disabled_tools")


def stop_table_conflict(tenant_id: str, baseline: dict | None) -> str | None:
    """内容 CAS：客户端提交的**基线**是否仍是库里的当前值。冲突 ⇒ 一句人话，否则 `None`。

    ## 它修的缺陷

    `tenants.mcp_ext` 有两个写面（超管门户 / 空间工作台），两边都是
    「先 GET 存草稿 → 改 → 整份 PUT」。`tenant_store.update` 是**顶层按键合并**，
    只有**子键的值**（那个数组）是整块替换 ⇒ 输的那一边**不报错**，
    它的改动无声消失。加了这道 CAS：基线不等于当前值 ⇒ 409 + 一句人话。

    ## 🔴 两侧都必须过同一套归一函数（`mcp_ext_on` / `skills_off` / `tools_off`）

    拿**原始值**比会造假 409：库里一个未排序的数组（手改 / 老版本写的）与客户端
    `_mcp_ext_out` 回来的**已排序**数组语义相同、字面不同 ⇒ 用户被拦住，
    而他改一个字都不需要。**假 409 比静默覆盖更坏** —— 前者让人保存不了，
    后者至少还留下一个"谁最后写谁赢"的确定性。

    ## 🔴 只比 `baseline` **出现过的**子键

    没出现的子键 = 调用方没声称自己有那部分的基线（例如只改名字的脚本）⇒ 不判定。
    这也让「不传基线」与「传部分基线」都退化成旧行为（向后兼容）。

    ## 读不到当前值时**放行**（`None`）

    与读侧的 fail-closed 方向相反，是**有意的**：读侧读不到 ⇒ 按"没开通"（少发数据，
    保守的方向）；这里是**拦不拦一次写入**，读不到就拦 = 所有写入在一个 DB 抖动
    窗口里全部失败，且文案说不清原因。⇒ 放行，让写路径自己去报错。

    ⛔ **本模块不许 import FastAPI**（它返回字符串，由两个路由各自转 409）——
    `utils/` 是平台无关层，且这条判断有两个形状不同的调用方。
    """
    if not isinstance(baseline, dict) or not baseline:
        return None

    try:
        from .tenant_store import get_tenant_store

        t = get_tenant_store().get(tenant_id)
        raw = getattr(t, "mcp_ext", None) if t else None
    except Exception as e:  # noqa: BLE001
        logger.warning(f"⚠️ 内容 CAS 读当前值失败，按无冲突放行: tenant={tenant_id}, err={e}")
        return None

    current = {"enabled": mcp_ext_on(raw),
               "disabled_skills": skills_off(raw),
               "disabled_tools": tools_off(raw)}
    for key in _CONFLICT_KEYS:
        if key not in baseline:
            continue
        claimed = mcp_ext_on(baseline) if key == "enabled" else \
            (skills_off(baseline) if key == "disabled_skills" else tools_off(baseline))
        if claimed != current[key]:
            return (f"这一列刚被别处改过（{key}）：你打开时是 {_fmt_claim(claimed)}，"
                    f"现在是 {_fmt_claim(current[key])}。请刷新后重新保存。")
    return None


def _fmt_claim(v) -> str:
    """把归一值写成给人看的一小段（只在 409 文案里用）。"""
    if isinstance(v, bool):
        return "开" if v else "关"
    return "、".join(sorted(v)) if v else "（空）"


# ── 进程内缓存 ─────────────────────────────────────────────────────────
#
# 🔴 这里**需要** TTL 缓存（与 `tenant_packs` 刻意不缓存的理由相反）：本函数在
# **每一次智能调度问答**的装配路径上（`build_tools` → `external_specs`），
# 不缓存 = 每轮多一次查库。缓存结构与 `tenant_features` 同形，失效同理：
# 显式失效只在单进程成立，TTL 是扩副本后唯一的兜底。
#
# 🔴 **扩副本后 TTL 漂移的方向是 fail-open，而且是两条**：②③ 都是停用表，
# 陈旧副本意味着一个**刚被停用的能力包 / 内置工具在最长 `_TTL` 秒内仍然挂着**
# （⑥ 翻转前是反过来：白名单陈旧 = 少挂，反而是保守的）。这两处是「陈旧副本」
# 从保守变宽松的地方，已知且接受。
# ⚠️ **`docs/archive/agent-cockpit-stage2-risks.md` §0.3 那张进程内状态表原先只登记了 ②
# （⑥ 那次），③（工具目录 P0 新增的第三个子键）本批才补上去** —— 那张表是
# 「扩容必须逐个处理」的清单，漏登记的后果是扩容时没人知道要处理它。
# 真要收窄只能靠多副本共享失效（⑤ P1 的配额计数落 DB 是同一条路）。

#: `tenant_id -> (到期时刻, 开关, 停用的能力包, 停用的内置工具)`。
#: ⚠️ ⑥ 把它从 2 元组扩成 3 元组、本批再扩成 4 元组
#: （`tests/test_mcp_ext_tenant_switch.py` 有一行**直接构造**这个元组 ——
#: 那是有意的耦合，跟着改那一行即可）。
#: 🔴 **不另开一个停用表缓存**：两份失效逻辑的症状是"改了停用表要等 45s、
#: 改了 enabled 立刻生效"，而没人会去查为什么。三张表同源同失效。
_cache: dict[str, tuple[float, bool, frozenset[str], frozenset[str]]] = {}
_TTL = 45.0
_lock = threading.Lock()

#: 读库失败时的回落值。🔴 **三个值必须成对，绝不允许只改一半**：
#: `False`（不开通）配上「两个空停用集」单独看是**最宽松**的组合（不开通 ⇒ 无所谓，
#: 但万一哪天 `enabled` 那一半被改成 True，空集就意味着**全开**）。
#: 本模块的 fail-closed **完全依赖这三个值同源同败**（同一个 `try`、同一个 `raw`）,
#: `tests/test_mcp_ext_tenant_switch.py` 有一条端到端用例专门钉这件事。
#:
#: ⚠️ **第三个空集（工具停用表）的方向与 `enabled` 相同、与它的"同源"无关**：
#: 它缺了也意味着**全开**，而那正是本批要的语义（内置工具不该被一次 DB 抖动关掉）。
#: ⇒ 三元的**保守性只由第一个值承担**，后两个值是**运营裁剪**，抖动时全开是对的。
_FAIL_CLOSED: tuple[bool, frozenset[str], frozenset[str]] = (
    False, frozenset(), frozenset())


def _snapshot(tenant_id: str) -> tuple[bool, frozenset[str], frozenset[str]]:
    """查一次库，三个值一起拿。**任何异常都回落成 `_FAIL_CLOSED`**（见那个常量）。"""
    try:
        from .tenant_store import get_tenant_store

        t = get_tenant_store().get(tenant_id)
        raw = getattr(t, "mcp_ext", None) if t else None
        return mcp_ext_on(raw), skills_off(raw), tools_off(raw)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"⚠️ 读取租户外部工具开关失败，按未开通处理: tenant={tenant_id}, err={e}")
        return _FAIL_CLOSED


def _cached(tenant_id: str) -> tuple[bool, frozenset[str], frozenset[str]]:
    now = time.monotonic()
    hit = _cache.get(tenant_id)
    if hit and hit[0] > now:
        return hit[1], hit[2], hit[3]
    enabled, skills, tools = _snapshot(tenant_id)
    with _lock:
        _cache[tenant_id] = (now + _TTL, enabled, skills, tools)
    return enabled, skills, tools


def mcp_ext_enabled(tenant_id: str) -> bool:
    """某租户是否开通了外部工具。**缺键 = 关**（见模块 docstring）。

    🔴 **签名与语义一字不许改**：`tests/test_mcp_ext_adapter.py` 靠
    `monkeypatch.setattr(loader, "mcp_ext_enabled", ...)` 来关这道闸 ——
    换成"从别处读"会让那一整批用例变成**空用例**（永远绿，且测不到东西）。
    """
    return _cached(tenant_id)[0]


def mcp_ext_disabled_skills(tenant_id: str) -> frozenset[str]:
    """某租户**停用了**哪些能力包（键 `<server_id>/<skill_id>`）。**缺键 = 全开。**

    与 `mcp_ext_enabled` **共用同一次读**（同一条缓存、同一次失效）。

    🔴 **名字里的 `disabled` 是承重的**（见模块 docstring 的命名纪律）：
    调用方全部按「列在这里面的 ⇒ 不挂」来用。
    """
    return _cached(tenant_id)[1]


def builtin_tools_off(tenant_id: str) -> frozenset[str]:
    """某空间**停用了**哪些**内置**工具（裸名）。**缺键 = 全开。**

    与 `mcp_ext_enabled` / `mcp_ext_disabled_skills` **共用同一次读**（同一条缓存、同一次失效）。
    唯一的读侧调用点是 `agent/tools.py::build_tools`。

    🔴🔴 **本函数与 `mcp_ext_enabled` 没有任何关系，调用方绝不许把它们写成 `and`。**
    这是本批最容易犯、且**症状最像"没配好"的**一个错：写成 `mcp_ext_enabled(t) and ...`
    之后，**所有没开通外部工具的空间会连 `sql_query` 一起丢** —— 整个模块退化成普通聊天，
    而界面上没有任何红灯（`empty_toolset_reason` 只会说"没开通数据问答"，与真因无关）。
    用例 `tests/test_agent_tools.py::test_builtin_tools_survive_without_mcp_ext` 钉死这一点。
    """
    return _cached(tenant_id)[2]


def invalidate_mcp_ext(tenant_id: str) -> None:
    """写侧调用：admin PUT 改完立即清，免得等满 TTL。

    ⚠️ 一次清**整条**（开关 + 停用表）—— 它们本来就是同一次读出来的。
    """
    with _lock:
        _cache.pop(tenant_id, None)
