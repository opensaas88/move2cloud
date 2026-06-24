"""Tests du calcul d'empreinte SHA-256 et de son intégration au rapport."""

import hashlib

import app.services.conversion_service as cs
from app.models.schemas import TaskStatus
from app.services import report_service


def test_compute_sha256_matches_hashlib(tmp_path):
    payload = b"VMware disk content \x00\x01\x02" * 5000
    f = tmp_path / "disk.vmdk"
    f.write_bytes(payload)
    expected = hashlib.sha256(payload).hexdigest()
    assert cs._compute_sha256(str(f)) == expected
    assert len(cs._compute_sha256(str(f))) == 64


def test_compute_sha256_streams_in_blocks(tmp_path):
    # Petit chunk pour forcer plusieurs itérations de lecture
    payload = b"x" * (3 * 1024 * 1024)
    f = tmp_path / "big.qcow2"
    f.write_bytes(payload)
    expected = hashlib.sha256(payload).hexdigest()
    assert cs._compute_sha256(str(f), chunk_size=1024) == expected


def test_report_includes_integrity_section():
    task = cs.create_conversion_task(
        s3_key="vmdk-uploads/srv01.vmdk", image_name="srv01",
        min_disk_gb=20, min_ram_mb=2048,
    )
    task.status = TaskStatus.COMPLETED
    task.source_sha256 = "a" * 64
    task.qcow2_sha256 = "b" * 64
    try:
        html = report_service.render_html(task)
        assert "Intégrité des données" in html
        assert "a" * 64 in html
        assert "b" * 64 in html
        assert "SHA-256 source" in html
    finally:
        cs._tasks.pop(task.task_id, None)


def test_report_omits_integrity_when_absent():
    task = cs.create_conversion_task(s3_key="k.vmdk", image_name="img")
    task.status = TaskStatus.COMPLETED
    try:
        html = report_service.render_html(task)
        assert "Intégrité des données" not in html
    finally:
        cs._tasks.pop(task.task_id, None)


def test_report_shows_profile_when_not_default():
    task = cs.create_conversion_task(s3_key="k.vmdk", image_name="img")
    task.status = TaskStatus.COMPLETED
    task.profile = "acme-corp"
    try:
        html = report_service.render_html(task)
        assert "Client / profil" in html
        assert "acme-corp" in html
    finally:
        cs._tasks.pop(task.task_id, None)


def test_task_tagged_with_active_profile():
    from app.config import config_store
    config_store.create_profile("client-x")
    task = cs.create_conversion_task(s3_key="k.vmdk", image_name="img")
    try:
        assert task.profile == "client-x"
    finally:
        cs._tasks.pop(task.task_id, None)
