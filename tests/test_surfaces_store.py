"""surfaces._store: concurrent writers of one cache file do not share a temp name."""

import os
import threading

import numpy as np

from digital_rain import surfaces


def test_concurrent_stores_leave_one_intact_file_and_no_temp(tmp_path, monkeypatch):
    monkeypatch.setenv(surfaces.CACHE_ENV, str(tmp_path / "cache"))
    picture = str(tmp_path / "a.jpg")
    open(picture, "wb").close()
    disparity = np.linspace(0, 1, 64, dtype=np.float32).reshape(8, 8)
    errors = []

    def write():
        try:
            for _ in range(5):
                surfaces._store(picture, disparity)
        except PermissionError:  # Windows: another writer holds the target for a moment
            pass
        except Exception as exc:  # the test reports it below
            errors.append(exc)

    threads = [threading.Thread(target=write) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert sorted(f for f in os.listdir(tmp_path / "cache") if ".tmp" in f) == []
    assert surfaces._load_cached(picture).shape == (8, 8)
