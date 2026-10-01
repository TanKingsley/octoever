"""外部工具（第三方 MCP server）的平台级配置面 —— **仅 super_admin**。

设计见 `docs/mcp-client-design.md`；能力包那三个见 `docs/agent-workbench-design.md` §9 步 5。

| 端点 | 用途 |
|---|---|
| `GET /api/v1/admin/mcp-ext` | 读配置（**凭据脱敏**，值一律 `********`） |
| `PUT /api/v1/admin/mcp-ext` | 写配置（凭据加密落库；**写后主动失效发现缓存**） |
| `POST /api/v1/admin/mcp-ext/probe` | 探针：连一次，逐个工具回「能不能用 / 为什么不能」 |
| `POST /api/v1/admin/mcp-ext/skills/test` | 🆕 试跑**未保存的**能力包草稿 + 入参（真拨号一次，不碰配额/熔断/指标） |
| `GET /api/v1/admin/mcp-ext/skills/export` | 🆕 导出能力包为 JSON 文件（**不含连接配置与凭据**） |
| `POST /api/v1/admin/mcp-ext/skills/import` | 🆕 导入那份 JSON（逐条判决、撞名只跳过、支持 `dry_run`） |
| `GET /api/v1/admin/mcp-ext/servers/export` | 🆕 导出**服务**为 JSON 文件（地址/命令/工具开关/数据出境口径/能力包，**凭据只导名字**） |
| `POST /api/v1/admin/mcp-ext/servers/import` | 🆕 导入那份 JSON（**会建服务**；逐条判决、撞 id 只跳过、stdio 强制停用、支持 `dry_run`） |

🆕 **这个端点实际已是「平台级工具面的配置读口」**（名字不精确是已知代价）。
`GET` 除了外部工具配置，还回四个**只读附加键**：`status`（发现现状）、
`orphans`（⑥ 孤儿能力包）、`builtin_tools`（🆕 平台内置工具清单，给门户的
「内置工具·点一下=停用」那组 chip 用 —— 判据 `agent/tools.py::builtin_tool_catalog`）、
`probe_state`（🆕 状态胶囊的**检测回执**，进程内记忆、带时间戳，见 `mcp_ext/probe_state.py`）。
四者都**只出不进**（`save_config` 只写自己的白名单）⇒ GET→PUT 回环安全。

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
import json
import logging
from datetime import date, datetime

from fastapi import APIRouter, HTTPException, Request, Response

from ..agent.tools import builtin_tool_catalog
from ..mcp_ext import config_store, guard, loader, probe_state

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
    # 🆕 **检测回执**（2026-09-30 翻案：状态胶囊要活过刷新）。
    # 🔴 传进去的必须是 `load_config(decrypt=True)`：指纹两侧都得吃**真实**凭据
    # （`/probe` 那份草稿经 `_hydrate_draft` 已经是真值）。拿上面这份 `config_for_api()`
    # 的**掩码**去算哈希是另一把尺子 —— 结果是**每一条都对不上**，而症状只是
    # "胶囊刷新后没了"，与"根本没记"长得一模一样。
    # ⚠️ 代价是多一次解密读；这是超管低频入口，换的是"两边同一把尺子"。
    # ⚠️ 读不出来（库里 JSON 坏了）⇒ 空表：回执下发不了是**降级**，绝不能让 GET 500。
    try:
        stored_servers = config_store.load_config(decrypt=True).get("servers") or []
    except Exception as e:  # noqa: BLE001 —— 见上
        logger.warning(f"[mcp_ext] 读真实配置用于比对检测回执失败: {e}")
        stored_servers = []
    cfg["probe_state"] = probe_state.for_api(stored_servers)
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

    # 🆕 回收**被删掉的服务**的检测回执（只清不在本次配置里的 id）。
    # 🔴 ⛔ 别写成"保存了就清空这个服务的回执"：那会把「改完 → 检测 → 保存」这条
    # **最常见**的路上的回执在保存的瞬间抹掉 —— 而这正是本功能存在的意义。
    # 回执与「库里那份」的比对由指纹负责（`probe_state.for_api`），与本行无关。
    probe_state.retain([s.get("id") for s in (cfg.get("servers") or [])])

    # 审计里只说"哪些 server、什么传输、开没开"，**绝不带 headers / env**（那是凭据），
    # 🆕 也**绝不带 `command` / `args` / `cwd`**：`args` 里可能有 token，
    # 而审计是给人翻的、会被导出（凭据只该待在 `env` 里，见界面那条警告）。
    # 传输类型要记：它决定"这次改的是不是一个会在本机起子进程的口子"。
    who = "、".join(f"{s.get('id')}({s.get('transport') or 'http'})"
                    for s in cfg.get("servers") or []) or "(无)"
    _audit(request, username, "修改外部工具配置",
           f"平台总开关={'开' if cfg.get('enabled') else '关'} 服务={who} "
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


def _fresh_secrets(m) -> bool:
    """这张凭据表里有没有「管理员**这次真敲进去**的」值。

    🔴 全是掩码（`********`）或空串 ⇒ 等于没给。前端把 `GET` 拿到的掩码原样回传，
    不认这一条的话「检测」会把掩码串当凭据发出去 —— 远端回 401，
    管理员看到「认证失败」，而配置其实是对的（**查不出来**的那种错）。
    """
    if not isinstance(m, dict) or not m:
        return False
    return any(v not in ("", None, config_store._MASK) for v in m.values())


def _hydrate_draft(server: dict, sid: str) -> None:
    """就地补齐草稿里**没说的**那部分：传输方式 + 凭据（来源 = 库里那份解密后的）。

    🔴 唯一的纪律：**草稿说了就以草稿为准，草稿没说才回落库里**。
    两处 `server: <服务草稿>` 的入口（`/probe` 与 `/skills/test`）共用这一份 ——
    各写一遍的漂移形态是"探针连得上、试跑连不上"（或反过来）。

    · **凭据**（http 的 `headers` / stdio 的 `env`）：两者是**同一个东西**
      （平台代第三方保管的那份），只是名字不同 ⇒ 必须**一起**判、一起回落。
      只覆盖 `headers` 的话，stdio 服务在「检测」时会带着一包**空**环境变量去拨号，
      表现为工具报 401（看起来像对方的问题）。
    · **传输方式**：草稿没带 `transport` 时回落库里的。⛔ 不这么做的话，
      一个已保存的 stdio 服务（它的 `url` 按定义是空串）收到只带 `{id}` 的调用时
      会被判成 http，报一句错的话（"缺少外部服务地址"）—— 而它根本没有地址这一说。
    ⛔ **连哪儿**（http 的 `url` / stdio 的 `command`）**不回落**：那正是管理员此刻
    在改的东西，静默拿旧值去测比报错坏得多。
    """
    need_transport = "transport" not in server
    fresh_h = _fresh_secrets(server.get("headers"))
    fresh_e = _fresh_secrets(server.get("env"))
    if not need_transport and fresh_h and fresh_e:
        return
    stored = config_store.get_server(sid)       # decrypt=True
    if stored is None:
        return
    if need_transport and isinstance(stored.get("transport"), str):
        server["transport"] = stored["transport"]
    if not fresh_h:
        server["headers"] = stored.get("headers") or {}
    if not fresh_e:
        server["env"] = stored.get("env") or {}
    server["crypt_failed"] = stored.get("crypt_failed", False)


def _require_connection_fields(server: dict, sid: str) -> None:
    """按传输判"这份草稿的形状够不够格连一次"（不够就 400，一律人话）。

    🔴 缺 `transport` 键 ⇒ http（与 `loader._transport_of` 同一条口径）。
    ⛔ 别在这里"看有没有 command"来猜传输 —— 一个正在填的 stdio 草稿会有一半时间
    两边都空，猜出来的东西只会把错误指向错的那一格。
    """
    if loader._transport_of(server) == "stdio":
        if not isinstance(server.get("command"), str) or not server["command"].strip():
            raise HTTPException(status_code=400,
                                detail=f"外部服务 {sid} 是 STDIO 类型，缺少启动命令")
        return
    if not isinstance(server.get("url"), str) or not server["url"].strip():
        raise HTTPException(status_code=400, detail="缺少外部服务地址")


@router.post("/probe")
async def probe_mcp_ext(payload: dict, request: Request):
    """连一次这个 server，逐工具回「能不能被本平台装配 + 不能的原因」。

    请求体 = 一个 server 条目（**与 PUT 里的一模一样**，带明文 headers / env 也可以 ——
    它不落库）。这是"配了却什么都没发生"时唯一能自助排障的入口：
    只读注解缺失 / 工具没勾启用 / 没声明数据出境口径，全都表现为"装配不上"，
    而没有这个端点就只能翻日志（设计稿 §7.5）。

    🆕 stdio 的草稿同样走这里；响应里多两格 `transport` / `stdio`
    （`{command, args, cwd, env_names}` —— **只有名字，绝没有值**）。
    """
    username = _require_super_admin(request)[0]
    sid = payload.get("id")
    if not isinstance(sid, str) or not sid.strip():
        raise HTTPException(status_code=400, detail="缺少外部服务 id")

    # 🔴 凭据与传输方式：优先用**这次传上来的**（管理员正在改、还没保存的那份）；
    # 没传就**从库里取解密后的**（已保存的配置也有"检测一下"的需求）。
    # 两种来源都不回显 —— 出去的只有工具清单与判决。
    server = dict(payload)
    _hydrate_draft(server, sid)
    _require_connection_fields(server, sid)

    result = await loader.probe(server)
    # 🆕 记下这条回执（进程内 + 时间戳，见 `mcp_ext/probe_state.py`）——
    # 状态胶囊从此活过刷新。**记的是这次实际用的那份草稿的指纹**（不是库里那份）：
    # 「改完 → 检测 → 保存」这条最常见的路上，保存之后库里那份正好就是它 ⇒ 胶囊还在；
    # 而"检测了没保存" ⇒ 库里的没被测过 ⇒ 刷新后回「未检测」（诚实，不是丢数据）。
    probe_state.record(server, result)
    _audit(request, username, "检测外部工具服务",
           f"服务={sid}({result.get('transport') or 'http'}) "
           f"结果={'成功' if result.get('ok') else '失败'}")
    return result


# ═══════════════════════════════════════════════════════════
#  能力包：试跑 / 导出 / 导入（工作台步 5）
# ═══════════════════════════════════════════════════════════

#: 导出文件的 `kind` —— 导入时**必须**匹配。拿错文件（比如另一份 JSON 配置）是最常见的
#: 操作失误，一个显式的身份串比"结构看着像"可靠得多。
_SKILLS_KIND = "octoever.mcp_ext.skills"

#: 文件格式版本。导入**只接受 ≤** 这个值：更高的版本意味着那份文件来自更新的平台，
#: 里面可能有本平台不认识的字段，静默丢字段比拒绝导入坏得多。
_SKILLS_VERSION = 1


@router.post("/skills/test")
async def test_skill(payload: dict, request: Request):
    """试跑一个**还没保存**的能力包草稿：真拨号一次，把结果与判决回给管理面。

    请求体 = `{server: <与 /probe 完全同形的服务草稿>, skill: <能力包草稿>, args?: {...}}`：
    服务草稿带**明文 headers / env 也可以**（它不落库），没带就回落库里解密后的那份
    （`_hydrate_draft`，与 `/probe` **共用同一份**）。⇒ 前端可以把"发给探针的那一份"
    原样再发一次，两条路径的载荷口径同源。

    分段与"什么真跑、什么绝不碰"见 `loader.run_skill_once` 的 docstring（那张表是契约）。
    🔴 这里**只做形状校验**（400 一律人话）；配置对不对由返回体里的判决说话，
    绝不冒 500 —— 试跑本身就是用来排障的，它自己再抛就没人能自助了。
    """
    username, tenant_id = _require_super_admin(request)
    body = payload if isinstance(payload, dict) else {}
    server = body.get("server")
    skill = body.get("skill")
    args = body.get("args")
    if not isinstance(server, dict):
        raise HTTPException(status_code=400, detail="缺少外部服务（server）")
    sid = server.get("id")
    if not isinstance(sid, str) or not sid.strip():
        raise HTTPException(status_code=400, detail="缺少外部服务 id")
    if not isinstance(skill, dict):
        raise HTTPException(status_code=400, detail="缺少要试跑的能力包（skill）")
    if args is not None and not isinstance(args, dict):
        raise HTTPException(status_code=400, detail="测试入参（args）必须是一个对象")

    # 🔴 凭据（与传输方式）优先用**这次传上来的**（管理员正在改、还没保存的那份），
    # 没传再从库里取解密后的。两种来源都**不回显**：出去的只有远端工具名、入参与对方返回的文本。
    # ⚠️ 与 `/probe` **共用同一份**（`_hydrate_draft`）—— 各写一遍的漂移形态是
    # "探针连得上、试跑连不上"（或反过来），而两屏是同一个管理员在同一个流程里点的。
    server = dict(server)
    _hydrate_draft(server, sid)
    _require_connection_fields(server, sid)

    # `tenant_id` = 发起这次试跑的那个空间：并发名额按空间算，试跑真出网就该占一格。
    # 🔴 **这里刻意不 `probe_state.record`**：它测的是**一个能力包 + 一组入参**，
    # 回答的是"这个包跑不跑得通"，而胶囊回答的是"**这个服务**连不连得上"
    # （`/probe` 会连一次并枚举对方的工具）。两者共用一条回执 ⇒ 一个能力包跑失败
    # 会把服务标成「连接失败」，而它其实好好的（反之亦然）。
    result = await loader.run_skill_once(server, skill, args, tenant_id=tenant_id)
    verdict = ("未执行" if result.get("ok") is None
               else ("成功" if result.get("ok") else "失败"))
    # 审计里只说哪个服务、哪个远端工具、成不成 —— 入参与返回内容都是客户数据，不进审计。
    _audit(request, username, "试跑外部能力包",
           f"服务={sid} 远端工具={result.get('remote_tool') or '(未指定)'} 结果={verdict}")
    return result


@router.get("/skills/export")
async def export_skills(request: Request, items: str = ""):
    """把能力包导成一个 JSON 文件（**不含任何连接配置、不含任何凭据**）。

    `items` = 逗号分隔的 `服务id:能力包id`（照 `crawl/data_source_routes.py:508`
    的 `?ids=` 口径；能力包 id 的字符集里没有 `:` ⇒ 分隔符安全）。缺省 = 全平台所有能力包。

    🔴 **任一选择符指不到东西 ⇒ 400 并一次列全**（照采集合规检查那条「一次报全 + 给证据」）。
    静默少导一个是最坏的结果：用户以为备份/交接全了，而缺的那一个直到要用时才发现。
    ⚠️ 老形状的服务（只有 `tools`）在这里**导出的是合成出来的能力包** —— 与 `GET` 回的是同一份
    （读时归一、写时只写新形状），所以导出文件与界面上看到的逐字一致。
    """
    username, _tid = _require_super_admin(request)
    cfg = config_store.config_for_api()
    index: dict[tuple[str, str], dict] = {}
    for s in cfg.get("servers") or []:
        for sk in s.get("skills") or []:
            index[(s["id"], sk.get("id"))] = {
                "server_id": s["id"],
                # ⚠️ 只给人看（"这个包挂在哪个地址的服务上"），导入时**忽略**。
                # 平台上没有"服务名"这个字段（`_norm_server` 只有 id/url/enabled），
                # 所以别在这里编一个 `server_name` 出来 —— 一个导入时被忽略的字段
                # 只会让人以为它有用。
                "server_url": s.get("url") or "",
                "skill": dict(sk),
            }

    sel = [x.strip() for x in (items or "").split(",") if x.strip()]
    missing: list[str] = []
    if sel:
        picked, seen = [], set()
        for one in sel:
            sid, sep, skid = one.partition(":")
            if not sep or not sid or not skid:
                missing.append(one)
                continue
            key = (sid, skid)
            if key in seen:
                continue
            seen.add(key)
            hit = index.get(key)
            if hit is None:
                missing.append(one)
            else:
                picked.append(hit)
        if missing:
            raise HTTPException(
                status_code=400,
                detail="这些能力包没找到（检查「服务 id:能力包 id」）：" + "、".join(missing))
    else:
        picked = [index[k] for k in sorted(index)]

    doc = {
        "kind": _SKILLS_KIND,
        "version": _SKILLS_VERSION,
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "skills": picked,
    }
    # 审计记的是**规模**，不是内容：能力包的名字与说明是客户数据。
    _audit(request, username, "导出外部能力包",
           f"共 {len(picked)} 个" + ("（勾选子集）" if sel else "（全量）"))
    return Response(
        content=json.dumps(doc, ensure_ascii=False, indent=2),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition":
                 f'attachment; filename="skills_{date.today().isoformat()}.json"'},
    )


def _skill_doc_error(doc) -> str:
    """导出文件的**文件级**校验。返回空串 = 通过（逐条内容的校验见下面那张表）。"""
    if not isinstance(doc, dict):
        return "文件内容必须是一个对象（这是「导出选中」下载的那个 JSON 吗？）"
    if doc.get("kind") != _SKILLS_KIND:
        # 🔴 反向指针：两节长得像，拿错文件是**一定会发生**的失误。
        # ⚠️ 先判"是不是服务那份"，再落到通用文案 —— 顺序反了就永远说不出下半句。
        if doc.get("kind") == _SERVERS_KIND:   # noqa: F821 —— 定义在本文件下方，调用时已存在
            return ("这是一份**服务**导出文件，不是能力包导出文件 —— "
                    "请用上面「服务 · 导出 / 导入」那一节的「导入文件」")
        return (f"这不是能力包导出文件（kind={doc.get('kind')!r}，"
                f"期望 {_SKILLS_KIND!r}）")
    v = doc.get("version")
    if not isinstance(v, int) or isinstance(v, bool) or v < 1:
        return "文件缺少合法的 version"
    if v > _SKILLS_VERSION:
        return f"文件版本 {v} 比本平台支持的 {_SKILLS_VERSION} 新，请先升级平台再导入"
    if not isinstance(doc.get("skills"), list) or not doc["skills"]:
        return "文件里一个能力包都没有"
    return ""


@router.post("/skills/import")
async def import_skills(payload: dict, request: Request):
    """把「导出选中」下载的那份 JSON 导回来。**逐条判决、坏条不中断。**

    请求体 = `{"payload": <文件对象>, "dry_run": false}`。

    | 情形 | 处置 | 依据 |
    |---|---|---|
    | `kind` / `version` / 文件结构不对 | **400**（人话） | `_skill_doc_error` |
    | 同一份文件里两条撞 id | **400** | 🔴 与"撞库里"是**两回事**，见 `config_store._validate_skills:471-476`：跨批次撞名跳过 = 不动已有数据；同一份载荷内部撞 id = 打字错误，跳过会让"留下哪个"取决于遍历顺序 |
    | 目标服务在平台上不存在 | **跳过 + 理由** | 本批拍的「导出不含连接配置」⇒ **不自动建服务**（建服务要地址与凭据，那是「外部工具」屏的事） |
    | 目标服务里已有同 id 的能力包 | **只跳过，绝不 UPDATE** | 同上那条注释 |
    | 逐条内容不合法 | **跳过 + 后端那句人话** | 复用 `_validate_skills` ⇒ 与 `PUT` 的写入规则**同源**，不另写一份 |
    | 其余 | 追加 | — |

    ## 🔴 写库走**服务端读-改-写**，前端**不需要**回传整份配置

    这样才能保证"导入能力包"不会顺手改动连接配置（那是 `PUT` 的整块替换语义下的固有风险：
    `validate()` 要求每个服务都有 url，漏一个 = **删掉那个服务**）。

    载荷用 `config_for_api()` 的脱敏形状（headers 是掩码）—— 那是**已有且有用例**的
    GET→PUT 回环口径：`merge_headers` 把掩码当「保留原值」。
    ⛔ 别改用 `load_config(decrypt=True)`（那会让明文凭据进内存），
    ⛔ 更别把 `headers` 键整个省掉（见下面那句注释）。

    ## 每条 `added` 都回**它装不装得上**

    装配闸门 `_tool_eligible`（工具勾了启用 **且** 声明了数据出境口径）是**工具级**配置、
    属「外部工具」屏。导入的包在目标服务上装不上时**没有任何报错**（列表上有它、问答时没有它），
    ⇒ 必须在结果里指名是哪个键、去哪里改。
    ⚠️ **不回孤儿**（包指向的远端工具在不在）：公开的 `orphans_by_server()` 只在
    "有孤儿"时才列某个服务，**它的缺席同时意味着四件事**（缓存冷 / 发现失败 / 服务停用 /
    真的没有）⇒ 在这里编一个三态必然有一态是假的。孤儿信号它本来就有一等公民的家：
    `GET` 的 `orphans` 键 + 那一屏的行上 ⚠️，而导入完正好会重读那一屏。
    """
    username, _tid = _require_super_admin(request)
    body = payload if isinstance(payload, dict) else {}
    doc = body.get("payload")
    dry = body.get("dry_run") is True
    bad = _skill_doc_error(doc)
    if bad:
        raise HTTPException(status_code=400, detail=bad)

    cfg = config_store.config_for_api()
    by_sid = {s["id"]: s for s in (cfg.get("servers") or [])}
    added: list[dict] = []
    skipped: list[dict] = []
    seen_ids: set[tuple[str, str]] = set()
    pending: dict[str, list[dict]] = {}

    for i, item in enumerate(doc["skills"], 1):
        where = f"第 {i} 条"
        if not isinstance(item, dict):
            skipped.append({"item": where, "reason": "不是一个对象"})
            continue
        sid = item.get("server_id")
        skill = item.get("skill")
        if not isinstance(sid, str) or not sid.strip():
            skipped.append({"item": where, "reason": "缺少 server_id"})
            continue
        sid = sid.strip()
        if not isinstance(skill, dict):
            skipped.append({"item": where, "server_id": sid, "reason": "缺少 skill（能力包内容）"})
            continue
        skid = skill.get("id")
        if not isinstance(skid, str) or not skid.strip():
            skipped.append({"item": where, "server_id": sid, "reason": "能力包缺少 id"})
            continue
        where = f"{sid}:{skid.strip()}"
        if (sid, skid.strip()) in seen_ids:
            raise HTTPException(status_code=400, detail=(
                f"文件里有重复的能力包 id：{where} —— 跳过会让「留下哪个」取决于遍历顺序，"
                "请先改掉文件里的重复项再导入"))
        seen_ids.add((sid, skid.strip()))

        target = by_sid.get(sid)
        if target is None:
            skipped.append({"item": where, "reason": (
                f"平台上没有 id 为 {sid} 的外部服务。本批**不自动建服务** —— "
                "服务带地址与凭据，请先在「外部工具」屏接入它")})
            continue
        if any((e.get("id") == skid.strip()) for e in (target.get("skills") or [])):
            skipped.append({"item": where, "reason": (
                "这个服务里已经有同 id 的能力包（**只跳过、不覆盖**）。"
                "要更新它请在列表里直接编辑")})
            continue
        # 🔴 逐条跑写入侧校验、**只挑出合法的**：`save_config` 是整体校验，
        # 一条坏数据会让整批 400 —— 那与"坏条不中断"正好相反。
        try:
            config_store._validate_skills(sid, [skill])
        except config_store.ConfigError as e:
            skipped.append({"item": where, "reason": str(e)})
            continue
        norm = config_store._norm_skill(skill)
        if norm is None:
            skipped.append({"item": where, "reason": "能力包结构不可辨认（缺 id 或 tool？）"})
            continue
        pending.setdefault(sid, []).append(norm)
        extra = sorted(set(skill) - set(norm))
        added.append({
            "item": where, "server_id": sid, "tool": norm.get("tool") or "",
            "enabled": norm.get("enabled") is True,
            "note": (f"文件里有本平台不认识的键（{'、'.join(extra)}），已忽略" if extra else ""),
        })
        # 装配闸门（工具级）。用 loader 的**同一个判据**，不另写一遍 ——
        # 两份实现漂移的形态是"导入说能装、问答时没有它"。
        tcfg = (target.get("tools") or {}).get(norm.get("tool")) or {}
        if loader._tool_eligible(tcfg):
            added[-1].update({"eligible": True, "eligible_reason": ""})
        else:
            missing = []
            if tcfg.get("enabled") is not True:
                missing.append("未勾选启用")
            if tcfg.get("data_egress") not in config_store.DATA_EGRESS:
                missing.append("未声明数据出境口径")
            why = "、".join(missing) or "工具级配置不满足装配条件"
            added[-1].update({
                "eligible": False,
                "eligible_reason": (why + " ⇒ 生产路径下这个包**不会被装配**，"
                                    "请去「外部工具」屏改这个远端工具"),
            })

    if pending and not dry:
        for sid, bags in pending.items():
            by_sid[sid]["skills"] = list(by_sid[sid].get("skills") or []) + bags
        try:
            config_store.save_config({
                "enabled": cfg.get("enabled") is True,
                "internal_host_allowlist": list(cfg.get("internal_host_allowlist") or []),
                "servers": [by_sid[s["id"]] for s in (cfg.get("servers") or [])],
            })
        except config_store.ConfigError as e:
            # 走到这里说明上面的逐条校验漏了一类（本文件自己的 bug，不是用户的输入）
            logger.error(f"[mcp_ext] 导入能力包时整体校验失败: {e}")
            raise HTTPException(status_code=400, detail=f"导入失败：{e}") from e
        except Exception as e:  # noqa: BLE001 —— 写库失败必须让人看到，不能"导入成功"是个假象
            logger.error(f"[mcp_ext] 导入能力包写库失败: {e}")
            raise HTTPException(status_code=500,
                                detail="写入配置失败，请查看服务端日志") from e

    n_on = sum(1 for a in added if a.get("enabled"))
    _audit(request, username, "导入外部能力包",
           f"新增 {len(added)} 个（其中启用 {n_on} 个）跳过 {len(skipped)} 个"
           + ("【预演，未落库】" if dry else ""))
    return {
        "dry_run": dry,
        "added": added,
        "skipped": skipped,
        # 🔴 说清"启用"的后果：导入的包按文件原值（很可能是启用）⇒ 立即可被模型调用。
        # 静默把一个新工具挂到模型手边是这个端点最该防的意外。
        "note": (f"其中 {n_on} 个是启用的 ⇒ 导入后立即可被模型调用"
                 if n_on else ""),
        "saved": bool(pending) and not dry,
    }


# ═══════════════════════════════════════════════════════════
#  服务：导出 / 导入（第七批 —— 设备迁移通道）
# ═══════════════════════════════════════════════════════════

#: 导出文件的 `kind`。与 `_SKILLS_KIND` **并列而不是同一个**：两份文件长得像
#: （都是 JSON、都有 `version`），拿错文件是最常见的操作失误。
_SERVERS_KIND = "octoever.mcp_ext.servers"

#: 文件格式版本。与能力包那份同口径：导入**只接受 ≤**。更高版本意味着那份文件
#: 来自更新的平台，里面可能有本平台不认识的字段 —— 静默丢字段比拒绝导入坏得多。
_SERVERS_VERSION = 1


def _server_doc_entry(s: dict) -> dict:
    """把 `config_for_api()` 的一条服务转成**导出文件里的一条**。

    🔴 **凭据只导名字，值一律不带出**（哪怕是掩码）。`secret_keys` 是本格式的承重设计：
    新平台上的人靠它知道"这个服务有 1 个凭据要补，它叫 `Authorization`"。
    少了它，导入后服务卡只会显示"未配置凭据"，而**没人知道该填什么名字** —— 迁移变成猜谜。

    ⛔ 文件里**不出现** `headers` / `env` 这两个键（连空对象都不写）：空对象在
    `merge_headers` 的语义里是「清空全部」，写进文件会误导手改文件的人。
    """
    transport = s.get("transport") or "http"
    sec_key = "env" if transport == "stdio" else "headers"
    return {
        "id": s["id"],
        "transport": transport,
        "enabled": s.get("enabled") is True,
        # 四个连接字段**都写**（另一套留空）：`validate` 对空值放行，而一份自描述的
        # 文件让人一眼看明白"这个服务连哪儿/起什么"。
        "url": s.get("url") or "",
        "command": s.get("command") or "",
        "args": list(s.get("args") or []),
        "cwd": s.get("cwd") or "",
        "tools": {name: dict(tcfg) for name, tcfg in (s.get("tools") or {}).items()},
        # ⚠️ `key` / `tool_name` 是 `config_for_api()` 为界面注入的两个键（后端算好的装配名）。
        # 导出文件里**不带**：它们是本平台算出来的，导入时本平台自己会再算一遍；
        # 带出去只会让"文件里有个字段"看起来像是有用的。
        "skills": [{k: v for k, v in sk.items() if k not in ("key", "tool_name")}
                   for sk in (s.get("skills") or [])],
        "secret_keys": sorted((s.get(sec_key) or {}).keys()),
    }


@router.get("/servers/export")
async def export_servers(request: Request, items: str = ""):
    """把**服务**导成一个 JSON 文件（地址 / 启动命令 / 工具开关 / 数据出境口径 / 能力包）。

    `items` = 逗号分隔的**服务 id**（服务 id 的字符集 `^[a-z0-9_]{1,24}$` 里没有逗号
    ⇒ 分隔符安全）。缺省 = 全平台所有服务。
    ⚠️ 与 `/skills/export` 的选择符**不同**：那边是 `服务id:能力包id`，这边只有服务 id。

    🔴 **凭据不含** —— 这是本端点的头号红线，也是它与 `PUT` 回环形状的**唯一区别**。
    文件里只有 `secret_keys`（名字），值一个字都不出。用例 `test_export_never_carries_credentials`
    逐字钉着这一条。

    🔴 **任一选择符指不到东西 ⇒ 400 并一次列全**（照采集合规检查那条「一次报全 + 给证据」）。
    静默少导一个是最坏的结果：用户以为备份全了，而缺的那一个直到要用时才发现。
    """
    username, _tid = _require_super_admin(request)
    cfg = config_store.config_for_api()
    index = {s["id"]: s for s in (cfg.get("servers") or [])}

    sel = [x.strip() for x in (items or "").split(",") if x.strip()]
    missing: list[str] = []
    if sel:
        picked, seen = [], set()
        for one in sel:
            if one in seen:
                continue
            seen.add(one)
            hit = index.get(one)
            if hit is None:
                missing.append(one)
            else:
                picked.append(hit)
        if missing:
            raise HTTPException(
                status_code=400,
                detail="这些服务没找到（检查服务 id）：" + "、".join(missing))
    else:
        picked = [index[k] for k in sorted(index)]

    doc = {
        "kind": _SERVERS_KIND,
        "version": _SERVERS_VERSION,
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "servers": [_server_doc_entry(s) for s in picked],
    }
    # 审计记的是**规模**，不是内容：服务名、地址、启动命令都是客户数据。
    _audit(request, username, "导出外部服务",
           f"共 {len(picked)} 个" + ("（勾选子集）" if sel else "（全量）"))
    return Response(
        content=json.dumps(doc, ensure_ascii=False, indent=2),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition":
                 f'attachment; filename="mcp_servers_{date.today().isoformat()}.json"'},
    )


def _server_doc_error(doc) -> str:
    """导出文件的**文件级**校验。返回空串 = 通过（逐条内容的校验见下面那张表）。"""
    if not isinstance(doc, dict):
        return "文件内容必须是一个对象（这是「导出选中」下载的那个 JSON 吗？）"
    if doc.get("kind") != _SERVERS_KIND:
        # 🔴 两节长得像，拿错文件是**一定会发生**的操作失误 ⇒ 直接告诉他该去哪个按钮，
        # 而不是只回一句"kind 不对"。
        if doc.get("kind") == _SKILLS_KIND:
            return ("这是一份**能力包**导出文件，不是服务导出文件 —— "
                    "请用下面「能力包 · 导出 / 导入」那一节的「导入文件」")
        return (f"这不是服务导出文件（kind={doc.get('kind')!r}，"
                f"期望 {_SERVERS_KIND!r}）")
    v = doc.get("version")
    if not isinstance(v, int) or isinstance(v, bool) or v < 1:
        return "文件缺少合法的 version"
    if v > _SERVERS_VERSION:
        return f"文件版本 {v} 比本平台支持的 {_SERVERS_VERSION} 新，请先升级平台再导入"
    if not isinstance(doc.get("servers"), list) or not doc["servers"]:
        return "文件里一个服务都没有"
    return ""


@router.post("/servers/import")
async def import_servers(payload: dict, request: Request):
    """把「导出选中」下载的那份 JSON 导回来。**逐条判决、坏条不中断。**

    请求体 = `{"payload": <文件对象>, "dry_run": false}`。

    | 情形 | 处置 | 依据 |
    |---|---|---|
    | `kind` / `version` / 文件结构不对 | **400**（人话） | `_server_doc_error` |
    | 同一份文件里两条撞 id | **400** | 跨批次撞名跳过 = 不动已有数据；同一份载荷内部撞 id = 打字错误，跳过会让"留下哪个"取决于遍历顺序 |
    | 平台上已有同 id 的服务 | **只跳过，绝不 UPDATE** | 覆盖线上服务的地址与凭据**不可逆**；要改请直接在列表里编辑 |
    | 🔴 **`stdio` 服务** | **一律落成 `enabled: false`** | 别人的 `command`/`args` = **在你的服务器上起进程**。用户拍的口径：允许导入，但默认停用，结果里把那串命令**逐字**列出来让人确认后再手动启用 |
    | `stdio` 而本平台能力总闸关着 | 逐条校验自然抛 ⇒ **跳过 + 原话** | `config_store._validate_stdio` 里那条闸，零额外代码 |
    | 地址指向内网且不在白名单 | **仍然导入**，只在结果里给一句 `ssrf_warning` | 见下 |
    | 其余 | 追加 → 建服务 | — |

    ## 🔴 出站闸门：**不另开，也不关**

    `PUT` 今天**不**在写入路径跑 `guard.check_url`（地址的 host 闸门在连接路径上，
    见 `loader._url_gate`）。导入**不比 `PUT` 严**：拦下来的话，一个合法内网服务
    就会"能建、不能导"，行为分叉。所以这里只把 `check_url` 的**原话**放进
    `ssrf_warning` 给人看，执法者仍是运行期那道闸门 —— 它照旧管这个服务。

    ⚠️ `check_url` 可能做域名解析（源地址会变），这里**兜住异常**：判不了就说判不了，
    ⛔ 不让一条服务的地址解析失败拖垮整批导入。

    ## 🔴 写库走**服务端读-改-写**，前端**不需要**回传整份配置

    与 `/skills/import` **同一形态、同一个理由**（`save_config` 是整份替换，少一个服务 = 删一个服务）。
    区别只在最后一步：这里把自己造好的新服务**追加**到从库里读出来的那份后面。

    载荷用 `config_for_api()` 的脱敏形状（凭据是掩码）—— `merge_headers` 把掩码当
    「保留原值」，于是**已有服务的凭据在整份回写里安然无恙**。
    ⛔ 别改用 `load_config(decrypt=True)`（明文凭据进内存）。

    ## 🔴🔴 掩码**不会**变成真凭据

    新服务的 `prev` 是空表 ⇒ 就算有人手改文件填了 `"Authorization": "********"`，
    `merge_headers` 也把它当「保留原值」⇒ 落库是**空表**，不是字面八个星号。
    （症状本来会极难查：探测 401，而管理员以为自己配了。）用例 ⑦ 钉着它。
    反过来，文件里**真的**填了凭据就照收 —— 断网迁移时管理员可以自己把值写进文件，
    成本是 0（复用既有那套机器）。
    """
    username, _tid = _require_super_admin(request)
    body = payload if isinstance(payload, dict) else {}
    doc = body.get("payload")
    dry = body.get("dry_run") is True
    bad = _server_doc_error(doc)
    if bad:
        raise HTTPException(status_code=400, detail=bad)

    cfg = config_store.config_for_api()
    by_sid = {s["id"]: s for s in (cfg.get("servers") or [])}
    allowlist = list(cfg.get("internal_host_allowlist") or [])

    created: list[dict] = []
    skipped: list[dict] = []
    disabled_for_safety: list[dict] = []
    seen: set[str] = set()
    pending: list[dict] = []

    for i, item in enumerate(doc["servers"], 1):
        where = f"第 {i} 条"
        if not isinstance(item, dict):
            skipped.append({"item": where, "reason": "不是一个对象"})
            continue
        raw_id = item.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            skipped.append({"item": where, "reason": "缺少 id"})
            continue
        sid = raw_id.strip()
        where = sid
        if sid in seen:
            raise HTTPException(status_code=400, detail=(
                f"文件里有重复的服务 id：{where} —— 跳过会让「留下哪个」取决于遍历顺序，"
                "请先改掉文件里的重复项再导入"))
        seen.add(sid)

        if sid in by_sid:
            skipped.append({"item": where, "reason": (
                "这个服务平台上已经有了（**只跳过、不覆盖**）。"
                "要更新它请在列表里直接编辑")})
            continue

        transport = item.get("transport")
        if not isinstance(transport, str):
            transport = "http"
        sec_key = "env" if transport == "stdio" else "headers"
        raw_sec = item.get(sec_key)
        secrets = ({str(k): str(v) for k, v in raw_sec.items()
                    if isinstance(k, str) and isinstance(v, str)}
                   if isinstance(raw_sec, dict) else {})

        one: dict = {
            "id": sid,
            "transport": transport,
            # 🔴 stdio **永远**落成停用，与文件里写什么无关。
            "enabled": (item.get("enabled") is True) and transport != "stdio",
            "url": item.get("url") if isinstance(item.get("url"), str) else "",
            "command": item.get("command") if isinstance(item.get("command"), str) else "",
            "args": [a for a in (item.get("args") or []) if isinstance(a, str)]
                    if isinstance(item.get("args"), list) else [],
            "cwd": item.get("cwd") if isinstance(item.get("cwd"), str) else "",
            "tools": {k: dict(v) for k, v in (item.get("tools") or {}).items()
                      if isinstance(k, str) and isinstance(v, dict)}
                      if isinstance(item.get("tools"), dict) else {},
            # 🔴 **显式空表**而不是省掉这个键：省掉要靠
            # `s.get(sec_key)` → None → `merge_headers` 回 None → `merged or {}` 才落地，
            # 多一层推理；显式空表是"新服务没有旧值"的**字面表达**，且校验对空值放行。
            sec_key: secrets,
        }
        # `skills` 的**键在不在 = 写不写**（`save_config` 那条三态语义）。
        # 文件里没有 ⇒ 不写 ⇒ 新服务从 `tools` 合成（老形状的兼容路径）。
        if isinstance(item.get("skills"), list):
            one["skills"] = [dict(x) for x in item["skills"] if isinstance(x, dict)]

        # 🔴 逐条跑**写入侧**校验、只挑出合法的：`save_config` 是整体校验，
        # 一条坏数据会让整批 400 —— 那与"坏条不中断"正好相反。
        try:
            config_store.validate({"servers": [one], "internal_host_allowlist": allowlist})
        except config_store.ConfigError as e:
            skipped.append({"item": where, "reason": str(e)})
            continue

        ssrf = ""
        if transport != "stdio":
            try:
                ssrf = guard.check_url(str(one.get("url") or ""), allowlist) or ""
            except Exception as e:  # noqa: BLE001 —— 判不了就说判不了，⛔ 别拖垮整批
                logger.warning(f"[mcp_ext] 导入时地址安全判定失败：{e.__class__.__name__}")
                ssrf = "无法判定这个地址的安全性（解析失败），请自行确认。"
        tools_ready = [n for n, t in one["tools"].items() if loader._tool_eligible(t)]

        pending.append(one)
        if transport == "stdio":
            # 🔴 回 `command`/`args` 是**给人在启用前逐字看一眼**的。审计里⛔绝不记它们
            # （`args` 里可能有 token —— 本文件四处逐字写着这条红线）。
            disabled_for_safety.append({
                "item": where, "command": one["command"], "args": one["args"],
                "was_enabled": item.get("enabled") is True,
            })
        declared = item.get("secret_keys")
        declared = ([k for k in declared if isinstance(k, str)]
                    if isinstance(declared, list) else [])
        filled = {k for k, v in secrets.items() if v and v != config_store._MASK}
        created.append({
            "item": where, "transport": transport, "enabled": one["enabled"],
            "secrets_to_fill": sorted((set(declared) | set(secrets)) - filled),
            "tools_ready": tools_ready,
            "ssrf_warning": ssrf,
        })

    if pending and not dry:
        try:
            config_store.save_config({
                "enabled": cfg.get("enabled") is True,
                "internal_host_allowlist": allowlist,
                # 已有的原样带回（顺序不变）+ 这次新造的追加在后面。
                "servers": [by_sid[s["id"]] for s in (cfg.get("servers") or [])] + pending,
            })
        except config_store.ConfigError as e:
            # 走到这里说明上面的逐条校验漏了一类（本文件自己的 bug，不是用户的输入）
            logger.error(f"[mcp_ext] 导入服务时整体校验失败: {e}")
            raise HTTPException(status_code=400, detail=f"导入失败：{e}") from e
        except Exception as e:  # noqa: BLE001 —— 写库失败必须让人看到，不能"导入成功"是个假象
            logger.error(f"[mcp_ext] 导入服务写库失败: {e}")
            raise HTTPException(status_code=500,
                                detail="写入配置失败，请查看服务端日志") from e

    n_on = sum(1 for c in created if c["enabled"])
    n_blind = sum(1 for c in created if not c["tools_ready"])
    parts = []
    if n_on:
        parts.append(f"其中 {n_on} 个服务是启用的")
    if n_blind:
        # 服务在列表里、问答时却没有它 —— 「加了却用不上」那三条闸门里最静的一条。
        parts.append(f"有 {n_blind} 个服务里没有任何远端工具的口径是齐的"
                     "（工具级启用 + 数据出境口径）⇒ 装配后模型看不到它")
    if disabled_for_safety:
        parts.append(f"{len(disabled_for_safety)} 个 STDIO 服务已**默认停用**，"
                     "确认过它要跑的命令再手动启用")
    _audit(request, username, "导入外部服务",
           f"新增 {len(created)} 个（其中启用 {n_on} 个、安全停用 "
           f"{len(disabled_for_safety)} 个）跳过 {len(skipped)} 个"
           + ("【预演，未落库】" if dry else ""))
    return {
        "dry_run": dry,
        "created": created,
        "skipped": skipped,
        "disabled_for_safety": disabled_for_safety,
        "note": "；".join(parts),
        "saved": bool(pending) and not dry,
    }
