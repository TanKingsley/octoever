"""外部工具（第三方 MCP server）的接入层。

⚠️ **不是 `src/octoever/mcp/`。** 那个包是 ③「把本平台的能力暴露出去」的 MCP **服务端**，
它的 import 红线（`tests/test_mcp_import_boundary.py`）要求它**不得** import 任何业务模块。
本包方向相反：它是**客户端**，必须读业务配置、必须 import `crawl/security.py` 的
SSRF 判定 ⇒ 只能放在 `mcp/` **之外**（设计稿 D15）。

模块分工：
- `config_store.py` —— 平台级配置的读写（凭据加解密 / 脱敏 / 空值保留）
- `guard.py` —— 🔴 SSRF **两个面**的闸门（要连的地址 + 工具参数里的 URL）
- `bulkhead.py` —— 并发隔离（同时在途条数上限，进程内信号量；**不是限流**）
- `loader.py` —— 连接、发现、适配成 `ToolSpec`、发现缓存
- `postproc.py` —— 能力包的**声明式**结果收尾（脱敏 / 去标签 / 截断）
- `errors.py` —— 远端错误 → **面向模型**的可读文本

设计稿：`docs/mcp-client-design.md`（P0 + P0b）· `docs/mcp-skill-design.md`（⑥ 能力包）。
"""

#: 外部工具名前缀：`mcp__<server_id>__<tool>`。
#: 🔴 **两处**靠它判定，且必须同源：`agent/loop.py::_tool_timeout`（外部工具走独立超时旋钮）
#: 与 `_tool_catalog`（把外部工具列进本轮目录）。定义放在 `__init__.py` 是有意的 ——
#: 这个模块**不 import 任何子模块**，所以 `agent/loop.py` 引它不会拉起 `loader` 那条
#: 依赖链（httpx2 / crawl.security）。改这个串 = 同时改命名与判定，别只改一边。
PREFIX = "mcp__"

#: 工具名里隔开 server_id 与远端名/能力包 id 的分隔符。
#: ⚠️ `server_id` 本身**允许 `_`** ⇒ 这个名字**不可反解**（`mcp__a__b__c` 分不清边界）。
#: 所以它只用于**命名与判定**，绝不拿去当授权数据的键（那是 `skill_key` 的活）。
SEP = "__"


def tool_name(server_id: str, skill_id: str) -> str:
    """拼最终工具名：`mcp__<server_id>__<skill_id>`。**唯一实现**（别在别处再拼一次）。

    ⑥ 起第二个参数是**能力包 id**（不再是远端工具名）—— 同一个远端工具可以封装成 N 个包，
    名字必须互不撞。远端工具名改为在 `description` 里回显（排障要看得到）。
    `loader.tool_name` 是本函数的别名（历史调用点）。
    """
    return f"{PREFIX}{server_id}{SEP}{skill_id}"


#: 工具名的总长度上限。`loader._NAME_MAX` 指的就是它，**两个模块共用一份**。
#: 放在 `__init__.py` 是因为 `config_store` **不能** import `loader`（方向相反，会成环），
#: 而 `config_store.validate` 又必须能算最终工具名长度 —— 不共用的话就只能各写一个 64，
#: 症状是"一条边放宽了、另一条边没放宽"，而溢出要到 `bind_tools` 那一步才炸。
NAME_MAX = 64

#: 能力包在**租户配置**里的键：`<server_id>/<skill_id>`。
#:
#: 🔴 **唯一实现，两边共用**：装配侧（`loader`）拿它做空间侧闸门的成员判定，
#: 写入侧（`admin/tenant_routes.py`）拿它校验键形状。一边拼 `/`、另一边拼别的分隔符
#: 的症状是「永远勾不上、且不报错」。
#:
#: 为什么不用工具名（`mcp__<sid>__<skill_id>`）当键：① `server_id` **允许 `_`**，
#: 而工具名的分隔符正是 `__` ⇒ 反解有歧义（`mcp__a__b__c` 是谁）；② `PREFIX`/`_SEP`
#: 是「命名 + 前缀判定」共用的串，写进**授权数据**等于以后改一个显示串要迁移租户数据。
#: 两段各自的字符集都不含 `/` ⇒ `split("/", 1)` 唯一。
#: 门户（`static/user.html`）是手写页、无法 import，**必然**镜像一份 —— 改动时两边一起改。
def skill_key(server_id: str, skill_id: str) -> str:
    return f"{server_id}/{skill_id}"


def parse_skill_key(key: str) -> tuple[str, str]:
    """`skill_key` 的**逆运算**：`"<sid>/<kid>"` ⇒ `(sid, kid)`。**唯一实现**。

    🔴 别在调用方就地 `key.split("/")`：那是**第二份**实现，而它与 `skill_key`
    的漂移症状是「停用不掉 / 清不掉，且不报错」。需要"只拆两段"的地方一律走这里。
    ⚠️ 两段各自的字符集都不含 `/`（`_parse_disabled_skills` 拒多段），
    ⇒ `split("/", 1)` 唯一；非法形状（无 `/` / 空段）返回 `("", "")`，
    ⛔ 不抛 —— 调用方多在**读路径**上（读到一个手改坏的库值不该让整屏 500）。
    """
    sid, sep, kid = key.partition("/")
    if not sep or not sid or not kid:
        return "", ""
    return sid, kid
