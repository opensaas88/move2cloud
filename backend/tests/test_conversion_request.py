"""Tests de validation de la requête de migration (ConversionRequest / API)."""

import pytest
from pydantic import ValidationError

import app.services.conversion_service as cs
from app.models.schemas import (
    ConversionRequest,
    DiskBus,
    FirmwareType,
    SourceFormat,
    source_format_from_filename,
    validate_upload_filename,
)


@pytest.mark.parametrize("name, fmt", [
    ("a.vmdk", SourceFormat.VMDK), ("dir/B.VMDK", SourceFormat.VMDK), ("c.qcow2", SourceFormat.QCOW2),
])
def test_source_format_from_filename(name, fmt):
    assert source_format_from_filename(name) == fmt


@pytest.mark.parametrize("name", ["a.raw", "a.vhdx", "a", "a.qcow"])
def test_source_format_rejects_unsupported(name):
    with pytest.raises(ValueError):
        source_format_from_filename(name)


def test_validate_upload_filename_accepts_unicode():
    assert validate_upload_filename("Serveur Évry (prod)+1.vmdk")


def test_conversion_request_defaults():
    req = ConversionRequest(s3_key="vmdk-uploads/a.qcow2", image_name="  web01  ")
    assert req.image_name == "web01"
    assert req.disk_bus == DiskBus.SCSI
    assert req.firmware == FirmwareType.AUTO


@pytest.mark.parametrize("payload", [
    {"s3_key": "vmdk-uploads/a.iso"},
    {"s3_key": "vmdk-uploads/../secret/a.vmdk"},
    {"s3_key": "/abs/a.vmdk"},
    {"image_name": ""},
    {"image_name": "bad\nname"},
    {"image_name": "x" * 256},
    {"min_disk_gb": -1},
    {"min_ram_mb": -5},
    {"disk_bus": "sata"},
    {"os_type": "bsd"},
    {"firmware": "coreboot"},
    {"disk_format": "raw"},
])
def test_conversion_request_rejects_invalid(payload):
    data = {"s3_key": "vmdk-uploads/a.vmdk", "image_name": "img", **payload}
    with pytest.raises(ValidationError):
        ConversionRequest(**data)


def test_start_endpoint_returns_422_on_invalid_bus(client, dummy_full_config):
    res = client.post("/api/conversion/start", json={
        "s3_key": "vmdk-uploads/a.vmdk", "image_name": "img", "disk_bus": "sata",
    })
    assert res.status_code == 422


def test_start_endpoint_accepts_qcow2(client, dummy_full_config, monkeypatch):
    captured = {}

    async def fake_pipeline(**kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(cs, "run_conversion_pipeline", fake_pipeline)
    res = client.post("/api/conversion/start", json={
        "s3_key": "vmdk-uploads/a.qcow2", "image_name": "img", "firmware": "uefi", "disk_bus": "virtio",
    })
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["source_format"] == "qcow2"
    assert body["firmware"] == "uefi"
    assert body["disk_bus"] == "virtio"
    cs._tasks.pop(body["task_id"], None)
