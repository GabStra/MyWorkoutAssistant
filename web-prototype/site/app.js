import { plateStepsJs, calibratedWeightJs, autoRegulatedWeightJs, heartRateStatusJs } from './kotlin/web-prototype.mjs';
import { live, canConnect, connected, connect, current } from './live.js';
import { readData, writeData, clearData, fromBackup, demoData, buildSteps, exercisesOf, exerciseName, movementRefOf, gearOf } from './data.js';
import { loadMovement, movementPlayer, addTitles, addMovementFile } from './motion.js';

const SESSION = 'workout-web-session', FINISHED = 'workout-web-finished';
const view = document.getElementById('view');
// Watch keypads have no decimal key and hide the point, so watches step through values instead.
const watch = matchMedia('(max-device-width:300px)').matches;
let data = null;

const el = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter(c => c !== null && c !== undefined && c !== false));
  return node;
};
const button = (textContent, onclick, className = '') => el('button', { type: 'button', textContent, onclick, className });
const link = (textContent, href, className = 'button') => el('a', { textContent, href, className });
const dim = textContent => el('div', { className: 'dim', textContent });
const card = (...children) => el('section', { className: 'card' }, ...children);
const clock = s => `${s < 0 ? '-' : ''}${Math.floor(Math.abs(s) / 60)}:${String(Math.abs(s) % 60).padStart(2, '0')}`;
const day = iso => new Date(iso).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
const byOrder = (a, b) => (a.order ?? 0) - (b.order ?? 0);

function readJson(key, fallback) {
  try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; }
}
function writeJson(key, value) {
  let failed = false;
  try { value === null ? localStorage.removeItem(key) : localStorage.setItem(key, JSON.stringify(value)); } catch { failed = true; }
  document.getElementById('unsaved').hidden = !failed;
}
// Saved data can be damaged or left over from an older version of this page.
const usable = s => typeof s?.startedAt === 'string' && Array.isArray(s.steps) && s.steps.length > 0 && Number.isInteger(s.index)
  && s.index >= 0 && s.index <= s.steps.length && s.steps.every(x => x?.kind === 'rest' ? Number.isFinite(x.seconds) : x?.kind === 'set' && typeof x.name === 'string');
const loadSession = () => { const s = readJson(SESSION, null); return usable(s) ? s : null; };
let session = loadSession();
const saveSession = () => writeJson(SESSION, session);
const finished = () => { const list = readJson(FINISHED, []); return Array.isArray(list) ? list.filter(x => Array.isArray(x?.steps)) : []; };

function download(name, value) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }));
  el('a', { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

let audio;
function unlockSound() { try { audio ??= new AudioContext(); audio.resume(); } catch { /* no sound */ } }
function alertUser() {
  navigator.vibrate?.([300, 100, 300]);
  if (!audio) return;
  const tone = audio.createOscillator();
  tone.frequency.value = 880;
  tone.connect(audio.destination);
  tone.start();
  tone.stop(audio.currentTime + 0.4);
}
let wakeLock;
async function keepAwake() {
  if (!navigator.wakeLock || (wakeLock && !wakeLock.released)) return;
  try { wakeLock = await navigator.wakeLock.request('screen'); } catch { /* refused, e.g. low battery */ }
}
const releaseAwake = () => { wakeLock?.release().catch(() => {}); wakeLock = undefined; };

// ---- screens ----

let onTick = null, cleanup = null;

function home() {
  const file = el('input', { type: 'file', accept: '.json,application/json', hidden: true });
  const status = el('div', { className: 'dim status', role: 'status' });
  file.onchange = async () => {
    if (!file.files[0]) return;
    status.textContent = 'Reading…';
    try {
      const next = await addTitles(fromBackup(await file.files[0].text()));
      await writeData(next).catch(() => { status.textContent = 'Opened, but this browser cannot keep it after closing.'; });
      data = next;
      render();
    } catch (error) { status.textContent = error instanceof SyntaxError ? 'This file is not a workout backup.' : error.message; }
    file.value = '';
  };
  const open = button(data ? 'Open another backup' : 'Open backup file', () => file.click(), data ? '' : 'primary');
  const resume = session && session.index < session.steps.length
    ? card(el('h2', { textContent: `In progress: ${session.name}` }),
      el('div', { className: 'row' }, link('Resume', '#/run', 'button primary'),
        button('Discard', () => { if (confirm('Discard this workout?')) { session = null; saveSession(); render(); } })))
    : null;
  if (!data) {
    return ['Workouts', [resume, card(dim('Open a backup exported from the phone app. It is read here and is not uploaded.'),
      el('div', { className: 'row' }, open, button('Try the demo', () => { data = demoData(); render(); }), link('Movements', '#/movements')), file, status)]];
  }
  const active = data.workouts.filter(w => w.enabled !== false && w.isActive !== false);
  const plans = [...data.plans].sort(byOrder).map(p => ({ name: p.name, workouts: active.filter(w => w.workoutPlanId === p.id) }));
  plans.push({ name: 'Other workouts', workouts: active.filter(w => !data.plans.some(p => p.id === w.workoutPlanId)) });
  return ['Workouts', [resume, el('div', { className: 'grid' }, ...plans.filter(p => p.workouts.length).map(p =>
    card(el('h2', { textContent: p.name }), ...p.workouts.sort(byOrder).map(w => link(w.name, `#/workout/${w.id}`, 'item'))))),
    el('div', { className: 'row' }, link('History', '#/history'), link('Movements', '#/movements'), open,
      button(data.demo ? 'Leave demo' : 'Remove backup', async () => {
        if (!data.demo && !confirm('Remove the backup from this browser?')) return;
        if (!data.demo) await clearData().catch(() => {});
        data = data.demo ? await readData().catch(() => null) ?? null : null;
        render();
      })), file, status]];
}

function summarize(sets) {
  return sets.filter(s => s.type !== 'RestSet').map(s => s.type === 'WeightSet' ? `${s.weight}×${s.reps}`
    : s.type === 'BodyWeightSet' ? `${s.reps} reps${s.additionalWeight ? ` +${s.additionalWeight}` : ''}`
      : clock(Math.round(s.timeInMillis / 1000))).join(', ');
}

function workoutScreen(id) {
  const workout = data?.workouts.find(w => w.id === id);
  if (!workout) return missing();
  const row = e => el('div', { className: 'exercise' }, el('h2', { textContent: exerciseName(e) }), dim(summarize(e.sets)),
    gearOf(data, e) ? dim(gearOf(data, e)) : null,
    e.notes ? dim(e.notes) : null, movementRefOf(data, e) ? link('Movement', `#/movement/${e.id}`) : null);
  const start = () => {
    if (session && session.index < session.steps.length && !confirm(`Discard the unfinished "${session.name}" workout?`)) return;
    session = { workoutId: id, name: workout.name, startedAt: new Date().toISOString(), index: 0, restEndsAt: null,
      demo: !!data.demo, steps: [] };
    try { session.steps = buildSteps(data, workout, finished()); }
    catch (error) { session = null; return alert(`This workout can't be started: ${error.message}`); }
    const problems = session.steps.problems ?? [];
    if (problems.length) alert(`Shown as planned, without today's adjustments:\n${problems.join('\n')}`);
    if (!session.steps.length) { session = null; return alert('This workout has no sets.'); }
    saveSession();
    unlockSound();
    location.hash = '#/run';
  };
  // Working out today's loads takes a few seconds on a watch, so say that the tap registered.
  const begin = button('Start workout', () => {
    begin.disabled = true;
    begin.textContent = 'Preparing…';
    unlockSound();
    setTimeout(() => { if (begin.isConnected) { start(); begin.disabled = false; begin.textContent = 'Start workout'; } }, 30);
  }, 'primary wide');
  return [workout.name, [begin, el('div', { className: 'grid' },
    ...workout.workoutComponents.filter(c => c.enabled !== false).map(c => c.type === 'Rest' ? null
      : c.type === 'Superset' ? card(dim('Superset'), ...c.exercises.map(row)) : card(row(c))))], '#/'];
}

function plateText(step) {
  const equipment = data?.equipments.find(e => e.id === step.equipmentId);
  if (step.type !== 'WeightSet' || equipment?.type !== 'BARBELL') return null;
  if (step.weight < equipment.barWeight) return `${step.weight} kg is lighter than the ${equipment.barWeight} kg bar.`;
  try { return `Each side: ${plateStepsJs(equipment.availablePlates.map(p => p.weight), [step.weight], equipment.barWeight)[0]}`; }
  catch { return `${step.weight} kg can't be loaded with these plates.`; }
}

function field(step, key, unit, increment, changed) {
  const input = el('input', { type: 'number', inputMode: key === 'reps' ? 'numeric' : 'decimal', min: 0, step: increment,
    value: step[key], readOnly: watch, ariaLabel: unit });
  const set = value => { step[key] = value; input.value = value; saveSession(); changed(); };
  input.onchange = () => {
    const value = Number(input.value);
    if (input.value === '' || !(value >= 0) || (key === 'reps' && !Number.isInteger(value))) input.value = step[key];
    else set(value);
  };
  // With known equipment the buttons only offer loads it can make; added body weight can also be none.
  const loads = key === 'weight' && step.available?.length ? (step.type === 'BodyWeightSet' ? [0, ...step.available] : step.available) : null;
  const next = direction => loads
    ? (direction < 0 ? loads.findLast(w => w < step[key] - 1e-9) : loads.find(w => w > step[key] + 1e-9)) ?? step[key]
    : Math.max(0, Math.round((step[key] + direction * increment) * 100) / 100);
  const stepper = direction => el('button', { type: 'button', className: 'step', textContent: direction < 0 ? '−' : '+',
    ariaLabel: `${direction < 0 ? 'Less' : 'More'} ${unit}`, onclick: () => set(next(direction)) });
  return el('div', { className: 'field' }, el('span', { className: 'unit', textContent: unit }), stepper(-1), input, stepper(1));
}

// Heart rate and power from Bluetooth sensors, with the exercise's heart rate limits.
function sensorPanel(step) {
  const reading = el('div', { className: 'sensors', role: 'status' });
  const add = (kind, label) => {
    // The watch browser tested (Samsung) can't scan for Bluetooth devices, so watches get no button.
    if (watch || !canConnect || connected(kind)) return null;
    const node = button(label, () => connect(kind).then(() => node.remove(), error => { reading.textContent = error.message; }), 'connect');
    return node;
  };
  const update = () => {
    const bpm = current('heart'), watts = current('power'), parts = [];
    let outside = false;
    if (bpm !== null) {
      const p = data?.profile ?? {};
      const age = p.birthDateYear ? new Date().getFullYear() - p.birthDateYear : 30;
      const [zone, low, high] = heartRateStatusJs(bpm, age, p.maxHeartRate ?? 0, p.restingHeartRate ?? 0, step.lowerHr ?? 0, step.upperHr ?? 0);
      outside = (low && bpm < low) || (high && bpm > high);
      parts.push(`${bpm} bpm · zone ${zone}${outside ? (low && bpm < low ? ' · too low' : ' · too high') : ''}`);
      // One alert each time the heart rate leaves the range.
      if (outside && !step.hrOutside) alertUser();
      step.hrOutside = outside;
    }
    if (watts !== null) parts.push(`${watts} W`);
    if (parts.length) reading.textContent = parts.join('  ·  ');
    else if (live.heart || live.power) reading.textContent = 'Sensor signal lost';
    reading.classList.toggle('alert', outside);
  };
  return { node: el('div', { className: 'live' }, reading, add('heart', 'Connect heart rate'), add('power', 'Connect power')), update };
}

// A second tap meant for the button that was just there must not act on the next screen.
let shownAt = 0;
const guarded = action => () => { if (performance.now() - shownAt > 350) action(); };

function go(index) {
  session.index = Math.max(0, Math.min(index, session.steps.length));
  session.restEndsAt = null;
  const step = session.steps[session.index];
  if (step?.kind === 'rest') session.restEndsAt = Date.now() + step.seconds * 1000;
  // A timed set that starts itself only does so when reached by moving forward.
  if (step?.kind === 'set' && step.seconds && step.autoStart && !step.doneAt) step.startedAt = Date.now();
  if (!step && !session.endedAt) {
    session.endedAt = new Date().toISOString();
    writeJson(FINISHED, [session, ...finished()].slice(0, 30));
  }
  saveSession();
  render();
}

const workAfter = step => session.steps.slice(session.steps.indexOf(step) + 1)
  .filter(s => s.kind === 'set' && s.exerciseId === step.exerciseId && !s.doneAt && !s.warmup && !s.calibration);

function complete(step, skipped) {
  if (!skipped && step.calibration && step.rir === undefined) { step.askRir = true; saveSession(); return render(); }
  if (!skipped && step.autoRegulate) {
    const weight = autoRegulatedWeightJs(step.weight, step.reps, step.minReps, step.maxReps, step.available);
    if (weight !== step.weight) for (const s of workAfter(step)) s.weight = weight;
  }
  step.doneAt = skipped ? null : new Date().toISOString();
  step.skipped = skipped;
  step.startedAt = null;
  go(session.index + 1);
}

function run() {
  if (!session) return missing();
  if (session.index >= session.steps.length) return summary();
  keepAwake();
  const step = session.steps[session.index];
  const sets = session.steps.filter(s => s.kind === 'set');
  const progress = dim(`Set ${Math.min(sets.filter((s, i) => session.steps.indexOf(s) < session.index).length + 1, sets.length)} of ${sets.length} · ${session.name}`);
  const back = button('Back', guarded(() => {
    let i = session.index - 1;
    while (i > 0 && session.steps[i].kind === 'rest') i--;
    session.steps[i].startedAt = null;
    go(i);
  }));
  back.disabled = session.index === 0;
  const all = link('All sets', '#/sets');

  if (step.kind === 'rest') {
    const time = el('div', { className: 'timer', role: 'timer' });
    const next = session.steps[session.index + 1];
    const add = s => () => { session.restEndsAt = Math.max(Date.now(), session.restEndsAt + s * 1000); saveSession(); onTick(); };
    const sensors = sensorPanel({});
    onTick = () => {
      sensors.update();
      const left = Math.ceil((session.restEndsAt - Date.now()) / 1000);
      time.textContent = clock(Math.max(0, left));
      if (left <= 0) { alertUser(); go(session.index + 1); }
    };
    return ['Rest', [progress, el('div', { className: 'stage' }, time,
      dim(next?.kind === 'set' ? `Next: ${next.name}, set ${next.n} of ${next.of}${next.side ? `, ${next.side.toLowerCase()}` : ''}` : ''),
      el('div', { className: 'row' }, button('−15 s', add(-15)), button('+15 s', add(15))), sensors.node),
      button('Skip rest', guarded(() => go(session.index + 1)), 'primary wide'), el('div', { className: 'row' }, back, all)], '#/'];
  }

  if (step.askRir) {
    const broke = el('input', { type: 'checkbox' });
    const answer = rir => guarded(() => {
      step.rir = rir;
      step.formBreaks = broke.checked;
      const weight = calibratedWeightJs(step.weight, rir, broke.checked, step.available);
      for (const s of workAfter(step)) { s.weight = weight; s.pending = false; }
      step.askRir = false;
      complete(step, false);
    });
    return ['Reps in reserve', [progress, el('div', { className: 'stage' }, el('h2', { textContent: 'How many reps were left?' }),
      dim(`${step.name}: ${step.weight} kg × ${step.reps}`),
      el('div', { className: 'choices' }, ...[0, 1, 2, 3, 4, 5].map(rir => button(rir === 5 ? '5+' : String(rir), answer(rir)))),
      el('label', { className: 'check' }, broke, ' Form broke down')),
      el('div', { className: 'row' }, button('Back', () => { step.askRir = false; saveSession(); render(); }), all)], '#/', true];
  }

  const plates = el('div', { className: 'dim plates' });
  const changed = () => { plates.textContent = plateText(step) ?? ''; };
  changed();
  const label = [`Set ${step.n} of ${step.of}`, step.side, step.warmup && 'warm-up', step.calibration && 'calibration: pick a load you can lift',
    step.pending && 'load set by calibration'].filter(Boolean).join(' · ');
  const stage = [el('h2', { textContent: step.name }), dim(label), step.gear ? dim(step.gear) : null].filter(Boolean);
  let primary;
  if (step.seconds) {
    const time = el('div', { className: 'timer', role: 'timer' });
    const endurance = step.type === 'EnduranceSet';
    const elapsed = () => step.startedAt ? Math.floor((Date.now() - step.startedAt) / 1000) : step.elapsed ?? 0;
    primary = button('', guarded(() => {
      unlockSound();
      if (!step.startedAt) { step.startedAt = Date.now(); saveSession(); onTick(); return; }
      step.elapsed = elapsed();
      complete(step, false);
    }), 'primary wide');
    onTick = () => {
      const passed = elapsed();
      time.textContent = clock(endurance ? passed : Math.max(0, step.seconds - passed));
      primary.textContent = step.startedAt ? 'Stop' : 'Start';
      if (step.startedAt && passed >= step.seconds) {
        if (!endurance || step.autoStop) { step.elapsed = step.seconds; alertUser(); complete(step, false); }
        else if (!step.alerted) { step.alerted = true; saveSession(); alertUser(); }
      }
    };
    stage.push(time, dim(`${endurance ? 'Target' : 'Duration'} ${clock(step.seconds)}`));
  } else {
    stage.push(el('div', { className: 'values' },
      step.type === 'BodyWeightSet' ? field(step, 'weight', 'added kg', 0.5, changed) : field(step, 'weight', 'kg', 0.5, changed),
      field(step, 'reps', 'reps', 1, changed)), plates);
    primary = button('Done', guarded(() => { unlockSound(); complete(step, false); }), 'primary wide');
  }
  const sensors = sensorPanel(step);
  const tick = onTick;
  onTick = () => { tick?.(); sensors.update(); };
  return [step.name, [progress, el('div', { className: 'stage' }, ...stage, step.notes ? dim(step.notes) : null, sensors.node), primary,
    el('div', { className: 'row' }, back, button('Skip', guarded(() => complete(step, true))), all,
      step.movement ? link('Movement', `#/movement/${step.exerciseId}`) : null)], '#/', true];
}

// What a set is, or was: the planned values until it is done, then the recorded ones.
function amount(step) {
  if (step.seconds) return clock(step.doneAt ? step.elapsed ?? 0 : step.seconds);
  if (step.type === 'BodyWeightSet') return `${step.reps} reps${step.weight ? ` +${step.weight} kg` : ''}`;
  if (step.pending) return `${step.reps} reps · load after calibration`;
  if (step.calibration && !step.weight) return `${step.reps} reps · you pick the load`;
  return `${step.weight} kg × ${step.reps}`;
}

// One card per exercise, in the order they first come up. Warm-ups and working sets are numbered apart.
function setList(steps, open) {
  const groups = new Map();
  steps.forEach((step, index) => {
    if (step.kind !== 'set') return;
    if (!groups.has(step.exerciseId)) groups.set(step.exerciseId, { name: step.name, rows: [] });
    groups.get(step.exerciseId).rows.push({ step, index });
  });
  return el('div', { className: 'grid' }, ...[...groups.values()].map(({ name, rows }) => {
    const counts = {}, seen = {};
    const kindOf = step => step.warmup ? 'Warm-up' : step.calibration ? 'Calibration' : 'Set';
    for (const { step } of rows) if (step.side !== 'Side 2') counts[kindOf(step)] = (counts[kindOf(step)] ?? 0) + 1;
    return card(el('h2', { textContent: name }), ...rows.map(({ step, index }) => {
      const kind = kindOf(step);
      if (step.side !== 'Side 2') seen[kind] = (seen[kind] ?? 0) + 1;
      const label = [counts[kind] > 1 || kind === 'Set' ? `${kind} ${seen[kind]}` : kind, step.side?.toLowerCase()].filter(Boolean).join(' · ');
      const state = step.doneAt ? 'done' : step.skipped ? 'skipped' : open && index === session.index ? 'now' : '';
      const parts = [el('span', { className: 'set-label', textContent: label }), el('span', { className: 'set-amount', textContent: amount(step) }),
        el('span', { className: 'set-state', textContent: state === 'done' ? '✓' : state === 'skipped' ? 'skipped' : '' })];
      const row = open ? button('', () => open(index), `set-row ${state}`) : el('div', { className: `set-row ${state}` });
      row.append(...parts);
      return row;
    }));
  }));
}

function sets() {
  if (!session) return missing();
  const open = i => {
    session.steps[i].startedAt = null;
    session.endedAt = null;
    session.index = i;
    session.restEndsAt = null;
    saveSession();
    location.hash = '#/run';
  };
  return ['All sets', [setList(session.steps, open)], '#/run'];
}

function summary() {
  releaseAwake();
  const worked = session.steps.filter(s => s.kind === 'set' && s.doneAt);
  const volume = Math.round(worked.reduce((sum, s) => sum + (s.type === 'WeightSet' ? s.weight * s.reps : 0), 0));
  const minutes = Math.max(0, Math.round((new Date(session.endedAt) - new Date(session.startedAt)) / 60000));
  return ['Workout complete', [card(el('h2', { textContent: session.name }),
    dim(`${worked.length} of ${session.steps.filter(s => s.kind === 'set').length} sets · ${minutes} min · ${volume} kg lifted`)),
    setList(session.steps),
    el('div', { className: 'row' },
      button('Export results', () => download(`workout-${session.startedAt.slice(0, 10)}.json`, session), 'primary'),
      link('All sets', '#/sets'),
      button('Close workout', () => { session = null; saveSession(); location.hash = '#/'; }))], '#/'];
}

function history() {
  const name = id => data?.workouts.find(w => w.id === id)?.name ?? 'Workout';
  const items = [
    ...finished().map((s, i) => ({ when: s.startedAt, text: `${s.name} (web)`, href: `#/past/web-${i}` })),
    ...(data?.histories ?? []).filter(h => h.isDone).map(h => ({ when: h.startTime ?? h.date, text: name(h.workoutId), href: `#/past/${h.id}` })),
  ].sort((a, b) => b.when.localeCompare(a.when));
  return ['History', [card(...(items.length ? items.slice(0, 200).map(i => link(`${day(i.when)} · ${i.text}`, i.href, 'item'))
    : [dim('No finished workouts yet.')]))], '#/'];
}

function past(id) {
  if (id.startsWith('web-')) {
    const s = finished()[Number(id.slice(4))];
    return s ? [s.name, [dim(day(s.startedAt)), setList(s.steps),
      button('Export results', () => download(`workout-${s.startedAt.slice(0, 10)}.json`, s))], '#/history'] : missing();
  }
  const entry = data?.histories.find(h => h.id === id);
  if (!entry) return missing();
  const exercises = new Map(data.workouts.flatMap(exercisesOf).map(e => [e.id, exerciseName(e)]));
  const groups = new Map();
  for (const h of data.setHistories.filter(h => h.workoutHistoryId === id).sort(byOrder)) {
    const d = h.setData;
    if (d.type === 'RestSetData') continue;
    const text = h.skipped ? 'skipped' : d.type === 'WeightSetData' ? `${d.actualWeight} kg × ${d.actualReps}`
      : d.type === 'BodyWeightSetData' ? `${d.actualReps} reps${d.additionalWeight ? ` +${d.additionalWeight} kg` : ''}`
        : clock(Math.round((d.type === 'EnduranceSetData' ? d.endTimer : d.startTimer - d.endTimer) / 1000));
    groups.set(h.exerciseId, [...(groups.get(h.exerciseId) ?? []), text]);
  }
  return [data.workouts.find(w => w.id === entry.workoutId)?.name ?? 'Workout', [
    dim(`${day(entry.startTime ?? entry.date)} · ${Math.round((entry.duration ?? 0) / 60)} min`),
    el('div', { className: 'grid' }, ...[...groups].map(([exercise, lines]) =>
      card(el('h2', { textContent: exercises.get(exercise) ?? 'Exercise' }), ...lines.map(textContent => el('div', { className: 'line', textContent })))))], '#/history'];
}

function movements() {
  const names = new Map();
  for (const e of [...data?.definitions ?? [], ...(data?.workouts.flatMap(exercisesOf) ?? [])]) {
    const ref = movementRefOf(data, e);
    if (ref) names.set(ref.movementId, exerciseName(e));
  }
  const items = (data?.movements ?? []).map(m => ({ id: m.movementRef.movementId, name: names.get(m.movementRef.movementId) ?? m.title ?? 'Unnamed movement' })).sort((a, b) => a.name.localeCompare(b.name));
  const file = el('input', { type: 'file', accept: '.json,application/json', multiple: true, hidden: true });
  const status = el('div', { className: 'dim status', role: 'status' });
  file.onchange = async () => {
    status.textContent = 'Reading…';
    const next = data ?? { plans: [], workouts: [], definitions: [], equipments: [], accessories: [], movements: [], histories: [], setHistories: [] };
    const problems = [];
    for (const chosen of file.files) await addMovementFile(next, chosen).catch(error => problems.push(error.message));
    if (!next.demo && next.movements.length) await writeData(next).catch(() => problems.push('This browser cannot keep them after closing.'));
    data = next;
    render();
    if (problems.length) view.querySelector('.status').textContent = problems.join(' ');
  };
  return ['Movements', [el('div', { className: 'row' }, button('Add movement files', () => file.click())), file, status,
    card(...(items.length ? items.map(i => link(i.name, `#/movement/id:${encodeURIComponent(i.id)}`, 'item'))
      : [dim('Open a backup with movements, or add movement files.')]))], '#/'];
}

function movementScreen(key) {
  let name, ref;
  if (key.startsWith('id:')) {
    const id = decodeURIComponent(key.slice(3));
    ref = data?.movements.find(m => m.movementRef.movementId === id)?.movementRef;
    const owner = data && [...data.definitions, ...data.workouts.flatMap(exercisesOf)].find(e => movementRefOf(data, e)?.movementId === id);
    name = owner ? exerciseName(owner) : data?.movements.find(m => m.movementRef.movementId === id)?.title ?? 'Movement';
  } else {
    const exercise = data?.workouts.flatMap(exercisesOf).find(e => e.id === key);
    ref = exercise && movementRefOf(data, exercise);
    name = exerciseName(exercise);
  }
  if (!ref) return missing();
  const box = el('div', { className: 'movement' }, dim('Loading movement…'));
  let stop = null, left = false;
  cleanup = () => { left = true; stop?.(); };
  loadMovement(data, ref, watch).then(m => { if (!left) stop = movementPlayer(box, m, watch); })
    .catch(error => { box.replaceChildren(dim(error.message)); });
  return [name, [box], 'history'];
}

const missing = () => ['Not found', [card(dim('This is not available. Open the backup again.'), link('Workouts', '#/'))], '#/'];

function render() {
  cleanup?.();
  cleanup = onTick = null;
  const [screen, ...rest] = location.hash.slice(2).split('/');
  const id = rest.join('/');
  const [title, children, backTo, ownHeading] = screen === 'workout' ? workoutScreen(id) : screen === 'run' ? run()
    : screen === 'sets' ? sets() : screen === 'history' ? history() : screen === 'past' ? past(id)
      : screen === 'movements' ? movements() : screen === 'movement' ? movementScreen(id) : home();
  const top = backTo === 'history' ? button('‹ Back', () => window.history.back(), 'back')
    : backTo ? link(screen === 'run' && session?.index < session?.steps.length ? '‹ Pause' : '‹ Back', backTo, 'back') : null;
  view.className = `screen-${screen || 'home'}`;
  view.replaceChildren(...[top, ownHeading ? null : el('h1', { textContent: title }), ...children].filter(Boolean));
  document.title = title;
  shownAt = performance.now();
  onTick?.();
}

addEventListener('hashchange', () => { render(); scrollTo(0, 0); });
// One heart rate sample a second for as long as a workout is open, whichever screen is showing.
function recordHeartRate() {
  const bpm = current('heart'), second = Math.floor(Date.now() / 1000);
  if (bpm === null || !session || session.endedAt || session.heartRate?.at(-1)?.[0] === second) return;
  (session.heartRate ??= []).push([second, bpm]);
  saveSession();
}
setInterval(() => { onTick?.(); recordHeartRate(); }, 250);
document.addEventListener('visibilitychange', () => { if (!document.hidden) { if (wakeLock) keepAwake(); onTick?.(); } });
// Another tab, or this page coming back from history, must not overwrite newer results with old ones.
const reload = () => { session = loadSession(); render(); };
addEventListener('storage', event => { if (event.key === SESSION || event.key === null) reload(); });
addEventListener('pageshow', event => { if (event.persisted) reload(); });

data = await readData().catch(() => null) ?? (session?.demo ? demoData() : null);
saveSession();
render();
navigator.serviceWorker?.register('sw.js');
navigator.storage?.persist?.();
