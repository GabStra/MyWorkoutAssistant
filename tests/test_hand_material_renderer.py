"""Exercise the actual hand mesh, not a second approximation of its profile."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.rig_playback import decode_rig
from exercise_motion_pkg.equipment_constraints import (
    displayed_equipment_joints, production_hand_surface, triangle_capsule_axis_distance,
    triangle_capsule_axis_distances,
    convex_surface_contains,
)


ROOT = Path(__file__).resolve().parents[1]


def test_nonhand_clearance_does_not_inherit_grasp_overlap_permission(monkeypatch):
    from exercise_motion_pkg.equipment_constraints import sampled_nonhand_object_clearance

    vertices = np.array([[[0., -1., -1.], [0., 1., -1.], [0., 0., 1.]]])
    triangle = np.array([[0, 1, 2]])
    monkeypatch.setattr(
        "exercise_motion_pkg.body_surface_geometry.body_surface_primitive_meshes",
        lambda *_args, **_kwargs: {
            "wearSegment:left_wrist->left_hand": {"vertices": vertices, "triangles": triangle},
            "wearSegment:left_elbow->left_wrist": {
                "vertices": vertices + [.15, 0., 0.], "triangles": triangle},
        },
    )
    shared = {
        "geometryProvenance": "inferred", "inferenceBasis": "test capsule",
        "inferredGrasp": {"contactMeshOverlapAllowed": True},
        "poses": [{"translation": [0., 0., 0.], "quaternionXYZW": [0., 0., 0., 1.]},
                  {"translation": [.1, 0., 0.], "quaternionXYZW": [0., 0., 0., 1.]}],
        "solidGeometry": {
            "version": 1, "provenance": "inferred", "inferenceBasis": "test capsule",
            "capsules": [{"start": [0., 0., 0.], "end": [0., 0., 0.], "radiusMeters": .1}],
        },
    }
    payload = {
        "equipmentConstraints": {"sharedObject": shared}, "renderFloorY": -.08,
        "frames": [{"joints": {"left_shoulder": [0., 0., 0.], "right_shoulder": [1., 0., 0.]}}],
    }
    margins = sampled_nonhand_object_clearance(payload, np.zeros((1, 2, 3)), [], [0.])
    assert margins["objectNonHandSurface:0"] == pytest.approx([.05])
    assert margins["objectFloor:0"] == pytest.approx([-.02])
    escape = {}
    margins = sampled_nonhand_object_clearance(
        payload, np.zeros((1, 2, 3)), [], [1.], escape_directions_out=escape)
    assert margins["objectNonHandSurface:0"] == pytest.approx([-.05])
    assert list(escape) == [(0, "wearSegment:left_elbow->left_wrist")]
    np.testing.assert_allclose(next(iter(escape.values())), [[-.05, 0., 0.]])


def test_playback_arm_surface_is_independent_of_requested_cursor_batch(tmp_path):
    from exercise_motion_pkg.body_surface_geometry import (
        body_surface_primitive_meshes, playback_arm_surface_binding)

    rig = json.loads((ROOT / "motion-renderer/src/test/resources/fixed-rig-parity.json")
                     .read_text())["rig"]
    names = rig["jointNames"]
    rest = decode_rig(rig, rig["coordinates"])[0]
    keys = np.repeat(rest[None], 3, axis=0)
    keys[1, names.index("left_wrist")] += [.06, -.03, .04]
    keys[2, names.index("left_wrist")] += [-.02, .03, -.06]
    frames = [{"joints": dict(zip(names, row))} for row in keys]
    cursors = np.array([0., .3, 1.8, 2.7])
    first = np.floor(cursors).astype(int)
    alpha = (cursors - first)[:, None, None]
    points = (1. - alpha) * keys[first] + alpha * keys[(first + 1) % len(keys)]
    mesh_id = "wearSegment:left_elbow->left_wrist"

    def vertices(indices):
        samples = points[indices]
        binding = playback_arm_surface_binding(
            frames, samples, names, cursors[indices], wrap=True)
        return body_surface_primitive_meshes(samples, names, binding=binding)[mesh_id]["vertices"]

    np.testing.assert_allclose(vertices([3, 1]), vertices(slice(None))[[3, 1]], atol=1e-12)
    np.testing.assert_allclose(vertices([1]), vertices(slice(None))[[1]], atol=1e-12)

    three = ROOT / "build/exercise_motion/web-assets/three.module.0.169.0.js"
    if not shutil.which("node") or not three.is_file():
        pytest.fail("Node and cached production Three.js required for arm parity")
    script = tmp_path / "arm.mjs"
    script.write_text("""
import fs from 'node:fs';
const THREE = await import('data:text/javascript;base64,'+fs.readFileSync(process.argv[2]).toString('base64'));
const source = fs.readFileSync(process.argv[3],'utf8');
const kernel = source.slice(0,source.indexOf('    function wearColor('));
const preview = fs.readFileSync(process.argv[5],'utf8');
const boneInterpolation = preview.slice(preview.indexOf('    function interpolateBoneSides('),
  preview.indexOf('    function interpolateFrameSourceMapping(')).replaceAll('{{','{').replaceAll('}}','}');
const run = new Function('THREE','scene','playbackState','cursors','samples',kernel+boneInterpolation+`
let activeRenderFrame;
const fixedRoot = false;
const getFrameTranslation = () => null;
const toWorldPoint = p => new THREE.Vector3(...p);
const wearApplyExportedSoleSides = () => {};
const track = wearBuildStableSidesByFrame();
const axes = wearBuildStableBodyAxesByFrame();
wearBindClipDimensions(playbackState.frames);
const original = wearSegment;
let segments = [];
wearSegment = function(...args) {
  const first = args[0].vertices.length;
  original(...args);
  segments.push(args[0].vertices.slice(first).map(v => v.toArray()));
};
return cursors.map((cursor, i) => {
  const first = Math.floor(cursor), next = (first+1)%track.length, alpha = cursor-first;
  const sides = new Map([...track[first]].map(([k,v]) =>
    [k,track[next].has(k) ? v.clone().lerp(track[next].get(k),alpha).normalize() : v]));
  const exported = alpha === 0 ? playbackState.frames[first].boneSides
    : interpolateBoneSides(playbackState.frames[first],playbackState.frames[next],samples[i],alpha);
  for (const [k,v] of Object.entries(exported ?? {})) {
    if (k.includes('_elbow->')) sides.set(k,new THREE.Vector3(...v));
  }
  const joints = Object.fromEntries(Object.entries(samples[i]).map(([k,v])=>[k,new THREE.Vector3(...v)]));
  segments = [];
  wearBuildHumanoid(joints,sides,axes[first]);
  return segments[wearLimbs.findIndex(([a,b]) => a==='left_elbow' && b==='left_wrist')];
});
`);
const input = JSON.parse(fs.readFileSync(process.argv[4]));
console.log(JSON.stringify(run(THREE,new THREE.Scene(),
  {frames:input.frames,loopable:true},input.cursors,input.samples)));
""")
    data = tmp_path / "arm.json"
    for exported in (False, True):
        serial_frames = [{"joints": dict(zip(names, row.tolist()))} for row in keys]
        if exported:
            axis = keys[:, names.index("left_wrist")] - keys[:, names.index("left_elbow")]
            lateral = np.cross(axis, [.3, .7, .2])
            lateral /= np.linalg.norm(lateral, axis=1, keepdims=True)
            for frame, serial_frame, side in zip(frames, serial_frames, lateral, strict=True):
                frame["boneSides"] = serial_frame["boneSides"] = {
                    "left_elbow->left_wrist": side.tolist()}
        data.write_text(json.dumps(dict(
            frames=serial_frames, cursors=cursors.tolist(),
            samples=[dict(zip(names, row.tolist())) for row in points])))
        actual = json.loads(subprocess.check_output(
            ["node", str(script), str(three), str(ROOT / "exercise_motion_pkg/wear_exact_mesh.js"),
             str(data), str(ROOT / "exercise_motion_pkg/rendering/preview.py")], text=True, timeout=30))
        np.testing.assert_allclose(actual, vertices(slice(None)), atol=1e-10)


def test_object_axis_contact_obstruction_and_explicit_surface_alternative():
    from exercise_motion_pkg.equipment_constraints import (
        grasp_object_surface_preflight, contact_capsule_overlap_allowed)
    shared = dict(
        attachmentToleranceMeters=.005,
        localContacts={"left": [-.1, 0, 0], "right": [.1, 0, 0]},
        solidGeometry=dict(version=1, provenance="inferred", inferenceBasis="synthetic",
            capsules=[dict(start=[-.2, 0, 0], end=[.2, 0, 0], radiusMeters=.012)]))
    report = grasp_object_surface_preflight(shared)
    assert report["provenInfeasible"]
    assert report["contacts"]["left"]["unavoidablePenetrationLowerBoundMeters"] == pytest.approx(.007)
    shared["inferredGrasp"] = dict(
        contactMeshOverlapAllowed=True,
        contacts={"left": {"side": "left"}, "right": {"side": "right"}})
    permitted = grasp_object_surface_preflight(shared)
    assert not permitted["provenInfeasible"] and permitted["objectContactsCompatible"]
    assert contact_capsule_overlap_allowed(shared, "left", shared["solidGeometry"]["capsules"][0])
    assert not contact_capsule_overlap_allowed(shared, "unknown", shared["solidGeometry"]["capsules"][0])
    assert not contact_capsule_overlap_allowed(shared, "left", dict(
        start=[2, 0, 0], end=[3, 0, 0], radiusMeters=.1))
    del shared["inferredGrasp"]
    # A deliberate alternative hypothesis, not a measured contact or a fit.
    shared["localContacts"] = {"left": [-.1, .012, 0], "right": [.1, .012, 0]}
    alternative = grasp_object_surface_preflight(shared)
    assert not alternative["provenInfeasible"]
    assert alternative["objectContactsOnSurface"]
    assert not alternative["feasibilityEstablished"]
    # A point on one capsule boundary may still lie inside another solid.
    shared["solidGeometry"]["capsules"].append(dict(
        start=[-.1, .012, 0], end=[-.1, .012, 0], radiusMeters=.02))
    assert grasp_object_surface_preflight(shared)["provenInfeasible"]


def test_closed_hand_containment_rejects_surface_only_false_clearance():
    surface = production_hand_surface(
        [0, 0, 0], [0, .085, 0], [1, 0, 0],
        hand_length=.085, forearm_length=.25)
    vertices, triangles = surface["vertices"], surface["triangles"]
    center = vertices.mean(axis=0)
    radius = 1e-5
    # Controlled counterexample: every triangle clears this interior sphere.
    distances = triangle_capsule_axis_distances(vertices[triangles], center, center)
    assert distances.min() > radius
    np.testing.assert_array_equal(
        convex_surface_contains(vertices, triangles, [center, [1, 1, 1]]),
        [True, False])
    from scipy.spatial.transform import Rotation
    rotation = Rotation.from_rotvec([.31, -.72, .19])
    transformed = rotation.apply(vertices) + [2, -3, 4]
    np.testing.assert_array_equal(
        convex_surface_contains(
            np.stack([vertices, transformed]), triangles,
            np.stack([[center], [rotation.apply(center) + [2, -3, 4]]])),
        [[True], [True]])
    with pytest.raises(ValueError, match="closed indexed"):
        convex_surface_contains(vertices, triangles[:-1], [center])
    deformed = vertices.copy()
    deformed[16] = center
    with pytest.raises(ValueError, match="convex|interior"):
        convex_surface_contains(deformed, triangles, [center])


def test_source_bound_inferred_surface_consumers(tmp_path):
    import copy
    from exercise_motion_pkg.equipment_constraints import (
        bind_inferred_grasp, equipment_attachment_points, inferred_hand_lateral,
        validate_grip)
    rig = json.loads((ROOT / "motion-renderer/src/test/resources/fixed-rig-parity.json")
                     .read_text())["rig"]
    joints = dict(zip(rig["jointNames"], decode_rig(rig, rig["coordinates"])[0].tolist()))
    for side, sign in (("left", 1), ("right", -1)):
        for name, point in {"shoulder": [sign*.2, 1, 0],
                            "elbow": [sign*.3, .7, 0],
                            "wrist": [sign*.2, .5, .1],
                            "hand": [sign*.2, .4, .1]}.items():
            joints[f"{side}_{name}"] = point
    names = list(joints)
    points = np.asarray([list(joints.values())]*2)
    binding = {key: "a"*64 for key in
               ("sourceVideoSha256", "candidateSha256", "clockSha256")}
    pair = ["left_wrist", "right_wrist"]
    payload = {
        "sourceObjectBinding": binding,
        "frames": [dict(joints=copy.deepcopy(joints), sourceFrameIndex=i,
                        sourceTimeSec=i/30, poseConfidence=0.) for i in range(2)],
        "equipmentConstraints": dict(
            handRelationship="rigid_pair", available=True, endpointPair=pair,
            distanceMeters=.4, toleranceMeters=.001,
            sharedObject=dict(
                geometryProvenance="inferred", inferenceBasis="synthetic test",
                poses=[dict(translation=[0, 0, 0], quaternionXYZW=[0, 0, 0, 1])]*2,
                localContacts={name: joints[name] for name in pair},
                attachmentToleranceMeters=.001,
                solidGeometry=dict(version=1, provenance="inferred",
                    inferenceBasis="synthetic test",
                    capsules=[dict(start=[4, 0, 0], end=[4, 1, 0], radiusMeters=.01)])))}
    original = copy.deepcopy(payload)
    contacts = {name: dict(side=side, triangle=0, barycentric=[.2, .3, .5])
                for name, side in zip(pair, ("left", "right"))}
    bound = bind_inferred_grasp(payload, contacts,
        orientation_uncertainty_radians=np.pi, contact_uncertainty_meters=.02)
    assert payload == original
    assert bound["frames"] == original["frames"]  # includes occluded confidence
    anchors = equipment_attachment_points(bound, points, names)
    assert not np.allclose(anchors[pair[0]], points[:, names.index(pair[0])])
    shared = bound["equipmentConstraints"]["sharedObject"]
    shared["localContacts"] = {name: value[0].tolist() for name, value in anchors.items()}
    bound["equipmentConstraints"]["distanceMeters"] = float(
        np.linalg.norm(anchors[pair[0]][0] - anchors[pair[1]][0]))
    report = validate_grip(points, names, bound["equipmentConstraints"],
        cursors=np.arange(2), frame_count=2, source_binding=binding,
        display_shoulder_width=.4, payload=bound)
    assert report["attachment"]["maximumErrorMeters"] < 1e-12
    assert not report["passed"]  # no false continuous/containment certificate
    assert report["solidContact"]["surfaceChecks"] > 0
    for key in ("sourceObjectBinding", "frames"):
        invalid = copy.deepcopy(bound)
        if key == "sourceObjectBinding":
            invalid[key]["clockSha256"] = "b"*64
        else:
            invalid[key][1]["sourceTimeSec"] += .001
        with pytest.raises(ValueError, match="mismatch"):
            equipment_attachment_points(invalid, points, names)
    invalid = copy.deepcopy(bound)
    invalid["equipmentConstraints"]["sharedObject"]["inferredGrasp"]["contacts"][pair[0]][
        "barycentric"] = [-1, 1, 1]
    with pytest.raises(ValueError, match="barycentric"):
        equipment_attachment_points(invalid, points, names)
    degenerate = copy.deepcopy(joints)
    degenerate["left_elbow"] = ((np.asarray(joints["left_shoulder"])
                               + joints["left_wrist"])/2).tolist()
    with pytest.raises(ValueError, match="bend plane"):
        inferred_hand_lateral(degenerate, "left")
    # Execute the renderer's real inference function and compare both hands.
    three = ROOT / "build/exercise_motion/web-assets/three.module.0.169.0.js"
    if not shutil.which("node") or not three.is_file():
        pytest.fail("Node and cached production Three.js required for inference parity")
    script = tmp_path / "inferred.mjs"
    script.write_text("""
import fs from 'node:fs';
const THREE = await import('data:text/javascript;base64,'+fs.readFileSync(process.argv[2]).toString('base64'));
const source = fs.readFileSync(process.argv[3],'utf8');
const fn = source.slice(source.indexOf('    function wearApplyInferredGraspSides('),
                        source.indexOf('    function updateWearExactMesh('));
const kernel = source.slice(0,source.indexOf('    function wearColor('));
const api = new Function('THREE','scene',kernel+fn+
  ';return {apply:wearApplyInferredGraspSides,build:wearBuildHumanoid,contacts:wearGraspContactPoints};')(THREE,new THREE.Scene());
const input = JSON.parse(process.argv[4]);
const joints = Object.fromEntries(Object.entries(input.joints).map(([k,v])=>[k,new THREE.Vector3(...v)]));
const sides = new Map(); api.apply(joints,sides,input.grasp);
const anchors = api.contacts(api.build(joints,sides),input.grasp);
console.log(JSON.stringify({
  axes:Object.fromEntries([...sides].map(([k,v])=>[k,v.toArray()])),
  anchors:Object.fromEntries(Object.entries(anchors).map(([k,v])=>[k,v.toArray()]))
}));
""")
    actual = json.loads(subprocess.check_output([
        "node", str(script), str(three), str(ROOT/"exercise_motion_pkg/wear_exact_mesh.js"),
        json.dumps(dict(joints=joints, grasp=shared["inferredGrasp"]))],
        text=True, timeout=30))
    for side in ("left", "right"):
        np.testing.assert_allclose(actual["axes"][f"{side}_wrist->{side}_hand"],
                                   inferred_hand_lateral(joints, side), atol=1e-12)
        np.testing.assert_allclose(actual["anchors"][f"{side}_wrist"],
                                   anchors[f"{side}_wrist"][0], atol=1e-12)


def test_hand_material_twist_rotates_mesh_without_moving_endpoints(tmp_path):
    three = ROOT / "build/exercise_motion/web-assets/three.module.0.169.0.js"
    if not shutil.which("node") or not three.is_file():
        pytest.skip("Requires Node and cached production Three.js")
    rig = json.loads((ROOT / "motion-renderer/src/test/resources/fixed-rig-parity.json").read_text())["rig"]
    points = decode_rig(rig, rig["coordinates"])[0]
    joints = dict(zip(rig["jointNames"], points.tolist()))
    for side in ("left", "right"):
        wrist = np.asarray(joints[f"{side}_wrist"])
        joints[f"{side}_hand"] = (wrist + [0, .085, 0]).tolist()
    data = tmp_path / "joints.json"
    data.write_text(json.dumps(joints))
    script = tmp_path / "hand.mjs"
    script.write_text("""
import fs from 'node:fs';
const THREE = await import('data:text/javascript;base64,' + fs.readFileSync(process.argv[2]).toString('base64'));
const source = fs.readFileSync(process.argv[3], 'utf8');
const kernel = source.slice(0, source.indexOf('    function wearColor('));
const api = new Function('THREE', 'scene', kernel + `
const triangle = {handContactVolumes:[{
  name:"test", vertices:[new THREE.Vector3(-2,-2,0), new THREE.Vector3(2,-2,0),
    new THREE.Vector3(0,2,0)], faces:[[0,1,2]]
}]};
const capsule = (start,end,radius) => ({start:new THREE.Vector3(...start),
  end:new THREE.Vector3(...end),radius});
const cases = {
  piercing:capsule([0,0,-1],[0,0,1],.01),
  interiorSphere:capsule([0,0,.005],[0,0,.005],.01),
  edge:capsule([0,-3,.005],[0,-1,.005],.01),
  beyondEnd:capsule([0,0,1],[0,0,.5],.01),
  tangent:capsule([0,0,.01],[0,0,.01],.01)
};
const geometryCases = Object.fromEntries(Object.entries(cases).map(([name,value]) =>
  [name,wearHandSolidEvidence(triangle,[value])]));
const distanceCases = Array.from({length:32}, (_,i) => {
  const rotation = new THREE.Quaternion().setFromEuler(new THREE.Euler(i*.17,i*.31,-i*.23));
  const shift = new THREE.Vector3(i*.07,-i*.03,i*.11);
  const transform = v => new THREE.Vector3(...v).applyQuaternion(rotation).add(shift);
  const points = [[-2,-2,0],[2,-2,0],[0,2,0],
    [Math.sin(i)*3,Math.cos(i)*3,-.4],
    [Math.cos(i*.7)*3,Math.sin(i*.7)*3,.6]].map(transform);
  return {points:points.map(p=>p.toArray()), distance:wearTriangleCapsuleDistance(...points)};
});
const invalidTopology = wearHandSolidEvidence({handContactVolumes:[{
  ...triangle.handContactVolumes[0],faces:[[0,1,9]]
}]},[cases.beyondEnd]);
const original = wearSegment;
let hands = [];
wearSegment = function(...args) {
  const first = args[0].vertices.length;
  original(...args);
  if (args[13] === true) hands.push({
    start: args[1].toArray(), end: args[2].toArray(),
    vertices: args[0].vertices.slice(first).map(v => v.toArray())
  });
};
return (joints, sides) => {
  hands = [];
  const mesh = wearBuildHumanoid(joints, sides);
  const point = mesh.handContactVolumes[0].vertices[0];
  const center = mesh.handContactVolumes[0].vertices.reduce(
    (sum,v) => sum.add(v), new THREE.Vector3()).multiplyScalar(
      1 / mesh.handContactVolumes[0].vertices.length);
  const far = new THREE.Vector3(100, 100, 100);
  return {
    hands,
    surfaces: mesh.handContactVolumes.map(hand => ({
      vertices: hand.vertices.map(v => v.toArray()),
      triangles: hand.faces.flatMap(face => face.slice(1,-1).map((_,i) =>
        [face[0],face[i+1],face[i+2]]))
    })),
    geometryCases, invalidTopology, distanceCases,
    collision: wearHandSolidEvidence(mesh, [{start:point, end:point, radius:.01}]),
    contained: wearHandSolidEvidence(mesh, [{start:center, end:center, radius:.00001}]),
    permitted: wearHandSolidEvidence(mesh, [{start:center, end:center, radius:.00001}], {
      inferredGrasp:{contactMeshOverlapAllowed:true,contacts:{left:{side:"left"}}},
      localContacts:{left:center.toArray()},
      solidGeometry:{capsules:[{start:center.toArray(),end:center.toArray(),radiusMeters:.00001}]}
    }),
    clear: wearHandSolidEvidence(mesh, [{start:far, end:far, radius:.01}])
  };
};`)(THREE, new THREE.Scene());
const input = JSON.parse(fs.readFileSync(process.argv[4]));
const joints = Object.fromEntries(Object.entries(input).map(([k,v])=>[k,new THREE.Vector3(...v)]));
const output = [[1,0,0],[0,0,1]].map(axis => api(joints, new Map(
  ['left','right'].map(side=>[side+'_wrist->'+side+'_hand',new THREE.Vector3(...axis)]))));
const seam = new THREE.Vector3(.1,0,0).applyQuaternion(
  new THREE.Quaternion(0,0,1,0).slerp(new THREE.Quaternion(0,0,0,1),.5)).toArray();
console.log(JSON.stringify({output, seam, joints:Object.fromEntries(Object.entries(joints).map(([k,v])=>[k,v.toArray()]))}));
""")
    actual = json.loads(subprocess.check_output(
        ["node", str(script), str(three), str(ROOT / "exercise_motion_pkg/wear_exact_mesh.js"), str(data)],
        text=True, timeout=30))
    assert actual["joints"] == joints
    np.testing.assert_allclose(actual["seam"], [0, .1, 0], atol=1e-12)
    before, after = [item["hands"] for item in actual["output"]]
    for item in actual["output"]:
        assert item["collision"]["status"] == "penetration_witness"
        assert item["collision"]["maximumVertexPenetration"] == pytest.approx(.01)
        assert item["clear"]["status"] == "unresolved"
        assert not item["clear"]["passed"]
        assert item["clear"]["surfaceChecks"] > 0
        assert item["clear"]["containmentEstablished"]
        assert item["contained"]["containmentEstablished"]
        assert item["contained"]["containmentWitness"]["hand"] == "left_hand"
        assert item["contained"]["status"] == "penetration_witness"
        assert item["contained"]["maximumSurfacePenetration"] == 0
        assert item["contained"]["maximumVertexPenetration"] == 0
        assert not item["contained"]["completeNonpenetrationEstablished"]
        assert item["contained"]["maximumUnpermittedPenetration"] > 0
        assert item["permitted"]["maximumUnpermittedPenetration"] == 0
        assert item["permitted"]["containmentWitness"] is not None
        assert not item["permitted"]["passed"]  # permission is not whole-motion approval
        cases = item["geometryCases"]
        for name in ("piercing", "interiorSphere", "edge"):
            assert cases[name]["maximumVertexPenetration"] == 0
            assert cases[name]["status"] == "penetration_witness"
            assert cases[name]["maximumSurfacePenetration"] > 0
            assert cases[name]["surfaceWitness"]["faceIndex"] == 0
        assert cases["piercing"]["maximumSurfacePenetration"] == pytest.approx(.01)
        assert cases["interiorSphere"]["maximumSurfacePenetration"] == pytest.approx(.005)
        for name in ("beyondEnd", "tangent"):
            assert cases[name]["maximumSurfacePenetration"] == 0
            assert cases[name]["status"] == "unresolved"
            assert not cases[name]["completeNonpenetrationEstablished"]
        assert item["invalidTopology"]["invalidGeometry"]
        assert not item["invalidTopology"]["passed"]
    # Compare every production vertex and face, not only endpoints or a proxy.
    for axis, item in zip(([1, 0, 0], [0, 0, 1]), actual["output"]):
        for side, segment, surface in zip(("left", "right"), item["hands"], item["surfaces"]):
            expected = production_hand_surface(
                segment["start"], segment["end"], axis, hand_length=.085,
                forearm_length=np.linalg.norm(
                    np.asarray(joints[f"{side}_wrist"])-joints[f"{side}_elbow"]))
            np.testing.assert_allclose(expected["vertices"], surface["vertices"], atol=1e-12)
            np.testing.assert_array_equal(expected["triangles"], surface["triangles"])
    triangle = [[-2, -2, 0], [2, -2, 0], [0, 2, 0]]
    for case in actual["output"][0]["distanceCases"]:
        assert triangle_capsule_axis_distance(
            case["points"][:3], *case["points"][3:]) == pytest.approx(
                case["distance"], abs=1e-12)
    cases = actual["output"][0]["distanceCases"]
    coordinates = np.asarray([case["points"] for case in cases])
    np.testing.assert_allclose(triangle_capsule_axis_distances(
        coordinates[:, :3], coordinates[:, 3], coordinates[:, 4]),
        [case["distance"] for case in cases], atol=1e-12)
    for name, start, end in (
            ("piercing", [0, 0, -1], [0, 0, 1]),
            ("interiorSphere", [0, 0, .005], [0, 0, .005]),
            ("edge", [0, -3, .005], [0, -1, .005]),
            ("beyondEnd", [0, 0, 1], [0, 0, .5]),
            ("tangent", [0, 0, .01], [0, 0, .01])):
        distance = triangle_capsule_axis_distance(triangle, start, end)
        assert max(0., .01-distance) == pytest.approx(
            actual["output"][0]["geometryCases"][name]["maximumSurfacePenetration"])
    assert len(before) == len(after) == 2
    rotation = np.array([[0, 0, -1], [0, 1, 0], [1, 0, 0]])
    for a, b in zip(before, after):
        np.testing.assert_array_equal(a["start"], b["start"])
        np.testing.assert_array_equal(a["end"], b["end"])
        origin = np.asarray(a["start"])
        expected = (np.asarray(a["vertices"]) - origin) @ rotation.T + origin
        np.testing.assert_allclose(b["vertices"], expected, atol=1e-12)
        assert not np.allclose(a["vertices"], b["vertices"])
    # Controlled real-builder replay: hand segment centers are translated,
    # while the input anchors (used by attachment validation) are unchanged.
    shoulder_span = np.asarray(joints["left_shoulder"]) - joints["right_shoulder"]
    names = list(joints)
    displayed = displayed_equipment_joints(
        np.asarray([list(joints.values())]), names, np.linalg.norm(shoulder_span))[0]
    for side, sign, hand in zip(("left", "right"), (1, -1), before):
        np.testing.assert_allclose(hand["start"], displayed[names.index(f"{side}_wrist")])
        np.testing.assert_allclose(hand["end"], displayed[names.index(f"{side}_hand")])
        np.testing.assert_allclose(
            np.asarray(hand["start"]) - joints[f"{side}_wrist"],
            shoulder_span * .075 * sign, atol=1e-12)


def test_solid_transform_clock_and_unresolved_surface_contact():
    from exercise_motion_pkg.equipment_constraints import (
        sample_shared_object_points, shared_object_solid_primitives, validate_grip)
    shared = {
        "geometryProvenance": "inferred", "inferenceBasis": "synthetic symmetry",
        "poses": [
            {"translation": [0, 0, 0], "quaternionXYZW": [0, 0, 0, 1]},
            {"translation": [2, 0, 0], "quaternionXYZW": [0, 0, 1, 0]}],
        "localContacts": {"left_wrist": [-.1, 0, 0], "right_wrist": [.1, 0, 0]},
        "attachmentToleranceMeters": .001,
        "solidGeometry": {
            "version": 1, "provenance": "inferred", "inferenceBasis": "synthetic capsule",
            "capsules": [{"start": [-.1, 0, 0], "end": [.1, 0, 0], "radiusMeters": .02}]},
    }
    primitive = shared_object_solid_primitives(shared)[0]
    local = {"a": primitive["start"], "b": primitive["end"]}
    sampled = sample_shared_object_points(shared, [0, .5, 1, 1.5, 2], local, wrap=True)
    np.testing.assert_allclose(sampled["b"][1], [1, .1, 0], atol=1e-12)
    np.testing.assert_allclose(sampled["b"][3], [1, .1, 0], atol=1e-12)
    np.testing.assert_allclose(sampled["b"][0], sampled["b"][4])
    with pytest.raises(ValueError, match="outside"):
        sample_shared_object_points(shared, [1.5], local)
    names = ["left_wrist", "right_wrist", "left_shoulder", "right_shoulder"]
    points = np.array([[[-.1, 0, 0], [.1, 0, 0], [-.2, 1, 0], [.2, 1, 0]]])
    constraint = {
        "handRelationship": "rigid_pair", "available": True, "distanceMeters": .2,
        "toleranceMeters": .001, "endpointPair": names[:2], "sharedObject": shared}
    report = validate_grip(points, names, constraint, cursors=[0], frame_count=2,
                           display_shoulder_width=.4)
    assert report["attachment"]["passed"]
    assert not report["passed"]
    assert report["solidContact"]["status"] == "unresolved"
    assert report["solidContact"]["maximumDisplayedAnchorErrorMeters"] == pytest.approx(.03)
