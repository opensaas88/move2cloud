"""Tests du pipeline de conversion : snapshot credentials, toggle checksums, ordre,
contrôles de compatibilité (pré-vol, source, conversion, démarrage)."""

import os

import pytest

import app.services.conversion_service as cs
from app.config import settings
from app.models.schemas import CheckLevel, TaskStatus
from app.services import disk_inspection, glance_service, s3_service
from tests.disk_images import (
    ESP_GUID,
    GIB,
    LINUX_FS_GUID,
    gpt_disk_head,
    mbr,
    qcow2_header,
    vmdk_sparse_header,
)

VMDK_BYTES = vmdk_sparse_header(capacity_bytes=10 * GIB)
QCOW2_BYTES = qcow2_header(size=10 * GIB)


@pytest.fixture
def _mock_pipeline(monkeypatch, tmp_path):
    """Neutralise S3/qemu/Glance et enregistre les appels reçus."""
    captured = {"disk_check_size": None, "download_total": None,
                "s3_creds": "unset", "ovh_creds": "unset", "order": [],
                "source": VMDK_BYTES, "disk_head": mbr([(0x83, 2048, 2048 * 1024, True)]),
                "compare": True, "convert_format": None, "upload_kwargs": None,
                "resize": None}

    def fake_head(s3_key, creds=None):
        captured["order"].append("head")
        captured["s3_creds"] = creds
        return {"ContentLength": len(captured["source"])}

    def fake_disk_check(required_bytes, path=cs.TEMP_DIR):
        captured["order"].append("disk_check")
        captured["disk_check_size"] = required_bytes
        return True

    def fake_read_head(s3_key, length, creds=None):
        captured["order"].append("preflight")
        return captured["source"][:length]

    def fake_download(s3_key, local_path, progress_callback=None, creds=None, total_size=None):
        captured["order"].append("download")
        captured["download_total"] = total_size
        captured["s3_creds"] = creds
        # Réservation d'espace visible pendant la conversion (GET /api/system/storage).
        captured["reservations"] = dict(cs._disk_reservations)
        with open(local_path, "wb") as fh:
            fh.write(captured["source"])
        return os.path.getsize(local_path)

    def fake_inspect_qemu(path, fmt, report):
        captured["order"].append("inspect")
        report.add(f"{fmt.value}.check", CheckLevel.OK, "ok")
        return {}

    def fake_qemu(source_path, qcow2_path, source_format):
        captured["order"].append("convert")
        captured["convert_format"] = source_format
        with open(qcow2_path, "wb") as fh:
            fh.write(b"QCOW2-CONTENT" * 1000)
        return True

    def fake_compare(source_path, source_format, qcow2_path):
        captured["order"].append("compare")
        return captured["compare"]

    def fake_check_converted(path, expected, report):
        captured["order"].append("check_output")
        return expected

    def fake_resize(path, target_gb):
        captured["resize"] = target_gb
        return True

    def fake_upload(**kwargs):
        captured["order"].append("upload")
        captured["ovh_creds"] = kwargs.get("creds")
        captured["upload_kwargs"] = kwargs
        return "img-fake-123"

    monkeypatch.setattr(s3_service, "check_object_exists", fake_head)
    monkeypatch.setattr(s3_service, "read_object_head", fake_read_head)
    monkeypatch.setattr(cs, "_check_disk_space", fake_disk_check)
    monkeypatch.setattr(s3_service, "download_from_s3", fake_download)
    monkeypatch.setattr(disk_inspection, "inspect_with_qemu", fake_inspect_qemu)
    monkeypatch.setattr(cs, "_run_qemu_convert", fake_qemu)
    monkeypatch.setattr(disk_inspection, "compare_images", fake_compare)
    monkeypatch.setattr(disk_inspection, "check_converted_image", fake_check_converted)
    monkeypatch.setattr(disk_inspection, "read_disk_head", lambda p: captured["disk_head"])
    monkeypatch.setattr(cs, "_resize_qcow2_header", fake_resize)
    monkeypatch.setattr(glance_service, "upload_to_glance", fake_upload)
    return captured


async def _run(task_id, s3_key="vmdk-uploads/x.vmdk", **kw):
    await cs._execute_pipeline(task_id=task_id, s3_key=s3_key, image_name="img", **kw)


def _set_source(captured, data):
    """Change le contenu source servi par S3 (pré-vol + téléchargement)."""
    captured["source"] = data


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
        assert _mock_pipeline["disk_check_size"] == len(VMDK_BYTES)
        # La taille connue est réinjectée dans le download (pas de HEAD redondant)
        assert _mock_pipeline["download_total"] == len(VMDK_BYTES)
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


async def test_disk_reservation_held_during_pipeline_then_released(_mock_pipeline):
    """Pendant le pipeline, l'espace réservé est taille × facteur ; libéré à la fin."""
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img")
    try:
        await _run(task.task_id)
        reserved, _work_dir = _mock_pipeline["reservations"][task.task_id]
        assert reserved == int(len(VMDK_BYTES) * cs.DISK_SPACE_FACTOR)
        assert task.task_id not in cs._disk_reservations
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_disk_reservation_released_on_failure(_mock_pipeline, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("panne qemu")

    monkeypatch.setattr(cs, "_run_qemu_convert", boom)
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img")
    try:
        await _run(task.task_id)
        assert task.status == TaskStatus.FAILED
        assert task.task_id in _mock_pipeline["reservations"]
        assert task.task_id not in cs._disk_reservations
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


# ──────────────────────────────────────────────
#  Contrôles de compatibilité
# ──────────────────────────────────────────────

async def test_pipeline_step_order(_mock_pipeline):
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img")
    try:
        await _run(task.task_id)
        assert task.status == TaskStatus.COMPLETED, task.error
        assert _mock_pipeline["order"] == [
            "head", "disk_check", "preflight", "download", "inspect",
            "convert", "compare", "check_output", "upload",
        ]
        assert task.source_format == "vmdk"
        assert task.compatibility is not None and not task.compatibility.errors
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_qcow2_source_is_supported(_mock_pipeline):
    _set_source(_mock_pipeline, QCOW2_BYTES)
    key = "vmdk-uploads/web.qcow2"
    task = cs.create_conversion_task(s3_key=key, image_name="img")
    try:
        await _run(task.task_id, s3_key=key)
        assert task.status == TaskStatus.COMPLETED, task.error
        assert task.source_format == "qcow2"
        assert _mock_pipeline["convert_format"] == "qcow2"
        # La sortie ne doit pas écraser la source de même nom
        assert _mock_pipeline["upload_kwargs"]["qcow2_path"].endswith("web.converted.qcow2")
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_preflight_rejects_mismatched_signature_before_download(_mock_pipeline):
    _set_source(_mock_pipeline, QCOW2_BYTES)  # contenu QCOW2 nommé .vmdk
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img")
    try:
        await _run(task.task_id)
        assert task.status == TaskStatus.FAILED
        assert "download" not in _mock_pipeline["order"]
        assert any(c.code == "format.signature" for c in task.compatibility.errors)
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_preflight_rejects_qcow2_with_backing_file(_mock_pipeline):
    _set_source(_mock_pipeline, qcow2_header(backing=True))
    key = "vmdk-uploads/child.qcow2"
    task = cs.create_conversion_task(s3_key=key, image_name="img")
    try:
        await _run(task.task_id, s3_key=key)
        assert task.status == TaskStatus.FAILED
        assert "download" not in _mock_pipeline["order"]
        assert [c.code for c in task.compatibility.errors] == ["qcow2.backing_file"]
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_compare_mismatch_fails_before_upload(_mock_pipeline):
    _mock_pipeline["compare"] = False
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img")
    try:
        await _run(task.task_id)
        assert task.status == TaskStatus.FAILED
        assert "upload" not in _mock_pipeline["order"]
        assert task.compatibility.errors[0].code == "output.compare"
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_compare_skipped_when_disabled(_mock_pipeline, monkeypatch):
    monkeypatch.setattr(settings, "verify_conversion", False)
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img")
    try:
        await _run(task.task_id)
        assert task.status == TaskStatus.COMPLETED
        assert "compare" not in _mock_pipeline["order"]
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_uefi_disk_detected_and_passed_to_glance(_mock_pipeline):
    _mock_pipeline["disk_head"] = gpt_disk_head(
        [(ESP_GUID, 2048, 206847), (LINUX_FS_GUID, 206848, 4_000_000)],
        disk_sectors=10 * GIB // 512,
    )
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img")
    try:
        await _run(task.task_id)
        assert task.status == TaskStatus.COMPLETED
        assert task.firmware == "uefi"
        assert _mock_pipeline["upload_kwargs"]["firmware"] == "uefi"
        assert task.compatibility.partition_table == "gpt"
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_min_disk_rounds_up_virtual_size(_mock_pipeline):
    _set_source(_mock_pipeline, vmdk_sparse_header(capacity_bytes=10 * GIB + 512 * 1024 * 1024))
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img")
    try:
        await _run(task.task_id)
        # 10,5 Go → 11 Go (Nova refuserait un flavor de 10 Go)
        assert task.min_disk_gb == 11
        assert _mock_pipeline["upload_kwargs"]["min_disk_gb"] == 11
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_shrink_applied_only_when_partitions_fit(_mock_pipeline):
    # Partition de ~2 Go sur un disque de 10 Go → réduction à 5 Go sûre
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img", min_disk_gb=5)
    try:
        await _run(task.task_id, min_disk_gb=5)
        assert _mock_pipeline["resize"] == 5
        assert task.min_disk_gb == 5
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_shrink_refused_when_partitions_exceed_target(_mock_pipeline):
    # Partition jusqu'à ~8 Go : réduire à 5 Go tronquerait des données
    _mock_pipeline["disk_head"] = mbr([(0x83, 2048, 8 * GIB // 512, True)])
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img", min_disk_gb=5)
    try:
        await _run(task.task_id, min_disk_gb=5)
        assert task.status == TaskStatus.COMPLETED
        assert _mock_pipeline["resize"] is None
        assert task.min_disk_gb == 10
        assert any(c.code == "resize.too_small" for c in task.compatibility.warnings)
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_truncated_download_is_rejected(_mock_pipeline, monkeypatch):
    def short_download(s3_key, local_path, progress_callback=None, creds=None, total_size=None):
        with open(local_path, "wb") as fh:
            fh.write(VMDK_BYTES[:100])
        return total_size

    monkeypatch.setattr(s3_service, "download_from_s3", short_download)
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img")
    try:
        await _run(task.task_id)
        assert task.status == TaskStatus.FAILED
        assert task.compatibility.errors[0].code == "source.download"
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_resize_failure_falls_back_to_virtual_size(_mock_pipeline, monkeypatch):
    monkeypatch.setattr(cs, "_resize_qcow2_header", lambda path, target: False)
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img", min_disk_gb=5)
    try:
        await _run(task.task_id, min_disk_gb=5)
        assert task.status == TaskStatus.COMPLETED
        assert task.min_disk_gb == 10
        assert "resize.failed" in [c.code for c in task.compatibility.warnings]
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_qemu_error_marks_task_failed(_mock_pipeline, monkeypatch):
    def broken(path, fmt, report):
        raise disk_inspection.QemuImgError("qemu-img info a échoué")

    monkeypatch.setattr(disk_inspection, "inspect_with_qemu", broken)
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img")
    try:
        await _run(task.task_id)
        assert task.status == TaskStatus.FAILED
        assert "qemu-img info" in task.error
        assert "convert" not in _mock_pipeline["order"]
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_conversion_failure_marks_task_failed(_mock_pipeline, monkeypatch):
    monkeypatch.setattr(cs, "_run_qemu_convert", lambda *a: False)
    task = cs.create_conversion_task(s3_key="vmdk-uploads/x.vmdk", image_name="img")
    try:
        await _run(task.task_id)
        assert task.status == TaskStatus.FAILED
        assert "VMDK" in task.error
    finally:
        cs._tasks.pop(task.task_id, None)
