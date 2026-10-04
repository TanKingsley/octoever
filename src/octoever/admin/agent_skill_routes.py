"""上传技能的管理面 —— **仅 `super_admin`**（S5′a）。

设计稿 ⇒ `docs/agent-skill-unification-design.md` §3.2 / §8 拍板 3。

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

from ..agent.skills import uploaded, zipguard
from .routes import _require_super_admin

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agent/skills", tags=["agent-skills-admin"])

#: 分片读的大小。
_CHUNK = 64 * 1024


def _view(s) -> dict:
    """给管理面的只读视图。🔴 **不回 body**：正文可能上万字，而这一屏只需要
    知道"有没有、多长"；正文的读面是 L2/L3，不是管理列表。"""
    return {
        "id": s.id, "name": s.name, "description": s.description,
        "version": s.version, "drive_mode": s.drive_mode,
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
    return {
        "skills": [_view(s) for s in res.skills.values()],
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

    try:
        skill = uploaded.install(b"".join(chunks), overwrite=overwrite)
    except uploaded.SkillInstallError as e:
        # 🔴 400 而不是 500：包不对是**调用方**的事。与 `admin/routes.py:569`
        # 那条 `BadZipFile ⇒ 400 人话` 同一条纪律。
        logger.warning("技能上传被拒（%s）：%s", file.filename, e)
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"status": "ok", "skill": _view(skill)}


@router.delete("/{skill_id}")
def delete_skill(skill_id: str, request: Request):
    """卸载。⚠️ **不检查引用面** —— 理由见 `uploaded.uninstall` 的 docstring。"""
    _require_super_admin(request)
    if not uploaded.uninstall(skill_id):
        # ⚠️ 404 而不是静默 ok：界面上的"删了"与盘上的"没删"必须一致。
        raise HTTPException(status_code=404,
                            detail=f"没有名为 {skill_id!r} 的上传技能")
    return {"status": "ok", "removed": skill_id}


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
    filename = f"{skill_id}-{skill.version}.zip"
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
