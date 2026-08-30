"""
doc 处理状态机 —— 执行中守卫 + task 句柄 + 重启恢复。

覆盖：
- _launch_process 同一 (tenant, doc) 重复启动被拦截（防并发重复处理）
- add() 对正在处理的文档拒绝覆盖（抛 ValueError）
- process() 对正在处理的文档跳过（不重置 status / 不重复启动）
- recover_interrupted_docs 把重启残留的 processing 标记为 failed
- drain_doc_processes 停机排干在跑任务（完成 / 超时取消）

依赖 conftest 的 meta DB 临时 SQLite 重定向；chroma 用桩替代避免碰真实向量库。
"""

from __future__ import annotations

import asyncio

import pytest

from octoever.models.base import get_meta_session
from octoever.models.utilities import DocEntry as DocModel
from octoever.utils.doc_store import (
    _PROCESS_TASKS,
    DocStore,
    drain_doc_processes,
    recover_interrupted_docs,
)


class _FakeCol:
    def __init__(self):
        self.metadata = {}

    def count(self):
        return 0

    def upsert(self, **kwargs):
        pass

    def delete(self, **kwargs):
        pass

    def modify(self, metadata=None):
        self.metadata.update(metadata or {})


class _FakeClient:
    def get_or_create_collection(self, *args, **kwargs):
        return _FakeCol()

    def get_collection(self, *args, **kwargs):
        raise LookupError("missing")

    def delete_collection(self, *args, **kwargs):
        pass


@pytest.fixture(autouse=True)
def _fake_chroma(monkeypatch):
    """桩 chroma：测试不碰真实向量库。"""
    from octoever.utils import doc_store as _ds

    monkeypatch.setattr(_ds, "get_chroma_client", lambda *a, **k: _FakeClient())


def _make_store(tenant: str = "guard") -> DocStore:
    return DocStore(tenant_id=tenant)


def _cleanup_tasks() -> None:
    for key, task in list(_PROCESS_TASKS.items()):
        if not task.done():
            task.cancel()
    _PROCESS_TASKS.clear()


@pytest.mark.asyncio
async def test_launch_guard_blocks_duplicate(monkeypatch):
    """同一 doc 已在处理中 → 第二次 _launch_process 返回 False（守卫拦截）。"""
    store = _make_store()

    async def slow_process(self, doc_id, filename, raw, existing_id):
        await asyncio.sleep(0.05)

    monkeypatch.setattr(DocStore, "_process", slow_process)
    try:
        assert store._launch_process("doc1", "a.txt", b"x", None) is True
        assert store._is_processing("doc1") is True
        # 第二次：拦截
        assert store._launch_process("doc1", "a.txt", b"x", None) is False

        task = _PROCESS_TASKS[(store._tenant_id, "doc1")]
        await task
        await asyncio.sleep(0)  # 让 done_callback 清理登记表
        assert store._is_processing("doc1") is False
    finally:
        _cleanup_tasks()


@pytest.mark.asyncio
async def test_add_rejects_processing_doc():
    """add() 对正在处理的同名文档拒绝覆盖（ValueError），不写坏状态。"""
    store = _make_store("guard_add")
    entry = await store.add("same.txt", b"hello world", preview_only=True, kb_id="kb1")

    # 模拟该文档已有处理任务在跑
    fake = asyncio.ensure_future(asyncio.sleep(5))
    _PROCESS_TASKS[(store._tenant_id, entry.id)] = fake
    try:
        with pytest.raises(ValueError):
            await store.add("same.txt", b"hello world", preview_only=False, kb_id="kb1")
    finally:
        fake.cancel()
        _cleanup_tasks()


@pytest.mark.asyncio
async def test_process_skips_when_already_processing():
    """process() 对正在处理的文档直接返回，不重置 status / 不重复启动。"""
    store = _make_store("guard_proc")
    entry = await store.add("doc.txt", b"content", preview_only=True, kb_id="kb1")

    fake = asyncio.ensure_future(asyncio.sleep(5))
    _PROCESS_TASKS[(store._tenant_id, entry.id)] = fake
    try:
        before = dict(_PROCESS_TASKS)
        returned = await store.process(entry.id)
        assert returned is not None
        assert returned.id == entry.id
        # 未新增/替换任务
        assert dict(_PROCESS_TASKS) == before
        assert _PROCESS_TASKS[(store._tenant_id, entry.id)] is fake
        # 状态仍为 add 写入的 pending（未被重置/打断）
        session = get_meta_session()
        try:
            row = session.query(DocModel).filter(DocModel.id == entry.id).first()
            assert row.status == "pending"
        finally:
            session.close()
    finally:
        fake.cancel()
        _cleanup_tasks()


def test_recover_interrupted_docs_marks_failed():
    """重启恢复：processing 残留文档 → failed + 明确错误。"""
    session = get_meta_session()
    try:
        session.add(DocModel(
            id="docx1", tenant_id="recover", kb_id="kb1", filename="f.txt",
            file_type="txt", file_size=10, chunk_count=0,
            status="processing", error="", stages=[], created_at="2026-08-30 12:00",
        ))
        session.commit()
    finally:
        session.close()

    n = recover_interrupted_docs()
    assert n == 1

    session = get_meta_session()
    try:
        row = session.query(DocModel).filter(DocModel.id == "docx1").first()
        assert row.status == "failed"
        assert "重启" in (row.error or "")
        assert row.stages and row.stages[-1]["stage"] == "interrupt"
    finally:
        session.close()


def test_recover_interrupted_docs_idempotent():
    """无 processing 残留 → 返回 0（幂等）。"""
    session = get_meta_session()
    try:
        session.add(DocModel(
            id="docx2", tenant_id="recover2", kb_id="kb1", filename="g.txt",
            file_type="txt", file_size=10, chunk_count=0,
            status="completed", error="", stages=[], created_at="2026-08-30 12:00",
        ))
        session.commit()
    finally:
        session.close()
    assert recover_interrupted_docs() == 0


@pytest.mark.asyncio
async def test_drain_waits_for_inflight(monkeypatch):
    """drain_doc_processes 等待在跑任务自然完成（返回 0 = 无超时取消）。"""
    store = _make_store("guard_drain")

    async def slow_process(self, doc_id, filename, raw, existing_id):
        await asyncio.sleep(0.05)

    monkeypatch.setattr(DocStore, "_process", slow_process)
    try:
        assert store._launch_process("doc_d1", "a.txt", b"x", None) is True
        assert store._launch_process("doc_d2", "b.txt", b"y", None) is True
        cancelled = await drain_doc_processes(timeout=2)
        assert cancelled == 0
        assert not any(not t.done() for t in _PROCESS_TASKS.values())
    finally:
        _cleanup_tasks()


@pytest.mark.asyncio
async def test_drain_cancels_on_timeout(monkeypatch):
    """drain 超时 → 取消在跑任务（返回被取消数），登记表随后清理。"""
    store = _make_store("guard_drain2")

    async def long_process(self, doc_id, filename, raw, existing_id):
        await asyncio.sleep(30)

    monkeypatch.setattr(DocStore, "_process", long_process)
    try:
        assert store._launch_process("doc_l", "a.txt", b"x", None) is True
        cancelled = await drain_doc_processes(timeout=0.1)
        assert cancelled == 1
        await asyncio.sleep(0)  # 让 done_callback 清理
        assert store._is_processing("doc_l") is False
    finally:
        _cleanup_tasks()
