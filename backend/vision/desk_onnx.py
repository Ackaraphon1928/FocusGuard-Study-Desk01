"""CPU ONNX session and GeoLifter interface for the adapted desk model."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import importlib
import platform
from typing import Any

import numpy as np
from numpy.typing import NDArray


@dataclass(frozen=True)
class OmniPrediction:
    label: str
    confidence: float
    probs: dict[str, float]
    angles_deg: dict[str, float]
    uncertainty: float
    has_face: bool
    is_side_view: bool
    detail: str
    pts_2d: NDArray[Any] | None = None
    vis_2d: NDArray[Any] | None = None


def _default_ort_threads() -> int:
    """Pi 5 Cortex-A76 runs 1.6x-2.3x faster with 2 intra-op ORT threads than 4 (avoids spin-wait thrashing)."""
    arch = platform.machine().lower()
    return 2 if ("arm" in arch or "aarch64" in arch) else 4


def make_ort_session(onnx_path: str | Path, num_threads: int | None = None):
    ort = importlib.import_module("onnxruntime")
    so = ort.SessionOptions()
    so.intra_op_num_threads = num_threads if num_threads is not None else _default_ort_threads()
    so.inter_op_num_threads = 1
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    # Critical for Raspberry Pi 5 stability: disable ORT busy-spin wait so SSH / Wi-Fi / kernel are never starved!
    so.add_session_config_entry("session.intra_op.allow_spinning", "0")
    so.add_session_config_entry("session.inter_op.allow_spinning", "0")
    return ort.InferenceSession(str(onnx_path), sess_options=so, providers=["CPUExecutionProvider"])


class OmniGeoLifterONNX:
    """ONNX Runtime predictor for `omni_geolifter.onnx`."""

    def __init__(self, onnx_path: str | Path, num_threads: int | None = None) -> None:
        self.sess = make_ort_session(onnx_path, num_threads=num_threads)
        self.in_name = self.sess.get_inputs()[0].name

    def predict(self, features_76: NDArray[Any]) -> tuple[NDArray[Any], NDArray[Any], float]:
        features = np.asarray(features_76, dtype=np.float32)[None, :]
        outputs = self.sess.run(None, {self.in_name: features})
        probs, angles, uncertainty = (np.asarray(output, dtype=np.float32) for output in outputs)
        return probs[0], angles[0], float(uncertainty[0, 0])
