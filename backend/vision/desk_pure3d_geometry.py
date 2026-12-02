"""Pure 3D-Space Angle-, Distance-, Position-, and Arm-Invariant Geometry Engine.

ZERO 2D pixel coordinates and ZERO camera-yaw leakage in the 68d primary feature vector:
  1. Clavicle-Rooted SO(2) Gravity-Locked 3D Coordinates & Ergonomic Angles (27d)
  2. Strict SO(3) Camera-Pitch/Roll/Yaw-Invariant 3D Distances, Angles & Dihedrals (22d)
  3. Observability Masks (5d: has_face, has_both_ears, has_both_sh, has_hips, has_3d)
  4. Pure-3D Personal Calibration Mask + Deltas (1 + 13 = 14d)

Also provides `build_mono3d_input` (47d) for the Mono3D 2D-to-3D fallback when 3D world
landmarks are unavailable.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

import numpy as np
from numpy.typing import NDArray

from . import desk_np as xp
from .desk_geometry import rotation_x, rotation_z

PURE3D_FEATURE_DIM = 68
VIS_2D_MIN = 0.40
PAIR_RATIO_SH = (0.80, 9.0)
PAIR_RATIO_EAR = (0.20, 2.60)


@dataclass
class Calibration3D:
    """Pure-3D angle-, distance-, position-, and arm-invariant personal neutral baseline."""

    cva_3d_deg: float
    neck_up_norm: float
    neck_fwd_norm: float
    neck_lat_norm: float
    nose_up_norm: float
    nose_fwd_norm: float
    skull_pitch_deg: float
    skull_roll_deg: float
    sh_roll_deg: float
    trunk_pitch_deg: float
    so3_d_ear_sh: float
    so3_d_nose_sh: float
    so3_cos_head_neck: float
    cam_pitch_rad: float = 0.0
    cam_roll_rad: float = 0.0


def _safe_unit(v: NDArray[Any], fallback: NDArray[Any], eps: float = 1e-5) -> tuple[NDArray[Any], NDArray[Any]]:
    magnitude = xp.norm(v, axis=-1, keepdims=True)
    ok = magnitude[..., 0] > eps
    fb = xp.broadcast_to(fallback.astype(np.float32), v.shape)
    unit = xp.where(ok[..., None], v / np.maximum(magnitude, eps), fb)
    return unit.astype(np.float32), ok


def extract_pure3d_features(
    pts_3d_world: NDArray[Any] | None,
    vis_mask: NDArray[Any],
    calibration: Calibration3D | None = None,
    complete_pairs: bool = True,
) -> tuple[NDArray[Any], dict[str, NDArray[Any]]]:
    """Extract 68d strictly 3D-space posture features invariant to angle, distance, and arms."""
    vis = np.asarray(vis_mask, dtype=np.float32)
    single = vis.ndim == 1
    if single:
        vis = vis[None, :]
        if pts_3d_world is not None:
            pts_3d_world = np.asarray(pts_3d_world, dtype=np.float32)[None, :, :]
    n = vis.shape[0]

    if pts_3d_world is None:
        zeros_f = np.zeros((n, PURE3D_FEATURE_DIM), dtype=np.float32)
        empty_diag: dict[str, NDArray[Any]] = {
            "has_3d": np.zeros(n, dtype=np.float32),
            "has_face": np.zeros(n, dtype=np.float32),
            "has_hips": np.zeros(n, dtype=np.float32),
            "cva_3d_deg": np.zeros(n, dtype=np.float32),
            "neck_up_norm": np.zeros(n, dtype=np.float32),
            "neck_fwd_norm": np.zeros(n, dtype=np.float32),
            "neck_lat_norm": np.zeros(n, dtype=np.float32),
            "nose_up_norm": np.zeros(n, dtype=np.float32),
            "nose_fwd_norm": np.zeros(n, dtype=np.float32),
            "skull_pitch_deg": np.zeros(n, dtype=np.float32),
            "skull_roll_deg": np.zeros(n, dtype=np.float32),
            "sh_roll_deg": np.zeros(n, dtype=np.float32),
            "trunk_pitch_deg": np.zeros(n, dtype=np.float32),
            "so3_d_ear_sh": np.zeros(n, dtype=np.float32),
            "so3_d_nose_sh": np.zeros(n, dtype=np.float32),
            "so3_cos_head_neck": np.zeros(n, dtype=np.float32),
            "sh_completed": np.zeros(n, dtype=np.float32),
            "ear_completed": np.zeros(n, dtype=np.float32),
        }
        if single:
            return zeros_f[0], {k: v[0] for k, v in empty_diag.items()}
        return zeros_f, empty_diag

    w3 = np.asarray(pts_3d_world, dtype=np.float64).copy()
    if calibration is not None and (abs(calibration.cam_pitch_rad) > 1e-5 or abs(calibration.cam_roll_rad) > 1e-5):
        r_lvl = (rotation_x(-calibration.cam_pitch_rad) @ rotation_z(-calibration.cam_roll_rad)).astype(np.float64)
        w3 = np.einsum("ij,nkj->nki", r_lvl, w3)

    # MediaPipe World (+x right, +y down, +z away) -> Anatomical (+x subj-left, +y up, +z fwd)
    anat = xp.stack([w3[:, :, 0], -w3[:, :, 1], -w3[:, :, 2]], axis=-1)

    has_nose = vis[:, 0] >= VIS_2D_MIN
    has_l_eye = vis[:, 1] >= VIS_2D_MIN
    has_r_eye = vis[:, 2] >= VIS_2D_MIN
    has_l_ear = vis[:, 3] >= VIS_2D_MIN
    has_r_ear = vis[:, 4] >= VIS_2D_MIN
    has_l_sh = vis[:, 7] >= VIS_2D_MIN
    has_r_sh = vis[:, 8] >= VIS_2D_MIN

    pts_finite = np.isfinite(anat).all(axis=-1)
    ref_len = 0.5 * (
        xp.norm(anat[:, 0, :] - anat[:, 3, :], axis=-1) + xp.norm(anat[:, 0, :] - anat[:, 4, :], axis=-1)
    )
    ref_ok = has_nose & (has_l_ear | has_r_ear) & np.isfinite(ref_len) & (ref_len > 1e-6)
    safe_ref = xp.where(ref_ok, ref_len, 1.0)

    def _complete(i: int, j: int, has_i: NDArray[Any], has_j: NDArray[Any], lo: float, hi: float, need_ref: bool) -> NDArray[Any]:
        span = xp.norm(anat[:, i, :] - anat[:, j, :], axis=-1)
        ratio = span / safe_ref
        plausible = xp.where(ref_ok, (ratio >= lo) & (ratio <= hi), not need_ref)
        return (has_i ^ has_j) & pts_finite[:, i] & pts_finite[:, j] & (span > 1e-6) & plausible

    if not complete_pairs:
        ref_ok = np.zeros_like(ref_ok)
        pts_finite = np.zeros_like(pts_finite)
    eye_completed = _complete(1, 2, has_l_eye, has_r_eye, 0.03, 3.0, need_ref=False) & has_nose
    ear_completed = _complete(3, 4, has_l_ear, has_r_ear, PAIR_RATIO_EAR[0], PAIR_RATIO_EAR[1], need_ref=True)
    sh_completed = _complete(7, 8, has_l_sh, has_r_sh, PAIR_RATIO_SH[0], PAIR_RATIO_SH[1], need_ref=False)
    has_l_eye, has_r_eye = has_l_eye | eye_completed, has_r_eye | eye_completed
    has_l_ear, has_r_ear = has_l_ear | ear_completed, has_r_ear | ear_completed
    has_l_sh, has_r_sh = has_l_sh | sh_completed, has_r_sh | sh_completed

    has_both_eyes = has_l_eye & has_r_eye
    has_both_ears = has_l_ear & has_r_ear
    has_any_ear = has_l_ear | has_r_ear
    has_face = (has_nose & (has_any_ear | has_both_eyes)).astype(np.float32)

    has_both_sh = (has_l_sh & has_r_sh).astype(np.float32)
    has_any_sh = (has_l_sh | has_r_sh).astype(np.float32)

    has_l_hip = vis[:, 13] >= 0.65
    has_r_hip = vis[:, 14] >= 0.65
    has_any_hip = (has_l_hip | has_r_hip).astype(np.float32)

    l_sh, r_sh = anat[:, 7, :], anat[:, 8, :]
    m_sh = xp.where(
        (has_l_sh & has_r_sh)[:, None],
        0.5 * (l_sh + r_sh),
        xp.where(has_l_sh[:, None], l_sh, r_sh),
    )

    sh_vec = l_sh - r_sh
    sh_span_3d = xp.norm(sh_vec, axis=-1)
    ear_span_3d = xp.norm(anat[:, 3, :] - anat[:, 4, :], axis=-1)
    eye_span_3d = xp.norm(anat[:, 1, :] - anat[:, 2, :], axis=-1)
    nose_ear_3d = 0.5 * (
        xp.norm(anat[:, 0, :] - anat[:, 3, :], axis=-1) + xp.norm(anat[:, 0, :] - anat[:, 4, :], axis=-1)
    )
    skull_scale_raw = xp.where(
        has_both_ears,
        2.35 * ear_span_3d,
        xp.where(has_both_eyes, 6.2 * eye_span_3d, 3.0 * nose_ear_3d),
    )
    valid_sh = np.isfinite(sh_vec).all(axis=-1) & (sh_span_3d > 1e-4) & (has_both_sh > 0.5)
    valid_skull = np.isfinite(skull_scale_raw) & (skull_scale_raw > 1e-4) & (has_face > 0.5)
    scale_3d = xp.where(valid_sh, sh_span_3d, xp.where(valid_skull, skull_scale_raw, 0.35))
    scale_3d = np.maximum(scale_3d, 1e-4).astype(np.float64)
    has_3d = ((valid_sh | (valid_skull & (has_any_sh > 0.5))) & np.isfinite(m_sh).all(axis=-1)).astype(np.float32)

    rel = xp.where(np.isfinite(anat), (anat - m_sh[:, None, :]) / scale_3d[:, None, None], 0.0).astype(np.float64)
    skull_to_sh_ratio = xp.where(valid_sh & valid_skull, skull_scale_raw / np.maximum(sh_span_3d, 1e-4), 1.0).astype(np.float32)

    # Block 1: Clavicle-Rooted SO(2) Gravity-Locked 3D Frame B
    s_horiz = sh_vec.copy()
    s_horiz[:, 1] = 0.0
    e_x, _ = _safe_unit(s_horiz, np.array([1.0, 0.0, 0.0], dtype=np.float32), eps=1e-4)
    e_y = xp.broadcast_to(np.array([0.0, 1.0, 0.0], dtype=np.float32), e_x.shape).copy()
    e_z = np.cross(e_x, e_y).astype(np.float32)

    cx = np.einsum("njc,nc->nj", rel, e_x)
    cy = np.einsum("njc,nc->nj", rel, e_y)
    cz = np.einsum("njc,nc->nj", rel, e_z)
    c_all = xp.stack([cx, cy, cz], axis=-1) * has_3d[:, None, None]

    c_nose = c_all[:, 0, :] * has_face[:, None]
    c_l_eye = c_all[:, 1, :] * (has_face * has_l_eye)[:, None]
    c_r_eye = c_all[:, 2, :] * (has_face * has_r_eye)[:, None]
    c_m_eye = xp.where(
        has_both_eyes[:, None],
        0.5 * (c_l_eye + c_r_eye),
        xp.where(has_l_eye[:, None], c_l_eye, xp.where(has_r_eye[:, None], c_r_eye, c_nose)),
    ) * has_face[:, None]
    c_l_ear = c_all[:, 3, :] * (has_face * has_l_ear)[:, None]
    c_r_ear = c_all[:, 4, :] * (has_face * has_r_ear)[:, None]
    c_m_ear = xp.where(
        has_both_ears[:, None],
        0.5 * (c_l_ear + c_r_ear),
        xp.where(has_l_ear[:, None], c_l_ear, xp.where(has_r_ear[:, None], c_r_ear, c_m_eye)),
    ) * has_face[:, None]
    c_m_hip = xp.where(
        (has_l_hip & has_r_hip)[:, None],
        0.5 * (c_all[:, 13, :] + c_all[:, 14, :]),
        xp.where(has_l_hip[:, None], c_all[:, 13, :], c_all[:, 14, :]),
    ) * has_any_hip[:, None]

    neck_up = c_m_ear[:, 1] * has_3d * has_face
    neck_fwd = c_m_ear[:, 2] * has_3d * has_face
    neck_lat = c_m_ear[:, 0] * has_3d * has_face
    nose_up = c_nose[:, 1] * has_3d * has_face
    nose_fwd = c_nose[:, 2] * has_3d * has_face

    cva_3d_deg = np.degrees(np.arctan2(neck_up, np.maximum(neck_fwd, 0.02))) * has_3d * has_face
    nose_inc_deg = np.degrees(np.arctan2(nose_fwd, np.maximum(nose_up, 0.04))) * has_3d * has_face

    skull_fwd_u, _ = _safe_unit(c_nose - c_m_ear, np.array([0.0, 0.0, 1.0], dtype=np.float32))
    skull_pitch_deg = np.degrees(
        np.arctan2(-skull_fwd_u[:, 1], np.maximum(np.hypot(skull_fwd_u[:, 0], skull_fwd_u[:, 2]), 1e-3))
    ) * has_3d * has_face
    skull_cerv_yaw_deg = np.degrees(np.arctan2(skull_fwd_u[:, 0], skull_fwd_u[:, 2])) * has_3d * has_face

    lat_head_c = xp.where(has_both_ears[:, None], c_l_ear - c_r_ear, c_l_eye - c_r_eye)
    skull_roll_deg = np.degrees(
        np.arctan2(lat_head_c[:, 1], np.maximum(np.hypot(lat_head_c[:, 0], lat_head_c[:, 2]), 1e-3))
    ) * has_3d * (has_both_ears | has_both_eyes)

    sh_vec_norm = rel[:, 7, :] - rel[:, 8, :]
    sh_horiz_norm = sh_vec_norm.copy()
    sh_horiz_norm[:, 1] = 0.0
    sh_roll_deg = np.degrees(np.arctan2(sh_vec_norm[:, 1], np.maximum(xp.norm(sh_horiz_norm, axis=-1), 1e-4))) * has_3d * has_both_sh

    trunk_vec_b = -c_m_hip
    trunk_pitch_deg = np.degrees(np.arctan2(trunk_vec_b[:, 2], np.maximum(trunk_vec_b[:, 1], 0.08))) * has_3d * has_any_hip
    trunk_roll_deg = np.degrees(np.arctan2(trunk_vec_b[:, 0], np.maximum(trunk_vec_b[:, 1], 0.08))) * has_3d * has_any_hip

    b1 = xp.concatenate([
        c_nose,
        c_m_eye,
        c_m_ear,
        c_all[:, 7, :] * has_both_sh[:, None],
        c_all[:, 8, :] * has_both_sh[:, None],
        c_m_hip,
        xp.stack([
            cva_3d_deg / 90.0,
            nose_inc_deg / 60.0,
            skull_pitch_deg / 45.0,
            skull_roll_deg / 30.0,
            skull_cerv_yaw_deg / 60.0,
            sh_roll_deg / 30.0,
            trunk_pitch_deg / 45.0,
            trunk_roll_deg / 30.0,
            skull_to_sh_ratio,
        ], axis=-1),
    ], axis=-1).astype(np.float32)

    # Block 2: Strict SO(3)-Invariant 3D Geometry
    r_nose = rel[:, 0, :] * has_face[:, None]
    r_l_eye = rel[:, 1, :] * (has_face * has_l_eye)[:, None]
    r_r_eye = rel[:, 2, :] * (has_face * has_r_eye)[:, None]
    r_m_eye = xp.where(
        has_both_eyes[:, None], 0.5 * (r_l_eye + r_r_eye),
        xp.where(has_l_eye[:, None], r_l_eye, xp.where(has_r_eye[:, None], r_r_eye, r_nose)),
    ) * has_face[:, None]
    r_l_ear = rel[:, 3, :] * (has_face * has_l_ear)[:, None]
    r_r_ear = rel[:, 4, :] * (has_face * has_r_ear)[:, None]
    r_m_ear = xp.where(
        has_both_ears[:, None], 0.5 * (r_l_ear + r_r_ear),
        xp.where(has_l_ear[:, None], r_l_ear, xp.where(has_r_ear[:, None], r_r_ear, r_m_eye)),
    ) * has_face[:, None]
    r_l_sh = rel[:, 7, :] * has_both_sh[:, None]
    r_r_sh = rel[:, 8, :] * has_both_sh[:, None]
    r_m_hip = xp.where(
        (has_l_hip & has_r_hip)[:, None],
        0.5 * (rel[:, 13, :] + rel[:, 14, :]),
        xp.where(has_l_hip[:, None], rel[:, 13, :], rel[:, 14, :]),
    ) * has_any_hip[:, None]

    def _dist3(a: NDArray[Any], b: NDArray[Any]) -> NDArray[Any]:
        return xp.norm(a - b, axis=-1).astype(np.float32)

    d_ear_sh = _dist3(r_m_ear, np.zeros_like(r_m_ear)) * has_3d * has_face
    d_nose_sh = _dist3(r_nose, np.zeros_like(r_nose)) * has_3d * has_face
    d_eye_sh = _dist3(r_m_eye, np.zeros_like(r_m_eye)) * has_3d * has_face
    d_nose_lsh = _dist3(r_nose, r_l_sh) * has_3d * has_face * has_both_sh
    d_nose_rsh = _dist3(r_nose, r_r_sh) * has_3d * has_face * has_both_sh
    d_ear_lsh = _dist3(r_m_ear, r_l_sh) * has_3d * has_face * has_both_sh
    d_ear_rsh = _dist3(r_m_ear, r_r_sh) * has_3d * has_face * has_both_sh
    d_nose_ear = _dist3(r_nose, r_m_ear) * has_3d * has_face

    sh_u, _ = _safe_unit(r_l_sh - r_r_sh, np.array([1.0, 0.0, 0.0], dtype=np.float32))
    neck_u, _ = _safe_unit(r_m_ear, np.array([0.0, 1.0, 0.0], dtype=np.float32))
    nose_vec_u, _ = _safe_unit(r_nose, np.array([0.0, 1.0, 0.5], dtype=np.float32))
    head_fwd_u, _ = _safe_unit(r_nose - r_m_ear, np.array([0.0, 0.0, 1.0], dtype=np.float32))
    ear_lat_r = xp.where(has_both_ears[:, None], r_l_ear - r_r_ear, r_l_eye - r_r_eye)
    head_lat_u, _ = _safe_unit(ear_lat_r, np.array([1.0, 0.0, 0.0], dtype=np.float32))
    head_up_u, _ = _safe_unit(np.cross(head_fwd_u, head_lat_u), np.array([0.0, 1.0, 0.0], dtype=np.float32))
    trunk_u, _ = _safe_unit(-r_m_hip, np.array([0.0, 1.0, 0.0], dtype=np.float32))

    cos_head_neck = np.einsum("nc,nc->n", head_fwd_u, neck_u) * has_3d * has_face
    cos_headup_neck = np.einsum("nc,nc->n", head_up_u, neck_u) * has_3d * has_face
    cos_head_sh = np.einsum("nc,nc->n", head_fwd_u, sh_u) * has_3d * has_face * has_both_sh
    cos_headlat_sh = np.einsum("nc,nc->n", head_lat_u, sh_u) * has_3d * (has_both_ears | has_both_eyes) * has_both_sh
    cos_neck_sh = np.einsum("nc,nc->n", neck_u, sh_u) * has_3d * has_face * has_both_sh
    cos_nose_sh = np.einsum("nc,nc->n", nose_vec_u, sh_u) * has_3d * has_face * has_both_sh

    tri_neck_pitch_so3 = np.einsum("nc,nc->n", np.cross(sh_u, neck_u), head_fwd_u) * has_3d * has_face * has_both_sh
    tri_skull_pitch_so3 = np.einsum("nc,nc->n", np.cross(head_lat_u, head_fwd_u), neck_u) * has_3d * has_face * (has_both_ears | has_both_eyes)
    tri_lat_bend_so3 = np.einsum("nc,nc->n", np.cross(head_fwd_u, sh_u), neck_u) * has_3d * has_face * has_both_sh

    d_ear_hip = _dist3(r_m_ear, r_m_hip) * has_3d * has_face * has_any_hip
    cos_trunk_neck = np.einsum("nc,nc->n", trunk_u, neck_u) * has_3d * has_face * has_any_hip
    cos_trunk_headup = np.einsum("nc,nc->n", trunk_u, head_up_u) * has_3d * has_face * has_any_hip
    cos_trunk_sh = np.einsum("nc,nc->n", trunk_u, sh_u) * has_3d * has_both_sh * has_any_hip

    b2 = xp.stack([
        d_ear_sh, d_nose_sh, d_eye_sh, d_nose_ear,
        d_nose_lsh, d_nose_rsh, d_nose_lsh - d_nose_rsh, d_ear_lsh - d_ear_rsh,
        d_ear_hip, cos_head_neck, cos_headup_neck, cos_head_sh, cos_headlat_sh,
        cos_neck_sh, cos_nose_sh, tri_neck_pitch_so3, tri_skull_pitch_so3,
        tri_lat_bend_so3, cos_trunk_neck, cos_trunk_headup, cos_trunk_sh,
        (d_nose_sh - d_ear_sh) * has_face,
    ], axis=-1).astype(np.float32)

    b3_obs = xp.stack([
        has_face,
        has_both_ears.astype(np.float32),
        has_both_sh,
        has_any_hip,
        has_3d,
    ], axis=-1).astype(np.float32)

    cal_mask = np.zeros((n, 1), dtype=np.float32)
    cal_deltas = np.zeros((n, 13), dtype=np.float32)
    if calibration is not None:
        cal_mask[:] = 1.0
        cal_deltas[:, 0] = (cva_3d_deg - calibration.cva_3d_deg) / 25.0 * has_face
        cal_deltas[:, 1] = (neck_up - calibration.neck_up_norm) * 3.0 * has_face
        cal_deltas[:, 2] = (neck_fwd - calibration.neck_fwd_norm) * 3.0 * has_face
        cal_deltas[:, 3] = (neck_lat - calibration.neck_lat_norm) * 3.0 * has_face
        cal_deltas[:, 4] = (nose_up - calibration.nose_up_norm) * 3.0 * has_face
        cal_deltas[:, 5] = (nose_fwd - calibration.nose_fwd_norm) * 3.0 * has_face
        cal_deltas[:, 6] = (skull_pitch_deg - calibration.skull_pitch_deg) / 25.0 * has_face
        cal_deltas[:, 7] = (skull_roll_deg - calibration.skull_roll_deg) / 20.0 * has_face
        cal_deltas[:, 8] = (sh_roll_deg - calibration.sh_roll_deg) / 20.0 * has_both_sh
        cal_deltas[:, 9] = (trunk_pitch_deg - calibration.trunk_pitch_deg) / 25.0 * has_any_hip
        cal_deltas[:, 10] = (d_ear_sh - calibration.so3_d_ear_sh) * 3.0 * has_face
        cal_deltas[:, 11] = (d_nose_sh - calibration.so3_d_nose_sh) * 3.0 * has_face
        cal_deltas[:, 12] = (cos_head_neck - calibration.so3_cos_head_neck) * 3.0 * has_face

    features = xp.concatenate([b1, b2, b3_obs, cal_mask, cal_deltas], axis=-1).astype(np.float32)
    diag: dict[str, NDArray[Any]] = {
        "has_3d": has_3d,
        "has_face": has_face,
        "has_hips": has_any_hip,
        "cva_3d_deg": cva_3d_deg,
        "neck_up_norm": neck_up,
        "neck_fwd_norm": neck_fwd,
        "neck_lat_norm": neck_lat,
        "nose_up_norm": nose_up,
        "nose_fwd_norm": nose_fwd,
        "skull_pitch_deg": skull_pitch_deg,
        "skull_roll_deg": skull_roll_deg,
        "sh_roll_deg": sh_roll_deg,
        "trunk_pitch_deg": trunk_pitch_deg,
        "so3_d_ear_sh": d_ear_sh,
        "so3_d_nose_sh": d_nose_sh,
        "so3_cos_head_neck": cos_head_neck,
        "sh_completed": sh_completed.astype(np.float32),
        "ear_completed": ear_completed.astype(np.float32),
    }
    if single:
        return features[0], {k: v[0] for k, v in diag.items()}
    return features, diag


def fit_pure3d_calibration(
    pts_3d_world: NDArray[Any],
    vis_mask: NDArray[Any],
    complete_pairs: bool = True,
) -> Calibration3D:
    """Fit pure-3D neutral upright calibration from one or more frames."""
    _, diag = extract_pure3d_features(pts_3d_world, vis_mask, calibration=None, complete_pairs=complete_pairs)
    if xp.ndim(diag["cva_3d_deg"]) == 0:
        diag = {k: np.array([v], dtype=np.float32) for k, v in diag.items()}
    return Calibration3D(
        cva_3d_deg=float(np.median(diag["cva_3d_deg"])),
        neck_up_norm=float(np.median(diag["neck_up_norm"])),
        neck_fwd_norm=float(np.median(diag["neck_fwd_norm"])),
        neck_lat_norm=float(np.median(diag["neck_lat_norm"])),
        nose_up_norm=float(np.median(diag["nose_up_norm"])),
        nose_fwd_norm=float(np.median(diag["nose_fwd_norm"])),
        skull_pitch_deg=float(np.median(diag["skull_pitch_deg"])),
        skull_roll_deg=float(np.median(diag["skull_roll_deg"])),
        sh_roll_deg=float(np.median(diag["sh_roll_deg"])),
        trunk_pitch_deg=float(np.median(diag["trunk_pitch_deg"])),
        so3_d_ear_sh=float(np.median(diag["so3_d_ear_sh"])),
        so3_d_nose_sh=float(np.median(diag["so3_d_nose_sh"])),
        so3_cos_head_neck=float(np.median(diag["so3_cos_head_neck"])),
    )


def build_mono3d_input(
    pts_2d: NDArray[Any],
    vis_2d: NDArray[Any],
    pts_3d: NDArray[Any] | None = None,
    complete_pairs: bool = True,
) -> NDArray[Any]:
    """Build 47d position- and scale-invariant input for Mono3DViewConsistentLifter."""
    p2 = np.asarray(pts_2d, dtype=np.float32)
    vis = np.asarray(vis_2d, dtype=np.float32)
    n = p2.shape[0]
    has_l_sh = vis[:, 7] >= 0.40
    has_r_sh = vis[:, 8] >= 0.40
    has_both_sh = has_l_sh & has_r_sh
    has_face = (vis[:, 0] >= 0.40) & (
        (vis[:, 3] >= 0.40) | (vis[:, 4] >= 0.40) | ((vis[:, 1] >= 0.40) & (vis[:, 2] >= 0.40))
    )
    has_hip = (vis[:, 13] >= 0.65) | (vis[:, 14] >= 0.65)

    m_sh = xp.where(has_both_sh[:, None], 0.5 * (p2[:, 7] + p2[:, 8]), xp.where(has_l_sh[:, None], p2[:, 7], p2[:, 8]))
    sh_span = xp.where(has_both_sh, xp.norm(p2[:, 7] - p2[:, 8], axis=-1), 0.0)
    eye_span = xp.where((vis[:, 1] >= 0.4) & (vis[:, 2] >= 0.4), xp.norm(p2[:, 1] - p2[:, 2], axis=-1), 0.0)
    ear_span = xp.where((vis[:, 3] >= 0.4) & (vis[:, 4] >= 0.4), xp.norm(p2[:, 3] - p2[:, 4], axis=-1), 0.0)
    vis_ear = xp.where((vis[:, 3] >= 0.4)[:, None], p2[:, 3], p2[:, 4])
    nose_ear = xp.where(has_face, xp.norm(p2[:, 0] - vis_ear, axis=-1), 0.0)
    face_scale = np.maximum(2.5 * ear_span, np.maximum(6.0 * eye_span, 2.8 * nose_ear))
    scale_2d = np.maximum(np.maximum(sh_span, face_scale), 0.02).astype(np.float32)

    sel_idx = [0, 1, 2, 3, 4, 7, 8, 13, 14]
    kp2_rel = ((p2[:, sel_idx, :] - m_sh[:, None, :]) / scale_2d[:, None, None]) * (vis[:, sel_idx] >= 0.40)[:, :, None]
    kp2_rel[:, 7:9, :] *= has_hip[:, None, None]
    kp2_flat = kp2_rel.reshape(n, 18)

    m_eye = 0.5 * (p2[:, 1] + p2[:, 2])
    nose_ear_dy = (p2[:, 0, 1] - vis_ear[:, 1]) / scale_2d
    eye_nose_dy = (p2[:, 0, 1] - m_eye[:, 1]) / scale_2d
    head_roll = xp.where(
        (vis[:, 1] >= 0.4) & (vis[:, 2] >= 0.4),
        np.arctan2(p2[:, 1, 1] - p2[:, 2, 1], np.maximum(np.abs(p2[:, 1, 0] - p2[:, 2, 0]), 0.02 * scale_2d)),
        0.0,
    )
    sh_roll = xp.where(
        has_both_sh,
        np.arctan2(p2[:, 7, 1] - p2[:, 8, 1], np.maximum(np.abs(p2[:, 7, 0] - p2[:, 8, 0]), 0.02 * scale_2d)),
        0.0,
    )
    inv2d_6 = xp.stack([
        nose_ear_dy * has_face,
        eye_nose_dy * has_face,
        head_roll * has_face,
        sh_roll * has_both_sh,
        sh_span / scale_2d,
        face_scale / scale_2d,
    ], axis=-1).astype(np.float32)

    if pts_3d is not None:
        f3d, _ = extract_pure3d_features(pts_3d, vis, calibration=None, complete_pairs=complete_pairs)
        kp3_18 = f3d[:, :18]
        has_3d = f3d[:, 53:54]
    else:
        kp3_18 = np.zeros((n, 18), dtype=np.float32)
        has_3d = np.zeros((n, 1), dtype=np.float32)

    obs_5 = xp.stack([
        has_face.astype(np.float32),
        ((vis[:, 3] >= 0.4) & (vis[:, 4] >= 0.4)).astype(np.float32),
        has_both_sh.astype(np.float32),
        has_hip.astype(np.float32),
        has_3d[:, 0].astype(np.float32),
    ], axis=-1).astype(np.float32)
    return xp.concatenate([kp2_flat, inv2d_6, kp3_18, obs_5], axis=-1).astype(np.float32)


def is_finite_calibration3d(calibration: Calibration3D) -> bool:
    values = (
        calibration.cva_3d_deg, calibration.neck_up_norm, calibration.neck_fwd_norm, calibration.neck_lat_norm,
        calibration.nose_up_norm, calibration.nose_fwd_norm, calibration.skull_pitch_deg, calibration.skull_roll_deg,
        calibration.sh_roll_deg, calibration.trunk_pitch_deg, calibration.so3_d_ear_sh, calibration.so3_d_nose_sh,
        calibration.so3_cos_head_neck, calibration.cam_pitch_rad, calibration.cam_roll_rad,
    )
    return all(math.isfinite(float(v)) for v in values) and calibration.so3_d_ear_sh >= 0.0
