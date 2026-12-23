// Inferred equipment (payload.equipmentScene v1): rigid parts (grip/weight/frame/pad/cable)
// following per-frame object poses. Ported from the legacy updateEquipmentScene.
import * as THREE from "three";
import { bracket } from "./playback.js";

// Theme colours (shared/Theme.kt): Orange is the figure's alone; DarkOrange and MediumLighterGray the rest.
const ROLE_COLOR = { grip: 0x5a5a5a, weight: 0x3c3c3c, frame: 0x5a5a5a, pad: 0x3c3c3c, cable: 0x5a5a5a };
const Y_AXIS = new THREE.Vector3(0, 1, 0);

function partGeometry(part) {
  if (part.shape === "box") return new THREE.BoxGeometry();
  if (part.shape === "sphere") return new THREE.SphereGeometry(1, 16, 12);
  if (!part.profile) return new THREE.CylinderGeometry(1, 1, 1, 12);
  const rings = part.profile.map(([u, r]) => new THREE.Vector2(r, u - 0.5));
  rings.unshift(new THREE.Vector2(0, -0.5));
  rings.push(new THREE.Vector2(0, 0.5));
  return new THREE.LatheGeometry(rings, 24);
}

function placePart(mesh, part) {
  const start = new THREE.Vector3(...part.start), end = new THREE.Vector3(...part.end);
  const length = start.distanceTo(end);
  mesh.position.copy(start).lerp(end, 0.5);
  if (part.shape === "box") { mesh.scale.copy(end).sub(start); return; }
  const axis = length > 1e-12 ? end.clone().sub(start).normalize() : Y_AXIS;
  mesh.quaternion.setFromUnitVectors(Y_AXIS, axis);
  const radius = Number(part.radius);
  if (radius > 0) mesh.scale.set(radius, part.shape === "sphere" ? radius : Math.max(length, radius * 0.01), radius);
}

function tetherParts(item, translation, rotation) {
  if (!item.tetherAnchor) return [];
  const anchor = new THREE.Vector3(...item.tetherAnchor).sub(translation).applyQuaternion(rotation.clone().invert()).toArray();
  return [{ shape: "cylinder", role: "cable", start: [0, 0, 0], end: anchor, radius: 0.006 },
    { shape: "sphere", role: "frame", start: anchor, end: anchor, radius: item.kind === "RESISTANCE_BAND" ? 0.018 : 0.05 }];
}

function slerp(a, b, t) {
  const qa = new THREE.Quaternion(...a).normalize(), qb = new THREE.Quaternion(...b).normalize();
  if (qa.dot(qb) < 0) qb.set(-qb.x, -qb.y, -qb.z, -qb.w);
  return qa.slerp(qb, t);
}

export function createEquipment(scene, equipmentScene, count, wrap) {
  const valid = equipmentScene?.version === 1 && equipmentScene.provenance === "inferred" && Array.isArray(equipmentScene.objects);
  const objects = (valid ? equipmentScene.objects : []).filter(o => Array.isArray(o.parts) && [1, count].includes(o.poses?.length));
  const groups = objects.map(() => { const g = new THREE.Group(); scene.add(g); return g; });
  const meshesFor = (group, parts) => {
    while (group.children.length < parts.length) group.add(new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshBasicMaterial()));
    group.children.forEach((mesh, i) => {
      const part = parts[i];
      if (!part) { mesh.visible = false; return; }
      const key = JSON.stringify([part.shape, part.role, part.profile]);
      if (mesh.userData.key !== key) {
        mesh.geometry.dispose();
        mesh.geometry = partGeometry(part);
        mesh.material.color.setHex(ROLE_COLOR[part.role]);
        mesh.userData.key = key;
      }
      mesh.visible = true;
      placePart(mesh, part);
    });
  };
  return {
    update(cursor) {
      const { first, last, alpha } = bracket(cursor, count, wrap);
      objects.forEach((item, i) => {
        const [a, b] = item.poses.length === 1 ? [item.poses[0], item.poses[0]] : [item.poses[first], item.poses[last]];
        const translation = new THREE.Vector3(...a.translation).lerp(new THREE.Vector3(...b.translation), alpha);
        const rotation = slerp(a.quaternionXYZW, b.quaternionXYZW, alpha);
        groups[i].position.copy(translation);
        groups[i].quaternion.copy(rotation);
        meshesFor(groups[i], [...item.parts, ...tetherParts(item, translation, rotation)]);
      });
    },
  };
}
