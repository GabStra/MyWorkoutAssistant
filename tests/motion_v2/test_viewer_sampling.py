"""Cross-check the actual no-rig viewer against the dense validation sampler."""

import json
import shutil
import subprocess

import numpy as np
import pytest

from exercise_motion_v2.contracts import SMPL_NAMES, SMPL_PARENTS
from exercise_motion_v2.sampling import sample_joints
from exercise_motion_v2.render.page import ASSETS


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js required to execute the viewer")
def test_viewer_joint_keys_match_dense_samples(tmp_path):
    for module in ("playback.js", "rig.js", "contact.js"):
        shutil.copy(ASSETS / module, tmp_path)
    (tmp_path / "package.json").write_text('{"type":"module"}')
    # The rig module imports Three.js, but joint-only playback must never call it.
    three = tmp_path / "node_modules/three"
    three.mkdir(parents=True)
    (three / "index.js").write_text("module.exports = {};")

    keys = np.zeros((4, len(SMPL_NAMES), 3))
    angles = np.array([0.0, 0.6, 1.0, -0.5])
    for j, parent in enumerate(SMPL_PARENTS[1:], 1):
        keys[:, j] = keys[:, parent] + np.stack([np.cos(angles), np.sin(angles), angles * 0], axis=1)
    cursors = np.arange(-8, 73) / 16
    script = """
        import {createPlayback} from './playback.js';
        const [keys, cursors, jointNames, jointParents] = JSON.parse(process.argv[1]);
        const frames = keys.map(row => ({joints: Object.fromEntries(jointNames.map((n,j) => [n,row[j]]))}));
        const sampled = [false, true].map(enabled => {
            const player = createPlayback({jointNames, jointParents, frames, loop: {enabled}});
            return cursors.map(cursor => Object.values(player.poseAt(cursor).joints));
        });
        console.log(JSON.stringify(sampled));
    """
    output = subprocess.check_output(
        ["node", "--input-type=module", "-e", script, json.dumps([keys.tolist(), cursors.tolist(), SMPL_NAMES, SMPL_PARENTS])],
        cwd=tmp_path, text=True,
    )
    for wrap, actual in zip((False, True), json.loads(output), strict=True):
        expected = sample_joints(keys, SMPL_NAMES, cursors, wrap)
        offsets = expected[:, 1:] - expected[:, SMPL_PARENTS[1:]]
        np.testing.assert_allclose(np.linalg.norm(offsets, axis=-1), 1.0, atol=1e-12, rtol=0)
        np.testing.assert_allclose(expected[8:57:16], keys, atol=1e-12, rtol=0)
        np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-12)
