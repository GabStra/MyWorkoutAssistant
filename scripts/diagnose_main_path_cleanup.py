"""Bounded retained-input replay. No reconstruction, model calls or promotion."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from exercise_motion_pkg.main_path_cleanup import reconstruct_main_path
from exercise_motion_pkg.rig_playback import sample_rig, sample_rig_coordinates, decode_rig
from exercise_motion_pkg.foot_geometry import foot_scale_from_pose, shoe_vertices
from exercise_motion_pkg.contact_interpolation import (
    native_material_playback_residuals, _native_material_points_at_poses,
)
from exercise_motion_pkg.physical_validation import validate_physical_motion
from exercise_motion_pkg.pose_fidelity import (
    materialized_camera_pose_fidelity_metrics, materialized_camera_placement_transform,
)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def label_retained_video(directory):
    """Label an already-rendered diagnostic without repeating its render/fit."""
    import cv2
    source = directory/"source-baseline-trial-allviews.mp4"
    destination = directory/"source-baseline-trial-allviews-unaccepted.mp4"
    capture = cv2.VideoCapture(str(source))
    if not capture.isOpened():
        raise RuntimeError("retained comparison video unavailable")
    writer = cv2.VideoWriter(str(destination), cv2.VideoWriter_fourcc(*"mp4v"),
                             capture.get(cv2.CAP_PROP_FPS), (1280, 640))
    if not writer.isOpened():
        capture.release()
        raise RuntimeError("diagnostic video encoder unavailable")
    try:
        while True:
            ok, image = capture.read()
            if not ok:
                break
            cv2.rectangle(image, (0, 320), (1279, 345), (0, 0, 0), -1)
            cv2.putText(image, "UNACCEPTED DIAGNOSTIC TRIAL - source / front / side / top",
                        (8, 339), cv2.FONT_HERSHEY_SIMPLEX, .55, (0, 180, 255), 1)
            writer.write(image)
    finally:
        capture.release()
        writer.release()
    print(destination)


def metrics(payload, geometry, scale, support, baseline_points=None):
    rig = deepcopy(payload["fixedRig"])
    rig["_nativeFootGeometryForSampling"] = geometry
    rig["_nativeFootScaleForSampling"] = scale
    n = len(rig["coordinates"])
    wrap = payload.get("loop", {}).get("enabled") is True
    clock = np.arange((n if wrap else n-1)*16)/16
    if not wrap:
        clock = np.r_[clock, n-1.]
    points, axes = sample_rig(rig, clock, wrap=wrap, return_side_axes=True)
    _, contacts = native_material_playback_residuals(
        points, rig["jointNames"], np.asarray(rig["offsets"]), rig["contactFootTracks"],
        clock, wrap=wrap, return_metrics=True, key_side_axes=axes,
        fractional_side_axes=axes, native_geometry=geometry, foot_scale=scale)
    names = rig["jointNames"]
    side, binding = support["side"], support["binding"]
    material = _native_material_points_at_poses(
        points[:, names.index(side+"_ankle")], points[:, names.index(side+"_foot")],
        axes[side], [binding]*len(points), geometry["sides"][side], scale)
    source_times = np.asarray(payload["sourceFootSupportEvidence"]["footPatchEvidence"]["sourceTimesSec"])
    times = np.interp(clock, np.arange(n), source_times)
    t = support["trajectory"]
    rows = (times >= t["sourceTimesSec"][0]) & (times <= t["sourceTimesSec"][-1])
    target = np.column_stack([np.interp(times, t["sourceTimesSec"], np.asarray(t["targetWorld"])[:, j])
                              for j in range(3)])
    dt = 1/(float(payload["fps"])*16)
    speed = (np.roll(points, -1, axis=0)-points)/dt
    accel = (np.roll(speed, -1, axis=0)-speed)/dt
    if not wrap:
        accel[-2:] = 0.
        speed[-1] = 0.
    foot_indices = [names.index(s+"_"+j) for s in ("left", "right") for j in ("ankle", "foot")]
    raw = decode_rig(rig, sample_rig_coordinates(rig, clock, wrap=wrap))
    raw_velocity = (np.roll(raw, -1, axis=0)-raw)/dt
    raw_acceleration = (np.roll(raw_velocity, -1, axis=0)-raw_velocity)/dt
    if not wrap:
        raw_acceleration[-2:] = 0.
    worst = np.unravel_index(np.argmax(np.linalg.norm(accel[:, foot_indices], axis=2)),
                            (len(clock), len(foot_indices)))
    # A true derivative decreases with epsilon; a stored-key contact mismatch
    # tends to a finite jump. This separates projection jumps from fast motion.
    boundary = {}
    for epsilon in (1e-3, 1e-5):
        knots = np.arange(n) if wrap else np.arange(1, n-1)
        cursors = (knots[:, None]+[-epsilon, 0., epsilon]).ravel()
        adjacent = sample_rig(rig, cursors, wrap=wrap).reshape(len(knots), 3, len(names), 3)
        jumps = np.linalg.norm(adjacent[:, [0, 2]]-adjacent[:, [1]], axis=3)
        boundary[str(epsilon)] = float(jumps[:, :, foot_indices].max())
    start, end = support["comparisonWindow"]
    window = (clock >= start) & (clock <= end)
    material_keys = material[np.arange(start, end+1)*16]
    source_motion = support["sourceRegionMotion"]
    native_times = np.asarray(source_motion["sourceTimesSec"])
    pixel_positions = np.asarray(source_motion["positionsPixels"])
    image_targets = np.column_stack([np.interp(source_times[start:end+1], native_times,
                                               pixel_positions[:, j]) for j in range(2)])
    placement = materialized_camera_placement_transform(payload["sourcePoseReference"], payload)
    camera = payload["sourcePoseCameraReference"]["camera"]
    rotation = np.asarray(camera["cameraRotation"])@placement["orientation"]/placement["scale"]
    a, b, *_ = camera["cameraImageTransform"]
    projection = np.asarray([a*rotation[0]-b*rotation[1], b*rotation[0]+a*rotation[1]])
    patch = payload["sourceFootSupportEvidence"]["footPatchEvidence"]
    projection *= np.asarray([patch["imageWidth"], patch["imageHeight"]])[:, None]
    image_error = (material_keys-material_keys[0])@projection.T-(image_targets-image_targets[0])
    floors = {}
    for foot_side in ("left", "right"):
        vertices = shoe_vertices(
            points[:, names.index(foot_side+"_ankle")], points[:, names.index(foot_side+"_foot")],
            axes[foot_side], None, scale, native_geometry=geometry["sides"][foot_side])
        floors[foot_side] = max(0., float(payload["renderFloorY"]-vertices[..., 1].min()))
    physical = validate_physical_motion(
        points, names, reference=baseline_points if baseline_points is not None else points,
        fps=float(payload["fps"])*16)
    report = {
        "loopEnabled": wrap,
        "physical": physical, "camera": materialized_camera_pose_fidelity_metrics(
            payload["sourcePoseReference"], payload),
        "contacts": contacts, "penetrationMeters": floors,
        "transitionMaterialTravelMeters": float(np.linalg.norm(np.diff(material[rows], axis=0), axis=1).sum()),
        "inferredTrajectoryMaximumErrorMeters": float(np.linalg.norm((material-target)[rows], axis=1).max()),
        "rootMaxSpeedMetersPerSecond": float(np.linalg.norm(speed[:, 0], axis=1).max()),
        "rootMaxAccelerationMetersPerSecond2": float(np.linalg.norm(accel[:, 0], axis=1).max()),
        "feetMaxSpeedMetersPerSecond": float(np.linalg.norm(speed[:, foot_indices], axis=2).max()),
        "feetMaxAccelerationMetersPerSecond2": float(np.linalg.norm(accel[:, foot_indices], axis=2).max()),
        "interiorFeetMaxAccelerationMetersPerSecond2": float(
            np.linalg.norm(accel[(clock >= 2) & (clock < n-3)][:, foot_indices], axis=2).max()),
        "interiorRawFkFeetMaxAccelerationMetersPerSecond2": float(
            np.linalg.norm(raw_acceleration[(clock >= 2) & (clock < n-3)][:, foot_indices], axis=2).max()),
        "seamMaxStepMeters": (
            float(np.linalg.norm(points[-1]-points[0], axis=1).max()) if wrap else None),
        "maximumJointChangeMeters": 0. if baseline_points is None else float(
            np.linalg.norm(points-baseline_points, axis=2).max()),
        "exactComparisonWindow": [start, end],
        "exactWindowMaterialTravelMeters": float(np.linalg.norm(np.diff(material[window], axis=0), axis=1).sum()),
        "exactWindowSourceRegionDeltaMismatchPixels": float(np.linalg.norm(image_error, axis=1).max()),
        "rawFkFeetMaxAccelerationMetersPerSecond2": float(
            np.linalg.norm(raw_acceleration[:, foot_indices], axis=2).max()),
        "rawVsContactSampleMaximumMeters": float(np.linalg.norm(points[:, foot_indices]-raw[:, foot_indices], axis=2).max()),
        "worstFeetAcceleration": {"cursor": float(clock[worst[0]]),
                                 "joint": names[foot_indices[worst[1]]]},
        "keyAdjacentFootStepMeters": boundary,
    }
    return report, points


def render_comparison(output_dir, baseline, trial, video, receipt, retained_dir):
    import cv2
    from playwright.sync_api import sync_playwright
    from exercise_motion_pkg.preview import write_baked_preview_html
    from exercise_motion_pkg.bake_and_rank import (
        launch_chromium_browser, render_baked_wear_frames_with_playwright,
        decode_review_frame_data_url,
    )
    module = retained_dir/"three.module.0.169.0.js"
    # Retained internal fit checkpoints keep the exact geometry on the rig,
    # whereas the browser's published envelope reads it at the payload root.
    # Expose that identical binding for BOTH arms of the comparison; no rebake.
    baseline, trial = deepcopy(baseline), deepcopy(trial)
    for payload in (baseline, trial):
        if "nativeFootGeometry" not in payload:
            payload["nativeFootGeometry"] = payload["fixedRig"]["_nativeFootGeometryForSampling"]
    html = output_dir/"trial.html"
    write_baked_preview_html(html, trial, three_module_path=module.resolve())
    render_receipt = json.loads((retained_dir/"trial-render-receipt.json").read_text())
    n = len(trial["frames"])
    rendered = {}
    with sync_playwright() as playwright:
        browser = launch_chromium_browser(playwright)
        try:
            page = browser.new_page(viewport={"width": 420, "height": 420})
            page.goto(html.resolve().as_uri())
            page.wait_for_function("() => !!window.exerciseMotionAutomation", timeout=60000)
            for label, payload in (("baseline", baseline), ("trial", trial)):
                for view, yaw, pitch in render_receipt["views"]:
                    urls = render_baked_wear_frames_with_playwright(
                        page, export_payload=payload, frame_indices=list(range(n)),
                        options={"fixedRoot": False, "autoWorldAlignment": False,
                                 "cameraYawDegrees": yaw, "cameraPitchDegrees": pitch})
                    rendered[label, view] = [cv2.resize(decode_review_frame_data_url(
                        url, cv2=cv2, np=np), (320, 320)) for url in urls]
        finally:
            browser.close()
    capture = cv2.VideoCapture(str(video))
    video_fps = capture.get(cv2.CAP_PROP_FPS)
    video_count = capture.get(cv2.CAP_PROP_FRAME_COUNT)
    frames = []
    media_times = trial["sourceFootSupportEvidence"]["footPatchEvidence"]["sourceTimesSec"]
    for index, frame in enumerate(trial["frames"]):
        source_index = round(media_times[index]*video_fps)
        if not 0 <= source_index < video_count:
            raise ValueError(f"source clock outside exact source video: {source_index}/{video_count}")
        capture.set(cv2.CAP_PROP_POS_FRAMES, source_index)
        ok, source = capture.read()
        if not ok:
            raise RuntimeError("exact source frame decode failed")
        # Letterbox, do not distort source aspect ratio.
        height, width = source.shape[:2]
        ratio = min(320/width, 320/height)
        source = cv2.resize(source, (round(width*ratio), round(height*ratio)))
        cell = np.zeros((320, 320, 3), np.uint8)
        y, x = (320-source.shape[0])//2, (320-source.shape[1])//2
        cell[y:y+source.shape[0], x:x+source.shape[1]] = source
        rows = []
        for label in ("baseline", "trial"):
            cells = [cell.copy()] + [rendered[label, view][index].copy() for view in ("front", "side", "top")]
            for image, text in zip(cells, ("exact source", "front", "side", "top")):
                caption = "UNACCEPTED" if label == "trial" else label
                cv2.putText(image, f"{caption} {text} {index}", (5, 20),
                            cv2.FONT_HERSHEY_SIMPLEX, .45, (0, 180, 255), 1)
            rows.append(np.hstack(cells))
        frames.append(np.vstack(rows))
    capture.release()
    path = output_dir/"source-baseline-trial-allviews.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"),
                             float(trial["fps"]), (1280, 640))
    if not writer.isOpened():
        raise RuntimeError("comparison video encoder unavailable")
    # Two repetitions make the unchanged playback seam inspectable.
    for image in frames*2:
        writer.write(image)
    writer.release()
    for name, indices in (
        ("phases", np.linspace(0, n-1, 6).astype(int)),
        ("transition", np.linspace(*receipt["sourceWindow"], 6).astype(int)),
        ("seam", [n-3, n-2, n-1, 0, 1, 2]),
    ):
        thumbs = [cv2.resize(frames[i], (640, 320)) for i in indices]
        cv2.imwrite(str(output_dir/(name+".jpg")), np.vstack(thumbs))
    return {"video": str(path), "sourceVideoSha256": digest(video),
            "frameCount": n, "fps": trial["fps"], "views": render_receipt["views"],
            "sourceFrameIndices": [round(t*video_fps) for t in media_times],
            "candidateSha256": digest(output_dir/"candidate.json"),
            "renderer": "current production write_baked_preview_html / renderBakedWearFrames"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--retained-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--reuse", action="store_true")
    parser.add_argument("--geometry-precision", type=float, default=1.)
    parser.add_argument("--initial-candidate", type=Path)
    parser.add_argument("--sampled-objective", action="store_true")
    parser.add_argument("--material-objective", action="store_true")
    parser.add_argument("--timeout-seconds", type=float, default=180.)
    parser.add_argument("--max-evaluations", type=int, default=12)
    parser.add_argument("--label-existing", action="store_true")
    args = parser.parse_args()
    if args.label_existing:
        label_retained_video(args.output_dir)
        return
    receipt = json.loads((args.retained_dir/"comparison.json").read_text())
    source = Path(receipt["input"])
    video = Path(receipt["sourceVideo"])
    assert digest(source) == receipt["inputSha256"]
    assert digest(video) == receipt["sourceVideoSha256"]
    original = json.loads(source.read_text())
    baseline = original.get("export_payload", original)
    trajectory = json.loads((args.retained_dir/"inferred-trajectory.json").read_text())
    rig = baseline["fixedRig"]
    geometry = rig.get("_nativeFootGeometryForSampling", baseline.get("nativeFootGeometry"))
    points = np.asarray([[f["joints"][j] for j in rig["jointNames"]] for f in baseline["frames"]])
    scale = rig.get("_nativeFootScaleForSampling", foot_scale_from_pose(points[0], rig["jointNames"]))
    binding = trajectory["materialBinding"]
    matching = [(side, entry) for side in ("left", "right")
                for entry in rig["contactFootTracks"][side]["episodes"]
                if all(entry.get(k) == v for k, v in binding.items())
                and entry["startFrame"] <= receipt["sourceWindow"][0] <= entry["endFrame"]]
    assert len(matching) == 1
    side, entry = matching[0]
    support = {"side": side, "binding": entry, "trajectory": trajectory,
               # Exact retained producer audit, never a generic missing-provenance permission.
               "poseDerivedGaugeEpisodeIndices": [
                   i for i, e in enumerate(rig["contactFootTracks"][side]["episodes"])
                   if e["mode"] == "stationary"]}
    whole = json.loads((args.retained_dir/"whole-motion-comparison.json").read_text())
    support["comparisonWindow"] = whole["registeredSourceRegion"]["window"]
    measurement = json.loads((args.retained_dir/"source-measurement.json").read_text())
    support["sourceRegionMotion"] = measurement["episodes"][0]["regionMotionTrajectory"]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    candidate_path = args.output_dir/"candidate.json"
    if args.reuse:
        candidate = json.loads(candidate_path.read_text())
        solve_report = json.loads((args.output_dir/"solve.json").read_text())
    else:
        if candidate_path.exists():
            raise FileExistsError("Use --reuse; do not overwrite a retained trial")
        candidate, solve_report = reconstruct_main_path(
            baseline, moving_support=support, native_geometry=geometry, foot_scale=scale,
            geometry_precision=args.geometry_precision,
            sampled_objective=args.sampled_objective, timeout_seconds=args.timeout_seconds,
            material_objective=args.material_objective,
            max_evaluations=args.max_evaluations,
            initial_coordinates=(json.loads(args.initial_candidate.read_text())["fixedRig"]["coordinates"]
                                 if args.initial_candidate else None))
        candidate_path.write_text(json.dumps(candidate))
        (args.output_dir/"solve.json").write_text(json.dumps(solve_report, indent=2))
    assert candidate["sourceFootSupportEvidence"] == baseline["sourceFootSupportEvidence"]
    assert candidate["sourcePoseReference"] == baseline["sourcePoseReference"]
    baseline_metrics, baseline_dense = metrics(baseline, geometry, scale, support)
    report = {"input": str(source), "inputSha256": digest(source), "solve": solve_report,
              "baseline": baseline_metrics, "accepted": False}
    try:
        report["trial"], _ = metrics(candidate, geometry, scale, support, baseline_dense)
    except Exception as error:
        report["trialPlaybackFailure"] = f"{type(error).__name__}: {error}"
    (args.output_dir/"comparison.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({"output": str(args.output_dir), "solve": solve_report,
                      "trialPlaybackFailure": report.get("trialPlaybackFailure")}), flush=True)
    if args.render:
        result = render_comparison(args.output_dir, baseline, candidate, video, receipt, args.retained_dir)
        (args.output_dir/"render-receipt.json").write_text(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
