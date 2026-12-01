"""Draw the OMNI-15 upper-body skeleton on the debug preview, as the research live demo does.

Ported from ``live_demo.draw_omni_skeleton`` (prototype_deep_learning_01): coloured joints, face
lines, the clavicle line and a neck axis from the shoulder midpoint through the ears to the nose.
The torso is drawn only when the hips are clearly visible.
"""

from __future__ import annotations

import importlib
from typing import Any

import numpy as np
from numpy.typing import NDArray

from .desk_geometry import OMNI_MP_INDICES

# OMNI-15: 0 nose, 1-2 eyes, 3-4 ears, 5-6 mouth, 7-8 shoulders, 9-10 elbows, 11-12 wrists, 13-14 hips.
_BODY_EDGES = ((7, 8), (7, 9), (9, 11), (8, 10), (10, 12), (7, 13), (8, 14), (13, 14))
_FACE_EDGES = ((1, 2), (1, 3), (2, 4), (0, 1), (0, 2), (5, 6))


def omni_from_landmarks(pose: list[dict[str, float]]) -> tuple[NDArray[np.float32], NDArray[np.float32]]:
    """OMNI-15 points and visibility from a 33-slot preview pose (missing slots are invisible)."""
    points = np.zeros((15, 2), dtype=np.float32)
    visibility = np.zeros(15, dtype=np.float32)
    for omni, index in enumerate(OMNI_MP_INDICES):
        point = pose[index] if index < len(pose) else {}
        if "x" in point and "y" in point:
            points[omni] = (point["x"], point["y"])
            visibility[omni] = min(point.get("visibility", 0.0), point.get("presence", 1.0))
    return points, visibility


def draw_omni_skeleton(
    frame: NDArray[Any], pts_2d: NDArray[Any] | None, vis_2d: NDArray[Any] | None,
    vis_thresh: float = 0.35, hip_thresh: float = 0.65,
) -> None:
    """Draw the skeleton onto ``frame`` (BGR) in place."""
    if pts_2d is None or vis_2d is None:
        return
    cv2 = importlib.import_module("cv2")
    h, w = frame.shape[:2]

    def valid(idx: int) -> bool:
        th = hip_thresh if idx in (13, 14) else vis_thresh
        x, y = float(pts_2d[idx, 0]), float(pts_2d[idx, 1])
        if idx in (7, 8):
            return float(vis_2d[idx]) >= th and -0.08 <= x <= 1.08 and -0.10 <= y <= 1.05
        return float(vis_2d[idx]) >= th and 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0

    def px(idx: int) -> tuple[int, int]:
        cx = min(max(round(float(pts_2d[idx, 0]) * w), 2), w - 3)
        cy = min(max(round(float(pts_2d[idx, 1]) * h), 2), h - 3)
        return (cx, cy)

    for a, b in _BODY_EDGES:
        if valid(a) and valid(b):
            col = (0, 230, 140) if a in (7, 8) and b in (7, 8) else (80, 210, 255)
            cv2.line(frame, px(a), px(b), col, 2, cv2.LINE_AA)
    for a, b in _FACE_EDGES:
        if valid(a) and valid(b):
            cv2.line(frame, px(a), px(b), (255, 220, 90), 1, cv2.LINE_AA)

    sh_anchor: tuple[int, int] | None = None
    if valid(7) and valid(8):
        p7, p8 = px(7), px(8)
        sh_anchor = ((p7[0] + p8[0]) // 2, (p7[1] + p8[1]) // 2)
    elif valid(7):
        sh_anchor = px(7)
    elif valid(8):
        sh_anchor = px(8)
    if sh_anchor is not None:
        ear_anchor: tuple[int, int] | None = None
        if valid(3) and valid(4):
            p3, p4 = px(3), px(4)
            ear_anchor = ((p3[0] + p4[0]) // 2, (p3[1] + p4[1]) // 2)
        elif valid(3):
            ear_anchor = px(3)
        elif valid(4):
            ear_anchor = px(4)
        if ear_anchor is not None:
            cv2.line(frame, sh_anchor, ear_anchor, (255, 110, 255), 2, cv2.LINE_AA)
            if valid(0):
                cv2.line(frame, ear_anchor, px(0), (255, 170, 255), 2, cv2.LINE_AA)
        elif valid(0):
            cv2.line(frame, sh_anchor, px(0), (255, 110, 255), 2, cv2.LINE_AA)
        cv2.circle(frame, sh_anchor, 6, (255, 80, 255), -1, cv2.LINE_AA)
        cv2.circle(frame, sh_anchor, 8, (255, 255, 255), 1, cv2.LINE_AA)

    for idx in range(15):
        if not valid(idx):
            continue
        pt = px(idx)
        if idx <= 6:
            color, radius = (60, 230, 255), 3
        elif idx in (7, 8):
            color, radius = (50, 255, 120), 6
        elif idx in (13, 14):
            color, radius = (255, 160, 60), 5
        else:
            color, radius = (80, 210, 255), 4
        cv2.circle(frame, pt, radius, color, -1, cv2.LINE_AA)
        cv2.circle(frame, pt, radius + 1, (20, 20, 20), 1, cv2.LINE_AA)
