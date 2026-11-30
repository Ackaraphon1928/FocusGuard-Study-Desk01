"""Probe every native CPU frame and temporal classifier on local labeled stills.

Unlike frozen-landmark replay, every calibration/target frame is re-inferred and
fed directly to the production classifier, including early tracking failures.
No physical camera is opened, and no frames or landmark arrays are written.
"""
from __future__ import annotations

import argparse
from collections import Counter
import importlib.metadata
import json
import math
from pathlib import Path
import platform
import time

import numpy as np

from backend.vision.model import MODEL_SHA256, ensure_model
from backend.vision.posture import PostureClassifier
from backend.vision.scene import SceneInference
from backend.vision.service import _MediaPipeInference
from evaluation.extract_pc_dataset import calibration_groups, calibration_reference, dataset_images, label_for, sha256


def source_frame(path, raw=False):
    """Load native pixels or approximate the browser JPEG transport in memory."""
    import cv2
    frame = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if frame is None:
        raise ValueError(f"Cannot read source image: {path}")
    if raw:
        return frame
    height, width = frame.shape[:2]
    scale = min(1.0, 640 / width, 480 / height)
    frame = cv2.resize(frame, (max(1, round(width * scale)), max(1, round(height * scale))),
                       interpolation=cv2.INTER_LINEAR)
    success, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
    if not success:
        raise ValueError(f"Cannot encode source image: {path}")
    decoded = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
    if decoded is None:
        raise ValueError(f"Cannot decode source image: {path}")
    return decoded


def _counts():
    return {key: Counter() for key in ("postures", "candidates", "reasons", "detected_people", "subject_reasons")}


def probe(dataset: Path, references_path: Path, model: Path, *, neutral_frames=75, target_frames=45, interval_ms=67,
          only: set[str] | None = None, scene=False, raw=False, include_phone=False):
    paths = dataset_images(dataset, True)
    groups = calibration_groups(paths, dataset)
    phone_paths = set()
    if include_phone:
        if not scene:
            raise ValueError("Phone examples require scene inference")
        for path in (dataset / "PHONE").glob("*"):
            if not path.is_file() or path.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
                continue
            if path.stem.upper().rstrip("0123456789") != "PHONE":
                raise ValueError(f"Unrecognized phone example: {path.name}")
            phone_paths.add(path)
        if not phone_paths:
            raise ValueError(f"No labeled phone images found in {dataset / 'PHONE'}")
        paths = sorted([*paths, *phone_paths], key=lambda path: path.relative_to(dataset).as_posix())
    if only:
        known = {path.relative_to(dataset).as_posix() for path in paths}
        if only - known:
            raise ValueError("Unknown target filename(s): " + ", ".join(sorted(only - known)))
        # Resolve references against the full group before narrowing targets.
        paths = [path for path in paths if path.relative_to(dataset).as_posix() in only]
    manifest = json.loads(references_path.read_text(encoding="utf-8"))
    references = manifest["references"]
    rows = []
    scene_models = None
    for index, path in enumerate(paths):
        expected = "PHONE" if path in phone_paths else label_for(path)
        neutral_path = None if expected == "PHONE" else calibration_reference(path, dataset, groups, references)
        target = source_frame(path, raw)
        target_stage = ("target", target, target_frames)
        stages_to_run = ([("neutral", source_frame(neutral_path, raw), neutral_frames), target_stage]
                         if neutral_path is not None else [target_stage])
        classifier = PostureClassifier(view="front")
        if neutral_path is not None:
            classifier.start_calibration()
        inference = _MediaPipeInference(model, "CPU")
        extra = None
        stages = {"neutral": _counts(), "target": _counts()}
        timestamp = 0
        first_ready = None
        durations = []
        result = None
        try:
            if scene:
                extra = SceneInference()
                scene_models = {"phone": extra.phone is not None, "torso": extra.torso is not None}
            for stage, image, count in stages_to_run:
                height, width = image.shape[:2]
                rgb = np.ascontiguousarray(image[..., ::-1])
                for frame_index in range(count):
                    timestamp += interval_ms
                    started = time.perf_counter()
                    pose = inference.detect(rgb, timestamp)
                    frame = {**pose, "width": width, "height": height, "timestampMs": timestamp}
                    if extra is not None:
                        extra.detect(frame, rgb, classifier)
                    durations.append((time.perf_counter() - started) * 1000)
                    result = classifier.update(frame)
                    counts = stages[stage]
                    counts["postures"][result["posture"]] += 1
                    counts["candidates"][result["candidate"]] += 1
                    counts["reasons"][result["reason"]] += 1
                    counts["detected_people"][str(len(pose["landmarks"]))] += 1
                    counts["subject_reasons"][result["subject"]["reason"]] += 1
                    if first_ready is None and classifier.calibration_status == "ready":
                        first_ready = {"stage": stage, "frame": frame_index + 1, "timestamp_ms": timestamp}
        finally:
            try:
                inference.close()
            finally:
                if extra is not None:
                    extra.close()
        ordered = sorted(durations)
        rank = .95 * (len(ordered) - 1)
        low = math.floor(rank)
        high = math.ceil(rank)
        row = {"filename": path.relative_to(dataset).as_posix(),
               "reference": neutral_path.relative_to(dataset).as_posix() if neutral_path is not None else None,
               "source_sha256": sha256(path), "reference_sha256": sha256(neutral_path) if neutral_path is not None else None,
               "expected": expected, "predicted": result["posture"],
               "pass": result["posture"] == expected and (neutral_path is None or
                                                         (first_ready is not None and first_ready["stage"] == "neutral")),
               "reason": result["reason"],
               "calibration": result["calibration"], "first_calibration_ready": first_ready,
               "width": target.shape[1], "height": target.shape[0],
               "stages": {stage: {key: dict(value) for key, value in counts.items()} for stage, counts in stages.items()},
               "inference_ms": {"mean": sum(durations) / len(durations),
                                "p95": ordered[low] + (ordered[high] - ordered[low]) * (rank - low), "max": ordered[-1]}}
        rows.append(row)
        print(f"[{index + 1}/{len(paths)}] {row['filename']}: expected={row['expected']} final={row['predicted']} "
              f"calibration={row['calibration']['status']} target_labels={dict(stages['target']['postures'])} "
              f"reasons={dict(stages['target']['reasons'])}", flush=True)
    positives = [row for row in rows if row["expected"] == "PHONE"]
    negatives = [row for row in rows if row["expected"] != "PHONE"]
    phone_metrics = {"positives": len(positives), "detected": sum(row["pass"] for row in positives),
                     "negatives": len(negatives), "final_false_positives": sum(row["predicted"] == "PHONE" for row in negatives),
                     "negatives_with_any_phone_output": sum("PHONE" in row["stages"]["target"]["postures"] for row in negatives)}
    return {"kind": "native_cpu_repeated_still_temporal_probe_not_live_camera_accuracy",
            "classifier": "backend.vision.posture.PostureClassifier",
            "inference": ("backend.vision.service._MediaPipeInference + backend.vision.scene.SceneInference" if scene
                          else "backend.vision.service._MediaPipeInference"),
            "provenance": {"sdk": "mediapipe Python Tasks", "sdk_version": importlib.metadata.version("mediapipe"),
                           "python": platform.python_version(), "delegate": "CPU", "model_sha256": MODEL_SHA256,
                           "fresh_native_model_per_target": True, "neutral_frames": neutral_frames,
                           "target_frames": target_frames, "timestamp_interval_ms": interval_ms,
                           "target_filter": sorted(only) if only else None,
                           "input_transform": ("original source pixels" if raw else
                                               "OpenCV bilinear fit within 640x480, JPEG quality 70, in-memory decode"),
                           "scene_models": scene_models,
                           "personal_reference_note": manifest.get("note")},
            "limitations": "User-labeled tuning images replayed as repeated stills. Every native result enters calibration/temporal logic; no selected matching frame or fabricated points. Artificial timestamp intervals are not measured live-camera FPS. No webcam, Pi or GPU was exercised. Frames and landmark coordinates are not saved in this report.",
            "matched": sum(row["pass"] for row in rows), "total": len(rows), "rows": rows,
            **({"phone": phone_metrics} if include_phone else {})}


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=root / "IMG_dataset")
    parser.add_argument("--references", type=Path, default=root / "evaluation/fixtures/pc-dataset-edges.references.json")
    parser.add_argument("--model", type=Path)
    parser.add_argument("--neutral-frames", type=int, default=75)
    parser.add_argument("--target-frames", type=int, default=45)
    parser.add_argument("--interval-ms", type=int, default=67)
    parser.add_argument("--scene", action="store_true", help="Include the camera worker's local torso and phone inference.")
    parser.add_argument("--raw", action="store_true", help="Use native pixels instead of approximating browser JPEG input.")
    parser.add_argument("--include-phone", action="store_true", help="Probe top-level PHONE/ examples without posture calibration. Requires --scene.")
    parser.add_argument("--only", action="append", help="Probe this relative target filename only; repeat to select several. Personal references still resolve from the full dataset.")
    parser.add_argument("--output", type=Path, default=root / "evaluation/results/pc-dataset/native-stream.report.json")
    args = parser.parse_args()
    if min(args.neutral_frames, args.target_frames, args.interval_ms) <= 0:
        parser.error("Frame counts and interval must be positive")
    if args.include_phone and not args.scene:
        parser.error("--include-phone requires --scene")
    report = probe(args.dataset, args.references, ensure_model(args.model), neutral_frames=args.neutral_frames,
                   target_frames=args.target_frames, interval_ms=args.interval_ms, only=set(args.only) if args.only else None,
                   scene=args.scene, raw=args.raw, include_phone=args.include_phone)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(f"Native temporal probe: {report['matched']}/{report['total']}; report: {args.output}")
    raise SystemExit(0 if report["matched"] == report["total"] else 1)


if __name__ == "__main__":
    main()
