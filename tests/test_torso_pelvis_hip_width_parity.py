"""Torso pelvis rings must match the live renderer for varying hip widths."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.render_geometry import native_torso_shell_geometry

ROOT = Path(__file__).resolve().parents[1]
_HIP_SCALES = (1.0, 1.35, .6)

# Mirrors the renderer's per-frame torso build and returns the emitted
# ``wearSmoothTorsoTube`` rings (bottom, faired midpoints, ...) in order.
_HARNESS = r'''
import fs from "node:fs";
const THREE = await import("data:text/javascript;base64," +
  fs.readFileSync(process.argv[2]).toString("base64"));
const source = fs.readFileSync(process.argv[3], "utf8");
const kernel = source.slice(0, source.indexOf("    function wearColor("));
const input = JSON.parse(fs.readFileSync(process.argv[4], "utf8"));
const api = new Function("THREE", "scene", kernel + `
  const originalTube = wearSmoothTorsoTube;
  let torso = null;
  wearSmoothTorsoTube = (mesh, rings, fill, jointStart) => {
    originalTube(mesh, rings, fill, jointStart);
    const rounded = [rings[0].map(i => mesh.vertices[i].toArray())];
    for (let index = 0; index < rings.length - 1; index += 1) {
      const lower = rings[index], upper = rings[index + 1];
      rounded.push(lower.map((v, corner) =>
        mesh.vertices[v].clone().lerp(mesh.vertices[upper[corner]], .5).toArray()));
      if (index + 1 === jointStart - 2) rounded.push(upper.map(i => mesh.vertices[i].toArray()));
    }
    rounded.push(rings[rings.length - 1].map(i => mesh.vertices[i].toArray()));
    torso = rounded;
  };
  return {
    bind: frames => wearBindClipDimensions(frames),
    build: joints => { torso = null; wearBuildHumanoid(joints); return torso; },
  };
`)(THREE, new THREE.Scene());
api.bind(input.frames.map(frame => {
  const joints = {};
  for (const [name, xyz] of Object.entries(frame)) joints[name] = [xyz[0], xyz[1], xyz[2]];
  return {joints};
}));
const out = [];
for (const frame of input.frames) {
  const joints = Object.fromEntries(Object.entries(frame).map(([name, xyz]) =>
    [name, new THREE.Vector3(xyz[0], xyz[1], xyz[2])]));
  out.push(api.build(joints));
}
fs.writeFileSync(process.argv[5], JSON.stringify({rings: out}));
'''


def _scaled_frames():
    fixture = json.loads((ROOT / "tests/fixtures/native_upper_back_region.json").read_text())
    names = fixture["names"]
    base = np.asarray(fixture["points"][0], dtype=float)
    left, right = names.index("left_hip"), names.index("right_hip")
    center = (base[left] + base[right]) * .5
    frames = []
    for scale in _HIP_SCALES:
        row = base.copy()
        for index in (left, right):
            row[index] = center + (row[index] - center) * scale
        frames.append({name: [float(value) for value in xyz]
                       for name, xyz in zip(names, row)})
    return names, frames


def test_pelvis_rings_match_renderer_for_varying_hip_width_frames(tmp_path):
    three = ROOT / "build/exercise_motion/web-assets/three.module.0.169.0.js"
    if not shutil.which("node") or not three.is_file():
        pytest.skip("Requires Node and the cached preview Three.js module")
    names, frames = _scaled_frames()
    script = tmp_path / "torso_parity.mjs"
    script.write_text(_HARNESS, encoding="utf-8")
    payload = tmp_path / "frames.json"
    payload.write_text(json.dumps({"frames": frames}), encoding="utf-8")
    output = tmp_path / "rings.json"
    subprocess.run(
        ["node", str(script), str(three),
         str(ROOT / "exercise_motion_pkg/wear_exact_mesh.js"),
         str(payload), str(output)],
        check=True, capture_output=True, text=True,
    )
    rendered = json.loads(output.read_text())["rings"]
    points = np.asarray([[frame[name] for name in names] for frame in frames])
    shell = native_torso_shell_geometry(points, names)
    assert shell["vertices"].shape[1] == 113
    assert len(rendered) == len(_HIP_SCALES) and len(rendered[0]) == 14
    for frame_index, js_rings in enumerate(rendered):
        js_rings = np.asarray(js_rings)
        for ring_index in range(js_rings.shape[0]):
            np.testing.assert_allclose(
                shell["vertices"][frame_index, ring_index * 8:(ring_index + 1) * 8],
                js_rings[ring_index], atol=1e-9, rtol=0.,
                err_msg=f"frame {frame_index} ring {ring_index}")
    # Regression guard: a scalar hip separation (Frobenius norm without a
    # per-frame axis) collapses every pelvis ring to one width.
    widths = np.asarray([np.linalg.norm(ring[:, None] - ring[None, :], axis=-1).max()
                         for ring in shell["vertices"][:, 8:16]])
    assert widths.max() - widths.min() > .02
