import { nextSessionJs, prepareExerciseJs } from './kotlin/web-prototype.mjs';

// The backup stays in this browser: it is read from a local file and kept in IndexedDB.
function database(mode, run) {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open('workout-web', 1);
    open.onupgradeneeded = () => open.result.createObjectStore('data');
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const tx = open.result.transaction('data', mode);
      const request = run(tx.objectStore('data'));
      tx.oncomplete = () => { open.result.close(); resolve(request.result); };
      tx.onabort = tx.onerror = () => { open.result.close(); reject(tx.error); };
    };
  });
}
export const readData = () => database('readonly', store => store.get('backup'));
export const writeData = data => database('readwrite', store => store.put(data, 'backup'));
export const clearData = () => database('readwrite', store => store.delete('backup'));

// Keeps only what the screens need; keys and heart rate traces are left behind.
export function fromBackup(text) {
  const backup = JSON.parse(text);
  const store = backup?.WorkoutStore;
  if (!Array.isArray(store?.workouts)) throw new Error('This file is not a workout backup.');
  return {
    plans: store.workoutPlans ?? [],
    workouts: store.workouts,
    definitions: store.exerciseDefinitions ?? [],
    equipments: store.equipments ?? [],
    accessories: store.accessoryEquipments ?? [],
    movements: backup.ExerciseMovements ?? [],
    profile: {
      weightKg: store.weightKg ?? 0, birthDateYear: store.birthDateYear ?? 0,
      maxHeartRate: store.measuredMaxHeartRate ?? 0, restingHeartRate: store.restingHeartRate ?? 0,
    },
    deload: store.deloadConfig ?? null,
    infos: (backup.ExerciseInfos ?? []).map(({ id, sessionFailedCounter, completedSessionsSinceDeload, lastSessionWasDeload, lastSuccessfulSession }) =>
      ({ id, sessionFailedCounter, completedSessionsSinceDeload, lastSessionWasDeload, lastSuccessfulSession })),
    histories: (backup.WorkoutHistories ?? []).map(({ id, workoutId, startTime, date, duration, isDone }) =>
      ({ id, workoutId, startTime, date, duration, isDone })),
    setHistories: (backup.SetHistories ?? []).map(({ workoutHistoryId, exerciseId, setId, order, setData, skipped }) =>
      ({ workoutHistoryId, exerciseId, setId, order, setData, skipped })),
  };
}

export function demoData() {
  const range = (from, to, step) => Array.from({ length: Math.round((to - from) / step) + 1 }, (_, i) => from + i * step);
  const exercise = (id, name, rest, reps, previous, available, equipmentId) => ({
    id, type: 'Exercise', enabled: true, name, equipmentId, exerciseType: 'WEIGHT',
    // Suggested loads come from the app's Kotlin progression code.
    sets: JSON.parse(nextSessionJs(previous.map(s => s[0]), previous.map(s => s[1]), available, ...reps))
      .flatMap(([weight, r], i) => [...(i ? [{ type: 'RestSet', timeInSeconds: rest }] : []), { type: 'WeightSet', weight, reps: r }]),
  });
  return {
    demo: true, plans: [{ id: 'demo', name: 'Demo plan', order: 0 }], definitions: [], movements: [], histories: [], setHistories: [],
    equipments: [{ id: 'bar', type: 'BARBELL', barWeight: 20,
      availablePlates: [20, 20, 15, 15, 10, 10, 5, 5, 2.5, 2.5, 1.25, 1.25].map(weight => ({ weight })) }],
    workouts: [{ id: 'demo', name: 'Demo workout', enabled: true, isActive: true, workoutPlanId: 'demo', order: 0, workoutComponents: [
      exercise('bench', 'Barbell bench press', 150, [6, 10], [[60, 10], [60, 10], [60, 10]], range(20, 120, 2.5), 'bar'),
      { type: 'Rest', enabled: true, timeInSeconds: 120 },
      exercise('row', 'Dumbbell row', 90, [8, 12], [[24, 12], [24, 11], [24, 10]], range(10, 40, 2)),
      { type: 'Rest', enabled: true, timeInSeconds: 90 },
      exercise('raise', 'Lateral raise', 60, [12, 20], [[8, 20], [8, 20], [8, 20]], range(2, 20, 1)),
    ] }],
  };
}

export const exerciseName = e => e?.nameOverride || e?.name || 'Exercise';
export const exercisesOf = workout => workout.workoutComponents.flatMap(c => c.type === 'Superset' ? c.exercises : c.type === 'Exercise' ? [c] : []);

// What to set up: the exercise's equipment followed by its accessories.
export const gearOf = (data, exercise) => [
  data.equipments.find(e => e.id === exercise.equipmentId)?.name,
  ...(exercise.requiredAccessoryEquipmentIds ?? []).map(id => data.accessories?.find(a => a.id === id)?.name),
].filter(Boolean).join(' · ');

export function movementRefOf(data, exercise) {
  const ref = exercise.movementRef ?? data.definitions.find(d => d.id === exercise.exerciseDefinitionId)?.movementRef;
  return ref && data.movements.some(m => m.movementRef.movementId === ref.movementId) ? ref : null;
}

const enabled = x => x.enabled !== false;
const isWork = set => (set.type === 'WeightSet' || set.type === 'BodyWeightSet') && (set.subCategory ?? 'WorkSet') === 'WorkSet';
const restStep = seconds => ({ kind: 'rest', seconds });

function setStep(data, exercise, set, n, of, side) {
  const timed = set.type === 'TimedDurationSet' || set.type === 'EnduranceSet';
  // The written load of a calibration set may not exist on this equipment; offer the nearest one.
  const written = set.type === 'BodyWeightSet' ? set.additionalWeight ?? 0 : set.weight ?? 0;
  const loads = exercise.available ?? [];
  const weight = set.subCategory === 'CalibrationSet' && written && loads.length
    ? loads.reduce((best, w) => Math.abs(w - written) < Math.abs(best - written) ? w : best) : written;
  return {
    kind: 'set', type: set.type, setId: set.id, exerciseId: exercise.id, name: exerciseName(exercise), n, of, side,
    warmup: set.subCategory === 'WarmupSet', calibration: set.subCategory === 'CalibrationSet',
    pending: set.subCategory === 'CalibrationPendingSet', available: exercise.available ?? [],
    autoRegulate: exercise.progressionMode === 'AUTO_REGULATION' && exercise.loadHistoryPolicy !== 'PRESCRIBED_WEIGHT'
      && isWork(set) && set !== exercise.sets.filter(isWork).at(-1),
    minReps: exercise.minReps ?? 0, maxReps: exercise.maxReps ?? 0,
    lowerHr: exercise.lowerBoundMaxHRPercent ?? 0, upperHr: exercise.upperBoundMaxHRPercent ?? 0, notes: exercise.notes || '',
    equipmentId: exercise.equipmentId ?? null, gear: gearOf(data, exercise), movement: movementRefOf(data, exercise),
    weight,
    reps: set.reps ?? 0,
    seconds: timed ? Math.round(set.timeInMillis / 1000) : 0,
    autoStart: !!set.autoStart, autoStop: !!set.autoStop,
    doneAt: null, skipped: false, elapsed: null, startedAt: null,
  };
}

// One logical set per entry; an exercise with rest inside its sets is done once per side.
function blocks(data, exercise) {
  const work = exercise.sets.filter(s => s.type !== 'RestSet');
  return work.map((set, i) => {
    const intra = exercise.intraSetRestInSeconds ?? 0;
    const step = side => setStep(data, exercise, set, i + 1, work.length, side);
    return { set, steps: intra > 0 ? [step('Side 1'), restStep(intra), step('Side 2')] : [step(null)] };
  });
}

function exerciseSteps(data, exercise) {
  const queue = blocks(data, exercise);
  return exercise.sets.flatMap(set => set.type === 'RestSet' ? [restStep(set.timeInSeconds)] : queue.shift().steps);
}

// Same order as the app's WorkoutSupersetAssemblyService: warm-ups first, then rounds.
function supersetSteps(data, superset) {
  const queues = superset.exercises.filter(enabled).map(e => ({ id: e.id, blocks: blocks(data, e) }))
    .filter(q => q.blocks.some(b => b.set.subCategory !== 'WarmupSet'));
  const out = [];
  while (queues.some(q => q.blocks[0]?.set.subCategory === 'WarmupSet')) {
    for (const q of queues) if (q.blocks[0]?.set.subCategory === 'WarmupSet') out.push(...q.blocks.shift().steps);
  }
  for (const q of queues) q.blocks = q.blocks.filter(b => b.set.subCategory !== 'WarmupSet');
  const rounds = queues.length ? Math.min(...queues.map(q => q.blocks.length)) : 0;
  for (let round = 0; round < rounds; round++) {
    for (const q of queues) {
      out.push(...q.blocks[round].steps.map(s => s.kind === 'set' ? { ...s, n: round + 1, of: rounds } : s));
      const rest = superset.restSecondsByExercise?.[q.id] ?? 0;
      if (rest > 0) out.push(restStep(rest));
    }
  }
  return out;
}

// What a finished web workout did, in the shape of the app's history rows.
function webRows(session, exerciseId) {
  return session.steps.filter(s => s.kind === 'set' && s.exerciseId === exerciseId && s.doneAt && !s.warmup && !s.calibration).map(s => ({
    setId: s.setId,
    setData: s.seconds
      ? { type: `${s.type}Data`, startTimer: s.type === 'EnduranceSet' ? (s.elapsed ?? 0) * 1000 : s.seconds * 1000,
        endTimer: s.type === 'EnduranceSet' ? 0 : (s.seconds - (s.elapsed ?? 0)) * 1000 }
      : s.type === 'BodyWeightSet' ? { type: 'BodyWeightSetData', actualReps: s.reps, additionalWeight: s.weight }
        : { type: 'WeightSetData', actualReps: s.reps, actualWeight: s.weight },
  }));
}

// The last completed session of this workout, whether it came from the phone or from this site.
function lastRows(data, workout, webSessions) {
  const phone = data.histories.filter(h => h.isDone && h.workoutId === workout.id)
    .map(h => ({ when: new Date(h.startTime ?? h.date), rows: id => data.setHistories.filter(s => s.workoutHistoryId === h.id && s.exerciseId === id).sort((a, b) => a.order - b.order) }));
  const web = webSessions.filter(s => s.workoutId === workout.id && !!s.demo === !!data.demo)
    .map(s => ({ when: new Date(s.startedAt), rows: id => webRows(s, id) }));
  return [...phone, ...web].sort((a, b) => b.when - a.when)[0]?.rows ?? (() => []);
}

// Today's loads, warm-ups and calibration set, worked out by the app's own Kotlin code.
function prepare(data, exercise, history, prior) {
  const profile = data.profile ?? {};
  const result = JSON.parse(prepareExerciseJs(JSON.stringify({
    exercise, equipment: data.equipments.find(e => e.id === exercise.equipmentId) ?? null, priorExercises: prior,
    bodyWeightKg: profile.weightKg ?? 0, deload: data.deload ?? null,
    info: data.infos?.find(i => i.id === exercise.id) ?? null, history,
  })));
  return { ...exercise, sets: result.sets, available: result.available };
}

export function buildSteps(data, original, webSessions = []) {
  const rows = lastRows(data, original, webSessions);
  const prior = [], problems = [];
  const ready = exercise => {
    try {
      const prepared = prepare(data, exercise, rows(exercise.id), prior);
      prior.push(exercise);
      return prepared;
    } catch (error) {
      problems.push(`${exerciseName(exercise)}: ${error.message}`);
      return { ...exercise, available: [] };
    }
  };
  const workout = { ...original, workoutComponents: original.workoutComponents.filter(enabled).map(c =>
    c.type === 'Exercise' ? ready(c) : c.type === 'Superset' ? { ...c, exercises: c.exercises.filter(enabled).map(ready) } : c) };
  const steps = workout.workoutComponents.flatMap(c =>
    c.type === 'Rest' ? [restStep(c.timeInSeconds)] : c.type === 'Superset' ? supersetSteps(data, c) : exerciseSteps(data, c));
  // No rest before the first set, after the last one, or twice in a row.
  const kept = steps.filter((s, i) => s.kind === 'set'
    || (steps[i - 1]?.kind === 'set' && steps.slice(i + 1).some(later => later.kind === 'set')));
  return Object.assign(kept, { problems });
}
