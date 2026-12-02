"""Causal retained-input controls; never rewrite or promote a motion artifact."""
from copy import deepcopy
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from exercise_motion_pkg.contact_interpolation import sample_contact_foot_tracks
from exercise_motion_pkg.foot_geometry import foot_scale_from_pose, shoe_vertices
from exercise_motion_pkg.rig_interpolation import frame_boundary_velocity_jump
from exercise_motion_pkg.rig_playback import decode_rig, sample_rig, sample_rig_coordinates


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def coupled_material_control(payload, cursors, *, shared_boundary_tangents=False):
    """Unaccepted control: interpolate actual key materials, then solve the leg.

    Unlike removing the envelope, this keeps the target trajectory compatible
    with every stored key and transports the actual FK shoe frame. No artifact
    or production sampler is changed. Episode transitions remain a test risk.
    """
    from exercise_motion_pkg.contact_interpolation import (
        _native_episode_by_frame, _native_interval_contact_mask,
        _native_material_points_at_poses, _solve_interpolated_contact_leg,
    )
    from exercise_motion_pkg.native_material_frames import material_axes
    from exercise_motion_pkg.rig_interpolation import hermite_samples, limited_tangents

    rig = deepcopy(payload["fixedRig"])
    names = rig["jointNames"]
    keys = decode_rig(rig, rig["coordinates"])
    count = len(keys)
    wrap = payload.get("loop", {}).get("enabled") is True
    cursors = np.asarray(cursors, dtype=float)
    normalized = np.mod(cursors, count) if wrap else np.clip(cursors, 0, count - 1)
    first = np.floor(normalized).astype(int)
    last = (first + 1) % count if wrap else np.minimum(first + 1, count - 1)
    alpha = normalized - first
    points = decode_rig(rig, sample_rig_coordinates(rig, normalized, wrap=wrap))
    axes = material_axes(rig, normalized, wrap=wrap)
    key_axes = material_axes(rig, np.arange(count, dtype=float), wrap=wrap)
    geometry = payload.get("nativeFootGeometry", rig.get("_nativeFootGeometryForSampling"))
    scale = rig.get("_nativeFootScaleForSampling", foot_scale_from_pose(keys[0], names))
    smooth_limiter = rig.get("interpolation") != "limited_quaternion_hermite_v1"
    offsets = np.asarray(rig["offsets"])
    if rig.get("supportJointTracks"):
        raise ValueError("coupled diagnostic does not implement protected support chains")
    for side in ("left", "right"):
        track = rig["contactFootTracks"][side]
        active = np.asarray(track["active"], dtype=bool)
        episodes = _native_episode_by_frame(track)
        compatible = _native_interval_contact_mask(
            active[first], active[last], first, last, episodes, track["anchorIds"])
        smooth = alpha * alpha * (3 - 2 * alpha)
        weight = np.where(active[first] & active[last], 1.,
                          np.where(active[first], 1 - smooth,
                                   np.where(active[last], smooth, 0.)))
        weight[active[first] & active[last] & ~compatible] = 0.
        hip, knee, ankle, foot = [names.index(f"{side}_{part}")
                                  for part in ("hip", "knee", "ankle", "foot")]
        for episode in track["episodes"]:
            rows = np.array([
                i for i in np.flatnonzero(weight > 0)
                if episodes.get(int(first[i]) if active[first[i]] else int(last[i]))
                is episode
            ], dtype=int)
            if not len(rows):
                continue
            material_keys = _native_material_points_at_poses(
                keys[:, ankle], keys[:, foot], key_axes[side], [episode] * count,
                geometry["sides"][side], scale)
            target = hermite_samples(
                material_keys, first[rows], last[rows], alpha[rows], wrap=wrap,
                smooth_limiter=smooth_limiter)
            if shared_boundary_tangents:
                # Only episode-interior tangents may differ from FK. Every
                # ownership boundary shares the raw trajectory derivative on
                # both sides, rather than inventing two independent velocities.
                boundaries = []
                for key in range(count):
                    neighbors = ((key - 1) % count, key, (key + 1) % count)
                    interior = all(episodes.get(j) is episode for j in neighbors)
                    if not wrap and key in (0, count - 1):
                        interior = False
                    if not interior:
                        boundaries.append(key)
                boundary = np.asarray(boundaries, dtype=int)
                tangents = limited_tangents(
                    material_keys, wrap=wrap, smooth_limiter=smooth_limiter)
                if len(boundary):
                    epsilon = 1e-4
                    probe = (boundary[:, None] + np.array([-1., 1.]) * epsilon).ravel()
                    probe_points = decode_rig(
                        rig, sample_rig_coordinates(rig, probe, wrap=wrap))
                    probe_axes = material_axes(rig, probe, wrap=wrap)
                    probe_material = _native_material_points_at_poses(
                        probe_points[:, ankle], probe_points[:, foot], probe_axes[side],
                        [episode] * len(probe), geometry["sides"][side], scale)
                    tangents[boundary] = np.diff(
                        probe_material.reshape(-1, 2, 3), axis=1)[:, 0] / (2 * epsilon)
                t = alpha[rows, None]
                target = ((2*t**3 - 3*t**2 + 1) * material_keys[first[rows]]
                          + (t**3 - 2*t**2 + t) * tangents[first[rows]]
                          + (-2*t**3 + 3*t**2) * material_keys[last[rows]]
                          + (t**3 - t**2) * tangents[last[rows]])
            material = _native_material_points_at_poses(
                points[rows, ankle], points[rows, foot], axes[side][rows],
                [episode] * len(rows), geometry["sides"][side], scale)
            delta = (target - material) * weight[rows, None]
            solved = _solve_interpolated_contact_leg(
                points[rows, hip], points[rows, knee], points[rows, ankle],
                points[rows, ankle] + delta, points[rows, foot] + delta,
                material + delta, np.linalg.norm(offsets[knee]),
                np.linalg.norm(offsets[ankle]), side, side_axis=axes[side][rows])
            points[rows, knee], points[rows, ankle], points[rows, foot], axes[side][rows] = solved
    return points, axes


def summarize(points, cursors, fps, names, cyclic, subdivisions=16):
    dt = 1.0 / (fps * subdivisions)
    if cyclic:
        acceleration = (np.roll(points, -2, axis=0)
                        - 2 * np.roll(points, -1, axis=0) + points) / dt**2
    else:
        acceleration = np.diff(points, n=2, axis=0) / dt**2
    feet = [names.index(f"{side}_{part}") for side in ("left", "right")
            for part in ("ankle", "foot")]
    norms = np.linalg.norm(acceleration[:, feet], axis=-1)
    row, joint = np.unravel_index(np.argmax(norms), norms.shape)
    return {"maximumFootAccelerationMetersPerSecond2": float(norms[row, joint]),
            "cursor": float(cursors[row]), "joint": names[feet[joint]]}


def audit_coupled_control(payload, *, shared_boundary_tangents):
    """Finite-clock rejection screen; a passing screen is not visual acceptance."""
    from exercise_motion_pkg.contact_interpolation import native_material_playback_residuals
    from exercise_motion_pkg.rig_playback import (
        PLAYBACK_CONTACT_LIMIT_METERS, PLAYBACK_FLOOR_LIMIT_METERS,
    )

    rig = payload["fixedRig"]
    keys = decode_rig(rig, rig["coordinates"])
    names = rig["jointNames"]
    count = len(keys)
    cyclic = payload.get("loop", {}).get("enabled") is True
    cursors = np.arange((count if cyclic else count - 1) * 16) / 16
    if not cyclic:
        cursors = np.r_[cursors, count - 1.]

    def sampler(clock):
        return coupled_material_control(
            payload, clock, shared_boundary_tangents=shared_boundary_tangents)

    points, axes = sampler(cursors)
    geometry = payload.get("nativeFootGeometry", rig.get("_nativeFootGeometryForSampling"))
    scale = rig.get("_nativeFootScaleForSampling", foot_scale_from_pose(keys[0], names))
    result = {
        "accepted": False, "loopEnabled": cyclic,
        "sharedBoundaryTangents": shared_boundary_tangents,
        "maximumKeyChangeMeters": float(np.linalg.norm(
            sampler(np.arange(count, dtype=float))[0] - keys, axis=-1).max()),
        "finiteFrameAcceleration": {
            str(rate): summarize(points[::16 // rate], cursors[::16 // rate],
                                 payload["fps"], names, cyclic, subdivisions=rate)
            for rate in (1, 4, 16)
        },
        "maximumKnotVelocityJumpMetersPerSecond": frame_boundary_velocity_jump(
            lambda clock: sampler(clock)[0],
            np.arange(count) if cyclic else np.arange(1, count - 1), payload["fps"]),
        "floorPenetrationMeters": {},
        "contactLimitMeters": PLAYBACK_CONTACT_LIMIT_METERS,
        "floorLimitMeters": PLAYBACK_FLOOR_LIMIT_METERS,
    }
    for side in ("left", "right"):
        vertices = shoe_vertices(
            points[:, names.index(side + "_ankle")], points[:, names.index(side + "_foot")],
            axes[side], None, scale, native_geometry=geometry["sides"][side])
        result["floorPenetrationMeters"][side] = max(
            0., float(payload["renderFloorY"] - vertices[..., 1].min()))
    residuals, contacts = native_material_playback_residuals(
        points, names, rig["offsets"], rig["contactFootTracks"], cursors,
        wrap=cyclic, return_metrics=True, key_side_axes=axes, fractional_side_axes=axes,
        native_geometry=geometry, foot_scale=scale)
    errors = np.linalg.norm(residuals.reshape(len(cursors), -1, 3), axis=-1)
    row, side = np.unravel_index(np.argmax(errors), errors.shape)
    result["contacts"] = contacts
    result["worstContact"] = {
        "cursor": float(cursors[row]), "side": ("left", "right")[side],
        "errorMeters": float(errors[row, side]),
    }
    return result


def audit(payload):
    rig = deepcopy(payload["fixedRig"])
    names = rig["jointNames"]
    keys = decode_rig(rig, rig["coordinates"])
    n = len(keys)
    fps = float(payload["fps"])
    cyclic = payload.get("loop", {}).get("enabled") is True
    geometry = rig.get("_nativeFootGeometryForSampling", payload.get("nativeFootGeometry"))
    scale = rig.get("_nativeFootScaleForSampling", foot_scale_from_pose(keys[0], names))
    rig["_nativeFootGeometryForSampling"] = geometry
    rig["_nativeFootScaleForSampling"] = scale
    result = {"frameCount": n, "fps": fps, "loopEnabled": cyclic,
              "interpolation": rig.get("interpolation"), "controls": {}}
    for wrap in dict.fromkeys((cyclic, True)):
        cursors = np.arange((n if wrap else n-1)*16)/16
        if not wrap:
            cursors = np.r_[cursors, n-1.]

        def raw(c):
            return decode_rig(rig, sample_rig_coordinates(rig, c, wrap=wrap))

        def production(c):
            return sample_rig(rig, c, wrap=wrap, return_side_axes=True)

        def unconstrained_keys(c):
            return sample_contact_foot_tracks(
                rig, c, raw(c), wrap=wrap, preserve_keys=False,
                native_foot_geometry=geometry, foot_scale=scale, return_side_axes=True)

        for label, sampler in (("rawFk", raw), ("production", production),
                               ("fullProjection_NOT_A_FIX", unconstrained_keys)):
            tag = f"{'wrap' if wrap else 'nonloop'}:{label}"
            try:
                sampled = sampler(cursors)
                points, axes = sampled if isinstance(sampled, tuple) else (sampled, None)
                item = summarize(points, cursors, fps, names, wrap)
                at_keys = sampler(np.arange(n, dtype=float))
                at_keys = at_keys[0] if isinstance(at_keys, tuple) else at_keys
                item["maximumKeyChangeMeters"] = float(
                    np.linalg.norm(at_keys-keys, axis=-1).max())
                knots = np.arange(n) if wrap else np.arange(1, n-1)

                def positions(c):
                    value = sampler(c)
                    return value[0] if isinstance(value, tuple) else value

                item["maximumKnotVelocityJumpMetersPerSecond"] = (
                    frame_boundary_velocity_jump(positions, knots, fps))
                if axes is not None:
                    item["floorPenetrationMeters"] = {}
                    for side in ("left", "right"):
                        vertices = shoe_vertices(
                            points[:, names.index(side+"_ankle")],
                            points[:, names.index(side+"_foot")], axes[side],
                            None, scale, native_geometry=geometry["sides"][side])
                        item["floorPenetrationMeters"][side] = max(
                            0., float(payload["renderFloorY"]-vertices[..., 1].min()))
                result["controls"][tag] = item
            except Exception as error:
                result["controls"][tag] = {"failure": f"{type(error).__name__}: {error}"}
    result["endpointDisplacementMeters"] = {
        name: float(np.linalg.norm(keys[0, j]-keys[-1, j]))
        for j, name in enumerate(names)}
    return result


def render_retained(output, *, candidate_root=None, exercise_names=("wood", "lunge")):
    """Render fractional production samples, retaining the actual loop flag."""
    import cv2
    from playwright.sync_api import sync_playwright
    from exercise_motion_pkg.preview import write_baked_preview_html
    from exercise_motion_pkg.bake_and_rank import (
        launch_chromium_browser, render_baked_wear_frames_with_playwright,
        decode_review_frame_data_url,
    )

    root = Path(".scratch/main-path-cleanup")
    receipt_path = output/"render-receipt.json"
    receipts = json.loads(receipt_path.read_text()) if receipt_path.exists() else {}
    with sync_playwright() as playwright:
        browser = launch_chromium_browser(playwright)
        try:
            for name in exercise_names:
                number = ("wood", "lunge").index(name)
                directory = output/name
                directory.mkdir(exist_ok=True)
                retained = json.loads((root/name/"comparison.json").read_text())
                original = json.loads(Path(retained["input"]).read_text())
                baseline = original.get("export_payload", original)
                trial = json.loads(((candidate_root or root)/name/"candidate.json").read_text())
                reference = Path(".scratch/source-guided-rolling-final-v1997")/(
                    f"test_retained_source_trajector{number}")/"comparison.json"
                source_receipt = json.loads(reference.read_text())
                source_path = Path(source_receipt["sourceVideo"])
                assert digest(source_path) == source_receipt["sourceVideoSha256"]
                views = json.loads((root/name/"render-receipt.json").read_text())["views"]
                for payload in (baseline, trial):
                    if "nativeFootGeometry" not in payload:
                        payload["nativeFootGeometry"] = payload["fixedRig"]["_nativeFootGeometryForSampling"]
                html = directory/"production.html"
                write_baked_preview_html(
                    html, trial, three_module_path=Path("three.module.0.169.0.js").resolve())
                page = browser.new_page(viewport={"width": 420, "height": 420})
                try:
                    page.goto(html.resolve().as_uri())
                    page.wait_for_function("() => !!window.exerciseMotionAutomation", timeout=60000)
                    n = len(trial["frames"])
                    cyclic = trial.get("loop", {}).get("enabled") is True
                    cursors = np.arange((n if cyclic else n-1)*4)/4
                    if not cyclic:
                        cursors = np.r_[cursors, n-1.]
                    dense_cursors = np.arange((n if cyclic else n-1)*16)/16
                    rendered, parity, axis_parity = {}, {}, {}
                    for label, payload in (("baseline", baseline), ("trial", trial)):
                        for view, yaw, pitch in views:
                            urls = render_baked_wear_frames_with_playwright(
                                page, export_payload=payload, frame_indices=cursors.tolist(),
                                options={"fixedRoot": False, "autoWorldAlignment": False,
                                         "cameraYawDegrees": yaw, "cameraPitchDegrees": pitch})
                            rendered[label, view] = [cv2.resize(
                                decode_review_frame_data_url(url, cv2=cv2, np=np), (320, 320))
                                for url in urls]
                        js = page.evaluate(
                            """(cs) => cs.map(c => {
                                const joints = window.exerciseMotionAutomation.inspectFixedRigFrame(c);
                                return {joints, axes: joints.contactSideAxes};
                            })""",
                            dense_cursors.tolist())
                        rig = deepcopy(payload["fixedRig"])
                        rig["_nativeFootGeometryForSampling"] = payload["nativeFootGeometry"]
                        keys = decode_rig(rig, rig["coordinates"])
                        rig.setdefault("_nativeFootScaleForSampling",
                                       foot_scale_from_pose(keys[0], rig["jointNames"]))
                        points, axes = sample_rig(rig, dense_cursors, wrap=cyclic, return_side_axes=True)
                        js_points = np.asarray([[row["joints"][j] for j in rig["jointNames"]] for row in js])
                        parity[label] = float(np.linalg.norm(js_points-points, axis=-1).max())
                        axis_parity[label] = {
                            side: float(np.linalg.norm(
                                np.asarray([row["axes"][f"{side}_ankle->{side}_foot"] for row in js])
                                - axes[side], axis=-1).max())
                            for side in ("left", "right")}
                    capture = cv2.VideoCapture(str(source_path))
                    source_fps = capture.get(cv2.CAP_PROP_FPS)
                    media_times = np.asarray(trial["sourceFootSupportEvidence"][
                        "footPatchEvidence"]["sourceTimesSec"])
                    frames, source_indices = [], []
                    try:
                        for index, cursor in enumerate(cursors):
                            source_time = np.interp(cursor, np.arange(n), media_times)
                            source_index = round(source_time*source_fps)
                            source_indices.append(source_index)
                            capture.set(cv2.CAP_PROP_POS_FRAMES, source_index)
                            ok, image = capture.read()
                            if not ok:
                                raise RuntimeError(f"source decode failed at {source_index}")
                            h, w = image.shape[:2]
                            ratio = min(320/w, 320/h)
                            image = cv2.resize(image, (round(w*ratio), round(h*ratio)))
                            cell = np.zeros((320, 320, 3), np.uint8)
                            y, x = (320-image.shape[0])//2, (320-image.shape[1])//2
                            cell[y:y+image.shape[0], x:x+image.shape[1]] = image
                            rows = []
                            for label in ("baseline", "trial"):
                                cells = [cell.copy()] + [rendered[label, view][index].copy()
                                                         for view in ("front", "side", "top")]
                                for tile, title in zip(cells, ("source", "front", "side", "top")):
                                    cv2.putText(tile, f"{label} UNACCEPTED {title} {cursor:.2f}",
                                                (3, 18), cv2.FONT_HERSHEY_SIMPLEX, .38, (0, 180, 255), 1)
                                rows.append(np.hstack(cells))
                            frames.append(np.vstack(rows))
                    finally:
                        capture.release()
                    movie = directory/"dense-source-baseline-trial.mp4"
                    writer = cv2.VideoWriter(str(movie), cv2.VideoWriter_fourcc(*"mp4v"),
                                             float(trial["fps"])*4, (1280, 640))
                    if not writer.isOpened():
                        raise RuntimeError("video encoder unavailable")
                    try:
                        # Do not silently splice a non-cycle into a loop.
                        for image in frames*(2 if cyclic else 1):
                            writer.write(image)
                    finally:
                        writer.release()
                    indices = np.linspace(0, len(frames)-1, 6).astype(int)
                    cv2.imwrite(str(directory/"phases.jpg"), np.vstack([
                        cv2.resize(frames[i], (640, 320)) for i in indices]))
                    edge = [len(frames)-3, len(frames)-2, len(frames)-1, 0, 1, 2]
                    cv2.imwrite(str(directory/"endpoint-comparison-NOT-loop-for-lunge.jpg"),
                                np.vstack([cv2.resize(frames[i], (640, 320)) for i in edge]))
                    receipts[name] = {
                        "video": str(movie), "loopEnabled": cyclic,
                        "sourceSha256": digest(source_path), "sourceFrameIndices": source_indices,
                        "renderCursors": cursors.tolist(), "outputFps": float(trial["fps"])*4,
                        "views": views, "denseSampleCount": len(dense_cursors),
                        "browserPythonMaximumDifferenceMeters": parity,
                        "browserPythonMaximumMaterialAxisDifference": axis_parity,
                        "sourceWrapInterval": "no source after last observation; held last source image"
                        if cyclic else "none: nonloop clip",
                    }
                    print("rendered", name, parity, flush=True)
                finally:
                    page.close()
        finally:
            browser.close()
    (output/"render-receipt.json").write_text(json.dumps(receipts, indent=2))


def inspect_browser_parity(output):
    """Inspect saved production pages without repeating video rendering."""
    from playwright.sync_api import sync_playwright
    from exercise_motion_pkg.bake_and_rank import launch_chromium_browser
    from exercise_motion_pkg.rig_playback import _native_sampling_rig

    report = {}
    with sync_playwright() as playwright:
        browser = launch_chromium_browser(playwright)
        try:
            for name in ("wood", "lunge"):
                page = browser.new_page()
                try:
                    page.goto((output/name/"production.html").resolve().as_uri())
                    page.wait_for_function("() => !!window.exerciseMotionAutomation")
                    comparison = json.loads((Path(".scratch/main-path-cleanup")/name/"comparison.json").read_text())
                    report[name] = {}
                    for label, path in (("baseline", Path(comparison["input"])),
                                        ("trial", Path(".scratch/main-path-cleanup")/name/"candidate.json")):
                        document = json.loads(path.read_text())
                        payload = document.get("export_payload", document)
                        payload.setdefault("nativeFootGeometry",
                                           payload["fixedRig"].get("_nativeFootGeometryForSampling"))
                        rig = _native_sampling_rig(payload)
                        n = len(rig["coordinates"])
                        wrap = payload["loop"]["enabled"]
                        cursors = np.arange((n if wrap else n-1)*16)/16
                        js = page.evaluate("""async ({p, cs}) => {
                            await window.exerciseMotionAutomation.renderBakedWearFrame(p, 0,
                                {fixedRoot:false, autoWorldAlignment:false});
                            return cs.map(c => window.exerciseMotionAutomation.inspectFixedRigFrame(c));
                        }""", {"p": payload, "cs": cursors.tolist()})
                        jp = np.asarray([[row[j] for j in rig["jointNames"]] for row in js])
                        pp = sample_rig(rig, cursors, wrap=wrap)
                        errors = np.linalg.norm(jp-pp, axis=-1)
                        i, j = np.unravel_index(np.argmax(errors), errors.shape)
                        report[name][label] = {
                            "maximumDifferenceMeters": float(errors[i, j]),
                            "cursor": float(cursors[i]), "joint": rig["jointNames"][j],
                            "browser": jp[i, j].tolist(), "python": pp[i, j].tolist(),
                            "perJointMaximumMeters": dict(zip(rig["jointNames"], errors.max(axis=0).tolist())),
                            "browserProductionAcceleration": summarize(jp, cursors, payload["fps"],
                                                                        rig["jointNames"], wrap),
                        }
                finally:
                    page.close()
        finally:
            browser.close()
    (output/"browser-parity.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--parity", action="store_true")
    parser.add_argument("--coupled", action="store_true",
                        help="screen unaccepted key-compatible material trajectory controls")
    parser.add_argument("--output-dir", type=Path, default=Path(".scratch/retained-playback-boundary"))
    args = parser.parse_args()
    root = Path(".scratch/main-path-cleanup")
    output = args.output_dir
    output.mkdir(parents=True, exist_ok=True)
    if args.parity:
        inspect_browser_parity(output)
        return
    if args.render:
        render_retained(output)
        return
    report = {"accepted": False, "purpose": "causal controls, not candidate generation",
              "artifacts": {}}
    for name in ("wood", "lunge"):
        retained = json.loads((root/name/"comparison.json").read_text())
        paths = {"baseline": Path(retained["input"]), "trial": root/name/"candidate.json"}
        assert digest(paths["baseline"]) == retained["inputSha256"]
        report["artifacts"][name] = {}
        for label, path in paths.items():
            document = json.loads(path.read_text())
            payload = document.get("export_payload", document)
            measurements = ({
                "coupledIndependentTangents": audit_coupled_control(
                    payload, shared_boundary_tangents=False),
                "coupledSharedBoundaryTangents": audit_coupled_control(
                    payload, shared_boundary_tangents=True),
            } if args.coupled else audit(payload))
            report["artifacts"][name][label] = {
                "path": str(path), "sha256": digest(path), **measurements}
            print(name, label, flush=True)
    filename = "coupled-controls.json" if args.coupled else "controls.json"
    (output/filename).write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
