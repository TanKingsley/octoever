"""把 Office 文档**转成 PDF**，给「文件」屏的右栏拿浏览器阅读器直接看。

## 为什么要这一层（2026-11-07）

用户在文件屏点一份 `.pptx`，看到的是**文字重排**（`doc_parser._parse_pptx` 逐页取文字、
`【第 N 页】` 分段）。那份文本是**给模型看的**，版式 / 位置 / 字体 / 背景 / 图片全丢
—— 生成出来的幻灯片像一份大纲。问的就是"能不能渲染之后预览"。

## 🔴 为什么是服务端转 PDF，⛔ 不是前端渲染 pptx

浏览器侧**没有**成熟的 pptx 渲染器（PPTXjs 那一族依赖老、复杂版式基本不保真），
而 PDF 那一档**这条链路已经通了**（`?inline=1` 的同源 URL + 浏览器自带阅读器，
`FilesView` 的 PDF 分支连 `#zoom=` 都接好了）⇒ 把 pptx 变成 pdf 就复用了整条现成链路。

## 形态

- **同步、阻塞**：调用方用 `asyncio.to_thread` 包（本仓 agent 路由的既有写法）。
- **串行**：模块级锁。LibreOffice 同时起多个实例在 2核4G 的机器上会互相踩
  （每个实例几百 MB），而"同一份文件被两个人同时点开"本来就该合并成一次转换。
- **用临时 profile**（`-env:UserInstallation`）：⛔ 不碰服务器上任何既有 LibreOffice
  用户目录；也避开"上一次转换崩了留下锁文件 ⇒ 之后每次都失败"那条经典死法。
- **先复制到临时目录再转**：⛔ 不让 soffice 在 `data/` 下留 `.~lock.*` 之类的垃圾，
  也不给它在附件目录里写任何东西的机会。

## 失败一律是**可读的错误码**，⛔ 不是裸异常

调用点要据此分档说话（"服务器没装转换引擎"与"这份文件转不出来"是两件事，
前者用户能找管理员、后者只能下载原文件）。码见 `RenderError.code`。
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

#: 今天只有 pptx。🔴 这里是**白名单**而不是"soffice 认什么就放什么"：
#: `docx` / `xlsx` / `pdf` 各自已经有**更好**的本地预览（docx-preview 排版 / 网格 /
#: 浏览器阅读器），转一道 PDF 只会更慢、更糊。将来要加先在这里加，调用点会跟着变。
RENDERABLE_EXTS: frozenset[str] = frozenset({"pptx"})

#: 一次转换的上限。2核4G 上 20 页以内的幻灯片通常 1~3s；60s 还转不完就是卡死了
#: （超时**必须杀**：留着的 soffice 会一直占内存，而用户那边早就走了）。
TIMEOUT_S: float = 60.0

#: 串行闸（理由见模块 docstring「形态」）。⚠️ 它只保护"同一进程内"，多副本部署时
#: 每个进程各转各的 —— 结果各自写各自的缓存文件，不冲突。
_LOCK = threading.Lock()


class RenderError(RuntimeError):
    """转换失败。`code` 是**给调用点分档用的**，⛔ 别拿 `message` 做判断。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def soffice_path() -> str | None:
    """找转换引擎。服务器镜像**默认没有装**（`Dockerfile` 里没有 libreoffice）
    ⇒ 这一条返回 `None` 是**正常状态**，调用点要说"没有装"，⛔ 不能说"文件坏了"。
    ⚠️ `.doc`（97-2003）的降级解析（`doc_parser._parse_doc_via_libreoffice`）找的是
    同一个可执行文件 —— 两处口径必须一致：装了它，DOC 解析与 PPT 预览**同时**可用。"""
    return shutil.which("soffice") or shutil.which("libreoffice")


def is_fresh(src: Path, out: Path) -> bool:
    """缓存是否可用。`out` 比 `src` 新 ⇒ 直接复用。

    🔴 判 `mtime` 而⛔ 只判"文件在"：转换中途被杀会**留下半截 pdf**，
    只判存在的话那份半截文件会被当成缓存**永久**发出去（阅读器报"文件已损坏"，
    而用户重开一百次都一样）。半截文件由下面的 `_looks_like_pdf` 兜住。"""
    try:
        return out.exists() and out.stat().st_size > 0 and out.stat().st_mtime >= src.stat().st_mtime
    except OSError:
        return False


def _looks_like_pdf(p: Path) -> bool:
    try:
        with p.open("rb") as f:
            return f.read(5) == b"%PDF-"
    except OSError:
        return False


def render_pdf(src: Path, out: Path) -> None:
    """把 `src`（`.pptx`）转成 `out`（PDF）。失败抛 `RenderError`。

    🔴 **先写临时文件、成功后再 `os.replace`**：`out` 一旦出现就必须是完整的一份
    （否则就是上面 `is_fresh` 说的那个"半截缓存永远发出去"）。`os.replace` 在同一
    文件系统上是原子的 —— 临时文件与目标**必须在同一目录**（⛔ 别用 `/tmp`）。
    ⚠️ 整段（含最后那次 `os.replace`）都在模块锁里：`.part` 是固定名字，锁外替换会
    把另一个线程刚写的半截文件换上去 —— 换了名字也换不走这道竞态。
    """
    exe = soffice_path()
    if not exe:
        raise RenderError(
            "no_engine",
            "服务器没有安装文档转换引擎（LibreOffice / soffice），这一份不能转成 PDF 预览。",
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out.with_name(out.name + ".part")

    with _LOCK:
        with tempfile.TemporaryDirectory(prefix="octo-render-") as td:
            work = Path(td)
            # 复制进临时目录：⛔ 别让 soffice 在 data/ 下留锁文件或任何垃圾
            local_src = work / src.name
            try:
                shutil.copyfile(src, local_src)
            except OSError as e:
                raise RenderError("failed", f"读取原文件失败：{e}") from e
            profile = work / "profile"
            profile.mkdir()
            cmd = [
                exe,
                "--headless", "--norestore", "--nolockcheck",
                # 唯一 profile：并发/上次崩溃残留都不会互相影响
                f"-env:UserInstallation={profile.resolve().as_uri()}",
                # ⚠️ 不写死 `impress_pdf_Export`：soffice 按**输入类型**自己选 filter
                # （pptx 会走 Impress）。将来 `RENDERABLE_EXTS` 加 docx 时这一行不用改。
                "--convert-to", "pdf",
                "--outdir", str(work),
                str(local_src),
            ]
            t0 = time.monotonic()
            try:
                proc = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT_S)
            except subprocess.TimeoutExpired as e:
                raise RenderError(
                    "timeout",
                    f"转换超过 {int(TIMEOUT_S)} 秒仍未完成（这份文件可能太大或内容有损）。",
                ) from e
            produced = work / (local_src.stem + ".pdf")
            if proc.returncode != 0 or not produced.exists():
                tail = (proc.stderr or b"").decode("utf-8", "replace").strip()[-300:]
                logger.warning("📎 文档转 PDF 失败（rc=%s, %s）: %s",
                               proc.returncode, src.name, tail)
                raise RenderError("failed", "这份文件转成 PDF 失败（文件可能已损坏）。")
            if not _looks_like_pdf(produced):
                raise RenderError("failed", "转换产物不是一个 PDF（引擎行为异常）。")
            try:
                os.replace(produced, tmp_out)
            except OSError as e:
                raise RenderError("failed", f"写入缓存失败：{e}") from e
            logger.info("📎 文档已转 PDF（%.1fs, %d 字节）: %s",
                        time.monotonic() - t0, tmp_out.stat().st_size, src.name)
            # 🔴 替换也**必须在锁里**：`.part` 是固定文件名，锁外替换时另一个线程
            # 可能已经开始写下一份 `.part` ⇒ 会把**别人的半截文件**换上去
            # （原子性只保证"不会读到写了一半的目标"，不保证"换上去的是自己那份"）。
            os.replace(tmp_out, out)


def ensure_pdf(src: Path, out: Path) -> bool:
    """确保 `out` 是一份**当前**的 PDF。返回 `True` = 这次真的转了一次（否则命中缓存）。

    失败语义与 `render_pdf` 相同（抛 `RenderError`）—— ⛔ 不要在这里吞掉。
    """
    if is_fresh(src, out):
        return False
    render_pdf(src, out)
    return True
