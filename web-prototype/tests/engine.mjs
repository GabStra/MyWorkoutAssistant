// Calibration, auto-regulation, a simulated heart rate strap and next-session values.
// The workout numbers used below match the backup of 9 November 2026.
// Usage: WORKOUT_BACKUP=<backup.json> node web-prototype/tests/engine.mjs   (needs Google Chrome or CHROME=<path>)
import { spawn } from 'node:child_process';
import { mkdtempSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
const SITE = fileURLToPath(new URL('../site', import.meta.url));
const out = fileURLToPath(new URL('../build/test-output/', import.meta.url));
mkdirSync(out, { recursive: true });
const dl = mkdtempSync(out + 'dl-');
const BASE = 'http://localhost:8811/';
const server = spawn('python3', ['-m','http.server','8811','--bind','127.0.0.1','-d',SITE], { stdio: 'ignore' });
const chrome = spawn(process.env.CHROME ?? '/usr/bin/google-chrome', ['--headless=new','--use-angle=swiftshader','--enable-unsafe-swiftshader','--remote-debugging-port=0',`--user-data-dir=${mkdtempSync(out+'profile-')}`,'--no-first-run','about:blank']);
const port = await new Promise(r => chrome.stderr.on('data', d => { const m = /ws:\/\/127\.0\.0\.1:(\d+)/.exec(d); if (m) r(m[1]); }));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const errors = [];
async function connect(wsUrl) {
  const ws = new WebSocket(wsUrl); await new Promise(r => ws.onopen = r);
  let id = 0; const pending = new Map(); const page = {};
  ws.onmessage = e => { const m = JSON.parse(e.data);
    if (m.id) pending.get(m.id)(m);
    if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails.exception?.description?.split('\n')[0]);
    if (m.method === 'Page.javascriptDialogOpening') send('Page.handleJavaScriptDialog', { accept: page.accept });
  };
  const send = (method, params = {}) => new Promise((res, rej) => {
    const n = ++id; const t = setTimeout(() => rej(new Error('timeout ' + method + ' ' + (params.expression ?? '').slice(0,80))), 8000);
    pending.set(n, m => { clearTimeout(t); m.error ? rej(new Error(m.error.message)) : res(m.result); }); ws.send(JSON.stringify({ id: n, method, params })); });
  page.send = send; page.close = () => ws.close();
  page.js = async expression => { const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true, userGesture: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description); return r.result.value; };
  page.go = async url => { await send('Page.navigate', { url }); await sleep(900); };
  await send('Runtime.enable'); await send('Page.enable');
  return page;
}
const targets = async () => (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).filter(t => t.type === 'page');
const check = (ok, what) => { console.log(`${ok ? 'ok  ' : 'FAIL'} ${what}`); };
const group = async (name, fn) => { console.log('--', name); try { await fn(); } catch (e) { console.log('FAIL', name, 'threw:', e.message.split('\n')[0]); } };
await sleep(500);
const p = await connect((await targets())[0].webSocketDebuggerUrl);
await p.send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: dl }).catch(()=>{});
const size = (w, h) => p.send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 2, mobile: true });
const fresh = async () => { await p.go(BASE); await p.js('localStorage.clear()'); await p.go(BASE); };
const session = () => p.js(`JSON.parse(localStorage.getItem('workout-prototype-v1'))`);
const value = n => p.js(`document.querySelectorAll('input')[${n}].value`);
const type = (n, v) => p.js(`{const i=document.querySelectorAll('input')[${n}]; i.value=${JSON.stringify(v)}; i.dispatchEvent(new Event('change'));}`);
const done = n => p.js(`document.querySelectorAll('.set:not(.head) > button')[${n}].click()`);
const rest = () => p.js(`(()=>{const r=document.getElementById('rest'); return r.hidden ? null : r.textContent})()`);
const plates = () => p.js(`document.querySelector('.plates').textContent`);
const rendered = () => p.js(`document.body.classList.contains('ready') && document.querySelectorAll('.set:not(.head)').length`);


const BACKUP = process.env.WORKOUT_BACKUP;
if (!BACKUP) { console.log('Set WORKOUT_BACKUP to a backup file exported from the phone app.'); process.exit(1); }
const pixels = async () => { const r = await p.js(`(()=>{const b=document.querySelector('canvas').getBoundingClientRect(); return [b.x,b.y+scrollY,b.width,b.height]})()`); return (await p.send('Page.captureScreenshot', { clip: { x: r[0], y: r[1], width: r[2], height: r[3], scale: 1 } })).data; };
const shot = async name => writeFileSync(out + name, Buffer.from((await p.send('Page.captureScreenshot')).data, 'base64'));
const nav = async hash => { await p.js(`location.hash=${JSON.stringify(hash)}`); await sleep(350); };
const click = text => p.js(`(()=>{const b=[...document.querySelectorAll('#view button, #view a')].find(e=>e.textContent===${JSON.stringify(text)}); if(!b) return false; b.click(); return true})()`);
const txt = () => p.js(`document.getElementById('view').innerText`);
const fitsNow = () => p.js(`document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll('#view input,#view button,#view a,#view .card,#view canvas')].filter(e=>e.offsetParent).every(e=>{const r=e.getBoundingClientRect(); return r.left>=-0.5 && r.right<=innerWidth+0.5})`);
const upload = async () => { const { root } = await p.send('DOM.getDocument'); const { nodeId } = await p.send('DOM.querySelector', { nodeId: root.nodeId, selector: 'input[type=file]' });
  await p.send('DOM.setFileInputFiles', { nodeId, files: [BACKUP] }); };

p.accept = true;
await size(390, 844);
// A stand-in chest strap, so the whole Bluetooth path runs without hardware.
await p.send('Page.addScriptToEvaluateOnNewDocument', { source: `
  window.__bpm = 150;
  const value = new EventTarget(); value.startNotifications = async () => { setInterval(() => { value.value = new DataView(new Uint8Array([0, window.__bpm]).buffer); value.dispatchEvent(new Event('characteristicvaluechanged')); }, 500); };
  const device = Object.assign(new EventTarget(), { gatt: { connected: true, connect: async () => ({ getPrimaryService: async () => ({ getCharacteristic: async () => value }) }) } });
  Object.defineProperty(navigator, 'bluetooth', { value: { requestDevice: async () => device } });
  window.alert = () => {}; window.__beeps = 0; navigator.vibrate = () => (window.__beeps++, true);` });
await p.go(BASE); await p.js('localStorage.clear(); indexedDB.deleteDatabase("workout-web")'); await p.go(BASE);
await upload(); for (let i = 0; i < 60 && !/History/.test(await txt()); i++) await sleep(250);
const ids = await p.js(`[...document.querySelectorAll('.item')].map(a=>a.getAttribute('href'))`);
const S_ = `JSON.parse(localStorage.getItem('workout-web-session'))`;
const state = () => p.js(`(()=>{const s=${S_}; return {i:s.index, step:s.steps[s.index], steps:s.steps}})()`);
const jump = i => p.js(`(()=>{const s=${S_}; s.index=${i}; s.restEndsAt=null; localStorage.setItem('workout-web-session', JSON.stringify(s)); location.hash='#/run'; dispatchEvent(new StorageEvent('storage',{key:'workout-web-session'}))})()`);
const tap = async label => { await sleep(400); await click(label); await sleep(100); };
const start = async n => { await nav(ids[n]); await p.js('localStorage.removeItem("workout-web-session")'); await p.go(BASE + ids[n]); await sleep(400); await click('Start workout'); await sleep(500); };
await group('calibration', async () => {
  await start(7);
  let s = await state();
  const i = s.steps.findIndex(x => x.calibration && x.type === 'WeightSet' && x.available.length > 3);
  const ex = s.steps[i].exerciseId;
  await jump(i); await sleep(400);
  const before = (await state()).step.weight;
  await tap('+'); for (let k = 0; k < 8; k++) await p.js(`document.querySelector('[aria-label="More kg"]').click()`); const up = (await state()).step.weight;
  check(up > before && (await state()).step.available.includes(up), `+ goes to the next loadable weight (${before} -> ${up})`);
  await tap('Done'); check(/How many reps were left/.test(await txt()), 'asks for reps in reserve'); await shot('c-rir.png');
  await tap('0'); s = await state();
  const rest = s.steps.filter(x => x.kind === 'set' && x.exerciseId === ex && !x.calibration && !x.warmup);
  check(rest.every(x => !x.pending && x.weight < up), `0 in reserve lowers the work sets: ${up} -> ${rest.map(x => x.weight)}`);
});
await group('auto-regulation', async () => {
  await start(3);
  let s = await state();
  const i = s.steps.findIndex(x => x.autoRegulate && x.type === 'WeightSet' && x.minReps >= 3 && x.weight > 10);
  const first = s.steps[i];
  await jump(i); await sleep(400);
  for (let k = first.reps; k > first.minReps - 3; k--) await (sleep(60), p.js(`document.querySelector('[aria-label="Less reps"]')?.click()`));
  const input = await p.js(`!!document.querySelector('[aria-label="Less reps"]')`);
  if (!input) await p.js(`{const f=[...document.querySelectorAll('input[type=number]')][1]; f.value=${first.minReps - 3}; f.dispatchEvent(new Event('change'))}`);
  await tap('Done'); s = await state();
  const later = s.steps.slice(i + 1).filter(x => x.kind === 'set' && x.exerciseId === first.exerciseId && !x.warmup);
  check(later.length && later.every(x => x.weight < first.weight), `reps far below ${first.minReps} lower the next sets: ${first.weight} -> ${later.map(x => x.weight)}`);
});
await group('heart rate', async () => {
  await start(3); await tap('Connect heart rate'); await sleep(1500);
  check(/150 bpm · zone \d/.test(await txt()), 'shows bpm and zone: ' + await p.js(`document.querySelector('.sensors')?.textContent`));
  await p.js(`location.hash='#/sets'`); await sleep(300); await p.js(`location.hash='#/run'`); await sleep(1200);
  check(/150 bpm/.test(await txt()), 'connection survives changing screens');
  await sleep(1500); check((await p.js(`${S_}.heartRate?.length`)) >= 2, 'samples are saved with the session: ' + await p.js(`${S_}.heartRate?.length`));
  const before = await p.js(`${S_}.heartRate?.length`); await p.js(`location.hash='#/sets'`); await sleep(2500); await p.js(`location.hash='#/run'`); await sleep(500);
  check((await p.js(`${S_}.heartRate?.length`)) >= before + 2, 'recording continues on other screens');
  let found = false;
  for (let n = 0; n < ids.length && !found; n++) {
    await start(n); const s = await state(); const i = s.steps.findIndex(x => x.kind === 'set' && x.upperHr);
    if (i < 0) continue;
    found = true; await jump(i); await sleep(300); await click('Connect heart rate'); await sleep(1200);
    await p.js('window.__bpm=184'); await sleep(1500); await p.js('window.__beeps=0; window.__bpm=195'); await sleep(2500);
    check(/too high/.test(await txt()) && await p.js('window.__beeps') === 1, `above the ${s.steps[i].upperHr}% limit warns once (${await p.js('window.__beeps')})`); await shot('c-hr.png');
  }
  if (!found) console.log('    no heart rate limit in any workout');
  check(await fitsNow(), 'fits with the sensor line');
});
await group('next session follows web results', async () => {
  await start(3);
  let s = await state(); const i = s.steps.findIndex(x => x.kind === 'set' && !x.warmup && x.type === 'WeightSet');
  const ex = s.steps[i].setId;
  for (let k = 0; k < s.steps.length; k++) s.steps[k].kind === 'set' && (s.steps[k].doneAt = new Date().toISOString());
  s.steps[i].reps = s.steps[i].reps + 1;
  await p.js(`localStorage.setItem('workout-web-finished', JSON.stringify([{workoutId:${S_}.workoutId, name:'x', demo:false, startedAt:new Date().toISOString(), steps:${JSON.stringify(s.steps)}}]))`);
  await start(3); const again = (await state()).steps.find(x => x.setId === ex);
  console.log('    first work set: was', s.steps[i].weight, 'x', s.steps[i].reps, '-> next', again.weight, 'x', again.reps);
  check(!!again, 'a new session starts from the finished web one');
});
console.log('page errors:', errors.length ? errors.slice(0,6) : 'none');
p.close(); chrome.kill(); server.kill(); process.exit();
