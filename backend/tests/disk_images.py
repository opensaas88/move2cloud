"""
Fabrique d'en-têtes d'images disque synthétiques (VMDK, QCOW2, MBR, GPT) pour
tester les contrôles de compatibilité sans fichier réel ni qemu-img.
"""

import struct
import uuid

SECTOR = 512
GIB = 1024**3

ESP_GUID = uuid.UUID("C12A7328-F81F-11D2-BA4B-00A0C93EC93B").bytes_le
BIOS_BOOT_GUID = uuid.UUID("21686148-6449-6E6F-744E-656564454649").bytes_le
LINUX_FS_GUID = uuid.UUID("0FC63DAF-8483-4772-8E79-3D69D8477DE4").bytes_le


def vmdk_descriptor(
    create_type: str = "monolithicSparse",
    parent_cid: str = "ffffffff",
    extents: tuple[str, ...] = ('RW 2097152 SPARSE "disk.vmdk"',),
    adapter_type: str = "lsilogic",
) -> str:
    """Descripteur VMDK texte."""
    lines = [
        "# Disk DescriptorFile", "version=1", "CID=12345678",
        f"parentCID={parent_cid}", f'createType="{create_type}"', "",
        "# Extent description", *extents, "",
        "# The Disk Data Base", "#DDB", 'ddb.virtualHWVersion = "13"',
        f'ddb.adapterType = "{adapter_type}"', "",
    ]
    return "\n".join(lines)


def vmdk_sparse_header(
    capacity_bytes: int = GIB, descriptor: str | None = None, version: int = 1,
) -> bytes:
    """En-tête VMDK sparse (KDMV) + descripteur embarqué au secteur 1."""
    text = (descriptor if descriptor is not None else vmdk_descriptor()).encode()
    desc_sectors = max(1, -(-len(text) // SECTOR))
    header = struct.pack(
        "<4sIIQQQQ", b"KDMV", version, 3, capacity_bytes // SECTOR, 128, 1, desc_sectors,
    ).ljust(SECTOR, b"\0")
    return header + text.ljust(desc_sectors * SECTOR, b"\0")


def qcow2_header(
    size: int = GIB, version: int = 3, backing: bool = False, crypt: int = 0,
    incompatible: int = 0, snapshots: int = 0, cluster_bits: int = 16,
) -> bytes:
    """En-tête QCOW2 minimal (v2 : 72 octets, v3 : 104 octets)."""
    data = struct.pack(
        ">4sIQIIQIIQQIIQ", b"QFI\xfb", version, 4096 if backing else 0, 9 if backing else 0,
        cluster_bits, size, crypt, 0, 0, 0, 0, snapshots, 0,
    )
    if version >= 3:
        data += struct.pack(">QQQII", incompatible, 0, 0, 4, 104)
    return data.ljust(4096, b"\0")


def mbr(partitions: list[tuple[int, int, int, bool]]) -> bytes:
    """MBR : liste de (type, lba_début, nb_secteurs, active)."""
    sector = bytearray(SECTOR)
    for index, (ptype, start, count, active) in enumerate(partitions):
        offset = 446 + 16 * index
        sector[offset] = 0x80 if active else 0
        sector[offset + 4] = ptype
        struct.pack_into("<II", sector, offset + 8, start, count)
    sector[510:512] = b"\x55\xaa"
    return bytes(sector)


def gpt_disk_head(partitions: list[tuple[bytes, int, int]], disk_sectors: int = 2 * GIB // SECTOR) -> bytes:
    """34 premiers secteurs d'un disque GPT : liste de (type_guid, first_lba, last_lba)."""
    protective = mbr([(0xEE, 1, min(disk_sectors - 1, 0xFFFFFFFF), False)])
    header = bytearray(SECTOR)
    struct.pack_into(
        "<8sIIIIQQQQ16sQIII", header, 0, b"EFI PART", 0x10000, 92, 0, 0,
        1, disk_sectors - 1, 34, disk_sectors - 34, uuid.uuid4().bytes, 2, 128, 128, 0,
    )
    entries = bytearray(128 * 128)
    for index, (type_guid, first, last) in enumerate(partitions):
        offset = index * 128
        entries[offset:offset + 16] = type_guid
        entries[offset + 16:offset + 32] = uuid.uuid4().bytes
        struct.pack_into("<QQ", entries, offset + 32, first, last)
    return protective + bytes(header) + bytes(entries)
