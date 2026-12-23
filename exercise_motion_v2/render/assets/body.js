// Shaded body from joint positions: tapered limbs, joint balls, head, hands and shoes.
// Proportions are fractions of body height (generic anatomy, not per exercise). The legacy
// exact mesh (rings, spine tube, native shoe shells) is not ported; see docs/motion_v2/render.md.
import * as THREE from "three";

const SMPL_PARENTS = [-1, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19, 20, 21];
// Radius (fraction of body height) of the bone ending at a joint, keyed by name fragment.
const BONE_RADIUS = [["knee", 0.030], ["hip", 0.045], ["ankle", 0.022], ["foot", 0.018], ["spine", 0.075], ["neck", 0.025],
  ["collar", 0.030], ["shoulder", 0.030], ["elbow", 0.024], ["wrist", 0.018], ["hand", 0.015], ["head", 0.040]];
const SHOE = { length: 0.15, width: 0.06, height: 0.045 };  // fractions of body height
const Y_AXIS = new THREE.Vector3(0, 1, 0);

const radiusFor = (name, bodyHeight) => (BONE_RADIUS.find(([key]) => name.includes(key))?.[1] ?? 0.02) * bodyHeight;

export function bodyHeightOf(points) {
  const box = new THREE.Box3().setFromPoints(points);
  return Math.max(box.getSize(new THREE.Vector3()).y, 1.0);
}

export function createBody(scene, payload, bodyHeight) {
  const names = payload.jointNames;
  const parents = names.length === SMPL_PARENTS.length ? SMPL_PARENTS : payload.skeletonParents;
  const limbMaterial = new THREE.MeshStandardMaterial({ color: 0x4fd1e6, roughness: 0.55 });
  const jointMaterial = new THREE.MeshStandardMaterial({ color: 0xb4b4b4, roughness: 0.4 });
  const shoeMaterial = new THREE.MeshStandardMaterial({ color: 0xb4b4b4, roughness: 0.7 });
  const limbs = parents.map((p, k) => {
    if (p < 0) return null;
    const mesh = new THREE.Mesh(new THREE.CylinderGeometry(1, 1, 1, 14), limbMaterial);
    scene.add(mesh);
    return mesh;
  });
  const balls = names.map(n => {
    const mesh = new THREE.Mesh(new THREE.SphereGeometry(1, 16, 12), jointMaterial);
    mesh.scale.setScalar(radiusFor(n, bodyHeight) * (n === "head" ? 2.2 : 1.15));
    scene.add(mesh);
    return mesh;
  });
  const shoes = ["left", "right"].map(side => {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), shoeMaterial);
    mesh.scale.set(SHOE.width * bodyHeight, SHOE.height * bodyHeight, SHOE.length * bodyHeight);
    scene.add(mesh);
    return { side, mesh };
  });

  function placeLimb(mesh, a, b, radius) {
    const direction = b.clone().sub(a), length = direction.length();
    mesh.visible = length > 1e-6;
    if (!mesh.visible) return;
    mesh.position.copy(a).lerp(b, 0.5);
    mesh.quaternion.setFromUnitVectors(Y_AXIS, direction.divideScalar(length));
    mesh.scale.set(radius, length, radius);
  }

  function placeShoe({ side, mesh }, joints, orientation) {
    const ankle = new THREE.Vector3(...joints[`${side}_ankle`]), toe = new THREE.Vector3(...joints[`${side}_foot`]);
    const forward = orientation[side]?.forward ? new THREE.Vector3(...orientation[side].forward) : toe.clone().sub(ankle).normalize();
    const lateral = orientation[side]?.side ? new THREE.Vector3(...orientation[side].side) : new THREE.Vector3().crossVectors(forward, Y_AXIS).normalize();
    const up = new THREE.Vector3().crossVectors(lateral, forward).normalize();
    mesh.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(lateral, up, forward));
    mesh.position.copy(ankle).lerp(toe, 0.6);
  }

  return {
    update(pose) {
      const points = names.map(n => new THREE.Vector3(...pose.joints[n]));
      parents.forEach((p, k) => { if (p >= 0) placeLimb(limbs[k], points[p], points[k], radiusFor(names[k], bodyHeight)); });
      points.forEach((point, k) => balls[k].position.copy(point));
      if (names.includes("left_foot") && names.includes("right_foot")) shoes.forEach(s => placeShoe(s, pose.joints, pose.shoeOrientation ?? {}));
    },
  };
}
