// Every workout, screen and movement in the backup, at watch, phone and desktop sizes.
// Usage: WORKOUT_BACKUP=<backup.json> node web-prototype/tests/screens.mjs   (needs Google Chrome or CHROME=<path>)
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
await size(390, 844);
await p.go(BASE); await p.js('localStorage.clear(); indexedDB.deleteDatabase("workout-web")'); await p.go(BASE);
await shot('v-empty.png');
await group('open backup', async () => {
  const t = Date.now(); await upload();
  for (let i = 0; i < 60 && !/History/.test(await txt()); i++) await sleep(250);
  check(/History/.test(await txt()), `backup opens (${Date.now()-t} ms)`);
  check(await p.js(`document.querySelectorAll('.item').length`) === 10, 'ten active workouts listed: ' + await p.js(`document.querySelectorAll('.item').length`));
  check(await fitsNow(), 'home fits'); await shot('v-home.png');
  await p.go(BASE); await sleep(600); check(await p.js(`document.querySelectorAll('.item').length`) === 10, 'backup kept after reload');
});
const ids = await p.js(`[...document.querySelectorAll('.item')].map(a=>a.getAttribute('href'))`);
await group('every workout runs to the end', async () => {
  let totals = { sets: 0, rests: 0, timed: 0, overflow: [] };
  for (const [w, href] of ids.entries()) {
    await nav(href); check(await fitsNow(), `workout ${w+1} detail fits`); if (w === 0) await shot('v-workout.png');
    await click('Start workout'); await sleep(450);
    let steps = 0;
    for (; steps < 200; steps++) {
      const state = await p.js(`(()=>{const s=JSON.parse(localStorage.getItem('workout-web-session')); return {i:s.index,n:s.steps.length,step:s.steps[s.index]}})()`);
      if (state.i >= state.n) break;
      if (!await fitsNow()) totals.overflow.push(state.step.name ?? 'rest');
      if (w === 0 && state.step.kind === 'set' && !totals.shot) { totals.shot = true; await shot('v-run.png'); }
      if (state.step.kind === 'rest') { if (!totals.restShot) { totals.restShot = true; await shot('v-rest.png'); } totals.rests++; await sleep(360); await click('Skip rest'); }
      else if (state.step.askRir) { totals.rir = (totals.rir ?? 0) + 1; await sleep(360); await click('2'); }
      else if (state.step.seconds) { totals.timed++; if (!totals.timedShot) { totals.timedShot = true; await shot('v-timed.png'); } await sleep(360); if (await p.js(`!!JSON.parse(localStorage.getItem('workout-web-session')).steps[${state.i}].startedAt`)) await click('Stop'); else { await click('Start'); await sleep(360); await click('Stop'); } totals.sets++; }
      else { totals.sets++; await sleep(360); await click('Done'); }
      await sleep(30);
    }
    const kinds = await p.js(`(()=>{const s=JSON.parse(localStorage.getItem('workout-web-session')).steps.filter(x=>x.kind==='set'); return [s.filter(x=>x.warmup).length, s.filter(x=>x.calibration).length, s.filter(x=>x.autoRegulate).length, s.filter(x=>x.pending).length, s.filter(x=>!x.seconds && !(x.reps>0)).length]})()`);
    console.log(`    workout ${w+1}: ${kinds[0]} warm-up, ${kinds[1]} calibration, ${kinds[2]} auto-regulated, ${kinds[3]} left pending, ${kinds[4]} without reps`);
    const end = await txt();
    check(/Workout complete/.test(end), `workout ${w+1} finishes after ${steps} steps: ${(/\d+ of \d+ sets[^\n]*/.exec(end)||[''])[0]}`);
    if (w === 0) await shot('v-summary.png');
    await click('Close workout'); await sleep(350);
  }
  console.log('    totals', totals.sets, 'sets', totals.rests, 'rests', totals.timed, 'timed', totals.rir ?? 0, 'calibration answers');
  check(totals.overflow.length === 0, 'no run screen overflows ' + totals.overflow.slice(0,5));
});
await group('run screen behaviour', async () => {
  await nav(ids[0]); await click('Start workout'); await sleep(450);
  const idx = () => p.js(`JSON.parse(localStorage.getItem('workout-web-session')).index`);
  await click('Skip'); await sleep(400); check(await idx() === 1, 'skip moves on'); await click('Back'); await sleep(400); check(await idx() === 0, 'back returns');
  await p.js(`(()=>{const b=[...document.querySelectorAll('#view button')].find(e=>e.textContent==='Skip'); b.click()})()`); await sleep(20);
  await p.js(`[...document.querySelectorAll('#view button')].find(e=>/^(Done|Skip rest|Start|Skip)$/.test(e.textContent))?.click()`); await sleep(400);
  check(await idx() === 1, 'double tap advances only once: ' + await idx());
  await click('‹ Pause'); await sleep(350); check(/In progress/.test(await txt()), 'paused workout offered for resume');
  await p.go(BASE); await sleep(600); await click('Resume'); await sleep(400); check(await idx() === 1, 'resume after reload');
  await click('‹ Pause'); await sleep(350);
});
await group('history', async () => {
  await nav('#/history'); const n = await p.js(`document.querySelectorAll('.item').length`); check(n > 100, n + ' past workouts listed'); await shot('v-history.png');
  await p.js(`[...document.querySelectorAll('.item')].find(a=>!a.textContent.includes('(web)')).click()`); await sleep(400);
  check(await p.js(`document.querySelectorAll('.line').length > 0`) && await fitsNow(), 'past workout shows its sets'); await shot('v-past.png');
});
await group('all movements play', async () => {
  await nav('#/movements'); const hrefs = await p.js(`[...document.querySelectorAll('.item')].map(a=>a.getAttribute('href'))`);
  check(hrefs.length === 25, hrefs.length + ' movements listed'); await shot('v-movements.png');
  let failed = [];
  for (const [i, href] of hrefs.entries()) {
    await nav(href); 
    for (let k = 0; k < 30 && !await p.js(`!!document.querySelector('canvas')`); k++) await sleep(150);
    const a = await p.js(`!!document.querySelector('canvas')`) && await pixels(); await sleep(450); const b = await p.js(`!!document.querySelector('canvas')`) && await pixels();
    if (!a || a === b) failed.push(await p.js(`document.getElementById('view').innerText.slice(0,80)`));
    await p.js(`[...document.querySelectorAll('[data-view]')].find(e=>e.dataset.view==='Side')?.click(); {const r=document.querySelector("input[type=range]"); if(r){r.value=Math.floor(r.max/2); r.dispatchEvent(new Event("input"))}}`); await sleep(120);
    await shot(`m-${String(i).padStart(2,'0')}.png`);
  }
  check(failed.length === 0, 'every movement draws and animates ' + failed.slice(0,3));
  await nav(hrefs[0]); await sleep(600);
  const still = async () => { const a = await pixels(); await sleep(400); return a === await pixels(); };
  await click('Pause'); await sleep(100); check(await still(), 'pause holds the pose'); await click('Play'); check(!await still(), 'play resumes');
  await click('Pause');
  const views = []; for (const v of ['Angle','Front','Side','Top']) { await click(v); await sleep(120); views.push(await pixels()); await shot('view-'+v+'.png'); }
  check(new Set(views).size === 4, 'four camera views differ');
});
await group('other sizes', async () => {
  for (const [name,w,h] of [['watch',227,227],['small',320,568],['wide',1280,800]]) {
    await size(w,h);
    for (const [screen, hash] of [['home','#/'],['workout',ids[0]],['run','#/run'],['sets','#/sets'],['history','#/history'],['movements','#/movements']]) {
      await nav(hash); await p.js('scrollTo(0,0)'); check(await fitsNow(), `${name} ${screen} fits`); await shot(`s-${name}-${screen}.png`);
      if (screen === 'run') check(await p.js(`(()=>{const b=document.querySelector('#view .wide').getBoundingClientRect(); return b.top>=0 && b.bottom<=innerHeight})()`), name + ' main run button visible without scrolling');

    }
    await nav('#/movements'); await p.js(`document.querySelector('.item').click()`); await sleep(900); check(await fitsNow(), name + ' movement fits'); await shot(`s-${name}-movement.png`);
  }
});
await size(390,844);
await group('offline', async () => {
  await nav('#/'); await sleep(500); server.kill(); await sleep(500); await p.go(BASE); await sleep(800);
  check(await p.js(`document.querySelectorAll('.item').length`) === 10, 'workouts load offline');
  await nav('#/movements'); await p.js(`document.querySelector('.item').click()`); await sleep(900); check(await p.js(`!!document.querySelector('canvas')`), 'movement plays offline');
});
console.log('page errors:', errors.length ? errors.slice(0,6) : 'none');
p.close(); chrome.kill(); server.kill(); process.exit();
