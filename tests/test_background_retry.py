"""后台任务 A2b 冒烟：text_chars 回填失败重试 + 死信台账跨重启重试。

- 每文档最多 _BACKFILL_ATTEMPTS 次退避重试（瞬时 OCR/DB/解析故障自愈）
- 重试仍失败 → 死信台账 data/{tenant}/backfill_failed.json，下次启动先重试死信
- 原始文件缺失保持 NULL、不进死信；成功/永久失败后台账收敛
"""

from __future__ import annotations

import json

import pytest

import octoever.config as _cfg
import octoever.background as bg
from octoever.models.base import get_meta_session
from octoever.models.utilities import DocEntry


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(_cfg.Settings, "project_root", property(lambda self: tmp_path))
    monkeypatch.setattr(bg, "_BACKFILL_RETRY_DELAYS", (0, 0))  # 测试不真睡
    return tmp_path


class _FakeRegistry:
    def iter_active(self):
        return iter(["t1"])


class _FakeStore:
    """get_content 可按 doc_id 配「再失败 N 次」，模拟 OCR/解析瞬时故障。"""

    def __init__(self, files_dir, fail_map=None):
        self._files_dir = files_dir
        self._fail_map = fail_map or {}
        self._content_calls = 0

    def get_content(self, doc_id):
        self._content_calls += 1
        if self._fail_map.get(doc_id, 0) > 0:
            self._fail_map[doc_id] -= 1
            raise RuntimeError("ocr timeout")
        return f"content-{doc_id}"


def _insert_doc(doc_id: str) -> None:
    s = get_meta_session()
    try:
        s.add(DocEntry(id=doc_id, tenant_id="t1", kb_id="kb", filename=f"{doc_id}.txt",
                       file_type="txt", file_size=8, chunk_count=0, status="completed",
                       created_at="2026-01-01 00:00", text_chars=None))
        s.commit()
    finally:
        s.close()


def _text_chars(doc_id: str):
    s = get_meta_session()
    try:
        row = s.query(DocEntry).filter(DocEntry.id == doc_id).first()
        return row.text_chars if row else None
    finally:
        s.close()


def _ledger(tmp_path) -> dict:
    p = tmp_path / "data" / "t1" / "backfill_failed.json"
    return json.loads(p.read_text()) if p.exists() else None


def _arm(monkeypatch, tmp_path, fail_map=None):
    store = _FakeStore(tmp_path / "data" / "t1" / "docs", fail_map)
    store._files_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("octoever.tenant.get_tenant_registry", lambda: _FakeRegistry())
    monkeypatch.setattr("octoever.utils.doc_store.get_doc_store", lambda tenant_id=None: store)
    return store


@pytest.mark.asyncio
async def test_backfill_success_and_transient_retry(monkeypatch, tmp_path):
    """正常文档一次成功；瞬时故障文档重试到第 3 次成功，二者都回填、无死信。"""
    store = _arm(monkeypatch, tmp_path, fail_map={"transient": 2})
    for d in ("ok", "transient"):
        _insert_doc(d)
        (store._files_dir / f"{d}.txt").write_text("x")

    await bg.run_text_chars_backfill()

    assert _text_chars("ok") == len("content-ok")
    assert _text_chars("transient") == len("content-transient"), "瞬时故障应重试成功"
    assert store._fail_map["transient"] == 0, "3 次尝试耗尽重试额度"
    assert _ledger(tmp_path) is None, "全部成功不写死信台账"


@pytest.mark.asyncio
async def test_dead_letter_written_then_retried_next_run(monkeypatch, tmp_path):
    """重试仍失败 → 写死信台账；下次启动（故障恢复）先重试死信并成功移除。"""
    store = _arm(monkeypatch, tmp_path, fail_map={"always-fail": 999})
    _insert_doc("always-fail")
    (store._files_dir / "always-fail.txt").write_text("x")

    await bg.run_text_chars_backfill()  # 第 1 轮：3 次都失败

    ledger = _ledger(tmp_path)
    assert ledger is not None and "always-fail" in ledger
    assert ledger["always-fail"]["attempts"] == 1
    assert "ocr timeout" in ledger["always-fail"]["error"]
    assert _text_chars("always-fail") is None, "失败后保持 NULL"

    # 故障恢复：get_content 不再抛 → 重启后死信重试成功
    store._fail_map["always-fail"] = 0
    await bg.run_text_chars_backfill()

    assert _text_chars("always-fail") == len("content-always-fail")
    ledger2 = _ledger(tmp_path)
    assert ledger2 is None or "always-fail" not in ledger2, "成功后从死信台账移除"


@pytest.mark.asyncio
async def test_missing_raw_file_stays_null_no_dead_letter(monkeypatch, tmp_path):
    """原始文件缺失：保持 NULL、不进死信、不误回填 0。"""
    store = _arm(monkeypatch, tmp_path, fail_map={})
    _insert_doc("nofile")  # 不创建对应原始文件

    await bg.run_text_chars_backfill()

    assert _text_chars("nofile") is None, "文件缺失保持 NULL"
    assert _ledger(tmp_path) is None, "文件缺失是永久态，不进死信"


@pytest.mark.asyncio
async def test_dead_letter_doc_with_missing_file_removed(monkeypatch, tmp_path):
    """死信台账里的文档原始文件被删 → 永久失败，从台账移除（不再无限重试）。"""
    store = _arm(monkeypatch, tmp_path, fail_map={"gone": 999})
    _insert_doc("gone")
    (store._files_dir / "gone.txt").write_text("x")

    await bg.run_text_chars_backfill()
    assert "gone" in _ledger(tmp_path)

    (store._files_dir / "gone.txt").unlink()  # 重启前文件被清掉
    await bg.run_text_chars_backfill()

    ledger2 = _ledger(tmp_path)
    assert ledger2 is None or "gone" not in ledger2, "文件缺失的永久失败应从台账移除"
    assert _text_chars("gone") is None
