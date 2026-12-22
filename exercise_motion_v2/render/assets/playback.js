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

// Match render.sampler.sample(..., method="catmull") used for dense validation.
function catmull3(previous, start, end, next, t) {
  return start.map((b, d) => {
    const a = previous[d], c = end[d], e = next[d];
    return 0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - e) * t ** 2
      + (3 * b - a - 3 * c + e) * t ** 3);
  });
}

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
    const previous = wrap ? (first + count - 1) % count : Math.max(first - 1, 0);
    const next = wrap ? (last + 1) % count : Math.min(last + 1, count - 1);
    const raw = names.map((_, k) =>
      catmull3(keys[previous][k], keys[first][k], keys[last][k], keys[next][k], alpha));
    const joints = {};
    for (const [k, name] of names.entries()) {
      const parent = payload.jointParents?.[k] ?? -1;
      if (parent < 0) {
        joints[name] = raw[k];
        continue;
      }
      const offset = pose => pose[k].map((v, d) => v - pose[parent][d]);
      const delta = offset(raw), norm = Math.hypot(...delta);
      if (norm < 1e-12) throw new Error("undefined playback bone direction");
      const length = i => [Math.hypot(...offset(keys[i]))];
      const [span] = catmull3(length(previous), length(first), length(last), length(next), alpha);
      joints[name] = delta.map((v, d) => joints[names[parent]][d] + v * span / norm);
    }
    return joints;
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
