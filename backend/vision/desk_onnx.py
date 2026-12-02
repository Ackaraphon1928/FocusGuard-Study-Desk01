"""CPU ONNX session, pure-NumPy KAN, and Pure3D+Mono3D predictor for the desk camera."""

from __future__ import annotations

from dataclasses import dataclass
import importlib
import json
from pathlib import Path
import platform
from typing import Any

import numpy as np
from numpy.typing import NDArray

from . import desk_np as xp
from .desk_pure3d_geometry import Calibration3D, build_mono3d_input, extract_pure3d_features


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
    """Pi 5 Cortex-A76 runs 1.6x-2.3x faster with 2 intra-op ORT threads than 4."""
    arch = platform.machine().lower()
    return 2 if ("arm" in arch or "aarch64" in arch) else 4


def make_ort_session(onnx_path: str | Path, num_threads: int | None = None) -> Any:
    ort = importlib.import_module("onnxruntime")
    so = ort.SessionOptions()
    so.intra_op_num_threads = num_threads if num_threads is not None else _default_ort_threads()
    so.inter_op_num_threads = 1
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    # Disable ORT busy-spin wait so SSH, Wi-Fi, and kernel remain responsive on Pi 5.
    so.add_session_config_entry("session.intra_op.allow_spinning", "0")
    so.add_session_config_entry("session.inter_op.allow_spinning", "0")
    return ort.InferenceSession(str(onnx_path), sess_options=so, providers=["CPUExecutionProvider"])


class OmniGeoLifterONNX:
    """Legacy ONNX Runtime predictor interface."""

    def __init__(self, onnx_path: str | Path, num_threads: int | None = None) -> None:
        self.sess = make_ort_session(onnx_path, num_threads=num_threads)
        self.in_name: str = str(self.sess.get_inputs()[0].name)

    def predict(self, features_76: NDArray[Any]) -> tuple[NDArray[Any], NDArray[Any], float]:
        features = np.asarray(features_76, dtype=np.float32)[None, :]
        outputs = self.sess.run(None, {self.in_name: features})
        probs, angles, uncertainty = (np.asarray(output, dtype=np.float32) for output in outputs)
        return probs[0], angles[0], float(uncertainty[0, 0])


class Pure3DKANNumPy:
    """Pure-NumPy B-Spline KAN predictor for 68d Pure-3D features."""

    def __init__(self, npz_path: str | Path) -> None:
        with np.load(str(npz_path), allow_pickle=False) as d:
            self.mean = np.asarray(d["mean"], dtype=np.float32)
            self.std = np.asarray(d["std"], dtype=np.float32)
            self.k1_grid = np.asarray(d["k1_grid"], dtype=np.float32)
            self.k1_base = np.asarray(d["k1_base"], dtype=np.float32)
            self.k1_spline = np.asarray(d["k1_spline"], dtype=np.float32)
            self.ln_w = np.asarray(d["ln_w"], dtype=np.float32)
            self.ln_b = np.asarray(d["ln_b"], dtype=np.float32)
            self.k2_grid = np.asarray(d["k2_grid"], dtype=np.float32)
            self.k2_base = np.asarray(d["k2_base"], dtype=np.float32)
            self.k2_spline = np.asarray(d["k2_spline"], dtype=np.float32)

    @staticmethod
    def _silu(x: NDArray[Any]) -> NDArray[Any]:
        return np.asarray(x / (1.0 + np.exp(-xp.clip(x, -30.0, 30.0))), dtype=np.float32)

    @staticmethod
    def _kan_layer(
        x: NDArray[Any], grid: NDArray[Any], base_w: NDArray[Any], spline_w: NDArray[Any], order: int = 3
    ) -> NDArray[Any]:
        xc = xp.clip(x, grid[0, order], grid[0, -(order + 1)] - 1e-5)
        xe = xc[:, :, None]
        bases = ((xe >= grid[None, :, :-1]) & (xe < grid[None, :, 1:])).astype(np.float32)
        for k in range(1, order + 1):
            d1 = grid[None, :, k:-1] - grid[None, :, : -(k + 1)]
            d2 = grid[None, :, k + 1 :] - grid[None, :, 1:-k]
            t1 = ((xe - grid[None, :, : -(k + 1)]) / d1) * bases[:, :, :-1]
            t2 = ((grid[None, :, k + 1 :] - xe) / d2) * bases[:, :, 1:]
            bases = t1 + t2
        base_out = Pure3DKANNumPy._silu(x) @ base_w.T
        sp_flat = bases.reshape(x.shape[0], -1)
        sw_flat = spline_w.reshape(spline_w.shape[0], -1)
        return np.asarray(base_out + sp_flat @ sw_flat.T, dtype=np.float32)

    def predict_proba(self, features_68: NDArray[Any]) -> NDArray[Any]:
        single = features_68.ndim == 1
        x = features_68[None, :] if single else features_68
        xn = (x - self.mean) / self.std
        h = self._kan_layer(xn, self.k1_grid, self.k1_base, self.k1_spline)
        mu = h.mean(axis=-1, keepdims=True)
        var = h.var(axis=-1, keepdims=True)
        h_ln = ((h - mu) / np.sqrt(var + 1e-5)) * self.ln_w + self.ln_b
        logits = self._kan_layer(h_ln, self.k2_grid, self.k2_base, self.k2_spline)
        logits = logits - logits.max(axis=-1, keepdims=True)
        exp_l = np.exp(logits)
        probs = np.asarray(exp_l / exp_l.sum(axis=-1, keepdims=True), dtype=np.float32)
        return probs[0] if single else probs


def select_posture_class(probs: NDArray[Any], bad_threshold: float = 0.44) -> tuple[int, float]:
    """Hierarchical GOOD-vs-BAD posture selector aligned with calibrated bad_threshold."""
    p_good = float(probs[0])
    p_bad = 1.0 - p_good
    if p_bad >= bad_threshold:
        bad_cls = 1 + int(probs[1:].argmax())
        scaled_conf = min(0.99, 0.56 + (p_bad - bad_threshold) * 0.78)
        return bad_cls, max(float(probs[bad_cls]), scaled_conf)
    return 0, p_good


class Pure3DHybridPredictor:
    """Zero-LightGBM Hybrid3D predictor: Dual-ONNX (ResSE + GraphTF) + NumPy KAN + Mono3D fallback."""

    def __init__(self, weights_dir: Path, num_threads: int = 1) -> None:
        meta_path = weights_dir / "pure3d_meta.json"
        meta: dict[str, Any] = json.loads(meta_path.read_text(encoding="utf-8"))
        self.complete_pairs = bool(meta.get("complete_pairs", True))

        onnx_files = list(meta.get("onnx_files", ["pure3d_model.onnx", "pure3d_graphtf.onnx"]))
        self._onnx_sessions: list[tuple[Any, str]] = []
        for fn in onnx_files:
            op = weights_dir / str(fn)
            if op.is_file():
                sess = make_ort_session(op, num_threads=num_threads)
                self._onnx_sessions.append((sess, str(sess.get_inputs()[0].name)))

        kan_fn = meta.get("kan_file", "pure3d_kan_numpy.npz")
        kan_path = (weights_dir / str(kan_fn)) if kan_fn else None
        self._kan = Pure3DKANNumPy(kan_path) if (kan_path is not None and kan_path.is_file()) else None

        ens_w: dict[str, float] = meta.get("ensemble_weights", {"onnx": 0.85, "kan": 0.15})
        self._w_onnx = float(ens_w.get("onnx", 0.85))
        self._w_kan = float(ens_w.get("kan", 0.15))

        hyb: dict[str, Any] = meta.get("hybrid", {})
        self.bad_threshold = float(hyb.get("bad_threshold", 0.44))
        self._temperature = float(hyb.get("temperature", 1.0))
        self._logit_bias = np.asarray(hyb.get("logit_bias", [0.0, 0.0, 0.0, 0.0]), dtype=np.float32)

        mono_path = weights_dir / "mono3d_lifter.onnx"
        self._mono_sess: Any | None = make_ort_session(mono_path, num_threads=num_threads) if mono_path.is_file() else None
        self._mono_in_name: str = str(self._mono_sess.get_inputs()[0].name) if self._mono_sess is not None else ""

    def _calibrate(self, probs: NDArray[Any]) -> NDArray[Any]:
        has_bias = bool((np.abs(self._logit_bias) > 1e-6).any())
        if abs(self._temperature - 1.0) <= 1e-4 and not has_bias:
            return probs
        logp = np.log(xp.clip(probs, 1e-7, 1.0)) / max(self._temperature, 1e-3)
        if has_bias:
            logp = logp + self._logit_bias
        logp = logp - float(np.max(logp))
        ep = np.exp(logp)
        return np.asarray(ep / np.sum(ep), dtype=np.float32)

    def predict(
        self,
        points_2d: NDArray[Any],
        visibility: NDArray[Any],
        world: NDArray[Any] | None,
        calibration: Calibration3D | None,
    ) -> tuple[NDArray[Any], NDArray[Any], dict[str, Any]]:
        feats_raw, diag_raw = extract_pure3d_features(
            world, visibility, calibration=calibration, complete_pairs=self.complete_pairs,
        )
        has_3d = bool(float(diag_raw["has_3d"]) > 0.5)
        has_face = bool(float(diag_raw["has_face"]) > 0.5)
        has_hips = bool(float(diag_raw["has_hips"]) > 0.5)

        if has_3d and self._onnx_sessions:
            f68 = feats_raw[None, :].astype(np.float32)
            probs_acc = np.zeros(4, dtype=np.float32)
            ang_acc = np.zeros(4, dtype=np.float32)
            w_sum = 0.0
            w_each = self._w_onnx / len(self._onnx_sessions)
            for sess, in_name in self._onnx_sessions:
                out = sess.run(None, {in_name: f68})
                probs_acc += w_each * np.asarray(out[0], dtype=np.float32)[0]
                ang_acc += (1.0 / len(self._onnx_sessions)) * np.asarray(out[1], dtype=np.float32)[0]
                w_sum += w_each
            if self._kan is not None:
                probs_acc += self._w_kan * self._kan.predict_proba(f68[0])
                w_sum += self._w_kan
            probs = self._calibrate(probs_acc / max(w_sum, 1e-6))
            info = {"has_face": has_face, "has_hips": has_hips, "has_3d": True}
            return probs, ang_acc, info

        if self._mono_sess is not None:
            w_batch = world[None, :, :] if world is not None else None
            m_in = build_mono3d_input(
                points_2d[None, :, :], visibility[None, :], w_batch, complete_pairs=self.complete_pairs,
            )
            out_m = self._mono_sess.run(None, {self._mono_in_name: m_in})
            probs_m = np.asarray(out_m[0], dtype=np.float32)[0]
            ang_m = np.asarray(out_m[1], dtype=np.float32)[0]
            return probs_m, ang_m, {"has_face": has_face, "has_hips": has_hips, "has_3d": False}

        return np.array([0.25, 0.25, 0.25, 0.25], dtype=np.float32), np.zeros(4, dtype=np.float32), {
            "has_face": has_face, "has_hips": has_hips, "has_3d": False,
        }
