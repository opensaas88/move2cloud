"""Tests de l'explorateur de buckets : classification VMware/Proxmox, navigation, pré-vérification."""

from datetime import datetime, timezone

import pytest

import app.services.conversion_service as cs
from app.config import config_store
from app.models.schemas import S3Credentials, SourcePlatform
from app.services import image_catalog, s3_service
from tests.disk_images import GIB, qcow2_header, vmdk_sparse_header

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _creds(bucket="test-bucket"):
    return S3Credentials(access_key="AK", secret_key="SK", bucket_name=bucket)


# ── Classification ────────────────────────────

@pytest.mark.parametrize("key, platform, migratable, vm_id", [
    ("exports/web01.vmdk", "vmware", True, None),
    ("exports/web01-disk1.VMDK", "vmware", True, None),
    ("ds1/web01/web01-flat.vmdk", "vmware", False, None),
    ("ds1/web01/web01-000001.vmdk", "vmware", False, None),
    ("ds1/web01/web01-000001-delta.vmdk", "vmware", False, None),
    ("ds1/web01/web01-ctk.vmdk", "vmware", False, None),
    ("ds1/web01/web01-s001.vmdk", "vmware", False, None),
    ("backup-202401.vmdk", "vmware", True, None),          # date ≠ snapshot
    ("pve/images/101/vm-101-disk-0.qcow2", "proxmox", True, "101"),
    ("base-9000-disk-1.qcow2", "proxmox", True, "9000"),
    ("dump/images/205/custom-name.qcow2", "proxmox", True, "205"),
    ("libvirt/centos9.qcow2", "kvm", True, None),
])
def test_classify(key, platform, migratable, vm_id):
    info = image_catalog.classify_disk_image(key)
    assert info.platform == SourcePlatform(platform)
    assert info.migratable is migratable
    assert info.vm_id == vm_id
    if not migratable:
        assert info.reason


@pytest.mark.parametrize("key", ["a.iso", "d.raw", "folder/", "e.tar.zst", "f.zst"])
def test_classify_ignores_other_files(key):
    assert image_catalog.classify_disk_image(key) is None


@pytest.mark.parametrize("key, fmt, platform, migratable, vm_id", [
    ("exports/web01.ova", "ova", "vmware", True, None),
    ("exports/web01.ovf", "ova", "vmware", False, None),
    ("dump/vzdump-qemu-101-2026_01_01-00_00_00.vma.zst", "vzdump", "proxmox", True, "101"),
    ("dump/vzdump-qemu-7-2026_01_01-00_00_00.vma.lzo", "vzdump", "proxmox", True, "7"),
    ("dump/other-backup.vma", "vzdump", "proxmox", True, None),
    ("dump/vzdump-lxc-200-2026_01_01-00_00_00.tar.zst", "vzdump", "proxmox", False, "200"),
])
def test_classify_archives(key, fmt, platform, migratable, vm_id):
    info = image_catalog.classify_disk_image(key)
    assert (info.format.value, info.platform.value, info.migratable, info.vm_id) == (fmt, platform, migratable, vm_id)


def test_creds_for_bucket():
    creds = _creds()
    assert image_catalog.creds_for_bucket(creds, None) is creds
    other = image_catalog.creds_for_bucket(creds, "proxmox-dumps")
    assert other.bucket_name == "proxmox-dumps" and other.access_key == "AK"
    assert creds.bucket_name == "test-bucket"  # original inchangé
    with pytest.raises(ValueError):
        image_catalog.creds_for_bucket(creds, "Bad_Bucket")


def test_list_buckets_always_includes_configured(monkeypatch):
    monkeypatch.setattr(s3_service, "list_buckets", lambda creds: [])
    assert image_catalog.list_buckets(_creds()) == [{"name": "test-bucket", "configured": True}]
    monkeypatch.setattr(s3_service, "list_buckets", lambda creds: ["a-bucket", "test-bucket"])
    names = [b["name"] for b in image_catalog.list_buckets(_creds())]
    assert names == ["a-bucket", "test-bucket"]


def _fake_page(monkeypatch, captured):
    def page(creds, prefix="", delimiter="/", continuation_token=None, max_keys=1000):
        captured.update(bucket=creds.bucket_name, prefix=prefix, delimiter=delimiter, token=continuation_token)
        objects = [
            {"key": f"{prefix}web01.vmdk", "size": 5 * GIB, "last_modified": NOW.isoformat()},
            {"key": f"{prefix}web01-flat.vmdk", "size": 5 * GIB, "last_modified": NOW.isoformat()},
            {"key": f"{prefix}vm-101-disk-0.qcow2", "size": GIB, "last_modified": NOW.isoformat()},
            {"key": f"{prefix}notes.txt", "size": 10, "last_modified": NOW.isoformat()},
        ]
        return {"objects": objects, "folders": [f"{prefix}sub/"], "next_token": "tok2"}

    monkeypatch.setattr(s3_service, "list_objects_page", page)


def test_browse_classifies_and_paginates(monkeypatch):
    captured = {}
    _fake_page(monkeypatch, captured)
    result = image_catalog.browse(_creds(), bucket="other-bucket", prefix="exports/", continuation_token="t1")
    assert captured == {"bucket": "other-bucket", "prefix": "exports/", "delimiter": "/", "token": "t1"}
    assert result["bucket"] == "other-bucket"
    assert result["folders"] == ["exports/sub/"]
    assert [i["name"] for i in result["images"]] == ["web01.vmdk", "web01-flat.vmdk", "vm-101-disk-0.qcow2"]
    assert [i["platform"] for i in result["images"]] == ["vmware", "vmware", "proxmox"]
    assert result["images"][1]["migratable"] is False
    assert result["truncated"] is True and result["next_token"] == "tok2"


def test_browse_recursive_has_no_delimiter(monkeypatch):
    captured = {}
    _fake_page(monkeypatch, captured)
    image_catalog.browse(_creds(), recursive=True)
    assert captured["delimiter"] is None and captured["bucket"] == "test-bucket"


# ── API ───────────────────────────────────────

def test_browse_endpoint(client, dummy_s3, monkeypatch):
    _fake_page(monkeypatch, {})
    res = client.get("/api/s3/browse", params={"bucket": "pve-backups", "prefix": "images/"})
    assert res.status_code == 200
    body = res.json()
    assert body["bucket"] == "pve-backups" and len(body["images"]) == 3


def test_browse_endpoint_rejects_bad_bucket(client, dummy_s3):
    assert client.get("/api/s3/browse", params={"bucket": "../x"}).status_code == 400


def test_browse_requires_config(client):
    assert client.get("/api/s3/browse").status_code == 400
    assert client.get("/api/s3/buckets").status_code == 400


def test_buckets_endpoint(client, dummy_s3, monkeypatch):
    monkeypatch.setattr(s3_service, "list_buckets", lambda creds: ["vmware-exports"])
    res = client.get("/api/s3/buckets")
    assert res.status_code == 200
    assert {"name": "test-bucket", "configured": True} in res.json()["buckets"]


def _fake_remote(monkeypatch, data, captured=None):
    def head(key, creds=None):
        if captured is not None:
            captured["bucket"] = creds.bucket_name
        return {"ContentLength": len(data)}

    monkeypatch.setattr(s3_service, "check_object_exists", head)
    monkeypatch.setattr(s3_service, "read_object_head", lambda key, n, creds=None: data[:n])


def test_preflight_endpoint_compatible(client, dummy_s3, monkeypatch):
    captured = {}
    _fake_remote(monkeypatch, vmdk_sparse_header(20 * GIB), captured)
    res = client.post("/api/conversion/preflight",
                      json={"s3_key": "esx/web01.vmdk", "bucket": "vmware-exports"})
    assert res.status_code == 200
    body = res.json()
    assert body["compatible"] is True
    assert body["bucket"] == "vmware-exports" and captured["bucket"] == "vmware-exports"
    assert body["report"]["virtual_size_bytes"] == 20 * GIB


def test_preflight_endpoint_incompatible(client, dummy_s3, monkeypatch):
    _fake_remote(monkeypatch, qcow2_header(backing=True))
    res = client.post("/api/conversion/preflight", json={"s3_key": "pve/vm-101-disk-0.qcow2"})
    assert res.status_code == 200
    body = res.json()
    assert body["compatible"] is False
    errors = [c["code"] for c in body["report"]["checks"] if c["level"] == "error"]
    assert errors == ["qcow2.backing_file"]


def test_preflight_endpoint_not_found(client, dummy_s3, monkeypatch):
    def missing(key, creds=None):
        raise s3_service.S3ObjectNotFoundError("b", key)

    monkeypatch.setattr(s3_service, "check_object_exists", missing)
    res = client.post("/api/conversion/preflight", json={"s3_key": "x.vmdk"})
    assert res.status_code == 404


def test_start_with_other_bucket_snapshots_bucket(client, dummy_full_config, monkeypatch):
    captured = {}

    async def fake_pipeline(**kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(cs, "run_conversion_pipeline", fake_pipeline)
    res = client.post("/api/conversion/start", json={
        "s3_key": "images/101/vm-101-disk-0.qcow2", "image_name": "pve-101", "bucket": "pve-backups",
    })
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["bucket"] == "pve-backups"
    assert body["source_platform"] == "proxmox"
    assert captured["s3_creds"].bucket_name == "pve-backups"
    assert config_store.s3.bucket_name == "test-bucket"  # profil inchangé
    cs._tasks.pop(body["task_id"], None)


def test_start_rejects_invalid_bucket(client, dummy_full_config):
    res = client.post("/api/conversion/start", json={
        "s3_key": "a.vmdk", "image_name": "img", "bucket": "UPPER_case",
    })
    assert res.status_code == 422


# ── s3_service (client boto3 simulé) ──────────

class _FakeS3Client:
    def __init__(self, deny_list=False):
        self.deny_list = deny_list
        self.params = None

    def list_buckets(self):
        if self.deny_list:
            from botocore.exceptions import ClientError
            raise ClientError({"Error": {"Code": "AccessDenied"}}, "ListBuckets")
        return {"Buckets": [{"Name": "zeta"}, {"Name": "alpha"}]}

    def list_objects_v2(self, **params):
        self.params = params
        return {
            "Contents": [{"Key": "a/x.vmdk", "Size": 1, "LastModified": NOW}],
            "CommonPrefixes": [{"Prefix": "a/b/"}],
            "IsTruncated": True, "NextContinuationToken": "n",
        }


def test_s3_list_buckets_sorted_and_denied(monkeypatch):
    monkeypatch.setattr(s3_service, "_get_s3_client", lambda creds=None: _FakeS3Client())
    assert s3_service.list_buckets(_creds()) == ["alpha", "zeta"]
    monkeypatch.setattr(s3_service, "_get_s3_client", lambda creds=None: _FakeS3Client(deny_list=True))
    assert s3_service.list_buckets(_creds()) == []


def test_s3_list_objects_page(monkeypatch):
    fake = _FakeS3Client()
    monkeypatch.setattr(s3_service, "_get_s3_client", lambda creds=None: fake)
    page = s3_service.list_objects_page(_creds("b1"), prefix="a/", continuation_token="t", max_keys=5000)
    assert fake.params == {"Bucket": "b1", "Prefix": "a/", "MaxKeys": 1000,
                           "Delimiter": "/", "ContinuationToken": "t"}
    assert page["objects"][0]["key"] == "a/x.vmdk"
    assert page["folders"] == ["a/b/"] and page["next_token"] == "n"
    s3_service.list_objects_page(_creds("b1"), delimiter=None)
    assert "Delimiter" not in fake.params


# ── Archives OVA / vzdump ─────────────────────

def test_preflight_endpoint_on_vzdump(client, dummy_s3, monkeypatch):
    from tests.archive_builders import build_vma, compress, qemu_server_conf

    data = compress(build_vma([("drive-scsi0", b"\x55" * 8192)], conf=qemu_server_conf(ostype="win11")), "zst")
    _fake_remote(monkeypatch, data)
    res = client.post("/api/conversion/preflight",
                      json={"s3_key": "dump/vzdump-qemu-101-2026_01_01-00_00_00.vma.zst", "bucket": "pve-backups"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["compatible"] is True
    assert body["report"]["archive"]["os_type"] == "windows"
    assert body["report"]["archive"]["firmware"] == "uefi"


def test_preflight_endpoint_on_ova(client, dummy_s3, monkeypatch, tmp_path):
    from tests.archive_builders import simple_ova

    simple_ova(tmp_path / "w.ova")
    _fake_remote(monkeypatch, (tmp_path / "w.ova").read_bytes())
    res = client.post("/api/conversion/preflight", json={"s3_key": "exports/w.ova"})
    assert res.status_code == 200
    assert res.json()["report"]["archive"]["boot_disk"] == "web-disk1.vmdk"


def test_upload_accepts_archive_names(client, dummy_s3, monkeypatch):
    monkeypatch.setattr(
        s3_service, "generate_presigned_put_url",
        lambda filename, content_type: {"upload_url": "u", "s3_key": f"vmdk-uploads/{filename}", "method": "PUT"},
    )
    for name in ("web.ova", "vzdump-qemu-101-2026_01_01-00_00_00.vma.zst", "b.vma.lzo"):
        assert client.post("/api/s3/presigned-url", json={"filename": name}).status_code == 200, name
    assert client.post("/api/s3/presigned-url", json={"filename": "a.tar.zst"}).status_code == 400
