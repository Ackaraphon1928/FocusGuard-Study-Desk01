# pyright: basic
"""Omni-View (Front + Oblique + Side, Face-Optional, Tummy-Up) Canonical Geometry Engine.

Handles ALL four real-world FocusGuard camera regimes in one unified coordinate system:
1. Front / Oblique WITH Face (yaw in [-65°, +65°], tummy-up desk occlusion -> hips hidden).
2. Side View WITH Face (yaw in [65°, 115°] or [-115°, -65°], lateral profile, 1 or 2 shoulders visible).
3. Body-Pointed WITHOUT Face (camera aimed at body/chest/shoulders/arms -> face cropped off top y<0 or unobservable,
   hips hidden by desk OR partially visible when angled down).
4. Side Body WITHOUT Face (lateral torso/shoulder/arm view with head cropped off top).

Key Mathematical Properties:
- Clavicle-Rooted SO(2) Gravity-Locked 3D Frame B:
    Origin = 3D shoulder midpoint m_sh (or visible near-shoulder in single-shoulder side occlusion).
    +X_B = horizontal anatomical Left, +Y_B = strict Gravity Up, +Z_B = horizontal anatomical Anterior (Forward).
    Continuous across the entire 360° circle [-180°, +180°] with zero front/side mode switch!
- Multi-Anchor Scale s_omni:
    Fuses de-yawed 2D shoulder span, vertical eye-to-mouth height (when face visible), upper-arm length
    (when elbows visible — crucial for side view & face-cropped body views!), and visible torso length.
    Never collapses at 90° side view AND never collapses when the face is missing!
- Strict Visibility Gating:
    Hips (indices 13, 14) are strictly zeroed out unless in-frame and visibility >= 0.65.
    Face (indices 0..6) is explicitly gated by has_face when cropped above frame (y < 0) or visibility < 0.45,
    while keeping a separate soft flag for extrapolated neck direction if MediaPipe provides off-frame hints.
"""
from __future__ import annotations

from dataclasses import dataclass
import numpy as np

# 15 standardized joints mapped from MediaPipe 33-landmark indices:
# 0:nose(0), 1:l_eye(2), 2:r_eye(5), 3:l_ear(7), 4:r_ear(8), 5:m_left(9), 6:m_right(10),
# 7:l_sh(11), 8:r_sh(12), 9:l_elb(13), 10:r_elb(14), 11:l_wri(15), 12:r_wri(16),
# 13:l_hip(23), 14:r_hip(24)
OMNI_MP_INDICES: tuple[int, ...] = (0, 2, 5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 23, 24)
FACE_SLICE = slice(0, 7)
SHOULDER_INDICES = (7, 8)
ELBOW_INDICES = (9, 10)
WRIST_INDICES = (11, 12)
HIP_INDICES = (13, 14)

FEATURE_DIM = 76


@dataclass
class CanonicalCalibration:
    """Pan-servo, user-yaw, chair-position, zoom, and arm-invariant personal neutral baseline."""
    cva_proxy_deg: float
    head_pitch_deg: float
    neck_up_norm: float
    neck_fwd_norm: float
    nose_fwd_norm: float
    shoulder_roll_deg: float
    elbow_fwd_norm: float
    deyawed_body_scale: float
    leveled_y_sh_metric: float
    leveled_y_ao_metric: float
    face_pitch_ratio: float = 0.52
    nose_inc_3d_deg: float = 25.0
    nose_sh_dy_norm: float = 0.50
    m_sh_y_2d: float = 0.20
    nose_y_2d: float = -0.05
    ear_sh_dy_norm: float = 0.50
    sagittal_ear_fwd_norm: float = 0.0
    trunk_pitch_2d_deg: float = 0.0
    head_roll_rad: float = 0.0
    cam_pitch_rad: float = 0.0
    cam_roll_rad: float = 0.0


def rotation_x(theta_rad: float | np.ndarray) -> np.ndarray:
    c, s = np.cos(theta_rad), np.sin(theta_rad)
    z, o = np.zeros_like(c), np.ones_like(c)
    return np.stack([
        np.stack([o, z, z], axis=-1),
        np.stack([z, c, -s], axis=-1),
        np.stack([z, s, c], axis=-1),
    ], axis=-2)


def rotation_y(psi_rad: float | np.ndarray) -> np.ndarray:
    c, s = np.cos(psi_rad), np.sin(psi_rad)
    z, o = np.zeros_like(c), np.ones_like(c)
    return np.stack([
        np.stack([c, z, s], axis=-1),
        np.stack([z, o, z], axis=-1),
        np.stack([-s, z, c], axis=-1),
    ], axis=-2)


def rotation_z(phi_rad: float | np.ndarray) -> np.ndarray:
    c, s = np.cos(phi_rad), np.sin(phi_rad)
    z, o = np.zeros_like(c), np.ones_like(c)
    return np.stack([
        np.stack([c, -s, z], axis=-1),
        np.stack([s, c, z], axis=-1),
        np.stack([z, z, o], axis=-1),
    ], axis=-2)


def mediapipe33_to_omni15(
    landmarks_2d: list[dict[str, float]] | np.ndarray,
    world_landmarks_3d: list[dict[str, float]] | np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
    """Convert a single MediaPipe 33-landmark frame into (pts_2d[15,2], vis_2d[15], pts_3d[15,3])."""
    pts_2d = np.zeros((15, 2), dtype=np.float32)
    vis_2d = np.zeros(15, dtype=np.float32)
    if isinstance(landmarks_2d, np.ndarray):
        pts_2d = landmarks_2d[list(OMNI_MP_INDICES), :2].astype(np.float32)
        vis_2d = landmarks_2d[list(OMNI_MP_INDICES), 2].astype(np.float32) if landmarks_2d.shape[1] > 2 else np.ones(15, dtype=np.float32)
    else:
        for out_i, mp_i in enumerate(OMNI_MP_INDICES):
            if mp_i < len(landmarks_2d):
                pt = landmarks_2d[mp_i]
                x, y = float(pt.get("x", 0.0)), float(pt.get("y", 0.0))
                v = min(float(pt.get("visibility", 0.0)), float(pt.get("presence", 1.0)))
                if np.isfinite(x) and np.isfinite(y) and np.isfinite(v):
                    pts_2d[out_i] = (x, y)
                    # Mark off-screen landmarks as zero visibility for strict region gating
                    in_bounds = (0.0 <= x <= 1.0) and (0.0 <= y <= 1.0)
                    vis_2d[out_i] = max(0.0, min(1.0, v)) if in_bounds else 0.0

    pts_3d = None
    if world_landmarks_3d is not None:
        pts_3d = np.zeros((15, 3), dtype=np.float32)
        if isinstance(world_landmarks_3d, np.ndarray):
            pts_3d = world_landmarks_3d[list(OMNI_MP_INDICES), :3].astype(np.float32)
        else:
            for out_i, mp_i in enumerate(OMNI_MP_INDICES):
                if mp_i < len(world_landmarks_3d):
                    pt = world_landmarks_3d[mp_i]
                    xyz = (float(pt.get("x", 0.0)), float(pt.get("y", 0.0)), float(pt.get("z", 0.0)))
                    if all(np.isfinite(c) for c in xyz):
                        pts_3d[out_i] = xyz
    return pts_2d, vis_2d, pts_3d


def coco17_to_omni15(kpts_17_px: np.ndarray, scores_17: np.ndarray, width: float, height: float) -> tuple[np.ndarray, np.ndarray]:
    """Convert COCO-17 2D pixel keypoints (e.g. from YOLOX-Nano + RTMPose-s) into normalized OMNI-15.

    Allows a small soft top-edge margin [-0.10, 1.05] on shoulders (COCO 5, 6 -> OMNI 7, 8) because
    low desk-mounted cameras often frame shoulders right near y=0 where RTMPose SimCC still localizes accurately.
    Face (0..4) stays strictly inside [0, 1] and hips (11, 12 -> 13, 14) strictly inside [0.01, 0.985]."""
    pts_2d = np.zeros((15, 2), dtype=np.float32)
    vis_2d = np.zeros(15, dtype=np.float32)
    norm_xy = np.stack([kpts_17_px[:, 0] / max(width, 1.0), kpts_17_px[:, 1] / max(height, 1.0)], axis=-1).astype(np.float32)

    in_b = (norm_xy[:, 0] >= 0.0) & (norm_xy[:, 0] <= 1.0) & (norm_xy[:, 1] >= 0.0) & (norm_xy[:, 1] <= 1.0)
    # Soft boundary margin for shoulders (COCO indices 5, 6) so grazing top/side edges doesn't drop a shoulder!
    sh_in_b = (norm_xy[5:7, 0] >= -0.08) & (norm_xy[5:7, 0] <= 1.08) & (norm_xy[5:7, 1] >= -0.10) & (norm_xy[5:7, 1] <= 1.05)
    in_b[5:7] = sh_in_b
    sc = np.where(in_b, np.clip(scores_17, 0.0, 1.0), 0.0).astype(np.float32)

    # Direct COCO-17 mappings: 0..4 -> OMNI 0..4; 5..12 -> OMNI 7..14
    pts_2d[0:5] = norm_xy[0:5]
    vis_2d[0:5] = sc[0:5]
    pts_2d[7:15] = norm_xy[5:13]
    vis_2d[7:15] = sc[5:13]

    # Reconstruct mouth corners (OMNI 5, 6) from rigid eye-nose anthropometry when nose + eyes are visible
    if sc[0] >= 0.45 and (sc[1] >= 0.45 or sc[2] >= 0.45):
        m_eye = 0.5 * (norm_xy[1] + norm_xy[2]) if (sc[1] >= 0.45 and sc[2] >= 0.45) else (norm_xy[1] if sc[1] >= 0.45 else norm_xy[2])
        eye_to_nose = norm_xy[0] - m_eye
        m_mouth = norm_xy[0] + 0.85 * eye_to_nose
        eye_lat = (norm_xy[1] - norm_xy[2]) * 0.38 if (sc[1] >= 0.45 and sc[2] >= 0.45) else np.array([0.015, 0.0], dtype=np.float32)
        pts_2d[5] = m_mouth + eye_lat
        pts_2d[6] = m_mouth - eye_lat
        m_in = (0.0 <= m_mouth[0] <= 1.0) and (0.0 <= m_mouth[1] <= 1.0)
        vis_2d[5] = vis_2d[6] = float(min(sc[0], max(sc[1], sc[2]))) if m_in else 0.0

    return pts_2d, vis_2d


def extract_omni_canonical_features(
    pts_2d: np.ndarray,
    vis_2d: np.ndarray,
    pts_3d_world: np.ndarray | None = None,
    width: float | np.ndarray = 640.0,
    height: float | np.ndarray = 480.0,
    calibration: CanonicalCalibration | None = None,
) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Extract 76 omni-view (0°..115° front/oblique/side, face-optional, tummy-up) canonical features.

    Args:
        pts_2d: (N, 15, 2) normalized [0, 1] image coords for OMNI_MP_INDICES.
        vis_2d: (N, 15) in-frame visibility scores in [0, 1] (0 if out-of-frame/cropped).
        pts_3d_world: optional (N, 15, 3) 3D coords in MediaPipe World space (+x img right, +y down, +z away).
        width, height: frame dimensions.
        calibration: optional CanonicalCalibration.

    Returns:
        features: (N, 76) float32 tensor.
        diagnostics: interpretable ergonomic angles & observability flags.
    """
    pts_2d = np.asarray(pts_2d, dtype=np.float32)
    vis_2d = np.asarray(vis_2d, dtype=np.float32)
    single = pts_2d.ndim == 2
    if single:
        pts_2d = pts_2d[None, :, :]
        vis_2d = vis_2d[None, :]
        if pts_3d_world is not None:
            pts_3d_world = np.asarray(pts_3d_world, dtype=np.float32)[None, :, :]

    n = pts_2d.shape[0]
    aspect = np.asarray(height, dtype=np.float32) / np.maximum(np.asarray(width, dtype=np.float32), 1.0)
    if np.ndim(aspect) == 0:
        aspect = np.full(n, float(aspect), dtype=np.float32)

    # Strictly enforce in-frame bounds on visibility (with soft margin on shoulders 7, 8 near top edge!)
    in_frame = (
        np.isfinite(pts_2d[:, :, 0]) & np.isfinite(pts_2d[:, :, 1])
        & (pts_2d[:, :, 0] >= -0.02) & (pts_2d[:, :, 0] <= 1.02)
        & (pts_2d[:, :, 1] >= -0.02) & (pts_2d[:, :, 1] <= 1.02)
    )
    sh_soft = (
        np.isfinite(pts_2d[:, 7:9, 0]) & np.isfinite(pts_2d[:, 7:9, 1])
        & (pts_2d[:, 7:9, 0] >= -0.08) & (pts_2d[:, 7:9, 0] <= 1.08)
        & (pts_2d[:, 7:9, 1] >= -0.10) & (pts_2d[:, 7:9, 1] <= 1.05)
    )
    in_frame[:, 7:9] = sh_soft
    eff_vis = np.where(in_frame, np.clip(vis_2d, 0.0, 1.0), 0.0).astype(np.float32)

    # Observability masks across body regions
    # Face: nose + at least one eye or ear visible in frame
    has_nose = eff_vis[:, 0] >= 0.45
    has_any_ear = (eff_vis[:, 3] >= 0.45) | (eff_vis[:, 4] >= 0.45)
    has_both_ears = (eff_vis[:, 3] >= 0.45) & (eff_vis[:, 4] >= 0.45)
    has_both_eyes = (eff_vis[:, 1] >= 0.45) & (eff_vis[:, 2] >= 0.45)
    has_mouth = (eff_vis[:, 5] >= 0.45) & (eff_vis[:, 6] >= 0.45)
    has_face = (has_nose & (has_any_ear | has_both_eyes)).astype(np.float32)

    has_l_sh = eff_vis[:, 7] >= 0.45
    has_r_sh = eff_vis[:, 8] >= 0.45
    has_both_sh = (has_l_sh & has_r_sh).astype(np.float32)
    has_any_sh = (has_l_sh | has_r_sh).astype(np.float32)

    has_l_elb = eff_vis[:, 9] >= 0.45
    has_r_elb = eff_vis[:, 10] >= 0.45
    has_any_elb = (has_l_elb | has_r_elb).astype(np.float32)

    # Hips: strictly require high confidence (>= 0.65) AND inside [0.01, 0.985] so desk-occluded hips are 100% zeroed!
    hip_in_strict = (
        (pts_2d[:, 13:15, 1] >= 0.01) & (pts_2d[:, 13:15, 1] <= 0.985)
        & (pts_2d[:, 13:15, 0] >= 0.01) & (pts_2d[:, 13:15, 0] <= 0.99)
        & (vis_2d[:, 13:15] >= 0.65)
    )
    has_l_hip = hip_in_strict[:, 0]
    has_r_hip = hip_in_strict[:, 1]
    has_any_hip = (has_l_hip | has_r_hip).astype(np.float32)

    # 1. Aspect-corrected principal-centered 2D coordinates (+x right, +y down)
    p2 = np.empty_like(pts_2d)
    p2[:, :, 0] = np.clip(pts_2d[:, :, 0], -0.5, 1.5) - 0.5
    p2[:, :, 1] = (np.clip(pts_2d[:, :, 1], -0.5, 1.5) - 0.5) * aspect[:, None]

    # Effective 2D shoulder anchor m_sh_2d (uses midpoint if both shoulders visible, else the visible near-shoulder in side view!)
    l_sh_2d, r_sh_2d = p2[:, 7, :], p2[:, 8, :]
    m_sh_2d = np.where(
        (has_l_sh & has_r_sh)[:, None],
        0.5 * (l_sh_2d + r_sh_2d),
        np.where(has_l_sh[:, None], l_sh_2d, r_sh_2d),
    )
    sh_span_2d = np.where(has_both_sh > 0.5, np.linalg.norm(l_sh_2d - r_sh_2d, axis=-1), 0.0)

    # Upper-arm 2D lengths (crucial scale & posture cue when face is cropped off OR in 90° side view!)
    l_arm_vec_2d = np.where((has_l_sh & has_l_elb)[:, None], p2[:, 9, :] - l_sh_2d, 0.0)
    r_arm_vec_2d = np.where((has_r_sh & has_r_elb)[:, None], p2[:, 10, :] - r_sh_2d, 0.0)
    l_arm_len_2d = np.linalg.norm(l_arm_vec_2d, axis=-1)
    r_arm_len_2d = np.linalg.norm(r_arm_vec_2d, axis=-1)
    max_arm_2d = np.maximum(l_arm_len_2d, r_arm_len_2d)

    # Visible hip 2D vector (ONLY non-zero when genuinely visible, e.g., side profile or body-lowered camera!)
    m_hip_2d = np.where(
        (has_l_hip & has_r_hip)[:, None],
        0.5 * (p2[:, 13, :] + p2[:, 14, :]),
        np.where(has_l_hip[:, None], p2[:, 13, :], np.where(has_r_hip[:, None], p2[:, 14, :], m_sh_2d)),
    )
    torso_vec_2d = np.where(has_any_hip[:, None] > 0.5, m_sh_2d - m_hip_2d, 0.0)  # points from hip to shoulder (-y is up)
    torso_len_2d = np.linalg.norm(torso_vec_2d, axis=-1)

    # 2. Face & Head-Pivot Geometry (gated cleanly by has_face so missing-face body crops never pollute!)
    l_eye_2d, r_eye_2d = p2[:, 1, :], p2[:, 2, :]
    m_eye_2d = np.where(
        has_both_eyes[:, None],
        0.5 * (l_eye_2d + r_eye_2d),
        np.where((eff_vis[:, 1] >= 0.45)[:, None], l_eye_2d, np.where((eff_vis[:, 2] >= 0.45)[:, None], r_eye_2d, p2[:, 0, :])),
    )
    m_mouth_2d = np.where(
        has_mouth[:, None],
        0.5 * (p2[:, 5, :] + p2[:, 6, :]),
        p2[:, 0, :],
    )
    face_h_2d = np.where(has_face > 0.5, np.linalg.norm(m_mouth_2d - m_eye_2d, axis=-1), 0.0)

    # Visible ear / Atlanto-Occipital (AO) 2D anchor (handles single-ear side view seamlessly!)
    vis_ear_2d = np.where(
        has_both_ears[:, None],
        0.5 * (p2[:, 3, :] + p2[:, 4, :]),
        np.where((eff_vis[:, 3] >= 0.45)[:, None], p2[:, 3, :], np.where((eff_vis[:, 4] >= 0.45)[:, None], p2[:, 4, :], m_eye_2d)),
    )

    # Head roll, yaw, pitch from 2D when face is visible (head_roll_2d finalized below with scale-invariant s_omni floor)
    eye_dx = l_eye_2d[:, 0] - r_eye_2d[:, 0]
    eye_dy = l_eye_2d[:, 1] - r_eye_2d[:, 1]
    # In side view or oblique view, nose horizontal offset from visible ear(s) indicates facing direction (+x right vs -x left)!
    nose_ear_dx = p2[:, 0, 0] - vis_ear_2d[:, 0]
    nose_ear_dy = p2[:, 0, 1] - vis_ear_2d[:, 1]

    # 3. 3D Clavicle-Rooted SO(2) Gravity-Locked Canonicalization (0° Front -> 90° Side -> 180° seamlessly!)
    has_3d = np.zeros(n, dtype=np.float32)
    torso_yaw_3d = np.zeros(n, dtype=np.float32)
    cva_3d_deg = np.zeros(n, dtype=np.float32)
    neck_up_3d = np.zeros(n, dtype=np.float32)
    neck_fwd_3d = np.zeros(n, dtype=np.float32)
    nose_fwd_3d = np.zeros(n, dtype=np.float32)
    sh_roll_3d_deg = np.zeros(n, dtype=np.float32)
    l_elb_canon = np.zeros((n, 3), dtype=np.float32)
    r_elb_canon = np.zeros((n, 3), dtype=np.float32)
    l_wri_canon = np.zeros((n, 3), dtype=np.float32)
    r_wri_canon = np.zeros((n, 3), dtype=np.float32)
    trunk_pitch_3d_deg = np.zeros(n, dtype=np.float32)
    trunk_roll_3d_deg = np.zeros(n, dtype=np.float32)
    extrap_neck_pitch_3d = np.zeros(n, dtype=np.float32)
    canon_nose_3d = np.zeros((n, 3), dtype=np.float32)
    canon_ear_3d = np.zeros((n, 3), dtype=np.float32)

    if pts_3d_world is not None:
        w3 = np.asarray(pts_3d_world, dtype=np.float32)
        valid_3d = np.isfinite(w3[:, 7:9, :]).all(axis=(1, 2)) & (np.linalg.norm(w3[:, 7, :] - w3[:, 8, :], axis=-1) > 0.05)
        has_3d = (valid_3d & (has_any_sh > 0.5)).astype(np.float32)

        if calibration is not None and (abs(calibration.cam_pitch_rad) > 1e-5 or abs(calibration.cam_roll_rad) > 1e-5):
            r_lvl = rotation_x(-calibration.cam_pitch_rad) @ rotation_z(-calibration.cam_roll_rad)
            w3 = np.einsum("ij,njk->nik", r_lvl.astype(np.float32), w3)

        # MediaPipe World (+x right/subj-left, +y down, +z away) -> Anatomical (+x subj-left, +y UP, +z FWD toward cam)
        anat = np.stack([w3[:, :, 0], -w3[:, :, 1], -w3[:, :, 2]], axis=-1)

        l_sh_3, r_sh_3 = anat[:, 7, :], anat[:, 8, :]
        m_sh_3 = 0.5 * (l_sh_3 + r_sh_3)  # Clavicle midpoint (cancels hip origin 100%!)
        sh_vec = l_sh_3 - r_sh_3
        w_s = np.maximum(np.linalg.norm(sh_vec, axis=-1, keepdims=True), 0.10)

        rel_3 = (anat - m_sh_3[:, None, :]) / w_s[:, None, :]

        # SO(2) Gravity-Locked Canonical Basis (works at 0° front, 45° oblique, AND +-90° side view!)
        s_horiz = sh_vec.copy()
        s_horiz[:, 1] = 0.0
        s_horiz_norm = np.linalg.norm(s_horiz, axis=-1, keepdims=True)
        deg = s_horiz_norm[:, 0] < 1e-4
        s_horiz[deg] = np.array([1.0, 0.0, 0.0], dtype=np.float32)
        e_x = s_horiz / np.maximum(s_horiz_norm, 1e-4)  # Subject Left
        e_y = np.broadcast_to(np.array([0.0, 1.0, 0.0], dtype=np.float32), e_x.shape).copy()  # Strict Gravity Up
        e_z = np.cross(e_x, e_y)  # Subject Forward (continuous over [-180°, +180°]!)

        torso_yaw_3d = np.arctan2(-e_x[:, 2], e_x[:, 0]) * has_3d

        c_x = np.einsum("njc,nc->nj", rel_3, e_x)
        c_y = np.einsum("njc,nc->nj", rel_3, e_y)
        c_z = np.einsum("njc,nc->nj", rel_3, e_z)
        c_all = np.stack([c_x, c_y, c_z], axis=-1) * has_3d[:, None, None]

        # Canonical head/neck features:
        # Even when face is cropped out of 2D frame (has_face==0), MediaPipe's 3D GHUM prior extrapolates neck/ear direction
        # from upper-chest/trapezius contour! Keep gated primary (has_face) AND separate extrapolated neck pitch!
        c_m_ear = np.where(
            has_both_ears[:, None],
            0.5 * (c_all[:, 3, :] + c_all[:, 4, :]),
            np.where((eff_vis[:, 3] >= 0.45)[:, None], c_all[:, 3, :], np.where((eff_vis[:, 4] >= 0.45)[:, None], c_all[:, 4, :], 0.5 * (c_all[:, 3, :] + c_all[:, 4, :]))),
        )
        c_nose = c_all[:, 0, :]
        extrap_neck_pitch_3d = np.degrees(np.arctan2(c_m_ear[:, 2], np.maximum(c_m_ear[:, 1], 0.05))) * has_3d

        canon_nose_3d = c_nose * has_face[:, None]
        canon_ear_3d = c_m_ear * has_face[:, None]
        neck_up_3d = c_m_ear[:, 1] * has_3d * has_face
        neck_fwd_3d = c_m_ear[:, 2] * has_3d * has_face
        nose_fwd_3d = c_nose[:, 2] * has_3d * has_face
        cva_3d_deg = np.degrees(np.arctan2(c_m_ear[:, 1], np.maximum(c_m_ear[:, 2], 0.05))) * has_3d * has_face

        sh_roll_3d_deg = np.degrees(np.arctan2(sh_vec[:, 1], np.maximum(s_horiz_norm[:, 0], 1e-3))) * has_3d

        # Strictly zero out 3D elbow/wrist coordinates from canonical feature vector so arm poses never leak!
        l_elb_canon = np.zeros((n, 3), dtype=np.float32)
        r_elb_canon = np.zeros((n, 3), dtype=np.float32)
        l_wri_canon = np.zeros((n, 3), dtype=np.float32)
        r_wri_canon = np.zeros((n, 3), dtype=np.float32)

        # Strictly gated 3D trunk inclination ONLY when at least one hip is genuinely visible in frame (e.g., side view!)
        c_m_hip = 0.5 * (c_all[:, 13, :] + c_all[:, 14, :])
        # Vector from hip to shoulder in canonical B is (-c_m_hip) since shoulder midpoint is origin (0,0,0)!
        trunk_vec_B = -c_m_hip
        trunk_pitch_3d_deg = np.degrees(np.arctan2(trunk_vec_B[:, 2], np.maximum(trunk_vec_B[:, 1], 0.1))) * has_3d * has_any_hip
        trunk_roll_3d_deg = np.degrees(np.arctan2(trunk_vec_B[:, 0], np.maximum(trunk_vec_B[:, 1], 0.1))) * has_3d * has_any_hip

    # 4. Arm-Invariant Multi-Anchor Omni-View 2D Scale s_omni:
    # CRITICAL: NEVER use elbows/wrists (`max_arm_2d`) for scale or posture features! Typing, reaching for a mouse,
    # or raising an arm MUST have 0.000 effect on body scale, torso yaw, or slouch classification!
    scale_from_face = 4.2 * face_h_2d
    scale_from_torso = 0.74 * torso_len_2d
    ref_scale = np.maximum(scale_from_face, scale_from_torso)

    # Only infer 2D side-view foreshortening when BOTH shoulders are visible (so 1 edge-clipped shoulder never fakes 90° SIDE!)
    cos_yaw_2d = np.where(
        (has_both_sh > 0.5) & (ref_scale > 1e-3),
        np.clip(sh_span_2d / np.maximum(ref_scale, 1e-3), 0.0, 1.0),
        1.0,
    )
    yaw_sign_2d = np.where(np.abs(nose_ear_dx) > 1e-4, np.sign(nose_ear_dx), 1.0)
    est_torso_yaw = np.where(has_3d > 0.5, torso_yaw_3d, yaw_sign_2d * np.arccos(cos_yaw_2d))
    is_side_view = (np.abs(np.sin(est_torso_yaw)) >= 0.72).astype(np.float32)  # |yaw| >= ~46°-90°

    abs_cos_yaw = np.abs(np.cos(est_torso_yaw))
    deyaw_sh_2d = np.where(
        has_both_sh > 0.5,
        sh_span_2d / np.maximum(abs_cos_yaw, 0.28),
        0.0,
    )
    w_sh_scale = np.clip((abs_cos_yaw - 0.22) / 0.23, 0.0, 1.0) * has_both_sh
    # Fallback scale when shoulders are foreshortened in pure side view uses face/torso (or sh_span_2d if visible)
    fallback_scale = np.where(ref_scale > 1e-3, np.maximum(ref_scale, sh_span_2d), np.where(sh_span_2d > 0.015, sh_span_2d, 0.45))
    s_omni = w_sh_scale * deyaw_sh_2d + (1.0 - w_sh_scale) * fallback_scale
    s_omni = np.maximum(s_omni, 0.015)

    # Scale-invariant & side-view-safe 2D head roll (floor scales with s_omni so zooming never drifts!)
    head_roll_2d = np.where(has_both_eyes, np.arctan2(eye_dy, np.maximum(np.abs(eye_dx), 0.04 * s_omni)), 0.0)

    # Intrinsic facial pitch cross-ratio (100% scale- and distance-invariant!)
    eye_mouth_dy = m_mouth_2d[:, 1] - m_eye_2d[:, 1]
    min_em = np.maximum(0.035 * s_omni, 1e-4)
    has_face_pitch = (has_nose & has_both_eyes & has_mouth & (eye_mouth_dy > min_em)).astype(np.float32)
    face_pitch_ratio = np.where(
        has_face_pitch > 0.5,
        np.clip((p2[:, 0, 1] - m_eye_2d[:, 1]) / np.maximum(eye_mouth_dy, min_em), -0.5, 2.0),
        0.52,
    )
    nose_inc_3d_deg = np.where(
        (has_3d > 0.5) & (has_face > 0.5),
        np.degrees(np.arctan2(canon_nose_3d[:, 2], np.maximum(canon_nose_3d[:, 1], 0.06))),
        0.0,
    ).astype(np.float32)

    # 5. Omni-View 2D Geometric Features (STRICTLY ARM-INVARIANT across Front, Oblique, AND Side views!)
    facing_sign_x = np.sin(est_torso_yaw)
    ear_sh_dy = np.where(has_face > 0.5, (m_sh_2d[:, 1] - vis_ear_2d[:, 1]) / s_omni, 0.0)
    ear_sh_dx = np.where(has_face > 0.5, (vis_ear_2d[:, 0] - m_sh_2d[:, 0]) / s_omni, 0.0)
    nose_sh_dy = np.where(has_face > 0.5, (m_sh_2d[:, 1] - p2[:, 0, 1]) / s_omni, 0.0)
    nose_sh_dx = np.where(has_face > 0.5, (p2[:, 0, 0] - m_sh_2d[:, 0]) / s_omni, 0.0)

    sagittal_ear_fwd_2d = ear_sh_dx * facing_sign_x
    sagittal_nose_fwd_2d = nose_sh_dx * facing_sign_x
    coronal_ear_lat_2d = ear_sh_dx * np.cos(est_torso_yaw)

    torso_up_2d = np.where(has_any_hip > 0.5, -torso_vec_2d[:, 1] / s_omni, 0.0)
    torso_sag_fwd_2d = np.where(has_any_hip > 0.5, (torso_vec_2d[:, 0] / s_omni) * facing_sign_x, 0.0)
    torso_cor_lat_2d = np.where(has_any_hip > 0.5, (torso_vec_2d[:, 0] / s_omni) * np.cos(est_torso_yaw), 0.0)
    side_2d_trunk_pitch_deg = np.where(
        has_any_hip > 0.5,
        np.degrees(np.arctan2(torso_sag_fwd_2d, np.maximum(torso_up_2d, 0.1))),
        0.0,
    )

    # Strictly zero out arm-dependent posture features so typing / raising hands / reaching NEVER biases posture!
    arm_sag_fwd_2d = np.zeros(n, dtype=np.float32)
    arm_asym_y_2d = np.zeros(n, dtype=np.float32)

    front_oblique_weight = np.clip(abs_cos_yaw / 0.35, 0.0, 1.0) * has_both_sh
    sh_dy_2d = l_sh_2d[:, 1] - r_sh_2d[:, 1]
    sh_roll_2d_deg = np.degrees(np.arctan2(-sh_dy_2d, np.maximum(s_omni, 1e-3))) * front_oblique_weight

    leveled_y_sh_metric = m_sh_2d[:, 1] / s_omni
    leveled_y_ao_metric = np.where(has_face > 0.5, vis_ear_2d[:, 1] / s_omni, leveled_y_sh_metric - 0.35)

    head_pitch_deg_2d = np.where(
        has_face > 0.5,
        np.degrees(np.arctan2(nose_ear_dy, np.maximum(0.22 * s_omni, 1e-3))),
        0.0,
    )

    best_cva_deg = np.where(
        (has_3d > 0.5) & (has_face > 0.5),
        cva_3d_deg,
        np.where(
            has_face > 0.5,
            np.degrees(np.arctan2(ear_sh_dy, np.maximum(np.where(is_side_view > 0.5, sagittal_ear_fwd_2d, 0.35), 0.08))),
            90.0 - extrap_neck_pitch_3d,
        ),
    )
    best_sh_roll_deg = np.where(has_3d > 0.5, sh_roll_3d_deg, sh_roll_2d_deg)
    best_elb_fwd = np.zeros(n, dtype=np.float32)

    # 6. Personal Calibration Residuals (10 deltas + 1 mask = 11d) — 100% ARM-INVARIANT AND CHAIR-POSITION-INVARIANT!
    # Every delta compares scale-normalized intrinsic body ratios/angles (NEVER raw screen Y or chair distance scale),
    # so rolling your chair closer/farther, shifting left/right, or tilting camera NEVER breaks calibration!
    cal_mask = np.zeros((n, 1), dtype=np.float32)
    cal_deltas = np.zeros((n, 10), dtype=np.float32)
    cal_face_pitch_delta = np.zeros(n, dtype=np.float32)
    if calibration is not None:
        cal_mask[:] = 1.0
        cal_deltas[:, 0] = np.where(has_face > 0.5, (best_cva_deg - calibration.cva_proxy_deg) / 25.0, 0.0)
        # Universal 2D nose-ear head pitch delta (works identically on BOTH RTMPose COCO-17 AND MediaPipe 33-kpt!)
        cal_deltas[:, 1] = np.where(has_face > 0.5, (head_pitch_deg_2d - calibration.head_pitch_deg) / 25.0, 0.0)
        cal_deltas[:, 2] = np.where(has_face > 0.5, (nose_sh_dy - calibration.nose_sh_dy_norm) * 3.0, 0.0)
        cal_deltas[:, 3] = np.where((has_3d > 0.5) & (has_face > 0.5), (nose_inc_3d_deg - calibration.nose_inc_3d_deg) / 25.0, 0.0)
        cal_deltas[:, 4] = np.where((has_3d > 0.5) & (has_face > 0.5), (neck_fwd_3d - calibration.neck_fwd_norm) * 2.5, 0.0)
        cal_deltas[:, 5] = (best_sh_roll_deg - calibration.shoulder_roll_deg) / 20.0
        cal_deltas[:, 6] = np.where(has_face > 0.5, (ear_sh_dy - calibration.ear_sh_dy_norm) * 3.0, 0.0)
        cal_deltas[:, 7] = np.where(has_face > 0.5, (sagittal_ear_fwd_2d - calibration.sagittal_ear_fwd_norm) * 3.0, 0.0)
        cal_deltas[:, 8] = np.where(has_any_hip > 0.5, (side_2d_trunk_pitch_deg - calibration.trunk_pitch_2d_deg) / 25.0, 0.0)
        cal_deltas[:, 9] = np.where(has_face > 0.5, (head_roll_2d - calibration.head_roll_rad) * 3.0, 0.0)
        cal_face_pitch_delta = np.where(has_face_pitch > 0.5, (face_pitch_ratio - calibration.face_pitch_ratio) * 4.0, 0.0)

    eye_nose_dy_norm = np.where(has_face > 0.5, (p2[:, 0, 1] - m_eye_2d[:, 1]) / s_omni, 0.0)

    # Normalized 2D shoulder-centered coordinates for [nose, m_eye, vis_ear, l_sh, r_sh] (elbows/wrists strictly zeroed!)
    zeros_2 = np.zeros((n, 2), dtype=np.float32)
    kp_pts = np.stack([
        ((p2[:, 0, :] - m_sh_2d) / s_omni[:, None]) * has_face[:, None],
        ((m_eye_2d - m_sh_2d) / s_omni[:, None]) * has_face[:, None],
        ((vis_ear_2d - m_sh_2d) / s_omni[:, None]) * has_face[:, None],
        ((l_sh_2d - m_sh_2d) / s_omni[:, None]) * has_l_sh[:, None],
        ((r_sh_2d - m_sh_2d) / s_omni[:, None]) * has_r_sh[:, None],
        zeros_2,
        zeros_2,
        zeros_2,
        zeros_2,
    ], axis=1)
    kp_2d_flat = kp_pts.reshape(n, 18).astype(np.float32)

    # Observability mask block (8d; slot 3 = has_any_sh instead of arm visibility for strict arm invariance!)
    obs_flags = np.stack([
        has_face,
        has_both_ears.astype(np.float32),
        has_both_sh,
        has_any_sh,
        has_any_hip,
        has_3d,
        is_side_view,
        front_oblique_weight,
    ], axis=-1).astype(np.float32)

    # Omni-view 2D invariants block (16d — slot 15 carries universal nose-ear head_pitch_deg_2d / 45.0!)
    inv_2d = np.stack([
        ear_sh_dy,
        nose_sh_dy,
        sagittal_ear_fwd_2d,
        sagittal_nose_fwd_2d,
        coronal_ear_lat_2d,
        (face_pitch_ratio - 0.52) * has_face_pitch * 3.0,
        head_roll_2d,
        np.sin(est_torso_yaw),
        np.cos(est_torso_yaw),
        sh_roll_2d_deg / 30.0,
        sh_span_2d / s_omni,
        torso_up_2d,
        torso_sag_fwd_2d,
        torso_cor_lat_2d,
        side_2d_trunk_pitch_deg / 45.0,
        head_pitch_deg_2d / 45.0,
    ], axis=-1).astype(np.float32)

    # Canonical 3D + scale-invariant facial pitch block (23d: strictly position-invariant & arm-invariant!)
    inv_3d = np.concatenate([
        np.stack([
            cva_3d_deg / 90.0,
            neck_up_3d,
            neck_fwd_3d,
            nose_inc_3d_deg / 60.0,
            sh_roll_3d_deg / 30.0,
            extrap_neck_pitch_3d / 60.0,
            trunk_pitch_3d_deg / 45.0,
            trunk_roll_3d_deg / 30.0,
            eye_nose_dy_norm,        # Position-invariant 2D eye->nose vertical drop (works on RTMPose & MediaPipe!)
            cal_face_pitch_delta,    # Position-invariant calibrated mouth/eye/nose pitch delta (MediaPipe bonus!)
            arm_sag_fwd_2d,
        ], axis=-1),
        canon_nose_3d,   # 3d
        canon_ear_3d,    # 3d
        l_elb_canon,     # 3d
        r_elb_canon,     # 3d
    ], axis=-1).astype(np.float32)

    # Total = 18 + 8 + 16 + 23 + 1 + 10 = 76 features!
    features = np.concatenate([kp_2d_flat, obs_flags, inv_2d, inv_3d, cal_mask, cal_deltas], axis=-1).astype(np.float32)
    assert features.shape[1] == FEATURE_DIM, f"Expected {FEATURE_DIM}, got {features.shape[1]}"

    diagnostics = {
        "has_face": has_face,
        "has_hips": has_any_hip,
        "is_side_view": is_side_view,
        "torso_yaw_deg": np.degrees(est_torso_yaw),
        "cva_proxy_deg": best_cva_deg,
        "head_pitch_deg": head_pitch_deg_2d,
        "face_pitch_ratio": face_pitch_ratio,
        "nose_inc_3d_deg": nose_inc_3d_deg,
        "nose_sh_dy_norm": nose_sh_dy,
        "ear_sh_dy_norm": ear_sh_dy,
        "sagittal_ear_fwd_norm": sagittal_ear_fwd_2d,
        "trunk_pitch_2d_deg": side_2d_trunk_pitch_deg,
        "head_roll_rad": head_roll_2d,
        "m_sh_y_2d": m_sh_2d[:, 1],
        "nose_y_2d": p2[:, 0, 1],
        "shoulder_roll_deg": best_sh_roll_deg,
        "elbow_fwd_norm": best_elb_fwd,
        "neck_up_norm": np.where((has_3d > 0.5) & (has_face > 0.5), neck_up_3d, ear_sh_dy),
        "neck_fwd_norm": neck_fwd_3d,
        "nose_fwd_norm": nose_fwd_3d,
        "deyawed_scale": s_omni,
        "leveled_y_sh_metric": leveled_y_sh_metric,
        "leveled_y_ao_metric": leveled_y_ao_metric,
    }
    if single:
        return features[0], {k: v[0] for k, v in diagnostics.items()}
    return features, diagnostics


def fit_canonical_calibration(
    pts_2d: np.ndarray,
    vis_2d: np.ndarray,
    pts_3d_world: np.ndarray | None = None,
    width: float = 640.0,
    height: float = 480.0,
) -> CanonicalCalibration:
    """Fit a view-, arm-, and chair-position-invariant neutral baseline from >=1 upright frame(s)."""
    _, diag = extract_omni_canonical_features(pts_2d, vis_2d, pts_3d_world, width=width, height=height)
    if np.ndim(diag["cva_proxy_deg"]) == 0:
        diag = {k: np.array([v], dtype=np.float32) for k, v in diag.items()}
    return CanonicalCalibration(
        cva_proxy_deg=float(np.median(diag["cva_proxy_deg"])),
        head_pitch_deg=float(np.median(diag["head_pitch_deg"])),
        neck_up_norm=float(np.median(diag["neck_up_norm"])),
        neck_fwd_norm=float(np.median(diag["neck_fwd_norm"])),
        nose_fwd_norm=float(np.median(diag["nose_fwd_norm"])),
        shoulder_roll_deg=float(np.median(diag["shoulder_roll_deg"])),
        elbow_fwd_norm=float(np.median(diag["elbow_fwd_norm"])),
        deyawed_body_scale=float(np.median(diag["deyawed_scale"])),
        leveled_y_sh_metric=float(np.median(diag["leveled_y_sh_metric"])),
        leveled_y_ao_metric=float(np.median(diag["leveled_y_ao_metric"])),
        face_pitch_ratio=float(np.median(diag["face_pitch_ratio"])),
        nose_inc_3d_deg=float(np.median(diag["nose_inc_3d_deg"])),
        nose_sh_dy_norm=float(np.median(diag["nose_sh_dy_norm"])),
        m_sh_y_2d=float(np.median(diag["m_sh_y_2d"])),
        nose_y_2d=float(np.median(diag["nose_y_2d"])),
        ear_sh_dy_norm=float(np.median(diag["ear_sh_dy_norm"])),
        sagittal_ear_fwd_norm=float(np.median(diag["sagittal_ear_fwd_norm"])),
        trunk_pitch_2d_deg=float(np.median(diag["trunk_pitch_2d_deg"])),
        head_roll_rad=float(np.median(diag["head_roll_rad"])),
    )
