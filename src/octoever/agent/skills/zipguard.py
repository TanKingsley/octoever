"""技能包（zip）的**形状与解压安全** —— R-2 全套的唯一实现。

设计稿 ⇒ `docs/agent-skill-unification-design.md` §4 R-2 / §8 拍板 1。

## 它是什么，不是什么

**只认识字节**：输入 `bytes`、输出一串「名字 → 内容」。它不知道什么是技能、
不解析 frontmatter、不碰库、也不决定装到哪 —— 那些在 `uploaded.py`。

## 🔴 两遍法：先整包校验，一个字节都不写

先例逐字同构：`admin/routes.py::restore_data`（`:545-680`）。那边的教训写着 ——
单遍「边校验边写」时，任何**在后面**才发现的失败都会把前面已写下去的条目留在盘上，
用户拿到 400、盘上却是**半还原**态。技能包比它更狠一档：
半装上去的技能会**进系统提示词**，也就是**改模型行为**。

⇒ `read_pack()` = 第一遍（纯校验，把条目读进内存）；`extract()` = 第二遍（写盘）。
调用方**必须**先把 frontmatter 一类的东西也验完，再调 `extract()`
（`uploaded.install()` 就是按这个顺序写的）。

## 🔴 每一项闸门都在挡什么（逐条对着 restore 吃过的坑）

| 闸门 | 不做的后果 |
|---|---|
| 上传包大小上限 | 内存先炸 |
| `BadZipFile` ⇒ 人话 | 冒泡成 **500**（"服务端坏了"），而它其实是**调用方给错了东西** |
| 条目数上限 | 20 万条目的包把扫描拖成分钟级 |
| 解压总量上限 —— **按剩余额度读** | 读完再判 ⇒ 判之前 5GB 已经在内存里了 |
| ⛔ **不信 zip 头部声明的 `file_size`** | 头可以撒谎；判据只能是**实际读出来的字节数** |
| 单条目上限 | 总闸挡不住"一个文件吃光全部额度" |
| 解压比 | ZIP 炸弹（1KB 压出 100MB） |
| 路径穿越按**层级**判 | 字符串前缀判定会放过 `default_evil`（restore 2026-09-26 的真事） |
| 拒绝 `\\` / 绝对路径 / `..` / 未规范化 | Windows 造的包、直接在名字里写盘符、`a//b` 这类"验的不是写的" |
| **拒绝符号链接** | 解出一个指向 `/etc/passwd` 的链接 ⇒ S6′ 的读附件变成**任意文件读** |
| **拒绝嵌套 zip** | 绕开上面**全部**闸门（外层小、内层是炸弹），且改个后缀就绕过白名单 |
| 拒绝重名条目 | zip 允许同名，`extract` 会**后写覆盖先写**，而没有任何人知道 |
| 后缀白名单 | 可执行体 / 二进制进包，而 S6′ 会把附件读进**模型上下文** |

⚠️ **`scripts/` 里的脚本允许落盘，但全仓没有执行它们的路径**（设计稿 R-1）。
`ALLOWED_SUFFIXES` 里那几个脚本后缀**只**意味着"可以存、可以被当只读文本读"。
⛔ 给它加一条执行路径 = 推翻 R-1，那是一次**独立拍板**，别顺手做。
"""

from __future__ import annotations

import io
import stat
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath

#: 上传的 zip **本体**上限。技能包全是文本，2MB 已经是"写得很啰嗦"的量级。
MAX_UPLOAD_BYTES = 2 * 1024 * 1024

#: 条目数上限（含目录条目）。
MAX_ENTRIES = 200

#: 解压后**总量**上限。
MAX_TOTAL_UNCOMPRESSED = 8 * 1024 * 1024

#: 单个文件的解压上限。总闸挡不住"一个文件吃光全部额度"。
MAX_ENTRY_BYTES = 1 * 1024 * 1024

#: 单条目 vs 整个上传包的比值（ZIP 炸弹）。⚠️ 比 restore 的 10 宽一档：
#: 那边是 JSON，这边是 markdown，而 markdown 的重复度极高（表格 / 分隔线），
#: 10 会误伤真正的长文档。⚠️ 上传包 ≤1KB 时不判（一个 300 字节的包配上
#: 一段正常文本就超 20 倍了，那是**误伤**而不是炸弹）。
MAX_DECOMPRESSION_RATIO = 20

#: 条目名的长度上限。
MAX_NAME_LEN = 200

#: 允许出现在包里的后缀（**小写比对**）。
#:
#: 🔴 **白名单，不是黑名单** —— 黑名单挡不住改后缀，而这是"进的字节要不要进
#: 模型上下文"的入口。不带后缀的名字一律拒绝：那是最容易被拿来藏东西的形状。
ALLOWED_SUFFIXES = frozenset({
    # 正文与文本附件
    ".md", ".txt", ".json", ".csv", ".yaml", ".yml",
    # scripts/ —— 🔴 **只落盘、永不执行**（R-1）。见模块 docstring 末尾那句。
    ".py", ".sh", ".sql", ".js",
})

#: 必须存在的根级文件（技能包的入口）。
SKILL_FILE = "SKILL.md"

#: zip 的本地文件头 / 空归档 / 分卷 三个魔数。用来挡"改了后缀的嵌套 zip"。
_ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")

#: macOS / 打包工具塞进来的噪音 —— **跳过，不报错**。
#:
#: 🔴 必须是"跳过"而不是"拒绝"：`zip -r` 在 macOS 上**必然**带上
#: `__MACOSX/._SKILL.md` 与 `.DS_Store`，而 `.DS_Store` **没有后缀** ⇒
#: 按白名单会被拒 ⇒ **每一个 Mac 用户第一次上传都失败**，且理由看起来像
#: "你的包里有非法文件"。那不是安全，那是把正常路径也堵死了。
_SKIP_PREFIX = "__MACOSX/"
_SKIP_BASENAMES = frozenset({".DS_Store", "Thumbs.db"})


class SkillPackError(ValueError):
    """包形状不合法。**落盘之前**抛出，不允许"部分安装"。"""


@dataclass(frozen=True)
class Entry:
    """一个已通过全部闸门的条目。`data` 已在内存里（上限兜住了，见常量）。"""
    name: str
    data: bytes


def _reject(reason: str) -> None:
    raise SkillPackError(reason)


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    """zip 条目的 Unix mode 藏在高 16 位里；`S_IFLNK` 就是符号链接。

    ⚠️ **不看 `info.is_dir()`**：那是"名字以 `/` 结尾"，与链接是两件事。
    ⚠️ 非 Unix 打包器写出的 `external_attr` 可能是 0 ⇒ 这里判**假**（放行）——
    那是**对的**：那种包解出来是普通文件，不是链接。真正的链接一定带 mode。
    """
    return stat.S_ISLNK((info.external_attr >> 16) & 0xFFFF)


def _check_name(name: str) -> str:
    """规范化并校验条目名。回**原样**（因为下面要求它已经是规范形）。"""
    if not name or len(name) > MAX_NAME_LEN:
        _reject(f"包内条目名不合法（空或超过 {MAX_NAME_LEN} 字符）")
    if "\x00" in name or "\\" in name:
        _reject(f"包内条目名含非法字符：{name!r}")
    if name.startswith("/"):
        _reject(f"包内条目是绝对路径：{name!r}")
    # 🔴 判据是**规范化后是否还等于自己**。`PurePosixPath` 会把 `a//b` / `./a`
    # 折叠掉 —— 于是"我们验的那个名字"与"最后写盘的那个名字"不是同一个串，
    # 而这是所有穿越闸门的共同前提。⛔ 别改成"先规范化再用"：那等于把
    # `sub/../x` 洗白成 `x` 再放行，而真正的判据应当是**含 `..` 就拒**。
    p = PurePosixPath(name)
    if str(p) != name or p.is_absolute() or ".." in p.parts or not p.parts:
        _reject(f"包内条目路径不合法（未规范化 / 含 `..`）：{name!r}")
    return name


def _check_suffix(name: str) -> None:
    suffix = PurePosixPath(name).suffix.lower()
    if not suffix:
        _reject(f"包内条目没有后缀，不收：{name!r}")
    if suffix not in ALLOWED_SUFFIXES:
        _reject(f"包内条目的类型不在白名单里：{name!r}（允许 {sorted(ALLOWED_SUFFIXES)}）")


def read_pack(content: bytes) -> list[Entry]:
    """第一遍：**整包校验**并把条目读进内存。⛔ 一个字节都不落盘。

    抛 `SkillPackError`（人话，由路由翻成 400）。返回的条目**不含**目录条目、
    不含 macOS 噪音，且已按 `SKILL_FILE` 存在与否验过。
    """
    if not content:
        _reject("上传的文件是空的")
    if len(content) > MAX_UPLOAD_BYTES:
        _reject(f"上传的包过大：上限 {MAX_UPLOAD_BYTES // 1024 // 1024}MB，"
                f"当前 {len(content) // 1024}KB")

    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile as e:
        # 🔴 400 而不是 500：这是**调用方给错了东西**（乱码 / 改后缀的
        # .docx / 空文件），不是服务端坏了。先例 `admin/routes.py:569-573`。
        raise SkillPackError("上传的不是一个有效的 ZIP 文件") from e

    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            _reject(f"包内条目过多：上限 {MAX_ENTRIES}，当前 {len(infos)}")

        entries: list[Entry] = []
        seen: set[str] = set()
        total = 0
        for info in infos:
            raw = info.filename
            # 目录条目（`zip -r` 造的包一律带 `dir/`）跳过。写下去会先在盘上造一个
            # **同名文件**，后面真正的 `dir/x.md` 再 mkdir 就撞上它 —— 同
            # `admin/routes.py:600` 那条注释，那张脸的终局是 500 且已写一半。
            if info.is_dir() or raw.endswith("/"):
                continue
            if raw.startswith(_SKIP_PREFIX) or PurePosixPath(raw).name in _SKIP_BASENAMES:
                continue
            if _is_symlink(info):
                # 🔴 必须在**读之前**挡：链接条目的"内容"是目标路径，读出来是
                # 一个指向 `/etc/passwd` 的字符串，写下去就是那个链接。
                _reject(f"包里含符号链接，不收：{raw!r}")
            name = _check_name(raw)
            _check_suffix(name)
            if name in seen:
                _reject(f"包内条目重名：{name!r}（同名会静默后写覆盖先写）")
            seen.add(name)

            # 🔴 **按剩余额度读**（`remaining + 1`）而不是读完再判：判之前
            # 那个 5GB 的条目已经在内存里了。⛔ 也**不信** `info.file_size`
            # —— 头可以撒谎，判据只能是实际读出来的字节数。
            remaining = MAX_TOTAL_UNCOMPRESSED - total
            data = zf.open(info).read(remaining + 1)
            if len(data) > remaining:
                _reject(f"包解压后总量过大：上限 "
                        f"{MAX_TOTAL_UNCOMPRESSED // 1024 // 1024}MB，在 {name!r} 处超出")
            if len(data) > MAX_ENTRY_BYTES:
                _reject(f"单个文件过大：上限 {MAX_ENTRY_BYTES // 1024}KB，{name!r} "
                        f"有 {len(data) // 1024}KB")
            if (len(content) > 1024
                    and len(data) > len(content) * MAX_DECOMPRESSION_RATIO):
                _reject(f"解压比异常（疑似 ZIP 炸弹）：{name!r} "
                        f"({len(data)} vs {len(content)})")
            if any(data.startswith(m) for m in _ZIP_MAGIC):
                # 🔴 白名单按**后缀**判，而这是个改过名的 zip ⇒ 后缀那条挡不住。
                # 放进去等于把上面**全部**闸门绕开（外层小、内层是炸弹）。
                _reject(f"包内不允许嵌套 zip：{name!r}")

            total += len(data)
            entries.append(Entry(name=name, data=data))

    if not any(e.name == SKILL_FILE for e in entries):
        _reject(f"包里没有 {SKILL_FILE}（技能包必须有一个根级 {SKILL_FILE}）")
    return entries


def extract(entries: list[Entry], dest) -> list[str]:
    """第二遍：**整包都过了才写**。返回写下去的相对路径列表。

    ⚠️ 调用方负责 `dest` 的生命周期（临时目录 + 原子改名，见 `uploaded.install`）：
    本函数只管"把这一批条目按名字写进去"，⛔ 不建临时目录、不做替换。
    """
    from pathlib import Path

    root = Path(dest)
    written: list[str] = []
    for e in entries:
        target = root / e.name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(e.data)
        written.append(e.name)
    return written
