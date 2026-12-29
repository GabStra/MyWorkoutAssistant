// The body, floor, camera framing and light come from the app's renderer, compiled from its
// Kotlin sources. Only the drawing is done here, with the app's material written in WebGL.
import { Movement } from './kotlin/web-prototype.mjs';

async function unpack(entry) {
  if (!window.DecompressionStream) throw new Error('This browser cannot unpack movements.');
  const bytes = Uint8Array.from(atob(entry.compressedJsonBase64), c => c.charCodeAt(0));
  return JSON.parse(await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))).text());
}

// Movements not yet attached to an exercise are named from their own title, e.g. "back-squat-001-<source>".
export async function addTitles(data) {
  for (const entry of data.movements) {
    const slug = await unpack(entry).then(json => json.title, () => null);
    const words = slug?.replace(/-\d{3}(-.*)?$/, '').replace(/-/g, ' ');
    if (words) entry.title = words[0].toUpperCase() + words.slice(1);
  }
  return data;
}

async function pack(text) {
  const bytes = new Uint8Array(await new Response(new Blob([text]).stream().pipeThrough(new CompressionStream('gzip'))).arrayBuffer());
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

// A movement file from the generator. One with the same name replaces the older movement and keeps
// its reference, so the exercises that use it show the new one.
export async function addMovementFile(data, file) {
  const text = await file.text();
  let json;
  try { json = JSON.parse(text); } catch { json = null; }
  if (!json?.frames?.[0]?.joints) throw new Error(`${file.name} is not a movement file.`);
  if (!window.CompressionStream) throw new Error('This browser cannot store movement files.');
  const entry = { compressedJsonBase64: await pack(text) };
  const [{ title = file.name.replace(/\.json$/i, '') }] = (await addTitles({ movements: [entry] })).movements;
  const old = data.movements.find(m => m.title?.toLowerCase() === title.toLowerCase());
  if (old) old.compressedJsonBase64 = entry.compressedJsonBase64;
  else {
    data.movements.push({ ...entry, title, movementRef: { movementId: `file:${title}`, contentHash: '', format: 'wear_skeleton_json_v1', version: 1 } });
  }
}

export async function loadMovement(data, ref, watch) {
  const entry = data.movements.find(m => m.movementRef.movementId === ref.movementId && m.movementRef.contentHash === ref.contentHash)
    ?? data.movements.find(m => m.movementRef.movementId === ref.movementId);
  if (!entry) throw new Error('This movement is not in the backup.');
  if (entry.movementRef.format !== 'wear_skeleton_json_v1') throw new Error('This movement format is not supported on the web yet.');
  return new Movement(JSON.stringify(await unpack(entry)), watch);
}

// The light levels of wear_skeleton.mat. Filament shades in linear colour and shows it as sRGB.
const VERTEX = `attribute vec3 position, normal; attribute vec4 color; uniform mat4 camera;
  varying vec3 n; varying vec3 c;
  void main() { n = normal; c = color.rgb; gl_Position = camera * vec4(position, 1.0); }`;
const FRAGMENT = `precision mediump float; uniform vec3 key; varying vec3 n; varying vec3 c;
  void main() {
    vec3 normal = normalize(n), keyLight = normalize(key);
    vec3 fill = normalize(vec3(-keyLight.x, abs(keyLight.y) * 0.35, -keyLight.z));
    float light = clamp(0.48 + 0.32 * clamp(dot(normal, keyLight), 0.0, 1.0) + 0.15 * clamp(dot(normal, fill), 0.0, 1.0)
      + 0.05 * clamp(normal.y * 0.5 + 0.5, 0.0, 1.0), 0.0, 1.0);
    vec3 lit = c * light;
    gl_FragColor = vec4(mix(lit * 12.92, 1.055 * pow(lit, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, lit)), 1.0);
  }`;

// Orthographic projection times look-at, column-major.
function cameraMatrix([ex, ey, ez, tx, ty, tz, left, right, bottom, top, far]) {
  const unit = v => v.map(x => x / Math.hypot(...v));
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const back = unit([ex - tx, ey - ty, ez - tz]), side = unit(cross([0, 1, 0], back)), up = cross(back, side), eye = [ex, ey, ez];
  const near = 0.01;
  const sx = 2 / (right - left), sy = 2 / (top - bottom), sz = -2 / (far - near);
  const px = -(right + left) / (right - left), py = -(top + bottom) / (top - bottom), pz = -(far + near) / (far - near);
  return new Float32Array([
    sx * side[0], sy * up[0], sz * back[0], 0,
    sx * side[1], sy * up[1], sz * back[1], 0,
    sx * side[2], sy * up[2], sz * back[2], 0,
    px - sx * dot(side, eye), py - sy * dot(up, eye), pz - sz * dot(back, eye), 1,
  ]);
}

function renderer(canvas) {
  const gl = canvas.getContext('webgl', { antialias: true });
  if (!gl) throw new Error('This browser cannot draw 3D movements (no WebGL).');
  const program = gl.createProgram();
  for (const [type, source] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]]) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error('This browser cannot draw 3D movements.');
  gl.useProgram(program);
  const [position, normal, color] = ['position', 'normal', 'color'].map(name => gl.getAttribLocation(program, name));
  [position, normal, color].forEach(a => gl.enableVertexAttribArray(a));
  gl.enable(gl.DEPTH_TEST);
  gl.enable(gl.CULL_FACE);
  gl.clearColor(29 / 255, 29 / 255, 31 / 255, 1);
  const buffer = (data, target = gl.ARRAY_BUFFER) => { const b = gl.createBuffer(); gl.bindBuffer(target, b); gl.bufferData(target, data, gl.STATIC_DRAW); return b; };
  const bind = (vertices, colors) => {
    gl.bindBuffer(gl.ARRAY_BUFFER, vertices);
    gl.vertexAttribPointer(position, 3, gl.FLOAT, false, 28, 0);
    gl.vertexAttribPointer(normal, 3, gl.FLOAT, false, 28, 12);
    gl.bindBuffer(gl.ARRAY_BUFFER, colors);
    gl.vertexAttribPointer(color, 4, gl.FLOAT, false, 16, 0);
  };
  let floor = null;
  return {
    pose: mesh => ({ vertices: buffer(mesh.vertices), colors: buffer(mesh.colors), count: mesh.vertices.length / 7 }),
    setFloor(mesh) {
      if (floor) [floor.vertices, floor.colors, floor.indices].forEach(b => gl.deleteBuffer(b));
      floor = mesh && { vertices: buffer(mesh.vertices), colors: buffer(mesh.colors),
        indices: buffer(Uint16Array.from(mesh.indices), gl.ELEMENT_ARRAY_BUFFER), count: mesh.indices.length };
    },
    draw(pose, matrix, key) {
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.uniformMatrix4fv(gl.getUniformLocation(program, 'camera'), false, matrix);
      gl.uniform3fv(gl.getUniformLocation(program, 'key'), key);
      if (floor) {
        bind(floor.vertices, floor.colors);
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, floor.indices);
        gl.drawElements(gl.TRIANGLES, floor.count, gl.UNSIGNED_SHORT, 0);
      }
      bind(pose.vertices, pose.colors);
      gl.drawArrays(gl.TRIANGLES, 0, pose.count);
    },
    // A browser allows only a few 3D surfaces at once, so this one is given back.
    destroy: () => gl.getExtension('WEBGL_lose_context')?.loseContext(),
  };
}

/** Fills `box` with a player and returns a function that stops it. */
export function movementPlayer(box, movement, watch) {
  const last = movement.frameCount - 1;
  const views = { Angle: [movement.yaw, movement.pitch], Front: [90, 0], Side: [0, 0], Top: [0, 89] };
  box.innerHTML = `<canvas role="img" aria-label="Movement animation. Drag sideways to turn."></canvas>
    <input type="range" min="0" max="${last}" value="0" aria-label="Position in the movement">
    <div class="row views"><button class="play"></button>${Object.keys(views).map(v => `<button data-view="${v}">${v}</button>`).join('')}</div>`;
  const canvas = box.querySelector('canvas'), slider = box.querySelector('input'), play = box.querySelector('.play');
  const gl = renderer(canvas);
  const poses = new Map();
  const poseAt = i => poses.get(i) ?? poses.set(i, gl.pose(movement.body(i))).get(i);
  let [yaw, pitch] = views.Angle, playing = true, position = 0, previous = null, running = 0, drag = null, shown = '';

  function draw() {
    const size = canvas.getBoundingClientRect(), ratio = devicePixelRatio || 1;
    const width = Math.round(size.width * ratio), height = Math.round(size.height * ratio);
    if (!width || !height) return;
    const resized = canvas.width !== width || canvas.height !== height;
    if (resized) { canvas.width = width; canvas.height = height; }
    const index = Math.min(Math.floor(position), last);
    const state = `${index} ${yaw} ${pitch} ${width} ${height}`;
    if (state === shown) return;
    shown = state;
    const camera = movement.camera(yaw, pitch, width / height, watch);
    // Grid lines keep a readable width at this size.
    if (resized) gl.setFloor(movement.floor(camera[9] - camera[8], height));
    gl.draw(poseAt(index), cameraMatrix(camera), movement.keyLight);
  }

  function frame(now) {
    if (playing && previous !== null) {
      // A short hold at the end makes a one-way movement read as such before it restarts.
      const length = movement.frameCount + (movement.loop ? 0 : movement.fps);
      position = (position + (now - previous) / 1000 * movement.fps) % length;
      slider.value = Math.min(Math.floor(position), last);
    }
    previous = now;
    draw();
    running = requestAnimationFrame(frame);
  }
  const setPlaying = value => { playing = value; play.textContent = value ? 'Pause' : 'Play'; };
  play.onclick = () => setPlaying(!playing);
  slider.oninput = () => { setPlaying(false); position = Number(slider.value); };
  box.querySelectorAll('[data-view]').forEach(b => { b.onclick = () => { [yaw, pitch] = views[b.dataset.view]; }; });
  canvas.onpointerdown = e => { drag = e.clientX; canvas.setPointerCapture(e.pointerId); };
  canvas.onpointermove = e => {
    if (drag === null) return;
    yaw -= (e.clientX - drag) * 0.45;
    drag = e.clientX;
  };
  canvas.onpointerup = canvas.onpointercancel = () => { drag = null; };
  setPlaying(true);
  running = requestAnimationFrame(frame);
  return () => { cancelAnimationFrame(running); gl.destroy(); };
}
