// Fixed-rig playback: forward kinematics over axis-angle coordinates with limited quaternion
// Hermite interpolation (payload.fixedRig, interpolation "limited_quaternion_hermite_v1/v2").
// Port of the legacy rigSpline/rigHermite/interpolateFixedRig; contact solving lives in contact.js.
import * as THREE from "three";

const dot = (a, b) => a.reduce((sum, v, i) => sum + v * b[i], 0);
const norm = v => Math.hypot(...v);
const HERMITE = ["limited_quaternion_hermite_v1", "limited_quaternion_hermite_v2"];

function axisAngleQuaternion(values, slot) {
  const axis = new THREE.Vector3(...values.slice(slot, slot + 3));
  const angle = axis.length();
  return angle < 1e-12 ? new THREE.Quaternion() : new THREE.Quaternion().setFromAxisAngle(axis.multiplyScalar(1 / angle), angle);
}

// Monotone-limited tangent: zero at extrema, magnitude capped by twice the smaller neighbour step.
export function limitedTangent(previous, current, following, isQuaternion, smoothLimiter) {
  if (isQuaternion) {
    previous = previous.map(v => v * (dot(previous, current) < 0 ? -1 : 1));
    following = following.map(v => v * (dot(following, current) < 0 ? -1 : 1));
  }
  let incoming = current.map((v, i) => v - previous[i]);
  let outgoing = current.map((v, i) => following[i] - v);
  if (isQuaternion) {  // keep tangents in the quaternion's tangent space
    const a = dot(incoming, current), b = dot(outgoing, current);
    incoming = incoming.map((v, i) => v - a * current[i]);
    outgoing = outgoing.map((v, i) => v - b * current[i]);
  }
  if (dot(incoming, outgoing) <= 0) return current.map(() => 0);
  const tangent = incoming.map((v, i) => (v + outgoing[i]) / 2);
  const limit = 2 * Math.min(norm(incoming), norm(outgoing));
  const scale = Math.min(1, limit / Math.max(norm(tangent), 1e-12));
  const alignment = smoothLimiter ? Math.min(1, dot(incoming, outgoing) / Math.max(norm(incoming) * norm(outgoing), 1e-12)) : 1;
  return tangent.map(v => v * scale * alignment);
}

export function hermite(track, tangents, first, last, t, isQuaternion) {
  const a = track[first], b = track[last], ma = tangents[first], mb = tangents[last];
  const sign = isQuaternion && dot(a, b) < 0 ? -1 : 1;
  const t2 = t * t, t3 = t2 * t;
  const result = a.map((v, i) => (2 * t3 - 3 * t2 + 1) * v + (t3 - 2 * t2 + t) * ma[i]
    + (-2 * t3 + 3 * t2) * b[i] * sign + (t3 - t2) * mb[i] * sign);
  const length = isQuaternion ? Math.max(norm(result), 1e-12) : 1;
  return result.map(v => v / length);
}

// Per-clip tracks and tangents (computed once per rig and wrap mode).
export function buildRigTracks(rig, wrap) {
  const rows = rig.coordinates, n = rows.length;
  const smooth = rig.interpolation === "limited_quaternion_hermite_v2";
  const neighbour = (i, step) => wrap ? (i + step + n) % n : Math.min(Math.max(i + step, 0), n - 1);
  const tangents = (track, isQuaternion) => track.map((row, i) =>
    limitedTangent(track[neighbour(i, -1)], row, track[neighbour(i, 1)], isQuaternion, smooth));
  const roots = rows.map(row => row.slice(0, 3));
  const rotations = rig.rotationJointNames.map((_, j) => rows.map(row => axisAngleQuaternion(row, 3 + j * 3).toArray()));
  return {
    roots, rootTangents: tangents(roots, false),
    rotations, rotationTangents: rotations.map(track => tangents(track, true)),
  };
}

function localRotation(rig, tracks, rotationIndex, first, last, alpha) {
  if (HERMITE.includes(rig.interpolation)) {
    return new THREE.Quaternion(...hermite(tracks.rotations[rotationIndex], tracks.rotationTangents[rotationIndex], first, last, alpha, true));
  }
  const slot = 3 + rotationIndex * 3;
  return axisAngleQuaternion(rig.coordinates[first], slot).slerp(axisAngleQuaternion(rig.coordinates[last], slot), alpha);
}

function rootPosition(rig, tracks, first, last, alpha) {
  if (HERMITE.includes(rig.interpolation)) return new THREE.Vector3(...hermite(tracks.roots, tracks.rootTangents, first, last, alpha, false));
  return new THREE.Vector3(...tracks.roots[first]).lerp(new THREE.Vector3(...tracks.roots[last]), alpha);
}

// Pose between keys `first` and `last`: {joints: name -> [x,y,z], rotations: world quaternions}.
export function sampleRig(rig, tracks, first, last, alpha) {
  const rotationIndexByName = new Map(rig.rotationJointNames.map((name, i) => [name, i]));
  const rotations = [], positions = [], joints = {};
  for (const index of rig.order) {  // parent-first
    const parent = rig.parents[index];
    const rotationIndex = rotationIndexByName.get(rig.jointNames[index]);
    const local = rotationIndex == null ? new THREE.Quaternion() : localRotation(rig, tracks, rotationIndex, first, last, alpha);
    rotations[index] = parent < 0 ? local : rotations[parent].clone().multiply(local);
  }
  for (const index of rig.order) {
    const parent = rig.parents[index];
    positions[index] = parent < 0 ? rootPosition(rig, tracks, first, last, alpha)
      : new THREE.Vector3(...rig.offsets[index]).applyQuaternion(rotations[index]).add(positions[parent]);
    joints[rig.jointNames[index]] = positions[index].toArray();
  }
  return { joints, rotations };
}
