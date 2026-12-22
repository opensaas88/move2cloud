"""
SEC-25 : le profil client actif est porté par la session, pas par le processus.

Avant : basculer de profil dans un navigateur basculait tous les opérateurs.
A sélectionnait le client X, B basculait sur Y, A téléversait : le disque de X
partait dans le bucket de Y. Les tâches, rapports et flux SSE de tous les
profils étaient visibles de tout utilisateur.
"""

import pytest
from fastapi.testclient import TestClient

import app.services.conversion_service as conversion_service
from app.config import DEFAULT_PROFILE, config_store
from app.main import app
from app.models.schemas import TaskInfo, TaskStatus


def _s3_payload(bucket):
    return {
        "access_key": "AK", "secret_key": "SK", "region": "gra",
        "bucket_name": bucket,
        "endpoint_url": "https://s3.gra.io.cloud.ovh.net",
    }


@pytest.fixture
def two_operators():
    """Deux navigateurs (deux cookies de session) sur le même serveur."""
    a, b = TestClient(app), TestClient(app)
    assert a.post("/api/settings/profiles", json={"name": "client-x"}).status_code == 200
    assert a.post("/api/settings/s3", json=_s3_payload("bucket-x")).status_code == 200
    assert b.post("/api/settings/profiles", json={"name": "client-y"}).status_code == 200
    assert b.post("/api/settings/s3", json=_s3_payload("bucket-y")).status_code == 200
    yield a, b


@pytest.fixture
def tasks_x_y():
    """Une tâche par client, injectée dans le registre en mémoire."""
    created = []
    for tid, profile in (("task-x", "client-x"), ("task-y", "client-y"), ("task-d", DEFAULT_PROFILE)):
        conversion_service._tasks[tid] = TaskInfo(
            task_id=tid, status=TaskStatus.COMPLETED, progress=100,
            image_name=f"img-{profile}", profile=profile,
        )
        created.append(tid)
    yield
    for tid in created:
        conversion_service._tasks.pop(tid, None)


def test_upload_goes_to_bucket_of_own_session(two_operators):
    a, b = two_operators
    res = a.post("/api/s3/presigned-url", json={"filename": "disk.vmdk", "file_size": 10})
    assert res.status_code == 200
    assert "bucket-x" in res.json()["upload_url"]
    res = b.post("/api/s3/presigned-url", json={"filename": "disk.vmdk", "file_size": 10})
    assert "bucket-y" in res.json()["upload_url"]


def test_status_reflects_own_session_profile(two_operators):
    a, b = two_operators
    assert a.get("/api/settings/status").json()["active_profile"] == "client-x"
    assert b.get("/api/settings/status").json()["s3_bucket"] == "bucket-y"
    actives = [p["name"] for p in a.get("/api/settings/profiles").json() if p["active"]]
    assert actives == ["client-x"]


def test_select_in_one_session_does_not_switch_the_other(two_operators):
    a, b = two_operators
    assert b.post("/api/settings/profiles/select", json={"name": "client-x"}).status_code == 200
    assert b.get("/api/settings/status").json()["active_profile"] == "client-x"
    # A n'a rien demandé : il reste sur son client.
    a.post("/api/settings/profiles/select", json={"name": "client-x"})
    b.post("/api/settings/profiles/select", json={"name": "client-y"})
    assert a.get("/api/settings/status").json()["s3_bucket"] == "bucket-x"


def test_deleted_profile_falls_back_to_default(two_operators):
    a, b = two_operators
    assert b.delete("/api/settings/profiles/client-x").status_code == 200
    assert a.get("/api/settings/status").json()["active_profile"] == DEFAULT_PROFILE


def test_new_session_starts_on_default_profile(two_operators):
    assert TestClient(app).get("/api/settings/status").json()["active_profile"] == DEFAULT_PROFILE
    # Le registre global n'a pas été déplacé par les sessions.
    assert config_store.active_profile == DEFAULT_PROFILE


def test_task_list_filtered_by_selected_profiles(two_operators, tasks_x_y):
    a, b = two_operators
    ids_a = {t["task_id"] for t in a.get("/api/conversion/tasks").json()}
    ids_b = {t["task_id"] for t in b.get("/api/conversion/tasks").json()}
    assert "task-x" in ids_a and "task-y" not in ids_a
    assert "task-y" in ids_b and "task-x" not in ids_b
    # Le profil par défaut, actif à l'ouverture de toute session, reste visible.
    assert "task-d" in ids_a and "task-d" in ids_b


@pytest.mark.parametrize("suffix", ["", "/report", "/events"])
def test_task_of_other_profile_is_not_found(two_operators, tasks_x_y, suffix):
    a, _ = two_operators
    assert a.get(f"/api/conversion/tasks/task-y{suffix}").status_code == 404


def test_task_visible_after_selecting_its_profile(two_operators, tasks_x_y):
    a, _ = two_operators
    a.post("/api/settings/profiles/select", json={"name": "client-y"})
    assert a.get("/api/conversion/tasks/task-y").status_code == 200
    assert a.get("/api/conversion/tasks/task-y/report").status_code == 200
