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
import json
import logging
from datetime import date, datetime

from fastapi import APIRouter, HTTPException, Request, Response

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
