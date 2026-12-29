const $ = id => document.getElementById(id);
const log = text => { $('log').textContent += `${new Date().toLocaleTimeString()}  ${text}\n`; };
const streams = {};

// Every reading has its place from the start, so nothing moves when data arrives.
const readings = {};
for (const name of ['Heart rate', 'Power', 'Motion', 'GPS']) {
  readings[name] = Object.assign(document.createElement('div'), { className: 'reading', textContent: `${name}: –` });
  $('values').append(readings[name]);
}

// Every sample goes through here, so interruptions are measured rather than guessed.
function sample(name, value) {
  const now = Date.now();
  let stream = streams[name];
  if (!stream) {
    stream = streams[name] = { line: readings[name], times: [], last: null };
    log(`${name}: first sample`);
  }
  if (stream.last && now - stream.last > 3000) log(`${name}: gap of ${((now - stream.last) / 1000).toFixed(1)} s`);
  stream.last = now;
  stream.times = [...stream.times.filter(t => now - t < 5000), now];
  stream.line.textContent = `${name}: ${value}  (${(stream.times.length / 5).toFixed(1)}/s)`;
}

function button(id, start) {
  $(id).addEventListener('click', async () => {
    // Disabled while starting and once running, so a sensor can't be subscribed twice.
    $(id).disabled = true;
    try { await start(); $(id).ariaPressed = 'true'; }
    catch (error) { log(`${id}: ${error.message}`); $(id).disabled = false; }
  });
}
const stopped = id => { $(id).disabled = false; $(id).ariaPressed = 'false'; };

async function bluetooth(id, name, service, characteristic, parse) {
  if (!navigator.bluetooth) throw new Error('Web Bluetooth is not available in this browser');
  const device = await navigator.bluetooth.requestDevice({ filters: [{ services: [service] }] });
  device.addEventListener('gattserverdisconnected', () => { log(`${name}: disconnected`); stopped(id); });
  const server = await device.gatt.connect();
  const value = await (await server.getPrimaryService(service)).getCharacteristic(characteristic);
  value.addEventListener('characteristicvaluechanged', event => {
    let reading;
    try { reading = parse(event.target.value); }
    catch { return log(`${name}: ignored a malformed packet of ${event.target.value.byteLength} bytes`); }
    sample(name, reading);
  });
  await value.startNotifications();
  log(`${name}: connected to ${device.name ?? 'unnamed device'}`);
}

button('hr', () => bluetooth('hr', 'Heart rate', 'heart_rate', 'heart_rate_measurement',
  // Flag bit 0 says whether the value takes one byte or two.
  data => `${data.getUint8(0) & 1 ? data.getUint16(1, true) : data.getUint8(1)} bpm`));
button('power', () => bluetooth('power', 'Power', 'cycling_power', 'cycling_power_measurement',
  data => `${data.getInt16(2, true)} W`));

button('motion', async () => {
  if (!window.DeviceMotionEvent) throw new Error('No motion events in this browser');
  if (DeviceMotionEvent.requestPermission && await DeviceMotionEvent.requestPermission() !== 'granted') {
    throw new Error('Permission refused');
  }
  const format = v => v?.x == null ? 'n/a' : [v.x, v.y, v.z].map(n => n.toFixed(1)).join(' ');
  window.addEventListener('devicemotion', event => {
    const gyro = event.rotationRate;
    if (event.accelerationIncludingGravity?.x == null) return;
    sample('Motion', `acc ${format(event.accelerationIncludingGravity)} · gyro ${gyro?.alpha == null ? 'n/a' : [gyro.alpha, gyro.beta, gyro.gamma].map(n => n.toFixed(0)).join(' ')}`);
  });
  log('Motion: listening');
});

button('gps', () => new Promise((resolve, reject) => {
  if (!navigator.geolocation) return reject(new Error('No geolocation in this browser'));
  let started = false;
  const watch = navigator.geolocation.watchPosition(
    ({ coords }) => { sample('GPS', `±${coords.accuracy.toFixed(0)} m, speed ${coords.speed?.toFixed(1) ?? 'n/a'} m/s`); started = true; resolve(); },
    // Before the first fix an error ends the attempt; after it, the watch carries on.
    error => { if (started) return log(`GPS: ${error.message}`); navigator.geolocation.clearWatch(watch); reject(error); },
    { enableHighAccuracy: true });
}));

let wakeWanted = false;
async function wake() {
  if (!navigator.wakeLock) throw new Error('Wake lock is not available in this browser');
  const lock = await navigator.wakeLock.request('screen');
  lock.addEventListener('release', () => log('Wake lock released'));
  log('Wake lock held');
}
button('wake', async () => { await wake(); wakeWanted = true; });
document.addEventListener('visibilitychange', () => {
  log(document.hidden ? 'Page hidden' : 'Page visible');
  if (!document.hidden && wakeWanted) wake().catch(error => log(error.message));
});

$('copy').addEventListener('click', () => navigator.clipboard.writeText($('log').textContent)
  .then(() => log('Log copied'), error => log(error.message)));

log(navigator.userAgent);
log(`Secure context: ${isSecureContext}. Bluetooth: ${!!navigator.bluetooth}. Wake lock: ${!!navigator.wakeLock}.`);
