"""
Fabrique d'archives de VM synthétiques pour les tests : OVA (descripteur OVF,
manifeste, tar) et sauvegardes vzdump au format VMA (écrivain conforme à
`vma_spec.txt` de Proxmox), avec compressions gzip / zstd / lzo.
"""

import gzip
import hashlib
import io
import shutil
import struct
import subprocess
import tarfile
import time
import uuid

BLOCK, CLUSTER, BLOCKS_PER_EXTENT = 4096, 65536, 59


# ── OVA ───────────────────────────────────────

def ovf_descriptor(
    disks=(("vmdisk1", "web-disk1.vmdk", 1),),
    os_type="ubuntu64Guest",
    firmware="efi",
    memory_mb=4096,
    cpus=2,
    compression=None,
    controller="lsilogic",
) -> str:
    """Descripteur OVF 1.x : disks = [(diskId, href, capacité en Gio)]."""
    files = "".join(
        f'<File ovf:id="file{i}" ovf:href="{href}"'
        + (f' ovf:compression="{compression}"' if compression else "") + "/>"
        for i, (_, href, _) in enumerate(disks)
    )
    disk_els = "".join(
        f'<Disk ovf:diskId="{disk_id}" ovf:fileRef="file{i}" ovf:capacity="{cap}" '
        'ovf:capacityAllocationUnits="byte * 2^30" '
        'ovf:format="http://www.vmware.com/interfaces/specifications/vmdk.html#streamOptimized"/>'
        for i, (disk_id, _, cap) in enumerate(disks)
    )
    disk_items = "".join(
        f"<Item><rasd:AddressOnParent>{i}</rasd:AddressOnParent><rasd:ElementName>Hard disk {i}</rasd:ElementName>"
        f"<rasd:HostResource>ovf:/disk/{disk_id}</rasd:HostResource><rasd:InstanceID>{10 + i}</rasd:InstanceID>"
        "<rasd:Parent>3</rasd:Parent><rasd:ResourceType>17</rasd:ResourceType></Item>"
        for i, (disk_id, _, _) in enumerate(disks)
    )
    fw = f'<vmw:Config ovf:required="false" vmw:key="firmware" vmw:value="{firmware}"/>' if firmware else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Envelope xmlns="http://schemas.dmtf.org/ovf/envelope/1" xmlns:ovf="http://schemas.dmtf.org/ovf/envelope/1"
  xmlns:rasd="http://schemas.dmtf.org/wbem/wscim/1/cim-schema/2/CIM_ResourceAllocationSettingData"
  xmlns:vmw="http://www.vmware.com/schema/ovf">
  <References>{files}</References>
  <DiskSection><Info>Virtual disk information</Info>{disk_els}</DiskSection>
  <VirtualSystem ovf:id="web01">
    <Info>A virtual machine</Info><Name>web01</Name>
    <OperatingSystemSection ovf:id="94" vmw:osType="{os_type}"><Info>OS</Info></OperatingSystemSection>
    <VirtualHardwareSection>
      <Item><rasd:AllocationUnits>hertz * 10^6</rasd:AllocationUnits><rasd:InstanceID>1</rasd:InstanceID>
        <rasd:ResourceType>3</rasd:ResourceType><rasd:VirtualQuantity>{cpus}</rasd:VirtualQuantity></Item>
      <Item><rasd:AllocationUnits>byte * 2^20</rasd:AllocationUnits><rasd:InstanceID>2</rasd:InstanceID>
        <rasd:ResourceType>4</rasd:ResourceType><rasd:VirtualQuantity>{memory_mb}</rasd:VirtualQuantity></Item>
      <Item><rasd:InstanceID>3</rasd:InstanceID><rasd:ResourceSubType>{controller}</rasd:ResourceSubType>
        <rasd:ResourceType>6</rasd:ResourceType></Item>
      {disk_items}
      {fw}
    </VirtualHardwareSection>
  </VirtualSystem>
</Envelope>"""


def manifest(files: dict[str, bytes], algo: str = "sha256") -> bytes:
    """Manifeste OVF pour les fichiers donnés."""
    return "".join(
        f"{algo.upper()}({name})= {hashlib.new(algo, data).hexdigest()}\n" for name, data in files.items()
    ).encode()


def build_ova(path, members: list[tuple[str, bytes]], symlink: str | None = None) -> None:
    """Écrit une archive tar (USTAR) avec les membres donnés, dans l'ordre."""
    with tarfile.open(path, "w", format=tarfile.USTAR_FORMAT) as tar:
        for name, data in members:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = int(time.time())
            tar.addfile(info, io.BytesIO(data))
        if symlink:
            info = tarfile.TarInfo(symlink)
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            tar.addfile(info)


def simple_ova(path, disk_name="web-disk1.vmdk", disk_bytes=b"KDMV" + b"\0" * 1020, **ovf_kwargs) -> dict:
    """OVA complète (ovf + mf + disque) ; retourne les octets de chaque membre."""
    ovf_kwargs.setdefault("disks", (("vmdisk1", disk_name, 1),))
    ovf = ovf_descriptor(**ovf_kwargs).encode()
    files = {"web.ovf": ovf, disk_name: disk_bytes}
    build_ova(path, [("web.ovf", ovf), ("web.mf", manifest(files)), (disk_name, disk_bytes)])
    return files


# ── vzdump (VMA) ──────────────────────────────

def qemu_server_conf(boot="scsi0", bios="ovmf", ostype="l26", memory=2048, cores=2, sockets=1,
                     disks=("scsi0",), name="pve-web") -> str:
    """Configuration Proxmox `qemu-server.conf` minimale."""
    lines = [f"boot: order={boot};ide2;net0", f"cores: {cores}", f"memory: {memory}", f"name: {name}",
             f"ostype: {ostype}", "scsihw: virtio-scsi-pci", f"sockets: {sockets}"]
    if bios:
        lines.append(f"bios: {bios}")
    lines += [f"{key}: local-lvm:vm-101-disk-{i},size=1G" for i, key in enumerate(disks)]
    lines += ["ide2: none,media=cdrom", "", "[before-upgrade]", "memory: 512"]
    return "\n".join(lines) + "\n"


def build_vma(devices: list[tuple[str, bytes]], conf: str | None = None, archive_uuid: bytes | None = None,
              corrupt_extent: bool = False, foreign_uuid_extent: bool = False) -> bytes:
    """
    Sauvegarde VMA (non compressée) conforme à la spécification Proxmox.

    Args:
        devices: [(nom du périphérique, contenu du disque)] — dev_id 1, 2…
        conf: contenu de qemu-server.conf (None = pas de configuration).
    """
    archive_uuid = archive_uuid or uuid.uuid4().bytes
    blob = bytearray(b"\0")

    def add_blob(data: bytes) -> int:
        ptr = len(blob)
        blob.extend(bytes([len(data) & 255, len(data) >> 8]) + data)
        return ptr

    header = bytearray(12288)
    header[0:4] = b"VMA\0"
    struct.pack_into(">I", header, 4, 1)
    header[8:24] = archive_uuid
    struct.pack_into(">q", header, 24, int(time.time()))
    if conf is not None:
        struct.pack_into(">I", header, 2044, add_blob(b"qemu-server.conf\0"))
        struct.pack_into(">I", header, 3068, add_blob(conf.encode()))
    for dev_id, (name, data) in enumerate(devices, start=1):
        struct.pack_into(">IIQ", header, 4096 + 32 * dev_id, add_blob(name.encode() + b"\0"), 0, len(data))
    struct.pack_into(">III", header, 48, 12288, len(blob), 12288 + len(blob))
    full = bytes(header) + bytes(blob)
    full = full[:32] + hashlib.md5(full).digest() + full[48:]

    clusters = []
    for dev_id, (_, data) in enumerate(devices, start=1):
        for cluster in range(-(-len(data) // CLUSTER)):
            chunk = data[cluster * CLUSTER:(cluster + 1) * CLUSTER].ljust(CLUSTER, b"\0")
            mask, blocks = 0, b""
            for i in range(16):
                block = chunk[i * BLOCK:(i + 1) * BLOCK]
                if block != b"\0" * BLOCK:
                    mask |= 1 << i
                    blocks += block
            if mask:
                clusters.append(((mask << 48) | (dev_id << 32) | cluster, blocks))

    out = bytearray(full)
    for start in range(0, len(clusters), BLOCKS_PER_EXTENT):
        group = clusters[start:start + BLOCKS_PER_EXTENT]
        data = b"".join(blocks for _, blocks in group)
        infos = [info for info, _ in group] + [0] * (BLOCKS_PER_EXTENT - len(group))
        ext_uuid = uuid.uuid4().bytes if foreign_uuid_extent else archive_uuid
        ext = b"VMAE" + struct.pack(">HH", 0, len(data) // BLOCK) + ext_uuid + b"\0" * 16 \
            + struct.pack(f">{BLOCKS_PER_EXTENT}Q", *infos)
        digest = hashlib.md5(ext + data).digest()
        if corrupt_extent:
            data = b"\xff" + data[1:]
        out += ext[:24] + digest + ext[40:] + data
    return bytes(out)


def compress(data: bytes, kind: str | None) -> bytes:
    """Compresse une sauvegarde comme vzdump (zst, gz, lzo ou None)."""
    if kind is None:
        return data
    if kind == "gz":
        return gzip.compress(data)
    if kind == "zst":
        import zstandard
        return zstandard.ZstdCompressor().compress(data)
    if kind == "lzo":
        assert shutil.which("lzop"), "lzop requis"
        return subprocess.run(["lzop", "-c"], input=data, capture_output=True, check=True).stdout
    raise ValueError(kind)


def disk_with_data(size: int, chunks: dict[int, bytes]) -> bytes:
    """Disque brut de `size` octets avec des données aux offsets donnés."""
    disk = bytearray(size)
    for offset, data in chunks.items():
        disk[offset:offset + len(data)] = data
    return bytes(disk)
