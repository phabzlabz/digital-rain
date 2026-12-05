"""The caches that keep a picture from being decoded, analysed or compiled twice."""
# ruff: noqa: N802, N803, N815, E501

import sys
import types

import numpy as np
import pytest

from digital_rain import image_layer as il
from digital_rain import surfaces
from digital_rain.mac import depth_coreml


def test_onnx_session_is_built_once(monkeypatch):
    built = []

    class Session:
        def get_inputs(self):
            return [types.SimpleNamespace(name="x")]

        def run(self, _names, _feed):
            return [np.zeros((1, 518, 518), np.float32)]

    fake = types.ModuleType("onnxruntime")
    fake.SessionOptions = types.SimpleNamespace
    fake.InferenceSession = lambda model, *a, **k: built.append(model) or Session()
    monkeypatch.setitem(sys.modules, "onnxruntime", fake)
    monkeypatch.setattr(surfaces, "_session", None)
    rgb = np.zeros((90, 160, 3), np.uint8)
    surfaces.estimate_disparity(rgb, "m.onnx")
    surfaces.estimate_disparity(rgb, "m.onnx")
    assert built == ["m.onnx"]
    surfaces.estimate_disparity(rgb, "other.onnx")
    assert built == ["m.onnx", "other.onnx"]


def test_lookup_detects_once_per_picture(tmp_path, monkeypatch):
    monkeypatch.setenv(surfaces.CACHE_ENV, str(tmp_path / "cache"))
    picture = tmp_path / "a.png"
    picture.write_bytes(b"x")
    surfaces._store(str(picture), np.linspace(0, 1, 64 * 36, dtype=np.float32).reshape(36, 64))
    surfaces._lookups.clear()
    calls = []
    monkeypatch.setattr(surfaces, "detect_stable", lambda d: calls.append(1) or "found")
    assert surfaces.lookup(str(picture)) == "found"
    assert surfaces.lookup(str(picture)) == "found"
    assert len(calls) == 1
    picture.write_bytes(b"changed!")  # an edited picture is detected again (and has no map)
    assert surfaces.lookup(str(picture)) is None


def test_old_compressed_maps_still_load(tmp_path, monkeypatch):
    monkeypatch.setenv(surfaces.CACHE_ENV, str(tmp_path))
    picture = tmp_path / "a.png"
    picture.write_bytes(b"x")
    disparity = np.full((9, 16), 0.5, np.float16)
    np.savez_compressed(surfaces.cache_path(str(picture)), disparity=disparity)
    assert surfaces._load_cached(str(picture)).shape == (9, 16)
    surfaces._store(str(picture), disparity)
    assert surfaces._load_cached(str(picture)).shape == (9, 16)


def test_a_picture_is_decoded_once_for_every_size(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        il, "load_rgb", lambda path, size: calls.append(size) or np.zeros((200, 300, 3), np.uint8)
    )
    il._decoded.clear()
    picture = tmp_path / "a.png"
    picture.write_bytes(b"x")
    big = il.load_rgb_shared(str(picture), 4096)
    small = il.load_rgb_shared(str(picture), 100)
    assert calls == [4096]
    assert big.shape[:2] == (200, 300) and max(small.shape[:2]) == 100


def test_worker_runs_jobs_in_order_on_one_thread():
    worker = il._Worker()
    futures = [
        worker.submit(lambda n: (n, __import__("threading").get_ident()), n) for n in range(3)
    ]
    results = [f.result(5) for f in futures]
    assert [r[0] for r in results] == [0, 1, 2]
    assert len({r[1] for r in results}) == 1
    bad = worker.submit(lambda: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        bad.result(5)
    assert worker.submit(lambda: "alive").result(5) == "alive"
    worker.stop()


def _fake_coreml(monkeypatch, compiled_dir, loads):
    class URL:
        def __init__(self, path):
            self._path = str(path)

        def path(self):
            return self._path

    class NSURL:
        fileURLWithPath_ = staticmethod(URL)

    compiles = []

    class MLModel:
        @staticmethod
        def compileModelAtURL_error_(url, _e):
            compiles.append(url.path())
            (compiled_dir / "w.bin").write_bytes(b"w")
            return URL(compiled_dir), None

        @staticmethod
        def modelWithContentsOfURL_configuration_error_(url, _c, _e):
            loads.append(url.path())
            return "model", None

    class Config:
        @staticmethod
        def alloc():
            return types.SimpleNamespace(
                init=lambda: types.SimpleNamespace(setComputeUnits_=lambda u: None)
            )

    core = types.SimpleNamespace(MLModel=MLModel, MLModelConfiguration=Config, MLComputeUnitsAll=0)
    return core, NSURL, compiles


def test_core_ml_compiles_once_and_keeps_the_result(tmp_path, monkeypatch):
    monkeypatch.setenv(surfaces.CACHE_ENV, str(tmp_path / "cache"))
    package = tmp_path / "m.mlpackage"
    package.mkdir()
    (package / "Manifest.json").write_text("{}")
    compiled = tmp_path / "tmpcompile"
    compiled.mkdir()
    loads = []
    core, ns, compiles = _fake_coreml(monkeypatch, compiled, loads)
    assert depth_coreml._compile(core, ns, str(package)) == "model"
    assert len(compiles) == 1
    kept = depth_coreml._compiled_cache(str(package))
    assert (tmp_path / "cache").exists() and kept in loads[-1] or loads[-1] == str(compiled)
    # next launch: loaded from the cache, no compile
    assert depth_coreml._compile(core, ns, str(package)) == "model"
    assert len(compiles) == 1
    assert loads[-1] == kept
    # the model changed: stale cache is not used
    (package / "Manifest.json").write_text('{"v": 2}')
    depth_coreml._compile(core, ns, str(package))
    assert len(compiles) == 2
