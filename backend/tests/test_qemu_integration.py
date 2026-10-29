"""
Tests d'intégration avec un vrai qemu-img (ignorés s'il n'est pas installé) :
images VMDK/QCOW2 réelles, conversion, comparaison, partitions, pipeline complet.
"""

import os
import shutil
import subprocess

import pytest

import app.services.conversion_service as cs
from app.models.schemas import CompatibilityReport, FirmwareType, SourceFormat, TaskStatus
from app.services import disk_inspection as di
from app.services import glance_service, s3_service
from tests.disk_images import ESP_GUID, GIB, LINUX_FS_GUID, gpt_disk_head

pytestmark = pytest.mark.skipif(shutil.which("qemu-img") is None, reason="qemu-img non installé")

MIB = 1024 * 1024


def _qemu(*args):
    subprocess.run(["qemu-img", *args], check=True, capture_output=True)


def _raw_gpt_uefi(path, size=64 * MIB):
    """Disque brut GPT avec ESP + partition Linux, puis quelques données."""
    head = gpt_disk_head([(ESP_GUID, 2048, 22527), (LINUX_FS_GUID, 22528, 100_000)], size // 512)
    with open(path, "wb") as fh:
        fh.truncate(size)
        fh.write(head)
        fh.seek(20 * MIB)
        fh.write(b"payload" * 4096)


def _full_inspection(path, fmt):
    report = CompatibilityReport()
    with open(path, "rb") as fh:
        di.inspect_header(fh.read(MIB), fmt, report)
    di.raise_if_incompatible(report)
    di.inspect_with_qemu(str(path), fmt, report)
    return report


@pytest.mark.parametrize("subformat", ["monolithicSparse", "streamOptimized"])
def test_real_vmdk_passes_all_checks(tmp_path, subformat):
    raw, vmdk = tmp_path / "d.raw", tmp_path / "d.vmdk"
    _raw_gpt_uefi(raw)
    _qemu("convert", "-f", "raw", "-O", "vmdk", "-o", f"subformat={subformat},adapter_type=lsilogic",
          str(raw), str(vmdk))

    report = _full_inspection(vmdk, SourceFormat.VMDK)
    assert report.errors == []
    assert report.vmdk_create_type == subformat
    assert report.vmdk_adapter_type == "lsilogic"
    assert report.virtual_size_bytes == 64 * MIB


def test_real_monolithic_flat_vmdk_is_rejected(tmp_path):
    vmdk = tmp_path / "flat.vmdk"
    _qemu("create", "-f", "vmdk", "-o", "subformat=monolithicFlat", str(vmdk), "16M")
    report = CompatibilityReport()
    di.inspect_header(vmdk.read_bytes()[:MIB], SourceFormat.VMDK, report)
    assert [c.code for c in report.errors] == ["vmdk.multi_file"]


def test_real_qcow2_with_backing_file_is_rejected(tmp_path):
    base, child = tmp_path / "base.qcow2", tmp_path / "child.qcow2"
    _qemu("create", "-f", "qcow2", str(base), "16M")
    _qemu("create", "-f", "qcow2", "-b", str(base), "-F", "qcow2", str(child))
    report = CompatibilityReport()
    di.inspect_header(child.read_bytes()[:MIB], SourceFormat.QCOW2, report)
    assert [c.code for c in report.errors] == ["qcow2.backing_file"]


def test_real_qcow2_with_internal_snapshot_warns(tmp_path):
    img = tmp_path / "snap.qcow2"
    _qemu("create", "-f", "qcow2", str(img), "16M")
    _qemu("snapshot", "-c", "before-migration", str(img))
    report = _full_inspection(img, SourceFormat.QCOW2)
    assert "qcow2.snapshots" in [c.code for c in report.warnings]


def test_real_conversion_compare_and_boot_analysis(tmp_path):
    raw, src, out = tmp_path / "d.raw", tmp_path / "d.vmdk", tmp_path / "d.qcow2"
    _raw_gpt_uefi(raw)
    _qemu("convert", "-f", "raw", "-O", "vmdk", str(raw), str(src))

    assert cs._run_qemu_convert(str(src), str(out), "vmdk")
    assert di.compare_images(str(src), SourceFormat.VMDK, str(out)) is True

    report = CompatibilityReport()
    assert di.check_converted_image(str(out), 64 * MIB, report) == 64 * MIB
    assert report.errors == []

    layout = di.parse_partition_layout(di.read_disk_head(str(out)))
    assert layout.table == "gpt" and di.detect_firmware(layout) == FirmwareType.UEFI
    assert not (tmp_path / "d.qcow2.head").exists()


def test_compare_detects_divergence(tmp_path):
    a, raw, b = tmp_path / "a.qcow2", tmp_path / "b.raw", tmp_path / "b.qcow2"
    _qemu("create", "-f", "qcow2", str(a), "8M")
    with open(raw, "wb") as fh:
        fh.truncate(8 * MIB)
        fh.seek(MIB)
        fh.write(b"altered")
    _qemu("convert", "-f", "raw", "-O", "qcow2", str(raw), str(b))
    assert di.compare_images(str(a), SourceFormat.QCOW2, str(b)) is False


async def test_full_pipeline_with_real_qemu(tmp_path, monkeypatch):
    """Pipeline complet (S3 et Glance simulés) sur un vrai QCOW2 UEFI."""
    raw, src = tmp_path / "d.raw", tmp_path / "srv.qcow2"
    _raw_gpt_uefi(raw)
    _qemu("convert", "-f", "raw", "-O", "qcow2", str(raw), str(src))
    data = src.read_bytes()
    uploaded = {}

    def fake_download(s3_key, local_path, progress_callback=None, creds=None, total_size=None):
        shutil.copyfile(src, local_path)
        return len(data)

    def fake_upload(**kwargs):
        uploaded.update(kwargs)
        return "img-real"

    monkeypatch.setattr(cs, "TEMP_DIR", str(tmp_path / "work"))
    monkeypatch.setattr(s3_service, "check_object_exists", lambda k, creds=None: {"ContentLength": len(data)})
    monkeypatch.setattr(s3_service, "read_object_head", lambda k, n, creds=None: data[:n])
    monkeypatch.setattr(s3_service, "download_from_s3", fake_download)
    monkeypatch.setattr(glance_service, "upload_to_glance", fake_upload)

    key = "vmdk-uploads/srv.qcow2"
    task = cs.create_conversion_task(s3_key=key, image_name="srv")
    try:
        await cs._execute_pipeline(task_id=task.task_id, s3_key=key, image_name="srv")
        assert task.status == TaskStatus.COMPLETED, task.error
        assert uploaded["firmware"] == "uefi"
        assert uploaded["min_disk_gb"] == 1
        assert task.compatibility.errors == []
        codes = {c.code for c in task.compatibility.checks}
        assert {"format.signature", "qcow2.check", "output.compare", "output.check"} <= codes
    finally:
        cs._tasks.pop(task.task_id, None)


def test_gib_constant():
    assert di.GIB == GIB


def test_real_resize_shrinks_virtual_size(tmp_path):
    img = tmp_path / "r.qcow2"
    _qemu("create", "-f", "qcow2", str(img), "3G")
    assert cs._resize_qcow2_header(str(img), 1) is True
    assert di.qemu_img_info(str(img), "qcow2")["virtual-size"] == GIB


def test_real_resize_failure_returns_false(tmp_path):
    assert cs._resize_qcow2_header(str(tmp_path / "missing.qcow2"), 1) is False


def test_real_convert_failure_returns_false(tmp_path):
    bogus = tmp_path / "bogus.vmdk"
    bogus.write_bytes(b"not a disk")
    assert cs._run_qemu_convert(str(bogus), str(tmp_path / "o.qcow2"), "vmdk") is False


def test_real_qemu_info_error(tmp_path):
    bogus = tmp_path / "bogus.qcow2"
    bogus.write_bytes(b"not a disk")
    with pytest.raises(di.QemuImgError):
        di.qemu_img_info(str(bogus), "qcow2")


def test_real_corrupted_qcow2_is_rejected(tmp_path):
    """Table de refcount détruite → qemu-img check signale une corruption."""
    import struct

    img = tmp_path / "c.qcow2"
    _qemu("create", "-f", "qcow2", str(img), "16M")
    with open(img, "r+b") as fh:
        header = fh.read(72)
        (refcount_offset,) = struct.unpack_from(">Q", header, 48)
        fh.seek(refcount_offset)
        fh.write(b"\xff" * 64)
    report = CompatibilityReport()
    di._check_qemu_consistency(str(img), "qcow2", report, code="qcow2.check")
    assert report.errors and report.errors[0].code == "qcow2.check"


# ══════════════════════ Archives OVA / vzdump ══════════════════════

def _run_pipeline_on(tmp_path, monkeypatch, key, data):
    """Prépare le pipeline réel (S3 et Glance simulés) sur une source donnée."""
    uploaded = {}

    def fake_download(s3_key, local_path, progress_callback=None, creds=None, total_size=None):
        with open(local_path, "wb") as fh:
            fh.write(data)
        return len(data)

    def fake_upload(**kwargs):
        uploaded.update(kwargs)
        uploaded["qcow2_info"] = di.qemu_img_info(kwargs["qcow2_path"], "qcow2")
        return "img-archive"

    monkeypatch.setattr(cs, "TEMP_DIR", str(tmp_path / "work"))
    monkeypatch.setattr(s3_service, "check_object_exists", lambda k, creds=None: {"ContentLength": len(data)})
    monkeypatch.setattr(s3_service, "read_object_head", lambda k, n, creds=None: data[:n])
    monkeypatch.setattr(s3_service, "download_from_s3", fake_download)
    monkeypatch.setattr(glance_service, "upload_to_glance", fake_upload)

    task = cs.create_conversion_task(s3_key=key, image_name="from-archive")
    return task, uploaded


async def test_full_pipeline_from_real_ova(tmp_path, monkeypatch):
    from tests.archive_builders import build_ova, manifest, ovf_descriptor

    raw, vmdk = tmp_path / "d.raw", tmp_path / "web-disk1.vmdk"
    _raw_gpt_uefi(raw)
    _qemu("convert", "-f", "raw", "-O", "vmdk", "-o", "subformat=streamOptimized", str(raw), str(vmdk))
    disk = vmdk.read_bytes()
    ovf = ovf_descriptor(disks=(("vmdisk1", "web-disk1.vmdk", 1),), firmware="efi").encode()
    build_ova(tmp_path / "web.ova", [("web.ovf", ovf), ("web.mf", manifest({"web.ovf": ovf, "web-disk1.vmdk": disk})),
                                     ("web-disk1.vmdk", disk)])

    key = "exports/web.ova"
    task, uploaded = _run_pipeline_on(tmp_path, monkeypatch, key, (tmp_path / "web.ova").read_bytes())
    try:
        await cs._execute_pipeline(task_id=task.task_id, s3_key=key, image_name="from-archive")
        assert task.status == TaskStatus.COMPLETED, task.error
        assert task.source_format == "ova" and task.source_platform == "vmware"
        assert uploaded["firmware"] == "uefi"
        assert uploaded["qcow2_info"]["virtual-size"] == 64 * MIB
        report = task.compatibility
        assert report.archive.format.value == "ova" and report.archive.boot_disk == "web-disk1.vmdk"
        assert {"ova.manifest_disk", "vmdk.header", "output.compare"} <= {c.code for c in report.checks}
        assert report.errors == []
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_full_pipeline_from_real_vzdump(tmp_path, monkeypatch):
    from tests.archive_builders import build_vma, compress, qemu_server_conf

    raw = tmp_path / "d.raw"
    _raw_gpt_uefi(raw)
    efi = b"efivars".ljust(4096, b"\0")
    vma = build_vma([("drive-efidisk0", efi), ("drive-scsi0", raw.read_bytes())],
                    conf=qemu_server_conf(bios="ovmf", ostype="l26"))
    key = "dump/vzdump-qemu-101-2026_01_01-00_00_00.vma.zst"
    task, uploaded = _run_pipeline_on(tmp_path, monkeypatch, key, compress(vma, "zst"))
    try:
        await cs._execute_pipeline(task_id=task.task_id, s3_key=key, image_name="from-archive")
        assert task.status == TaskStatus.COMPLETED, task.error
        assert task.source_format == "vzdump" and task.source_platform == "proxmox"
        assert uploaded["firmware"] == "uefi"
        assert uploaded["qcow2_info"]["virtual-size"] == 64 * MIB
        codes = {c.code for c in task.compatibility.checks}
        assert {"vzdump.extents", "vzdump.extract", "output.compare", "archive.firmware"} <= codes
        assert task.compatibility.errors == []
        # Le disque reconstruit est identique au disque d'origine (compare OK) et le
        # répertoire de travail est nettoyé.
        assert not os.listdir(tmp_path / "work")
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_pipeline_rejects_corrupted_vzdump_before_conversion(tmp_path, monkeypatch):
    from tests.archive_builders import build_vma, compress, qemu_server_conf

    vma = build_vma([("drive-scsi0", b"\x55" * 8192)], conf=qemu_server_conf(), corrupt_extent=True)
    key = "dump/vzdump-qemu-102-x.vma.gz"
    task, uploaded = _run_pipeline_on(tmp_path, monkeypatch, key, compress(vma, "gz"))
    try:
        await cs._execute_pipeline(task_id=task.task_id, s3_key=key, image_name="x")
        assert task.status == TaskStatus.FAILED
        assert not uploaded
        assert task.compatibility.errors[0].code == "vzdump.extract"
    finally:
        cs._tasks.pop(task.task_id, None)


# ══════════════════════ virt-v2v réel (optionnel) ══════════════════════

@pytest.mark.skipif(
    not os.environ.get("V2V_TEST_IMAGE") or shutil.which("virt-v2v") is None,
    reason="Définir V2V_TEST_IMAGE (VMDK d'une VM Linux) et installer virt-v2v + libguestfs",
)
async def test_full_pipeline_with_real_virt_v2v(tmp_path, monkeypatch):
    """Pipeline complet avec un vrai virt-v2v (plusieurs minutes sans KVM)."""
    data = open(os.environ["V2V_TEST_IMAGE"], "rb").read()
    key = "exports/linux-vm.vmdk"
    task, uploaded = _run_pipeline_on(tmp_path, monkeypatch, key, data)
    try:
        await cs._execute_pipeline(task_id=task.task_id, s3_key=key, image_name="from-archive",
                                   guest_preparation="virt-v2v")
        assert task.status == TaskStatus.COMPLETED, task.error
        assert task.guest_preparation == "virt-v2v"
        codes = {c.code for c in task.compatibility.checks}
        assert {"v2v.done", "output.compare", "output.check", "boot.partition_table"} <= codes
        assert task.compatibility.errors == []
        assert uploaded["disk_bus"] in ("virtio", "scsi")
        assert uploaded["qcow2_info"]["format"] == "qcow2"
    finally:
        cs._tasks.pop(task.task_id, None)
