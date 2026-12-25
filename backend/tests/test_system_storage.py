"""GET /api/system/storage : volumétrie du répertoire de travail (TEMP_DIR)."""

import shutil
from collections import namedtuple

import pytest

from app.config import settings
from app.services import conversion_service as cs

GIB = 1024 ** 3
Usage = namedtuple("Usage", "total used free")


@pytest.fixture
def disk(monkeypatch):
    """Remplace shutil.disk_usage ; renvoie une fonction pour fixer l'usage simulé."""
    state = {"usage": Usage(500 * GIB, 270 * GIB, 230 * GIB), "paths": []}

    def fake(path):
        state["paths"].append(path)
        if isinstance(state["usage"], Exception):
            raise state["usage"]
        return state["usage"]

    monkeypatch.setattr(shutil, "disk_usage", fake)
    cs._disk_reservations.clear()
    yield state
    cs._disk_reservations.clear()


def test_storage_reports_disk_usage(client, disk):
    res = client.get("/api/system/storage")
    assert res.status_code == 200
    body = res.json()
    assert disk["paths"] == [settings.temp_dir]
    assert body["path"] == settings.temp_dir
    assert body["total_bytes"] == 500 * GIB
    assert body["used_bytes"] == 270 * GIB
    assert body["free_bytes"] == 230 * GIB
    assert body["running_bytes"] == 0
    assert body["available_bytes"] == 230 * GIB
    assert body["factor"] == 2.5
    assert body["low"] is False
    assert body["needed_bytes"] is None


def test_factor_is_the_one_used_by_the_server_check(client, disk, monkeypatch):
    """Un seul facteur : celui que renvoie la route est celui de _check_disk_space."""
    monkeypatch.setattr(cs, "DISK_SPACE_FACTOR", 10)
    assert client.get("/api/system/storage").json()["factor"] == 10
    disk["usage"] = Usage(500 * GIB, 400 * GIB, 100 * GIB)
    assert cs._check_disk_space(20 * GIB) is False   # 200 Go requis > 100 libres
    monkeypatch.setattr(cs, "DISK_SPACE_FACTOR", 2.5)
    assert cs._check_disk_space(20 * GIB) is True    # 50 Go requis


@pytest.mark.parametrize("usage, low", [
    (Usage(1000 * GIB, 920 * GIB, 80 * GIB), True),    # 8 % libres, mais > 50 Go
    (Usage(200 * GIB, 160 * GIB, 40 * GIB), True),     # 20 % libres, mais < 50 Go
    (Usage(200 * GIB, 140 * GIB, 60 * GIB), False),    # 30 % et 60 Go
])
def test_low_flag(client, disk, usage, low):
    disk["usage"] = usage
    assert client.get("/api/system/storage").json()["low"] is low


def test_running_conversions_are_reserved(client, disk, tmp_path):
    """L'espace réservé moins ce qui est déjà écrit compte comme « en cours »."""
    work = tmp_path / "t1"
    work.mkdir()
    (work / "src.vmdk").write_bytes(b"\0" * (4 * 1024 * 1024))
    written = cs._dir_allocated_bytes(str(work))
    cs._reserve_disk("t1", 105 * GIB, str(work))
    body = client.get("/api/system/storage").json()
    assert body["running_bytes"] == 105 * GIB - written
    assert body["running_tasks"] == 1
    assert body["available_bytes"] == 230 * GIB - body["running_bytes"]
    cs._release_disk("t1")
    assert client.get("/api/system/storage").json()["running_bytes"] == 0


def test_low_counts_running_reservations(client, disk, tmp_path):
    disk["usage"] = Usage(500 * GIB, 300 * GIB, 200 * GIB)
    cs._reserve_disk("t1", 170 * GIB, str(tmp_path / "absent"))
    body = client.get("/api/system/storage").json()
    assert body["available_bytes"] == 30 * GIB
    assert body["low"] is True


def test_needed_bytes_follow_the_server_rule(client, disk):
    res = client.get("/api/system/storage", params=[
        ("name", "vmdk-uploads/srv-erp01.vmdk"), ("size", str(42 * GIB)),
    ])
    body = res.json()
    assert body["needed_bytes"] == int(42 * GIB * 2.5)
    assert body["sources_estimated"] == 1
    # Archive OVA : disque extrait en plus (×1,6), puis la marge ×2,5.
    ova = client.get("/api/system/storage", params=[("name", "vm.ova"), ("size", str(10 * GIB))]).json()
    assert ova["needed_bytes"] == cs.required_disk_bytes("vm.ova", 10 * GIB) == int(10 * GIB * 1.6 * 2.5)


def test_needed_bytes_sum_and_skip_unsupported(client, disk):
    body = client.get("/api/system/storage", params=[
        ("name", "a.vmdk"), ("size", str(10 * GIB)),
        ("name", "notes.txt"), ("size", str(1 * GIB)),
        ("name", "b.qcow2"), ("size", str(4 * GIB)),
    ]).json()
    assert body["needed_bytes"] == int(14 * GIB * 2.5)
    assert body["sources_estimated"] == 2


def test_name_size_mismatch_is_rejected(client, disk):
    res = client.get("/api/system/storage", params=[("name", "a.vmdk")])
    assert res.status_code == 422


def test_disk_error_answers_cleanly(client, disk, caplog):
    disk["usage"] = PermissionError(13, "Permission denied", "/srv/secret/tmp-dir")
    res = client.get("/api/system/storage")
    assert res.status_code == 503
    detail = res.json()["detail"]
    assert "Traceback" not in res.text
    assert "/srv/secret" not in res.text
    assert settings.temp_dir not in res.text
    assert "espace disque" in detail.lower()


def test_storage_route_is_protected(client, disk, monkeypatch):
    monkeypatch.setattr(settings, "allow_unauthenticated_dev", False)
    monkeypatch.setattr(settings, "api_token", "jeton")
    assert client.get("/api/system/storage").status_code == 401
    assert client.get("/api/system/storage", headers={"X-API-Token": "jeton"}).status_code == 200
