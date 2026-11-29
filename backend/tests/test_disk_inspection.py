"""Tests des contrôles de compatibilité pur Python (en-têtes, partitions, firmware, resize)."""

import pytest

from app.models.schemas import (
    CheckLevel,
    CompatibilityReport,
    DiskBus,
    FirmwareType,
    OSType,
    SourceFormat,
)
from app.services import disk_inspection as di
from tests.disk_images import (
    BIOS_BOOT_GUID,
    ESP_GUID,
    GIB,
    LINUX_FS_GUID,
    gpt_disk_head,
    mbr,
    qcow2_header,
    vmdk_descriptor,
    vmdk_sparse_header,
)


def _inspect(data: bytes, fmt: SourceFormat) -> CompatibilityReport:
    report = CompatibilityReport()
    di.inspect_header(data, fmt, report)
    return report


def _error_codes(report: CompatibilityReport) -> list[str]:
    return [c.code for c in report.errors]


# ── Signature ─────────────────────────────────

@pytest.mark.parametrize("data, expected", [
    (b"QFI\xfb" + b"\0" * 8, "qcow2"),
    (b"KDMV" + b"\0" * 8, "vmdk"),
    (b"COWD" + b"\0" * 8, "vmdk-cowd"),
    (b"# Disk DescriptorFile\nversion=1", "vmdk-descriptor"),
    (b"vhdxfile" + b"\0" * 8, "VHDX (Hyper-V)"),
    (b"\0" * 16, None),
])
def test_sniff_format(data, expected):
    assert di.sniff_format(data) == expected


def test_extension_mismatch_is_blocking():
    report = _inspect(qcow2_header(), SourceFormat.VMDK)
    assert _error_codes(report) == ["format.signature"]
    assert "QCOW2" in report.errors[0].message


def test_raw_flat_extent_named_vmdk_is_blocking():
    report = _inspect(mbr([(0x83, 2048, 1000, True)]), SourceFormat.VMDK)
    assert _error_codes(report) == ["vmdk.flat_extent"]


def test_prlimit_wraps_inspection(monkeypatch):
    calls = []
    monkeypatch.setattr(di.shutil, "which", lambda name: "/usr/bin/prlimit")
    monkeypatch.setattr(di.subprocess, "run", lambda cmd, **kw: calls.append(cmd))
    di.run_qemu_img(["info", "x"], timeout=5)
    di.run_qemu_img(["check", "x"], timeout=5, limit_cpu=False)
    di.run_qemu_img(["compare", "a", "b"], timeout=5, limit_resources=False)
    assert calls[0][0] == "prlimit" and any(a.startswith("--cpu=") for a in calls[0])
    assert calls[1][0] == "prlimit" and not any(a.startswith("--cpu=") for a in calls[1])
    assert calls[2][0] == "qemu-img"


def test_raw_disk_named_qcow2_is_blocking():
    report = _inspect(mbr([(0x83, 2048, 1000, True)]), SourceFormat.QCOW2)
    assert _error_codes(report) == ["format.signature"]


# ── VMDK ──────────────────────────────────────

@pytest.mark.parametrize("create_type", ["monolithicSparse", "streamOptimized"])
def test_supported_vmdk_subformats(create_type):
    data = vmdk_sparse_header(5 * GIB, vmdk_descriptor(create_type=create_type, adapter_type="pvscsi"))
    report = _inspect(data, SourceFormat.VMDK)
    assert report.errors == []
    assert report.virtual_size_bytes == 5 * GIB
    assert report.vmdk_create_type == create_type
    assert report.vmdk_adapter_type == "pvscsi"


def test_vmdk_descriptor_only_file_is_blocking():
    text = vmdk_descriptor(create_type="monolithicFlat", extents=('RW 2097152 FLAT "d-flat.vmdk" 0',))
    report = _inspect(text.encode(), SourceFormat.VMDK)
    assert _error_codes(report) == ["vmdk.multi_file"]
    assert report.vmdk_create_type == "monolithicFlat"


def test_vmdk_snapshot_delta_is_blocking():
    data = vmdk_sparse_header(GIB, vmdk_descriptor(parent_cid="0a1b2c3d"))
    assert "vmdk.delta" in _error_codes(_inspect(data, SourceFormat.VMDK))


def test_vmdk_cowd_delta_is_blocking():
    assert _error_codes(_inspect(b"COWD" + b"\0" * 600, SourceFormat.VMDK)) == ["vmdk.delta"]


def test_vmdk_multiple_extents_is_blocking():
    descriptor = vmdk_descriptor(
        create_type="twoGbMaxExtentSparse",
        extents=('RW 4192256 SPARSE "d-s001.vmdk"', 'RW 4192256 SPARSE "d-s002.vmdk"'),
    )
    codes = _error_codes(_inspect(vmdk_sparse_header(GIB, descriptor), SourceFormat.VMDK))
    assert "vmdk.create_type" in codes and "vmdk.extents" in codes


def test_vmdk_external_extent_path_is_blocking():
    descriptor = vmdk_descriptor(extents=('RW 2097152 SPARSE "/etc/passwd"',))
    assert "vmdk.extents" in _error_codes(_inspect(vmdk_sparse_header(GIB, descriptor), SourceFormat.VMDK))


def test_vmdk_zero_capacity_is_blocking():
    assert "disk.virtual_size" in _error_codes(_inspect(vmdk_sparse_header(0), SourceFormat.VMDK))


def test_vmdk_descriptor_outside_preflight_window_is_ignored():
    data = vmdk_sparse_header(GIB)[:600]  # descripteur tronqué
    report = _inspect(data, SourceFormat.VMDK)
    assert report.errors == []


# ── QCOW2 ─────────────────────────────────────

@pytest.mark.parametrize("version", [2, 3])
def test_clean_qcow2_is_accepted(version):
    report = _inspect(qcow2_header(size=20 * GIB, version=version), SourceFormat.QCOW2)
    assert report.errors == []
    assert report.qcow2_version == version
    assert report.virtual_size_bytes == 20 * GIB


@pytest.mark.parametrize("kwargs, code", [
    ({"backing": True}, "qcow2.backing_file"),
    ({"crypt": 2}, "qcow2.encryption"),
    ({"incompatible": 1 << 2}, "qcow2.data_file"),
    ({"incompatible": 1 << 1}, "qcow2.corrupt"),
    ({"incompatible": 1 << 9}, "qcow2.features"),
    ({"version": 4}, "qcow2.version"),
    ({"cluster_bits": 30}, "qcow2.cluster_size"),
    ({"size": 0}, "disk.virtual_size"),
])
def test_qcow2_blocking_features(kwargs, code):
    assert code in _error_codes(_inspect(qcow2_header(**kwargs), SourceFormat.QCOW2))


def test_qcow2_snapshots_and_dirty_are_warnings():
    report = _inspect(qcow2_header(snapshots=2, incompatible=1), SourceFormat.QCOW2)
    assert report.errors == []
    assert {c.code for c in report.warnings} == {"qcow2.snapshots", "qcow2.dirty"}


def test_raise_if_incompatible():
    report = _inspect(qcow2_header(backing=True), SourceFormat.QCOW2)
    with pytest.raises(di.IncompatibleImageError) as exc:
        di.raise_if_incompatible(report)
    assert exc.value.report is report
    di.raise_if_incompatible(_inspect(qcow2_header(), SourceFormat.QCOW2))


# ── Partitions & firmware ─────────────────────

def test_no_partition_table():
    layout = di.parse_partition_layout(b"\0" * 512)
    assert layout.table == "none" and layout.min_disk_bytes is None


def test_mbr_layout():
    layout = di.parse_partition_layout(mbr([(0x83, 2048, 1_000_000, True), (0x82, 1_002_048, 4096, False)]))
    assert layout.table == "mbr"
    assert layout.min_disk_bytes == (1_002_048 + 4096) * 512
    assert di.detect_firmware(layout) == FirmwareType.BIOS


def test_gpt_uefi_layout():
    head = gpt_disk_head([(ESP_GUID, 2048, 206847), (LINUX_FS_GUID, 206848, 999_999)])
    layout = di.parse_partition_layout(head)
    assert layout.table == "gpt" and layout.has_esp
    assert layout.min_disk_bytes == (1_000_000 + 33) * 512
    assert di.detect_firmware(layout) == FirmwareType.UEFI


def test_gpt_with_bios_boot_partition_is_bios():
    head = gpt_disk_head([(BIOS_BOOT_GUID, 2048, 4095), (ESP_GUID, 4096, 20000), (LINUX_FS_GUID, 20001, 90000)])
    assert di.detect_firmware(di.parse_partition_layout(head)) == FirmwareType.BIOS


def test_analyze_boot_auto_and_forced_mismatch():
    uefi = di.parse_partition_layout(gpt_disk_head([(ESP_GUID, 2048, 206847)]))
    report = CompatibilityReport()
    assert di.analyze_boot(uefi, FirmwareType.AUTO, OSType.LINUX, DiskBus.SCSI, report) == FirmwareType.UEFI
    assert report.detected_firmware == FirmwareType.UEFI

    # BIOS forcé sur un disque GPT UEFI-only : non amorçable → bloquant
    report = CompatibilityReport()
    assert di.analyze_boot(uefi, FirmwareType.BIOS, OSType.LINUX, DiskBus.SCSI, report) == FirmwareType.BIOS
    assert [c.code for c in report.errors] == ["boot.firmware"]


def test_uefi_on_mbr_without_esp_is_blocking():
    """Cas réel : Windows MBR (SeaBIOS) importé en UEFI → écran TianoCore figé."""
    windows_mbr = di.parse_partition_layout(mbr([(0x07, 2048, 204800, True), (0x07, 206848, 335333376, False)]))
    report = CompatibilityReport()
    di.analyze_boot(windows_mbr, FirmwareType.UEFI, OSType.WINDOWS, DiskBus.VIRTIO, report)
    assert [c.code for c in report.errors] == ["boot.firmware"]
    assert "TianoCore" in report.errors[0].message


def test_hybrid_gpt_accepts_both_firmwares():
    hybrid = di.parse_partition_layout(gpt_disk_head(
        [(BIOS_BOOT_GUID, 2048, 4095), (ESP_GUID, 4096, 20000), (LINUX_FS_GUID, 20001, 90000)]))
    for firmware in (FirmwareType.BIOS, FirmwareType.UEFI):
        report = CompatibilityReport()
        di.analyze_boot(hybrid, firmware, OSType.LINUX, DiskBus.SCSI, report)
        assert report.errors == []


def test_analyze_boot_windows_virtio_warning():
    layout = di.parse_partition_layout(mbr([(0x07, 2048, 1000, True)]))
    report = CompatibilityReport()
    di.analyze_boot(layout, FirmwareType.AUTO, OSType.WINDOWS, DiskBus.SCSI, report)
    assert "guest.virtio_windows" in [c.code for c in report.warnings]

    report = CompatibilityReport()
    di.analyze_boot(layout, FirmwareType.AUTO, OSType.WINDOWS, DiskBus.IDE, report)
    assert report.warnings == []


def test_analyze_boot_without_partition_table_warns():
    report = CompatibilityReport()
    di.analyze_boot(di.PartitionLayout(), FirmwareType.AUTO, OSType.LINUX, DiskBus.SCSI, report)
    assert "boot.partition_table" in [c.code for c in report.warnings]


# ── Dimensionnement / réduction ───────────────

def test_plan_min_disk_rounds_up():
    report = CompatibilityReport()
    assert di.plan_min_disk(int(10.2 * GIB), 0, di.PartitionLayout(), report) == (11, False)


def test_plan_min_disk_larger_target_kept():
    assert di.plan_min_disk(10 * GIB, 50, di.PartitionLayout(), CompatibilityReport()) == (50, False)


def test_plan_min_disk_safe_shrink():
    layout = di.parse_partition_layout(gpt_disk_head([(LINUX_FS_GUID, 2048, 4 * GIB // 512)]))
    report = CompatibilityReport()
    assert di.plan_min_disk(50 * GIB, 10, layout, report) == (10, True)
    assert "resize.gpt_backup" in [c.code for c in report.checks]


def test_plan_min_disk_refuses_unsafe_shrink():
    layout = di.parse_partition_layout(mbr([(0x83, 2048, 30 * GIB // 512, True)]))
    report = CompatibilityReport()
    assert di.plan_min_disk(50 * GIB, 10, layout, report) == (50, False)
    assert report.warnings[0].code == "resize.too_small"


def test_plan_min_disk_refuses_shrink_without_partition_table():
    report = CompatibilityReport()
    assert di.plan_min_disk(50 * GIB, 10, di.PartitionLayout(), report) == (50, False)
    assert report.warnings[0].code == "resize.unsafe"


def test_run_qemu_img_missing_binary(monkeypatch):
    monkeypatch.setattr(di.shutil, "which", lambda name: None)
    monkeypatch.setenv("PATH", "/nonexistent")
    with pytest.raises(di.QemuImgError):
        di.run_qemu_img(["--version"], timeout=5)


def test_levels_are_ordered_for_ui():
    assert {level.value for level in CheckLevel} == {"ok", "info", "warning", "error"}
