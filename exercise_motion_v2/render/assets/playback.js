// Deterministic playback: cursor/time mapping, wrap, rig or joint-key sampling, per-frame extras.
// Cursor semantics match sampler.py and the Android FixedRigPlayback.samplePose.
import { buildRigTracks, sampleRig } from "./rig.js";
import { applyContacts } from "./contact.js";

export function bracket(cursor, count, wrap) {
  const c = wrap ? ((cursor % count) + count) % count : Math.min(Math.max(cursor, 0), count - 1);
  const first = Math.min(Math.floor(c), count - 1);
  const last = wrap ? (first + 1) % count : Math.min(first + 1, count - 1);
  return { first, last, alpha: c - first };
}

const lerp3 = (a, b, t) => a.map((v, d) => v * (1 - t) + b[d] * t);

function unit(v) {
  const length = Math.hypot(...v);
  return length > 1e-9 ? v.map(x => x / length) : [0, 0, 1];
}

export function createPlayback(payload) {
  const names = payload.jointNames, frames = payload.frames, count = frames.length;
  const wrap = payload.loop ? payload.loop.enabled !== false : true;
  const rig = payload.fixedRig ?? null;
  const tracks = rig ? buildRigTracks(rig, wrap) : null;
  const keys = frames.map(f => names.map(n => f.joints[n]));

  function jointsFromKeys({ first, last, alpha }) {
    return Object.fromEntries(names.map((n, k) => [n, lerp3(keys[first][k], keys[last][k], alpha)]));
  }

  // Interpolated shoeOrientation / boneSides carried by the payload frames (physics-owned).
  function extras({ first, last, alpha }) {
    const a = frames[first], b = frames[last];
    const blend = (x, y) => (x && y ? unit(lerp3(x, y, alpha)) : null);
    const shoes = {};
    for (const side of Object.keys(a.shoeOrientation ?? {})) {
      const x = a.shoeOrientation[side], y = b.shoeOrientation?.[side] ?? x;
      shoes[side] = { forward: blend(x.forward, y.forward), side: blend(x.side, y.side) };
    }
    return { shoeOrientation: shoes };
  }

  return {
    count, wrap, fps: payload.fps, names,
    cursorAtTime: t => wrap ? (t * payload.fps) % count : Math.min(t * payload.fps, count - 1),
    poseAt(cursor) {
      const b = bracket(cursor, count, wrap);
      const pose = rig ? applyContacts(rig, sampleRig(rig, tracks, b.first, b.last, b.alpha), b.first, b.last, b.alpha)
        : { joints: jointsFromKeys(b) };
      return { ...pose, ...extras(b), cursor, bracket: b };
    },
  };
}
