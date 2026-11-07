"""智能调度**会话附件**的落盘与落库 —— 设计稿 `docs/archive/agent-attachment-design.md` §5 / §6。

## 这一层只做三件事

`store(...)` 落盘+落表 · `load(...)` 读回 · 删除（三条生命周期入口）·
`classify(...)` 解析并判定档位（复用 `utils/doc_parser`，发生在**上传那一步**）。
**拼块**（`_wrap_untrusted`，与 `_memory_block` 同形）是 B 期的活，⛔ 不在本模块里
—— 本模块的形状是"纯数据进、纯数据出"，便于单测。

🔴 **解析为什么在 A 期就落在这里**（设计稿 §14 那张表把它排在 B 期）：`status` 的语义是
「非 `ready` 即 `failed`」（见 `models/agent_attachment.py`），而 `kind` / `text_chars`
也都是解析的产物 ⇒ 没有解析，上传端点就只能落一行**三个字段全空**的记录，而
"这份文件解析失败了"这件事**没法表达** —— §10.2 明确要求它必须被用户看见。
所以端点与解析**同批**落地，B 期剩下的只是"拼块 + 注入"。

## 🔴 目录：`data/{tenant_id}/agent_attach/{conversation_id}/`

```
{id}.{ext}          ← 上传的**原字节**（下载回原样 / 图片的 content block）
{id}.parsed.txt     ← `classify` 的**解析产物**（B 期全量注入 / C 期建索引的输入）
```

🔴 **解析产物落旁挂文件，⛔ 不落 DB 列**：表的定位是"只存元数据"，
而"每轮重新解析一遍"是那种上线后才发现的成本（一个扫描件 PDF 每问一次跑一次 OCR）。
⚠️ 两个名字**永不互撞**：`ext` 一律来自白名单，而 `parsed` 不在白名单里；且旁挂文件的
stem 是 `{id}.parsed` 而不是 `{id}`。⚠️ 旁挂文件**只有解析成功的才有**（图片与解析失败
的都没有文本可存），所以它**不是**"每个附件都有两个文件"。

⛔⛔ **绝不落 `data/{tenant_id}/files/`**：`background.py::run_file_cleanup` 每天扫那个
目录，`st_mtime < now-7d` 就**无差别 `unlink()`**，不判来源、日志只报「删除 N 个过期
文件」。落了就是"用户三个月后翻记录发现文件没了"，而且**没有任何红灯**
（同一个坑在 `crawl_attach_ttl_days` 那一带已经踩过一次）。
⇒ 单独一个子目录是本模块存在的**第一理由**，比任何一条注释都硬。

🔴 **`filename` 绝不参与路径**（见 `models/agent_attachment.py`）：用户上传的名字可以
含 `../`、中文、空格、NUL。磁盘名一律用**服务端生成的 id**，`filename` 只用于展示与
`_wrap_untrusted` 的 `source=`。

## 🔴 三条生命周期，三个入口，**缺一条都不会响**

| 入口 | 调用方 | 范围 |
|---|---|---|
| 删对话 | `conversation_store.delete()`（事务**之后**） | 一条会话 |
| 空间注销 | `tenant_store` 的注销级联（`tenants` 行 commit **之后**） | 整个空间 |
| TTL | `agent/retention.py::cleanup_tenant`（会话行删掉**之后**） | 超期会话那几条 |

🔴 **删对话与 TTL 都是"随对话删除"，但走的是两个调用点** —— 这正是"入口不止一个"
那条纪律的现场：`conversation_store.delete()` 是用户动作，`retention` 是后台动作，
它**绕过 store 直接 `DELETE FROM agent_conversations`** ⇒ 只挂 store 必然漏掉 TTL 那条。

🔴 **三个入口一律"先表、后文件"**（§6.2 第 3 条的同一条推理）：表删了文件还在
= 纯磁盘垃圾（无用户可见故障）；文件删了表还在 = 界面上那份文件**显示"已就绪"、
下载 404**。⚠️ 与记忆那条「先表后集合」是**同一条推理、不同的两样东西**。

🔴 **三个入口一律绝不外抛**（本仓后台动作的通用纪律）：对话/空间**已经删成功**了，
为一次清理失败抛出去 ⇒ 界面报失败而东西其实没了。

## ⚠️ 如实记一笔：不做的两件事

1. **孤儿行不在清理面内**。三条入口各自失败时（都会记 warning）会留下"表在、文件在、
   对话没了"的残留行，⛔ 本模块**没有**「扫 orphans」的函数。代价：磁盘上留垃圾。
   ⇒ 真要补，判据必须是「`created_at` 超期 **且** `conversation_id` 已不在
   `agent_conversations` 里」—— ⚠️ **⛔ 别只按 `created_at` 扫**：那会把一条**还活着**
   的长会话的旧附件删掉，表现成"模型突然看不见三周前那份文件了"，而没有任何红灯。
2. **失败附件的字节照样落盘**（`status=failed`）。理由：那正是用户想自己下载回来看的那份
   —— 丢字节等于"解析失败"直接变成"文件白传了"。
"""

from __future__ import annotations

import logging
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import settings
from ..models.agent_attachment import (
    KIND_CHUNKED,
    KIND_FULL,
    KIND_IMAGE,
    STATUS_FAILED,
    STATUS_READY,
    AgentAttachment,
)

# 🔴 解析复用 `utils/doc_parser`（设计稿 §2.1：⛔ 不新写解析器）。
# `agent/` 的 AST 白名单放行 `utils`（`tests/test_agent_tools.py::_ALLOWED_OCTOEVER`），
# 且 `doc_parser` 自己**一个 `octoever.*` 都不 import**（重依赖全是函数内懒加载）
# ⇒ 既过红线也不成环。
from ..utils.doc_parser import _parse_content
# 🆕 2026-11-07：xlsx 的**结构级**写回（只补丁 `sheetN.xml`，见 `replace_cell`）。
# ⚠️ 它只依赖 zipfile / re / xml.sax（全是标准库），不给 `agent/` 添新依赖。
from ..utils.xlsx_patch import XlsxPatchError, patch_cell

logger = logging.getLogger(__name__)

#: `data/{tenant_id}/` 下的子目录名。🔴 与 `files` / `backfill_failed.json` **平级且不同名**
#: —— 见模块 docstring 第一条。
SUBDIR = "agent_attach"

# ── 后缀白名单（§2.2）与两个限额（§3）──────────────────────────────

#: 文本类后缀。⚠️ 四组分开写，因为**三类的注入形式不同**（§2 那张表），
#: 而"是不是图片"这个判断是上传端点唯一需要从后缀上知道的组。
TEXT_EXTS: frozenset[str] = frozenset({"csv", "md", "txt"})
TABLE_EXTS: frozenset[str] = frozenset({"xls", "xlsx"})
#: 文档类后缀。
#: ⚠️ `pptx` 是 2026-10-06 补的，起因是导出工具 `file_export` **能产出 `.pptx`**
#: —— 它产出的文件必须能被重新上传解析回来（导出→上传→问答这条回路要闭合）。
#: 补它时**连带补了 `doc_parser._parse_pptx`**：`doc_parser` 原先没有 pptx 分支，
#: `.pptx` 会掉进末尾的 utf-8 兜底，把 zip 二进制解成乱码而 `status` 照样 `ready`。
DOC_EXTS: frozenset[str] = frozenset({"doc", "docx", "pdf", "pptx"})
#: 🔴 图片是**第三类**：既不解析成文本、也不分片检索（§2）。
IMAGE_EXTS: frozenset[str] = frozenset({"gif", "jpeg", "jpg", "png", "webp"})

#: 🔴 **封闭集合**，⛔ 不是"`doc_parser` 认什么就放什么"（§2.2）：能被解析 = 能被喂进
#: 上下文 = 能被注入。⚠️ `doc_parser` 还认 `bmp`/`tiff`，这里**刻意不收** ——
#: 白名单的判据是"我们要不要"，不是"解析器会不会"。⚠️ `zip` 不在（解压有独立的
#: 炸弹风险面，二期；§2.2 末段）。
ALLOWED_EXTS: frozenset[str] = TEXT_EXTS | TABLE_EXTS | DOC_EXTS | IMAGE_EXTS

#: 🆕 2026-11-07 **允许页内就地改写**的后缀（「文件」屏右栏的编辑器）。
#:
#: 🔴 判据只有一条：**解析产物就是原文**。`doc_parser._parse_content` 对 `md` / `txt`
#: 走的是 `raw.decode("utf-8", errors="replace")` ⇒ 拿 `.parsed.txt` 当编辑源、
#: 写完再按同一规则重算，是**无损往返**。
#:
#: ⛔ `csv` 不在里面，而且这不是"先不做"：`_parse_csv` **只取前 51 行**，
#: 拿预览当编辑源保存会把第 52 行以后**静默删掉**（文件还在、大小变了、没有任何报错）。
#: ⛔ docx / xlsx / pdf / pptx 更不在：它们的解析产物是有损提取（版式、图表、
#: 单元格结构全丢了），写回去等于用一段文字**覆盖掉**用户的原文件。
#: 这几类要"直接改"必须走结构级写回（改 `document.xml` / `sheetN.xml` 的具体节点），
#: 是另一条路，⛔ 别从这里抄近道。
REWRITABLE_EXTS: frozenset[str] = frozenset({"md", "txt"})

#: 🆕 2026-11-07 **允许单元格级就地写回**的后缀（「文件」屏的表格编辑器）。
#:
#: 🔴 判据是「**能只改一个节点、其余字节不动**」，与 `REWRITABLE_EXTS` 那条
#: 「解析产物就是原文」是**两把不同的尺子**：
#: · `.md` / `.txt` —— 解析产物就是原文 ⇒ 整份覆盖是对的；
#: · `.xlsx` —— 解析产物有损 ⇒ **绝不能**整份覆盖，只能补丁 `sheetN.xml`
#:   （`utils/xlsx_patch.py` 只碰那一个 `<c>` 节点，图表 / 图片 / 条件格式原样照抄）。
#: ⛔ `.xls`（97-2003）不在：它是 OLE2 复合文档，不是 zip，补丁那一套根本用不上 ——
#: 而"先转成 xlsx 再改"会**改掉格式**，那是另一件事，别混进来。
#: ⛔ `.csv` 也不在：它没有"单元格"这回事，且解析只留前 51 行（同上面那段的理由）。
CELL_EXTS: frozenset[str] = frozenset({"xlsx"})

#: 首次就地改写时留下的**原件快照**后缀：`{id}.orig.{ext}`。
#: 🔴 这是覆盖写唯一的人工回退路径（覆盖不可逆）。⚠️ 只在**第一次**编辑时写，
#: 之后不再覆盖 —— 否则"原始版本"会随着第二次、第三次编辑一路漂走，
#: 而用户以为它还停在最初那一份。
ORIG_SUFFIX = ".orig"

#: 小/大文本的分界（§3）。🔴 单位是**解析后的字符数**，⛔ 不是上传字节 ——
#: 一个 2MB 的扫描件 PDF 可能只解析出 3000 字，而 200KB 的纯文本有 15 万字。
SMALL_TEXT_CHARS = 8000

#: 🆕 **单轮注入的总字符额度**（§11 定稿值 6000）。
#:
#: 🔴 **为什么必须自己定一个**：附件进的是**消息区**，而消息区才是上下文爆炸的主力
#: （工具块只占上限的 10.1%）。而既有那道 48000 的闸门只丢**最老一条工具结果** ——
#: 附件**不是工具结果** ⇒ 它既不被那道闸门保护、也不会被它丢掉。
#:
#: 🔴 **取前 k 的顺序必须是稳定的**（这里 = `load()` 的上传先后）。
#: ⛔ 别按相关度逐轮实时排序：那样这段文本**每问一次就换一次**，而它落在
#: system 段 ⇒ 前缀缓存整块作废（`prompt-cache-prefix-order`：改动越靠前越贵）。
#: ⚠️ 额度用满后**没进去的那几份必须被说出来** —— 静默丢掉的表现是
#: 「我明明传了那份文件」，而模型会一口咬定用户没传。
INJECT_MAX_CHARS = 6000

#: 单文件上限（§3，与技能包一致）。⚠️ §3 的原话：**最硬的墙是后缀白名单，不是体积**。
MAX_FILE_BYTES = 20 * 1024 * 1024

#: 单批文件数（§3，用户 2026-10-06 定 10）。
#: ⚠️ **刻意不复用 `settings.upload_max_batch`**（那是知识库的 20，`routes_kb.py:488`）：
#: 两个入口是两套额度，借用会让"定了 10"变成"实际跟着知识库的设置走"，而且以后改知识库
#: 的配置会**静默**改掉这里的额度。
MAX_BATCH_FILES = 10

#: 解析产物的旁挂后缀。见模块 docstring 的目录段。
PARSED_SUFFIX = ".parsed.txt"
#: 🆕 2026-11-07 Office 转 PDF 的**缓存**后缀（见 `render_pdf_path_of`）。
#: 🔴 它与 `PARSED_SUFFIX` 同族：都是**派生件**，删附件时必须一起删 —— 否则
#: 用户删掉一份敏感 pptx，而转换出来的 pdf 还躺在盘上（同 2026-10 那次
#: "行删了、`.parsed.txt` 还在"的事故，`delete()` 里那段注释就是它）。
RENDER_SUFFIX = ".render.pdf"

#: 预览面（「文件」屏右栏）单次回吐的**解析产物**上限（字符数）。
#: ⚠️ 它与 `INJECT_MAX_CHARS` **不是一个口径**、⛔ 别合并：那个是"这一轮喂模型多少字"
#: （成本），这个是"给人看多少字"（一份 20MB 的 PDF 文字层可以上百万字，
#: 一次 JSON 塞回去又慢又白占内存）。合并的代价是改其中一个的理由静默改掉另一个。
#: 🔴 超限必须**如实说**（`truncated` + 总字数），⛔ 不静默截断 —— 而"导出物"恰恰
#: 经常很长：用户看着一段完整的话，不会知道后面还有一半。
PREVIEW_MAX_CHARS = 200_000

#: `doc_parser` 里**不抛异常、而是返回一个带方括号的失败标记串**的那几条路径
#: （今天只有 `_parse_xlsx`，`utils/doc_parser.py:168`）。
#: 🔴 **必须显式认出来**：标记串**非空**，不认它就会把"解析失败的表格"落成
#: `status=ready` —— 界面上显示"已就绪"，B 期还会把那几行报错文字当成**文件内容**
#: 喂给模型。⚠️ 它是一条**跨模块的字符串契约**，所以有一条用例直接喂坏 xlsx 进来钉住
#: 它（标记串一改，那条用例就红，而不是静默退回"已就绪"）。
_PARSE_FAIL_PREFIXES = ("[XLSX 解析失败",)

#: 解析失败的两句人话（`error` 列会进界面 tooltip，`String(255)`）。
_FAIL_PARSE = "解析失败：文件内容读不出来（文件可能已损坏，或服务器缺少对应的解析依赖）"
_FAIL_EMPTY = "没有解析出可用的文字（可能是扫描件、图片型 PDF 或空文件）"


# ── 路径 ─────────────────────────────────────────────────────────────

def _path_safe(seg: str) -> bool:
    """这一段能不能安全地当路径成分。

    🔴 **刻意宽松**（只挡穿越，不做白名单）：`tenant_id` 是用户可自定义的短串，
    本仓既有代码（`background.py:108`）已经把它直接拼进路径了 ⇒ 这里再上一道白名单，
    只会让"某些空间莫名其妙存不了附件"，而**不报错**。挡死 `/`、`\\`、`\\0` 之后，
    唯一剩下的穿越形状就是整段等于 `.` 或 `..`，单独判掉即可。
    """
    if not seg or seg in (".", ".."):
        return False
    return not any(ch in seg for ch in ("/", "\\", "\0"))


def _conversation_dir(tenant_id: str, conversation_id: str) -> Path | None:
    """`data/{tenant}/agent_attach/{conv}/`。⚠️ 返回路径**不保证存在**（调用方自己判）。"""
    if not (_path_safe(tenant_id) and _path_safe(conversation_id)):
        return None
    return Path(settings.project_root) / "data" / tenant_id / SUBDIR / conversation_id


def shared_path(tenant_id: str, conversation_id: str, attachment_id: str,
                ext: str) -> Path | None:
    """`data/{tenant}/agent_attach/{conv}/{id}.{ext}` —— **不需要用户作用域**的那一版。

    只给**匿名文件分享**用：分享链接的凭证是 sid（128bit hex），打开链接的人没有
    username，也就没法构造 `AgentAttachmentStore`。⚠️ 它**不判文件存在**（调用方判），
    也**不判归属** —— 归属由分享记录本身决定（要分享一份文件必须先经过
    `store.find()` 那条作用域校验）。

    🔴 路径拼法与 `AgentAttachmentStore.path_of` **必须是同一份实现**（这里就是那一份，
    `path_of` 直接委托过来）：两处各拼一次的话，将来目录规则一改，就是"下载得到、
    分享链接 404"，而两边看着都对。
    """
    conv_dir = _conversation_dir(tenant_id, conversation_id)
    if conv_dir is None or not _path_safe(attachment_id):
        return None
    if ext and not _path_safe(ext):
        return None
    return conv_dir / (f"{attachment_id}.{ext}" if ext else attachment_id)


def shared_text_path(tenant_id: str, conversation_id: str,
                     attachment_id: str) -> Path | None:
    """`{id}.parsed.txt` 的匿名版（同 `shared_path` 的理由）。

    🆕 2026-11-07 用户问「分享出去的文件都支持预览」—— Office / 表格这类**原字节
    浏览器读不了**的文件，能给它看的只有 `classify()` 当时抠出来的这份全文。
    ⚠️ **不判存在**：图片与解析失败的附件本来就没有它，调用方必须自己 `exists()`
    （把它当"一定在"，就把"这份没文本"谎报成"文件丢了"）。
    """
    conv_dir = _conversation_dir(tenant_id, conversation_id)
    if conv_dir is None or not _path_safe(attachment_id):
        return None
    return conv_dir / f"{attachment_id}{PARSED_SUFFIX}"


def shared_render_path(tenant_id: str, conversation_id: str,
                       attachment_id: str) -> Path | None:
    """`{id}.render.pdf` 的匿名版（同 `shared_path` 的理由）。

    🔴 它只是**缓存**：不存在时由分享读面现转一次（`office_render.ensure_pdf`），
    转不出来就说转不出来 —— ⛔ 别把"没有缓存"当成"没有预览"。
    """
    conv_dir = _conversation_dir(tenant_id, conversation_id)
    if conv_dir is None or not _path_safe(attachment_id):
        return None
    return conv_dir / f"{attachment_id}{RENDER_SUFFIX}"


def _tenant_dir(tenant_id: str) -> Path | None:
    """`data/{tenant}/agent_attach/`（⛔ 不是 `data/{tenant}/` —— 同级的 `files` 不归我们）。"""
    if not _path_safe(tenant_id):
        return None
    return Path(settings.project_root) / "data" / tenant_id / SUBDIR


def _count_files(d: Path) -> int:
    """`rmtree` 之前数一下 —— 只为了日志和用例能说"删了几个文件"。"""
    try:
        return sum(1 for p in d.rglob("*") if p.is_file())
    except OSError:
        return 0


def _unlink_quietly(paths: list[Path]) -> None:
    """尽力回收刚写的文件。⚠️ 失败只记 warning —— 残留文件是**纯磁盘垃圾**
    （无用户可见故障），为它抛出去反而会把"落表失败"这场事故变成两场。"""
    for p in paths:
        try:
            p.unlink(missing_ok=True)
        except OSError as e:
            logger.warning("📎 回收文件失败（残留垃圾，无用户可见故障）: %s", e)


# ── 后缀与解析（§2.1 / §2.2 / §3）────────────────────────────────────

def _row_dict(r) -> dict:
    """ORM 行 → 读侧 dict。🔴 **这个形状只有这一处定义**（`load` / `find` 共用）：
    各写一份的话，将来加一列只会加到其中一条路径上，另一条**静默少一个键**
    —— 前端拿到 `undefined` 渲染成空白，且没有任何报错。

    ⚠️ 返回 dict 而**不是 ORM 行**：session 关掉之后 ORM 实例是 detached 的，
    调用方碰一下属性就炸（`DetachedInstanceError`）—— 那是个只在生产才出现的形状。
    """
    return {
        "id": r.id,
        "filename": r.filename or "",
        "ext": r.ext or "",
        "size_bytes": int(r.size_bytes or 0),
        "text_chars": int(r.text_chars or 0),
        "kind": r.kind or "",
        "status": r.status or "",
        "error": r.error or "",
        # 🆕 2026-10-07「卸下」：`None` = 挂在这条对话上；非空 = 用户把它从输入框上方撤下来了。
        # 🔴 **原样下发时间戳，⛔ 不在这儿折算成 `bool`**：三个读面都要它，且各自要的形状不同 ——
        #   「文件」屏要知道"这一份在该对话里是卸下的"（逐行标记）；
        #   附件条要知道"现在挂着的有哪些"（`load()` 已经滤过了，拿到的一律是 `None`）；
        #   注入面要拿**卸下的 id 列表**去保住它们在向量库里的片（见 `detached_ids()`）——
        #   布尔在这里就丢了"哪些 id"这一半信息。
        # ⚠️ 也是同 `_ATT_DETACHED_DDL` 那条"本列没有未知档"：折成布尔之后
        #   "从没卸过"与"卸了、但时间读不出来"又变成同一个值了。
        # ⚠️ 前端经 JSON 拿到的是 **ISO 字符串或 `null`** ⇒ 判据写 `!!r.detached_at`，
        #   ⛔ 别写 `=== true`。
        "detached_at": r.detached_at,
        "created_at": r.created_at,
        # 🆕 2026-11-07：页内编辑的**乐观锁**（保存时带上进入编辑态那一刻的值，
        # 对不上就是"这份在别处被改过"）。⚠️ `detach` / `remount` 刻意 ⛔ 不 bump 它
        # （见 `detach` 的 docstring），所以拿它当"最后一次内容写入"是**准确**的。
        "updated_at": r.updated_at,
    }


def _write_row_dict(r) -> dict:
    """页内编辑**写回**时的返回形状 = 列表行的形状（`_row_dict` + `conversation_id`）。

    🔴🔴 少这一个键的后果**实测踩过**（2026-11-07）：「文件」屏拿到这个返回值就
    **顶替列表里那一行**（`rows.splice(i, 1, next)`），而右栏之后每一次取数都要
    `t.conversation_id` —— 它变成 `undefined` 后拼出来的 URL 是
    `/attachments/undefined/<id>` ⇒ 404「会话不存在」，右栏说「读不到这份文件的内容」。
    文件本身一个字节都没坏，看起来却像刚保存就把文件弄丢了。

    ⚠️ `_row_dict` 里**刻意没有** `conversation_id`（它是会话级读路径的形状，
    `load` / `find` 已经知道会话了）。要补就得在**两条**写回路径上补，
    ⛔ 别只在 `.xlsx` 那条加 —— 另一个是 `.md` / `.txt`，同一个坑。
    （`list_for_user` 末尾那处 `{**_row_dict(r), "conversation_id": ...}` 是同一条理由，
    那两个调用点将来如果能并，就该并进这里。）
    """
    return {**_row_dict(r), "conversation_id": r.conversation_id}


def ext_of(filename: str) -> str:
    """文件名的后缀（小写、不含点）；没有 `.` 返回空串。

    🔴 **必须与 `utils/doc_parser._parse_content:76` 用同一条规则**（`rsplit(".", 1)[-1]
    .lower()`）：两边一旦分叉，白名单放行的那个 `ext` 就不是解析器实际拿去分发的那个
    `ext` —— 表现是"某个后缀上传成功、解析出来却是 utf-8 兜底的一堆乱码"，
    而**没有任何红灯**。所以这里连"没有 `.` ⇒ 空串"这个边界都逐字照抄。
    """
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def _fail_sentence(e: BaseException) -> str:
    """异常 → 给用户看的一句话。⚠️ `error` 列是 `String(255)` 且会进界面 tooltip。"""
    # 压成一行：`doc_parser` 的 docx 那条报错是**多行安装说明**（`doc_parser.py:264`）。
    msg = " ".join(str(e).split())
    return f"解析失败：{msg or type(e).__name__}"


def _failed(error: str) -> dict[str, Any]:
    """一格失败结果。⚠️ `kind` 留空 = "判不出来"（读侧按未知渲染）、`text` 留空
    ⇒ 不写旁挂文件；但**原字节照样落盘**（用户在文件板块里还能把它下载回来看，
    见模块 docstring 末尾那条"不做的第二件事"）。"""
    return {"kind": "", "text_chars": 0, "text": "",
            "status": STATUS_FAILED, "error": error[:255]}


def classify(filename: str, raw: bytes) -> dict[str, Any]:
    """解析一份上传的字节 → **可直接 `store(**...)` 的五个字段**。

    🔴 **判定发生在这一步 = 上传那一步**（§2 末句）：小/大是**文件的属性**，不是问题的
    属性 ⇒ ⛔ 不是每轮现算。而且 `chunked` 那一档将来要建索引，那是上传时的一次性工作。

    🔴 **总函数、绝不外抛**：空字节、损坏文件、不在白名单的后缀，一律返回一个能落库的
    字典 —— 调用方只要看 `status`。

    ⚠️ **白名单在这里判第二遍**（第一遍在上传端点，为了**先拒后读**：别把 20MB 读进
    内存再拒）。两处都要：少了这一处，本函数就成了"谁来调都放行"；端点那一处只为省 IO。
    ⛔ 别把两处合并成一处（合并后要么丢内存保护，要么丢"谁也绕不过"）。

    ⚠️ 返回的 dict 键集与 `store` 的形参**逐字对应**（`kind` / `text_chars` / `text` /
    `status` / `error`）—— 多一个键会在调用点 `TypeError`，少一个会用默认值**静默**顶上，
    所以有一条用例钉住键集。
    """
    ext = ext_of(filename)
    if ext not in ALLOWED_EXTS:
        # 防御路径：上传端点会先拒掉，真走到这里说明有调用方**绕过了端点**。
        return _failed(f"不支持的文件类型：{('.' + ext) if ext else '（没有后缀）'}")
    if ext in IMAGE_EXTS:
        # 🔴 图片**不解析**（§2 第三类）：进上下文的是**原图**的 content block，
        # 不是 OCR 出来的文本 —— OCR 会把一张图退化成"一堆认错的字"。
        return {"kind": KIND_IMAGE, "text_chars": 0, "text": "",
                "status": STATUS_READY, "error": ""}

    try:
        text = _parse_content(filename, raw)
    except Exception as e:  # noqa: BLE001 —— 解析器抛什么的都有（ImportError / RuntimeError / zipfile.BadZipFile ...）
        logger.warning("📎 附件解析失败（%s）: %s", filename, e)
        return _failed(_fail_sentence(e))

    text = (text or "").strip()
    if not text:
        # 空文本**不算 ready**：读出来是空的，B 期注入也只会注入一段空白，
        # 而界面会显示"已就绪" —— 又一个"看起来成功了其实什么都没拿到"。
        logger.info("📎 附件解析出空文本（%s）", filename)
        return _failed(_FAIL_EMPTY)
    if text.startswith(_PARSE_FAIL_PREFIXES):
        # ⚠️ 见 `_PARSE_FAIL_PREFIXES`：`_parse_xlsx` 是"不抛异常、返回标记串"的形状。
        logger.info("📎 附件解析返回失败标记（%s）", filename)
        return _failed(_FAIL_PARSE)

    return {
        "kind": KIND_FULL if len(text) <= SMALL_TEXT_CHARS else KIND_CHUNKED,
        "text_chars": len(text),
        "text": text,
        "status": STATUS_READY,
        "error": "",
    }


# ── 会话作用域内的读写 ────────────────────────────────────────────────

class AgentAttachmentStore:
    """一个 `(租户, 用户, 会话)` 三元组内的附件读写。

    🔴 **三个维度缺一不可**（§4 D3）：
    - `tenant_id` —— 空间边界；
    - `username` —— **可见性**边界（文件板块按用户列自己的文件）；
    - `conversation_id` —— **检索**边界（注入时只喂这次对话挂着的文件）。

    ⚠️ 后两个是**两个量、别合并**（§4 D3）：合并的表现是把一个会话的隐私文件
    悄悄喂进另一个会话，或者反过来——用户在别处看不到自己传过的文件。

    🔴 空值一律 **fail-closed**（照 `AgentMemoryStore`）：`(tenant_id, "")` 在库里是
    一个**真实的桶**而不是"没有作用域"，回落进去就是串号。与①「租户能力门控」的
    **缺键=开**方向相反，⛔ 不是笔误：那一条是功能开关，这一条是安全边界。
    """

    def __init__(self, tenant_id: str, username: str, conversation_id: str):
        self._tenant_id = tenant_id
        self._username = username
        self._conversation_id = conversation_id

    @property
    def _scoped(self) -> bool:
        return bool(self._tenant_id and self._username and self._conversation_id)

    def _att_query(self, session):
        """**所有**附件查询都从这里出发 —— 作用域只在这一处定义。"""
        return session.query(AgentAttachment).filter(
            AgentAttachment.tenant_id == self._tenant_id,
            AgentAttachment.username == self._username,
            AgentAttachment.conversation_id == self._conversation_id,
        )

    # ── 写 ────────────────────────────────────────────────────────

    def store(
        self,
        *,
        data: bytes,
        filename: str,
        ext: str,
        kind: str,
        text_chars: int = 0,
        text: str = "",
        status: str = STATUS_READY,
        error: str = "",
    ) -> str | None:
        """收一份附件：**先落盘、后落表**，返回附件 id；`None` = 没存下（调用方翻错误）。

        🔴 **顺序是"先落盘、后落表"**，与三条删除入口的方向正相反 —— 理由是同一条
        不对称推理：落盘成功而落表失败 = 一个没人引用的文件（**纯磁盘垃圾**）；
        落表成功而落盘失败 = 一行"已就绪"却读不出字节的附件（**下载 404、模型读到空**）。
        ⇒ 所以落表失败时要**尽力回收**刚写的文件（best-effort，回收失败只记 warning）。

        ⚠️ `ext` 必须是**白名单校验的产物**（§2.2），⛔ 不是从 `filename` 现切的
        —— 前者是封闭集合、后者是开放集合。本函数**不校验白名单**（那是上传端点的活），
        只把它当路径成分挡一道；传空串 = 无后缀，合法。
        ⚠️ `text_chars` 是**解析后的字符数**，⛔ 不是 `len(data)`（§3 的唯一单位）。
        ⚠️ `text` 是 `classify` 的**解析产物**：非空 ⇒ 同时落一份 `{id}.parsed.txt`
        （见模块 docstring 的目录段）。没有它，B 期的全量注入就得**每轮重解析**
        —— 一个扫描件 PDF 每问一次跑一次 OCR。空串 = 不落旁挂（图片、解析失败）。
        """
        if not self._scoped:
            logger.warning("📎 附件未保存：作用域不完整（storage scope incomplete）")
            return None
        if not data:
            logger.warning("📎 附件未保存：字节为空（filename=%s）", filename)
            return None

        conv_dir = _conversation_dir(self._tenant_id, self._conversation_id)
        if conv_dir is None:
            logger.warning("📎 附件未保存：路径成分不安全（tenant=%s conv=%s）",
                           self._tenant_id, self._conversation_id)
            return None

        att_id = uuid.uuid4().hex[:12]
        disk = conv_dir / (f"{att_id}.{ext}" if ext else att_id)
        tpath = (conv_dir / f"{att_id}{PARSED_SUFFIX}") if text else None

        # ⚠️ 两个文件一起回收（`written` 而不是只管 `disk`）：旁挂那份和原字节那份
        # 是**同一次写入的两个产物**，只回收其中一个等于把"落表失败"变成"磁盘垃圾少一点"。
        written: list[Path] = []
        try:
            conv_dir.mkdir(parents=True, exist_ok=True)
            disk.write_bytes(data)
            written.append(disk)
            if tpath is not None:
                tpath.write_text(text, encoding="utf-8")
                written.append(tpath)
        except OSError as e:
            logger.warning("📎 附件未保存：落盘失败（%s）: %s", disk, e)
            _unlink_quietly(written)
            return None

        # 🔴 **取会话那一步也必须在 `try` 里面**：它在 `try` 外面时，一旦元数据库连不上，
        # 异常会**直接穿出本函数**、而刚写的那个文件**没人回收**（用户看到 500、
        # 磁盘上多一份垃圾，两件事之间没有任何联系）。⚠️ 这不是假想 ——
        # `tests/test_agent_attachments.py` 那条"落表失败要回收"的用例第一版就是这么红的。
        session = None
        try:
            from ..models.base import get_meta_session

            session = get_meta_session()
            row = AgentAttachment(
                id=att_id,
                tenant_id=self._tenant_id,
                username=self._username,
                conversation_id=self._conversation_id,
                # ⚠️ 截到列宽：`filename` 是 `String(255)`，而浏览器给的名字可能更长
                # （中文名按字符算，255 个字符≈765 字节）。不截的话 MySQL 严格模式会
                # 直接**插不进去**，表现成"这个文件名一传就失败"，而 SQLite（用例）
                # 一声不吭 —— 一条只在生产出现的形状。
                filename=(filename or "")[:255],
                ext=ext or "",
                size_bytes=len(data),
                text_chars=int(text_chars or 0),
                kind=kind or "",
                status=status or STATUS_READY,
                error=error or "",
                created_at=datetime.now(),  # noqa: DTZ005 —— 同全仓：列是 naive DateTime
                updated_at=datetime.now(),  # noqa: DTZ005
            )
            session.add(row)
            session.commit()
            return att_id
        except Exception as e:  # noqa: BLE001 —— 失败要**响**（用户当场看得见），但先回收文件
            if session is not None:
                session.rollback()
            logger.warning("📎 附件未保存：落表失败，回收已写的文件（%s）: %s", disk, e)
            _unlink_quietly(written)
            return None
        finally:
            if session is not None:
                session.close()

    # ── 就地改写（🆕 2026-11-07：页内编辑的写回口）──────────────────

    def replace_text(self, attachment_id: str, data: bytes) -> tuple[str, dict | None]:
        """用**新字节覆盖**一份 `.md` / `.txt` 的原文件，并同步重算解析产物。

        返回 `(code, row)`，四档**都不能合并**：

        - `("ok", 新行)` —— 写成功，`row` 是 `find()` 同形的 dict（前端只更新那一行）；
        - `("missing", None)` —— 不在这条会话的作用域里 / 已经没了（⇒ 调用方回 404）；
        - `("not_text", None)` —— 后缀不在 `REWRITABLE_EXTS` 里（⇒ 400，⛔ 不是 404：
          文件明明在，是**这一类文件不支持这样改**）；
        - `("failed", None)` —— 落盘或落表失败（⇒ 500，**已尽力回滚**到改之前的样子）。

        ## 🔴 为什么必须连 `.parsed.txt` 一起重算

        附件是**每轮重新注入**的（`loop._attachments_block()` 读 `.parsed.txt`）。
        只写原字节、不重算旁挂 ⇒ 用户看到的是新内容，**模型下一轮读到的还是旧的**，
        而且**没有任何报错** —— 这正是本仓最忌讳的那种形状。

        ## 🔴 为什么**不调用** `classify()`

        `classify` 的第一道是**内容嗅探**（`raw[:512]` 以 `<html` / `<!doctype` 开头 ⇒
        走 `_strip_html`）。这里改的是**源码**，源码必须逐字节往返：一份以 `<html`
        开头的 `.md` 会被它悄悄换成"去掉标签的另一份文字"，而界面显示"保存成功"。
        ⇒ 这里只抄 `_parse_content` 的 md/txt 分支那一条规则（utf-8 + replace），
        ⚠️ 改这里要连 `utils/doc_parser._parse_content:79` 一起看。

        ## 顺序与回滚

        **先留快照 → 再落盘 → 再落表**，落表失败时把两份盘上文件**写回原样**。
        与 `store()` 的"先落盘、后落表"同一个理由（落表失败不能留下一行"已就绪"
        却和磁盘对不上的记录），只是这里多了"改之前那份内容"可用来回滚。

        ## 向量

        写完**整份**删掉这一份的片。⛔ 别指望下一轮 `_sync()` 自己发现内容变了：
        片的 id 是 `{附件id}#{序号}`，内容变了而片数没变时 **id 一个都不缺**
        ⇒ `_sync` 认为"什么都不缺"，永远召回旧片段，而日志里一个字都没有。
        """
        if not self._scoped:
            logger.warning("📎 附件未改写：作用域不完整（storage scope incomplete）")
            return "missing", None

        row = self.find(attachment_id)
        if row is None:
            return "missing", None
        ext = str(row.get("ext") or "")
        if ext not in REWRITABLE_EXTS:
            return "not_text", None
        if not data:
            return "failed", None

        text = data.decode("utf-8", errors="replace")
        if not text.strip():
            # 空内容**拒掉**（调用方也拦一道）：真要走完这一步，`status` 会变成
            # `failed`（`classify` 的 `_FAIL_EMPTY`），而用户的本意通常是"删掉这份文件"
            # —— 那有明确得多的入口（逐份删除）。
            return "failed", None

        disk = self.path_of(attachment_id, ext)
        tpath = self.text_path_of(attachment_id)
        if disk is None or tpath is None:
            return "failed", None

        try:
            old_bytes = disk.read_bytes()
        except OSError as e:
            logger.warning("📎 附件未改写：读不出原文件（id=%s）: %s", attachment_id, e)
            return "failed", None
        try:
            old_text: str | None = tpath.read_text(encoding="utf-8")
        except OSError:
            # 旁挂不在是**正常**的（图片 / 解析失败的那几份就没有）—— 只是没有可回滚的文本。
            old_text = None

        snapshot = disk.with_name(f"{attachment_id}{ORIG_SUFFIX}.{ext}")
        try:
            if not snapshot.exists():
                snapshot.write_bytes(old_bytes)
            disk.write_bytes(data)
            tpath.write_text(text, encoding="utf-8")
        except OSError as e:
            logger.warning("📎 附件未改写：落盘失败（id=%s）: %s", attachment_id, e)
            return "failed", None

        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            r = self._att_query(session).filter(
                AgentAttachment.id == attachment_id).first()
            if r is None:
                session.close()
                return "missing", None
            r.size_bytes = len(data)
            r.text_chars = len(text)
            r.kind = KIND_FULL if len(text) <= SMALL_TEXT_CHARS else KIND_CHUNKED
            r.status = STATUS_READY
            r.error = ""
            r.updated_at = datetime.now()
            session.commit()
            out = _write_row_dict(r)
        except Exception as e:  # noqa: BLE001 —— 落表失败要**响**，但先把磁盘写回去
            session.rollback()
            logger.warning("📎 附件未改写：落表失败，回滚磁盘（id=%s）: %s",
                           attachment_id, e)
            try:
                disk.write_bytes(old_bytes)
                if old_text is None:
                    tpath.unlink(missing_ok=True)
                else:
                    tpath.write_text(old_text, encoding="utf-8")
            except OSError as e2:
                # 回滚也失败 ⇒ 磁盘与表不一致了。只能如实记下来（用户可见的
                # 表现是"大小/字数停在旧值"，而文件内容已经是新的）。
                logger.warning("📎 附件改写回滚失败（磁盘与表已不一致，id=%s）: %s",
                               attachment_id, e2)
            return "failed", None
        finally:
            session.close()

        # 表已经落了 ⇒ 现在删向量。失败只是"下一次召回用的是旧片段"，
        # 而 `_purge_vectors` 自己不抛（同 `delete()` 那段：不看返回值，只顺序照做）。
        _purge_vectors(self._tenant_id, username=self._username,
                       conversation_id=self._conversation_id,
                       attachment_id=attachment_id)
        logger.info("📎 附件已改写：会话=%s id=%s %d 字",
                    self._conversation_id, attachment_id, len(text))
        return "ok", out

    def replace_cell(self, attachment_id: str, sheet: str, ref: str, value: str
                     ) -> tuple[str, dict | None]:
        """改一份 `.xlsx` 里**一个格子**，其余字节一律不动。

        返回 `(code, row)`，**五档都不能合并**：

        - `("ok", 新行)` —— 写成功；
        - `("missing", None)` —— 不在这条会话的作用域里 / 已经没了（⇒ 404）；
        - `("not_cell", None)` —— 后缀不在 `CELL_EXTS`（⇒ 400：这一类不支持**这样**改）；
        - `("bad_ref", None)` —— 工作表名或单元格坐标对不上 / 文件不是标准工作簿（⇒ 400）；
        - `("failed", None)` —— 落盘或落表失败（⇒ 500，**已尽力回滚**）。

        ## 🔴 与 `replace_text` 的区别：这里是**补丁**，不是覆盖

        `.md` / `.txt` 的解析产物就是原文 ⇒ 整份覆盖是正确的。xlsx 不是：
        `load_workbook()` → `save()` 会把整本重新序列化，图表 / 图片 / 切片器
        这些 openpyxl 没有建模的东西会**静默丢掉**。⇒ 这里只让 `xlsx_patch`
        改 `sheetN.xml` 里那一个 `<c>`（必要时往 `sharedStrings` 追加一条）。
        ⛔ 别为了"省事"把它换成 openpyxl 整本存回。

        ## 🔴 为什么仍然要重算 `.parsed.txt`

        与 `replace_text` 同一条理由，而且更隐蔽：`.parsed.txt` 是
        `_parse_xlsx` 的输出（每行 `" | "` 拼平、只取前 51 行）。改完不重算 ⇒
        界面（前端 SheetJS 直接读原字节）显示新值，**模型下一轮读到的还是旧的**，
        两个界面都"看着对"，没有任何报错。

        ## 顺序与回滚

        **先留快照 → 再落盘 → 再落表**，落表失败时把盘上两份文件写回原样（同 `replace_text`）。
        """
        if not self._scoped:
            logger.warning("📎 单元格未改写：作用域不完整（storage scope incomplete）")
            return "missing", None

        row = self.find(attachment_id)
        if row is None:
            return "missing", None
        ext = str(row.get("ext") or "")
        if ext not in CELL_EXTS:
            return "not_cell", None

        disk = self.path_of(attachment_id, ext)
        tpath = self.text_path_of(attachment_id)
        if disk is None or tpath is None:
            return "failed", None

        try:
            old_bytes = disk.read_bytes()
        except OSError as e:
            logger.warning("📎 单元格未改写：读不出原文件（id=%s）: %s", attachment_id, e)
            return "failed", None
        try:
            old_text: str | None = tpath.read_text(encoding="utf-8")
        except OSError:
            old_text = None

        try:
            # 🔴 补丁在**内存里**做完再落盘：中途抛错时磁盘上一个字节都没动过。
            new_bytes = patch_cell(old_bytes, sheet, ref, value)
        except XlsxPatchError as e:
            logger.info("📎 单元格未改写：改不了（id=%s %s!%s）: %s",
                        attachment_id, sheet, ref, e)
            return "bad_ref", None

        # 🔴 第一个参数是**文件名**不是后缀（`_parse_content` 自己 rsplit）：传 ext 进去
        # 会走 `ext == ""` 那条分支 —— xlsx 被当成 utf-8 文本解，解析产物变成一堆乱码，
        # 而落表照样 `status=ready`。
        text = _parse_content(f"{attachment_id}.{ext}", new_bytes)
        snapshot = disk.with_name(f"{attachment_id}{ORIG_SUFFIX}.{ext}")
        try:
            if not snapshot.exists():
                snapshot.write_bytes(old_bytes)
            disk.write_bytes(new_bytes)
            tpath.write_text(text, encoding="utf-8")
        except OSError as e:
            logger.warning("📎 单元格未改写：落盘失败（id=%s）: %s", attachment_id, e)
            return "failed", None

        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            r = self._att_query(session).filter(
                AgentAttachment.id == attachment_id).first()
            if r is None:
                session.close()
                return "missing", None
            r.size_bytes = len(new_bytes)
            r.text_chars = len(text)
            r.kind = KIND_FULL if len(text) <= SMALL_TEXT_CHARS else KIND_CHUNKED
            r.status = STATUS_READY
            r.error = ""
            r.updated_at = datetime.now()
            session.commit()
            out = _write_row_dict(r)
        except Exception as e:  # noqa: BLE001 —— 落表失败要**响**，但先把磁盘写回去
            session.rollback()
            logger.warning("📎 单元格改写落表失败，回滚磁盘（id=%s）: %s", attachment_id, e)
            try:
                disk.write_bytes(old_bytes)
                if old_text is None:
                    tpath.unlink(missing_ok=True)
                else:
                    tpath.write_text(old_text, encoding="utf-8")
            except OSError as e2:
                logger.warning("📎 单元格改写回滚失败（磁盘与表已不一致，id=%s）: %s",
                               attachment_id, e2)
            return "failed", None
        finally:
            session.close()

        # 内容变了 ⇒ 整份向量必须删掉重来（片 id 是 `{附件id}#{序号}`，内容变了而
        # 片数没变时 `_sync` 认为"一个都不缺"，永远召回旧片段）。
        _purge_vectors(self._tenant_id, username=self._username,
                       conversation_id=self._conversation_id,
                       attachment_id=attachment_id)
        logger.info("📎 单元格已改写：会话=%s id=%s %s!%s",
                    self._conversation_id, attachment_id, sheet, ref)
        return "ok", out

    # ── 读 ────────────────────────────────────────────────────────

    def load(self) -> list[dict]:
        """这次对话**挂着**的全部附件（含 `failed`），按上传先后 —— **⛔ 不含已卸下的**。

        🔴 **一次性全取、不筛 `status`**：注入方（B 期）需要**看得见失败的**才能如实
        告诉模型"这份文件没解析出来"（§10.2 四态）；在这里筛掉就等于把"解析失败"
        伪装成"用户没传"。⛔ 别在这里加 `status == STATUS_READY`。

        🔴🆕 **要筛的只有一列：`detached_at`（卸下）—— 而它与上面那句话方向相反，
        两条都在这里，⛔ 别把任何一条搬去调用方。**
        理由是这一列**只在这一个地方等于"该不该喂给模型"**：
        - 注入走 `loop._attachments_block()` 的 `store.load()` ⇒ 滤在这里，卸下就自动
          "不喂"（连长文档的向量召回也一并停，因为 `rows` 也是 `recall()` 的入参）；
        - 附件条走 `GET /attachments/{conv_id}` 的同一个 `load()` ⇒ 滤在这里，
          卸下就自动"不展示"；
        - 「文件」屏走 `list_for_user()`（**另一个作用域**）⇒ **不滤**，卸下的照样列。
        三条读面里两条滤、一条不滤，差别只在"这是谁的作用域"：
        前两条问的是"**这一条对话现在读什么**"，最后一条问的是"**我有哪些文件**"。
        ⚠️ 若把这一滤搬去调用方，两处调用点就会各写一份判据 —— 将来谁改了注入侧、
        另一侧**静默跟着变**（同 `_row_dict` 那条"形状只在一处定义"）。

        ⚠️ **`find()` 刻意不滤**（见它自己的 docstring）：下载面必须够得着卸下的文件，
        否则用户一按「清空」就再也下载不回自己的文件了 —— 而它**只是想收起来**。
        """
        if not self._scoped:
            logger.warning("📎 附件未读取：作用域不完整（storage scope incomplete）")
            return []

        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            rows = (
                self._att_query(session)
                .filter(AgentAttachment.detached_at.is_(None))
                .order_by(AgentAttachment.created_at.asc(), AgentAttachment.id.asc())
                .all()
            )
            return [_row_dict(r) for r in rows]
        except Exception as e:  # noqa: BLE001 —— 读侧 fail-quiet，同记忆注入那条纪律
            logger.warning("📎 附件未读取（照常作答，只是这一轮没有附件）: %s", e)
            return []
        finally:
            session.close()

    def find(self, attachment_id: str) -> dict | None:
        """取**一份**附件的元数据（同 `load()` 的形状）；不在作用域里 ⇒ `None`。

        🔴 下载面必须在**读字节之前**拿到 `ext` 与 `filename` —— 磁盘名是 `{id}.{ext}`
        拼出来的，而 `ext` 只存在于行里。
        ⛔ **别改成"猜几个后缀各试一遍"**：那会让"行不在"与"文件不在"在返回码上变成
        同一件事，而这两件事的处置完全不同（前者是越权/不存在，后者是上次清理失败）。

        🔴🆕 **刻意不滤 `detached_at`**（与 `load()` 正相反，⛔ 这不是漏改）：
        卸下是"这次对话别再读它"，**⛔ 不是"把它藏起来"** —— 用户随时要能把它
        **下载回来**，而要下载就得先拿到 `ext`/`filename`，那只有行里有。
        滤掉的表现是：点一次「清空」之后，输入框上方那排 chip 没了、
        「文件」屏里点下载却 404 —— 用户会以为自己的文件被删了（**而它其实好好的**）。

        ⚠️ 读侧 fail-quiet（同 `load()`）：拿不到就当作不存在，由调用方回 404。
        """
        if not self._scoped:
            logger.warning("📎 附件未读取：作用域不完整（storage scope incomplete）")
            return None

        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            r = self._att_query(session).filter(
                AgentAttachment.id == attachment_id).first()
            return _row_dict(r) if r is not None else None
        except Exception as e:  # noqa: BLE001 —— 读侧 fail-quiet
            logger.warning("📎 附件未读取（id=%s）: %s", attachment_id, e)
            return None
        finally:
            session.close()

    def path_of(self, attachment_id: str, ext: str) -> Path | None:
        """磁盘路径。⚠️ **不判存在**（调用方判）；路径成分不安全 ⇒ `None`。"""
        return shared_path(self._tenant_id, self._conversation_id, attachment_id, ext)

    def render_pdf_path_of(self, attachment_id: str) -> Path | None:
        """🆕 2026-11-07 **派生的预览件**：`{id}.render.pdf`（Office 转换产物）。

        🔴 它是**缓存**，⛔ 不是事实来源：删掉它下一次点开会重转，而删掉原文件它
        就再也没用了（`delete()` 三件一起删，见那里）。命名用 `{id}.render.pdf`
        而不是 `{id}.pdf` —— 后者与"用户上传了一份同名的 pdf"在同一个目录里
        会**互相覆盖**，而 `path_of` 拿后缀拼路径，撞上了谁都分不清。"""
        return shared_render_path(self._tenant_id, self._conversation_id, attachment_id)

    def text_path_of(self, attachment_id: str) -> Path | None:
        """解析产物的路径（`{id}.parsed.txt`）。⚠️ 同 `path_of`：**不判存在** ——
        图片与解析失败的附件**本来就没有**这个文件，所以调用方必须自己 `exists()`
        （判不了存在就叫"读不出内容"会把"这张图没文本"谎报成"文件丢了"）。"""
        return shared_text_path(self._tenant_id, self._conversation_id, attachment_id)

    # ── 卸下 / 挂回（用户动作：**只是不看它**，⛔ 什么都不删）──────────
    #
    # 🔴 2026-10-07 用户报的那件事（附件条上的「清空」把文件真删了）之后新增的一档。
    #    见 `models/agent_attachment.py` 里 `detached_at` 那段长注释：缺的不是一个按钮，
    #    是**一个状态** —— 「这一条对话现在还读不读它」。

    def detach(self, attachment_ids: list[str] | None = None) -> int | None:
        """把这次对话的附件**卸下**（`detached_at` 打戳），返回**这一次卸下**了几份。

        ## 🔴 卸下 ≠ 删除（用户 2026-10-07 拍板：「卸下：不展示也不喂」）

        行、字节、解析产物、向量**一概不动**：「文件」屏照样列、照样下载得回来。
        变的只有一件事 —— **这一条对话不再把它喂给模型**（`load()` 滤掉非 `NULL` 的行
        ⇒ 注入与长文档召回一并停）。真正的删除只有三处，⛔ 都别从这里绕过去：
        `delete()` / `delete_all()` / 三条生命周期级联（§6.2）。

        ## 为什么必须有这一档，而不能"前端不显示就完了"

        附件注入的取数范围是 `(租户, 用户, 会话)`（§4 D3），**没有**"这一轮挂哪几份"。
        前端自己藏起来的话，行照旧被 `load()` 取到 ⇒ 模型读着用户以为已经清掉的文件，
        而**界面上没有任何东西能显示出这件事**（本仓最忌讳的"界面说假话"）。

        ## 入参

        `attachment_ids=None` ⇒ 卸下**现在挂着的全部**（附件条那颗「清空」）。
        🔴 ⛔ **别把 `[]` 也当成"全部"**：`[]` = 一份都不卸（返回 `0`），
        `None` = 全部。两个意图合成一个入参，调用方传错**不会有任何红灯**。

        🔴 **只动 `detached_at IS NULL` 的行**，已经卸下的**不重新打戳**：
        否则重复点一次「清空」就把"用户第一次卸下它是什么时候"改掉了 ——
        而那个时间点正是这一列存在的理由之一（"这次对话别再读它"是个用户动作）。
        副作用顺带有一条：这个函数的返回值因此**天然是"这次真卸下了几份"**，
        而不是"这条会话一共几份"。

        ⛔ **不碰 `updated_at`**：改名不 bump `updated_at` 的先例（`conversation_store`）
        同源 —— 这一列在本表里没有读面，而 detach 改的是**另一列自己的语义**，
        让它跳到现在只会给"最后一次用户写入"这个时间点添一句假话。

        ## 返回值

        `None` = **这一次没动成**（作用域不完整 / DB 不可写）；`0` = 动了、
        但本来就没有挂着的（或传进来的 `ids` 一份都不在这条会话的作用域里）。
        🔴 两个值**必须分开**（同 `delete_all()`）：合成一个 `0` 会让界面把"卸下失败"
        显示成「已卸下 0 份」，而用户看着文件还在，只能反复点。
        """
        if not self._scoped:
            logger.warning("📎 附件未卸下：作用域不完整（storage scope incomplete）")
            return None

        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            q = self._att_query(session).filter(AgentAttachment.detached_at.is_(None))
            if attachment_ids is not None:
                # ⚠️ 只做**形状**过滤，⛔ 不校验"这个 id 是不是本会话的" ——
                # 那由 `_att_query` 的作用域负责（别人的 id 自然匹配不上，
                # 表现是"少卸了几份"而不是越权），⛔ 别在这儿另写一份归属判断。
                ids = [str(i) for i in attachment_ids if str(i or "").strip()]
                if not ids:
                    return 0
                q = q.filter(AgentAttachment.id.in_(ids))
            rows = q.all()
            n = len(rows)
            stamp = datetime.now()  # noqa: DTZ005 —— 同全仓：列是 naive DateTime
            for r in rows:
                r.detached_at = stamp
            session.commit()
        except Exception as e:  # noqa: BLE001 —— 同 delete()/delete_all()：不外抛
            session.rollback()
            logger.warning("📎 附件未卸下（连接 %s）: %s", self._conversation_id, e)
            return None
        finally:
            session.close()

        # 🔴 只在这一刻记（`n` 为 0 时不记）：这一档**没有文件系统那一步**
        # （卸下不动磁盘），所以"0 份"里没有任何值得留痕的东西 ——
        # 与 `delete_all()` 的 `if n or removed:` 是同一条口径。
        # ⚠️ 但**卸下非 0 就必须记**：用户 2026-10-07 那次"文件怎么没了"的排查里，
        # 正是**静默的**那几条动作让归因断了线（现场：单删一次日志都没有）。
        if n:
            logger.info("📎 卸下会话附件：%d 份（%s）", n, self._conversation_id)
        return n

    def remount_all(self) -> int | None:
        """把这次对话**卸下的全部挂回来**（`detached_at` 置回 `NULL`），返回挂回几份。

        🔴 与 `detach()` 是**同一条用户动作的反向**，作用域一样（由 `_att_query` 兜住）。

        ⛔ **刻意不做"挂回某一份"**：卸下之后**没有逐份的呈现位置**可点（chip 已经不显示了），
        要做逐份挂回就得先做一个"已卸下的清单"—— 而那份清单在产品上就是「文件」屏，
        它的动作是**删除**。两个动作落进同一个列表 = 用户想"挂回"却点成"永久删掉"。
        ⇒ 挂回只给一个**整体**入口（附件条下方那一行「已卸下 N 份 · 挂回」）。
        ⛔ 也别去文件屏上加"挂回"：那正是上面这条撞车。

        🔴 **只动 `detached_at` 非空的行**（⛔ 不是把本会话所有行都写一遍）：
        返回的 `N` 就是"挂回了几份"，而把本来就挂着的行也 UPDATE 一遍会让这个 N
        变成"本会话一共几份" —— 界面要显示「已挂回 N 份」，那就成了一句**多出来的假话**。

        `None` = 这一次没成；`0` = 成了、但本来就没有卸下的（同 `detach()`）。
        """
        if not self._scoped:
            logger.warning("📎 附件未挂回：作用域不完整（storage scope incomplete）")
            return None

        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            rows = self._att_query(session).filter(
                AgentAttachment.detached_at.isnot(None)).all()
            n = len(rows)
            for r in rows:
                r.detached_at = None
            session.commit()
        except Exception as e:  # noqa: BLE001 —— 同 detach()：不外抛
            session.rollback()
            logger.warning("📎 附件未挂回（连接 %s）: %s", self._conversation_id, e)
            return None
        finally:
            session.close()

        if n:
            logger.info("📎 挂回会话附件：%d 份（%s）", n, self._conversation_id)
        return n

    def detached_ids(self) -> list[str]:
        """这次对话上**被卸下的**附件 id（⛔ 不是行 —— 它只为一件事而存在）。

        🔴 **为什么需要它**：`AttachmentIndex._sync()` 的清理判据是
        "集合里有、这次 `wanted` 里没有 ⇒ 已删 ⇒ 删向量"，而 `wanted` 来自 `load()`
        （**已经滤掉卸下的**）⇒ 不加这一路，"卸下一份长文档"就等于把它那几千片向量一起删掉，
        挂回时要**重新付一遍 embedding 的钱**（真金白银 + 那一次问答明显变慢）。
        而 `detach()` 对用户承诺的是"只是不看它，什么都没删" —— 向量也得照这句话办。

        ⚠️ 读失败 ⇒ `[]`（fail-quiet，同 `load()`）。后果**只是**"那几片向量这一轮被当成已删"
        （下次召回按需重建）—— 是钱与时间，⛔ 不是数据丢失、⛔ 更不是越权：
        召回侧还有一道 `known` 交集（`AttachmentIndex.recall()`）守着，
        卸下的文件即使向量还在也**召不回**。

        ⚠️ 界面要的那一份**不是它**：文件屏逐行标记读的是 `_row_dict` 里的 `detached_at`
        （行自带），附件条要的"已卸下 N 份"是它的 `len()` —— 一处实现、两处取用。
        """
        if not self._scoped:
            logger.warning("📎 附件未读取：作用域不完整（storage scope incomplete）")
            return []

        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            rows = (
                self._att_query(session)
                .filter(AgentAttachment.detached_at.isnot(None))
                .with_entities(AgentAttachment.id)
                .all()
            )
            return [str(r[0]) for r in rows]
        except Exception as e:  # noqa: BLE001 —— 读侧 fail-quiet，同 load/find
            logger.warning("📎 卸下的附件未读取（本轮按「没有卸下的」处理）: %s", e)
            return []
        finally:
            session.close()

    # ── 单删（文件板块的删除按钮；§10）─────────────────────────────

    def delete(self, attachment_id: str) -> bool:
        """删**一份**附件（行 + 文件）。`False` = 不在你的作用域里 / 已经没了。

        🔴 与下面两条级联是**三个不同的范围**，⛔ 别合并：这一条是**用户动作**、
        作用在"我的、这次对话的"桶里；另外两条是生命周期级联，按会话 / 按空间。
        """
        if not self._scoped:
            logger.warning("📎 附件未删除：作用域不完整（storage scope incomplete）")
            return False

        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            row = self._att_query(session).filter(
                AgentAttachment.id == attachment_id).first()
            if row is None:
                return False
            ext = row.ext or ""
            session.delete(row)
            session.commit()
        except Exception as e:  # noqa: BLE001 —— 同三条级联：不外抛
            session.rollback()
            logger.warning("📎 附件未删除（连接 %s / id %s）: %s",
                           self._conversation_id, attachment_id, e)
            return False
        finally:
            session.close()

        # 🆕 2026-11-07：文件没了，分享链接必须一起作废（⛔ 让它继续 404 之外还留一条
        # 「文件名 + 大小」的元数据，等于删了文件还留着它的名片）。
        # 失败只记 warning —— 悬挂记录读不到字节（路径拼出来的文件不在了）。
        try:
            from ..utils.file_share_store import revoke

            revoke(self._tenant_id, self._conversation_id, attachment_id)
        except Exception as e:  # noqa: BLE001
            logger.warning("📎 分享记录未清（附件 %s）: %s", attachment_id, e)

        # 表先删掉了 ⇒ 这一步失败只是磁盘垃圾（同三条级联的不对称推理）
        #
        # 🔴🔴 **两份文件都要删**（原字节 + 解析产物）。第一版只删了 `path_of` 那一份，
        # 而 `{id}.parsed.txt` 是**这份文件的全文纯文本** —— 用户删掉一份敏感文档之后
        # 字节没了、**文本还留在盘上**，而界面（对话屏 chip 的 title、文件板块那一行）
        # 写着「文件与解析产物一起删掉」，**两处都在说假话**。
        # ⚠️ 只有**这一条**入口漏：另外三条（删对话 / 空间注销 / TTL）走
        # `purge_for_conversations` 的 `rmtree`，整个目录一起没。现场实测过：
        # `data/default/agent_attach/{conv}/` 里躺着 7 个 `.parsed.txt`、表里 0 行。
        disk = self.path_of(attachment_id, ext)
        targets = (disk, self.text_path_of(attachment_id),
                   # 🆕 2026-11-07：Office 转出来的那份 pdf 也是**这份文件的全文**，
                   # 同 `.parsed.txt` 的理由 —— 少删它就是"字节没了、内容还在盘上"。
                   self.render_pdf_path_of(attachment_id))
        for p in targets:
            if p is None:
                continue
            try:
                p.unlink(missing_ok=True)
            except OSError as e:
                logger.warning("📎 附件行已删、文件未删（残留垃圾）: %s", e)

        # 🆕 C 期：向量那片（§6.2 第 3 条，**表→集合→文件**这个次序）。
        # 🔴 `purge` 自己不抛、失败只记 warning ⇒ 调用方拿到 `False` 也无事可做
        # （行已经没了，残留向量召不回）—— 所以这里不看返回值，只顺序照做。
        _purge_vectors(self._tenant_id, username=self._username,
                       conversation_id=self._conversation_id,
                       attachment_id=attachment_id)
        return True

    # ── 清空（用户动作：**这条对话的全部**；附件条上那颗「清空」）──────────

    def delete_all(self) -> int | None:
        """清空**这次对话**挂着的全部附件（行 + 目录 + 向量），返回删掉的行数。

        🔴 这是 `delete()` 的**批量兄弟**，同属"用户动作"那一个范围（⛔ 不是第三条
        生命周期级联）：调它的前提是**对话还活着**，作用域依旧是
        `(tenant, username, conversation_id)` —— 由 `_att_query` 兜住，
        ⛔ 别退化成 `purge_for_conversations(tenant, [conv])`：那一条**不筛
        `username`**，而它的调用前提是"对话已经没了"。

        🔴 返回 `None` = **这一次没删成**；`0` = 删了、但本来就没有行。
        两个值**必须分开**（同 `_delete_rows` 的理由）：合成一个 `0` 会让
        "清空失败"在界面上显示成「已清空 0 份」—— 一句**没有信息量的假话**，
        而用户看着空空的列表以为删成了，刷新一下文件全回来。

        🔴 磁盘这一步用 **`rmtree` 整个目录**，⛔ 不是逐行 `unlink` —— 这里**刻意
        与 `delete()` 不同**。语义是"这条对话的文件全没了"，而目录里可能还躺着
        **没有行**的孤儿（上次单删失败留下的 `*.parsed.txt`，现场实测过
        `data/default/agent_attach/{conv}/` 里 7 个、表里 0 行）。逐行 unlink
        只会删掉"有行的那几份"，孤儿**永远留着** —— 而它们正是这份文件的全文本。
        ⚠️ 目录路径里**不含 username**，所以这里隐含"一条对话只有一个主人"这个前提；
        与三条级联的 `rmtree` 是同一个前提（会话本就单属）。
        """
        if not self._scoped:
            logger.warning("📎 附件未清空：作用域不完整（storage scope incomplete）")
            return None

        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            rows = self._att_query(session).all()
            n = len(rows)
            for r in rows:
                session.delete(r)
            session.commit()
        except Exception as e:  # noqa: BLE001 —— 同 `delete()`/三条级联：不外抛
            session.rollback()
            logger.warning("📎 附件未清空（连接 %s）: %s", self._conversation_id, e)
            return None
        finally:
            session.close()

        # 表已经空了 ⇒ 下面两步失败都只是残留垃圾（同 `delete()` 的不对称推理）。
        # 次序照 `delete()`（同为用户动作的兄弟）：**表 → 文件 → 集合**。
        try:
            from ..utils.file_share_store import revoke_conversation

            revoke_conversation(self._tenant_id, self._conversation_id)
        except Exception as e:  # noqa: BLE001
            logger.warning("📎 会话分享记录未清（%s）: %s", self._conversation_id, e)

        d = _conversation_dir(self._tenant_id, self._conversation_id)
        removed = 0
        if d is not None and d.exists():
            removed = _count_files(d)
            try:
                shutil.rmtree(d, ignore_errors=True)
            except OSError as e:  # 理论上 rmtree(ignore_errors=True) 不抛，留一道
                logger.warning("📎 附件目录未删（残留垃圾）: %s", e)

        # ⛔ 不传 `attachment_id`：这条动作的对象是**整个会话**，传了就只剩下最后一份
        # 的向量被清掉，其余的全成了召不回的幽灵（而 `recall()` 的交集只认表里活着的
        # id ⇒ 它们召不回、看着一切正常）。
        _purge_vectors(self._tenant_id, username=self._username,
                       conversation_id=self._conversation_id)
        if n or removed:
            logger.info("📎 清空会话附件：行 %d 条、文件 %d 个（%s）",
                        n, removed, self._conversation_id)
        return n


# ── 用户作用域内的读（文件板块；§4 D3 的**另一个量**）────────────────

#: 文件板块一次最多列这么多条。
#: ⚠️ 超出的**必须被说出来**（`list_for_user` 的 `truncated`）：静默截断的表现是
#: 「我明明有三个文件，列表里只有两个」，而界面上**没有任何异常**。
LIST_MAX_ROWS = 200


def list_for_user(tenant_id: str, username: str, *,
                  limit: int = LIST_MAX_ROWS) -> dict[str, Any]:
    """**可见性**作用域的读路径：我在**全部会话**里的附件，最新在前（§10 的文件板块）。

    🔴 **为什么是模块级函数，⛔ 不是 `AgentAttachmentStore` 的第四个方法**：
    那个类的 `_scoped` 要求**三个**维度齐全，而这一条只按 `(tenant, username)` 取
    —— 塞进类里，"作用域只在 `_att_query` 一处定义"这条就当场作废：同一个类里会同时
    住着两套作用域，将来谁改了其中一处，另一处**静默跟着变**、且没有任何红灯。

    🔴🔴 **这就是 §4 D3 那句"两个量、别合并"的现场**：
    - `conversation_id` = **检索**作用域（注入时喂哪几份文件的正文）；
    - `username` = **可见性**作用域（文件板块列谁的文件）。
    ⛔ 所以**别**回头在 `load()` 上加"传空 conv 就列全部"的开关 —— 那正是上传/下载
    那两条端点的 docstring 点名要避免的合并：一旦合并，某天改注入的取数范围，
    就会顺手改掉"用户能看见什么"。

    🔴 **每条都带 `conversation_id`**（`_row_dict` 的形状里**没有**这个键）：
    下载与单删两条端点都是**会话级**路径（`/attachments/{conv_id}/{id}`），
    少了它，文件板块里那份文件**没有 URL 可点** —— 表现成"列表里有、点了没反应"。

    ⚠️ **顺序是最新在前**（`created_at desc`），与 `load()` 的上传先后**刻意不同**：
    这一条是**给人看的列表**（刚传的应该在顶上），那一条是**注入载荷**（必须逐轮稳定，
    否则前缀缓存整块作废，见 `INJECT_MAX_CHARS`）。⛔ 别把两个顺序"统一"成同一个。

    ⚠️ **顺序里还带了 `id`**（而不只是 `created_at`）：同一秒里落的两行只按时间排，
    顺序由 SQLite/MySQL 各自决定 ⇒ 翻页/两次刷新之间会**自己换位**。同
    `load()` 的 `id.asc()` 兜底，方向相反。

    ⚠️ **读侧 fail-quiet，但要答得出来是"读失败"还是"没有文件"**：`ok=False` 是前者。
    ⛔ 别把两者合成一个空列表 —— 数据库连不上时界面会说「你还没有文件」，
    那是句**假话**，而用户会据此以为自己传丢了（同族：注入那边"解析失败"被当成"没传"）。

    ⚠️ 空 `tenant_id` / 空 `username` **一律 fail-closed**（照 `AgentMemoryStore`）：
    `(tenant, "")` 在库里是一个**真实的桶**，不是"没有作用域"，回落进去就是串号。
    """
    empty = {"attachments": [], "count": 0, "limit": limit,
             "truncated": False, "ok": True}
    if not (tenant_id and username):
        logger.warning("📎 文件列表未读取：作用域不完整（storage scope incomplete）")
        return {**empty, "ok": False}

    from ..models.base import get_meta_session

    # 🔴 **取连接那一步必须在 `try` 里面**（同 `store()` 里那条同源注释）：写在 `try`
    # 外面时，元数据库连不上 ⇒ 异常**直接穿出本函数**、端点回 500，而上面承诺的是
    # fail-quiet。⚠️ **这不是假想** —— 本函数的第一版就是这么写的，
    # `test_db_failure_is_not_an_empty_list` 当场把它红了。
    session = None
    try:
        session = get_meta_session()
        rows = (
            session.query(AgentAttachment)
            .filter(
                AgentAttachment.tenant_id == tenant_id,
                AgentAttachment.username == username,
            )
            .order_by(AgentAttachment.created_at.desc(), AgentAttachment.id.desc())
            # ⚠️ 多取**一条**只为知道"后面还有没有"：把 `truncated` 算出来的代价是
            # 一次 limit+1 的行，而不是再跑一遍 `count(*)`。
            .limit(limit + 1)
            .all()
        )
    except Exception as e:  # noqa: BLE001 —— 读侧 fail-quiet（同 load/find）
        logger.warning("📎 文件列表未读取（界面要如实说读取失败）: %s", e)
        return {**empty, "ok": False}
    finally:
        if session is not None:
            session.close()

    truncated = len(rows) > limit
    return {
        "attachments": [{**_row_dict(r), "conversation_id": r.conversation_id}
                        for r in rows[:limit]],
        "count": min(len(rows), limit),
        "limit": limit,
        "truncated": truncated,
        "ok": True,
    }


# ── 三条生命周期入口（全部：先表后文件、绝不外抛）────────────────────

def purge_for_conversations(tenant_id: str, conversation_ids: list[str]) -> int:
    """删掉这些会话名下的**全部**附件（行 + 目录），返回删掉的行数。

    🔴 **两个调用方，范围不同、动作同一个**：
    - `conversation_store.delete()` —— 用户删了一条对话（一个 id）；
    - `agent/retention.py::cleanup_tenant` —— TTL 到期，会话行被批量删掉（一批 id）。

    ⚠️ **`conversation_ids` 里出现空串时逐条跳过**（⛔ 不是"跳过整批"）：空串会
    拼出 `data/{tenant}/agent_attach/` 这个**共用目录**，删它就是一次跨会话误伤。
    ⚠️ 与 `AgentMemoryStore.detach_sources` 的空串红线**同源不同形**：那里空串
    若被当成 `None` 会清空用户**全部**记忆，这里空串若被当成有效 id 会删掉
    **别人的会话**目录 —— 两个方向都致命，所以两处都是显式分支。
    """
    if not _path_safe(tenant_id):
        logger.warning("📎 附件未清除：tenant_id 不安全/为空（按设计不清任何东西）")
        return 0

    ids = [c for c in (conversation_ids or []) if _path_safe(c)]
    if len(ids) != len(conversation_ids or []):
        logger.warning("📎 附件清除：跳过了 %d 个非法会话 id（空串/含路径分隔符）",
                       len(conversation_ids or []) - len(ids))
    if not ids:
        return 0

    rows = _delete_rows(tenant_id, ids)
    if rows is None:
        # 🔴 表没删成 ⇒ **一个字都不动文件**：反过来会让"行说已就绪、文件已不在"
        # 变成用户可见的下载 404。这一步失败只记 warning，残留行是死的（会话已没了）。
        return 0

    # 🆕 2026-11-07：这些会话的分享链接一并作废（表已删成 ⇒ 链接只会 404，
    # 但记录本身是"文件名 + 大小"的元数据，不该随会话一起留下）。
    try:
        from ..utils.file_share_store import revoke_conversations

        revoke_conversations(tenant_id, ids)
    except Exception as e:  # noqa: BLE001
        logger.warning("📎 会话分享记录未清（%d 条会话）: %s", len(ids), e)

    # 🆕 C 期：向量那片（§6.2 第 3 条）。逐会话一条 `where`（一个会话一把闸），
    # ⛔ 别写成一条"删这个租户下所有会话"的 `where` —— 那等于把"删这几条对话"
    # 升格成"删整个空间"，而调用方传进来的本来就是**一个批次的 id**。
    # ⚠️ 这里能安全地逐条循环：`ids` 在前面已经过 `_path_safe`（空串已被剔掉）。
    for conv_id in ids:
        _purge_vectors(tenant_id, username="", conversation_id=conv_id)

    removed = 0
    for conv_id in ids:
        d = _conversation_dir(tenant_id, conv_id)
        if d is None or not d.exists():
            continue
        removed += _count_files(d)
        # rmtree 整个目录（⛔ 不是逐行 unlink）：对话都没了，这个目录下的一切都归它，
        # 包括那些**没有行**的孤儿文件（上次级联失败留下的）。
        try:
            shutil.rmtree(d, ignore_errors=True)
        except OSError as e:  # 理论上 rmtree(ignore_errors=True) 不抛，留一道
            logger.warning("📎 附件目录未删（残留垃圾）: %s", e)
    if rows or removed:
        logger.info("📎 删会话连带：附件行 %d 条、文件 %d 个（%d 条会话）",
                    rows, removed, len(ids))
    return rows


def purge_tenant(tenant_id: str) -> int:
    """🔴 空间被注销时，把它名下**所有**附件删光（不分用户），返回删掉的行数。

    ⛔ **这不是 `purge_for_conversations` 的第二个删除函数**（那条「删除只有一个底层
    动作」管的是**用户动作**：单删一份、删一条对话都作用在"某个桶"里）。这一条是
    **租户生命周期**的级联 —— 整个空间都没了，用户与会话的边界全都没意义
    ⇒ 硬删 `WHERE tenant_id = ?`，**⛔ 不筛 username、⛔ 不筛 conversation_id**。

    🔴 为什么必须真删（与记忆那条**逐字相同**的理由）：孤儿行按 `tenant_id` 归属，
    只要空间 id 不复用就永不读到，但它是**永久垃圾**（还占着磁盘）；而一旦 id 被复用
    （本仓的空间 id 是可自定义的短串）⇒ 新空间会读到上一个空间的文件 ——
    那是**串数据**，不是垃圾。

    ⚠️ 只允许在 `TenantStore.delete()` **提交之后**调用。本函数不做任何存活校验
    —— 时机错了就是"把一个还活着的空间的文件删了"，所以那一道判断留在调用方，且只有一处。
    """
    if not _path_safe(tenant_id):
        logger.warning("📎 附件未清除：tenant_id 不安全/为空（按设计不清任何东西）")
        return 0

    rows = _delete_rows(tenant_id, None)
    if rows is None:
        return 0

    try:
        from ..utils.file_share_store import revoke_tenant

        revoke_tenant(tenant_id)
    except Exception as e:  # noqa: BLE001
        logger.warning("📎 空间分享记录未清（%s）: %s", tenant_id, e)

    # 🆕 C 期：向量那片。⚠️ 走 `purge_tenant()`（删集合本身）而⛔ 不是按 `where` 逐条删
    # —— 空间都没了，`username`/`conversation_id` 的边界全无意义，而逐条删在
    # "表已清空"之后**没有任何东西可供枚举**（也就清不干净残留向量）。
    _purge_vectors(tenant_id, whole_tenant=True)

    d = _tenant_dir(tenant_id)
    removed = 0
    if d is not None and d.exists():
        removed = _count_files(d)
        try:
            shutil.rmtree(d, ignore_errors=True)
        except OSError as e:  # 同 purge_for_conversations：留一道
            logger.warning("📎 附件目录未删（残留垃圾）: %s", e)
    if rows or removed:
        logger.info("📎 空间注销级联：附件行 %d 条、文件 %d 个（space=%s）",
                    rows, removed, tenant_id)
    return rows


def _purge_vectors(tenant_id: str, *, username: str = "", conversation_id: str = "",
                   attachment_id: str = "", whole_tenant: bool = False) -> bool:
    """删掉这些附件在**向量集合**里那一片。🔴 三条删除路径**共用这一个入口**。

    顺序纪律（§6.2 第 3 条）：**表 → 集合 → 文件**。理由是不对称的失败后果 ——
    表删了、集合没删 ⇒ 残留的是召不回的幽灵（占一点磁盘）；反过来先删集合、
    表删失败 ⇒ 留下的是**能召回的真数据**，那才是串数据。

    ⚠️ 收在这里而⛔ 不是让三条路径各自 `import attachment_index`：那样"先表后集合"
    这个次序就退化成三条路径各自的约定，而它一旦弄反**没有任何红灯**
    （`recall()` 的交集只认表里活着的 id ⇒ 幽灵召不回、看着一切正常）。

    ⚠️ 任何失败**不外抛**（同三条级联的纪律）：调用方是用户动作或生命周期级联，
    抛出去只会把"文件已经删了"变成界面上的一个 500。
    """
    try:
        from . import attachment_index as ai

        if whole_tenant:
            return ai.purge_tenant(tenant_id)
        return ai.purge(tenant_id, username=username,
                        conversation_id=conversation_id, attachment_id=attachment_id)
    except Exception as e:  # noqa: BLE001 —— 见 docstring
        logger.warning("📎 附件向量未删（行那份已删，残留向量召不回）: %s", e)
        return False


def _delete_rows(tenant_id: str, conversation_ids: list[str] | None) -> int | None:
    """删 `agent_attachments` 行。`conversation_ids=None` = 整个空间。

    🔴 返回 `None` = **这一次没删成**（调用方据此**不碰文件**）；返回 `0` = 删了、
    但本来就没有行。⚠️ 这两个值**必须分开** —— 合成一个 `0` 会让"删失败"和
    "没什么可删"长得一模一样，而前者会留下"行在、文件在"的活口子。
    """
    from ..models.base import get_meta_session

    session = get_meta_session()
    try:
        q = session.query(AgentAttachment).filter(
            AgentAttachment.tenant_id == tenant_id)
        if conversation_ids is not None:
            q = q.filter(AgentAttachment.conversation_id.in_(conversation_ids))
        n = q.delete(synchronize_session=False)
        session.commit()
        return int(n or 0)
    except Exception as e:  # noqa: BLE001 —— 同三条级联：后台动作不外抛
        session.rollback()
        logger.warning("📎 附件行未清除（tenant=%s）: %s", tenant_id, e)
        return None
    finally:
        session.close()


__all__ = [
    "ALLOWED_EXTS",
    "CELL_EXTS",
    "DOC_EXTS",
    "IMAGE_EXTS",
    "KIND_CHUNKED",
    "KIND_FULL",
    "KIND_IMAGE",
    "LIST_MAX_ROWS",
    "MAX_BATCH_FILES",
    "MAX_FILE_BYTES",
    "PARSED_SUFFIX",
    "PREVIEW_MAX_CHARS",
    "REWRITABLE_EXTS",
    "SMALL_TEXT_CHARS",
    "STATUS_FAILED",
    "STATUS_READY",
    "SUBDIR",
    "TABLE_EXTS",
    "TEXT_EXTS",
    "AgentAttachmentStore",
    "classify",
    "ext_of",
    "list_for_user",
    "purge_for_conversations",
    "purge_tenant",
]
