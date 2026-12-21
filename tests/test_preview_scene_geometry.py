"""Exercise the production JS frame transport and floor anchor with Node."""
import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_inferred_arm_frame_closes_without_a_restart_snap(tmp_path):
    node = shutil.which('node')
    asset = ROOT / 'build/exercise_motion/web-assets/three.module.0.169.0.js'
    if not node or not asset.exists():
        pytest.skip('Requires Node and the locally cached Three.js asset')
    shutil.copyfile(asset, tmp_path / 'three.mjs')
    source = (ROOT / 'exercise_motion_pkg/wear_exact_mesh.js').read_text()
    script = tmp_path / 'orientations.mjs'
    script.write_text('''
import * as THREE from './three.mjs';
import {readFileSync} from 'node:fs';
const scene = new THREE.Scene();
let activeRenderFrame = null, fixedRoot = false;
const getFrameTranslation = () => null;
const toWorldPoint = point => new THREE.Vector3(...point);
let playbackState = {frames: JSON.parse(readFileSync(0, 'utf8')), loopable: false};
''' + source + '''
const run = loopable => {
  playbackState.loopable = loopable;
  return wearBuildStableSidesByFrame().map(s => s.get('left_shoulder->left_elbow').toArray());
};
console.log(JSON.stringify({open:run(false), closed:run(true)}));
''', encoding='utf-8')
    template = json.loads((ROOT / 'tests/fixtures/sequence_stabilization_stance.json').read_text())['joints']
    directions = []
    frames = []
    for phase in np.linspace(0, 2*np.pi, 120, endpoint=False):
        direction = np.array([.5*np.cos(phase), np.sqrt(.75), .5*np.sin(phase)])
        directions.append(direction)
        joints = dict(template)
        joints['left_elbow'] = (np.array(joints['left_shoulder']) + .3*direction).tolist()
        frames.append({'joints': joints})
    result = json.loads(subprocess.run([node, str(script)], input=json.dumps(frames),
                                      capture_output=True, text=True, timeout=30, check=True).stdout)
    from exercise_motion_pkg.temporal_quality import transport_side

    def steps(sides):
        values = []
        for index, side in enumerate(sides):
            axis = directions[index]
            previous = transport_side(np.array(sides[index-1]), directions[index-1], axis)
            values.append(np.rad2deg(np.arctan2(axis @ np.cross(previous, side), previous @ side)))
        return np.abs(values)

    assert steps(result['open'])[0] > 10  # The unclosed transport exhibits the original failure.
    assert steps(result['closed']).max() < 2
    np.testing.assert_allclose(np.linalg.norm(result['closed'], axis=1), 1, atol=1e-12)
    np.testing.assert_allclose(np.sum(np.array(result['closed'])*directions, axis=1), 0, atol=1e-12)


def test_floor_uses_full_rendered_extent_midpoint_and_padding(tmp_path):
    node = shutil.which('node')
    if not node:
        pytest.skip('Requires Node')
    source = (ROOT / 'exercise_motion_pkg/rendering/preview.py').read_text(encoding='utf-8')
    kernel = source[source.index('    function bakedWearFloorCenter()'):source.index('      bakedWearGrid.visible = false;', source.index('    function refreshGroundPlacement()'))] + '    }}'
    bounds_kernel = source[source.index('    function computeBakedWearBounds(frames)'):source.index('    function sanitizedPlaybackSpeed(value)')]
    script = tmp_path / 'floor.js'
    script.write_text('''
const playbackState = {frames: [
 {joints:{pelvis:[1,2,3],hand:[100,2,100]}},
 {joints:{pelvis:[3,2,5],hand:[-100,2,-100]}}
]};
const getFrameRootPoint = frame => ({x:frame.joints.pelvis[0],z:frame.joints.pelvis[2]});
const THREE = {Vector3: class {constructor(x,y,z){Object.assign(this,{x,y,z})}},
 GridHelper: class {constructor(size,divisions){this.geometry={divisions,dispose(){}};this.material={dispose(){}}}}};
const bakedMeshFitPoints = () => [{x:-4,y:0,z:-1},{x:10,y:2,z:3}];
''' + bounds_kernel.replace('{{', '{').replace('}}', '}').replace('{UNIFORM_CAPSULE_RADIUS}', '0.03') + '''
const bakedWearReviewBounds = stableWearReviewBounds({},playbackState.frames);
const renderingBakedWearPayload = true, bakedWearRenderFloorY = 0;
const bakedWearGroundContactMode = 'feet', grid = {};
const bakedWearGrid = {userData:{},geometry:{dispose(){}},position:{set(){}}, quaternion:{identity(){}}, scale:{set(x){this.size=x}}};
const shouldShowBakedWearGrid = () => true;
''' + kernel.replace('{{', '{').replace('}}', '}').replace('{UNIFORM_CAPSULE_RADIUS}', '0.03') + '''
refreshGroundPlacement();
const travel = {...bakedWearFloorCenter(),size:bakedWearGrid.scale.size,divisions:bakedWearGrid.geometry.divisions};
Object.assign(bakedWearReviewBounds.sourceBounds,{minX:0,maxX:1,minZ:0,maxZ:0.5});
refreshGroundPlacement();
console.log(JSON.stringify({travel,stationary:{size:bakedWearGrid.scale.size,divisions:bakedWearGrid.geometry.divisions}}));
''', encoding='utf-8')
    value = json.loads(subprocess.check_output([node, str(script)], text=True, timeout=15))
    assert value['travel'] == {'x': 3, 'z': 1, 'size': 17.5, 'divisions': 70}
    assert value['stationary'] == {'size': 1.25, 'divisions': 5}


def test_contact_side_axes_project_onto_stored_direction(tmp_path):
    """Serialized side hints must follow the material forward authority.

    A fit that refreshes the authored side axis without re-writing the stored
    direction leaves a small but real off-perpendicular pair. The production
    parser must project it exactly as the shared native frame does (and as
    wear_exact_mesh.js already does) instead of rejecting a renderable track.
    """
    node = shutil.which('node')
    asset = ROOT / 'build/exercise_motion/web-assets/three.module.0.169.0.js'
    if not node or not asset.exists():
        pytest.skip('Requires Node and the locally cached Three.js asset')
    shutil.copyfile(asset, tmp_path / 'three.mjs')
    source = (ROOT / 'exercise_motion_pkg/rendering/preview.py').read_text(encoding='utf-8')
    start = source.index('            const sideAxes = source.sideAxes.map((row, frame) => {{')
    end = source.index('            }});', start) + len('            }});')
    block = source[start:end].replace('{{', '{').replace('}}', '}')
    directions = [[0.0, 0.0, 1.0], [0.2873478855663454, 0.0, 0.9578262852211513]]
    side_axes = [[1.0, 0.0, 0.0], [1.0, 0.0, 0.0]]
    script = tmp_path / 'contact-side-axes.mjs'
    script.write_text("""
import * as THREE from './three.mjs';
import {readFileSync} from 'node:fs';
const input = JSON.parse(readFileSync(0, 'utf8'));
const directions = input.directions;
const source = {sideAxes: input.sideAxes};
const side = 'left';
""" + block + """
console.log(JSON.stringify(sideAxes));
""", encoding='utf-8')
    result = json.loads(subprocess.run(
        [node, str(script)], input=json.dumps({'directions': directions, 'sideAxes': side_axes}),
        capture_output=True, text=True, timeout=30, check=True).stdout)

    from exercise_motion_pkg.native_foot_geometry import native_foot_bone_frame
    forward = np.asarray(directions, dtype=float)
    _, expected, _, _ = native_foot_bone_frame(np.zeros_like(forward), forward, np.asarray(side_axes))
    actual = np.asarray(result, dtype=float)
    np.testing.assert_allclose(actual, expected, atol=1e-12)
    np.testing.assert_allclose(np.linalg.norm(actual, axis=1), 1.0, atol=1e-12)
    np.testing.assert_allclose(np.sum(actual * forward, axis=1), 0.0, atol=1e-12)



def test_browser_rolling_sole_branch_matches_python_toe_and_lateral_cases(tmp_path):
    """The browser must pick the same lowest admissible sole point Python owns.

    The production preview has its own JS shoe mesh, so a rolling interval that
    keeps a fixed material point (or flattens the sole) would render a different
    support pose than the optimizer/validation residuals. Compare the exact
    qualified fractional toe-pivot and lateral-tilt cases, and require the
    physical 26-vertex / 48-triangle cage even when the display shell is v4.
    """
    node = shutil.which('node')
    asset = ROOT / 'build/exercise_motion/web-assets/three.module.0.169.0.js'
    if not node or not asset.exists():
        pytest.skip('Requires Node and the locally cached Three.js asset')
    shutil.copyfile(asset, tmp_path / 'three.mjs')
    source = (ROOT / 'exercise_motion_pkg/wear_exact_mesh.js').read_text()
    fixture = json.loads(
        (ROOT / 'tests/fixtures/native_foot_geometry_v1.json').read_text())['reference']
    v1_geometry = fixture['sides']['left']
    v2_geometry = json.loads(json.dumps(v1_geometry))
    v2_geometry['footProfile'] = {
        'version': 2, 'widthMeters': .11,
        'widthMethod': 'model_region_lateral_extent_v1',
        'confidence': 'model-derived',
    }
    poses = [
        {'name': 'toe_pivot',
         'ankle': [0., .02, 0.], 'toe': [.12, -.005, 0.],
         'sideAxis': [0., 0., 1.], 'regionRole': 'forefoot', 'normal': [0., 1., 0.]},
        {'name': 'lateral_tilt',
         'ankle': [0., .02, 0.], 'toe': [.134302, .02, 0.],
         'sideAxis': [.35, 0., .9367], 'regionRole': 'forefoot', 'normal': [0., 1., 0.]},
    ]
    cases = [
        {**pose, 'geometry': geometry, 'geometryName': name}
        for name, geometry in (('v1', v1_geometry), ('v2', v2_geometry))
        for pose in poses
    ]
    script = tmp_path / 'lowest_sole.mjs'
    script.write_text("""
import * as THREE from './three.mjs';
import {readFileSync} from 'node:fs';
const scene = new THREE.Scene();
let activeRenderFrame = null, fixedRoot = false;
const getFrameTranslation = () => null;
const toWorldPoint = point => new THREE.Vector3(...point);
let playbackState = {frames: [], loopable: false};
""" + source + """
const payload = JSON.parse(readFileSync(0, 'utf8'));
const result = payload.cases.map(item => {
  const ankle = new THREE.Vector3(...item.ankle);
  const toe = new THREE.Vector3(...item.toe);
  const side = new THREE.Vector3(...item.sideAxis);
  const normal = new THREE.Vector3(...item.normal);
  const bone = toe.clone().sub(ankle);
  const forward = bone.clone().normalize();
  const up = new THREE.Vector3().crossVectors(side.clone().addScaledVector(
    forward, -side.dot(forward)).normalize(), forward).normalize();
  const mesh = wearPhysicalShoeMesh(
    ankle, toe, {forward, side, up}, 1., item.geometry);
  const lowest = wearLowestRegionSolePoint(
    mesh, ankle, toe, side, item.regionRole, normal);
  const display = wearMeshData();
  wearShoe(display, ankle, toe, {forward, side, up}, 1.,
    'primary', null, null, null,
    {forward: forward.toArray(), side: side.toArray()}, item.geometry);
  const triangles = m => m.faces.reduce(
    (sum, face) => sum + (face.indices.length === 4 ? 2 : 1), 0);
  return {
    point: lowest ? lowest.toArray() : null,
    triangleCount: triangles(mesh),
    vertexCount: mesh.vertices.length,
    displayTriangleCount: triangles(display),
  };
});
console.log(JSON.stringify(result));
""", encoding='utf-8')
    result = json.loads(subprocess.run(
        [node, str(script)], input=json.dumps({'cases': cases}),
        capture_output=True, text=True, timeout=30, check=True).stdout)

    from exercise_motion_pkg.contact_interpolation import (
        native_lowest_admissible_sole_point)

    for case, browser in zip(cases, result):
        assert browser['triangleCount'] == 48, case['geometryName']
        assert browser['vertexCount'] == 26, case['geometryName']
        if case['geometryName'] == 'v2':
            # The agreed v4 display shell stays separate from the physical cage.
            assert browser['displayTriangleCount'] > browser['triangleCount']
        else:
            assert browser['displayTriangleCount'] == browser['triangleCount']
        expected, normal = native_lowest_admissible_sole_point(
            np.asarray(case['ankle'], dtype=float),
            np.asarray(case['toe'], dtype=float),
            np.asarray(case['sideAxis'], dtype=float),
            {'surfaceNormal': case['normal'], 'regionRole': case['regionRole']},
            case['geometry'], 1.)
        np.testing.assert_allclose(browser['point'], expected, atol=1e-9,
                                   err_msg=case['name'] + ' ' + case['geometryName'])
        np.testing.assert_allclose(
            float(np.dot(browser['point'], normal)), float(np.dot(expected, normal)),
            atol=1e-9, err_msg=case['name'] + ' ' + case['geometryName'])
