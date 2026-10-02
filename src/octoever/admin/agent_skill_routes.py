"""上传技能的管理面 —— **仅 `super_admin`**（S5′a）。

设计稿 ⇒ `docs/agent-skill-unification-design.md` §3.2 / §8 拍板 3。

| 端点 | 用途 |
|---|---|
| `GET /api/v1/admin/agent/skills` | 列出已装的 + **读不出来的目录及原因** |
| `POST /api/v1/admin/agent/skills/upload` | 上传一个 zip（两遍法校验后落盘） |
| `DELETE /api/v1/admin/agent/skills/{skill_id}` | 卸载（删目录） |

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

import logging
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Request, UploadFile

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
