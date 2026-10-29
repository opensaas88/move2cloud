"""Tests de validation du routeur S3 (chemins de rejet, sans réseau)."""


def test_presigned_requires_config(client):
    res = client.post("/api/s3/presigned-url", json={"filename": "x.vmdk"})
    assert res.status_code == 400


def test_presigned_rejects_non_vmdk(client, dummy_s3):
    res = client.post("/api/s3/presigned-url", json={"filename": "image.iso"})
    assert res.status_code == 400
    assert ".vmdk" in res.json()["detail"]


def test_presigned_rejects_too_large(client, dummy_s3):
    huge = 9999 * 1024 * 1024 * 1024  # 9,7 To > limite par défaut (500 Go)
    res = client.post(
        "/api/s3/presigned-url",
        json={"filename": "image.vmdk", "file_size": huge},
    )
    assert res.status_code == 413


def test_multipart_init_requires_size(client, dummy_s3):
    res = client.post("/api/s3/multipart/init", json={"filename": "image.vmdk"})
    assert res.status_code == 400


def test_multipart_init_rejects_too_large(client, dummy_s3):
    huge = 9999 * 1024 * 1024 * 1024
    res = client.post(
        "/api/s3/multipart/init",
        json={"filename": "image.vmdk", "file_size": huge},
    )
    assert res.status_code == 413


def test_upload_config_exposes_limits(client):
    res = client.get("/api/s3/config")
    assert res.status_code == 200
    body = res.json()
    assert body["allowed_extensions"] == [".vmdk", ".qcow2", ".ova", ".vma", ".vma.zst", ".vma.gz", ".vma.lzo"]
    assert body["max_file_size"] > 0


def test_presigned_accepts_qcow2_name(client, dummy_s3, monkeypatch):
    from app.services import s3_service

    monkeypatch.setattr(
        s3_service, "generate_presigned_put_url",
        lambda filename, content_type: {
            "upload_url": "https://u", "s3_key": f"vmdk-uploads/{filename}", "method": "PUT",
        },
    )
    res = client.post("/api/s3/presigned-url", json={"filename": "srv web (1).QCOW2"})
    assert res.status_code == 200
    assert res.json()["s3_key"] == "vmdk-uploads/srv web (1).QCOW2"


def test_presigned_rejects_path_traversal(client, dummy_s3):
    for name in ("../evil.vmdk", "a/b.vmdk", "..vmdk.vmdk", ".hidden.qcow2", "x\\y.vmdk"):
        res = client.post("/api/s3/presigned-url", json={"filename": name})
        assert res.status_code == 400, name


def test_multipart_rejects_unsupported_extension(client, dummy_s3):
    res = client.post(
        "/api/s3/multipart/init", json={"filename": "disk.vhdx", "file_size": 10},
    )
    assert res.status_code == 400
