"""外部工具（第三方 MCP server）的平台级配置面 —— **仅 super_admin**。

设计见 `docs/mcp-client-design.md`。三个端点：

| 端点 | 用途 |
|---|---|
| `GET /api/v1/admin/mcp-ext` | 读配置（**凭据脱敏**，值一律 `********`） |
| `PUT /api/v1/admin/mcp-ext` | 写配置（凭据加密落库；**写后主动失效发现缓存**） |
| `POST /api/v1/admin/mcp-ext/probe` | 探针：连一次，逐个工具回「能不能用 / 为什么不能」 |

🆕 **这个端点实际已是「平台级工具面的配置读口」**（名字不精确是已知代价）。
`GET` 除了外部工具配置，还回三个**只读附加键**：`status`（发现现状）、
`orphans`（⑥ 孤儿能力包）、`builtin_tools`（🆕 平台内置工具清单，给门户的
「内置工具·点一下=停用」那组 chip 用 —— 判据 `agent/tools.py::builtin_tool_catalog`）。
三者都**只出不进**（`save_config` 只写自己的白名单）⇒ GET→PUT 回环安全。

## 🔴 三条本文件必须守住的线

1. **凭据只进不出**：`GET` 一律走 `config_store.config_for_api()`（脱敏 + `credentials_set`），
   任何路径都不回显明文/密文。**探针失败的错误文本也不带凭据**（`errors.describe_exception`
   只输出类名与状态，不输出 URL 与头）。
2. **写后主动失效发现缓存**（`save_config` 内部做）⇒ 下一次问答即生效，不靠 TTL 等。
   并且**紧接着有界地预热一次**（`_WARM_TIMEOUT`）—— 失效之后缓存是冷的，
   而冷缓存 = 下一次问答一个外部工具都不挂。管理员刚点完"保存"就去提问，
   看到的会是"配了没反应"，唯一的解释入口是翻日志。预热让他当场就能看到
   「发现了几个工具 / 哪个连不上及为什么」，且**超时/失败绝不影响保存结果**。
3. **mutating 端点写审计**：这是"平台可以往第三方发数据"的配置面，
   开/关/改地址都要留痕（沿用 `tenant_routes.py` 的 `audit(...)` 口径）。
   ⚠️ **MCP 层自身不写审计**（③ 的 E11 同理）—— 审计由 HTTP 这一层写，避免两处口径。

⚠️ 超管判定：本仓 `_require_super_admin` 有**两份副本**（`routes.py` / `tenant_routes.py`），
本文件照 `datasource_routes.py` 的做法**直接复用 `routes._require_super_admin`**。
🔴 **不重构共享依赖** —— 那动的是全仓管理面，得单独拍板。
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, HTTPException, Request

from ..agent.tools import builtin_tool_catalog
from ..mcp_ext import config_store, loader

from .routes import _require_super_admin

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/mcp-ext", tags=["mcp-ext"])

#: 保存后预热发现缓存的上限（秒）。🔴 必须**有**上限：`save_config` 会失效缓存，
#: 而冷缓存 ⇒ 下一次问答"一个外部工具都不挂" —— 也就是管理员最可能遇到的
#: 「配了没反应」。所以这里当场刷一次，让"保存"这个动作把缓存填上。
#: 但不能让一个连不上的第三方把保存请求拖到超时（那会变成「保存失败」的错觉），
#: 超过这个时间就放弃等待（缓存留空，交给下一次问答的后台刷新）。
_WARM_TIMEOUT = 20.0


def _audit(request: Request, username: str, action: str, detail: str) -> None:
    from ..utils.audit_log import audit

    audit(username, action, detail, request.client.host if request.client else "")


@router.get("")
async def get_mcp_ext(request: Request):
    """读平台配置（脱敏）。**任何角色低于 super_admin 都拿不到**（连"配了什么"都不给看）。"""
    _require_super_admin(request)
    cfg = config_store.config_for_api()
    # 附上发现现状：管理员最常问的是"配了、为什么用不了"，
    # 这里直接告诉他"有几个 server 连上了、发现了几个工具"。
    cfg["status"] = loader.status()
    # 🔴 ⑥ 孤儿能力包（D12）：包指向的远端工具在**发现结果**里找不到了。
    # 单独一个顶层键、**不进 `status()`** —— 判据见 `loader.orphans_by_server`
    # （要给"全部 server × 缓存条目"逐个比对，而 `status()` 在
    # `empty_toolset_reason` 的**热路径**上，放进去等于每问一次都算一遍）。
    # 只有非空的 server 才出现在这里（前端不用判空数组）。
    cfg["orphans"] = loader.orphans_by_server()
    # 🆕 **平台内置工具清单**（模块闸门之外的"平台有什么"）。
    # 给超管门户画「内置工具（默认全部启用；点一下 = 停用）」那组 chip 用。
    #
    # 🔴 为什么在这里回、而不是让门户写死六个名字：写死的失效形态是静默的 ——
    # 平台加一个内置工具 ⇒ 门户上**没有它的 chip** ⇒ 空间管理员**无从停用**。
    # 判据（只读、与 `build_tools` 同一条）收在 `agent/tools.py::builtin_tool_catalog`。
    #
    # ⚠️ 它**不过模块闸门**：停用表是运营裁剪，超管应当能在模块开通之前先把
    # 不想要的工具停掉（两道筛独立，见 `docs/agent-tools-design.md` §7.6）。
    # ⚠️ 与 `status` / `orphans` 一样是**只读附加键**：`PUT` 那边不认它
    # （`config_store.save_config` 只写自己的白名单），GET→PUT 回环因此是安全的。
    cfg["builtin_tools"] = builtin_tool_catalog()
    return cfg


@router.put("")
async def put_mcp_ext(payload: dict, request: Request):
    """写平台配置。

    🔴 **凭据的空值保留**由 `config_store.merge_headers` 负责：前端把 `GET` 拿到的
    掩码 `********` 原样回传时必须**保留原值**，而不是把凭据冲成掩码串
    （采集源那侧踩过同一个坑）。
    🔴 校验失败返 **400 + 人话原因**（`ConfigError` 的消息是给管理员看的），
    写库失败返 500 —— 不能让"保存成功"是个假象。
    """
    username = _require_super_admin(request)[0]
    try:
        cfg = config_store.save_config(payload)
    except config_store.ConfigError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001 —— 写库失败必须让人看到
        logger.error(f"[mcp_ext] 保存配置失败: {e}")
        raise HTTPException(status_code=500, detail="保存外部工具配置失败，请查看服务端日志") from e

    # 审计里只说"哪些 server、开没开"，**绝不带 headers**（那是凭据）。
    _audit(request, username, "修改外部工具配置",
           f"平台总开关={'开' if cfg.get('enabled') else '关'} "
           f"服务={','.join(s['id'] for s in cfg.get('servers') or []) or '(无)'} "
           f"内网白名单={len(cfg.get('internal_host_allowlist') or [])} 条")

    # 🔴 保存后当场填一次发现缓存（有界）。
    # 理由：`save_config` 刚把缓存失效掉，接下来缓存是**冷的** —— 而冷缓存 =
    # 下一次问答一个外部工具都不挂。管理员刚点完"保存"就去提问，看到的是
    # "工具还是没生效"，唯一的解释入口是翻日志。这一步把"保存"变成
    # "保存并连一次"，返回体里的 `status_detail.discovered` 就是他当场能看到的证据。
    # 有界的原因见 `_WARM_TIMEOUT` 的注释：绝不因为第三方连不上而让保存请求看起来失败。
    warm_error = ""
    if cfg.get("enabled"):
        try:
            errors_by_sid = await asyncio.wait_for(loader.refresh(), _WARM_TIMEOUT)
            warm_error = next(iter(errors_by_sid.values()), "")
        except asyncio.TimeoutError:
            warm_error = f"预发现超过 {_WARM_TIMEOUT:.0f}s 未完成（配置已保存，工具将在后台继续发现）"
            logger.warning(f"[mcp_ext] 保存后预发现超时（{_WARM_TIMEOUT:.0f}s）")
        except Exception as e:  # noqa: BLE001 —— 预发现失败**不影响保存结果**
            # 每个 server 内部的异常 `refresh()` 已经各自吞成错误文本了，走到这里
            # 只剩"配置读不出来"这一类。不归因（可能就是我们自己的问题）。
            warm_error = f"预发现没有跑完（{type(e).__name__}）：{' '.join(str(e).split())[:200]}"
            logger.warning(f"[mcp_ext] 保存后预发现异常: {e}")

    detail = loader.status()
    if warm_error and not detail["servers_ready"]:
        detail["last_error"] = warm_error
    return {"status": "ok", "status_detail": detail}


@router.post("/probe")
async def probe_mcp_ext(payload: dict, request: Request):
    """连一次这个 server，逐工具回「能不能被本平台装配 + 不能的原因」。

    请求体 = 一个 server 条目（**与 PUT 里的一模一样**，带明文 headers 也可以 ——
    它不落库）。这是"配了却什么都没发生"时唯一能自助排障的入口：
    只读注解缺失 / 工具没勾启用 / 没声明数据出境口径，全都表现为"装配不上"，
    而没有这个端点就只能翻日志（设计稿 §7.5）。
    """
    username = _require_super_admin(request)[0]
    sid = payload.get("id")
    url = payload.get("url")
    if not isinstance(sid, str) or not sid.strip():
        raise HTTPException(status_code=400, detail="缺少外部服务 id")
    if not isinstance(url, str) or not url.strip():
        raise HTTPException(status_code=400, detail="缺少外部服务地址")

    # 🔴 探针的凭据：优先用**这次传上来的**（管理员正在改、还没保存的那份）；
    # 没传就**从库里取解密后的**（已保存的配置也有"检测一下"的需求）。
    # 两种来源都不回显 —— 出去的只有工具清单与判决。
    server = dict(payload)
    if not isinstance(server.get("headers"), dict) or not server["headers"]:
        stored = config_store.get_server(sid)   # decrypt=True
        if stored is not None:
            server["headers"] = stored.get("headers") or {}
            server["crypt_failed"] = stored.get("crypt_failed", False)

    result = await loader.probe(server)
    _audit(request, username, "检测外部工具服务",
           f"服务={sid} 结果={'成功' if result.get('ok') else '失败'}")
    return result
