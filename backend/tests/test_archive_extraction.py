"""Tests de l'extraction des archives OVA (VMware) et vzdump VMA (Proxmox)."""

import gzip
import os
import shutil

import pytest

from app.models.schemas import CheckLevel, CompatibilityReport, FirmwareType, OSType, SourceFormat
from app.services import archive_extraction as ae
from tests.archive_builders import (
    build_ova,
    build_vma,
    compress,
    disk_with_data,
    manifest,
    ovf_descriptor,
    qemu_server_conf,
    simple_ova,
)

MIB = 1024 * 1024


def _codes(report, level=None):
    return [c.code for c in report.checks if level is None or c.level == level]


# ══════════════════════ OVF / OVA ══════════════════════

def test_parse_ovf_reads_vm_configuration():
    desc = ae.parse_ovf(ovf_descriptor(
        disks=(("vmdisk1", "boot.vmdk", 40), ("vmdisk2", "data.vmdk", 100)),
        os_type="windows2019srv_64Guest", firmware="efi", memory_mb=8192, cpus=4, controller="VirtualSCSI",
    ))
    assert [d.href for d in desc.disks] == ["boot.vmdk", "data.vmdk"]
    assert desc.disks[0].capacity_bytes == 40 * 1024**3
    assert desc.disks[0].controller == "VirtualSCSI"
    assert (desc.vm_name, desc.guest_os, desc.firmware) == ("web01", "windows2019srv_64Guest", FirmwareType.UEFI)
    assert (desc.memory_mb, desc.cpus) == (8192, 4)


def test_parse_ovf_rejects_doctype():
    with pytest.raises(ae.ArchiveError, match="DOCTYPE"):
        ae.parse_ovf('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><Envelope/>')


def test_parse_ovf_rejects_invalid_xml():
    with pytest.raises(ae.ArchiveError):
        ae.parse_ovf("<Envelope>")


def test_parse_manifest():
    entries = ae.parse_manifest("SHA256(a.ovf)= ABCDEF\nSHA1(b.vmdk)=0123\ngarbage\n")
    assert entries == {"a.ovf": ("sha256", "abcdef"), "b.vmdk": ("sha1", "0123")}


@pytest.mark.parametrize("text, family", [
    ("ubuntu64Guest", OSType.LINUX), ("rhel8_64Guest", OSType.LINUX), ("l26", OSType.LINUX),
    ("windows9Server64Guest", OSType.WINDOWS), ("win11", OSType.WINDOWS), ("w2k8", OSType.WINDOWS),
    ("solaris11_64Guest", None), (None, None),
])
def test_os_family(text, family):
    assert ae._os_family(text) == family


def test_extract_ova_verifies_manifest(tmp_path):
    disk = b"KDMV" + os.urandom(4000)
    simple_ova(tmp_path / "web.ova", disk_bytes=disk, os_type="ubuntu64Guest", firmware="efi")
    report = CompatibilityReport()
    extracted = ae.extract_ova(str(tmp_path / "web.ova"), str(tmp_path), report)
    assert extracted.format == SourceFormat.VMDK
    assert open(extracted.path, "rb").read() == disk
    assert extracted.summary.firmware == FirmwareType.UEFI
    assert extracted.summary.os_type == OSType.LINUX
    assert {"ova.manifest", "ova.manifest_disk", "ova.extract"} <= set(_codes(report, CheckLevel.OK))


def test_extract_ova_detects_tampered_disk(tmp_path):
    disk = b"KDMV" + b"\1" * 1020
    ovf = ovf_descriptor().encode()
    mf = manifest({"web.ovf": ovf, "web-disk1.vmdk": disk})
    build_ova(tmp_path / "t.ova", [("web.ovf", ovf), ("web.mf", mf), ("web-disk1.vmdk", disk[:-1] + b"X")])
    with pytest.raises(ae.ArchiveError, match="manifeste"):
        ae.extract_ova(str(tmp_path / "t.ova"), str(tmp_path), CompatibilityReport())
    assert not (tmp_path / "web-disk1.vmdk").exists()


def test_extract_ova_detects_tampered_descriptor(tmp_path):
    ovf = ovf_descriptor().encode()
    disk = b"KDMV" + b"\0" * 1020
    mf = manifest({"web.ovf": ovf + b" ", "web-disk1.vmdk": disk})
    build_ova(tmp_path / "t.ova", [("web.ovf", ovf), ("web.mf", mf), ("web-disk1.vmdk", disk)])
    with pytest.raises(ae.ArchiveError, match="descripteur"):
        ae.extract_ova(str(tmp_path / "t.ova"), str(tmp_path), CompatibilityReport())


def test_extract_ova_gzip_disk_and_no_manifest(tmp_path):
    disk = b"KDMV" + os.urandom(3000)
    ovf = ovf_descriptor(compression="gzip").encode()
    build_ova(tmp_path / "g.ova", [("web.ovf", ovf), ("web-disk1.vmdk", gzip.compress(disk))])
    report = CompatibilityReport()
    extracted = ae.extract_ova(str(tmp_path / "g.ova"), str(tmp_path), report)
    assert open(extracted.path, "rb").read() == disk
    assert "ova.manifest" in _codes(report, CheckLevel.WARNING)


@pytest.mark.parametrize("members, symlink, match", [
    ([("../evil.ovf", b"x")], None, "chemin"),
    ([("sub/web.ovf", b"x")], None, "chemin"),
    ([("web.ovf", b"x")], "link.vmdk", "lien"),
])
def test_extract_ova_rejects_unsafe_members(tmp_path, members, symlink, match):
    build_ova(tmp_path / "bad.ova", members, symlink=symlink)
    with pytest.raises(ae.ArchiveError, match=match):
        ae.extract_ova(str(tmp_path / "bad.ova"), str(tmp_path), CompatibilityReport())


def test_extract_ova_missing_disk_and_multi_disk(tmp_path):
    ovf = ovf_descriptor(disks=(("d1", "boot.vmdk", 1), ("d2", "data.vmdk", 1))).encode()
    build_ova(tmp_path / "m.ova", [("web.ovf", ovf), ("data.vmdk", b"KDMV")])
    with pytest.raises(ae.ArchiveError, match="absent"):
        ae.extract_ova(str(tmp_path / "m.ova"), str(tmp_path), CompatibilityReport())

    build_ova(tmp_path / "m2.ova", [("web.ovf", ovf), ("boot.vmdk", b"KDMV"), ("data.vmdk", b"KDMV")])
    report = CompatibilityReport()
    extracted = ae.extract_ova(str(tmp_path / "m2.ova"), str(tmp_path), report)
    assert extracted.summary.boot_disk == "boot.vmdk"
    assert extracted.summary.other_disks == ["data.vmdk"]
    assert "archive.other_disks" in _codes(report, CheckLevel.WARNING)


def test_extract_ova_rejects_unsupported_disk(tmp_path):
    ovf = ovf_descriptor(disks=(("d1", "disk.iso", 1),)).encode()
    build_ova(tmp_path / "i.ova", [("web.ovf", ovf), ("disk.iso", b"x")])
    report = CompatibilityReport()
    with pytest.raises(ae.ArchiveError):
        ae.extract_ova(str(tmp_path / "i.ova"), str(tmp_path), report)
    assert "ova.disk_format" in _codes(report, CheckLevel.ERROR)


def test_extract_ova_not_a_tar(tmp_path):
    (tmp_path / "x.ova").write_bytes(b"KDMV" + b"\0" * 2000)
    with pytest.raises(ae.ArchiveError, match="illisible"):
        ae.extract_ova(str(tmp_path / "x.ova"), str(tmp_path), CompatibilityReport())


def test_inspect_ova_head(tmp_path):
    simple_ova(tmp_path / "web.ova", os_type="windows2019srv_64Guest")
    report = CompatibilityReport()
    ae.inspect_archive_head((tmp_path / "web.ova").read_bytes()[:MIB], "web.ova", SourceFormat.OVA, report)
    assert report.errors == []
    assert report.archive.os_type == OSType.WINDOWS
    assert report.virtual_size_bytes == 1024**3


def test_inspect_ova_head_rejects_non_tar():
    report = CompatibilityReport()
    ae.inspect_archive_head(b"\0" * 2048, "x.ova", SourceFormat.OVA, report)
    assert _codes(report, CheckLevel.ERROR) == ["format.signature"]


def test_inspect_ova_head_descriptor_not_first(tmp_path):
    build_ova(tmp_path / "w.ova", [("disk.vmdk", b"KDMV"), ("web.ovf", ovf_descriptor().encode())])
    report = CompatibilityReport()
    ae.inspect_archive_head((tmp_path / "w.ova").read_bytes(), "w.ova", SourceFormat.OVA, report)
    assert "ova.descriptor_first" in _codes(report, CheckLevel.WARNING)


# ══════════════════════ vzdump / VMA ══════════════════════

BOOT = disk_with_data(3 * 65536 + 1000, {0: b"\x55" * 512, 70000: b"boot-data", 3 * 65536 + 10: b"tail"})
DATA = disk_with_data(65536, {100: b"data-disk"})
EFI = disk_with_data(4096, {0: b"efivars"})


def _vma(conf=None, **kwargs):
    return build_vma([("drive-efidisk0", EFI), ("drive-scsi0", BOOT), ("drive-scsi1", DATA)],
                     conf=qemu_server_conf(disks=("scsi0", "scsi1")) if conf is None else conf, **kwargs)


def test_parse_vma_header_and_select_boot_device():
    data = _vma()
    header = ae.parse_vma_header(data)
    assert header.devices == {1: ("drive-efidisk0", len(EFI)), 2: ("drive-scsi0", len(BOOT)),
                              3: ("drive-scsi1", len(DATA))}
    conf = ae.parse_qemu_server_conf(header.configs["qemu-server.conf"])
    assert conf["memory"] == "2048"  # section de snapshot ignorée
    assert ae.select_vma_device(header, conf) == (2, "drive-scsi0", len(BOOT))


def test_parse_vma_header_errors():
    with pytest.raises(ae.ArchiveError, match="Signature"):
        ae.parse_vma_header(b"\0" * 20000)
    data = bytearray(_vma())
    data[100] ^= 0xFF  # zone réservée de l'en-tête → MD5 invalide
    with pytest.raises(ae.ArchiveError, match="MD5"):
        ae.parse_vma_header(bytes(data))


def test_select_device_without_config_skips_efidisk():
    header = ae.parse_vma_header(_vma(conf=""))
    assert ae.select_vma_device(header, {})[1] == "drive-scsi0"


def test_select_device_legacy_bootdisk():
    header = ae.parse_vma_header(_vma())
    assert ae.select_vma_device(header, {"bootdisk": "scsi1"})[1] == "drive-scsi1"


@pytest.mark.parametrize("kind", [None, "gz", "zst", "lzo"])
def test_extract_vma_restores_boot_disk(tmp_path, kind):
    if kind == "lzo" and shutil.which("lzop") is None:
        pytest.skip("lzop non installé")
    suffix = f".vma.{kind}" if kind else ".vma"
    name = f"vzdump-qemu-101-2026_01_01-00_00_00{suffix}"
    (tmp_path / name).write_bytes(compress(_vma(), kind))
    report = CompatibilityReport()
    extracted = ae.extract_archive(str(tmp_path / name), name, SourceFormat.VZDUMP, str(tmp_path), report)
    assert extracted.format == SourceFormat.RAW
    assert open(extracted.path, "rb").read() == BOOT
    # Fichier creux : seuls les blocs non nuls sont alloués
    assert os.stat(extracted.path).st_blocks * 512 < len(BOOT)
    summary = extracted.summary
    assert (summary.firmware, summary.os_type, summary.memory_mb, summary.cpus) == (
        FirmwareType.UEFI, OSType.LINUX, 2048, 2)
    assert summary.boot_disk == "drive-scsi0" and summary.other_disks == ["drive-scsi1"]
    assert summary.controller == "virtio-scsi-pci"
    assert report.errors == []


def test_extract_vma_detects_corrupted_extent(tmp_path):
    (tmp_path / "c.vma").write_bytes(_vma(corrupt_extent=True))
    report = CompatibilityReport()
    with pytest.raises(ae.ArchiveError, match="MD5"):
        ae.extract_archive(str(tmp_path / "c.vma"), "c.vma", SourceFormat.VZDUMP, str(tmp_path), report)
    assert "vzdump.extract" in _codes(report, CheckLevel.ERROR)


def test_extract_vma_detects_foreign_extent(tmp_path):
    (tmp_path / "f.vma").write_bytes(_vma(foreign_uuid_extent=True))
    with pytest.raises(ae.ArchiveError, match="UUID"):
        ae.extract_vma(str(tmp_path / "f.vma"), "f.vma", str(tmp_path), CompatibilityReport())


def test_extract_vma_detects_truncation(tmp_path):
    (tmp_path / "t.vma").write_bytes(_vma()[:-100])
    with pytest.raises(ae.ArchiveError, match="tronquée"):
        ae.extract_vma(str(tmp_path / "t.vma"), "t.vma", str(tmp_path), CompatibilityReport())


def test_extract_vma_rejects_lxc_tarball(tmp_path):
    (tmp_path / "x.vma").write_bytes(b"\0" * 20000)
    with pytest.raises(ae.ArchiveError, match="Signature"):
        ae.extract_vma(str(tmp_path / "x.vma"), "x.vma", str(tmp_path), CompatibilityReport())


def test_extract_vma_without_config_warns(tmp_path):
    (tmp_path / "n.vma").write_bytes(_vma(conf=""))
    report = CompatibilityReport()
    ae.extract_vma(str(tmp_path / "n.vma"), "n.vma", str(tmp_path), report)
    assert "vzdump.config" in _codes(report, CheckLevel.WARNING)


@pytest.mark.parametrize("kind", [None, "gz", "zst"])
def test_inspect_vma_head(kind):
    name = "vzdump-qemu-101-x.vma" + (f".{kind}" if kind else "")
    report = CompatibilityReport()
    ae.inspect_archive_head(compress(_vma(), kind)[:MIB], name, SourceFormat.VZDUMP, report)
    assert report.errors == []
    assert report.archive.boot_disk == "drive-scsi0"
    assert report.virtual_size_bytes == len(BOOT)


def test_inspect_vma_head_lzo_is_deferred():
    report = CompatibilityReport()
    ae.inspect_archive_head(b"\x89LZO", "a.vma.lzo", SourceFormat.VZDUMP, report)
    assert _codes(report) == ["vzdump.preflight"]


def test_inspect_vma_head_rejects_garbage():
    report = CompatibilityReport()
    ae.inspect_archive_head(b"not a backup" * 100, "a.vma.zst", SourceFormat.VZDUMP, report)
    assert _codes(report, CheckLevel.ERROR) == ["format.signature"]


# ══════════════════════ Garde-fous ══════════════════════

def test_apply_vm_hints():
    summary = ae.ArchiveSummary(format=SourceFormat.VZDUMP, os_type=OSType.WINDOWS, guest_os="win11",
                                firmware=FirmwareType.UEFI, memory_mb=8192, cpus=4)
    report = CompatibilityReport()
    assert ae.apply_vm_hints(summary, OSType.LINUX, FirmwareType.AUTO, report) == FirmwareType.UEFI
    assert "archive.os_type" in _codes(report, CheckLevel.WARNING)
    assert {"archive.sizing", "archive.firmware"} <= set(_codes(report, CheckLevel.INFO))
    # Un firmware explicitement choisi n'est pas remplacé
    assert ae.apply_vm_hints(summary, OSType.WINDOWS, FirmwareType.BIOS, CompatibilityReport()) == FirmwareType.BIOS


def test_vma_compression():
    assert [ae.vma_compression(n) for n in ("a.vma", "a.vma.zst", "a.VMA.GZ", "a.vma.lzo")] == [
        None, "zst", "gz", "lzo"]
