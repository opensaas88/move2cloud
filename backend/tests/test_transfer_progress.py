"""Tests de la progression des téléchargements (rafraîchissement, débit, ETA, threads)."""

import threading

import app.services.conversion_service as cs
from app.services import s3_service

MIB = 1024 * 1024


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def _task():
    return cs.create_conversion_task(s3_key="b/vmtest.qcow2", image_name="vmtest")


def test_progress_moves_before_large_thresholds():
    """Sur 8,6 Go, le message doit évoluer bien avant 575 Mo (ancien palier de 2 %)."""
    task, clock = _task(), _Clock()
    try:
        progress = cs._TransferProgress(task.task_id, 5, 35, "Téléchargement", clock=clock)
        total = 8631 * MIB
        progress(8 * MIB, total)
        assert task.message.startswith("Téléchargement : 8 Mo / 8631 Mo (0 %)")
        clock.now = 4
        progress(40 * MIB, total)
        assert "40 Mo / 8631 Mo" in task.message
        assert "10.0 Mo/s" in task.message and "reste ~" in task.message
        assert task.progress == 5
    finally:
        cs._tasks.pop(task.task_id, None)


def test_progress_is_throttled_but_final_update_always_sent():
    task, clock = _task(), _Clock()
    try:
        progress = cs._TransferProgress(task.task_id, 5, 35, "Téléchargement", clock=clock)
        progress(1 * MIB, 100 * MIB)
        clock.now = 0.5
        progress(50 * MIB, 100 * MIB)          # < 1 s : ignoré
        assert "1 Mo / 100 Mo" in task.message
        progress(100 * MIB, 100 * MIB)         # fin : toujours publié
        assert task.progress == 35
        assert "100 Mo / 100 Mo (100 %)" in task.message and "reste" not in task.message
    finally:
        cs._tasks.pop(task.task_id, None)


def test_fmt_eta():
    assert cs._fmt_eta(5) == "5 s"
    assert cs._fmt_eta(125) == "2 min 05 s"
    assert cs._fmt_eta(4200) == "1 h 10 min"


def test_download_callback_is_thread_safe(monkeypatch, dummy_s3):
    """Le cumul d'octets reçus depuis plusieurs threads boto3 doit être exact."""
    seen = []

    class FakeClient:
        def download_file(self, Bucket, Key, Filename, Callback):
            threads = [threading.Thread(target=lambda: [Callback(1) for _ in range(5000)]) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

    monkeypatch.setattr(s3_service, "_get_s3_client", lambda creds=None: FakeClient())
    s3_service.download_from_s3("k.qcow2", "/dev/null", lambda done, total: seen.append(done), total_size=40000)
    assert max(seen) == 40000
