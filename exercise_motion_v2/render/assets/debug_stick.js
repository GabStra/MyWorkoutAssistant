// Debug-only 2D stick-figure view (not the production viewer). Same sampling maths as playback.js.
"use strict";

// SMPL-24 parent indices (matches the legacy fixedRig.parents for the 24 joint names).
const SMPL_PARENTS = [-1, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19, 20, 21];
// view -> [screen-u axis, screen-v axis, sign of v]; identical to render/views.py.
const VIEWS = { front: [0, 1, 1], side: [2, 1, 1], top: [0, 2, -1] };
const MARGIN = 1.12;

function keyArray(payload) {
  return payload.frames.map(f => payload.jointNames.map(n => f.joints[n]));
}

// Fractional cursor -> pose (J x 3). Loops wrap modulo count; the last->first seam is blended.
function samplePose(keys, cursor, wrap) {
  const n = keys.length;
  const c = wrap ? ((cursor % n) + n) % n : Math.min(Math.max(cursor, 0), n - 1);
  const i = Math.min(Math.floor(c), n - 1);
  const j = wrap ? (i + 1) % n : Math.min(i + 1, n - 1);
  const a = c - i;
  return keys[i].map((p, k) => p.map((v, d) => v * (1 - a) + keys[j][k][d] * a));
}

function project(point, view) {
  const [u, v, sign] = VIEWS[view];
  return [point[u], sign * point[v]];
}

// One fixed frustum per clip from every frame, so the camera never moves between phases.
function frustum(keys, view) {
  const pts = keys.flat().map(p => project(p, view));
  const lo = [0, 1].map(d => Math.min(...pts.map(p => p[d])));
  const hi = [0, 1].map(d => Math.max(...pts.map(p => p[d])));
  const center = lo.map((v, d) => (v + hi[d]) / 2);
  const half = lo.map((v, d) => Math.max((hi[d] - v) / 2 * MARGIN, 1e-6));
  const side = Math.max(...half);  // square canvas
  return { center, half: side };
}

function draw(canvas, keys, parents, pose, view, box, floorY) {
  const ctx = canvas.getContext("2d");
  const scale = canvas.width / (2 * box.half);
  const toPx = p => {
    const q = project(p, view);
    return [(q[0] - box.center[0]) * scale + canvas.width / 2, canvas.height / 2 - (q[1] - box.center[1]) * scale];
  };
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  if (view !== "top") {
    const y = toPx([0, floorY, 0])[1];
    ctx.strokeStyle = "#bbb";
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(canvas.width, y); ctx.stroke();
  }
  ctx.strokeStyle = "#1565c0";
  ctx.lineWidth = 3;
  parents.forEach((parent, k) => {
    if (parent < 0) return;
    const [x0, y0] = toPx(pose[parent]);
    const [x1, y1] = toPx(pose[k]);
    ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
  });
  ctx.fillStyle = "#c62828";
  pose.forEach(p => { const [x, y] = toPx(p); ctx.beginPath(); ctx.arc(x, y, 4, 0, 2 * Math.PI); ctx.fill(); });
}

// Public API: window.viewer.render({view, cursor}) is the single entry point used by the
// capture driver and by the UI controls.
function createViewer(payload, canvas) {
  const keys = keyArray(payload);
  const parents = payload.jointNames.length === SMPL_PARENTS.length ? SMPL_PARENTS : payload.skeletonParents;
  const wrap = payload.loop ? payload.loop.enabled !== false : true;
  const boxes = Object.fromEntries(Object.keys(VIEWS).map(v => [v, frustum(keys, v)]));
  const floorY = payload.renderFloorY || 0;
  return {
    count: keys.length, fps: payload.fps, wrap,
    render({ view, cursor }) {
      draw(canvas, keys, parents, samplePose(keys, cursor, wrap), view, boxes[view], floorY);
    },
    cursorAtTime: t => wrap ? (t * payload.fps) % keys.length : Math.min(t * payload.fps, keys.length - 1),
  };
}

if (typeof window !== "undefined") window.createViewer = createViewer;
