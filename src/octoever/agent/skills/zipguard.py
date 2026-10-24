"""技能包（zip）的**形状与解压安全** —— R-2 全套的唯一实现。

设计稿 ⇒ `docs/archive/agent-skill-unification-design.md` §4 R-2 / §8 拍板 1。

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

🆕 2026-10-05 **「一次报全」**：上面表里**逐条目**那一批（符号链接往后全部）现在是
**收集完一起抛**，⛔ 不再是首错即抛 —— 真实包里"不收的东西"是成批出现的
（实测一个 377 条目的包里有 245 个 `.ts`），首错即抛 = 用户改一个传一次、
**245 轮**。整包级那四道（空 / 过大 / 不是 zip / 条目过多）仍然是当场抛：
那时**根本没有一份可枚举的条目清单**。判据一条都没放松，见 `_raise_problems`。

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

#: 上传的 zip **本体**上限。
#:
#: 🔴 2026-10-05 **2MB → 20MB**。依据是**实测**（桌面三个真包，只读 zip 目录、没解压）：
#: 社区流通的那种"技能包"普遍是**整个仓库的 zipball**（GitHub 的 `-main.zip`），
#: 实测落在 7.18MB / 15.58MB —— 2MB 会在用户还没看到"包里哪些文件不收"之前，
#: 就把他挡在门外，报错还是一句没有下文的「包过大」。
#:
#: ⚠️ **⛔ 别把这条读成"包可以随便大"**：同样那两个包，真正是文本、
#: `ALLOWED_SUFFIXES` 会收的部分只有 **1.25MB / 0.21MB**（其余 17MB 是
#: `.ts`/`.tsx`/`.html`/截图/PDF）⇒ 抬这一道**不会**让它们装得进来，
#: 它只是让用户走到"哪些文件不收"那条真正有用的报错前。真正的长尾见
#: `MAX_TOTAL_UNCOMPRESSED` 与 `read_pack` 的"一次报全"。
#:
#: ⚠️ **代价**：单次上传的常驻内存峰值 ≈ 本值 + `MAX_TOTAL_UNCOMPRESSED`
#: （≈68MB；原来是 2+8=10MB）。上传面只有超管、且不是高频路径 ⇒ 接受。
MAX_UPLOAD_BYTES = 20 * 1024 * 1024

#: 条目数上限。
#:
#: 🔴 2026-10-05 **口径订正：分母是"要处理的条目"，⛔ 不是 `len(infolist())`**。
#: 原先那一版把**目录条目**也数进去，而 `zip -r` / GitHub 的 `-main.zip` 造的包里
#: 目录条目占三成上下（实测 `dbskill-main`：290 条里 **99 条是目录**、
#: `html-anything-main`：514 里 137 条）⇒ 191 个真文件的包被当成"290 条"拒掉，
#: 而报错说的是「条目过多」，用户数自己的文件怎么数都数不到那个数。
#: ⚠️ 判据与下面的循环**共用** `_skipped()` —— 两处各写一份的话，改了跳过规则
#: 就会让"数出来的条数"与"真正处理的条数"静默分叉。
MAX_ENTRIES = 200

#: 解压后**总量**上限。
#:
#: 🔴 2026-10-05 **8MB → 48MB**，与 `MAX_UPLOAD_BYTES` **配套**抬：
#: 20MB × 实测解压比（真包 2.4~2.9）= 48~58MB ⇒ 取 48MB，否则会出现
#: "包收下了、解压却超"这种自相矛盾的拒绝。⛔ **两者要动一起动**。
#:
#: ⚠️ 它同时是**内存上限**，不是纯策略数：`read_pack` 是**按剩余额度读**的
#: （`read(remaining + 1)`，见那条注释）⇒ 本值就是"单次上传最多往内存里放多少"。
#: 抬它之前先想清楚这台机器的并发上传数。
MAX_TOTAL_UNCOMPRESSED = 48 * 1024 * 1024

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


def _skipped(info: zipfile.ZipInfo) -> bool:
    """这个条目**根本不会被处理** —— 目录条目，或 macOS / 打包工具的噪音。

    · 目录条目（`zip -r` 造的包一律带 `dir/`）：不跳的话，写下去会先在盘上造一个
      **同名文件**，后面真正的 `dir/x.md` 再 mkdir 就撞上它 —— 同
      `admin/routes.py:600` 那条注释，那张脸的终局是 500 且已写一半。
    · 噪音（`__MACOSX/` / `.DS_Store` / `Thumbs.db`）：必须是"**跳过**"而不是
      "拒绝"，理由见 `_SKIP_PREFIX` 那条（拒绝 = 每个 Mac 用户第一次上传都失败）。

    🔴 它同时是 `MAX_ENTRIES` 的**分母**（⛔ 不是 `len(infolist())`）与下面那个
    循环的跳过判据 —— 两处**必须**是同一个函数，否则改了跳过规则就会让
    "数出来的条数"与"真正处理的条数"静默分叉，而两边各自看都自洽。

    ⚠️ 符号链接**不在**这里（它走 `_is_symlink` 单独报错）⇒ 它**照旧计数**：
    它是一条真要读进来的 zip 条目，只是读了之后会被拒。
    """
    raw = info.filename
    if info.is_dir() or raw.endswith("/"):
        return True
    return raw.startswith(_SKIP_PREFIX) or PurePosixPath(raw).name in _SKIP_BASENAMES


#: 「一次报全」时，**同一类**问题最多逐条列几个例子（其余只报条数）。
#: ⚠️ 有它是因为**真事**：一个仓库 zipball 里有 245 个 `.ts`，逐条列是整整一屏噪音，
#: 而用户要的是"哪一类、多少条、剔掉就行"。
_MAX_SAMPLES = 6


def _collect(problems: list[tuple[str, str | None]], head: str, detail: str | None = None) -> None:
    """记一条问题。`head` = 那类问题的**人话标题**（同类会合并成一行），
    `detail` = 逐条那一截（`None` = 这条本身就完整、不会重复出现）。"""
    problems.append((head, detail))


def _raise_problems(problems: list[tuple[str, str | None]]) -> None:
    """把这一遍收集到的**全部**问题**一次**报出去。没有问题时直接返回。

    🔴 **为什么必须一次报全**（这是本函数存在的全部理由）：`read_pack` 的判据是
    **逐条目**的，而真实包里"不收的东西"是**成批**出现的 —— 实测一个 377 条目的包
    里有 245 个 `.ts`。首错即抛的后果是用户「改一个、传一次、再被拒下一个」，
    **245 轮**，而每一轮报的都是同一类。那不是安全，是白折腾。
    ⚠️ 反过来也要守住：**判据一条都没放松**，只是把"什么时候说"从"第一条就喊停"
    改成"数完一起说"。收进来的条目仍然一个都不落盘（两遍法没变，见模块抬头）。

    ⚠️ 合并的单位是 `head`。同一 `head` 逐条列到 `_MAX_SAMPLES` 为止，其余只报条数。
    """
    if not problems:
        return
    groups: dict[str, list[str | None]] = {}
    for head, detail in problems:
        groups.setdefault(head, []).append(detail)
    # ⚠️ 这里**必须**带括号：列表字面量里的隐式拼接正是 `ISC004` 要挡的形状 ——
    # 少一个逗号就会静默拼成一句话，而 `ISC004` 就是"这到底是有意拼接还是漏了逗号"
    # 的提醒。括号让意图显式。
    lines = [(f"技能包过不了校验：共 {len(problems)} 处问题"
              "（**一次全列在这里**，改完这些一起再传）。")]
    for head, details in groups.items():
        if len(details) == 1:
            only = details[0]
            lines.append(f"· {head}" if only is None else f"· {head}：{only}")
            continue
        shown = "、".join(d for d in details[:_MAX_SAMPLES] if d is not None)
        more = (f"…（另有 {len(details) - _MAX_SAMPLES} 条同类）"
                if len(details) > _MAX_SAMPLES else "")
        lines.append(f"· {head}：共 {len(details)} 条 —— {shown}{more}")
    raise SkillPackError("\n".join(lines))


def _check_name(name: str) -> str | None:
    """校验条目名。**返回问题标题**（`None` = 通过）—— ⛔ 不再自己抛。

    🔴 2026-10-05：从"抛"改成"回吐"就是为了上面那个「一次报全」——
    自己抛的话，第一条坏名字就把后面那 244 条全盖住了。
    ⚠️ 名字本身**原样继续用**（下面所有判据都要求它已经是规范形）。
    """
    if not name or len(name) > MAX_NAME_LEN:
        return f"包内条目名不合法（空或超过 {MAX_NAME_LEN} 字符）"
    if "\x00" in name or "\\" in name:
        return "包内条目名含非法字符"
    if name.startswith("/"):
        return "包内条目是绝对路径"
    # 🔴 判据是**规范化后是否还等于自己**。`PurePosixPath` 会把 `a//b` / `./a`
    # 折叠掉 —— 于是"我们验的那个名字"与"最后写盘的那个名字"不是同一个串，
    # 而这是所有穿越闸门的共同前提。⛔ 别改成"先规范化再用"：那等于把
    # `sub/../x` 洗白成 `x` 再放行，而真正的判据应当是**含 `..` 就拒**。
    p = PurePosixPath(name)
    if str(p) != name or p.is_absolute() or ".." in p.parts or not p.parts:
        return "包内条目路径不合法（未规范化 / 含 `..`）"
    return None


def _check_suffix(name: str) -> str | None:
    """同上：返回问题标题，⛔ 不抛。白名单原文写进标题 —— 它要出现在**合并后**的
    那一行里，否则用户只看到"类型不在白名单里"却不知道白名单是什么。"""
    suffix = PurePosixPath(name).suffix.lower()
    if not suffix:
        return "包内条目没有后缀，不收"
    if suffix not in ALLOWED_SUFFIXES:
        return f"包内条目的类型不在白名单里（允许 {sorted(ALLOWED_SUFFIXES)}）"
    return None


def read_pack(content: bytes) -> list[Entry]:
    """第一遍：**整包校验**并把条目读进内存。⛔ 一个字节都不落盘。

    抛 `SkillPackError`（人话，由路由翻成 400）。返回的条目**不含**目录条目、
    不含 macOS 噪音，且已按 `SKILL_FILE` 存在与否验过。

    🆕 2026-10-05 **「一次报全」**：逐条目那一批问题**收集完再抛**（`_raise_problems`），
    ⛔ 不再是首错即抛。⚠️ 只有"整包级"的四道（空 / 过大 / 不是 zip / 条目过多）
    仍然是当场抛 —— 那四种情况下**根本没有一份可枚举的条目清单**，收集无从谈起。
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
        # 🔴 分母是 `_skipped()` 之后剩下的（理由见那个函数与 `MAX_ENTRIES` 的注释）：
        # `len(infos)` 会把目录条目算进去，而 GitHub 的 `-main.zip` 里三成是目录。
        n_entries = sum(1 for i in infos if not _skipped(i))
        if n_entries > MAX_ENTRIES:
            _reject(f"包内条目过多：上限 {MAX_ENTRIES}，当前 {n_entries}")

        entries: list[Entry] = []
        seen: set[str] = set()
        problems: list[tuple[str, str | None]] = []
        total = 0
        # 🔴 解压总量一旦超了就把**后面的条目全部停读**（`continue`）。
        # 不停的话，"收集"这个动作本身会把内存吃到失控 —— 那正是总量闸门在挡的事。
        # ⚠️ 停读之后只跳过**判据**，循环继续 ⇒ 名字/后缀那两类问题照样报得全。
        stop_reading = False
        for info in infos:
            raw = info.filename
            # 目录条目（`zip -r` 造的包一律带 `dir/`）跳过。写下去会先在盘上造一个
            # **同名文件**，后面真正的 `dir/x.md` 再 mkdir 就撞上它 —— 同
            # `admin/routes.py:600` 那条注释，那张脸的终局是 500 且已写一半。
            # 目录条目与 macOS 噪音（判据与上面那个 `n_entries` **同一个函数**）。
            if _skipped(info):
                continue
            if _is_symlink(info):
                # 🔴 必须在**读之前**挡：链接条目的"内容"是目标路径，读出来是
                # 一个指向 `/etc/passwd` 的字符串，写下去就是那个链接。
                _collect(problems, "包里含符号链接，不收", repr(raw))
                continue
            problem = _check_name(raw)
            if problem is None:
                # ⚠️ 名字不合法就不再查后缀：那个名字连"是什么类型"都还没确定，
                # 一次报两条只会让同一行重复出现。
                problem = _check_suffix(raw)
            if problem is not None:
                _collect(problems, problem, repr(raw))
                continue
            name = raw
            if name in seen:
                _collect(problems, "包内条目重名（同名会静默后写覆盖先写）", repr(name))
                continue
            if stop_reading:
                continue
            seen.add(name)

            # 🔴 **按剩余额度读**（`remaining + 1`）而不是读完再判：判之前
            # 那个 5GB 的条目已经在内存里了。⛔ 也**不信** `info.file_size`
            # —— 头可以撒谎，判据只能是实际读出来的字节数。
            remaining = MAX_TOTAL_UNCOMPRESSED - total
            data = zf.open(info).read(remaining + 1)
            if len(data) > remaining:
                _collect(problems, "包解压后总量过大",
                         f"上限 {MAX_TOTAL_UNCOMPRESSED // 1024 // 1024}MB，"
                         f"在 {name!r} 处超出")
                stop_reading = True
                continue
            if len(data) > MAX_ENTRY_BYTES:
                # ⚠️ 这一条**不计入 `total`**：它不会落盘 ⇒ 不该占别人的额度。
                # （首错即抛的年代没有这个问题 —— 反正整包都废了。）
                _collect(problems, "单个文件过大",
                         f"上限 {MAX_ENTRY_BYTES // 1024}KB，{name!r} "
                         f"有 {len(data) // 1024}KB")
                continue
            if (len(content) > 1024
                    and len(data) > len(content) * MAX_DECOMPRESSION_RATIO):
                _collect(problems, "解压比异常（疑似 ZIP 炸弹）",
                         f"{name!r}（{len(data)} vs {len(content)}）")
                continue
            if any(data.startswith(m) for m in _ZIP_MAGIC):
                # 🔴 白名单按**后缀**判，而这是个改过名的 zip ⇒ 后缀那条挡不住。
                # 放进去等于把上面**全部**闸门绕开（外层小、内层是炸弹）。
                _collect(problems, "包内不允许嵌套 zip", repr(name))
                continue

            total += len(data)
            entries.append(Entry(name=name, data=data))

    # 🆕 2026-10-05：**整包只套一层文件夹**也算数（`strip_single_root`）。
    # 这是最常见的形状 —— macOS 右键「压缩 文件夹」、GitHub 下 zip 全是它 ——
    # 一律拒掉等于把正常路径堵死。⚠️ 判据仍然严：**无歧义才认**，
    # 两个顶层目录 / 根上混着文件 ⇒ 照旧拒。
    if not any(e.name == SKILL_FILE for e in entries) and strip_single_root(entries)[1] is None:
        # ⚠️ 这一条也**收进 `problems`**，不是当场抛：一个包里"缺 SKILL.md"和
        # "有 20 个不收的文件"经常同时成立，只报前面那条会让用户改完再撞一次。
        _collect(problems, f"包里没有 {SKILL_FILE}（它要么在包根，要么整包只套一层"
                           f"文件夹、就在那一层 —— 现在两样都不是）")
    _raise_problems(problems)
    return entries


def strip_single_root(entries: list[Entry]) -> tuple[list[Entry], str | None]:
    """剥掉「整包只套了一层文件夹」的那一层。返回 `(条目, 那个文件夹名 / None)`。

    🔴 **只在无歧义时剥**，四条同时成立才行：所有条目都在**同一个**顶层目录下 ·
    根上**没有**直接躺着的条目 · 那一层的**正下方**就是 `SKILL.md` ·
    （剥完自然还剩 `SKILL.md`）。差一条就原样返回，由调用方按老口径报错。

    ⚠️ **必须在 `install` 的最前面调用一次、此后一路用剥后的条目**：
    `extract` 按名字写盘、`content_digest(entries)` 又要与盘上的 `dir_digest(dest)`
    比 —— 三者看的必须是**同一套名字**，否则一次一字未改的重装会被判成
    "内容不一样"（V2 闸误杀），而那是这条链上最难查的一类假红。
    """
    tops = {PurePosixPath(e.name).parts[0] for e in entries}
    if len(tops) != 1:
        return entries, None
    top = tops.pop()
    # 根上直接躺着条目（`parts == (name,)`）⇒ 这不是"包裹"，是"文件与文件夹混排"
    if any(len(PurePosixPath(e.name).parts) == 1 for e in entries):
        return entries, None
    if f"{top}/{SKILL_FILE}" not in {e.name for e in entries}:
        return entries, None
    cut = len(top) + 1
    return [Entry(name=e.name[cut:], data=e.data) for e in entries], top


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
