"""Tests du rapport de migration (HTML) et des métadonnées de tâche."""

import pytest

import app.services.conversion_service as cs
from app.models.schemas import S3Credentials, TaskStatus
from app.services import report_service, s3_service


def _make_completed_task():
    task = cs.create_conversion_task(
        s3_key="vmdk-uploads/srv01.vmdk", image_name="srv01-migrated",
        min_disk_gb=50, min_ram_mb=4096, disk_bus="scsi", os_type="linux",
    )
    task.status = TaskStatus.COMPLETED
    task.glance_image_id = "img-12345"
    task.source_size_bytes = 12 * 1024**3
    task.qcow2_size_bytes = 7 * 1024**3
    task.region = "gra"
    return task


def test_render_html_contains_key_facts():
    task = _make_completed_task()
    html = report_service.render_html(task)
    cs._tasks.pop(task.task_id, None)
    assert "Rapport de migration" in html
    assert "Souveraineté" in html
    assert "img-12345" in html
    assert "Gravelines" in html
    assert "France" in html


def test_report_endpoint_ok(client):
    task = _make_completed_task()
    try:
        res = client.get(f"/api/conversion/tasks/{task.task_id}/report")
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("text/html")
        assert "srv01-migrated" in res.text
    finally:
        cs._tasks.pop(task.task_id, None)


def test_report_download_sets_disposition(client):
    task = _make_completed_task()
    try:
        res = client.get(f"/api/conversion/tasks/{task.task_id}/report?download=1")
        assert res.status_code == 200
        assert "attachment" in res.headers.get("content-disposition", "")
    finally:
        cs._tasks.pop(task.task_id, None)


def test_report_unknown_task_404(client):
    assert client.get("/api/conversion/tasks/nope/report").status_code == 404


def test_create_task_stores_metadata():
    task = cs.create_conversion_task(
        s3_key="k.vmdk", image_name="img", min_disk_gb=20,
        min_ram_mb=2048, disk_bus="ide", os_type="windows",
    )
    cs._tasks.pop(task.task_id, None)
    assert task.min_disk_gb == 20
    assert task.disk_bus == "ide"
    assert task.os_type == "windows"


def test_report_includes_compatibility_checks_escaped():
    from app.models.schemas import CheckLevel, CompatibilityReport, SourceFormat

    task = _make_completed_task()
    task.source_format = "qcow2"
    task.firmware = "uefi"
    report = CompatibilityReport(source_format=SourceFormat.QCOW2, partition_table="gpt")
    report.add("format.signature", CheckLevel.OK, "Signature QCOW2 valide")
    report.add("guest.virtio_windows", CheckLevel.WARNING, "<script>alert(1)</script>")
    task.compatibility = report
    html = report_service.render_html(task)
    cs._tasks.pop(task.task_id, None)
    assert "Contrôles de compatibilité" in html
    assert "Signature QCOW2 valide" in html
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html
    assert "Taille source (QCOW2)" in html
    assert "UEFI" in html


def test_report_includes_archive_section():
    from app.models.schemas import ArchiveSummary, CompatibilityReport, FirmwareType, SourceFormat

    task = _make_completed_task()
    task.compatibility = CompatibilityReport(archive=ArchiveSummary(
        format=SourceFormat.VZDUMP, vm_name="pve-<web>", guest_os="l26", firmware=FirmwareType.UEFI,
        memory_mb=2048, cpus=2, boot_disk="drive-scsi0", other_disks=["drive-scsi1"],
    ))
    html = report_service.render_html(task)
    cs._tasks.pop(task.task_id, None)
    assert "Archive source" in html and "vzdump" in html
    assert "drive-scsi1" in html and "pve-&lt;web&gt;" in html


@pytest.mark.parametrize("region, attendu", [
    ("gra", ("Gravelines", "France")),
    ("GRA11", ("Gravelines", "France")),
    ("eu-west-par", ("Paris", "France")),
    ("EU-WEST-PAR", ("Paris", "France")),
    # Même début que Paris : ne doit pas être pris pour la France.
    ("eu-south-mil", ("Milan", "Italie")),
    ("uk", ("Londres", "Royaume-Uni")),
    ("xyz", ("—", "Union européenne")),
])
def test_region_location(region, attendu):
    assert report_service._region_location(region) == attendu


def test_paris_endpoint_used_without_custom_endpoint():
    creds = S3Credentials(access_key="a", secret_key="b", region="eu-west-par",
                          bucket_name="c", endpoint_url="")
    assert s3_service._get_endpoint_url(creds) == "https://s3.eu-west-par.io.cloud.ovh.net"
