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


def _recorded_review(directory, loop=True):
    import hashlib
    from exercise_motion_v2.render.review import write_review

    frames = [{"sourceFrameIndex": i, "sourceTimeSec": i / 10} for i in [51, 52, 52, 53]]
    cursors = [0, 1, 2, 3] + ([3.25, 3.5, 3.75, 3.9, 0, 1] if loop else [])
    files, hashes = {}, {}
    for view in ("front", "side", "top"):
        for i, cursor in enumerate(cursors):
            key = f"{view}{i:02}"
            data = f"{view}-{cursor}".encode()
            (directory / (key + ".png")).write_bytes(data)
            hashes[key] = hashlib.sha256(data).hexdigest()
            files[key + ".png"] = {"view": view, "cursor": cursor, "sha256": hashes[key]}
    (directory / "manifest.json").write_text(json.dumps(files))
    (directory / "images.json").write_text(json.dumps({"hashes": hashes, "cursors": cursors}))
    payload = {"fps": 10, "frames": frames, "loop": {"enabled": loop}}
    return write_review(directory, payload), payload


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js required to execute the review controls")
@pytest.mark.parametrize("loop", [False, True])
def test_review_controls_track_source_exposures_and_playback_clock(tmp_path, loop):
    page, _ = _recorded_review(tmp_path, loop)
    player = page.read_text().split('<script type="module">')[1].split('</script>')[0]
    harness = """
        import assert from 'node:assert/strict';
        const elements = {};
        const document = {getElementById(id){return elements[id] ??= {value:'1'};}};
        class Image {}
        const performance = {now:()=>0};
        let callback;
        function requestAnimationFrame(fn){callback=fn; return 0;}
        function cancelAnimationFrame(){callback=null;}
    """
    checks = """
        const at=i=>{
          assert.equal(Number(seek.value),i);
          for(const view of views)assert.equal(el(view).src,view+String(i).padStart(2,'0')+'.png');
        };
        el('half').onclick();at(2);assert.match(el('position').textContent,/source 52/);
        el('pin').onclick();el('last').onclick();at(3);swap.onclick();at(2);swap.onclick();at(3);
        if(loop){
          el('seam').onclick();play.onclick();
          callback(251);at(4);callback(501);at(5);callback(751);at(6);callback(901);at(7);
          assert.match(el('position').textContent,/source 53.*→ source 51/);
          callback(1000);at(8);callback(2000);at(9);callback(3000);at(2);
          el('prev').onclick();at(1);assert.equal(callback,null);
        }else{
          play.onclick();callback(0);at(0);callback(299);at(2);callback(300);at(3);
          assert.equal(callback,null);
        }
    """
    subprocess.run(["node", "--input-type=module", "-e", harness + player + checks], check=True)


def test_review_rejects_mismatched_clocks_or_changed_captures(tmp_path):
    from exercise_motion_v2.render.review import write_review

    _, payload = _recorded_review(tmp_path)
    path = tmp_path / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["side05.png"]["cursor"] = 3.6
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="inconsistent playback clock"):
        write_review(tmp_path, payload)
    (tmp_path / "front00.png").write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed playback capture"):
        write_review(tmp_path, payload)
