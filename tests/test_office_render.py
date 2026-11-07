"""`utils/office_render` 的装置 —— Office 转 PDF（2026-11-07，「PPT 渲染后预览」）。

用一个**假的 `soffice` 脚本**代替真的 LibreOffice：真引擎不在 CI 镜像里
（`Dockerfile` 没有装），而这一层要守的东西恰好**都不依赖真引擎**：

| # | 形状 | 错了会怎样（全都是静默的） |
|---|---|---|
| ① | 转成功 ⇒ `out` 是一份**真 PDF**、`ensure_pdf` 第二次命中缓存不回 `True` | 每次都重转 ⇒ 点一次等三秒 |
| ② | 没有引擎 ⇒ `no_engine`（⛔ 不是 `failed`） | 前端只能说"这份文件转不出来"，用户去重传一份好的 |
| ③ | 引擎退出码非 0 ⇒ `failed`，且**不留任何半截产物** | 半截 pdf 被当成缓存**永久**发出去（阅读器报损坏，重开一百次都一样） |
| ④ | 产物不是 PDF（引擎行为异常）⇒ `failed` | 同上 —— `%PDF-` 魔数闸就是这一条 |
| ⑤ | 超时 ⇒ `timeout`，子进程被**杀** | 卡死的 soffice 一直占内存，而用户早走了 |
| ⑥ | 先写 `.part` 再原子替换 ⇒ 目标要么不存在、要么完整 | 并发读到一个正在写的文件 |

🔴 `PATH` 用 `monkeypatch.setenv` 换 —— `soffice_path()` 每次调用都 `shutil.which`，
⛔ 没有进程级缓存（有的话"装上引擎要重启进程"这件事会被伪装成"装了也没用"）。
"""

from __future__ import annotations

import os
import stat

import pytest

from octoever.utils import office_render as R


def _fake_soffice(tmp_path, body: str):
    """在 `tmp_path/bin` 里放一份假的 `soffice`，并把 PATH 指过去。"""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    exe = bin_dir / "soffice"
    exe.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return bin_dir


def _pdf_writer() -> str:
    """假的转换：从参数里找 `--outdir` 与最后一个参数（源文件），往 outdir 写一份 PDF。"""
    return (
        'out=""\nprev=""\nlast=""\n'
        'for a in "$@"; do\n'
        '  if [ "$prev" = "--outdir" ]; then out="$a"; fi\n'
        '  prev="$a"; last="$a"\n'
        'done\n'
        'name=$(basename "$last" .pptx)\n'
        'printf "%%PDF-1.4\\n%%fake\\n" > "$out/$name.pdf"\n'
        'exit 0\n'
    )


def _src(tmp_path):
    src = tmp_path / "att1.pptx"
    src.write_bytes(b"PK\x03\x04not-a-real-pptx")
    return src


def test_render_writes_a_real_pdf_then_serves_from_cache(tmp_path, monkeypatch):
    bin_dir = _fake_soffice(tmp_path, _pdf_writer())
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    src = _src(tmp_path)
    out = tmp_path / "att1.render.pdf"

    assert R.ensure_pdf(src, out) is True, "第一次必须真转（返回 True = 转了一次）"
    assert out.exists() and out.read_bytes().startswith(b"%PDF-"), "产物必须是一份 PDF"
    assert R.ensure_pdf(src, out) is False, "第二次必须命中缓存（⛔ 别每次都重转）"
    # 源文件比缓存新 ⇒ 必须重转（用 mtime 判，而不是"文件在就行"）
    os.utime(src, (out.stat().st_mtime + 10, out.stat().st_mtime + 10))
    assert R.ensure_pdf(src, out) is True, "源文件更新后必须重转"


def test_missing_engine_is_no_engine_not_failed(tmp_path, monkeypatch):
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    with pytest.raises(R.RenderError) as ei:
        R.render_pdf(_src(tmp_path), tmp_path / "x.render.pdf")
    assert ei.value.code == "no_engine", (
        f"没装引擎必须是 no_engine（前端据此说「服务器没装转换引擎」），实得 {ei.value.code}"
    )


def test_engine_failure_leaves_no_half_product(tmp_path, monkeypatch):
    bin_dir = _fake_soffice(tmp_path, "exit 1\n")
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    out = tmp_path / "y.render.pdf"
    with pytest.raises(R.RenderError) as ei:
        R.render_pdf(_src(tmp_path), out)
    assert ei.value.code == "failed", ei.value.code
    assert not out.exists(), (
        "失败必须**一个字都不留** —— 半截 pdf 会被 is_fresh 当成缓存永久发出去"
    )
    assert not out.with_name(out.name + ".part").exists(), "临时文件也不许留"


def test_non_pdf_output_is_rejected(tmp_path, monkeypatch):
    body = (
        'out=""\nprev=""\nlast=""\n'
        'for a in "$@"; do\n'
        '  if [ "$prev" = "--outdir" ]; then out="$a"; fi\n'
        '  prev="$a"; last="$a"\n'
        'done\n'
        'printf "not a pdf" > "$out/$(basename "$last" .pptx).pdf"\n'
    )
    bin_dir = _fake_soffice(tmp_path, body)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    out = tmp_path / "z.render.pdf"
    with pytest.raises(R.RenderError) as ei:
        R.render_pdf(_src(tmp_path), out)
    assert ei.value.code == "failed" and not out.exists(), ei.value.code


def test_timeout_kills_the_child(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "TIMEOUT_S", 0.2)
    bin_dir = _fake_soffice(tmp_path, "sleep 5\n")
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    out = tmp_path / "t.render.pdf"
    with pytest.raises(R.RenderError) as ei:
        R.render_pdf(_src(tmp_path), out)
    assert ei.value.code == "timeout", ei.value.code
    assert not out.exists()


def test_renderable_exts_is_a_closed_set():
    """白名单是**封闭集合**，⛔ "soffice 认什么就放什么"。

    docx / xlsx / pdf 各自已经有更好的本地预览（docx-preview / 网格 / 浏览器阅读器），
    转一道 PDF 只会更慢、更糊 ⇒ 加进来必须是有意识的决定，顺带改这里。
    """
    assert R.RENDERABLE_EXTS == frozenset({"pptx"}), R.RENDERABLE_EXTS
