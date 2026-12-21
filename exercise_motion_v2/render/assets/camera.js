// Orthographic camera: legacy yaw/pitch convention (yaw 0 looks from +z, yaw 90 from +x),
// per-clip frustum fitted to the projected joints so the model scale never changes while orbiting.
import * as THREE from "three";

const MARGIN = 1.12;
const DEFAULT_REVIEW = { yaw: 135, pitch: 35.26438968275467 };  // legacy wearDisplay default
const VIEW_ANGLES = { front: { yaw: 0, pitch: 0 }, side: { yaw: 90, pitch: 0 }, top: { yaw: 0, pitch: 90 } };

export function viewAngles(view, payload) {
  if (view === "review") {
    const d = payload.wearDisplay ?? {};
    return { yaw: d.viewYawDegrees ?? DEFAULT_REVIEW.yaw, pitch: d.viewPitchDegrees ?? DEFAULT_REVIEW.pitch };
  }
  if (!VIEW_ANGLES[view]) throw new Error(`Unknown view: ${view}`);
  return VIEW_ANGLES[view];
}

export function sceneBounds(points) {
  const box = new THREE.Box3().setFromPoints(points);
  const center = box.getCenter(new THREE.Vector3());
  return { center, radius: Math.max(box.getSize(new THREE.Vector3()).length() / 2, 0.25) };
}

// Place the camera and fit its frustum around `points` (all joints of all frames).
export function pointCamera(camera, bounds, points, angles, aspect) {
  const yaw = THREE.MathUtils.degToRad(angles.yaw), pitch = THREE.MathUtils.degToRad(angles.pitch);
  const distance = bounds.radius * 4.2;
  const horizontal = Math.cos(pitch) * distance;
  camera.position.set(
    bounds.center.x + Math.sin(yaw) * horizontal,
    bounds.center.y + Math.sin(pitch) * distance,
    bounds.center.z + Math.cos(yaw) * horizontal);
  camera.up.set(0, 1, 0);
  if (angles.pitch >= 89.9) camera.up.set(0, 0, -1);  // looking straight down: keep a defined screen-up
  camera.lookAt(bounds.center);
  camera.updateMatrixWorld(true);
  const right = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 0).normalize();
  const up = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 1).normalize();
  let halfWidth = 0.001, halfHeight = 0.001;
  for (const p of points) {
    const offset = p.clone().sub(bounds.center);
    halfWidth = Math.max(halfWidth, Math.abs(offset.dot(right)));
    halfHeight = Math.max(halfHeight, Math.abs(offset.dot(up)));
  }
  halfHeight = Math.max(halfHeight * MARGIN, (halfWidth * MARGIN) / aspect);
  halfWidth = halfHeight * aspect;
  Object.assign(camera, { left: -halfWidth, right: halfWidth, bottom: -halfHeight, top: halfHeight, near: 0.01, far: Math.max(1, bounds.radius * 9) });
  camera.updateProjectionMatrix();
}
