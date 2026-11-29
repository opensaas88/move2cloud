"""Tests Glance : propriétés matérielles (UEFI), attente `active`, intégrité de l'upload."""

import hashlib
from types import SimpleNamespace

import pytest

import app.services.glance_service as gs


def test_hardware_properties_bios_scsi():
    props = gs.build_hardware_properties("scsi", "linux", "bios")
    assert props["hw_scsi_model"] == "virtio-scsi"
    # BIOS toujours déclaré explicitement (pas de dépendance au défaut de la région)
    assert props["hw_firmware_type"] == "bios" and props["hw_machine_type"] == "pc"


def test_hardware_properties_uefi_virtio_blk():
    props = gs.build_hardware_properties("virtio", "windows", "uefi")
    assert props["hw_firmware_type"] == "uefi"
    assert props["hw_machine_type"] == "q35"
    assert "hw_scsi_model" not in props
    assert props["os_type"] == "windows"


def test_hashing_reader_computes_digests(tmp_path):
    path = tmp_path / "f.bin"
    path.write_bytes(b"abc" * 1000)
    with open(path, "rb") as fh:
        reader = gs._HashingReader(fh, 3000)
        assert len(reader) == 3000
        while reader.read(512):
            pass
    assert reader.md5.hexdigest() == hashlib.md5(b"abc" * 1000).hexdigest()
    assert reader.sha512.hexdigest() == hashlib.sha512(b"abc" * 1000).hexdigest()


def _reader_for(data: bytes):
    reader = gs._HashingReader(SimpleNamespace(read=lambda n=-1: b""), len(data))
    reader.md5.update(data)
    reader.sha512.update(data)
    return reader


def test_verify_integrity_ok():
    data = b"qcow2-bytes"
    image = SimpleNamespace(size=len(data), checksum=hashlib.md5(data).hexdigest(),
                            hash_algo="sha512", hash_value=hashlib.sha512(data).hexdigest())
    gs.verify_image_integrity(image, len(data), _reader_for(data))


@pytest.mark.parametrize("override", [
    {"size": 1}, {"checksum": "0" * 32}, {"hash_value": "0" * 128},
])
def test_verify_integrity_detects_mismatch(override):
    data = b"qcow2-bytes"
    fields = {"size": len(data), "checksum": hashlib.md5(data).hexdigest(),
              "hash_algo": "sha512", "hash_value": hashlib.sha512(data).hexdigest()}
    fields.update(override)
    with pytest.raises(gs.GlanceIntegrityError):
        gs.verify_image_integrity(SimpleNamespace(**fields), len(data), _reader_for(data))


class _FakeImageAPI:
    def __init__(self, statuses):
        self._statuses = list(statuses)

    def get_image(self, image_id):
        status = self._statuses.pop(0) if len(self._statuses) > 1 else self._statuses[0]
        return SimpleNamespace(id=image_id, status=status, size=10)


def test_wait_until_active(monkeypatch):
    monkeypatch.setattr(gs.time, "sleep", lambda s: None)
    conn = SimpleNamespace(image=_FakeImageAPI(["queued", "saving", "active"]))
    assert gs._wait_until_active(conn, "img", timeout=60).status == "active"


def test_wait_until_active_raises_on_killed(monkeypatch):
    monkeypatch.setattr(gs.time, "sleep", lambda s: None)
    conn = SimpleNamespace(image=_FakeImageAPI(["saving", "killed"]))
    with pytest.raises(RuntimeError, match="killed"):
        gs._wait_until_active(conn, "img", timeout=60)


def test_wait_until_active_times_out(monkeypatch):
    monkeypatch.setattr(gs.time, "sleep", lambda s: None)
    conn = SimpleNamespace(image=_FakeImageAPI(["saving"]))
    assert gs._wait_until_active(conn, "img", timeout=0).status == "saving"


def test_upload_to_glance_end_to_end(monkeypatch, tmp_path):
    """Création, propriétés UEFI, upload streamé et vérification d'intégrité."""
    data = b"QFI\xfb" + b"x" * 5000
    path = tmp_path / "img.qcow2"
    path.write_bytes(data)
    calls = {}

    image_ok = SimpleNamespace(
        id="img-1", status="active", size=len(data), disk_format="qcow2", container_format="bare",
        checksum=hashlib.md5(data).hexdigest(), hash_algo="sha512",
        hash_value=hashlib.sha512(data).hexdigest(),
    )
    image_api = SimpleNamespace(
        create_image=lambda **kw: calls.setdefault("create", kw) and SimpleNamespace(id="img-1"),
        update_image=lambda image_id, **kw: calls.setdefault("props", kw),
        get_image=lambda image_id: image_ok,
        get_endpoint=lambda: "https://image.gra.cloud.ovh.net/v2/",
        delete_image=lambda image_id: calls.setdefault("deleted", image_id),
    )
    conn = SimpleNamespace(image=image_api, auth_token="tok")
    monkeypatch.setattr(gs, "_get_openstack_connection", lambda creds=None: conn)

    def fake_put(url, headers, data, timeout):
        calls["url"] = url
        body = b""
        while chunk := data.read(1024):
            body += chunk
        calls["body"] = body
        return SimpleNamespace(status_code=204, text="")

    monkeypatch.setattr(gs.requests, "put", fake_put)

    image_id = gs.upload_to_glance(str(path), "srv", min_disk_gb=10, firmware="uefi")
    assert image_id == "img-1"
    assert calls["url"] == "https://image.gra.cloud.ovh.net/v2/images/img-1/file"
    assert calls["body"] == data
    assert calls["props"]["hw_firmware_type"] == "uefi"
    assert "deleted" not in calls

    # Empreinte divergente → image supprimée et erreur levée
    image_ok.checksum = "0" * 32
    with pytest.raises(gs.GlanceIntegrityError):
        gs.upload_to_glance(str(path), "srv")
    assert calls["deleted"] == "img-1"
