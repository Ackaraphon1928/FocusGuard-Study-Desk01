"""Construct the configured posture model before acquiring the camera."""
from __future__ import annotations

from .contract import PostureModel
from .desk_camera import DeskPostureModel


def build_posture_model(name: str, *, view: str, delegate: str) -> PostureModel:
    if name != "desk_camera":
        raise ValueError(f"unknown posture model: {name}")
    if view not in ("front", "side"):
        raise ValueError("view must be front or side")
    if delegate != "CPU":
        raise ValueError("The adapted desk model uses the CPU delegate.")
    return DeskPostureModel(view)
