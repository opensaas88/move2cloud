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
    assert body["allowed_extensions"] == [".vmdk"]
    assert body["max_file_size"] > 0
