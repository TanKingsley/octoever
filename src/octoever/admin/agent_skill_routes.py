"""上传技能的管理面 —— **仅 `super_admin`**（S5′a）。

设计稿 ⇒ `docs/archive/agent-skill-unification-design.md` §3.2 / §8 拍板 3。

| 端点 | 用途 |
|---|---|
| `GET /api/v1/admin/agent/skills` | 列出已装的 + **读不出来的目录及原因** |
| `POST /api/v1/admin/agent/skills/upload` | 上传一个 zip（两遍法校验后落盘） |
| `DELETE /api/v1/admin/agent/skills/{skill_id}` | 卸载（删目录） |
| `GET /api/v1/admin/agent/skills/{skill_id}/export` | 原样导出成一个 zip（**换机器 / 备份唯一的路**） |

## 🔴 为什么单独一个文件，⛔ 不是加进 `agent_routes.py`

那边抬头写着第 1 条线：**「只读，零副作用」**。上传是**写**、而且是最重的一类写
（写进去的东西会进系统提示词）。往那个文件里塞一个写端点，等于让那条线
**从文档上消失** —— 后面的人只会照着"这个文件里都是端点"来读。

## 🔴 这道 `_require_super_admin` 是**唯一**的权限闸门

拍板 3：上传 = 超管。理由不是等级观念，是「**谁能上传 = 谁能改模型行为**」
（`uploaded.py` 抬头那段）。⚠️ 放开 = 同时要有审计口径，见设计稿 §8。

⚠️ **读取面（`GET`）也收在同一道门里**：它回的是**上传者写进系统提示词的原文**，
不是"平台公开信息"。⛔ 别顺手把它放宽给空间管理员。
"""

from __future__ import annotations

import io
import logging
import zipfile
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile

from ..agent import config_changes
from ..agent.skills import uploaded, zipguard
from ..utils.agent_config_store import get_agent_config_store
from .routes import _require_super_admin

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agent/skills", tags=["agent-skills-admin"])

#: 分片读的大小。
_CHUNK = 64 * 1024


def _view(s, build: str) -> dict:
    """给管理面的只读视图。🔴 **不回 body**：正文可能上万字，而这一屏只需要
    知道"有没有、多长"；正文的读面是 L2/L3，不是管理列表。

    🆕 **`build` 是入参、⛔ 不在这里现算**（2026-10-05）：它要爬一遍技能目录，
    而本函数在列表里**逐条**被调；`uploaded.build_ids()` 那层缓存只有
    整份列表一起过才生效。

    🔴 `build` 的用途**只有一个**：`version` 是 `None`（未版本化，一条合法状态）
    时，界面那一栏拿它顶上 —— 否则那一格是空的（用户：「技能版本这个字段……
    现在是空的」）。⛔ **别拿它去当 `version` 用**：它不表达"第几版"，
    只表达"内容是哪一份"（`uploaded.build_id` 的 docstring 里有取舍）。
    """
    return {
        "id": s.id, "name": s.name, "description": s.description,
        "version": s.version, "build": build, "drive_mode": s.drive_mode,
        "requires_modules": list(s.requires_modules),
        "files": list(s.files), "body_chars": len(s.body),
    }


@router.get("")
def list_skills(request: Request):
    """列出已装的技能。

    🔴 `problems` 必须回：盘上有目录、却没能成为一条技能时，**没有它就没有任何
    地方**看得见（用户会以为"我传过了"，实际是某个字节让它没读出来）。
    同 `catalog()` 里 `unknown_ids` 存在的理由。
    """
    _require_super_admin(request)
    res = uploaded.scan()
    builds = uploaded.build_ids(res)
    return {
        "skills": [_view(s, builds.get(s.id, uploaded.DIGEST_UNKNOWN))
                   for s in res.skills.values()],
        "problems": list(res.problems),
        "max_skills": uploaded.MAX_SKILLS,
        "max_description_chars": uploaded.MAX_DESCRIPTION_CHARS,
        "max_body_chars": uploaded.MAX_BODY_CHARS,
    }


@router.post("/upload")
async def upload_skill(request: Request,
                       file: Annotated[UploadFile, File()],
                       overwrite: bool = False):
    """上传一个技能 zip。

    ⚠️ 这里用 `Annotated[UploadFile, File()]` 而**不是**先例那两处
    （`admin/routes.py:546` / `api/routes_docs.py:47`）的 `= File(...)`：
    那是 FastAPI 0.95 之前的老写法，ruff 的 `B008`（"别在默认值里调函数"）
    对它是**真命中**。存量那两处是历史债务、由 `scripts/lint-diff.sh` 按文件
    计数放行；**新文件没有基线**（base 计数 = 0）⇒ 任何一个 `B008` 都会让 CI 红。
    写法是等价的（FastAPI 0.141 两种都支持），⛔ 别"统一风格"改回去。

    🔴 **分片读并当场判上限**，⛔ 不是 `await file.read()` 之后再判：
    后者会把整个请求体先吃进内存 —— 判之前那个 5GB 已经在里面了
    （`zipguard` 抬头那张表里的同一条）。`zipguard.read_pack` 里那道
    同值的检查保留，是给**直接调用它的**路径兜底的，两处**都不是**多余的。
    """
    _require_super_admin(request)
    chunks: list[bytes] = []
    size = 0
    while True:
        chunk = await file.read(_CHUNK)
        if not chunk:
            break
        size += len(chunk)
        if size > zipguard.MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=400,
                detail=f"上传的包过大：上限 "
                       f"{zipguard.MAX_UPLOAD_BYTES // 1024 // 1024}MB")
        chunks.append(chunk)

    content = b"".join(chunks)

    # 🆕 批 14b（**写点 W2**）：`skill_body` 的旧值只能在**装之前**读。
    #
    # 🔴 **为什么不能装完再读**：`install` 是**整体替换**（先 `rename` 走旧的、
    # 再把新的 `rename` 上来，见它的 docstring）⇒ 装完之后拿同一个 id 去算
    # `attributed_version`，算出来的是**新内容** —— 而这个字段要的是**旧内容**。
    # 偏偏 id 只有解完 zip 才知道（鸡生蛋）⇒ 先 `peek_skill_id` 取 id、
    # 在装之前把旧值读出来。⚠️ 解析失败 ⇒ `None`（⛔ 不抛）：下面那次 `install`
    # 会抛出**准确**的错误，这里抢先抛只会让同一个坏包报出两种错。
    #
    # ⚠️ `scan()` 是**指纹缓存**的（见它的 docstring）⇒ 这次调用不会白读一遍盘；
    # 而 `attributed_version` 只对**命中的那一条**算摘要（不是整个目录树）。
    sid = uploaded.peek_skill_id(content)
    old_skill = uploaded.scan().skills.get(sid) if sid else None
    # ⚠️ 旧技能**读不出来**（盘上目录坏了 / `scan` 把它记进了 `problems`）⇒
    # `before = None`。它与"之前没装过"在这里**是同一个形状** ——
    # 三态列容不下第四种"有目录但读不出"，如实当作观测不到。
    before = uploaded.attributed_version(old_skill) if old_skill is not None else None

    try:
        skill = uploaded.install(content, overwrite=overwrite)
    except uploaded.SkillInstallError as e:
        # 🔴 400 而不是 500：包不对是**调用方**的事。与 `admin/routes.py:569`
        # 那条 `BadZipFile ⇒ 400 人话` 同一条纪律。
        #
        # ⚠️ 走这条出口 ⇒ **什么都不记**：变更**没有发生**（`install` 的失败是
        # "要么留下原样、要么什么都不留"）。⛔ 别把记录放在 `try` 里面 ——
        # 那会为一次被拒的上传写出一条假的"正文变了"。
        logger.warning("技能上传被拒（%s）：%s", file.filename, e)
        raise HTTPException(status_code=400, detail=str(e)) from e

    # 🔴 `tenant_id = PLATFORM`（空串哨兵）：上传是**平台面**的操作，
    # 这条路由没有租户上下文；而它改掉的正文**影响每一个空间**的回放。
    # ⛔ 别按"哪个租户上传的"编一个归属 —— 那会让这条变更只在**一个**空间的
    # 时间线上出现，与事实相反。读面（`list_changes`）会连同本空间的一起回。
    logged = config_changes.safe_record(
        tenant_id=config_changes.PLATFORM, kind=config_changes.KIND_SKILL_BODY,
        target=skill.id, before=before, after=uploaded.attributed_version(skill))
    # 🆕 2026-10-05：把「有几个空间正勾着它」一并回吐。
    #
    # 🔴 这一步**不在**变更记录里、也不是审计，而是**告知**：覆盖一个同 id 的包，
    # 改的是每一个勾着它的空间的系统提示词，而上传侧此前不知道有几个这样的空间
    # （`uploaded.uninstall` 刻意不看引用面，这一面没有别的读口）。
    # 🔴 **算在装之后**：`install` 的成功与否与这个数无关，而先算的话一旦
    # `install` 被拒（400）就白扫一遍库 —— 那个出口连变更记录都不写。
    # ⚠️ 调用点**必须**在 `install` 之后、且失败时**什么都不做**：这条数只描述
    # "盘上现在有这条、而某几个空间勾着它"，装没成功时它是没有意义的。
    # ⚠️ `tenants_using_uploaded_skill` 自己 fail-open（回空表）⇒ 这里不 try：
    # 再包一层只会把"提示算不出来"写成两种形状。
    affected = get_agent_config_store().tenants_using_uploaded_skill(skill.id)
    # ⚠️ 这里**单条现算**（⛔ 不走 `build_ids` 那层列表缓存）：刚刚装上来的这一条
    # 不在任何一份已缓存的 `ScanResult` 里，喂一个自拼的进去只会让它每次重算。
    return {"status": "ok", "skill": _view(skill, uploaded.build_id(skill)),
            "change_logged": logged, "affected_tenants": affected}


@router.delete("/{skill_id}")
def delete_skill(skill_id: str, request: Request):
    """卸载。⚠️ **不检查引用面** —— 理由见 `uploaded.uninstall` 的 docstring。"""
    _require_super_admin(request)
    # 🆕 批 14b（**写点 W3**）：这里的 id 是**入参**，所以不用 peek ——
    # 但旧正文仍必须**在删之前**读（删完盘上就没有了，`uninstall` 是 `shutil.rmtree`）。
    old_skill = uploaded.scan().skills.get(skill_id)
    before = uploaded.attributed_version(old_skill) if old_skill is not None else None
    if not uploaded.uninstall(skill_id):
        # ⚠️ 404 而不是静默 ok：界面上的"删了"与盘上的"没删"必须一致。
        # ⚠️ 走这条出口 ⇒ **什么都不记**（什么都没发生），同 W2 那条出口。
        raise HTTPException(status_code=404,
                            detail=f"没有名为 {skill_id!r} 的上传技能")
    # `after = None`：卸载是**另一种终局** —— 那里没有"新状态"。
    # 🔴 它不是"记漏了"：读侧看到 `after is None` 就是"这条技能现在没了"，
    # ⛔ 别塞一个空串进去冒充新值（空串会读成"装了但版本是空的"）。
    logged = config_changes.safe_record(
        tenant_id=config_changes.PLATFORM, kind=config_changes.KIND_SKILL_BODY,
        target=skill_id, before=before, after=None)
    return {"status": "ok", "removed": skill_id, "change_logged": logged}


@router.get("/{skill_id}/export")
def export_skill(skill_id: str, request: Request):
    """把一条已装的技能**原样导出**成一个 zip。设计稿 §4.3.1。

    ## 🔴 为什么必须有它：⛔ 不是为了"备份"

    没有它，一条技能就是**只进不出**的：装进这台机器之后，**换一台机器装不回来**，
    改一个字也只能靠翻出当初那个原始 zip（而它多半在某个人的下载目录里）。
    有了它，`SKILL.md` 才是**唯一真源**，盘上那份与导出那份可互相重建。

    ## 🔴 不变式：`导出 → 上传` 必须能**原样吃回去**（round-trip）

    判据形状是 **`dir_digest(导出前) == dir_digest(传回后)`**（V2 那两个摘要函数），
    ⛔ **不是**"两次导出的 zip 字节相同"—— 时间戳与压缩级别本来就会让字节不同，
    拿字节当判据只会得到一条**永远红**或**永远绿**的用例。

    做法上刻意走**两遍**：先把盘上的目录打成候选包，**再让 `read_pack` 自己判它**
    （那正是 `install` 走到的那道闸门），最后**按 `read_pack` 吐回的条目**重建。
    这样"导出"与"上传"认的是**同一份形状定义**：

    · 盘上若有 `install` 不认的东西（手删了 `SKILL.md`、混进了 `.DS_Store`），
      `read_pack` 要么当场拒、要么替我们把它滤掉 ⇒ **导出物永远是"能装回去的"**；
    · ⛔ 别改成"直接把盘上目录 `zf.write` 一遍就返回" —— 那样 `.DS_Store`
      会进包（`read_pack` 对上传播入是**跳过**、不是拒），而 round-trip
      会**静默地**对不上：导出的包比盘上多一个条目。

    ⚠️ **没有对应的导入端点，也不该有**：`POST /upload` **就是**导入
    （`overwrite=true` 时它连"换一台机器"这条也一并覆盖了）。
    再加一个 `/import` 只会多出一条**形状略不相同**的路 —— 而两条路上
    必有一条先腐坏，且没人发现。
    """
    _require_super_admin(request)
    res = uploaded.scan()
    skill = res.skills.get(skill_id)
    if skill is None:
        # 与 `delete_skill` 同一条纪律：界面上的"有"与盘上的"有"必须一致。
        # ⚠️ 文案刻意与 `delete_skill` 那句**不完全一样**（多一个"可导出"）：
        # 两处同一句话会让"改的到底是哪一处"在 grep 时失去判别力
        # （本文件的变异清单就吃过这个亏：U17 的锚一度同时命中两条端点）。
        raise HTTPException(status_code=404,
                            detail=f"没有名为 {skill_id!r} 的上传技能可供导出")

    root = uploaded.skills_root() / skill_id
    try:
        candidate = _zip_dir(root)
        entries = zipguard.read_pack(candidate)
    except (zipguard.SkillPackError, OSError) as e:
        # 🔴 **500 而不是 400**：错在**服务端**（盘上那条技能的形状已经不合法了），
        # ⛔ 不是调用方传错了东西。硬回一个装不回去的包，等于让 round-trip
        # 承诺**静默失效**—— 而发现它的时间点是"换机器那天"。
        logger.warning("技能 %s 导出被拒：%s", skill_id, e)
        raise HTTPException(
            status_code=500,
            detail=f"技能 {skill_id!r} 在盘上的形状无法导出（装不回去的包不发）：{e}"
        ) from e

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for e in entries:
            zf.writestr(e.name, e.data)

    # `skill_id` / `version` 两个都是**窄字符集**（`_ID_RE` = `[a-z0-9_]`、
    # `_VERSION_RE` = `\d+\.\d+\.\d+`，见 `skills/spec.py:78-81`）⇒ 这里
    # **可以**直接拼进响应头。⚠️ 若哪天把 `version` 放宽到允许中文，
    # 这一行会变成 500（HTTP 头是 latin-1）—— 那正是它刻意保持窄的理由之一。
    #
    # 🔴 2026-10-05：`version` 从这天起**可以是 `None`**（未版本化）⇒ 上面那句
    # "两个都是窄字符集"对**第二项**不再无条件成立，不能再直接插值：
    # 那会给出去一个 `site_brief-None.zip`（把"没有版本号"说成"版本叫 None"）。
    # ⚠️ 回落值必须是 **ASCII** —— 上面那条 latin-1 限制对**服务端拼的**这一截
    # 同样成立，所以 ⛔ 不能用 `version_label()` 的「未版本化」（那是给人和模型看的）。
    filename = f"{skill_id}-{skill.version or 'unversioned'}.zip"
    return Response(
        content=out.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _zip_dir(root) -> bytes:
    """把盘上那条技能打成候选包（`arcname` = **相对技能目录**，一律 `/`）。

    ⚠️ 它只是 `read_pack` 的**输入载体**，⛔ 不是最终返回的那份：
    盘上混进的噪音会在 `read_pack` 那一步被滤掉，最终包是按**它吐回的条目**重建的。
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(root.rglob("*")):
            if not p.is_file():
                continue
            # `relative_to` 而不是 `p.name`：附件在 `references/` 这样的子目录里，
            # 只取名字会把两条同名附件压成一条（后写静默盖先写）。
            zf.write(p, arcname=str(p.relative_to(root)).replace("\\", "/"))
    return buf.getvalue()
