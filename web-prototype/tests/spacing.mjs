// Overlaps, cramped controls and sideways scrolling on every screen at four sizes.
// Usage: WORKOUT_BACKUP=<backup.json> node web-prototype/tests/spacing.mjs   (needs Google Chrome or CHROME=<path>)
import { spawn } from 'node:child_process';
import { mkdtempSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
const SITE = fileURLToPath(new URL('../site', import.meta.url));
const out = fileURLToPath(new URL('../build/test-output/', import.meta.url));
mkdirSync(out, { recursive: true });
const dl = mkdtempSync(out + 'dl-');
const BASE = 'http://localhost:8813/';
const server = spawn('python3', ['-m','http.server','8813','--bind','127.0.0.1','-d',SITE], { stdio: 'ignore' });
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
const AUDIT = `(()=>{
  const q = 'button, a.button, a.item, a.back, input:not([type=file]), label.check, canvas, .card, h1, h2, .dim, .timer, .line, .sensors, p a';
  const els = [...document.querySelectorAll(q)].filter(e => e.getClientRects().length && e.getBoundingClientRect().height > 0 && e.textContent.trim() + (e.tagName === 'INPUT' || e.tagName === 'CANVAS' ? 'x' : ''));
  const name = e => (e.tagName + ':' + (e.textContent || e.getAttribute('aria-label') || e.type || '')).slice(0, 28);
  const touch = e => e.matches('button, a.button, a.item, a.back, input, label.check');
  const bad = [];
  for (let i = 0; i < els.length; i++) for (let j = i + 1; j < els.length; j++) {
    const a = els[i], b = els[j];
    if (a.contains(b) || b.contains(a)) continue;
    const r = a.getBoundingClientRect(), t = b.getBoundingClientRect();
    const dx = Math.max(t.left - r.right, r.left - t.right), dy = Math.max(t.top - r.bottom, r.top - t.bottom);
    const unit = a.closest('.field') && a.closest('.field') === b.closest('.field');
    if (dx < -0.5 && dy < -0.5) bad.push('overlap ' + name(a) + ' / ' + name(b));
    else if (!unit && touch(a) && touch(b) && Math.max(dx, dy) < 7.5 && Math.min(dx, dy) < -0.5) bad.push('controls ' + Math.round(Math.max(dx, dy)) + 'px ' + name(a) + ' / ' + name(b));
    else if (!unit && (touch(a) || touch(b) || a.matches('.card, canvas') || b.matches('.card, canvas')) && dx < -0.5 && dy >= -0.5 && dy < 3.5) bad.push('cramped ' + Math.round(dy) + 'px ' + name(a) + ' / ' + name(b));
  }
  if (document.documentElement.scrollWidth > innerWidth) bad.push('scrolls sideways');
  return bad;
})()`;
const S_ = `JSON.parse(localStorage.getItem('workout-web-session'))`;
const jump = pick => p.js(`(()=>{const s=${S_}; const i=s.steps.findIndex(${pick}); if(i<0) return false; s.index=i; s.restEndsAt=Date.now()+90000; localStorage.setItem('workout-web-session', JSON.stringify(s)); dispatchEvent(new StorageEvent('storage',{key:'workout-web-session'})); return true})()`);
const go = async h => { await p.js(`location.hash=${JSON.stringify(h)}`); await sleep(500); };
let total = 0;
for (const [label, w, h] of [['watch', 227, 227], ['small', 320, 568], ['phone', 390, 844], ['wide', 1280, 800]]) {
  await size(w, h); await p.go(BASE); await p.js('localStorage.clear(); indexedDB.deleteDatabase("workout-web")'); await p.go(BASE);
  const audit = async screen => {
    await p.js('scrollTo(0,0)'); await sleep(150);
    const bad = await p.js(AUDIT); total++;
    console.log((bad.length ? 'FAIL ' : 'ok   ') + label + ' ' + screen + (bad.length ? ': ' + bad.slice(0, 4).join(' | ') : ''));
    const full = await p.send('Page.captureScreenshot', { captureBeyondViewport: true });
    writeFileSync(out + `sp-${label}-${screen}.png`, Buffer.from(full.data, 'base64'));
  };
  await audit('start');
  await upload(); for (let i = 0; i < 60 && !/History/.test(await txt()); i++) await sleep(250);
  await audit('home');
  const ids = await p.js(`[...document.querySelectorAll('.item')].map(a=>a.getAttribute('href'))`);
  await go('#/movements'); await audit('movements');
  await p.js(`document.querySelector('.item').click()`); await sleep(2500); await audit('movement');
  await go(ids[5]); await audit('workout');
  await click('Start workout'); await sleep(1500); await audit('timed');
  await jump(`x=>x.calibration`); await sleep(500); await audit('calibration');
  await click('Done'); await sleep(300); await audit('reserve');
  await jump(`x=>x.kind==='rest'`); await sleep(500); await audit('rest');
  await jump(`x=>x.type==='WeightSet' && !x.calibration`); await sleep(500); await audit('set');
  await click('Done'); await sleep(500); await click('Skip rest'); await sleep(500); await click('Skip'); await sleep(500); await go('#/sets'); await audit('sets');
  await p.js(`(()=>{const s=${S_}; s.index=s.steps.length; s.endedAt=new Date().toISOString(); localStorage.setItem('workout-web-session', JSON.stringify(s)); location.hash='#/run'; dispatchEvent(new StorageEvent('storage',{key:'workout-web-session'}))})()`); await sleep(700); await audit('summary');
  await go('#/history'); await audit('history');
  await p.js(`document.querySelector('.item')?.click()`); await sleep(500); await audit('past');
  await p.go(BASE + 'sensors.html'); await audit('sensors');
}
console.log(total, 'screens checked; page errors:', errors.length ? errors.slice(0,4) : 'none');
p.close(); chrome.kill(); server.kill(); process.exit();
