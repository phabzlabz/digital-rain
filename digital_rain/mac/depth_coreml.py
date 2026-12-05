"""Depth estimation through Core ML (macOS only): Apple's Depth Anything V2 Small, in process.

The model is a folder: DepthAnythingV2SmallF16.mlmodelc (compiled at build time, see
tools/build/build_mac.sh) or the .mlpackage next to it (compiled on first use, and the compiled copy
is kept in surfaces.cache_dir() for the next launches). Loading takes several seconds the first
time (the Neural Engine compiles it), a prediction about 25 ms, so use it from a background
thread only. Everything imports lazily: without pyobjc Core ML or the model, available() is False
and the caller falls back.
"""

import hashlib
import os
import shutil
import threading

import numpy as np

from digital_rain import resources

MODEL_DIRS = ("DepthAnythingV2SmallF16.mlmodelc", "DepthAnythingV2SmallF16.mlpackage")
INPUT_SIZE = (518, 392)  # the model's fixed input, width and height
ENV = "DIGITALRAIN_COREML_MODEL"

_model = None
_load_lock = threading.Lock()  # several views load the model at once


def model_path():
    """The compiled or source model folder, or None."""
    candidates = [os.environ.get(ENV)]
    candidates += [resources.asset_path("models", name) for name in MODEL_DIRS]
    for candidate in candidates:
        if candidate and os.path.isdir(candidate):
            return candidate
    return None


def available():
    """True when Core ML can run here: pyobjc's CoreML and Quartz bindings and the model."""
    if model_path() is None:
        return False
    try:
        import CoreML  # noqa: F401
        from Quartz import CoreVideo  # noqa: F401
    except ImportError:
        return False
    return True


def _package_stamp(path):
    """A short key of a .mlpackage's contents (size and mtime of every file), so an updated model
    is compiled again and an unchanged one is not."""
    parts = []
    for folder, _dirs, names in sorted(os.walk(path)):
        for name in sorted(names):
            info = os.stat(os.path.join(folder, name))
            parts.append("%s|%d|%d" % (name, info.st_size, info.st_mtime_ns))
    return hashlib.sha1("\n".join(parts).encode()).hexdigest()[:12]


def _compiled_cache(path):
    """Where the compiled copy of the .mlpackage `path` is kept, or None without a usable folder."""
    from digital_rain import surfaces

    try:
        return os.path.join(surfaces.cache_dir(), "depth-%s.mlmodelc" % _package_stamp(path))
    except OSError:
        return None


def _open(core_ml, url):
    config = core_ml.MLModelConfiguration.alloc().init()
    config.setComputeUnits_(core_ml.MLComputeUnitsAll)
    return core_ml.MLModel.modelWithContentsOfURL_configuration_error_(url, config, None)


def _compile(core_ml, ns_url, path):
    """The model for a .mlpackage: the compiled copy kept in the cache folder when it loads,
    else compile (about 8 s) and keep the result for the next launch. A missing, unwritable or
    stale cache only costs the compile again."""
    cached = _compiled_cache(path)
    if cached is not None and os.path.isdir(cached):
        model, _error = _open(core_ml, ns_url.fileURLWithPath_(cached))
        if model is not None:
            return model
        shutil.rmtree(cached, ignore_errors=True)  # damaged or from another Core ML: rebuild
    url, error = core_ml.MLModel.compileModelAtURL_error_(ns_url.fileURLWithPath_(path), None)
    if url is None:
        raise OSError("Core ML could not compile the depth model: %s" % error)
    if cached is not None:
        temp = cached + ".tmp"
        try:
            shutil.rmtree(temp, ignore_errors=True)
            os.makedirs(os.path.dirname(cached), exist_ok=True)
            shutil.copytree(url.path(), temp)
            os.replace(temp, cached)
        except OSError:  # read-only or sandboxed folder: run from the temporary compile
            shutil.rmtree(temp, ignore_errors=True)
    model, error = _open(core_ml, url)
    if model is None:
        raise OSError("Core ML could not load the depth model: %s" % error)
    return model


def _load():
    with _load_lock:
        return _load_locked()


def _load_locked():
    global _model
    if _model is not None:
        return _model
    import CoreML
    from Foundation import NSURL

    path = model_path()
    if path.endswith(".mlpackage"):
        _model = _compile(CoreML, NSURL, path)
        return _model
    model, error = _open(CoreML, NSURL.fileURLWithPath_(path))
    if model is None:
        raise OSError("Core ML could not load the depth model: %s" % error)
    _model = model
    return model


def _pixel_buffer(bgra):
    from Quartz import CoreVideo

    height, width = bgra.shape[:2]
    status, buffer = CoreVideo.CVPixelBufferCreate(
        None, width, height, CoreVideo.kCVPixelFormatType_32BGRA, None, None
    )
    if status != 0:
        raise OSError("CVPixelBufferCreate failed: %d" % status)
    CoreVideo.CVPixelBufferLockBaseAddress(buffer, 0)
    try:
        stride = CoreVideo.CVPixelBufferGetBytesPerRow(buffer)
        target = np.frombuffer(
            CoreVideo.CVPixelBufferGetBaseAddress(buffer).as_buffer(stride * height), np.uint8
        ).reshape(height, stride)
        target[:, : width * 4] = bgra.reshape(height, width * 4)
    finally:
        CoreVideo.CVPixelBufferUnlockBaseAddress(buffer, 0)
    return buffer


def predict(rgb):
    """Relative disparity (larger is nearer) of an RGB uint8 picture as float32, at the model's
    own size (INPUT_SIZE, height by width). Raises OSError or ImportError when Core ML fails."""
    import CoreML
    from Quartz import CoreVideo

    from digital_rain import surfaces  # the shared resampler

    width, height = INPUT_SIZE
    small = surfaces.resize(rgb.astype(np.float32), height, width)
    bgra = np.empty((height, width, 4), np.uint8)
    bgra[..., 0] = np.clip(small[..., 2], 0, 255)
    bgra[..., 1] = np.clip(small[..., 1], 0, 255)
    bgra[..., 2] = np.clip(small[..., 0], 0, 255)
    bgra[..., 3] = 255
    model = _load()
    feature = CoreML.MLFeatureValue.featureValueWithPixelBuffer_(_pixel_buffer(bgra))
    provider, error = CoreML.MLDictionaryFeatureProvider.alloc().initWithDictionary_error_(
        {"image": feature}, None
    )
    if provider is None:
        raise OSError("Core ML input failed: %s" % error)
    out, error = model.predictionFromFeatures_error_(provider, None)
    if out is None:
        raise OSError("Core ML prediction failed: %s" % error)
    buffer = out.featureValueForName_("depth").imageBufferValue()
    rows = CoreVideo.CVPixelBufferGetHeight(buffer)
    cols = CoreVideo.CVPixelBufferGetWidth(buffer)
    CoreVideo.CVPixelBufferLockBaseAddress(buffer, 1)
    try:
        stride = CoreVideo.CVPixelBufferGetBytesPerRow(buffer)
        raw = np.frombuffer(
            CoreVideo.CVPixelBufferGetBaseAddress(buffer).as_buffer(stride * rows), np.uint8
        ).reshape(rows, stride)
        depth = raw[:, : cols * 2].copy().view(np.float16).astype(np.float32)
    finally:
        CoreVideo.CVPixelBufferUnlockBaseAddress(buffer, 1)
    return depth
