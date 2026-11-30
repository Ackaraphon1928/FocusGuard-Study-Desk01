"""Construct configured posture models without opening the camera."""
from __future__ import annotations

from .contract import PostureModel
from .mediapipe_model import MediaPipeInference, MediaPipePostureModel, PoseInference
from .model import ensure_model
from .records import ClassifierLike


def build_posture_model(name: str, *, view: str, delegate: str,
                        inference: PoseInference | None = None,
                        classifier: ClassifierLike | None = None) -> PostureModel:
    """Build the named model, rejecting unknown names before acquiring resources."""
    if name != "mediapipe":
        raise ValueError(f"unknown posture model: {name}")
    if view not in ("front", "side"):
        raise ValueError("view must be front or side")
    owns_inference = inference is None
    if inference is None:
        inference = MediaPipeInference(ensure_model(), delegate)
    try:
        return MediaPipePostureModel(view=view, inference=inference, classifier=classifier)
    except BaseException:
        if owns_inference:
            inference.close()
        raise
