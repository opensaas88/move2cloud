"""Test de (re)génération des URLs pré-signées de parties multipart."""

import app.services.s3_service as s3_service


class _FakeClient:
    def generate_presigned_url(self, op, Params, ExpiresIn):
        return f"https://signed/{Params['PartNumber']}?exp={ExpiresIn}"


def test_generate_part_urls(monkeypatch, dummy_s3):
    monkeypatch.setattr(s3_service, "_get_s3_client", lambda: _FakeClient())
    urls = s3_service.generate_part_urls("vmdk-uploads/x.vmdk", "uid", 3)
    assert len(urls) == 3
    assert urls[0].startswith("https://signed/1")
    assert urls[2].startswith("https://signed/3")
