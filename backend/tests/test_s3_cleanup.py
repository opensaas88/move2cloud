"""Test du nettoyage des uploads multipart orphelins (client S3 simulé)."""

from datetime import datetime, timedelta, timezone

import app.services.s3_service as s3_service


class _FakePaginator:
    """Imite botocore paginator : une seule page contenant tous les uploads."""

    def __init__(self, uploads):
        self._uploads = uploads

    def paginate(self, **kwargs):
        yield {"Uploads": self._uploads}


class _FakeS3Client:
    def __init__(self, uploads):
        self._uploads = uploads
        self.aborted = []

    def get_paginator(self, operation_name):
        return _FakePaginator(self._uploads)

    def abort_multipart_upload(self, Bucket, Key, UploadId):
        self.aborted.append((Key, UploadId))


def test_cleanup_aborts_only_old(monkeypatch, dummy_s3):
    now = datetime.now(timezone.utc)
    uploads = [
        {"Key": "vmdk-uploads/old.vmdk", "UploadId": "u-old",
         "Initiated": now - timedelta(hours=48)},
        {"Key": "vmdk-uploads/recent.vmdk", "UploadId": "u-recent",
         "Initiated": now - timedelta(hours=1)},
    ]
    fake = _FakeS3Client(uploads)
    monkeypatch.setattr(s3_service, "_get_s3_client", lambda: fake)

    result = s3_service.cleanup_orphan_multipart_uploads(older_than_hours=24)

    assert result == {"inspected": 2, "aborted": 1}
    assert fake.aborted == [("vmdk-uploads/old.vmdk", "u-old")]
