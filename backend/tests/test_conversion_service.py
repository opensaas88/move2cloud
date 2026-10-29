"""Tests des fonctions pures du service de conversion."""

from datetime import datetime, timedelta, timezone

import app.services.conversion_service as cs
from app.config import settings
from app.models.schemas import TaskInfo, TaskStatus


def test_build_qemu_cmd_compress_on(monkeypatch):
    monkeypatch.setattr(settings, "qemu_compress", True)
    monkeypatch.setattr(settings, "qemu_coroutines", 8)
    monkeypatch.setattr(settings, "qemu_out_of_order", True)
    cmd = cs._build_qemu_cmd("in.vmdk", "out.qcow2")
    assert "-c" in cmd
    assert "-m" in cmd and "8" in cmd
    assert "-W" not in cmd  # incompatible avec la compression
    assert cmd[-2:] == ["in.vmdk", "out.qcow2"]


def test_build_qemu_cmd_compress_off(monkeypatch):
    monkeypatch.setattr(settings, "qemu_compress", False)
    monkeypatch.setattr(settings, "qemu_coroutines", 4)
    monkeypatch.setattr(settings, "qemu_out_of_order", True)
    cmd = cs._build_qemu_cmd("in.vmdk", "out.qcow2")
    assert "-c" not in cmd
    assert "-W" in cmd
    assert "-m" in cmd and "4" in cmd


def test_create_task_has_timestamps():
    task = cs.create_conversion_task(s3_key="k.vmdk", image_name="img")
    assert task.status == TaskStatus.PENDING
    assert task.created_at and task.updated_at
    cs._tasks.pop(task.task_id, None)


def test_eviction_removes_only_old_terminal(monkeypatch):
    cs._tasks.clear()
    old = TaskInfo(task_id="old", status=TaskStatus.COMPLETED)
    old.updated_at = (
        datetime.now(timezone.utc)
        - timedelta(seconds=settings.task_retention_seconds + 60)
    ).isoformat()
    recent = TaskInfo(task_id="recent", status=TaskStatus.COMPLETED)
    running = TaskInfo(task_id="run", status=TaskStatus.CONVERTING)
    running.updated_at = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    for t in (old, recent, running):
        cs._tasks[t.task_id] = t

    cs._evict_old_tasks()

    assert "old" not in cs._tasks       # terminal + expiré → évincé
    assert "recent" in cs._tasks        # terminal mais récent → conservé
    assert "run" in cs._tasks           # actif → jamais évincé
    cs._tasks.clear()


def test_get_task_unknown_returns_none():
    assert cs.get_task("does-not-exist") is None


def test_build_qemu_cmd_forces_source_format(monkeypatch):
    monkeypatch.setattr(settings, "qemu_compress", True)
    cmd = cs._build_qemu_cmd("in.qcow2", "out.qcow2", "qcow2")
    assert cmd[:6] == ["qemu-img", "convert", "-f", "qcow2", "-O", "qcow2"]


def test_create_task_records_source_format_and_firmware():
    task = cs.create_conversion_task(s3_key="up/web.qcow2", image_name="img", firmware="uefi")
    try:
        assert task.source_format == "qcow2"
        assert task.firmware == "uefi"
    finally:
        cs._tasks.pop(task.task_id, None)
