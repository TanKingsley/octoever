"""`source=uploaded` 的技能 —— **登记、读取、装卸**（S5′a）。

设计稿 ⇒ `docs/archive/agent-skill-unification-design.md` §3.1 / §3.3 / §8 拍板 3、5、6、7。

## 🔴 它打破了本层最核心的那条不变式，代价必须记在这里

`platform` 那两条注册表（`prompt.SCENARIOS` / `staged.FLOWS`）的头注释逐字写着：
「⛔ 不从库里读、不从远端拉、**不执行任何字符串**」「加一条技能 = 一次发版；
这是**故意**的摩擦」。上传把这条摩擦拿掉了 —— 而它的载体恰是那句
「**谁能上传 = 谁能改模型行为**」。

⇒ 拍板 3 定的口径是**只给超管**（`admin/agent_skill_routes.py` 那道 `_require_super_admin`）。
⚠️ **那不是永久口径**：要放开给空间管理员时，**必须同时**给出审计口径
（谁传的、什么时候生效、生效范围）—— 设计稿 §8 那句"⚠️ 拍板 3 不是永久的"就是这个意思。

## 🔴 磁盘是**唯一真值**，⛔ 没有索引文件

元数据（id / name / description / version / drive_mode）**每个 `SKILL.md` 自带**，
这里**现读**。刻意不维护一份 `index.json`：

一份索引 + 一份文件 = **两个真值**，而它们的漂移是**静默**的 ——
手工删掉一个目录、或某次写盘失败，索引里那条还在，于是
「平台上有这条技能」与「它的正文读不出来」同时成立，没有任何地方报错。
这是本仓反复吃过的那类账（`catalog.py` 头注释、`routes_agent.py` 那条
"一个数据两个键"警告是同一族）。

## ✅ `scan()` 已带**内容指纹缓存**（S5′b 补的，是并进热路径的前置条件）

`S5′a` 里只有管理端点调它（低频）。`S5′b` 起它进了 `registry.all_skills()`
（**每条请求**都跑）⇒ 缓存从"想做"变成"必须做"。
⚠️ 判据是**指纹**而不是 TTL（TTL 的失效形态是"刚传的那条几秒内看不见"，
而指纹那版没有这个窗口）—— 完整理由写在 `scan()` 的 docstring 里，⛔ 改之前先读。
"""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from ...cost.store import MODULE_TYPES
from . import frontmatter, zipguard
from .spec import _ID_RE, _VERSION_RE, DRIVE_PROMPT, SOURCE_UPLOADED, version_label

logger = logging.getLogger(__name__)

#: 上传技能落盘的根。🔴 **必须在 `data/default/` 里面**：
#: `/admin/backup` 与 `/admin/restore` 的作用域**恰好**是 `data/default`
#: （`admin/routes.py:558`）⇒ 放进去了就自动进备份。落隔壁（如 `data/skills/`）
#: 的表现是"备份-恢复一轮之后，上传的技能**静默全没了**"。
_ROOT_PARTS = ("data", "default", "skills")

#: frontmatter **允许出现**的键。🔴 未知键**报错而不是忽略**
#: （`skill_packs/manifest.py::SECTION_FIELDS` 的同一条纪律）：
#: 静默忽略的表现是"包里写了、但没生效"，而用户看到的是"装成功了"。
ALLOWED_KEYS = frozenset({
    "id", "name", "description", "version", "drive_mode", "requires_modules",
})

#: 必须出现的键。
#: 🔴 2026-10-05 起**只剩名片那两个** —— `id` / `version` 变成可选：
#:  · `id` 缺 ⇒ 从「单层包裹的文件夹名 → 否则 name」派生（推不出合法形状就**报错**，
#:    ⛔ 不硬凑一个平台发明的 id）。
#:  · `version` 缺 ⇒ `None` = **未版本化**，那道「同一个版本号的内容必须一字不变」
#:    的闸门**对它不响**。⛔ 别改成填 `1.0.0`：第二次上传（内容变过）会撞闸，
#:    而报错说的「v1.0.0 已经装过但内容不一样」比"我没写 version"更难懂。
#: 起因：生态里流通的技能包（Anthropic 那套规范）普遍只有 `name` + `description`，
#: 每个包都要手工补两个键才能传 —— 那道摩擦得由平台吸收。
REQUIRED_KEYS = ("name", "description")

#: 名片的字符上限。⛔ **与 `mcp_ext_description_max`（工具说明，现 1500）是两件事** ——
#: 那一个是外部工具的说明、这一个是技能名片（管理员写的、常驻）。数字**不联动**，
#: ⛔ 别顺手同步（本条 2026-10-05 随工具说明上限 600→1500 复核过：名片维持 600）。
MAX_DESCRIPTION_CHARS = 600

#: 显示名上限（纯防呆，名片是 `name` + `description` 两行）。
MAX_NAME_CHARS = 60

#: 🔴 **正文**上限。它比名片长得多是对的（名片常驻、正文按需），
#: 但"按需"不等于"没有界"：正文最终要被喂进**模型上下文**。
MAX_BODY_CHARS = 20000

#: 平台上最多能装多少条上传技能。防的是"传了一千条，每条都进名片目录"。
MAX_SKILLS = 50

#: 目录名的前缀（安装中转态）。`scan()` 一律跳过点号开头的目录。
_TMP_PREFIX = "."


class SkillInstallError(ValueError):
    """上传的技能装不上（形状 / 冲突 / 配额）。**落盘之前**抛，由路由翻成 400。"""


@dataclass(frozen=True)
class UploadedSkill:
    """一条上传技能。**只读视图** —— 盘上的文件才是真值（同 `uploaded` 模块抬头）。"""
    #: 🔴 **无注解 ⇒ 不是 dataclass 字段**（不进构造器、不动字段顺序），
    #: 与 `ScenarioSpec.source` / `FlowSpec.source` 逐字同款 —— 目录合并时
    #: `catalog.py` 按 `spec.source` 打标签，这个属性就是它的来源。
    #: ⚠️ `drive_mode` 在**本类**是**真字段**（上面那一行），因为它是从
    #: `SKILL.md` 读出来的**数据**，而 `source` 只由"它住在哪个盘目录下"决定。
    source = SOURCE_UPLOADED

    id: str
    name: str
    description: str
    #: 🔴 `None` = **未版本化**（`SKILL.md` 没写 `version`，一条**合法**状态）。
    #: 要展示一律过 `spec.version_label()`；⛔ 别自己拼 `v{...}`（会印出 `vNone`，
    #: 而名片那一行是**常驻系统提示词**）。
    version: str | None
    drive_mode: str
    body: str
    #: 附件相对路径（**不含** `SKILL.md`）。S6′ 的 L3 读面按它白名单。
    files: tuple[str, ...] = ()
    requires_modules: tuple[str, ...] = ()
    #: 落盘目录 —— `read_skill_file` 的白名单根（S6′）。
    root: Path = field(default=Path())


@dataclass(frozen=True)
class ScanResult:
    """一次扫描的结果。

    🔴 `problems` **不是**可有可无的：没有它，"盘上有个目录但平台上没有这条技能"
    就**没有任何地方**看得见 —— 用户会以为"我传过了"，而实际上是某个字节让它没读出来。
    （同 `catalog()` 里 `unknown_ids` 存在的理由：看不见的东西，用户也清不掉。）
    """
    skills: dict[str, UploadedSkill]
    problems: tuple[dict, ...]


def skills_root() -> Path:
    """上传技能的根目录。**延迟解析**（`settings.project_root` 是运行期属性）。"""
    from ...config import settings
    return settings.project_root.joinpath(*_ROOT_PARTS)


# ═══════════════════════════════════════════════════════════
#  读取
# ═══════════════════════════════════════════════════════════

#: slug 时的**分隔符**（转成 `_`）与**丢弃字符**（除 `[a-z0-9_]` 外全丢，含汉字）。
#: ⚠️ 丢汉字是有意的：`_ID_RE` 只认 `[a-z0-9_]`，丢掉之后**推不出来就报错**
#: （`_slug_id` 返回 `None`）—— 比硬塞一个平台造出来的 id 好。
_SLUG_SEP_RE = re.compile(r"[\s\-.]+")
_SLUG_DROP_RE = re.compile(r"[^a-z0-9_]+")


def _slug_id(raw: str | None) -> str | None:
    """把一个人类写的东西转成合法 id。**转不出合法的就返回 `None`**，⛔ 不硬凑。

    ⚠️ 不补前缀、不补数字：`75-titles` 转出来是 `75_titles`，**不合** `^[a-z]`
    开头 ⇒ 返回 `None` ⇒ 上游报错、让用户自己写一个。平台替用户发明 id 的代价是
    「改个包名就换一个身份」，而 id 是**身份**：它进 `agent_config` 的键、进
    `blocked_by` 串、进 URL，还喂着 `agent_turns.skill_versions`。
    """
    if not raw:
        return None
    s = _SLUG_DROP_RE.sub("", _SLUG_SEP_RE.sub("_", raw.strip().lower()))
    s = re.sub(r"_+", "_", s).strip("_")[:48]
    return s if _ID_RE.match(s) else None


def _parse_skill_md(text: str, where: str,
                    id_fallback: str | None = None) -> tuple[dict, str]:
    """`SKILL.md` 文本 → 校验过的字段 + body。抛 `SkillInstallError`。

    `id_fallback` = **包名**（单层包裹的那个文件夹名）。只在 `SKILL.md` 没写 `id`
    时用，派生次序 = `id_fallback` → `name`。⚠️ 扫盘那条路（`_read_dir`）传的是
    **目录名** —— 那正是 id 的真身（盘上目录就是按 id 建的）。
    """
    try:
        fields, body = frontmatter.split(text)
    except frontmatter.FrontmatterError as e:
        raise SkillInstallError(f"{where} 的 frontmatter 读不出来：{e}") from e

    unknown = sorted(set(fields) - ALLOWED_KEYS)
    if unknown:
        raise SkillInstallError(
            f"{where} 的 frontmatter 里有不认识的键：{'、'.join(unknown)}；"
            f"允许的只有 {'、'.join(sorted(ALLOWED_KEYS))}")
    missing = [k for k in REQUIRED_KEYS if k not in fields]
    if missing:
        raise SkillInstallError(f"{where} 的 frontmatter 缺键：{'、'.join(missing)}")

    name = frontmatter.as_scalar(fields["name"])
    desc = frontmatter.as_scalar(fields["description"])
    if not name:
        raise SkillInstallError(f"{where} 的 name 是空的")
    if len(name) > MAX_NAME_CHARS:
        raise SkillInstallError(f"{where} 的 name 超过 {MAX_NAME_CHARS} 字符")
    if len(desc) > MAX_DESCRIPTION_CHARS:
        # 🔴 这条是**成本闸门**，不只是格式检查：名片是**常驻** system 的那一行。
        raise SkillInstallError(
            f"{where} 的 description 超过 {MAX_DESCRIPTION_CHARS} 字符"
            f"（它是常驻系统提示词的名片，不是正文）")
    if len(body) > MAX_BODY_CHARS:
        raise SkillInstallError(
            f"{where} 的正文超过 {MAX_BODY_CHARS} 字符"
            f"（正文会按需喂进模型上下文，⛔ 不是没有界）")

    # 🆕 2026-10-05：`id` / `version` **都不再必填**（`REQUIRED_KEYS` 那条注释里有起因）。
    # ⚠️ 这一段必须在 `name` 之后：派生 id 的第二个源就是 `name`。
    if "id" in fields:
        sid = frontmatter.as_scalar(fields["id"])
    else:
        sid = _slug_id(id_fallback) or _slug_id(name)
        if sid is None:
            raise SkillInstallError(
                f"{where} 里没写 id，也**推不出来**（试过包名 {id_fallback!r} 与 "
                f"name {name!r}）—— 请在 frontmatter 里显式写一个"
                f"（形状 {_ID_RE.pattern}，⚠️ ⛔ 不含连字符）")
    if not _ID_RE.match(sid):
        raise SkillInstallError(
            f"{where} 的 id 形状不合法：{sid!r}（要求 {_ID_RE.pattern}）")

    if "version" in fields:
        version = frontmatter.as_scalar(fields["version"])
        if not _VERSION_RE.match(version):
            raise SkillInstallError(
                f"{where} 的 version 形状不合法：{version!r}"
                f"（要求 {_VERSION_RE.pattern}；不想要版本号就**整行删掉**，"
                f"⛔ 别写空串或 `latest`）")
    else:
        #: 🔴 `None` = **未版本化**，是一条合法状态。展示一律走
        #: `spec.version_label()`，判闸一律看下面 `install` 里的 `is not None`。
        version = None

    # 🔴 **`drive_mode` 缺键 = `prompt`**（设计稿 §8.1 拍板 5），
    # ⛔ 不是"靠 body 里有没有某个标题推断"—— 那不可判定，且同一份 md 换个标题
    # 就换模式，而没有任何红灯。
    mode = frontmatter.as_scalar(fields["drive_mode"]) if "drive_mode" in fields else DRIVE_PROMPT
    if mode != DRIVE_PROMPT:
        # 拍板 6：第一版只支持 prompt。`staged` 要结构化 steps + 窄取值域谓词，
        # 塞进 markdown 等于给 frontmatter 设计一套结构化语法 —— 那是**另一个设计稿**。
        raise SkillInstallError(
            f"{where} 的 drive_mode 是 {mode!r}；上传的技能第一版**只支持** "
            f"{DRIVE_PROMPT!r}（⛔ 不是「暂时不支持」，是本轮明确不做）")

    mods: tuple[str, ...] = ()
    if "requires_modules" in fields:
        mods = tuple(frontmatter.as_list(fields["requires_modules"]))
        unknown_mods = [m for m in mods if m not in MODULE_TYPES]
        if unknown_mods:
            # 取值域与 `prompt._validate_registry` / `staged._validate_registry`
            # **同一份**（`cost.store.MODULE_TYPES`）。⛔ 别在这里另立一份名单。
            raise SkillInstallError(
                f"{where} 的 requires_modules 含未知模块 {unknown_mods}；"
                f"合法取值：{sorted(MODULE_TYPES)}")

    return {
        "id": sid, "name": name, "description": desc, "version": version,
        "drive_mode": mode, "requires_modules": tuple(mods),
    }, body


def _read_dir(d: Path) -> UploadedSkill:
    """读一个**已经落在盘上**的技能目录。抛 `SkillInstallError`。"""
    md = d / zipguard.SKILL_FILE
    if not md.is_file():
        raise SkillInstallError(f"{d.name}/ 里没有 {zipguard.SKILL_FILE}")
    text = md.read_text(encoding="utf-8", errors="strict")
    fields, body = _parse_skill_md(text, f"技能 {d.name!r}", id_fallback=d.name)

    # 🔴 frontmatter 的 id 与**目录名**必须一致。不一致的来源只有两种：
    # 手工改盘、或某次安装写坏了。两种都该**当场响**，⛔ 不能"以某一个为准"——
    # 那会让 `get(sid)` 与界面上列出的 id 指向不同的东西。
    if fields["id"] != d.name:
        raise SkillInstallError(
            f"目录名 {d.name!r} 与 SKILL.md 里的 id {fields['id']!r} 不一致")

    files = tuple(sorted(
        str(p.relative_to(d)).replace("\\", "/")
        for p in d.rglob("*")
        if p.is_file() and p.name != zipguard.SKILL_FILE
    ))
    return UploadedSkill(
        id=fields["id"], name=fields["name"], description=fields["description"],
        version=fields["version"], drive_mode=fields["drive_mode"],
        body=body, files=files, requires_modules=fields["requires_modules"], root=d,
    )


#: 上次扫描的「指纹 → 结果」。见 `scan()` 的 docstring（为什么必须有它）。
_scan_cache: tuple[tuple, ScanResult] | None = None


def _fingerprint(root: Path) -> tuple:
    """根下**每个条目**的 `(相对路径, mtime_ns)`。

    🔴 **为什么是"递归取名字 + 时间"，⛔ 不是"只看根目录 / 一级子目录的 mtime"**：
    改一个**已经存在**的 `SKILL.md`（手工编辑、或 restore 覆盖回来）**不会**动
    它所在目录的 mtime ⇒ 只看目录时间的缓存会**永远读到旧正文**，而它的表现
    与"缓存生效"长得一模一样（本仓对 mtime 那类坑的记账：**判据错了不会报错，
    只会给一个稳定的错答案**）。

    ⚠️ 这一趟"递归 stat"比它缓存的那次扫描**便宜得多**（那次要逐个 `open` +
    解析 frontmatter + `rglob` 收附件）⇒ 这是净赚，⛔ 不是拿正确性换速度。
    规模有界：`MAX_SKILLS` × `MAX_ENTRIES` 是它最坏情况的天花板。
    """
    out: list[tuple[str, int]] = []
    try:
        paths = sorted(root.rglob("*"))
    except OSError:
        return ()
    for p in paths:
        try:
            out.append((str(p.relative_to(root)), p.stat().st_mtime_ns))
        except OSError:
            continue
    return tuple(out)


# ═══════════════════════════════════════════════════════════
#  内容摘要（V2）—— 🔴 与上面那个 `_fingerprint` **不是一回事**
# ═══════════════════════════════════════════════════════════
#
# 🔴🔴 **别把这两个混成一个，也别合并**（设计稿 `agent-version-distribution-design.md` §9 那条遗留）：
#
# | | `_fingerprint` | 本节的摘要 |
# |---|---|---|
# | 算的是 | `(相对路径, mtime_ns)` | `(相对路径, sha256(内容))` |
# | 用途 | 判断"**要不要重扫目录**"（缓存失效） | 判断"**这个版本号的内容变了没有**" |
# | 改内容不改 mtime | **检测不到**（这正是它的已知盲区） | **检测得到**（它就是为这个生的） |
# | 算错/算偏的代价 | 重扫一遍（幂等，无副作用） | **拒绝一次本该通过的安装**，或**放行一次不该通过的** |
#
# ⇒ 拿 `_fingerprint` 当版本绑定的凭据是本批**最贵的一个错**：它安静地放行
# "改了正文忘升版本"（mtime 变了 ⇒ 缓存重扫 ⇒ 一切正常），而本批要挡的正是这个。

def _digest_of(pairs) -> str:
    """把 `(相对路径, 字节)` 的集合算成一个摘要。

    🔴 **先排序**：条目的先后（zip 里的写入顺序、`rglob` 的遍历顺序）都**不是内容**，
    让它进摘要等于给同一个技能造出多个"指纹" —— 而误杀的现场是
    "**一模一样的包，今天装得进去、明天装不进去**"。
    ⚠️ 路径与内容**分开喂**并加分隔符：否则 `("a", "bc")` 与 `("ab", "c")` 会撞成同一个串。
    """
    h = hashlib.sha256()
    for name, data in sorted(pairs, key=lambda kv: kv[0]):
        h.update(name.encode("utf-8"))
        h.update(b"\x00")
        h.update(hashlib.sha256(data).digest())
    return h.hexdigest()


def content_digest(entries) -> str:
    """**来件**的内容摘要 —— 入参是 `zipguard.read_pack()` 交出的 `list[Entry]`。

    🔴 必须用 `read_pack` 的**返回值**，⛔ 不是 zip 的原始字节流：压缩级别、时间戳、
    条目顺序都会让同一份逻辑内容产出不同的字节（同一份内容重新打包 ⇒ 摘要就变 ⇒
    闸门**误杀**）。`read_pack` 交出来的已经是"**解压后、且按它的规则筛过**"的逻辑条目集，
    与落盘之后 `rglob` 看到的东西**逐条对应**。
    """
    return _digest_of([(e.name, e.data) for e in entries])


def dir_digest(d) -> str:
    """**盘上已装**那条技能的内容摘要 —— 与 `content_digest` **同一个口径**。

    ⚠️ **含 `SKILL.md`**（与 `_read_dir` 收 `files` 时**刻意排除**它不同）：
    本摘要要判的正是"**正文改了没有**"，而正文就在 `SKILL.md` 里 ——
    漏掉它就等于闸门对最常见的那个改动形态瞎了。
    ⚠️ 这里用**自己的**一趟 `rglob`，⛔ 不复用 `_read_dir` 的 `files`（口径不同，见上）。
    两趟遍历的差别只有"收不收 `SKILL.md`"这一条，且它在这里是**显式**的。
    """
    pairs: list[tuple[str, bytes]] = []
    for p in d.rglob("*"):
        if not p.is_file():
            continue
        # ⚠️ `read_bytes()` 抛 OSError 就让它抛（⛔ 别 catch 成"跳过这个文件"）：
        # 少了一个文件的摘要会与"内容真的改了"**长得一样**，而调用方拿它当
        # "内容不同"去拒绝一次本该通过的安装 —— 那不是 fail-open，是**编**。
        pairs.append((str(p.relative_to(d)).replace("\\", "/"), p.read_bytes()))
    return _digest_of(pairs)


#: 摘要**算不出来**时占的那一位（🔴 是**后缀的占位**，⛔ 不是"回落成裸版本号"）。
DIGEST_UNKNOWN = "unknown"


#: 归因列上「未版本化」的占位。⛔ **不是** `version_label()` 那个带 `v` 的展示串 ——
#: 这一列是**机器键**（喂 `agent_turns.skill_versions`），形状必须恒定，
#: 所以它照样带 `+<摘要>` 后缀（见 `build_id` 第 3 条纪律）。
ATTR_UNVERSIONED = "未版本化"


def build_id(skill: UploadedSkill) -> str:
    """这条技能**内容摘要的前 8 位**。算不出来 ⇒ `DIGEST_UNKNOWN`。

    🆕 2026-10-05（用户：「技能版本这个字段……现在是空的」）：管理面那一栏
    **未版本化**的技能显示的就是它 —— 见 `admin/agent_skill_routes.py::_view`。

    ## 为什么是"摘要"而不是给个默认版本号

    ⛔ **缺 `version` 时补一个 `1.0.0` 是把 V2 闸门重新武装成最糟的形状**：
    闸门的语义是"**作者声明过**这个版号、那它的内容就不能变"。作者没声明、
    平台替他声明，等于拿一个他没做过的声明去拒他 —— 现场是"改了正文再传，
    报错让他去升 `SKILL.md` 里的 `version`，而那个文件里根本没有这一行"
    （起因与取舍记在 `_parse_skill_md` 的 `REQUIRED_KEYS` 那段）。
    摘要不谎称任何人声明过版本，却把同一件事答得更准：**内容变没变**。

    🔴 **与 `attributed_version` 是同一个摘要、同一套护栏**（提取出来就是为了这个）：
    列表里那一栏看到的号，与运行记录 `agent_turns.skill_versions` 里的
    `+<摘要>` 后缀**逐字相同** ⇒ 用户能拿"盘上这条"去对"某次运行到底用的哪份正文"。
    各算各的（哪怕算法一样）迟早会漂。

    ## 四条纪律（护栏口径与提取前一字不改）

    1. 🔴 **只算一个数、⛔ 不碰 `UploadedSkill.version`**：那个字段还喂着
       目录（`catalog`）、装卸闸门（同版号内容必须一致）、界面上「v1.0.0」那行字。
       把摘要挂到它身上 = 让一次**记录口径**的改动去污染**比较与展示**的口径。
    2. 🔴 **用 `dir_digest`，⛔ 不用 `_fingerprint`**：后者算的是 `(路径, mtime_ns)`，
       **改内容不改 mtime 就检测不到** —— 而"改了正文忘升版本"正是这里要挡的那件事
       （两种指纹的对照表与"最贵的一个错"的警告在 `_fingerprint` 上面那段）。
    3. 🔴 **算不出来也要占住位**（`unknown`），⛔ **绝不回落成裸版本号**：
       裸的 `1.0.0` 在有摘要之后**有歧义** —— 它可能是加摘要之前落的老行，
       也可能是加摘要之后一次算不出摘要的新行，读侧只能靠猜。**形状恒定**才谈得上可比。
       ⛔ 同理**不让异常冒泡**：它一冒出去，调用方（`loop.py::_skill_card_mount` 的
       `except`）会把**整块名片**丢掉 —— 一个坏目录换来"这个空间一条技能都看不见"，
       代价远大于一个 `unknown`（同 `_scenario_mount` 那条 fail-open 的方向）。
    4. 🔴 **只认 `skills_root()` 底下的目录**：`UploadedSkill.root` 的默认值是 `Path()`，
       而它**等于当前目录** ⇒ 少了这道判，一次合成对象（或将来某个调用点忘了传 root）
       就会把**整个工作目录**（本仓含 1.8G 的 `data/`）`rglob` 一遍去算摘要。
       那不是摘要，是 IO 事故。判不出来 ⇒ 走 `unknown`（保守方向正确）。
    """
    root = getattr(skill, "root", None)
    # ⚠️ `root` 也可能是 `None`（合成对象，见 `tests/test_agent_skill_card.py::_disk_skill`）
    # —— 与"目录不在根底下"同一条处置，⛔ 不进下面那个 `except`（那不是 IO 失败）。
    if root is None or not root.is_dir() or skills_root() not in root.parents:
        return DIGEST_UNKNOWN
    try:
        return dir_digest(root)[:8]
    except Exception:  # noqa: BLE001 —— 见纪律 3（读了盘，任何 IO 异常都只降级成占位）
        logger.warning("算技能 %s 的内容摘要失败，摘要按未知记", skill.id, exc_info=True)
        return DIGEST_UNKNOWN


def attributed_version(skill: UploadedSkill) -> str:
    """归因列上**如实记**的版本值：`<版本号或「未版本化」>+<内容摘要前 8 位>`（批 14 §4.1）。

    ## 为什么要有这个后缀

    `SKILL.md` 的 `version` 是**上传者手写**的。改了正文而没升版本 ⇒ 两次回放
    **看起来是同一版**，实则提示词已经不同 ⇒ 评估的归因**落在错的键上**，
    环闭不上（设计稿 `agent-closed-loop-design.md` §2.2 那一格）。接上摘要之后，
    "同一版号两种内容"在读侧**当场分得开**。

    🔴 摘要那半**只从 `build_id()` 来**，⛔ 别在这里另算一遍 —— 那四条纪律
    （不用 `_fingerprint` / 算不出来占位 / 只认 `skills_root()` 底下 / 不碰
    `UploadedSkill.version`）连同实现都在那边。

    🔴 **纪律：只改归因值的构造，⛔ 不改 `UploadedSkill.version` 本身**（纪律 1，在
    `build_id` 里也写着一条同源的）—— 见该函数。
    """
    return f"{skill.version or ATTR_UNVERSIONED}+{build_id(skill)}"


#: `build_ids()` 的单条缓存：`(上一次那份 ScanResult, {id: 摘要})`。
#: 🔴 钥匙是**那个对象本身**（`is`），⛔ 不是新算一遍 `_fingerprint(root)`：
#: `scan()` 已经按指纹缓存了，同一次请求里拿到的就是同一个对象 ⇒ 拿它当钥匙
#: 等于**免费**跟着 `scan()` 一起失效，也不会为同一件事爬两遍目录树。
#: ⚠️ 必须持有那个对象（强引用）：否则 `id()` 会被回收后复用，钥匙就串了。
_build_cache: "tuple[ScanResult, dict[str, str]] | None" = None


def build_ids(res: ScanResult) -> dict[str, str]:
    """一次扫描里**每条技能**的 `build_id`：`{id: 摘要前 8 位}`。

    🔴 **要这一层缓存，不是优化**：`dir_digest` 会把技能目录**每个文件读一遍**，
    而 `MAX_SKILLS = 50` / 单个包上限 20MB ⇒ 最坏一屏列表是 1GB 的 IO，
    而列表是**每次打开这一屏**都拉的。缓存之后只在这一屏第一次打开、
    或盘上真变了之后各付一次。

    ⚠️ 换来的代价：`build_ids()` 只能吃 `scan()` 交出来的那个 `ScanResult`，
    ⛔ 别拿一个自己拼的 `ScanResult`（那样每次都算，缓存等于没有）。
    """
    global _build_cache
    if _build_cache is not None and _build_cache[0] is res:
        return _build_cache[1]
    out = {sid: build_id(s) for sid, s in res.skills.items()}
    _build_cache = (res, out)
    return out


def scan() -> ScanResult:
    """扫盘（**带指纹缓存**）。**根目录不存在 ⇒ 空结果**（⛔ 不是错误：没装过技能是正常态）。

    ⚠️ 单个目录坏掉**只跳过它、记进 `problems`**，⛔ 不整体抛 ——
    一个手工塞进去的坏目录不该让整个 agent 起不来（同 `_tools_off` 的 fail-open
    口径）。但**必须让它可见**：静默跳过 = 「传过了但列表里没有」没有任何解释。

    ## 🔴 缓存是本批（S5′b）的**前置条件**，不是优化

    `registry.all_skills()` 起（本批）就在**每条请求**上跑，而 `scan()` 原本是
    真 IO（`rglob` + 逐文件 `open`）⇒ 上了热路径就是"每问一次话把技能目录读一遍"。

    ⚠️ **判据是内容指纹，不是 TTL**：TTL 的失效形态是"刚上传的那条在几秒内
    看不见"（用户以为没传上，再传一次），而指纹那版**没有这个窗口** ——
    install / uninstall / 手工改盘都会让指纹当场变。
    ⛔ **别顺手加"写的时候清一下缓存"**：那会造出第二条失效路径（写面在
    `install` / `uninstall` 里，而盘**还可以被 restore 从外面换掉**），
    而指纹已经把三种来源全盖住了。
    """
    global _scan_cache
    root = skills_root()
    if not root.is_dir():
        # ⚠️ 顺手把缓存清掉：根被删了（restore 清空 / 手工删）之后还留着旧结果的话，
        # 下一次建根之前那段窗口会读到一份**盘上已经不存在**的名册。
        _scan_cache = None
        return ScanResult(skills={}, problems=())
    fp = _fingerprint(root)
    if _scan_cache is not None and _scan_cache[0] == fp:
        return _scan_cache[1]
    res = _scan_uncached(root)
    _scan_cache = (fp, res)
    return res


def _platform_ids() -> frozenset[str]:
    """内置两张表（「方案」「流程」）的 id。

    ⚠️ **惰性 import**：`registry.py` 装配时会反过来调本模块。
    """
    from .prompt import SCENARIOS
    from .staged import FLOWS
    return frozenset(SCENARIOS) | frozenset(FLOWS)


def _scan_uncached(root: Path) -> ScanResult:
    """真正扫一遍。⛔ 只有 `scan()` 调它（外面那层负责缓存与失效）。"""
    skills: dict[str, UploadedSkill] = {}
    problems: list[dict] = []
    platform = _platform_ids()
    for d in sorted(root.iterdir()):
        if d.name.startswith(_TMP_PREFIX) or not d.is_dir():
            continue
        try:
            skill = _read_dir(d)
        except (SkillInstallError, UnicodeDecodeError, OSError) as e:
            logger.warning("上传技能目录 %s 读不出来：%s", d.name, e)
            problems.append({"dir": d.name, "reason": str(e)})
            continue
        if skill.id in skills:
            problems.append({
                "dir": d.name,
                "reason": f"与 {skills[skill.id].root.name!r} 的 id 重复（{skill.id}）",
            })
            continue
        # 🔴 **与内置技能撞名 ⇒ 内置赢，这条记进 `problems`**（S5′b）。
        # ⛔ **不是**让它进名册（`{**SCENARIOS, **ups}` 里后者赢 ⇒ 一条内置技能
        # 会从平台上**静默消失**），也⛔ **不是**整体抛异常（那会让这一屏 500、
        # 左栏整块空白 —— 而为了一条**手工丢进来的**目录把整个工作台打死，
        # 与后果不成比例）。⇒ 选"内置赢 + 如实记账"：用户看得见，功能不残。
        # ⚠️ 正常路径上到不了这里：`install()` 在**写面**就 400 挡住了。
        # 走到这里的只有绕过写面的那些（手工建目录 / restore 覆盖回来）。
        if skill.id in platform:
            logger.warning("上传技能目录 %s 与内置技能 %s 撞名，已忽略该目录", d.name, skill.id)
            problems.append({
                "dir": d.name,
                "reason": f"与**内置技能** {skill.id!r} 撞名 —— 已忽略这条目录，"
                          "内置那份生效（上传⛔ 不许覆盖内置）。换一个 id 再传。",
            })
            continue
        skills[skill.id] = skill
    return ScanResult(skills=skills, problems=tuple(problems))


def get(skill_id: str) -> UploadedSkill | None:
    """按 id 取一条。找不到回 `None`（与 `registry.get_skill` 同一套口径）。"""
    if not isinstance(skill_id, str) or not skill_id:
        return None
    return scan().skills.get(skill_id)


# ═══════════════════════════════════════════════════════════
#  L3：读附件（S6′）
# ═══════════════════════════════════════════════════════════

#: 🔴 单个附件**喂进模型上下文**的上限（字符）。与 `MAX_BODY_CHARS` 同量级，
#: 理由也同一条：它读出来是给模型看的。⚠️ 单文件**字节**上限另有其人
#: （`zipguard.MAX_ENTRY_BYTES`，在安装时就卡住了）—— 两个都要，别合并：
#: 一个是"盘上允许多大"，一个是"上下文里允许多长"。
MAX_FILE_CHARS = 20000


class SkillFileError(ValueError):
    """读附件失败。

    🔴 `kind` 是给调用方**分档**用的，⛔ 别去正则匹配 `message`：改一个字
    就会让某个档**静默换档**，而调用方那边是"把故障说成没有"这类后果。
    取值：`"no_skill"`（盘上没有这条 / 它没有落盘目录）· `"bad_path"`（参数形状不对，
    含绝对路径与 `..`）· `"not_listed"`（白名单里没有这个文件）· `"escape"`
    （解析之后落在技能目录之外）· `"missing"`（白名单里有、盘上却没了）·
    `"not_text"`（不是 UTF-8 文本）· `"too_big"`（超过单文件字节上限）。
    """

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class Attachment:
    """一次附件读取的结果。

    `truncated` 必须**显式**回给调用方：静默截断与"这个文件本来就只到这里"
    在模型看来一模一样，而它接下来要说的话完全不同（一个该说"我只看到前半段"）。
    """
    rel_path: str
    text: str
    truncated: bool
    total_chars: int


def _check_rel_path(rel_path: object) -> str:
    """附件的相对路径形状检查。⛔ 这一步**不碰盘**，纯粹按字符串判。"""
    if not isinstance(rel_path, str) or not rel_path.strip():
        raise SkillFileError("bad_path", "没有给出文件路径（path）")
    p = rel_path.strip()
    if "\x00" in p or "\\" in p:
        raise SkillFileError("bad_path", f"文件路径里有非法字符：{p!r}")
    parts = p.split("/")
    if any(part in ("", ".", "..") for part in parts):
        # 🔴 **这一条同时管住绝对路径**：`"/etc/passwd".split("/")` 的第一段是空串
        # ⇒ 它在这里就被拒了。⛔ 别再写一条 `p.startswith("/")`：那条**永远走不到**
        # （实测：把它改成 `if False:` 一条用例都不红），而"看着像防线、其实是死代码"
        # 正是本仓最忌的形状 —— 它会让后来的人以为这里有第二道闸。
        # ⚠️ 真正必须守住的是**不依赖拼接语义**：`pathlib` 里 `root / "/etc/passwd"`
        # 会**丢掉整个 root** ⇒ 任何"先拼上再 resolve 看看去哪"的写法都不可靠。
        raise SkillFileError(
            "bad_path", f"文件路径必须是**包内相对路径**（⛔ 不能是绝对路径、不能有 `..`）：{p!r}")
    return p


def read_attachment(skill_id: str, rel_path: object) -> Attachment:
    """按**白名单**读一条已落盘技能的附件（L3）。抛 `SkillFileError`。

    🔴 **白名单 = `spec.files`**（`_read_dir` 用 `rglob` 扫出来的真实相对路径）。
    先查名册再碰盘 ⇒ `../../etc/passwd` 连"拼路径"那一步都走不到 ——
    这是 zip-slip（设计稿 §4 R-2）的正解：**不是**把危险形状滤掉，
    而是"只有清单上有的名字才存在"。

    🔴 **但清单本身不可全信，所以还有第二道**：`rglob` + `is_file()` **跟着符号链接走**，
    于是"盘上被人手工放了一个指向 `/etc/passwd` 的软链"会让那个名字**合法地**
    出现在 `files` 里（zip 安装侧挡得住软链条目，挡不住事后动盘）。⇒ `resolve()`
    之后必须仍在技能目录内。两道判据**形状不同**（一个查名字、一个查落点），
    ⛔ 别因为"第一道已经够了"删掉第二道。
    """
    spec = get(skill_id)
    if spec is None or not spec.root:
        raise SkillFileError("no_skill", f"平台上没有 id 为 {skill_id!r} 的上传技能")
    rel = _check_rel_path(rel_path)
    if rel not in spec.files:
        raise SkillFileError("not_listed", f"{skill_id} 的包里没有 {rel}")

    root = spec.root.resolve()
    target = (spec.root / rel).resolve()
    if not target.is_relative_to(root):
        raise SkillFileError(
            "escape", f"{rel} 解析之后落在技能目录之外（拒绝读取）")
    if not target.is_file():
        # 白名单里有、盘上没了：`scan()` 的缓存过期，或有人手工删了文件。
        raise SkillFileError("missing", f"{rel} 此刻不在盘上")

    size = target.stat().st_size
    if size > zipguard.MAX_ENTRY_BYTES:
        raise SkillFileError(
            "too_big", f"{rel} 有 {size} 字节，超过单文件上限 {zipguard.MAX_ENTRY_BYTES}")
    data = target.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        # ⚠️ 不是"读失败"而是"它不是文本"。混成一档的表现是模型以为文件不存在。
        raise SkillFileError("not_text", f"{rel} 不是 UTF-8 文本（{e.reason}）") from e

    total = len(text)
    if total > MAX_FILE_CHARS:
        text = text[:MAX_FILE_CHARS]
    return Attachment(rel_path=rel, text=text, truncated=total > MAX_FILE_CHARS,
                      total_chars=total)


# ═══════════════════════════════════════════════════════════
#  装卸
# ═══════════════════════════════════════════════════════════

def peek_skill_id(content: bytes) -> str | None:
    """只解析出技能 id，**一个字节都不写**（批 14b）。给写面在 `install` **之前**取 id。

    ## 🔴 为什么写面需要它：`install` 之后那个 id 就已经"不是原来那条"了

    重传 = **整体替换**（见 `install` 的 docstring）⇒ 装完之后再拿这个 id 去算
    `attributed_version`，算出来的是**新内容**；而变更记录要的是**旧内容**。
    偏偏 id 只有解完 zip 才知道 —— 鸡生蛋。⇒ 先 peek 出 id、在装**之前**把旧值读出来。

    ⚠️ **解两遍是有意的**，⛔ 别"顺手"合并成一个把解包结果传进 `install` 的重载：
    `install` 里那一遍是"**全验完才落盘**"的第一遍，把它挪到调用方等于让
    "写入前的完整校验"变成两处拼起来的东西 —— 而调用方有多个，
    **漏改一个就是一条绕过校验的写路径**。代价有界：包上限 20MB（`MAX_UPLOAD_BYTES`，
    2026-10-05 由 2MB 抬上来 —— 详见那个常量上的实测依据）。

    ⚠️ 解析失败 ⇒ `None`（⛔ **不抛**）：调用点紧接着就会调 `install`，
    那里会抛出**准确**的那种错误。在这里抢先抛，只会让同一个坏包按路径不同
    报出两种不同的错（而哪种先跑取决于调用顺序）。
    """
    try:
        entries, folder = zipguard.strip_single_root(zipguard.read_pack(content))
        skill_md = next(e for e in entries if e.name == zipguard.SKILL_FILE)
        # ⚠️ `id_fallback` 必须与 `install` 那次**同源**，否则"peek 出来的 id"
        # 与"装完之后的 id"可以是两个值 —— 而覆盖闸门正是拿 peek 的值去读旧版本。
        fields, _ = _parse_skill_md(skill_md.data.decode("utf-8"),
                                    zipguard.SKILL_FILE, id_fallback=folder)
    except Exception:  # noqa: BLE001 —— 见 docstring 末段：错误归 install 报
        return None
    sid = fields.get("id")
    return sid if isinstance(sid, str) and sid else None


def install(content: bytes, *, overwrite: bool = False) -> UploadedSkill:
    """把一个 zip 装成技能。**全验完才落盘**（两遍法，见 `zipguard` 抬头）。

    🔴 **重传 = 整体替换**，⛔ 不是原地覆盖。原地覆盖会让上一个版本里
    **已被删掉的附件留在盘上** —— 而 S6′ 的读附件是**按目录扫**的 ⇒
    模型还能读到那个"已经删了"的文件。那是一条静默的、跨越一次上传残留。
    """
    # ── 第一遍：包形状 + 内容形状，一个字节都不写 ──
    try:
        entries = zipguard.read_pack(content)
    except zipguard.SkillPackError as e:
        raise SkillInstallError(str(e)) from e
    # 🆕 **单层包裹在这里剥掉**，此后一律用**剥后**的条目 —— `extract` 按名字写盘、
    # `content_digest(entries)` 又要与盘上的 `dir_digest(dest)` 比，三者必须看
    # **同一套名字**（理由见 `zipguard.strip_single_root` 的 docstring）。
    entries, pack_folder = zipguard.strip_single_root(entries)
    skill_md = next(e for e in entries if e.name == zipguard.SKILL_FILE)
    try:
        text = skill_md.data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise SkillInstallError(f"{zipguard.SKILL_FILE} 不是 UTF-8 文本") from e
    # body 这里**故意不接**：落盘之后由 `_read_dir` 从盘上读回来 —— 盘是唯一真值，
    # 这里再留一份内存副本只会多一个可能与盘不一致的东西。
    fields, _ = _parse_skill_md(text, zipguard.SKILL_FILE, id_fallback=pack_folder)
    sid = fields["id"]

    # 🔴 **与 `platform` 注册表撞 id 必须在这里挡住。**
    # 撞 id 一旦发生，合并后 `{**platform, **uploaded}` 会让**后写的那张表静默赢**
    # —— 而 `registry._assert_disjoint()` 只查「方案∩流程」那一对，看不见这一对。
    # ⇒ 闸门放在**写面**（这里），而不是等合并时靠顺序决定谁赢。
    #
    # 🔴🔴 **判据必须是"内置那两张表"，⛔ 不是 `registry.get_skill()`**：S5′b 起
    # 后者也查上传那批（合并名册）⇒ 拿它当判据时，**重传一条已装的技能**会撞上
    # 这一句、报成"与平台内置的技能重名"，而下面那句真正的「已经装过（要替换请
    # 勾覆盖）」**永远到不了** —— 用户看到的是"换个 id"，方向完全错。
    # （实测：`tests/test_agent_skill_upload.py` 的两条重传用例当场变红。）
    # ⚠️ 复用 `_platform_ids()` 而不是再 `import SCENARIOS/FLOWS` 一次：
    # 扫盘那边的撞名裁决用的是**同一个函数** ⇒ 写面与读面的口径不可能漂。
    if sid in _platform_ids():
        raise SkillInstallError(
            f"id {sid!r} 与平台内置的技能重名 —— ⛔ 不许覆盖内置技能。"
            "换一个 id（上传与内置是**两个来源**，撞名会让其中一个静默消失）")

    root = skills_root()
    dest = root / sid

    # ── 🔴 V2：同 id **且同版本号**，但内容不一样 ⇒ **拒绝** ──
    #
    # 判的是"**这个版本号已经发布过、内容不能变**"。今天谁都不读 `version`，
    # 所以「改了正文、忘了升版本」**不可能被察觉** —— 代价是评估样本
    # **静默混在同一个版号下**（`agent_turns.skill_versions` 从此答不出真话，
    # 而它答得**看起来**很精确）。
    #
    # 🔴 这道闸在 `overwrite` **之前**，且 **`overwrite=True` 也不放行**：
    # `overwrite` 的语义是"替换掉旧版本"，⛔ 不是"允许篡改一个已发布的版本号"。
    # 放行等于本批白做（用户会习惯性勾覆盖，而闸门一次都不会响）。
    #
    # ⚠️ 同 id **不同版本** ⇒ 不比较，照旧走下面那套（那是正常升级）。
    if dest.exists():
        # ⚠️ 两个都先置 `None`：`_read_dir` 成功而 `dir_digest` 抛的话，
        # `installed_version` 会**已经绑上**、而 `installed_digest` 从未绑定
        # ⇒ 下面那句判等一旦为真就是 `NameError`（500），⛔ 而不是走 fail-open。
        installed_version: str | None = None
        installed_digest: str | None = None
        try:
            installed_version = _read_dir(dest).version
            installed_digest = dir_digest(dest)
        except (SkillInstallError, OSError):
            # 🔴 **判不了就放行**（fail-open），⛔ 不是 fail-closed。
            # 盘上那个目录坏了（缺 `SKILL.md` / id 与目录名不一致）⇒ 读不出它的版本
            # ⇒ **无从比较**。此处 fail-closed 会让**一个坏技能永远修不好**
            # （连"覆盖"都装不进去），而这道闸要保护的是"样本可比"，
            # ⛔ 不是"目录完整性"（那是 `scan().problems` 的活）。
            # 方向与 `is_newer` 那句"解析不出就保守认为可更新"是**同一条**：
            # 能判的时候从严，判不了的时候放行。
            installed_version = None
        # 🆕 **未版本化的包，这道闸对它不响**（10-05 拍板）。
        # 🔴 判据是 `incoming_version is not None`，⛔ **不能**只写
        # `installed_version == incoming_version` —— 两边都是 `None` 时后者为**真**，
        # 那会把"两个都没写版本号"判成"同一版"，于是**第二次上传（内容改过）
        # 反而被拒**，方向完全反了。
        incoming_version = fields["version"]
        if incoming_version is not None and installed_version == incoming_version:
            incoming_digest = content_digest(entries)
            if installed_digest != incoming_digest:
                raise SkillInstallError(
                    f"技能 {sid!r} 的 v{installed_version} **已经装过**，"
                    "但这次的内容与它不一样 —— ⛔ 同一个版本号的内容必须一字不变"
                    "（否则按版本号归类的历史记录会混进两套不同的正文，而看不出来）。"
                    "两条出路：**改回原来的内容**，或**把 SKILL.md 里的 version 升上去**")

    if dest.exists() and not overwrite:
        raise SkillInstallError(
            f"技能 {sid!r} 已经装过（{version_label(_read_dir(dest).version)}）；"
            "要替换请显式勾选「覆盖」")
    if not dest.exists():
        existing = scan().skills
        if len(existing) >= MAX_SKILLS:
            raise SkillInstallError(
                f"平台上的上传技能已达上限 {MAX_SKILLS} 条，先卸掉几条再传")

    # ── 第二遍：写到**临时目录**、再原子改名 ──
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f"{_TMP_PREFIX}installing-{sid}"
    old = root / f"{_TMP_PREFIX}replacing-{sid}"
    for p in (tmp, old):
        if p.exists():
            shutil.rmtree(p)
    try:
        zipguard.extract(entries, tmp)
        if dest.exists():
            dest.rename(old)      # 先挪走：改名是原子的，中间没有"什么都没有"的窗口
        tmp.rename(dest)
    except Exception:
        # 🔴 失败要么留下**原样**、要么什么都不留 —— 用户拿到的错误必须与盘上一致
        # （同 `admin/routes.py::restore_data` 那条"报错了应该什么都没变"）。
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
        if old.exists() and not dest.exists():
            old.rename(dest)
        raise
    if old.exists():
        shutil.rmtree(old, ignore_errors=True)
    return _read_dir(dest)


def uninstall(skill_id: str) -> bool:
    """卸掉一条。回"本来在不在"。

    ⚠️ **不检查引用面**：一个空间勾了它、而它被卸掉 ⇒ 那个 id 变成
    `unknown_ids`（`catalog.py` 为这件事专门存在）—— 界面会如实列出
    "勾了但平台没有这条"，用户能清掉它。⛔ 别在这里加"有人勾着就不让删"：
    那会让"删不掉一条错的技能"成为常态。
    """
    if not isinstance(skill_id, str) or not skill_id:
        return False
    # 🔴 名字里的 `/` 会让 `root / skill_id` 跑到根目录**外面**去（删别人）。
    # 这条不是格式洁癖，是删文件那条路径上的**唯一**闸门。
    if not _ID_RE.match(skill_id):
        return False
    dest = skills_root() / skill_id
    if not dest.is_dir():
        return False
    shutil.rmtree(dest)
    return True
