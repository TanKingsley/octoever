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
        })
    return out
