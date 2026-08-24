"""Tests du pipeline de conversion : snapshot credentials, toggle checksums, ordre."""

import os

import pytest

import app.services.conversion_service as cs
from app.config import settings
from app.models.schemas import TaskStatus
from app.services import glance_service, s3_service


@pytest.fixture
def _mock_pipeline(monkeypatch, tmp_path):
    """Neutralise S3/qemu/Glance et enregistre les credentials reçues."""
    captured = {"disk_check_size": None, "download_total": None,
                "s3_creds": "unset", "ovh_creds": "unset", "order": []}

    def fake_head(s3_key, creds=None):
        captured["order"].append("head")
        captured["s3_creds"] = creds
        return {"ContentLength": 10 * 1024 * 1024}

    def fake_disk_check(required_bytes, path=cs.TEMP_DIR):
        captured["order"].append("disk_check")
        captured["disk_check_size"] = required_bytes
        return True

    def fake_download(s3_key, local_path, progress_callback=None, creds=None, total_size=None):
        captured["order"].append("download")
        captured["download_total"] = total_size
        captured["s3_creds"] = creds
        with open(local_path, "wb") as fh:
            fh.write(b"VMDK-CONTENT" * 1000)
        return os.path.getsize(local_path)

    def fake_qemu(vmdk_path, qcow2_path):
        captured["order"].append("convert")
        with open(qcow2_path, "wb") as fh:
            fh.write(b"QCOW2-CONTENT" * 1000)
        return True

    def fake_upload(**kwargs):
        captured["order"].append("upload")
        captured["ovh_creds"] = kwargs.get("creds")
        return "img-fake-123"

    monkeypatch.setattr(s3_service, "check_object_exists", fake_head)
    monkeypatch.setattr(cs, "_check_disk_space", fake_disk_check)
    monkeypatch.setattr(s3_service, "download_from_s3", fake_download)
    monkeypatch.setattr(cs, "_run_qemu_convert", fake_qemu)
    monkeypatch.setattr(cs, "_get_image_info", lambda p: {})
    monkeypatch.setattr(glance_service, "upload_to_glance", fake_upload)
    return captured


async def _run(task_id, **kw):
    await cs._execute_pipeline(task_id=task_id, s3_key="vmdk-uploads/x.vmdk",
                               image_name="img", **kw)


async def test_pipeline_success_and_credential_snapshot(_mock_pipeline):
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img")
    try:
        await _run(task.task_id, s3_creds="S3-SNAP", ovh_creds="OVH-SNAP")
        assert task.status == TaskStatus.COMPLETED
        assert task.glance_image_id == "img-fake-123"
        # Le snapshot de credentials est bien propagé aux services
        assert _mock_pipeline["s3_creds"] == "S3-SNAP"
        assert _mock_pipeline["ovh_creds"] == "OVH-SNAP"
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_disk_check_runs_before_download(_mock_pipeline):
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img")
    try:
        await _run(task.task_id)
        order = _mock_pipeline["order"]
        assert order.index("disk_check") < order.index("download")
        # La vérification d'espace utilise la taille annoncée (Étape 0)
        assert _mock_pipeline["disk_check_size"] == 10 * 1024 * 1024
        # La taille connue est réinjectée dans le download (pas de HEAD redondant)
        assert _mock_pipeline["download_total"] == 10 * 1024 * 1024
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_checksums_computed_when_enabled(_mock_pipeline, monkeypatch):
    monkeypatch.setattr(settings, "compute_checksums", True)
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img")
    try:
        await _run(task.task_id)
        assert task.source_sha256 is not None and len(task.source_sha256) == 64
        assert task.qcow2_sha256 is not None and len(task.qcow2_sha256) == 64
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_checksums_skipped_when_disabled(_mock_pipeline, monkeypatch):
    monkeypatch.setattr(settings, "compute_checksums", False)
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img")
    try:
        await _run(task.task_id)
        assert task.status == TaskStatus.COMPLETED
        assert task.source_sha256 is None
        assert task.qcow2_sha256 is None
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_pipeline_fails_when_disk_insufficient(_mock_pipeline, monkeypatch):
    monkeypatch.setattr(cs, "_check_disk_space", lambda *a, **k: False)
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img")
    try:
        await _run(task.task_id)
        assert task.status == TaskStatus.FAILED
        # Échec AVANT téléchargement
        assert "download" not in _mock_pipeline["order"]
    finally:
        cs._tasks.pop(task.task_id, None)
