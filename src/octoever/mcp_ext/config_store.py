"""外部工具的平台级配置 —— 存在 `platform_settings['mcp_ext']`，**零新表**。

形状（`json.dumps` 进 `PlatformSetting.value` 这个 Text 列，唯一先例是
`crawl/template_store.py` 的 `crawl_templates_global`）：

```json
{
  "enabled": false,
  "internal_host_allowlist": ["corp.local"],
  "servers": [{
    "id": "legal",
    "url": "https://mcp.example.com/mcp",
    "enabled": true,
    "headers": {"Authorization": "oc1:…"},
    "tools": {"fetch_page": {"enabled": true, "data_egress": "business",
                             "url_fields": ["url"]}}
  }]
}
```

🔴 **三条不变式**：

1. **读不出来 = 关。** `get_override` 返 `None`（从未配置 / 读库失败 / JSON 坏了）
   一律归一成「平台未启用」。配置坏掉时的行为必须是「没有外部工具」，
   而**不是**「拿一份残缺配置去连第三方」。
2. **凭据加密落库，解不开 = 该 server 不装配**（fail-closed）。
   复用 `crawl/content_crypt.py` 的 `oc1:` AES-GCM（域盐分离，密钥 = `sha256(salt + jwt_secret)`），
   ⛔ **不自造第二套前缀、不混 `email_scheduler` 那套 Fernet**。
   ⚠️ 局限写在这里：自托管单实例**没有 KMS**，`jwt_secret` 泄露 = 全部凭据可解。
   ⛔ 凭据**绝不进 `config.py`** —— 留一个 env 写死凭据的口子等于绕过本模块的脱敏与审计。
3. **写侧空值保留。** 前端 `GET` 拿到的是掩码，若它把掩码或空串原样 `PUT` 回来，
   必须**保留原值**，而不是把凭据冲成 `********`。见 `merge_headers`。

另：**工具级的“显式同意”是 fail-closed 的** —— 装配一个工具要求
`tools[名].enabled is True` **且** `data_egress` 已显式写成 `none`/`business`
（**没有默认值**：不表态就不装配）。理由见设计稿 §5.5：我们在运行时**无法判定**
模型会往参数里塞什么，"这个工具会收到业务数据"只能由管理员逐工具声明。
"""

from __future__ import annotations

import json
import logging
import re

from ..crawl.security import _host_key
from ..utils.settings_store import get_override, set_override
from . import NAME_MAX, skill_key, tool_name
from .postproc import MASK_MODES

logger = logging.getLogger(__name__)

#: `platform_settings` 的键。变更 = 数据迁移，别改名。
KEY = "mcp_ext"

#: 🔴 server_id 由**管理员**定，不由远端决定（远端返回的名字是不可信输入）。
#: 它会被拼进工具名 `mcp__<server_id>__<tool>`，所以字符集必须本地校验。
_ID_RE = re.compile(r"^[a-z0-9_]{1,24}$")
#: 远端工具名的字符集（我们还要加前缀，所以放得比 server_id 宽松些）。
_TOOL_NAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
#: 允许的 URL scheme。⛔ 没有别的：MCP 的传输只有 Streamable HTTP（stdio 是红线，永不实现）。
_URL_SCHEMES = ("http://", "https://")
#: 头名的合法字符（RFC 7230 token）。值另判：拒 CR/LF（防头注入）。
_HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9!#$%&'*+\-.^_`|~]{1,64}$")
_HEADER_VALUE_MAX = 4096
#: 管理员可以声明的工具数据出境口径。**没有默认值** —— 不表态就不装配（见模块 docstring）。
DATA_EGRESS = ("none", "business")
_MASK = "********"

_EMPTY: dict = {"enabled": False, "internal_host_allowlist": [], "servers": []}


class ConfigError(ValueError):
    """配置不合法（管理面把它翻成 400，把原因原样给人看）。"""


# ═══════════════════════════════════════════════════════════
#  读
# ═══════════════════════════════════════════════════════════

def _as_str_list(raw) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [v.strip() for v in raw if isinstance(v, str) and v.strip()]


def _norm_tool(raw) -> dict:
    """归一一个工具条目。**缺 `data_egress` 就保持缺失**（装配侧据此判「未表态」）。"""
    if not isinstance(raw, dict):
        raw = {}
    out: dict = {"enabled": raw.get("enabled") is True}
    egress = raw.get("data_egress")
    if isinstance(egress, str) and egress.strip().lower() in DATA_EGRESS:
        out["data_egress"] = egress.strip().lower()
    out["url_fields"] = _as_str_list(raw.get("url_fields"))
    return out


#: 🔴 能力包的 id 字符集：**与 `_TOOL_NAME_RE` 同族，不是 `_ID_RE`**。
#:
#: 为什么不能像 `server_id` 那样限死小写字母/数字/下划线（§3.2 的合成会撞上）：
#: 老配置（⑤ 的形状）里没有 `skills`，我们要从 `tools` **合成**能力包，而合成时
#: `id = 远端工具名` 才能让工具名**逐字不变**。远端工具名允许 `[A-Za-z0-9_.\-]`
#: 且最长 64 ⇒ `get-weather` / `FetchPage.v2` 这类名字按 `_ID_RE` 校验**全都非法**。
#: 两条路都坏：严格校验 ⇒ 老配置第一次 PUT **必 400**（管理员什么都没改，保存失败）；
#: 归一时静默改名 ⇒ 工具名变了 ⇒ 缓存键 / 审计文本 / 成本 label / 超时判据**四处同时改变**。
#: ⇒ 放宽 id 字符集，改用**真实长度校验**兜住（见 `validate` 里的 `NAME_MAX`）。
_ID_LEN_MAX = 64
_SKILL_ID_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")

#: 🔴 `rules` 的键 = **远端工具的参数名**。字符集必须**含 `_`**。
#:
#: 设计稿 §3.3 给的是 `^[A-Za-z0-9_.\-]{1,64}$`（不含下划线）—— 照抄会把
#: 真实存在的参数名整片拒掉（⑤ 的广西 bmwj 案例正好是 5 个 `channel_id`）。
#: 参数名是**远端 schema 里的既有事实**，我们没有理由比它更严。
_ARG_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")

#: 能力包可填的字段（多出来的键**丢掉**，不报错 —— 与 `_norm_tool` 同风格）。
_SKILL_STR_MAX = {"name": 64, "description": 2000, "icon": 64}


def _norm_str(raw, limit: int) -> str:
    if not isinstance(raw, str):
        return ""
    return raw.strip()[:limit]


def _norm_rules(raw) -> dict:
    """归一 `rules`。**空的按参数项丢掉**（没有任何约束的参数不需要在表里占位）。

    ⚠️ `rules` 的键**只表示"这个参数有收窄约束"**。它**不是**"这个参数是 URL"的声明
    —— 那个声明在**工具级 `url_fields`**（内网闸门的地板，见 `guard.make_pre_check`）。
    两者是"地板 + 天花板"，取并集，都只能收紧。
    """
    if not isinstance(raw, dict):
        return {}
    out: dict = {}
    for arg, spec in raw.items():
        if not isinstance(arg, str) or not _ARG_RE.match(arg) or not isinstance(spec, dict):
            # 键本身不是个参数名 ⇒ 它不可能匹配到任何入参，丢掉它不改变任何判定的覆盖面。
            continue
        item: dict = {}
        # 🔴 **约束"存在但不可用"一律抛**（由 `skills_of` 把整个包丢掉）——
        # 不能"跳过这一条、装剩下的"：这三样都是**收窄**，而"不装这道收窄"
        # 等于**不限制** —— 那是放宽。丢整个包 = 这个工具干脆不挂（可见、fail-closed）。
        # ⚠️ 三种"存在但不可用"都要抛，**不能只判 `[]`**：
        #   `hosts: "corp.local"`（字符串，不是数组）—— `_as_str_list` 给 `[]`，
        #   若按"空 ⇒ 不装这道收窄"处理，结果与 `[]` 一样是**静默放开域名**，
        #   而它在界面上长得就像一条**已经配好的**收窄。
        #   `max_len: "100"`（字符串）亦然：丢掉 = 没有长度上限。
        # 写入侧由 `validate` 挡在前面（400），所以这条路只对"手改过库值"生效。
        if "hosts" in spec:
            hosts = _as_str_list(spec.get("hosts"))
            if not hosts:
                raise ConfigError(f"参数 {arg} 的 hosts 不是有效的域名数组")
            norm = []
            for h in hosts:
                hk = _norm_allow_entry(h)
                if hk not in norm:
                    norm.append(hk)
            item["hosts"] = norm
        if "max_len" in spec:
            ml = spec.get("max_len")
            if not isinstance(ml, int) or isinstance(ml, bool) or ml <= 0:
                raise ConfigError(f"参数 {arg} 的 max_len 不是正整数")
            item["max_len"] = ml
        if "one_of" in spec:
            one_of = _as_str_list(spec.get("one_of"))
            if not one_of:
                raise ConfigError(f"参数 {arg} 的 one_of 不是有效的取值数组")
            item["one_of"] = one_of
        if item:
            out[arg] = item
    return out


def _norm_post(raw) -> dict:
    """归一 `post`。**只认预设模式名与布尔/正整数**（没有脚本，见 `postproc.py`）。"""
    if not isinstance(raw, dict):
        return {}
    out: dict = {}
    for mode in MASK_MODES:
        if raw.get(mode) is True:
            out[mode] = True
    mc = raw.get("max_chars")
    if isinstance(mc, int) and not isinstance(mc, bool) and mc > 0:
        out["max_chars"] = mc
    if raw.get("strip_html") is True:
        out["strip_html"] = True
    return out


def _norm_skill(raw) -> dict | None:
    """归一一个能力包。结构不可辨认 ⇒ `None`（**丢掉那一条**，同 `_norm_tool` 的风格）。

    ⚠️ `_norm_rules` 里的 `ConfigError` **从这里透出去**，由 `skills_of` 接住并丢掉整个包
    —— 「这一条不能被相信」的正确处理是不挂它，不是挂着它、少装一道收窄（那是放宽）。
    """
    if not isinstance(raw, dict):
        return None
    skill_id = raw.get("id")
    tool = raw.get("tool")
    if not isinstance(skill_id, str) or not _SKILL_ID_RE.match(skill_id):
        return None
    if not isinstance(tool, str) or not _TOOL_NAME_RE.match(tool):
        return None
    return {
        "id": skill_id,
        "tool": tool,
        "enabled": raw.get("enabled") is True,
        "name": _norm_str(raw.get("name"), _SKILL_STR_MAX["name"]),
        "description": _norm_str(raw.get("description"), _SKILL_STR_MAX["description"]),
        "icon": _norm_str(raw.get("icon"), _SKILL_STR_MAX["icon"]),
        "allow_args": _as_str_list(raw.get("allow_args")),
        "deny_args": _as_str_list(raw.get("deny_args")),
        "rules": _norm_rules(raw.get("rules")),
        "post": _norm_post(raw.get("post")),
        # 🆕 阶段 2 的两个旗标。**都放在能力包顶层**（`allow_args`/`deny_args` 的兄弟），
        # 与**留在工具级**的 `url_fields` 不同 —— 那个留工具级是因为 1:N 之后
        # 内网闸门会**静默消失**（一个工具挂两个包时按包算会漏）；这两个旗标
        # **缺键 = False 是 fail-closed 方向**（不重放 / 不额外拦），
        # 且写入者是超管，放宽它不构成"把闸门交给不可信输入"。
        # 严格 `is True`：手改库值写成 `"true"` / `1` 一律按 False 处理（与 `enabled` 同口径）。
        "replayable": raw.get("replayable") is True,
        "needs_approval": raw.get("needs_approval") is True,
    }


def _skills_from_tools(tools) -> list[dict]:
    """🔴 **唯一一处兼容代码**：老配置（⑤ 的 `tools` 形状，没有 `skills`）→ 合成能力包。

    合成的 id **逐字等于远端工具名** ⇒ 最终工具名 `mcp__<sid>__<远端名>` **与 ⑤ 完全一致**
    （缓存键 / 审计文本 / 成本 label / 超时判据四处都不动）。

    只合成 `enabled is True` 的项：⑤ 里没勾启用的工具本来就不装配，
    在这里也**不该**冒出一个"启用的"能力包来（界面会骗人）。
    ⚠️ 不在这里判 `data_egress` —— 那是**准入层**的活（装配时 `_tool_eligible`），
    在这里判会让同一个判据出现两份。

    🔴 `rules` **产出空的** —— URL 声明留在工具级 `url_fields`（M1）。
    因此这里**不存在**"空的 `hosts` 该算什么"这个问题（D6 无条件成立）。
    """
    if not isinstance(tools, dict):
        return []
    out: list[dict] = []
    for name, tcfg in tools.items():
        if not isinstance(name, str) or not _TOOL_NAME_RE.match(name):
            continue
        if not isinstance(tcfg, dict) or tcfg.get("enabled") is not True:
            continue
        out.append({
            "id": name,
            "tool": name,
            "enabled": True,
            "name": "",
            "description": "",
            "icon": "",
            "allow_args": [],
            "deny_args": [],
            "rules": {},
            "post": {},
            # 🆕 两个旗标**必须在这里显式产出**（值都是 False，但键要在）：
            # 老配置合成出来的包与 `_norm_skill` 产出的包**形状必须一致**。
            # ⚠️ 少写这两个键的失效形态本仓已经有过一次同族先例（`skills_of` 那段的注释）：
            # 装配侧若用 `sk["replayable"]` 直取就 KeyError，用 `sk.get(...)` 就**安静地
            # 全按 False 走** —— 后者更坏，因为老配置会**看起来一切正常**。
            "replayable": False,
            "needs_approval": False,
        })
    return out


def skills_of(server) -> list[dict]:
    """取一个 server 的能力包列表。**纯函数、绝不抛、点用即调。**

    🔴 **为什么是"点用即调"而不是"只在 `_norm_server` 里落一个键"**：
    `tests/test_mcp_ext_adapter.py` 的 `wired` 夹具直接 `monkeypatch.setattr(cs, "load_config", ...)`
    —— 喂进 `external_specs` 的是**未经 `_norm_server` 的原始 dict**（`test_mcp_ext_degrade.py` 同款）。
    只在 `_norm_server` 里合成的实现对这些调用方**不可见**：写 `s["skills"]` 就 KeyError
    （被最外层 `except` 吞 ⇒ 既有测试文件全红）；写 `s.get("skills") or []` 就
    **老配置一个工具都不挂、而所有用例全绿**（合成没发生、没人报错 —— 最坏的一种）。

    判据是**键存在**，不是**非空**：管理员把能力包删光之后，老配置**不许**又长回来。
    """
    if not isinstance(server, dict):
        return []
    raw = server.get("skills")
    if isinstance(raw, list):
        out: list[dict] = []
        seen: set[str] = set()
        for item in raw:
            try:
                sk = _norm_skill(item)
            except ConfigError as e:
                # 畸形的收窄规则 ⇒ 丢整个包（fail-closed，见 `_norm_rules`）。
                logger.warning(f"[mcp_ext] 跳过能力包（规则不合法）: {e}")
                continue
            # 库里可能有手工改出来的重名（`validate` 只在写入时挡）——
            # 重名会让装配出**两个同名 ToolSpec**，而 `_run_one_tool` 的查找恒取第一个
            # ⇒ 第二个永远调不到、界面上却两个都在。这里按 id 去重，留第一个。
            if sk is not None and sk["id"] not in seen:
                seen.add(sk["id"])
                out.append(sk)
        return out
    return _skills_from_tools(server.get("tools"))


def _decrypt_headers(raw: dict | None) -> tuple[dict[str, str], bool]:
    """解密 headers，返回 `(明文头, 是否解密失败)`。

    🔴 失败**不抛**、也不静默当空值继续：返回标志位，由装配侧**整个 server 不挂**
    （fail-closed —— 拿半个头去连第三方 = 用错误的身份去调，比不调更糟）。
    """
    from ..crawl.content_crypt import decrypt_text

    if not isinstance(raw, dict):
        return {}, False
    out: dict[str, str] = {}
    failed = False
    for k, v in raw.items():
        if not isinstance(k, str) or not isinstance(v, str):
            continue
        plain = decrypt_text(v)
        # decrypt_text 解不开时**原样返回密文**（它的契约是"宁可让人看到是密文也不静默丢"）
        # ⇒ 这里必须自己判：解不开 ⇒ 整个 server 不挂。
        if plain == v and v.startswith("oc1:"):
            failed = True
            continue
        out[k] = plain
    return out, failed


def _norm_server(raw, *, decrypt: bool) -> dict | None:
    """归一一个 server 条目。结构不可辨认 ⇒ `None`（整个条目丢掉，不猜）。"""
    if not isinstance(raw, dict):
        return None
    sid = raw.get("id")
    url = raw.get("url")
    if not isinstance(sid, str) or not isinstance(url, str):
        return None
    server: dict = {
        "id": sid,
        "url": url,
        "enabled": raw.get("enabled") is True,
        "tools": {},
        "crypt_failed": False,
    }
    tools_raw = raw.get("tools")
    if isinstance(tools_raw, dict):
        for name, tcfg in tools_raw.items():
            if isinstance(name, str) and _TOOL_NAME_RE.match(name):
                server["tools"][name] = _norm_tool(tcfg)
    # ⑥：能力包。用 `skills_of`（点用即调）保证**这里和装配侧取到的是同一份**；
    # 键存在（哪怕 `[]`）⇒ 以它为准；不存在 ⇒ 从上面的 `tools` 合成（老配置）。
    server["skills"] = skills_of(raw)
    if decrypt:
        headers, failed = _decrypt_headers(raw.get("headers"))
        server["headers"] = headers
        server["crypt_failed"] = failed
    else:
        # 读路径不当解密：调用方（装配）要的是明文；`config_for_api` 用不到明文。
        server["headers"] = {}
        server["headers_stored"] = raw.get("headers") if isinstance(raw.get("headers"), dict) else {}
    return server


def load_config(*, decrypt: bool = True) -> dict:
    """读平台配置。**任何异常都归一成「未启用」**，绝不抛（这是请求路径上的函数）。"""
    try:
        raw = get_override(KEY)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[mcp_ext] 读配置失败（按未启用处理）: {e}")
        return dict(_EMPTY)
    if not raw:
        return dict(_EMPTY)
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        logger.warning("[mcp_ext] 配置不是合法 JSON（按未启用处理）")
        return dict(_EMPTY)
    if not isinstance(data, dict):
        return dict(_EMPTY)

    servers = []
    for item in data.get("servers") or []:
        s = _norm_server(item, decrypt=decrypt)
        if s is not None:
            servers.append(s)
    return {
        "enabled": data.get("enabled") is True,
        "internal_host_allowlist": _as_str_list(data.get("internal_host_allowlist")),
        "servers": servers,
    }


def get_server(server_id: str, *, decrypt: bool = True) -> dict | None:
    for s in load_config(decrypt=decrypt)["servers"]:
        if s["id"] == server_id:
            return s
    return None


# ═══════════════════════════════════════════════════════════
#  校验（管理面写入前跑；网络层不依赖它，两道都留着）
# ═══════════════════════════════════════════════════════════

def _norm_allow_entry(v: str) -> str:
    """把一条内网白名单条目归一成**裸主机名**；归一后仍不可用的形态 ⇒ `ConfigError`。

    🔴 归一口径**不许自己写** —— 直接复用 `crawl/security.py::_host_key`，因为匹配侧
    （`host_in_allowed`）两侧也都经它。自己写一份 = 必然分叉，而且是**静默分叉**：
    库里存一种形状，匹配时按另一种形状解读。

    放行与拒绝的线是「**归一之后语义会不会变**」：

    - `http://127.0.0.1:8000/mcp` / `127.0.0.1:8000` ⇒ **收下，存成 `127.0.0.1`**。
      `_host_key` 本来就干这件事（去 scheme / userinfo / 端口 / 尾点），而端口
      **从不参与匹配** ⇒ 归一不丢任何信息。管理员手边就是那条完整地址，拒掉只会
      让人以为是自己填错了。存成裸主机名还有个好处：界面上直接看得见"端口被去掉了"。
    - `*.corp.local` ⇒ **拒绝**。条目**本身就是「含子域」语义**（`corp.local` 已经放行
      `a.corp.local`），而 `*` 不是通配语法 —— `_host_key` 原样保留它，
      拿 `*.corp.local` 去比 `news.corp.local` **恒为假**。收下 = 给管理员一个
      永不命中的条目（虚假的覆盖感，与拒绝 CIDR 是同一条理由）。
    - `10.0.0.0/8`、`10.0.0.0 - 10.0.0.255` ⇒ **拒绝**，理由同上：归一后仍是字面串，
      永不命中。网段匹配是另一套判定，本批不做（设计稿 §11）。
    """
    host = _host_key(v)
    if not host:
        raise ConfigError(f"内网白名单条目认不出主机名：{v!r}")
    if "*" in host:
        raise ConfigError(
            f"内网白名单不支持通配符（{v!r}）—— 条目本来就是「含子域」语义，"
            f"填 {host.lstrip('*.') or host} 即放行它的全部子域；写 `*` 则不匹配任何主机")
    if "/" in host:
        raise ConfigError(
            f"内网白名单只支持「主机名或域后缀」（{v!r} 像 CIDR/路径）——"
            "按网段放行要另写一份网段匹配，本批不做，请逐主机登记")
    if any(c.isspace() for c in host):
        raise ConfigError(f"内网白名单条目不能含空格（{v!r}）—— 地址段请逐主机登记")
    return host


def _norm_allowlist(raw) -> list[str]:
    """整份白名单：逐条归一 + 去重（保序）。

    去重是因为归一之后 `http://corp.local:8080/x` 与 `corp.local` 会撞成同一条 ——
    留着两份只会让界面看起来像配了两个东西。
    """
    out: list[str] = []
    for v in _as_str_list(raw):
        host = _norm_allow_entry(v)
        if host not in out:
            out.append(host)
    return out


def _validate_skills(sid: str, skills) -> None:
    """能力包的写入侧校验。消息直接给管理员看，所以要说人话、要指出改哪个键。"""
    if not isinstance(skills, list):
        raise ConfigError(f"外部服务 {sid} 的能力包必须是数组")
    seen: set[str] = set()
    for j, sk in enumerate(skills, 1):
        where = f"外部服务 {sid} 的第 {j} 个能力包"
        if not isinstance(sk, dict):
            raise ConfigError(f"{where}不是对象")
        skill_id = sk.get("id")
        if not isinstance(skill_id, str) or not _SKILL_ID_RE.match(skill_id):
            raise ConfigError(
                f"{where}的 id 只能用字母/数字/下划线/点/连字符，1-{_ID_LEN_MAX} 位")
        if skill_id in seen:
            # 🔴 **拒绝**，不做 ④ 式"只跳过"：④ 的 M1 管的是**跨批次**（导入的清单撞上库里的
            # 记录，跳过 = 不动已有数据）；这里是**同一份 payload 内部的打字错误**，
            # 跳过 = 把管理员刚敲进去的东西悄悄丢掉一个，而**留下哪个取决于遍历顺序**。
            # 更糟的是两条同名都会装配出同名 ToolSpec，而 `_run_one_tool` 的查找恒取第一个
            # ⇒ 第二个永远调不到，界面上却两个都在。400 是唯一在界面上看得见的选择。
            raise ConfigError(f"外部服务 {sid} 的能力包 id 重复：{skill_id}")
        seen.add(skill_id)
        tool = sk.get("tool")
        if not isinstance(tool, str) or not _TOOL_NAME_RE.match(tool):
            raise ConfigError(f"{where}没有指定它封装的是哪个远端工具")
        # 🔴 长度按**最终工具名**算（`loader._NAME_MAX` 同一条口径）。不校验的话，
        # 一个长 server_id + 长 skill_id 会拼出超长名，而那要到 `bind_tools` 那一步才炸
        # （整轮问答 500，而本批绝不允许）。用 `NAME_MAX` 常量而不是字面 64 ——
        # `config_store` 不能 import `loader`（方向相反），常量共用是唯一的同源办法。
        if len(tool_name(sid, skill_id)) > NAME_MAX:
            raise ConfigError(
                f"{where}的 id 过长（与外部服务 id 拼起来超过 {NAME_MAX} 字符）")
        # ⚠️ **不校验 `tool` 在远端是否真的存在** —— 那要连一次第三方，
        # 而写入路径必须离线可判。这件事交给孤儿信号（管理面 `orphans` / 探针）。
        for key, limit in _SKILL_STR_MAX.items():
            v = sk.get(key)
            if v is not None and (not isinstance(v, str) or len(v) > limit):
                raise ConfigError(f"{where}的 {key} 必须是不超过 {limit} 字的文本")
        # 🆕 阶段 2 的两个旗标：**非布尔一律 400**，不许"归一成 False 就算了"。
        # 🔴 理由：`_norm_skill` 用的是严格 `is True` ⇒ 界面传 `"true"`（字符串）
        # 会计成 **False**，而管理员的意图是开。那条静默反向正是本仓反复吃亏的形状
        # （`crawl` 的 `render` 拼错成 `palywright` = 「真跑渲染、预览不渲染」）。
        # 拒绝比静默降级好在**界面上看得见**。缺键仍然合法（= False）。
        for key in ("replayable", "needs_approval"):
            v = sk.get(key)
            if v is not None and not isinstance(v, bool):
                raise ConfigError(f"{where}的 {key} 必须是真的或假的（不要传字符串）")
        rules = sk.get("rules")
        if rules is not None:
            if not isinstance(rules, dict):
                raise ConfigError(f"{where}的 rules 必须是对象")
            for arg, spec in rules.items():
                if not isinstance(arg, str) or not _ARG_RE.match(arg):
                    raise ConfigError(f"{where}的 rules 里 {arg!r} 不是合法的参数名")
                if not isinstance(spec, dict):
                    raise ConfigError(f"{where}的参数 {arg} 的规则必须是对象")
                # 🔴 未知键 ⇒ 400（**不静默丢弃**）。`_norm_rules` 只读这三样，
                # 一个拼错的 `host` 会被**静默丢掉**，而管理员在界面上看到的是一条
                # **已经配好的域名收窄** —— 他以为限制了，其实一次都没判。同类错法见
                # `admin/tenant_routes.py` 的「未知的外部工具键」那条（同一个理由）。
                unknown_rule = sorted(set(spec) - {"hosts", "max_len", "one_of"})
                if unknown_rule:
                    raise ConfigError(
                        f"{where}的参数 {arg} 有无法识别的规则键: "
                        f"{', '.join(unknown_rule)}（可用: hosts, max_len, one_of）")
                hosts = spec.get("hosts")
                if hosts is not None:
                    if not isinstance(hosts, list):
                        raise ConfigError(f"{where}的参数 {arg} 的 hosts 必须是数组")
                    if not hosts:
                        # 🔴 D6：空数组**拒绝**。它有两种都说得通的解释
                        # （"什么都不许" / "不限制"），而猜错的那个方向恰好是**静默放开**。
                        raise ConfigError(
                            f"{where}的参数 {arg} 的 hosts 是空的 —— "
                            "要么**删掉 hosts 这个键**（= 不限制域名），要么至少填一条")
                    for h in hosts:
                        if not isinstance(h, str) or not h.strip():
                            raise ConfigError(f"{where}的参数 {arg} 的 hosts 里不能有空白条目")
                        _norm_allow_entry(h)   # 归一口径与内网白名单同源；结果由 save_config 落库
                ml = spec.get("max_len")
                if ml is not None and (not isinstance(ml, int)
                                       or isinstance(ml, bool) or ml <= 0):
                    raise ConfigError(f"{where}的参数 {arg} 的 max_len 必须是正整数")
                one_of = spec.get("one_of")
                if one_of is not None:
                    if not isinstance(one_of, list) or not one_of:
                        raise ConfigError(
                            f"{where}的参数 {arg} 的 one_of 必须是非空数组（空 = 什么都不许，请删掉这个键）")
                    for v in one_of:
                        if not isinstance(v, str) or not v.strip():
                            raise ConfigError(f"{where}的参数 {arg} 的 one_of 里不能有空白条目")
        post = sk.get("post")
        if post is not None:
            if not isinstance(post, dict):
                raise ConfigError(f"{where}的 post 必须是对象")
            # 🔴 未知键 ⇒ 400（同上）。这里比 `rules` 那处更险：`post` 里的东西是
            # **脱敏开关**，而"写错了名字"⇒ 静默不脱敏 —— 管理员以为数据被处理过了。
            # （⚠️ 这里只说"降低概率"，不承诺脱敏；见 `postproc.py` 的 D8。）
            unknown_post = sorted(set(post) - set(MASK_MODES) - {"max_chars", "strip_html"})
            if unknown_post:
                raise ConfigError(
                    f"{where}的 post 有无法识别的键: {', '.join(unknown_post)}"
                    f"（可用: {', '.join(MASK_MODES)}, max_chars, strip_html）")
            for mode in MASK_MODES:
                v = post.get(mode)
                if v is not None and not isinstance(v, bool):
                    raise ConfigError(f"{where}的 post.{mode} 必须是布尔值")
            mc = post.get("max_chars")
            if mc is not None and (not isinstance(mc, int)
                                   or isinstance(mc, bool) or mc <= 0):
                raise ConfigError(f"{where}的 post.max_chars 必须是正整数")


def validate(cfg: dict) -> None:
    """结构校验。不合法 ⇒ `ConfigError`（消息直接给人看，所以要说人话）。"""
    if not isinstance(cfg, dict):
        raise ConfigError("配置必须是一个对象")
    servers = cfg.get("servers") or []
    if not isinstance(servers, list):
        raise ConfigError("servers 必须是数组")
    seen: set[str] = set()
    for i, s in enumerate(servers, 1):
        where = f"第 {i} 个外部服务"
        if not isinstance(s, dict):
            raise ConfigError(f"{where}不是对象")
        sid = s.get("id")
        if not isinstance(sid, str) or not _ID_RE.match(sid):
            raise ConfigError(f"{where}的 id 只能用小写字母/数字/下划线，1-24 位")
        if sid in seen:
            raise ConfigError(f"id 重复：{sid}")
        seen.add(sid)
        url = s.get("url")
        if not isinstance(url, str) or not url.strip():
            raise ConfigError(f"外部服务 {sid} 缺少地址")
        if not url.strip().lower().startswith(_URL_SCHEMES):
            raise ConfigError(f"外部服务 {sid} 的地址必须以 http:// 或 https:// 开头")
        headers = s.get("headers")
        if headers is not None and not isinstance(headers, dict):
            raise ConfigError(f"外部服务 {sid} 的请求头必须是对象")
        for k, v in (headers or {}).items():
            if not isinstance(k, str) or not _HEADER_NAME_RE.match(k):
                raise ConfigError(f"外部服务 {sid} 的请求头名不合法：{k!r}")
            if v is None:
                continue
            if not isinstance(v, str):
                raise ConfigError(f"外部服务 {sid} 的请求头 {k} 必须是字符串")
            if "\r" in v or "\n" in v:
                raise ConfigError(f"外部服务 {sid} 的请求头 {k} 含换行（拒绝，防头注入）")
            if len(v) > _HEADER_VALUE_MAX:
                raise ConfigError(f"外部服务 {sid} 的请求头 {k} 过长")
        tools = s.get("tools")
        if tools is not None:
            if not isinstance(tools, dict):
                raise ConfigError(f"外部服务 {sid} 的工具配置必须是对象")
            for name, tcfg in tools.items():
                if not isinstance(name, str) or not _TOOL_NAME_RE.match(name):
                    raise ConfigError(f"外部服务 {sid} 的工具名不合法：{name!r}")
                if not isinstance(tcfg, dict):
                    raise ConfigError(f"外部服务 {sid} 的工具 {name} 配置必须是对象")
                egress = tcfg.get("data_egress")
                if egress is not None and egress not in DATA_EGRESS:
                    raise ConfigError(
                        f"外部服务 {sid} 的工具 {name} 的 data_egress 只能是 "
                        f"{' / '.join(DATA_EGRESS)}")
                fields = tcfg.get("url_fields")
                if fields is not None and not isinstance(fields, list):
                    raise ConfigError(f"外部服务 {sid} 的工具 {name} 的 url_fields 必须是数组")
        skills = s.get("skills")
        if skills is not None:
            _validate_skills(sid, skills)
    allow = cfg.get("internal_host_allowlist")
    if allow is not None:
        if not isinstance(allow, list):
            raise ConfigError("internal_host_allowlist 必须是数组")
        for v in allow:
            if not isinstance(v, str) or not v.strip():
                raise ConfigError("internal_host_allowlist 里不能有空白条目")
            _norm_allow_entry(v)   # 只做校验；归一的**结果**由 save_config 落库


# ═══════════════════════════════════════════════════════════
#  写
# ═══════════════════════════════════════════════════════════

def merge_headers(prev: dict | None, incoming) -> dict[str, str] | None:
    """把 PUT 上来的 headers 与库里已有的**按语义**合并。返回 `None` = 整体不动。

    ⚠️ `prev` 是**明文**（调用侧负责先解密 —— 传密文进来会二次加密，见 `save_config`）。

    规则（照采集源那套「写侧空值保留」的精神，但把三种意图分得更清）：

    | 前端传的 | 含义 |
    |---|---|
    | 键不存在（`None`） | 整体不动 —— 前端没碰这块 |
    | `{}` | **清空全部**（对象要清空必须整体置空，`proxy` 那个坑） |
    | `{k: ""}` | 该键**保留原值**（回显空串=没改；掩码串同理） |
    | `{k: null}` | **删掉**该键 |
    | `{k: "值"}` | 设置 / 替换 |

    掩码串 `********` 也按「保留原值」处理 —— 前端把 GET 的掩码原样回传时不能把凭据冲掉。
    """
    if incoming is None:
        return None
    if not isinstance(incoming, dict):
        raise ConfigError("请求头必须是对象")
    # 🔴 空对象 = **清空全部**。这条必须在循环之前单独判：空 dict 进不了 for 循环，
    # 否则它会静默落到"整体不动"（= 管理员以为清了、其实一条没删）。
    if not incoming:
        return {}
    prev = prev if isinstance(prev, dict) else {}
    out = dict(prev)
    for k, v in incoming.items():
        if v is None:
            out.pop(k, None)
            continue
        if not isinstance(v, str):
            raise ConfigError(f"请求头 {k} 必须是字符串或 null")
        if v == "" or v == _MASK:
            # 保留原值：库里没有就什么都不加（不制造空头）
            continue
        out[k] = v
    return out


def _encrypt_headers(headers: dict[str, str]) -> dict[str, str]:
    from ..crawl.content_crypt import encrypt_text

    out: dict[str, str] = {}
    for k, v in headers.items():
        enc = encrypt_text(v)
        if not isinstance(enc, str) or not enc.startswith("oc1:"):
            # encrypt_text 对非 str/空值原样返回；空值我们本来就不存。
            raise ConfigError(f"请求头 {k} 加密失败，已中止写入（绝不静默存明文）")
        out[k] = enc
    return out


def save_config(cfg: dict, *, prev: dict | None = None) -> dict:
    """写入平台配置（加密凭据），并**主动失效**工具发现缓存。

    `prev` = 库里已有的原始配置（用于 headers 的空值保留）；不给则自己读一次。
    🔴 写失败**抛**（管理面要看到 500，而不是"保存成功"其实没存上）。
    """
    validate(cfg)

    if prev is None:
        try:
            prev = json.loads(get_override(KEY) or "{}")
        except (TypeError, ValueError):
            prev = {}
    if not isinstance(prev, dict):
        prev = {}
    prev_by_id = {s.get("id"): s for s in (prev.get("servers") or []) if isinstance(s, dict)}

    servers_out = []
    for s in cfg.get("servers") or []:
        # 🔴 库里的是**密文**，而 `merge_headers` 的契约是**明文**进、明文出
        # （它的返回值会被 `_encrypt_headers` 再加密一次）。
        # 直接把密文喂进去 = **二次加密** —— 读出来还是内层密文，
        # 表现是「管理员只改了个地址、凭据就"失效"了」，而日志里一切正常。
        prev_plain, prev_failed = _decrypt_headers(
            (prev_by_id.get(s["id"]) or {}).get("headers"))
        if prev_failed:
            # 解不开的旧凭据**不带进新一轮**：留着它只会被再加密一层变成永久垃圾，
            # 而且看起来像一份"配置好了的"凭据。管理员要么重新填，要么这次就不填。
            logger.warning(f"[mcp_ext] 服务 {s['id']} 的旧凭据无法解密，本次保存不带入"
                           "（请在管理面重新填写）")
        merged = merge_headers(prev_plain, s.get("headers"))
        item = {
            "id": s["id"],
            "url": str(s["url"]).strip(),
            "enabled": s.get("enabled") is True,
            "headers": _encrypt_headers(merged or {}),
            "tools": {
                name: _norm_tool(tcfg)
                for name, tcfg in (s.get("tools") or {}).items()
            },
        }
        # 🔴 **当且仅当 payload 里带了 `skills` 才写它**。
        #
        # 绝不能无条件写 `s.get("skills") or []`：老配置（只有 `tools`）第一次 PUT 之后
        # 会得到一个**存在且为空**的 `skills` 键 ⇒ `skills_of` 走"以它为准"那条路
        # ⇒ 合成永久停用 ⇒ **全部外部工具下线**，而探针照旧绿、发现缓存照旧有工具，
        # 只有问答时"什么都没有"。
        # 保留缺键 = 不做数据迁移（§3.2）：老配置照旧走合成，直到管理员真的编辑了能力包。
        if "skills" in s:
            item["skills"] = [
                sk for sk in (_norm_skill(x) for x in (s.get("skills") or []))
                if sk is not None
            ]
        else:
            # 载荷里**没碰**这块 ⇒ **整体不动**（照库里已有的原样带过去）。
            # 与 `merge_headers` 的 `None` 语义同源，也照采集源那套「写侧空值保留」的精神。
            #
            # 🔴 这条不是洁癖，是堵一条 **fail-open** 路径：库里已经是新形状、而载荷没带
            # `skills`（老客户端 / 手工构造的 payload / 只改了地址）时，若就这么把键丢掉，
            # 读侧会退回**合成** —— 管理员当初删掉的那个"一个远端工具一个包、**没有任何
            # 域名收窄**"的合成包会**自己长回来**，而这个新出现的工具在界面上看不见。
            # 保留键的方向恰好相反：少一个包 = 少一个工具（可见、fail-closed）。
            prev_skills = (prev_by_id.get(s["id"]) or {}).get("skills")
            if isinstance(prev_skills, list):
                item["skills"] = [
                    sk for sk in (_norm_skill(x) for x in prev_skills) if sk is not None
                ]
        servers_out.append(item)

    out = {
        "enabled": cfg.get("enabled") is True,
        "internal_host_allowlist": _norm_allowlist(cfg.get("internal_host_allowlist")),
        "servers": servers_out,
    }
    set_override(KEY, json.dumps(out, ensure_ascii=False))

    # 🔴 不能只靠 TTL —— 配完下一次问答就要生效（设计稿 §4.3）。
    from . import loader

    loader.invalidate()
    return out


# ═══════════════════════════════════════════════════════════
#  API 边界：脱敏
# ═══════════════════════════════════════════════════════════

def config_for_api() -> dict:
    """给管理面 `GET` 的**脱敏**副本（照 `crawl/redact.py::redact_source_for_api` 的口径）。

    - 请求头**只回名字与掩码**，值一律 `********`；
    - 另给 `credentials_set: bool`，让前端知道"这里配过东西"；
    - 其余字段原样（`url_fields` / `data_egress` 不是凭据，要回显给管理员编辑）。
    """
    cfg = load_config(decrypt=False)
    out = {
        "enabled": cfg["enabled"],
        "internal_host_allowlist": list(cfg["internal_host_allowlist"]),
        "servers": [],
    }
    for s in cfg["servers"]:
        stored = s.get("headers_stored") or {}
        out["servers"].append({
            "id": s["id"],
            "url": s["url"],
            "enabled": s["enabled"],
            "headers": {k: _MASK for k in stored},
            "credentials_set": bool(stored),
            "tools": {
                name: dict(tcfg) for name, tcfg in s["tools"].items()
            },
            # ⑥ 能力包。**必须回显**（脱敏口径不变：能力包里没有凭据）——
            # 不回的话 SPA 的 `fromApi` 拿不到，下一次保存发回 `skills: []`
            # ⇒ 撞上 `save_config` 那条"空 skills 键 = 合成永久停用 = 外部工具全下线"。
            # 这里回的是 `load_config` 归一后的结果（老配置已合成好）⇒ **GET→PUT 回环
            # 会把老配置迁成新形状**，这正是 §3.2「读时归一、写时只写新形状」的机制。
            #
            # 🔴 `key` = `<服务id>/<能力包id>`，**由后端算好下发**（唯一实现 `skill_key`）。
            # 为什么要在这里下发：门户 `static/user.html` 是**手写无构建页**，import 不了
            # Python ⇒ 它此前只能自己 `s.id + '/' + sk.id` 拼一份 —— 那是 `skill_key` 的
            # **第二个实现**，两边分隔符一旦漂移，症状是「能力包**永远勾不上/停用不掉，且不报错**」。
            # `frontend-agent` 那条路早就是这么做的（`loader.configurable_external` 逐行带 `key`）
            # ⇒ 本行是把门户也收进同一条纪律。⚠️ 加了这个键**不破坏 GET→PUT 回环**：
            # `_norm_skill` 是显式构造返回 dict（未知键直接丢），`save_config` 见不到它。
            "skills": [{**sk, "key": skill_key(s["id"], sk["id"])}
                       for sk in s.get("skills") or []],
        })
    return out
