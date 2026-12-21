// Wiring: payload -> playback + scene + camera + equipment -> viewer, exposed to the page and to automation.
import * as THREE from "three";
import { createPlayback } from "./playback.js";
import { createScene } from "./scene.js";
import { createBody, bodyHeightOf } from "./body.js";
import { createEquipment } from "./equipment.js";
import { pointCamera, sceneBounds, viewAngles } from "./camera.js";
import { createAutomation } from "./automation.js";

async function loadPayload() {
  if (window.__payload) return window.__payload;
  return (await fetch(new URLSearchParams(location.search).get("payload"))).json();
}

function allJointPoints(payload) {
  return payload.frames.flatMap(f => payload.jointNames.map(n => new THREE.Vector3(...f.joints[n])));
}

const payload = await loadPayload();
const canvas = document.getElementById("c");
const playback = createPlayback(payload);
const points = allJointPoints(payload);
const bounds = sceneBounds(points);
const { renderer, scene } = createScene(canvas, payload.renderFloorY ?? 0);
const body = createBody(scene, payload, bodyHeightOf(points));
const equipment = createEquipment(scene, payload.equipmentScene, playback.count, playback.wrap);
const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.01, 100);
renderer.setSize(canvas.width, canvas.height, false);

const viewer = {
  state: { view: "review" },
  configure({ view } = {}) { if (view) { viewAngles(view, payload); this.state.view = view; } },
  renderCursor(cursor, view = this.state.view) {
    pointCamera(camera, bounds, points, viewAngles(view, payload), canvas.width / canvas.height);
    const pose = playback.poseAt(cursor);
    body.update(pose);
    equipment.update(cursor);
    renderer.render(scene, camera);
    return { cursor, view, width: canvas.width, height: canvas.height, unresolvedContacts: pose.unresolvedContacts ?? [] };
  },
};

window.exerciseMotionAutomation = createAutomation({ payload, playback, viewer });
window.viewer = viewer;
viewer.renderCursor(0);
document.title = "ready";
