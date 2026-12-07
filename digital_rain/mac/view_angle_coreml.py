"""GeoCalib's perspective-field network through Core ML (macOS only), for view_angle.

The model is GeoCalibFieldsF16.mlmodelc (compiled at build time) or the .mlpackage next to it
(compiled on first use and kept in the cache folder), as for the depth model (depth_coreml, whose
loading code this shares). It takes a picture of any size from 320 to 1600 on each side
(view_angle.input_size) and returns the up field, the latitude field and their confidences.
Use it from a background thread only. Without pyobjc's Core ML or the model, available() is
False and view_angle falls back to onnxruntime, or to no view at all.
"""

import os
import threading

import numpy as np

from digital_rain import resources
from digital_rain.mac import depth_coreml

MODEL_DIRS = ("GeoCalibFieldsF16.mlmodelc", "GeoCalibFieldsF16.mlpackage")
ENV = "DIGITALRAIN_VIEW_COREML_MODEL"
OUTPUTS = ("up_field", "latitude_field", "up_confidence", "latitude_confidence")

_model = None
_load_lock = threading.Lock()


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


def _load():
    global _model
    with _load_lock:
        if _model is not None:
            return _model
        import CoreML
        from Foundation import NSURL

        path = model_path()
        if path is None:
            raise OSError("no view model")
        if path.endswith(".mlpackage"):
            _model = depth_coreml._compile(CoreML, NSURL, path)
            return _model
        model, error = depth_coreml._open(CoreML, NSURL.fileURLWithPath_(path))
        if model is None:
            raise OSError("Core ML could not load the view model: %s" % error)
        _model = model
        return model


def _array(value):
    """An MLMultiArray of float32 as a numpy array of its shape (a copy)."""
    shape = [int(n) for n in value.shape()]
    strides = [int(n) for n in value.strides()]
    count = int(value.count())
    span = sum((n - 1) * s for n, s in zip(shape, strides, strict=True)) + 1
    raw = np.frombuffer(value.dataPointer().as_buffer(span * 4), np.float32, count=span)
    return (
        np.lib.stride_tricks.as_strided(raw, shape=shape, strides=[s * 4 for s in strides]).copy()
        if count
        else np.zeros(shape, np.float32)
    )


def predict(picture):
    """The four fields of a picture prepared by view_angle.prepare (float32 h x w x 3, 0..255):
    up (2, h, w), latitude (h, w) in radians, up and latitude confidence (h, w). Raises OSError or
    ImportError when Core ML fails."""
    import CoreML

    height, width = picture.shape[:2]
    bgra = np.empty((height, width, 4), np.uint8)
    rgb = np.clip(picture + 0.5, 0, 255).astype(np.uint8)
    bgra[..., 0], bgra[..., 1], bgra[..., 2] = rgb[..., 2], rgb[..., 1], rgb[..., 0]
    bgra[..., 3] = 255
    model = _load()
    feature = CoreML.MLFeatureValue.featureValueWithPixelBuffer_(depth_coreml._pixel_buffer(bgra))
    provider, error = CoreML.MLDictionaryFeatureProvider.alloc().initWithDictionary_error_(
        {"image": feature}, None
    )
    if provider is None:
        raise OSError("Core ML input failed: %s" % error)
    out, error = model.predictionFromFeatures_error_(provider, None)
    if out is None:
        raise OSError("Core ML prediction failed: %s" % error)
    up, latitude, up_conf, lat_conf = (
        _array(out.featureValueForName_(name).multiArrayValue()) for name in OUTPUTS
    )
    return up[0], latitude[0, 0], up_conf[0], lat_conf[0]
